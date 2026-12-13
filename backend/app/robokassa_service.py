from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from urllib.parse import quote_plus
import uuid
from zoneinfo import ZoneInfo

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.exceptions import InvalidSignature
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.consultation_capacity import available_consultations, confirm_consultation
from app.intensive_web_access import (
    OFFER_CODE,
    OFFER_DISCOUNT,
    checkout_source_context_row,
    offer_for_user,
)
from app.models import (
    UserEmail,
    OfferCheckout,
    Payment,
    PersonalAccessLink,
    PriceEntry,
    PricingVersion,
    Product,
    TelegramTrackingEvent,
    User,
)
from app.pricing_service import amount_value, course_support_amount, group_start_at, pricing_entry_map, site_tariff_amount
from app.product_catalog_service import tariff_public
from app.tilda_service import (
    TildaPayloadError,
    bind_user_contacts,
    find_or_create_user,
    grant_payment_access,
    record_paid_tracking_event,
    validate_user_email_binding,
)
from app.legal_service import record_data_consent
from app.account_onboarding_service import (
    ensure_paid_account_onboarding,
    issue_initial_direct_password,
)
from app.owner_payment_notification_service import enqueue_paid_payment_notification


SOURCE = "robokassa"
SUCCESS_KIND_PUBLIC_MASTERCLASS = "public_masterclass"
SUCCESS_KIND_MEMBER_OFFER = "member_offer"
SUCCESS_KIND_MANUAL_SERVICE = "manual_service"
LIVE_PROBE_CHECKOUT_KIND = "robokassa_live_probe"
LIVE_PROBE_OFFER_CODE = "robokassa.live.probe"
LIVE_PROBE_TITLE = "Техническая проверка прямой оплаты"
LIVE_PROBE_AMOUNT = Decimal("10.00")
MANUAL_SERVICE_CHECKOUT_KIND = "manual_service"
MANUAL_SERVICE_OFFER_CODE = "manual.payment"
MANUAL_SERVICE_TITLE = "Свободная оплата"
PERSONAL_ACCESS_CHECKOUT_KIND = "personal_access"
MOSCOW = ZoneInfo("Europe/Moscow")
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
HASH_ALGORITHMS = {"md5", "sha1", "sha256", "sha384", "sha512"}
ACQUISITION_EVENT_TYPES = ("start_first", "start_repeat", "start_maintenance")
ACQUISITION_QUERY_KEYS = (
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "yclid",
    "alias",
)


class RobokassaError(ValueError):
    pass


def normalize_checkout_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 320 or not EMAIL_PATTERN.fullmatch(email):
        raise RobokassaError("Укажите корректный email")
    return email


def _encoded(value: str) -> str:
    return quote_plus(value, safe="")


