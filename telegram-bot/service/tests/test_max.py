import json
import hashlib
import re
import ssl
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient
from admin_test_client import authenticated_admin_client
import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from urllib.parse import parse_qs, urlparse

import app.main as main_module
from app.database import Base, get_db, make_engine
from app.main import app
from app.generated_intensive_content import APPROVED_INTENSIVE_CONTENT
from app.max import (
    DEFAULT_MAX_CHANNEL_URL,
    DEFAULT_MAX_CONTACT_URL,
    MAX_CA_BUNDLE,
    MaxClient,
    _existing_password_hint,
    start_max_one_shot_chain,
)
from app.models import (
    AccountCredential,
    AccountOnboarding,
    ContentItem,
    CrmAttributionEvent,
    CrmMessengerAccount,
    CrmTag,
    CrmUser,
    CrmUserTag,
    Contact,
    MessengerLinkToken,
    ManualMessage,
    MasterclassNotification,
    TrackingEvent,
    UpdateReceipt,
    SequenceRun,
    UserVariable,
)
from app.seed import seed_defaults


class FakeMax:
    def __init__(self):
        self.sent = []
        self.callback_answers = []

    def send_html(self, user_id, text, **kwargs):
        self.sent.append((user_id, text, kwargs))
        return "1"

    def send_content(self, user_id, content, configuration):
        self.sent.append((user_id, content.body_source or "", configuration))
        return str(len(self.sent))

    def subscription_status(self, _user_id):
        return None

    def answer_callback(self, callback_id, **kwargs):
        self.callback_answers.append((callback_id, kwargs))


def test_max_ca_bundle_loads_without_changing_system_trust():
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=str(MAX_CA_BUNDLE))
    assert MAX_CA_BUNDLE.is_file()


def test_max_client_sends_link_button():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"message": {"body": {"mid": "max-message-1"}}})

    message_id = MaxClient("max-secret", httpx.MockTransport(handler)).send_html(
        "901",
        "<b>Интенсив</b>",
        button_text="Открыть первый день",
        button_url="https://app.edabalans.ru/intensive/start?i=Etoken",
    )

    request = captured["request"]
    assert message_id == "max-message-1"
    assert request.headers["Authorization"] == "max-secret"
    assert request.url.params["user_id"] == "901"
    payload = json.loads(request.content)
    assert payload["attachments"] == [{
        "type": "inline_keyboard",
        "payload": {"buttons": [[{
            "type": "link",
            "text": "Открыть первый день",
            "url": "https://app.edabalans.ru/intensive/start?i=Etoken",
        }]]},
    }]


def test_max_client_sends_callback_button_and_can_remove_it():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/answers":
            return httpx.Response(200, json={"success": True})
        return httpx.Response(200, json={"message": {"body": {"mid": "max-callback-1"}}})

    client = MaxClient("max-secret", httpx.MockTransport(handler))
    message_id = client.send_html(
        "901",
        "<b>Тест</b>",
        button_text="Читать дальше",
        callback_data="mx1:0123456789abcdefabcd:0",
    )
    client.answer_callback(
        "callback-1",
        replacement_text="<b>Тест</b>",
    )

    assert message_id == "max-callback-1"
    sent = json.loads(requests[0].content)
    assert sent["attachments"] == [{
        "type": "inline_keyboard",
        "payload": {"buttons": [[{
            "type": "callback",
            "text": "Читать дальше",
            "payload": "mx1:0123456789abcdefabcd:0",
        }]]},
    }]
    answered = json.loads(requests[1].content)
    assert requests[1].url.params["callback_id"] == "callback-1"
    assert answered["message"]["attachments"] == []
    assert answered["message"]["text"] == "<b>Тест</b>"


def test_max_client_can_reply_edit_and_delete_a_practice_message():
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"message": {"body": {"mid": "max-practice-1"}}})
        return httpx.Response(200, json={})

    client = MaxClient("max-secret", httpx.MockTransport(handler))
    assert client.send_chat_html("700", "<b>Из Telegram · Вика</b>\nТекст", reply_to_message_id="max-parent") == "max-practice-1"
    client.edit_chat_html("max-practice-1", "<b>Из Telegram · Вика</b>\nИсправлено")
    client.delete_message("max-practice-1")

    sent = json.loads(requests[0].content)
    assert requests[0].url.params["chat_id"] == "700"
    assert sent["link"] == {"type": "reply", "mid": "max-parent"}
    assert requests[1].method == "PUT"
    assert requests[1].url.path == "/messages/max-practice-1"
    assert requests[2].method == "DELETE"
    assert requests[2].url.path == "/messages/max-practice-1"


def test_max_client_registers_webhook_subscription_with_secret_header_contract():
    captured = {}

    def handler(request):
        captured["request"] = request
        return httpx.Response(200, json={"success": True})

    MaxClient("max-secret", httpx.MockTransport(handler)).set_webhook_subscription(
        "https://edabalans.ru/api/messaging/cross-messenger/max/webhook",
        "relay-secret",
        ["message_created", "message_edited", "message_removed"],
    )

    request = captured["request"]
    assert request.method == "POST"
    assert request.url.path == "/subscriptions"
    assert request.headers["Authorization"] == "max-secret"
    assert json.loads(request.content) == {
        "url": "https://edabalans.ru/api/messaging/cross-messenger/max/webhook",
        "secret": "relay-secret",
        "update_types": ["message_created", "message_edited", "message_removed"],
    }


def test_max_blog_preview_and_navigation():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"body": {"mid": "1"}}})

    client = MaxClient("max-secret", httpx.MockTransport(handler))
    content = SimpleNamespace(body_source='<a href="https://похудение-это-есть.рф/blog/12-prostyh-izmeneniy">Статья</a>')
    for config in ({}, {"post_code": "W1"}, {"link_preview": False}):
        client.send_content("901", content, config)
    assert [payload["disable_link_preview"] for payload in sent] == [False, True, True]


def test_max_client_sends_sequence_photo_and_link_button():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"message": {"body": {"mid": "max-sequence-1"}}})

    content = SimpleNamespace(
        body_source="<b>Напоминание</b>",
        media_kind="photo",
        media_path="https://cdn.example.test/reminder.jpg",
    )
    message_id = MaxClient("max-secret", httpx.MockTransport(handler)).send_content(
        "901",
        content,
        {"buttons": [{"text": "Открыть часть #1", "url": "https://example.test/i/Ecode"}]},
    )

    assert message_id == "max-sequence-1"
    payload = json.loads(captured["request"].content)
    assert payload["text"] == "<b>Напоминание</b>"
    assert payload["attachments"][0] == {
        "type": "image",
        "payload": {"url": "https://cdn.example.test/reminder.jpg"},
    }
    assert payload["attachments"][1]["type"] == "inline_keyboard"


