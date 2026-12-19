import os
import json
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main_module
from app.main import app
from app.account_auth_routes import COOKIE_NAME
from app.account_security import token_hash
from app.auth import ADMIN_COOKIE, admin_session_token
from app.config import Settings, get_settings
from app.database import Base, get_db
from app.models import AccountCredential, AccountSession, AdminAppEdit, DqsState, MessengerAccount, MetabolismState, StrengthState, TelegramTrackingEvent, User, UserEmail, Resource, UserAccess
from app.recipe_models import NutritionProduct


@pytest.fixture
def setup(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def override_db():
        with factory() as db:
            yield db
    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: Settings(database_url="sqlite+pysqlite:///:memory:", admin_username="admin", admin_password="admin-test")
    monkeypatch.setattr(main_module, "SessionLocal", factory)
    monkeypatch.setattr("app.auth.get_settings", app.dependency_overrides[get_settings])
    monkeypatch.setattr("app.crm_routes.get_settings", app.dependency_overrides[get_settings])
    with factory() as db:
        ids = []
        for email, name in [("armagedongt@gmail.com", "Сергей Воронцов"), ("client@example.test", "Анна Клиент"), ("other@example.test", "Другой клиент")]:
            user = User(display_name=name, status="active"); db.add(user); db.flush(); ids.append(user.id)
            db.add(UserEmail(user_id=user.id, email_original=email, email_normalized=email, is_primary=True, source="test"))
            db.add(AccountCredential(user_id=user.id, password_hash="unused-password-hash", password_version=1, issued_via="test"))
            db.add(AccountSession(user_id=user.id, token_hash=token_hash(str(user.id)), password_version=1, expires_at=datetime.now(timezone.utc)+timedelta(days=1), last_seen_at=datetime.now(timezone.utc)))
            db.add(DqsState(user_id=user.id, start_date="2026-10-01", days={}))
            db.add(MetabolismState(user_id=user.id, variants={"1": {"weight": 60}}, active_variant=1, version=1))
            db.add(StrengthState(user_id=user.id, workout_types=[], workouts=[], hidden_exercises=[], version=1))
        db.commit()
    client = TestClient(app, base_url="https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai")
    def sign_in(index):
        client.cookies.set(COOKIE_NAME, str(ids[index]))
    yield client, factory, ids, sign_in
    client.close(); app.dependency_overrides.clear(); app.dependency_overrides.update(previous); engine.dispose()


def test_owner_session_can_select_client_without_general_admin_access(setup):
    client, _, ids, sign_in = setup; sign_in(0)
    response = client.get('/api/apps/manager/context', params={'app_user': str(ids[1])})
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    assert response.json()['actor']['email'] == 'armagedongt@gmail.com'
    assert response.json()['selected']['user_id'] == str(ids[1])
    assert client.get('/admin/api/apps/users?app_code=strength').status_code == 401
    assert client.get(f'/admin/api/apps/metabolism/users/{ids[1]}/runtime?preview_empty=true').status_code == 401
    assert client.get('/api/account-auth/session').json()['email'] == 'armagedongt@gmail.com'


def test_admin_cookie_can_use_manager_endpoints_on_branded_host_without_account_session(setup):
    client, factory, ids, sign_in = setup
    context = '/api/apps/manager/context'
    directory = '/api/apps/manager/users'
    favorites = '/api/apps/manager/favorites'
    assert client.get(context).status_code == 401
    assert client.get(directory).status_code == 401
    assert client.get(favorites).status_code == 401
    assert client.post('/admin/api/login', json={'username': 'admin', 'password': 'admin-test'}).status_code == 200
    assert client.cookies.get(COOKIE_NAME) is None
    landing = client.get(context).json()
    assert landing['can_manage'] is True and landing['actor'] is None and landing['selected'] is None
    selected = client.get(context, params={'app_user': str(ids[1])})
    assert selected.status_code == 200 and selected.json()['selected']['user_id'] == str(ids[1])
    assert client.get(context, params={'app_user': '00000000-0000-4000-8000-000000000000'}).status_code == 404
    rows = client.get(directory, params={'app_code': 'dqs', 'q': 'client@example.test'}).json()['users']
    assert [row['user_id'] for row in rows] == [str(ids[1])]
    assert client.get(favorites).status_code == 200
    changed = client.post(favorites, json={'app_code': 'dqs', 'user_id': str(ids[1]), 'favorite': True})
    assert changed.status_code == 200 and changed.json()['favorite_ids'] == [str(ids[1])]
    assert client.get('/api/apps/metabolism').status_code == 401
    assert client.get('/api/account').status_code == 401
    client.cookies.clear()
    sign_in(2)
    assert client.get(context).json()['can_manage'] is False
    assert client.get(directory).status_code == 401
    assert client.post(favorites, json={'app_code': 'dqs', 'user_id': str(ids[1]), 'favorite': True}).status_code == 401


def test_client_header_falls_back_to_telegram_in_authorized_contexts(setup):
    client, factory, ids, sign_in = setup
    with factory() as db:
        db.get(User, ids[1]).display_name = None
        db.add(MessengerAccount(user_id=ids[1], platform="telegram", platform_user_id="123", username="header_test", source="test"))
        db.commit()

    endpoint = '/api/apps/manager/context'
    profile_endpoint = f'/admin/api/apps/metabolism/users/{ids[1]}'
    sign_in(0)
    response = client.get(endpoint, params={'app_user': str(ids[1])})
    assert response.json()['selected']['telegram_username'] == '@header_test'
    assert client.get(profile_endpoint).json()['user']['telegram_username'] == '@header_test'

    sign_in(2)
    forbidden_context = client.get(endpoint, params={'app_user': str(ids[1])}).json()
    assert forbidden_context == {'ok': True, 'can_manage': False}
    assert client.get(profile_endpoint).status_code == 401


def test_favorites_persist_on_server_and_item_changes_do_not_replace_another_devices_list(setup):
    client, _, ids, sign_in = setup
    sign_in(0)
    endpoint = '/api/apps/manager/favorites'
    assert client.get(endpoint, params={'app_code':'strength'}).json()['favorite_ids'] == []
    # Both devices initially read an empty list; each then adds a different person.
    assert client.get(endpoint, params={'app_code':'strength'}).json()['favorite_ids'] == []
    for uid in ids[1:]:
        response=client.post(endpoint,json={'app_code':'strength','user_id':str(uid),'favorite':True})
        assert response.status_code == 200 and response.headers['cache-control']=='no-store'
    assert set(client.get(endpoint,params={'app_code':'strength'}).json()['favorite_ids']) == {str(uid) for uid in ids[1:]}
    assert client.get(endpoint,params={'app_code':'dqs'}).json()['favorite_ids'] == []
    imported=client.post(endpoint,json={'app_code':'strength','import_ids':[str(ids[0]),str(ids[1])]})
    assert imported.status_code == 200 and len(imported.json()['favorite_ids']) == 3
    removed=client.post(endpoint,json={'app_code':'strength','user_id':str(ids[1]),'favorite':False})
    assert set(removed.json()['favorite_ids']) == {str(ids[0]),str(ids[2])}
    sign_in(1)
    assert client.get(endpoint,params={'app_code':'strength'}).status_code == 401
    assert client.post(endpoint,json={'app_code':'strength','user_id':str(ids[0]),'favorite':True}).status_code == 401
    sign_in(0)
    assert client.post(endpoint,json={'app_code':'strength','user_id':str(ids[1]),'favorite':True},headers={'Origin':'https://other.example'}).status_code == 403
    assert client.post(endpoint,json={'app_code':'strength','user_id':'invalid','favorite':True}).status_code == 422


def test_global_favorite_is_independent_of_application_favorites_and_shared_with_admin(setup):
    client, _, ids, sign_in = setup
    sign_in(0)
    endpoint = '/api/apps/manager/favorites'
    admin_endpoint = '/admin/api/apps/client-favorites'
    selected = str(ids[1])
    admin = ('admin', 'admin-test')
    for code in ('metabolism', 'global'):
        response = client.post(endpoint, json={'app_code': code, 'user_id': selected, 'favorite': True})
        assert response.status_code == 200 and response.json()['favorite_ids'] == [selected]

    assert client.get(admin_endpoint, params={'app_code': 'global'}, auth=admin).json()['favorite_ids'] == [selected]
    assert client.get(endpoint, params={'app_code': 'strength'}).json()['favorite_ids'] == []
    removed = client.post(admin_endpoint, auth=admin, json={'app_code': 'global', 'user_id': selected, 'favorite': False})
    assert removed.status_code == 200 and removed.json()['favorite_ids'] == []
    assert client.get(endpoint, params={'app_code': 'metabolism'}).json()['favorite_ids'] == [selected]
    assert client.get(endpoint, params={'app_code': 'global'}).json()['favorite_ids'] == []

    sign_in(1)
    assert client.get(endpoint, params={'app_code': 'global'}).status_code == 401
    assert client.post(endpoint, json={'app_code': 'global', 'user_id': selected, 'favorite': True}).status_code == 401


def test_strength_directory_uses_real_records_not_just_opened_or_model_examples(setup):
    client,factory,ids,sign_in=setup;sign_in(0)
    with factory() as db:
        states={state.user_id:state for state in db.scalars(select(StrengthState))}
        states[ids[0]].workouts=[{'date':'2026-11-30','source':'model_example_at_owner_request','exercises':[{'sets':[{'fact_reps':12,'plan_weight':50}]}]}]
        states[ids[1]].workouts=[{'date':'','exercises':[{'sets':[{'plan_weight':0}]}]}]
        states[ids[2]].workouts=[{'date':'','exercises':[{'sets':[{'plan_weight':'','plan_reps':'','fact_reps':''}]}]}]
        db.commit()
    rows=client.get('/api/apps/manager/users',params={'app_code':'strength','scope':'used'}).json()['users']
    by_id={row['user_id']:row for row in rows}
    assert set(by_id) == {str(ids[1]),str(ids[2])}
    assert by_id[str(ids[1])]['has_plan'] and not by_id[str(ids[1])]['has_fact']
    assert by_id[str(ids[2])]['has_record'] and not by_id[str(ids[2])]['has_plan'] and not by_id[str(ids[2])]['has_fact']


def test_app_directory_prioritizes_openings_and_favorites_and_filters_active_30_days(setup):
    client, factory, ids, sign_in = setup; sign_in(0)
    now = datetime.now(timezone.utc)
    with factory() as db:
        for state in db.scalars(select(StrengthState)):
            state.source = 'google_strength'
            if state.user_id == ids[1]:
                state.workouts = [{"date":"2026-11-30","exercises":[{"sets":[{"fact_reps":10,"fact_weight":20}]}]},
                                  {"date":"2026-12-30","exercises":[{"sets":[{"plan_reps":12,"plan_weight":0}]}]}]
            elif state.user_id == ids[2]:
                state.workouts = [{"date":"2026-12-30","exercises":[{"sets":[{"plan_weight":0}]}]}]
        for index, days in [(1, 2), (2, 45)]:
            db.add(TelegramTrackingEvent(user_id=ids[index], event_type='application_activity',
                deduplication_key=f'application_activity:{ids[index]}:strength', occurred_at=now-timedelta(days=days),
                metadata_json={'app_code':'strength','first_opened_at':(now-timedelta(days=60)).isoformat()}))
        lead=User(display_name='Лид без входа',status='active');db.add(lead);db.flush();lead_id=str(lead.id)
        db.add(UserEmail(user_id=lead.id,email_original='lead@example.test',email_normalized='lead@example.test',source='test'))
        db.commit()
    params={'app_code':'strength','scope':'used'}
    used=client.get('/api/apps/manager/users',params=params).json()['users']
    assert [row['user_id'] for row in used]==[str(ids[1]),str(ids[2])]
    assert all(row['has_opened_app'] and row['first_opened_at'] for row in used)
    assert used[0]['has_fact'] is True and used[0]['last_workout_date'] == '2026-11-30'
    assert used[1]['has_plan'] is True and used[1]['has_fact'] is False and used[1]['last_workout_date'] is None
    active=client.get('/api/apps/manager/users',params={**params,'scope':'active'}).json()['users']
    assert [row['user_id'] for row in active]==[str(ids[1])]
    pinned=client.get('/api/apps/manager/users',params={**params,'favorite_ids':lead_id}).json()['users']
    assert pinned[0]['user_id']==lead_id and pinned[0]['has_opened_app'] is False
    all_users=client.get('/api/apps/manager/users',params={**params,'scope':'all','q':'lead@example.test'}).json()['users']
    assert [row['user_id'] for row in all_users]==[lead_id]
    assert client.get('/api/apps/manager/users',params={**params,'app_code':'unknown'}).status_code==422
    assert client.get('/api/apps/manager/users',params={**params,'favorite_ids':'not-an-id'}).status_code==422


def test_activity_is_independent_for_every_application_even_with_recent_shared_session(setup):
    client,factory,ids,sign_in=setup;sign_in(0)
    now=datetime.now(timezone.utc)
    codes=['account','strength','dqs','metabolism','recipes']
    with factory() as db:
        for model in [StrengthState,DqsState,MetabolismState]:
            for state in db.scalars(select(model)):
                state.source='admin_open'
                if model is StrengthState and state.user_id == ids[1]:
                    state.workouts=[{"date":"","exercises":[{"sets":[{"plan_reps":12}]}]}]
        for index,code in enumerate(codes):
            days=2 if index%2==0 else 45
            db.add(TelegramTrackingEvent(user_id=ids[1],event_type='application_activity',
                deduplication_key=f'application_activity:{ids[1]}:{code}',occurred_at=now-timedelta(days=days),
                metadata_json={'app_code':code,'first_opened_at':(now-timedelta(days=60)).isoformat()}))
        for path in ['/lk','/training','/dqs','/metabolism','/recipes']:
            db.add(TelegramTrackingEvent(user_id=ids[2],event_type='browser_page',occurred_at=now,
                metadata_json={'page_url':'https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai'+path}))
        # Shared native session activity is not evidence of visiting a specific application.
        db.commit()
    for index,code in enumerate(codes):
        params={'app_code':code,'scope':'used'}
        used=client.get('/api/apps/manager/users',params=params).json()['users']
        assert [row['user_id'] for row in used]==[str(ids[1])],code
        assert datetime.fromisoformat(used[0]['last_opened_at'])==now-timedelta(days=2 if index%2==0 else 45),code
        active=client.get('/api/apps/manager/users',params={**params,'scope':'active'}).json()['users']
        assert [row['user_id'] for row in active]==([str(ids[1])] if index%2==0 else []),code
    params = {'app_code': 'dashboard', 'scope': 'active'}
    assert client.get('/admin/api/apps/client-directory', params=params).status_code == 401
    with factory() as db:
        db.add(TelegramTrackingEvent(user_id=ids[2], event_type='application_activity', occurred_at=now,
            metadata_json={'app_code': 'strength'}))
        db.commit()
    token = admin_session_token("admin", int((now + timedelta(hours=1)).timestamp()))
    response = client.get('https://admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/admin/api/apps/client-directory',
        params=params, headers={'Cookie': f'{ADMIN_COOKIE}={token}'})
    assert response.status_code == 200
    assert {row['user_id'] for row in response.json()['users']} == {str(ids[1]), str(ids[2])}


def test_native_creation_is_evidence_but_import_and_admin_open_are_not(setup):
    client, factory, ids, sign_in=setup;sign_in(0)
    old=datetime.now(timezone.utc)-timedelta(days=60)
    with factory() as db:
        for index,source in [(0,'google_strength'),(1,'admin_open'),(2,'app')]:
            state=db.scalar(select(StrengthState).where(StrengthState.user_id==ids[index]))
            state.source=source;state.created_at=old;state.updated_at=datetime.now(timezone.utc)
        db.commit()
    rows=client.get('/api/apps/manager/users',params={'app_code':'strength','scope':'all'}).json()['users']
    opened={row['user_id']:row['has_opened_app'] for row in rows}
    assert opened=={str(ids[0]):False,str(ids[1]):False,str(ids[2]):True}
    assert client.get('/api/apps/manager/users',params={'app_code':'strength','scope':'used'}).json()['users']==[]
    assert client.get('/api/apps/manager/users',params={'app_code':'strength','scope':'active'}).json()['users']==[]


def test_activity_is_native_self_only_and_keeps_first_and_last_separately(setup):
    client,factory,ids,sign_in=setup
    assert client.post('/api/apps/activity',json={'app_code':'account'}).status_code==401
    sign_in(1)
    assert client.post('/api/apps/activity',json={'app_code':'strength'}).json()['recorded'] is False
    assert client.post('/api/apps/activity',json={'app_code':'account','target_user_id':str(ids[2])}).status_code==422
    assert client.post('/api/apps/activity',json={'app_code':'account'}).json()['recorded'] is True
    with factory() as db:
        event=db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type=='application_activity'))
        first=event.metadata_json['first_opened_at'];event.occurred_at=datetime.now(timezone.utc)-timedelta(days=2);db.commit()
    assert client.post('/api/apps/activity',json={'app_code':'account'}).json()['recorded'] is True
    with factory() as db:
        events=db.scalars(select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type=='application_activity')).all()
        assert len(events)==1 and events[0].user_id==ids[1] and events[0].metadata_json['first_opened_at']==first
        last=events[0].occurred_at.replace(tzinfo=timezone.utc)
        assert last>datetime.now(timezone.utc)-timedelta(minutes=1)
    sign_in(0)
    for headers in [{'X-Edabalans-Account-User':str(ids[1])},{'Referer':'https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/training?app_user='+str(ids[1])}]:
        assert client.post('/api/apps/activity',json={'app_code':'account'},headers=headers).json()['recorded'] is False
    assert client.post('/api/apps/activity',json={'app_code':'account'},headers={'Origin':'https://foreign.example'}).status_code==403
    with factory() as db:
        assert db.scalar(select(TelegramTrackingEvent).where(TelegramTrackingEvent.user_id==ids[0])) is None


