from copy import deepcopy

import pytest
from sqlalchemy import select

from app.models import StrengthState
from app.strength_templates import future_workout, eligible_legacy_plan, reconcile_exercise_queue, store_queue_plans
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

    def cancel(key):
        day = deepcopy(by_id(state()[1], key))
        payload = {"session_id": key, "date": "", "session_number": None,
                   "exercises": day["exercises"], "guided_opened_at": None,
                   "guided_last_fact_at": None, "guided_finished_at": None,
                   "timer_started_at": None, "timer_finished_at": None, "actual_duration_minutes": None}
        return client.post("/api/apps/strength", json={
            "action": "saveSession", "target_user_id": uid, "version": state()[0],
            "workout_type": day["workout_type"], "session": payload,
        }).json()

    return state, board, start, history, cancel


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
    state, board, _, history, _ = journal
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


def test_new_membership_gets_first_prepared_plan_not_a_blank_card(journal):
    state, board, _, _, _ = journal
    assert board([BENCH, DEADLIFT, LEG_PRESS], [DEADLIFT, LEG_PRESS],
                 [("upper", DEADLIFT), ("upper", LEG_PRESS)])["ok"]
    after = state()[1]
    # The earlier upper draft is the next occurrence of both exercises after editing.
    assert plan(by_id(after, "upper"), DEADLIFT) == [("warmup", 0, 12), ("work", 40, 8)]
    assert plan(by_id(after, "upper"), LEG_PRESS) == [("warmup", 0, 12), ("work", 90, 12)]
    assert pending_plans(after, DEADLIFT) == [prescribed(40, 8), prescribed(45, 8)]
    assert pending_plans(after, LEG_PRESS) == [prescribed(90, 12), prescribed(100, 12)]


def test_reorder_updates_future_card_order(journal):
    state, board, _, _, _ = journal
    assert board([LEG_PRESS, BENCH, DEADLIFT], [], [("upper", LEG_PRESS), ("upper", DEADLIFT)])["ok"]
    assert exercise_ids(by_id(state()[1], "upper")) == [LEG_PRESS, BENCH, DEADLIFT]


def test_move_exercises_back_restores_future_composition_without_losing_plans(journal):
    state, board, _, history, _ = journal
    assert board([BENCH, DEADLIFT, LEG_PRESS], [], [("upper", DEADLIFT), ("upper", LEG_PRESS)])["ok"]
    assert board([BENCH], [DEADLIFT, LEG_PRESS])["ok"]
    after = state()[1]
    assert exercise_ids(by_id(after, "upper")) == [BENCH]
    assert exercise_ids(by_id(after, "lower")) == [DEADLIFT, LEG_PRESS]
    assert pending_plans(after, DEADLIFT) == [prescribed(40, 8), prescribed(45, 8)]
    assert pending_plans(after, LEG_PRESS) == [prescribed(90, 12), prescribed(100, 12)]
    assert by_id(after, "history") == history


@pytest.mark.parametrize("guided", [False, True], ids=["journal-date", "play"])
def test_start_edited_queued_workout_consumes_first_plan_across_templates(journal, guided):
    state, board, start, history, _ = journal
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
    state, board, _, _, _ = journal
    initial = state()
    result = board([BENCH, DEADLIFT], [LEG_PRESS], [("upper", DEADLIFT)], version=0)
    assert result["error"] == "STRENGTH_STATE_CONFLICT"
    assert state() == initial


def test_removing_exercise_from_all_templates_keeps_plan_for_next_occurrence(journal):
    state, board, start, _, _ = journal
    assert board([BENCH], [LEG_PRESS])["ok"]
    queued = [w for w in state()[1] if not w["date"]]
    assert all(DEADLIFT not in exercise_ids(w) for w in queued)
    assert board([BENCH, DEADLIFT], [LEG_PRESS], [("upper", DEADLIFT)])["ok"]
    started = start("upper", UPPER)
    assert started["ok"]
    assert plan(started["session"], DEADLIFT) == prescribed(40, 8)
    # The second independent plan survives detached and returns to a new slot.
    assert board([BENCH, DEADLIFT], [DEADLIFT, LEG_PRESS],
                 [("lower", DEADLIFT), ("lower-next", DEADLIFT)])["ok"]
    assert plan(by_id(state()[1], "lower"), DEADLIFT) == prescribed(45, 8)
    assert pending_plans(state()[1], DEADLIFT) == [prescribed(45, 8)]


def test_a_date_marks_a_started_or_historical_row_not_a_plan_source():
    undated = session("pending", LOWER, [card(DEADLIFT, 40, 8)])
    dated = {**undated, "date": "2026-12-03"}
    legacy_unknown = {**undated, "date_unknown": True}
    assert future_workout(undated)
    assert not future_workout(dated)
    assert not future_workout(legacy_unknown)

