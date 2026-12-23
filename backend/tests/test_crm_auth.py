import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@127.0.0.1:5432/test",
)
os.environ.setdefault("ADMIN_USERNAME", "admin@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.application_access_service import application_access_state, application_matrix_state, set_manual_application_start  # noqa: E402
from app.crm_service import user_detail  # noqa: E402
from app.models import AccountCredential, AdminAppEdit, AttributionEvent, CourseEvent, ImportBatch, LegacyImportRecord, MessengerAccount, Payment, Resource, TelegramTrackingEvent, User, UserAccess, UserEmail  # noqa: E402

get_settings.cache_clear()

from app.main import app  # noqa: E402


def make_client() -> TestClient:
    return TestClient(app, base_url="https://app.edabalans.ru")


def test_crm_requires_authentication() -> None:
    response = make_client().get("/crm", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/client-board/?view=registry"
    login = make_client().get(response.headers["location"], follow_redirects=False)
    assert login.status_code == 303 and login.headers["location"].startswith("/admin?next=")


@pytest.mark.parametrize(("query", "expected"), [
    ("view=payments&q=invoice&product_code=demo&date_from=2026-01-01&date_to=2026-12-01&amount_kind=all&offset=50&snapshot_at=2026-12-01T10%3A00%3A00Z",
     {"view": "sales", "q": "invoice", "product_code": "demo", "date_from": "2026-01-01",
      "date_to": "2026-12-01", "amount_kind": "all", "offset": "50", "snapshot_at": "2026-12-01T10:00:00Z"}),
    ("view=tags&q=sample&category=source&status=", {"view": "tags", "q": "sample", "category": "source", "status": ""}),
    ("view=reconciliation&status=archive&category=purchase", {"view": "reconciliation", "status": "archive", "category": "purchase"}),
    ("view=reconciliation&user=AAAAAAAA-0000-4000-8000-000000000001&status=archive&category=purchase", {"view": "history", "user": "aaaaaaaa-0000-4000-8000-000000000001", "from": "reconciliation", "status": "archive", "category": "purchase"}),
    ("people=leads&q=sample&view=payments", {"view": "leads", "q": "sample"}),
    ("view=access", {"view": "access-review"}),
    ("create=1", {"view": "create"}),
])
def test_legacy_crm_redirect_preserves_supported_board_parameters(query, expected) -> None:
    client = make_client()
    response = client.get("/crm?" + query, follow_redirects=False)
    target = urlsplit(response.headers["location"])
    assert response.status_code == 303
    assert target.path == "/admin/client-board/"
    assert parse_qs(target.query, keep_blank_values=True) == {key: [value] for key, value in expected.items()}

    login = client.get(response.headers["location"], follow_redirects=False)
    assert login.status_code == 303
    next_page = parse_qs(urlsplit(login.headers["location"]).query)["next"][0]
    assert urlsplit(next_page).path == target.path
    assert parse_qs(urlsplit(next_page).query, keep_blank_values=True) == parse_qs(target.query, keep_blank_values=True)


def test_legacy_crm_guest_returns_to_same_card_or_search() -> None:
    client = make_client()
    user_id = "aaaaaaaa-0000-4000-8000-000000000001"
    response = client.get("/crm?user=" + user_id.upper() + "&q=two+words&unused=1", follow_redirects=False)
    assert response.status_code == 303
    target = urlsplit(response.headers["location"])
    assert target.path == "/admin/client-board/"
    assert parse_qs(target.query) == {"user": [user_id], "q": ["two words"], "from": ["registry"]}
    login = client.get(response.headers["location"], follow_redirects=False)
    assert parse_qs(urlsplit(login.headers["location"]).query)["next"] == [response.headers["location"]]

    for path, expected in (("/crm?q=two+words", {"view": ["registry"], "q": ["two words"]}),
                           ("/crm?user=" + user_id, {"user": [user_id], "from": ["registry"]})):
        redirect = client.get(path, auth=("admin@example.com", "test-admin-password"), follow_redirects=False)
        assert redirect.status_code == 303
        assert parse_qs(urlsplit(redirect.headers["location"]).query) == expected
        page = client.get(redirect.headers["location"], auth=("admin@example.com", "test-admin-password"))
        assert page.status_code == 200 and "/admin/client-board/static/app.js" in page.text


def test_crm_reconciliation_endpoints_require_admin() -> None:
    client = make_client()
    path = "/admin/api/crm/reconciliation"
    assert client.get(path).status_code == 401
    assert client.get(path + "/archive").status_code == 401
    assert client.post(path, json={"caption": "Example"}).status_code == 401
    assert client.patch(path + "/00000000-0000-0000-0000-000000000001",
                        json={"state": "closed", "version": 0}).status_code == 401


def test_user_detail_opens_and_marks_an_unmapped_historical_tariff() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(display_name="CRM test")
        db.add(user)
        db.flush()
        db.add(
            Payment(
                user_id=user.id,
                source="test",
                external_order_id="unmapped-tariff",
                product_name_raw="Historical import",
                payment_status="paid",
            )
        )
        db.commit()

        detail = user_detail(db, user.id)

    assert detail is not None
    assert detail["payments"][0]["tariff"] == "Загружено · тариф не определён"


def test_user_detail_reports_observed_article_and_homepage_and_ad():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        lead = User(display_name="Lead")
        other = User(display_name="Other")
        db.add_all([lead, other]); db.flush()
        db.add_all([
            AttributionEvent(user_id=lead.id,event_type="first_seen",utm_source="yandex",utm_campaign="rsya_article_202612",utm_content="123456"),
            MessengerAccount(user_id=lead.id,platform="max",platform_user_id="987",source="test"),
            MessengerAccount(user_id=other.id,platform="telegram",platform_user_id="987",source="test"),
            TelegramTrackingEvent(telegram_user_id="987",event_type="channel_entry_open",metadata_json={"messenger":"max","source":"yandex","raw_query":{"utm_campaign":"rsya_article_202612","utm_content":"123456"}},occurred_at=now),
            TelegramTrackingEvent(telegram_user_id="987",event_type="channel_entry_open",metadata_json={"messenger":"telegram","source":"other","raw_query":{"utm_content":"another-ad"}},occurred_at=now),
            CourseEvent(user_id=lead.id,course_code="intensive",event_key="article-earlier",event_type="intensive_onepage_progress",details={"viewed_percent":100},occurred_at=now-timedelta(days=1)),
            TelegramTrackingEvent(user_id=lead.id,event_type="homepage_observation",metadata_json={"scroll_percent":100},occurred_at=now-timedelta(days=1)),
            CourseEvent(user_id=lead.id,course_code="intensive",event_key="article-view",event_type="intensive_onepage_progress",details={"viewed_percent":64},occurred_at=now),
            CourseEvent(user_id=other.id,course_code="intensive",event_key="article-view",event_type="intensive_onepage_progress",details={"viewed_percent":100},occurred_at=now),
            TelegramTrackingEvent(user_id=lead.id,event_type="homepage_observation",metadata_json={"scroll_percent":35},occurred_at=now),
            TelegramTrackingEvent(user_id=other.id,event_type="homepage_observation",metadata_json={"scroll_percent":100},occurred_at=now),
        ])
        db.commit()
        detail = user_detail(db,lead.id)
        assert detail["attribution"][0]["utm_content"] == "123456"
        assert detail["marketing_observations"]["article_viewed_percent"] == 64
        assert detail["marketing_observations"]["homepage_scroll_percent"] == 35
        assert detail["marketing_observations"]["channel_entry"]["source"] == "yandex"
        assert detail["marketing_observations"]["channel_entry"]["ad"] == "123456"
        assert detail["marketing_observations"]["article_observed_at"] is not None
        assert detail["marketing_observations"]["homepage_observed_at"] is not None


def test_user_detail_separates_server_account_from_tilda_snapshot() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(display_name="Account status test")
        db.add(user)
        db.flush()
        db.add(UserEmail(user_id=user.id, email_original="member@example.test",
                         email_normalized="member@example.test", verification_status="tilda_registered", source="test"))
        batch = ImportBatch(source="tilda_members_test", status="completed")
        db.add(batch)
        db.flush()
        snapshot_at = datetime(2026, 8, 22, 4, 30, tzinfo=timezone.utc)
        db.add(LegacyImportRecord(import_batch_id=batch.id, user_id=user.id,
                                 source="tilda_members_test", source_row_number=1,
                                 row_hash="snapshot", status="imported", created_at=snapshot_at,
                                 raw_payload={"groups":["Мастер-класс (Стандартный)"], "account_status":"Active",
                                              "member_created_at":"2026-05-15T20:42:28+03:00",
                                              "last_active_at":"2026-08-08T09:43:31+03:00",
                                              "resource_codes":["ACCESS_MASTERCLASS"]}))
        db.commit()
        detail = user_detail(db, user.id)
        assert detail["credential"]["exists"] is False
        assert detail["credential"]["created_at"] is None
        assert detail["tilda_membership"]["account_status"] == "Active"
        assert detail["tilda_membership"]["groups"] == ["Мастер-класс (Стандартный)"]
        assert detail["tilda_membership"]["resource_codes"] == ["ACCESS_MASTERCLASS"]
        assert detail["tilda_membership"]["imported_at"].replace(tzinfo=timezone.utc) == snapshot_at
        assert detail["emails"][0]["verification_status"] == "tilda_registered"
        db.add(AccountCredential(user_id=user.id, password_hash="test-only", issued_via="manual", created_at=snapshot_at))
        db.commit()
        detail = user_detail(db, user.id)
        assert detail["credential"]["exists"] is True
        assert detail["credential"]["created_at"].replace(tzinfo=timezone.utc) == snapshot_at
        assert detail["tilda_membership"]["groups"] == ["Мастер-класс (Стандартный)"]


def test_standalone_app_checkbox_does_not_change_course_rights() -> None:
    """The app control is an independent, reversible right, not a course switch."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(display_name="Standalone app test")
        dqs = Resource(code="dqs", name="DQS")
        calories = Resource(code="ACCESS_CALORIES", name="Курс о калориях")
        db.add_all([user, dqs, calories])
        db.flush()
        db.add(UserAccess(
            user_id=user.id,
            resource_id=calories.id,
            source="paid_product_rule",
            granted_at=datetime.now(timezone.utc),
        ))
        db.commit()

        state = set_manual_application_start(db, user.id, "dqs", start_open=True, admin="test")
        assert state == {"entitled": True, "start_open": True, "manual_start_open": True}
        assert set_manual_application_start(db, user.id, "dqs", start_open=True, admin="test") == state
        assert application_matrix_state(db, user.id, "dqs")["start_open"] is True
        assert len(db.scalars(select(UserAccess).where(UserAccess.user_id == user.id, UserAccess.resource_id == dqs.id)).all()) == 1
        active_codes = set(db.scalars(
            select(Resource.code).join(UserAccess).where(
                UserAccess.user_id == user.id,
                UserAccess.revoked_at.is_(None),
                UserAccess.paused_at.is_(None),
            )
        ))
        assert active_codes == {"dqs", "ACCESS_CALORIES"}

        state = set_manual_application_start(db, user.id, "dqs", start_open=False, admin="test")
        assert state == {"entitled": True, "start_open": False, "manual_start_open": False}
        active_codes = set(db.scalars(
            select(Resource.code).join(UserAccess).where(
                UserAccess.user_id == user.id,
                UserAccess.revoked_at.is_(None),
                UserAccess.paused_at.is_(None),
            )
        ))
        assert active_codes == {"dqs", "ACCESS_CALORIES"}
        assert application_access_state(db, user.id, "dqs")["start_open"] is False
        assert application_matrix_state(db, user.id, "dqs")["start_open"] is False
        audits = db.scalars(select(AdminAppEdit).where(AdminAppEdit.target_user_id == user.id, AdminAppEdit.action == "set_application_start")).all()
        assert sorted(row.details["start_open"] for row in audits) == [False, True, True]
        assert all(row.admin_username == "test" and row.details["app_code"] == "dqs" for row in audits)


def test_manual_exception_preserves_automatic_application_opening() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(display_name="Existing application right")
        strength = Resource(code="strength", name="Силовые")
        db.add_all([user, strength])
        db.flush()
        db.add(UserAccess(user_id=user.id, resource_id=strength.id, source="manual_admin", granted_at=datetime.now(timezone.utc)))
        db.commit()
        expected = {"entitled": True, "start_open": True, "manual_start_open": False}
        assert application_access_state(db, user.id, "strength") == expected
        opened = set_manual_application_start(db, user.id, "strength", start_open=True, admin="test")
        assert opened == {**expected, "manual_start_open": True}
        assert application_matrix_state(db, user.id, "strength")["start_open"] is True
        assert set_manual_application_start(db, user.id, "strength", start_open=False, admin="test") == expected
        assert application_matrix_state(db, user.id, "strength")["start_open"] is True
        assert len(db.scalars(select(UserAccess).where(UserAccess.user_id == user.id)).all()) == 1


def test_legacy_control_and_people_redirect_to_single_admin_surfaces() -> None:
    client = make_client()
    login = client.post("/admin/api/login", json={"username": "admin@example.com", "password": "test-admin-password"})
    assert login.status_code == 200
    assert client.get("/control", follow_redirects=False).headers["location"] == "/admin"
    people = client.get("/admin/users?q=ivan", follow_redirects=False)
    assert people.status_code == 303
    assert people.headers["location"] == "/admin/client-board/?view=registry&q=ivan"
    user_id = "aaaaaaaa-0000-4000-8000-000000000001"
    card = client.get("/admin/users?user=" + user_id.upper() + "&q=ivan", follow_redirects=False)
    assert card.headers["location"] == "/admin/client-board/?user=" + user_id
    guest = make_client().get(people.headers["location"], follow_redirects=False)
    assert parse_qs(urlsplit(guest.headers["location"]).query)["next"] == [people.headers["location"]]


def test_admin_api_requires_authentication() -> None:
    response = make_client().get("/admin/api/summary")
    assert response.status_code == 401


def test_payments_api_passes_pagination_offset(monkeypatch) -> None:
    import app.crm_routes as crm_routes

    captured = {}

    def fake_list_payments(_db, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(crm_routes, "list_payments", fake_list_payments)
    client = make_client()
    assert client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    ).status_code == 200

    response = client.get("/admin/api/payments?limit=100&offset=200")

    assert response.status_code == 200
    assert captured["limit"] == 100
    assert captured["offset"] == 200


def test_people_api_passes_accompaniment_filter(monkeypatch) -> None:
    import app.crm_routes as crm_routes

    captured = {}

    def fake_list_users(_db, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(crm_routes, "list_users", fake_list_users)
    client = make_client()
    assert client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    ).status_code == 200

    response = client.get("/admin/api/users?accompaniment_status=active")

    assert response.status_code == 200
    assert captured["accompaniment_status"] == "active"


def test_payments_query_applies_offset_and_stable_order() -> None:
    from datetime import datetime, timezone

    from app.crm_service import list_payments

    captured = {}

    class Result:
        @staticmethod
        def all():
            return []

    class Database:
        @staticmethod
        def execute(statement):
            captured["statement"] = statement
            return Result()

    snapshot = datetime(2026, 9, 19, 12, tzinfo=timezone.utc)
    assert list_payments(Database(), limit=100, offset=200, snapshot_at=snapshot) == []
    statement = captured["statement"]
    assert statement._offset_clause.value == 200
    assert statement._limit_clause.value == 100
    assert "payments.id DESC" in " ".join(map(str, statement._order_by_clauses))
    assert "payments.created_at <=" in str(statement)


def test_masterclass_offer_client_context_api_requires_authentication() -> None:
    client = make_client()
    assert client.get("/api/masterclass/admin/offer-preview/clients?q=test").status_code == 401
    assert client.get(
        "/api/masterclass/admin/offer-preview/clients/00000000-0000-0000-0000-000000000000"
    ).status_code == 401


def test_course_structure_api_requires_authentication() -> None:
    client = make_client()
    assert client.get("/admin/api/courses").status_code == 401
    assert client.get("/admin/api/courses/masterclass-21/structure").status_code == 401
    assert client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": 1, "manifest": {}},
    ).status_code == 401
    assert client.get(
        "/admin/api/editorial/masterclass/materials/day-01-article-02"
    ).status_code == 401
    assert client.post(
        "/admin/api/editorial/masterclass/materials/day-01-article-02/preview",
        json={"content": "Текст"},
    ).status_code == 401
    editor_page = client.get(
        "/admin/courses/masterclass-21/materials/day-01-article-02/editor",
        follow_redirects=False,
    )
    assert editor_page.status_code == 303
    assert editor_page.headers["location"].startswith("/admin?next=")
    assert client.post(
        "/admin/api/courses/masterclass-21/structure/versions/1/restore",
        json={"expected_version": 1},
    ).status_code == 401


def test_unified_admin_requires_authentication() -> None:
    response = make_client().get("/admin")
    assert response.status_code == 200
    assert 'id="login-form"' in response.text


def test_admin_surfaces_use_the_lightning_favicon() -> None:
    client = make_client()
    favicon_link = '<link rel="icon" type="image/svg+xml" href="/admin/static/admin-favicon.svg">'

    login_page = client.get("/admin")
    assert favicon_link in login_page.text

    favicon = client.get("/admin/static/admin-favicon.svg")
    assert favicon.status_code == 200
    assert favicon.headers["content-type"].startswith("image/svg+xml")
    assert "⚡" in favicon.text

    assert client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    ).status_code == 200
    for path in (
        "/admin",
        "/crm",
        "/admin/knowledge-base",
        "/admin/library",
        "/admin/courses",
        "/admin/courses/masterclass-21/structure",
        "/admin/courses/masterclass-21/materials/day-01-article-02/editor",
        "/admin/products",
        "/admin/content",
        "/admin/marketing",
        "/admin/masterclass-offers-preview",
        "/admin/messaging",
        "/admin/pricing",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert favicon_link in response.text, path

    for section in ("dqs", "strength", "metabolism"):
        response = client.get(f"/admin/{section}")
        assert response.status_code == 200
        assert f'href="/assets/{section}-favicon.svg"' in response.text


def test_content_catalog_uses_unified_admin_shell() -> None:
    response = make_client().get("/admin/content")
    assert response.status_code == 200
    assert 'id="login-form"' in response.text


def test_retired_masterclass_admin_surfaces_are_not_available() -> None:
    client = make_client()
    retired_paths = (
        "/admin/masterclass",
        "/admin/masterclass-preview",
        "/admin/masterclass-course-preview",
        "/admin/masterclass-designs",
    )
    for path in retired_paths:
        assert client.get(path).status_code == 404

    assert client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    ).status_code == 200
    for path in retired_paths:
        assert client.get(path).status_code == 404


def test_old_offer_preview_redirects_to_the_owning_admin_screens() -> None:
    client = make_client()
    for path, target in (
        ("/admin/masterclass-offers-preview", "/admin/pricing"),
        ("/admin/masterclass-offers-preview?mode=client", "/admin/client-board/"),
    ):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == target
        assert "Сценарный предпросмотр" not in response.text

    assert client.get("/admin/pricing").text.find('id="login-form"') >= 0
    assert client.get("/admin/client-board/api/00000000-0000-0000-0000-000000000000/current-offers").status_code == 401
    assert client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    ).status_code == 200
    pricing = client.get("/admin/pricing")
    assert pricing.status_code == 200
    assert 'data-admin-workspace="pricing"' in pricing.text
    assert "/admin/static/admin-workspaces.js" in pricing.text
    assert pricing.headers["cache-control"] == "no-store"


def test_unified_admin_assets_require_authentication() -> None:
    for asset in ("admin.js", "admin-shell.js", "admin-shell.css", "product-catalog-editor.css"):
        response = make_client().get(f"/admin/static/{asset}")
        assert response.status_code == 401


def test_pricing_tutorial_screenshot_uses_the_protected_asset_route() -> None:
    client = make_client()
    path = "/admin/static/pricing-tutorial-overview.png"
    assert client.get(path).status_code == 401

    assert client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    ).status_code == 200
    image = client.get(path)
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.headers["cache-control"] == "no-store"
    assert image.content.startswith(b"\x89PNG")


def test_unified_shell_is_loaded_by_main_admin_surfaces() -> None:
    client = make_client()
    login = client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    )
    assert login.status_code == 200
    library = client.get("/admin/library")
    assert library.status_code == 200
    assert "/admin/static/admin-shell.css" in library.text
    assert "/admin/static/admin-shell.js" in library.text
    for path in (
        "/admin/content", "/admin/courses", "/admin/courses/masterclass-21/structure",
        "/admin/courses/calories/structure", "/admin/courses/masterclass-21/materials/day-01-article-02/editor",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "/admin/static/admin-workspaces.css" in response.text, path
        assert "/admin/static/admin-workspaces.js" in response.text, path
        assert "data-admin-header" in response.text, path
        assert "/admin/static/admin-shell.js" not in response.text, path
    for path in ("/admin/products", "/admin/pricing"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "/admin/static/admin-workspaces.css" in response.text, path
        assert "/admin/static/admin-workspaces.js" in response.text, path
        assert 'id="pricing-tab-upsells"' in response.text, path


def test_cross_module_user_summary_requires_authentication() -> None:
    response = make_client().get("/admin/api/users/00000000-0000-0000-0000-000000000001/modules")
    assert response.status_code == 401


def test_login_creates_shared_admin_session() -> None:
    client = make_client()
    response = client.post(
        "/admin/api/login",
        json={"username": "ADMIN@example.com", "password": "test-admin-password"},
    )
    assert response.status_code == 200
    assert "edabalans_admin=" in response.headers["set-cookie"]
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    assert "Domain=.edabalans.ru" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    page = client.get("/admin", follow_redirects=False)
    assert page.status_code == 200
    assert 'id="hub-panel"' in page.text
    board = client.get("/admin/client-board/")
    assert board.status_code == 200
    assert 'id="workspace"' in board.text
    old_catalog = client.get("/admin?view=menu", follow_redirects=False)
    assert old_catalog.status_code == 303
    assert old_catalog.headers["location"] == "/admin?section=project&layout=list&applications=managed"
    contextual_catalog = client.get(
        "/admin/?view=menu&section=technical&user=00000000-0000-4000-8000-000000000001",
        follow_redirects=False,
    )
    assert contextual_catalog.status_code == 303
    assert contextual_catalog.headers["location"] == (
        "/admin?section=technical&user=00000000-0000-4000-8000-000000000001&layout=list&applications=managed"
    )


def test_login_rejects_wrong_password() -> None:
    response = make_client().post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "wrong"},
    )
    assert response.status_code == 401


def test_login_assets_are_public() -> None:
    response = make_client().get("/admin/static/admin-login.js")
    assert response.status_code == 200


def test_admin_session_last_30_days_and_password_rotation_revokes_it(monkeypatch) -> None:
    import app.auth as auth

    client = make_client()
    start = 2_000_000_000
    monkeypatch.setattr(auth.time, "time", lambda: start)
    login = client.post("/admin/api/login", json={
        "username": "admin@example.com", "password": "test-admin-password",
    })
    assert login.status_code == 200
    assert any("Max-Age=2592000" in value for value in login.headers.get_list("set-cookie"))
    token = client.cookies.get("edabalans_admin")
    monkeypatch.setattr(auth.time, "time", lambda: start + 29 * 86400)
    assert 'id="hub-panel"' in client.get("/admin").text
    monkeypatch.setattr(auth.time, "time", lambda: start + 31 * 86400)
    assert 'id="login-form"' in client.get(
        "/admin", headers={"Cookie": f"edabalans_admin={token}"},
    ).text
    monkeypatch.setattr(auth.time, "time", lambda: start)
    client.cookies.set("edabalans_admin", token, domain=".edabalans.ru", path="/")
    assert 'id="hub-panel"' in client.get("/admin").text
    monkeypatch.setattr(get_settings(), "admin_password", "rotated-test-password")
    assert 'id="login-form"' in client.get("/admin").text
    assert client.post("/admin/api/login", json={
        "username": "admin@example.com", "password": "test-admin-password",
    }).status_code == 401


@pytest.mark.parametrize("missing_field", ["admin_username", "admin_password"])
def test_admin_session_requires_complete_configuration(monkeypatch, missing_field) -> None:
    import app.auth as auth
    from fastapi import Request

    client = make_client()
    assert client.post("/admin/api/login", json={
        "username": "admin@example.com", "password": "test-admin-password",
    }).status_code == 200
    token = client.cookies.get(auth.ADMIN_COOKIE)
    monkeypatch.setattr(get_settings(), missing_field, "")
    request = Request({"type": "http", "headers": [(b"cookie", f"{auth.ADMIN_COOKIE}={token}".encode())]})
    with patch.object(auth.hmac, "new") as sign:
        assert auth.session_admin(request) is None
        sign.assert_not_called()
    assert client.get("/admin/api/summary").status_code == 401


def test_admin_cookie_cross_subdomain_and_logout() -> None:
    client = TestClient(app, base_url="https://edabalans.ru")
    client.cookies.set("edabalans_admin", "legacy-host-cookie", domain="edabalans.ru", path="/")
    assert client.post("/admin/api/login", json={
        "username": "admin@example.com", "password": "test-admin-password",
    }).status_code == 200
    assert len([c for c in client.cookies.jar if c.name == "edabalans_admin"]) == 1
    assert 'id="hub-panel"' in client.get("https://app.edabalans.ru/admin").text
    assert 'id="login-form"' in client.get("https://unrelated.example/admin").text
    client.cookies.set("edabalans_admin", "legacy-host-cookie", domain="edabalans.ru", path="/")
    assert client.post("/admin/api/logout").status_code == 200
    assert not any(c.name == "edabalans_admin" for c in client.cookies.jar)
    assert 'id="login-form"' in client.get("https://app.edabalans.ru/admin").text


def test_independent_host_login_does_not_expand_cookie_trust() -> None:
    client = TestClient(app, base_url="https://independent.example")
    response = client.post("/admin/api/login", json={
        "username": "admin@example.com", "password": "test-admin-password",
    })
    assert response.status_code == 200
    assert "Domain=" not in response.headers["set-cookie"]
    assert 'id="hub-panel"' in client.get("/admin").text
    assert client.post("/admin/api/logout").status_code == 200
    assert 'id="login-form"' in client.get("/admin").text
