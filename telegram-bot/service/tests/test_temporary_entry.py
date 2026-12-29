from types import SimpleNamespace
from urllib.parse import urlparse, parse_qs

import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session

import app.main as main
from app.config import get_settings
from app.database import Base, make_engine
from app.engine import advance_run, start_run
from app.max import process_max_update
from app.models import Contact, ContentItem, CrmTag, CrmUserTag, UserVariable, UpdateReceipt, SequenceRun, TrackingEvent
from app.seed import seed_defaults, WELCOME_CODE
from app.temporary_entry import CONTENT_CODE, VIDEO_CODE, CIRCLE_CODE, NAVIGATION_CODE, NAVIGATION_TAG_CODE, BUTTON_TEXT, VIDEO_PATH, POOL_CODE, REPEAT_OFFER_BODY, pause_marketing


class Sender:
    def __init__(self):
        self.sent = []
        self.answers = []
        self.fail = False

    def send_content(self, chat_id, content, configuration):
        self.sent.append((chat_id, content, configuration))
        if self.fail:
            raise RuntimeError("Response lost")
        return str(len(self.sent))

    def pin_message(self, chat_id, message_id):
        assert self.sent[-1][1].code == NAVIGATION_CODE
        assert str(len(self.sent)) == message_id
        self.answers.append(("pin", chat_id, message_id))

    def answer_callback(self, callback_id, *args, **kwargs):
        self.answers.append(callback_id)

    def reset_chat_menu_button(self, chat_id):
        pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    db = make_engine(f"sqlite:///{tmp_path / 'temporary.sqlite'}")
    Base.metadata.create_all(db)
    session = Session(db)
    seed_defaults(session, "TetrisgfgfgfBot")
    session.commit()
    monkeypatch.setattr(get_settings(), "temporary_intensive_entry_enabled", True)
    monkeypatch.setattr(main.settings, "telegram_maintenance_mode", False)
    sender = Sender()
    monkeypatch.setattr(main, "client", lambda: sender)
    yield session, sender
    session.close()
    db.dispose()


def tg(n, text="/start"):
    return {"update_id": n, "message": {"message_id": n, "from": {"id": 4101}, "chat": {"id": 4101, "type": "private"}, "text": text}}


@pytest.mark.parametrize(("opened", "finished", "subscribed", "expected"), [
    (False, False, False, ["W5", "W6N"]),
    (False, False, True, ["W5", "W6"]),
    (True, False, True, ["W7"]),
    (True, True, False, ["W8"]),
    (True, True, True, []),
    (True, True, None, []),
])
def test_approved_first_days(setup, monkeypatch, opened, finished, subscribed, expected):
    from app.first_days import POSTS, code, prepare
    from app.graph_authoring import load_source
    from app.onepage_campaign import LiveIn, set_live
    from app.models import TrackingLink, TrackingLinkAlias
    from app.content_formatting import telegram_html_links
    session, sender = setup
    monkeypatch.setattr(sender, "pin_message", lambda *args: None)
    monkeypatch.setattr(sender, "subscription_status", lambda user: subscribed, raising=False)
    monkeypatch.setattr("app.onepage_campaign.reading_facts", lambda *args: {
        "opened": opened, "finished": finished, "read_percent": 99 if finished else 0})
    messages = {post: {"id": 1, "body": '<a href="{{personal_intensive_url}}">Статья</a>'}
                for post in POSTS}
    version = load_source(session, WELCOME_CODE)["published"]["version"]
    prepare(session, messages, "picture", version)
    set_live(session, LiveIn(enabled=True, confirm=True))
    link = TrackingLink(token="BEF88", platform="telegram", placement="Канал",
                        name="Канал", target_kind="bot_start", route_kind="root")
    session.add(link)
    session.flush()
    session.add(TrackingLinkAlias(tracking_link_id=link.id, token=link.token, alias_kind="short"))
    session.commit()
    main.process_update(tg(1600, "/start T259"), session)
    start = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "start_maintenance"))
    assert start.metadata_json["channel_post"] == "259"
    assert [row[1].code for row in sender.sent] == [code("W1"), CIRCLE_CODE, code("W3")]
    run = session.scalar(select(SequenceRun).where(SequenceRun.status == "active"))
    assert run.context["delivery_intent"] == "explicit_exact"
    assert main.onepage_campaign_status(session)["test_count"] == len(POSTS)
    main.process_update(tg(1601, "/start T259"), session)
    assert sender.sent[-1][1].code == code("W3")
    assert len(sender.sent) == 4
    for seconds in (900, 10800, 21600, 43200, 86400, 172800):
        assert (run.next_action_at - run.started_at).total_seconds() == seconds
        advance_run(session, run, sender)
    assert run.status == "completed"
    assert [row[1].code for row in sender.sent[4:]] == [code(p) for p in expected + ["W9", "W10", "W11"]]
    for _, item, config in sender.sent[4:]:
        params = parse_qs(urlparse(telegram_html_links(item.body_source)[0]).query)
        assert params["utm_content"] == [config["post_code"]]
        assert params["i"][0].startswith("E")
    assert sender.sent[-3][1].media_kind == "photo"
    assert sender.sent[-3][2]["media_separate"]
    assert sender.sent[-1][1].code == code("W11")
    if opened:
        assert session.scalar(select(func.count()).select_from(TrackingEvent).where(
            TrackingEvent.event_type == "campaign_skipped")) == 2


