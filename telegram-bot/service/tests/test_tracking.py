from __future__ import annotations

from urllib.parse import parse_qs, urlparse
import pytest

from admin_test_client import authenticated_admin_client
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.main as main_module
from app.database import Base, get_db, make_engine
from app.main import app
from app.models import Contact, CrmMessengerAccount, CrmTag, CrmUserTag, SequenceRun, TrackingEvent, TrackingLinkAlias
from app.seed import seed_defaults


class FakeTelegram:
    def __init__(self):
        self.sent = []
        self.menu_apps = []
        self.reset_menu_buttons = []

    def send_content(self, chat_id, content, configuration):
        self.sent.append((chat_id, getattr(content, "code", None) or content.body_source))
        return str(len(self.sent))

    def set_chat_menu_web_app(self, chat_id, text, url):
        self.menu_apps.append((chat_id, text, url))

    def reset_chat_menu_button(self, chat_id):
        self.reset_menu_buttons.append(chat_id)


def make_client(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'tracking.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_defaults(session, "TetrisgfgfgfBot")
        session.add(CrmTag(code="pikabu", name="Пикабу", category="source", status="active"))
        session.add(CrmTag(code="post_speed", name="Пост - Скорость похудения", category="content", status="active"))
        session.commit()

    def db_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = db_override
    monkeypatch.setattr(main_module, "client", lambda: FakeTelegram())
    monkeypatch.setattr(main_module.settings, "telegram_test_bot_username", "TetrisgfgfgfBot")
    monkeypatch.setattr(main_module.settings, "telegram_public_base_url", "https://go.example.test")
    return TestClient(app), authenticated_admin_client(monkeypatch), engine


def start_update(update_id: int, telegram_id: int, payload: str = "") -> dict:
    text = "/start" + (f" {payload}" if payload else "")
    return {"update_id": update_id, "message": {"from": {"id": telegram_id, "first_name": "Test"}, "chat": {"id": telegram_id}, "text": text}}


def test_channel_post_observation_records_proposals_without_sending(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "telegram_channel_id", "@Fitness_Talks")
    url = "https://похудение-это-есть.рф/blog/test?from=tg"
    update = {"update_id": 771, "channel_post": {
        "message_id": 9999, "chat": {"username": "Fitness_Talks"}, "caption": "🍯 " + url,
        "caption_entities": [{"type": "url", "offset": 3, "length": len(url)},
                             {"type": "text_link", "url": "https://t.me/Fitness_Talks_bot?start=BBBJR"},
                             {"type": "text_link", "url": "https://t.me/Fitness_Talks/260"}]}}
    with Session(engine) as session:
        main_module.process_update(update, session)
        main_module.process_update(update, session)
        event = session.execute(select(TrackingEvent).where(TrackingEvent.event_type == "channel_post_observed")).scalar_one()
        assert event.metadata_json["proposed_links"] == [
            "https://похудение-это-есть.рф/blog/test?utm_source=tg&utm_medium=ch&utm_content=9999",
            "https://t.me/Fitness_Talks_bot?start=T9999"]


def test_first_touch_assigns_tags_once_and_unknown_code_is_safe(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    tags = admin.get("/bot-api/tags").json()
    pikabu = next(tag for tag in tags if tag["name"] == "Пикабу")
    created = admin.post("/bot-api/link-rules", json={"name": "Главная Пикабу", "tag_ids": [pikabu["id"]]}).json()
    token = created["aliases"][0]["token"]
    assert created["url"] == f"https://t.me/TetrisgfgfgfBot?start={token}"
    assert created["aliases"][0]["go_url"] == f"https://go.example.test/{token}"

    assert client.post("/telegram/webhook", json=start_update(1, 501, token)).status_code == 200
    assert client.post("/telegram/webhook", json=start_update(2, 501, token)).status_code == 200
    assert client.post("/telegram/webhook", json=start_update(3, 502, "unknown-old-code")).status_code == 200

    with Session(engine) as session:
        first_account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "501"))
        second_account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "502"))
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == first_account.user_id)) == 1
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == second_account.user_id)) == 0
        event_types = list(session.scalars(
            select(TrackingEvent.event_type)
            .where(
                TrackingEvent.telegram_user_id == "501",
                TrackingEvent.event_type.like("start_%"),
            )
            .order_by(TrackingEvent.occurred_at)
        ))
        assert event_types == ["start_first", "start_repeat"]
        assert session.scalar(select(TrackingEvent.event_type).where(TrackingEvent.telegram_user_id == "502")) == "start_unknown"
    app.dependency_overrides.clear()