def test_other_users_cannot_spoof_owner_or_read_any_managed_app(setup):
    client, factory, ids, sign_in = setup; sign_in(1)
    assert client.get('/api/apps/manager/context?email=armagedongt@gmail.com').status_code == 403
    assert client.get('/api/apps/manager/context').json()['can_manage'] is False
    assert client.get('/api/apps/manager/users').status_code == 401
    for method, path, data in [
        ('get', '/api/apps/strength', {'action': 'getWorkout', 'target_user_id': str(ids[2])}),
        ('post', f'/admin/api/apps/dqs/users/{ids[2]}/runtime', {'action': 'saveDay', 'day': '1', 'data': '{}'}),
        ('put', f'/admin/api/apps/metabolism/users/{ids[2]}/runtime', {'version': 1, 'variants': {'1': {'weight': 99}}}),
        ('get', '/api/apps/recipes', {'target_user_id': str(ids[2])}),
    ]:
        result = client.request(method, path, **({'params': data} if method == 'get' else {'json': data}))
        assert result.status_code == 401, result.text
    with factory() as db:
        assert db.scalar(select(MetabolismState).where(MetabolismState.user_id == ids[2])).version == 1
        assert db.scalar(select(AdminAppEdit.id)) is None


def test_owner_changes_only_selected_runtime_and_writes_audit(setup):
    client, factory, ids, sign_in = setup; sign_in(0); target = ids[1]
    dqs = client.post(f'/admin/api/apps/dqs/users/{target}/runtime', json={'action': 'saveDay', 'day': '1', 'data': json.dumps({'p': [0] * 17, 'd': [None] * 17})})
    assert dqs.status_code == 200 and dqs.json()['ok'], dqs.text
    meta = client.put(f'/admin/api/apps/metabolism/users/{target}/runtime', json={'variants': {'1': {'weight': 79}}, 'activeVariant': 1, 'version': 1})
    assert meta.status_code == 200 and meta.json()['version'] == 2
    strength = client.get('/api/apps/strength', params={'action': 'getWorkout', 'target_user_id': str(target), 'type': 1})
    assert strength.status_code == 200 and strength.json()['user']['email'] == 'client@example.test'
    saved = client.post('/api/apps/strength', json={'action': 'saveWorkoutTypes', 'target_user_id': str(target), 'version': 1, 'workout_types': [{'workout_type': 1, 'title': 'Верх', 'active': True}]})
    assert saved.status_code == 200 and saved.json()['ok'], saved.text
    with factory() as db:
        assert db.scalar(select(MetabolismState).where(MetabolismState.user_id == ids[0])).variants['1']['weight'] == 60
        assert db.scalar(select(MetabolismState).where(MetabolismState.user_id == target)).variants['1']['weight'] == 79
        edits = db.scalars(select(AdminAppEdit).where(AdminAppEdit.target_user_id == target)).all()
        assert {'dqs', 'strength', 'metabolism'} <= {edit.app_code for edit in edits}
        assert all(edit.admin_username == f'account:{ids[0]}' for edit in edits)


