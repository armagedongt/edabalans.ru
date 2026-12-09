from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    PersonalAccessLink,
    Resource,
    MasterclassEvent,
    User,
    UserAccess,
    UserApplicationPolicy,
    UserCoursePolicy,
    UserEmail,
)


BLOCKING_REVIEW_STATUSES = {"waiting_registration", "pending", "conflict"}
DISCUSSION_ACCESS = "ACCESS_MASTERCLASS_DISCUSSION"
DISCUSSION_ACCESS_DURATION = timedelta(days=30)
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def discussion_access_window(db: Session, user_id: uuid.UUID) -> datetime | None:
    return db.scalar(
        select(UserAccess.expires_at).join(Resource).where(
            UserAccess.user_id == user_id,
            Resource.code == DISCUSSION_ACCESS,
            Resource.status == "active",
            UserAccess.revoked_at.is_(None),
            UserAccess.paused_at.is_(None),
            UserAccess.expires_at.is_not(None),
        ).order_by(UserAccess.expires_at.desc()).limit(1)
    )


def normalized_email(value: str | None) -> str:
    return (value or "").strip().lower()


def user_for_email(db: Session, email: str | None) -> User | None:
    normalized = normalized_email(email)
    if not EMAIL_RE.match(normalized):
        return None
    return db.scalar(
        select(User)
        .join(UserEmail, UserEmail.user_id == User.id)
        .where(
            UserEmail.email_normalized == normalized,
            User.status == "active",
            User.merged_into_user_id.is_(None),
        )
    )


def review_blocks_access(user: User) -> bool:
    return user.access_review_status in BLOCKING_REVIEW_STATUSES


def course_start_mode(db: Session, user_id: uuid.UUID, resource_code: str) -> str | None:
    return db.scalar(
        select(UserCoursePolicy.start_mode)
        .join(Resource, Resource.id == UserCoursePolicy.resource_id)
        .where(
            UserCoursePolicy.user_id == user_id,
            Resource.code == resource_code,
        )
        .limit(1)
    )


def course_waits_for_consultation(db: Session, user_id: uuid.UUID, resource_code: str) -> bool:
    if resource_code not in {"ACCESS_CALORIES", "ACCESS_STRENGTH"}:
        return False
    if course_start_mode(db, user_id, resource_code) != "auto":
        return False
    from app.course_access_service import active_resource_codes

    return "ACCESS_CONSULTATION" in active_resource_codes(db, user_id)


def course_start_is_open(db: Session, user_id: uuid.UUID, resource_code: str) -> bool:
    """Apply the automatic start condition without overriding historical/manual access."""
    mode = course_start_mode(db, user_id, resource_code)
    if mode is None:
        # Rights issued before the three-state policy existed retain their
        # historical behaviour until an administrator explicitly configures
        # the course.
        return True
    if mode == "blocked":
        return False
    if mode == "open":
        return True
    if course_waits_for_consultation(db, user_id, resource_code):
        return False
    # In the ordinary mode a purchase grants the right but does not bypass
    # the product's own start condition. The event is already the canonical
    # fact used by the relevant course runtime; CRM only adds an explicit
    # override on top of it.
    if resource_code in {"ACCESS_CALORIES", "ACCESS_STRENGTH"}:
        return db.scalar(
            select(MasterclassEvent.id).where(
                MasterclassEvent.user_id == user_id,
                MasterclassEvent.event_type == "masterclass_completed",
            )
        ) is not None
    # «Система рецептов» — самостоятельный курс: право открывает его без
    # прохождения Мастер-класса. Явный CRM-блок выше по-прежнему действует.
    return True


def create_link_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode("utf-8")).hexdigest()


def link_by_token(
    db: Session, token: str, *, for_update: bool = False
) -> PersonalAccessLink | None:
    if not token or len(token) > 256:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    statement = select(PersonalAccessLink).where(PersonalAccessLink.token_hash == digest)
    if for_update:
        statement = statement.with_for_update()
    return db.scalar(statement)


