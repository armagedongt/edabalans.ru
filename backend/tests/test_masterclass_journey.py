import os
import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("ADMIN_PASSWORD", "test-app-secret")
os.environ.setdefault("APP_AUTH_SECRET", "test-client-session-secret")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.auth import require_admin  # noqa: E402
from app.app_auth import create_placement_token  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.main import app  # noqa: E402
import app.main as main_module  # noqa: E402
import app.masterclass_routes as masterclass_routes_module  # noqa: E402
from app.masterclass_routes import current_required_step_ids  # noqa: E402
from app.legal_service import LEGAL_DOCUMENTS  # noqa: E402
from app.masterclass_offer_catalog import OFFER_CARD_COPY, OFFER_PRODUCTS  # noqa: E402
from app.course_structure_service import (  # noqa: E402
    course_context,
    effective_required_check_ids,
    effective_required_step_ids,
)
from app.masterclass_article_components import render_masterclass_component  # noqa: E402
from app.models import (  # noqa: E402
    ContentItem, ContentItemVersion, ContentSource, DqsState,
    MasterclassDayProgress, MasterclassEvent, MasterclassNotification,
    MasterclassStepProgress,
    MessengerAccount, MessengerLinkToken, OfferCheckout, OfferStage, Payment, Product,
    QuestionnaireAnswer, QuestionnaireRun, Resource, User, UserAccess, UserEmail,
    UserLegalAcceptance, UserOffer, AccountCredential, UserCoursePolicy,
)
from app.account_security import password_hash  # noqa: E402
from scripts.generate_masterclass_offer_simulator import (  # noqa: E402
    course_offer_scenarios,
    render_simulator,
)


TEST_SETTINGS = Settings(
    database_url="sqlite+pysqlite:///:memory:",
    admin_password="test-app-secret",
    app_auth_secret="test-client-session-secret",
    telegram_test_bot_username="EdabalansTestBot",
    account_telegram_bot_username="EdabalansTestBot",
    account_max_bot_username="EdabalansMaxTestBot",
)


def teardown_function() -> None:
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def test_editorial_list_profiles_current_git_archives_and_current_recipe_originals(monkeypatch):
    import app.course_material_service as service
    from app.masterclass_editorial import EDITABLE_MATERIALS
    client, _ = setup()
    steps = [{"id": ident, "kind": "article", "title": ident} for ident in EDITABLE_MATERIALS]
    steps.append({"id": "day-15-recipe-test-original", "kind": "article", "title": "Текущий рецепт",
                  "nested": True, "required": False, "parentStepId": "day-15-recipes-part-2"})
    monkeypatch.setattr(service, "course_context", lambda db: SimpleNamespace(days={1: {"steps": steps}}))
    response = client.get("/admin/api/courses/masterclass-21/materials")
    assert response.status_code == 200
    rows = {row["step_id"]: row for row in response.json()["materials"]}
    current = rows["day-01-article-02"]["publication_profile"]
    assert current == {"type": "git", "api_path": "/admin/api/editorial/masterclass/materials/day-01-article-02",
                       "source_path": EDITABLE_MATERIALS["day-01-article-02"]}
    assert len(rows) == len(steps)
    for ident, path in EDITABLE_MATERIALS.items():
        if ident.startswith("day-07-recipe-"):
            profile = rows[ident]["publication_profile"]
            assert profile["type"] == "archive" and profile["source_path"] == path
            assert "api_path" not in profile
    assert "publication_profile" not in rows["day-15-recipe-test-original"]
    recipe = client.get("/admin/api/courses/masterclass-21/materials/day-15-recipe-test-original")
    assert recipe.status_code == 200
    assert "recipe_authoring" in recipe.json() and recipe.json().get("source") != "git_markdown"


def test_git_authoring_runtime_hash_proves_exact_reader_original_and_detects_queued_release(monkeypatch, tmp_path):
    import app.course_material_routes as routes
    import app.course_material_service as service
    from app.masterclass_editorial import editable_material_path
    client, factory = setup()
    step_id = "day-01-article-02"
    local = tmp_path / "original.md"
    source = "# Служебный заголовок\r\n\r\n<!-- step_id: day-01-article-02 -->\r\n\r\n## Раздел\r\n\r\nТочное тело.\r\n"
    local.write_bytes(source.encode("utf-8"))
    deployed = source.replace("\r\n", "\n")
    monkeypatch.setattr(service, "local_editable_material", lambda ident: local)
    monkeypatch.setattr(routes, "local_editable_material", lambda ident: local)
    main = {"content": deployed, "sha": "a" * 40}

    class Editor:
        def load(self, ident):
            assert ident == step_id
            return {"main": dict(main), "draft": None, "draft_base_main_sha": None}

    monkeypatch.setattr(routes, "editorial_editor", lambda: Editor())

    class API:
        def request(self, method, path):
            assert method == "GET"
            response = client.get(path)
            assert response.status_code == 200
            return response.json()

    item = {"api_path": "/admin/api/editorial/masterclass/materials/" + step_id, "title": "Материал"}
    remote = API().request("GET", item["api_path"])
    runtime_hash = remote["runtime_source"]["sha256"]
    assert runtime_hash == hashlib.sha256(remote["main"]["content"].encode("utf-8")).hexdigest()
    course_source = client.get("/admin/api/courses/masterclass-21/materials/" + step_id).json()
    assert course_source["source_content"] == deployed
    assert runtime_hash == hashlib.sha256(course_source["source_content"].encode("utf-8")).hexdigest()
    authoring = client.get(item["api_path"]).json()
    assert authoring["runtime_source"]["path"] == editable_material_path(step_id)
    with factory() as db:
        reader = service.published_materials(db, allowed_days={1}, step_id=step_id)["materials"][step_id]
    assert reader["html"] == course_source["html"] and "Точное тело." in reader["html"]
    assert "Служебный заголовок" not in reader["html"] and "source_content" not in reader
    main.update(content=deployed.replace("Точное тело.", "Очередь выпуска."), sha="b" * 40)
    queued = API().request("GET", item["api_path"])
    assert queued["runtime_source"]["sha256"] != hashlib.sha256(queued["main"]["content"].encode("utf-8")).hexdigest()
    assert queued["runtime_source"]["sha256"] == runtime_hash  # Remote Git hash is not runtime proof.


def test_source_current_profile_follows_original_into_database_version(monkeypatch, tmp_path):
    import app.course_material_service as service
    client, factory = setup()
    root = tmp_path / "content"
    (root / "source-current").mkdir(parents=True)
    (root / "source-current" / "fallback.md").write_text("## Материал\n\nИсходное тело.\n", encoding="utf-8")
    step = {"id": "day-03-article-02", "kind": "article", "title": "Материал", "contentAsset": "fallback.md"}
    monkeypatch.setattr(service, "COURSE_CONTENT_ROOT", root)
    monkeypatch.setattr(service, "course_context", lambda db: SimpleNamespace(days={3: {"steps": [step]}}))
    rows = client.get("/admin/api/courses/masterclass-21/materials").json()["materials"]
    assert rows[0]["publication_profile"]["type"] == "api"
    assert "api_path" not in rows[0]["publication_profile"]
    import hashlib
    original = (root / "source-current" / "fallback.md").read_text(encoding="utf-8")
    with factory() as db:
        service.publish_material(db, step_id=step["id"], content="## DB оригинал\n\nДействующий текст.\n",
                                 content_format="markdown", expected_version=0, admin="test",
                                 expected_source_hash=hashlib.sha256(original.encode("utf-8")).hexdigest())
    after = client.get("/admin/api/courses/masterclass-21/materials").json()["materials"]
    assert after[0]["publication_profile"]["type"] == "api"
    material = client.get("/admin/api/courses/masterclass-21/materials/" + step["id"]).json()
    assert material["source_provenance"] == "editorial_source" and "DB оригинал" in material["source_content"]


def test_other_course_material_list_does_not_get_masterclass_git_profiles():
    client, _ = setup()
    response = client.get("/admin/api/courses/calories/materials")
    assert response.status_code == 200
    assert response.json()["materials"]
    assert all("publication_profile" not in row for row in response.json()["materials"])


def test_optional_course_steps_do_not_block_required_progression():
    _, factory = setup()
    with factory() as db:
        context = course_context(db)
        required = {
            day: [
                index for index, step in enumerate(context.days[day]["steps"])
                if step.get("required", True)
                and not step.get("hidden", False)
                and not step.get("locked", False)
            ]
            for day in (7, 8, 9, 15, 16)
        }
    assert required[7] == [0, 1]
    assert required[8] == []
    assert required[9] == [0]
    assert required[15] == [0]
    assert required[16] == [0]
    assert current_required_step_ids(context, 9) == ["day-09-article-01"]

    old_progress = MasterclassDayProgress(
        day_number=9,
        structure_revision_no=1,
        required_step_ids=["day-09-article-01"],
        required_check_ids=[],
        checkmarks={},
    )
    assert effective_required_step_ids(context, old_progress, 9) == [
        "day-09-article-01"
    ]


def test_course_structure_editor_publishes_one_version_and_runtime_uses_it():
    client, _ = setup()
    response = client.get("/admin/api/courses/masterclass-21/structure")
    assert response.status_code == 200
    payload = response.json()
    manifest = payload["active"]["manifest"]
    original_title = manifest["days"][0]["title"]
    manifest["days"][0]["title"] = "Новое название первого дня"
    manifest["days"][8]["steps"][0]["locked"] = True
    manifest["days"][8]["steps"][0]["badge"] = "Скоро"

    saved = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": payload["active"]["version"], "manifest": manifest},
    )
    assert saved.status_code == 200
    assert saved.json()["active"]["version"] == payload["active"]["version"] + 1
    assert saved.json()["active"]["manifest"]["days"][0]["steps"][1][
        "contentPageTitle"
    ] == "Как вести дневник питания"
    assert saved.json()["active"]["manifest"]["days"][8]["steps"][0]["locked"] is True
    assert saved.json()["active"]["manifest"]["days"][8]["steps"][0]["badge"] == "Скоро"

    runtime = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    )
    assert runtime.status_code == 200
    assert runtime.json()["days"][0]["title"] == "Новое название первого дня"

    conflict_manifest = payload["active"]["manifest"]
    conflict_manifest["days"][0]["title"] = original_title
    conflict = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": payload["active"]["version"], "manifest": conflict_manifest},
    )
    assert conflict.status_code == 409


def test_recipe_day_articles_are_not_delivered_without_recipe_access(ordinary_material_sources):
    client, factory = setup()
    manifest = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    )
    assert manifest.status_code == 200
    day_seven = manifest.json()["days"][6]
    visible = [step for step in day_seven["steps"] if not step.get("hidden")]
    assert day_seven["accessDenied"] is True
    assert len(visible) == 1
    assert visible[0]["accessGate"] is True
    assert visible[0]["kind"] == "offer"
    assert visible[0]["placement"] == "recipes-part-1-gate"
    assert visible[0]["id"] == "day-07-offer"
    assert visible[0]["event"] == "recipes_part_1_offer_reopened"
    day_eight = manifest.json()["days"][7]
    day_eight_visible = [
        step for step in day_eight["steps"] if not step.get("hidden")
    ]
    assert day_eight["accessDenied"] is True
    assert len(day_eight_visible) == 1
    assert day_eight_visible[0]["kind"] == "offer"
    assert day_eight_visible[0]["placement"] == "recipes-part-1-gate"
    assert day_eight_visible[0]["id"] == "day-08-offer"
    assert day_eight_visible[0]["event"] == "recipes_part_1_last_day_opened"

    published = client.put(
        "/admin/api/courses/masterclass-21/materials/day-06-article-03",
        json={"expected_version": 0, "content": "Закрытый рецепт", "format": "markdown"},
    )
    assert published.status_code == 200
    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(
            MasterclassDayProgress(
                user_id=user_id,
                day_number=7,
                first_opened_at=datetime.now(timezone.utc),
                timezone_name="Europe/Moscow",
                structure_revision_no=1,
                required_step_ids=[],
                required_check_ids=[],
                checkmarks={},
            )
        )
        db.commit()

    materials = client.get(
        "/api/masterclass/course/materials?email=member@example.test"
        "&step_id=day-06-article-03"
    )
    assert materials.status_code == 200
    assert materials.json()["materials"] == {}
    assert client.get(
        "/api/masterclass/course/content/34-five-tastes.md"
        "?email=member@example.test"
    ).status_code == 404

    with factory() as db:
        user_id = db.scalar(select(User.id))
        recipes = db.scalar(select(Resource).where(Resource.code == "ACCESS_RECIPES"))
        db.add(
            UserAccess(
                user_id=user_id,
                resource_id=recipes.id,
                source="test",
                granted_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

    unlocked = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    ).json()
    assert unlocked["days"][6]["accessDenied"] is False
    unlocked_ids = [
        step["id"]
        for step in unlocked["days"][6]["steps"]
        if not step.get("hidden")
    ]
    assert "day-06-article-03" in unlocked_ids
    assert all(not step.get("accessGate") for step in unlocked["days"][6]["steps"])
    materials = client.get(
        "/api/masterclass/course/materials?email=member@example.test"
        "&step_id=day-06-article-03"
    )
    assert materials.status_code == 200
    assert materials.json()["materials"]["day-06-article-03"]["html"]
    assert client.get(
        "/api/masterclass/course/content/34-five-tastes.md"
        "?email=member@example.test"
    ).status_code == 200


def test_locked_course_step_is_not_delivered_or_completable_and_rejoins_after_unlock():
    client, _ = setup()
    editor = client.get("/admin/api/courses/masterclass-21/structure").json()
    manifest = editor["active"]["manifest"]
    step = next(item for item in manifest["days"][0]["steps"] if item["id"] == "day-01-article-03")
    step_id = step["id"]
    step_index = next(
        index
        for index, item in enumerate(manifest["days"][0]["steps"])
        if item["id"] == step_id
    )

    published = client.put(
        f"/admin/api/courses/masterclass-21/materials/{step_id}",
        json={"expected_version": 0, "content": "Тестовый материал", "format": "markdown"},
    )
    assert published.status_code == 200

    step["locked"] = True
    step["badge"] = "Скоро"
    locked = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": editor["active"]["version"], "manifest": manifest},
    )
    assert locked.status_code == 200
    locked_step = next(
        item
        for item in locked.json()["active"]["manifest"]["days"][0]["steps"]
        if item["id"] == step_id
    )
    assert locked_step["locked"] is True

    materials = client.get(
        "/api/masterclass/course/materials?email=member@example.test"
    )
    assert materials.status_code == 200
    assert step_id not in materials.json()["materials"]

    opened = client.post(
        "/api/masterclass/course/days/1/open",
        json={"email": "member@example.test"},
    )
    assert opened.status_code == 200
    first = client.post(
        "/api/masterclass/course/days/1/steps/0/complete",
        json={"email": "member@example.test"},
    )
    assert first.status_code == 200
    rejected = client.post(
        f"/api/masterclass/course/days/1/steps/{step_index}/complete",
        json={"email": "member@example.test"},
    )
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["reason"] == "step_locked"

    current = locked.json()
    unlocked_manifest = current["active"]["manifest"]
    unlocked_step = next(
        item for item in unlocked_manifest["days"][0]["steps"] if item["id"] == step_id
    )
    unlocked_step["locked"] = False
    unlocked = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={
            "expected_version": current["active"]["version"],
            "manifest": unlocked_manifest,
        },
    )
    assert unlocked.status_code == 200
    active = unlocked.json()["active"]
    reopened_step = next(
        item
        for item in active["manifest"]["days"][0]["steps"]
        if item["id"] == step_id
    )
    assert reopened_step["requiredForAllAfterRevision"] == active["version"]
    after_unlock = client.get(
        "/api/masterclass/course?email=member@example.test"
    ).json()["days"][0]
    assert after_unlock["required_steps_total"] >= 2


def test_course_structure_history_restore_keeps_new_check_hidden_and_stable():
    client, _ = setup()
    initial = client.get("/admin/api/courses/masterclass-21/structure").json()
    manifest = initial["active"]["manifest"]
    original_title = manifest["days"][0]["title"]
    manifest["days"][0]["title"] = "Временная редакция"
    manifest["days"][0]["checks"].append({
        "id": None,
        "text": "Новый пункт",
        "required": True,
        "hidden": False,
    })
    published = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": initial["active"]["version"], "manifest": manifest},
    )
    assert published.status_code == 200
    new_check_id = published.json()["active"]["manifest"]["days"][0]["checks"][-1]["id"]

    restored = client.post(
        "/admin/api/courses/masterclass-21/structure/versions/1/restore",
        json={"expected_version": published.json()["active"]["version"]},
    )
    assert restored.status_code == 200
    body = restored.json()
    assert body["active"]["manifest"]["days"][0]["title"] == original_title
    restored_check = next(
        item for item in body["active"]["manifest"]["days"][0]["checks"]
        if item["id"] == new_check_id
    )
    assert restored_check["hidden"] is True
    assert [item["version"] for item in body["history"]][:3] == [3, 2, 1]
    assert sum(1 for item in body["history"] if item["active"]) == 1


def test_assignment_check_ids_survive_reorder_hide_and_reactivation():
    client, factory = setup()
    before = client.get("/api/masterclass/course?email=member@example.test").json()
    assert before["days"][0]["opened"] is True
    editor = client.get("/admin/api/courses/masterclass-21/structure").json()
    manifest = editor["active"]["manifest"]
    checks = manifest["days"][0]["checks"]
    first_id = checks[0]["id"]
    checks.append({"id": None, "text": "Новый пункт", "required": True, "hidden": False})
    checks[0]["hidden"] = True
    checks[0], checks[1] = checks[1], checks[0]
    changed = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": editor["active"]["version"], "manifest": manifest},
    )
    assert changed.status_code == 200
    changed_body = changed.json()
    changed_checks = changed_body["active"]["manifest"]["days"][0]["checks"]
    assert next(item for item in changed_checks if item["id"] == first_id)["hidden"] is True
    new_id = next(item["id"] for item in changed_checks if item["text"] == "Новый пункт")
    assert new_id.startswith("day-1-check-")

    old_participant = client.get(
        "/api/masterclass/course?email=member@example.test"
    ).json()["days"][0]
    assert old_participant["check_count"] == sum(
        not item["hidden"] for item in changed_checks
    )
    with factory() as db:
        progress = db.scalar(select(MasterclassDayProgress).where(
            MasterclassDayProgress.day_number == 1
        ))
        required = effective_required_check_ids(course_context(db), progress, 1)
        assert first_id not in required
        assert new_id not in required

    next(item for item in changed_checks if item["id"] == first_id)["hidden"] = False
    reactivated = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={
            "expected_version": changed_body["active"]["version"],
            "manifest": changed_body["active"]["manifest"],
        },
    )
    assert reactivated.status_code == 200
    visible_first = next(
        item for item in reactivated.json()["active"]["manifest"]["days"][0]["checks"]
        if item["id"] == first_id
    )
    assert visible_first["requiredForAllAfterRevision"] == reactivated.json()["active"]["version"]
    with factory() as db:
        progress = db.scalar(select(MasterclassDayProgress).where(
            MasterclassDayProgress.day_number == 1
        ))
        assert first_id in effective_required_check_ids(course_context(db), progress, 1)


