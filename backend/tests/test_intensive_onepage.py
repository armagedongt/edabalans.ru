from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
import os
import re
import uuid
import pytest

os.environ.setdefault('DATABASE_URL', 'sqlite+pysqlite:///:memory:')

from sqlalchemy import select

from app.browser_errors import SCRIPT as BROWSER_ERROR_SCRIPT
from app.intensive_onepage import GROUPS, SOURCE, reading_outline, render_article, render_source
from app.intensive_web_access import issue_access_token
from app.main import app
from app.models import (
    AccountCredential, AccountSession, CourseEvent, CourseStageProgress, Payment,
    Product, Resource, TelegramTrackingEvent, UserAccess, UserOffer,
)
from test_intensive_web_access import SECRET, make_client, create_user


class Elements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_public_article_archive_and_assets():
    client, factory = make_client()
    try:
        page = client.get('/intensive')
        assert page.status_code == 200
        assert 'data-edabalans-site-footer' in page.text
        for platform in ('tg', 'max'):
            entry = client.get(f'/intensive?from={platform}&utm_source=pikabu&utm_medium=miniapp&utm_content=7k6m')
            assert entry.status_code == 200 and 'data-intensive-onepage' in entry.text
            assert 'data-edabalans-site-footer' not in entry.text
            assert 'data-edabalans-site-footer' in client.get(f'/intensive?from={platform}&utm_medium=bot').text
        menu = page.text.split('class="site-menu-quick-links"', 1)[1].split('data-site-menu-contents', 1)[0]
        assert 'href="/blog">Блог</a>' in menu
        assert 'href="/blog/author/sergey-vorontsov">Об авторе</a>' not in menu
        assert 'href="/">Мастер-класс</a>' in menu
        assert 'data-intensive-identified="false"' in page.text
        assert '<!--' not in page.text
        assert 'ПЕРЕД ПУБЛИКАЦИЕЙ' not in page.text
        assert page.headers['cache-control'] == 'no-store'
        from app.site_links import public_site_origin
        assert 'name="robots" content="noindex,nofollow"' not in page.text
        assert f'<link rel="canonical" href="{public_site_origin()}/intensive">' in page.text
        assert 'name="robots" content="noindex,nofollow"' in client.get('/intensive?utm_source=test').text
        assert 'rel="canonical"' not in client.get('/intensive?utm_source=test').text
        for legacy, target in {'/intensiv': '/intensive', '/intensiv_1': '/intensive', '/intensive_pohodenye': '/intensive', '/intensiv_old': '/intensive', '/master-klass': '/', '/podgotovka2': '/podgotovka'}.items():
            redirect = client.get(legacy + '?utm_source=old', follow_redirects=False)
            assert redirect.status_code == 301 and redirect.headers['location'] == target + '?utm_source=old'
        day = client.get('/intensiv_d2?utm_source=old', follow_redirects=False)
        assert day.status_code == 301 and day.headers['location'] == '/intensive?utm_source=old#block-2'
        private = client.get('/intensiv?i=example', follow_redirects=False)
        assert private.status_code == 307 and private.headers['location'] == '/intensive?i=example'
        assert private.headers['cache-control'] == 'no-store' and private.headers['x-robots-tag'] == 'noindex, nofollow'
        assert client.get('/intensive/').text == page.text
        archive = client.get('/intensive/archive')
        assert archive.content.count(BROWSER_ERROR_SCRIPT) == 1
        assert archive.content.replace(BROWSER_ERROR_SCRIPT, b'', 1) == (
            Path(__file__).parents[1] / 'app/static/intensive/index.html'
        ).read_bytes()
        assert client.get('/intensive/menu').text == archive.text
        assert 'data-view="menu"' in archive.text
        for tag, attrs in Elements(page.text).tags:
            url = attrs.get('src') or attrs.get('href')
            # Public media are served by Caddy's filesystem mount, outside ASGI.
            if url and url.startswith('/media/reviews/'):
                continue
            if url and url.startswith('/') and not url.startswith('//'):
                assert client.get(url).status_code == 200, url
        assert client.get('/intensive/onepage-secret.txt').status_code == 404
        assert client.get('/intensive/assets/roadmap/not-found.png').status_code == 404
        with factory() as db:
            assert db.scalar(select(CourseEvent)) is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("host", ["edabalans.ru", "похудение-это-есть.рф"])