def test_mini_app_permission_records_contact_without_starting_welcome(setup):
    session, sender = setup
    event = tg(900)
    event["message"].pop("text")
    event["message"]["write_access_allowed"] = {"web_app_name": "channel"}
    assert main.process_update(event, session)["write_access_allowed"]
    contact = session.scalar(select(Contact).where(Contact.telegram_user_id == "4101"))
    assert contact is not None
    assert sender.sent == []
    assert session.scalar(select(func.count()).select_from(SequenceRun)) == 1
    assert main.process_update(event, session)["duplicate"]
    # A later explicit Start still opens the normal welcome.
    assert main.process_update(tg(901), session)["temporary_entry"]
    assert sender.sent


@pytest.mark.parametrize("temporary", [True, False])
def test_mini_app_permission_preserves_stopped_contact(setup, monkeypatch, temporary):
    session, sender = setup
    main.process_update(tg(910), session)
    contact = session.scalar(select(Contact).where(Contact.telegram_user_id == "4101"))
    contact.status = "stopped"
    session.commit()
    sender.sent.clear()
    monkeypatch.setattr(main.settings, "temporary_intensive_entry_enabled", temporary)
    event = tg(911)
    event["message"].pop("text")
    event["message"]["write_access_allowed"] = {"web_app_name": "channel"}
    assert main.process_update(event, session)["write_access_allowed"]
    assert contact.status == "stopped"
    assert sender.sent == []


def max_event(n, kind="bot_started"):
    event = {"update_type": kind, "timestamp": n, "user": {"user_id": 5101, "name": "Тест"}}
    if kind == "message_created":
        event.pop("user")
        event["message"] = {"sender": {"user_id": 5101}, "recipient": {"chat_type": "dialog"}, "body": {"mid": f"m{n}", "text": "Привет"}}
    if kind == "message_callback":
        event["callback"] = {"callback_id": f"cb{n}", "user": event.pop("user"), "payload": "start_intensive"}
    return event


def run_max(session, sender, event):
    return process_max_update(session, event, bot_username="test_bot", intensive_public_url="https://edabalans.ru/intensive", sender=sender)


@pytest.mark.parametrize("paid", [False, True])
def test_max_first_days_share_graph_and_keep_channel_post(setup, monkeypatch, paid):
    from app.first_days import POSTS, code, prepare
    from app.graph_authoring import load_source
    from app.onepage_campaign import LiveIn, set_live
    from app.models import TrackingLink, TrackingLinkAlias
    session, sender = setup
    monkeypatch.setattr(sender, "pin_message", lambda *args: None)
    monkeypatch.setattr(sender, "channel_membership", lambda user: False, raising=False)
    monkeypatch.setattr("app.onepage_campaign.reading_facts", lambda *args: {
        "opened": False, "finished": False, "read_percent": 0})
    messages = {post: {"id": 1, "body": '<a href="{{personal_intensive_url}}">Статья</a>'}
                for post in POSTS}
    messages["W11"]["body"] = '<a href="https://похудение-это-есть.рф/blog/12-prostyh-izmeneniy">Статья</a>'
    prepare(session, messages, "picture", load_source(session, WELCOME_CODE)["published"]["version"])
    set_live(session, LiveIn(enabled=True, confirm=True))
    for token, target in (("BEF88", "bot_start"), ("paid1", "channel_entry")):
        link = TrackingLink(token=token, platform="telegram", placement="Канал", name="Канал",
                            target_kind=target, route_kind="root")
        session.add(link)
        session.flush()
        session.add(TrackingLinkAlias(tracking_link_id=link.id, token=token, alias_kind="short"))
    if paid:
        session.add(TrackingEvent(tracking_link_id=link.id, telegram_user_id="5101",
                                  event_type="channel_entry_open", metadata_json={
                                      "messenger": "max", "source": "yandex", "raw_query": {"yclid": "test"}}))
    session.commit()
    run_max(session, sender, {**max_event(10), "payload": "T259"})
    run_max(session, sender, {**max_event(11), "payload": "T259"})
    start = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "start_first"))
    assert start.metadata_json["channel_post"] == "259"
    assert start.metadata_json["raw_query"] == ({"yclid": "test"} if paid else {
        "utm_source": "max", "utm_medium": "ch", "utm_content": "259"})
    if paid:
        assert start.metadata_json["channel_entry"]["source"] == "yandex"
        assert start.metadata_json["channel_entry"]["event_id"]
    assert [row[1].code for row in sender.sent] == [code("W1"), CIRCLE_CODE, code("W3"), code("W3")]
    run = session.scalars(select(SequenceRun).where(SequenceRun.status == "active")).one()
    for seconds in (900, 10800, 21600, 43200, 86400, 172800):
        assert (run.next_action_at - run.started_at).total_seconds() == seconds
        advance_run(session, run, sender)
    assert run.status == "completed"
    assert [row[1].code for row in sender.sent[4:]] == [code(p) for p in ("W5", "W6N", "W9", "W10", "W11")]
    assert "utm_source=max" in sender.sent[-1][1].body_source
    from app.content_formatting import blog_preview_url
    assert "utm_content=W11" in blog_preview_url(sender.sent[-1][1].body_source, sender.sent[-1][2])