def test_editor_sanitizes_allowed_html_fragments():
    client, _ = setup()
    editor = client.get("/admin/api/courses/masterclass-21/structure").json()
    manifest = editor["active"]["manifest"]
    manifest["days"][0]["intro"] = (
        '<strong onclick="alert(1)">Важно</strong>'
        '<script>alert(2)</script>'
        '<a href="javascript:alert(3)">ссылка</a>'
    )
    saved = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": editor["active"]["version"], "manifest": manifest},
    )
    assert saved.status_code == 200
    sanitized = saved.json()["active"]["manifest"]["days"][0]["intro"]
    assert sanitized == "<strong>Важно</strong><a>ссылка</a>"


def test_editor_hides_material_without_reindexing_and_rejects_addition():
    client, _ = setup()
    before = client.get(
        "/api/masterclass/course?email=member@example.test"
    ).json()["days"][0]
    editor = client.get("/admin/api/courses/masterclass-21/structure").json()
    manifest = editor["active"]["manifest"]
    first_id = manifest["days"][0]["steps"][0]["id"]
    second_id = manifest["days"][0]["steps"][1]["id"]
    manifest["days"][0]["steps"][0]["hidden"] = True
    hidden = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": editor["active"]["version"], "manifest": manifest},
    )
    assert hidden.status_code == 200
    active_steps = hidden.json()["active"]["manifest"]["days"][0]["steps"]
    assert active_steps[0]["id"] == first_id
    assert active_steps[1]["id"] == second_id

    after = client.get(
        "/api/masterclass/course?email=member@example.test"
    ).json()["days"][0]
    assert after["required_steps_total"] == before["required_steps_total"] - 1
    hidden_complete = client.post(
        "/api/masterclass/course/days/1/steps/0/complete",
        json={"email": "member@example.test"},
    )
    assert hidden_complete.status_code == 404

    current = hidden.json()
    invalid = current["active"]["manifest"]
    invalid["days"][0]["steps"].append(dict(invalid["days"][0]["steps"][1]))
    invalid["days"][0]["steps"][-1]["id"] = "day-01-new-material"
    rejected = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": current["active"]["version"], "manifest": invalid},
    )
    assert rejected.status_code == 422

    reordered = current["active"]["manifest"]
    reordered["days"][0]["steps"][0], reordered["days"][0]["steps"][1] = (
        reordered["days"][0]["steps"][1],
        reordered["days"][0]["steps"][0],
    )
    rejected = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": current["active"]["version"], "manifest": reordered},
    )
    assert rejected.status_code == 422


def test_editor_rejects_material_asset_edit_and_unsafe_media_url():
    client, _ = setup()
    editor = client.get("/admin/api/courses/masterclass-21/structure").json()
    manifest = editor["active"]["manifest"]
    manifest["days"][0]["steps"][1]["contentAsset"] = "missing-material.txt"
    broken = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": editor["active"]["version"], "manifest": manifest},
    )
    assert broken.status_code == 422
    assert "нельзя менять" in broken.json()["detail"]

    manifest = client.get(
        "/admin/api/courses/masterclass-21/structure"
    ).json()["active"]["manifest"]
    manifest["days"][0]["image"] = 'https://example.test/a.jpg" onerror="alert(1)'
    unsafe = client.put(
        "/admin/api/courses/masterclass-21/structure",
        json={"expected_version": editor["active"]["version"], "manifest": manifest},
    )
    assert unsafe.status_code == 422
    assert "Недопустимые символы" in unsafe.json()["detail"]


def test_course_material_publisher_preserves_article_semantics_and_runtime_override():
    client, factory = setup()
    listed = client.get("/admin/api/courses/masterclass-21/materials")
    assert listed.status_code == 200
    listed_ids = {item["step_id"] for item in listed.json()["materials"]}
    with factory() as db:
        context = course_context(db)
        expected_ids = {
            step["id"]
            for day in context.days.values()
            for step in day.get("steps", [])
            if step.get("kind") == "article"
            and step.get("contentKind") != "tutorial"
        }
    assert listed_ids == expected_ids
    assert "day-01-article-02" in listed_ids
    assert "day-01-article-tutorial" in listed_ids
    assert "day-01-questionnaire" not in listed_ids

    current = client.get(
        "/admin/api/courses/masterclass-21/materials/day-01-article-02"
    )
    assert current.status_code == 200
    assert current.json()["version"] == 0
    assert current.json()["published"] is True
    assert current.json()["source"] == "git_markdown"
    from app.masterclass_editorial import local_editable_material
    assert current.json()["source_content"] == local_editable_material("day-01-article-02").read_text(encoding="utf-8")
    assert current.json()["source_format"] == "markdown"
    assert current.json()["source_provenance"] == "git_markdown"
    assert current.json()["html"]

    blocked_legacy_publish = client.put(
        "/admin/api/courses/masterclass-21/materials/day-01-article-02",
        json={"expected_version": 0, "content": "Дубль", "format": "markdown"},
    )
    assert blocked_legacy_publish.status_code == 409
    assert "каноническим Markdown" in blocked_legacy_publish.json()["detail"]

    source = (
        '<h2>Что важно</h2><p>Абзац <strong>с акцентом</strong> и '
        '<a href="https://example.test/read" onclick="bad()">ссылкой</a>.</p>'
        '<ul><li>Первый пункт.</li><li>Второй пункт.</li></ul>'
        '<blockquote>Сильная самостоятельная мысль.</blockquote>'
        '<aside class="made-up"><strong>Важно</strong><p>Один тип плашки.</p></aside>'
        '<figure><img src="https://cdn.example.test/plate.jpg" alt="Тарелка" '
        'onerror="bad()"><figcaption>Пример тарелки</figcaption></figure>'
        '<section class="article-gallery" data-gallery="true" '
        'data-component="image-slider"><button class="gallery-next" '
        'data-slide="1">Подмена компонента</button></section>'
        '<script>alert(1)</script>'
    )
    published = client.put(
        "/admin/api/courses/masterclass-21/materials/day-01-article-03",
        json={"expected_version": 0, "content": source, "format": "html"},
    )
    assert published.status_code == 200
    body = published.json()
    assert body["version"] == 1
    assert body["published"] is True
    assert '<aside class="editorial-note">' in body["html"]
    assert 'target="_blank" rel="noopener"' in body["html"]
    assert 'loading="lazy"' in body["html"]
    assert "onclick" not in body["html"]
    assert "onerror" not in body["html"]
    assert "script" not in body["html"]
    assert 'class="article-gallery"' not in body["html"]
    assert "data-gallery" not in body["html"]
    assert "data-component" not in body["html"]
    assert "data-slide" not in body["html"]

    denied = client.get(
        "/api/masterclass/course/materials?email=other@example.test"
    )
    assert denied.status_code == 403
    runtime = client.get(
        "/api/masterclass/course/materials?email=member@example.test"
    )
    assert runtime.status_code == 200
    assert runtime.json()["materials"]["day-01-article-03"]["html"] == body["html"]
    selected = client.get(
        "/api/masterclass/course/materials?email=member@example.test"
        "&step_id=day-01-article-03"
    )
    assert selected.status_code == 200
    assert selected.json()["materials"] == {
        "day-01-article-03": runtime.json()["materials"]["day-01-article-03"]
    }
    assert client.get(
        "/api/masterclass/course/materials?email=other@example.test"
        "&step_id=day-01-article-03"
    ).status_code == 403
    for absent_id in ("day-03-article-02", "day-01-questionnaire", "unknown"):
        assert client.get(
            "/api/masterclass/course/materials?email=member@example.test"
            f"&step_id={absent_id}"
        ).json()["materials"] == {}
    with factory() as db:
        source_row = db.scalar(select(ContentSource).where(
            ContentSource.account_key == "masterclass-course-materials"
        ))
        item = db.scalar(select(ContentItem).where(
            ContentItem.source_id == source_row.id,
            ContentItem.external_id == "day-01-article-03",
        ))
        version = db.get(ContentItemVersion, item.latest_version_id)
        assert version.blocks == [
            {"type": "article_html", "html": body["html"]},
            {"type": "editorial_source", "format": "html", "content": source},
        ]

    stale = client.put(
        "/admin/api/courses/masterclass-21/materials/day-01-article-03",
        json={"expected_version": 0, "content": "Новая версия", "format": "markdown"},
    )
    assert stale.status_code == 409


def test_git_markdown_editor_uses_same_renderer_and_separate_draft(monkeypatch):
    import app.course_material_routes as routes

    source = (
        "# Как вести дневник питания\n\n> Тип: **статья**\n\n"
        "<!-- step_id: day-01-article-02; day: 1 -->\n\nСтарый текст.\n"
    )
    calls = {}

    class Editor:
        def load(self, step_id):
            assert step_id == "day-01-article-02"
            return {
                "ok": True,
                "step_id": step_id,
                "path": "content/masterclass/editorial/materials/01-02.md",
                "connected": True,
                "main": {"sha": "a" * 40, "content": source},
                "draft": None,
                "draft_base_main_sha": None,
            }

        def save_draft(self, step_id, **kwargs):
            calls["draft"] = (step_id, kwargs)
            return {"ok": True, "sha": "b" * 40, "main_sha": "a" * 40}

    monkeypatch.setattr(routes, "editorial_editor", lambda: Editor())
    client, _ = setup()

    loaded = client.get(
        "/admin/api/editorial/masterclass/materials/day-01-article-02"
    )
    assert loaded.status_code == 200
    assert loaded.json()["title"] == "Как вести дневник питания"
    assert loaded.json()["main"]["content"] == source

    changed = source.replace("Старый текст.", "## Раздел\n\nНовый **текст**.")
    preview = client.post(
        "/admin/api/editorial/masterclass/materials/day-01-article-02/preview",
        json={"content": changed},
    )
    assert preview.status_code == 200
    assert "<h2>Раздел</h2>" in preview.json()["html"]
    assert "<strong>текст</strong>" in preview.json()["html"]
    assert "+## Раздел" in preview.json()["diff"]

    draft = client.put(
        "/admin/api/editorial/masterclass/materials/day-01-article-02/draft",
        json={
            "content": changed,
            "expected_main_sha": "a" * 40,
            "expected_draft_sha": None,
        },
    )
    assert draft.status_code == 200
    assert calls["draft"][1]["content"] == changed
    assert calls["draft"][1]["admin"] == "test-admin"


@pytest.fixture
def ordinary_material_sources(monkeypatch, tmp_path):
    # These tests exercise ordinary DB articles, independently of retained Git originals.
    import app.course_material_service as material_service
    monkeypatch.setattr(material_service, "COURSE_CONTENT_ROOT", tmp_path)


def test_course_material_publisher_supports_markdown_history_restore_and_blocks_special_steps(ordinary_material_sources):
    client, _ = setup()
    endpoint = "/admin/api/courses/masterclass-21/materials/day-03-article-02"
    first = client.put(
        endpoint,
        json={
            "expected_version": 0,
            "format": "markdown",
            "content": (
                "# Заголовок карточки\n\n## Раздел\n\n### Подраздел\n\n"
                "Абзац с **жирным** и *курсивом*.\n\n"
                "Источник: систематический обзор.\n\n"
                "- Первый пункт.\n- Второй пункт.\n\n1. Сначала.\n2. Затем.\n\n"
                "> Цитата.\n\n[Смежный материал](/apps/recipes-part-1.html)\n\n"
                "![Схема](https://cdn.example.test/schema.png \"Подпись\")\n\n"
                "![Локальная схема](/assets/course/schema.png)"
            ),
        },
    )
    assert first.status_code == 200
    assert "<h1>" not in first.json()["html"]
    assert "<h2>Раздел</h2>" in first.json()["html"]
    assert "<h3>Подраздел</h3>" in first.json()["html"]
    assert "<strong>жирным</strong>" in first.json()["html"]
    assert "<em>курсивом</em>" in first.json()["html"]
    assert "<p>Источник: систематический обзор.</p>" in first.json()["html"]
    assert "<ul><li>Первый пункт.</li><li>Второй пункт.</li></ul>" in first.json()["html"]
    assert "<ol><li>Сначала.</li><li>Затем.</li></ol>" in first.json()["html"]
    assert "<blockquote>Цитата.</blockquote>" in first.json()["html"]
    assert 'href="/apps/recipes-part-1.html"' in first.json()["html"]
    assert "<figcaption>Подпись</figcaption>" in first.json()["html"]
    assert 'src="/assets/course/schema.png"' in first.json()["html"]
    locked_runtime = client.get(
        "/api/masterclass/course/materials?email=member@example.test"
    )
    assert locked_runtime.status_code == 200
    assert "day-03-article-02" not in locked_runtime.json()["materials"]
    assert client.get(
        "/api/masterclass/course/materials?email=member@example.test"
        "&step_id=day-03-article-02"
    ).json()["materials"] == {}

    second = client.put(
        endpoint,
        json={"expected_version": 1, "format": "markdown", "content": "## Второй текст"},
    )
    assert second.status_code == 200
    versions = client.get(endpoint + "/versions")
    assert [row["version"] for row in versions.json()["versions"]] == [2, 1]

    restored = client.post(
        endpoint + "/versions/1/restore",
        json={"expected_version": 2},
    )
    assert restored.status_code == 200
    assert restored.json()["version"] == 3
    assert restored.json()["html"] == first.json()["html"]
    stale_restore = client.post(
        endpoint + "/versions/2/restore",
        json={"expected_version": 2},
    )
    assert stale_restore.status_code == 409

    empty = client.put(
        "/admin/api/courses/masterclass-21/materials/day-03-article-03",
        json={"expected_version": 0, "format": "html", "content": "<p></p><br>"},
    )
    assert empty.status_code == 422

    rejected = client.put(
        "/admin/api/courses/masterclass-21/materials/day-01-questionnaire",
        json={"expected_version": 0, "format": "markdown", "content": "Текст"},
    )
    assert rejected.status_code == 422
    assert "специальным модулем" in rejected.json()["detail"]

    first_article = client.put(
        "/admin/api/courses/masterclass-21/materials/day-01-article-tutorial",
        json={"expected_version": 0, "format": "markdown", "content": "## Текст"},
    )
    assert first_article.status_code == 200
    assert first_article.json()["published"] is True


def test_course_material_markdown_blocks_notes_and_dqs_components(ordinary_material_sources):
    client, _ = setup()
    endpoint = "/admin/api/courses/masterclass-21/materials/day-04-article-01"
    content = """<!-- редакторский комментарий -->
## Раздел

Это одна мягко перенесённая
строка абзаца.

> Первая строка цитаты.
> Вторая строка цитаты.

:::note [Ориентир]
Первый абзац плашки.

Второй абзац плашки.
:::

dqs_score_table(
unhealthy
)

slider(
https://cdn.example.test/one.jpg
/assets/course/two.jpg
)

spoiler(
Составы и граммовки
**Овсянка:** хлопья — 50 г; банан — 70 г; мёд — 5 г.
)
"""
    response = client.put(
        endpoint,
        json={"expected_version": 0, "format": "markdown", "content": content},
    )
    assert response.status_code == 200
    assert response.json()["source_content"] == content
    assert response.json()["source_format"] == "markdown"
    html = response.json()["html"]
    assert "редакторский комментарий" not in html
    assert "<p>Это одна мягко перенесённая строка абзаца.</p>" in html
    assert "<blockquote>Первая строка цитаты.<br>Вторая строка цитаты.</blockquote>" in html
    assert '<aside class="editorial-note"><strong>Ориентир</strong>' in html
    assert '<table class="dqs-score-table">' in html
    assert 'data-component="image-slider"' in html
    assert html.count('class="gallery-slide"') == 2
    assert '<details class="article-spoiler">' in html
    assert "<summary>Составы и граммовки</summary>" in html
    assert "<p><strong>Овсянка:</strong> хлопья — 50 г; банан — 70 г; мёд — 5 г.</p>" in html
    course_ui = (Path(__file__).parents[1] / "app/static/masterclass-first-days-preview.html").read_text(encoding="utf-8")
    assert "closest('[data-component=\"image-slider\"]')" in course_ui
    assert '/course-assets/masterclass/article-components.css' in course_ui
    assert '/course-assets/masterclass/article-components.js' in course_ui
    assert "function bindGallery" not in course_ui
    component_css = client.get("/course-assets/masterclass/article-components.css")
    component_js = client.get("/course-assets/masterclass/article-components.js")
    assert component_css.status_code == 200
    assert ".dqs-score-table-wrap" in component_css.text
    assert ".gallery-track" in component_css.text
    assert ".article-spoiler" in component_css.text
    assert component_js.status_code == 200
    assert "global.bindGallery = bindGallery" in component_js.text

    unknown = client.put(
        endpoint,
        json={
            "expected_version": 1,
            "format": "markdown",
            "content": "unknown_component(\nvalue\n)",
        },
    )
    assert unknown.status_code == 422
    assert "Неизвестный компонент" in unknown.json()["detail"]

    unclosed = client.put(
        endpoint,
        json={
            "expected_version": 1,
            "format": "markdown",
            "content": ":::note\nТекст без закрытия",
        },
    )
    assert unclosed.status_code == 422
    assert "Незакрытая directive" in unclosed.json()["detail"]

    replacement = client.put(
        endpoint,
        json={
            "expected_version": 1,
            "format": "markdown",
            "content": "## Временная версия\n\nБез компонентов.",
        },
    )
    assert replacement.status_code == 200
    restored = client.post(
        endpoint + "/versions/1/restore",
        json={"expected_version": 2},
    )
    assert restored.status_code == 200
    restored_html = restored.json()["html"]
    assert restored_html == html
    assert restored.json()["source_content"] == content
    assert restored.json()["source_format"] == "markdown"
    assert '<table class="dqs-score-table">' in restored_html
    assert 'data-component="image-slider"' in restored_html
    assert 'class="gallery-arrow gallery-next"' in restored_html


