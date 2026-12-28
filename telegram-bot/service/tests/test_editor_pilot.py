import json

import httpx
import pytest
from sqlalchemy import func, select
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import channel_archive, editor_pilot, main
from app.database import Base, get_db, make_engine
from app.engine import advance_run, start_run
from app.max import MaxClient
from app.models import BotInstance, Contact, ContentItem, SequenceRun, SequenceStep
from app.telegram import TelegramClient


def test_funnel_posts_are_isolated_and_read_only(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'funnel.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main.settings, "telegram_editor_channel_id", "-10011")
    monkeypatch.setattr(main.settings, "admin_username", "pilot")
    monkeypatch.setattr(main.settings, "admin_password", "local")
    monkeypatch.setattr(main, "process_cross_messenger_telegram_update",
                        lambda *args: pytest.fail("Unexpected bridge call"))

    def database():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, get_db, database)
    client = TestClient(main.app)
    url = "/bot-api/editor-pilot/source"
    auth = ("pilot", "local")
    first, second = "-1005989974968", "-1005781930531"
    with Session(engine) as session:
        def receive(channel, number, revision, body, trusted=True, edited=False):
            event = "edited_channel_post" if edited else "channel_post"
            return main.process_update({"update_id": revision, event: {
                "chat": {"id": int(channel)}, "message_id": number, **body,
            }}, session, telegram_source_trusted=trusted)

        assert receive(first, 288, 1, {"text": "Первый"})["editor"] == "received"
        assert receive(second, 288, 2, {"text": "Другой"})["editor"] == "received"
        assert receive(first, 289, 3, {"caption": "Фото", "photo": [{"file_id": "photo"}]})["editor"] == "received"
        updated = {"text": "Текст\n\nЖирный", "entities": [{"type": "bold", "offset": 7, "length": 6}]}
        assert receive(first, 288, 4, updated, edited=True)["editor"] == "received"
        assert receive(first, 288, 5, {"text": "Чужой"}, trusted=False)["editor"] == "unauthenticated"
        assert receive(first, 288, 1, {"text": "Старый"})["editor"] == "duplicate"
        assert session.scalar(select(func.count()).select_from(ContentItem)) == 0
        assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0
    assert client.get(url, params={"channel_id": first}).status_code in (401, 403)
    assert client.get(url, params={"channel_id": "-10012"}, auth=auth).status_code == 404
    assert client.get(url, params={"channel_id": first}, auth=auth).json()["source"]["caption"] == "Фото"
    data = client.get(url, params={"channel_id": first, "message_id": 288}, auth=auth).json()
    assert data["revision"] == 4 and data["source"]["text"] == updated["text"]
    assert data["source"]["entities"] == updated["entities"]
    assert client.get(url, params={"channel_id": second}, auth=auth).json()["source"]["text"] == "Другой"


