from __future__ import annotations

from app.site_links import public_site_origin

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import logging
import sqlite3
from urllib.parse import unquote
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.access_service import (
    DISCUSSION_ACCESS,
    EMAIL_RE,
    active_link,
    amount_number,
    complete_review,
    course_waits_for_consultation,
    discussion_access_window,
    create_link_token,
    grant_resources,
    link_by_token,
    resources_for_codes,
    review_blocks_access,
    user_for_email,
)
from app.account_onboarding_service import direct_credential_email_configuration_error
from app.auth import require_admin
from app.config import Settings, get_settings
from app.legacy_course_access import has_course
from app.checkout_reference import tilda_order_command
from app.client_board_records import consulted_user_ids
from app.database import get_db
from app.legal_service import (
    accept_current_legal_documents,
    legal_status_payload,
    data_consent_complete,
)
from app.models import (
    AdminAppEdit,
    OfferCheckout,
    AccountCredential,
    PersonalAccessLink,
    ReadingPosition,
    Resource,
    User,
    UserAccess,
    UserEmail,
)
from app.product_identity import purchased_products
from app.product_catalog_service import MAINTENANCE_APPS, METABOLISM_APP_TITLE, PRODUCT_CONNECTIONS, product_public
from app.recipe_service import recipes_under_maintenance
from app.course_access_service import (
    active_resource_codes,
    course_entry_unlocked,
    course_fully_unlocked,
)
from app.application_access_service import application_access_state


router = APIRouter(tags=["access-links"])
logger = logging.getLogger(__name__)

RESOURCE_PRODUCT_CODES = {
    "ACCESS_MASTERCLASS": "masterclass",
    "ACCESS_RECIPES": "recipes",
    "ACCESS_CALORIES": "calories",
    "ACCESS_STRENGTH": "training",
}


def native_user(request: Request, db: Session) -> User:
    # Imported lazily because account_auth_routes builds the native account
    # payload from this module.
    from app.account_auth_routes import require_native_user

    return require_native_user(request, db)


class LinkActionIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class LegalAcceptancesIn(LinkActionIn):
    document_codes: list[str] = Field(min_length=2, max_length=2)


class PersonalLinkResourceSettingIn(BaseModel):
    resource_code: str = Field(min_length=1, max_length=80)
    start_open: bool = True
    all_lessons_open: bool = False


class PersonalLinkCreateIn(BaseModel):
    resource_codes: list[str] = Field(min_length=1, max_length=20)
    resource_settings: list[PersonalLinkResourceSettingIn] = Field(default_factory=list, max_length=20)
    final_amount: Decimal = Field(ge=0, le=10_000_000)
    standard_amount: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    expires_days: int = Field(default=14, ge=1, le=365)
    # Legacy clients used one checkbox for every selected resource. Keep it
    # accepted until the CRM is upgraded, then prefer resource_settings.
    fully_unlocked: bool = False


class PersonalPaidLinkCreateIn(PersonalLinkCreateIn):
    email: str = Field(min_length=3, max_length=320)


def validate_personal_link_dqs(db: Session, user: User | None, resource_codes: list[str]) -> None:
    if user is None or "dqs" not in resource_codes or "ACCESS_MASTERCLASS" in resource_codes:
        return
    active = active_resource_codes(db, user.id)
    if "ACCESS_MASTERCLASS_LEGACY" in active and "ACCESS_MASTERCLASS" not in active:
        raise HTTPException(422, "Добавьте текущий Мастер-класс, чтобы предложить DQS")


def resource_link_response(
    action: str,
    *,
    target: str,
    reason_code: str | None = None,
    **values,
) -> dict:
    return {
        "ok": True,
        "target": target,
        "action": action,
        "reason_code": reason_code,
        **values,
    }


def missing_resource_offer(target: str, resource_code: str) -> dict:
    product_code = RESOURCE_PRODUCT_CODES.get(resource_code)
    if product_code is None:
        return resource_link_response(
            "unavailable", target=target, reason_code="offer_not_configured"
        )
    return resource_link_response(
        "offer",
        target=target,
        reason_code="not_owned",
        product_code=product_code,
        public_masterclass=product_code == "masterclass",
    )


def step_is_open(
    steps: list[dict],
    step_index: int,
    completed_indexes: set[int],
    *,
    fully_unlocked: bool,
) -> bool:
    if fully_unlocked or step_index in completed_indexes:
        return True
    return not any(
        index not in completed_indexes
        for index, step in enumerate(steps[:step_index])
        if not step.get("hidden", False)
        and not step.get("nested", False)
        and not step.get("locked", False)
        and step.get("required", True)
    )