def _amount_text(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def _invoice_id(payment_id: uuid.UUID) -> int:
    return (payment_id.int & ((1 << 63) - 1)) or 1


def _unknown_source_snapshot() -> dict[str, str]:
    return {"status": "unknown"}


def _stored_acquisition_snapshot(
    db: Session, user_id: uuid.UUID
) -> dict[str, object] | None:
    """Copy only previously persisted acquisition facts, never checkout query data."""
    event = db.scalar(
        select(TelegramTrackingEvent)
        .where(
            TelegramTrackingEvent.user_id == user_id,
            TelegramTrackingEvent.event_type.in_(ACQUISITION_EVENT_TYPES),
        )
        .order_by(TelegramTrackingEvent.occurred_at.asc())
    )
    if event is None:
        return None
    metadata = event.metadata_json if isinstance(event.metadata_json, dict) else {}
    raw_query = metadata.get("raw_query")
    safe_query = {
        key: str(raw_query[key]).strip()
        for key in ACQUISITION_QUERY_KEYS
        if isinstance(raw_query, dict) and raw_query.get(key) is not None
        and str(raw_query[key]).strip()
    }
    snapshot: dict[str, object] = {
        "event_type": event.event_type,
        "raw_query": safe_query,
    }
    if event.tracking_link_id:
        snapshot["tracking_link_id"] = event.tracking_link_id
    if metadata.get("journey_id"):
        snapshot["journey_id"] = str(metadata["journey_id"])
    return snapshot


def trusted_source_snapshot(
    db: Session, settings: Settings, source_context: str | None
) -> dict[str, object] | None:
    """Validate a personal-link context without turning it into buyer identity.

    The source belongs to the link, including when it is forwarded. The
    confirmation path resolves the purchaser from the payment email separately.
    """
    if not source_context:
        return None
    token_row = checkout_source_context_row(db, settings.app_auth_secret, source_context)
    if token_row is None:
        return _unknown_source_snapshot()
    source_user = db.get(User, token_row.user_id)
    if source_user is None:
        return _unknown_source_snapshot()
    return {
        "status": "verified",
        "original_acquisition": _stored_acquisition_snapshot(db, source_user.id),
        # The source token proves the personal-link route and its messenger
        # platform, but has no mailing identifier. Do not invent one.
        "current_mailing_touch": {
            "kind": "personal_masterclass_link",
            "platform": token_row.platform,
        },
    }


def _is_initial_direct_product_payment(
    checkout: OfferCheckout | None, payment: Payment
) -> bool:
    return (
        checkout is not None
        and checkout.checkout_kind == "public_site_robokassa"
        and not bool((payment.raw_payload or {}).get("account_purchase"))
    )


def _record_initial_direct_payment(
    db: Session,
    payment: Payment,
    checkout: OfferCheckout | None,
    occurred_at: datetime,
) -> None:
    if not _is_initial_direct_product_payment(checkout, payment):
        return
    metadata = payment.raw_payload or {}
    source_snapshot = metadata.get("trusted_source_snapshot")
    record_paid_tracking_event(
        db,
        payment,
        None,
        occurred_at,
        trusted_source_snapshot=source_snapshot if isinstance(source_snapshot, dict) else None,
        allow_messenger_fallback=False,
    )


def _require_checkout_settings(settings: Settings) -> tuple[str, str]:
    if not settings.robokassa_checkout_enabled:
        raise RobokassaError("Прямая тестовая оплата пока выключена")
    merchant = settings.robokassa_merchant_login.strip()
    password = (
        settings.robokassa_test_password_1
        if settings.robokassa_test_mode
        else settings.robokassa_password_1
    )
    algorithm = settings.robokassa_hash_algorithm.strip().lower()
    if not merchant or not password:
        raise RobokassaError("Не заполнены реквизиты магазина Robokassa")
    if algorithm not in HASH_ALGORITHMS:
        raise RobokassaError("Не поддерживается алгоритм подписи Robokassa")
    if not settings.robokassa_receipt_tax.strip():
        raise RobokassaError("Не заполнена ставка налога для чека Robokassa")
    _result_public_key(settings)
    return merchant, password


def _result_public_key(settings: Settings) -> rsa.RSAPublicKey:
    try:
        certificate_bytes = base64.b64decode(
            settings.robokassa_jws_certificate_base64, validate=True
        )
        if certificate_bytes.lstrip().startswith(b"-----BEGIN CERTIFICATE-----"):
            certificate = x509.load_pem_x509_certificate(certificate_bytes)
        else:
            certificate = x509.load_der_x509_certificate(certificate_bytes)
    except (ValueError, TypeError) as exc:
        raise RobokassaError("Не настроен сертификат ResultUrl2") from exc
    public_key = certificate.public_key()
    if not isinstance(public_key, rsa.RSAPublicKey):
        raise RobokassaError("Сертификат ResultUrl2 не содержит RSA-ключ")
    return public_key


def _receipt(settings: Settings, title: str, amount: Decimal) -> str:
    item = {
        "name": title[:128],
        "quantity": 1,
        "sum": amount_value(amount),
        "tax": settings.robokassa_receipt_tax.strip(),
        "payment_method": settings.robokassa_receipt_payment_method.strip(),
        "payment_object": settings.robokassa_receipt_payment_object.strip(),
    }
    receipt: dict[str, object] = {"items": [item]}
    if settings.robokassa_receipt_sno.strip():
        receipt["sno"] = settings.robokassa_receipt_sno.strip()
    return json.dumps(receipt, ensure_ascii=False, separators=(",", ":"))


def _payment_fields(
    settings: Settings,
    payment: Payment,
    title: str,
    email: str,
    expires_at: datetime,
) -> dict[str, str]:
    merchant, password = _require_checkout_settings(settings)
    if payment.amount is None or payment.external_order_id is None:
        raise RobokassaError("Заказ Robokassa сформирован не полностью")
    receipt = _encoded(_receipt(settings, title, payment.amount))
    values = [
        merchant,
        _amount_text(payment.amount),
        payment.external_order_id,
        receipt,
        settings.robokassa_result_url_2,
        settings.robokassa_success_url_2,
        "GET",
        settings.robokassa_fail_url_2,
        "GET",
        password,
    ]
    signature = hashlib.new(
        settings.robokassa_hash_algorithm.strip().lower(), ":".join(values).encode("utf-8")
    ).hexdigest()
    return {
        "MerchantLogin": merchant,
        "OutSum": _amount_text(payment.amount),
        "InvId": payment.external_order_id,
        "Description": title[:100],
        "Email": email,
        "Culture": "ru",
        "Encoding": "utf-8",
        "ExpirationDate": expires_at.astimezone(MOSCOW).strftime("%Y-%m-%dT%H:%M"),
        # Robokassa signs and receives Receipt as URL-encoded JSON. The outer
        # form/query transport therefore encodes the percent signs once more.
        "Receipt": receipt,
        "ResultUrl2": settings.robokassa_result_url_2,
        "SuccessUrl2": settings.robokassa_success_url_2,
        "SuccessUrl2Method": "GET",
        "FailUrl2": settings.robokassa_fail_url_2,
        "FailUrl2Method": "GET",
        "SignatureValue": signature,
        "IsTest": "1" if settings.robokassa_test_mode else "0",
    }


def create_payment(
    db: Session,
    settings: Settings,
    version: PricingVersion,
    price_code: str,
    email_original: str,
    *,
    course_support: bool | None = None,
    require_course_support_choice: bool = False,
    offer_user_id: uuid.UUID | None = None,
    account_user: User | None = None,
    source_context: str | None = None,
    acquisition_query: dict[str, str] | None = None,
    browser_context: str | None = None,
    legal_acceptance: dict | None = None,
) -> dict:
    _require_checkout_settings(settings)
    email = normalize_checkout_email(email_original)
    if account_user is not None:
        try:
            validate_user_email_binding(db, account_user, email)
        except TildaPayloadError as exc:
            raise RobokassaError(str(exc)) from exc
    if offer_user_id is not None:
        offer_user = db.get(User, offer_user_id)
        if offer_user is None:
            raise RobokassaError("Получатель скидки не найден")
        try:
            validate_user_email_binding(db, offer_user, email)
        except TildaPayloadError as exc:
            raise RobokassaError(str(exc)) from exc
    query = {
        key: value.strip() for key, value in (acquisition_query or {}).items()
        if key in ACQUISITION_QUERY_KEYS and value.strip()
    }
    source_snapshot = (
        {
            "status": "reported",
            "original_acquisition": {"event_type": "site_entry", "raw_query": query},
            "current_mailing_touch": {"kind": "tagged_site_link"},
        }
        if query else trusted_source_snapshot(db, settings, source_context)
    )
    from app.browser_journey_service import snapshot_for_context
    observed = snapshot_for_context(db, settings.app_auth_secret, browser_context)
    trusted = trusted_source_snapshot(db, settings, source_context)
    entry = pricing_entry_map(db, version).get(price_code)
    if entry is None or entry.section != "site_tariffs" or not entry.enabled:
        raise RobokassaError("Тариф недоступен")
    catalog_tariff = tariff_public(db, entry.product_code or "")
    title = catalog_tariff["name"] if catalog_tariff else entry.name
    try:
        support_amount = course_support_amount(entry)
    except ValueError as exc:
        raise RobokassaError(str(exc)) from exc
    if require_course_support_choice and support_amount is not None and course_support is None:
        raise RobokassaError("Выберите, нужна ли поддержка во время программы")
    if course_support is not None and support_amount is None:
        raise RobokassaError("Поддержка недоступна для этого тарифа")
    if course_support:
        title += " · с поддержкой во время программы"
    now = datetime.now(timezone.utc)
    group_start = group_start_at(entry)
    if group_start is not None and group_start <= now:
        raise RobokassaError("Набор в группу завершён. Обновите страницу с тарифами.")
    limited_consultation = support_amount is not None and not settings.robokassa_test_mode
    if limited_consultation and available_consultations(db, now, commit=False) == 0:
        raise RobokassaError("Пока нет свободных мест на консультацию. Попробуйте чуть позже.")
    offer = offer_for_user(db, offer_user_id) if offer_user_id else None
    amount = site_tariff_amount(
        entry,
        personal_discount=Decimal(OFFER_DISCOUNT) if offer else Decimal("0"),
    )
    if course_support and support_amount is not None:
        amount += support_amount
    expires_at = now + timedelta(hours=2)
    if group_start is not None:
        expires_at = min(expires_at, group_start)
    if offer and offer.expires_at:
        offer_expires_at = offer.expires_at
        if offer_expires_at.tzinfo is None:
            offer_expires_at = offer_expires_at.replace(tzinfo=timezone.utc)
        expires_at = min(expires_at, offer_expires_at)
    payment_id = uuid.uuid4()
    invoice_id = str(_invoice_id(payment_id))
    product = db.scalar(select(Product).where(Product.code == entry.product_code))
    payment = Payment(
        id=payment_id,
        product_id=product.id if product else None,
        pricing_version_id=version.id,
        price_entry_code=entry.code,
        source=SOURCE,
        external_order_id=invoice_id,
        email_at_purchase=email,
        product_name_raw=title,
        amount=amount,
        amount_is_estimated=False,
        currency=entry.currency,
        payment_status="pending",
        payment_system="robokassa",
        user_id=account_user.id if account_user is not None else None,
        raw_payload={
            "test_mode": settings.robokassa_test_mode,
            "account_purchase": account_user is not None,
            "purchase_place": "account" if account_user is not None else "homepage",
            "success_kind": (
                SUCCESS_KIND_MEMBER_OFFER if account_user is not None else SUCCESS_KIND_PUBLIC_MASTERCLASS
            ),
        },
    )
    checkout = OfferCheckout(
        user_id=account_user.id if account_user is not None else offer_user_id,
        checkout_kind="public_site_robokassa",
        pricing_version_id=version.id,
        price_entry_code=entry.code,
        offer_code=entry.code,
        title=title,
        items=list(entry.resource_codes or []),
        amount=amount,
        expires_at=expires_at,
        payment_id=payment.id,
    )
    # These models intentionally do not expose an ORM relationship. Flush the
    # referenced payment first so PostgreSQL can satisfy the checkout FK.
    db.add(payment)
    db.flush()
    db.add(checkout)
    db.flush()
    payment.raw_payload = {
        "test_mode": settings.robokassa_test_mode,
        "checkout_id": str(checkout.id),
        "offer_code": OFFER_CODE if offer else None,
        "account_purchase": account_user is not None,
        "purchase_place": "account" if account_user is not None else "homepage",
    }
    if group_start is not None:
        payment.raw_payload["group_start_at"] = group_start.isoformat()
    if limited_consultation:
        payment.raw_payload["consultation_place"] = True
    if course_support is not None:
        payment.raw_payload["course_support"] = {
            "selected": course_support,
            "amount": amount_value(support_amount) if course_support else 0,
        }
    if source_snapshot is not None:
        payment.raw_payload["trusted_source_snapshot"] = source_snapshot
    if query and trusted and trusted.get("status") == "verified":
        payment.raw_payload["personal_source_snapshot"] = trusted
    if observed:
        payment.raw_payload["observed_browser"] = observed
    if legal_acceptance:
        payment.raw_payload = {**payment.raw_payload, "legal_acceptance": legal_acceptance}
    fields = _payment_fields(settings, payment, title, email, expires_at)
    db.commit()
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "amount": amount_value(amount),
        "price_code": entry.code,
        "pricing_version": version.version_number,
        "intensive_offer": OFFER_CODE if offer else None,
        "test_mode": settings.robokassa_test_mode,
        "expires_at": expires_at.isoformat(),
        "payment_form": {
            "action": settings.robokassa_payment_url,
            "method": "POST",
            "fields": fields,
        },
    }


