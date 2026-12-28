import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.auth import session_admin
from app.instagram_direct import router as instagram_direct_router
from app.vk_connection import router as vk_connection_router
from app.crm_routes import router as crm_router
from app.client_board_routes import router as client_board_router
from app.content_routes import router as content_router
from app.app_routes import router as app_router
from app.strength_telegram import router as strength_telegram_router
from app.strength_delivery import router as strength_delivery_router
from app.tilda_routes import router as tilda_router
from app.masterclass_routes import router as masterclass_router
from app.masterclass_discussion import (
    require_owner as require_discussion_owner,
    require_participant as require_discussion_participant,
    require_push_actor,
)
from app.masterclass_discussion import router as masterclass_discussion_router
from app.app_auth import router as app_auth_router
from app.account_auth_routes import (
    ACCOUNT_VIEW_HEADER,
    native_session_actor,
    native_session_user,
    primary_email,
    router as account_auth_router,
)
from app.app_service import normalize_email
from app.account_onboarding_service import (
    account_email_worker,
    account_onboarding_configuration_error,
)
from app.access_routes import router as access_router
from app.pricing_routes import router as pricing_router
from app.robokassa_routes import router as robokassa_router
from app.robokassa_subscription_service import (
    recurring_subscription_configuration_error,
    recurring_subscription_worker,
)
from app.owner_payment_notification_service import (
    owner_payment_alert_configuration_error,
    owner_payment_notification_worker,
)
from app.intensive_routes import router as intensive_router
from app.intensive_login_routes import router as intensive_login_router
from app.intensive_editorial_routes import router as intensive_editorial_router
from app.service_email_editorial_routes import router as service_email_editorial_router
from app.knowledge_routes import router as knowledge_router
from app.knowledge_library_routes import router as knowledge_library_router
from app.knowledge_mcp import knowledge_mcp_app, mcp as knowledge_mcp
from app.course_structure_routes import router as course_structure_router
from app.course_material_routes import router as course_material_router
from app.product_catalog_routes import router as product_catalog_router
from app.recipe_routes import router as recipe_router
from app.calorie_course_routes import router as calorie_course_router
from app.recipe_course_routes import router as recipe_course_router
from app.blog_routes import router as blog_router
from app.blog_draft_routes import PRIVATE_HEADERS as BLOG_DRAFT_PRIVATE_HEADERS
from app.blog_draft_routes import BlogDraftBodyLimitMiddleware
from app.blog_draft_routes import router as blog_draft_router
from app.brand_routes import router as brand_router
from app.public_video_analytics_routes import router as public_video_analytics_router
from app.public_homepage_analytics_routes import router as public_homepage_analytics_router
from app.browser_errors import BrowserErrorPageMiddleware, cleanup_worker as browser_error_cleanup, router as browser_errors_router
from app.public_site_routes import router as public_site_router
from app.public_not_found import router as public_not_found_router, public_http_exception
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.travel_routes import router as travel_router, TravelBodyLimit
from app.marketing_routes import router as marketing_router
from app.personal_tracking_routes import router as personal_tracking_router
from app.endurance_routes import router as endurance_router
from app.timeboard_push import PushBodyLimit
from app.browser_journey_routes import router as browser_journey_router
from app.channel_bridge_routes import router as channel_bridge_router
from app.channel_entry_routes import router as channel_entry_router
from app.database import SessionLocal, get_db
from app.browser_journey_service import public_host
from app.site_links import site_hostnames
from urllib.parse import urlsplit

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.browser_journey_service import browser_history_worker
    from app.masterclass_discussion_push import worker as discussion_push_worker
    history_task = asyncio.create_task(browser_history_worker())
    diagnostics_task = asyncio.create_task(browser_error_cleanup())
    stop_discussion_push = asyncio.Event()
    discussion_push_task = (
        asyncio.create_task(discussion_push_worker(stop_discussion_push)) if settings.masterclass_discussion_pilot and settings.masterclass_discussion_push_enabled else None
    )
    stop_email_worker = asyncio.Event()
    email_task = None
    stop_recurring_worker = asyncio.Event()
    recurring_task = None
    stop_owner_payment_alerts = asyncio.Event()
    owner_payment_alerts_task = None
    stop_planning = asyncio.Event()
    planning_task = None
    if settings.planning_summaries_enabled:
        from app.timeboard_notifications import planning_worker
        planning_task = asyncio.create_task(planning_worker(stop_planning))
    if settings.account_onboarding_enabled and settings.account_email_worker_enabled:
        email_task = asyncio.create_task(account_email_worker(settings, stop_email_worker))
    if settings.robokassa_recurring_worker_enabled:
        recurring_task = asyncio.create_task(
            recurring_subscription_worker(settings, stop_recurring_worker)
        )
    if settings.payment_owner_alerts_enabled:
        owner_payment_alerts_task = asyncio.create_task(
            owner_payment_notification_worker(settings, stop_owner_payment_alerts)
        )
    try:
        async with knowledge_mcp.session_manager.run():
            yield
    finally:
        stop_discussion_push.set()
        if discussion_push_task is not None:
            with suppress(asyncio.CancelledError):
                await discussion_push_task
        history_task.cancel()
        diagnostics_task.cancel()
        with suppress(asyncio.CancelledError):
            await history_task
        with suppress(asyncio.CancelledError):
            await diagnostics_task
        stop_email_worker.set()
        stop_recurring_worker.set()
        stop_owner_payment_alerts.set()
        stop_planning.set()
        if planning_task is not None:
            planning_task.cancel()
            with suppress(asyncio.CancelledError):
                await planning_task
        if email_task is not None:
            email_task.cancel()
            with suppress(asyncio.CancelledError):
                await email_task
        if recurring_task is not None:
            recurring_task.cancel()
            with suppress(asyncio.CancelledError):
                await recurring_task
        if owner_payment_alerts_task is not None:
            owner_payment_alerts_task.cancel()
            with suppress(asyncio.CancelledError):
                await owner_payment_alerts_task


