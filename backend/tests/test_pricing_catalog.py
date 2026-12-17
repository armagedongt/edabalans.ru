import os
from importlib import import_module
import json
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import require_admin  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.intensive_web_access import create_offer_token  # noqa: E402
from app.models import (  # noqa: E402
    OfferCheckout,
    Payment,
    PriceEntry,
    PricingVersion,
    Product,
    Resource,
    User,
    UserAccess,
    UserEmail,
    UserOffer,
)
from app.product_catalog_service import PRODUCT_CATALOG_SEED  # noqa: E402


TOKEN = "pricing-test-token"



def test_purchase_counts_keep_paid_stage_amount_and_product_separate():
    from app.pricing_routes import pricing_purchase_counts

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    with Session(engine) as db:
        def add(entry, offer, amount, *, status="paid", checkout_amount=None, matrix_entry=None, source="robokassa"):
            payment = Payment(source=source, product_name_raw="Offer", amount=amount, payment_status=status,
                              raw_payload={"pricing_matrix_entry": matrix_entry} if matrix_entry else None)
            db.add(payment)
            db.flush()
            db.add(OfferCheckout(
                price_entry_code=entry, offer_code=offer, title="Offer", items=[offer],
                amount=amount if checkout_amount is None else checkout_amount, expires_at=expires,
                payment_id=payment.id, checkout_kind="member_offer", status="paid",
            ))

        add("upsell.early.single", "single:recipes", 2900)
        add("upsell.early.single", "single:recipes", 2900)
        add("upsell.early.single", "single:calories", 2900)
        add("upsell.second.single", "single:recipes", 2900)
        add("upsell.early.single", "single:recipes", 3100)
        add("upsell.early.single", "single:recipes", 2900, status="test_paid")
        add("upsell.early.single", "single:recipes", 2900, checkout_amount=2800)
        add(None, "upgrade:recipes_discussion", 4000)
        add(None, "upgrade:recipes_discussion", 4000, matrix_entry="upsell.early.staged.recipes_discussion")
        add(None, "upgrade:recipes_discussion", 4000, matrix_entry="upsell.early.staged.recipes_discussion", source="tilda")
        db.flush()
        result = pricing_purchase_counts(db)

    counts = {(row["entry"], row["offer"], row["amount"]): row["count"] for row in result["rows"]}
    assert counts == {
        ("upsell.early.single", "single:recipes", 2900): 2,
        ("upsell.early.single", "single:calories", 2900): 1,
        ("upsell.second.single", "single:recipes", 2900): 1,
        ("upsell.early.single", "single:recipes", 3100): 1,
        ("upsell.early.staged.recipes_discussion", "upgrade:recipes_discussion", 4000): 1,
    }
    assert result["unknown"] == 2



def test_stage_overrides_keep_automatic_snapshot_and_allow_singles_and_bundles(monkeypatch):
    from app.masterclass_offer_catalog import staged_masterclass_cards
    from app.pricing_service import STAGED_OFFER_SETTINGS

    monkeypatch.setattr("app.masterclass_offer_catalog.tariff_public", lambda *_: {"name": "Пакет"})
    products = {code: {"name": code, "description": "", "status": "active"}
                for code in ("recipes", "discussion", "calories", "consultation")}
    catalog = {f"product.{code}": PriceEntry(sale_amount=12000 if code == "consultation" else 4000)
               for code in products}
    for key in ("recipes_discussion", "recipes_calories", "self"):
        catalog[f"upsell.early.staged.{key}"] = PriceEntry(sale_amount=8000)
    source = PriceEntry(sale_amount=3000)
    catalog["upsell.early.single"] = source

    def cards(focus=None):
        items, _ = staged_masterclass_cards(None, None, "early", focus, set(), products, catalog, 18000)
        return {item["code"]: item["price"] for item in items}

    automatic = cards()
    assert automatic["single:recipes"] == 3000
    assert automatic["single:discussion"] == 4000

    source.metadata_json = {STAGED_OFFER_SETTINGS: {
        "recipes": {"show": True, "price": 3100},
        "discussion": {"show": False},
        "recipes_discussion": {"show": False},
    }}
    explicit = cards()
    assert explicit["single:recipes"] == 3100
    assert "upgrade:recipes_discussion" not in explicit
    assert "single:discussion" not in explicit
    assert "single:discussion" not in cards("discussion")
    assert "upgrade:self" in cards("discussion")
    source.metadata_json = {}
    assert cards() == automatic

    def owned_recipes():
        items, _ = staged_masterclass_cards(
            None, None, "early", None, {"recipes"}, products, catalog, 18000,
        )
        return {item["code"]: item for item in items}

    current = owned_recipes()
    assert "upgrade:recipes_discussion" not in current
    assert current["single:discussion"]["items"] == ["discussion"]
    assert current["upgrade:self"]["items"] == ["discussion", "calories"]
    assert current["upgrade:self"]["price"] == 4000

    source.metadata_json = {"offer_partial_bundles": True}
    assert owned_recipes() == current
    source.metadata_json = {"offer_partial_bundles": False, STAGED_OFFER_SETTINGS: {"self": {"price": 3000}}}
    # The owned share is larger than the new package price. Skip a remainder with nothing to pay.
    assert "upgrade:self" not in owned_recipes()
    source.metadata_json = {STAGED_OFFER_SETTINGS: {"discussion": {"show": False}, "self": {"price": 12000}}}
    products["discussion"]["description"] = "Короткое описание из каталога"
    cards, _ = staged_masterclass_cards(None, None, "early", None, {"recipes", "calories"}, products, catalog, 18000)
    remainder = next(card for card in cards if card["code"] == "upgrade:self")
    assert remainder["composition"] == "single"
    assert remainder["items"] == ["discussion"]
    assert remainder["description"] == products["discussion"]["description"]



def test_owner_approved_recordings_and_consultation_copy_is_exact() -> None:
    products = {
        item["code"]: item for item in PRODUCT_CATALOG_SEED["products"]
    }
    assert products["recordings"] == {
        **products["recordings"],
        "shortName": "Разборы реальных дневников питания",
        "fullName": "Разборы реальных дневников питания",
        "descriptor": "Оригиналы дневника и запись всей консультации.",
    }
    assert products["consultation"] == {
        **products["consultation"],
        "shortName": "Индивидуальная консультация",
        "fullName": "Индивидуальная консультация",
        "descriptor": (
            "Разбор дневника питания, определение плана действий и ответы на любые вопросы."
        ),
    }


def make_client(*, enabled: bool) -> tuple[TestClient, sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_admin] = lambda: "admin@example.test"
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite+pysqlite:///:memory:",
        tilda_webhook_token=TOKEN,
        pricing_catalog_enabled=enabled,
        app_auth_secret="pricing-intensive-test-secret",
    )
    return TestClient(app), factory


def seed_draft(factory: sessionmaker[Session]) -> str:
    with factory() as db:
        db.add_all(
            [
                Resource(code="ACCESS_MASTERCLASS", name="Мастер-класс"),
                Resource(code="ACCESS_RECIPES", name="Рецепты"),
                Resource(code="ACCESS_CONSULTATION", name="Консультация"),
                Product(code="MASTERCLASS_CONSULT", name="Максимальный тариф"),
            ]
        )
        version = PricingVersion(
            version_number=1,
            name="Стартовый черновик",
            status="draft",
            created_by="test",
        )
        db.add(version)
        db.flush()
        db.add(
            PriceEntry(
                version_id=version.id,
                code="site.masterclass.consult",
                section="site_tariffs",
                name="С консультацией",
                product_code="MASTERCLASS_CONSULT",
                resource_codes=[
                    "ACCESS_MASTERCLASS",
                    "ACCESS_RECIPES",
                    "ACCESS_CONSULTATION",
                ],
                regular_amount=Decimal("17700"),
                compare_at_amount=Decimal("17700"),
                sale_amount=Decimal("15900"),
                enabled=True,
                sort_order=30,
            )
        )
        db.commit()
        return str(version.id)



