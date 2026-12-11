"""Owner's existing admin session fronts the isolated private training runtime."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.security import HTTPBasicCredentials

from app.auth import admin_identity, security
from app.endurance_store import HASH, StateError, TrainingStore

router = APIRouter()
PRIVATE = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-Robots-Tag': 'noindex, noarchive'}
CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'"
MAX_STATE_BYTES = 32 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024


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


@router.get('/admin/api/endurance/nutrition/state', include_in_schema=False)
def endurance_nutrition(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    authenticated(request, credentials)
    # Published atomically by the canonical private writer after committed changes.
    # No SQLite file is mounted: its crash-recovery journal must stay with its owner.
    source = Path(os.environ.get('ENDURANCE_NUTRITION_STATE', '/srv/sergey-health/nutrition/web-state.json'))
    try:
        payload = json.loads(source.read_text(encoding='utf-8'))
        if payload.get('ok') is not True:
            raise ValueError()
        return JSONResponse(payload, headers=PRIVATE)
    except (OSError, ValueError):
        raise HTTPException(503, detail='private nutrition storage is unavailable', headers=PRIVATE)
