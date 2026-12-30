from datetime import datetime, timezone
import hashlib
import time
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, parse_qs

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth import require_admin
from app.channel_bridge_routes import router as bridge_router
from app.channel_entry_routes import router
from app.config import Settings, get_settings
from app.database import Base, get_db
from app.models import (TelegramTrackingEvent, TelegramTrackingLink, TelegramTrackingLinkAlias,
                        TelegramTrackingSession, User, MessengerAccount, CourseEvent)
from test_channel_bridge import signed_data, TOKEN


@pytest.fixture
def entry():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(router)
    app.include_router(bridge_router)
    def database():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[require_admin] = lambda: 'owner-test'
    app.dependency_overrides[get_settings] = lambda: Settings(database_url='sqlite://', telegram_test_bot_token=TOKEN)
    with TestClient(app) as client:
        yield client, engine, app
    engine.dispose()


def create(client, **values):
    result = client.post('/admin/api/channel-links', json={'name': 'Скорость похудения', 'platform': 'pikabu',
        'placement': 'Статья о скорости', **values})
    assert result.status_code == 200, result.text
    return result.json()


def test_create_without_channel_fields_and_change_only_one_target(entry):
    client, _, _ = entry
    pair = create(client, telegram_target="bot", max_target="article")
    assert (pair["telegram_target"], pair["max_target"]) == ("bot", "article")
    row = create(client, destination="https://t.me/Fitness_Talks/259",
                 max_destination="https://max.ru/id230409966750_biz/AZ-eRWTkUTs")
    result = client.put('/admin/api/channel-links/' + row['id'], json={
        "name": row["name"], "platform": row["platform"], "placement": row["placement"],
        "telegram_target": "article", "expected_version": row["version"]})
    assert result.status_code == 200
    saved = result.json()
    assert saved["telegram_target"] == "article"
    for key in ("destination", "max_destination", "max_target", "url", "max_url"):
        assert saved[key] == row[key]


def test_published_pair_switches_independently_and_keeps_each_signed_visit(entry):
    client, engine, app = entry
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite://", telegram_test_bot_token=TOKEN, max_bot_token="max-token")
    post = "https://max.ru/id230409966750_biz/AZ-eRWTkUTs"
    row = create(client, post_id="13277231", destination="https://t.me/Fitness_Talks/259",
                 max_destination=post, request_write_access=True)
    endpoint = '/admin/api/channel-links/' + row['id']
    payload = {k: row[k] for k in ('name', 'placement', 'platform', 'destination', 'max_destination')}
    payload['request_write_access'] = True
    now = int(time.time())

    def open_as(messenger, offset):
        prefix, token = ('max/', 'max-token') if messenger == 'max' else ('', TOKEN)
        launch = signed_data(token=token, entry_code=row['code'], timestamp=now-offset)
        verified = client.post(f'/apps/channel-bridge/{prefix}verify', json={'init_data': launch})
        assert verified.status_code == 200, verified.text
        return verified.json()

    def change(version, **changes):
        resp = client.put(endpoint, json={**payload, 'expected_version': version, **changes})
        assert resp.status_code == 200, resp.text
        saved = resp.json()
        for key in ('id', 'post_id', 'url', 'max_url', 'code', 'destination', 'max_destination'):
            assert saved[key] == row[key]
        assert saved['version'] == version + 1
        return saved

    assert open_as("max", 6)['destination'] == post
    change(1, telegram_target="bot", max_target="article")
    assert open_as("max", 6)['destination'] == post
    tg_bot = open_as("telegram", 5)
    assert tg_bot['destination'] == 'https://t.me/Fitness_Talks_bot?start=BEF88'
    assert not tg_bot['request_write_access']
    article = open_as("max", 5)
    assert article['destination'] == f"/intensive?from=max&utm_source=pikabu&utm_medium=miniapp&utm_content={row['code']}"
    assert not article['request_write_access']
    assert change(2, name="Новое название")['max_target'] == 'article'  # Client without target fields
    assert client.put(endpoint, json={**payload, 'expected_version': 2, 'max_target': 'bot'}).status_code == 409
    change(3, telegram_target='article', max_target='bot')
    assert open_as("max", 5) == article
    assert open_as("max", 4)['destination'] == "https://max.ru/id230409966750_bot?start=BEF88"
    assert open_as("telegram", 4)['destination'] == f"/intensive?from=tg&utm_source=pikabu&utm_medium=miniapp&utm_content={row['code']}"
    change(4, telegram_target='channel', max_target='channel')
    assert open_as("max", 3)['destination'] == post
    assert open_as("telegram", 3)['destination'] == row['destination']
    with Session(engine) as db:
        events = db.scalars(select(TelegramTrackingEvent)).all()
        assert len(events) == 7
        assert all(e.event_type == 'channel_entry_open' and e.tracking_link_id == row['id']
                   and e.metadata_json['source'] == 'pikabu' for e in events)