def test_masterclass_component_registry_enforces_all_variants_and_slider_bounds():
    expected_rows = {
        "full": 17,
        "plants": 3,
        "protein": 2,
        "fats": 3,
        "side-dishes": 4,
        "unhealthy": 5,
    }
    for name, rows in expected_rows.items():
        rendered = render_masterclass_component("dqs_score_table", [name])
        assert rendered.count("<tr>") == rows + 1

    for image_count in (2, 20):
        arguments = [f"https://cdn.example.test/{index}.jpg" for index in range(image_count)]
        rendered = render_masterclass_component("slider", arguments)
        assert rendered.count('class="gallery-slide"') == image_count

    rendered_spoiler = render_masterclass_component(
        "spoiler", ["Расчёт", "**Овсянка:** хлопья — 50 г; банан — 70 г; мёд — 5 г."]
    )
    assert '<details class="article-spoiler">' in rendered_spoiler
    assert "<strong>Овсянка:</strong>" in rendered_spoiler

    invalid_calls = [
        ("dqs_score_table", ["missing"]),
        ("slider", ["https://cdn.example.test/one.jpg"]),
        ("slider", [f"https://cdn.example.test/{index}.jpg" for index in range(21)]),
        ("slider", ["https://cdn.example.test/one.jpg", "javascript:alert(1)"]),
        ("spoiler", ["Только заголовок"]),
        ("unknown", ["value"]),
    ]
    for component, arguments in invalid_calls:
        with pytest.raises(Exception) as raised:
            render_masterclass_component(component, arguments)
        assert getattr(raised.value, "status_code", None) == 422


def placement_token(placement: str) -> str:
    return create_placement_token(placement, TEST_SETTINGS)


def placement_query(placement: str) -> str:
    return f"placement={placement}&placement_token={placement_token(placement)}"


def test_masterclass_migration_avoids_sqlalchemy_bind_like_json_literals():
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "20260822_0015_masterclass_journey.py"
    ).read_text(encoding="utf-8")
    assert "json_build_object('single',2900" in migration
    assert '\":2900' not in migration


def test_messenger_link_migration_stores_only_token_hash():
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "20260823_0016_messenger_link_tokens.py"
    ).read_text(encoding="utf-8")
    assert "token_hash varchar(64) NOT NULL UNIQUE" in migration
    assert "token varchar" not in migration


def test_legacy_first_day_messenger_step_is_hidden_by_production_migration():
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "20260908_0039_hide_legacy_messenger_step.py"
    ).read_text(encoding="utf-8")

    assert 'item.get("id") == "day-01-messenger-link"' in migration
    assert 'step["hidden"] = True' in migration
    assert 'created_by="migration-hide-legacy-messenger-step"' in migration


def test_offer_window_migration_changes_only_future_early_duration():
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "20260825_0023_masterclass_offer_windows.py"
    ).read_text(encoding="utf-8")
    assert "SET duration_hours = 72" in migration
    assert "duration_hours = 96" in migration
    assert "UPDATE user_offers" not in migration


def test_site_short_migration_sets_each_approved_consultation_addon():
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "20260825_0025_site_short_offer_presentation.py"
    ).read_text(encoding="utf-8")
    for stage_code, amount in {
        "early": 7000,
        "second": 7000,
        "review": 7200,
        "last_week": 7900,
    }.items():
        assert f'"{stage_code}": {amount}' in migration
    assert "jsonb_set" in migration
    assert 'down_revision = "20260825_0024"' in migration


def setup(*, base_url="https://edabalans.ru"):
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def override():
        with factory() as db: yield db
    app.dependency_overrides[get_db] = override
    app.dependency_overrides[require_admin] = lambda: "test-admin"
    app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    main_module.SessionLocal = factory
    with factory() as db:
        user = User(display_name="Участник", status="active")
        db.add(user); db.flush()
        db.add(UserEmail(user_id=user.id, email_original="member@example.test", email_normalized="member@example.test", is_primary=True, source="test"))
        db.add(AccountCredential(user_id=user.id, password_hash=password_hash("Test-Password-9", TEST_SETTINGS.app_auth_secret), password_version=1, issued_via="test"))
        product = Product(code="MASTERCLASS_RECIPES", name="Мастер-класс · Стандартный", status="active")
        db.add(product); db.flush()
        db.add(Payment(
            user_id=user.id,
            product_id=product.id,
            source="test",
            external_order_id="test-masterclass-order",
            email_at_purchase="member@example.test",
            product_name_raw="Сырой параметр оплаты",
            currency="RUB",
            payment_status="paid",
            paid_at=datetime.now(timezone.utc),
        ))
        resources = {}
        for code in ("ACCESS_MASTERCLASS", "ACCESS_RECIPES", "ACCESS_CONSULTATION"):
            resources[code] = Resource(code=code, name=code, status="active")
            db.add(resources[code])
        db.flush()
        db.add(UserAccess(user_id=user.id, resource_id=resources["ACCESS_MASTERCLASS"].id, source="test", granted_at=datetime.now(timezone.utc)))
        db.add_all([
            UserLegalAcceptance(
                user_id=user.id,
                document_code=item["code"],
                document_version=item["version"],
                source="test",
            )
            for item in LEGAL_DOCUMENTS
        ])
        stages = [
            ("early", 72, {"single": 2900, "bundle": {"2": 3900, "4": 7900}, "site_short": {"consultation_addon": 7000}}),
            ("second", 72, {"single": 3300, "bundle": {"2": 4900, "4": 9900}, "site_short": {"consultation_addon": 7000}}),
            ("review", 72, {"single": 3500, "consultation": 7500, "bundle": {"2": 5700, "4": 11300}, "site_short": {"consultation_addon": 7200}}),
            ("last_week", 168, {"single": 3800, "consultation": 8400, "bundle": {"2": 7000, "4": 13800}, "site_short": {"consultation_addon": 7900}}),
            ("standard", None, {"single": 3900, "consultation": 8900, "bundle": {"2": 7800, "4": 15600}, "site_short": {}}),
        ]
        for code, hours, pricing in stages: db.add(OfferStage(code=code, name=code, duration_hours=hours, pricing=pricing, status="active"))
        db.commit()
    client = TestClient(app, base_url=base_url)
    assert client.post("/api/account-auth/login", json={"email": "member@example.test", "password": "Test-Password-9"}).status_code == 200
    return client, factory


def test_group_purchase_keeps_account_offers_open_and_locks_course_until_six_moscow():
    client, factory = setup()
    email = "member@example.test"
    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=3, minute=0, second=0, microsecond=0)
    with factory() as db:
        payment = db.scalar(select(Payment))
        payment.raw_payload = {"group_start_at": start.isoformat()}
        access = db.scalar(select(UserAccess))
        access.source_payment_id = payment.id
        db.commit()

    entry = client.get("/api/masterclass/course", params={"email": email})
    assert entry.status_code == 200
    assert entry.json()["group_start_at"] == start.isoformat()
    assert "days" not in entry.json()
    for endpoint in (
        "/course/manifest", "/course/materials", "/course/video/3.mp4",
        "/course/content/34-five-tastes.md", "/questionnaires/onboarding",
    ):
        response = client.get("/api/masterclass" + endpoint, params={"email": email})
        assert response.status_code == 403, endpoint
        assert response.json()["detail"]["reason"] == "group_not_started"
    response = client.post("/api/masterclass/course/days/1/open", json={"email": email})
    assert response.status_code == 403
    offers = client.get("/api/masterclass/account-offers", params={"email": email})
    assert offers.status_code == 200
    assert offers.json()["stage"] == "early"
    with factory() as db:
        assert db.scalar(select(MasterclassDayProgress)) is None
        payment = db.scalar(select(Payment))
        payment.raw_payload = {"group_start_at": (start - timedelta(days=3)).isoformat()}
        db.commit()
    opened = client.get("/api/masterclass/course", params={"email": email})
    assert opened.status_code == 200
    assert opened.json()["days"][0]["opened"] is True


def test_feedback_day_five_waits_for_real_answers_then_completes_once():
    client, factory = setup()
    assert client.get("/assets/masterclass-feedback.js").status_code == 200
    assert client.get("/assets/masterclass-feedback.css").status_code == 200
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        payment = db.scalar(select(Payment).where(Payment.user_id == user.id))
        payment.source = "robokassa"
        payment.paid_at = datetime(2026, 9, 25, 8, tzinfo=timezone.utc)
        access = db.scalar(select(UserAccess).where(UserAccess.user_id == user.id))
        access.granted_at = payment.paid_at + timedelta(seconds=1)
        db.add(MasterclassDayProgress(user_id=user.id, day_number=5, task_opened_at=datetime.now(timezone.utc), checkmarks={}))
        db.commit()
        context = course_context(db)
        check_id = next(item["id"] for item in context.checks[5] if not item.get("hidden"))
        check_index = next(index for index, item in enumerate(context.checks[5]) if item["id"] == check_id)
    marked = client.put(f"/api/masterclass/course/days/5/checks/{check_index}", json={"email": "member@example.test", "checked": True})
    assert marked.status_code == 200
    assert marked.json()["days"][4]["completed"] is False
    assert marked.json()["feedback_pulse"]["day"] == 5
    assert client.get("/api/masterclass/course?email=member@example.test").json()["feedback_pulse"]["day"] == 5
    bad = client.post("/api/masterclass/course/feedback/5", json={"email": "member@example.test", "answers": {"dqs_tried": "Да"}})
    assert bad.status_code == 422
    assert client.get("/api/masterclass/course?email=member@example.test").json()["days"][4]["completed"] is False
    answers = {"dqs_tried": "Нет, пока только читаю", "dqs_rating": 7, "other_rating": 8, "account_rating": 6, "depth": "Нормально", "format": "Больше видео", "comment": "Хорошо"}
    sent = client.post("/api/masterclass/course/feedback/5", json={"email": "member@example.test", "answers": answers})
    assert sent.status_code == 200
    assert sent.json()["feedback_pulse"] is None
    assert sent.json()["days"][4]["completed"] is True
    assert client.post("/api/masterclass/course/feedback/5", json={"email": "member@example.test", "answers": answers}).status_code == 409
    with factory() as db:
        run = db.scalar(select(QuestionnaireRun).where(QuestionnaireRun.kind == "feedback-day-5"))
        assert run.status == "submitted"
        assert db.scalar(select(func.count(QuestionnaireAnswer.id)).where(QuestionnaireAnswer.run_id == run.id)) == len(answers)
        from app.models import OwnerPaymentNotification
        outbox = db.scalar(select(OwnerPaymentNotification).where(OwnerPaymentNotification.event_kind == "feedback-day-5"))
        assert "Хорошо" in outbox.message_text


def test_feedback_cohort_and_recipe_access_filter():
    from app.masterclass_feedback import eligible_payment, should_block_completion
    _, factory = setup()
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        payment = db.scalar(select(Payment).where(Payment.user_id == user.id))
        assert eligible_payment(db, user) is None
        payment.source = "robokassa"
        payment.paid_at = datetime(2026, 9, 24, 20, tzinfo=timezone.utc)
        assert eligible_payment(db, user) is None
        payment.paid_at = datetime(2026, 9, 25, 8, tzinfo=timezone.utc)
        access = db.scalar(select(UserAccess).where(UserAccess.user_id == user.id))
        access.granted_at = payment.paid_at + timedelta(seconds=1)
        assert should_block_completion(db, user, 5)
        assert not should_block_completion(db, user, 8)
        recipe = db.scalar(select(Resource).where(Resource.code == "ACCESS_RECIPES"))
        db.add(UserAccess(user_id=user.id, resource_id=recipe.id, source="test", granted_at=payment.paid_at + timedelta(seconds=1)))
        db.flush()
        assert should_block_completion(db, user, 8)
        payment.raw_payload = {"test_mode": True}
        assert not should_block_completion(db, user, 5)
        payment.raw_payload = {}
        user.data_origin = "tilda"
        assert not should_block_completion(db, user, 5)
        user.data_origin = "native"
        access.granted_at = payment.paid_at - timedelta(days=2)
        assert not should_block_completion(db, user, 5)


@pytest.mark.parametrize("day,with_recipes", [(8, False), (8, True), (14, False)])
def test_feedback_later_checkpoints_respect_recipe_gate(day, with_recipes):
    client, factory = setup()
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        payment = db.scalar(select(Payment).where(Payment.user_id == user.id))
        payment.source = "robokassa"
        payment.paid_at = datetime(2026, 9, 25, 8, tzinfo=timezone.utc)
        access = db.scalar(select(UserAccess).where(UserAccess.user_id == user.id))
        access.granted_at = payment.paid_at + timedelta(seconds=1)
        if with_recipes:
            recipe = db.scalar(select(Resource).where(Resource.code == "ACCESS_RECIPES"))
            db.add(UserAccess(user_id=user.id, resource_id=recipe.id, source="test", granted_at=payment.paid_at + timedelta(seconds=1)))
        db.add(MasterclassDayProgress(user_id=user.id, day_number=day, task_opened_at=datetime.now(timezone.utc), checkmarks={}))
        db.commit()
        context = course_context(db)
        check_index = next(index for index, item in enumerate(context.checks[day]) if not item.get("hidden"))
    marked = client.put(f"/api/masterclass/course/days/{day}/checks/{check_index}", json={"email": "member@example.test", "checked": True})
    assert marked.status_code == 200
    blocked = day == 14 or with_recipes
    assert marked.json()["days"][day - 1]["completed"] is not blocked
    if blocked:
        assert marked.json()["feedback_pulse"]["day"] == day
        from app.masterclass_feedback import PULSES
        answers = {
            item["code"]: (6 if item["type"] == "rating" else item["options"][0])
            for item in PULSES[day]["questions"]
        }
        bad = dict(answers)
        rating = next((item for item in PULSES[day]["questions"] if item["type"] == "rating"), None)
        if rating:
            bad[rating["code"]] = 11
            assert client.post(f"/api/masterclass/course/feedback/{day}", json={"email": "member@example.test", "answers": bad}).status_code == 422
        posted = client.post(f"/api/masterclass/course/feedback/{day}", json={"email": "member@example.test", "answers": answers})
        assert posted.status_code == 200
        assert posted.json()["days"][day - 1]["completed"] is True
        assert posted.json()["feedback_pulse"] is None
        with factory() as db:
            run = db.scalar(select(QuestionnaireRun).where(QuestionnaireRun.kind == f"feedback-day-{day}"))
            assert run.status == "submitted"
            assert db.scalar(select(func.count(QuestionnaireAnswer.id)).where(QuestionnaireAnswer.run_id == run.id)) == len(answers) + 1
    else:
        assert marked.json()["feedback_pulse"] is None


def test_feedback_trigger_remains_answerable_after_checked_item_is_hidden():
    client, factory = setup()
    from app.masterclass_feedback import PULSES
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        payment = db.scalar(select(Payment).where(Payment.user_id == user.id))
        payment.source = "robokassa"
        payment.paid_at = datetime(2026, 9, 25, 8, tzinfo=timezone.utc)
        access = db.scalar(select(UserAccess).where(UserAccess.user_id == user.id))
        access.granted_at = payment.paid_at + timedelta(seconds=1)
        db.add(MasterclassDayProgress(user_id=user.id, day_number=5, task_opened_at=datetime.now(timezone.utc), checkmarks={"now-hidden-check": True}))
        db.commit()
    assert client.get("/api/masterclass/course?email=member@example.test").json()["feedback_pulse"]["day"] == 5
    answers = {item["code"]: (7 if item["type"] == "rating" else item["options"][0]) for item in PULSES[5]["questions"]}
    response = client.post("/api/masterclass/course/feedback/5", json={"email": "member@example.test", "answers": answers})
    assert response.status_code == 200
    assert response.json()["days"][4]["completed"] is True


def test_masterclass_personal_data_uses_tilda_email_and_server_access():
    client, _ = setup()
    response = client.get(
        "/api/masterclass/questionnaires/onboarding?email=member@example.test"
    )
    assert response.status_code == 200
    denied = client.get(
        "/api/masterclass/questionnaires/onboarding?email=other@example.test"
    )
    assert denied.status_code == 403


def test_stable_resource_link_resolves_access_offer_and_full_unlock():
    client, factory = setup()

    first = client.get(
        "/api/account/resource-link",
        params={"target": "masterclass-21:day-01-article-tutorial"},
    )
    assert first.status_code == 200
    assert first.json()["action"] == "open"
    assert first.json()["params"] == {
        "course_day": 1,
        "course_material": "day-01-article-tutorial",
    }

    recipes = client.get(
        "/api/account/resource-link",
        params={"target": "masterclass-21:day-06-article-03"},
    )
    assert recipes.status_code == 200
    assert recipes.json()["action"] == "offer"
    assert recipes.json()["product_code"] == "recipes"

    with factory() as db:
        user_id = db.scalar(
            select(UserEmail.user_id).where(
                UserEmail.email_normalized == "member@example.test"
            )
        )
    unlocked = client.put(
        f"/admin/api/users/{user_id}/course-policies/ACCESS_MASTERCLASS",
        json={"unlock_mode": "fully_unlocked"},
    )
    assert unlocked.status_code == 200
    detail = client.get(f"/admin/api/users/{user_id}/course-accesses").json()
    masterclass_access = next(
        item for item in detail["courses"] if item["resource_code"] == "ACCESS_MASTERCLASS"
    )
    assert masterclass_access["available"] is True
    assert masterclass_access["entitled"] is True
    assert masterclass_access["start_open"] is True
    assert masterclass_access["all_lessons_open"] is True

    late = client.get(
        "/api/account/resource-link",
        params={"target": "masterclass-21:day-20-article-01"},
    )
    assert late.status_code == 200
    assert late.json()["action"] == "open"


