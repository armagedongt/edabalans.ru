from uuid import UUID
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import StrengthState, AdminAppEdit
from app.strength_templates import move_session_exercise, normalize_templates, take_future_plans
from test_admin_apps import make_client, add_user, login


def templates():
    return [{"workout_type": n, "title": f"Шаблон {n}", "active": True, "sort_order": n} for n in (1, 2, 3)]


def test_template_color_is_validated_preserved_and_can_be_reset():
    original = templates()
    selected = normalize_templates([{**original[0], "color_index": 9}, *original[1:]], original, [])
    assert selected[0]["color_index"] == 9
    assert normalize_templates(original, selected, [])[0]["color_index"] == 9
    reset = normalize_templates([{**original[0], "color_index": None}, *original[1:]], selected, [])
    assert "color_index" not in reset[0]
    with pytest.raises(ValueError, match="INVALID_WORKOUT_TEMPLATE_COLOR"):
        normalize_templates([{**original[0], "color_index": 10}, *original[1:]], original, [])


def test_moving_a_strength_exercise_preserves_facts_and_checks_the_destination():
    exercise = {"exercise_id": "reverse-fly", "note": "Сделано стоя", "coach_note": "Проверено",
                "sets": [{"plan_weight": 7, "fact_weight": 8, "fact_reps": 12, "completed": True, "rpe": 9}]}
    source = {"session_id": "source", "date": "2026-12-03", "session_number": 31, "exercises": [exercise]}
    target = {"session_id": "target", "date": "2026-12-05", "session_number": 32, "exercises": [],
              "removed_exercise_ids": ["reverse-fly"]}
    original = deepcopy([source, target])
    with pytest.raises(ValueError, match="может перенести только тренер"):
        move_session_exercise([source, target], "source", "target", "reverse-fly")
    workouts, updated_source = move_session_exercise([source, target], "source", "target", "reverse-fly", can_coach=True)
    assert updated_source["exercises"] == []
    assert updated_source["removed_exercise_ids"] == ["reverse-fly"]
    assert workouts[1]["exercises"] == [{**exercise, "sort_order": 1}]
    assert workouts[1]["removed_exercise_ids"] == []
    assert workouts[1]["session_number"] == 32
    with pytest.raises(ValueError, match="уже есть"):
        move_session_exercise([source, {**target, "exercises": [exercise]}], "source", "target",
                              "reverse-fly", can_coach=True)
    assert [source, target] == original


def test_exercise_move_api_persists_both_workouts_and_rejects_stale_version():
    client, factory = make_client()
    source = {"session_id": "source", "date": "2026-12-03", "workout_type": 1, "session_number": 31,
              "status": "filled", "exercises": [{"exercise_id": "reverse-fly", "sets": [{"rpe": 9}]}]}
    target = {"session_id": "target", "date": "2026-12-05", "workout_type": 2, "session_number": 32,
              "status": "planned", "exercises": []}
    with factory() as db:
        user = add_user(db, "move@example.test", "Клиент")
        user_id = str(user.id)
        db.add(StrengthState(user_id=user.id, version=5, workout_types=templates(),
                             workouts=[source, target], hidden_exercises=[]))
        db.commit()
    login(client)
    body = {"action": "moveStrengthExercise", "target_user_id": user_id, "version": 4,
            "source_session_id": "source", "target_session_id": "target", "exercise_id": "reverse-fly"}
    assert client.post("/api/apps/strength", json=body).json()["error"] == "STRENGTH_STATE_CONFLICT"
    with factory() as db:
        assert db.scalar(select(StrengthState)).workouts == [source, target]
    moved = client.post("/api/apps/strength", json={**body, "version": 5}).json()
    assert moved["ok"] and moved["version"] == 6
    assert [(row["session_id"], row["exercise_id"]) for row in moved["workout"]["session_exercises"]] == [
        ("target", "reverse-fly"),
    ]
    with factory() as db:
        state = db.scalar(select(StrengthState))
        assert state.version == 6
        assert state.workouts[0]["exercises"] == [] and state.workouts[0]["status"] == "planned"
        assert state.workouts[1]["exercises"][0]["sets"] == [{"rpe": 9}]
        assert state.workouts[1]["status"] == "filled"


