"""Owner's existing admin session fronts the isolated private training runtime."""
from contextlib import closing
import base64
from datetime import date, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import re
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.security import HTTPBasicCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from app.auth import admin_identity, security
from app.endurance_store import HASH, StateError, TrainingStore
from app.database import get_db
from app.models import StrengthState

router = APIRouter()
PRIVATE = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-Robots-Tag': 'noindex, noarchive'}
CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'"
MAX_STATE_BYTES = 32 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024
DQS_TEMPLATE = Path(__file__).with_name('static') / 'apps' / 'dqs.html'


def private_root():
    return Path(os.environ.get('ENDURANCE_ROOT', '/srv/private-endurance'))


def store():
    return TrainingStore(private_root() / 'store')


def authenticated(request, credentials, page=False):
    if not admin_identity(request, credentials):
        if page:
            return RedirectResponse('/admin?next=/admin/endurance/', status_code=303, headers=PRIVATE)
        raise HTTPException(401, detail='admin authentication required', headers=PRIVATE)
    return None


def same_origin_write(request):
    expected = f'{request.url.scheme}://{request.url.netloc}'
    if request.headers.get('origin') != expected or request.headers.get('x-endurance-request') != '1':
        raise HTTPException(403, detail='same-origin request required', headers=PRIVATE)


def state_error(exc):
    return JSONResponse({'detail': str(exc)}, status_code=exc.status, headers=PRIVATE)


