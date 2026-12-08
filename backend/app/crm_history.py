"""Historical CRM evidence and the administrator's persistent review queue."""

import hashlib
import uuid
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.models import ImportBatch, LegacyImportRecord, User

EVIDENCE_SOURCE = "crm_reconciliation_evidence_v1"
ISSUE_SOURCE = "crm_reconciliation_issues_v1"
QUESTION_STATES = {"open", "deferred", "closed"}


def record_hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def serialize_evidence(row):
    payload = row.raw_payload or {}
    source_url = (payload.get("data") or {}).get("url")
    if isinstance(source_url, str):
        try:
            parts = urlsplit(source_url)
            if parts.scheme == "https" and parts.netloc in {"docs.google.com", "mail.google.com"}:
                return dict(payload, source_link=source_url)
        except ValueError:
            pass
    return payload


def evidence_for(db, user_id):
    return [
        serialize_evidence(row) for row in db.scalars(
            select(LegacyImportRecord).where(
                LegacyImportRecord.source == EVIDENCE_SOURCE, LegacyImportRecord.user_id == user_id,
            ).order_by(LegacyImportRecord.source_row_number, LegacyImportRecord.id)
        )
    ]


def unassigned_evidence(db, offset, limit):
    rows = list(db.scalars(select(LegacyImportRecord).where(
        LegacyImportRecord.source == EVIDENCE_SOURCE, LegacyImportRecord.user_id.is_(None),
    ).order_by(LegacyImportRecord.external_record_id, LegacyImportRecord.id).offset(offset).limit(limit + 1)))
    state_counts, _ = question_counts(db)
    return {"rows": [serialize_evidence(row) for row in rows[:limit]], "more": len(rows) > limit,
            "state_counts": state_counts}


def serialize_question(row):
    data = row.raw_payload or {}
    return {
        **data.get("data", {}),
        "id": str(row.id), "owner": str(row.user_id) if row.user_id else None,
        "state": row.status, "category": data.get("source"), "version": data.get("version", 0),
    }


def question_counts(db, state=None):
    source = LegacyImportRecord.raw_payload["source"].as_string()
    scope = LegacyImportRecord.source == ISSUE_SOURCE
    counts = db.execute(select(LegacyImportRecord.status, source, func.count()).where(scope)
                        .group_by(LegacyImportRecord.status, source)).all()
    state_counts = dict.fromkeys(sorted(QUESTION_STATES), 0)
    category_counts = {}
    for status, name, count in counts:
        if status in state_counts:
            state_counts[status] += count
        if name is not None and (not state or state == status):
            category_counts[name] = category_counts.get(name, 0) + count
    return state_counts, category_counts


def questions(db, state, offset, limit, category=None):
    state_counts, category_counts = question_counts(db, state)
    query = select(LegacyImportRecord).where(LegacyImportRecord.source == ISSUE_SOURCE)
    if state:
        query = query.where(LegacyImportRecord.status == state)
    if category is not None:
        query = query.where(LegacyImportRecord.raw_payload["source"].as_string() == category)
    query = query.order_by(LegacyImportRecord.created_at.desc(), LegacyImportRecord.id).offset(offset).limit(limit + 1)
    rows = list(db.scalars(query))
    return {"rows": [serialize_question(row) for row in rows[:limit]], "more": len(rows) > limit,
            "state_counts": state_counts, "category_counts": category_counts}


def add_question(db, caption, note, owner, admin):
    if owner is not None and db.get(User, owner) is None:
        raise ValueError("Карточка не найдена")
    key = f"manual/{uuid.uuid4()}"
    batch = ImportBatch(source=ISSUE_SOURCE, status="completed")
    db.add(batch)
    db.flush()
    row = LegacyImportRecord(import_batch_id=batch.id, source=ISSUE_SOURCE, source_row_number=0,
                             row_hash=record_hash(key), external_record_id=key, status="open", user_id=owner,
                             raw_payload={"source": "Ручной вопрос", "data": {
                                 "caption": caption, "note": note, "author": admin,
                             }})
    db.add(row)
    db.flush()
    return serialize_question(row)


def set_question_state(db, record_id, state, note, version, admin):
    row = db.scalar(select(LegacyImportRecord).where(
        LegacyImportRecord.id == record_id, LegacyImportRecord.source == ISSUE_SOURCE,
    ).with_for_update())
    if row is None:
        return None
    data = row.raw_payload or {}
    if data.get("version", 0) != version:
        raise ValueError("Вопрос изменился. Откройте его заново")
    details = dict(data.get("data", {}), note=note, decision_author=admin)
    row.raw_payload = dict(data, data=details, version=version + 1)
    row.status = state
    db.flush()
    return serialize_question(row)