def test_easy_article_public_redirect(host):
    from app.site_links import public_site_origin

    client, _ = make_client()
    target = public_site_origin() + "/intensive"
    try:
        for path, query in (
            ("/easy", ""),
            ("/easy/", ""),
            ("/easy?ab12", "?utm_source=threads&utm_medium=social&utm_campaign=easy&utm_content=ab12"),
            ("/easy?ab12=&fbclid=ignored", "?utm_source=threads&utm_medium=social&utm_campaign=easy&utm_content=ab12"),
            ("/easy?i=private&token=private&visitor_transfer=private&source_context=private", ""),
            ("/easy?ab12&cd34", ""),
            ("/easy?utm_source=other&utm_content=post7&token=private", "?utm_source=other&utm_content=post7"),
        ):
            response = client.get("https://" + host + path, follow_redirects=False)
            assert response.status_code == 307
            assert response.headers["location"] == target + query
            assert "set-cookie" not in response.headers
            assert response.headers["cache-control"] == "no-store"
        page = client.get("https://" + host + "/easy?ab12", follow_redirects=True)
        assert page.status_code == 200
        assert 'data-intensive-identified="false"' in page.text
        assert 'onepage-tracking.js' in page.text
        assert 'cookie-notice.js' in page.text
    finally:
        app.dependency_overrides.clear()


def test_homepage_approach_shows_three_offers_without_renumbering_article():
    client, _ = make_client()
    try:
        regular = client.get("/intensive").text
        offer = client.get("/intensive?utm_content=homepage_approach").text
        regular_tags = Elements(regular).tags
        offer_tags = Elements(offer).tags
        headings = lambda tags: [(tag, attrs.get("id")) for tag, attrs in tags if tag in {"h2", "h3"}]
        assert headings(regular_tags) == headings(offer_tags)
        assert 'class="intensive-masterclass-offer"' not in regular
        assert offer.count('class="intensive-masterclass-offer"') == 3
        for anchor in ("homepage-program-title", "reviews-featured", "pricing"):
            assert offer.count(f'href="/#{anchor}"') == 3
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("identity", "resource", "payment_status", "expected_offers"),
    [
        ("personal", "ACCESS_MASTERCLASS", None, 0),
        ("personal", "ACCESS_MASTERCLASS_LEGACY", None, 0),
        ("cabinet", "ACCESS_MASTERCLASS", None, 0),
        ("browser", None, "paid", 0),
        ("browser", None, "confirmed", 0),
        ("browser", None, "pending", 3),
        ("browser", "ACCESS_CALORIES", None, 3),
        ("personal", None, None, 3),
    ],
)
def test_homepage_approach_excludes_known_masterclass_buyers(identity, resource, payment_status, expected_offers):
    from app.account_auth_routes import COOKIE_NAME as ACCOUNT_COOKIE
    from app.account_security import token_hash
    from app.browser_journey_service import COOKIE_NAME as VISITOR_COOKIE, issue_context

    client, factory = make_client()
    user = create_user(factory)
    now = datetime.now(timezone.utc)
    try:
        with factory() as db:
            if resource:
                right = Resource(code=resource, name=resource)
                db.add(right)
                db.flush()
                db.add(UserAccess(user_id=user.id, resource_id=right.id, source="test", granted_at=now))
            if payment_status:
                product = Product(code="MASTERCLASS_BASIC", name="Masterclass")
                db.add(product)
                db.flush()
                db.add(Payment(user_id=user.id, product_id=product.id, source="test",
                               product_name_raw="Masterclass", payment_status=payment_status))
            token = None
            if identity == "personal":
                token, _ = issue_access_token(db, user.id, "telegram")
            elif identity == "cabinet":
                raw_token = "test-cabinet-session"
                db.add(AccountCredential(user_id=user.id, password_hash="test", issued_via="test"))
                db.add(AccountSession(user_id=user.id, token_hash=token_hash(raw_token),
                                      password_version=1, expires_at=now + timedelta(days=1)))
                client.cookies.set(ACCOUNT_COOKIE, raw_token)
            else:
                browser_id = str(uuid.uuid4())
                db.add(TelegramTrackingEvent(user_id=user.id, event_type="visitor_state",
                                             deduplication_key=f"visitor:{browser_id}",
                                             metadata_json={"browser_id": browser_id}, occurred_at=now))
                client.cookies.set(VISITOR_COOKIE, issue_context(SECRET, browser_id))
            db.commit()
        path = "/intensive?utm_content=homepage_approach"
        if token:
            path += f"&i={token}"
        response = client.get(path)
        assert response.status_code == 200
        assert response.text.count('class="intensive-masterclass-offer"') == expected_offers
        assert response.headers["cache-control"] == "no-store"
        if identity == "browser":
            assert 'data-intensive-identified="false"' in response.text
        client.cookies.clear()
        assert client.get("/intensive?utm_content=homepage_approach").text.count(
            'class="intensive-masterclass-offer"'
        ) == 3
    finally:
        app.dependency_overrides.clear()


