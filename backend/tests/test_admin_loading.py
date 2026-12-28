import json
import os
import re
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

os.environ.setdefault('DATABASE_URL', 'postgresql+psycopg://test:test@127.0.0.1:5432/test')
os.environ.setdefault('ADMIN_USERNAME', 'admin@example.com')
os.environ.setdefault('ADMIN_PASSWORD', 'test-admin-password')

from fastapi.testclient import TestClient
from app import admin_assets, knowledge_routes
from app.config import get_settings
from app.main import app


def client():
    get_settings.cache_clear()
    c = TestClient(app, base_url='https://admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai')
    assert c.post('/admin/api/login', json={'username': 'admin@example.com', 'password': 'test-admin-password'}).status_code == 200
    return c


def test_navigation_is_authenticated_and_only_contains_catalog_fields(tmp_path, monkeypatch):
    assert TestClient(app).get('/admin/api/navigation').status_code == 401
    original = knowledge_routes.read_project_map()
    source = tmp_path / 'map.json'
    source.write_text(json.dumps(original), encoding='utf-8')
    monkeypatch.setattr(knowledge_routes, 'PROJECT_MAP_PATH', source)
    knowledge_routes._navigation_snapshot.cache_clear()
    c = client()
    expected = [
        {'id': module['id'], 'admin_catalog': [
            {key: value for key, value in item.items() if key != 'guide'}
            for item in module['admin_catalog']
        ]}
        for module in original['modules'] if module.get('admin_catalog')
    ]
    with patch.object(knowledge_routes, 'read_project_map', wraps=knowledge_routes.read_project_map) as read:
        first = c.get('/admin/api/navigation')
        assert first.status_code == 200
        payload = first.json()
        for module in payload['modules']:
            for item in module['admin_catalog']:
                wiki_url = item.pop('wiki_url', None)
                if wiki_url:
                    link = urlsplit(wiki_url)
                    assert not link.netloc and link.path == '/admin/knowledge-base'
                    assert parse_qs(link.query) == {'view': ['documents']}
                    assert (knowledge_routes.PROJECT_ROOT / unquote(link.fragment)).is_file()
        assert payload == {'modules': expected}
        assert first.headers['cache-control'] == 'no-store'
        assert len(first.content) < 20000
        assert c.get('/admin/api/navigation').json() == first.json()
        assert read.call_count == 1
        target = next(m for m in original['modules'] if m.get('admin_catalog'))
        target['admin_catalog'][0]['label'] = 'Обновлённый раздел'
        source.write_text(json.dumps(original, ensure_ascii=False), encoding='utf-8')
        updated = c.get('/admin/api/navigation')
        assert updated.json()['modules'][0]['admin_catalog'][0]['label'] == 'Обновлённый раздел'
        assert read.call_count == 2
    source.write_text('{broken', encoding='utf-8')
    assert c.get('/admin/api/navigation').status_code == 503
    source.unlink()
    assert c.get('/admin/api/navigation').status_code == 503


def test_admin_landing_uses_existing_session_and_versioned_hub_assets():
    guest = TestClient(app, base_url='https://admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai')
    login = guest.get('/admin')
    assert login.status_code == 200 and 'id="login-form"' in login.text
    assert guest.get('/admin/static/admin-hub.js').status_code == 401

    admin = client()
    home = admin.get('/admin', follow_redirects=False)
    assert home.status_code == 200 and home.headers['cache-control'] == 'no-store'
    assert all(tab in home.text for tab in ('Избранное', 'Проект похудения', 'Личное', 'Wiki'))
    manifest = guest.get('/admin-manifest.webmanifest')
    assert manifest.headers['content-type'] == 'application/manifest+json'
    assert manifest.json()['start_url'] == '/admin'
    assert manifest.json()['display'] == 'standalone'
    assert '<link rel="manifest" href="/admin-manifest.webmanifest">' in login.text
    assert '<link rel="manifest" href="/admin-manifest.webmanifest">' in home.text
    for view in ('tags', 'access-review', 'offers'):
        gate = guest.get(f'/admin/client-board/?view={view}', follow_redirects=False)
        assert gate.status_code == 303
        assert parse_qs(urlsplit(gate.headers['location']).query)['next'] == [f'/admin/client-board/?view={view}']
    for filename in ('admin-hub.js', 'admin-workspaces.js', 'admin-workspaces.css'):
        asset = re.search(rf'(/admin/static/{re.escape(filename)}\?v=[0-9a-f]{{64}})', home.text)
        assert asset is not None
        assert admin.get(asset[1]).status_code == 200
        assert guest.get(asset[1]).status_code == 401
    board = admin.get('/admin/client-board/')
    assert board.status_code == 200
    assert all(f'/admin/static/{asset}' in board.text for asset in ('admin-workspaces.js', 'admin-workspaces.css'))
    assert admin.get('/control', follow_redirects=False).headers['location'] == '/admin'
    assert admin.get('/crm?people=leads').status_code == 200


