import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.auth import require_admin
from app.client_board_routes import ACCOUNT_MANAGER_EMAIL, BOARD_OWNER_TELEGRAM_IDS, START, actual_dqs_dates, card, followup_store
from app.database import Base, get_db
from app.main import app
from app.crm_history import EVIDENCE_SOURCE
from app.models import (
    AttributionEvent, ClientNote, CourseEvent, DqsState, ImportBatch, LegacyImportRecord, MasterclassDayProgress,
    MessengerAccount, OwnerPaymentNotification, Payment, Resource, TelegramTrackingEvent, User,
    UserAccess, UserEmail, UserPhone,
)


def test_board_course_dates_come_from_saved_events(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr("app.client_board_routes.eligible_user", lambda db, uid: db.get(User, uid))
    monkeypatch.setattr("app.client_board_routes.course_context_for_member", lambda *_: SimpleNamespace(days={
        1: {"title": "Первый"}, 2: {"title": "Второй"}, 3: {"title": "Третий"},
    }))
    monkeypatch.setattr("app.client_board_routes.course_day_can_open", lambda *_: (True, None))
    monkeypatch.setattr("app.client_board_routes.build_offers", lambda *_, **__: {"offers": []})
    opened = datetime(2026, 12, 4, 8, 15, tzinfo=timezone.utc)
    completed = opened + timedelta(hours=2)
    with Session(engine) as db:
        user = User()
        db.add(user)
        db.flush()
        db.add_all([
            MasterclassDayProgress(user_id=user.id, day_number=1, first_opened_at=opened, completed_at=completed),
            MasterclassDayProgress(user_id=user.id, day_number=2, first_opened_at=completed),
        ])
        db.flush()
        days = json.loads(card(user.id, db=db).body)["days"]
    assert [(day["opened_at"], day["completed_at"]) for day in days] == [
        ("2026-12-04T11:15:00+03:00", "2026-12-04T13:15:00+03:00"),
        ("2026-12-04T13:15:00+03:00", None),
        (None, None),
    ]
    assert days[0]["stage"] == "complete"
    assert days[2]["stage"] == "open" and not days[2]["opened"]



def test_current_offers_use_the_readonly_account_placement_and_explain_progress(monkeypatch):
    from app.client_board_routes import board_current_offers

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    calls = []

    def account_catalog(db, user, placement, **kwargs):
        focus = kwargs.get("focus_product_code")
        calls.append((user.id, placement, kwargs["readonly"], focus))
        started = db.scalar(select(MasterclassDayProgress.id).where(MasterclassDayProgress.user_id == user.id))
        return {
            "stage": "standard" if started else "early",
            "stage_name": "Итоговые цены" if started else "Стартовая скидка",
            "expires_at": None if started else "2026-12-14T08:00:00+00:00",
            "product_presentations": {"recipes": {"name": "Система рецептов"}, "discussion": {"name": "Обсуждения"}},
            "focusable_product_codes": ["recipes"],
            "offers": [{"title": "Система рецептов", "items": ["recipes"], "composition": "single", "price": 3000}]
            if focus else [{"title": "Комплект", "items": ["recipes", "discussion"], "composition": "bundle", "price": 4000}],
        }

    monkeypatch.setattr("app.client_board_routes.build_offers", account_catalog)
    with Session(engine) as db:
        buyer, lead = User(), User()
        course = Resource(code="ACCESS_MASTERCLASS", name="Мастер-класс")
        db.add_all([buyer, lead, course])
        db.flush()
        db.add(UserAccess(user_id=buyer.id, resource_id=course.id, source="manual", granted_at=datetime.now(timezone.utc)))
        db.flush()
        lead_data = json.loads(board_current_offers(lead.id, db=db).body)
        assert lead_data == {"offers": [], "reason": "Нет действующего доступа к Мастер-классу."}
        data = json.loads(board_current_offers(buyer.id, db=db).body)
        assert "Первый день ещё не открыт" in data["reason"]
        assert data["offers"] == [
            {"title": "Комплект", "items": ["Система рецептов", "Обсуждения"],
             "package": True, "amount": 4000, "expires": "2026-12-14T08:00:00+00:00"},
            {"title": "Система рецептов", "items": ["Система рецептов"],
             "package": False, "amount": 3000, "expires": "2026-12-14T08:00:00+00:00"},
        ]
        assert not data["final"]
        assert calls == [(buyer.id, "offers-hub", True, None), (buyer.id, "offers-hub", True, "recipes")]
        db.add(MasterclassDayProgress(user_id=buyer.id, day_number=1))
        db.flush()
        final = json.loads(board_current_offers(buyer.id, db=db).body)
        assert final["reason"] is None and final["final"]
        assert all(offer["expires"] is None for offer in final["offers"])
        buyer.access_review_status = "pending"
        pending = json.loads(board_current_offers(buyer.id, db=db).body)
        assert not pending["offers"] and "на сверке" in pending["reason"]


def test_client_board_reads_real_payments_and_persists_followups(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'crm.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "timeboard.sqlite3"))
    monkeypatch.setattr("app.client_board_records.get_settings", lambda: type("Settings", (), {"app_auth_secret": "local-board-test-secret"})())
    with Session(engine) as db:
        buyer, old, another, probe, legacy, lead = [
            User(display_name=x) for x in ("Buyer", "Old", "Another", "Probe", "Archive only", "No purchase")
        ]
        course = Resource(code="ACCESS_STRENGTH", name="Курс тренировок")
        dqs = Resource(code="dqs", name="DQS")
        db.add_all([buyer, old, another, probe, legacy, lead, course, dqs])
        db.flush()
        ids = [str(x.id) for x in (buyer, old, another, probe)]
        legacy_id = str(legacy.id)
        lead_id = str(lead.id)
        db.add_all([
            UserEmail(user_id=old.id, email_original="main@example.test", email_normalized="main@example.test",
                      source="test"),
            UserEmail(user_id=old.id, email_original="alias@example.test", email_normalized="alias@example.test",
                      is_primary=False, source="test"),
            MessengerAccount(user_id=old.id, platform="max", username="archive_example", platform_user_id="12345678",
                             source="test"),
            UserPhone(user_id=old.id, phone_original="+7 999 123-45-67", phone_normalized="+79991234567", source="test"),
        ])
        for user, when, amount, code in (
            (buyer, START, 16800, None), (buyer, START-timedelta(days=1), 100, None),
            (old, START-timedelta(minutes=1), 10000, None),
            (another, START+timedelta(seconds=5), 5900, None),
            (probe, START+timedelta(seconds=5), 100, "robokassa.live.probe"),
        ):
            db.add(Payment(user_id=user.id, source="robokassa", product_name_raw="Example",
                           payment_status="paid", amount=amount, paid_at=when, price_entry_code=code))
        db.flush()
        payment = db.scalar(select(Payment).where(Payment.user_id == buyer.id, Payment.paid_at == START))
        db.add(UserAccess(user_id=buyer.id, resource_id=course.id, source_payment_id=payment.id,
                          source="purchase", granted_at=START))
        batch = ImportBatch(source=EVIDENCE_SOURCE, status="completed")
        db.add(batch)
        db.flush()
        db.add(LegacyImportRecord(
            import_batch_id=batch.id, user_id=buyer.id, source=EVIDENCE_SOURCE, source_row_number=1,
            row_hash="receipt", status="archived", raw_payload={"data": {"amount": "5000"}},
        ))
        db.add(LegacyImportRecord(
            import_batch_id=batch.id, user_id=legacy.id, source=EVIDENCE_SOURCE, source_row_number=2,
            row_hash="legacy-sale", status="archived",
            raw_payload={"state": "source_paid", "data": {"amount": "5000", "paid_at": "2025-01-03"}},
        ))
        db.add(LegacyImportRecord(
            import_batch_id=batch.id, source=EVIDENCE_SOURCE, source_row_number=3,
            row_hash="unassigned-sale", status="archived", raw_payload={"state": "source_paid"},
        ))
        db.add(Payment(source="robokassa", product_name_raw="Unassigned", payment_status="paid",
                       amount=5000, paid_at=START))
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
    queue_request = client.get(base + "/?view=reconciliation", follow_redirects=False)
    assert parse_qs(urlsplit(queue_request.headers["location"]).query)["next"] == [base + "/?view=reconciliation"]
    old_queue = client.get("/crm?view=reconciliation", follow_redirects=False)
    archive = client.get("/admin/client-board/?view=reconciliation&status=archive", follow_redirects=False)
    assert "status%3Darchive" in archive.headers["location"]
    old_search = client.get("/crm?people=leads&q=ivan", follow_redirects=False)
    assert old_search.headers["location"] == "/admin/client-board/?view=leads&q=ivan"
    assert old_queue.headers["location"] == base + "/?view=reconciliation"
    for old_url, target_view in (("/crm?people=leads", "leads"), ("/crm?view=payments", "sales"),
                                 ("/crm?create=1", "create")):
        redirect = client.get(old_url, follow_redirects=False)
        assert redirect.headers["location"] == base + "/?view=" + target_view
    assert client.get(base + "/static/app.js").status_code == 401
    assert client.get(base + "/api").status_code == 401
    assert client.get(base + "/api/leads").status_code == 401
    app.dependency_overrides[require_admin] = lambda: "admin"
    api = base + "/api"
    target = api + "/" + ids[0]
    headers = {"X-Client-Board-Request": "1"}
    try:
        result = client.get(api)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        clients = {x["id"]: x for x in result.json()["clients"]}
        assert set(clients) == {ids[0], ids[2]}
        for key in ("alias@example.test", "@archive_example", "+79991234567"):
            result = client.get("/admin/api/users", params={"q": key, "buyer_kind": "all"})
            assert [item["id"] for item in result.json()] == [ids[1]]
        buyers = client.get("/admin/api/users?buyer_kind=buyers&include_historical=true&q=Archive+only").json()
        assert [(row["id"], row["purchase_count"], row["historical_purchase"]) for row in buyers] == [(legacy_id, 0, True)]
        compact = client.get("/admin/api/users?compact=true&include_historical=true&q=Archive+only").json()
        assert compact == [{"id": legacy_id, "display_name": "Archive only", "email": None,
                            "telegram": None, "buyer": True}]
        assert client.get("/admin/api/users?compact=true&buyer_kind=non_buyers&include_historical=true&q=Archive+only").json() == []
        leads = client.get("/admin/api/users?compact=true&buyer_kind=non_buyers&include_historical=true").json()
        assert [(row["id"], row["buyer"]) for row in leads] == [(lead_id, False)]
        assert client.get(api).json()["leadCount"] == 1
        board_leads = client.get(api + "/leads").json()
        assert [(row["id"], row["buyer"]) for row in board_leads] == [(lead_id, False)]
        saved_search = client.get(api + "/leads", params={"q": "Archive only", "buyer_kind": "all"}).json()
        assert [(row["id"], row["buyer"]) for row in saved_search] == [(legacy_id, True)]
        old_buyer = client.get(api + "/leads", params={"q": "alias@example.test", "buyer_kind": "all"}).json()
        assert [(row["id"], row["total"]) for row in old_buyer] == [(ids[1], 10000)]
        assert saved_search[0]["total"] is None

        first = client.get("/admin/api/users?compact=true&limit=1").json()
        second = client.get("/admin/api/users?compact=true&limit=1&offset=1").json()
        assert len(first) == len(second) == 1 and first[0]["id"] != second[0]["id"]
        assert client.get("/admin/api/users?buyer_kind=non_buyers&include_historical=true&q=Archive+only").json() == []
        sales = client.get("/admin/api/crm/reconciliation/purchases?q=Archive").json()
        assert [(row["owner"], row["data"]["amount"]) for row in sales["rows"]] == [(legacy_id, "5000")]
        assert clients[ids[0]]["total"] == 16900
        card = client.get(target).json()
        assert [p["amount"] for p in card["payments"]] == [16800,100]
        assert card["historicalSources"] == [{"data": {"amount": "5000"}}]
        notice = clients[ids[0]]["milestones"][0]
        assert notice["kind"] == "payment"
        assert notice["title"] == "Уточнить назначение оплаты"
        ack = {"action": "ack", "key": notice["id"], "label": "Not the official label"}
        assert client.post(api + "/" + ids[2], json=ack, headers=headers).status_code == 422
        assert client.post(target, json=ack, headers=headers).status_code == 200
        buyer_card = next(x for x in client.get(api).json()["clients"] if x["id"] == ids[0])
        assert buyer_card["milestones"] == []
        assert buyer_card["handledMilestones"][0]["title"] == notice["title"]

        matrix = target + "/accesses"
        before = client.get(matrix).json()
        assert before["apps"]["strength"]["entitled"]
        assert not before["apps"]["strength"]["can_clear_right"]
        protect_purchase = {"code": "strength", "level": 1, "enabled": False}
        assert client.post(matrix, json=protect_purchase, headers=headers).status_code == 422
        open_app = {"code": "dqs", "level": 2, "enabled": True}
        assert client.post(matrix, json=open_app).status_code == 403
        lead_matrix = api + "/" + lead_id + "/accesses"
        assert not client.get(lead_matrix).json()["apps"]["dqs"]["entitled"]
        lead_access = client.post(lead_matrix, json=open_app, headers=headers)
        assert lead_access.status_code == 200 and lead_access.json()["apps"]["dqs"]["start_open"]
        assert client.get(api + "/" + lead_id).status_code == 404
        opened = client.post(matrix, json=open_app, headers=headers).json()["apps"]["dqs"]
        assert opened["entitled"] and opened["start_open"] and opened["can_clear_right"]
        assert opened["can_clear_start"]
        disabled = client.post(matrix, json={**open_app, "level": 1, "enabled": False}, headers=headers).json()
        assert not disabled["apps"]["dqs"]["entitled"]
        regrant = {"code": "dqs", "level": 1, "enabled": True}
        resumed = client.post(matrix, json=regrant, headers=headers).json()["apps"]["dqs"]
        assert resumed["entitled"] and not resumed["start_open"]

        open_course = {"code": "ACCESS_STRENGTH", "level": 3, "enabled": True}
        updated = client.post(matrix, json=open_course, headers=headers).json()
        course = next(x for x in updated["courses"] if x["resource_code"] == "ACCESS_STRENGTH")
        assert course["entitled"] and course["start_open"] and course["all_lessons_open"]
        updated = client.post(matrix, json={**open_course, "level": 2, "enabled": False}, headers=headers).json()
        course = next(x for x in updated["courses"] if x["resource_code"] == "ACCESS_STRENGTH")
        assert course["entitled"] and not course["start_open"] and not course["all_lessons_open"]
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
        board_note = client.get(target).json()["notes"][0]
        assert board_note["editable"] is True
        note_url = f"/admin/api/users/{ids[0]}/notes/{board_note['id']}"
        edit = {"body": "Уточнённая заметка", "previous_body": board_note["body"]}
        assert client.patch(note_url, json=edit).status_code == 403
        assert client.patch(note_url, json=edit, headers=headers).status_code == 200
        assert client.patch(note_url, json=edit, headers=headers).status_code == 200
        assert client.patch(note_url, json={**edit, "body": "Устаревшая правка"}, headers=headers).status_code == 409
        other_url = f"/admin/api/users/{lead_id}/notes/{board_note['id']}"
        assert client.patch(other_url, json=edit, headers=headers).status_code == 404
        assert client.get(target).json()["notes"][0]["body"] == edit["body"]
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
        buyer_card = next(x for x in client.get(api).json()["clients"] if x["id"] == ids[0])
        assert not buyer_card["archived"]
        assert buyer_card["milestones"][0]["id"] != notice["id"]
        assert buyer_card["handledMilestones"][0]["title"] == notice["title"]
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

def test_board_leads_include_owner_and_keep_roster_separate(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'lead-board.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "timeboard.sqlite3"))
    (tmp_path / "crm-board-owner-emails.txt").write_text(" OWNER-ALIAS@example.test " + chr(10), encoding="utf-8")
    with Session(engine) as db:
        owner, owner_telegram, owner_alias, recent, earlier, unknown, confirmed, estimated = [User(display_name=name) for name in (
            "Owner", "Owner second", "Owner alias", "Recent lead", "Earlier lead", "Unknown start", "Confirmed card", "Estimated only",
        )]
        db.add_all((owner, owner_telegram, owner_alias, recent, earlier, unknown, confirmed, estimated))
        db.flush()
        db.add_all((
            MessengerAccount(user_id=owner.id, platform="telegram", platform_user_id=BOARD_OWNER_TELEGRAM_IDS[0],
                             source="test"),
            UserEmail(user_id=owner.id, email_original=ACCOUNT_MANAGER_EMAIL, email_normalized=ACCOUNT_MANAGER_EMAIL,
                      source="test"),
            MessengerAccount(user_id=owner_telegram.id, platform="telegram", platform_user_id=BOARD_OWNER_TELEGRAM_IDS[1],
                             source="test"),
            UserEmail(user_id=owner_alias.id, email_original="owner-alias@example.test",
                      email_normalized="owner-alias@example.test", source="test"),
            UserEmail(user_id=unknown.id, email_original="owner-alias1@example.test",
                      email_normalized="owner-alias1@example.test", source="test"),
            MessengerAccount(user_id=recent.id, platform="max", platform_user_id="recorded-recent",
                             source="test", main_scenario_seen_at=START + timedelta(days=2)),
            MessengerAccount(user_id=earlier.id, platform="telegram", platform_user_id="recorded-earlier",
                             username="example_lead", source="test"),
            TelegramTrackingEvent(user_id=earlier.id, event_type="start_first", occurred_at=START),
            AttributionEvent(user_id=recent.id, event_type="first_seen", utm_source="example-source", occurred_at=START),
            CourseEvent(user_id=recent.id, course_code="intensive", event_key="article-end",
                        event_type="intensive_onepage_end", occurred_at=START),
            TelegramTrackingEvent(user_id=earlier.id, event_type="homepage_observation", occurred_at=START),
            Payment(user_id=owner.id, source="robokassa", product_name_raw="Example", payment_status="paid",
                    amount=1500, paid_at=START),
            Payment(user_id=estimated.id, source="robokassa", product_name_raw="Example", payment_status="paid",
                    amount=900, amount_is_estimated=True, paid_at=START - timedelta(days=1)),
        ))
        owner_id = str(owner.id)
        owners = {str(owner.id), str(owner_telegram.id)}
        recent_id, earlier_id, unknown_id, confirmed_id = map(str, (recent.id, earlier.id, unknown.id, confirmed.id))
        db.commit()

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[require_admin] = lambda: "admin"
    api = "/admin/client-board/api"
    client = TestClient(app, base_url="https://testserver")
    try:
        with followup_store(write=True) as store:
            store.execute("INSERT INTO client_board_roster (user_id, mode) VALUES (?, ?)", (confirmed_id, "masterclass"))
        roster = client.get(api).json()
        assert roster["leadCount"] == 5
        assert [row["id"] for row in roster["clients"]] == [confirmed_id]
        first = client.get(api + "/leads", params={"limit": 1})
        assert first.headers["cache-control"] == "no-store"
        assert len(first.json()) == 1
        lead = first.json()[0]
        assert lead["id"] == recent_id
        assert lead["first_source"] == "example-source"
        assert lead["stage"] == "Дошёл до конца статьи"
        assert lead["contacts"]["max"]["id"] == "recorded-recent"
        second = client.get(api + "/leads", params={"offset": 1}).json()
        assert second[0]["id"] == earlier_id
        assert {row["id"] for row in second[1:]} == owners | {unknown_id}
        assert {row["id"] for row in second if row["owner"]} == owners
        assert next(row for row in second if row["id"] == owner_id)["buyer"] is True
        assert second[0]["stage"] == "Открыл главную"
        assert second[-1]["first_bot_start"] is None
        owner_matches = client.get(api + "/leads", params={"buyer_kind": "all", "q": "Owner"}).json()
        assert {row["id"] for row in owner_matches} == owners | {unknown_id}
        old_registry = client.get("/admin/api/users", params={"q": "Owner"}).json()
        new_registry = client.get("/admin/api/users", params={"q": "Owner", "compact": True, "include_historical": True}).json()
        assert {row["id"] for row in old_registry} == {row["id"] for row in new_registry}
        assert owner_id in {row["id"] for row in new_registry}
        # The general administrator's course editor remains a separate existing workflow.
        assert client.get(api + "/" + owner_id + "/accesses").status_code == 404
        course_access = client.get(f"/admin/api/users/{owner_id}/course-accesses")
        assert course_access.status_code == 200 and isinstance(course_access.json()["courses"], list)
        estimate = client.get(api + "/leads", params={"buyer_kind": "all", "q": "Estimated only"}).json()[0]
        assert estimate["buyer"] is True and estimate["total"] is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

def test_create_client_with_courses_and_optional_email(tmp_path, monkeypatch):
    from app.account_security import verify_password
    from app.application_access_service import application_access_state
    from app.config import get_settings
    from app.models import AccountCredential, AccountOnboarding, Payment, UserCoursePolicy

    engine = create_engine(f"sqlite:///{(tmp_path / 'create-client.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            Resource(code="ACCESS_MASTERCLASS", name="Мастер-класс"),
            Resource(code="ACCESS_RECIPES", name="Система рецептов"),
            Resource(code="ACCESS_STRENGTH", name="Курс тренировок"),
            Resource(code="dqs", name="Баланс продуктовых категорий"),
            Resource(code="strength", name="Силовые тренировки"),
        ])
        owner = User()
        db.add(owner)
        db.flush()
        db.add(MessengerAccount(user_id=owner.id, platform="telegram", platform_user_id="111222333",
                                username="existing_contact", source="test"))
        db.commit()

    def db_override():
        with Session(engine) as db:
            yield db

    settings = get_settings().model_copy(update={
        "app_auth_secret": "local-test-password-secret",
        "smtp_host": "smtp.example.test",
        "smtp_from_email": "sender@example.test",
        "account_email_worker_enabled": True,
    })
    monkeypatch.setitem(app.dependency_overrides, get_db, db_override)
    monkeypatch.setitem(app.dependency_overrides, require_admin, lambda: "test-admin")
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    client = TestClient(app, base_url="https://testserver")
    path = "/admin/api/users"
    headers = {"X-Client-Board-Request": "1"}
    submitted = {
        "email": "Example@Example.test",
        "telegram": "@contact_example",
        "max": "123456789",
        "delivery": "copy",
        "course_ranks": {"ACCESS_MASTERCLASS": 3, "ACCESS_RECIPES": 1, "ACCESS_STRENGTH": 2},
        "application_ranks": {"dqs": 1, "strength": 2},
    }

    assert client.post(path, json=submitted).status_code == 403
    assert client.post(path, json=submitted, headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    copy_settings = settings.model_copy(update={"account_email_worker_enabled": False})
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: copy_settings)
    no_mail = client.post(path, json={**submitted, "delivery": "email"}, headers=headers)
    assert no_mail.status_code == 409
    duplicate_contact = client.post(path, json={**submitted, "telegram": "@Existing_Contact"}, headers=headers)
    assert duplicate_contact.status_code == 409
    assert "Контакт мессенджера уже есть" in duplicate_contact.json()["detail"]
    created = client.post(path, json=submitted, headers=headers)
    assert created.status_code == 200, created.text
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    user_id = UUID(body["user_id"])
    assert body["login"] == "example@example.test"
    assert body["email_status"] == "not_requested"
    assert body["account_url"] == settings.account_public_url
    assert client.post(path, json=submitted, headers=headers).status_code == 409

    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    failed = client.post(path, headers=headers, json={
        "email": "rollback@example.test",
        "course_ranks": {"ACCESS_MASTERCLASS": 1, "ACCESS_CALORIES": 2},
        "delivery": "email",
    })
    assert failed.status_code == 409
    bad_application = client.post(path, headers=headers, json={
        "email": "rollback-app@example.test",
        "course_ranks": {"ACCESS_MASTERCLASS": 1},
        "application_ranks": {"dqs": 1, "strength": 2, "metabolism": 2},
        "delivery": "email",
    })
    assert bad_application.status_code == 409
    mailed = client.post(path, json={"email": "mail@example.test", "delivery": "email"}, headers=headers)
    assert mailed.status_code == 200
    assert mailed.json()["email_status"] == "queued"

    with Session(engine) as db:
        assert db.get(User, user_id).display_name is None
        credential = db.get(AccountCredential, user_id)
        assert verify_password(body["password"], credential.password_hash, settings.app_auth_secret)
        assert db.scalar(select(ClientNote.body).where(ClientNote.user_id == user_id)).splitlines()[1:] == [
            "Telegram: @contact_example", "MAX: 123456789",
        ]
        assert db.scalar(select(MessengerAccount.id).where(MessengerAccount.user_id == user_id)) is None
        grants = db.execute(select(UserAccess, Resource.code).join(Resource).where(UserAccess.user_id == user_id)).all()
        assert {code for _, code in grants} == {"ACCESS_MASTERCLASS", "ACCESS_RECIPES", "ACCESS_STRENGTH", "dqs"}
        assert all(access.source == "manual_admin" and access.source_payment_id is None for access, _ in grants)
        policies = dict(db.execute(select(Resource.code, UserCoursePolicy).join(UserCoursePolicy, UserCoursePolicy.resource_id == Resource.id)
                                   .where(UserCoursePolicy.user_id == user_id)).all())
        assert (policies["ACCESS_MASTERCLASS"].start_mode, policies["ACCESS_MASTERCLASS"].unlock_mode) == (
            "open", "fully_unlocked",
        )
        assert policies["ACCESS_RECIPES"].start_mode == "auto"
        assert application_access_state(db, user_id, "dqs")["entitled"]
        assert not application_access_state(db, user_id, "dqs")["start_open"]
        assert application_access_state(db, user_id, "strength")["start_open"]
        assert application_access_state(db, user_id, "strength")["manual_start_open"]
        assert db.scalar(select(Payment.id)) is None
        assert db.scalar(select(UserEmail.id).where(UserEmail.email_normalized == "rollback@example.test")) is None
        assert db.scalar(select(UserEmail.id).where(UserEmail.email_normalized == "rollback-app@example.test")) is None
        assert set(db.scalars(select(UserAccess.user_id))) == {user_id}
        queue = db.scalars(select(AccountOnboarding)).all()
        assert [(str(row.user_id), row.delivery_mode) for row in queue] == [
            (mailed.json()["user_id"], "direct_password"),
        ]
