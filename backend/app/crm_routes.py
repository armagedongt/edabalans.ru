from __future__ import annotations

import logging
import os
import secrets
import re
import uuid
import time
from hashlib import sha256
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Path as ApiPath, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasicCredentials
from pydantic import BaseModel, Field, HttpUrl, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.account_auth_routes import native_session_actor
from app.auth import (
    ADMIN_COOKIE,
    ADMIN_SESSION_SECONDS,
    admin_cookie_domain,
    admin_identity,
    admin_session_token,
    require_admin,
    security,
    session_admin,
    valid_admin_credentials,
)
from app.config import Settings, get_settings
from app.admin_assets import admin_file, render_admin_html
from app.client_diary import PREFIX as TRAINING_NOTE_PREFIX, TrainingCorrection, correction_notes, readable_note
from app.site_links import public_site_origin
from app.post_order import SaveOrder, read_board, save_board
from app.crm_history import (
    PAID_EVIDENCE_STATES, add_question, evidence_for, historical_purchases, questions, set_question_state, unassigned_evidence,
)
from app.crm_service import (
    add_note,
    add_tag,
    list_tags,
    list_payments,
    list_payment_products,
    list_users,
    summary,
    merge_tag,
    update_tag,
    update_user,
    user_detail,
    list_access_reviews,
    link_user_email,
    set_access_review,
    grant_manual_access,
    revoke_manual_access,
    pause_manual_access,
    resume_manual_access,
    reveal_account_password,
    reset_account_password,
    list_resources,
    course_access_states,
    update_course_access_state,
    create_manual_account,
    set_manual_course_policy,
)
from app.application_access_service import set_manual_application_start
from app.account_onboarding_service import _decrypt_bundle, direct_credential_email_configuration_error, queue_admin_message_email
from app.admin_client_diary_share import ClientShareData, client_snapshot
from app.database import get_db
from app.models import AccountOnboarding, AdminAppEdit, ClientNote, User, UserEmail
from app.app_service import normalize_email
from app.client_diary_share_store import share_store_lock

STATIC_DIR = Path(__file__).resolve().parent / "static"
PRIVATE_DIARY_DIR = Path("/var/lib/edabalans/client-diaries")
PRIVATE_DIARY_SHARE_DIR = Path("/var/lib/edabalans/client-diary-shares")
router = APIRouter()
logger = logging.getLogger(__name__)


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=255)


class NoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=10_000)


class NoteUpdate(NoteCreate):
    previous_body: str = Field(max_length=10_000)


class DiaryCategory(BaseModel):
    portions: float = Field(ge=0, allow_inf_nan=False)
    score: float = Field(allow_inf_nan=False)
    variety: bool | None


class DiaryOldDqs(BaseModel):
    total: float = Field(allow_inf_nan=False)
    categories: list[DiaryCategory]


class DiaryTrainingSession(BaseModel):
    id: str | None = Field(default=None, max_length=160)
    details: str | None = Field(default=None, max_length=4000)
    strength_session_id: str | None = Field(default=None, max_length=100)
    start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    type: str
    moving_seconds: int | None = Field(default=None, ge=0)
    elapsed_seconds: int | None = Field(default=None, ge=0)
    kcal_total: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    kcal_active: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    active_estimated: bool = False
    basal_kcal_day: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    duration_basis: Literal["elapsed", "moving"] = "elapsed"
    source_url: HttpUrl | None = None

    @model_validator(mode="after")
    def check_active_calories(self):
        if self.source_url is None and (self.id is None or not self.id.strip()):
            raise ValueError("sessions without a source URL require a stable id")
        if self.kcal_active is not None and self.kcal_total is not None and self.kcal_active > self.kcal_total:
            raise ValueError("active calories exceed total")
        if self.active_estimated and (self.kcal_active is None or self.basal_kcal_day is None):
            raise ValueError("estimated active calories require a value and basal rate")
        return self


class DiaryEnergySummary(BaseModel):
    start: date
    end: date
    active: float = Field(ge=0, allow_inf_nan=False)
    resting: float = Field(ge=0, allow_inf_nan=False)
    total: float = Field(ge=0, allow_inf_nan=False)
    source: str


class DiaryMealBreakdown(BaseModel):
    breakfast: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    lunch: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    dinner: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    snacks: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    reported_total: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    count: int | None = Field(default=None, ge=0)


class ImportedDiaryDay(BaseModel):
    date: date
    closed: bool | None = None
    food_complete: bool | None = None
    workouts_complete: bool | None = None
    note: str | None = Field(default=None, max_length=10_000)
    weight: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    steps: int | None = Field(default=None, ge=0)
    steps_qualifier: Literal["", ">", "≥"] = ""
    kcal: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    protein: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    fat: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    carbs: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    activity: str | None = None
    alcohol: str | None = None
    legacy_dqs: DiaryOldDqs | None = None
    meals: DiaryMealBreakdown | None = None
    source: str = ""
    training_sessions: list[DiaryTrainingSession] | None = None


class ImportedDiary(BaseModel):
    categories: list[str]
    days: list[ImportedDiaryDay]
    table_from: date | None = None
    period_from: date | None = None
    energy_summaries: list[DiaryEnergySummary] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_days(self) -> ImportedDiary:
        if len({day.date for day in self.days}) != len(self.days):
            raise ValueError("duplicate diary dates")
        if any(day.legacy_dqs and len(day.legacy_dqs.categories) != len(self.categories) for day in self.days):
            raise ValueError("diary category count does not match the import")
        return self


class PrivateDiarySnapshot(BaseModel):
    data: ImportedDiary
    prior_note_ids: list[uuid.UUID]
    outdated: bool = False


def _private_diary_path(user_id: uuid.UUID) -> Path:
    return PRIVATE_DIARY_DIR / f"{user_id}.json"


_DIARY_SHARE_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_DIARY_SHARE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


def _diary_share_html(token: str, root: Path | None = None) -> Path:
    digest = sha256(token.encode("ascii")).hexdigest()
    return (PRIVATE_DIARY_SHARE_DIR if root is None else root) / f"shared-{digest}.html"


