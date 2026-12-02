from uuid import UUID
from copy import deepcopy

import pytest
from sqlalchemy import select

from app.models import StrengthState, AdminAppEdit
from app.strength_templates import normalize_templates
from test_admin_apps import make_client, add_user, login


def templates():
    return [{"workout_type": n, "title": f"Шаблон {n}", "active": True, "sort_order": n} for n in (1, 2, 3)]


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
