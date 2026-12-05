from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from datetime import date as CalendarDate
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import admin_identity, require_admin, security
from app.config import get_settings
from app.course_structure_service import course_context_for_user
from app.crm_service import add_note
from app.database import get_db
from app.legacy_upgrade_service import confirmed_offer_payload
from app.masterclass_routes import build_offers, course_context_for_member, purchased_group_start
from app.models import (
    AccountSession, ClientNote, DqsState, MasterclassDayProgress, MasterclassEvent,
    MasterclassStepProgress, MessengerAccount, OfferCheckout, Payment, Product,
    RecurringSubscription, Resource, User, UserAccess, UserEmail,
)
from app.payment_metrics import COACHING_MONTHLY, CONFIRMED_PAYMENT_STATUSES
from app.timeboard import HEADERS, storage_path

router = APIRouter(prefix="/admin/client-board", include_in_schema=False)
STATIC = Path(__file__).parent / "static"
MOSCOW = ZoneInfo("Europe/Moscow")
START = datetime(2026, 12, 4, 17, 41, 55, tzinfo=timezone.utc)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class Change(BaseModel):
    action: Literal["note", "remind", "done", "reschedule", "archive", "restore"]
    label: Text | None = None
    body: Text | None = None
    date: CalendarDate | None = None
    id: UUID | None = None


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
        return RedirectResponse("/admin?next=/admin/client-board/", status_code=303, headers=HEADERS)
    return FileResponse(STATIC / "client-board" / "index.html", headers=HEADERS)