@pytest.mark.parametrize('manager', ['owner', 'admin'])
def test_manager_prepares_strength_before_client_access_without_granting_it(setup, manager):
    client, factory, ids, sign_in = setup
    target = ids[1]
    base = f'/admin/api/apps/strength/users/{target}'
    with factory() as db:
        db.delete(db.scalar(select(StrengthState).where(StrengthState.user_id == target)))
        db.commit()
    assert client.post(base + '/open').status_code == 401
    sign_in(2)
    assert client.post(base + '/open').status_code == 401
    if manager == 'owner':
        sign_in(0)
        actor = f'account:{ids[0]}'
    else:
        client.cookies.clear()
        assert client.post('/admin/api/login', json={'username': 'admin', 'password': 'admin-test'}).status_code == 200
        actor = 'admin'
    detail = client.get(base).json()
    assert detail['has_access'] is False and detail['has_state'] is False
    opened = client.post(base + '/open')
    assert opened.status_code == 200, opened.text
    assert opened.json()['created'] is True
    version = opened.json()['version']
    assert client.post(base + '/open').json()['created'] is False
    saved = client.post('/api/apps/strength', json={
        'action': 'saveSession', 'target_user_id': str(target), 'workout_type': 1, 'version': version,
        'session': {'date': '', 'exercises': [{'exercise_id': 'bench-press', 'sets': [
            {'set_number': 1, 'plan_weight': 20, 'plan_reps': 12},
        ]}]},
    })
    assert saved.status_code == 200 and saved.json()['ok'], saved.text
    loaded = client.get('/api/apps/strength', params={'action': 'getWorkout', 'target_user_id': str(target), 'type': 1})
    assert loaded.json()['ok'] and loaded.json()['user']['user_id'] == str(target)
    assert client.get(base).json()['has_access'] is False
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == target))
        assert state.source == 'admin_open'
        assert state.workouts[0]['exercises'][0]['sets'][0]['plan_reps'] == 12
        assert db.scalar(select(StrengthState).where(StrengthState.user_id == ids[2])).workouts == []
        assert db.scalar(select(UserAccess.id).where(UserAccess.user_id == target)) is None
        assert db.scalar(select(TelegramTrackingEvent.id).where(TelegramTrackingEvent.user_id == target)) is None
        edits = db.scalars(select(AdminAppEdit).where(AdminAppEdit.target_user_id == target)).all()
        assert sorted(edit.action for edit in edits) == ['open_empty_state', 'saveSession']
        assert all(edit.admin_username == actor for edit in edits)
    client.cookies.clear()
    sign_in(1)
    assert client.post(base + '/open').status_code == 401
    assert client.get('/api/apps/strength', params={'action': 'getWorkout', 'type': 1}).json()['ok'] is False
    assert client.post('/api/apps/strength', json={'action': 'saveSession', 'workout_type': 1,
        'version': saved.json()['version'], 'session': saved.json()['session']}).json()['ok'] is False


