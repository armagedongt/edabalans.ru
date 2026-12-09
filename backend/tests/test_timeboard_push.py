import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
import json
import os
from types import SimpleNamespace

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from pywebpush import WebPushException

os.environ.setdefault("DATABASE_URL", "sqlite://")
from app.main import app
from app import timeboard, timeboard_push as push, timeboard_notifications as summaries
from app.config import get_settings

HEADERS = {"X-Timeboard-Request":"1"}
AUTH = ("push-owner", "test-push-owner-password")
NOW = datetime(2026, 12, 10, 13, 15, tzinfo=UTC)  # 16:15 Moscow


def entry(**values):
    return {"id":"a"*32,"date":"2026-12-10","cat":"outside","title":"Стоматолог",
            "time":"17:15","note":"Взять паспорт и диск","url":"https://example.test/appointment",**values}


def freeze(monkeypatch, instant):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)
    monkeypatch.setattr(push, "datetime", Frozen)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEBOARD_DB",str(tmp_path/"board.sqlite3"))
    monkeypatch.setenv("ADMIN_USERNAME",AUTH[0]); monkeypatch.setenv("ADMIN_PASSWORD",AUTH[1])
    monkeypatch.setenv("PLANNING_SUMMARIES_ENABLED","true")
    get_settings.cache_clear()
    monkeypatch.setattr(push.transport,"key_path",lambda:tmp_path/"vapid.pem")
    key=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    encode=lambda raw:base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    sub={"endpoint":"https://fcm.googleapis.com/fcm/send/test-device",
         "keys":{"p256dh":encode(key),"auth":encode(b"x"*16)}}
    client=TestClient(app); client.auth=AUTH
    assert client.post('/timeboard/api/push/key',json={},headers=HEADERS).status_code==200
    yield client,sub
    get_settings.cache_clear()


def connect(client,sub):
    result=client.post('/timeboard/api/push/subscribe',json=sub,headers=HEADERS)
    assert result.status_code==200,result.text


def test_subscription_and_test_need_admin_origin_and_bounded_body(setup):
    client,sub=setup
    assert client.get('/timeboard/api/push/config',auth=('bad','bad')).status_code==401
    assert client.post('/timeboard/api/push/subscribe',json=sub,auth=('bad','bad'),headers=HEADERS).status_code==401
    assert client.post('/timeboard/api/push/subscribe',json=sub).status_code==403
    assert client.post('/timeboard/api/push/subscribe',json=sub,headers={**HEADERS,'Origin':'https://evil.test'}).status_code==403
    assert client.post('/timeboard/api/push/subscribe',content=b'x'*8193,headers={**HEADERS,'Content-Type':'application/json'}).status_code==413
    for path in ['/timeboard/sw.js','/timeboard/notifications.js']:
        assert client.get(path,auth=('bad','bad')).status_code==401
        assert client.get(path).status_code==200


@pytest.mark.parametrize('bad',[{'endpoint':'http://127.0.0.1/private'}, {'endpoint':'https://fcm.googleapis.com.evil.test/send'},
    {'endpoint':'https://user:pass@fcm.googleapis.com/send'}, {'keys':{'p256dh':'x'*87,'auth':'x'*22}}, {'extra':'unknown'}])
def test_bad_subscription_never_becomes_a_delivery_target(setup,bad):
    client,sub=setup
    assert client.post('/timeboard/api/push/subscribe',json={**sub,**bad},headers=HEADERS).status_code==422
    assert not push.preferred()


def test_register_status_disconnect_preserve_board_and_explicit_push_preference(setup,monkeypatch):
    client,sub=setup; before=timeboard.state()
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:None)
    connect(client,sub)
    assert timeboard.state()==before
    assert not push.preferred()
    probe={'endpoint':sub['endpoint'],'nonce':'00000000-0000-4000-8000-000000000001'}
    assert client.post('/timeboard/api/push/test',json=probe,headers=HEADERS).json()['status']=='accepted'
    assert push.preferred()
    endpoint={'endpoint':sub['endpoint']}
    assert client.post('/timeboard/api/push/status',json=endpoint,headers=HEADERS).json()['connected']
    assert client.post('/timeboard/api/push/unsubscribe',json=endpoint,headers=HEADERS).status_code==200
    assert not client.post('/timeboard/api/push/status',json=endpoint,headers=HEADERS).json()['connected']
    assert push.preferred()  # No silent fallback to Telegram after disconnecting.