def _diary_share_at(token: str, root: Path) -> tuple[uuid.UUID, Path] | None:
    """Resolve one complete token/owner/snapshot set; never mix storage roots."""
    if not _DIARY_SHARE_TOKEN.fullmatch(token):
        return None
    target = _diary_share_html(token, root)
    try:
        owner = uuid.UUID(target.with_suffix(".owner").read_text(encoding="ascii").strip())
        if ((root / f"{owner}.share").read_text(encoding="ascii").strip() == token
            and target.is_file()):
            return owner, target
    except (OSError, UnicodeError, ValueError):
        pass
    return None


def _resolve_diary_share(token: str) -> tuple[uuid.UUID, Path] | None:
    if not _DIARY_SHARE_TOKEN.fullmatch(token):
        return None
    # The new owner sidecar is also the migration/revocation authority. A
    # removed pointer must not resurrect the immutable legacy publication.
    if _diary_share_html(token).with_suffix(".owner").exists():
        return _diary_share_at(token, PRIVATE_DIARY_SHARE_DIR)
    return _diary_share_at(token, PRIVATE_DIARY_DIR)


def _client_diary_share_token(user_id: uuid.UUID) -> str | None:
    for root in (PRIVATE_DIARY_SHARE_DIR, PRIVATE_DIARY_DIR):
        try:
            token = (root / f"{user_id}.share").read_text(encoding="ascii").strip()
            resolved = _resolve_diary_share(token)
            if resolved is not None and resolved[0] == user_id:
                return token
        except (OSError, UnicodeError):
            pass
    return None


@router.get("/client-diary-share", include_in_schema=False)
def public_diary_share_shell() -> Response:
    return HTMLResponse(
        """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Дневник</title>
<style>body{margin:0;font:16px/1.5 system-ui,sans-serif;color:#142a40}iframe{display:block;width:100%;height:100dvh;border:0}main{max-width:28rem;margin:12vh auto;padding:0 20px}main a,main button{display:inline-block;margin:0 12px 12px 0;font:inherit;color:#145b91}</style>
<p id="status">Для просмотра откройте ссылку целиком.</p>
<script>
function showSnapshot() {
  const token=location.hash.slice(1);
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
    const status=document.createElement("p"); status.textContent="Для просмотра откройте ссылку целиком.";
    document.body.replaceChildren(status); return;
  }
  const frame=document.createElement("iframe");
  frame.name="diary"; frame.title="Дневник"; frame.setAttribute("sandbox","allow-scripts");
  const form=document.createElement("form");
  form.method="post"; form.action=location.pathname; form.target=frame.name; form.hidden=true;
  const key=document.createElement("input"); key.name="key"; key.value=token; form.append(key);
  document.body.replaceChildren(frame,form); form.submit(); key.value="";
}
addEventListener("message",event=>{
  const frame=document.querySelector('iframe[name="diary"]');
  if (!frame || event.source!==frame.contentWindow || event.origin!=="null" || event.data!=="diary-login-required") return;
  const panel=document.createElement("main"), heading=document.createElement("h1"), login=document.createElement("a"), retry=document.createElement("button");
  heading.textContent="Войдите, чтобы открыть дневник";
  login.href="/lk"; login.target="_blank"; login.rel="noopener noreferrer"; login.textContent="Войти в кабинет";
  retry.textContent="Я вошёл, открыть дневник"; retry.onclick=showSnapshot;
  panel.append(heading,login,retry); document.body.replaceChildren(panel);
});
addEventListener("hashchange",showSnapshot);
showSnapshot();
</script></html>""",
        headers={
            **_DIARY_SHARE_HEADERS,
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        },
    )


@router.post("/client-diary-share", include_in_schema=False)
async def public_diary_share_snapshot(request: Request, db: Session = Depends(get_db)) -> Response:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 47:
            return HTMLResponse("Ссылка недоступна", 404, headers=_DIARY_SHARE_HEADERS)
        body.extend(chunk)
    if not re.fullmatch(rb"key=[A-Za-z0-9_-]{43}", body):
        return HTMLResponse("Ссылка недоступна", 404, headers=_DIARY_SHARE_HEADERS)
    token = body[4:].decode("ascii")
    resolved = _resolve_diary_share(token)
    if resolved is None:
        return HTMLResponse("Ссылка недоступна", 404, headers=_DIARY_SHARE_HEADERS)
    owner, target = resolved
    if not (PRIVATE_DIARY_DIR / f"{owner}.public").is_file():
        actor = await run_in_threadpool(native_session_actor, request, db)
        if actor is None:
            return HTMLResponse(
                '<!doctype html><meta charset="utf-8"><p>Войдите в личный кабинет.</p>'
                '<script>parent.postMessage("diary-login-required","*")</script>',
                401,
                headers={
                    **_DIARY_SHARE_HEADERS,
                    "Content-Security-Policy": "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'",
                },
            )
        if actor.id != owner:
            return HTMLResponse("Ссылка недоступна", 404, headers=_DIARY_SHARE_HEADERS)
    return FileResponse(
        target,
        media_type="text/html; charset=utf-8",
        headers={
            **_DIARY_SHARE_HEADERS,
            "Content-Security-Policy": "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
        },
    )


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class TagUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    category: str = Field(min_length=1, max_length=32)
    status: str = Field(min_length=1, max_length=32)


class TagMerge(BaseModel):
    target_name: str = Field(min_length=1, max_length=255)


