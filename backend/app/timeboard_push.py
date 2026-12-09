"""Owner-only Web Push, using the board volume and existing push transport."""
from contextlib import contextmanager, closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
import sqlite3
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pywebpush import WebPushException
import requests

from app import masterclass_discussion_push as transport
from app.config import get_settings
from app.timeboard import HEADERS, public_response, require_timeboard_admin, state, storage_path
from app.timeboard_notifications import MSK, current_slot, day_entries, render_messages
from app.client_board_calendar import is_client_board_entry

router = APIRouter(prefix="/timeboard/api/push", include_in_schema=False,
                   dependencies=[Depends(require_timeboard_admin)])
LEAD_MINUTES = 60
BODY_BYTES = 2400
BOARD_URL = "https://похудение-это-есть.рф/timeboard/"


class PushBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/timeboard/api/push/") or scope.get("method") != "POST":
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body)+len(chunk) > 8192:
                return await JSONResponse(
                    {"detail":"Слишком большой запрос уведомлений."}, status_code=413, headers=HEADERS
                )(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body"):
                break

        buffered_messages = [{"type":"http.request", "body":bytes(body), "more_body":False}]

        async def buffered():
            if buffered_messages:
                return buffered_messages.pop(0)
            return await receive()

        await self.app(scope, buffered, send)


@contextmanager
def write_store():
    # These auxiliary tables are included in the existing whole-SQLite backup.
    # They do not change the board document or its revision.
    with closing(sqlite3.connect(storage_path(), timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS timeboard_push_devices (
                id TEXT PRIMARY KEY, subscription TEXT NOT NULL, test_at REAL NOT NULL DEFAULT 0,
                confirmed INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS timeboard_push_preferences (
                id INTEGER PRIMARY KEY CHECK(id=1), use_push INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS timeboard_push_deliveries (
                device_id TEXT NOT NULL, tag TEXT NOT NULL, status TEXT NOT NULL,
                attempts INTEGER NOT NULL, retry_at REAL NOT NULL,
                PRIMARY KEY(device_id, tag)
            );
            COMMIT;
        """)
        db.execute("BEGIN IMMEDIATE")
        yield db


def read_store(query, parameters=()):
    path = storage_path()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='timeboard_push_devices'").fetchone():
            return []
        return db.execute(query, parameters).fetchall()


def preferred():
    rows = read_store("SELECT use_push FROM timeboard_push_preferences WHERE id=1")
    return bool(rows and rows[0]["use_push"])


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(min_length=1, max_length=1800)


class Keys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=80, max_length=100)
    auth: str = Field(min_length=20, max_length=25)


class Subscription(Endpoint):
    keys: Keys


class Probe(Endpoint):
    nonce: UUID


def mutation(request: Request):
    if request.headers.get("x-timeboard-request") != "1":
        raise HTTPException(403, "Откройте настройки уведомлений в доске.")
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise HTTPException(415, "Требуется JSON.")
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Недопустимый источник.")
    if not get_settings().planning_summaries_enabled:
        raise HTTPException(409, "Отправка уведомлений доски выключена.")


@router.get("/config")
def config():
    return public_response({"enabled": get_settings().planning_summaries_enabled,
                            "leadMinutes": LEAD_MINUTES, "pushPreferred": preferred()})


@router.post("/key", dependencies=[Depends(mutation)])
def key():
    if not transport.key_path().is_file() and read_store("SELECT 1 FROM timeboard_push_devices LIMIT 1"):
        raise HTTPException(503, "Ключ уведомлений недоступен. Нужно восстановить серверный ключ.")
    return public_response({"key": transport.public_key()})


@router.post("/status", dependencies=[Depends(mutation)])
def device_status(data: Endpoint):
    identity = transport.endpoint_hash(data.endpoint)
    rows = read_store("SELECT confirmed FROM timeboard_push_devices WHERE id=?", (identity,))
    tests = read_store("SELECT status FROM timeboard_push_deliveries WHERE device_id=? AND tag LIKE 'test:%' ORDER BY retry_at DESC LIMIT 1", (identity,))
    return public_response({"connected": bool(rows), "verified":bool(rows and rows[0]["confirmed"]),
                            "lastTest": tests[0]["status"] if tests else None})


@router.post("/subscribe", dependencies=[Depends(mutation)])
def subscribe(data: Subscription):
    if not transport.permitted_endpoint(data.endpoint) or not transport.valid_keys(data.keys.p256dh, data.keys.auth):
        raise HTTPException(422, "Недействительное подключение браузера. Подключите уведомления заново.")
    if not transport.key_path().is_file():
        raise HTTPException(409, "Сначала запросите ключ подключения.")
    value = data.model_dump()
    with write_store() as db:
        db.execute("INSERT INTO timeboard_push_devices(id,subscription) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET subscription=excluded.subscription,confirmed=0",
                   (transport.endpoint_hash(data.endpoint), json.dumps(value)))
    return public_response({"connected": True})


@router.post("/unsubscribe", dependencies=[Depends(mutation)])
def unsubscribe(data: Endpoint):
    with write_store() as db:
        db.execute("DELETE FROM timeboard_push_devices WHERE id=?", (transport.endpoint_hash(data.endpoint),))
    return public_response({"connected": False})


class PlainMessage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.link = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.link = dict(attrs).get("href")

    def handle_data(self, data):
        if self.link != BOARD_URL:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.link:
            if self.link != BOARD_URL:
                self.parts.append(" · "+self.link)
            self.link = None


def chunks(text):
    result, current, size = [], [], 0
    for char in text:
        length = len(char.encode("utf-8"))
        if size+length > BODY_BYTES:
            result.append("".join(current)); current, size = [], 0
        current.append(char); size += length
    if current:
        result.append("".join(current))
    return result


def notices(entries, now):
    """Only current due notices; never schedule a frozen copy of a future plan."""
    slot = current_slot(now)
    result = {}
    if slot is not None:
        messages, _, target_day = render_messages(entries, slot)
        parser = PlainMessage()
        parser.feed("\n\n".join([messages[0].partition("\n")[2], *messages[1:]]))
        bodies = chunks("".join(parser.parts).strip())
        title = f"План на {'сегодня' if slot.hour == 6 else 'завтра'} · {target_day:%d.%m.%Y}"
        for index, body in enumerate(bodies, 1):
            tag = f"daily:{slot.isoformat()}:{index}"
            result[tag] = {"title": title+(f" · {index}/{len(bodies)}" if len(bodies)>1 else ""),
                           "body": body, "url": f"/timeboard/?date={target_day.isoformat()}"}
    local = now.astimezone(MSK)
    # Tomorrow is included for a reminder that crosses midnight.
    for day in (local.date(), local.date()+timedelta(days=1)):
        for entry in day_entries([e for e in entries if not is_client_board_entry(e)], day):
            if not entry.get("time"):
                continue
            event = datetime.fromisoformat(day.isoformat()+"T"+entry["time"]).replace(tzinfo=MSK)
            due = event-timedelta(minutes=LEAD_MINUTES)
            if not due <= local < due+timedelta(minutes=5):
                continue
            text = f"{entry['time']} · {entry['title']}"
            if entry.get("note"):
                text += "\n"+entry["note"]
            if entry.get("url"):
                text += "\n"+entry["url"]
            bodies = chunks(text)
            for index, body in enumerate(bodies, 1):
                tag = f"event:{entry['id']}:{event.isoformat()}:{index}"
                result[tag] = {"title": "Через час · "+entry["title"], "body": body,
                               "url": f"/timeboard/?date={day.isoformat()}"}
    return result


def reserve_parts(device, tags, now):
    groups = {}
    for tag in tags:
        groups.setdefault(tag.rsplit(":",1)[0], []).append(tag)
    if not groups:
        return
    with write_store() as db:
        if not db.execute("SELECT 1 FROM timeboard_push_devices WHERE id=? AND confirmed=1", (device,)).fetchone():
            return
        for base, parts in groups.items():
            prefix = base+":"
            previous = db.execute("SELECT status FROM timeboard_push_deliveries WHERE device_id=? AND substr(tag,1,?)=?",
                                  (device,len(prefix),prefix)).fetchall()
            # Before any acceptance, a rejected attempt may be retried with a
            # longer current note. Once sending/accepted/uncertain, do not append
            # new fragments to a notice that may already be on the phone.
            if not previous or all(row["status"] in ("pending","retry") for row in previous):
                db.executemany("INSERT OR IGNORE INTO timeboard_push_deliveries VALUES(?,?,'pending',0,?)",
                               [(device,tag,now.timestamp()) for tag in parts])


def claim(device, tag, now, *, create=True):
    stamp = now.timestamp()
    with write_store() as db:
        if not db.execute("SELECT 1 FROM timeboard_push_devices WHERE id=? AND (confirmed=1 OR ?)", (device,create)).fetchone():
            return False
        if create:
            db.execute("INSERT OR IGNORE INTO timeboard_push_deliveries VALUES(?,?,'pending',0,?)", (device, tag, stamp))
        row = db.execute("SELECT * FROM timeboard_push_deliveries WHERE device_id=? AND tag=?", (device,tag)).fetchone()
        if row is None or row["status"] not in ("pending", "retry") or row["attempts"] >= 3 or row["retry_at"] > stamp:
            return False
        # A crash after this commit is uncertain, not permission to send twice.
        db.execute("UPDATE timeboard_push_deliveries SET status='sending',attempts=attempts+1 WHERE device_id=? AND tag=?", (device,tag))
    return True


def send(device, tag, notice, now):
    subscription = json.loads(device["subscription"])
    outcome, retry_at = "accepted", now.timestamp()
    if not transport.permitted_endpoint(subscription["endpoint"]):
        outcome = "invalid"
    else:
        try:
            with transport.NoRedirectSession() as client:
                client.trust_env = False
                transport.webpush(subscription_info=subscription,
                    data=json.dumps({**notice, "tag":sha256(tag.encode()).hexdigest()}, ensure_ascii=False),
                    vapid_private_key=str(transport.key_path()),
                    vapid_claims={"sub":"mailto:"+transport.ACCOUNT_MANAGER_EMAIL},
                    requests_session=client, timeout=8, ttl=1800 if tag.startswith("daily:") else 300)
        except WebPushException as error:
            code = error.response.status_code if error.response is not None else None
            if code in (404,410):
                outcome = "expired"
            elif code == 429:
                outcome, retry_at = "retry", now.timestamp()+120
            else:
                outcome = "failed" if code is not None else "unconfirmed"
        except requests.RequestException:
            outcome = "unconfirmed"
        except (ValueError, OSError):
            outcome = "failed"
    with write_store() as db:
        db.execute("UPDATE timeboard_push_deliveries SET status=?,retry_at=? WHERE device_id=? AND tag=?",
                   (outcome,retry_at,device["id"],tag))
        if outcome == "accepted" and tag.startswith("test:"):
            db.execute("UPDATE timeboard_push_devices SET confirmed=1 WHERE id=?", (device["id"],))
            db.execute("INSERT INTO timeboard_push_preferences VALUES(1,1) ON CONFLICT(id) DO UPDATE SET use_push=1")
        if outcome in ("expired","invalid"):
            db.execute("DELETE FROM timeboard_push_devices WHERE id=?", (device["id"],))
    return outcome


@router.post("/test", dependencies=[Depends(mutation)])
def test(data: Probe):
    identity, now = transport.endpoint_hash(data.endpoint), datetime.now(UTC)
    tag = "test:"+str(data.nonce)
    with write_store() as db:
        device = db.execute("SELECT * FROM timeboard_push_devices WHERE id=?", (identity,)).fetchone()
        if device is None:
            raise HTTPException(404, "Сначала подключите уведомления на этом телефоне.")
        existing = db.execute("SELECT status FROM timeboard_push_deliveries WHERE device_id=? AND tag=?", (identity,tag)).fetchone()
        if existing:
            return public_response({"status":existing["status"]})
        if now.timestamp()-device["test_at"] < 30:
            raise HTTPException(429, "Следующая проверка доступна через 30 секунд.")
        db.execute("UPDATE timeboard_push_devices SET test_at=? WHERE id=?", (now.timestamp(),identity))
    if not claim(identity,tag,now):
        raise HTTPException(409, "Проверка уже выполняется.")
    outcome = send(device,tag,{"title":"⏳ Таймдоска · проверка",
        "body":"Уведомления подключены. Здесь будут планы дня и напоминания перед событиями.",
        "url":"/timeboard/", "testNonce":str(data.nonce)},now)
    return public_response({"status":outcome})


def dispatch_due():
    if not get_settings().planning_summaries_enabled or not transport.key_path().is_file():
        return 0
    devices = read_store("SELECT * FROM timeboard_push_devices WHERE confirmed=1")
    sent = 0
    for device in devices:
        now = datetime.now(UTC)
        tags = notices(state()[1],now)
        reserve_parts(device["id"],tags,now)
        for tag in tags:
            # Re-read immediately before claiming: a completed or moved event
            # disappears even if another device was slow to receive its push.
            moment = datetime.now(UTC)
            fresh = notices(state()[1],moment)
            reserve_parts(device["id"],fresh,moment)
            current = fresh.get(tag)
            if current is None or not claim(device["id"],tag,moment,create=False):
                continue
            sent += send(device,tag,current,moment) == "accepted"
    return sent
