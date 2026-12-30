import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from hashlib import sha256

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@127.0.0.1:5432/test",
)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.course_structure_service import normalize_seed  # noqa: E402


client = TestClient(app)


def test_native_course_visual_assets_are_public_and_allowlisted() -> None:
    for name in ("account-visual.css", "course-visual.css", "account-theme.css", "article-typography.css", "article-note.css", "site-typography.css"):
        response = client.get("/assets/" + name)
        assert response.status_code == 200, name
        assert response.headers["content-type"].startswith("text/css")
        assert response.content
    brain = client.get("/assets/brain-logo.png")
    assert brain.status_code == 200
    assert brain.headers["content-type"].startswith("image/png")
    assert client.get("/assets/unknown.css").status_code == 404
    assert client.get("/assets/article-README.md").status_code == 404
    theme = client.get("/assets/account-theme.js")
    assert theme.status_code == 200
    assert "javascript" in theme.headers["content-type"]
    assert theme.content


def test_public_homepage_media_is_server_owned_and_allowlisted() -> None:
    document = client.get("/public-site-assets/education-documents.webp")
    document_original = client.get("/public-site-assets/education-documents-original.png")
    certificate = client.get("/public-site-assets/education-certificate-10900.webp")
    diploma = client.get("/public-site-assets/education-diploma-1092.webp")
    supplement = client.get("/public-site-assets/education-diploma-supplement.jpg")
    avatar = client.get("/public-site-assets/reviews/anastasia-lapshina-avatar.jpg")
    first_voice = client.get("/public-site-assets/reviews/elena-review.mp3")
    clipped_voice = client.get("/public-site-assets/reviews/irina-review-main.mp3")
    voice = client.get("/public-site-assets/reviews/tatiana-sysueva-review.mp3")

    assert document.status_code == 200
    assert document.headers["content-type"].startswith("image/webp")
    assert document_original.status_code == 200
    assert document_original.headers["content-type"].startswith("image/png")
    assert certificate.headers["content-type"].startswith("image/webp")
    assert diploma.headers["content-type"].startswith("image/webp")
    assert supplement.headers["content-type"].startswith("image/jpeg")
    assert avatar.status_code == 200
    assert avatar.headers["content-type"].startswith("image/jpeg")
    assert first_voice.status_code == 200
    assert first_voice.headers["content-type"].startswith("audio/mpeg")
    assert clipped_voice.status_code == 200
    assert clipped_voice.headers["content-type"].startswith("audio/mpeg")
    assert voice.status_code == 200
    assert voice.headers["content-type"].startswith("audio/mpeg")
    assert client.get("/public-site-assets/../../account-portal.html").status_code == 404


def test_masterclass_article_tables_keep_mobile_scroll_contract() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "static"
        / "course-visual.css"
    ).read_text(encoding="utf-8")

    source = re.sub(r"\s+", "", source)
    wrapper = re.search(r"\.article-table-wrap\{(?P<rules>[^}]*)\}", source)
    table = re.search(r"\.article-data-table\{(?P<rules>[^}]*)\}", source)
    assert wrapper is not None
    assert "overflow-x:auto" in wrapper.group("rules")
    assert table is not None
    assert "min-width:620px" in table.group("rules")


def test_hidden_masterclass_step_cannot_open_from_a_direct_url() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "static"
        / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")

    assert "!stepNavigable(d,stepIndex)||!stepUnlocked(d,stepIndex)" in source
    assert "stepNavigable(d,stepIndex)&&stepUnlocked(d,stepIndex)?route.material:null" in source


def test_stable_embed_loader_is_public() -> None:
    response = client.get("/embed.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert "data-edabalans-app" in response.text
    assert "appHtmlCache" not in response.text
    assert "cache:'no-store'" in response.text


def test_public_cookie_notice_is_shared_persistent_and_limited_to_public_pages() -> None:
    response = client.get("/cookie-notice.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["access-control-allow-origin"] == "*"
    assert 'const COOKIE_NAME = "edabalans_cookie_notice"' in response.text
    assert 'const COOKIE_VALUE = "accepted-v1"' in response.text
    assert "Max-Age=${MAX_AGE_SECONDS}" in response.text
    assert '"Path=/"' in response.text
    assert '"SameSite=Lax"' in response.text
    assert '"edabalans.ru"' in response.text
    assert '"xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"' in response.text
    assert "window.EdabalansCookieNotice" in response.text
    assert "edabalans:cookie-accepted" in response.text

    for path in (
        "/intensive",
        "/intensive/day-1",
        "/intensive/day-2",
        "/intensive/day-3",
        "/intensive/day-4",
    ):
        page = client.get(path)
        assert page.status_code == 200, path
        assert 'cookie-notice.js" defer' in page.text, path

    homepage = client.get("/preview/homepage-mobile")
    assert '<script src="/cookie-notice.js" defer></script>' in homepage.text
    assert "bottom: calc(18px + env(safe-area-inset-bottom, 0px));" in homepage.text
    assert 'data-block-width="overlay" aria-label="Уведомление об использовании cookie" hidden' in homepage.text
    assert "dismiss.addEventListener('click'" not in homepage.text

    account = client.get("/lk")
    assert "cookie-notice.js" not in account.text
    legal = client.get("/legal/privacy")
    assert "cookie-notice.js" not in legal.text

    tilda_loader = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "static"
        / "intensive"
        / "tilda-loader.js"
    ).read_text(encoding="utf-8")
    assert "'/cookie-notice.js'" in tilda_loader
    assert "window.EdabalansCookieNotice.boot(document)" in tilda_loader


def test_dqs_tutorial_serves_all_three_screenshots(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    for slide in ("top", "views", "entry"):
        response = client.get(f"/apps/dqs-tutorial/{slide}.png")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content.startswith(b"\x89PNG")


def test_dqs_and_training_have_standalone_account_aware_pages() -> None:
    for path, app_code in (
        ("/dqs", "dqs"),
        ("/training", "strength"),
        ("/strength", "strength"),
        ("/metabolism", "metabolism"),
        ("/recipes", "recipes"),
        ("/recipe-calculator", "recipes"),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert f'data-edabalans-app="{app_code}"' in response.text
        assert '<script src="/embed.js" defer></script>' in response.text
        assert "telegram-web-app.js" in response.text
        assert "max-web-app.js" in response.text
        assert response.headers["x-robots-tag"] == "noindex, nofollow"

    for path, icon, emoji in (
        ("/dqs", "dqs", "🥑"),
        ("/strength", "strength", "💪"),
        ("/training", "strength", "💪"),
        ("/metabolism", "metabolism", "🔥"),
    ):
        assert f'href="/assets/{icon}-favicon.svg"' in client.get(path).text
        favicon = client.get(f"/assets/{icon}-favicon.svg")
        assert favicon.status_code == 200
        assert favicon.headers["content-type"].startswith("image/svg+xml")
        assert emoji in favicon.text
    assert 'href="/favicon.png"' in client.get("/recipes").text

    loader = client.get("/embed.js").text
    assert "destination += (destination.indexOf('?') >= 0 ? '&' : '?') + 'next=' + encodeURIComponent(returnTo)" in loader
    portal = client.get("/lk?next=/training").text
    assert "function returnTarget()" in portal
    assert "target.origin===location.origin" in portal
    assert "if(target){location.replace(target);return}" in portal

    max_entry = client.get("/max-app?WebAppStartParam=dqs")
    assert max_entry.status_code == 200
    assert "https://st.max.ru/js/max-web-app.js" in max_entry.text
    assert "WebAppStartParam" in max_entry.text
    assert "data-edabalans-app" in max_entry.text
    assert max_entry.headers["x-robots-tag"] == "noindex, nofollow"

    max_home = client.get("/max-app")
    assert max_home.status_code == 200
    assert "Мастер-класс" in max_home.text
    assert "Личный кабинет" in max_home.text
    assert "Бесплатный интенсив" in max_home.text
    assert "account: 'account'" in max_home.text
    assert "query.get('app')" in max_home.text


def test_admin_apps_use_same_managed_frontend_and_highlight_started_profiles() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "admin.js"
    ).read_text(encoding="utf-8")
    page = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "admin.html"
    ).read_text(encoding="utf-8")
    styles = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "admin.css"
    ).read_text(encoding="utf-8")

    assert 'data-edabalans-admin-user="${esc(detail.user.id)}"' in source
    assert "managedApplicationPerson(selected, code)" in source
    assert 'id="admin-managed-person"' in source
    assert 'id="admin-managed-app"' in source
    assert "Начальное состояние появится только после явного открытия" in source
    assert "/admin/static/admin.css" in page
    assert ".admin-managed-toolbar" in styles


def test_account_portal_uses_one_request_for_login_check_and_account_data() -> None:
    portal = client.get("/lk").text
    account = client.get("/apps/account.html").text

    assert "fetch('/api/account-auth/session'" not in portal
    assert "fetch('/api/account-auth/account'" in portal
    assert "window.EdabalansAccountPayload=account" in portal
    assert "var initialAccount=window.EdabalansAccountPayload" in account
    assert '<script src="/embed.js" data-edabalans-loader-only="true"></script>' in portal


