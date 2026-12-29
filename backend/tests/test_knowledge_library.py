import asyncio
import os
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test")
os.environ.setdefault("KNOWLEDGE_MCP_TOKEN", "library-test-token")

from app.database import Base
import app.knowledge_mcp as knowledge_mcp_module
from app.knowledge_library_service import (
    KnowledgeConflict,
    decide_review,
    editorial_registry,
    knowledge_read,
    knowledge_search,
    library_summary,
    list_reviews,
    queue_review,
    record_usage,
    save_relation,
    save_resource,
    task_context,
)
from app.main import app
from app.knowledge_mcp import knowledge_mcp_transport_security, mcp as knowledge_mcp
from app.models import ContentItem, ContentItemVersion, ContentSource
from app.models import KnowledgeResourceVersion, KnowledgeUsageEvent
from app.models import KnowledgeRelation, KnowledgeReviewItem, KnowledgeResource
from scripts import sync_knowledge_library as sync_module


def test_sync_script_bootstraps_backend_path(tmp_path: Path) -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = ""
    result = subprocess.run(
        [sys.executable, str(Path(sync_module.__file__).resolve()), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "knowledge-library" in result.stdout


def test_mcp_transport_security_has_an_exact_production_allowlist() -> None:
    assert knowledge_mcp_transport_security.enable_dns_rebinding_protection is True
    assert set(knowledge_mcp_transport_security.allowed_hosts) == {
        "edabalans.ru",
        "edabalans.ru:443",
        "xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        "xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai:443",
        "admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        "admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai:443",
        "www.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        "www.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai:443",
    }
    assert set(knowledge_mcp_transport_security.allowed_origins) == {"https://edabalans.ru", "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai", "https://admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"}


def test_librarian_review_tools_are_registered_in_mcp() -> None:
    names = {tool.name for tool in asyncio.run(knowledge_mcp.list_tools())}
    assert "list_librarian_reviews" in names
    assert "decide_librarian_review" in names


def test_librarian_review_tools_execute_through_mcp(monkeypatch) -> None:
    factory = session_factory()
    monkeypatch.setattr(knowledge_mcp_module, "SessionLocal", factory)
    with factory() as db:
        save_resource(db, **resource_payload("mcp.review.source", "Источник MCP"))
        queue_review(
            db,
            review_key="mcp.review",
            review_kind="semantic_overlap",
            title="Решение через MCP",
            resource_keys=["mcp.review.source"],
            details={"reason": "Проверить контракт"},
        )

    listed = asyncio.run(knowledge_mcp._tool_manager.call_tool(
        "list_librarian_reviews", {"status": "all", "limit": 100},
    ))
    assert listed[0]["review_key"] == "mcp.review"

    decided = asyncio.run(knowledge_mcp._tool_manager.call_tool(
        "decide_librarian_review",
        {
            "review_key": "mcp.review",
            "status": "resolved",
            "decision": {"basis": "Владелец подтвердил решение в текущем чате."},
        },
    ))
    assert decided["status"] == "resolved"

    history = asyncio.run(knowledge_mcp._tool_manager.call_tool(
        "list_librarian_reviews", {"status": "all", "limit": 100},
    ))
    assert history[0]["decision"]["basis"].startswith("Владелец подтвердил")

    with pytest.raises(ToolError, match="invalid review status"):
        asyncio.run(knowledge_mcp._tool_manager.call_tool(
            "list_librarian_reviews", {"status": "unknown", "limit": 100},
        ))


def session_factory():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def resource_payload(key: str, text: str = "Полный текст о периодизации") -> dict:
    return {
        "resource_key": key,
        "title": "Периодизация похудения",
        "contour": "editorial",
        "resource_kind": "transcript",
        "role": "source",
        "state": "reference",
        "storage_kind": "database",
        "canonical_uri": f"knowledge://resource/{key}",
        "owner_module": "platform.knowledge",
        "access_level": "internal",
        "text": text,
        "provenance": {"origin": "stream"},
        "created_by": "test",
    }


def test_resource_versions_search_relations_and_usage() -> None:
    factory = session_factory()
    with factory() as db:
        first = save_resource(db, **resource_payload("stream.periodization"))
        assert first["version"] == 1
        same = save_resource(db, **resource_payload("stream.periodization"), expected_version=1)
        assert same["version"] == 1
        changed = save_resource(
            db,
            **resource_payload("stream.periodization", "Новая полная версия о периодизации"),
            expected_version=1,
        )
        assert changed["version"] == 2
        save_resource(db, **resource_payload("article.periodization", "Готовая статья"))
        relation = save_relation(
            db,
            source_key="article.periodization",
            target_key="stream.periodization",
            relation_type="derived_from",
        )
        assert relation["status"] == "active"
        result = knowledge_search(db, query="периодизации", limit=10)
        assert any(row["uri"] == "knowledge://resource/stream.periodization" for row in result["results"])
        article = knowledge_read(db, "knowledge://resource/article.periodization")
        assert article["relations"][0]["target_uri"] == "knowledge://resource/stream.periodization"
        record_usage(
            db, source_uri="knowledge://resource/stream.periodization",
            task_key="mk-day-21",
            destination="Мастер-класс",
            usage_kind="adapted",
        )
        assert db.query(KnowledgeUsageEvent).count() == 1
        assert db.query(KnowledgeUsageEvent).one().source_uri == "knowledge://resource/stream.periodization"
        assert db.query(KnowledgeResourceVersion).count() == 3


def test_restricted_personal_keeps_person_reference() -> None:
    factory = session_factory()
    with factory() as db:
        payload = resource_payload("consultation.case")
        payload["access_level"] = "restricted_personal"
        with pytest.raises(ValueError, match="person_reference"):
            save_resource(db, **payload)
        payload["person_reference"] = "crm-user:42"
        saved = save_resource(db, **payload)
        assert saved["person_reference"] == "crm-user:42"


def test_review_queue_and_task_disclosure_policy() -> None:
    factory = session_factory()
    with factory() as db:
        save_resource(db, **resource_payload("stream.periodization"))
        queued = queue_review(
            db,
            review_key="overlap.periodization",
            review_kind="semantic_overlap",
            title="Похожие блоки",
            resource_keys=["stream.periodization"],
            details={"reason": "Нельзя склеивать автоматически"},
        )
        assert queued["status"] == "pending"
        context = task_context(
            db,
            topic="периодизация",
            task_type="telegram_post",
            surface="open",
        )
        assert "нельзя выкладывать всю систему" in context["use_policy"]
        assert "ближайшую принятую" in context["required_workflow"][0]
        assert "каждого выбранного" in context["required_workflow"][1]
        assert library_summary(db)["pending_reviews"] == 1
        reviews = list_reviews(db)
        assert reviews[0]["resources"][0]["resource_key"] == "stream.periodization"
        decision = decide_review(
            db,
            review_key="overlap.periodization",
            status="resolved",
            decision={
                "action": "keep_separate",
                "confirmed_by": "owner",
                "basis": "Владелец явно подтвердил отдельные версии.",
            },
        )
        assert decision["status"] == "resolved"
        assert list_reviews(db) == []
        resolved = list_reviews(db, status="resolved")
        assert resolved[0]["decision"] == {
            "action": "keep_separate",
            "confirmed_by": "owner",
            "basis": "Владелец явно подтвердил отдельные версии.",
        }

        with pytest.raises(KnowledgeConflict, match="already resolved"):
            decide_review(
                db,
                review_key="overlap.periodization",
                status="dismissed",
                decision={"basis": "Повторное решение недопустимо."},
            )

        with pytest.raises(ValueError, match="decision is required"):
            decide_review(
                db,
                review_key="overlap.periodization",
                status="resolved",
                decision={},
            )

        with pytest.raises(ValueError, match="decision basis is required"):
            decide_review(
                db,
                review_key="overlap.periodization",
                status="resolved",
                decision={"action": "missing_basis"},
            )

        with pytest.raises(ValueError, match="decision basis is required"):
            decide_review(
                db,
                review_key="overlap.periodization",
                status="resolved",
                decision={"basis": "   "},
            )

        with pytest.raises(LookupError, match="not found"):
            decide_review(
                db,
                review_key="missing.review",
                status="resolved",
                decision={"basis": "Такого пункта нет."},
            )

        queue_review(
            db,
            review_key="overlap.dismissed",
            review_kind="semantic_overlap",
            title="Ложное совпадение",
            resource_keys=["stream.periodization"],
            details={"reason": "Проверить и отклонить"},
        )
        dismissed = decide_review(
            db,
            review_key="overlap.dismissed",
            status="dismissed",
            decision={"basis": "Сравнение подтвердило отсутствие совпадения."},
        )
        assert dismissed["status"] == "dismissed"
        assert list_reviews(db, status="dismissed")[0]["review_key"] == "overlap.dismissed"
        history = list_reviews(db, status="all")
        assert {item["status"] for item in history} == {"resolved", "dismissed"}


def test_review_decision_keeps_admin_owner_note_compatible() -> None:
    factory = session_factory()
    with factory() as db:
        save_resource(db, **resource_payload("admin.review.source", "Источник админки"))
        queue_review(
            db,
            review_key="admin.review",
            review_kind="semantic_overlap",
            title="Решение из админки",
            resource_keys=["admin.review.source"],
            details={},
        )
        result = decide_review(
            db,
            review_key="admin.review",
            status="resolved",
            decision={"owner_note": "Подтверждено через действующую админку."},
        )
        assert result["status"] == "resolved"


def test_publication_taxonomy_is_searchable_and_returned() -> None:
    factory = session_factory()
    with factory() as db:
        source = ContentSource(
            platform="telegram", account_key="core", display_name="Канал",
            canonical_url="https://t.me/example",
        )
        db.add(source)
        db.flush()
        item = ContentItem(
            source_id=source.id, external_id="core-1",
            canonical_url="https://t.me/example/1", title="Программный пост",
            purpose="ordinary_content", topics=["Похудение"],
            meanings=["концептуальное ядро"], primary_function="methodology",
        )
        db.add(item)
        db.flush()
        version = ContentItemVersion(
            item_id=item.id, version_no=1, content_hash="b" * 64,
            text_content="Авторский программный текст", blocks=[],
            parser_version="test", editorial_metadata={},
        )
        db.add(version)
        db.flush()
        item.latest_version_id = version.id
        db.commit()

        found = knowledge_search(db, query="концептуальное ядро")
        assert found["results"][0]["meanings"] == ["концептуальное ядро"]
        opened = knowledge_read(db, found["results"][0]["uri"])
        assert opened["primary_function"] == "methodology"
        record_usage(
            db, source_uri=found["results"][0]["uri"], task_key="telegram-core",
            destination="Telegram", usage_kind="quoted",
        )
        event = db.query(KnowledgeUsageEvent).one()
        assert event.resource_id is None


def test_library_api_and_mcp_require_authentication() -> None:
    client = TestClient(app, base_url="https://testserver")
    assert client.get("/admin/api/library/summary").status_code == 401
    assert client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    ).status_code == 401


def test_bundle_import_is_guarded_atomic_and_idempotent(tmp_path, monkeypatch) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    resources = [
        resource_payload("source.one", "Первый полный источник"),
        resource_payload("source.two", "Второй полный источник"),
    ]
    relation = {
        "source_key": "source.two",
        "target_key": "source.one",
        "relation_type": "derived_from",
        "metadata": {"coverage": "partial"},
    }
    review = {
        "review_key": "source.overlap",
        "review_kind": "semantic_overlap",
        "title": "Проверить смысловое совпадение",
        "resource_keys": ["source.one", "source.two"],
        "details": {"reason": "Не склеивать автоматически"},
    }
    for filename, rows in (
        ("resources.jsonl", resources),
        ("relations.jsonl", [relation]),
        ("reviews.jsonl", [review]),
    ):
        (bundle / filename).write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )

    factory = session_factory()
    monkeypatch.setattr(sync_module, "SessionLocal", factory)
    dry_run = sync_module.sync_bundle(bundle)
    assert dry_run["applied"] is False
    with pytest.raises(ValueError, match="digest"):
        sync_module.sync_bundle(
            bundle, apply=True, backup_confirmed=True, expected_digest="wrong",
        )

    first = sync_module.sync_bundle(
        bundle, apply=True, backup_confirmed=True,
        expected_digest=dry_run["digest"],
    )
    second = sync_module.sync_bundle(
        bundle, apply=True, backup_confirmed=True,
        expected_digest=dry_run["digest"],
    )
    assert first["applied"] is True
    assert second["applied"] is True
    with factory() as db:
        assert db.query(KnowledgeResource).count() == 2
        assert db.query(KnowledgeResourceVersion).count() == 2
        assert db.query(KnowledgeRelation).count() == 1
        assert db.query(KnowledgeReviewItem).count() == 1