def test_existing_discussion_tariff_uses_first_person_copy():
    from app.product_catalog_service import LEGACY_DISCUSSION_TARIFF_DESCRIPTOR, normalize_product_catalog

    saved = {
        "products": [],
        "tariffs": [
            {"code": "MASTERCLASS_RECIPES", "descriptor": LEGACY_DISCUSSION_TARIFF_DESCRIPTOR},
            {"code": "MASTERCLASS_BASIC", "descriptor": "Мой собственный текст тарифа"},
        ],
    }
    tariffs = normalize_product_catalog(saved)["tariffs"]
    assert tariffs[0]["descriptor"] == "Мастер-класс и Система рецептов. В течение 30 дней я отвечаю на ваши вопросы по материалам."
    assert tariffs[1]["descriptor"] == saved["tariffs"][1]["descriptor"]
    assert saved["tariffs"][0]["descriptor"] == LEGACY_DISCUSSION_TARIFF_DESCRIPTOR


def test_pricing_table_reads_names_from_active_product_catalog():
    client, factory = make_client(enabled=True)
    seed_draft(factory)
    try:
        active = client.get("/admin/api/product-catalog").json()["active"]
        item = next(product for product in active["manifest"]["products"] if product["code"] == "recordings")
        item["fullName"] = "Проверка названия из активной редакции"
        response = client.put("/admin/api/product-catalog", json={
            "expected_version": active["version"], "payload": active["manifest"],
        })
        assert response.status_code == 200
        assert client.get("/admin/api/pricing").json()["product_names"]["recordings"] == item["fullName"]
    finally:
        app.dependency_overrides.clear()


def pricing_guards(client: TestClient, version_id: str) -> dict:
    catalog = client.get("/admin/api/pricing").json()
    selected = next(version for version in catalog["versions"] if version["id"] == version_id)
    return {"expected_active": catalog["active_revision"], "expected_draft": selected["revision"]}


def publish_pricing(client: TestClient, version_id: str):
    return client.post(f"/admin/api/pricing/versions/{version_id}/publish",
                       json={**pricing_guards(client, version_id), "confirm": True})


def create_pricing_draft(client: TestClient):
    catalog = client.get("/admin/api/pricing").json()
    return client.post("/admin/api/pricing/drafts",
                       json={"expected_active": catalog["active_revision"], "expected_draft": None})


def source_update(source: dict) -> dict:
    return {"name": source["name"], "note": source["note"], "entries": [
        {key: entry[key] for key in ("code", "regular_amount", "compare_at_amount", "sale_amount", "enabled")}
        for entry in source["entries"]]}


def active_with_disabled_original(client, factory):
    initial_id = seed_draft(factory)
    with factory() as db:
        db.add(PriceEntry(version_id=uuid.UUID(initial_id), code="product.disabled", section="products",
            name="Исходный выключенный продукт", resource_codes=["ACCESS_RECIPES"],
            regular_amount=None, compare_at_amount=None, sale_amount=Decimal("0"), enabled=False,
            metadata_json={"original": {"items": [None, False, 0, "untouched"]}}, sort_order=999))
        db.commit()
    result = publish_pricing(client, initial_id)
    assert result.status_code == 200
    return result.json()["version"]



def test_stage_configuration_is_versioned_and_preserves_service_metadata():
    from app.pricing_service import STAGED_OFFER_SETTINGS

    client, factory = make_client(enabled=True)
    try:
        version = seed_draft(factory)
        with factory() as db:
            db.add(PriceEntry(version_id=uuid.UUID(version), code="upsell.early.single", section="upsells",
                              name="Старт", sale_amount=2900, enabled=True, metadata_json={"keep": True}))
            db.commit()
        assert publish_pricing(client, version).status_code == 200
        draft = create_pricing_draft(client).json()["version"]
        update = source_update(draft["source"])
        row = next(item for item in update["entries"] if item["code"] == "upsell.early.single")
        row["partial_bundles"] = True
        row["stage_offers"] = {"recipes": {"show": True, "price": 3100}}
        result = update_pricing(client, draft["id"], json=update)
        assert result.status_code == 200, result.text
        editor = client.get("/admin/api/pricing").json()
        assert editor["partial_bundles"] == {}
        published = publish_pricing(client, draft["id"])
        assert published.status_code == 200, published.text
        saved = next(item for item in published.json()["version"]["entries"] if item["code"] == row["code"])
        assert "offer_partial_bundles" not in saved["metadata"]
        assert saved["metadata"][STAGED_OFFER_SETTINGS] == row["stage_offers"]
        assert saved["metadata"]["keep"] is True
        assert saved["sale_amount"] == 2900
    finally:
        app.dependency_overrides.clear()


def test_guarded_clone_noop_and_update_preserve_full_pricing_original():
    client, factory = make_client(enabled=True)
    try:
        active = active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        assert draft["base_active"] == active["revision"]
        assert draft["authoring_ready"]
        assert draft["semantic_sha256"] == active["semantic_sha256"]
        source = deepcopy(draft["source"])
        source["entries"][0]["metadata"].pop("_editorial_pricing")
        assert source == active["source"]
        assert source["entries"][0]["enabled"] is False
        assert source["entries"][0]["regular_amount"] is None
        assert source["entries"][0]["sale_amount"] == "0.00"
        body = {**source_update(draft["source"]), **pricing_guards(client, draft["id"])}
        unchanged = client.put(f"/admin/api/pricing/versions/{draft['id']}", json=body)
        assert unchanged.status_code == 200
        assert unchanged.json()["version"]["revision"] == draft["revision"]
        body["entries"][1]["sale_amount"] = "14900.01"
        updated = client.put(f"/admin/api/pricing/versions/{draft['id']}", json=body)
        assert updated.status_code == 200
        assert updated.json()["version"]["version_number"] == draft["version_number"]
        assert updated.json()["version"]["revision"] != draft["revision"]
        assert updated.json()["version"]["base_active"] == active["revision"]
        snapshot = client.get("/admin/api/pricing").json()
        assert client.put(f"/admin/api/pricing/versions/{draft['id']}", json=body).status_code == 409
        assert client.get("/admin/api/pricing").json() == snapshot
        stored_active = next(row for row in snapshot["versions"] if row["status"] == "active")
        assert stored_active["source"] == active["source"]
    finally:
        app.dependency_overrides.clear()


def test_existing_foreign_draft_is_never_adopted_and_create_replay_is_safe():
    client, factory = make_client(enabled=True)
    try:
        active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        before = client.get("/admin/api/pricing").json()
        assert create_pricing_draft(client).status_code == 409
        assert client.get("/admin/api/pricing").json() == before
        assert before["draft_revision"] == draft["revision"]
        assert len(before["versions"]) == 2
    finally:
        app.dependency_overrides.clear()


def test_activation_and_accepted_response_replay_keep_original_history_without_payment():
    client, factory = make_client(enabled=True)
    try:
        active = active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        guards = pricing_guards(client, draft["id"])
        body = source_update(draft["source"])
        body["entries"][1]["sale_amount"] = "14900.01"
        saved = client.put(f"/admin/api/pricing/versions/{draft['id']}", json={**guards, **body})
        assert saved.status_code == 200
        publish_body = {**pricing_guards(client, draft["id"]), "confirm": True}
        accepted = client.post(f"/admin/api/pricing/versions/{draft['id']}/publish", json=publish_body)
        assert accepted.status_code == 200
        assert accepted.json()["live_consumption_enabled"] is True
        assert accepted.json()["version"]["status"] == "active"
        replay = client.post(f"/admin/api/pricing/versions/{draft['id']}/publish", json=publish_body)
        assert replay.status_code == 200
        assert replay.json()["already_active"] is True
        assert replay.json()["version"] == accepted.json()["version"]
        history = client.get("/admin/api/pricing").json()["versions"]
        assert len(history) == 2
        assert sum(version["status"] == "active" for version in history) == 1
        archived = next(version for version in history if version["status"] == "archived")
        assert archived["source"] == active["source"]
        assert archived["revision"] == active["revision"]
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 0
            assert db.scalar(select(func.count(OfferCheckout.id))) == 0
    finally:
        app.dependency_overrides.clear()


