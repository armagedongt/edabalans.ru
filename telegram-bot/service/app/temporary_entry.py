"""Temporary article entry for both messengers; no scheduled marketing."""
from __future__ import annotations

from types import SimpleNamespace
from datetime import UTC, datetime, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Broadcast, Contact, ContentItem, CrmTag, CrmUser, CrmUserTag, TrackingEvent, Sequence, SequenceVersion, SequenceRun

FOLLOWUP_CODE = "channel_permission_entry"

CONTENT_CODE = "tpl_channel_article_entry"
VIDEO_CODE = "tpl_temporary_intensive_entry"
CIRCLE_CODE = "tpl_entry_circle"
NAVIGATION_CODE = "tpl_onepage_entry_navigation"
NAVIGATION_TAG_CODE = "post_onepage_entry_navigation"
NAVIGATION_TAG_NAME = "Пост - Навигация"
REPEAT_OFFER_CODE = "tpl_onepage_entry_repeat_offer"
VIDEO_PATH = "/app/media/intensive-entry-2026-09-13-57s80.mp4"
BUTTON_TEXT = "Читать прямо сейчас"
REPEAT_OFFER_BODY = (
    "А если готовы серьезно взяться за похудение — прочитайте описание и отзывы моего "
    "Мастер-класса по изменению питания и пищевых привычек: <b>похудение-это-есть.рф</b>"
)
POOL_CODE = "temporary_intensive_entry_20261005"
POOL_NAME = "Временный вход — единый интенсив"
BLOCKED_STATUSES = {"blocked", "stopped"}
MARKETING_CODES = {"start_attribution_entry", "welcome_intensive", "prepurchase_nurture", "prepurchase_masterclass", "postmasterclass_nurture"}
ENTRY_RULES = (("blocked", "silent"), ("has_masterclass", "normal"), ("stop_presale", "silent"))
# Existing canonical CRM code; the visible name can be edited independently.
STOP_TAG_CODE = "rule2_стоп_до_покупки_мастер_класса_64631f8d"
LEGACY_BODY = (
    "<b>Посмотрите на своё питание и похудение совершенно другими глазами — развидеть это потом будет невозможно!</b>\n\n"
    "Похудеть — не трудно! Трудно — сделать так, чтобы не приходилось худеть каждый год заново!\n\n"
    "Посмотрите на похудение не как на преодоление себя, а как на набор навыков и привычек. "
    "Чем больше навыков и здоровых пищевых привычек вы освоите, тем легче будет похудение "
    "и тем меньше понадобится силы воли.\n\n"
    'Чтобы познакомиться с моим подходом, прочитайте статью <a href="{{personal_intensive_url}}">«Как сделать похудение проще!?»</a>.\n\n'
    "<b>Хватит откладывать, начните прямо сейчас 👇</b>"
)
BODY = (
    "<b>Есть всего два типа людей, которые реально худеют (см. видео)!</b>\n\n"
    "Если вам трудно побороть тягу к сладкому, сложно переносить голод, заколебали срывы на диете и вообще не понятно, как полюбить долбанную здоровую еду — расслабьтесь!\n\n"
    "<b>Это НЕ ваша черта как личности!</b> Это просто недостаток навыков, как вести себя во время похудения!\n\n"
    "Я расскажу, что это за навыки, научу, как их освоить, покажу, как применять, и создам вокруг вас обстановку, чтобы эти навыки закрепились!\n\n"
    '✅ Начните с моей статьи <b><a href="{{personal_intensive_url}}">«Как сделать похудение проще!»</a></b>, в конце которой забирайте 4 задания, чтобы начать худеть по-новому уже сегодня!!'
)
NAVIGATION_BODY = (
    "📌 <b>Навигация!</b>\n\n"
    '<a href="https://t.me/Fitness_Talks">Telegram-канал</a> | <a href="https://max.ru/id230409966750_biz">Канал в MAX</a>\n\n'
    'Обязательно к прочтению: <a href="{{personal_intensive_url}}">«Что надо сделать, чтобы похудение стало проще, а силы воли надо было меньше!»</a>\n\n'
    "Нравится мой подход?👇\n\n"
    'Залетайте на Мастер-класс по изменению питания и пищевых привычек: <a href="{{personal_masterclass_url}}">похудение-это-есть.рф</a>\n\n'
    'По любым вопросам: <a href="https://t.me/FitnessSergey">Telegram</a> /<a href="https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw"> MAX</a>'
)


