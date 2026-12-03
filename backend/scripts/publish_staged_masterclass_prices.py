"""Publish the approved bundles on a copy of the active pricing catalog."""
from app.database import SessionLocal
from app.models import PriceEntry
from app.pricing_service import (
    STAGED_UPSELL_BUNDLES, active_pricing_version, create_draft, draft_pricing_version,
    pricing_entry_map, pricing_revision, publish_draft, staged_upsell_code,
)
from app.tilda_service import OFFER_RESOURCES


APPROVED = {
    "early": (3500, 3900, 5900),
    "second": (4000, 4900, 6900),
    "review": (4000, 5700, 6900),
    "last_week": (4000, 6500, 7500),
    "standard": (4000, 6800, 7800),
}
PUBLISHER = "owner-approved-staged-masterclass"


def publish(db):
    active = active_pricing_version(db)
    if active is None:
        raise RuntimeError("Active pricing catalog required")
    current = pricing_entry_map(db, active)
    rows = {
        staged_upsell_code(stage, bundle): (stage, bundle, amount)
        for stage, amounts in APPROVED.items()
        for bundle, amount in zip(STAGED_UPSELL_BUNDLES, amounts, strict=True)
    }
    if all(code in current and current[code].enabled and current[code].sale_amount == spec[2]
           for code, spec in rows.items()):
        return {"status": "already_published", "version": active.version_number}
    if draft_pricing_version(db) is not None:
        raise RuntimeError("Existing pricing draft must be reconciled before publication")
    draft = create_draft(db, PUBLISHER, expected_active=pricing_revision(db, active))
    draft_rows = pricing_entry_map(db, draft)
    labels = {
        "recipes_discussion": "Система рецептов и обсуждения",
        "recipes_calories": "Система рецептов и «Калорийный»",
        "self": "Все самостоятельные дополнения",
    }
    for order, (code, (stage, bundle, amount)) in enumerate(rows.items()):
        row = draft_rows.get(code)
        if row is None:
            row = PriceEntry(
                version_id=draft.id, code=code, section="offer_stages", name=labels[bundle],
                stage_code=stage, currency="RUB", sort_order=1000 + order,
                resource_codes=[OFFER_RESOURCES[item] for item in STAGED_UPSELL_BUNDLES[bundle]],
            )
            db.add(row)
        row.sale_amount = amount
        row.enabled = True
    db.flush()
    publish_draft(db, draft, PUBLISHER)
    return {"status": "published", "version": draft.version_number}


if __name__ == "__main__":
    import json

    with SessionLocal() as db:
        print(json.dumps(publish(db)))