def assert_invitation(session, sender, repeat=False):
    _, content, config = sender.sent[-1]
    assert content.code == CONTENT_CODE
    assert content.media_kind is None and content.media_path is None
    assert "(см. видео)" not in content.body_source
    if repeat:
        assert config["buttons"] == []
        assert content.body_source.endswith("\n\n" + REPEAT_OFFER_BODY)
    else:
        assert config["buttons"][0]["text"] == BUTTON_TEXT
        assert REPEAT_OFFER_BODY not in content.body_source
    import re
    url = re.search(r'href="([^"]+)"', content.body_source).group(1)
    if not repeat:
        assert config["buttons"][0]["url"] == url
    assert url in content.body_source and "{{" not in content.body_source
    assert urlparse(url).path == "/intensive"
    assert parse_qs(urlparse(url).query).get("i")
    assert config["link_preview"] is False
    assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0


@pytest.mark.parametrize("platform", ["telegram", "max"])
def test_start_repeat_message_callback_and_duplicate(setup, platform):
    session, sender = setup
    if platform == "telegram":
        events = [tg(1), tg(2), tg(3, "Привет"), {"update_id": 4, "callback_query": {"id": "cb4", "from": {"id": 4101}, "message": {"chat": {"id": 4101}}, "data": "start_intensive"}}]
        invoke = lambda e: main.process_update(e, session)
    else:
        events = [max_event(1), max_event(2), max_event(3, "message_created"), max_event(4, "message_callback")]
        invoke = lambda e: run_max(session, sender, e)
    for index, e in enumerate(events):
        before = len(sender.sent)
        assert invoke(e)["temporary_entry"]
        assert_invitation(session, sender, repeat=index > 0)
        assert [content.code for _, content, _ in sender.sent[before:]] == ([NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE] if index == 0 else [CONTENT_CODE])
    nav = sender.sent[0]
    assert "{{" not in nav[1].body_source and nav[2]["link_preview"] is False
    assert "<b>Навигация!</b>" in nav[1].body_source
    assert "https://похудение-это-есть.рф" not in sender.sent[-1][1].body_source
    assert "<b>похудение-это-есть.рф</b>" in sender.sent[-1][1].body_source
    assert len(sender.sent) == 6
    assert invoke(events[-1])["duplicate"]
    assert len(sender.sent) == 6
    tag = session.scalar(select(CrmTag).where(CrmTag.code == POOL_CODE))
    assert session.scalar(select(func.count()).select_from(CrmUserTag).where(CrmUserTag.tag_id == tag.id)) == 1
    assert [value for value in sender.answers if isinstance(value, str)] == ["cb4"]
    assert [value[2] for value in sender.answers if isinstance(value, tuple)] == ["1"]
    nav_tag = session.scalar(select(CrmTag).where(CrmTag.code == NAVIGATION_TAG_CODE))
    assert session.scalar(select(func.count()).select_from(CrmUserTag).where(CrmUserTag.tag_id == nav_tag.id)) == 1


@pytest.mark.parametrize("platform", ["telegram", "max"])
@pytest.mark.parametrize("exclusion", ["blocked", "stopped", "stop_tag", "buyer"])
def test_exclusions_preserved(setup, platform, exclusion):
    session, sender = setup
    invoke = (lambda n: main.process_update(tg(n), session)) if platform == "telegram" else (lambda n: run_max(session, sender, max_event(n)))
    invoke(1)
    contact = session.scalar(select(Contact))
    pool = session.scalar(select(CrmTag).where(CrmTag.code == POOL_CODE))
    for assignment in session.scalars(select(CrmUserTag).where(CrmUserTag.tag_id == pool.id)):
        session.delete(assignment)
    if exclusion in {"blocked", "stopped"}:
        contact.status = exclusion
    elif exclusion == "stop_tag":
        stop = CrmTag(code="test_stop", name="Стоп - До покупки мастер-класса", category="manual", status="active")
        session.add(stop); session.flush()
        session.add(CrmUserTag(user_id=contact.user_id, tag_id=stop.id, source="manual"))
    else:
        session.add(UserVariable(contact_id=contact.id, key="has_product:masterclass", value={"value": True}))
    session.commit()
    sender.sent.clear()
    invoke(2)
    assert all(content.code != CONTENT_CODE for _, content, _ in sender.sent)
    assert session.scalar(select(func.count()).select_from(CrmUserTag).where(CrmUserTag.tag_id == pool.id)) == 0
    if exclusion in {"blocked", "stopped"}:
        assert contact.status == exclusion
        assert not sender.sent
    elif exclusion == "buyer":
        assert sender.sent
    else:
        assert not sender.sent