def test_starting_later_template_and_cancelling_restores_first_plan(journal):
    state, board, start, _, cancel = journal
    assert board([BENCH, DEADLIFT], [DEADLIFT, LEG_PRESS], [("upper", DEADLIFT)])["ok"]
    started = start("lower", LOWER, guided=True)
    assert started["ok"]
    assert plan(started["session"], DEADLIFT) == prescribed(40, 8)
    assert pending_plans(state()[1], DEADLIFT) == [prescribed(45, 8)]
    cancelled = cancel("lower")
    assert cancelled["ok"] and not cancelled["session"]["date"]
    assert pending_plans(state()[1], DEADLIFT) == [prescribed(40, 8), prescribed(45, 8)]
    assert plan(by_id(state()[1], "upper"), DEADLIFT) == prescribed(40, 8)


def test_temporary_template_removal_preserves_plan_and_notes():
    lift = card(DEADLIFT, 40, 8)
    lift.update(note="Примечание клиента", coach_note="Инструкция тренера")
    note_only = card(LEG_PRESS)
    note_only["coach_note"] = "Настроить сиденье"
    draft = session("pending", LOWER, [lift, note_only])
    catalogue = [{"exercise_id": code, "exercise_name": code} for code in (DEADLIFT, LEG_PRESS)]
    removed, detached = reconcile_exercise_queue([draft], [], before={LOWER: [DEADLIFT, LEG_PRESS]},
                                                  after={LOWER: []}, catalogue=catalogue)
    assert removed[0]["exercises"] == []
    restored, remaining = reconcile_exercise_queue(removed, detached, before={LOWER: []},
                                                   after={LOWER: [DEADLIFT, LEG_PRESS]}, catalogue=catalogue)
    assert not remaining
    assert plan(restored[0], DEADLIFT) == prescribed(40, 8)
    assert restored[0]["exercises"][0]["note"] == lift["note"]
    assert restored[0]["exercises"][0]["coach_note"] == lift["coach_note"]
    assert restored[0]["exercises"][1]["coach_note"] == note_only["coach_note"]
    assert not any(weight or reps for _, weight, reps in plan(restored[0], LEG_PRESS))


def test_template_edit_adopts_recent_legacy_plan_but_leaves_old_undated_history():
    history = session("done", LOWER, [card(DEADLIFT, 20, 8, fact=8)], date="2026-11-29", number=11)
    old = {**session("old", LOWER, [card(DEADLIFT, 10, 8)], number=10), "queued_plan": False}
    recent = {**session("recent", LOWER, [card(DEADLIFT, 40, 8)], number=12), "queued_plan": False}
    target = session("upper", UPPER, [card(BENCH, 25, 10)], created="2026-11-30T10:00:00Z")
    rows = [history, old, target, recent]
    assert not eligible_legacy_plan(old, rows)
    assert eligible_legacy_plan(recent, rows)
    updated, _ = reconcile_exercise_queue(rows, [], before={UPPER: [BENCH], LOWER: [DEADLIFT]},
                                          after={UPPER: [BENCH, DEADLIFT], LOWER: [DEADLIFT]},
                                          catalogue=[{"exercise_id": DEADLIFT, "exercise_name": DEADLIFT}])
    assert by_id(updated, "old") == old
    assert by_id(updated, "done") == history
    assert by_id(updated, "recent")["queued_plan"] is True
    assert plan(by_id(updated, "upper"), DEADLIFT) == prescribed(40, 8)

def test_start_keeps_target_note_and_transferred_plan_note():
    blank = card(DEADLIFT)
    blank["note"] = "Настроить тренажёр"
    donor = card(DEADLIFT, 40, 8)
    donor["note"] = "Подходы до восьми"
    donor["coach_note"] = "Контроль техники"
    target = session("target", UPPER, [blank])
    source = session("source", LOWER, [donor])
    # The browser already shows the projected plan and notes before date confirmation.
    preview = {**donor, "note": "Настроить тренажёр\nПодходы до восьми"}
    updated, _ = reconcile_exercise_queue([target, source], [], priority_id="target",
                                          started_exercises=[preview])
    started = by_id(updated, "target")["exercises"][0]
    assert started["note"] == preview["note"]
    assert started["coach_note"] == donor["coach_note"]
    assert plan(by_id(updated, "target"), DEADLIFT) == prescribed(40, 8)
    assert not by_id(updated, "source")["exercises"][0]["note"]


