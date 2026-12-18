from __future__ import annotations

import asyncio
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import logging
import re
import sqlite3
from threading import Lock
from time import monotonic, time
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, MutableHeaders
from starlette.concurrency import run_in_threadpool

from app.account_auth_routes import native_session_actor
from app.auth import require_admin
from app.database import get_db
from app.timeboard import storage_path


router = APIRouter(include_in_schema=False)
KEEP_SECONDS = 14 * 86400
MAX_GROUPS = 2_000
MAX_RECEIPTS = 15_000
MAX_BYTES = 1_024
READ_LIMIT = 25
GROUPS_PER_USER = 25
READ_LIMIT_PER_USER = 5
LABELS = {
    "site": "Сайт", "homepage": "Главная", "account": "Личный кабинет",
    "intensive": "Статья", "blog": "Блог", "masterclass-course": "Мастер-класс",
    "recipes-course": "Система рецептов", "calories-course": "Калорийный",
    "dqs": "Оценка питания", "strength": "Силовые", "metabolism": "Метаболизм",
    "recipes": "Рецепты", "discussion": "Обсуждения", "checkout": "Оплата",
    "channel-bridge": "Переход в канал", "miniapp": "Мини-приложение",
    "crm": "CRM", "app": "Приложение",
}
ACTIONS = {
    "script": "Ошибка в браузере", "async": "Ошибка фонового действия",
    "mount": "Открыть приложение", "account-load": "Открыть личный кабинет",
    "app-load": "Загрузить данные", "app-save": "Сохранить данные",
    "app-action": "Выполнить действие",
    "account-login": "Войти", "account-register": "Зарегистрироваться",
    "messenger-open": "Подключить мессенджер", "messenger-preferred": "Выбрать мессенджер",
    "messenger-complete": "Зачесть подключение мессенджера", "course-save": "Сохранить действие",
    "checkout-start": "Перейти к оплате", "checkout-prices": "Загрузить тарифы",
    "checkout-status": "Подтвердить оплату", "checkout-claim": "Войти после оплаты",
    "bridge-open": "Открыть канал", "discussion-load": "Открыть обсуждения",
    "discussion-save": "Отправить сообщение",
}
ERRORS = {
    "type": "TypeError", "reference": "ReferenceError", "syntax": "SyntaxError",
    "range": "RangeError", "null-after": "TypeError при обращении к «after»",
    "null-object": "TypeError при обращении к отсутствующему элементу",
    "network": "Сетевой запрос не выполнен", "server": "Ошибка ответа сервера",
    "timeout": "Сервер не ответил вовремя",
    "unknown": "Неожиданная ошибка",
}
NO_STORE = {"Cache-Control": "no-store"}
_rate_lock = Lock()
_rate_epoch = -1
_rate_requests: dict[str, int] = {}
_rate_total = 0


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    surface: str
    action: str
    code: str
    day: int | None = Field(default=None, ge=1, le=365, strict=True)
    source: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}\.m?js$")
    line: int | None = Field(default=None, ge=1, le=2_000_000, strict=True)

    @field_validator("surface", "action", "code")
    @classmethod
    def known_value(cls, value, info):
        if value not in {"surface": LABELS, "action": ACTIONS, "code": ERRORS}[info.field_name]:
            raise ValueError("unregistered diagnostic value")
        return value


def allow_request(request: Request) -> None:
    try:
        origin = urlsplit(request.headers.get("origin", ""))
    except ValueError:
        raise HTTPException(403, "Browser origin rejected") from None
    if (
        origin.scheme != request.url.scheme
        or origin.netloc.casefold() != request.url.netloc.casefold()
        or origin.path or origin.query or origin.fragment
    ):
        raise HTTPException(403, "Browser origin rejected")

    global _rate_epoch, _rate_total
    client = request.client.host if request.client else ""
    epoch = int(monotonic() // 60)
    with _rate_lock:
        if epoch != _rate_epoch:
            _rate_requests.clear()
            _rate_total = 0
            _rate_epoch = epoch
        if _rate_total >= 600 or _rate_requests.get(client, 0) >= 60:
            raise HTTPException(429, "Browser diagnostics rate limit", headers={"Retry-After": "60"})
        _rate_total += 1
        _rate_requests[client] = _rate_requests.get(client, 0) + 1


@contextmanager
def journal(*, write: bool = False):
    path = storage_path().with_name("browser-errors.sqlite3")
    if not write and not path.is_file():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=3)) as db:
        db.row_factory = sqlite3.Row
        if write:
            db.execute("""
                CREATE TABLE IF NOT EXISTS browser_error_groups (
                    id TEXT PRIMARY KEY, surface TEXT NOT NULL, action TEXT NOT NULL, code TEXT NOT NULL,
                    day INTEGER, source TEXT, line INTEGER, user_id TEXT,
                    first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL,
                    occurrences INTEGER NOT NULL, reviewed_count INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS browser_error_receipts (
                    event_id TEXT PRIMARY KEY, received_at INTEGER NOT NULL
                )
            """)
        with db:
            yield db