def test_code_versions_cache_and_authentication_boundaries():
    c = client()
    page = c.get('/admin/content')
    assert page.headers['cache-control'] == 'no-store'
    assets = re.findall(r'(?:src|href)="(/(?:admin/static/|crm/)[^"?]+\.(?:js|css)\?v=[0-9a-f]{64})"', page.text)
    for asset in ('admin-workspaces.js', 'admin-workspaces.css', 'content-catalog.js', 'content-catalog.css'):
        assert any(f'/admin/static/{asset}?' in url for url in assets)
    assert '/admin/static/admin-shell.js' not in page.text
    for url in assets:
        response = c.get(url)
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'private, max-age=31536000, immutable'
        assert c.get(url, headers={'If-None-Match': response.headers['etag']}).status_code == 304
        assert TestClient(app).get(url, headers={'If-None-Match': response.headers['etag']}).status_code == 401
        stale = c.get(url.split('?')[0] + '?v=old')
        assert stale.headers['cache-control'] == 'private, no-cache'
    assert c.get('/admin/api/audit/tags').headers['cache-control'] == 'no-store'
    c.post('/admin/api/logout')
    assert c.get(assets[0], headers={'If-None-Match': response.headers['etag']}).status_code == 401


def test_admin_html_serves_stable_header_icons_before_data_or_sprite_requests():
    c = client()
    screens = {
        '/admin': ('layout-grid', 'list-checks', 'arrow-right'),
        '/admin/client-board/': ('external-link', 'chart-column', 'circle-help'),
        '/admin/products': ('undo-2', 'check'),
        '/admin/client-diary?view=apps': ('clipboard-list', 'database', 'calendar-days', 'eye'),
    }
    for route, names in screens.items():
        response = c.get(route, follow_redirects=False)
        assert response.status_code == 200, route
        assert response.headers['cache-control'] == 'no-store'
        html = response.text
        header = re.search(r'<header\b[^>]*\bdata-admin-header\b.*?</header>', html, re.DOTALL)
        assert header, route
        for name in names:
            local = f'admin-ui-{name}'
            assert html.count(f'<symbol id="{local}"') == 1, (route, name)
            assert f'<use href="#{local}"' in header[0], (route, name)
            assert f'/assets/ui-icons/lucide.svg#{name}' not in html, (route, name)

    dashboard = c.get('/admin/client-diary?view=apps').text
    notes = re.search(r'(<button\b[^>]*\bdata-notes-open\b[^>]*>)(.*?)</button>', dashboard, re.DOTALL)
    crm = re.search(r'(<a\b[^>]*\bdata-crm-link\b[^>]*>)(.*?)</a>', dashboard, re.DOTALL)
    assert notes and ' disabled>' in notes[1] and '<use href="#admin-ui-clipboard-list"' in notes[2]
    assert crm and 'aria-disabled="true"' in crm[1] and 'href=' not in crm[1]
    assert '<use href="#admin-ui-database"' in crm[2]


def test_personal_pages_link_back_and_require_an_admin_session():
    guest = TestClient(app, base_url='https://admin.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai')
    admin = client()
    for slug, title in (
        ('health', 'Здоровье и спорт'), ('equipment', 'Каптёрка'), ('films', 'Фильмотека'),
    ):
        path = f'/admin/personal/{slug}'
        unauthenticated = guest.get(path, follow_redirects=False)
        assert unauthenticated.status_code == 303
        assert unauthenticated.headers['location'] == f'/admin?next={path}'
        page = admin.get(path)
        assert page.status_code == 200 and page.headers['cache-control'] == 'no-store'
        assert f'<h1>{title}</h1>' in page.text
        assert 'href="/admin?section=personal"' in page.text
    assert admin.get('/admin/personal/unknown').status_code == 404


def test_shared_application_pages_open_native_shell_with_existing_session():
    c = client()
    user = '00000000-0000-0000-0000-000000000001'
    for route, target, code in (('/admin/dqs', '/dqs', 'dqs'), ('/admin/strength', '/training', 'strength'), ('/admin/metabolism', '/metabolism', 'metabolism')):
        alias = c.get(route, params={'user': user, 'mobile': '1'}, follow_redirects=False)
        assert alias.status_code == 307
        location = urlsplit(alias.headers['location'])
        assert location.path == target
        expected = {'app_manager': ['1'], 'app_user': [user]}
        if code == 'strength':
            expected['mobile'] = ['1']
        assert parse_qs(location.query) == expected
        page = c.get(alias.headers['location'])
        assert page.status_code == 200
        assert f'data-edabalans-app="{code}"' in page.text
        assert c.get(route, follow_redirects=False).headers['location'] == target + '?app_manager=1'
        guest = TestClient(app, base_url=str(c.base_url))
        assert 'admin/static/admin-login.js' in guest.get(route).text
        legacy = guest.get(route, auth=('admin@example.com', 'test-admin-password'))
        assert legacy.status_code == 200 and legacy.headers['cache-control'] == 'no-store'
        assert re.search(r'/admin/static/admin\.js\?v=[0-9a-f]{64}', legacy.text)


def test_changed_code_changes_html_version_without_restart(tmp_path, monkeypatch):
    (tmp_path / 'crm.js').write_text('old code', encoding='utf-8')
    (tmp_path / 'crm.html').write_text('<script src="/crm/crm.js?v=old"></script>', encoding='utf-8')
    monkeypatch.setattr(admin_assets, 'STATIC_DIR', tmp_path)
    old_html = admin_assets.admin_file('crm.html').body
    (tmp_path / 'crm.js').write_text('new released code', encoding='utf-8')
    new_html = admin_assets.admin_file('crm.html').body
    assert old_html != new_html
    assert b'?v=old' not in new_html


def test_editorial_page_and_assets_require_admin():
    anonymous = TestClient(app)
    assert 'data-admin-workspace="editorial"' not in anonymous.get("/admin/editorial").text
    c = client()
    assert 'data-admin-workspace="editorial"' in c.get("/admin/editorial").text
    for name in ("editorial.css", "editorial.js"):
        url = "/admin/static/" + name
        assert anonymous.get(url).status_code == 401
        assert c.get(url).status_code == 200
