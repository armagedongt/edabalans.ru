from app.site_links import relative_site_url
import hashlib
import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import require_admin  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client():
    engine = create_engine("sqlite+pysqlite:///:memory:",
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    def database():
        with Session(engine) as db:
            yield db

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[require_admin] = lambda: "homepage-test"
    yield TestClient(app)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)
    engine.dispose()


def source(client):
    return client.get("/admin/api/public-site/homepage").json()["active"]


@pytest.mark.parametrize("slot_index", [0, 2])
def test_replacing_fixed_homepage_photo_preserves_the_entire_rest_of_layout(client, slot_index):
    from app.homepage_content_service import image_definitions
    initial = client.get("/preview/homepage-release-candidate").text
    current = source(client)
    slot = image_definitions()[slot_index]
    assert f"<!-- homepage-image:{slot['key']} -->" in current["markdown"]
    old_src = slot["originalSrc"]
    new_src = "https://example.test/replacement.png"
    source_url = old_src if old_src.startswith("https://") else "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai" + old_src
    changed = current["markdown"].replace(source_url, new_src, 1)
    saved = client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": changed})
    assert saved.status_code == 200, saved.text
    after = client.get("/preview/homepage-release-candidate").text
    assert after == initial.replace(f'src="{relative_site_url(old_src)}"', f'src="{new_src}"')
    assert source(client)["markdown"] == changed


def test_homepage_attachment_is_hidden_until_its_fixed_slot_is_published(client, monkeypatch):
    import base64
    from io import BytesIO
    from PIL import Image
    from app.blog_draft_routes import require_blog_admin, require_blog_mutation
    from app.homepage_content_service import image_definitions
    app.dependency_overrides[require_blog_admin] = lambda: "homepage-test"
    app.dependency_overrides[require_blog_mutation] = lambda: "homepage-test"
    monkeypatch.setattr("app.blog_draft_routes.admin_identity", lambda *_: "homepage-test")
    out = BytesIO()
    Image.new("RGB", (3, 2), "blue").save(out, format="PNG")
    raw = out.getvalue()
    uploaded = client.post("/admin/api/editorial/media", json={
        "scope": "homepage", "name": hashlib.sha256(raw).hexdigest() + ".png",
        "content_base64": base64.b64encode(raw).decode(), "alt": "Фото",
        "provenance": "owner-upload"})
    assert uploaded.status_code == 200, uploaded.text
    url = uploaded.json()["url"]
    assert client.get(url).status_code == 404
    initial = client.get("/preview/homepage-release-candidate").text
    current = source(client)
    old_src = image_definitions()[0]["originalSrc"]
    edited = current["markdown"].replace("https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai" + old_src, url, 1)
    result = client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": edited})
    assert result.status_code == 200, result.text
    assert client.get(url).content == raw
    assert client.get("/preview/homepage-release-candidate").text == initial.replace(
        f'src="{relative_site_url(old_src)}"', f'src="{relative_site_url(url)}"')


def test_previously_saved_image_override_renders_without_republication(client, monkeypatch):
    from types import SimpleNamespace
    from app import homepage_content_service as service
    initial = client.get("/preview/homepage-release-candidate").text
    payload = service.compile_homepage(source(client)["markdown"])
    slot = service.image_definitions()[0]
    legacy = "https://edabalans.ru/editorial-media/homepage/" + "a" * 64 + ".png"
    payload["images"][slot["key"]] = {"src": legacy, "alt": slot["alt"]}
    monkeypatch.setattr(service, "active_homepage", lambda _: SimpleNamespace(payload=payload))
    response = client.get("/preview/homepage-release-candidate")
    canonical = relative_site_url(legacy)
    assert response.status_code == 200
    assert response.text == initial.replace(f'src="{slot["originalSrc"]}"', f'src="{canonical}"')
    assert payload["images"][slot["key"]]["src"] == legacy


def test_initial_homepage_keeps_the_accepted_html_without_client_content_fetch(client):
    response = client.get("/preview/homepage-release-candidate")
    assert response.status_code == 200
    # Accepted shell includes analytics, shared frames and the reviewed lower-page rhythm.
    assert hashlib.sha256(response.text.encode()).hexdigest() == "8304cb4ab6ec378eb278172ed4de1f1b27ae9ee6348f8e5e01f2908a39f12b64"
    assert response.text.count('Разобрал 800 дневников питания!') == 1
    assert response.text.count('id="reader-channel-homepage"') == 1
    for anchor in ("reviews-featured", "review-lyubov", "review-dasha", "review-sveta"):
        assert response.text.count(f'id="{anchor}"') == 1
    assert "<!-- homepage-slot:" not in response.text
    faq = response.text.split("<template data-local-faq-template>", 1)[1].split("</template>", 1)[0]
    assert faq.count('class="faq-question-text"') == 17
    assert response.text.count('class="homepage-program__card"') == 5


