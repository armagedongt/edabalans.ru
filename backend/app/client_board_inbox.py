"""Read incoming bot messages for current leads without duplicating chat history."""

from sqlalchemy import DateTime, String, Uuid, and_, column, exists, inspect, or_, select, table
from sqlalchemy.orm import Session

from app.crm_history import paid_evidence
from app.models import LegacyImportRecord, Payment, User
from app.payment_metrics import CONFIRMED_PAYMENT_STATUSES


messages = table(
    "tg_manual_messages", column("id", String), column("contact_id", String),
    column("direction", String), column("status", String), column("body_source", String),
    column("created_at", DateTime(timezone=True)),
)
contacts = table(
    "tg_contacts", column("id", String), column("user_id", Uuid()), column("bot_instance_id", String),
)
bots = table("tg_bot_instances", column("id", String), column("code", String))
SOURCE_TABLES = (messages.name, contacts.name, bots.name)
INBOX_TITLE = "Входящее сообщение лида"
INBOX_PREFIX = "lead-inbox:"
PAGE_SIZE = 20
SCAN_SIZE = 100


def _incoming(exclusions):
    source = messages.join(contacts, contacts.c.id == messages.c.contact_id).join(
        bots, bots.c.id == contacts.c.bot_instance_id,
    )
    payment = exists(select(Payment.id).where(
        Payment.user_id == User.id, Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES),
    ))
    historical = exists(select(LegacyImportRecord.id).where(
        LegacyImportRecord.user_id == User.id, *paid_evidence(),
    ))
    return select(
        messages.c.id, messages.c.created_at, messages.c.body_source,
        User.id.label("user_id"), User.display_name, bots.c.code.label("bot_code"),
    ).select_from(source.join(User, User.id == contacts.c.user_id)).where(
        User.merged_into_user_id.is_(None), User.id.not_in(exclusions),
        messages.c.direction.in_(("in", "incoming")), messages.c.status == "received",
        ~payment, ~historical,
    )


def _source_available(db):
    inspector = inspect(db.connection())
    return all(inspector.has_table(name) for name in SOURCE_TABLES)


def message_signal_key(message_id):
    return INBOX_PREFIX + str(message_id)


def lead_incoming_page(db: Session, exclusions, read_handled, before=None):
    if not _source_available(db):
        return [], None
    query = _incoming(exclusions)
    if before:
        timestamp, message_id = before
        query = query.where(or_(
            messages.c.created_at < timestamp,
            and_(messages.c.created_at == timestamp, messages.c.id < str(message_id)),
        ))
    rows = db.execute(query.order_by(messages.c.created_at.desc(), messages.c.id.desc()).limit(SCAN_SIZE + 1)).all()
    handled = read_handled([message_signal_key(row.id) for row in rows[:SCAN_SIZE]])
    result = []
    for index, row in enumerate(rows[:SCAN_SIZE]):
        if message_signal_key(row.id) not in handled:
            result.append({
                "id": row.id, "user_id": str(row.user_id), "name": row.display_name,
                "platform": "max" if row.bot_code == "max" else "telegram",
                "preview": row.body_source[:420], "received_at": row.created_at,
            })
        if len(result) == PAGE_SIZE or index + 1 == SCAN_SIZE:
            cursor = (row.created_at, row.id) if index + 1 < len(rows) else None
            return result, cursor
    return result, None


def lead_incoming_owner(db: Session, message_id, exclusions):
    if not _source_available(db):
        return None
    row = db.execute(_incoming(exclusions).where(messages.c.id == str(message_id))).first()
    return row.user_id if row is not None else None