def test_long_photo_post_is_sent_in_order_and_retry_reuses_photo():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"body": {"mid": str(len(sent))}}})

    content = SimpleNamespace(body_source="Т" * 1500, media_kind="photo",
                              media_path="https://cdn.example.test/photo.jpg")
    client = MaxClient("max-secret", httpx.MockTransport(handler))
    config = {"media_separate": True}
    assert client.send_content("901", content, config) == "2"
    assert sent[0]["text"] == "" and sent[0]["attachments"][0]["type"] == "image"
    assert sent[1]["text"] == content.body_source and "attachments" not in sent[1]
    client.send_content("901", content, config)
    assert len(sent) == 3 and "attachments" not in sent[2]


def test_max_client_rewrites_shared_telegram_references_to_max():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"message": {"body": {"mid": "max-localized-1"}}})

    content = SimpleNamespace(
        body_source=(
            'Основной тг-канал <a href="https://t.me/Fitness_Talks/260">'
            '«Похудение — это есть!»</a>\n'
            'По любым вопросам @FitnessSergey\n'
            '<a href="https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw">'
            'Запасной канал в MAX</a>'
        ),
        media_kind=None,
        media_path=None,
    )
    MaxClient(
        "max-secret",
        httpx.MockTransport(handler),
        bot_username="id230409966750_bot",
    ).send_content(
        "901",
        content,
        {"buttons": [{
            "text": "Посмотреть разбор завтраков",
            "url": "https://t.me/Fitness_Talks/734",
        }]},
    )

    payload = json.loads(captured["request"].content)
    assert "t.me/" not in payload["text"]
    assert "telegram.me/" not in payload["text"]
    assert "@FitnessSergey" not in payload["text"]
    assert DEFAULT_MAX_CHANNEL_URL in payload["text"]
    assert DEFAULT_MAX_CONTACT_URL in payload["text"]
    assert payload["attachments"][0]["payload"]["buttons"][0][0]["url"] == DEFAULT_MAX_CHANNEL_URL


def test_first_days_assignment_links_and_channel_membership():
    def handler(request):
        assert request.url.params["user_ids"] == "901"
        return httpx.Response(200, json={"members": [{"user_id": 901}]})

    client = MaxClient("test", httpx.MockTransport(handler), bot_username="test_bot")
    assert client.channel_membership("901") is True
    for post, route in [(260, "izlist"), (310, "iz1"), (392, "iz2"), (701, "iz3"), (732, "iz4"), (465, "iz5")]:
        url = f"https://t.me/Fitness_Talks/{post}"
        assert client._platform_url(url, assignments=True) == f"https://max.ru/test_bot?start={route}"
        assert client._platform_url(url) == DEFAULT_MAX_CHANNEL_URL
    video = "https://t.me/Fitness_Talks/734"
    assert client._platform_url(video, assignments=True) == video
    steps = "https://t.me/Fitness_Talks/263"
    assert client._platform_url(steps, assignments=True) == steps


def test_max_w9_photo_before_text(tmp_path, monkeypatch):
    import hashlib
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "media_root", str(tmp_path))
    file_id = "approved"
    image = tmp_path / f"first-days-{hashlib.sha256(file_id.encode()).hexdigest()}.jpg"
    image.write_bytes(b"photo")
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"body": {"mid": str(len(sent))}}})

    client = MaxClient("test", httpx.MockTransport(handler))
    monkeypatch.setattr(client, "upload_local_media", lambda kind, path: {"token": path.name})
    content = SimpleNamespace(body_source="Т" * 1500, media_kind="photo", media_path=None, telegram_file_id=file_id)
    config = {"post_code": "W9", "media_separate": True}
    client.send_content("901", content, config)
    assert sent[0]["attachments"][0]["payload"]["token"] == image.name
    assert sent[1]["text"] == content.body_source and not sent[1].get("attachments")
    assert config["media_message_id"] == "1"


def test_every_approved_intensive_message_is_safe_after_max_localization():
    client = MaxClient("max-secret", bot_username="id230409966750_bot")

    for code, body in APPROVED_INTENSIVE_CONTENT.items():
        localized = client._platform_text(body)
        assert "t.me/" not in localized, code
        assert "telegram.me/" not in localized, code
        assert "@FitnessSergey" not in localized, code


def test_max_client_opens_configured_mini_app_with_payload():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"message": {"body": {"mid": "max-app-1"}}})

    content = SimpleNamespace(
        body_source="<b>Мои приложения</b>",
        media_kind=None,
        media_path=None,
    )
    MaxClient(
        "max-secret",
        httpx.MockTransport(handler),
        bot_username="id230409966750_bot",
    ).send_content(
        "901",
        content,
        {"buttons": [{
            "text": "Оценка качества питания",
            "web_app": {"url": "https://edabalans.ru/dqs"},
            "max_app_payload": "dqs",
        }]},
    )

    payload = json.loads(captured["request"].content)
    assert payload["attachments"] == [{
        "type": "inline_keyboard",
        "payload": {"buttons": [[{
            "type": "open_app",
            "text": "Оценка качества питания",
            "web_app": "https://max.ru/id230409966750_bot",
            "payload": "dqs",
        }]]},
    }]


def test_max_client_uploads_remote_image_when_max_cannot_fetch_it():
    requests = []
    message_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal message_attempts
        requests.append(request)
        if request.url.host == "cdn.example.test":
            return httpx.Response(200, content=b"image")
        if request.url.path == "/uploads":
            return httpx.Response(200, json={"url": "https://upload.example.test/image"})
        if request.url.host == "upload.example.test":
            return httpx.Response(200, json={"token": "image-token"})
        message_attempts += 1
        if message_attempts == 1:
            return httpx.Response(400, json={
                "code": "proto.payload",
                "message": "Failed to upload image.",
            })
        return httpx.Response(200, json={"message": {"body": {"mid": "max-image-1"}}})

    content = SimpleNamespace(
        body_source="",
        media_kind="photo",
        media_path="https://cdn.example.test/reminder.jpg",
    )
    message_id = MaxClient("max-secret", httpx.MockTransport(handler)).send_content(
        "901", content, {},
    )

    assert message_id == "max-image-1"
    message_requests = [request for request in requests if request.url.path == "/messages"]
    assert len(message_requests) == 2
    payload = json.loads(message_requests[-1].content)
    assert payload["attachments"] == [{
        "type": "image",
        "payload": {"token": "image-token"},
    }]


def test_max_upload_uses_video_token_returned_before_file_upload(tmp_path):
    video = tmp_path / "intro.mp4"
    video.write_bytes(b"video")
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/uploads":
            return httpx.Response(200, json={
                "url": "https://upload.example.test/video",
                "token": "video-token",
            })
        if request.url.host == "upload.example.test":
            return httpx.Response(200, json={"retval": 1})
        return httpx.Response(200, json={"message": {"body": {"mid": "max-video-1"}}})

    content = SimpleNamespace(
        body_source="",
        media_kind="video_note",
        media_path=str(video),
    )
    message_id = MaxClient("max-secret", httpx.MockTransport(handler)).send_content(
        "901", content, {},
    )

    assert message_id == "max-video-1"
    payload = json.loads(requests[-1].content)
    assert payload["attachments"] == [{
        "type": "video",
        "payload": {"retval": 1, "token": "video-token"},
    }]