def test_recipes_keep_selected_client_products_private_and_audited(setup):
    client, factory, ids, sign_in = setup; sign_in(0)
    path = f'/api/apps/recipes/products?target_user_id={ids[1]}'
    created = client.post(path, json={'name': 'Личный продукт', 'protein': 2, 'fat': 3, 'carbohydrate': 4, 'calories': 50})
    assert created.status_code == 200 and created.json()['ok'], created.text
    product_id = created.json()['product']['id']
    assert len(client.get(path).json()['products']) == 1
    assert client.get(f'/api/apps/recipes/products?target_user_id={ids[2]}').json()['products'] == []
    assert client.delete(f'/api/apps/recipes/products/{product_id}?target_user_id={ids[2]}').status_code == 404
    with factory() as db:
        product = db.scalar(select(NutritionProduct).where(NutritionProduct.owner_user_id == ids[1]))
        assert str(product.id) == product_id
        assert db.scalar(select(AdminAppEdit).where(AdminAppEdit.app_code == 'recipes')).target_user_id == ids[1]


@pytest.mark.parametrize('invalid_session', ['revoked', 'expired', 'password_changed'])
def test_owner_capability_follows_live_native_session(setup, invalid_session):
    client, factory, ids, sign_in = setup; sign_in(0)
    with factory() as db:
        row = db.scalar(select(AccountSession).where(AccountSession.user_id == ids[0]))
        if invalid_session == 'revoked': row.revoked_at = datetime.now(timezone.utc)
        elif invalid_session == 'expired': row.expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
        else: db.get(AccountCredential, ids[0]).password_version += 1
        db.commit()
    assert client.get('/api/apps/manager/users').status_code == 401
    assert client.get('/api/apps/recipes', params={'target_user_id': str(ids[1])}).status_code == 401


