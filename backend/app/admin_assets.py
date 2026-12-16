"""Render administrative HTML and version code without caching personal data."""

import hashlib
import re
from functools import lru_cache
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import FileResponse, HTMLResponse


STATIC_DIR = Path(__file__).resolve().parent / "static"
ASSET_LINK = re.compile(
    r'''((?:src|href)=["'])(/(?:admin/static/|crm/)([\w.-]+\.(?:js|css)))(?:\?[^"']*)?(["'])'''
)
SPRITE_USE = re.compile(
    r'''(<use\b[^>]*?\s(?:xlink:)?href\s*=\s*(["']))/assets/ui-icons/lucide\.svg(?:\?[^#"'\s]+)?#([a-z0-9-]+)\2'''
)
SPRITE_SYMBOL = re.compile(r'<symbol id="([a-z0-9-]+)"[^>]*>.*?</symbol>', re.DOTALL)
BODY_START = re.compile(r"<body(?:\s[^>]*)?>", re.IGNORECASE)


@lru_cache(maxsize=128)
def _digest(path: str, modified: int, size: int) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def asset_version(path: Path) -> str:
    stat = path.stat()
    return _digest(str(path), stat.st_mtime_ns, stat.st_size)


def version_admin_html(source: str) -> str:
    def replace(match: re.Match) -> str:
        path = STATIC_DIR / match[3]
        if not path.is_file():
            return match[0]
        return f'{match[1]}{match[2]}?v={asset_version(path)}{match[4]}'

    return ASSET_LINK.sub(replace, source)


@lru_cache(maxsize=1)
def _icon_symbols(path: Path, version: str) -> dict[str, str]:
    return {match[1]: match[0] for match in SPRITE_SYMBOL.finditer(path.read_text(encoding="utf-8"))}


def embedded_ui_icons(names: set[str], prefix: str, *, app_id: str = "") -> str:
    path = STATIC_DIR / "ui-icons" / "lucide.svg"
    symbols = _icon_symbols(path, asset_version(path))
    used = [
        symbols[name].replace(f'id="{name}"', f'id="{prefix}{name}"', 1)
        for name in sorted(names)
        if name in symbols
    ]
    if not used:
        return ""
    marker = f' id="ed-app-icon-definitions-{app_id}"' if app_id else ""
    return (
        f'<svg{marker} aria-hidden="true" width="0" height="0" style="position:absolute"><defs>'
        + "".join(used)
        + "</defs></svg>"
    )


def render_admin_html(source: str) -> str:
    source = version_admin_html(source)
    if not SPRITE_USE.search(source) or not BODY_START.search(source):
        return source

    path = STATIC_DIR / "ui-icons" / "lucide.svg"
    symbols = _icon_symbols(path, asset_version(path))
    used = set()

    def replace(match: re.Match) -> str:
        name = match[3]
        if name not in symbols:
            return match[0]
        local_id = f"admin-ui-{name}"
        used.add(name)
        return f"{match[1]}#{local_id}{match[2]}"

    source = SPRITE_USE.sub(replace, source)
    if not used:
        return source
    sprite = embedded_ui_icons(used, "admin-ui-")
    return BODY_START.sub(lambda match: match[0] + sprite, source, count=1)


def admin_file(name: str, request: Request | None = None, *, headers: dict[str, str] | None = None) -> Response:
    path = STATIC_DIR / name
    if path.suffix == ".html":
        return HTMLResponse(
            render_admin_html(path.read_text(encoding="utf-8")),
            headers=headers if headers is not None else {"Cache-Control": "no-store"},
        )
    if request is not None and path.suffix in {".js", ".css"}:
        version = asset_version(path)
        headers = {
            "Cache-Control": (
                "private, max-age=31536000, immutable"
                if request.query_params.get("v") == version
                else "private, no-cache"
            ),
            "ETag": f'"{version}"',
        }
        # The caller checks the session before allowing a cached response.
        validators = request.headers.get("if-none-match", "").split(",")
        if any(value.strip().removeprefix("W/") in {headers["ETag"], "*"} for value in validators):
            return Response(status_code=304, headers=headers)
        return FileResponse(path, headers=headers)
    return FileResponse(path, headers={"Cache-Control": "no-store"})
