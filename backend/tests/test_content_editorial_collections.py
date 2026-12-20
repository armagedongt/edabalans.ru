import os
import uuid

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test")

from app.content_authoring_service import RevisionConflict, decide_candidate_group, list_authoring_groups, list_candidate_groups
from app.content_editorial_service import (
    collection_members, group_editorial, list_collections, save_collection,
    set_membership, set_preference, set_item_note,
)
from app.content_service import get_content_item
from sqlalchemy import event
from app.models import ContentFamily, ContentFamilyCandidate, ContentFamilyMembership, ContentItem, ContentItemVersion, ContentSource
from scripts.review_editorial_collection_manifest import review_manifest
from test_content_authoring_catalog import sqlite_session_factory


@pytest.fixture
def catalog():
    with sqlite_session_factory()() as db:
        source = ContentSource(platform="telegram", account_key="sets", display_name="Test", canonical_url="https://t.me/test")
        db.add(source)
        db.flush()
        for index in range(3):
            item = ContentItem(source_id=source.id, external_id=str(index), catalog_key=str(index),
                               canonical_url=f"https://t.me/test/{index}", title=f"Post {index}")
            db.add(item)
            db.flush()
            version = ContentItemVersion(item_id=item.id, version_no=1, content_hash=str(index) * 64,
                                         text_content="original", blocks=[{"type": "paragraph"}], parser_version="test")
            db.add(version)
            db.flush()
            item.latest_version_id = version.id
        db.commit()
        yield db, db.query(ContentItem).order_by(ContentItem.external_id).all()


def test_independent_collections_and_preference_reversibility(catalog):
    db, items = catalog
    first, second, third = items
    family = ContentFamily(family_key="same")
    db.add(family)
    db.flush()
    db.add_all([ContentFamilyMembership(item_id=i.id, family_id=family.id) for i in (first, second)])
    db.commit()
    group = f"family:{family.id}"
    before = list_authoring_groups(db)
    parent = save_collection(db, "funnel", "Funnel", None)
    collection = save_collection(db, "bot", "Bot", uuid.UUID(parent["id"]))
    collection_id = uuid.UUID(collection["id"])
    set_membership(db, collection_id, "item", first.id, True, "source")
    set_membership(db, collection_id, "family", family.id, True)
    set_membership(db, collection_id, "item", first.id, True, "source")
    assert len(collection_members(db, collection_id)) == 2
    assert {r["group_key"] for r in collection_members(db, collection_id)} == {group}
    queries = []
    def record(*args):
        queries.append(args[2])
    event.listen(db.bind, "before_cursor_execute", record)
    try:
        assert next(c for c in list_collections(db) if c["id"] == collection["id"])["count"] == 1
        assert len(queries) == 2
    finally:
        event.remove(db.bind, "before_cursor_execute", record)
    set_preference(db, group, "default", first.latest_version_id)
    set_preference(db, group, "bot", second.latest_version_id, "for bot")
    with pytest.raises(ValueError, match="outside"):
        set_preference(db, group, "bot", third.latest_version_id)
    assert len(group_editorial(db, group)["preferences"]) == 2
    assert len(group_editorial(db, group)["versions"]) == 2
    assert list_authoring_groups(db) == before
    from app.content_authoring_service import save_authoring_item
    selected_version = first.latest_version_id
    save_authoring_item(db, first.id, expected_revision=1, title="New title", text="New text",
                        variant_label="", editorial_status="active")
    assert next(row for row in group_editorial(db, group)["preferences"] if row["destination"] == "default")["version_id"] == str(selected_version)
    assert get_content_item(db, first.id, revision_id=selected_version)["text"] == "original"
    assert get_content_item(db, first.id, revision_id=selected_version)["blocks"] == [{"type": "paragraph"}]
    assert get_content_item(db, third.id, revision_id=selected_version) is None
    set_preference(db, group, "default", None)
    set_membership(db, collection_id, "family", family.id, False)
    assert len(collection_members(db, collection_id)) == 1
    dry_run = review_manifest(db, {"sets": {"bot": {"item_ids": [str(first.id), str(third.id), str(uuid.uuid4())]}}})
    assert dry_run["bot"]["existing_item_memberships"] == 1
    assert dry_run["bot"]["proposed_additions"] == [str(third.id)]
    assert len(dry_run["bot"]["missing"]) == 1
    assert len(collection_members(db, collection_id)) == 1


def test_family_merge_preserves_marks_and_rejects_conflicting_preferences(catalog):
    db, (first, second, third) = catalog
    collection_id = uuid.UUID(save_collection(db, "funnel", "Funnel", None)["id"])
    set_membership(db, collection_id, "item", first.id, True)
    set_item_note(db, first.id, "first variant")
    set_item_note(db, second.id, "second variant")
    set_preference(db, f"singleton:{first.id}", "bot", first.latest_version_id)
    set_preference(db, f"singleton:{second.id}", "bot", second.latest_version_id)
    db.add(ContentFamilyCandidate(pair_key="pair", left_item_id=first.id, right_item_id=second.id, method="test"))
    db.commit()
    candidate = list_candidate_groups(db)["groups"][0]
    decision = dict(candidate_id=candidate["id"], pair_keys=candidate["pair_keys"],
                    action="merge", selected_ids=[first.id, second.id])
    with pytest.raises(RevisionConflict, match="conflicting"):
        decide_candidate_group(db, **decision)
    assert db.get(ContentFamilyMembership, first.id) is None
    set_preference(db, f"singleton:{second.id}", "bot", None)
    merged = decide_candidate_group(db, **decision)
    group = f"family:{merged['family_id']}"
    assert group_editorial(db, group)["preferences"][0]["version_id"] == str(first.latest_version_id)
    assert collection_members(db, collection_id)[0]["group_key"] == group
    assert {row["item_id"]: row["note"] for row in group_editorial(db, group)["item_notes"]} == {
        str(first.id): "first variant", str(second.id): "second variant",
    }
    assert db.get(ContentItemVersion, second.latest_version_id).text_content == "original"