def pause_marketing(session: Session) -> int:
    runs = list(session.scalars(select(SequenceRun).join(
        SequenceVersion, SequenceVersion.id == SequenceRun.sequence_version_id,
    ).join(Sequence, Sequence.id == SequenceVersion.sequence_id).where(
        Sequence.code.in_(MARKETING_CODES), SequenceRun.status.in_(("active", "waiting", "error")),
    )))
    for run in runs:
        from app.onepage_campaign import CAMPAIGN, live
        from app.models import SequenceStep
        first = session.scalar(select(SequenceStep).where(SequenceStep.sequence_version_id == run.sequence_version_id).order_by(SequenceStep.position))
        if first and first.configuration.get("campaign") == CAMPAIGN and live(session):
            continue
        run.status = "paused"
        run.context = {**(run.context or {}), "paused_reason": "temporary_intensive_entry"}
    for broadcast in session.scalars(select(Broadcast).where(Broadcast.status.in_(("scheduled", "sending")))):
        broadcast.status = "paused"
    return len(runs)


def temporary_response(session: Session, contact: Contact, sender, receipt_id: str, platform: str, public_url: str,
                       *, explicit_start: bool = False) -> dict | None:
    decision = entry_decision(session, contact)
    if platform in ("telegram", "max"):
        from app.first_days import active, code
        if active(session) and explicit_start and decision == "normal":
            from app.customer_lifecycle import stop_presale_runs_for_user
            from app.start_router import send_system_content
            stop_presale_runs_for_user(session, contact.user_id, reason="masterclass_owned")
            from app.onepage_campaign import record_direct
            message_id = send_system_content(session, contact, code("W4"), sender,
                                             configuration={"post_code": "W4", "link_preview": False})
            record_direct(session, contact, "owned", message_id, "W4")
            session.commit()
            return {"ok": True, "temporary_entry": True, "owned": True}
    if decision == "normal":
        return None
    if decision == "silent":
        session.commit()
        return {"ok": True, "temporary_entry": True, "excluded": True}
    return send_temporary_entry(session, contact, sender, receipt_id, platform, public_url, explicit_start=explicit_start)


