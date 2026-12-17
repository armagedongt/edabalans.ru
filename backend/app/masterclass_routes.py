from __future__ import annotations

from copy import deepcopy
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import re
import secrets
import uuid
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.app_service import AppAccessError, primary_email, require_user_resource, resolve_user_for_resource
from app.access_service import DISCUSSION_ACCESS, course_start_is_open, discussion_access_window
from app.dqs_access_service import DQS_REVEAL_EVENT_KEY, require_dqs_revealed
from app.account_auth_routes import require_native_user
from app.app_auth import create_placement_token, require_placement
from app.auth import require_admin
from app.config import Settings, get_settings
from app.checkout_reference import tilda_order_command
from app.database import get_db
from app.course_structure_lock import StructureAction, check_structure
from app.course_access_service import active_resource_codes, course_fully_unlocked
from app.questionnaire_person_service import PERSON_FIELDS, normalize_person_answer, person_parameters
from app.course_material_service import published_materials
from app.models import (
    MasterclassDayProgress, MasterclassEvent, MasterclassNotification, MasterclassTestProfile,
    MasterclassStepProgress, MessengerAccount, MessengerLinkToken, OfferCheckout, OfferStage,
    QuestionnaireAnswer, QuestionnaireRun, Resource, User, UserAccess, UserEmail, UserOffer,
    UserCoursePolicy, Payment,
    PriceEntry,
    PricingVersion,
)
from app.masterclass_feedback import KINDS, eligible_payment, pending_pulse, should_block_completion, store_feedback, validated_answers
from app.masterclass_offer_catalog import (
    ACTIVE_OFFER_PRESENTATION,
    DIGITAL_OFFER_PRODUCT_CODES,
    MIN_CONSULTATION_PRICE,
    OFFER_CARD_COPY,
    SITE_SHORT_OFFER_PRESENTATION,
    bundle_detail,
    offer_products,
    partial_bundle_copy,
    staged_masterclass_cards,
)
from app.masterclass_offer_rules import (
    EMBED_PLACEMENTS,
    OFFER_STAGE_ADMIN_RULES,
    OFFER_STAGE_DURATIONS,
    PASSIVE_OFFER_PLACEMENTS,
    STAGE_BY_PLACEMENT,
    WINDOW_START_EVENTS,
    WINDOW_START_PLACEMENTS,
)
from app.pricing_service import (
    MASTERCLASS_UPGRADE_TIERS, active_pricing_version, has_minimal_masterclass_purchase,
    masterclass_upgrade_amounts, paid_minimal_masterclass_amount, pricing_entry_map,
    staged_upsell_enabled,
)
from app.product_identity import CONFIRMED_PAYMENT_STATUSES, purchased_products
from app.product_catalog_service import catalog_index, product_public, tariff_public
from app.public_site_content_service import read_public_site_article
from app.course_structure_service import (
    CourseContext,
    course_context,
    course_context_for_user,
    effective_required_step_ids,
    active_course_version,
)

router = APIRouter(prefix="/api/masterclass", tags=["masterclass"])
COURSE_VIDEO_DIR = Path("/srv/edabalans-media/masterclass")

ONBOARDING_QUESTIONS = [
    ("parameters", "Параметры", "Рост, вес, возраст. Расскажите, как менялся ваш вес за последние шесть месяцев. В каком весе вы хотели бы быть через полгода?"),
    ("main_request", "Главный запрос, с которым вы пришли", "Какие у вас основные жалобы и что вы хотите изменить? Это максимально открытый вопрос — расскажите о том, что «болит» конкретно у вас и как вы хотите, чтобы мой Мастер-класс и консультация после него помогли именно вам. Одни приходят сбросить килограммы, другие — стать здоровее за счёт качественного питания, третьи хотят оптимизировать рацион для достижения спортивных целей."),
    ("work", "Работа", "Расскажите, чем вы занимаетесь на работе, хотя бы в категориях сидячая/не сидячая, но любые подробности приветствуются. Какой у вас график, во сколько встаёте и ложитесь, как добираетесь до работы и обратно, как проводите выходные?"),
    ("training", "Тренировки", "Есть ли они в вашей жизни прямо сейчас — за последний месяц? Если да, сколько часов в неделю, силовые это или кардио, какой у вас опыт и какова основная цель тренировок: функциональное долголетие, нарастить мышцы, потратить калории или за компанию? Главное — нравится ли вам процесс или вы занимаетесь из-под палки?"),
    ("medical", "Медицинские ограничения", "Если есть медицинские диагнозы, которые могут влиять на ограничения в питании, расскажите о них. Возможно, есть непереносимость каких-то продуктов. Этот вопрос помогает мне определить границы нашего взаимодействия и не выходить за пределы моих немедицинских услуг, чтобы диагностика, лечение и медицинские назначения оставались в компетенции профильного врача."),
    ("wellbeing", "Оцените состояние", "Оцените состояние кожи, волос, ногтей, ЖКТ — есть ли регулярные спазмы, тяжесть и прочее, — общей энергии по ходу дня и добавьте любые другие субъективные комментарии о здоровье."),
    ("habits", "Вредные привычки", "Алкоголь, курение, любые зависимости. Можно ответить коротко или развёрнуто."),
    ("diet_strengths", "Слабые и сильные стороны питания", "Какие слабые и сильные стороны в своём питании и организации питания вы сейчас замечаете?"),
    ("food_budget", "Расходы на питание", "Сколько примерно вы тратите в месяц на еду и продукты питания в расчёте на одного взрослого человека — от покупки хлеба и жвачки до ресторанов и попкорна в кино?"),
    ("outside_food", "Еда вне дома", "Как часто вы покупаете еду вне дома — сколько раз в неделю? Имеются в виду основные приёмы пищи, а не небольшой пирожок или мороженое. Готовите ли вы самостоятельно или за это отвечают другие члены семьи? Любите ли вы готовить?"),
    ("calorie_history", "Опыт подсчёта калорий", "Вы когда-то раньше считали калории? Как долго, какую калорийность держали, насколько похудели и было ли это тяжело? Расскажите о своём опыте."),
    ("diet_history", "Диеты и подходы", "Какие диеты или подходы в питании и похудении вы пробовали раньше и каковы были результаты?"),
    ("courses_history", "Другие программы", "Есть ли опыт прохождения других курсов, программ или марафонов по похудению? Что вы оттуда почерпнули, если опыт был позитивным, и что не понравилось, если он был негативным?"),
    ("mentoring", "Опыт наставничества", "Был ли опыт работы один на один с наставником в сфере здоровья: тренером, нутрициологом, диетологом, психологом или психотерапевтом? Что больше всего понравилось в сотрудничестве?"),
    ("reading_history", "Как долго вы меня читаете", "Давно ли вы на меня подписаны? Неделя, две, пару месяцев или уже пару лет?"),
    ("attribution", "Откуда вы обо мне узнали", "Вы пришли с Пикабу, с Ютуба, по рекомендации от друзей или по случайной рекламе в интернете?"),
    ("content_reason", "Какой материал вас зацепил", "Какой пост, видео или отдельная мысль из открытого канала вас больше всего зацепили и почему вы выбрали мой подход к похудению?"),
]

CLOSING_QUESTIONS = [
    ("diet_changes", "Как менялось питание", "Вы сохраняли привычное питание первую неделю или начали менять его раньше?"),
    ("new_discoveries", "Что стало новым", "Что открыло глаза или оказалось особенно важным?"),
    ("applied", "Что удалось применить", "Какие советы уже закрепились в вашем питании?"),
    ("resistance", "Что не подошло", "Что попробовали, но не пошло или вызвало сопротивление?"),
    ("focus", "Главная зона внимания", "Какая часть питания сейчас отстаёт и требует внимания на разборе?"),
    ("questions", "Вопросы к разбору", "Какие теоретические и практические вопросы вы хотите обсудить?"),
    ("weighing", "Взвешивания", "Убедились ли вы, что заполнили данные взвешиваний?"),
    ("consultation_format", "Формат разбора", "Голосовые сообщения или звонок? Если звонок — укажите удобные дни и время."),
]

CURRENT_DIET_QUESTIONS = [
    ("whole_grains", "Цельнозерновые крупы и хлеб", ""),
    ("vegetables", "Овощи", ""),
    ("fruits_berries", "Фрукты и ягоды", ""),
    ("greens", "Зелень", ""),
    ("legumes", "Бобовые", ""),
    ("nuts_seeds", "Орехи и семена", ""),
    ("animal_proteins", "Мясо, птица, рыба, яйца", ""),
    ("dairy", "Молочные продукты", ""),
    ("plant_oils", "Растительные масла", ""),
    ("animal_fats", "Сливочное масло и животные жиры", ""),
    ("sweets", "Сладости и десерты", ""),
    ("snacks_fast_food", "Снеки и фастфуд", ""),
    ("convenience_foods", "Полуфабрикаты", ""),
    ("sugary_drinks", "Сладкие напитки", ""),
    ("alcohol", "Алкоголь", ""),
    ("water_unsweetened", "Вода и несладкие напитки", ""),
]

COURSE_APP_EVENTS = {
    "dqs": "dqs_opened",
    "recipes-part-1": "recipes_part_1_opened",
    "recipes-part-2": "recipes_part_2_opened",
    "closing-review": "closing_review_opened",
}
COURSE_ACTIVITY_EVENTS = {
    "masterclass_day_opened",
    "masterclass_article_completed",
    "task_opened",
    "task_acknowledged",
    "masterclass_day_completed",
    "dqs_opened",
    "recipes_part_1_opened",
    "recipes_part_2_opened",
    "closing_review_opened",
}
DEFAULT_COURSE_TIMEZONE = "Europe/Moscow"
NEXT_DAY_LOCAL_HOUR = 6


def aware_utc(value: datetime | None) -> datetime | None:
    if value is None: return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class AnswerIn(BaseModel):
    email: str
    question_code: str = Field(min_length=1, max_length=80)
    answer_text: str = Field(default="", max_length=30000)


class RunActionIn(StructureAction):
    email: str
    timezone_name: str = Field(default=DEFAULT_COURSE_TIMEZONE, min_length=1, max_length=64)


class AppRevealIn(StructureAction):
    email: str
    day: int = Field(ge=1, le=365)
    step_index: int = Field(ge=0, le=999)
    placement: str | None = Field(default=None, max_length=80)


class CourseCheckIn(StructureAction):
    email: str
    checked: bool


class FeedbackPulseIn(StructureAction):
    email: str
    answers: dict


class EventIn(BaseModel):
    email: str
    event_type: str = Field(min_length=1, max_length=80)
    event_key: str = Field(min_length=1, max_length=160)
    placement: str | None = Field(default=None, max_length=80)


class MessengerLinkIn(BaseModel):
    email: str
    platform: str = Field(pattern="^(telegram|max)$")


class MessengerPreferenceIn(BaseModel):
    email: str
    platform: str = Field(pattern="^(telegram|max)$")


class MessengerDeliveryIn(BaseModel):
    email: str
    platform: str = Field(pattern="^(telegram|max)$")


class CheckoutIn(BaseModel):
    email: str
    placement: str
    placement_token: str = Field(min_length=20, max_length=4096)
    offer_code: str


class AccountOfferCheckoutIn(BaseModel):
    email: str
    offer_code: str
    focus_product_code: str = Field(min_length=1, max_length=40)


class StageUpdateIn(BaseModel):
    duration_hours: int | None = Field(default=None, ge=1, le=24 * 365)
    single: int = Field(ge=0, le=1_000_000)
    consultation: int | None = Field(default=None, ge=0, le=1_000_000)
    bundle: dict[str, int]


class AdminOfferPreviewIn(BaseModel):
    stage_code: str = Field(pattern="^(early|second|review|last_week|standard)$")
    placement: str = Field(min_length=1, max_length=80)
    owned_product_codes: list[str] = Field(default_factory=list, max_length=5)
    tariff_name: str = Field(default="Базовый", max_length=120)
    remaining_hours: int | None = Field(default=None, ge=0, le=168)


class TestProfileIn(BaseModel):
    email: str
    enabled: bool = True
    day_interval_seconds: int = Field(default=20, ge=1, le=3600)
    notification_delay_seconds: int = Field(default=10, ge=1, le=3600)


def test_profile(db: Session, user_id: uuid.UUID) -> MasterclassTestProfile | None:
    profile = db.get(MasterclassTestProfile, user_id)
    return profile if profile and profile.enabled else None


def course_timezone(value: str | None) -> tuple[str, ZoneInfo]:
    name = (value or DEFAULT_COURSE_TIMEZONE).strip()
    if not name or len(name) > 64:
        name = DEFAULT_COURSE_TIMEZONE
    try:
        return name, ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        return DEFAULT_COURSE_TIMEZONE, ZoneInfo(DEFAULT_COURSE_TIMEZONE)


def next_local_unlock_at(
    progress: MasterclassDayProgress,
    now: datetime,
) -> datetime:
    _, local_timezone = course_timezone(progress.timezone_name)
    opened_date = aware_utc(progress.first_opened_at).astimezone(local_timezone).date()
    reference = aware_utc(progress.completed_at) if progress.completed_at else aware_utc(now)
    reference_date = reference.astimezone(local_timezone).date()
    study_date = max(opened_date, reference_date)
    local_unlock = datetime.combine(
        study_date + timedelta(days=1),
        time(hour=NEXT_DAY_LOCAL_HOUR),
        tzinfo=local_timezone,
    )
    return local_unlock.astimezone(timezone.utc)


def scheduled_unlock_at(
    db: Session,
    user_id: uuid.UUID,
    progress: MasterclassDayProgress,
    now: datetime,
) -> datetime:
    profile = test_profile(db, user_id)
    if profile:
        return aware_utc(progress.first_opened_at) + timedelta(
            seconds=profile.day_interval_seconds
        )
    return next_local_unlock_at(progress, now)


def masterclass_fully_unlocked(db: Session, user_id: uuid.UUID) -> bool:
    from app.legacy_course_access import course_resource
    return course_fully_unlocked(db, user_id, course_resource(access_codes(db, user_id), "ACCESS_MASTERCLASS"))


def notification_due(db: Session, user_id: uuid.UUID, normal: datetime) -> datetime:
    profile = test_profile(db, user_id)
    return datetime.now(timezone.utc) + timedelta(seconds=profile.notification_delay_seconds) if profile else normal


def unopened_day_reminder_due(
    db: Session,
    user_id: uuid.UUID,
    progress: MasterclassDayProgress,
    now: datetime,
) -> datetime:
    profile = test_profile(db, user_id)
    if profile:
        return now + timedelta(seconds=profile.notification_delay_seconds)
    unlock_at = scheduled_unlock_at(db, user_id, progress, now)
    _, local_timezone = course_timezone(progress.timezone_name)
    local_day = unlock_at.astimezone(local_timezone).date()
    return datetime.combine(local_day, time(hour=18), tzinfo=local_timezone).astimezone(timezone.utc)


