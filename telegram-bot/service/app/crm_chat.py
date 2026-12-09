from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from subprocess import CalledProcessError, TimeoutExpired, run
from time import sleep

from fastapi import HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser


from app.max import MAX_API_BASE, MaxClient
from app.models import ManualMessage
from app.telegram import TelegramClient, TelegramError


CHAT_UPLOAD_REQUEST_LIMIT = 25 * 1024 * 1024
FORMATS = {
    "image/jpeg": ("photo", ".jpg"),
    "image/png": ("photo", ".png"),
    "video/mp4": ("video", ".mp4"),
    "audio/mp4": ("voice", ".m4a"),
    "audio/ogg": ("voice", ".ogg"),
    "audio/webm": ("voice", ".webm"),
}


@dataclass
class ChatPayload:
    contact_id: str
    body: str
    attachment: UploadFile | None


class ChatUploadTooLarge(MultiPartException):
    pass


@asynccontextmanager
async def parse_chat_payload(request: Request):
    # This dependency is called only after the administrator has been authenticated.
    media_allowed = request.method == "POST"
    size_limit = CHAT_UPLOAD_REQUEST_LIMIT if media_allowed else 20 * 1024
    content_length = request.headers.get("content-length", "")
    if content_length.isascii() and content_length.isdecimal() and (
        len(content_length) > 10 or int(content_length) > size_limit
    ):
        raise HTTPException(413, "Вложение превышает допустимый размер")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "Ожидается форма сообщения")

    async def limited_stream():
        remaining = size_limit
        async for part in request.stream():
            remaining -= len(part)
            if remaining < 0:
                raise ChatUploadTooLarge("Chat upload exceeded the request limit")
            yield part

    parser = MultiPartParser(request.headers, limited_stream(), max_files=int(media_allowed),
                             max_fields=2, max_part_size=16 * 1024)
    try:
        form = await parser.parse()
    except ChatUploadTooLarge:
        raise HTTPException(413, "Вложение превышает допустимый размер") from None
    except (MultiPartException, MultipartParseError):
        raise HTTPException(422, "Не удалось прочитать форму сообщения") from None
    try:
        contact_id = form.get("contact_id")
        body = form.get("body", "")
        attachment = form.get("attachment")
        if (not isinstance(contact_id, str) or not 1 <= len(contact_id) <= 36
                or not isinstance(body, str) or len(body) > 4096
                or (attachment is not None and not isinstance(attachment, UploadFile))):
            raise HTTPException(422, "Некорректные данные сообщения")
        yield ChatPayload(contact_id, body, attachment)
    finally:
        await form.close()


def edit_deadline(message: ManualMessage, platform: str) -> datetime | None:
    if platform != "max":
        return None
    sent = message.created_at
    if sent.tzinfo is None:
        sent = sent.replace(tzinfo=UTC)
    return sent + timedelta(days=7)


def can_edit(message: ManualMessage) -> bool:
    return bool(message.crm_format and message.direction == "out" and message.status == "sent" and message.platform_message_id)


def validate_chat_text(text: str, platform: str, media: bool = False) -> str:
    text = text.strip()
    limit = 4000 if platform == "max" else 1024 if media else 4096
    if len(text) > limit:
        raise HTTPException(422, f"Допустимо не более {limit} символов")
    if not text and not media:
        raise HTTPException(422, "Введите текст сообщения")
    return text