def test_main_channel_history_and_search(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'archive.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main.settings, "telegram_channel_id", "@Fitness_Talks")
    monkeypatch.setattr(main.settings, "admin_username", "pilot")
    monkeypatch.setattr(main.settings, "admin_password", "local")
    monkeypatch.setattr(main, "process_cross_messenger_telegram_update", lambda *args: {"ok": True})

    def database():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, get_db, database)
    client = TestClient(main.app)
    url = "/bot-api/editor-pilot/channel"
    auth = ("pilot", "local")
    with Session(engine) as session:
        session.add(BotInstance(code="test", username="test", display_name="Test", token_env_name="TEST"))
        snapshot = {"channel_id": channel_archive.CHANNEL, "observed_at": "2026-12-27T09:00:00+03:00",
                    "items": [{"message_id": 258, "url": "https://t.me/Fitness_Talks/258", "text": "Раньше"}]}
        assert channel_archive.import_snapshot(session, snapshot) == 1
        assert channel_archive.import_snapshot(session, snapshot) == 0
        session.commit()
        for revision, text, trusted, channel in [
            (10, "Старый", True, channel_archive.CHANNEL),
            (12, "Новый", True, channel_archive.CHANNEL),
            (12, "Повтор", True, channel_archive.CHANNEL),
            (11, "Опоздавший", True, channel_archive.CHANNEL),
            (2, "После паузы", True, channel_archive.CHANNEL),
            (13, "Чужой", True, "-10011"),
            (14, "Подделка", False, channel_archive.CHANNEL),
        ]:
            post = {"chat": {"id": int(channel)}, "message_id": 258, "caption": text,
                    "edit_date": 200 if revision == 2 else 100,
                    "caption_entities": [{"type": "text_link", "offset": 0, "length": 2, "url": "https://example.test"}],
                    "photo": [{"file_id": "photo"}], "reply_markup": {"inline_keyboard": [[{"text": "Кнопка", "url": "https://example.test/one"}]]}}
            main.process_update({"update_id": revision, "edited_channel_post": post}, session,
                                telegram_source_trusted=trusted)
    assert client.get(url).status_code in (401, 403)
    result = client.get(url, params={"message_id": 258}, auth=auth).json()
    assert result["source"]["caption"] == "После паузы"
    assert result["source"]["photo"] == [{"file_id": "photo"}]
    assert [entry["revision"] for entry in result["history"]] == [2, 12, 11, 10, 0]
    assert client.get(url, params={"message_id": 258, "revision": 0}, auth=auth).json()["origin"] == "public_snapshot"
    assert client.get(url, params={"q": "КНОПКА"}, auth=auth).json()["items"][0]["message_id"] == 258
    assert client.get(url, params={"q": "Старый"}, auth=auth).json()["items"] == []
    assert client.get(url, params={"message_id": 999}, auth=auth).status_code == 404


def test_refresh_preserves_public_history_and_telegram_priority(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'refresh.sqlite'}")
    Base.metadata.create_all(engine)
    snapshot = {"channel_id": channel_archive.CHANNEL, "observed_at": "2026-12-27T09:00:00+03:00",
                "items": [{"message_id": 265, "url": "https://t.me/Fitness_Talks/265", "text": "Раньше"}]}
    with Session(engine) as session:
        assert channel_archive.import_snapshot(session, snapshot) == 1
        session.commit()
        snapshot["observed_at"] = "2026-12-28T09:00:00+03:00"
        snapshot["items"][0]["text"] = "Позже"
        assert channel_archive.import_snapshot(session, snapshot, refresh=True) == 1
        session.rollback()
        assert channel_archive.read(session, 265, None)["revision"] == 0
        assert channel_archive.import_snapshot(session, snapshot, refresh=True) == 1
        session.commit()
        assert channel_archive.import_snapshot(session, snapshot, refresh=True) == 0
        assert channel_archive.read(session, 265, 0)["source"]["text"] == "Раньше"
        assert channel_archive.read(session, 265, -1)["origin"] == "public_snapshot"
        assert channel_archive.search(session, "Позже", None, 10)["items"][0]["revision"] == -1
        assert channel_archive.search(session, "Раньше", None, 10)["items"] == []
        snapshot["observed_at"] = "2026-12-26T09:00:00+03:00"
        snapshot["items"][0]["text"] = "Старая копия"
        assert channel_archive.import_snapshot(session, snapshot, refresh=True) == 0
        channel_archive.observe(session, {"update_id": 2, "edited_channel_post": {
            "message_id": 265, "chat": {"id": channel_archive.CHANNEL}, "text": "Из Telegram"
        }}, channel_archive.CHANNEL)
        snapshot["observed_at"] = "2026-12-29T09:00:00+03:00"
        assert channel_archive.import_snapshot(session, snapshot, refresh=True) == 0
        assert channel_archive.read(session, 265, None)["origin"] == "telegram"