def test_template_order_names_addition_and_deletion_preserve_workout_history():
    client, factory = make_client()
    history = [{"session_id": "old", "session_number": 1, "workout_type": 2,
                "date": "2026-10-10", "exercises": []}]
    with factory() as db:
        user = add_user(db, "template@example.test", "Шаблоны")
        user_id = str(user.id)
        db.add(StrengthState(user_id=user.id, version=1, workout_types=templates(),
                             workouts=deepcopy(history), hidden_exercises=[]))
        db.commit()
    login(client)
    changed = [templates()[2], templates()[0], {"workout_type": 4, "title": "Тяга", "active": True}]
    result = client.post("/api/apps/strength", json={"action": "saveWorkoutTypes", "target_user_id": user_id,
                                                    "version": 1, "workout_types": changed}).json()
    assert result["ok"] is True
    assert result["version"] == 2
    assert [t["workout_type"] for t in result["workout_types"] if t["active"]] == [3, 1, 4]
    assert next(t for t in result["workout_types"] if t["workout_type"] == 2)["active"] is False
    with factory() as db:
        state = db.scalar(select(StrengthState))
        assert state.workouts == history
        assert db.scalar(select(AdminAppEdit)).action == "saveWorkoutTypes"
    payload = client.get("/api/apps/strength", params={"action": "getWorkout", "target_user_id": user_id, "type": 4}).json()
    assert payload["workout"]["sessions"][0]["session_id"] == "old"
    saved = client.post("/api/apps/strength", json={"action": "saveExerciseCatalog", "target_user_id": user_id,
                                                  "version": 2, "workout_type": 4, "exercises": []}).json()
    assert saved["ok"] is True
    assert saved["version"] == 3


def test_template_writes_require_auth_and_current_version_without_mutation():
    client, factory = make_client()
    with factory() as db:
        user = add_user(db, "protected@example.test", "Защищённый")
        user_id = str(user.id)
        db.add(StrengthState(user_id=user.id, version=8, workout_types=templates(), workouts=[], hidden_exercises=[]))
        db.commit()
    body = {"action": "saveWorkoutTypes", "target_user_id": user_id, "workout_types": templates()}
    assert client.post("/api/apps/strength", json={**body, "version": 8}).status_code == 401
    login(client)
    assert client.post("/api/apps/strength", json=body).json()["error"] == "STRENGTH_STATE_VERSION_REQUIRED"
    assert client.post("/api/apps/strength", json={**body, "version": 7}).json()["error"] == "STRENGTH_STATE_CONFLICT"
    with factory() as db:
        state = db.scalar(select(StrengthState))
        assert state.version == 8
        assert state.workout_types == templates()


@pytest.mark.parametrize("bad", [[], [{"workout_type": True}], [{"workout_type": 0}],
                                      [{"workout_type": 4, "title": "x" * 121}],
                                      [{"workout_type": 1}, {"workout_type": 1}]])
def test_invalid_template_lists_are_rejected(bad):
    with pytest.raises(ValueError):
        normalize_templates(bad, templates(), [])


def test_deleted_template_ids_cannot_be_reused_or_history_reassigned():
    previous = [{"workout_type": 2, "title": "Старый", "active": False}]
    with pytest.raises(ValueError, match="DELETED_WORKOUT_TEMPLATE"):
        normalize_templates([{"workout_type": 2}], previous, [])
    with pytest.raises(ValueError, match="WORKOUT_TEMPLATE_ID_IN_USE"):
        normalize_templates([{"workout_type": 7}], [], [{"workout_type": 7}])


def test_hidden_is_separate_from_deleted_and_survives_older_client_omission():
    original = templates()
    hidden = normalize_templates([{**t, "hidden": t["workout_type"] == 1} for t in original], original, [])
    assert hidden[0]["hidden"] is True and hidden[0]["active"] is True
    omitted = normalize_templates(original, hidden, [])
    assert omitted[0]["hidden"] is True
    revealed = normalize_templates([{**t, "hidden": False} for t in original], hidden, [])
    assert not revealed[0].get("hidden") and revealed[0]["active"]
    assert original == templates()


@pytest.mark.parametrize("value", [None, "true", 1, [], {}])
def test_hidden_metadata_requires_a_boolean(value):
    with pytest.raises(ValueError, match="INVALID_WORKOUT_TEMPLATE_HIDDEN"):
        normalize_templates([{**templates()[0], "hidden": value}], templates(), [])


