import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault('DATABASE_URL', 'postgresql+psycopg://test:test@127.0.0.1:5432/test')

from app import endurance_routes
from app.auth import ADMIN_COOKIE, admin_session_token
from app.config import get_settings
from app.endurance_store import StateError, TrainingStore
from app.main import app

AUTH = ('endurance-owner', 'synthetic-endurance-password')
WRITE = {'Origin': 'http://testserver', 'X-Endurance-Request': '1'}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv('ADMIN_USERNAME', AUTH[0])
    monkeypatch.setenv('ADMIN_PASSWORD', AUTH[1])
    monkeypatch.setenv('ENDURANCE_ROOT', str(tmp_path))
    get_settings.cache_clear()
    # Upload behavior is independent of the test runner's available disk space.
    usage = shutil._ntuple_diskusage(10**12, 0, 10**12)
    monkeypatch.setattr(endurance_routes.shutil, 'disk_usage', lambda _: usage)
    (tmp_path / 'app').mkdir()
    (tmp_path / 'app' / 'index.html').write_text('<h1>Private synthetic app</h1>', encoding='utf-8')
    (tmp_path / 'app' / 'store.js').write_text('/* synthetic code */', encoding='utf-8')
    storage = TrainingStore(tmp_path / 'store')
    storage.read()
    client = TestClient(app)
    client.auth = AUTH
    yield client, storage, tmp_path
    get_settings.cache_clear()


def journal(key='workout-1', **extra):
    return {'version': 2, 'workouts': [{'id': key, 'date': '2025-01-03', 'title': 'Тестовая поездка',
                                     'sport': 'ride', 'seconds': 3600, 'types': [], **extra}]}


def packet(key, revision, **values):
    return {'request_id': key, 'expected_revision': revision, 'values': values}


@pytest.mark.parametrize('path', ['/admin/endurance/', '/admin/endurance/store.js',
                                  '/admin/endurance/dqs/', '/admin/api/endurance/dqs/state',
                                  '/admin/api/endurance/strength',
                                  '/admin/api/endurance/state', '/admin/api/endurance/files',
                                  '/admin/api/endurance/files/'+'a'*64, '/admin/api/endurance/nutrition/state'])
def test_admin_is_required_before_any_private_page_asset_or_data(path, setup):
    client, _, _ = setup
    client.auth = None
    response = client.get(path, follow_redirects=False)
    assert response.status_code == (303 if path in {'/admin/endurance/', '/admin/endurance/dqs/'} else 401)
    assert 'Private synthetic' not in response.text
    assert response.headers['cache-control'] == 'no-store'
    client.cookies.set(ADMIN_COOKIE, admin_session_token(AUTH[0], 4102444800))
    if path in ['/admin/endurance/', '/admin/endurance/store.js', '/admin/api/endurance/state', '/admin/api/endurance/files']:
        assert client.get(path).status_code == 200


def test_state_is_server_persisted_versioned_idempotent_and_preserves_old_data(setup):
    client, storage, _ = setup
    first = packet('initial', 0, journal=journal(), plans=[], profile={'measurements': [{'date':'2025-01-03','ftp':200,'weight':None,'method':'test'}]}, goals={})
    assert client.post('/admin/api/endurance/state', json=first, headers=WRITE).json()['revision'] == 1
    assert client.post('/admin/api/endurance/state', json=first, headers=WRITE).json()['revision'] == 1
    stale = packet('stale', 0, journal=journal('different'))
    assert client.post('/admin/api/endurance/state', json=stale, headers=WRITE).status_code == 409
    reused = dict(first, values={'journal': journal('different')})
    assert client.post('/admin/api/endurance/state', json=reused, headers=WRITE).status_code == 409
    update = packet('parameters', 1, profile={'measurements': [{'ftp': 250, 'date': '2025-01-03', 'method': 'synthetic'}]})
    assert client.post('/admin/api/endurance/state', json=update, headers=WRITE).json()['revision'] == 2
    second = TestClient(app)
    second.auth = AUTH
    state = second.get('/admin/api/endurance/state').json()
    assert state['revision'] == 2
    assert state['values']['journal'] == journal()
    assert state['values']['profile']['measurements'][0]['ftp'] == 250
    assert storage.read() == state