def test_pilot_webhook_preview_apply_and_rollback(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'pilot.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main.settings, "telegram_editor_channel_id", "-10011")
    monkeypatch.setattr(main.settings, "telegram_webhook_secret", "pilot-secret")
    monkeypatch.setattr(main.settings, "max_bot_username", "pilot_bot")
    monkeypatch.setattr(main.settings, "admin_username", "pilot")
    monkeypatch.setattr(main.settings, "admin_password", "pilot-password")

    def get_test_db():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, get_db, get_test_db)
    client = TestClient(main.app)
    auth = ("pilot", "pilot-password")
    api = "/bot-api/editor-pilot"
    headers = {"X-Telegram-Bot-Api-Secret-Token": "pilot-secret"}

    def publish(update_id, text, *, edited=False, entities=None, message_id=11):
        return client.post("/telegram/webhook", headers=headers, json={
            "update_id": update_id, "edited_channel_post" if edited else "channel_post": {
                "message_id": message_id, "chat": {"id": -10011, "username": "pilot_editor"}, "text": text, "entities": entities or [],
            },
        })

    unrelated = {"update_id": 100, "channel_post": {"message_id": 99, "chat": {"id": -10012}, "text": "Чужой пост"}}
    with Session(engine) as session:
        assert editor_pilot.receive(session, unrelated, "-10011", trusted=True) is None
        assert session.get(editor_pilot.PilotPost, ("-10012", 99)) is None
    assert client.post("/telegram/webhook", json=unrelated).status_code == 403
    assert client.get(api).status_code in {401, 403}
    assert client.get("/bot/editor", auth=auth).status_code == 200
    assert publish(101, "✨ Тест", entities=[{"type": "bold", "offset": 2, "length": 4}]).json()["editor"] == "received"
    for link in ("https://t.me/c/11/11", "https://t.me/s/Pilot_Editor/11?single"):
        result = client.get(api + "/preview-link", params={"url": link}, auth=auth)
        assert result.json()["variants"]["telegram"] == "✨ <b>Тест</b>"
    for link in ("https://t.me/c/12/11", "https://t.me/other_channel/11", "https://example.com/11"):
        assert client.get(api + "/preview-link", params={"url": link}, auth=auth).status_code == 422
    assert client.get(api + "/preview-link", params={"url": "https://t.me/c/11/12"}, auth=auth).status_code == 404
    assert client.put(api + "?step=2&revision=0&message_id=11&source_revision=101", auth=auth).status_code == 409
    assert client.get(api + "/preview/11", auth=auth).json()["variants"]["telegram"] == "✨ <b>Тест</b>"
    assert publish(102, "https://t.me/other_channel", edited=True,
                   entities=[{"type": "url", "offset": 0, "length": 26}]).status_code == 200
    assert client.put(api + "?revision=0&message_id=11&source_revision=101", auth=auth).status_code == 409
    assert client.get(api + "/preview/11", auth=auth).json()["errors"]
    assert client.put(api + "?revision=0&message_id=11&source_revision=102", auth=auth).status_code == 422
    known_link = "https://t.me/Fitness_Talks_bot?start=test&utm_source=pikabu"
    assert publish(103, known_link, edited=True, entities=[{"type": "url", "offset": 0, "length": len(known_link)}]).status_code == 200
    converted = client.get(api + "/preview/11", auth=auth).json()
    assert not converted["errors"]
    assert 'href="https://max.ru/pilot_bot?start=test&amp;utm_source=pikabu"' in converted["variants"]["max"]
    assert main._pilot_max_adapter()._platform_text(converted["variants"]["max"]) == converted["variants"]["max"]
    assert publish(104, "Первая версия", edited=True).status_code == 200
    assert client.put(api + "?revision=0&message_id=11&source_revision=104", auth=auth).status_code == 200
    assert publish(105, "Правка из Telegram", edited=True).status_code == 200
    feed = client.get(api, auth=auth).json()["steps"]
    assert feed == [
        {"position": 1, "name": "Старт", "ready": True, "excerpt": "Первая версия"},
        {"position": 2, "name": "Продолжение", "ready": False, "excerpt": ""},
    ]
    assert publish(103, "Старая правка", edited=True).json()["editor"] == "duplicate"
    assert client.put(api + "?revision=1&message_id=11&source_revision=105", auth=auth).status_code == 200
    rolled_back = client.put(api + "?revision=2", auth=auth)
    assert rolled_back.json()["active"]["variants"] == {"telegram": "Первая версия", "max": "Первая версия"}
    assert publish(106, "Продолжение", message_id=12).status_code == 200
    assert client.put(api + "?step=2&revision=0&message_id=12&source_revision=106", auth=auth).status_code == 200
    assert client.get(api + "?step=1", auth=auth).json()["active"]["message_id"] == 11
    assert client.get(api + "?step=2", auth=auth).json()["active"]["message_id"] == 12
    assert client.put(api + "/name?step=2", auth=auth, json={"name": "  Дать задание  "}).json() == {"name": "Дать задание"}
    assert client.put(api + "/name?step=1", auth=auth, json={"name": "   "}).status_code == 422
    assert client.get(api + "?step=1", auth=auth).json()["names"] == {"1": "Старт", "2": "Дать задание"}
    with Session(engine) as session:
        assert session.scalars(select(SequenceStep.label).where(SequenceStep.position == 2)).all() == ["Дать задание"] * 2

    def serve_public():
        class Reply(httpx.Response):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

        body = 'Публичный пост <b>Бобовые</b><br/><a href="/Fitness_Talks_bot?start=beans&amp;utm_source=tg">Ссылка</a>'
        html = f'<div class="tgme_widget_message" data-post="Fitness_Talks/259"><div class="js-message_text">{body}</div></div>'

        def stream(method, url, **kwargs):
            assert url == "https://t.me/fitness_talks/259"
            assert kwargs["follow_redirects"] is False
            return Reply(200, text=html, request=httpx.Request(method, url))
        return stream

    monkeypatch.setattr(editor_pilot.httpx, "stream", serve_public())
    public = client.get(api + "/preview-link", params={"url": "https://t.me/Fitness_Talks/259"}, auth=auth).json()
    assert public["public_post"]
    assert not public["errors"]
    assert '<b>Бобовые</b>' in public["variants"]["telegram"]
    assert 'https://max.ru/pilot_bot?start=beans&amp;utm_source=tg' in public["variants"]["max"]
    assert client.put(api, auth=auth, params={
        "step": 2, "revision": 1, "message_id": 259, "public_post": True, "source_revision": public["source_revision"] + 1,
    }).status_code == 409

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0
        assert session.scalars(select(ContentItem.body_source).order_by(ContentItem.code)).all() == ["Первая версия", "Продолжение", "Первая версия", "Продолжение"]


        delivered = {"telegram": [], "max": []}

        def capture(request):
            data = json.loads(request.content)
            if request.url.host == "api.telegram.org":
                delivered["telegram"].append(data["text"])
                return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
            assert request.url.host == "platform-api2.max.ru"
            delivered["max"].append(data["text"])
            return httpx.Response(200, json={"message": {"body": {"mid": "max-test"}}})

        transport = httpx.MockTransport(capture)
        for platform, sender in (
            ("telegram", TelegramClient("fixture", transport=transport)),
            ("max", MaxClient("fixture", transport=transport)),
        ):
            bot = BotInstance(code=platform, username=platform, display_name=platform, token_env_name="TEST")
            session.add(bot)
            session.flush()
            contact = Contact(bot_instance_id=bot.id, telegram_user_id="101", chat_id="101")
            session.add(contact)
            session.commit()
            run = start_run(session, contact.id, "editor_pilot_" + platform)
            advance_run(session, run, sender)

        assert delivered == {"telegram": ["Первая версия", "Продолжение"], "max": ["Первая версия", "Продолжение"]}


