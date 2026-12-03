"""Service checkout prices and existing-client association at the HTTP boundary."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.main import app
from app.models import AccountCredential, OfferCheckout, Payment, User, UserAccess, UserEmail
from test_robokassa_payments import make_client, signed_result


def payment_body(**changes):
    return {"payer_name": "Клиент", "email": "CLIENT@example.test", "accept_offer": True,
            "data_consent": True, **changes}


HEADERS = {"Origin": "https://app.edabalans.ru"}


@pytest.mark.parametrize("amount", [5900, 7900, 9800])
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
    {"payer_name": "   "}, {"email": "invalid"},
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