class EmailLink(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class AccessReviewUpdate(BaseModel):
    status: str = Field(max_length=32)
    tilda_status: str = Field(max_length=32)
    note: str | None = Field(default=None, max_length=10_000)


class ResourceAction(BaseModel):
    resource_code: str = Field(min_length=1, max_length=80)


class CoursePolicyUpdate(BaseModel):
    unlock_mode: str = Field(pattern="^(paced|fully_unlocked)$")


class CourseAccessStateIn(BaseModel):
    entitled: bool
    start_open: bool
    all_lessons_open: bool


class AppAccessStateIn(BaseModel):
    start_open: bool


class ManualAccountCreateIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    display_name: str | None = Field(default=None, max_length=255)
    delivery: Literal["email", "copy"] = "email"
    course_ranks: dict[
        Literal["ACCESS_MASTERCLASS", "ACCESS_RECIPES", "ACCESS_CALORIES", "ACCESS_STRENGTH"],
        Literal[1, 2, 3],
    ] = Field(default_factory=dict)
    application_ranks: dict[Literal["dqs", "strength", "metabolism"], Literal[1, 2]] = Field(default_factory=dict)
    telegram: str = Field(default="", max_length=128)
    max: str = Field(default="", max_length=128)


class AdminLogin(BaseModel):
    username: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class EmailMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=10_000)


def protected_file(name: str, request: Request | None = None) -> Response:
    return admin_file(name, request)