def test_maintenance_preserves_first_touch_without_marking_welcome_seen(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "telegram_maintenance_mode", True)
    monkeypatch.setattr(main_module.settings, "telegram_maintenance_allowed_user_ids", "42")
    pikabu = next(tag for tag in admin.get("/bot-api/tags").json() if tag["name"] == "Пикабу")
    created = admin.post("/bot-api/link-rules", json={"name": "Пикабу во время ремонта", "tag_ids": [pikabu["id"]]}).json()
    token = created["aliases"][0]["token"]

    assert client.post("/telegram/webhook", json=start_update(4, 503, token)).json() == {"ok": True, "maintenance": True}

    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "503"))
        contact = session.scalar(select(Contact).where(Contact.telegram_user_id == "503"))
        assert account.main_scenario_seen_at is None
        assert contact.first_source_token == token
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == account.user_id)) == 1
        assert session.scalar(select(func.count(SequenceRun.id)).where(SequenceRun.contact_id == contact.id)) == 0
        maintenance = session.scalar(select(TrackingEvent).where(TrackingEvent.contact_id == contact.id, TrackingEvent.event_type == "maintenance_contact"))
        assert maintenance.metadata_json["has_masterclass"] is False
        assert maintenance.metadata_json["tracking_link_id"] == created["id"]
        start_maintenance = session.scalar(select(TrackingEvent).where(
            TrackingEvent.contact_id == contact.id,
            TrackingEvent.event_type == "start_maintenance",
        ))
        assert start_maintenance.metadata_json["is_first_bot_visit"] is True

    assert client.post("/telegram/webhook", json=start_update(5, 503, token)).json() == {
        "ok": True,
        "maintenance": True,
    }
    with Session(engine) as session:
        maintenance_starts = session.scalars(select(TrackingEvent).where(
            TrackingEvent.telegram_user_id == "503",
            TrackingEvent.event_type == "start_maintenance",
        )).all()
        assert len(maintenance_starts) == 2
        assert sum(
            event.metadata_json["is_first_bot_visit"] is True
            for event in maintenance_starts
        ) == 1

    monkeypatch.setattr(main_module.settings, "telegram_maintenance_mode", False)
    assert client.post("/telegram/webhook", json=start_update(6, 503)).json() == {"ok": True}
    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "503"))
        contact = session.scalar(select(Contact).where(Contact.telegram_user_id == "503"))
        assert account.main_scenario_seen_at is not None
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == account.user_id)) == 1
        assert session.scalar(select(func.count(SequenceRun.id)).where(SequenceRun.contact_id == contact.id)) == 1

    graph = admin.get("/bot-api/map?module_code=start_attribution").json()
    positions = {node["id"]: node["position"] for node in graph["nodes"]}
    assert positions["attribution"] < positions["purchase_fact"] < positions["maintenance_gate"] < positions["has_masterclass"]
    complete = next(node for node in graph["nodes"] if node["id"] == "send_complete")
    assert complete["label"] == "Отправить оглавление завершённого интенсива"
    app.dependency_overrides.clear()


