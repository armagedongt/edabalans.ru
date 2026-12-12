import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from app import auth, browser_errors
from app.account_auth_routes import COOKIE_NAME, token_hash
from app.database import Base, get_db
from app.main import app
from app.models import AccountCredential, AccountSession, User


ORIGIN = "https://site.test"
RECEIVE = "/api/public/browser-errors"
ADMIN = "/admin/client-board/api/browser-errors"
CREDENTIALS = ("qa-owner", "qa-password")


@pytest.fixture
def incident(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def database():
        with factory() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, database)
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "board.sqlite3"))
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(
        admin_username=CREDENTIALS[0], admin_password=CREDENTIALS[1],
    ))
    monkeypatch.setattr(browser_errors, "_rate_epoch", -1)
    monkeypatch.setattr(browser_errors, "_rate_total", 0)
    monkeypatch.setattr(browser_errors, "_rate_requests", {})
    client = TestClient(app, base_url=ORIGIN)
    try:
        yield client, factory
    finally:
        client.close()
        engine.dispose()


def report(**changes):
    return {
        "event_id": str(uuid4()), "surface": "masterclass-course", "action": "messenger-open",
        "code": "null-after", "day": 1, "source": "embed.js", "line": 197,
        **changes,
    }


def post(client, payload, **headers):
    return client.post(RECEIVE, json=payload, headers={"Origin": ORIGIN, **headers})


def list_reports(client):
    response = client.get(ADMIN, auth=CREDENTIALS)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_only_the_admin_sees_or_marks_grouped_errors(incident):
    client, _ = incident
    assert list_reports(client) == {"reports": [], "count": 0}
    assert client.get(ADMIN).status_code == 401
    original = report()
    assert post(client, original).status_code == 204
    assert post(client, original).status_code == 204
    assert post(client, report()).status_code == 204
    results = list_reports(client)
    assert results["count"] == 1
    row, = results["reports"]
    assert (row["surface"], row["action"], row["day"], row["occurrences"], row["userId"]) == (
        "Мастер-класс", "Подключить мессенджер", 1, 2, None,
    )
    assert row["error"] == "TypeError при обращении к «after»"
    read = f"{ADMIN}/{row['id']}/read"
    headers = {"X-Client-Board-Request": "1"}
    assert client.post(read, json={"occurrences": 2}, headers=headers).status_code == 401
    assert client.post(read, json={"occurrences": 2}, auth=CREDENTIALS).status_code == 403
    assert post(client, report()).status_code == 204
    assert client.post(read, json={"occurrences": 2}, headers=headers, auth=CREDENTIALS).status_code == 200
    assert list_reports(client)["reports"][0]["occurrences"] == 3
    assert client.post(read, json={"occurrences": 3}, headers=headers, auth=CREDENTIALS).status_code == 200
    assert list_reports(client)["count"] == 0
    assert post(client, report()).status_code == 204
    assert list_reports(client)["reports"][0]["occurrences"] == 4


def test_payload_cannot_include_account_or_private_values(incident):
    client, _ = incident
    assert post(client, report(), Origin="https://elsewhere.test").status_code == 403
    assert post(client, report(), Origin="https://[").status_code == 403
    assert client.post(RECEIVE, json=report()).status_code == 403
    assert post(client, report(user_id=str(uuid4()))).status_code == 422
    assert post(client, report(source="https://site.test/private.js?token=hidden")).status_code == 422
    assert post(client, report(message="private data")).status_code == 422
    assert client.post(RECEIVE, content=b"x" * 1025, headers={
        "Origin": ORIGIN, "Content-Type": "application/json",
    }).status_code == 413
    assert list_reports(client)["count"] == 0


def test_client_link_uses_native_actor_without_touching_activity(incident):
    client, factory = incident
    now = datetime.now(timezone.utc)
    identities = {}
    with factory() as db:
        for token in ("browser-error-first-session", "browser-error-second-session"):
            user = User()
            db.add(user)
            db.flush()
            identities[token] = str(user.id)
            db.add(AccountCredential(user_id=user.id, password_hash="fixture", issued_via="test"))
            db.add(AccountSession(
                user_id=user.id, token_hash=token_hash(token), password_version=1,
                expires_at=now + timedelta(hours=1),
            ))
        db.commit()
    assert post(client, report()).status_code == 204
    for token in identities:
        client.cookies.set(COOKIE_NAME, token, domain="site.test")
        assert post(client, report()).status_code == 204
    rows = list_reports(client)["reports"]
    assert {row["userId"] for row in rows} == {*identities.values(), None}
    assert {row["occurrences"] for row in rows} == {1}
    with factory() as db:
        assert all(row.last_seen_at is None for row in db.scalars(select(AccountSession)))


def test_guest_burst_does_not_hide_verified_incident(incident, monkeypatch):
    client, _ = incident
    monkeypatch.setattr(browser_errors, "READ_LIMIT", 1)
    monkeypatch.setattr(browser_errors, "MAX_GROUPS", 2)
    payload = browser_errors.Report.model_validate(report())
    actor = uuid4()
    browser_errors.record(payload, actor)
    for line in range(1, 50):
        browser_errors.record(browser_errors.Report.model_validate(report(line=line)), None)
    rows = list_reports(client)["reports"]
    assert len(rows) == 2
    assert {row["userId"] for row in rows} == {str(actor), None}


def test_one_verified_actor_cannot_fill_the_read_list(incident, monkeypatch):
    client, _ = incident
    monkeypatch.setattr(browser_errors, "READ_LIMIT", 4)
    monkeypatch.setattr(browser_errors, "READ_LIMIT_PER_USER", 2)
    monkeypatch.setattr(browser_errors, "GROUPS_PER_USER", 3)
    other, busy = uuid4(), uuid4()
    browser_errors.record(browser_errors.Report.model_validate(report()), other)
    for line in range(1, 8):
        browser_errors.record(browser_errors.Report.model_validate(report(line=line)), busy)
    diagnostics = list_reports(client)
    assert diagnostics["count"] == 4
    assert [row["userId"] for row in diagnostics["reports"]].count(str(busy)) == 2
    assert any(row["userId"] == str(other) for row in diagnostics["reports"])


def test_expiration_purges_quiet_journal_and_resets_recurrence(incident, monkeypatch):
    client, _ = incident
    monkeypatch.setattr(browser_errors, "time", lambda: 1_800_000_000)
    assert post(client, report()).status_code == 204
    assert post(client, report()).status_code == 204
    monkeypatch.setattr(browser_errors, "time", lambda: 1_800_000_000 + browser_errors.KEEP_SECONDS + 1)
    assert post(client, report()).status_code == 204
    assert list_reports(client)["reports"][0]["occurrences"] == 1
    browser_errors.clean_journal()
    with browser_errors.journal() as db:
        assert db.execute("SELECT COUNT(*) FROM browser_error_receipts").fetchone()[0] == 1


def test_full_owned_documents_load_reporter_but_preview_skips_it(incident):
    client, _ = incident
    tag = '<script src="/assets/browser-errors.js" referrerpolicy="no-referrer"></script>'
    assert tag in client.get("/").text
    assert tag in client.get("/lk").text
    assert tag in client.get("/apps/channel-bridge").text
    assert tag in client.get("/payments/robokassa/success").text
    assert tag not in client.get("/preview/homepage-release-candidate").text
    asset = client.get("/assets/browser-errors.js")
    assert asset.status_code == 200
    assert "unhandledrejection" in asset.text