def test_max_upload_extracts_image_token_from_photos_response(tmp_path):
    image = tmp_path / "reminder.jpg"
    image.write_bytes(b"image")
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/uploads":
            return httpx.Response(200, json={
                "url": "https://upload.example.test/uploadImage?photoIds=photo-1",
            })
        if request.url.host == "upload.example.test":
            return httpx.Response(200, json={
                "photos": {"photo-1": {"token": "image-token"}},
            })
        return httpx.Response(200, json={"message": {"body": {"mid": "max-image-1"}}})

    content = SimpleNamespace(
        body_source="",
        media_kind="photo",
        media_path=str(image),
    )
    message_id = MaxClient("max-secret", httpx.MockTransport(handler)).send_content(
        "901", content, {},
    )

    assert message_id == "max-image-1"
    payload = json.loads(requests[-1].content)
    assert payload["attachments"] == [{
        "type": "image",
        "payload": {"token": "image-token"},
    }]


def test_max_upload_uses_initial_video_token_when_file_upload_response_is_xml(tmp_path):
    video = tmp_path / "intro.mp4"
    video.write_bytes(b"video")
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/uploads":
            return httpx.Response(200, json={
                "url": "https://upload.example.test/video",
                "token": "video-token",
            })
        if request.url.host == "upload.example.test":
            return httpx.Response(200, content=b"<retval>1</retval>")
        return httpx.Response(200, json={"message": {"body": {"mid": "max-video-1"}}})

    content = SimpleNamespace(
        body_source="",
        media_kind="video_note",
        media_path=str(video),
    )
    message_id = MaxClient("max-secret", httpx.MockTransport(handler)).send_content(
        "901", content, {},
    )

    assert message_id == "max-video-1"
    payload = json.loads(requests[-1].content)
    assert payload["attachments"] == [{
        "type": "video",
        "payload": {"token": "video-token"},
    }]


def test_max_html_compaction_keeps_visible_text_and_respects_limit():
    source = "<b>" + ("x" * 3994) + "</b>"
    result = MaxClient._compact_html(source)

    assert result == "x" * 3994
    assert len(result) <= 4000


def test_max_html_compaction_counts_emoji_as_two_utf16_units():
    visible = "first" + ("x" * 3983) + ("😱" * 5)
    source = f"<b>first</b><b>{'x' * 3983}{'😱' * 5}</b>"

    result = MaxClient._compact_html(source)

    assert result == visible
    assert len(result.encode("utf-16-le")) // 2 <= 4000


def max_start(timestamp="2026-08-27T10:00:00Z", payload=""):
    return {
        "update_type": "bot_started",
        "timestamp": timestamp,
        "user": {"user_id": 901, "name": "MAX visitor", "username": "max_visitor"},
        "payload": payload,
    }


def max_callback(payload, callback_id="callback-1", timestamp=1_788_000_000_000):
    return {
        "update_type": "message_callback",
        "timestamp": timestamp,
        "callback": {
            "timestamp": timestamp,
            "callback_id": callback_id,
            "payload": payload,
            "user": {"user_id": 901, "name": "MAX visitor", "username": "max_visitor"},
        },
        "message": {
            "timestamp": timestamp - 1,
            "recipient": {"user_id": 901},
            "body": {"mid": "one-shot-1", "text": "Письмо 1", "attachments": []},
        },
    }


def make_client(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'max.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_defaults(session, "TetrisgfgfgfBot")
        session.add(CrmTag(code="pikabu", name="Пикабу", category="source", status="active"))
        session.commit()

    def db_override():
        with Session(engine) as session:
            yield session

    fake = FakeMax()
    app.dependency_overrides[get_db] = db_override
    monkeypatch.setattr(main_module, "max_client", lambda: fake)
    monkeypatch.setattr(main_module.settings, "max_webhook_secret", "test-secret")
    monkeypatch.setattr(main_module.settings, "max_bot_username", "id230409966750_bot")
    monkeypatch.setattr(main_module.settings, "app_auth_secret", "test-app-auth-secret")
    return TestClient(app), engine, fake


def test_max_start_saves_identity_and_sends_intensive_link(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    response = client.post("/bot/max/webhook", json=max_start(), headers=headers)
    assert response.json() == {"ok": True, "intensive": True, "first_start": True}
    assert client.post("/bot/max/webhook", json=max_start(), headers=headers).json() == {"ok": True, "duplicate": True}
    assert len(fake.sent) == 2
    assert fake.sent[0][0] == "901"
    assert fake.sent[0][1] == ""
    assert "Бесплатный интенсив" in fake.sent[1][1]
    assert fake.sent[1][2]["buttons"][0]["text"] == "Открыть часть #1"
    assert fake.sent[1][2]["buttons"][0]["url"].startswith("https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/intensive/day-1?i=E")
    assert "&from=max&entry=bot" in fake.sent[1][2]["buttons"][0]["url"]

    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(
            CrmMessengerAccount.platform == "max", CrmMessengerAccount.platform_user_id == "901"
        ))
        assert account is not None
        assert account.main_scenario_seen_at is not None
        assert account.source == "max_bot"
        assert session.scalar(select(CrmAttributionEvent.event_type).where(
            CrmAttributionEvent.user_id == account.user_id
        )) == "max_start"
        access = session.scalar(select(MessengerLinkToken).where(MessengerLinkToken.user_id == account.user_id))
        assert access is not None
        assert access.platform == "max"
        tracking = session.scalar(select(TrackingEvent).where(TrackingEvent.user_id == account.user_id))
        assert tracking.event_type == "start_first"
        metadata = dict(tracking.metadata_json)
        token_id = metadata.pop("max_intensive_token_id")
        assert str(uuid.UUID(token_id)) == token_id
        assert metadata == {
            "messenger": "max",
            "payload_status": "empty",
            "raw_query": {},
            "is_first_bot_visit": True,
            "source_bot": "id230409966750_bot",
            "max_delivery_status": "sent",
            "max_message_id": "2",
            "max_start_decision": "launch_welcome",
            "is_first_scenario": True,
        }
        contact = session.scalar(select(Contact).where(Contact.user_id == account.user_id))
        assert contact is not None
        run = session.scalar(select(SequenceRun).where(SequenceRun.contact_id == contact.id))
        assert run is not None
        assert run.status == "active"
        assert run.current_step_key == "welcome_reminder_check_day1"
    app.dependency_overrides.clear()


def test_max_one_shot_chain_removes_old_button_and_sends_each_continuation_once(
    tmp_path,
    monkeypatch,
):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    assert client.post("/bot/max/webhook", json=max_start(), headers=headers).status_code == 200

    with Session(engine) as session:
        contact = session.scalar(select(Contact).where(Contact.telegram_user_id == "901"))
        started = start_max_one_shot_chain(
            session,
            contact,
            fake,
            ["Письмо 1", "Письмо 2", "Письмо 3", "Письмо 4"],
        )
        token = started["token"]

    assert fake.sent[-1][1] == "Письмо 1"
    assert fake.sent[-1][2]["callback_data"] == f"mx1:{token}:0"

    first = client.post(
        "/bot/max/webhook",
        json=max_callback(f"mx1:{token}:0"),
        headers=headers,
    )
    assert first.json() == {
        "ok": True,
        "one_shot": True,
        "completed": False,
        "next_index": 1,
    }
    assert fake.callback_answers[-1] == (
        "callback-1",
        {"replacement_text": "Письмо 1"},
    )
    assert fake.sent[-1][1] == "Письмо 2"
    assert fake.sent[-1][2]["callback_data"] == f"mx1:{token}:1"
    sent_after_first_click = len(fake.sent)

    duplicate = client.post(
        "/bot/max/webhook",
        json=max_callback(
            f"mx1:{token}:0",
            callback_id="callback-duplicate",
            timestamp=1_788_000_000_001,
        ),
        headers=headers,
    )
    assert duplicate.json() == {"ok": True, "duplicate": True, "one_shot": True}
    assert len(fake.sent) == sent_after_first_click
    assert fake.callback_answers[-1] == (
        "callback-duplicate",
        {"replacement_text": "Письмо 1", "notification": "Уже открыто"},
    )

    for index in range(1, 4):
        response = client.post(
            "/bot/max/webhook",
            json=max_callback(
                f"mx1:{token}:{index}",
                callback_id=f"callback-{index + 1}",
                timestamp=1_788_000_000_001 + index,
            ),
            headers=headers,
        )
        assert response.status_code == 200

    assert len([item for item in fake.sent if item[1].startswith("Письмо")]) == 4
    assert fake.sent[-1][1] == "Письмо 4"
    with Session(engine) as session:
        variable = session.scalar(select(UserVariable).where(
            UserVariable.key == f"max_one_shot:{token}"
        ))
        assert variable.value["status"] == "completed"
        assert variable.value["expected_index"] is None
        assert session.scalar(select(func.count(ManualMessage.id)).where(
            ManualMessage.operator_email == "system:max_one_shot_test"
        )) == 4
        assert session.scalar(select(func.count(TrackingEvent.id)).where(
            TrackingEvent.event_type == "max_one_shot_advanced"
        )) == 4
    app.dependency_overrides.clear()


def test_max_bot_stopped_marks_only_contact_and_stops_schedule(tmp_path, monkeypatch):
    client, engine, _ = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    assert client.post("/bot/max/webhook", json=max_start(), headers=headers).status_code == 200

    stopped = max_start(timestamp="2026-08-27T10:05:00Z")
    stopped["update_type"] = "bot_stopped"
    response = client.post("/bot/max/webhook", json=stopped, headers=headers)

    assert response.json() == {"ok": True, "stopped": True, "stopped_runs": 1}
    with Session(engine) as session:
        contact = session.scalar(select(Contact).where(Contact.telegram_user_id == "901"))
        run = session.scalar(select(SequenceRun).where(SequenceRun.contact_id == contact.id))
        event = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "bot_stopped"))
        assert contact.status == "stopped"
        assert run.status == "completed"
        assert event.metadata_json == {"messenger": "max", "update_type": "bot_stopped"}
    app.dependency_overrides.clear()