def test_personal_entry_strips_both_code_aliases_before_analytics_and_retains_attribution():
    client, factory = make_client()
    user = create_user(factory)
    try:
        with factory() as db:
            token, _ = issue_access_token(db, user.id, 'telegram')
            db.commit()
        for key in ['i', 'token']:
            client.cookies.clear()
            entry = client.get(f'/intensive?{key}={token}&utm_source=yandex&yclid=123&from=tg', follow_redirects=False)
            assert entry.status_code == 303
            assert entry.headers['x-robots-tag'] == 'noindex, nofollow'
            assert 'name="robots" content="noindex,nofollow"' in client.get('/intensive').text
            assert token not in entry.headers['location']
            assert 'utm_source=yandex&yclid=123&from=tg' in entry.headers['location']
            assert 'HttpOnly' in entry.headers['set-cookie']
            assert entry.headers['referrer-policy'] == 'no-referrer'
            page = client.get(entry.headers['location'])
            assert 'data-intensive-identified="true"' in page.text
            assert token not in page.text
        assert client.get('/intensive?i=invalid').status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_personal_onepage_facts_are_validated_deduplicated_and_do_not_start_legacy_or_offer():
    client, factory = make_client()
    user = create_user(factory)
    try:
        payload = {'event_type':'intensive_onepage_end','event_id':'end-1'}
        assert client.post('/api/intensive/events', json=payload).status_code == 401
        with factory() as db:
            token, _ = issue_access_token(db, user.id, 'telegram')
            db.commit()
        client.get(f'/intensive?i={token}')
        for event, detail in [
            ('intensive_onepage_open', {}),
            *[('intensive_onepage_section', {'section':section}) for section in ['block-1','block-2','block-3','actions']],
            ('intensive_onepage_end', {}),
            *[('intensive_onepage_messenger_click', {'messenger':channel}) for channel in ['telegram','max']]
        ]:
            for attempt in range(2):
                response = client.post('/api/intensive/events', json={
                    'event_type':event, 'event_id':f'{event}-{attempt}', **detail,
                    'user_id':'forged', 'platform':'max', 'token':'never-store', 'utm_term':'untrusted'
                })
                assert response.status_code == 200, response.text
        assert client.post('/api/intensive/events', json={**payload,'event_type':'intensive_onepage_section','section':'bad'}).status_code == 422
        with factory() as db:
            rows = list(db.scalars(select(CourseEvent)))
            assert len(rows) == 8
            assert {row.details['section'] for row in rows if row.event_type == 'intensive_onepage_section'} == {'block-1','block-2','block-3','actions'}
            assert {row.details['messenger'] for row in rows if row.event_type == 'intensive_onepage_messenger_click'} == {'telegram','max'}
            assert all(row.user_id == user.id and row.details['platform'] == 'telegram' for row in rows)
            assert all('never-store' not in str(row.details) and 'untrusted' not in str(row.details) for row in rows)
            assert db.scalar(select(CourseStageProgress)) is None
            assert db.scalar(select(UserOffer)) is None
    finally:
        app.dependency_overrides.clear()


