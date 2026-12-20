from __future__ import annotations

import json
import re
from pathlib import Path
from functools import lru_cache
from typing import Any
from urllib.parse import quote

import markdown
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse

from app.auth import require_admin


router = APIRouter()
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOCS_ROOT = PROJECT_ROOT / "docs"
PROJECT_MAP_PATH = DOCS_ROOT / "generated" / "module-inventory.json"
SKILL_CATALOG_PATH = Path("/var/lib/edabalans/skill-catalog/index.html")
PROJECT_MAP_SCHEMA_VERSION = 1
PROJECT_MAP_ARRAY_FIELDS = (
    "modules",
    "relations",
    "files",
    "routes",
    "tables",
    "symbols",
    "derived_outputs",
    "plans",
    "cross_project_plans",
)
MODULE_ARRAY_FIELDS = (
    "capabilities",
    "truths",
    "runtime_services",
    "admin_urls",
    "public_urls",
    "sources",
    "files",
    "routes",
    "tables",
    "symbols",
    "plans",
)
MODULE_RELATION_FIELDS = (
    "reads_from",
    "writes_to",
    "depends_on",
    "events_in",
    "events_out",
)

STATUS_RE = re.compile(r"^Статус:\s*`?([^`\n]+)`?", re.MULTILINE | re.IGNORECASE)
TITLE_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
def grouped_paths() -> list[tuple[str, str, Path, list[Path]]]:
    knowledge_root = DOCS_ROOT / "knowledge-base"
    plans_root = DOCS_ROOT / "plans"
    start_files = [
        PROJECT_ROOT / "PROJECT_CONTEXT.md",
        PROJECT_ROOT / "ARCHITECTURE.md",
        DOCS_ROOT / "README.md",
    ]
    runtime_health_files = [
        DOCS_ROOT / "runtime-health" / "README.md",
        DOCS_ROOT / "runtime-health" / "BROWSER_ERRORS.md",
    ]
    working_files = sorted(
        [path for path in DOCS_ROOT.glob("*.md") if path.name != "README.md"]
        + [path for path in runtime_health_files if path.is_file()]
    )
    return [
        ("start", "С чего начать", PROJECT_ROOT, [path for path in start_files if path.is_file()]),
        ("knowledge", "База знаний", knowledge_root, sorted(knowledge_root.rglob("*.md"))),
        ("working", "Проект и эксплуатация", DOCS_ROOT, working_files),
        ("plans", "Планы", plans_root, sorted(plans_root.rglob("*.md"))),
    ]


def document_path(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def document_meta(path: Path, root: Path, query: str = "") -> dict[str, object] | None:
    content = path.read_text(encoding="utf-8")
    title_match = TITLE_RE.search(content)
    status_match = STATUS_RE.search(content)
    title = title_match.group(1).strip() if title_match else path.stem.replace("_", " ").title()
    relative_parts = list(path.relative_to(root).parts)
    if relative_parts and relative_parts[-1].lower() == "readme.md":
        relative_parts[-1] = "Обзор"
    else:
        relative_parts[-1] = title

    match = ""
    if query:
        folded = query.casefold()
        haystack = f"{title}\n{document_path(path)}\n{content}".casefold()
        if folded not in haystack:
            return None
        for line in content.splitlines():
            if folded in line.casefold():
                match = re.sub(r"[`*_>#\[\]]", "", line).strip()[:240]
                break

    return {
        "path": document_path(path),
        "title": title,
        "status": status_match.group(1).strip() if status_match else "",
        "parts": relative_parts,
        "match": match,
    }


def catalog(query: str = "") -> list[dict[str, object]]:
    sections = []
    for code, title, root, paths in grouped_paths():
        documents = [document_meta(path, root, query) for path in paths]
        visible = [item for item in documents if item is not None]
        if visible:
            sections.append({"code": code, "title": title, "documents": visible})
    return sections


def allowed_documents() -> dict[str, Path]:
    return {
        document_path(path): path
        for _, _, _, paths in grouped_paths()
        for path in paths
    }


def read_project_map(path: Path | None = None) -> dict[str, Any]:
    """Read the generated map without scanning the repository at request time."""
    source = path or PROJECT_MAP_PATH
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=503,
            detail="project map is temporarily unavailable",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=503, detail="project map has an invalid format")
    if payload.get("schema_version") != PROJECT_MAP_SCHEMA_VERSION:
        raise HTTPException(status_code=503, detail="project map schema is not supported")
    if any(not isinstance(payload.get(field), list) for field in PROJECT_MAP_ARRAY_FIELDS):
        raise HTTPException(status_code=503, detail="project map has an invalid format")
    modules = payload["modules"]

    module_ids: set[str] = set()
    for module in modules:
        if not isinstance(module, dict):
            raise HTTPException(status_code=503, detail="project map has an invalid format")
        module_id = module.get("id")
        if not isinstance(module_id, str) or not module_id or module_id in module_ids:
            raise HTTPException(status_code=503, detail="project map has an invalid format")
        if module.get("parent") is not None and not isinstance(module.get("parent"), str):
            raise HTTPException(status_code=503, detail="project map has an invalid format")
        if any(not isinstance(module.get(field), str) for field in (
            "card", "title", "summary", "boundary", "document_status", "implementation_status"
        )):
            raise HTTPException(status_code=503, detail="project map has an invalid format")
        if any(not isinstance(module.get(field), list) for field in MODULE_ARRAY_FIELDS):
            raise HTTPException(status_code=503, detail="project map has an invalid format")
        relations = module.get("relations")
        if not isinstance(relations, dict) or any(
            not isinstance(relations.get(field), list)
            for field in MODULE_RELATION_FIELDS
        ):
            raise HTTPException(status_code=503, detail="project map has an invalid format")
        module_ids.add(module_id)

    return payload


