from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models import MasterclassNotification, StrengthState, TelegramTrackingEvent, UserEmail
from app.strength_completion import KIND, START_KIND, format_completion_message, working_fact_count
from test_admin_apps import login
from test_strength_coach_permissions import native  # noqa: F401
from test_strength_delivery import api  # noqa: F401


def prepared(native, *, source="app", filled=False):
    client, factory, uid, _ = native
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == UUID(uid)))
        workout = deepcopy(state.workouts[0])
        workout.update(date="2026-11-21", source=source)
        row = {"plan_weight": 0, "plan_reps": 12, "fact_weight": 0 if filled else "",
               "fact_reps": 12 if filled else "", "rpe": "", "role": "work"}
        exercise = workout["exercises"][0]
        second = {**exercise, "exercise_id": "second-exercise", "sets": [dict(row), {"role": "work"}]}
        exercise["sets"] = [dict(row), dict(row), {"role": "warmup"}]
        workout["exercises"] = [exercise, second]
        state.workouts = [workout]
        db.commit()
    return client, factory, uid, workout


def save(client, workout, version=4, headers=None, **kwargs):
    return client.post("/api/apps/strength", headers=headers, json={"action": "saveSession", "version": version,
                       "workout_type": 2, "session": workout, **kwargs})


def test_native_completion_creates_one_durable_event_and_outbox_without_rpe(native):
    client, factory, uid, workout = prepared(native)
    first, second = workout["exercises"]
    for row in first["sets"][:2]:
        row.update(fact_weight=0, fact_reps=12)
    first["sets"][2].update(fact_weight=10, fact_reps=12)
    row = second["sets"][0]
    row.update(fact_weight=20)
    assert save(client, workout).json()["ok"]
    with factory() as db:
        assert db.scalar(select(MasterclassNotification)) is None
    row.update(fact_reps=12)
    assert save(client, workout, 5).json()["ok"]
    with factory() as db:
        original_due_at = db.scalar(select(MasterclassNotification)).due_at
    assert save(client, workout, 6).json()["ok"]
    with factory() as db:
        assert db.scalar(select(MasterclassNotification)).due_at == original_due_at
    # Undo, then redo must retain the original completion and delivery identity.
    row["fact_reps"] = ""
    assert save(client, workout, 7).json()["ok"]
    with factory() as db:
        assert db.scalar(select(MasterclassNotification)).status == "suppressed"
    row["fact_reps"] = 12
    before_redo = datetime.now(timezone.utc)
    assert save(client, workout, 8).json()["ok"]
    after_redo = datetime.now(timezone.utc)
    with factory() as db:
        events = list(db.scalars(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == KIND)))
        alerts = list(db.scalars(select(MasterclassNotification)))
        assert len(events) == len(alerts) == 1
        event, alert = events[0], alerts[0]
        assert str(event.user_id) == uid and alert.payload["workout_date"] == "2026-11-21"
        assert alert.payload["session_number"] == 3 and alert.payload["completed_at"] == event.metadata_json["completed_at"]
        assert alert.status == "pending"
        requeued_at = alert.due_at.replace(tzinfo=timezone.utc) - timedelta(minutes=60)
        assert before_redo <= requeued_at <= after_redo
        assert alert.payload["message_text"].startswith("<b>Потренил:</b>\n")
        started_at = datetime.fromisoformat(alert.payload["started_at"])
        start = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == START_KIND))
        assert start is not None
        assert alert.payload["message_text"] == format_completion_message(uid, "Получатель", "2026-11-21", "Верх", started_at)


