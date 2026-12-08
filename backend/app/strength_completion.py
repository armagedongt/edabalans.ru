"""Client completion facts and owner alerts in the existing journey/outbox stores."""
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
import math

from sqlalchemy import select

from app.models import MasterclassNotification, TelegramTrackingEvent
from app.site_links import public_site_origin

KIND = "strength_workout_completed"
START_KIND = "strength_workout_started"
MOSCOW = ZoneInfo("Europe/Moscow")
MINIMUM_WORKING_FACTS = 3
NOTIFICATION_DELAY = timedelta(hours=1)
COMPLETION_BASIS = "client_saved_three_working_facts"
INCOMPLETE_STATUS = "suppressed"


def working_fact_count(workout: dict) -> int:
    count = 0
    for exercise in workout.get("exercises", []):
        for row in exercise.get("sets", []):
            if row.get("role") == "warmup":
                continue
            try:
                weight, reps = float(row["fact_weight"]), float(row["fact_reps"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(weight) and math.isfinite(reps) and weight >= 0 and reps > 0:
                count += 1
    return count


def has_logged_fact(workout: dict) -> bool:
    for exercise in workout.get("exercises", []):
        for row in exercise.get("sets", []):
            try:
                reps = float(row.get("fact_reps"))
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(reps) and reps > 0:
                return True
    return False


def format_completion_message(user_id, name: str, workout_date: str, template: str,
                              started_at: datetime | None) -> str:
    try:
        displayed_date = date.fromisoformat(workout_date).strftime("%d.%m.%Y")
    except ValueError:
        displayed_date = "дата не распознана"
    url = f"{public_site_origin()}/training?{urlencode({'app_user': str(user_id)})}"
    lines = ["<b>Потренил:</b>", f"<b>{escape(name[:300])}</b>: {escape(template[:300])}", "", displayed_date]
    if started_at:
        start = started_at.astimezone(MOSCOW)
        label = f"{start:%H:%M} МСК" if start.date().isoformat() == workout_date else f"{start:%d.%m.%Y, %H:%M} МСК"
        lines.append(label)
    lines.extend(["", f'<a href="{escape(url, quote=True)}">Открыть тренировки клиента</a>'])
    return "\n".join(lines)


def refresh_alert_date(alert, user_id, workout_date: str) -> None:
    payload = alert.payload
    if payload["workout_date"] != workout_date:
        started_at = datetime.fromisoformat(payload["started_at"]) if payload["started_at"] else None
        message = format_completion_message(user_id, payload["client_name"], workout_date,
                                            payload["template_title"], started_at)
        alert.payload = {**payload, "workout_date": workout_date, "message_text": message}


def reconcile_pending_alert(db, user_id, session_id: str, workout: dict | None = None, *,
                            date_changed: bool = False) -> None:
    workout_date = workout.get("date") if workout else None
    eligible = workout_date and working_fact_count(workout) >= MINIMUM_WORKING_FACTS
    if eligible and not date_changed:
        return
    key = f"strength_completed:{user_id}:{session_id}"
    alert = db.scalar(select(MasterclassNotification).where(
        MasterclassNotification.deduplication_key == key,
        MasterclassNotification.status == "pending",
    ))
    if alert and alert.payload.get("completion_basis") == COMPLETION_BASIS:
        if eligible:
            refresh_alert_date(alert, user_id, workout_date)
        else:
            alert.status = INCOMPLETE_STATUS


def record_client_completion(db, user, state, previous: dict | None, workout: dict) -> None:
    if workout.get("source") != "app" or not workout.get("date") or not has_logged_fact(workout):
        return
    if previous and working_fact_count(previous) >= MINIMUM_WORKING_FACTS:
        return
    now = datetime.now(timezone.utc)
    session_identity = f"{user.id}:{workout['session_id']}"
    start_key = f"strength_started:{session_identity}"
    started_at = db.scalar(select(TelegramTrackingEvent.occurred_at).where(
        TelegramTrackingEvent.deduplication_key == start_key))
    if started_at is not None and started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if started_at is None and (not previous or not has_logged_fact(previous)):
        started_at = now
        db.add(TelegramTrackingEvent(user_id=user.id, event_type=START_KIND, deduplication_key=start_key,
                                     occurred_at=now, metadata_json={"app_code": "strength", "session_id": workout["session_id"]}))
    if working_fact_count(workout) < MINIMUM_WORKING_FACTS:
        return
    key = f"strength_completed:{session_identity}"
    if db.scalar(select(TelegramTrackingEvent.id).where(TelegramTrackingEvent.deduplication_key == key)):
        alert = db.scalar(select(MasterclassNotification).where(
            MasterclassNotification.deduplication_key == key,
            MasterclassNotification.status == INCOMPLETE_STATUS,
        ))
        if alert and alert.payload.get("completion_basis") == COMPLETION_BASIS:
            refresh_alert_date(alert, user.id, workout["date"])
            alert.status = "pending"
            alert.due_at = now + NOTIFICATION_DELAY
            alert.expires_at = now + timedelta(days=7)
        return
    title = next((str(t["title"]) for t in state.workout_types or []
                  if t.get("workout_type") == workout.get("workout_type")),
                 f"Шаблон {workout.get('workout_type')}")
    facts = {"app_code": "strength", "session_id": workout["session_id"],
             "session_number": workout["session_number"], "workout_date": workout["date"],
             "template_title": title, "client_name": user.display_name or "Без имени",
             "started_at": started_at.isoformat() if started_at else None,
             "completed_at": now.isoformat(), "completion_basis": COMPLETION_BASIS}
    db.add(TelegramTrackingEvent(user_id=user.id, event_type=KIND, deduplication_key=key,
                                occurred_at=now, metadata_json=facts))
    message = format_completion_message(user.id, facts["client_name"], str(facts["workout_date"]), title, started_at)
    db.add(MasterclassNotification(user_id=user.id, notification_kind=KIND,
                                  deduplication_key=key, due_at=now + NOTIFICATION_DELAY,
                                  expires_at=now + timedelta(days=7),
                                  payload={**facts, "message_text": message}, status="pending"))
