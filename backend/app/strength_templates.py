"""Template metadata and membership use the versioned StrengthState document."""
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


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
        color_index = item.get("color_index", (old or {}).get("color_index"))
        if color_index is not None:
            if type(color_index) is not int or not 0 <= color_index < 10:
                raise ValueError("INVALID_WORKOUT_TEMPLATE_COLOR")
            result[-1]["color_index"] = color_index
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
        if not future_workout(workout) or any(workout.get(key) is not None for key in (
            "timer_started_at", "actual_duration_minutes", "guided_opened_at", "guided_finished_at"
        )):
            continue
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

def valid_exercise_row(exercise: Any) -> bool:
    return (isinstance(exercise, dict) and isinstance(exercise.get("exercise_id"), str)
            and bool(exercise["exercise_id"].strip()) and isinstance(exercise.get("sets", []), list)
            and all(isinstance(row, dict) for row in exercise.get("sets", [])))


def future_workout(workout: dict) -> bool:
    """Only undated app plans with valid exercise identities can supply the queue."""
    exercises = workout.get("exercises", [])
    return (
        isinstance(exercises, list) and all(valid_exercise_row(exercise) for exercise in exercises)
        and not workout.get("date")
        and (workout.get("source") or "app") == "app"
        and not workout.get("date_unknown")
        and not any(
            row.get("completed") is True
            or any(row.get(key) not in (None, "") for key in ("fact_weight", "fact_reps", "rpe"))
            for exercise in workout.get("exercises", [])
            for row in exercise.get("sets", [])
        )
    )


def has_future_plan(exercise: dict) -> bool:
    return any(
        row.get(key) not in (None, "")
        for row in exercise.get("sets", [])
        for key in ("plan_weight", "plan_reps")
    )


# Detached plans have no workout assignment. They share the versioned account
# document with template settings, so a template edit and queue update commit together.
PLAN_QUEUE_SCOPE = "future_exercise_plans"


def queued_workout(workout: dict) -> bool:
    return future_workout(workout) and not any(workout.get(key) is not None for key in (
        "timer_started_at", "actual_duration_minutes", "guided_opened_at", "guided_finished_at"
    )) and workout.get("queued_plan") is True


def eligible_legacy_plan(workout: dict, workouts: list[dict]) -> bool:
    """Recognize only recent, nonempty legacy drafts on an explicit template edit."""
    if not future_workout(workout) or not any(has_future_plan(e) for e in workout.get("exercises", [])):
        return False
    if any(workout.get(key) is not None for key in (
        "timer_started_at", "actual_duration_minutes", "guided_opened_at", "guided_finished_at"
    )):
        return False
    recorded = [w for w in workouts if w.get("workout_type") == workout.get("workout_type")
                and (w.get("date") or not future_workout(w)) and w is not workout
                and not w.get("date_unknown") and w.get("source") != "model_example_at_owner_request"]
    last_number = max((int(w.get("session_number") or 0) for w in recorded), default=0)
    if workout.get("session_number") and last_number:
        return int(workout["session_number"]) > last_number
    if not recorded:
        return True
    newest = max(str(w.get("created_at") or w.get("date") or "") for w in recorded)
    return bool(workout.get("created_at") and str(workout["created_at"]) > newest)


def queue_plans(settings: list[dict]) -> list[dict]:
    return deepcopy(next((row.get("plans", []) for row in settings
                          if row.get("scope") == PLAN_QUEUE_SCOPE and not row.get("workout_type")), []))


def store_queue_plans(settings: list[dict], plans: list[dict]) -> list[dict]:
    return [row for row in settings if row.get("scope") != PLAN_QUEUE_SCOPE] + (
        [{"scope": PLAN_QUEUE_SCOPE, "plans": plans}] if plans else [])


def _note_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    import json
    return json.dumps(value, ensure_ascii=False)


def _merge_notes(*values: Any) -> str:
    return "\n".join(dict.fromkeys(text for value in values if (text := _note_text(value))))


def _plan_card(exercise: dict) -> dict:
    return {"exercise_id": str(exercise["exercise_id"]), "sets": deepcopy(exercise.get("sets", [])),
            "note": _note_text(exercise.get("note")), "coach_note": _note_text(exercise.get("coach_note")),
            **({"progression_evidence": exercise["progression_evidence"]} if exercise.get("progression_evidence") else {})}


