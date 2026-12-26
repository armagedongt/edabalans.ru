from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Protocol

from sqlalchemy import delete, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import BotInstance, ContentItem, Contact, CrmMessengerAccount, CrmTag, CrmUserTag, Sequence, SequenceEdge, SequenceRun, SequenceStep, SequenceVersion, StepDelivery, TrackingEvent, UserVariable
from app.delivery_registry import validate_body
from app.config import get_settings
from app.content_formatting import TEMPLATE_VARIABLE, content_is_runtime_ready, replace_template_values
from app.customer_lifecycle import stop_runs_for_contact
from app.intensive_access import mark_post_links, personal_tracking_values, post_link
from urllib.parse import parse_qs, urlsplit


logger = logging.getLogger(__name__)
PERSONAL_CHANNEL_POST_TEMPLATE = re.compile(
    r"{{\s*personal_channel_post_([1-9][0-9]{0,6})_url\s*}}"
)
DELIVERY_RETRY_DELAYS = (60, 5 * 60, 15 * 60, 60 * 60, 3 * 60 * 60)
HTTP_STATUS_PATTERN = re.compile(r"\b([45][0-9]{2})\b")


class Sender(Protocol):
    def send_content(self, chat_id: str, content: Any, configuration: dict[str, Any]) -> str: ...
    def subscription_status(self, user_id: str) -> bool | None: ...


def utcnow() -> datetime:
    return datetime.now(UTC)


