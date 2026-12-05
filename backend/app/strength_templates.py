"""Template metadata and membership use the versioned StrengthState document."""
from typing import Any


def normalize_templates(incoming: Any, previous: list[dict], workouts: list[dict], restore_ids: Any = None) -> list[dict]:
    if not isinstance(incoming, list) or not incoming or len(incoming) > 100:
        raise ValueError("INVALID_WORKOUT_TEMPLATES")
    previous_by_id = {int(item["workout_type"]): item for item in previous}
    restore_ids = [] if restore_ids is None else restore_ids
    if (not isinstance(restore_ids, list) or len(restore_ids) > 100
            or any(type(i) is not int or i < 1 or i > 1_000_000 for i in restore_ids)):
        raise ValueError("INVALID_TEMPLATE_RESTORE")
    historical_ids = {int(item.get("workout_type") or 0) for item in workouts}
    seen: set[int] = set()
    result = []
    for index, item in enumerate(incoming, 1):
        if not isinstance(item, dict):
            raise ValueError("INVALID_WORKOUT_TEMPLATE")
        raw_id = item.get("workout_type")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id < 1 or raw_id > 1_000_000 or raw_id in seen:
            raise ValueError("INVALID_WORKOUT_TEMPLATE")
        title = str(item.get("title") or "").strip()
        if len(title) > 120:
            raise ValueError("INVALID_WORKOUT_TEMPLATE_TITLE")
        old = previous_by_id.get(raw_id)
        active = item.get("active") is not False
        hidden = item.get("hidden", (old or {}).get("hidden", False))
        if type(hidden) is not bool:
            raise ValueError("INVALID_WORKOUT_TEMPLATE_HIDDEN")
        if active and old and old.get("active") is False and raw_id not in restore_ids:
            raise ValueError("DELETED_WORKOUT_TEMPLATE")
        if active and old is None and raw_id in historical_ids:
            raise ValueError("WORKOUT_TEMPLATE_ID_IN_USE")
        seen.add(raw_id)
        result.append({"workout_type": raw_id, "title": title or f"Шаблон {raw_id}", "active": active, "sort_order": index})
        if hidden:
            result[-1]["hidden"] = True
    # Retain tombstones so deleted IDs cannot be silently reused by a later template.
    for template_id, item in previous_by_id.items():
        if template_id not in seen:
            result.append({**item, "active": False, "sort_order": len(result) + 1})
    return result


def template_exercise_settings(incoming: Any, templates: list[dict], catalog: list[dict], previous: list[dict]) -> list[dict]:
    """Replace the complete active board atomically, retaining catalog and history."""
    active_ids = {item["workout_type"] for item in templates if item.get("active") is not False}
    if not isinstance(incoming, list) or len(incoming) != len(active_ids):
        raise ValueError("INVALID_TEMPLATE_EXERCISES")
    known = {str(item["exercise_id"]): item for item in catalog}
    lists = {}
    for item in incoming:
        if not isinstance(item, dict):
            raise ValueError("INVALID_TEMPLATE_EXERCISES")
        template_id, ids = item.get("workout_type"), item.get("exercise_ids")
        if (type(template_id) is not int or template_id not in active_ids or template_id in lists
                or not isinstance(ids, list) or len(ids) > 250):
            raise ValueError("INVALID_TEMPLATE_EXERCISES")
        seen = set()
        for exercise_id in ids:
            if (not isinstance(exercise_id, str) or exercise_id not in known or exercise_id in seen
                    or known[exercise_id].get("catalog_active") is False):
                raise ValueError("INVALID_TEMPLATE_EXERCISE")
            seen.add(exercise_id)
        lists[template_id] = ids
    preserved = [item for item in previous if isinstance(item, dict) and
                 (item.get("scope") == "catalog" or int(item.get("workout_type") or 0) not in active_ids)]
    previous_by_key = {(int(item.get("workout_type") or 0), str(item.get("exercise_id") or "")): item
                       for item in previous if isinstance(item, dict) and item.get("scope") != "catalog"}
    for template_id, ids in lists.items():
        order = {exercise_id: index for index, exercise_id in enumerate(ids, 1)}
        for index, exercise_id in enumerate(known, len(ids) + 1):
            preserved.append({**previous_by_key.get((template_id, exercise_id), {}),
                              "workout_type": template_id, "exercise_id": exercise_id,
                              "active": exercise_id in order, "sort_order": order.get(exercise_id, index)})
    return preserved


def add_workout_exercises(workouts: list[dict], incoming: Any, catalog: list[dict]) -> list[dict]:
    """Append blank cards without rewriting existing sets, notes or session metadata."""
    if not isinstance(incoming, list) or len(incoming) > 10_000:
        raise ValueError("INVALID_WORKOUT_EXERCISE_ADDITIONS")
    budget = 20_000
    names = {item["exercise_id"]: item["exercise_name"] for item in catalog
             if item.get("catalog_active") is not False}
    by_id = {str(workout["session_id"]): dict(workout) for workout in workouts if workout.get("session_id")}
    for row in incoming:
        if not isinstance(row, dict):
            raise ValueError("INVALID_WORKOUT_EXERCISE_ADDITION")
        session_id, exercise_id, roles = row.get("session_id"), row.get("exercise_id"), row.get("roles")
        if (not isinstance(session_id, str) or not isinstance(exercise_id, str) or exercise_id not in names
                or not isinstance(roles, list) or not roles or len(roles) > min(250, budget)
                or any(role not in ("warmup", "work") for role in roles)):
            raise ValueError("INVALID_WORKOUT_EXERCISE_ADDITION")
        workout = by_id.get(session_id)
        if workout is None:
            raise ValueError("STRENGTH_SESSION_NOT_FOUND")
        exercises = workout.get("exercises", [])
        if any(exercise.get("exercise_id") == exercise_id for exercise in exercises):
            continue
        budget -= len(roles)
        sets = [{"set_number": number, "role": role, "plan_weight": "", "plan_reps": "",
                 "fact_weight": "", "fact_reps": "", "rpe": "", "completed": False}
                for number, role in enumerate(roles, 1)]
        if "removed_exercise_ids" in workout:
            workout["removed_exercise_ids"] = [code for code in workout["removed_exercise_ids"] if code != exercise_id]
        workout["exercises"] = [*exercises, {"exercise_id": exercise_id, "exercise_name": names[exercise_id],
                                            "sort_order": len(exercises) + 1, "note": "", "sets": sets}]
    return [by_id.get(str(workout.get("session_id")), workout) for workout in workouts]