app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
app.add_exception_handler(StarletteHTTPException, public_http_exception)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(BlogDraftBodyLimitMiddleware)
app.add_middleware(TravelBodyLimit)
app.add_middleware(PushBodyLimit)
app.add_middleware(BrowserErrorPageMiddleware)


@app.middleware("http")
async def browser_journey_cors(request: Request, call_next):
    if request.url.path != "/api/public/browser-journey":
        return await call_next(request)
    origin = request.headers.get("origin", "")
    parsed = urlsplit(origin)
    allowed = parsed.scheme == "https" and public_host(parsed.hostname or "") and not parsed.username
    if origin and not allowed:
        return JSONResponse({"detail": "Browser origin rejected"}, status_code=403)
    if request.method == "OPTIONS":
        response = JSONResponse(None, status_code=200)
    else:
        response = await call_next(request)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Vary"] = "Origin"
    return response


@app.middleware("http")
async def prevent_private_response_caching(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith(("/api/account", "/api/apps/", "/api/access/", "/admin/api/",
                        "/api/masterclass/course", "/api/recipes/course", "/api/calories/course")) or (
        response.status_code in (401, 403, 409) and path.startswith(("/apps/", "/assets/"))
    ):
        if "no-store" not in response.headers.get("Cache-Control", ""):
            response.headers["Cache-Control"] = "private, no-store"
    return response


@app.middleware("http")
async def protect_blog_draft_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/admin/blog" or request.url.path.startswith(("/admin/api/blog/articles", "/blog/drafts/")):
        for name, value in BLOG_DRAFT_PRIVATE_HEADERS.items():
            response.headers[name] = value
    return response


@app.middleware("http")
async def protect_native_account_host(request: Request, call_next):
    host = (request.url.hostname or "").casefold()
    path = request.url.path
    discussion_path = path.removeprefix(masterclass_discussion_router.prefix + "/")
    if discussion_path != path and not (request.method == "GET" and discussion_path.split("/")[1:] == ["status"]):
        with SessionLocal() as db:
            try:
                operation = (request.method, tuple(discussion_path.split("/")[1:]))
                consent = operation in {
                    ("GET", ("push", "status")), ("POST", ("push", "key")),
                    ("POST", ("push", "preferences")), ("PUT", ("push", "subscription")),
                    ("DELETE", ("push", "subscription")),
                }
                if consent:
                    require_push_actor(request, db)
                else:
                    day, _, _ = discussion_path.partition("/")
                    number = day.removeprefix("day-")
                    if day.startswith("day-") and number.isascii() and number.isdecimal() and len(number) <= 3 and operation[1] not in {
                        ("voice-preview",), ("push", "test"),
                    }:
                        require_discussion_participant(request, db, int(number))
                    else:
                        require_discussion_owner(request, db)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers={"Cache-Control":"no-store"})
        return await call_next(request)
    view_actor_id = view_user_id = None
    if request.headers.get(ACCOUNT_VIEW_HEADER) and path.startswith("/api/"):
        with SessionLocal() as db:
            try:
                actor = native_session_actor(request, db)
                subject = native_session_user(request, db)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            view_actor_id, view_user_id = actor.id, subject.id
        origin = request.headers.get("origin")
        if origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.url.scheme, request.url.netloc):
            return JSONResponse({"detail": "Недопустимый источник запроса"}, status_code=403)
        if view_actor_id != view_user_id and request.method not in {"GET", "HEAD", "OPTIONS"} and (path.startswith(("/api/payments/", "/api/account-auth/")) or path.endswith(("/checkout", "/legal-acceptances"))):
            return JSONResponse({"detail": "Оплата и подтверждение личных согласий доступны в собственном кабинете"}, status_code=403)
    protected = path.startswith(("/api/account", "/api/masterclass", "/api/apps", "/api/access"))
    managed_app_request = False
    if path in {"/api/apps/strength", "/api/apps/strength/send-plan"} or path.startswith("/api/apps/recipes"):
        managed_app_request = bool(request.query_params.get("target_user_id"))
        if not managed_app_request and request.method == "POST":
            try:
                body = await request.json()
            except ValueError:
                body = None
            managed_app_request = bool(
                isinstance(body, dict) and body.get("target_user_id")
            )
    # These manager-only endpoints already authenticate the existing admin cookie.
    admin_manager_request = path in {
        "/api/apps/manager/context", "/api/apps/manager/users", "/api/apps/manager/favorites",
    } and bool(session_admin(request))
    native_account_host = host in site_hostnames() or host in {
        "edabalans.ru", "www.edabalans.ru",
        "xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        "www.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
        "admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
    } or host.startswith("go.")
    if (
        native_account_host
        and protected
        and not managed_app_request
        and not admin_manager_request
        and not path.startswith("/api/account-auth")
    ):
        with SessionLocal() as db:
            user = native_session_user(request, db)
            if user is None:
                return JSONResponse(
                    {"detail": "Требуется вход в личный кабинет"},
                    status_code=status.HTTP_401_UNAUTHORIZED,
                )
            expected_email = primary_email(db, user.id)
            supplied_emails = list(request.query_params.getlist("email"))
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and (
                request.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
                == "application/json"
            ):
                try:
                    body = await request.json()
                except ValueError:
                    body = None
                if isinstance(body, dict) and isinstance(body.get("email"), str):
                    supplied_emails.append(body["email"])
            if any(normalize_email(value) != expected_email for value in supplied_emails):
                return JSONResponse(
                    {"detail": "Нельзя открыть данные другого личного кабинета"},
                    status_code=status.HTTP_403_FORBIDDEN,
                )
    response = await call_next(request)
    if view_actor_id:
        response.headers["Cache-Control"] = "no-store"
        if view_actor_id != view_user_id and request.method in {"POST", "PUT", "PATCH", "DELETE"} and response.status_code < 400 and not managed_app_request:
            from app.models import AdminAppEdit

            with SessionLocal() as db:
                db.add(AdminAppEdit(admin_username=f"account:{view_actor_id}", target_user_id=view_user_id,
                                    app_code="account", action=request.method.lower(), details={"path": path}))
                db.commit()
    return response