def test_pilot_media_upload_editorial_album_preview_publish_and_delivery(tmp_path, monkeypatch):
    from base64 import b64decode

    engine = make_engine(f"sqlite:///{tmp_path / 'media.sqlite'}")
    Base.metadata.create_all(engine)
    for name, value in {
        "telegram_editor_channel_id": "-10011",
        "admin_username": "pilot", "admin_password": "local",
        "media_root": str(tmp_path),
    }.items():
        monkeypatch.setattr(main.settings, name, value)

    def get_test_db():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, get_db, get_test_db)
    png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jgZkAAAAASUVORK5CYII=")
    mp4_header = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isom"
    api = "/bot-api/editor-pilot"
    auth = ("pilot", "local")
    web = TestClient(main.app)
    assert web.get(api + "/media/invalid").status_code == 401
    assert web.post(api + "/media", auth=auth, files=[("files", ("fake.png", b"no"))]).status_code == 422
    staged = web.post(api + "/media", auth=auth, files=[
        ("files", ("photo.png", png)), ("files", ("clip.mp4", mp4_header)),
    ]).json()["keys"]
    assert web.get(f"{api}/media/{staged[0]}", auth=auth).content == png

    def fake_download(request):
        if request.url.path.endswith("/getFile"):
            source = json.loads(request.content)["file_id"]
            if source == "large-video":
                return httpx.Response(400, json={"ok": False, "description": "Bad Request: file is too big"})
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "media/" + source}})
        assert request.url.host == "api.telegram.org"
        filename = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, content=png if filename.startswith("photo") else mp4_header)

    monkeypatch.setattr(main, "client", lambda: TelegramClient("fixture", transport=httpx.MockTransport(fake_download)))
    sources = {
        11: {"caption": "Фото", "photo": [{"file_id": "photo"}]},
        12: {"caption": "Видео", "video": {"file_id": "video"}},
        13: {"caption": "Галерея " + "а" * 1100, "media_group_id": "album", "video": {"file_id": "video"}},
        14: {"media_group_id": "album", "photo": [{"file_id": "photo"}]},
        15: {"caption": "Большое видео", "video": {"file_id": "large-video"}},
        16: {"caption": "Фото 1 и 2", "media_group_id": "photos", "photo": [{"file_id": "photo-first"}]},
        17: {"media_group_id": "photos", "photo": [{"file_id": "photo-second"}]},
        18: {"video_note": {"file_id": "circle"}},
    }
    with Session(engine) as session:
        for message_id in (14, 17, 11, 12, 13, 15, 16, 18):
            record = editor_pilot.PilotPost(channel_id="-10011", message_id=message_id,
                                           revision=100 if message_id == 11 else message_id,
                                           source={**sources[message_id], "chat": {"id": -10011}})
            session.add(record)
        session.commit()

    posts = web.get(api, auth=auth).json()["posts"]
    assert [post["message_id"] for post in posts] == [18, 16, 15, 13, 12, 11]
    assert posts[1] == {"message_id": 16, "url": "https://t.me/c/11/16", "text": "Фото 1 и 2"}

    circle = web.get(api + "/preview/18", auth=auth).json()
    assert not circle["errors"] and circle["variants"] == {"telegram": "", "max": ""}
    assert [entry["kind"] for entry in circle["media"]] == ["video_note"]
    replacement = web.get(api + "/preview-link", auth=auth, params={
        "url": "https://t.me/c/11/18", "media_key": staged[1],
    }).json()
    assert replacement["errors"] and not replacement["media"]

    partial = web.get(api + "/preview-link", auth=auth, params={
        "url": "https://t.me/c/11/13", "media_key": staged[0],
    }).json()
    assert partial["needs_originals"] and any("Не хватает видео" in error for error in partial["errors"])

    failure = web.get(api + "/preview/15", auth=auth).json()
    assert failure["needs_originals"] and any("20 МБ" in error and "48 МБ" in error for error in failure["errors"])
    clip = mp4_header.ljust(26_239_159, b"\x00")
    upload = web.post(api + "/media", auth=auth, files=[("files", ("large.mp4", clip))])
    assert upload.status_code == 200
    large_key, = upload.json()["keys"]
    manual = web.get(api + "/preview-link", auth=auth, params={"url": "https://t.me/c/11/15", "media_key": large_key}).json()
    assert not manual["errors"] and manual["media"] == [{"kind": "video", "key": large_key}]
    assert web.get(f"{api}/media/{large_key}", auth=auth).content == clip

    photos = web.get(api + "/preview/17", auth=auth).json()
    assert not photos["errors"] and photos["variants"]["telegram"] == "Фото 1 и 2"
    assert [entry["kind"] for entry in photos["media"]] == ["photo", "photo"]

    def timeout(_request):
        raise httpx.ReadTimeout("getFile unavailable")

    auto_sender = main.client
    monkeypatch.setattr(main, "client", lambda: TelegramClient("fixture", transport=httpx.MockTransport(timeout)))
    fallback = web.get(api + "/preview/11", auth=auth).json()
    assert fallback["needs_originals"] and fallback["variants"]["telegram"] == "Фото"
    monkeypatch.setattr(main, "client", auto_sender)

    def apply(message_id, step, revision):
        draft = web.get(f"{api}/preview/{message_id}", auth=auth).json()
        assert not draft["errors"]
        assert all("path" not in entry for entry in draft["media"])
        result = web.put(api, auth=auth, params={
            "step": step, "revision": revision, "message_id": message_id, "source_revision": draft["source_revision"],
        })
        assert result.status_code == 200, result.text
        return [entry["kind"] for entry in result.json()["active"]["media"]]

    assert apply(11, 1, 0) == ["photo"]
    assert apply(12, 2, 0) == ["video"]
    assert apply(14, 2, 1) == ["video", "photo"]
    rolled_back = web.put(api, auth=auth, params={"step": 2, "revision": 2})
    assert [entry["kind"] for entry in rolled_back.json()["active"]["media"]] == ["video"]
    assert apply(13, 2, 3) == ["video", "photo"]

    operations = []
    def capture(request):
        method = request.url.path.rsplit("/", 1)[-1]
        operations.append(method)
        if method == "sendMediaGroup":
            assert request.content.index(b'"type": "video"') < request.content.index(b'"type": "photo"')
            assert b'"caption"' not in request.content
            return httpx.Response(200, json={"ok": True, "result": [{"message_id": 21}, {"message_id": 22}]})
        if method in {"sendPhoto", "sendMessage", "sendVideoNote"}:
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 23}})
        if method == "uploads":
            return httpx.Response(200, json={"url": "https://uploads.example.net/media"})
        if method == "media":
            return httpx.Response(200, json={"token": "token"})
        assert method == "messages"
        payload = json.loads(request.content)
        operations.append([entry["type"] for entry in payload["attachments"]])
        return httpx.Response(200, json={"message": {"body": {"mid": "max-test"}}})

    transport = httpx.MockTransport(capture)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0
        for platform, sender in (
            ("telegram", TelegramClient("fixture", transport=transport)),
            ("max", MaxClient("fixture", transport=transport)),
        ):
            bot = BotInstance(code=platform, username=platform, display_name=platform, token_env_name="TEST")
            session.add(bot)
            session.flush()
            contact = Contact(bot_instance_id=bot.id, telegram_user_id="102", chat_id="102")
            session.add(contact)
            session.commit()
            run = start_run(session, contact.id, "editor_pilot_" + platform)
            advance_run(session, run, sender)
            assert run.status == "completed", run.last_error

    assert operations[:3] == ["sendPhoto", "sendMediaGroup", "sendMessage"]
    assert [op for op in operations if isinstance(op, list)] == [["image"], ["video", "image"]]
    assert apply(18, 1, 1) == ["video_note"]
    operations.clear()
    with Session(engine) as session:
        for platform, sender in (
            ("telegram", TelegramClient("fixture", transport=transport)),
            ("max", MaxClient("fixture", transport=transport)),
        ):
            content, step = session.execute(select(ContentItem, SequenceStep).join(
                SequenceStep, SequenceStep.content_item_id == ContentItem.id,
            ).where(ContentItem.code == "tpl_editor_pilot_" + platform)).one()
            sender.send_content("102", content, step.configuration)
    assert operations[0] == "sendVideoNote"
    assert operations[-1] == ["video"]


