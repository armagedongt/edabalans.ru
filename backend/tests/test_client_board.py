import os
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.auth import require_admin
from app.client_board_routes import START, actual_dqs_dates
from app.database import Base, get_db
from app.main import app
from app.models import ClientNote, DqsState, Payment, User


def test_client_board_reads_real_payments_and_persists_followups(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'crm.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "timeboard.sqlite3"))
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
