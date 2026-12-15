"""Read selected Telegram channel messages and original files with the product bot."""
from __future__ import annotations

import asyncio
import json
from hashlib import sha256
from pathlib import Path
from tempfile import SpooledTemporaryFile
from threading import Lock

from fastapi import HTTPException
from telethon import TelegramClient
from telethon.errors import RPCError

from app import editor_media

_reader_lock = Lock()
_album_radius = 20
_entity_types = {
    "MessageEntityBold": "bold", "MessageEntityItalic": "italic", "MessageEntityUnderline": "underline",
    "MessageEntityStrike": "strikethrough", "MessageEntityCode": "code", "MessageEntityUrl": "url",
    "MessageEntityTextUrl": "text_link", "MessageEntityPre": "pre", "MessageEntityBlockquote": "blockquote",
}


async def _download(client, root: Path, message, kind: str) -> str:
    media = message.photo if kind == "photo" else message.video
    name = sha256(f"telegram-editor:{kind}:{media.id}".encode()).hexdigest()
    for extension in ("jpg", "png", "mp4"):
        if (root / f"{name}.{extension}").is_file():
            return f"{name}.{extension}"

    limit = editor_media.MAX_PHOTO_BYTES if kind == "photo" else editor_media.MAX_VIDEO_BYTES
    size = 0
    with SpooledTemporaryFile(max_size=1_000_000, mode="w+b") as spool:
        async for chunk in client.iter_download(message.media):
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, "Оригинал в Telegram превышает лимит файла пилота.")
            spool.write(chunk)
        spool.seek(0)
        return editor_media.store(root, iter(lambda: spool.read(65536), b""), source=name)


async def _read(client, channel: str, message_id: int, root: Path) -> tuple[int, dict]:
    entity = await client.get_input_entity(channel)
    anchor = await client.get_messages(entity, ids=message_id)
    if anchor is None:
        raise HTTPException(404, "Бот не нашёл этот пост в Telegram. Проверьте ссылку и доступ к каналу.")

    members = [anchor]
    group_id = anchor.grouped_id
    if group_id:
        first_id = max(1, message_id - _album_radius)
        ids = list(range(first_id, message_id + _album_radius + 1))
        related = await client.get_messages(entity, ids=ids)
        members = sorted((item for item in related if item and item.grouped_id == group_id), key=lambda item: item.id)
        if not any(item.id == message_id for item in members):
            raise HTTPException(409, "Пост изменился при загрузке. Подтяните его ещё раз.")

    captions = [item for item in members if item.message]
    caption = captions[0] if captions else anchor
    entities = []
    for item in caption.entities or []:
        entity_type = type(item).__name__
        if entity_type == "MessageEntityCustomEmoji":
            continue  # Keep the original Unicode fallback so it can also be sent in MAX.
        kind = _entity_types.get(entity_type, entity_type)
        entity_data = {"type": kind, "offset": item.offset, "length": item.length}
        if kind == "text_link":
            entity_data["url"] = item.url
        entities.append(entity_data)

    keys, kinds, assets = [], [], []
    source = {
        "text": caption.message or "", "entities": entities, "reply_markup": any(item.reply_markup for item in members),
        "public_album": bool(group_id), "public_media_types": kinds,
        "public_other_media": False, "multiple_captions": len(captions) > 1, "direct_media": keys,
    }
    for member in members:
        if member.photo:
            kind, media = "photo", member.photo
        elif member.video and not (member.gif or member.video_note):
            kind, media = "video", member.video
        else:
            if member.media and type(member.media).__name__ not in {"MessageMediaEmpty", "MessageMediaWebPage"}:
                source["public_other_media"] = True
            continue
        kinds.append(kind)
        assets.append((member, kind, media.id))

    signature_source = {**source, "direct_media": [(item.id, kind, asset_id) for item, kind, asset_id in assets],
                        "group_id": group_id}
    signature = sha256(json.dumps(signature_source, ensure_ascii=False, sort_keys=True).encode()).digest()[:6]

    if group_id and not 2 <= len(members) <= editor_media.MAX_FILES:
        source["direct_media_error"] = "Telegram не отдал весь альбом. Подтяните пост ещё раз или загрузите оригиналы."
    elif not source["public_other_media"]:
        try:
            async with asyncio.timeout(30):
                for member, kind, _ in assets:
                    keys.append(await _download(client, root, member, kind))
            editor_media.resolve(root, keys)
        except (RPCError, OSError, asyncio.TimeoutError):
            source["direct_media_error"] = "Telegram не отдал один из оригиналов. Повторите загрузку или приложите файл."
        except HTTPException as error:
            source["direct_media_error"] = str(error.detail)
        except ValueError:
            source["direct_media_error"] = "Telegram вернул вложение в неподдерживаемом формате."
    return int.from_bytes(signature), source


def read(channel: str, message_id: int, root: Path, *, api_id: int, api_hash: str, token: str) -> tuple[int, dict]:
    session_dir = root.parent / "editor-telegram-session"
    identity = sha256(f"{api_id}:{token}".encode()).hexdigest()[:16]
    session = session_dir / identity

    async def run() -> tuple[int, dict]:
        client = TelegramClient(str(session), api_id, api_hash, receive_updates=False,
                                timeout=8, request_retries=1, connection_retries=1, flood_sleep_threshold=0)
        try:
            await client.start(bot_token=token)
            return await _read(client, channel, message_id, root)
        finally:
            await client.disconnect()

    try:
        # A persisted bot session avoids creating a new Telegram authorization on every preview.
        with _reader_lock:
            session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            return asyncio.run(asyncio.wait_for(run(), timeout=55))
    except (RPCError, OSError, asyncio.TimeoutError, ValueError):
        raise HTTPException(502, "Не удалось прочитать пост напрямую через Telegram. Проверьте подключение бота.") from None