app.include_router(travel_router)
app.include_router(marketing_router)
app.include_router(personal_tracking_router)
app.include_router(endurance_router)
app.include_router(channel_bridge_router)
app.include_router(channel_entry_router)
# The explicit editorial catalog precedes the generic /admin/{section} route.
app.include_router(blog_draft_router)
app.include_router(instagram_direct_router)
app.include_router(vk_connection_router)
app.include_router(crm_router)
app.include_router(browser_errors_router)
app.include_router(client_board_router)
app.include_router(content_router)
app.include_router(app_router)
app.include_router(strength_telegram_router)
app.include_router(strength_delivery_router)
app.include_router(tilda_router)
app.include_router(masterclass_router)
app.include_router(masterclass_discussion_router)
app.include_router(app_auth_router)
app.include_router(account_auth_router)
app.include_router(access_router)
app.include_router(pricing_router)
app.include_router(robokassa_router)
app.include_router(intensive_login_router)
app.include_router(intensive_router)
app.include_router(knowledge_router)
app.include_router(knowledge_library_router)
app.include_router(course_structure_router)
app.include_router(course_material_router)
app.include_router(intensive_editorial_router)
app.include_router(service_email_editorial_router)
app.include_router(product_catalog_router)
app.include_router(recipe_router)
app.include_router(calorie_course_router)
app.include_router(recipe_course_router)
app.include_router(blog_router)
app.include_router(brand_router)
app.include_router(public_video_analytics_router)
app.include_router(public_homepage_analytics_router)
app.include_router(browser_journey_router)
app.include_router(public_site_router)
app.include_router(public_not_found_router)
app.mount("/mcp", knowledge_mcp_app)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Confirm that the API process is running."""
    return {"status": "ok"}


@app.get("/ready", tags=["system"])
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    """Confirm that PostgreSQL and enabled launch-critical flows are ready."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from exc
    onboarding_error = account_onboarding_configuration_error(settings)
    if onboarding_error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=onboarding_error,
        )
    recurring_error = recurring_subscription_configuration_error(settings)
    if recurring_error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=recurring_error,
        )
    owner_payment_alert_error = owner_payment_alert_configuration_error(settings)
    if owner_payment_alert_error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=owner_payment_alert_error,
        )
    return {"status": "ready"}
