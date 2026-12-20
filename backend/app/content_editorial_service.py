from __future__ import annotations

import uuid

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ContentEditorialCollection as Collection,
    ContentEditorialMembership as Membership,
    ContentEditorialPreference as Preference,
    ContentFamily,
    ContentFamilyMembership,
    ContentItem,
    ContentItemVersion,
)


DESTINATIONS = {"default", "telegram_channel", "max_channel", "bot", "blog"}


class EditorialConflict(ValueError):
    pass


def _target(db: Session, kind: str, target_id: uuid.UUID, *, lock: bool = False):
    model = {"family": ContentFamily, "item": ContentItem}.get(kind)
    if model is None:
        raise ValueError("invalid target kind")
    row = db.get(model, target_id, with_for_update=lock)
    if row is None:
        raise LookupError("content target not found")
    if kind == "family":
        if not db.scalar(select(ContentFamilyMembership.item_id).where(
            ContentFamilyMembership.family_id == target_id
        ).limit(1)):
            raise LookupError("content family is empty")
        return {"family_id": target_id, "item_id": None}
    return {"family_id": None, "item_id": target_id}


def _group_key(row: Membership, resolved_family_id: uuid.UUID | None) -> str:
    family_id = row.family_id or resolved_family_id
    return f"family:{family_id}" if family_id else f"singleton:{row.item_id}"


def _member_payload(row: Membership, resolved_family_id: uuid.UUID | None) -> dict:
    return {
        "id": str(row.id),
        "target": {"kind": "family" if row.family_id else "item", "id": str(row.family_id or row.item_id)},
        "group_key": _group_key(row, resolved_family_id),
        "note": row.note,
    }


def _memberships_query():
    return select(Membership, ContentFamilyMembership.family_id).outerjoin(
        ContentFamilyMembership, ContentFamilyMembership.item_id == Membership.item_id
    )


def _collection_payload(row: Collection, count: int) -> dict:
    return {
        "id": str(row.id), "key": row.key, "title": row.title,
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "count": count,
    }


def list_collections(db: Session) -> list[dict]:
    groups = {}
    for member, family_id in db.execute(_memberships_query()):
        groups.setdefault(member.collection_id, set()).add(_group_key(member, family_id))
    return [
        _collection_payload(row, len(groups.get(row.id, ())))
        for row in db.scalars(select(Collection).order_by(Collection.title))
    ]


def save_collection(db: Session, key: str, title: str, parent_id: uuid.UUID | None) -> dict:
    row = db.scalar(select(Collection).where(Collection.key == key).with_for_update())
    ancestor_id = parent_id
    visited = {row.id} if row else set()
    while ancestor_id:
        if ancestor_id in visited:
            raise ValueError("collection parent cycle")
        visited.add(ancestor_id)
        ancestor = db.get(Collection, ancestor_id, with_for_update=True)
        if not ancestor:
            raise LookupError("parent collection not found")
        ancestor_id = ancestor.parent_id
    if row is None:
        row = Collection(key=key, title=title, parent_id=parent_id)
        db.add(row)
    else:
        row.title = title
        row.parent_id = parent_id
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EditorialConflict("collection changed concurrently; reload and retry") from exc
    groups = {
        _group_key(member, family_id)
        for member, family_id in db.execute(_memberships_query().where(Membership.collection_id == row.id))
    }
    return _collection_payload(row, len(groups))


def collection_members(db: Session, collection_id: uuid.UUID) -> list[dict]:
    if not db.get(Collection, collection_id):
        raise LookupError("collection not found")
    rows = db.execute(_memberships_query().where(
        Membership.collection_id == collection_id
    ).order_by(Membership.id))
    return [_member_payload(row, family_id) for row, family_id in rows]


def set_membership(db: Session, collection_id: uuid.UUID, kind: str, target_id: uuid.UUID,
                   present: bool, note: str = "") -> dict:
    if not db.get(Collection, collection_id, with_for_update=True):
        raise LookupError("collection not found")
    target = _target(db, kind, target_id, lock=True)
    row = db.scalar(select(Membership).filter_by(collection_id=collection_id, **target))
    if present:
        if row is None:
            row = Membership(collection_id=collection_id, **target, note=note)
            db.add(row)
        else:
            row.note = note
        db.flush()
        current_family = db.get(ContentFamilyMembership, row.item_id) if row.item_id else None
        result = _member_payload(row, current_family.family_id if current_family else None)
    else:
        if row:
            db.delete(row)
        result = {"present": False}
    db.commit()
    return result


def _group(db: Session, group_key: str, *, lock: bool = False):
    kind, _, value = group_key.partition(":")
    try:
        target_id = uuid.UUID(value)
    except ValueError as exc:
        raise LookupError("content group not found") from exc
    if kind == "singleton":
        target = _target(db, "item", target_id, lock=lock)
        if db.get(ContentFamilyMembership, target_id):
            raise EditorialConflict("content item now belongs to a family")
        return target, [target_id]
    if kind != "family":
        raise LookupError("content group not found")
    target = _target(db, kind, target_id, lock=lock)
    items = list(db.scalars(select(ContentFamilyMembership.item_id).where(
        ContentFamilyMembership.family_id == target_id
    )))
    return target, items


