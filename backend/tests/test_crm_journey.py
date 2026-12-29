import os
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.browser_journey_service import record_browser_event, resolve_browser
from app.crm_journey_service import feed_items, funnels
from app.database import Base
from app.models import TelegramTrackingEvent, User


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def feed(db, kind="site", uid=None, platform=None, cursor=None, limit=50):
    return feed_items(db, kind, uid, platform, None, None, "", cursor, limit)


def test_owner_and_qa_are_excluded_before_pagination(db, monkeypatch, tmp_path):
    from app.client_board_routes import BOARD_OWNER_TELEGRAM_IDS
    from app.models import MessengerAccount

    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "timeboard.sqlite3"))
    owner, previous, client = User(), User(), User()
    db.add_all([owner, previous, client])
    db.flush()
    previous.merged_into_user_id = owner.id
    db.add(MessengerAccount(user_id=previous.id, platform="telegram",
                            platform_user_id=BOARD_OWNER_TELEGRAM_IDS[0], source="test"))
    for number, (user, raw) in enumerate((
        (client, {}), (None, {}), (owner, {}), (previous, {}),
        (None, {"utm_source": "codex", "utm_medium": "qa"}),
    )):
        db.add(TelegramTrackingEvent(user_id=user.id if user else None,
            event_type="browser_page", occurred_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=number),
            metadata_json={"raw_query": raw, "browser_id": "shared", "session_id": "same"}))
    db.flush()
    first = feed(db, limit=1)
    assert first["items"][0]["user_id"] is None
    assert len(first["items"][0]["pages"]) == 1
    second = feed(db, cursor=first["next_cursor"], limit=1)
    assert second["items"][0]["user_id"] == str(client.id)
    assert second["next_cursor"] is None
    assert feed(db, uid=owner.id)["items"] == []
    assert len(db.scalars(select(TelegramTrackingEvent)).all()) == 5


def test_all_feeds_hide_owner_before_limit(db, monkeypatch, tmp_path):
    from app.client_board_routes import BOARD_OWNER_TELEGRAM_IDS
    from app.models import MessengerAccount

    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "timeboard.sqlite3"))
    owners = [User(), User()]
    db.add_all(owners)
    db.flush()
    for number, (owner, account) in enumerate(zip(owners, BOARD_OWNER_TELEGRAM_IDS)):
        db.add(MessengerAccount(user_id=owner.id, platform="telegram", platform_user_id=account, source="test"))
        db.add(TelegramTrackingEvent(user_id=owner.id, event_type="start_first",
            occurred_at=datetime(2026, 1, 2, tzinfo=UTC) + timedelta(seconds=number),
            metadata_json={"channel_post": "259"}))
    db.add(TelegramTrackingEvent(event_type="start_first", occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
                                 metadata_json={"channel_post": "259"}))
    db.flush()
    for kind in ("bot", "channel"):
        result = feed(db, kind, limit=1)
        assert result["items"][0]["user_id"] is None
        assert result["next_cursor"] is None
        assert feed(db, kind, owners[0].id)["items"] == []


def test_channel_origin_and_anonymous_post_counts(db):
    user = User()
    db.add(user)
    db.flush()
    for offset in range(2):
        db.add(TelegramTrackingEvent(user_id=user.id, event_type="start_maintenance",
            occurred_at=datetime(2026, 1, 2, tzinfo=UTC) + timedelta(seconds=offset),
            metadata_json={"channel_post": "259", "raw_query": {},
                           "channel_entry": {"source": "threads", "code": "th01"}}))
    db.add(TelegramTrackingEvent(user_id=user.id, event_type="browser_page",
        metadata_json={"raw_query": {"utm_source": "tg", "utm_medium": "ch", "utm_content": "259"}}))
    db.flush()
    result = feed_items(db, "channel", None, "tg", None, None, "threads", None, 1)
    item = result["items"][0]
    assert (item["external_source"], item["entry_code"], item["platform"], item["post_number"]) == (
        "threads", "th01", "tg", "259")
    assert result["post_stats"] == [{"platform": "tg", "post_number": "259", "starts": 2, "people": 1}]
    assert feed(db, "channel")["post_stats"] == result["post_stats"]
    assert feed(db, "channel", uid=user.id)["post_stats"] == []
    assert feed(db, "bot")["items"][0]["external_source"] == "threads"


def test_legacy_browser_visits_are_not_identified_by_utm(db):
    for index in range(2):
        db.add(TelegramTrackingEvent(event_type="browser_page",
            occurred_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=index),
            metadata_json={"browser_id": "old", "raw_query": {"utm_source": "tg", "utm_content": "123"}}))
    db.flush()
    assert [row["visitor_status"] for row in feed(db)["items"]] == ["returning", "anonymous"]
    assert feed(db, limit=1)["items"][0]["user_id"] is None
    db.add(TelegramTrackingEvent(event_type="browser_page", occurred_at=datetime(2026, 1, 2, tzinfo=UTC),
        metadata_json={"browser_id": "old", "returning": False, "raw_query": {"utm_source": "max"}}))
    db.flush()
    assert feed(db, platform="max")["items"][0]["visitor_status"] == "anonymous"
    assert feed(db, platform="tg", limit=1)["items"][0]["visitor_status"] == "returning"