def test_telegram_media_retry_sends_saved_caption_after_editor_changes_attachment(tmp_path, monkeypatch):
    from types import SimpleNamespace

    sender = TelegramClient("fixture")
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"fixture")
    caption = "а" * 1100
    config = {"editor_media": [{"kind": "photo", "path": str(photo)}]}
    sent = []

    def upload(*args, **kwargs):
        sent.append("photo")
        return {"message_id": 7}

    def send_text(chat_id, text, *, configuration):
        assert configuration["media_message_id"] == "7"
        sent.append(text)
        if len(sent) == 2:
            raise httpx.ReadTimeout("text delivery timed out")
        return "8"

    monkeypatch.setattr(sender, "upload", upload)
    monkeypatch.setattr(sender, "send_html_message", send_text)
    initial = SimpleNamespace(body_source=caption, media_kind="photo", media_path=str(photo), telegram_file_id=None)
    with pytest.raises(httpx.ReadTimeout):
        sender.send_content("42", initial, config)

    changed = SimpleNamespace(body_source="Новая редакция", media_kind=None, media_path=None, telegram_file_id=None)
    retry = {field: config[field] for field in ("media_message_id", "editor_caption")}
    assert sender.send_content("42", changed, retry) == "8"
    assert sent == ["photo", caption, caption]


