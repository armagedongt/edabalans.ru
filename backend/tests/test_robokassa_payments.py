import base64
import hashlib
import json
import os
import pytest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, unquote_plus, urlsplit

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding, rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, func, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.intensive_web_access import (  # noqa: E402
    create_offer_token,
    issue_access_token,
    issue_checkout_source_context,
)
from app.account_security import token_hash  # noqa: E402
from app.auth import require_admin  # noqa: E402
from app.account_auth_routes import COOKIE_NAME  # noqa: E402
from app.app_auth import create_placement_token  # noqa: E402
from app.application_access_service import application_access_state  # noqa: E402
from app.legal_service import LEGAL_DOCUMENTS  # noqa: E402
from app.main import app  # noqa: E402
from app.pricing_routes import _preview_checkout_rate_lock, _preview_checkout_rate_state  # noqa: E402
from app.models import (  # noqa: E402
    AccountCredential,
    AccountSession,
    AccountOnboarding,
    MessengerLinkToken,
    OfferCheckout,
    PersonalAccessLink,
    OwnerPaymentNotification,
    Payment,
    PaymentBrowserGrant,
    PriceEntry,
    PricingVersion,
    Product,
    Resource,
    User,
    UserAccess,
    UserLegalAcceptance,
    UserCoursePolicy,
    UserEmail,
    UserOffer,
    RecurringSubscription,
    TelegramTrackingEvent,
)
from app.robokassa_service import _result_public_key  # noqa: E402
import app.robokassa_subscription_service as subscription_service  # noqa: E402


def certificate_pair(
    encoding: serialization.Encoding = serialization.Encoding.DER,
) -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "robokassa.test")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    certificate_bytes = certificate.public_bytes(encoding)
    return key, base64.b64encode(certificate_bytes).decode("ascii")


def make_client(
    *,
    test_mode: bool = True,
    live_probe_enabled: bool = False,
    account_onboarding_enabled: bool = False,
) -> tuple[TestClient, sessionmaker[Session], rsa.RSAPrivateKey]:
    with _preview_checkout_rate_lock:
        _preview_checkout_rate_state.clear()
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    key, certificate = certificate_pair()
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_auth_secret="robokassa-tests",
        allowed_origins="https://похудение-это-есть.рф",
        account_onboarding_enabled=account_onboarding_enabled,
        smtp_host="smtp.example.test",
        smtp_from_email="noreply@example.test",
        account_public_url="https://edabalans.ru/lk",
        robokassa_checkout_enabled=True,
        robokassa_live_probe_enabled=live_probe_enabled,
        robokassa_test_mode=test_mode,
        robokassa_merchant_login="edabalans-test",
        robokassa_password_1="production-password-1",
        robokassa_password_2="production-password-2",
        robokassa_test_password_1="test-password-1",
        robokassa_recurring_worker_enabled=True,
        robokassa_hash_algorithm="sha256",
        robokassa_jws_certificate_base64=certificate,
        robokassa_receipt_tax="none",
    )

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app, base_url="https://app.edabalans.ru"), factory, key


def test_official_pem_certificate_format_is_accepted() -> None:
    _, certificate = certificate_pair(serialization.Encoding.PEM)
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_auth_secret="robokassa-tests",
        robokassa_jws_certificate_base64=certificate,
    )

    assert isinstance(_result_public_key(settings), rsa.RSAPublicKey)