def test_hide_round_trip_preserves_membership_and_history_and_initial_skips_hidden():
    client, factory = make_client()
    history = [{"session_id": "latest-hidden", "session_number": 3, "workout_type": 1,
                "date": "", "exercises": [{"exercise_id": "bench-press", "note": "Сохранить", "sets": []}]}]
    settings = [{"workout_type": 1, "exercise_id": "bench-press", "active": True}]
    with factory() as db:
        user = add_user(db, "hidden@example.test", "Шаблоны")
        uid = str(user.id)
        db.add(StrengthState(user_id=user.id, version=1, workout_types=templates(), workouts=deepcopy(history), hidden_exercises=deepcopy(settings)))
        db.commit()
    login(client)
    changed = [{**t, "hidden": t["workout_type"] == 1} for t in templates()]
    saved = client.post('/api/apps/strength', json={"action": "saveWorkoutTypes", "version": 1, "target_user_id": uid, "workout_types": changed}).json()
    assert saved['ok'] and saved['version'] == 2
    initial = client.get('/api/apps/strength', params={"action": "getWorkout", "initial": 1, "target_user_id": uid}).json()['workout']
    assert initial['selected_type'] == 2
    assert next(t for t in initial['workout_types'] if t['workout_type'] == 1)['hidden'] is True
    direct = client.get('/api/apps/strength', params={"action": "getWorkout", "type": 1, "target_user_id": uid}).json()['workout']
    assert direct['session_exercises'][0]['note'] == 'Сохранить'
    with factory() as db:
        state = db.scalar(select(StrengthState))
        assert state.workouts == history and state.hidden_exercises == settings
    revealed = client.post('/api/apps/strength', json={"action": "saveWorkoutTypes", "version": 2, "target_user_id": uid, "workout_types": [{**t, 'hidden': False} for t in templates()]}).json()
    assert revealed['ok']
    assert client.get('/api/apps/strength', params={"action": "getWorkout", "initial": 1, "target_user_id": uid}).json()['workout']['selected_type'] == 1


def test_explicit_undo_restores_template_identity_and_keeps_history():
    client, factory = make_client()
    history = [{"session_id": "old", "session_number": 1, "workout_type": 2,
                "date": "2026-11-30", "exercises": []}]
    with factory() as db:
        user = add_user(db, "undo-template@example.test", "Отмена шаблона")
        uid = str(user.id)
        db.add(StrengthState(user_id=user.id, version=1, workout_types=templates(),
                             workouts=deepcopy(history), hidden_exercises=[]))
        db.commit()
    login(client)
    body = {"action": "saveWorkoutTypes", "target_user_id": uid}
    removed = templates()
    removed[1]["active"] = False
    assert client.post("/api/apps/strength", json={**body, "version": 1, "workout_types": removed}).json()["ok"]
    assert client.post("/api/apps/strength", json={**body, "version": 2, "workout_types": templates()}).json()["error"] == "DELETED_WORKOUT_TEMPLATE"
    result = client.post("/api/apps/strength", json={**body, "version": 2, "workout_types": templates(),
                                                   "restore_workout_types": [2]}).json()
    assert result["ok"] and result["version"] == 3
    with factory() as db:
        state = db.scalar(select(StrengthState))
        assert state.workouts == history
        assert state.workout_types == templates()


@pytest.mark.parametrize("bad", [True, "2", [True], ["2"], [-1], [1_000_001]])
def test_invalid_explicit_template_restores_are_rejected(bad):
    with pytest.raises(ValueError, match="INVALID_TEMPLATE_RESTORE"):
        normalize_templates(templates(), templates(), [], bad)


def test_initial_journal_chooses_latest_active_template_and_catalog_reads_exclude_history():
    client, factory = make_client()
    history = [{"session_id": "one", "session_number": 1, "workout_type": 1, "exercises": []},
               {"session_id": "two", "session_number": 2, "workout_type": 2, "exercises": []},
               {"session_id": "inactive", "session_number": 3, "workout_type": 3, "exercises": []}]
    types = [{"workout_type": 1, "title": "Верх", "active": True}, {"workout_type": 2, "title": "Низ", "active": True}, {"workout_type": 3, "title": "Архив", "active": False}]
    with factory() as db:
        user = add_user(db, "bootstrap@example.test", "Bootstrap")
        uid = str(user.id)
        db.add(StrengthState(user_id=user.id, version=3, workout_types=types, workouts=deepcopy(history), hidden_exercises=[]))
        db.commit()
    params = {"action": "getWorkout", "initial": "1", "target_user_id": uid}
    assert client.get('/api/apps/strength', params=params).status_code == 401
    login(client)
    first_response = client.get('/api/apps/strength', params=params)
    assert first_response.headers['cache-control'] == 'no-store'
    first = first_response.json()['workout']
    assert first['selected_type'] == 2 and len(first['sessions']) == 3
    catalogue = client.get('/api/apps/strength', params={**params, "initial": "0", "type": "1", "catalog_only": "1"}).json()['workout']
    assert catalogue['selected_type'] == 1
    assert catalogue['sessions'] == catalogue['session_exercises'] == catalogue['sets'] == []
    assert catalogue['version'] == 3 and catalogue['workout_types'] == first['workout_types']
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == UUID(uid)))
        assert state.version == 3 and state.workouts == history

