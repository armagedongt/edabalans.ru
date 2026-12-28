import json
import os
import time

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from app import instagram_direct
from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, ACCOUNT_VIEW_HEADER
from app.auth import ADMIN_COOKIE, admin_session_token
from app.config import get_settings
from app.main import app
from app.site_links import admin_site_origin
from scripts.prepare_instagram_direct import build, digest

URL = "/admin/instagram-direct/"


@pytest.fixture
def direct(tmp_path, monkeypatch):
    source = tmp_path / "1000"
    chat = source / digest("chat")
    chat.mkdir(parents=True)
    (chat / "index.json").write_text(json.dumps({"chat": {"id": "chat"}, "listed": 4}))
    owner = {"id": "1000", "username": "demo_owner"}
    peer = {"id": "2000", "name": "Анна", "username": "demo_anna"}
    for i, attachment in enumerate([
        {"image_data": {"url": "https://example.invalid/photo"}},
        {"video_data": {"url": "https://example.invalid/video"}},
        {"generic_template": {"title": "План", "cta": {"url": "https://example.invalid"}}},
        None,
    ]):
        row = {"id": str(i), "created_time": f"2026-12-25T1{i}:15:00+0000",
               "from": peer, "to": {"data": [owner]}, "message": ""}
        if i == 0:
            row.update({"from": owner, "to": {"data": [peer]}, "message": "Посмотрите фото"})
        if attachment:
            row["attachments"] = {"data": [attachment]}
        path = chat / (digest(str(i)) + ".json")
        path.write_text(json.dumps(row))
        if i < 2:
            path.with_suffix(".0.media").write_bytes(
                b"\xff\xd8\xffabc" if i == 0 else b"\x00\x00\x00\x18ftypisom1234"
            )
    target = tmp_path / "snapshot"
    target.mkdir()
    chats = build(source, target)
    (target / "chats.json").write_text(json.dumps(chats))
    monkeypatch.setattr(instagram_direct, "ROOT", target)
    settings = get_settings()
    monkeypatch.setattr(settings, "admin_username", ACCOUNT_MANAGER_EMAIL)
    monkeypatch.setattr(settings, "admin_password", "test-only")
    client = TestClient(app, base_url=admin_site_origin())
    return client, chats[0]["messages"]


def test_private_archive(direct):
    client, messages = direct
    photo, video = [message["images"][0]["key"] for message in messages[:2]]
    for path in ["messages", "viewer.js", "media/" + photo, "media/" + video]:
        denied = client.get(URL + path)
        assert denied.status_code == 403
        assert "no-store" in denied.headers["cache-control"]
    assert client.get(URL, follow_redirects=False).status_code == 303
    client.cookies.set(ADMIN_COOKIE, admin_session_token(ACCOUNT_MANAGER_EMAIL, int(time.time()) + 60))
    page = client.get(URL)
    assert page.status_code == 200 and "Instagram Direct" in page.text
    assert "no-store" in page.headers["cache-control"]
    assert client.get(URL + "viewer.js").status_code == 200
    reply = client.get(URL + "messages")
    assert reply.status_code == 200 and "example.invalid" not in reply.text
    assert reply.json()[0]["name"] == "Анна"
    assert reply.json()[0]["messages"][0]["out"] is True
    assert reply.json()[0]["messages"][0]["text"] == "Посмотрите фото"
    assert reply.json()[0]["messages"][1]["out"] is False
    assert "cta" not in reply.text and ".media" not in reply.text
    assert messages[0]["time"].endswith("13:15:00+03:00")
    assert messages[2]["text"] == "План"
    assert messages[3]["text"] == "Содержимое недоступно"
    assert client.get(URL + "media/" + photo).headers["content-type"] == "image/jpeg"
    part = client.get(URL + "media/" + video, headers={"Range": "bytes=4-7"})
    assert part.status_code == 206 and part.content == b"ftyp"
    assert "no-store" in part.headers["cache-control"]
    assert client.get(URL + "media/chats.json").status_code == 404
    assert client.get(URL + "media/" + "a" * 64).status_code == 404
    assert client.get(URL + "messages", headers={ACCOUNT_VIEW_HEADER: "client"}).status_code == 403
    assert client.get(URL + "messages", headers={"Host": "example.invalid"}).status_code == 403
    assert client.get(URL + "media/" + photo, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post(URL + "messages").status_code == 405


def test_other_admin_and_expired_session(direct, monkeypatch):
    client, messages = direct
    for username, expiry in [("other@example.invalid", 60), (ACCOUNT_MANAGER_EMAIL, -60)]:
        monkeypatch.setattr(get_settings(), "admin_username", username)
        client.cookies.set(ADMIN_COOKIE, admin_session_token(username, int(time.time()) + expiry))
        for path in ["messages", "media/" + messages[0]["images"][0]["key"]]:
            assert client.get(URL + path).status_code == 403