def test_probe_is_real_transport_call_with_same_nonce_dedup_and_rate_limit(setup,monkeypatch):
    client,sub=setup;connect(client,sub); calls=[]
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:calls.append(kw))
    data={'endpoint':sub['endpoint'],'nonce':'00000000-0000-4000-8000-000000000001'}
    first=client.post('/timeboard/api/push/test',json=data,headers=HEADERS)
    assert first.json()['status']=='accepted' and len(calls)==1
    payload=json.loads(calls[0]['data']);assert payload['url']=='/timeboard/' and 'проверка' in payload['title']
    assert calls[0]['subscription_info']==sub
    assert push.preferred()
    assert client.post('/timeboard/api/push/status',json={'endpoint':sub['endpoint']},headers=HEADERS).json()['verified']
    assert calls[0]['requests_session'].trust_env is False
    assert client.post('/timeboard/api/push/test',json=data,headers=HEADERS).json()['status']=='accepted'
    assert len(calls)==1
    assert client.post('/timeboard/api/push/test',json={**data,'nonce':'00000000-0000-4000-8000-000000000002'},headers=HEADERS).status_code==429


def test_moscow_digest_slots_and_event_lead_skip_done_and_non_timed_entries():
    records=[entry(),entry(id='b',done=True,title='Сделано'),entry(id='c',time=None,title='Без времени'),
             entry(id='d',sonyaRole='indicator',cat='sonya',title='Цикл')]
    due=push.notices(records,NOW)
    assert len(due)==1
    notice=next(iter(due.values()));assert '17:15' in notice['body'] and 'паспорт' in notice['body']
    assert 'https://example.test/appointment' in notice['body']
    assert notice['url']=='/timeboard/?date=2026-12-10'
    assert not push.notices(records,NOW+timedelta(minutes=5))
    for now,target in [(datetime(2026,12,10,3,tzinfo=UTC),'2026-12-10'),(datetime(2026,12,9,17,tzinfo=UTC),'2026-12-10')]:
        notices=push.notices(records,now)
        assert notices and all(n['url'].endswith(target) for n in notices.values())
        text=''.join(n['body'] for n in notices.values())
        assert 'Взять паспорт' in text and 'Сделано' not in text and 'Цикл' not in text


def test_midnight_reminder_and_unicode_digest_parts_keep_all_content():
    event=entry(time='00:15',note='Очень важно 🧳'*600)
    notices=push.notices([event],datetime(2026,12,9,20,15,tzinfo=UTC))
    text=''.join(n['body'] for n in notices.values())
    assert event['note'] in text and len(notices)>1
    assert all(len(n['body'].encode())<=2400 for n in notices.values())
    assert all(len(json.dumps({**n,'tag':'a'*64},ensure_ascii=False).encode())<3993 for n in notices.values())


def activate(client,sub):
    connect(client,sub)
    with push.write_store() as db:
        db.execute('UPDATE timeboard_push_devices SET confirmed=1')
        db.execute('INSERT OR REPLACE INTO timeboard_push_preferences VALUES(1,1)')


def test_dispatch_claim_prevents_parallel_and_restarted_double_send(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,NOW)
    monkeypatch.setattr(push,'state',lambda:(1,[entry()]))
    calls=[];monkeypatch.setattr(push.transport,'webpush',lambda **kw:calls.append(kw))
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _:push.dispatch_due(),range(2)))
    assert len(calls)==1 and push.dispatch_due()==0


def test_done_or_rescheduled_before_send_is_not_delivered(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,NOW)
    for changed in [entry(done=True),entry(time='19:00')]:
        snapshots=iter([(1,[entry()]),(2,[changed])])
        monkeypatch.setattr(push,'state',lambda:next(snapshots))
        monkeypatch.setattr(push.transport,'webpush',lambda **kw:pytest.fail('stale entry sent'))
        assert push.dispatch_due()==0


def test_uncertain_transport_is_not_retried_and_expired_subscription_is_removed(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,NOW)
    monkeypatch.setattr(push,'state',lambda:(1,[entry()]))
    calls=[]
    def timeout(**kw):
        calls.append(kw);raise requests.Timeout()
    monkeypatch.setattr(push.transport,'webpush',timeout)
    assert push.dispatch_due()==0 and push.dispatch_due()==0 and len(calls)==1
    rows=push.read_store('SELECT status FROM timeboard_push_deliveries')
    assert rows[0]['status']=='unconfirmed'
    def expired(**kw):
        response=requests.Response();response.status_code=410
        raise WebPushException('expired',response=response)
    monkeypatch.setattr(push.transport,'webpush',expired)
    monkeypatch.setattr(push,'state',lambda:(2,[entry(id='second')]))
    assert push.dispatch_due()==0
    assert not push.read_store('SELECT * FROM timeboard_push_devices')
    assert push.preferred()


