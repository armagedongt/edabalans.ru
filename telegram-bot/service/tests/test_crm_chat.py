from datetime import UTC, datetime, timedelta
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.crm_chat as chat_service
import app.main as bot
from app.database import Base, get_db, make_engine
from app.max import MaxClient
from app.models import BotInstance, Contact, CrmMessengerAccount, CrmUser, ManualMessage
from app.telegram import TelegramClient


ADMIN = ("owner@example.test", "qa-password")
BOARD = {"X-Client-Board-Request": "1"}


def fields(body):
    return {name: (None, value) for name, value in body.items()}


@pytest.fixture
def chat(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'chat.sqlite'}")
    Base.metadata.create_all(engine)
    for name, value in {
        "admin_username": ADMIN[0], "admin_password": ADMIN[1],
        "max_bot_token": "fixture-max", "telegram_test_bot_token": "fixture-telegram",
        "telegram_maintenance_mode": False,
    }.items():
        monkeypatch.setattr(bot.settings, name, value)
    with Session(engine) as db:
        user, other = CrmUser(), CrmUser()
        telegram = BotInstance(code="test", username="telegram", display_name="Telegram", token_env_name="FIXTURE")
        max_bot = BotInstance(code="max", username="max", display_name="MAX", token_env_name="FIXTURE")
        db.add_all([user, other, telegram, max_bot])
        db.flush()
        tg = Contact(user_id=user.id, bot_instance_id=telegram.id, telegram_user_id="123", chat_id="-999")
        mx = Contact(user_id=user.id, bot_instance_id=max_bot.id, telegram_user_id="456", chat_id="456")
        stranger = Contact(user_id=other.id, bot_instance_id=telegram.id, telegram_user_id="777", chat_id="777")
        db.add_all([
            tg, mx, stranger,
            CrmMessengerAccount(user_id=user.id, platform="telegram", platform_user_id="123"),
            CrmMessengerAccount(user_id=user.id, platform="max", platform_user_id="456"),
        ])
        db.flush()
        destination = f"/bot-api/users/{user.id}/chat"
        contacts = {"telegram": tg.id, "max": mx.id, "other": stranger.id}
        db.commit()

    def database():
        with Session(engine) as db:
            yield db

    monkeypatch.setitem(bot.app.dependency_overrides, get_db, database)
    try:
        yield TestClient(bot.app), engine, destination, contacts
    finally:
        engine.dispose()


def test_telegram_voice_and_edit_bind_the_selected_contact(chat, monkeypatch):
    api, _, path, contacts = chat
    calls = []

    def telegram_api(request):
        calls.append((request.url.path.rsplit("/", 1)[-1], request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 421}})

    monkeypatch.setattr(bot, "client", lambda: TelegramClient("fixture", transport=httpx.MockTransport(telegram_api)))
    assert api.get(path).status_code == 401
    assert api.post(path + "/telegram", auth=ADMIN, data={"contact_id": contacts["telegram"], "body": "Hello"}).status_code == 403
    assert api.post(path + "/telegram", auth=ADMIN, headers=BOARD, files=fields({
        "contact_id": contacts["other"], "body": "Hello",
    })).status_code == 409
    assert calls == []

    sent = api.post(path + "/telegram", auth=ADMIN, headers=BOARD, data={
        "contact_id": contacts["telegram"],
    }, files={"attachment": ("sample.m4a", b"\x00\x00\x00 ftypM4A fixture-audio", "audio/mp4")})
    assert sent.status_code == 200
    assert calls[0][0] == "sendVoice" and b'name="voice"' in calls[0][1]
    assert b'name="chat_id"\r\n\r\n123\r\n' in calls[0][1]
    message_id = sent.json()["id"]
    assert api.patch(path + "/max/" + message_id, auth=ADMIN, headers=BOARD, files=fields({
        "contact_id": contacts["max"], "body": "Подпись",
    })).status_code == 404
    assert api.patch(path + "/telegram/" + message_id, auth=ADMIN, headers=BOARD, files=fields({
        "contact_id": contacts["telegram"], "body": "Подпись",
    })).status_code == 200
    assert calls[-1][0] == "editMessageCaption"
    assert json.loads(calls[-1][1]) == {"chat_id": "123", "message_id": 421, "caption": "Подпись"}
    item, = api.get(path + "/telegram", auth=ADMIN).json()["messages"]
    assert (item["attachment"], item["body"], item["editable"], item["edit_until"]) == ("voice", "Подпись", True, None)
    assert item["edited_at"]


