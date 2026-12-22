from copy import deepcopy

import pytest
from sqlalchemy import select

from app.models import StrengthState
from app.strength_templates import future_workout
from test_admin_apps import add_user, login, make_client


UPPER, LOWER = 1, 2
BENCH, DEADLIFT, LEG_PRESS = "bench-press", "deadlift", "leg-press"
TYPES = [{"workout_type": 1, "title": "Верх", "active": True},
         {"workout_type": 2, "title": "Низ", "active": True}]


def card(exercise_id, weight="", reps="", *, fact="", order=1):
    return {"exercise_id": exercise_id, "sort_order": order, "note": "",
            "sets": [{"set_number": 1, "role": "warmup", "plan_weight": 0 if weight != "" else "",
                      "plan_reps": 12 if weight != "" else "", "fact_weight": "", "fact_reps": "", "rpe": ""},
                     {"set_number": 2, "role": "work", "plan_weight": weight, "plan_reps": reps,
                      "fact_weight": weight if fact != "" else "", "fact_reps": fact, "rpe": 8 if fact != "" else ""}]}


def session(key, type_id, exercises, *, date="", created="2026-12-01T10:00:00Z", number=None):
    return {"session_id": key, "workout_type": type_id, "date": date,
            "created_at": created, "session_number": number, "queued_plan": True,
            "source": "app", "exercises": exercises}


@pytest.fixture
def journal():
    client, factory = make_client()
    history = session("history", LOWER, [card(LEG_PRESS, 70, 10, fact=10)],
                      date="2026-11-28", number=11)
    workouts = [history,
                session("upper", UPPER, [card(BENCH, 25, 10)]),
                session("lower", LOWER, [card(DEADLIFT, 40, 8), card(LEG_PRESS, 90, 12, order=2)],
                        created="2026-12-01T11:00:00Z"),
                session("lower-next", LOWER, [card(DEADLIFT, 45, 8), card(LEG_PRESS, 100, 12, order=2)],
                        created="2026-12-01T12:00:00Z")]
    settings = [{"workout_type": UPPER, "exercise_id": BENCH, "active": True, "sort_order": 1},
                {"workout_type": LOWER, "exercise_id": DEADLIFT, "active": True, "sort_order": 1},
                {"workout_type": LOWER, "exercise_id": LEG_PRESS, "active": True, "sort_order": 2}]
    with factory() as db:
        user = add_user(db, "template-queue@example.test", "Проверка очереди")
        uid = str(user.id)
        db.add(StrengthState(user_id=user.id, version=1, workout_types=deepcopy(TYPES),
                             workouts=deepcopy(workouts), hidden_exercises=settings))
        db.commit()
    login(client)

    def state():
        with factory() as db:
            row = db.scalar(select(StrengthState))
            return row.version, deepcopy(row.workouts)

    def board(upper, lower, additions=(), *, version=None):
        version = state()[0] if version is None else version
        result = client.post("/api/apps/strength", json={
            "action": "saveWorkoutTypes", "target_user_id": uid, "version": version,
            "workout_types": TYPES, "template_exercises": [
                {"workout_type": UPPER, "exercise_ids": upper},
                {"workout_type": LOWER, "exercise_ids": lower}],
            "workout_exercise_additions": [{"session_id": sid, "exercise_id": exercise,
                                            "roles": ["warmup", "work"]} for sid, exercise in additions],
        }).json()
        return result

    def start(key, type_id, *, guided=False):
        day = deepcopy(by_id(state()[1], key))
        payload = {"session_id": key, "date": "2026-12-03", "exercises": day["exercises"]}
        # Play commits the guided opening with a normal saveSession request.
        if guided:
            from datetime import datetime, timezone
            from zoneinfo import ZoneInfo
            payload.update(date=datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat(),
                           guided_opened_at=int(datetime.now(timezone.utc).timestamp() * 1000))
        return client.post("/api/apps/strength", json={
            "action": "saveSession", "target_user_id": uid, "version": state()[0],
            "workout_type": type_id, "start_from_queue": not guided,
            "session": payload,
        }).json()

    return state, board, start, history


def by_id(workouts, key):
    return next(w for w in workouts if w["session_id"] == key)


def plan(workout, exercise_id):
    exercise = next((e for e in workout["exercises"] if e["exercise_id"] == exercise_id), None)
    if not exercise:
        return []
    return [(s.get("role"), s.get("plan_weight", ""), s.get("plan_reps", "")) for s in exercise["sets"]]


def exercise_ids(workout):
    return [e["exercise_id"] for e in sorted(workout["exercises"], key=lambda e: e.get("sort_order", 0))]


def pending_plans(workouts, exercise_id):
    future = sorted((w for w in workouts if not w["date"]),
                    key=lambda w: (w.get("created_at") or "", w.get("session_number") or 0))
    plans = [plan(w, exercise_id) for w in future]
    return [sets for sets in plans if any(weight != "" or reps != "" for _, weight, reps in sets)]


def prescribed(weight, reps):
    return [("warmup", 0, 12), ("work", weight, reps)]


