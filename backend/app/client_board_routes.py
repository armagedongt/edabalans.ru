from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from datetime import date as CalendarDate
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal
from urllib.parse import quote, unquote, urlencode
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.admin_assets import admin_file
from app.auth import admin_identity, require_admin, security
from app.access_service import course_start_is_open, review_blocks_access
from app.access_routes import consultation_followup_status
from app.client_board_calendar import change_reminder, client_consultations, client_reminders, schedule_consultation, schedule_reminder
from app.client_board_course_progress import board_course_history
from app.client_board_inbox import INBOX_TITLE, lead_incoming_owner, lead_incoming_page, message_signal_key
from app.client_board_milestones import milestone_notifications
from app.client_diary import PREFIX as TRAINING_NOTE_PREFIX, readable_note
from app.client_board_records import (
    MAX_AUDIO_BYTES, MaterialInput, MaterialSummary, consulted_user_ids, get_audio, get_material,
    save_audio, save_material, saved_materials, update_material_summary,
)
from app.config import get_settings
from app.course_structure_service import course_context_for_user
from app.application_access_service import APP_CODES, application_matrix_state, set_application_matrix_cell
from app.course_access_service import COURSE_RESOURCE_CODES, active_resource_codes, course_entry_unlocked
from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL
from app.crm_service import add_note, count_board_leads, course_access_states, list_users, update_course_access_state
from app.crm_history import evidence_for
from app.database import get_db
from app.legacy_course_access import course_resource
from app.legacy_upgrade_service import confirmed_offer_payload
from app.masterclass_routes import build_offers, course_context_for_member, course_day_can_open
from app.models import (
    AccountSession, ClientNote, CourseEvent, DqsState, MasterclassDayProgress, MasterclassEvent,
    MasterclassStepProgress, MessengerAccount, OfferCheckout, OwnerPaymentNotification, Payment, Product,
    RecurringSubscription, Resource, TelegramTrackingEvent, User, UserAccess, UserEmail,
)
from app.owner_payment_notification_service import EVENT_FAILED, EVENT_PAID, EVENT_SUBSCRIPTION_CANCELLED, EVENT_UNFINISHED
from app.payment_metrics import COACHING_MONTHLY, CONFIRMED_PAYMENT_STATUSES
from app.product_identity import purchased_products
from app.timeboard import HEADERS, storage_path

router = APIRouter(prefix="/admin/client-board", include_in_schema=False)
STATIC = Path(__file__).parent / "static"
MOSCOW = ZoneInfo("Europe/Moscow")
START = datetime(2026, 12, 4, 17, 41, 55, tzinfo=timezone.utc)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class Change(BaseModel):
    action: Literal["note", "remind", "done", "reschedule", "archive", "restore", "schedule", "ack"]
    label: Text | None = None
    body: Text | None = None
    date: CalendarDate | None = None
    id: UUID | None = None
    key: Text | None = None
    time: str | None = None
    duration: Annotated[int, Field(ge=1, le=1440)] | None = None


class MatrixChange(BaseModel):
    code: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    level: Annotated[StrictInt, Field(ge=1, le=3)]
    enabled: StrictBool


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def local(value):
    return aware(value).astimezone(MOSCOW).isoformat() if value is not None else None


def reply(data):
    return JSONResponse(data, headers=HEADERS)


@router.get("")
@router.get("/")
def board_page(request: Request, credentials=Depends(security)):
    if not admin_identity(request, credentials):
        target = "/admin/client-board/"
        query = {}
        candidate = request.query_params.get("user")
        if candidate:
            try:
                query["user"] = str(UUID(candidate))
            except ValueError:
                pass
        view = request.query_params.get("view")
        if view in {"reconciliation", "history", "historical-sales", "leads", "sales", "create", "tags", "access-review", "offers", "registry"}:
            query["view"] = view
        for key in ("tab", "filter", "status", "category", "from", "back", "q", "buyer_kind", "product_code", "offset",
                    "tag_id", "first_seen_from", "first_seen_to", "masterclass_access", "accompaniment_status",
                    "date_from", "date_to", "amount_kind", "snapshot_at"):
            value = request.query_params.get(key)
            if value is not None and (value or (view == "tags" and key == "status")) and len(value) <= (1500 if key == "back" else 255):
                query[key] = value
        if query:
            target += "?" + urlencode(query)
        return RedirectResponse("/admin?" + urlencode({"next": target}), status_code=303, headers=HEADERS)
    return admin_file("client-board/index.html", headers=HEADERS)


@router.get("/static/{name}")
def board_asset(
    name: Literal["app.js", "journeys.js", "chat.js", "course-progress.js", "lead-inbox.js", "styles.css", "reconciliation.js", "register.js", "register.css", "personal-offer.js", "personal-offer.css", "max-logo.png", "telegram-plane.svg", "manrope-cyrillic.woff2", "manrope-latin.woff2"],
    _: str = Depends(require_admin),
):
    paths = {
        "max-logo.png": STATIC / "max-logo.png",
        "telegram-plane.svg": STATIC / "intensive/assets/roadmap/telegram-plane.svg",
        "manrope-cyrillic.woff2": STATIC / "fonts/manrope-cyrillic-v1.woff2",
        "manrope-latin.woff2": STATIC / "fonts/manrope-latin-v1.woff2",
    }
    return FileResponse(paths.get(name, STATIC / "client-board" / name), headers=HEADERS)


