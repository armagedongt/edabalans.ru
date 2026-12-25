from copy import deepcopy
import os

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from app.importers.strength_exercise_catalog import normalize_exercise_catalog


NAMES = {
    "lat-pulldown": "Тяга верхнего блока сидя",
    "assisted-pull-up": "Подтягивания в гравитроне",
    "hip-thrust": "Ягодичный мост в тренажёре",
    "hip-thrust-barbell": "Ягодичный мост со штангой",
    "machine-lateral-raise": "Разведение рук в тренажёре",
    "gravitron-single-leg-press": "Жим платформы гравитрона одной ногой",
}


def test_optimized_exercise_media_keeps_original_urls_available():
    from app.app_routes import BASE_STRENGTH_EXERCISES
    from test_admin_apps import make_client, login

    client, _ = make_client()
    login(client)

    originals = [url for item in BASE_STRENGTH_EXERCISES for url in item.get("legacy_asset_urls", [])]
    retained = {
        "/assets/strength-exercises/629277bb0155927bc9c9.gif",
        "/assets/strength-exercises/697fa4cc026fbac70308.png",
    }
    assert retained.issubset(originals)
    for url in retained:
        response = client.get(url)
        assert response.status_code == 200 and response.content
        assert response.headers["cache-control"] == "private, no-store"


def test_exercise_media_rejects_unknown_asset():
    from test_admin_apps import make_client

    client, _ = make_client()
    assert client.get("/assets/strength-exercises/unknown.webp").status_code == 404


def session(number, exercise_id, note=""):
    return {"session_number": number, "session_id": f"session-{number}",
            "workout_type": 1, "date": "", "status": "filled",
            "exercises": [{"exercise_id": exercise_id, "exercise_name": "Старое название",
                           "note": note, "sets": [{"plan_weight": 30, "fact_weight": "",
                                                    "fact_reps": 12, "rpe": 8}]}]}


def test_explicit_transition_splits_history_without_changing_any_results():
    workouts = [session(7, "pullup"), session(8, "pullup", "Подтягивания в гравитроне"),
                session(9, "pullup")]
    before = deepcopy(workouts)
    after, settings = normalize_exercise_catalog(workouts, [], NAMES)
    assert [w["exercises"][0]["exercise_id"] for w in after] == [
        "lat-pulldown", "assisted-pull-up", "assisted-pull-up"]
    for old, new in zip(before, after):
        assert {k: v for k, v in old.items() if k != "exercises"} == {
            k: v for k, v in new.items() if k != "exercises"}
        assert old["exercises"][0]["sets"] == new["exercises"][0]["sets"]
        assert old["exercises"][0]["note"] == new["exercises"][0]["note"]
        assert new["exercises"][0]["legacy_exercise_id"] == "pullup"
    assert workouts == before
    assert normalize_exercise_catalog(after, settings, NAMES) == (after, settings)


def test_machine_bridge_and_one_leg_platform_press_are_distinct_from_other_movements():
    after, _ = normalize_exercise_catalog([
        session(1, "hip_bridge"), session(2, "hip-thrust"),
        session(3, "hip-thrust-barbell"),
        session(4, "legacy-t2-жим-в-гравитроне-без-отдыха")], [], NAMES)
    assert [w["exercises"][0]["exercise_id"] for w in after] == [
        "hip-thrust", "hip-thrust", "hip-thrust-barbell", "gravitron-single-leg-press"]
    assert after[1]["exercises"][0]["exercise_name"] == "Ягодичный мост в тренажёре"


@pytest.mark.parametrize(("old_id", "expected_id"), [
    ("extensions", "hyperextension"),
    ("squat", "back-squat"),
    ("row", "seated-row"),
    ("rdl", "romanian-deadlift"),
    ("incline_press", "incline-dumbbell-press"),
    ("triceps", "triceps-pushdown"),
    ("lateral_raise", "lateral-raise"),
    ("biceps", "standing-curl"),
    ("abductor", "hip-abduction"),
    ("close_grip_bench_press", "close-grip-bench-press"),
    ("legacy-t1-верх-блок-на-трицепс", "triceps-pushdown"),
    ("legacy-t1-жим-на-наклонной", "incline-dumbbell-press"),
    ("legacy-t1-жим-штанги", "bench-press"),
    ("legacy-t2-сгибание-ног", "leg-curl"),
    ("legacy-t2-румынка", "romanian-deadlift"),
    ("legacy-t1-грёбаная-тяга-в-тренажере", "seated-row"),
    ("legacy-t1-подтягивания", "assisted-pull-up"),
    ("legacy-t1-разведение-лежа", "dumbbell-fly"),
    ("legacy-t2-приседания", "back-squat"),
    ("legacy-t2-разведение-ног-с-наклоном-вперед", "hip-abduction"),
    ("legacy-t2-плечи-тренажер", "machine-lateral-raise"),
    ("legacy-t1-подтягивания-в-гравитроне", "assisted-pull-up"),
    ("legacy-t1-плечи-тренажер", "machine-lateral-raise"),
])
def test_agreed_legacy_movement_keeps_results_under_correct_canonical_exercise(old_id, expected_id):
    from app.app_routes import BASE_STRENGTH_EXERCISES

    names = {item["code"]: item["name"] for item in BASE_STRENGTH_EXERCISES}
    before = session(1, old_id, "Сохрани примечание")
    settings = [{"exercise_id": old_id, "workout_type": 1, "active": True, "sort_order": 3}]
    after, mapped_settings = normalize_exercise_catalog([before], settings, names)
    exercise = after[0]["exercises"][0]
    assert exercise["exercise_id"] == expected_id
    assert exercise["exercise_name"] == names[expected_id]
    assert exercise["sets"] == before["exercises"][0]["sets"]
    assert exercise["note"] == "Сохрани примечание"
    assert exercise["legacy_exercise_id"] == old_id
    assert mapped_settings[0]["exercise_id"] == expected_id
    assert mapped_settings[0]["active"] is True and mapped_settings[0]["sort_order"] == 3