def create_member_offer_payment(
    db: Session,
    settings: Settings,
    checkout: OfferCheckout,
    user: User,
    email_original: str,
    *,
    legal_acceptance: dict,
    purchase_place: str = "account",
    matrix_entry: str | None = None,
) -> dict:
    """Create a Robokassa invoice for an offer already recomputed for one signed-in user."""
    _require_checkout_settings(settings)
    email = normalize_checkout_email(email_original)
    if checkout.user_id != user.id:
        raise RobokassaError("Предложение принадлежит другому пользователю")
    now = datetime.now(timezone.utc)
    expires_at = checkout.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if checkout.status != "pending" or expires_at <= now:
        raise RobokassaError("Предложение больше не доступно")
    try:
        validate_user_email_binding(db, user, email)
    except TildaPayloadError as exc:
        raise RobokassaError(str(exc)) from exc
    if checkout.payment_id is not None:
        existing = db.scalar(select(Payment).where(Payment.id == checkout.payment_id).with_for_update())
        if existing is not None and existing.payment_status == "pending":
            fields = _payment_fields(settings, existing, checkout.title, email, expires_at)
            existing.raw_payload = {**(existing.raw_payload or {}), "legal_acceptance": legal_acceptance}
            db.commit()
            return {
                "ok": True,
                "invoice_id": existing.external_order_id,
                "amount": amount_value(existing.amount),
                "test_mode": settings.robokassa_test_mode,
                "expires_at": expires_at.isoformat(),
                "payment_form": {"action": settings.robokassa_payment_url, "method": "POST", "fields": fields},
            }
        raise RobokassaError("Предложение уже используется в другом счёте")
    payment_id = uuid.uuid4()
    invoice_id = str(_invoice_id(payment_id))
    product_id = None
    if checkout.items == ["discussion"] and checkout.price_entry_code and checkout.pricing_version_id:
        product_id = db.scalar(
            select(Product.id).join(PriceEntry, PriceEntry.product_code == Product.code).where(
                PriceEntry.version_id == checkout.pricing_version_id,
                PriceEntry.code == checkout.price_entry_code,
            )
        )
    payment = Payment(
        id=payment_id,
        user_id=user.id,
        product_id=product_id,
        pricing_version_id=checkout.pricing_version_id,
        price_entry_code=checkout.price_entry_code,
        source=SOURCE,
        external_order_id=invoice_id,
        email_at_purchase=email,
        product_name_raw=checkout.title,
        amount=checkout.amount,
        amount_is_estimated=False,
        currency="RUB",
        payment_status="pending",
        payment_system="robokassa",
        raw_payload={
            "test_mode": settings.robokassa_test_mode,
            "account_purchase": True,
            "purchase_place": purchase_place,
            "success_kind": SUCCESS_KIND_MEMBER_OFFER,
            "checkout_id": str(checkout.id),
            "legal_acceptance": legal_acceptance,
        },
    )
    if matrix_entry:
        payment.raw_payload = {**payment.raw_payload, "pricing_matrix_entry": matrix_entry}
    db.add(payment)
    db.flush()
    checkout.payment_id = payment.id
    fields = _payment_fields(settings, payment, checkout.title, email, expires_at)
    db.commit()
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "amount": amount_value(checkout.amount),
        "test_mode": settings.robokassa_test_mode,
        "expires_at": expires_at.isoformat(),
        "payment_form": {"action": settings.robokassa_payment_url, "method": "POST", "fields": fields},
    }