def test_stale_draft_base_is_rejected_even_with_refetched_current_active_revision():
    client, factory = make_client(enabled=True)
    try:
        active = active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        # Simulate an independent controlled catalog publication, outside this draft.
        with factory() as db:
            db.get(PricingVersion, uuid.UUID(active["id"])).status = "archived"
            version = PricingVersion(version_number=3, name="Independent active", status="active", created_by="test")
            db.add(version); db.flush()
            db.add(PriceEntry(version_id=version.id, code="site.masterclass.consult", section="site_tariffs",
                name="Independent", sale_amount=Decimal("12000"), resource_codes=["ACCESS_MASTERCLASS"]))
            db.commit()
        before = client.get("/admin/api/pricing").json()
        fresh = pricing_guards(client, draft["id"])
        assert fresh["expected_active"] != active["revision"]
        assert client.put(f"/admin/api/pricing/versions/{draft['id']}", json={**fresh, **source_update(draft["source"])}).status_code == 409
        assert client.post(f"/admin/api/pricing/versions/{draft['id']}/publish", json={**fresh, "confirm": True}).status_code == 409
        assert client.get("/admin/api/pricing").json() == before
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("case", ["missing_guard", "unknown_system_field", "missing_price", "fraction", "duplicate", "missing_row", "wrong_hash"])
def test_guarded_write_rejects_unsafe_or_stale_input_atomically(case):
    client, factory = make_client(enabled=True)
    try:
        active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        body = {**source_update(draft["source"]), **pricing_guards(client, draft["id"])}
        if case == "missing_guard": del body["expected_active"]
        elif case == "unknown_system_field": body["entries"][0]["resource_codes"] = []
        elif case == "missing_price": del body["entries"][0]["compare_at_amount"]
        elif case == "fraction": body["entries"][1]["sale_amount"] = "100.001"
        elif case == "duplicate": body["entries"].append(deepcopy(body["entries"][0]))
        elif case == "missing_row": body["entries"].pop()
        elif case == "wrong_hash": body["expected_draft"]["sha256"] = "0" * 64
        before = client.get("/admin/api/pricing").json()
        response = client.put(f"/admin/api/pricing/versions/{draft['id']}", json=body)
        assert response.status_code == (409 if case == "wrong_hash" else 422)
        assert client.get("/admin/api/pricing").json() == before
    finally:
        app.dependency_overrides.clear()


def test_semantic_hash_strips_only_valid_provenance_on_the_first_code():
    from app.pricing_service import source_hash
    source = {"schema_version": 1, "name": "Original", "note": None, "entries": [
        {"code": "a", "metadata": {}}, {"code": "b", "metadata": {}}]}
    original_hash = source_hash(source, semantic=True)
    source["entries"][0]["metadata"]["_editorial_pricing"] = {"schema_version": 1, "owner": "platform.commerce", "base_active": None}
    assert source_hash(source, semantic=True) == original_hash
    source["entries"][0]["metadata"]["_editorial_pricing"]["business"] = "must stay original"
    assert source_hash(source, semantic=True) != original_hash
    source["entries"][0]["metadata"].clear()
    source["entries"][1]["metadata"]["_editorial_pricing"] = {"schema_version": 1, "owner": "platform.commerce", "base_active": None}
    assert source_hash(source, semantic=True) != original_hash


def test_existing_admin_enabled_edit_remains_available_under_revision_guards():
    client, factory = make_client(enabled=True)
    try:
        active = active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        body = {**source_update(draft["source"]), **pricing_guards(client, draft["id"])}
        body["entries"][0]["enabled"] = True
        saved = client.put(f"/admin/api/pricing/versions/{draft['id']}", json=body)
        assert saved.status_code == 200
        assert saved.json()["version"]["source"]["entries"][0]["enabled"] is True
        assert saved.json()["version"]["revision"] != draft["revision"]
        assert client.put(f"/admin/api/pricing/versions/{draft['id']}", json=body).status_code == 409
        current = client.get("/admin/api/pricing").json()
        assert next(version for version in current["versions"] if version["status"] == "active")["source"] == active["source"]
    finally:
        app.dependency_overrides.clear()


def update_pricing(client: TestClient, version_id: str, *, json: dict):
    return client.put(f"/admin/api/pricing/versions/{version_id}",
                      json={**json, **pricing_guards(client, version_id)})


def test_draft_is_editable_but_does_not_change_public_prices() -> None:
    client, factory = make_client(enabled=False)
    version_id = seed_draft(factory)

    catalog = client.get("/admin/api/pricing")
    assert catalog.status_code == 200
    assert catalog.json()["live_consumption_enabled"] is False
    assert catalog.json()["versions"][0]["entries"][0]["sale_amount"] == 15900

    update = update_pricing(
        client, version_id,
        json={
            "name": "Цены для нового сайта",
            "note": "Пока выключено",
            "entries": [
                {
                    "code": "site.masterclass.consult",
                    "regular_amount": 17700,
                    "compare_at_amount": 17700,
                    "sale_amount": 14900,
                    "enabled": True,
                }
            ],
        },
    )
    assert update.status_code == 200
    assert update.json()["version"]["entries"][0]["sale_amount"] == 14900
    assert client.get("/api/pricing/site").status_code == 503
    app.dependency_overrides.clear()


def test_product_catalog_keeps_technical_connections_out_of_editor() -> None:
    from app.access_routes import account_courses, account_product_definitions

    client, factory = make_client(enabled=False)
    initial = client.get("/admin/api/product-catalog")
    assert initial.status_code == 200
    body = initial.json()
    product = body["active"]["manifest"]["products"][0]
    assert product["code"] == "masterclass"
    assert "marketing" in product
    assert "Главное зерно" in product["marketing"]
    assert "ai" not in product
    assert "resource" not in product
    assert "app" not in product

    edited = deepcopy(body["active"]["manifest"])
    edited["products"][0]["descriptor"] = "Утверждённый владельцем дескрипшн без шаблонного начала."
    discussion = next(item for item in edited["products"] if item["code"] == "discussion")
    discussion["accountDescriptor"] = "Ответы автора на вопросы по материалам."
    recordings = next(item for item in edited["products"] if item["code"] == "recordings")
    assert recordings["fullDescription"] == ""
    recordings["fullDescription"] = "Полное описание двух разборов."
    saved = client.put(
        "/admin/api/product-catalog",
        json={"expected_version": body["active"]["version"], "payload": edited},
    )
    assert saved.status_code == 200
    assert saved.json()["active"]["manifest"]["products"][0]["descriptor"] == edited["products"][0]["descriptor"]
    persisted = client.get("/admin/api/product-catalog").json()["active"]["manifest"]["products"]
    assert next(item for item in persisted if item["code"] == "recordings")["fullDescription"] == recordings["fullDescription"]

    with factory() as db:
        courses = account_courses(account_product_definitions(db), set(), False)
        course = courses[0]
        assert next(item for item in courses if item["code"] == "discussion")["summary"] == discussion["accountDescriptor"]
        from app.product_catalog_service import product_public
        assert product_public(db, "discussion")["description"] == discussion["descriptor"]
        assert course["code"] == "masterclass"
        assert course["summary"] == edited["products"][0]["descriptor"]
        assert "marketing" not in course

    empty_descriptor = deepcopy(saved.json()["active"]["manifest"])
    empty_descriptor["products"][0]["descriptor"] = ""
    rejected_empty = client.put(
        "/admin/api/product-catalog",
        json={
            "expected_version": saved.json()["active"]["version"],
            "payload": empty_descriptor,
        },
    )
    assert rejected_empty.status_code == 422

    invalid = deepcopy(saved.json()["active"]["manifest"])
    invalid["products"][0]["code"] = "other"
    rejected = client.put(
        "/admin/api/product-catalog",
        json={"expected_version": saved.json()["active"]["version"], "payload": invalid},
    )
    assert rejected.status_code == 422
    app.dependency_overrides.clear()