@pytest.mark.parametrize('headers', [{}, {'Origin': 'https://other.example', 'X-Endurance-Request': '1'},
                                     {'Origin': 'http://testserver'}])
def test_cross_origin_and_simple_requests_cannot_write(headers, setup):
    client, storage, _ = setup
    response = client.post('/admin/api/endurance/state', json=packet('forged', 0, journal=journal()), headers=headers)
    assert response.status_code == 403
    data = b'activity'
    key = hashlib.sha256(data).hexdigest()
    response = client.put('/admin/api/endurance/files/'+key, content=data, headers={**headers, 'X-File-Name': 'test.fit'})
    assert response.status_code == 403
    assert storage.read()['revision'] == 0
    assert storage.list_files() == []


def test_invalid_state_and_missing_original_are_rejected_without_writing(setup):
    client, storage, _ = setup
    for values in [{'unknown': {}}, {'journal': journal(fileHash='a'*64)},
                   {'journal': journal(date='not-a-date')}, {'plans': [{'id': 'bad', 'date': 'bad'}]},
                   {'journal': journal(seconds=-1)}, {'profile': {'measurements': [{'ftp': 'unknown'}]}},
                   {'journal': {'workouts': [journal()['workouts'][0]]*2}}]:
        response = client.post('/admin/api/endurance/state', json=packet('invalid', 0, **values), headers=WRITE)
        assert response.status_code == 400
    assert storage.read()['values'] == {}
    assert storage.read()['revision'] == 0


def test_original_upload_checksum_dedup_download_and_journal_reference(setup):
    client, storage, _ = setup
    body = b'synthetic original FIT bytes'
    key = hashlib.sha256(body).hexdigest()
    headers = {**WRITE, 'X-File-Name': 'activities/test.fit'}
    url = '/admin/api/endurance/files/'+key
    assert client.put(url, content=body, headers=headers).status_code == 200
    assert client.put(url, content=body, headers=headers).status_code == 200
    assert len(client.get('/admin/api/endurance/files').json()['files']) == 1
    downloaded = client.get(url)
    assert downloaded.content == body
    assert 'attachment' in downloaded.headers['content-disposition']
    assert downloaded.headers['cache-control'] == 'no-store'
    saved = client.post('/admin/api/endurance/state', json=packet('original', 0, journal=journal(fileHash=key)), headers=WRITE)
    assert saved.status_code == 200
    assert storage.read()['values']['journal']['workouts'][0]['fileHash'] == key
    assert list(storage.originals.glob('.incoming-*')) == []


def test_upload_limit_bad_checksum_and_json_limit_leave_no_partial_original(setup, monkeypatch):
    client, storage, _ = setup
    monkeypatch.setattr(endurance_routes, 'MAX_FILE_BYTES', 3)
    headers = {**WRITE, 'X-File-Name': 'test.fit'}
    assert client.put('/admin/api/endurance/files/'+'a'*64, content=b'abcd', headers=headers).status_code == 413
    assert client.put('/admin/api/endurance/files/'+'a'*64, content=b'abc', headers=headers).status_code == 400
    assert list(storage.originals.iterdir()) == []
    monkeypatch.setattr(endurance_routes, 'MAX_STATE_BYTES', 10)
    assert client.post('/admin/api/endurance/state', json=packet('large', 0, journal=journal()), headers=WRITE).status_code == 413
    assert storage.read()['revision'] == 0


def test_private_assets_cannot_escape_and_page_has_csp(setup):
    client, _, root = setup
    (root / 'private.txt').write_text('must not be served', encoding='utf-8')
    response = client.get('/admin/endurance/')
    assert response.status_code == 200
    assert "connect-src 'self'" in response.headers['content-security-policy']
    assert response.headers['x-robots-tag'] == 'noindex, noarchive'
    assert client.get('/admin/endurance/%2e%2e%2fprivate.txt').status_code == 404
    assert client.get('/admin/endurance/README.md').status_code == 404


