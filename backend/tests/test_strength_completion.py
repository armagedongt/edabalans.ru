from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models import MasterclassNotification, StrengthState, TelegramTrackingEvent, UserEmail
from app.strength_completion import KIND, START_KIND, format_completion_message, workout_complete
from test_admin_apps import login
from test_strength_coach_permissions import native  # noqa: F401
from test_strength_delivery import api  # noqa: F401


def prepared(native, *, source="app", filled=False):
    client, factory, uid, _ = native
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == UUID(uid)))
        workout = deepcopy(state.workouts[0])
        workout.update(date="2026-11-21", source=source)
        workout["exercises"][0]["sets"] = [
            {"plan_weight": 0, "plan_reps": 12, "fact_weight": 0 if filled else "",
             "fact_reps": 12 if filled else "", "rpe": "", "role": "work"},
            {"role": "warmup", "fact_weight": "", "fact_reps": ""}]
        state.workouts = [workout]
        db.commit()
    return client, factory, uid, workout


def save(client, workout, version=4, headers=None, **kwargs):
    return client.post("/api/apps/strength", headers=headers, json={"action": "saveSession", "version": version,
                       "workout_type": 2, "session": workout, **kwargs})


def test_native_completion_creates_one_durable_event_and_outbox_without_rpe(native):
    client, factory, uid, workout = prepared(native)
    row = workout["exercises"][0]["sets"][0]
    row.update(fact_weight=0)
    assert save(client, workout).json()["ok"]
    with factory() as db:
        assert db.scalar(select(MasterclassNotification)) is None
    row.update(fact_reps=12)
    assert save(client, workout, 5).json()["ok"]
    assert save(client, workout, 6).json()["ok"]
    # Undo, then redo must retain the original completion and delivery identity.
    row["fact_reps"] = ""
    assert save(client, workout, 7).json()["ok"]
    row["fact_reps"] = 12
    assert save(client, workout, 8).json()["ok"]
    with factory() as db:
        events = list(db.scalars(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == KIND)))
        alerts = list(db.scalars(select(MasterclassNotification)))
        assert len(events) == len(alerts) == 1
        event, alert = events[0], alerts[0]
        assert str(event.user_id) == uid and alert.payload["workout_date"] == "2026-11-21"
        assert alert.payload["session_number"] == 3 and alert.payload["completed_at"] == event.metadata_json["completed_at"]
        assert alert.payload["message_text"].startswith("<b>Потренил:</b>\n")
        started_at = datetime.fromisoformat(alert.payload["started_at"])
        start = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == START_KIND))
        assert start is not None
        assert alert.payload["message_text"] == format_completion_message(uid, "Получатель", "2026-11-21", "Верх", started_at)


def test_first_fact_survives_partial_workout_and_preselected_date(native):
    client, factory, uid, workout = prepared(native)
    rows = workout["exercises"][0]["sets"]
    rows.append({"role": "work", "fact_weight": "", "fact_reps": ""})
    assert save(client, workout).json()["ok"]
    rows[0].update(fact_weight=0, fact_reps=12)
    assert save(client, workout, 5).json()["ok"]
    with factory() as db:
        start = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == START_KIND))
        assert start is not None and db.scalar(select(MasterclassNotification)) is None
        first = start.occurred_at
    rows[-1].update(fact_weight=20, fact_reps=8)
    assert save(client, workout, 6).json()["ok"]
    with factory() as db:
        alert = db.scalar(select(MasterclassNotification))
        actual = datetime.fromisoformat(alert.payload["started_at"])
        if first.tzinfo is None:
            first = first.replace(tzinfo=timezone.utc)
        assert actual == first
        assert "21.11.2026" in alert.payload["message_text"]
        assert f"/training?app_user={uid}" in alert.payload["message_text"]


def test_message_shows_first_fact_date_only_if_different_from_workout_date():
    start = datetime(2026, 12, 4, 21, 42, tzinfo=timezone.utc)
    message = format_completion_message("id", "Пример", "2026-12-05", "Верх", start)
    assert message.splitlines()[:6] == ["<b>Потренил:</b>", "<b>Пример</b>: Верх", "", "05.12.2026", "00:42 МСК", ""]
    assert "/training?app_user=id" in message
    assert "\n04.12.2026\n05.12.2026, 00:42 МСК\n" in format_completion_message("id", "Пример", "2026-12-04", "Верх", start)
    assert "\n04.12.2026\n\n<a" in format_completion_message("id", "Пример", "2026-12-04", "Верх", None)


@pytest.mark.parametrize("case", ["admin", "owner", "managed", "restored", "imported", "already_complete"])
def test_non_client_completion_or_history_never_notifies(native, case, monkeypatch):
    client, factory, uid, workout = prepared(native, source="google" if case == "imported" else "app",
                                            filled=case == "already_complete")
    workout["exercises"][0]["sets"][0].update(fact_weight=0, fact_reps=12)
    kwargs = {}
    if case == "admin":
        login(client)
        kwargs["target_user_id"] = uid
    if case in {"owner", "managed"}:
        from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, ACCOUNT_VIEW_HEADER
        with factory() as db:
            email = db.scalar(select(UserEmail).where(UserEmail.user_id == UUID(uid)))
            email.email_normalized = ACCOUNT_MANAGER_EMAIL
            db.commit()
        if case == "managed":
            import app.main
            monkeypatch.setattr(app.main, "SessionLocal", factory)
            kwargs["headers"] = {ACCOUNT_VIEW_HEADER: native[3]}
    if case == "restored":
        kwargs["restore_session_number"] = True
    assert save(client, workout, **kwargs).json()["ok"]
    with factory() as db:
        assert db.scalar(select(MasterclassNotification)) is None
        assert db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == KIND)) is None


def test_partial_blank_working_rows_and_non_finite_facts_are_not_completion():
    complete = {"date": "2026-11-21", "exercises": [{"sets": [{"fact_weight": 0, "fact_reps": 12}]}]}
    assert workout_complete(complete)
    for weight, reps in [("", 12), (0, ""), (0, 0), (float("nan"), 12), (0, float("inf"))]:
        draft = deepcopy(complete)
        draft["exercises"][0]["sets"][0].update(fact_weight=weight, fact_reps=reps)
        assert not workout_complete(draft)
    complete["exercises"][0]["sets"].append({})
    assert not workout_complete(complete)