def test_lost_response_is_not_replayed_but_new_interaction_works(setup):
    session, sender = setup
    sender.fail = True
    with pytest.raises(RuntimeError):
        main.process_update(tg(1), session)
    sender.fail = False
    assert main.process_update(tg(1), session)["duplicate"]
    assert len(sender.sent) == 1
    assert main.process_update(tg(2), session)["temporary_entry"]
    assert len(sender.sent) == 4
    assert_invitation(session, sender)
    assert session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "temporary_intensive_entry")).metadata_json["delivery_status"] == "uncertain"


def test_scheduler_and_manual_advance_cannot_resume_marketing(setup):
    session, sender = setup
    main.process_update(tg(1), session)
    contact = session.scalar(select(Contact))
    run = start_run(session, contact.id, WELCOME_CODE)
    run.status = "error"
    session.commit()
    assert pause_marketing(session) == 1
    assert run.status == "paused"
    run.status = "active"
    sender.sent.clear()
    advance_run(session, run, sender)
    assert run.status == "paused" and not sender.sent
    assert run.context["paused_reason"] == "temporary_intensive_entry"


def test_broadcasts_suspended(setup):
    session, sender = setup
    row = SimpleNamespace(status="scheduled")
    assert main._deliver_broadcast(session, row, sender) == (0, 0)
    assert row.status == "paused" and not sender.sent


def test_scheduler_parks_future_marketing(setup, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from app.models import Broadcast, ContentItem
    session, sender = setup
    main.process_update(tg(1), session)
    contact = session.scalar(select(Contact))
    run = start_run(session, contact.id, WELCOME_CODE)
    run.status = "waiting"
    run.next_action_at = datetime.now(UTC) + timedelta(days=20)
    item = session.scalar(select(ContentItem).where(ContentItem.code == CONTENT_CODE))
    broadcast = Broadcast(title="Отложенная рассылка", content_item_id=item.id, status="scheduled", scheduled_at=run.next_action_at)
    session.add(broadcast)
    session.commit()
    class BorrowSession:
        def __enter__(self):
            return session
        def __exit__(self, *args):
            # Real SessionLocal closes and rolls back uncommitted state.
            session.rollback()
            session.expire_all()
    monkeypatch.setattr(main, "SessionLocal", BorrowSession)
    monkeypatch.setattr(main.settings, "telegram_test_bot_token", "")
    monkeypatch.setattr(main.settings, "max_bot_token", "")
    sender.sent.clear()
    main.scheduler_iteration()
    assert run.status == "paused" and broadcast.status == "paused" and not sender.sent
    monkeypatch.setattr(main.settings, "temporary_intensive_entry_enabled", False)
    main.scheduler_iteration()
    assert run.status == "paused" and broadcast.status == "paused" and not sender.sent


def test_draft_content_cannot_send_and_remains_in_audit(setup):
    from app.content_authoring import audit_content
    from app.models import ContentItem
    session, sender = setup
    item = session.scalar(select(ContentItem).where(ContentItem.code == CONTENT_CODE))
    item.editorial_status = "draft"
    session.commit()
    with pytest.raises(RuntimeError, match="not approved"):
        main.process_update(tg(1), session)
    assert not sender.sent
    assert any(row["code"] == CONTENT_CODE for row in audit_content(session)["items"])


def test_telegram_group_does_not_receive_personal_invitation(setup):
    session, sender = setup
    event = tg(1)
    event["message"]["chat"]["type"] = "group"
    main.process_update(event, session)
    assert not sender.sent


def test_stop_tag_survives_rename_and_merge(setup):
    from app.temporary_entry import STOP_TAG_CODE
    session, sender = setup
    main.process_update(tg(1), session)
    contact = session.scalar(select(Contact))
    tag = CrmTag(code=STOP_TAG_CODE, name="Переименованная остановка", status="active", category="manual")
    session.add(tag)
    session.flush()
    session.add(CrmUserTag(user_id=contact.user_id, tag_id=tag.id, source="manual"))
    session.commit()
    sender.sent.clear()
    main.process_update(tg(2), session)
    assert not sender.sent
    target = CrmTag(code="merged-stop", name="Остановка после объединения", status="active", category="manual")
    session.add(target)
    session.flush()
    tag.status = "archived"
    tag.merged_into_tag_id = target.id
    session.query(CrmUserTag).filter_by(user_id=contact.user_id, tag_id=tag.id).update({"tag_id": target.id})
    session.commit()
    main.process_update(tg(3), session)
    assert not sender.sent


def test_max_service_and_self_events_are_not_answered(setup):
    session, sender = setup
    for e in [max_event(1, "bot_stopped"), {"update_type": "message_created", "message": {"sender": {"user_id": 5101, "is_bot": True}}}]:
        run_max(session, sender, e)
    assert not sender.sent


def test_existing_placeholder_upgrades_once_and_preserves_later_owner_edits(setup):
    from app.temporary_entry import BODY, LEGACY_BODY, seed_temporary_entry
    session, sender = setup
    item = session.scalar(select(ContentItem).where(ContentItem.code == VIDEO_CODE))
    item.body_source = LEGACY_BODY
    item.media_kind = None
    item.media_path = None
    item.content_version = 7
    session.commit()
    seed_temporary_entry(session)
    session.commit()
    assert item.body_source == BODY and item.content_version == 8
    main.process_update(tg(1), session)
    assert_invitation(session, sender)
    item.body_source = "<b>Последующая правка Сергея</b>"
    session.commit()
    seed_temporary_entry(session)
    session.commit()
    assert item.body_source == "<b>Последующая правка Сергея</b>" and item.content_version == 8


def test_old_circle_is_used_and_cached_while_ordinary_video_is_preserved(setup):
    session, sender = setup
    video = session.scalar(select(ContentItem).where(ContentItem.code == VIDEO_CODE))
    preserved = (video.body_source, video.media_kind, video.media_path, video.telegram_file_id)
    send = sender.send_content
    def send_with_file_id(chat_id, content, config):
        result = send(chat_id, content, config)
        if content.code == CIRCLE_CODE:
            content.telegram_file_id = "old-welcome-circle-file-id"
        return result
    sender.send_content = send_with_file_id
    main.process_update(tg(1), session)
    assert [content.code for _, content, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE]
    assert sender.sent[1][1].media_kind == "video_note"
    assert sender.sent[1][1].media_path == "/app/media/welcome-intro-circle.mp4"
    session.expire_all()
    assert session.scalar(select(ContentItem).where(ContentItem.code == CIRCLE_CODE)).telegram_file_id == "old-welcome-circle-file-id"
    video = session.scalar(select(ContentItem).where(ContentItem.code == VIDEO_CODE))
    assert (video.body_source, video.media_kind, video.media_path, video.telegram_file_id) == preserved
    main.process_update(tg(2), session)
    assert [content.code for _, content, _ in sender.sent].count(CIRCLE_CODE) == 1


def test_old_placeholder_delivery_is_not_a_video_delivery(setup):
    session, sender = setup
    main.process_update(tg(1), session)
    event = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "temporary_intensive_entry"))
    event.metadata_json = {"delivery_status": "sent", "message_id": "old-placeholder"}
    session.commit()
    main.process_update(tg(2), session)
    assert_invitation(session, sender)