def resolve_masterclass_resource_link(
    db: Session,
    user: User,
    target: str,
    step_id: str,
    settings: Settings,
) -> dict:
    from app.course_structure_service import course_context
    from app.masterclass_routes import (
        course_context_for_member, course_payload, recipe_article_parent, recipe_link_is_open,
    )

    base = course_context(db)
    found = next(
        (
            (day, index, step)
            for day, payload in base.days.items()
            for index, step in enumerate(payload.get("steps", []))
            if step.get("id") == step_id
        ),
        None,
    )
    if found is None:
        return resource_link_response(
            "unavailable", target=target, reason_code="target_not_found"
        )
    day, step_index, step = found
    parent = recipe_article_parent(base.days[day], step)
    if (step.get("hidden", False) or step.get("locked", False) or step.get("placeholder", False)
            or (step.get("nested", False) and parent is None)
            or (parent is not None and (parent.get("hidden") or parent.get("locked") or parent.get("placeholder")))):
        return resource_link_response(
            "unavailable", target=target, reason_code="target_not_published"
        )
    owned = active_resource_codes(db, user.id)
    if not has_course(owned, "ACCESS_MASTERCLASS"):
        return missing_resource_offer(target, "ACCESS_MASTERCLASS")
    member = course_context_for_member(db, user.id)
    member_step = member.days[day]["steps"][step_index]
    if member_step.get("legacyLocked"):
        return resource_link_response("locked", target=target, reason_code="legacy_upgrade_required",
                                      title="В обновляемом доступе",
                                      explanation=member_step["accessExplanation"])
    day_resource = str(base.days[day].get("accessResource") or "ACCESS_MASTERCLASS")
    if not has_course(owned, day_resource):
        return missing_resource_offer(target, day_resource)
    catalog_resource = str(parent.get("accessResource") or "") if parent else ""
    if catalog_resource and catalog_resource not in owned:
        return missing_resource_offer(target, catalog_resource)
    if recipe_link_is_open(base.days[day], step):
        return resource_link_response(
            "open", target=target, app="masterclass-course",
            params={"course_day": day, "course_material": step_id},
        )

    member = course_context_for_member(db, user.id)
    state = course_payload(db, user, settings, datetime.now(timezone.utc), member)
    day_state = state["days"][day - 1]
    if not day_state["opened"] and not day_state["can_open"]:
        return resource_link_response(
            "locked",
            target=target,
            reason_code="progress_locked",
            title="Материал пока закрыт",
            explanation="Продолжите Мастер-класс по порядку — материал откроется на своём этапе.",
            action_app="masterclass-course",
            action_label="Продолжить Мастер-класс",
        )
    steps = member.days[day].get("steps", [])
    completed = set(day_state.get("completed_steps") or [])
    if not step_is_open(
        steps,
        step_index,
        completed,
        fully_unlocked=bool(state.get("fully_unlocked")),
    ):
        return resource_link_response(
            "locked",
            target=target,
            reason_code="progress_locked",
            title="Материал пока закрыт",
            explanation="Сначала закончите предыдущие материалы этого дня.",
            action_app="masterclass-course",
            action_label="Продолжить Мастер-класс",
        )
    return resource_link_response(
        "open",
        target=target,
        app="masterclass-course",
        params={"course_day": day, "course_material": step_id},
    )


def resolve_calorie_resource_link(
    db: Session,
    user: User,
    target: str,
    step_id: str,
) -> dict:
    from app.calorie_course_material_service import article_step, material_item, publication_status
    from app.calorie_course_routes import course_payload
    from app.calorie_course_service import course_context

    context = course_context(db)
    found = next(
        (
            (stage, index, step)
            for stage, payload in context.stages.items()
            for index, step in enumerate(payload.get("steps", []))
            if step.get("id") == step_id
        ),
        None,
    )
    if found is None:
        return resource_link_response(
            "unavailable", target=target, reason_code="target_not_found"
        )
    stage, step_index, step = found
    if step.get("hidden", False) or step.get("locked", False):
        return resource_link_response(
            "unavailable", target=target, reason_code="target_not_published"
        )
    if not publication_status(db)["ready"]:
        return resource_link_response(
            "unavailable", target=target, reason_code="course_not_published"
        )
    if step.get("kind") == "article":
        article_step(context, step_id)
        if material_item(db, step_id) is None:
            return resource_link_response(
                "unavailable", target=target, reason_code="target_not_published"
            )
    owned = active_resource_codes(db, user.id)
    if not has_course(owned, "ACCESS_CALORIES"):
        return missing_resource_offer(target, "ACCESS_CALORIES")
    if course_waits_for_consultation(db, user.id, "ACCESS_CALORIES"):
        return resource_link_response(
            "locked", target=target, reason_code="consultation_required",
            title="Курс откроется после консультации",
            explanation="Напишите мне — после консультации я открою вам курс.",
        )
    if not course_entry_unlocked(db, user.id, "ACCESS_CALORIES"):
        return resource_link_response(
            "locked",
            target=target,
            reason_code="masterclass_not_completed",
            title="Курс куплен, но ещё закрыт",
            explanation="Калорийный курс откроется после завершения Мастер-класса.",
            action_app="masterclass-course",
            action_label="Продолжить Мастер-класс",
        )
    state = course_payload(db, user, datetime.now(timezone.utc), context)
    stage_state = state["stages"][stage - 1]
    if not stage_state["opened"] and not stage_state["can_open"]:
        return resource_link_response(
            "locked",
            target=target,
            reason_code="progress_locked",
            title="Материал пока закрыт",
            explanation="Продолжите курс по порядку — материал откроется на своём этапе.",
            action_app="calories-course",
            action_label="Продолжить курс",
        )
    completed = set(stage_state.get("completed_steps") or [])
    if not step_is_open(
        context.stages[stage].get("steps", []),
        step_index,
        completed,
        fully_unlocked=course_fully_unlocked(db, user.id, "ACCESS_CALORIES"),
    ):
        return resource_link_response(
            "locked",
            target=target,
            reason_code="progress_locked",
            title="Материал пока закрыт",
            explanation="Сначала закончите предыдущие материалы этого этапа.",
            action_app="calories-course",
            action_label="Продолжить курс",
        )
    return resource_link_response(
        "open",
        target=target,
        app="calories-course",
        params={"calories_stage": stage, "calories_material": step_id},
    )


