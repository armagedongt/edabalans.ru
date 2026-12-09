"""Recorded course progress for the admin board; this path never starts a course."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access_service import course_start_is_open, course_waits_for_consultation
from app.calorie_course_material_service import publication_status
from app.calorie_course_routes import (
    DOCUMENT_KEY as CALORIES, RESOURCE_CODE as CALORIE_RIGHT, course_payload,
)
from app.calorie_course_service import course_context as calorie_context
from app.course_access_service import active_resource_codes, course_entry_unlocked
from app.course_structure_service import DOCUMENT_KEY as MASTERCLASS
from app.legacy_course_access import course_resource
from app.managed_documents import active_document
from app.masterclass_routes import purchased_group_start
from app.models import CourseStageProgress, CourseStepProgress, User
from app.recipe_course_service import (
    COURSE_CODE as RECIPES, RESOURCE_CODE as RECIPE_RIGHT, course_manifest,
)


def _utc(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _date(value):
    return _utc(value).isoformat() if value is not None else None


def _calorie_stages(db, user, now, dates, can_enter):
    context = calorie_context(db)
    if can_enter:
        can_enter = publication_status(db)["ready"]
    stages = []
    for row in course_payload(db, user, now, context)["days"]:
        number = row["number"]
        structure = context.stages[number]
        opened_at = row["first_opened_at"]
        completed_at = row["completed_at"]
        state = "locked"
        if completed_at:
            state = "complete"
        elif opened_at:
            state = "late" if now - datetime.fromisoformat(opened_at) >= timedelta(hours=48) else "started"
        elif can_enter and row["can_open"]:
            state = "open"
        items = [
            {"title": step["title"], "marked_at": _date(dates.get((number, index)))}
            for index, step in enumerate(structure["steps"])
            if step.get("title") and not step.get("hidden")
        ]
        if state in {"locked", "open"} and any(item["marked_at"] for item in items):
            state = "started"
        stages.append({
            "number": number, "title": structure["title"], "state": state,
            "opened_at": opened_at, "completed_at": completed_at, "items": items,
        })
    return {"code": CALORIES, "title": context.manifest["title"], "unit": "Этап", "steps": stages}


def _recipe_groups(db, dates, can_enter):
    manifest = course_manifest(db)
    groups = []
    for group in manifest["days"]:
        required = []
        recorded = []
        items = []
        for index, step in enumerate(group["steps"]):
            if step["locked"] or step.get("nested"):
                continue
            marked_at = _date(dates.get((group["progressNumber"], index)))
            if marked_at:
                recorded.append(marked_at)
            if step["required"]:
                required.append(marked_at)
            items.append({"title": step["title"], "marked_at": marked_at})
        state = "open" if can_enter and items else "locked"
        if required and all(required):
            state = "complete"
        elif recorded:
            state = "started"
        groups.append({
            "number": group["number"], "title": group["title"], "state": state,
            "last_marked_at": max(recorded, default=None), "items": items,
        })
    return {"code": RECIPES, "title": manifest["title"], "unit": "Раздел", "steps": groups}


def board_course_history(db: Session, user: User, now: datetime) -> list[dict]:
    active = active_resource_codes(db, user.id)
    marks: dict[str, dict[tuple[int, int], datetime]] = {CALORIES: {}, RECIPES: {}}
    for row in db.scalars(select(CourseStepProgress).where(
        CourseStepProgress.user_id == user.id,
        CourseStepProgress.course_code.in_(marks),
    )):
        marks[row.course_code][row.stage_number, row.step_index] = row.completed_at
    has_calorie_stages = db.scalar(select(CourseStageProgress.id).where(
        CourseStageProgress.user_id == user.id, CourseStageProgress.course_code == CALORIES,
    ).limit(1)) is not None
    has_calorie_right = course_resource(active, CALORIE_RIGHT) in active
    has_recipe_right = RECIPE_RIGHT in active
    courses = []
    # Do not call helpers that seed missing documents on an admin read.
    has_catalog = active_document(db, "product-catalog", "core") is not None
    if has_calorie_right or has_calorie_stages or marks[CALORIES]:
        if has_catalog and active_document(db, "course-structure", CALORIES) is not None:
            allowed = (
                has_calorie_right and not course_waits_for_consultation(db, user.id, CALORIE_RIGHT)
                and course_entry_unlocked(db, user.id, CALORIE_RIGHT)
            )
            courses.append(_calorie_stages(db, user, now, marks[CALORIES], allowed))
        else:
            courses.append({"code": CALORIES, "unavailable": True})
    if has_recipe_right or marks[RECIPES]:
        if has_catalog and active_document(db, "course-structure", MASTERCLASS) is not None:
            group_start = purchased_group_start(db, user.id, now, (RECIPE_RIGHT,)) if has_recipe_right else None
            allowed = has_recipe_right and (group_start is None or group_start <= now)
            allowed = allowed and course_start_is_open(db, user.id, RECIPE_RIGHT)
            courses.append(_recipe_groups(db, marks[RECIPES], allowed))
        else:
            courses.append({"code": RECIPES, "unavailable": True})
    return courses