def seed_temporary_entry(session: Session) -> None:
    if not session.scalar(select(CrmTag).where(CrmTag.code == POOL_CODE)):
        session.add(CrmTag(code=POOL_CODE, name=POOL_NAME, category="manual", status="active"))
    if not session.scalar(select(CrmTag).where(CrmTag.code == NAVIGATION_TAG_CODE)):
        session.add(CrmTag(code=NAVIGATION_TAG_CODE, name=NAVIGATION_TAG_NAME, category="content", status="active"))
    item = session.scalar(select(ContentItem).where(ContentItem.code == VIDEO_CODE))
    if not item:
        item = ContentItem(
            code=VIDEO_CODE, title="Вход — видео и единый интенсив", body_source=BODY,
            source_format="telegram_html", editorial_status="approved", status="published",
            media_kind="video", media_path=VIDEO_PATH,
            purpose="Выдать согласованное видео и персональную ссылку после навигации.",
            writer_brief="Дословный текст Сергея 07.10.2026. Кнопка «Читать прямо сейчас». Без кружка и без продолжения старой рассылки.",
        )
        session.add(item)
    elif item.body_source == LEGACY_BODY:
        # Replace only the unchanged approved placeholder, never later owner edits.
        item.body_source = BODY
        item.title = "Вход — видео и единый интенсив"
        item.media_kind = "video"
        item.media_path = VIDEO_PATH
        item.telegram_file_id = None
        item.content_version = (item.content_version or 0) + 1
        item.purpose = "Выдать согласованное видео и персональную ссылку после навигации."
        item.writer_brief = "Дословный текст Сергея 07.10.2026. Кнопка «Читать прямо сейчас»."
    if not session.scalar(select(ContentItem).where(ContentItem.code == CONTENT_CODE)):
        session.add(ContentItem(
            code=CONTENT_CODE, title="Вход — статья «Как сделать похудение проще»",
            body_source=BODY.replace(" (см. видео)", ""), source_format="telegram_html",
            editorial_status="approved", status="published",
            purpose="Текстовый анонс статьи после навигации и старого приветственного кружка.",
            writer_brief="Согласованный анонс; обычный ролик сохранён отдельно. Без ссылки на видео в заголовке.",
        ))
    if not session.scalar(select(ContentItem).where(ContentItem.code == NAVIGATION_CODE)):
        session.add(ContentItem(
            code=NAVIGATION_CODE, title="Вход — навигационный закреп", body_source=NAVIGATION_BODY,
            source_format="telegram_html", editorial_status="approved", status="published",
            purpose="Навигация перед видео; закрепить в Telegram, отключить превью.",
            writer_brief="Согласованный навигационный текст Сергея. Персональные ссылки на интенсив и Мастер-класс.",
        ))
    session.flush()

    if not session.scalar(select(ContentItem).where(ContentItem.code == REPEAT_OFFER_CODE)):
        session.add(ContentItem(
            code=REPEAT_OFFER_CODE, title="Повторный вход — приписка о Мастер-классе",
            body_source=REPEAT_OFFER_BODY, source_format="telegram_html",
            editorial_status="approved", status="published",
            purpose="Добавить приписку к ранее выданному видео, без кнопки.",
            writer_brief="Дословная приписка Сергея 07.10.2026. Только после успешной отправки видео; покупателям не отправлять.",
        ))
    session.flush()


def entry_decision(session: Session, contact: Contact) -> str:
    from app.engine import has_paid_product
    from app.start_router import MASTERCLASS_CODES
    user = session.get(CrmUser, contact.user_id) if contact.user_id else None
    stop_tag = session.scalar(select(CrmTag).where(CrmTag.code == STOP_TAG_CODE))
    if stop_tag is None:
        stop_tag = session.scalar(select(CrmTag).where(CrmTag.name == "Стоп - До покупки мастер-класса", CrmTag.status == "active"))
    visited = set()
    while stop_tag and stop_tag.merged_into_tag_id and stop_tag.id not in visited:
        visited.add(stop_tag.id)
        stop_tag = session.get(CrmTag, stop_tag.merged_into_tag_id)
    facts = {
        "blocked": contact.status in BLOCKED_STATUSES or bool(user and user.status == "blocked"),
        "stop_presale": bool(contact.user_id and session.scalar(
            select(CrmUserTag.id).join(CrmTag, CrmTag.id == CrmUserTag.tag_id).where(
                CrmUserTag.user_id == contact.user_id, CrmTag.status == "active",
                CrmTag.id == stop_tag.id,
            )
        )) if stop_tag else False,
    }
    for fact, decision in ENTRY_RULES:
        if fact == "has_masterclass":
            facts[fact] = has_paid_product(session, contact, MASTERCLASS_CODES, "masterclass")
        if facts.get(fact):
            return decision
    return "article"


def navigation_content(session: Session, platform: str) -> ContentItem | None:
    from app.content_formatting import content_is_runtime_ready
    from app.onepage_campaign import ENTRY_CODES, SKIP
    group = ENTRY_CODES["max" if platform == "max" else "tg"]
    independent = session.scalar(select(ContentItem).where(ContentItem.code == group["navigation"]))
    if independent and content_is_runtime_ready(independent) and (independent.body_source or "").strip() != SKIP:
        return independent
    return session.scalar(select(ContentItem).where(ContentItem.code == NAVIGATION_CODE))