def _blank_card(exercise: dict) -> dict:
    blank = {**exercise, "sets": [
        {"set_number": index, "role": row.get("role", "work"),
         "plan_weight": "", "plan_reps": "", "fact_weight": "", "fact_reps": "", "rpe": "", "completed": False}
        for index, row in enumerate(exercise.get("sets", []), 1)
    ]}
    blank.pop("progression_evidence", None)
    if has_future_plan(exercise):
        for key in ("note", "coach_note"):
            if key in blank:
                blank[key] = ""
    return blank


def _assign_notes(exercise: dict, local: dict, incoming: dict, deferred) -> None:
    for key in ("note", "coach_note"):
        merged = _merge_notes(local.get(key, ""), incoming.get(key, ""))
        if key == "coach_note" and len(merged) > 20000:
            # Keep the existing instruction intact and carry any surplus to the next slot.
            first = _note_text(local.get(key))
            cut = min(len(first), 20000) if first else 20000
            if cut < len(merged):
                deferred.append({"exercise_id": str(exercise["exercise_id"]), "sets": [],
                                 "note_only": True, "coach_note": merged[cut:].lstrip("\n")})
            merged = merged[:cut]
        if merged or key in exercise:
            exercise[key] = merged


def _apply_plan(exercise: dict, plan: dict, original: dict | None, deferred, *, fill_preview: bool) -> dict:
    note_source = exercise if original is None else original
    result = {**exercise, "sets": deepcopy(plan["sets"])}
    if original is not None and fill_preview:
        # The preview may complete holes, but never override a prescribed value
        # or transfer a suggestion to a different kind of set.
        for saved, proposed in zip(result["sets"], exercise.get("sets", [])):
            if (saved.get("role", "work") != proposed.get("role", "work")
                    or saved.get("set_number") != proposed.get("set_number")):
                continue
            for field in ("plan_weight", "plan_reps"):
                if saved.get(field) in ("", None) and proposed.get(field) not in ("", None):
                    saved[field] = proposed[field]
    _assign_notes(result, {} if has_future_plan(note_source) else note_source, plan, deferred)
    result.pop("progression_evidence", None)
    result.pop("plan_cleared", None)
    if plan.get("progression_evidence"):
        result["progression_evidence"] = plan["progression_evidence"]
    return result