def test_course_footer_contract_is_shared_and_minimal() -> None:
    loader = client.get("/embed.js").text
    assert "data-edabalans-footer-owner" in loader
    assert "footer.setAttribute('data-edabalans-footer', 'private')" in loader
    assert "APP_HOST + '/site-footer.js'" in loader
    assert "renderer.mount(footer, legalFooterPlacement(mount).mode)" in loader
    assert "footerRendererPromise = null" in loader
    assert "footerLoadRetries >= 1" in loader
    assert "setTimeout(append, 300)" in loader
    assert "Копирование запрещено" not in loader
    assert "Образовательный дисклеймер" not in loader
    assert "mount.parentElement.closest('[data-edabalans-footer-owner]')" in loader
    assert "appMount.querySelector(':scope > .main')" in loader
    assert "mode: 'private-two-line'" in loader
    assert "mode: 'private-app-inline'" in loader
    assert "{childList: true, subtree: true}" in loader


def test_stable_site_footer_loader_is_public() -> None:
    response = client.get("/site-footer.js")
    text = response.text.replace("\r\n", "\n")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert "data-edabalans-site-footer" in text
    assert "data-edabalans-footer" in text
    assert "function modeFor(root, requestedMode)" in text
    assert "requestedMode === 'private'" in text
    assert "requestedMode === 'public'" in text
    assert "root.getAttribute('data-edabalans-footer') === 'private' ? 'private' : 'public'" in text
    assert "window.EdabalansFooter = {boot: boot, mount: mount, prepareMedia: prepareMedia}" in text
    assert "window.EdabalansSiteFooter = window.EdabalansFooter" in text
    assert "function prepareMedia(scope)" in text
    assert "prepareMedia(root);" in text
    assert "prepareMedia: prepareMedia" in text
    assert "new MutationObserver" in text
    assert "new Date().getFullYear()" in text
    assert "ИП Воронцов Сергей" in text
    assert "ИНН 230409966750" in text
    assert "Копирование запрещено" in text
    assert "https://t.me/Fitness_Talks" in response.text
    assert "https://t.me/FitnessSergey" in response.text
    assert "https://max.ru/u/" in response.text
    assert "publicRoot + '/legal/offer'" in response.text
    assert "publicRoot + '/legal/privacy'" in response.text
    assert "publicRoot + '/legal/disclaimer'" in response.text
    assert "link(LINKS.offer, 'Оферта')" in response.text
    assert "link(LINKS.privacy, 'Политика обработки " in response.text
    assert ">персональных</span> данных" in response.text
    assert "link(LINKS.disclaimer, 'Образовательный дисклеймер')" in response.text
    assert "MAX-канал" not in response.text
    assert "Скоро" not in response.text
    assert "Бесплатный интенсив" not in response.text
    assert "/legal/consent" not in response.text
    assert "Читать мой канал:" in text and "contactPair(LINKS.telegramChannel, LINKS.maxChannel)" in text
    assert "Написать мне лично:" in text and "contactPair(LINKS.telegram, LINKS.max)" in text
    assert "Копирование запрещено!" in text
    assert "https://max.ru/id230409966750_biz" in text


def test_intensive_and_blog_templates_declare_image_loading_strategy() -> None:
    static_root = Path(__file__).resolve().parents[1] / "app" / "static"
    templates = [
        *sorted((static_root / "intensive").glob("*.html")),
        *sorted((static_root / "blog").glob("*.html")),
    ]

    for template in templates:
        source = template.read_text(encoding="utf-8")
        for image in re.findall(r"<img\b[^>]*>", source, flags=re.IGNORECASE):
            assert 'loading="' in image, f"{template.name}: {image}"
            assert 'decoding="async"' in image, f"{template.name}: {image}"