def test_previous_homepage_revision_uses_release_defaults_and_stays_editable(client):
    from app.homepage_content_service import active_homepage, definitions

    fields, schema_hash = definitions()
    added = {slot["key"] for slot in fields if slot.get("seedDefault")}
    assert added
    with next(app.dependency_overrides[get_db]()) as db:
        doc = active_homepage(db)
        payload = dict(doc.payload)
        payload["fragments"] = {key: value for key, value in payload["fragments"].items() if key not in added}
        payload["markdown"] = re.sub(
            r"<!-- homepage:([\w.-]+) -->\n.*?\n<!-- /homepage:\1 -->\n",
            lambda match: "" if match[1] in added else match[0],
            payload["markdown"],
            flags=re.S,
        )
        payload["fragments"]["hero-outro.p-01"] = "Текст предыдущей активной редакции."
        doc.payload = payload
        db.commit()

    rendered = client.get("/").text
    assert "Текст предыдущей активной редакции." in rendered
    assert "По цифрам калорий этого не всегда видно." not in rendered
    assert "Раздел «Обсуждения»" in rendered
    editor = source(client)
    assert editor["schema_hash"] == schema_hash
    assert all(f"<!-- homepage:{key} -->" in editor["markdown"] for key in added)
    saved = client.put("/admin/api/public-site/homepage", json={
        "expected_version": editor["version"], "markdown": editor["markdown"],
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["active"]["version"] == editor["version"] + 1


def test_generated_link_quotes_cannot_escape_href_attribute(client):
    from html.parser import HTMLParser
    current = source(client)
    payload = '[x](https://example.com/"onmouseover="alert&#40;document.domain&#41;)'
    edited = current["markdown"].replace("Мастер-класс · 21 день", payload, 1)
    result = client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": edited,
    })
    assert result.status_code == 200
    attributes = []
    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "a":
                attributes.extend(attrs)
    Links().feed(client.get("/preview/homepage-release-candidate").text)
    assert any('"onmouseover="' in value for name, value in attributes if name == "href")
    assert not any(name.startswith("on") for name, _ in attributes)


def test_one_published_slot_changes_only_its_text_and_not_a_dated_snapshot(client):
    initial = client.get("/preview/homepage-release-candidate").text
    snapshot = client.get("/preview/homepage-version/v2026-09-22-3").text
    current = source(client)
    updated = current["markdown"].replace("Мастер-класс · 21 день", "Одно изменённое поле", 1)
    saved = client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": updated,
    })
    assert saved.status_code == 200
    assert saved.json()["active"]["version"] == current["version"] + 1
    assert client.get("/preview/homepage-release-candidate").text == initial.replace(
        "Мастер-класс · 21 день", "Одно изменённое поле", 1)
    assert client.get("/preview/homepage-version/v2026-09-22-3").text == snapshot
    embedded = client.get("/preview/homepage-release-candidate?embed=tilda").text
    assert 'data-tilda-homepage-embed="true"' in embedded
    assert 'data-pricing-endpoint="/api/pricing/site"' in embedded
    assert "Одно изменённое поле" in embedded


def test_stale_publication_does_not_overwrite_the_current_original(client):
    current = source(client)
    first = current["markdown"].replace("Мастер-класс · 21 день", "Первая редакция", 1)
    assert client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": first,
    }).status_code == 200
    stale = client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": current["markdown"],
    })
    assert stale.status_code == 409
    assert source(client)["markdown"] == first


@pytest.mark.parametrize("change", [
    "unsafe_html", "unsafe_markdown_link", "unknown_slot", "duplicate_slot", "missing_slot",
    "lost_inline_component", "unmarked_copy",
    "lost_visual_markup", "invalid_url",
])
def test_invalid_source_preserves_the_published_page(client, change):
    current = source(client)
    markdown = current["markdown"]
    match = re.search(r"<!-- homepage:([^ ]+) -->\n[\s\S]*?\n<!-- /homepage:\1 -->", markdown)
    assert match
    if change == "unsafe_html":
        markdown = markdown.replace("Мастер-класс · 21 день", '<img src=x onerror="alert(1)">', 1)
    elif change == "unsafe_markdown_link":
        markdown = markdown.replace("Мастер-класс · 21 день", '<a href="javascript:alert(1)">Текст</a>', 1)
    elif change == "unknown_slot":
        markdown = markdown.replace(match[1], "unknown.slot", 2)
    elif change == "duplicate_slot":
        markdown += "\n" + match[0]
    elif change == "missing_slot":
        markdown = markdown.replace(match[0], "", 1)
    elif change == "lost_inline_component":
        markdown = markdown.replace("homepage_inline(button-1)", "", 1)
    elif change == "lost_visual_markup":
        markdown = markdown.replace('<span class="site-title__plain" data-homepage-field="line-1">', "", 1)
    elif change == "invalid_url":
        markdown = markdown.replace("Мастер-класс · 21 день", "[Текст](https://[)", 1)
    else:
        markdown += "\nТекст вне адресного поля\n"
    initial = client.get("/preview/homepage-release-candidate").text
    assert client.put("/admin/api/public-site/homepage", json={
        "expected_version": current["version"], "markdown": markdown,
    }).status_code == 422
    assert source(client)["markdown"] == current["markdown"]
    assert client.get("/preview/homepage-release-candidate").text == initial