@pytest.mark.parametrize("bad", [{"max_target": "https://invalid.example"}, {"telegram_target": "start"},
                                  {"telegram_target": "bot", "destination": "https://t.me/Other_bot"},
                                  {"max_target": "article", "max_destination": "https://max.ru/other"}])
def test_fixed_routes_cannot_override_the_owned_addresses(entry, bad):
    client, _, _ = entry
    assert client.post('/admin/api/channel-links', json={'name':'Post', 'platform':'pikabu', **bad}).status_code == 422


def test_constructor_has_stable_single_parameter_and_editable_permission(entry):
    client, engine, _ = entry
    row = create(client)
    url = urlsplit(row['url'])
    assert url.path == '/Fitness_Talks_bot/channel'
    assert parse_qs(url.query) == {'startapp': [row['code']]}
    assert len(row['code']) == 4 and row['request_write_access'] is False
    changed = client.put('/admin/api/channel-links/' + row['id'], json={
        'name': 'Изменённое название', 'platform': 'pikabu', 'placement': 'Новый пост',
        'destination': 'https://t.me/Fitness_Talks/123', 'request_write_access': False,
        'expected_version': row['version']})
    assert changed.status_code == 200, changed.text
    assert changed.json()['url'] == row['url']
    verified = client.post('/apps/channel-bridge/verify', json={'init_data': signed_data(entry_code=row['code'])})
    assert verified.json() == {'destination': 'https://t.me/Fitness_Talks/123',
                               'request_write_access': False, 'source': 'pikabu'}
    with Session(engine) as db:
        assert db.scalar(select(TelegramTrackingLinkAlias.token)) == row['code']
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(MessengerAccount)) == 0
    stale = client.put('/admin/api/channel-links/' + row['id'], json={
        'name': 'Старая вкладка', 'platform': 'youtube', 'expected_version': 1})
    assert stale.status_code == 409
    with Session(engine) as db:
        assert db.get(TelegramTrackingLink, row['id']).platform == 'pikabu'


@pytest.mark.parametrize('values', [{'destination':'https://example.com'},
    {'destination':'https://t.me/Fitness_Talks/260?url=https://example.com'},
    {'destination':'https://t.me/SomeoneElse/260'}, {'platform':'typo'}, {'name':'   '},
    {'request_write_access':'false'}])
def test_invalid_settings_do_not_create_links(entry, values):
    client, engine, _ = entry
    result = client.post('/admin/api/channel-links', json={'name':'Пост', 'platform':'pikabu', **values})
    assert result.status_code == 422
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(TelegramTrackingLink)) == 0


def test_existing_reserved_links_keep_edits_and_legacy_catalog_rows(entry):
    client, engine, _ = entry
    with Session(engine) as db:
        db.add(TelegramTrackingLink(token='BOLD', name='Старая ссылка', platform='pikabu',
                                   placement='Старый пост', target_kind='bot_start', status='active'))
        db.commit()
    listing = client.get('/admin/api/channel-links').json()
    assert len(listing['links']) == 9
    assert all(row['code'] != 'BOLD' for row in listing['links'])
    ig = next(row for row in listing['links'] if row['code'] == 'ig')
    client.put('/admin/api/channel-links/' + ig['id'], json={
        'name':'Instagram новый', 'platform':'instagram', 'request_write_access':False, 'expected_version':1})
    again = client.get('/admin/api/channel-links').json()
    assert next(row for row in again['links'] if row['code']=='ig')['request_write_access'] is False
    with Session(engine) as db:
        assert db.scalar(select(TelegramTrackingLink.name).where(TelegramTrackingLink.token=='BOLD')) == 'Старая ссылка'


