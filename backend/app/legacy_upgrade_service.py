from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.access_service import DISCUSSION_ACCESS, discussion_access_window, review_blocks_access
from app.course_access_service import active_resource_codes
from app.models import AccountCredential, AdminAppEdit, User, UserOffer
from app.pricing_service import active_pricing_version, pricing_entry_map, amount_value
from app.product_catalog_service import product_public

OFFER_CODE = "legacy-upgrade"
STAGE_CODE = "legacy_upgrade"
PACKAGE = ("ACCESS_MASTERCLASS", "ACCESS_CALORIES", "ACCESS_RECIPES")
PRICE_CODES = {"first": "legacy.upgrade.first", "day": "legacy.upgrade.day", "standard": "legacy.upgrade.standard"}
CONFIRMED_STAGE = "owner-confirmed-upgrade"
CONFIRMED_PREFIX = "confirmed-upgrade:"
CONFIRMED_PRICES = {"masterclass": 1900, "recipes": 2900, "all": 2990, "discussion": 1500}
CONFIRMED_PRODUCTS = {
    "ACCESS_MASTERCLASS": "masterclass",
    "ACCESS_RECIPES": "recipes",
    "ACCESS_CALORIES": "calories",
    DISCUSSION_ACCESS: "discussion",
}


def confirmed_window(db: Session, user_id, *, for_update: bool = False) -> UserOffer | None:
    query = select(UserOffer).where(UserOffer.user_id == user_id, UserOffer.stage_code == CONFIRMED_STAGE)
    return db.scalar(query.with_for_update() if for_update else query)


def can_confirm_history(db: Session, user: User) -> bool:
    return (
        user.status == "active" and user.merged_into_user_id is None
        and not review_blocks_access(user) and db.get(AccountCredential, user.id) is not None
    )


def confirm_history_offer(db: Session, user: User, admin: str) -> UserOffer:
    db.refresh(user, with_for_update=True)
    if not can_confirm_history(db, user):
        raise ValueError("Нужен действующий кабинет с завершённой проверкой доступов.")
    current = confirmed_window(db, user.id, for_update=True)
    if current is not None and current.status == "active":
        return current
    now = datetime.now(timezone.utc)
    if current is None:
        current = UserOffer(user_id=user.id, stage_code=CONFIRMED_STAGE, started_at=now)
        db.add(current)
    current.status = "active"
    current.snapshot = {"prices": dict(CONFIRMED_PRICES), "confirmed_by": admin}
    db.add(AdminAppEdit(
        admin_username=admin, target_user_id=user.id, app_code="crm",
        action="confirm_account_upgrade_offer", details={"prices": dict(CONFIRMED_PRICES)},
    ))
    db.flush()
    return current


