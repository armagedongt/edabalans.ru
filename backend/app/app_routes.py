from __future__ import annotations

from app.site_menu import render_homepage_menu
from app.site_links import HOMEPAGE_OFFER_SOURCE, public_site_origin

import hashlib
import hmac
import json
import math
import re
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from io import BytesIO
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.sax.saxutils import escape

import qrcode
import qrcode.image.svg
from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPBasicCredentials
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from app.browser_journey_service import (
    COOKIE_NAME as VISITOR_COOKIE_NAME, attach_personal_browser, context_id, state_row,
)
from app.admin_assets import admin_file, embedded_ui_icons

from app.app_service import (
    AppAccessError,
    normalize_email,
    primary_email,
    require_user_resource,
    resolve_user_for_resource,
    utc_iso,
)
from app.access_service import course_start_is_open
from app.course_access_service import active_resource_codes
from app.legacy_course_access import has_course
from app.product_identity import purchased_products
from app.application_access_service import application_access_state
from app.dqs_access_service import require_dqs_revealed
from app.auth import admin_identity, require_admin, security, session_admin
from app.account_auth_routes import native_session_actor, native_session_user
from app.recipe_service import RECIPES_MAINTENANCE_NOTICE, recipes_maintenance_exceptions, recipes_under_maintenance
from app.app_management import (application_manager, require_application_manager, managed_user, client_identity,
                                client_directory, record_application_open, favorites_owner, client_favorites,
                                change_client_favorites)
from app.database import get_db
from app.homepage_content_service import render_homepage
from app.legal_service import legal_status_payload
from app.intensive_public_cta import INTENSIVE_PUBLIC_CTA
from app.intensive_onepage import page as render_intensive_onepage
from app.intensive_web_access import (
    consume_access_token,
    attributed_path,
    create_offer_token,
    offer_for_user,
    current_day,
    day_unlocked,
    mark_assignment_opened,
    open_day,
    progress_rows,
    record_client_event,
    record_entry_attribution,
    session_identity,
    set_session,
    state_payload,
)
from app.account_auth_routes import require_native_user
from app.importers.strength_exercise_catalog import LEGACY_EXERCISE_IDS
from app.metabolism_service import require_metabolism_user, saved_basal_profile
from app.strength_energy import (
    PublishEnergyRules, RestoreEnergyRules, active_rules, exercise_energy, publish_rules, restore_rules, rules_payload,
)
from app.questionnaire_person_service import person_parameters
from app.config import Settings, get_settings
from app.product_catalog_service import METABOLISM_APP_TITLE, PRODUCT_CONNECTIONS
from app.models import (
    AdminAppEdit,
    DqsState,
    MasterclassEvent,
    MessengerAccount,
    MetabolismState,
    Resource,
    StrengthExercise,
    StrengthState,
    User,
    UserAccess,
    UserEmail,
)


from app.finance_plans import router as finance_plans_router
from app.finance_facts import router as finance_facts_router
from app.timeboard import require_timeboard_admin, router as timeboard_router
from app.sonya_timeboard import router as sonya_timeboard_router
from app.timeboard_push import router as timeboard_push_router

router = APIRouter()
router.include_router(finance_plans_router)
router.include_router(finance_facts_router)
router.include_router(timeboard_router)
router.include_router(timeboard_push_router)
router.include_router(sonya_timeboard_router)
STATIC_DIR = Path(__file__).resolve().parent / "static"
PUBLIC_SITE_ASSETS_DIR = STATIC_DIR / "public-site-assets"
HOMEPAGE_VERSIONS_DIR = STATIC_DIR / "homepage-preview" / "versions"
HOMEPAGE_VERSIONS_MANIFEST = HOMEPAGE_VERSIONS_DIR / "manifest.json"
HOMEPAGE_VERSION_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PUBLIC_SITE_ASSETS = {
    "unbounded-800-cyrillic.woff2",
    "unbounded-800-latin.woff2",
    "site-menu.css",
    "site-menu.js",
    "soft-sky-sunrise-background.css",
    "education-documents.webp",
    "education-documents-original.png",
    "education-certificate-10900.webp",
    "education-diploma-supplement.jpg",
    "education-diploma-1092.webp",
    "reviews/elena-review.mp3",
    "reviews/anastasia-lapshina-review.mp3",
    "reviews/irina-review.mp3",
    "reviews/irina-review-main.mp3",
    "reviews/anna-valkovskaya-review.mp3",
    "reviews/tatiana-sysueva-review.mp3",
    "reviews/anastasia-lapshina-avatar.jpg",
    "reviews/irina-avatar.jpg",
    "reviews/anna-valkovskaya-avatar.jpg",
}
DAY_COUNT = 30
CATEGORY_COUNT = 17
JSONP_CALLBACK = re.compile(r"^[A-Za-z_$][0-9A-Za-z_$]*$")
HOMEPAGE_MOBILE_PREVIEW_ASSETS = {
    "anya-before-after.webp",
    "anya-poster.webp",
    "vsl-poster.webp",
    "homepage-layout.css",
    "homepage-layout.js",
    "crying-character.png",
    "direct-intensive-max-qr.svg",
    "direct-intensive-telegram-qr.svg",
    "final-cta-cat-clock.webp",
    "favicon-no-outline.png",
    "familiar-advice-less-eat-more-move.png",
    "max-full-colored-dark-official.png",
    "max-full-colored-official.png",
    "money-bag-ruble-v1.webp",
    "montserrat-cyrillic.woff2",
    "montserrat-latin.woff2",
    "media-coordinator.js",
    "masterclass-inside-01.webp",
    "masterclass-inside-02.webp",
    "masterclass-inside-03.webp",
    "masterclass-inside-04.webp",
    "reviews-promo-before-after.jpg",
    "reviews-promo-before-after-transparent.png",
    "reviews-promo-can-dont-want.jpg",
    "reviews-promo-cant-do.jpg",
    "reviews-promo-hudet-budem.jpg",
    "reviews-promo-time-cat.png",
    "vsl-player.html",
    "weight-loss-after-masterclass.svg",
    "weight-loss-before-masterclass.svg",
}
DIRECT_INTENSIVE_DESTINATIONS = {
    "telegram": "https://go.похудение-это-есть.рф/BMB6Y",
    "max": "https://go.похудение-это-есть.рф/BMB6Y?to=max",
}
DIRECT_INTENSIVE_QR_MAX_DESTINATION_BYTES = 1000
DIRECT_INTENSIVE_ATTRIBUTION_PRIORITY = {
    "yclid": 0,
    "utm_source": 1,
    "utm_medium": 2,
    "utm_campaign": 3,
    "utm_content": 4,
    "utm_term": 5,
}


def public_asset(path: Path, stable_loader: bool = False) -> FileResponse:
    response = FileResponse(path)
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Cache-Control"] = "no-cache" if stable_loader else "public, max-age=300"
    return response


@router.get("/public-site-assets/{asset_path:path}", include_in_schema=False)
def public_site_asset(asset_path: str) -> FileResponse:
    """Serve only explicitly approved public homepage media."""
    if asset_path not in PUBLIC_SITE_ASSETS:
        raise HTTPException(status_code=404, detail="asset not found")
    media_type = {
        "unbounded-800-cyrillic.woff2": "font/woff2",
        "unbounded-800-latin.woff2": "font/woff2",
        "site-menu.css": "text/css",
        "site-menu.js": "application/javascript",
        "soft-sky-sunrise-background.css": "text/css",
        "education-documents.webp": "image/webp",
        "education-documents-original.png": "image/png",
        "education-certificate-10900.webp": "image/webp",
        "education-diploma-supplement.jpg": "image/jpeg",
        "education-diploma-1092.webp": "image/webp",
        "reviews/elena-review.mp3": "audio/mpeg",
        "reviews/anastasia-lapshina-review.mp3": "audio/mpeg",
        "reviews/irina-review.mp3": "audio/mpeg",
        "reviews/irina-review-main.mp3": "audio/mpeg",
        "reviews/anna-valkovskaya-review.mp3": "audio/mpeg",
        "reviews/tatiana-sysueva-review.mp3": "audio/mpeg",
        "reviews/anastasia-lapshina-avatar.jpg": "image/jpeg",
        "reviews/irina-avatar.jpg": "image/jpeg",
        "reviews/anna-valkovskaya-avatar.jpg": "image/jpeg",
    }[asset_path]
    response = FileResponse(PUBLIC_SITE_ASSETS_DIR / asset_path, media_type=media_type)
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Cache-Control"] = "public, max-age=300"
    return response


WEATHER_DIR = Path(__file__).resolve().parents[2] / "prototypes" / "private-weather"
GAME_DIR = STATIC_DIR / "private-game"


@router.get("/weather", include_in_schema=False)
def private_weather_redirect() -> RedirectResponse:
    return RedirectResponse("/weather/", status_code=307)


@router.get("/weather/", include_in_schema=False)
def private_weather() -> FileResponse:
    return FileResponse(WEATHER_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@router.get("/weather/{asset_name}", include_in_schema=False)
def private_weather_asset(asset_name: str) -> FileResponse:
    if asset_name not in {"styles.css", "app.js", "cloud-favicon.svg"}:
        raise HTTPException(status_code=404, detail="asset not found")
    return FileResponse(WEATHER_DIR / asset_name, headers={"Cache-Control": "no-cache"})


@router.get("/game", include_in_schema=False)
@router.get("/game/", include_in_schema=False)
def personal_couple_game() -> FileResponse:
    """Serve the existing personal game without a Tilda wrapper."""
    return FileResponse(
        GAME_DIR / "index.html",
        headers={
            "Cache-Control": "no-cache",
            "X-Robots-Tag": "noindex, nofollow, noarchive",
        },
    )


TIMEBOARD_DIR = STATIC_DIR / "timeboard"
TIMEBOARD_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
}


@router.get("/timeboard", include_in_schema=False)
def timeboard_redirect(request: Request, credentials=Depends(security)) -> RedirectResponse:
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?next=/timeboard/", status_code=303, headers=TIMEBOARD_HEADERS)
    return RedirectResponse("/timeboard/", status_code=307, headers=TIMEBOARD_HEADERS)


@router.get("/timeboard/", include_in_schema=False)
def timeboard_page(request: Request, credentials=Depends(security)) -> Response:
    if not admin_identity(request, credentials):
        if request.query_params.get("view") == "journal":
            return RedirectResponse("/admin?" + urlencode({"next": "/timeboard/?view=journal"}), status_code=303, headers=TIMEBOARD_HEADERS)
        return RedirectResponse("/admin?next=/timeboard/", status_code=303, headers=TIMEBOARD_HEADERS)
    return FileResponse(TIMEBOARD_DIR / "index.html", headers=TIMEBOARD_HEADERS)


@router.get("/timeboard/{asset_name}", include_in_schema=False, dependencies=[Depends(require_timeboard_admin)])
def timeboard_asset(asset_name: str) -> FileResponse:
    if asset_name not in {"app.js", "style.css", "notifications.js", "sw.js"}:
        raise HTTPException(status_code=404, detail="asset not found")
    return FileResponse(TIMEBOARD_DIR / asset_name, headers=TIMEBOARD_HEADERS)


def homepage_library_fragment(source: str, name: str) -> str:
    start_marker = f"<!-- library:{name}:start -->"
    end_marker = f"<!-- library:{name}:end -->"
    start = source.index(start_marker) + len(start_marker)
    end = source.index(end_marker, start)
    return source[start:end].strip()