def create_personal_access_payment(
    db: Session, settings: Settings, link: PersonalAccessLink, *, legal_acceptance: dict | None = None
) -> dict:
    """Create a direct Robokassa invoice for an admin-prepared offer.

    The recipient's email is fixed by the CRM record.  A new account is not
    created until the signed payment confirmation arrives.
    """
    _require_checkout_settings(settings)
    if link.mode != "paid" or link.status != "active":
        raise RobokassaError("Персональное предложение больше не доступно")
    email = normalize_checkout_email(link.target_email_normalized)
    now = datetime.now(timezone.utc)
    expires_at = link.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at is not None and expires_at <= now:
        raise RobokassaError("Срок персонального предложения закончился")
    checkout = db.get(OfferCheckout, link.checkout_id) if link.checkout_id else None
    if checkout is not None and checkout.payment_id is not None:
        payment = db.get(Payment, checkout.payment_id)
        if payment is not None and payment.payment_status == "pending":
            if legal_acceptance:
                payment.raw_payload = {**payment.raw_payload, "legal_acceptance": legal_acceptance}
                db.commit()
            return {
                "ok": True,
                "invoice_id": payment.external_order_id,
                "amount": amount_value(payment.amount),
                "test_mode": settings.robokassa_test_mode,
                "expires_at": checkout.expires_at.isoformat(),
                "payment_form": {
                    "action": settings.robokassa_payment_url,
                    "method": "POST",
                    "fields": _payment_fields(settings, payment, checkout.title, email, checkout.expires_at),
                },
            }
        if payment is not None and payment.payment_status == "test_paid":
            # A test ResultUrl2 proves the integration but must not consume a
            # real offer or create an account. Let the same CRM offer be tested
            # again with a fresh invoice.
            link.checkout_id = None
        else:
            raise RobokassaError("Ссылка уже была использована для оплаты")
    payment_id = uuid.uuid4()
    invoice_id = str(_invoice_id(payment_id))
    payment = Payment(
        id=payment_id,
        user_id=link.user_id,
        source=SOURCE,
        external_order_id=invoice_id,
        email_at_purchase=email,
        product_name_raw="Персональное предложение Сергея",
        amount=link.final_amount,
        amount_is_estimated=False,
        currency=link.currency,
        payment_status="pending",
        payment_system="robokassa",
        raw_payload={
            "test_mode": settings.robokassa_test_mode,
            "account_purchase": link.user_id is not None,
            "success_kind": SUCCESS_KIND_MEMBER_OFFER,
            "personal_access": True,
            "personal_access_link_id": str(link.id),
        },
    )
    if legal_acceptance:
        payment.raw_payload = {**payment.raw_payload, "legal_acceptance": legal_acceptance}
    db.add(payment)
    db.flush()
    checkout = OfferCheckout(
        user_id=link.user_id,
        checkout_kind=PERSONAL_ACCESS_CHECKOUT_KIND,
        offer_code=f"personal:{link.id}",
        title="Персональное предложение Сергея",
        items=list(link.resource_codes or []),
        amount=link.final_amount,
        expires_at=expires_at or now + timedelta(days=14),
        payment_id=payment.id,
    )
    db.add(checkout)
    db.flush()
    link.checkout_id = checkout.id
    db.commit()
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "amount": amount_value(payment.amount),
        "test_mode": settings.robokassa_test_mode,
        "expires_at": checkout.expires_at.isoformat(),
        "payment_form": {
            "action": settings.robokassa_payment_url,
            "method": "POST",
            "fields": _payment_fields(settings, payment, checkout.title, email, checkout.expires_at),
        },
    }


