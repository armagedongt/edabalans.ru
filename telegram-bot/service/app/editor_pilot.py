"""Isolated editor for one test message and its two messenger variants."""
from __future__ import annotations

import re
from collections import Counter
from hashlib import sha256
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from secrets import token_hex
from time import time
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import HTTPException
from sqlalchemy import BigInteger, ForeignKey, JSON, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app import editor_media
from app.content_formatting import telegram_html_links, validate_telegram_html
from app.database import Base
from app.max import MaxClient
from app.models import ContentItem, Sequence, SequenceStep, SequenceVersion
from app.telegram import TelegramError

PUBLIC_CHANNEL = "fitness_talks"
FUNNEL_CHANNELS = frozenset({"-1005989974968", "-1005781930531"})
DEFAULT_CHAIN = "pilot"
DEFAULT_CHAIN_NAME = "Тестовая воронка"
DEFAULT_STEP_NAMES = {1: "Старт", 2: "Продолжение"}


class PilotPost(Base):
    __tablename__ = "tg_editor_pilot_posts"

    channel_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source: Mapped[dict] = mapped_column(JSON, nullable=False)


class _Revision:
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    name: Mapped[str | None] = mapped_column(String(80))
    active: Mapped[dict | None] = mapped_column(JSON)
    previous: Mapped[dict | None] = mapped_column(JSON)


class PilotPublication(_Revision, Base):
    __tablename__ = "tg_editor_pilot_publication"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)


class PilotChain(Base):
    __tablename__ = "tg_editor_pilot_chains"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)