def test_other_user_history_does_not_change_first_video(setup):
    session, sender = setup
    main.process_update(tg(1), session)
    event = tg(2)
    event["message"]["from"]["id"] = 4102
    event["message"]["chat"]["id"] = 4102
    main.process_update(event, session)
    assert_invitation(session, sender)


def test_linked_contact_uses_shared_user_video_history(setup):
    from app.temporary_entry import send_temporary_entry
    session, sender = setup
    main.process_update(tg(1), session)
    first = session.scalar(select(Contact))
    linked = Contact(bot_instance_id=first.bot_instance_id, user_id=first.user_id,
                     telegram_user_id="max:5101", chat_id="5101", status="active")
    session.add(linked)
    session.commit()
    send_temporary_entry(session, linked, sender, "linked-max-first", "max", "https://edabalans.ru/intensive")
    assert_invitation(session, sender, repeat=True)
    assert [content.code for _, content, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE, CONTENT_CODE]


def test_existing_navigation_history_assigns_tag_without_resending(setup):
    session, sender = setup
    main.process_update(tg(1), session)
    contact = session.scalar(select(Contact))
    tag = session.scalar(select(CrmTag).where(CrmTag.code == NAVIGATION_TAG_CODE))
    assignment = session.scalar(select(CrmUserTag).where(CrmUserTag.tag_id == tag.id))
    session.delete(assignment)
    first_event = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "temporary_intensive_entry"))
    # A delivery recorded before the new content tag existed.
    first_event.metadata_json = {key: value for key, value in first_event.metadata_json.items() if key != "video_message_id"}
    session.commit()
    sender.sent.clear()
    main.process_update(tg(2), session)
    assert [content.code for _, content, _ in sender.sent] == [CONTENT_CODE]
    assert_invitation(session, sender, repeat=True)
    assignment = session.scalar(select(CrmUserTag).where(CrmUserTag.user_id == contact.user_id, CrmUserTag.tag_id == tag.id))
    assert assignment.source == "temporary_navigation_history"
    assert assignment.created_at == first_event.occurred_at
    received_at = assignment.created_at
    main.process_update(tg(3), session)
    assert_invitation(session, sender, repeat=True)
    assert assignment.created_at == received_at


def test_video_failure_after_navigation_does_not_resend_navigation(setup):
    session, sender = setup
    send = sender.send_content
    def fail_video(chat_id, content, configuration):
        if content.code == CONTENT_CODE:
            raise RuntimeError("Video failed")
        return send(chat_id, content, configuration)
    sender.send_content = fail_video
    with pytest.raises(RuntimeError, match="Video failed"):
        main.process_update(tg(1), session)
    sender.send_content = send
    main.process_update(tg(2), session)
    assert [content.code for _, content, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE]
    assert_invitation(session, sender, repeat=False)
    main.process_update(tg(3), session)
    assert_invitation(session, sender, repeat=True)
    assert [value for value in sender.answers if isinstance(value, tuple)] == [("pin", "4101", "1")]


