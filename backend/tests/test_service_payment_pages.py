"""Service checkout prices and existing-client association at the HTTP boundary."""
from decimal import Decimal
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.main import app
from app.models import AccountCredential, AccountSession, OfferCheckout, Payment, User, UserAccess, UserEmail, RecurringSubscription, PriceEntry
from test_robokassa_payments import make_client, signed_result, seed_subscription_catalog, token_hash, COOKIE_NAME


def payment_body(**changes):
    return {"email": "CLIENT@example.test", "accept_offer": True,
            "data_consent": True, **changes}


HEADERS = {"Origin": "https://app.edabalans.ru"}


def authenticate(client, factory, user_id):
    with factory() as db:
        db.add(AccountSession(user_id=user_id, token_hash=token_hash("resume-session"),
                              password_version=1, expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                              last_seen_at=datetime.now(timezone.utc)))
        db.commit()
    client.cookies.set(COOKIE_NAME, "resume-session")


@pytest.mark.parametrize("actor", ["owner", "guest", "other"])
def test_pending_invoice_can_only_be_resumed_by_its_signed_in_owner(actor):
    client, factory, _ = make_client(test_mode=False)
    try:
        user_id = seed_subscription_catalog(factory)
        body = {"email": "member@example.test", "accept_terms": True, "accept_offer": True, "data_consent": True}
        first = client.post("/api/payments/robokassa/subscription/checkout", headers=HEADERS, json=body)
        assert first.status_code == 200
        if actor == "other":
            with factory() as db:
                other = User(display_name="Другой клиент")
                db.add(other)
                db.flush()
                user_id = other.id
                db.add(AccountCredential(user_id=other.id, password_hash="unused", password_version=1, issued_via="test"))
                db.commit()
        if actor != "guest":
            authenticate(client, factory, user_id)
        repeated = client.post("/api/payments/robokassa/subscription/checkout", headers=HEADERS, json=body)
        if actor == "owner":
            assert repeated.status_code == 200, repeated.text
            assert repeated.json()["invoice_id"] == first.json()["invoice_id"]
            assert repeated.json()["payment_form"] == first.json()["payment_form"]
            mine = client.get("/api/payments/robokassa/subscription/mine").json()["subscription"]
            assert mine["payment_expires_at"] and not mine["payment_expired"]
        else:
            assert repeated.status_code == 422
            assert "payment_form" not in repeated.json()
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 1
            assert db.scalar(select(func.count(RecurringSubscription.id))) == 1
    finally:
        app.dependency_overrides.clear()


def test_expired_pending_checkout_can_be_replaced_at_the_current_price():
    client, factory, _ = make_client(test_mode=False)
    try:
        user_id = seed_subscription_catalog(factory)
        body = {"email": "member@example.test", "accept_terms": True, "accept_offer": True, "data_consent": True}
        first = client.post("/api/payments/robokassa/subscription/checkout", headers=HEADERS, json=body).json()
        authenticate(client, factory, user_id)
        with factory() as db:
            db.scalar(select(OfferCheckout)).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.scalar(select(PriceEntry).where(PriceEntry.code == "subscription.coaching.monthly")).sale_amount = Decimal("9700")
            db.commit()
        mine = client.get("/api/payments/robokassa/subscription/mine").json()["subscription"]
        assert mine["payment_expired"] is True
        new = client.post("/api/payments/robokassa/subscription/checkout", headers=HEADERS, json=body)
        assert new.status_code == 200, new.text
        assert new.json()["invoice_id"] != first["invoice_id"]
        assert new.json()["amount"] == 9700
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 2
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("amount", [5900, 7990, 9800])
def test_fixed_page_and_invoice_take_the_price_from_the_server(amount):
    client, factory, key = make_client(test_mode=False)
    try:
        page = client.get(f"/payment_{amount}", follow_redirects=False)
        assert page.status_code == 200
        assert f'{amount:,}'.replace(',', ' ') + ' ₽' in page.text
        assert 'name="amount"' not in page.text
        result = client.post("/api/payments/robokassa/fixed-checkout", headers=HEADERS,
                             json=payment_body(payment_page=f"payment_{amount}", amount=1))
        assert result.status_code == 200, result.text
        invoice = result.json()
        assert invoice["amount"] == amount
        assert invoice["payment_form"]["fields"]["OutSum"] == f"{amount}.00"
        assert "Recurring" not in invoice["payment_form"]["fields"]
        callback = client.post("/integrations/robokassa/result2",
                               content=signed_result(key, invoice["invoice_id"], f"{amount}.00"))
        assert callback.status_code == 200, callback.text
        with factory() as db:
            assert db.scalar(select(Payment)).amount == Decimal(amount)
            assert db.scalar(select(Payment)).payment_status == "paid"
            assert db.scalar(select(func.count(User.id))) == 0
            assert db.scalar(select(func.count(UserAccess.id))) == 0
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("change", [
    {"payment_page": "payment_1"}, {"accept_offer": False}, {"data_consent": False},
    {"email": "invalid"},
])
def test_fixed_checkout_rejects_invalid_requests_without_an_invoice(change):
    client, factory, _ = make_client()
    try:
        result = client.post("/api/payments/robokassa/fixed-checkout", headers=HEADERS,
                             json=payment_body(**({"payment_page": "payment_5900"} | change)))
        assert result.status_code == 422
        with factory() as db:
            assert db.scalar(select(func.count(Payment.id))) == 0
    finally:
        app.dependency_overrides.clear()