def test_manual_full_unlock_requires_existing_course_access():
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(
            select(UserEmail.user_id).where(
                UserEmail.email_normalized == "member@example.test"
            )
        )
        calories = Resource(
            code="ACCESS_CALORIES", name="Калорийный курс", status="active"
        )
        db.add(calories)
        db.commit()

    response = client.put(
        f"/admin/api/users/{user_id}/course-policies/ACCESS_CALORIES",
        json={"unlock_mode": "fully_unlocked"},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "active_access_required"


def test_recipe_purchase_and_recipe_full_unlock_are_separate_states():
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(
            select(UserEmail.user_id).where(
                UserEmail.email_normalized == "member@example.test"
            )
        )
        recipes = db.scalar(
            select(Resource).where(Resource.code == "ACCESS_RECIPES")
        )
        db.add(
            UserAccess(
                user_id=user_id,
                resource_id=recipes.id,
                source="test",
                granted_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

    paced = client.get("/api/masterclass/course?email=member@example.test").json()
    assert paced["days"][6]["can_open"] is False

    policy = client.put(
        f"/admin/api/users/{user_id}/course-policies/ACCESS_RECIPES",
        json={"unlock_mode": "fully_unlocked"},
    )
    assert policy.status_code == 200
    unlocked = client.get("/api/masterclass/course?email=member@example.test").json()
    assert unlocked["days"][6]["can_open"] is True
    assert unlocked["days"][7]["can_open"] is True
    assert unlocked["fully_unlocked"] is False


def test_new_course_policy_requires_authoritative_messenger_link() -> None:
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(select(User.id))
        resource_id = db.scalar(select(Resource.id).where(Resource.code == "ACCESS_MASTERCLASS"))
        db.add(UserCoursePolicy(
            user_id=user_id,
            resource_id=resource_id,
            unlock_mode="paced",
            source="test-new-policy",
            course_policy_version=2,
        ))
        db.commit()
    manifest = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    ).json()
    day = manifest["days"][0]
    messenger_index = next(
        index for index, step in enumerate(day["steps"])
        if step["id"] == "day-01-messenger-link"
    )
    assert day["steps"][messenger_index]["hidden"] is False
    assert client.post(
        "/api/masterclass/course/days/1/open",
        json={"email": "member@example.test"},
    ).status_code == 200
    for index, step in enumerate(day["steps"][:messenger_index]):
        if step.get("hidden") or step.get("locked") or step.get("required") is False:
            continue
        completed = client.post(
            f"/api/masterclass/course/days/1/steps/{index}/complete",
            json={"email": "member@example.test"},
        )
        assert completed.status_code == 200, completed.text
    blocked = client.post(
        f"/api/masterclass/course/days/1/steps/{messenger_index}/complete",
        json={"email": "member@example.test"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["reason"] == "messenger_not_linked"
    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MessengerAccount(
            user_id=user_id,
            platform="telegram",
            platform_user_id="new-policy-42",
            linked_at=datetime.now(timezone.utc),
            source="test",
            is_deliverable=True,
            is_preferred=True,
        ))
        db.commit()
    completed = client.post(
        f"/api/masterclass/course/days/1/steps/{messenger_index}/complete",
        json={"email": "member@example.test"},
    )
    assert completed.status_code == 200


def test_legacy_course_policy_keeps_messenger_material_hidden() -> None:
    client, _ = setup()
    manifest = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    ).json()
    messenger = next(
        step for step in manifest["days"][0]["steps"]
        if step["id"] == "day-01-messenger-link"
    )
    assert messenger["hidden"] is True


def test_messenger_state_and_preferred_channel_use_only_linked_deliverable_accounts() -> None:
    client, factory = setup()
    empty = client.get("/api/masterclass/messengers?email=member@example.test")
    assert empty.status_code == 200
    assert empty.json()["require_link"] is True
    assert empty.json()["preferred_platform"] is None

    missing = client.post(
        "/api/masterclass/messengers/preferred",
        json={"email": "member@example.test", "platform": "max"},
    )
    assert missing.status_code == 409

    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add_all([
            MessengerAccount(
                user_id=user_id,
                platform="telegram",
                platform_user_id="tg-state-1",
                linked_at=datetime.now(timezone.utc),
                source="test",
                is_deliverable=True,
                is_preferred=True,
            ),
            MessengerAccount(
                user_id=user_id,
                platform="max",
                platform_user_id="max-state-1",
                linked_at=datetime.now(timezone.utc),
                source="test",
                is_deliverable=True,
                is_preferred=False,
            ),
        ])
        db.commit()

    both = client.get("/api/masterclass/messengers?email=member@example.test").json()
    assert both["linked"]["telegram"] == {
        "linked": True,
        "preferred": True,
        "username": None,
    }
    assert both["linked"]["max"]["linked"] is True
    assert both["preferred_platform"] == "telegram"
    assert both["require_link"] is False
    assert both["require_preferred"] is False

    changed = client.post(
        "/api/masterclass/messengers/preferred",
        json={"email": "member@example.test", "platform": "max"},
    )
    assert changed.status_code == 200
    assert changed.json()["preferred_platform"] == "max"
    assert changed.json()["linked"]["telegram"]["preferred"] is False
    assert changed.json()["linked"]["max"]["preferred"] is True


def test_questionnaire_autosaves_each_answer_and_submit_is_idempotent():
    client, factory = setup()
    opened = client.get("/api/masterclass/questionnaires/onboarding?email=member@example.test")
    assert opened.status_code == 200
    assert len(opened.json()["questions"]) == 17
    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MessengerAccount(
            user_id=user_id,
            platform="max",
            platform_user_id="max-member-42",
            username="member",
            linked_at=datetime.now(timezone.utc),
            source="test",
        ))
        db.commit()
    payload = {"email": "member@example.test", "question_code": "main_request", "answer_text": "Хочу наладить питание"}
    assert client.put("/api/masterclass/questionnaires/onboarding/answer", json=payload).status_code == 200
    assert client.put("/api/masterclass/questionnaires/onboarding/answer", json={**payload, "answer_text": "Обновлённый ответ"}).status_code == 200
    submitted = client.post("/api/masterclass/questionnaires/onboarding/submit", json={"email": "member@example.test"})
    repeated = client.post("/api/masterclass/questionnaires/onboarding/submit", json={"email": "member@example.test"})
    assert submitted.status_code == repeated.status_code == 200
    assert submitted.json()["messenger_link_status"] == "queued"
    assert submitted.json()["messenger_platform"] == "max"
    with factory() as db:
        assert db.scalar(select(func.count(QuestionnaireAnswer.id))) == 1
        assert db.scalar(select(QuestionnaireAnswer.answer_text)) == "Обновлённый ответ"
        assert db.scalar(select(func.count(MasterclassEvent.id))) == 1
        notifications = list(db.scalars(
            select(MasterclassNotification).order_by(MasterclassNotification.due_at)
        ))
        assert [row.notification_kind for row in notifications] == [
            "messenger_identity",
            "messenger_questionnaire",
        ]
        assert [row.content_code for row in notifications] == [
            "tpl_postpurchase_identity",
            "tpl_postpurchase_questionnaire",
        ]
        assert all("target_platform" not in row.payload for row in notifications)
        assert all(
            "target_platform_user_id" not in row.payload for row in notifications
        )


def test_onboarding_questionnaire_does_not_queue_personal_data_without_linked_messenger():
    client, factory = setup()
    submitted = client.post(
        "/api/masterclass/questionnaires/onboarding/submit",
        json={"email": "member@example.test"},
    )
    assert submitted.status_code == 200
    assert submitted.json()["messenger_link_status"] == "not_linked"
    assert submitted.json()["messenger_platform"] is None
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassNotification.id))) == 0


def test_questionnaire_voice_choice_completes_without_sending_empty_answers():
    client, factory = setup()

    chosen = client.post(
        "/api/masterclass/questionnaires/onboarding/skip",
        json={"email": "member@example.test"},
    )

    assert chosen.status_code == 200
    assert chosen.json()["status"] == "skipped"
    conflicting = client.post(
        "/api/masterclass/questionnaires/onboarding/submit",
        json={"email": "member@example.test"},
    )
    assert conflicting.status_code == 409
    with factory() as db:
        run = db.scalar(
            select(QuestionnaireRun).where(QuestionnaireRun.kind == "onboarding")
        )
        assert run is not None
        assert run.status == "skipped"
        assert db.scalar(select(func.count(QuestionnaireAnswer.id))) == 0
        assert db.scalar(select(func.count(MasterclassNotification.id))) == 0
        assert db.scalar(select(func.count(MasterclassEvent.id))) == 1


def test_all_voice_choices_with_linked_messenger_never_queue_empty_questionnaires():
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MessengerAccount(
            user_id=user_id,
            platform="telegram",
            platform_user_id="telegram-member-42",
            username="member",
            linked_at=datetime.now(timezone.utc),
            source="test",
        ))
        db.commit()

    for kind in ("onboarding", "current-diet", "closing-review"):
        chosen = client.post(
            f"/api/masterclass/questionnaires/{kind}/skip",
            json={"email": "member@example.test"},
        )
        assert chosen.status_code == 200
        assert chosen.json()["status"] == "skipped"

    with factory() as db:
        assert set(db.scalars(select(QuestionnaireRun.status))) == {"skipped"}
        assert db.scalar(select(func.count(QuestionnaireRun.id))) == 3
        assert db.scalar(select(func.count(QuestionnaireAnswer.id))) == 0
        assert db.scalar(select(func.count(MasterclassNotification.id))) == 0
        assert db.scalar(select(func.count(MasterclassEvent.id))) == 3


def test_current_diet_questionnaire_saves_categories_and_queues_one_telegram_result():
    client, factory = setup()
    opened = client.get(
        "/api/masterclass/questionnaires/current-diet?email=member@example.test"
    )
    assert opened.status_code == 200
    questions = opened.json()["questions"]
    assert len(questions) == 16
    assert questions[0]["title"] == "Цельнозерновые крупы и хлеб"
    assert questions[-1]["title"] == "Вода и несладкие напитки"

    payload = {
        "email": "member@example.test",
        "question_code": "vegetables",
        "answer_text": "Огурцы и помидоры почти каждый день",
    }
    assert client.put(
        "/api/masterclass/questionnaires/current-diet/answer", json=payload
    ).status_code == 200
    for _ in range(2):
        assert client.post(
            "/api/masterclass/questionnaires/current-diet/submit",
            json={"email": "member@example.test"},
        ).status_code == 200

    with factory() as db:
        run = db.scalar(
            select(QuestionnaireRun).where(QuestionnaireRun.kind == "current-diet")
        )
        assert run is not None
        assert run.status == "submitted"
        assert db.scalar(
            select(QuestionnaireAnswer.answer_text).where(
                QuestionnaireAnswer.run_id == run.id,
                QuestionnaireAnswer.question_code == "vegetables",
            )
        ) == "Огурцы и помидоры почти каждый день"
        notifications = list(db.scalars(select(MasterclassNotification)))
        assert len(notifications) == 1
        assert notifications[0].notification_kind == "current_diet_questionnaire"
        assert notifications[0].content_code == "tpl_postpurchase_current_diet"
        assert db.scalar(
            select(func.count(MasterclassEvent.id)).where(
                MasterclassEvent.event_type == "current_diet_questionnaire_completed"
            )
        ) == 1


@pytest.mark.parametrize(
    "questionnaire_kind",
    ["onboarding", "current-diet", "closing-review"],
)
@pytest.mark.parametrize("action", ["submit", "skip"])
def test_questionnaire_choice_atomically_completes_open_course_step(
    questionnaire_kind: str,
    action: str,
):
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(select(User.id))
        context = course_context(db)
        target = next(
            (day, index, step)
            for day in range(1, context.last_day + 1)
            for index, step in enumerate(context.days[day]["steps"])
            if (
                step.get("kind") == "closing-review"
                and questionnaire_kind == "closing-review"
            )
            or (
                step.get("kind") == "questionnaire"
                and (step.get("questionnaireKind") or "onboarding")
                == questionnaire_kind
            )
        )
        day, step_index, step = target
        required_ids = current_required_step_ids(context, day)
        db.add(
            MasterclassDayProgress(
                user_id=user_id,
                day_number=day,
                required_step_ids=required_ids,
            )
        )
        db.add_all(
            MasterclassStepProgress(
                user_id=user_id,
                day_number=day,
                step_index=index,
                step_kind=previous["kind"],
                completed_at=datetime.now(timezone.utc),
            )
            for index, previous in enumerate(context.days[day]["steps"][:step_index])
            if previous["id"] in required_ids
        )
        db.commit()

    chosen = client.post(
        f"/api/masterclass/questionnaires/{questionnaire_kind}/{action}",
        json={"email": "member@example.test"},
    )
    repeated = client.post(
        f"/api/masterclass/questionnaires/{questionnaire_kind}/{action}",
        json={"email": "member@example.test"},
    )

    assert chosen.status_code == repeated.status_code == 200
    assert chosen.json()["course_step_completed"] is True
    assert repeated.json()["course_step_completed"] is True
    with factory() as db:
        assert (
            db.scalar(
                select(func.count(MasterclassStepProgress.id)).where(
                    MasterclassStepProgress.day_number == day,
                    MasterclassStepProgress.step_index == step_index,
                    MasterclassStepProgress.step_kind == step["kind"],
                )
            )
            == 1
        )

    if questionnaire_kind == "current-diet":
        opened_task = client.post(
            f"/api/masterclass/course/days/{day}/task/open",
            json={"email": "member@example.test"},
        )
        assert opened_task.status_code == 200
        assert opened_task.json()["days"][day - 1]["task_opened"] is True


def test_questionnaire_submit_does_not_bypass_previous_required_materials():
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(select(User.id))
        context = course_context(db)
        day, step_index, step = next(
            (day_number, index, candidate)
            for day_number in range(1, context.last_day + 1)
            for index, candidate in enumerate(context.days[day_number]["steps"])
            if candidate.get("kind") == "questionnaire"
            and candidate.get("questionnaireKind") == "current-diet"
        )
        db.add(
            MasterclassDayProgress(
                user_id=user_id,
                day_number=day,
                required_step_ids=current_required_step_ids(context, day),
            )
        )
        db.commit()

    submitted = client.post(
        "/api/masterclass/questionnaires/current-diet/submit",
        json={"email": "member@example.test"},
    )

    assert submitted.status_code == 200
    assert submitted.json()["course_step_completed"] is False
    with factory() as db:
        assert db.scalar(
            select(QuestionnaireRun.status).where(
                QuestionnaireRun.user_id == user_id,
                QuestionnaireRun.kind == "current-diet",
            )
        ) == "submitted"
        assert db.scalar(
            select(func.count(MasterclassStepProgress.id)).where(
                MasterclassStepProgress.user_id == user_id,
                MasterclassStepProgress.day_number == day,
                MasterclassStepProgress.step_index == step_index,
                MasterclassStepProgress.step_kind == step["kind"],
            )
        ) == 0


def test_questionnaire_submit_rolls_back_run_when_course_step_write_fails(
    monkeypatch: pytest.MonkeyPatch,
):
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(select(User.id))
        context = course_context(db)
        day, step_index, step = next(
            (day_number, index, candidate)
            for day_number in range(1, context.last_day + 1)
            for index, candidate in enumerate(context.days[day_number]["steps"])
            if candidate.get("kind") == "questionnaire"
            and (candidate.get("questionnaireKind") or "onboarding") == "onboarding"
        )
        required_ids = current_required_step_ids(context, day)
        db.add(
            MasterclassDayProgress(
                user_id=user_id,
                day_number=day,
                required_step_ids=required_ids,
            )
        )
        db.add_all(
            MasterclassStepProgress(
                user_id=user_id,
                day_number=day,
                step_index=index,
                step_kind=previous["kind"],
                completed_at=datetime.now(timezone.utc),
            )
            for index, previous in enumerate(context.days[day]["steps"][:step_index])
            if previous["id"] in required_ids
        )
        db.commit()

    def fail_course_event(*_args, **_kwargs):
        raise RuntimeError("simulated course-step event failure")

    monkeypatch.setattr(
        masterclass_routes_module,
        "course_event",
        fail_course_event,
    )

    with pytest.raises(RuntimeError, match="simulated course-step event failure"):
        client.post(
            "/api/masterclass/questionnaires/onboarding/submit",
            json={"email": "member@example.test"},
        )

    with factory() as db:
        assert db.scalar(
            select(QuestionnaireRun.id).where(
                QuestionnaireRun.user_id == user_id,
                QuestionnaireRun.kind == "onboarding",
            )
        ) is None
        assert db.scalar(
            select(func.count(MasterclassStepProgress.id)).where(
                MasterclassStepProgress.user_id == user_id,
                MasterclassStepProgress.day_number == day,
                MasterclassStepProgress.step_index == step_index,
                MasterclassStepProgress.step_kind == step["kind"],
            )
        ) == 0


def test_admin_offer_client_preview_searches_by_email_then_reads_by_user_id_without_writes():
    client, factory = setup()
    search = client.get("/api/masterclass/admin/offer-preview/clients?q=member")
    assert search.status_code == 200
    selected = search.json()["clients"]
    assert len(selected) == 1
    assert selected[0]["email"] == "member@example.test"
    with factory() as db:
        user = db.get(User, uuid.UUID(selected[0]["user_id"]))
        db.add(MasterclassDayProgress(user_id=user.id, day_number=6))
        db.add(MasterclassEvent(
            user_id=user.id,
            event_key="course:day:6:offer-opened",
            event_type="recipes_part_1_offer_opened",
            placement="recipes-part-1-gate",
            details={"day": 6},
        ))
        now = datetime.now(timezone.utc)
        db.add(UserOffer(
            user_id=user.id,
            stage_code="early",
            started_at=now - timedelta(hours=1),
            expires_at=now + timedelta(hours=71),
            snapshot={"created_by": "recipes-part-1-gate"},
        ))
        db.commit()
        before = db.scalar(select(func.count(UserOffer.id)))
    context = client.get(
        f"/api/masterclass/admin/offer-preview/clients/{selected[0]['user_id']}"
    )
    assert context.status_code == 200
    assert context.json()["state"] == "offer"
    assert context.json()["client"]["user_id"] == selected[0]["user_id"]
    assert context.json()["placement"] == "recipes-part-1-gate"
    assert context.json()["offer"]["stage"] == "early"
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id))) == before


def test_admin_offer_client_preview_keeps_review_to_last_week_transition_readonly():
    client, factory = setup()
    search = client.get("/api/masterclass/admin/offer-preview/clients?q=member")
    user_id = uuid.UUID(search.json()["clients"][0]["user_id"])
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.get(User, user_id)
        db.add(MasterclassDayProgress(user_id=user.id, day_number=19))
        db.add(MasterclassEvent(
            user_id=user.id,
            event_key="course:day:19:offer-opened",
            event_type="closing_review_offer_opened",
            placement="day-19-offer",
            details={"day": 19},
        ))
        review = UserOffer(
            user_id=user.id,
            stage_code="review",
            started_at=now - timedelta(hours=73),
            expires_at=now - timedelta(hours=1),
            snapshot={"created_by": "day-19-offer"},
        )
        db.add(review)
        notification = MasterclassNotification(
            user_id=user.id,
            notification_kind="offer_last_chance",
            content_code="review",
            deduplication_key="test-review-last-chance",
            due_at=now - timedelta(hours=25),
            status="cancelled",
            payload={"stage": "review", "note": "keep"},
        )
        db.add(notification)
        db.commit()
        before_offers = db.scalar(select(func.count(UserOffer.id)))
        before_notifications = db.scalar(select(func.count(MasterclassNotification.id)))
        before_review = (review.started_at, review.expires_at, review.status, review.snapshot.copy())
        before_notification = (
            notification.due_at, notification.status, notification.payload.copy(),
            notification.content_code, notification.sent_at,
        )
    response = client.get(f"/api/masterclass/admin/offer-preview/clients/{user_id}")
    assert response.status_code == 200
    assert response.json()["state"] == "offer"
    assert response.json()["offer"]["stage"] == "last_week"
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id))) == before_offers
        assert db.scalar(select(func.count(MasterclassNotification.id))) == before_notifications
        review_after = db.scalar(select(UserOffer).where(UserOffer.user_id == user_id, UserOffer.stage_code == "review"))
        notification_after = db.scalar(select(MasterclassNotification).where(
            MasterclassNotification.user_id == user_id,
            MasterclassNotification.deduplication_key == "test-review-last-chance",
        ))
        assert (
            aware(review_after.started_at), aware(review_after.expires_at),
            review_after.status, review_after.snapshot,
        ) == (
            aware(before_review[0]), aware(before_review[1]),
            before_review[2], before_review[3],
        )
        assert (
            aware(notification_after.due_at), notification_after.status, notification_after.payload,
            notification_after.content_code, notification_after.sent_at,
        ) == (
            aware(before_notification[0]), before_notification[1], before_notification[2],
            before_notification[3], before_notification[4],
        )