def aware_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def matching_link(
    db: Session, token: str, user: User, *, for_update: bool = False
) -> tuple[PersonalAccessLink, User]:
    link = link_by_token(db, token, for_update=for_update)
    if link is None:
        raise HTTPException(404, "Персональная ссылка не найдена")
    if user.id != link.user_id:
        raise HTTPException(403, "Эта ссылка создана для другого личного кабинета")
    if link.status in {"claimed", "paid"}:
        return link, user
    if not active_link(link):
        raise HTTPException(410, "Срок действия персональной ссылки закончился")
    return link, user


def link_payload(db: Session, link: PersonalAccessLink, user: User) -> dict:
    resources = resources_for_codes(db, list(link.resource_codes or []))
    email = db.scalar(
        select(UserEmail.email_normalized)
        .where(UserEmail.user_id == user.id)
        .order_by(UserEmail.is_primary.desc(), UserEmail.created_at.asc())
        .limit(1)
    ) or ""
    standard = amount_number(link.standard_amount)
    final = amount_number(link.final_amount)
    return {
        "ok": True,
        "mode": link.mode,
        "status": link.status,
        "email": email,
        "resources": [
            {
                "code": code,
                "name": resources[code].name,
                "start_open": (link.start_modes or {}).get(code, "open") == "open",
                "unlock_mode": (link.unlock_modes or {}).get(code, "paced"),
            }
            for code in link.resource_codes
        ],
        "standard_amount": standard,
        "final_amount": final,
        "saving": amount_number(link.standard_amount - link.final_amount)
        if link.standard_amount is not None
        else None,
        "expires_at": link.expires_at.isoformat() if link.expires_at else None,
    }


@router.get("/api/access/status")
def access_status(request: Request, db: Session = Depends(get_db)) -> dict:
    user = native_user(request, db)
    return {
        "ok": True,
        "state": "review_required" if review_blocks_access(user) else "ready",
        "review_status": user.access_review_status,
        "message": (
            "Исторические покупки требуют проверки. Напишите мне."
            if review_blocks_access(user)
            else "Доступы проверены"
        ),
    }


def account_product_definitions(db: Session) -> list[dict]:
    definitions = []
    for account_code, catalog_code in (
        ("masterclass", "masterclass"), ("recipes", "recipes"),
        ("calories", "calories"), ("strength", "training"),
        ("recordings", "recordings"), ("consultation", "consultation"),
        ("discussion", "discussion"),
    ):
        definition = product_public(db, catalog_code)
        definition["account_code"] = account_code
        if account_code == "calories":
            from app.calorie_course_material_service import publication_status

            definition["ready"] = publication_status(db)["ready"]
        if definition.get("maintenance"):
            definition["ready"] = False
        definitions.append(definition)
    return definitions


def account_courses(definitions: list[dict], owned: set[str], legal_required: bool) -> list[dict]:
    courses = []
    has_masterclass = has_course(owned, "ACCESS_MASTERCLASS")
    for definition in definitions:
        code = definition["account_code"]
        has_access = has_course(owned, definition["resource"])
        maintenance = bool(definition.get("maintenance"))
        courses.append({
            "code": code,
            "product_code": definition["code"],
            "title": definition["name"],
            "summary": definition.get("account_description") or definition["description"],
            "resource": definition["resource"],
            "catalog_status": definition["status"],
            "owned": has_access,
            "access_edition": "non_updating" if has_access and definition["resource"] not in owned else "updating",
            "maintenance": maintenance,
            "ready": definition["ready"],
            "state": "maintenance" if maintenance else "available" if has_access and definition["ready"] else "preparing" if has_access else "not_owned",
            "app": definition["app"] if has_access and definition["ready"] and not legal_required else None,
            # Before the first Masterclass purchase every closed product is an
            # entry point to the three base tariffs. Once it is owned, the
            # participant sees the focused add-on offer for the product instead.
            "purchase_mode": (
                "public_masterclass_tariffs"
                if not has_masterclass and not has_access and not maintenance
                else None
            ),
        })
    return courses


APPLICATION_PREVIEW_RESOURCE = "ACCESS_APPLICATION_PREVIEW"


