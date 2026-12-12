from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access_service import course_start_is_open
from app.course_access_service import active_resource_codes, course_entry_unlocked
from app.models import (
    AdminAppEdit,
    DqsState,
    MasterclassEvent,
    Resource,
    User,
    UserAccess,
    UserApplicationPolicy,
)


APP_CODES = ("dqs", "strength", "metabolism")
APP_RESOURCES: dict[str, tuple[str, ...]] = {
    "dqs": ("dqs",),
    "strength": ("strength", "ACCESS_STRENGTH"),
    "metabolism": ("metabolism", "ACCESS_CALORIES", "ACCESS_CALORIES_LEGACY"),
}


def _dqs_reached_course_checkpoint(db: Session, user_id: uuid.UUID) -> bool:
    event_id = db.scalar(
        select(MasterclassEvent.id)
        .where(
            MasterclassEvent.user_id == user_id,
            MasterclassEvent.event_type == "app_revealed_dqs",
        )
        .limit(1)
    )
    if event_id is not None:
        return True
    state = db.scalar(select(DqsState).where(DqsState.user_id == user_id))
    return bool(
        state
        and state.source != "admin_open"
        and (state.start_date or state.days)
    )


def _automatic_start_open(db: Session, user_id: uuid.UUID, app_code: str, access_codes: set[str]) -> bool:
    if app_code == "dqs":
        return _dqs_reached_course_checkpoint(db, user_id)
    if app_code == "strength":
        return "strength" in access_codes or course_start_is_open(db, user_id, "ACCESS_STRENGTH")
    return "metabolism" in access_codes or course_entry_unlocked(db, user_id, "ACCESS_CALORIES")


def _resolve_application_access(db: Session, user_id: uuid.UUID, app_code: str) -> dict[str, bool]:
    if app_code not in APP_CODES:
        raise ValueError("unknown_application")
    access_codes = active_resource_codes(db, user_id)
    entitled = bool(access_codes.intersection(APP_RESOURCES[app_code]))
    if app_code == "dqs" and "ACCESS_MASTERCLASS_LEGACY" in access_codes and "ACCESS_MASTERCLASS" not in access_codes:
        entitled = False
    policy = db.scalar(
        select(UserApplicationPolicy).where(
            UserApplicationPolicy.user_id == user_id,
            UserApplicationPolicy.app_code == app_code,
        )
    )
    manual_start_open = bool(policy and policy.start_mode == "open")
    automatic_start_open = _automatic_start_open(db, user_id, app_code, access_codes)
    return {
        "entitled": entitled,
        "start_open": entitled and (manual_start_open or automatic_start_open),
        "manual_start_open": manual_start_open,
        "automatic_start_open": automatic_start_open,
    }


def application_access_state(db: Session, user_id: uuid.UUID, app_code: str) -> dict[str, bool]:
    """Resolve one application's right and start gate from canonical facts."""
    state = _resolve_application_access(db, user_id, app_code)
    state.pop("automatic_start_open")
    return state


def _grant_application_right(db: Session, user_id: uuid.UUID, app_code: str, *, manual_only: bool = True) -> None:
    resource = db.scalar(select(Resource).where(Resource.code == app_code, Resource.status == "active"))
    if resource is None:
        raise ValueError("application_resource_not_found")
    query = select(UserAccess).where(
        UserAccess.user_id == user_id,
        UserAccess.resource_id == resource.id,
        UserAccess.source_payment_id.is_(None),
    )
    if manual_only:
        query = query.where(UserAccess.source == "manual_admin")
    row = db.scalar(query.order_by(UserAccess.granted_at.desc()).limit(1))
    if row is None:
        db.add(UserAccess(user_id=user_id, resource_id=resource.id, source_payment_id=None,
                          source="manual_admin", granted_at=datetime.now(timezone.utc)))
    else:
        row.revoked_at = None
        row.paused_at = None
        row.expires_at = None


def _app_grants(db: Session, user_id: uuid.UUID, app_code: str):
    return list(db.execute(select(UserAccess, Resource.code)
        .join(Resource)
        .where(
            UserAccess.user_id == user_id,
            Resource.code.in_(APP_RESOURCES[app_code]),
            Resource.status == "active",
            UserAccess.revoked_at.is_(None),
            UserAccess.paused_at.is_(None),
            UserAccess.expires_at.is_(None) | (UserAccess.expires_at > datetime.now(timezone.utc)),
        )))


