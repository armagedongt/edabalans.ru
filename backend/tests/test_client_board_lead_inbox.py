import os
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.auth import require_admin
from app.client_board_routes import ACCOUNT_MANAGER_EMAIL, followup_store
from app.client_board_inbox import SCAN_SIZE, message_signal_key
from app.crm_history import EVIDENCE_SOURCE
from app.database import Base, get_db
from app.main import app
from app.models import ImportBatch, LegacyImportRecord, Payment, User, UserEmail


PATH = "/admin/client-board/api/lead-inbox"


def test_lead_inbox_filters_accounts_and_persists_exact_message(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'crm.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "followups.sqlite3"))
    with Session(engine) as db:
        db.execute(text("CREATE TABLE tg_bot_instances (id TEXT PRIMARY KEY, code TEXT)"))
        db.execute(text("CREATE TABLE tg_contacts (id TEXT PRIMARY KEY, user_id CHAR(32), bot_instance_id TEXT)"))
        db.execute(text(
            "CREATE TABLE tg_manual_messages (id TEXT PRIMARY KEY, contact_id TEXT, direction TEXT, "
            "status TEXT, body_source TEXT, created_at DATETIME)"
        ))
        db.execute(text("INSERT INTO tg_bot_instances VALUES ('t', 'test'), ('m', 'max')"))
        lead, lead_max, buyer, historic, owner, roster = [User(display_name=name) for name in
            ("Lead", "Second lead", "Buyer", "Historic buyer", "Owner", "Roster")]
        batch = ImportBatch(source=EVIDENCE_SOURCE)
        db.add_all((lead, lead_max, buyer, historic, owner, roster, batch))
        db.flush()
        db.add_all((
            Payment(user_id=buyer.id, source="test", product_name_raw="Example", payment_status="paid", amount=1500),
            LegacyImportRecord(import_batch_id=batch.id, user_id=historic.id, source=EVIDENCE_SOURCE,
                               source_row_number=1, row_hash="sale", status="archived", raw_payload={"state": "source_paid"}),
            UserEmail(user_id=owner.id, email_original=ACCOUNT_MANAGER_EMAIL, email_normalized=ACCOUNT_MANAGER_EMAIL, source="test"),
        ))
        for contact_id, user, bot_id in (
            ("lead-telegram", lead, "t"), ("lead-max", lead_max, "m"), ("buyer", buyer, "t"),
            ("historic", historic, "t"), ("owner", owner, "t"), ("roster", roster, "t"),
        ):
            db.execute(text("INSERT INTO tg_contacts VALUES (:contact, :uid, :bot)"), {
                "contact": contact_id, "uid": user.id.hex, "bot": bot_id,
            })
        lead_id, max_id, roster_id = map(str, (lead.id, lead_max.id, roster.id))
        stamp = "2026-12-10 08:15:00.000000"
        ids = [str(UUID(int=number)) for number in range(1, SCAN_SIZE + 3)]
        for index, message_id in enumerate(ids):
            db.execute(text("INSERT INTO tg_manual_messages VALUES (:id, :contact, 'in', 'received', 'Hello', :stamp)"),
                       {"id": message_id, "contact": "lead-max" if index % 2 else "lead-telegram", "stamp": stamp})
        forbidden = []
        for contact, direction in (
            ("buyer", "in"), ("historic", "in"), ("owner", "in"), ("roster", "in"),
            ("lead-telegram", "out"), ("missing", "in"),
        ):
            message_id = str(uuid4())
            forbidden.append(message_id)
            db.execute(text("INSERT INTO tg_manual_messages VALUES (:id, :contact, :direction, 'received', 'Ignore', :stamp)"),
                       {"id": message_id, "contact": contact, "direction": direction, "stamp": stamp})
        db.commit()

    def override_db():
        with Session(engine) as db:
            yield db

    client = TestClient(app)
    assert client.get(PATH).status_code == 401
    assert client.post(f"{PATH}/{ids[-1]}/handled").status_code == 401
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_admin] = lambda: "admin"
    try:
        with followup_store(write=True) as store:
            store.execute("INSERT INTO client_board_roster (user_id, mode) VALUES (?, ?)", (roster_id, "masterclass"))
        response = client.get(PATH)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        first = response.json()
        assert [row["id"] for row in first["rows"]] == list(reversed(ids[-20:]))
        for row in first["rows"]:
            expected = ("max", max_id) if ids.index(row["id"]) % 2 else ("telegram", lead_id)
            assert (row["platform"], row["user_id"]) == expected
        assert all(row["received_at"] == "2026-12-10T11:15:00+03:00" for row in first["rows"])
        second = client.get(PATH, params=first["next"]).json()
        assert [row["id"] for row in second["rows"]] == list(reversed(ids[-40:-20]))

        headers = {"X-Client-Board-Request": "1"}
        target_url = f"{PATH}/{ids[-1]}/handled"
        assert client.post(target_url).status_code == 403
        assert client.post(target_url, headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
        for message_id in forbidden:
            assert client.post(f"{PATH}/{message_id}/handled", headers=headers).status_code == 404
        assert client.post(target_url, headers=headers).status_code == 200
        assert client.post(target_url, headers=headers).status_code == 200
        assert client.get(PATH).json()["rows"][0]["id"] == ids[-2]
        with followup_store() as store:
            assert store.execute("SELECT COUNT(*) FROM client_board_signal_log").fetchone()[0] == 1
        with followup_store(write=True) as store:
            store.executemany("INSERT INTO client_board_ack VALUES (?,?)",
                              [(lead_id, message_signal_key(message_id)) for message_id in ids[2:-1]])
        processed = client.get(PATH).json()
        assert processed["rows"] == [] and processed["next"]
        remaining = client.get(PATH, params=processed["next"]).json()
        assert [row["id"] for row in remaining["rows"]] == list(reversed(ids[:2]))
        assert remaining["next"] is None
        with Session(engine) as db:
            assert db.scalar(text("SELECT COUNT(*) FROM tg_manual_messages")) == len(ids) + len(forbidden)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