def send_temporary_entry(session: Session, contact: Contact, sender, receipt_id: str, platform: str, public_url: str,
                         *, explicit_start: bool = False) -> dict:
    from app.content_formatting import content_is_runtime_ready, replace_template_values
    from app.engine import personalized_delivery, _has_content_tag, _assign_content_tag
    from app.intensive_access import get_or_create_intensive_access_link
    from app.first_days import active, code
    first_days = platform in ("telegram", "max") and active(session)
    item = session.scalar(select(ContentItem).where(ContentItem.code == (code("W3") if first_days else CONTENT_CODE)))
    navigation = (session.scalar(select(ContentItem).where(ContentItem.code == code("W1")))
                  if first_days else navigation_content(session, platform))
    tag = session.scalar(select(CrmTag).where(CrmTag.code == POOL_CODE, CrmTag.status == "active"))
    navigation_tag = session.scalar(select(CrmTag).where(CrmTag.code == NAVIGATION_TAG_CODE))
    visited = set()
    while navigation_tag and navigation_tag.merged_into_tag_id and navigation_tag.id not in visited:
        visited.add(navigation_tag.id)
        navigation_tag = session.get(CrmTag, navigation_tag.merged_into_tag_id)
    if not item or not navigation or item.status != "published" or not tag or not contact.user_id or not navigation_tag or navigation_tag.status != "active":
        raise RuntimeError("Temporary entry content or pool is unavailable")
    if not content_is_runtime_ready(item) or not content_is_runtime_ready(navigation):
        raise RuntimeError("Temporary entry content is not approved and ready")
    # Two messengers can contact the same CRM user concurrently.
    session.scalar(select(CrmUser).where(CrmUser.id == contact.user_id).with_for_update())
    previous_deliveries = list(session.scalars(select(TrackingEvent).where(
        TrackingEvent.user_id == contact.user_id,
        TrackingEvent.event_type == "temporary_intensive_entry",
    ).order_by(TrackingEvent.occurred_at)))
    if any((previous.metadata_json or {}).get("delivery_status") == "pending"
           for previous in previous_deliveries):
        session.commit()
        return {"ok": True, "temporary_entry": True, "delivery_pending": True}
    repeat = any(
        (previous.metadata_json or {}).get("delivery_status") == "sent"
        and (previous.metadata_json or {}).get("message_id")
        and ((previous.metadata_json or {}).get("navigation_message_id")
             or (previous.metadata_json or {}).get("video_message_id")
             or (previous.metadata_json or {}).get("article_message_id"))
        for previous in previous_deliveries
    )
    # Permission-only invitations are not explicit Starts. They suppress a
    # second welcome, but do not consume the first explicit launch.
    already_started = any(
        (previous.metadata_json or {}).get("delivery_status") == "sent"
        and (previous.metadata_json or {}).get("explicit_start", True)
        for previous in previous_deliveries
    )
    first_navigation = next((previous for previous in previous_deliveries
                             if (previous.metadata_json or {}).get("navigation_message_id")), None)
    if first_navigation and not _has_content_tag(session, contact, navigation_tag.id):
        session.add(CrmUserTag(user_id=contact.user_id, tag_id=navigation_tag.id,
                               source="temporary_navigation_history", created_at=first_navigation.occurred_at))
    repeat_offer = None
    from app.onepage_campaign import family_received, record_family
    circle = session.scalar(select(ContentItem).where(ContentItem.code == CIRCLE_CODE))
    needs_circle = not repeat and not family_received(session, contact, "entry_circle")
    if needs_circle and (not circle or not content_is_runtime_ready(circle)
                         or circle.media_kind != "video_note" or not (circle.media_path or circle.telegram_file_id)):
        raise RuntimeError("Welcome circle is not approved and ready")
    if receipt_id.startswith("permission:"):
        from app.delivery_registry import validate_body
        for content in (navigation, circle, item):
            if content:
                validate_body("channel_permission_entry", content.body_source or "")
    if repeat and not first_days:
        repeat_offer = session.scalar(select(ContentItem).where(ContentItem.code == REPEAT_OFFER_CODE))
        if not repeat_offer or repeat_offer.status != "published" or not content_is_runtime_ready(repeat_offer):
            raise RuntimeError("Repeat entry offer is not approved and ready")
    if not session.scalar(select(CrmUserTag.id).where(CrmUserTag.user_id == contact.user_id, CrmUserTag.tag_id == tag.id)):
        session.add(CrmUserTag(user_id=contact.user_id, tag_id=tag.id, source="system"))
    url, _ = get_or_create_intensive_access_link(session, user_id=contact.user_id, platform=platform, public_url=public_url)
    event = TrackingEvent(
        contact_id=contact.id, user_id=contact.user_id, telegram_user_id=contact.telegram_user_id,
        event_type="temporary_intensive_entry", deduplication_key=f"temporary_entry:{receipt_id}",
        metadata_json={"messenger": platform, "delivery_status": "pending", "tag_id": tag.id, "repeat": repeat,
                       **({"explicit_start": explicit_start} if first_days else {})},
    )
    session.add(event)
    # Keep the receipt and pool durable before sending. A lost API response must
    # not make a replayed webhook send the same invitation again.
    session.commit()
    try:
        # Keep the user lock until the one-time navigation delivery is recorded.
        session.scalar(select(CrmUser).where(CrmUser.id == contact.user_id).with_for_update())
        if not (first_days and repeat) and not _has_content_tag(session, contact, navigation_tag.id):
            from app.onepage_campaign import before_direct,record_direct
            before_direct(session,contact,navigation.code,sender)
            nav_content, nav_config = personalized_delivery(session, contact, navigation, {
                **({"post_code": "W1"} if first_days else {}),
                "buttons": [{"text": "Перейти в канал", "url": "https://t.me/Fitness_Talks"}], "link_preview": False,
            })
            navigation_id = sender.send_content(contact.chat_id, nav_content, nav_config)
            record_direct(session,contact,"entry_navigation",navigation_id,"W1" if first_days else None)
            event.metadata_json = {**event.metadata_json, "navigation_message_id": str(navigation_id)}
            _assign_content_tag(session, contact, navigation_tag.id)
            session.commit()
            if hasattr(sender, "pin_message"):
                sender.pin_message(contact.chat_id, navigation_id)
        else:
            session.commit()
        if needs_circle:
            # Recheck under the same existing CRM lock after navigation committed.
            session.scalar(select(CrmUser).where(CrmUser.id == contact.user_id).with_for_update())
            if not family_received(session, contact, "entry_circle"):
                from app.onepage_campaign import before_direct, record_direct
                before_direct(session, contact, circle.code, sender)
                circle_id = sender.send_content(contact.chat_id, circle, {"buttons": [], "link_preview": False})
                record_direct(session, contact, "entry_circle", circle_id, "W2" if first_days else None)
                record_family(session, contact, "entry_circle", circle.code, circle_id)
                event.metadata_json = {**event.metadata_json, "circle_message_id": str(circle_id)}
            session.commit()
        article_content = SimpleNamespace(
            code=item.code, title=item.title, source_format="telegram_html",
            body_source=replace_template_values(item.body_source, {"personal_intensive_url": url})
            + ("\n\n" + repeat_offer.body_source if repeat_offer else ""),
            media_kind=None, media_path=None, telegram_file_id=None,
        )
        article_content, article_config = personalized_delivery(session, contact, article_content,
            {"buttons": [] if repeat or first_days else [{"text": BUTTON_TEXT, "url": url}],
             **({"post_code": "W3"} if first_days else {}), "link_preview": False, "media_separate": True})
        from app.onepage_campaign import before_direct,record_direct
        before_direct(session,contact,item.code,sender)
        message_id = sender.send_content(contact.chat_id, article_content, article_config)
        record_direct(session,contact,"entry_article",message_id,"W3" if first_days else None)
    except Exception:
        event.metadata_json = {**event.metadata_json, "delivery_status": "uncertain"}
        session.commit()
        raise
    event.metadata_json = {**event.metadata_json, "delivery_status": "sent", "message_id": str(message_id),
                           "article_message_id": str(message_id)}
    if first_days and explicit_start and not already_started:
        from app.engine import advance_run, start_run
        # A manual Start supersedes the pending permission-only invitation.
        for pending in session.scalars(select(SequenceRun).join(
                SequenceVersion, SequenceVersion.id == SequenceRun.sequence_version_id).join(
                Sequence, Sequence.id == SequenceVersion.sequence_id).where(
                    Sequence.code == FOLLOWUP_CODE, SequenceRun.contact_id == contact.id,
                    SequenceRun.status == "active")):
            pending.status = "completed"
            pending.finished_at = datetime.now(UTC)
            pending.next_action_at = None
        session.flush()
        run = start_run(session, contact.id, "welcome_intensive")
        if run.current_step_key == "wait15" and not run.context.get("first_days"):
            run.started_at = event.occurred_at
            run.context = {**run.context, "first_days": True, "delivery_intent": "explicit_exact"}
            advance_run(session, run, sender)
    session.commit()
    return {"ok": True, "temporary_entry": True}


