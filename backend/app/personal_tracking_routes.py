from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.blog_reader_context import recognize_reader
from app.database import get_db
from app.intensive_web_access import access_token_row, issue_checkout_source_context
from app.models import AttributionEvent
from app.browser_journey_service import attach_personal_browser


router = APIRouter()


def _https_target(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc:
        raise HTTPException(status_code=503, detail="personal link target is not configured")
    return value


def _resolve_token(db: Session, token: str):
    row = access_token_row(db, token)
    if row is None:
        raise HTTPException(status_code=404, detail="personal link not found")
    return row


def _record(
    db: Session,
    request: Request,
    token_row,
    *,
    event_type: str,
    destination: str,
) -> None:
    query = request.query_params
    db.add(
        AttributionEvent(
            user_id=token_row.user_id,
            event_type=event_type,
            source_raw=token_row.platform,
            utm_source=query.get("utm_source"),
            utm_medium=query.get("utm_medium"),
            utm_campaign=query.get("utm_campaign"),
            utm_content=query.get("utm_content"),
            utm_term=query.get("utm_term"),
            ref_code=query.get("yclid") or query.get("alias"),
            landing_url=destination,
            occurred_at=datetime.now(timezone.utc),
        )
    )


def _redirect(target: str) -> RedirectResponse:
    response = RedirectResponse(target, status_code=307)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _with_source_context(target: str, source_context: str) -> str:
    """Carry a short-lived attribution-only context to the checkout surface.

    The context cannot establish a logged-in session. The checkout endpoint
    validates it again and refuses to use it as identity.
    """
    parts = urlsplit(target)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "source_context"
    ]
    query.append(("source_context", source_context))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def bind_homepage_visit(
    db: Session, request: Request, settings: Settings, html: str
) -> HTMLResponse:
    token = request.query_params["i"]
    row = access_token_row(db, token)
    headers = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}
    if row is None:
        return HTMLResponse(html, headers=headers)
    context = issue_checkout_source_context(settings.app_auth_secret, row)
    # Pass only the signed checkout context to the page, never the reader token.
    script = (
        '<script>window.EdabalansCheckoutSourceContext="' + context + '";'
        'const personalHomepageUrl = new URL(location.href);'
        'personalHomepageUrl.searchParams.delete("i");'
        'history.replaceState(history.state, "", personalHomepageUrl.href);</script>'
    )
    response = HTMLResponse(html.replace("</head>", script + "</head>", 1), headers=headers)
    _record(db, request, row, event_type="personal_masterclass_link_open", destination="masterclass_site")
    db.commit()
    attach_personal_browser(db, request, response, settings.app_auth_secret, token)
    recognize_reader(db, request, response, settings.app_auth_secret, token)
    return response


@router.get("/m/{token}", include_in_schema=False)
def personal_masterclass_link(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    token_row = _resolve_token(db, token)
    target = _with_source_context(
        _https_target(settings.personal_masterclass_target_url),
        issue_checkout_source_context(settings.app_auth_secret, token_row),
    )
    _record(
        db,
        request,
        token_row,
        event_type="personal_masterclass_link_open",
        destination="masterclass_site",
    )
    db.commit()
    response = _redirect(target)
    attach_personal_browser(db, request, response, settings.app_auth_secret, token)
    recognize_reader(db, request, response, settings.app_auth_secret, token)
    return response


@router.get("/p/{post_number}/{token}", include_in_schema=False)
def personal_channel_post_link(
    post_number: int,
    token: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if post_number < 1 or post_number > 9_999_999:
        raise HTTPException(status_code=404, detail="channel post not found")
    token_row = _resolve_token(db, token)
    if token_row.platform != "telegram":
        raise HTTPException(status_code=404, detail="channel post not found")
    base = _https_target(settings.telegram_channel_post_base_url).rstrip("/")
    target = f"{base}/{post_number}"
    _record(
        db,
        request,
        token_row,
        event_type="personal_channel_post_link_open",
        destination=f"telegram_post_{post_number}",
    )
    db.commit()
    response = _redirect(target)
    recognize_reader(db, request, response, settings.app_auth_secret, token)
    return response