def test_draft_gets_a_number_at_date_and_takes_the_oldest_plan_per_exercise():
    client, factory = make_client()
    shared, unrelated = "bench-press", "leg-press"
    history = [{"session_id": "done", "session_number": 75, "workout_type": 1,
                "date": "2026-12-03", "exercises": []}]
    settings = [{"workout_type": 1, "exercise_id": shared, "active": True},
                {"workout_type": 2, "exercise_id": shared, "active": True}]
    with factory() as db:
        user = add_user(db, "future-plan@example.test", "Планы")
        uid = str(user.id)
        db.add(StrengthState(user_id=user.id, version=1, workout_types=templates(),
                             workouts=deepcopy(history), hidden_exercises=settings))
        db.commit()
    login(client)

    def plan(exercise_id, weight):
        return {"exercise_id": exercise_id, "exercise_name": exercise_id,
                "sets": [{"set_number": 1, "plan_weight": weight, "plan_reps": 8, "role": "work"}]}

    def save(version, session, workout_type=1, start=False):
        result = client.post("/api/apps/strength", json={
            "action": "saveSession", "target_user_id": uid, "workout_type": workout_type,
            "version": version, "session": session, "start_from_queue": start,
        }).json()
        assert result["ok"], result
        return result

    optional = {"exercise_id": "lateral-raise", "sets": [{"set_number": 1, "role": "warmup"}]}
    first = save(1, {"session_id": "first", "date": "", "removed_exercise_ids": ["leg-extension"],
                     "exercises": [plan(shared, 0), plan(unrelated, 90), optional]})
    second = save(2, {"session_id": "second", "date": "", "exercises": [plan(shared, 20)]}, workout_type=2)
    assert first["session"]["session_number"] is None
    assert second["session"]["session_number"] is None
    initial = client.get("/api/apps/strength", params={"action": "getWorkout", "target_user_id": uid, "type": 2}).json()["workout"]
    assert [s["session_number"] for s in initial["sessions"]] == [75, None, None]

    started = save(3, {"session_id": "second", "date": "2026-12-05"}, workout_type=2, start=True)
    assert started["session"]["session_number"] == 76
    assert started["session"]["workout_type"] == 2
    assert started["session"]["exercises"][0]["sets"][0]["plan_weight"] == 0
    queue = started["workout"]
    residual = next(row["session_id"] for row in queue["sets"] if row["plan_weight"] == 20)
    assert residual != "second"
    assert next(row for row in queue["sets"] if row["plan_weight"] == 90)["session_id"] == "first"
    assert next(row for row in queue["sessions"] if row["session_id"] == "first")["removed_exercise_ids"] == ["leg-extension"]
    optional_sets = [row for row in queue["sets"] if row["session_id"] == "first" and row["exercise_id"] == "lateral-raise"]
    assert len(optional_sets) == 1 and optional_sets[0]["role"] == "warmup"
    assert all(row["session_number"] is None for row in queue["sessions"] if not row["date"])

    next_workout = save(4, {"session_id": residual, "date": "2026-12-08"}, start=True)
    assert next_workout["session"]["session_number"] == 77
    assert next_workout["session"]["exercises"][0]["sets"][0]["plan_weight"] == 20
    assert next_workout["workout"]["sessions"][0]["session_number"] == 75

    queued = save(5, {"session_id": "queued", "date": "", "queued_plan": True,
                      "exercises": [plan(shared, 40)]}, workout_type=2)
    assert queued["session"]["queued_plan"] is True
    save(6, {"session_id": "legacy-draft", "date": "", "exercises": []}, workout_type=2)
    legacy = save(7, {"session_id": "legacy-draft", "date": "2026-12-10"}, workout_type=2, start=True)
    assert next(row for row in legacy["workout"]["sessions"] if row["session_id"] == "queued")["queued_plan"] is True
    assert next(row for row in legacy["workout"]["sets"] if row["session_id"] == "queued")["plan_weight"] == 40
    dated = save(8, {"session_id": "queued", "date": "2026-12-11"}, workout_type=2, start=True)
    assert dated["session"]["queued_plan"] is True
    assert dated["session"]["exercises"][0]["sets"][0]["plan_weight"] == 40
    assert next(row for row in dated["workout"]["sessions"] if row["session_id"] == "queued")["date"] == "2026-12-11"

