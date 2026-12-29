import json
import os
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from app import vk_connection as vk
from app.auth import admin_session_token
from app.config import get_settings


@pytest.fixture
def client(monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "admin_username", vk.ACCOUNT_MANAGER_EMAIL)
    monkeypatch.setattr(settings, "admin_password", "test-admin")
    monkeypatch.setattr(settings, "vk_client_id", "123")
    monkeypatch.setattr(settings, "vk_scopes", "groups")
    monkeypatch.setattr(settings, "app_auth_secret", "test-secret")
    monkeypatch.setattr(vk.tempfile, "gettempdir", lambda: str(tmp_path))
    app = FastAPI()
    app.include_router(vk.router)
    return TestClient(app, base_url=vk.admin_site_origin(), follow_redirects=False)


def login(client, seconds=100):
    client.cookies.set(vk.ADMIN_COOKIE, admin_session_token(vk.ACCOUNT_MANAGER_EMAIL, int(time.time()) + seconds))


def test_owner_only(client, monkeypatch):
    for path in ("start", "callback"):
        assert client.get("/admin/vk/" + path).status_code == 403
    login(client)
    assert client.get("/admin/vk/start?app=123", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    for excluded in ("phone", "market", "pages", "email", "messages"):
        monkeypatch.setattr(get_settings(), "vk_scopes", f"groups {excluded}")
        assert client.get("/admin/vk/start").status_code == 400
    monkeypatch.setattr(get_settings(), "vk_client_id", "")
    assert client.get("/admin/vk/start").status_code == 503
    assert client.get("/admin/vk/callback").status_code == 400


def test_access_callback(client, monkeypatch, tmp_path):
    login(client)
    original = client.cookies.get(vk.ADMIN_COOKIE)
    scopes = "wall groups photos friends stories docs video status notifications stats notes"
    monkeypatch.setattr(get_settings(), "vk_scopes", scopes)
    start = client.get("/admin/vk/start")
    assert start.status_code == 307
    url = urlsplit(start.headers["location"])
    args = parse_qs(url.query)
    assert url.hostname == "id.vk.ru"
    assert args["redirect_uri"] == [vk.admin_site_origin() + "/admin/vk/callback"]
    assert args["redirect_uri"][0].isascii()
    assert args["scope"] == [scopes]
    assert "code_verifier" not in args and args["code_challenge_method"] == ["S256"]
    params = {"state": args["state"][0], "code": "test-code", "device_id": "test-device"}
    assert client.get("/admin/vk/callback", params=dict(params, state="wrong")).status_code == 400
    login(client, 200)
    assert client.get("/admin/vk/callback", params=params).status_code == 400
    client.cookies.set(vk.ADMIN_COOKIE, original)

    def exchange(data):
        assert data["client_id"] == "123" and data["code"] == "test-code"
        assert data["redirect_uri"] == args["redirect_uri"][0]
        return {"user_id": 42, "access_token": "private-token", "state": data["state"]}

    monkeypatch.setattr(vk, "exchange", exchange)
    response = client.get("/admin/vk/callback", params=params)
    assert response.status_code == 200 and "private-token" not in response.text
    assert client.get("/admin/vk/callback", params=params).status_code == 400
    stored = (tmp_path / "edabalans-vk-pending" / "pending").read_bytes()
    assert b"private-token" not in stored
    details = json.loads(vk.cipher().decrypt(stored))
    assert details["response"]["user_id"] == 42
    assert details["device_id"] == "test-device"
    assert b"test-device" not in stored


def test_cross_site_return_requires_original_owner_session(client, monkeypatch, tmp_path):
    login(client)
    original = client.cookies.get(vk.ADMIN_COOKIE)
    start = client.get("/admin/vk/start")
    args = parse_qs(urlsplit(start.headers["location"]).query)
    params = {"state": args["state"][0], "code": "test-code", "device_id": "test-device"}
    calls = []

    def exchange(data):
        calls.append(data)
        return {"user_id": 42, "access_token": "private-token", "state": data["state"]}

    monkeypatch.setattr(vk, "exchange", exchange)
    client.cookies.delete(vk.ADMIN_COOKIE)
    assert client.get("/admin/vk/callback", params=dict(params, state="wrong")).status_code == 400
    page = client.get("/admin/vk/callback", params=params)
    assert page.status_code == 200 and "/admin/vk/finish" in page.text
    assert "test-code" not in page.text and "test-device" not in page.text
    assert client.get("/admin/vk/finish").status_code == 403
    login(client, 200)
    assert client.get("/admin/vk/finish").status_code == 400
    assert not calls
    client.cookies.set(vk.ADMIN_COOKIE, original)
    client.cookies.delete(vk.ADMIN_COOKIE)
    assert client.get("/admin/vk/callback", params=params).status_code == 200
    client.cookies.set(vk.ADMIN_COOKIE, original)
    assert client.get("/admin/vk/finish").status_code == 200
    assert len(calls) == 1 and calls[0]["code"] == "test-code"
    assert client.get("/admin/vk/finish").status_code == 400
    assert len(calls) == 1