def prune_expired(db, cutoff: int) -> None:
    db.execute("DELETE FROM browser_error_groups WHERE last_seen < ?", (cutoff,))
    db.execute("DELETE FROM browser_error_receipts WHERE received_at < ?", (cutoff,))


def clean_journal() -> None:
    if not storage_path().with_name("browser-errors.sqlite3").is_file():
        return
    with journal(write=True) as db:
        prune_expired(db, int(time()) - KEEP_SECONDS)


async def cleanup_worker() -> None:
    while True:
        try:
            await run_in_threadpool(clean_journal)
        except sqlite3.Error:
            logging.getLogger(__name__).exception("Browser diagnostics cleanup failed")
        await asyncio.sleep(3600)


def record(report: Report, user_id: UUID | None) -> None:
    actor = str(user_id) if user_id else None
    signature = (
        report.surface, report.action, report.code, report.day, report.source, report.line, actor,
    )
    group_id = sha256(str(signature).encode()).hexdigest()
    now = int(time())
    cutoff = now - KEEP_SECONDS
    with journal(write=True) as db:
        db.execute(
            "DELETE FROM browser_error_receipts WHERE event_id=? AND received_at < ?",
            (str(report.event_id), cutoff),
        )
        fresh = db.execute(
            "INSERT OR IGNORE INTO browser_error_receipts VALUES (?, ?)", (str(report.event_id), now)
        )
        if not fresh.rowcount:
            return
        db.execute("DELETE FROM browser_error_groups WHERE id=? AND last_seen < ?", (group_id, cutoff))
        db.execute(
            """INSERT INTO browser_error_groups (
                id, surface, action, code, day, source, line, user_id, first_seen, last_seen, occurrences
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen, occurrences=occurrences+1""",
            (group_id, *signature, now, now),
        )
        if actor is not None:
            db.execute(
                """DELETE FROM browser_error_groups WHERE id IN (
                    SELECT id FROM browser_error_groups WHERE user_id = ?
                    ORDER BY last_seen DESC, rowid DESC LIMIT -1 OFFSET ?
                )""",
                (actor, GROUPS_PER_USER),
            )
        if fresh.lastrowid % 50:
            return
        prune_expired(db, cutoff)
        # Anonymous incidents must not displace incidents from verified sessions.
        for condition, limit in (("IS NULL", MAX_GROUPS // 2), ("IS NOT NULL", MAX_GROUPS // 2)):
            db.execute(
                f"""DELETE FROM browser_error_groups WHERE id IN (
                    SELECT id FROM browser_error_groups WHERE user_id {condition}
                    ORDER BY last_seen DESC, rowid DESC LIMIT -1 OFFSET ?
                )""",
                (limit,),
            )
        db.execute(
            """DELETE FROM browser_error_receipts WHERE event_id IN (
                SELECT event_id FROM browser_error_receipts
                ORDER BY received_at DESC, rowid DESC LIMIT -1 OFFSET ?
            )""",
            (MAX_RECEIPTS,),
        )


def actor_id(request: Request, db: Session) -> UUID | None:
    actor = native_session_actor(request, db, touch=False)
    return actor.id if actor else None


@router.post("/api/public/browser-errors", status_code=204)
async def receive_report(request: Request, db: Session = Depends(get_db)):
    allow_request(request)
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Expected JSON")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Report too large")
        body.extend(chunk)
    try:
        report = Report.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Invalid browser diagnostic") from None
    user_id = await run_in_threadpool(actor_id, request, db)
    await run_in_threadpool(record, report, user_id)
    return Response(status_code=204, headers=NO_STORE)


@router.get("/admin/client-board/api/browser-errors")
def unread(response: Response, _: str = Depends(require_admin)):
    response.headers.update(NO_STORE)
    with journal() as db:
        if db is None or not db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='browser_error_groups'"
        ).fetchone():
            return {"reports": [], "count": 0}
        where = "WHERE occurrences > reviewed_count AND last_seen >= ?"
        cutoff = int(time()) - KEEP_SECONDS
        count = db.execute(f"SELECT count(*) FROM browser_error_groups {where}", (cutoff,)).fetchone()[0]
        rows = db.execute(
            f"""SELECT * FROM (
                SELECT *, rowid AS insertion_order,
                       row_number() OVER (PARTITION BY user_id ORDER BY last_seen DESC, rowid DESC) AS user_order
                FROM browser_error_groups {where} AND user_id IS NOT NULL
            ) WHERE user_order <= ? ORDER BY last_seen DESC, insertion_order DESC LIMIT ?""",
            (cutoff, READ_LIMIT_PER_USER, READ_LIMIT),
        ).fetchall()
        rows.extend(db.execute(
            f"""SELECT * FROM browser_error_groups {where} AND user_id IS NULL
            ORDER BY last_seen DESC, rowid DESC LIMIT ?""",
            (cutoff, READ_LIMIT),
        ))
        rows.sort(key=lambda row: row["last_seen"], reverse=True)
    reports = [
        {
            "id": row["id"], "surface": LABELS.get(row["surface"], "Сайт"),
            "action": ACTIONS.get(row["action"], "Ошибка в браузере"),
            "error": ERRORS.get(row["code"], "Неожиданная ошибка"),
            "day": row["day"], "source": row["source"], "line": row["line"],
            "userId": row["user_id"], "occurrences": row["occurrences"],
            "lastSeen": datetime.fromtimestamp(row["last_seen"], timezone.utc).isoformat(),
        }
        for row in rows
    ]
    return {"reports": reports, "count": count}