def test_article_failure_does_not_repeat_successfully_delivered_circle(setup):
    session, sender = setup
    send = sender.send_content
    def fail_article(chat_id, content, config):
        if content.code == CONTENT_CODE:
            raise RuntimeError('Article failed')
        return send(chat_id, content, config)
    sender.send_content = fail_article
    with pytest.raises(RuntimeError, match='Article failed'):
        main.process_update(tg(1001), session)
    assert [c.code for _, c, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE]
    sender.send_content = send
    main.process_update(tg(1002), session)
    assert [c.code for _, c, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE]
    assert_invitation(session, sender)


def test_unapproved_circle_blocks_first_entry_before_any_message(setup):
    session, sender = setup
    circle = session.scalar(select(ContentItem).where(ContentItem.code == CIRCLE_CODE))
    circle.editorial_status = 'draft'
    session.commit()
    with pytest.raises(RuntimeError, match='circle'):
        main.process_update(tg(1201), session)
    assert sender.sent == []


def test_temporary_greeting_does_not_start_even_an_enabled_old_campaign(setup, monkeypatch):
    session, sender = setup
    monkeypatch.setattr('app.onepage_campaign.live', lambda _: True)
    main.process_update(tg(1301), session)
    assert [c.code for _, c, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE]
    assert session.scalar(select(func.count()).select_from(SequenceRun)) == 0


def test_circle_delivered_by_overlapping_entry_is_rechecked_after_navigation(setup, monkeypatch):
    from app.onepage_campaign import record_family
    session, sender = setup
    send = sender.send_content
    def other_entry_finishes_circle(chat_id, content, config):
        result = send(chat_id, content, config)
        if content.code == NAVIGATION_CODE:
            contact = session.scalar(select(Contact).where(Contact.telegram_user_id == '4101'))
            record_family(session, contact, 'entry_circle', CIRCLE_CODE, 'other-entry-circle')
        return result
    sender.send_content = other_entry_finishes_circle
    main.process_update(tg(1302), session)
    assert [c.code for _, c, _ in sender.sent] == [NAVIGATION_CODE, CONTENT_CODE]


def test_permission_confirmed_by_server_keeps_bridge_source_without_automatic_welcome(setup):
    from app.models import TrackingLink
    session, sender = setup
    link=TrackingLink(token='pk1234',platform='pikabu',placement='Пост',name='Пост',target_kind='channel_entry')
    session.add(link);session.flush()
    session.add(TrackingEvent(tracking_link_id=link.id,telegram_user_id='4101',event_type='channel_entry_open',
        metadata_json={'visit':'signed-visit','source':'pikabu','raw_query':{'yclid':'click-test'},
                       'journey_context':{'browser_context':'encrypted-browser','journey_id':'journey-test'}}))
    session.commit()
    event=tg(1401);event['message'].pop('text');event['message']['write_access_allowed']={'web_app_name':'channel'}
    main.process_update(event,session)
    observed=session.scalar(select(TrackingEvent).where(TrackingEvent.event_type=='channel_write_allowed'))
    assert observed.tracking_link_id==link.id
    assert observed.metadata_json['visit']=='signed-visit'
    assert observed.metadata_json['server_granted'] is True
    assert observed.metadata_json['automatic_message_sent'] is False
    assert sender.sent==[]
    main.process_update(tg(1402),session)
    start=session.scalar(select(TrackingEvent).where(TrackingEvent.event_type=='start_maintenance'))
    assert start.tracking_link_id==link.id
    assert start.metadata_json['raw_query']['yclid']=='click-test'
    assert start.metadata_json['browser_context']=='encrypted-browser'


def test_channel_post_keeps_external_source_without_utm(setup):
    from app.models import TrackingLink, TrackingLinkAlias

    session, _ = setup
    external = TrackingLink(token="th01", platform="threads", placement="Канал",
                            name="Threads", target_kind="channel_entry")
    article = TrackingLink(token="BEF88", platform="telegram", placement="Канал",
                           name="Канал", target_kind="bot_start", route_kind="root")
    session.add_all([external, article])
    session.flush()
    session.add(TrackingLinkAlias(tracking_link_id=article.id, token=article.token, alias_kind="short"))
    session.add(TrackingEvent(tracking_link_id=external.id, telegram_user_id="4101",
                              event_type="channel_entry_open", metadata_json={"source": "threads", "raw_query": {}}))
    session.commit()
    main.process_update(tg(1402, "/start T259"), session)
    start = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "start_maintenance"))
    assert start.metadata_json["channel_entry"]["source"] == "threads"
    assert start.metadata_json["channel_post"] == "259"
    assert start.metadata_json["channel_cta"] == {"platform": "tg", "code": "T259", "post": "259"}
    assert start.metadata_json["raw_query"] == {}