def stage_attachment(upload: UploadFile, folder: Path, platform: str) -> tuple[str, Path]:
    content_type = (upload.content_type or "").split(";", 1)[0].lower()
    if content_type not in FORMATS:
        raise HTTPException(415, "Поддерживаются JPG, PNG, MP4 и запись с микрофона")
    kind, extension = FORMATS[content_type]
    limit = (10 if kind == "photo" else 24) * 1024 * 1024
    if upload.size is not None and upload.size > limit:
        raise HTTPException(413, "Вложение превышает допустимый размер")
    path = folder / ("attachment" + extension)
    remaining = limit
    with path.open("wb") as target:
        while chunk := upload.file.read(64 * 1024):
            remaining -= len(chunk)
            if remaining < 0:
                raise HTTPException(413, "Вложение превышает допустимый размер")
            target.write(chunk)
    with path.open("rb") as source:
        header = source.read(16)
    signatures = {
        ".jpg": header.startswith(b"\xff\xd8\xff"),
        ".png": header.startswith(b"\x89PNG\r\n\x1a\n"),
        ".mp4": header[4:8] == b"ftyp",
        ".m4a": header[4:8] == b"ftyp",
        ".ogg": header.startswith(b"OggS"),
        ".webm": header.startswith(b"\x1a\x45\xdf\xa3"),
    }
    if not signatures[extension]:
        raise HTTPException(415, "Содержимое файла не соответствует формату")
    if kind == "voice" and (extension == ".webm" or (platform == "max" and extension == ".ogg")):
        output = folder / ("voice.m4a" if platform == "max" else "voice.ogg")
        try:
            run(
                ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                 "-f", "matroska" if extension == ".webm" else "ogg",
                 "-i", str(path), "-t", "600", "-map", "0:a:0", "-vn",
                 "-c:a", "aac" if platform == "max" else "libopus", str(output)],
                capture_output=True, check=True, timeout=30,
            )
        except (CalledProcessError, TimeoutExpired, OSError):
            raise HTTPException(422, "Не удалось обработать запись с микрофона") from None
        path = output
    return kind, path


def send_attachment(sender: TelegramClient | MaxClient, destination: str, kind: str, path: Path, text: str) -> str:
    if isinstance(sender, TelegramClient):
        method = {"photo": "sendPhoto", "video": "sendVideo", "voice": "sendVoice"}[kind]
        body = {"chat_id": destination}
        if text:
            body["caption"] = text
        response = sender.upload(method, body, kind, path)
        return str(response.get("message_id") or "")
    attachment_type = {"photo": "image", "video": "video", "voice": "audio"}[kind]
    attachment = {"type": attachment_type, "payload": sender.upload_local_media(attachment_type, path)}
    body = {"attachments": [attachment], "disable_link_preview": True}
    if text:
        body["text"] = text
    with sender._client(30) as client:
        for pause in (0, 0.5, 1, 2):
            if pause:
                sleep(pause)
            response = client.post(
                f"{MAX_API_BASE}/messages", params={"user_id": destination},
                headers={"Authorization": sender.token}, json=body,
            )
            if response.is_success or "attachment.not.ready" not in response.text:
                break
        response.raise_for_status()
    return str(response.json().get("message", {}).get("body", {}).get("mid") or "")


def send_chat_text(sender: TelegramClient | MaxClient, destination: str, text: str) -> str:
    if isinstance(sender, TelegramClient):
        result = sender.call("sendMessage", {
            "chat_id": destination, "text": text, "link_preview_options": {"is_disabled": True},
        })
        return str(result.get("message_id") or "")
    with sender._client(20) as client:
        response = client.post(
            f"{MAX_API_BASE}/messages", params={"user_id": destination},
            headers={"Authorization": sender.token}, json={"text": text, "disable_link_preview": True},
        )
        response.raise_for_status()
    return str(response.json().get("message", {}).get("body", {}).get("mid") or "")


def edit_chat_message(sender: TelegramClient | MaxClient, destination: str, message: ManualMessage, text: str) -> None:
    if isinstance(sender, TelegramClient):
        media = message.crm_format != "text"
        method, field = ("editMessageCaption", "caption") if media else ("editMessageText", "text")
        body = {"chat_id": destination, "message_id": int(message.platform_message_id), field: text}
        if not media:
            body["link_preview_options"] = {"is_disabled": True}
        try:
            sender.call(method, body)
        except TelegramError as exc:
            if "message is not modified" not in str(exc).casefold():
                raise
        return
    with sender._client(20) as client:
        response = client.put(
            f"{MAX_API_BASE}/messages", params={"message_id": message.platform_message_id},
            headers={"Authorization": sender.token}, json={"text": text, "disable_link_preview": True},
        )
        response.raise_for_status()
    if response.json().get("success") is not True:
        raise RuntimeError("MAX did not confirm the edit")