@lru_cache(maxsize=1)
def _navigation_snapshot(path: str, modified: int, size: int, include_unlisted: bool) -> dict[str, Any]:
    data = read_project_map(Path(path))
    modules = []
    without_workspace = []
    for module in data["modules"]:
        catalog = []
        for item in module.get("admin_catalog", ()):
            entry = dict(item)
            guide = entry.pop("guide", None)
            if guide:
                entry["wiki_url"] = "/admin/knowledge-base?view=documents#" + quote(guide, safe="")
            elif entry.get("hub_section", "project") == "project" and entry["category"] not in {
                "knowledge", "external", "external_projects",
            }:
                entry["wiki_url"] = "/admin/knowledge-base?view=documents#" + quote(module["card"], safe="")
            catalog.append(entry)
        if catalog:
            modules.append({"id": module["id"], "admin_catalog": catalog})
        elif include_unlisted:
            module_id = module["id"]
            group = module_id.split(".", 1)[0]
            if module["implementation_status"] == "planned" and module.get("parent"):
                reason = "Запланировано. Рабочий экран ещё не введён."
            elif not module.get("parent"):
                reason = "Объединяет связанные модули в карте системы."
            elif module_id == "products.public-site":
                reason = "Работает на публичном сайте."
            elif module_id == "admin.nocodb":
                reason = "Служебный интерфейс с отдельным доступом."
            elif group == "messaging":
                reason = "Работает внутри контура ботов Telegram и MAX."
            elif group == "operations":
                reason = "Внутренняя эксплуатация, данные или автоматизация."
            elif module_id == "platform.auth":
                reason = "Общий вход и доступ для кабинета и приложений."
            elif group == "products":
                reason = "Часть сайта, курса или приложения."
            else:
                reason = "В реестре пока нет отдельной ссылки в админке."
            without_workspace.append({
                "title": module["title"],
                "summary": module["summary"],
                "reason": reason,
            })
    result = {"modules": modules}
    if include_unlisted:
        result["without_workspace"] = without_workspace
    return result


@router.get("/admin/api/navigation")
def admin_navigation(
    response: Response, include_unlisted: bool = False, _: str = Depends(require_admin),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        stat = PROJECT_MAP_PATH.stat()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="navigation is temporarily unavailable") from exc
    return _navigation_snapshot(str(PROJECT_MAP_PATH), stat.st_mtime_ns, stat.st_size, include_unlisted)


@router.get("/admin/api/knowledge-base")
def knowledge_catalog(
    q: str = Query(default="", max_length=120),
    _: str = Depends(require_admin),
) -> dict[str, object]:
    sections = catalog(q.strip())
    return {
        "sections": sections,
        "count": sum(len(section["documents"]) for section in sections),
        "query": q.strip(),
        "all_paths": sorted(allowed_documents()),
    }


@router.get("/admin/api/project-map")
def project_map(
    _: str = Depends(require_admin),
) -> dict[str, Any]:
    return read_project_map()


@router.get("/admin/api/knowledge-base/document")
def knowledge_document(
    path: str = Query(min_length=1, max_length=500),
    _: str = Depends(require_admin),
) -> dict[str, str]:
    source = allowed_documents().get(path)
    if source is None:
        raise HTTPException(status_code=404, detail="document not found")
    content = source.read_text(encoding="utf-8")
    meta = document_meta(source, source.parent)
    # Only reviewed, version-controlled project documents are allowed here.
    # Do not use this renderer for uploaded files or external skill snapshots.
    html = markdown.markdown(content, extensions=["extra", "sane_lists", "toc"])
    return {
        "path": path,
        "title": str(meta["title"]),
        "status": str(meta["status"]),
        "html": html,
    }


@router.head("/admin/api/knowledge-base/skills-catalog", include_in_schema=False)
@router.get("/admin/api/knowledge-base/skills-catalog", include_in_schema=False)
def knowledge_skills_catalog(embedded: bool = False, _: str = Depends(require_admin)) -> Response:
    ancestors = "'self'" if embedded else "'none'"
    headers = {
        "Cache-Control": "no-store",
        "Content-Security-Policy": (
            "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
            f"style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors {ancestors}"
        ),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "SAMEORIGIN" if embedded else "DENY",
        "X-Robots-Tag": "noindex, nofollow",
    }
    if not SKILL_CATALOG_PATH.is_file():
        return Response("Каталог навыков ещё не загружен.", status_code=503, media_type="text/plain", headers=headers)
    return FileResponse(SKILL_CATALOG_PATH, media_type="text/html", headers=headers)