def confirmed_offer_payload(db: Session, user: User, owned: set[str] | None = None) -> dict | None:
    if user.status != "active" or user.merged_into_user_id is not None or review_blocks_access(user):
        return None
    offer = confirmed_window(db, user.id)
    if offer is None or offer.status != "active":
        return None
    owned = active_resource_codes(db, user.id) if owned is None else owned
    amounts = offer.snapshot["prices"]
    costs = {
        "ACCESS_MASTERCLASS": amounts["masterclass"],
        "ACCESS_RECIPES": amounts["recipes"] - amounts["masterclass"],
        "ACCESS_CALORIES": amounts["all"] - amounts["recipes"],
        DISCUSSION_ACCESS: amounts["discussion"],
    }
    discussion_available = DISCUSSION_ACCESS not in owned and discussion_access_window(db, user.id) is None
    cards = []
    seen = set()

    def card(code: str, items: list[str], title: str, *, discussion_variant: bool = False) -> dict:
        return {
            "code": CONFIRMED_PREFIX + code,
            "title": title,
            "items": items,
            "price": sum(costs[item] for item in items),
            "price_entry_code": None,
            "discussion_variant": discussion_variant,
            "details": [
                {"code": CONFIRMED_PRODUCTS[item], "name": product_public(db, CONFIRMED_PRODUCTS[item])["name"]}
                for item in items
            ],
        }

    tiers = (
        ("masterclass", "Обновляемый Мастер-класс", ("ACCESS_MASTERCLASS",)),
        ("recipes", "Мастер-класс и Система рецептов", ("ACCESS_MASTERCLASS", "ACCESS_RECIPES")),
        ("all", "Все три программы", ("ACCESS_MASTERCLASS", "ACCESS_RECIPES", "ACCESS_CALORIES")),
    )
    for code, title, resources in tiers:
        items = [item for item in resources if item not in owned]
        if not items or tuple(items) in seen:
            continue
        seen.add(tuple(items))
        if len(items) == 1 and items[0] != "ACCESS_MASTERCLASS":
            title = product_public(db, CONFIRMED_PRODUCTS[items[0]])["name"]
        base = card(code, items, title)
        cards.append(base)
        if discussion_available:
            cards.append(card(
                code + ":discussion", [*items, DISCUSSION_ACCESS],
                title + " с вопросами и ответами", discussion_variant=True,
            ))
    if "ACCESS_MASTERCLASS" in owned and discussion_available:
        cards.append(card("discussion", [DISCUSSION_ACCESS], product_public(db, "discussion")["name"]))
    return {
        "ok": True, "available": bool(cards), "legacy_upgrade": True, "confirmed_upgrade": True,
        "offers": cards, "expires_at": None, "focusable_product_codes": [],
        "discussion_addon": amounts["discussion"] if discussion_available else None,
    }


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def eligible(db: Session, user: User) -> bool:
    owned = active_resource_codes(db, user.id)
    if not owned.intersection({"ACCESS_MASTERCLASS_LEGACY", "ACCESS_CALORIES_LEGACY"}):
        return False
    personal = confirmed_window(db, user.id)
    return (user.status == "active" and user.merged_into_user_id is None
            and not review_blocks_access(user)
            and (personal is None or personal.status != "active")
            and not set(PACKAGE).issubset(owned))


def offer_payload(db: Session, user: User, *, start: bool, now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    empty = {"ok": True, "available": False, "offers": [], "expires_at": None, "focusable_product_codes": []}
    if not eligible(db, user):
        return empty
    empty["legacy_upgrade"] = True
    version = active_pricing_version(db)
    entries = pricing_entry_map(db, version) if version else {}
    if any(code not in entries or not entries[code].enabled for code in PRICE_CODES.values()):
        return empty
    if start:
        db.scalar(select(User).where(User.id == user.id).with_for_update())
    window = db.scalar(select(UserOffer).where(UserOffer.user_id == user.id, UserOffer.stage_code == STAGE_CODE))
    if window is None:
        if not start:
            return empty
        window = UserOffer(user_id=user.id, stage_code=STAGE_CODE, started_at=now,
                           expires_at=now + timedelta(hours=24), status="active",
                           snapshot={"source": "account_visible_offer"})
        db.add(window)
        db.flush()
    started = aware(window.started_at)
    first_end, day_end = started + timedelta(minutes=10), started + timedelta(hours=24)
    stage = "first" if now < first_end else "day" if now < day_end else "standard"
    expires = first_end if stage == "first" else day_end if stage == "day" else None
    entry, regular = entries[PRICE_CODES[stage]], entries[PRICE_CODES["standard"]]
    owned = active_resource_codes(db, user.id)
    current = []
    for code, resource in (("masterclass", "ACCESS_MASTERCLASS"), ("calories", "ACCESS_CALORIES"), ("recipes", "ACCESS_RECIPES")):
        if resource in owned or resource + "_LEGACY" in owned:
            current.append({"name": product_public(db, code)["name"],
                            "edition": "updating" if resource in owned else "non_updating"})
    details = [{"code": code, "name": product_public(db, code)["name"]}
               for code in ("masterclass", "calories", "recipes")]
    card = {"code": OFFER_CODE, "title": "Все самостоятельные программы",
            "items": list(PACKAGE), "price": amount_value(entry.sale_amount),
            "regular_price": amount_value(regular.sale_amount),
            "price_entry_code": entry.code, "details": details}
    return {"ok": True, "available": True, "legacy_upgrade": True, "stage": stage,
            "server_now": now.isoformat(), "started_at": started.isoformat(),
            "expires_at": expires.isoformat() if expires else None,
            "pricing_version_id": str(version.id), "current": current,
            "offers": [card], "focusable_product_codes": []}