@pytest.mark.parametrize(
    ('code', 'configured_permission', 'expected_permission'),
    [('t', True, True), ('n', True, True), ('th', False, False), ('n', False, False)],
)
def test_threads_short_alias_uses_configured_link_and_attribution(
    entry, code, configured_permission, expected_permission,
):
    client, engine, _ = entry
    links = client.get('/admin/api/channel-links').json()['links']
    threads = next(row for row in links if row['code'] == 'th')
    post = 'https://t.me/Fitness_Talks/123'
    updated = client.put('/admin/api/channel-links/' + threads['id'], json={
        'name': 'Threads', 'platform': 'threads', 'destination': post,
        'request_write_access': configured_permission, 'expected_version': threads['version'],
    })
    assert updated.status_code == 200, updated.text

    data = signed_data(entry_code=code)
    response = client.post('/apps/channel-bridge/verify', json={'init_data': data})
    assert response.status_code == 200
    assert response.json() == {
        'destination': post, 'source': 'threads', 'request_write_access': expected_permission,
    }
    click = client.post('/apps/channel-bridge/event', json={
        'init_data': data, 'event': 'channel_open_requested',
    })
    assert click.status_code == 204
    with Session(engine) as db:
        events = db.scalars(select(TelegramTrackingEvent)).all()
        assert {event.event_type for event in events} == {'channel_entry_open', 'channel_open_requested'}
        for event in events:
            assert event.tracking_link_id == threads['id']
            assert event.metadata_json['code'] == 'th'
            assert event.metadata_json['request_write_access'] is expected_permission


def test_events_require_signature_opening_and_deduplicate_without_starting_bot(entry):
    client, engine, _ = entry
    row = create(client)
    data = signed_data(entry_code=row['code'])
    endpoint = '/apps/channel-bridge/event'
    assert client.post(endpoint, json={'init_data':data,'event':'channel_permission_result','granted':True}).status_code == 409
    assert client.post(endpoint, json={'init_data':signed_data(token='forged'),'event':'channel_open_requested'}).status_code == 401
    for _ in range(2):
        assert client.post('/apps/channel-bridge/verify', json={'init_data':data}).status_code == 200
        assert client.post(endpoint,json={'init_data':data,'event':'channel_permission_result','granted':False}).status_code == 204
        assert client.post(endpoint,json={'init_data':data,'event':'channel_open_requested'}).status_code == 204
    with Session(engine) as db:
        events = list(db.scalars(select(TelegramTrackingEvent)))
        assert {e.event_type for e in events} == {'channel_entry_open','channel_permission_result','channel_open_requested'}
        assert len(events) == 3
        assert all(e.user_id is None and e.telegram_user_id == '1234567' for e in events)
        assert all('init_data' not in e.metadata_json for e in events)


def test_visit_keeps_target_and_mode_snapshot_after_edit(entry):
    client, engine, _ = entry
    row = create(client, request_write_access=True)
    data = signed_data(entry_code=row['code'])
    client.post('/apps/channel-bridge/verify',json={'init_data':data})
    changed = client.put('/admin/api/channel-links/' + row['id'],json={'name':'Другой пост','platform':'youtube',
        'destination':'https://t.me/Fitness_Talks/999','request_write_access':False,'expected_version':1})
    assert changed.status_code == 200
    client.post('/apps/channel-bridge/event',json={'init_data':data,'event':'channel_open_requested'})
    with Session(engine) as db:
        event=db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type=='channel_open_requested'))
        assert event.metadata_json['destination']=='https://t.me/Fitness_Talks/260'
        assert event.metadata_json['source']=='pikabu'
        assert event.metadata_json['request_write_access'] is True


