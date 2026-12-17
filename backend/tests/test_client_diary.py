import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from hashlib import sha256

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("ADMIN_USERNAME", "admin@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app import crm_routes
from app.account_auth_routes import ACCOUNT_VIEW_HEADER, COOKIE_NAME, token_hash
from app.database import get_db
from app.main import app
from app.models import AccountCredential, AccountSession, DqsState, User
from test_admin_apps import login, make_client


@pytest.fixture
def diary(tmp_path, monkeypatch):
    monkeypatch.setattr(crm_routes, "PRIVATE_DIARY_DIR", tmp_path)
    monkeypatch.setattr(crm_routes, "PRIVATE_DIARY_SHARE_DIR", tmp_path / "derived-shares")
    client, factory = make_client()
    with factory() as db:
        user = User(display_name="Diary test")
        db.add(user)
        db.flush()
        user_id = user.id
        db.add(DqsState(user_id=user_id, days={"1": {"p": [1], "d": [True]}}))
        db.commit()
    yield client, factory, user_id, tmp_path / f"{user_id}.json"
    app.dependency_overrides.pop(get_db, None)
    client.close()


def test_current_shared_diary_shows_known_fields_and_preserves_missing_and_dqs(diary):
    client, factory, user_id, path = diary
    path.write_text(json.dumps({"data": {"categories": [], "days": [
        {"date": "2026-11-09", "weight": 60, "kcal": 1900, "protein": 120, "fat": 60,
         "carbs": 220, "source": "report"},
        {"date": "2026-11-10", "steps": 0},
    ], "table_from": "2026-11-10"}, "prior_note_ids": []}), encoding="utf-8")
    url = f"/admin/api/users/{user_id}/diary"
    assert client.get(url).status_code == 401
    login(client)
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    days = response.json()["imported"]["days"]
    assert response.json()["imported"]["table_from"] == "2026-11-10"
    assert len(days) == 2  # Display filtering must not discard source records.
    assert (days[0]["weight"], days[0]["kcal"], days[0]["protein"], days[0]["fat"], days[0]["carbs"]) == (60, 1900, 120, 60, 220)
    assert days[0]["steps"] is None
    assert days[1]["steps"] == 0
    assert days[1]["weight"] is days[1]["kcal"] is days[1]["legacy_dqs"] is None
    with factory() as db:
        assert db.scalar(select(DqsState)).days == {"1": {"p": [1], "d": [True]}}
    assert client.get(f"/admin/api/users/{uuid.uuid4()}/diary").status_code == 404


def test_training_corrections_persist_with_author_and_keep_source_unchanged(diary):
    client, factory, user_id, path = diary
    original = json.dumps({"data": {"categories": [], "days": [
        {"date": "2026-11-09", "weight": 60, "activity": "Walk"}
    ]}, "prior_note_ids": []})
    path.write_text(original, encoding="utf-8")
    url = f"/admin/api/users/{user_id}/diary"
    payload = {"date": "2026-11-09", "key": "training", "value": 250}
    assert client.post(url + "/training", json=payload).status_code == 401
    login(client)
    for value in (250, 300, None):
        assert client.post(url + "/training", json={**payload, "value": value}).status_code == 201
    result = client.get(url).json()
    assert [row["value"] for row in result["training_corrections"]] == [250, 300, None]
    assert all(row["who"] == "admin@example.com" and row["at"] for row in result["training_corrections"])
    assert "Расход тренировки, ккал: не указан" in result["notes"][0]["body"]
    assert path.read_text(encoding="utf-8") == original
    with factory() as db:
        assert db.scalar(select(DqsState)).days == {"1": {"p": [1], "d": [True]}}
        other = User(display_name="Another client")
        db.add(other)
        db.commit()
        other_id = other.id
    assert client.post(f"/admin/api/users/{other_id}/diary/training", json={**payload, "value": 900}).status_code == 201
    assert [row["value"] for row in client.get(url).json()["training_corrections"]] == [250, 300, None]
    assert [row["value"] for row in client.get(f"/admin/api/users/{other_id}/diary").json()["training_corrections"]] == [900]
    with factory() as db:
        merged = User(display_name="Merged", merged_into_user_id=user_id)
        db.add(merged)
        db.commit()
        assert client.post(f"/admin/api/users/{merged.id}/diary/training", json=payload).status_code == 404
    assert client.post(f"/admin/api/users/{uuid.uuid4()}/diary/training", json=payload).status_code == 404


@pytest.mark.parametrize("change", [
    {"value": -1}, {"value": "250"}, {"value": True}, {"value": 100001},
    {"date": "2026-02-30"}, {"key": "weight"},
    {"key": "trainingName", "value": "x" * 181},
])
def test_training_correction_rejects_invalid_values(diary, change):
    client, _, user_id, _ = diary
    login(client)
    response = client.post(f"/admin/api/users/{user_id}/diary/training", json={
        "date": "2026-11-09", "key": "training", "value": 250, **change})
    assert response.status_code == 422


def test_dashboard_route_assets_and_legacy_history_remain_protected(diary):
    client, _, user_id, path = diary
    url = f"/admin/client-diary?user={user_id}"
    assert 'client-dashboard-bootstrap' not in client.get(url).text
    login(client)
    page = client.get(url)
    assert "client-dashboard-bootstrap.js?v=" in page.text
    import re
    assets = re.findall(r'(?:src|href)="(/admin/static/client-dashboard[^"?]*\.(?:js|css)\?v=[0-9a-f]{64})"', page.text)
    assert len(assets) == 5
    for asset in assets:
        response = client.get(asset)
        assert response.status_code == 200
        assert response.headers["cache-control"].startswith("private")
    path.write_text('{"data":{"categories":[],"days":[]},"prior_note_ids":[]}', encoding="utf-8")
    assert "client-dashboard-bootstrap" not in client.get(f"/admin/client-diary/history?user={user_id}").text
    client.post("/admin/api/logout")
    assert client.get(assets[0]).status_code == 401


def test_outdated_snapshot_remains_history_only(diary):
    client, _, user_id, path = diary
    path.write_text(json.dumps({"data": {"categories": ["Old"], "days": [
        {"date": "2025-11-09", "weight": 70, "steps": 5000, "steps_qualifier": ">",
         "activity": "run", "alcohol": "", "legacy_dqs": {
             "total": 2, "categories": [{"portions": 1, "score": 2, "variety": True}]}}
    ]}, "prior_note_ids": [], "outdated": True}), encoding="utf-8")
    login(client)
    url = f"/admin/api/users/{user_id}/diary"
    assert client.get(url).json()["imported"] is None
    historical = client.get(url + "?history=true").json()
    assert historical["history_outdated"] is True
    day = historical["imported"]["days"][0]
    assert day["steps_qualifier"] == ">"
    assert day["legacy_dqs"]["total"] == 2


def test_missing_and_corrupt_snapshot_preserve_dashboard(diary):
    client, _, user_id, path = diary
    login(client)
    url = f"/admin/api/users/{user_id}/diary"
    assert client.get(url).json()["imported"] is None
    assert client.get(url + "?history=true").status_code == 404
    path.write_text("not json", encoding="utf-8")
    assert client.get(url).json()["imported"] is None
    assert client.get(url + "?history=true").status_code == 503


def test_share_serves_only_provisioned_snapshot_without_admin_session(diary):
    client, _, user_id, path = diary
    token = "A" * 43
    snapshot = path.parent / f"shared-{sha256(token.encode('ascii')).hexdigest()}.html"
    snapshot.write_text("<html>Client-visible report</html>", encoding="utf-8")
    path.with_suffix(".share").write_text(token, encoding="ascii")
    snapshot.with_suffix(".owner").write_text(str(user_id), encoding="ascii")
    path.with_suffix(".public").touch()
    share = "/client-diary-share"
    diary_api = f"/admin/api/users/{user_id}/diary"
    assert client.get(diary_api).status_code == 401
    shell = client.get(share)
    assert shell.status_code == 200 and token not in shell.text
    assert "location.hash.slice(1)" in shell.text and "form.submit()" in shell.text
    for rejected in ("key=" + "X" * 43, "key=../../", "key=" + "A" * 44):
        assert client.post(share, content=rejected).status_code == 404
    response = client.post(share, content=f"key={token}")
    assert response.status_code == 200
    assert "Client-visible report" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    login(client)
    assert client.get(diary_api).json()["share_token"] == token
    path.with_suffix(".public").unlink()
    assert client.post(share, content=f"key={token}").status_code == 401
    path.with_suffix(".share").unlink()
    assert client.post(share, content=f"key={token}").status_code == 404
    assert client.get(diary_api).json()["share_token"] is None


def test_share_defaults_to_owner_session_and_hides_link_from_clients(diary):
    client, factory, user_id, path = diary
    token = "B" * 43
    snapshot = path.parent / f"shared-{sha256(token.encode('ascii')).hexdigest()}.html"
    snapshot.write_text("<html>Owner-only report</html>", encoding="utf-8")
    path.with_suffix(".share").write_text(token, encoding="ascii")
    share = "/client-diary-share"
    body = f"key={token}"
    assert client.post(share, content=body).status_code == 404
    snapshot.with_suffix(".owner").write_text(str(user_id), encoding="ascii")
    guest = client.post(share, content=body)
    assert guest.status_code == 401 and "Owner-only report" not in guest.text
    now = datetime.now(UTC)
    with factory() as db:
        other = User(display_name="Another user")
        db.add(other)
        db.flush()
        (path.parent / f"{other.id}.public").touch()
        for owner_id, session in ((user_id, "owner-session"), (other.id, "other-session")):
            db.add(AccountCredential(user_id=owner_id, password_hash="unused", issued_via="test"))
            db.add(AccountSession(user_id=owner_id, token_hash=token_hash(session), password_version=1,
                                  expires_at=now + timedelta(hours=1), last_seen_at=now))
        db.commit()
    assert client.post(share, content=body).status_code == 401
    owner_cookie = {"Cookie": f"{COOKIE_NAME}=owner-session"}
    other_cookie = {"Cookie": f"{COOKIE_NAME}=other-session", ACCOUNT_VIEW_HEADER: str(user_id)}
    assert client.post(share, content=body, headers=other_cookie).status_code == 404
    response = client.post(share, content=body, headers=owner_cookie)
    assert response.status_code == 200 and "Owner-only report" in response.text
    assert client.get(f"/admin/api/users/{user_id}/diary", headers=owner_cookie).status_code == 401
    with factory() as db:
        db.scalar(select(AccountSession).where(AccountSession.user_id == user_id)).revoked_at = now
        db.commit()
    assert client.post(share, content=body, headers=owner_cookie).status_code == 401


@pytest.mark.parametrize("field,value", [("weight", 0), ("steps", -1), ("kcal", -1),
                                       ("protein", float("inf")), ("fat", -1), ("carbs", -1)])
def test_invalid_metric_is_rejected(field, value):
    with pytest.raises(ValidationError):
        crm_routes.ImportedDiaryDay.model_validate({"date": "2026-11-09", field: value})


def test_training_and_period_summaries_roundtrip_without_changing_dqs(diary):
    client, factory, user_id, path = diary
    session = {"start": "08:10", "type": "Swim", "moving_seconds": 3600,
               "elapsed_seconds": 4500, "kcal_total": 600, "kcal_active": 530,
               "active_estimated": True, "basal_kcal_day": 1344,
               "duration_basis": "elapsed", "source_url": "https://www.strava.com/activities/123"}
    summary = {"start": "2026-11-01", "end": "2026-11-07", "active": 500,
               "resting": 1500, "total": 2000, "source": "device screenshot"}
    path.write_text(json.dumps({"data": {"categories": [], "days": [
        {"date": "2026-11-01", "training_sessions": [session]}],
        "energy_summaries": [summary]}, "prior_note_ids": []}), encoding="utf-8")
    login(client)
    result = client.get(f"/admin/api/users/{user_id}/diary").json()["imported"]
    assert result["days"][0]["training_sessions"] == [{**session, "id": None, "details": None, "strength_session_id": None}]
    assert result["energy_summaries"] == [summary]
    assert result["days"][0]["kcal"] is None
    with factory() as db:
        assert db.scalar(select(DqsState)).days == {"1": {"p": [1], "d": [True]}}


@pytest.mark.parametrize("change", [{"kcal_active": 601}, {"basal_kcal_day": None},
                                  {"source_url": "javascript:alert(1)"}, {"elapsed_seconds": -1}])
def test_invalid_training_cannot_be_loaded(change):
    session = {"start": "08:10", "type": "Swim", "moving_seconds": 3600,
               "elapsed_seconds": 4500, "kcal_total": 600, "kcal_active": 530,
               "active_estimated": True, "basal_kcal_day": 1344,
               "duration_basis": "elapsed", "source_url": "https://www.strava.com/activities/123", **change}
    with pytest.raises(ValidationError):
        crm_routes.DiaryTrainingSession.model_validate(session)


def test_shared_view_assets_preserve_admin_access(diary):
    client, _, _, _ = diary
    paths = ["/admin/static/client-dashboard-view.mjs", "/admin/static/client-dashboard-view.css"]
    for path in paths:
        assert client.get(path).status_code == 401
    login(client)
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200
        assert response.text


def test_meal_breakdown_survives_protected_diary_read_without_recalculating_report(diary):
    client, factory, user_id, path = diary
    path.write_text(json.dumps({"data": {"categories": [], "days": [
        {"date": "2026-11-09", "kcal": 1000, "meals": {"breakfast": 100.4, "lunch": 500, "dinner": None, "snacks": 0, "reported_total": 1000, "count": 3}}
    ]}, "prior_note_ids": []}), encoding="utf-8")
    url = f"/admin/api/users/{user_id}/diary"
    assert client.get(url).status_code == 401
    login(client)
    meals = client.get(url).json()["imported"]["days"][0]["meals"]
    assert meals == {"breakfast": 100.4, "lunch": 500, "dinner": None, "snacks": 0, "reported_total": 1000, "count": 3}


@pytest.mark.parametrize("meals", [{"breakfast": -1}, {"lunch": float("inf")}, {"dinner": float("nan")}, {"count": 1.5}])
def test_invalid_meal_values_are_rejected(meals):
    with pytest.raises(ValidationError):
        crm_routes.ImportedDiaryDay(date="2026-11-09", meals=meals)


def test_diary_training_corrections_preserve_sources_and_readable_history(diary):
    client, factory, user_id, path = diary
    login(client)
    url = f"/admin/api/users/{user_id}/diary/training"
    for key, value in [("diaryTraining", 125), ("diaryTrainingName", "Танцы после силовой")]:
        assert client.post(url, json={"date": "2026-11-09", "key": key, "value": value}).status_code == 201
    rows = client.get(f"/admin/api/users/{user_id}/diary").json()["training_corrections"]
    assert [(row["key"], row["value"]) for row in rows] == [("diaryTraining",125), ("diaryTrainingName","Танцы после силовой")]
    assert client.post(url, json={"date":"2026-11-09","key":"diaryTraining","value":-1}).status_code == 422
    assert client.post(url, json={"date":"2026-11-09","key":"diaryTrainingName","value":"x"*4001}).status_code == 422


def share_payload():
    return {"startDate":"2026-12-01","fromDate":"2026-12-01","toDate":"2026-12-08","categories":[],"days":[{"date":"2026-12-01","weight":80,"steps":4000,"trainingName":"</script><script>alert(1)</script>","computedEnergy":{"expense":2100}}]}


def test_publish_canonical_readonly_snapshot_requires_admin_and_owner(diary):
    client,factory,uid,path=diary
    endpoint=f"/admin/api/users/{uid}/diary/share"
    assert client.post(endpoint,json=share_payload()).status_code==401
    login(client)
    response=client.post(endpoint,json=share_payload())
    assert response.status_code==200
    result=response.json()
    assert result["requires_login"] is True
    token=result["url"].split("#")[1]
    html=crm_routes._diary_share_html(token).read_text(encoding="utf-8")
    assert 'clientView:true' in html
    assert '</script><script>alert(1)</script>' not in html
    assert '\\u003c/script>' in html
    assert not (path.parent/f"{uid}.public").exists()
    again=client.post(endpoint,json=share_payload())
    assert again.json()["url"]==result["url"]
    assert client.post('/client-diary-share',content='key='+token).status_code==401
    assert not path.exists(), 'Publishing does not overwrite diary source'
    with factory() as db:
        assert db.scalar(select(DqsState).where(DqsState.user_id==uid)).days=={"1":{"p":[1],"d":[True]}}
    out=os.environ.get('CLIENT_SHARE_EVIDENCE')
    if out:
        from pathlib import Path
        Path(out).write_text(html,encoding='utf-8')


def test_publish_rejects_private_fields_bad_shapes_and_unknown_users(diary):
    client,factory,uid,path=diary
    login(client)
    endpoint=f"/admin/api/users/{uid}/diary/share"
    data=share_payload();data['days'][0]['note']='secret CRM note'
    assert client.post(endpoint,json=data).status_code==422
    data=share_payload();data['days'][0]['p']=[1]
    assert client.post(endpoint,json=data).status_code==422
    data=share_payload();data['days'][0]['date']='2026-11-30'
    assert client.post(endpoint,json=data).status_code==422
    assert client.post(f"/admin/api/users/{uuid.uuid4()}/diary/share",json=share_payload()).status_code==404
    assert client.post(endpoint,content=b'x'*2_000_001).status_code==413


def test_workout_component_is_served_only_to_admin(diary):
    client,_,_,_=diary
    assert client.get('/admin/static/client-dashboard-workout-tags.mjs').status_code==401
    login(client)
    response=client.get('/admin/static/client-dashboard-workout-tags.mjs')
    assert response.status_code==200
    assert 'export function workoutItems' in response.text


@pytest.mark.parametrize("metadata", [{}, {"start": None, "moving_seconds": None,
    "elapsed_seconds": None, "kcal_total": None, "source_url": None}])
def test_training_unknown_metadata_roundtrip(diary, metadata):
    client, _, user_id, path = diary
    session = {"id": "synthetic-session-1", "type": "dance", "details": "Reported activity",
               "kcal_active": 0, **metadata}
    day = {"date": "2026-11-09", "closed": False, "food_complete": None,
           "workouts_complete": True, "note": "Partial food record", "training_sessions": [session]}
    path.write_text(json.dumps({"data": {"categories": [], "days": [day], "period_from": "2026-11-09"}, "prior_note_ids": []}), encoding="utf-8")
    login(client)
    imported = client.get(f"/admin/api/users/{user_id}/diary").json()["imported"]
    assert imported["period_from"] == "2026-11-09"
    result = imported["days"][0]
    for key in ("closed", "food_complete", "workouts_complete", "note"):
        assert result[key] == day[key]
    stored = result["training_sessions"][0]
    assert stored["id"] == session["id"] and stored["kcal_active"] == 0
    for key in ("start", "moving_seconds", "elapsed_seconds", "kcal_total", "source_url"):
        assert stored[key] is None


@pytest.mark.parametrize("change", [
    {"id": None}, {"id": ""}, {"id": "   "}, {"start": "24:00"},
    {"moving_seconds": -1}, {"elapsed_seconds": -1}, {"elapsed_seconds": 1.5},
    {"kcal_total": -1}, {"kcal_active": -1}, {"kcal_total": float("inf")},
    {"kcal_active": float("nan")}, {"kcal_total": 0, "kcal_active": 1},
    {"source_url": "invalid"}, {"active_estimated": True},
])
def test_training_unknown_metadata_preserves_validation(change):
    with pytest.raises(ValidationError):
        crm_routes.DiaryTrainingSession.model_validate({"id": "synthetic-session-1", "type": "dance", **change})


def test_training_known_zero_and_estimate_with_unknown_total():
    row = crm_routes.DiaryTrainingSession.model_validate({"id": "synthetic-session-1", "type": "dance",
        "start": "00:00", "moving_seconds": 0, "elapsed_seconds": 0, "kcal_total": 0, "kcal_active": 0})
    assert row.moving_seconds == row.elapsed_seconds == row.kcal_total == row.kcal_active == 0
    estimate = crm_routes.DiaryTrainingSession.model_validate({"id": "synthetic-session-2", "type": "dance",
        "active_estimated": True, "kcal_active": 30, "basal_kcal_day": 1500})
    assert estimate.kcal_total is None and estimate.kcal_active == 30


def test_imported_day_legacy_completeness_defaults_and_note_limit():
    day = crm_routes.ImportedDiaryDay(date="2026-11-09")
    assert day.closed is day.food_complete is day.workouts_complete is day.note is None
    with pytest.raises(ValidationError):
        crm_routes.ImportedDiaryDay(date="2026-11-09", note="x" * 10001)


def _write_share(root, owner, token, html):
    root.mkdir(parents=True, exist_ok=True)
    target = crm_routes._diary_share_html(token, root)
    target.write_text(html, encoding="utf-8")
    target.with_suffix(".owner").write_text(str(owner), encoding="ascii")
    (root / f"{owner}.share").write_text(token, encoding="ascii")
    return target


def test_publish_migrates_legacy_token_without_modifying_sources(diary):
    client, _, uid, path = diary
    token = "L" * 43
    old = _write_share(path.parent, uid, token, "legacy snapshot")
    path.write_text("source bytes", encoding="utf-8")
    path.with_suffix(".public").touch()
    before = {p.name: p.read_bytes() for p in path.parent.iterdir() if p.is_file()}
    assert client.post("/client-diary-share", content="key=" + token).text == "legacy snapshot"
    login(client)
    endpoint = f"/admin/api/users/{uid}/diary/share"
    result = client.post(endpoint, json=share_payload())
    assert result.status_code == 200 and result.json() == {
        "url": "/client-diary-share#" + token, "requires_login": False}
    new = crm_routes._diary_share_html(token)
    assert new.parent != old.parent and new.is_file()
    assert not (new.parent / f"{uid}.public").exists()
    first_html = new.read_text(encoding="utf-8")
    updated = share_payload()
    updated["days"][0]["weight"] = 81
    assert client.post(endpoint, json=updated).json()["url"] == result.json()["url"]
    assert new.read_text(encoding="utf-8") != first_html
    assert client.post("/client-diary-share", content="key=" + token).content == new.read_bytes()
    assert {p.name: p.read_bytes() for p in path.parent.iterdir() if p.is_file()} == before
    path.with_suffix(".public").unlink()
    assert client.post("/client-diary-share", content="key=" + token).status_code == 401


def test_share_resolution_never_combines_roots_or_grants_public_flag(diary):
    client, _, uid, path = diary
    token = "R" * 43
    root = crm_routes.PRIVATE_DIARY_SHARE_DIR
    new = _write_share(root, uid, token, "new snapshot")
    # A flag in derivative storage cannot grant anonymous access.
    (root / f"{uid}.public").touch()
    assert client.post("/client-diary-share", content="key=" + token).status_code == 401
    # A legacy token pointer cannot complete an incomplete new snapshot.
    (root / f"{uid}.share").unlink()
    path.with_suffix(".share").write_text(token, encoding="ascii")
    assert client.post("/client-diary-share", content="key=" + token).status_code == 404
    # A legacy owner and token cannot complete an HTML file in the new root.
    old = crm_routes._diary_share_html(token, path.parent)
    old.with_suffix(".owner").write_text(str(uid), encoding="ascii")
    new.with_suffix(".owner").unlink()
    assert client.post("/client-diary-share", content="key=" + token).status_code == 404
    # A complete valid legacy snapshot survives a partial/invalid new candidate.
    old.write_text("valid legacy", encoding="utf-8")
    path.with_suffix(".public").touch()
    assert client.post("/client-diary-share", content="key=" + token).text == "valid legacy"
    # An owner mismatch within a set is denied, even with a public flag.
    old.with_suffix(".owner").write_text(str(uuid.uuid4()), encoding="ascii")
    assert client.post("/client-diary-share", content="key=" + token).status_code == 404


def test_migrated_share_revocation_cannot_resurrect_legacy_token(diary):
    client, _, uid, path = diary
    token = "V" * 43
    _write_share(path.parent, uid, token, "legacy snapshot")
    path.with_suffix(".public").touch()
    before = {p.name: p.read_bytes() for p in path.parent.iterdir() if p.is_file()}
    login(client)
    endpoint = f"/admin/api/users/{uid}/diary/share"
    assert client.post(endpoint, json=share_payload()).json()["url"].endswith("#" + token)
    root = crm_routes.PRIVATE_DIARY_SHARE_DIR
    (root / f"{uid}.share").unlink()
    assert client.post("/client-diary-share", content="key=" + token).status_code == 404
    assert crm_routes._client_diary_share_token(uid) is None
    result = client.post(endpoint, json=share_payload())
    assert result.status_code == 200
    new_token = result.json()["url"].split("#")[1]
    assert new_token != token
    assert client.post("/client-diary-share", content="key=" + token).status_code == 404
    assert client.post("/client-diary-share", content="key=" + new_token).status_code == 200
    assert {p.name: p.read_bytes() for p in path.parent.iterdir() if p.is_file()} == before


@pytest.mark.parametrize("fail_suffix", [".owner", ".html", ".share"])
def test_interrupted_first_share_is_backup_safe_and_retryable(diary, monkeypatch, tmp_path, fail_suffix):
    import io
    from app.client_diary_share_store import backup, restore

    _, _, uid, _ = diary
    root = crm_routes.PRIVATE_DIARY_SHARE_DIR
    replace = os.replace
    writes = []

    def fail_at_boundary(source, destination):
        writes.append(destination.suffix)
        if destination.suffix == fail_suffix:
            raise OSError("synthetic interrupted publication")
        replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(crm_routes.os, "replace", fail_at_boundary)
        with pytest.raises(OSError, match="synthetic interrupted"):
            crm_routes._publish_diary_share(uid, "first snapshot")
    expected = [".html", ".share", ".owner"]
    assert writes == expected[:expected.index(fail_suffix) + 1]
    assert crm_routes._client_diary_share_token(uid) is None
    assert not list(root.glob("*.tmp"))
    # Backup omits an unpublished prefix until its owner authority commits.
    archive = io.BytesIO()
    backup(root, archive)
    restored = tmp_path / "restored-share-store"
    archive.seek(0)
    restore(archive, restored)
    assert not [p for p in restored.iterdir() if p.name != ".share-store.lock"]
    token = crm_routes._publish_diary_share(uid, "retry snapshot")
    assert crm_routes._client_diary_share_token(uid) == token
    assert crm_routes._resolve_diary_share(token) == (uid, crm_routes._diary_share_html(token))
    assert crm_routes._diary_share_html(token).read_text(encoding="utf-8") == "retry snapshot"
    backup(root, io.BytesIO())


@pytest.mark.parametrize("fail_suffix", [".html", ".share", ".owner"])
def test_interrupted_legacy_migration_preserves_stable_link(diary, monkeypatch, fail_suffix):
    import io
    from app.client_diary_share_store import backup

    client, _, uid, path = diary
    token = "M" * 43
    _write_share(path.parent, uid, token, "legacy snapshot")
    path.with_suffix(".public").touch()
    before = {p.name: p.read_bytes() for p in path.parent.iterdir() if p.is_file()}
    replace = os.replace

    def fail_at_boundary(source, destination):
        if destination.suffix == fail_suffix:
            raise OSError("synthetic migration interruption")
        replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(crm_routes.os, "replace", fail_at_boundary)
        with pytest.raises(OSError, match="synthetic migration"):
            crm_routes._publish_diary_share(uid, "replacement snapshot")
    assert client.post("/client-diary-share", content="key=" + token).text == "legacy snapshot"
    assert crm_routes._client_diary_share_token(uid) == token
    backup(crm_routes.PRIVATE_DIARY_SHARE_DIR, io.BytesIO())
    assert crm_routes._publish_diary_share(uid, "retry snapshot") == token
    assert client.post("/client-diary-share", content="key=" + token).text == "retry snapshot"
    assert {p.name: p.read_bytes() for p in path.parent.iterdir() if p.is_file()} == before


def test_real_publish_holds_backup_lock_until_authority_commits(diary, monkeypatch):
    import io
    import tarfile
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from app.client_diary_share_store import backup

    client, _, uid, _ = diary
    login(client)
    entered = threading.Event()
    release = threading.Event()
    backup_started = threading.Event()
    backup_done = threading.Event()
    replace = os.replace
    root = crm_routes.PRIVATE_DIARY_SHARE_DIR

    def pause_html(source, destination):
        if destination.suffix == ".html":
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test release not received")
        replace(source, destination)

    def take_backup():
        output = io.BytesIO()
        backup_started.set()
        try:
            backup(root, output)
            return output.getvalue()
        finally:
            backup_done.set()

    monkeypatch.setattr(crm_routes.os, "replace", pause_html)
    with ThreadPoolExecutor(max_workers=2) as pool:
        publishing = pool.submit(client.post, f"/admin/api/users/{uid}/diary/share", json=share_payload())
        try:
            assert entered.wait(5), "real publisher did not reach HTML replace"
            archiving = pool.submit(take_backup)
            assert backup_started.wait(5)
            assert not backup_done.wait(.2), "backup bypassed the real publisher lock"
        finally:
            release.set()
        result = publishing.result(timeout=10)
        assert result.status_code == 200
        archive = archiving.result(timeout=10)
    token = result.json()["url"].split("#")[1]
    target = crm_routes._diary_share_html(token)
    with tarfile.open(fileobj=io.BytesIO(archive)) as saved:
        assert set(saved.getnames()) == {target.name, target.with_suffix(".owner").name, f"{uid}.share"}
        assert saved.extractfile(f"{uid}.share").read().decode("ascii") == token
