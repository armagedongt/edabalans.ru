"""Manually assigned, finite personal offers for returning Masterclass members."""
from datetime import datetime, timedelta, timezone
from itertools import combinations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access_service import course_start_is_open, discussion_access_window, review_blocks_access
from app.course_access_service import active_resource_codes
from app.masterclass_offer_catalog import DIGITAL_OFFER_PRODUCT_CODES, bundle_detail, partial_bundle_copy
from app.models import OfferCheckout, Payment, User, UserOffer
from app.payment_metrics import CONFIRMED_PAYMENT_STATUSES


STAGE = "personal_loyalty"
PREFIX = "loyalty:"
DURATION = timedelta(hours=72)
LIFETIME_DISCUSSION_NOTE = "Доступ к разделу «Обсуждения» по этому предложению — бессрочный (обычный срок — 30 дней)."
SELF_PRODUCTS = (*DIGITAL_OFFER_PRODUCT_CODES, "discussion")


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def total_price(count):
    return 0 if not count else 1499 + (count - 1) * 1000


def eligible(db: Session, user: User) -> bool:
    return (user.status == "active" and user.merged_into_user_id is None
            and not review_blocks_access(user)
            and "ACCESS_MASTERCLASS" in active_resource_codes(db, user.id)
            and course_start_is_open(db, user.id, "ACCESS_MASTERCLASS"))


def stored_window(db: Session, user_id):
    return db.scalar(select(UserOffer).where(UserOffer.user_id == user_id, UserOffer.stage_code == STAGE))


def window_for(db: Session, user: User, *, include_pending=False):
    row = stored_window(db, user.id)
    if row is None or not eligible(db, user):
        return None
    if row.status == "pending" and include_pending:
        return row
    if row.status == "active" and row.expires_at and utc(row.expires_at) > datetime.now(timezone.utc):
        return row
    return None


def assign(db: Session, user: User, *, discussion_lifetime: bool = False):
    from fastapi import HTTPException

    db.scalar(select(User).where(User.id == user.id).with_for_update())
    if not eligible(db, user):
        raise HTTPException(409, "Для акции нужен действующий обновляемый Мастер-класс")
    row = stored_window(db, user.id)
    if row is None:
        row = UserOffer(user_id=user.id, stage_code=STAGE, status="pending",
                        started_at=datetime.now(timezone.utc), snapshot={"prices": [total_price(n) for n in range(1, 6)],
                                                                         "discussion_lifetime": discussion_lifetime})
        db.add(row)
        db.flush()
    return row


def start(db: Session, user: User):
    if not eligible(db, user):
        return None
    row = db.scalar(select(UserOffer).where(UserOffer.user_id == user.id, UserOffer.stage_code == STAGE).with_for_update())
    if row is not None and row.status == "pending":
        row.started_at = datetime.now(timezone.utc)
        row.expires_at = row.started_at + DURATION
        row.status = "active"
        db.commit()
    return row


def status_payload(row):
    if row is None:
        return None
    active = row.expires_at is not None and utc(row.expires_at) > datetime.now(timezone.utc)
    return {"status": "pending" if row.status == "pending" else "active" if active else "expired",
            "expires_at": utc(row.expires_at).isoformat() if row.expires_at else None,
            "discussion_lifetime": has_lifetime_discussion(row)}


def campaign_code(row):
    return f"{PREFIX}{row.id}:"


def has_lifetime_discussion(row):
    return bool(row and row.snapshot.get("discussion_lifetime") is True)


def lifetime_discussion_for_checkout(db: Session, checkout: OfferCheckout | None) -> bool:
    if checkout is None or "discussion" not in checkout.items or not checkout.offer_code.startswith(PREFIX):
        return False
    row = stored_window(db, checkout.user_id)
    return has_lifetime_discussion(row) and checkout.offer_code.startswith(campaign_code(row))


def cards_for(db, user, row, owned, products, catalog, focus, consultation_allowed, ordinary_consultation):
    # The catalog and entitlement state determine what can actually be sold.
    candidates = [code for code in SELF_PRODUCTS
                  if products[code]["status"] == "active"
                  and (entry := catalog.get(f"product.{code}")) is not None and entry.enabled]
    owned = set(owned)
    if discussion_access_window(db, user.id) is not None:
        owned.add(products["discussion"]["resource"])
    missing = [code for code in candidates if products[code]["resource"] not in owned]
    acquired = set()
    credit = 0
    for checkout, payment in db.execute(select(OfferCheckout, Payment).join(Payment, Payment.id == OfferCheckout.payment_id).where(
            OfferCheckout.user_id == user.id, OfferCheckout.offer_code.startswith(campaign_code(row)),
            Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES), Payment.amount_is_estimated.is_(False),
            Payment.amount == OfferCheckout.amount, Payment.currency == "RUB")):
        items = set(checkout.items) & set(SELF_PRODUCTS)
        still_owned = {code for code in items if products[code]["resource"] in owned}
        if still_owned:
            acquired.update(still_owned)
            credit += int(payment.amount) * len(still_owned) // len(items)
    prices = row.snapshot["prices"]
    def level(count):
        return prices[count - 1] if count else 0
    credit = min(credit, level(len(acquired)))
    cards = []
    for count in range(1, len(missing) + 1):
        for combination in combinations(missing, count):
            if focus and focus not in combination:
                continue
            code = combination[0]
            single = count == 1
            price = level(len(acquired) + count) - credit
            cards.append({"code": campaign_code(row) + "+".join(combination),
                          "composition": "single" if single else "bundle",
                          "title": products[code]["name"] if single else partial_bundle_copy(list(combination), products)["title"],
                          "description": products[code]["description"] if single else "",
                          "details": [bundle_detail(item, products) for item in combination],
                          "items": list(combination), "price": price,
                          **({"access_note": LIFETIME_DISCUSSION_NOTE} if "discussion" in combination and has_lifetime_discussion(row) else {}),
                          "standard_price": sum(int(catalog[f"product.{item}"].sale_amount) for item in combination),
                          "price_entry_code": f"product.{code}" if single else None})
    focusable = list(missing)
    if consultation_allowed:
        focusable.append("consultation")
        if not focus or focus == "consultation":
            cards.append(ordinary_consultation)
    return cards, focusable
