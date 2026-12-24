import os
import pytest
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.intensive_web_access import (  # noqa: E402
    checkout_source_context_row,
    issue_access_token,
)
from app.main import app  # noqa: E402
from app.models import AttributionEvent, User  # noqa: E402
from app.blog_reader_context import COOKIE  # noqa: E402
from app.blog_routes import router as blog_router  # noqa: E402


def make_client() -> tuple[TestClient, sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_auth_secret="test-secret",
        personal_masterclass_target_url=(
            "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"
            "?campaign=masterclass#pricing"
        ),
        telegram_channel_post_base_url="https://t.me/Fitness_Talks",
    )
    return TestClient(app), factory


def issue(factory: sessionmaker[Session], platform: str) -> str:
    with factory() as db:
        user = User(data_origin="native", first_seen_at=datetime.now(timezone.utc))
        db.add(user)
        db.flush()
        token, _ = issue_access_token(db, user.id, platform)
        db.commit()
        return token


def test_direct_homepage_binds_checkout_and_reader_without_redirect():
    client, factory = make_client()
    token = issue(factory, "max")
    response = client.get(f"/?i={token}&entry=bot&from=tg&utm_content=W1", follow_redirects=False)
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    assert COOKIE in response.cookies
    context = response.text.split('window.EdabalansCheckoutSourceContext="')[1].split('"')[0]
    with factory() as db:
        row = checkout_source_context_row(db, "test-secret", context)
        event = db.scalar(select(AttributionEvent))
        assert event.user_id == row.user_id
        assert event.source_raw == "max"
        assert event.utm_content == "W1"
    assert client.get("/?i=bad&entry=bot").status_code == 200


def test_personal_masterclass_link_records_trusted_platform() -> None:
    client, factory = make_client()
    token = issue(factory, "max")

    response = client.get(
        f"/m/{token}?utm_source=message&from=telegram",
        follow_redirects=False,
    )

    assert response.status_code == 307
    target = urlsplit(response.headers["location"])
    assert target.scheme == "https"
    assert target.netloc == "xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"
    assert target.path == ""
    assert target.fragment == "pricing"
    target_query = parse_qs(target.query)
    assert target_query["campaign"] == ["masterclass"]
    assert target_query["source_context"] != [token]
    with factory() as db:
        source_row = checkout_source_context_row(
            db, "test-secret", target_query["source_context"][0]
        )
        assert source_row is not None
    assert response.headers["cache-control"] == "no-store"
    with factory() as db:
        event = db.scalar(select(AttributionEvent))
        assert event is not None
        assert event.event_type == "personal_masterclass_link_open"
        assert event.source_raw == "max"
        assert event.utm_source == "message"
        assert event.landing_url == "masterclass_site"
    app.dependency_overrides.clear()


def test_personal_channel_post_link_is_telegram_only() -> None:
    client, factory = make_client()
    telegram_token = issue(factory, "telegram")
    max_token = issue(factory, "max")

    response = client.get(f"/p/260/{telegram_token}", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "https://t.me/Fitness_Talks/260"
    assert client.get(f"/p/260/{max_token}", follow_redirects=False).status_code == 404
    assert client.get("/p/260/not-a-token", follow_redirects=False).status_code == 404
    app.dependency_overrides.clear()


@pytest.mark.parametrize('route', ['/m/{token}', '/p/260/{token}'])
def test_personal_redirect_recognizes_reader_on_shared_blog_domain(route, monkeypatch):
    from fastapi import FastAPI
    from app.personal_tracking_routes import router as tracking_router

    client, factory = make_client()
    token = issue(factory, 'telegram')
    settings = app.dependency_overrides[get_settings]()
    fixture = FastAPI()
    fixture.include_router(tracking_router)
    fixture.include_router(blog_router)
    fixture.dependency_overrides = app.dependency_overrides.copy()
    monkeypatch.setattr('app.blog_routes.get_settings', lambda: settings)
    root = 'xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai'
    try:
        with TestClient(fixture, base_url=f'https://go.{root}') as browser:
            response = browser.get(route.format(token=token), follow_redirects=False)
            assert response.status_code == 307
            cookie = response.headers['set-cookie']
            assert f'Domain={root}' in cookie
            assert all(flag in cookie for flag in ('HttpOnly', 'Secure', 'SameSite=lax'))
            expected = {COOKIE, "edabalans_visitor"} if route == "/m/{token}" else {COOKIE}
            assert {c.name for c in browser.cookies.jar} == expected
            context = browser.get(f'https://blog.{root}/blog/reader/context').json()
            assert context['recognized'] is True
            assert context['show_subscription'] is True
            assert browser.get('https://edabalans.ru/blog/reader/context').json()['recognized'] is False
            with factory() as db:
                assert len(db.scalars(select(AttributionEvent)).all()) == 1
    finally:
        app.dependency_overrides.clear()


def test_unknown_personal_link_does_not_issue_reader_cookie():
    client, _ = make_client()
    try:
        response = client.get('/m/not-a-personal-link', follow_redirects=False)
        assert response.status_code == 404
        assert 'set-cookie' not in response.headers
    finally:
        app.dependency_overrides.clear()