def test_go_utm_session_uses_only_saved_exact_mapping_and_v_is_web_only(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    tags = admin.get("/bot-api/tags").json()
    post_tag = next(tag for tag in tags if tag["name"] == "Пост - Скорость похудения")
    created = admin.post("/bot-api/link-rules", json={"name": "Статья про скорость"}).json()
    token = created["aliases"][0]["token"]
    admin.post("/bot-api/utm/rules", json={"parameter_name": "utm_content", "raw_value": "speed", "tag_id": post_tag["id"]})

    redirect = client.get(
        f"/go/{token}?utm_content=speed&utm_source=raw-source&YCLID=123456789&gclid=discard-me",
        follow_redirects=False,
    )
    assert redirect.status_code == 307
    payload = parse_qs(urlparse(redirect.headers["location"]).query)["start"][0]
    assert payload.startswith("U")
    assert client.post("/telegram/webhook", json=start_update(10, 601, payload)).status_code == 200
    warning = client.get(f"/go/{token}V", follow_redirects=False)
    assert warning.status_code == 200
    assert "Перед переходом в Telegram" in warning.text
    assert client.post("/telegram/webhook", json=start_update(11, 602, f"{token}V")).status_code == 200

    with Session(engine) as session:
        mapped = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "601"))
        direct_v = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "602"))
        mapped_names = list(session.scalars(select(CrmTag.name).join(CrmUserTag, CrmUserTag.tag_id == CrmTag.id).where(CrmUserTag.user_id == mapped.user_id)))
        assert mapped_names == ["Пост - Скорость похудения"]
        web_click = session.scalar(select(TrackingEvent).where(TrackingEvent.tracking_link_id == created["id"], TrackingEvent.event_type == "web_click"))
        start = session.scalar(select(TrackingEvent).where(TrackingEvent.telegram_user_id == "601", TrackingEvent.event_type == "start_first"))
        expected_query = {"utm_content": "speed", "utm_source": "raw-source", "yclid": "123456789"}
        assert web_click.metadata_json["raw_query"] == expected_query
        assert start.metadata_json["raw_query"] == expected_query
        assert session.scalar(select(func.count(CrmUserTag.id)).where(CrmUserTag.user_id == direct_v.user_id)) == 0
        assert session.scalar(select(TrackingEvent.event_type).where(TrackingEvent.telegram_user_id == "602")) == "start_unknown"
    app.dependency_overrides.clear()


def test_go_preserves_yclid_without_utm_parameters(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    created = admin.post("/bot-api/link-rules", json={"name": "Яндекс без UTM"}).json()
    token = created["aliases"][0]["token"]

    redirect = client.get(f"/go/{token}?yclid=987654321", follow_redirects=False)
    payload = parse_qs(urlparse(redirect.headers["location"]).query)["start"][0]

    assert payload.startswith("U")
    assert client.post("/telegram/webhook", json=start_update(12, 603, payload)).status_code == 200
    assert client.post("/telegram/webhook", json=start_update(13, 604, payload)).status_code == 200
    with Session(engine) as session:
        start = session.scalar(
            select(TrackingEvent).where(
                TrackingEvent.telegram_user_id == "603",
                TrackingEvent.event_type == "start_first",
            )
        )
        assert start.metadata_json["raw_query"] == {"yclid": "987654321"}
        replay = session.scalar(
            select(TrackingEvent).where(TrackingEvent.telegram_user_id == "604")
        )
        assert replay.event_type == "start_expired_session"
        assert replay.metadata_json["raw_query"] == {}
    app.dependency_overrides.clear()


def test_go_can_open_max_with_same_one_time_attribution_payload(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "max_bot_username", "id230409966750_bot")
    created = admin.post("/bot-api/link-rules", json={"name": "Яндекс → MAX"}).json()
    token = created["aliases"][0]["token"]

    redirect = client.get(
        f"/go/{token}?to=max&utm_source=yandex&yclid=max-click-1",
        follow_redirects=False,
    )

    assert redirect.status_code == 307
    parsed = urlparse(redirect.headers["location"])
    assert parsed.netloc == "max.ru"
    assert parsed.path == "/id230409966750_bot"
    payload = parse_qs(parsed.query)["start"][0]
    assert payload.startswith("U")
    with Session(engine) as session:
        click = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "web_click"))
        assert click.metadata_json["raw_query"] == {
            "utm_source": "yandex",
            "yclid": "max-click-1",
        }
    app.dependency_overrides.clear()