def test_application_fragments_use_server_api(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    for app_code in ("dqs", "strength", "metabolism"):
        response = client.get(f"/apps/{app_code}.html")
        assert response.status_code == 200
        assert "/api/apps/" in response.text
        assert "REDACTED_LEGACY_APPS_SCRIPT_URL" not in response.text
        lowered = response.text.lower()
        for legacy_host in ("script.google.com", "script.googleusercontent.com", "sheets.googleapis.com"):
            assert legacy_host not in lowered
        assert "apps script" not in lowered

    dqs = client.get("/apps/dqs.html").text
    assert "showLogin" not in dqs
    assert "loginUser" not in dqs
    assert 'id="dqs-email"' not in dqs
    assert 'type="email"' not in dqs
    assert "window.EdabalansIdentity" in dqs
    assert "accountIdentity.source === 'native'" in dqs
    assert "api/account-auth/logout" not in dqs
    assert "location.replace('/lk')" in dqs
    assert "dqs-app-footer" not in dqs
    assert "renderAppFooter" not in dqs
    assert "Все права защищены" not in dqs
    assert "© ${new Date().getFullYear()}" not in dqs
    assert "Сергей Воронцов" not in dqs
    desktop_grid = "grid-template-columns:minmax(0,1.42fr) minmax(58px,1fr) minmax(58px,.92fr) 42px"
    compact_grid = "grid-template-columns:minmax(0,1.36fr) minmax(52px,1fr) minmax(52px,.94fr) 42px"
    assert dqs.count(desktop_grid) == 2  # base and max-width:520px
    assert compact_grid in dqs  # max-width:385px
    assert 'class="dqs-compact-head"' in dqs
    assert 'data-dqs-day-shift="-1"' in dqs
    assert 'data-dqs-day-shift="1"' in dqs
    assert 'aria-label="Вид дневника"' in dqs
    assert 'class="dqs-foot-account"' not in dqs
    assert 'data-edabalans-footer=' not in dqs
    assert dqs.count('onclick="window.EdabalansDqsOpenTutorial(this)"') == 1
    assert "function masterclassCategoriesUrl()" in dqs
    assert "url.searchParams.set('course_day', '4')" in dqs
    assert "url.searchParams.set('course_material', 'day-04-article-01')" in dqs
    assert 'href="${MASTERCLASS_CATEGORIES_URL}"' in dqs
    assert "opisanie-produktovyh-kategorij" not in dqs
    date_formatter = dqs[
        dqs.index("function getDateForDay") : dqs.index("function buildHelpScale")
    ]
    assert "year:'numeric'" not in date_formatter
    tutorial_marker = re.search(r"\.dqs-tutorial-marker\{[^}]+\}", dqs)
    assert tutorial_marker and "border-radius:50%;" in tutorial_marker.group()
    dqs_radii = set(re.findall(r"border-radius:([^;}]+)", dqs.replace(tutorial_marker.group(), "")))
    shared_radii = {"var(--ed-app-panel-radius)", "var(--ed-header-control-radius)"}
    assert shared_radii <= dqs_radii
    assert dqs_radii <= {
        *shared_radii,
        "8px",
        "10px",
        "var(--radius-control)",
        "var(--radius-small)",
        "var(--radius-large)",
    }


def test_client_apps_share_design_tokens_account_link_and_single_footer(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    from app.product_catalog_service import PRODUCT_CONNECTIONS

    monkeypatch.setitem(PRODUCT_CONNECTIONS["recipes"], "maintenance", False)
    shell = client.get("/assets/app-shell.css")
    assert shell.status_code == 200
    assert "--ed-app-accent:var(--ed-work-action,#0879b3)" in shell.text
    assert "--ed-app-radius-large:16px" in shell.text
    assert "--ed-app-radius-small:10px" in shell.text
    assert "--ed-app-radius-control:8px" in shell.text
    assert ".ed-app-account-link" in shell.text
    assert "border-radius:var(--ed-app-radius-control)" in shell.text

    account = client.get("/apps/account.html").text
    assert account.count('href="/assets/account-visual.css') == 1
    assert "<style>" not in account
    assert client.get("/assets/account-visual.css").status_code == 200

    course = client.get("/apps/masterclass-course.html").text
    assert course.count('href="/assets/course-visual.css') == 1
    assert "<style>" not in course
    assert client.get("/assets/course-visual.css").status_code == 200
    assert "@import" not in client.get("/assets/course-visual.css").text
    assert '/assets/article-typography.css' in course
    assert '/assets/article-note.css' in course

    loader = client.get("/embed.js").text
    load_function = loader[loader.index("function load(mount)") : loader.index("function start(mounts)")]
    assert "ensureAppShellStylesheet();" in load_function
    assert "'/assets/app-shell.css'" in loader
    assert "location.hostname === 'app.edabalans.ru' ? PUBLIC_ACCOUNT_URL : '/lk'" in loader
    assert "var PUBLIC_ACCOUNT_URL = APP_HOST + '/lk' + (accountViewUser ? '?account_user=' + encodeURIComponent(accountViewUser) : '');" in loader
    footer = client.get("/site-footer.js").text
    assert "var(--ed-app-muted,#7b8094)" in footer

    fragments = {
        app_code: client.get(f"/apps/{app_code}.html").text
        for app_code in ("dqs", "strength", "recipes", "metabolism")
    }
    for fragment in fragments.values():
        assert "accountUrl" in fragment
        assert "'/lk'" in fragment
        assert "openmembersbar" not in fragment
        assert "<footer" not in fragment
        assert "data-edabalans-legal-footer" not in fragment
        assert "--ed-app-" in fragment

    assert "--ed-app-radius," not in fragments["strength"]
    assert "--ed-app-radius," not in fragments["recipes"]
    assert "--ed-app-radius-large" in fragments["strength"]
    assert "--ed-app-radius-large" in fragments["recipes"]
    assert "border-radius:var(--ed-app-radius-control,8px)" in fragments["strength"]
    assert "border-radius:var(--ed-app-radius-control,8px)" in fragments["recipes"]

    for app_code in ("strength", "recipes", "metabolism"):
        assert re.search(r'class=["\'][^"\']*footer', fragments[app_code], re.IGNORECASE) is None
        assert "©" not in fragments[app_code]

    assert "const accountUrl = MANAGED_TARGET && !APP_CONTEXT.nativeManager ? '/admin/dqs' : ACCOUNT_URL;" in fragments["dqs"]
    assert 'href="${escapeHtml(accountUrl)}"' in fragments["dqs"]
    assert "headerIcon(MANAGED_TARGET && !APP_CONTEXT.nativeManager ? 'arrow-left' : 'user-round')" in fragments["dqs"]
    assert "href=\"'+esc(ACCOUNT_URL)+'\"" in fragments["strength"]
    assert "root.querySelector('.open-account').onclick=function(){location.href=accountUrl}" in fragments["recipes"]
    assert "mask:url(" in fragments["recipes"]
    metabolism = fragments["metabolism"]
    assert "context.accountUrl||'/lk'" in metabolism
    assert "ed-app-account-link" in metabolism
    assert re.search(r'ed-app-account-link[^>]*>\s*<svg', metabolism)
    assert "mc-footer" not in metabolism
    assert "Сергей Воронцов" not in metabolism


def test_production_admin_assets_do_not_name_legacy_storage() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    for asset in ("admin.js", "crm.js"):
        lowered = (static_dir / asset).read_text(encoding="utf-8").lower()
        for legacy_host in ("script.google.com", "script.googleusercontent.com", "sheets.googleapis.com"):
            assert legacy_host not in lowered
        assert "apps script" not in lowered


def test_unknown_application_fragment_is_404() -> None:
    assert client.get("/apps/unknown.html").status_code == 404


def test_maintenance_blocks_direct_product_interfaces_without_running_the_app(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    from app.product_catalog_service import PRODUCT_CONNECTIONS

    monkeypatch.setitem(PRODUCT_CONNECTIONS["calories"], "maintenance", True)

    for app_code in ("calories-course",):
        response = client.get(f"/apps/{app_code}.html")
        assert response.status_code == 200
        assert f'id="{app_code}-app"' in response.text
        # embed.js copies root.innerHTML, not the root's class attribute.
        assert f'<section id="{app_code}-app"><div class="ed-app-maintenance">' in response.text
        assert "На ремонте" in response.text
        assert 'href="/lk"' in response.text
        assert "<script" not in response.text
        assert response.headers["cache-control"] == "no-cache"
    monkeypatch.setitem(PRODUCT_CONNECTIONS["calories"], "maintenance", False)
    assert "/api/calories/course" in client.get("/apps/calories-course.html").text
    assert "/api/recipes/course" in client.get("/apps/recipes-course.html").text
    assert "<script" in client.get("/apps/recipes.html").text


def test_old_visual_catalog_redirects_to_the_current_brandbook() -> None:
    response = client.get("/preview/app-visual-catalog", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/preview/app-visual-catalog/brandbook"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.headers["cache-control"] == "no-cache"

    current = client.get(response.headers["location"])
    assert current.status_code == 200
    assert current.headers["x-robots-tag"] == "noindex, nofollow"


def test_old_visual_catalog_trailing_slash_still_reaches_the_brandbook() -> None:
    response = client.get("/preview/app-visual-catalog/")
    assert response.status_code == 200
    assert response.url.path == "/preview/app-visual-catalog/brandbook"


def test_interface_brandbook_uses_the_shared_assets() -> None:
    response = client.get("/preview/app-visual-catalog/brandbook")
    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert "/assets/site-typography.css" in response.text
    assert "/assets/ui-icons/lucide.svg#circle-help" in response.text


def test_shared_content_gallery_asset_is_public_without_captions() -> None:
    response = client.get("/assets/content-gallery.js")

    assert response.status_code == 200
    assert "window.EdabalansContentGallery" in response.text
    assert "eb-content-gallery__lightbox" in response.text
    assert "flex:0 0 85%" in response.text
    assert "max-height:90vh" in response.text
    assert "max-width:85vw" in response.text
    assert "overflow-x:auto" in response.text
    assert "Листайте → " in response.text
    assert "scrollToImage" in response.text
    assert "figcaption" not in response.text


def test_masterclass_fragments_and_shared_assets_for_authorized_viewer(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    from app.product_catalog_service import PRODUCT_CONNECTIONS

    monkeypatch.setitem(PRODUCT_CONNECTIONS["recipes"], "maintenance", False)
    account = client.get("/apps/account.html")
    assert account.status_code == 200
    assert 'id="account-app"' in account.text
    assert "function openRequestedCourse" in account.text
    assert "params.has('course_day')||params.has('course_material')" in account.text
    assert "if(openRequestedCourse(data))return" in account.text
    assert "/api/account-auth/account" in account.text
    assert 'data-edabalans-app="' in account.text
    assert "data-offer-product" in account.text
    assert "/api/masterclass/account-offers" in account.text
    assert "data-dqs-send" not in account.text
    assert "Отправить ссылку:" not in account.text
    account_css = client.get("/assets/account-visual.css").text
    assert ".account-card.available-card" in account_css
    assert ".account-card.featured" in account_css
    assert "item.product_code==='consultation'?' featured'" in account.text
    assert "function legalSummary" in account.text
    assert "legal-paragraph" in account.text
    assert "+legalSummary(item.summary)+" in account.text
    assert "String(value||'').split(/\\n\\s*\\n/).map" in account.text
    for app_code in ("onboarding-questionnaire", "masterclass-offers", "recipes-part-1", "recipes-part-2", "closing-review"):
        response = client.get(f"/apps/{app_code}.html")
        assert response.status_code == 200
        assert f'id="{app_code}-app"' in response.text
        assert "masterclass.js" in response.text
        if app_code in {"masterclass-offers", "recipes-part-1", "recipes-part-2"}:
            assert "public-program-card.css" in response.text
            assert "public-program-card.js" in response.text
    offers_js = client.get("/assets/masterclass.js")
    offers_css = client.get("/assets/masterclass.css")
    program_card_js = client.get("/assets/public-program-card.js")
    program_card_css = client.get("/assets/public-program-card.css")
    assert offers_js.status_code == 200
    assert offers_css.status_code == 200
    assert program_card_js.status_code == 200
    assert program_card_css.status_code == 200
    assert "canonical_html" in offers_js.text
    assert "EdabalansProgramCard" in program_card_js.text
    assert "offer.code === 'single:consultation' ? ' is-featured'" in offers_js.text
    assert ".mc-offer-card.is-featured" in offers_css.text
    assert ".mc.mc-offer-page{--ink:#17191e" in offers_css.text.replace("\r\n", "\n")
    assert "font:500 16px/1.55 var(--ed-font-body, Manrope, Arial, sans-serif)" in offers_css.text
    assert "/assets/article-typography.css" in program_card_css.text
    assert "/assets/site-typography.css" in client.get("/apps/masterclass-offers.html").text

    theme_css = client.get("/assets/account-theme.css").text
    assert 'html[data-account-theme="dark"] .mc.mc-offer-page' in theme_css
    assert client.get("/assets/max-logo.png").status_code == 200
    course = client.get("/apps/masterclass-course.html")
    assert course.status_code == 200
    assert 'id="masterclass-course-app"' in course.text
    assert "api/masterclass/course" in course.text
    assert "step.kind==='questionnaire'||step.kind==='closing-review'" in course.text
    assert "step.questionnaireKind||'onboarding'" in course.text
    assert "А какая у вас сейчас «диета»?" in course.text
    assert "Каждый ответ сохраняется отдельно и автоматически" in course.text
    assert "Отправить в мессенджер" in course.text
    assert "questionnaireSubmit.id='q-submit'" in course.text
    assert "questionnaireVoice.id='q-voice'" in course.text
    assert "document.querySelector('#questionnaire-prev').textContent='← Назад'" in course.text
    assert "questionnaireContinue.id='questionnaire-continue'" in course.text
    assert "Я оставлю в дневнике голосовое" in course.text
    assert "id=\"q-later\"" not in course.text
    assert "Как отвечать" not in course.text
    assert "materialMetaHtml" in course.text
    assert "function openCourseStep" in course.text
    assert "function advanceCourseStep" in course.text
    assert "function renderCourseRoute" in course.text
    assert "remote.can_open&&!remote.opened" in course.text
    assert "Direct course day open failed" in course.text
    assert "advanceCourseStep(d,currentStep,true)" in course.text
    assert "advanceCourseStep(days[state.day-1],currentStep,false)" in course.text
    assert "saveQuestionnaire('submit')" in course.text
    assert "Promise.all(questionnaireSavesForDay(d))" in course.text
    assert "syncTaskAfterConflict" in course.text
    assert "saveQuestionnaire('skip')" in course.text
    assert "else if(action==='skip')request=api" in course.text
    assert "document.querySelector('#q-submit').disabled=completed" in course.text
    assert "if(!completedSuccessfully&&currentStep===step" in course.text
    assert "questionnaires/'+kind+'/'+action" not in course.text
    assert "openEmbeddedApp('onboarding-questionnaire'" not in course.text
    assert "disposeInlineMaterial();advanceCourseStep" in course.text
    assert "К заданиям ↓" in course.text
    assert 'id="mc-skip"' not in client.get("/assets/masterclass.js").text
    masterclass_asset = client.get("/assets/masterclass.js").text
    assert "Получить саморевью в Telegram" in masterclass_asset
    assert "Сергей получит уведомление" not in masterclass_asset
    assert "item.status==='soon'||!item.openable" in masterclass_asset
    assert 'class="mc-recipe-item soon" aria-disabled="true"' in masterclass_asset
    assert "<strong>Скоро</strong>" in masterclass_asset
    assert "itemCards(d.items)" in masterclass_asset
    loader = client.get("/embed.js").text
    assert "data-edabalans-placement" in loader
    assert "data-edabalans-placement-token" in loader
    assert "onboarding-questionnaire" in loader
    assert "function nativeSession" in loader
    assert "/api/account-auth/session" in loader
    assert "redirectToAccountLogin" in loader
    assert "tma__getProfileObjFromLS" not in loader
    assert "askIdentity" not in loader
    assert "Не удалось автоматически определить email" not in loader
    assert "Введите email, на который оформлена покупка" not in loader
    assert "rememberNative" in loader
    assert "masterclass-course" in loader
    assert "data-edabalans-account-url" in loader
    assert "data-edabalans-account-offer" in loader
    assert "focusProductCode" in loader
    assert "source: 'native'" in loader
    assert "не подключён к личному кабинету" in loader
    assert "не привязан к личному кабинету" not in loader
    crm_asset = (Path(__file__).resolve().parents[1] / "app" / "static" / "crm.js").read_text(encoding="utf-8")
    assert "Мессенджер не подключён" in crm_asset
    assert "Мессенджер не привязан" not in crm_asset
    account = client.get("/apps/account.html").text
    assert '<div class="account-title-row"><h1>Личный кабинет</h1>' in account
    assert 'class="account-settings-dialog"' in account or "dialog.className='account-settings-dialog'" in account
    assert 'id="account-communications-title">Мессенджеры и уведомления</h3>' in account
    assert "Привязанные мессенджеры" not in account
    assert "Вы вошли как" not in account
    assert "host+'/api/account-auth/logout'" in account
    assert "Курсы и программы" in account
    assert "Приложения" in account
    assert "Курсы, программы и приложения собраны в одном месте." not in account
    assert "Доступные вам материалы можно открыть сразу." not in account
    assert "Ваша программа откроется здесь после покупки или подтверждения прежнего доступа." not in account
    assert "Чтобы худеть было проще." not in account
    assert "Рабочие инструменты — компактно, без отдельного входа." not in account
    assert (
        '<section class="account-legal"><p>Подтвердите документы перед открытием материалов.</p><div class="legal-grid">'
    ) in account
    assert "Пара важных вещей" not in account
    assert "Полные тексты можно открыть" not in account
    assert ">Принять и продолжить</button>" in account
    assert ">Принимаю и продолжаю</button>" not in account
    account_css = re.sub(r"\s+", "", client.get("/assets/account-visual.css").text)
    assert ".legal-copy>strong,.legal-copy>span{display:block;}" in account_css
    assert ".account-title-row{display:flex;align-items:baseline;flex-wrap:wrap" in account_css
    assert ".account-settings-dialog[open]{display:flex" in account_css
    assert ".account-messengers-line{display:none;}" in account_css
    assert ".legal-copy>.legal-paragraph+.legal-paragraph{margin-top:12px;}" in account_css
    assert "function accountSession" not in account
    application_renderer = account[
        account.index("function applicationCard") : account.index("function legacyPortal")
    ]
    assert "account-state" not in application_renderer
    assert "canContinue=item.state==='entitled_locked'" in application_renderer
    assert "item.action_label||'Продолжить Мастер-класс'" in application_renderer
    assert "data-dqs-send" not in application_renderer
    assert "applicationIcon(item.code)" in application_renderer
    assert "application-icon-" in account
    icons = dict(re.findall(r"(dqs|strength|recipes|metabolism):'([^']+)'", account))
    assert set(icons) == {"dqs", "strength", "recipes", "metabolism"}
    assert len(set(icons.values())) == 4
    assert "fullSoon(" in application_renderer
    assert "Доступ закрыт" in application_renderer
    course_renderer = account[account.index("function card") : account.index("function applicationIcon")]
    assert "data-card-state" in course_renderer
    assert "item.ready?'Доступ закрыт':'Скоро'" in course_renderer
    assert "'В разработке'" not in account
    assert "'Куплен, готовится'" not in account
    assert "'Программа готовится к открытию'" not in account
    account_button_rules = re.search(r"\.account-open\{(?P<rules>[^}]*)\}", account_css)
    assert account_button_rules is not None
    assert "white-space:nowrap" in account_button_rules.group("rules")
    assert "Система оценки качества питания" not in account  # names come from the server catalog
    assert "function legacyPortal(data){return ''}" in account
    assert "Пока доступы не подключены" in account
    assert "data.state!=='ready'" in account
    assert "tma__userbar__sendLogout" not in account
    assert "/members/login?exit=y" not in account
    assert "identity.source==='native'" in course.text
    assert "function authHeaders()" in course.text
    assert "document.querySelector('#course-title').textContent=manifest.title" in course.text
    assert 'id="course-title"></div>' in course.text  # no duplicated course title in the template
    assert ".tlk-userbar{display:none!important;}" in re.sub(r"\s+", "", client.get("/assets/course-visual.css").text)
    assert "Темы видны заранее" not in course.text
    legal_index = client.get("/legal/index.html")
    assert legal_index.status_code == 200
    assert "/legal/disclaimer" in legal_index.text
    assert "/legal/privacy" in legal_index.text
    assert "/legal/consent" in legal_index.text
    assert "/legal/messages" in legal_index.text
    assert "/legal/offer" in legal_index.text
    assert client.get("/legal/disclaimer.html").status_code == 200
    assert client.get("/legal/privacy.html").status_code == 200
    assert client.get("/legal/consent.html").status_code == 200
    assert client.get("/legal/messages.html").status_code == 200
    assert client.get("/legal/offer.html").status_code == 200
    assert client.get("/legal/legal.css").status_code == 200
    assert client.get("/legal/unknown.html").status_code == 404
    privacy = client.get("/legal/privacy.html").text
    assert privacy.index("Связанные документы") < privacy.index("Коротко:")
    assert "Согласие на получение информационных и рекламных сообщений" in privacy
    assert "Уведомление показывается до запуска бота" in privacy
    assert "/stop прекращает сообщения" in privacy
    assert 'href="/lk"' in privacy
    assert 'id="cookie-settings"' in privacy
    assert "«Робокассу»" in privacy
    assert "Telegram, MAX, сервис электронной почты" not in privacy
    assert "Опубликовано:" in privacy and "Обновлено:" in privacy
    consent = client.get("/legal/consent.html").text
    assert "отдельное согласие" in consent.lower()
    assert "Публикация конкретного отзыва" in consent
    offer = client.get("/legal/offer.html").text
    assert "90 дней с даты оплаты соответствующего продукта" in offer
    assert "проходит программу медленнее" not in offer
    assert "первого открытия материалов четвёртого дня" in offer
    assert "можно вернуть только до первого открытия их материалов" in offer
    disclaimer = client.get("/legal/disclaimer.html").text
    assert "не является врачом или иным медицинским работником" in disclaimer
    assert "Сергей Воронцов — нутрициолог" not in disclaimer
    assert "населения различных возрастных групп" in disclaimer
    assert "инструкторской и методической работе" in disclaimer
    assert "342419695163" in disclaimer
    assert "регистрационный номер 1092" in disclaimer
    assert "№ 237н" in disclaimer
    assert "№ 273-ФЗ" in disclaimer
    assert "Пользователь отвечает за достоверность" not in disclaimer
    footer_renderer = client.get("/site-footer.js").text
    assert "publicRoot + '/legal/disclaimer'" in footer_renderer
    masterclass = client.get("/assets/masterclass.js").text
    assert "Authorization='Bearer '" in masterclass
    assert "placement_token" in masterclass
    assert "function watchPurchase" in masterclass
    assert "setInterval(check,5000)" in masterclass
    assert "if(!still)" in masterclass




def test_reused_public_homepage_images_have_short_browser_cache() -> None:
    for name in ("favicon-no-outline.png", "masterclass-inside-04.webp"):
        response = client.get("/preview/homepage-mobile/" + name)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "public, max-age=300"
        expected = Path(__file__).resolve().parents[1] / "app" / "static" / "homepage-preview" / name
        assert response.content == expected.read_bytes()
        assert response.headers["x-robots-tag"] == "noindex, nofollow"
    loader = client.get("/preview/homepage-mobile/media-coordinator.js")
    assert loader.status_code == 200
    assert loader.headers["cache-control"] == "no-cache"
    assert client.get("/preview/homepage-mobile/unknown-image.webp").status_code == 404


def test_shared_typography_fonts_are_public_cacheable_and_allowlisted() -> None:
    for family in ("manrope", "unbounded-800"):
        for subset in ("cyrillic", "latin"):
            response = client.get(f"/assets/fonts/{family}-{subset}-v1.woff2")
            assert response.status_code == 200
            assert response.headers["content-type"] == "font/woff2"
            assert response.headers["access-control-allow-origin"] == "*"
            assert "immutable" in response.headers["cache-control"]
            assert response.content[:4] == b"wOF2"
    assert client.get("/assets/fonts/unknown.woff2").status_code == 404
    assert client.get("/assets/fonts/MANROPE-OFL.txt").status_code == 404


def test_masterclass_first_day_article_and_image_layout_contract(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    from app.product_catalog_service import PRODUCT_CONNECTIONS

    monkeypatch.setitem(PRODUCT_CONNECTIONS["calories"], "maintenance", False)
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads(
        (root / "content" / "masterclass" / "course" / "course.json").read_text(
            encoding="utf-8"
        )
    )
    first_day = manifest["days"][0]
    first_steps = first_day["steps"]

    assert first_steps[0]["id"] == "day-01-article-tutorial"
    assert first_steps[0]["contentKind"] == "text"
    assert all(step.get("title") != "Программа Мастер-класса" for step in first_steps)
    assert [
        step["title"] for step in first_steps if step.get("kind") == "article"
    ] == [
        "Как устроен Мастер-класс",
        "Как вести дневник питания",
        "Всё о весах и взвешиваниях",
    ]
    messenger_index = next(
        index for index, step in enumerate(first_steps)
        if step["id"] == "day-01-messenger-link"
    )
    assert messenger_index > next(
        index for index, step in enumerate(first_steps)
        if step["id"] == "day-01-article-02"
    )
    assert messenger_index < next(
        index for index, step in enumerate(first_steps)
        if step["id"] == "day-01-questionnaire"
    )
    messenger_step = next(
        step for step in first_steps if step["id"] == "day-01-messenger-link"
    )
    assert messenger_step["summary"] == ""

    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")
    messenger_panel = re.search(
        r'<section class="messenger-popup" id="messenger-popup".*?</section>',
        course_html,
        flags=re.S,
    )
    assert messenger_panel is not None
    messenger_html = messenger_panel.group(0)
    course_css = (root / "backend" / "app" / "static" / "course-visual.css").read_text(encoding="utf-8")
    assert ".articlep:not(.eyebrow):not(.hero-lead):not(.eyebrow-time){margin:0px0px18px;}" in re.sub(r"\s+", "", course_css)
    assert "Давайте убьём двух зайцев сразу" in messenger_html
    assert "Реклама Мастер-класса больше приходить не будет" in messenger_html
    assert "Если двумя — подключите оба и выберите основной" in messenger_html
    assert "/api/masterclass/messengers?" in course_html
    assert "if(messengerConfirmed)advanceCourseStep" in course_html
    assert "Персональная ссылка для подключения действует 15 минут" not in course_html
    assert "pendingQuestionnaireSaves[key]=request.then" in course_html
    assert "document.querySelector('#questionnaire-continue').disabled=false" in course_html
    assert "advanceCourseStep(d,currentStep,false)" in course_html
    assert "if(result.course_step_completed){state.steps[key]=true;save();renderMenu();return result}" in course_html
    assert "if(!step.hidden&&step.contentAsset)" in course_html
    assert "loadPublishedMaterials" not in course_html
    assert "'&step_id='+encodeURIComponent(step.id)" in course_html
    assert "var bundled=SERVER_MODE?Promise.resolve():loadManifestContent(manifest)" in course_html
    assert "function ensureStepContent(step)" in course_html
    assert "if(contentRequests[asset])return contentRequests[asset]" in course_html
    assert "EdabalansEmbed.loadingHtml('Загрузка материала')" in course_html
    assert "return!step.hidden&&!step.nested&&['messenger','offer']" in course_html
    assert "day.shortTitle||day.title" not in course_html
    assert "return day.tocSummary||generated" in course_html
    assert "esc(nextDay.title)" in course_html
    assert "d.nextTeaser" not in course_html
    assert "d.assignmentLead" not in course_html
    assert "d.assignmentText" not in course_html
    assert "d.kicker" not in course_html
    assert "afterLead" in course_html
    assert "esc(t.title)" in course_html
    assert "esc(t.summary)" not in course_html
    assert "pages[step.contentPageTitle||step.title]" in course_html
    assert "videoId:step.videoId,image:step.image" in course_html
    assert "materialMedia(t)+body" in course_html
    day_four_dqs = manifest["days"][3]["steps"][1]
    assert day_four_dqs["id"] == "day-04-dqs"
    assert day_four_dqs["kind"] == "dqs"
    assert day_four_dqs["contentAsset"] == "19-dqs-access-and-print-options.md"
    assert "openDqsMaterial" in course_html
    assert "if(step.kind==='dqs'&&step.contentAsset){openDqsMaterial(d,stepIndex);return}" in course_html
    assert "pending=openDqsMaterial(d,stepIndex)" in course_html
    assert "dqsTutorialRequested=true;openDqsApplication(d,stepIndex);return" in course_html
    assert "dqs/link-to-telegram" not in course_html
    assert "Скачать печатный вариант" in course_html
    assert "Открыть приложение" in course_html
    assert "dqs-copy-link" not in course_html
    assert "function dqsDirectUrl()" not in course_html
    assert "https://похудение-это-есть.рф/dqs" not in course_html
    assert "/api/masterclass/apps/" in course_html
    assert "revealCourseApplication('dqs',d,stepIndex,'dqs-material',true)" in course_html
    assert "if(!SERVER_MODE||!COURSE_APP_REVEALS" in course_html
    calories_html = client.get("/apps/calories-course.html").text
    assert "COURSE_APP_REVEALS=false" in calories_html
    assert "dqs-material-actions" in course_html
    assert re.search(
        r'id="dqs-print" href="https://xn-----jlceacr3bggd8ajed5a6kl\.xn--p1ai'
        r'/media/reviews/site-images-remaining-v1/[a-f0-9]{64}\.webp"',
        course_html,
    )
    assert "mobile-article-toc-button" in course_html
    assert "article-toc-button" in course_html
    assert "Содержание" in course_html
    assert "querySelectorAll('#article h2')" in course_html
    assert "articleTocHeadings.length<3" in course_html
    assert "event.key==='Escape'" in course_html
    assert "aria-current','location'" in course_html
    assert "configureArticleToc();document.querySelector('#prev')" in course_html
    assert "target.focus({preventScroll:true})" in course_html
    assert "event.target.closest('#mobile-article-toc-popover')" in course_html
    assert "atPageEnd=window.innerHeight+window.scrollY" in course_html
    assert (
        "articleTocHeadings[0].textContent.trim().toLocaleLowerCase('ru-RU')===titleText)"
        "articleTocHeadings.shift()"
    ) in course_html
    assert '.article-toc-popover a::before' in course_css
    assert '.mobile-article-toc-popover a::before' in course_css
    compact_css = re.sub(r"\s+", "", course_css)
    assert '#days.day-button.active{box-shadow:' not in compact_css
    assert '#days.day-button.current-material{position:relative;margin:0px!important;outline:0px!important;}' in compact_css
    assert '.day-button.recipe,#days.day-button.recipe{position:relative;box-shadow:inset3px0var(--accent-gold-start)!important;}' in compact_css

    static_dir = root / "backend" / "app" / "static"
    editor_html = (static_dir / "course-structure-editor.html").read_text(encoding="utf-8")
    editor_js = (static_dir / "course-structure-editor.js").read_text(encoding="utf-8")
    assert "Сохранить и применить" in editor_html
    assert "Добавить материал" not in editor_html + editor_js
    assert "Лозунг дня" not in editor_js
    assert "Короткое название" not in editor_js
    assert "Файл материала" not in editor_js
    assert "Системный шаг" not in editor_js
    assert "Добавление, удаление и перестановка" not in editor_js
    assert "ID: " in editor_js
    assert "Редактировать текст" in editor_js
    material_editor_html = (static_dir / "course-material-editor.html").read_text(encoding="utf-8")
    material_editor_js = (static_dir / "course-material-editor.js").read_text(encoding="utf-8")
    assert "Сохранить черновик" in material_editor_html
    assert "Опубликовать" in material_editor_html
    assert "Что изменилось" in material_editor_html
    assert "/preview" in material_editor_js
    assert "/draft" in material_editor_js
    assert "/publish" in material_editor_js
    assert "/rollback" in material_editor_js

    fourth_day = manifest["days"][3]
    dqs_step = next(step for step in fourth_day["steps"] if step["kind"] == "dqs")
    assert dqs_step["completion"] == "tutorial_completed"
    assert "event.detail.completion!=='tutorial'" in course_html
    assert "saveDqsTutorialCompletion(d,currentStep)" in course_html
    assert "function saveDqsTutorialCompletion(d,step)" in course_html
    assert "markStep(d,step).then(function()" in course_html
    assert "document.querySelectorAll('[data-dqs-tutorial-link]')" in course_html
    assert "openRequestedDqsTutorial(window)" in course_html

    dqs_html = (
        root / "backend" / "app" / "static" / "apps" / "dqs.html"
    ).read_text(encoding="utf-8")
    assert "action:'completeTutorial'" in dqs_html
    assert "completion:'tutorial'" in dqs_html
    assert "window.EdabalansDqsOpenTutorial" in dqs_html

    gallery_steps = [
        (day["number"], step["id"])
        for day in manifest["days"]
        for step in day.get("steps", [])
        if step.get("imagePresentation") == "gallery"
    ]
    assert gallery_steps == [(4, "day-04-article-01")]

    dqs_source = (root / "content" / "masterclass" / "source-current" / "13-dqs-system.txt").read_text(encoding="utf-8")
    assert [f"[[DQS_MATRIX:{kind}]]" for kind in ["all", "plants", "proteins", "fats", "garnishes", "harmful"]] == [
        marker for marker in dqs_source.splitlines() if marker.startswith("[[DQS_MATRIX:")
    ]
    assert "[[GALLERY:dqs-home]]" in dqs_source
    assert "[[GALLERY:dqs-takeout]]" in dqs_source
    assert "Код будет выполнен на опубликованной странице" not in dqs_source
    assert "XXXXXXXXXXXXXXXXXXXX" not in dqs_source
    assert dqs_source.count("[[DQS_MATRIX:") == 6
    assert dqs_source.count("[[GALLERY:") == 2
    assert (
        dqs_source.count("> **Стандартная порция:")
        + dqs_source.count("> **Стандартные порции:")
    ) == 12
    assert all(
        heading in dqs_source
        for heading in (
            "## → Фрукты и Овощи",
            "## → Мясо, птица, рыба, яйца и морепродукты",
            "## → Масло и другие добавленные жиры",
            "## → Цельные злаки",
            "## Переходим к вредным категориям!",
            "## Шпаргалка по порциям",
            "## Примеры",
        )
    )

    course = client.get("/apps/masterclass-course.html").text
    assert course.count("<style>") == 0
    assert 'src="/assets/content-gallery.js?v=source-slider"' in course
    assert "renderContentEmbeds" in course
    assert ".replace(/\\*([^*]+)\\*/g,'<em>$1</em>')" in course
    assert "function endQuote()" in course
    assert re.search(r"\.dqs-matrix-grid\s*\{[^}]*display:\s*grid", course_css)
    assert 'id="course-tutorial"' in course
    tutorial = course[course.index("function tutorialPreview"):course.index("function openTutorial")]
    slides = tutorial[tutorial.index("function tutorialSlides"):tutorial.index("function renderTutorial")]
    assert "grid-template-columns: minmax(0px, 1.35fr) minmax(300px, 0.65fr)" in course_css
    assert "height: 100dvh" in course_css
    assert slides.count("{title:") == 5
    assert all(label in slides for label in ("Галочка", "стрелка", "замок"))
    assert "прогресс сохранится автоматически" in slides
    assert "contacts" not in tutorial.lower()
    assert "серге" not in tutorial.lower()
    assert "card.scrollTop=0" in tutorial
    assert "tutorialStep++;renderTutorial()" in course
    assert "tutorialStep--;renderTutorial()" in course
    assert "splitArticleHtml(firstFivePresentation(t),!pages['step:'+t.stepId]&&t.imagePresentation==='gallery')" in course
    assert re.search(r"function\s+firstFivePresentation\(", course)
    assert "DQS_CATEGORY_ROWS" in course
    assert "COURSE_CONTENT_CACHE_VERSION='20260826-dqs-article'" in course
    assert "overflow-wrap: anywhere" in course_css
    assert "renderContentEmbeds(parts.body)" in course
    assert "window.EdabalansContentGallery.bind(article)" in course


def test_masterclass_second_day_contains_current_diet_questionnaire() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads(
        (root / "content" / "masterclass" / "course" / "course.json").read_text(
            encoding="utf-8"
        )
    )
    step = manifest["days"][1]["steps"][2]
    assert step["id"] == "day-02-current-diet"
    assert step["kind"] == "questionnaire"
    assert step["questionnaireKind"] == "current-diet"
    assert step["label"] == "Заполните опросник: а какая у вас сейчас «диета»?"
    assert step["summary"] == ""


def test_masterclass_day_three_order_and_cards_have_no_editorial_markers() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads(
        (root / "content" / "masterclass" / "course" / "course.json").read_text(
            encoding="utf-8"
        )
    )
    assert [step["id"] for step in manifest["days"][2]["steps"]] == [
        "day-03-video-01",
        "day-03-article-02",
        "day-03-article-03",
    ]
    assert [step.get("contentAsset") for step in manifest["days"][2]["steps"]] == [
        "06-necessary-restrictions.md",
        "08-whole-processed-ultraprocessed-food.md",
        "07-reading-labels.md",
    ]

    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")
    assert "Нужна редактура" not in course_html
    assert "Черновик · требуется редактура" not in course_html
    assert "draft-badge" not in course_html
    assert ".topic.draft" not in course_html


def test_emotional_hunger_guide_is_published_and_navigable() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads(
        (root / "content" / "masterclass" / "course" / "course.json").read_text(
            encoding="utf-8"
        )
    )
    guide = next(
        step
        for step in manifest["days"][8]["steps"]
        if step["id"] == "day-09-article-01"
    )
    assert guide["hidden"] is False
    assert guide["status"] == "ready"
    assert guide["contentKind"] == "text"
    assert guide["required"] is True
    assert "locked" not in guide
    assert "badge" not in guide

    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")
    assert "function stepNavigable(d,i)" in course_html
    assert "!d.steps[i].locked" in course_html
    assert "step&&step.locked?(step.badge||'Скоро')" in course_html
    assert "topic-badge" in course_html


def test_masterclass_plain_images_have_no_caption_or_decorative_container() -> None:
    root = Path(__file__).resolve().parents[2]
    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")

    assert '<img class="day-media-image"' in course_html
    assert '<div class="media image"' not in course_html
    assert 'class="caption"' not in course_html
    assert ".media.image" not in course_html
    assert "box.querySelectorAll('figcaption')" in course_html
    assert "img.classList.add('article-inline-image')" in course_html


def test_masterclass_manifest_is_the_complete_canonical_program() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = normalize_seed(json.loads(
        (root / "content" / "masterclass" / "course" / "course.json").read_text(
            encoding="utf-8"
        )
    ))

    assert manifest["schemaVersion"] == 2
    assert manifest["status"] == "current_runtime_manifest"
    assert [day["number"] for day in manifest["days"]] == list(range(1, 21))

    required_day_fields = {
        "title", "tocSummary", "lead", "media", "videoId", "image", "intro",
        "afterTitle", "afterText", "checks", "steps",
        "implementation", "publicationStatus",
    }
    step_ids: list[str] = []
    for day in manifest["days"]:
        assert required_day_fields <= day.keys(), day["number"]
        assert day["media"] in {"video", "image", "none"}
        assert day["checks"]
        for step in day["steps"]:
            assert step.get("id")
            assert step.get("kind")
            assert "summary" in step
            step_ids.append(step["id"])
    assert len(step_ids) == len(set(step_ids))

    assert [
        step["title"] for step in manifest["days"][5]["steps"]
        if step["kind"] == "article" and not step.get("hidden", False)
    ] == [
        "Принцип опорных точек", "Эволюция рецепта на примере овсянки",
        "Правило 1%",
    ]
    recipe_step = next(
        step
        for step in manifest["days"][6]["steps"]
        if step["id"] == "day-07-recipes-part-1"
    )
    assert recipe_step["kind"] == "article"
    assert recipe_step["title"] == "Первая подборка рецептов"
    assert [
        step["title"] for step in manifest["days"][15]["steps"]
        if step["kind"] == "article" and not step.get("hidden", False)
    ] == [
        "Примеры дневников участников Мастер-класса с прошлых потоков",
    ]
    assert [
        step["title"] for step in manifest["days"][19]["steps"]
        if step["kind"] == "article"
    ] == [
        "Фазы и периодизация похудения",
    ]

    course_html = (
        root / "backend" / "app" / "static" / "masterclass-first-days-preview.html"
    ).read_text(encoding="utf-8")
    assert "d.steps[i].required!==false" in course_html
    assert "var video=String(d.videoId||'').trim()?" in course_html


def test_masterclass_nested_recipe_pages_stay_out_of_outline_and_return_to_parent() -> None:
    root = Path(__file__).resolve().parents[2]
    page = (root / "backend/app/static/masterclass-first-days-preview.html").read_text(
        encoding="utf-8"
    )

    assert "!step.hidden&&!step.nested" in page
    assert "step.hidden||step.nested?'':courseStepCard" in page
    assert "if(d.steps[i].nested)return true" in page
    assert "step.parentStepId?stepIndexById(d,step.parentStepId):-1" in page
    assert "К подборке рецептов ←" in page


def test_masterclass_media_uses_present_links_and_player_route(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    course_html = client.get("/apps/masterclass-course.html").text
    assert "function directMp4(value)" in course_html
    assert "'/apps/video-player.html?src='" in course_html
    assert "'&chapters='+encodeURIComponent(JSON.stringify(d.timings))" in course_html
    assert "directMp4(String(d.videoId||''))?'':timingBlock(d)" in course_html
    assert "TBbi2ibz" not in course_html

    player = client.get("/apps/video-player.html")
    assert player.status_code == 200
    assert "runtimeParams.get('src')" in player.text
    assert "CONTENTS_ENABLED = !runtimeParams.has('src') || runtimeChapters.length > 0" in player.text
    assert "runtimeParams.get('chapters')" in player.text
    assert "video.poster = poster" in player.text


def test_legal_friendly_routes_are_public() -> None:
    assert client.get("/legal").status_code == 200
    assert client.get("/legal/").status_code == 200
    assert client.get("/legal/disclaimer").status_code == 200
    assert client.get("/legal/privacy").status_code == 200
    assert client.get("/legal/consent").status_code == 200
    assert client.get("/legal/messages").status_code == 200
    assert client.get("/legal/offer").status_code == 200
    assert client.get("/legal/legal.css").status_code == 200
    assert client.get("/legal/unknown").status_code == 404
    for route in ("", "disclaimer", "privacy", "consent", "messages", "offer"):
        suffix = f"/{route}" if route else ""
        page = client.get(f"/legal{suffix}").text
        assert "data-edabalans-site-footer" in page
        assert '<script src="/site-footer.js" defer></script>' in page
        assert "legal-footer" not in page
        assert "data-year" not in page


def test_legal_navigation_uses_current_origin_paths() -> None:
    for document in ("", "disclaimer", "privacy", "consent", "messages", "offer"):
        response = client.get("/legal" + ("/" + document if document else ""))
        assert response.status_code == 200
        links = re.findall(r'<a\b[^>]*\bhref="([^"]+)"', response.text)
        documents = [url for url in links if "/legal/" in url]
        assert len(documents) >= 4
        assert all(url.startswith("/legal/") for url in documents)
        assert re.search(r'href="/legal/legal\.css(?:\?[^\"]*)?"', response.text)
        assert '<script src="/site-footer.js" defer></script>' in response.text


def test_checkout_and_cookie_legal_links_use_current_origin_paths() -> None:
    from app.legal_service import LEGAL_DOCUMENTS

    checkout = client.get("/assets/masterclass.js").text
    for document in ("offer", "consent"):
        assert f'href="/legal/{document}"' in checkout
        assert "https://похудение-это-есть.рф/legal/" not in checkout
    for path in ("/embed.js", "/cookie-notice.js"):
        response = client.get(path)
        assert response.status_code == 200
        assert "/legal/privacy" in response.text
        assert "https://похудение-это-есть.рф/legal/privacy" not in response.text
        assert "APP_HOST + '/legal/privacy.html'" not in response.text
    embed = client.get("/embed.js").text
    account = (Path(__file__).parents[1] / "app/static/apps/account.html").read_text(encoding="utf-8")
    assert "escapeHtml(APP_HOST + item.url)" in embed
    assert "esc(host+item.url)" in account
    assert "escapeHtml('https://похудение-это-есть.рф' + item.url)" not in embed
    assert "esc('https://похудение-это-есть.рф'+item.url)" not in account
    for document in LEGAL_DOCUMENTS:
        assert document["url"] in {"/legal/disclaimer", "/legal/consent"}
        assert client.get(document["url"]).status_code == 200


def test_intensive_concept_pages_are_public() -> None:
    client.cookies.clear()
    menu = client.get("/intensive/archive")
    assert menu.status_code == 200
    assert "Бесплатный интенсив" in menu.text
    assert "«Последнее похудение»" in menu.text
    assert 'data-view="menu"' in menu.text
    assert re.search(r'href="/intensive/intensive-components\.css(?:\?[^\"]*)?"', menu.text)
    assert 'src="/intensive/max-full-colored-official.png"' in menu.text
    assert client.get("/intensive/menu").text == menu.text
    entry = client.get("/intensive/start", follow_redirects=False)
    assert entry.status_code == 307
    assert entry.headers["location"] == "/intensive"

    expected_titles = {
        "day-1": "пищевые привычки",
        "day-2": "помогает худеть",
        "day-3": "КАЛОРИИ",
        "day-4": "ЭТО МАРАФОН",
    }
    for day_code, title in expected_titles.items():
        friendly = client.get(f"/intensive/{day_code}", follow_redirects=False)
        html = client.get(f"/intensive/{day_code}.html", follow_redirects=False)
        assert friendly.status_code == 200
        assert html.status_code == 200
        assert html.text == friendly.text
        assert title in friendly.text
        assert "Бесплатный интенсив" in friendly.text
        assert "data-edabalans-site-header" in friendly.text
        assert "data-edabalans-site-footer" in friendly.text
        if day_code in {"day-1", "day-2", "day-3"}:
            assert 'data-channel-block hidden' in friendly.text
            assert '/intensive/runtime.js?v=3' in friendly.text
        else:
            assert '/intensive/runtime.js?v=4' in friendly.text
            assert 'class="masterclass-cta" href="/#pricing"' in friendly.text
            assert 'скидка 1000 рублей' not in friendly.text
        assert "EDITOR NOTE" not in friendly.text
    stylesheet = client.get("/intensive/intensive-components.css")
    assert stylesheet.status_code == 200
    assert ".intensive-meta" in stylesheet.text
    assert ".channel-button--telegram" in stylesheet.text
    script = client.get("/intensive/runtime.js")
    assert script.status_code == 200
    assert "97331502" in script.text
    assert "intensive_next_day_unlocked" in script.text
    assert "intensive_required_post_open" in script.text
    assert "localStorage" in script.text
    assert "edabalans_intensive_progress" not in script.text
    assert "/api/intensive/state" in script.text
    assert "/api/intensive/offer-token" not in script.text
    day_offer_runtime = script.text.split("function setupDayFourLink", 1)[1].split("function setupVideoAnalytics", 1)[0]
    assert "IntersectionObserver" not in day_offer_runtime
    assert "link.addEventListener(\"click\"" in day_offer_runtime
    assert "/#pricing" in script.text
    assert "serverState.identified && !(serverState.assignment_days || []).includes(day)" in script.text
    assert 'block.hidden = false' in script.text
    assert "unlocked_days: [1, 2, 3, 4]" in script.text
    assert 'method: "POST"' in script.text
    assert "target_url: MASTERCLASS_URL" in script.text
    assert 'goal("page_progress", {day: 1, progress_percent: milestone})' in script.text
    assert "window.requestAnimationFrame(measure)" in script.text
    loader = client.get("/intensive/tilda-loader.js")
    assert loader.status_code == 200
    assert loader.headers["content-type"].startswith("text/javascript")
    assert loader.headers["cache-control"] == "no-cache"
    assert loader.headers["access-control-allow-origin"] == "*"
    assert "[data-edabalans-intensive]" in loader.text
    assert "appHost + '/intensive/archive'" in loader.text
    assert "DOMParser" in loader.text
    assert "intensive_home_open" in loader.text
    assert "intensive_menu_open" in loader.text
    assert "intensive_masterclass_click" in loader.text
    assert "mc.yandex.ru/metrika/tag.js" in loader.text
    assert "createElement('iframe')" not in loader.text
    assert "/intensive/tilda-loader.js" not in client.get("/openapi.json").json()["paths"]
    assert client.get("/intensive/day-1/post/telegram").status_code == 404
    assert client.post("/api/intensive/day-1/post/telegram").status_code == 200
    assert client.get("/intensive/max-full-colored-official.png").status_code == 200
    header_script = client.get("/site-header.js").text
    assert "EdabalansSiteHeader" in header_script
    assert "publicRoot + '/lk'" in header_script
    assert "Зарегистрироваться" in header_script
    assert client.get("/intensive/assets/intensive-day-2/intro-cat.png").status_code == 200
    assert client.get("/intensive/assets/intensive-day-2/not-found.png").status_code == 404
    assert client.get("/intensive/day-5").status_code == 404
    assert client.get("/intensive/day-5.html").status_code == 404

    landing = client.get("/preview/homepage-mobile").text
    assert "get('intensive_offer')" in landing
    assert "pricingUrl.searchParams.set('intensive_offer', offerToken)" in landing
    assert "intensive_offer: offerToken || null" in landing


def test_removed_video_player_preview_routes_are_unavailable() -> None:
    assert client.get("/video-player-preview").status_code == 404
    assert client.get("/assets/video-player.css").status_code == 404
    assert client.get("/assets/video-player.js").status_code == 404


def test_masterclass_sales_fragment_uses_server_price_codes() -> None:
    response = client.get("/apps/masterclass-sales.html")
    assert response.status_code == 200
    assert 'id="masterclass-sales-app"' in response.text
    assert "/api/pricing/site" in response.text
    assert "/api/pricing/site/checkout" in response.text
    assert "data-price-code=\"'+esc(tariff.code)+'\"" in response.text
    assert "data-buy=\"'+esc(tariff.code)+'\"" in response.text
    assert "location.hash=result.cart_command" in response.text
    loader = client.get("/embed.js").text
    assert "'masterclass-sales': 'masterclass-sales-app'" in loader


def test_tilda_homepage_loader_is_public_and_uses_server_owned_page() -> None:
    response = client.get("/homepage.js")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["access-control-allow-origin"] == "*"
    assert "[data-edabalans-homepage]" in response.text
    assert "/preview/homepage-release-candidate?embed=tilda" in response.text
    assert "DOMParser" in response.text
    assert "edabalans_intensive_offer_v1" in response.text
    assert "edabalans_checkout_source_v1" in response.text
    assert "EdabalansCheckoutSourceContext" in response.text
    assert "window.localStorage" in response.text
    assert "history.replaceState" in response.text
    assert "data-production-src" in response.text
    assert "data-production-href" in response.text
    assert "createElement('iframe')" not in response.text
    assert "/homepage.js" not in client.get("/openapi.json").json()["paths"]

    embedded_source = client.get("/preview/homepage-release-candidate?embed=tilda")
    assert embedded_source.status_code == 200
    assert 'data-tilda-homepage-embed="true"' in embedded_source.text
    assert 'data-pricing-endpoint="/api/pricing/site"' in embedded_source.text
    assert "Ваша персональная скидка за прохождение бесплатного интенсива — 1 000 ₽" in embedded_source.text
    assert 'data-price-field="personal-sale"' in embedded_source.text
    assert "personal_sale_amount" in embedded_source.text

    shell = client.get("/preview/homepage-tilda-shell")
    assert shell.status_code == 200
    assert shell.headers["x-robots-tag"] == "noindex, nofollow"
    assert 'data-edabalans-homepage' in shell.text
    assert '<script src="/homepage.js" defer></script>' in shell.text
    assert "/preview/homepage-tilda-shell" not in client.get("/openapi.json").json()["paths"]


def test_dqs_notifies_course_only_after_server_save(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    response = client.get("/apps/dqs.html")
    rules = client.get("/apps/dqs-category-rules.js")

    assert response.status_code == 200
    assert rules.status_code == 200
    assert "EdabalansDqsCategoryRows" in rules.text
    assert "'edabalans:app-completed'" in response.text
    assert "app:'dqs'" in response.text


def test_tilda_origin_is_allowed_for_api_preflight() -> None:
    response = client.options(
        "/api/apps/metabolism",
        headers={
            "Origin": "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_strength_application_loads_shared_journal_assets(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    response = client.get("/apps/strength.html")
    assert response.status_code == 200
    assert '<div id="strength-app">' in response.text
    assert 'id="ed-app-icon-definitions-strength"' in response.text
    for icon in ("calendar-days", "circle-help", "settings", "user-round", "x"):
        assert f'<symbol id="app-ui-{icon}"' in response.text
    assert response.text.index('<symbol id="app-ui-calendar-days"') < response.text.index('<div id="strength-app">')
    for name, mime in [("strength-journal.css", "text/css"), ("strength-journal-model.js", "javascript"), ("strength-template-board.js", "javascript")]:
        assert f'/assets/{name}' in response.text
        asset = client.get(f"/assets/{name}")
        assert asset.status_code == 200
        assert mime in asset.headers["content-type"]


def test_strength_sender_mask_uses_a_served_svg(monkeypatch) -> None:
    monkeypatch.setattr("app.app_routes.application_manager", lambda request, db: "test-admin")
    stylesheet = client.get("/assets/strength-journal.css")
    assert stylesheet.status_code == 200
    masks = set(re.findall(r"url\(['\"]?([^)'\"\s]+)", stylesheet.text))
    assert masks, "The send button needs a visible monochrome mask"
    for path in masks:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith("image/svg+xml")
        assert "<path" in response.text


def test_strength_install_metadata_uses_existing_training_entry_without_offline_storage():
    import io
    from PIL import Image
    page = client.get('/training')
    assert 'rel="manifest" href="/assets/strength.webmanifest"' in page.text
    assert 'rel="apple-touch-icon" href="/assets/strength-pwa-180.png"' in page.text
    assert '<meta name="color-scheme" content="only light">' in page.text
    assert '<meta name="color-scheme" content="only light">' not in client.get('/lk').text
    manifest = client.get('/assets/strength.webmanifest')
    assert manifest.status_code == 200 and 'application/manifest+json' in manifest.headers['content-type']
    data = manifest.json()
    assert data['start_url'] == data['id'] == '/training' and data['display'] == 'standalone'
    assert data['scope'] == '/'
    assert 'serviceWorker.register' not in page.text
    for icon in data['icons']:
        asset = client.get(icon['src'])
        assert asset.status_code == 200 and 'image/png' in asset.headers['content-type']
        assert 'x'.join(map(str, Image.open(io.BytesIO(asset.content)).size)) == icon['sizes']


def test_account_install_covers_courses_and_apps_with_a_stable_private_entry():
    import io
    from html.parser import HTMLParser
    from urllib.parse import urljoin, urlsplit

    from PIL import Image

    class HeadLinks(HTMLParser):
        def __init__(self, source):
            super().__init__()
            self.links = {}
            self.meta = {}
            self.feed(source)

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == 'link':
                self.links[attrs.get('rel')] = attrs.get('href')
            if tag == 'meta':
                self.meta[attrs.get('name')] = attrs.get('content')

    for path in ('/lk', '/lk/', '/lk?course_day=3&account_user=123', '/dqs', '/metabolism', '/recipes'):
        page = client.get(path)
        assert page.status_code == 200, path
        head = HeadLinks(page.text)
        manifest = client.get(head.links['manifest'])
        assert manifest.status_code == 200
        assert manifest.headers['content-type'].startswith('application/manifest+json')
        assert manifest.headers['cache-control'] == 'no-cache'
        data = manifest.json()
        assert data['start_url'] == data['id'] == '/lk'
        assert data['display'] == 'standalone'
        assert head.meta['apple-mobile-web-app-capable'] == 'yes'
        assert client.get(head.links['apple-touch-icon']).status_code == 200
        scope = urlsplit(urljoin(str(manifest.url), data['scope']))
        for route in ('/lk', '/training', '/dqs', '/metabolism', '/recipes'):
            assert urlsplit(str(client.base_url)).netloc == scope.netloc
            assert route.startswith(scope.path)

    assert {icon['sizes'] for icon in data['icons']} >= {'192x192', '512x512'}
    for icon in data['icons']:
        asset = client.get(icon['src'])
        assert asset.status_code == 200
        assert asset.headers['content-type'].startswith('image/png')
        assert 'x'.join(map(str, Image.open(io.BytesIO(asset.content)).size)) == icon['sizes']
    assert client.get('/assets/unknown.webmanifest').status_code == 404


def test_brandbook_shared_admin_navigation_is_public_without_opening_admin_assets() -> None:
    page = client.get("/preview/app-visual-catalog/brandbook")
    assert page.status_code == 200
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    expected = {"admin-workspaces.css": "text/css", "admin-workspaces.js": "javascript"}
    references = re.findall(r'<(?:link|script)\b[^>]*(?:href|src)="([^"]+)"', page.text)
    urls = [url for url in references if urlsplit(url).path.rsplit("/", 1)[-1] in expected]
    assert len(urls) == 2
    assert {urlsplit(url).path for url in urls} == {"/assets/" + name for name in expected}
    for url in urls:
        parts = urlsplit(url)
        assert not parts.netloc
        name = parts.path.rsplit("/", 1)[-1]
        asset = client.get(url)
        assert asset.status_code == 200, url
        assert expected[name] in asset.headers["content-type"]
        assert asset.content == (static_dir / name).read_bytes()
        assert client.get("/admin/static/" + name).status_code == 401
    assert client.get("/assets/admin.js").status_code == 404
    assert client.get("/assets/unknown.css").status_code == 404
    assert client.get("/assets/client-dashboard.js").status_code == 404


def test_messenger_template_uses_only_existing_public_assets() -> None:
    page = client.get("/preview/app-visual-catalog/brandbook")
    assert page.status_code == 200
    frames = re.findall(r'<iframe\b[^>]*src="(/preview/app-visual-catalog/messengers)"[^>]*>', page.text)
    assert frames == ["/preview/app-visual-catalog/messengers"]
    frame_tag = re.search(r'<iframe\b[^>]*src="/preview/app-visual-catalog/messengers"[^>]*>', page.text).group(0)
    assert 'sandbox=""' in frame_tag
    template = client.get(frames[0])
    assert template.status_code == 200
    assert template.headers["content-type"].startswith("text/html")
    assert template.headers["cache-control"] == "no-cache"
    assert template.headers["x-robots-tag"] == "noindex, nofollow"
    assert template.headers["content-security-policy"] == "sandbox"
    root = Path(__file__).resolve().parents[2]
    canonical = root / "content/design-workflow/templates/social-contact-buttons"
    assets = {
        "manrope-800.ttf": "/intensive/assets/roadmap/manrope-800.ttf",
        "max-full-colored-official.png": "/preview/homepage-mobile/max-full-colored-official.png",
        "max-full-colored-dark-official.png": "/preview/homepage-mobile/max-full-colored-dark-official.png",
    }
    # Approved template resources; their source-folder copies are not shipped.
    resource_hashes = {
        "manrope-800.ttf": "b8f802f05b322a7345805f5b89f8bb976604cc719a91530918d5ce3c47160950",
        "max-full-colored-official.png": "13114e17577356603db4c8923023b6e61e139255b1e037ab56684e75c585e5e6",
        "max-full-colored-dark-official.png": "8070d6a897d91149b4cb5204ecfa167ce937e16793c26a138e2105f419312594",
    }
    expected = (canonical / "index.html").read_text(encoding="utf-8")
    for name, url in assets.items():
        expected = expected.replace(name, url)
    assert template.text == expected
    references = re.findall(r'(?:src="|url\(\x27)(/[^"\x27]+)', template.text)
    assert set(references) == set(assets.values())
    for name, url in assets.items():
        asset = client.get(url)
        assert asset.status_code == 200
        assert sha256(asset.content).hexdigest() == resource_hashes[name]
        if name.endswith(".png"):
            assert asset.headers["content-type"].startswith("image/png")
        else:
            assert asset.headers["content-type"].split(";")[0] in {"font/ttf", "application/octet-stream"}
            assert asset.content.startswith(b"\x00\x01\x00\x00")
    assert "<script" not in template.text.lower()
    assert "<form" not in template.text.lower()
    assert client.get("/preview/app-visual-catalog/messengers/unknown.css").status_code == 404
    assert client.get("/preview/app-visual-catalog/messengers?template=../../private").text == expected
