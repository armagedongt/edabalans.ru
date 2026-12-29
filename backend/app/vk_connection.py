"""Owner-only VK ID web authorization. No automatic publication or account linking."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request as HTTPRequest, build_opener

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.routing import APIRoute
from starlette.datastructures import QueryParams

from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, ACCOUNT_VIEW_HEADER
from app.auth import ADMIN_COOKIE, session_admin
from app.config import get_settings
from app.site_links import admin_site_origin


class PrivateCallbackRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private_handler(request: Request):
            # Uvicorn reads this scope when writing the access log.
            _ = request.query_params
            request.scope["query_string"] = b""
            return await handler(request)

        return private_handler


router = APIRouter(prefix="/admin/vk", include_in_schema=False, route_class=PrivateCallbackRoute)
CALLBACK = admin_site_origin() + "/admin/vk/callback"
COOKIE = "__Host-vk-attempt"
RETURN_COOKIE = "__Host-vk-return"
LIFETIME = 600
ALLOWED_SCOPES = frozenset({
    "wall", "groups", "photos", "friends", "stories", "docs", "video",
    "status", "notifications", "stats", "notes",
})
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
           "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"}


def owner(request: Request) -> str:
    if (session_admin(request) != ACCOUNT_MANAGER_EMAIL
            or request.url.hostname != urlsplit(admin_site_origin()).hostname
            or ACCOUNT_VIEW_HEADER in request.headers):
        raise HTTPException(403, "Требуется вход владельца", headers=HEADERS)
    return hashlib.sha256(request.cookies[ADMIN_COOKIE].encode()).hexdigest()


def cipher() -> Fernet:
    secret = get_settings().app_auth_secret
    if not secret:
        raise HTTPException(503, "Подключение ВК не настроено", headers=HEADERS)
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("vk-connect-v1\0" + secret).encode()).digest()))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def exchange(params: dict) -> dict:
    req = HTTPRequest("https://id.vk.ru/oauth2/auth", data=urlencode(params).encode(),
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    with build_opener(NoRedirect).open(req, timeout=12) as result:
        return json.load(result)


@router.get("/start")
def start(request: Request):
    session = owner(request)
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        raise HTTPException(403, "Начните вход из админки", headers=HEADERS)
    settings = get_settings()
    app_id = settings.vk_client_id
    scope = settings.vk_scopes
    if not app_id or not scope:
        return PlainTextResponse("Сначала укажите ID приложения и подтверждённые права ВК.",
                                 status_code=503, headers=HEADERS)
    requested = scope.split()
    if not re.fullmatch(r"[1-9][0-9]{0,18}", app_id) or not requested or not set(requested) <= ALLOWED_SCOPES:
        return PlainTextResponse("Проверьте ID приложения и права ВК.", status_code=400, headers=HEADERS)
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    fields = {"client_id": app_id, "redirect_uri": CALLBACK, "state": state, "scope": scope,
              "code_challenge": challenge, "code_challenge_method": "S256", "response_type": "code"}
    response = RedirectResponse("https://id.vk.ru/authorize?" + urlencode(fields), headers=HEADERS)
    attempt = {"session": session, "app": app_id, "state": state, "verifier": verifier}
    response.set_cookie(COOKIE, cipher().encrypt(json.dumps(attempt).encode()).decode(),
                        max_age=LIFETIME, secure=True, httponly=True, samesite="lax")
    return response


def save_pending(result: dict, app_id: str, device_id: str) -> None:
    # The operator verifies the account before promoting a key. Never replace a pending key.
    directory = Path(tempfile.gettempdir()) / "edabalans-vk-pending"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or (os.name == 'posix' and directory.stat().st_mode & 0o077):
        raise OSError("Private directory required")
    token_fields = ('user_id', 'access_token', 'refresh_token', 'expires_in', 'scope', 'token_type')
    details = {key: result[key] for key in token_fields if key in result}
    data = cipher().encrypt(json.dumps({'app': app_id, 'device_id': device_id, 'response': details}).encode())
    fd = os.open(directory / "pending", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)


@router.get("/callback")
def callback(request: Request):
    # A cross-site navigation can omit the Strict admin cookie. Finish the
    # exchange only after a same-origin request restores the owner session.
    if (ADMIN_COOKIE not in request.cookies and COOKIE in request.cookies
            and request.url.hostname == urlsplit(admin_site_origin()).hostname
            and ACCOUNT_VIEW_HEADER not in request.headers):
        query = request.query_params
        try:
            attempt = json.loads(cipher().decrypt(request.cookies[COOKIE].encode(), ttl=LIFETIME))
            if (not hmac.compare_digest(attempt["state"], query.get("state", ""))
                    or any(len(query.getlist(k)) != 1 or not query[k] for k in ("state", "code", "device_id"))
                    or "error" in query):
                raise ValueError
        except (InvalidToken, ValueError, TypeError):
            return PlainTextResponse("Вход не подтверждён. Начните заново.", status_code=400, headers=HEADERS)
        data = {k: query[k] for k in ("state", "code", "device_id")}
        ticket = cipher().encrypt(json.dumps(data).encode()).decode()
        if len(ticket) > 3800:
            return PlainTextResponse("Слишком длинный ответ ВК.", status_code=400, headers=HEADERS)
        nonce = secrets.token_urlsafe(24)
        headers = {**HEADERS, "Content-Security-Policy":
                   f"default-src 'none'; script-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'"}
        response = HTMLResponse(
            '<!doctype html><meta charset="utf-8"><title>Вход в VK</title>'
            '<a href="/admin/vk/finish">Завершить вход</a>'
            f'<script nonce="{nonce}">location.replace("/admin/vk/finish")</script>', headers=headers)
        response.set_cookie(RETURN_COOKIE, ticket, max_age=60, secure=True, httponly=True, samesite="strict")
        return response
    return complete(request, request.query_params)


@router.get("/finish")
def finish(request: Request):
    owner(request)
    try:
        ticket = request.cookies.get(RETURN_COOKIE, "")
        data = json.loads(cipher().decrypt(ticket.encode(), ttl=60))
    except (InvalidToken, ValueError, TypeError):
        return PlainTextResponse("Вход не подтверждён. Начните заново.", status_code=400, headers=HEADERS)
    response = complete(request, QueryParams(data))
    response.delete_cookie(RETURN_COOKIE, secure=True, httponly=True, samesite="strict")
    return response


def complete(request: Request, query: QueryParams):
    session = owner(request)
    try:
        attempt = json.loads(cipher().decrypt(request.cookies.get(COOKIE, "").encode(), ttl=LIFETIME))
        if (attempt["app"] != get_settings().vk_client_id
                or not hmac.compare_digest(attempt["session"], session)
                or not hmac.compare_digest(attempt["state"], query.get("state", ""))
                or any(len(query.getlist(k)) != 1 for k in ("state", "code", "device_id"))
                or not query["code"] or not query["device_id"] or "error" in query):
            raise ValueError
    except (InvalidToken, ValueError, TypeError):
        return PlainTextResponse("Вход не подтверждён. Начните заново.", status_code=400, headers=HEADERS)
    params = {"grant_type": "authorization_code", "client_id": attempt["app"], "redirect_uri": CALLBACK,
              "state": attempt["state"], "code_verifier": attempt["verifier"],
              "code": query["code"], "device_id": query["device_id"]}
    try:
        result = exchange(params)
        if result.get("state") != attempt["state"] or not result.get("access_token") or not result.get("user_id"):
            raise ValueError
        save_pending(result, attempt["app"], query["device_id"])
        response = PlainTextResponse("ВК вернул ключ. Нужна проверка профиля и прав.", headers=HEADERS)
    except (OSError, ValueError, TypeError, AttributeError):
        response = PlainTextResponse("Не удалось завершить вход через ВК.", status_code=502, headers=HEADERS)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
    return response