def test_public_start_link_returns_direct_telegram_u_payload_and_static_b_fallback(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    created = admin.post("/bot-api/link-rules", json={"name": "Яндекс → Telegram"}).json()
    alias = created["aliases"][0]["token"]

    response = client.post(
        "/bot/public/start-link",
        headers={"Origin": "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"},
        json={
            "messenger": "tg",
            "alias": alias,
            "landing_variant": "topics",
            "utm_source": "yandex",
            "yclid": "click-public-1",
            "browser_context": "encrypted-browser-context",
        },
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == (
        "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"
    )
    result = response.json()
    assert result["messenger"] == "tg"
    assert result["deep_link"].startswith("https://t.me/TetrisgfgfgfBot?start=U")
    assert result["fallback_url"] == f"https://t.me/TetrisgfgfgfBot?start={alias}"
    assert result["payload"].startswith("U")
    assert result["entry"] == "button"
    assert result["click_url"].endswith("/api/messaging/start-link/click")
    assert result["qr_url"].endswith(f"/q/{result['payload']}")
    assert result["expires_in_seconds"] == 604800
    assert "yclid" not in result["deep_link"]

    assert client.post(
        "/bot/public/start-link/click", json={"payload": result["payload"]}
    ).status_code == 204
    assert client.post(
        "/bot/public/start-link/click", json={"payload": result["payload"]}
    ).status_code == 204
    assert client.post("/telegram/webhook", json=start_update(14, 605, result["payload"])).status_code == 200
    with Session(engine) as session:
        prepared = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "link_prepared"))
        clicks = list(session.scalars(select(TrackingEvent).where(TrackingEvent.event_type == "landing_button_click")))
        start = session.scalar(select(TrackingEvent).where(
            TrackingEvent.telegram_user_id == "605",
            TrackingEvent.event_type == "start_first",
        ))
        assert prepared.metadata_json == {
            "raw_query": {
                "landing_variant": "topics",
                "utm_source": "yandex",
                "yclid": "click-public-1",
            },
            "path_token": alias,
            "journey_id": prepared.metadata_json["journey_id"],
            "entry": "button",
            "messenger": "tg",
            "device": "desktop",
            "browser_context": "encrypted-browser-context",
            "source_bot": "TetrisgfgfgfBot",
        }
        assert start.metadata_json["browser_context"] == "encrypted-browser-context"
        assert start.metadata_json["source_bot"] == "TetrisgfgfgfBot"
        assert len(clicks) == 1
        assert clicks[0].metadata_json["journey_id"] == prepared.metadata_json["journey_id"]
        assert start.metadata_json["raw_query"] == {
            "landing_variant": "topics",
            "utm_source": "yandex",
            "yclid": "click-public-1",
        }
        assert start.metadata_json["journey_id"] == prepared.metadata_json["journey_id"]
        assert start.metadata_json["entry"] == "button"
        assert start.metadata_json["messenger"] == "tg"
        assert start.metadata_json["device"] == "desktop"
    app.dependency_overrides.clear()


def test_public_qr_scan_is_counted_and_linked_to_real_start(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    created = admin.post("/bot-api/link-rules", json={"name": "Яндекс → Telegram QR"}).json()
    alias = created["aliases"][0]["token"]

    result = client.post(
        "/bot/public/start-link",
        headers={"User-Agent": "Mozilla/5.0 (iPhone; Mobile)"},
        json={
            "messenger": "tg",
            "entry": "qr",
            "alias": alias,
            "utm_source": "yandex",
            "utm_content": "creative-17",
        },
    ).json()
    redirect = client.get(f"/q/{result['payload']}", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == result["deep_link"]
    assert client.get(f"/q/{result['payload']}", follow_redirects=False).status_code == 307
    assert client.post(
        "/bot/public/start-link/click", json={"payload": result["payload"]}
    ).status_code == 409

    assert client.post("/telegram/webhook", json=start_update(15, 606, result["payload"])).status_code == 200
    with Session(engine) as session:
        scans = list(session.scalars(select(TrackingEvent).where(TrackingEvent.event_type == "landing_qr_scan")))
        assert len(scans) == 1
        assert scans[0].metadata_json["entry"] == "qr"
        assert scans[0].metadata_json["messenger"] == "tg"
        assert scans[0].metadata_json["device"] == "mobile"
        start = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "start_first", TrackingEvent.telegram_user_id == "606"))
        assert start.metadata_json["journey_id"] == scans[0].metadata_json["journey_id"]
        assert start.metadata_json["entry"] == "qr"
        assert start.metadata_json["device"] == "mobile"
    app.dependency_overrides.clear()


