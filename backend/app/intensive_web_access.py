from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AttributionEvent,
    CourseEvent,
    CourseStageProgress,
    MessengerLinkToken,
    User,
    UserOffer,
)


COURSE_CODE = "intensive"
ACCESS_PURPOSE = "intensive_access"
SESSION_COOKIE = "edabalans_intensive_session"
SESSION_MAX_AGE = 2 * 365 * 24 * 60 * 60
ACCESS_TOKEN_TTL = timedelta(days=100 * 365)
CHECKOUT_SOURCE_CONTEXT_TTL = timedelta(hours=2)
DAY_DELAY = timedelta(hours=23)
OFFER_STAGE_CODE = "intensive_day4_discount"
OFFER_CODE = "intensive-day4-1000"
OFFER_DISCOUNT = 1000
OFFER_TOKEN_PURPOSE = "intensive_offer"
PLATFORMS = {"telegram", "max"}
CLIENT_EVENT_TYPES = {
    "intensive_main_open",
    "intensive_day_open",
    "intensive_home_open",
    "intensive_menu_open",
    "intensive_telegram_click",
    "intensive_max_click",
    "intensive_next_day_unlocked",
    "intensive_next_day_click",
    "intensive_masterclass_click",
    "page_progress",
    "video_engaged",
    "video_progress",
    "video_complete",
    "video_exit",
}
ONEPAGE_SECTIONS = {"block-1", "block-2", "block-3", "actions"}
ONEPAGE_EVENT_TYPES = {
    "intensive_onepage_reading_start",
    "intensive_onepage_heading",
    "intensive_onepage_progress",
    "intensive_onepage_open",
    "intensive_onepage_section",
    "intensive_onepage_end",
    "intensive_onepage_messenger_click",
}
CLIENT_EVENT_TYPES.update(ONEPAGE_EVENT_TYPES)
ATTRIBUTION_KEYS = (
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "yclid",
    "alias",
)


def aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _encode(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(value: str) -> dict[str, Any]:
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    payload = json.loads(raw)
    return payload if isinstance(payload, dict) else {}


def _signature(secret: str, value: str) -> str:
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def _signed_value(secret: str, payload: dict[str, Any]) -> str:
    encoded = _encode(payload)
    return f"{encoded}.{_signature(secret, encoded)}"


def _verified_payload(secret: str, value: str | None) -> dict[str, Any] | None:
    if not secret or not value or "." not in value:
        return None
    encoded, supplied = value.rsplit(".", 1)
    if not hmac.compare_digest(supplied, _signature(secret, encoded)):
        return None
    try:
        payload = _decode(encoded)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
    expires_at = int(payload.get("exp") or 0)
    if expires_at <= int(time.time()):
        return None
    return payload


def issue_access_token(
    db: Session,
    user_id: uuid.UUID,
    platform: str,
    *,
    now: datetime | None = None,
) -> tuple[str, MessengerLinkToken]:
    if platform not in PLATFORMS:
        raise ValueError("unsupported intensive platform")
    if db.get(User, user_id) is None:
        raise ValueError("intensive user not found")
    current = aware_utc(now or datetime.now(timezone.utc))
    token = "E" + secrets.token_urlsafe(18)
    row = MessengerLinkToken(
        user_id=user_id,
        platform=platform,
        purpose=ACCESS_PURPOSE,
        token_hash=hashlib.sha256(token.encode("ascii")).hexdigest(),
        expires_at=current + ACCESS_TOKEN_TTL,
    )
    db.add(row)
    db.flush()
    return token, row


def access_token_row(
    db: Session, token: str, *, now: datetime | None = None
) -> MessengerLinkToken | None:
    if not token or len(token) > 128:
        return None
    row = db.scalar(
        select(MessengerLinkToken).where(
            MessengerLinkToken.token_hash
            == hashlib.sha256(token.encode("utf-8")).hexdigest(),
            MessengerLinkToken.purpose == ACCESS_PURPOSE,
        )
    )
    if row is None or row.platform not in PLATFORMS:
        return None
    current = aware_utc(now or datetime.now(timezone.utc))
    return row if aware_utc(row.expires_at) > current else None


def issue_checkout_source_context(
    secret: str,
    token_row: MessengerLinkToken,
    *,
    now: datetime | None = None,
) -> str:
    """Create a short-lived, attribution-only carrier for a verified access link.

    Unlike the original intensive token, this value cannot establish a web
    session. Its signed payload names only the existing database row.
    """
    current = aware_utc(now or datetime.now(timezone.utc))
    expires_at = min(aware_utc(token_row.expires_at), current + CHECKOUT_SOURCE_CONTEXT_TTL)
    row_id = base64.urlsafe_b64encode(token_row.id.bytes).decode().rstrip("=")
    return _signed_value(secret, {"i": row_id, "exp": int(expires_at.timestamp())})


def checkout_source_context_row(
    db: Session,
    secret: str,
    value: str | None,
    *,
    now: datetime | None = None,
) -> MessengerLinkToken | None:
    """Resolve only a short-lived checkout attribution context, never a session."""
    payload = _verified_payload(secret, value)
    if payload is None:
        return None
    row_id = str(payload.get("i") or "")
    try:
        token_id = uuid.UUID(
            bytes=base64.urlsafe_b64decode(row_id + "=" * (-len(row_id) % 4))
        )
    except (ValueError, TypeError):
        return None
    row = db.get(MessengerLinkToken, token_id)
    if row is None or row.purpose != ACCESS_PURPOSE or row.platform not in PLATFORMS:
        return None
    current = aware_utc(now or datetime.now(timezone.utc))
    return row if aware_utc(row.expires_at) > current else None


def consume_access_token(
    db: Session, token: str, *, now: datetime | None = None
) -> MessengerLinkToken | None:
    """Resolve the reusable free-intensive entry code into a web session."""
    return access_token_row(db, token, now=now)


def session_identity(
    request: Request, secret: str
) -> tuple[uuid.UUID, str] | None:
    payload = _verified_payload(secret, request.cookies.get(SESSION_COOKIE))
    if payload is None or payload.get("platform") not in PLATFORMS:
        return None
    try:
        return uuid.UUID(str(payload["user_id"])), str(payload["platform"])
    except (KeyError, ValueError, TypeError):
        return None


def set_session(
    response: Response,
    request: Request,
    secret: str,
    user_id: uuid.UUID,
    platform: str,
) -> None:
    if not secret or platform not in PLATFORMS:
        return
    value = _signed_value(
        secret,
        {
            "user_id": str(user_id),
            "platform": platform,
            "exp": int(time.time()) + SESSION_MAX_AGE,
        },
    )
    response.set_cookie(
        SESSION_COOKIE,
        value,
        max_age=SESSION_MAX_AGE,
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="lax",
        path="/",
    )


def clean_entry_url(request: Request) -> str:
    query = [
        (key, value)
        for key, value in request.query_params.multi_items()
        if key not in {"i", "token"}
    ]
    parts = urlsplit(str(request.url))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def record_entry_attribution(
    db: Session,
    user_id: uuid.UUID,
    platform: str,
    request: Request,
    *,
    now: datetime | None = None,
) -> AttributionEvent:
    current = aware_utc(now or datetime.now(timezone.utc))
    query = request.query_params
    event = AttributionEvent(
        user_id=user_id,
        event_type="intensive_personal_link_open",
        source_raw=platform,
        utm_source=query.get("utm_source"),
        utm_medium=query.get("utm_medium"),
        utm_campaign=query.get("utm_campaign"),
        utm_content=query.get("utm_content"),
        utm_term=query.get("utm_term"),
        ref_code=query.get("yclid") or query.get("alias"),
        landing_url=clean_entry_url(request),
        occurred_at=current,
    )
    db.add(event)
    return event


def course_event(
    db: Session,
    user_id: uuid.UUID,
    event_key: str,
    event_type: str,
    *,
    details: dict[str, Any] | None = None,
) -> CourseEvent:
    event = db.scalar(
        select(CourseEvent).where(
            CourseEvent.user_id == user_id,
            CourseEvent.course_code == COURSE_CODE,
            CourseEvent.event_key == event_key,
        )
    )
    if event is None:
        event = CourseEvent(
            user_id=user_id,
            course_code=COURSE_CODE,
            event_key=event_key,
            event_type=event_type,
            details=details or {},
        )
        db.add(event)
        db.flush()
    return event


def record_client_event(
    db: Session,
    user_id: uuid.UUID,
    platform: str,
    event_type: str,
    event_id: str,
    details: dict[str, Any],
) -> CourseEvent:
    if platform not in PLATFORMS or event_type not in CLIENT_EVENT_TYPES:
        raise ValueError("unsupported intensive event")
    if not event_id or len(event_id) > 100:
        raise ValueError("invalid intensive event id")

    def integer_detail(name: str) -> int:
        value = details.get(name)
        if value in (None, ""):
            return 0
        number = float(value)
        if not math.isfinite(number) or not number.is_integer():
            raise ValueError(f"invalid intensive {name}")
        return int(number)

    reading_event = event_type in {"intensive_onepage_reading_start", "intensive_onepage_heading", "intensive_onepage_progress"}
    if event_type in ONEPAGE_EVENT_TYPES and (reading_event or "visit_id" in details or "article_revision" in details):
        from app.intensive_onepage import SOURCE, reading_outline

        revision, headings = reading_outline(SOURCE.read_text(encoding="utf-8"))
        if details.get("article_revision") != revision:
            raise ValueError("intensive article revision changed; reload article")
        visit_id = str(uuid.UUID(str(details.get("visit_id") or "")))
        metrics = {name: integer_detail(name) for name in ("viewed_percent", "max_depth_percent", "active_seconds")}
        if any(not 0 <= metrics[name] <= 100 for name in ("viewed_percent", "max_depth_percent")) or not 0 <= metrics["active_seconds"] <= SESSION_MAX_AGE:
            raise ValueError("invalid intensive reading metrics")
        heading_id = details.get("heading_id")
        if heading_id is not None and heading_id not in headings:
            raise ValueError("invalid intensive heading")
        furthest_id = details.get("furthest_heading_id")
        if furthest_id is not None and furthest_id not in headings:
            raise ValueError("invalid intensive furthest heading")
        if event_type == "intensive_onepage_heading" and heading_id is None:
            raise ValueError("intensive heading is required")
        if event_type == "intensive_onepage_reading_start" and (metrics["active_seconds"] < 10 or metrics["viewed_percent"] < 1):
            raise ValueError("intensive reading has not started")
        safe_details = {"client_event_id": event_id, "platform": platform, "page_key": "intensive-onepage",
                        "article_revision": revision, "visit_id": visit_id, **metrics}
        if event_type == "intensive_onepage_progress" and "heading_seconds" in details:
            times = details["heading_seconds"]
            if (
                not isinstance(times, dict)
                or len(times) > len(headings)
                or any(key not in headings or type(value) is not int or value < 0
                       for key, value in times.items())
                or sum(times.values()) > metrics["active_seconds"]
            ):
                raise ValueError("invalid intensive heading times")
            safe_details["heading_seconds"] = times
        if heading_id is not None:
            safe_details.update(heading_id=heading_id, heading_title=headings[heading_id])
        if furthest_id is not None:
            safe_details.update(furthest_heading_id=furthest_id, furthest_heading_title=headings[furthest_id])
        key = f"onepage:{revision}:{visit_id}:{event_type}"
        if event_type == "intensive_onepage_section":
            section = details.get("section")
            if section not in ONEPAGE_SECTIONS:
                raise ValueError("invalid intensive onepage section")
            safe_details["section"] = section
            key += f":{section}"
        elif event_type == "intensive_onepage_messenger_click":
            messenger = details.get("messenger")
            if messenger not in PLATFORMS:
                raise ValueError("invalid intensive onepage messenger")
            safe_details["messenger"] = messenger
            key += f":{messenger}"
        if event_type == "intensive_onepage_heading":
            key += f":{heading_id}"
        event = course_event(db, user_id, key, event_type, details=safe_details)
        if event_type == "intensive_onepage_progress":
            # One snapshot per opening; late requests must not move its totals backwards.
            previous = event.details or {}
            if metrics["active_seconds"] >= previous.get("active_seconds", 0):
                old_furthest = previous.get("furthest_heading_id")
                if old_furthest and (furthest_id is None or list(headings).index(old_furthest) > list(headings).index(furthest_id)):
                    safe_details.update(furthest_heading_id=old_furthest, furthest_heading_title=headings[old_furthest])
                # Older clients and threshold snapshots may omit the section split.
                prior_times = previous.get("heading_seconds")
                if prior_times:
                    merged = dict(prior_times)
                    for key, value in safe_details.get("heading_seconds", {}).items():
                        merged[key] = max(value, merged.get(key, 0))
                    safe_details["heading_seconds"] = (
                        merged if sum(merged.values()) <= metrics["active_seconds"] else prior_times
                    )
                for name in metrics:
                    safe_details[name] = max(metrics[name], previous.get(name, 0))
                event.details = safe_details
                event.occurred_at = datetime.now(timezone.utc)
        return event

    rows = progress_rows(db, user_id)
    day = integer_detail("day")
    next_day = integer_detail("next_day")
    if day and day not in range(1, 5):
        raise ValueError("invalid intensive day")
    onepage_section = None
    onepage_messenger = None
    if event_type in ONEPAGE_EVENT_TYPES:
        if event_type == "intensive_onepage_section":
            onepage_section = details.get("section")
            if onepage_section not in ONEPAGE_SECTIONS:
                raise ValueError("invalid intensive onepage section")
            event_key = f"onepage:section:{onepage_section}"
        elif event_type == "intensive_onepage_messenger_click":
            onepage_messenger = details.get("messenger")
            if onepage_messenger not in PLATFORMS:
                raise ValueError("invalid intensive onepage messenger")
            event_key = f"onepage:messenger:{onepage_messenger}:clicked"
        else:
            event_key = f"onepage:{event_type}"
    elif event_type == "page_progress":
        if day not in rows:
            raise ValueError("intensive day is not open")
        progress = integer_detail("progress_percent")
        if progress not in {25, 50, 75, 100}:
            raise ValueError("invalid intensive page progress")
        event_key = f"page:{day}:page_progress:{progress}"
    elif event_type.startswith("video_"):
        if day not in rows:
            raise ValueError("intensive day is not open")
        video_id = str(details.get("video_id") or "")[:120]
        if not video_id:
            raise ValueError("video id is required")
        progress = integer_detail("progress_percent")
        if progress not in range(0, 101):
            raise ValueError("invalid intensive video progress")
        suffix = f":{progress}" if event_type == "video_progress" else ""
        event_key = f"video:{video_id}:{event_type}{suffix}"
    elif event_type == "intensive_day_open":
        if day not in rows:
            raise ValueError("intensive day is not open")
        event_key = f"web:intensive_day_open:{day}"
    elif event_type in {"intensive_next_day_unlocked", "intensive_next_day_click"}:
        if next_day not in range(2, 5) or not day_unlocked(rows, next_day):
            raise ValueError("next intensive day is not open")
        event_key = f"day:{next_day}:{event_type}"
    elif event_type in {"intensive_telegram_click", "intensive_max_click"}:
        clicked_platform = event_type.removeprefix("intensive_").removesuffix("_click")
        if clicked_platform != platform or day not in rows:
            raise ValueError("intensive messenger does not match personal link")
        event_key = f"day:{day}:messenger:{platform}:clicked"
    elif event_type == "intensive_masterclass_click":
        if day and day not in rows:
            raise ValueError("intensive day is not open")
        event_key = f"masterclass:clicked:{day or 'menu'}"
    else:
        event_key = f"web:{event_type}"

    safe_details: dict[str, Any] = {
        "client_event_id": event_id,
        "platform": platform,
    }
    if event_type in ONEPAGE_EVENT_TYPES:
        safe_details["page_key"] = "intensive-onepage"
        if onepage_section is not None:
            safe_details["section"] = onepage_section
        if onepage_messenger is not None:
            safe_details["messenger"] = onepage_messenger
        return course_event(
            db,
            user_id,
            event_key,
            event_type,
            details=safe_details,
        )
    for key in (
        "day",
        "next_day",
        "video_id",
        "progress_percent",
        "position_seconds",
        "duration_seconds",
        "offer_id",
    ):
        value = details.get(key)
        if isinstance(value, (str, int, float, bool)):
            safe_details[key] = value[:200] if isinstance(value, str) else value
    return course_event(
        db,
        user_id,
        event_key,
        event_type,
        details=safe_details,
    )


def progress_rows(db: Session, user_id: uuid.UUID) -> dict[int, CourseStageProgress]:
    return {
        row.stage_number: row
        for row in db.scalars(
            select(CourseStageProgress).where(
                CourseStageProgress.user_id == user_id,
                CourseStageProgress.course_code == COURSE_CODE,
            )
        )
    }


def day_unlocked(
    rows: dict[int, CourseStageProgress], day: int, *, now: datetime | None = None
) -> bool:
    if day in rows:
        return True
    if day == 1:
        return True
    previous = rows.get(day - 1)
    if previous is None or previous.task_opened_at is None:
        return False
    current = aware_utc(now or datetime.now(timezone.utc))
    return current >= aware_utc(previous.first_opened_at) + DAY_DELAY


def current_day(
    rows: dict[int, CourseStageProgress], *, now: datetime | None = None
) -> int:
    current = max(rows, default=1)
    for day in range(current + 1, 5):
        if not day_unlocked(rows, day, now=now):
            break
        current = day
    return current


def offer_for_user(db: Session, user_id: uuid.UUID) -> UserOffer | None:
    return db.scalar(
        select(UserOffer).where(
            UserOffer.user_id == user_id,
            UserOffer.stage_code == OFFER_STAGE_CODE,
        )
    )


def open_day(
    db: Session,
    user_id: uuid.UUID,
    day: int,
    *,
    now: datetime | None = None,
    allow_direct_delivery: bool = False,
) -> CourseStageProgress | None:
    if day not in range(1, 5):
        return None
    current = aware_utc(now or datetime.now(timezone.utc))
    rows = progress_rows(db, user_id)
    if not allow_direct_delivery and not day_unlocked(rows, day, now=current):
        return None
    progress = rows.get(day)
    if progress is None:
        progress = CourseStageProgress(
            user_id=user_id,
            course_code=COURSE_CODE,
            stage_number=day,
            first_opened_at=current,
            structure_revision_no=1,
            required_step_ids=[],
            required_check_ids=[],
            checkmarks={},
        )
        db.add(progress)
        db.flush()
        course_event(
            db,
            user_id,
            f"day:{day}:opened",
            f"intensive_day_{day}_open",
            details={"day": day},
        )
    return progress


def mark_assignment_opened(
    db: Session,
    user_id: uuid.UUID,
    day: int,
    platform: str,
    *,
    now: datetime | None = None,
) -> CourseStageProgress | None:
    if day not in range(1, 4) or platform not in PLATFORMS:
        return None
    current = aware_utc(now or datetime.now(timezone.utc))
    progress = progress_rows(db, user_id).get(day)
    if progress is None:
        return None
    if progress.task_opened_at is None:
        progress.task_opened_at = current
        progress.completed_at = current
    course_event(
        db,
        user_id,
        f"day:{day}:post:{platform}",
        "intensive_required_post_open",
        details={"day": day, "messenger": platform},
    )
    return progress


def state_payload(
    db: Session,
    user_id: uuid.UUID,
    platform: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = aware_utc(now or datetime.now(timezone.utc))
    rows = progress_rows(db, user_id)
    offer = offer_for_user(db, user_id)
    return {
        "identified": True,
        "platform": platform,
        "opened_days": sorted(rows),
        "assignment_days": sorted(
            day for day, row in rows.items() if row.task_opened_at is not None
        ),
        "current_day": current_day(rows, now=current),
        "unlocked_days": [
            day for day in range(1, 5) if day_unlocked(rows, day, now=current)
        ],
        "unlock_at": {
            str(day + 1): (aware_utc(row.first_opened_at) + DAY_DELAY).isoformat()
            for day, row in rows.items()
            if day in range(1, 4)
        },
        "offer": (
            {
                "offer_id": OFFER_CODE,
                "discount_amount": OFFER_DISCOUNT,
                "started_at": aware_utc(offer.started_at).isoformat(),
                "expires_at": aware_utc(offer.expires_at).isoformat()
                if offer.expires_at
                else None,
                "active": offer.status == "active"
                and bool(offer.expires_at)
                and aware_utc(offer.expires_at) > current,
            }
            if offer
            else None
        ),
    }


def create_offer_token(
    db: Session, user_id: uuid.UUID, expires_at: datetime
) -> str:
    token = "O" + secrets.token_urlsafe(18)
    db.add(
        MessengerLinkToken(
            user_id=user_id,
            platform="web",
            purpose=OFFER_TOKEN_PURPOSE,
            token_hash=hashlib.sha256(token.encode("ascii")).hexdigest(),
            expires_at=aware_utc(expires_at),
        )
    )
    db.flush()
    return token


def offer_token_row(
    db: Session,
    token: str | None,
    *,
    lock: bool = False,
) -> MessengerLinkToken | None:
    if not token or len(token) > 128:
        return None
    statement = select(MessengerLinkToken).where(
        MessengerLinkToken.token_hash
        == hashlib.sha256(token.encode("utf-8")).hexdigest(),
        MessengerLinkToken.purpose == OFFER_TOKEN_PURPOSE,
    )
    if lock:
        statement = statement.with_for_update()
    row = db.scalar(statement)
    if row is None or aware_utc(row.expires_at) <= datetime.now(timezone.utc):
        return None
    offer = offer_for_user(db, row.user_id)
    if (
        offer is None
        or offer.status != "active"
        or not offer.expires_at
        or aware_utc(offer.expires_at) <= datetime.now(timezone.utc)
    ):
        return None
    return row


def offer_user_id(db: Session, token: str | None) -> uuid.UUID | None:
    row = offer_token_row(db, token)
    return row.user_id if row is not None else None


def attributed_path(request: Request, path: str) -> str:
    values = [
        (key, request.query_params[key])
        for key in ATTRIBUTION_KEYS
        if request.query_params.get(key)
    ]
    return f"{path}?{urlencode(values)}" if values else path