def test_report_includes_people_without_bot_start_and_separates_unknown(entry):
    client, engine, _ = entry
    row=create(client, request_write_access=True)
    data=signed_data(entry_code=row['code'])
    client.post('/apps/channel-bridge/verify',json={'init_data':data})
    day=datetime.now(timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Europe/Moscow')).date().isoformat()
    report=client.get('/admin/api/channel-links/report',params={'from':day,'to':day}).json()
    assert report['links'][0]['entries']==1
    assert report['links'][0]['permission_unknown']==1
    assert report['links'][0]['permission_no']==0
    assert report['visits'][0]['user_id'] is None
    client.post('/apps/channel-bridge/event',json={'init_data':data,'event':'channel_permission_result','granted':False})
    report=client.get('/admin/api/channel-links/report',params={'from':day,'to':day}).json()
    assert report['links'][0]['permission_unknown']==0
    assert report['links'][0]['permission_no']==1
    assert report['platforms'][0]['platform']=='pikabu'
    assert client.get('/admin/api/channel-links/report',params={'from':day,'to':day,'platform':'youtube'}).json()['links']==[]


def test_report_counts_existing_write_access_without_an_unknown_permission_result(entry):
    client, _, _ = entry
    link = create(client, request_write_access=True)
    data = signed_data(entry_code=link['code'], already_allowed=True)
    assert client.post('/apps/channel-bridge/verify', json={'init_data': data}).status_code == 200
    day = datetime.now(timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Europe/Moscow')).date().isoformat()
    report = client.get('/admin/api/channel-links/report', params={'from': day, 'to': day}).json()
    assert report['links'][0]['already_allowed'] == 1
    assert report['links'][0]['permission_unknown'] == 0
    assert report['links'][0]['server_allowed'] == 0


def report_today(client, **filters):
    day = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
    response = client.get("/admin/api/channel-links/report", params={"from": day, "to": day, **filters})
    assert response.status_code == 200, response.text
    return response.json()


def test_ab_group_is_sticky_and_mode_changes_keep_one_post_report(entry):
    client, _, _ = entry
    row = create(client, permission_mode="ab")
    verify = "/apps/channel-bridge/verify"
    now = int(time.time())
    first = {}
    groups = {}
    for uid in range(1000, 10000):
        bucket = int(hashlib.sha256(f"{row['id']}:{uid}".encode()).hexdigest()[:2], 16)
        groups.setdefault(bucket, uid)
        if {127, 128}.issubset(groups):
            break
    for uid, expected in ((groups[127], True), (groups[128], False)):
        data = signed_data(entry_code=row["code"], user_id=uid, timestamp=now-2)
        first[uid] = client.post(verify, json={"init_data": data}).json()["request_write_access"]
        assert first[uid] is expected
    member = groups[127]
    same_person = signed_data(entry_code=row["code"], user_id=member, timestamp=now-1)
    assert client.post(verify, json={"init_data": same_person}).json()["request_write_access"] is first[member]

    patch = {key: row[key] for key in ("name", "platform", "placement", "destination", "max_destination")}
    for version, mode, expected in ((1, "ask", True), (2, "skip", False)):
        saved = client.put("/admin/api/channel-links/" + row["id"], json={
            **patch, "expected_version": version, "permission_mode": mode
        }).json()
        assert saved["url"] == row["url"]
        data = signed_data(entry_code=row["code"], user_id=20000+version, timestamp=now)
        assert client.post(verify, json={"init_data": data}).json()["request_write_access"] is expected
    assert client.post(verify, json={"init_data": same_person}).json()["request_write_access"] is first[member]
    report = report_today(client, link_id=row["id"])
    assert len(report["links"]) == 1 and report["links"][0]["entries"] == 5
    assert report["links"][0]["unique_people"] == 4
    assert report_today(client, permission_mode="ab")["links"][0]["entries"] == 3
    assert report_today(client, permission_variant="ask", configuration_version=2)["links"][0]["entries"] == 1
    assert report_today(client, permission_mode="skip")["visits"][0]["configuration_version"] == 3


def test_owners_stay_available_for_diagnostics_only(entry):
    client, engine, app = entry
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite://", telegram_test_bot_token=TOKEN, channel_links_owner_telegram_ids="1000,1001")
    row = create(client)
    for uid in (1000, 1001, 1002):
        client.post("/apps/channel-bridge/verify", json={"init_data": signed_data(entry_code=row["code"], user_id=uid)})
    with Session(engine) as db:
        owner = User(status="active")
        db.add(owner)
        db.flush()
        db.add_all([
            MessengerAccount(user_id=owner.id, platform="telegram", platform_user_id="1000", source="test"),
            MessengerAccount(user_id=owner.id, platform="max", platform_user_id="9000", source="test"),
            TelegramTrackingEvent(tracking_link_id=row["id"], telegram_user_id="9000", event_type="channel_entry_open",
                metadata_json={"messenger": "max", "visit": "owner-max", "source": "pikabu",
                               "code": row["code"], "request_write_access": False}),
        ])
        db.commit()
    report = report_today(client, include_owner=True)
    assert report["links"][0]["entries"] == report["platforms"][0]["entries"] == 1
    assert {visit["telegram_user_id"] for visit in report["owner_visits"]} == {"1000", "1001", "9000"}
    assert [visit["telegram_user_id"] for visit in report["visits"]] == ["1002"]
    assert report_today(client)["owner_visits"] == []


def test_archived_duplicate_code_keeps_opening_and_history_on_one_post(entry):
    client, engine, _ = entry
    original = create(client, request_write_access=True)
    duplicate = create(client, request_write_access=False)
    verify = "/apps/channel-bridge/verify"
    old_data = signed_data(entry_code=duplicate["code"], user_id=1000)
    assert client.post(verify, json={"init_data": old_data}).json()["request_write_access"] is False
    with Session(engine) as db:
        db.get(TelegramTrackingLink, duplicate["id"]).is_active = False
        alias = db.scalar(select(TelegramTrackingLinkAlias).where(TelegramTrackingLinkAlias.token == duplicate["code"]))
        alias.tracking_link_id = original["id"]
        db.commit()
    new_data = signed_data(entry_code=duplicate["code"], user_id=1001)
    assert client.post(verify, json={"init_data": new_data}).json()["request_write_access"] is True
    assert duplicate["code"] not in {row["code"] for row in client.get("/admin/api/channel-links").json()["links"]}
    report = report_today(client, link_id=original["id"])
    assert report["links"][0]["entries"] == 2 and report["links"][0]["permission_not_requested"] == 1
    archive = report_today(client, link_id=original["id"], configuration_link_id=duplicate["id"], configuration_version=1)
    assert archive["links"][0]["entries"] == 1
    assert archive["visits"][0]["entry_code"] == duplicate["code"]


def test_max_native_post_link_is_accepted_but_foreign_hosts_are_rejected(entry):
    client, _, _ = entry
    row = create(client, max_destination="https://max.ru/c/-123456/AZpost_42")
    assert row["max_destination"] == "https://max.ru/c/-123456/AZpost_42"
    assert client.post("/admin/api/channel-links", json={
        "name": "Пост", "platform": "pikabu", "max_destination": "https://max.ru.example/c/-123/AZpost",
    }).status_code == 422


def test_constructor_mutations_require_existing_admin(entry):
    client, engine, app = entry
    app.dependency_overrides.pop(require_admin)
    assert client.get('/admin/api/channel-links').status_code==401
    assert client.post('/admin/api/channel-links',json={'name':'Пост','platform':'pikabu'}).status_code==401


def test_report_tracks_observed_order_reading_and_site_for_same_person_only(entry):
    from datetime import timedelta
    client, engine, _ = entry
    row=create(client)
    data=signed_data(entry_code=row['code'])
    client.post('/apps/channel-bridge/verify',json={'init_data':data})
    at=datetime(2026,10,19,8,tzinfo=timezone.utc)
    with Session(engine) as db:
        opening=db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type=='channel_entry_open'))
        opening.occurred_at=at
        user=User(status='active'); other=User(status='active')
        db.add_all([user,other]);db.flush()
        db.add(MessengerAccount(user_id=user.id,platform='telegram',platform_user_id='1234567',source='test'))
        for index,kind,meta in [(1,'channel_write_allowed',{'server_granted':True}),
            (2,'channel_membership',{'subscribed':True}),(3,'start_first',{}),
            (4,'temporary_intensive_entry',{'delivery_status':'sent'}),
            (5,'browser_page',{'page_url':'https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/'})]:
            db.add(TelegramTrackingEvent(user_id=user.id,telegram_user_id='1234567',event_type=kind,
                metadata_json=meta,occurred_at=at+timedelta(seconds=index)))
        db.add(CourseEvent(user_id=user.id,course_code='intensive',event_key='read-own',
            event_type='intensive_onepage_progress',details={'viewed_percent':80},occurred_at=at+timedelta(seconds=6)))
        db.add(CourseEvent(user_id=other.id,course_code='intensive',event_key='read-other',
            event_type='intensive_onepage_progress',details={'viewed_percent':100},occurred_at=at+timedelta(seconds=7)))
        db.add(TelegramTrackingEvent(user_id=user.id, event_type='homepage_observation',
            metadata_json={'action':'section_seen','section_id':'pricing','scroll_percent':65}, occurred_at=at+timedelta(seconds=8)))
        db.add(TelegramTrackingEvent(user_id=user.id, event_type='homepage_observation',
            metadata_json={'action':'scroll_depth','section_id':'page_open','scroll_percent':100}, occurred_at=at+timedelta(seconds=9)))
        db.commit()
    report=client.get('/admin/api/channel-links/report',params={'from':'2026-10-19','to':'2026-10-19'}).json()
    visit=report['visits'][0]
    assert visit['order']=='channel_then_bot'
    assert visit['article_read_percent']==80
    assert visit['homepage_opened_at'] is not None
    assert visit['homepage_read_percent'] == 100
    assert visit['homepage_farthest_section'] == {'id':'pricing','name':'Тарифы'}
    assert visit['homepage_seen_sections'] == [{'id':'pricing','name':'Тарифы'}]
    assert report['homepage_reading_collection']=='section_observations'
    assert report['links'][0]['new_contacts_allowed']==1
    assert report['links'][0]['server_allowed']==1
    assert report['links'][0]['bot_starts']==1
    assert report['links'][0]['subscriptions_observed']==1
    assert report['links'][0]['article_read']==1


