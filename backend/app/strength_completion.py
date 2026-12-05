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


def workout_complete(workout: dict) -> bool:
    if not workout.get("date"):
        return False
    rows = [row for ex in workout.get("exercises", []) for row in ex.get("sets", [])
            if row.get("role", "work") != "warmup"]
    if not rows:
        return False
    for row in rows:
        try:
            weight, reps = float(row["fact_weight"]), float(row["fact_reps"])
        except (KeyError, TypeError, ValueError):
            return False
        if not math.isfinite(weight) or not math.isfinite(reps) or weight < 0 or reps <= 0:
            return False
    return True


def has_logged_fact(workout: dict) -> bool:
    for exercise in workout.get("exercises", []):
        for row in exercise.get("sets", []):
            try:
                reps = float(row.get("fact_reps"))
            except (TypeError, ValueError):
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


def record_client_completion(db, user, state, previous: dict | None, workout: dict) -> None:
    if workout.get("source") != "app" or not has_logged_fact(workout) or (previous and workout_complete(previous)):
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
    if not workout_complete(workout):
        return
    key = f"strength_completed:{session_identity}"
    if db.scalar(select(TelegramTrackingEvent.id).where(TelegramTrackingEvent.deduplication_key == key)):
        return
    title = next((str(t["title"]) for t in state.workout_types or []
                  if t.get("workout_type") == workout.get("workout_type")),
                 f"Шаблон {workout.get('workout_type')}")
    facts = {"app_code": "strength", "session_id": workout["session_id"],
             "session_number": workout["session_number"], "workout_date": workout["date"],
             "template_title": title, "client_name": user.display_name or "Без имени",
             "started_at": started_at.isoformat() if started_at else None,
             "completed_at": now.isoformat(), "completion_basis": "client_saved_all_working_sets"}
    db.add(TelegramTrackingEvent(user_id=user.id, event_type=KIND, deduplication_key=key,
                                occurred_at=now, metadata_json=facts))
    message = format_completion_message(user.id, facts["client_name"], str(facts["workout_date"]), title, started_at)
    db.add(MasterclassNotification(user_id=user.id, notification_kind=KIND,
                                  deduplication_key=key, due_at=now,
                                  expires_at=now + timedelta(days=7),
                                  payload={**facts, "message_text": message}, status="pending"))