def seed_catalog(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        product = Product(code="MASTERCLASS_BASIC", name="Минимальный")
        resource = Resource(code="ACCESS_MASTERCLASS", name="Мастер-класс")
        version = PricingVersion(
            version_number=1,
            name="Тестовые цены",
            status="active",
            created_by="test",
            activated_at=datetime.now(timezone.utc),
        )
        db.add_all([product, resource, version])
        db.flush()
        db.add(
            PriceEntry(
                version_id=version.id,
                code="site.masterclass.basic",
                section="site_tariffs",
                name="Минимальный",
                product_code=product.code,
                resource_codes=[resource.code],
                regular_amount=Decimal("6900"),
                compare_at_amount=Decimal("6900"),
                sale_amount=Decimal("5900"),
                enabled=True,
                sort_order=10,
            )
        )
        db.commit()


def seed_subscription_catalog(
    factory: sessionmaker[Session], *, with_user: bool = True
) -> uuid.UUID | None:
    seed_catalog(factory)
    with factory() as db:
        version = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
        db.add(
            PriceEntry(
                version_id=version.id,
                code="subscription.coaching.monthly",
                section="subscriptions",
                name="Индивидуальное сопровождение — 1 месяц",
                product_code="COACHING",
                resource_codes=[],
                regular_amount=Decimal("9800"),
                compare_at_amount=Decimal("9800"),
                sale_amount=Decimal("9800"),
                enabled=True,
                sort_order=10,
            )
        )
        if not with_user:
            db.commit()
            return None
        user = User(display_name="Участник", data_origin="native")
        db.add(user)
        db.flush()
        db.add_all(
            [UserEmail(
                user_id=user.id,
                email_original="member@example.test",
                email_normalized="member@example.test",
                source="test",
                verification_status="verified",
            ),
            AccountCredential(
                user_id=user.id,
                password_hash="not-used-in-subscription-test",
                password_version=1,
                issued_via="test",
            )]
        )
        db.commit()
        return user.id


def signed_result(
    key: rsa.RSAPrivateKey,
    invoice_id: str,
    amount: str,
    *,
    operation_id: str = "operation-1",
    shop: str = "edabalans-test",
    state: str = "OK",
) -> str:
    header = {"typ": "JWT", "alg": "RS256"}
    payload = {
        "header": {
            "type": "PaymentStateNotification",
            "version": "1.0.0",
            "timestamp": str(int(datetime.now(timezone.utc).timestamp())),
        },
        "data": {
            "shop": shop,
            "opKey": operation_id,
            "invId": invoice_id,
            "paymentMethod": "BankCard",
            "incSum": amount,
            "state": state,
        },
    }

    def encoded(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    signing_input = f"{encoded(header)}.{encoded(payload)}"
    signature = key.sign(
        signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256()
    )
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"


def create_checkout(
    client: TestClient,
    *,
    email: str = "buyer@example.test",
    source_context: str | None = None,
    acquisition_query: dict[str, str] | None = None,
) -> dict:
    body = {
        "accept_offer": True,
        "data_consent": True,
        "price_code": "site.masterclass.basic",
        "email": email,
    }
    if source_context:
        body["source_context"] = source_context
    if acquisition_query is not None:
        body["acquisition_query"] = acquisition_query
    response = client.post(
        "/api/payments/robokassa/checkout",
        json=body,
        headers={"Origin": "https://app.edabalans.ru"},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("confirmation", ["accept_offer", "data_consent"])
@pytest.mark.parametrize("value", [None, False, "true", 1])
def test_external_checkout_requires_each_explicit_boolean_confirmation(confirmation, value):
    client, factory, _ = make_client()
    seed_catalog(factory)
    body = {"price_code": "site.masterclass.basic", "email": "buyer@example.test",
            "accept_offer": True, "data_consent": True}
    if value is None:
        body.pop(confirmation)
    else:
        body[confirmation] = value
    try:
        response = client.post("/api/payments/robokassa/checkout", json=body,
                               headers={"Origin": "https://app.edabalans.ru"})
        assert response.status_code == 422
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 0
            assert db.scalar(select(func.count(UserLegalAcceptance.id))) == 0
    finally:
        app.dependency_overrides.clear()


def test_paid_external_consent_is_recorded_once_without_accepting_disclaimer():
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    try:
        checkout = create_checkout(client)
        with factory() as db:
            payment = db.scalar(select(Payment))
            evidence = dict(payment.raw_payload["legal_acceptance"])
            assert evidence["source"] == "public_checkout"
            assert db.scalar(select(func.count(UserLegalAcceptance.id))) == 0
        notification = signed_result(key, checkout["invoice_id"], "5900.00")
        for _ in range(2):
            assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
        with factory() as db:
            rows = list(db.scalars(select(UserLegalAcceptance)))
            assert len(rows) == 1
            assert rows[0].document_code == "personal_data_consent"
            assert rows[0].document_version == evidence["personal_data_consent"]
            assert rows[0].accepted_at.isoformat() == datetime.fromisoformat(evidence["accepted_at"]).replace(tzinfo=None).isoformat()
            assert db.scalar(select(Payment)).raw_payload["legal_acceptance"] == evidence
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("endpoint", ["/payments/robokassa/start", "/api/payments/robokassa/manual-checkout", "/api/payments/robokassa/subscription/checkout"])
@pytest.mark.parametrize("confirmation", ["accept_offer", "data_consent"])
def test_other_external_payment_routes_reject_refusal_before_creating_invoice(endpoint, confirmation):
    client, factory, _ = make_client()
    seed_subscription_catalog(factory)
    body = {"price_code": "site.masterclass.basic", "email": "member@example.test",
            "amount": "3500", "payer_name": "Участник", "accept_terms": True,
            "accept_offer": True, "data_consent": True}
    headers = {"Origin": "https://app.edabalans.ru"}
    try:
        def send(fields):
            if endpoint.endswith("/start"):
                return client.post(endpoint, data={k: str(v).lower() if isinstance(v, bool) else v for k, v in fields.items()}, headers=headers)
            return client.post(endpoint, json=fields, headers=headers)
        assert send({**body, confirmation: False}).status_code == 422
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 0
            assert db.scalar(select(func.count(UserLegalAcceptance.id))) == 0
        assert send(body).status_code == 200
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("saved_version", [None, "2026-10-21-v2"])
def test_internal_purchase_requires_checkout_confirmations_even_with_saved_consent(saved_version):
    client, factory, _ = make_client()
    user_id = seed_subscription_catalog(factory)
    with factory() as db:
        db.add(AccountSession(user_id=user_id, token_hash=token_hash("legal-session"), password_version=1,
                              expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        if saved_version:
            db.add(UserLegalAcceptance(user_id=user_id, document_code="personal_data_consent", document_version=saved_version, source="test"))
        db.commit()
    client.cookies.set(COOKIE_NAME, "legal-session")
    try:
        kwargs = {"json": {"price_code": "site.masterclass.basic"}, "headers": {"Origin": "https://app.edabalans.ru"}}
        rejected = client.post("/api/payments/robokassa/account-tariffs/checkout", **kwargs)
        assert rejected.status_code == 422
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 0
        kwargs["json"].update({"accept_offer": True, "data_consent": True})
        assert client.post("/api/payments/robokassa/account-tariffs/checkout", **kwargs).status_code == 200
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("consent_version", ["2026-08-24-v1", "2026-10-21-v2"])
def test_internal_purchase_preserves_existing_consent_record(consent_version):
    from app.legal_service import legal_acceptances_complete, legal_status_payload

    client, factory, _ = make_client()
    user_id = seed_subscription_catalog(factory)
    with factory() as db:
        db.add(AccountSession(user_id=user_id, token_hash=token_hash("retained-consent-session"),
                              password_version=1, expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        db.add(UserLegalAcceptance(user_id=user_id, document_code="personal_data_consent",
                                   document_version=consent_version, source="native_account"))
        db.add(UserLegalAcceptance(user_id=user_id, document_code="educational_disclaimer",
                                   document_version="2026-08-24-v2", source="native_account"))
        db.commit()
        assert legal_acceptances_complete(db, user_id)
        status = legal_status_payload(db, user_id)
        assert status["required"] is False
        assert all(document["accepted"] for document in status["documents"])
    client.cookies.set(COOKIE_NAME, "retained-consent-session")
    try:
        response = client.post("/api/payments/robokassa/account-tariffs/checkout",
                               json={"price_code": "site.masterclass.basic", "accept_offer": True, "data_consent": True},
                               headers={"Origin": "https://app.edabalans.ru"})
        assert response.status_code == 200
        with factory() as db:
            rows = db.scalars(select(UserLegalAcceptance).where(
                UserLegalAcceptance.user_id == user_id,
                UserLegalAcceptance.document_code == "personal_data_consent")).all()
            assert {row.document_version for row in rows} == {consent_version, "2026-10-21-v2"}
    finally:
        app.dependency_overrides.clear()


def test_native_tariff_checkout_records_terms_and_data_consent_without_disclaimer():
    client, factory, _ = make_client()
    user_id = seed_subscription_catalog(factory)
    with factory() as db:
        db.add(AccountSession(user_id=user_id, token_hash=token_hash("new-checkout-session"), password_version=1,
                              expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        db.commit()
    client.cookies.set(COOKIE_NAME, "new-checkout-session")
    try:
        endpoint = "/api/payments/robokassa/account-tariffs/checkout"
        headers = {"Origin": "https://app.edabalans.ru"}
        body = {"price_code": "site.masterclass.basic", "accept_offer": True, "data_consent": True}
        assert client.post(endpoint, json={**body, "accept_offer": False}, headers=headers).status_code == 422
        assert client.post(endpoint, json=body, headers=headers).status_code == 200
        with factory() as db:
            payment = db.scalar(select(Payment))
            evidence = payment.raw_payload["legal_acceptance"]
            rows = list(db.scalars(select(UserLegalAcceptance).where(UserLegalAcceptance.user_id == user_id)))
            assert [(row.document_code, row.document_version, row.source) for row in rows] == [
                ("personal_data_consent", evidence["personal_data_consent"], "native_checkout")
            ]
            assert evidence["offer"] and evidence["accepted_at"]
            assert payment.payment_status == "pending"
    finally:
        app.dependency_overrides.clear()


def test_accepting_missing_disclaimer_preserves_historical_data_consent():
    from app.legal_service import accept_current_legal_documents, legal_status_payload

    _, factory, _ = make_client()
    user_id = seed_subscription_catalog(factory)
    try:
        with factory() as db:
            db.add(UserLegalAcceptance(user_id=user_id, document_code="personal_data_consent",
                                       document_version="2026-08-24-v1", source="historical_checkout"))
            db.commit()
            status = legal_status_payload(db, user_id)
            assert status["required"] is True
            assert {item["code"]: item["accepted"] for item in status["documents"]} == {
                "personal_data_consent": True, "educational_disclaimer": False}
            accept_current_legal_documents(db, user_id,
                                           [item["code"] for item in status["documents"]],
                                           source="native_account")
            db.commit()
            assert legal_status_payload(db, user_id)["required"] is False
            rows = db.scalars(select(UserLegalAcceptance).where(
                UserLegalAcceptance.user_id == user_id,
                UserLegalAcceptance.document_code == "personal_data_consent")).all()
            assert [(row.document_version, row.source) for row in rows] == [
                ("2026-08-24-v1", "historical_checkout")]
    finally:
        app.dependency_overrides.clear()


def test_public_payment_email_cannot_upgrade_an_existing_users_consent():
    client, factory, key = make_client(test_mode=False)
    user_id = seed_subscription_catalog(factory)
    try:
        checkout = create_checkout(client, email="member@example.test")
        assert client.post("/integrations/robokassa/result2", content=signed_result(key, checkout["invoice_id"], "5900.00")).status_code == 200
        with factory() as db:
            assert db.scalar(select(Payment)).user_id == user_id
            assert db.scalar(select(Payment)).raw_payload["legal_acceptance"]
            assert db.scalar(select(UserLegalAcceptance).where(UserLegalAcceptance.user_id == user_id)) is None
    finally:
        app.dependency_overrides.clear()


def test_personal_payment_get_only_shows_consents_and_post_enforces_both():
    client, factory, _ = make_client(test_mode=False)
    seed_catalog(factory)
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    try:
        created = client.post("/admin/api/personal-access-links", json={
            "email": "personal-legal@example.test", "resource_codes": ["ACCESS_MASTERCLASS"],
            "resource_settings": [{"resource_code": "ACCESS_MASTERCLASS", "start_open": True, "all_lessons_open": True}],
            "final_amount": 4900,
        })
        assert created.status_code == 200, created.text
        path = urlsplit(created.json()["url"]).path
        page = client.get(path)
        assert page.status_code == 200
        assert 'name="accept_offer"' in page.text and 'name="data_consent"' in page.text
        assert "personal-legal@example.test" not in page.text
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 0
        for fields in ({}, {"accept_offer": "true"}, {"data_consent": "true"}):
            rejected = client.post(path, data=fields or {"unused": "1"},
                                   headers={"Origin": "https://app.edabalans.ru"})
            assert rejected.status_code == 422
        accepted = client.post(path, data={"accept_offer": "true", "data_consent": "true"},
                               headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False)
        assert accepted.status_code == 303
        with factory() as db:
            assert db.scalar(select(Payment)).raw_payload["legal_acceptance"]["source"] == "personal_payment"
    finally:
        app.dependency_overrides.clear()


def seed_personal_link_source(
    factory: sessionmaker[Session], *, email: str, yclid: str
) -> tuple[uuid.UUID, str]:
    with factory() as db:
        user = User(data_origin="native", first_seen_at=datetime.now(timezone.utc))
        db.add(user)
        db.flush()
        db.add(
            UserEmail(
                user_id=user.id,
                email_original=email,
                email_normalized=email,
                source="test",
                verification_status="verified",
            )
        )
        db.add(
            TelegramTrackingEvent(
                id=str(uuid.uuid4()),
                user_id=user.id,
                telegram_user_id="100",
                event_type="start_first",
                metadata_json={
                    "raw_query": {
                        "utm_source": "yandex",
                        "utm_campaign": "masterclass",
                        "yclid": yclid,
                    },
                    "journey_id": "journey-1",
                },
                occurred_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            )
        )
        db.add(
            TelegramTrackingEvent(
                id=str(uuid.uuid4()),
                user_id=user.id,
                telegram_user_id="100",
                event_type="start_repeat",
                metadata_json={
                    "raw_query": {
                        "utm_source": "other-source",
                        "utm_campaign": "later-campaign",
                        "yclid": "later-yclid",
                    },
                    "journey_id": "journey-later",
                },
                occurred_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            )
        )
        _, token_row = issue_access_token(db, user.id, "telegram")
        source_context = issue_checkout_source_context("robokassa-tests", token_row)
        db.commit()
        return user.id, source_context


def test_checkout_uses_database_price_and_does_not_create_user() -> None:
    client, factory, _ = make_client()
    seed_catalog(factory)
    result = create_checkout(client)

    assert result["amount"] == 5900
    assert result["test_mode"] is True
    fields = result["payment_form"]["fields"]
    assert fields["OutSum"] == "5900.00"
    assert fields["IsTest"] == "1"
    assert fields["ExpirationDate"]
    assert fields["ResultUrl2"].endswith("/integrations/robokassa/result2")
    receipt = json.loads(unquote_plus(fields["Receipt"]))
    assert receipt["items"][0]["sum"] == 5900
    assert fields["Receipt"].startswith("%7B")
    signature_source = ":".join(
        [
            "edabalans-test",
            "5900.00",
            result["invoice_id"],
            fields["Receipt"],
            fields["ResultUrl2"],
            fields["SuccessUrl2"],
            "GET",
            fields["FailUrl2"],
            "GET",
            "test-password-1",
        ]
    )
    assert fields["SignatureValue"] == hashlib.sha256(
        signature_source.encode("utf-8")
    ).hexdigest()
    with factory() as db:
        assert db.scalar(select(func.count(User.id))) == 0
        payment = db.scalar(select(Payment))
        checkout = db.scalar(select(OfferCheckout))
        assert payment is not None and payment.payment_status == "pending"
        assert checkout is not None and checkout.payment_id == payment.id
    app.dependency_overrides.clear()


def test_public_checkout_preserves_homepage_through_paid_callback() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    result = create_checkout(client)
    with factory() as db:
        assert db.scalar(select(Payment)).raw_payload["purchase_place"] == "homepage"
    callback = client.post("/integrations/robokassa/result2", content=signed_result(key, result["invoice_id"], "5900.00"))
    assert callback.status_code == 200, callback.text
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment.user_id is not None
        assert payment.raw_payload["purchase_place"] == "homepage"
        alert = db.scalar(select(OwnerPaymentNotification))
        assert "Место покупки: Главная страница" in alert.message_text
        assert "$ Новая покупка" in alert.message_text
    app.dependency_overrides.clear()


def test_go_test_page_is_one_button_with_database_price() -> None:
    _, factory, _ = make_client()
    seed_catalog(factory)
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-test-page", 50000),
    )

    response = client.get("/robokassa-test")

    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.text.count("<button") == 1
    assert "Проверить оплату · 5 900 ₽" in response.text
    assert "app.edabalans.ru" not in response.text
    assert 'action="/robokassa-test/start"' in response.text
    app.dependency_overrides.clear()


def test_go_test_button_redirects_to_classic_interface_with_go_callbacks() -> None:
    _, factory, _ = make_client()
    seed_catalog(factory)
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-test-start", 50000),
    )

    response = client.post("/robokassa-test/start", follow_redirects=False)

    assert response.status_code == 303
    location = response.headers["location"]
    parsed = urlsplit(location)
    fields = parse_qs(parsed.query)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == (
        "https://auth.robokassa.ru/Merchant/Index.aspx"
    )
    assert fields["IsTest"] == ["1"]
    assert json.loads(unquote_plus(fields["Receipt"][0]))["items"][0]["sum"] == 5900
    assert fields["ResultUrl2"][0].startswith(
        "https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/"
    )
    assert "app.edabalans.ru" not in location
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment is not None
        assert payment.amount == Decimal("5900")
        assert payment.payment_status == "pending"
        assert db.scalar(select(func.count(User.id))) == 0
    app.dependency_overrides.clear()


def test_go_test_page_is_disabled_outside_robokassa_test_mode() -> None:
    _, factory, _ = make_client(test_mode=False)
    seed_catalog(factory)
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-test-disabled", 50000),
    )

    assert client.get("/robokassa-test").status_code == 404
    assert client.post("/robokassa-test/start").status_code == 404
    app.dependency_overrides.clear()


def test_go_payment_returns_link_back_only_after_failed_payment() -> None:
    _, _, _ = make_client()
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-test-return", 50000),
    )

    success = client.get("/payments/robokassa/success?InvId=123")
    failure = client.get("/payments/robokassa/fail")

    assert 'href="/robokassa-test"' not in success.text
    assert 'href="/robokassa-test"' in failure.text
    app.dependency_overrides.clear()


def test_public_payment_success_waits_for_callback_then_renders_canonical_copy() -> None:
    _, _, _ = make_client(account_onboarding_enabled=True)
    client = TestClient(app, base_url="https://app.edabalans.ru")

    response = client.get("/payments/robokassa/success?InvId=123")

    assert response.status_code == 200
    assert "Логин, пароль и обычная ссылка на личный кабинет" in response.text
    assert "60 минут" in response.text
    assert "const successContent=" in response.text
    assert 'href="/preview/homepage-release-candidate#pricing"' not in response.text
    app.dependency_overrides.clear()


def test_public_payment_success_copy_does_not_depend_on_onboarding_feature_flag() -> None:
    _, _, _ = make_client(account_onboarding_enabled=False)
    client = TestClient(app, base_url="https://app.edabalans.ru")

    response = client.get("/payments/robokassa/success?InvId=123")

    assert response.status_code == 200
    assert "Логин, пароль и обычная ссылка на личный кабинет" in response.text
    app.dependency_overrides.clear()


def test_public_payment_success_preview_shows_final_paid_state() -> None:
    client = TestClient(app, base_url="https://app.edabalans.ru")

    response = client.get("/preview/robokassa-success")

    assert response.status_code == 200
    assert "Оплата прошла успешно" in response.text
    assert "Логин, пароль и обычная ссылка на личный кабинет" in response.text
    assert "60 минут" in response.text
    assert "text-align:left" in response.text
    assert 'href="/preview/homepage-release-candidate#pricing"' not in response.text


def test_manual_service_success_preview_has_contacts_and_receipt() -> None:
    client = TestClient(app, base_url="https://app.edabalans.ru")

    response = client.get("/preview/robokassa-success/manual-service")

    assert response.status_code == 200
    assert "Чек о покупке отправлен вам на почту" in response.text
    assert "Мне тоже придёт уведомление об оплате" in response.text
    assert "https://t.me/FitnessSergey" in response.text
    assert 'Вернуться на сайт' not in response.text


def test_member_offer_success_preview_links_account_and_contacts() -> None:
    client = TestClient(app, base_url="https://app.edabalans.ru")

    response = client.get("/preview/robokassa-success/member-offer")

    assert response.status_code == 200
    assert 'href="/lk">личном кабинете</a>' in response.text
    assert "Чек о покупке отправлен вам на почту" in response.text
    assert "хотите уточнить сроки" in response.text


def test_live_probe_page_is_explicitly_enabled_and_noindex() -> None:
    _, _, _ = make_client(live_probe_enabled=True)
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-live-probe-page", 50000),
    )

    response = client.get("/robokassa-live-probe")

    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert "Реальная оплата 10 ₽" in response.text
    assert 'action="/robokassa-live-probe/start"' in response.text
    assert 'name="email"' in response.text
    app.dependency_overrides.clear()


def test_live_probe_is_hidden_when_disabled() -> None:
    _, _, _ = make_client(live_probe_enabled=False)
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-live-probe-disabled", 50000),
    )

    assert client.get("/robokassa-live-probe").status_code == 404
    assert (
        client.post(
            "/robokassa-live-probe/start",
            data={"email": "owner@example.test"},
            headers={"Origin": "https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"},
        ).status_code
        == 404
    )
    app.dependency_overrides.clear()


def test_live_probe_creates_real_ten_ruble_invoice_with_production_password() -> None:
    _, factory, _ = make_client(live_probe_enabled=True)
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-live-probe-start", 50000),
    )

    response = client.post(
        "/robokassa-live-probe/start",
        data={
            "email": "owner@example.test",
            "amount": "99999.99",
            "price_code": "site.masterclass.consultation",
        },
        headers={"Origin": "https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    parsed = urlsplit(response.headers["location"])
    fields = parse_qs(parsed.query)
    assert fields["OutSum"] == ["10.00"]
    assert fields["IsTest"] == ["0"]
    assert fields["ResultUrl2"] == [
        "https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/integrations/robokassa/result2"
    ]
    assert fields["SuccessUrl2"] == [
        "https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/payments/robokassa/live-probe-success"
    ]
    receipt = json.loads(unquote_plus(fields["Receipt"][0]))
    assert receipt["items"][0]["sum"] == 10
    signature_source = ":".join(
        [
            "edabalans-test",
            "10.00",
            fields["InvId"][0],
            fields["Receipt"][0],
            fields["ResultUrl2"][0],
            fields["SuccessUrl2"][0],
            "GET",
            fields["FailUrl2"][0],
            "GET",
            "production-password-1",
        ]
    )
    assert fields["SignatureValue"] == [
        hashlib.sha256(signature_source.encode("utf-8")).hexdigest()
    ]
    with factory() as db:
        payment = db.scalar(select(Payment))
        checkout = db.scalar(select(OfferCheckout))
        assert payment is not None and payment.amount == Decimal("10.00")
        assert payment.raw_payload["live_probe"] is True
        assert checkout is not None and checkout.checkout_kind == "robokassa_live_probe"
        assert checkout.items == []
        assert db.scalar(select(func.count(User.id))) == 0
    app.dependency_overrides.clear()


def test_live_probe_result_records_payment_without_user_access_or_onboarding() -> None:
    _, factory, key = make_client(
        live_probe_enabled=True,
        account_onboarding_enabled=True,
    )
    client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("go-live-probe-result", 50000),
    )
    start = client.post(
        "/robokassa-live-probe/start",
        data={"email": "owner@example.test"},
        headers={"Origin": "https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"},
        follow_redirects=False,
    )
    invoice_id = parse_qs(urlsplit(start.headers["location"]).query)["InvId"][0]
    notification = signed_result(key, invoice_id, "10.00", operation_id="live-operation")

    first = client.post("/integrations/robokassa/result2", content=notification)
    second = client.post("/integrations/robokassa/result2", content=notification)

    assert first.status_code == 200
    assert first.text == f"OK{invoice_id}"
    assert second.status_code == 200
    assert second.text == f"OK{invoice_id}"
    assert client.get(f"/api/payments/robokassa/{invoice_id}/status").json()["status"] == "paid"
    with factory() as db:
        payment = db.scalar(select(Payment))
        checkout = db.scalar(select(OfferCheckout))
        assert payment is not None and payment.payment_status == "paid"
        assert payment.user_id is None
        assert payment.raw_payload["integration"]["live_probe"] is True
        assert checkout is not None and checkout.status == "paid"
        assert checkout.user_id is None
        assert db.scalar(select(func.count(User.id))) == 0
        assert db.scalar(select(func.count(UserAccess.id))) == 0
        assert db.scalar(select(func.count(AccountOnboarding.id))) == 0
        assert db.scalar(select(func.count(AccountCredential.user_id))) == 0
        assert db.scalar(select(func.count(MessengerLinkToken.id))) == 0
        assert db.scalar(
            select(func.count(TelegramTrackingEvent.id)).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ) == 0
    app.dependency_overrides.clear()


def test_expired_direct_invoice_enqueues_final_failure_owner_alert(monkeypatch) -> None:
    _, factory, _ = make_client(test_mode=False)
    now = datetime.now(timezone.utc)
    with factory() as db:
        payment = Payment(
            source="robokassa",
            external_order_id="408",
            email_at_purchase="buyer@example.test",
            product_name_raw="Мастер-класс",
            amount=Decimal("5900.00"),
            payment_status="pending",
            raw_payload={},
        )
        db.add(payment)
        db.flush()
        db.add(
            OfferCheckout(
                checkout_kind="standard",
                offer_code="site.masterclass.basic",
                title="Мастер-класс",
                items=[],
                amount=Decimal("5900.00"),
                expires_at=now - timedelta(minutes=1),
                payment_id=payment.id,
            )
        )
        db.commit()

    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(subscription_service, "_operation_state", lambda *_args: (0, 10))
    settings = app.dependency_overrides[get_settings]().model_copy(
        update={"robokassa_password_2": "production-password-2"}
    )

    assert subscription_service.check_one_expired_direct_payment(settings) is True
    with factory() as db:
        payment = db.scalar(select(Payment).where(Payment.external_order_id == "408"))
        checkout = db.scalar(select(OfferCheckout).where(OfferCheckout.payment_id == payment.id))
        alert = db.scalar(select(OwnerPaymentNotification).where(OwnerPaymentNotification.payment_id == payment.id))
        assert payment is not None and payment.payment_status == "failed"
        assert checkout is not None and checkout.status == "failed"
        assert alert is not None
        assert alert.event_kind == "failed"
        assert "истёк" in alert.message_text
    app.dependency_overrides.clear()


@pytest.mark.parametrize("age_minutes,result,state,kind", [
    (2, 0, 5, None), (29, 0, 5, None), (31, 0, 5, "unfinished"),
    (31, 3, None, "unfinished"), (31, 1, None, None),
    (31, 0, 20, None), (31, 0, 50, None), (31, 0, 80, None),
    (31, 0, 100, None), (6, 0, 10, "failed"), (6, 0, 60, "failed"),
])
def test_direct_invoice_distinguishes_unfinished_from_refusal(monkeypatch, age_minutes, result, state, kind):
    _, factory, _ = make_client(test_mode=False)
    now = datetime.now(timezone.utc)
    with factory() as db:
        payment = Payment(source="robokassa", external_order_id="unfinished-test",
                          email_at_purchase="buyer@example.test", product_name_raw="Мастер-класс",
                          amount=Decimal("5900"), payment_status="pending", raw_payload={},
                          created_at=now - timedelta(minutes=age_minutes))
        db.add(payment)
        db.flush()
        db.add(OfferCheckout(checkout_kind="public_site_robokassa", offer_code="site.masterclass.basic",
                             title="Мастер-класс", items=[], amount=payment.amount,
                             expires_at=now + timedelta(hours=1), payment_id=payment.id))
        db.commit()
    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(subscription_service, "_operation_state", lambda *_: (result, state))
    settings = app.dependency_overrides[get_settings]()
    assert subscription_service.check_one_expired_direct_payment(settings) == (age_minutes >= 5)
    with factory() as db:
        alerts = db.scalars(select(OwnerPaymentNotification)).all()
        assert [alert.event_kind for alert in alerts] == ([kind] if kind else [])
        payment = db.scalar(select(Payment))
        assert payment.payment_status == ("failed" if kind == "failed" else "pending")
        if kind == "unfinished":
            payment.raw_payload = {**payment.raw_payload, "owner_payment_alert_status_check_at": now.isoformat()}
            db.commit()
    if kind == "unfinished":
        assert subscription_service.check_one_expired_direct_payment(settings)
        with factory() as db:
            assert len(db.scalars(select(OwnerPaymentNotification)).all()) == 1
    app.dependency_overrides.clear()


def test_expired_first_subscription_invoice_enqueues_final_failure_owner_alert(monkeypatch) -> None:
    _, factory, _ = make_client(test_mode=False)
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = User(display_name="Подписчик")
        db.add(user)
        db.flush()
        payment = Payment(
            user_id=user.id,
            source="robokassa",
            external_order_id="409",
            email_at_purchase="member@example.test",
            product_name_raw="Индивидуальное сопровождение — 1 месяц",
            amount=Decimal("9900.00"),
            payment_status="pending",
            raw_payload={"recurring_role": "parent"},
        )
        db.add(payment)
        db.flush()
        db.add(
            OfferCheckout(
                user_id=user.id,
                checkout_kind="recurring_subscription",
                offer_code="subscription.coaching.monthly",
                title="Индивидуальное сопровождение — 1 месяц",
                items=[],
                amount=Decimal("9900.00"),
                expires_at=now - timedelta(minutes=1),
                payment_id=payment.id,
            )
        )
        db.add(
            RecurringSubscription(
                user_id=user.id,
                product_code="COACHING",
                price_entry_code="subscription.coaching.monthly",
                email_normalized="member@example.test",
                amount=Decimal("9900.00"),
                status="pending",
                parent_invoice_id="409",
                terms_accepted_at=now,
            )
        )
        db.commit()

    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(subscription_service, "_operation_state", lambda *_args: (0, 60))
    settings = app.dependency_overrides[get_settings]().model_copy(
        update={"robokassa_password_2": "production-password-2"}
    )

    assert subscription_service.check_one_expired_direct_payment(settings) is True
    with factory() as db:
        payment = db.scalar(select(Payment).where(Payment.external_order_id == "409"))
        subscription = db.scalar(
            select(RecurringSubscription).where(RecurringSubscription.parent_invoice_id == "409")
        )
        alert = db.scalar(
            select(OwnerPaymentNotification).where(OwnerPaymentNotification.payment_id == payment.id)
        )
        assert payment is not None and payment.payment_status == "failed"
        assert subscription is not None and subscription.status == "cancelled"
        assert alert is not None and alert.event_kind == "failed"
    app.dependency_overrides.clear()


def test_live_probe_rejects_wrong_host_and_cross_origin_requests() -> None:
    _, factory, _ = make_client(live_probe_enabled=True)
    app_client = TestClient(
        app,
        base_url="https://app.edabalans.ru",
        client=("live-probe-wrong-host", 50000),
    )
    go_client = TestClient(
        app,
        base_url="https://go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        client=("live-probe-cross-origin", 50000),
    )

    assert app_client.get("/robokassa-live-probe").status_code == 404
    assert (
        app_client.post(
            "/robokassa-live-probe/start",
            data={"email": "owner@example.test"},
            headers={"Origin": "https://app.edabalans.ru"},
        ).status_code
        == 404
    )
    assert (
        go_client.post(
            "/robokassa-live-probe/start",
            data={"email": "owner@example.test"},
            headers={"Origin": "https://attacker.example"},
        ).status_code
        == 403
    )
    assert (
        go_client.post(
            "/robokassa-live-probe/start",
            data={"email": "owner@example.test"},
        ).status_code
        == 403
    )
    with factory() as db:
        assert db.scalar(select(func.count(Payment.id))) == 0
        assert db.scalar(select(func.count(OfferCheckout.id))) == 0
    app.dependency_overrides.clear()


def test_checkout_fails_before_redirect_when_result2_certificate_is_missing() -> None:
    client, factory, _ = make_client()
    seed_catalog(factory)
    current = app.dependency_overrides[get_settings]()
    app.dependency_overrides[get_settings] = lambda: current.model_copy(
        update={"robokassa_jws_certificate_base64": ""}
    )

    response = client.post(
        "/api/payments/robokassa/checkout",
        json={"accept_offer": True, "data_consent": True, "price_code": "site.masterclass.basic", "email": "buyer@example.test"},
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert response.status_code == 422
    with factory() as db:
        assert db.scalar(select(func.count(Payment.id))) == 0
    app.dependency_overrides.clear()


def test_signed_test_result_creates_user_without_production_access_and_is_idempotent() -> None:
    client, factory, key = make_client()
    seed_catalog(factory)
    result = create_checkout(client)
    notification = signed_result(key, result["invoice_id"], "5900.00")

    first = client.post("/integrations/robokassa/result2", content=notification)
    second = client.post("/integrations/robokassa/result2", content=notification)

    assert first.status_code == 200
    assert first.text == f"OK{result['invoice_id']}"
    assert second.status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        checkout = db.scalar(select(OfferCheckout))
        email = db.scalar(select(UserEmail))
        assert payment is not None and payment.payment_status == "test_paid"
        assert payment.external_payment_id == "operation-1"
        assert checkout is not None and checkout.status == "test_paid"
        assert email is not None and email.source == "robokassa"
        assert email.email_normalized == "buyer@example.test"
        assert payment.user_id == email.user_id == checkout.user_id
        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(func.count(UserAccess.id))) == 0
        assert db.scalar(
            select(func.count(TelegramTrackingEvent.id)).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ) == 0
    app.dependency_overrides.clear()


def test_signed_production_result_grants_access() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    result = create_checkout(client, email="paid@example.test")

    response = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, result["invoice_id"], "5900.00"),
    )

    assert response.status_code == 200
    status_response = client.get(f"/api/payments/robokassa/{result['invoice_id']}/status")
    assert status_response.json()["success_kind"] == "public_masterclass"
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment is not None and payment.payment_status == "paid"
        alert = db.scalar(select(OwnerPaymentNotification).where(OwnerPaymentNotification.payment_id == payment.id))
        assert alert is not None and alert.event_kind == "paid"
        assert payment.raw_payload["success_kind"] == "public_masterclass"
        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(func.count(UserAccess.id))) == 1
        policy = db.scalar(select(UserCoursePolicy))
        assert policy is not None and policy.course_policy_version == 2
        paid_event = db.scalar(
            select(TelegramTrackingEvent).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        )
        assert paid_event is not None
        assert paid_event.metadata_json["attribution_source"] == "unattributed"
    app.dependency_overrides.clear()