def test_onboarding_can_generate_only_one_active_short_lived_telegram_link():
    client, factory = setup()
    status = client.get(
        "/api/masterclass/messenger-links/status?email=member@example.test&platform=telegram"
    )
    assert status.status_code == 200
    assert status.json()["linked"] is False
    first = client.post("/api/masterclass/messenger-links", json={
        "email": "member@example.test",
        "platform": "telegram",
    })
    assert first.status_code == 200
    first_payload = first.json()["deep_link"].split("?start=", 1)[1]
    assert first.json()["deep_link"].startswith("https://t.me/EdabalansTestBot?start=M")
    assert len(first_payload) <= 32
    assert "=" not in first_payload

    second = client.post("/api/masterclass/messenger-links", json={
        "email": "member@example.test",
        "platform": "telegram",
    })
    assert second.status_code == 200
    second_payload = second.json()["deep_link"].split("?start=", 1)[1]
    assert second_payload != first_payload

    with factory() as db:
        rows = list(db.scalars(select(MessengerLinkToken).order_by(MessengerLinkToken.created_at)))
        assert len(rows) == 2
        assert rows[0].token_hash == hashlib.sha256(first_payload.encode("ascii")).hexdigest()
        assert rows[1].token_hash == hashlib.sha256(second_payload.encode("ascii")).hexdigest()
        assert first_payload not in {row.token_hash for row in rows}
        now = datetime.now(timezone.utc)
        first_expiry = rows[0].expires_at.replace(tzinfo=timezone.utc) if rows[0].expires_at.tzinfo is None else rows[0].expires_at
        second_expiry = rows[1].expires_at.replace(tzinfo=timezone.utc) if rows[1].expires_at.tzinfo is None else rows[1].expires_at
        assert first_expiry <= now
        assert second_expiry > now
        user_id = db.scalar(select(User.id))
        db.add(MessengerAccount(
            user_id=user_id,
            platform="telegram",
            platform_user_id="42",
            username="member",
            linked_at=now,
            source="test",
        ))
        db.commit()

    linked = client.get(
        "/api/masterclass/messenger-links/status?email=member@example.test&platform=telegram"
    )
    assert linked.status_code == 200
    assert linked.json()["linked"] is True
    assert "username" not in linked.json()


def test_dqs_material_queues_a_link_only_for_linked_telegram():
    client, factory = setup()
    with factory() as db:
        db.execute(text(
            "CREATE TABLE tg_contacts (user_id VARCHAR(36), status VARCHAR(32))"
        ))
        user_id = db.scalar(select(User.id))
        dqs = Resource(code="dqs", name="DQS", status="active")
        db.add(dqs)
        db.flush()
        db.add(UserAccess(
            user_id=user_id,
            resource_id=dqs.id,
            source="test",
            granted_at=datetime.now(timezone.utc),
        ))
        db.commit()

    blocked_before_reveal = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert blocked_before_reveal.status_code == 403

    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MasterclassEvent(
            user_id=user_id,
            event_key="app:dqs:revealed",
            event_type="app_revealed_dqs",
            placement="day-04-dqs",
            details={},
        ))
        db.commit()
    missing = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert missing.status_code == 200
    assert missing.json()["status"] == "link_required"
    assert "?start=M" in missing.json()["deep_link"]

    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MessengerAccount(
            user_id=user_id,
            platform="telegram",
            platform_user_id="42",
            username="member",
            linked_at=datetime.now(timezone.utc),
            source="test",
            is_deliverable=True,
            is_preferred=True,
        ))
        db.execute(text(
            "INSERT INTO tg_contacts (user_id, status) VALUES (:user_id, 'active')"
        ), {"user_id": str(user_id)})
        db.commit()

    queued = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert queued.status_code == 200
    assert queued.json() == {"ok": True, "status": "queued"}
    repeated = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert repeated.status_code == 429
    assert repeated.json()["detail"] == {
        "reason": "retry_later",
        "retry_after_seconds": 60,
    }
    with factory() as db:
        notification = db.scalar(select(MasterclassNotification).where(
            MasterclassNotification.notification_kind == "dqs_app_link"
        ))
        assert notification is not None
        assert notification.content_code == "tpl_postpurchase_dqs_app_link"
        assert db.scalar(select(MasterclassEvent).where(
            MasterclassEvent.event_type == "dqs_app_link_requested"
        )) is not None
        assert db.scalar(select(func.count(MasterclassEvent.id)).where(
            MasterclassEvent.event_type == "dqs_app_link_requested"
        )) == 1
        request_event = db.scalar(select(MasterclassEvent).where(
            MasterclassEvent.event_type == "dqs_app_link_requested"
        ))
        request_event.occurred_at = datetime.now(timezone.utc) - timedelta(minutes=2)
        db.commit()

    after_cooldown = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert after_cooldown.status_code == 200
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassEvent.id)).where(
            MasterclassEvent.event_type == "dqs_app_link_requested"
        )) == 2


def test_legacy_dqs_owner_can_resend_without_masterclass_entitlement():
    client, factory = setup()
    with factory() as db:
        db.execute(text(
            "CREATE TABLE tg_contacts (user_id VARCHAR(36), status VARCHAR(32))"
        ))
        user_id = db.scalar(select(User.id))
        dqs = Resource(code="dqs", name="DQS", status="active")
        db.add(dqs)
        db.flush()
        masterclass_resource_id = db.scalar(
            select(Resource.id).where(Resource.code == "ACCESS_MASTERCLASS")
        )
        masterclass_access = db.scalar(select(UserAccess).where(
            UserAccess.user_id == user_id,
            UserAccess.resource_id == masterclass_resource_id,
        ))
        db.delete(masterclass_access)
        db.add_all([
            UserAccess(
                user_id=user_id,
                resource_id=dqs.id,
                source="legacy-test",
                granted_at=datetime.now(timezone.utc),
            ),
            DqsState(
                user_id=user_id,
                days={"1": {"p": [0] * 17, "d": [None] * 17}},
                source="legacy_import",
            ),
            MessengerAccount(
                user_id=user_id,
                platform="telegram",
                platform_user_id="42",
                username="legacy-member",
                linked_at=datetime.now(timezone.utc),
                source="test",
            ),
        ])
        db.execute(
            text("INSERT INTO tg_contacts (user_id, status) VALUES (:user_id, 'active')"),
            {"user_id": str(user_id)},
        )
        db.commit()

    response = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "status": "queued"}


def test_course_app_trigger_reveals_only_an_owned_application_once():
    client, factory = setup()
    with factory() as db:
        user_id = db.scalar(select(User.id))
        dqs = Resource(code="dqs", name="DQS", status="active")
        db.add(dqs)
        db.flush()
        db.add(UserAccess(
            user_id=user_id,
            resource_id=dqs.id,
            source="test",
            granted_at=datetime.now(timezone.utc),
        ))
        db.commit()

    locked_card = next(
        item for item in client.get("/api/account-auth/account").json()["applications"]
        if item["code"] == "dqs"
    )
    assert locked_card["state"] == "entitled_locked"
    assert locked_card["summary"] == "Куплено. Откроется в четвёртом дне Мастер-класса."
    assert locked_card["action_label"] == "Продолжить Мастер-класс"
    assert locked_card["app"] is None
    assert client.get("/api/apps/dqs/access").status_code == 403

    payload = {
        "email": "member@example.test",
        "day": 4,
        "step_index": 1,
        "placement": "day-04-dqs",
    }
    unopened_day = client.post("/api/masterclass/apps/dqs/reveal", json=payload)
    assert unopened_day.status_code == 409
    assert unopened_day.json()["detail"] == {"reason": "day_not_opened"}

    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MasterclassDayProgress(
            user_id=user_id,
            day_number=4,
            required_step_ids=["day-04-article-01", "day-04-dqs"],
        ))
        db.commit()
    incomplete_previous = client.post("/api/masterclass/apps/dqs/reveal", json=payload)
    assert incomplete_previous.status_code == 409
    assert incomplete_previous.json()["detail"] == {"reason": "previous_step_not_completed"}

    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MasterclassStepProgress(
            user_id=user_id,
            day_number=4,
            step_index=0,
            step_kind="article",
            completed_at=datetime.now(timezone.utc),
        ))
        db.commit()

    first = client.post("/api/masterclass/apps/dqs/reveal", json=payload)
    assert first.status_code == 200
    assert first.json()["created"] is True
    assert first.json()["app_url"] == "/dqs"
    assert first.json()["telegram_link_status"] == "not_linked"
    assert first.json()["telegram_url"].endswith("?start=dqs")
    assert first.json()["max_url"].endswith("?start=dqs")

    repeated = client.post("/api/masterclass/apps/dqs/reveal", json=payload)
    assert repeated.status_code == 200
    assert repeated.json()["created"] is False
    assert client.get("/api/apps/dqs/access").status_code == 200
    open_card = next(
        item for item in client.get("/api/account-auth/account").json()["applications"]
        if item["code"] == "dqs"
    )
    assert open_card["state"] == "available"
    assert open_card["summary"] == "Ваш дневник качества питания."
    assert open_card["action_label"] == "Открыть DQS"
    assert open_card["can_resend_link"] is True

    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.execute(text(
            "CREATE TABLE tg_contacts (user_id VARCHAR(36), status VARCHAR(32))"
        ))
        db.add(MessengerAccount(
            user_id=user_id,
            platform="telegram",
            platform_user_id="42",
            username="member",
            linked_at=datetime.now(timezone.utc),
            source="test",
            is_deliverable=True,
            is_preferred=True,
        ))
        db.execute(
            text("INSERT INTO tg_contacts (user_id, status) VALUES (:user_id, 'active')"),
            {"user_id": str(user_id)},
        )
        db.commit()
    after_late_link = client.post("/api/masterclass/apps/dqs/reveal", json=payload)
    assert after_late_link.json()["telegram_link_status"] == "not_sent"
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassNotification.id)).where(
            MasterclassNotification.notification_kind == "dqs_app_link"
        )) == 0
    resent = client.post(
        "/api/masterclass/dqs/link-to-telegram",
        json={"email": "member@example.test"},
    )
    assert resent.status_code == 200
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassNotification.id)).where(
            MasterclassNotification.notification_kind == "dqs_app_link"
        )) == 1

    denied = client.post(
        "/api/masterclass/apps/strength/reveal",
        json={
            "email": "member@example.test",
            "day": 4,
            "step_index": 1,
            "placement": "future-strength-step",
        },
    )
    assert denied.status_code == 409

    forged = client.post(
        "/api/masterclass/events",
        json={
            "email": "member@example.test",
            "event_key": "app:strength:revealed",
            "event_type": "app_revealed_strength",
            "placement": "forged",
        },
    )
    assert forged.status_code == 400
    client_telemetry = client.post(
        "/api/masterclass/events",
        json={
            "email": "member@example.test",
            "event_key": "client:dqs-opened",
            "event_type": "dqs_opened",
            "placement": "forged",
        },
    )
    assert client_telemetry.status_code == 200
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassEvent.id)).where(
            MasterclassEvent.event_type == "app_revealed_dqs"
        )) == 1


@pytest.mark.parametrize("platform", ["telegram", "max"])
def test_first_dqs_reveal_queues_one_permanent_preferred_messenger_link(platform):
    client, factory = setup()
    with factory() as db:
        db.execute(text(
            "CREATE TABLE tg_contacts (user_id VARCHAR(36), status VARCHAR(32))"
        ))
        user_id = db.scalar(select(User.id))
        dqs = Resource(code="dqs", name="DQS", status="active")
        db.add(dqs)
        db.flush()
        other_platform = "max" if platform == "telegram" else "telegram"
        db.add_all([
            UserAccess(
                user_id=user_id,
                resource_id=dqs.id,
                source="test",
                granted_at=datetime.now(timezone.utc),
            ),
            MessengerAccount(
                user_id=user_id,
                platform=platform,
                platform_user_id="42",
                username="member",
                linked_at=datetime.now(timezone.utc),
                source="test",
                is_deliverable=True,
                is_preferred=True,
            ),
            MessengerAccount(
                user_id=user_id,
                platform=other_platform,
                platform_user_id="other-42",
                username="other-member",
                linked_at=datetime.now(timezone.utc) + timedelta(seconds=1),
                source="test",
                is_deliverable=True,
                is_preferred=False,
            ),
            MasterclassDayProgress(
                user_id=user_id,
                day_number=4,
                required_step_ids=["day-04-article-01", "day-04-dqs"],
            ),
            MasterclassStepProgress(
                user_id=user_id,
                day_number=4,
                step_index=0,
                step_kind="article",
                completed_at=datetime.now(timezone.utc),
            ),
        ])
        db.execute(
            text("INSERT INTO tg_contacts (user_id, status) VALUES (:user_id, 'active')"),
            {"user_id": str(user_id)},
        )
        db.commit()

    payload = {
        "email": "member@example.test",
        "day": 4,
        "step_index": 1,
        "placement": "day-04-dqs",
    }
    first = client.post("/api/masterclass/apps/dqs/reveal", json=payload)
    repeated = client.post("/api/masterclass/apps/dqs/reveal", json=payload)

    assert first.status_code == repeated.status_code == 200
    assert first.json()["telegram_link_status"] == "queued"
    assert repeated.json()["telegram_link_status"] == "already_queued"
    with factory() as db:
        rows = list(db.scalars(select(MasterclassNotification).where(
            MasterclassNotification.notification_kind == "dqs_app_link"
        )))
        assert len(rows) == 1
        assert rows[0].content_code == "tpl_postpurchase_dqs_app_link"
        assert rows[0].deduplication_key == "app:dqs:revealed:dqs_app_link"
        assert rows[0].payload == {
            "source": "day-4-reveal",
            "target_platform": platform,
            "target_messenger_account_id": str(db.scalar(
                select(MessengerAccount.id).where(
                    MessengerAccount.user_id == user_id,
                    MessengerAccount.platform == platform,
                )
            )),
            "target_platform_user_id": "42",
        }


def test_offer_excludes_owned_product_and_checkout_rechecks_server_price():
    client, factory = setup()
    offer = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-1-gate")
    )
    assert offer.status_code == 200
    data = offer.json()
    assert data["stage"] == "early"
    assert data["expires_at"]
    assert data["offers"][0]["price"] == 2900
    checkout = client.post("/api/masterclass/checkout", json={
        "email": "member@example.test",
        "placement": "recipes-part-1-gate",
        "placement_token": placement_token("recipes-part-1-gate"),
        "offer_code": data["offers"][0]["code"],
    })
    assert checkout.status_code == 200
    assert checkout.json()["cart_command"].startswith("#order:")
    assert " · №" in checkout.json()["cart_command"]
    assert "EB-" not in checkout.json()["cart_command"]
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id))) == 1
        assert db.scalar(select(func.count(OfferCheckout.id))) == 1


def test_day_one_offer_shows_early_price_without_starting_countdown():
    client, factory = setup()
    response = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-1-offer")
    )
    assert response.status_code == 200
    assert response.json()["stage"] == "early"
    assert response.json()["expires_at"] is None
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id))) == 0

    triggered = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-1-gate")
    )
    reopened = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-1-offer")
    )
    assert triggered.json()["expires_at"] is not None
    assert reopened.json()["expires_at"] is None
    assert reopened.json()["offers"][0]["composition"] == "single"
    assert reopened.json()["offers"][0]["details"] == []
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id))) == 1

    for later_placement in ("recipes-part-2-gate", "day-19-offer"):
        later_client, _ = setup()
        later = later_client.get(
            "/api/masterclass/offers?email=member@example.test&"
            + placement_query(later_placement)
        )
        day_one = later_client.get(
            "/api/masterclass/offers?email=member@example.test&"
            + placement_query("day-1-offer")
        )
        assert later.json()["expires_at"] is not None
        assert day_one.json()["expires_at"] is None


def test_single_offers_stay_concise_and_bundles_list_their_products():
    def assert_composition(payload):
        single_cards = [
            card for card in payload["offers"] if card["code"].startswith("single:")
        ]
        assert single_cards
        for card in single_cards:
            assert card["composition"] == "single"
            assert card["details"] == []

        for card in payload["offers"]:
            if card["code"].startswith("bundle:"):
                assert card["composition"] == "bundle"
                assert card["details"]

    client, _ = setup()
    standard = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("offers-hub")
    )
    assert standard.status_code == 200
    assert_composition(standard.json())

    early = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-1-offer")
    )
    bundle = next(
        card for card in early.json()["offers"]
        if card["code"] == "bundle:digital"
    )
    assert bundle["composition"] == "bundle"
    assert bundle["details"]

    remaining_client, factory = setup()
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        for code, status, items in (
            ("additions", "paid", ["recipes", "discussion", "dqs"]),
            ("calories", "pending", ["calories"]),
        ):
            payment = Payment(
                user_id=user.id,
                source="test",
                email_at_purchase="member@example.test",
                product_name_raw=code,
                currency="RUB",
                payment_status=status,
            )
            db.add(payment)
            db.flush()
            if status == "paid":
                paid_id = payment.id
            db.add(OfferCheckout(
                user_id=user.id,
                checkout_kind="account_offer",
                offer_code=f"single:{code}",
                title=code,
                items=items,
                amount=2900,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                payment_id=payment.id,
            ))
        for code in ("ACCESS_RECIPES", "ACCESS_CALORIES", "ACCESS_MASTERCLASS_DISCUSSION", "dqs", "recipes"):
            resource = db.scalar(select(Resource).where(Resource.code == code))
            if resource is None:
                resource = Resource(code=code, name=code, status="active")
                db.add(resource)
                db.flush()
            db.add(UserAccess(
                user_id=user.id,
                resource_id=resource.id,
                source="test",
                source_payment_id=paid_id if code == "recipes" else None,
                granted_at=datetime.now(timezone.utc),
            ))
        db.commit()
    remaining = remaining_client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("offers-hub")
    )
    assert remaining.status_code == 200
    assert {card["code"] for card in remaining.json()["offers"]} == {
        "single:consultation"
    }
    assert_composition(remaining.json())
    owned_names = {
        product["name"] for product in remaining.json()["owned_products"]
    }
    assert "Мастер-класс по изменению питания и пищевых привычек" in owned_names
    assert "Система рецептов" in owned_names
    assert "Мини-курс «Калорийный»" in owned_names
    purchases = {product["code"]: product["purchased"] for product in remaining.json()["owned_products"]}
    assert purchases["recipes"] is True
    assert purchases["calories"] is False
    assert purchases["discussion"] is True
    assert purchases["app:dqs"] is True
    assert purchases["app:recipes"] is False