def homepage_preview_response(template_path: Path, embed: str | None, db: Session | None = None) -> HTMLResponse:
    template = template_path.read_text(encoding="utf-8")
    if db is not None:
        template = render_homepage(db, template)
    template = render_homepage_menu(template)
    if embed == "tilda":
        template = template.replace(
            '<body data-page-theme="blue-mist"',
            '<body data-page-theme="blue-mist" data-tilda-homepage-embed="true"',
            1,
        ).replace(
            'data-pricing-endpoint="/api/pricing/site/preview"',
            'data-pricing-endpoint="/api/pricing/site"',
            1,
        )
    response = HTMLResponse(template, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def homepage_version_path(version_id: str) -> Path:
    if not HOMEPAGE_VERSION_ID.fullmatch(version_id):
        raise HTTPException(status_code=404, detail="homepage version not found")
    manifest = json.loads(HOMEPAGE_VERSIONS_MANIFEST.read_text(encoding="utf-8"))
    entry = next(
        (
            item
            for item in manifest.get("versions", [])
            if item.get("id") == version_id
        ),
        None,
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="homepage version not found")
    file_name = entry.get("file")
    if not isinstance(file_name, str) or Path(file_name).name != file_name:
        raise HTTPException(status_code=500, detail="homepage version registry is invalid")
    version_path = HOMEPAGE_VERSIONS_DIR / file_name
    if not version_path.is_file():
        raise HTTPException(status_code=500, detail="homepage version file is missing")
    return version_path


@router.get("/embed.js", include_in_schema=False)
def embed_loader() -> FileResponse:
    return public_asset(STATIC_DIR / "embed.js", stable_loader=True)


@router.get("/homepage.js", include_in_schema=False)
def homepage_loader() -> FileResponse:
    return public_asset(STATIC_DIR / "homepage.js", stable_loader=True)


@router.get("/preview/homepage-tilda-shell", include_in_schema=False)
def homepage_tilda_shell_preview() -> FileResponse:
    response = public_asset(
        STATIC_DIR / "homepage-tilda-shell.html",
        stable_loader=True,
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/site-footer.js", include_in_schema=False)
def site_footer_loader() -> FileResponse:
    return public_asset(STATIC_DIR / "site-footer.js", stable_loader=True)


@router.get("/finance", include_in_schema=False)
@router.get("/finance/", include_in_schema=False)
def finance_model(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> Response:
    """Owner-facing EDA Balance financial model. Plans use the private server store."""
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?next=/finance", status_code=303)
    return admin_file("eda-finance.html")


@router.get("/site-header.js", include_in_schema=False)
def site_header_loader() -> FileResponse:
    return public_asset(STATIC_DIR / "site-header.js", stable_loader=True)


@router.get("/cookie-notice.js", include_in_schema=False)
def cookie_notice_loader() -> FileResponse:
    return public_asset(STATIC_DIR / "site-cookie-notice.js", stable_loader=True)


@router.get("/preview/homepage-recognition", include_in_schema=False)
def homepage_recognition_preview() -> HTMLResponse:
    source = (STATIC_DIR / "homepage-preview" / "mobile.html").read_text(
        encoding="utf-8"
    )
    head = source[: source.index('<body data-page-theme="blue-mist">')]

    template = head.replace(
        "<title>Новая главная — мобильная цепочка принятых блоков</title>",
        "<title>Библиотека блоков · Человечек и облачка</title>",
        1,
    ) + (
        '<body data-page-theme="blue-mist" data-library-block="recognition" '
        'data-library-status="accepted">\n'
        '<main class="homepage-chain">\n'
        f'{homepage_library_fragment(source, "recognition")}\n'
        '</main>\n'
        f'{homepage_library_fragment(source, "recognition-script")}\n'
        '</body>\n</html>\n'
    )
    response = HTMLResponse(template, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/app-visual-catalog", include_in_schema=False)
def app_visual_catalog_preview() -> RedirectResponse:
    return RedirectResponse(
        "/preview/app-visual-catalog/brandbook",
        status_code=307,
        headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-cache"},
    )


@router.get("/preview/app-visual-catalog/brandbook", include_in_schema=False)
def interface_brandbook_preview() -> FileResponse:
    response = public_asset(
        STATIC_DIR / "app-visual-catalog" / "brandbook.html",
        stable_loader=True,
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/app-visual-catalog/messengers", include_in_schema=False)
def messenger_button_template_preview() -> HTMLResponse:
    source = (STATIC_DIR.parents[2] / "content" / "design-workflow" / "templates" /
              "social-contact-buttons" / "index.html").read_text(encoding="utf-8")
    assets = {
        "manrope-800.ttf": "/intensive/assets/roadmap/manrope-800.ttf",
        "max-full-colored-official.png": "/preview/homepage-mobile/max-full-colored-official.png",
        "max-full-colored-dark-official.png": "/preview/homepage-mobile/max-full-colored-dark-official.png",
    }
    for name, public_url in assets.items():
        source = source.replace(name, public_url)
    return HTMLResponse(source, headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow",
                                         "Content-Security-Policy": "sandbox"})


@router.get(
    "/preview/homepage-recognition/crying-character.png",
    include_in_schema=False,
)
def homepage_recognition_preview_image() -> FileResponse:
    response = public_asset(
        STATIC_DIR / "homepage-preview" / "crying-character.png",
        stable_loader=True,
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/homepage-mobile", include_in_schema=False)
@router.get("/preview/homepage-mobile/", include_in_schema=False)
def homepage_mobile_preview(embed: str | None = Query(default=None)) -> HTMLResponse:
    template = (STATIC_DIR / "homepage-preview" / "mobile.html").read_text(
        encoding="utf-8"
    )
    template = template.replace(
        "{{INTENSIVE_PUBLIC_CTA_DESTINATION}}",
        INTENSIVE_PUBLIC_CTA["destination"],
    ).replace(
        "{{INTENSIVE_PUBLIC_CTA_LABEL}}",
        INTENSIVE_PUBLIC_CTA["button_label"],
    )
    if embed == "tilda":
        template = template.replace(
            '<body data-page-theme="blue-mist"',
            '<body data-page-theme="blue-mist" data-tilda-homepage-embed="true"',
            1,
        ).replace(
            'data-pricing-endpoint="/api/pricing/site/preview"',
            'data-pricing-endpoint="/api/pricing/site"',
            1,
        )
    response = HTMLResponse(template, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def direct_intensive_html(name: str) -> str:
    fragment = (STATIC_DIR / "homepage-preview" / name).read_text(encoding="utf-8")
    public = urlsplit(get_settings().account_public_url)
    qr_origin = urlunsplit((public.scheme, public.netloc, "", "", ""))
    return fragment.replace(
        'id="edb-direct-intensive-v1"',
        'id="edb-direct-intensive-v1" data-qr-origin="' + escape(qr_origin, {'"': "&quot;"}) + '"',
        1,
    )


@router.get("/preview/direct-intensive", include_in_schema=False)
@router.get("/preview/direct-intensive/", include_in_schema=False)
@router.get("/podgotovka", include_in_schema=False)
def direct_intensive_preview() -> HTMLResponse:
    fragment = direct_intensive_html("direct-intensive.html")
    response = HTMLResponse(
        fragment,
        headers={
            "Cache-Control": "no-cache",
            "Access-Control-Allow-Origin": "*",
        },
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/homepage-release-candidate", include_in_schema=False)
@router.get("/preview/homepage-release-candidate/", include_in_schema=False)
def homepage_release_candidate_preview(embed: str | None = Query(default=None),
                                       db: Session = Depends(get_db)) -> HTMLResponse:
    """Accepted public homepage source, with an optional T123-safe embedded form."""
    return homepage_preview_response(
        STATIC_DIR / "homepage-preview" / "release-candidate.html",
        embed,
        db,
    )


@router.get("/", include_in_schema=False)
def public_homepage(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    response = homepage_preview_response(
        STATIC_DIR / "homepage-preview" / "release-candidate.html", None, db,
    )
    html = response.body.decode("utf-8").replace(
        '<meta name="robots" content="noindex,nofollow">',
        '<link rel="canonical" href="' + public_site_origin() + '/">',
        1,
    ).replace(
        'data-pricing-endpoint="/api/pricing/site/preview"',
        'data-pricing-endpoint="/api/pricing/site"',
    )
    response = HTMLResponse(html, headers={"Cache-Control": "no-cache"})
    if request.query_params.get("entry") == "bot" and request.query_params.get("i"):
        from app.personal_tracking_routes import bind_homepage_visit

        return bind_homepage_visit(db, request, settings, html)
    return response


@router.get("/preview/homepage-version/{version_id}", include_in_schema=False)
@router.get("/preview/homepage-version/{version_id}/", include_in_schema=False)
def homepage_version_preview(
    version_id: str,
    embed: str | None = Query(default=None),
) -> HTMLResponse:
    """Named immutable snapshots and the explicitly mutable next-homepage draft."""
    return homepage_preview_response(homepage_version_path(version_id), embed)


@router.get("/preview/direct-intensive/loader.js", include_in_schema=False)
def direct_intensive_loader() -> Response:
    return direct_intensive_loader_response("instead")


@router.get("/landing/direct/{variant}.js", include_in_schema=False)
def direct_intensive_explicit_loader(variant: str) -> Response:
    if variant not in {"instead", "motivation-hero", "topics"}:
        raise HTTPException(status_code=404, detail="landing variant not found")
    return direct_intensive_loader_response(variant)


def direct_intensive_loader_response(variant: str) -> Response:
    source = (STATIC_DIR / "homepage-preview" / "direct-intensive-loader.js").read_text(
        encoding="utf-8"
    ).replace("__EDB_DIRECT_VARIANT__", variant)
    response = Response(
        source,
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache",
            "Access-Control-Allow-Origin": "*",
        },
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/direct-intensive/t123", include_in_schema=False)
def direct_intensive_t123_source() -> PlainTextResponse:
    fragment = (
        STATIC_DIR / "homepage-preview" / "direct-intensive.html"
    ).read_text(encoding="utf-8")
    response = PlainTextResponse(fragment, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/direct-intensive-a1", include_in_schema=False)
@router.get("/preview/direct-intensive-a1/", include_in_schema=False)
def direct_intensive_a1_preview() -> HTMLResponse:
    fragment = direct_intensive_html("direct-intensive-a1.html")
    response = HTMLResponse(fragment, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/direct-intensive-a1/t123", include_in_schema=False)
def direct_intensive_a1_t123_source() -> PlainTextResponse:
    fragment = (
        STATIC_DIR / "homepage-preview" / "direct-intensive-a1.html"
    ).read_text(encoding="utf-8")
    response = PlainTextResponse(fragment, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def direct_intensive_destination(channel: str, request: Request) -> str:
    base = DIRECT_INTENSIVE_DESTINATIONS.get(channel)
    if base is None:
        raise HTTPException(status_code=404, detail="Unknown messenger")
    parts = urlsplit(base)
    query = list(parse_qsl(parts.query, keep_blank_values=True))
    attribution: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        normalized_key = key.casefold()
        if normalized_key.startswith("utm_") and len(normalized_key) <= 100:
            attribution[normalized_key] = value[:500]
        elif normalized_key == "yclid":
            attribution["yclid"] = value[:500]
    ordered_attribution = sorted(
        attribution.items(),
        key=lambda item: (
            DIRECT_INTENSIVE_ATTRIBUTION_PRIORITY.get(item[0], 6),
            item[0],
        ),
    )
    for item in ordered_attribution:
        candidate_query = [*query, item]
        candidate = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(candidate_query), parts.fragment)
        )
        if len(candidate.encode("utf-8")) <= DIRECT_INTENSIVE_QR_MAX_DESTINATION_BYTES:
            query = candidate_query
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


@router.get("/preview/direct-intensive/qr/{channel}", include_in_schema=False)
def direct_intensive_qr(channel: str, request: Request) -> Response:
    destination = direct_intensive_destination(channel, request)
    image = qrcode.make(
        destination,
        image_factory=qrcode.image.svg.SvgPathImage,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        border=4,
        box_size=10,
    )
    output = BytesIO()
    image.save(output)
    svg = output.getvalue().decode("utf-8")
    svg_tag_end = svg.index(">", svg.index("<svg")) + 1
    svg = (
        svg[:svg_tag_end]
        + f"<metadata>{escape(destination)}</metadata>"
        + svg[svg_tag_end:]
    )
    return Response(
        svg,
        media_type="image/svg+xml",
        headers={
            "Cache-Control": "no-cache",
            "X-Robots-Tag": "noindex, nofollow",
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.get("/preview/homepage-reviews-wall", include_in_schema=False)
@router.get("/preview/homepage-reviews-wall/", include_in_schema=False)
def homepage_reviews_wall_preview() -> HTMLResponse:
    source = (STATIC_DIR / "homepage-preview" / "mobile.html").read_text(
        encoding="utf-8"
    )
    head = source[: source.index('<body data-page-theme="blue-mist">')]
    wall = homepage_library_fragment(source, "reviews-wall").replace(
        'href="#pricing"', 'href="/preview/homepage-mobile#pricing"'
    )
    template = head.replace(
        "<title>Новая главная — мобильная цепочка принятых блоков</title>",
        "<title>Отзывы — голосовые и скриншоты</title>",
        1,
    ) + (
        '<body data-page-theme="blue-mist" data-library-block="reviews-wall" '
        'data-library-status="accepted">\n'
        '<main class="homepage-chain">\n'
        f'{homepage_library_fragment(source, "reviews-voice")}\n'
        f'{homepage_library_fragment(source, "reviews-featured")}\n'
        f'{wall}\n'
        '</main>\n'
        f'{homepage_library_fragment(source, "reviews-lightbox")}\n'
        f'{homepage_library_fragment(source, "reviews-script")}\n'
        '</body>\n</html>\n'
    )
    response = HTMLResponse(template, headers={"Cache-Control": "no-cache"})
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/preview/homepage-mobile/{asset_name}", include_in_schema=False)
def homepage_mobile_preview_asset(asset_name: str) -> FileResponse:
    if asset_name not in HOMEPAGE_MOBILE_PREVIEW_ASSETS:
        raise HTTPException(status_code=404, detail="preview asset not found")
    # Match the short cache lifetime of existing public assets.
    cacheable_image = asset_name in {"favicon-no-outline.png", "masterclass-inside-04.webp"}
    response = public_asset(
        STATIC_DIR / "homepage-preview" / asset_name,
        stable_loader=not cacheable_image,
    )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


# Public launch pages, login, commerce and shared presentation keep their
# existing routes. A protected fragment and its direct assets use the same gate.
PRODUCT_FRAGMENTS = {
    "strength": "strength", "strength-energy-guide": "strength",
    "dqs": "dqs", "metabolism": "metabolism", "metabolism-visual-v2": "metabolism",
    "recipes": "recipes", "recipes-part-1": "recipes", "recipes-part-2": "recipes",
    "masterclass-course": "masterclass", "onboarding-questionnaire": "masterclass",
    "closing-review": "masterclass", "calories-course": "calories", "recipes-course": "recipes-course",
}
PRODUCT_ASSETS = {
    name: ("strength",) for name in (
        "strength-journal.css", "strength-journal-model.js", "strength-template-board.js",
        "strength-energy.js", "strength-energy-guide.js",
    )
}
PRODUCT_ASSETS["metabolism-basal.js"] = ("metabolism", "strength")
PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}


def require_product_asset(request: Request, db: Session, *products: str) -> None:
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER

    if not request.headers.get(ACCOUNT_VIEW_HEADER) and application_manager(request, db):
        return
    user = require_native_user(request, db)
    for product in products:
        try:
            if product == "strength":
                require_user_resource(db, user, ("strength", "ACCESS_STRENGTH"))
                if not application_access_state(db, user.id, product)["start_open"]:
                    continue
            elif product == "dqs":
                require_user_resource(db, user, "dqs")
                require_dqs_revealed(db, user.id)
            elif product == "metabolism":
                require_metabolism_user(db, user)
            elif product == "recipes":
                require_user_resource(db, user, "recipes")
            elif product == "recipes-course":
                from app.recipe_course_routes import resolve_course_user
                resolve_course_user(request, db)
            elif product == "calories":
                from app.calorie_course_routes import resolve_course_user
                resolve_course_user(request, db, primary_email(db, user.id))
            elif product == "masterclass":
                from app.masterclass_routes import resolve_masterclass_user
                resolve_masterclass_user(request, db, primary_email(db, user.id), get_settings())
            else:
                raise HTTPException(404, "Приложение не найдено")
            return
        except AppAccessError:
            continue
    raise HTTPException(403, "Нет доступа к приложению", headers=PRIVATE_HEADERS)


def private_product_file(path: Path) -> FileResponse:
    return FileResponse(path, headers=PRIVATE_HEADERS)


@router.get("/apps/{app_code}.html", include_in_schema=False)
def app_fragment(app_code: str, request: Request, db: Session = Depends(get_db)) -> Response:
    if app_code == "strength-energy-guide":
        require_product_asset(request, db, "strength")
        return private_product_file(STATIC_DIR / "strength-energy-guide.html")
    if app_code == "metabolism-old":
        query = "?" + request.url.query if request.url.query else ""
        return RedirectResponse("/apps/metabolism.html" + query, status_code=307)
    if app_code not in {"account", "dqs", "strength", "metabolism", "metabolism-visual-v2", "recipes", "masterclass-course", "calories-course", "recipes-course", "masterclass-sales", "onboarding-questionnaire", "masterclass-offers", "recipes-part-1", "recipes-part-2", "closing-review", "personal-access", "video-player"}:
        raise HTTPException(status_code=404, detail="app not found")
    product_code = "recipes" if app_code in {"recipes-part-1", "recipes-part-2"} else next(
        (code for code, connection in PRODUCT_CONNECTIONS.items() if connection["app"] == app_code),
        None,
    )
    app_paused = False
    if app_code == "recipes":
        exceptions = recipes_maintenance_exceptions()
        if exceptions is not None:
            actor = native_session_actor(request, db, touch=False)
            app_paused = actor is None or actor.id not in exceptions
        if not app_paused:
            require_product_asset(request, db, "recipes")
            return private_product_file(STATIC_DIR / "apps" / "recipes.html")
    if app_paused or PRODUCT_CONNECTIONS.get(product_code, {}).get("maintenance"):
        return HTMLResponse(
            '<link rel="stylesheet" href="/assets/app-shell.css?v=20261018-brand-hero">'
            f'<section id="{escape(app_code)}-app"><div class="ed-app-maintenance">'
            f'<h1>{RECIPES_MAINTENANCE_NOTICE}</h1>'
            '<a class="ed-app-account-link ed-app-maintenance-account" href="/lk">Личный кабинет</a>'
            '</div></section>',
            headers={"Cache-Control": "private, no-store"} if app_paused else
            {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-cache"},
        )
    product = PRODUCT_FRAGMENTS.get(app_code)
    if product:
        require_product_asset(request, db, product)
    if app_code == "masterclass-course":
        return private_product_file(STATIC_DIR / "masterclass-first-days-preview.html")
    if app_code == "recipes-course":
        template = (STATIC_DIR / "masterclass-first-days-preview.html").read_text(
            encoding="utf-8"
        )
        replacements = {
            "</head>": '<link rel="stylesheet" href="/assets/calories-course.css?v=20261018-typography"></head>',
            "Мастер-класс · первые дни": "Система рецептов",
            'id="masterclass-course-app"': 'id="recipes-course-app"',
            "edabalans_first_days_v2": "edabalans_recipes_course_v1",
            "COURSE_APP_REVEALS=true": "COURSE_APP_REVEALS=false",
            "/api/masterclass/course": "/api/recipes/course",
            "masterclass-course": "recipes-course",
            "course_day": "recipes_section",
            "course_material": "recipes_material",
            "К материалам дня": "К оглавлению",
        }
        for source, target in replacements.items():
            template = template.replace(source, target)
        return HTMLResponse(
            template,
            headers=PRIVATE_HEADERS,
        )
    if app_code == "calories-course":
        template = (STATIC_DIR / "masterclass-first-days-preview.html").read_text(
            encoding="utf-8"
        )
        replacements = {
            "</head>": '<link rel="stylesheet" href="/assets/calories-course.css?v=20261018-typography"></head>',
            "Мастер-класс · первые дни": "Калорийный курс",
            'id="masterclass-course-app"': 'id="calories-course-app"',
            "edabalans_first_days_v2": "edabalans_calories_course_v1",
            "COURSE_APP_REVEALS=true": "COURSE_APP_REVEALS=false",
            "/api/masterclass/course": "/api/calories/course",
            "/content/masterclass/course/course.json": "/content/calories/course/course.json",
            "masterclass-course": "calories-course",
            "course_day": "calories_stage",
            "course_material": "calories_material",
            "d.number===21": "d.number===days.length",
            "День ": "Этап ",
            "День пройден": "Этап пройден",
            "День уже открыт": "Этап уже открыт",
            "К материалам дня": "К материалам этапа",
            "Прошлый день": "Прошлый этап",
            "Задание на сегодня": "Задание этапа",
            "Следующий день": "Следующий этап",
            "следующий день": "следующий этап",
            "следующего дня": "следующего этапа",
            "Черновик · требуется редактура": "Материал готовится",
            "Нужна редактура": "Материал готовится",
            "Авторский материал для этой карточки ещё не загружен.": "Текст будет опубликован здесь.",
            "['dqs','recipes-part-1','recipes-part-2','closing-review']": "['dqs','recipes-part-1','recipes-part-2','closing-review','metabolism']",
            "дню ": "этапу ",
            "Открыть день ": "Открыть этап ",
            "Перейти к дню ": "Перейти к этапу ",
            "Мастер-класс завершён": "Калорийный курс завершён",
            "Мастер-класса": "Калорийного курса",
            "Мастер-класс": "Калорийный курс",
            "masterclass-web": "calories-course-web",
            "edabalans:masterclass-event": "edabalans:calories-event",
            "EdabalansMasterclassEventSink": "EdabalansCaloriesEventSink",
            "Masterclass load failed": "Calories course load failed",
            "через день": "на следующие сутки",
            "День": "Этап",
            "дня": "этапа",
            "день": "этап",
        }
        for source, target in replacements.items():
            template = template.replace(source, target)
        return HTMLResponse(
            template,
            headers=PRIVATE_HEADERS,
        )
    if app_code == "video-player":
        return public_asset(
            STATIC_DIR / "video-player-development" / "player-standard-with-contents.html"
        )
    path = STATIC_DIR / "apps" / f"{app_code}.html"
    if app_code == "strength":
        template = path.read_text(encoding="utf-8")
        names = {
            "arrow-left", "arrow-right", "calculator", "calendar-days", "chart-column",
            "chart-no-axes-combined", "check", "chevron-down", "circle-help", "clipboard-list",
            "dumbbell", "eye", "layout-grid", "list-checks", "pencil", "plus", "redo-2",
            "search", "settings", "star", "undo-2", "user-round", "x",
        }
        return HTMLResponse(
            embedded_ui_icons(names, "app-ui-", app_id=app_code) + template,
            headers=PRIVATE_HEADERS,
        )
    return private_product_file(path) if product or app_code == "account" else public_asset(path)


@router.get("/lk/install", include_in_schema=False)
def account_install_guide() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "account-install.html",
        headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow"},
    )


@router.get("/lk/install/v1", include_in_schema=False)
def account_install_guide_v1() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "account-install-v1.html",
        headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow"},
    )


@router.get("/training", include_in_schema=False)
@router.get("/training/", include_in_schema=False)
@router.get("/strength", include_in_schema=False)
@router.get("/strength/", include_in_schema=False)
def strength_standalone() -> HTMLResponse:
    return standalone_app_page("strength", "Силовые тренировки")


@router.get("/dqs", include_in_schema=False)
@router.get("/dqs/", include_in_schema=False)
def dqs_standalone() -> HTMLResponse:
    return standalone_app_page("dqs", "DQS · Дневник качества рациона")


@router.get("/metabolism", include_in_schema=False)
@router.get("/metabolism/", include_in_schema=False)
def metabolism_standalone() -> HTMLResponse:
    return standalone_app_page("metabolism", METABOLISM_APP_TITLE)


@router.get("/metabolism-old", include_in_schema=False)
@router.get("/metabolism-old/", include_in_schema=False)
def metabolism_old_standalone(request: Request) -> RedirectResponse:
    query = "?" + request.url.query if request.url.query else ""
    return RedirectResponse("/metabolism" + query, status_code=307)


@router.get("/recipes", include_in_schema=False)
@router.get("/recipes/", include_in_schema=False)
@router.get("/recipe-calculator", include_in_schema=False)
@router.get("/recipe-calculator/", include_in_schema=False)
def recipes_standalone() -> HTMLResponse:
    return standalone_app_page("recipes", "Калькулятор и каталог рецептов", maintenance=recipes_under_maintenance())


def standalone_app_page(app_code: str, title: str, *, maintenance: bool = False) -> HTMLResponse:
    template = (STATIC_DIR / "standalone-app.html").read_text(encoding="utf-8")
    if app_code == "strength":
        for alphabet in ("cyrillic", "latin"):
            template = template.replace(f'<link rel="preload" href="/assets/fonts/unbounded-800-{alphabet}-v1.woff2" as="font" type="font/woff2" crossorigin>\n', "")
    favicon_code = app_code
    favicon = (
        f"/assets/{favicon_code}-favicon.svg"
        if favicon_code in {"dqs", "strength", "metabolism"}
        else "/favicon.png"
    )
    template = (
        template.replace("{{PWA_HEAD}}", '<link rel="manifest" href="/assets/strength.webmanifest"><meta name="color-scheme" content="only light"><meta name="theme-color" content="#f5f5f7"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Силовые"><link rel="apple-touch-icon" href="/assets/strength-pwa-180.png">' if app_code == "strength" else '<link rel="manifest" href="/assets/account.webmanifest"><meta name="theme-color" content="#ffffff"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Личный кабинет"><link rel="apple-touch-icon" href="/apple-touch-icon.png">')
        .replace("{{APP_CODE}}", app_code)
        .replace("{{APP_MAINTENANCE}}", " data-edabalans-maintenance" if maintenance else "")
        .replace("{{APP_TITLE}}", title)
        .replace("{{APP_FAVICON}}", favicon)
    )
    return HTMLResponse(
        template,
        headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow"},
    )


@router.get("/max-app", include_in_schema=False)
@router.get("/max-app/", include_in_schema=False)
def max_app_entry() -> Response:
    if recipes_under_maintenance():
        template = (STATIC_DIR / "max-app.html").read_text(encoding="utf-8")
        return HTMLResponse(
            template.replace('<main id="max-app-root"', '<main id="max-app-root" data-edabalans-maintenance'),
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
        )
    response = public_asset(STATIC_DIR / "max-app.html")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/apps/dqs-category-rules.js", include_in_schema=False)
def dqs_category_rules(request: Request, db: Session = Depends(get_db)) -> FileResponse:
    require_product_asset(request, db, "masterclass", "dqs")
    return private_product_file(STATIC_DIR / "apps" / "dqs-category-rules.js")


@router.get("/apps/dqs-scoring.js", include_in_schema=False)
def dqs_scoring(request: Request, db: Session = Depends(get_db)) -> FileResponse:
    require_product_asset(request, db, "dqs")
    return private_product_file(STATIC_DIR / "apps" / "dqs-scoring.js")


@router.get("/apps/dqs-tutorial/{slide}.png", include_in_schema=False)
def dqs_tutorial_image(slide: Literal["top", "views", "entry"], request: Request, db: Session = Depends(get_db)) -> FileResponse:
    require_product_asset(request, db, "dqs")
    return private_product_file(STATIC_DIR / "apps" / "dqs-tutorial" / f"{slide}.png")


@router.get("/assets/strength-exercises/{asset_name}", include_in_schema=False)
def strength_exercise_asset(asset_name: str, request: Request, db: Session = Depends(get_db)) -> FileResponse:
    allowed = {
        url.rsplit("/", 1)[-1]
        for item in BASE_STRENGTH_EXERCISES
        for url in (item["media_url"], item["guide"]["muscle_image_url"], *item.get("legacy_asset_urls", []))
        if url.startswith("/assets/strength-exercises/")
    }
    if asset_name not in allowed:
        raise HTTPException(status_code=404, detail="exercise asset not found")
    require_product_asset(request, db, "strength")
    response = private_product_file(STATIC_DIR / "strength-exercises" / asset_name)
    if asset_name.endswith(".webp"):
        response.headers["Content-Type"] = "image/webp"
    return response


@router.get("/assets/strength-tutorial/{asset_path:path}", include_in_schema=False)
def strength_tutorial_asset(asset_path: str, request: Request, db: Session = Depends(get_db)) -> FileResponse:
    pages = {"index.html", "tutorial.css", "tutorial.js", "content.json"}
    images = {
        "top", "card", "copy", "paste", "toolbar", "new-date", "templates",
        "composition", "history-training", "history-exercise", "send-control",
        "send", "saved", "error",
        "intro", "editor-entry", "template-board", "journal-view", "history-aligned",
        "history-compact", "workout-date", "exercise-info-entry", "exercise-guide", "exercise-card", "guided-workout", "guided-finish",
    }
    if asset_path not in pages | {f"images/{name}.png" for name in images}:
        raise HTTPException(status_code=404, detail="tutorial asset not found")
    require_product_asset(request, db, "strength")
    return private_product_file(STATIC_DIR / "strength-tutorial" / asset_path)


@router.get("/assets/fonts/{font_name}", include_in_schema=False)
def typography_font(font_name: str) -> FileResponse:
    if font_name not in {
        "manrope-cyrillic-v1.woff2", "manrope-latin-v1.woff2",
        "unbounded-800-cyrillic-v1.woff2", "unbounded-800-latin-v1.woff2",
    }:
        raise HTTPException(status_code=404, detail="font not found")
    response = FileResponse(STATIC_DIR / "fonts" / font_name, media_type="font/woff2")
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


@router.get("/masterclass-discussion-sw.js", include_in_schema=False)
def discussion_service_worker() -> FileResponse:
    return FileResponse(STATIC_DIR / "masterclass-discussion-sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/lk"})


@router.get("/assets/ui-icons/lucide.svg", include_in_schema=False)
def ui_icon_sprite() -> FileResponse:
    return public_asset(STATIC_DIR / "ui-icons" / "lucide.svg", stable_loader=True)


@router.get("/footer-preview", include_in_schema=False)
def footer_preview() -> RedirectResponse:
    return RedirectResponse(
        "/preview/app-visual-catalog/brandbook#footers",
        status_code=307,
        headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-cache"},
    )


@router.get("/assets/homepage-tariff-cards.html", include_in_schema=False)
def homepage_tariff_cards() -> HTMLResponse:
    source = (STATIC_DIR / "homepage-preview" / "release-candidate.html").read_text(encoding="utf-8")
    styles = homepage_library_fragment(source, "tariff-card-css")
    cards = homepage_library_fragment(source, "tariff-card-markup")
    icons = homepage_library_fragment(source, "tariff-card-icons")
    return HTMLResponse(styles + cards + icons, headers={"Cache-Control": "no-cache"})


@router.get("/assets/{asset_name}", include_in_schema=False)
def app_asset(asset_name: str, request: Request, db: Session = Depends(get_db)) -> FileResponse:
    if asset_name == "browser-errors.js":
        return public_asset(STATIC_DIR / asset_name, stable_loader=True)
    if asset_name in {"strength.webmanifest", "account.webmanifest"}:
        return FileResponse(STATIC_DIR / asset_name, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})
    if asset_name == "brain-logo.png":
        return public_asset(STATIC_DIR / "homepage-preview" / "favicon-no-outline.png")
    if asset_name in {"article-typography.css", "article-note.css"}:
        filename = asset_name.removeprefix("article-")
        return public_asset(STATIC_DIR.parents[2] / "content" / "article-components" / filename)
    if asset_name not in {
        "admin-workspaces.css", "admin-workspaces.js",
        "dqs-favicon.svg", "strength-favicon.svg", "metabolism-favicon.svg",
        "strength-journal.css", "strength-journal-model.js", "strength-template-board.js", "strength-energy.js", "strength-energy-guide.js", "metabolism-basal.js", "app-client-picker.mjs", "messenger-connection.mjs",
        "strength.webmanifest", "strength-pwa-180.png", "strength-pwa-192.png", "strength-pwa-512.png",
        "account-pwa-512.png",
        "masterclass.js", "masterclass.css", "homepage-tariff-cards.js", "app-shell.css", "max-logo.png", "site-typography.css",
        "content-gallery.js", "public-program-card.css", "public-program-card.js",
        "payment-page.css", "payment-page.js",
        "account-visual.css", "account-legacy-offer.js", "course-visual.css", "calories-course.css",
        "course-product-popup.js", "course-product-popup.css", "reading-position.js", "reading-position.css",
        "account-theme.css", "account-theme.js",
        "questionnaire-person.js", "questionnaire-person.css",
        "masterclass-feedback.js", "masterclass-feedback.css",
        "masterclass-discussion.js", "masterclass-discussion.css",
    }:
        raise HTTPException(status_code=404, detail="asset not found")
    if asset_name in PRODUCT_ASSETS:
        require_product_asset(request, db, *PRODUCT_ASSETS[asset_name])
        return private_product_file(STATIC_DIR / asset_name)
    return public_asset(STATIC_DIR / asset_name)


@router.get("/legal/{document_code}.html", include_in_schema=False)
def legal_document(document_code: str) -> FileResponse:
    if document_code not in {"index", "disclaimer", "privacy", "consent", "messages", "offer"}:
        raise HTTPException(status_code=404, detail="legal document not found")
    return public_asset(STATIC_DIR / "legal" / f"{document_code}.html")


@router.get("/legal", include_in_schema=False)
@router.get("/legal/", include_in_schema=False)
def legal_index() -> FileResponse:
    return public_asset(STATIC_DIR / "legal" / "index.html")


@router.get("/legal/legal.css", include_in_schema=False)
def legal_stylesheet() -> FileResponse:
    return public_asset(STATIC_DIR / "legal" / "legal.css")


@router.get("/legal/{document_code}", include_in_schema=False)
def legal_document_friendly(document_code: str) -> FileResponse:
    if document_code not in {"disclaimer", "privacy", "consent", "messages", "offer"}:
        raise HTTPException(status_code=404, detail="legal document not found")
    return public_asset(STATIC_DIR / "legal" / f"{document_code}.html")


@router.get("/intensive/intensive.css", include_in_schema=False)
def intensive_stylesheet() -> FileResponse:
    return public_asset(STATIC_DIR / "intensive" / "intensive.css")


@router.get("/intensive/intensive.js", include_in_schema=False)
def intensive_script() -> FileResponse:
    return public_asset(STATIC_DIR / "intensive" / "intensive.js")


@router.get("/intensive/runtime.js", include_in_schema=False)
def intensive_runtime_script() -> FileResponse:
    return public_asset(STATIC_DIR / "intensive" / "runtime.js")


@router.get("/intensive/tilda-loader.js", include_in_schema=False)
def intensive_tilda_loader() -> FileResponse:
    return public_asset(
        STATIC_DIR / "intensive" / "tilda-loader.js",
        stable_loader=True,
    )


@router.get("/intensive/intensive-components.css", include_in_schema=False)
def intensive_components_stylesheet() -> FileResponse:
    return public_asset(STATIC_DIR / "intensive" / "intensive-components.css")


@router.get("/intensive/max-full-colored-official.png", include_in_schema=False)
def intensive_max_logo() -> FileResponse:
    return public_asset(STATIC_DIR / "intensive" / "max-full-colored-official.png")


@router.get("/intensive/assets/{day_code}/{asset_name}", include_in_schema=False)
def intensive_content_asset(day_code: str, asset_name: str) -> FileResponse:
    allowed = {
        "roadmap": {
            "before-after-after-trimmed.png", "dqs-category-score.png",
            "food-balance-spectrum.png", "fruit-and-vegetable-consumption-2024.png",
            "training-promises-without-hourly-notes.webp", "wait-a-moment-meme-approved.png",
            "telegram-plane.svg", "manrope-800.ttf",
        },
        "intensive-day-2": {
            "intro-cat.png",
            "product-categories.png",
            "alexandra-review.jpg",
        }
    }
    if asset_name not in allowed.get(day_code, set()):
        raise HTTPException(status_code=404, detail="intensive asset not found")
    return public_asset(STATIC_DIR / "intensive" / "assets" / day_code / asset_name)


@router.get("/intensive/onepage{asset_name}", include_in_schema=False)
def intensive_onepage_asset(asset_name: str) -> FileResponse:
    if asset_name not in {".js", ".css", "-tracking.js", "-components.css"}:
        raise HTTPException(status_code=404, detail="intensive asset not found")
    return public_asset(STATIC_DIR / "intensive" / ("onepage" + asset_name))


def _legacy_public_redirect(request: Request, target: str, fragment: str = "") -> RedirectResponse:
    personal = bool(set(request.query_params) & {"i", "token", "visitor_transfer", "source_context", "browser_context"})
    headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"} if personal else None
    return RedirectResponse(urlunsplit(("", "", target, request.url.query, fragment)), status_code=307 if personal else 301, headers=headers)


@router.get("/master-klass", include_in_schema=False)
@router.get("/podgotovka2", include_in_schema=False)
def legacy_public_landing(request: Request) -> RedirectResponse:
    target = "/" if request.url.path == "/master-klass" else "/podgotovka"
    return _legacy_public_redirect(request, target)


@router.get("/intensiv", include_in_schema=False)
@router.get("/intensiv_1", include_in_schema=False)
@router.get("/intensive_pohodenye", include_in_schema=False)
@router.get("/intensiv_old", include_in_schema=False)
@router.get("/intensiv_d1", include_in_schema=False)
@router.get("/intensiv_d2", include_in_schema=False)
@router.get("/intensiv_d3", include_in_schema=False)
@router.get("/intensiv_d4", include_in_schema=False)
def legacy_intensive_page(request: Request) -> RedirectResponse:
    path = request.url.path
    destinations = {
        "/intensiv_d1": ("/intensive", "block-1"),
        "/intensiv_d2": ("/intensive", "block-2"),
        "/intensiv_d3": ("/intensive", "block-2"),
        "/intensiv_d4": ("/intensive", "block-3"),
    }
    target, fragment = destinations.get(path, ("/intensive", ""))
    return _legacy_public_redirect(request, target, fragment)


@router.get("/easy", include_in_schema=False)
@router.get("/easy/", include_in_schema=False)
def easy_article(request: Request) -> RedirectResponse:
    """Expand a public Threads placement code without passing access credentials."""
    attribution = {
        key: value[:256]
        for key, value in request.query_params.items()
        if key in DIRECT_INTENSIVE_ATTRIBUTION_PRIORITY or key == "alias"
    }
    # Threads can normalize ?abcd to ?abcd= or append a click identifier.
    codes = [
        key for key, value in request.query_params.multi_items()
        if not value and re.fullmatch(r"[a-z0-9]{4}", key)
    ]
    if len(codes) == 1 and not attribution:
        attribution = {
            "utm_source": "threads",
            "utm_medium": "social",
            "utm_campaign": "easy",
            "utm_content": codes[0],
        }
    target = public_site_origin() + "/intensive"
    if attribution:
        target += "?" + urlencode(attribution)
    return RedirectResponse(target, status_code=307, headers={
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex, nofollow",
    })


@router.get("/intensive", include_in_schema=False)
@router.get("/intensive/", include_in_schema=False)
def intensive_onepage(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    supplied_token = request.query_params.get("i") or request.query_params.get("token")
    if supplied_token:
        token_row = consume_access_token(db, supplied_token)
        if token_row is None:
            raise HTTPException(status_code=404, detail="intensive link not found")
        record_entry_attribution(db, token_row.user_id, token_row.platform, request)
        db.commit()
        # Restore the existing session, then remove the code before any third-party JS.
        query = urlencode([(key, value) for key, value in request.query_params.multi_items()
                           if key not in {"i", "token"}])
        response = RedirectResponse("/intensive" + ("?" + query if query else ""), status_code=303)
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        attach_personal_browser(db, request, response, settings.app_auth_secret, supplied_token)
        set_session(response, request, settings.app_auth_secret, token_row.user_id, token_row.platform)
    else:
        identity = session_identity(request, settings.app_auth_secret)
        identified = identity is not None and db.get(User, identity[0]) is not None
        from app.account_auth_routes import native_session_actor

        reader = native_session_actor(request, db)
        if reader is None and identified:
            reader = db.get(User, identity[0])
        reading_account = hashlib.sha256(reader.id.bytes).hexdigest() if reader else ""
        homepage_offer = request.query_params.get("utm_content") == HOMEPAGE_OFFER_SOURCE
        if homepage_offer:
            # Browser attribution may identify a buyer without granting cabinet access.
            offer_reader = reader
            if offer_reader is None:
                browser_id = context_id(settings.app_auth_secret, request.cookies.get(VISITOR_COOKIE_NAME))
                browser = state_row(db, browser_id) if browser_id else None
                if browser and browser.user_id:
                    offer_reader = db.get(User, browser.user_id)
            if offer_reader and offer_reader.status == "active" and not offer_reader.merged_into_user_id:
                owns_masterclass = has_course(active_resource_codes(db, offer_reader.id), "ACCESS_MASTERCLASS")
                has_paid_masterclass = not owns_masterclass and any(
                    str(purchase.get("product_code") or "").startswith("MASTERCLASS_")
                    for purchase in purchased_products(db, offer_reader.id)
                )
                homepage_offer = not (owns_masterclass or has_paid_masterclass)
        response = HTMLResponse(render_intensive_onepage(
            identified=identified,
            reading_account=reading_account,
            homepage_offer=homepage_offer,
            miniapp=(request.query_params.get("utm_medium") == "miniapp"
                     and request.query_params.get("from") in {"tg", "max"}),
            canonical_url=public_site_origin() + "/intensive" if not request.query_params else None,
        ))
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/intensive/archive", include_in_schema=False)
@router.get("/intensive/menu", include_in_schema=False)
def intensive_menu(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Serve the menu directly, optionally restoring a personal intensive session.

    New personal links intentionally use this 200 response rather than a redirect so
    messenger source parameters remain visible to the browser runtime.
    """
    response = public_asset(STATIC_DIR / "intensive" / "index.html")
    response.headers["Referrer-Policy"] = "no-referrer"
    supplied_token = request.query_params.get("i") or request.query_params.get("token")
    if supplied_token:
        token_row = consume_access_token(db, supplied_token)
        if token_row is None:
            raise HTTPException(status_code=404, detail="intensive link not found")
        record_entry_attribution(db, token_row.user_id, token_row.platform, request)
        db.commit()
        attach_personal_browser(db, request, response, settings.app_auth_secret, supplied_token)
        set_session(
            response,
            request,
            settings.app_auth_secret,
            token_row.user_id,
            token_row.platform,
        )
    return response


@router.get("/intensive/start", include_in_schema=False)
def intensive_entry(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    identity = None
    supplied_token = request.query_params.get("i") or request.query_params.get("token")
    if supplied_token:
        token_row = consume_access_token(db, supplied_token)
        if token_row is None:
            raise HTTPException(status_code=404, detail="intensive link not found")
        identity = (token_row.user_id, token_row.platform)
        record_entry_attribution(db, token_row.user_id, token_row.platform, request)
        db.commit()
    if identity is None:
        identity = session_identity(request, settings.app_auth_secret)
    if identity is not None and db.get(User, identity[0]) is None:
        identity = None
    if identity is None:
        return RedirectResponse(attributed_path(request, "/intensive"), status_code=307)
    user_id, platform = identity
    rows = progress_rows(db, user_id)
    target = "/intensive" if 4 in rows else f"/intensive/day-{current_day(rows)}"
    response = RedirectResponse(attributed_path(request, target), status_code=307)
    response.headers["Referrer-Policy"] = "no-referrer"
    if supplied_token:
        attach_personal_browser(db, request, response, settings.app_auth_secret, supplied_token)
    set_session(response, request, settings.app_auth_secret, user_id, platform)
    return response


@router.get("/api/intensive/state")
def intensive_state(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    public_state = {
        "identified": False,
        "platform": None,
        "opened_days": [],
        "assignment_days": [],
        "current_day": 1,
        "unlocked_days": [1, 2, 3, 4],
        "unlock_at": {},
        "offer": None,
    }
    identity = session_identity(request, settings.app_auth_secret)
    if identity is None:
        return public_state
    user_id, platform = identity
    if db.get(User, user_id) is None:
        return public_state
    return state_payload(db, user_id, platform)


@router.post("/api/intensive/events")
async def intensive_client_event(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    identity = session_identity(request, settings.app_auth_secret)
    if identity is None or db.get(User, identity[0]) is None:
        raise HTTPException(status_code=401, detail="intensive identity required")
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid intensive event") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="invalid intensive event")
    user_id, platform = identity
    try:
        event = record_client_event(
            db,
            user_id,
            platform,
            str(body.get("event_type") or ""),
            str(body.get("event_id") or ""),
            body,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {"ok": True, "event_id": str(event.id), "event_type": event.event_type}


@router.get("/api/intensive/offer-token")
def intensive_offer_token(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    identity = session_identity(request, settings.app_auth_secret)
    if identity is None:
        raise HTTPException(status_code=401, detail="intensive identity required")
    user_id, _ = identity
    # Only honour offers issued before the archive promotion ended.
    offer = offer_for_user(db, user_id)
    if offer is None or offer.status != "active" or not offer.expires_at:
        raise HTTPException(status_code=404, detail="intensive offer not found")
    expires_at = offer.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="intensive offer expired")
    token = create_offer_token(db, user_id, expires_at)
    db.commit()
    return {
        "ok": True,
        "offer_id": "intensive-day4-1000",
        "discount_amount": 1000,
        "expires_at": expires_at.isoformat(),
        "token": token,
    }


@router.post("/api/intensive/day-{day_number}/post/{messenger}")
def intensive_post_target(
    day_number: int,
    messenger: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    if day_number not in range(1, 4) or messenger not in {"telegram", "max"}:
        raise HTTPException(status_code=404, detail="intensive post not found")
    targets = {
        (1, "telegram"): settings.intensive_day_1_telegram_post_url,
        (1, "max"): settings.intensive_day_1_max_post_url,
        (2, "telegram"): settings.intensive_day_2_telegram_post_url,
        (2, "max"): settings.intensive_day_2_max_post_url,
        (3, "telegram"): settings.intensive_day_3_telegram_post_url,
        (3, "max"): settings.intensive_day_3_max_post_url,
    }
    target = targets.get((day_number, messenger))
    target_parts = urlsplit(target or "")
    if target_parts.scheme != "https" or not target_parts.netloc:
        raise HTTPException(status_code=503, detail="intensive assignment is not published")
    identity = session_identity(request, settings.app_auth_secret)
    if identity is None:
        return {"target_url": target}
    user_id, identity_platform = identity
    if messenger != identity_platform:
        raise HTTPException(
            status_code=403,
            detail="intensive messenger does not match personal link",
        )
    if mark_assignment_opened(db, user_id, day_number, messenger) is None:
        raise HTTPException(status_code=409, detail="intensive day is not open")
    db.commit()
    return {"target_url": target}


def intensive_day_asset(
    day_code: str,
    request: Request,
    settings: Settings,
    db: Session,
) -> Response:
    if day_code not in {"day-1", "day-2", "day-3", "day-4"}:
        raise HTTPException(status_code=404, detail="intensive day not found")
    day_number = int(day_code[-1])
    identity = None
    direct_delivery = False
    supplied_token = request.query_params.get("i") or request.query_params.get("token")
    if supplied_token:
        token_row = consume_access_token(db, supplied_token)
        if token_row is None:
            raise HTTPException(status_code=404, detail="intensive link not found")
        identity = (token_row.user_id, token_row.platform)
        direct_delivery = True
        record_entry_attribution(db, token_row.user_id, token_row.platform, request)
    if identity is None:
        identity = session_identity(request, settings.app_auth_secret)
    if identity is not None and db.get(User, identity[0]) is None:
        identity = None
    if identity is not None:
        user_id, platform = identity
        if open_day(
            db,
            user_id,
            day_number,
            allow_direct_delivery=direct_delivery,
        ) is None:
            return RedirectResponse(attributed_path(request, "/intensive/archive"), status_code=307)
        db.commit()
    response = public_asset(STATIC_DIR / "intensive" / f"{day_code}.html")
    response.headers["Referrer-Policy"] = "no-referrer"
    if identity is not None:
        set_session(
            response,
            request,
            settings.app_auth_secret,
            user_id,
            platform,
        )
    return response


@router.get("/intensive/{day_code}.html", include_in_schema=False)
def intensive_day_html(
    day_code: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    return intensive_day_asset(day_code, request, settings, db)


@router.get("/intensive/{day_code}", include_in_schema=False)
def intensive_day_friendly(
    day_code: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    return intensive_day_asset(day_code, request, settings, db)


def error(message: str) -> dict[str, Any]:
    return {"ok": False, "error": message}


def jsonp(payload: dict[str, Any], callback: str | None) -> Response:
    if callback and JSONP_CALLBACK.match(callback):
        body = f"{callback}({json.dumps(payload, ensure_ascii=False, separators=(',', ':'))});"
        return Response(body, media_type="application/javascript; charset=utf-8")
    return JSONResponse(payload)


def empty_strength_state(user_id: uuid.UUID) -> StrengthState:
    return StrengthState(
        user_id=user_id,
        workout_types=[
            {"workout_type": 1, "title": "Шаблон 1", "active": True, "sort_order": 1},
            {"workout_type": 2, "title": "Шаблон 2", "active": True, "sort_order": 2},
            {"workout_type": 3, "title": "Шаблон 3", "active": True, "sort_order": 3},
        ],
        hidden_exercises=[],
        workouts=[],
        source="app",
    )


# Exercise identities remain stable; approved guides and additions are code-owned.
BASE_STRENGTH_EXERCISES: tuple[dict[str, Any], ...] = tuple(
    json.loads(Path(__file__).with_name("strength_exercise_guides.json").read_text(encoding="utf-8"))
)


def strength_account_catalog(db: Session, state: StrengthState) -> list[dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {
        item["code"]: {
            "exercise_id": item["code"],
            "exercise_name": item["name"],
            "short_name": item.get("short_name", item["name"]),
            "full_name": item.get("full_name", item["guide"]["title"]),
            "source": "base",
            "catalog_active": True,
            "muscles": item["muscles"],
            "tips": item["tips"],
            "media_url": item["media_url"],
            "guide": item["guide"],
            "training": item.get("training"),
            "energy_category": item["energy_category"],
            "energy_unit": item["energy_unit"],
        }
        for item in BASE_STRENGTH_EXERCISES
    }
    for setting in state.hidden_exercises or []:
        if not isinstance(setting, dict) or setting.get("scope") != "catalog":
            continue
        exercise_id = str(setting.get("exercise_id") or "").strip()
        exercise_name = str(setting.get("exercise_name") or "").strip()
        if exercise_id and exercise_name:
            items[exercise_id] = {
                "exercise_id": exercise_id,
                "exercise_name": exercise_name,
                "source": "custom",
                "catalog_active": setting.get("catalog_active") is not False,
                "muscles": "",
                "tips": [],
                "media_url": "",
                "energy_category": setting.get("energy_category"),
                "energy_unit": setting.get("energy_unit"),
            }
    referenced_ids = {
        str(setting.get("exercise_id"))
        for setting in (state.hidden_exercises or [])
        if isinstance(setting, dict)
        and setting.get("scope") != "catalog"
        and setting.get("exercise_id")
    }
    for workout in state.workouts or []:
        if isinstance(workout, dict):
            referenced_ids.update(workout.get("removed_exercise_ids", []))
    if referenced_ids:
        for exercise in db.scalars(
            select(StrengthExercise).where(
                StrengthExercise.active.is_(True),
                StrengthExercise.code.in_(referenced_ids),
            )
        ).all():
            items.setdefault(exercise.code, {
                "exercise_id": exercise.code,
                "exercise_name": exercise.name,
                "source": "history",
                "catalog_active": True,
                "muscles": "",
                "tips": [],
                "media_url": "",
            })
    for workout in state.workouts or []:
        if not isinstance(workout, dict):
            continue
        for exercise in workout.get("exercises", []):
            if not isinstance(exercise, dict):
                continue
            exercise_id = str(exercise.get("exercise_id") or "").strip()
            exercise_name = str(exercise.get("exercise_name") or "").strip()
            if exercise_id and exercise_name and exercise_id not in items:
                items[exercise_id] = {
                    "exercise_id": exercise_id,
                    "exercise_name": exercise_name,
                    "source": "history",
                    "catalog_active": True,
                    "muscles": "",
                    "tips": [],
                    "media_url": "",
                }
    energy_fields = ("energy_category", "energy_unit")
    for exercise_id, item in items.items():
        base = items.get(LEGACY_EXERCISE_IDS.get(exercise_id))
        if item["source"] != "history" or base is None:
            continue
        energy = {field: base[field] for field in energy_fields}
        # This legacy row represented either a pulldown or an assisted pull-up.
        # Use the shared measurement only if both possible movements still agree.
        if exercise_id == "pullup" and any(
            items["lat-pulldown"][field] != value for field, value in energy.items()
        ):
            continue
        item.update(energy)
    for setting in (state.hidden_exercises or []):
        if isinstance(setting, dict) and setting.get("scope") == "energy":
            item = items.get(setting.get("exercise_id"))
            if item and item["source"] != "base":
                item.update(energy_category=setting.get("energy_category"), energy_unit=setting.get("energy_unit"))
    return list(items.values())


def strength_exercise_display_names(db: Session, state: StrengthState) -> dict[str, str]:
    return {
        str(item["exercise_id"]): item.get("full_name") or item["exercise_name"]
        for item in strength_account_catalog(db, state)
    }


APP_STATE_MODELS = {
    "dqs": DqsState,
    "strength": StrengthState,
    "metabolism": MetabolismState,
}


def app_resource_codes(app_code: str) -> tuple[str, ...]:
    if app_code == "metabolism":
        return ("metabolism", "ACCESS_CALORIES", "ACCESS_CALORIES_LEGACY")
    return (app_code,)


def empty_app_state(app_code: str, user_id: uuid.UUID) -> Any:
    if app_code == "dqs":
        return DqsState(user_id=user_id, days={}, source="admin_open")
    if app_code == "strength":
        state = empty_strength_state(user_id)
        state.source = "admin_open"
        return state
    if app_code == "metabolism":
        return MetabolismState(user_id=user_id, variants={}, source="admin_open")
    raise HTTPException(status_code=404, detail="app not found")


@router.get("/api/apps/dqs")
def dqs_legacy_get(
    request: Request,
    action: str = "ping",
    email: str = "",
    startDate: str = "",
    day: str = "",
    data: str = "",
    callback: str | None = None,
    db: Session = Depends(get_db),
) -> Response:
    try:
        if action == "ping":
            return jsonp({"ok": True, "service": "DQS", "dayCount": 30, "categoryCount": 17}, callback)
        user = require_user_resource(db, require_native_user(request, db), "dqs")
        require_dqs_revealed(db, user.id)
        # The native DQS transport is same-origin, including its legacy JSONP requests.
        fetch_site = request.headers.get("sec-fetch-site")
        source = request.headers.get("origin") or request.headers.get("referer")
        if fetch_site not in (None, "same-origin") or (fetch_site is None and not source):
            raise HTTPException(403, "Недопустимый источник запроса")
        if source and (urlsplit(source).scheme, urlsplit(source).netloc) != (request.url.scheme, request.url.netloc):
            raise HTTPException(403, "Недопустимый источник запроса")
        payload = apply_dqs_action(db, user, action, startDate, day, data)
        from app.account_auth_routes import ACCOUNT_VIEW_HEADER
        if action == "saveDay" and payload.get("ok") and not request.headers.get(ACCOUNT_VIEW_HEADER):
            record_application_open(db, user.id, "dqs")
        db.commit()
        return jsonp(payload, callback)
    except (AppAccessError, ValueError, TypeError, json.JSONDecodeError) as exc:
        db.rollback()
        return jsonp(error(str(exc)), callback)


def apply_dqs_action(
    db: Session,
    user: User,
    action: str,
    start_date: str,
    day: str,
    data: str,
    admin_username: str | None = None,
) -> dict[str, Any]:
    query = select(DqsState).where(DqsState.user_id == user.id)
    if action in {"saveDay", "setStartDate"}:
        # A single JSON column holds all days. Merge under a lock, compare only the edited day.
        query = query.with_for_update().execution_options(populate_existing=True)
    state = db.scalar(query)
    if not state:
        if admin_username:
            raise HTTPException(status_code=404, detail="application state not found")
        state = DqsState(user_id=user.id, days={}, source="app")
        db.add(state)
        db.flush()

    if action == "openUser":
        if not admin_username:
            event = db.scalar(select(MasterclassEvent).where(
                MasterclassEvent.user_id == user.id,
                MasterclassEvent.event_key == "dqs_opened",
            ))
            if not event:
                db.add(MasterclassEvent(
                    user_id=user.id,
                    event_key="dqs_opened",
                    event_type="dqs_opened",
                    placement="dqs",
                    details={},
                ))
                db.flush()
        days = [state.days.get(str(index)) for index in range(1, DAY_COUNT + 1)]
        tutorial_completed = db.scalar(select(MasterclassEvent.id).where(
            MasterclassEvent.user_id == user.id,
            MasterclassEvent.event_key == "dqs_tutorial_completed",
        )) is not None
        payload = {
            "ok": True,
            "email": primary_email(db, user.id),
            "startDate": state.start_date or "",
            "needsStartDate": not bool(state.start_date),
            "tutorialCompleted": tutorial_completed,
            "days": days,
            "version": state.version,
        }
    elif action == "completeTutorial":
        event = db.scalar(select(MasterclassEvent).where(
            MasterclassEvent.user_id == user.id,
            MasterclassEvent.event_key == "dqs_tutorial_completed",
        ))
        if not event:
            db.add(MasterclassEvent(
                user_id=user.id,
                event_key="dqs_tutorial_completed",
                event_type="dqs_tutorial_completed",
                placement="dqs",
                details={},
            ))
            db.flush()
        payload = {"ok": True, "completed": True}
    elif action == "setStartDate":
        date.fromisoformat(start_date)
        already = bool(state.start_date)
        if not already:
            state.start_date = start_date
            state.version += 1
        payload = {
            "ok": True,
            "startDate": state.start_date,
            "alreadySet": already,
            "version": state.version,
        }
    elif action == "saveDay":
        day_number = int(day)
        if not 1 <= day_number <= DAY_COUNT:
            raise ValueError("INVALID_DAY")
        incoming = json.loads(data)
        portions = incoming.get("p")
        diversity = incoming.get("d")
        if not isinstance(portions, list) or len(portions) != CATEGORY_COUNT:
            raise ValueError("INVALID_PORTIONS")
        if not isinstance(diversity, list) or len(diversity) != CATEGORY_COUNT:
            raise ValueError("INVALID_DIVERSITY")
        normalized_portions = []
        for value in portions:
            number = float(value)
            if (
                not math.isfinite(number)
                or number < 0
                or abs(number * 2 - round(number * 2)) > 0.000001
            ):
                raise ValueError("PORTION_MUST_BE_HALF_STEP")
            normalized_portions.append(round(number * 2) / 2)
        if any(value not in (True, False, None) for value in diversity):
            raise ValueError("INVALID_DIVERSITY_VALUE")
        saved = {
            "v": 2,
            "updated": datetime.now(timezone.utc).isoformat(),
            "p": normalized_portions,
            "d": diversity,
        }
        next_days = dict(state.days or {})
        previous = next_days.get(str(day_number)) or {}
        if "baseUpdated" in incoming and incoming["baseUpdated"] != (previous.get("updated") or ""):
            if previous.get("p") == saved["p"] and previous.get("d") == saved["d"]:
                # An earlier response can be lost even after the transaction commits.
                return {"ok": True, "data": previous, "version": state.version}
            return {"ok": False, "error": "DQS_DAY_CHANGED", "current": previous}
        next_days[str(day_number)] = saved
        state.days = next_days
        state.version += 1
        payload = {"ok": True, "data": saved, "version": state.version}
    else:
        payload = error("UNKNOWN_ACTION")

    if (
        admin_username
        and action in {"completeTutorial", "setStartDate", "saveDay"}
        and payload.get("ok")
    ):
        db.add(AdminAppEdit(
            admin_username=admin_username,
            target_user_id=user.id,
            app_code="dqs",
            action=action,
            details={"version_after": state.version},
        ))
    return payload


@router.post("/admin/api/apps/dqs/users/{user_id}/runtime")
async def admin_dqs_runtime(
    user_id: uuid.UUID,
    request: Request,
    admin_username: str = Depends(require_application_manager),
    db: Session = Depends(get_db),
) -> JSONResponse:
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        body = await request.json()
        payload = apply_dqs_action(
            db,
            user,
            str(body.get("action") or "ping"),
            str(body.get("startDate") or ""),
            str(body.get("day") or ""),
            str(body.get("data") or ""),
            admin_username,
        )
        db.commit()
        return JSONResponse(payload)
    except HTTPException:
        db.rollback()
        raise
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        db.rollback()
        return JSONResponse(error(str(exc)), status_code=400)


@router.get("/api/apps/dqs/access")
def dqs_access_status(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Confirm DQS entitlement before the shared legal gate is displayed."""
    try:
        user = require_user_resource(
            db, require_native_user(request, db), "dqs", require_legal_acceptance=False
        )
        require_dqs_revealed(db, user.id)
    except AppAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "ok": True,
        "legal": legal_status_payload(db, user.id),
    }


def strength_example_restore_token(user_id: uuid.UUID, session_id: str, number: int) -> str:
    settings = get_settings()
    secret = settings.app_auth_secret or settings.admin_password
    if not secret:
        return ""
    payload = json.dumps(["strength-example-restore", str(user_id), session_id, number])
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def strength_payload(db: Session, state: StrengthState, user_id: uuid.UUID, workout_type: int, *,
                     catalog_only: bool = False, include_templates: bool = False,
                     account_catalog: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if account_catalog is None:
        account_catalog = strength_account_catalog(db, state)
    catalog = []
    settings = {
        (str(item.get("exercise_id")), int(item.get("workout_type", 0))): item
        for item in (state.hidden_exercises or [])
        if isinstance(item, dict) and item.get("scope") != "catalog"
    }
    template_workouts = [
        item for item in (state.workouts or [])
        if isinstance(item, dict) and int(item.get("workout_type", 0)) == workout_type
    ]
    latest_template = max(
        template_workouts,
        key=lambda item: int(item.get("session_number") or 0),
        default={},
    )
    latest_order = {
        str(item.get("exercise_id")): int(item.get("sort_order") or index)
        for index, item in enumerate(latest_template.get("exercises", []), 1)
        if isinstance(item, dict) and item.get("exercise_id")
    }
    template_ids = {
        str(item.get("exercise_id"))
        for workout in template_workouts
        for item in workout.get("exercises", [])
        if isinstance(item, dict) and item.get("exercise_id")
    }
    # Explicit workout removal does not change inferred legacy template membership.
    for workout in template_workouts:
        template_ids.update(workout.get("removed_exercise_ids", []))
    for default_order, exercise in enumerate(account_catalog, 1):
        exercise_id = str(exercise["exercise_id"])
        own = settings.get((exercise_id, workout_type), {})
        catalog.append({
            "user_id": str(user_id),
            "workout_type": workout_type,
            **exercise,
            "active": own.get("active", exercise_id in template_ids),
            "sort_order": own.get("sort_order", latest_order.get(exercise_id, default_order)),
        })
    catalog.sort(key=lambda item: int(item.get("sort_order") or 0))

    sessions, session_exercises, sets = [], [], []
    # Sessions belong to the person, not to a template. `workout_type` remains
    # provenance (and selects the future-plan catalogue above), but never
    # filters the exercise history returned to the client.
    own_workouts = [] if catalog_only else [w for w in (state.workouts or []) if isinstance(w, dict)]
    own_workouts.sort(key=lambda item: (not item.get("session_number"), int(item.get("session_number") or 0), str(item.get("created_at") or "")))
    for workout in own_workouts:
        session_id = str(workout.get("session_id") or workout.get("id"))
        number = int(workout.get("session_number") or 0) or None
        session_workout_type = int(workout.get("workout_type") or workout_type)
        sessions.append({
            "session_id": session_id, "user_id": str(user_id), "workout_type": session_workout_type,
            "session_number": number, "date": workout.get("date", ""), "status": workout.get("status", "planned"),
            "legacy_group": workout.get("legacy_group", ""), "source": workout.get("source", "app"),
            "created_at": workout.get("created_at", ""), "updated_at": workout.get("updated_at", ""),
            "legacy_session_number": workout.get("legacy_session_number", ""),
            "date_inferred": workout.get("date_inferred") is True,
            "date_unknown": workout.get("date_unknown") is True,
            "actual_duration_minutes": workout.get("actual_duration_minutes"),
            "duration_source": workout.get("duration_source"),
            "timer_started_at": workout.get("timer_started_at"),
            "timer_finished_at": workout.get("timer_finished_at"),
            "guided_opened_at": workout.get("guided_opened_at"),
            "guided_last_fact_at": workout.get("guided_last_fact_at"),
            "guided_finished_at": workout.get("guided_finished_at"),
            "guided_original_date": workout.get("guided_original_date"),
            "queued_plan": workout.get("queued_plan") is True,
            "removed_exercise_ids": workout.get("removed_exercise_ids", []),
        })
        if workout.get("source") == "model_example_at_owner_request":
            sessions[-1]["example_restore_token"] = strength_example_restore_token(user_id, session_id, number or 0)
        for ex_index, exercise in enumerate(workout.get("exercises", []), 1):
            session_exercises.append({
                "session_id": session_id, "user_id": str(user_id), "workout_type": session_workout_type,
                "session_number": number, "exercise_id": exercise.get("exercise_id"),
                "exercise_name": exercise.get("exercise_name", ""),
                "sort_order": exercise.get("sort_order", ex_index), "note": exercise.get("note", ""),
                "coach_note": exercise.get("coach_note", ""),
                "plan_cleared": exercise.get("plan_cleared") is True,
                "progression_evidence": exercise.get("progression_evidence", ""),
                "source": exercise.get("source", "app"),
            })
            for set_index, item in enumerate(exercise.get("sets", []), 1):
                sets.append({
                    "session_id": session_id, "user_id": str(user_id), "workout_type": session_workout_type,
                    "session_number": number, "exercise_id": exercise.get("exercise_id"),
                    "exercise_name": exercise.get("exercise_name", ""), "set_number": item.get("set_number", set_index),
                    **{key: item.get(key, "") for key in (
                        "plan_weight", "plan_reps", "fact_weight", "fact_reps", "rpe",
                        "plan_weight_raw", "plan_reps_raw", "fact_weight_raw", "fact_reps_raw", "rpe_raw")},
                    "completed": item.get("completed") is True,
                    "role": item.get("role", "work"),
                    "source": item.get("source", "app"),
                })
    types = [{"user_id": str(user_id), **item} for item in (state.workout_types or [])]
    result = {
        "workout_types": types,
        "exercise_catalog": catalog,
        "sessions": sessions,
        "session_exercises": session_exercises,
        "sets": sets,
        "version": state.version,
    }
    if not catalog_only:
        from app.strength_templates import queue_plans
        result["future_exercise_plans"] = queue_plans(state.hidden_exercises or [])
    if include_templates:
        active_types = [int(item["workout_type"]) for item in types if item.get("active") is not False]
        result["template_catalog_ids"] = {
            str(kind): [
                item["exercise_id"] for item in
                (catalog if kind == workout_type else strength_payload(
                    db, state, user_id, kind, catalog_only=True, account_catalog=account_catalog
                )["exercise_catalog"])
                if item["active"] and item.get("catalog_active") is not False
            ]
            for kind in active_types
        }
    return result


@router.api_route("/api/apps/strength", methods=["GET", "POST"])
async def strength_legacy(request: Request, db: Session = Depends(get_db)) -> JSONResponse:
    try:
        if request.method == "GET":
            body = dict(request.query_params)
        else:
            body = json.loads((await request.body()).decode("utf-8"))
        action = str(body.get("action") or "ping")
        if action == "ping":
            return JSONResponse({"ok": True, "service": "strength-training"})
        read_actions = {"openUser", "getWorkout", "getWorkoutEnergy", "getStats", "messengerState"}
        if action not in read_actions:
            if request.method != "POST":
                raise HTTPException(405, "Изменения принимаются только через POST", headers={"Allow": "POST"})
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") not in (None, "same-origin") or (
                origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.url.scheme, request.url.netloc)
            ):
                raise HTTPException(403, "Недопустимый источник запроса")
        admin_username = None
        target_user_id = body.get("target_user_id")
        if target_user_id:
            admin_username = application_manager(request, db)
            if not admin_username:
                raise HTTPException(status_code=401, detail="admin authentication required")
            user = db.get(User, uuid.UUID(str(target_user_id)))
            if user is None or user.merged_into_user_id is not None:
                raise HTTPException(status_code=404, detail="user not found")
        else:
            user = require_user_resource(
                db, require_native_user(request, db), ("strength", "ACCESS_STRENGTH")
            )
            if not application_access_state(db, user.id, "strength")["start_open"]:
                raise AppAccessError("Курс тренировок откроется после Мастер-класса")
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == user.id))
        if not state:
            if admin_username:
                raise HTTPException(status_code=404, detail="application state not found")
            state = empty_strength_state(user.id)
            db.add(state)
            db.flush()
        from app.account_auth_routes import ACCOUNT_VIEW_HEADER
        can_coach = bool(application_manager(request, db)) and not request.headers.get(ACCOUNT_VIEW_HEADER)
        user_payload = {"user_id": str(user.id), "email": primary_email(db, user.id), "display_name": user.display_name or "", "status": user.status, "can_coach": can_coach, "can_calculate_progression": can_coach}
        if action == "calculateProgression":
            from app.strength_progression import preview
            if body.get("mode") not in {"manual", "guided"}:
                raise HTTPException(422, "Неизвестный режим расчёта")
            if body["mode"] == "manual" and not can_coach:
                raise HTTPException(403, "Ручной расчёт доступен тренеру")
            result = preview(state, strength_account_catalog(db, state), body, can_coach)
            return JSONResponse(result, status_code=200 if result["ok"] else 409, headers=PRIVATE_HEADERS)
        if action == "openUser":
            payload = {"ok": True, "user": user_payload}
        elif action == "messengerState":
            from app.masterclass_routes import _messenger_state, preferred_messenger_account
            payload = _messenger_state(db, user.id)
            destination = preferred_messenger_account(db, user.id)
            payload["destination"] = destination.platform if destination else None
            payload["recipient"] = ({"name": user.display_name or "", "username": destination.username or "",
                                     "platform_user_id": destination.platform_user_id} if destination else None)
            settings = get_settings()
            payload["bot_links"] = {
                "telegram": "https://t.me/" + settings.account_telegram_bot_username.strip().lstrip("@"),
                "max": "https://max.ru/" + settings.account_max_bot_username.strip().lstrip("@"),
            }
        elif action in {"createMessengerLink", "preferMessenger"}:
            if request.method != "POST":
                raise HTTPException(405, "Требуется POST")
            from app.masterclass_routes import create_user_messenger_link, set_user_preferred_messenger
            platform = str(body.get("platform") or "")
            payload = (create_user_messenger_link(db, user, platform, get_settings())
                       if action == "createMessengerLink" else set_user_preferred_messenger(db, user, platform))
        elif action == "getWorkout":
            workout_type = int(body.get("type") or 1)
            if str(body.get("initial") or "") == "1":
                active_types = [int(item["workout_type"]) for item in sorted(state.workout_types or [], key=lambda item: int(item.get("sort_order") or 0)) if item.get("active") is not False and item.get("hidden") is not True]
                latest = max((item for item in state.workouts or [] if int(item.get("workout_type") or 0) in active_types), key=lambda item: int(item.get("session_number") or 0), default={})
                workout_type = int(latest.get("workout_type") or (active_types[0] if active_types else 1))
            workout = strength_payload(db, state, user.id, workout_type,
                                       catalog_only=str(body.get("catalog_only") or "") == "1",
                                       include_templates=str(body.get("initial") or "") == "1")
            workout["selected_type"] = workout_type
            payload = {"ok": True, "user": user_payload, "workout": workout}
        elif action == "getWorkoutEnergy":
            profile = None
            if admin_username:
                profile = saved_basal_profile(db, user.id)
            else:
                try:
                    require_metabolism_user(db, user)
                except AppAccessError:
                    pass
                else:
                    profile = saved_basal_profile(db, user.id)
            payload = {"ok": True, **rules_payload(active_rules(db)), "basal_profile": profile}
        elif action == "saveExerciseEnergy":
            if request.method != "POST":
                raise HTTPException(405, "Требуется POST")
            state = db.scalar(select(StrengthState).where(StrengthState.id == state.id)
                              .execution_options(populate_existing=True).with_for_update())
            if state is None or body.get("version") is None or int(body["version"]) != int(state.version or 0):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            exercise_id = str(body.get("exercise_id") or "")
            item = next((item for item in strength_account_catalog(db, state) if item["exercise_id"] == exercise_id), None)
            if not item or item["source"] == "base":
                raise ValueError("Категория общего упражнения задаётся в каталоге")
            energy = exercise_energy(body.get("energy_category"), body.get("energy_unit"))
            state.hidden_exercises = [
                setting for setting in state.hidden_exercises or []
                if not (isinstance(setting, dict) and setting.get("scope") == "energy"
                        and setting.get("exercise_id") == exercise_id)
            ] + [{"scope": "energy", "exercise_id": exercise_id, **energy}]
            state.version += 1
            payload = {"ok": True, "version": state.version, **energy}
        elif action == "moveStrengthExercise":
            if request.method != "POST":
                raise HTTPException(405, "Требуется POST")
            from app.strength_completion import reconcile_pending_alert
            from app.strength_templates import move_session_exercise

            state = db.scalar(select(StrengthState).where(StrengthState.id == state.id)
                              .execution_options(populate_existing=True).with_for_update())
            if state is None:
                raise ValueError("STRENGTH_STATE_NOT_FOUND")
            if body.get("version") is None or int(body["version"]) != int(state.version or 0):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            source_id = str(body.get("source_session_id") or "")
            target_id = str(body.get("target_session_id") or "")
            exercise_id = str(body.get("exercise_id") or "")
            state.workouts, source = move_session_exercise(state.workouts or [], source_id, target_id, exercise_id,
                                                           can_coach=can_coach or bool(admin_username))
            reconcile_pending_alert(db, user.id, source_id, source)
            state.version += 1
            workout = strength_payload(db, state, user.id, int(body.get("workout_type") or 1))
            payload = {"ok": True, "workout": workout, "version": state.version}
        elif action == "saveSession":
            # A different account may have signed in since the editor loaded.
            if "expected_user_id" in body and body["expected_user_id"] != str(user.id):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            workout_type = int(body.get("workout_type") or 0)
            session = body.get("session") or {}
            actual_minutes = session.get("actual_duration_minutes")
            if session.get("duration_source") not in (None, "confirmed", "activity"):
                raise ValueError("INVALID_WORKOUT_TIMER")
            if "actual_duration_minutes" in session and actual_minutes is None:
                session["duration_source"] = None
            if actual_minutes is not None and (type(actual_minutes) is not int or not 1 <= actual_minutes <= 1440):
                raise ValueError("Укажите фактическое время от 1 до 1440 минут")
            state = db.scalar(
                select(StrengthState)
                .where(StrengthState.id == state.id)
                .execution_options(populate_existing=True)
                .with_for_update()
            )
            if state is None:
                raise ValueError("STRENGTH_STATE_NOT_FOUND")
            expected_version = body.get("version")
            if expected_version in (None, ""):
                raise ValueError("STRENGTH_STATE_VERSION_REQUIRED")
            if int(expected_version) != int(state.version or 0):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            workouts = list(state.workouts or [])
            requested_session_id = str(session.get("session_id") or "")
            from app.strength_completion import reconcile_pending_alert, record_client_completion

            if session.get("deleted") is True:
                if not requested_session_id:
                    raise ValueError("INVALID_SESSION")
                if not any(str(item.get("session_id")) == requested_session_id for item in workouts):
                    raise ValueError("STRENGTH_SESSION_NOT_FOUND")
                state.workouts = [
                    item for item in workouts
                    if str(item.get("session_id")) != requested_session_id
                ]
                state.version += 1
                reconcile_pending_alert(db, user.id, requested_session_id)
                payload = {"ok": True, "session": {"session_id": requested_session_id, "deleted": True}, "version": state.version}
            else:
                from app.strength_templates import (future_workout, queued_workout, queue_plans, store_queue_plans,
                                                    reconcile_exercise_queue, take_future_plans, workout_status, valid_exercise_row)
                if "exercises" in session and (not isinstance(session["exercises"], list) or any(
                    not valid_exercise_row(exercise) or not isinstance(exercise.get("note", ""), str)
                    for exercise in session["exercises"]
                )):
                    raise ValueError("INVALID_EXERCISE")

                all_numbers = [int(w.get("session_number") or 0) for w in workouts if isinstance(w, dict)]
                existing = next((w for w in workouts if requested_session_id and str(w.get("session_id")) == requested_session_id), None)
                session_id = requested_session_id or str(uuid.uuid4())
                number = int((existing or {}).get("session_number") or 0) or None
                start_from_queue = body.get("start_from_queue") is True
                exchange_future_plans = start_from_queue and (existing or {}).get("queued_plan") is not True
                date_value = session.get("date", (existing or {}).get("date")) or ""
                if start_from_queue:
                    if not existing or not future_workout(existing) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", str(date_value)):
                        raise ValueError("INVALID_SESSION")
                    datetime.strptime(date_value, "%Y-%m-%d")
                queue_start = bool(date_value and (
                    (existing and existing.get("queued_plan") is True and queued_workout(existing))
                    or (existing is None and session.get("queued_plan") is True and session.get("guided_opened_at") is not None)
                ) and future_workout({**session, "date": ""}))
                if queue_start:
                    prepared = session.get("exercises", (existing or {}).get("exercises", []))
                    if not can_coach:
                        previous_notes = {str(exercise["exercise_id"]): exercise.get("coach_note", "")
                                          for exercise in (existing or {}).get("exercises", [])}
                        prepared = [{**exercise, "coach_note": previous_notes.get(str(exercise["exercise_id"]), "")}
                                    for exercise in prepared]
                    if existing is None:
                        workouts.append({"session_id": session_id, "workout_type": workout_type, "queued_plan": True,
                                         "date": "", "source": "app", "exercises": [], "created_at": datetime.now(timezone.utc).isoformat()})
                    workouts, detached = reconcile_exercise_queue(
                        workouts, queue_plans(state.hidden_exercises or []), priority_id=session_id,
                        started_exercises=prepared, fill_preview=session.get("guided_opened_at") is not None
                    )
                    state.hidden_exercises = store_queue_plans(state.hidden_exercises or [], detached)
                    session["exercises"] = next(w["exercises"] for w in workouts if str(w["session_id"]) == session_id)
                if exchange_future_plans:
                    configured_types = state.workout_types or [{"workout_type": value} for value in (1, 2, 3)]
                    if not any(t["workout_type"] == workout_type and t.get("active") is not False for t in configured_types):
                        raise ValueError("INVALID_WORKOUT_TEMPLATES")
                    catalog = strength_payload(db, state, user.id, workout_type, catalog_only=True)["exercise_catalog"]
                    exercises, workouts = take_future_plans(workouts, existing, catalog, workout_type)
                    removed = existing.get("removed_exercise_ids", []) if existing.get("workout_type") == workout_type else []
                    session = {"date": date_value, "exercises": exercises, "removed_exercise_ids": removed}
                    number = None
                if body.get("restore_session_number") is True:
                    number = int(session.get("session_number") or 0)
                    occupied = any(int(w.get("session_number") or 0) == number and w is not existing for w in workouts)
                    if not requested_session_id or number < 1 or occupied:
                        raise ValueError("STRENGTH_STATE_CONFLICT")
                elif date_value and number is None:
                    number = max(all_numbers, default=0) + 1
                elif not date_value and "date" in session and "session_number" in session and session["session_number"] is None:
                    number = None
                now = datetime.now(timezone.utc).isoformat()
                source = (existing or {}).get("source") or "app"
                restore_token = session.pop("example_restore_token", None)
                if existing is None and body.get("restore_session_number") is True and isinstance(restore_token, str):
                    expected = strength_example_restore_token(user.id, session_id, number or 0)
                    if expected and re.fullmatch(r"[0-9a-f]{64}", restore_token) and hmac.compare_digest(expected, restore_token):
                        source = "model_example_at_owner_request"
                queued_plan = session.pop("queued_plan", False) is True
                session.pop("guided_original_date", None)
                item = {**(existing or {}), **session, "session_id": session_id, "workout_type": workout_type, "session_number": number, "updated_at": now, "created_at": (existing or {}).get("created_at") or now, "source": source}
                if existing is None and source == "app" and queued_plan:
                    item["queued_plan"] = True
                timer_start = item.get("timer_started_at")
                timer_end = item.get("timer_finished_at")
                guided_open = item.get("guided_opened_at")
                guided_last = item.get("guided_last_fact_at")
                guided_finish = item.get("guided_finished_at")
                latest_timer_time = int(datetime.now(timezone.utc).timestamp() * 1000) + 300_000
                if any(value is not None and (type(value) is not int or not 946_684_800_000 <= value <= latest_timer_time)
                       for value in (timer_start, timer_end, guided_open, guided_last, guided_finish)):
                    raise ValueError("INVALID_WORKOUT_TIMER")
                if timer_end is not None and (timer_start is None or timer_end < timer_start):
                    raise ValueError("INVALID_WORKOUT_TIMER")
                if guided_last is not None and (guided_open is None or guided_last < guided_open):
                    raise ValueError("INVALID_WORKOUT_TIMER")
                if guided_finish is not None and (
                    guided_open is None or guided_finish < (guided_last if guided_last is not None else guided_open)
                ):
                    raise ValueError("INVALID_WORKOUT_TIMER")
                if guided_open is not None and guided_open != (existing or {}).get("guided_opened_at"):
                    if not existing or existing.get("guided_opened_at") is None or existing.get("guided_original_date") is None:
                        item["guided_original_date"] = (existing or {}).get("date") or ""
                    try:
                        guided_zone = ZoneInfo(body.get("guided_timezone") or "Europe/Moscow")
                    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
                        raise ValueError("INVALID_WORKOUT_TIMEZONE") from exc
                    guided_today = datetime.now(guided_zone).date().isoformat()
                    old_date = (existing or {}).get("date") or ""
                    if existing and (existing.get("date_unknown") or existing.get("timer_started_at") is not None
                                     or existing.get("actual_duration_minutes") is not None or any(
                        row.get("completed") is True
                        or any(row.get(key) not in (None, "") for key in ("fact_weight", "fact_reps", "rpe"))
                        for exercise in existing.get("exercises", [])
                        for row in exercise.get("sets", [])
                    )):
                        raise ValueError("В этой тренировке уже есть фактические данные.")
                    overdue_plan = bool(
                        existing and existing.get("queued_plan") is True
                        and old_date and date_value and old_date < date_value
                        and existing.get("guided_finished_at") is None
                        and existing.get("timer_finished_at") is None
                    )
                    if not date_value or date_value < guided_today or (old_date and old_date != date_value and not overdue_plan):
                        raise ValueError("Выберите сегодня или более позднюю дату для новой тренировки.")
                previous_exercises = {
                    str(exercise.get("exercise_id")): exercise
                    for exercise in (existing or {}).get("exercises", [])
                } if not exchange_future_plans else {}
                for exercise in item.get("exercises", []):
                    previous_exercise = previous_exercises.get(str(exercise.get("exercise_id")), {})
                    previous_sets = {
                        str(row.get("set_number", index)): row
                        for index, row in enumerate(previous_exercise.get("sets", []), 1)
                    }
                    for index, row in enumerate(exercise.get("sets", []), 1):
                        if "role" not in row:
                            # An older client must not erase a manually marked warm-up.
                            previous_set = previous_sets.get(str(row.get("set_number", index)), {})
                            if "role" in previous_set:
                                row["role"] = previous_set["role"]
                        if "role" in row and row["role"] not in ("warmup", "work"):
                            raise ValueError("INVALID_SET_ROLE")
                    evidence = exercise.get("progression_evidence")
                    if not exchange_future_plans and (
                        not can_coach or not isinstance(evidence, str)
                        or (evidence and not re.fullmatch(r"facts-v1:[0-9a-f]{1,8}", evidence))
                    ):
                        exercise.pop("progression_evidence", None)
                        if "progression_evidence" in previous_exercise:
                            exercise["progression_evidence"] = previous_exercise["progression_evidence"]
                    if "plan_cleared" not in exercise and "plan_cleared" in previous_exercise:
                        exercise["plan_cleared"] = previous_exercise["plan_cleared"]
                    if not can_coach and not exchange_future_plans and not queue_start:
                        exercise["coach_note"] = previous_exercise.get("coach_note", "")
                    elif "coach_note" in exercise:
                        if not isinstance(exercise["coach_note"], str) or len(exercise["coach_note"]) > 20000:
                            raise ValueError("INVALID_COACH_NOTE")
                    else:
                        previous = previous_exercises.get(str(exercise.get("exercise_id")), {})
                        if "coach_note" in previous:
                            exercise["coach_note"] = previous["coach_note"]
                if "removed_exercise_ids" in item:
                    removed = item["removed_exercise_ids"]
                    if (not isinstance(removed, list) or len(removed) > 250
                            or any(not isinstance(code, str) or not code or len(code) > 250 for code in removed)):
                        raise ValueError("INVALID_REMOVED_EXERCISES")
                    present = {str(exercise.get("exercise_id")) for exercise in item.get("exercises", [])}
                    item["removed_exercise_ids"] = [code for code in dict.fromkeys(removed) if code not in present]
                item["status"] = workout_status(item.get("exercises", []))
                workouts = [w for w in workouts if str(w.get("session_id")) != session_id]
                workouts.append(item)
                queue_created = existing is None and queued_workout(item)
                queue_returned = bool(existing and existing.get("date") and queued_workout(item)
                                      and existing.get("guided_opened_at") is not None)
                if queue_created or queue_returned:
                    workouts, detached = reconcile_exercise_queue(
                        workouts, queue_plans(state.hidden_exercises or []),
                        exercise_ids=[str(exercise["exercise_id"]) for exercise in item.get("exercises", [])],
                        returned_id=session_id if queue_returned else None,
                    )
                    state.hidden_exercises = store_queue_plans(state.hidden_exercises or [], detached)
                    item = next(w for w in workouts if str(w["session_id"]) == session_id)
                state.workouts = workouts
                state.version += 1
                reconcile_pending_alert(db, user.id, session_id, item,
                                        date_changed=bool(existing and existing.get("date") != item.get("date")))
                if (request.method == "POST" and not admin_username and not can_coach
                        and not request.headers.get(ACCOUNT_VIEW_HEADER)
                        and request.headers.get("sec-fetch-site") != "cross-site"
                        and body.get("restore_session_number") is not True):
                    record_client_completion(db, user, state, existing, item)
                payload = {"ok": True, "session": item, "version": state.version}
                if start_from_queue or queue_start or queue_created or queue_returned:
                    payload["workout"] = strength_payload(db, state, user.id, workout_type)
        elif action == "saveExerciseSettings":
            workout_type = int(body.get("workout_type") or 0)
            state = db.scalar(
                select(StrengthState)
                .where(StrengthState.id == state.id)
                .execution_options(populate_existing=True)
                .with_for_update()
            )
            if state is None:
                raise ValueError("STRENGTH_STATE_NOT_FOUND")
            expected_version = body.get("version")
            if expected_version in (None, ""):
                raise ValueError("STRENGTH_STATE_VERSION_REQUIRED")
            if int(expected_version) != int(state.version or 0):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            settings = [item for item in (state.hidden_exercises or [])
                        if item.get("scope") in {"catalog", "energy", "future_exercise_plans"} or int(item.get("workout_type", 0)) != workout_type]
            settings.extend({**item, "workout_type": workout_type} for item in (body.get("exercises") or [])
                            if item.get("scope") not in {"catalog", "energy", "future_exercise_plans"})
            state.hidden_exercises = settings
            state.version += 1
            payload = {"ok": True, "version": state.version}
        elif action == "saveWorkoutTypes":
            from app.strength_templates import normalize_templates, template_exercise_settings

            state = db.scalar(select(StrengthState).where(StrengthState.id == state.id)
                              .execution_options(populate_existing=True).with_for_update())
            if state is None:
                raise ValueError("STRENGTH_STATE_NOT_FOUND")
            expected_version = body.get("version")
            if expected_version in (None, ""):
                raise ValueError("STRENGTH_STATE_VERSION_REQUIRED")
            if int(expected_version) != int(state.version or 0):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            previous = state.workout_types or empty_strength_state(user.id).workout_types
            if "template_exercises" in body:
                previous_membership = {
                    int(t["workout_type"]): [e["exercise_id"] for e in strength_payload(
                        db, state, user.id, int(t["workout_type"]), catalog_only=True
                    )["exercise_catalog"] if e["active"] and e.get("catalog_active") is not False]
                    for t in previous if t.get("active") is not False
                }
            state.workout_types = normalize_templates(body.get("workout_types"), previous, state.workouts or [],
                                                     body.get("restore_workout_types"))
            if "template_exercises" in body:
                state.hidden_exercises = template_exercise_settings(
                    body["template_exercises"], state.workout_types,
                    strength_account_catalog(db, state), state.hidden_exercises or [],
                )
            state.version += 1
            payload = {"ok": True, "version": state.version, "workout_types": state.workout_types}
        elif action == "saveExerciseCatalog":
            workout_type = int(body.get("workout_type") or 0)
            templates = state.workout_types or empty_strength_state(user.id).workout_types
            if workout_type not in {int(item["workout_type"]) for item in templates if item.get("active") is not False}:
                raise ValueError("INVALID_WORKOUT_TEMPLATE")
            state = db.scalar(
                select(StrengthState)
                .where(StrengthState.id == state.id)
                .execution_options(populate_existing=True)
                .with_for_update()
            )
            if state is None:
                raise ValueError("STRENGTH_STATE_NOT_FOUND")
            expected_version = body.get("version")
            if expected_version in (None, ""):
                raise ValueError("STRENGTH_STATE_VERSION_REQUIRED")
            if int(expected_version) != int(state.version or 0):
                raise ValueError("STRENGTH_STATE_CONFLICT")
            previous_membership = {workout_type: [e["exercise_id"] for e in strength_payload(
                db, state, user.id, workout_type, catalog_only=True
            )["exercise_catalog"] if e["active"] and e.get("catalog_active") is not False]}
            incoming = body.get("exercises") or []
            if not isinstance(incoming, list) or len(incoming) > 250:
                raise ValueError("INVALID_EXERCISE_CATALOG")
            base_by_id = {item["code"]: item for item in BASE_STRENGTH_EXERCISES}
            existing_by_id = {
                item["exercise_id"]: item for item in strength_account_catalog(db, state)
            }
            normalized: list[dict[str, Any]] = []
            custom_catalog: list[dict[str, Any]] = []
            renamed_custom: dict[str, str] = {}
            seen_ids: set[str] = set()
            for index, item in enumerate(incoming, 1):
                if not isinstance(item, dict):
                    raise ValueError("INVALID_EXERCISE")
                exercise_id = str(item.get("exercise_id") or "").strip()
                exercise_name = str(item.get("exercise_name") or "").strip()
                source = str(item.get("source") or "")
                if (
                    not exercise_id
                    or len(exercise_id) > 80
                    or exercise_id in seen_ids
                    or len(exercise_name) > 120
                ):
                    raise ValueError("INVALID_EXERCISE")
                seen_ids.add(exercise_id)
                if exercise_id in base_by_id:
                    exercise_name = base_by_id[exercise_id]["name"]
                    source = "base"
                elif exercise_id in existing_by_id and existing_by_id[exercise_id]["source"] != "custom":
                    exercise_name = existing_by_id[exercise_id]["exercise_name"]
                    source = existing_by_id[exercise_id]["source"]
                elif source == "custom":
                    if not exercise_id.startswith("custom-") or not exercise_name:
                        raise ValueError("INVALID_CUSTOM_EXERCISE")
                    previous = existing_by_id.get(exercise_id, {})
                    category = item.get("energy_category") or previous.get("energy_category")
                    unit = item.get("energy_unit") or previous.get("energy_unit")
                    energy = exercise_energy(category, unit) if category or unit or not previous else {}
                    custom_catalog.append({
                        "scope": "catalog",
                        "exercise_id": exercise_id,
                        "exercise_name": exercise_name,
                        "catalog_active": item.get("catalog_active") is not False,
                        "source": "custom",
                        **energy,
                    })
                    renamed_custom[exercise_id] = exercise_name
                normalized.append({
                    "exercise_id": exercise_id,
                    "exercise_name": exercise_name,
                    "active": item.get("active") is True,
                    "sort_order": int(item.get("sort_order") or index),
                    "source": source or "history",
                })
            preserved = [
                item for item in (state.hidden_exercises or [])
                if isinstance(item, dict)
                and item.get("scope") != "catalog"
                and int(item.get("workout_type", 0)) != workout_type
            ]
            template_settings = [
                {
                    "exercise_id": item["exercise_id"],
                    "workout_type": workout_type,
                    "active": item["active"],
                    "sort_order": item["sort_order"],
                }
                for item in normalized
            ]
            state.hidden_exercises = preserved + custom_catalog + template_settings
            if renamed_custom:
                next_workouts = []
                for workout in state.workouts or []:
                    copied = dict(workout)
                    copied_exercises = []
                    for exercise in copied.get("exercises", []):
                        copied_exercise = dict(exercise)
                        exercise_id = str(copied_exercise.get("exercise_id") or "")
                        if exercise_id in renamed_custom:
                            copied_exercise["exercise_name"] = renamed_custom[exercise_id]
                        copied_exercises.append(copied_exercise)
                    copied["exercises"] = copied_exercises
                    next_workouts.append(copied)
                state.workouts = next_workouts
            state.version += 1
            payload = {"ok": True, "version": state.version}
        elif action == "getStats":
            exercise_id = str(body.get("exercise_id") or "")
            history = []
            for workout in sorted(state.workouts or [], key=lambda w: int(w.get("session_number") or 0)):
                if not workout.get("date"):
                    continue
                exercise = next((x for x in workout.get("exercises", []) if str(x.get("exercise_id")) == exercise_id), None)
                candidates = []
                for set_item in (exercise or {}).get("sets", [])[1:]:
                    try:
                        weight, reps, rpe = float(set_item["fact_weight"]), float(set_item["fact_reps"]), float(set_item["rpe"])
                        estimate = weight * (1 + (reps + max(0, 10 - rpe)) / 30) / (1 + 8 / 30)
                        candidates.append((weight, estimate, set_item))
                    except (KeyError, TypeError, ValueError):
                        pass
                if candidates:
                    best = sorted(candidates, key=lambda item: (item[0], item[1]), reverse=True)[0]
                    history.append({"session_id": workout.get("session_id"), "session_number": workout.get("session_number"), "date": workout.get("date"), "estimated_8rm": round(best[1], 2), "source_set": best[2].get("set_number"), "source_weight": best[0], "source_reps": best[2].get("fact_reps"), "source_rpe": best[2].get("rpe")})
            payload = {"ok": True, "user": user_payload, "stats": history}
        else:
            payload = error("Unknown action: " + action)
        if action in {"saveWorkoutTypes", "saveExerciseCatalog"} and "workout_exercise_additions" in body:
            from app.strength_templates import add_workout_exercises

            state.workouts = add_workout_exercises(
                state.workouts or [], body["workout_exercise_additions"], strength_account_catalog(db, state)
            )
        if (action == "saveWorkoutTypes" and "template_exercises" in body) or action == "saveExerciseCatalog":
            from app.strength_templates import reconcile_exercise_queue, queue_plans, store_queue_plans
            if action == "saveWorkoutTypes":
                membership = {int(row["workout_type"]): list(row["exercise_ids"]) for row in body["template_exercises"]}
                for type_id in previous_membership:
                    membership.setdefault(type_id, [])
            else:
                membership = {workout_type: [row["exercise_id"] for row in sorted(normalized, key=lambda row: row["sort_order"])
                                             if row["active"]]}
            if previous_membership != membership:
                state.workouts, detached = reconcile_exercise_queue(
                    state.workouts or [], queue_plans(state.hidden_exercises or []),
                    before=previous_membership, after=membership, catalogue=strength_account_catalog(db, state)
                )
                state.hidden_exercises = store_queue_plans(state.hidden_exercises or [], detached)
            selected_type = next((kind for kind in membership if membership[kind]), 1)
            payload["workout"] = strength_payload(db, state, user.id, selected_type)
        if admin_username and action in {"saveSession", "moveStrengthExercise", "saveExerciseSettings", "saveExerciseCatalog", "saveExerciseEnergy", "saveWorkoutTypes"} and payload.get("ok"):
            db.add(AdminAppEdit(
                admin_username=admin_username,
                target_user_id=user.id,
                app_code="strength",
                action=action,
                details={"version_after": state.version},
            ))
        if (not admin_username and not request.headers.get(ACCOUNT_VIEW_HEADER)
                and request.headers.get("sec-fetch-site") != "cross-site" and action == "saveSession" and payload.get("ok")):
            record_application_open(db, user.id, "strength")
        db.commit()
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})
    except (AppAccessError, ValueError, TypeError, json.JSONDecodeError) as exc:
        db.rollback()
        return JSONResponse(error(str(exc)))


@router.get("/api/apps/strength/energy-rules")
def strength_energy_rules(request: Request, db: Session = Depends(get_db)) -> JSONResponse:
    require_product_asset(request, db, "strength")
    return JSONResponse(rules_payload(active_rules(db)), headers={"Cache-Control": "no-store"})


@router.put("/admin/api/apps/strength/energy-rules")
def update_strength_energy_rules(
    body: PublishEnergyRules, owner: str = Depends(require_application_manager), db: Session = Depends(get_db),
) -> JSONResponse:
    return JSONResponse(rules_payload(publish_rules(db, body, owner)), headers={"Cache-Control": "no-store"})


@router.post("/admin/api/apps/strength/energy-rules/restore/{version}")
def restore_strength_energy_rules(
    version: int, body: RestoreEnergyRules, owner: str = Depends(require_application_manager), db: Session = Depends(get_db),
) -> JSONResponse:
    return JSONResponse(rules_payload(restore_rules(db, version, body.expected_version, owner)), headers={"Cache-Control": "no-store"})


@router.get("/api/apps/metabolism")
def metabolism_get(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        user = require_metabolism_user(db, require_native_user(request, db))
        state = db.scalar(select(MetabolismState).where(MetabolismState.user_id == user.id))
        if not state:
            state = MetabolismState(user_id=user.id, variants={}, source="app")
            db.add(state)
            db.commit()
            db.refresh(state)
        return {"ok": True, "email": primary_email(db, user.id), "name": user.display_name, "personParameters": person_parameters(db, user.id), "variants": state.variants, "activeVariant": state.active_variant, "version": state.version}
    except AppAccessError as exc:
        return error(str(exc))


@router.put("/api/apps/metabolism")
async def metabolism_put(request: Request, db: Session = Depends(get_db)) -> JSONResponse:
    try:
        body = await request.json()
        user = require_metabolism_user(db, require_native_user(request, db))
        state = db.scalar(select(MetabolismState).where(MetabolismState.user_id == user.id))
        if not state:
            state = MetabolismState(user_id=user.id, variants={}, source="app")
            db.add(state)
            db.flush()
        apply_metabolism_update(state, body)
        from app.account_auth_routes import ACCOUNT_VIEW_HEADER
        if not request.headers.get(ACCOUNT_VIEW_HEADER):
            record_application_open(db, user.id, "metabolism")
        db.commit()
        return JSONResponse({"ok": True, "version": state.version})
    except (AppAccessError, ValueError, TypeError) as exc:
        db.rollback()
        return JSONResponse(error(str(exc)), status_code=400)


def apply_metabolism_update(state: MetabolismState, body: dict[str, Any]) -> None:
    expected = body.get("version")
    if expected is not None and int(expected) != state.version:
        raise HTTPException(status_code=409, detail="STATE_VERSION_CONFLICT")
    variants = body.get("variants")
    active = int(body.get("activeVariant") or 1)
    if not isinstance(variants, dict) or active not in (1, 2, 3):
        raise ValueError("INVALID_STATE")
    if any(key not in {"1", "2", "3"} or not isinstance(value, dict) for key, value in variants.items()):
        raise ValueError("INVALID_STATE")
    # The archived two-variant UI must not discard the third variant or V2 metadata.
    updates = {}
    for key, value in variants.items():
        for field in ("goal", "basal_adjustment"):
            number = value.get(field)
            if number is not None and number != "":
                try:
                    valid_number = type(number) in (int, float) and math.isfinite(number)
                except OverflowError:
                    valid_number = False
                if not valid_number or (field == "goal" and number < 0):
                    raise ValueError("INVALID_METABOLISM_PARAMETER")
        position = value.get("_position")
        if position is not None and (type(position) is not int or position not in (0, 1, 2)):
            raise ValueError("INVALID_VARIANT_POSITION")
        merged = {**(state.variants or {}).get(key, {}), **value}
        if "deficit" in value and "_unit" not in value:
            merged.update(_unit="kcal", _percent=0)
        updates[key] = merged
    state.variants = {
        **(state.variants or {}),
        **updates,
    }
    state.active_variant = active
    state.version += 1


@router.get("/admin/api/apps/metabolism/users/{user_id}/runtime")
def admin_metabolism_get(
    user_id: uuid.UUID,
    request: Request,
    preview_empty: bool = False,
    credentials: HTTPBasicCredentials | None = Depends(security),
    _: str = Depends(require_application_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = managed_user(db, user_id)
    if preview_empty:
        require_admin(request, credentials)
    identity = client_identity(db, user, include_telegram=True)
    parameters = {
        "personParameters": person_parameters(db, user_id), "name": user.display_name,
        "email": identity["email"], "telegram_username": identity["telegram_username"],
    }
    state = db.scalar(select(MetabolismState).where(MetabolismState.user_id == user_id))
    if state is None and not preview_empty:
        raise HTTPException(status_code=404, detail="application state not found")
    payload = {
        "ok": True,
        "variants": state.variants if state else {},
        "activeVariant": state.active_variant if state else 1,
        "version": state.version if state else None,
        **parameters,
    }
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


@router.put("/admin/api/apps/metabolism/users/{user_id}/runtime")
async def admin_metabolism_put(
    user_id: uuid.UUID,
    request: Request,
    admin_username: str = Depends(require_application_manager),
    db: Session = Depends(get_db),
) -> JSONResponse:
    managed_user(db, user_id)
    state = db.scalar(select(MetabolismState).where(MetabolismState.user_id == user_id))
    if state is None:
        raise HTTPException(status_code=404, detail="application state not found")
    body = await request.json()
    version_before = state.version
    try:
        apply_metabolism_update(state, body)
        db.add(AdminAppEdit(
            admin_username=admin_username,
            target_user_id=user_id,
            app_code="metabolism",
            action="save_state",
            details={
                "changed_fields": ["variants", "active_variant"],
                "version_before": version_before,
                "version_after": state.version,
            },
        ))
        db.commit()
        return JSONResponse({"ok": True, "version": state.version})
    except HTTPException:
        db.rollback()
        raise
    except (ValueError, TypeError) as exc:
        db.rollback()
        return JSONResponse(error(str(exc)), status_code=400)


@router.get("/api/apps/manager/context")
def app_manager_context(request: Request, app_user: str = "", db: Session = Depends(get_db)) -> dict:
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER

    if request.headers.get(ACCOUNT_VIEW_HEADER):
        return JSONResponse({"ok": True, "can_manage": False}, headers={"Cache-Control": "no-store"})
    manager = application_manager(request, db)
    if not manager:
        return JSONResponse({"ok": True, "can_manage": False}, headers={"Cache-Control": "no-store"})
    actor = native_session_user(request, db)
    return JSONResponse({"ok": True, "can_manage": True,
            "dashboard_url": "/admin/client-diary",
            "actor": client_identity(db, actor, include_telegram=True) if actor else None,
            "selected": client_identity(db, managed_user(db, app_user), include_telegram=True) if app_user else None}, headers={"Cache-Control": "no-store"})


ClientPickerApp = Literal["account", "strength", "dqs", "metabolism", "recipes", "dashboard"]


ClientFavoriteScope = ClientPickerApp | Literal["global"]


class ClientFavoritesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_code: ClientFavoriteScope
    user_id: uuid.UUID | None = None
    favorite: bool | None = None
    import_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)


@router.get("/api/apps/manager/favorites")
def manager_favorites(request: Request, app_code: ClientFavoriteScope = "strength",
                      _: str = Depends(require_application_manager), db: Session = Depends(get_db)) -> JSONResponse:
    return JSONResponse(client_favorites(db, favorites_owner(db, request), app_code), headers={"Cache-Control": "no-store"})


@router.post("/api/apps/manager/favorites")
def save_manager_favorites(body: ClientFavoritesIn, request: Request,
                           manager: str = Depends(require_application_manager), db: Session = Depends(get_db)) -> JSONResponse:
    result = change_client_favorites(db, favorites_owner(db, request), body.app_code, manager,
                                     user_id=body.user_id, favorite=body.favorite, import_ids=body.import_ids)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.get("/admin/api/apps/client-favorites")
def admin_favorites(request: Request, app_code: ClientFavoriteScope = "strength",
                    _: str = Depends(require_admin), db: Session = Depends(get_db)) -> JSONResponse:
    return JSONResponse(client_favorites(db, favorites_owner(db, request), app_code), headers={"Cache-Control": "no-store"})


@router.post("/admin/api/apps/client-favorites")
def save_admin_favorites(body: ClientFavoritesIn, request: Request,
                         manager: str = Depends(require_admin), db: Session = Depends(get_db)) -> JSONResponse:
    result = change_client_favorites(db, favorites_owner(db, request), body.app_code, manager,
                                     user_id=body.user_id, favorite=body.favorite, import_ids=body.import_ids)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.get("/api/apps/manager/users")
def app_manager_users(q: str = Query(default="", max_length=255), offset: int = Query(default=0, ge=0),
                      app_code: Literal["account", "strength", "dqs", "metabolism", "recipes"] = "account",
                      scope: Literal["all", "used", "active"] = "all",
                      favorite_ids: list[uuid.UUID] = Query(default=[], max_length=100),
                      _: str = Depends(require_application_manager), db: Session = Depends(get_db)) -> dict:
    return JSONResponse(client_directory(db, q, offset, app_code=app_code, scope=scope, favorite_ids=favorite_ids), headers={"Cache-Control": "no-store"})


@router.get("/admin/api/apps/client-directory")
def admin_client_directory(
    app_code: Literal["strength", "dqs", "metabolism", "dashboard"],
    q: str = Query(default="", max_length=255),
    offset: int = Query(default=0, ge=0),
    scope: Literal["all", "used", "active"] = "active",
    favorite_ids: list[uuid.UUID] = Query(default=[], max_length=100),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return JSONResponse(client_directory(db, q, offset, app_code=app_code, scope=scope, favorite_ids=favorite_ids,
        include_without_email=True), headers={"Cache-Control": "no-store"})


class ApplicationActivityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_code: Literal["account", "strength", "dqs", "metabolism", "recipes"]


@router.post("/api/apps/activity")
def record_app_activity(body: ApplicationActivityIn, request: Request, db: Session = Depends(get_db)) -> dict:
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER
    origin = request.headers.get("origin")
    if origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.url.scheme, request.url.netloc):
        raise HTTPException(403, "Недопустимый источник запроса")
    user = require_native_user(request, db)
    source = urlsplit(request.headers.get("referer", ""))
    managed = request.headers.get(ACCOUNT_VIEW_HEADER) or any(key in dict(parse_qsl(source.query)) for key in ("app_user", "account_user"))
    if managed:
        return {"ok": True, "recorded": False}
    if body.app_code in {"dqs", "strength", "metabolism"} and not application_access_state(db, user.id, body.app_code)["start_open"]:
        return {"ok": True, "recorded": False}
    if body.app_code == "recipes":
        from app.course_access_service import active_resource_codes
        if recipes_under_maintenance(user.id) or "recipes" not in active_resource_codes(db, user.id):
            return {"ok": True, "recorded": False}
    record_application_open(db, user.id, body.app_code)
    db.commit()
    return {"ok": True, "recorded": True}


@router.get("/admin/api/apps/users")
def admin_app_users(
    app_code: str = Query(pattern="^(dqs|strength|metabolism)$"),
    with_records: bool = False,
    q: str = Query(default="", max_length=255),
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    model = APP_STATE_MODELS[app_code]
    states = db.scalars(select(model).order_by(model.updated_at.desc())).all()
    state_by_user = {item.user_id: item for item in states}
    now = datetime.now(timezone.utc)
    access_user_ids = set(
        db.scalars(
            select(UserAccess.user_id)
            .join(Resource, Resource.id == UserAccess.resource_id)
            .join(User, User.id == UserAccess.user_id)
            .where(
                Resource.code.in_(app_resource_codes(app_code)),
                Resource.status == "active",
                User.status == "active",
                User.merged_into_user_id.is_(None),
                UserAccess.revoked_at.is_(None),
                UserAccess.paused_at.is_(None),
                (UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now)),
            )
        ).all()
    )
    if with_records:
        state_by_user = {
            user_id: state
            for user_id, state in state_by_user.items()
            if admin_state_has_records(app_code, state)
        }
        access_user_ids = set()
    user_ids = set(state_by_user) | access_user_ids
    normalized_query = q.strip()
    matching_user_ids: set[uuid.UUID] = set()
    if normalized_query:
        matching_user_ids = set(db.scalars(
            select(User.id)
            .outerjoin(UserEmail, UserEmail.user_id == User.id)
            .where(
                User.status == "active",
                User.merged_into_user_id.is_(None),
                or_(
                    User.display_name.ilike(f"%{normalized_query}%"),
                    UserEmail.email_normalized.ilike(f"%{normalized_query.casefold()}%"),
                ),
            )
            .distinct()
        ).all())
        user_ids.update(matching_user_ids)
    users = {
        item.id: item
        for item in db.scalars(
            select(User)
            .where(User.id.in_(user_ids), User.merged_into_user_id.is_(None))
            .order_by(User.display_name, User.created_at)
        ).all()
    } if user_ids else {}
    rows = [
        {
            "user_id": str(user_id),
            "display_name": users[user_id].display_name,
            "email": primary_email(db, user_id),
            "has_access": user_id in access_user_ids,
            "has_state": user_id in state_by_user,
            "version": state_by_user[user_id].version if user_id in state_by_user else None,
            "updated_at": utc_iso(state_by_user[user_id].updated_at) if user_id in state_by_user else "",
            "summary": admin_state_summary(app_code, state_by_user[user_id]) if user_id in state_by_user else {},
        }
        for user_id in users
    ]
    if normalized_query:
        rows = [
            row
            for row in rows
            if uuid.UUID(row["user_id"]) in matching_user_ids
        ]
    rows.sort(
        key=lambda row: (
            not row["has_state"],
            not row["has_access"],
            str(row["display_name"] or row["email"] or "").casefold(),
        )
    )
    return {
        "ok": True,
        "users": rows,
    }


def admin_state_has_records(app_code: str, state: Any) -> bool:
    if app_code == "dqs":
        return any(value not in (None, "", {}) for value in (state.days or {}).values())
    if app_code == "strength":
        return any(isinstance(item, dict) for item in (state.workouts or []))
    return any(value not in (None, "", {}) for value in (state.variants or {}).values())


def admin_state_summary(app_code: str, state: Any) -> dict[str, Any]:
    if app_code == "dqs":
        days = state.days if isinstance(state.days, dict) else {}
        return {
            "start_date": state.start_date,
            "filled_days": sum(value not in (None, "", {}) for value in days.values()),
            "total_days": 30,
        }
    if app_code == "strength":
        workouts = state.workouts if isinstance(state.workouts, list) else []
        dates = [str(item.get("date")) for item in workouts if isinstance(item, dict) and item.get("date")]
        return {
            "sessions": len(workouts),
            "filled_sessions": sum(isinstance(item, dict) and item.get("status") == "filled" for item in workouts),
            "last_date": max(dates, default=None),
            "hidden_exercises": len(state.hidden_exercises if isinstance(state.hidden_exercises, list) else []),
        }
    variants = state.variants if isinstance(state.variants, dict) else {}
    return {
        "saved_variants": sum(value not in (None, "", {}) for value in variants.values()),
        "active_variant": state.active_variant,
        "formula_version": state.formula_version,
    }


def active_resource_codes(db: Session, user_id: uuid.UUID) -> set[str]:
    now = datetime.now(timezone.utc)
    return set(
        db.scalars(
            select(Resource.code)
            .join(UserAccess, UserAccess.resource_id == Resource.id)
            .where(
                UserAccess.user_id == user_id,
                Resource.status == "active",
                UserAccess.revoked_at.is_(None),
                UserAccess.paused_at.is_(None),
                (UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now)),
            )
        ).all()
    )


@router.get("/admin/api/users/{user_id}/modules")
def admin_user_modules(
    user_id: uuid.UUID,
    _: str = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    access_codes = active_resource_codes(db, user_id)
    result: dict[str, Any] = {}
    for code, model in {"dqs": DqsState, "strength": StrengthState, "metabolism": MetabolismState}.items():
        state = db.scalar(select(model).where(model.user_id == user_id))
        access_state = application_access_state(db, user_id, code)
        result[code] = {
            "exists": state is not None,
            "has_access": access_state["entitled"],
            "has_direct_access": code in access_codes,
            "entitled": access_state["entitled"],
            "start_open": access_state["start_open"],
            "manual_start_open": access_state["manual_start_open"],
            "updated_at": utc_iso(state.updated_at) if state else "",
            "version": state.version if state else None,
            "summary": admin_state_summary(code, state) if state else {},
        }
    telegram = db.scalar(
        select(MessengerAccount).where(
            MessengerAccount.user_id == user_id,
            MessengerAccount.platform == "telegram",
        ).limit(1)
    )
    result["telegram"] = {
        "exists": telegram is not None,
        "username": telegram.username if telegram else None,
        "last_seen_at": utc_iso(telegram.last_seen_at) if telegram else "",
    }
    return {"ok": True, "user_id": str(user_id), "modules": result}


@router.get("/admin/api/apps/{app_code}/users/{user_id}")
def admin_app_user(
    app_code: str,
    user_id: uuid.UUID,
    _: str = Depends(require_application_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    model = APP_STATE_MODELS.get(app_code)
    if model is None:
        raise HTTPException(status_code=404, detail="app not found")
    user = db.get(User, user_id)
    state = db.scalar(select(model).where(model.user_id == user_id))
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    has_access = bool(
        active_resource_codes(db, user_id).intersection(app_resource_codes(app_code))
    )
    identity = client_identity(db, user, include_telegram=True)
    return {
        "ok": True,
        "app_code": app_code,
        "user": {
            "id": str(user.id),
            "display_name": user.display_name,
            "email": identity["email"],
            "telegram_username": identity["telegram_username"],
        },
        "has_access": has_access,
        "has_state": state is not None,
        "state": {
            "version": state.version,
            "updated_at": utc_iso(state.updated_at),
            "source": state.source,
            "summary": admin_state_summary(app_code, state),
            "data": admin_state_data(app_code, state),
        } if state else None,
    }


def admin_state_data(app_code: str, state: Any) -> dict[str, Any]:
    if app_code == "dqs":
        return {"start_date": state.start_date, "days": state.days}
    if app_code == "strength":
        return {
            "workout_types": state.workout_types,
            "hidden_exercises": state.hidden_exercises,
            "workouts": state.workouts,
        }
    return {
        "variants": state.variants,
        "active_variant": state.active_variant,
        "formula_version": state.formula_version,
    }


@router.post("/admin/api/apps/{app_code}/users/{user_id}/open")
def admin_open_app_user(
    app_code: str,
    user_id: uuid.UUID,
    admin_username: str = Depends(require_application_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    model = APP_STATE_MODELS.get(app_code)
    if model is None:
        raise HTTPException(status_code=404, detail="app not found")
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=404, detail="user not found")
    # A coach can prepare strength plans before granting the client access.
    if app_code != "strength" and not active_resource_codes(db, user_id).intersection(app_resource_codes(app_code)):
        raise HTTPException(status_code=403, detail="user has no active access")
    state = db.scalar(select(model).where(model.user_id == user_id))
    created = state is None
    if created:
        state = empty_app_state(app_code, user_id)
        db.add(state)
        db.flush()
        db.add(
            AdminAppEdit(
                admin_username=admin_username,
                target_user_id=user_id,
                app_code=app_code,
                action="open_empty_state",
                details={"created": True, "version": state.version},
            )
        )
        db.commit()
        db.refresh(state)
    return {
        "ok": True,
        "created": created,
        "app_code": app_code,
        "user_id": str(user_id),
        "version": state.version,
    }