def test_direct_paid_personal_offer_creates_account_only_after_live_result() -> None:
    client, factory, key = make_client(test_mode=False, account_onboarding_enabled=True)
    seed_catalog(factory)
    app.dependency_overrides[require_admin] = lambda: "test-admin"

    created = client.post(
        "/admin/api/personal-access-links",
        json={
            "email": "personal-new@example.test",
            "resource_codes": ["ACCESS_MASTERCLASS"],
            "resource_settings": [
                {"resource_code": "ACCESS_MASTERCLASS", "start_open": True, "all_lessons_open": True}
            ],
            "final_amount": 4900,
            "expires_days": 14,
        },
    )
    assert created.status_code == 200, created.text
    path = urlsplit(created.json()["url"]).path
    with factory() as db:
        assert db.scalar(select(func.count(User.id))) == 0
        assert db.scalar(select(PersonalAccessLink.user_id)) is None

    first = client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False)
    second = client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False)
    assert first.status_code == second.status_code == 303
    invoice = parse_qs(urlsplit(first.headers["location"]).query)["InvId"][0]
    with factory() as db:
        assert db.scalar(select(func.count(Payment.id))) == 1

    confirmed = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, invoice, "4900.00", operation_id="personal-live"),
    )
    assert confirmed.status_code == 200
    with factory() as db:
        user = db.scalar(select(User).join(UserEmail).where(UserEmail.email_normalized == "personal-new@example.test"))
        link = db.scalar(select(PersonalAccessLink))
        assert user is not None
        assert db.get(AccountCredential, user.id) is not None
        assert db.scalar(select(UserAccess).where(UserAccess.user_id == user.id)) is not None
        policy = db.scalar(select(UserCoursePolicy).where(UserCoursePolicy.user_id == user.id))
        assert policy is not None and policy.start_mode == "open" and policy.unlock_mode == "fully_unlocked"
        assert link is not None and link.user_id == user.id and link.status == "paid"
        onboarding = db.scalar(select(AccountOnboarding).where(AccountOnboarding.user_id == user.id))
        assert onboarding is not None and onboarding.delivery_mode == "direct_password"
    app.dependency_overrides.clear()