def test_note_only_detached_card_does_not_replace_calculated_plan_on_start():
    blank = card(LEG_PRESS)
    blank["coach_note"] = "Настройка тренажёра"
    draft = session("target", UPPER, [blank])
    _, detached = reconcile_exercise_queue([draft], [], before={UPPER: [LEG_PRESS]}, after={UPPER: []})
    calculated = card(LEG_PRESS, 90, 12)
    restored, remaining = reconcile_exercise_queue([session("new", UPPER, [])], detached,
                                                    priority_id="new", started_exercises=[calculated])
    assert not remaining
    result = by_id(restored, "new")
    assert plan(result, LEG_PRESS) == prescribed(90, 12)
    assert result["exercises"][0]["coach_note"] == blank["coach_note"]


def test_new_draft_receives_first_detached_plan_without_an_extra_workout():
    client, factory = make_client()
    with factory() as db:
        user = add_user(db, "detached-queue@example.test", "План")
        uid = str(user.id)
        settings = [{"workout_type": UPPER, "exercise_id": DEADLIFT, "active": True, "sort_order": 1}]
        plans = [{"exercise_id": DEADLIFT, "sets": card(DEADLIFT, weight, 8)["sets"]} for weight in (40, 45)]
        db.add(StrengthState(user_id=user.id, version=1, workout_types=deepcopy(TYPES),
                             workouts=[], hidden_exercises=store_queue_plans(settings, plans)))
        db.commit()
    login(client)
    result = client.post("/api/apps/strength", json={"action": "saveSession", "target_user_id": uid,
        "workout_type": UPPER, "version": 1,
        "session": {"session_id": "new-draft", "date": "", "queued_plan": True,
                    "exercises": [card(DEADLIFT)]}}).json()
    assert result["ok"] and not result["session"]["date"]
    assert plan(result["session"], DEADLIFT) == prescribed(40, 8)
    assert [row["session_id"] for row in result["workout"]["sessions"]] == ["new-draft"]
    assert result["workout"]["future_exercise_plans"][0]["sets"][1]["plan_weight"] == 45


def test_corrupt_old_note_and_id_do_not_block_template_edit():
    malformed = session("broken", UPPER, [{"sets": [{"role": "work", "plan_weight": 20}]}])
    lift = card(DEADLIFT, 40, 8)
    lift["note"] = ["Старое значение"]
    valid = session("valid", LOWER, [lift])
    updated, detached = reconcile_exercise_queue([malformed, valid], [], before={LOWER: [DEADLIFT]}, after={LOWER: []})
    assert by_id(updated, "broken") == malformed
    restored, _ = reconcile_exercise_queue(updated, detached, before={LOWER: []}, after={LOWER: [DEADLIFT]})
    assert plan(by_id(restored, "valid"), DEADLIFT) == prescribed(40, 8)
    assert "Старое значение" in by_id(restored, "valid")["exercises"][0]["note"]


def test_partial_plan_fills_only_missing_cells_and_respects_cleared_slots():
    manual = session("first", UPPER, [card(BENCH, 0), card(LEG_PRESS, 77)])
    manual["exercises"].append({**card(DEADLIFT), "plan_cleared": True})
    donor = session("second", LOWER, [card(DEADLIFT, 80, 8)])
    updated, detached = reconcile_exercise_queue(
        [manual, donor], [], priority_id="first",
        fill_preview=True, started_exercises=[card(BENCH, 45, 10), card(LEG_PRESS, 90, 8), manual["exercises"][-1]],
    )
    assert plan(by_id(updated, "first"), BENCH) == prescribed(0, 10)
    assert plan(by_id(updated, "first"), LEG_PRESS) == prescribed(77, 8)
    assert plan(by_id(updated, "first"), DEADLIFT)[-1] == ("work", "", "")
    assert plan(by_id(updated, "second"), DEADLIFT) == prescribed(80, 8)
    assert not detached


@pytest.mark.parametrize("mismatch", [{"set_number": 3}, {"role": "warmup"}])
def test_queue_does_not_fill_a_different_slot(mismatch):
    first = session("first", UPPER, [card(BENCH, 77)])
    proposal = card(BENCH, 90, 8)
    proposal["sets"][1].update(mismatch)
    updated, _ = reconcile_exercise_queue([first], [], priority_id="first", fill_preview=True, started_exercises=[proposal])
    assert plan(by_id(updated, "first"), BENCH) == prescribed(77, "")


def test_calendar_does_not_mix_partial_prescription_with_the_next_plan():
    first = session("first", UPPER, [card(BENCH, 100)])
    second = session("second", LOWER, [card(BENCH, 20, 20)], created="2026-12-01T11:00:00Z")
    updated, detached = reconcile_exercise_queue(
        [first, second], [], priority_id="second", started_exercises=second["exercises"],
    )
    assert plan(by_id(updated, "second"), BENCH) == prescribed(100, "")
    assert plan(by_id(updated, "first"), BENCH) == prescribed(20, 20)
    assert not detached