def test_bundle_rows_use_the_same_catalog_fields_as_single_cards():
    client, _ = setup()
    early = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-1-offer")
    ).json()
    digital_bundle = next(
        card for card in early["offers"] if card["code"] == "bundle:digital"
    )
    assert digital_bundle["title"] == OFFER_CARD_COPY["digital_bundle"]["title"]
    assert digital_bundle["details"] == [
        {
            "code": code,
            "name": early["product_presentations"][code]["name"],
            "description": early["product_presentations"][code]["description"],
        }
        for code in digital_bundle["items"]
    ]

    review = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-19-offer")
    ).json()
    consultation_bundle = next(
        card for card in review["offers"]
        if card["code"] == "bundle:site-short-consultation"
    )
    assert consultation_bundle["details"] == [
        {
            "code": code,
            "name": review["product_presentations"][code]["name"],
            "description": review["product_presentations"][code]["description"],
        }
        for code in consultation_bundle["items"]
    ]

    single_cards = [
        *[card for card in early["offers"] if card["composition"] == "single"],
        *[card for card in review["offers"] if card["composition"] == "single"],
    ]
    assert single_cards
    for card in single_cards:
        code = card["items"][0]
        payload = early if card in early["offers"] else review
        presentation = payload["product_presentations"][code]
        assert card["title"] == presentation["name"]
        assert card["description"] == presentation["description"]
        assert card["long_description"] == OFFER_PRODUCTS[code]["long_description"]


def test_partial_bundle_keeps_the_temporary_full_program_name():
    client, _ = setup()
    response = client.post(
        "/api/masterclass/admin/offer-preview",
        json={
            "stage_code": "review",
            "placement": "day-19-offer",
            "owned_product_codes": ["recipes"],
            "tariff_name": "Минимальный",
            "remaining_hours": 48,
        },
    )
    assert response.status_code == 200
    card = next(
        item for item in response.json()["offers"]
        if item["code"] == "bundle:site-short-consultation"
    )
    assert card["title"] == OFFER_CARD_COPY["consultation_bundle"]["title"]


def test_offer_product_catalog_has_one_complete_card_contract():
    required_fields = {
        "name",
        "description",
        "long_description",
        "resource",
        "standard",
        "status",
        "features",
        "presentation_intro",
        "presentation_program",
    }
    assert OFFER_PRODUCTS
    assert all(set(product) == required_fields for product in OFFER_PRODUCTS.values())
    assert all(product["name"] for product in OFFER_PRODUCTS.values())
    assert all(product["description"] for product in OFFER_PRODUCTS.values())
    assert all(product["resource"] for product in OFFER_PRODUCTS.values())
    assert all(product["standard"] > 0 for product in OFFER_PRODUCTS.values())
    markdown_presentations = {"recipes", "calories", "training"}
    assert all(
        OFFER_PRODUCTS[code]["presentation_intro"] == ""
        and OFFER_PRODUCTS[code]["presentation_program"] == []
        for code in markdown_presentations
    )
    standalone_presentations = {
        code: product
        for code, product in OFFER_PRODUCTS.items()
        if code not in markdown_presentations
    }
    assert all(product["presentation_intro"] for product in standalone_presentations.values())
    assert all(product["presentation_program"] for product in standalone_presentations.values())
    assert all(
        all(item["title"] and item["description"] for item in product["presentation_program"])
        for product in standalone_presentations.values()
    )


def test_offer_payload_links_product_presentations_to_current_checkout_cards():
    client, _ = setup()
    response = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-1-offer")
    )
    assert response.status_code == 200
    payload = response.json()
    recipes = payload["product_presentations"]["recipes"]
    assert recipes["name"]
    assert recipes["description"].startswith("Как")
    assert recipes["intro"] == ""
    assert recipes["program"] == []
    assert recipes["canonical_html"]
    assert recipes["canonical_version"] == 1
    assert "От готовых рецептов — к своим решениям" in recipes["canonical_html"]
    assert "Программа по дням" not in recipes["canonical_html"]
    assert all(set(item) == {"title", "description"} for item in recipes["program"])
    actions = payload["product_offer_actions"]["recipes"]
    assert {action["offer_code"] for action in actions} == {
        "single:recipes", "bundle:digital"
    }
    assert {action["composition"] for action in actions} == {"single", "bundle"}

    calories = payload["product_presentations"]["calories"]
    assert calories["intro"] == ""
    assert calories["program"] == []
    assert calories["canonical_html"]
    assert calories["canonical_version"] == 1
    assert "Курс разделён на четыре этапа" in calories["canonical_html"]


def test_account_offer_entry_prioritises_selected_product_without_resetting_window():
    client, factory = setup()
    triggered = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-1-gate")
    )
    assert triggered.status_code == 200
    with factory() as db:
        offer_before = db.scalar(select(UserOffer))
        assert offer_before is not None
        started_before = offer_before.started_at
        expires_before = offer_before.expires_at

    response = client.get(
        "/api/masterclass/account-offers?email=member@example.test&"
        "focus_product_code=calories"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["focus_product_code"] == "calories"
    assert [card["code"] for card in payload["offers"]][:2] == [
        "single:calories", "bundle:digital"
    ]
    consultation = client.get(
        "/api/masterclass/account-offers?email=member@example.test&"
        "focus_product_code=consultation"
    )
    assert consultation.status_code == 200
    consultation_payload = consultation.json()
    assert consultation_payload["offers"][0]["code"] == "single:consultation"
    assert consultation_payload["offers"][0]["title"] == "Индивидуальная консультация"
    assert consultation_payload["offers"][0]["description"] == (
        "Разбор дневника питания, определение плана действий и ответы на любые вопросы."
    )
    assert consultation_payload["offers"][0]["price"] >= 7000
    consultation_presentation = consultation_payload["product_presentations"]["consultation"]
    assert consultation_presentation["canonical_version"] == 1
    assert "До консультации" in consultation_presentation["canonical_html"]
    assert "presentation_intro" not in consultation_presentation["canonical_html"]
    ordinary = client.get(
        "/api/masterclass/account-offers?email=member@example.test"
    )
    assert ordinary.status_code == 200
    assert [card["code"] for card in consultation_payload["offers"][1:]] == [
        card["code"] for card in ordinary.json()["offers"]
    ]
    with factory() as db:
        offer_after = db.scalar(select(UserOffer))
        assert offer_after.started_at == started_before
        assert offer_after.expires_at == expires_before

    checkout = client.post("/api/masterclass/account-offers/checkout", json={
        "email": "member@example.test",
        "focus_product_code": "calories",
        "offer_code": "single:calories",
    })
    assert checkout.status_code == 200
    assert checkout.json()["cart_command"].startswith("#order:")
    assert " · №" in checkout.json()["cart_command"]
    assert "EB-" not in checkout.json()["cart_command"]
    repeated_checkout = client.post("/api/masterclass/account-offers/checkout", json={
        "email": "member@example.test",
        "focus_product_code": "calories",
        "offer_code": "single:calories",
    })
    assert repeated_checkout.status_code == 200
    assert repeated_checkout.json()["cart_command"] == checkout.json()["cart_command"]
    with factory() as db:
        assert db.scalar(select(func.count(OfferCheckout.id))) == 1
    rejected = client.get(
        "/api/masterclass/account-offers?email=member@example.test&"
        "focus_product_code=training"
    )
    assert rejected.status_code == 409


def test_offer_simulator_is_generated_from_runtime_css_and_product_catalog():
    rendered = render_simulator()
    runtime_css = (
        Path(__file__).parents[1] / "app" / "static" / "masterclass.css"
    ).read_text(encoding="utf-8")
    runtime_js = (
        Path(__file__).parents[1] / "app" / "static" / "masterclass.js"
    ).read_text(encoding="utf-8")
    assert runtime_css in rendered
    assert runtime_js in rendered
    assert 'mc-offer-card mc-offer-card--compact' in runtime_js
    assert 'mc-offer-card--bundle' in runtime_js
    assert "productPresentationMarkup" in rendered
    assert "headerMarkup:offerPageHeaderMarkup" in rendered
    assert "function saleDialog(" in rendered
    assert 'class="mc-sale-close" autofocus aria-label="Закрыть"' in rendered
    assert "account-offers/checkout" in rendered
    assert "${window.EdabalansMasterclassOfferView.headerMarkup()}${window.EdabalansMasterclassOfferView.markup(data)}" in rendered
    assert "data-product-info" in rendered
    assert "__COURSE_CSS__" not in rendered
    assert "__COURSE_JS__" not in rendered
    assert "__PRODUCTS_JSON__" not in rendered
    catalog_json = json.dumps(
        OFFER_PRODUCTS, ensure_ascii=False, separators=(",", ":")
    )
    assert rendered.count(catalog_json) == 1
    assert "/api/masterclass/admin/offer-preview" in rendered
    assert "EdabalansMasterclassOfferView.markup(data)" in rendered


def test_offer_simulator_lists_every_current_course_checkpoint_in_order():
    manifest = json.loads(
        (
            Path(__file__).parents[2]
            / "content"
            / "masterclass"
            / "course"
            / "course.json"
        ).read_text(encoding="utf-8")
    )
    checkpoints = [
        (day["number"], step["placement"], step["event"])
        for day in manifest["days"]
        for step in day["steps"]
        if step["kind"] == "offer"
    ]
    assert checkpoints == [
        (1, "day-1-offer", "day_1_offer_opened"),
        (6, "recipes-part-1-gate", "recipes_part_1_offer_opened"),
        (7, "recipes-part-1-gate", "recipes_part_1_offer_reopened"),
        (8, "recipes-part-1-gate", "recipes_part_1_last_day_opened"),
        (14, "recipes-part-2-gate", "recipes_part_2_offer_opened"),
        (15, "recipes-part-2-gate", "recipes_part_2_offer_reopened"),
        (16, "recipes-part-2-gate", "recipes_part_2_last_day_opened"),
        (19, "day-19-offer", "day_19_offer_opened"),
        (20, "day-21-offer", "day_21_offer_opened"),
    ]
    rendered = render_simulator()
    for _, placement, event in checkpoints:
        assert placement in rendered
    for event in {
        "day_1_offer_opened", "day_19_offer_opened", "day_21_offer_opened",
    }:
        assert event in rendered
    scenarios = course_offer_scenarios()
    assert list(scenarios) == [
        "day1", "day6", "day7", "day8", "day14", "day15", "day16",
        "day19", "day20Review", "day20LastWeek", "standard",
    ]
    for day_number, placement, event in checkpoints:
        matching = [
            item for item in scenarios.values()
            if item["placement"] == placement and item["event"] == event
        ]
        assert matching, f"day {day_number} is absent from simulator scenarios"
    assert 'const stages={"day1"' in rendered


def test_admin_offer_preview_uses_production_offer_builder() -> None:
    client, _ = setup()
    response = client.post(
        "/api/masterclass/admin/offer-preview",
        json={
            "stage_code": "early",
            "placement": "recipes-part-1-gate",
            "owned_product_codes": ["recipes"],
            "tariff_name": "С рецептами",
            "remaining_hours": 48,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["stage"] == "early"
    assert payload["owned_products"][0]["tariff"] == "С рецептами"
    assert payload["owned_products"][1]["code"] == "recipes"
    assert all(product["purchased"] for product in payload["owned_products"])
    assert payload["offers"][0]["code"] == "single:calories"
    assert payload["offers"][1]["code"] == "bundle:site-short-consultation"
    assert payload["expires_at"] is not None
    assert payload["product_presentations"]["app:metabolism"]["full_description"]
    assert "app:metabolism" not in payload["product_offer_actions"]


def test_site_short_offer_presentation_has_the_approved_six_stage_grid():
    expected = {
        "day-1-offer": (["single:recipes", "bundle:digital"], [2900, 3900]),
        "recipes-part-1-gate": (
            ["single:recipes", "bundle:digital", "bundle:site-short-consultation"],
            [2900, 3900, 10900],
        ),
        "recipes-part-2-gate": (
            ["single:recipes", "bundle:digital", "bundle:site-short-consultation"],
            [3300, 4900, 11900],
        ),
        "day-19-offer": (
            ["bundle:digital", "bundle:site-short-consultation", "single:consultation"],
            [5700, 12900, 7500],
        ),
        "day-21-offer": (
            ["single:recipes", "bundle:digital", "bundle:site-short-consultation"],
            [3800, 7000, 14900],
        ),
        "offers-hub": (
            ["single:recipes", "single:calories", "single:consultation"],
            [3900, 3900, 8900],
        ),
    }
    for placement, (codes, prices) in expected.items():
        client, factory = setup()
        if placement == "day-21-offer":
            now = datetime.now(timezone.utc)
            with factory() as db:
                user = db.scalar(select(User).where(User.display_name == "Участник"))
                db.add(UserOffer(
                    user_id=user.id,
                    stage_code="review",
                    started_at=now - timedelta(hours=80),
                    expires_at=now - timedelta(hours=8),
                    snapshot={},
                ))
                db.commit()
        response = client.get(
            "/api/masterclass/offers?email=member@example.test&"
            + placement_query(placement)
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["presentation"] == "site_short_v1"
        assert [card["code"] for card in payload["offers"]] == codes
        assert [card["price"] for card in payload["offers"]] == prices
        assert all(
            item not in {"training", "recordings"}
            for card in payload["offers"]
            for item in card["items"]
        )


def test_site_short_presentation_recalculates_the_third_tariff_for_recipes_owner():
    client, _ = setup()
    response = client.post(
        "/api/masterclass/admin/offer-preview",
        json={
            "stage_code": "review",
            "placement": "day-19-offer",
            "owned_product_codes": ["recipes"],
            "tariff_name": "С рецептами",
            "remaining_hours": 48,
        },
    )
    assert response.status_code == 200
    assert [(card["code"], card["price"], card["items"]) for card in response.json()["offers"]] == [
        ("single:calories", 3500, ["calories"]),
        ("bundle:site-short-consultation", 10700, ["calories", "consultation"]),
        ("single:consultation", 7500, ["consultation"]),
    ]


def test_site_short_recipes_tariff_has_the_approved_six_stage_grid():
    client, _ = setup()
    expected = [
        ("early", "day-1-offer", [2900]),
        ("early", "recipes-part-1-gate", [2900, 9900]),
        ("second", "recipes-part-2-gate", [3300, 10300]),
        ("review", "day-19-offer", [3500, 10700, 7500]),
        ("last_week", "day-21-offer", [3800, 11700]),
        ("standard", "offers-hub", [3900, 8900]),
    ]
    for stage, placement, prices in expected:
        response = client.post(
            "/api/masterclass/admin/offer-preview",
            json={
                "stage_code": stage,
                "placement": placement,
                "owned_product_codes": ["recipes"],
                "tariff_name": "С рецептами",
                "remaining_hours": 48 if stage != "standard" else None,
            },
        )
        assert response.status_code == 200
        assert [card["price"] for card in response.json()["offers"]] == prices


def test_site_short_combined_tariff_is_rechecked_and_saved_by_checkout():
    client, factory = setup()
    offer = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-1-gate")
    ).json()
    combined = next(
        card for card in offer["offers"]
        if card["code"] == "bundle:site-short-consultation"
    )
    checkout = client.post("/api/masterclass/checkout", json={
        "email": "member@example.test",
        "placement": "recipes-part-1-gate",
        "placement_token": placement_token("recipes-part-1-gate"),
        "offer_code": combined["code"],
    })
    assert checkout.status_code == 200
    with factory() as db:
        saved = db.scalar(select(OfferCheckout))
        assert saved.amount == 10900
        assert saved.items == ["recipes", "calories", "consultation"]


def test_offer_placement_cannot_be_forged_by_tilda_client():
    client, factory = setup()
    forged = client.get(
        "/api/masterclass/offers?email=member@example.test&placement=closing-review"
        "&placement_token=" + placement_token("day-2-offer")
    )
    assert forged.status_code == 403

    unknown = client.get(
        "/api/masterclass/offers?email=member@example.test&placement=made-up"
        "&placement_token=" + placement_token("made-up")
    )
    assert unknown.status_code == 422
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id))) == 0


def test_checkout_rejects_token_from_another_offer_stage():
    client, factory = setup()
    response = client.post("/api/masterclass/checkout", json={
        "email": "member@example.test",
        "placement": "closing-review",
        "placement_token": placement_token("day-2-offer"),
        "offer_code": "single:recipes",
    })
    assert response.status_code == 403
    with factory() as db:
        assert db.scalar(select(func.count(OfferCheckout.id))) == 0


def test_old_tilda_lecture_never_returns_an_earlier_discount_stage():
    client, factory = setup()
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        db.add_all([
            UserOffer(
                user_id=user.id,
                stage_code="early",
                started_at=now - timedelta(hours=12),
                expires_at=now + timedelta(hours=84),
                snapshot={},
            ),
            UserOffer(
                user_id=user.id,
                stage_code="review",
                started_at=now - timedelta(hours=1),
                expires_at=now + timedelta(hours=71),
                snapshot={},
            ),
        ])
        db.commit()

    response = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-2-offer")
    )
    assert response.status_code == 200
    assert response.json()["stage"] == "review"
    assert response.json()["expires_at"] is not None
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id)).where(UserOffer.stage_code == "second")) == 0


def test_expired_price_advances_but_next_timer_waits_for_real_checkpoint():
    client, factory = setup()
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        db.add(UserOffer(
            user_id=user.id,
            stage_code="early",
            started_at=now - timedelta(days=5),
            expires_at=now - timedelta(hours=1),
            snapshot={},
        ))
        db.commit()

    passive = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("offers-hub")
    )
    assert passive.status_code == 200
    assert passive.json()["stage"] == "second"
    assert passive.json()["expires_at"] is None
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id)).where(UserOffer.stage_code == "second")) == 0

    checkpoint = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-2-gate")
    )
    assert checkpoint.status_code == 200
    assert checkpoint.json()["stage"] == "second"
    assert checkpoint.json()["expires_at"] is not None
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id)).where(UserOffer.stage_code == "second")) == 1


def test_recipe_windows_start_once_and_repeat_without_moving_due_time():
    client, factory = setup()
    for placement, stage_code in (
        ("recipes-part-1-gate", "early"),
        ("recipes-part-2-gate", "second"),
    ):
        first = client.get(
            "/api/masterclass/offers?email=member@example.test&"
            + placement_query(placement)
        )
        assert first.status_code == 200
        with factory() as db:
            window = db.scalar(
                select(UserOffer).where(UserOffer.stage_code == stage_code)
            )
            due = db.scalar(
                select(MasterclassNotification)
                .join(MasterclassEvent, MasterclassEvent.id == MasterclassNotification.event_id)
                .where(
                    MasterclassNotification.notification_kind == "sales_last_chance_due",
                    MasterclassEvent.event_key == f"offer:{stage_code}:started",
                )
            )
            original = (aware(window.started_at), aware(window.expires_at), aware(due.due_at))
            assert original[1] - original[0] == timedelta(hours=72)
            assert original[1] - original[2] == timedelta(hours=24)

        repeated = client.get(
            "/api/masterclass/offers?email=member@example.test&"
            + placement_query(placement)
        )
        assert repeated.status_code == 200
        with factory() as db:
            window = db.scalar(
                select(UserOffer).where(UserOffer.stage_code == stage_code)
            )
            due = db.scalar(
                select(MasterclassNotification)
                .join(MasterclassEvent, MasterclassEvent.id == MasterclassNotification.event_id)
                .where(
                    MasterclassNotification.notification_kind == "sales_last_chance_due",
                    MasterclassEvent.event_key == f"offer:{stage_code}:started",
                )
            )
            assert (aware(window.started_at), aware(window.expires_at), aware(due.due_at)) == original
            assert db.scalar(
                select(func.count(UserOffer.id)).where(UserOffer.stage_code == stage_code)
            ) == 1


