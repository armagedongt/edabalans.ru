"""Scoped client-app management through the owner's native account session."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBasicCredentials
from sqlalchemy import String, case, cast, func, literal, or_, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, native_session_actor, primary_email
from app.auth import admin_identity, security, session_admin
from app.database import get_db
from app.models import DqsState, ManagedDocumentVersion, MessengerAccount, MetabolismState, StrengthState, TelegramTrackingEvent, User, UserEmail
from app.managed_documents import active_document, document_hash, publish_document

OWNER_EMAIL = ACCOUNT_MANAGER_EMAIL
FAVORITES_DOCUMENT = "application-client-favorites"


def favorites_owner(db: Session, request: Request) -> User:
    from app.account_auth_routes import ACCOUNT_VIEW_HEADER

    if request.headers.get(ACCOUNT_VIEW_HEADER):
        raise HTTPException(403, "Избранное доступно только в собственном аккаунте")
    origin = request.headers.get("origin")
    if origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.url.scheme, request.url.netloc):
        raise HTTPException(403, "Недопустимый источник запроса")
    # Native owner and the existing administrator use the same owner's preferences.
    owner = db.scalar(select(User).join(UserEmail).where(UserEmail.email_normalized == OWNER_EMAIL))
    if owner is None:
        raise HTTPException(404, "Аккаунт владельца не найден")
    return owner


def client_favorites(db: Session, owner: User, app_code: str) -> dict:
    document = active_document(db, FAVORITES_DOCUMENT, f"{owner.id}:{app_code}")
    return {"ok": True, "favorite_ids": document.payload["favorite_ids"] if document else [],
            "version": document.version_no if document else 0}


def change_client_favorites(db: Session, owner: User, app_code: str, manager: str, *,
                            user_id: uuid.UUID | None, favorite: bool | None, import_ids: list[uuid.UUID]) -> dict:
    if (user_id is None) != (favorite is None) or (user_id is not None and import_ids):
        raise HTTPException(422, "Укажите клиента и действие либо список для переноса")
    if user_id is None and not import_ids:
        raise HTTPException(422, "Список для переноса пуст")
    # Serialize per-item changes and first creation across devices without replacing stale lists.
    db.scalar(select(User).where(User.id == owner.id).with_for_update())
    key = f"{owner.id}:{app_code}"
    current = active_document(db, FAVORITES_DOCUMENT, key)
    ids = list(current.payload["favorite_ids"]) if current else []
    incoming = import_ids if user_id is None else [user_id]
    valid = set(db.scalars(select(User.id).where(User.id.in_(incoming), User.merged_into_user_id.is_(None))))
    if user_id is not None and user_id not in valid:
        raise HTTPException(404, "Клиент не найден")
    for candidate in incoming:
        value = str(candidate)
        if candidate not in valid:
            continue
        if favorite is False:
            ids = [item for item in ids if item != value]
        elif value not in ids:
            ids.append(value)
    if len(ids) > 100:
        raise HTTPException(422, "В избранном уже 100 клиентов")
    payload = {"favorite_ids": ids}
    if current:
        document = publish_document(db, document_type=FAVORITES_DOCUMENT, document_key=key,
                                    schema_version=1, payload=payload, expected_version=current.version_no,
                                    admin=manager, commit=False)
    else:
        document = ManagedDocumentVersion(document_type=FAVORITES_DOCUMENT, document_key=key,
                                          schema_version=1, version_no=1, payload=payload,
                                          content_hash=document_hash(payload), created_by=manager, is_active=True)
        db.add(document)
    db.commit()
    return {"ok": True, "favorite_ids": ids, "version": document.version_no}


def strength_client_summaries(db: Session) -> dict:
    summaries = {}
    def present(value):
        return value not in (None, "")
    for user_id, workouts in db.execute(select(StrengthState.user_id, StrengthState.workouts)):
        planned, performed, recorded, last_date = False, False, False, None
        for workout in workouts or []:
            if str(workout.get("source") or "").startswith("model_example"):
                continue
            recorded |= bool(workout.get("date") or workout.get("exercises") or workout.get("removed_exercise_ids"))
            fact_here = False
            for exercise in workout.get("exercises", []):
                for row in exercise.get("sets", []):
                    planned |= present(row.get("plan_weight")) or present(row.get("plan_reps"))
                    try:
                        fact_here |= float(row.get("fact_reps") or 0) > 0
                    except (TypeError, ValueError):
                        pass
            performed |= fact_here
            if fact_here and workout.get("date"):
                try:
                    value = date.fromisoformat(workout["date"]).isoformat()
                    last_date = max(last_date or value, value)
                except (TypeError, ValueError):
                    pass
        summaries[user_id] = {"has_plan": planned, "has_fact": performed, "has_record": recorded, "last_workout_date": last_date}
    return summaries


def application_manager(request: Request, db: Session) -> str | None:
    admin = session_admin(request)
    if admin:
        return admin
    user = native_session_actor(request, db)
    if user is None or primary_email(db, user.id) != OWNER_EMAIL:
        return None
    if request.method == "GET" and request.url.path == "/api/apps/strength" and request.query_params.get("action") not in {"ping", "openUser", "getWorkout", "getWorkoutEnergy", "getStats", "messengerState"}:
        raise HTTPException(405, "Изменения клиента принимаются только через POST", headers={"Allow": "POST"})
    # This grants app management only, never a general CRM/admin session.
    origin = request.headers.get("origin")
    if origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.url.scheme, request.url.netloc):
        raise HTTPException(403, "Недопустимый источник запроса")
    return f"account:{user.id}"


def require_application_manager(request: Request, db: Session = Depends(get_db),
                                credentials: Annotated[HTTPBasicCredentials | None, Depends(security)] = None) -> str:
    manager = admin_identity(request, credentials) or application_manager(request, db)
    if not manager:
        raise HTTPException(401, "Требуется вход владельца приложения или администратора",
                            headers={"WWW-Authenticate": 'Basic realm="Edabalans CRM"'})
    return manager


def managed_user(db: Session, user_id: str | uuid.UUID) -> User:
    try:
        key = uuid.UUID(str(user_id))
    except ValueError:
        raise HTTPException(422, "Некорректный идентификатор клиента") from None
    user = db.get(User, key)
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(404, "Клиент не найден")
    return user


def client_identity(db: Session, user: User, *, include_telegram: bool = False) -> dict:
    if not include_telegram:
        return {"user_id": str(user.id), "display_name": user.display_name or "", "email": primary_email(db, user.id)}
    name = (user.display_name or "").strip()
    email = primary_email(db, user.id)
    if email and name.casefold() == email.casefold():
        name = ""
    username = None
    if not name:
        username = db.scalar(
            select(MessengerAccount.username)
            .where(
                MessengerAccount.user_id == user.id, MessengerAccount.platform == "telegram",
                MessengerAccount.username.is_not(None),
            )
            .order_by(MessengerAccount.is_preferred.desc(), MessengerAccount.id)
            .limit(1)
        )
    return {
        "user_id": str(user.id), "display_name": name, "email": email,
        "telegram_username": f"@{username.lstrip('@')}" if username else None,
    }


def record_application_open(db: Session, user_id: uuid.UUID, app_code: str) -> None:
    """Keep one operational usage summary in the existing shared journey store."""
    key = f"application_activity:{user_id}:{app_code}"
    now = datetime.now(timezone.utc)
    row = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.deduplication_key == key).with_for_update())
    if row is None:
        try:
            with db.begin_nested():
                db.add(TelegramTrackingEvent(user_id=user_id, event_type="application_activity",
                    deduplication_key=key, occurred_at=now,
                    metadata_json={"app_code": app_code, "first_opened_at": now.isoformat()}))
                db.flush()
            return
        except IntegrityError:
            row = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.deduplication_key == key).with_for_update())
            if row is None:
                raise
    row.occurred_at = now


def _activity_query(app_code: str):
    event = TelegramTrackingEvent
    codes = ("dqs", "strength", "metabolism") if app_code == "dashboard" else (app_code,)
    first = func.replace(func.coalesce(event.metadata_json["first_opened_at"].as_string(), cast(event.occurred_at, String)), " ", "T")
    summaries = select(event.user_id.label("user_id"), first.label("first_opened_at"), event.occurred_at.label("last_opened_at")).where(
        event.event_type == "application_activity", event.metadata_json["app_code"].as_string().in_(codes))
    # Historical page URLs cannot distinguish denied or managed visits after query removal.
    sources = [summaries]
    for code in codes:
        state = {"dqs": DqsState, "strength": StrengthState, "metabolism": MetabolismState}.get(code)
        if state is not None:
            sources.append(select(state.user_id.label("user_id"), func.replace(cast(state.created_at, String), " ", "T").label("first_opened_at"), state.created_at.label("last_opened_at")).where(state.source == "app"))
    history = union_all(*sources).subquery()
    return select(history.c.user_id, func.min(history.c.first_opened_at).label("first_opened_at"),
                  func.max(history.c.last_opened_at).label("last_opened_at")).group_by(history.c.user_id).subquery()


def client_directory(db: Session, q: str, offset: int, *, app_code: str = "account", scope: str = "all", favorite_ids: list[uuid.UUID] | None = None, include_without_email: bool = False) -> dict:
    activity = _activity_query(app_code)
    favorites = favorite_ids or []
    training = strength_client_summaries(db) if app_code == "strength" else {}
    query = select(User, activity.c.first_opened_at, activity.c.last_opened_at).outerjoin(activity, activity.c.user_id == User.id).where(
        User.merged_into_user_id.is_(None),
    )
    if not include_without_email:
        query = query.where(User.id.in_(select(UserEmail.user_id).where(UserEmail.email_normalized != "")))
    if scope != "all":
        used = (User.id.in_([uid for uid, value in training.items() if value["has_record"]])
                if app_code == "strength" and scope == "used" else activity.c.first_opened_at.is_not(None))
        if scope == "active":
            used = used & (activity.c.last_opened_at >= datetime.now(timezone.utc) - timedelta(days=30))
        query = query.where(or_(User.id.in_(favorites), used))
    if q.strip():
        term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        emails = select(UserEmail.user_id).where(UserEmail.email_normalized.ilike(f"%{term}%", escape="\\"))
        query = query.where(or_(User.display_name.ilike(f"%{term}%", escape="\\"), User.id.in_(emails)))
    workout_order = case(*[(User.id == uid, value["last_workout_date"]) for uid, value in training.items()], else_=None) if training else literal(None, String)
    rows = db.execute(query.order_by(case((User.id.in_(favorites), 0), else_=1), workout_order.desc().nullslast(),
        activity.c.last_opened_at.desc().nullslast(), User.display_name, User.id).offset(offset).limit(101)).all()
    result = []
    def stamp(value):
        if value is None:
            return None
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).isoformat()
    for user, first, last in rows[:100]:
        result.append({**client_identity(db, user), **training.get(user.id, {}), "has_opened_app": first is not None,
            "first_opened_at": stamp(first), "last_opened_at": stamp(last)})
    return {"ok": True, "users": result, "more": len(rows) > 100}