def seed_permission_entry(session: Session) -> SequenceVersion:
    """Executable follow-up graph referencing the existing canonical entry group."""
    from app.models import SequenceStep, SequenceEdge
    sequence = session.scalar(select(Sequence).where(Sequence.code == FOLLOWUP_CODE))
    if not sequence:
        sequence = Sequence(code=FOLLOWUP_CODE, name="Вход после разрешения писать", status="published",
                            description="10 минут ожидания; та же входная группа, без дальнейшей рассылки.")
        session.add(sequence)
        session.flush()
    version = session.scalar(select(SequenceVersion).where(
        SequenceVersion.sequence_id == sequence.id, SequenceVersion.status == "published"))
    if version:
        return version
    version = SequenceVersion(sequence_id=sequence.id, version_no=1, status="published", published_at=datetime.now(UTC))
    session.add(version)
    session.flush()
    for position, key, kind, label, delay, config in (
        (1, "wait", "DELAY", "Подождать 10 минут после разрешения", 600, {"anchor_step": "run_started_at"}),
        (2, "entry", "ENTRY_GROUP", "Проверить ручной вход, stop и покупку; выдать общую группу", None, {}),
        (3, "done", "STOP", "Дальнейшая рассылка выключена", None, {}),
    ):
        session.add(SequenceStep(sequence_version_id=version.id, position=position, step_key=key,
            kind=kind, label=label, delay_seconds=delay, configuration=config))
    for source, target in (("wait", "entry"), ("entry", "done")):
        session.add(SequenceEdge(sequence_version_id=version.id, from_step_key=source,
            to_step_key=target, branch_key="default", label="Далее", condition={}))
    session.flush()
    return version