def test_renderer_preserves_markers_toc_and_safe_text():
    source = SOURCE.read_text(encoding='utf-8')
    _, body, toc = render_article(source + '\n\n<script>alert(1)</script>\n\n> First line.\n> Second line.\n')
    tags = Elements(body).tags
    assert 'script' not in [tag for tag, _ in tags]
    assert '<blockquote>First line.<br>Second line.</blockquote>' in body
    sections = [attrs['data-intensive-section'] for _, attrs in tags if 'data-intensive-section' in attrs]
    assert sections == ['block-1','block-2','block-3','actions']
    ids = [attrs['id'] for _, attrs in tags if 'id' in attrs]
    assert len(set(ids)) == len(ids)
    assert all(attrs['href'][1:] in ids for tag, attrs in Elements(toc).tags if tag == 'a')
    assert len([1 for tag, attrs in tags if tag == 'img' and attrs.get('class') != 'social-logo']) == len(re.findall(r'^!\[', source, re.M))


def test_article_heading_hierarchy_preserves_existing_links_without_duplicate_toc_groups():
    source = SOURCE.read_text(encoding='utf-8')
    _, body, toc = render_article(source)
    group_labels = [label for _, label, _ in GROUPS]
    major_headings = ['Сначала закройте базовые потребности!', 'Цена пищевых привычек',
                      'Ошибка № 1. Браться за всё сразу', 'Ошибка № 2. Пытаться «перетренировать» своё питание',
                      'Ошибка № 3. Неадекватные ожидания', 'План адекватного похудения', 'Конкретные действия']
    assert re.findall(r'<h2(?: [^>]*)?>(.*?)</h2>', body) == major_headings
    assert re.search(r'<h3 id="section-\d+">', body)
    for label in group_labels:
        assert toc.count(f'>{label}</a>') == 1

    # Changing heading levels and removing group titles preserves published anchors.
    previous = source
    for label in major_headings[:-1]:
        previous = previous.replace(f'## {label}\n', f'### {label}\n')
    for _, label, marker in GROUPS[:-1]:
        previous = previous.replace(f'<!-- {marker} -->', f'<!-- {marker} -->\n\n## {label}')
    _, previous_body, _ = render_article(previous)
    section_links = r'<h[23] id="(section-\d+)">(.*?)</h[23]>'
    assert re.findall(section_links, body) == re.findall(section_links, previous_body)
    fixture = (
        f'# Test\n\n## {group_labels[0]}\n\n### A\n\n### B\n\n'
        f'## {group_labels[1]}\n\n### C\n\n'
        f'## {group_labels[2]}\n\n### D\n\n## {group_labels[-1]}\n'
    )
    _, numbered, _ = render_source(fixture)
    assert re.findall(section_links, numbered) == [
        ('section-1', 'A'), ('section-2', 'B'), ('section-3', 'C'),
        ('section-4', 'D'), ('section-5', group_labels[-1]),
    ]


@pytest.mark.parametrize('destination', ['', 'https://max.ru/id230409966750_biz'])
def test_max_button_retains_brand_and_only_tracks_when_it_has_a_destination(destination):
    source = re.sub(r'> \[Открыть MAX\]\([^\n]*\)', f'> [Открыть MAX]({destination})', SOURCE.read_text(encoding='utf-8'))
    _, body, _ = render_article(source)
    tags = Elements(body).tags
    max_button = next(attrs for tag, attrs in tags if tag == 'a' and attrs.get('class') == 'social-max')
    telegram = next(attrs for tag, attrs in tags if tag == 'a' and attrs.get('class') == 'social-telegram')
    assert telegram['href'].startswith('https://t.me/')
    assert telegram['data-intensive-channel'] == 'telegram'
    assert any(tag == 'img' and attrs.get('src') == '/intensive/max-full-colored-official.png' for tag, attrs in tags)
    if destination:
        assert max_button['href'] == destination
        assert max_button['data-intensive-channel'] == 'max'
        assert 'aria-disabled' not in max_button
    else:
        assert max_button['aria-disabled'] == 'true'
        assert 'href' not in max_button
        assert 'data-intensive-channel' not in max_button


def test_empty_telegram_destination_is_rejected():
    source = re.sub(r'> \[Telegram\]\([^\n]*\)', '> [Telegram]()', SOURCE.read_text(encoding='utf-8'))
    with pytest.raises(ValueError, match='Only the MAX button'):
        render_article(source)


