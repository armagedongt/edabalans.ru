from types import SimpleNamespace
import json

import httpx
import pytest

from app.telegram import TelegramClient, TelegramError


def test_blog_preview_targets_article_and_respects_navigation_and_opt_out():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    client = TelegramClient("secret", httpx.MockTransport(handler))
    article = "https://похудение-это-есть.рф/blog/12-prostyh-izmeneniy?utm_source=tg&amp;utm_content=W11"
    content = SimpleNamespace(
        body_source=f'<a href="https://t.me/Fitness_Talks">Канал</a> <a href="{article}">Статья</a>',
        media_kind=None, media_path=None, telegram_file_id=None,
    )
    client.send_content("42", content, {})
    client.edit_content("42", "7", content, {})
    client.send_content("42", content, {"post_code": "W1"})
    client.send_content("42", content, {"link_preview": False})
    client.send_html_message("42", "https://example.test/blog/post", configuration={})
    client.send_html_message("42", article.replace("&amp;", "&"))
    for payload in sent[:2]:
        assert payload["link_preview_options"]["url"] == article.replace("&amp;", "&")
        assert "disable_web_page_preview" not in payload
    assert all(payload["disable_web_page_preview"] for payload in sent[2:])


def test_local_media_is_uploaded_and_file_id_is_reused(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"not-a-real-video")
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7, "video": {"file_id": "cached-file"}}})

    content = SimpleNamespace(media_kind="video", media_path=str(media), telegram_file_id=None, body_source="Подпись", title="Видео")
    client = TelegramClient("secret", httpx.MockTransport(handler))
    message_id = client.send_content("42", content, {})
    assert message_id == "7"
    assert content.telegram_file_id == "cached-file"
    assert b'filename="clip.mp4"' in seen[0].read()
    assert b'name="supports_streaming"\r\n\r\ntrue\r\n' in seen[0].read()
    assert client.send_content("42", content, {}) == "7"
    cached_payload = json.loads(seen[1].content)
    assert cached_payload["video"] == "cached-file"
    assert cached_payload["supports_streaming"] is True
    assert cached_payload["caption"] == "Подпись"


@pytest.mark.parametrize("media_kind", ["video_note", "voice", "photo"])
def test_non_video_media_does_not_receive_streaming_flag(media_kind):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    content = SimpleNamespace(
        media_kind=media_kind, media_path=None, telegram_file_id="cached-media",
        body_source="Подпись", title="Медиа",
    )
    TelegramClient("secret", httpx.MockTransport(handler)).send_content("42", content, {})
    assert "supports_streaming" not in json.loads(seen[0].content)


def test_http_error_does_not_expose_bot_token():
    def handler(_):
        return httpx.Response(500, text="failure")

    with pytest.raises(TelegramError) as exc:
        TelegramClient("very-secret-token", httpx.MockTransport(handler)).call("sendMessage", {"chat_id": "42", "text": "x"})
    assert "very-secret-token" not in str(exc.value)


def test_long_media_text_is_complete_and_media_not_repeated_after_text_failure():
    seen=[]; fail_text=True
    def handler(request):
        nonlocal fail_text
        data=json.loads(request.content); seen.append((request.url.path,data))
        if request.url.path.endswith("sendMessage") and fail_text:
            fail_text=False
            return httpx.Response(500,text="retry")
        return httpx.Response(200,json={"ok":True,"result":{"message_id":len(seen),"photo":[{"file_id":"cached"}]}})
    client=TelegramClient("secret",httpx.MockTransport(handler))
    body="Полный авторский текст "*70
    content=SimpleNamespace(title="Пост",body_source=body,media_kind="photo",media_path=None,telegram_file_id="photo")
    config={"media_separate":True,"link_preview":False,"buttons":[{"text":"Читать","url":"https://example.test"}]}
    with pytest.raises(TelegramError): client.send_content("42",content,config)
    assert config["media_message_id"]=="1"
    client.send_content("42",content,config)
    assert [path.rsplit("/",1)[1] for path,_ in seen]==["sendPhoto","sendMessage","sendMessage"]
    assert seen[-1][1]["text"]==body
    assert seen[-1][1]["reply_markup"]["inline_keyboard"][0][0]["text"]=="Читать"


def test_relay_uses_gateway_headers_without_bot_token_in_url():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"id": 1}})

    result = TelegramClient(
        "123456:very-secret-token",
        httpx.MockTransport(handler),
        api_base_url="https://relay.example.test/telegram/",
        gateway_token="gateway-secret",
    ).call("getMe", {})

    assert result == {"id": 1}
    assert str(seen[0].url) == "https://relay.example.test/telegram/getMe"
    assert seen[0].headers["X-Edabalans-Relay-Token"] == "gateway-secret"
    assert seen[0].headers["X-Telegram-Bot-Token"] == "123456:very-secret-token"


def test_relay_bypasses_a_stale_legacy_proxy_setting(monkeypatch):
    observed = {}
    sentinel = object()

    def fake_httpx_client(**options):
        observed.update(options)
        return sentinel

    monkeypatch.setattr("app.telegram.httpx.Client", fake_httpx_client)
    client = TelegramClient(
        "123456:very-secret-token",
        proxy_url="http://unreliable-proxy.example.test:3128",
        api_base_url="https://relay.example.test/telegram",
        gateway_token="gateway-secret",
    )

    assert client._client(12) is sentinel
    assert "proxy" not in observed