def test_start_after_archived_channel_entry_uses_canonical_post(setup):
    from app.models import TrackingLink, TrackingLinkAlias
    session, _ = setup
    current = TrackingLink(token="restaa", platform="pikabu", placement="Пост", name="Пост", target_kind="channel_entry")
    previous = TrackingLink(token="restbb", platform="pikabu", placement="Пост", name="Пост", target_kind="channel_entry",
                            is_active=False, status="archived")
    session.add_all([current, previous])
    session.flush()
    session.add(TrackingLinkAlias(tracking_link_id=current.id, token=previous.token, alias_kind="channel_entry"))
    session.add(TrackingEvent(tracking_link_id=previous.id, telegram_user_id="4101", event_type="channel_entry_open",
                              metadata_json={"source": "pikabu", "raw_query": {"yclid": "source-fixture"}}))
    session.commit()

    main.process_update(tg(1403), session)
    start = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type == "start_maintenance"))
    assert start.tracking_link_id == current.id
    assert start.metadata_json["raw_query"]["yclid"] == "source-fixture"


@pytest.mark.parametrize("messenger", ["telegram", "max"])
@pytest.mark.parametrize(("start_alias", "age_days", "source", "link_platform", "expect_paid"), [
    ("BBBJR", 0, "yandex", "yandex", True),
    ("BEF88", 0, "yandex", "yandex", True),
    ("BBBJR", 8, "yandex", "yandex", True),
    ("BBBJR", 366, "yandex", "yandex", False),
    ("BBBJR", 364, "threads", "threads", True),
    ("BBBJR", 0, "pikabu", "yandex", True),
    ("BBBJR", 0, "yandex", "pikabu", True),
    ("other99", 0, "yandex", "yandex", False),
])
def test_channel_article_cta_preserves_recent_external_context(setup, messenger, start_alias, age_days, source, link_platform, expect_paid):
    from datetime import UTC, datetime, timedelta
    from app.models import TrackingLink, TrackingLinkAlias

    session, sender = setup
    paid = TrackingLink(token="yat123", platform=link_platform, placement="Канал", name="Канальный вход", target_kind="channel_entry")
    cta = TrackingLink(token=start_alias, platform="telegram", placement="Пост", name="Пост", target_kind="bot_start")
    session.add_all([paid, cta]); session.flush()
    session.add_all([
        TrackingLinkAlias(tracking_link_id=paid.id, token=paid.token, alias_kind="channel_entry"),
        TrackingLinkAlias(tracking_link_id=cta.id, token=start_alias, alias_kind="short"),
        TrackingEvent(tracking_link_id=paid.id, telegram_user_id="4101" if messenger == "telegram" else "5101",
                      event_type="channel_entry_open", occurred_at=datetime.now(UTC) - timedelta(days=age_days),
                      metadata_json={"messenger": messenger, "source": source,
                                     "raw_query": {"yclid": "click-fixture", "utm_campaign": "direct-fixture"},
                                     "journey_context": {"journey_id": "journey-fixture"}}),
    ])
    session.commit()
    if messenger == "telegram":
        main.process_update(tg(1404, f"/start {start_alias}"), session)
    else:
        event = max_event(1404)
        event["payload"] = start_alias
        run_max(session, sender, event)
    start = session.scalar(select(TrackingEvent).where(TrackingEvent.event_type.in_(("start_maintenance", "start_first"))))
    assert start.tracking_link_id == (paid.id if expect_paid else cta.id)
    assert start.metadata_json["raw_query"] == ({"yclid": "click-fixture", "utm_campaign": "direct-fixture"} if expect_paid else {})
    assert start.metadata_json.get("journey_id") == ("journey-fixture" if expect_paid else None)
    if expect_paid:
        assert start.metadata_json["channel_entry"]["source"] == source
        assert start.metadata_json["channel_entry"]["code"] == paid.token
    assert start.metadata_json["is_first_bot_visit"] is True
    if expect_paid:
        from app.metrika import _conversion
        assert _conversion(start)["Target"] == "bot_start"
        if messenger == "telegram":
            main.process_update(tg(1405, f"/start {start_alias}"), session)
        else:
            event = max_event(1405)
            event["payload"] = start_alias
            run_max(session, sender, event)
        starts = session.scalars(select(TrackingEvent).where(TrackingEvent.event_type.in_(("start_maintenance", "start_first", "start_repeat"))).order_by(TrackingEvent.occurred_at)).all()
        assert len(starts) == 2
        assert starts[1].metadata_json["is_first_bot_visit"] is False
        assert _conversion(starts[1]) is None