def test_private_dqs_uses_canonical_app_and_hashed_scripts_without_inline_personal_data(setup):
    client, _, root = setup
    assert client.get('/admin/endurance/dqs/').status_code == 503
    (root / 'app' / 'dqs-bootstrap.js').write_text('/* private transport */', encoding='utf-8')
    response = client.get('/admin/endurance/dqs/')
    assert response.status_code == 200
    assert endurance_routes.DQS_TEMPLATE.read_text(encoding='utf-8') in response.text
    assert '/admin/endurance/dqs-bootstrap.js' in response.text
    policy = response.headers['content-security-policy']
    assert "script-src 'self' 'sha256-" in policy
    assert "script-src-attr 'unsafe-inline'" in policy
    assert "'unsafe-eval'" not in policy
    assert response.headers['cache-control'] == 'no-store'
    assert client.post('/admin/api/endurance/dqs/state', json={}).status_code == 405


def test_private_dqs_projects_only_native_portions_and_flags_and_preserves_unknown(setup, monkeypatch):
    client, _, root = setup
    source = root / 'published.json'
    monkeypatch.setenv('ENDURANCE_NUTRITION_STATE', str(source))
    portions = [0] * 17
    portions[0] = 1.5
    flags = [None] * 17
    flags[0] = True
    flags[1] = False
    payload = {'ok': True, 'revision': 8, 'records': ['private-food-title'], 'days': [
        {'date': '2025-01-03', 'dqs_input': {'p': portions, 'd': flags}, 'notes': 'private note'},
        {'date': '2025-01-04', 'dqs_input': {'p': None, 'd': flags}},
        {'date': '2025-01-05', 'dqs_input': {'p': [0] * 17, 'd': [None] * 17}},
    ]}
    source.write_text(json.dumps(payload), encoding='utf-8')
    before = source.read_bytes()
    response = client.get('/admin/api/endurance/dqs/state')
    assert response.status_code == 200
    data = response.json()
    assert data['startDate'] == '2025-01-03'
    assert data['version'] == 8 and data['activeDay'] == 3 and data['readOnly'] is True
    assert len(data['days']) == 30
    assert data['days'][0] == {'v': 2, 'p': portions, 'd': flags}
    assert data['days'][1] is None
    assert data['days'][2]['d'] == [None] * 17
    assert 'private-food-title' not in response.text and 'private note' not in response.text
    assert response.headers['cache-control'] == 'no-store'
    assert source.read_bytes() == before
    assert client.get('/admin/api/endurance/dqs/state?from=2025-01-04').json()['activeDay'] == 2
    assert client.get('/admin/api/endurance/dqs/state?from=2026-01-01').status_code == 404
    for bad in ['20250103', '2025-1-3', 'not-a-date']:
        assert client.get('/admin/api/endurance/dqs/state', params={'from': bad}).status_code == 400
    payload['days'][0]['dqs_input']['p'][0] = .25
    source.write_text(json.dumps(payload), encoding='utf-8')
    assert client.get('/admin/api/endurance/dqs/state').status_code == 503


