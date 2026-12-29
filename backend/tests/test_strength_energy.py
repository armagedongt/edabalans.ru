from copy import deepcopy
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select

from test_admin_apps import add_user, login, make_client
from test_strength_set_roles import save, setup_history

from app.app_routes import BASE_STRENGTH_EXERCISES
from app.models import MetabolismState, StrengthState

RULES = "/api/apps/strength/energy-rules"
ADMIN_RULES = "/admin" + RULES


def test_workout_rules_use_the_existing_versioned_store():
    client, _ = make_client()
    assert client.get(RULES).status_code == 401
    login(client)
    initial = client.get(RULES)
    assert initial.headers["Cache-Control"] == "no-store"
    original = initial.json()
    assert original["rules"]["recovery_percent"] == 10
    change = {"expected_version": original["version"], "rules": {**original["rules"], "recovery_percent": 15}}
    invalid = deepcopy(change)
    invalid["rules"]["recovery_percent"] = -1
    assert client.put(ADMIN_RULES, json=invalid).status_code == 422
    second = client.put(ADMIN_RULES, json=change).json()
    assert second["version"] == original["version"] + 1
    assert client.get(RULES).json() == second
    assert client.put(ADMIN_RULES, json=change).status_code == 409
    restored = client.post(f"{ADMIN_RULES}/restore/{original['version']}",
                           json={"expected_version": second["version"]}).json()
    assert restored["version"] == second["version"] + 1
    assert restored["rules"] == original["rules"]


def test_actual_duration_preserves_stable_session_and_older_editor():
    client, _, user_id, session = setup_history()
    after_edit = save(client, user_id, {**session, "actual_duration_minutes": 20}, 1)
    assert after_edit["session"]["actual_duration_minutes"] == 20
    assert save(client, user_id, {**session, "actual_duration_minutes": True}, 2)["ok"] is False
    after_legacy_save = save(client, user_id, session, 2)
    assert after_legacy_save["session"]["session_id"] == session["session_id"]
    assert after_legacy_save["session"]["actual_duration_minutes"] == 20
    assert save(client, user_id, {**session, "actual_duration_minutes": None}, 3)["session"]["actual_duration_minutes"] is None


def test_energy_uses_active_variant_only_for_selected_account():
    client, factory, user_id, _ = setup_history()
    with factory() as db:
        db.add(MetabolismState(user_id=UUID(user_id), active_variant=2,
                               variants={"1": {"weight": 70}, "2": {"weight": 80, "basal_adjustment": 120, "steps": 5000}}))
        other = add_user(db, "without-metabolism@example.test", "Клиент без метаболизма")
        db.add(StrengthState(user_id=other.id, workouts=[]))
        other_id = str(other.id)
        db.commit()
    def profile(target):
        response = client.get("/api/apps/strength", params={"action": "getWorkoutEnergy", "target_user_id": target})
        return response.json()["basal_profile"]
    picked = profile(user_id)
    assert picked["weight"] == 80 and picked["basal_adjustment"] == 120
    assert "steps" not in picked
    assert profile(other_id) is None


def test_catalog_requires_new_categories_and_can_classify_an_old_exercise():
    client, factory, user_id, _ = setup_history()
    assert len(BASE_STRENGTH_EXERCISES) == 52
    assert all(item["energy_category"] and item["energy_unit"] for item in BASE_STRENGTH_EXERCISES)
    with factory() as db:
        state = db.scalar(select(StrengthState))
        state.hidden_exercises = [{"scope": "catalog", "exercise_id": "custom-old", "exercise_name": "Старое упражнение"}]
        db.commit()
    def post(action, *, version=1, **data):
        return client.post("/api/apps/strength", json={"action": action, "version": version,
                           "target_user_id": user_id, "workout_type": 1, **data}).json()
    new = {"exercise_id": "custom-new", "exercise_name": "Новое упражнение", "source": "custom", "active": True}
    assert post("saveExerciseCatalog", exercises=[new])["ok"] is False
    assert post("saveExerciseEnergy", exercise_id="bench-press", energy_category="light", energy_unit="reps")["ok"] is False
    assert post("saveExerciseEnergy", exercise_id="custom-old", energy_category="light", energy_unit="seconds")["ok"]
    existing = {"exercise_id": "custom-old", "exercise_name": "Старое упражнение", "source": "custom", "active": True}
    assert post("saveExerciseCatalog", version=2, exercises=[existing, {**new, "energy_category": "heavy", "energy_unit": "per_side"}])["ok"]
    workout = client.get("/api/apps/strength", params={"action": "getWorkout", "target_user_id": user_id}).json()["workout"]
    catalog = {item["exercise_id"]: item for item in workout["exercise_catalog"]}
    assert catalog["custom-old"]["energy_unit"] == "seconds"
    assert catalog["custom-new"]["energy_category"] == "heavy"