def test_editorial_registry_is_admin_only_and_searches_beyond_snippets():
    assert TestClient(app).get("/admin/api/library/editorial").status_code == 401
    with session_factory()() as db:
        source = "editorial.source.youtube.test"
        save_resource(db, **resource_payload(source, "А" * 800 + " конец"),
                      metadata={"topics": ["ИИ"]})
        save_resource(db, **resource_payload(source + ".guide"))
        save_resource(db, **{**resource_payload("editorial.draft.private"), "access_level": "restricted_personal", "person_reference": "test"})
        save_resource(db, **resource_payload("unrelated"))
        save_relation(db, source_key=source + ".guide", target_key=source, relation_type="derived_from")
        rows = {item["resource_key"]: item for item in editorial_registry(db, "конец")["items"]}
        assert set(rows) == {source, source + ".guide"}
        assert rows[source]["matched"] and "конец" not in rows[source]["snippet"]
        assert rows[source]["topics"] == ["ИИ"]
        assert rows[source + ".guide"]["relations"] == [{"key": source, "type": "derived_from"}]
        assert rows[source + ".guide"]["collection"] == "guides"


@pytest.mark.parametrize(("state", "role"), [
    ("current", "derived"), ("unverified", "derived"),
    ("reference", "source"), ("reference", "derived"),
])
def test_editorial_draft_edit(monkeypatch, state, role):
    from app.auth import require_admin
    from app.database import get_db

    factory = session_factory()
    key = "editorial.draft.test"
    path = "/admin/api/library/editorial/drafts/"
    original = "Исходный текст"
    payload = {"expected_version": 1, "text": "  Новая версия\n"}
    with factory() as db:
        save_resource(db, **{
            **resource_payload(key, original), "state": state, "role": role, "resource_kind": "editorial_draft",
            "metadata": {"editorial_collection": "drafts", "notes": "Заметка", "source_revision": 1},
            "provenance": {"origin": "stream", "source_file": "draft.md", "sha256": "test", "derived_from": "test"},
        })
        save_resource(db, **resource_payload("editorial.source.youtube.test"))
        save_resource(db, **{
            **resource_payload("editorial.draft.original"),
            "metadata": {"editorial_collection": "drafts"},
        })
        save_resource(db, **{**resource_payload("editorial.draft.implicit"), "resource_kind": "editorial_draft"})
        save_resource(db, **{**resource_payload("editorial.draft.private"), "state": "current",
                             "access_level": "restricted_personal", "person_reference": "test"})
        save_resource(db, **{**resource_payload("editorial.draft.git"), "state": "current", "storage_kind": "git"})

    def test_db():
        with factory() as db:
            yield db

    client = TestClient(app, base_url="https://testserver")
    monkeypatch.setitem(app.dependency_overrides, get_db, test_db)
    assert client.put(path + key, json=payload).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, require_admin, lambda: "editor")
    items = client.get("/admin/api/library/editorial").json()["items"]
    assert [item["resource_key"] for item in items if item["editable"]] == [key]
    for other in ("editorial.source.youtube.test", "editorial.draft.private", "editorial.draft.git",
                  "editorial.draft.original", "editorial.draft.implicit", "missing"):
        assert client.put(path + other, json=payload).status_code == 404
    for invalid in ({"text": "Новый"}, {**payload, "title": "Новый заголовок"}, {**payload, "text": "  "}):
        assert client.put(path + key, json=invalid).status_code == 422
    saved = client.put(path + key, json=payload).json()
    assert saved["version"] == 2 and saved["text"] == payload["text"]
    assert client.put(path + key, json=payload).status_code == 409
    assert client.put(path + key, json={"expected_version": 2, "text": original}).status_code == 409
    assert client.put(path + key, json={**payload, "expected_version": 2}).json()["version"] == 2
    with factory() as db:
        resource = db.query(KnowledgeResource).filter_by(resource_key=key).one()
        versions = db.query(KnowledgeResourceVersion).filter_by(resource_id=resource.id).order_by(
            KnowledgeResourceVersion.version_no
        ).all()
        assert [version.text_content for version in versions] == [original, payload["text"]]
        assert versions[1].created_by == "editor"
        assert versions[1].provenance["previous_version"] == 1
        assert resource.state == state and resource.role == role
        assert versions[0].provenance["source_file"] == "draft.md"
        assert versions[0].provenance["sha256"] == "test"
        assert versions[1].provenance["derived_from"] == "test"
        assert "sha256" not in versions[1].provenance and "source_file" not in versions[1].provenance
        assert resource.metadata_json["source_revision"] == 1
        assert resource.metadata_json["notes"] == "Заметка"
        assert resource.latest_version_id == versions[1].id
