import hashlib
import hmac
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("APP_AUTH_SECRET", "test-account-secret")
os.environ.setdefault("ADMIN_USERNAME", "admin@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.account_auth_routes import _attempts, _registration_attempts  # noqa: E402
import app.account_onboarding_service as onboarding_service  # noqa: E402
from app.account_onboarding_service import (  # noqa: E402
    account_access_email,
    account_onboarding_configuration_error,
    ensure_free_account_onboarding,
    ensure_paid_account_onboarding,
    onboarding_links,
)
from app.account_security import (  # noqa: E402
    decrypt_password,
    encrypt_password,
    generate_password,
    password_hash,
    token_hash,
    verify_password,
)
from app.access_routes import account_courses  # noqa: E402
from app.app_service import AppAccessError, require_user_resource  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
import app.main as main_module  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AccountCredential,
    AccountSession,
    AccountOnboarding,
    MessengerAccount,
    MessengerLinkToken,
    Payment,
    Resource,
    User,
    UserAccess,
    UserEmail,
    UserLegalAcceptance,
    AdminAppEdit,
)


def settings() -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_auth_secret="test-account-secret",
        account_telegram_bot_username="test_tg_bot",
        account_max_bot_username="test_max_bot",
        account_onboarding_enabled=True,
        account_email_worker_enabled=True,
        smtp_host="smtp.example.test",
        smtp_username="smtp-user",
        smtp_password="smtp-secret",
        smtp_from_email="cabinet@example.test",
        telegram_test_bot_token="telegram-test-token",
        max_bot_token="max-test-token",
        admin_username="admin@example.com",
        admin_password="test-admin-password",
    )