@contextmanager
def followup_store(write=False):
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
                db.execute("CREATE TABLE IF NOT EXISTS client_board_archive (user_id TEXT PRIMARY KEY, archived_at TEXT NOT NULL)")
                db.execute("""CREATE TABLE IF NOT EXISTS client_board_tasks (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, label TEXT NOT NULL,
                    date TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0
                )""")
                db.execute("CREATE INDEX IF NOT EXISTS client_board_tasks_user ON client_board_tasks(user_id)")
                db.execute("CREATE TABLE IF NOT EXISTS client_board_ack (user_id TEXT NOT NULL, signal_key TEXT NOT NULL, PRIMARY KEY (user_id, signal_key))")
                db.execute("CREATE TABLE IF NOT EXISTS client_board_signal_log (user_id TEXT NOT NULL, signal_key TEXT NOT NULL, title TEXT NOT NULL, handled_at TEXT NOT NULL, PRIMARY KEY (user_id, signal_key))")
                db.execute("CREATE TABLE IF NOT EXISTS client_board_roster (user_id TEXT PRIMARY KEY, mode TEXT NOT NULL, telegram_username TEXT)")
                yield db
        else:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='client_board_tasks' AND type='table'").fetchone()
            yield db if exists else None


def saved_followups(user_id=None):
    with followup_store() as store:
        if store is None:
            return {}, {}
        restrict = " WHERE user_id = ?" if user_id else ""
        args = (str(user_id),) if user_id else ()
        tasks = defaultdict(list)
        for row in store.execute("SELECT * FROM client_board_tasks" + restrict + " ORDER BY date, id", args):
            tasks[row["user_id"]].append({"id": row["id"], "date": row["date"], "label": row["label"], "done": bool(row["done"])})
        archive = {row["user_id"]: datetime.fromisoformat(row["archived_at"])
                   for row in store.execute("SELECT * FROM client_board_archive" + restrict, args)}
        return tasks, archive


def genuine(p):
    raw = p.raw_payload if isinstance(p.raw_payload, dict) else {}
    integration = raw.get("integration")
    if not isinstance(integration, dict):
        integration = {}
    return (p.amount is not None and p.amount > 0 and not p.amount_is_estimated
            and not raw.get("test_mode") and not integration.get("test_mode")
            and p.price_entry_code != "robokassa.live.probe" and not raw.get("live_probe")
            and raw.get("success_kind") != "live_probe")


def paid_query():
    return (select(Payment, Product.code, Product.name)
            .outerjoin(Product, Product.id == Payment.product_id)
            .where(Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES), Payment.amount > 0))


def board_roster():
    path = storage_path()
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path, timeout=5)) as store:
        store.row_factory = sqlite3.Row
        if not store.execute(
            "SELECT 1 FROM sqlite_master WHERE name='client_board_roster'"
        ).fetchone():
            return {}
        return {UUID(row["user_id"]): (row["mode"], row["telegram_username"]) for row in store.execute(
            "SELECT user_id, mode, telegram_username FROM client_board_roster"
        )}


# Both accounts' exact Telegram identities are confirmed in PROJECT_IDENTITY.md.
BOARD_OWNER_TELEGRAM_IDS = ("446056103", "5677281049")


def board_owner_ids(db, telegram_ids=None):
    ids = telegram_owner_ids(db) if telegram_ids is None else set(telegram_ids)
    aliases_path = storage_path().with_name("crm-board-owner-emails.txt")
    try:
        aliases = aliases_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        aliases = []
    owner_emails = {ACCOUNT_MANAGER_EMAIL}
    owner_emails.update(address.strip().lower() for address in aliases if address.strip())
    ids.update(db.scalars(select(UserEmail.user_id).where(UserEmail.email_normalized.in_(owner_emails))))
    return ids


def telegram_owner_ids(db):
    ids = set(db.scalars(select(MessengerAccount.user_id).where(
        MessengerAccount.platform == "telegram", MessengerAccount.platform_user_id.in_(BOARD_OWNER_TELEGRAM_IDS),
    )))
    # Include linked records on both sides of a merge. The visible lead is the
    # surviving record, but older events may still refer to the original UUID.
    if ids:
        ancestors = select(User.id).where(User.id.in_(ids)).cte(recursive=True)
        ancestors = ancestors.union(
            select(User.merged_into_user_id).join(ancestors, User.id == ancestors.c.id)
            .where(User.merged_into_user_id.is_not(None))
        )
        related = select(ancestors.c.id).cte(recursive=True)
        related = related.union(
            select(User.id).join(related, User.merged_into_user_id == related.c.id)
        )
        ids.update(db.scalars(select(related.c.id)))
    return ids


def seed_buyers(db, user_id=None, roster=None):
    if roster is None:
        roster = board_roster()
    query = paid_query().join(User, User.id == Payment.user_id).where(
        Payment.paid_at.is_not(None), or_(Payment.paid_at >= START, Payment.user_id.in_(roster)),
        User.merged_into_user_id.is_(None), User.status == "active",
    )
    if user_id is not None:
        query = query.where(User.id == user_id)
    buyers = {}
    for payment, code, _ in db.execute(query.order_by(Payment.paid_at, Payment.id)):
        if genuine(payment):
            buyers[payment.user_id] = (aware(payment.paid_at), code, payment.id)
    if roster:
        confirmed = select(User.id).where(User.id.in_(roster), User.status == "active", User.merged_into_user_id.is_(None))
        if user_id is not None:
            confirmed = confirmed.where(User.id == user_id)
        for uid in db.scalars(confirmed):
            buyers.setdefault(uid, (START, None, None))
    return buyers


def grouped(db, query):
    groups = defaultdict(list)
    for row in db.scalars(query):
        groups[row.user_id].append(row)
    return groups


def eligible_user(db, user_id):
    if user_id not in seed_buyers(db, user_id):
        raise HTTPException(404, "Клиент не найден на доске", headers=HEADERS)
    return db.get(User, user_id)