def test_pilot_open_public_link_uses_read_only_bot_and_originals(tmp_path, monkeypatch):
    from base64 import b64decode
    from types import SimpleNamespace
    from telethon.tl.types import MessageEntityBold, MessageEntityCustomEmoji
    from app import editor_channel_reader

    engine = make_engine(f"sqlite:///{tmp_path / 'direct.sqlite'}")
    Base.metadata.create_all(engine)
    for name, value in {
        "telegram_editor_channel_id": "", "admin_username": "pilot", "admin_password": "local",
        "telegram_mtproto_api_id": 12345, "telegram_mtproto_api_hash": "fixture",
        "telegram_test_bot_token": "fixture-token", "media_root": str(tmp_path),
    }.items():
        monkeypatch.setattr(main.settings, name, value)

    def get_test_db():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, get_db, get_test_db)

    def message(id, group, photo=None, video=None, caption=""):
        entities = [MessageEntityBold(0, 4), MessageEntityCustomEmoji(5, 2, 1)] if caption else []
        return SimpleNamespace(id=id, grouped_id=group, message=caption, entities=entities,
                               photo=photo, video=video, gif=False, video_note=False,
                               reply_markup=None, media="png" if photo else "mp4" if video else None)

    video = message(259, 14, video=SimpleNamespace(id=10), caption="Тест 🍞")
    photo = message(260, 14, photo=SimpleNamespace(id=11))
    other = message(258, 15, photo=SimpleNamespace(id=12))
    downloads = []
    calls = []

    class FakeTelegram:
        def __init__(self, _session, api_id, api_hash, **kwargs):
            assert (api_id, api_hash) == (12345, "fixture")
            assert kwargs["receive_updates"] is False

        async def start(self, *, bot_token):
            assert bot_token == "fixture-token"

        async def get_input_entity(self, channel):
            assert channel == "fitness_talks"
            return "owner-channel"

        async def get_messages(self, entity, *, ids):
            assert entity == "owner-channel"
            calls.append(ids)
            if isinstance(ids, int):
                assert ids == 260
                return photo
            return [other, photo, None, video]

        async def iter_download(self, media):
            downloads.append(media)
            if media == "png":
                yield b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jgZkAAAAASUVORK5CYII=")
            else:
                yield b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isom"

        async def disconnect(self):
            pass

    def unexpected_web_read(_id):
        raise AssertionError("A configured MTProto reader must not use the widget")

    monkeypatch.setattr(editor_channel_reader, "TelegramClient", FakeTelegram)
    monkeypatch.setattr(editor_pilot, "read_public_post", unexpected_web_read)
    web = TestClient(main.app)
    auth = ("pilot", "local")
    api = "/bot-api/editor-pilot"
    result = web.get(api + "/preview-link", auth=auth, params={"url": "https://t.me/Fitness_Talks/260"})
    assert result.status_code == 200, result.text
    preview = result.json()
    assert preview["errors"] == []
    assert preview["variants"]["telegram"] == "<b>Тест</b> 🍞"
    assert [entry["kind"] for entry in preview["media"]] == ["video", "photo"]

    result = web.put(api, auth=auth, params={
        "message_id": 260, "revision": 0, "source_revision": preview["source_revision"], "public_post": True,
    })
    assert result.status_code == 200, result.text
    assert result.json()["active"]["media"] == preview["media"]
    assert downloads == ["mp4", "png"]
    assert calls[0] == 260 and len(calls[1]) == 41
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0