def schedule_permission_entry(
    session: Session, contact: Contact, receipt_id: str, *, time_scale: float = 1.0
) -> SequenceRun | None:
    if not contact.user_id:
        return None
    session.scalar(select(CrmUser).where(CrmUser.id == contact.user_id).with_for_update())
    if entry_decision(session, contact) != "article":
        return None
    # Existing requests/deliveries include uncertain sends: never retry a whole group blindly.
    if session.scalar(select(TrackingEvent.id).where(TrackingEvent.user_id == contact.user_id,
            TrackingEvent.event_type == "temporary_intensive_entry").limit(1)):
        return None
    version = seed_permission_entry(session)
    existing = session.scalar(select(SequenceRun).where(SequenceRun.contact_id == contact.id,
        SequenceRun.sequence_version_id == version.id).limit(1))
    if existing:
        return existing
    now = datetime.now(UTC)
    run = SequenceRun(contact_id=contact.id, sequence_version_id=version.id,
        current_step_key="wait", status="active", started_at=now, next_action_at=now, time_scale=time_scale,
        context={"delivery_intent": "explicit_exact", "permission_receipt": receipt_id,
                 "permission_granted_at": now.isoformat()})
    session.add(run)
    session.flush()
    return run


def deliver_permission_entry(session: Session, run: SequenceRun, contact: Contact, sender) -> dict:
    from app.config import get_settings
    session.scalar(select(CrmUser).where(CrmUser.id == contact.user_id).with_for_update())
    previous = session.scalar(select(TrackingEvent.id).where(TrackingEvent.user_id == contact.user_id,
        TrackingEvent.event_type == "temporary_intensive_entry").limit(1))
    if previous or entry_decision(session, contact) != "article":
        return {"skipped": "manual_entry_or_excluded"}
    return send_temporary_entry(session, contact, sender, "permission:" + run.id, "telegram",
                                get_settings().intensive_public_url)