def test_strength_reads_only_canonical_owner_without_initializing_or_copying_state(setup, monkeypatch):
    from sqlalchemy import create_engine, select, func
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.database import Base, get_db
    from app.models import User, UserEmail, StrengthState
    from app.models import ManagedDocumentVersion
    from app.managed_documents import ensure_seed_document
    from app.strength_energy import RULES_TYPE, RULES_KEY, SEED
    from app import app_management
    client, _, _ = setup
    engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def database():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = database
    monkeypatch.setattr(app_management, 'OWNER_EMAIL', 'owner@example.test')
    try:
        assert client.get('/admin/api/endurance/strength').status_code == 404
        with factory() as db:
            owner, other = User(display_name='Owner'), User(display_name='Other')
            db.add_all([owner, other]); db.flush()
            db.add(UserEmail(user_id=owner.id, email_original='owner@example.test', email_normalized='owner@example.test', is_primary=True, source='test'))
            db.commit(); owner_id, other_id = owner.id, other.id
        empty = client.get('/admin/api/endurance/strength').json()
        assert empty['sessions'] == [] and empty['version'] is None
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(StrengthState)) == 0
            assert db.scalar(select(func.count()).select_from(ManagedDocumentVersion)) == 0
            workouts = [{'session_id': 'real', 'date': '2026-12-01', 'actual_duration_minutes': 45,
                         'exercises': [{'exercise_id': 'test', 'sets': [{'fact_reps': 8, 'plan_reps': 10}]}]},
                        {'session_id': 'example', 'source': 'model_example_at_owner_request', 'exercises': []}]
            db.add_all([StrengthState(user_id=owner_id, workouts=workouts, version=7),
                        StrengthState(user_id=other_id, workouts=[{'session_id': 'must-not-leak'}])])
            ensure_seed_document(db, document_type=RULES_TYPE, document_key=RULES_KEY, schema_version=1, payload=SEED.model_dump())
            db.commit()
        response = client.get('/admin/api/endurance/strength', params={'user': str(other_id)})
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        data = response.json()
        assert data['version'] == 7 and len(data['sessions']) == 1
        assert data['sessions'][0]['actual_duration_minutes'] == 45
        assert data['sets'][0]['fact_reps'] == 8
        assert data['energy_version'] == 1 and data['energy_rules'] == SEED.model_dump()
        assert data['link'].endswith(str(owner_id))
        assert 'must-not-leak' not in response.text and 'example_restore_token' not in response.text
        with factory() as db:
            state = db.scalar(select(StrengthState).where(StrengthState.user_id == owner_id))
            assert state.workouts == workouts and state.version == 7
            assert db.scalar(select(func.count()).select_from(StrengthState)) == 2
            assert db.scalar(select(func.count()).select_from(ManagedDocumentVersion)) == 1
        assert client.post('/admin/api/endurance/strength', json={}).status_code == 405
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_snapshot_restores_state_and_preserves_original_references(setup):
    _, storage, root = setup
    storage.apply(packet('first', 0, journal=journal()))
    target = root / 'verified-snapshot.sqlite3'
    storage.snapshot(target)
    with pytest.raises(StateError):
        storage.snapshot(target)
    storage.apply(packet('later', 1, journal=journal('changed')))
    restored_root = root / 'restored'
    restored_root.mkdir()
    shutil.copyfile(target, restored_root / 'training.sqlite3')
    restored = TrainingStore(restored_root).read()
    assert restored['revision'] == 1
    assert restored['values']['journal'] == journal()
    with sqlite3.connect(target) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'


def test_full_import_has_a_verified_backup_of_the_previous_state(setup):
    _, storage, _ = setup
    storage.apply(packet('before', 0, journal=journal()))
    storage.apply(packet('full-import', 1, journal=journal('imported'), profile={'measurements': [{'date':'2025-01-03','ftp':200,'weight':None,'method':'test'}]}, plans=[]))
    snapshots = list((storage.root / 'backups').glob('*-import-full-import.sqlite3'))
    assert len(snapshots) == 1
    with sqlite3.connect(snapshots[0]) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert conn.execute('SELECT revision FROM meta').fetchone()[0] == 1
        assert json.loads(conn.execute("SELECT payload FROM state WHERE key='journal'").fetchone()[0]) == journal()


def test_nutrition_reads_published_committed_state_and_rejects_writes(setup, monkeypatch):
    client, _, root = setup
    reader = root / 'web-state.json'
    reader.write_text(json.dumps({'ok':True,'revision':7,'days':[{'date':'2025-01-03','expense_kcal':1900,'balance_kcal':-100}]}), encoding='utf-8')
    monkeypatch.setenv('ENDURANCE_NUTRITION_STATE', str(reader))
    response = client.get('/admin/api/endurance/nutrition/state?reader=/untrusted/path')
    assert response.status_code == 200
    assert response.json()['days'][0]['balance_kcal'] == -100
    assert response.headers['cache-control'] == 'no-store'
    assert client.post('/admin/api/endurance/nutrition/state', json={}).status_code == 405
    replacement = root / 'next.json'
    replacement.write_text(json.dumps({'ok':True,'revision':8,'days':[]}), encoding='utf-8')
    os.replace(replacement, reader)
    assert client.get('/admin/api/endurance/nutrition/state').json()['revision'] == 8
    reader.unlink()
    assert client.get('/admin/api/endurance/nutrition/state').status_code == 503
