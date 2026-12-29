from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from uuid import NAMESPACE_URL, UUID, uuid5
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import case, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app import channel_archive, editor_channel_reader, editor_media, editor_pilot
from app.strength_delivery import router as strength_delivery_router
from app.customer_lifecycle import reconcile_masterclass_presale_runs, stop_presale_runs_from_purchase_events, stop_runs_for_contact
from app.database import Base, SessionLocal, engine, get_db
from app.app_menu import REFRESH_CALLBACK, app_request, refresh_menu, send_menu
from app.engine import advance_run, due_runs, personalized_delivery, resume_callback, resume_wait_timeout, start_run
from app.delivery_registry import validate_body
from app.graph import module_graph, module_overview_graph, sequence_graph
from app.graph_authoring import GraphDraftIn, GraphPublishIn, load_source, publish_draft, save_draft
from app.maintenance import DEFAULT_MAINTENANCE_MESSAGE, MAINTENANCE_CONTENT_CODE, allowed_telegram_ids, maintenance_allows, record_maintenance_contact
from app.temporary_entry import BLOCKED_STATUSES, pause_marketing, temporary_response
from app.public_menu import COMMAND_ALIASES, COMMAND_CONTENT, send_command_message
from app.metrika import MetrikaOfflineClient, sync_offline_conversions
from app.masterclass_dispatch import dispatch_due_masterclass_notifications
from app.models import BotInstance, BotRoute, Broadcast, BroadcastRecipient, Contact, ContentItem, CrmMessengerAccount, CrmTag, CrmUser, CrmUserTag, ManualMessage, MessengerLinkToken, OwnerPaymentAlertDelivery, Sequence, SequenceRun, SequenceStep, SequenceVersion, StepDelivery, TrackingEvent, TrackingLink, TrackingLinkAlias, TrackingLinkTag, UpdateReceipt, UtmTagRule
from app.run_history import user_run_history
from app.crm_chat import (
    ChatPayload, can_edit, edit_chat_message, edit_deadline, parse_chat_payload,
    send_attachment, send_chat_text, stage_attachment, validate_chat_text,
)
from app.messenger_resolver import preferred_destination
from app.masterclass_link import consume_masterclass_link
from app.intensive_access import get_or_create_intensive_access_link
from app.web_login import consume_web_login
from app.max import MaxClient, process_max_update
from app.cross_messenger_bridge import (
    is_telegram_pair_update,
    process_max_update as process_cross_messenger_max_update,
    process_telegram_update as process_cross_messenger_telegram_update,
)
from app.max_health import MAX_CHECK_INTERVAL_SECONDS, MaxHealth, check_max_dependencies
from app.schemas import AcceleratedRunIn, AliasCreateIn, AliasStatusIn, BroadcastConfirmIn, BroadcastIn, BroadcastScheduleIn, BroadcastTestIn, ContentPublishIn, ContentUpdateIn, ContentValidateIn, LinkRuleIn, LinkRuleUpdate, ManualMessageIn, PublicMessengerStartLinkIn, PublicMessengerTouchIn, StepPresentationIn, StepUpdateIn, TagCreateIn, TrackingLinkIn, UtmParseIn, UtmRuleIn
from app.content_authoring import allowed_variables, audit_content, authoring_payload, content_usages, template_variables, variable_is_allowed
from app.content_formatting import SUPPORTED_SOURCE_FORMATS, is_placeholder_text, replace_template_values, validate_telegram_html
from app.seed import LEGACY_PREPURCHASE_CODE, PREPURCHASE_CODE, START_ENTRY_CODE, WELCOME_CODE, seed_defaults
from app.start_router import StartFacts, decision_from_facts, execute_start_decision, inspect_start
from app.telegram import TelegramClient, TelegramError
from app.operator_navigation import navigation_loop
from app.tracking import active_link, assign_first_touch, create_tracking_session, ensure_crm_identity, exact_utm_matches, generate_alias_token, normalize_value, parse_utm_url, resolve_alias, resolve_pending_channel_touch, resolve_start_payload, tag_code, tracking_query_params, tracking_session_by_payload, tracking_session_context, unresolved_utm_groups


settings = get_settings()
logger = logging.getLogger(__name__)
security = HTTPBasic(auto_error=False)
STATIC_ROOT = Path(__file__).resolve().parent.parent / "static"
ADMIN_COOKIE = "edabalans_admin"
ADMIN_SESSION_SECONDS = 60 * 60 * 24 * 30
MEDIA_TYPES = {
    "image/jpeg": ("photo", ".jpg"),
    "image/png": ("photo", ".png"),
    "image/webp": ("photo", ".webp"),
    "video/mp4": ("video", ".mp4"),
    "audio/mpeg": ("voice", ".mp3"),
    "audio/ogg": ("voice", ".ogg"),
}


@dataclass
class RuntimeHealth:
    last_poll_success: float | None = None
    last_scheduler_activity: float | None = None
    scheduler_failed: bool = False


runtime_health = RuntimeHealth()
max_health = MaxHealth()
last_metrika_sync_monotonic: float | None = None
TELEGRAM_UPDATE_MAX_ATTEMPTS = 3
telegram_update_failures: dict[str, int] = {}


def _record_scheduler_activity() -> None:
    runtime_health.last_scheduler_activity = time.monotonic()
    runtime_health.scheduler_failed = False


def _runtime_failure_reasons(now: float | None = None) -> list[str]:
    current = time.monotonic() if now is None else now
    poll_max_age = max(60.0, float(settings.telegram_polling_timeout_seconds) + 35.0)
    # One scheduler pass can legitimately take minutes during a large broadcast.
    scheduler_max_age = max(300.0, float(settings.scheduler_interval_seconds) * 10.0)
    reasons: list[str] = []
    if not settings.telegram_test_bot_token:
        reasons.append("telegram_token_missing")
    if settings.telegram_api_base_url and not settings.telegram_gateway_token:
        reasons.append("telegram_gateway_token_missing")
    if not settings.telegram_polling_enabled:
        reasons.append("polling_disabled")
    elif runtime_health.last_poll_success is None or current - runtime_health.last_poll_success > poll_max_age:
        reasons.append("polling_stale")
    if not settings.scheduler_enabled:
        reasons.append("scheduler_disabled")
    elif runtime_health.scheduler_failed:
        reasons.append("scheduler_failed")
    elif runtime_health.last_scheduler_activity is None or current - runtime_health.last_scheduler_activity > scheduler_max_age:
        reasons.append("scheduler_stale")
    return reasons


def client() -> TelegramClient:
    if not settings.telegram_test_bot_token:
        raise HTTPException(503, "Telegram token is not configured")
    return TelegramClient(
        settings.telegram_test_bot_token,
        proxy_url=settings.telegram_proxy_url,
        api_base_url=settings.telegram_api_base_url,
        gateway_token=settings.telegram_gateway_token,
        channel_id=settings.telegram_channel_id,
    )