def test_public_start_link_supports_rule_id_max_and_rejects_unlisted_input(tmp_path, monkeypatch):
    client, admin, _ = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.settings, "max_bot_username", "id230409966750_bot")
    created = admin.post("/bot-api/link-rules", json={"name": "Яндекс → MAX"}).json()
    alias = created["aliases"][0]["token"]

    response = client.post(
        "/bot/public/start-link",
        json={"messenger": "max", "rule_id": created["id"], "utm_campaign": "search"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["deep_link"].startswith("https://max.ru/id230409966750_bot?start=U")
    assert result["fallback_url"] == f"https://max.ru/id230409966750_bot?start={alias}"

    assert client.post(
        "/bot/public/start-link",
        json={"messenger": "tg", "alias": alias, "gclid": "must-not-be-accepted"},
    ).status_code == 422
    assert client.post(
        "/bot/public/start-link",
        json={"messenger": "tg", "alias": alias, "rule_id": created["id"]},
    ).status_code == 422
    assert client.post(
        "/bot/public/start-link",
        json={"messenger": "tg"},
    ).status_code == 422
    app.dependency_overrides.clear()


def test_channel_invite_touch_is_claimed_on_first_bot_start(tmp_path, monkeypatch):
    client, admin, engine = make_client(tmp_path, monkeypatch)
    pikabu = next(tag for tag in admin.get("/bot-api/tags").json() if tag["name"] == "Пикабу")
    created = admin.post("/bot-api/link-rules", json={"name": "Пикабу → канал", "target_kind": "channel_invite", "tag_ids": [pikabu["id"]]}).json()
    alias_id = created["aliases"][0]["id"]
    invite_url = "https://t.me/+testInvite"
    with Session(engine) as session:
        alias = session.get(TrackingLinkAlias, alias_id)
        alias.telegram_invite_url = invite_url
        alias.telegram_chat_id = "@Fitness_Talks"
        session.commit()
    joined = {"update_id": 20, "chat_member": {"from": {"id": 1}, "chat": {"id": -1001}, "new_chat_member": {"status": "member", "user": {"id": 701, "first_name": "Channel"}}, "invite_link": {"invite_link": invite_url}}}
    assert client.post("/telegram/webhook", json=joined).status_code == 200
    assert client.post("/telegram/webhook", json=start_update(21, 701)).status_code == 200

    with Session(engine) as session:
        account = session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id == "701"))
        names = list(session.scalars(select(CrmTag.name).join(CrmUserTag, CrmUserTag.tag_id == CrmTag.id).where(CrmUserTag.user_id == account.user_id)))
        assert names == ["Пикабу"]
        join = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "channel_join"))
        assert join.processed_at is not None
        start = session.scalar(select(TrackingEvent).where(TrackingEvent.telegram_user_id == "701", TrackingEvent.event_type == "start_first"))
        assert start.tracking_link_id == join.tracking_link_id
    app.dependency_overrides.clear()


def test_prepared_bot_start_carries_browser_context(tmp_path, monkeypatch):
    client,admin,engine=make_client(tmp_path,monkeypatch)
    alias=admin.post("/bot-api/link-rules",json={"name":"Browser journey"}).json()["aliases"][0]["token"]
    result=client.post("/bot/public/start-link",json={"messenger":"tg","alias":alias,"browser_context":"encrypted-browser-fixture"})
    assert result.status_code==200, result.text
    from app.tracking import tracking_session_by_payload, tracking_session_context
    with Session(engine) as session:
        row=tracking_session_by_payload(session,result.json()["payload"])
        context=tracking_session_context(session,row)
        assert context["browser_context"]=="encrypted-browser-fixture"
        assert context["source_bot"]=="TetrisgfgfgfBot"
    app.dependency_overrides.clear()


