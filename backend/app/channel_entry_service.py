"""Channel entry settings in the existing link catalog and document versions."""
from __future__ import annotations

import hashlib
import re
import json
import secrets
import string
import uuid
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.managed_documents import active_document, document_hash, publish_document
from app.models import ManagedDocumentVersion, MessengerAccount, TelegramTrackingEvent, TelegramTrackingLink, TelegramTrackingLinkAlias, TelegramTrackingSession

DOCUMENT_TYPE = "channel-entry-link"
PERMISSION_TYPE = "channel-entry-platform"
POST_TYPE = "channel-entry-post"
THREADS_PROFILE_ALIAS = "th01"
MAX_DESTINATION = "https://max.ru/id230409966750_biz"
MAX_DESTINATION_PATH = re.compile(r"(?:id230409966750_biz(?:/[A-Za-z0-9_-]{1,128})?|c/-[0-9]{1,20}/[A-Za-z0-9_-]{1,128})")
PermissionMode = Literal["ask", "skip", "ab"]
EntryTarget = Literal["channel", "bot", "article"]
DEFAULT_DESTINATION = "https://t.me/Fitness_Talks/260"
SOURCES = {"site": "website", "ig": "instagram", "yt": "youtube", "th": "threads",
           "pk": "pikabu", "dz": "dzen", "vk": "vk", "tt": "tiktok", "ya": "yandex"}
PROFILE_CODES = frozenset(SOURCES) - {"site", "ya"}
PLATFORMS = {"website": "Сайт", "instagram": "Instagram", "youtube": "YouTube",
             "threads": "Threads", "pikabu": "Пикабу", "dzen": "Дзен",
             "vk": "ВКонтакте", "tiktok": "TikTok", "yandex": "Яндекс.Директ", "other": "Другое"}


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=255)
    platform: str
    placement: str = Field(default="Профиль", min_length=1, max_length=255)
    destination: str = Field(default=DEFAULT_DESTINATION, max_length=2048)
    post_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,100}$")
    request_write_access: bool = False
    permission_mode: PermissionMode | None = None
    max_destination: str = Field(default=MAX_DESTINATION, max_length=2048)
    telegram_target: EntryTarget = "channel"
    max_target: EntryTarget = "channel"

    @field_validator("name", "placement")
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Введите название")
        return value

    @field_validator("platform")
    @classmethod
    def platform_known(cls, value):
        if value not in PLATFORMS:
            raise ValueError("Выберите площадку")
        return value

    @field_validator("destination")
    @classmethod
    def own_channel(cls, value):
        value = value.strip()
        parsed = urlsplit(value)
        parts = parsed.path.strip("/").split("/")
        if (parsed.scheme != "https" or parsed.netloc != "t.me" or parsed.query or parsed.fragment
                or parts[0].casefold() != "fitness_talks" or len(parts) != 2 or not re.fullmatch(r"[1-9][0-9]*", parts[1])):
            raise ValueError("Нужна ссылка на пост канала https://t.me/Fitness_Talks/номер")
        return "https://t.me/Fitness_Talks/" + parts[1]

    @field_validator("max_destination")
    @classmethod
    def own_max_channel(cls, value):
        parsed = urlsplit(value.strip())
        path = parsed.path.strip("/")
        if (parsed.scheme != "https" or parsed.netloc != "max.ru" or parsed.query or parsed.fragment
                or not MAX_DESTINATION_PATH.fullmatch(path)):
            raise ValueError("Укажите ссылку на ваш канал в MAX или скопированную ссылку на пост")
        return "https://max.ru/" + path


class LinkUpdateIn(LinkIn):
    expected_version: int = Field(ge=1)


def platform_permission(db: Session, platform: str) -> dict:
    doc = active_document(db, PERMISSION_TYPE, platform)
    return {"mode": doc.payload["mode"] if doc else "skip", "version": doc.version_no if doc else 0}


def set_platform_permission(db: Session, platform: str, mode: PermissionMode, version: int, admin: str) -> dict:
    if platform not in PLATFORMS:
        raise HTTPException(422, "Неизвестная площадка")
    if version == 0:
        payload = {"mode": mode}
        db.add(ManagedDocumentVersion(document_type=PERMISSION_TYPE, document_key=platform,
            schema_version=1, version_no=1, payload=payload, content_hash=document_hash(payload),
            created_by=admin, is_active=True))
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "Настройки площадки уже изменены") from exc
        return platform_permission(db, platform)
    publish_document(db, document_type=PERMISSION_TYPE, document_key=platform, schema_version=1,
                     payload={"mode": mode}, expected_version=version, admin=admin)
    return platform_permission(db, platform)


