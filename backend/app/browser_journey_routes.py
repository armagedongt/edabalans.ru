from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session

from app.browser_journey_service import (
    COOKIE_NAME, RETENTION, bind_personal, issue_context, public_host,
    record_browser_event, resolve_browser,
)
from app.config import Settings, get_settings
from app.database import get_db
from app.public_homepage_analytics_routes import enforce_rate_limit

router = APIRouter()


class BrowserEventIn(BaseModel):
    context: str | None = Field(default=None, max_length=512)
    transfer: str | None = Field(default=None, max_length=512)
    personal_token: str | None = Field(default=None, max_length=128)
    source_context: str | None = Field(default=None, max_length=160)
    event: Literal["init", "page", "action", "progress"] = "init"
    visit_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    session_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    active_seconds: int | None = Field(default=None, ge=0, le=86400)
    depth_percent: int | None = Field(default=None, ge=0, le=100)
    page_title: str = Field(default="", max_length=180)
    referrer_host: str = Field(default="", max_length=255)
    target_url: str = Field(default="", max_length=1500)
    page_url: str = Field(default="", max_length=1500)
    action: str | None = Field(default=None, max_length=80)
    accepted: bool = False
    attribution: dict[Annotated[str, StringConstraints(max_length=64)],
                      Annotated[str, StringConstraints(max_length=512)]] = Field(default_factory=dict, max_length=8)


@router.get("/browser-journey.js", include_in_schema=False)
def browser_journey_script():
    return FileResponse(Path(__file__).with_name("static") / "browser-journey.js",
                        media_type="application/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.post("/api/public/browser-journey", include_in_schema=False)
def browser_journey_event(body: BrowserEventIn, request: Request, response: Response,
                          db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    enforce_rate_limit(request)
    if not settings.app_auth_secret:
        raise HTTPException(503, "Browser context is unavailable")
    origin = request.headers.get("origin")
    if origin:
        from urllib.parse import urlsplit
        if not public_host(urlsplit(origin).hostname or ""):
            raise HTTPException(403, "Browser origin rejected")
    from app.browser_journey_service import bind_confirmed_channel_entries, _backfill
    from app.account_auth_routes import native_session_user
    bind_confirmed_channel_entries(db, settings.app_auth_secret)
    row = resolve_browser(db, settings.app_auth_secret,
                          body.context or request.cookies.get(COOKIE_NAME), body.transfer)
    bind_personal(db, row, settings.app_auth_secret,
                  token=body.personal_token, source_context=body.source_context)
    account_user = native_session_user(request, db)
    if account_user and row.user_id in (None, account_user.id):
        row.user_id = account_user.id
        _backfill(db, row.metadata_json["browser_id"], account_user.id)
    if body.accepted:
        row.metadata_json = {**row.metadata_json, "cookie_consent": "accepted-v1"}
    if body.accepted and body.event != "init":
        record_browser_event(db, row, {"page": "browser_page", "action": "browser_action",
                                      "progress": "browser_progress"}[body.event],
                             body.page_url, attribution=body.attribution, action=body.action,
                             visit_id=body.visit_id, session_id=body.session_id,
                             active_seconds=body.active_seconds, depth_percent=body.depth_percent,
                             page_title=body.page_title, referrer_host=body.referrer_host,
                             target_url=body.target_url)
    db.commit()
    browser_id = row.metadata_json["browser_id"]
    context = issue_context(settings.app_auth_secret, browser_id)
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(COOKIE_NAME, context, max_age=int(RETENTION.total_seconds()),
                        secure=True, httponly=False, samesite="lax", path="/")
    return {"context": context, "transfer": issue_context(settings.app_auth_secret, browser_id, transfer=True),
            "accepted": row.metadata_json.get("cookie_consent") == "accepted-v1"}