def active_link(link: PersonalAccessLink, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    expires_at = link.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if link.status != "active":
        return False
    return not expires_at or expires_at > now


def resources_for_codes(db: Session, codes: list[str]) -> dict[str, Resource]:
    unique = list(dict.fromkeys(codes))
    if not unique:
        return {}
    resources = {
        item.code: item
        for item in db.scalars(
            select(Resource).where(Resource.code.in_(unique), Resource.status == "active")
        )
    }
    if set(unique) != set(resources):
        missing = sorted(set(unique) - set(resources))
        raise ValueError(f"unknown resources: {', '.join(missing)}")
    return resources


def grant_resources(
    db: Session,
    user: User,
    resource_codes: list[str],
    *,
    source: str,
    source_payment_id: uuid.UUID | None = None,
    unlock_modes: dict[str, str] | None = None,
    start_modes: dict[str, str] | None = None,
) -> list[str]:
    from app.application_access_service import APP_CODES

    resources = resources_for_codes(db, resource_codes)
    if source in {"personal_free_link", "paid_personal_link"} and any(
        code in resources and (start_modes or {}).get(code) == "open" for code in APP_CODES
    ):
        db.execute(select(User.id).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    granted: list[str] = []
    for code, resource in resources.items():
        current_rows = list(db.scalars(
            select(UserAccess).where(
                UserAccess.user_id == user.id,
                UserAccess.resource_id == resource.id,
                UserAccess.revoked_at.is_(None),
                (UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now)),
            )
        ))
        usable = any(item.paused_at is None for item in current_rows)
        same_payment = bool(
            source_payment_id
            and any(item.source_payment_id == source_payment_id for item in current_rows)
        )
        if not usable and not same_payment and (not current_rows or source_payment_id is not None):
            db.add(
                UserAccess(
                    user_id=user.id,
                    resource_id=resource.id,
                    source_payment_id=source_payment_id,
                    source=source,
                    granted_at=now,
                    expires_at=now + DISCUSSION_ACCESS_DURATION if code == DISCUSSION_ACCESS else None,
                )
            )
            granted.append(code)
        if code == DISCUSSION_ACCESS:
            continue
        if code in APP_CODES and source in {"personal_free_link", "paid_personal_link"}:
            if (start_modes or {}).get(code) == "open":
                policy = db.scalar(select(UserApplicationPolicy).where(
                    UserApplicationPolicy.user_id == user.id,
                    UserApplicationPolicy.app_code == code,
                ))
                if policy is None:
                    db.add(UserApplicationPolicy(
                        user_id=user.id, app_code=code, start_mode="open", source=source,
                    ))
                else:
                    policy.start_mode = "open"
                    policy.source = source
            continue
        mode = (unlock_modes or {}).get(code, "paced")
        if mode not in {"paced", "fully_unlocked"}:
            raise ValueError(f"invalid unlock mode for {code}")
        # ``auto`` means that the product's own ordinary progression rule is
        # in force.  ``open`` is an explicit CRM override; ``blocked`` is a
        # deliberate manual hold.  Older rows remain ``open`` for backwards
        # compatibility.
        start_mode = (start_modes or {}).get(code, "auto")
        if start_mode not in {"auto", "open", "blocked"}:
            raise ValueError(f"invalid start mode for {code}")
        policy = db.scalar(
            select(UserCoursePolicy).where(
                UserCoursePolicy.user_id == user.id,
                UserCoursePolicy.resource_id == resource.id,
            )
        )
        if policy is None:
            db.add(
                UserCoursePolicy(
                    user_id=user.id,
                    resource_id=resource.id,
                    unlock_mode=mode,
                    start_mode=start_mode,
                    source=source,
                    course_policy_version=(2 if code == "ACCESS_MASTERCLASS" else 1),
                )
            )
        else:
            # A new explicit manual or personal-link decision must be able to
            # narrow as well as broaden a previous course policy. Purchases
            # themselves remain in payment history; this is only the current
            # availability policy.
            policy.unlock_mode = mode
            policy.start_mode = start_mode
            policy.source = source
    return granted


def complete_review(user: User, note: str) -> None:
    user.access_review_status = "completed"
    user.access_review_note = note
    user.access_reviewed_at = datetime.now(timezone.utc)
    user.tilda_access_status = "granted"


def amount_number(value: Decimal | None) -> int | float | None:
    if value is None:
        return None
    return int(value) if value == value.to_integral() else float(value)
