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

from app.access_service import DISCUSSION_ACCESS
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
from app.models import OfferCheckout, Payment, PriceEntry, PricingVersion, User
from app.payment_metrics import CONFIRMED_PAYMENT_STATUSES
from app.masterclass_offer_rules import OFFER_STAGE_DURATIONS, pricing_stage_guides
from app.masterclass_offer_catalog import MIN_CONSULTATION_PRICE
from app.pricing_service import (
    CONSULT_TARIFF_CODE,
    STANDARD_TARIFF_CODE,
    STAGED_UPSELL_BUNDLES,
    STAGED_UPSELL_STAGES,
    STAGED_OFFER_LABELS,
    STAGED_DEFAULT_OFFERS,
    STAGED_OFFER_SETTINGS,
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
from app.product_catalog_service import PRODUCT_CONNECTIONS, catalog_index, product_public, tariff_public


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
    partial_bundles: StrictBool | None = Field(default=None, deprecated=True)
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
    from app.loyalty_offers import PREFIX

    for entry, offer, amount, count in counted:
        if offer.startswith(PREFIX):
            continue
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
    products, tariffs = catalog_index(db)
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
        "stage_course_defaults": STAGED_DEFAULT_OFFERS,
        # Keep the array for pricing tabs opened before the shared rules were deployed.
        "stage_account_defaults": [],
        "stage_editor": {str(version.id): staged_editor_content(pricing_entry_map(db, version)) for version in versions},
        "partial_bundles": {},  # Compatibility with pricing tabs opened before the automatic rule.
        "bundle_products": {
            staged_upsell_code(stage, key): list(bundle)
            for stage in STAGED_UPSELL_STAGES
            for key, bundle in STAGED_UPSELL_BUNDLES.items()
        },
        "versions": serialized,
        "product_names": {code: product["fullName"] for code, product in products.items()},
        "tariff_names": {code: tariff["name"] for code, tariff in tariffs.items()},
        "offer_preview_products": [
            {"code": code, "name": item["fullName"], "short_name": item["shortName"], "status": item["status"],
             "resource": PRODUCT_CONNECTIONS.get(code, {}).get("resource")}
            for code, item in products.items()
        ],
        "offer_preview_tariffs": {code: item["products"] for code, item in tariffs.items()},
        "active_revision": next((version["revision"] for version in serialized if version["status"] == "active"), None),
        "draft_revision": next((version["revision"] for version in serialized if version["status"] == "draft"), None),
    }


class PricingOfferPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owned: list[str] = Field(default_factory=list, max_length=50)
    surface: Literal["account", "course", "both"] = "account"
    version: uuid.UUID | None = None
    tariff: Literal["MASTERCLASS_BASIC", "MASTERCLASS_RECIPES", "MASTERCLASS_CONSULT"] | None = None
    stage_offers: dict[str, dict[str, StageOfferEdit]] = Field(default_factory=dict, max_length=5)
    partial_bundles: StrictBool | None = Field(default=None, deprecated=True)
    preview_stage: Literal["early", "second", "review", "last_week", "standard"] | None = None
    product_prices: dict[str, Decimal] = Field(default_factory=dict, max_length=30)
    tariff_prices: dict[str, Decimal] = Field(default_factory=dict, max_length=3)


def pricing_preview_catalog(db: Session, body: PricingOfferPreview):
    if body.version is None:
        if body.stage_offers or body.product_prices or body.tariff_prices:
            raise HTTPException(422, "Выберите версию цен")
        return None
    version = db.get(PricingVersion, body.version)
    if version is None:
        raise HTTPException(404, "Версия цен не найдена")
    rows = pricing_entry_map(db, version)
    for section, prices in (("products", body.product_prices), ("site_tariffs", body.tariff_prices)):
        for code, amount in prices.items():
            row = rows.get(code)
            minimum = MIN_CONSULTATION_PRICE if code == "product.consultation" else 0
            if (row is None or row.section != section or not amount.is_finite()
                    or not minimum <= amount <= 10_000_000 or amount != round(amount, 2)):
                raise HTTPException(422, "Недопустимая цена для предпросмотра")
            copied = PriceEntry(**{column.key: getattr(row, column.key) for column in PriceEntry.__table__.columns})
            copied.sale_amount = amount
            rows[code] = copied

    for stage, edits in body.stage_offers.items():
        if stage not in STAGED_UPSELL_STAGES or set(edits) - STAGED_OFFER_LABELS.keys():
            raise HTTPException(422, "Неизвестная позиция допродажи")
        if any(key in {"consultation", "full"} and edit.price is not None and edit.price < MIN_CONSULTATION_PRICE
               for key, edit in edits.items()):
            raise HTTPException(422, f"Цена предложения с консультацией — от {MIN_CONSULTATION_PRICE} ₽")

    for stage, edits in body.stage_offers.items():
        code = f"upsell.{stage}.single"
        row = rows.get(code)
        if row is None:
            raise HTTPException(422, "В версии отсутствуют цены этапа")
        # A transient copy keeps preview changes out of the database session.
        copied = PriceEntry(**{column.key: getattr(row, column.key) for column in PriceEntry.__table__.columns})
        metadata = dict(row.metadata_json or {})
        metadata[STAGED_OFFER_SETTINGS] = {
            key: value.model_dump(exclude_none=True)
            for key, value in edits.items() if value.show is not None or value.price is not None
        }
        copied.metadata_json = metadata
        rows[code] = copied
    return version, rows