def test_historical_aliases_inherit_energy_metadata_without_changing_the_workout():
    client, factory, user_id, session = setup_history()
    session["exercises"] = [
        {**session["exercises"][0], "exercise_id": code, "exercise_name": code}
        for code in ("incline_press", "pullup", "lateral_raise", "unknown-old-exercise")
    ]
    with factory() as db:
        state = db.scalar(select(StrengthState))
        state.workouts = [session]
        state.hidden_exercises = [{"scope": "energy", "exercise_id": "lateral_raise",
                                   "energy_category": "medium", "energy_unit": "per_side"}]
        db.commit()
    workout = client.get("/api/apps/strength", params={"action": "getWorkout", "target_user_id": user_id}).json()["workout"]
    catalog = {item["exercise_id"]: item for item in workout["exercise_catalog"]}
    assert (catalog["incline_press"]["energy_category"], catalog["incline_press"]["energy_unit"]) == ("medium", "reps")
    assert (catalog["pullup"]["energy_category"], catalog["pullup"]["energy_unit"]) == ("medium", "reps")
    assert (catalog["lateral_raise"]["energy_category"], catalog["lateral_raise"]["energy_unit"]) == ("medium", "per_side")
    assert not catalog["unknown-old-exercise"].get("energy_category")
    assert [exercise["exercise_id"] for exercise in workout["session_exercises"]] == [
        exercise["exercise_id"] for exercise in session["exercises"]
    ]


def test_timer_round_trip_and_old_client_preservation():
    client, _, user_id, session = setup_history()
    started = 1790000000000
    ended = started + 52 * 60 * 1000
    assert save(client, user_id, {**session, "timer_started_at": started}, 1)["ok"]
    assert save(client, user_id, {**session, "timer_finished_at": started - 1}, 2)["error"] == "INVALID_WORKOUT_TIMER"
    assert save(client, user_id, {**session, "duration_source": "bad"}, 2)["error"] == "INVALID_WORKOUT_TIMER"
    assert save(client, user_id, {**session, "timer_finished_at": ended, "actual_duration_minutes": 52,
                                  "duration_source": "activity"}, 2)["ok"]
    assert save(client, user_id, session, 3)["ok"]
    result = client.get("/api/apps/strength", params={"action": "getWorkout", "target_user_id": user_id}).json()
    stored = result["workout"]["sessions"][0]
    assert (stored["timer_started_at"], stored["timer_finished_at"], stored["actual_duration_minutes"]) == (started, ended, 52)
    assert stored["duration_source"] == "activity"
    assert save(client, user_id, {**session, "actual_duration_minutes": 40, "duration_source": "confirmed"}, 4)["ok"]
    result = client.get("/api/apps/strength", params={"action": "getWorkout", "target_user_id": user_id}).json()
    assert result["workout"]["sessions"][0]["duration_source"] == "confirmed"