def reconcile_exercise_queue(workouts: list[dict], detached: list[dict], *, before=None, after=None,
                             catalogue=None, priority_id=None, started_exercises=None, exercise_ids=(),
                             returned_id=None, fill_preview=False) -> tuple[list[dict], list[dict]]:
    """Allocate queued plans by exercise, preserving dated/factual records and manual composition.

    Membership changes are applied only to actual prepared, unstarted drafts.
    Detached surplus plans remain in their original per-exercise sequence.
    """
    from collections import defaultdict, deque

    previous = before or {}
    current = after or {}
    affected = set(exercise_ids)
    changed_types = {type_id for type_id in set(previous) | set(current)
                     if previous.get(type_id, []) != current.get(type_id, [])}
    for type_id in changed_types:
        affected.update(set(previous.get(type_id, [])) ^ set(current.get(type_id, [])))
    if priority_id is not None:
        affected.update(str(exercise["exercise_id"]) for exercise in started_exercises or [])
    adopted = []
    for workout in workouts:
        if changed_types and not workout.get("queued_plan") and eligible_legacy_plan(workout, workouts) and (
            int(workout.get("workout_type") or 0) in changed_types
            or any(str(e["exercise_id"]) in affected for e in workout.get("exercises", []))
        ):
            workout = {**workout, "queued_plan": True}
        adopted.append(workout)
    workouts = adopted
    pending = sorted((w for w in workouts if queued_workout(w)),
                     key=lambda w: (str(w.get("created_at") or ""), int(w.get("session_number") or 0)))
    pools = defaultdict(deque)
    notes = defaultdict(deque)
    plan_sources = sorted(pending, key=lambda workout: str(workout["session_id"]) != str(returned_id)) if returned_id else pending
    for workout in plan_sources:
        for exercise in workout.get("exercises", []):
            code = str(exercise["exercise_id"])
            type_id = int(workout.get("workout_type") or 0)
            if has_future_plan(exercise):
                pools[code].append(_plan_card(exercise))
            elif (code in previous.get(type_id, []) and code not in current.get(type_id, [])
                  and (exercise.get("note") or exercise.get("coach_note"))):
                notes[code].append({**_plan_card(exercise), "note_only": True})
    for plan in detached:
        (notes if plan.get("note_only") else pools)[str(plan["exercise_id"])].append(deepcopy(plan))

    names = {str(item["exercise_id"]): item["exercise_name"] for item in (catalogue or [])}
    # Keep untouched exercises and historical workouts byte-for-byte unchanged.
    by_id = {}
    for workout in pending:
        type_id = int(workout.get("workout_type") or 0)
        existing = {str(e["exercise_id"]): e for e in workout.get("exercises", [])}
        if workout.get("session_id") == priority_id:
            exercises = deepcopy(started_exercises or [])
        elif type_id in current and previous.get(type_id, []) != current[type_id]:
            order = [code for code in current[type_id] if code not in workout.get("removed_exercise_ids", [])]
            order += [code for code in existing if code not in previous.get(type_id, []) and code not in order]
            exercises = []
            for code in order:
                source = existing.get(code)
                if source is None:
                    # Inherit the available plan's set shape; absent history defaults to four work sets.
                    source = {"exercise_id": code, "exercise_name": names.get(code, code), "note": "",
                              "sets": deepcopy(pools[code][0]["sets"]) if pools[code] else [
                                  {"set_number": n, "role": "work"} for n in range(1, 5)]}
                    source = _blank_card(source)
                exercises.append(source)
            exercises = [{**exercise, "sort_order": number} for number, exercise in enumerate(exercises, 1)]
        else:
            exercises = list(existing.values())
        by_id[str(workout["session_id"])] = {**workout, "exercises": exercises}

    ordered = list(by_id.values())
    if priority_id is not None:
        ordered.sort(key=lambda workout: str(workout["session_id"]) != str(priority_id))
    for workout in ordered:
        is_started = str(workout["session_id"]) == str(priority_id)
        original = next((w for w in pending if str(w["session_id"]) == str(priority_id)), {}) if is_started else {}
        original_cards = {str(e["exercise_id"]): e for e in original.get("exercises", [])}
        exercises = []
        for exercise in workout["exercises"]:
            code = str(exercise["exercise_id"])
            if code not in affected or (exercise.get("plan_cleared") is True and not has_future_plan(exercise)):
                exercises.append(exercise)
                continue
            plan = pools[code].popleft() if pools[code] else None
            if plan is not None:
                exercise = _apply_plan(exercise, plan, original_cards.get(code, {}) if is_started else None,
                                       notes[code], fill_preview=fill_preview)
            elif not is_started:
                exercise = _blank_card(exercise)
            if notes[code]:
                extra = notes[code].popleft()
                exercise = {**exercise}
                _assign_notes(exercise, exercise, extra, notes[code])
            # Started exercises with no queued plan keep the client's calculated plan.
            exercises.append(exercise)
        workout["exercises"] = exercises
    remainder = [plan for code, plans in pools.items() for plan in plans if code in affected]
    remainder += [plan for code, plans in notes.items() for plan in plans if code in affected]
    remainder += [deepcopy(plan) for plan in detached if str(plan["exercise_id"]) not in affected]
    return [by_id.get(str(workout.get("session_id")), workout) for workout in workouts], remainder


