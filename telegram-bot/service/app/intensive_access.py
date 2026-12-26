from __future__ import annotations

import base64
import hashlib
import html
import re
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import MessengerLinkToken


PURPOSE = "intensive_access"
TOKEN_TTL = timedelta(days=100 * 365)
PLATFORMS = {"telegram", "max"}
SHORT_TOKEN_BODY_LENGTH = 8
SITE_HOSTS = {"похудение-это-есть.рф", "xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"}


def post_link(url: str, *, platform: str, post_code: str, token: str) -> str:
    """Keep the original destination and bind this visit to the recipient and post."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc.lower() not in SITE_HOSTS:
        return url
    if parts.path not in ("", "/", "/intensive", "/intensive/") and not parts.path.startswith("/blog/"):
        return url
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,9}", post_code):
        raise ValueError("invalid post code")
    source = "tg" if platform == "telegram" else "max"
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    params.update(i=token, **{"from": source, "entry": "bot", "utm_source": source,
                              "utm_medium": "bot", "utm_content": post_code})
    return urlunsplit(parts._replace(query=urlencode(params)))


def mark_post_links(body: str, *, platform: str, post_code: str, token: str) -> str:
    def replace(match):
        url = html.unescape(match.group(2))
        target = post_link(url, platform=platform, post_code=post_code, token=token)
        return match.group(0) if target == url else match.group(1) + html.escape(target, quote=True)

    return re.sub(r"""(\bhref\s*=\s*["'])(https://[^"'<>\s]+)""", replace, body)


def intensive_token(token_id: str) -> str:
    # This is an identity/progress link, not an authentication secret. Keep new
    # public codes short while old long token hashes remain resolvable forever.
    body = base64.urlsafe_b64encode(uuid.UUID(token_id).bytes).decode().rstrip("=")
    return "E" + body[:SHORT_TOKEN_BODY_LENGTH]


def intensive_access_url(
    public_url: str,
    token: str,
    platform: str,
    *,
    day: int | None = None,
) -> str:
    if day is not None and day not in range(1, 5):
        raise ValueError("invalid intensive day")
    parts = urlsplit(public_url)
    source = "tg" if platform == "telegram" else "max"
    query = urlencode({"i": token, "from": source, "entry": "bot"})
    path = parts.path.rstrip("/")
    for suffix in ("/start", "/menu", "/day-1", "/day-2", "/day-3", "/day-4"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
            break
    if day is not None:
        path = f"{path}/day-{day}"
    return urlunsplit((parts.scheme, parts.netloc, path, query, ""))


def personal_tracking_values(
    session: Session,
    *,
    user_id: str,
    platform: str,
    public_url: str,
    tracking_base_url: str = "https://go.похудение-это-есть.рф",
    channel_post_numbers: Iterable[int] = (),
) -> dict[str, str]:
    intensive_url, row = get_or_create_intensive_access_link(
        session,
        user_id=user_id,
        platform=platform,
        public_url=public_url,
    )
    token = intensive_token(str(row.id))
    parts = urlsplit(intensive_url)
    homepage = urlunsplit((parts.scheme, parts.netloc, "/", parts.query, ""))
    values = {
        "personal_intensive_url": intensive_url,
        "personal_masterclass_url": homepage,
    }
    for day in range(1, 5):
        values[f"personal_intensive_day_{day}_url"] = intensive_access_url(
            public_url,
            token,
            platform,
            day=day,
        )
    for post_number in channel_post_numbers:
        if post_number < 1 or post_number > 9_999_999:
            raise ValueError("invalid Telegram channel post number")
        values[f"personal_channel_post_{post_number}_url"] = (
            f"https://t.me/Fitness_Talks/{post_number}"
        )
    return values


def create_intensive_access_link(
    session: Session,
    *,
    user_id: str,
    platform: str,
    public_url: str,
    now: datetime | None = None,
    token: str | None = None,
    row_id: str | None = None,
) -> tuple[str, MessengerLinkToken]:
    if platform not in PLATFORMS:
        raise ValueError("unsupported intensive platform")
    if not public_url.startswith("https://"):
        raise ValueError("intensive public URL must use HTTPS")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    row_id = row_id or str(uuid.uuid4())
    token = token or intensive_token(row_id)
    if not token.startswith("E") or len(token) > 128:
        raise ValueError("invalid intensive access token")
    row = MessengerLinkToken(
        id=row_id,
        user_id=user_id,
        platform=platform,
        purpose=PURPOSE,
        token_hash=hashlib.sha256(token.encode("ascii")).hexdigest(),
        expires_at=current + TOKEN_TTL,
    )
    session.add(row)
    session.flush()
    return intensive_access_url(public_url, token, platform), row


def get_or_create_intensive_access_link(
    session: Session,
    *,
    user_id: str,
    platform: str,
    public_url: str,
    now: datetime | None = None,
) -> tuple[str, MessengerLinkToken]:
    if platform not in PLATFORMS:
        raise ValueError("unsupported intensive platform")
    if not public_url.startswith("https://"):
        raise ValueError("intensive public URL must use HTTPS")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    rows = session.scalars(
        select(MessengerLinkToken)
        .where(
            MessengerLinkToken.user_id == user_id,
            MessengerLinkToken.platform == platform,
            MessengerLinkToken.purpose == PURPOSE,
            MessengerLinkToken.expires_at > current,
        )
        .order_by(MessengerLinkToken.created_at.desc())
    )
    for row in rows:
        token = intensive_token(row.id)
        if row.token_hash == hashlib.sha256(token.encode("ascii")).hexdigest():
            return intensive_access_url(public_url, token, platform), row
    return create_intensive_access_link(
        session,
        user_id=user_id,
        platform=platform,
        public_url=public_url,
        now=current,
    )