def test_initial_load_carries_ordered_exercises_for_a_template_without_workout_history():
    client, factory, user_id, _ = setup_history()
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == UUID(user_id)))
        state.workout_types = [{"workout_type": 1, "active": True}, {"workout_type": 2, "active": True}]
        first, second = [item["code"] for item in BASE_STRENGTH_EXERCISES[:2]]
        state.hidden_exercises = [
            {"exercise_id": first, "workout_type": 2, "active": True, "sort_order": 2},
            {"exercise_id": second, "workout_type": 2, "active": True, "sort_order": 1},
        ]
        db.commit()
    response = client.get("/api/apps/strength", params={
        "action": "getWorkout", "target_user_id": user_id, "initial": 1,
    }).json()["workout"]
    assert response["selected_type"] == 1
    assert response["template_catalog_ids"]["2"] == [second, first]


def test_guided_workout_timing_survives_reload_and_legacy_save():
    client, _, user_id, _ = setup_history()
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    opened = int(now.timestamp() * 1000) - 25 * 60 * 1000
    last_fact = opened + 24 * 60 * 1000
    session = {"session_id": "guided-draft", "date": now.date().isoformat(),
               "exercises": [{"exercise_id": "bench_press", "sets": [{"set_number": 1, "plan_reps": 8}]}]}
    assert save(client, user_id, {**session, "guided_opened_at": opened}, 1)["ok"]
    assert save(client, user_id, {**session, "guided_last_fact_at": last_fact,
                                  "timer_started_at": last_fact}, 2)["ok"]
    assert save(client, user_id, {**session, "guided_finished_at": last_fact - 1}, 3)["error"] == "INVALID_WORKOUT_TIMER"
    finished = {**session, "guided_finished_at": last_fact + 1000,
                "timer_finished_at": last_fact, "actual_duration_minutes": 42}
    assert save(client, user_id, finished, 3)["ok"]
    assert save(client, user_id, session, 4)["ok"]

    params = {"action": "getWorkout", "target_user_id": user_id}
    stored = next(row for row in client.get("/api/apps/strength", params=params).json()["workout"]["sessions"]
                  if row["session_id"] == "guided-draft")
    assert stored["guided_opened_at"] == opened
    assert stored["guided_last_fact_at"] == last_fact
    assert stored["guided_finished_at"] == last_fact + 1000
    assert stored["timer_finished_at"] == last_fact
    assert stored["actual_duration_minutes"] == 42


def test_guided_start_rejects_backdating_or_reusing_a_dated_workout_with_fact():
    client, _, user_id, saved = setup_history()
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    opened = int(now.timestamp() * 1000)
    today = now.date().isoformat()
    workout = {"session_id": "new-draft", "guided_opened_at": opened, "exercises": []}
    yesterday = (now.date() - timedelta(days=1)).isoformat()

    assert save(client, user_id, {**workout, "date": yesterday}, 1)["ok"] is False
    assert save(client, user_id, {**saved, "date": today, "guided_opened_at": opened}, 1)["ok"] is False
    historical_draft = {"session_id": "historical-plan", "date": yesterday, "exercises": []}
    assert save(client, user_id, historical_draft, 1)["ok"]
    assert save(client, user_id, {**historical_draft, "date": today, "guided_opened_at": opened}, 2)["ok"] is False
    assert save(client, user_id, {**workout, "date": today}, 2)["ok"]

    params = {"action": "getWorkout", "target_user_id": user_id}
    sessions = client.get("/api/apps/strength", params=params).json()["workout"]["sessions"]
    assert {row["session_id"]: row["date"] for row in sessions} == {
        "role-session": saved["date"], "historical-plan": yesterday, "new-draft": today,
    }


def test_strength_session_owner_guard_rejects_stale_tab_before_writing():
    client, _, user_id, session = setup_history()
    request = {"action": "saveSession", "target_user_id": user_id, "version": 1,
               "workout_type": 1, "session": session, "expected_user_id": str(UUID(int=1))}
    url = "/api/apps/strength"
    assert client.post(url, json=request).json()["error"] == "STRENGTH_STATE_CONFLICT"
    assert client.post(url, json={**request, "expected_user_id": user_id}).json()["ok"]