def resolve_masterclass_user(
    request: Request,
    db: Session,
    email: str,
    settings: Settings,
    *,
    allow_before_group_start: bool = False,
    require_legal_acceptance: bool = True,
) -> User:
    from app.course_structure_lock import lock_course
    lock_course(db, "masterclass-21")
    try:
        user = require_user_resource(
            db,
            require_native_user(request, db),
            ("ACCESS_MASTERCLASS", "ACCESS_MASTERCLASS_LEGACY"),
            require_legal_acceptance=require_legal_acceptance,
        )
        from app.legacy_course_access import course_resource
        if not course_start_is_open(db, user.id, course_resource(access_codes(db, user.id), "ACCESS_MASTERCLASS")):
            raise AppAccessError("Мастер-класс пока закрыт по условиям доступа")
        # Updating the native session may commit and release the first transaction lock.
        lock_course(db, "masterclass-21")
        if not allow_before_group_start:
            now = datetime.now(timezone.utc)
            starts = purchased_group_start(db, user.id, now)
            if starts is not None and now < starts:
                raise HTTPException(403, detail={"reason": "group_not_started", "unlock_at": starts.isoformat()})
        return user
    except AppAccessError as exc:
        raise HTTPException(403, str(exc)) from exc


def course_step_kinds(context: CourseContext, day: int) -> list[str]:
    if day not in context.days:
        raise HTTPException(404, "masterclass day not found")
    return [
        step["kind"]
        for step in context.days[day].get("steps", [])
        if not step.get("hidden", False) and not step.get("nested", False)
    ]


def day_access_allowed(day_payload: dict, owned_resources: set[str]) -> bool:
    resource = day_payload.get("accessResource")
    return not resource or resource in owned_resources


def recipe_article_parent(day_payload: dict, step: dict) -> dict | None:
    """Find the paid catalog converted from the existing part-2 application.

    The earlier day-7 selection keeps its independent publication contract.
    Children inherit the catalog's existing resource, never a URL permission.
    """
    if step.get("kind") != "article" or step.get("contentKind") == "tutorial":
        return None
    parent = step
    if step.get("nested"):
        parent = next((item for item in day_payload.get("steps", [])
                       if item.get("id") == step.get("parentStepId")), None)
    if (not parent or parent.get("kind") != "article" or parent.get("nested")
            or parent.get("code") != "recipes-part-2"):
        return None
    return parent


def recipe_link_is_open(day_payload: dict, step: dict) -> bool:
    """Отдельный рецепт читается по ссылке независимо от расписания каталога."""
    parent = recipe_article_parent(day_payload, step)
    return bool(step.get("nested") and parent
                and not any(step.get(flag) or parent.get(flag)
                            for flag in ("hidden", "locked", "placeholder")))


def manifest_for_resources(manifest: dict, owned_resources: set[str]) -> dict:
    result = deepcopy(manifest)
    for day in result.get("days", []):
        if day_access_allowed(day, owned_resources):
            day["accessDenied"] = False
            protected = [(step, recipe_article_parent(day, step))
                         for step in day.get("steps", [])]
            for step, parent in protected:
                if parent is None:
                    continue
                if parent.get("hidden") or parent.get("locked") or parent.get("placeholder"):
                    if step.get("nested"):
                        step.update(hidden=True, locked=True)
                    continue
                resource = parent.get("accessResource")
                if resource and resource not in owned_resources:
                    if step.get("nested"):
                        step.update(hidden=True, locked=True)
                    else:
                        # Restore the existing purchase application for non-buyers.
                        step.update(kind="recipes-part-2", accessGate=True)
            continue
        access_code = str(day["accessCode"])
        gate_placement = f"{access_code}-gate"
        visible = [
            step for step in day.get("steps", []) if not step.get("hidden", False)
        ]
        for step in visible:
            step["hidden"] = True
        gate = next(
            (
                step
                for step in day.get("steps", [])
                if step.get("kind") == "offer"
                and step.get("placement") == gate_placement
            ),
            None,
        )
        if gate is None and visible:
            gate = visible[0]
        if gate is not None:
            gate_event = gate.get("event") or (
                f"{access_code.replace('-', '_')}_offer_opened"
            )
            gate.update(
                hidden=False,
                locked=False,
                required=False,
                accessGate=True,
                kind="offer",
                placement=gate_placement,
                event=gate_event,
                title=day.get("accessGateTitle") or "Приобрести доступ",
                label=day.get("accessGateTitle") or "Приобрести доступ",
                summary="",
            )
            gate.pop("code", None)
            gate.pop("contentAsset", None)
            gate.pop("contentKind", None)
        day["accessDenied"] = True
    return result


def course_context_for_member(db: Session, user_id: uuid.UUID) -> CourseContext:
    from app.legacy_course_access import legacy_masterclass_manifest
    base = course_context_for_user(db, user_id)
    owned = access_codes(db, user_id)
    manifest = manifest_for_resources(legacy_masterclass_manifest(base.manifest, owned), owned)
    days = {int(day["number"]): day for day in manifest["days"]}
    return CourseContext(
        revision=base.revision,
        manifest=manifest,
        days=days,
        last_day=base.last_day,
        checks={number: list(day.get("checks", [])) for number, day in days.items()},
        apps={
            number: step["kind"]
            for number, day in days.items()
            for step in day.get("steps", [])
            if not step.get("hidden", False)
            and step["kind"]
            in {"dqs", "recipes-part-1", "recipes-part-2", "closing-review"}
        },
        offers={
            number: (step["placement"], step["event"])
            for number, day in days.items()
            for step in day.get("steps", [])
            if not step.get("hidden", False) and step["kind"] == "offer"
        },
        content_files=base.content_files,
    )


def current_required_step_ids(
    context: CourseContext, day: int, owned_resources: set[str] | None = None
) -> list[str]:
    if day not in context.days:
        raise HTTPException(404, "masterclass day not found")
    if owned_resources is not None and not day_access_allowed(
        context.days[day], owned_resources
    ):
        return []
    return [
        step["id"]
        for step in context.days[day].get("steps", [])
        if not step.get("hidden", False)
        and not step.get("nested", False)
        and not step.get("locked", False)
        and step.get("required", True)
    ]


def course_event(
    db: Session,
    user_id: uuid.UUID,
    event_key: str,
    event_type: str,
    *,
    placement: str | None = None,
    details: dict | None = None,
) -> MasterclassEvent:
    details = dict(details or {})
    detail_day = details.get("day")
    context = course_context(db)
    if detail_day in context.days and "day_title" not in details:
        details["day_title"] = context.days[detail_day]["title"]
    event = db.scalar(
        select(MasterclassEvent).where(
            MasterclassEvent.user_id == user_id,
            MasterclassEvent.event_key == event_key,
        )
    )
    if not event:
        event = MasterclassEvent(
            user_id=user_id,
            event_key=event_key,
            event_type=event_type,
            placement=placement,
            details=details,
        )
        db.add(event)
        db.flush()
        if event_type in COURSE_ACTIVITY_EVENTS:
            db.execute(
                update(MasterclassNotification)
                .where(
                    MasterclassNotification.user_id == user_id,
                    MasterclassNotification.notification_kind == "course_stalled_72h",
                    MasterclassNotification.status == "pending",
                )
                .values(status="skipped", error_message="newer course activity recorded")
            )
            queue_notification(
                db,
                user_id,
                event,
                "course_stalled_72h",
                notification_due(db, user_id, datetime.now(timezone.utc) + timedelta(hours=72)),
                "tpl_postpurchase_tempo_late",
                payload={
                    "day": details.get("day"),
                    "day_title": details.get("day_title"),
                    "step_index": details.get("step_index"),
                },
            )
    return event


def day_progress(
    db: Session, user_id: uuid.UUID, day: int
) -> MasterclassDayProgress | None:
    return db.scalar(
        select(MasterclassDayProgress).where(
            MasterclassDayProgress.user_id == user_id,
            MasterclassDayProgress.day_number == day,
        )
    )


def purchased_group_start(
    db: Session, user_id: uuid.UUID, now: datetime,
    resource_codes: tuple[str, ...] = ("ACCESS_MASTERCLASS", "ACCESS_MASTERCLASS_LEGACY"),
) -> datetime | None:
    sources = list(db.execute(
        select(UserAccess.id, Payment.raw_payload)
        .join(Resource, Resource.id == UserAccess.resource_id)
        .outerjoin(Payment, Payment.id == UserAccess.source_payment_id)
        .where(UserAccess.user_id == user_id,
               Resource.code.in_(resource_codes),
               Resource.status == "active", UserAccess.revoked_at.is_(None),
               UserAccess.paused_at.is_(None),
               UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now))
    ))
    dates = []
    for _, payload in sources:
        starts = (payload or {}).get("group_start_at")
        if not starts:
            return None
        dates.append(datetime.fromisoformat(starts))
    return min(dates, default=None)


def course_day_unlock_at(
    db: Session, user_id: uuid.UUID, day: int, now: datetime
) -> datetime | None:
    if day == 1:
        return purchased_group_start(db, user_id, now)
    previous = day_progress(db, user_id, day - 1)
    if not previous:
        return None
    return scheduled_unlock_at(db, user_id, previous, now)


def course_day_can_open(
    db: Session, user_id: uuid.UUID, day: int, now: datetime
) -> tuple[bool, str | None, datetime | None]:
    starts = purchased_group_start(db, user_id, now) if day == 1 or masterclass_fully_unlocked(db, user_id) else None
    if starts is not None and now < starts:
        return False, "timer", starts
    if masterclass_fully_unlocked(db, user_id):
        return True, None, None
    day_payload = course_context(db).days.get(day, {})
    day_resource = str(day_payload.get("accessResource") or "")
    if (
        day_resource
        and day_resource in active_resource_codes(db, user_id)
        and course_fully_unlocked(db, user_id, day_resource)
    ):
        return True, None, None
    if day == 1:
        return True, None, None
    previous = day_progress(db, user_id, day - 1)
    if not previous:
        return False, "previous_day_not_opened", None
    unlock_at = scheduled_unlock_at(db, user_id, previous, now)
    if not previous.completed_at:
        return False, "previous_day_not_completed", unlock_at
    if now < unlock_at:
        return False, "timer", unlock_at
    return True, None, unlock_at


def open_course_day(
    db: Session,
    user: User,
    context: CourseContext,
    day: int,
    now: datetime,
    timezone_name: str = DEFAULT_COURSE_TIMEZONE,
) -> MasterclassDayProgress:
    course_step_kinds(context, day)
    existing = day_progress(db, user.id, day)
    if existing:
        return existing
    allowed, reason, unlock_at = course_day_can_open(db, user.id, day, now)
    if not allowed:
        detail = {"reason": reason}
        if unlock_at:
            detail["unlock_at"] = unlock_at.isoformat()
        raise HTTPException(409, detail=detail)
    normalized_timezone, _ = course_timezone(timezone_name)
    progress = MasterclassDayProgress(
        user_id=user.id,
        day_number=day,
        first_opened_at=now,
        timezone_name=normalized_timezone,
        structure_revision_no=context.revision.version_no,
        required_step_ids=current_required_step_ids(context, day),
        required_check_ids=[
            item["id"]
            for item in context.checks[day]
            if not item.get("hidden", False) and item.get("required", True)
        ],
        checkmarks={},
    )
    db.add(progress)
    db.flush()
    course_event(
        db,
        user.id,
        f"course:day:{day}:opened",
        "masterclass_day_opened",
        details={"day": day},
    )
    if day == 1:
        version = active_pricing_version(db)
        if version and staged_upsell_enabled(pricing_entry_map(db, version)):
            offer_stage(db, user, "day-1-offer", staged=True)
    return progress


def completed_step_indexes(
    db: Session, user_id: uuid.UUID, day: int, context: CourseContext
) -> set[int]:
    index_by_id = {
        str(step["id"]): index
        for index, step in enumerate(context.days.get(day, {}).get("steps", []))
    }
    completed: set[int] = set()
    for row in db.scalars(
        select(MasterclassStepProgress).where(
            MasterclassStepProgress.user_id == user_id,
            MasterclassStepProgress.day_number == day,
        )
    ):
        if row.step_id in index_by_id:
            completed.add(index_by_id[row.step_id])
        elif row.step_id is None:
            completed.add(row.step_index)
    return completed


def required_step_indexes(
    context: CourseContext, progress: MasterclassDayProgress, day: int
) -> list[int]:
    required_ids = set(effective_required_step_ids(context, progress, day))
    return [
        index
        for index, step in enumerate(context.days[day].get("steps", []))
        if step["id"] in required_ids
    ]


def finalize_course_day(
    db: Session,
    user: User,
    progress: MasterclassDayProgress,
    day: int,
    context: CourseContext,
    now: datetime,
) -> None:
    if progress.completed_at:
        return
    progress.completed_at = now
    course_event(
        db,
        user.id,
        f"course:day:{day}:task:acknowledged",
        "task_acknowledged",
        details={"day": day},
    )
    completed_event = course_event(
        db,
        user.id,
        f"course:day:{day}:completed",
        "masterclass_day_completed",
        details={"day": day},
    )
    if day < context.last_day:
        unlock_at = scheduled_unlock_at(db, user.id, progress, now)
        queue_notification(
            db,
            user.id,
            completed_event,
            "course_day_unopened_18h",
            unopened_day_reminder_due(db, user.id, progress, now),
            "tpl_postpurchase_day_unopened",
            payload={
                "day": day + 1,
                "day_title": context.days[day + 1]["title"],
                "unlock_at": unlock_at.isoformat(),
            },
        )
    if day == context.last_day:
        course_event(
            db,
            user.id,
            "course:completed",
            "masterclass_completed",
            details={"day": day},
        )


def reconcile_course_progress(
    db: Session, user: User, context: CourseContext, now: datetime
) -> None:
    for progress in db.scalars(
        select(MasterclassDayProgress).where(
            MasterclassDayProgress.user_id == user.id,
            MasterclassDayProgress.completed_at.is_(None),
            MasterclassDayProgress.task_opened_at.is_not(None),
        )
    ):
        day = progress.day_number
        completed = completed_step_indexes(db, user.id, day, context)
        if any(
            step_index not in completed
            for step_index in required_step_indexes(context, progress, day)
        ):
            continue
        checkmarks = dict(progress.checkmarks or {})
        if any(
            checkmarks.get(item["id"]) is True
            for item in context.checks.get(day, [])
            if not item.get("hidden", False)
        ) and not should_block_completion(db, user, day):
            finalize_course_day(db, user, progress, day, context, now)