def test_generic_go_persists_unique_prepared_journey_with_autoflush_disabled(tmp_path,monkeypatch):
    client,admin,engine=make_client(tmp_path,monkeypatch)
    alias=admin.post("/bot-api/link-rules",json={"name":"Generic journey"}).json()["aliases"][0]["token"]
    def production_db():
        with Session(engine,autoflush=False) as session:
            yield session
    app.dependency_overrides[get_db]=production_db
    from app.tracking import tracking_session_by_payload,tracking_session_context
    for _ in range(2):
        response=client.get(f"/go/{alias}?browser_context=encrypted-browser&utM_ignored=no",follow_redirects=False)
        assert response.status_code==307,response.text
        payload=parse_qs(urlparse(response.headers["location"]).query)["start"][0]
        with Session(engine) as session:
            row=tracking_session_by_payload(session,payload)
            context=tracking_session_context(session,row)
            assert context["journey_id"]==row.id
            assert context["browser_context"]=="encrypted-browser"
    app.dependency_overrides.clear()


@pytest.mark.parametrize(('messenger','base'),[
    ('tg','https://t.me/TetrisgfgfgfBot/channel?startapp='),
    ('max','https://max.ru/id230409966750_bot?startapp='),
])
def test_channel_entry_landing_keeps_u_journey_and_qr_but_opens_miniapp(tmp_path,monkeypatch,messenger,base):
    from app.models import TrackingLink,TrackingSession
    client,_,engine=make_client(tmp_path,monkeypatch)
    monkeypatch.setattr(main_module.settings,'max_bot_username','id230409966750_bot')
    try:
        with Session(engine) as session:
            link=TrackingLink(token='ya',name='Яндекс.Директ',platform='yandex',placement='Реклама',target_kind='channel_entry')
            session.add(link);session.flush()
            session.add(TrackingLinkAlias(tracking_link_id=link.id,token='ya',alias_kind='channel_entry'))
            session.commit()
        target = 'max' if messenger == 'max' else 'tg'
        direct = client.get('/r/ya', params={'to': target}, follow_redirects=False)
        assert direct.headers['location'] == base + 'ya'
        tagged = client.get('/r/ya', params={'to': target, 'yclid': 'short-test'}, follow_redirects=False)
        assert tagged.headers['location'].startswith(base + 'U')
        result=client.post('/bot/public/start-link',json={'messenger':messenger,'alias':'ya','entry':'qr',
            'utm_source':'yandex','utm_campaign':'rsya_article_202612','utm_content':'123456',
            'yclid':'click-test','browser_context':'encrypted-browser'})
        assert result.status_code==200,result.text
        value=result.json()
        assert value['deep_link'].startswith(base+'U')
        assert value['fallback_url']==base+'ya'
        redirect=client.get('/q/'+value['payload'],follow_redirects=False)
        assert redirect.status_code==307
        assert redirect.headers['location']==value['deep_link']
        with Session(engine) as session:
            journey=session.scalar(select(TrackingSession).where(TrackingSession.raw_query['yclid'].as_string() == 'click-test'))
            assert journey.raw_query['yclid']=='click-test'
            assert journey.raw_query['utm_campaign']=='rsya_article_202612'
            assert journey.raw_query['utm_content']=='123456'
            prepared = session.scalar(select(TrackingEvent).where(TrackingEvent.deduplication_key == f'link_prepared:{journey.id}'))
            assert prepared.metadata_json['browser_context']=='encrypted-browser'
            assert session.scalar(select(func.count()).select_from(SequenceRun))==0
    finally:
        app.dependency_overrides.clear();engine.dispose()
