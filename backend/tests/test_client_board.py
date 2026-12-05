import os
from datetime import datetime, timedelta, timezone
from uuid import UUID
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.auth import require_admin
from app.client_board_routes import START, actual_dqs_dates
from app.database import Base, get_db
from app.main import app
from app.models import ClientNote, DqsState, OwnerPaymentNotification, Payment, User


def test_client_board_reads_real_payments_and_persists_followups(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'crm.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "timeboard.sqlite3"))
    monkeypatch.setattr("app.client_board_records.get_settings", lambda: type("Settings", (), {"app_auth_secret": "local-board-test-secret"})())
    with Session(engine) as db:
        buyer, old, another, probe = [User(display_name=x) for x in ("Buyer", "Old", "Another", "Probe")]
        db.add_all([buyer, old, another, probe])
        db.flush()
        ids = [str(x.id) for x in (buyer, old, another, probe)]
        for user, when, amount, code in (
            (buyer, START, 16800, None), (buyer, START-timedelta(days=1), 100, None),
            (old, START-timedelta(minutes=1), 10000, None),
            (another, START+timedelta(seconds=5), 5900, None),
            (probe, START+timedelta(seconds=5), 100, "robokassa.live.probe"),
        ):
            db.add(Payment(user_id=user.id, source="robokassa", product_name_raw="Example",
                           payment_status="paid", amount=amount, paid_at=when, price_entry_code=code))
        db.commit()

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    client = TestClient(app, base_url="https://testserver")
    base = "/admin/client-board"
    assert client.get(base + "/", follow_redirects=False).status_code == 303
    requested = client.get(base + "/?user=" + ids[0], follow_redirects=False)
    assert parse_qs(urlsplit(requested.headers["location"]).query)["next"] == [base + "/?user=" + ids[0]]
    assert client.get(base + "/static/app.js").status_code == 401
    assert client.get(base + "/api").status_code == 401
    app.dependency_overrides[require_admin] = lambda: "admin"
    api = base + "/api"
    target = api + "/" + ids[0]
    headers = {"X-Client-Board-Request": "1"}
    try:
        result = client.get(api)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        clients = {x["id"]: x for x in result.json()["clients"]}
        assert set(clients) == {ids[0], ids[2]}
        assert clients[ids[0]]["total"] == 16900
        assert [p["amount"] for p in client.get(target).json()["payments"]] == [16800,100]
        body = {"action":"remind","label":"Contact","date":"2026-12-09"}
        assert client.post(target,json=body).status_code == 403
        assert client.post(target,json=body,headers=headers).status_code == 200
        dashboard = client.get(api).json()
        item = next(x for x in dashboard["clients"] if x["id"] == ids[0])
        task_id = item["tasks"][0]["id"]
        assert item["tasks"][0]["label"] == "Contact"
        assert client.post(api+"/"+ids[2], json={"action":"done","id":task_id},headers=headers).status_code == 404
        assert client.post(target,json={"action":"note","label":"Meeting","body":"Agreed next contact"},headers=headers).status_code == 200
        with Session(engine) as db:
            assert db.scalar(select(ClientNote)).body == "Meeting\nAgreed next contact"
        material = {"kind": "diary", "title": "Original", "body": " exact\ntext ", "summary": ""}
        saved = client.post(target + "/materials", json=material, headers=headers)
        assert saved.status_code == 200, saved.text
        record_id = saved.json()["id"]
        assert "body" not in client.get(target + "/materials").json()[0]
        record = target + "/materials/" + record_id
        assert client.get(record).json()["body"] == " exact\ntext "
        assert client.get(api + "/" + ids[2] + "/materials/" + record_id).status_code == 404
        assert client.post(record + "/summary", json={"summary": "Brief"}, headers=headers).status_code == 200
        assert client.get(target + "/materials").json()[0]["summary"] == "Brief"
        audio_body = b"OggS\x00board-audio-test"
        audio = client.post(target + "/materials/audio", content=audio_body,
                            headers={**headers, "X-Client-Board-Filename": "voice.ogg"})
        assert audio.status_code == 200, audio.text
        audio_link = "/materials/" + audio.json()["id"] + "/audio"
        downloaded = client.get(target + audio_link)
        assert downloaded.content == audio_body
        assert downloaded.headers["content-disposition"].startswith("attachment;")
        assert client.get(api + "/" + ids[2] + audio_link).status_code == 404
        with Session(engine) as db:
            payment = db.scalar(select(Payment).where(Payment.user_id==UUID(ids[0]), Payment.amount==16800))
            db.add_all([OwnerPaymentNotification(payment_id=payment.id, event_kind=kind, message_text="private")
                        for kind in ("paid", "masterclass_feedback")])
            db.commit()
        assert [x["title"] for x in client.get(api).json()["paymentNotifications"]] == ["Оплата получена"]
        assert client.post(target,json={"action":"archive"},headers=headers).status_code == 200
        assert next(x for x in client.get(api).json()["clients"] if x["id"]==ids[0])["archived"]
        with Session(engine) as db:
            db.add(Payment(user_id=UUID(ids[0]), source="robokassa", product_name_raw="New",
                           payment_status="paid", amount=200, paid_at=datetime.now(timezone.utc)+timedelta(seconds=4)))
            db.commit()
        assert not next(x for x in client.get(api).json()["clients"] if x["id"]==ids[0])["archived"]
        assert client.post(target,json={"action":"done","id":task_id},headers=headers).status_code == 200
        assert next(x for x in client.get(api).json()["clients"] if x["id"]==ids[0])["tasks"][0]["done"]
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_admin, None)


def test_dqs_counts_days_with_actual_portions():
    state = DqsState(start_date="2026-12-01", days={"1":{"p":[0,0]},"3":{"p":[0,2]},"4":{"p":[0.5]},"x":{"p":[1]}})
    assert actual_dqs_dates(state) == ["2026-12-03","2026-12-04"]


def test_dqs_ignores_out_of_range_calendar_days():
    state = DqsState(start_date="9999-12-31", days={"1": {"p": [1]}, "2": {"p": [1]}})
    assert actual_dqs_dates(state) == ["9999-12-31"]
