"""Preview and import the CRM reconciliation package. Read JSON on stdin."""

import argparse
import hashlib
import json
import sys
import uuid
from collections import Counter
from decimal import Decimal

from sqlalchemy import select, text

from app.crm_history import EVIDENCE_SOURCE, ISSUE_SOURCE, QUESTION_STATES, record_hash
from app.database import SessionLocal
from app.models import AdminAppEdit, ImportBatch, LegacyImportRecord, Payment, User


def plan(db, package):
    if package["schema"] != 1:
        raise ValueError("Неподдерживаемая версия пакета")
    evidence_groups = ((EVIDENCE_SOURCE, package["evidence"]), (ISSUE_SOURCE, package["issues"]))
    owners = {uuid.UUID(row["owner"])
              for group in (package["evidence"], package["issues"], package["payment_links"], package["names"])
              for row in group if row["owner"]}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(owners)))}
    existing = {(r.source, r.row_hash): r for r in db.scalars(select(LegacyImportRecord).where(
        LegacyImportRecord.source.in_((EVIDENCE_SOURCE, ISSUE_SOURCE)),
    ))}
    counts = Counter()
    problems = []
    records, links, names = [], [], []

    def owner_record(row):
        if not row["owner"]:
            return None
        owner = uuid.UUID(row["owner"])
        if owner not in users or users[owner].merged_into_user_id is not None:
            problems.append({"owner": str(owner), "reason": "Карточка исчезла или была объединена после снимка"})
        return owner

    for source, items in evidence_groups:
        seen = set()
        for item in items:
            key = record_hash(item["key"])
            if key in seen:
                raise ValueError(f"Дублированный ключ {source}")
            seen.add(key)
            owner = owner_record(item)
            payload = {field: item[field] for field in ("source", "state", "data")}
            row = existing.get((source, key))
            label = "issues" if source == ISSUE_SOURCE else "evidence"
            if source == ISSUE_SOURCE and item["state"] not in QUESTION_STATES:
                raise ValueError("Некорректное состояние вопроса")
            if row is None:
                counts[label + "_insert"] += 1
                records.append((source, key, owner, item, payload))
            elif row.user_id != owner or (source == EVIDENCE_SOURCE and row.raw_payload != payload):
                problems.append({"key": item["key"], "reason": "Данные источника или владелец изменились"})
            else:
                counts[label + "_existing"] += 1
    for row in package["payment_links"]:
        owner = owner_record(row)
        payment = db.get(Payment, uuid.UUID(row["payment_id"]))
        if (payment is None or payment.source != row["source"] or payment.amount != Decimal(row["amount"])
                or payment.payment_status not in {"paid", "confirmed", "succeeded"}
                or payment.user_id not in (None, owner)):
            problems.append({"payment_id": row["payment_id"], "reason": "Платёж изменился или уже закреплён за другой карточкой"})
        elif payment.user_id == owner:
            counts["payment_links_existing"] += 1
        else:
            counts["payment_links_update"] += 1
            links.append((payment, owner))
    for row in package["names"]:
        owner = owner_record(row)
        user = users.get(owner)
        if not user or not 1 <= len(row["after"]) <= 255 or user.display_name not in (row["before"], row["after"]):
            problems.append({"owner": row["owner"], "reason": "Имя в CRM изменено после сверки"})
        elif user.display_name == row["after"]:
            counts["names_existing"] += 1
        else:
            counts["names_update"] += 1
            names.append((user, row["after"]))
    return dict(counts), problems, records, links, names


def apply_plan(db, records, links, names):
    batches = {}
    for source, key, owner, item, payload in records:
        if source not in batches:
            batch = ImportBatch(source=source, status="completed")
            db.add(batch)
            db.flush()
            batches[source] = batch.id
        db.add(LegacyImportRecord(
            import_batch_id=batches[source], source=source, source_row_number=0, row_hash=key,
            external_record_id=item["key"] if len(item["key"]) <= 255 else key,
            status=item["state"] if source == ISSUE_SOURCE else "archived", user_id=owner,
            raw_payload=payload,
        ))
    for payment, owner in links:
        payment.user_id = owner
        db.add(AdminAppEdit(admin_username="crm_reconciliation", target_user_id=owner, app_code="crm",
                            action="reconcile_payment_owner", details={"payment_id": str(payment.id)}))
    for user, new in names:
        before, user.display_name = user.display_name, new
        db.add(AdminAppEdit(admin_username="crm_reconciliation", target_user_id=user.id, app_code="crm",
                            action="reconcile_display_name", details={"before": before, "after": new}))


def main(stream=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply-fingerprint")
    parser.add_argument("--backup-confirmed", action="store_true")
    options = parser.parse_args()
    if options.apply_fingerprint and not options.backup_confirmed:
        parser.error("Перед импортом требуется резервная копия и проверка восстановления")
    raw = sys.stdin.buffer.read() if stream is None else stream
    package_hash = hashlib.sha256(raw).hexdigest()
    package = json.loads(raw)
    with SessionLocal() as db:
        transaction = "SERIALIZABLE" if options.apply_fingerprint else "REPEATABLE READ READ ONLY"
        db.execute(text("SET TRANSACTION ISOLATION LEVEL " + transaction))
        counts, problems, records, links, names = plan(db, package)
        preview = {"package_sha256": package_hash, "counts": counts, "problems": problems,
                   "actions": {"records": [item["key"] for _, _, _, item, _ in records],
                               "payments": [str(payment.id) for payment, _ in links],
                               "names": [str(user.id) for user, _ in names]}}
        fingerprint = hashlib.sha256(json.dumps(preview, sort_keys=True).encode()).hexdigest()
        if options.apply_fingerprint:
            if options.apply_fingerprint != fingerprint or problems:
                raise SystemExit("Рабочие данные изменились или есть расхождения. Нужен свежий предпросмотр.")
            apply_plan(db, records, links, names)
            db.commit()
        print(json.dumps({**preview, "fingerprint": fingerprint, "applied": bool(options.apply_fingerprint)}))


if __name__ == "__main__":
    main()