def test_editorial_endpoints_require_admin():
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    collection_id = str(uuid.uuid4())
    group = f"singleton:{uuid.uuid4()}"
    paths = [
        ("GET", f"/items/{collection_id}/versions/{collection_id}", None),
        ("GET", "/editorial/collections", None),
        ("PUT", "/editorial/collections/funnel", {"title": "Funnel"}),
        ("GET", f"/editorial/collections/{collection_id}/members", None),
        ("PUT", f"/editorial/collections/{collection_id}/members", {"kind": "item", "target_id": collection_id, "present": True}),
        ("GET", f"/editorial/group/{group}", None),
        ("PUT", f"/editorial/items/{collection_id}/note", {"note": "n"}),
        ("PUT", f"/editorial/group/{group}/preferences", {"destination": "bot"}),
    ]
    for method, path, body in paths:
        response = client.request(method, f"/admin/api/content{path}", json=body)
        assert response.status_code in {401, 403}


def test_editorial_dto_round_trip(catalog):
    from fastapi.testclient import TestClient
    from app.auth import require_admin
    from app.database import get_db
    from app.main import app

    db, (first, _, _) = catalog
    app.dependency_overrides[require_admin] = lambda: "editor"
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        prefix = "/admin/api/content"
        collection = client.put(f"{prefix}/editorial/collections/bot", json={"title": "Bot"})
        assert collection.status_code == 200
        path = f"{prefix}/editorial/collections/{collection.json()['id']}/members"
        payload = {"kind": "item", "target_id": str(first.id), "present": True, "note": "n"}
        assert client.put(path, json=payload).status_code == 200
        members = client.get(path).json()
        group = members[0]["group_key"]
        path = f"{prefix}/editorial/group/{group}"
        preference = {"destination": "bot", "version_id": str(first.latest_version_id)}
        assert client.put(f"{path}/preferences", json=preference).status_code == 200
        assert client.get(path).json()["preferences"][0]["version_id"] == preference["version_id"]
        assert client.put(f"{prefix}/editorial/items/{first.id}/note", json={"note": "check this variant"}).json()["note"] == "check this variant"
        assert client.get(path).json()["item_notes"] == [{"item_id": str(first.id), "note": "check this variant"}]
        revision = client.get(f"{prefix}/items/{first.id}/versions/{first.latest_version_id}")
        assert revision.json()["text"] == "original"
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_db, None)


def test_item_note_survives_revision_and_archive_without_touching_source(catalog):
    from app.content_authoring_service import save_authoring_item
    db, (first, second, _) = catalog
    first.source_tags = ["source"]
    first.metadata_json = {"origin": "unchanged"}
    db.commit()
    old_version = first.latest_version_id
    set_item_note(db, first.id, "review hook")
    set_item_note(db, second.id, "different")
    save_authoring_item(db, first.id, expected_revision=1, title="New title", text="New text",
                        variant_label="", editorial_status="removed")
    assert group_editorial(db, f"singleton:{first.id}")["item_notes"] == [
        {"item_id": str(first.id), "note": "review hook"}
    ]
    assert db.get(ContentItem, first.id).source_tags == ["source"]
    assert db.get(ContentItem, first.id).metadata_json == {"origin": "unchanged"}
    assert db.get(ContentItemVersion, old_version).text_content == "original"
    save_authoring_item(db, first.id, expected_revision=2, title="New title", text="New text",
                        variant_label="", editorial_status="active")
    assert group_editorial(db, f"singleton:{first.id}")["item_notes"][0]["note"] == "review hook"
    set_item_note(db, first.id, "")
    assert group_editorial(db, f"singleton:{first.id}")["item_notes"][0]["note"] == ""
    assert group_editorial(db, f"singleton:{second.id}")["item_notes"][0]["note"] == "different"


def test_candidate_member_points_to_its_confirmed_group(catalog):
    db, (first, second, third) = catalog
    family = ContentFamily(family_key="existing")
    db.add(family)
    db.flush()
    db.add_all([
        ContentFamilyMembership(item_id=first.id, family_id=family.id),
        ContentFamilyMembership(item_id=second.id, family_id=family.id),
        ContentFamilyCandidate(pair_key="pair", left_item_id=first.id, right_item_id=third.id, method="test"),
    ])
    db.commit()
    candidate = list_candidate_groups(db)["groups"][0]
    assert {row["id"]: row["effective_group_key"] for row in candidate["items"]} == {
        str(first.id): f"family:{family.id}", str(second.id): f"family:{family.id}",
        str(third.id): f"singleton:{third.id}",
    }
    assert len(group_editorial(db, f"family:{family.id}")["item_notes"]) == 2