def test_personal_reading_tracks_each_opening_and_updates_percent_without_trusting_labels():
    client, factory = make_client()
    user = create_user(factory)
    revision, headings = reading_outline(SOURCE.read_text(encoding='utf-8'))
    visit = str(uuid.uuid4())
    base = dict(event_id='reading-1', visit_id=visit, article_revision=revision,
                viewed_percent=12, max_depth_percent=30, active_seconds=15,
                heading_id='section-1', heading_title='<script>forged</script>', user_id='forged')
    try:
        assert client.post('/api/intensive/events', json={**base, 'event_type':'intensive_onepage_heading'}).status_code == 401
        with factory() as db:
            token, _ = issue_access_token(db, user.id, 'telegram')
            db.commit()
        client.get(f'/intensive?i={token}')
        for kind in ('heading', 'reading_start', 'progress'):
            for _ in range(2):
                result = client.post('/api/intensive/events', json={**base, 'event_type':'intensive_onepage_'+kind})
                assert result.status_code == 200, result.text
        progress = {**base, 'event_type':'intensive_onepage_progress'}
        for invalid in ([], {'forged': 3}, {'section-1': True}, {'section-1': -1},
                        {'section-1': 1.5}, {'section-1': 10, 'section-2': 6}):
            assert client.post('/api/intensive/events', json={**progress, 'heading_seconds':invalid}).status_code == 422
        times = {'section-1': 11, 'section-2': 4}
        assert client.post('/api/intensive/events', json={**progress, 'heading_seconds':times}).status_code == 200
        assert client.post('/api/intensive/events', json={**progress, 'heading_seconds':{'section-2':15}}).status_code == 200
        assert client.post('/api/intensive/events', json={**progress, 'viewed_percent':47, 'active_seconds':60, 'furthest_heading_id':'section-3'}).status_code == 200
        assert client.post('/api/intensive/events', json=progress).status_code == 200
        assert client.post('/api/intensive/events', json={**progress, 'active_seconds':60, 'furthest_heading_id':'section-1'}).status_code == 200
        assert client.post('/api/intensive/events', json={**progress, 'active_seconds':90}).status_code == 200
        second_visit = str(uuid.uuid4())
        assert client.post('/api/intensive/events', json={**base, 'visit_id':second_visit, 'event_type':'intensive_onepage_heading'}).status_code == 200
        for changes in ({'heading_id':'section-999'}, {'article_revision':'wrong'}, {'visit_id':'invalid'},
                        {'viewed_percent':101}, {'active_seconds':-1}, {'viewed_percent':1.5}):
            assert client.post('/api/intensive/events', json={**progress, **changes}).status_code == 422
        assert client.post('/api/intensive/events', json={**base, 'event_type':'intensive_onepage_reading_start', 'active_seconds':9}).status_code == 422
        assert client.post('/api/intensive/events', json={**base, 'event_type':'intensive_onepage_reading_start', 'viewed_percent':0}).status_code == 422
        with factory() as db:
            rows = list(db.scalars(select(CourseEvent)))
            assert len(rows) == 4
            snapshot = next(row for row in rows if row.event_type == 'intensive_onepage_progress')
            assert snapshot.details['viewed_percent'] == 47
            assert snapshot.details['active_seconds'] == 90
            assert snapshot.details['heading_seconds'] == times
            assert snapshot.details['furthest_heading_id'] == 'section-3'
            assert all(row.user_id == user.id and row.details['platform'] == 'telegram' for row in rows)
            assert all(row.details['heading_title'] == headings['section-1'] for row in rows)
            assert db.scalar(select(CourseStageProgress)) is None
            assert db.scalar(select(UserOffer)) is None
    finally:
        app.dependency_overrides.clear()


def test_marketing_reading_details_show_heading_percent_and_active_time():
    from app.marketing_service import _event_detail, _event_label
    event = CourseEvent(event_type='intensive_onepage_progress', details={
        'heading_title':'Ошибка № 1', 'viewed_percent':47, 'active_seconds':60,
    })
    assert _event_label(event) == 'Просмотр текста интенсива'
    assert _event_detail(event) == 'дошёл до: Ошибка № 1; просмотрено 47% текста; активно 60 с'

    event.details = {**event.details, 'furthest_heading_title':'Ошибка № 3'}
    assert _event_detail(event) == 'дошёл до: Ошибка № 3; просмотрено 47% текста; активно 60 с'