def test_late_repeat_uses_the_original_course_checkpoint_time():
    client, factory = setup()
    opened_at = datetime.now(timezone.utc) - timedelta(hours=24)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        db.add(MasterclassEvent(
            user_id=user.id,
            event_key="course:day:6:step:2:completed",
            event_type="recipes_part_1_offer_opened",
            placement="recipes-part-1-gate",
            occurred_at=opened_at,
            details={"day": 6, "step_index": 2},
        ))
        db.commit()

    response = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-1-gate")
    )
    assert response.status_code == 200
    with factory() as db:
        window = db.scalar(select(UserOffer).where(UserOffer.stage_code == "early"))
        assert abs((aware(window.started_at) - opened_at).total_seconds()) < 1
        assert aware(window.expires_at) == aware(window.started_at) + timedelta(hours=72)


def test_admin_can_generate_signed_tokens_for_tilda_placements():
    client, _ = setup()
    response = client.get("/api/masterclass/admin/embed-tokens")
    assert response.status_code == 200
    placements = response.json()["placements"]
    assert set(placements) >= {
        "day-1-offer",
        "day-2-offer",
        "day-15-offer",
        "day-17-offer",
        "day-19-offer",
        "day-21-offer",
        "recipes-part-1-gate",
        "recipes-part-2-gate",
        "closing-review",
        "offers-hub",
    }
    assert all(len(token) > 20 for token in placements.values())


def test_admin_offer_stages_explain_the_runtime_window_rules():
    client, _ = setup()
    response = client.get("/api/masterclass/admin/offer-stages")
    assert response.status_code == 200
    rules = {row["code"]: row["runtime_rule"] for row in response.json()["stages"]}
    assert "День 6" in rules["early"] and "дни 7–8" in rules["early"]
    assert "День 14" in rules["second"] and "дни 15–16" in rules["second"]
    assert "review.expires_at" in rules["last_week"]
    assert "день 20" in rules["last_week"]

    rejected = client.put("/api/masterclass/admin/offer-stages/early", json={
        "duration_hours": 96,
        "single": 2900,
        "consultation": None,
        "bundle": {"1": 1900, "2": 3900, "3": 5900, "4": 7900},
    })
    assert rejected.status_code == 422

    updated = client.put("/api/masterclass/admin/offer-stages/early", json={
        "duration_hours": 72,
        "single": 2950,
        "consultation": None,
        "bundle": {"1": 1900, "2": 3950, "3": 5900, "4": 7900},
    })
    assert updated.status_code == 200
    stage = next(
        item for item in client.get("/api/masterclass/admin/offer-stages").json()["stages"]
        if item["code"] == "early"
    )
    assert stage["pricing"]["site_short"]["consultation_addon"] == 7000


def test_current_21_day_offer_placements_select_expected_stages():
    expected = {
        "day-1-offer": "early",
        "recipes-part-1-gate": "early",
        "recipes-part-2-gate": "second",
        "day-19-offer": "review",
        "day-21-offer": "standard",
    }
    for placement, stage in expected.items():
        client, _ = setup()
        response = client.get(
            "/api/masterclass/offers?email=member@example.test&"
            + placement_query(placement)
        )
        assert response.status_code == 200
        assert response.json()["stage"] == stage


def test_course_progress_is_server_side_and_steps_are_strictly_sequential():
    client, factory = setup()
    manifest = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    )
    assert manifest.status_code == 200
    manifest_data = manifest.json()
    assert len(manifest_data["days"]) == 20
    assert manifest_data["title"] == (
        "Мастер-класс по изменению питания и пищевых привычек"
    )
    assert manifest_data["days"][0]["title"] == "Добро пожаловать!"
    day_steps = manifest_data["days"][0]["steps"]
    assert all(
        isinstance(step.get("durationMinutes"), int)
        and step["durationMinutes"] >= 0
        for step in day_steps
    )
    assert all(
        step["durationMinutes"] > 0
        for step in day_steps
        if step["kind"] == "article"
    )
    assert all(
        step["durationMinutes"] == 0
        for step in day_steps
        if step["kind"] in {"messenger", "questionnaire", "offer"}
    )
    offer_index = next(
        index for index, step in enumerate(day_steps) if step["id"] == "day-01-offer"
    )
    assert offer_index == len(day_steps) - 1

    account = client.get("/api/account?email=member@example.test")
    assert account.status_code == 200
    assert account.json()["courses"][0]["tariff"] == "С обсуждениями"
    assert account.json()["purchased_products"][0]["product_code"] == "MASTERCLASS_RECIPES"

    state = client.get("/api/masterclass/course?email=member@example.test")
    assert state.status_code == 200
    assert state.json()["masterclass_tariff"] == "С обсуждениями"
    day = state.json()["days"][0]
    assert day["opened"] is True
    assert day["steps_total"] == len(
        [step for step in day_steps if not step.get("hidden", False)]
    )
    assert day["completed_steps"] == []
    assert day["task_unlocked"] is False
    assert day["offer"] is None

    skipped = client.post(
        "/api/masterclass/course/days/1/steps/1/complete",
        json={"email": "member@example.test"},
    )
    assert skipped.status_code == 409
    assert skipped.json()["detail"]["reason"] == "previous_step_not_completed"

    visible_before_offer = [
        index
        for index, step in enumerate(day_steps[:offer_index])
        if not step.get("hidden", False)
    ]
    for index in visible_before_offer:
        completed = client.post(
            f"/api/masterclass/course/days/1/steps/{index}/complete",
            json={"email": "member@example.test"},
        )
        assert completed.status_code == 200
    before_offer = completed.json()["days"][0]
    assert before_offer["next_step"] == offer_index
    assert before_offer["offer"]["placement"] == "day-1-offer"
    assert len(before_offer["offer"]["placement_token"]) > 20
    assert before_offer["task_unlocked"] is False
    task_before_offer = client.post(
        "/api/masterclass/course/days/1/task/open",
        json={"email": "member@example.test"},
    )
    assert task_before_offer.status_code == 409
    assert task_before_offer.json()["detail"]["reason"] == "materials_not_completed"

    offer = client.post(
        f"/api/masterclass/course/days/1/steps/{offer_index}/complete",
        json={"email": "member@example.test"},
    )
    assert offer.status_code == 200
    assert offer.json()["days"][0]["task_unlocked"] is True
    opened_task = client.post(
        "/api/masterclass/course/days/1/task/open",
        json={"email": "member@example.test"},
    )
    assert opened_task.status_code == 200
    assert opened_task.json()["days"][0]["completed"] is False

    check_count = offer.json()["days"][0]["check_count"]
    for position, index in enumerate(reversed(range(check_count))):
        checked = client.put(
            f"/api/masterclass/course/days/1/checks/{index}",
            json={"email": "member@example.test", "checked": True},
        )
        assert checked.status_code == 200
        assert checked.json()["days"][0]["completed"] is True
        assert checked.json()["days"][0]["checkmarks"][str(index)] is True
        if position == 0:
            assert index != 0
            assert checked.json()["days"][0]["checkmarks"].get("0") is not True
    reloaded = client.get("/api/masterclass/course?email=member@example.test")
    assert reloaded.status_code == 200
    assert all(reloaded.json()["days"][0]["checkmarks"][str(index)] is True
               for index in range(check_count))
    assert checked.json()["days"][0]["completed"] is True

    unchecked = client.put(
        "/api/masterclass/course/days/1/checks/0",
        json={"email": "member@example.test", "checked": False},
    )
    assert unchecked.status_code == 200
    assert unchecked.json()["days"][0]["checkmarks"]["0"] is False
    assert unchecked.json()["days"][0]["completed"] is True

    with factory() as db:
        reminder = db.scalar(select(MasterclassNotification).where(
            MasterclassNotification.notification_kind == "course_day_unopened_18h"
        ))
        assert reminder is not None
        assert reminder.payload["day"] == 2
        assert reminder.payload["day_title"]

    too_early = client.post(
        "/api/masterclass/course/days/2/open",
        json={"email": "member@example.test"},
    )
    assert too_early.status_code == 409
    assert too_early.json()["detail"]["reason"] == "timer"

    with factory() as db:
        progress = db.scalar(
            select(MasterclassDayProgress).where(
                MasterclassDayProgress.day_number == 1
            )
        )
        progress.first_opened_at = datetime.now(timezone.utc) - timedelta(days=2)
        progress.completed_at = datetime.now(timezone.utc) - timedelta(days=2)
        db.commit()
    opened = client.post(
        "/api/masterclass/course/days/2/open",
        json={"email": "member@example.test"},
    )
    assert opened.status_code == 200
    assert opened.json()["days"][1]["opened"] is True

    repeated = client.post(
        "/api/masterclass/course/days/2/open",
        json={"email": "member@example.test"},
    )
    assert repeated.status_code == 200
    with factory() as db:
        stalled = list(db.scalars(
            select(MasterclassNotification).where(
                MasterclassNotification.notification_kind == "course_stalled_72h"
            )
        ))
        assert stalled
        assert all(row.content_code == "tpl_postpurchase_tempo_late" for row in stalled)
        pending_stall = next(row for row in stalled if row.status == "pending")
        due = pending_stall.due_at.replace(tzinfo=timezone.utc) if pending_stall.due_at.tzinfo is None else pending_stall.due_at
        assert timedelta(hours=71, minutes=59) < due - datetime.now(timezone.utc) <= timedelta(hours=72)
        assert db.scalar(
            select(func.count(MasterclassEvent.id)).where(
                MasterclassEvent.event_key == "course:day:2:opened"
            )
        ) == 1


def test_course_api_uses_tilda_email_but_still_requires_server_access():
    client, factory = setup()
    opened = client.get(
        "/api/masterclass/course?email=member@example.test",
        headers={},
    )
    assert opened.status_code == 200
    with factory() as db:
        without_access = User(display_name="Участник без покупки", status="active")
        db.add(without_access)
        db.flush()
        db.add(UserEmail(
            user_id=without_access.id,
            email_original="known-without-access@example.test",
            email_normalized="known-without-access@example.test",
            is_primary=True,
            source="test",
        ))
        db.add_all([
            UserLegalAcceptance(
                user_id=without_access.id,
                document_code=item["code"],
                document_version=item["version"],
                source="test",
            )
            for item in LEGAL_DOCUMENTS
        ])
        db.commit()
    denied = client.get(
        "/api/masterclass/course?email=known-without-access@example.test"
    )
    assert denied.status_code == 403


def test_admin_can_enable_isolated_accelerated_course_profile():
    client, _ = setup()
    enabled = client.put(
        "/api/masterclass/admin/test-profile",
        json={
            "email": "member@example.test",
            "enabled": True,
            "day_interval_seconds": 20,
            "notification_delay_seconds": 10,
        },
    )
    assert enabled.status_code == 200
    state = client.get("/api/masterclass/course?email=member@example.test")
    assert state.status_code == 200
    payload = state.json()
    opened = datetime.fromisoformat(payload["days"][0]["first_opened_at"])
    unlock = datetime.fromisoformat(payload["days"][0]["next_day_unlock_at"])
    assert payload["accelerated_test"] is True
    assert (unlock - opened).total_seconds() == 20


def test_admin_reset_moves_course_to_current_policy_and_restores_messenger_step():
    client, factory = setup()
    assert client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    ).json()["days"][0]["steps"][2]["hidden"] is True
    assert client.get(
        "/api/masterclass/course?email=member@example.test"
    ).status_code == 200

    reset = client.post(
        "/api/masterclass/admin/test-profile/reset",
        json={"email": "member@example.test"},
    )

    assert reset.status_code == 200
    assert reset.json()["course_policy_version"] == 2
    manifest = client.get(
        "/api/masterclass/course/manifest?email=member@example.test"
    ).json()
    messenger = next(
        step for step in manifest["days"][0]["steps"]
        if step["id"] == "day-01-messenger-link"
    )
    assert messenger["hidden"] is False
    with factory() as db:
        policy = db.scalar(select(UserCoursePolicy))
        assert policy is not None
        assert policy.unlock_mode == "paced"
        assert policy.course_policy_version == 2
        assert db.scalar(select(func.count(MasterclassDayProgress.id))) == 0
        assert db.scalar(select(func.count(MasterclassStepProgress.id))) == 0


def test_closing_review_sends_one_copy_only_after_submit():
    client, factory = setup()
    first = client.get("/api/masterclass/questionnaires/closing-review?email=member@example.test")
    second = client.get("/api/masterclass/questionnaires/closing-review?email=member@example.test")
    assert first.status_code == second.status_code == 200
    assert first.json()["consultation_description_url"].endswith(
        "?course_day=19&course_material=day-19-article-02"
    )
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassNotification.id))) == 0
        assert db.scalar(select(func.count(MasterclassEvent.id)).where(
            MasterclassEvent.event_type == "closing_review_opened"
        )) == 1

    answer = {
        "email": "member@example.test",
        "question_code": "new_discoveries",
        "answer_text": "Я стал иначе смотреть на структуру рациона",
    }
    assert client.put(
        "/api/masterclass/questionnaires/closing-review/answer", json=answer
    ).status_code == 200
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassNotification.id))) == 0
    submitted = client.post(
        "/api/masterclass/questionnaires/closing-review/submit",
        json={"email": "member@example.test"},
    )
    repeated = client.post(
        "/api/masterclass/questionnaires/closing-review/submit",
        json={"email": "member@example.test"},
    )
    assert submitted.status_code == repeated.status_code == 200
    assert submitted.json()["messenger_link_status"] == "queued"

    with factory() as db:
        rows = list(db.scalars(select(MasterclassNotification)))
        assert len(rows) == 1
        assert rows[0].notification_kind == "closing_review_copy"
        assert rows[0].content_code == "tpl_postpurchase_closing_review_copy"
        assert rows[0].payload["questionnaire_kind"] == "closing-review"
        assert db.scalar(select(func.count(MasterclassEvent.id)).where(
            MasterclassEvent.event_type == "closing_review_submitted"
        )) == 1


@pytest.mark.parametrize("day", [3, 4, 9])
def test_course_video_streams_ranges_for_an_unlocked_member(tmp_path, monkeypatch, day):
    client, factory = setup()
    monkeypatch.setattr(masterclass_routes_module, "COURSE_VIDEO_DIR", tmp_path)
    body = b"0123456789abcdef"
    (tmp_path / f"day-{day:02d}.mp4").write_bytes(body)
    with factory() as db:
        user_id = db.scalar(select(User.id))
    assert client.put(
        f"/admin/api/users/{user_id}/course-policies/ACCESS_MASTERCLASS",
        json={"unlock_mode": "fully_unlocked"},
    ).status_code == 200
    url = f"/api/masterclass/course/video/{day}.mp4"
    response = client.get(url, headers={"Range": "bytes=4-7"})
    assert response.status_code == 206
    assert response.content == body[4:8]
    assert response.headers["content-range"] == "bytes 4-7/16"
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"] == "private, no-store"
    assert client.get(url, headers={"Range": "bytes=-4"}).content == body[-4:]
    head = client.head(url)
    assert head.status_code == 200
    assert head.content == b""
    assert head.headers["content-length"] == str(len(body))
    assert client.get(url).content == body
    (tmp_path / f"day-{day:02d}.mp4").unlink()
    assert client.get(url).status_code == 404


def test_course_video_opens_on_schedule_and_remains_available_after_opening(tmp_path, monkeypatch):
    client, factory = setup()
    monkeypatch.setattr(masterclass_routes_module, "COURSE_VIDEO_DIR", tmp_path)
    body = b"course video"
    (tmp_path / "day-03.mp4").write_bytes(body)
    url = "/api/masterclass/course/video/3.mp4"
    # The next local 06:00 must have passed even when CI runs before 06:00 Moscow.
    now = datetime.now(timezone.utc)
    with factory() as db:
        user_id = db.scalar(select(User.id))
        db.add(MasterclassDayProgress(
            user_id=user_id, day_number=2,
            first_opened_at=now - timedelta(days=3),
            completed_at=now - timedelta(days=2),
        ))
        db.commit()
    assert client.get(url).content == body
    assert client.post(
        "/api/masterclass/course/days/3/open", json={"email": "member@example.test"},
    ).status_code == 200
    with factory() as db:
        previous = db.scalar(select(MasterclassDayProgress).where(MasterclassDayProgress.day_number == 2))
        previous.completed_at = None
        db.commit()
    assert client.get(url).content == body


def test_course_video_enforces_session_entitlement_day_and_active_source(tmp_path, monkeypatch):
    client, factory = setup()
    monkeypatch.setattr(masterclass_routes_module, "COURSE_VIDEO_DIR", tmp_path)
    (tmp_path / "day-03.mp4").write_bytes(b"private video")
    url = "/api/masterclass/course/video/3.mp4"
    assert client.get(url).status_code == 403  # Purchased, but day 3 is still closed.
    assert client.head(url).status_code == 403
    assert client.get("/api/masterclass/course/video/999.mp4").status_code == 404
    assert client.get("/api/masterclass/course/video/1.mp4").status_code == 404
    with factory() as db:
        user_id = db.scalar(select(User.id))
    assert client.put(
        f"/admin/api/users/{user_id}/course-policies/ACCESS_MASTERCLASS",
        json={"unlock_mode": "fully_unlocked"},
    ).status_code == 200
    with factory() as db:
        from app.course_structure_service import active_course_version, publish_course_structure
        from copy import deepcopy
        current = active_course_version(db)
        manifest = deepcopy(current.payload)
        next(day for day in manifest["days"] if day["number"] == 3)["videoId"] = ""
        publish_course_structure(db, manifest=manifest, expected_version=current.version_no, admin="test")
    assert client.get(url).status_code == 404
    with factory() as db:
        access = db.scalar(select(UserAccess).join(Resource).where(Resource.code == "ACCESS_MASTERCLASS"))
        access.revoked_at = datetime.now(timezone.utc)
        db.commit()
    assert client.get(url).status_code == 403
    client.cookies.clear()
    assert client.get(url).status_code == 401
    assert client.head(url).status_code == 401