@router.get("/admin", include_in_schema=False)
@router.get("/admin/", include_in_schema=False)
def admin_index(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if admin_identity(request, credentials):
        if request.query_params.get("view") == "menu":
            params = dict(request.query_params)
            params.pop("view")
            params.setdefault("section", "project")
            params.setdefault("layout", "list")
            params["applications"] = "managed"
            return RedirectResponse("/admin?" + urlencode(params), status_code=303)
        return protected_file("admin-hub.html", request)
    return protected_file("admin-login.html")


@router.get("/control", include_in_schema=False)
@router.get("/control/", include_in_schema=False)
def control_portal(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?next=/admin", status_code=303)
    return RedirectResponse("/admin", status_code=303)


_PERSONAL_PAGES = {
    "health": ("Здоровье и спорт", ("Обзор", "История", "Материалы")),
    "equipment": ("Каптёрка", ("Вещи и устройства", "Снаряжение", "Сборы")),
    "films": ("Фильмотека", ("Смотрел", "Хочу посмотреть", "Подборки")),
}


@router.get("/admin/personal/{page}", include_in_schema=False, response_class=HTMLResponse)
def admin_personal_page(
    page: str,
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if page not in _PERSONAL_PAGES:
        raise HTTPException(status_code=404, detail="page not found")
    if not admin_identity(request, credentials):
        return RedirectResponse(f"/admin?next=/admin/personal/{page}", status_code=303)
    title, sections = _PERSONAL_PAGES[page]
    items = "".join(f"<li>{section}</li>" for section in sections)
    return HTMLResponse(
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{title}</title></head><body><main>'
        f'<a href="/admin?section=personal">← Личное</a><h1>{title}</h1>'
        f'<ul>{items}</ul></main></body></html>',
        headers={"Cache-Control": "no-store"},
    )


@router.get("/admin/static/{asset_name}", include_in_schema=False)
def admin_asset(
    request: Request,
    asset_name: str = ApiPath(pattern="^((?:client-dashboard-workout-tags\\.mjs|client-dashboard-view\\.(?:mjs|css)|client-dashboard(?:-data|-bootstrap)?\\.(css|js))|pricing-tutorial-overview\\.png|admin-favicon\\.svg|admin\\.css|admin\\.js|admin-(?:hub|workspaces)\\.(css|js)|admin-shell\\.css|admin-shell\\.js|finance-facts\\.css|finance-facts\\.js|admin-session\\.css|admin-login\\.css|admin-login\\.js|marketing\\.css|knowledge-base\\.css|knowledge-base\\.js|knowledge-library\\.css|knowledge-library\\.js|course-structure-editor\\.css|course-structure-editor\\.js|course-material-editor\\.css|course-material-editor\\.js|product-catalog-editor\\.css|product-catalog-editor\\.js|post-order\\.(?:css|js)|editorial\\.css|editorial\\.js|content-catalog\\.css|content-catalog\\.js)$"),
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> FileResponse:
    is_public_asset = asset_name.startswith("admin-login") or asset_name == "admin-favicon.svg"
    if not is_public_asset and not admin_identity(request, credentials):
        raise HTTPException(status_code=401, detail="admin authentication required")
    return protected_file(asset_name, request)


@router.get("/admin-manifest.webmanifest", include_in_schema=False)
def admin_web_manifest() -> Response:
    return FileResponse(STATIC_DIR / "admin.webmanifest", media_type="application/manifest+json")


@router.get("/admin/masterclass-offers-preview", include_in_schema=False)
def masterclass_offers_preview(mode: str = "scenario") -> Response:
    target = "/admin/client-board/" if mode == "client" else "/admin/pricing"
    return RedirectResponse(target, status_code=303)


@router.get("/admin/knowledge-base", include_in_schema=False)
def knowledge_base_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> FileResponse:
    if not admin_identity(request, credentials):
        return protected_file("admin-login.html")
    return protected_file("knowledge-base.html")


@router.get("/admin/post-order", include_in_schema=False)
def post_order_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return protected_file("admin-login.html")
    return protected_file("post-order.html", request)


@router.get("/admin/api/post-order")
def get_post_order(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    return JSONResponse(read_board(db), headers={"Cache-Control": "private, no-store"})


@router.put("/admin/api/post-order")
def put_post_order(
    body: SaveOrder, actor: str = Depends(require_admin), db: Session = Depends(get_db),
):
    return save_board(db, body, actor)


@router.get("/admin/editorial", include_in_schema=False)
def editorial_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return protected_file("admin-login.html")
    return protected_file("editorial.html", request)


@router.get("/admin/library", include_in_schema=False)
def knowledge_library_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> FileResponse:
    if not admin_identity(request, credentials):
        return protected_file("admin-login.html")
    return protected_file("knowledge-library.html")


@router.get("/admin/courses", include_in_schema=False)
def course_editors_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?next=/admin/courses", status_code=303)
    return protected_file("course-editors.html")


@router.get("/admin/courses/{course_code}/structure", include_in_schema=False)
def course_structure_editor_page(
    request: Request,
    course_code: str,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return RedirectResponse(
            f"/admin?next=/admin/courses/{course_code}/structure", status_code=303
        )
    if course_code not in {"masterclass-21", "calories"}:
        raise HTTPException(404, "Курс не найден")
    return protected_file("course-structure-editor.html")


@router.get(
    "/admin/courses/masterclass-21/materials/{step_id}/editor",
    include_in_schema=False,
)
def course_material_editor_page(
    request: Request,
    step_id: str,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        target = f"/admin/courses/masterclass-21/materials/{step_id}/editor"
        return RedirectResponse(f"/admin?{urlencode({'next': target})}", status_code=303)
    if step_id != "day-01-article-02":
        raise HTTPException(404, "Материал пока не подключён к Markdown-редактору")
    return protected_file("course-material-editor.html")


@router.get("/admin/products", include_in_schema=False)
def product_catalog_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?next=/admin/products", status_code=303)
    return protected_file("admin-pricing.html", request)


@router.get("/admin/content", include_in_schema=False)
def content_catalog_page(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?next=/admin/content", status_code=303)
    return protected_file("content-catalog.html")

@router.get("/admin/users", include_in_schema=False)
def legacy_admin_users(request: Request) -> Response:
    if user := request.query_params.get("user"):
        try:
            target = {"user": str(uuid.UUID(user))}
        except ValueError:
            target = {"view": "leads", "buyer_kind": "all"}
    else:
        target = {"view": "leads", "buyer_kind": "all"}
    if "view" in target and (query := request.query_params.get("q")):
        target = {"view": "registry", "q": query[:255]}
    return RedirectResponse("/admin/client-board/?" + urlencode(target), status_code=303)


@router.get("/admin/client-diary/history", include_in_schema=False)
def admin_client_diary_history(
    request: Request,
    user: uuid.UUID | None = None,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if not admin_identity(request, credentials):
        return protected_file("admin-login.html")
    if user is None or not _private_diary_path(user).is_file():
        raise HTTPException(status_code=404, detail="diary snapshot not found")
    return admin_section(request, "client-diary", credentials)


@router.get("/admin/{section}", include_in_schema=False)
def admin_section(
    request: Request,
    section: str,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    if section not in {"client-diary", "dqs", "strength", "metabolism", "messaging", "content", "pricing"}:
        raise HTTPException(status_code=404, detail="Административный раздел не найден")
    if not admin_identity(request, credentials):
        return protected_file("admin-login.html")
    if section in {"dqs", "strength", "metabolism"} and session_admin(request):
        path = {"dqs": "/dqs", "strength": "/training", "metabolism": "/metabolism"}[section]
        params = {"app_manager": "1"}
        if user := request.query_params.get("user"):
            params["app_user"] = user
        if section == "strength" and request.query_params.get("mobile") == "1":
            params["mobile"] = "1"
        return RedirectResponse(path + "?" + urlencode(params), status_code=307)
    if section == "pricing":
        return protected_file("admin-pricing.html", request)
    if section in {"client-diary", "dqs", "strength", "metabolism"}:
        page = "client-dashboard.html" if section == "client-diary" and not request.url.path.endswith("/history") else "admin.html"
        source = (STATIC_DIR / page).read_text(encoding="utf-8")
        source = source.replace("<body>", f'<body data-public-site="{public_site_origin()}">', 1)
        if section != "client-diary":
            source = source.replace("/admin/static/admin-favicon.svg", f"/assets/{section}-favicon.svg", 1)
        return HTMLResponse(render_admin_html(source), headers={"Cache-Control": "no-store"})
    return protected_file("admin.html")


@router.post("/admin/api/login")
def admin_login(body: AdminLogin, request: Request, response: Response) -> dict[str, bool]:
    if not valid_admin_credentials(body.username, body.password):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    settings = get_settings()
    expires_at = int(time.time()) + ADMIN_SESSION_SECONDS
    # Retire the legacy host-only bot cookie before issuing the shared cookie.
    if admin_cookie_domain(request):
        response.delete_cookie(ADMIN_COOKIE, path="/")
    response.set_cookie(
        ADMIN_COOKIE,
        admin_session_token(settings.admin_username, expires_at),
        max_age=ADMIN_SESSION_SECONDS,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
        domain=admin_cookie_domain(request),
    )
    return {"ok": True}


@router.post("/admin/api/logout")
def admin_logout(request: Request, response: Response) -> dict[str, bool]:
    response.delete_cookie(ADMIN_COOKIE, path="/")
    if admin_cookie_domain(request):
        response.delete_cookie(ADMIN_COOKIE, path="/", domain=admin_cookie_domain(request))
    return {"ok": True}


@router.get("/crm", include_in_schema=False)
def crm_index(request: Request) -> Response:
    params = request.query_params
    view = params.get("view")
    target = {}
    fields = ()
    if view == "tags":
        target = {"view": "tags"}
        fields = ("q", "category", "status")
    elif view == "access":
        target = {"view": "access-review"}
    elif view == "reconciliation":
        target = {"view": view}
        if candidate := params.get("user"):
            try:
                target = {"view": "history", "user": str(uuid.UUID(candidate)), "from": "reconciliation"}
            except ValueError:
                pass
        fields = ("status", "category")
    elif params.get("people") == "leads":
        target = {"view": "leads"}
        if query := params.get("q"):
            target["q"] = query[:255]
    elif view == "payments":
        target = {"view": "sales"}
        fields = ("q", "product_code", "date_from", "date_to", "amount_kind", "offset", "snapshot_at")
    elif params.get("create") == "1":
        target = {"view": "create"}
    if target:
        for field in fields:
            value = params.get(field)
            if value is not None and len(value) <= 255 and (value or (view == "tags" and field == "status")):
                target[field] = value
        return RedirectResponse("/admin/client-board/?" + urlencode(target), status_code=303)
    target = {"view": "registry"}
    if candidate := params.get("user"):
        try:
            target = {"user": str(uuid.UUID(candidate)), "from": "registry"}
        except ValueError:
            pass
    if query := params.get("q"):
        target["q"] = query[:255]
    return RedirectResponse("/admin/client-board/?" + urlencode(target), status_code=303)


@router.get("/crm/crm.css", include_in_schema=False)
def crm_css(request: Request, _: str = Depends(require_admin)) -> Response:
    return protected_file("crm.css", request)


@router.get("/crm/crm.js", include_in_schema=False)
def crm_js(request: Request, _: str = Depends(require_admin)) -> Response:
    return protected_file("crm.js", request)


@router.get("/admin/api/audit/tags")
def admin_tag_audit(_: str = Depends(require_admin)) -> FileResponse:
    return protected_file("leadteh_tag_plan.json")


@router.get("/admin/api/audit/variables")
def admin_variable_audit(_: str = Depends(require_admin)) -> FileResponse:
    return protected_file("leadteh_variables.json")


@router.get("/admin/api/summary")
def admin_summary(
    _: str = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    return summary(db)


@router.get("/admin/api/users")
def admin_users(
    q: str = Query(default="", max_length=255),
    buyers_only: bool = False,
    buyer_kind: str = Query(default="all", pattern="^(all|buyers|non_buyers)$"),
    product_code: str = Query(default="", max_length=80),
    first_seen_from: date | None = Query(default=None),
    first_seen_to: date | None = Query(default=None),
    masterclass_access: bool | None = Query(default=None),
    accompaniment_status: str = Query(default="all", pattern="^(all|active|former)$"),
    tag_id: uuid.UUID | None = Query(default=None),
    include_historical: bool = False,
    compact: bool = False,
    limit: int = Query(default=100, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_users(db, query=q, buyers_only=buyers_only, buyer_kind=buyer_kind, product_code=product_code, first_seen_from=first_seen_from, first_seen_to=first_seen_to, masterclass_access=masterclass_access, accompaniment_status=accompaniment_status, tag_id=tag_id, include_historical=include_historical, compact=compact, limit=limit, offset=offset)


@router.get("/admin/api/users/{user_id}")
def admin_user(
    user_id: uuid.UUID,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    result = user_detail(db, user_id)
    if result is None:
        raise HTTPException(status_code=404, detail="user not found")
    result["historical_sources"] = evidence_for(db, user_id)
    result["historical_purchase"] = any(
        evidence.get("state") in PAID_EVIDENCE_STATES for evidence in result["historical_sources"]
    )
    letters = db.scalars(
        select(AccountOnboarding)
        .where(
            AccountOnboarding.user_id == user_id,
            AccountOnboarding.delivery_mode == "tilda_transfer",
        )
        .order_by(AccountOnboarding.created_at)
    )
    result["tilda_transfer_letters"] = [
        {"id": str(row.id), "status": row.email_status,
         "created_at": row.created_at, "sent_at": row.email_sent_at}
        for row in letters
    ]
    return result


@router.get("/admin/api/users/{user_id}/tilda-transfer-letters/{delivery_id}")
def archived_tilda_transfer_letter(
    user_id: uuid.UUID,
    delivery_id: uuid.UUID,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    row = db.scalar(
        select(AccountOnboarding)
        .join(User, User.id == AccountOnboarding.user_id)
        .where(
            AccountOnboarding.id == delivery_id,
            AccountOnboarding.user_id == user_id,
            AccountOnboarding.delivery_mode == "tilda_transfer",
            User.merged_into_user_id.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Письмо не найдено")
    try:
        bundle = _decrypt_bundle(row.claim_bundle_encrypted, settings)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Архив письма недоступен") from exc
    events = db.scalars(
        select(AdminAppEdit)
        .where(
            AdminAppEdit.target_user_id == user_id,
            AdminAppEdit.action.in_(("prepare_tilda_letter", "refresh_tilda_letter",
                                    "edit_tilda_letter", "launch_tilda_letter", "view_tilda_letter")),
        )
        .order_by(AdminAppEdit.created_at)
    )
    audit = [
        {"action": event.action, "at": event.created_at.isoformat(), "actor": event.admin_username}
        for event in events
        if (event.details.get("delivery_id") == str(row.id)
            or (event.action == "prepare_tilda_letter" and event.details.get("batch") == "tilda-transfer-20261010"))
    ]
    # The original contains the credentials as sent at the time. Reading it is
    # an explicit action, with the same audit as the retired campaign screen.
    db.add(AdminAppEdit(
        admin_username=admin, target_user_id=user_id, app_code="crm",
        action="view_tilda_letter", details={"delivery_id": str(row.id)},
    ))
    db.commit()
    return JSONResponse(
        {"recipient": bundle["email"], "subject": bundle["subject"],
         "text": bundle["message_text"], "audit": audit},
        headers={"Cache-Control": "no-store"},
    )


class ReconciliationQuestionCreate(BaseModel):
    caption: str = Field(min_length=1, max_length=255)
    note: str = Field(default="", max_length=4000)
    owner: uuid.UUID | None = None


class ReconciliationQuestionDecision(BaseModel):
    state: Literal["open", "deferred", "closed"]
    note: str = Field(default="", max_length=4000)
    version: int = Field(ge=0)


@router.get("/admin/api/crm/journeys")
def admin_journeys(response: Response, feed: Literal["site", "bot", "channel"],
                   user_id: uuid.UUID | None = None, platform: Literal["tg", "max"] | None = None,
                   since: datetime | None = None, until: datetime | None = None,
                   q: str = Query("", max_length=160), cursor: str | None = Query(None, max_length=100),
                   limit: int = Query(50, ge=1, le=100), _: str = Depends(require_admin),
                   db: Session = Depends(get_db)):
    from app.crm_journey_service import feed_items
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return feed_items(db, feed, user_id, platform, since, until, q, cursor, limit)
    except ValueError as exc:
        raise HTTPException(422, "Invalid journey filter") from exc


@router.get("/admin/api/crm/journeys/{user_id}/funnels")
def admin_journey_funnels(user_id: uuid.UUID, response: Response, _: str = Depends(require_admin),
                          db: Session = Depends(get_db)):
    from app.crm_journey_service import funnels
    from app.models import User
    response.headers["Cache-Control"] = "private, no-store"
    if not db.get(User, user_id):
        raise HTTPException(404, "User not found")
    return {"user_id": str(user_id), "runs": funnels(db, user_id)}


@router.get("/admin/api/crm/reconciliation")
def admin_reconciliation_questions(
    state: Literal["open", "deferred", "closed"] = "open",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    category: str | None = Query(None, min_length=1, max_length=255),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return questions(db, state, offset, limit, category)


@router.get("/admin/api/crm/reconciliation/archive")
def admin_reconciliation_archive(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return unassigned_evidence(db, offset, limit)


@router.get("/admin/api/crm/reconciliation/purchases")
def admin_historical_purchases(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    q: str = Query("", max_length=255),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return historical_purchases(db, offset, limit, q)


@router.post("/admin/api/crm/reconciliation", status_code=201)
def admin_reconciliation_add(
    payload: ReconciliationQuestionCreate,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not payload.caption.strip():
        raise HTTPException(422, "Введите заголовок")
    try:
        result = add_question(db, payload.caption.strip(), payload.note.strip(), payload.owner, admin)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.commit()
    return result


@router.patch("/admin/api/crm/reconciliation/{record_id}")
def admin_reconciliation_update(
    record_id: uuid.UUID,
    payload: ReconciliationQuestionDecision,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    try:
        result = set_question_state(db, record_id, payload.state, payload.note.strip(), payload.version, admin)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if result is None:
        raise HTTPException(404, "Вопрос не найден")
    db.commit()
    return result


@router.patch("/admin/api/users/{user_id}")
def admin_update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not update_user(db, user_id, payload.display_name):
        raise HTTPException(status_code=404, detail="user not found")
    return {"status": "saved"}


@router.post("/admin/api/users/{user_id}/notes", status_code=201)
def admin_add_note(
    user_id: uuid.UUID,
    payload: NoteCreate,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    body = payload.body.strip()
    if not body or body.startswith(TRAINING_NOTE_PREFIX):
        raise HTTPException(status_code=422, detail="Введите текст заметки")
    note = add_note(db, user_id, body, admin)
    if note is None:
        raise HTTPException(status_code=404, detail="user not found")
    return {"id": str(note.id), "status": "saved"}


@router.patch("/admin/api/users/{user_id}/notes/{note_id}")
def admin_update_note(
    user_id: uuid.UUID,
    note_id: uuid.UUID,
    payload: NoteUpdate,
    request: Request,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if request.headers.get("X-Client-Board-Request") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(status_code=403, detail="Откройте карточку в CRM")
    body = payload.body.strip()
    if not body or body.startswith(TRAINING_NOTE_PREFIX):
        raise HTTPException(status_code=422, detail="Введите текст заметки")
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    note = db.scalar(select(ClientNote).where(
        ClientNote.id == note_id, ClientNote.user_id == user_id,
    ).with_for_update())
    if note is None:
        raise HTTPException(status_code=404, detail="Заметка не найдена")
    if note.body.startswith(TRAINING_NOTE_PREFIX):
        raise HTTPException(status_code=409, detail="Правка тренировки редактируется в дневнике")
    if note.body == body:
        return {"id": str(note.id), "status": "saved"}
    if note.body != payload.previous_body:
        raise HTTPException(status_code=409, detail="Заметка уже изменилась. Откройте её заново.")
    note.body = body
    db.add(AdminAppEdit(
        admin_username=admin, target_user_id=user_id, app_code="crm",
        action="update_client_note", details={"note_id": str(note_id)},
    ))
    db.commit()
    return {"id": str(note.id), "status": "saved"}


@router.get("/admin/api/users/{user_id}/notes")
def admin_list_notes(
    user_id: uuid.UUID,
    response: Response,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    response.headers["Cache-Control"] = "no-store"
    return _client_notes(db, user_id)


def _client_notes(db: Session, user_id: uuid.UUID, excluded: list[uuid.UUID] | None = None) -> list[dict]:
    query = select(ClientNote).where(ClientNote.user_id == user_id)
    if excluded:
        query = query.where(ClientNote.id.not_in(excluded))
    notes = db.scalars(query.order_by(ClientNote.created_at.desc(), ClientNote.id).limit(100))
    return [{"body": readable_note(note.body), "created_at": note.created_at} for note in notes]


def _publish_diary_share(user_id: uuid.UUID, html: str) -> str:
    PRIVATE_DIARY_SHARE_DIR.mkdir(parents=True, exist_ok=True)
    def atomic(path, content):
        temporary=path.with_name(path.name+"."+secrets.token_hex(8)+".tmp")
        try:
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w",encoding="utf-8") as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary,path)
        finally:
            temporary.unlink(missing_ok=True)
    with share_store_lock(PRIVATE_DIARY_SHARE_DIR):
        token = _client_diary_share_token(user_id) or secrets.token_urlsafe(32)
        target = _diary_share_html(token)
        # Install authority last: an interrupted migration must leave the
        # complete legacy snapshot usable under its original stable token.
        atomic(target, html)
        atomic(PRIVATE_DIARY_SHARE_DIR / f"{user_id}.share", token)
        atomic(target.with_suffix(".owner"), str(user_id))
    return token


@router.post("/admin/api/users/{user_id}/diary/share")
async def admin_publish_client_diary(user_id: uuid.UUID, request: Request,
    _: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    user=db.scalar(select(User).where(User.id==user_id).with_for_update())
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(404, "user not found")
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>2_000_000:
            raise HTTPException(413, "snapshot too large")
        body.extend(chunk)
    try:
        data=ClientShareData.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "invalid client snapshot") from None
    html=await run_in_threadpool(client_snapshot, data, STATIC_DIR)
    token = await run_in_threadpool(_publish_diary_share, user_id, html)
    db.commit()
    return {"url":"/client-diary-share#"+token,"requires_login":not (PRIVATE_DIARY_DIR/f"{user_id}.public").is_file()}


@router.get("/admin/api/users/{user_id}/diary")
def admin_client_diary(
    user_id: uuid.UUID,
    response: Response,
    history: bool = False,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    response.headers["Cache-Control"] = "no-store"
    try:
        snapshot = PrivateDiarySnapshot.model_validate_json(_private_diary_path(user_id).read_bytes())
    except FileNotFoundError:
        snapshot = None
    except (OSError, ValidationError) as exc:
        logger.error("Private diary snapshot unavailable (%s)", type(exc).__name__)
        if history:
            raise HTTPException(status_code=503, detail="diary snapshot unavailable") from None
        snapshot = None
    if history and snapshot is None:
        raise HTTPException(status_code=404, detail="diary snapshot not found")
    return {
        "history_available": snapshot is not None,
        "history_outdated": snapshot.outdated if snapshot else False,
        "share_token": _client_diary_share_token(user_id),
        "imported": snapshot.data if snapshot and (history or not snapshot.outdated) else None,
        "notes": _client_notes(db, user_id, snapshot.prior_note_ids if snapshot else None),
        "training_corrections": correction_notes(db, user_id),
    }


@router.post("/admin/api/users/{user_id}/diary/training", status_code=201)
def admin_diary_training(
    user_id: uuid.UUID,
    payload: TrainingCorrection,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    note = ClientNote(user_id=user_id, body=payload.note_body(), author=admin,
                      created_at=datetime.now(UTC))
    db.add(note)
    db.commit()
    return JSONResponse({"id": str(note.id), "status": "saved"}, status_code=201,
                        headers={"Cache-Control": "no-store"})


@router.post("/admin/api/users/{user_id}/tags", status_code=201)
def admin_add_tag(
    user_id: uuid.UUID,
    payload: TagCreate,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not add_tag(db, user_id, payload.name):
        raise HTTPException(status_code=404, detail="user not found or invalid tag")
    return {"status": "saved"}


@router.get("/admin/api/access-reviews")
def admin_access_reviews(limit: int = Query(default=1000, ge=1, le=1000),
                         _: str = Depends(require_admin), db: Session = Depends(get_db)) -> list[dict]:
    return list_access_reviews(db, limit)


@router.get("/admin/api/resources")
def admin_resources(_: str = Depends(require_admin), db: Session = Depends(get_db)) -> list[dict]:
    return list_resources(db)


@router.post("/admin/api/users/{user_id}/email")
def admin_link_email(user_id: uuid.UUID, payload: EmailLink,
                     admin: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    ok, result = link_user_email(db, user_id, payload.email, admin)
    if not ok:
        raise HTTPException(status_code=409 if result == "email_conflict" else 400, detail=result)
    return {"status": result}


@router.post("/admin/api/users/{user_id}/messenger-link/{platform}")
def admin_create_messenger_link(
    user_id: uuid.UUID,
    platform: Literal["telegram", "max"],
    request: Request,
    response: Response,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.masterclass_routes import create_user_messenger_link

    if request.headers.get("X-Client-Board-Request") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(status_code=403, detail="Откройте карточку в CRM")
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    response.headers["Cache-Control"] = "no-store"
    return create_user_messenger_link(db, user, platform, settings)


@router.patch("/admin/api/users/{user_id}/access-review")
def admin_set_access_review(user_id: uuid.UUID, payload: AccessReviewUpdate,
                            admin: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    if not set_access_review(db, user_id, payload.status, payload.tilda_status, payload.note, admin):
        raise HTTPException(status_code=400, detail="invalid review state or user")
    return {"status": "saved"}


@router.post("/admin/api/users/{user_id}/accesses")
def admin_grant_access(user_id: uuid.UUID, payload: ResourceAction,
                       admin: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    if not grant_manual_access(db, user_id, payload.resource_code, admin):
        raise HTTPException(status_code=400, detail="user or resource not found")
    return {"status": "granted"}


@router.put("/admin/api/users/{user_id}/course-policies/{resource_code}")
def admin_set_course_policy(
    user_id: uuid.UUID,
    resource_code: str,
    payload: CoursePolicyUpdate,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Keep the pre-existing API working while CRM uses the three-state grid."""
    ok, result = set_manual_course_policy(
        db, user_id, resource_code, payload.unlock_mode, admin
    )
    if not ok:
        status = 409 if result == "active_access_required" else 400
        raise HTTPException(status_code=status, detail=result)
    return {"status": "saved", "unlock_mode": result}


@router.delete("/admin/api/users/{user_id}/accesses/{resource_code}")
def admin_revoke_access(user_id: uuid.UUID, resource_code: str,
                        admin: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    if not revoke_manual_access(db, user_id, resource_code, admin):
        raise HTTPException(status_code=404, detail="active access not found")
    return {"status": "revoked"}


@router.post("/admin/api/users/{user_id}/accesses/{resource_code}/pause")
def admin_pause_access(user_id: uuid.UUID, resource_code: str,
                       admin: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    if not pause_manual_access(db, user_id, resource_code, admin):
        raise HTTPException(status_code=404, detail="active access not found")
    return {"status": "paused"}


@router.post("/admin/api/users/{user_id}/accesses/{resource_code}/resume")
def admin_resume_access(user_id: uuid.UUID, resource_code: str,
                        admin: str = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    if not resume_manual_access(db, user_id, resource_code, admin):
        raise HTTPException(status_code=404, detail="paused access not found")
    return {"status": "active"}


@router.put("/admin/api/users/{user_id}/app-accesses/{resource_code}")
def admin_set_app_access(
    user_id: uuid.UUID,
    resource_code: str,
    payload: AppAccessStateIn,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    try:
        state = set_manual_application_start(
            db, user_id, resource_code, start_open=payload.start_open, admin=admin
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"start_open": bool(state["start_open"]), "entitled": bool(state["entitled"])}


@router.post("/admin/api/users/{user_id}/messages/email")
def admin_email_message(user_id: uuid.UUID, payload: EmailMessageIn,
                        admin: str = Depends(require_admin), db: Session = Depends(get_db),
                        settings: Settings = Depends(get_settings)) -> dict:
    if direct_credential_email_configuration_error(settings):
        raise HTTPException(409, "Отправка почты пока не настроена")
    try:
        row, email = queue_admin_message_email(db, user_id=user_id, message_text=payload.text, settings=settings, admin=admin)
    except ValueError as exc:
        raise HTTPException(422, {"user_not_found":"Активный аккаунт не найден", "email_missing":"У человека не указан email", "empty_message":"Напишите сообщение"}.get(str(exc), "Не удалось подготовить письмо")) from exc
    return {"status":"queued", "email":email, "delivery_id":str(row.id)}


@router.post("/admin/api/users/{user_id}/credential/reveal")
def admin_reveal_credential(
    user_id: uuid.UUID,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    try:
        password = reveal_account_password(db, user_id, settings, admin)
    except ValueError as exc:
        if str(exc) == "legacy_password":
            raise HTTPException(409, "Старый пароль нельзя восстановить. Задайте новый пароль один раз.") from exc
        raise
    if password is None:
        raise HTTPException(404, "credential not found")
    return JSONResponse({"password": password}, headers={"Cache-Control": "no-store"})


@router.post("/admin/api/users/{user_id}/credential/reset")
def admin_reset_credential(
    user_id: uuid.UUID,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    password = reset_account_password(db, user_id, settings, admin)
    if password is None:
        raise HTTPException(404, "user not found")
    return JSONResponse({"password": password}, headers={"Cache-Control": "no-store"})


@router.post("/admin/api/users")
def admin_create_manual_account(
    payload: ManualAccountCreateIn, request: Request,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    if request.headers.get("X-Client-Board-Request") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(403, "Откройте форму добавления в CRM")
    if not settings.app_auth_secret.strip():
        raise HTTPException(409, "Создание пароля для кабинета пока не настроено")
    send_email = payload.delivery == "email"
    if send_email and direct_credential_email_configuration_error(settings):
        raise HTTPException(409, "Почта для нового аккаунта пока не настроена")
    duplicate_email = "Этот email уже есть в CRM — откройте существующую карточку"
    try:
        user, password = create_manual_account(
            db, email_original=payload.email, display_name=payload.display_name,
            settings=settings, admin=admin, send_email=send_email, course_ranks=payload.course_ranks,
            messenger_hints={"telegram": payload.telegram, "max": payload.max}, application_ranks=payload.application_ranks,
        )
    except IntegrityError:
        db.rollback()
        if db.scalar(select(UserEmail.id).where(UserEmail.email_normalized == normalize_email(payload.email))):
            raise HTTPException(409, duplicate_email)
        raise
    except ValueError as exc:
        db.rollback()
        messages = {
            "invalid_email": "Введите корректный email",
            "email_exists": duplicate_email,
            "messenger_exists": "Контакт мессенджера уже есть в CRM — проверьте существующую карточку",
            "invalid_messenger_hint": "Введите имя пользователя или ID мессенджера одной строкой",
            "user_or_resource_not_found": "Один из выбранных курсов недоступен. Обновите список доступов.",
            "application_resource_not_found": "Одно из выбранных приложений недоступно. Обновите список доступов.",
            "application_requires_current_masterclass": "Для DQS нужен доступ к текущему Мастер-классу.",
        }
        raise HTTPException(409, messages.get(str(exc), "Не удалось создать аккаунт")) from exc
    return JSONResponse({
        "user_id": str(user.id),
        "login": normalize_email(payload.email),
        "password": password,
        "account_url": settings.account_public_url,
        "email_status": "queued" if send_email else "not_requested",
    }, headers={"Cache-Control": "no-store"})


@router.get("/admin/api/users/{user_id}/course-accesses")
def admin_course_accesses(
    user_id: uuid.UUID,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return {"courses": course_access_states(db, user_id)}


@router.put("/admin/api/users/{user_id}/course-accesses/{resource_code}")
def admin_update_course_access(
    user_id: uuid.UUID,
    resource_code: str,
    payload: CourseAccessStateIn,
    admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    try:
        courses = update_course_access_state(
            db, user_id, resource_code, entitled=payload.entitled,
            start_open=payload.start_open, all_lessons_open=payload.all_lessons_open,
            admin=admin,
        )
    except ValueError as exc:
        messages = {"unknown_course": "Этот продукт не является курсом", "all_lessons_requires_start": "Сначала откройте курс для старта", "course_state_requires_right": "Сначала выдайте право на курс", "user_or_resource_not_found": "Пользователь или курс не найден"}
        raise HTTPException(422, messages.get(str(exc), "Не удалось изменить доступ")) from exc
    return {"courses": courses}


@router.get("/admin/api/payments")
def admin_payments(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    snapshot_at: datetime | None = Query(default=None),
    q: str = Query(default="", max_length=255),
    product_code: str = Query(default="", max_length=80),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    amount_kind: str = Query(default="all", pattern="^(all|actual|estimated)$"),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_payments(
        db,
        limit=limit,
        offset=offset,
        snapshot_at=snapshot_at,
        query=q,
        product_code=product_code,
        date_from=date_from,
        date_to=date_to,
        amount_kind=amount_kind,
    )


@router.get("/admin/api/payment-products")
def admin_payment_products(
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_payment_products(db)


@router.get("/admin/api/tags")
def admin_tags(
    q: str = Query(default="", max_length=255),
    category: str = Query(default="", max_length=32),
    status: str = Query(default="", max_length=32),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_tags(db, query=q, category=category, status=status)


@router.patch("/admin/api/tags/{tag_id}")
def admin_update_tag(
    tag_id: uuid.UUID,
    payload: TagUpdate,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not update_tag(db, tag_id, payload.name, payload.category, payload.status):
        raise HTTPException(status_code=400, detail="tag not found or invalid category/status")
    return {"status": "saved"}


@router.post("/admin/api/tags/{tag_id}/merge")
def admin_merge_tag(
    tag_id: uuid.UUID,
    payload: TagMerge,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not merge_tag(db, tag_id, payload.target_name):
        raise HTTPException(status_code=400, detail="target tag not found or invalid merge")
    return {"status": "merged"}