def effective_mode(db: Session, settings: LinkIn) -> PermissionMode:
    permission = platform_permission(db, settings.platform)
    if permission["version"]:
        return permission["mode"]
    return settings.permission_mode or ("ask" if settings.request_write_access else "skip")


def ensure_threads_profile_alias(db: Session, link: TelegramTrackingLink) -> None:
    if link.token != "th" or db.scalar(select(TelegramTrackingLinkAlias.id).where(
            TelegramTrackingLinkAlias.token == THREADS_PROFILE_ALIAS)):
        return
    if db.scalar(select(TelegramTrackingLink.id).where(TelegramTrackingLink.token == THREADS_PROFILE_ALIAS)):
        return
    db.add(TelegramTrackingLinkAlias(tracking_link_id=link.id, token=THREADS_PROFILE_ALIAS,
                                     alias_kind="channel_entry", created_by="system-seed"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if not db.scalar(select(TelegramTrackingLinkAlias.id).where(
                TelegramTrackingLinkAlias.token == THREADS_PROFILE_ALIAS)):
            raise


def link_payload(db: Session, link: TelegramTrackingLink, username: str) -> dict:
    doc = active_document(db, DOCUMENT_TYPE, link.id)
    if not doc:
        raise HTTPException(404, "Настройки ссылки не найдены")
    settings = LinkIn.model_validate(doc.payload)
    mode = effective_mode(db, settings)
    short_code = link.token
    if link.token == "th" and db.scalar(select(TelegramTrackingLinkAlias.id).where(
            TelegramTrackingLinkAlias.token == THREADS_PROFILE_ALIAS,
            TelegramTrackingLinkAlias.tracking_link_id == link.id,
            TelegramTrackingLinkAlias.status == "active")):
        short_code = THREADS_PROFILE_ALIAS
    return {"id": link.id, "code": link.token, "version": doc.version_no,
            **settings.model_dump(), "permission_mode": mode, "request_write_access": mode != "skip",
            "is_profile": link.token in PROFILE_CODES,
            "short_url": f"https://edabalans.ru/r/{short_code}",
            "max_url": f"https://max.ru/{get_settings().max_bot_username.lstrip('@')}?startapp={link.token}",
            "url": f"https://t.me/{username.lstrip('@')}/channel?startapp={link.token}"}


def create_link(db: Session, body: LinkIn, admin: str, *, code: str | None = None) -> TelegramTrackingLink:
    post_key = f"{body.platform}:{body.post_id}" if body.post_id else None
    if post_key:
        saved = active_document(db, POST_TYPE, post_key)
        if saved:
            existing = db.get(TelegramTrackingLink, saved.payload["link_id"])
            if not existing or not existing.is_active:
                raise HTTPException(409, "Ссылка поста в архиве")
            return existing
    if code is None:
        for _ in range(12):
            candidate = ''.join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
            if candidate != THREADS_PROFILE_ALIAS and not db.scalar(
                    select(TelegramTrackingLinkAlias.id).where(TelegramTrackingLinkAlias.token == candidate)):
                code = candidate
                break
        if not code:
            raise HTTPException(409, "Не удалось подобрать свободный код")
    if (db.scalar(select(TelegramTrackingLink.id).where(TelegramTrackingLink.token == code))
            or db.scalar(select(TelegramTrackingLinkAlias.id).where(TelegramTrackingLinkAlias.token == code))):
        raise HTTPException(409, "Код ссылки уже занят")
    row = TelegramTrackingLink(id=str(uuid.uuid4()), token=code, name=body.name, platform=body.platform,
                               placement=body.placement, target_kind="channel_entry", status="active", created_by=admin)
    db.add(row)
    db.add(TelegramTrackingLinkAlias(tracking_link_id=row.id, token=code, alias_kind="channel_entry", created_by=admin))
    if post_key:
        mapping = {"link_id": row.id}
        db.add(ManagedDocumentVersion(document_type=POST_TYPE, document_key=post_key,
            schema_version=1, version_no=1, payload=mapping, content_hash=document_hash(mapping),
            created_by=admin, is_active=True))
    payload = body.model_dump()
    db.add(ManagedDocumentVersion(document_type=DOCUMENT_TYPE, document_key=row.id,
        schema_version=1, version_no=1, payload=payload, content_hash=document_hash(payload),
        created_by=admin, is_active=True))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if post_key:
            saved = active_document(db, POST_TYPE, post_key)
            if saved:
                return db.get(TelegramTrackingLink, saved.payload["link_id"])
        raise HTTPException(409, "Ссылка уже создана, обновите список") from exc
    return row


def update_link(db: Session, link_id: str, body: LinkUpdateIn, admin: str) -> TelegramTrackingLink:
    row = db.scalar(select(TelegramTrackingLink).where(TelegramTrackingLink.id == link_id,
        TelegramTrackingLink.target_kind == "channel_entry").with_for_update())
    if not row:
        raise HTTPException(404, "Ссылка не найдена")
    current = active_document(db, DOCUMENT_TYPE, row.id)
    post_id = current.payload.get("post_id")
    if post_id and (body.platform != row.platform or body.post_id not in (None, post_id)):
        raise HTTPException(409, "Нельзя менять идентификатор поста или площадку")
    payload = body.model_dump(exclude={"expected_version"})
    # Hidden fields and older clients omit addresses or modes. Retain the saved pair.
    for key in ("telegram_target", "max_target", "destination", "max_destination"):
        if key not in body.model_fields_set and key in current.payload:
            payload[key] = current.payload[key]
    payload["post_id"] = post_id
    publish_document(db, document_type=DOCUMENT_TYPE, document_key=row.id, schema_version=1,
        payload=payload, expected_version=body.expected_version, admin=admin, commit=False)
    row.name, row.platform, row.placement = body.name, body.platform, body.placement
    db.commit()
    return row


def resolve_entry(db: Session, code: str) -> tuple[TelegramTrackingLink | None, dict]:
    journey = db.scalar(select(TelegramTrackingSession).where(
        TelegramTrackingSession.start_token_hash == hashlib.sha256(code.encode()).hexdigest()).with_for_update()) if code.startswith("U") else None
    if journey is not None:
        expiry = journey.expires_at.replace(tzinfo=timezone.utc) if journey.expires_at.tzinfo is None else journey.expires_at
        if expiry <= datetime.now(timezone.utc) or journey.consumed_at is not None:
            journey = None
    query = select(TelegramTrackingLink).where(TelegramTrackingLink.target_kind == "channel_entry",
        TelegramTrackingLink.status == "active", TelegramTrackingLink.is_active.is_(True))
    if journey:
        row = db.scalar(query.where(TelegramTrackingLink.id == journey.tracking_link_id))
    else:
        row = db.scalar(query.where(TelegramTrackingLink.token == code))
        if row is None:
            row = db.scalar(query.join(TelegramTrackingLinkAlias).where(
                TelegramTrackingLinkAlias.token == code, TelegramTrackingLinkAlias.alias_kind == "channel_entry",
                TelegramTrackingLinkAlias.status == "active"))
    if row is None and code in SOURCES:
        try:
            row = create_link(db, LinkIn(name=PLATFORMS[SOURCES[code]], platform=SOURCES[code]),
                              "system-seed", code=code)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            row = db.scalar(select(TelegramTrackingLink).where(TelegramTrackingLink.token == code,
                TelegramTrackingLink.target_kind == "channel_entry", TelegramTrackingLink.status == "active",
                TelegramTrackingLink.is_active.is_(True)))
    doc = active_document(db, DOCUMENT_TYPE, row.id) if row else None
    if not row or not doc:
        return None, {"destination": DEFAULT_DESTINATION, "max_destination": MAX_DESTINATION, "request_write_access": False}
    # Validate saved settings at the public boundary too; a corrupted document is not a redirect.
    settings = LinkIn.model_validate(doc.payload)
    payload = settings.model_dump()
    payload["permission_mode"] = effective_mode(db, settings)
    payload["request_write_access"] = payload["permission_mode"] != "skip"
    payload["configuration_version"] = doc.version_no
    if journey:
        prepared = db.scalar(select(TelegramTrackingEvent).where(
            TelegramTrackingEvent.deduplication_key == f"link_prepared:{journey.id}"))
        alias = db.get(TelegramTrackingLinkAlias, journey.alias_id)
        payload["entry_code"] = alias.token if alias else row.token
        payload["journey_id"] = journey.id
        payload["raw_query"] = dict(journey.raw_query or {})
        payload["session_tag_ids"] = list(journey.resolved_tag_ids or [])
        payload["journey_context"] = dict(prepared.metadata_json or {}) if prepared else {}
    return row, payload


def entry_identity(db: Session, telegram_id: str, messenger: str = "telegram"):
    return db.scalar(select(MessengerAccount).where(MessengerAccount.platform == messenger,
                                                   MessengerAccount.platform_user_id == telegram_id))


def known_bot_contact(db: Session, telegram_id: str, username: str, messenger: str = "telegram") -> bool:
    if inspect(db.connection()).has_table("tg_contacts"):
        return db.scalar(text("SELECT 1 FROM tg_contacts c JOIN tg_bot_instances b ON b.id=c.bot_instance_id "
            "WHERE c.telegram_user_id=:uid AND lower(b.username)=lower(:bot) LIMIT 1"),
            {"uid": telegram_id, "bot": username.lstrip("@")}) is not None
    return db.scalar(select(TelegramTrackingEvent.id).where(TelegramTrackingEvent.telegram_user_id == telegram_id,
        (TelegramTrackingEvent.event_type.like("start_%") | (TelegramTrackingEvent.event_type == "channel_write_allowed"))).limit(1)) is not None


def _entry_destination(config: dict, messenger: str, username: str, code: str) -> str:
    target = config.get(f"{messenger}_target", "channel")
    if target == "bot":
        # Existing invitation to the article. Its Start handler retains the signed entry.
        host = "max.ru" if messenger == "max" else "t.me"
        return f"https://{host}/{username.lstrip('@')}?start=BEF88"
    if target == "article":
        source = "max" if messenger == "max" else "tg"
        return (f"/intensive?from={source}&utm_source={config['platform']}"
                f"&utm_medium=miniapp&utm_content={code}")
    return config["max_destination"] if messenger == "max" else config["destination"]


def record_observation(db: Session, *, init_data: str, telegram_id: str, kind: str,
                       granted: bool | None = None, username: str = "Fitness_Talks_bot", messenger: str = "telegram") -> dict:
    code = dict(parse_qsl(init_data)).get("start_param", "")
    original_code = code
    if code in {"t", "n"}:
        code = "th"
    visit = hashlib.sha256(((messenger + ":") if messenger != "telegram" else "").encode() + init_data.encode()).hexdigest()
    dedup = f"channel-entry:{visit}:{kind}"
    opening = db.scalar(select(TelegramTrackingEvent).where(
        TelegramTrackingEvent.deduplication_key == f"channel-entry:{visit}:channel_entry_open"))
    if kind != "channel_entry_open" and opening is None:
        raise HTTPException(409, "Сначала откройте приложение")
    if opening is not None:
        snapshot = opening.metadata_json
        config = {"destination": snapshot["destination"], "request_write_access": snapshot["request_write_access"],
                  "platform": snapshot.get("source"), "placement": snapshot.get("placement"),
                  **{key: snapshot[key] for key in ("journey_id", "raw_query", "journey_context", "session_tag_ids", "configuration_version",
                                             "permission_mode", "permission_variant") if key in snapshot}}
        row = db.get(TelegramTrackingLink, opening.tracking_link_id) if opening.tracking_link_id else None
    else:
        row, config = resolve_entry(db, code)
        mode = config.get("permission_mode") or ("ask" if config["request_write_access"] else "skip")
        variant = mode
        config["destination"] = _entry_destination(config, messenger, username, row.token if row else "")
        if messenger == "max" or config.get("telegram_target", "channel") != "channel":
            variant = "not_applicable"
        elif mode == "ab":
            bucket = hashlib.sha256(f"{row.id}:{telegram_id}".encode()).digest()[0]
            variant = "ask" if bucket < 128 else "skip"
        config.update(permission_mode=mode, permission_variant=variant, request_write_access=variant == "ask")
        if config.get("journey_id"):
            db.get(TelegramTrackingSession, config["journey_id"]).consumed_at = datetime.now(timezone.utc)
    account = entry_identity(db, telegram_id, messenger)
    current = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.deduplication_key == dedup))
    if current:
        meta = current.metadata_json
        return {"destination": meta["destination"], "source": meta.get("source"), "request_write_access": meta["request_write_access"]}
    if not current:
        metadata = {"messenger": messenger, "visit": visit, "code": row.token if row else (code if code in {"preview", "writepreview"} else None), "source": config.get("platform"),
                    "entry_code": (opening.metadata_json.get("entry_code") if opening else config.get("entry_code", original_code))
                    if row else None,
                    "placement": config.get("placement"), "destination": config["destination"],
                    "request_write_access": config["request_write_access"],
                    "known_contact": known_bot_contact(db, telegram_id, username, messenger),
                    "already_allowed": json.loads(dict(parse_qsl(init_data)).get("user", "{}")).get("allows_write_to_pm")}
        for key in ("journey_id", "raw_query", "journey_context", "session_tag_ids", "configuration_version",
                    "permission_mode", "permission_variant"):
            if key in config:
                metadata[key] = config[key]
        if kind == "channel_permission_result":
            metadata["client_granted"] = granted
        db.add(TelegramTrackingEvent(tracking_link_id=row.id if row else None,
            user_id=account.user_id if account else None, telegram_user_id=telegram_id,
            event_type=kind, deduplication_key=dedup, metadata_json=metadata))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            saved = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.deduplication_key == dedup))
            if saved is None:
                raise
            meta = saved.metadata_json
            return {"destination": meta["destination"], "source": meta.get("source"), "request_write_access": meta["request_write_access"]}
    return {"destination": config["destination"], "source": config.get("platform"),
            "request_write_access": config["request_write_access"]}