def contact_payload(rows):
    contacts = {}
    for m in rows:
        key = {"telegram":"tg", "max":"max"}.get(m.platform)
        if not key or key in contacts:
            continue
        handle = (m.username or "").strip().lstrip("@")
        url = None
        if key == "tg" and re.fullmatch(r"[A-Za-z0-9_]{3,64}", handle):
            url = "https://t.me/" + handle
        if key == "max" and re.fullmatch(r"https://max\.ru/(?:u/|id)[A-Za-z0-9_-]+", handle):
            url = handle
        contacts[key] = {"url": url, "id": m.platform_user_id}
    return contacts


def actual_dqs_dates(dqs):
    if not dqs or not dqs.start_date:
        return []
    try:
        start = date.fromisoformat(dqs.start_date)
    except ValueError:
        return []
    days = []
    for key, entry in (dqs.days or {}).items():
        if not (len(key) <= 3 and key.isdecimal() and 1 <= int(key) <= min(365, (date.max - start).days + 1) and isinstance(entry, dict)):
            continue
        portions = entry.get("p")
        if isinstance(portions, list) and any(isinstance(v, (int, float)) and v > 0 for v in portions):
            days.append((start + timedelta(days=int(key)-1)).isoformat())
    return sorted(days)

def acknowledged_signals():
    with followup_store() as store:
        if store is None or not store.execute(
            "SELECT 1 FROM sqlite_master WHERE name='client_board_ack'"
        ).fetchone():
            return set()
        return {(row["user_id"], row["signal_key"]) for row in store.execute(
            "SELECT user_id, signal_key FROM client_board_ack"
        )}


def signal_history():
    result = defaultdict(list)
    with followup_store() as store:
        if store is not None and store.execute(
            "SELECT 1 FROM sqlite_master WHERE name='client_board_signal_log'"
        ).fetchone():
            for row in store.execute(
                "SELECT user_id, title, handled_at FROM client_board_signal_log ORDER BY handled_at DESC"
            ):
                if len(result[row["user_id"]]) < 30:
                    result[row["user_id"]].append({"title": row["title"], "date": row["handled_at"]})
    return result


def payment_notifications(db, eligible_ids):
    labels = {
        EVENT_PAID: "Оплата получена", EVENT_FAILED: "Ошибка оплаты",
        EVENT_UNFINISHED: "Оплата не завершена", EVENT_SUBSCRIPTION_CANCELLED: "Подписка отменена",
    }
    query = select(OwnerPaymentNotification, Payment).join(
        Payment, Payment.id == OwnerPaymentNotification.payment_id
    ).where(
        Payment.user_id.in_(eligible_ids), OwnerPaymentNotification.event_kind.in_(labels),
        OwnerPaymentNotification.created_at >= START,
    ).order_by(OwnerPaymentNotification.created_at.desc()).limit(50)
    return [
        {"id": str(row.id), "user": str(payment.user_id), "title": labels[row.event_kind],
         "product": payment.product_name_raw, "amount": float(payment.amount) if payment.amount else None,
         "currency": payment.currency, "at": local(row.created_at)}
        for row, payment in db.execute(query)
        if payment.price_entry_code != "robokassa.live.probe"
    ]


PAYMENT_PURPOSE_TITLE = "Уточнить назначение оплаты"


def payment_purpose_key(user_id: UUID, payment_id: UUID) -> str:
    return f"board:{user_id}:payment-purpose:{payment_id}"