@router.post("/admin/api/pricing/offer-preview")
def admin_pricing_offer_preview(
    body: PricingOfferPreview,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.masterclass_routes import build_offers
    from app.masterclass_offer_catalog import offer_products

    products, tariffs = catalog_index(db)
    if set(body.owned) - products.keys():
        raise HTTPException(422, "Неизвестный продукт")
    catalog = pricing_preview_catalog(db, body)
    purchased = set(body.owned)
    if body.tariff:
        purchased.update(tariffs.get(body.tariff, {}).get("products", ()))
    resources = {"ACCESS_MASTERCLASS"} if body.surface != "both" else set()
    offers_by_code = offer_products(db)
    for code in purchased:
        resource = (offers_by_code.get(code) or PRODUCT_CONNECTIONS.get(code, {})).get("resource")
        if resource:
            resources.add(resource)
    if body.tariff and catalog is not None:
        tariff_entry = next((entry for entry in catalog[1].values()
                             if entry.section == "site_tariffs" and entry.product_code == body.tariff), None)
        if tariff_entry is not None:
            resources.update(tariff_entry.resource_codes or ())
    if "ACCESS_MASTERCLASS" not in resources:
        if body.preview_stage:
            raise HTTPException(422, "Выберите входной тариф")
        return {"stages": [{"stage": stage, "offers": []} for stage in STAGED_UPSELL_STAGES]}

    course_placements = {
        "early": "day-1-offer", "second": "recipes-part-2-gate", "review": "closing-review",
        "last_week": "post-review", "standard": "day-21-offer",
    }

    def calculate(stage, placement, focus=None, *, include_content=False):
        return build_offers(
            db, None, placement, stage_override=stage, owned_resources_override=resources,
            use_pricing_catalog=settings.pricing_catalog_enabled or catalog is not None, readonly=True,
            tariff_override=body.tariff, focus_product_code=focus, include_catalog_content=include_content, pricing_preview=catalog,
        )

    if body.preview_stage:
        placement = course_placements[body.preview_stage] if body.surface == "course" else "offers-hub"
        return {"offer": calculate(body.preview_stage, placement, include_content=True)}

    stages = []
    for stage in STAGED_UPSELL_STAGES:
        cards = {}

        def add(items, surface):
            for card in items:
                code = card["code"]
                key = (code, card["price"], tuple(card["items"]))
                matrix_key = "full" if code == "upgrade:consultation" else code.partition(":")[2]
                match = cards.setdefault(key, {
                    "code": code, "matrix_key": matrix_key, "title": card["title"], "amount": card["price"],
                    "items": [products[item]["fullName"] if item in products else item for item in card["items"]],
                    "surfaces": [],
                })
                if surface not in match["surfaces"]:
                    match["surfaces"].append(surface)

        if body.surface in {"course", "both"}:
            add(calculate(stage, course_placements[stage])["offers"], "course")
        if body.surface in {"account", "both"}:
            account = calculate(stage, "offers-hub")
            add(account["offers"], "account")
            if body.surface == "account":
                for focus in account.get("focusable_product_codes", []):
                    add(calculate(stage, "offers-hub", focus)["offers"], "account")
        stages.append({"stage": stage, "offers": list(cards.values())})
    return {"stages": stages}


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
    # Validate every row before changing any value.
    for item in body.entries:
        row = rows[item.code]
        row.regular_amount = item.regular_amount
        row.compare_at_amount = item.compare_at_amount
        row.sale_amount = item.sale_amount
        row.enabled = item.enabled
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


def site_tariff_benefits(tariff: dict) -> list[dict[str, str]]:
    """One benefit list for the homepage and the first purchase screen in the account."""
    code = tariff["code"]
    benefits = [{"icon": "book", "text": "Основная программа Мастер-класса"}]
    if code not in {"site.masterclass.recipes", "site.masterclass.consult"}:
        return benefits

    benefits.append({"icon": "pot", "text": "Система рецептов"})
    if tariff.get("group_start_date"):
        benefits.append({"icon": "chat", "text": "Общий чат участников — лично отвечаю на вопросы каждый день"})
    else:
        benefits.append({"icon": "grid", "text": "Каталог приёмов пищи"})

    consultation = code == "site.masterclass.consult"
    if DISCUSSION_ACCESS in (tariff.get("resource_codes") or []):
        text = "Раздел «Обсуждения»"
        if not consultation:
            text += ". Читайте ответы на чужие вопросы и задавайте свои."
        benefits.append({"icon": "chat", "text": text})
    if consultation:
        if not tariff.get("course_support_amount"):
            benefits.append({"icon": "chat", "text": "Ответы на вопросы во время прохождения программы"})
        benefits.extend([
            {"icon": "clipboard", "text": "Индивидуальная консультация и разбор дневника в конце программы"},
            {"icon": "gift", "text": "Тёплые слова поддержки в подарок"},
        ])
    return benefits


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
                    if DISCUSSION_ACCESS in (entry.resource_codes or []) else None
                ),
            }
        )
    for tariff in entries:
        tariff["benefits"] = site_tariff_benefits(tariff)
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
