import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.calorie_course_service import course_context as calories_context
from app.client_board_course_progress import board_course_history
from app.course_structure_service import course_context
from app.database import Base
from app.main import app
from app.models import (
    CourseEvent, CourseStageProgress, CourseStepProgress, ManagedDocumentVersion, Resource, User, UserAccess, UserCoursePolicy,
)


def test_board_reads_saved_stage_and_stable_recipe_positions(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    opened = now - timedelta(days=4)
    finished = opened + timedelta(hours=5)
    recipe_marked = finished + timedelta(days=1)
    manifest = {
        "title": "Система рецептов",
        "days": [
            {"number": 1, "progressNumber": 3, "title": "Все рецепты", "steps": [
                {"title": "Основная статья", "required": True, "locked": False},
                {"title": "Вложенная статья", "required": False, "locked": False, "nested": True},
                {"title": "Скрытая статья", "required": False, "locked": True},
            ]},
            {"number": 2, "progressNumber": 1, "title": "Организация питания", "steps": [
                {"title": "Следующая статья", "required": True, "locked": False},
            ]},
        ],
    }
    monkeypatch.setattr("app.client_board_course_progress.course_manifest", lambda _: manifest)
    monkeypatch.setattr("app.client_board_course_progress.publication_status", lambda _: {"ready": True})
    with Session(engine) as db:
        calories_context(db)
        course_context(db)
        user, newcomer = User(), User()
        access = Resource(code="ACCESS_CALORIES", name="Калорийный курс", status="active")
        db.add_all((user, newcomer, access))
        db.flush()
        db.add_all([
            UserAccess(user_id=newcomer.id, resource_id=access.id, source="test", granted_at=now),
            UserCoursePolicy(user_id=newcomer.id, resource_id=access.id, start_mode="open", source="test"),
            CourseStageProgress(user_id=user.id, course_code="calories", stage_number=1,
                                first_opened_at=opened, completed_at=finished),
            CourseStepProgress(user_id=user.id, course_code="calories", stage_number=1,
                               step_index=0, step_kind="article", completed_at=finished),
            CourseStepProgress(user_id=user.id, course_code="recipes", stage_number=3,
                               step_index=0, step_kind="article", completed_at=recipe_marked),
            CourseStepProgress(user_id=user.id, course_code="recipes", stage_number=3,
                               step_index=2, step_kind="article", completed_at=now),
        ])
        db.commit()
        calories, recipes = board_course_history(db, user, now)
        new_course, = board_course_history(db, newcomer, now)
        new_first = new_course["steps"][0]
        assert (new_first["state"], new_first["opened_at"], new_first["completed_at"]) == ("open", None, None)
        assert all(item["marked_at"] is None for item in new_first["items"])
        assert db.scalar(select(func.count()).select_from(CourseStageProgress)) == 1
        assert db.scalar(select(func.count()).select_from(CourseStepProgress)) == 3
        assert db.scalar(select(func.count()).select_from(CourseEvent)) == 0

    first, second = calories["steps"][:2]
    assert (first["state"], first["opened_at"], first["completed_at"]) == (
        "complete", opened.isoformat(), finished.isoformat(),
    )
    assert first["items"][0]["marked_at"] == finished.isoformat()
    assert (second["state"], second["opened_at"], second["completed_at"]) == ("locked", None, None)
    first, second = recipes["steps"]
    assert first["state"] == "complete"
    assert first["last_marked_at"] == recipe_marked.isoformat()
    assert [item["title"] for item in first["items"]] == ["Основная статья"]
    assert "opened_at" not in first and "completed_at" not in first
    assert second["state"] == "locked"
    assert second["last_marked_at"] is None


def test_board_does_not_seed_course_when_structure_is_unpublished():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        user, recipes = User(), Resource(code="ACCESS_RECIPES", name="Система рецептов", status="active")
        db.add_all((user, recipes))
        db.flush()
        db.add(UserAccess(user_id=user.id, resource_id=recipes.id, source="test", granted_at=now))
        db.commit()

        assert board_course_history(db, user, now) == [{"code": "recipes", "unavailable": True}]
        assert db.scalar(select(func.count()).select_from(ManagedDocumentVersion)) == 0
        assert db.scalar(select(func.count()).select_from(CourseStepProgress)) == 0


def test_board_course_progress_requires_admin():
    client = TestClient(app)
    response = client.get("/admin/client-board/api/2e7ec9da-8aa2-4c7a-8084-ffa32bb9f7bc/course-progress")
    assert response.status_code == 401