@router.get("/static/{name}")
def board_asset(
    name: Literal["app.js", "styles.css", "max-logo.png", "telegram-plane.svg", "manrope-cyrillic.woff2", "manrope-latin.woff2"],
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


def seed_buyers(db, user_id=None):
    query = paid_query().join(User, User.id == Payment.user_id).where(
        Payment.paid_at >= START, User.merged_into_user_id.is_(None), User.status == "active",
    )
    if user_id is not None:
        query = query.where(User.id == user_id)
    buyers = {}
    for payment, code, _ in db.execute(query.order_by(Payment.paid_at, Payment.id)):
        if genuine(payment):
            buyers[payment.user_id] = (aware(payment.paid_at), code)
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

@router.get("/api")
def dashboard(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    buyers = seed_buyers(db)
    if not buyers:
        return reply({"clients": [], "today": datetime.now(MOSCOW).date().isoformat()})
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
    reveal = dict(db.execute(select(MasterclassEvent.user_id, func.min(MasterclassEvent.occurred_at)).where(
        MasterclassEvent.user_id.in_(ids), MasterclassEvent.event_type == "app_revealed_dqs",
    ).group_by(MasterclassEvent.user_id)).all())
    dqs = {x.user_id:x for x in db.scalars(select(DqsState).where(DqsState.user_id.in_(ids)))}
    tasks, archive = saved_followups()
    today = datetime.now(MOSCOW).date()
    now = datetime.now(timezone.utc)
    result = []
    for user in users:
        u = user.id
        uid = str(u)
        latest, _ = buyers[u]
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
        signals = []
        if mk:
            first_paid = min((aware(p.paid_at) for p, code in user_payments if p.paid_at and code and code.startswith("MASTERCLASS_")), default=latest)
            start = purchased_group_start(db, u, now) if not current else None
            if not current and now - max(first_paid, start or first_paid) >= timedelta(hours=24):
                signals.append("Не открыл первый день")
            if learning and finished < 20 and now-learning >= timedelta(hours=72):
                signals.append("Пауза в прохождении")
            if reveal.get(u) and not actual_dqs_dates(dqs.get(u)) and now-aware(reveal[u]) >= timedelta(hours=48):
                signals.append("Нет первой записи DQS")
        if not mk and buyers[u][1] is None:
            signals.append("Уточнить назначение оплаты")
        status = "Сопровождение" if support else "Курс завершён" if finished >= 20 else (
            "С консультацией" if mk == "MASTERCLASS_CONSULT" else "С обсуждениями" if mk == "MASTERCLASS_RECIPES" else
            "Самостоятельно" if mk else "Оплата подтверждена")
        result.append({
            "id": uid, "name": user.display_name or (emails[u][0].email_normalized if emails[u] else "Клиент без имени"),
            "day": current, "done": finished, "state": status, "last": local(learning),
            "tone": "gold" if signals else "green" if support else "blue",
            "total": float(exact_rubles), "contacts": contact_payload(contact[u]), "tasks": tasks.get(uid, []),
            "signals": signals, "archived": uid in archive and latest <= archive[uid],
            "latest": latest.isoformat(), "course": bool(mk),
        })
    result.sort(key=lambda x: (not x["archived"], any(not y["done"] for y in x["tasks"]) or bool(x["signals"]), x["latest"]), reverse=True)
    return reply({"clients": result, "today": today.isoformat()})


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
    course = "ACCESS_MASTERCLASS" in bought or bool(days)
    day_payload = []
    if course:
        for n, day in course_context_for_member(db, user_id).days.items():
            if day.get("accessDenied"):
                continue
            row = progress.get(n)
            items = [{"title": s.get("title"), "done": s["id"] in completed}
                     for s in day.get("steps", []) if not s.get("hidden") and s.get("id") and s.get("title")]
            day_payload.append({"number":n, "title":day.get("title"), "opened":bool(row),
                                "done":bool(row and row.completed_at), "items":items})
    offers = []
    offer_state = "Нет подходящих предложений"
    personal = confirmed_offer_payload(db, user)
    if course or personal:
        try:
            offer = personal or build_offers(
                db, user, "offers-hub", use_pricing_catalog=get_settings().pricing_catalog_enabled, readonly=True,
            )
            offers = [{"title":o["title"], "amount":o["price"], "expires":offer.get("expires_at")} for o in offer["offers"]]
        except HTTPException as error:
            if error.status_code not in (403, 409, 503):
                raise
            offer_state = "Предложения пока недоступны"
    seen = [{"title":o.title, "amount":float(o.amount), "date":local(o.created_at), "note":o.status}
            for o in db.scalars(select(OfferCheckout).where(OfferCheckout.user_id == user_id)
                                .order_by(OfferCheckout.created_at.desc()).limit(12))]
    notes = [{"date":local(n.created_at), "body":n.body} for n in db.scalars(
        select(ClientNote).where(ClientNote.user_id==user_id).order_by(ClientNote.created_at.desc()).limit(30))]
    dates = actual_dqs_dates(db.scalar(select(DqsState).where(DqsState.user_id==user_id)))
    activity = db.scalar(select(func.max(AccountSession.last_seen_at)).where(AccountSession.user_id == user_id))
    return reply({
        "payments":payments, "bought":list(bought.values()), "days":day_payload,
        "support":bool(sub), "supportUntil":local(sub.current_period_end) if sub else None,
        "next":local(sub.next_charge_at) if sub and sub.status != "cancelled" else None,
        "nextAmount":float(sub.amount) if sub and sub.status != "cancelled" and sub.next_charge_at else None,
        "offers":offers, "offerState":offer_state, "seen":seen, "notes":notes,
        "dqsLast":dates[-1] if dates else None, "dqsWeek":sum((now.astimezone(MOSCOW).date()-timedelta(days=6)).isoformat() <= x <= now.astimezone(MOSCOW).date().isoformat() for x in dates),
        "activity":local(activity),
        "canClose": bool(day_payload) and all(day["done"] for day in day_payload) and not sub
        and set(bought) <= {"ACCESS_MASTERCLASS", "ACCESS_DQS"}
        and len(payments) == 1,
    })


@router.post("/api/{user_id}")
def change(user_id: UUID, value: Change, request: Request,
           admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    if request.headers.get("X-Client-Board-Request") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(403, "Требуется заголовок X-Client-Board-Request", headers=HEADERS)
    eligible_user(db, user_id)
    uid = str(user_id)
    if value.action == "note":
        if not value.label or not value.body:
            raise HTTPException(422, "Нужны тема и текст заметки", headers=HEADERS)
        add_note(db, user_id, value.label + "\n" + value.body, admin)
        return reply({"ok": True})
    with followup_store(write=True) as store:
        if value.action == "archive":
            store.execute("INSERT OR REPLACE INTO client_board_archive VALUES (?,?)", (uid, datetime.now(timezone.utc).isoformat()))
        elif value.action == "restore":
            store.execute("DELETE FROM client_board_archive WHERE user_id=?", (uid,))
        elif value.action == "remind":
            if not value.label or not value.date:
                raise HTTPException(422, "Нужны дата и текст напоминания", headers=HEADERS)
            store.execute("INSERT INTO client_board_tasks(id,user_id,label,date) VALUES (?,?,?,?)",
                          (str(uuid4()),uid,value.label,value.date.isoformat()))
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