def test_editor_formats_mentions_and_plain_web_addresses():
    text = "@FitnessSergey похудение-это-есть.рф"
    result = editor_pilot.preview(editor_pilot.PilotPost(message_id=7, channel_id="-10011", revision=1,
        source={"text": text, "entities": [
            {"type": "mention", "offset": 0, "length": len("@FitnessSergey")},
            {"type": "url", "offset": len("@FitnessSergey "), "length": len("похудение-это-есть.рф")},
        ]}), MaxClient(""))
    assert not result["errors"]
    assert 'href="https://t.me/FitnessSergey"' in result["variants"]["telegram"]
    assert 'href="https://похудение-это-есть.рф"' in result["variants"]["telegram"]
    assert 'href="https://max.ru/' in result["variants"]["max"]


def test_editor_creates_independent_named_draft_chains_and_appends_posts(tmp_path, monkeypatch):
    from app.models import Sequence, SequenceVersion

    engine = make_engine(f"sqlite:///{tmp_path / 'chains.sqlite'}")
    Base.metadata.create_all(engine)
    for name, value in {
        "telegram_editor_channel_id": "-10011", "admin_username": "pilot", "admin_password": "local",
        "media_root": str(tmp_path),
    }.items():
        monkeypatch.setattr(main.settings, name, value)

    def get_test_db():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(main.app.dependency_overrides, get_db, get_test_db)
    with Session(engine) as session:
        live = Sequence(code="already_live", name="Действующая цепочка", status="published")
        session.add(live)
        session.flush()
        version = SequenceVersion(sequence_id=live.id, version_no=1, status="published")
        session.add(version)
        session.flush()
        session.add(SequenceStep(sequence_version_id=version.id, step_key="wait", position=1,
                                 kind="DELAY", label="Пауза", delay_seconds=60))
        for i in range(1, 4):
            session.add(editor_pilot.PilotPost(channel_id="-10011", message_id=i, revision=i,
                                               source={"text": f"Пост {i}\nОписание"}))
        session.commit()

    web = TestClient(main.app)
    api = "/bot-api/editor-pilot"
    auth = ("pilot", "local")
    assert web.post(api + "/chains", json={"name": "Посторонний"}).status_code == 401
    first = web.post(api + "/chains", json={"name": "Интенсив"}, auth=auth).json()["code"]
    second = web.post(api + "/chains", json={"name": "Знакомство"}, auth=auth).json()["code"]
    assert first != second

    def append(chain, message_id, name=""):
        return web.put(api, auth=auth, params={
            "chain": chain, "step": 0, "name": name, "revision": 0,
            "message_id": message_id, "source_revision": message_id,
        })

    assert web.get(api, auth=auth, params={"chain": first, "step": 0}).json()["steps"] == []
    assert append("pilot", 1).status_code == 409
    for position in range(1, 4):
        result = append(first, position)
        assert result.status_code == 200, result.text
        assert result.json()["position"] == position
    assert append(second, 2, "Отдельный пост").json()["position"] == 1
    assert web.get(api, auth=auth, params={"chain": second, "step": 3}).status_code == 404
    assert web.put(api + f"/chains/{first}", auth=auth, json={"name": "Вход в интенсив"}).status_code == 200
    assert web.put(api + "/name", auth=auth, params={"chain": first, "step": 2},
                   json={"name": "Второй пост"}).status_code == 200
    selected = web.get(api, auth=auth, params={"chain": first, "step": 2}).json()
    assert [step["name"] for step in selected["steps"]] == ["Пост 1", "Второй пост", "Пост 3"]
    assert selected["active"]["message_id"] == 2
    assert selected["source_url"] == "https://t.me/c/11/2"
    assert selected["chains"][0]["name"] == "Тестовая воронка"

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0
        assert sorted(session.scalars(select(SequenceVersion.status))) == ["draft"] * 4 + ["published"]
        codes = set(session.scalars(select(Sequence.code)))
        assert codes == {f"editor_pilot_{chain}_{platform}"
                         for chain in (first, second) for platform in ("telegram", "max")} | {"already_live"}
        version = session.scalar(select(SequenceVersion).join(Sequence).where(
            Sequence.code == f"editor_pilot_{first}_telegram",
        ))
        version.status = "published"
        session.commit()

    assert append(first, 1).status_code == 409
    unchanged = web.get(api, auth=auth, params={"chain": first, "step": 2}).json()
    assert len(unchanged["steps"]) == 3