def _owner_payment_alert_signature(notification_id: str, message_text: str) -> str:
    payload = f"{notification_id}\n{message_text}".encode("utf-8")
    return hmac.new(settings.app_auth_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _owner_payment_alert_contact(session: Session) -> Contact | None:
    telegram_user_id = settings.payment_owner_telegram_user_id.strip()
    if not telegram_user_id:
        return None
    contacts = session.scalars(
        select(Contact)
        .join(BotInstance, BotInstance.id == Contact.bot_instance_id)
        .where(
            BotInstance.is_active.is_(True),
            Contact.telegram_user_id == telegram_user_id,
            Contact.status == "active",
        )
        .order_by(Contact.last_seen_at.desc())
        .limit(2)
    ).all()
    return contacts[0] if len(contacts) == 1 else None


def _owner_payment_alert_digest(message_text: str) -> str:
    return hashlib.sha256(message_text.encode("utf-8")).hexdigest()


def finance_client() -> TelegramClient:
    if not settings.finance_telegram_bot_token:
        raise HTTPException(503, "Finance Telegram token is not configured")
    return TelegramClient(
        settings.finance_telegram_bot_token,
        proxy_url=settings.telegram_proxy_url,
        api_base_url=settings.telegram_api_base_url,
        gateway_token=settings.telegram_gateway_token,
    )


def max_client() -> MaxClient:
    if not settings.max_bot_token:
        raise HTTPException(503, "MAX token is not configured")
    return MaxClient(
        settings.max_bot_token,
        bot_username=settings.max_bot_username,
        channel_url=settings.max_channel_url,
        contact_url=settings.max_contact_url,
    )


def _admin_cookie_domain(request: Request) -> str | None:
    host = (request.url.hostname or "").lower()
    return ".edabalans.ru" if host == "edabalans.ru" or host.endswith(".edabalans.ru") else None


def bridge_max_client() -> MaxClient:
    if not settings.bridge_max_bot_token:
        raise HTTPException(503, "MAX token for cross-messenger relay is not configured")
    return MaxClient(settings.bridge_max_bot_token)


def _session_token(username: str, expires_at: int) -> str:
    payload = base64.urlsafe_b64encode(f"{username}|{expires_at}".encode()).decode().rstrip("=")
    signature = hmac.new(settings.admin_password.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def _session_username(request: Request) -> str | None:
    token = request.cookies.get(ADMIN_COOKIE, "")
    try:
        payload, signature = token.rsplit(".", 1)
        expected = hmac.new(settings.admin_password.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not secrets.compare_digest(signature, expected):
            return None
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode()
        username, expires = decoded.rsplit("|", 1)
        if username != settings.admin_username or int(expires) < int(time.time()):
            return None
        return username
    except (ValueError, UnicodeDecodeError):
        return None


def _admin_identity(request: Request, credentials: HTTPBasicCredentials | None = None) -> str | None:
    if not settings.admin_username or not settings.admin_password:
        return None
    cookie_username = _session_username(request)
    if cookie_username:
        return cookie_username
    valid = credentials and secrets.compare_digest(credentials.username, settings.admin_username) and secrets.compare_digest(credentials.password, settings.admin_password)
    return credentials.username if valid else None


def require_admin(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)) -> str:
    identity = _admin_identity(request, credentials)
    if not identity:
        raise HTTPException(401, "Authentication required")
    return identity


def _bot(session: Session) -> BotInstance:
    bot = session.scalar(select(BotInstance).where(BotInstance.code == "test"))
    if not bot:
        raise HTTPException(503, "Bot is not initialized")
    return bot


def _upsert_contact(session: Session, bot: BotInstance, user: dict, chat: dict, *, update_status: bool = True) -> Contact:
    telegram_id = str(user["id"])
    contact = session.scalar(select(Contact).where(Contact.bot_instance_id == bot.id, Contact.telegram_user_id == telegram_id))
    if not contact:
        contact = Contact(bot_instance_id=bot.id, telegram_user_id=telegram_id, chat_id=str(chat["id"]))
        session.add(contact)
    contact.chat_id = str(chat["id"])
    contact.username = user.get("username")
    contact.first_name = user.get("first_name")
    contact.last_name = user.get("last_name")
    contact.language_code = user.get("language_code")
    contact.last_seen_at = datetime.now(UTC)
    if update_status and (not settings.temporary_intensive_entry_enabled or contact.status not in BLOCKED_STATUSES):
        contact.status = "active"
    session.flush()
    ensure_crm_identity(session, contact, user)
    return contact


def _maintenance_allows_contact(contact: Contact) -> bool:
    return maintenance_allows(
        settings.telegram_maintenance_mode,
        settings.telegram_maintenance_allowed_user_ids,
        contact.telegram_user_id,
    )


def _maintenance_notice(session: Session) -> ContentItem | SimpleNamespace:
    item = session.scalar(select(ContentItem).where(ContentItem.code == MAINTENANCE_CONTENT_CODE))
    if item:
        return item
    return SimpleNamespace(
        code=MAINTENANCE_CONTENT_CODE,
        title="Режим ремонта",
        body_source=DEFAULT_MAINTENANCE_MESSAGE,
        media_kind=None,
        media_path=None,
        telegram_file_id=None,
    )


def _handle_maintenance_contact(
    session: Session,
    contact: Contact,
    update_id: str,
    interaction_type: str,
    metadata: dict | None = None,
) -> None:
    record_maintenance_contact(session, contact, update_id, interaction_type, metadata)
    client().send_content(contact.chat_id, _maintenance_notice(session), {})


def _record_incoming_message(session: Session, contact: Contact, message: dict) -> None:
    text_value = (message.get("text") or message.get("caption") or "").strip()
    media_kind = next((kind for kind in ("photo", "video", "video_note", "voice", "audio", "document", "sticker") if message.get(kind)), None)
    body = text_value
    if media_kind:
        label = {
            "photo": "Фото",
            "video": "Видео",
            "video_note": "Видеокружок",
            "voice": "Голосовое",
            "audio": "Аудио",
            "document": "Файл",
            "sticker": "Стикер",
        }[media_kind]
        body = f"[{label}]" + (f" {text_value}" if text_value else "")
    if not body:
        body = "[Неподдерживаемый тип сообщения]"
    session.add(ManualMessage(
        contact_id=contact.id,
        direction="in",
        body_source=body,
        status="received",
        platform_message_id=str(message.get("message_id", "")) or None,
    ))


def _validate_media_reference(media_path: str | None) -> None:
    if not media_path or media_path.startswith(("https://", "http://")):
        return
    candidate = Path(media_path)
    if not candidate.is_absolute():
        if "/" not in media_path and "\\" not in media_path:
            return  # Telegram file_id
        raise HTTPException(422, "Локальное медиа должно быть загружено через админку")
    root = Path(settings.media_root).resolve()
    try:
        candidate.resolve().relative_to(root)
    except ValueError:
        raise HTTPException(422, "Локальное медиа находится вне разрешённого каталога") from None


def _broadcast_contacts(session: Session, row: Broadcast) -> list[Contact]:
    segment = row.segment or {}
    query = select(Contact).where(
        Contact.status == segment.get("status", "active"),
    )
    telegram_ids = [str(value) for value in segment.get("telegram_user_ids", []) if str(value).strip()]
    if telegram_ids:
        query = query.where(Contact.telegram_user_id.in_(telegram_ids))
    for tag_id in dict.fromkeys(segment.get("tag_ids", [])):
        query = query.where(Contact.user_id.in_(select(CrmUserTag.user_id).where(CrmUserTag.tag_id == tag_id)))
    product_codes = list(dict.fromkeys(segment.get("product_codes", [])))
    if product_codes:
        query = query.where(text("""
            EXISTS (
                SELECT 1 FROM payments p
                JOIN products pr ON pr.id = p.product_id
                WHERE p.user_id = tg_contacts.user_id
                  AND p.payment_status = 'paid'
                  AND pr.code = ANY(:broadcast_product_codes)
            )
        """)).params(broadcast_product_codes=product_codes)
    access_codes = list(dict.fromkeys(segment.get("access_codes", [])))
    if access_codes:
        query = query.where(text("""
            EXISTS (
                SELECT 1 FROM user_accesses ua
                JOIN resources r ON r.id = ua.resource_id
                WHERE ua.user_id = tg_contacts.user_id
                  AND ua.revoked_at IS NULL
                  AND ua.paused_at IS NULL
                  AND (ua.expires_at IS NULL OR ua.expires_at > now())
                  AND r.code = ANY(:broadcast_access_codes)
            )
        """)).params(broadcast_access_codes=access_codes)
    selected: list[Contact] = []
    seen_users: set[str] = set()
    for contact in session.scalars(query.order_by(Contact.created_at)):
        if not contact.user_id:
            if _maintenance_allows_contact(contact):
                selected.append(contact)
            continue
        if contact.user_id in seen_users:
            continue
        destination = preferred_destination(session, contact.user_id)
        if destination is None:
            continue
        target = session.get(Contact, destination.contact_id)
        if target is None:
            continue
        if not _is_max_contact(session, target) and not _maintenance_allows_contact(target):
            continue
        selected.append(target)
        seen_users.add(contact.user_id)
    return selected


def _snapshot_broadcast_recipients(session: Session, row: Broadcast) -> list[Contact]:
    contacts = _broadcast_contacts(session, row)
    existing = set(session.scalars(select(BroadcastRecipient.contact_id).where(BroadcastRecipient.broadcast_id == row.id)))
    for contact in contacts:
        if contact.id not in existing:
            session.add(BroadcastRecipient(broadcast_id=row.id, contact_id=contact.id))
    session.flush()
    return contacts


def _send_broadcast_content(session: Session, contact: Contact, content: ContentItem, configuration: dict, sender) -> str:
    rendered, rendered_configuration = personalized_delivery(session, contact, content, configuration)
    if "{{" in (rendered.body_source or "") or "{{" in str(rendered_configuration):
        raise RuntimeError(f"Unresolved delivery template: {rendered.code}")
    validate_body("scheduled_broadcast", rendered.body_source)
    message_id = sender.send_content(contact.chat_id, rendered, rendered_configuration)
    if rendered is not content and rendered.telegram_file_id:
        content.telegram_file_id = rendered.telegram_file_id
    return message_id


def _deliver_broadcast(
    session: Session,
    row: Broadcast,
    tg: TelegramClient | None,
    max_sender: MaxClient | None = None,
    *,
    snapshot: bool = False,
) -> tuple[int, int]:
    if settings.temporary_intensive_entry_enabled:
        row.status = "paused"
        session.commit()
        return 0, 0
    if snapshot:
        _snapshot_broadcast_recipients(session, row)
    row.status = "sending"; row.started_at = row.started_at or datetime.now(UTC)
    content = session.get(ContentItem, row.content_item_id)
    configuration = {"buttons": (row.segment or {}).get("_buttons", [])}
    sent = failed = 0
    for recipient in session.scalars(select(BroadcastRecipient).where(BroadcastRecipient.broadcast_id == row.id, BroadcastRecipient.status == "pending")):
        _record_scheduler_activity()
        contact = session.get(Contact, recipient.contact_id)
        contact_user_id = getattr(contact, "user_id", None) if contact else None
        if contact_user_id:
            destination = preferred_destination(session, contact_user_id)
            contact = session.get(Contact, destination.contact_id) if destination else None
        if not contact:
            recipient.status = "failed"
            recipient.error_message = "preferred messenger is unavailable or ambiguous"
            failed += 1
            continue
        sender = (
            _sequence_sender(session, contact, tg, max_sender)
            if contact_user_id
            else tg
        )
        if sender is None:
            recipient.status = "failed"
            recipient.error_message = "preferred messenger sender is unavailable"
            failed += 1
            continue
        if sender is tg and not _maintenance_allows_contact(contact):
            recipient.status = "skipped_maintenance"
            continue
        try:
            recipient.platform_message_id = _send_broadcast_content(session, contact, content, configuration, sender)
            recipient.status = "sent"; recipient.sent_at = datetime.now(UTC); sent += 1
        except Exception as exc:
            message = str(exc)
            recipient.status = "failed"; recipient.error_message = message; failed += 1
            if "blocked by the user" in message.lower() or "chat not found" in message.lower():
                contact.status = "blocked"
        _record_scheduler_activity()
    row.status = "completed" if not failed else "completed_with_errors"; row.finished_at = datetime.now(UTC)
    session.commit()
    return sent, failed


def dispatch_masterclass_notifications(
    session: Session,
    sender: TelegramClient | MaxClient,
    platform: str = "telegram",
) -> dict[str, int]:
    common = {
        "course_url": settings.masterclass_course_url,
        "account_url": settings.masterclass_account_url,
        "allowed_telegram_ids": (
            settings.telegram_maintenance_allowed_user_ids
            if platform == "telegram" and settings.telegram_maintenance_mode
            else None
        ),
        "platform": platform,
        "progress_callback": _record_scheduler_activity,
    }
    if platform == "max":
        if settings.postpurchase_dispatch_enabled:
            return dispatch_due_masterclass_notifications(
                session,
                sender,
                settings.masterclass_offers_url,
                test_only=settings.postpurchase_test_only,
                **common,
            )
        return dispatch_due_masterclass_notifications(
            session,
            sender,
            settings.masterclass_offers_url,
            notification_kinds={
                "dqs_app_link",
                "metabolism_app_link",
                "closing_review_copy",
                "current_diet_questionnaire",
                "messenger_identity",
                "messenger_questionnaire",
            },
            **common,
        )
    if settings.postpurchase_dispatch_enabled:
        return dispatch_due_masterclass_notifications(
            session,
            sender,
            settings.masterclass_offers_url,
            test_only=settings.postpurchase_test_only,
            **common,
        )
    return dispatch_due_masterclass_notifications(
        session,
        sender,
        settings.masterclass_offers_url,
        notification_kinds={
            "strength_workout_completed",
            "owner_planning_summary",
            "dqs_app_link",
            "metabolism_app_link",
            "closing_review_copy",
            "messenger_identity",
            "messenger_questionnaire",
        },
        **common,
    )


def _sequence_sender(
    session: Session,
    contact: Contact,
    telegram_sender: TelegramClient | None,
    max_sender: MaxClient | None,
):
    bot_code = session.scalar(select(BotInstance.code).where(BotInstance.id == contact.bot_instance_id))
    return max_sender if bot_code == "max" else telegram_sender


def _is_max_contact(session: Session, contact: Contact) -> bool:
    return session.scalar(
        select(BotInstance.code).where(BotInstance.id == contact.bot_instance_id)
    ) == "max"


def scheduler_iteration() -> None:
    with SessionLocal() as session:
        if settings.temporary_intensive_entry_enabled:
            pause_marketing(session)
            session.commit()
        tg = TelegramClient(
            settings.telegram_test_bot_token,
            proxy_url=settings.telegram_proxy_url,
            api_base_url=settings.telegram_api_base_url,
            gateway_token=settings.telegram_gateway_token,
            channel_id=settings.telegram_channel_id,
        ) if settings.telegram_test_bot_token else None
        max_sender = MaxClient(
            settings.max_bot_token,
            bot_username=settings.max_bot_username,
            channel_url=settings.max_channel_url,
            contact_url=settings.max_contact_url,
        ) if settings.max_bot_token else None
        if tg or max_sender:
            stopped_presale = stop_presale_runs_from_purchase_events(session)
            stopped_presale += reconcile_masterclass_presale_runs(session)
            if stopped_presale:
                session.commit()
            for run in due_runs(session):
                _record_scheduler_activity()
                contact = session.get(Contact, run.contact_id)
                if not contact:
                    continue
                delivery_contact = contact
                if contact.user_id and (run.context or {}).get("delivery_intent") != "explicit_exact":
                    destination = preferred_destination(session, contact.user_id)
                    if destination is None:
                        run.status = "error"
                        run.next_action_at = None
                        run.last_error = "preferred messenger is unavailable or ambiguous"
                        session.commit()
                        continue
                    delivery_contact = session.get(Contact, destination.contact_id)
                sender = _sequence_sender(session, delivery_contact, tg, max_sender)
                if sender is None:
                    continue
                if sender is tg and not _maintenance_allows_contact(delivery_contact):
                    continue
                if run.status == "waiting":
                    resume_wait_timeout(session, run)
                advance_run(session, run, sender, delivery_contact=delivery_contact)
                _record_scheduler_activity()
            if tg or max_sender:
                scheduled = session.scalars(select(Broadcast).where(Broadcast.status == "scheduled", Broadcast.scheduled_at <= datetime.now(UTC))).all()
                for broadcast in scheduled:
                    _deliver_broadcast(session, broadcast, tg, max_sender)
            if tg:
                dispatch_masterclass_notifications(session, tg)
            if max_sender:
                dispatch_masterclass_notifications(session, max_sender, platform="max")
            _record_scheduler_activity()
        _record_scheduler_activity()


def metrika_sync_iteration() -> None:
    global last_metrika_sync_monotonic
    if (
        not settings.yandex_metrika_offline_enabled
        or not settings.yandex_oauth_token
        or not settings.yandex_metrika_counter_id
        or (
            last_metrika_sync_monotonic is not None
            and time.monotonic() - last_metrika_sync_monotonic
            < settings.yandex_metrika_offline_interval_seconds
        )
    ):
        return
    last_metrika_sync_monotonic = time.monotonic()
    with SessionLocal() as session:
        sync_offline_conversions(
            session,
            MetrikaOfflineClient(
                settings.yandex_oauth_token,
                settings.yandex_metrika_counter_id,
            ),
        )


async def scheduler_loop() -> None:
    while True:
        try:
            if runtime_health.last_scheduler_activity is None:
                # Give the first real iteration its normal processing window.
                # Subsequent freshness is recorded only after a successful pass.
                runtime_health.last_scheduler_activity = time.monotonic()
            # Telegram sends are synchronous and may take minutes for a broadcast.
            # Keep them away from the event loop so readiness remains observable.
            await asyncio.to_thread(scheduler_iteration)
        except Exception:
            # A run keeps its own error. A scheduler-level failure is retried next tick.
            runtime_health.scheduler_failed = True
            logger.exception("Telegram scheduler iteration failed")
        await asyncio.sleep(settings.scheduler_interval_seconds)


async def metrika_sync_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(metrika_sync_iteration)
        except Exception:
            logger.exception("Yandex Metrika offline conversion sync failed")
        await asyncio.sleep(
            min(
                settings.scheduler_interval_seconds,
                settings.yandex_metrika_offline_interval_seconds,
            )
        )


async def max_health_loop() -> None:
    while True:
        try:
            max_health.reasons = await asyncio.to_thread(
                check_max_dependencies,
                max_client(),
                f"{settings.telegram_public_base_url.rstrip('/')}/api/messaging/max/webhook",
                settings.max_webhook_secret,
            )
            max_health.checked_at = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception:
            max_health.reasons = ["max_check_failed"]
            max_health.checked_at = time.monotonic()
            logger.error("MAX dependency check failed")
        await asyncio.sleep(MAX_CHECK_INTERVAL_SECONDS)


async def polling_loop() -> None:
    tg = TelegramClient(
        settings.telegram_test_bot_token,
        proxy_url=settings.telegram_proxy_url,
        api_base_url=settings.telegram_api_base_url,
        gateway_token=settings.telegram_gateway_token,
        channel_id=settings.telegram_channel_id,
    )
    offset: int | None = None
    webhook_removed = False
    while True:
        try:
            if not webhook_removed:
                await asyncio.to_thread(tg.delete_webhook)
                webhook_removed = True
            updates = await asyncio.to_thread(
                tg.get_updates,
                offset,
                settings.telegram_polling_timeout_seconds,
            )
            for update in updates:
                update_id = str(update.get("update_id") or "")
                try:
                    with SessionLocal() as session:
                        process_update(update, session)
                except Exception as exc:
                    attempts = telegram_update_failures.get(update_id, 0) + 1
                    telegram_update_failures[update_id] = attempts
                    if attempts < TELEGRAM_UPDATE_MAX_ATTEMPTS:
                        raise
                    logger.exception(
                        "Telegram update %s moved to dead letter after %s attempts",
                        update_id,
                        attempts,
                    )
                    with SessionLocal() as session:
                        bot = _bot(session)
                        receipt_id = f"{bot.id}:{update_id}"
                        if not session.get(UpdateReceipt, receipt_id):
                            session.add(UpdateReceipt(
                                update_id=receipt_id,
                                bot_instance_id=bot.id,
                                update_type="dead_letter",
                            ))
                            session.add(TrackingEvent(
                                event_type="telegram_update_dead_letter",
                                deduplication_key=f"telegram:{update_id}:dead_letter",
                                metadata_json={
                                    "update_id": update_id,
                                    "update_type": next(
                                        (key for key in (
                                            "message",
                                            "callback_query",
                                            "my_chat_member",
                                            "chat_member",
                                            "chat_join_request",
                                        ) if update.get(key)),
                                        "unknown",
                                    ),
                                    "attempts": attempts,
                                    "error_type": type(exc).__name__,
                                    "error": str(exc)[:500],
                                },
                            ))
                            session.commit()
                telegram_update_failures.pop(update_id, None)
                offset = int(update["update_id"]) + 1
            runtime_health.last_poll_success = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Network and Telegram outages are retried without acknowledging the update.
            logger.exception("Telegram polling iteration failed")
            await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.auto_create_schema:
        Base.metadata.create_all(engine)
    with SessionLocal() as session:
        seed_defaults(
            session,
            settings.telegram_test_bot_username,
            enable_subscription_checks=bool(settings.telegram_channel_id),
        )
    tasks = []
    for role in ("technical", "finance", "marketing"):
        if settings.telegram_polling_enabled and getattr(settings, f"{role}_telegram_bot_token") and getattr(settings, f"{role}_telegram_recipient_ids"):
            tasks.append(asyncio.create_task(navigation_loop(settings, role)))
    if settings.max_bot_token:
        tasks.append(asyncio.create_task(max_health_loop()))
    if settings.scheduler_enabled:
        tasks.append(asyncio.create_task(scheduler_loop()))
    if (
        settings.yandex_metrika_offline_enabled
        and settings.yandex_oauth_token
        and settings.yandex_metrika_counter_id
    ):
        tasks.append(asyncio.create_task(metrika_sync_loop()))
    if settings.telegram_polling_enabled and settings.telegram_test_bot_token:
        tasks.append(asyncio.create_task(polling_loop()))
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="edabalans Telegram service", version="0.1.0", lifespan=lifespan)
app.include_router(strength_delivery_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.public_link_allowed_origins_list,
    allow_credentials=False,
    allow_methods=["POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


def _public_start_alias(
    session: Session,
    body: PublicMessengerStartLinkIn,
) -> tuple[TrackingLink, TrackingLinkAlias]:
    if body.alias:
        alias, warning_suffix = resolve_alias(session, body.alias)
        link = active_link(session, alias)
        if warning_suffix or not alias or not link:
            raise HTTPException(404, "Campaign alias not found")
    else:
        link = session.get(TrackingLink, body.rule_id)
        if not link or link.status != "active" or not link.is_active:
            raise HTTPException(404, "Campaign rule not found")
        alias = session.scalar(
            select(TrackingLinkAlias)
            .where(
                TrackingLinkAlias.tracking_link_id == link.id,
                TrackingLinkAlias.status == "active",
            )
            .order_by(TrackingLinkAlias.created_at)
        )
        if not alias:
            raise HTTPException(409, "Campaign rule has no active alias")
    if link.target_kind not in {"bot_start", "channel_entry"}:
        raise HTTPException(422, "Campaign must target bot start or channel entry")
    return link, alias


def _messenger_start_base(messenger: str, *, channel_entry: bool = False) -> str:
    if messenger == "max":
        username = settings.max_bot_username.lstrip("@")
        if not username:
            raise HTTPException(503, "MAX bot is not configured")
        return f"https://max.ru/{username}?startapp=" if channel_entry else f"https://max.ru/{username}?start="
    username = settings.telegram_test_bot_username.lstrip("@")
    if not username:
        raise HTTPException(503, "Telegram bot is not configured")
    return f"https://t.me/{username}/channel?startapp=" if channel_entry else f"https://t.me/{username}?start="


def _record_landing_entry(
    session: Session,
    payload: str,
    *,
    expected_entry: str,
    event_type: str,
) -> tuple[TrackingEvent, str]:
    row = tracking_session_by_payload(session, payload)
    if not row:
        raise HTTPException(404, "Prepared messenger link not found")
    context = tracking_session_context(session, row)
    if context.get("entry") != expected_entry or context.get("messenger") not in {"tg", "max"}:
        raise HTTPException(409, "Prepared messenger link has another entry method")
    event = session.scalar(
        select(TrackingEvent).where(
            TrackingEvent.deduplication_key == f"{event_type}:{row.id}"
        )
    )
    if not event:
        event = TrackingEvent(
            tracking_link_id=row.tracking_link_id,
            alias_id=row.alias_id,
            event_type=event_type,
            metadata_json={
                "raw_query": dict(row.raw_query or {}),
                **context,
            },
            deduplication_key=f"{event_type}:{row.id}",
        )
        session.add(event)
    return event, context["messenger"]


@app.post("/bot/public/start-link")
def public_messenger_start_link(
    body: PublicMessengerStartLinkIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_db),
) -> dict:
    link, alias = _public_start_alias(session, body)
    raw_query = {
        key: value
        for key in (
            "landing_variant",
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_content",
            "utm_term",
            "yclid",
        )
        if (value := getattr(body, key)) is not None
    }
    payload, tracking_row = create_tracking_session(session, link, alias, raw_query)
    session.flush()
    base = _messenger_start_base(body.messenger, channel_entry=link.target_kind == "channel_entry")
    mobile_hint = request.headers.get("sec-ch-ua-mobile", "") == "?1"
    user_agent = request.headers.get("user-agent", "").casefold()
    device = "mobile" if mobile_hint or any(marker in user_agent for marker in ("android", "iphone", "ipad", "mobile")) else "desktop"
    session.add(
        TrackingEvent(
            tracking_link_id=link.id,
            alias_id=alias.id,
            event_type="link_prepared",
            metadata_json={
                "raw_query": raw_query,
                "path_token": alias.token,
                "journey_id": tracking_row.id,
                "entry": body.entry,
                "messenger": body.messenger,
                "device": device,
                "browser_context": body.browser_context,
                "source_bot": settings.max_bot_username if body.messenger == "max" else settings.telegram_test_bot_username,
            },
            deduplication_key=f"link_prepared:{tracking_row.id}",
        )
    )
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return {
        "messenger": body.messenger,
        "entry": body.entry,
        "deep_link": f"{base}{payload}",
        "fallback_url": f"{base}{alias.token}",
        "payload": payload,
        "click_url": f"{settings.telegram_public_base_url.rstrip('/') or 'https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai'}/api/messaging/start-link/click",
        "qr_url": f"{settings.telegram_public_base_url.rstrip('/') or 'https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai'}/q/{payload}",
        "expires_in_seconds": 7 * 24 * 60 * 60,
    }


@app.post("/bot/public/start-link/click", status_code=204)
def public_messenger_button_click(
    body: PublicMessengerTouchIn,
    session: Session = Depends(get_db),
) -> Response:
    _record_landing_entry(
        session,
        body.payload,
        expected_entry="button",
        event_type="landing_button_click",
    )
    session.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@app.get("/q/{payload}", include_in_schema=False)
def public_messenger_qr_scan(
    payload: str,
    session: Session = Depends(get_db),
) -> Response:
    if len(payload) > 64:
        raise HTTPException(404, "Prepared messenger link not found")
    event, messenger = _record_landing_entry(
        session,
        payload,
        expected_entry="qr",
        event_type="landing_qr_scan",
    )
    session.commit()
    return RedirectResponse(
        f"{_messenger_start_base(messenger, channel_entry=session.get(TrackingLink, event.tracking_link_id).target_kind == 'channel_entry')}{payload}",
        status_code=307,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/bot", include_in_schema=False)
def bot_admin(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)) -> FileResponse:
    page = "index.html" if _admin_identity(request, credentials) else "login.html"
    return FileResponse(STATIC_ROOT / page)


@app.get("/bot/editor", dependencies=[Depends(require_admin)], include_in_schema=False)
def editor_pilot_page() -> FileResponse:
    _pilot_enabled()
    return FileResponse(STATIC_ROOT / "editor-pilot.html")


@app.get("/bot/{asset_name}", include_in_schema=False)
def bot_admin_asset(asset_name: str) -> FileResponse:
    if asset_name not in {"admin-favicon.svg", "app.js", "login.js", "styles.css", "module-map.css", "editor-pilot.js"}:
        raise HTTPException(404)
    headers = {"Cache-Control": "no-store"} if asset_name == "login.js" else None
    return FileResponse(STATIC_ROOT / asset_name, headers=headers)


@app.post("/bot-api/login")
def bot_login(body: dict, request: Request, response: Response) -> dict:
    username = str(body.get("username", "")).strip().lower()
    password = str(body.get("password", ""))
    valid = (
        settings.admin_username
        and settings.admin_password
        and secrets.compare_digest(username, settings.admin_username.lower())
        and secrets.compare_digest(password, settings.admin_password)
    )
    if not valid:
        raise HTTPException(401, "Неверная почта или пароль")
    expires_at = int(time.time()) + ADMIN_SESSION_SECONDS
    if _admin_cookie_domain(request):
        response.delete_cookie(ADMIN_COOKIE, path="/")
    response.set_cookie(
        ADMIN_COOKIE,
        _session_token(settings.admin_username, expires_at),
        max_age=ADMIN_SESSION_SECONDS,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
        domain=_admin_cookie_domain(request),
    )
    return {"ok": True}


@app.post("/bot-api/logout")
def bot_logout(request: Request, response: Response) -> dict:
    response.delete_cookie(ADMIN_COOKIE, path="/")
    if _admin_cookie_domain(request):
        response.delete_cookie(ADMIN_COOKIE, path="/", domain=_admin_cookie_domain(request))
    return {"ok": True}


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "scheduler": settings.scheduler_enabled,
        "polling": settings.telegram_polling_enabled,
        "bot": settings.telegram_test_bot_username,
        "maintenance": settings.telegram_maintenance_mode,
    }


@app.get("/ready")
def ready(db: Session = Depends(get_db)) -> JSONResponse:
    reasons = _runtime_failure_reasons()
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Telegram readiness database check failed")
        reasons.append("database_unavailable")
    is_ready = not reasons
    return JSONResponse(
        status_code=200 if is_ready else 503,
        content={
            "status": "ready" if is_ready else "unavailable",
            "reasons": reasons,
            "telegram_route": (
                "relay"
                if settings.telegram_api_base_url
                else "proxy"
                if settings.telegram_proxy_url
                else "direct"
            ),
        },
    )


@app.get("/ready/max")
def max_ready(db: Session = Depends(get_db)) -> JSONResponse:
    reasons = []
    if not settings.max_bot_token:
        reasons.append("max_token_missing")
    if not settings.max_webhook_secret:
        reasons.append("max_webhook_secret_missing")
    if not settings.telegram_public_base_url:
        reasons.append("max_public_url_missing")
    reasons.extend(reason for reason in _runtime_failure_reasons() if reason.startswith("scheduler_"))
    reasons.extend(max_health.failure_reasons())
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        reasons.append("database_unavailable")
    return JSONResponse(
        status_code=503 if reasons else 200,
        content={"status": "unavailable" if reasons else "ready", "reasons": reasons, "messenger": "max"},
        headers={"Cache-Control": "no-store"},
    )


def _go_response(token: str, request: Request, session: Session) -> Response:
    alias, suffix_warning = resolve_alias(session, token)
    link = active_link(session, alias)
    if not link or not alias:
        raise HTTPException(404, "Ссылка не найдена или отключена")
    query = tracking_query_params(request.query_params.multi_items())
    start_payload = alias.token
    requested_messenger = request.query_params.get("to", "").strip().lower()
    browser_context = (request.query_params.get("browser_context") or request.cookies.get("edabalans_visitor") or "")[:512]
    if (query or browser_context) and link.target_kind in {"bot_start", "channel_entry"}:
        start_payload, tracking_row = create_tracking_session(session, link, alias, query)
        session.flush()
        session.add(TrackingEvent(tracking_link_id=link.id, alias_id=alias.id,
            event_type="link_prepared", deduplication_key=f"link_prepared:{tracking_row.id}",
            metadata_json={"raw_query": query, "path_token": alias.token,
                "journey_id": tracking_row.id, "entry": "button",
                "messenger": "max" if requested_messenger == "max" else "tg",
                "browser_context": browser_context,
                "source_bot": settings.max_bot_username if requested_messenger == "max" else settings.telegram_test_bot_username}))
    if link.target_kind == "channel_invite":
        destination = alias.telegram_invite_url
    elif link.target_kind == "channel_entry":
        messenger = "max" if requested_messenger == "max" else "telegram"
        destination = _messenger_start_base(messenger, channel_entry=True) + start_payload
    elif requested_messenger == "max":
        if not settings.max_bot_username:
            raise HTTPException(409, "MAX-бот ещё не настроен")
        destination = f"https://max.ru/{settings.max_bot_username.lstrip('@')}?start={start_payload}"
    else:
        destination = f"https://t.me/{settings.telegram_test_bot_username.lstrip('@')}?start={start_payload}"
    if not destination:
        raise HTTPException(409, "Для ссылки на канал ещё не создан Telegram invite URL")
    session.add(TrackingEvent(tracking_link_id=link.id, alias_id=alias.id, event_type="web_click", metadata_json={"raw_query": query, "warning": suffix_warning, "path_token": token}))
    session.commit()
    if suffix_warning:
        safe_destination = destination.replace("&", "&amp;").replace('"', "&quot;")
        return HTMLResponse(f"""<!doctype html><html lang=\"ru\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Открыть Telegram</title><style>body{{margin:0;background:#f4f6f2;font:17px system-ui;color:#18251c;display:grid;place-items:center;min-height:100vh}}main{{max-width:520px;margin:20px;padding:34px;background:white;border-radius:24px;box-shadow:0 18px 60px #20382722}}a{{display:block;text-align:center;margin-top:22px;padding:15px;border-radius:14px;background:#26734a;color:white;text-decoration:none;font-weight:700}}</style><main><h1>Перед переходом в Telegram</h1><p>Если Telegram у вас открывается только через VPN, включите его сейчас. Затем нажмите кнопку ниже.</p><a href=\"{safe_destination}\">Открыть Telegram</a></main></html>""")
    return RedirectResponse(destination, status_code=307)


@app.get("/go/{token}", include_in_schema=False)
def go_redirect(token: str, request: Request, session: Session = Depends(get_db)) -> Response:
    return _go_response(token, request, session)


@app.get("/r/{token}", include_in_schema=False)
def tracking_redirect(token: str, request: Request, session: Session = Depends(get_db)) -> Response:
    return _go_response(token, request, session)


def process_update(update: dict, session: Session, *, telegram_source_trusted: bool = True) -> dict:
    update_id = str(update.get("update_id", ""))
    if not update_id:
        raise HTTPException(400, "update_id is required")
    editor_result = editor_pilot.receive(session, update, settings.telegram_editor_channel_id, trusted=telegram_source_trusted)
    if editor_result is not None:
        return editor_result
    if telegram_source_trusted:
        channel_archive.observe(session, update, settings.telegram_channel_id)
        cross_messenger_result = process_cross_messenger_telegram_update(session, update, bridge_max_client)
        if cross_messenger_result is not None:
            return cross_messenger_result
    elif is_telegram_pair_update(session, update):
        # A pair can trigger delivery into another messenger, so it must never
        # accept an unauthenticated public webhook even in local/dev settings.
        return {"ok": True, "bridge": "unauthenticated"}
    bot = _bot(session)
    receipt_id = f"{bot.id}:{update_id}"
    if session.get(UpdateReceipt, receipt_id):
        return {"ok": True, "duplicate": True}

    post = update.get("channel_post") or update.get("edited_channel_post")
    if post and telegram_source_trusted:
        from app.tracking import observe_channel_post
        observe_channel_post(session, post, settings.telegram_channel_id.strip(), update_id)

    message = update.get("message")
    callback = update.get("callback_query")
    my_member = update.get("my_chat_member")
    member = update.get("chat_member")
    join_request = update.get("chat_join_request")
    update_type = "my_chat_member" if my_member else ("chat_member" if member else ("chat_join_request" if join_request else ("callback_query" if callback else "message")))
    session.add(UpdateReceipt(update_id=receipt_id, bot_instance_id=bot.id, update_type=update_type))

    if settings.temporary_intensive_entry_enabled and (message or callback):
        source_message = message or (callback or {}).get("message") or {}
        person = (message or callback or {}).get("from") or {}
        if person.get("is_bot") or (source_message.get("chat") or {}).get("type", "private") != "private":
            session.commit()
            return {"ok": True, "ignored": True}

    if my_member:
        chat = my_member.get("chat") or {}
        status = str((my_member.get("new_chat_member") or {}).get("status") or "")
        contact = session.scalar(select(Contact).where(
            Contact.bot_instance_id == bot.id,
            Contact.chat_id == str(chat.get("id") or ""),
        ))
        if contact is not None and str(chat.get("type") or "private") == "private":
            stopped = status in {"kicked", "left"}
            contact.status = "stopped" if stopped else "active"
            if stopped:
                stop_runs_for_contact(session, contact.id, reason=f"telegram_{status}")
            session.add(TrackingEvent(
                contact_id=contact.id,
                user_id=contact.user_id,
                telegram_user_id=contact.telegram_user_id,
                event_type="bot_stopped" if stopped else "bot_restarted",
                deduplication_key=f"telegram:{update_id}:bot_membership",
                metadata_json={"messenger": "telegram", "status": status},
            ))
    elif member or join_request:
        payload = member or join_request
        invite_url = ((payload.get("invite_link") or {}).get("invite_link") or "").strip()
        person = ((member or {}).get("new_chat_member") or {}).get("user") or (join_request or {}).get("from") or {}
        accepted = bool(join_request) or ((member or {}).get("new_chat_member") or {}).get("status") in {"member", "administrator", "creator"}
        alias = session.scalar(select(TrackingLinkAlias).where(TrackingLinkAlias.telegram_invite_url == invite_url)) if invite_url else None
        link = active_link(session, alias)
        chat = payload.get("chat") or {}
        configured = settings.telegram_channel_id.strip()
        own_channel = bool(configured) and (str(chat.get("id")) == configured
            or (configured.startswith("@") and str(chat.get("username", "")).casefold() == configured[1:].casefold()))
        if member and own_channel and person.get("id"):
            from app.channel_entry import server_observation
            server_observation(session, telegram_id=str(person["id"]), kind="channel_membership",
                key=f"telegram:{update_id}:channel_membership", details={"subscribed": accepted, "joined": accepted and (member.get("old_chat_member") or {}).get("status") not in {"member", "administrator", "creator"}})
        if accepted and person.get("id") and link and alias:
            event_kind = "channel_join_request" if join_request else "channel_join"
            session.add(TrackingEvent(tracking_link_id=link.id, alias_id=alias.id, telegram_user_id=str(person["id"]), event_type=event_kind, deduplication_key=f"telegram:{update_id}:{event_kind}", metadata_json={"invite_url": invite_url}))
    elif message:
        write_access = "write_access_allowed" in message
        text = message.get("text", "")
        command = text.strip().casefold().split(maxsplit=1)
        command_name = command[0].split("@", 1)[0] if command else ""
        command_name = COMMAND_ALIASES.get(command_name, command_name)
        if (command_name in COMMAND_CONTENT or command_name == "/guide") and (
            message["chat"].get("type", "private") != "private" or message["from"].get("is_bot")
        ):
            session.commit()
            return {"ok": True, "ignored": True}
        contact = _upsert_contact(session, bot, message["from"], message["chat"], update_status=not write_access and command_name not in COMMAND_CONTENT)
        if write_access:
            from app.channel_entry import server_observation
            observation = server_observation(session, telegram_id=contact.telegram_user_id, contact=contact,
                kind="channel_write_allowed", key=f"telegram:{update_id}:write_allowed",
                details={"server_granted": True, "automatic_message_sent": False})
            if settings.temporary_intensive_entry_enabled:
                from app.temporary_entry import schedule_permission_entry
                test_username, _, test_code = settings.telegram_permission_entry_test.partition(":")
                accelerated = (
                    bool(test_username and test_code)
                    and (contact.username or "").casefold() == test_username.casefold()
                    and observation.get("code") == test_code
                    and observation.get("request_write_access") is True
                )
                schedule_permission_entry(session, contact, str(update_id), time_scale=0.2 if accelerated else 1.0)
            # Permission schedules a follow-up; it is not /start.
            session.commit()
            return {"ok": True, "write_access_allowed": True}
        if command_name == "/guide":
            text = "/start"
        if command_name == "/stop":
            _record_incoming_message(session, contact, message)
            if contact.status != "blocked":
                contact.status = "stopped"
            stopped_runs = stop_runs_for_contact(session, contact.id, reason="telegram_stop_command")
            session.add(TrackingEvent(
                contact_id=contact.id,
                user_id=contact.user_id,
                telegram_user_id=contact.telegram_user_id,
                event_type="bot_stopped",
                deduplication_key=f"telegram:{update_id}:bot_stopped",
                metadata_json={"messenger": "telegram", "reason": "stop_command"},
            ))
            session.commit()
            try:
                send_command_message(session, contact, client(), "/stop", settings)
            except TelegramError:
                logger.warning("Telegram stop confirmation failed", exc_info=True)
            return {"ok": True, "stopped": True, "stopped_runs": stopped_runs}
        if command_name in COMMAND_CONTENT:
            _record_incoming_message(session, contact, message)
            if command_name == "/resume":
                from app.models import CrmUser
                user = session.get(CrmUser, contact.user_id) if contact.user_id else None
                if contact.status == "blocked" or (user and user.status == "blocked"):
                    session.commit()
                    return {"ok": True, "excluded": True}
                contact.status = "active"
                session.add(TrackingEvent(
                    contact_id=contact.id, user_id=contact.user_id,
                    telegram_user_id=contact.telegram_user_id, event_type="bot_restarted",
                    deduplication_key=f"telegram:{update_id}:bot_restarted",
                    metadata_json={"messenger": "telegram", "reason": "resume_command"},
                ))
            send_command_message(session, contact, client(), command_name, settings)
            session.commit()
            return {"ok": True, "menu_command": command_name}
        requested_app = app_request(text)
        if requested_app is not None:
            if settings.temporary_intensive_entry_enabled:
                result = temporary_response(session, contact, client(), receipt_id, "telegram", settings.intensive_public_url)
                if result is not None:
                    return result
            send_menu(session, contact, client(), requested_app)
            session.commit()
            return {"ok": True, "apps_menu": True}
        normalized_start = text.strip().casefold() in {"start", "старт"}
        is_start = normalized_start or text.startswith("/start")
        if not is_start:
            _record_incoming_message(session, contact, message)
            if settings.temporary_intensive_entry_enabled and str(message["chat"].get("type", "private")) == "private" and not message["from"].get("is_bot"):
                result = temporary_response(session, contact, client(), receipt_id, "telegram", settings.intensive_public_url)
                if result is not None:
                    return result
            if not _maintenance_allows_contact(contact):
                _handle_maintenance_contact(session, contact, receipt_id, "message")
                session.commit()
                return {"ok": True, "maintenance": True}
        if normalized_start:
            text = "/start"
        if text.startswith("/start"):
            token = text.partition(" ")[2].strip() or None
            account_credentials_link = bool(
                token
                and session.scalar(
                    select(MessengerLinkToken.purpose).where(
                        MessengerLinkToken.token_hash
                        == hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
                    )
                )
                == "account_credentials"
            )
            if token and token.startswith("I") and not _maintenance_allows_contact(contact):
                _handle_maintenance_contact(session, contact, receipt_id, "start", {"web_login": True})
                session.commit()
                return {"ok": True, "maintenance": True, "web_login": True}
            handled, reply, variables = consume_web_login(session, contact, message["from"], token or "", settings.app_auth_secret)
            if handled:
                content = session.scalar(select(ContentItem).where(ContentItem.code == f"tpl_{reply}"))
                if not content or content.status != "published":
                    raise HTTPException(503, "Telegram login confirmation is not published")
                rendered_content = SimpleNamespace(
                    title=content.title,
                    body_source=replace_template_values(content.body_source, variables),
                    media_kind=content.media_kind,
                    media_path=content.media_path,
                    telegram_file_id=content.telegram_file_id,
                )
                client().send_content(contact.chat_id, rendered_content, {})
                session.commit()
                return {"ok": True, "web_login": True}
            handled, reply = consume_masterclass_link(
                session,
                contact,
                message["from"],
                token or "",
                settings.app_auth_secret,
                settings.masterclass_account_url,
            )
            if handled:
                if not account_credentials_link and not _maintenance_allows_contact(contact):
                    _handle_maintenance_contact(
                        session,
                        contact,
                        receipt_id,
                        "start",
                        {"masterclass_link": True, "has_masterclass": True},
                    )
                    session.commit()
                    return {"ok": True, "maintenance": True, "masterclass_link": True}
                # Ordinary identity links are durable before the confirmation
                # send.  The legacy free-registration credentials path is the
                # exception: it may contain the only user-visible copy of a new
                # password, so keep its old send-before-commit retry semantics.
                if not account_credentials_link:
                    session.commit()
                client().send_content(
                    contact.chat_id,
                    SimpleNamespace(
                        body_source=reply,
                        media_kind=None,
                        media_path=None,
                        telegram_file_id=None,
                    ),
                    {},
                )
                if account_credentials_link:
                    session.commit()
                return {"ok": True, "masterclass_link": True}
            route = session.scalar(
                select(BotRoute)
                .where(
                    BotRoute.trigger_kind == "telegram_command",
                    BotRoute.trigger_value == "/start",
                    BotRoute.enabled.is_(True),
                )
                .order_by(BotRoute.priority)
            )
            sequence_code = route.target_sequence_code if route else WELCOME_CODE
            link, alias, session_tag_ids, raw_query, payload_status, journey_context = resolve_start_payload(session, token)
            if not link:
                pending_link, pending_alias, pending_query = resolve_pending_channel_touch(session, contact.telegram_user_id)
                if pending_link:
                    link, alias, raw_query, payload_status = pending_link, pending_alias, pending_query, "known_channel_touch"
            from app.channel_entry import CHANNEL_ARTICLE_START_ALIASES, pending_entry
            channel_post = journey_context.get("channel_post")
            channel_article_cta = link is not None and (token in CHANNEL_ARTICLE_START_ALIASES or bool(channel_post))
            if not link or channel_article_cta:
                bridge_link, bridge_context = pending_entry(session, contact.telegram_user_id, channel_article_cta=channel_article_cta)
                if bridge_link:
                    link = bridge_link
                    alias = session.scalar(select(TrackingLinkAlias).where(TrackingLinkAlias.tracking_link_id == link.id,
                        TrackingLinkAlias.status == "active").order_by(TrackingLinkAlias.created_at))
                    raw_query = dict(bridge_context.get("raw_query") or {})
                    session_tag_ids = list(bridge_context.get("session_tag_ids") or [])
                    journey_context = dict(bridge_context.get("journey_context") or {})
                    if channel_post:
                        # Keep the post link alongside the external acquisition snapshot.
                        journey_context["channel_post"] = channel_post
                        journey_context["channel_cta"] = {"platform": "tg", "code": token, "post": channel_post}
                    payload_status = "known_channel_touch"
            account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform == "telegram", CrmMessengerAccount.platform_user_id == contact.telegram_user_id))
            maintenance_allowed = _maintenance_allows_contact(contact)
            is_first, _ = assign_first_touch(
                session,
                account,
                contact,
                link,
                alias,
                session_tag_ids,
                raw_query,
                payload_status,
                journey_context,
                mark_scenario_seen=maintenance_allowed and not settings.temporary_intensive_entry_enabled,
            )
            if link and link.route_kind == "published_step":
                sequence_code = link.target_sequence_code
            facts, decision, welcome_run = inspect_start(session, contact, is_first)
            if settings.temporary_intensive_entry_enabled:
                result = temporary_response(session, contact, client(), receipt_id, "telegram",
                                            settings.intensive_public_url, explicit_start=True)
                if result is not None:
                    return result
            if not maintenance_allowed:
                _handle_maintenance_contact(
                    session,
                    contact,
                    receipt_id,
                    "start",
                    {
                        "has_masterclass": facts.has_masterclass,
                        "payload_status": payload_status,
                        "tracking_link_id": link.id if link else None,
                    },
                )
                session.commit()
                return {"ok": True, "maintenance": True}
            tg = client()
            intensive_url, _ = get_or_create_intensive_access_link(
                session,
                user_id=contact.user_id,
                platform="telegram",
                public_url=settings.intensive_public_url,
            )
            # The persistent menu is convenient navigation, not a condition for
            # accepting Start. A temporary Telegram rate limit must not leave
            # the same update at the head of polling and block later users.
            try:
                tg.reset_chat_menu_button(contact.chat_id)
            except TelegramError:
                logger.warning("Telegram menu reset failed; continuing Start", exc_info=True)
            yandex_entry = any(
                marker in " ".join([
                    str((raw_query or {}).get("utm_source") or ""),
                    str((raw_query or {}).get("utm_medium") or ""),
                    str(link.campaign if link else ""),
                    str(link.placement if link else ""),
                    str(link.name if link else ""),
                ]).casefold()
                for marker in ("yandex", "яндекс", "direct", "директ")
            )
            run = execute_start_decision(
                session,
                contact,
                decision,
                welcome_run,
                tg,
                sequence_code,
                link.target_step_key if link and link.route_kind == "published_step" else None,
                update_id,
                "tpl_intensive_entry_yandex" if yandex_entry else "tpl_intensive_entry_default",
            )
            session.commit()
            if run:
                advance_run(session, run, tg)
    elif callback:
        msg = callback.get("message") or {}
        contact = _upsert_contact(session, bot, callback["from"], msg.get("chat") or {"id": callback["from"]["id"]})
        if settings.temporary_intensive_entry_enabled:
            result = temporary_response(session, contact, client(), receipt_id, "telegram", settings.intensive_public_url)
            if result is not None:
                client().answer_callback(str(callback["id"]), "")
                return result
        if callback.get("data") == REFRESH_CALLBACK:
            message_id = str(msg.get("message_id") or "")
            if message_id:
                refresh_menu(session, contact, client(), message_id)
            else:
                send_menu(session, contact, client(), "apps")
            client().answer_callback(str(callback["id"]), "Список обновлён")
            session.commit()
            return {"ok": True, "apps_menu": True}
        if not _maintenance_allows_contact(contact):
            client().answer_callback(str(callback["id"]), "Бот временно на ремонте")
            _handle_maintenance_contact(session, contact, receipt_id, "callback_query")
            session.commit()
            return {"ok": True, "maintenance": True}
        run = resume_callback(session, contact.id, callback.get("data", ""))
        client().answer_callback(str(callback["id"]), "Интенсив запускается")
        if run:
            advance_run(session, run, client())
    session.commit()
    return {"ok": True}


