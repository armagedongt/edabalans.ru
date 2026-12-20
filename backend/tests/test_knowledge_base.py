import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@127.0.0.1:5432/test",
)
os.environ.setdefault("ADMIN_USERNAME", "admin@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app import knowledge_routes  # noqa: E402

get_settings.cache_clear()

from app.main import app  # noqa: E402


def make_client() -> TestClient:
    return TestClient(app, base_url="https://app.edabalans.ru")


def login(client: TestClient) -> None:
    response = client.post(
        "/admin/api/login",
        json={"username": "admin@example.com", "password": "test-admin-password"},
    )
    assert response.status_code == 200


def test_knowledge_base_requires_admin_session() -> None:
    client = make_client()
    page = client.get("/admin/knowledge-base")
    assert page.status_code == 200
    assert 'id="login-form"' in page.text
    assert client.get("/admin/api/knowledge-base").status_code == 401
    assert client.get("/admin/api/project-map").status_code == 401
    assert client.get("/admin/static/knowledge-base.js").status_code == 401


def test_knowledge_base_lists_and_renders_documents() -> None:
    client = make_client()
    login(client)

    page = client.get("/admin/knowledge-base")
    assert page.status_code == 200
    assert 'id="wiki-tree"' in page.text
    assert 'data-view="map"' in page.text
    assert 'data-view="documents"' in page.text
    assert 'data-admin-header-row' in page.text
    assert 'href="/admin"' in page.text
    assert 'data-view="skills"' in page.text
    assert 'sandbox="allow-scripts"' in page.text
    assert "/admin/static/admin-workspaces.js" in page.text
    assert "/admin/static/admin-workspaces.css" in page.text
    assert "/admin/static/admin-shell.js" not in page.text
    assert "/admin/static/admin-shell.css" not in page.text

    catalog = client.get("/admin/api/knowledge-base")
    assert catalog.status_code == 200
    sections = catalog.json()["sections"]
    assert [section["code"] for section in sections] == [
        "start",
        "knowledge",
        "working",
        "plans",
    ]
    assert [section["title"] for section in sections] == [
        "С чего начать",
        "База знаний",
        "Проект и эксплуатация",
        "Планы",
    ]
    paths = {
        document["path"]
        for section in sections
        for document in section["documents"]
    }
    assert "docs/knowledge-base/LEGAL_DOCUMENTS.md" in paths
    assert "docs/knowledge-base/modules/masterclass/README.md" in paths
    assert "docs/knowledge-base/modules/masterclass/COURSE_STRUCTURE_CONTRACT.md" in catalog.json()["all_paths"]
    masterclass = next(
        document
        for section in sections
        for document in section["documents"]
        if document["path"] == "docs/knowledge-base/modules/masterclass/README.md"
    )
    assert masterclass["parts"] == ["modules", "masterclass", "Обзор"]

    document = client.get(
        "/admin/api/knowledge-base/document",
        params={"path": "docs/knowledge-base/LEGAL_DOCUMENTS.md"},
    )
    assert document.status_code == 200
    assert document.json()["title"] == "Юридические документы и сбор данных"
    assert "<h1" in document.json()["html"]
    assert "Постоянные публичные адреса" in document.json()["html"]


def test_wiki_documentation_profile_renders_changed_documents_and_navigation() -> None:
    changed_file = os.environ.get("WIKI_CHANGED_PATHS_FILE")
    if not changed_file:
        pytest.skip("only used by the Wiki documentation release profile")
    raw_paths = Path(changed_file).read_bytes()
    assert raw_paths and raw_paths.endswith(b"\0")
    paths = raw_paths[:-1].decode("utf-8").split("\0")
    assert paths and all(paths)

    client = make_client()
    login(client)
    catalog = client.get("/admin/api/knowledge-base")
    assert catalog.status_code == 200
    available = set(catalog.json()["all_paths"])
    assert set(paths) <= available
    # Validate every Wiki document in docs/, so this evidence also covers
    # an earlier uninstalled docs push that is absent from the CI push range.
    for path in sorted(path for path in available if path.startswith("docs/")):
        document = client.get("/admin/api/knowledge-base/document", params={"path": path})
        assert document.status_code == 200, path
        assert document.json()["html"].strip(), path
        assert document.json()["path"] == path
        resource = client.get("/admin/api/library/read", params={"uri": "repo://" + path})
        assert resource.status_code == 200, path
        assert resource.json()["contour"] == "technical", path
        assert resource.json()["access_level"] == "internal", path
        assert resource.json()["text"] == (knowledge_routes.PROJECT_ROOT / path).read_text(encoding="utf-8"), path

    project_map = client.get("/admin/api/project-map")
    assert project_map.status_code == 200
    assert project_map.json()["modules"]
    navigation = client.get("/admin/api/navigation")
    assert navigation.status_code == 200
    for module in navigation.json()["modules"]:
        for entry in module["admin_catalog"]:
            if entry.get("wiki_url"):
                assert unquote(urlsplit(entry["wiki_url"]).fragment) in available, entry


def test_runtime_health_documents_are_listed_and_rendered_only_for_admin() -> None:
    client = make_client()
    endpoint = "/admin/api/knowledge-base/document"
    expected = {
        "docs/runtime-health/README.md": "Работоспособность и восстановление edabalans",
        "docs/runtime-health/BROWSER_ERRORS.md": "Ошибки браузера в CRM",
    }
    for path in expected:
        assert client.get(endpoint, params={"path": path}).status_code == 401

    login(client)
    catalog = client.get("/admin/api/knowledge-base").json()
    working = next(section for section in catalog["sections"] if section["code"] == "working")
    documents = {item["path"] for item in working["documents"]}
    assert expected.keys() <= documents
    assert expected.keys() <= set(catalog["all_paths"])
    for path, title in expected.items():
        document = client.get(endpoint, params={"path": path})
        assert document.status_code == 200
        assert document.json()["title"] == title
        assert "<h1" in document.json()["html"]


def test_runtime_health_allowlist_does_not_include_other_files(tmp_path, monkeypatch) -> None:
    docs = tmp_path / "docs"
    runtime_health = docs / "runtime-health"
    runtime_health.mkdir(parents=True)
    (runtime_health / "README.md").write_text("# Overview", encoding="utf-8")
    (runtime_health / "BROWSER_ERRORS.md").write_text("# Browser errors", encoding="utf-8")
    (runtime_health / "OTHER.md").write_text("# Outside the allowlist", encoding="utf-8")
    monkeypatch.setattr(knowledge_routes, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(knowledge_routes, "DOCS_ROOT", docs)

    client = make_client()
    login(client)
    response = client.get("/admin/api/knowledge-base")
    assert response.status_code == 200
    assert set(response.json()["all_paths"]) == {
        "docs/runtime-health/README.md",
        "docs/runtime-health/BROWSER_ERRORS.md",
    }
    assert client.get(
        "/admin/api/knowledge-base/document",
        params={"path": "docs/runtime-health/OTHER.md"},
    ).status_code == 404


def test_knowledge_base_searches_content_and_rejects_unknown_paths() -> None:
    client = make_client()
    login(client)

    search = client.get("/admin/api/knowledge-base", params={"q": "botfather"})
    assert search.status_code == 200
    found = {
        document["path"]
        for section in search.json()["sections"]
        for document in section["documents"]
    }
    assert "docs/knowledge-base/LEGAL_DOCUMENTS.md" in found
    assert "docs/knowledge-base/modules/masterclass/COURSE_STRUCTURE_CONTRACT.md" in search.json()["all_paths"]

    traversal = client.get(
        "/admin/api/knowledge-base/document",
        params={"path": "../../.env"},
    )
    assert traversal.status_code == 404


def test_skills_catalog_is_private_and_serves_only_the_prepared_snapshot(tmp_path, monkeypatch) -> None:
    snapshot = tmp_path / "index.html"
    monkeypatch.setattr(knowledge_routes, "SKILL_CATALOG_PATH", snapshot)
    client = make_client()
    url = "/admin/api/knowledge-base/skills-catalog"

    assert client.get(url).status_code == 401
    assert client.get(url, params={"embedded": True}).status_code == 401
    assert client.head(url, params={"embedded": True}).status_code == 401
    login(client)
    unavailable = client.get(url, params={"embedded": True})
    assert unavailable.status_code == 503
    assert client.head(url, params={"embedded": True}).status_code == 503
    assert "frame-ancestors 'self'" in unavailable.headers["content-security-policy"]
    assert unavailable.headers["x-frame-options"] == "SAMEORIGIN"
    assert client.get(url).status_code == 503

    snapshot.write_text("<!doctype html><details><summary>Example skill</summary></details>", encoding="utf-8")
    response = client.get(url, params={"path": "../../.env"})
    assert response.status_code == 200
    assert response.content == snapshot.read_bytes()
    assert response.headers["cache-control"] == "no-store"
    assert "sandbox allow-scripts;" in response.headers["content-security-policy"]
    assert "allow-same-origin" not in response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-frame-options"] == "DENY"
    embedded = client.get(url, params={"embedded": True})
    assert embedded.content == response.content
    head = client.head(url, params={"embedded": True})
    assert head.status_code == 200 and not head.content
    assert head.headers["content-security-policy"] == embedded.headers["content-security-policy"]
    assert embedded.headers["content-security-policy"] == response.headers["content-security-policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    assert embedded.headers["x-frame-options"] == "SAMEORIGIN"
    assert url in client.get("/admin/knowledge-base").text
    assert all("skill-catalog" not in path for path in client.get("/admin/api/knowledge-base").json()["all_paths"])


def project_map_payload(*, schema_version: int = 1) -> dict:
    return {
        "schema_version": schema_version,
        "modules": [
            {
                "id": "project-knowledge-viewer",
                "parent": None,
                "card": "docs/knowledge-base/OWNER_PROJECT_GUIDE.md",
                "title": "Карта проекта",
                "summary": "Навигация по модулям.",
                "document_status": "current",
                "implementation_status": "implemented",
                "capabilities": ["Показывает связи"],
                "boundary": "Не редактирует registry.",
                "truths": ["docs/modules.toml"],
                "runtime_services": ["backend"],
                "admin_urls": ["/admin/knowledge-base"],
                "public_urls": [],
                "sources": [],
                "relations": {
                    "reads_from": [],
                    "writes_to": [],
                    "depends_on": [],
                    "events_in": [],
                    "events_out": [],
                },
                "files": [],
                "routes": [],
                "tables": [],
                "symbols": [],
                "plans": [],
            }
        ],
        "relations": [],
        "files": [],
        "routes": [],
        "tables": [],
        "symbols": [],
        "derived_outputs": [],
        "plans": [],
        "cross_project_plans": [],
    }


def write_project_map(
    path: Path,
    *,
    schema_version: int = 1,
    payload: dict | None = None,
) -> None:
    path.write_text(
        json.dumps(
            payload or project_map_payload(schema_version=schema_version),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_project_map_returns_checked_in_manifest(
    tmp_path: Path,
    monkeypatch,
) -> None:
    manifest = tmp_path / "module-inventory.json"
    write_project_map(manifest)
    monkeypatch.setattr(knowledge_routes, "PROJECT_MAP_PATH", manifest)
    client = make_client()
    login(client)

    response = client.get("/admin/api/project-map")

    assert response.status_code == 200
    assert response.json()["schema_version"] == 1
    assert response.json()["modules"][0]["id"] == "project-knowledge-viewer"


def test_admin_catalog_opens_the_section_guide_without_client_context(tmp_path, monkeypatch):
    manifest = tmp_path / "module-inventory.json"
    payload = project_map_payload()
    payload["modules"][0]["admin_catalog"] = [
        {"url": "/admin/client-diary?view=apps", "category": "clients", "guide": "docs/CLIENT_DASHBOARD.md"},
        {"url": "/admin/strength", "category": "applications"},
        {"url": "/admin/personal/health", "category": "external", "hub_section": "personal"},
    ]
    write_project_map(manifest, payload=payload)
    monkeypatch.setattr(knowledge_routes, "PROJECT_MAP_PATH", manifest)
    client = make_client()
    assert client.get("/admin/api/navigation").status_code == 401
    login(client)

    dashboard, strength, personal = client.get("/admin/api/navigation?user=private").json()["modules"][0]["admin_catalog"]
    assert dashboard["wiki_url"] == "/admin/knowledge-base?view=documents#docs%2FCLIENT_DASHBOARD.md"
    assert strength["wiki_url"] == "/admin/knowledge-base?view=documents#docs%2Fknowledge-base%2FOWNER_PROJECT_GUIDE.md"
    assert "wiki_url" not in personal


def test_project_map_serves_generated_repository_inventory() -> None:
    client = make_client()
    login(client)

    response = client.get("/admin/api/project-map")

    assert response.status_code == 200
    assert response.json()["schema_version"] == 1
    assert any(
        module["id"] == "admin.project-knowledge"
        for module in response.json()["modules"]
    )


def test_project_map_reports_missing_invalid_and_unknown_artifacts(
    tmp_path: Path,
    monkeypatch,
) -> None:
    manifest = tmp_path / "module-inventory.json"
    monkeypatch.setattr(knowledge_routes, "PROJECT_MAP_PATH", manifest)
    client = make_client()
    login(client)

    missing = client.get("/admin/api/project-map")
    assert missing.status_code == 503
    assert missing.json()["detail"] == "project map is temporarily unavailable"

    manifest.write_text("not json", encoding="utf-8")
    invalid = client.get("/admin/api/project-map")
    assert invalid.status_code == 503

    write_project_map(manifest, schema_version=2)
    unsupported = client.get("/admin/api/project-map")
    assert unsupported.status_code == 503
    assert unsupported.json()["detail"] == "project map schema is not supported"

    missing_array = project_map_payload()
    missing_array.pop("relations")
    write_project_map(manifest, payload=missing_array)
    assert client.get("/admin/api/project-map").status_code == 503

    duplicate_id = project_map_payload()
    duplicate_id["modules"].append(dict(duplicate_id["modules"][0]))
    write_project_map(manifest, payload=duplicate_id)
    assert client.get("/admin/api/project-map").status_code == 503

    invalid_relations = project_map_payload()
    invalid_relations["modules"][0]["relations"].pop("reads_from")
    write_project_map(manifest, payload=invalid_relations)
    assert client.get("/admin/api/project-map").status_code == 503


def test_control_portal_redirects_to_the_single_admin_catalog() -> None:
    client = make_client()
    login(client)

    response = client.get("/control", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