def account_applications(
    owned: set[str],
    legal_required: bool,
    *,
    metabolism_unlocked: bool = False,
    dqs_revealed: bool = False,
    application_states: dict[str, dict] | None = None,
    recipes_user_id: uuid.UUID | None = None,
    metabolism_title: str = METABOLISM_APP_TITLE,
) -> list[dict]:
    preview_enabled = APPLICATION_PREVIEW_RESOURCE in owned
    definitions = (
        ("dqs", "Система оценки качества питания", "Оценивайте рацион по продуктовым категориям и наблюдайте изменения.", "dqs", "dqs", True),
        ("strength", "Дневник силовых тренировок", "Записывайте тренировки и следите за прогрессом.", "strength", "strength", True),
        ("recipes", "Калькулятор и каталог рецептов", "Считайте блюда и сохраняйте подходящие рецепты.", "recipes", "recipes", True),
        ("metabolism", metabolism_title, "Оценивайте расход энергии и сравнивайте три варианта расчёта.", "metabolism", "metabolism", True),
    )
    application_states = application_states or {}
    result = [
        {
            "code": code,
            "title": title,
            "summary": summary,
            "resource": resource,
            "owned": bool(application_states.get(code, {}).get("entitled", resource in owned)),
            "maintenance": app in MAINTENANCE_APPS,
            "ready": (ready or preview_enabled) and app not in MAINTENANCE_APPS,
            "state": "maintenance" if app in MAINTENANCE_APPS else "available" if application_states.get(code, {}).get("start_open", resource in owned) and (ready or preview_enabled) else "entitled_locked" if application_states.get(code, {}).get("entitled", resource in owned) else "not_owned",
            "app": app if application_states.get(code, {}).get("start_open", resource in owned) and (ready or preview_enabled) and not legal_required and app not in MAINTENANCE_APPS else None,
        }
        for code, title, summary, resource, app, ready in definitions
    ]
    metabolism = next(item for item in result if item["code"] == "metabolism")
    metabolism_state = application_states.get("metabolism", {})
    metabolism["owned"] = bool(metabolism_state.get("entitled", "ACCESS_CALORIES" in owned))
    metabolism["unlock_after_masterclass"] = True
    metabolism["state"] = "available" if metabolism["owned"] and metabolism_unlocked else "masterclass_locked" if metabolism["owned"] else "not_owned"
    metabolism["app"] = "metabolism" if metabolism["owned"] and metabolism_unlocked and not legal_required else None
    if "ACCESS_CALORIES_LEGACY" in owned and not owned.intersection({"ACCESS_CALORIES", "ACCESS_RECIPES"}):
        next(item for item in result if item["code"] == "recipes").update(owned=False, state="not_owned", app=None,
            summary="Доступен после перехода на обновляемый доступ.")
    if recipes_under_maintenance(recipes_user_id):
        next(item for item in result if item["code"] == "recipes").update(
            maintenance=True, ready=False, state="maintenance", app=None,
        )
    dqs = next(item for item in result if item["code"] == "dqs")
    if dqs["owned"] and not dqs_revealed:
        dqs.update({
            "state": "entitled_locked",
            "app": None,
            "summary": "Куплено. Откроется в четвёртом дне Мастер-класса.",
            "action_app": "masterclass-course",
            "action_label": "Продолжить Мастер-класс",
            "can_resend_link": False,
        })
    elif dqs["owned"]:
        dqs.update({
            "summary": "Ваш дневник качества питания.",
            "action_label": "Открыть DQS",
            "can_resend_link": not legal_required,
        })
    return result


def transferred_course_needs_review(db: Session, user_id: uuid.UUID, owned: set[str]) -> bool:
    missing = {
        code for code in ("ACCESS_MASTERCLASS", "ACCESS_CALORIES")
        if not has_course(owned, code)
    }
    if not missing:
        return False
    paused = {
        str(access_id) for access_id in db.scalars(
            select(UserAccess.id).join(Resource, UserAccess.resource_id == Resource.id).where(
                UserAccess.user_id == user_id,
                UserAccess.source == "tilda_members_legacy",
                UserAccess.paused_at.is_not(None),
                UserAccess.revoked_at.is_(None),
                Resource.code.in_(missing),
            )
        )
    }
    if not paused:
        return False
    return any(access_id in paused for access_id in db.scalars(
        select(AdminAppEdit.details["access_id"].as_string()).where(
            AdminAppEdit.target_user_id == user_id,
            AdminAppEdit.app_code == "crm",
            AdminAppEdit.action == "pause_tilda_unpaid_update",
        )
    ))



def consultation_followup_status(user_id: uuid.UUID, purchases: list[dict]) -> str | None:
    try:
        if user_id in consulted_user_ids([user_id]):
            return "completed"
    except (HTTPException, sqlite3.Error):
        logger.warning("Consultation completion status unavailable for account")
    return "paid" if any(p.get("product_code") == "MASTERCLASS_CONSULT" for p in purchases) else None