def test_max_edit_uses_provider_deadline_and_leaves_existing_attachments(chat, monkeypatch):
    api, engine, path, contacts = chat
    calls = []

    def max_api(request):
        calls.append(request)
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(bot, "max_client", lambda: MaxClient("fixture", transport=httpx.MockTransport(max_api)))
    now = datetime.now(UTC)
    with Session(engine) as db:
        recent = ManualMessage(contact_id=contacts["max"], direction="out", status="sent", crm_format="photo",
                               body_source="До правки", platform_message_id="recent", created_at=now - timedelta(days=6))
        old = ManualMessage(contact_id=contacts["max"], direction="out", status="sent", crm_format="text",
                            body_source="Старое", platform_message_id="old", created_at=now - timedelta(days=8))
        db.add_all([recent, old])
        db.flush()
        recent_id, old_id = recent.id, old.id
        db.commit()

    payload = {"contact_id": contacts["max"], "body": "Исправлено"}
    assert api.patch(path + "/max/" + old_id, auth=ADMIN, headers=BOARD, files=fields(payload)).status_code == 409
    assert not calls
    assert api.patch(path + "/max/" + recent_id, auth=ADMIN, headers=BOARD, files=fields(payload)).status_code == 200
    request, = calls
    assert request.method == "PUT"
    assert request.url.path == "/messages"
    assert request.url.params["message_id"] == "recent"
    assert b'"attachments"' not in request.content
    items = api.get(path + "/max", auth=ADMIN).json()["messages"]
    assert items[-1]["attachment"] == "photo"
    assert items[-1]["body"] == "Исправлено"
    deadline = datetime.fromisoformat(items[-1]["edit_until"].replace("Z", "+00:00"))
    assert deadline == now + timedelta(days=1)

def test_max_records_voice_as_audio_and_retries_only_attachment_processing(chat, monkeypatch):
    api, _, path, contacts = chat
    posted = []

    def max_api(request):
        if request.url.path == "/uploads":
            assert request.url.params["type"] == "audio"
            return httpx.Response(200, json={"url": "https://max-upload.example.test/audio", "token": "audio-fixture"})
        if request.url.host == "max-upload.example.test":
            return httpx.Response(200, json={})
        posted.append(request)
        if len(posted) == 1:
            return httpx.Response(400, json={"code": "attachment.not.ready"})
        return httpx.Response(200, json={"message": {"body": {"mid": "mx-voice"}}})

    monkeypatch.setattr(bot, "max_client", lambda: MaxClient("fixture", transport=httpx.MockTransport(max_api)))
    response = api.post(path + "/max", auth=ADMIN, headers=BOARD, data={
        "contact_id": contacts["max"],
    }, files={"attachment": ("sample.m4a", b"\x00\x00\x00 ftypM4A fixture-audio", "audio/mp4")})
    assert response.status_code == 200
    assert len(posted) == 2
    assert all(request.url.params["user_id"] == "456" and b'"type":"audio"' in request.content for request in posted)
    message, = api.get(path + "/max", auth=ADMIN).json()["messages"]
    assert message["attachment"] == "voice"
    assert message["edit_until"]

def test_chat_authorizes_before_opening_a_multipart_upload(chat, monkeypatch):
    api, _, path, contacts = chat

    def unexpected_parser(request):
        pytest.fail("Unauthorized request reached the upload parser")

    monkeypatch.setattr(bot, "parse_chat_payload", unexpected_parser)
    form = fields({"contact_id": contacts["telegram"], "body": "Hello"})
    assert api.post(path + "/telegram", files=form).status_code == 401
    assert api.post(path + "/telegram", auth=ADMIN, files=form).status_code == 403


def test_chat_enforces_upload_size(chat, monkeypatch):
    api, _, path, contacts = chat
    monkeypatch.setattr(chat_service, "CHAT_UPLOAD_REQUEST_LIMIT", 128)
    form = fields({"contact_id": contacts["telegram"], "body": "Hello"})
    response = api.post(path + "/telegram", auth=ADMIN, headers=BOARD, files=form)
    assert response.status_code == 413


@pytest.mark.parametrize(
    ("platform", "mime", "header", "telegram_method", "max_type"),
    [
        ("telegram", "image/png", b"\x89PNG\r\n\x1a\n", "sendPhoto", "image"),
        ("telegram", "video/mp4", b"\x00\x00\x00 ftyp", "sendVideo", "video"),
        ("max", "image/png", b"\x89PNG\r\n\x1a\n", "sendPhoto", "image"),
        ("max", "video/mp4", b"\x00\x00\x00 ftyp", "sendVideo", "video"),
    ],
)
def test_chat_sends_photo_and_video_as_media(chat, monkeypatch, platform, mime, header, telegram_method, max_type):
    api, _, path, contacts = chat
    delivered = []

    def provider(request):
        if request.url.path == "/uploads":
            assert request.url.params["type"] == max_type
            return httpx.Response(200, json={"url": "https://max-upload.example.test/media", "token": "fixture"})
        if request.url.host == "max-upload.example.test":
            return httpx.Response(200, json={})
        delivered.append(request)
        return httpx.Response(200, json={
            "ok": True, "result": {"message_id": 421}, "message": {"body": {"mid": "mx-media"}},
        })

    transport = httpx.MockTransport(provider)
    monkeypatch.setattr(bot, "max_client", lambda: MaxClient("fixture", transport=transport))
    monkeypatch.setattr(bot, "client", lambda: TelegramClient("fixture", transport=transport))
    response = api.post(path + "/" + platform, auth=ADMIN, headers=BOARD, data={
        "contact_id": contacts[platform], "body": "Подпись",
    }, files={"attachment": ("fixture", header + b"fixture-media", mime)})
    assert response.status_code == 200
    request, = delivered
    if platform == "telegram":
        assert request.url.path.endswith("/" + telegram_method)
        assert header in request.content
    else:
        attachments = json.loads(request.content)["attachments"]
        assert attachments == [{"type": max_type, "payload": {"token": "fixture"}}]