def test_skip_permission_is_not_counted_as_unknown_refusal(entry):
    client, _, _ = entry
    row=create(client,request_write_access=False)
    client.post('/apps/channel-bridge/verify',json={'init_data':signed_data(entry_code=row['code'])})
    day=datetime.now(timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Europe/Moscow')).date().isoformat()
    report=client.get('/admin/api/channel-links/report',params={'from':day,'to':day}).json()
    assert report['links'][0]['permission_not_requested']==1
    assert report['links'][0]['permission_unknown']==0
    assert report['links'][0]['permission_no']==0


def test_advertising_u_session_is_consumed_once_but_same_signed_visit_keeps_snapshot(entry):
    import hashlib
    import uuid
    from datetime import timedelta
    client,engine,_=entry
    link=create(client,platform='yandex',destination='https://t.me/Fitness_Talks/123')
    payload='UadvertisingJourney'
    attribution={'utm_source':'yandex','utm_campaign':'rsya_article_202612','utm_content':'123456','yclid':'click-one'}
    with Session(engine) as db:
        alias=db.scalar(select(TelegramTrackingLinkAlias).where(TelegramTrackingLinkAlias.tracking_link_id==link['id']))
        journey=TelegramTrackingSession(id=str(uuid.uuid4()),tracking_link_id=link['id'],alias_id=alias.id,
            start_token_hash=hashlib.sha256(payload.encode()).hexdigest(),raw_query=attribution,
            resolved_tag_ids=['existing-source-tag'],expires_at=datetime.now(timezone.utc)+timedelta(days=7))
        db.add(journey);db.commit();journey_id=journey.id
    data=signed_data(entry_code=payload)
    for _ in range(2):
        result=client.post('/apps/channel-bridge/verify',json={'init_data':data})
        assert result.status_code==200
        assert result.json()['destination']=='https://t.me/Fitness_Talks/123'
        assert result.json()['source']=='yandex'
    client.post('/apps/channel-bridge/event',json={'init_data':data,'event':'channel_open_requested'})
    with Session(engine) as db:
        assert db.get(TelegramTrackingSession,journey_id).consumed_at is not None
        event=db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type=='channel_entry_open'))
        assert event.metadata_json['raw_query']==attribution
        assert event.metadata_json['session_tag_ids']==['existing-source-tag']
        assert db.scalar(select(func.count()).select_from(TelegramTrackingEvent))==2
    day=datetime.now(timezone.utc).astimezone(ZoneInfo('Europe/Moscow')).date().isoformat()
    report=client.get('/admin/api/channel-links/report',params={'from':day,'to':day,'platform':'yandex'}).json()
    assert len(report['visits'])==1
    visit=report['visits'][0]
    assert (visit['utm_campaign'],visit['utm_content'])==('rsya_article_202612','123456')
    assert 'click-one' not in str(visit)


