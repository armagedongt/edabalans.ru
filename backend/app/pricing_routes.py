from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re
from threading import Lock
import time
from urllib.parse import urlsplit
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import Settings, get_settings
from app.checkout_reference import tilda_order_command
from app.database import get_db
from app.intensive_web_access import (
    OFFER_CODE,
    OFFER_DISCOUNT,
    aware_utc,
    offer_for_user,
    offer_token_row,
    offer_user_id,
)
from app.models import OfferCheckout, Payment, PricingVersion, User
from app.payment_metrics import CONFIRMED_PAYMENT_STATUSES
from app.masterclass_offer_rules import OFFER_STAGE_DURATIONS, pricing_stage_guides
from app.masterclass_offer_catalog import MIN_CONSULTATION_PRICE
from app.pricing_service import (
    CONSULT_TARIFF_CODE,
    STANDARD_TARIFF_CODE,
    STAGED_UPSELL_BUNDLES,
    STAGED_UPSELL_STAGES,
    STAGED_OFFER_LABELS,
    STAGED_COURSE_OFFERS,
    STAGED_ACCOUNT_OFFERS,
    STAGED_OFFER_SETTINGS,
    PARTIAL_BUNDLE_SETTINGS_CODE,
    PARTIAL_BUNDLE_SETTINGS_KEY,
    partial_bundles_enabled,
    masterclass_upgrade_amounts,
    stage_offer_settings,
    GROUP_START_KEY,
    group_start_at,
    group_start_date,
    COURSE_SUPPORT_AMOUNT_KEY,
    active_pricing_version,
    amount_value,
    course_support_amount,
    create_draft,
    check_draft_base,
    lock_active,
    lock_version,
    latest_pricing_version,
    pricing_entry_map,
    publish_draft,
    serialize_entry,
    serialize_version,
    site_tariff_amount,
    staged_upsell_code,
    staged_upsell_enabled,
)
from app.product_catalog_service import catalog_index, product_public, tariff_public


router = APIRouter(tags=["pricing"])
PRICE_CODE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,119}$")
PREVIEW_CHECKOUT_RATE_WINDOW_SECONDS = 60
PREVIEW_CHECKOUT_RATE_MAX = 10
_preview_checkout_rate_lock = Lock()
_preview_checkout_rate_state: dict[str, tuple[float, int]] = {}


class StageOfferEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    show: StrictBool | None = None
    price: StrictInt | None = Field(default=None, ge=1, le=10_000_000)


class PriceEntryUpdate(BaseModel):
    group_start_date: date | None = None
    stage_offers: dict[str, StageOfferEdit] | None = None
    partial_bundles: StrictBool | None = None
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=3, max_length=120)
    regular_amount: Decimal | None = Field(ge=0, le=10_000_000, decimal_places=2)
    compare_at_amount: Decimal | None = Field(ge=0, le=10_000_000, decimal_places=2)
    sale_amount: Decimal = Field(ge=0, le=10_000_000, decimal_places=2)
    enabled: StrictBool
    course_support_amount: Decimal | None = Field(default=None, gt=0, le=10_000_000, decimal_places=2)

class PricingRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    version_number: StrictInt = Field(ge=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class PricingDraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_active: PricingRevision | None
    expected_draft: None


class PricingGuards(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_active: PricingRevision | None
    expected_draft: PricingRevision


class PricingPublish(PricingGuards):
    confirm: Literal[True]


class PricingDraftUpdate(PricingGuards):
    name: str = Field(min_length=1, max_length=160)
    note: str | None = Field(default=None, max_length=10_000)
    entries: list[PriceEntryUpdate] = Field(min_length=1, max_length=200)


class PublicCheckoutIn(BaseModel):
    price_code: str = Field(min_length=3, max_length=120)
    intensive_offer: str | None = Field(default=None, max_length=1024)


def enforce_preview_checkout_rate_limit(request: Request) -> None:
    client_key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _preview_checkout_rate_lock:
        started_at, requests = _preview_checkout_rate_state.get(
            client_key, (now, 0)
        )
        if now - started_at >= PREVIEW_CHECKOUT_RATE_WINDOW_SECONDS:
            started_at, requests = now, 0
        if requests >= PREVIEW_CHECKOUT_RATE_MAX:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "preview checkout rate limit exceeded",
            )
        _preview_checkout_rate_state[client_key] = (started_at, requests + 1)
        if len(_preview_checkout_rate_state) > 5_000:
            expired = [
                key
                for key, (window_start, _) in _preview_checkout_rate_state.items()
                if now - window_start >= PREVIEW_CHECKOUT_RATE_WINDOW_SECONDS
            ]
            for key in expired:
                _preview_checkout_rate_state.pop(key, None)


def enforce_preview_checkout_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "preview checkout origin required")
    origin_host = (urlsplit(origin).hostname or "").lower()
    request_host = (request.headers.get("host") or "").split(":", 1)[0].lower()
    if origin_host != request_host:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "preview checkout origin rejected")


def pricing_purchase_counts(db: Session) -> dict:
    stamped = case((Payment.source == "robokassa", Payment.raw_payload["pricing_matrix_entry"].as_string()))
    entry_code = func.coalesce(stamped, OfferCheckout.price_entry_code)
    counted = db.execute(
        select(entry_code, OfferCheckout.offer_code, Payment.amount,
               func.count(func.distinct(Payment.id)))
        .join(Payment, Payment.id == OfferCheckout.payment_id)
        .where(
            OfferCheckout.checkout_kind == "member_offer",
            OfferCheckout.status == "paid",
            Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES),
            Payment.amount == OfferCheckout.amount,
            Payment.amount_is_estimated.is_(False),
            Payment.currency == "RUB",
        )
        .group_by(entry_code, OfferCheckout.offer_code, Payment.amount)
    )
    rows = []
    unknown = 0
    for entry, offer, amount, count in counted:
        if entry and entry.startswith(("upsell.", "legacy.upgrade.")):
            rows.append({"entry": entry, "offer": offer, "amount": amount_value(amount), "count": count})
        else:
            unknown += count
    return {"rows": rows, "unknown": unknown}


def staged_editor_content(rows):
    if not staged_upsell_enabled(rows):
        return None
    entered = {}
    top = sum(masterclass_upgrade_amounts(rows).values())
    for stage in STAGED_UPSELL_STAGES:
        source = rows.get(f"upsell.{stage}.single")
        if source is None or any(f"product.{code}" not in rows for code in ("discussion", "consultation")):
            return None
        consultation = rows.get(f"upsell.{stage}.consultation") if stage in ("review", "last_week") else None
        entered[stage] = {
            "prices": {
                "recipes": int(source.sale_amount),
                "calories": int(source.sale_amount),
                "discussion": int(rows["product.discussion"].sale_amount),
                "consultation": int((consultation or rows["product.consultation"]).sale_amount),
                **{key: int(rows[staged_upsell_code(stage,key)].sale_amount) for key in STAGED_UPSELL_BUNDLES},
                "full": top or None,
            },
            "overrides": stage_offer_settings(source),
        }
    return entered