def test_guided_start_moves_one_overdue_plan_and_keeps_its_original_date():
    client, factory = make_client()
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    exercises = [{"exercise_id": "bench-press", "sets": [{"set_number": 1, "plan_reps": 8, "plan_weight": 30}]}]
    with factory() as db:
        user = add_user(db, "overdue-plan@example.test", "План")
        uid = str(user.id)
        db.add(StrengthState(user_id=user.id, version=1, workout_types=templates(), workouts=[
            {"session_id": "overdue", "session_number": 10, "workout_type": 1, "date": yesterday, "queued_plan": True, "exercises": exercises},
            {"session_id": "future", "session_number": 11, "workout_type": 1, "date": tomorrow, "queued_plan": True, "exercises": exercises},
            {"session_id": "overnight", "session_number": 12, "workout_type": 1, "date": yesterday,
             "queued_plan": True, "guided_original_date": "", "guided_opened_at": int((now - timedelta(days=1)).timestamp() * 1000),
             "exercises": exercises},
        ]))
        db.commit()
    login(client)

    def save(version, session_id, date, opened):
        return client.post("/api/apps/strength", json={
            "action": "saveSession", "target_user_id": uid, "workout_type": 1,
            "version": version, "guided_timezone": "UTC",
            "session": {"session_id": session_id, "session_number": None, "date": date, "guided_opened_at": opened},
        })

    start = int(now.timestamp() * 1000)
    blocked = save(1, "future", today, start).json()
    assert blocked == {"ok": False, "error": "Выберите сегодня или более позднюю дату для новой тренировки."}
    result = save(1, "overdue", today, start)
    assert result.json()["ok"], result.json()
    day = result.json()["session"]
    assert (day["session_number"], day["date"], day["guided_original_date"]) == (10, today, yesterday)
    assert day["exercises"] == exercises
    cancelled = save(2, "overdue", yesterday, None)
    assert cancelled.json()["ok"], cancelled.json()
    resumed = save(3, "overnight", today, start).json()
    assert resumed["ok"], resumed
    assert resumed["session"]["guided_original_date"] == ""
    blank_date = save(4, "overnight", "", None).json()
    assert blank_date["ok"], blank_date
    assert (blank_date["session"]["session_number"], blank_date["session"]["status"]) == (None, "planned")
    assert blank_date["session"]["exercises"] == exercises
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == UUID(uid)))
        assert {day["session_id"]: day["date"] for day in state.workouts} == {
            "overdue": yesterday, "future": tomorrow, "overnight": "",
        }


def test_starting_a_blank_draft_from_the_queue_does_not_leave_an_extra_draft():
    exercise = {"exercise_id": "bench-press", "exercise_name": "Жим штанги"}
    first = {"session_id": "first", "workout_type": 1, "created_at": "2026-12-01",
             "exercises": [{**exercise, "sets": [{"plan_weight": 0}]}]}
    blank = {"session_id": "blank", "workout_type": 2, "created_at": "2026-12-05",
             "exercises": [{**exercise, "sets": [{"role": "work"}]}]}
    dated, remaining = take_future_plans([first, blank], blank, [{**exercise, "active": True}], 2)
    assert dated[0]["sets"][0]["plan_weight"] == 0
    assert remaining == []

def test_a_note_does_not_skip_the_next_plan_and_blank_exercises_inherit_set_roles():
    bench = {"exercise_id": "bench", "exercise_name": "Жим", "active": True}
    row = {"exercise_id": "row", "exercise_name": "Тяга", "active": True}
    history = {"session_id": "dated", "session_number": 2, "date": "2026-12-01",
               "exercises": [{**row, "sets": [{"role": "warmup"}, {"role": "warmup"}, {"role": "work"}]}]}
    note = {"session_id": "note", "created_at": "2026-12-03",
            "exercises": [{**bench, "note": "Примечание к технике", "sets": [{}]}]}
    plan = {"session_id": "plan", "created_at": "2026-12-04",
            "exercises": [{**bench, "sets": [{"plan_weight": 50}]}]}
    blank = {"session_id": "blank", "workout_type": 2, "exercises": []}
    dated, remaining = take_future_plans([history, note, plan, blank], blank, [bench, row], 2)
    assert dated[0]["sets"][0]["plan_weight"] == 50
    assert [item["role"] for item in dated[1]["sets"]] == ["warmup", "warmup", "work"]
    assert remaining == [history, note]