def test_published_version_is_immutable_and_new_draft_is_a_copy() -> None:
    client, factory = make_client(enabled=False)
    version_id = seed_draft(factory)
    published = publish_pricing(client, version_id)
    assert published.status_code == 200
    assert published.json()["version"]["status"] == "active"

    rejected = update_pricing(
        client, version_id,
        json={
            "name": "Нельзя поменять",
            "entries": [
                {
                    "code": "site.masterclass.consult",
                    "regular_amount": 17700,
                    "compare_at_amount": 17700,
                    "sale_amount": 1,
                    "enabled": True,
                }
            ],
        },
    )
    assert rejected.status_code == 409
    copied = create_pricing_draft(client)
    assert copied.status_code == 200
    assert copied.json()["version"]["version_number"] == 2
    assert copied.json()["version"]["entries"][0]["sale_amount"] == 15900
    copied_id = copied.json()["version"]["id"]
    republished = publish_pricing(client, copied_id)
    assert republished.status_code == 200
    assert republished.json()["version"]["status"] == "active"
    catalog = client.get("/admin/api/pricing")
    assert [row["status"] for row in catalog.json()["versions"]].count("active") == 1
    app.dependency_overrides.clear()


def test_preview_reads_prices_and_preview_checkout_requires_published_version() -> None:
    client, factory = make_client(enabled=False)
    seed_draft(factory)

    preview = client.get("/api/pricing/site/preview")
    assert preview.status_code == 200
    assert preview.json()["tariffs"][0]["sale_amount"] == 15900
    assert client.get("/api/pricing/site").status_code == 503
    assert client.post(
        "/api/pricing/site/checkout",
        json={"price_code": "site.masterclass.consult"},
    ).status_code == 503
    assert client.post(
        "/api/pricing/site/preview-checkout",
        json={"price_code": "site.masterclass.consult"},
        headers={"Origin": "http://testserver"},
    ).status_code == 503

    version_id = preview.json()["version"]
    with factory() as db:
        version = db.scalar(select(PricingVersion).where(PricingVersion.version_number == version_id))
        assert version is not None
        publish_id = str(version.id)
    assert publish_pricing(client, publish_id).status_code == 200
    assert "/api/pricing/site/preview-checkout" not in client.get("/openapi.json").json()["paths"]
    with factory() as db:
        db.add(
            OfferCheckout(
                user_id=None,
                checkout_kind="public_site",
                pricing_version_id=version.id,
                price_entry_code="site.masterclass.consult",
                offer_code="site.masterclass.consult",
                title="Просроченный checkout",
                items=[],
                amount=Decimal("15900"),
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            )
        )
        db.commit()
    assert client.post(
        "/api/pricing/site/preview-checkout",
        json={"price_code": "site.masterclass.consult"},
    ).status_code == 403
    assert client.post(
        "/api/pricing/site/preview-checkout",
        json={"price_code": "site.masterclass.consult"},
        headers={"Origin": "https://example.test"},
    ).status_code == 403
    checkout = client.post(
        "/api/pricing/site/preview-checkout",
        json={"price_code": "site.masterclass.consult"},
        headers={"Origin": "http://testserver"},
    )
    assert checkout.status_code == 200
    assert checkout.json()["pricing_version"] == version_id
    assert checkout.json()["cart_command"].startswith("#order:С консультацией · №")
    assert "EB-" not in checkout.json()["cart_command"]
    with factory() as db:
        assert db.scalar(select(func.count(OfferCheckout.id))) == 1
    app.dependency_overrides.clear()


def test_public_checkout_binds_new_tilda_user_and_keeps_pricing_snapshot() -> None:
    client, factory = make_client(enabled=True)
    version_id = seed_draft(factory)
    assert publish_pricing(client, version_id).status_code == 200

    prices = client.get("/api/pricing/site")
    assert prices.status_code == 200
    assert prices.json()["tariffs"][0]["sale_amount"] == 15900
    checkout_response = client.post(
        "/api/pricing/site/checkout",
        json={"price_code": "site.masterclass.consult"},
    )
    assert checkout_response.status_code == 200
    command = checkout_response.json()["cart_command"]
    assert command.startswith("#order:С консультацией · №")
    assert "EB-" not in command
    raw_product = command.split(":", 1)[1].rsplit("=", 1)[0]

    payment = client.post(
        "/integrations/tilda/payments",
        data={
            "Name": "Новый клиент",
            "Email": "new@example.test",
            "orderid": "pricing-order-1",
            "paymentid": "pricing-payment-1",
            "products": raw_product,
            "price": "15900",
            "Currency": "RUB",
            "Payment status": "Paid",
            "sent": "2026-08-23 20:00:00",
        },
        headers={"X-Tilda-Webhook-Token": TOKEN},
    )
    assert payment.status_code == 200
    assert payment.json()["access"] == "granted"
    with factory() as db:
        stored = db.scalar(select(Payment))
        assert stored is not None
        assert str(stored.pricing_version_id) == version_id
        assert stored.price_entry_code == "site.masterclass.consult"
        assert stored.product_id is not None
        assert db.scalar(select(func.count(UserAccess.id))) == 3
        checkout = db.scalar(select(OfferCheckout))
        assert checkout is not None
        assert checkout.checkout_kind == "public_site"
        assert checkout.user_id == stored.user_id
        assert checkout.status == "paid"
    app.dependency_overrides.clear()


def test_public_checkout_rejects_tampered_amount_without_creating_payment() -> None:
    client, factory = make_client(enabled=True)
    version_id = seed_draft(factory)
    assert publish_pricing(client, version_id).status_code == 200
    checkout_response = client.post(
        "/api/pricing/site/checkout",
        json={"price_code": "site.masterclass.consult"},
    )
    raw_product = checkout_response.json()["cart_command"].split(":", 1)[1].rsplit("=", 1)[0]

    response = client.post(
        "/integrations/tilda/payments",
        data={
            "Email": "tampered@example.test",
            "orderid": "pricing-order-tampered",
            "paymentid": "pricing-payment-tampered",
            "products": raw_product,
            "price": "1",
            "Currency": "RUB",
            "Payment status": "Paid",
        },
        headers={"X-Tilda-Webhook-Token": TOKEN},
    )
    assert response.status_code == 422
    assert "price does not match" in response.json()["detail"]
    with factory() as db:
        assert db.scalar(select(func.count(Payment.id))) == 0
        assert db.scalar(select(func.count(UserAccess.id))) == 0
    app.dependency_overrides.clear()