@router.get("/admin/api/pricing")
def admin_pricing(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    versions = list(
        db.scalars(select(PricingVersion).order_by(PricingVersion.version_number.desc()))
    )
    serialized = [serialize_version(db, version, include_entries=True) for version in versions]
    products, _ = catalog_index(db)
    current_pricing = next((version for version in versions if version.status == "active"), None)
    staged_upsells = bool(current_pricing and staged_upsell_enabled(pricing_entry_map(db, current_pricing)))
    return {
        "ok": True,
        "live_consumption_enabled": settings.pricing_catalog_enabled,
        "offer_stage_hours": OFFER_STAGE_DURATIONS,
        "purchase_counts": pricing_purchase_counts(db),
        "staged_upsells": staged_upsells,
        "offer_stage_rules": pricing_stage_guides(staged_upsells),
        "stage_offer_labels": STAGED_OFFER_LABELS,
        "stage_consultation_min": MIN_CONSULTATION_PRICE,
        "stage_course_defaults": STAGED_COURSE_OFFERS,
        "stage_account_defaults": STAGED_ACCOUNT_OFFERS,
        "stage_editor": {str(version.id): staged_editor_content(pricing_entry_map(db, version)) for version in versions},
        "partial_bundles": {str(version.id): partial_bundles_enabled(pricing_entry_map(db, version)) for version in versions},
        "bundle_products": {
            staged_upsell_code(stage, key): list(bundle)
            for stage in STAGED_UPSELL_STAGES
            for key, bundle in STAGED_UPSELL_BUNDLES.items()
        },
        "versions": serialized,
        "product_names": {code: product["fullName"] for code, product in products.items()},
        "active_revision": next((version["revision"] for version in serialized if version["status"] == "active"), None),
        "draft_revision": next((version["revision"] for version in serialized if version["status"] == "draft"), None),
    }


@router.post("/admin/api/pricing/drafts")
def admin_create_pricing_draft(
    body: PricingDraftCreate,
    admin: str = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    try:
        version = create_draft(db, admin, expected_active=body.expected_active.model_dump(mode="json") if body.expected_active else None)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Каталог изменился; обновите версии") from exc
    except Exception:
        db.rollback()
        raise
    return {"ok": True, "version": serialize_version(db, version, include_entries=True)}


@router.put("/admin/api/pricing/versions/{version_id}")
def admin_update_pricing_draft(
    version_id: uuid.UUID,
    body: PricingDraftUpdate,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    expected_active = body.expected_active.model_dump(mode="json") if body.expected_active else None
    lock_active(db, expected_active)
    version = lock_version(db, version_id, body.expected_draft.model_dump(mode="json"))
    if version.status != "draft":
        raise HTTPException(409, "Опубликованную версию нельзя редактировать; создайте новый черновик")
    check_draft_base(db, version, expected_active)
    rows = pricing_entry_map(db, version)
    supplied = [item.code for item in body.entries]
    if len(supplied) != len(set(supplied)):
        raise HTTPException(422, "Код цены повторяется")
    if set(supplied) != set(rows):
        raise HTTPException(422, "Нельзя добавлять или удалять строки этим экраном")
    for item in body.entries:
        if not PRICE_CODE.match(item.code):
            raise HTTPException(422, f"Некорректный код цены: {item.code}")
        row = rows[item.code]
        for field in ("compare_at_amount", "regular_amount"):
            amount = getattr(item, field)
            unchanged = amount == getattr(row, field) and item.sale_amount == row.sale_amount
            if not unchanged and amount is not None and amount < item.sale_amount:
                raise HTTPException(422, f"{item.code}: {field} не может быть меньше цены продажи")
        if "group_start_date" in item.model_fields_set and item.code != STANDARD_TARIFF_CODE:
            raise HTTPException(422, "Дата группы доступна только для среднего тарифа")
        if "course_support_amount" in item.model_fields_set and item.code != CONSULT_TARIFF_CODE:
            raise HTTPException(422, "Доплата за поддержку доступна только для тарифа с консультацией")
        if "stage_offers" in item.model_fields_set:
            if row.code not in {f"upsell.{stage}.single" for stage in STAGED_UPSELL_STAGES}:
                raise HTTPException(422, "Настройки показа доступны только для строк этапов")
            if set(item.stage_offers or {}) - STAGED_OFFER_LABELS.keys():
                raise HTTPException(422, "Неизвестная позиция допродажи")
            if any(key in {"consultation", "full"} and value.price is not None and value.price < MIN_CONSULTATION_PRICE
                   for key, value in (item.stage_offers or {}).items()):
                raise HTTPException(422, f"Цена предложения с консультацией — от {MIN_CONSULTATION_PRICE} ₽")
        if "partial_bundles" in item.model_fields_set and row.code != PARTIAL_BUNDLE_SETTINGS_CODE:
            raise HTTPException(422, "Переключатель остатка находится в настройках допродаж")
    # Validate every row before changing any value.
    for item in body.entries:
        row = rows[item.code]
        row.regular_amount = item.regular_amount
        row.compare_at_amount = item.compare_at_amount
        row.sale_amount = item.sale_amount
        row.enabled = item.enabled
        if "partial_bundles" in item.model_fields_set:
            metadata = dict(row.metadata_json or {})
            if item.partial_bundles is None:
                metadata.pop(PARTIAL_BUNDLE_SETTINGS_KEY, None)
            else:
                metadata[PARTIAL_BUNDLE_SETTINGS_KEY] = item.partial_bundles
            row.metadata_json = metadata
        if "stage_offers" in item.model_fields_set:
            metadata = dict(row.metadata_json or {})
            overrides = {key: value.model_dump(exclude_none=True)
                         for key, value in (item.stage_offers or {}).items() if value.show is not None or value.price is not None}
            if overrides:
                metadata[STAGED_OFFER_SETTINGS] = overrides
            else:
                metadata.pop(STAGED_OFFER_SETTINGS, None)
            row.metadata_json = metadata
        if "group_start_date" in item.model_fields_set:
            metadata = dict(row.metadata_json or {})
            if item.group_start_date is None:
                metadata.pop(GROUP_START_KEY, None)
            else:
                metadata[GROUP_START_KEY] = item.group_start_date.isoformat()
            row.metadata_json = metadata
        if "course_support_amount" in item.model_fields_set:
            metadata = dict(row.metadata_json or {})
            if item.course_support_amount is None:
                metadata.pop(COURSE_SUPPORT_AMOUNT_KEY, None)
            else:
                metadata[COURSE_SUPPORT_AMOUNT_KEY] = format(item.course_support_amount, ".2f")
            row.metadata_json = metadata
    version.name = body.name.strip()
    version.note = (body.note or "").strip() or None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Каталог изменился; обновите версии") from exc
    db.refresh(version)
    return {"ok": True, "version": serialize_version(db, version, include_entries=True)}


@router.post("/admin/api/pricing/versions/{version_id}/publish")
def admin_publish_pricing_version(
    version_id: uuid.UUID,
    body: PricingPublish,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    expected_active = body.expected_active.model_dump(mode="json") if body.expected_active else None
    # A lost accepted response can be retried with the original guards. Lock the
    # original active identity first, then the target in the ordinary lock order.
    if expected_active:
        db.scalar(select(PricingVersion).where(PricingVersion.id == uuid.UUID(expected_active["id"]))
                  .with_for_update().execution_options(populate_existing=True))
    version = lock_version(db, version_id, body.expected_draft.model_dump(mode="json"))
    current = active_pricing_version(db)
    if version.status == "active" and current is not None and current.id == version.id:
        check_draft_base(db, version, expected_active)
        return {"ok": True, "already_active": True, "live_consumption_enabled": settings.pricing_catalog_enabled,
                "version": serialize_version(db, version, include_entries=True)}
    lock_active(db, expected_active)
    check_draft_base(db, version, expected_active)
    try:
        publish_draft(db, version, admin)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Каталог изменился; обновите версии") from exc
    return {
        "ok": True,
        "live_consumption_enabled": settings.pricing_catalog_enabled,
        "version": serialize_version(db, version, include_entries=True),
    }


def site_pricing_payload(
    db: Session,
    version: PricingVersion,
    *,
    user_id: uuid.UUID | None = None,
) -> dict:
    entries = []
    now = datetime.now(timezone.utc)
    offer = offer_for_user(db, user_id) if user_id else None
    discount = Decimal(OFFER_DISCOUNT) if offer else Decimal("0")
    for entry in pricing_entry_map(db, version).values():
        if entry.section != "site_tariffs" or not entry.enabled:
            continue
        catalog_tariff = tariff_public(db, entry.product_code or "")
        serialized = serialize_entry(entry)
        starts = group_start_at(entry)
        if starts is not None:
            serialized["group_start_date"] = group_start_date(entry).isoformat()
            serialized["sales_closed"] = now >= starts

        support_amount = course_support_amount(entry)
        if support_amount is not None:
            from app.consultation_capacity import available_consultations
            serialized["course_support_amount"] = amount_value(support_amount)
            serialized["available_places"] = available_consultations(db, now)
            serialized["sales_closed"] = serialized["available_places"] == 0
        if discount:
            serialized["personal_sale_amount"] = amount_value(
                site_tariff_amount(entry, personal_discount=discount)
            )
        entries.append(
            {
                **serialized,
                "name": catalog_tariff["name"] if catalog_tariff else entry.name,
                "descriptor": catalog_tariff["description"] if catalog_tariff else "",
                "products": catalog_tariff["products"] if catalog_tariff else [],
                "discussion_description": (
                    product_public(db, "discussion")["description"]
                    if "ACCESS_MASTERCLASS_DISCUSSION" in (entry.resource_codes or []) else None
                ),
            }
        )
    entries.sort(key=lambda item: item["sort_order"])
    payload = {
        "ok": True,
        "version": version.version_number,
        "effective_from": version.effective_from.isoformat() if version.effective_from else None,
        "tariffs": entries,
    }
    if offer and offer.expires_at:
        payload["intensive_offer"] = {
            "offer_id": OFFER_CODE,
            "discount_amount": OFFER_DISCOUNT,
            "expires_at": offer.expires_at.isoformat(),
        }
    return payload


@router.get("/api/pricing/site")
def public_site_pricing(
    response: Response,
    intensive_offer: str | None = Query(default=None, max_length=1024),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.pricing_catalog_enabled:
        raise HTTPException(503, "Новый серверный каталог цен ещё не включён")
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    user_id = None
    if intensive_offer:
        user_id = offer_user_id(db, intensive_offer)
        if user_id is None:
            raise HTTPException(403, "Персональная скидка истекла или недействительна")
    response.headers["Cache-Control"] = "no-store"
    return site_pricing_payload(db, version, user_id=user_id)


@router.get("/api/pricing/site/preview")
def public_site_pricing_preview(
    response: Response,
    intensive_offer: str | None = Query(default=None, max_length=1024),
    db: Session = Depends(get_db),
) -> dict:
    """Expose current display prices to noindex previews without enabling checkout."""
    version = active_pricing_version(db) or latest_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Версия цен для preview не создана")
    user_id = None
    if intensive_offer:
        user_id = offer_user_id(db, intensive_offer)
        if user_id is None:
            raise HTTPException(403, "Персональная скидка истекла или недействительна")
    response.headers["Cache-Control"] = "no-store"
    return site_pricing_payload(db, version, user_id=user_id)


@router.post("/api/pricing/site/checkout")
def public_site_checkout(
    body: PublicCheckoutIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.pricing_catalog_enabled:
        raise HTTPException(503, "Новый серверный каталог цен ещё не включён")
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    user_id = None
    if body.intensive_offer:
        token_row = offer_token_row(db, body.intensive_offer, lock=True)
        if token_row is None:
            raise HTTPException(403, "Персональная скидка истекла или недействительна")
        user_id = token_row.user_id
        # A participant may receive several signed links for the same offer.
        # Lock the stable identity, not an individual link, so concurrent
        # requests cannot open several discounted checkouts.
        if db.get(User, user_id, with_for_update=True) is None:
            raise HTTPException(403, "Персональная скидка истекла или недействительна")
    return create_site_checkout(
        db,
        version,
        body.price_code,
        discount_user_id=user_id,
    )


@router.post("/api/pricing/site/preview-checkout", include_in_schema=False)
def public_site_preview_checkout(
    body: PublicCheckoutIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Allow real cart testing only from the explicitly noindex homepage preview."""
    enforce_preview_checkout_origin(request)
    enforce_preview_checkout_rate_limit(request)
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    return create_site_checkout(db, version, body.price_code)


def create_site_checkout(
    db: Session,
    version: PricingVersion,
    price_code: str,
    *,
    discount_user_id: uuid.UUID | None = None,
) -> dict:
    entry = pricing_entry_map(db, version).get(price_code)
    if entry is None or entry.section != "site_tariffs" or not entry.enabled:
        raise HTTPException(404, "Тариф недоступен")
    if group_start_date(entry) is not None or course_support_amount(entry) is not None:
        raise HTTPException(409, "Выберите тариф на главной странице")
    catalog_tariff = tariff_public(db, entry.product_code or "")
    display_name = catalog_tariff["name"] if catalog_tariff else entry.name
    now = datetime.now(timezone.utc)
    offer = offer_for_user(db, discount_user_id) if discount_user_id else None
    offer_checkout_code = (
        f"{OFFER_CODE}:{discount_user_id}"
        if offer and discount_user_id
        else entry.code
    )
    amount = site_tariff_amount(
        entry,
        personal_discount=Decimal(OFFER_DISCOUNT) if offer else Decimal("0"),
    )
    expires_at = now + timedelta(hours=2)
    if offer and offer.expires_at:
        offer_expires_at = offer.expires_at
        if offer_expires_at.tzinfo is None:
            offer_expires_at = offer_expires_at.replace(tzinfo=timezone.utc)
        expires_at = min(expires_at, offer_expires_at)
    if offer and discount_user_id:
        token_checkouts = list(
            db.scalars(
                select(OfferCheckout)
                .where(OfferCheckout.offer_code == offer_checkout_code)
                .order_by(OfferCheckout.created_at.desc())
            )
        )
        if any(row.status in {"paid", "test_paid"} for row in token_checkouts):
            raise HTTPException(409, "Персональная скидка уже использована")
        if any(row.payment_id is not None for row in token_checkouts):
            raise HTTPException(409, "Оплата по персональной скидке уже обрабатывается")
        existing_checkout = next(
            (
                row
                for row in token_checkouts
                if row.status == "pending" and aware_utc(row.expires_at) > now
            ),
            None,
        )
        if existing_checkout is not None:
            raise HTTPException(409, "Корзина по персональной скидке уже открыта")
    db.execute(
        delete(OfferCheckout).where(
            OfferCheckout.checkout_kind == "public_site",
            OfferCheckout.status == "pending",
            OfferCheckout.expires_at <= now,
        ).execution_options(synchronize_session=False)
    )
    checkout = OfferCheckout(
        # A browser-carried discount is a price entitlement, not proof that the
        # eventual payer owns the intensive identity. Tilda binds the checkout
        # to the email entered in its cart after payment.
        user_id=None,
        checkout_kind="public_site",
        pricing_version_id=version.id,
        price_entry_code=entry.code,
        offer_code=offer_checkout_code,
        title=display_name,
        items=list(entry.resource_codes or []),
        amount=amount,
        expires_at=expires_at,
    )
    db.add(checkout)
    db.flush()
    command = tilda_order_command(display_name, checkout.id, amount)
    db.commit()
    return {
        "ok": True,
        "price_code": entry.code,
        "pricing_version": version.version_number,
        "intensive_offer": OFFER_CODE if offer else None,
        "amount": int(amount) if amount == amount.to_integral() else float(amount),
        "cart_command": command,
        "expires_at": checkout.expires_at.isoformat(),
    }