def _is_direct_manual_grant(grant: UserAccess, code: str, app_code: str) -> bool:
    return code == app_code and grant.source_payment_id is None and grant.source == "manual_admin"


def application_matrix_state(db: Session, user_id: uuid.UUID, app_code: str) -> dict:
    state = _resolve_application_access(db, user_id, app_code)
    automatic = state.pop("automatic_start_open")
    grants = _app_grants(db, user_id, app_code) if state["entitled"] else []
    return {
        **state,
        "can_clear_right": bool(grants) and all(_is_direct_manual_grant(grant, code, app_code) for grant, code in grants),
        "can_clear_start": bool(state["manual_start_open"] and not automatic),
    }


def set_application_matrix_cell(
    db: Session, user_id: uuid.UUID, app_code: str, *, level: int, enabled: bool, admin: str,
    commit: bool = True,
) -> None:
    current = application_matrix_state(db, user_id, app_code)
    if level == 2:
        if bool(current["start_open"]) == enabled:
            return
        if not enabled and not current["can_clear_start"]:
            raise ValueError("application_start_is_automatic")
        if enabled and app_code == "dqs":
            _check_dqs_legacy(db, user_id)
        set_manual_application_start(
            db, user_id, app_code, start_open=enabled, admin=admin, manual_grant_only=True, commit=commit,
        )
        return
    if bool(current["entitled"]) == enabled:
        return
    if enabled:
        if app_code == "dqs":
            _check_dqs_legacy(db, user_id)
        _grant_application_right(db, user_id, app_code)
    else:
        grants = _app_grants(db, user_id, app_code)
        if not grants or not all(_is_direct_manual_grant(grant, code, app_code) for grant, code in grants):
            raise ValueError("application_right_is_inherited")
        now = datetime.now(timezone.utc)
        for grant, _ in grants:
            grant.paused_at = now
        policy = db.scalar(select(UserApplicationPolicy).where(
            UserApplicationPolicy.user_id == user_id,
            UserApplicationPolicy.app_code == app_code,
        ))
        if policy is not None and policy.start_mode == "open":
            policy.start_mode = "auto"
            policy.source = "manual_admin"
    db.add(AdminAppEdit(
        admin_username=admin, target_user_id=user_id, app_code="crm",
        action="set_application_entitlement", details={"app_code": app_code, "entitled": enabled},
    ))
    if commit:
        db.commit()
    else:
        db.flush()


def _check_dqs_legacy(db: Session, user_id: uuid.UUID) -> None:
    active_codes = active_resource_codes(db, user_id)
    if "ACCESS_MASTERCLASS_LEGACY" in active_codes and "ACCESS_MASTERCLASS" not in active_codes:
        raise ValueError("application_requires_current_masterclass")


def set_manual_application_start(
    db: Session,
    user_id: uuid.UUID,
    app_code: str,
    *,
    start_open: bool,
    admin: str,
    manual_grant_only: bool = False,
    commit: bool = True,
) -> dict[str, bool | str]:
    """Set the reversible immediate-start override without withdrawing a right."""
    if app_code not in APP_CODES:
        raise ValueError("unknown_application")
    user = db.get(User, user_id)
    if user is None or user.merged_into_user_id is not None:
        raise ValueError("user_not_found")
    current = application_access_state(db, user_id, app_code)
    if start_open and not current["entitled"]:
        _grant_application_right(db, user_id, app_code, manual_only=manual_grant_only)
    policy = db.scalar(
        select(UserApplicationPolicy).where(
            UserApplicationPolicy.user_id == user_id,
            UserApplicationPolicy.app_code == app_code,
        )
    )
    if policy is None:
        policy = UserApplicationPolicy(
            user_id=user_id,
            app_code=app_code,
            start_mode="open" if start_open else "auto",
            source="manual_admin",
        )
        db.add(policy)
    else:
        policy.start_mode = "open" if start_open else "auto"
        policy.source = "manual_admin"
    db.add(AdminAppEdit(
        admin_username=admin,
        target_user_id=user_id,
        app_code="crm",
        action="set_application_start",
        details={"app_code": app_code, "start_open": start_open},
    ))
    if commit:
        db.commit()
    else:
        db.flush()
    return application_access_state(db, user_id, app_code)