@router.get('/admin/endurance', include_in_schema=False)
@router.get('/admin/endurance/', include_in_schema=False)
def endurance_index(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    denied = authenticated(request, credentials, page=True)
    if denied:
        return denied
    if not request.url.path.endswith('/'):
        return RedirectResponse('/admin/endurance/', status_code=307, headers=PRIVATE)
    target = private_root() / 'app' / 'index.html'
    if not target.is_file():
        raise HTTPException(503, detail='private application is not installed', headers=PRIVATE)
    return FileResponse(target, headers={**PRIVATE, 'Content-Security-Policy': CSP})


@router.get('/admin/endurance/dqs/', include_in_schema=False)
def endurance_dqs_page(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    denied = authenticated(request, credentials, page=True)
    if denied:
        return denied
    # Render the canonical application, not a separately maintained DQS template.
    if not (private_root() / 'app' / 'dqs-bootstrap.js').is_file():
        raise HTTPException(503, detail='private DQS adapter is not installed', headers=PRIVATE)
    template = DQS_TEMPLATE.read_text(encoding='utf-8')
    inline_hashes = []
    for attrs, body in re.findall(r'<script\b([^>]*)>(.*?)</script\s*>', template, re.I | re.S):
        if not re.search(r'\bsrc\s*=', attrs, re.I):
            inline_hashes.append("'sha256-" + base64.b64encode(sha256(body.encode()).digest()).decode() + "'")
    policy = CSP.replace("script-src 'self';", "script-src 'self' " + ' '.join(inline_hashes) + "; script-src-attr 'unsafe-inline';")
    html = '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DQS · Личный дневник</title><script src="/admin/endurance/dqs-bootstrap.js"></script></head><body>' + template + '</body></html>'
    return HTMLResponse(html, headers={**PRIVATE, 'Content-Security-Policy': policy})


@router.get('/admin/endurance/{asset_path:path}', include_in_schema=False)
def endurance_asset(asset_path: str, request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    root = (private_root() / 'app').resolve()
    target = (root / asset_path).resolve()
    if not target.is_relative_to(root) or not target.is_file() or target.suffix.lower() not in {'.js', '.css', '.svg', '.woff2', '.txt'}:
        raise HTTPException(404, detail='asset not found', headers=PRIVATE)
    return FileResponse(target, headers=PRIVATE)


@router.get('/admin/api/endurance/state', include_in_schema=False)
def endurance_state(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    try:
        return JSONResponse(store().read(), headers=PRIVATE)
    except (OSError, sqlite3.Error):
        raise HTTPException(503, detail='private training storage is unavailable', headers=PRIVATE)


@router.get('/admin/api/endurance/strength', include_in_schema=False)
def endurance_strength(request: Request, credentials: HTTPBasicCredentials | None = Depends(security),
                       db: Session = Depends(get_db)):
    authenticated(request, credentials)
    from app.app_management import favorites_owner
    from app.app_routes import strength_payload
    from app.managed_documents import active_document
    from app.strength_energy import RULES_TYPE, RULES_KEY
    try:
        # The same canonical owner as the native apps; no browser-selected person.
        owner = favorites_owner(db, request)
        state = db.scalar(select(StrengthState).where(StrengthState.user_id == owner.id))
        data = strength_payload(db, state, owner.id, 1) if state else {'sessions': [], 'sets': [], 'version': None}
        sessions = [{key: row.get(key) for key in ('session_id', 'session_number', 'date', 'date_unknown',
                    'actual_duration_minutes', 'source')} for row in data['sessions']
                    if not str(row.get('source') or '').startswith('model_example')]
        ids = {row['session_id'] for row in sessions}
        sets = [{key: row.get(key) for key in ('session_id', 'exercise_id', 'fact_reps', 'plan_reps', 'plan_weight', 'role', 'rpe')}
                for row in data['sets'] if row['session_id'] in ids]
        energy = active_document(db, RULES_TYPE, RULES_KEY)
        catalog = [{key: row.get(key) for key in ('exercise_id', 'energy_category', 'energy_unit')}
                   for row in data.get('exercise_catalog', [])]
        return JSONResponse({'ok': True, 'version': data['version'], 'sessions': sessions, 'sets': sets,
                             'exercise_catalog': catalog, 'energy_version': energy.version_no if energy else None,
                             'energy_rules': energy.payload if energy and energy.schema_version == 1 else None,
                             'link': '/admin/strength?user=' + str(owner.id)}, headers=PRIVATE)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, detail=exc.detail, headers=PRIVATE)
    except SQLAlchemyError:
        raise HTTPException(503, detail='Силовые временно недоступны', headers=PRIVATE)


@router.post('/admin/api/endurance/state', include_in_schema=False)
async def endurance_write(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    same_origin_write(request)
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        raise HTTPException(415, detail='application/json required', headers=PRIVATE)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_STATE_BYTES:
            raise HTTPException(413, detail='training state exceeds 32 MiB', headers=PRIVATE)
        body.extend(chunk)
    try:
        packet = json.loads(body)
        return JSONResponse(store().apply(packet), headers=PRIVATE)
    except StateError as exc:
        return state_error(exc)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, detail='invalid JSON', headers=PRIVATE)


@router.get('/admin/api/endurance/files', include_in_schema=False)
def endurance_files(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    return JSONResponse({'files': store().list_files()}, headers=PRIVATE)


@router.get('/admin/api/endurance/files/{key}', include_in_schema=False)
def endurance_original(key: str, request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    try:
        path, name = store().original(key)
        return FileResponse(path, media_type='application/octet-stream', filename=Path(name.replace('\\', '/')).name, headers=PRIVATE)
    except StateError as exc:
        return state_error(exc)


@router.put('/admin/api/endurance/files/{key}', include_in_schema=False)
async def endurance_upload(key: str, request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    same_origin_write(request)
    name = unquote(request.headers.get('x-file-name', ''))
    if not HASH.fullmatch(key) or not name or len(name) > 1000:
        raise HTTPException(400, detail='invalid original metadata', headers=PRIVATE)
    storage = store()
    with closing(storage.connect()):
        pass
    if shutil.disk_usage(storage.root).free < MAX_FILE_BYTES + 512 * 1024 * 1024:
        raise HTTPException(507, detail='not enough private storage space', headers=PRIVATE)
    fd, filename = tempfile.mkstemp(prefix='.incoming-', dir=storage.originals)
    temporary = Path(filename)
    size, digest = 0, sha256()
    try:
        with os.fdopen(fd, 'wb') as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise HTTPException(413, detail='activity file exceeds 50 MiB', headers=PRIVATE)
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if digest.hexdigest() != key:
            raise HTTPException(400, detail='original checksum mismatch', headers=PRIVATE)
        storage.add_file(temporary, key, name, size)
        return JSONResponse({'ok': True, 'hash': key, 'size': size}, headers=PRIVATE)
    except StateError as exc:
        return state_error(exc)
    finally:
        temporary.unlink(missing_ok=True)


def published_nutrition():
    # Published atomically by the canonical private writer after committed changes.
    # No SQLite file is mounted: its crash-recovery journal must stay with its owner.
    source = Path(os.environ.get('ENDURANCE_NUTRITION_STATE', '/srv/sergey-health/nutrition/web-state.json'))
    try:
        payload = json.loads(source.read_text(encoding='utf-8'))
        if not isinstance(payload, dict) or payload.get('ok') is not True:
            raise ValueError()
        return payload
    except (OSError, ValueError):
        raise HTTPException(503, detail='private nutrition storage is unavailable', headers=PRIVATE)


@router.get('/admin/api/endurance/nutrition/state', include_in_schema=False)
def endurance_nutrition(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    return JSONResponse(published_nutrition(), headers=PRIVATE)


@router.get('/admin/api/endurance/dqs/state', include_in_schema=False)
def endurance_dqs_state(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    payload = published_nutrition()
    requested = request.query_params.get('from')
    if requested:
        try:
            start = date.fromisoformat(requested)
            if start.isoformat() != requested:
                raise ValueError()
        except ValueError:
            raise HTTPException(400, detail='from must be YYYY-MM-DD', headers=PRIVATE)
    try:
        source = sorted(payload['days'], key=lambda row: row['date'])
        if not source:
            raise HTTPException(404, detail='DQS has no recorded days yet', headers=PRIVATE)
        if not requested:
            start = max(date.fromisoformat(source[0]['date']), date.fromisoformat(source[-1]['date']) - timedelta(days=29))
        days = [None] * 30
        active = []
        for row in source:
            index = (date.fromisoformat(row['date']) - start).days
            if not 0 <= index < 30:
                continue
            entry = row['dqs_input']
            p, d = entry['p'], entry['d']
            if p is None:
                continue
            if (not isinstance(p, list) or len(p) != 17 or not isinstance(d, list) or len(d) != 17
                or any(type(v) not in (int, float) or not 0 <= v < float('inf') or v * 2 != round(v * 2) for v in p)
                or any(v is not None and type(v) is not bool for v in d)):
                raise ValueError()
            days[index] = {'v': 2, 'p': p, 'd': d}
            active.append(index + 1)
        if not active:
            raise HTTPException(404, detail='DQS has no classified days in this period', headers=PRIVATE)
        # email is the legacy viewer's opaque profile key, not an account or CRM ID.
        return JSONResponse({'ok': True, 'email': 'private-owner', 'startDate': start.isoformat(),
                             'needsStartDate': False, 'tutorialCompleted': True, 'days': days,
                             'version': payload['revision'], 'activeDay': max(active), 'readOnly': True}, headers=PRIVATE)
    except (KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(503, detail='private DQS projection is unavailable', headers=PRIVATE)