def test_edit_board_preserves_completed_session_and_prepared_plans(journal):
    state, board, _, history = journal
    before = state()[1]
    result = board([BENCH, DEADLIFT, LEG_PRESS], [DEADLIFT, LEG_PRESS],
                   [("upper", DEADLIFT), ("upper", LEG_PRESS)])
    assert result["ok"]
    version, after = state()
    assert version == 2
    assert by_id(after, "history") == history
    # Template editing must not erase already written plans, even if a lift appears twice.
    for exercise in (BENCH, DEADLIFT, LEG_PRESS):
        assert pending_plans(after, exercise) == pending_plans(before, exercise)


@pytest.mark.xfail(strict=True, reason="Current template save inserts empty sets; exercise-level queue transfer is missing.")
def test_new_membership_gets_first_prepared_plan_not_a_blank_card(journal):
    state, board, _, _ = journal
    assert board([BENCH, DEADLIFT, LEG_PRESS], [DEADLIFT, LEG_PRESS],
                 [("upper", DEADLIFT), ("upper", LEG_PRESS)])["ok"]
    after = state()[1]
    # The earlier upper draft is the next occurrence of both exercises after editing.
    assert plan(by_id(after, "upper"), DEADLIFT) == [("warmup", 0, 12), ("work", 40, 8)]
    assert plan(by_id(after, "upper"), LEG_PRESS) == [("warmup", 0, 12), ("work", 90, 12)]
    assert pending_plans(after, DEADLIFT) == [prescribed(40, 8), prescribed(45, 8)]
    assert pending_plans(after, LEG_PRESS) == [prescribed(90, 12), prescribed(100, 12)]


@pytest.mark.xfail(strict=True, reason="Existing undated cards do not follow the saved template order.")
def test_reorder_updates_future_card_order(journal):
    state, board, _, _ = journal
    assert board([LEG_PRESS, BENCH, DEADLIFT], [], [("upper", LEG_PRESS), ("upper", DEADLIFT)])["ok"]
    assert exercise_ids(by_id(state()[1], "upper")) == [LEG_PRESS, BENCH, DEADLIFT]


@pytest.mark.xfail(strict=True, reason="Removing an exercise from a template leaves stale cards in future drafts.")
def test_move_exercises_back_restores_future_composition_without_losing_plans(journal):
    state, board, _, history = journal
    assert board([BENCH, DEADLIFT, LEG_PRESS], [], [("upper", DEADLIFT), ("upper", LEG_PRESS)])["ok"]
    assert board([BENCH], [DEADLIFT, LEG_PRESS])["ok"]
    after = state()[1]
    assert exercise_ids(by_id(after, "upper")) == [BENCH]
    assert exercise_ids(by_id(after, "lower")) == [DEADLIFT, LEG_PRESS]
    assert pending_plans(after, DEADLIFT) == [prescribed(40, 8), prescribed(45, 8)]
    assert pending_plans(after, LEG_PRESS) == [prescribed(90, 12), prescribed(100, 12)]
    assert by_id(after, "history") == history


@pytest.mark.xfail(strict=True, reason="Queue-marked workouts bypass the existing per-exercise exchange on dating.")
@pytest.mark.parametrize("guided", [False, True], ids=["journal-date", "play"])
def test_start_edited_queued_workout_consumes_first_plan_across_templates(journal, guided):
    state, board, start, history = journal
    assert board([BENCH, DEADLIFT, LEG_PRESS], [DEADLIFT, LEG_PRESS],
                 [("upper", DEADLIFT), ("upper", LEG_PRESS)])["ok"]
    started = start("upper", UPPER, guided=guided)
    assert started["ok"], started
    assert plan(started["session"], DEADLIFT) == [("warmup", 0, 12), ("work", 40, 8)]
    assert plan(started["session"], LEG_PRESS) == [("warmup", 0, 12), ("work", 90, 12)]
    after = state()[1]
    assert pending_plans(after, DEADLIFT) == [prescribed(45, 8)]
    assert pending_plans(after, LEG_PRESS) == [prescribed(100, 12)]
    assert by_id(after, "history") == history


def test_stale_board_edit_cannot_rewrite_plans(journal):
    state, board, _, _ = journal
    initial = state()
    result = board([BENCH, DEADLIFT], [LEG_PRESS], [("upper", DEADLIFT)], version=0)
    assert result["error"] == "STRENGTH_STATE_CONFLICT"
    assert state() == initial


@pytest.mark.xfail(strict=True, reason="Plans remain in stale cards rather than an exercise queue if their template membership disappears.")
def test_removing_exercise_from_all_templates_keeps_plan_for_next_occurrence(journal):
    state, board, start, _ = journal
    assert board([BENCH], [LEG_PRESS])["ok"]
    queued = [w for w in state()[1] if not w["date"]]
    assert all(DEADLIFT not in exercise_ids(w) for w in queued)
    assert board([BENCH, DEADLIFT], [LEG_PRESS], [("upper", DEADLIFT)])["ok"]
    started = start("upper", UPPER)
    assert started["ok"]
    assert plan(started["session"], DEADLIFT) == prescribed(40, 8)
    # The second independently entered plan belongs to a later occurrence.
    assert pending_plans(state()[1], DEADLIFT) == [prescribed(45, 8)]


def test_a_date_marks_a_started_or_historical_row_not_a_plan_source():
    undated = session("pending", LOWER, [card(DEADLIFT, 40, 8)])
    dated = {**undated, "date": "2026-12-03"}
    legacy_unknown = {**undated, "date_unknown": True}
    assert future_workout(undated)
    assert not future_workout(dated)
    assert not future_workout(legacy_unknown)