def test_shared_price_fields_and_media_are_not_a_second_markdown_owner(client):
    markdown = source(client)["markdown"]
    assert "data-price-field" not in markdown
    assert "data-product=" not in markdown
    assert "<img" not in markdown
    assert "<svg" not in markdown
    page = client.get("/preview/homepage-release-candidate").text
    assert 'data-price-field="sale"' in page
    assert 'data-product="program"' in page
    assert 'data-homepage-block="result"' in page and 'aria-labelledby="result-title" hidden' in page


def test_homepage_original_requires_existing_admin_authentication(client):
    app.dependency_overrides.pop(require_admin)
    assert client.get("/admin/api/public-site/homepage").status_code == 401


def test_shared_card_updates_without_republishing_homepage_or_exposing_retired_slot(client):
    home = source(client)
    assert 'homepage:free-intensive.aside-02' not in home['markdown']
    card = client.get('/admin/api/public-site/content/reader-subscription').json()['active']
    changed = card['markdown'].replace('Познакомьтесь с моим подходом поближе', 'Обновлённый общий текст')
    saved = client.put('/admin/api/public-site/content/reader-subscription', json={
        'expected_version': card['version'], 'markdown': changed})
    assert saved.status_code == 200, saved.text
    rendered = client.get('/preview/homepage-release-candidate')
    assert rendered.status_code == 200
    assert 'Обновлённый общий текст' in rendered.text
    assert source(client)['version'] == home['version']
    # Existing homepage bodies may still carry the old slot. It must never regain ownership.
    legacy = home['markdown'] + '\n<!-- homepage:free-intensive.aside-02 -->\nСтарая карточка\n<!-- /homepage:free-intensive.aside-02 -->\n'
    saved_home = client.put('/admin/api/public-site/homepage', json={
        'expected_version': home['version'], 'markdown': legacy})
    assert saved_home.status_code == 200, saved_home.text
    assert 'Старая карточка' not in source(client)['markdown']
    assert 'Обновлённый общий текст' in client.get('/preview/homepage-release-candidate').text


def test_active_pre_shared_slot_payload_renders_without_republication(client, monkeypatch):
    from types import SimpleNamespace
    from copy import deepcopy
    from app import homepage_content_service as service
    current = source(client)
    legacy = deepcopy(service.compile_homepage(current['markdown']))
    # Digest of the complete pre-rollout textSlots map, recorded at cd69fe1.
    legacy['schema_hash'] = 'b65bffd35026ebe3547f7548065fe99d7b800611c5fd2b0d33d354342028c539'
    legacy['fragments']['free-intensive.aside-02'] = '<p>Предыдущая независимая карточка</p>'
    monkeypatch.setattr(service, 'active_homepage', lambda _: SimpleNamespace(payload=legacy))
    result = client.get('/preview/homepage-release-candidate')
    assert result.status_code == 200
    assert 'Предыдущая независимая карточка' not in result.text
    assert 'Если хотите познакомиться с моим подходом поближе' in result.text
    assert result.text.count('id="reader-channel-homepage"') == 1


def test_release_defaults_preserve_edited_fields_and_legacy_schema(client):
    from app import homepage_content_service as service

    slots, digest = service.definitions()
    assert digest == "b65bffd35026ebe3547f7548065fe99d7b800611c5fd2b0d33d354342028c539"
    current = service.compile_homepage(source(client)["markdown"])
    old = {slot["key"]: slot for slot in slots if "previousDefault" in slot}
    for key, slot in old.items():
        value = slot["previousDefault"]
        if key == "hero-outro.a-05":
            value = "Мой собственный призыв"
        legacy = dict(slot)
        if "previousComponents" in slot:
            legacy["inlineComponents"] = slot["previousComponents"]
        current["fragments"][key] = service.compile_inline(value, legacy)
        current["markdown"] = service.SOURCE_SLOT.sub(
            lambda match: match[0].replace(match[2], value, 1) if match[1] == key else match[0],
            current["markdown"],
        )
    markdown, fragments = service.release_defaults(slots, current)
    assert fragments["experience-proof.li-02"] == "Разобрал 800 дневников питания!"
    assert "Разобрал 800 дневников питания!" in markdown
    assert fragments["hero-outro.a-05"] == "Мой собственный призыв"
    assert "Мой собственный призыв" in markdown
    assert "100% возврат в первые 3 дня" in fragments["hero-outro.p-03"]
    assert "профильных организаций в сфере питания" in fragments["method-proof.li-06"]
    assert service.compile_homepage(markdown)["fragments"] == fragments