def create_manual_service_payment(
    db: Session,
    settings: Settings,
    amount: Decimal,
    payer_name: str,
    email_original: str,
    comment: str = "",
    *,
    legal_acceptance: dict | None = None,
) -> dict:
    """Create a no-access payment for an individually agreed service."""
    _require_checkout_settings(settings)
    email = normalize_checkout_email(email_original)
    clean_name = " ".join(payer_name.split())
    clean_comment = " ".join(comment.split())
    if amount <= 0 or amount > Decimal("10000000"):
        raise RobokassaError("Укажите сумму от 1 до 10 000 000 ₽")
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=2)
    payment_id = uuid.uuid4()
    invoice_id = str(_invoice_id(payment_id))
    payment = Payment(
        id=payment_id,
        price_entry_code=MANUAL_SERVICE_OFFER_CODE,
        source=SOURCE,
        external_order_id=invoice_id,
        email_at_purchase=email,
        product_name_raw=MANUAL_SERVICE_TITLE,
        amount=amount,
        amount_is_estimated=False,
        currency="RUB",
        payment_status="pending",
        payment_system="robokassa",
        raw_payload={
            "test_mode": settings.robokassa_test_mode,
            "success_kind": SUCCESS_KIND_MANUAL_SERVICE,
            "payer_name": clean_name,
            "comment": clean_comment,
        },
    )
    checkout = OfferCheckout(
        checkout_kind=MANUAL_SERVICE_CHECKOUT_KIND,
        price_entry_code=MANUAL_SERVICE_OFFER_CODE,
        offer_code=MANUAL_SERVICE_OFFER_CODE,
        title=MANUAL_SERVICE_TITLE,
        items=[],
        amount=amount,
        expires_at=expires_at,
        payment_id=payment.id,
    )
    db.add(payment)
    db.flush()
    db.add(checkout)
    db.flush()
    payment.raw_payload = {
        "test_mode": settings.robokassa_test_mode,
        "success_kind": SUCCESS_KIND_MANUAL_SERVICE,
        "checkout_id": str(checkout.id),
        "payer_name": clean_name,
        "comment": clean_comment,
    }
    if legal_acceptance:
        payment.raw_payload = {**payment.raw_payload, "legal_acceptance": legal_acceptance}
    fields = _payment_fields(settings, payment, MANUAL_SERVICE_TITLE, email, expires_at)
    db.commit()
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "amount": amount_value(amount),
        "test_mode": settings.robokassa_test_mode,
        "expires_at": expires_at.isoformat(),
        "payment_form": {"action": settings.robokassa_payment_url, "method": "POST", "fields": fields},
    }