def _preference_payload(db: Session, row: Preference) -> dict:
    version = db.get(ContentItemVersion, row.version_id)
    item = db.get(ContentItem, version.item_id)
    return {
        "destination": row.destination, "item_id": str(item.id), "version_id": str(version.id),
        "revision": version.version_no, "note": row.note,
        "editorial_status": item.editorial_status,
    }


def group_editorial(db: Session, group_key: str) -> dict:
    target, item_ids = _group(db, group_key)
    filters = [Membership.item_id.in_(item_ids)]
    if target["family_id"]:
        filters.append(Membership.family_id == target["family_id"])
    memberships = db.execute(select(Membership, Collection).join(
        Collection, Collection.id == Membership.collection_id
    ).where(or_(*filters))).all()
    item_notes = db.execute(select(ContentItem.id, ContentItem.editorial_note).where(
        ContentItem.id.in_(item_ids)
    )).all()
    prefs = db.scalars(select(Preference).filter_by(**target).order_by(Preference.destination))
    revisions = db.scalars(select(ContentItemVersion).where(
        ContentItemVersion.item_id.in_(item_ids)
    ).order_by(ContentItemVersion.item_id, ContentItemVersion.version_no.desc()))
    return {
        "group_key": group_key,
        "item_ids": list(map(str, item_ids)),
        "item_notes": [{"item_id": str(item_id), "note": note} for item_id, note in item_notes],
        "collections": [
            {"collection_id": str(collection.id), "key": collection.key, "title": collection.title,
             **_member_payload(row, target["family_id"])}
            for row, collection in memberships
        ],
        "preferences": [_preference_payload(db, row) for row in prefs],
        "versions": [
            {"item_id": str(version.item_id), "version_id": str(version.id), "revision": version.version_no}
            for version in revisions
        ],
    }


def set_item_note(db: Session, item_id: uuid.UUID, note: str) -> dict:
    item = db.get(ContentItem, item_id, with_for_update=True)
    if not item or not item.catalog_key:
        raise LookupError("content item not found")
    item.editorial_note = note
    db.commit()
    return {"item_id": str(item_id), "note": note}


def set_preference(db: Session, group_key: str, destination: str,
                   version_id: uuid.UUID | None, note: str = "") -> dict:
    if destination not in DESTINATIONS:
        raise ValueError("invalid destination")
    target, item_ids = _group(db, group_key, lock=True)
    row = db.scalar(select(Preference).filter_by(**target, destination=destination))
    if version_id is None:
        if row:
            db.delete(row)
        result = {"destination": destination, "version_id": None}
    else:
        version = db.get(ContentItemVersion, version_id)
        if not version or version.item_id not in item_ids:
            raise ValueError("selected version is outside the content group")
        if db.get(ContentItem, version.item_id).editorial_status != "active":
            raise ValueError("selected material is archived")
        if row is None:
            row = Preference(**target, destination=destination, version_id=version_id, note=note)
            db.add(row)
        else:
            row.version_id = version_id
            row.note = note
        result = _preference_payload(db, row)
    db.commit()
    return result


def merge_editorial_groups(db: Session, family_id: uuid.UUID, old_family_ids: set[uuid.UUID],
                           item_ids: set[uuid.UUID]) -> None:
    """Preserve selections when the existing family editor combines groups."""
    memberships = db.scalars(select(Membership).where(
        Membership.family_id.in_(old_family_ids)
    ).order_by(Membership.id).with_for_update()).all()
    by_collection = {}
    for row in memberships:
        previous = by_collection.get(row.collection_id)
        if previous is None:
            by_collection[row.collection_id] = row
        elif row.note and previous.note and row.note != previous.note:
            raise EditorialConflict("family collections have conflicting notes")
        else:
            previous.note = previous.note or row.note
            db.delete(row)
    preferences = db.scalars(select(Preference).where(or_(
        Preference.family_id.in_(old_family_ids), Preference.item_id.in_(item_ids)
    )).order_by(Preference.id).with_for_update()).all()
    by_destination = {}
    for row in preferences:
        previous = by_destination.get(row.destination)
        if previous is None:
            by_destination[row.destination] = row
        elif row.version_id != previous.version_id or (row.note and previous.note and row.note != previous.note):
            raise EditorialConflict("groups have conflicting preferred versions or notes")
        else:
            previous.note = previous.note or row.note
            db.delete(row)
    db.flush()
    for row in by_collection.values():
        row.family_id = family_id
    for row in by_destination.values():
        row.family_id = family_id
        row.item_id = None
    db.flush()