def setup() -> tuple[TestClient, sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = settings
    main_module.SessionLocal = factory
    _attempts.clear()
    _registration_attempts.clear()
    return TestClient(app, base_url="https://go.example.test"), factory


def seed_credential(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        user = User(display_name="Клиент", status="active")
        db.add(user)
        db.flush()
        db.add_all(
            [
                UserEmail(
                    user_id=user.id,
                    email_original="member@example.test",
                    email_normalized="member@example.test",
                    is_primary=True,
                    source="test",
                ),
                AccountCredential(
                    user_id=user.id,
                    password_hash=password_hash("Test-Password-9", "test-account-secret"),
                    password_version=1,
                    issued_via="telegram",
                ),
            ]
        )
        db.commit()


@pytest.mark.parametrize("body", [{"email": "new@example.test"}, {"email": "new@example.test", "data_consent": False}])
def test_registration_requires_explicit_data_consent_before_creating_account(body):
    client, factory = setup()
    try:
        response = client.post("/api/account-auth/register", json=body)
        assert response.status_code == 422
        with factory() as db:
            assert db.scalar(select(User)) is None
            assert db.scalar(select(AccountOnboarding)) is None
    finally:
        app.dependency_overrides.clear()


def test_public_registration_does_not_accept_documents_for_existing_imported_user():
    client, factory = setup()
    with factory() as db:
        user = User(status="active", data_origin="imported")
        db.add(user)
        db.flush()
        user_id = user.id
        db.add(UserEmail(user_id=user_id, email_original="imported@example.test",
                         email_normalized="imported@example.test", source="test"))
        db.commit()
    try:
        response = client.post("/api/account-auth/register", json={"email": "imported@example.test", "data_consent": True})
        assert response.status_code == 200
        with factory() as db:
            assert db.get(AccountCredential, user_id) is None
            assert db.scalar(select(UserLegalAcceptance).where(UserLegalAcceptance.user_id == user_id)) is None
    finally:
        app.dependency_overrides.clear()


def test_admin_email_message_uses_existing_queue_and_preserves_edited_text(monkeypatch):
    client, factory = setup()
    seed_credential(factory)
    with factory() as db:
        user_id = db.scalar(select(UserEmail.user_id).where(UserEmail.email_normalized == "member@example.test"))
    text = "Мой личный текст.\nЛогин: member@example.test\nПароль: SamplePassword123\n"
    url = f"/admin/api/users/{user_id}/messages/email"
    assert client.post(url, json={"text": text}).status_code == 401
    assert client.post("/admin/api/login", json={"username":"admin@example.com","password":"test-admin-password"}).status_code == 200
    assert client.post(url, json={"text":"  "}).status_code == 422
    response = client.post(url, json={"text":text})
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    assert response.json()["email"] == "member@example.test"
    with factory() as db:
        row = db.scalar(select(AccountOnboarding).where(AccountOnboarding.user_id == user_id))
        assert row.delivery_mode == "admin_message"
        assert "SamplePassword123" not in row.claim_bundle_encrypted
        assert row.email_status == "pending"
        assert db.get(AccountCredential,user_id).password_version == 1
    delivered = []
    monkeypatch.setattr(onboarding_service,"SessionLocal",factory)
    monkeypatch.setattr(onboarding_service,"_send_message",lambda message,_settings:delivered.append(message))
    assert onboarding_service.process_due_account_email(settings()) is True
    assert len(delivered) == 1
    assert delivered[0]["To"] == "member@example.test"
    assert delivered[0].get_body(preferencelist=("plain",)).get_content() == text
    with factory() as db:
        row = db.scalar(select(AccountOnboarding).where(AccountOnboarding.user_id == user_id))
        assert row.email_status == "sent"
        assert db.get(AccountCredential,user_id).password_version == 1
    app.dependency_overrides.clear()


def test_admin_message_does_not_replace_registration_and_retries_smtp(monkeypatch):
    _, factory = setup()
    with factory() as db:
        user = User(status="active")
        db.add(user)
        db.flush()
        db.add(UserEmail(user_id=user.id,email_original="empty@example.test",email_normalized="empty@example.test",is_primary=True,source="test"))
        db.flush()
        row, _ = onboarding_service.queue_admin_message_email(db,user_id=user.id,message_text="Личный текст",settings=settings(),admin="test")
        onboarding = ensure_free_account_onboarding(db,"empty@example.test",settings())
        assert onboarding.id != row.id
        assert onboarding.delivery_mode == "messenger_claim"
        delivery_id = row.id
        db.rollback()
    monkeypatch.setattr(onboarding_service,"SessionLocal",factory)
    def fail_smtp(*_args):
        raise OSError("temporary SMTP failure")
    monkeypatch.setattr(onboarding_service,"_send_message",fail_smtp)
    assert onboarding_service.process_due_account_email(settings()) is True
    with factory() as db:
        item = db.get(AccountOnboarding,delivery_id)
        assert item.email_status == "retry"
        assert item.email_attempt_count == 1
        item.next_email_attempt_at = datetime.now(UTC)-timedelta(seconds=1)
        db.commit()
    delivered = []
    monkeypatch.setattr(onboarding_service,"_send_message",lambda message,_settings:delivered.append(message))
    assert onboarding_service.process_due_account_email(settings()) is True
    assert delivered[0].get_body(preferencelist=("plain",)).get_content().strip() == "Личный текст"
    app.dependency_overrides.clear()


def test_password_encryption_round_trip_uses_secret_and_rejects_wrong_secret() -> None:
    encrypted = encrypt_password("Visible-Password-7", "test-account-secret")
    assert encrypted != "Visible-Password-7"
    assert decrypt_password(encrypted, "test-account-secret") == "Visible-Password-7"
    with pytest.raises(ValueError):
        decrypt_password(encrypted, "wrong-secret")


def test_admin_can_reset_and_reveal_password_with_audit_log() -> None:
    client, factory = setup()
    seed_credential(factory)
    with factory() as db:
        user_id = db.scalar(select(UserEmail.user_id).where(UserEmail.email_normalized == "member@example.test"))
        db.add(AccountSession(
            user_id=user_id,
            token_hash="active-session-token",
            password_version=1,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        ))
        db.commit()
    unauthenticated_legacy = client.post(f"/admin/api/users/{user_id}/credential/reveal")
    assert unauthenticated_legacy.status_code == 401
    unauthenticated_reset = client.post(f"/admin/api/users/{user_id}/credential/reset")
    assert unauthenticated_reset.status_code == 401
    assert client.post("/admin/api/login", json={"username": "admin@example.com", "password": "test-admin-password"}).status_code == 200
    detail = client.get(f"/admin/api/users/{user_id}").json()
    assert detail["credential"]["exists"] is True
    assert detail["credential"]["password_available"] is False
    legacy = client.post(f"/admin/api/users/{user_id}/credential/reveal")
    assert legacy.status_code == 409
    reset = client.post(f"/admin/api/users/{user_id}/credential/reset")
    assert reset.status_code == 200
    assert reset.headers["cache-control"] == "no-store"
    password = reset.json()["password"]
    revealed = client.post(f"/admin/api/users/{user_id}/credential/reveal")
    assert revealed.status_code == 200
    assert revealed.headers["cache-control"] == "no-store"
    assert revealed.json() == {"password": password}
    assert client.get(f"/admin/api/users/{user_id}").json()["credential"]["password_available"] is True
    with factory() as db:
        credential = db.get(AccountCredential, user_id)
        assert credential.password_ciphertext != password
        assert decrypt_password(credential.password_ciphertext, "test-account-secret") == password
        assert verify_password(password, credential.password_hash, "test-account-secret")
        assert db.scalar(select(AccountSession.revoked_at).where(AccountSession.token_hash == "active-session-token")) is not None
        actions = list(db.scalars(select(AdminAppEdit.action).where(AdminAppEdit.target_user_id == user_id)))
        assert actions == ["reset_account_password", "reveal_account_password"]


def test_admin_pause_survives_manual_grant_until_explicit_resume() -> None:
    client, factory = setup()
    seed_credential(factory)
    with factory() as db:
        user = db.scalar(select(User).join(UserEmail).where(UserEmail.email_normalized == "member@example.test"))
        resource = Resource(code="strength", name="Силовые", status="active")
        db.add(resource)
        db.flush()
        db.add(UserAccess(user_id=user.id, resource_id=resource.id, source="paid_product_rule", granted_at=datetime.now(UTC)))
        db.commit()
        user_id = user.id
    assert client.post("/admin/api/login", json={"username": "admin@example.com", "password": "test-admin-password"}).status_code == 200
    assert client.post(f"/admin/api/users/{user_id}/accesses/strength/pause").json() == {"status": "paused"}
    with factory() as db:
        user = db.get(User, user_id)
        with pytest.raises(AppAccessError):
            require_user_resource(db, user, "strength", require_legal_acceptance=False)
    assert client.post(f"/admin/api/users/{user_id}/accesses", json={"resource_code": "strength"}).json() == {"status": "granted"}
    with factory() as db:
        require_user_resource(db, db.get(User, user_id), "strength", require_legal_acceptance=False)
    assert client.post(f"/admin/api/users/{user_id}/accesses/strength/pause").status_code == 200
    assert client.post(f"/admin/api/users/{user_id}/accesses/strength/resume").json() == {"status": "active"}
    with factory() as db:
        require_user_resource(db, db.get(User, user_id), "strength", require_legal_acceptance=False)
    assert client.delete(f"/admin/api/users/{user_id}/accesses/strength").json() == {"status": "revoked"}
    with factory() as db:
        with pytest.raises(AppAccessError):
            require_user_resource(db, db.get(User, user_id), "strength", require_legal_acceptance=False)


def test_payment_replay_keeps_pause_new_payment_restores_access_and_revoke_closes_all() -> None:
    from app.access_service import grant_resources
    from app.crm_service import revoke_manual_access

    _, factory = setup()
    with factory() as db:
        user = User(display_name="Покупатель", status="active")
        resource = Resource(code="strength", name="Силовые", status="active")
        db.add_all([user, resource])
        db.flush()
        old_payment = Payment(source="test", external_order_id="old", product_name_raw="Силовые", payment_status="paid")
        new_payment = Payment(source="test", external_order_id="new", product_name_raw="Силовые", payment_status="paid")
        db.add_all([old_payment, new_payment])
        db.flush()
        original = UserAccess(
            user_id=user.id,
            resource_id=resource.id,
            source_payment_id=old_payment.id,
            source="paid_product_rule",
            granted_at=datetime.now(UTC),
            paused_at=datetime.now(UTC),
        )
        db.add(original)
        db.flush()

        assert grant_resources(db, user, ["strength"], source="paid_product_rule", source_payment_id=old_payment.id) == []
        db.flush()
        assert len(list(db.scalars(select(UserAccess)))) == 1
        with pytest.raises(AppAccessError):
            require_user_resource(db, user, "strength", require_legal_acceptance=False)

        assert grant_resources(db, user, ["strength"], source="paid_product_rule", source_payment_id=new_payment.id) == ["strength"]
        db.flush()
        require_user_resource(db, user, "strength", require_legal_acceptance=False)
        assert revoke_manual_access(db, user.id, "strength", "test-admin") is True
        assert all(item.revoked_at is not None for item in db.scalars(select(UserAccess)))


def telegram_init_data(user_id: int, auth_date: int | None = None) -> str:
    values = {
        "auth_date": str(auth_date or int(datetime.now(UTC).timestamp())),
        "query_id": "test-query",
        "signature": "telegram-signature-field",
        "user": json.dumps({"id": user_id, "first_name": "Test"}, separators=(",", ":")),
    }
    check = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", b"telegram-test-token", hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def max_init_data(user_id: int, auth_date: int | None = None) -> str:
    values = {
        "auth_date": str(auth_date or int(datetime.now(UTC).timestamp())),
        "query_id": "max-test-query",
        "user": json.dumps({"id": user_id, "first_name": "Test"}, separators=(",", ":")),
    }
    check = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", b"max-test-token", hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def seed_telegram_strength_access(factory: sessionmaker[Session]) -> None:
    seed_credential(factory)
    with factory() as db:
        user = db.scalar(
            select(User).join(UserEmail).where(UserEmail.email_normalized == "member@example.test")
        )
        resource = Resource(code="strength", name="Strength", status="active")
        db.add(resource)
        db.flush()
        db.add_all(
            [
                UserAccess(
                    user_id=user.id,
                    resource_id=resource.id,
                    source="test",
                    granted_at=datetime.now(UTC),
                ),
                MessengerAccount(
                    user_id=user.id,
                    platform="telegram",
                    platform_user_id="123456",
                    source="test",
                    linked_at=datetime.now(UTC),
                ),
            ]
        )
        db.commit()


def test_password_hash_is_one_way_and_password_is_human_readable():
    password = generate_password()
    encoded = password_hash(password, "pepper")

    assert len(password) == 8
    assert password.isalnum()
    assert not set(password) & set("O0Il1")
    assert password not in encoded
    assert verify_password(password, encoded, "pepper") is True
    assert verify_password(password + "x", encoded, "pepper") is False
    assert verify_password(password, encoded, "another-pepper") is False


def test_login_sets_remembered_http_only_session_and_logout_revokes_it():
    client, factory = setup()
    seed_credential(factory)

    rejected = client.post(
        "/api/account-auth/login",
        json={"email": "member@example.test", "password": "wrong-password"},
    )
    assert rejected.status_code == 401

    accepted = client.post(
        "/api/account-auth/login",
        json={"email": "Member@Example.Test", "password": "Test-Password-9"},
    )
    assert accepted.status_code == 200
    cookie = accepted.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=lax" in cookie
    from http.cookies import SimpleCookie
    session_cookie = SimpleCookie(cookie)["edabalans_account_session"]
    assert session_cookie["path"] == "/"
    assert session_cookie["domain"] == ""
    assert client.get("/api/account-auth/session").json()["authenticated"] is True

    cross_account = client.get("/api/account?email=someone-else@example.test")
    assert cross_account.status_code == 403
    cross_account_write = client.post(
        "/api/access/registration-seen",
        json={"email": "someone-else@example.test"},
    )
    assert cross_account_write.status_code == 403
    own_account_write = client.post(
        "/api/access/registration-seen",
        json={"email": "member@example.test"},
    )
    assert own_account_write.status_code == 200
    assert client.get("/api/account-auth/account").status_code == 200

    assert client.post("/api/account-auth/logout").status_code == 200
    assert client.get("/api/account-auth/session").json()["authenticated"] is False


def test_telegram_miniapp_creates_same_native_session_only_for_linked_entitled_user(monkeypatch):
    client, factory = setup()
    seed_telegram_strength_access(factory)

    accepted = client.post(
        "/api/account-auth/telegram-miniapp",
        json={"init_data": telegram_init_data(123456), "app_code": "strength"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["email"] == "member@example.test"
    assert accepted.cookies.get("edabalans_account_session")
    assert client.get("/api/account-auth/session").json()["authenticated"] is True

    rejected = client.post(
        "/api/account-auth/telegram-miniapp",
        json={"init_data": telegram_init_data(999999), "app_code": "strength"},
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "Telegram не подключён к личному кабинету"

    tampered = telegram_init_data(123456).replace("123456", "654321")
    invalid = client.post(
        "/api/account-auth/telegram-miniapp",
        json={"init_data": tampered, "app_code": "strength"},
    )
    assert invalid.status_code == 401

    now = int(datetime.now(UTC).timestamp())
    with monkeypatch.context() as clock:
        clock.setattr("app.account_auth_routes.time.time", lambda: now)
        expired = client.post(
            "/api/account-auth/telegram-miniapp",
            json={"init_data": telegram_init_data(123456, now - 901), "app_code": "strength"},
        )
        assert expired.status_code == 401

        future = client.post(
            "/api/account-auth/telegram-miniapp",
            json={"init_data": telegram_init_data(123456, now + 31), "app_code": "strength"},
        )
        assert future.status_code == 401
    app.dependency_overrides.clear()


def test_max_miniapp_creates_same_native_session_only_for_linked_entitled_user():
    client, factory = setup()
    seed_credential(factory)
    with factory() as db:
        user = db.scalar(
            select(User).join(UserEmail).where(UserEmail.email_normalized == "member@example.test")
        )
        resource = Resource(code="dqs", name="DQS", status="active")
        db.add(resource)
        db.flush()
        db.add_all([
            UserAccess(
                user_id=user.id,
                resource_id=resource.id,
                source="test",
                granted_at=datetime.now(UTC),
            ),
            MessengerAccount(
                user_id=user.id,
                platform="max",
                platform_user_id="654321",
                source="test",
                linked_at=datetime.now(UTC),
            ),
        ])
        db.commit()

    accepted = client.post(
        "/api/account-auth/max-miniapp",
        json={"init_data": max_init_data(654321), "app_code": "dqs"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["email"] == "member@example.test"
    assert accepted.cookies.get("edabalans_account_session")

    account = client.post(
        "/api/account-auth/max-miniapp",
        json={"init_data": max_init_data(654321), "app_code": "account"},
    )
    assert account.status_code == 200
    assert account.json()["app_code"] == "account"

    rejected = client.post(
        "/api/account-auth/max-miniapp",
        json={"init_data": max_init_data(999999), "app_code": "dqs"},
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "MAX не подключён к личному кабинету"

    duplicated = max_init_data(654321) + "&hash=second"
    invalid = client.post(
        "/api/account-auth/max-miniapp",
        json={"init_data": duplicated, "app_code": "dqs"},
    )
    assert invalid.status_code == 401
    app.dependency_overrides.clear()


def test_historical_messenger_identity_cannot_create_miniapp_session():
    client, factory = setup()
    seed_telegram_strength_access(factory)
    with factory() as db:
        account = db.scalar(select(MessengerAccount))
        account.is_deliverable = False
        db.commit()

    rejected = client.post(
        "/api/account-auth/telegram-miniapp",
        json={"init_data": telegram_init_data(123456), "app_code": "strength"},
    )

    assert rejected.status_code == 403
    app.dependency_overrides.clear()


def test_native_user_can_accept_current_legal_documents_after_login():
    client, factory = setup()
    seed_credential(factory)

    login = client.post(
        "/api/account-auth/login",
        json={"email": "member@example.test", "password": "Test-Password-9"},
    )
    assert login.status_code == 200

    accepted = client.post(
        "/api/account-auth/legal-acceptances",
        json={
            "document_codes": [
                "educational_disclaimer",
                "personal_data_consent",
            ]
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["legal"]["required"] is False
    with factory() as db:
        assert len(list(db.scalars(select(UserLegalAcceptance)))) == 2
    app.dependency_overrides.clear()


def test_paid_payment_creates_one_idempotent_direct_credential_email(monkeypatch):
    fixed_now = datetime(2026, 9, 17, 12, tzinfo=UTC)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_now if tz else fixed_now.replace(tzinfo=None)

    monkeypatch.setattr(onboarding_service, "datetime", FrozenDatetime)
    _, factory = setup()
    with factory() as db:
        user = User(display_name="Клиент", status="active")
        db.add(user)
        db.flush()
        db.add(
            UserEmail(
                user_id=user.id,
                email_original="member@example.test",
                email_normalized="member@example.test",
                is_primary=True,
                source="test",
            )
        )
        payment = Payment(
            user_id=user.id,
            source="test",
            external_order_id="order-1",
            product_name_raw="Мастер-класс",
            payment_status="paid",
            paid_at=datetime.now(UTC),
        )
        db.add(payment)
        db.flush()

        first = ensure_paid_account_onboarding(db, payment, settings())
        second = ensure_paid_account_onboarding(db, payment, settings())
        db.commit()

        assert first.id == second.id
        expected_expiry = fixed_now + timedelta(days=10)
        assert first.expires_at == expected_expiry
        tokens = list(db.scalars(select(MessengerLinkToken).where(
            MessengerLinkToken.account_onboarding_id == first.id
        )))
        assert tokens == []
        credential = db.get(AccountCredential, user.id)
        assert credential is not None
        assert credential.issued_via == "purchase_email"
        raw_password = decrypt_password(credential.password_ciphertext, settings().app_auth_secret)
        assert verify_password(raw_password, credential.password_hash, settings().app_auth_secret)
        # Repeated payment processing must not extend the durable email job.
        old_expiry = fixed_now + timedelta(hours=24)
        first.expires_at = old_expiry
        db.commit()
        reused = ensure_paid_account_onboarding(db, payment, settings())
        assert reused.id == first.id
        assert reused.expires_at == old_expiry
        assert db.scalar(select(AccountOnboarding).where(AccountOnboarding.payment_id == payment.id))
    app.dependency_overrides.clear()


def test_email_registration_creates_no_access_user_and_one_reusable_onboarding(monkeypatch):
    fixed_now = datetime(2026, 9, 17, 12, tzinfo=UTC)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_now if tz else fixed_now.replace(tzinfo=None)

    monkeypatch.setattr(onboarding_service, "datetime", FrozenDatetime)
    client, factory = setup()

    response = client.post(
        "/api/account-auth/register",
        json={"data_consent": True, "email": "New.Member@Example.Test"},
    )

    assert response.status_code == 200
    assert "Проверьте почту" in response.json()["message"]
    repeated = client.post(
        "/api/account-auth/register",
        json={"data_consent": True, "email": "new.member@example.test"},
    )
    assert repeated.status_code == 200
    with factory() as db:
        user = db.scalar(
            select(User)
            .join(UserEmail, UserEmail.user_id == User.id)
            .where(UserEmail.email_normalized == "new.member@example.test")
        )
        assert user is not None
        assert user.access_review_status == "not_required"
        assert db.get(AccountCredential, user.id) is None
        assert db.scalar(select(Payment.id).where(Payment.user_id == user.id)) is None
        assert db.scalar(select(UserAccess.id).where(UserAccess.user_id == user.id)) is None
        onboarding = db.scalar(select(AccountOnboarding).where(AccountOnboarding.user_id == user.id))
        assert onboarding is not None
        assert onboarding.payment_id is None
        onboardings = list(
            db.scalars(
                select(AccountOnboarding).where(AccountOnboarding.user_id == user.id)
            )
        )
        assert len(onboardings) == 1
        consents = list(db.scalars(select(UserLegalAcceptance).where(UserLegalAcceptance.user_id == user.id)))
        assert len(consents) == 1
        assert consents[0].document_code == "personal_data_consent"
        from app.legal_service import current_legal_versions
        assert consents[0].document_version == current_legal_versions()["personal_data_consent"]
        assert consents[0].source == "registration"
        links = onboarding_links(onboarding, settings())
        assert links["telegram"].startswith("https://t.me/test_tg_bot?start=M")
        tokens = {
            row.platform: row
            for row in db.scalars(
                select(MessengerLinkToken).where(
                    MessengerLinkToken.account_onboarding_id == onboarding.id
                )
            )
        }
        assert set(tokens) == {"telegram", "max"}
        assert onboarding.expires_at.replace(tzinfo=UTC) == fixed_now + timedelta(days=10)
        assert all(token.expires_at == onboarding.expires_at for token in tokens.values())
        for platform, link in links.items():
            raw_token = parse_qs(urlparse(link).query)["start"][0]
            assert tokens[platform].token_hash == token_hash(raw_token)
    app.dependency_overrides.clear()


def test_registration_limits_valid_requests_per_ip():
    client, _ = setup()
    for number in range(5):
        response = client.post(
            "/api/account-auth/register",
            json={"data_consent": True, "email": f"member-{number}@example.test"},
        )
        assert response.status_code == 200
    blocked = client.post(
        "/api/account-auth/register",
        json={"data_consent": True, "email": "member-6@example.test"},
    )
    assert blocked.status_code == 429
    app.dependency_overrides.clear()


def test_free_onboarding_worker_sends_the_generated_messenger_links(monkeypatch):
    _, factory = setup()
    with factory() as db:
        onboarding = ensure_free_account_onboarding(
            db, "new.member@example.test", settings()
        )
        assert onboarding is not None
        expected_links = onboarding_links(onboarding, settings())
        db.commit()

    delivered = []
    monkeypatch.setattr(onboarding_service, "SessionLocal", factory)
    monkeypatch.setattr(
        onboarding_service,
        "_send_message",
        lambda message, _settings: delivered.append(message),
    )

    assert onboarding_service.process_due_account_email(settings()) is True
    assert len(delivered) == 1
    plain = delivered[0].get_body(preferencelist=("plain",)).get_content()
    assert expected_links["telegram"] in plain
    assert expected_links["max"] in plain
    assert "Регистрация почти готова" in plain
    with factory() as db:
        row = db.get(AccountOnboarding, onboarding.id)
        assert row is not None
        assert row.email_status == "sent"
    app.dependency_overrides.clear()


def test_paid_onboarding_worker_sends_the_generated_password(monkeypatch):
    _, factory = setup()
    with factory() as db:
        user = User(display_name="Покупатель")
        db.add(user)
        db.flush()
        db.add(UserEmail(
            user_id=user.id,
            email_original="buyer@example.test",
            email_normalized="buyer@example.test",
            is_primary=True,
            source="test",
        ))
        payment = Payment(
            user_id=user.id,
            source="robokassa",
            external_order_id="paid-email-worker",
            product_name_raw="Мастер-класс",
            payment_status="paid",
            paid_at=datetime.now(UTC),
        )
        db.add(payment)
        db.flush()
        onboarding = ensure_paid_account_onboarding(db, payment, settings())
        credential = db.get(AccountCredential, user.id)
        expected_password = decrypt_password(
            credential.password_ciphertext, settings().app_auth_secret
        )
        db.commit()

    delivered = []
    monkeypatch.setattr(onboarding_service, "SessionLocal", factory)
    monkeypatch.setattr(
        onboarding_service,
        "_send_message",
        lambda message, _settings: delivered.append(message),
    )

    assert onboarding_service.process_due_account_email(settings()) is True
    assert len(delivered) == 1
    plain = delivered[0].get_body(preferencelist=("plain",)).get_content()
    assert "Логин: buyer@example.test" in plain
    assert f"Пароль: {expected_password}" in plain
    assert "Личный кабинет:" in plain
    assert "Telegram:" not in plain.split("Доступ в личный кабинет готов.", 1)[-1].split(
        "Если что-то не получилось", 1
    )[0]
    with factory() as db:
        row = db.get(AccountOnboarding, onboarding.id)
        assert row.email_status == "sent"
    app.dependency_overrides.clear()


def test_account_portal_exposes_the_registration_entry():
    client, _ = setup()

    response = client.get("/lk?mode=register")

    assert response.status_code == 200
    assert 'href="/lk?mode=register"' in response.text
    assert "function register()" in response.text
    assert "/api/account-auth/register" in response.text
    assert "Электронная почта" in response.text
    app.dependency_overrides.clear()


def test_empty_account_routes_masterclass_to_the_common_purchase_view():
    account_app = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "apps" / "account.html"
    ).read_text(encoding="utf-8")

    assert 'data-public-masterclass="true"' in account_app
    assert "public_masterclass_tariffs" in account_app
    assert "mount.setAttribute('data-edabalans-app','masterclass-offers')" in account_app
    assert "data-edabalans-public-masterclass" in account_app
    assert "publicMasterclassTariffs" not in account_app
    masterclass_script = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "masterclass.js"
    ).read_text(encoding="utf-8")
    assert "function publicTariffs" in masterclass_script
    assert "ctx.publicMasterclass?publicTariffs:offers" in masterclass_script
    assert "api('/api/pricing/site')" in masterclass_script
    assert "/assets/homepage-tariff-cards.html" in masterclass_script
    assert "Перейти на главную" in masterclass_script
    assert "tariff.descriptor" not in masterclass_script
    embed_script = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "embed.js"
    ).read_text(encoding="utf-8")
    assert "data-edabalans-public-masterclass" in embed_script
    assert "publicMasterclass: publicMasterclass" in embed_script


def test_empty_account_any_closed_product_opens_public_masterclass_tariffs():
    definitions = [
            {
                "account_code": "masterclass",
                "code": "MASTERCLASS",
                "name": "Мастер-класс",
                "description": "Описание",
                "resource": "ACCESS_MASTERCLASS",
                "status": "active",
                "ready": True,
                "app": "masterclass-course",
            },
            {
                "account_code": "recipes",
                "code": "RECIPES",
                "name": "Рецепты",
                "description": "Описание",
                "resource": "ACCESS_RECIPES",
                "status": "active",
                "ready": True,
                "app": "recipes",
            },
    ]
    courses = account_courses(definitions, set(), False)

    masterclass = next(item for item in courses if item["code"] == "masterclass")
    recipes = next(item for item in courses if item["code"] == "recipes")
    assert masterclass["owned"] is False
    assert masterclass["purchase_mode"] == "public_masterclass_tariffs"
    assert recipes["purchase_mode"] == "public_masterclass_tariffs"

    owned_masterclass = account_courses(definitions, {"ACCESS_MASTERCLASS"}, False)
    recipes_after_masterclass = next(
        item for item in owned_masterclass if item["code"] == "recipes"
    )
    assert recipes_after_masterclass["purchase_mode"] is None


def test_account_registration_migration_makes_payment_optional():
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "20260906_0037_account_registration.py"
    ).read_text(encoding="utf-8")

    assert 'revision = "20260906_0037"' in migration
    assert 'down_revision = "20260905_0036"' in migration
    assert "ALTER TABLE account_onboardings ALTER COLUMN payment_id DROP NOT NULL" in migration


def test_free_onboarding_does_not_restart_after_paid_credential_was_issued():
    _, factory = setup()
    with factory() as db:
        user = User(status="active")
        db.add(user)
        db.flush()
        db.add(
            UserEmail(
                user_id=user.id,
                email_original="member@example.test",
                email_normalized="member@example.test",
                is_primary=True,
                source="test",
            )
        )
        payment = Payment(
            user_id=user.id,
            source="test",
            external_order_id="order-2",
            product_name_raw="Мастер-класс",
            payment_status="paid",
            paid_at=datetime.now(UTC),
        )
        db.add(payment)
        db.flush()
        paid = ensure_paid_account_onboarding(db, payment, settings())
        assert paid is not None
        assert ensure_free_account_onboarding(db, "member@example.test", settings()) is None
    app.dependency_overrides.clear()


def test_account_access_email_contains_claim_links_but_not_a_password():
    message = account_access_email(
        email="member@example.test",
        links={
            "telegram": "https://t.me/test_tg_bot?start=Mtelegram",
            "max": "https://max.ru/test_max_bot?start=Mmax",
        },
        expires_at=datetime(2026, 9, 27, 12, tzinfo=UTC),
        settings=Settings(
            database_url="sqlite+pysqlite:///:memory:",
            app_auth_secret="test-account-secret",
            smtp_from_email="cabinet@example.test",
            smtp_reply_to="owner@example.test",
        ),
        payment_completed=True,
    )

    plain = message.get_body(preferencelist=("plain",)).get_content()
    html = message.get_body(preferencelist=("html",)).get_content()
    assert "https://t.me/test_tg_bot?start=Mtelegram" in plain
    assert "https://max.ru/test_max_bot?start=Mmax" in plain
    assert "Пароль:" not in plain
    assert "Mtelegram" in html and "Mmax" in html
    assert message["From"] == "Сергей Воронцов <cabinet@example.test>"
    assert "Оплата прошла успешно." in plain
    assert "Ссылки действуют до 27.09.2026 15:00 (мск)." in plain
    assert "Ссылки действуют до 27.09.2026 15:00 (мск)." in html
    assert "Это техническое письмо, я не увижу ответ." in plain
    assert "Напишите Сергею" not in plain
    assert "<h1" not in html
    assert 'role="presentation"' in html


def test_paid_account_email_contains_direct_credentials_and_escapes_html():
    message = account_access_email(
        email="member+tag@example.test",
        links={},
        expires_at=datetime(2026, 9, 27, 12, tzinfo=UTC),
        settings=Settings(
            database_url="sqlite+pysqlite:///:memory:",
            app_auth_secret="test-account-secret",
            smtp_from_email="cabinet@example.test",
            account_public_url="https://edabalans.ru/lk?next=<unsafe>",
        ),
        payment_completed=True,
        password="direct-password",
    )
    plain = message.get_body(preferencelist=("plain",)).get_content()
    html_body = message.get_body(preferencelist=("html",)).get_content()
    assert "Логин: member+tag@example.test" in plain
    assert "Пароль: direct-password" in plain
    assert "https://t.me/test_tg_bot?start=" not in plain
    assert "direct-password" in html_body
    assert "<unsafe>" not in html_body
    assert "%3Cunsafe%3E" not in html_body
    assert "&lt;unsafe&gt;" in html_body


def test_legacy_queued_email_uses_stored_deadline_not_new_ttl():
    for expiry in (
        datetime(2026, 9, 18, 12, tzinfo=UTC),
        datetime(2026, 9, 18, 12),
    ):
        message = account_access_email(
            email="member@example.test",
            links={"telegram": "https://t.me/test_tg_bot?start=Mlegacy", "max": ""},
            expires_at=expiry,
            settings=settings(),
            payment_completed=True,
        )
        for content_type in ("plain", "html"):
            content = message.get_body(preferencelist=(content_type,)).get_content()
            assert "Ссылки действуют до 18.09.2026 15:00 (мск)." in content
            assert "10 дней" not in content


def test_registration_email_does_not_claim_a_payment_or_product_access():
    message = account_access_email(
        email="member@example.test",
        links={"telegram": "https://t.me/test_tg_bot?start=Mtelegram", "max": ""},
        expires_at=datetime.now(UTC),
        settings=Settings(
            database_url="sqlite+pysqlite:///:memory:",
            app_auth_secret="test-account-secret",
            smtp_from_email="cabinet@example.test",
        ),
        payment_completed=False,
    )
    plain = message.get_body(preferencelist=("plain",)).get_content()
    assert "Регистрация почти готова" in plain
    assert "Оплата прошла" not in plain


def test_enabled_onboarding_requires_complete_delivery_configuration():
    incomplete = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_auth_secret="test-account-secret",
        account_onboarding_enabled=True,
    )
    error = account_onboarding_configuration_error(incomplete)

    assert error is not None
    assert "SMTP_HOST" in error
    assert "SMTP_PASSWORD" in error

    complete = settings().model_copy(
        update={
            "account_email_worker_enabled": True,
            "smtp_host": "smtp.example.test",
            "smtp_username": "smtp-user",
            "smtp_password": "smtp-secret",
            "smtp_from_email": "cabinet@example.test",
        }
    )
    assert account_onboarding_configuration_error(complete) is None