def create_live_probe_payment(
    db: Session,
    settings: Settings,
    email_original: str,
) -> dict:
    """Create a real 10 RUB invoice without attaching product access or onboarding."""
    if settings.robokassa_test_mode:
        raise RobokassaError("Технический боевой счёт не может быть тестовым")
    _require_checkout_settings(settings)
    email = normalize_checkout_email(email_original)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=2)
    payment_id = uuid.uuid4()
    invoice_id = str(_invoice_id(payment_id))
    payment = Payment(
        id=payment_id,
        price_entry_code=LIVE_PROBE_OFFER_CODE,
        source=SOURCE,
        external_order_id=invoice_id,
        email_at_purchase=email,
        product_name_raw=LIVE_PROBE_TITLE,
        amount=LIVE_PROBE_AMOUNT,
        amount_is_estimated=False,
        currency="RUB",
        payment_status="pending",
        payment_system="robokassa",
        raw_payload={"test_mode": False, "live_probe": True},
    )
    checkout = OfferCheckout(
        checkout_kind=LIVE_PROBE_CHECKOUT_KIND,
        price_entry_code=LIVE_PROBE_OFFER_CODE,
        offer_code=LIVE_PROBE_OFFER_CODE,
        title=LIVE_PROBE_TITLE,
        items=[],
        amount=LIVE_PROBE_AMOUNT,
        expires_at=expires_at,
        payment_id=payment.id,
    )
    db.add(payment)
    db.flush()
    db.add(checkout)
    db.flush()
    payment.raw_payload = {
        "test_mode": False,
        "live_probe": True,
        "checkout_id": str(checkout.id),
    }
    fields = _payment_fields(settings, payment, LIVE_PROBE_TITLE, email, expires_at)
    db.commit()
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "amount": amount_value(LIVE_PROBE_AMOUNT),
        "test_mode": False,
        "expires_at": expires_at.isoformat(),
        "payment_form": {
            "action": settings.robokassa_payment_url,
            "method": "POST",
            "fields": fields,
        },
    }


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def verify_result2(settings: Settings, compact_jws: str) -> dict:
    parts = compact_jws.strip().split(".")
    if len(parts) != 3:
        raise RobokassaError("Некорректный формат ResultUrl2")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        payload = json.loads(_b64url_decode(parts[1]))
        signature = _b64url_decode(parts[2])
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise RobokassaError("Не удалось прочитать подпись ResultUrl2") from exc
    if header.get("alg") != "RS256":
        raise RobokassaError("Недопустимый алгоритм ResultUrl2")
    public_key = _result_public_key(settings)
    try:
        public_key.verify(
            signature,
            f"{parts[0]}.{parts[1]}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise RobokassaError("Подпись ResultUrl2 не совпала") from exc
    if payload.get("header", {}).get("type") != "PaymentStateNotification":
        raise RobokassaError("Неизвестный тип ResultUrl2")
    return payload


def bind_manual_payment_to_existing_user(db: Session, payment: Payment, checkout: OfferCheckout) -> None:
    """Associate a confirmed service payment without creating accounts or access."""
    if (payment.payment_status != "paid" or payment.user_id is not None
            or checkout.checkout_kind != MANUAL_SERVICE_CHECKOUT_KIND):
        return
    email = (payment.email_at_purchase or "").strip().lower()
    user = db.scalar(
        select(User).join(UserEmail, UserEmail.user_id == User.id).where(
            UserEmail.email_normalized == email,
            User.merged_into_user_id.is_(None),
        )
    )
    if user is not None:
        payment.user_id = user.id
        checkout.user_id = user.id


def confirm_payment(db: Session, settings: Settings, compact_jws: str) -> str:
    payload = verify_result2(settings, compact_jws)
    data = payload.get("data") or {}
    invoice_id = str(data.get("invId") or "")
    operation_id = str(data.get("opKey") or "")
    if data.get("shop") != settings.robokassa_merchant_login.strip():
        raise RobokassaError("ResultUrl2 пришёл от другого магазина")
    if data.get("state") != "OK" or not invoice_id or not operation_id:
        raise RobokassaError("Robokassa не подтвердила оплату")
    payment = db.scalar(
        select(Payment).where(
            Payment.source == SOURCE,
            Payment.external_order_id == invoice_id,
        ).with_for_update()
    )
    if payment is None:
        raise RobokassaError("Счёт Robokassa не найден")
    timestamp = payload.get("header", {}).get("timestamp")
    try:
        occurred_at = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        occurred_at = datetime.now(timezone.utc)
    if payment.payment_status in {"paid", "test_paid"}:
        if payment.external_payment_id not in {None, operation_id}:
            raise RobokassaError("Операция Robokassa не совпадает со счётом")
        if payment.external_payment_id is None:
            # A recurring child payment can be reconciled through the authenticated
            # OpStateExt API before a delayed ResultUrl2 arrives.
            payment.external_payment_id = operation_id
            payment.payment_system = str(data.get("paymentMethod") or "robokassa")[:64]
            payment.raw_payload = {
                **dict(payment.raw_payload or {}),
                "notification": payload,
            }
        checkout = db.scalar(
            select(OfferCheckout).where(OfferCheckout.payment_id == payment.id)
        )
        if payment.payment_status == "paid":
            if checkout is not None:
                bind_manual_payment_to_existing_user(db, payment, checkout)
            # A repeated ResultUrl2 is the safe repair path when a prior
            # confirmation did not yet produce its deduplicated tracking event.
            _record_initial_direct_payment(db, payment, checkout, occurred_at)
            enqueue_paid_payment_notification(db, payment)
        db.commit()
        return invoice_id
    try:
        paid_amount = Decimal(str(data.get("incSum")))
    except (InvalidOperation, TypeError) as exc:
        raise RobokassaError("Некорректная сумма ResultUrl2") from exc
    if payment.amount is None or paid_amount != payment.amount:
        raise RobokassaError("Сумма ResultUrl2 не совпадает со счётом")
    checkout = db.scalar(
        select(OfferCheckout).where(OfferCheckout.payment_id == payment.id)
    )
    if checkout is None:
        raise RobokassaError("Checkout Robokassa не найден")
    if checkout.checkout_kind == LIVE_PROBE_CHECKOUT_KIND:
        payment.external_payment_id = operation_id
        payment.payment_status = "paid"
        payment.payment_system = str(data.get("paymentMethod") or "robokassa")[:64]
        payment.source_event_at = occurred_at
        payment.paid_at = occurred_at
        payment.raw_payload = {
            "integration": {"test_mode": False, "live_probe": True},
            "notification": payload,
        }
        checkout.status = "paid"
        db.commit()
        return invoice_id
    if checkout.checkout_kind == MANUAL_SERVICE_CHECKOUT_KIND:
        checkout_metadata = dict(payment.raw_payload or {})
        is_test_payment = bool(checkout_metadata.get("test_mode"))
        payment.external_payment_id = operation_id
        payment.payment_status = "test_paid" if is_test_payment else "paid"
        payment.payment_system = str(data.get("paymentMethod") or "robokassa")[:64]
        payment.source_event_at = occurred_at
        payment.paid_at = occurred_at
        payment.raw_payload = {
            "success_kind": SUCCESS_KIND_MANUAL_SERVICE,
            "checkout_id": checkout_metadata.get("checkout_id"),
            "payer_name": checkout_metadata.get("payer_name"),
            "comment": checkout_metadata.get("comment"),
            "legal_acceptance": checkout_metadata.get("legal_acceptance"),
            "integration": {"test_mode": is_test_payment},
            "notification": payload,
        }
        checkout.status = payment.payment_status
        if payment.payment_status == "paid":
            bind_manual_payment_to_existing_user(db, payment, checkout)
            enqueue_paid_payment_notification(db, payment)
        db.commit()
        return invoice_id
    personal_link = db.scalar(
        select(PersonalAccessLink)
        .where(PersonalAccessLink.checkout_id == checkout.id)
        .with_for_update()
    )
    # The invoice is created only while the offer is active and contains the
    # immutable amount and resource snapshot.  A later cancellation must stop
    # new checkouts, but cannot reject a payment that Robokassa already took.
    checkout_metadata = dict(payment.raw_payload or {})
    is_test_payment = bool(checkout_metadata.get("test_mode"))
    if personal_link is not None and is_test_payment:
        # Test notifications are recorded as tests only: neither account nor
        # product right is created, and the offer remains active.
        payment.external_payment_id = operation_id
        payment.payment_status = "test_paid"
        payment.payment_system = str(data.get("paymentMethod") or "robokassa")[:64]
        payment.source_event_at = occurred_at
        payment.paid_at = occurred_at
        payment.raw_payload = {
            "success_kind": SUCCESS_KIND_MEMBER_OFFER,
            "checkout_id": str(checkout.id),
            "personal_access_link_id": str(personal_link.id),
            "integration": {"test_mode": True},
            "notification": payload,
        }
        checkout.status = "test_paid"
        db.commit()
        return invoice_id
    existing_user_id = checkout.user_id or db.scalar(
        select(UserEmail.user_id).where(UserEmail.email_normalized == (payment.email_at_purchase or ""))
    )
    if checkout.user_id is not None:
        user = db.get(User, checkout.user_id)
        if user is None:
            raise RobokassaError("Получатель скидки не найден")
        try:
            user = bind_user_contacts(
                db,
                user,
                payment.email_at_purchase or "",
                "",
                "",
                occurred_at,
                source=SOURCE,
                verification_status="payment_unverified",
            )
        except TildaPayloadError as exc:
            raise RobokassaError(str(exc)) from exc
    else:
        try:
            user = find_or_create_user(
                db,
                payment.email_at_purchase or "",
                "",
                "",
                occurred_at,
                source=SOURCE,
                verification_status="payment_unverified",
            )
        except TildaPayloadError as exc:
            raise RobokassaError(str(exc)) from exc
    if user is None:
        raise RobokassaError("В счёте отсутствует email")
    account_purchase = bool(checkout_metadata.get("account_purchase"))
    success_kind = str(
        checkout_metadata.get("success_kind")
        or (SUCCESS_KIND_MEMBER_OFFER if account_purchase else SUCCESS_KIND_PUBLIC_MASTERCLASS)
    )
    payment.user_id = user.id
    payment.external_payment_id = operation_id
    payment.payment_status = "test_paid" if is_test_payment else "paid"
    payment.payment_system = str(data.get("paymentMethod") or "robokassa")[:64]
    payment.source_event_at = occurred_at
    payment.paid_at = occurred_at
    payment.raw_payload = {
        "success_kind": success_kind,
        "account_purchase": account_purchase,
        "purchase_place": checkout_metadata.get("purchase_place"),
        "legal_acceptance": checkout_metadata.get("legal_acceptance"),
        "checkout_id": checkout_metadata.get("checkout_id"),
        "subscription_id": checkout_metadata.get("subscription_id"),
        "recurring_role": checkout_metadata.get("recurring_role"),
        "integration": {"test_mode": is_test_payment},
        "notification": payload,
    }
    for key in ("course_support", "group_start_at", "consultation_place", "pricing_matrix_entry"):
        if key in checkout_metadata:
            payment.raw_payload[key] = checkout_metadata[key]
    if not is_test_payment and checkout_metadata.get("consultation_place") is True:
        confirm_consultation(db, datetime.now(timezone.utc))
    if personal_link is not None:
        payment.raw_payload["personal_access_link_id"] = str(personal_link.id)
    trusted_snapshot = checkout_metadata.get("trusted_source_snapshot")
    if isinstance(trusted_snapshot, dict):
        payment.raw_payload["trusted_source_snapshot"] = trusted_snapshot
    personal_source = checkout_metadata.get("personal_source_snapshot")
    if isinstance(personal_source, dict):
        payment.raw_payload["personal_source_snapshot"] = personal_source
    observed = checkout_metadata.get("observed_browser")
    if isinstance(observed, dict):
        payment.raw_payload["observed_browser"] = observed
    checkout.user_id = user.id
    if personal_link is not None:
        personal_link.user_id = user.id
    checkout.status = payment.payment_status
    if not is_test_payment:
        # A public payer email cannot grant a new consent for an existing account.
        if existing_user_id is None:
            record_data_consent(db, user.id, checkout_metadata.get("legal_acceptance") or {})
        if checkout.checkout_kind == "recurring_subscription":
            from app.robokassa_subscription_service import apply_confirmed_subscription_payment

            apply_confirmed_subscription_payment(
                db,
                payment,
                user,
                occurred_at,
                checkout_metadata,
                is_test_payment=False,
            )
        else:
            grant_payment_access(db, payment, checkout, occurred_at)
            _record_initial_direct_payment(db, payment, checkout, occurred_at)
            if personal_link is not None:
                issue_initial_direct_password(
                    db,
                    user=user,
                    settings=settings,
                    issued_via="personal_paid_link",
                )
        # Personal links deliver the initial password by email themselves.
        # Do not also start the generic messenger-claim onboarding.
        if settings.account_onboarding_enabled and not account_purchase and personal_link is None:
            ensure_paid_account_onboarding(db, payment, settings)
    elif checkout.checkout_kind == "recurring_subscription":
        from app.robokassa_subscription_service import apply_confirmed_subscription_payment

        apply_confirmed_subscription_payment(
            db,
            payment,
            user,
            occurred_at,
            checkout_metadata,
            is_test_payment=True,
        )
    if payment.payment_status == "paid":
        enqueue_paid_payment_notification(db, payment)
    db.commit()
    return invoice_id
