"""Read-only validation of explicit item IDs before editorial collection assignment."""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from app.database import SessionLocal
from app.models import ContentEditorialCollection, ContentEditorialMembership, ContentFamilyMembership, ContentItem


def review_manifest(db, manifest: dict) -> dict:
    report = {}
    for key, definition in manifest["sets"].items():
        ids = {uuid.UUID(value) for value in definition["item_ids"]}
        items = {item.id: item for item in db.scalars(select(ContentItem).where(ContentItem.id.in_(ids)))}
        families = {row.item_id: row.family_id for row in db.scalars(
            select(ContentFamilyMembership).where(ContentFamilyMembership.item_id.in_(items))
        )}
        collection = db.scalar(select(ContentEditorialCollection).where(ContentEditorialCollection.key == key))
        existing = set()
        if collection:
            existing = set(db.scalars(select(ContentEditorialMembership.item_id).where(
                ContentEditorialMembership.collection_id == collection.id,
                ContentEditorialMembership.item_id.is_not(None),
            )))
        valid = {item_id for item_id, item in items.items() if item.catalog_key and item.editorial_status == "active"}
        report[key] = {
            "requested": len(ids),
            "missing": sorted(map(str, ids - items.keys())),
            "not_active_catalog": sorted(map(str, items.keys() - valid)),
            "existing_item_memberships": len(existing & valid),
            "proposed_additions": sorted(map(str, valid - existing)),
            "resolved_groups": len({("family", families[i]) if i in families else ("item", i) for i in valid}),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    with SessionLocal() as db:
        report = review_manifest(db, json.loads(args.manifest.read_text(encoding="utf-8-sig")))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