def test_consumed_and_expired_advertising_sessions_cannot_attribute_a_new_signed_visit(entry):
    import hashlib
    import time
    import uuid
    from datetime import timedelta
    client, engine, _ = entry
    link = create(client, destination='https://t.me/Fitness_Talks/123')
    with Session(engine) as db:
        alias = db.scalar(select(TelegramTrackingLinkAlias).where(TelegramTrackingLinkAlias.tracking_link_id == link['id']))
        for payload, expired in [('Uused', False), ('Uexpired', True)]:
            db.add(TelegramTrackingSession(id=str(uuid.uuid4()), tracking_link_id=link['id'], alias_id=alias.id,
                start_token_hash=hashlib.sha256(payload.encode()).hexdigest(), raw_query={'yclid':'private-click'},
                resolved_tag_ids=['source-tag'], expires_at=datetime.now(timezone.utc)+timedelta(days=-1 if expired else 7)))
        db.commit()
    original = signed_data(entry_code='Uused')
    assert client.post('/apps/channel-bridge/verify', json={'init_data':original}).json()['source'] == 'pikabu'
    for payload in ['Uused', 'Uexpired']:
        fresh = signed_data(entry_code=payload, timestamp=int(time.time())-2)
        result = client.post('/apps/channel-bridge/verify', json={'init_data':fresh})
        assert result.status_code == 200
        assert result.json()['source'] is None
        assert result.json()['destination'] == 'https://t.me/Fitness_Talks/260'
    with Session(engine) as db:
        unattributed = list(db.scalars(select(TelegramTrackingEvent).where(TelegramTrackingEvent.tracking_link_id.is_(None))))
        assert len(unattributed) == 2
        assert all(not e.metadata_json.get('journey_id') and not e.metadata_json.get('raw_query')
                   and not e.metadata_json.get('session_tag_ids') for e in unattributed)