def test_first_fact_survives_partial_workout_and_preselected_date(native):
    client, factory, uid, workout = prepared(native)
    rows = workout["exercises"][0]["sets"]
    assert save(client, workout).json()["ok"]
    with factory() as db:
        assert db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == START_KIND)) is None
    rows[0].update(fact_weight=0, fact_reps=12)
    assert save(client, workout, 5).json()["ok"]
    with factory() as db:
        start = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == START_KIND))
        assert start is not None and db.scalar(select(MasterclassNotification)) is None
        first = start.occurred_at
    rows[1].update(fact_weight=20, fact_reps=8)
    workout["exercises"][1]["sets"][0].update(fact_weight=30, fact_reps=8)
    before_third = datetime.now(timezone.utc)
    assert save(client, workout, 6).json()["ok"]
    after_third = datetime.now(timezone.utc)
    with factory() as db:
        alert = db.scalar(select(MasterclassNotification))
        actual = datetime.fromisoformat(alert.payload["started_at"])
        scheduled_from = alert.due_at.replace(tzinfo=timezone.utc) - timedelta(minutes=60)
        assert before_third <= scheduled_from <= after_third
        if first.tzinfo is None:
            first = first.replace(tzinfo=timezone.utc)
        assert actual == first
        assert "21.11.2026" in alert.payload["message_text"]
        assert f"/training?app_user={uid}" in alert.payload["message_text"]


def test_date_correction_keeps_due_time_and_deletion_suppresses_alert(native):
    client, factory, _, workout = prepared(native)
    for exercise in workout["exercises"]:
        for row in exercise["sets"]:
            if row.get("role") == "work":
                row.update(fact_weight=0, fact_reps=12)
    assert save(client, workout).json()["ok"]
    with factory() as db:
        alert = db.scalar(select(MasterclassNotification))
        assert alert.status == "pending"
        due_at = alert.due_at
    workout["date"] = "2026-11-22"
    assert save(client, workout, 5).json()["ok"]
    with factory() as db:
        alert = db.scalar(select(MasterclassNotification))
        assert alert.due_at == due_at
        assert alert.payload["workout_date"] == "2026-11-22"
        assert "\n22.11.2026\n" in alert.payload["message_text"]
    assert save(client, {"session_id": workout["session_id"], "deleted": True}, 6).json()["ok"]
    with factory() as db:
        assert db.scalar(select(MasterclassNotification)).status == "suppressed"


def test_message_shows_first_fact_date_only_if_different_from_workout_date():
    start = datetime(2026, 12, 4, 21, 42, tzinfo=timezone.utc)
    message = format_completion_message("id", "Пример", "2026-12-05", "Верх", start)
    assert message.splitlines()[:6] == ["<b>Потренил:</b>", "<b>Пример</b>: Верх", "", "05.12.2026", "00:42 МСК", ""]
    assert "/training?app_user=id" in message
    assert "\n04.12.2026\n05.12.2026, 00:42 МСК\n" in format_completion_message("id", "Пример", "2026-12-04", "Верх", start)
    assert "\n04.12.2026\n\n<a" in format_completion_message("id", "Пример", "2026-12-04", "Верх", None)


@pytest.mark.parametrize("case", ["admin", "owner", "managed", "restored", "imported", "already_complete", "undated", "date_added_to_old_facts"])
def test_non_client_completion_or_history_never_notifies(native, case, monkeypatch):
    client, factory, uid, workout = prepared(native, source="google" if case == "imported" else "app",
                                            filled=case in {"already_complete", "date_added_to_old_facts"})
    if case == "undated":
        workout.update(date="", session_number=None)
    if case == "date_added_to_old_facts":
        with factory() as db:
            state = db.scalar(select(StrengthState).where(StrengthState.user_id == UUID(uid)))
            state.workouts = [{**workout, "date": ""}]
            db.commit()
    for exercise in workout["exercises"]:
        for row in exercise["sets"]:
            if row.get("role") == "work":
                row.update(fact_weight=0, fact_reps=12)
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


@pytest.mark.parametrize("weight,reps", [("", 12), (0, ""), (0, 0), (float("nan"), 12), (0, float("inf"))])
def test_invalid_facts_do_not_count(weight, reps):
    workout = {"exercises": [{"sets": [{"fact_weight": weight, "fact_reps": reps},
                                      {"fact_weight": 0, "fact_reps": 12}]}]}
    assert working_fact_count(workout) == 1
