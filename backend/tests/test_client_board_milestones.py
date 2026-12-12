import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.client_board_milestones import milestone_notifications
from app.database import Base
from app.models import (
    DqsState,
    MasterclassDayProgress,
    MasterclassEvent,
    MasterclassStepProgress,
    MessengerAccount,
    Payment,
    QuestionnaireRun,
    Resource,
    User,
    UserAccess,
    UserCoursePolicy,
)


NOW = datetime(2026, 12, 12, 6, tzinfo=timezone.utc)
PAID = NOW - timedelta(days=5)


def grant(db, user, resource, source_payment=None, granted_at=PAID):
    db.add(UserAccess(
        user_id=user.id, resource_id=resource.id,
        source_payment_id=source_payment.id if source_payment else None,
        source="test", granted_at=granted_at,
    ))


def by_code(notices, user):
    return {notice["id"].rsplit(":", 1)[-1]: notice for notice in notices.get(user.id, [])}


def test_first_activity_uses_actual_course_access_and_opening_time():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        unopened, visited, group, blocked, ungranted, recently_granted, just_started = [User() for _ in range(7)]
        course = Resource(code="ACCESS_MASTERCLASS", name="Мастер-класс")
        db.add_all([unopened, visited, group, blocked, ungranted, recently_granted, just_started, course])
        db.flush()
        payment = Payment(
            user_id=group.id, source="robokassa", product_name_raw="Example",
            payment_status="paid", amount=16800, paid_at=PAID,
            raw_payload={"group_start_at": (NOW - timedelta(hours=25)).isoformat()},
        )
        db.add(payment)
        db.flush()
        for user in (unopened, visited, blocked, just_started):
            grant(db, user, course)
        grant(db, group, course, source_payment=payment)
        grant(db, recently_granted, course, granted_at=NOW - timedelta(hours=12))
        db.add(UserCoursePolicy(user_id=blocked.id, resource_id=course.id, source="test", start_mode="blocked"))
        db.add_all([
            MasterclassDayProgress(user_id=visited.id, day_number=1, first_opened_at=NOW - timedelta(hours=49)),
            MasterclassDayProgress(user_id=just_started.id, day_number=1, first_opened_at=NOW - timedelta(hours=12)),
        ])
        db.commit()
        users = (unopened, visited, group, blocked, ungranted, recently_granted, just_started)
        paid = {user.id: PAID for user in users}
        before = milestone_notifications(db, paid, now=NOW)
        assert set(by_code(before, unopened)) == {"no-start"}
        assert "first-material" in by_code(before, visited)
        assert "no-start" not in by_code(before, visited)
        for user in (group, blocked, ungranted, recently_granted, just_started):
            assert not by_code(before, user)
        after = milestone_notifications(db, paid, now=NOW + timedelta(days=1))
        assert set(by_code(after, group)) == {"no-start"}
        assert by_code(before, unopened)["no-start"]["id"] == by_code(after, unopened)["no-start"]["id"]