def course_payload(
    db: Session, user: User, settings: Settings, now: datetime, context: CourseContext | None = None
) -> dict:
    context = context or course_context_for_member(db, user.id)
    progress_rows = {
        row.day_number: row
        for row in db.scalars(
            select(MasterclassDayProgress).where(
                MasterclassDayProgress.user_id == user.id
            )
        )
    }
    step_rows: dict[int, set[int]] = {
        day: set() for day in range(1, context.last_day + 1)
    }
    indexes_by_day = {
        day: {str(step["id"]): index for index, step in enumerate(context.days[day].get("steps", []))}
        for day in range(1, context.last_day + 1)
    }
    for row in db.scalars(
        select(MasterclassStepProgress).where(
            MasterclassStepProgress.user_id == user.id
        )
    ):
        if row.day_number in step_rows:
            current_index = indexes_by_day[row.day_number].get(str(row.step_id or ""))
            if current_index is not None:
                step_rows[row.day_number].add(current_index)
            elif row.step_id is None:
                step_rows[row.day_number].add(row.step_index)

    days = []
    for day in range(1, context.last_day + 1):
        progress = progress_rows.get(day)
        can_open, reason, unlock_at = course_day_can_open(db, user.id, day, now)
        steps = context.days[day].get("steps", [])
        kinds = course_step_kinds(context, day)
        completed_indexes = step_rows[day]
        required_ids = (
            effective_required_step_ids(context, progress, day)
            if progress else current_required_step_ids(context, day)
        )
        required_set = set(required_ids)
        required_indexes = [
            index for index, step in enumerate(steps) if step["id"] in required_set
        ]
        task_unlocked = masterclass_fully_unlocked(db, user.id) or all(
            index in completed_indexes for index in required_indexes
        )
        placement = context.offers.get(day)
        placement_payload = None
        if progress and placement:
            offer_index = next(
                index
                for index, step in enumerate(steps)
                if step["kind"] == "offer"
            )
            required_before_offer = [
                index for index, step in enumerate(steps[:offer_index])
                if step["id"] in required_set
            ]
            if all(index in completed_indexes for index in required_before_offer):
                placement_payload = {
                    "placement": placement[0],
                    "placement_token": create_placement_token(placement[0], settings),
                }
        app_payload = None
        if progress and day in context.apps:
            app_code = context.apps[day]
            app_payload = {"code": app_code}
            if app_code == "recipes-part-1":
                app_payload.update(
                    placement="recipes-part-1-gate",
                    placement_token=create_placement_token("recipes-part-1-gate", settings),
                )
            elif app_code == "recipes-part-2":
                app_payload.update(
                    placement="recipes-part-2-gate",
                    placement_token=create_placement_token("recipes-part-2-gate", settings),
                )
        next_step = next(
            (
                index for index, step in enumerate(steps)
                if step["id"] in required_set and index not in completed_indexes
            ),
            None,
        )
        checkmarks = {}
        if progress:
            stored_marks = dict(progress.checkmarks or {})
            checkmarks = {
                str(index): stored_marks.get(item["id"]) is True
                for index, item in enumerate(context.checks[day])
                if not item.get("hidden", False)
            }
        first_opened = aware_utc(progress.first_opened_at) if progress else None
        next_unlock = scheduled_unlock_at(db, user.id, progress, now) if progress else None
        days.append(
            {
                "number": day,
                "opened": progress is not None,
                "can_open": progress is not None or can_open,
                "locked_reason": None if progress or can_open else reason,
                "unlock_at": unlock_at.isoformat() if unlock_at else None,
                "first_opened_at": first_opened.isoformat() if first_opened else None,
                "timezone_name": progress.timezone_name if progress else None,
                "next_day_unlock_at": next_unlock.isoformat() if next_unlock else None,
                "steps_total": len(kinds),
                "required_steps_total": len(required_ids),
                "completed_steps": sorted(completed_indexes),
                "next_step": next_step,
                "task_unlocked": task_unlocked,
                "task_opened": bool(progress and progress.task_opened_at),
                "checkmarks": checkmarks,
                "check_count": sum(
                    1 for item in context.checks[day]
                    if not item.get("hidden", False)
                ),
                "completed": bool(progress and progress.completed_at),
                "completed_at": (
                    aware_utc(progress.completed_at).isoformat()
                    if progress and progress.completed_at
                    else None
                ),
                "offer": placement_payload,
                "app": app_payload,
            }
        )
    purchases = purchased_products(db, user.id)
    masterclass_purchase = next(
        (item for item in purchases if str(item.get("product_code") or "").startswith("MASTERCLASS_")),
        None,
    )
    return {
        "ok": True,
        "course_version": context.manifest["courseVersion"],
        "structure_version": context.revision.version_no,
        "server_now": now.isoformat(),
        "unlock_schedule": "next_local_06_after_completion_day",
        "accelerated_test": bool(test_profile(db, user.id)),
        "fully_unlocked": masterclass_fully_unlocked(db, user.id),
        "current_day": max(progress_rows) if progress_rows else 1,
        "masterclass_tariff": masterclass_purchase["tariff"] if masterclass_purchase else None,
        "feedback_pulse": pending_pulse(db, user, progress_rows),
        "days": days,
    }


@router.get("/course/manifest")
def course_manifest(
    email: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, email, settings)
    return course_context_for_member(db, user.id).manifest


@router.get("/course/materials")
def course_materials(
    email: str,
    request: Request,
    step_id: str | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, email, settings)
    state = course_payload(db, user, settings, datetime.now(timezone.utc))
    allowed_days = {
        int(day["number"])
        for day in state["days"]
        if day["opened"] or day["can_open"]
    }
    context = course_context_for_member(db, user.id)
    allowed_step_ids = {
        step["id"]
        for day_number, day in context.days.items()
        for step in day.get("steps", [])
        if day_number in allowed_days or recipe_link_is_open(day, step)
        if not step.get("hidden", False)
        and not step.get("locked", False)
        and not step.get("placeholder", False)
        and step.get("kind") == "article"
    }
    allowed_days.update(number for number, day in context.days.items()
                        if any(recipe_link_is_open(day, step) for step in day.get("steps", [])))
    return published_materials(
        db,
        allowed_days=allowed_days,
        step_id=step_id,
        allowed_step_ids=allowed_step_ids,
    )


def course_step_event(
    context: CourseContext, day: int, index: int, step: dict
) -> tuple[str, str | None]:
    kind = step["kind"]
    if kind == "article":
        return "masterclass_article_completed", None
    if kind == "questionnaire":
        if step.get("questionnaireKind") == "current-diet":
            return "current_diet_questionnaire_completed", None
        return "onboarding_questionnaire_completed", None
    if kind == "messenger":
        return "masterclass_messenger_step_opened", None
    if kind in COURSE_APP_EVENTS:
        return COURSE_APP_EVENTS[kind], kind
    if kind == "offer":
        placement, event_type = context.offers[day]
        return event_type, placement
    return "masterclass_step_completed", None


def questionnaire_kind_for_step(step: dict) -> str | None:
    if step.get("kind") == "closing-review":
        return "closing-review"
    if step.get("kind") != "questionnaire":
        return None
    return str(step.get("questionnaireKind") or "onboarding")


def complete_questionnaire_course_step(
    db: Session,
    user: User,
    kind: str,
    now: datetime,
    context: CourseContext,
) -> bool:
    """Complete an opened questionnaire step in the questionnaire transaction.

    Questionnaire endpoints can also be opened outside the course shell, so a
    missing day or an out-of-order step keeps the saved questionnaire intact but
    does not bypass course progression.
    """
    target = next(
        (
            (day, index, step)
            for day in range(1, context.last_day + 1)
            for index, step in enumerate(context.days[day].get("steps", []))
            if not step.get("hidden", False)
            and not step.get("locked", False)
            and questionnaire_kind_for_step(step) == kind
        ),
        None,
    )
    if target is None:
        return False
    day, index, step = target
    progress = day_progress(db, user.id, day)
    if progress is None:
        return False
    completed = completed_step_indexes(db, user.id, day, context)
    if index in completed:
        return True
    required_ids = set(effective_required_step_ids(context, progress, day))
    required_before = [
        previous_index
        for previous_index, previous in enumerate(
            context.days[day].get("steps", [])[:index]
        )
        if previous["id"] in required_ids
    ]
    if not masterclass_fully_unlocked(db, user.id) and any(
        previous not in completed for previous in required_before
    ):
        return False
    db.add(
        MasterclassStepProgress(
            user_id=user.id,
            day_number=day,
            step_index=index,
            step_id=step["id"],
            step_kind=step["kind"],
            completed_at=now,
        )
    )
    event_type, placement = course_step_event(context, day, index, step)
    course_event(
        db,
        user.id,
        f"course:step:{step['id']}:completed",
        event_type,
        placement=placement,
        details={
            "day": day,
            "step_index": index,
            "step_id": step["id"],
            "step_kind": step["kind"],
        },
    )
    return True


@router.get("/course")
def course_state(
    email: str,
    request: Request,
    timezone_name: str = DEFAULT_COURSE_TIMEZONE,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, email, settings, allow_before_group_start=True)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    starts = purchased_group_start(db, user.id, now)
    if starts is not None and now < starts:
        return {"ok": True, "group_start_at": starts.isoformat(), "server_now": now.isoformat()}
    context = course_context_for_member(db, user.id)
    open_course_day(db, user, context, 1, now, timezone_name)
    course_event(
        db,
        user.id,
        f"course:visit:{uuid.uuid4().hex}",
        "masterclass_day_opened",
        details={"program_days": context.last_day},
    )
    reconcile_course_progress(db, user, context, now)
    db.commit()
    return course_payload(db, user, settings, now, context)