def test_send_content_passes_validated_html_to_telegram_boundary():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 8}})

    content = SimpleNamespace(
        source_format="telegram_html",
        media_kind=None,
        media_path=None,
        telegram_file_id=None,
        body_source="<b>Готово</b>",
        title="HTML",
    )
    message_id = TelegramClient("secret", httpx.MockTransport(handler)).send_content("42", content, {})

    assert message_id == "8"
    payload = seen[0].read()
    assert '"text":"<b>Готово</b>"'.encode() in payload
    assert b'"parse_mode":"HTML"' in payload


def test_send_content_builds_web_app_button():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

    content = SimpleNamespace(
        source_format="telegram_html",
        media_kind=None,
        media_path=None,
        telegram_file_id=None,
        body_source="Откройте приложение",
        title="DQS",
    )
    TelegramClient("secret", httpx.MockTransport(handler)).send_content(
        "42",
        content,
        {
            "buttons": [{
                "text": "Открыть приложение",
                "web_app": {"url": "https://example.test/dqs"},
            }]
        },
    )

    payload = json.loads(seen[0].content)
    assert payload["reply_markup"] == {
        "inline_keyboard": [[{
            "text": "Открыть приложение",
            "web_app": {"url": "https://example.test/dqs"},
        }]]
    }


def test_edit_content_replaces_same_message_with_web_app_and_refresh_buttons():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

    content = SimpleNamespace(
        source_format="telegram_html",
        media_kind=None,
        media_path=None,
        telegram_file_id=None,
        body_source="<b>Мои приложения</b>",
        title="Приложения",
    )
    TelegramClient("secret", httpx.MockTransport(handler)).edit_content(
        "42",
        "9",
        content,
        {
            "buttons": [
                {"text": "DQS", "web_app": {"url": "https://example.test/dqs"}},
                {"text": "Обновить", "callback_data": "apps:refresh"},
            ]
        },
    )

    assert seen[0].url.path.endswith("/editMessageText")
    payload = json.loads(seen[0].content)
    assert payload["message_id"] == 9
    assert payload["reply_markup"]["inline_keyboard"][1][0]["callback_data"] == "apps:refresh"


def test_edit_content_accepts_unchanged_menu_as_success():
    def handler(_request):
        return httpx.Response(200, json={
            "ok": False,
            "description": "Bad Request: message is not modified",
        })

    content = SimpleNamespace(
        source_format="telegram_html",
        media_kind=None,
        media_path=None,
        telegram_file_id=None,
        body_source="<b>Мои приложения</b>",
        title="Приложения",
    )
    TelegramClient("secret", httpx.MockTransport(handler)).edit_content(
        "42", "9", content, {"buttons": [{"text": "Обновить", "callback_data": "apps:refresh"}]}
    )


def test_sets_personal_chat_menu_web_app():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": True})

    TelegramClient("secret", httpx.MockTransport(handler)).set_chat_menu_web_app(
        "42",
        "Интенсив",
        "https://app.edabalans.ru/intensive/start?i=Epersonal",
    )

    assert seen[0].url.path.endswith("/setChatMenuButton")
    assert json.loads(seen[0].content) == {
        "chat_id": 42,
        "menu_button": {
            "type": "web_app",
            "text": "Интенсив",
            "web_app": {
                "url": "https://app.edabalans.ru/intensive/start?i=Epersonal"
            },
        },
    }


def test_resets_personal_chat_menu_to_default():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": True})

    TelegramClient("secret", httpx.MockTransport(handler)).reset_chat_menu_button("42")

    assert seen[0].url.path.endswith("/setChatMenuButton")
    assert json.loads(seen[0].content) == {
        "chat_id": 42,
        "menu_button": {"type": "default"},
    }


def test_long_polling_sends_offset_and_returns_updates():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": [{"update_id": 101}]})

    updates = TelegramClient("secret", httpx.MockTransport(handler)).get_updates(offset=100, timeout=1)

    assert updates == [{"update_id": 101}]
    assert b'"offset":100' in seen[0].read()
    assert b'"timeout":1' in seen[0].content


def test_practice_chat_message_can_be_sent_as_reply_edited_and_deleted():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})

    client = TelegramClient("secret", httpx.MockTransport(handler))
    assert client.send_html_message("-1001", "<b>Из MAX · Павел</b>\nТекст", reply_to_message_id="55") == "77"
    client.edit_html_message("-1001", "77", "<b>Из MAX · Павел</b>\nИсправленный текст")
    client.delete_message("-1001", "77")

    assert [request.url.path.rsplit("/", 1)[-1] for request in seen] == [
        "sendMessage", "editMessageText", "deleteMessage",
    ]
    sent = json.loads(seen[0].content)
    assert sent["reply_parameters"] == {"message_id": 55}
    assert sent["disable_web_page_preview"] is True


def test_long_polling_requests_channel_and_edited_practice_updates():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": []})

    TelegramClient("secret", httpx.MockTransport(handler)).get_updates(timeout=1)

    payload = json.loads(seen[0].content)
    assert {"channel_post", "edited_channel_post", "edited_message"} <= set(payload["allowed_updates"])


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"status": "member"}, True),
        ({"status": "administrator"}, True),
        ({"status": "restricted", "is_member": True}, True),
        ({"status": "restricted", "is_member": False}, False),
        ({"status": "left"}, False),
    ],
)
def test_subscription_status_uses_real_channel_membership(result, expected):
    def handler(request):
        assert b'"chat_id":"-1001"' in request.read()
        return httpx.Response(200, json={"ok": True, "result": result})

    client = TelegramClient(
        "secret",
        httpx.MockTransport(handler),
        channel_id="-1001",
    )

    assert client.subscription_status("42") is expected


def test_subscription_status_is_unknown_without_channel():
    assert TelegramClient("secret").subscription_status("42") is None
