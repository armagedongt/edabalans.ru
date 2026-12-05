"""Private consultation material on the client board."""

import base64
import hashlib
import hmac
import json
import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from itertools import batched
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.config import get_settings
from app.timeboard import HEADERS, storage_path


MAX_BODY_BYTES = 1_048_576
MAX_AUDIO_BYTES = 20 * 1024 * 1024
AUDIO_EXTENSIONS = {".aac", ".amr", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav", ".webm"}
MaterialKind = Literal["notes", "consultation", "diary", "calories", "messages", "transcript"]


class MaterialInput(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    kind: MaterialKind
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
    body: Annotated[str, StringConstraints(min_length=1, max_length=MAX_BODY_BYTES)]
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12_000)] = ""
    meeting_date: date | None = None

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Исходный текст пуст")
        if len(value.encode("utf-8")) > MAX_BODY_BYTES:
            raise ValueError("Исходный текст должен занимать не больше 1 МБ")
        return value


class MaterialSummary(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)]


@contextmanager
def _store(write: bool = False):
    path = storage_path()
    if not write and not path.is_file():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        if write:
            with db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS client_board_materials (
                        id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        fingerprint BLOB NOT NULL,
                        encrypted_metadata BLOB NOT NULL,
                        encrypted_body BLOB NOT NULL,
                        UNIQUE (user_id, fingerprint)
                    )
                """)
                db.execute("""
                    CREATE INDEX IF NOT EXISTS client_board_materials_user_date
                    ON client_board_materials(user_id, created_at DESC)
                """)
                yield db
        else:
            db.execute("PRAGMA query_only=ON")
            present = db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='client_board_materials' AND type='table'"
            ).fetchone()
            yield db if present else None


def _keys() -> tuple[Fernet, bytes]:
    secret = get_settings().app_auth_secret
    if not secret:
        raise HTTPException(503, "Хранилище материалов не настроено", headers=HEADERS)
    key = hashlib.sha256(("client-board-materials-v1\0" + secret).encode()).digest()
    fingerprint_key = hashlib.sha256(("client-board-materials-fingerprint-v1\0" + secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key)), fingerprint_key


def _decrypt(cipher: Fernet, value: bytes) -> bytes:
    try:
        return cipher.decrypt(value)
    except InvalidToken:
        raise HTTPException(503, "Не удалось открыть сохранённые материалы", headers=HEADERS) from None


def _metadata(row: sqlite3.Row, cipher: Fernet) -> dict:
    metadata = json.loads(_decrypt(cipher, row["encrypted_metadata"]))
    return {"id": row["id"], "created_at": row["created_at"], **metadata}


def consulted_user_ids(user_ids: Iterable[UUID], today: date | None = None) -> set[UUID]:
    ids = {str(user_id) for user_id in user_ids}
    if not ids:
        return set()
    as_of = (today or datetime.now(ZoneInfo("Europe/Moscow")).date()).isoformat()
    result = set()
    cipher = None
    with _store() as db:
        if db is None:
            return set()
        for batch in batched(ids, 500):
            placeholders = ",".join("?" for _ in batch)
            rows = db.execute(
                f"SELECT user_id, encrypted_metadata FROM client_board_materials WHERE user_id IN ({placeholders})",
                batch,
            )
            for row in rows:
                user_id = UUID(row["user_id"])
                if user_id in result:
                    continue
                if cipher is None:
                    cipher, _ = _keys()
                metadata = json.loads(_decrypt(cipher, row["encrypted_metadata"]))
                meeting_date = metadata.get("meeting_date")
                if metadata["kind"] == "consultation" and meeting_date and meeting_date <= as_of:
                    result.add(user_id)
    return result


def saved_materials(user_id: UUID) -> list[dict]:
    with _store() as db:
        if db is None:
            return []
        rows = db.execute("""
            SELECT id, created_at, encrypted_metadata FROM client_board_materials
            WHERE user_id = ? ORDER BY created_at DESC, id LIMIT 100
        """, (str(user_id),)).fetchall()
    if not rows:
        return []
    cipher, _ = _keys()
    return [_metadata(row, cipher) for row in rows]


def _save_record(user_id: UUID, metadata: dict, original: bytes, identity: bytes) -> dict:
    cipher, fingerprint_key = _keys()
    fingerprint = hmac.digest(fingerprint_key, str(user_id).encode() + b"\0" + identity, "sha256")
    encrypted_metadata = cipher.encrypt(json.dumps(metadata, ensure_ascii=False).encode())
    encrypted_body = cipher.encrypt(original)
    with _store(write=True) as db:
        db.execute("""
            INSERT INTO client_board_materials
                (id, user_id, created_at, fingerprint, encrypted_metadata, encrypted_body)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, fingerprint) DO NOTHING
        """, (str(uuid4()), str(user_id), datetime.now(timezone.utc).isoformat(),
              fingerprint, encrypted_metadata, encrypted_body))
        row = db.execute("""
            SELECT id, created_at, encrypted_metadata FROM client_board_materials
            WHERE user_id = ? AND fingerprint = ?
        """, (str(user_id), fingerprint)).fetchone()
    return _metadata(row, cipher)


def save_material(user_id: UUID, value: MaterialInput, admin: str) -> dict:
    metadata = {**value.model_dump(mode="json", exclude={"body"}), "author": admin}
    original = value.body.encode()
    identity = value.model_dump_json(exclude={"body", "summary"}).encode() + b"\0" + original
    return _save_record(user_id, metadata, original, identity)


def save_audio(user_id: UUID, filename: str, original: bytes, admin: str) -> dict:
    if not original:
        raise HTTPException(422, "Аудиофайл пуст", headers=HEADERS)
    if len(original) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Аудиофайл должен занимать не больше 20 МиБ", headers=HEADERS)
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    stem, separator, extension = filename.rpartition(".")
    extension = separator + extension.lower()
    if extension not in AUDIO_EXTENSIONS:
        raise HTTPException(415, "Этот формат аудио не поддерживается", headers=HEADERS)
    stem = re.sub(r"[^\w ().-]", "_", stem).strip(" .")[:120].rstrip(" .")
    filename = (stem or "Голосовое") + extension
    digest = hashlib.sha256(original).hexdigest()
    metadata = {
        "kind": "audio",
        "title": filename,
        "filename": filename,
        "bytes": len(original),
        "sha256": digest,
        "summary": "",
        "meeting_date": None,
        "author": admin,
    }
    return _save_record(user_id, metadata, original, b"audio-v1\0" + bytes.fromhex(digest))


def _get_record(user_id: UUID, record_id: UUID, include_audio: bool) -> tuple[dict, bytes | None]:
    parameters = (str(user_id), str(record_id))
    with _store() as db:
        row = db.execute("""
            SELECT id, created_at, encrypted_metadata FROM client_board_materials
            WHERE user_id = ? AND id = ?
        """, parameters).fetchone() if db is not None else None
        if row is None:
            raise HTTPException(404, "Материал не найден", headers=HEADERS)
        cipher, _ = _keys()
        metadata = _metadata(row, cipher)
        audio = metadata["kind"] == "audio"
        if audio and not include_audio:
            return metadata, None
        if include_audio and not audio:
            raise HTTPException(404, "Аудиофайл не найден", headers=HEADERS)
        original = db.execute("""
            SELECT encrypted_body FROM client_board_materials WHERE user_id = ? AND id = ?
        """, parameters).fetchone()["encrypted_body"]
    return metadata, _decrypt(cipher, original)


def get_material(user_id: UUID, record_id: UUID) -> dict:
    metadata, original = _get_record(user_id, record_id, include_audio=False)
    return {**metadata, "body": original.decode()} if original is not None else metadata


def get_audio(user_id: UUID, record_id: UUID) -> tuple[dict, bytes]:
    metadata, original = _get_record(user_id, record_id, include_audio=True)
    assert original is not None
    return metadata, original


def update_material_summary(user_id: UUID, record_id: UUID, value: MaterialSummary, admin: str) -> dict:
    cipher, _ = _keys()
    parameters = (str(user_id), str(record_id))
    with _store(write=True) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""
            SELECT id, created_at, encrypted_metadata FROM client_board_materials
            WHERE user_id = ? AND id = ?
        """, parameters).fetchone()
        if row is None:
            raise HTTPException(404, "Материал не найден", headers=HEADERS)
        metadata = _metadata(row, cipher)
        metadata["summary"] = value.summary
        metadata["summary_author"] = admin
        metadata["summary_updated_at"] = datetime.now(timezone.utc).isoformat()
        stored = {key: value for key, value in metadata.items() if key not in {"id", "created_at"}}
        encrypted = cipher.encrypt(json.dumps(stored, ensure_ascii=False).encode())
        db.execute("""
            UPDATE client_board_materials SET encrypted_metadata = ?
            WHERE user_id = ? AND id = ?
        """, (encrypted, *parameters))
    return metadata