def test_owner_write_rejects_foreign_origin(setup):
    client, _, ids, sign_in = setup; sign_in(0)
    response = client.post(f'/admin/api/apps/dqs/users/{ids[1]}/runtime', headers={'Origin': 'https://foreign.example'}, json={'action': 'saveDay'})
    assert response.status_code == 403


def test_directory_lists_all_clients_with_pagination_and_name_or_alias_search(setup):
    client, factory, ids, sign_in = setup; sign_in(0)
    with factory() as db:
        for i in range(103):
            user = User(display_name=f'Z{i:03}', status='active'); db.add(user); db.flush()
            db.add(UserEmail(user_id=user.id, email_original=f'z{i}@example.test', email_normalized=f'z{i}@example.test', source='test'))
        db.add(User(display_name='😀', status='active')); db.add(User(display_name='Без почты', status='active'))
        db.add(UserEmail(user_id=ids[1], email_original='alias@example.test', email_normalized='alias@example.test', is_primary=False, source='test')); db.commit()
    first = client.get('/api/apps/manager/users').json(); second = client.get('/api/apps/manager/users?offset=100').json()
    assert first['more'] is True and len(first['users']) == 100 and second['more'] is False
    assert len({user['user_id'] for user in first['users']+second['users']}) == 106
    assert all(user['email'] for user in first['users']+second['users'])
    assert client.get('/api/apps/manager/users', params={'q': 'Без почты'}).json()['users'] == []
    for query in ['Клиент', 'alias@example.test']:
        result = client.get('/api/apps/manager/users', params={'q': query}).json()
        assert str(ids[1]) in {row['user_id'] for row in result['users']}