def test_paid_personal_offer_can_grant_only_an_application() -> None:
    client, factory, key = make_client(test_mode=False, account_onboarding_enabled=True)
    seed_catalog(factory)
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    try:
        with factory() as db:
            db.add(Resource(code="dqs", name="DQS"))
            db.commit()
        created = client.post("/admin/api/personal-access-links", json={
            "email": "personal-app@example.test",
            "resource_codes": ["dqs"],
            "resource_settings": [{"resource_code": "dqs", "start_open": True}],
            "final_amount": 1000,
        })
        assert created.status_code == 200, created.text
        path = urlsplit(created.json()["url"]).path
        checkout = client.post(
            path, data={"accept_offer": "true", "data_consent": "true"},
            headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False,
        )
        assert checkout.status_code == 303
        invoice = parse_qs(urlsplit(checkout.headers["location"]).query)["InvId"][0]
        confirmed = client.post(
            "/integrations/robokassa/result2",
            content=signed_result(key, invoice, "1000.00", operation_id="personal-app"),
        )
        assert confirmed.status_code == 200, confirmed.text
        with factory() as db:
            user = db.scalar(select(User).join(UserEmail).where(
                UserEmail.email_normalized == "personal-app@example.test",
            ))
            assert application_access_state(db, user.id, "dqs")["start_open"]
            assert db.scalar(select(func.count(UserCoursePolicy.id))) == 0
    finally:
        app.dependency_overrides.clear()


def test_cancelled_personal_offer_stops_new_opening_but_finishes_existing_invoice() -> None:
    client, factory, key = make_client(test_mode=False, account_onboarding_enabled=True)
    seed_catalog(factory)
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    created = client.post(
        "/admin/api/personal-access-links",
        json={
            "email": "cancelled-offer@example.test",
            "resource_codes": ["ACCESS_MASTERCLASS"],
            "resource_settings": [{"resource_code": "ACCESS_MASTERCLASS", "start_open": True, "all_lessons_open": False}],
            "final_amount": 4900,
        },
    )
    assert created.status_code == 200
    path = urlsplit(created.json()["url"]).path
    invoice = parse_qs(urlsplit(client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False).headers["location"]).query)["InvId"][0]
    with factory() as db:
        link = db.scalar(select(PersonalAccessLink))
        assert link is not None
        link_id = str(link.id)
    assert client.post(f"/admin/api/personal-access-links/{link_id}/cancel").status_code == 200
    paid = client.post("/integrations/robokassa/result2", content=signed_result(key, invoice, "4900.00"))
    assert paid.status_code == 200
    with factory() as db:
        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(func.count(UserAccess.id))) == 1
    app.dependency_overrides.clear()


def test_personal_offer_for_existing_account_grants_rights_without_resetting_password() -> None:
    client, factory, key = make_client(test_mode=False, account_onboarding_enabled=True)
    seed_catalog(factory)
    with factory() as db:
        user = User(display_name="Existing")
        db.add(user)
        db.flush()
        db.add_all([
            UserEmail(user_id=user.id, email_original="existing-offer@example.test", email_normalized="existing-offer@example.test", is_primary=True, source="test"),
            AccountCredential(user_id=user.id, password_hash="untouched", password_version=7, issued_via="test"),
        ])
        db.commit()
        user_id = user.id
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    created = client.post(
        "/admin/api/personal-access-links",
        json={
            "email": "existing-offer@example.test",
            "resource_codes": ["ACCESS_MASTERCLASS"],
            "resource_settings": [{"resource_code": "ACCESS_MASTERCLASS", "start_open": False, "all_lessons_open": False}],
            "final_amount": 4900,
        },
    )
    assert created.status_code == 200
    path = urlsplit(created.json()["url"]).path
    invoice = parse_qs(urlsplit(client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False).headers["location"]).query)["InvId"][0]
    assert client.post("/integrations/robokassa/result2", content=signed_result(key, invoice, "4900.00")).status_code == 200
    with factory() as db:
        assert db.scalar(select(func.count(User.id))) == 1
        credential = db.get(AccountCredential, user_id)
        assert credential is not None and credential.password_hash == "untouched" and credential.password_version == 7
        assert db.scalar(select(UserAccess).where(UserAccess.user_id == user_id)) is not None
        assert db.scalar(select(AccountOnboarding).where(AccountOnboarding.user_id == user_id)) is None
        policy = db.scalar(select(UserCoursePolicy).where(UserCoursePolicy.user_id == user_id))
        assert policy is not None and policy.start_mode == "auto" and policy.unlock_mode == "paced"
    app.dependency_overrides.clear()


def test_personal_offer_issues_password_for_imported_email_without_credential() -> None:
    client, factory, key = make_client(test_mode=False, account_onboarding_enabled=True)
    seed_catalog(factory)
    with factory() as db:
        user = User(display_name="Imported")
        db.add(user)
        db.flush()
        db.add(UserEmail(user_id=user.id, email_original="imported-offer@example.test", email_normalized="imported-offer@example.test", is_primary=True, source="legacy"))
        db.commit()
        user_id = user.id
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    created = client.post(
        "/admin/api/personal-access-links",
        json={
            "email": "imported-offer@example.test",
            "resource_codes": ["ACCESS_MASTERCLASS"],
            "resource_settings": [{"resource_code": "ACCESS_MASTERCLASS", "start_open": True, "all_lessons_open": False}],
            "final_amount": 4900,
        },
    )
    assert created.status_code == 200
    path = urlsplit(created.json()["url"]).path
    invoice = parse_qs(urlsplit(client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False).headers["location"]).query)["InvId"][0]
    assert client.post("/integrations/robokassa/result2", content=signed_result(key, invoice, "4900.00")).status_code == 200
    with factory() as db:
        credential = db.get(AccountCredential, user_id)
        onboarding = db.scalar(select(AccountOnboarding).where(AccountOnboarding.user_id == user_id))
        assert credential is not None and credential.issued_via == "personal_paid_link"
        assert onboarding is not None and onboarding.delivery_mode == "direct_password"
    app.dependency_overrides.clear()


def test_personal_offer_test_result_does_not_consume_offer_or_create_account() -> None:
    client, factory, key = make_client(test_mode=True, account_onboarding_enabled=True)
    seed_catalog(factory)
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    created = client.post(
        "/admin/api/personal-access-links",
        json={
            "email": "personal-test@example.test",
            "resource_codes": ["ACCESS_MASTERCLASS"],
            "resource_settings": [
                {"resource_code": "ACCESS_MASTERCLASS", "start_open": False, "all_lessons_open": False}
            ],
            "final_amount": 4900,
        },
    )
    assert created.status_code == 200
    path = urlsplit(created.json()["url"]).path
    start = client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False)
    invoice = parse_qs(urlsplit(start.headers["location"]).query)["InvId"][0]
    assert client.post("/integrations/robokassa/result2", content=signed_result(key, invoice, "4900.00")).status_code == 200
    with factory() as db:
        link = db.scalar(select(PersonalAccessLink))
        assert link is not None and link.status == "active" and link.user_id is None
        assert db.scalar(select(func.count(User.id))) == 0
    retry = client.post(path, data={"accept_offer": "true", "data_consent": "true"}, headers={"Origin": "https://app.edabalans.ru"}, follow_redirects=False)
    assert retry.status_code == 303
    assert parse_qs(urlsplit(retry.headers["location"]).query)["InvId"][0] != invoice
    app.dependency_overrides.clear()


def test_first_purchase_browser_grant_claims_one_45_day_session() -> None:
    client, factory, key = make_client(
        test_mode=False, account_onboarding_enabled=True
    )
    seed_catalog(factory)
    checkout = create_checkout(client, email="first@example.test")
    assert client.cookies.get("edabalans_payment_grant")

    assert client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout["invoice_id"], "5900.00"),
    ).status_code == 200
    state = client.get(
        f"/api/payments/robokassa/{checkout['invoice_id']}/status"
    ).json()
    assert state["entry_mode"] == "auto_login"

    first = client.post(
        f"/api/payments/robokassa/{checkout['invoice_id']}/claim"
    )
    assert first.status_code == 200
    assert COOKIE_NAME in first.cookies
    assert "edabalans_payment_grant=\"\"" in first.headers["set-cookie"]
    second = client.post(
        f"/api/payments/robokassa/{checkout['invoice_id']}/claim"
    )
    assert second.status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        credential = db.get(AccountCredential, payment.user_id)
        onboarding = db.scalar(select(AccountOnboarding))
        grant = db.scalar(select(PaymentBrowserGrant))
        sessions = list(db.scalars(select(AccountSession)))
        assert credential is not None and credential.issued_via == "purchase_email"
        assert onboarding is not None and onboarding.email_status == "pending"
        assert grant is not None and grant.consumed_at is not None
        assert len(sessions) == 1
        expiry = sessions[0].expires_at.replace(tzinfo=timezone.utc)
        assert timedelta(days=44, hours=23) < expiry - datetime.now(timezone.utc) <= timedelta(days=45)
    app.dependency_overrides.clear()


def test_browser_grant_requires_paid_callback_original_browser_and_unexpired_paid_at() -> None:
    client, factory, key = make_client(
        test_mode=False, account_onboarding_enabled=True
    )
    seed_catalog(factory)
    checkout = create_checkout(client, email="grant-bound@example.test")
    invoice_id = checkout["invoice_id"]
    grant = client.cookies.get("edabalans_payment_grant")
    assert grant

    before_callback = client.post(f"/api/payments/robokassa/{invoice_id}/claim")
    assert before_callback.status_code == 409

    assert client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, invoice_id, "5900.00"),
    ).status_code == 200

    other_browser = TestClient(app, base_url="https://edabalans.ru")
    assert other_browser.get(
        f"/api/payments/robokassa/{invoice_id}/status"
    ).json()["entry_mode"] == "email_login"
    assert other_browser.post(
        f"/api/payments/robokassa/{invoice_id}/claim"
    ).status_code == 403

    with factory() as db:
        payment = db.scalar(select(Payment))
        payment.paid_at = datetime.now(timezone.utc) - timedelta(minutes=61)
        db.commit()
    client.cookies.set("edabalans_payment_grant", grant)
    assert client.get(
        f"/api/payments/robokassa/{invoice_id}/status"
    ).json()["entry_mode"] == "expired"
    assert client.post(
        f"/api/payments/robokassa/{invoice_id}/claim"
    ).status_code == 410
    app.dependency_overrides.clear()


def test_first_party_checkout_start_sets_secure_grant_cookie_and_posts_to_robokassa() -> None:
    client, factory, _ = make_client(test_mode=False, account_onboarding_enabled=True)
    seed_catalog(factory)

    response = client.post(
        "/api/payments/robokassa/start",
        data={"accept_offer": "true", "data_consent": "true",
            "price_code": "site.masterclass.basic",
            "email": "form-buyer@example.test",
            "utm_source": "site",
        },
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert '<form id="payment" action="https://auth.robokassa.ru/Merchant/Index.aspx" method="POST">' in response.text
    assert 'name="Email" value="form-buyer@example.test"' in response.text
    cookie = response.headers["set-cookie"]
    assert "edabalans_payment_grant=" in cookie
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    with factory() as db:
        assert db.scalar(select(func.count(PaymentBrowserGrant.id))) == 1
    app.dependency_overrides.clear()


def test_repeat_purchase_existing_credential_skips_grant_password_and_email() -> None:
    client, factory, key = make_client(
        test_mode=False, account_onboarding_enabled=True
    )
    seed_catalog(factory)
    with factory() as db:
        user = User(data_origin="native", first_seen_at=datetime.now(timezone.utc))
        db.add(user)
        db.flush()
        db.add(UserEmail(
            user_id=user.id,
            email_original="repeat@example.test",
            email_normalized="repeat@example.test",
            source="test",
            verification_status="verified",
        ))
        db.add(AccountCredential(
            user_id=user.id,
            password_hash="existing-password-hash",
            password_version=3,
            issued_via="existing",
        ))
        masterclass = db.scalar(
            select(Resource).where(Resource.code == "ACCESS_MASTERCLASS")
        )
        db.add(UserAccess(
            user_id=user.id,
            resource_id=masterclass.id,
            source="legacy-purchase",
            granted_at=datetime.now(timezone.utc),
        ))
        db.add(UserCoursePolicy(
            user_id=user.id,
            resource_id=masterclass.id,
            unlock_mode="paced",
            source="legacy-policy",
            course_policy_version=1,
        ))
        db.commit()
    checkout = create_checkout(client, email="repeat@example.test")
    assert client.cookies.get("edabalans_payment_grant") is None
    assert client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout["invoice_id"], "5900.00"),
    ).status_code == 200
    assert client.get(
        f"/api/payments/robokassa/{checkout['invoice_id']}/status"
    ).json()["entry_mode"] == "existing_account"
    with factory() as db:
        assert db.scalar(select(PaymentBrowserGrant.id)) is None
        assert db.scalar(select(AccountOnboarding.id)) is None
        credential = db.scalar(select(AccountCredential))
        assert credential.password_hash == "existing-password-hash"
        assert credential.password_version == 3
        assert db.scalar(select(UserCoursePolicy.course_policy_version)) == 1
    app.dependency_overrides.clear()


