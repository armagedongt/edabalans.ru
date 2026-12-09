from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.main as main_module
from app.database import Base, get_db, make_engine
from app.models import (
    BotInstance,
    Contact,
    CrmAttributionEvent,
    CrmUser,
    Sequence,
    SequenceRun,
    SequenceStep,
    SequenceVersion,
    StepDelivery,
    TrackingEvent,
)

ADMIN = ("owner@example.com", "test-password")
START = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)


@pytest.fixture
def history_api(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'run-history.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main_module.settings, "admin_username", ADMIN[0])
    monkeypatch.setattr(main_module.settings, "admin_password", ADMIN[1])

    def database():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main_module.app.dependency_overrides, get_db, database)
    try:
        yield TestClient(main_module.app), engine
    finally:
        engine.dispose()


def add_run(session, contact, version, started_at, *, status="active", current_step_key="shared"):
    run = SequenceRun(
        contact_id=contact.id, sequence_version_id=version.id, started_at=started_at,
        status=status, current_step_key=current_step_key,
    )
    session.add(run)
    session.flush()
    return run


def test_history_reads_all_platforms_and_the_actual_graph_of_each_run(history_api):
    client, engine = history_api
    with Session(engine) as session:
        person = CrmUser()
        other = CrmUser()
        telegram = BotInstance(code="test", username="telegram", display_name="Telegram", token_env_name="TG_TOKEN")
        max_bot = BotInstance(code="max", username="max", display_name="MAX", token_env_name="MAX_TOKEN")
        welcome = Sequence(code="welcome", name="Welcome")
        followup = Sequence(code="followup", name="Follow-up")
        session.add_all([person, other, telegram, max_bot, welcome, followup])
        session.flush()
        user_id = person.id
        tg_contact = Contact(bot_instance_id=telegram.id, user_id=user_id, telegram_user_id="123", chat_id="123")
        max_contact = Contact(bot_instance_id=max_bot.id, user_id=user_id, telegram_user_id="123", chat_id="123")
        outsider = Contact(bot_instance_id=telegram.id, user_id=other.id, telegram_user_id="456", chat_id="456")
        original = SequenceVersion(sequence_id=welcome.id, version_no=1, status="archived")
        current = SequenceVersion(sequence_id=welcome.id, version_no=2, status="published")
        next_version = SequenceVersion(sequence_id=followup.id, version_no=1, status="published")
        session.add_all([tg_contact, max_contact, outsider, original, current, next_version])
        session.flush()
        session.add_all([
            SequenceStep(sequence_version_id=original.id, step_key="shared", position=1, kind="MESSAGE", label="Old intro"),
            SequenceStep(sequence_version_id=original.id, step_key="branch", position=2, kind="MESSAGE", label="Optional"),
            SequenceStep(sequence_version_id=current.id, step_key="shared", position=1, kind="MESSAGE", label="New intro"),
            SequenceStep(sequence_version_id=current.id, step_key="new", position=2, kind="MESSAGE", label="New next"),
            SequenceStep(sequence_version_id=next_version.id, step_key="shared", position=1, kind="MESSAGE", label="Follow-up"),
        ])
        first = add_run(session, tg_contact, original, START, status="completed", current_step_key=None)
        first.finished_at = START + timedelta(minutes=5)
        second = add_run(session, max_contact, next_version, START + timedelta(hours=1))
        second.next_action_at = START + timedelta(hours=2)
        third = add_run(session, tg_contact, current, START + timedelta(hours=3), status="paused")
        foreign = add_run(session, outsider, original, START + timedelta(hours=4))
        ids = (first.id, second.id, third.id, foreign.id)
        max_contact_id = max_contact.id
        session.add_all([
            StepDelivery(
                run_id=first.id, step_key="shared", idempotency_key="initial", status="sent", attempt_count=1,
                platform_message_id="max-message", created_at=START, scheduled_at=START,
                sent_at=START + timedelta(minutes=2),
                payload_snapshot={"target_platform": "max", "target_contact_id": max_contact_id,
                                  "target_platform_user_id": "private provider identifier"},
            ),
            StepDelivery(
                run_id=second.id, step_key="shared", idempotency_key="max-first", status="failed", attempt_count=2,
                error_code="provider_error", error_message="private provider details",
                created_at=START + timedelta(hours=1),
            ),
            StepDelivery(
                run_id=second.id, step_key="shared", idempotency_key="max-second", status="retrying", attempt_count=1,
                created_at=START + timedelta(hours=1, minutes=1),
            ),
            StepDelivery(run_id=foreign.id, step_key="shared", idempotency_key="foreign",
                         status="sent", platform_message_id="foreign-message"),
            CrmAttributionEvent(user_id=user_id, event_type="intensive_personal_link_open",
                                source_raw="max", occurred_at=START + timedelta(minutes=3)),
            TrackingEvent(contact_id=tg_contact.id, user_id=user_id, event_type="campaign_before_message",
                          metadata_json={"run_id": first.id, "step_key": "shared", "opened": True}),
        ])
        session.commit()

    response = client.get(f"/bot-api/users/{user_id}/runs", auth=ADMIN)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    payload = response.json()
    assert payload["user_id"] == user_id
    later, max_run, original_run = payload["runs"]
    assert [row["run_id"] for row in payload["runs"]] == [ids[2], ids[1], ids[0]]
    assert [(row["platform"], row["sequence_code"], row["sequence_version"], row["status"])
            for row in payload["runs"]] == [
        ("telegram", "welcome", 2, "paused"),
        ("max", "followup", 1, "active"),
        ("telegram", "welcome", 1, "completed"),
    ]
    assert max_run["current_step_key"] == "shared"
    assert max_run["next_action_at"].startswith("2026-12-09T11:00:00")
    assert original_run["finished_at"].startswith("2026-12-09T09:05:00")
    assert [step["label"] for step in original_run["steps"]] == ["Old intro", "Optional"]
    assert [step["label"] for step in later["steps"]] == ["New intro", "New next"]
    sent, unknown = original_run["steps"]
    receipt, = sent["deliveries"]
    assert receipt["status"] == "sent"
    assert receipt["scheduled_at"].startswith("2026-12-09T09:00:00")
    assert receipt["sent_at"].startswith("2026-12-09T09:02:00")
    assert receipt["platform_message_id"] == "max-message"
    assert receipt["target_platform"] == "max"
    assert receipt["target_contact_id"] == max_contact_id
    assert sent["observed_clicks"] is None
    assert unknown["deliveries"] == []
    assert unknown["observed_clicks"] is None
    assert all(step["deliveries"] == [] for step in later["steps"])
    failed, retry = max_run["steps"][0]["deliveries"]
    assert failed["status"] == "failed"
    assert failed["attempt_count"] == 2
    assert failed["error_code"] == "provider_error"
    assert failed["sent_at"] is None
    assert failed["target_platform"] is None
    assert failed["target_contact_id"] is None
    assert retry["status"] == "retrying"
    assert "private provider details" not in response.text
    assert "private provider identifier" not in response.text


def test_empty_history_and_unknown_user(history_api):
    client, engine = history_api
    with Session(engine) as session:
        person = CrmUser()
        session.add(person)
        session.flush()
        user_id = person.id
        session.commit()

    response = client.get(f"/bot-api/users/{user_id}/runs", auth=ADMIN)
    assert response.status_code == 200
    assert response.json() == {"user_id": user_id, "runs": []}
    assert client.get(f"/bot-api/users/{uuid4()}/runs", auth=ADMIN).status_code == 404
    assert client.get("/bot-api/users/invalid/runs", auth=ADMIN).status_code == 422


def test_run_history_requires_configured_admin_credentials(history_api, monkeypatch):
    client, _ = history_api
    path = f"/bot-api/users/{uuid4()}/runs"
    assert client.get(path).status_code == 401
    assert client.get(path, auth=(ADMIN[0], "wrong-password")).status_code == 401

    monkeypatch.setattr(main_module.settings, "admin_username", "")
    monkeypatch.setattr(main_module.settings, "admin_password", "")
    assert client.get(path).status_code == 401