def test_existing_admin_basic_and_cookie_entries_keep_managed_apis(setup):
    client, factory, ids, _ = setup
    denied = client.get(f'/admin/api/apps/dqs/users/{ids[1]}')
    assert denied.status_code == 401 and denied.headers['www-authenticate'] == 'Basic realm="Edabalans CRM"'
    with factory() as db:
        resource = Resource(code="strength", name="Силовые", status="active"); db.add(resource); db.flush()
        db.add(UserAccess(user_id=ids[1], resource_id=resource.id, source="test", granted_at=datetime.now(timezone.utc))); db.commit()
    basic = ("admin", "admin-test")
    for code in ["dqs", "metabolism", "strength"]:
        assert client.get(f'/admin/api/apps/{code}/users/{ids[1]}', auth=basic).status_code == 200
    assert client.post(f'/admin/api/apps/strength/users/{ids[1]}/open', auth=basic).status_code == 200
    assert client.post(f'/admin/api/apps/dqs/users/{ids[1]}/runtime', auth=basic, json={"action": "openUser"}).status_code == 200
    assert client.get(f'/admin/api/apps/metabolism/users/{ids[1]}/runtime', auth=basic).status_code == 200
    assert client.put(f'/admin/api/apps/metabolism/users/{ids[1]}/runtime', auth=basic, json={"variants": {"1": {"weight": 70}}, "activeVariant": 1, "version": 1}).status_code == 200
    assert client.post('/admin/api/login', json={"username": basic[0], "password": basic[1]}).status_code == 200
    assert client.get(f'/admin/api/apps/dqs/users/{ids[1]}').status_code == 200