def test_owned_channel_member_without_invite_is_observed_and_updates_known_account(setup,monkeypatch):
    from app.models import CrmMessengerAccount
    session,sender=setup
    main.process_update(tg(1501),session)
    sender.sent.clear()
    monkeypatch.setattr(main.settings,'telegram_channel_id','-100123')
    event={'update_id':1502,'chat_member':{'chat':{'id':-100123,'type':'channel'},
        'old_chat_member':{'status':'left','user':{'id':4101}},
        'new_chat_member':{'status':'member','user':{'id':4101}}}}
    main.process_update(event,session)
    observed=session.scalar(select(TrackingEvent).where(TrackingEvent.event_type=='channel_membership'))
    assert observed.metadata_json['subscribed'] is True
    assert observed.metadata_json['joined'] is True
    account=session.scalar(select(CrmMessengerAccount).where(CrmMessengerAccount.platform_user_id=='4101'))
    assert account.subscription_status=='subscribed'
    assert account.subscription_checked_at is not None
    main.process_update(event,session)
    assert session.scalar(select(func.count()).select_from(TrackingEvent).where(TrackingEvent.event_type=='channel_membership'))==1
    event['update_id']=1503;event['chat_member']['chat']['id']=-100999
    main.process_update(event,session)
    assert session.scalar(select(func.count()).select_from(TrackingEvent).where(TrackingEvent.event_type=='channel_membership'))==1
    assert sender.sent==[]


@pytest.mark.parametrize(("username", "link_code", "requested", "delay"), [
    (None, None, False, 600),
    ("TestReader", "test123", True, 120),
    ("SomeoneElse", "test123", True, 600),
    ("TestReader", "other123", True, 600),
    ("TestReader", "test123", False, 600),
])
def test_permission_followup_persists_delay_and_sends_only_entry(
    setup, monkeypatch, username, link_code, requested, delay
):
    from datetime import UTC, timedelta
    import app.engine as engine
    session, sender = setup
    monkeypatch.setattr(main.settings, "telegram_permission_entry_test", "testreader:test123")
    if link_code:
        session.add(TrackingEvent(
            telegram_user_id="4101", event_type="channel_entry_open",
            metadata_json={"messenger": "telegram", "code": link_code, "request_write_access": requested},
        ))
        session.commit()
    event = tg(990)
    if username:
        event["message"]["from"]["username"] = username
    event["message"].pop("text")
    event["message"]["write_access_allowed"] = {"web_app_name": "channel"}
    main.process_update(event, session)
    run = session.scalar(select(SequenceRun))
    started = run.started_at.replace(tzinfo=UTC)
    advance_run(session, run, sender)
    assert run.current_step_key == "entry"
    assert run.next_action_at.replace(tzinfo=UTC) == started + timedelta(seconds=delay)
    assert sender.sent == []
    monkeypatch.setattr(engine, "utcnow", lambda: started + timedelta(seconds=delay - 1))
    assert engine.due_runs(session) == []
    monkeypatch.setattr(engine, "utcnow", lambda: started + timedelta(seconds=delay))
    session.expire_all()
    runs = engine.due_runs(session)
    assert len(runs) == 1
    advance_run(session, runs[0], sender)
    assert [c.code for _, c, _ in sender.sent] == [NAVIGATION_CODE, CIRCLE_CODE, CONTENT_CODE]
    assert runs[0].status == "completed"
    assert session.scalar(select(func.count()).select_from(SequenceRun)) == 1


@pytest.mark.parametrize("manual", [True, False])
def test_permission_followup_skips_manual_start_or_stop(setup, manual):
    session, sender = setup
    event = tg(995)
    event["message"].pop("text")
    event["message"]["write_access_allowed"] = {}
    main.process_update(event, session)
    run = session.scalar(select(SequenceRun))
    advance_run(session, run, sender)
    main.process_update(tg(996, "/start" if manual else "/stop"), session)
    count = len(sender.sent)
    advance_run(session, run, sender)
    assert len(sender.sent) == count


def test_permission_scheduler_keeps_exact_telegram_when_preferred_max(setup, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from app.models import CrmMessengerAccount
    from test_messenger_routing import _linked
    session, sender = setup
    event = tg(998)
    event["message"].pop("text")
    event["message"]["write_access_allowed"] = {}
    main.process_update(event, session)
    contact = session.scalar(select(Contact))
    for account in session.scalars(select(CrmMessengerAccount).where(CrmMessengerAccount.user_id==contact.user_id)):
        account.is_preferred = False
    _linked(session, user_id=contact.user_id, platform="max", platform_user_id="max-other-chat", preferred=True)
    run = session.scalar(select(SequenceRun))
    advance_run(session, run, sender)
    run.next_action_at = datetime.now(UTC)-timedelta(seconds=1)
    session.commit()
    class BorrowSession:
        def __enter__(self): return session
        def __exit__(self, *args): session.rollback(); session.expire_all()
    monkeypatch.setattr(main,"SessionLocal",BorrowSession)
    monkeypatch.setattr(main.settings,"telegram_test_bot_token","fixture-token")
    monkeypatch.setattr(main.settings,"max_bot_token","")
    monkeypatch.setattr(main,"TelegramClient",lambda *args,**kw: sender)
    # Purchase notification producers are outside the recipient-routing boundary.
    monkeypatch.setattr(main,"stop_presale_runs_from_purchase_events",lambda session:0)
    monkeypatch.setattr(main,"reconcile_masterclass_presale_runs",lambda session:0)
    monkeypatch.setattr(main,"dispatch_masterclass_notifications",lambda *args,**kw:None)
    main.scheduler_iteration()
    assert len(sender.sent)==3
    assert {chat for chat,_,_ in sender.sent}=={"4101"}
    assert run.status=="completed"