def test_repeated_confirmation_repairs_a_previously_unlinked_paid_service():
    client, factory, key = make_client(test_mode=False)
    try:
        result = client.post("/api/payments/robokassa/manual-checkout", headers=HEADERS,
                             json=payment_body(amount=5900))
        assert result.status_code == 200
        notification = signed_result(key, result.json()["invoice_id"], "5900.00")
        assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
        with factory() as db:
            assert db.scalar(select(Payment)).user_id is None
            user = User(display_name="Клиент")
            db.add(user)
            db.flush()
            user_id = user.id
            db.add(UserEmail(user_id=user.id, email_original="client@example.test",
                             email_normalized="client@example.test", source="crm"))
            db.commit()
        assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
        with factory() as db:
            assert db.scalar(select(Payment)).user_id == user_id
            assert db.scalar(select(OfferCheckout)).user_id == user_id
            assert db.scalar(select(func.count(Payment.id))) == 1
            assert db.scalar(select(func.count(UserAccess.id))) == 0
            assert db.scalar(select(func.count(AccountCredential.user_id))) == 0
    finally:
        app.dependency_overrides.clear()


def test_free_aliases_render_identical_inline_forms_without_redirects():
    client, _, _ = make_client()
    try:
        pages = [client.get(path, follow_redirects=False) for path in ("/pay", "/payment", "/payment_all")]
        assert all(page.status_code == 200 for page in pages)
        assert len({page.text for page in pages}) == 1
        assert 'name="amount"' in pages[0].text
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("test_mode", [False, True])
@pytest.mark.parametrize("fixed", [False, True])
def test_confirmed_service_payment_binds_existing_email_without_access(test_mode, fixed):
    client, factory, key = make_client(test_mode=test_mode)
    try:
        with factory() as db:
            user = User(display_name="Клиент")
            db.add(user)
            db.flush()
            user_id = user.id
            db.add(UserEmail(user_id=user.id, email_original="client@example.test",
                             email_normalized="client@example.test", source="crm"))
            db.commit()
        endpoint = "fixed-checkout" if fixed else "manual-checkout"
        price = {"payment_page": "payment_5900"} if fixed else {"amount": 5900}
        result = client.post(f"/api/payments/robokassa/{endpoint}", headers=HEADERS,
                             json=payment_body(**price))
        assert result.status_code == 200, result.text
        with factory() as db:
            assert db.scalar(select(Payment)).user_id is None
        notification = signed_result(key, result.json()["invoice_id"], "5900.00")
        for _ in range(2):
            assert client.post("/integrations/robokassa/result2", content=notification).status_code == 200
        with factory() as db:
            expected = None if test_mode else user_id
            assert db.scalar(select(Payment)).user_id == expected
            assert db.scalar(select(OfferCheckout)).user_id == expected
            assert db.scalar(select(func.count(User.id))) == 1
            assert db.scalar(select(func.count(Payment.id))) == 1
            assert db.scalar(select(func.count(UserAccess.id))) == 0
            assert db.scalar(select(func.count(AccountCredential.user_id))) == 0
    finally:
        app.dependency_overrides.clear()


def test_old_7900_link_redirects_and_legacy_checkout_uses_the_current_7990_amount():
    client, factory, _ = make_client(test_mode=False)
    try:
        response = client.get("/payment_7900", follow_redirects=False)
        assert response.status_code == 308
        assert response.headers["location"] == "/payment_7990"
        page = client.get("/payment_7900")
        assert page.status_code == 200 and "7 990 ₽" in page.text
        invoice = client.post("/api/payments/robokassa/fixed-checkout", headers=HEADERS,
                              json=payment_body(payment_page="payment_7900", amount=7900))
        assert invoice.status_code == 200, invoice.text
        assert invoice.json()["amount"] == 7990
        assert invoice.json()["payment_form"]["fields"]["OutSum"] == "7990.00"
        with factory() as db:
            assert db.scalar(select(Payment)).amount == Decimal("7990")
    finally:
        app.dependency_overrides.clear()