@router.api_route("/course/video/{day}.mp4", methods=["GET", "HEAD"])
def course_video(
    day: int,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    user = resolve_masterclass_user(request, db, "", settings)
    context = course_context_for_member(db, user.id)
    day_payload = context.days.get(day)
    if not day_payload or urlsplit(str(day_payload.get("videoId") or "")).path != request.url.path:
        raise HTTPException(404, "masterclass video not found")
    can_open, _, _ = course_day_can_open(db, user.id, day, datetime.now(timezone.utc))
    already_open = day_progress(db, user.id, day) is not None
    if not day_access_allowed(day_payload, active_resource_codes(db, user.id)) or not (already_open or can_open):
        raise HTTPException(403, "День пока закрыт")
    path = COURSE_VIDEO_DIR / f"day-{day:02d}.mp4"
    if not path.is_file():
        raise HTTPException(404, "masterclass video not found")
    # Release the course lock before streaming a long response (including Range requests).
    db.commit()
    return FileResponse(
        path,
        media_type="video/mp4",
        headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"},
    )


@router.get("/course/content/{asset_name}")
def course_content(
    asset_name: str,
    email: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    user = resolve_masterclass_user(request, db, email, settings)
    context = course_context_for_member(db, user.id)
    allowed_assets = {
        step["contentAsset"]
        for day in context.days.values()
        for step in day.get("steps", [])
        if not step.get("hidden", False)
        and not step.get("locked", False)
        and step.get("contentAsset")
    }
    if asset_name not in allowed_assets:
        raise HTTPException(404, "masterclass content not found")
    path = context.content_files.get(asset_name)
    if not path or not path.is_file():
        raise HTTPException(404, "masterclass content not found")
    media_type = "application/json" if path.suffix == ".json" else "text/plain"
    response = FileResponse(path, media_type=media_type)
    response.headers["Cache-Control"] = "private, no-cache"
    return response


@router.post("/course/days/{day}/open")
def course_open_day(
    day: int,
    body: RunActionIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    context = course_context_for_member(db, user.id)
    check_structure(context.manifest, context.revision.version_no, body)
    open_course_day(db, user, context, day, now, body.timezone_name)
    db.commit()
    return course_payload(db, user, settings, now, context)


@router.post("/course/days/{day}/steps/{index}/complete")
def course_complete_step(
    day: int,
    index: int,
    body: RunActionIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    context = course_context_for_member(db, user.id)
    check_structure(context.manifest, context.revision.version_no, body)
    progress = day_progress(db, user.id, day)
    if not progress:
        raise HTTPException(409, detail={"reason": "day_not_opened"})
    steps = context.days.get(day, {}).get("steps", [])
    if index < 0 or index >= len(steps):
        raise HTTPException(404, "masterclass step not found")
    step = steps[index]
    check_structure(context.manifest, context.revision.version_no, body, step=step)
    if step.get("hidden", False):
        raise HTTPException(404, "masterclass step not found")
    if step.get("locked", False):
        raise HTTPException(409, detail={"reason": "step_locked"})
    kind = step["kind"]
    completed = completed_step_indexes(db, user.id, day, context)
    if index in completed:
        return course_payload(db, user, settings, now, context)
    required_ids = set(effective_required_step_ids(context, progress, day))
    required_before = [
        previous_index
        for previous_index, previous in enumerate(steps[:index])
        if previous["id"] in required_ids
    ]
    if not masterclass_fully_unlocked(db, user.id) and any(
        previous not in completed for previous in required_before
    ):
        raise HTTPException(409, detail={"reason": "previous_step_not_completed"})
    if kind == "dqs":
        tutorial_completed = db.scalar(
            select(MasterclassEvent.id).where(
                MasterclassEvent.user_id == user.id,
                MasterclassEvent.event_key == "dqs_tutorial_completed",
            )
        )
        if not tutorial_completed:
            return course_payload(db, user, settings, now)
    if kind == "messenger":
        messenger_state = _messenger_state(db, user.id)
        if messenger_state["require_link"]:
            raise HTTPException(409, detail={"reason": "messenger_not_linked"})
        if messenger_state["require_preferred"]:
            raise HTTPException(409, detail={"reason": "messenger_preferred_required"})
    db.add(
        MasterclassStepProgress(
            user_id=user.id,
            day_number=day,
            step_index=index,
            step_id=step["id"],
            step_kind=kind,
            completed_at=now,
        )
    )
    event_type, placement = course_step_event(context, day, index, step)
    course_event(
        db,
        user.id,
        f"course:step:{step['id']}:completed",
        event_type,
        placement=placement,
        details={
            "day": day, "step_index": index, "step_id": step["id"], "step_kind": kind
        },
    )
    db.commit()
    return course_payload(db, user, settings, now, context)


@router.post("/course/days/{day}/task/open")
def course_open_task(
    day: int,
    body: RunActionIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    context = course_context_for_member(db, user.id)
    check_structure(context.manifest, context.revision.version_no, body)
    progress = day_progress(db, user.id, day)
    if not progress:
        raise HTTPException(409, detail={"reason": "day_not_opened"})
    completed = completed_step_indexes(db, user.id, day, context)
    if not masterclass_fully_unlocked(db, user.id) and any(
        step_index not in completed
        for step_index in required_step_indexes(context, progress, day)
    ):
        raise HTTPException(409, detail={"reason": "materials_not_completed"})
    if not progress.task_opened_at:
        progress.task_opened_at = now
        course_event(
            db,
            user.id,
            f"course:day:{day}:task:opened",
            "task_opened",
            details={"day": day},
        )
    db.commit()
    return course_payload(db, user, settings, now, context)


@router.put("/course/days/{day}/checks/{index}")
def course_update_check(
    day: int,
    index: int,
    body: CourseCheckIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    context = course_context_for_member(db, user.id)
    check_structure(context.manifest, context.revision.version_no, body)
    progress = day_progress(db, user.id, day)
    if not progress or not progress.task_opened_at:
        raise HTTPException(409, detail={"reason": "task_not_opened"})
    checks = context.checks.get(day, [])
    if index < 0 or index >= len(checks):
        raise HTTPException(404, "masterclass check not found")
    if checks[index].get("hidden", False):
        raise HTTPException(404, "masterclass check not found")
    check_id = checks[index]["id"]
    checkmarks = dict(progress.checkmarks or {})
    checkmarks[check_id] = body.checked
    progress.checkmarks = checkmarks
    has_checked = any(
        checkmarks.get(item["id"]) is True
        for item in checks
        if not item.get("hidden", False)
    )
    if has_checked and not progress.completed_at and not should_block_completion(db, user, day):
        finalize_course_day(db, user, progress, day, context, now)
    db.commit()
    return course_payload(db, user, settings, now, context)


@router.post("/course/feedback/{day}")
def course_submit_feedback(
    day: int,
    body: FeedbackPulseIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if day not in KINDS:
        raise HTTPException(404, "Feedback checkpoint not found")
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    payment = eligible_payment(db, user)
    if payment is None:
        raise HTTPException(403, "Feedback checkpoint is unavailable")
    now = datetime.now(timezone.utc)
    context = course_context_for_member(db, user.id)
    check_structure(context.manifest, context.revision.version_no, body)
    progress = day_progress(db, user.id, day)
    if progress is None or progress.completed_at or not progress.task_opened_at:
        raise HTTPException(409, "Feedback checkpoint is not pending")
    # A formerly visible checked item may have been hidden by a later course edit.
    # The persisted trigger still allows its pending feedback to be submitted.
    if not any(value is True for value in (progress.checkmarks or {}).values()):
        raise HTTPException(409, "Feedback checkpoint is not pending")
    if not should_block_completion(db, user, day):
        raise HTTPException(409, "Feedback checkpoint is not pending")
    answers = validated_answers(day, body.answers)
    store_feedback(db, user, payment, day, answers, now)
    finalize_course_day(db, user, progress, day, context, now)
    db.commit()
    return course_payload(db, user, settings, now, context)


def questionnaire_copy(kind: str, db: Session) -> dict:
    step_id = {"onboarding": "day-01-questionnaire", "current-diet": "day-02-current-diet", "closing-review": "day-19-closing-review"}.get(kind)
    if not step_id:
        raise HTTPException(404, "questionnaire not found")
    return next(({**step.get("questionnaireDefinition", {}), "title": step.get("title", ""), **({"leadHtml": step["editorialHtml"]} if "editorialHtml" in step else {})}
                 for day in active_course_version(db).payload["days"]
                 for step in day.get("steps", []) if step.get("id") == step_id), {})


def questions(kind: str, db: Session | None = None) -> list[tuple[str, str, str]]:
    if db is not None:
        definition = questionnaire_copy(kind, db)
        if definition.get("questions"):
            return [(row["code"], row["title"], row["prompt"]) for row in definition["questions"]]
    if kind == "onboarding": return ONBOARDING_QUESTIONS
    if kind == "current-diet": return CURRENT_DIET_QUESTIONS
    if kind == "closing-review": return CLOSING_QUESTIONS
    raise HTTPException(404, "questionnaire not found")


def consultation_description_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["course_day"] = "19"
    query["course_material"] = "day-19-article-02"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def get_run(db: Session, user_id: uuid.UUID, kind: str) -> QuestionnaireRun:
    run = db.scalar(select(QuestionnaireRun).where(QuestionnaireRun.user_id == user_id, QuestionnaireRun.kind == kind))
    if not run:
        run = QuestionnaireRun(user_id=user_id, kind=kind)
        db.add(run); db.flush()
    return run


def queue_notification(db: Session, user_id: uuid.UUID, event: MasterclassEvent, kind: str, due_at: datetime, content_code: str | None = None, payload: dict | None = None) -> None:
    key = f"{event.event_key}:{kind}"
    if not db.scalar(select(MasterclassNotification.id).where(MasterclassNotification.user_id == user_id, MasterclassNotification.deduplication_key == key)):
        db.add(MasterclassNotification(user_id=user_id, event_id=event.id, notification_kind=kind, content_code=content_code, deduplication_key=key, due_at=due_at, expires_at=due_at + timedelta(hours=24), payload=payload or {}))


def queue_offer_last_chance(
    db: Session,
    user: User,
    offer: UserOffer,
    placement: str,
) -> None:
    if not offer.expires_at:
        return
    event = course_event(
        db,
        user.id,
        f"offer:{offer.stage_code}:started",
        "offer_window_started",
        placement=placement,
        details={
            "stage": offer.stage_code,
            "expires_at": aware_utc(offer.expires_at).isoformat(),
        },
    )
    offer.trigger_event_id = event.id
    if placement == "day-1-offer":
        return
    queue_notification(
        db,
        user.id,
        event,
        "sales_last_chance_due",
        notification_due(db, user.id, aware_utc(offer.expires_at) - timedelta(hours=24)),
        payload={"stage": offer.stage_code, "placement": placement},
    )


@router.get("/questionnaires/{kind}")
def questionnaire(
    kind: str,
    email: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, email, settings)
    run = get_run(db, user.id, kind)
    if kind == "closing-review":
        event = db.scalar(select(MasterclassEvent).where(MasterclassEvent.user_id == user.id, MasterclassEvent.event_key == "closing_review_opened"))
        if not event:
            event = MasterclassEvent(user_id=user.id, event_key="closing_review_opened", event_type="closing_review_opened", placement="closing-review", details={})
            db.add(event)
    answers = {row.question_code: row.answer_text for row in db.scalars(select(QuestionnaireAnswer).where(QuestionnaireAnswer.run_id == run.id))}
    db.commit()
    return {
        "ok": True,
        "kind": kind,
        "status": run.status,
        **({"personFields": list(PERSON_FIELDS), "personParameters": person_parameters(db, user.id)} if kind == "onboarding" else {}),
        "questions": [{"code": c, "title": t, "prompt": p, "answer": answers.get(c, "")} for c,t,p in questions(kind, db)],
        "copy": questionnaire_copy(kind, db),
        "consultation_description_url": (
            consultation_description_url(settings.masterclass_course_url)
            if kind == "closing-review"
            else None
        ),
    }


@router.put("/questionnaires/{kind}/answer")
def save_answer(
    kind: str,
    body: AnswerIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    valid = {row[0] for row in questions(kind, db)}
    person_codes = {row["code"] for row in PERSON_FIELDS} if kind == "onboarding" else set()
    valid |= person_codes
    if body.question_code not in valid: raise HTTPException(422, "unknown question")
    run = get_run(db, user.id, kind)
    answer = db.scalar(select(QuestionnaireAnswer).where(QuestionnaireAnswer.run_id == run.id, QuestionnaireAnswer.question_code == body.question_code))
    if not answer:
        answer = QuestionnaireAnswer(run_id=run.id, question_code=body.question_code)
        db.add(answer)
    answer.answer_text = normalize_person_answer(body.question_code, body.answer_text) if body.question_code in person_codes else body.answer_text
    answer.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "saved": body.question_code}


@router.post("/questionnaires/{kind}/{action}")
def finish_questionnaire(
    kind: str,
    action: str,
    body: RunActionIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if action not in {"submit", "skip"}: raise HTTPException(404, "action not found")
    questions(kind, db)
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    run = get_run(db, user.id, kind)
    target_status = "submitted" if action == "submit" else "skipped"
    if run.status in {"submitted", "skipped"} and run.status != target_status:
        raise HTTPException(409, "questionnaire choice is already completed")
    run.status = target_status
    run.submitted_at = now
    event_type = {
        "onboarding": "onboarding_questionnaire_completed",
        "current-diet": "current_diet_questionnaire_completed",
        "closing-review": "closing_review_submitted",
    }[kind]
    event_key = f"{event_type}:v{run.version}"
    event = db.scalar(select(MasterclassEvent).where(MasterclassEvent.user_id == user.id, MasterclassEvent.event_key == event_key))
    if not event:
        event = MasterclassEvent(user_id=user.id, event_key=event_key, event_type=event_type, details={"run_id": str(run.id), "status": run.status})
        db.add(event); db.flush()
    course_step_completed = complete_questionnaire_course_step(
        db,
        user,
        kind,
        now,
        course_context_for_member(db, user.id),
    )
    messenger_account = preferred_messenger_account(db, user.id)
    if kind == "onboarding" and action == "submit" and messenger_account:
        notification_payload = {
            "questionnaire_kind": kind,
            "run_id": str(run.id),
        }
        queue_notification(
            db,
            user.id,
            event,
            "messenger_identity",
            now,
            content_code="tpl_postpurchase_identity",
            payload=notification_payload,
        )
        queue_notification(
            db,
            user.id,
            event,
            "messenger_questionnaire",
            now + timedelta(seconds=1),
            content_code="tpl_postpurchase_questionnaire",
            payload=notification_payload,
        )
    if kind == "closing-review" and action == "submit":
        queue_notification(
            db,
            user.id,
            event,
            "closing_review_copy",
            datetime.now(timezone.utc),
            content_code="tpl_postpurchase_closing_review_copy",
            payload={"questionnaire_kind": kind, "run_id": str(run.id)},
        )
    if kind == "current-diet" and action == "submit":
        queue_notification(
            db,
            user.id,
            event,
            "current_diet_questionnaire",
            datetime.now(timezone.utc),
            content_code="tpl_postpurchase_current_diet",
            payload={"questionnaire_kind": kind, "run_id": str(run.id)},
        )
    db.commit()
    return {
        "ok": True,
        "status": run.status,
        "course_step_completed": course_step_completed,
        "messenger_link_status": (
            ("queued" if messenger_account else "not_linked")
            if action == "submit" and kind == "onboarding"
            else "queued"
            if action == "submit" and kind == "closing-review"
            else "planned"
        ),
        "messenger_platform": messenger_account.platform if messenger_account else None,
    }


@router.post("/events")
def record_event(
    body: EventIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    if (
        body.event_type.startswith("app_revealed_")
        or body.event_key.startswith("app:")
    ):
        raise HTTPException(400, "application reveal must use the course application route")
    event = db.scalar(select(MasterclassEvent).where(MasterclassEvent.user_id == user.id, MasterclassEvent.event_key == body.event_key))
    created = event is None
    if created:
        event = MasterclassEvent(user_id=user.id, event_key=body.event_key, event_type=body.event_type, placement=body.placement, details={})
        db.add(event); db.flush()
    db.commit()
    return {"ok": True, "created": created, "event_id": str(event.id)}


@router.post("/messenger-links")
def create_messenger_link(
    body: MessengerLinkIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    return create_user_messenger_link(db, user, body.platform, settings)


def create_user_messenger_link(db: Session, user: User, platform: str, settings: Settings) -> dict:
    if platform not in {"telegram", "max"}:
        raise HTTPException(422, "unsupported messenger platform")
    username = (
        settings.account_telegram_bot_username
        if platform == "telegram"
        else settings.account_max_bot_username
    ).strip().lstrip("@")
    if not username or (platform == "telegram" and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username)):
        raise HTTPException(503, f"{platform.upper()} bot is not configured")

    now = datetime.now(timezone.utc)
    purpose = "link_account"
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    for previous in db.scalars(select(MessengerLinkToken).where(
        MessengerLinkToken.user_id == user.id,
        MessengerLinkToken.platform == platform,
        MessengerLinkToken.purpose == purpose,
        MessengerLinkToken.consumed_at.is_(None),
        MessengerLinkToken.expires_at > now,
    )):
        previous.expires_at = now

    # 18 random bytes become 24 base64url characters. Together with the M
    # prefix the Telegram start payload is only 25 characters long.
    payload = "M" + secrets.token_urlsafe(18)
    expires_at = now + timedelta(minutes=15)
    db.add(MessengerLinkToken(
        user_id=user.id,
        platform=platform,
        purpose=purpose,
        token_hash=hashlib.sha256(payload.encode("ascii")).hexdigest(),
        expires_at=expires_at,
    ))
    db.commit()
    return {
        "ok": True,
        "platform": platform,
        "deep_link": (
            f"https://t.me/{username}?start={payload}"
            if platform == "telegram"
            else f"https://max.ru/{username}?start={payload}"
        ),
        "expires_at": expires_at.isoformat(),
        "status": "generated",
        "consumption": "pending",
    }


@router.get("/messenger-links/status")
def messenger_link_status(
    request: Request,
    email: str,
    platform: str = "telegram",
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if platform not in {"telegram", "max"}:
        raise HTTPException(422, "unsupported messenger platform")
    user = resolve_masterclass_user(request, db, email, settings)
    account = db.scalar(
        select(MessengerAccount)
        .where(
            MessengerAccount.user_id == user.id,
            MessengerAccount.platform == platform,
            MessengerAccount.linked_at.is_not(None),
            MessengerAccount.is_deliverable.is_(True),
        )
        .order_by(MessengerAccount.linked_at.desc())
    )
    return {
        "ok": True,
        "platform": platform,
        "linked": account is not None,
        "preferred": bool(account and account.is_preferred),
    }


def _messenger_state(db: Session, user_id: uuid.UUID) -> dict:
    accounts = list(db.scalars(
        select(MessengerAccount)
        .where(
            MessengerAccount.user_id == user_id,
            MessengerAccount.platform.in_(("telegram", "max")),
            MessengerAccount.linked_at.is_not(None),
            MessengerAccount.is_deliverable.is_(True),
        )
        .order_by(MessengerAccount.platform, MessengerAccount.linked_at.desc())
    ))
    by_platform = {account.platform: account for account in accounts}
    preferred = next((account for account in accounts if account.is_preferred), None)
    return {
        "ok": True,
        "linked": {
            platform: {
                "linked": platform in by_platform,
                "preferred": bool(by_platform.get(platform) and by_platform[platform].is_preferred),
                "username": by_platform[platform].username if platform in by_platform else None,
            }
            for platform in ("telegram", "max")
        },
        "preferred_platform": preferred.platform if preferred else None,
        "require_preferred": len(accounts) > 1 and preferred is None,
        "require_link": not accounts,
    }


def preferred_messenger_account(
    db: Session, user_id: uuid.UUID
) -> MessengerAccount | None:
    accounts = list(
        db.scalars(
            select(MessengerAccount)
            .where(
                MessengerAccount.user_id == user_id,
                MessengerAccount.platform.in_(("telegram", "max")),
                MessengerAccount.linked_at.is_not(None),
                MessengerAccount.is_deliverable.is_(True),
            )
            .order_by(
                MessengerAccount.is_preferred.desc(),
                MessengerAccount.linked_at.desc(),
                MessengerAccount.id.desc(),
            )
        )
    )
    preferred = [account for account in accounts if account.is_preferred]
    if len(preferred) == 1:
        return preferred[0]
    if not preferred and len(accounts) == 1:
        return accounts[0]
    return None


@router.get("/messengers")
def messenger_state(
    email: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, email, settings)
    return _messenger_state(db, user.id)


@router.post("/messengers/preferred")
def set_preferred_messenger(
    body: MessengerPreferenceIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    return set_user_preferred_messenger(db, user, body.platform)


def set_user_preferred_messenger(db: Session, user: User, platform: str) -> dict:
    if platform not in {"telegram", "max"}:
        raise HTTPException(422, "unsupported messenger platform")
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    target = db.scalar(
        select(MessengerAccount)
        .where(
            MessengerAccount.user_id == user.id,
            MessengerAccount.platform == platform,
            MessengerAccount.linked_at.is_not(None),
            MessengerAccount.is_deliverable.is_(True),
        )
        .order_by(MessengerAccount.linked_at.desc(), MessengerAccount.id.desc())
    )
    if target is None:
        raise HTTPException(409, f"{platform.upper()} ещё не подключён")
    db.execute(
        update(MessengerAccount)
        .where(MessengerAccount.user_id == user.id)
        .values(is_preferred=False)
    )
    target.is_preferred = True
    db.commit()
    return _messenger_state(db, user.id)


def _dqs_delivery(
    body: MessengerDeliveryIn,
    request: Request,
    db: Session,
    settings: Settings,
) -> dict:
    user = require_native_user(request, db)
    try:
        require_user_resource(db, user, "dqs")
        require_dqs_revealed(db, user.id)
    except AppAccessError as exc:
        raise HTTPException(403, str(exc)) from exc
    account = db.scalar(
        select(MessengerAccount)
        .where(
            MessengerAccount.user_id == user.id,
            MessengerAccount.platform == body.platform,
            MessengerAccount.linked_at.is_not(None),
            MessengerAccount.is_deliverable.is_(True),
        )
        .order_by(MessengerAccount.linked_at.desc(), MessengerAccount.id.desc())
    )
    now = datetime.now(timezone.utc)
    # Serialize resend checks per user so concurrent requests cannot both pass
    # the cooldown before either event becomes visible.
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    recent_request = db.scalar(
        select(MasterclassEvent.id)
        .where(
            MasterclassEvent.user_id == user.id,
            MasterclassEvent.event_type == "dqs_app_link_requested",
            MasterclassEvent.occurred_at >= now - timedelta(minutes=1),
        )
        .limit(1)
    )
    if recent_request is not None:
        raise HTTPException(
            429,
            detail={"reason": "retry_later", "retry_after_seconds": 60},
        )
    if account is None:
        username = (
            settings.account_telegram_bot_username
            if body.platform == "telegram"
            else settings.account_max_bot_username
        ).strip().lstrip("@")
        if not username:
            raise HTTPException(503, f"{body.platform.upper()} bot is not configured")
        db.execute(select(User.id).where(User.id == user.id).with_for_update())
        for previous in db.scalars(select(MessengerLinkToken).where(
            MessengerLinkToken.user_id == user.id,
            MessengerLinkToken.platform == body.platform,
            MessengerLinkToken.purpose == "named_delivery",
            MessengerLinkToken.consumed_at.is_(None),
            MessengerLinkToken.expires_at > now,
        )):
            previous.expires_at = now
        payload = "M" + secrets.token_urlsafe(18)
        db.add(MessengerLinkToken(
            user_id=user.id,
            platform=body.platform,
            purpose="named_delivery",
            intent_payload={
                "notification_kind": "dqs_app_link",
                "content_code": "tpl_postpurchase_dqs_app_link",
            },
            token_hash=hashlib.sha256(payload.encode("ascii")).hexdigest(),
            expires_at=now + timedelta(minutes=15),
        ))
        db.commit()
        return {
            "ok": True,
            "status": "link_required",
            "deep_link": (
                f"https://t.me/{username}?start={payload}"
                if body.platform == "telegram"
                else f"https://max.ru/{username}?start={payload}"
            ),
        }
    event = course_event(db, user.id, f"dqs:app-link:{uuid.uuid4().hex}", "dqs_app_link_requested", placement="account-applications", details={"platform": body.platform})
    queue_notification(db, user.id, event, "dqs_app_link", now, content_code="tpl_postpurchase_dqs_app_link", payload={"target_platform": body.platform, "target_messenger_account_id": str(account.id), "target_platform_user_id": account.platform_user_id})
    db.commit()
    return {"ok": True, "status": "queued"}


@router.post("/dqs/send-link")
def send_dqs_link(
    body: MessengerDeliveryIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    return _dqs_delivery(body, request, db, settings)


@router.post("/dqs/link-to-telegram")
def send_dqs_link_to_telegram(
    body: RunActionIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    return _dqs_delivery(
        MessengerDeliveryIn(email=body.email, platform="telegram"),
        request,
        db,
        settings,
    )


APP_REVEAL_RESOURCES: dict[str, str | tuple[str, ...]] = {
    "dqs": "dqs",
    "strength": ("strength", "ACCESS_STRENGTH"),
    "metabolism": ("metabolism", "ACCESS_CALORIES"),
    "recipes": ("recipes", "ACCESS_RECIPES"),
}
APP_REVEAL_PAYLOADS = {
    "dqs": "dqs",
    "strength": "training",
    "metabolism": "metabolism",
    "recipes": "recipes",
}


@router.post("/apps/{app_code}/reveal")
def reveal_course_application(
    app_code: str,
    body: AppRevealIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    resource_codes = APP_REVEAL_RESOURCES.get(app_code)
    if resource_codes is None:
        raise HTTPException(404, "application not found")
    user = resolve_masterclass_user(request, db, body.email, settings)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    context = course_context_for_member(db, user.id)
    check_structure(context.manifest, context.revision.version_no, body)
    progress = day_progress(db, user.id, body.day)
    steps = context.days.get(body.day, {}).get("steps", [])
    if progress is None:
        raise HTTPException(409, detail={"reason": "day_not_opened"})
    if body.step_index >= len(steps):
        raise HTTPException(404, "masterclass step not found")
    step = steps[body.step_index]
    check_structure(context.manifest, context.revision.version_no, body, step=step)
    if step.get("hidden", False) or step.get("locked", False):
        raise HTTPException(409, detail={"reason": "step_locked"})
    step_code = str(step.get("code") or step.get("kind") or "")
    step_app = {
        "dqs": "dqs",
        "recipes-part-1": "recipes",
        "recipes-part-2": "recipes",
        "strength": "strength",
        "metabolism": "metabolism",
    }.get(step_code)
    if step_app != app_code:
        raise HTTPException(409, detail={"reason": "application_not_in_course_step"})
    completed = completed_step_indexes(db, user.id, body.day, context)
    required_ids = set(effective_required_step_ids(context, progress, body.day))
    required_before = [
        index
        for index, previous in enumerate(steps[:body.step_index])
        if previous["id"] in required_ids
    ]
    if any(index not in completed for index in required_before):
        raise HTTPException(409, detail={"reason": "previous_step_not_completed"})
    try:
        require_user_resource(db, user, resource_codes)
    except AppAccessError as exc:
        raise HTTPException(403, str(exc)) from exc
    created = db.scalar(
        select(MasterclassEvent.id).where(
            MasterclassEvent.user_id == user.id,
            MasterclassEvent.event_key
            == (DQS_REVEAL_EVENT_KEY if app_code == "dqs" else f"app:{app_code}:revealed"),
        )
    ) is None
    event = course_event(
        db,
        user.id,
        DQS_REVEAL_EVENT_KEY if app_code == "dqs" else f"app:{app_code}:revealed",
        f"app_revealed_{app_code}",
        placement=body.placement or "course-app-trigger",
        details={
            "app_code": app_code,
            "day": body.day,
            "step_index": body.step_index,
            "step_id": step["id"],
        },
    )
    telegram_link_status = "not_applicable"
    if app_code == "dqs":
        account = preferred_messenger_account(db, user.id)
        if account and created:
            queue_notification(
                db,
                user.id,
                event,
                "dqs_app_link",
                datetime.now(timezone.utc),
                content_code="tpl_postpurchase_dqs_app_link",
                payload={
                    "source": "day-4-reveal",
                    "target_platform": account.platform,
                    "target_messenger_account_id": str(account.id),
                    "target_platform_user_id": account.platform_user_id,
                },
            )
            telegram_link_status = "queued"
        elif account:
            already_queued = db.scalar(
                select(MasterclassNotification.id).where(
                    MasterclassNotification.user_id == user.id,
                    MasterclassNotification.deduplication_key
                    == f"{DQS_REVEAL_EVENT_KEY}:dqs_app_link",
                )
            )
            telegram_link_status = "already_queued" if already_queued else "not_sent"
        else:
            telegram_link_status = "not_linked"
    db.commit()
    payload = APP_REVEAL_PAYLOADS[app_code]
    telegram_username = settings.telegram_test_bot_username.strip().lstrip("@")
    max_username = settings.max_bot_username.strip().lstrip("@")
    return {
        "ok": True,
        "created": created,
        "app_code": app_code,
        "app_url": "/dqs" if app_code == "dqs" else "",
        "telegram_link_status": telegram_link_status,
        "telegram_url": f"https://t.me/{telegram_username}?start={payload}" if telegram_username else "",
        "max_url": f"https://max.ru/{max_username}?start={payload}" if max_username else "",
    }


def access_codes(db: Session, user_id: uuid.UUID, *, purchased: bool = False) -> set[str]:
    now = datetime.now(timezone.utc)
    query = select(Resource.code).join(UserAccess, UserAccess.resource_id == Resource.id).where(
        UserAccess.user_id == user_id,
        UserAccess.revoked_at.is_(None),
        UserAccess.paused_at.is_(None),
        UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now),
    )
    if purchased:
        query = query.join(Payment, Payment.id == UserAccess.source_payment_id).where(
            Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES),
        )
    return set(db.scalars(query))


def purchased_offer_resources(db: Session, user_id: uuid.UUID) -> set[str]:
    from app.tilda_service import OFFER_RESOURCES

    # A paid checkout may reuse a right that was granted before the purchase.
    paid_checkouts = db.scalars(
        select(OfferCheckout.items)
        .join(Payment, Payment.id == OfferCheckout.payment_id)
        .where(Payment.user_id == user_id, Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES))
    )
    paid_course_rights = {
        code for code in access_codes(db, user_id, purchased=True) if code.startswith("ACCESS_")
    }
    # Applications included automatically with a course are not separate purchases.
    return paid_course_rights | {
        OFFER_RESOURCES.get(item, item)
        for items in paid_checkouts
        for item in items
    }


def configured_offer_stage(db: Session, code: str) -> OfferStage:
    stage = db.scalar(
        select(OfferStage).where(OfferStage.code == code, OfferStage.status == "active")
    )
    if not stage:
        raise HTTPException(503, f"offer stage is not configured: {code}")
    return stage


def create_offer_window(
    db: Session,
    user: User,
    stage: OfferStage,
    placement: str,
    started_at: datetime,
) -> UserOffer:
    existing = db.scalar(
        select(UserOffer).where(
            UserOffer.user_id == user.id,
            UserOffer.stage_code == stage.code,
        )
    )
    if existing:
        return existing
    offer = UserOffer(
        user_id=user.id,
        stage_code=stage.code,
        started_at=started_at,
        expires_at=(
            started_at + timedelta(hours=OFFER_STAGE_DURATIONS[stage.code])
            if OFFER_STAGE_DURATIONS[stage.code]
            else None
        ),
        snapshot={"created_by": placement},
    )
    db.add(offer)
    db.flush()
    queue_offer_last_chance(db, user, offer, placement)
    return offer


def schedule_last_week_from_review(
    db: Session,
    user: User,
    review: UserOffer,
) -> UserOffer:
    if not review.expires_at:
        raise HTTPException(503, "review offer has no expires_at")
    return create_offer_window(
        db,
        user,
        configured_offer_stage(db, "last_week"),
        "automatic-review-expiry",
        aware_utc(review.expires_at),
    )


def timeline_stage(
    history: list[UserOffer], now: datetime
) -> tuple[str | None, UserOffer | None]:
    order = ["early", "second", "review", "last_week", "standard"]
    started = [item for item in history if aware_utc(item.started_at) <= now]
    active = [
        item
        for item in started
        if item.expires_at is None or aware_utc(item.expires_at) > now
    ]
    if active:
        current = max(active, key=lambda item: order.index(item.stage_code))
        return current.stage_code, current
    if not started:
        return None, None
    highest = max(started, key=lambda item: order.index(item.stage_code))
    return order[min(order.index(highest.stage_code) + 1, len(order) - 1)], None


def offer_stage(db: Session, user: User, placement: str, *, readonly: bool = False,
                staged: bool = False) -> tuple[OfferStage, UserOffer | None]:
    now = datetime.now(timezone.utc)
    if placement == "offers-hub":
        starts = purchased_group_start(db, user.id, now)
        if starts is not None and now < starts:
            return configured_offer_stage(db, "standard" if staged else "early"), None
    order = ["early", "second", "review", "last_week", "standard"]
    # Serialize the first opening of a checkpoint. UserOffer has an additional
    # unique constraint, but the user row lock keeps concurrent requests from
    # racing into two window creations.
    if not readonly:
        db.execute(select(User.id).where(User.id == user.id).with_for_update())
    history = list(
        db.scalars(
            select(UserOffer).where(
                UserOffer.user_id == user.id,
                UserOffer.stage_code.in_(order[:-1]),
            )
        )
    )
    if staged and not any(item.stage_code == "early" for item in history):
        lesson = day_progress(db, user.id, 1)
        if lesson:
            started_at = aware_utc(lesson.first_opened_at)
            expires_at = started_at + timedelta(hours=OFFER_STAGE_DURATIONS["early"])
            if readonly or expires_at <= now:
                history.append(UserOffer(user_id=user.id, stage_code="early",
                                         started_at=started_at, expires_at=expires_at))
            else:
                history.append(create_offer_window(
                    db, user, configured_offer_stage(db, "early"), "day-1-offer", started_at,
                ))
    review = next((item for item in history if item.stage_code == "review"), None)
    if review and not any(item.stage_code == "last_week" for item in history):
        if readonly:
            history.append(UserOffer(
                user_id=user.id, stage_code="last_week",
                started_at=aware_utc(review.expires_at),
                expires_at=aware_utc(review.expires_at) + timedelta(hours=OFFER_STAGE_DURATIONS["last_week"]),
                snapshot={"created_by": "readonly-preview"},
            ))
        else:
            history.append(schedule_last_week_from_review(db, user, review))
    current_code, current_offer = timeline_stage(history, now)
    requested_code = STAGE_BY_PLACEMENT.get(placement)
    if placement in PASSIVE_OFFER_PLACEMENTS:
        requested_code = None
    if staged and requested_code in {"early", "second"}:
        requested_code = None

    # An expired second window does not itself create the review window. Until
    # day 19 starts review, old recipe placements fall back to standard prices.
    review_not_started = current_code == "review" and review is None

    if requested_code and placement in WINDOW_START_PLACEMENTS.get(requested_code, set()):
        if review_not_started and requested_code == "review":
            current_code, current_offer = None, None
        target_code = requested_code if current_code is None else order[
            max(order.index(requested_code), order.index(current_code))
        ]
        existing = next(
            (item for item in history if item.stage_code == requested_code), None
        )
        if target_code == requested_code and existing is None:
            checkpoint = db.scalar(
                select(MasterclassEvent).where(
                    MasterclassEvent.user_id == user.id,
                    MasterclassEvent.event_type == WINDOW_START_EVENTS[requested_code],
                )
            )
            started_at = (
                aware_utc(checkpoint.occurred_at)
                if checkpoint is not None
                else now
            )
            if not readonly:
                created = create_offer_window(
                    db, user, configured_offer_stage(db, requested_code), placement, started_at,
                )
                history.append(created)
                if requested_code == "review":
                    history.append(schedule_last_week_from_review(db, user, created))
                current_code, current_offer = timeline_stage(history, now)

    if review_not_started and not (
        requested_code == "review"
        and placement in WINDOW_START_PLACEMENTS.get("review", set())
    ):
        current_code, current_offer = ("second" if staged else "standard"), None

    code = current_code or (
        "early" if not staged and placement in {"day-1-offer", "day-2-offer"} else "standard"
    )
    return configured_offer_stage(db, code), current_offer


def offer_checkout_order(checkout: OfferCheckout, price: int) -> str:
    return tilda_order_command(checkout.title, checkout.id, price)


def build_offers(
    db: Session,
    user: User | None,
    placement: str,
    *,
    use_pricing_catalog: bool = False,
    stage_override: str | None = None,
    owned_resources_override: set[str] | None = None,
    tariff_override: str | None = None,
    focus_product_code: str | None = None,
    readonly: bool = False,
    include_catalog_content: bool = True,
    pricing_preview: tuple[PricingVersion, dict[str, PriceEntry]] | None = None,
    loyalty_preview: bool = False,
) -> dict:
    from app.loyalty_offers import (STAGE as LOYALTY_STAGE, LIFETIME_DISCUSSION_NOTE, cards_for,
                                   has_lifetime_discussion, status_payload, window_for)

    loyalty = (window_for(db, user, include_pending=loyalty_preview) if user is not None
               and stage_override is None and owned_resources_override is None and pricing_preview is None
               and use_pricing_catalog else None)
    if loyalty is None and user is not None and stage_override is None and owned_resources_override is None:
        from app.legacy_upgrade_service import eligible, offer_payload
        if eligible(db, user):
            return offer_payload(db, user, start=False)
    products = offer_products(db)
    if pricing_preview is not None:
        pricing_version, catalog = pricing_preview
    else:
        pricing_version = active_pricing_version(db) if use_pricing_catalog else None
        if use_pricing_catalog and pricing_version is None:
            raise HTTPException(503, "active pricing version is not configured")
        catalog = pricing_entry_map(db, pricing_version) if pricing_version else {}
    staged = staged_upsell_enabled(catalog)
    if loyalty is not None:
        stage, own = configured_offer_stage(db, "standard"), loyalty
    elif stage_override is None:
        if user is None:
            raise ValueError("user is required without a preview stage")
        stage, own = offer_stage(db, user, placement, readonly=readonly, staged=staged)
    else:
        stage, own = configured_offer_stage(db, stage_override), None
    owned = (
        set(owned_resources_override)
        if owned_resources_override is not None
        else access_codes(db, user.id)
    )
    presentation = (
        SITE_SHORT_OFFER_PRESENTATION
        if ACTIVE_OFFER_PRESENTATION == SITE_SHORT_OFFER_PRESENTATION["code"]
        else None
    )
    digital_product_codes = (
        presentation["digital_product_codes"]
        if presentation else DIGITAL_OFFER_PRODUCT_CODES
    )
    missing = [
        (code, products[code])
        for code in digital_product_codes
        if products[code]["status"] == "active" and products[code]["resource"] not in owned
    ]
    if "ACCESS_CONSULTATION" in owned:
        missing = [(code,p) for code,p in missing if code != "recordings"]
    pricing = stage.pricing or {}

    def catalog_amount(code: str, fallback: int) -> int:
        if not use_pricing_catalog:
            return fallback
        entry = catalog.get(code)
        if entry is None or not entry.enabled:
            raise HTTPException(503, f"pricing entry is not configured: {code}")
        return int(entry.sale_amount)

    def standard_amount(code: str, fallback: int) -> int:
        return catalog_amount(f"product.{code}", fallback) if use_pricing_catalog else fallback

    single_price = catalog_amount(
        f"upsell.{stage.code}.single", int(pricing.get("single", 3900))
    )
    legacy_bundle_table = pricing.get("bundle", {})
    bundle_table = {
        str(count): catalog_amount(
            f"upsell.{stage.code}.bundle.{count}",
            int(legacy_bundle_table.get(str(count), count * 3900)),
        )
        for count in range(1, 5)
    }
    cards: list[dict] = []

    def single_card(code: str, product: dict, *, discounted: bool = True) -> dict:
        standard = standard_amount(code, int(product["standard"]))
        return {
            "code": f"single:{code}",
            "composition": "single",
            "title": product["name"],
            "description": product["description"],
            "long_description": product.get("long_description", ""),
            "details": [],
            "items": [code],
            "standard_price": standard,
            "price": min(single_price, standard) if discounted else standard,
            "price_code": f"upsell.{stage.code}.single",
        }

    def digital_bundle() -> dict | None:
        if len(missing) < 2:
            return None
        standard = sum(standard_amount(code, int(product["standard"])) for code, product in missing)
        missing_codes = [code for code, _ in missing]
        copy = (
            OFFER_CARD_COPY["digital_bundle"]
            if set(missing_codes) == set(digital_product_codes)
            else partial_bundle_copy(missing_codes, products)
        )
        return {
            "code": "bundle:digital",
            "composition": "bundle",
            "title": copy["title"],
            "description": copy["description"],
            "details": [bundle_detail(code, products) for code, _ in missing],
            "items": [code for code, _ in missing],
            "standard_price": standard,
            "price": int(bundle_table.get(str(len(missing)), standard)),
            "price_code": f"upsell.{stage.code}.bundle.{len(missing)}",
        }

    consultation = products["consultation"]
    consultation_detail = bundle_detail("consultation", products)
    consultation_missing = "ACCESS_CONSULTATION" not in owned
    consultation_visible = consultation_missing and placement in {
        "closing-review", "post-review", "day-19-offer",
        "day-21-offer", "offers-hub",
    }
    consultation_price = catalog_amount(
        f"upsell.{stage.code}.consultation",
        int(pricing.get("consultation", consultation["standard"])),
    ) if stage.code in {"review", "last_week", "standard"} else int(
        pricing.get("consultation", consultation["standard"])
    )
    if consultation_price < MIN_CONSULTATION_PRICE:
        raise HTTPException(503, "consultation price is below the approved minimum")
    consultation_card = {
        "code": "single:consultation",
        "composition": "single",
        "title": consultation["name"],
        "description": consultation["description"],
        "long_description": consultation["long_description"],
        "details": [],
        "items": ["consultation"],
        "standard_price": standard_amount("consultation", consultation["standard"]),
        "price": consultation_price,
        "price_code": f"upsell.{stage.code}.consultation",
    }

    if presentation:
        site_short_prices = pricing.get(presentation["consultation_addon_key"], {})
        consultation_addon = int(site_short_prices.get("consultation_addon", 0))
        if stage.code != "standard" and consultation_missing and consultation_addon < MIN_CONSULTATION_PRICE:
            raise HTTPException(503, "site short consultation price is below the approved minimum")

        def site_short_consultation_card(*, standalone: bool = False) -> dict:
            if standalone or not missing:
                price = (
                    int(pricing.get("consultation", consultation["standard"]))
                    if stage.code in presentation["standalone_consultation_stages"]
                    else consultation_addon
                )
                return {
                    **consultation_card,
                    "price": price,
                    "price_code": f"upsell.site-short.{stage.code}.consultation",
                    "price_entry_code": None,
                }
            digital_standard = sum(
                standard_amount(code, int(product["standard"]))
                for code, product in missing
            )
            digital_price = (
                int(bundle_table[str(len(missing))])
                if len(missing) > 1
                else single_card(*missing[0])["price"]
            )
            details = [*[bundle_detail(code, products) for code, _ in missing], consultation_detail]
            missing_codes = [code for code, _ in missing]
            copy = (
                OFFER_CARD_COPY["consultation_bundle"]
                if set(missing_codes) == set(digital_product_codes)
                else partial_bundle_copy(
                    missing_codes, products, includes_consultation=True,
                )
            )
            return {
                "code": "bundle:site-short-consultation",
                "composition": "bundle",
                "title": copy["title"],
                "description": copy["description"],
                "long_description": "",
                "details": details,
                "items": [*[code for code, _ in missing], "consultation"],
                "standard_price": digital_standard + consultation_card["standard_price"],
                "price": digital_price + consultation_addon,
                "price_code": f"upsell.site-short.{stage.code}.bundle-consultation",
                "price_entry_code": None,
            }

        if stage.code == "early" and placement == "day-1-offer":
            if missing:
                cards.append(single_card(*missing[0]))
                bundle = digital_bundle()
                if bundle:
                    cards.append(bundle)
        elif stage.code in {"early", "second"}:
            if missing:
                cards.append(single_card(*missing[0]))
                bundle = digital_bundle()
                if bundle:
                    cards.append(bundle)
            if consultation_missing and missing:
                cards.append(site_short_consultation_card())
        elif stage.code == "review":
            bundle = digital_bundle()
            if bundle:
                cards.append(bundle)
            elif missing:
                cards.append(single_card(*missing[0]))
            if consultation_missing and missing:
                cards.append(site_short_consultation_card())
            if consultation_missing and placement in {"day-19-offer", "closing-review"}:
                cards.append(site_short_consultation_card(standalone=True))
        elif stage.code == "last_week":
            if missing:
                cards.append(single_card(*missing[0]))
                bundle = digital_bundle()
                if bundle:
                    cards.append(bundle)
            if consultation_missing and missing:
                cards.append(site_short_consultation_card())
        else:
            cards.extend(single_card(*item, discounted=False) for item in missing)
            if consultation_missing and placement in {"day-21-offer", "offers-hub"}:
                cards.append(site_short_consultation_card(standalone=True))
    elif stage.code in {"early", "second"}:
        if missing:
            cards.append(single_card(*missing[0]))
            bundle = digital_bundle()
            if bundle:
                cards.append(bundle)
    elif stage.code == "review":
        if consultation_visible:
            cards.append(consultation_card)
            if missing:
                digital_standard = sum(standard_amount(code, int(product["standard"])) for code, product in missing)
                digital_price = int(bundle_table.get(str(len(missing)), digital_standard))
                missing_codes = [code for code, _ in missing]
                copy = (
                    OFFER_CARD_COPY["consultation_bundle"]
                    if set(missing_codes) == set(digital_product_codes)
                    else partial_bundle_copy(
                        missing_codes, products, includes_consultation=True,
                    )
                )
                cards.append({
                    "code": "bundle:consultation",
                    "composition": "bundle",
                    "title": copy["title"],
                    "description": copy["description"],
                    "details": [
                        consultation_detail,
                        *[bundle_detail(code, products) for code, _ in missing],
                    ],
                    "items": ["consultation", *[code for code, _ in missing]],
                    "standard_price": consultation_card["standard_price"] + digital_standard,
                    "price": consultation_card["price"] + digital_price,
                    "price_code": f"upsell.{stage.code}.consultation+bundle.{len(missing)}",
                    # This card combines several catalog rows, so there is no
                    # single PriceEntry to resolve again in the webhook.
                    "price_entry_code": None,
                })
        if missing:
            cards.append(single_card(*missing[0]))
    elif stage.code == "last_week":
        if consultation_visible:
            cards.append(consultation_card)
        bundle = digital_bundle()
        if bundle:
            cards.append(bundle)
        cards.extend(single_card(*item) for item in missing[: 3 - len(cards)])
    else:
        if consultation_visible:
            cards.append(consultation_card)
        cards.extend(single_card(*item, discounted=False) for item in missing[: 3 - len(cards)])
    discussion_price = catalog.get("product.discussion")
    discussion_cards = []
    if (
        discussion_price and discussion_price.enabled and discussion_price.sale_amount > 0
        and "ACCESS_MASTERCLASS" in owned and DISCUSSION_ACCESS not in owned
        and products["discussion"]["status"] == "active"
        and (user is None or discussion_access_window(db, user.id) is None)
    ):
        discussion = products["discussion"]
        price = int(discussion_price.sale_amount)
        regular = int(discussion_price.regular_amount or discussion_price.sale_amount)
        discussion_cards.append({
            "code": "single:discussion", "composition": "single",
            "title": discussion["name"], "description": discussion["description"],
            "long_description": "", "details": [], "items": ["discussion"],
            "standard_price": regular, "price": price, "price_code": discussion_price.code,
        })
        detail = bundle_detail("discussion", products)
        for card in cards:
            if card["composition"] != "bundle":
                continue
            discussion_cards.append({
                **card,
                "code": card["code"] + ":discussion",
                "title": card["title"] + " + " + discussion["name"],
                "details": [*card["details"], detail],
                "items": [*card["items"], "discussion"],
                "standard_price": card["standard_price"] + regular,
                "price": card["price"] + price,
                "price_code": card["price_code"] + "+discussion",
                "price_entry_code": None,
            })
        middle, basic = catalog.get("site.masterclass.recipes"), catalog.get("site.masterclass.basic")
        if (
            middle and middle.enabled and basic and basic.enabled and "ACCESS_RECIPES" not in owned
            and DISCUSSION_ACCESS in (middle.resource_codes or [])
        ):
            recipe_price = catalog.get("product.recipes")
            paid_base = basic.sale_amount if stage_override is not None else paid_minimal_masterclass_amount(db, user.id)
            delta = int(middle.sale_amount - paid_base) if paid_base is not None else 0
            recipes_sold_separately = any(card["items"] == ["recipes"] for card in cards)
            recipe_amount = int(recipe_price.sale_amount) if recipe_price else 0
            if recipes_sold_separately and stage.code != "standard":
                recipe_amount = min(recipe_amount, single_price)
            if recipe_price and recipe_price.enabled and price < delta <= price + recipe_amount:
                middle_name = tariff_public(db, middle.product_code or "")
                discussion_cards.insert(1, {
                    "code": "upgrade:discussion", "composition": "bundle",
                    "title": f"Перейти на тариф «{middle_name['name'] if middle_name else middle.name}»",
                    "description": "", "long_description": "",
                    "details": [bundle_detail("recipes", products), detail],
                    "items": ["recipes", "discussion"],
                    "standard_price": int(recipe_price.regular_amount or recipe_price.sale_amount) + regular,
                    "price": delta, "price_code": "upgrade:discussion", "price_entry_code": None,
                })
    purchases = purchased_products(db, user.id) if user is not None and tariff_override is None else []
    upgrade_costs = {}
    if placement == "offers-hub" and "ACCESS_MASTERCLASS" in owned and catalog:
        paid_basic = paid_minimal_masterclass_amount(db, user.id) if user is not None else None
        if paid_basic is not None or tariff_override == "MASTERCLASS_BASIC" or has_minimal_masterclass_purchase(purchases):
            upgrade_costs = masterclass_upgrade_amounts(catalog, paid_basic=paid_basic)
    upgrade_cards = []
    if upgrade_costs:
        had_discussion = user is not None and discussion_access_window(db, user.id) is not None
        for code, tariff, components in MASTERCLASS_UPGRADE_TIERS:
            items = [
                product for product in components
                if products[product]["resource"] not in owned and not (product == "discussion" and had_discussion)
            ]
            if not items or any(card["items"] == items for card in upgrade_cards):
                continue
            price = sum(upgrade_costs[product] for product in items)
            name = tariff_public(db, tariff)["name"]
            upgrade_cards.append({
                "code": f"upgrade:{code}", "composition": "bundle",
                "title": f"Перейти на тариф «{name}»", "description": "",
                "details": [bundle_detail(product, products) for product in items],
                "items": items, "price": price, "standard_price": sum(
                    standard_amount(product, int(products[product]["standard"])) for product in items
                ),
                "price_code": f"upgrade:{code}", "price_entry_code": None,
            })
        discussion_cards = [card for card in discussion_cards if card["composition"] == "single"]
        cards = [card for card in cards if card["composition"] == "single"] + upgrade_cards
    visible_expiry = None if placement == "day-1-offer" or (upgrade_costs and focus_product_code is None) else (
        aware_utc(own.expires_at).isoformat() if own and own.expires_at else None
    )
    masterclass_purchase = next(
        (
            item
            for item in purchases
            if str(item.get("product_code") or "").startswith("MASTERCLASS_")
        ),
        None,
    ) if user is not None and tariff_override is None else None
    owned_products = [{
        "code": "masterclass",
        "name": product_public(db, "masterclass")["name"],
        "tariff": tariff_override or (
            masterclass_purchase["tariff"] if masterclass_purchase else ""
        ),
    }]
    owned_products.extend(
        {"code": code, "name": product["name"]}
        for code, product in products.items()
        if product["resource"] in owned
    )
    paid_resources = owned if user is None else purchased_offer_resources(db, user.id)
    if user is not None and owned_resources_override is None:
        from app.access_routes import account_applications
        from app.application_access_service import APP_CODES, application_access_state

        application_states = {
            code: application_access_state(db, user.id, code)
            for code in APP_CODES
        }
        applications = account_applications(
            owned,
            False,
            application_states=application_states,
            dqs_revealed=application_states["dqs"]["start_open"],
            metabolism_unlocked=application_states["metabolism"]["start_open"],
        )
        owned_products.extend(
            {"code": f"app:{item['code']}", "name": item["title"]}
            for item in applications
            if item["app"] or item["code"] in paid_resources
        )
    masterclass_resources = {"ACCESS_MASTERCLASS", "ACCESS_MASTERCLASS_LEGACY"}
    for item in owned_products:
        code = item["code"]
        if code == "masterclass":
            item["purchased"] = bool(masterclass_purchase or masterclass_resources & paid_resources)
        elif code.startswith("app:"):
            item["purchased"] = code.removeprefix("app:") in paid_resources
        else:
            item["purchased"] = products[code]["resource"] in paid_resources
    focusable_product_codes = [code for code, _ in missing]
    if discussion_cards:
        focusable_product_codes.append("discussion")
    if consultation_missing:
        focusable_product_codes.append("consultation")
    if loyalty is not None:
        from app.access_routes import consultation_followup_status

        consultation_allowed = consultation_missing and not consultation_followup_status(user.id, purchases)
        cards, focusable_product_codes = cards_for(
            db, user, loyalty, owned, products, catalog, focus_product_code, consultation_allowed, consultation_card)
        if focus_product_code and focus_product_code not in focusable_product_codes:
            raise HTTPException(409, "Этот продукт сейчас недоступен для покупки")
        visible_expiry = None if focus_product_code == "consultation" else status_payload(loyalty)["expires_at"]
        upgrade_costs = {}
    elif staged:
        if "ACCESS_MASTERCLASS" not in owned:
            raise HTTPException(403, "Дополнения доступны после покупки Мастер-класса")
        paid_basic = paid_minimal_masterclass_amount(db, user.id) if user is not None else None
        top = sum(masterclass_upgrade_amounts(catalog, paid_basic=paid_basic).values())
        owned_addons = {code for code, product in products.items() if product["resource"] in owned}
        if user is not None and discussion_access_window(db, user.id) is not None:
            owned_addons.add("discussion")
        cards, focusable_product_codes = staged_masterclass_cards(
            db, user, stage.code, focus_product_code, owned_addons, products, catalog, top,
        )
        if focus_product_code and focus_product_code not in focusable_product_codes:
            raise HTTPException(409, "Этот продукт сейчас недоступен для покупки")
        visible_expiry = (aware_utc(own.expires_at).isoformat()
                          if own and own.expires_at and focus_product_code != "consultation" else None)
    elif focus_product_code == "discussion" and discussion_cards:
        cards = [*discussion_cards, *[card for card in upgrade_cards if "discussion" in card["items"]]]
    elif focus_product_code is not None:
        if focus_product_code not in focusable_product_codes:
            raise HTTPException(409, "Этот продукт сейчас недоступен для покупки")
        if focus_product_code == "consultation":
            focused_single = consultation_card
        else:
            focused_product = next(
                product for code, product in missing if code == focus_product_code
            )
            focused_single = single_card(focus_product_code, focused_product)
        focused_bundles = [
            card for card in [*cards, *discussion_cards]
            if card["composition"] == "bundle" and focus_product_code in card["items"]
        ]
        if focus_product_code == "consultation":
            # The personal account has a permanent direct consultation entry.
            # Keep the ordinary current offers below it instead of turning the
            # focused view into a consultation-only bundle list.
            cards = [
                focused_single,
                *[card for card in [*cards, *discussion_cards] if card["code"] != focused_single["code"]],
            ]
        else:
            existing_bundles = [card for card in focused_bundles if "discussion" not in card["items"]]
            discussion_bundles = [card for card in focused_bundles if "discussion" in card["items"]]
            cards = [focused_single, *existing_bundles[:2], *discussion_bundles]
    if loyalty is None and focus_product_code is None and not staged:
        cards = upgrade_cards if upgrade_costs else [*cards[:3], *discussion_cards]
    for card in cards:
        card["saving"] = card["standard_price"] - card["price"]
        card["saving_percent"] = round(card["saving"] * 100 / card["standard_price"]) if card["standard_price"] else 0
    visible_cards = cards
    visible_product_codes = {
        product_code
        for card in visible_cards
        for product_code in card["items"]
    }
    product_presentations = {
        product_code: {
            "code": product_code,
            "name": products[product_code]["name"],
            "description": products[product_code]["description"],
            "intro": products[product_code]["presentation_intro"],
            "features": products[product_code]["features"],
            "program": products[product_code]["presentation_program"],
        }
        for product_code in visible_product_codes
    }
    for product_code in ("recipes", "calories", "training", "consultation", "discussion"):
        if not include_catalog_content or product_code not in product_presentations:
            continue
        html, version = read_public_site_article(db, product_code)
        product_presentations[product_code]["canonical_html"] = html
        product_presentations[product_code]["canonical_version"] = version
    if has_lifetime_discussion(loyalty) and "discussion" in product_presentations:
        product_presentations["discussion"]["access_note"] = (LIFETIME_DISCUSSION_NOTE
            + " Стандартное описание ниже относится к обычной покупке с доступом на 30 дней.")
    product_offer_actions: dict[str, list[dict]] = {code: [] for code in visible_product_codes}
    for card in visible_cards:
        for product_code in card["items"]:
            product_offer_actions[product_code].append({
                "offer_code": card["code"],
                "composition": card["composition"],
                "title": card["title"],
                "price": card["price"],
                "standard_price": card["standard_price"],
                "saving": card["saving"],
                "saving_percent": card["saving_percent"],
                "items": card["items"],
            })
    catalog_products, _ = catalog_index(db)
    app_catalog_codes = {"dqs": "dqs_app", "strength": "strength_app", "recipes": "recipes_app", "metabolism": "metabolism_app"}
    names = {code: catalog_products[code] for code in {*products, "masterclass"} if code in catalog_products}
    names.update({f"app:{app}": catalog_products[code] for app, code in app_catalog_codes.items()})
    if include_catalog_content:
        companion_apps = {"calories": "metabolism", "training": "strength"}
        shown_apps = {companion_apps[code] for code in visible_product_codes if code in companion_apps}
        if shown_apps:
            from app.access_routes import account_applications

            summaries = {app["code"]: app["summary"] for app in account_applications(set(), False)}
            for code in shown_apps:
                app_key = f"app:{code}"
                item = names[app_key]
                product_presentations[app_key] = {
                    "name": item["fullName"],
                    "full_description": item["fullDescription"] or item["descriptor"] or summaries[code],
                }
    public_names = {code: {"full": item["fullName"], "short": item["shortName"]} for code, item in names.items()}
    return {"ok": True, "product_names": public_names, "stage": LOYALTY_STAGE if loyalty else stage.code, "stage_name": "Персональное предложение" if loyalty else stage.name, "personal_loyalty": status_payload(loyalty), "presentation": presentation["code"] if presentation else "canonical", "presentation_name": presentation["name"] if presentation else "Полный канонический каталог", "expires_at": visible_expiry, "owned_resources": sorted(owned), "owned_products": owned_products, "pricing_version_id": str(pricing_version.id) if pricing_version else None, "offers": visible_cards, "focus_product_code": focus_product_code, "focusable_product_codes": focusable_product_codes, "product_presentations": product_presentations, "product_offer_actions": product_offer_actions, "upgrade_ladder": bool(upgrade_costs), "staged_upsells": staged or loyalty is not None}


@router.get("/offers")
def offers(
    email: str,
    placement: str,
    placement_token: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, email, settings)
    if placement not in EMBED_PLACEMENTS:
        raise HTTPException(422, "unknown masterclass placement")
    require_placement(request, placement, placement_token, settings)
    payload = build_offers(
        db, user, placement, use_pricing_catalog=settings.pricing_catalog_enabled,
    )
    db.commit(); return payload


@router.get("/account-offers")
def account_offers(
    request: Request,
    email: str,
    focus_product_code: str | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Read-only offers entry from the Tilda Members Area course dashboard."""
    user = resolve_masterclass_user(
        request, db, email, settings, allow_before_group_start=True, require_legal_acceptance=False,
    )
    return build_offers(
        db,
        user,
        "offers-hub",
        use_pricing_catalog=settings.pricing_catalog_enabled,
        focus_product_code=focus_product_code,
        readonly=True,
    )


@router.post("/checkout")
def checkout(
    body: CheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings)
    if body.placement not in EMBED_PLACEMENTS:
        raise HTTPException(422, "unknown masterclass placement")
    require_placement(request, body.placement, body.placement_token, settings)
    payload = build_offers(
        db, user, body.placement, use_pricing_catalog=settings.pricing_catalog_enabled
    )
    card = next((item for item in payload["offers"] if item["code"] == body.offer_code), None)
    if not card: raise HTTPException(409, "offer is no longer available")
    command, checkout_expires = create_offer_checkout(db, user, payload, card)
    db.commit(); return {"ok": True, "cart_command": command, "expires_at": checkout_expires.isoformat()}


@router.post("/account-offers/checkout")
def account_offer_checkout(
    body: AccountOfferCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = resolve_masterclass_user(request, db, body.email, settings, allow_before_group_start=True)
    payload = build_offers(
        db,
        user,
        "offers-hub",
        use_pricing_catalog=settings.pricing_catalog_enabled,
        focus_product_code=body.focus_product_code,
        readonly=True,
    )
    card = next((item for item in payload["offers"] if item["code"] == body.offer_code), None)
    if not card:
        raise HTTPException(409, "offer is no longer available")
    command, checkout_expires = create_offer_checkout(db, user, payload, card)
    db.commit()
    return {"ok": True, "cart_command": command, "expires_at": checkout_expires.isoformat()}


def create_offer_checkout(
    db: Session, user: User, payload: dict, card: dict
) -> tuple[str, datetime]:
    checkout = create_offer_checkout_record(db, user, payload, card)
    return offer_checkout_order(checkout, int(checkout.amount)), aware_utc(checkout.expires_at)


def create_offer_checkout_record(
    db: Session, user: User, payload: dict, card: dict
) -> OfferCheckout:
    """Persist one recomputed checkout for an offer card already authorised by build_offers."""
    now = datetime.now(timezone.utc)
    # Serialise pending checkout creation for one member without introducing a
    # second checkout table or a database migration.
    db.scalar(select(User).where(User.id == user.id).with_for_update(key_share=True))
    from app.legacy_upgrade_service import CONFIRMED_PREFIX, OFFER_CODE
    from app.tilda_service import OFFER_RESOURCES

    def is_upgrade(code):
        return code == OFFER_CODE or code.startswith((CONFIRMED_PREFIX, "upgrade:"))

    rights = {OFFER_RESOURCES.get(item, item) for item in card["items"]}
    pending = db.scalars(select(OfferCheckout).where(
        OfferCheckout.user_id == user.id,
        OfferCheckout.checkout_kind == "member_offer",
        OfferCheckout.status == "pending",
        OfferCheckout.payment_id.is_not(None),
        OfferCheckout.expires_at > now,
    ))
    for invoice in pending:
        if not (payload.get("staged_upsells") or is_upgrade(card["code"]) or is_upgrade(invoice.offer_code)):
            continue
        if not rights.intersection(OFFER_RESOURCES.get(item, item) for item in invoice.items):
            continue
        if invoice.offer_code == card["code"] and invoice.items == card["items"] and invoice.amount == card["price"]:
            continue
        raise HTTPException(409, "На часть этого комплекта уже выставлен счёт. Оплатите его или дождитесь окончания его срока.")
    if card["code"] != OFFER_CODE and rights.intersection(active_resource_codes(db, user.id)):
        raise HTTPException(409, "Состав предложения изменился. Обновите страницу.")
    stage_expires = aware_utc(datetime.fromisoformat(payload["expires_at"])) if payload["expires_at"] else None
    if payload.get("personal_loyalty") and card["code"] == "single:consultation":
        stage_expires = None
    checkout_expires = min(stage_expires, now + timedelta(hours=2)) if stage_expires else now + timedelta(hours=2)
    existing = db.scalar(
        select(OfferCheckout)
        .where(
            OfferCheckout.user_id == user.id,
            OfferCheckout.checkout_kind == "member_offer",
            OfferCheckout.offer_code == card["code"],
            OfferCheckout.status == "pending",
            OfferCheckout.expires_at > now,
        )
        .order_by(OfferCheckout.created_at.desc())
    )
    if existing is not None and list(existing.items or []) == list(card["items"]):
        if Decimal(existing.amount) == Decimal(card["price"]):
            return existing
    checkout = OfferCheckout(
        user_id=user.id,
        checkout_kind="member_offer",
        pricing_version_id=uuid.UUID(payload["pricing_version_id"]) if payload.get("pricing_version_id") else None,
        price_entry_code=(
            card.get("price_entry_code", card.get("price_code"))
            if payload.get("pricing_version_id")
            else None
        ),
        offer_code=card["code"],
        title=card["title"],
        items=card["items"],
        amount=Decimal(card["price"]),
        expires_at=checkout_expires,
    )
    db.add(checkout)
    db.flush()
    return checkout


@router.get("/gate/{part}")
def recipe_gate(
    part: int,
    email: str,
    placement_token: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if part not in {1,2}: raise HTTPException(404, "recipe part not found")
    user = resolve_masterclass_user(request, db, email, settings)
    placement = f"recipes-part-{part}-gate"
    require_placement(request, placement, placement_token, settings)
    key = f"recipes_part_{part}_opened"
    event = db.scalar(select(MasterclassEvent).where(MasterclassEvent.user_id == user.id, MasterclassEvent.event_key == key))
    if not event:
        event = MasterclassEvent(user_id=user.id, event_key=key, event_type=key, placement=placement, details={})
        db.add(event); db.flush()
    allowed = "ACCESS_RECIPES" in access_codes(db, user.id)
    gate_day = next((day for day in active_course_version(db).payload["days"] if day["number"] == (7 if part == 1 else 15)), {})
    payload = {"ok": True, "part": part, "allowed": allowed, "editorialHtml": gate_day.get("accessGateHtml", ""), "editorialTitle": gate_day.get("accessGateTitle", "")}
    if allowed:
        recipe_items: list[dict] = []
        context = course_context(db)
        for day in context.manifest.get("days", []):
            for step in day.get("steps", []):
                if step.get("kind") != f"recipes-part-{part}":
                    continue
                for item in step.get("items", []):
                    if isinstance(item, str):
                        recipe_items.append({
                            "title": item,
                            "status": "ready",
                            "openable": True,
                            "required": False,
                        })
                    else:
                        recipe_items.append({
                            "title": str(item.get("title", "")),
                            "status": str(item.get("status", "ready")),
                            "openable": bool(item.get("openable", True)),
                            "required": bool(item.get("required", False)),
                        })
        if part == 1 and not recipe_items:
            recipe_items = [
                {
                    "title": str(step.get("title", "")),
                    "status": str(step.get("status", "ready")),
                    "openable": not bool(step.get("locked", False)),
                    "required": False,
                    "stepId": str(step.get("id", "")),
                }
                for day in context.manifest.get("days", [])
                for step in day.get("steps", [])
                if step.get("nested") is True
                and step.get("parentStepId") == "day-07-recipes-part-1"
            ]
        payload.update({
            "state": "content",
            "title": f"Рецепты · часть {part}",
            "message": "Доступ подтверждён. Подборка открыта и будет дополняться без изменения этой ссылки.",
            "items": recipe_items,
        })
    else:
        payload.update({"state": "offer", "message": "Этот раздел не входит в ваш текущий тариф.", "offer": build_offers(db, user, placement, use_pricing_catalog=settings.pricing_catalog_enabled)})
    db.commit(); return payload


@router.get("/admin/offer-stages")
def admin_offer_stages(
    _: str = Depends(require_admin), db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
) -> dict:
    version = active_pricing_version(db) if settings.pricing_catalog_enabled else None
    rules = OFFER_STAGE_ADMIN_RULES
    if version and staged_upsell_enabled(pricing_entry_map(db, version)):
        rules = {**rules,
                 "early": "Первые 72 часа с первого открытия дня 1.",
                 "second": "После первых 72 часов до открытия предложения на дне 19."}
    rows = list(db.scalars(select(OfferStage).order_by(OfferStage.created_at)))
    return {"ok": True, "presentation": ACTIVE_OFFER_PRESENTATION, "stages": [{"code": row.code, "name": row.name, "duration_hours": row.duration_hours, "pricing": row.pricing, "status": row.status, "runtime_rule": rules.get(row.code, "")} for row in rows]}


@router.post("/admin/offer-preview")
def admin_offer_preview(
    body: AdminOfferPreviewIn,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if body.placement not in EMBED_PLACEMENTS:
        raise HTTPException(422, "unknown masterclass placement")
    products = offer_products(db)
    unknown = set(body.owned_product_codes) - set(products)
    if unknown:
        raise HTTPException(422, "unknown preview product")
    owned_resources = {
        "ACCESS_MASTERCLASS",
        *(products[code]["resource"] for code in body.owned_product_codes),
    }
    payload = build_offers(
        db,
        None,
        body.placement,
        use_pricing_catalog=settings.pricing_catalog_enabled,
        stage_override=body.stage_code,
        owned_resources_override=owned_resources,
        tariff_override=body.tariff_name,
    )
    payload["expires_at"] = (
        (datetime.now(timezone.utc) + timedelta(hours=body.remaining_hours)).isoformat()
        if body.remaining_hours is not None
        else None
    )
    return payload


@router.get("/admin/offer-preview/clients")
def admin_offer_preview_clients(
    q: str = "",
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    query = q.strip().lower()
    if len(query) < 3:
        return {"ok": True, "clients": []}
    rows = db.execute(
        select(User.id, User.display_name, UserEmail.email_normalized)
        .join(UserEmail, UserEmail.user_id == User.id)
        .where(UserEmail.email_normalized.ilike(f"%{query}%"))
        .order_by(UserEmail.email_normalized).limit(12)
    ).all()
    return {"ok": True, "clients": [
        {"user_id": str(user_id), "name": name or "", "email": email}
        for user_id, name, email in rows
    ]}


@router.get("/admin/offer-preview/clients/{user_id}")
def admin_offer_preview_client_context(
    user_id: uuid.UUID,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "client not found")
    email = db.scalar(select(UserEmail.email_normalized).where(
        UserEmail.user_id == user.id, UserEmail.is_primary.is_(True)
    )) or db.scalar(select(UserEmail.email_normalized).where(UserEmail.user_id == user.id))
    accesses = sorted(access_codes(db, user.id))
    progress = list(db.scalars(select(MasterclassDayProgress).where(
        MasterclassDayProgress.user_id == user.id
    )))
    current_day = max((row.day_number for row in progress), default=0)
    opened = db.scalar(select(MasterclassEvent).where(
        MasterclassEvent.user_id == user.id,
        MasterclassEvent.placement.in_(EMBED_PLACEMENTS),
    ).order_by(MasterclassEvent.occurred_at.desc()))
    base = {
        "ok": True, "client": {"user_id": str(user.id), "name": user.display_name or "", "email": email},
        "accesses": accesses, "progress": {"current_day": current_day, "opened_days": sorted(row.day_number for row in progress)},
    }
    if "ACCESS_MASTERCLASS" not in accesses:
        return {**base, "state": "no_masterclass_access", "reason": "У человека нет действующего доступа к Мастер-классу.", "offer": None}
    if current_day == 0:
        return {**base, "state": "no_progress", "reason": "Прогресс Мастер-класса ещё не начат, поэтому текущей точки предложения нет.", "offer": None}
    if opened is None:
        return {**base, "state": "no_offer_opened", "reason": "Участник ещё не открывал блок с дополнительным предложением. Просмотр не запускает его вместо участника.", "offer": None}
    offer = build_offers(db, user, opened.placement, use_pricing_catalog=settings.pricing_catalog_enabled, readonly=True)
    return {**base, "state": "offer", "reason": "Показана текущая серверная витрина без изменения данных участника.", "placement": opened.placement, "offer": offer}


@router.get("/admin/embed-tokens")
def admin_embed_tokens(
    _: str = Depends(require_admin),
    settings: Settings = Depends(get_settings),
) -> dict:
    return {
        "ok": True,
        "placements": {
            placement: create_placement_token(placement, settings)
            for placement in EMBED_PLACEMENTS
        },
    }


@router.get("/admin/users")
def admin_masterclass_users(_: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(User.id, User.display_name, UserEmail.email_normalized)
        .join(UserEmail, UserEmail.user_id == User.id)
        .join(UserAccess, UserAccess.user_id == User.id)
        .join(Resource, Resource.id == UserAccess.resource_id)
        .where(
            User.status == "active",
            User.merged_into_user_id.is_(None),
            UserEmail.is_primary.is_(True),
            Resource.code == "ACCESS_MASTERCLASS",
            UserAccess.revoked_at.is_(None),
            UserAccess.paused_at.is_(None),
            (UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now)),
        )
        .distinct()
        .order_by(User.display_name, UserEmail.email_normalized)
        .limit(500)
    ).all()
    return {
        "ok": True,
        "users": [
            {"id": str(user_id), "display_name": display_name or "", "email": email}
            for user_id, display_name, email in rows
        ],
    }


@router.put("/admin/test-profile")
def admin_set_test_profile(
    body: TestProfileIn,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    try:
        user = resolve_user_for_resource(db, body.email, "ACCESS_MASTERCLASS")
    except AppAccessError as exc:
        raise HTTPException(404, str(exc)) from exc
    profile = db.get(MasterclassTestProfile, user.id)
    if not profile:
        profile = MasterclassTestProfile(user_id=user.id)
        db.add(profile)
    profile.enabled = body.enabled
    profile.day_interval_seconds = body.day_interval_seconds
    profile.notification_delay_seconds = body.notification_delay_seconds
    profile.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "ok": True,
        "user_id": str(user.id),
        "enabled": profile.enabled,
        "day_interval_seconds": profile.day_interval_seconds,
        "notification_delay_seconds": profile.notification_delay_seconds,
    }


@router.post("/admin/test-profile/reset")
def admin_reset_test_profile(
    body: TestProfileIn,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    try:
        user = resolve_user_for_resource(db, body.email, "ACCESS_MASTERCLASS")
    except AppAccessError as exc:
        raise HTTPException(404, str(exc)) from exc
    run_ids = list(db.scalars(select(QuestionnaireRun.id).where(QuestionnaireRun.user_id == user.id)))
    if run_ids:
        db.execute(delete(QuestionnaireAnswer).where(QuestionnaireAnswer.run_id.in_(run_ids)))
    for model in (
        QuestionnaireRun,
        MasterclassNotification,
        OfferCheckout,
        UserOffer,
        MasterclassStepProgress,
        MasterclassDayProgress,
        MasterclassEvent,
    ):
        db.execute(delete(model).where(model.user_id == user.id))
    resource = db.scalar(
        select(Resource).where(Resource.code == "ACCESS_MASTERCLASS")
    )
    if resource is None:
        raise HTTPException(500, "masterclass resource is not configured")
    policy = db.scalar(
        select(UserCoursePolicy).where(
            UserCoursePolicy.user_id == user.id,
            UserCoursePolicy.resource_id == resource.id,
        )
    )
    if policy is None:
        policy = UserCoursePolicy(
            user_id=user.id,
            resource_id=resource.id,
            unlock_mode="paced",
            source="manual_test_reset",
            course_policy_version=2,
        )
        db.add(policy)
    else:
        policy.unlock_mode = "paced"
        policy.source = "manual_test_reset"
        policy.course_policy_version = 2
        policy.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "ok": True,
        "user_id": str(user.id),
        "reset": True,
        "course_policy_version": policy.course_policy_version,
    }


@router.get("/admin/client-progress")
def admin_client_progress(_: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    now = datetime.now(timezone.utc)
    users = db.execute(
        select(User.id, User.display_name, UserEmail.email_normalized)
        .join(UserEmail, (UserEmail.user_id == User.id) & UserEmail.is_primary.is_(True))
        .join(UserAccess, UserAccess.user_id == User.id)
        .join(Resource, Resource.id == UserAccess.resource_id)
        .where(
            Resource.code == "ACCESS_MASTERCLASS",
            UserAccess.revoked_at.is_(None),
            UserAccess.paused_at.is_(None),
            (UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now)),
        )
        .distinct()
        .order_by(User.display_name, UserEmail.email_normalized)
    ).all()
    result = []
    for user_id, display_name, email in users:
        questionnaires = {
            row.kind: row.status
            for row in db.scalars(select(QuestionnaireRun).where(QuestionnaireRun.user_id == user_id))
        }
        messenger = db.scalar(
            select(MessengerAccount).where(
                MessengerAccount.user_id == user_id,
                MessengerAccount.platform == "telegram",
            )
        )
        profile = db.get(MasterclassTestProfile, user_id)
        result.append({
            "id": str(user_id),
            "display_name": display_name or "",
            "email": email,
            "current_day": db.scalar(select(func.max(MasterclassDayProgress.day_number)).where(MasterclassDayProgress.user_id == user_id)) or 0,
            "onboarding": questionnaires.get("onboarding", "not_started"),
            "closing_review": questionnaires.get("closing-review", "not_started"),
            "telegram": messenger.username if messenger else None,
            "test_mode": bool(profile and profile.enabled),
        })
    return {"ok": True, "users": result}


@router.put("/admin/offer-stages/{stage_code}")
def admin_update_offer_stage(stage_code: str, body: StageUpdateIn, _: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    stage = db.scalar(select(OfferStage).where(OfferStage.code == stage_code))
    if not stage: raise HTTPException(404, "offer stage not found")
    allowed_counts = {"1", "2", "3", "4"}
    if set(body.bundle) - allowed_counts or any(value < 0 or value > 1_000_000 for value in body.bundle.values()):
        raise HTTPException(422, "bundle prices must use counts 1..4")
    canonical_duration = OFFER_STAGE_DURATIONS.get(stage_code)
    if stage_code not in OFFER_STAGE_DURATIONS or body.duration_hours != canonical_duration:
        raise HTTPException(422, "offer duration is fixed by OFFERS_MODULE.md")
    stage.duration_hours = canonical_duration
    stage.pricing = {
        **(stage.pricing or {}),
        "single": body.single,
        "consultation": body.consultation,
        "bundle": body.bundle,
    }
    db.commit()
    return {"ok": True, "code": stage.code}


@router.get("/admin/summary")
def admin_masterclass_summary(_: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    return {"ok": True, "events": db.scalar(select(func.count(MasterclassEvent.id))) or 0, "questionnaires": db.scalar(select(func.count(QuestionnaireRun.id))) or 0, "active_offers": db.scalar(select(func.count(UserOffer.id)).where(UserOffer.status == "active")) or 0, "pending_notifications": db.scalar(select(func.count(MasterclassNotification.id)).where(MasterclassNotification.status == "pending")) or 0}


@router.get("/admin/user-offers")
def admin_masterclass_user_offers(_: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(UserOffer, User.display_name, UserEmail.email_normalized, OfferStage.name)
        .join(User, User.id == UserOffer.user_id)
        .join(UserEmail, (UserEmail.user_id == User.id) & UserEmail.is_primary.is_(True))
        .join(OfferStage, OfferStage.code == UserOffer.stage_code)
        .order_by(UserOffer.started_at.desc())
        .limit(200)
    ).all()
    return {
        "ok": True,
        "offers": [
            {
                "id": str(offer.id),
                "display_name": display_name or "",
                "email": email,
                "stage_code": offer.stage_code,
                "stage_name": stage_name,
                "started_at": aware_utc(offer.started_at).isoformat(),
                "expires_at": aware_utc(offer.expires_at).isoformat() if offer.expires_at else None,
                "status": (
                    "expired"
                    if offer.status == "active" and offer.expires_at and aware_utc(offer.expires_at) <= now
                    else offer.status
                ),
            }
            for offer, display_name, email, stage_name in rows
        ],
    }


@router.get("/admin/notifications")
def admin_masterclass_notifications(_: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    rows = list(db.scalars(select(MasterclassNotification).order_by(MasterclassNotification.created_at.desc()).limit(100)))
    return {
        "ok": True,
        "notifications": [
            {
                "id": str(row.id),
                "email": primary_email(db, row.user_id),
                "kind": row.notification_kind,
                "status": row.status,
                "due_at": aware_utc(row.due_at).isoformat(),
                "sent_at": aware_utc(row.sent_at).isoformat() if row.sent_at else None,
                "error": row.error_message,
            }
            for row in rows
        ],
    }