@router.get("/api")
def dashboard(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    roster = board_roster()
    visible_owners = telegram_owner_ids(db)
    excluded_ids = board_owner_ids(db, visible_owners)
    buyers = {uid: value for uid, value in seed_buyers(db, roster=roster).items() if uid not in excluded_ids}
    lead_count = count_board_leads(db, (excluded_ids - visible_owners) | buyers.keys(), visible_owners)
    if not buyers:
        return reply({"clients": [], "leadCount": lead_count, "paymentNotifications": [], "today": datetime.now(MOSCOW).date().isoformat()})
    ids = list(buyers)
    users = db.scalars(select(User).where(User.id.in_(ids))).all()
    emails = grouped(db, select(UserEmail).where(UserEmail.user_id.in_(ids)).order_by(UserEmail.is_primary.desc()))
    payments = defaultdict(list)
    for p, code, name in db.execute(paid_query().where(Payment.user_id.in_(ids))):
        if genuine(p):
            payments[p.user_id].append((p, code))
    contact = grouped(db, select(MessengerAccount).where(MessengerAccount.user_id.in_(ids)).order_by(
        MessengerAccount.is_deliverable.desc(), MessengerAccount.is_preferred.desc(), MessengerAccount.created_at.desc()
    ))
    progress = grouped(db, select(MasterclassDayProgress).where(MasterclassDayProgress.user_id.in_(ids)))
    steps = dict(db.execute(select(MasterclassStepProgress.user_id, func.max(MasterclassStepProgress.completed_at))
                            .where(MasterclassStepProgress.user_id.in_(ids)).group_by(MasterclassStepProgress.user_id)).all())
    subscription = grouped(db, select(RecurringSubscription).where(
        RecurringSubscription.user_id.in_(ids), RecurringSubscription.status.in_(("active", "charging", "cancelled")),
        RecurringSubscription.price_entry_code == COACHING_MONTHLY,
    ).order_by(RecurringSubscription.current_period_end.desc().nullslast()))
    tasks, archive = saved_followups()
    today = datetime.now(MOSCOW).date()
    now = datetime.now(timezone.utc)
    consulted = consulted_user_ids(ids)
    consultations = client_consultations()
    reminders = client_reminders()
    completed_course_ids = set(db.scalars(select(MasterclassEvent.user_id).where(
        MasterclassEvent.user_id.in_(ids), MasterclassEvent.event_type == "masterclass_completed",
    ).distinct()))
    acknowledged = acknowledged_signals()
    handled = signal_history()
    first_course_purchase = {
        uid: min(course_paid)
        for uid, rows in payments.items()
        if (course_paid := [aware(p.paid_at) for p, code in rows if p.paid_at and code and code.startswith("MASTERCLASS_")])
    }
    milestones = milestone_notifications(db, first_course_purchase, now=now)
    result = []
    for user in users:
        u = user.id
        uid = str(u)
        latest, latest_product, latest_payment_id = buyers[u]
        user_payments = payments[u]
        exact_rubles = sum((p.amount for p, _ in user_payments if p.currency == "RUB"), Decimal())
        days = progress[u]
        current = max((x.day_number for x in days), default=0)
        finished = sum(x.completed_at is not None for x in days)
        learning = max((aware(x.first_opened_at) for x in days), default=None)
        if steps.get(u):
            learning = max(learning or aware(steps[u]), aware(steps[u]))
        mk = next((code for p, code in sorted(user_payments, key=lambda x: aware(x[0].paid_at or x[0].created_at), reverse=True)
                   if code and code.startswith("MASTERCLASS_")), None)
        support = next((sub for sub in subscription[u] if sub.current_period_end and aware(sub.current_period_end)>now), None)
        service_mode, telegram = roster.get(u, (None, None))
        coaching = service_mode == "coaching" or bool(support)
        course_finished = u in completed_course_ids or finished >= 20
        user_tasks = sorted(tasks.get(uid, []) + reminders.get(u, []), key=lambda task: (task["date"], task["id"]))
        status = "Сопровождение" if coaching else "Курс завершён" if course_finished else (
            "Мастер-класс" if service_mode == "masterclass" else
            "С консультацией" if mk == "MASTERCLASS_CONSULT" else "С обсуждениями" if mk == "MASTERCLASS_RECIPES" else
            "Самостоятельно" if mk else "Клиент")
        archived = uid in archive and latest <= archive[uid]
        phase = "inactive" if archived else (
            "coaching" if coaching else "before-consult" if u not in consulted else "current"
        )
        candidates = list(milestones.get(u, []))
        if latest_payment_id is not None and latest_product is None and not coaching:
            candidates.append({
                "id": payment_purpose_key(u, latest_payment_id),
                "title": PAYMENT_PURPOSE_TITLE,
                "kind": "payment",
                "reason": "У подтверждённой оплаты нет привязки к продукту.",
                "question": "Проверьте, о каком продукте или услуге договорились с клиентом.",
                "at": local(latest),
            })
        user_milestones = [row for row in candidates if (uid, row["id"]) not in acknowledged]
        if archived:
            user_milestones = []
        elif course_finished and not (coaching or user_milestones or any(not t["done"] for t in user_tasks)):
            phase = "inactive"
        channel_contacts = contact_payload(contact[u])
        if "tg" not in channel_contacts and telegram and re.fullmatch(r"[a-zA-Z0-9_]{5,32}", telegram):
            channel_contacts["tg"] = {"url": "https://t.me/" + telegram, "id": None}
        result.append({
            "coaching": coaching, "email": emails[u][0].email_normalized if emails[u] else None,
            "phase": phase, "milestones": user_milestones, "handledMilestones": handled.get(uid, []), "consultations": consultations.get(u, []),
            "id": uid, "name": user.display_name or (emails[u][0].email_normalized if emails[u] else "Клиент без имени"),
            "day": current, "done": finished, "state": status, "last": local(learning),
            "tone": "gold" if phase == "before-consult" else "green" if phase == "coaching" else "gray",
            "total": float(exact_rubles), "contacts": channel_contacts, "tasks": user_tasks,
            "signals": [], "archived": archived,
            "latest": latest.isoformat(), "course": service_mode == "masterclass" or bool(mk) or bool(days), "courseFinished": course_finished,
        })
    result.sort(key=lambda x: (not x["archived"], any(not y["done"] for y in x["tasks"]) or bool(x["signals"] or x["milestones"]), x["latest"]), reverse=True)
    return reply({"clients": result, "leadCount": lead_count, "paymentNotifications": payment_notifications(db, ids), "today": today.isoformat()})


LEAD_STAGES = (
    (("intensive_masterclass_click",), "Перешёл к мастер-классу"),
    (("intensive_onepage_end",), "Дошёл до конца статьи"),
    (("intensive_onepage_open", "intensive_onepage_reading_start", "intensive_onepage_progress"), "Открыл статью"),
    (("intensive_day_1_open", "day_1_open", "intensive_main_open", "intensive_home_open"), "Открыл интенсив"),
    (("site_home_open", "homepage_observation"), "Открыл главную"),
)
LEAD_EVENT_TYPES = {event for events, _ in LEAD_STAGES for event in events}


def roster_lead_exclusions(db):
    roster = board_roster()
    return set(db.scalars(select(User.id).where(
        User.id.in_(roster), User.status == "active", User.merged_into_user_id.is_(None),
    ))) if roster else set()


def handled_incoming(keys):
    if not keys:
        return set()
    with followup_store() as store:
        if store is None or not store.execute(
            "SELECT 1 FROM sqlite_master WHERE name='client_board_ack'"
        ).fetchone():
            return set()
        placeholders = ",".join("?" for _ in keys)
        return {row["signal_key"] for row in store.execute(
            f"SELECT signal_key FROM client_board_ack WHERE signal_key IN ({placeholders})", keys,
        )}


@router.get("/api/lead-inbox")
def board_lead_inbox(
    before_at: datetime | None = None, before_id: UUID | None = None,
    _: str = Depends(require_admin), db: Session = Depends(get_db),
):
    if (before_at is None) != (before_id is None):
        raise HTTPException(422, "Нужны дата и номер сообщения для следующей страницы", headers=HEADERS)
    exclusions = board_owner_ids(db) | roster_lead_exclusions(db)
    before = (aware(before_at), before_id) if before_id is not None else None
    rows, cursor = lead_incoming_page(db, exclusions, handled_incoming, before)
    for row in rows:
        row["received_at"] = local(row["received_at"])
    return reply({
        "rows": rows,
        "next": {"before_at": aware(cursor[0]).isoformat(), "before_id": cursor[1]} if cursor else None,
    })


@router.post("/api/lead-inbox/{message_id}/handled")
def board_handle_lead_incoming(
    message_id: UUID, request: Request, _: str = Depends(require_admin), db: Session = Depends(get_db),
):
    require_board_write(request)
    exclusions = board_owner_ids(db) | roster_lead_exclusions(db)
    user_id = lead_incoming_owner(db, message_id, exclusions)
    if user_id is None:
        raise HTTPException(404, "Входящее сообщение лида не найдено", headers=HEADERS)
    key = message_signal_key(message_id)
    with followup_store(write=True) as store:
        inserted = store.execute(
            "INSERT INTO client_board_ack (user_id, signal_key) SELECT ?, ? "
            "WHERE NOT EXISTS (SELECT 1 FROM client_board_ack WHERE signal_key = ?)",
            (str(user_id), key, key),
        )
        if inserted.rowcount:
            store.execute("INSERT INTO client_board_signal_log VALUES (?,?,?,?)", (
                str(user_id), key, INBOX_TITLE, datetime.now(MOSCOW).isoformat(),
            ))
    return reply({"ok": True})


@router.get("/api/leads")
def leads(
    q: str = "", buyer_kind: Literal["non_buyers", "all", "buyers"] = "non_buyers",
    limit: int = 26, offset: int = 0, product_code: str = "", tag_id: UUID | None = None,
    first_seen_from: date | None = None, first_seen_to: date | None = None,
    masterclass_access: bool | None = None, accompaniment_status: str = "all",
    _: str = Depends(require_admin), db: Session = Depends(get_db),
):
    roster_ids = roster_lead_exclusions(db)
    owner_ids = telegram_owner_ids(db)
    excluded_ids = board_owner_ids(db, owner_ids) - owner_ids
    if buyer_kind == "non_buyers":
        excluded_ids.update(roster_ids - owner_ids)
    rows = list_users(
        db, query=q[:255], buyer_kind=buyer_kind, limit=min(limit, 26), offset=offset,
        product_code=product_code, tag_id=tag_id, first_seen_from=first_seen_from, first_seen_to=first_seen_to,
        masterclass_access=masterclass_access, accompaniment_status=accompaniment_status,
        include_historical=True, compact=True, board_leads=True, excluded_ids=excluded_ids,
        board_owner_ids=owner_ids,
    )
    person_ids = [UUID(row["id"]) for row in rows]
    contacts = grouped(db, select(MessengerAccount).where(MessengerAccount.user_id.in_(person_ids)).order_by(
        MessengerAccount.is_deliverable.desc(), MessengerAccount.is_preferred.desc(), MessengerAccount.created_at.desc(),
    ))
    stages = defaultdict(set)
    if person_ids:
        for uid, event_type in db.execute(select(
            TelegramTrackingEvent.user_id, TelegramTrackingEvent.event_type,
        ).where(
            TelegramTrackingEvent.user_id.in_(person_ids), TelegramTrackingEvent.event_type.in_(LEAD_EVENT_TYPES),
        ).distinct()):
            stages[uid].add(event_type)
        for uid, event_type in db.execute(select(CourseEvent.user_id, CourseEvent.event_type).where(
            CourseEvent.user_id.in_(person_ids), CourseEvent.course_code == "intensive",
            CourseEvent.event_type.in_(LEAD_EVENT_TYPES),
        ).distinct()):
            stages[uid].add(event_type)
    for row, uid in zip(rows, person_ids):
        row["owner"] = uid in owner_ids
        row["buyer"] = row["buyer"] or uid in roster_ids
        row["contacts"] = contact_payload(contacts[uid])
        row["subscriptions"] = {}
        for messenger in contacts[uid]:
            if messenger.platform in ("telegram", "max"):
                row["subscriptions"].setdefault(messenger.platform, messenger.subscription_status)
        first_start = row["first_bot_start"]
        row["first_bot_start"] = local(first_start)
        row["stage"] = next(
            (label for kinds, label in LEAD_STAGES if stages[uid].intersection(kinds)),
            "Вошёл в бот" if first_start else "Этап не зафиксирован",
        )
    return reply(rows)


@router.get("/api/{user_id}")
def card(user_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    user = eligible_user(db, user_id)
    now = datetime.now(timezone.utc)
    payments = [{"title": name or p.product_name_raw, "date": local(p.paid_at), "amount": float(p.amount), "currency": p.currency}
                for p, _, name in db.execute(paid_query().where(Payment.user_id == user_id)
                    .order_by(Payment.paid_at.desc().nullslast(), Payment.created_at.desc())) if genuine(p)]
    grants = db.execute(select(Resource.code, Resource.name, UserAccess.expires_at).join(
        UserAccess, UserAccess.resource_id == Resource.id,
    ).where(UserAccess.user_id == user_id, UserAccess.revoked_at.is_(None), UserAccess.paused_at.is_(None),
            Resource.status == "active", Resource.code.startswith("ACCESS_"),
            (UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now)))
        .order_by(Resource.code, UserAccess.expires_at.desc().nullsfirst())).all()
    bought = {}
    for code, name, end in grants:
        bought.setdefault(code, {"title": name, "expires":local(end)})
    sub = db.scalar(select(RecurringSubscription).where(
        RecurringSubscription.user_id == user_id, RecurringSubscription.price_entry_code == COACHING_MONTHLY,
        RecurringSubscription.status.in_(("active", "charging", "cancelled")), RecurringSubscription.current_period_end > now,
    ).order_by(RecurringSubscription.current_period_end.desc()))
    days = db.scalars(select(MasterclassDayProgress).where(MasterclassDayProgress.user_id == user_id)).all()
    progress = {d.day_number:d for d in days}
    completed = set(db.scalars(select(MasterclassStepProgress.step_id).where(
        MasterclassStepProgress.user_id == user_id, MasterclassStepProgress.completed_at.is_not(None),
    )))
    active_codes = set(bought)
    masterclass = "ACCESS_MASTERCLASS"
    open_course_codes = [
        code for code in COURSE_RESOURCE_CODES
        if course_resource(active_codes, code) in active_codes
        and course_entry_unlocked(db, user_id, code)
        and (code != masterclass or course_day_can_open(db, user_id, 1, now)[0])
    ]
    course = course_resource(active_codes, masterclass) in active_codes or bool(days)
    day_payload = []
    if course:
        for n, day in course_context_for_member(db, user_id).days.items():
            if day.get("accessDenied"):
                continue
            row = progress.get(n)
            items = [{"title": s.get("title"), "done": s["id"] in completed}
                     for s in day.get("steps", []) if not s.get("hidden") and s.get("id") and s.get("title")]
            unlocked = bool(row) or course_day_can_open(db, user_id, n, now)[0]
            stage = "complete" if row and row.completed_at else (
                "late" if now - aware(row.first_opened_at) >= timedelta(hours=48) else "started"
            ) if row else "open" if unlocked else "locked"
            day_payload.append({"stage":stage,"number":n, "title":day.get("title"), "opened":bool(row), "unlocked":unlocked,
                                "done":bool(row and row.completed_at), "items":items,
                                "opened_at":local(row.first_opened_at) if row else None,
                                "completed_at":local(row.completed_at) if row else None})
    seen = [{"title":o.title, "amount":float(o.amount), "date":local(o.created_at), "note":o.status}
            for o in db.scalars(select(OfferCheckout).where(OfferCheckout.user_id == user_id)
                                .order_by(OfferCheckout.created_at.desc()).limit(12))]
    notes = [
        {"id": str(n.id), "date": local(n.created_at), "body": readable_note(n.body),
         "editable": not n.body.startswith(TRAINING_NOTE_PREFIX)}
        for n in db.scalars(select(ClientNote).where(ClientNote.user_id == user_id)
                            .order_by(ClientNote.created_at.desc(), ClientNote.id).limit(30))
    ]
    dates = actual_dqs_dates(db.scalar(select(DqsState).where(DqsState.user_id==user_id)))
    activity = db.scalar(select(func.max(AccountSession.last_seen_at)).where(AccountSession.user_id == user_id))
    return reply({
        "payments":payments, "bought":list(bought.values()), "days":day_payload, "openCourseCodes":open_course_codes,
        "support":bool(sub), "supportUntil":local(sub.current_period_end) if sub else None,
        "next":local(sub.next_charge_at) if sub and sub.status != "cancelled" else None,
        "nextAmount":float(sub.amount) if sub and sub.status != "cancelled" and sub.next_charge_at else None,
        "seen":seen, "notes":notes,
        "dqsLast":dates[-1] if dates else None, "dqsWeek":sum((now.astimezone(MOSCOW).date()-timedelta(days=6)).isoformat() <= x <= now.astimezone(MOSCOW).date().isoformat() for x in dates),
        "activity":local(activity),
        "historicalSources": evidence_for(db, user_id),
        "canClose": bool(day_payload) and all(day["done"] for day in day_payload) and not sub
        and set(bought) <= {"ACCESS_MASTERCLASS", "ACCESS_DQS"}
        and len(payments) == 1,
    })



@router.get("/api/{user_id}/current-offers")
def board_current_offers(user_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None or user.status != "active" or user.merged_into_user_id is not None:
        raise HTTPException(404, "Карточка не найдена")
    if review_blocks_access(user):
        return reply({"offers": [], "reason": "Доступы клиента на сверке. Предложения в ЛК скрыты."})
    from app.loyalty_offers import eligible as loyalty_eligible, status_payload, stored_window, window_for

    owned = active_resource_codes(db, user_id)
    loyalty = window_for(db, user, include_pending=True)
    loyalty_state = status_payload(stored_window(db, user.id))
    offer = None if loyalty else confirmed_offer_payload(db, user, owned)
    reason = "Срок начнётся при первом входе клиента в ЛК." if loyalty and loyalty.status == "pending" else None
    if offer is None:
        access = course_resource(owned, "ACCESS_MASTERCLASS")
        if access not in owned:
            return reply({"offers": [], "reason": "Нет действующего доступа к Мастер-классу."})
        if not loyalty and not course_start_is_open(db, user_id, access):
            return reply({"offers": [], "reason": "Условия для открытия Мастер-класса ещё не выполнены."})
        first_day = db.scalar(select(MasterclassDayProgress.id).where(
            MasterclassDayProgress.user_id == user_id, MasterclassDayProgress.day_number == 1,
        ))
        if first_day is None and not loyalty:
            reason = "Первый день ещё не открыт. Стартовая скидка по первому дню не запущена."
        try:
            offer = build_offers(
                db, user, "offers-hub", use_pricing_catalog=get_settings().pricing_catalog_enabled,
                readonly=True, include_catalog_content=False, loyalty_preview=True,
            )
        except HTTPException as error:
            if error.status_code not in (403, 409, 503):
                raise
            return reply({"offers": [], "reason": "Предложения пока недоступны."})

    sources = [offer]
    seen = set()
    cards = []
    focus_products = offer.get("focusable_product_codes", [])
    hide_consultation = "consultation" in focus_products and consultation_followup_status(
        user_id, purchased_products(db, user_id),
    )
    for focus in focus_products:
        if focus == "consultation" and hide_consultation:
            continue
        try:
            sources.append(build_offers(
                db, user, "offers-hub", focus_product_code=focus,
                use_pricing_catalog=get_settings().pricing_catalog_enabled, readonly=True, include_catalog_content=False, loyalty_preview=True,
            ))
        except HTTPException as error:
            if error.status_code not in (403, 409):
                raise
    for source in sources:
        for item in source["offers"]:
            if hide_consultation and item.get("code") == "single:consultation":
                continue
            key = (item.get("code") or item["title"], item["price"])
            if key in seen:
                continue
            seen.add(key)
            details = {detail["code"]: detail["name"] for detail in item.get("details", [])
                       if detail.get("code") and detail.get("name")}
            presentations = source.get("product_presentations") or {}
            components = [details.get(code) or presentations.get(code, {}).get("name") or code
                          for code in item.get("items", [])]
            if details and all(code.startswith("ACCESS_") for code in components):
                components = list(details.values())
            cards.append({
                "title": item["title"], "amount": item["price"], "items": components,
                "package": item.get("composition") == "bundle" or len(components) > 1,
                "expires": None if loyalty and item.get("code") == "single:consultation" else source.get("expires_at"),
                **({"final": True} if loyalty and item.get("code") == "single:consultation" else {}),
            })
    return reply({
        "offers": cards, "reason": reason if cards else reason or "Сейчас нет подходящих предложений.",
        "stage": offer.get("stage_name"), "final": reason is None and offer.get("stage") == "standard",
        "confirmed": bool(offer.get("confirmed_upgrade")),
        "personal_loyalty": loyalty_state, "can_assign_loyalty": loyalty_state is None and loyalty_eligible(db, user),
    })


def require_board_write(request):
    if request.headers.get("X-Client-Board-Request") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(403, "Требуется заголовок X-Client-Board-Request", headers=HEADERS)


class LoyaltyAssignmentIn(BaseModel):
    discussion_lifetime: StrictBool = False


@router.post("/api/{user_id}/personal-loyalty")
def board_assign_loyalty(user_id: UUID, request: Request, body: LoyaltyAssignmentIn | None = None,
                         _: str = Depends(require_admin), db: Session = Depends(get_db)):
    from app.loyalty_offers import assign, status_payload

    require_board_write(request)
    if not get_settings().pricing_catalog_enabled:
        raise HTTPException(503, "Каталог цен недоступен")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Карточка не найдена")
    row = assign(db, user, discussion_lifetime=body.discussion_lifetime if body else False)
    db.commit()
    return reply({"personal_loyalty": status_payload(row)})


@router.get("/api/{user_id}/course-progress")
def board_course_progress(user_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(404, "Карточка не найдена", headers=HEADERS)
    return reply({"user_id": str(user_id), "courses": board_course_history(db, user, datetime.now(timezone.utc))})


def access_matrix_payload(db: Session, user_id: UUID) -> dict:
    return {
        "courses": course_access_states(db, user_id),
        "apps": {code: application_matrix_state(db, user_id, code) for code in APP_CODES},
    }


def access_matrix_user(db: Session, user_id: UUID, *, lock: bool = False) -> User:
    query = select(User).where(User.id == user_id, User.merged_into_user_id.is_(None))
    user = db.scalar(query.with_for_update() if lock else query)
    if user is None or user_id in board_owner_ids(db):
        raise HTTPException(404, "Клиент не найден на доске", headers=HEADERS)
    return user


@router.get("/api/{user_id}/accesses")
def board_accesses(user_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    access_matrix_user(db, user_id)
    return reply(access_matrix_payload(db, user_id))


@router.post("/api/{user_id}/accesses")
def board_update_access(user_id: UUID, value: MatrixChange, request: Request,
                        admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    require_board_write(request)
    access_matrix_user(db, user_id, lock=True)
    try:
        if value.code in APP_CODES and value.level <= 2:
            set_application_matrix_cell(db, user_id, value.code, level=value.level, enabled=value.enabled, admin=admin)
        elif value.code in COURSE_RESOURCE_CODES:
            current = next(course for course in course_access_states(db, user_id) if course["resource_code"] == value.code)
            if not current["available"]:
                raise ValueError("course_unavailable")
            # Update from fresh state so a click in one row cannot overwrite another row's changes.
            new = {}
            for rank, field in enumerate(("entitled", "start_open", "all_lessons_open"), 1):
                cascades = rank <= value.level if value.enabled else rank >= value.level
                new[field] = value.enabled if cascades else current[field]
            if any(current[field] != enabled for field, enabled in new.items()):
                update_course_access_state(db, user_id, value.code, admin=admin, **new)
        else:
            raise ValueError("unknown_access_cell")
    except ValueError as exc:
        db.rollback()
        messages = {
            "application_right_is_inherited": "Право получено вместе с продуктом. В этой строке его нельзя снять.",
            "application_start_is_automatic": "Приложение открыто по правилам продукта.",
            "application_requires_current_masterclass": "Для DQS нужен доступ к текущему Мастер-классу.",
            "application_resource_not_found": "Приложение сейчас недоступно.",
            "course_unavailable": "Курс сейчас недоступен.",
        }
        raise HTTPException(422, messages.get(str(exc), "Не удалось изменить доступ"), headers=HEADERS) from exc
    return reply(access_matrix_payload(db, user_id))


@router.get("/api/{user_id}/materials")
def board_materials(user_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    eligible_user(db, user_id)
    return reply(saved_materials(user_id))


@router.get("/api/{user_id}/materials/{record_id}")
def board_material(user_id: UUID, record_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    eligible_user(db, user_id)
    return reply(get_material(user_id, record_id))


@router.post("/api/{user_id}/materials/{record_id}/summary")
async def board_save_summary(user_id: UUID, record_id: UUID, request: Request,
                             admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    require_board_write(request)
    eligible_user(db, user_id)
    value = await parse_material_request(request, MaterialSummary)
    return reply(update_material_summary(user_id, record_id, value, admin))


async def bounded_request_body(request, limit):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise HTTPException(413, "Материал слишком большой", headers=HEADERS)
        raw.extend(chunk)
    return raw


async def parse_material_request(request, model):
    raw = await bounded_request_body(request, 2 * 1024 * 1024)
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "Проверьте вид, название, дату и размер материала", headers=HEADERS) from None


@router.get("/api/{user_id}/materials/{record_id}/audio")
def board_audio(user_id: UUID, record_id: UUID, _: str = Depends(require_admin), db: Session = Depends(get_db)):
    eligible_user(db, user_id)
    meta, original = get_audio(user_id, record_id)
    filename = quote(meta["filename"], safe="")
    return Response(original, media_type="application/octet-stream", headers={
        **HEADERS, "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
        "X-Content-Type-Options": "nosniff",
    })


@router.post("/api/{user_id}/materials/audio")
async def board_save_audio(user_id: UUID, request: Request,
                           admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    require_board_write(request)
    eligible_user(db, user_id)
    encoded_name = request.headers.get("X-Client-Board-Filename", "")
    if len(encoded_name) > 1024:
        raise HTTPException(422, "Имя файла слишком длинное", headers=HEADERS)
    filename = unquote(encoded_name)
    raw = await bounded_request_body(request, MAX_AUDIO_BYTES)
    return reply(await run_in_threadpool(save_audio, user_id, filename, bytes(raw), admin))


@router.post("/api/{user_id}/materials")
async def board_save_material(user_id: UUID, request: Request,
                              admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    require_board_write(request)
    eligible_user(db, user_id)
    value = await parse_material_request(request, MaterialInput)
    return reply(save_material(user_id, value, admin))


@router.post("/api/{user_id}")
def change(user_id: UUID, value: Change, request: Request,
           admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    require_board_write(request)
    user = eligible_user(db, user_id)
    uid = str(user_id)
    if value.action == "note":
        if not value.label or not value.body:
            raise HTTPException(422, "Нужны тема и текст заметки", headers=HEADERS)
        add_note(db, user_id, value.label + "\n" + value.body, admin)
        return reply({"ok": True})
    if value.action == "schedule":
        if not value.date:
            raise HTTPException(422, "Нужна дата консультации", headers=HEADERS)
        return reply(schedule_consultation(user_id, user.display_name, value.date,
                                           time=value.time, duration=value.duration))
    if value.action == "remind":
        if not value.label or not value.date:
            raise HTTPException(422, "Нужны дата и текст напоминания", headers=HEADERS)
        schedule_reminder(user_id, value.label, value.date)
        return reply({"ok": True})
    if value.action in {"done", "reschedule"} and value.id:
        if value.action == "reschedule" and not value.date:
            raise HTTPException(422, "Нужна новая дата", headers=HEADERS)
        if change_reminder(user_id, value.id, done=True if value.action == "done" else None,
                           date=value.date if value.action == "reschedule" else None):
            return reply({"ok": True})
    label = value.label
    if value.action == "ack":
        if value.key and value.key.startswith(f"board:{uid}:payment-purpose:"):
            latest = seed_buyers(db, user_id).get(user_id)
            if not latest or latest[2] is None or latest[1] is not None or value.key != payment_purpose_key(user_id, latest[2]):
                raise HTTPException(422, "Это уведомление уже неактуально", headers=HEADERS)
            label = PAYMENT_PURPOSE_TITLE
        elif not value.key or not value.key.startswith(f"course:{uid}:"):
            raise HTTPException(422, "Неизвестное уведомление", headers=HEADERS)
    with followup_store(write=True) as store:
        if value.action == "ack":
            store.execute("INSERT OR IGNORE INTO client_board_ack VALUES (?,?)", (uid, value.key))
            if label:
                store.execute("INSERT OR IGNORE INTO client_board_signal_log VALUES (?,?,?,?)",
                              (uid, value.key, label, datetime.now(MOSCOW).isoformat()))
        elif value.action == "archive":
            store.execute("INSERT OR REPLACE INTO client_board_archive VALUES (?,?)", (uid, datetime.now(timezone.utc).isoformat()))
        elif value.action == "restore":
            store.execute("DELETE FROM client_board_archive WHERE user_id=?", (uid,))
        else:
            if value.id is None or value.action=="reschedule" and value.date is None:
                raise HTTPException(422, "Нужны напоминание и дата", headers=HEADERS)
            if value.action == "done":
                updated=store.execute("UPDATE client_board_tasks SET done=1 WHERE id=? AND user_id=?", (str(value.id),uid))
            else:
                updated=store.execute("UPDATE client_board_tasks SET date=? WHERE id=? AND user_id=?",
                                      (value.date.isoformat(),str(value.id),uid))
            if updated.rowcount != 1:
                raise HTTPException(404, "Напоминание не найдено", headers=HEADERS)
    return reply({"ok": True})