def test_reached_step_gates_current_contact_and_completed_event():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        before_link, before_form, practice, recipe, finished, diary = [User() for _ in range(6)]
        course = Resource(code="ACCESS_MASTERCLASS", name="Мастер-класс")
        recipes = Resource(code="ACCESS_RECIPES", name="Система рецептов")
        db.add_all([before_link, before_form, practice, recipe, finished, diary, course, recipes])
        db.flush()
        users = (before_link, before_form, practice, recipe, finished, diary)
        for user in users:
            grant(db, user, course)
        grant(db, recipe, recipes)
        db.add_all([
            UserCoursePolicy(user_id=before_link.id, resource_id=course.id, source="test", course_policy_version=2),
            MasterclassDayProgress(user_id=before_link.id, day_number=1, first_opened_at=PAID, required_step_ids=[
                "day-01-article-tutorial", "day-01-article-02", "day-01-messenger-link", "day-01-article-03",
            ]),
            MasterclassDayProgress(user_id=before_form.id, day_number=2, first_opened_at=PAID, required_step_ids=[
                "day-02-article-01", "day-02-article-02",
            ]),
            MasterclassDayProgress(user_id=practice.id, day_number=3, first_opened_at=PAID, task_opened_at=PAID,
                                  required_check_ids=["day-3-check-1"], checkmarks={}),
            MasterclassDayProgress(user_id=recipe.id, day_number=8, first_opened_at=PAID, task_opened_at=PAID),
            MasterclassDayProgress(user_id=finished.id, day_number=20, first_opened_at=PAID, completed_at=PAID),
            MasterclassDayProgress(user_id=diary.id, day_number=4, first_opened_at=PAID),
            MasterclassEvent(user_id=finished.id, event_key="course:completed", event_type="masterclass_completed",
                             occurred_at=PAID),
            MasterclassEvent(user_id=diary.id, event_key="course:dqs:reveal", event_type="app_revealed_dqs",
                             occurred_at=PAID),
        ])
        for user, day, ids in (
            (before_link, 1, ("day-01-article-tutorial", "day-01-article-02")),
            (before_form, 2, ("day-02-article-01", "day-02-article-02")),
        ):
            for index, step_id in enumerate(ids):
                db.add(MasterclassStepProgress(
                    user_id=user.id, day_number=day, step_index=index, step_id=step_id,
                    step_kind="article", completed_at=PAID,
                ))
        db.commit()
        paid = {user.id: PAID for user in users}
        notices = milestone_notifications(db, paid, now=NOW)
        assert "messenger" in by_code(notices, before_link)
        assert "form-onboarding" not in by_code(notices, before_link)
        assert set(by_code(notices, before_form)) == {"form-current-diet"}
        assert set(by_code(notices, practice)) == {"practice-3"}
        assert by_code(notices, recipe)["recipes-check-in"]["day"] == 8
        assert set(by_code(notices, finished)) == {"finished"}
        assert set(by_code(notices, diary)) == {"dqs-first-entry"}

        telegram = MessengerAccount(user_id=before_link.id, platform="telegram", platform_user_id="123",
                                    source="test", linked_at=NOW - timedelta(hours=2))
        db.add_all([
            telegram,
            QuestionnaireRun(user_id=before_form.id, kind="current-diet", status="skipped", submitted_at=PAID),
            DqsState(user_id=diary.id, start_date="2026-12-10", days={"1": {"p": [1]}}),
        ])
        db.commit()
        after = milestone_notifications(db, paid, now=NOW)
        assert "messenger" not in by_code(after, before_link)
        assert "messenger-progress" not in by_code(after, before_link)
        assert "form-current-diet" not in by_code(after, before_form)
        assert "dqs-first-entry" not in by_code(after, diary)

        single_link_due = NOW + timedelta(hours=22)
        with_single_link = by_code(milestone_notifications(db, paid, now=single_link_due), before_link)
        assert "messenger" not in with_single_link
        assert "messenger-progress" in with_single_link

        telegram.is_preferred = True
        db.add(MessengerAccount(user_id=before_link.id, platform="max", platform_user_id="456",
                                source="test", linked_at=NOW - timedelta(hours=1)))
        previous_step = db.scalar(select(MasterclassStepProgress).where(
            MasterclassStepProgress.user_id == before_link.id,
            MasterclassStepProgress.step_id == "day-01-article-02",
        ))
        previous_step.completed_at = NOW
        db.commit()
        recently_reached = milestone_notifications(db, paid, now=single_link_due)
        assert "messenger-progress" not in by_code(recently_reached, before_link)

        due_at = NOW + timedelta(hours=24)
        overdue = milestone_notifications(db, paid, now=due_at)
        pending_link = by_code(overdue, before_link)["messenger-progress"]
        assert pending_link["at"] == due_at.isoformat()
        assert pending_link["title"] == "Проверить шаг подключения мессенджера"
        assert "messenger" not in by_code(overdue, before_link)

        db.add(MasterclassStepProgress(
            user_id=before_link.id, day_number=1, step_index=2, step_id="day-01-messenger-link",
            step_kind="messenger", completed_at=due_at,
        ))
        db.commit()
        completed_link = milestone_notifications(db, paid, now=due_at)
        assert "messenger-progress" not in by_code(completed_link, before_link)