def test_intensive_offer_discounts_checkout_but_binds_access_to_payer_email() -> None:
    client, factory = make_client(enabled=True)
    version_id = seed_draft(factory)
    assert publish_pricing(client, version_id).status_code == 200

    with factory() as db:
        user = User(display_name="Клиент из Telegram", data_origin="native")
        db.add(user)
        db.flush()
        offer = UserOffer(
            user_id=user.id,
            stage_code="intensive_day4_discount",
            started_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=72),
            status="active",
            snapshot={"offer_id": "intensive-day4-1000", "discount_amount": 1000},
        )
        db.add(offer)
        db.commit()
        user_id = user.id
        token = create_offer_token(db, user.id, offer.expires_at)
        second_token = create_offer_token(db, user.id, offer.expires_at)
        db.commit()

    prices = client.get("/api/pricing/site", params={"intensive_offer": token})
    assert prices.status_code == 200
    assert prices.json()["tariffs"][0]["compare_at_amount"] == 17700
    assert prices.json()["tariffs"][0]["sale_amount"] == 15900
    assert prices.json()["tariffs"][0]["personal_sale_amount"] == 14900
    assert prices.json()["intensive_offer"]["discount_amount"] == 1000

    checkout_response = client.post(
        "/api/pricing/site/checkout",
        json={
            "price_code": "site.masterclass.consult",
            "intensive_offer": token,
        },
    )
    assert checkout_response.status_code == 200
    assert checkout_response.json()["amount"] == 14900
    repeated_checkout = client.post(
        "/api/pricing/site/checkout",
        json={
            "price_code": "site.masterclass.consult",
            "intensive_offer": token,
        },
    )
    assert repeated_checkout.status_code == 409
    repeated_with_fresh_link = client.post(
        "/api/pricing/site/checkout",
        json={
            "price_code": "site.masterclass.consult",
            "intensive_offer": second_token,
        },
    )
    assert repeated_with_fresh_link.status_code == 409
    with factory() as db:
        pending_checkout = db.scalar(select(OfferCheckout))
        assert pending_checkout is not None
        pending_checkout.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    renewed_checkout = client.post(
        "/api/pricing/site/checkout",
        json={
            "price_code": "site.masterclass.consult",
            "intensive_offer": token,
        },
    )
    assert renewed_checkout.status_code == 200
    assert renewed_checkout.json()["cart_command"] != checkout_response.json()["cart_command"]
    raw_product = renewed_checkout.json()["cart_command"].split(":", 1)[1].rsplit("=", 1)[0]

    payment_payload = {
        "Name": "Клиент из Telegram",
        "Email": "messenger-buyer@example.test",
        "orderid": "pricing-intensive-order-1",
        "paymentid": "pricing-intensive-payment-1",
        "products": raw_product,
        "price": "14900",
        "Currency": "RUB",
        "Payment status": "Processing",
    }
    processing = client.post(
        "/integrations/tilda/payments",
        data=payment_payload,
        headers={"X-Tilda-Webhook-Token": TOKEN},
    )
    assert processing.status_code == 200
    processing_offer = client.post(
        "/api/pricing/site/checkout",
        json={
            "price_code": "site.masterclass.consult",
            "intensive_offer": token,
        },
    )
    assert processing_offer.status_code == 409
    payment = client.post(
        "/integrations/tilda/payments",
        data={**payment_payload, "Payment status": "Paid"},
        headers={"X-Tilda-Webhook-Token": TOKEN},
    )
    assert payment.status_code == 200
    with factory() as db:
        checkout = db.scalar(select(OfferCheckout))
        stored_payment = db.scalar(select(Payment))
        email = db.scalar(select(UserEmail))
        assert stored_payment is not None
        assert checkout is not None and checkout.user_id == stored_payment.user_id
        assert checkout.offer_code.startswith("intensive-day4-1000:")
        assert stored_payment.user_id != user_id
        assert email is not None and email.user_id == stored_payment.user_id
        assert db.scalar(select(func.count(User.id))) == 2
    used_offer = client.post(
        "/api/pricing/site/checkout",
        json={
            "price_code": "site.masterclass.consult",
            "intensive_offer": token,
        },
    )
    assert used_offer.status_code == 409
    app.dependency_overrides.clear()


def test_publish_consultation_price_and_support_in_one_pricing_revision():
    client, factory = make_client(enabled=True)
    try:
        active = active_with_disabled_original(client, factory)
        draft = create_pricing_draft(client).json()["version"]
        update = source_update(draft["source"])
        consult = next(row for row in update["entries"] if row["code"] == "site.masterclass.consult")
        consult.update(regular_amount=22500, compare_at_amount=22500, sale_amount=16800, course_support_amount=3000)
        response = client.put(f"/admin/api/pricing/versions/{draft['id']}", json={
            **pricing_guards(client, draft["id"]), **update,
        })
        assert response.status_code == 200, response.text
        assert client.get("/api/pricing/site").json()["version"] == active["version_number"]
        assert publish_pricing(client, draft["id"]).status_code == 200
        tariffs = client.get("/api/pricing/site").json()["tariffs"]
        public = next(row for row in tariffs if row["code"] == "site.masterclass.consult")
        assert (public["compare_at_amount"], public["sale_amount"], public["course_support_amount"]) == (22500, 16800, 3000)
        assert all("course_support_amount" not in row for row in tariffs if row is not public)
    finally:
        app.dependency_overrides.clear()


def test_discussion_release_registers_product_without_rewriting_published_prices():
    from app.access_service import DISCUSSION_ACCESS
    from app.access_routes import account_payload
    from app.masterclass_routes import build_offers, create_offer_checkout_record
    from app.models import OfferStage, UserEmail
    from app.product_catalog_service import active_product_catalog
    from app.public_site_content_service import active_public_site_document
    from app.tilda_service import grant_payment_access
    from fastapi import HTTPException

    migration = import_module("migrations.versions.20261203_0056_masterclass_discussion_sales")
    client, factory = make_client(enabled=True)
    try:
        old = active_with_disabled_original(client, factory)
        with factory() as db:
            active_product_catalog(db)
            for product in ("recipes", "calories", "consultation"):
                active_public_site_document(db, product)
            db.add(PriceEntry(
                version_id=uuid.UUID(old["id"]), code="site.masterclass.recipes",
                name="В группе", section="site_tariffs", product_code="MASTERCLASS_RECIPES",
                sale_amount=11800, resource_codes=["ACCESS_MASTERCLASS", "ACCESS_RECIPES"],
                metadata_json={"group_start_date":"2026-12-05"},
            ))
            db.commit()
        with factory.begin() as db:
            migration.register_product(db.connection())
            migration.publish_copy(db.connection())
            migration.publish_prices(db.connection())
        public = client.get("/api/pricing/site").json()
        assert public["version"] != old["version_number"]
        consult = next(row for row in public["tariffs"] if row["code"] == "site.masterclass.consult")
        assert DISCUSSION_ACCESS in consult["resource_codes"]
        assert "30 дней" in consult["discussion_description"]
        assert [item["icon"] for item in consult["benefits"]] == ["book", "pot", "grid", "chat", "chat", "clipboard", "gift"]
        assert consult["benefits"][3]["text"] == "Раздел «Обсуждения»"
        middle = next(row for row in public["tariffs"] if row["code"] == "site.masterclass.recipes")
        assert DISCUSSION_ACCESS in middle["resource_codes"]
        assert "group_start_date" not in middle
        assert middle["benefits"][-1] == {
            "icon": "chat",
            "text": "Раздел «Обсуждения». Читайте ответы на чужие вопросы и задавайте свои.",
        }
        assert "30 дней" in middle["discussion_description"]
        with factory.begin() as db:
            active = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
            price = db.scalar(select(PriceEntry).where(
                PriceEntry.version_id == active.id, PriceEntry.code == "product.discussion",
            ))
            assert price.sale_amount == Decimal(2900)
            old_consult = db.scalar(select(PriceEntry).where(
                PriceEntry.version_id == uuid.UUID(old["id"]), PriceEntry.code == "site.masterclass.consult",
            ))
            assert DISCUSSION_ACCESS not in old_consult.resource_codes
            user = User(display_name="Participant")
            db.add(user)
            db.flush()
            now = datetime.now(timezone.utc)
            db.add(OfferStage(code="standard", name="standard", status="active", duration_hours=0, pricing={}))
            for code, amount, rights in [
                ("site.masterclass.basic", 7800, ["ACCESS_MASTERCLASS"]),
                ("product.recipes", 3900, []), ("product.calories", 3900, []),
                ("product.consultation", 8900, []), ("upsell.standard.single", 3900, []),
                ("upsell.standard.consultation", 8900, []),
                *[(f"upsell.standard.bundle.{n}", n * 3900, []) for n in range(1, 5)],
            ]:
                db.add(PriceEntry(version_id=active.id, code=code, name=code, section="products", sale_amount=amount, resource_codes=rights))
            db.add(Payment(user_id=user.id, source="robokassa", product_name_raw="Минимальный",
                           price_entry_code="site.masterclass.basic", amount=6800, payment_status="paid"))
            db.add(UserEmail(user_id=user.id, email_original="basic@example.test",
                             email_normalized="basic@example.test", source="test"))
            base_resource = db.scalar(select(Resource).where(Resource.code == "ACCESS_MASTERCLASS"))
            db.add(UserAccess(user_id=user.id, resource_id=base_resource.id, source="test", granted_at=now))
            db.flush()
            options = build_offers(
                db, user, "offers-hub", use_pricing_catalog=True,
                owned_resources_override={"ACCESS_MASTERCLASS"}, focus_product_code="discussion",
            )
            single = next(card for card in options["offers"] if card["code"] == "single:discussion")
            upgrade = next(card for card in options["offers"] if card["code"] == "upgrade:discussion")
            assert (single["price"], single["items"]) == (2900, ["discussion"])
            assert "30 дней" in options["product_presentations"]["discussion"]["canonical_html"]
            assert (upgrade["price"], upgrade["items"]) == (5000, ["recipes", "discussion"])
            ladder = build_offers(
                db, user, "offers-hub", use_pricing_catalog=True,
                owned_resources_override={"ACCESS_MASTERCLASS"},
            )
            assert [(card["code"], card["price"], card["items"]) for card in ladder["offers"]] == [
                ("upgrade:discussion", 5000, ["recipes", "discussion"]),
                ("upgrade:consultation", 13000, ["recipes", "discussion", "calories", "consultation"]),
            ]
            after_middle = build_offers(
                db, user, "offers-hub", use_pricing_catalog=True,
                owned_resources_override={"ACCESS_MASTERCLASS", "ACCESS_RECIPES", DISCUSSION_ACCESS},
            )
            assert [(card["price"], card["items"]) for card in after_middle["offers"]] == [
                (8000, ["calories", "consultation"]),
            ]
            for first, later in ((single, upgrade), (upgrade, single)):
                with db.begin_nested() as example:
                    saved = create_offer_checkout_record(db, user, options, first)
                    invoice = Payment(user_id=user.id, source="robokassa", product_name_raw=saved.title,
                                      payment_status="pending", amount=saved.amount)
                    db.add(invoice)
                    db.flush()
                    saved.payment_id = invoice.id
                    db.flush()
                    with pytest.raises(HTTPException) as conflict:
                        create_offer_checkout_record(db, user, options, later)
                    assert conflict.value.status_code == 409
                    example.rollback()
            checkout = create_offer_checkout_record(db, user, options, single)
            payment = Payment(
                user_id=user.id, source="robokassa", product_name_raw=checkout.title,
                payment_status="paid", amount=price.sale_amount,
            )
            db.add_all([checkout, payment])
            db.flush()
            assert grant_payment_access(db, payment, checkout, now)
            db.flush()
            assert not grant_payment_access(db, payment, checkout, now + timedelta(days=1))
            right = db.scalar(select(UserAccess).join(Resource).where(Resource.code == DISCUSSION_ACCESS))
            assert right.expires_at - right.granted_at == timedelta(days=30)
            future_start = now + timedelta(days=2)
            dated = Payment(
                user_id=user.id, source="robokassa", product_name_raw="Датированный заказ",
                payment_status="paid", amount=price.sale_amount,
                raw_payload={"group_start_at":future_start.isoformat()},
            )
            db.add(dated)
            db.flush()
            assert grant_payment_access(db, dated, checkout, now)
            db.flush()
            dated_right = db.scalar(select(UserAccess).where(UserAccess.source_payment_id == dated.id))
            stored_expiry = dated_right.expires_at.replace(tzinfo=timezone.utc)
            assert stored_expiry == future_start + timedelta(days=30)
        with factory() as db:
            assert account_payload("basic@example.test", db)["masterclass_upgrade_available"]
    finally:
        app.dependency_overrides.clear()


