"""Read-only owner view of a server-side Instagram Direct snapshot."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, ACCOUNT_VIEW_HEADER
from app.admin_assets import admin_file
from app.auth import session_admin
from app.site_links import admin_site_origin

router = APIRouter(prefix="/admin/instagram-direct", include_in_schema=False)
ROOT = Path("/srv/edabalans-instagram-direct")
PRIVATE = {
    "Cache-Control": "private, no-store",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'; style-src 'self' 'unsafe-inline'"
    ),
}


def require_owner(request: Request) -> None:
    actor = session_admin(request)
    if (
        not actor or actor.strip().lower() != ACCOUNT_MANAGER_EMAIL
        or request.url.hostname != urlsplit(admin_site_origin()).hostname
        or ACCOUNT_VIEW_HEADER in request.headers
        or (request.url.path != "/admin/instagram-direct/"
            and request.headers.get("sec-fetch-site") in {"cross-site", "same-site"})
    ):
        raise HTTPException(403, "Доступ только для владельца", headers=PRIVATE)


def snapshot() -> list[dict]:
    try:
        index = ROOT / "chats.json"
        if index.is_symlink():
            raise ValueError
        return json.loads(index.read_bytes())
    except (OSError, ValueError):
        raise HTTPException(503, "Архив пока недоступен", headers=PRIVATE) from None


@router.get("/")
def viewer(request: Request):
    if not session_admin(request) and request.url.hostname == urlsplit(admin_site_origin()).hostname:
        return RedirectResponse("/admin?next=/admin/instagram-direct/", status_code=303, headers=PRIVATE)
    require_owner(request)
    return admin_file("instagram-direct.html", headers=PRIVATE)


@router.get("/viewer.js")
def script(request: Request):
    require_owner(request)
    return FileResponse(Path(__file__).parent / "static/instagram-direct.js", headers=PRIVATE,
                        media_type="text/javascript")


@router.get("/messages")
def messages(request: Request):
    require_owner(request)
    return JSONResponse(snapshot(), headers=PRIVATE)


@router.get("/media/{key}")
def media(request: Request, key: str):
    require_owner(request)
    if re.fullmatch(r"[a-f0-9]{64}", key):
        path = ROOT / key
        if not path.is_symlink() and path.is_file():
            for chat in snapshot():
                avatar = chat.get("avatar")
                if avatar and avatar["key"] == key and avatar["type"] in {"image/jpeg", "image/png"}:
                    return FileResponse(path, headers=PRIVATE, media_type=avatar["type"])
                for message in chat["messages"]:
                    for item in message["images"]:
                        if item and item["key"] == key and item["type"] in {"image/jpeg", "image/png", "video/mp4"}:
                            return FileResponse(path, headers=PRIVATE, media_type=item["type"])
    raise HTTPException(404, "Вложение недоступно", headers=PRIVATE)