def test_repeated_live_callback_repairs_missing_direct_purchase_tracking_event() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    checkout = create_checkout(client, email="repair@example.test")
    notification = signed_result(key, checkout["invoice_id"], "5900.00")

    assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
    with factory() as db:
        event = db.scalar(
            select(TelegramTrackingEvent).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        )
        assert event is not None
        db.delete(event)
        db.commit()

    assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
    with factory() as db:
        assert db.scalar(
            select(func.count(TelegramTrackingEvent.id)).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ) == 1
    app.dependency_overrides.clear()


def test_account_purchase_is_not_exported_as_initial_public_purchase() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    with factory() as db:
        user = User(data_origin="native", first_seen_at=datetime.now(timezone.utc))
        db.add(user)
        db.flush()
        db.add(
            UserEmail(
                user_id=user.id,
                email_original="account@example.test",
                email_normalized="account@example.test",
                source="test",
                verification_status="verified",
            )
        )
        db.add(
            AccountCredential(
                user_id=user.id,
                password_hash="not-used-in-account-checkout-test",
                password_version=1,
                issued_via="test",
            )
        )
        raw_session = "account-checkout-session"
        db.add(
            AccountSession(
                user_id=user.id,
                token_hash=token_hash(raw_session),
                password_version=1,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            )
        )
        db.add(UserLegalAcceptance(user_id=user.id, document_code="personal_data_consent",
                                   document_version=next(d["version"] for d in LEGAL_DOCUMENTS if d["code"] == "personal_data_consent"), source="test"))
        db.commit()
    client.cookies.set(COOKIE_NAME, raw_session)

    checkout = client.post(
        "/api/payments/robokassa/account-tariffs/checkout",
        json={"price_code": "site.masterclass.basic", "accept_offer": True, "data_consent": True},
        headers={"Origin": "https://app.edabalans.ru"},
    )
    assert checkout.status_code == 200, checkout.text
    assert client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout.json()["invoice_id"], "5900.00"),
    ).status_code == 200

    with factory() as db:
        assert db.scalar(
            select(func.count(TelegramTrackingEvent.id)).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ) == 0
    app.dependency_overrides.clear()


def test_course_offer_opens_native_payment_and_rechecks_placement(monkeypatch) -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    with factory() as db:
        db.add(Resource(code="ACCESS_RECIPES", name="Система рецептов"))
        user = User(data_origin="native", first_seen_at=datetime.now(timezone.utc))
        db.add(user)
        db.flush()
        resource = db.scalar(select(Resource).where(Resource.code == "ACCESS_MASTERCLASS"))
        db.add_all([
            UserEmail(user_id=user.id, email_original="member@example.test", email_normalized="member@example.test", source="test", verification_status="verified"),
            UserAccess(user_id=user.id, resource_id=resource.id, source="test", granted_at=datetime.now(timezone.utc)),
            AccountCredential(user_id=user.id, password_hash="unused", password_version=1, issued_via="test"),
            AccountSession(user_id=user.id, token_hash=token_hash("course-offer-session"), password_version=1, expires_at=datetime.now(timezone.utc) + timedelta(days=1)),
            *[UserLegalAcceptance(user_id=user.id, document_code=item["code"], document_version=item["version"], source="test") for item in LEGAL_DOCUMENTS],
        ])
        db.commit()
    client.cookies.set(COOKIE_NAME, "course-offer-session")
    settings = app.dependency_overrides[get_settings]()
    token = create_placement_token("day-1-offer", settings)
    calls = []

    def current_offer(db, user, placement, **kwargs):
        calls.append((user.id, placement))
        return {"staged_upsells": True, "stage": "early", "expires_at": None, "pricing_version_id": None, "offers": [{
            "code": "single:recipes", "title": "Система рецептов", "items": ["recipes"], "price": 1900,
        }]}

    monkeypatch.setattr("app.robokassa_routes.build_offers", current_offer)
    url = "/api/payments/robokassa/course-offers/checkout"
    headers = {"Origin": "https://app.edabalans.ru"}
    body = {"offer_code": "single:recipes", "placement": "day-1-offer", "placement_token": token,
            "accept_offer": True, "data_consent": True}
    rejected = client.post(url, json={**body, "placement": "day-19-offer"}, headers=headers)
    assert rejected.status_code == 403
    unavailable = client.post(url, json={**body, "offer_code": "single:calories"}, headers=headers)
    assert unavailable.status_code == 409, unavailable.text
    assert client.post(url, json=body, headers=headers).status_code == 409
    assert client.post(url, json={**body, "expected_price": 1800}, headers=headers).status_code == 409
    body["expected_price"] = 1900
    checkout = client.post(url, json=body, headers=headers)
    assert checkout.status_code == 200, checkout.text
    assert checkout.json()["payment_form"]["method"] == "POST"
    assert calls[-1][1] == "day-1-offer"
    def newer_account_offer(db, user, placement, **kwargs):
        payload = current_offer(db, user, placement, **kwargs)
        payload["offers"][0]["price"] = 2900
        return payload

    monkeypatch.setattr("app.robokassa_routes.build_offers", newer_account_offer)
    account = client.post("/api/payments/robokassa/account-offers/checkout", headers=headers, json={
        "offer_code": "single:recipes", "expected_price": 2900, "accept_offer": True, "data_consent": True,
    })
    assert account.status_code == 409 and "уже выставлен счёт" in account.text
    monkeypatch.setattr("app.robokassa_routes.build_offers", current_offer)
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment.raw_payload["pricing_matrix_entry"] == "upsell.early.single"
        assert payment.raw_payload["legal_acceptance"]["offer"]
        payment.raw_payload = {key: value for key, value in payment.raw_payload.items() if key != "legal_acceptance"}
        db.commit()
    retry = client.post(url, json=body, headers=headers)
    assert retry.status_code == 200 and retry.json()["invoice_id"] == checkout.json()["invoice_id"]
    callback = client.post("/integrations/robokassa/result2", content=signed_result(key, checkout.json()["invoice_id"], "1900.00"))
    assert callback.status_code == 200, callback.text
    with factory() as db:
        settled = db.scalar(select(Payment))
        assert settled.raw_payload["pricing_matrix_entry"] == "upsell.early.single"

    with factory() as db:
        assert db.scalar(select(func.count(OfferCheckout.id))) == 1
        assert db.scalar(select(func.count(Payment.id))) == 1
        payload = db.scalar(select(Payment)).raw_payload
        assert payload["purchase_place"] == "course"
        assert payload["legal_acceptance"]["personal_data_consent"]
        assert payload["legal_acceptance"]["offer"]
        alert = db.scalar(select(OwnerPaymentNotification))
        assert "$ Доп. продажа" in alert.message_text
        assert "Место покупки: Материалы Мастер-класса" in alert.message_text
    app.dependency_overrides.clear()


def test_personal_source_context_is_frozen_and_creates_one_paid_tracking_event() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    source_user_id, source_context = seed_personal_link_source(
        factory, email="buyer@example.test", yclid="trusted-yclid"
    )
    checkout = create_checkout(
        client, email="buyer@example.test", source_context=source_context
    )

    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment is not None
        snapshot = payment.raw_payload["trusted_source_snapshot"]
        assert snapshot == {
            "status": "verified",
            "original_acquisition": {
                "event_type": "start_first",
                "raw_query": {
                    "utm_source": "yandex",
                    "utm_campaign": "masterclass",
                    "yclid": "trusted-yclid",
                },
                "journey_id": "journey-1",
            },
            "current_mailing_touch": {
                "kind": "personal_masterclass_link",
                "platform": "telegram",
            },
        }
        assert source_context not in json.dumps(payment.raw_payload)

    notification = signed_result(key, checkout["invoice_id"], "5900.00")
    assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
    assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200

    with factory() as db:
        payment = db.scalar(select(Payment))
        paid_events = db.scalars(
            select(TelegramTrackingEvent).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ).all()
        assert payment is not None and payment.user_id == source_user_id
        assert payment.raw_payload["trusted_source_snapshot"] == snapshot
        assert len(paid_events) == 1
        assert paid_events[0].metadata_json["raw_query"] == {"yclid": "trusted-yclid"}
        assert paid_events[0].metadata_json["attribution_source"] == "trusted_source_snapshot"
        assert paid_events[0].deduplication_key == f"metrika:purchase:{payment.id}"
    app.dependency_overrides.clear()


def test_forwarded_personal_link_attributes_source_without_changing_payer() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    source_user_id, source_context = seed_personal_link_source(
        factory, email="owner@example.test", yclid="owner-yclid"
    )
    checkout = create_checkout(
        client, email="other@example.test", source_context=source_context
    )

    assert client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout["invoice_id"], "5900.00"),
    ).status_code == 200

    with factory() as db:
        payment = db.scalar(select(Payment))
        paid_event = db.scalar(
            select(TelegramTrackingEvent).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        )
        assert payment is not None and payment.user_id != source_user_id
        assert payment.raw_payload["trusted_source_snapshot"]["status"] == "verified"
        assert paid_event is not None
        assert paid_event.metadata_json["raw_query"] == {"yclid": "owner-yclid"}
        assert paid_event.metadata_json["attribution_source"] == "trusted_source_snapshot"
        assert paid_event.user_id == payment.user_id
        assert db.scalar(select(UserEmail.email_normalized).where(UserEmail.user_id == payment.user_id)) == "other@example.test"
    app.dependency_overrides.clear()


def test_personal_link_without_known_email_preserves_source_not_buyer_identity() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    source_user_id, context = seed_personal_link_source(
        factory, email="source@example.test", yclid="new-bot-yclid"
    )
    with factory() as db:
        db.query(UserEmail).filter(UserEmail.user_id == source_user_id).delete()
        db.commit()
    checkout = create_checkout(client, source_context=context)
    notification = signed_result(key, checkout["invoice_id"], "5900.00")
    assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
    assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        events = db.scalars(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == "purchase_paid")).all()
        assert payment.user_id != source_user_id
        assert len(events) == 1
        assert events[0].metadata_json["raw_query"] == {"yclid": "new-bot-yclid"}
        assert db.scalar(select(UserAccess.id).where(UserAccess.user_id == source_user_id)) is None
    app.dependency_overrides.clear()


def test_channel_attributes_are_frozen_and_override_personal_context() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    _, context = seed_personal_link_source(factory, email="buyer@example.test", yclid="old-bot")
    checkout = create_checkout(client, source_context=context, acquisition_query={
        "utm_source": "telegram_channel", "utm_content": "post_42", "yclid": "channel-click", "email": "discard@example.test"
    })
    with factory() as db:
        payment = db.scalar(select(Payment))
        snapshot = payment.raw_payload["trusted_source_snapshot"]
        assert snapshot["status"] == "reported"
        personal = payment.raw_payload["personal_source_snapshot"]
        assert personal["status"] == "verified"
        assert personal["original_acquisition"]["raw_query"]["yclid"] == "old-bot"
        assert snapshot["original_acquisition"]["raw_query"] == {
            "utm_source": "telegram_channel", "utm_content": "post_42", "yclid": "channel-click"
        }
    assert client.post("/integrations/robokassa/result2", content=signed_result(key, checkout["invoice_id"], "5900.00")).status_code == 200
    with factory() as db:
        event = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == "purchase_paid"))
        assert event.metadata_json["raw_query"] == {"yclid": "channel-click"}
        assert db.scalar(select(Payment)).raw_payload["personal_source_snapshot"] == personal
    app.dependency_overrides.clear()


def test_untagged_direct_purchase_does_not_infer_old_bot_source() -> None:
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    seed_personal_link_source(factory, email="buyer@example.test", yclid="old-bot")
    checkout = create_checkout(client)
    assert client.post("/integrations/robokassa/result2", content=signed_result(key, checkout["invoice_id"], "5900.00")).status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert "trusted_source_snapshot" not in payment.raw_payload
        event = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == "purchase_paid"))
        assert event.metadata_json["raw_query"] == {}
        assert event.metadata_json["attribution_source"] == "unattributed"
    app.dependency_overrides.clear()


def test_tampered_or_expired_source_context_is_stored_as_unknown() -> None:
    client, factory, _ = make_client(test_mode=False)
    seed_catalog(factory)
    _, source_context = seed_personal_link_source(
        factory, email="buyer@example.test", yclid="trusted-yclid"
    )
    tampered = source_context[:-1] + ("x" if source_context[-1] != "x" else "y")
    with factory() as db:
        token_row = db.scalar(select(MessengerLinkToken))
        assert token_row is not None
        expired = issue_checkout_source_context(
            "robokassa-tests", token_row, now=datetime.now(timezone.utc) - timedelta(hours=3)
        )

    for source_context in (tampered, expired):
        checkout = create_checkout(
            client, email="buyer@example.test", source_context=source_context
        )
        with factory() as db:
            payment = db.scalar(
                select(Payment).where(Payment.external_order_id == checkout["invoice_id"])
            )
            assert payment is not None
            assert payment.raw_payload["trusted_source_snapshot"] == {"status": "unknown"}
    app.dependency_overrides.clear()


