from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.app_service import AppAccessError, require_user_resource
from app.application_access_service import application_access_state
from app.models import MetabolismState, User
from app.questionnaire_person_service import person_parameters

BASAL_FIELDS = ("gender", "age", "height", "weight", "fat_percent", "basal_adjustment")


def metabolism_is_unlocked(db: Session, user_id: uuid.UUID) -> bool:
    return bool(application_access_state(db, user_id, "metabolism")["start_open"])


def require_metabolism_user(db: Session, user: User) -> User:
    require_user_resource(db, user, ("metabolism", "ACCESS_CALORIES", "ACCESS_CALORIES_LEGACY"))
    if not metabolism_is_unlocked(db, user.id):
        raise AppAccessError("Калькулятор откроется после нужного этапа курса")
    return user


def saved_basal_profile(db: Session, user_id: uuid.UUID) -> dict | None:
    state = db.scalar(select(MetabolismState).where(MetabolismState.user_id == user_id))
    if state is None:
        return None
    active = (state.variants or {}).get(str(state.active_variant), {})
    if not isinstance(active, dict):
        return None
    defaults = person_parameters(db, user_id)
    return {
        key: active[key] if active.get(key) not in ("", None) else defaults.get(key)
        for key in BASAL_FIELDS
    }