def account_payload(email: str, db: Session, *, progress_user_id: uuid.UUID | None = None, managed_view: bool = False) -> dict:
    from app.legacy_upgrade_service import (
        confirmed_buyer_uses_staged_offers, confirmed_offer_payload, confirmed_window,
    )

    user = user_for_email(db, email)
    definitions = account_product_definitions(db)
    if user is None or review_blocks_access(user):
        return {
            "ok": True,
            "state": "review_required",
            "review_status": "unknown" if user is None else user.access_review_status,
            "message": (
                "Аккаунт пока не связан с покупками. Если вы уже что-то приобретали, напишите мне и укажите email личного кабинета."
                if user is None
                else "Нужно уточнить ваши прежние покупки. Напишите мне и укажите email личного кабинета."
            ),
            "legal": None if user is None else legal_status_payload(db, user.id),
            "courses": account_courses(definitions, set(), False),
            "applications": account_applications(set(), False, metabolism_title=product_public(db, "metabolism_app")["name"]),
            "legacy_portal": {"available": False, "url": "/members/"},
        }

    now = datetime.now(timezone.utc)
    owned = set(
        db.scalars(
            select(Resource.code)
            .join(UserAccess, UserAccess.resource_id == Resource.id)
            .where(
                UserAccess.user_id == user.id,
                UserAccess.revoked_at.is_(None),
                UserAccess.paused_at.is_(None),
                UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now),
                Resource.status == "active",
            )
        )
    )
    from app.pricing_service import has_minimal_masterclass_purchase, paid_minimal_masterclass_amount

    purchases = purchased_products(db, user.id)
    from app.loyalty_offers import status_payload, window_for

    loyalty = status_payload(window_for(db, user, include_pending=True)) if progress_user_id == user.id else None
    personal = confirmed_offer_payload(db, user, owned) if progress_user_id == user.id else None
    confirmed = (confirmed_window(db, user.id)
                 if personal is None and progress_user_id == user.id and "ACCESS_MASTERCLASS" in owned else None)
    confirmed_follow_up = bool(confirmed and confirmed.status == "active"
                               and confirmed_buyer_uses_staged_offers(db, user.id))
    legal = legal_status_payload(db, user.id)
    legal["required"] = bool(owned) and legal["required"]
    masterclass_purchase = next(
        (item for item in purchases if str(item.get("product_code") or "").startswith("MASTERCLASS_")),
        None,
    )
    application_states = {
        code: application_access_state(db, user.id, code)
        for code in ("dqs", "strength", "metabolism")
    }
    calories_unlocked = progress_user_id == user.id and course_entry_unlocked(
        db, user.id, "ACCESS_CALORIES"
    )
    training_unlocked = progress_user_id == user.id and course_entry_unlocked(
        db, user.id, "ACCESS_STRENGTH"
    )
    courses = account_courses(definitions, owned, legal["required"])
    for item in courses:
        code = item["code"]
        if personal is not None and not item["owned"]:
            item["purchase_mode"] = None
        if code == "masterclass" and masterclass_purchase:
            item["tariff"] = masterclass_purchase["tariff"]
        if code == "consultation" and progress_user_id == user.id:
            followup = consultation_followup_status(user.id, purchases)
            if followup:
                item["consultation_followup"] = followup
        if (
            code in {"calories", "strength"} and item["owned"]
            and item["ready"] and not item["maintenance"]
            and course_waits_for_consultation(db, user.id, item["resource"])
        ):
            item["state"] = "consultation_locked"
            item["app"] = None
            continue
        if code == "calories" and item["owned"] and not calories_unlocked and not item["maintenance"]:
            item["state"] = "masterclass_locked"
            item["app"] = None
            item["unlock_after_masterclass"] = True
        if (
            code == "strength"
            and item["owned"]
            and item["ready"]
            and not training_unlocked
            and not item["maintenance"]
        ):
            item["state"] = "masterclass_locked"
            item["app"] = None
            item["unlock_after_masterclass"] = True
    return {
        "ok": True,
        "state": "ready",
        "review_status": user.access_review_status,
        "transferred_course_needs_review": progress_user_id == user.id
        and transferred_course_needs_review(db, user.id, owned),
        "email": email.strip().lower(),
        "legal": legal,
        "purchased_products": purchases,
        "personal_loyalty": loyalty,
        "masterclass_upgrade_available": (
            bool(loyalty and loyalty["status"] == "active") or
            personal is None and "ACCESS_MASTERCLASS" in owned
            and (confirmed_follow_up or has_minimal_masterclass_purchase(purchases)
                 or paid_minimal_masterclass_amount(db, user.id) is not None)
            and (
                not {"ACCESS_RECIPES", "ACCESS_CALORIES", "ACCESS_CONSULTATION"}.issubset(owned)
                or DISCUSSION_ACCESS not in owned and discussion_access_window(db, user.id) is None
            )
        ),
        "courses": courses,
        "applications": account_applications(
            owned,
            legal["required"],
            metabolism_unlocked=progress_user_id == user.id and bool(application_states["metabolism"]["start_open"]),
            dqs_revealed=bool(application_states["dqs"]["start_open"]),
            application_states=application_states,
            recipes_user_id=progress_user_id if not managed_view and progress_user_id == user.id else None,
            metabolism_title=product_public(db, "metabolism_app")["name"],
        ),
        "legacy_portal": {
            "available": personal["available"] if personal is not None else bool(
                {"ACCESS_MASTERCLASS_LEGACY", "ACCESS_CALORIES_LEGACY"} & owned
            ),
            "confirmed_upgrade": personal is not None,
            "url": "/members/",
        },
    }