def test_returning_browser_and_progress(db):
    row = resolve_browser(db, "test-secret", None)
    sid = str(uuid4())
    url = "https://похудение-это-есть.рф/blog/test?i=private"
    record_browser_event(db, row, "browser_page", url, visit_id=sid, session_id=sid,
                         attribution={"utm_source": "tg", "utm_medium": "ch", "utm_content": "1234"})
    for seconds in (24, 11):
        record_browser_event(db, row, "browser_progress", url, visit_id=sid, active_seconds=seconds,
                             depth_percent=60)
    record_browser_event(db, row, "browser_page", url, visit_id=str(uuid4()), session_id=sid)
    db.flush()
    pages = feed(db)["items"]
    assert [item["visitor_status"] for item in pages] == ["returning", "anonymous"]
    assert pages[1]["active_seconds"] == 24 and pages[1]["depth_percent"] == 60
    assert "private" not in str(pages)
    assert feed(db, "channel")["items"][0]["post_number"] == "1234"
    assert not feed(db, "bot")["items"]


def test_separate_platforms_and_personal_visits(db):
    user = User(display_name="Test")
    db.add(user)
    db.flush()
    row = resolve_browser(db, "test-secret", None)
    row.user_id = user.id
    sid = str(uuid4())
    for i, path in enumerate(("/", "/blog/example")):
        record_browser_event(db, row, "browser_page", "https://похудение-это-есть.рф"+path,
                             visit_id=str(uuid4()), session_id=sid, active_seconds=10,
                             attribution={"utm_source": "max", "utm_medium": "bot", "utm_content": "W3"} if not i else {})
    db.add(TelegramTrackingEvent(user_id=user.id, event_type="start_repeat", occurred_at=datetime.now(UTC),
        metadata_json={"channel_post": "123", "messenger": "max", "max_delivery_status": "sent", "raw_query": {"utm_source": "max"}}))
    db.flush()
    items = feed(db, "bot", user.id, "max")["items"]
    assert [x["direction"] for x in items] == ["in", "out"]
    assert items[1]["active_seconds"] == 20 and len(items[1]["pages"]) == 2
    assert feed(db, "channel", user.id)["items"][0]["id"] == items[0]["id"]
    assert feed(db, "bot", user.id, "tg")["items"] == []
    first = feed(db, limit=1)
    assert feed(db, cursor=first["next_cursor"])["items"][0]["id"] != first["items"][0]["id"]


def test_funnel_receipts_and_conditional_steps(db):
    user = User()
    db.add(user)
    db.flush()
    for sql in [
        "create table tg_sequence_runs(id,contact_id,sequence_version_id,started_at)",
        "create table tg_contacts(id,user_id,bot_instance_id)",
        "create table tg_bot_instances(id,code)",
        "create table tg_sequence_versions(id,sequence_id,version_no,status)",
        "create table tg_sequences(id,code,name)",
        "create table tg_sequence_steps(step_key,label,configuration,content_item_id,sequence_version_id,enabled,kind,position)",
        "create table tg_content_items(id,code,body_source)",
        "create table tg_step_deliveries(run_id,step_key,status,sent_at,error_message)",
        "insert into tg_sequence_runs values('r','c','v','2026-01-01')",
        "insert into tg_bot_instances values('b','max')",
        "insert into tg_sequence_versions values('v','s',8,'published')",
        "insert into tg_sequences values('s','welcome_intensive','Главная')",
        "insert into tg_step_deliveries values('r','W6N','sent','2026-01-01 03:00:00',null)",
    ]:
        db.execute(text(sql))
    db.execute(text("insert into tg_contacts values('c',:uid,'b')"), {"uid": user.id.hex})
    for i, code in enumerate(("W5", "W6", "W6N", "W7", "W8", "W9", "W10", "W11")):
        db.execute(text("insert into tg_sequence_steps values(:code,:code,'{}',null,'v',1,'MESSAGE',:pos)"),
                   {"code": code, "pos": i})
    for index, code in enumerate(("W1", "W2", "W3", "W3", "W4")):
        db.add(TelegramTrackingEvent(user_id=user.id, event_type="campaign_direct_sent",
                                     occurred_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=index),
                                     metadata_json={"post_code": code}))
    db.add(TelegramTrackingEvent(user_id=user.id, event_type="campaign_skipped",
                                 metadata_json={"run_id": "r", "family": "diary"}))
    db.flush()
    result = funnels(db, user.id)[0]
    assert len(result["steps"]) == 20
    assert result["archived"] is False
    assert [x["status"] for x in result["steps"][:5]] == ["sent", "sent", "sent", "skipped", "reminder"]
    assert result["steps"][4]["code"] == "W6N"
    assert [x["code"] for x in result["history"]] == ["W3", "W4"]
    assert result["platform"] == "max"