def take_future_plans(workouts: list[dict], draft: dict, catalogue: list[dict], workout_type: int) -> tuple[list[dict], list[dict]]:
    """Consume one queued plan for each exercise of the chosen workout."""
    future = sorted(
        (workout for workout in workouts if future_workout(workout) and workout.get("queued_plan") is not True),
        key=lambda workout: (str(workout.get("created_at") or ""), int(workout.get("session_number") or 0)),
    )
    wanted = {str(item["exercise_id"]): item for item in catalogue if item["active"] and item.get("catalog_active") is not False}
    same_template = int(draft.get("workout_type") or 0) == workout_type
    original = {str(exercise["exercise_id"]): exercise for exercise in draft.get("exercises", [])}
    if same_template:
        for exercise_id in draft.get("removed_exercise_ids", []):
            wanted.pop(exercise_id, None)

    chosen = {}
    taken: dict[str, set[str]] = {}
    for workout in future:
        for exercise in workout.get("exercises", []):
            exercise_id = str(exercise.get("exercise_id"))
            if exercise_id in wanted and exercise_id not in chosen and has_future_plan(exercise):
                chosen[exercise_id] = exercise
                taken.setdefault(str(workout["session_id"]), set()).add(exercise_id)

    previous_sets: dict[str, list[dict]] = {}
    for workout in sorted(workouts, key=lambda workout: int(workout.get("session_number") or 0), reverse=True):
        if not workout.get("date"):
            continue
        for exercise in workout.get("exercises", []):
            if exercise.get("sets"):
                previous_sets.setdefault(str(exercise.get("exercise_id")), exercise["sets"])

    dated = []
    for order, (exercise_id, item) in enumerate(wanted.items(), 1):
        previous = original.get(exercise_id)
        exercise = chosen.get(exercise_id)
        if previous is not None and not has_future_plan(previous):
            if exercise is None:
                exercise = previous
            if exercise is previous or not (previous.get("note") or previous.get("coach_note")):
                # The selected slot is consumed even when its plan comes from an earlier draft.
                taken.setdefault(str(draft["session_id"]), set()).add(exercise_id)
        if exercise is None:
            roles = previous_sets.get(exercise_id) or [{}] * 4
            exercise = {
                "exercise_id": exercise_id, "exercise_name": item["exercise_name"],
                "sets": [{"set_number": index, "role": "warmup" if row.get("role") == "warmup" else "work"}
                         for index, row in enumerate(roles, 1)],
            }
        dated.append({**deepcopy(exercise), "sort_order": order})

    remaining = []
    for workout in workouts:
        consumed = taken.get(str(workout["session_id"]))
        if workout is not draft and not consumed:
            remaining.append(workout)
            continue
        pending = [
            exercise for exercise in workout.get("exercises", [])
            if str(exercise.get("exercise_id")) not in (consumed or ())
        ]
        markers = workout.get("removed_exercise_ids") or []
        if workout is draft and same_template:
            markers = []
        if pending or markers:
            residual = {**workout, "exercises": pending, "removed_exercise_ids": markers}
            if workout is draft:
                residual.update(session_id=str(uuid4()), session_number=None)
            remaining.append(residual)
    return dated, remaining
def workout_status(exercises: list[dict]) -> str:
    return "filled" if any(row.get("rpe") not in (None, "")
                           for exercise in exercises for row in exercise.get("sets", [])) else "planned"


def move_session_exercise(workouts: list[dict], source_id: str, target_id: str,
                          exercise_id: str, *, can_coach: bool = False) -> tuple[list[dict], dict]:
    if not source_id or not target_id or source_id == target_id or not exercise_id:
        raise ValueError("INVALID_SESSION")
    by_id = {str(workout.get("session_id")): workout for workout in workouts}
    source, target = by_id.get(source_id), by_id.get(target_id)
    if source is None or target is None or not target.get("date"):
        raise ValueError("Выберите сохранённую тренировку с датой")
    source_exercises, target_exercises = source.get("exercises", []), target.get("exercises", [])
    exercise = next((item for item in source_exercises if item.get("exercise_id") == exercise_id), None)
    if exercise is None:
        raise ValueError("Упражнение уже отсутствует в исходной тренировке")
    if not can_coach and (exercise.get("coach_note") or exercise.get("progression_evidence")):
        raise ValueError("Упражнение с данными тренера может перенести только тренер")
    if any(item.get("exercise_id") == exercise_id for item in target_exercises):
        raise ValueError("В выбранной тренировке это упражнение уже есть")

    updated_source = {
        **source,
        "exercises": [item for item in source_exercises if item is not exercise],
        "removed_exercise_ids": list(dict.fromkeys([*source.get("removed_exercise_ids", []), exercise_id])),
    }
    updated_target = {
        **target,
        "exercises": [*target_exercises, {**exercise, "sort_order": max(
            (int(item.get("sort_order") or 0) for item in target_exercises), default=0) + 1}],
        "removed_exercise_ids": [item for item in target.get("removed_exercise_ids", []) if item != exercise_id],
    }
    now = datetime.now(timezone.utc).isoformat()
    for workout in (updated_source, updated_target):
        workout.update(status=workout_status(workout["exercises"]), updated_at=now)
    updated = {source_id: updated_source, target_id: updated_target}
    return [updated.get(str(workout.get("session_id")), workout) for workout in workouts], updated_source