def test_native_owner_cannot_mutate_strength_by_cross_site_get(setup):
    client, factory, ids, sign_in = setup; sign_in(0)
    with factory() as db:
        row = db.scalar(select(StrengthState).where(StrengthState.user_id == ids[1]))
        row.hidden_exercises = [{"exercise_id": "bench-press", "workout_type": 1, "active": True}]; db.commit()
    response = client.get('/api/apps/strength', params={"action": "saveExerciseSettings", "target_user_id": str(ids[1]), "workout_type": 1, "version": 1}, headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Referer": "https://foreign.example/"})
    assert response.status_code == 405, response.text
    with factory() as db:
        row = db.scalar(select(StrengthState).where(StrengthState.user_id == ids[1]))
        assert row.version == 1 and row.hidden_exercises == [{"exercise_id": "bench-press", "workout_type": 1, "active": True}]
        assert db.scalar(select(AdminAppEdit.id)) is None


def test_native_client_strength_writes_require_post_and_trusted_browser_context(setup):
    from app.legal_service import accept_current_legal_documents, current_legal_versions

    client, factory, ids, sign_in = setup
    sign_in(1)
    with factory() as db:
        resource = Resource(code="strength", name="Силовые", status="active")
        db.add(resource)
        db.flush()
        db.add(UserAccess(user_id=ids[1], resource_id=resource.id, source="test", granted_at=datetime.now(timezone.utc)))
        accept_current_legal_documents(db, ids[1], list(current_legal_versions()), source="test")
        db.commit()

    endpoint = "/api/apps/strength"
    assert client.get(endpoint, params={"action": "openUser"}).json()["user"]["user_id"] == str(ids[1])
    body = {"action": "saveExerciseSettings", "workout_type": 1, "version": 1,
            "exercises": [{"exercise_id": "fixture-exercise", "active": True}]}
    good_headers = {"Sec-Fetch-Site": "same-origin", "Origin": str(client.base_url)}
    saved = client.post(endpoint, json=body, headers=good_headers)
    assert saved.status_code == 200 and saved.json()["ok"]
    saved_version = saved.json()["version"]
    body["version"] = saved_version
    assert client.get(endpoint, params={"action": body["action"]}).status_code == 405
    assert client.post(endpoint, json=body, headers={"Sec-Fetch-Site": "none"}).status_code == 403
    assert client.post(endpoint, json=body, headers={"Origin": "https://unrelated.invalid"}).status_code == 403
    with factory() as db:
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == ids[1]))
        assert state.version == saved_version
        assert state.hidden_exercises == [{"exercise_id": "fixture-exercise", "active": True, "workout_type": 1}]


def test_account_selection_is_request_scoped_and_retains_the_real_owner(setup):
    client, factory, ids, sign_in = setup; sign_in(0)
    with factory() as db:
        resource = Resource(code='ACCESS_MASTERCLASS',name='Мастер-класс',status='active'); db.add(resource); db.flush()
        db.add(UserAccess(user_id=ids[1],resource_id=resource.id,source='test',granted_at=datetime.now(timezone.utc))); db.commit()
    selected = {'X-Edabalans-Account-User': str(ids[1])}
    assert client.get('/api/account-auth/session', headers=selected).json()['email'] == 'client@example.test'
    account = client.get('/api/account-auth/account', headers=selected)
    assert account.status_code == 200, account.text
    manager = account.json()['account_manager']
    assert next(course for course in account.json()['courses'] if course['code']=='masterclass')['owned'] is True
    own = client.get('/api/account-auth/account').json()
    assert next(course for course in own['courses'] if course['code']=='masterclass')['owned'] is False
    assert manager['actor']['user_id'] == str(ids[0]) and manager['selected']['user_id'] == str(ids[1])
    assert account.headers['cache-control'] == 'no-store'
    # A different tab's request has no selected-user header and keeps the owner.
    assert client.get('/api/account-auth/session').json()['email'] == 'armagedongt@gmail.com'
    assert client.get('/api/apps/manager/context', headers=selected).json()['can_manage'] is False
    assert client.get('/api/apps/manager/users', headers=selected).status_code == 200
    assert client.get('/admin/api/apps/users?app_code=dqs', headers=selected).status_code == 401
    with factory() as db:
        assert db.scalar(select(AccountSession).where(AccountSession.user_id == ids[0])).revoked_at is None