def test_invalid_signature_or_amount_cannot_confirm_payment() -> None:
    client, factory, key = make_client()
    seed_catalog(factory)
    result = create_checkout(client, email="safe@example.test")
    other_key, _ = certificate_pair()

    invalid = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(other_key, result["invoice_id"], "5900.00"),
    )
    wrong_amount = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, result["invoice_id"], "1.00"),
    )

    assert invalid.status_code == 400
    assert wrong_amount.status_code == 400
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment is not None and payment.payment_status == "pending"
        assert db.scalar(select(func.count(User.id))) == 0
        assert db.scalar(select(func.count(UserAccess.id))) == 0
    app.dependency_overrides.clear()


def test_signed_wrong_shop_or_non_ok_state_cannot_confirm_payment() -> None:
    client, factory, key = make_client()
    seed_catalog(factory)
    result = create_checkout(client)

    wrong_shop = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(
            key, result["invoice_id"], "5900.00", shop="another-shop"
        ),
    )
    failed_state = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, result["invoice_id"], "5900.00", state="FAIL"),
    )

    assert wrong_shop.status_code == 400
    assert failed_state.status_code == 400
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment is not None and payment.payment_status == "pending"
        assert db.scalar(select(func.count(User.id))) == 0
    app.dependency_overrides.clear()


def test_personal_offer_changes_preview_and_checkout_by_one_thousand() -> None:
    client, factory, key = make_client()
    seed_catalog(factory)
    with factory() as db:
        user = User(display_name="Избранный", data_origin="native")
        db.add(user)
        db.flush()
        expires_at = datetime.now(timezone.utc) + timedelta(hours=72)
        db.add(
            UserOffer(
                user_id=user.id,
                stage_code="intensive_day4_discount",
                started_at=datetime.now(timezone.utc),
                expires_at=expires_at,
                status="active",
                snapshot={"offer_id": "intensive-day4-1000", "discount_amount": 1000},
            )
        )
        db.commit()
        token = create_offer_token(db, user.id, expires_at)
        db.commit()
        offer_user_id = user.id

    preview = client.get("/api/pricing/site/preview", params={"intensive_offer": token})
    checkout = client.post(
        "/api/payments/robokassa/checkout",
        json={"accept_offer": True, "data_consent": True,
            "price_code": "site.masterclass.basic",
            "email": "selected@example.test",
            "intensive_offer": token,
        },
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert preview.status_code == 200
    assert preview.json()["tariffs"][0]["sale_amount"] == 5900
    assert preview.json()["tariffs"][0]["personal_sale_amount"] == 4900
    assert checkout.status_code == 200
    assert checkout.json()["amount"] == 4900
    assert checkout.json()["payment_form"]["fields"]["OutSum"] == "4900.00"
    callback = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout.json()["invoice_id"], "4900.00"),
    )
    assert callback.status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        email = db.scalar(select(UserEmail))
        assert payment is not None and payment.user_id == offer_user_id
        assert payment.payment_status == "test_paid"
        assert email is not None and email.user_id == offer_user_id
        assert email.email_normalized == "selected@example.test"
        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(func.count(UserAccess.id))) == 0
    app.dependency_overrides.clear()


@pytest.mark.parametrize("amount", ["-1", "0", "0.001", "10000001"])
def test_invalid_manual_amount_does_not_create_payment_or_grant_access(amount):
    from app.models import Payment, UserAccess
    from sqlalchemy import func

    client, factory, _ = make_client()
    response = client.post(
        "/api/payments/robokassa/manual-checkout",
        json={"accept_offer": True, "data_consent": True, "amount": amount, "email": "negative@example.test"},
        headers={"Origin": "https://app.edabalans.ru"},
    )
    assert response.status_code == 422
    with factory() as db:
        for model in (Payment, UserAccess):
            assert db.scalar(select(func.count()).select_from(model)) == 0


def test_manual_payment_keeps_comment_without_creating_access_or_account() -> None:
    client, factory, key = make_client(test_mode=False)

    page = client.get("/pay")
    checkout = client.post(
        "/api/payments/robokassa/manual-checkout",
        json={"accept_offer": True, "data_consent": True,
            "amount": "3500.50",
            "payer_name": "Ирина Петрова",
            "email": "irina@example.test",
            "comment": "Консультация по питанию, о которой договорились",
        },
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert page.status_code == 200
    assert "Страница индивидуальной оплаты" in page.text
    assert "Укажите сумму в рублях" in page.text
    assert 'value="9 900"' not in page.text
    assert 'id="details-modal"' not in page.text
    assert 'id="payment-form"' in page.text
    assert 'id="details-step"' not in page.text
    assert 'class="legal"><input' in page.text
    assert checkout.status_code == 200
    assert checkout.json()["amount"] == 3500.5
    assert checkout.json()["payment_form"]["fields"]["OutSum"] == "3500.50"
    callback = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout.json()["invoice_id"], "3500.50"),
    )
    assert callback.status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        checkout_row = db.scalar(select(OfferCheckout))
        assert payment is not None
        assert payment.payment_status == "paid"
        assert payment.raw_payload["payer_name"] == "Ирина Петрова"
        assert payment.raw_payload["comment"] == "Консультация по питанию, о которой договорились"
        assert checkout_row is not None and checkout_row.checkout_kind == "manual_service"
        alert = db.scalar(select(OwnerPaymentNotification).where(OwnerPaymentNotification.payment_id == payment.id))
        assert alert is not None and "Консультация по питанию" in alert.message_text
        assert db.scalar(select(func.count(User.id))) == 0
        assert db.scalar(select(func.count(UserAccess.id))) == 0
        assert db.scalar(
            select(func.count(TelegramTrackingEvent.id)).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ) == 0
    app.dependency_overrides.clear()


def test_manual_payment_accepts_omitted_comment_and_name() -> None:
    from html.parser import HTMLParser

    class FormFields(HTMLParser):
        def __init__(self):
            super().__init__()
            self.fields = {}

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if values.get("id") in {"comment", "payer-name"}:
                self.fields[values["id"]] = values

    client, factory, key = make_client(test_mode=False)
    fields = FormFields()
    fields.feed(client.get("/pay").text)
    assert "required" not in fields.fields["comment"]
    assert "payer-name" not in fields.fields
    body = {"accept_offer": True, "data_consent": True, "amount": "3500", "email": "irina@example.test"}
    headers = {"Origin": "https://app.edabalans.ru"}
    response = client.post("/api/payments/robokassa/manual-checkout", json=body, headers=headers)
    assert response.status_code == 200, response.text
    callback = client.post("/integrations/robokassa/result2", content=signed_result(key, response.json()["invoice_id"], "3500.00"))
    assert callback.status_code == 200
    with factory() as db:
        payment = db.scalar(select(Payment))
        assert payment.raw_payload["comment"] == ""
        assert payment.raw_payload["payer_name"] == ""
        assert db.scalar(select(func.count(User.id))) == 0
        assert db.scalar(select(func.count(UserAccess.id))) == 0
    app.dependency_overrides.clear()


def test_personal_offer_rejects_another_email_before_payment() -> None:
    client, factory, _ = make_client()
    seed_catalog(factory)
    with factory() as db:
        user = User(display_name="Избранный", data_origin="native")
        db.add(user)
        db.flush()
        db.add(
            UserEmail(
                user_id=user.id,
                email_original="selected@example.test",
                email_normalized="selected@example.test",
                source="crm",
                verification_status="legacy_unverified",
            )
        )
        expires_at = datetime.now(timezone.utc) + timedelta(hours=72)
        db.add(
            UserOffer(
                user_id=user.id,
                stage_code="intensive_day4_discount",
                started_at=datetime.now(timezone.utc),
                expires_at=expires_at,
                status="active",
                snapshot={"offer_id": "intensive-day4-1000", "discount_amount": 1000},
            )
        )
        db.commit()
        token = create_offer_token(db, user.id, expires_at)
        db.commit()

    response = client.post(
        "/api/payments/robokassa/checkout",
        json={"accept_offer": True, "data_consent": True,
            "price_code": "site.masterclass.basic",
            "email": "typo@example.test",
            "intensive_offer": token,
        },
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert response.status_code == 422
    with factory() as db:
        assert db.scalar(select(func.count(Payment.id))) == 0
    app.dependency_overrides.clear()


def test_public_subscription_uses_postgres_price_and_existing_account() -> None:
    client, factory, _ = make_client()
    user_id = seed_subscription_catalog(factory)

    page = client.get("/subscription")
    offer = client.get("/api/payments/robokassa/subscription/offer")
    checkout = client.post(
        "/api/payments/robokassa/subscription/checkout",
        json={"accept_offer": True, "data_consent": True, "email": "member@example.test", "accept_terms": True},
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert page.status_code == 200
    assert "Управление подпиской" in page.text
    assert offer.status_code == 200
    assert offer.json()["amount"] == 9800
    assert checkout.status_code == 200, checkout.text
    assert checkout.json()["amount"] == 9800
    fields = checkout.json()["payment_form"]["fields"]
    assert fields["OutSum"] == "9800.00"
    assert fields["Recurring"] == "true"
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        payment = db.scalar(select(Payment))
        assert row is not None and row.user_id == user_id
        assert row.amount == Decimal("9800")
        assert payment is not None and payment.user_id == user_id
        assert db.scalar(select(func.count(User.id))) == 1
    app.dependency_overrides.clear()


def test_subscription_month_end_is_clamped_to_last_calendar_day() -> None:
    january = datetime(2027, 1, 31, 12, 30, tzinfo=timezone.utc)
    leap_january = datetime(2028, 1, 31, 12, 30, tzinfo=timezone.utc)

    assert subscription_service.add_calendar_month(january) == datetime(
        2027, 2, 28, 12, 30, tzinfo=timezone.utc
    )
    assert subscription_service.add_calendar_month(leap_january) == datetime(
        2028, 2, 29, 12, 30, tzinfo=timezone.utc
    )


def test_subscription_rejects_unknown_account_before_creating_invoice() -> None:
    client, factory, _ = make_client()
    seed_subscription_catalog(factory, with_user=False)

    response = client.post(
        "/api/payments/robokassa/subscription/checkout",
        json={"accept_offer": True, "data_consent": True, "email": "unknown@example.test", "accept_terms": True},
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert response.status_code == 422
    assert "Не удалось подтвердить готовый аккаунт" in response.text
    with factory() as db:
        assert db.scalar(select(func.count(Payment.id))) == 0
        assert db.scalar(select(func.count(RecurringSubscription.id))) == 0
    app.dependency_overrides.clear()


def test_subscription_result_activates_month_without_account_onboarding() -> None:
    client, factory, key = make_client(
        test_mode=False, account_onboarding_enabled=True
    )
    user_id = seed_subscription_catalog(factory)
    checkout = client.post(
        "/api/payments/robokassa/subscription/checkout",
        json={"accept_offer": True, "data_consent": True, "email": "member@example.test", "accept_terms": True},
        headers={"Origin": "https://app.edabalans.ru"},
    ).json()

    response = client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout["invoice_id"], "9800.00"),
    )

    assert response.status_code == 200, response.text
    status_response = client.get(
        f"/api/payments/robokassa/{checkout['invoice_id']}/status"
    )
    assert status_response.json()["success_kind"] == "coaching_subscription"
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        assert row is not None and row.status == "active"
        assert row.user_id == user_id
        assert row.successful_payments == 1
        assert row.current_period_end == subscription_service.add_calendar_month(
            row.current_period_start
        )
        assert row.next_charge_at == row.current_period_end
        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(func.count(AccountOnboarding.id))) == 0
        assert db.scalar(
            select(func.count(TelegramTrackingEvent.id)).where(
                TelegramTrackingEvent.event_type == "purchase_paid"
            )
        ) == 0
    app.dependency_overrides.clear()