def test_course_content_uses_the_same_member_session():
    client, _ = setup()
    imported = client.get(
        "/api/masterclass/course/content/extracted-2026-08-23.json"
        "?email=member@example.test"
    )
    assert imported.status_code == 200
    assert imported.json()["pages"]
    response = client.get(
        "/api/masterclass/course/content/44-anchor-points-in-nutrition.md"
        "?email=member@example.test"
    )
    assert response.status_code == 200
    assert response.text.strip()
    assert response.headers["cache-control"] == "private, no-store"
    assert client.get(
        "/api/masterclass/course/content/not-allowed.txt?email=member@example.test"
    ).status_code == 404


def test_recipe_gate_uses_access_and_records_open_once():
    client, factory = setup()
    denied = client.get(
        "/api/masterclass/gate/1?email=member@example.test&placement_token="
        + placement_token("recipes-part-1-gate")
    ).json()
    assert denied["allowed"] is False
    assert denied["state"] == "offer"
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        recipes = db.scalar(select(Resource).where(Resource.code == "ACCESS_RECIPES"))
        db.add(UserAccess(user_id=user.id, resource_id=recipes.id, source="test", granted_at=datetime.now(timezone.utc)))
        db.commit()
    allowed = client.get(
        "/api/masterclass/gate/1?email=member@example.test&placement_token="
        + placement_token("recipes-part-1-gate")
    ).json()
    assert allowed["allowed"] is True
    assert allowed["state"] == "content"
    assert allowed["title"] == "Рецепты · часть 1"
    assert [item["stepId"] for item in allowed["items"]] == [
        "day-07-recipe-author-oatmeal",
        "day-07-recipe-red-lentils",
        "day-07-recipe-broccoli",
        "day-07-recipe-marinara",
        "day-07-recipe-white-sauce",
        "day-07-recipe-lazy-khachapuri",
        "day-07-recipe-caesar",
        "day-07-recipe-tuna-family",
    ]
    assert all(
        item["status"] == "ready"
        and item["openable"] is True
        and item["required"] is False
        for item in allowed["items"]
    )
    with factory() as db:
        assert db.scalar(select(func.count(MasterclassEvent.id)).where(
            MasterclassEvent.event_type == "recipes_part_1_opened"
        )) == 1
        assert db.scalar(select(func.count(MasterclassNotification.id)).where(
            MasterclassNotification.notification_kind == "recipes_followup"
        )) == 0
        assert db.scalar(select(func.count(MasterclassNotification.id)).where(
            MasterclassNotification.notification_kind == "sales_last_chance_due"
        )) == 1
    queue = client.get("/api/masterclass/admin/notifications")
    assert queue.status_code == 200
    assert queue.json()["notifications"][0]["kind"] == "sales_last_chance_due"


def test_admin_preview_lists_only_masterclass_users_with_primary_email():
    client, _ = setup()
    response = client.get("/api/masterclass/admin/users")
    assert response.status_code == 200
    assert response.json()["users"] == [{
        "id": response.json()["users"][0]["id"],
        "display_name": "Участник",
        "email": "member@example.test",
    }]


def test_site_short_consultation_is_separate_only_on_day_19_or_standard_prices():
    client, factory = setup()
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        now = datetime.now(timezone.utc)
        db.add(UserOffer(user_id=user.id, stage_code="second", started_at=now - timedelta(days=4), expires_at=now - timedelta(hours=1), snapshot={}))
        db.commit()

    recipe_offer = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("recipes-part-2-gate")
    ).json()
    assert recipe_offer["stage"] == "standard"
    assert all(card["code"] != "single:consultation" for card in recipe_offer["offers"])

    review_offer = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-19-offer")
    ).json()
    assert review_offer["stage"] == "review"
    assert any(card["code"] == "single:consultation" for card in review_offer["offers"])
    assert review_offer["offers"][1]["code"] == "bundle:site-short-consultation"
    assert "consultation" in review_offer["offers"][1]["items"]


def test_review_expiry_automatically_starts_final_week_before_day_21():
    client, factory = setup()
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        review = UserOffer(
            user_id=user.id,
            stage_code="review",
            started_at=now - timedelta(hours=80),
            expires_at=now - timedelta(hours=8),
            snapshot={},
        )
        db.add(review)
        db.commit()
    passive = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("offers-hub")
    )
    assert passive.status_code == 200
    assert passive.json()["stage"] == "last_week"
    assert passive.json()["expires_at"] is not None
    assert [card["code"] for card in passive.json()["offers"]] == [
        "single:recipes",
        "bundle:digital",
        "bundle:site-short-consultation",
    ]
    with factory() as db:
        final = db.scalar(select(UserOffer).where(UserOffer.stage_code == "last_week"))
        assert final is not None
        final_started = aware(final.started_at)
        final_expires = aware(final.expires_at)
        assert final_started == aware(review.expires_at)
        assert final_expires - final_started == timedelta(hours=168)
        original_times = (final_started, final_expires)

    checkpoint = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-21-offer")
    )
    assert checkpoint.status_code == 200
    assert checkpoint.json()["stage"] == "last_week"
    assert checkpoint.json()["expires_at"] is not None
    with factory() as db:
        final = db.scalar(select(UserOffer).where(UserOffer.stage_code == "last_week"))
        assert (aware(final.started_at), aware(final.expires_at)) == original_times
        due = db.scalar(select(MasterclassNotification).where(
            MasterclassNotification.notification_kind == "sales_last_chance_due"
        ))
        assert due is not None
        assert due.payload["stage"] == "last_week"


def test_site_short_day_21_shows_standard_consultation_after_final_week():
    client, factory = setup()
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        db.add(UserOffer(
            user_id=user.id,
            stage_code="review",
            started_at=now - timedelta(days=12),
            expires_at=now - timedelta(days=12) + timedelta(hours=72),
            snapshot={},
        ))
        db.add(UserOffer(
            user_id=user.id,
            stage_code="last_week",
            started_at=now - timedelta(days=9),
            expires_at=now - timedelta(hours=1),
            snapshot={},
        ))
        db.commit()
    response = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-21-offer")
    )
    assert response.status_code == 200
    assert response.json()["stage"] == "standard"
    assert [card["code"] for card in response.json()["offers"]] == [
        "single:recipes", "single:calories", "single:consultation"
    ]

def test_day_19_fixes_review_and_last_week_timeline_once():
    client, factory = setup()
    first = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-19-offer")
    )
    repeated = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-19-offer")
    )
    assert first.status_code == repeated.status_code == 200
    with factory() as db:
        review = db.scalar(select(UserOffer).where(UserOffer.stage_code == "review"))
        final = db.scalar(select(UserOffer).where(UserOffer.stage_code == "last_week"))
        assert aware(review.expires_at) - aware(review.started_at) == timedelta(hours=72)
        assert aware(final.started_at) == aware(review.expires_at)
        assert aware(final.expires_at) - aware(final.started_at) == timedelta(days=7)
        assert db.scalar(select(func.count(UserOffer.id))) == 2
        assert db.scalar(
            select(func.count(MasterclassNotification.id)).where(
                MasterclassNotification.notification_kind == "sales_last_chance_due"
            )
        ) == 2


def test_day_21_during_review_only_shows_its_existing_remainder():
    client, factory = setup()
    started = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-19-offer")
    )
    assert started.status_code == 200
    with factory() as db:
        review = db.scalar(select(UserOffer).where(UserOffer.stage_code == "review"))
        original = (aware(review.started_at), aware(review.expires_at))

    day_21 = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("day-21-offer")
    )
    assert day_21.status_code == 200
    assert day_21.json()["stage"] == "review"
    assert datetime.fromisoformat(day_21.json()["expires_at"]) == original[1]
    with factory() as db:
        review = db.scalar(select(UserOffer).where(UserOffer.stage_code == "review"))
        final = db.scalar(select(UserOffer).where(UserOffer.stage_code == "last_week"))
        assert (aware(review.started_at), aware(review.expires_at)) == original
        assert aware(final.started_at) == original[1]
        assert db.scalar(select(func.count(UserOffer.id))) == 2


def test_offers_hub_does_not_resurrect_final_discount_after_week_has_elapsed():
    client, factory = setup()
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        db.add_all([
            UserOffer(
                user_id=user.id,
                stage_code="review",
                started_at=now - timedelta(days=12),
                expires_at=now - timedelta(days=9),
                snapshot={},
            ),
            UserOffer(
                user_id=user.id,
                stage_code="last_week",
                started_at=now - timedelta(days=9),
                expires_at=now - timedelta(days=2),
                snapshot={},
            ),
        ])
        db.commit()

    response = client.get(
        "/api/masterclass/offers?email=member@example.test&"
        + placement_query("offers-hub")
    )
    assert response.status_code == 200
    assert response.json()["stage"] == "standard"
    assert response.json()["expires_at"] is None
    assert len(response.json()["offers"]) == 3
    assert all(card["code"].startswith("single:") for card in response.json()["offers"])
    assert all(card["price"] == card["standard_price"] for card in response.json()["offers"])
    with factory() as db:
        assert db.scalar(select(func.count(UserOffer.id)).where(UserOffer.stage_code == "last_week")) == 1


def test_admin_lists_personal_offer_window_with_effective_expired_status():
    client, factory = setup()
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = db.scalar(select(User).where(User.display_name == "Участник"))
        db.add(UserOffer(
            user_id=user.id,
            stage_code="early",
            started_at=now - timedelta(days=5),
            expires_at=now - timedelta(days=1),
            status="active",
            snapshot={},
        ))
        db.commit()

    response = client.get("/api/masterclass/admin/user-offers")
    assert response.status_code == 200
    assert response.json()["offers"][0]["email"] == "member@example.test"
    assert response.json()["offers"][0]["stage_code"] == "early"
    assert response.json()["offers"][0]["status"] == "expired"


def test_crm_card_contains_masterclass_answers_events_and_offer_windows():
    client, factory = setup()
    payload = {
        "email": "member@example.test",
        "question_code": "main_request",
        "answer_text": "Хочу выстроить питание",
    }
    assert client.put("/api/masterclass/questionnaires/onboarding/answer", json=payload).status_code == 200
    assert client.get(
        "/api/masterclass/gate/1?email=member@example.test&placement_token="
        + placement_token("recipes-part-1-gate")
    ).status_code == 200
    with factory() as db:
        user_id = db.scalar(select(User.id).where(User.display_name == "Участник"))

    response = client.get(f"/admin/api/users/{user_id}")
    assert response.status_code == 200
    data = response.json()["masterclass"]
    assert data["questionnaires"][0]["answers"][0]["title"] == "Главный запрос, с которым вы пришли"
    assert data["questionnaires"][0]["answers"][0]["answer"] == "Хочу выстроить питание"
    assert "recipes_part_1_opened" in {event["type"] for event in data["events"]}
    assert data["offers"][0]["stage"] == "early"


def test_masterclass_article_media_route_serves_only_registered_image_tree() -> None:
    client, _ = setup()
    legacy_image = client.get(
        "/course-assets/masterclass/media/55-store-food-without-cooking/"
        "lavka-cutlets-turkey-dietary-2026-08-30.png"
    )
    assert legacy_image.status_code == 200
    assert legacy_image.headers["content-type"] == "image/png"
    assert legacy_image.headers["cache-control"] == "public, max-age=86400"

    editorial_image = client.get(
        "/course-assets/masterclass/media/01-food-diary/"
        "max-channel-collage-2026-09-20.png"
    )
    assert editorial_image.status_code == 200
    assert editorial_image.headers["content-type"] == "image/png"
    assert editorial_image.headers["cache-control"] == "public, max-age=86400"

    second_editorial_image = client.get(
        "/course-assets/masterclass/media/01-food-diary/"
        "telegram-channel-collage-2026-09-20.webp"
    )
    assert second_editorial_image.status_code == 200
    assert second_editorial_image.headers["content-type"] == "image/webp"

    escaped = client.get(
        "/course-assets/masterclass/media/%2E%2E/course/course.json"
    )
    assert escaped.status_code == 404


def test_masterclass_outline_and_material_cards_do_not_render_summaries() -> None:
    root = Path(__file__).resolve().parents[2]
    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")

    menu = course_html[
        course_html.index("function renderMenu"):course_html.index("function directMp4")
    ]
    topic = course_html[
        course_html.index("function topicCard"):course_html.index("function renderDay")
    ]
    assert "x[1]" not in menu
    assert "day-progress" not in menu
    assert "day-kind" not in menu
    assert "t.summary" not in topic
    assert "summary?" not in topic
    assert "step.editorialHtml" in course_html
    assert "special-material-prelude" in course_html


def test_masterclass_duration_counts_present_video_and_hides_zero_time_steps() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads(
        (root / "content" / "masterclass" / "course" / "course.json").read_text(
            encoding="utf-8"
        )
    )
    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")

    first_day, _, third_day, fourth_day = manifest["days"][:4]
    assert first_day["media"] == "none"
    assert first_day["video"] == 18
    assert third_day["media"] == "video"
    assert third_day["video"] == 29
    assert fourth_day["media"] == "video"
    assert fourth_day["video"] == 18.3

    zero_time_steps = {
        "day-01-messenger-link",
        "day-01-questionnaire",
        "day-01-offer",
        "day-02-current-diet",
        "day-04-dqs",
    }
    durations = {
        step["id"]: step.get("durationMinutes")
        for day in manifest["days"][:4]
        for step in day["steps"]
    }
    assert {step_id for step_id in zero_time_steps if durations[step_id] == 0} == zero_time_steps

    def expected_day_minutes(day: dict) -> int:
        video = (
            math.ceil(day.get("video") or 0)
            if str(day.get("videoId") or "").strip()
            else 0
        )
        return video + sum(
            int(step.get("durationMinutes") or 0)
            for step in day["steps"]
            if not step.get("hidden", False)
        )

    assert [expected_day_minutes(day) for day in manifest["days"][:4]] == [28, 23, 64, 64]

    assert "step.durationMinutes!==undefined&&step.durationMinutes!==null" in course_html
    assert "var video=String(d.videoId||'').trim()?" in course_html
    assert course_html.count("minutes>0?") >= 3


@pytest.mark.parametrize('course_code', ['masterclass-21', 'calories'])
@pytest.mark.parametrize('content_format,content', [
    ('markdown', '<!-- редакторский комментарий -->\r\n\r\n## Раздел\r\n\r\n**Точный** исходник.\r\n'),
    ('html', '<h2>Раздел</h2>\n<p onclick="bad()">Точный исходник.</p>\n'),
])
def test_course_material_source_roundtrip_restore_and_reader_separation(course_code, content_format, content, ordinary_material_sources):
    client, factory = setup()
    listed = client.get(f'/admin/api/courses/{course_code}/materials').json()['materials']
    step_id = 'day-03-article-02' if course_code == 'masterclass-21' else listed[0]['step_id']
    endpoint = f'/admin/api/courses/{course_code}/materials/{step_id}'
    first = client.put(endpoint, json={'expected_version': 0, 'format': content_format, 'content': content})
    assert first.status_code == 200
    assert first.json()['source_content'] == content
    assert first.json()['source_format'] == content_format
    assert first.json()['source_provenance'] == 'editorial_source'
    assert client.get(endpoint).json()['source_content'] == content
    html = first.json()['html']
    assert 'onclick' not in html
    assert 'редакторский комментарий' not in html
    unchanged = client.put(endpoint, json={'expected_version': 1, 'format': content_format, 'content': content})
    assert unchanged.status_code == 200
    assert unchanged.json()['version'] == 1
    replacement = client.put(endpoint, json={'expected_version': 1, 'format': 'markdown', 'content': 'Другой текст.'})
    assert replacement.status_code == 200
    restored = client.post(endpoint + '/versions/1/restore', json={'expected_version': 2})
    assert restored.status_code == 200
    assert restored.json()['version'] == 3
    assert restored.json()['source_content'] == content
    assert restored.json()['source_format'] == content_format
    assert restored.json()['html'] == html
    with factory() as db:
        if course_code == 'masterclass-21':
            from app.course_material_service import published_materials
            public = published_materials(db, allowed_days={3})
        else:
            from app.calorie_course_material_service import published_materials
            public = published_materials(db, allowed_stages={listed[0]['stage']})
        assert public['materials'][step_id]['html'] == html
        assert not any(key.startswith('source_') for key in public['materials'][step_id])


@pytest.mark.parametrize('course_code', ['masterclass-21', 'calories'])
def test_course_material_source_only_edits_create_version_and_legacy_html_is_honest(course_code, ordinary_material_sources):
    client, factory = setup()
    listed = client.get(f'/admin/api/courses/{course_code}/materials').json()['materials']
    step_id = 'day-03-article-02' if course_code == 'masterclass-21' else listed[0]['step_id']
    endpoint = f'/admin/api/courses/{course_code}/materials/{step_id}'
    first = client.put(endpoint, json={'expected_version': 0, 'format': 'markdown', 'content': 'Текст.\n'})
    second = client.put(endpoint, json={'expected_version': 1, 'format': 'markdown', 'content': '<!-- Новая заметка -->\n\nТекст.\n'})
    assert first.status_code == second.status_code == 200
    assert second.json()['html'] == first.json()['html']
    assert second.json()['version'] == 2
    assert second.json()['source_content'] == '<!-- Новая заметка -->\n\nТекст.\n'
    with factory() as db:
        # Reproduce an already existing pre-source-storage version without republishing it.
        source_key = 'masterclass-course-materials' if course_code == 'masterclass-21' else 'calories-course-materials'
        row = db.scalar(select(ContentItemVersion).join(ContentItem, ContentItemVersion.item_id == ContentItem.id).join(ContentSource).where(
            ContentSource.account_key == source_key, ContentItem.external_id == step_id,
            ContentItemVersion.version_no == 1,
        ))
        row.blocks = [{'type': 'article_html', 'html': row.text_content}]
        db.commit()
    restored = client.post(endpoint + '/versions/1/restore', json={'expected_version': 2})
    assert restored.status_code == 200
    assert restored.json()['source_format'] == 'html'
    assert restored.json()['source_content'] == first.json()['html']
    assert restored.json()['html'] == first.json()['html']
    with factory() as db:
        row = db.scalar(select(ContentItemVersion).join(ContentItem, ContentItemVersion.item_id == ContentItem.id).join(ContentSource).where(
            ContentSource.account_key == source_key, ContentItem.external_id == step_id,
            ContentItemVersion.version_no == 3,
        ))
        row.blocks = [{'type': 'article_html', 'html': row.text_content}]
        db.commit()
    legacy = client.get(endpoint).json()
    assert legacy['source_provenance'] == 'legacy_html'
    assert legacy['source_content'] == legacy['html']
    assert legacy['source_format'] == 'html'
    denied = client.put(endpoint, json={'expected_version': 3, 'format': 'trusted_component_html', 'content': '<p>Текст.</p>'})
    assert denied.status_code == 422