class PilotChainStep(_Revision, Base):
    __tablename__ = "tg_editor_pilot_chain_steps"
    chain_code: Mapped[str] = mapped_column(ForeignKey("tg_editor_pilot_chains.code"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)


def chain_rows(session: Session) -> list[dict]:
    saved = session.scalars(select(PilotChain).order_by(PilotChain.name, PilotChain.code)).all()
    default = next((item.name for item in saved if item.code == DEFAULT_CHAIN), DEFAULT_CHAIN_NAME)
    return [{"code": DEFAULT_CHAIN, "name": default}] + [
        {"code": item.code, "name": item.name} for item in saved if item.code != DEFAULT_CHAIN
    ]


def _chain(session: Session, code: str, *, lock: bool = False) -> PilotChain | None:
    chain = session.get(PilotChain, code, with_for_update=lock)
    if chain is None and code != DEFAULT_CHAIN:
        raise HTTPException(404, "Цепочка не найдена.")
    return chain


def _label(name: str, entity: str) -> str:
    name = name.strip()
    if not name or len(name) > 80:
        raise HTTPException(422, f"Введите название {entity} от 1 до 80 символов.")
    return name


def save_chain(session: Session, name: str, code: str | None = None) -> dict:
    name = _label(name, "цепочки")
    if code is None:
        chain = PilotChain(code=token_hex(8), name=name)
        session.add(chain)
    else:
        chain = _chain(session, code, lock=True)
        if chain is None:
            chain = PilotChain(code=DEFAULT_CHAIN, name=name)
            session.add(chain)
        chain.name = name
        for platform in ("telegram", "max"):
            seq = session.scalar(select(Sequence).where(Sequence.code == _sequence_code(code, platform)))
            if seq is not None and (code == DEFAULT_CHAIN or seq.status == "draft"):
                seq.name = f"{name} · {platform}"
    session.commit()
    return {"code": chain.code, "name": chain.name}


def _step_states(session: Session, code: str) -> dict[int, _Revision | None]:
    if code == DEFAULT_CHAIN:
        states = dict.fromkeys(DEFAULT_STEP_NAMES)
        states.update({item.id: item for item in session.scalars(select(PilotPublication))})
        return states
    return {item.position: item for item in session.scalars(select(PilotChainStep).where(PilotChainStep.chain_code == code))}


def _step_label(position: int, code: str, state: _Revision | None) -> str:
    return (state.name if state else None) or (
        DEFAULT_STEP_NAMES.get(position) if code == DEFAULT_CHAIN else None
    ) or f"Пост {position}"


def _step_summary(position: int, name: str, state: _Revision | None) -> dict:
    saved = state.active if state else None
    body = (saved or {}).get("variants", {}).get("telegram", "")
    text = " ".join(unescape(re.sub(r"<[^>]*>", "", body)).split())
    excerpt = text[:140].rstrip() + ("…" if len(text) > 140 else "")
    return {"position": position, "name": name, "ready": bool(saved), "excerpt": excerpt}


def chain_state(session: Session, code: str, position: int) -> dict:
    _chain(session, code)
    states = _step_states(session, code)
    if position and position not in states:
        raise HTTPException(404, "Пост не найден в этой цепочке.")
    state = states.get(position)
    names = {number: _step_label(number, code, item) for number, item in sorted(states.items())}
    return {
        "revision": state.revision if state else 0, "active": state.active if state else None,
        "can_rollback": bool(state and state.previous), "can_append": code != DEFAULT_CHAIN,
        "names": names, "chains": chain_rows(session),
        "steps": [_step_summary(number, name, states[number]) for number, name in names.items()],
    }


def receive(session: Session, update: dict, channel_id: str, *, trusted: bool) -> dict | None:
    """Consume matching editorial updates before the cross-messenger bridge."""
    post = update.get("edited_channel_post") or update.get("channel_post")
    if not channel_id or not post:
        return None
    actual_channel = str((post.get("chat") or {}).get("id"))
    if actual_channel != channel_id and actual_channel not in FUNNEL_CHANNELS:
        return None
    channel_id = actual_channel
    if not trusted:
        return {"ok": True, "editor": "unauthenticated"}
    message_id, revision = post.get("message_id"), update.get("update_id")
    if type(message_id) is not int or type(revision) is not int:
        return {"ok": True, "editor": "ignored"}
    record = session.get(PilotPost, (channel_id, message_id), with_for_update=True)
    if record and record.revision >= revision:
        return {"ok": True, "editor": "duplicate"}
    if record is None:
        record = PilotPost(channel_id=channel_id, message_id=message_id)
        session.add(record)
    record.revision = revision
    record.source = {**post, "_editor_received_at": time()}
    session.commit()
    return {"ok": True, "editor": "received"}


def parse_link(link: str) -> tuple[str, int]:
    match = re.fullmatch(
        r"(?:https://)?(?:t\.me|telegram\.me)/(?:s/)?(?P<chat>c/[0-9]+|[a-z][a-z0-9_]*)/"
        r"(?P<post>[1-9][0-9]{0,17})/?(?:\?[^ #]*)?", link.strip(), re.IGNORECASE,
    )
    if match is None:
        raise HTTPException(422, "Вставьте ссылку на конкретный пост Telegram.")
    return match["chat"].lower(), int(match["post"])


def saved_post(session: Session, channel_id: str, message_id: int | None) -> dict:
    """Return the latest received version, without running preview or delivery."""
    if channel_id not in FUNNEL_CHANNELS:
        raise HTTPException(404, "Канал не подключён к чтению воронок.")
    query = select(PilotPost).where(PilotPost.channel_id == channel_id)
    if message_id is not None:
        query = query.where(PilotPost.message_id == message_id)
    post = session.scalar(query.order_by(PilotPost.message_id.desc()).limit(1))
    if post is None:
        raise HTTPException(404, "Нет сохранённого события для этого поста.")
    return {"channel_id": post.channel_id, "message_id": post.message_id,
            "revision": post.revision, "source": post.source}


def recent_posts(session: Session, channel_id: str) -> list[dict]:
    limit = 30
    rows = session.scalars(select(PilotPost).where(PilotPost.channel_id == channel_id)
                           .order_by(PilotPost.message_id.desc()).limit(limit * editor_media.MAX_FILES))
    groups: dict[tuple[str, str | int], list[PilotPost]] = {}
    for row in rows:
        album_id = row.source.get("media_group_id")
        key = ("album", album_id) if album_id else ("post", row.message_id)
        groups.setdefault(key, []).append(row)

    posts = []
    for (kind, _), members in list(groups.items())[:limit]:
        first = members[-1]
        captions = (str(member.source.get("caption") or member.source.get("text") or "").strip()
                    for member in reversed(members))
        fallback = {"video": "Видео", "photo": "Фото"}
        label = "Альбом" if kind == "album" else next(
            (name for media_type, name in fallback.items() if first.source.get(media_type)), "Вложение",
        )
        title = next((caption for caption in captions if caption), label)
        posts.append({
            "message_id": first.message_id,
            "url": f"https://t.me/c/{channel_id[4:]}/{first.message_id}",
            "text": title.splitlines()[0][:90],
        })
    return posts


def find_post_by_link(session: Session, link: str, channel_id: str,
                      read_public: Callable[[int], PilotPost]) -> PilotPost:
    chat, message_id = parse_link(link)
    if chat == PUBLIC_CHANNEL:
        return read_public(message_id)
    if not channel_id:
        raise HTTPException(422, "Для этого пилота подключён только основной канал @Fitness_Talks.")
    if chat.startswith("c/") and channel_id != "-100" + chat[2:]:
        raise HTTPException(422, "Это ссылка на другой канал. Нужен пост из редакционного канала.")
    post = session.get(PilotPost, (channel_id, message_id))
    if post is None:
        raise HTTPException(404, "Бот ещё не получил этот пост. Опубликуйте или обновите его в редакционном канале.")
    if not chat.startswith("c/") and chat != str(post.source.get("chat", {}).get("username") or "").lower():
        raise HTTPException(422, "Это ссылка на другой канал. Нужен пост из редакционного канала.")
    return post


class _PublicPostWidget(HTMLParser):
    _void = {"br", "img", "area", "embed", "hr", "input", "source", "wbr", "meta", "link"}
    _formatting = {"b", "strong", "i", "em", "u", "s", "del", "code", "pre", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self.post = ""
        self.has_media = False
        self.media_types: list[str] = []
        self.has_other_media = False
        self.has_album = False
        self.has_buttons = False
        self.has_unreadable_link = False
        self.parts: list[str] = []
        self.text_stack: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = set((values.get("class") or "").split())
        if "tgme_widget_message" in classes:
            self.post = (values.get("data-post") or "").lower()
        if "tgme_widget_message_photo_wrap" in classes:
            self.media_types.append("photo")
        if "tgme_widget_message_video_player" in classes:
            self.media_types.append("video")
        if classes & {"tgme_widget_message_document_wrap", "tgme_widget_message_voice",
                      "tgme_widget_message_poll", "tgme_widget_message_sticker_wrap",
                      "tgme_widget_message_audio", "tgme_widget_message_location_wrap",
                      "tgme_widget_message_roundvideo_player", "tgme_widget_message_dice"}:
            self.has_other_media = True
        if "tgme_widget_message_grouped_wrap" in classes:
            self.has_album = True
        if self.media_types or self.has_other_media or self.has_album:
            self.has_media = True
        if classes & {"tgme_widget_message_inline_keyboard", "tgme_widget_message_inline_button"}:
            self.has_buttons = True
        if not self.text_stack:
            if "js-message_text" in classes:
                self.text_stack.append((tag, ""))
            return
        if tag in self._void:
            if tag == "br":
                self.parts.append("\n")
            return
        output_tag = tag if tag in self._formatting else ""
        if tag == "a":
            href = values.get("href") or ""
            if href.startswith("/"):
                href = urljoin("https://t.me", href)
            try:
                parsed = urlsplit(href)
                if parsed.scheme in {"http", "https"} and parsed.hostname:
                    self.parts.append(f'<a href="{escape(href, quote=True)}">')
                    output_tag = tag
            except ValueError:
                pass
            if not output_tag:
                self.has_unreadable_link = True
        elif output_tag:
            self.parts.append(f"<{output_tag}>")
        self.text_stack.append((tag, output_tag))

    def handle_endtag(self, tag: str) -> None:
        if self.text_stack and self.text_stack[-1][0] == tag:
            _, output_tag = self.text_stack.pop()
            if output_tag:
                self.parts.append(f"</{output_tag}>")

    def handle_data(self, data: str) -> None:
        if self.text_stack and self.text_stack[-1][0] not in {"script", "style"}:
            self.parts.append(escape(data, quote=False))


def read_public_post(message_id: int) -> PilotPost:
    handle = f"{PUBLIC_CHANNEL}/{message_id}"
    widget = _PublicPostWidget()
    try:
        # Form a fixed Telegram URL. Input supplies only the numeric post ID.
        with httpx.stream("GET", f"https://t.me/{handle}", params={"embed": "1", "mode": "tme"},
                          timeout=8, follow_redirects=False) as response:
            if response.status_code == 404:
                raise HTTPException(404, "Telegram не показывает этот пост. Проверьте ссылку.")
            response.raise_for_status()
            size = 0
            for chunk in response.iter_text():
                size += len(chunk)
                if size > 1_000_000:
                    raise HTTPException(502, "Telegram вернул слишком большой предпросмотр.")
                widget.feed(chunk)
            widget.close()
    except httpx.HTTPError:
        raise HTTPException(502, "Не удалось получить публичный пост из Telegram. Попробуйте ещё раз.") from None
    if widget.post != handle:
        raise HTTPException(404, "Telegram не показывает этот пост. Проверьте ссылку.")
    html = "".join(widget.parts).strip()
    signature = sha256(repr((html, widget.has_media, widget.media_types, widget.has_other_media, widget.has_album,
                             widget.has_buttons, widget.has_unreadable_link)).encode()).digest()[:6]
    return PilotPost(channel_id=PUBLIC_CHANNEL, message_id=message_id, revision=int.from_bytes(signature),
                     source={"public_html": html, "public_has_media": widget.has_media, "reply_markup": widget.has_buttons,
                             "public_media_types": widget.media_types, "public_other_media": widget.has_other_media,
                             "public_album": widget.has_album,
                             "unreadable_link": widget.has_unreadable_link})


def _html(post: dict, *, allow_empty: bool = False) -> str:
    content = post.get("text") or post.get("caption") or ""
    if "public_html" in post:
        if not post["public_html"] and not allow_empty:
            raise ValueError("Telegram не показывает текст этого поста в публичном предпросмотре.")
        validate_telegram_html(post["public_html"])
        return post["public_html"]
    if not content:
        if allow_empty:
            return ""
        raise ValueError("Добавьте текст к посту.")
    spans = post.get("entities") or post.get("caption_entities") or []
    tags = {"bold": "b", "italic": "i", "underline": "u", "strikethrough": "s", "code": "code", "pre": "pre", "blockquote": "blockquote"}
    raw = content.encode("utf-16-le")
    boundaries = {0, len(raw)}
    decorations = []
    for span in spans:
        kind = span.get("type")
        start = span["offset"] * 2
        end = start + span["length"] * 2
        if not 0 <= start < end <= len(raw):
            raise ValueError("Получены неверные границы форматирования Telegram.")
        if kind in {"url", "text_link", "mention"}:
            value = raw[start:end].decode("utf-16-le")
            if kind == "mention":
                if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}", value):
                    raise ValueError("Не удалось прочитать упоминание Telegram.")
                url = "https://t.me/" + value[1:]
            elif kind == "url":
                url = value if ":" in value.split("/", 1)[0] else "https://" + value
            else:
                url = span.get("url")
            if not isinstance(url, str) or urlsplit(url).scheme not in {"https", "http"} or not urlsplit(url).netloc:
                raise ValueError("Используйте обычную ссылку HTTP или HTTPS.")
            opening, closing = f'<a href="{escape(url, quote=True)}">', "</a>"
        elif kind in tags:
            tag = tags[kind]
            opening, closing = f"<{tag}>", f"</{tag}>"
        else:
            raise ValueError(f"Формат Telegram «{kind}» ещё не поддерживается.")
        boundaries.update((start, end))
        decorations.append((start, end, opening, closing))
    chunks = []
    offsets = sorted(boundaries)
    for start, end in zip(offsets, offsets[1:]):
        active = sorted(item for item in decorations if item[0] <= start and end <= item[1])
        chunks.extend(item[2] for item in active)
        chunks.append(escape(raw[start:end].decode("utf-16-le"), quote=False))
        chunks.extend(item[3] for item in reversed(active))
    result = "".join(chunks)
    validate_telegram_html(result)
    return result


def _source_parts(session: Session, record: PilotPost) -> tuple[list[PilotPost], int]:
    group_id = record.source.get("media_group_id")
    if not group_id:
        return [record], record.revision
    members = list(session.scalars(select(PilotPost).where(
        PilotPost.channel_id == record.channel_id,
        PilotPost.source["media_group_id"].as_string() == group_id,
    ).order_by(PilotPost.message_id)))
    signature = sha256(repr([(member.message_id, member.revision) for member in members]).encode()).digest()[:6]
    return members, int.from_bytes(signature)


def prepare_preview(session: Session, record: PilotPost, adapter: MaxClient, root: Path,
                    create_telegram, uploaded: list[str]) -> dict:
    members, revision = _source_parts(session, record)
    sources = [member.source for member in members]
    source = next((post for post in sources if post.get("caption")), record.source)
    is_circle = bool(record.source.get("video_note"))
    errors = []
    media = []
    descriptions = []
    needs_originals = False
    if record.source.get("multiple_captions") or sum(bool(post.get("caption")) for post in sources) > 1:
        errors.append("У альбома несколько разных подписей. Оставьте в Telegram одну общую подпись.")
    if any(post.get(key) for post in sources for key in
           ("voice", "document", "animation", "sticker", "audio", "poll", "contact", "location", "public_other_media")):
        errors.append("Поддерживаются фотографии, видео и видеокружки. Для другого вложения нужна отдельная адаптация.")
    if uploaded and is_circle:
        errors.append("Для замены видеокружка опубликуйте новый кружок в Telegram.")
    elif uploaded:
        media = editor_media.resolve(root, uploaded)
        expected = Counter(record.source.get("public_media_types") or [])
        expected.update("photo" if post.get("photo") else "video"
                        for post in sources if post.get("photo") or post.get("video") or post.get("video_note"))
        missing = expected - Counter(entry["kind"] for entry in media)
        if (record.source.get("media_group_id") or record.source.get("public_album")) and len(media) < 2:
            needs_originals = True
            errors.append("Загрузите все файлы альбома. Для альбома нужно не меньше двух файлов.")
        if missing:
            needs_originals = True
            if missing["photo"]:
                errors.append(f"Не хватает фото: {missing['photo']}.")
            if missing["video"]:
                errors.append(f"Не хватает видео: {missing['video']}.")
    elif record.source.get("direct_media_error"):
        needs_originals = True
        errors.append(record.source["direct_media_error"])
    elif record.source.get("direct_media"):
        media = editor_media.resolve(root, record.source["direct_media"])
    elif record.source.get("public_has_media"):
        needs_originals = True
        errors.append("Веб-превью Telegram не отдаёт оригиналы. Пока их можно загрузить вручную.")
    elif record.source.get("media_group_id") and (
        len(members) < 2 or any(time() - post.get("_editor_received_at", 0) < 2 for post in sources)
    ):
        needs_originals = True
        errors.append("Бот получил только часть альбома. Подтяните пост ещё раз или загрузите все оригиналы.")
    else:
        for post in sources:
            kind = "photo" if post.get("photo") else "video"
            asset = post.get("photo", [None])[-1] if kind == "photo" else post.get("video") or post.get("video_note")
            if asset is not None:
                descriptions.append((kind, asset.get("file_id")))
        if descriptions:
            try:
                telegram = create_telegram()
                keys = [editor_media.import_telegram(root, telegram, file_id) for _, file_id in descriptions if file_id]
                if len(keys) != len(descriptions):
                    raise TelegramError("Telegram did not supply all files.")
                media = editor_media.resolve(root, keys)
            except (HTTPException, TelegramError, OSError) as error:
                needs_originals = True
                if is_circle:
                    needs_originals = False
                    errors.append("Telegram не отдал видеокружок. Подтяните пост ещё раз или опубликуйте новый кружок.")
                elif isinstance(error, TelegramError) and "file is too big" in str(error).lower():
                    message = "Telegram отдаёт боту файлы до 20 МБ. Загрузите видео в MP4 до 48 МБ вручную."
                    if len(descriptions) > 1:
                        message += " Для альбома выберите сразу все файлы в исходном порядке."
                    errors.append(message)
                else:
                    errors.append("Оригиналы пока недоступны боту. Загрузите все файлы вручную или повторите получение.")
    if is_circle and media:
        if len(media) == 1 and media[0]["kind"] == "video":
            media[0]["kind"] = "video_note"
        else:
            needs_originals = True
            errors.append("Для видеокружка нужен один файл MP4.")
    snapshot = preview(record, adapter, source=source, has_media=bool(media) or needs_originals or is_circle)
    snapshot.update(source_revision=revision, media=media, needs_originals=needs_originals)
    snapshot["errors"] = errors + snapshot["errors"]
    return snapshot


def preview(record: PilotPost, adapter: MaxClient, *, source: dict | None = None, has_media: bool = False) -> dict:
    post = record.source if source is None else source
    errors = []
    variants = {}
    if post.get("unreadable_link"):
        errors.append("В публичном посте есть ссылка, которую не удалось перенести.")
    if post.get("reply_markup"):
        errors.append("Кнопки пока не переносятся. Отправьте пробный пост с обычной ссылкой в тексте.")
    try:
        telegram = _html(post, allow_empty=has_media)
        for link in telegram_html_links(telegram):
            original = urlsplit(unescape(link))
            if original.hostname in {"t.me", "telegram.me", "www.t.me", "www.telegram.me"}:
                parts = original.path.strip("/").split("/")
                if parts[0].lower() == "fitness_talks" and len(parts) > 1:
                    errors.append(f"Для поста {link} нужен точный адрес аналога в MAX.")
        localized = adapter._platform_text(telegram)
        for link in telegram_html_links(localized):
            host = urlsplit(unescape(link)).hostname
            if host in {"t.me", "telegram.me", "telegram.dog", "www.t.me", "www.telegram.me"}:
                errors.append(f"Для ссылки {link} нет подтверждённого адреса MAX.")
        if len(telegram.encode("utf-16-le")) // 2 > 4096:
            errors.append("Текст превышает лимит пробного сообщения.")
        variants = {"telegram": telegram, "max": adapter._compact_html(localized)}
    except (ValueError, KeyError, RuntimeError) as error:
        errors.append(str(error))
    return {"message_id": record.message_id, "source_revision": record.revision,
            "public_post": record.channel_id == PUBLIC_CHANNEL, "variants": variants, "errors": errors}


def public_snapshot(snapshot: dict) -> dict:
    return {**snapshot, "media": [{"key": entry["key"], "kind": entry["kind"]} for entry in snapshot.get("media", [])]}


def _sequence_code(chain_code: str, platform: str) -> str:
    if chain_code == DEFAULT_CHAIN:
        return "editor_pilot_" + platform
    return f"editor_pilot_{chain_code}_{platform}"


def _step_version(session: Session, code: str) -> SequenceVersion | None:
    return session.scalar(select(SequenceVersion).join(Sequence).where(
        Sequence.code == code, SequenceVersion.version_no == 1,
    ))


def _bind_test_step(session: Session, platform: str, item: ContentItem, position: int, name: str,
                    media: list[dict], chain_code: str, chain_name: str) -> None:
    code = _sequence_code(chain_code, platform)
    chain = session.scalar(select(Sequence).where(Sequence.code == code))
    if chain is None:
        status = "published" if chain_code == DEFAULT_CHAIN else "draft"
        chain = Sequence(code=code, name=f"{chain_name} · {platform}", status=status)
        session.add(chain)
        session.flush()
        version = SequenceVersion(sequence_id=chain.id, version_no=1, status=status)
        session.add(version)
        session.flush()
    else:
        version = _step_version(session, code)
        if version is None:
            raise HTTPException(409, "Код тестовой цепочки уже занят.")
    if chain_code != DEFAULT_CHAIN and version.status != "draft":
        raise HTTPException(409, "Правки состава доступны только в черновике цепочки.")
    steps = session.scalars(select(SequenceStep).where(SequenceStep.sequence_version_id == version.id)).all()
    if chain_code == DEFAULT_CHAIN and position in DEFAULT_STEP_NAMES:
        step_key = "test" if position == 1 else "followup"
    else:
        step_key = f"post_{position}"
    for step in steps:
        if step.step_key == step_key and step.position == position and step.content_item_id == item.id:
            step.configuration = {**(step.configuration or {}), "editor_media": media}
            step.label = name
            return
        if step.step_key == step_key or step.position == position:
            raise HTTPException(409, "Код тестового шага уже занят.")
    session.add(SequenceStep(sequence_version_id=version.id, step_key=step_key, position=position,
                             kind="MESSAGE", label=name, content_item_id=item.id,
                             configuration={"editor_media": media}))


def _get_step(session: Session, chain_code: str, position: int) -> _Revision | None:
    if chain_code == DEFAULT_CHAIN:
        return session.get(PilotPublication, position, with_for_update=True)
    return session.get(PilotChainStep, (chain_code, position), with_for_update=True)


def _new_step(session: Session, chain_code: str, position: int, name: str | None = None) -> _Revision:
    if chain_code == DEFAULT_CHAIN:
        state = PilotPublication(id=position, revision=0, name=name)
    else:
        state = PilotChainStep(chain_code=chain_code, position=position, revision=0, name=name)
    session.add(state)
    return state


def publish(session: Session, *, expected: int, candidate: dict | None, source_revision: int | None,
            root: Path, position: int = 1, chain_code: str = DEFAULT_CHAIN, name: str | None = None) -> dict:
    chain = _chain(session, chain_code, lock=True)
    if position == 0:
        if candidate is None or expected:
            raise HTTPException(422, "Подтяните пост перед добавлением в цепочку.")
        if chain_code == DEFAULT_CHAIN:
            raise HTTPException(409, "Для нового состава создайте черновик цепочки.")
        position = max(_step_states(session, chain_code), default=0) + 1
        title = name
        if not title:
            telegram = candidate.get("variants", {}).get("telegram") or ""
            line = next((line for line in telegram.splitlines() if line.strip()), "")
            title = unescape(re.sub(r"<[^>]*>", "", line)).strip()[:80]
        state = _new_step(session, chain_code, position, _label(title, "поста") if title else None)
    else:
        if chain_code == DEFAULT_CHAIN and position == 2:
            first_step = session.get(PilotPublication, 1)
            if first_step is None or not first_step.active:
                raise HTTPException(409, "Сначала примените сообщение для первого шага.")
        state = _get_step(session, chain_code, position)
        if state is None:
            if chain_code != DEFAULT_CHAIN or position not in DEFAULT_STEP_NAMES:
                raise HTTPException(404, "Пост не найден в этой цепочке.")
            if expected != 0:
                raise HTTPException(409, "Состояние изменилось. Обновите страницу.")
            state = _new_step(session, chain_code, position)
    chain_name = chain.name if chain else DEFAULT_CHAIN_NAME
    label = _step_label(position, chain_code, state)
    if state.revision != expected:
        raise HTTPException(409, "Состояние изменилось. Обновите страницу.")
    if candidate is None:
        if not state.previous:
            raise HTTPException(409, "Нет предыдущей редакции.")
        candidate = state.previous
    else:
        if candidate["source_revision"] != source_revision:
            raise HTTPException(409, "В Telegram появилась новая правка. Подтяните её ещё раз.")
        if candidate["errors"]:
            raise HTTPException(422, candidate["errors"])
    media = editor_media.resolve(root, [entry["key"] for entry in candidate.get("media", [])])
    if len(media) == 1 and candidate["media"][0]["kind"] == "video_note":
        media[0]["kind"] = "video_note"
    for platform, html in candidate["variants"].items():
        code = "tpl_" + _sequence_code(chain_code, platform)
        if chain_code != DEFAULT_CHAIN or position > 2:
            code += f"_post_{position}"
        elif position == 2:
            code += "_followup"
        item = session.scalar(select(ContentItem).where(ContentItem.code == code))
        if item is None:
            item = ContentItem(code=code, origin_system="editor_pilot", title=label,
                               content_version=0, purpose="Проверка редактора", writer_brief="Локальный прогон")
            session.add(item)
        elif item.origin_system != "editor_pilot":
            raise HTTPException(409, "Код тестового сообщения уже занят.")
        elif chain_code != DEFAULT_CHAIN and session.scalar(select(SequenceStep.id).join(SequenceVersion).where(
            SequenceStep.content_item_id == item.id, SequenceVersion.status == "published",
        ).limit(1)):
            raise HTTPException(409, "Пост используется в опубликованной цепочке. Для правок нужен черновик.")
        item.body_source = html
        item.media_path = media[0]["path"] if media else None
        item.media_kind = media[0]["kind"] if media else None
        item.telegram_file_id = None
        item.status = "published"
        item.editorial_status = "approved"
        item.content_version += 1
        session.flush()
        _bind_test_step(session, platform, item, position, label, media, chain_code, chain_name)
    state.previous, state.active = state.active, public_snapshot(candidate)
    state.revision += 1
    session.commit()
    return {"revision": state.revision, "active": state.active, "can_rollback": bool(state.previous),
            "position": position}


def rename_step(session: Session, position: int, name: str, chain_code: str = DEFAULT_CHAIN) -> str:
    name = _label(name, "поста")
    _chain(session, chain_code, lock=True)
    state = _get_step(session, chain_code, position)
    if state is None:
        if chain_code != DEFAULT_CHAIN or position not in DEFAULT_STEP_NAMES:
            raise HTTPException(404, "Пост не найден в этой цепочке.")
        state = _new_step(session, chain_code, position)
    state.name = name
    if state.active:
        codes = [_sequence_code(chain_code, platform) for platform in ("telegram", "max")]
        rows = session.scalars(select(SequenceStep).join(SequenceVersion).join(Sequence).where(
            Sequence.code.in_(codes), SequenceVersion.version_no == 1, SequenceStep.position == position,
        ))
        for row in rows:
            version = session.get(SequenceVersion, row.sequence_version_id)
            if chain_code == DEFAULT_CHAIN or version.status == "draft":
                row.label = name
    session.commit()
    return name