def _delivery_http_status(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    match = HTTP_STATUS_PATTERN.search(str(exc))
    return int(match.group(1)) if match else None


def _recipient_is_unreachable(exc: Exception) -> bool:
    message = str(exc).casefold()
    return _delivery_http_status(exc) == 403 or any(
        marker in message
        for marker in (
            "blocked by the user",
            "bot was blocked",
            "chat not found",
            "user is deactivated",
            "dialog was removed",
        )
    )


def _delivery_is_retryable(exc: Exception) -> bool:
    status = _delivery_http_status(exc)
    if status in {408, 409, 425, 429} or (status is not None and status >= 500):
        return True
    name = type(exc).__name__.casefold()
    message = str(exc).casefold()
    return any(marker in name or marker in message for marker in (
        "timeout",
        "connecterror",
        "connectionerror",
        "networkerror",
        "temporarily unavailable",
        "name or service not known",
    ))


def _delivery_not_expired(delivery: StepDelivery) -> bool:
    value = (delivery.payload_snapshot or {}).get("expires_at")
    if not value:
        return True
    try:
        expires_at = datetime.fromisoformat(str(value))
    except ValueError:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at > utcnow()


def _record_delivery_event(
    session: Session,
    contact: Contact,
    delivery: StepDelivery,
    event_type: str,
    metadata: dict[str, Any],
) -> None:
    session.add(TrackingEvent(
        contact_id=contact.id,
        user_id=contact.user_id,
        telegram_user_id=contact.telegram_user_id,
        event_type=event_type,
        deduplication_key=f"delivery:{delivery.id}:{event_type}:{delivery.attempt_count}",
        metadata_json={
            "delivery_id": delivery.id,
            "step_key": delivery.step_key,
            "attempt": delivery.attempt_count,
            **metadata,
        },
    ))


def published_version(session: Session, sequence_code: str) -> SequenceVersion | None:
    return session.scalar(
        select(SequenceVersion)
        .join(Sequence, Sequence.id == SequenceVersion.sequence_id)
        .where(Sequence.code == sequence_code, SequenceVersion.status == "published")
        .order_by(SequenceVersion.version_no.desc())
    )


def start_run(session: Session, contact_id: str, sequence_code: str, time_scale: float = 1.0) -> SequenceRun:
    contact = session.get(Contact, contact_id)
    existing_query = select(SequenceRun).where(
        SequenceRun.status.in_(["active", "waiting"])
    )
    if contact is not None and contact.user_id:
        existing_query = existing_query.join(
            Contact, Contact.id == SequenceRun.contact_id
        ).where(Contact.user_id == contact.user_id)
    else:
        existing_query = existing_query.where(SequenceRun.contact_id == contact_id)
    existing = session.scalar(existing_query.order_by(SequenceRun.started_at.desc()))
    if existing:
        return existing
    version = published_version(session, sequence_code)
    if not version:
        raise ValueError(f"No published version for sequence {sequence_code}")
    first = session.scalar(select(SequenceStep).where(SequenceStep.sequence_version_id == version.id, SequenceStep.enabled.is_(True)).order_by(SequenceStep.position))
    run = SequenceRun(contact_id=contact_id, sequence_version_id=version.id, current_step_key=first.step_key if first else None, status="active", next_action_at=utcnow(), time_scale=time_scale)
    session.add(run); session.flush()
    return run


def _step(session: Session, run: SequenceRun) -> SequenceStep | None:
    if not run.current_step_key:
        return None
    return session.scalar(select(SequenceStep).where(SequenceStep.sequence_version_id == run.sequence_version_id, SequenceStep.step_key == run.current_step_key))


def _legacy_next(session: Session, run: SequenceRun, step: SequenceStep) -> SequenceStep | None:
    if step.next_step_key:
        return session.scalar(select(SequenceStep).where(SequenceStep.sequence_version_id == run.sequence_version_id, SequenceStep.step_key == step.next_step_key))
    return session.scalar(select(SequenceStep).where(SequenceStep.sequence_version_id == run.sequence_version_id, SequenceStep.position > step.position, SequenceStep.enabled.is_(True)).order_by(SequenceStep.position))


def _edge(session: Session, run: SequenceRun, step: SequenceStep, branch_key: str) -> SequenceEdge | None:
    edge = session.scalar(
        select(SequenceEdge)
        .where(
            SequenceEdge.sequence_version_id == run.sequence_version_id,
            SequenceEdge.from_step_key == step.step_key,
            SequenceEdge.branch_key == branch_key,
            SequenceEdge.enabled.is_(True),
        )
        .order_by(SequenceEdge.priority)
    )
    if not edge and branch_key != "default":
        edge = session.scalar(
            select(SequenceEdge)
            .where(
                SequenceEdge.sequence_version_id == run.sequence_version_id,
                SequenceEdge.from_step_key == step.step_key,
                SequenceEdge.branch_key == "default",
                SequenceEdge.enabled.is_(True),
            )
            .order_by(SequenceEdge.priority)
        )
    return edge


def _set_next(session: Session, run: SequenceRun, step: SequenceStep, branch_key: str = "default") -> bool:
    resume=(run.context or {}).get("campaign_resume")
    if resume and step.kind in {"MESSAGE","PHOTO","VIDEO","VOICE"}:
        run.current_step_key=resume["step_key"]
        run.next_action_at=datetime.fromisoformat(resume["next_action_at"]) if resume.get("next_action_at") else None
        context={**run.context,"campaign_pending":run.context.get("campaign_pending",[])[1:],"campaign_catchup_done":True}
        context.pop("campaign_resume",None)
        run.context=context
        return False
    edge = _edge(session, run, step, branch_key)
    if edge and edge.target_sequence_code:
        target = published_version(session, edge.target_sequence_code)
        run.status = "completed" if target else "branch_pending"
        run.finished_at = utcnow() if target else None
        run.next_action_at = None
        if target:
            # SessionLocal disables autoflush. Persist the completed source run
            # before start_run checks for another active run on this contact.
            session.flush()
            next_run = start_run(session, run.contact_id, edge.target_sequence_code, run.time_scale)
            if (step.configuration or {}).get("carry_campaign_start"):
                next_run.started_at = run.started_at
                next_run.context = {**next_run.context, **run.context}
        else:
            run.context = {**run.context, "pending_sequence": edge.target_sequence_code}
        return True
    nxt = None
    if edge and edge.to_step_key:
        nxt = session.scalar(
            select(SequenceStep).where(
                SequenceStep.sequence_version_id == run.sequence_version_id,
                SequenceStep.step_key == edge.to_step_key,
                SequenceStep.enabled.is_(True),
            )
        )
    elif not edge:
        # Совместимость нужна только на время применения миграции, которая
        # переводит старые next_step_key/configuration в явные связи.
        nxt = _legacy_next(session, run, step)
    run.current_step_key = nxt.step_key if nxt else None
    if not nxt:
        run.status = "completed"
        run.finished_at = utcnow()
    return False


def _variable(session: Session, contact_id: str, key: str) -> Any:
    row = session.scalar(select(UserVariable).where(UserVariable.contact_id == contact_id, UserVariable.key == key))
    return row.value.get("value") if row else None


def _write_variable(session: Session, contact_id: str, key: str, value: Any) -> None:
    row = session.scalar(select(UserVariable).where(UserVariable.contact_id == contact_id, UserVariable.key == key))
    if row:
        row.value = {"value": value}
    else:
        session.add(UserVariable(contact_id=contact_id, key=key, value={"value": value}))


def _has_content_tag(session: Session, contact: Contact, tag_id: str) -> bool:
    if not contact.user_id or not tag_id:
        return False
    return bool(session.scalar(select(CrmUserTag.id).where(
        CrmUserTag.user_id == contact.user_id,
        CrmUserTag.tag_id == tag_id,
    )))


def _assign_content_tag(session: Session, contact: Contact, tag_id: str) -> None:
    """Assign a canonical content tag once, preserving its first-received date."""
    if not tag_id:
        return
    if not contact.user_id:
        raise RuntimeError("Content tag requires a CRM user")
    tag = session.get(CrmTag, tag_id)
    if not tag or tag.status != "active":
        raise RuntimeError(f"Canonical content tag is unavailable: {tag_id}")
    if not _has_content_tag(session, contact, tag_id):
        session.add(CrmUserTag(
            user_id=contact.user_id,
            tag_id=tag_id,
            source="telegram_content_delivery",
        ))


def _intensive_day_opened(session: Session, contact: Contact, day: int) -> bool:
    """Read the intensive progress owned by the backend without duplicating it."""
    if not contact.user_id:
        return False
    try:
        return bool(session.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM course_stage_progress
                    WHERE user_id = :user_id
                      AND course_code = 'intensive'
                      AND stage_number = :day
                )
            """),
            {"user_id": contact.user_id, "day": day},
        ).scalar_one())
    except SQLAlchemyError:
        # Unit-test SQLite databases and a partially migrated environment may not
        # contain the backend-owned table yet. Fail closed: no open is recorded.
        return False


def _delay_anchor(session: Session, run: SequenceRun, config: dict[str, Any]) -> datetime:
    anchor_step = str(config.get("anchor_step") or "")
    if not anchor_step or anchor_step == "run_started_at":
        return run.started_at
    # SessionLocal deliberately disables autoflush. An anchored delay can follow
    # a message in the same advance_run call, so persist its sent status first.
    session.flush()
    delivery = session.scalar(select(StepDelivery).where(
        StepDelivery.run_id == run.id,
        StepDelivery.step_key == anchor_step,
        StepDelivery.status == "sent",
    ))
    if not delivery or not delivery.sent_at:
        raise RuntimeError(f"Delay anchor was not delivered: {anchor_step}")
    return delivery.sent_at


def _runtime_template_values(run: SequenceRun, config: dict[str, Any]) -> dict[str, str]:
    values = {
        str(key): str(value)
        for key, value in (config.get("template_values") or {}).items()
    }
    for key in ("unopened_day_number", "wait_interval"):
        if run.context.get(key) is not None:
            values[key] = str(run.context[key])
    return values


def _record_subscription_check(
    session: Session,
    run: SequenceRun,
    contact: Contact,
    step: SequenceStep,
    subscribed: bool | None,
) -> None:
    """Store the whole subscription journey as events, without inventing tags."""
    config = step.configuration or {}
    prompted = bool(run.context.get("subscription_prompted"))
    if subscribed is None:
        outcome = "not_checked_placeholder"
    elif subscribed:
        outcome = "subscribed_after_prompt" if prompted else "already_subscribed"
    else:
        if prompted:
            outcome = "not_subscribed_after_prompt"
        elif config.get("stage") == "before_day1":
            outcome = "not_subscribed_initially"
        else:
            outcome = "not_subscribed_at_check"
        run.context = {**run.context, "subscription_prompted": True}
    session.add(TrackingEvent(
        contact_id=contact.id,
        user_id=contact.user_id,
        telegram_user_id=contact.telegram_user_id,
        event_type="subscription_check",
        metadata_json={
            "run_id": run.id,
            "step_key": step.step_key,
            "stage": config.get("stage", step.step_key),
            "subscribed": subscribed,
            "outcome": outcome,
        },
    ))
    if contact.user_id:
        platform = _contact_platform(session, contact)
        if platform == "max" and subscribed is None:
            return
        account = session.scalar(select(CrmMessengerAccount).where(
            CrmMessengerAccount.user_id == contact.user_id,
            CrmMessengerAccount.platform == platform,
        ))
        if account:
            previous_status = account.subscription_status
            account.subscription_status = "unknown" if subscribed is None else ("subscribed" if subscribed else "not_subscribed")
            account.subscription_checked_at = utcnow()
            if subscribed is not None and platform == "telegram":
                target_name = (
                    "Подписан"
                    if subscribed
                    else ("Отписался" if previous_status == "subscribed" else "Не подписан")
                )
                subscription_tags = list(session.scalars(select(CrmTag).where(
                    CrmTag.name.in_(["Подписан", "Не подписан", "Отписался"]),
                    CrmTag.status == "active",
                )))
                target = next((tag for tag in subscription_tags if tag.name == target_name), None)
                if target:
                    other_ids = [tag.id for tag in subscription_tags if tag.id != target.id]
                    if other_ids:
                        session.execute(delete(CrmUserTag).where(
                            CrmUserTag.user_id == contact.user_id,
                            CrmUserTag.tag_id.in_(other_ids),
                        ))
                    exists = session.scalar(select(CrmUserTag.id).where(
                        CrmUserTag.user_id == contact.user_id,
                        CrmUserTag.tag_id == target.id,
                    ))
                    if not exists:
                        session.add(CrmUserTag(
                            user_id=contact.user_id,
                            tag_id=target.id,
                            source="telegram_subscription_check",
                        ))


def has_paid_product(session: Session, contact: Contact, product_codes: list[str], variable_key: str) -> bool:
    if contact.user_id and session.bind and session.bind.dialect.name == "postgresql":
        placeholders = ",".join(f":code_{index}" for index in range(len(product_codes)))
        params = {f"code_{index}": code for index, code in enumerate(product_codes)}
        value = session.execute(
            text(f"""
                SELECT EXISTS (
                    SELECT 1 FROM payments p
                    JOIN products pr ON pr.id = p.product_id
                    WHERE p.user_id = :user_id
                      AND p.payment_status = 'paid'
                      AND pr.code IN ({placeholders})
                    UNION ALL
                    SELECT 1 FROM user_accesses ua
                    JOIN resources r ON r.id = ua.resource_id
                    WHERE ua.user_id = :user_id
                      AND ua.revoked_at IS NULL
                      AND ua.paused_at IS NULL
                      AND (ua.expires_at IS NULL OR ua.expires_at > now())
                      AND r.code = 'ACCESS_MASTERCLASS'
                )
            """),
            {"user_id": contact.user_id, **params},
        ).scalar_one()
        if value:
            return True
    return bool(_variable(session, contact.id, f"has_product:{variable_key}"))


def _replace_configuration_values(value: Any, values: dict[str, str]) -> Any:
    if isinstance(value, str):
        return replace_template_values(value, values)
    if isinstance(value, list):
        return [_replace_configuration_values(item, values) for item in value]
    if isinstance(value, dict):
        return {
            key: _replace_configuration_values(item, values)
            for key, item in value.items()
        }
    return value


def _contact_platform(session: Session, contact: Contact) -> str:
    bot_code = session.scalar(select(BotInstance.code).where(BotInstance.id == contact.bot_instance_id))
    return "max" if bot_code == "max" else "telegram"


def personalized_delivery(
    session: Session,
    contact: Contact,
    content: ContentItem,
    configuration: dict[str, Any],
) -> tuple[Any, dict[str, Any]]:
    body = content.body_source or ""
    post_code = configuration.get("post_code")
    if not post_code and not any(match.group(1).startswith("personal_") for match in TEMPLATE_VARIABLE.finditer(f"{body}\n{configuration}")):
        return content, configuration
    if not contact.user_id:
        raise RuntimeError("Personal link requires a CRM user")
    source = f"{body}\n{configuration}"
    channel_post_numbers = {
        int(match.group(1))
        for match in PERSONAL_CHANNEL_POST_TEMPLATE.finditer(source)
    }
    platform = _contact_platform(session, contact)
    values = personal_tracking_values(
        session,
        user_id=contact.user_id,
        platform=platform,
        public_url=get_settings().intensive_public_url,
        channel_post_numbers=channel_post_numbers,
    )
    requested_day = configuration.get("personal_intensive_day")
    if requested_day is not None:
        try:
            day_number = int(requested_day)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("Invalid personal intensive day") from exc
        day_url = values.get(f"personal_intensive_day_{day_number}_url")
        if not day_url:
            raise RuntimeError("Invalid personal intensive day")
        values["personal_intensive_current_day_url"] = day_url
        configuration = {
            key: value
            for key, value in configuration.items()
            if key != "personal_intensive_day"
        }
    rendered = SimpleNamespace(
        code=content.code,
        title=content.title,
        body_source=replace_template_values(body, values),
        media_kind=content.media_kind,
        media_path=content.media_path,
        telegram_file_id=content.telegram_file_id,
    )
    config = _replace_configuration_values(configuration, values)
    # The published first-days graph used a blanket False for every message.
    # Treat that generated default as automatic without republishing the graph.
    from app.onepage_campaign import CAMPAIGN
    if config.get("campaign") == CAMPAIGN and post_code == "W11" and config.get("link_preview") is False:
        config.pop("link_preview")
    if post_code:
        token = parse_qs(urlsplit(values["personal_intensive_url"]).query)["i"][0]
        attribution = dict(platform=platform, post_code=post_code, token=token)
        rendered.body_source = mark_post_links(rendered.body_source, **attribution)
        for button in config.get("buttons", []):
            if button.get("url"):
                button["url"] = post_link(button["url"], **attribution)
    return rendered, config


def advance_run(
    session: Session,
    run: SequenceRun,
    sender: Sender,
    max_steps: int = 100,
    *,
    delivery_contact: Contact | None = None,
) -> SequenceRun:
    # Publication may append pending families concurrently with the scheduler.
    # Serialize context updates and reload it after acquiring the run lock.
    session.flush()
    session.refresh(run,with_for_update=True)
    contact = delivery_contact or session.get(Contact, run.contact_id)
    from app.onepage_campaign import CAMPAIGN, SKIP, family_received, record_family, before_message, live
    first = session.scalar(select(SequenceStep).where(SequenceStep.sequence_version_id == run.sequence_version_id).order_by(SequenceStep.position))
    campaign_run = bool(first and first.configuration.get("campaign") == CAMPAIGN)
    if campaign_run and not live(session):
        run.status = "paused"
        session.commit()
        return run
    if get_settings().temporary_intensive_entry_enabled:
        from app.temporary_entry import MARKETING_CODES
        code = session.scalar(select(Sequence.code).join(SequenceVersion, SequenceVersion.sequence_id == Sequence.id).where(SequenceVersion.id == run.sequence_version_id))
        if code in MARKETING_CODES and not campaign_run:
            run.status = "paused"
            run.context = {**(run.context or {}), "paused_reason": "temporary_intensive_entry"}
            session.commit()
            return run
    if campaign_run and run.context.get("campaign_pending") and not run.context.get("campaign_resume"):
        pending=run.context["campaign_pending"][0]
        run.context={**run.context,"campaign_resume":{"step_key":run.current_step_key,"next_action_at":run.next_action_at.isoformat() if run.next_action_at else None}}
        run.current_step_key=pending["step_key"]
    for _ in range(max_steps):
        if run.context.get("campaign_catchup_done"):
            context=dict(run.context); context.pop("campaign_catchup_done",None); run.context=context
            break
        if run.status != "active":
            break
        step = _step(session, run)
        if not step:
            run.status = "completed"; run.finished_at = utcnow(); break
        config = step.configuration or {}
        if step.kind in {"MESSAGE", "PHOTO", "VIDEO", "VIDEO_NOTE", "VOICE"}:
            family = config.get("family_id") if campaign_run else None
            if campaign_run:
                family_item = session.get(ContentItem, step.content_item_id)
                family = next((label.split(":",1)[1] for label in (family_item.labels or []) if label.startswith("campaign_family:")), family) if family_item else family
            if campaign_run:
                from app.models import CrmUser
                from app.temporary_entry import entry_decision
                session.scalar(select(CrmUser).where(CrmUser.id == contact.user_id).with_for_update())
                if entry_decision(session, contact) != "article":
                    run.status = "stopped"; run.finished_at = utcnow(); break
                content = session.get(ContentItem, step.content_item_id)
                if (content and (content.source_markdown or content.body_source or "").strip() == SKIP) or (family and family_received(session, contact, family)):
                    _set_next(session, run, step)
                    continue
                before_message(session, run, contact, step, sender)
            key = f"{run.id}:{step.step_key}" + (":"+family if family else "")
            delivery = session.scalar(select(StepDelivery).where(StepDelivery.idempotency_key == key))
            if delivery and delivery.status == "sent":
                if family:
                    record_family(session, contact, family, (delivery.payload_snapshot or {}).get("content_code"), delivery.platform_message_id)
                try:
                    _assign_content_tag(session, contact, str(config.get("assign_content_tag_id") or ""))
                except RuntimeError as exc:
                    run.status = "error"
                    run.last_error = str(exc)
                    break
                _set_next(session, run, step); continue
            content = session.get(ContentItem, step.content_item_id)
            if not delivery:
                expires_at = utcnow() + timedelta(
                    seconds=max(60, int(config.get("delivery_ttl_seconds") or 86400))
                )
                delivery = StepDelivery(run_id=run.id, step_key=step.step_key, idempotency_key=key, status="pending", scheduled_at=utcnow(), payload_snapshot={"content_code": content.code if content else None, "expires_at": expires_at.isoformat()})
                session.add(delivery); session.flush()
            if not content or not content_is_runtime_ready(content):
                message = f"Content is not owner-approved: {content.code if content else step.step_key}"
                delivery.status = "failed"
                delivery.error_message = message
                run.status = "error"
                run.last_error = message
                break
            rendered_config = None
            try:
                delivery.attempt_count += 1
                delivery.payload_snapshot = {
                    **(delivery.payload_snapshot or {}),
                    "post_code": config.get("post_code"),
                    "target_contact_id": contact.id,
                    "target_platform": _contact_platform(session, contact),
                    "target_platform_user_id": contact.telegram_user_id,
                }
                template_values = _runtime_template_values(run, config)
                if template_values:
                    content = SimpleNamespace(
                        code=content.code,
                        title=content.title,
                        body_source=replace_template_values(content.body_source or "", template_values),
                        media_kind=content.media_kind,
                        media_path=content.media_path,
                        telegram_file_id=content.telegram_file_id,
                    )
                    config = _replace_configuration_values(config, template_values)
                rendered_content, rendered_config = personalized_delivery(
                    session, contact, content, config
                )
                if "{{" in (rendered_content.body_source or "") or "{{" in str(rendered_config):
                    raise RuntimeError(f"Unresolved delivery template: {rendered_content.code}")
                for field in ("media_message_id", "editor_caption"):
                    if delivery.payload_snapshot.get(field):
                        rendered_config[field] = delivery.payload_snapshot[field]
                validate_body("sequence_message", rendered_content.body_source)
                delivery.platform_message_id = sender.send_content(
                    contact.chat_id, rendered_content, rendered_config
                )
                if rendered_content is not content and rendered_content.telegram_file_id:
                    content.telegram_file_id = rendered_content.telegram_file_id
                if config.get("pin_after_send") and hasattr(sender, "pin_message"):
                    try:
                        sender.pin_message(contact.chat_id, delivery.platform_message_id)
                    except Exception as pin_error:
                        delivery.payload_snapshot = {**(delivery.payload_snapshot or {}), "pin_error": str(pin_error)}
                delivery.status = "sent"; delivery.sent_at = utcnow(); delivery.error_message = None
                if family:
                    record_family(session, contact, family, content.code, delivery.platform_message_id)
                    run.context = {**run.context, "last_family": family}
            except Exception as exc:
                for field in ("media_message_id", "editor_caption"):
                    if rendered_config and rendered_config.get(field):
                        delivery.payload_snapshot = {**delivery.payload_snapshot, field: rendered_config[field]}
                message = str(exc)
                delivery.error_message = message
                delivery.error_code = str(_delivery_http_status(exc) or type(exc).__name__)[:80]
                run.last_error = message
                if _recipient_is_unreachable(exc):
                    delivery.status = "undeliverable"
                    contact.status = "blocked"
                    _record_delivery_event(
                        session,
                        contact,
                        delivery,
                        "bot_delivery_blocked",
                        {"reason": delivery.error_code},
                    )
                    stop_runs_for_contact(
                        session,
                        contact.id,
                        reason="recipient_unreachable",
                    )
                elif (
                    _delivery_is_retryable(exc)
                    and delivery.attempt_count <= len(DELIVERY_RETRY_DELAYS)
                    and _delivery_not_expired(delivery)
                ):
                    delay = DELIVERY_RETRY_DELAYS[delivery.attempt_count - 1]
                    delivery.status = "retrying"
                    run.status = "active"
                    run.next_action_at = utcnow() + timedelta(seconds=delay)
                    _record_delivery_event(
                        session,
                        contact,
                        delivery,
                        "message_delivery_retry_scheduled",
                        {"retry_in_seconds": delay, "reason": delivery.error_code},
                    )
                else:
                    delivery.status = "failed"
                    run.status = "error"
                    _record_delivery_event(
                        session,
                        contact,
                        delivery,
                        "message_delivery_dead_letter",
                        {"reason": delivery.error_code},
                    )
                break
            try:
                _assign_content_tag(
                    session,
                    contact,
                    str(config.get("assign_content_tag_id") or ""),
                )
            except RuntimeError as exc:
                # Telegram already accepted the message. Keep the delivery sent so
                # a later repair can attach the tag without sending a duplicate.
                run.status = "error"
                run.last_error = str(exc)
                break
            _set_next(session, run, step)
        elif step.kind == "DELAY":
            _set_next(session, run, step)
            try:
                anchor = _delay_anchor(session, run, config)
            except RuntimeError as exc:
                run.status = "error"
                run.last_error = str(exc)
                break
            run.next_action_at = anchor + timedelta(
                seconds=max(0, step.delay_seconds or 0) * max(run.time_scale, 0.0001)
            )
            if config.get("context_values"):
                run.context = {**run.context, **config["context_values"]}
            break
        elif step.kind == "WAIT_BUTTON":
            timeout_seconds = config.get("timeout_seconds")
            context = {**run.context, "waiting_callback": config.get("callback_data")}
            if timeout_seconds is not None:
                deadline = context.get("waiting_timeout_at")
                if not deadline:
                    deadline = (utcnow() + timedelta(seconds=max(0, timeout_seconds) * max(run.time_scale, 0.0001))).isoformat()
                    context["waiting_timeout_at"] = deadline
                run.next_action_at = datetime.fromisoformat(deadline)
            else:
                run.next_action_at = None
            run.status = "waiting"; run.context = context; break
        elif step.kind in {"CONDITION", "DB_READ"}:
            condition = config.get("condition") or config.get("key")
            if condition and condition.startswith("first_days_"):
                from app.first_days import evaluate
                result = evaluate(session, run, contact, step, sender)
            elif condition == "campaign_telegram":
                result = _contact_platform(session, contact) == "telegram"
            elif condition in {"campaign_unopened", "campaign_needs_percent", "campaign_read"}:
                facts, subscribed = before_message(session, run, contact, step, sender)
                if condition == "campaign_unopened":
                    result = not facts["opened"]
                elif condition == "campaign_read":
                    result = facts["read_percent"] >= 75
                else:
                    result = not family_received(session, contact, "one_percent") and (
                        _contact_platform(session, contact) == "max" or subscribed is False)
            elif condition == "subscription_check" and not config.get("enabled", False):
                result = True
                _record_subscription_check(session, run, contact, step, None)
            elif condition == "subscription_check":
                try:
                    subscribed = sender.subscription_status(contact.telegram_user_id)
                except Exception:
                    logger.exception(
                        "Telegram subscription check failed for contact %s",
                        run.contact_id,
                    )
                    subscribed = None
                # A temporary Telegram/API failure must not lock a person out of
                # the intensive. A confirmed non-membership follows the prompt branch.
                result = subscribed is not False
                _record_subscription_check(session, run, contact, step, subscribed)
            elif condition == "has_product":
                variable_key = config.get("product_code", "masterclass")
                product_codes = config.get("product_codes") or [variable_key]
                result = bool(run.context.get(f"has_product:{variable_key}") or has_paid_product(session, contact, product_codes, variable_key))
            elif condition == "has_content_tag":
                result = _has_content_tag(session, contact, str(config.get("tag_id") or ""))
            elif condition == "needs_intensive_reminder":
                day = int(config.get("day") or 0)
                tag_id = str(config.get("tag_id") or "")
                result = bool(day and not _has_content_tag(session, contact, tag_id) and not _intensive_day_opened(session, contact, day))
                if result:
                    run.context = {**run.context, "unopened_day_number": day}
            else:
                result = bool(_variable(session, run.contact_id, condition))
            branch_key = "true" if result else "false"
            if _edge(session, run, step, branch_key):
                if _set_next(session, run, step, branch_key):
                    break
            elif result and config.get("true_sequence"):
                target = published_version(session, config["true_sequence"])
                if target:
                    run.status = "completed"; run.finished_at = utcnow(); start_run(session, run.contact_id, config["true_sequence"], run.time_scale); break
                run.status = "branch_pending"
                run.next_action_at = None
                run.context = {**run.context, "pending_sequence": config["true_sequence"]}
                break
            else:
                target_key = config.get("true_step" if result else "false_step")
                if target_key:
                    run.current_step_key = target_key
                else:
                    _set_next(session, run, step)
        elif step.kind == "ENTRY_GROUP":
            from app.temporary_entry import deliver_permission_entry
            try:
                result = deliver_permission_entry(session, run, contact, sender)
                run.context = {**run.context, "entry_result": result}
                _set_next(session, run, step)
            except Exception as exc:
                run.status = "error"
                run.last_error = str(exc)
                break
        elif step.kind == "DB_WRITE":
            _write_variable(session, run.contact_id, config["key"], config.get("value")); _set_next(session, run, step)
        elif step.kind == "GOTO":
            if not _edge(session, run, step, "default"):
                run.current_step_key = config["step_key"]
            elif _set_next(session, run, step):
                break
        elif step.kind == "STOP":
            run.status = "completed"; run.current_step_key = None; run.finished_at = utcnow(); break
        else:
            run.status = "error"; run.last_error = f"Unsupported step kind: {step.kind}"; break
    session.commit()
    return run


def resume_callback(session: Session, contact_id: str, callback_data: str) -> SequenceRun | None:
    run = session.scalar(select(SequenceRun).where(SequenceRun.contact_id == contact_id, SequenceRun.status == "waiting").order_by(SequenceRun.started_at.desc()))
    if run is None:
        callback_contact = session.get(Contact, contact_id)
        if callback_contact is not None and callback_contact.user_id:
            run = session.scalar(
                select(SequenceRun)
                .join(Contact, Contact.id == SequenceRun.contact_id)
                .where(
                    Contact.user_id == callback_contact.user_id,
                    SequenceRun.status == "waiting",
                )
                .order_by(SequenceRun.started_at.desc())
            )
    if not run or run.context.get("waiting_callback") != callback_data:
        return None
    step = _step(session, run)
    if not step:
        return None
    _set_next(session, run, step)
    run.status = "active"; run.next_action_at = utcnow(); run.context = {k:v for k,v in run.context.items() if k != "waiting_callback"}
    session.commit()
    return run


def resume_wait_timeout(session: Session, run: SequenceRun) -> SequenceRun:
    """Continue a timed button wait through its explicit timeout edge."""
    if run.status != "waiting" or not run.next_action_at or run.next_action_at > utcnow():
        return run
    step = _step(session, run)
    if not step:
        run.status = "completed"; run.finished_at = utcnow(); session.commit(); return run
    contact = session.get(Contact, run.contact_id)
    if contact:
        session.add(TrackingEvent(
            contact_id=contact.id,
            user_id=contact.user_id,
            telegram_user_id=contact.telegram_user_id,
            event_type="subscription_fail_open",
            metadata_json={"run_id": run.id, "step_key": step.step_key, "outcome": "remained_unsubscribed_after_prompt"},
        ))
    _set_next(session, run, step, "timeout")
    run.status = "active"
    run.next_action_at = utcnow()
    run.context = {k: v for k, v in run.context.items() if k not in {"waiting_callback", "waiting_timeout_at"}}
    session.commit()
    return run


def due_runs(session: Session, limit: int = 50) -> list[SequenceRun]:
    return list(session.scalars(select(SequenceRun).where(
        SequenceRun.next_action_at <= utcnow(),
        or_(SequenceRun.status == "active", SequenceRun.status == "waiting"),
    ).order_by(SequenceRun.next_action_at).limit(limit)))