@pytest.mark.parametrize('target', ['owner', 'other'])
def test_account_selection_cannot_be_forged_by_an_ordinary_user(setup, target):
    client, _, ids, sign_in = setup; sign_in(1)
    headers = {'X-Edabalans-Account-User': str(ids[0] if target == 'owner' else ids[2])}
    for path in ['/api/account-auth/session', '/api/account-auth/account', '/api/apps/manager/users']:
        assert client.get(path, headers=headers).status_code == 403
    assert client.get('/api/account-auth/session?account_user='+str(ids[2])).json()['email'] == 'client@example.test'
    assert 'account_manager' not in client.get('/api/account-auth/account').json()


@pytest.mark.parametrize('invalid_session', ['revoked', 'expired', 'password_changed'])
def test_selected_account_requires_the_owners_live_session(setup, invalid_session):
    client, factory, ids, sign_in = setup; sign_in(0)
    with factory() as db:
        row = db.scalar(select(AccountSession).where(AccountSession.user_id == ids[0]))
        if invalid_session == 'revoked': row.revoked_at = datetime.now(timezone.utc)
        elif invalid_session == 'expired': row.expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
        else: db.get(AccountCredential, ids[0]).password_version += 1
        db.commit()
    assert client.get('/api/account-auth/account', headers={'X-Edabalans-Account-User':str(ids[1])}).status_code == 401


def test_selected_account_validates_target_origin_and_sensitive_actions(setup):
    client, factory, ids, sign_in = setup; sign_in(0)
    assert client.get('/api/account-auth/session', headers={'X-Edabalans-Account-User':'bad'}).status_code == 422
    assert client.get('/api/account-auth/session', headers={'X-Edabalans-Account-User':'00000000-0000-0000-0000-000000000000'}).status_code == 404
    headers = {'X-Edabalans-Account-User':str(ids[1])}
    assert client.get('/api/account-auth/account', headers={**headers,'Origin':'https://foreign.example'}).status_code == 403
    for path in ['/api/payments/robokassa/account-offers/checkout','/api/masterclass/checkout','/api/account-auth/legal-acceptances','/api/account/legal-acceptances']:
        assert client.post(path, headers=headers, json={}).status_code == 403
    from app.legal_service import current_legal_versions
    from app.models import UserLegalAcceptance
    assert client.post('/api/account/legal-acceptances',headers=headers,json={'email':'client@example.test','document_codes':list(current_legal_versions())}).status_code == 403
    with factory() as db:
        assert db.scalar(select(UserLegalAcceptance.id).where(UserLegalAcceptance.user_id==ids[1])) is None
    # A target merged out of CRM cannot keep being selected from an old link.
    with factory() as db:
        db.get(User, ids[1]).merged_into_user_id = ids[2]; db.commit()
    assert client.get('/api/account-auth/account', headers=headers).status_code == 404


def test_selected_account_writes_only_its_own_data_and_logs_the_owner(setup):
    from app.legal_service import accept_current_legal_documents, current_legal_versions
    client, factory, ids, sign_in = setup; sign_in(0)
    with factory() as db:
        resource = Resource(code='recipes',name='Рецепты',status='active'); db.add(resource); db.flush()
        for user_id in ids:
            db.add(UserAccess(user_id=user_id,resource_id=resource.id,source='test',granted_at=datetime.now(timezone.utc)))
            accept_current_legal_documents(db,user_id,list(current_legal_versions()),source='test')
        db.commit()
    headers = {'X-Edabalans-Account-User':str(ids[1])}
    response = client.post('/api/apps/recipes/products',headers=headers,json={'name':'Личный продукт','protein':2,'fat':3,'carbohydrate':4,'calories':50})
    assert response.status_code == 200, response.text
    product_id = response.json()['product']['id']
    assert len(client.get('/api/apps/recipes/products',headers=headers).json()['products']) == 1
    assert client.get('/api/apps/recipes/products').json()['products'] == []
    assert client.get('/api/apps/recipes/products',headers={'X-Edabalans-Account-User':str(ids[2])}).json()['products'] == []
    assert client.delete('/api/apps/recipes/products/'+product_id,headers={'X-Edabalans-Account-User':str(ids[2])}).status_code == 404
    with factory() as db:
        product = db.scalar(select(NutritionProduct).where(NutritionProduct.name=='Личный продукт'))
        assert product.owner_user_id == ids[1]
        edit = db.scalar(select(AdminAppEdit).where(AdminAppEdit.app_code=='account'))
        assert edit.target_user_id == ids[1] and edit.admin_username == f'account:{ids[0]}'
        assert edit.details['path'] == '/api/apps/recipes/products'