def test_merging_aliases_keeps_active_template_position_and_other_templates():
    settings = [
        {"exercise_id": "machine-lateral-raise", "workout_type": 2, "active": False, "sort_order": 30},
        {"exercise_id": "legacy-t2-плечи-тренажер", "workout_type": 2, "active": True, "sort_order": 4},
        {"exercise_id": "legacy-t1-плечи-тренажер", "workout_type": 1, "active": False, "sort_order": 6},
        {"scope": "catalog", "exercise_id": "custom-personal", "exercise_name": "Свое упражнение"},
    ]
    _, after = normalize_exercise_catalog([], settings, NAMES)
    assert len(after) == 3
    assert after[0]["exercise_id"] == "machine-lateral-raise"
    assert after[0]["active"] is True and after[0]["sort_order"] == 4
    assert after[1]["workout_type"] == 1 and after[1]["active"] is False
    assert after[2] == settings[3]


def test_ambiguous_mixed_history_requires_marker_instead_of_guessing_from_weights():
    with pytest.raises(ValueError, match="explicit"):
        normalize_exercise_catalog([session(1, "pullup")], [], NAMES)


def test_colliding_results_refuse_conversion_without_changing_original():
    workout = session(1, "hip_bridge")
    workout["exercises"].append(session(2, "hip-thrust")["exercises"][0])
    before = deepcopy(workout)
    with pytest.raises(ValueError, match="combine results"):
        normalize_exercise_catalog([workout], [], NAMES)
    assert workout == before


@pytest.fixture
def migration_db(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import StrengthState, User
    from scripts import migrate_strength_exercise_catalog as migration

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(migration, "SessionLocal", factory)
    with factory() as db:
        users = [User(display_name="Selected", status="active"), User(display_name="Other", status="active")]
        db.add_all(users)
        db.flush()
        for user in users:
            db.add(StrengthState(user_id=user.id, version=3, workout_types=[],
                                 workouts=[session(1, "hip_bridge")], hidden_exercises=[]))
        db.commit()
        ids = [user.id for user in users]
    yield migration, factory, ids
    engine.dispose()


def test_cli_dry_run_changes_nothing_and_apply_only_changes_selected_profile(migration_db):
    from sqlalchemy import select
    from app.models import StrengthState

    migration, factory, ids = migration_db
    result = migration.run(user_id=str(ids[0]), expected_version=3)
    assert result["dry_run"] is True and result["changed"] is True
    with factory() as db:
        before = {s.user_id: (deepcopy(s.workouts), s.version) for s in db.scalars(select(StrengthState))}
    assert all(version == 3 and w[0]["exercises"][0]["exercise_id"] == "hip_bridge" for w, version in before.values())
    migration.run(user_id=str(ids[0]), expected_version=3, apply=True)
    with factory() as db:
        states = {s.user_id: s for s in db.scalars(select(StrengthState))}
        selected = states[ids[0]]
        other = states[ids[1]]
        assert selected.version == 4
        assert selected.workouts[0]["exercises"][0]["exercise_id"] == "hip-thrust"
        assert selected.workouts[0]["exercises"][0]["sets"] == before[ids[0]][0][0]["exercises"][0]["sets"]
        assert (other.workouts, other.version) == before[ids[1]]
    assert migration.run(user_id=str(ids[0]), expected_version=4, apply=True)["changed"] is False


def test_cli_refuses_changed_version_before_writing(migration_db):
    from sqlalchemy import select
    from app.models import StrengthState

    migration, factory, ids = migration_db
    with pytest.raises(ValueError, match="STRENGTH_STATE_CONFLICT"):
        migration.run(user_id=str(ids[0]), expected_version=2, apply=True)
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == ids[0]))
        assert state.version == 3
        assert state.workouts[0]["exercises"][0]["exercise_id"] == "hip_bridge"