def test_report_stops_each_link_at_next_entry_even_when_filtering_platform(entry):
    from datetime import timedelta
    client, engine, _ = entry
    first = create(client)
    second = create(client, platform='youtube', name='Видео')
    at = datetime(2026,10,19,8,tzinfo=timezone.utc)
    for row in (first, second):
        client.post('/apps/channel-bridge/verify', json={'init_data':signed_data(entry_code=row['code'])})
    with Session(engine) as db:
        for index, row in enumerate((first, second)):
            opening = db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.tracking_link_id == row['id']))
            opening.occurred_at = at+timedelta(minutes=index*10)
        user = User(status='active'); db.add(user); db.flush()
        db.add(MessengerAccount(user_id=user.id,platform='telegram',platform_user_id='1234567',source='test'))
        from app.models import Payment
        db.add(TelegramTrackingEvent(user_id=user.id,telegram_user_id='1234567',event_type='start_first',
            metadata_json={"channel_post": "259", "channel_entry": {"event_id": str(opening.id)}},
            occurred_at=at+timedelta(minutes=11)))
        db.add(Payment(user_id=user.id, source="test", product_name_raw="Test", amount=100,
                       payment_status="paid", paid_at=at+timedelta(minutes=13)))
        db.add(Payment(user_id=user.id, source="test", product_name_raw="Test", amount=100,
                       payment_status="pending", paid_at=at+timedelta(minutes=14)))
        db.add(CourseEvent(user_id=user.id,course_code='intensive',event_key='after-second',
            event_type='intensive_onepage_progress',details={'viewed_percent':90},occurred_at=at+timedelta(minutes=12)))
        db.commit()
    params = {'from':'2026-10-19','to':'2026-10-19'}
    report = client.get('/admin/api/channel-links/report',params=params).json()
    rows = {row['link_id']:row for row in report['links']}
    assert rows[first['id']]['bot_starts'] == rows[first['id']]['article_read'] == 0
    assert rows[second['id']]['bot_starts'] == rows[second['id']]['article_read'] == 1
    visits = {v["link_id"]: v for v in report["visits"]}
    assert visits[first["id"]]["observed_payments"] == []
    assert visits[second["id"]]["observed_payments"] == [(at+timedelta(minutes=13)).isoformat()]
    assert visits[second["id"]]["channel_post"] == "259"
    assert visits[second["id"]]["source_confirmed"] is True
    filtered = client.get('/admin/api/channel-links/report',params={**params,'platform':'pikabu'}).json()
    assert filtered['links'][0]['bot_starts'] == filtered['links'][0]['article_read'] == 0


def test_report_does_not_include_callback_for_entry_outside_selected_period(entry):
    client, engine, _ = entry
    row = create(client)
    data = signed_data(entry_code=row['code'])
    client.post('/apps/channel-bridge/verify',json={'init_data':data})
    client.post('/apps/channel-bridge/event',json={'init_data':data,'event':'channel_permission_result','granted':True})
    with Session(engine) as db:
        for event in db.scalars(select(TelegramTrackingEvent)):
            event.occurred_at = datetime(2026,10,18 if event.event_type=='channel_entry_open' else 19,8,tzinfo=timezone.utc)
        db.commit()
    report = client.get('/admin/api/channel-links/report',params={'from':'2026-10-19','to':'2026-10-19'}).json()
    assert report['links'] == report['platforms'] == report['visits'] == []