def test_max_apps_start_lists_only_entitled_and_course_revealed_apps(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    assert client.post("/bot/max/webhook", json=max_start(), headers=headers).status_code == 200
    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(
            CrmMessengerAccount.platform == "max",
            CrmMessengerAccount.platform_user_id == "901",
        ))
        session.execute(text("""
            CREATE TABLE resources (
                id TEXT PRIMARY KEY,
                code TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL
            )
        """))
        session.execute(text("""
            CREATE TABLE user_accesses (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                expires_at TIMESTAMP NULL,
                revoked_at TIMESTAMP NULL,
                paused_at TIMESTAMP NULL
            )
        """))
        session.execute(text("""
            CREATE TABLE masterclass_events (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                event_type TEXT NOT NULL
            )
        """))
        resources = {code: str(uuid.uuid4()) for code in ("dqs", "strength")}
        for code, resource_id in resources.items():
            session.execute(
                text("INSERT INTO resources (id, code, status) VALUES (:id, :code, 'active')"),
                {"id": resource_id, "code": code},
            )
            session.execute(text("""
                INSERT INTO user_accesses (id, user_id, resource_id, expires_at, revoked_at, paused_at)
                VALUES (:id, :user_id, :resource_id, NULL, NULL, NULL)
            """), {
                "id": str(uuid.uuid4()),
                "user_id": str(account.user_id),
                "resource_id": resource_id,
            })
        session.execute(
            text("""
                INSERT INTO masterclass_events (id, user_id, event_type)
                VALUES (:id, :user_id, 'app_revealed_dqs')
            """),
            {"id": str(uuid.uuid4()), "user_id": str(account.user_id)},
        )
        session.commit()

    response = client.post(
        "/bot/max/webhook",
        json=max_start(timestamp="2026-08-27T10:00:01Z", payload="apps"),
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["applications"] is True
    _, body, configuration = fake.sent[-1]
    assert "Мои приложения" in body
    assert [button["text"] for button in configuration["buttons"]] == [
        "Оценка качества питания",
    ]
    assert configuration["buttons"][0]["max_app_payload"] == "dqs"

    sent_count = len(fake.sent)
    duplicate = client.post(
        "/bot/max/webhook",
        json=max_start(timestamp="2026-08-27T10:00:01Z", payload="apps"),
        headers=headers,
    )
    assert duplicate.json() == {"ok": True, "duplicate": True}
    assert len(fake.sent) == sent_count
    app.dependency_overrides.clear()


def test_max_account_link_issues_short_password(tmp_path, monkeypatch):
    monkeypatch.setattr(main_module.settings, "temporary_intensive_entry_enabled", True)
    client, engine, fake = make_client(tmp_path, monkeypatch)
    raw_token = "Mmax-account-token"
    target_user_id = str(uuid.uuid4())
    with Session(engine) as session:
        session.execute(text("CREATE TABLE user_emails (user_id TEXT, email_normalized TEXT, is_primary BOOLEAN, created_at DATETIME)"))
        session.execute(text("CREATE TABLE user_accesses (user_id TEXT)"))
        session.execute(text("CREATE TABLE payments (user_id TEXT)"))
        session.add(CrmUser(id=target_user_id, status="active", data_origin="native"))
        session.flush()
        session.execute(
            text("INSERT INTO user_emails VALUES (:user_id, 'member@example.test', 1, CURRENT_TIMESTAMP)"),
            {"user_id": target_user_id},
        )
        session.add(
            MessengerLinkToken(
                user_id=target_user_id,
                platform="max",
                purpose="account_credentials",
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        session.commit()

    response = client.post(
        "/bot/max/webhook",
        json=max_start(payload=raw_token),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    )
    assert response.json() == {"ok": True, "account_credentials": True}
    assert len(fake.sent) == 1
    message = fake.sent[0][1]
    match = re.search(r"Пароль: <code>([A-Za-z0-9]{8})</code>", message)
    assert match is not None
    assert not set(match.group(1)) & set("O0Il1")
    assert "member@example.test" in message
    assert "https://похудение-это-есть.рф/lk" in message
    with Session(engine) as session:
        credential = session.get(AccountCredential, target_user_id)
        assert credential is not None
        assert credential.issued_via == "max"
        assert credential.password_ciphertext
        assert credential.password_ciphertext != match.group(1)
        account = session.scalar(select(CrmMessengerAccount).where(
            CrmMessengerAccount.platform == "max",
            CrmMessengerAccount.platform_user_id == "901",
        ))
        assert account is not None
        contact = session.scalar(select(Contact).where(
            Contact.telegram_user_id == "901",
        ))
        assert contact is not None
        assert contact.user_id == target_user_id
        credential.created_at = datetime(2026, 9, 5, 21, 30, tzinfo=UTC)
        onboarding = AccountOnboarding(
            user_id=target_user_id,
            payment_id=str(uuid.uuid4()),
            claim_bundle_encrypted="test-bundle-repeat",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        session.add(onboarding)
        session.flush()
        session.add(
            MessengerLinkToken(
                user_id=target_user_id,
                account_onboarding_id=onboarding.id,
                platform="max",
                purpose="account_credentials",
                token_hash=hashlib.sha256(b"Mmax-account-repeat").hexdigest(),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        session.commit()

    repeat = client.post(
        "/bot/max/webhook",
        json=max_start(payload="Mmax-account-repeat"),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    )

    assert repeat.json() == {"ok": True, "account_credentials": True}
    repeat_message = fake.sent[-1][1]
    assert "https://похудение-это-есть.рф/lk" in repeat_message
    assert "Пароль:" not in repeat_message
    assert "Пароль уже приходил" in repeat_message
    assert "06.09.2026" in repeat_message
    app.dependency_overrides.clear()


def test_max_existing_password_hint_points_to_the_original_issue_date():
    credential = AccountCredential(
        user_id="00000000-0000-0000-0000-000000000001",
        password_hash="hash",
        password_version=1,
        issued_via="max",
    )
    credential.created_at = datetime(2026, 9, 5, 21, 30, tzinfo=UTC)

    reply = _existing_password_hint(credential)

    assert "Пароль уже приходил" in reply
    assert "06.09.2026" in reply
    assert "Пароль:" not in reply


def test_max_account_link_rejects_second_messenger_after_telegram_claim(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    raw_token = "Mmax-already-claimed"
    target_user_id = str(uuid.uuid4())
    with Session(engine) as session:
        session.execute(text("CREATE TABLE user_emails (user_id TEXT, email_normalized TEXT, is_primary BOOLEAN, created_at DATETIME)"))
        session.execute(text("CREATE TABLE user_accesses (user_id TEXT)"))
        session.execute(text("CREATE TABLE payments (user_id TEXT)"))
        session.add(CrmUser(id=target_user_id, status="active", data_origin="native"))
        onboarding = AccountOnboarding(
            user_id=target_user_id,
            payment_id=str(uuid.uuid4()),
            claim_bundle_encrypted="test-bundle",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            status="claimed",
            claimed_platform="telegram",
            claimed_at=datetime.now(UTC),
        )
        session.add(onboarding)
        session.flush()
        session.add(
            MessengerLinkToken(
                user_id=target_user_id,
                account_onboarding_id=onboarding.id,
                platform="max",
                purpose="account_credentials",
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        session.commit()

    response = client.post(
        "/bot/max/webhook",
        json=max_start(payload=raw_token),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    )

    assert response.json() == {"ok": True, "account_credentials": True}
    assert len(fake.sent) == 1
    assert "уже выданы" in fake.sent[0][1]
    with Session(engine) as session:
        assert session.get(AccountCredential, target_user_id) is None
    app.dependency_overrides.clear()


def test_max_named_delivery_links_channel_and_queues_exact_target_once(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    raw_token = "Mmax-named-delivery"
    target_user_id = str(uuid.uuid4())
    with Session(engine) as session:
        session.execute(text("CREATE TABLE user_emails (user_id TEXT, email_normalized TEXT, is_primary BOOLEAN, created_at DATETIME)"))
        session.execute(text("CREATE TABLE user_accesses (user_id TEXT)"))
        session.execute(text("CREATE TABLE payments (user_id TEXT)"))
        session.add(CrmUser(id=target_user_id, status="active", data_origin="native"))
        session.add(
            MessengerLinkToken(
                user_id=target_user_id,
                platform="max",
                purpose="named_delivery",
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                expires_at=datetime.now(UTC) + timedelta(minutes=15),
                intent_payload={"notification_kind": "dqs_app_link", "content_code": "PP_DQS_LINK"},
            )
        )
        session.commit()

    response = client.post(
        "/bot/max/webhook",
        json=max_start(payload=raw_token),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    )

    assert response.json() == {"ok": True, "account_credentials": True}
    assert "MAX подключён" in fake.sent[-1][1]
    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(
            CrmMessengerAccount.user_id == target_user_id,
            CrmMessengerAccount.platform == "max",
            CrmMessengerAccount.platform_user_id == "901",
        ))
        assert account is not None
        assert account.is_deliverable is True
        assert account.is_preferred is True
        notification = session.scalar(select(MasterclassNotification).where(
            MasterclassNotification.user_id == target_user_id,
        ))
        assert notification.notification_kind == "dqs_app_link"
        assert notification.content_code == "PP_DQS_LINK"
        assert notification.payload == {
            "target_platform": "max",
            "target_messenger_account_id": str(account.id),
            "target_platform_user_id": "901",
        }

    sent_count = len(fake.sent)
    duplicate = client.post(
        "/bot/max/webhook",
        json=max_start(payload=raw_token),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    )
    assert duplicate.json() == {"ok": True, "duplicate": True}
    assert len(fake.sent) == sent_count
    with Session(engine) as session:
        assert session.scalar(select(func.count(MasterclassNotification.id))) == 1
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("payload", "day_number", "body_marker", "expects_personal_link"),
    [
        ("iz1", 1, "Просто кладите ложку на стол", False),
        ("iz2", 2, "Правило 30-ти растений", True),
        ("iz3", 3, "Сколько времени нужно на похудение", True),
        ("iz4", 4, "На 1% лучше", False),
        ("iz5", 5, "Почему японцы худые", False),
        ("izlist", 0, "Задания к инструкции", False),
    ],
)
@pytest.mark.parametrize("temporary_entry", [False, True])
def test_max_assignment_route_sends_approved_post_without_an_extra_web_hop(
    tmp_path,
    monkeypatch,
    payload,
    day_number,
    body_marker,
    expects_personal_link,
    temporary_entry,
):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "temporary_intensive_entry_enabled", temporary_entry)

    response = client.post(
        "/bot/max/webhook",
        json=max_start(payload=payload),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    )

    assert response.json() == {"ok": True, "assignment_day": day_number}
    assert len(fake.sent) == 1
    assert fake.sent[0][0] == "901"
    if day_number:
        assert "Переслано из основного Telegram-канала" in fake.sent[0][1]
    else:
        assert all(f"?start=iz{number}" in fake.sent[0][1] for number in range(1, 6))
    assert body_marker in fake.sent[0][1]
    assert "{{" not in fake.sent[0][1]
    assert fake.sent[0][2] == {}
    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery is not None
        assert delivery.metadata_json == {
            "messenger": "max",
            "assignment_day": day_number,
            "content_code": f"tpl_max_forwarded_assignment_day{day_number}",
            "max_delivery_status": "sent",
            "max_message_id": "1",
        }
        personal_link = session.scalar(select(MessengerLinkToken))
        assert (personal_link is not None) is expects_personal_link
        if personal_link is not None:
            assert personal_link.platform == "max"
            assert personal_link.purpose == "intensive_access"
    assert client.post(
        "/bot/max/webhook",
        json=max_start(payload=payload),
        headers={"X-Max-Bot-Api-Secret": "test-secret"},
    ).json() == {"ok": True, "duplicate": True}
    assert len(fake.sent) == 1
    app.dependency_overrides.clear()


def test_max_assignment_uncertain_delivery_is_not_duplicated_by_webhook_retry(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    original_send = fake.send_html

    accepted_calls = []

    def fail_send(*args, **kwargs):
        accepted_calls.append((args, kwargs))
        raise httpx.ReadTimeout("MAX accepted the message but the response was lost")

    fake.send_html = fail_send
    with pytest.raises(httpx.HTTPError):
        client.post("/bot/max/webhook", json=max_start(payload="iz1"), headers=headers)

    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery is not None
        assert delivery.metadata_json["max_delivery_kind"] == "assignment"
        assert delivery.metadata_json["max_delivery_status"] == "uncertain"
        assert delivery.metadata_json["max_delivery_error_type"] == "ReadTimeout"

    response = client.post("/bot/max/webhook", json=max_start(payload="iz1"), headers=headers)
    assert response.json() == {
        "ok": True,
        "duplicate": True,
        "delivery_status": "uncertain",
        "assignment_day": 1,
    }
    assert fake.sent == []
    assert len(accepted_calls) == 1

    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery.metadata_json["max_delivery_status"] == "uncertain"

    fake.send_html = original_send
    second_click = max_start(timestamp="2026-08-27T10:01:00Z", payload="iz1")
    assert client.post("/bot/max/webhook", json=second_click, headers=headers).json() == {
        "ok": True,
        "assignment_day": 1,
    }
    assert len(fake.sent) == 1
    assert "Просто кладите ложку на стол" in fake.sent[0][1]
    assert client.post(
        "/bot/max/webhook",
        json=second_click,
        headers=headers,
    ).json() == {"ok": True, "duplicate": True}
    assert len(fake.sent) == 1
    app.dependency_overrides.clear()


def test_max_assignment_retries_after_connect_failure(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    original_send = fake.send_html

    def fail_before_request(*_args, **_kwargs):
        raise httpx.ConnectError("MAX connection unavailable")

    fake.send_html = fail_before_request
    with pytest.raises(httpx.ConnectError):
        client.post("/bot/max/webhook", json=max_start(payload="iz1"), headers=headers)

    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery.metadata_json["max_delivery_status"] == "retryable"
        assert delivery.metadata_json["max_delivery_error_type"] == "ConnectError"

    fake.send_html = original_send
    assert client.post(
        "/bot/max/webhook",
        json=max_start(payload="iz1"),
        headers=headers,
    ).json() == {"ok": True, "retried": True, "assignment_day": 1}
    assert len(fake.sent) == 1
    assert "Просто кладите ложку на стол" in fake.sent[0][1]
    app.dependency_overrides.clear()


def test_max_assignment_does_not_retry_after_ambiguous_server_error(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    request = httpx.Request("POST", "https://platform-api2.max.ru/messages")
    response = httpx.Response(503, request=request)

    def fail_after_server_received_request(*_args, **_kwargs):
        raise httpx.HTTPStatusError("MAX internal error", request=request, response=response)

    fake.send_html = fail_after_server_received_request
    with pytest.raises(httpx.HTTPStatusError):
        client.post("/bot/max/webhook", json=max_start(payload="iz1"), headers=headers)

    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery.metadata_json["max_delivery_status"] == "uncertain"

    result = client.post(
        "/bot/max/webhook",
        json=max_start(payload="iz1"),
        headers=headers,
    ).json()
    assert result == {
        "ok": True,
        "duplicate": True,
        "delivery_status": "uncertain",
        "assignment_day": 1,
    }
    app.dependency_overrides.clear()


def test_max_assignment_refuses_unapproved_content(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    with Session(engine) as session:
        item = session.scalar(select(ContentItem).where(
            ContentItem.code == "tpl_max_forwarded_assignment_day1"
        ))
        item.editorial_status = "draft"
        session.commit()

    with pytest.raises(RuntimeError, match="MAX assignment content is unavailable"):
        client.post(
            "/bot/max/webhook",
            json=max_start(payload="iz1"),
            headers={"X-Max-Bot-Api-Secret": "test-secret"},
        )
    assert fake.sent == []
    app.dependency_overrides.clear()


def test_max_assignment_refuses_oversized_approved_runtime_content(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    with Session(engine) as session:
        item = session.scalar(select(ContentItem).where(
            ContentItem.code == "tpl_max_forwarded_assignment_day1"
        ))
        item.body_source = "x" * 4001
        session.commit()

    with pytest.raises(RuntimeError, match="MAX assignment exceeds 4000 characters"):
        client.post(
            "/bot/max/webhook",
            json=max_start(payload="iz1"),
            headers={"X-Max-Bot-Api-Secret": "test-secret"},
        )
    assert fake.sent == []
    app.dependency_overrides.clear()


def test_max_assignment_retries_after_rate_limit_response(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    original_send = fake.send_html
    request = httpx.Request("POST", "https://platform-api2.max.ru/messages")
    response = httpx.Response(429, request=request)

    def rate_limited(*_args, **_kwargs):
        raise httpx.HTTPStatusError("MAX rate limit", request=request, response=response)

    fake.send_html = rate_limited
    with pytest.raises(httpx.HTTPStatusError):
        client.post("/bot/max/webhook", json=max_start(payload="iz1"), headers=headers)

    fake.send_html = original_send
    assert client.post(
        "/bot/max/webhook",
        json=max_start(payload="iz1"),
        headers=headers,
    ).json() == {"ok": True, "retried": True, "assignment_day": 1}
    assert len(fake.sent) == 1
    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery.metadata_json["max_delivery_status"] == "sent"
    app.dependency_overrides.clear()


def test_max_assignment_does_not_retry_after_terminal_client_response(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    request = httpx.Request("POST", "https://platform-api2.max.ru/messages")
    response = httpx.Response(400, request=request)

    def rejected(*_args, **_kwargs):
        raise httpx.HTTPStatusError("MAX rejected message", request=request, response=response)

    fake.send_html = rejected
    with pytest.raises(httpx.HTTPStatusError):
        client.post("/bot/max/webhook", json=max_start(payload="iz1"), headers=headers)

    assert client.post(
        "/bot/max/webhook",
        json=max_start(payload="iz1"),
        headers=headers,
    ).json() == {
        "ok": True,
        "duplicate": True,
        "delivery_status": "failed",
        "assignment_day": 1,
    }
    assert fake.sent == []
    with Session(engine) as session:
        delivery = session.scalar(select(TrackingEvent).where(
            TrackingEvent.event_type == "intensive_assignment_delivery"
        ))
        assert delivery.metadata_json["max_delivery_status"] == "failed"
    app.dependency_overrides.clear()


def test_max_start_uses_existing_link_catalog_once(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    admin_headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    admin = authenticated_admin_client(monkeypatch)
    tags = admin.get("/bot-api/tags").json()
    pikabu = next(tag for tag in tags if tag["name"] == "Пикабу")
    created = admin.post("/bot-api/link-rules", json={"name": "MAX Пикабу", "tag_ids": [pikabu["id"]]}).json()
    alias_token = created["aliases"][0]["token"]
    issued = client.post(
        "/bot/public/start-link",
        json={
            "messenger": "max",
            "alias": alias_token,
            "utm_source": "yandex",
            "yclid": "max-click-901", "browser_context": "max-browser-context",
        },
    )
    assert issued.status_code == 200
    payload = parse_qs(urlparse(issued.json()["deep_link"]).query)["start"][0]
    response = client.post("/bot/max/webhook", json=max_start(payload=payload), headers=admin_headers)
    assert response.status_code == 200
    assert len(fake.sent) == 2

    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "901"))
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == account.user_id)) == 1
        events = list(session.scalars(select(CrmAttributionEvent.event_type).where(
            CrmAttributionEvent.user_id == account.user_id
        ).order_by(CrmAttributionEvent.created_at)))
        assert events == ["max_first_touch", "max_start"]
        tracking = session.scalar(select(TrackingEvent).where(
            TrackingEvent.user_id == account.user_id,
            TrackingEvent.event_type == "start_first",
        ))
        assert tracking.metadata_json["browser_context"] == "max-browser-context"
        assert tracking.metadata_json["source_bot"] == "id230409966750_bot"
        assert tracking.metadata_json["messenger"] == "max"
        assert tracking.metadata_json["raw_query"] == {
            "utm_source": "yandex",
            "yclid": "max-click-901",
        }
    app.dependency_overrides.clear()


def test_max_delivery_failure_persists_same_link_for_webhook_retry(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    original_send = fake.send_content

    def fail_send(*args, **kwargs):
        raise httpx.HTTPError("MAX unavailable")

    fake.send_content = fail_send
    try:
        client.post("/bot/max/webhook", json=max_start(), headers=headers)
        raise AssertionError("delivery error was not raised")
    except httpx.HTTPError:
        pass

    with Session(engine) as session:
        assert session.scalar(select(func.count(UpdateReceipt.update_id))) == 1
        assert session.scalar(select(func.count(CrmUser.id))) == 1
        assert session.scalar(select(func.count(CrmMessengerAccount.id))) == 1
        assert session.scalar(select(func.count(CrmAttributionEvent.id))) == 1
        assert session.scalar(select(func.count(TrackingEvent.id))) == 1
        assert session.scalar(select(func.count(MessengerLinkToken.id))) == 1
        tracking = session.scalar(select(TrackingEvent))
        assert tracking.metadata_json["max_delivery_status"] == "pending"

    fake.send_content = original_send
    response = client.post("/bot/max/webhook", json=max_start(), headers=headers)
    assert response.json() == {"ok": True, "retried": True}
    assert len(fake.sent) == 2
    assert fake.sent[1][2]["buttons"][0]["url"].startswith("https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/intensive/day-1?i=E")
    assert "&from=max&entry=bot" in fake.sent[1][2]["buttons"][0]["url"]
    assert client.post("/bot/max/webhook", json=max_start(), headers=headers).json() == {
        "ok": True,
        "duplicate": True,
    }
    assert len(fake.sent) == 2
    app.dependency_overrides.clear()


def test_retry_does_not_resend_link_consumed_after_lost_max_response(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}

    def response_lost(*_args, **_kwargs):
        raise httpx.ReadTimeout("MAX response lost")

    fake.send_content = response_lost
    try:
        client.post("/bot/max/webhook", json=max_start(), headers=headers)
        raise AssertionError("delivery error was not raised")
    except httpx.ReadTimeout:
        pass

    with Session(engine) as session:
        token = session.scalar(select(MessengerLinkToken))
        token.consumed_at = datetime.now(UTC)
        session.commit()

    response = client.post("/bot/max/webhook", json=max_start(), headers=headers)
    assert response.json() == {"ok": True, "duplicate": True}
    assert fake.sent == []
    with Session(engine) as session:
        tracking = session.scalar(select(TrackingEvent))
        assert tracking.metadata_json["max_delivery_status"] == "sent"
        assert tracking.metadata_json["max_delivery_confirmed_by"] == "token_consumed"
    app.dependency_overrides.clear()


def test_unknown_max_payload_keeps_identity_without_inventing_attribution(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}

    response = client.post("/bot/max/webhook", json=max_start(payload="obsolete-link"), headers=headers)
    assert response.json() == {"ok": True, "intensive": True, "first_start": True}
    assert fake.sent[1][2]["buttons"][0]["url"].startswith("https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/intensive/day-1?i=E")
    assert "&from=max&entry=bot" in fake.sent[1][2]["buttons"][0]["url"]

    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "901"))
        assert account is not None
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == account.user_id)) == 0
        events = list(session.scalars(select(CrmAttributionEvent.event_type).where(
            CrmAttributionEvent.user_id == account.user_id
        )))
        assert events == ["max_start_unknown"]
    app.dependency_overrides.clear()


def test_max_webhook_rejects_missing_or_bad_secret(tmp_path, monkeypatch):
    client, _, _ = make_client(tmp_path, monkeypatch)
    assert client.post("/bot/max/webhook", json=max_start()).status_code == 403
    assert client.post("/bot/max/webhook", json=max_start(), headers={"X-Max-Bot-Api-Secret": "wrong"}).status_code == 403
    assert client.post("/bot/max/webhook", json={"update_type": "message_created"}, headers={"X-Max-Bot-Api-Secret": "test-secret"}).json() == {"ok": True, "ignored": True}
    app.dependency_overrides.clear()


def max_incoming(mid, *, body=None, chat_type="dialog", is_bot=False):
    return {
        "update_type": "message_created",
        "timestamp": 1_796_896_800_000,
        "message": {
            "sender": {"user_id": 901, "name": "MAX visitor", "username": "max_visitor", "is_bot": is_bot},
            "recipient": {"chat_type": chat_type},
            "body": {"mid": mid, **(body or {})},
        },
    }


def test_max_direct_messages_are_saved_once_without_running_scenarios(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "temporary_intensive_entry_enabled", False)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    original = max_incoming("mid-a", body={"text": "Входящее MAX"})
    replay = {**original, "timestamp": original["timestamp"] + 30}
    long_id = "mid." + "a" * 75
    attachment = max_incoming(long_id, body={"attachments": [{"type": "image"}]})
    attachment["message"]["sender"] = {"user_id": 901}
    try:
        assert client.post("/bot/max/webhook", json=original, headers=headers).json() == {"ok": True, "received": True}
        assert client.post("/bot/max/webhook", json=replay, headers=headers).json() == {"ok": True, "duplicate": True}
        with Session(engine) as session:
            contact = session.scalar(select(Contact))
            contact.status = "stopped"
            session.commit()
        assert client.post("/bot/max/webhook", json=attachment, headers=headers).json() == {"ok": True, "received": True}
        assert client.post("/bot/max/webhook", json=attachment, headers=headers).json() == {"ok": True, "duplicate": True}
        for invalid in (max_incoming("mid-group", chat_type="chat"), max_incoming("mid-bot", is_bot=True), max_incoming("")):
            assert client.post("/bot/max/webhook", json=invalid, headers=headers).json() == {"ok": True, "ignored": True}
        assert fake.sent == [] and fake.callback_answers == []
        with Session(engine) as session:
            account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform == "max"))
            contact = session.scalar(select(Contact).where(Contact.user_id == account.user_id))
            assert (account.first_name, account.username) == ("MAX visitor", "max_visitor")
            assert (contact.first_name, contact.username, contact.status) == ("MAX visitor", "max_visitor", "stopped")
            messages = list(session.scalars(select(ManualMessage)))
            assert len(messages) == 2
            rows = {message.platform_message_id: message for message in messages}
            assert set(rows) == {"mid-a", long_id}
            assert rows["mid-a"].body_source == "Входящее MAX"
            assert rows[long_id].body_source == "[Вложение]"
            assert {(row.contact_id, row.direction, row.status) for row in rows.values()} == {(contact.id, "in", "received")}
            receipts = list(session.scalars(select(UpdateReceipt)))
            assert len(receipts) == 2 and max(len(receipt.update_id) for receipt in receipts) <= 64
            assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0
            assert session.scalar(select(func.count()).select_from(TrackingEvent)) == 0
    finally:
        app.dependency_overrides.clear()


def test_max_direct_message_recovers_when_receipt_arrives_after_lookup(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "temporary_intensive_entry_enabled", False)
    incoming = max_incoming("mid-before-race", body={"text": "Входящее"})
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    try:
        assert client.post("/bot/max/webhook", json=incoming, headers=headers).json()["received"]
        session_get = Session.get
        missed_receipt = False

        def stale_lookup(session, entity, ident, *args, **kwargs):
            nonlocal missed_receipt
            if entity is UpdateReceipt and ident == "max:message:mid-before-race" and not missed_receipt:
                missed_receipt = True
                return None
            return session_get(session, entity, ident, *args, **kwargs)

        monkeypatch.setattr(Session, "get", stale_lookup)
        assert client.post("/bot/max/webhook", json=incoming, headers=headers).json() == {"ok": True, "duplicate": True}
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ManualMessage)) == 1
            assert session.scalar(select(func.count()).select_from(UpdateReceipt)) == 1
        assert fake.sent == []
    finally:
        app.dependency_overrides.clear()


def test_max_direct_message_retries_identity_conflict_with_receipt_rolled_back(tmp_path, monkeypatch):
    from app.max import _ensure_identity

    client, engine, fake = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "temporary_intensive_entry_enabled", False)
    calls = 0

    def competing_identity(session, sender):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise IntegrityError("identity insertion", {}, RuntimeError("concurrent unique key"))
        return _ensure_identity(session, sender)

    monkeypatch.setattr("app.max._ensure_identity", competing_identity)
    update = max_incoming("mid-identity-race", body={"text": "Входящее"})
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    try:
        assert client.post("/bot/max/webhook", json=update, headers=headers).json()["received"]
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ManualMessage)) == 1
            assert session.scalar(select(func.count()).select_from(UpdateReceipt)) == 1
        assert calls == 2 and fake.sent == []
    finally:
        app.dependency_overrides.clear()


def test_max_direct_message_preserves_temporary_handler_on_first_receipt(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "temporary_intensive_entry_enabled", True)
    calls = []

    def temporary_response(session, contact, sender, receipt_id, platform, public_url):
        session.commit()
        calls.append((contact.id, receipt_id, platform))
        return {"ok": True, "temporary_entry": True, "excluded": True}

    monkeypatch.setattr("app.max.temporary_response", temporary_response)
    update = max_incoming("mid-existing-temporary", body={"text": "Ещё сообщение"})
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}
    try:
        assert client.post("/bot/max/webhook", json=update, headers=headers).json()["temporary_entry"]
        assert client.post("/bot/max/webhook", json=update, headers=headers).json() == {"ok": True, "duplicate": True}
        with Session(engine) as session:
            row, = session.scalars(select(ManualMessage))
            assert calls == [(row.contact_id, "max:message:mid-existing-temporary", "max")]
            assert row.body_source == "Ещё сообщение"
        assert fake.sent == []
    finally:
        app.dependency_overrides.clear()


def test_distinct_later_max_start_is_recorded_as_repeat(tmp_path, monkeypatch):
    client, engine, fake = make_client(tmp_path, monkeypatch)
    headers = {"X-Max-Bot-Api-Secret": "test-secret"}

    assert client.post("/bot/max/webhook", json=max_start(), headers=headers).status_code == 200
    assert client.post(
        "/bot/max/webhook",
        json=max_start(timestamp="2026-08-27T11:00:00Z"),
        headers=headers,
    ).status_code == 200

    with Session(engine) as session:
        events = list(session.scalars(select(TrackingEvent.event_type).where(
            TrackingEvent.event_type.in_(["start_first", "start_repeat"])
        ).order_by(
            TrackingEvent.occurred_at,
            TrackingEvent.id,
        )))
        assert events == ["start_first", "start_repeat"]
    assert len(fake.sent) == 3
    assert fake.sent[1][2]["buttons"][0]["text"] == "Открыть часть #1"
    assert fake.sent[1][2]["buttons"][0]["url"].startswith("https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/intensive/day-1?i=E")
    assert "&from=max&entry=bot" in fake.sent[1][2]["buttons"][0]["url"]
    app.dependency_overrides.clear()