class Seen(BaseModel):
    occurrences: int = Field(ge=1, strict=True)


@router.post("/admin/client-board/api/browser-errors/{group_id}/read")
def mark_read(group_id: str, seen: Seen, request: Request, _: str = Depends(require_admin)):
    if request.headers.get("x-client-board-request") != "1":
        raise HTTPException(403, "Client board request required")
    if not re.fullmatch(r"[a-f0-9]{64}", group_id):
        raise HTTPException(404, "Report not found")
    with journal(write=True) as db:
        updated = db.execute(
            """UPDATE browser_error_groups
               SET reviewed_count=max(reviewed_count, min(occurrences, ?)) WHERE id=?""",
            (seen.occurrences, group_id),
        )
        if not updated.rowcount:
            raise HTTPException(404, "Report not found")
    return {"ok": True}


SCRIPT = b'<script src="/assets/browser-errors.js" referrerpolicy="no-referrer"></script>'
HEAD = re.compile(rb"^\s*(?:<!doctype[^>]*>\s*)?(?:<html(?:\s[^>]*)?>\s*)?<head(?:\s[^>]*)?>", re.I)


class BrowserErrorPageMiddleware:
    """Adds the receiver to full HTML documents before application scripts run."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        payment_handoff = method == "POST" and path == "/api/payments/robokassa/start"
        if (method != "GET" and not payment_handoff) or path.startswith(("/preview/", "/media/")):
            return await self.app(scope, receive, send)
        start = None

        async def send_with_script(message):
            nonlocal start
            if message["type"] == "http.response.start":
                headers = Headers(raw=message.get("headers", []))
                if (
                    message["status"] == 200 and headers.get("content-type", "").startswith("text/html")
                    and not any(name in headers for name in (
                        "content-encoding", "content-security-policy", "content-disposition",
                    ))
                ):
                    start = message
                    return
            if start is not None:
                body = message.get("body", b"")
                head = HEAD.search(body[:4096]) if message["type"] == "http.response.body" else None
                if head is not None and SCRIPT not in body:
                    body = body[:head.end()] + SCRIPT + body[head.end():]
                    message = {**message, "body": body}
                    headers = MutableHeaders(scope=start)
                    for name in ("etag", "last-modified", "accept-ranges", "content-length"):
                        if name in headers:
                            del headers[name]
                await send(start)
                start = None
            await send(message)

        await self.app(scope, receive, send_with_script)