def test_subscription_cancellation_requires_login_and_stops_future_charge() -> None:
    client, factory, key = make_client(test_mode=False)
    user_id = seed_subscription_catalog(factory)
    checkout = client.post(
        "/api/payments/robokassa/subscription/checkout",
        json={"accept_offer": True, "data_consent": True, "email": "member@example.test", "accept_terms": True},
        headers={"Origin": "https://app.edabalans.ru"},
    ).json()
    client.post(
        "/integrations/robokassa/result2",
        content=signed_result(key, checkout["invoice_id"], "9800.00"),
    )

    denied = client.post(
        "/api/payments/robokassa/subscription/cancel",
        headers={"Origin": "https://app.edabalans.ru"},
    )
    assert denied.status_code == 401
    raw_session = "subscription-session-token"
    with factory() as db:
        db.add(
            AccountSession(
                user_id=user_id,
                token_hash=token_hash(raw_session),
                password_version=1,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                last_seen_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    client.cookies.set(COOKIE_NAME, raw_session)

    cancelled = client.post(
        "/api/payments/robokassa/subscription/cancel",
        headers={"Origin": "https://app.edabalans.ru"},
    )

    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["subscription"]["status"] == "cancelled"
    repeated = client.post("/api/payments/robokassa/subscription/cancel", headers={"Origin": "https://app.edabalans.ru"})
    assert repeated.status_code == 200
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        assert row is not None and row.next_charge_at is None
        assert row.current_period_end is not None
        alerts = db.scalars(select(OwnerPaymentNotification).where(OwnerPaymentNotification.event_kind == "subscription_cancelled")).all()
        assert len(alerts) == 1
        assert "❌ Отмена подписки · 9 800 ₽ / месяц" in alerts[0].message_text
    app.dependency_overrides.clear()


def test_failed_recurring_charge_notifies_only_after_final_failure(monkeypatch) -> None:
    _, factory, _ = make_client(test_mode=False)
    user_id = seed_subscription_catalog(factory)
    now = datetime.now(timezone.utc)
    with factory() as db:
        version = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
        subscription = RecurringSubscription(
            user_id=user_id,
            product_code="COACHING",
            price_entry_code="subscription.coaching.monthly",
            pricing_version_id=version.id,
            email_normalized="member@example.test",
            amount=Decimal("9800"),
            status="charging",
            parent_invoice_id="100",
            pending_invoice_id="101",
            current_period_start=now - timedelta(days=31),
            current_period_end=now,
            next_status_check_at=now,
            terms_accepted_at=now - timedelta(days=31),
        )
        payment = Payment(
            user_id=user_id,
            source="robokassa",
            external_order_id="101",
            email_at_purchase="member@example.test",
            product_name_raw="Индивидуальное сопровождение — 1 месяц",
            amount=Decimal("9800"),
            payment_status="pending",
        )
        db.add(payment)
        db.flush()
        db.add(
            OfferCheckout(
                user_id=user_id,
                checkout_kind="recurring_subscription",
                offer_code="subscription.coaching.monthly",
                title="Индивидуальное сопровождение — 1 месяц",
                items=[],
                amount=Decimal("9800"),
                expires_at=now + timedelta(days=1),
                payment_id=payment.id,
            )
        )
        db.add(subscription)
        db.commit()

    settings = app.dependency_overrides[get_settings]().model_copy(
        update={
            "robokassa_password_2": "production-password-2",
            "smtp_host": "smtp.example.test",
            "smtp_from_email": "hello@example.test",
        }
    )
    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(
        subscription_service,
        "_operation_state",
        lambda _settings, _invoice: (0, 10),
    )
    sent = []
    monkeypatch.setattr(
        subscription_service,
        "_send_message",
        lambda message, _settings: sent.append(message),
    )

    assert subscription_service.send_one_failure_notification(settings) is False
    assert subscription_service.check_one_pending_charge(settings) is True
    assert sent == []
    assert subscription_service.send_one_failure_notification(settings) is True
    assert len(sent) == 1
    assert "пополните" in sent[0].get_body(preferencelist=("plain",)).get_content().lower()
    assert subscription_service.send_one_failure_notification(settings) is False
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        assert row is not None and row.status == "past_due"
        assert row.failure_notification_status == "sent"
        assert row.failure_notified_at is not None
    app.dependency_overrides.clear()


def test_due_subscription_creates_child_invoice_on_recurring_endpoint(monkeypatch) -> None:
    _, factory, _ = make_client(test_mode=False)
    user_id = seed_subscription_catalog(factory)
    now = datetime.now(timezone.utc)
    with factory() as db:
        version = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
        db.add(
            RecurringSubscription(
                user_id=user_id,
                product_code="COACHING",
                price_entry_code="subscription.coaching.monthly",
                pricing_version_id=version.id,
                email_normalized="member@example.test",
                amount=Decimal("9800"),
                status="active",
                parent_invoice_id="100",
                successful_payments=1,
                current_period_start=now - timedelta(days=31),
                current_period_end=now,
                next_charge_at=now,
                terms_accepted_at=now - timedelta(days=31),
            )
        )
        db.commit()

    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return f"OK+{captured['fields']['InvoiceID']}".encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["fields"] = {
            key: values[0]
            for key, values in parse_qs(request.data.decode()).items()
        }
        return FakeResponse()

    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(subscription_service.urllib.request, "urlopen", fake_urlopen)
    settings = app.dependency_overrides[get_settings]().model_copy(
        update={"robokassa_result_url_2": "https://edabalans.ru/integrations/robokassa/result2"}
    )

    assert subscription_service.charge_one_due_subscription(settings) is True
    fields = captured["fields"]
    assert captured["url"] == "https://auth.robokassa.ru/Merchant/Recurring"
    assert fields["PreviousInvoiceID"] == "100"
    assert fields["OutSum"] == "9800.00"
    assert "Recurring" not in fields
    signature_source = ":".join(
        [
            "edabalans-test",
            "9800.00",
            fields["InvoiceID"],
            fields["Receipt"],
            fields["ResultUrl2"],
            "production-password-1",
        ]
    )
    assert fields["SignatureValue"] == hashlib.sha256(
        signature_source.encode("utf-8")
    ).hexdigest()
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        child = db.scalar(
            select(Payment).where(Payment.external_order_id == fields["InvoiceID"])
        )
        assert row is not None and row.status == "charging"
        assert row.pending_invoice_id == fields["InvoiceID"]
        assert row.next_status_check_at is not None
        assert child is not None and child.raw_payload["recurring_role"] == "child"
    app.dependency_overrides.clear()


def test_lost_recurring_response_is_polled_before_failure_email(monkeypatch) -> None:
    _, factory, _ = make_client(test_mode=False)
    user_id = seed_subscription_catalog(factory)
    now = datetime.now(timezone.utc)
    with factory() as db:
        version = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
        db.add(
            RecurringSubscription(
                user_id=user_id,
                product_code="COACHING",
                price_entry_code="subscription.coaching.monthly",
                pricing_version_id=version.id,
                email_normalized="member@example.test",
                amount=Decimal("9800"),
                status="active",
                parent_invoice_id="100",
                successful_payments=1,
                current_period_start=now - timedelta(days=31),
                current_period_end=now,
                next_charge_at=now,
                terms_accepted_at=now - timedelta(days=31),
            )
        )
        db.commit()

    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(
        subscription_service.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(TimeoutError("response lost")),
    )
    settings = app.dependency_overrides[get_settings]()

    assert subscription_service.charge_one_due_subscription(settings) is True
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        assert row is not None and row.status == "charging"
        assert row.pending_invoice_id is not None
        assert row.next_status_check_at is not None
        assert row.failure_notification_status is None
    app.dependency_overrides.clear()


def test_operation_state_recovers_success_when_result2_is_delayed(monkeypatch) -> None:
    _, factory, _ = make_client(test_mode=False)
    user_id = seed_subscription_catalog(factory)
    now = datetime.now(timezone.utc)
    with factory() as db:
        version = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
        subscription = RecurringSubscription(
            user_id=user_id,
            product_code="COACHING",
            price_entry_code="subscription.coaching.monthly",
            pricing_version_id=version.id,
            email_normalized="member@example.test",
            amount=Decimal("9800"),
            status="charging",
            parent_invoice_id="100",
            pending_invoice_id="101",
            successful_payments=1,
            current_period_start=now - timedelta(days=31),
            current_period_end=now,
            charge_started_at=now - timedelta(minutes=10),
            next_status_check_at=now,
            terms_accepted_at=now - timedelta(days=31),
        )
        db.add(subscription)
        db.flush()
        payment = Payment(
            user_id=user_id,
            pricing_version_id=version.id,
            price_entry_code="subscription.coaching.monthly",
            source="robokassa",
            external_order_id="101",
            email_at_purchase="member@example.test",
            product_name_raw="Индивидуальное сопровождение — 1 месяц",
            amount=Decimal("9800"),
            payment_status="pending",
            raw_payload={
                "subscription_id": str(subscription.id),
                "recurring_role": "child",
                "account_purchase": True,
            },
        )
        db.add(payment)
        db.flush()
        db.add(
            OfferCheckout(
                user_id=user_id,
                checkout_kind="recurring_subscription",
                offer_code="subscription.coaching.monthly",
                title="Индивидуальное сопровождение — 1 месяц",
                items=[],
                amount=Decimal("9800"),
                expires_at=now + timedelta(days=1),
                payment_id=payment.id,
            )
        )
        db.commit()

    settings = app.dependency_overrides[get_settings]().model_copy(
        update={"robokassa_password_2": "production-password-2"}
    )
    monkeypatch.setattr(subscription_service, "SessionLocal", factory)
    monkeypatch.setattr(subscription_service, "_operation_state", lambda *_args: (0, 100))

    assert subscription_service.check_one_pending_charge(settings) is True
    with factory() as db:
        row = db.scalar(select(RecurringSubscription))
        child = db.scalar(select(Payment).where(Payment.external_order_id == "101"))
        assert row is not None and row.status == "active"
        assert row.successful_payments == 2
        assert row.pending_invoice_id is None
        assert row.next_charge_at == row.current_period_end
        assert child is not None and child.payment_status == "paid"
        assert child.raw_payload["reconciled_via"] == "OpStateExt"
    app.dependency_overrides.clear()


def test_browser_contact_survives_callback_without_becoming_the_buyer():
    from app.browser_journey_service import resolve_browser, bind_personal, issue_context
    from app.models import MessengerAccount
    from app.owner_payment_notification_service import _message_for_payment
    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    with factory() as db:
        observed_user=User(data_origin="native", status="active")
        db.add(observed_user); db.flush()
        personal,_=issue_access_token(db,observed_user.id,"telegram")
        db.add(MessengerAccount(user_id=observed_user.id,platform="telegram",platform_user_id="1234567",username="fixture_buyer",source="test",is_deliverable=True))
        row=resolve_browser(db,"robokassa-tests",None)
        bind_personal(db,row,"robokassa-tests",token=personal)
        context=issue_context("robokassa-tests",row.metadata_json["browser_id"])
        db.commit(); observed_id=observed_user.id
    result=client.post("/api/payments/robokassa/checkout", json={"accept_offer": True, "data_consent": True, "price_code":"site.masterclass.basic", "email":"actual@example.test", "browser_context":context},headers={"Origin":"https://app.edabalans.ru"})
    assert result.status_code==200, result.text
    invoice=result.json()["invoice_id"]
    with factory() as db:
        payment=db.scalar(select(Payment).where(Payment.external_order_id==invoice))
        assert payment.user_id is None
        assert payment.raw_payload["observed_browser"]["user_id"]==str(observed_id)
    assert client.post("/integrations/robokassa/result2",content=signed_result(key,invoice,"5900.00")).status_code==200
    with factory() as db:
        payment=db.scalar(select(Payment).where(Payment.external_order_id==invoice))
        assert payment.user_id != observed_id
        assert payment.email_at_purchase=="actual@example.test"
        assert payment.raw_payload["observed_browser"]["user_id"]==str(observed_id)
        assert "https://t.me/fixture_buyer" in _message_for_payment(db,payment,"paid")
        assert db.scalar(select(UserAccess).where(UserAccess.user_id==observed_id)) is None
        from app.crm_service import user_detail
        card=user_detail(db,payment.user_id)
        assert card["observed_contacts"][0]["username"]=="fixture_buyer"
        assert card["observed_contacts"][0]["user_id"]==str(observed_id)
        assert card["messengers"]==[]
    app.dependency_overrides.clear()

@pytest.mark.parametrize('route', ['/pay', '/payment', '/payment_5900', '/payment_7990', '/payment_7900', '/payment_9800', '/payment_all', '/subscription', '/payments/robokassa/success', '/payments/robokassa/fail', '/preview/robokassa-success/manual-service'])
def test_payment_pages_use_the_shared_public_footer(route: str) -> None:
    client = TestClient(app, base_url='https://app.edabalans.ru')
    response = client.get(route)
    assert response.status_code == 200
    assert response.text.count('data-edabalans-site-footer') >= 1
    assert response.text.count('<script src="/site-footer.js" defer></script>') == 1
    assert '<footer class="footer">' not in response.text


def test_manual_payment_footer_follows_the_inline_form() -> None:
    client = TestClient(app, base_url='https://app.edabalans.ru')
    page = client.get('/pay').text
    assert page.index('</form>') < page.index('<div data-edabalans-site-footer>')


@pytest.mark.parametrize("support_choice, expected_amount", [("false", "16800.00"), ("true", "19800.00"), (None, None), ("3000", None)])
def test_homepage_consultation_checkout_prices_explicit_support_choice(support_choice, expected_amount):
    client, factory, key = make_client()
    seed_catalog(factory)
    try:
        with factory() as db:
            db.add(Resource(code="ACCESS_CONSULTATION", name="Индивидуальная консультация"))
            version = db.scalar(select(PricingVersion).where(PricingVersion.status == "active"))
            db.add(PriceEntry(
                version_id=version.id,
                code="site.masterclass.consult",
                section="site_tariffs",
                name="С консультацией",
                product_code="MASTERCLASS_CONSULT",
                resource_codes=["ACCESS_MASTERCLASS", "ACCESS_CONSULTATION"],
                sale_amount=Decimal("16800"),
                compare_at_amount=Decimal("22500"),
                metadata_json={"course_support_amount": 3000},
                enabled=True,
                sort_order=30,
            ))
            db.commit()
        pricing = client.get("/api/pricing/site/preview").json()
        consult = next(row for row in pricing["tariffs"] if row["code"] == "site.masterclass.consult")
        assert (consult["sale_amount"], consult["course_support_amount"]) == (16800, 3000)
        form = {
            "price_code": "site.masterclass.consult",
            "email": "buyer@example.test",
            "accept_offer": "true",
            "data_consent": "true",
            "amount": "1",
        }
        if support_choice is not None:
            form["course_support"] = support_choice
        response = client.post("/api/payments/robokassa/start", data=form,
                               headers={"Origin": "https://app.edabalans.ru"})
        with factory() as db:
            payment = db.scalar(select(Payment))
            if expected_amount is None:
                assert response.status_code == 422
                assert payment is None
                return
            assert response.status_code == 200, response.text
            assert f'name="OutSum" value="{expected_amount}"' in response.text
            assert 'name="Recurring"' not in response.text
            assert payment.amount == Decimal(expected_amount)
            assert payment.raw_payload["course_support"] == {
                "selected": support_choice == "true",
                "amount": 3000 if support_choice == "true" else 0,
            }
            assert ("с поддержкой во время программы" in payment.product_name_raw) == (support_choice == "true")
            checkout = db.scalar(select(OfferCheckout))
            assert checkout.amount == payment.amount
            assert checkout.items == ["ACCESS_MASTERCLASS", "ACCESS_CONSULTATION"]
        callback = client.post("/integrations/robokassa/result2", content=signed_result(
            key, payment.external_order_id, expected_amount,
        ))
        assert callback.status_code == 200, callback.text
        with factory() as db:
            confirmed = db.get(Payment, payment.id)
            assert confirmed.payment_status == "test_paid"
            assert confirmed.raw_payload["course_support"] == payment.raw_payload["course_support"]
        if support_choice == "false":
            legacy = client.post("/api/payments/robokassa/checkout", json={
                "price_code": "site.masterclass.consult", "email": "legacy@example.test",
                "accept_offer": True, "data_consent": True,
            }, headers={"Origin": "https://app.edabalans.ru"})
            assert legacy.status_code == 200, legacy.text
            assert legacy.json()["amount"] == 16800
    finally:
        app.dependency_overrides.clear()


def test_consultation_capacity_changes_only_after_payment_and_reopens_places():
    from app.consultation_capacity import available_consultations

    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    try:
        with factory() as db:
            db.add(Resource(code="ACCESS_CONSULTATION", name="Индивидуальная консультация"))
            version = db.scalar(select(PricingVersion))
            db.add(PriceEntry(
                version_id=version.id, code="site.masterclass.consult", section="site_tariffs",
                name="С консультацией", product_code="MASTERCLASS_CONSULT", enabled=True,
                sale_amount=Decimal("16800"), resource_codes=["ACCESS_MASTERCLASS", "ACCESS_CONSULTATION"],
                metadata_json={"course_support_amount": 3000},
            ))
            db.commit()

        def places():
            rows = client.get("/api/pricing/site/preview").json()["tariffs"]
            return next(row["available_places"] for row in rows if row["code"] == "site.masterclass.consult")

        def book(email):
            return client.post("/api/payments/robokassa/checkout", json={
                "price_code": "site.masterclass.consult", "email": email,
                "accept_offer": True, "data_consent": True, "course_support": False,
            }, headers={"Origin": "https://app.edabalans.ru"})

        assert places() == 2
        one = book("first@example.test").json()
        two = book("second@example.test").json()
        assert places() == 2
        for invoice, expected in ((one, 1), (one, 1), (two, 0)):
            paid = client.post("/integrations/robokassa/result2", content=signed_result(
                key, invoice["invoice_id"], "16800.00", operation_id=invoice["invoice_id"],
            ))
            assert paid.status_code == 200, paid.text
            assert places() == expected
        assert book("third@example.test").status_code == 422
        now = datetime.now(timezone.utc)
        with factory() as db:
            assert available_consultations(db, now + timedelta(minutes=4)) == 0
            assert available_consultations(db, now + timedelta(minutes=5)) == 1
            assert available_consultations(db, now + timedelta(minutes=34)) == 1
            assert available_consultations(db, now + timedelta(minutes=35)) == 2
    finally:
        app.dependency_overrides.clear()


def test_group_checkout_keeps_purchased_start_when_catalog_switches_back():
    from app.masterclass_routes import course_day_can_open, purchased_group_start
    from app.pricing_service import group_start_at

    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    start_date = (datetime.now(timezone.utc) + timedelta(days=10)).date()
    try:
        with factory() as db:
            db.add(Resource(code="ACCESS_RECIPES", name="Система рецептов"))
            version = db.scalar(select(PricingVersion))
            entry = PriceEntry(
                version_id=version.id, code="site.masterclass.recipes", section="site_tariffs",
                name="Стандартный", product_code="MASTERCLASS_RECIPES", enabled=True,
                sale_amount=Decimal("12800"), compare_at_amount=Decimal("15800"),
                resource_codes=["ACCESS_MASTERCLASS", "ACCESS_RECIPES"],
                metadata_json={"group_start_date": start_date.isoformat()},
            )
            db.add(entry)
            db.commit()
            starts = group_start_at(entry)
            assert starts == datetime.combine(start_date, datetime.min.time(), timezone.utc) + timedelta(hours=3)

        checkout = client.post("/api/payments/robokassa/checkout", json={
            "price_code": "site.masterclass.recipes", "email": "group@example.test",
            "accept_offer": True, "data_consent": True,
        }, headers={"Origin": "https://app.edabalans.ru"})
        assert checkout.status_code == 200, checkout.text
        assert checkout.json()["amount"] == 12800
        with factory() as db:
            entry = db.scalar(select(PriceEntry).where(PriceEntry.code == "site.masterclass.recipes"))
            entry.metadata_json = {}
            entry.sale_amount = Decimal("9800")
            db.commit()
        paid = client.post("/integrations/robokassa/result2", content=signed_result(
            key, checkout.json()["invoice_id"], "12800.00",
        ))
        assert paid.status_code == 200, paid.text
        with factory() as db:
            payment = db.scalar(select(Payment))
            assert purchased_group_start(db, payment.user_id, starts - timedelta(seconds=1)) == starts
            assert course_day_can_open(db, payment.user_id, 1, starts - timedelta(seconds=1)) == (False, "timer", starts)
            assert course_day_can_open(db, payment.user_id, 1, starts)[0] is True
            checkout = db.scalar(select(OfferCheckout))
            assert "ACCESS_RECIPES" in checkout.items
    finally:
        app.dependency_overrides.clear()


def test_personal_loyalty_checkout_preserves_amount_and_grants_right_once(monkeypatch):
    from app.loyalty_offers import assign, campaign_code, start, STAGE
    from app.models import MasterclassEvent, MasterclassNotification, UserOffer

    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    try:
        with factory() as db:
            recipe = Resource(code="ACCESS_RECIPES", name="Система рецептов")
            user = User(data_origin="native", first_seen_at=datetime.now(timezone.utc))
            db.add_all([recipe, user])
            db.flush()
            user_id = user.id
            recipe_id = recipe.id
            resource = db.scalar(select(Resource).where(Resource.code == "ACCESS_MASTERCLASS"))
            db.add_all([
                UserEmail(user_id=user.id, email_original="loyal@example.test", email_normalized="loyal@example.test", source="test", verification_status="verified"),
                UserAccess(user_id=user.id, resource_id=resource.id, source="manual", granted_at=datetime.now(timezone.utc)),
                AccountCredential(user_id=user.id, password_hash="unused", password_version=1, issued_via="test"),
                AccountSession(user_id=user.id, token_hash=token_hash("loyal-session"), password_version=1, expires_at=datetime.now(timezone.utc) + timedelta(days=1)),
            ])
            db.commit()
            now = datetime.now(timezone.utc) - timedelta(minutes=5)
            ordinary_event = MasterclassEvent(user_id=user.id,event_type="offer_started",event_key="ordinary-window",placement="day-1-offer",occurred_at=now)
            db.add(ordinary_event)
            db.flush()
            db.add_all([UserOffer(user_id=user.id,stage_code="early",status="active",started_at=now,expires_at=now+timedelta(days=3),trigger_event_id=ordinary_event.id),
                        MasterclassNotification(user_id=user.id,event_id=ordinary_event.id,notification_kind="sales_last_chance_due",deduplication_key="ordinary-reminder",due_at=now+timedelta(days=1),expires_at=now+timedelta(days=3))])
            row = assign(db, user)
            row = start(db, user)
            code = campaign_code(row)+"recipes"
            expiry = row.expires_at.isoformat()
        client.cookies.set(COOKIE_NAME, "loyal-session")
        def current_offer(db, user, placement, **kwargs):
            return {"staged_upsells": True, "stage": STAGE, "personal_loyalty": {"status": "active"},
                    "expires_at": expiry, "pricing_version_id": None,
                    "offers": [{"code": code, "title": "Система рецептов", "items": ["recipes"], "price": 1499}]}
        monkeypatch.setattr("app.robokassa_routes.build_offers", current_offer)
        endpoint = "/api/payments/robokassa/account-offers/checkout"
        headers = {"Origin": "https://app.edabalans.ru"}
        body = {"offer_code": code, "expected_price": 1499, "accept_offer": True, "data_consent": True}
        assert client.post(endpoint, json={**body, "expected_price": 1000}, headers=headers).status_code == 409
        checkout = client.post(endpoint, json=body, headers=headers)
        assert checkout.status_code == 200, checkout.text
        invoice = checkout.json()["invoice_id"]
        assert checkout.json()["amount"] == 1499
        retry = client.post(endpoint, json=body, headers=headers)
        assert retry.json()["invoice_id"] == invoice
        callback = signed_result(key, invoice, "1499.00")
        for _ in range(2):
            assert client.post("/integrations/robokassa/result2", content=callback).status_code == 200
        with factory() as db:
            assert db.scalar(select(func.count(UserAccess.id)).where(UserAccess.user_id == user_id, UserAccess.resource_id == recipe_id)) == 1
            assert db.scalar(select(Payment)).payment_status == "paid"
            assert db.scalar(select(OfferCheckout)).offer_code == code
            assert db.scalar(select(func.count(MasterclassEvent.id)).where(MasterclassEvent.event_type == "offer_purchase_confirmed")) == 1
            assert db.scalar(select(MasterclassNotification)).status == "skipped"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("lifetime, ordinary, bundle", [(False, False, False), (True, False, False), (True, True, False), (True, False, True)])
def test_loyalty_discussion_duration_is_bound_to_confirmed_checkout(monkeypatch, lifetime, ordinary, bundle):
    from app.loyalty_offers import assign, campaign_code, start, stored_window, STAGE

    client, factory, key = make_client(test_mode=False)
    seed_catalog(factory)
    try:
        with factory() as db:
            discussion = Resource(code="ACCESS_MASTERCLASS_DISCUSSION", name="Обсуждения")
            user=User(data_origin="native",first_seen_at=datetime.now(timezone.utc))
            db.add_all([discussion,user,Resource(code="ACCESS_RECIPES",name="Рецепты")])
            db.flush()
            user_id, discussion_id=user.id, discussion.id
            resource=db.scalar(select(Resource).where(Resource.code=="ACCESS_MASTERCLASS"))
            db.add_all([UserEmail(user_id=user.id,email_original="loyal-d@example.test",email_normalized="loyal-d@example.test",source="test",verification_status="verified"),
                        UserAccess(user_id=user.id,resource_id=resource.id,source="manual",granted_at=datetime.now(timezone.utc)),
                        AccountCredential(user_id=user.id,password_hash="unused",password_version=1,issued_via="test"),
                        AccountSession(user_id=user.id,token_hash=token_hash("loyal-d-session"),password_version=1,expires_at=datetime.now(timezone.utc)+timedelta(days=1))])
            db.commit()
            row=assign(db,user,discussion_lifetime=lifetime)
            row=start(db,user)
            items=["recipes","discussion"] if bundle else ["discussion"]
            amount=2499 if bundle else 1499
            code="single:discussion" if ordinary else campaign_code(row)+"+".join(items)
            expiry=row.expires_at.isoformat()
        client.cookies.set(COOKIE_NAME,"loyal-d-session")
        def current_offer(db,user,placement,**kwargs):
            return {"staged_upsells":True,"stage":STAGE,"expires_at":expiry,"pricing_version_id":None,
                    "offers":[{"code":code,"title":"Обсуждения","items":items,"price":amount}]}
        monkeypatch.setattr("app.robokassa_routes.build_offers",current_offer)
        result=client.post("/api/payments/robokassa/account-offers/checkout",json={"offer_code":code,"expected_price":amount,"accept_offer":True,"data_consent":True},headers={"Origin":"https://app.edabalans.ru"})
        assert result.status_code==200,result.text
        if lifetime and not ordinary:
            with factory() as db:
                stored_window(db,user_id).expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
                db.commit()
        callback=signed_result(key,result.json()["invoice_id"],f"{amount}.00")
        for _ in range(2):
            assert client.post("/integrations/robokassa/result2",content=callback).status_code==200
        with factory() as db:
            rights=db.scalars(select(UserAccess).where(UserAccess.user_id==user_id,UserAccess.resource_id==discussion_id)).all()
            assert len(rights)==1
            right=rights[0]
            if lifetime and not ordinary:
                assert right.expires_at is None
            else:
                assert right.expires_at-right.granted_at==timedelta(days=30)
    finally:
        app.dependency_overrides.clear()