def test_staged_catalog_uses_one_grid_and_credits_settled_products():
    from app.access_service import DISCUSSION_ACCESS
    from app.course_structure_service import course_context
    from app.legacy_upgrade_service import CONFIRMED_STAGE, confirmed_offer_payload
    from app.masterclass_routes import build_offers, offer_stage, open_course_day
    from app.models import OfferStage, UserOffer
    from scripts.publish_staged_masterclass_prices import publish

    client, factory = make_client(enabled=True)
    try:
        with factory() as db:
            version = PricingVersion(version_number=1, name="Existing catalog", status="active", created_by="test")
            db.add(version)
            db.flush()
            rows = {
                "site.masterclass.basic": 7800, "site.masterclass.recipes": 11800,
                "site.masterclass.consult": 16800, "product.recipes": 3900,
                "product.calories": 3900, "product.discussion": 2900, "product.consultation": 8900,
            }
            for stage, single in zip(("early", "second", "review", "last_week", "standard"),
                                     (2900, 3300, 3500, 3800, 3900), strict=True):
                db.add(OfferStage(code=stage, name=stage, status="active", duration_hours=72,
                                  pricing={"site_short": {"consultation_addon": 7000}}))
                rows[f"upsell.{stage}.single"] = single
                rows.update({f"upsell.{stage}.bundle.{n}": single * n for n in range(1, 5)})
            rows.update({"upsell.review.consultation": 7500,
                         "upsell.last_week.consultation": 8400, "upsell.standard.consultation": 8900})
            section_by_prefix = {"site": "site_tariffs", "product": "products", "upsell": "offer_stages"}
            for code, amount in rows.items():
                db.add(PriceEntry(version_id=version.id, code=code, section=section_by_prefix[code.split(".")[0]],
                                  name=code, sale_amount=amount, enabled=True))
            db.commit()
            assert publish(db)["status"] == "published"
            assert publish(db)["status"] == "already_published"

            published = client.get("/admin/api/pricing").json()["active_revision"]
            scenario = client.post("/admin/api/pricing/offer-preview", json={
                "version": published["id"], "surface": "both", "tariff": "MASTERCLASS_BASIC",
                "stage_offers": {"early": {"recipes": {"show": True, "price": 5555}}},
            })
            assert scenario.status_code == 200
            scheduled = scenario.json()["stages"]
            assert all(
                set(offer["surfaces"]) == {"course", "account"}
                for stage in scheduled for offer in stage["offers"]
            )
            assert [stage["stage"] for stage in scheduled if any(
                offer["matrix_key"] == "full" for offer in stage["offers"]
            )] == ["review", "last_week", "standard"]
            start = scenario.json()["stages"][0]["offers"]
            recipe = next(offer for offer in start if offer["code"] == "single:recipes")
            assert recipe["amount"] == 5555
            assert set(recipe["surfaces"]) == {"course", "account"}
            assert client.get("/admin/api/pricing").json()["active_revision"] == published
            preview_request = {
                "version": published["id"], "tariff": "MASTERCLASS_BASIC", "preview_stage": "early",
                "stage_offers": {"early": {"recipes": {"show": True, "price": 5555}}},
            }
            account_preview = client.post("/admin/api/pricing/offer-preview", json=preview_request)
            course_preview = client.post("/admin/api/pricing/offer-preview", json={**preview_request, "surface": "course"})
            assert account_preview.status_code == course_preview.status_code == 200
            assert account_preview.json()["offer"]["offers"] == course_preview.json()["offer"]["offers"]
            preview_card = next(card for card in account_preview.json()["offer"]["offers"] if card["code"] == "single:recipes")
            assert preview_card["price"] == 5555
            assert account_preview.json()["offer"]["product_presentations"]["recipes"]["name"]
            public_names = account_preview.json()["offer"]["product_names"]
            assert public_names["masterclass"]["short"] == "Мастер-класс"
            assert public_names["discussion"]["full"] == "Раздел обсуждений"
            assert public_names["app:metabolism"]["full"] == "Авторский калькулятор метаболизма"

            draft = create_pricing_draft(client)
            assert draft.status_code == 200
            revision = client.get("/admin/api/pricing").json()["draft_revision"]
            draft_preview = client.post("/admin/api/pricing/offer-preview", json={
                "version": revision["id"], "tariff": "MASTERCLASS_BASIC", "preview_stage": "standard",
                "tariff_prices": {"site.masterclass.consult": 17800},
                "product_prices": {"product.calories": 4000},
            })
            assert draft_preview.status_code == 200
            full_offer = next(card for card in draft_preview.json()["offer"]["offers"]
                              if card["code"] == "upgrade:consultation")
            assert full_offer["price"] == 14000
            after_preview = client.get("/admin/api/pricing").json()
            assert after_preview["draft_revision"] == revision
            assert after_preview["active_revision"] == published
            with_legacy_flag = client.post("/admin/api/pricing/offer-preview", json={
                "version": published["id"], "surface": "both", "tariff": "MASTERCLASS_BASIC",
                "stage_offers": {"early": {"recipes": {"show": True, "price": 5555}}},
                "partial_bundles": True,
            })
            assert with_legacy_flag.status_code == 200
            assert with_legacy_flag.json() == scenario.json()
            enrolled = client.post("/admin/api/pricing/offer-preview", json={
                "version": published["id"], "surface": "both", "tariff": "MASTERCLASS_RECIPES",
            }).json()
            assert all("single:recipes" not in {offer["code"] for offer in stage["offers"]} for stage in enrolled["stages"])

            def prices(place, stage, owned, focus=None, user=None):
                result = build_offers(db, user, place, use_pricing_catalog=True, stage_override=stage,
                                      owned_resources_override={"ACCESS_MASTERCLASS", *owned}, focus_product_code=focus)
                return {tuple(card["items"]): card["price"] for card in result["offers"]}

            assert prices("day-1-offer", "early", set()) == {
                ("recipes",): 2900, ("discussion",): 2900,
                ("recipes", "discussion"): 3500, ("recipes", "discussion", "calories"): 5900,
            }
            assert prices("offers-hub", "review", set(), "consultation") == {("consultation",): 8900}
            after_consult = prices("closing-review", "review", {"ACCESS_CONSULTATION"})
            assert after_consult == {("recipes", "discussion", "calories"): 6900}
            assert prices("day-1-offer", "early", {"ACCESS_RECIPES", DISCUSSION_ACCESS}) == {("calories",): 2400}
            assert prices("recipes-part-2-gate", "second", {"ACCESS_RECIPES"}) == {
                ("calories",): 3300, ("discussion", "calories"): 4900,
            }

            user = User(display_name="Participant")
            db.add(user)
            db.flush()
            now = datetime.now(timezone.utc)
            db.add(UserOffer(user_id=user.id, stage_code=CONFIRMED_STAGE, status="active", started_at=now))
            db.flush()
            assert confirmed_offer_payload(db, user, set())["offers"][0]["price"] == 1900
            assert confirmed_offer_payload(db, user, {"ACCESS_MASTERCLASS"})["offers"][0]["price"] == 4000
            lesson = open_course_day(db, user, course_context(db), 1, now)
            assert confirmed_offer_payload(db, user, {"ACCESS_MASTERCLASS"}) is None
            window_row = db.scalar(select(UserOffer).where(UserOffer.user_id == user.id, UserOffer.stage_code == "early"))
            assert window_row is not None
            stage, window = offer_stage(db, user, "day-1-offer", readonly=True, staged=True)
            assert stage.code == "early"
            assert window.expires_at - window.started_at == timedelta(hours=72)
            lesson.first_opened_at = now - timedelta(hours=73)
            window_row.started_at = lesson.first_opened_at
            window_row.expires_at = now - timedelta(hours=1)
            db.flush()
            assert offer_stage(db, user, "recipes-part-1-gate", readonly=True, staged=True)[0].code == "second"
            assert offer_stage(db, user, "offers-hub", readonly=True, staged=True)[0].code == "second"

            masterclass = Resource(code="ACCESS_MASTERCLASS", name="Masterclass", status="active")
            db.add(masterclass)
            db.flush()
            db.add(UserAccess(user_id=user.id, resource_id=masterclass.id, source="test", granted_at=now))
            db.flush()
            course = build_offers(db, user, "recipes-part-1-gate", use_pricing_catalog=True, include_catalog_content=False)
            account = build_offers(db, user, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            assert course["stage"] == account["stage"] == "second"
            assert course["offers"] and course["offers"] == account["offers"]

            payment = Payment(user_id=user.id, source="robokassa", product_name_raw="Все дополнения",
                              payment_status="paid", amount=5900, currency="RUB")
            db.add(payment)
            db.flush()
            for code in ("ACCESS_RECIPES", "ACCESS_CALORIES", DISCUSSION_ACCESS):
                resource = Resource(code=code, name=code, status="active")
                db.add(resource)
                db.flush()
                db.add(UserAccess(user_id=user.id, resource_id=resource.id, source="test",
                                  source_payment_id=payment.id, granted_at=now))
            db.flush()
            owned = {"ACCESS_RECIPES", "ACCESS_CALORIES", DISCUSSION_ACCESS}
            assert prices("closing-review", "review", owned, user=user) == {("consultation",): 7000}
            payment.amount = 7800
            db.flush()
            assert prices("offers-hub", "standard", owned, user=user) == {("consultation",): 7000}
    finally:
        app.dependency_overrides.clear()


def test_personal_loyalty_assignment_starts_on_own_account_entry_and_credits_purchases(monkeypatch):
    from app.account_security import password_hash
    from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, ACCOUNT_VIEW_HEADER
    from app.loyalty_offers import campaign_code, stored_window
    from app.masterclass_routes import build_offers
    from app.models import AccountCredential, OfferStage, UserCoursePolicy
    from fastapi import HTTPException
    from scripts.publish_staged_masterclass_prices import publish
    from test_robokassa_payments import certificate_pair

    _, factory = make_client(enabled=True)
    monkeypatch.setattr("app.pricing_routes._preview_checkout_rate_state", {})
    monkeypatch.setattr("app.main.SessionLocal", factory)
    _, certificate = certificate_pair()
    settings = app.dependency_overrides[get_settings]().model_copy(update={"robokassa_receipt_tax":"none", "robokassa_jws_certificate_base64":certificate,"robokassa_checkout_enabled":True, "robokassa_test_mode":True, "robokassa_merchant_login":"test", "robokassa_password_1":"pass-one", "robokassa_password_2":"pass-two", "robokassa_test_password_1":"test-pass", "allowed_origins":"https://edabalans.ru"})
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr("app.client_board_routes.get_settings", lambda: settings)
    client = TestClient(app, base_url="https://edabalans.ru")
    try:
        with factory() as db:
            version = PricingVersion(version_number=1, name="Existing catalog", status="active", created_by="test")
            user = User(status="active")
            db.add_all([version, user])
            db.flush()
            user_id = user.id
            manager = User(status="active")
            db.add(manager)
            db.flush()
            db.add_all([UserEmail(user_id=manager.id, email_normalized=ACCOUNT_MANAGER_EMAIL, email_original=ACCOUNT_MANAGER_EMAIL, is_primary=True, source="test"),
                        AccountCredential(user_id=manager.id, password_hash=password_hash("Test-Password-9", settings.app_auth_secret), password_version=1, issued_via="test")])
            db.add_all([UserEmail(user_id=user.id, email_normalized="member@example.test", email_original="member@example.test", is_primary=True, source="test"),
                        AccountCredential(user_id=user.id, password_hash=password_hash("Test-Password-9", settings.app_auth_secret), password_version=1, issued_via="test")])
            resources = {code: Resource(code=code, name=code, status="active") for code in
                         ("ACCESS_MASTERCLASS", "ACCESS_RECIPES", "ACCESS_CALORIES", "ACCESS_MASTERCLASS_DISCUSSION", "ACCESS_CONSULTATION")}
            db.add_all(resources.values())
            db.flush()
            db.add(UserAccess(user_id=user.id, resource_id=resources["ACCESS_MASTERCLASS"].id,
                              source="manual", granted_at=datetime.now(timezone.utc)))
            rows = {"site.masterclass.basic": 7800, "site.masterclass.recipes": 10800,
                    "site.masterclass.consult": 16800, "product.recipes": 3900,
                    "product.calories": 3900, "product.discussion": 2900, "product.consultation": 8900}
            for stage, amount in zip(("early", "second", "review", "last_week", "standard"), (2900, 3300, 3500, 3800, 3900), strict=True):
                db.add(OfferStage(code=stage, name=stage, status="active", duration_hours=72, pricing={"site_short": {"consultation_addon": 7000}}))
                rows[f"upsell.{stage}.single"] = amount
                rows.update({f"upsell.{stage}.bundle.{n}": amount*n for n in range(1, 5)})
            rows.update({"upsell.review.consultation": 7500, "upsell.last_week.consultation": 8400, "upsell.standard.consultation": 8900})
            for code, amount in rows.items():
                db.add(PriceEntry(version_id=version.id, code=code, section={"site": "site_tariffs", "product": "products", "upsell": "offer_stages"}[code.split(".")[0]], name=code, sale_amount=amount, enabled=True))
            db.commit()
            publish(db)
        path = f"/admin/client-board/api/{user_id}"
        assert client.post(path+"/personal-loyalty").status_code == 403
        result = client.post(path+"/personal-loyalty", headers={"X-Client-Board-Request": "1"})
        assert result.status_code == 200 and result.json()["personal_loyalty"]["status"] == "pending"
        preview = client.get(path+"/current-offers").json()
        assert preview["personal_loyalty"]["expires_at"] is None
        assert sorted(card["amount"] for card in preview["offers"]) == [1499]*3+[2499]*3+[3499,8900]
        manager_client = TestClient(app, base_url="https://edabalans.ru")
        assert manager_client.post("/api/account-auth/login", json={"email":ACCOUNT_MANAGER_EMAIL,"password":"Test-Password-9"}).status_code == 200
        managed_headers={ACCOUNT_VIEW_HEADER:str(user_id), "X-Account-Entry":"1"}
        assert manager_client.get("/api/account-auth/account",headers=managed_headers).json()["personal_loyalty"]["status"] == "pending"
        assert manager_client.post("/api/account-auth/account-entry",headers=managed_headers).status_code == 403
        assert client.post("/api/account-auth/login", json={"email": "member@example.test", "password": "Test-Password-9"}).status_code == 200
        assert client.get("/api/account-auth/account").json()["personal_loyalty"]["status"] == "pending"
        assert client.post("/api/account-auth/account-entry", headers={"X-Account-Entry": "1", "Sec-Fetch-Site": "cross-site"}).status_code == 403
        activated = client.post("/api/account-auth/account-entry", headers={"X-Account-Entry": "1"}).json()
        assert activated["personal_loyalty"]["status"] == "active"
        assert client.post("/api/account-auth/account-entry", headers={"X-Account-Entry": "1"}).json()["personal_loyalty"] == activated["personal_loyalty"]
        offers = client.get("/api/masterclass/account-offers",params={"email":"member@example.test"}).json()
        recipes = next(card for card in offers["offers"] if card["items"] == ["recipes"])
        endpoint = "/api/payments/robokassa/account-offers/checkout"
        checkout_body = {"offer_code":recipes["code"], "expected_price":1499, "accept_offer":True, "data_consent":True}
        headers = {"Origin":"https://edabalans.ru"}
        assert client.post(endpoint,json={**checkout_body,"expected_price":1000},headers=headers).status_code == 409
        invoice = client.post(endpoint,json=checkout_body,headers=headers)
        assert invoice.status_code == 200, invoice.text
        assert invoice.json()["amount"] == 1499
        calories = next(card for card in offers["offers"] if card["items"] == ["calories"])
        independent_invoice = client.post(endpoint,json={**checkout_body,"offer_code":calories["code"]},headers=headers)
        assert independent_invoice.status_code == 200 and independent_invoice.json()["amount"] == 1499
        with factory() as db:
            user = db.get(User, user_id)
            row = stored_window(db, user_id)
            assert row.expires_at-row.started_at == timedelta(hours=72)
            payload = build_offers(db, user, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            cards = {tuple(card["items"]): card for card in payload["offers"]}
            assert set(cards) == {("recipes",), ("calories",), ("discussion",), ("recipes", "calories"), ("recipes", "discussion"), ("calories", "discussion"), ("recipes", "calories", "discussion"), ("consultation",)}
            checkout = db.scalar(select(OfferCheckout).where(OfferCheckout.offer_code == recipes["code"]))
            assert checkout.offer_code.startswith(campaign_code(row)) and checkout.amount == 1499
            assert checkout.pricing_version_id is not None
            payment = db.get(Payment, checkout.payment_id)
            payment.payment_status = "paid"
            checkout.status = "paid"
            resource_id = db.scalar(select(Resource.id).where(Resource.code=="ACCESS_RECIPES"))
            db.add(UserAccess(user_id=user.id, resource_id=resource_id, source="manual", granted_at=datetime.now(timezone.utc)))
            db.commit()
            result = build_offers(db, user, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            prices = {tuple(card["items"]): card["price"] for card in result["offers"]}
            assert prices == {("calories",): 1000, ("discussion",): 1000, ("calories", "discussion"): 2000, ("consultation",): 8900}
            duplicate = Payment(user_id=user.id, source="robokassa", product_name_raw="Duplicate", amount=1499, payment_status="paid", amount_is_estimated=False, currency="RUB")
            db.add(duplicate)
            db.flush()
            db.add(OfferCheckout(user_id=user.id, offer_code=checkout.offer_code, title=checkout.title,
                                 items=checkout.items, amount=1499, expires_at=checkout.expires_at,
                                 status="paid", payment_id=duplicate.id))
            db.commit()
            duplicate_prices = build_offers(db, user, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            assert {tuple(card["items"]): card["price"] for card in duplicate_prices["offers"]} == prices
            recipe_entry = db.scalar(select(PriceEntry).where(PriceEntry.version_id==checkout.pricing_version_id, PriceEntry.code=="product.recipes"))
            recipe_entry.enabled = False
            db.commit()
            disabled_after_purchase = build_offers(db,user,"offers-hub",use_pricing_catalog=True,readonly=True,include_catalog_content=False)
            assert {tuple(card["items"]):card["price"] for card in disabled_after_purchase["offers"]} == prices
            recipe_entry.enabled = True
            row.expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
            db.commit()
            ordinary = build_offers(db, user, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            assert ordinary["personal_loyalty"] is None
            expired_code = next(card["code"] for card in result["offers"] if card["items"]==["calories"])
            assert client.post(endpoint,json={**checkout_body,"offer_code":expired_code,"expected_price":1000},headers=headers).status_code==409
            historical = User(status="active")
            db.add(historical)
            db.flush()
            for code in ("ACCESS_MASTERCLASS", "ACCESS_RECIPES"):
                right = db.scalar(select(Resource.id).where(Resource.code==code))
                db.add(UserAccess(user_id=historical.id, resource_id=right, source="manual", granted_at=datetime.now(timezone.utc)))
            db.commit()
            ordinary_second = build_offers(db, historical, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            assert ordinary_second["personal_loyalty"] is None
            from app.loyalty_offers import assign, start
            mc_id = db.scalar(select(Resource.id).where(Resource.code=="ACCESS_MASTERCLASS"))
            policy = UserCoursePolicy(user_id=historical.id,resource_id=mc_id,source="test",start_mode="blocked")
            db.add(policy)
            db.commit()
            with pytest.raises(HTTPException) as prevented:
                assign(db,historical)
            assert prevented.value.status_code == 409
            policy.start_mode="open"
            db.commit()
            result=client.post(f"/admin/client-board/api/{historical.id}/personal-loyalty",json={"discussion_lifetime":True},headers={"X-Client-Board-Request":"1"})
            assert result.status_code==200 and result.json()["personal_loyalty"]["discussion_lifetime"] is True
            start(db, historical)
            personal_second = build_offers(db, historical, "offers-hub", use_pricing_catalog=True, readonly=True, include_catalog_content=False)
            assert {tuple(card["items"]): card["price"] for card in personal_second["offers"]} == {
                ("calories",): 1499, ("discussion",): 1499, ("calories", "discussion"): 2499, ("consultation",): 8900}
            assert personal_second["personal_loyalty"]["discussion_lifetime"] is True
            assert all(bool(card.get("access_note")) == ("discussion" in card["items"]) for card in personal_second["offers"])
            assert personal_second["product_presentations"]["discussion"]["access_note"]
    finally:
        app.dependency_overrides.clear()