@router.get("/api/account")
def account_catalog(email: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """Universal Members Area home; Tilda supplies identity, PostgreSQL supplies data."""
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER, native_session_user

    session_user = native_session_user(request, db)
    return account_payload(email, db, progress_user_id=session_user.id if session_user else None,
                           managed_view=bool(request.headers.get(ACCOUNT_VIEW_HEADER)))


@router.post("/api/account/legacy-offer/show")
def show_legacy_offer(request: Request, db: Session = Depends(get_db)) -> dict:
    from app.legacy_upgrade_service import confirmed_offer_payload, offer_payload
    user = native_user(request, db)
    personal = confirmed_offer_payload(db, user)
    if personal is not None:
        return personal
    payload = offer_payload(db, user, start=True)
    db.commit()
    return payload


@router.get("/api/account/resource-link")
def resolve_account_resource_link(
    target: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Resolve a stable course material key without treating the URL as access."""
    user = native_user(request, db)
    normalized = target.strip()
    if len(normalized) > 180 or ":" not in normalized:
        raise HTTPException(422, "Некорректная ссылка на материал")
    course_code, step_id = normalized.split(":", 1)
    if not course_code or not step_id:
        raise HTTPException(422, "Некорректная ссылка на материал")
    if course_code == "masterclass-21":
        return resolve_masterclass_resource_link(db, user, normalized, step_id, settings)
    if course_code == "calories":
        return resolve_calorie_resource_link(db, user, normalized, step_id)
    if course_code == "recipes":
        from app.recipe_course_routes import resolve_course_user
        from app.recipe_course_service import course_manifest, material_position

        if "ACCESS_RECIPES" not in active_resource_codes(db, user.id):
            return missing_resource_offer(normalized, "ACCESS_RECIPES")
        resolve_course_user(request, db)
        found = material_position(course_manifest(db), step_id)
        if found is None or found[2]["locked"]:
            return resource_link_response(
                "unavailable",
                target=normalized,
                reason_code="target_not_published",
            )
        return resource_link_response(
            "open",
            target=normalized,
            app="recipes-course",
            params={"recipes_section": found[0], "recipes_material": step_id},
        )
    return resource_link_response(
        "unavailable", target=normalized, reason_code="course_not_registered"
    )


class ReadingBlock(BaseModel):
    index: int = Field(ge=0, le=10000)
    fingerprint: str = Field(pattern=r"^[0-9a-z]{1,7}$")


class ReadingPositionIn(BaseModel):
    version: int = Field(ge=0)
    position: ReadingBlock | None


def reading_position_user(request: Request, db: Session, target: str, settings: Settings) -> User:
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER, native_session_actor, primary_email

    if request.headers.get(ACCOUNT_VIEW_HEADER):
        raise HTTPException(403, "Недоступно в режиме просмотра клиента")
    user = native_session_actor(request, db)
    if target == "intensive:onepage" and user is None:
        from app.intensive_web_access import session_identity

        identity = session_identity(request, settings.app_auth_secret)
        if identity is not None:
            user = db.get(User, identity[0])
    if user is None or user.merged_into_user_id is not None or user.status != "active":
        raise HTTPException(401, "Требуется вход")
    scope = (sha256(user.id.bytes).hexdigest() if target == "intensive:onepage"
             else primary_email(db, user.id))
    if not scope or unquote(request.headers.get("X-Reading-Account", "")) != scope:
        raise HTTPException(409, "reading_account_changed")
    if target == "intensive:onepage":
        return user
    if len(target) > 180 or ":" not in target:
        raise HTTPException(404)
    course, step = target.split(":", 1)
    if course == "masterclass-21":
        result = resolve_masterclass_resource_link(db, user, target, step, settings)
    elif course == "calories":
        result = resolve_calorie_resource_link(db, user, target, step)
    else:
        raise HTTPException(404)
    if result["action"] != "open":
        raise HTTPException(404)
    return user


def reading_position_payload(row: ReadingPosition | None) -> dict:
    if row is None:
        return {"version": 0, "position": None, "saved_at": 0}
    saved_at = row.saved_at
    if saved_at.tzinfo is None:
        saved_at = saved_at.replace(tzinfo=timezone.utc)
    position = row.position if datetime.now(timezone.utc) - saved_at < timedelta(days=3) else None
    return {"version": row.version, "position": position, "saved_at": int(saved_at.timestamp() * 1000)}


@router.get("/api/account/reading-position")
def read_reading_position(
    target: str, request: Request, response: Response,
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
) -> dict:
    user = reading_position_user(request, db, target, settings)
    response.headers["Cache-Control"] = "no-store"
    return reading_position_payload(db.get(ReadingPosition, (user.id, target)))


@router.put("/api/account/reading-position")
def write_reading_position(
    target: str, body: ReadingPositionIn, request: Request, response: Response,
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
) -> dict:
    user = reading_position_user(request, db, target, settings)
    key = (user.id, target)
    values = {
        "position": body.position.model_dump() if body.position is not None else None,
        "version": body.version + 1,
        "saved_at": datetime.now(timezone.utc),
    }
    if body.version == 0:
        db.add(ReadingPosition(user_id=user.id, target=target, **values))
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            if db.get(ReadingPosition, key) is None:
                raise
            raise HTTPException(409, "reading_position_changed") from exc
    else:
        updated = db.execute(update(ReadingPosition).where(
            ReadingPosition.user_id == user.id,
            ReadingPosition.target == target,
            ReadingPosition.version == body.version,
        ).values(**values))
        if updated.rowcount != 1:
            raise HTTPException(409, "reading_position_changed")
    row = db.get(ReadingPosition, key)
    payload = reading_position_payload(row)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return payload


@router.post("/api/account/legal-acceptances")
def accept_account_legal_documents(
    body: LegalAcceptancesIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    user = user_for_email(db, body.email)
    if user is None:
        raise HTTPException(404, "Аккаунт пока не связан с CRM")
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    try:
        accept_current_legal_documents(
            db,
            user.id,
            body.document_codes,
            source="tilda_members_area",
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.commit()
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER, native_session_user

    session_user = native_session_user(request, db)
    return account_payload(body.email, db, progress_user_id=session_user.id if session_user else None,
                           managed_view=bool(request.headers.get(ACCOUNT_VIEW_HEADER)))


@router.post("/api/access/registration-seen")
def registration_seen(
    body: LinkActionIn,
    db: Session = Depends(get_db),
) -> dict:
    user = user_for_email(db, body.email)
    if user is None:
        return {"ok": True, "state": "unknown"}
    if user.access_review_status == "waiting_registration":
        user.access_review_status = "pending"
        user.tilda_access_status = "pending"
        db.commit()
    return {"ok": True, "state": "review_required" if review_blocks_access(user) else "ready"}


@router.get("/api/access-links/{token}")
def personal_link(token: str, request: Request, db: Session = Depends(get_db)) -> dict:
    link, user = matching_link(db, token, native_user(request, db))
    return link_payload(db, link, user)


@router.post("/api/access-links/{token}/claim")
def claim_personal_link(token: str, body: LinkActionIn, request: Request, db: Session = Depends(get_db)) -> dict:
    link, user = matching_link(db, token, native_user(request, db), for_update=True)
    if link.mode != "free":
        raise HTTPException(409, "Это платное предложение")
    if link.status == "claimed":
        return link_payload(db, link, user)
    grant_resources(
        db,
        user,
        list(link.resource_codes or []),
        source="personal_free_link",
        unlock_modes=dict(link.unlock_modes or {}),
        start_modes=dict(link.start_modes or {}),
    )
    complete_review(user, "Права подтверждены персональной бесплатной ссылкой Сергея")
    link.status = "claimed"
    link.resolved_at = datetime.now(timezone.utc)
    db.commit()
    return link_payload(db, link, user)


@router.post("/api/access-links/{token}/checkout")
def personal_link_checkout(token: str, body: LinkActionIn, request: Request, db: Session = Depends(get_db)) -> dict:
    link, user = matching_link(db, token, native_user(request, db), for_update=True)
    if not data_consent_complete(db, user.id):
        raise HTTPException(403, "Сначала подтвердите согласие на обработку данных в личном кабинете")
    if link.mode != "paid":
        raise HTTPException(409, "Это бесплатная ссылка")
    if link.status == "paid":
        return {"ok": True, "status": "paid"}
    checkout = db.get(OfferCheckout, link.checkout_id) if link.checkout_id else None
    now = datetime.now(timezone.utc)
    if checkout is None or checkout.status != "pending" or aware_utc(checkout.expires_at) <= now:
        link_expires = aware_utc(link.expires_at)
        checkout = OfferCheckout(
            user_id=user.id,
            offer_code=f"personal:{link.id}",
            title="Персональное предложение Сергея",
            items=list(link.resource_codes or []),
            amount=link.final_amount,
            expires_at=min(link_expires, now + timedelta(hours=2)) if link_expires else now + timedelta(hours=2),
        )
        db.add(checkout)
        db.flush()
        link.checkout_id = checkout.id
    command = tilda_order_command(
        "Персональное предложение", checkout.id, checkout.amount
    )
    db.commit()
    return {"ok": True, "cart_command": command, "expires_at": checkout.expires_at.isoformat()}


@router.post("/admin/api/users/{user_id}/confirmed-upgrade")
def enable_confirmed_upgrade(
    user_id: uuid.UUID,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    from app.legacy_upgrade_service import confirm_history_offer

    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(404, "Пользователь не найден")
    try:
        confirm_history_offer(db, user, admin)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return {"ok": True}


@router.post("/admin/api/users/{user_id}/personal-access-links")
def create_personal_link(
    user_id: uuid.UUID,
    body: PersonalLinkCreateIn,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(404, "Пользователь не найден")
    email = db.scalar(
        select(UserEmail.email_normalized)
        .where(UserEmail.user_id == user.id)
        .order_by(UserEmail.is_primary.desc(), UserEmail.created_at.asc())
        .limit(1)
    )
    if not email:
        raise HTTPException(422, "У этого человека нет email для персональной ссылки")
    validate_personal_link_dqs(db, user, body.resource_codes)
    settings_by_code = {item.resource_code: item for item in body.resource_settings}
    if len(settings_by_code) != len(body.resource_settings):
        raise HTTPException(422, "Один продукт нельзя указывать в ссылке дважды")
    if any(item.all_lessons_open and not item.start_open for item in body.resource_settings):
        raise HTTPException(422, "Нельзя открыть все уроки у закрытого для старта курса")
    if settings_by_code and set(settings_by_code) != set(body.resource_codes):
        raise HTTPException(422, "Настройки ссылки должны быть заданы для каждого выбранного продукта")
    resources = resources_for_codes(db, body.resource_codes)
    token, token_hash = create_link_token()
    mode = "free" if body.final_amount == 0 else "paid"
    unlock_modes = {
        code: (
            "fully_unlocked"
            if (settings_by_code.get(code).all_lessons_open if settings_by_code else body.fully_unlocked)
            else "paced"
        )
        for code in resources
    }
    start_modes = {
        code: "open" if (settings_by_code.get(code).start_open if settings_by_code else True) else "auto"
        for code in resources
    }
    url = f"{settings.personal_access_page_url}?access_token={token}"
    names = ", ".join(resources[code].name for code in body.resource_codes)
    if mode == "free":
        message_template = f"Для вас подготовлен бесплатный доступ: {names}. Откройте ссылку из своего личного кабинета: {{personal_link}}"
    else:
        price = amount_number(body.final_amount)
        discount = ""
        if body.standard_amount is not None and body.standard_amount > body.final_amount:
            discount = f" Обычная стоимость — {amount_number(body.standard_amount)} ₽."
        message_template = f"Для вас подготовлено персональное предложение: {names}.{discount} Итоговая стоимость — {price} ₽. Открыть и оплатить: {{personal_link}}"
    telegram_text = message_template.replace("{personal_link}", url)
    link = PersonalAccessLink(
        user_id=user.id,
        target_email_original=email,
        target_email_normalized=email,
        token_hash=token_hash,
        mode=mode,
        resource_codes=list(resources),
        unlock_modes=unlock_modes,
        start_modes=start_modes,
        standard_amount=body.standard_amount,
        final_amount=body.final_amount,
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.expires_days),
        created_by=admin,
        telegram_text=message_template,
    )
    db.add(link)
    db.add(
        AdminAppEdit(
            admin_username=admin,
            target_user_id=user.id,
            app_code="crm",
            action="create_personal_access_link",
            details={
                "mode": mode,
                "resource_codes": list(resources),
                "start_modes": start_modes,
                "unlock_modes": unlock_modes,
                "final_amount": str(body.final_amount),
            },
        )
    )
    db.commit()
    return {"ok": True, "url": url, "telegram_text": telegram_text, "mode": mode}


@router.post("/admin/api/personal-access-links")
def create_paid_personal_link(
    body: PersonalPaidLinkCreateIn,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Prepare a direct paid offer without creating an account before payment."""
    email = body.email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(422, "Введите корректный email")
    target_user = user_for_email(db, email)
    validate_personal_link_dqs(db, target_user, body.resource_codes)
    if body.final_amount <= 0:
        raise HTTPException(422, "Для оплаты укажите сумму больше нуля")
    needs_initial_password = target_user is None or db.get(AccountCredential, target_user.id) is None
    if needs_initial_password and direct_credential_email_configuration_error(settings):
        raise HTTPException(409, "Почта для нового аккаунта пока не настроена")
    settings_by_code = {item.resource_code: item for item in body.resource_settings}
    if len(settings_by_code) != len(body.resource_settings):
        raise HTTPException(422, "Один продукт нельзя указывать в ссылке дважды")
    if any(item.all_lessons_open and not item.start_open for item in body.resource_settings):
        raise HTTPException(422, "Нельзя открыть все уроки у закрытого для старта курса")
    if settings_by_code and set(settings_by_code) != set(body.resource_codes):
        raise HTTPException(422, "Настройки ссылки должны быть заданы для каждого выбранного продукта")
    resources = resources_for_codes(db, body.resource_codes)
    unlock_modes = {
        code: "fully_unlocked" if settings_by_code.get(code).all_lessons_open else "paced"
        for code in resources
    }
    start_modes = {
        code: "open" if settings_by_code.get(code).start_open else "auto"
        for code in resources
    }
    token, token_hash = create_link_token()
    names = ", ".join(resources[code].name for code in body.resource_codes)
    price = amount_number(body.final_amount)
    discount = (
        f" Обычная стоимость — {amount_number(body.standard_amount)} ₽."
        if body.standard_amount is not None and body.standard_amount > body.final_amount
        else ""
    )
    url = f"{public_site_origin()}/access-links/{token}"
    message_template = (
        f"Для вас подготовлено персональное предложение: {names}.{discount} "
        f"Итоговая стоимость — {price} ₽. Оплатить: {{personal_link}}"
    )
    db.add(PersonalAccessLink(
        user_id=target_user.id if target_user is not None else None,
        target_email_original=body.email.strip(),
        target_email_normalized=email,
        token_hash=token_hash,
        mode="paid",
        resource_codes=list(resources),
        unlock_modes=unlock_modes,
        start_modes=start_modes,
        standard_amount=body.standard_amount,
        final_amount=body.final_amount,
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.expires_days),
        created_by=admin,
        telegram_text=message_template,
    ))
    db.commit()
    return {
        "ok": True,
        "url": url,
        "telegram_text": message_template.replace("{personal_link}", url),
        "mode": "paid",
        "existing_account": target_user is not None,
    }


@router.get("/admin/api/personal-access-links")
def list_active_paid_personal_links(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    rows = list(
        db.scalars(
            select(PersonalAccessLink)
            .where(PersonalAccessLink.mode == "paid", PersonalAccessLink.status == "active")
            .order_by(PersonalAccessLink.created_at.desc())
            .limit(30)
        )
    )
    return {
        "links": [
            {
                "id": str(item.id),
                "email": item.target_email_normalized,
                "resources": item.resource_codes,
                "final_amount": amount_number(item.final_amount),
                "expires_at": item.expires_at.isoformat() if item.expires_at else None,
                "created_at": item.created_at.isoformat(),
                "checkout_started": item.checkout_id is not None,
            }
            for item in rows
        ]
    }


@router.post("/admin/api/personal-access-links/{link_id}/cancel")
def cancel_paid_personal_link(
    link_id: uuid.UUID,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    link = db.get(PersonalAccessLink, link_id)
    if link is None or link.mode != "paid":
        raise HTTPException(404, "Персональное предложение не найдено")
    if link.status != "active":
        raise HTTPException(409, "Это предложение уже нельзя отменить")
    link.status = "cancelled"
    link.resolved_at = datetime.now(timezone.utc)
    if link.user_id is not None:
        db.add(
            AdminAppEdit(
                admin_username=admin,
                target_user_id=link.user_id,
                app_code="crm",
                action="cancel_personal_access_link",
                details={"personal_access_link_id": str(link.id)},
            )
        )
    db.commit()
    return {"ok": True, "status": link.status}


@router.get("/admin/api/users/{user_id}/personal-access-links")
def list_personal_links(
    user_id: uuid.UUID,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    from app.legacy_upgrade_service import can_confirm_history, confirmed_window

    user = db.get(User, user_id)
    upgrade = confirmed_window(db, user_id)
    rows = list(
        db.scalars(
            select(PersonalAccessLink)
            .where(PersonalAccessLink.user_id == user_id)
            .order_by(PersonalAccessLink.created_at.desc())
        )
    )
    return {
        "confirmed_upgrade_enabled": upgrade is not None and upgrade.status == "active",
        "confirmed_upgrade_eligible": user is not None and can_confirm_history(db, user),
        "links": [
            {
                "id": str(item.id),
                "mode": item.mode,
                "status": item.status,
                "resources": item.resource_codes,
                "final_amount": amount_number(item.final_amount),
                "created_at": item.created_at.isoformat(),
                "expires_at": item.expires_at.isoformat() if item.expires_at else None,
                "telegram_text": item.telegram_text,
            }
            for item in rows
        ]
    }