@app.post("/telegram/webhook")
def telegram_webhook(update: dict, x_telegram_bot_api_secret_token: str | None = Header(default=None), session: Session = Depends(get_db)) -> dict:
    authenticated = bool(settings.telegram_webhook_secret) and secrets.compare_digest(
        x_telegram_bot_api_secret_token or "", settings.telegram_webhook_secret
    )
    if settings.telegram_webhook_secret and not authenticated:
        raise HTTPException(403, "Invalid webhook secret")
    return process_update(update, session, telegram_source_trusted=authenticated)


@app.post("/internal/owner-payment-alert", include_in_schema=False)
async def owner_payment_alert(
    request: Request,
    x_edabalans_payment_signature: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> dict:
    if not settings.app_auth_secret:
        raise HTTPException(503, "Internal payment alert secret is not configured")
    raw_body = await request.body()
    if len(raw_body) > 16_384:
        raise HTTPException(413, "Payment alert payload is too large")
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(400, "Invalid payment alert payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid payment alert payload")
    notification_id = str(payload.get("notification_id") or "").strip()
    message_text = str(payload.get("message_text") or "").strip()
    if not notification_id or not message_text:
        raise HTTPException(422, "Invalid payment alert fields")
    expected = _owner_payment_alert_signature(notification_id, message_text)
    if not secrets.compare_digest(x_edabalans_payment_signature or "", expected):
        raise HTTPException(403, "Invalid payment alert signature")
    recipients = list(dict.fromkeys(
        item.strip() for item in settings.finance_telegram_recipient_ids.split(",") if item.strip()
    ))
    if not recipients or any(not item.isdigit() for item in recipients):
        raise HTTPException(503, "Finance Telegram recipients are not configured")
    telegram = finance_client()
    bot_id = settings.finance_telegram_bot_token.split(":", 1)[0]
    digest = _owner_payment_alert_digest(message_text)
    message_ids = []
    failures = []
    for recipient in recipients:
        receipt_id = str(uuid5(NAMESPACE_URL, f"owner-alert:{notification_id}:{bot_id}:{recipient}"))
        delivery = session.get(OwnerPaymentAlertDelivery, receipt_id)
        if delivery is not None:
            if delivery.status == "sent" and secrets.compare_digest(delivery.message_digest, digest):
                message_ids.append(delivery.platform_message_id or "")
                continue
            updated_at = delivery.updated_at
            if updated_at is not None and updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            if delivery.status == "sending" and updated_at and datetime.now(UTC) - updated_at < timedelta(minutes=2):
                failures.append(recipient)
                continue
            delivery.status = "sending"
            delivery.attempt_count += 1
        else:
            delivery = OwnerPaymentAlertDelivery(
                notification_id=receipt_id, message_digest=digest, status="sending", attempt_count=1,
            )
            session.add(delivery)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            failures.append(recipient)
            continue
        method = "editMessageText" if delivery.platform_message_id else "sendMessage"
        outgoing = {
            "chat_id": recipient, "text": message_text,
            "parse_mode": "HTML", "disable_web_page_preview": True,
        }
        if delivery.platform_message_id:
            outgoing["message_id"] = int(delivery.platform_message_id)
        try:
            result = telegram.call(method, outgoing)
        except Exception as exc:
            # A lost edit ACK can leave Telegram ahead of the durable receipt.
            if method == "editMessageText" and isinstance(exc, TelegramError) and "message is not modified" in str(exc).lower():
                result = {"message_id": delivery.platform_message_id}
            else:
                delivery.status = "retry"
                session.commit()
                failures.append(recipient)
                continue
        delivery.status = "sent"
        delivery.message_digest = digest
        delivery.platform_message_id = str(result.get("message_id") or delivery.platform_message_id or "")[:128] or None
        session.commit()
        message_ids.append(delivery.platform_message_id or "")
    if failures:
        raise HTTPException(502, "Finance Telegram alert was not delivered to every recipient")
    return {"ok": True, "message_id": ",".join(message_ids)}


@app.post("/bot/max/webhook")
def max_webhook(
    update: dict,
    x_max_bot_api_secret: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> dict:
    if not settings.max_webhook_secret:
        raise HTTPException(503, "MAX webhook secret is not configured")
    if not secrets.compare_digest(x_max_bot_api_secret or "", settings.max_webhook_secret):
        raise HTTPException(403, "Invalid MAX webhook secret")
    return process_max_update(
        session,
        update,
        bot_username=settings.max_bot_username,
        intensive_public_url=settings.intensive_public_url,
        sender=max_client(),
        app_auth_secret=settings.app_auth_secret,
        account_url=settings.masterclass_account_url,
    )


@app.post("/bot/cross-messenger/max/webhook")
def cross_messenger_max_webhook(
    update: dict,
    x_max_bot_api_secret: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> dict:
    if not settings.bridge_max_webhook_secret:
        raise HTTPException(503, "MAX relay webhook secret is not configured")
    if not secrets.compare_digest(x_max_bot_api_secret or "", settings.bridge_max_webhook_secret):
        raise HTTPException(403, "Invalid MAX relay webhook secret")
    result = process_cross_messenger_max_update(session, update, client)
    return result if result is not None else {"ok": True, "ignored": True}


def _pilot_max_adapter() -> MaxClient:
    return MaxClient("", bot_username=settings.max_bot_username, channel_url=settings.max_channel_url,
                     contact_url=settings.max_contact_url)


def _pilot_enabled() -> None:
    if not (settings.telegram_editor_channel_id or settings.telegram_mtproto_api_id or settings.telegram_mtproto_api_hash):
        raise HTTPException(404)


@app.get("/bot-api/editor-pilot/channel", dependencies=[Depends(require_admin)])
def editor_channel_archive(
    q: str = Query("", max_length=160), message_id: int | None = Query(None, ge=1),
    revision: int | None = Query(None), limit: int = Query(30, ge=1, le=100),
    before: int | None = Query(None, ge=1), session: Session = Depends(get_db),
) -> dict:
    if message_id is not None:
        return channel_archive.read(session, message_id, revision)
    if revision is not None:
        raise HTTPException(422, "Для версии нужен номер поста.")
    return channel_archive.search(session, q, before, limit)


@app.get("/bot-api/editor-pilot/source", dependencies=[Depends(require_admin)])
def editor_funnel_source(channel_id: str, message_id: int | None = Query(None, ge=1),
                         session: Session = Depends(get_db)) -> dict:
    if not settings.telegram_editor_channel_id:
        raise HTTPException(404)
    return editor_pilot.saved_post(session, channel_id, message_id)


@app.get("/bot-api/editor-pilot", dependencies=[Depends(require_admin)])
def editor_pilot_state(step: int = Query(1, ge=0, le=2**31 - 1), chain: str = editor_pilot.DEFAULT_CHAIN,
                       session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    channel = settings.telegram_editor_channel_id
    state = editor_pilot.chain_state(session, chain, step)
    active = state["active"]
    if active:
        prefix = f"https://t.me/{editor_pilot.PUBLIC_CHANNEL}" if active.get("public_post") else f"https://t.me/c/{channel[4:]}"
        state["source_url"] = f"{prefix}/{active['message_id']}"
    state["posts"] = editor_pilot.recent_posts(session, channel) if channel else []
    return state


@app.post("/bot-api/editor-pilot/chains", dependencies=[Depends(require_admin)])
def editor_pilot_create_chain(body: dict[str, str], session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    return editor_pilot.save_chain(session, body.get("name", ""))


@app.put("/bot-api/editor-pilot/chains/{code}", dependencies=[Depends(require_admin)])
def editor_pilot_rename_chain(code: str, body: dict[str, str], session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    return editor_pilot.save_chain(session, body.get("name", ""), code)


def _pilot_media_root() -> Path:
    return Path(settings.media_root).resolve() / "editor-pilot"


def _pilot_read_public(message_id: int) -> editor_pilot.PilotPost:
    if not 1 <= message_id < 2**31:
        raise HTTPException(422, "Проверьте номер поста Telegram.")
    api_id, api_hash = settings.telegram_mtproto_api_id, settings.telegram_mtproto_api_hash
    if not api_id and not api_hash:
        return editor_pilot.read_public_post(message_id)
    if not api_id or not api_hash:
        raise HTTPException(503, "Для прямого чтения Telegram нужны оба параметра приложения.")
    if not settings.telegram_test_bot_token:
        raise HTTPException(503, "Токен бота для чтения Telegram не настроен.")
    revision, source = editor_channel_reader.read(
        editor_pilot.PUBLIC_CHANNEL, message_id, _pilot_media_root(),
        api_id=api_id, api_hash=api_hash, token=settings.telegram_test_bot_token,
    )
    return editor_pilot.PilotPost(channel_id=editor_pilot.PUBLIC_CHANNEL, message_id=message_id,
                                 revision=revision, source=source)


def _pilot_preview(session: Session, post: editor_pilot.PilotPost, keys: list[str]) -> dict:
    return editor_pilot.prepare_preview(session, post, _pilot_max_adapter(), _pilot_media_root(), client, keys)


@app.post("/bot-api/editor-pilot/media", dependencies=[Depends(require_admin)])
def editor_pilot_upload_media(files: list[UploadFile] = File(...)) -> dict:
    _pilot_enabled()
    if sum(file.size or 0 for file in files) > editor_media.MAX_TOTAL_BYTES:
        raise HTTPException(413, "Общий размер файлов превышает лимит пилота.")
    return {"keys": editor_media.upload(_pilot_media_root(), [file.file for file in files])}


@app.get("/bot-api/editor-pilot/media/{key}", dependencies=[Depends(require_admin)])
def editor_pilot_view_media(key: str) -> FileResponse:
    _pilot_enabled()
    return FileResponse(editor_media.path_for(_pilot_media_root(), key),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


@app.get("/bot-api/editor-pilot/preview-link", dependencies=[Depends(require_admin)])
def editor_pilot_preview_link(url: str, media_key: list[str] = Query(default=[]),
                              session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    post = editor_pilot.find_post_by_link(session, url, settings.telegram_editor_channel_id, _pilot_read_public)
    return editor_pilot.public_snapshot(_pilot_preview(session, post, media_key))


@app.get("/bot-api/editor-pilot/preview/{message_id}", dependencies=[Depends(require_admin)])
def editor_pilot_preview(message_id: int, session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    post = session.get(editor_pilot.PilotPost, (settings.telegram_editor_channel_id, message_id))
    if post is None:
        raise HTTPException(404)
    return editor_pilot.public_snapshot(_pilot_preview(session, post, []))


@app.put("/bot-api/editor-pilot", dependencies=[Depends(require_admin)])
def editor_pilot_apply(revision: int, message_id: int | None = None, source_revision: int | None = None,
                       step: int = Query(1, ge=0, le=2**31 - 1), public_post: bool = False,
                       chain: str = editor_pilot.DEFAULT_CHAIN, name: str | None = None, media_key: list[str] = Query(default=[]), session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    post = None
    if public_post:
        if message_id is None or not 1 <= message_id < 10**18:
            raise HTTPException(422, "Укажите номер публичного поста.")
        post = _pilot_read_public(message_id)
    elif message_id is not None:
        post = session.get(editor_pilot.PilotPost, (settings.telegram_editor_channel_id, message_id), with_for_update=True)
        if post is None:
            raise HTTPException(404)
    try:
        candidate = _pilot_preview(session, post, media_key) if post is not None else None
        return editor_pilot.publish(session, expected=revision, candidate=candidate, source_revision=source_revision,
                                    root=_pilot_media_root(), position=step, chain_code=chain, name=name)
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "Состояние изменилось. Обновите страницу.") from None


@app.put("/bot-api/editor-pilot/name", dependencies=[Depends(require_admin)])
def editor_pilot_rename(body: dict[str, str], step: int = Query(1, ge=1, le=2**31 - 1), chain: str = editor_pilot.DEFAULT_CHAIN,
                        session: Session = Depends(get_db)) -> dict:
    _pilot_enabled()
    return {"name": editor_pilot.rename_step(session, step, body.get("name", ""), chain)}


@app.get("/bot-api/sequences", dependencies=[Depends(require_admin)])
def list_sequences(session: Session = Depends(get_db)) -> list[dict]:
    start_graph = module_graph(session, "start_attribution")
    result = [{
        "code": "start_attribution",
        "name": "1. Старт и атрибуция",
        "description": "Все входы, проверки, развилки и редактируемые ответы до передачи в Welcome.",
        "status": "published",
        "version": "system",
        "version_status": "current",
        "steps": len(start_graph["nodes"]),
        "item_type": "module",
    }]
    sequences = session.scalars(
        select(Sequence)
        .where(Sequence.code.not_in([START_ENTRY_CODE, LEGACY_PREPURCHASE_CODE]), Sequence.status != "archived")
        .order_by(Sequence.name)
    )
    for seq in sequences:
        ver = session.scalar(select(SequenceVersion).where(SequenceVersion.sequence_id == seq.id).order_by(SequenceVersion.version_no.desc()))
        if not ver:
            continue
        count = session.scalar(select(func.count(SequenceStep.id)).where(SequenceStep.sequence_version_id == ver.id)) or 0
        result.append({"code": seq.code, "name": seq.name, "description": seq.description, "status": seq.status, "version": ver.version_no, "version_status": ver.status, "steps": count, "item_type": "sequence"})
    return result


@app.get("/bot-api/map", dependencies=[Depends(require_admin)])
def bot_map(sequence_code: str | None = None, module_code: str | None = None, version_status: str = "published", session: Session = Depends(get_db)) -> dict:
    if version_status not in {"published", "draft", ""}:
        raise HTTPException(422, "version_status must be published or draft")
    if sequence_code and module_code:
        raise HTTPException(422, "Choose either sequence_code or module_code")
    try:
        if sequence_code:
            return sequence_graph(session, sequence_code, version_status)
        if module_code:
            return module_graph(session, module_code)
        return module_overview_graph(session)
    except LookupError:
        raise HTTPException(404, "Module or sequence not found") from None


@app.get("/bot-api/content", dependencies=[Depends(require_admin)])
def list_content(q: str = "", session: Session = Depends(get_db)) -> list[dict]:
    query = select(ContentItem).where(
        ContentItem.status != "archived",
        or_(
            ContentItem.status != "archive_copy",
            ContentItem.origin_system.is_distinct_from("leadteh"),
        ),
    ).order_by(ContentItem.title)
    if q:
        query = query.where(ContentItem.title.ilike(f"%{q}%") | ContentItem.body_source.ilike(f"%{q}%"))
    usage_map = content_usages(session)
    return [
        {
            **authoring_payload(item, usage_map.get(item.code, [])),
            "origin_system": item.origin_system,
            "origin_scenario_name": item.origin_scenario_name,
        }
        for item in session.scalars(query.limit(2000))
    ]


@app.get("/bot-api/content-audit", dependencies=[Depends(require_admin)])
def content_audit(session: Session = Depends(get_db)) -> dict:
    return audit_content(session)


@app.get("/bot-api/content/{content_code}/authoring", dependencies=[Depends(require_admin)])
def get_content_authoring(content_code: str, session: Session = Depends(get_db)) -> dict:
    item = session.scalar(select(ContentItem).where(ContentItem.code == content_code))
    if not item:
        raise HTTPException(404, "Content not found")
    return authoring_payload(item, content_usages(session).get(item.code, []))


from app.onepage_campaign import PrepareIn, TestIn, LiveIn


@app.post("/bot-api/onepage-campaign/prepare", dependencies=[Depends(require_admin)])
def prepare_onepage_campaign(body: PrepareIn, session: Session = Depends(get_db)) -> dict:
    from app.onepage_campaign import prepare
    return prepare(session, body)


@app.get("/bot-api/onepage-campaign", dependencies=[Depends(require_admin)])
def onepage_campaign_status(session: Session = Depends(get_db)) -> dict:
    from app.onepage_campaign import live, campaign_version, test_messages
    from app.first_days import prepared as first_days_prepared
    prepared = first_days_prepared(session) or all(campaign_version(session, code) for code in ("welcome_intensive", "prepurchase_nurture"))
    return {"ok":True, "prepared":prepared, "live":live(session),
            "test_count":len(test_messages(session, "tg")) if prepared else 0}


@app.post("/bot-api/onepage-campaign/test", dependencies=[Depends(require_admin)])
def test_onepage_campaign(body: TestIn, session: Session = Depends(get_db)) -> dict:
    from app.onepage_campaign import send_test
    return send_test(session, body, client())


@app.post("/bot-api/onepage-campaign/live", dependencies=[Depends(require_admin)])
def live_onepage_campaign(body: LiveIn, session: Session = Depends(get_db)) -> dict:
    from app.onepage_campaign import set_live
    return set_live(session, body)


def _validate_content_publication(item: ContentItem, body: ContentValidateIn) -> tuple[str, str, str]:
    from app.onepage_campaign import is_campaign_content
    if body.family_id is not None and not is_campaign_content(item.code):
        raise HTTPException(422, "Семейство не редактируется у этого сообщения")
    if item.content_version != body.expected_version:
        raise HTTPException(409, {"message": "Content version conflict", "current_version": item.content_version})
    purpose = body.purpose.strip()
    writer_brief = body.writer_brief.strip()
    html_source = body.body_source
    if body.title is not None and not body.title.strip():
        raise HTTPException(422, "Название не должно быть пустым")
    if body.source_markdown is not None:
        from app.message_markdown import compile_message_markdown
        from app.onepage_campaign import is_campaign_content
        try:
            compiled = compile_message_markdown(body.source_markdown, allow_image=is_campaign_content(item.code) and bool(item.media_path or item.telegram_file_id))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if body.body_source and compiled != body.body_source:
            raise HTTPException(422, "HTML не совпадает с Markdown-оригиналом")
        html_source = compiled
    if not purpose or not writer_brief:
        raise HTTPException(422, "Для подтверждения обязательны непустые цель и ТЗ писателю")
    media_only = item.media_kind == "video_note" and bool(item.media_path or item.telegram_file_id)
    if is_placeholder_text(html_source) and not media_only:
        raise HTTPException(422, "Нельзя опубликовать пустой текст или техническую заглушку")
    unknown_variables = sorted(
        variable
        for variable in set(template_variables(html_source))
        if not variable_is_allowed(item.code, variable)
    )
    if unknown_variables:
        raise HTTPException(422, f"Неизвестные переменные: {', '.join(unknown_variables)}")
    try:
        validate_telegram_html(html_source)
    except ValueError as exc:
        raise HTTPException(422, f"Некорректный Telegram HTML: {exc}") from exc
    if item.media_kind == "video_note" and html_source:
        raise HTTPException(422, "Telegram-видеокружок не поддерживает подпись; оставьте текст пустым или отправляйте отдельным шагом")
    from app.onepage_campaign import is_campaign_content
    telegram_limit = 1024 if item.media_kind in {"photo", "video", "voice"} and not is_campaign_content(item.code) else 4096
    if len(html_source) > telegram_limit:
        raise HTTPException(422, f"Сообщение длиннее лимита Telegram ({telegram_limit} символов)")
    return purpose, writer_brief, html_source


@app.post("/bot-api/content/{content_code}/validate", dependencies=[Depends(require_admin)])
def validate_content(content_code: str, body: ContentValidateIn, session: Session = Depends(get_db)) -> dict:
    item = session.scalar(select(ContentItem).where(ContentItem.code == content_code))
    if not item:
        raise HTTPException(404, "Content not found")
    _validate_content_publication(item, body)
    return {"ok": True, "code": item.code, "content_version": item.content_version, "editorial_status": item.editorial_status}


@app.put("/bot-api/content/{content_code}/publish", dependencies=[Depends(require_admin)])
def publish_content(content_code: str, body: ContentPublishIn, session: Session = Depends(get_db)) -> dict:
    item = session.scalar(select(ContentItem).where(ContentItem.code == content_code).with_for_update())
    if not item:
        raise HTTPException(404, "Content not found")
    if not body.confirm:
        raise HTTPException(422, "Рабочий файл сохраняется локально; в БД публикуется только подтверждённый текст")
    purpose, writer_brief, html_source = _validate_content_publication(item, body)
    item.body_source = html_source
    item.source_markdown = body.source_markdown
    if body.family_id is not None:
        item.labels = [label for label in (item.labels or []) if not label.startswith("campaign_family:")] + ["campaign_family:"+body.family_id]
    if body.title is not None:
        item.title = body.title
    item.source_format = "telegram_html"
    item.purpose = purpose
    item.writer_brief = writer_brief
    item.editorial_status = "approved"
    item.status = "published"
    item.content_version += 1
    session.commit()
    return authoring_payload(item, content_usages(session).get(item.code, []))


def _sequence_rule(code: str, *, first_days: bool = False) -> dict:
    if code == WELCOME_CODE and first_days:
        return {
            "start": "Первый Telegram Start после приглашения к статье. Все интервалы от входа.",
            "stop": "Покупка, стоп или блокировка. Последнее сообщение — 12 действий через 48 часов.",
            "next": "Следующая часть пока не запланирована.",
        }
    if code == WELCOME_CODE:
        return {
            "start": "После первого входа отправляет кружок и персональный вход; День 1 уже доступен на сайте.",
            "stop": "Через 24 часа после Дня 4 отправляет закрепляемое предложение и финальную картинку.",
            "next": "Передаёт в 25-дневную основную рассылку. Покупка останавливает presale централизованным lifecycle-событием.",
        }
    if code == PREPURCHASE_CODE:
        return {
            "start": "Запускается после завершения Welcome: 10 дней ежедневно, затем через день до дня 24.",
            "stop": "Останавливается сразу после появления подтверждённой покупки мастер-класса.",
            "next": "Без покупки завершается на 25-й день. После покупки связь продолжается через персональный M-link.",
        }
    if code == "postpurchase_masterclass":
        return {
            "start": "Запускается после подтверждения покупки мастер-класса.",
            "stop": "Завершается на 7-й день после первого открытия итогового саморевью.",
            "next": "Следующий postmasterclass-модуль создан пустым и отключён до отдельного утверждения.",
        }
    return {"start": "Запускается по настроенному событию.", "stop": "Завершается последним блоком.", "next": "Дальнейший переход не настроен."}


@app.get("/bot-api/sequences/{sequence_code}/source", dependencies=[Depends(require_admin)])
def sequence_source(sequence_code: str, response: Response, session: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    return load_source(session, sequence_code)


@app.put("/bot-api/sequences/{sequence_code}/source/draft", dependencies=[Depends(require_admin)])
def sequence_source_draft(sequence_code: str, body: GraphDraftIn, response: Response,
                          session: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return save_draft(session, sequence_code, body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/bot-api/sequences/{sequence_code}/source/publish", dependencies=[Depends(require_admin)])
def sequence_source_publish(sequence_code: str, body: GraphPublishIn, response: Response,
                            session: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return publish_draft(session, sequence_code, body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/bot-api/sequences/{sequence_code}", dependencies=[Depends(require_admin)])
def sequence_detail(sequence_code: str, session: Session = Depends(get_db)) -> dict:
    seq = session.scalar(select(Sequence).where(Sequence.code == sequence_code))
    if not seq:
        raise HTTPException(404, "Sequence not found")
    version = session.scalar(select(SequenceVersion).where(SequenceVersion.sequence_id == seq.id).order_by(SequenceVersion.version_no.desc()))
    rows = session.execute(select(SequenceStep, ContentItem).outerjoin(ContentItem, ContentItem.id == SequenceStep.content_item_id).where(SequenceStep.sequence_version_id == version.id).order_by(SequenceStep.position)).all()
    usage_map = content_usages(session)
    return {"code":seq.code,"name":seq.name,"description":seq.description,"status":seq.status,"version":version.version_no,"rule":_sequence_rule(seq.code, first_days=bool(rows and rows[0][0].configuration.get("first_days"))),"steps":[{"id":step.id,"key":step.step_key,"position":step.position,"kind":step.kind,"label":step.label,"delay_seconds":step.delay_seconds,"enabled":step.enabled,"configuration":step.configuration,"content":authoring_payload(content, usage_map.get(content.code, [])) if content else None} for step,content in rows]}


@app.patch("/bot-api/content/{content_id}", dependencies=[Depends(require_admin)])
def update_content(content_id: str, body: ContentUpdateIn, session: Session = Depends(get_db)) -> dict:
    item = session.scalar(select(ContentItem).where(ContentItem.id == content_id).with_for_update())
    if not item:
        raise HTTPException(404, "Content not found")
    values = body.model_dump(exclude_unset=True)
    expected_version = values.pop("expected_version", None)
    if expected_version is not None and expected_version != item.content_version:
        raise HTTPException(409, {"message": "Content version conflict", "current_version": item.content_version})
    if values.get("editorial_status") not in {None, "placeholder", "needs_writing", "draft", "approved"}:
        raise HTTPException(422, "Unknown editorial_status")
    if values.get("source_format") not in {None, *SUPPORTED_SOURCE_FORMATS}:
        raise HTTPException(422, "Unknown source_format")
    _validate_media_reference(values.get("media_path"))
    content_changed = bool({"body_source", "purpose", "writer_brief", "source_format", "title"} & values.keys())
    if content_changed and expected_version is None:
        raise HTTPException(409, "Для сохранения нужна актуальная content_version")
    if content_changed and "editorial_status" not in values:
        values["editorial_status"] = "draft"
    candidate_status = values.get("editorial_status", item.editorial_status)
    candidate_body = values.get("body_source", item.body_source)
    candidate_purpose = values.get("purpose", item.purpose)
    candidate_brief = values.get("writer_brief", item.writer_brief)
    media_only = bool(
        values.get("media_kind", item.media_kind) == "video_note"
        and (values.get("media_path", item.media_path) or item.telegram_file_id)
    )
    if candidate_status == "approved" and (
        not (candidate_purpose or "").strip()
        or not (candidate_brief or "").strip()
        or (is_placeholder_text(candidate_body) and not media_only)
    ):
        raise HTTPException(422, "Подтвердить можно только готовое сообщение с целью и ТЗ")
    if "body_source" in values and candidate_status != "approved":
        raise HTTPException(422, "Черновик хранится в рабочем Telegram HTML-файле; в живой слот сохраняется только подтверждённый текст")
    if "body_source" in values or candidate_status == "approved":
        unknown_variables = sorted(
            variable
            for variable in set(template_variables(candidate_body))
            if not variable_is_allowed(item.code, variable)
        )
        if unknown_variables:
            raise HTTPException(422, f"Неизвестные переменные: {', '.join(unknown_variables)}")
        candidate_format = values.get("source_format", item.source_format)
        try:
            validate_telegram_html(candidate_body)
        except ValueError as exc:
            raise HTTPException(422, f"Некорректный Telegram HTML: {exc}") from exc
        rendered_body = candidate_body
        candidate_media = values.get("media_kind", item.media_kind)
        if candidate_media == "video_note" and rendered_body:
            raise HTTPException(422, "Telegram-видеокружок не поддерживает подпись")
        telegram_limit = 1024 if candidate_media in {"photo", "video", "voice"} else 4096
        if len(rendered_body) > telegram_limit:
            raise HTTPException(422, f"Сообщение длиннее лимита Telegram ({telegram_limit} символов)")
    for field, value in values.items():
        setattr(item, field, value)
    if "body_source" in values:
        item.source_markdown = None
    if content_changed:
        item.content_version += 1
        if item.editorial_status == "approved":
            item.status = "published"
    session.commit()
    return authoring_payload(item, content_usages(session).get(item.code, []))


@app.post("/bot-api/media", dependencies=[Depends(require_admin)])
async def upload_media(file: UploadFile = File(...)) -> dict:
    media = MEDIA_TYPES.get(file.content_type or "")
    if not media:
        raise HTTPException(415, "Поддерживаются JPG, PNG, WEBP, MP4, MP3 и OGG")
    data = await file.read(50 * 1024 * 1024 + 1)
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "Файл больше 50 МБ")
    media_kind, suffix = media
    media_root = Path(settings.media_root)
    media_root.mkdir(parents=True, exist_ok=True)
    destination = media_root / f"admin-{secrets.token_hex(12)}{suffix}"
    destination.write_bytes(data)
    return {"media_kind": media_kind, "media_path": str(destination), "filename": file.filename}


@app.patch("/bot-api/steps/{step_id}", dependencies=[Depends(require_admin)])
def update_step(step_id: str, body: StepUpdateIn, session: Session = Depends(get_db)) -> dict:
    step = session.get(SequenceStep, step_id)
    if not step:
        raise HTTPException(404, "Step not found")
    raise HTTPException(409, "Логика графа доступна только для чтения; изменяйте тексты и медиа контентных блоков")


@app.patch("/bot-api/steps/{step_id}/presentation", dependencies=[Depends(require_admin)])
def update_step_presentation(step_id: str, body: StepPresentationIn, session: Session = Depends(get_db)) -> dict:
    """Edit button wording while keeping callback, URL and graph routing immutable."""
    step = session.get(SequenceStep, step_id)
    if not step:
        raise HTTPException(404, "Step not found")
    configuration = dict(step.configuration or {})
    buttons = [dict(button) for button in configuration.get("buttons", [])]
    if not buttons:
        raise HTTPException(409, "У этого сообщения нет редактируемой кнопки")
    buttons[0]["text"] = body.button_text
    configuration["buttons"] = buttons
    step.configuration = configuration
    session.commit()
    return {"id": step.id, "button_text": buttons[0]["text"], "configuration": configuration}


@app.get("/bot-api/contacts", dependencies=[Depends(require_admin)])
def list_contacts(session: Session = Depends(get_db)) -> list[dict]:
    contacts = session.scalars(select(Contact).order_by(Contact.last_seen_at.desc())).all()
    result = []
    for contact in contacts:
        run = session.scalar(select(SequenceRun).where(SequenceRun.contact_id == contact.id).order_by(case((SequenceRun.status.in_(["active", "waiting"]), 0), else_=1), SequenceRun.started_at.desc()))
        sent = session.scalar(select(func.count(StepDelivery.id)).where(StepDelivery.run_id == run.id, StepDelivery.status == "sent")) if run else 0
        total = session.scalar(select(func.count(SequenceStep.id)).where(SequenceStep.sequence_version_id == run.sequence_version_id, SequenceStep.kind.in_(["MESSAGE", "VIDEO_NOTE", "VIDEO", "VOICE", "PHOTO"]))) if run else 0
        result.append({"id":contact.id,"telegram_user_id":contact.telegram_user_id,"username":contact.username,"name":" ".join(filter(None,[contact.first_name,contact.last_name])),"status":contact.status,"run_status":run.status if run else None,"current_step":run.current_step_key if run else None,"next_action_at":run.next_action_at if run else None,"sent":sent,"total":total,"time_scale":run.time_scale if run else None,"error":run.last_error if run else None,"last_seen_at":contact.last_seen_at,"created_at":contact.created_at})
    return result


@app.get("/bot-api/contacts/{contact_id}/timeline", dependencies=[Depends(require_admin)])
def contact_timeline(contact_id: str, session: Session = Depends(get_db)) -> list[dict]:
    contact = session.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    platform = "max" if _is_max_contact(session, contact) else "telegram"
    events: list[dict] = []
    for message in session.scalars(
        select(ManualMessage)
        .where(ManualMessage.contact_id == contact_id)
        .order_by(ManualMessage.created_at.desc())
        .limit(200)
    ):
        events.append({
            "id": message.id,
            "kind": "manual",
            "direction": "incoming" if message.direction in {"in", "incoming"} else "outgoing",
            "body": message.body_source,
            "status": message.status,
            "occurred_at": message.created_at,
            "platform_message_id": message.platform_message_id,
            "attachment": message.crm_format if message.crm_format not in {None, "text"} else None,
            "edited_at": message.edited_at,
            "editable": can_edit(message),
            "edit_until": edit_deadline(message, platform) if can_edit(message) else None,
        })
    automated = session.execute(
        select(StepDelivery, ContentItem)
        .join(SequenceRun, SequenceRun.id == StepDelivery.run_id)
        .outerjoin(
            SequenceStep,
            (SequenceStep.sequence_version_id == SequenceRun.sequence_version_id)
            & (SequenceStep.step_key == StepDelivery.step_key),
        )
        .outerjoin(ContentItem, ContentItem.id == SequenceStep.content_item_id)
        .where(SequenceRun.contact_id == contact_id, StepDelivery.status.in_(["sent", "failed"]))
        .order_by(StepDelivery.created_at.desc())
        .limit(200)
    ).all()
    for delivery, content in automated:
        events.append({
            "id": delivery.id,
            "kind": "sequence",
            "direction": "outgoing",
            "body": content.body_source if content else f"[{delivery.step_key}]",
            "status": delivery.status,
            "occurred_at": delivery.sent_at or delivery.created_at,
            "platform_message_id": delivery.platform_message_id,
        })
    broadcast_rows = session.execute(
        select(BroadcastRecipient, Broadcast, ContentItem)
        .join(Broadcast, Broadcast.id == BroadcastRecipient.broadcast_id)
        .join(ContentItem, ContentItem.id == Broadcast.content_item_id)
        .where(BroadcastRecipient.contact_id == contact_id)
        .order_by(BroadcastRecipient.sent_at.desc())
        .limit(200)
    ).all()
    for recipient, broadcast, content in broadcast_rows:
        events.append({
            "id": recipient.id,
            "kind": "broadcast",
            "direction": "outgoing",
            "body": content.body_source,
            "title": broadcast.title,
            "status": recipient.status,
            "occurred_at": recipient.sent_at or broadcast.started_at or broadcast.created_at,
            "platform_message_id": recipient.platform_message_id,
        })
    return sorted(events, key=lambda event: event["occurred_at"].isoformat() if event["occurred_at"] else "")[-200:]


def _user_bot_state(session: Session, user_id: str) -> dict | None:
    contact = session.scalar(select(Contact).where(Contact.user_id == user_id).order_by(Contact.last_seen_at.desc()))
    if not contact:
        return None
    run = session.scalar(select(SequenceRun).where(SequenceRun.contact_id == contact.id).order_by(case((SequenceRun.status.in_(["active", "waiting"]), 0), else_=1), SequenceRun.started_at.desc()))
    sent = total = 0
    if run:
        sent = session.scalar(select(func.count(StepDelivery.id)).where(StepDelivery.run_id == run.id, StepDelivery.status == "sent")) or 0
        total = session.scalar(select(func.count(SequenceStep.id)).where(SequenceStep.sequence_version_id == run.sequence_version_id, SequenceStep.kind.in_(["MESSAGE", "VIDEO_NOTE", "VIDEO", "VOICE", "PHOTO"]))) or 0
    return {"contact_id":contact.id,"telegram_user_id":contact.telegram_user_id,"username":contact.username,"contact_status":contact.status,"run_id":run.id if run else None,"run_status":run.status if run else None,"current_step":run.current_step_key if run else None,"next_action_at":run.next_action_at if run else None,"sent":sent,"total":total,"time_scale":run.time_scale if run else None,"error":run.last_error if run else None}


@app.get("/bot-api/users/{user_id}", dependencies=[Depends(require_admin)])
def user_bot_state(user_id: str, session: Session = Depends(get_db)) -> dict:
    state = _user_bot_state(session, user_id)
    if not state:
        raise HTTPException(404, "Telegram contact not found")
    return state


@app.get("/bot-api/users/{user_id}/runs", dependencies=[Depends(require_admin)])
def crm_user_runs(user_id: UUID, response: Response, session: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    if not settings.admin_username or not settings.admin_password:
        raise HTTPException(401, "Authentication required")
    crm_id = str(user_id)
    if session.get(CrmUser, crm_id) is None:
        raise HTTPException(404, "CRM user not found")
    return {"user_id": crm_id, "runs": user_run_history(session, crm_id)}


def require_crm_chat_admin(request: Request, admin: str = Depends(require_admin)) -> str:
    if not settings.admin_username or not settings.admin_password:
        raise HTTPException(401, "Требуется вход администратора")
    if request.method != "GET" and request.headers.get("X-Client-Board-Request") != "1":
        raise HTTPException(403, "Обновите Доску клиентов и повторите действие")
    return admin


def _crm_chat_channels(session: Session, user_id: UUID) -> dict:
    key = str(user_id)
    user = session.get(CrmUser, key)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(404, "Карточка не найдена")
    accounts = list(session.scalars(select(CrmMessengerAccount).where(CrmMessengerAccount.user_id == key)))
    rows = session.execute(
        select(Contact, BotInstance.code)
        .join(BotInstance, BotInstance.id == Contact.bot_instance_id)
        .where(Contact.user_id == key, BotInstance.code.in_(("test", "max")))
        .order_by(Contact.last_seen_at.desc().nulls_last(), Contact.id)
    ).all()
    result = {}
    for platform, bot in (("telegram", "test"), ("max", "max")):
        contacts = [contact for contact, code in rows if code == bot]
        linked = [account for account in accounts if account.platform == platform]
        deliverable = next((account for account in linked if account.is_deliverable), None)
        target = next((item for item in contacts if deliverable and item.telegram_user_id == deliverable.platform_user_id), None)
        contact = target or (contacts[0] if contacts else None)
        allowed = bool(target and target.status == "active" and target.telegram_user_id.isdecimal() and (
            settings.max_bot_token if platform == "max"
            else settings.telegram_test_bot_token and _maintenance_allows_contact(contact)
        ))
        result[platform] = (contact, bool(deliverable and deliverable.is_preferred), allowed)
    return result


@app.get("/bot-api/users/{user_id}/chat", dependencies=[Depends(require_crm_chat_admin)])
def crm_chat(user_id: UUID, response: Response, session: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    channels = _crm_chat_channels(session, user_id)
    return {"channels": [
        {"platform": platform, "contact_id": contact.id if contact else None,
         "preferred": preferred, "can_send": can_send}
        for platform, (contact, preferred, can_send) in channels.items()
    ]}


@app.get("/bot-api/users/{user_id}/chat/{platform}", dependencies=[Depends(require_crm_chat_admin)])
def crm_chat_timeline(
    user_id: UUID, platform: Literal["telegram", "max"], response: Response,
    session: Session = Depends(get_db),
) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    contact, _, can_send = _crm_chat_channels(session, user_id)[platform]
    return {"contact_id": contact.id if contact else None, "can_send": can_send,
            "messages": contact_timeline(contact.id, session) if contact else []}


def _crm_chat_target(session: Session, user_id: UUID, platform: str, expected_contact: str) -> Contact:
    contact, _, can_send = _crm_chat_channels(session, user_id)[platform]
    if contact is None or contact.id != expected_contact:
        raise HTTPException(409, "Контакт изменился. Обновите переписку")
    if not can_send:
        raise HTTPException(409, "Отправка в этот мессенджер сейчас недоступна")
    return contact


async def crm_chat_payload(request: Request, _: str = Depends(require_crm_chat_admin)):
    async with parse_chat_payload(request) as payload:
        yield payload


@app.post("/bot-api/users/{user_id}/chat/{platform}")
def crm_chat_send(
    user_id: UUID, platform: Literal["telegram", "max"], payload: ChatPayload = Depends(crm_chat_payload),
    admin: str = Depends(require_crm_chat_admin), session: Session = Depends(get_db),
) -> dict:
    contact = _crm_chat_target(session, user_id, platform, payload.contact_id)
    attachment = payload.attachment
    text_value = validate_chat_text(payload.body, platform, media=attachment is not None)
    sender = max_client() if platform == "max" else client()
    with TemporaryDirectory(prefix="crm-chat-") as directory:
        kind, path = stage_attachment(attachment, Path(directory), platform) if attachment else ("text", None)
        log = ManualMessage(contact_id=contact.id, direction="out", body_source=text_value,
                            status="pending", operator_email=admin, crm_format=kind)
        session.add(log)
        session.flush()
        try:
            # The last chat_id can refer to a group. CRM sends to the linked private user.
            destination = contact.telegram_user_id
            identifier = (send_attachment(sender, destination, kind, path, text_value)
                          if path else send_chat_text(sender, destination, text_value))
            if not identifier:
                raise RuntimeError("Missing message ID")
        except Exception as exc:
            logger.warning("CRM message delivery unconfirmed (%s)", type(exc).__name__)
            log.status = "failed"
            session.commit()
            raise HTTPException(502, "Мессенджер не подтвердил отправку. Проверьте переписку перед повтором") from None
        log.platform_message_id = identifier
        log.status = "sent"
        log.created_at = datetime.now(UTC)
        session.commit()
    return {"id": log.id, "status": log.status}


@app.patch("/bot-api/users/{user_id}/chat/{platform}/{message_id}", dependencies=[Depends(require_crm_chat_admin)])
def crm_chat_edit(
    user_id: UUID, platform: Literal["telegram", "max"], message_id: UUID,
    payload: ChatPayload = Depends(crm_chat_payload), session: Session = Depends(get_db),
) -> dict:
    contact = _crm_chat_target(session, user_id, platform, payload.contact_id)
    message = session.scalar(select(ManualMessage).where(
        ManualMessage.id == str(message_id), ManualMessage.contact_id == contact.id,
    ).with_for_update())
    if message is None or not can_edit(message):
        raise HTTPException(404, "Это сообщение нельзя изменить из CRM")
    now = datetime.now(UTC)
    deadline = edit_deadline(message, platform)
    if deadline and now >= deadline:
        raise HTTPException(409, "Срок редактирования сообщения истёк")
    text_value = validate_chat_text(payload.body, platform, media=message.crm_format != "text")
    if text_value != message.body_source:
        sender = max_client() if platform == "max" else client()
        try:
            edit_chat_message(sender, contact.telegram_user_id, message, text_value)
        except Exception as exc:
            logger.warning("CRM message edit unconfirmed (%s)", type(exc).__name__)
            raise HTTPException(502, "Мессенджер не подтвердил изменение сообщения") from None
        message.body_source = text_value
        message.edited_at = now
        session.commit()
    return {"id": message.id, "edited_at": message.edited_at}


@app.get("/bot-api/contacts/{contact_id}/start-preview", dependencies=[Depends(require_admin)])
def start_preview(contact_id: str, session: Session = Depends(get_db)) -> dict:
    contact = session.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    facts, decision, run = inspect_start(session, contact, False)
    return {"contact_id": contact.id, "facts": facts.__dict__, "decision": decision.to_dict(), "next_action_at": run.next_action_at if run else None}


@app.post("/bot-api/start-router/simulate", dependencies=[Depends(require_admin)])
def simulate_start_router(body: dict) -> dict:
    try:
        facts = StartFacts(**{key: bool(body[key]) for key in StartFacts.__dataclass_fields__})
    except KeyError as exc:
        raise HTTPException(422, f"Missing fact: {exc.args[0]}") from None
    return {"facts": facts.__dict__, "decision": decision_from_facts(facts).to_dict()}


@app.post("/bot-api/contacts/{contact_id}/accelerated-run", dependencies=[Depends(require_admin)])
def accelerated_run(contact_id: str, body: AcceleratedRunIn, session: Session = Depends(get_db)) -> dict:
    contact = session.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    sender = _sequence_sender(session, contact, client(), max_client() if settings.max_bot_token else None)
    if sender is None:
        raise HTTPException(503, "Для этого канала не настроена отправка")
    if not _is_max_contact(session, contact) and not _maintenance_allows_contact(contact):
        raise HTTPException(409, "Пользователь находится в листе ожидания режима ремонта")
    runs = list(session.scalars(select(SequenceRun).where(SequenceRun.contact_id == contact_id)))
    if body.reset_technical_state and runs:
        session.execute(delete(StepDelivery).where(StepDelivery.run_id.in_([r.id for r in runs])))
        session.execute(delete(SequenceRun).where(SequenceRun.contact_id == contact_id))
    run = start_run(session, contact_id, body.sequence_code, body.time_scale)
    session.commit()
    advance_run(session, run, sender)
    return {"run_id": run.id, "time_scale": run.time_scale, "status": run.status, "current_step": run.current_step_key}


@app.post("/bot-api/contacts/{contact_id}/messages", dependencies=[Depends(require_admin)])
def manual_message(contact_id: str, body: ManualMessageIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    contact = session.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    sender = _sequence_sender(session, contact, client(), max_client() if settings.max_bot_token else None)
    if sender is None:
        raise HTTPException(503, "Для этого канала не настроена отправка")
    if not _is_max_contact(session, contact) and not _maintenance_allows_contact(contact):
        raise HTTPException(409, "Во время ремонта сообщения разрешены только тестовым аккаунтам")
    log = ManualMessage(contact_id=contact.id, direction="out", body_source=body.text, status="pending", operator_email=admin)
    session.add(log); session.flush()
    content = SimpleNamespace(body_source=body.text, title="Ручное сообщение", media_kind=None, media_path=None, telegram_file_id=None)
    try:
        log.platform_message_id = sender.send_content(contact.chat_id, content, {})
        log.status = "sent"
    except Exception as exc:
        log.status = "failed"; session.commit(); raise HTTPException(502, str(exc))
    session.commit()
    return {"id": log.id, "status": log.status, "platform_message_id": log.platform_message_id}


@app.post("/bot-api/users/{user_id}/messages", dependencies=[Depends(require_admin)])
def manual_message_by_user(user_id: str, body: ManualMessageIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    contact = session.scalar(select(Contact).where(Contact.user_id == user_id).order_by(Contact.last_seen_at.desc()))
    if not contact:
        raise HTTPException(404, "Telegram contact not found")
    return manual_message(contact.id, body, admin, session)


@app.post("/bot-api/tracking-links", dependencies=[Depends(require_admin)])
def create_tracking_link(body: TrackingLinkIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    modern = LinkRuleIn(name=f"{body.platform} · {body.placement}", target_sequence_code=body.target_sequence_code)
    row = _create_link_rule(session, modern, admin, platform=body.platform, placement=body.placement, campaign=body.campaign)
    session.commit()
    return _link_payload(session, row)


def _create_link_rule(session: Session, body: LinkRuleIn, admin: str, platform: str = "", placement: str = "", campaign: str | None = None) -> TrackingLink:
    _validate_link_route(session, body.route_kind, body.target_sequence_code, body.target_step_key)
    alias_token = generate_alias_token(session, body.target_kind)
    row = TrackingLink(token=alias_token, name=body.name, platform=platform or "Не указана", placement=placement or body.name, campaign=campaign, target_kind=body.target_kind, route_kind=body.route_kind, target_sequence_code=body.target_sequence_code, target_step_key=body.target_step_key, created_by=admin)
    session.add(row); session.flush()
    for tag_id in dict.fromkeys(body.tag_ids):
        if not session.get(CrmTag, tag_id):
            raise HTTPException(422, f"Тег {tag_id} не найден")
        session.add(TrackingLinkTag(tracking_link_id=row.id, tag_id=tag_id))
    if body.create_alias:
        session.add(TrackingLinkAlias(tracking_link_id=row.id, token=alias_token, alias_kind="short", created_by=admin))
    return row


def _validate_link_route(session: Session, route_kind: str, sequence_code: str, step_key: str | None) -> None:
    if route_kind == "root":
        return
    if not step_key:
        raise HTTPException(422, "Для исключения укажите опубликованный шаг")
    exists = session.scalar(
        select(SequenceStep.id)
        .join(SequenceVersion, SequenceVersion.id == SequenceStep.sequence_version_id)
        .join(Sequence, Sequence.id == SequenceVersion.sequence_id)
        .where(Sequence.code == sequence_code, SequenceVersion.status == "published", SequenceStep.step_key == step_key, SequenceStep.enabled.is_(True))
    )
    if not exists:
        raise HTTPException(422, "Указанный шаг не найден в опубликованной версии цепочки")


def _link_payload(session: Session, link: TrackingLink) -> dict:
    aliases = list(session.scalars(select(TrackingLinkAlias).where(TrackingLinkAlias.tracking_link_id == link.id).order_by(TrackingLinkAlias.created_at)))
    tag_rows = session.execute(select(CrmTag.id, CrmTag.name).join(TrackingLinkTag, TrackingLinkTag.tag_id == CrmTag.id).where(TrackingLinkTag.tracking_link_id == link.id)).all()
    clicks = session.scalar(select(func.count(TrackingEvent.id)).where(TrackingEvent.tracking_link_id == link.id, TrackingEvent.event_type.in_(["click", "web_click"]))) or 0
    start_filter = or_(TrackingEvent.event_type == "start", TrackingEvent.event_type.like("start_%"))
    starts = session.scalar(select(func.count(TrackingEvent.id)).where(TrackingEvent.tracking_link_id == link.id, start_filter)) or 0
    unique_starts = session.scalar(select(func.count(func.distinct(TrackingEvent.user_id))).where(TrackingEvent.tracking_link_id == link.id, start_filter, TrackingEvent.user_id.is_not(None))) or 0
    username = settings.telegram_test_bot_username.lstrip("@")
    go_base = settings.telegram_public_base_url.rstrip("/")
    alias_data = []
    for alias in aliases:
        direct = (alias.telegram_invite_url if link.target_kind == "channel_invite"
                  else f"https://t.me/{username}/channel?startapp={alias.token}" if link.target_kind == "channel_entry"
                  else f"https://t.me/{username}?start={alias.token}")
        alias_clicks = session.scalar(select(func.count(TrackingEvent.id)).where(TrackingEvent.alias_id == alias.id, TrackingEvent.event_type.in_(["click", "web_click"]))) or 0
        alias_starts = session.scalar(select(func.count(TrackingEvent.id)).where(TrackingEvent.alias_id == alias.id, or_(TrackingEvent.event_type == "start", TrackingEvent.event_type.like("start_%")))) or 0
        alias_data.append({"id": alias.id, "token": alias.token, "kind": alias.alias_kind, "status": alias.status, "direct_url": direct, "go_url": f"{go_base}/{alias.token}" if go_base and link.target_kind != "channel_entry" else None, "warning_url": f"{go_base}/{alias.token}V" if go_base and alias.alias_kind == "short" else None, "clicks": alias_clicks, "starts": alias_starts})
    # Messenger-to-messenger links are direct by default. ``go_url`` remains an
    # explicit legacy/advertising option, but the API must not promote it as the
    # canonical public URL for bot starts or channel invites.
    primary_url = alias_data[0]["direct_url"] if alias_data else None
    return {"id": link.id, "name": link.name, "token": link.token, "platform": link.platform, "placement": link.placement, "campaign": link.campaign, "target_kind": link.target_kind, "route_kind": link.route_kind, "target_sequence_code": link.target_sequence_code, "target_step_key": link.target_step_key, "status": link.status, "is_active": link.is_active, "created_at": link.created_at, "tags": [{"id": tag_id, "name": name} for tag_id, name in tag_rows], "aliases": alias_data, "clicks": clicks, "starts": starts, "unique_starts": unique_starts, "conversion": round(unique_starts / clicks * 100, 1) if clicks else 0, "url": primary_url, "deep_link": primary_url}


@app.post("/bot-api/link-rules", dependencies=[Depends(require_admin)])
def create_link_rule(body: LinkRuleIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    row = _create_link_rule(session, body, admin)
    session.commit()
    return _link_payload(session, row)


@app.get("/bot-api/link-rules", dependencies=[Depends(require_admin)])
def list_link_rules(session: Session = Depends(get_db)) -> list[dict]:
    return [_link_payload(session, row) for row in session.scalars(select(TrackingLink).order_by(TrackingLink.created_at.desc()))]


@app.post("/bot-api/link-rules/resolve-preview", dependencies=[Depends(require_admin)])
def resolve_link_preview(body: dict, session: Session = Depends(get_db)) -> dict:
    token = str(body.get("token", "")).strip()
    link, alias, tag_ids, raw_query, status, _ = resolve_start_payload(session, token)
    if link:
        tag_ids = list(dict.fromkeys([*list(session.scalars(select(TrackingLinkTag.tag_id).where(TrackingLinkTag.tracking_link_id == link.id))), *tag_ids]))
    tags = list(session.scalars(select(CrmTag).where(CrmTag.id.in_(tag_ids)))) if tag_ids else []
    return {"payload": token, "status": status, "route": {"kind": link.route_kind, "sequence_code": link.target_sequence_code, "step_key": link.target_step_key} if link else {"kind": "root", "sequence_code": WELCOME_CODE, "step_key": None}, "rule": _link_payload(session, link) if link else None, "alias_id": alias.id if alias else None, "tags": [{"id": tag.id, "name": tag.name} for tag in tags], "raw_query": raw_query}


@app.get("/bot-api/link-rules/{link_id}", dependencies=[Depends(require_admin)])
def get_link_rule(link_id: str, session: Session = Depends(get_db)) -> dict:
    row = session.get(TrackingLink, link_id)
    if not row:
        raise HTTPException(404, "Правило не найдено")
    return _link_payload(session, row)


@app.patch("/bot-api/link-rules/{link_id}", dependencies=[Depends(require_admin)])
def update_link_rule(link_id: str, body: LinkRuleUpdate, session: Session = Depends(get_db)) -> dict:
    row = session.get(TrackingLink, link_id)
    if not row:
        raise HTTPException(404, "Правило не найдено")
    new_route = body.route_kind or row.route_kind
    new_sequence = body.target_sequence_code or row.target_sequence_code
    new_step = body.target_step_key if body.target_step_key is not None else row.target_step_key
    _validate_link_route(session, new_route, new_sequence, new_step)
    for key in ("name", "status", "route_kind", "target_sequence_code", "target_step_key"):
        value = getattr(body, key)
        if value is not None:
            setattr(row, key, value)
    if body.status is not None:
        row.is_active = body.status == "active"
        row.archived_at = datetime.now(UTC) if body.status == "archived" else None
    if body.tag_ids is not None:
        session.execute(delete(TrackingLinkTag).where(TrackingLinkTag.tracking_link_id == row.id))
        for tag_id in dict.fromkeys(body.tag_ids):
            if not session.get(CrmTag, tag_id):
                raise HTTPException(422, f"Тег {tag_id} не найден")
            session.add(TrackingLinkTag(tracking_link_id=row.id, tag_id=tag_id))
    session.commit()
    return _link_payload(session, row)


@app.post("/bot-api/link-rules/{link_id}/aliases", dependencies=[Depends(require_admin)])
def add_link_alias(link_id: str, body: AliasCreateIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    link = session.get(TrackingLink, link_id)
    if not link:
        raise HTTPException(404, "Правило не найдено")
    token = body.token.strip() if body.token else generate_alias_token(session, link.target_kind)
    if session.scalar(select(TrackingLinkAlias.id).where(TrackingLinkAlias.token == token)):
        raise HTTPException(409, "Такой публичный код уже используется")
    alias = TrackingLinkAlias(tracking_link_id=link.id, token=token, alias_kind=body.alias_kind, created_by=admin)
    session.add(alias); session.commit()
    return _link_payload(session, link)


@app.patch("/bot-api/link-aliases/{alias_id}", dependencies=[Depends(require_admin)])
def set_link_alias_status(alias_id: str, body: AliasStatusIn, session: Session = Depends(get_db)) -> dict:
    alias = session.get(TrackingLinkAlias, alias_id)
    if not alias:
        raise HTTPException(404, "Код не найден")
    alias.status = body.status
    alias.archived_at = datetime.now(UTC) if body.status == "archived" else None
    session.commit()
    return {"id": alias.id, "status": alias.status}


@app.post("/bot-api/link-aliases/{alias_id}/channel-invite", dependencies=[Depends(require_admin)])
def create_channel_invite(alias_id: str, session: Session = Depends(get_db)) -> dict:
    alias = session.get(TrackingLinkAlias, alias_id)
    link = session.get(TrackingLink, alias.tracking_link_id) if alias else None
    if not alias or not link or link.target_kind != "channel_invite":
        raise HTTPException(404, "Код ссылки на канал не найден")
    if not settings.telegram_channel_id:
        raise HTTPException(409, "TELEGRAM_CHANNEL_ID ещё не настроен")
    if alias.telegram_invite_url:
        return {"id": alias.id, "invite_url": alias.telegram_invite_url, "already_created": True}
    result = client().create_chat_invite_link(settings.telegram_channel_id, f"{alias.token} · {link.name}", alias.creates_join_request)
    alias.telegram_invite_url = result["invite_link"]
    alias.telegram_chat_id = settings.telegram_channel_id
    session.commit()
    return {"id": alias.id, "invite_url": alias.telegram_invite_url, "already_created": False}


@app.post("/bot-api/link-aliases/{alias_id}/revoke-channel-invite", dependencies=[Depends(require_admin)])
def revoke_channel_invite(alias_id: str, session: Session = Depends(get_db)) -> dict:
    alias = session.get(TrackingLinkAlias, alias_id)
    if not alias or not alias.telegram_invite_url or not alias.telegram_chat_id:
        raise HTTPException(404, "Активная invite-ссылка не найдена")
    client().revoke_chat_invite_link(alias.telegram_chat_id, alias.telegram_invite_url)
    alias.status = "archived"; alias.archived_at = datetime.now(UTC)
    session.commit()
    return {"id": alias.id, "status": alias.status}


@app.get("/bot-api/tracking-links", dependencies=[Depends(require_admin)])
def tracking_stats(session: Session = Depends(get_db)) -> list[dict]:
    return list_link_rules(session)


@app.get("/bot-api/tracking-events", dependencies=[Depends(require_admin)])
def tracking_events(link_id: str | None = None, event_type: str | None = None, session: Session = Depends(get_db)) -> list[dict]:
    query = select(TrackingEvent).order_by(TrackingEvent.occurred_at.desc()).limit(1000)
    if link_id:
        query = query.where(TrackingEvent.tracking_link_id == link_id)
    if event_type:
        query = query.where(TrackingEvent.event_type == event_type)
    return [{"id": row.id, "link_id": row.tracking_link_id, "alias_id": row.alias_id, "user_id": row.user_id, "telegram_user_id": row.telegram_user_id, "type": row.event_type, "metadata": row.metadata_json, "occurred_at": row.occurred_at} for row in session.scalars(query)]


@app.get("/bot-api/link-rules/{link_id}/events", dependencies=[Depends(require_admin)])
def link_rule_events(link_id: str, session: Session = Depends(get_db)) -> list[dict]:
    if not session.get(TrackingLink, link_id):
        raise HTTPException(404, "Правило не найдено")
    return tracking_events(link_id=link_id, session=session)


@app.get("/bot-api/link-analytics", dependencies=[Depends(require_admin)])
def link_analytics(session: Session = Depends(get_db)) -> dict:
    rules = list_link_rules(session)
    return {"rules": len(rules), "clicks": sum(row["clicks"] for row in rules), "starts": sum(row["starts"] for row in rules), "unique_starts": sum(row["unique_starts"] for row in rules), "items": rules}


@app.get("/bot-api/tags", dependencies=[Depends(require_admin)])
def search_tags(q: str = "", session: Session = Depends(get_db)) -> list[dict]:
    query = select(CrmTag).where(CrmTag.status.in_(["active", "merged"])).order_by(CrmTag.name).limit(100)
    if q:
        query = query.where(CrmTag.name.ilike(f"%{q}%"))
    return [{"id": row.id, "name": row.name, "category": row.category, "status": row.status, "merged_into_tag_id": row.merged_into_tag_id} for row in session.scalars(query)]


@app.get("/bot-api/tags/search", dependencies=[Depends(require_admin)])
def search_tags_alias(q: str = "", session: Session = Depends(get_db)) -> list[dict]:
    return search_tags(q, session)


@app.post("/bot-api/tags", dependencies=[Depends(require_admin)])
def create_tag(body: TagCreateIn, session: Session = Depends(get_db)) -> dict:
    existing = session.scalar(select(CrmTag).where(func.lower(CrmTag.name) == body.name.strip().lower()))
    if existing:
        return {"id": existing.id, "name": existing.name, "created": False}
    row = CrmTag(code=tag_code(body.name), name=body.name.strip(), category="manual", status="active")
    session.add(row); session.commit()
    return {"id": row.id, "name": row.name, "created": True}


@app.post("/bot-api/utm/parse", dependencies=[Depends(require_admin)])
def parse_utm(body: UtmParseIn, session: Session = Depends(get_db)) -> dict:
    result = parse_utm_url(body.url)
    for item in result["parameters"]:
        rule = session.scalar(select(UtmTagRule).where(UtmTagRule.parameter_name == item["name"], UtmTagRule.normalized_value == item["normalized_value"], UtmTagRule.status == "active"))
        tag = session.get(CrmTag, rule.tag_id) if rule else None
        item["mapping"] = {"rule_id": rule.id, "tag_id": tag.id, "tag_name": tag.name} if tag else None
    return result


@app.get("/bot-api/utm/unresolved", dependencies=[Depends(require_admin)])
def unresolved_utm(session: Session = Depends(get_db)) -> list[dict]:
    return unresolved_utm_groups(session)


@app.post("/bot-api/utm/rules", dependencies=[Depends(require_admin)])
def save_utm_rule(body: UtmRuleIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    parameter = body.parameter_name.strip().casefold()
    normalized = normalize_value(body.raw_value)
    if not parameter.startswith("utm_"):
        raise HTTPException(422, "Разрешены только параметры utm_*")
    if not session.get(CrmTag, body.tag_id):
        raise HTTPException(422, "Выбранный тег не найден")
    row = session.scalar(select(UtmTagRule).where(UtmTagRule.parameter_name == parameter, UtmTagRule.normalized_value == normalized))
    if row:
        row.raw_value = body.raw_value; row.tag_id = body.tag_id; row.status = "active"; row.created_by = admin
    else:
        row = UtmTagRule(parameter_name=parameter, raw_value=body.raw_value, normalized_value=normalized, tag_id=body.tag_id, created_by=admin)
        session.add(row)
    session.commit()
    return {"id": row.id, "parameter_name": row.parameter_name, "normalized_value": row.normalized_value, "tag_id": row.tag_id}


@app.post("/bot-api/utm/apply", dependencies=[Depends(require_admin)])
def apply_utm_rules(body: dict, session: Session = Depends(get_db)) -> dict:
    preview = bool(body.get("preview", True))
    changed_sessions = changed_events = 0
    for row in session.scalars(select(TrackingEvent).where(TrackingEvent.event_type == "web_click")):
        raw = (row.metadata_json or {}).get("raw_query") or {}
        resolved = exact_utm_matches(session, raw)
        if resolved and (row.metadata_json or {}).get("resolved_tag_ids") != resolved:
            changed_events += 1
            if not preview:
                row.metadata_json = {**(row.metadata_json or {}), "resolved_tag_ids": resolved}
    from app.models import TrackingSession
    for row in session.scalars(select(TrackingSession).where(TrackingSession.consumed_at.is_(None))):
        resolved = exact_utm_matches(session, row.raw_query or {})
        if resolved != list(row.resolved_tag_ids or []):
            changed_sessions += 1
            if not preview:
                row.resolved_tag_ids = resolved
    if not preview:
        session.commit()
    return {"preview": preview, "events": changed_events, "pending_sessions": changed_sessions}


@app.post("/bot-api/utm/apply-preview", dependencies=[Depends(require_admin)])
def preview_utm_rules(session: Session = Depends(get_db)) -> dict:
    return apply_utm_rules({"preview": True}, session)


@app.get("/bot-api/tracking-platforms", dependencies=[Depends(require_admin)])
def tracking_platforms(session: Session = Depends(get_db)) -> list[str]:
    defaults = ["YouTube", "Пикабу", "Яндекс Директ", "Telegram", "ВКонтакте", "Сайт", "Email"]
    existing = [value for value in session.scalars(select(TrackingLink.platform).distinct().order_by(TrackingLink.platform)) if value]
    return list(dict.fromkeys([*defaults, *existing]))


@app.post("/bot-api/broadcasts", dependencies=[Depends(require_admin)])
def create_broadcast(body: BroadcastIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    allowed_segment_keys = {"status", "telegram_user_ids", "tag_ids", "product_codes", "access_codes"}
    unknown = set(body.segment) - allowed_segment_keys
    if unknown:
        raise HTTPException(422, f"Неизвестные поля сегмента: {', '.join(sorted(unknown))}")
    segment = dict(body.segment)
    segment.setdefault("status", "active")
    if segment["status"] not in {"active", "maintenance_waitlist"}:
        raise HTTPException(422, "Рассылка разрешена только active или maintenance_waitlist")
    buttons = []
    for button in body.buttons:
        label = str(button.get("text", "")).strip()
        url = str(button.get("url", "")).strip()
        variables = template_variables(url)
        personal_url = (
            len(variables) == 1
            and url == "{{" + variables[0] + "}}"
            and variables[0] != "personal_intensive_current_day_url"
            and variable_is_allowed("", variables[0])
        )
        if not label or len(label) > 64 or not (url.startswith(("https://", "http://")) or personal_url):
            raise HTTPException(422, "У кнопки нужны текст до 64 символов и http(s)-ссылка")
        buttons.append({"text": label, "url": url})
    segment["_buttons"] = buttons
    _validate_media_reference(body.media_path)
    content = ContentItem(code=f"broadcast_{secrets.token_hex(6)}", title=body.title, body_source=body.text, media_kind=body.media_kind, media_path=body.media_path, labels=["разовая рассылка"], status="ready", origin_system="admin")
    session.add(content); session.flush()
    row = Broadcast(title=body.title, content_item_id=content.id, segment=segment, status="draft", created_by=admin)
    session.add(row); session.commit()
    return {"id":row.id,"status":row.status,"scheduled_at":row.scheduled_at}


@app.get("/bot-api/broadcasts/{broadcast_id}/preview", dependencies=[Depends(require_admin)])
def preview_broadcast(broadcast_id: str, session: Session = Depends(get_db)) -> dict:
    row = session.get(Broadcast, broadcast_id)
    if not row:
        raise HTTPException(404, "Broadcast not found")
    contacts = _broadcast_contacts(session, row)
    return {
        "id": row.id,
        "recipient_count": len(contacts),
        "sample": [
            {"id": contact.id, "telegram_user_id": contact.telegram_user_id, "username": contact.username}
            for contact in contacts[:10]
        ],
        "maintenance_limited": settings.telegram_maintenance_mode,
    }


def _confirm_broadcast_audience(session: Session, row: Broadcast, expected: int) -> int:
    actual = len(_broadcast_contacts(session, row))
    if actual != expected:
        raise HTTPException(409, f"Аудитория изменилась: было подтверждено {expected}, сейчас {actual}. Обновите preview.")
    return actual


@app.post("/bot-api/broadcasts/{broadcast_id}/launch", dependencies=[Depends(require_admin)])
def launch_broadcast(broadcast_id: str, body: BroadcastConfirmIn, session: Session = Depends(get_db)) -> dict:
    row = session.get(Broadcast, broadcast_id)
    if not row:
        raise HTTPException(404, "Broadcast not found")
    if row.status != "draft":
        raise HTTPException(409, "Broadcast already launched")
    _confirm_broadcast_audience(session, row, body.confirmed_recipient_count)
    sent, failed = _deliver_broadcast(
        session,
        row,
        client(),
        max_client() if settings.max_bot_token else None,
        snapshot=True,
    )
    return {"id":row.id,"status":row.status,"sent":sent,"failed":failed}


@app.post("/bot-api/broadcasts/{broadcast_id}/schedule", dependencies=[Depends(require_admin)])
def schedule_broadcast(broadcast_id: str, body: BroadcastScheduleIn, session: Session = Depends(get_db)) -> dict:
    row = session.get(Broadcast, broadcast_id)
    if not row:
        raise HTTPException(404, "Broadcast not found")
    if row.status != "draft":
        raise HTTPException(409, "Планировать можно только draft")
    try:
        scheduled_at = datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, "Некорректная дата отправки") from None
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=UTC)
    if scheduled_at <= datetime.now(UTC):
        raise HTTPException(422, "Время отправки должно быть в будущем")
    _confirm_broadcast_audience(session, row, body.confirmed_recipient_count)
    _snapshot_broadcast_recipients(session, row)
    row.scheduled_at = scheduled_at
    row.status = "scheduled"
    session.commit()
    return {"id": row.id, "status": row.status, "scheduled_at": row.scheduled_at, "recipients": body.confirmed_recipient_count}


@app.post("/bot-api/broadcasts/{broadcast_id}/test", dependencies=[Depends(require_admin)])
def test_broadcast(broadcast_id: str, body: BroadcastTestIn, admin: str = Depends(require_admin), session: Session = Depends(get_db)) -> dict:
    row = session.get(Broadcast, broadcast_id)
    contact = session.get(Contact, body.contact_id)
    if not row or not contact:
        raise HTTPException(404, "Broadcast or contact not found")
    if contact.telegram_user_id not in allowed_telegram_ids(settings.telegram_maintenance_allowed_user_ids):
        raise HTTPException(409, "Тест рассылки разрешён только owner-аккаунтам")
    content = session.get(ContentItem, row.content_item_id)
    message_id = _send_broadcast_content(session, contact, content, {"buttons": (row.segment or {}).get("_buttons", [])}, client())
    session.add(ManualMessage(contact_id=contact.id, direction="out", body_source=f"[Тест рассылки: {row.title}]\n{content.body_source}", status="sent", operator_email=admin, platform_message_id=message_id))
    session.commit()
    return {"status": "sent", "platform_message_id": message_id}


@app.post("/bot-api/broadcasts/{broadcast_id}/retry", dependencies=[Depends(require_admin)])
def retry_broadcast(broadcast_id: str, session: Session = Depends(get_db)) -> dict:
    row = session.get(Broadcast, broadcast_id)
    if not row:
        raise HTTPException(404, "Broadcast not found")
    failed_rows = list(session.scalars(select(BroadcastRecipient).where(BroadcastRecipient.broadcast_id == row.id, BroadcastRecipient.status == "failed")))
    if not failed_rows:
        raise HTTPException(409, "Нет неудачных доставок для повтора")
    for recipient in failed_rows:
        recipient.status = "pending"
        recipient.error_message = None
    session.flush()
    sent, failed = _deliver_broadcast(
        session,
        row,
        client(),
        max_client() if settings.max_bot_token else None,
    )
    return {"id": row.id, "status": row.status, "sent": sent, "failed": failed}


@app.get("/bot-api/broadcasts", dependencies=[Depends(require_admin)])
def list_broadcasts(session: Session = Depends(get_db)) -> list[dict]:
    rows = session.execute(select(Broadcast, ContentItem, func.count(BroadcastRecipient.id).filter(BroadcastRecipient.status == "sent"), func.count(BroadcastRecipient.id).filter(BroadcastRecipient.status == "failed")).join(ContentItem, ContentItem.id == Broadcast.content_item_id).outerjoin(BroadcastRecipient, BroadcastRecipient.broadcast_id == Broadcast.id).group_by(Broadcast.id, ContentItem.id).order_by(Broadcast.created_at.desc())).all()
    return [{"id":row.id,"title":row.title,"status":row.status,"scheduled_at":row.scheduled_at,"sent":sent,"failed":failed,"text":content.body_source,"body_source":content.body_source,"media_kind":content.media_kind,"media_path":content.media_path,"segment":{key:value for key,value in (row.segment or {}).items() if key != "_buttons"},"buttons":(row.segment or {}).get("_buttons",[])} for row,content,sent,failed in rows]