def test_onepage_open_sections_end_and_buttons_are_scoped_to_each_visit():
    client, factory = make_client()
    user = create_user(factory)
    revision, _ = reading_outline(SOURCE.read_text(encoding='utf-8'))
    events = [
        ('intensive_onepage_open', {}),
        *[('intensive_onepage_section', {'section': section}) for section in ('block-1', 'block-2', 'block-3', 'actions')],
        ('intensive_onepage_end', {}),
        *[('intensive_onepage_messenger_click', {'messenger': messenger}) for messenger in ('telegram', 'max')],
    ]
    try:
        with factory() as db:
            token, _ = issue_access_token(db, user.id, 'telegram')
            db.commit()
        client.get(f'/intensive?i={token}')
        visits = [str(uuid.uuid4()), str(uuid.uuid4())]
        for visit in visits:
            for kind, detail in events:
                body = dict(event_type=kind, event_id=str(uuid.uuid4()), visit_id=visit,
                            article_revision=revision, viewed_percent=37, active_seconds=42,
                            max_depth_percent=100, user_id='forged', platform='max', **detail)
                first = client.post('/api/intensive/events', json=body)
                retry = client.post('/api/intensive/events', json={**body, 'event_id': str(uuid.uuid4())})
                assert first.status_code == retry.status_code == 200, first.text
                assert first.json()['event_id'] == retry.json()['event_id']
        with factory() as db:
            rows = list(db.scalars(select(CourseEvent)))
            assert len(rows) == 16
            for visit in visits:
                own = [row for row in rows if row.details.get('visit_id') == visit]
                assert len(own) == 8
                assert all(row.details['article_revision'] == revision for row in own)
                assert all(row.details['viewed_percent'] == 37 and row.details['active_seconds'] == 42 for row in own)
                assert {row.details['section'] for row in own if row.event_type == 'intensive_onepage_section'} == {'block-1', 'block-2', 'block-3', 'actions'}
                assert {row.details['messenger'] for row in own if row.event_type == 'intensive_onepage_messenger_click'} == {'telegram', 'max'}
            assert all(row.user_id == user.id and row.details['platform'] == 'telegram' for row in rows)
            assert db.scalar(select(CourseStageProgress)) is None
            assert db.scalar(select(UserOffer)) is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize('missing', ['visit_id', 'article_revision'])
def test_partial_onepage_visit_metadata_cannot_fall_back_to_legacy(missing):
    client, factory = make_client()
    user = create_user(factory)
    revision, _ = reading_outline(SOURCE.read_text(encoding='utf-8'))
    try:
        with factory() as db:
            token, _ = issue_access_token(db, user.id, 'telegram')
            db.commit()
        client.get(f'/intensive?i={token}')
        body = dict(event_type='intensive_onepage_open', event_id='partial',
                    visit_id=str(uuid.uuid4()), article_revision=revision)
        body.pop(missing)
        assert client.post('/api/intensive/events', json=body).status_code == 422
        with factory() as db:
            assert db.scalar(select(CourseEvent)) is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize('kind,changes', [
    ('open', {'article_revision': 'stale'}),
    ('open', {'visit_id': 'bad'}),
    ('open', {'viewed_percent': 101}),
    ('section', {'section': 'bad'}),
    ('messenger_click', {'messenger': 'bad'}),
])
def test_modern_onepage_actions_validate_revision_visit_and_payload(kind, changes):
    client, factory = make_client()
    user = create_user(factory)
    revision, _ = reading_outline(SOURCE.read_text(encoding='utf-8'))
    try:
        with factory() as db:
            token, _ = issue_access_token(db, user.id, 'telegram')
            db.commit()
        client.get(f'/intensive?i={token}')
        body = {**dict(event_type='intensive_onepage_' + kind, event_id='invalid',
                       visit_id=str(uuid.uuid4()), article_revision=revision), **changes}
        assert client.post('/api/intensive/events', json=body).status_code == 422
        with factory() as db:
            assert db.scalar(select(CourseEvent)) is None
    finally:
        app.dependency_overrides.clear()