def test_push_daily_mode_does_not_disable_sonya_comment_alerts(setup,monkeypatch):
    client,sub=setup;activate(client,sub)
    monkeypatch.setattr(summaries,'SessionLocal',lambda:nullcontext(object()))
    monkeypatch.setattr(summaries,'enqueue_sonya_comments',lambda db,now:2)
    monkeypatch.setattr(summaries,'enqueue_summary',lambda *a:pytest.fail('Telegram daily duplicate'))
    assert summaries.enqueue_current_summary()==2


def test_unverified_device_cannot_receive_private_daily_data_or_disable_telegram(setup,monkeypatch):
    client,sub=setup;connect(client,sub);freeze(monkeypatch,NOW)
    monkeypatch.setattr(push,'state',lambda:(1,[entry()]))
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:pytest.fail('unverified device'))
    assert push.dispatch_due()==0 and not push.preferred()


def test_explicit_rate_limit_retries_with_latest_note_but_not_twice_after_success(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,NOW)
    records=[entry()];monkeypatch.setattr(push,'state',lambda:(1,records));calls=[]
    def rate_limited(**kw):
        calls.append(kw);response=requests.Response();response.status_code=429
        raise WebPushException('retry',response=response)
    monkeypatch.setattr(push.transport,'webpush',rate_limited)
    assert push.dispatch_due()==0 and len(calls)==1
    assert push.dispatch_due()==0 and len(calls)==1
    freeze(monkeypatch,NOW+timedelta(minutes=2));records[0]=entry(note='Уже новое примечание')
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:calls.append(kw))
    assert push.dispatch_due()==1 and 'Уже новое примечание' in json.loads(calls[-1]['data'])['body']
    assert push.dispatch_due()==0 and len(calls)==2


def test_daily_snapshot_is_sent_once_per_device_even_if_board_changes_in_slot(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,datetime(2026,12,10,3,tzinfo=UTC))
    records=[entry()];monkeypatch.setattr(push,'state',lambda:(1,records));calls=[]
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:calls.append(kw))
    assert push.dispatch_due()==1
    records[0]=entry(done=True)
    assert push.dispatch_due()==0 and len(calls)==1


def test_disabled_scheduler_blocks_registration_and_test(setup,monkeypatch):
    client,sub=setup;monkeypatch.setenv('PLANNING_SUMMARIES_ENABLED','false');get_settings.cache_clear()
    assert client.get('/timeboard/api/push/config').json()['enabled'] is False
    assert client.post('/timeboard/api/push/subscribe',json=sub,headers=HEADERS).status_code==409


@pytest.mark.parametrize('instant',[NOW,datetime(2026,12,10,3,tzinfo=UTC)])
def test_text_edit_cannot_add_fragments_to_an_already_sent_notice(setup,monkeypatch,instant):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,instant)
    records=[entry()];monkeypatch.setattr(push,'state',lambda:(1,records));calls=[]
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:calls.append(kw))
    assert push.dispatch_due()==1
    records[0]=entry(note='я'*2000)
    assert len(push.notices(records,instant))>1
    assert push.dispatch_due()==0 and len(calls)==1


def test_revoked_verification_cancels_prepared_delivery(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,NOW)
    identity=push.transport.endpoint_hash(sub['endpoint']);tags=push.notices([entry()],NOW)
    push.reserve_parts(identity,tags,NOW)
    with push.write_store() as db:db.execute('UPDATE timeboard_push_devices SET confirmed=0')
    assert not push.claim(identity,next(iter(tags)),NOW,create=False)


def test_rate_limited_notice_can_grow_before_any_part_is_accepted(setup,monkeypatch):
    client,sub=setup;activate(client,sub);freeze(monkeypatch,NOW)
    records=[entry()];monkeypatch.setattr(push,'state',lambda:(1,records));calls=[]
    def rate_limited(**kw):
        response=requests.Response();response.status_code=429
        raise WebPushException('retry',response=response)
    monkeypatch.setattr(push.transport,'webpush',rate_limited)
    assert push.dispatch_due()==0
    records[0]=entry(note='я'*2000);freeze(monkeypatch,NOW+timedelta(minutes=2))
    monkeypatch.setattr(push.transport,'webpush',lambda **kw:calls.append(kw))
    expected=len(push.notices(records,NOW+timedelta(minutes=2)))
    assert expected>1 and push.dispatch_due()==expected
    assert records[0]['note'] in ''.join(json.loads(call['data'])['body'] for call in calls)
    assert push.dispatch_due()==0
