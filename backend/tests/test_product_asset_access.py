from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.account_auth_routes import COOKIE_NAME, ACCOUNT_VIEW_HEADER
from app.models import AccountSession, UserAccess
from test_strength_delivery import api  # noqa: F401


STRENGTH_PATHS = (
    "/apps/strength.html", "/assets/strength-journal.css",
    "/assets/strength-journal-model.js", "/assets/strength-template-board.js",
    "/assets/strength-energy.js", "/apps/strength-energy-guide.html",
    "/assets/strength-energy-guide.js", "/assets/strength-tutorial/index.html",
    "/assets/metabolism-basal.js",
)
OTHER_PATHS = (
    "/apps/dqs.html", "/apps/dqs-scoring.js", "/apps/dqs-category-rules.js",
    "/apps/dqs-tutorial/top.png", "/apps/metabolism.html", "/apps/metabolism-visual-v2.html",
    "/apps/recipes.html", "/apps/recipes-course.html", "/apps/calories-course.html",
    "/apps/masterclass-course.html", "/apps/onboarding-questionnaire.html",
    "/apps/closing-review.html",
)


def test_anonymous_cannot_download_products(api):
    client, *_ = api
    for path in STRENGTH_PATHS + OTHER_PATHS:
        response = client.get(path, headers={"Range": "bytes=0-10"})
        assert response.status_code == 401, path
        assert "no-store" in response.headers["cache-control"]
        assert "Access-Control-Allow-Origin" not in response.headers
    for path in ("/lk", "/training", "/apps/account.html", "/assets/site-typography.css"):
        assert client.get(path).status_code == 200


def test_purchase_access_is_scoped_and_rechecked(api, monkeypatch):
    client, factory, uid, other_id, *_ = api
    from app import app_routes
    real_check = app_routes.require_user_resource
    monkeypatch.setattr(app_routes, "require_user_resource",
                        lambda db, user, code: real_check(db, user, code, require_legal_acceptance=False))
    client.cookies.set(COOKIE_NAME, "synthetic-session")
    for path in STRENGTH_PATHS:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text[:120])
        assert response.headers["cache-control"] == "private, no-store"
        assert "Access-Control-Allow-Origin" not in response.headers
    for path in ("/apps/dqs.html", "/apps/metabolism.html",
                 "/apps/dqs-scoring.js", "/apps/recipes.html"):
        assert client.get(path).status_code == 403, path
    assert client.get("/apps/strength.html", headers={ACCOUNT_VIEW_HEADER: other_id}).status_code == 403
    with factory() as db:
        db.delete(db.scalar(select(UserAccess)))
        db.commit()
    assert client.get("/assets/strength-energy.js").status_code == 403
    with factory() as db:
        db.scalar(select(AccountSession)).expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    assert client.get("/apps/strength.html").status_code == 401


def test_masterclass_can_render_category_tables_before_dqs_opens(api, monkeypatch):
    client, *_ = api
    client.cookies.set(COOKIE_NAME, "synthetic-session")
    monkeypatch.setattr("app.masterclass_routes.resolve_masterclass_user", lambda *args: True)
    assert client.get("/apps/dqs-category-rules.js").status_code == 200
    assert client.get("/apps/dqs.html").status_code == 403
    assert client.get("/apps/dqs-scoring.js").status_code == 403