def test_platform_totals_keep_historical_source_when_stable_link_is_edited(entry):
    import time
    client, _, _ = entry
    row = create(client)
    client.post('/apps/channel-bridge/verify',json={'init_data':signed_data(entry_code=row['code'])})
    changed = client.put('/admin/api/channel-links/'+row['id'],json={
        'name':'Видео','platform':'youtube','placement':'Профиль','expected_version':1})
    assert changed.status_code == 200
    client.post('/apps/channel-bridge/verify',json={'init_data':signed_data(entry_code=row['code'],timestamp=int(time.time())-2)})
    day = datetime.now(timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Europe/Moscow')).date().isoformat()
    report = client.get('/admin/api/channel-links/report',params={'from':day,'to':day}).json()
    assert {row['platform']:row['entries'] for row in report['platforms']} == {'pikabu':1,'youtube':1}
    assert {row['platform']:row['entries'] for row in report['links']} == {'pikabu':1,'youtube':1}


@pytest.mark.parametrize("destination", [
    "https://max.ru/id230409966750_biz",
    "https://max.ru/c/-123456/AZpost_42",
    "https://max.ru/id230409966750_biz/AZ-eRWTkUTs",
])
def test_max_and_telegram_entries_with_same_numeric_id_remain_distinct(entry, destination):
    client, engine, app = entry
    app.dependency_overrides[get_settings] = lambda: Settings(database_url="sqlite://", telegram_test_bot_token=TOKEN, max_bot_token="max-token")
    row = create(client, max_destination=destination)
    assert parse_qs(urlsplit(row["max_url"]).query) == {"startapp": [row["code"]]}
    data = signed_data(token="max-token", entry_code=row["code"])
    response = client.post("/apps/channel-bridge/max/verify", json={"init_data":data})
    assert response.status_code == 200, response.text
    assert response.json()["destination"] == destination
    assert response.json()["request_write_access"] is False
    assert client.post("/apps/channel-bridge/verify", json={"init_data":data}).status_code == 401
    assert client.post("/apps/channel-bridge/verify", json={"init_data":signed_data(entry_code=row["code"])}).status_code == 200
    with Session(engine) as db:
        openings = list(db.scalars(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type == "channel_entry_open")))
        assert {e.metadata_json["messenger"] for e in openings} == {"telegram","max"}
        assert len({e.metadata_json["visit"] for e in openings}) == 2
    assert client.post("/apps/channel-bridge/max/event", json={"init_data":data,"event":"channel_permission_requested"}).status_code == 422
    assert client.post("/apps/channel-bridge/max/event", json={"init_data":data,"event":"channel_open_requested"}).status_code == 204
    assert client.post('/admin/api/channel-links', json={'name':'Bad','platform':'pikabu','max_destination':'https://max.ru/other'}).status_code == 422


def test_platform_permission_and_post_id(entry):
    client, _, _ = entry
    post = create(client, post_id="post_123")
    assert create(client, post_id="post_123")["id"] == post["id"]
    other = create(client, post_id="post_124")
    assert other["code"] != post["code"]
    path = "/admin/api/channel-links/permissions/pikabu"
    change = {"mode": "ask", "expected_version": 0}
    assert client.put(path, json=change).status_code == 200
    assert client.put(path, json=change).status_code == 409
    new = create(client, post_id="post_125")
    listing = client.get("/admin/api/channel-links").json()
    rows = {r["id"]: r for r in listing["links"]}
    for row in (post, other, new):
        assert rows[row["id"]]["url"] == row["url"]
        assert rows[row["id"]]["permission_mode"] == "ask"
    assert client.put(path, json={"mode": "skip", "expected_version": 1}).status_code == 200
    for code in (post["code"], "writepreview", "th01"):
        data = signed_data(entry_code=code)
        response = client.post("/apps/channel-bridge/verify", json={"init_data": data})
        assert response.json()["request_write_access"] is False
    profile = next(r for r in listing["links"] if r["code"] == "th")
    assert profile["short_url"] == "https://edabalans.ru/r/th01"
    assert client.get("/admin/api/channel-links").status_code == 200
