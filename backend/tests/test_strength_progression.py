from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from sqlalchemy import select

from app.models import StrengthState
from app.strength_progression import recommend
from test_strength_set_roles import setup_history
from test_strength_delivery import api  # noqa: F401


def test_server_policy_matches_reference_cases():
    if not shutil.which("node"):
        pytest.skip("Node is needed to run the historical JS reference")
    script = """
        import {createCases} from './fixtures/strength-progression-cases.mjs';
        import {recommend} from './fixtures/strength-progression-model.mjs';
        const cases=createCases(), extra=[];
        for(const c of cases) for(const rpe of [null,5,6,7,8,9,10]){
          const v=structuredClone(c);
          for(const row of v.history.at(-1)?.sets||[]) if(row.role==='work') row.rpe=rpe;
          extra.push(v);
        }
        console.log(JSON.stringify([...cases,...extra].map(c=>[c,recommend(c)])));
    """
    pairs = json.loads(subprocess.check_output(
        ["node", "--input-type=module", "-e", script], cwd=Path(__file__).parent
    ))
    assert len(pairs) == 160
    for data, expected in pairs:
        actual = recommend(data)
        for key in ("code", "changed", "next", "reasons"):
            assert actual[key] == expected[key], (data["id"], key)


def test_progression_uses_server_history_and_does_not_save_a_preview():
    client, factory, uid, session = setup_history()
    with factory() as db:
        state = db.scalar(select(StrengthState))
        days = deepcopy(state.workouts)
        days[0]["exercises"][0]["exercise_id"] = "bench-press"
        days[0]["exercises"][0]["sets"][0]["role"] = "warmup"
        target = deepcopy(days[0])
        target.update(session_id="target", session_number=2, date="2026-10-25")
        for row in target["exercises"][0]["sets"]:
            row.update(plan_weight="", plan_reps="", fact_weight=999, fact_reps=30, rpe=10)
        state.workouts = days + [target]
        db.commit()
        before = deepcopy(state.workouts)
    body = dict(action="calculateProgression", mode="manual", target_user_id=uid, session_id="target",
                exercise_id="bench-press", version=1, history=[{"weight": 999}])
    response = client.post("/api/apps/strength", json=body)
    assert response.status_code == 200, response.text
    plan = response.json()["plans"]["bench-press"]
    assert plan["application"]["rows"][1]["w"] == 60
    assert plan["application"]["rows"][1]["r"] == 8
    assert plan["request"]["sourceIds"] == [{"number": 1, "date": "2026-10-20"}]
    assert "formulas" not in plan["result"]
    assert client.post("/api/apps/strength", json={**body, "version": 0}).status_code == 409
    guided = client.post("/api/apps/strength", json={**body, "mode": "guided", "date": "2026-10-23",
                                                    "exercises": [{"id": "bench-press", "roles": ["warmup", "work"]}]})
    assert guided.json()["plans"]["bench-press"]["application"]["rows"][1]["r"] == 8
    changed = client.post("/api/apps/strength", json={**body, "mode": "guided", "date": "2026-10-23",
        "exercises": [{"id": "bench-press", "roles": ["work", "warmup", "work"]}]})
    rows = changed.json()["plans"]["bench-press"]["application"]["rows"]
    assert len(rows) == 3 and rows[1]["role"] == "warmup" and rows[2] is None
    with factory() as db:
        state = db.scalar(select(StrengthState))
        assert state.workouts == before and state.version == 1


def test_manual_progression_requires_coach(api, monkeypatch):
    from app import app_routes
    from app.account_auth_routes import COOKIE_NAME
    client, _, _, other, *_ = api
    client.cookies.set(COOKIE_NAME, "synthetic-session")
    monkeypatch.setattr(app_routes, "require_user_resource", lambda db, user, code: user)
    body = dict(action="calculateProgression", mode="manual", version=4)
    assert client.post("/api/apps/strength", json=body).status_code == 403
    assert client.post("/api/apps/strength", json={**body, "target_user_id": other}).status_code == 401
