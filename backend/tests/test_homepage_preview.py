import hashlib
import xml.etree.ElementTree as ET
import json
import os
import re
import pytest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@127.0.0.1:5432/test",
)

from fastapi.testclient import TestClient  # noqa: E402

from app.intensive_public_cta import INTENSIVE_PUBLIC_CTA  # noqa: E402
from app.main import app  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402


client = TestClient(app)


@pytest.fixture(autouse=True)
def homepage_content_database():
    engine = create_engine("sqlite+pysqlite:///:memory:",
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    def database():
        with Session(engine) as db:
            yield db

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = database
    yield
    if previous is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = previous
    engine.dispose()


class RobotsMetaParser(HTMLParser):
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__()
        self.content: str | None = None
        self.image_sources: set[str] = set()
        self.block_image_source_order: dict[str, list[str]] = {}
        self.image_source_order: list[str] = []
        self.iframe_sources: set[str] = set()
        self.ids: list[str] = []
        self.main_count = 0
        self.block_order: list[str] = []
        self.block_fields: dict[str, set[str]] = {}
        self.block_field_counts: dict[str, dict[str, int]] = {}
        self.block_field_text: dict[str, dict[str, str]] = {}
        self.block_widths: dict[str, str | None] = {}
        self._block_stack: list[str | None] = []
        self._field_stack: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        parent_block = self._block_stack[-1] if self._block_stack else None
        parent_field = self._field_stack[-1] if self._field_stack else None
        block_id = attributes.get("data-homepage-block") or parent_block
        declared_block = attributes.get("data-homepage-block")
        declared_field = attributes.get("data-homepage-field")
        field_id = declared_field or parent_field
        if declared_block:
            self.block_order.append(declared_block)
            self.block_fields.setdefault(declared_block, set())
            self.block_widths[declared_block] = attributes.get("data-block-width")
        if block_id and declared_field:
            self.block_fields.setdefault(block_id, set()).add(field_id)
            counts = self.block_field_counts.setdefault(block_id, {})
            counts[field_id] = counts.get(field_id, 0) + 1
        if tag not in self.VOID_TAGS:
            self._block_stack.append(block_id)
            self._field_stack.append(field_id)
        if tag == "meta" and attributes.get("name") == "robots":
            self.content = attributes.get("content")
        if tag == "img" and attributes.get("src"):
            self.image_sources.add(attributes["src"])
            if block_id:
                self.block_image_source_order.setdefault(block_id, []).append(
                    attributes["src"]
                )
            self.image_source_order.append(attributes["src"])
        if tag == "iframe" and attributes.get("src"):
            self.iframe_sources.add(attributes["src"])
        if attributes.get("id"):
            self.ids.append(attributes["id"])
        if tag == "main":
            self.main_count += 1

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = dict(attrs)
        block_id = attributes.get("data-homepage-block") or (
            self._block_stack[-1] if self._block_stack else None
        )
        field_id = attributes.get("data-homepage-field")
        if attributes.get("data-homepage-block"):
            self.block_order.append(attributes["data-homepage-block"])
            self.block_fields.setdefault(attributes["data-homepage-block"], set())
            self.block_widths[attributes["data-homepage-block"]] = attributes.get(
                "data-block-width"
            )
        if block_id and field_id:
            self.block_fields.setdefault(block_id, set()).add(field_id)

    def handle_endtag(self, tag: str) -> None:
        if tag not in self.VOID_TAGS and self._block_stack:
            self._block_stack.pop()
            self._field_stack.pop()

    def handle_data(self, data: str) -> None:
        block_id = self._block_stack[-1] if self._block_stack else None
        field_id = self._field_stack[-1] if self._field_stack else None
        if block_id and field_id:
            fields = self.block_field_text.setdefault(block_id, {})
            fields[field_id] = fields.get(field_id, "") + data


class LiveHomepageParser(HTMLParser):
    VOID_TAGS = RobotsMetaParser.VOID_TAGS

    def __init__(self) -> None:
        super().__init__()
        self.template_depth = 0
        self.live_voice_widgets = 0
        self.live_slider_viewports = 0
        self.live_featured_items = 0
        self.live_anya_iframes = 0
        self.anya_iframe_in_player_mask = False
        self._stack: list[tuple[str, set[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "template":
            self.template_depth += 1
            return
        if self.template_depth:
            return
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if "data-voice-widget" in attributes:
            self.live_voice_widgets += 1
        if "data-anya-slider" in attributes:
            self.live_slider_viewports += 1
        if "reviews-featured__item" in classes:
            self.live_featured_items += 1
        if tag == "iframe" and attributes.get("data-media-context") == "anya-review":
            self.live_anya_iframes += 1
            ancestor_classes = [item_classes for _, item_classes in self._stack]
            self.anya_iframe_in_player_mask = any(
                "site-player" in item_classes for item_classes in ancestor_classes
            ) and any(
                "site-player__mask" in item_classes
                for item_classes in ancestor_classes
            )
        if tag not in self.VOID_TAGS:
            self._stack.append((tag, classes))

    def handle_endtag(self, tag: str) -> None:
        if tag == "template":
            self.template_depth -= 1
            return
        if self.template_depth or tag in self.VOID_TAGS:
            return
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                break


def test_homepage_recognition_preview_is_public_and_noindex() -> None:
    response = client.get("/preview/homepage-recognition")
    source_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "static"
        / "homepage-preview"
        / "mobile.html"
    )
    source = source_path.read_text(encoding="utf-8")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    parser = RobotsMetaParser()
    parser.feed(response.text)
    assert parser.content is not None
    assert {value.strip() for value in parser.content.split(",")} == {
        "noindex",
        "nofollow",
    }
    assert "/preview/homepage-mobile/crying-character.png" in parser.image_sources
    assert parser.main_count == 1
    assert parser.iframe_sources == set()
    assert parser.image_sources == {
        "/preview/homepage-mobile/crying-character.png"
    }
    assert "data-public-faq" not in response.text
    assert 'id="site-footer"' not in response.text
    assert 'data-price-code=' not in response.text
    assert "data-recognition" in response.text
    assert 'data-library-block="recognition"' in response.text
    assert 'data-library-status="accepted"' in response.text
    assert "data-recognition-followup" in response.text
    assert "--recognition-media-gap:clamp(40px,6vw,56px)" in response.text
    assert "new URLSearchParams(location.search).get('cloud-shadow') === 'hard'" in response.text
    assert 'html[data-cloud-shadow="hard"] .pain:not(.pain--final)' in response.text
    assert "box-shadow:0 2px 6px rgba(22,89,124,.31)" in response.text
    assert "height:calc(var(--scene-height) + var(--animation-distance))" in response.text
    assert "Math.max(maxPainHeight+18,((laneHeight+maxPainHeight)/2)+8)" in response.text
    assert "(viewportHeight/2)-(field.offsetTop+(field.offsetHeight/2))" in response.text
    assert ".pain:not(.pain--final){width:1px;height:1px" in response.text
    assert "Значит, пора менять подход!" in response.text
    assert "Вместо случайных попыток — понятный порядок действий" in response.text
    assert response.text.count('class="method-check method-check--selected method-check--soft"') == 6
    assert "fetch('/api/public-site/content/approach'" not in response.text
    for fragment_name in (
        "recognition",
        "recognition-script",
    ):
        start_marker = f"<!-- library:{fragment_name}:start -->"
        end_marker = f"<!-- library:{fragment_name}:end -->"
        canonical_fragment = source.split(start_marker, 1)[1].split(end_marker, 1)[0]
        assert canonical_fragment.strip() in response.text
    assert not source_path.with_name("recognition.html").exists()


def test_homepage_embed_assigns_media_loading_before_mount() -> None:
    loader = client.get("/homepage.js").text
    homepage = client.get("/preview/homepage-mobile").text

    assert "element.tagName === 'IMG'" in loader
    assert "element.setAttribute('loading', 'lazy')" in loader
    assert "element.setAttribute('decoding', 'async')" in loader
    assert "element.tagName === 'IFRAME'" in loader
    assert 'loading="eager" data-media-player data-media-context="homepage-vsl"' in homepage


def test_homepage_recognition_preview_image_is_public_and_noindex() -> None:
    response = client.get("/preview/homepage-recognition/crying-character.png")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"IHDR" in response.content[:32]
    assert b"IEND" in response.content[-32:]


def test_homepage_mobile_preview_contains_only_one_page_shell_and_accepted_blocks() -> None:
    response = client.get("/preview/homepage-mobile")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"

    parser = RobotsMetaParser()
    parser.feed(response.text)
    live_parser = LiveHomepageParser()
    live_parser.feed(response.text)
    assert live_parser.template_depth == 0
    assert live_parser.live_voice_widgets == 0
    assert live_parser.live_slider_viewports == 0
    assert live_parser.live_featured_items == 5
    assert live_parser.live_anya_iframes == 1
    assert live_parser.anya_iframe_in_player_mask
    assert parser.content is not None
    assert {value.strip() for value in parser.content.split(",")} == {
        "noindex",
        "nofollow",
    }
    assert parser.main_count == 1
    assert len(parser.ids) == len(set(parser.ids))
    assert parser.iframe_sources == {
        "/preview/homepage-mobile/vsl-player.html?v=9"
    }
    assert (
        'data-media-src="/preview/homepage-mobile/vsl-player.html?'
        'v=9&context=anya-review"'
        in response.text
    )
    assert ".anya-slide--video{width:min(80vw,var(--anya-video-width,275px));aspect-ratio:1080/1914" in response.text
    assert "const anyaVideoAspect = 1080 / 1914;" in response.text
    assert "slider.style.setProperty('--anya-video-width', `${height * anyaVideoAspect}px`);" in response.text
    assert "/preview/homepage-mobile/media-coordinator.js?v=2" in response.text
    assert "const preloadDistance = Math.max(window.innerHeight, 640);" in response.text
    assert "frame.src = frame.dataset.mediaSrc;" in response.text
    assert "observer.observe(block);" in response.text
    assert "rootMargin: `0px 0px ${preloadDistance}px 0px`" in response.text
    assert {
        "/preview/homepage-mobile/crying-character.png",
        "/preview/homepage-mobile/final-cta-cat-clock.webp?v=2",
        "/preview/homepage-mobile/weight-loss-after-masterclass.svg",
        "/preview/homepage-mobile/weight-loss-before-masterclass.svg",
        "/preview/homepage-mobile/masterclass-inside-01.webp",
        "/preview/homepage-mobile/masterclass-inside-02.webp",
        "/preview/homepage-mobile/masterclass-inside-03.webp",
        "/preview/homepage-mobile/masterclass-inside-04.webp",
    }.issubset(parser.image_sources)
    for marker in (
        "Мастер-класс · 21 день",
        "Чтобы похудеть, нужно",
        "Выберите тариф",
        "Что случилось с Аней?",
        "Частые вопросы",
        "Вы долистали сайт до конца…",
        "Больше отзывов",
        "Всего через три недели у вас может быть повод написать что-то подобное",
        "Сайт использует cookie. Продолжая, вы принимаете",
        "Написать в ЛС в Telegram",
        "Написать в ЛС в MAX",
        "Telegram-канал",
        "Канал в MAX",
    ):
        assert marker in response.text
    assert "Сомневаетесь? А вы сравните..." not in response.text
    assert (
        ".meme-card{position:relative;align-self:center;width:min(calc(100% + "
        "var(--final-inline) + var(--final-inline) - 28px),680px)"
        in response.text
    )
    assert "margin:38px auto 0;padding:0 10px;border:3px" in response.text
    assert ".meme-card img{display:block;width:100%;height:auto;margin:0 auto}" in response.text
    assert "aspect-ratio:800/776" not in response.text
    assert INTENSIVE_PUBLIC_CTA["destination"] in response.text
    assert INTENSIVE_PUBLIC_CTA["destination"] == "https://похудение-это-есть.рф/intensive"
    assert "Открыть бесплатный интенсив" in response.text
    assert "{{INTENSIVE_PUBLIC_CTA_" not in response.text
    assert '<body data-page-theme="blue-mist">' in response.text
    assert "page-theme-toolbar" not in response.text
    assert 'id="site-footer" data-edabalans-site-footer="public"' in response.text
    assert '[data-edabalans-site-footer]{position:relative;z-index:1;background:transparent;color:#17212b}' in response.text
    assert 'data-pricing-endpoint="/api/pricing/site/preview"' in response.text
    assert 'data-checkout-endpoint="/api/payments/robokassa/checkout"' in response.text
    assert 'class="edb-checkout-modal" hidden' in response.text
    assert "submitPaymentForm(result.payment_form)" in response.text
    assert "previewPricingCatalog" not in response.text
    assert "const productData" not in response.text
    assert "fetch('/api/public-site/content/faq'" in response.text
    assert "fetch('/api/public-site/content/approach'" not in response.text
    assert (
        ".reviews-after-cat{width:min(var(--content-frame),"
        "calc(100% - var(--page-gutter) - var(--page-gutter)))"
        in response.text
    )
    assert (
        ".anya-story__header{width:min(var(--content-frame),"
        "calc(100% - var(--page-gutter) - var(--page-gutter)))"
        in response.text
    )
    assert (
        ".anya-story__slider{position:relative;width:min(calc(100% - "
        "max(var(--page-gutter),calc((100% - var(--content-frame))/2))),"
        "var(--content-standard-max))"
        in response.text
    )
    assert (
        ".anya-story__after{width:min(var(--content-frame),"
        "calc(100% - var(--page-gutter) - var(--page-gutter)))"
        in response.text
    )
    assert (
        "#edb-pricing-neurozeh-v1 .edb-pricing-intro {\n"
        "      width: min(100%, 430px);"
        in response.text
    )
    assert (
        "#edb-pricing-neurozeh-v1 .edb-pricing-intro {\n"
        "        width: 100%;\n        max-width: none;"
        in response.text
    )
    assert (
        "width: min(100%, calc(var(--content-standard-max) + 64px));"
        in response.text
    )
    assert "grid-column: 1;\n        grid-row: 2;" in response.text
    assert (
        "width: min(100%, calc(var(--content-wide) + 64px));"
        in response.text
    )
    assert "grid-column: auto;\n        grid-row: auto;" in response.text
    assert (
        ".pain:not(.pain--final){background:rgba(255,255,255,1);"
        "color:rgb(31,34,38);font-weight:700}"
        in response.text
    )
    assert "box-shadow:0 2px 6px rgba(22,89,124,.31)" in response.text
    assert (
        'data-homepage-block="recognition-scene" data-block-width="content"'
        in response.text
    )
    assert "data-recognition-followup" in response.text
    assert "--recognition-media-gap:clamp(40px,6vw,56px)" in response.text
    assert (
        "height:calc(var(--scene-height) + var(--animation-distance))"
        in response.text
    )
    assert (
        "Math.max(maxPainHeight+18,((laneHeight+maxPainHeight)/2)+8)"
        in response.text
    )
    assert (
        "(viewportHeight/2)-(field.offsetTop+(field.offsetHeight/2))"
        in response.text
    )
    assert ".pain:not(.pain--final){width:1px;height:1px" in response.text
    assert "transform:translate3d(-50%,0,0)!important" in response.text
    assert 'data-anya-slider' in response.text
    assert '<template data-temporarily-disabled="anya-slider">' in response.text
    assert response.text.count('data-media-src="/preview/homepage-mobile/vsl-player.html?v=9&context=anya-review"') == 1
    assert 'data-disabled-media-src="/preview/homepage-mobile/vsl-player.html?v=9&context=anya-review"' in response.text
    assert '<div class="anya-story__player-shell">' in response.text
    assert ".anya-story__player-shell{padding:0 var(--page-gutter)}" in response.text
    assert '<div class="anya-story__player-frame">' in response.text
    assert ".anya-story__player-frame{width:min(var(--content-video-frame),calc(100% - 24px));margin:25px auto 0}" in response.text
    assert "@media (max-width:600px){.anya-story__player-frame{width:var(--content-frame);max-width:100%}}" in response.text
    assert ".site-player--anya{width:75.2351097%;margin:0 auto}" in response.text
    assert ".site-player--anya .site-player__mask{aspect-ratio:1080/1914}" in response.text
    assert response.text.count(".site-player--anya{") == 1
    anya_width_share = 75.2351097 / 100
    assert abs((anya_width_share / (1080 / 1914)) - (4 / 3)) < 1e-9
    assert '<div class="site-player site-player--anya" data-homepage-block="anya-slider" data-homepage-field="media" data-block-width="video-portrait">' in response.text
    anya_slider_template = response.text.split(
        '<template data-temporarily-disabled="anya-slider">', 1
    )[1].split("</template>", 1)[0]
    anya_live_markup = response.text.replace(anya_slider_template, "")
    slider_viewport_marker = (
        '<div class="anya-story__viewport" data-anya-slider'
    )
    assert slider_viewport_marker in anya_slider_template
    assert slider_viewport_marker not in anya_live_markup
    assert 'data-disabled-media-src=' in anya_slider_template
    assert 'data-media-src="/preview/homepage-mobile/vsl-player.html?v=9&context=anya-review"' in anya_live_markup
    assert 'data-anya-counter' not in response.text
    assert 'data-anya-prev' in response.text
    assert 'data-anya-next' in response.text
    assert response.text.count('class="anya-slide anya-slide--placeholder"') == 4
    assert "Фото до — заменить исходным материалом" not in response.text
    assert "Фото после — заменить исходным материалом" not in response.text
    assert "Здесь будет переписка, тарелка или соревнование" not in response.text
    assert "Финальный текст появится после редакторской сборки реальных материалов." not in response.text
    assert 'class="anya-story__controls"' not in response.text
    assert "Видео Ани — временная медиазаглушка" not in response.text
    assert "Временное видео для проверки механики" not in response.text
    assert "document.body.dataset.anyaHint" not in response.text
    assert "document.body.dataset.anyaControls" not in response.text
    assert "document.body.dataset.playerFrame" not in response.text
    expected_flow = [
        "inside-gallery",
        "experience-proof",
        "free-intensive",
        "reviews-featured-heading",
        "reviews-voice-1",
        "reviews-voice-2",
        "reviews-featured",
        "method-proof",
        "pricing-heading",
        "pricing-cards",
        "pricing-trust",
        "pricing-program",
        "anya-heading",
        "anya-intro",
        "anya-slider",
        "anya-outro",
        "anya-cta",
        "author",
    ]
    assert [block for block in parser.block_order if block in expected_flow] == expected_flow
    assert response.text.count('data-voice-widget data-state="paused"') == 2
    voice_template = response.text.split(
        '<template data-temporarily-disabled="reviews-voice">', 1
    )[1].split("</template>", 1)[0]
    assert voice_template.count('data-voice-widget data-state="paused"') == 2
    assert 'data-voice-widget data-state="paused"' not in response.text.replace(
        voice_template, ""
    )
    assert 'data-method-overlay="education"' in response.text
    assert 'data-method-overlay="sources"' in response.text
    assert 'href="#pricing">Начать прямо сейчас</a>' in response.text
    assert parser.block_order.index("reviews-after-cat") < parser.block_order.index(
        "reviews-wall"
    ) < parser.block_order.index("footer") < parser.block_order.index("cookie-notice")
    assert 'data-cookie-notice' in response.text
    assert 'data-cookie-dismiss' in response.text
    assert 'class="desktop-contact__trigger"' in response.text
    assert (
        'aria-expanded="false" aria-haspopup="true" '
        'aria-controls="desktop-contact-panel"'
        in response.text
    )
    assert 'href="https://t.me/FitnessSergey"' in response.text
    assert 'href="https://t.me/Fitness_Talks"' in response.text
    assert response.text.count('href="https://max.ru/id230409966750_biz"') == 2
    assert "@media (min-width: 900px) and (max-width: 1179px)" in response.text
    assert 'class="mobile-contact__trigger"' in response.text
    assert 'aria-controls="mobile-contact-panel"' in response.text
    assert "contactTrigger.addEventListener('click'" in response.text
    assert "if (!contact.contains(event.target)) setOpen(false);" in response.text
    assert "if (event.key !== 'Escape' || panel.hidden) return;" in response.text
    assert '>Приемлемо</button>' in response.text
    assert '>политику обработки персональных данных</a>.' in response.text
    assert (
        ".cookie-notice__copy a { color: inherit; font-weight: inherit; "
        "text-decoration: underline;"
        in response.text
    )
    assert "padding: var(--space-related) 0 0;" in response.text
    overlay_rule = response.text.split(
        "#edb-pricing-neurozeh-v1 .edb-product-overlay {", 1
    )[1].split("}", 1)[0]
    overlay_lock_rule = response.text.split(
        "html.edb-product-overlay--locked body {", 1
    )[1].split("}", 1)[0]
    overlay_layer_rule = response.text.split(
        ".chain-block--pricing.has-open-overlay {", 1
    )[1].split("}", 1)[0]
    overlay_back_rule = response.text.split(
        "#edb-pricing-neurozeh-v1 .edb-product-overlay-back {", 1
    )[1].split("}", 1)[0]
    overlay_cta_rule = response.text.split(
        "#edb-pricing-neurozeh-v1 .edb-product-overlay-cta {", 1
    )[1].split("}", 1)[0]
    assert "overflow-y: auto;" in overlay_rule
    assert "overscroll-behavior: contain;" in overlay_rule
    assert (
        "html.edb-product-overlay--locked,\n"
        "    html.edb-product-overlay--locked body {"
        in response.text
    )
    assert "overflow: hidden;" in overlay_lock_rule
    assert "z-index: 1200;" in overlay_layer_rule
    assert "background: #26afff;" in overlay_back_rule
    assert "background: var(--site-orange);" in overlay_cta_rule
    assert "document.documentElement.classList.add('edb-product-overlay--locked');" in response.text
    assert "document.documentElement.classList.remove('edb-product-overlay--locked');" in response.text
    assert "pricingSection.classList.add('has-open-overlay');" in response.text
    assert "pricingSection.classList.remove('has-open-overlay');" in response.text
    assert "button.addEventListener('click', () => openProduct(button.dataset.product));" in response.text
    assert "root.querySelector('.edb-product-overlay-back').addEventListener('click', closeOverlay);" in response.text
    assert "pricingStack.append(basicPlan, consultPlan);" in response.text
    assert ".edb-pricing-plan:last-child" not in response.text
    assert "width:min(calc(100% + 5px),805px)" in response.text
    assert "gap:calc(clamp(10px,3vw,18px) + 5px)" in response.text
    assert "scrollbar-color: #7ed2ff #eefaff;" in response.text
    assert "scroll-behavior: smooth;" in response.text
    assert "html { scroll-behavior: auto; }" in response.text
    assert "html::-webkit-scrollbar-thumb" in response.text
    assert "min-height: 64px;" in response.text
    assert "display: inline-flex; height: 40px; align-items: center; justify-content: center;" in response.text
    assert ".desktop-wordmark { padding-left: 12px;" in response.text
    assert ".site-title { margin-top: 42px; }" in response.text
    assert '<script src="/cookie-notice.js" defer></script>' in response.text
    assert "dismiss.addEventListener('click'" not in response.text
    assert "background: var(--site-blue);" in response.text
    assert "background: rgba(255,255,255,.83);" in response.text
    assert "box-shadow: 0 4px 8px -4px rgba(17,142,216,.55);" in response.text
    assert (
        "box-shadow: 0 6px 12px -6px rgba(22,104,157,.42), "
        "0 2px 5px rgba(22,104,157,.1);"
        in response.text
    )
    assert (
        "width: min(560px,calc(100% - var(--page-gutter) - "
        "var(--page-gutter)));"
        in response.text
    )
    assert "background: linear-gradient(135deg,#49c5ff" not in response.text
    assert parser.block_image_source_order["reviews-featured"] == [
        "https://optim.tildacdn.com/tild3462-3461-4633-b639-613964313736/-/format/webp/Frame_492445363_1.jpg.webp",
        "https://optim.tildacdn.com/tild6336-3032-4033-b434-613563326139/-/format/webp/Frame_492445372_1.jpg.webp",
        "https://optim.tildacdn.com/tild6238-3062-4138-b234-336662303539/-/contain/758x1058/center/center/-/format/webp/Frame_492445364_2.jpg.webp",
        "https://optim.tildacdn.com/tild6634-6636-4463-b361-663039303138/-/format/webp/__29_1.jpg.webp",
        "/preview/homepage-mobile/anya-before-after.webp?v=1",
    ]
    expected_wall_review_sources = [
        "https://optim.tildacdn.com/tild3133-3832-4464-b037-623236633763/-/resize/600x600/-/format/webp/__1.jpg.webp",
        "https://optim.tildacdn.com/tild3438-6233-4630-a533-336566346264/-/resize/600x600/-/format/webp/__2.jpg.webp",
        "https://optim.tildacdn.com/tild3537-6466-4733-a337-623831303937/-/resize/600x600/-/format/webp/__3.jpg.webp",
        "https://optim.tildacdn.com/tild3763-3332-4166-b234-326266323263/-/resize/600x600/-/format/webp/__4.jpg.webp",
        "https://optim.tildacdn.com/tild3562-3438-4937-a663-386133663562/-/resize/600x600/-/format/webp/__6.jpg.webp",
        "https://optim.tildacdn.com/tild3038-3638-4630-b132-616433356430/-/resize/600x600/-/format/webp/__7.jpg.webp",
        "https://optim.tildacdn.com/tild3635-3435-4565-b535-313163343663/-/resize/600x600/-/format/webp/__8.jpg.webp",
        "https://optim.tildacdn.com/tild6630-6530-4236-a638-343130303032/-/resize/600x600/-/format/webp/__28.jpg.webp",
        "https://optim.tildacdn.com/tild3363-3531-4861-b430-383064316239/-/resize/600x600/-/format/webp/__21.jpg.webp",
        "https://optim.tildacdn.com/tild6339-3131-4637-b335-623438313365/-/resize/600x600/-/format/webp/__22.jpg.webp",
        "https://optim.tildacdn.com/tild3566-3132-4161-b964-666430616538/-/resize/600x600/-/format/webp/__23.jpg.webp",
        "https://optim.tildacdn.com/tild6538-6330-4538-b766-343366643330/-/resize/600x600/-/format/webp/__24.jpg.webp",
        "https://optim.tildacdn.com/tild3734-3437-4164-b265-326365313164/-/resize/600x600/-/format/webp/__25.jpg.webp",
        "https://optim.tildacdn.com/tild3962-6238-4435-b935-326636626263/-/resize/600x600/-/format/webp/__26.jpg.webp",
        "https://optim.tildacdn.com/tild6635-3630-4165-a332-373434623264/-/resize/600x600/-/format/webp/__27.jpg.webp",
        "https://optim.tildacdn.com/tild3264-3637-4930-b066-613665343762/-/resize/600x600/-/format/webp/__1.jpg.webp",
        "https://optim.tildacdn.com/tild6661-3731-4966-a466-316131393864/-/resize/600x600/-/format/webp/__2.jpg.webp",
        "https://optim.tildacdn.com/tild3065-6139-4561-b334-643739396331/-/resize/600x600/-/format/webp/__3.jpg.webp",
        "https://optim.tildacdn.com/tild3861-3865-4437-b330-313263383230/-/resize/600x600/-/format/webp/__4.jpg.webp",
        "https://optim.tildacdn.com/tild3263-3566-4161-a438-313262653237/-/resize/600x600/-/format/webp/__5.jpg.webp",
        "https://optim.tildacdn.com/tild3933-6339-4537-b036-656633366263/-/resize/600x600/-/format/webp/__6.jpg.webp",
    ]
    wall_sources = parser.block_image_source_order["reviews-wall"]
    promo_sources = [
        "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/media/reviews/site-images-remaining-v1/53bf73845c9e30d56de3fabec906b8bdaf7066f4915b0849f2b986bbd74ed596.webp",
        "/preview/homepage-mobile/reviews-promo-can-dont-want.jpg?v=1",
        "/preview/homepage-mobile/reviews-promo-cant-do.jpg?v=1",
        "/preview/homepage-mobile/reviews-promo-hudet-budem.jpg?v=1",
        "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/media/reviews/site-images-remaining-v1/6c823768417a1e6ca57ce31ebdc4e0520f667235f5dfdf23367e15f11eb0fdb5.webp",
    ]
    assert [wall_sources[index] for index in (2, 7, 12, 17, 22)] == promo_sources
    assert [
        source for source in wall_sources if source.startswith("https://optim.tildacdn.com/")
    ] == expected_wall_review_sources
    assert response.text.count('class="reviews-featured__item"') == 5
    assert response.text.count('class="reviews-wall__item"') == 21
    assert response.text.count('class="reviews-wall__promo"') == 5
    wall_start = response.text.index('<section class="reviews-wall"')
    wall_end = response.text.index("</section>", wall_start)
    wall_markup = response.text[wall_start:wall_end]
    direct_child_tags = re.findall(r"^    <([a-z][\w-]*)\b", wall_markup, re.MULTILINE)
    assert direct_child_tags == [
        tag
        for review_index in range(1, 22)
        for tag in (
            ["button", "article"]
            if review_index in {2, 6, 10, 14, 18}
            else ["button"]
        )
    ]
    promo_cards = re.findall(
        r'<article class="reviews-wall__promo".*?</article>', wall_markup, re.DOTALL
    )
    expected_promos = [
        (promo_sources[0], "Давай не как в прошлый раз?"),
        (promo_sources[1], "Точно не хочешь?"),
        (promo_sources[2], "Давай помогу!"),
        (promo_sources[3], "Ну... да!"),
        (promo_sources[4], "ПОРА!!!"),
    ]
    assert len(promo_cards) == len(expected_promos)
    for promo_card, (image_source, copy) in zip(
        promo_cards, expected_promos, strict=True
    ):
        assert f'src="{image_source}"' in promo_card
        assert f'aria-label="Открыть карточку: {copy}"' in promo_card
        assert f">{copy}</p>" in promo_card
        assert 'href="#pricing">Начать прямо сейчас</a>' in promo_card
    assert "const seconds = 12.8" in response.text
    assert "URL.createObjectURL" in response.text
    assert "const playButton = widget.querySelector('[data-voice-play]')" in response.text
    assert "const uploadButton = widget.querySelector('[data-voice-upload]')" in response.text
    assert "const fileInput = widget.querySelector('[data-voice-file]')" in response.text
    assert "const seek = widget.querySelector('[data-voice-seek]')" in response.text
    assert "playButton.addEventListener('click', async () =>" in response.text
    assert "uploadButton.addEventListener('click', () => fileInput.click())" in response.text
    assert "fileInput.addEventListener('change', () =>" in response.text
    assert "seek.addEventListener('input', () =>" in response.text
    assert "audio.addEventListener('play', () =>" in response.text
    assert "audio.addEventListener('pause', () =>" in response.text
    assert "pointerStart" in response.text
    assert "event.key === 'ArrowRight'" in response.text
    assert "wall.dataset.layout = 'ordered-masonry'" in response.text
    assert "column = promoIndex % 2" in response.text
    assert 'data-review-promo hidden' in response.text
    assert (
        "wall: [...document.querySelector('[data-homepage-block=\"reviews-wall\"]')"
        ".children],"
        in response.text
    )
    assert "trigger.classList.contains('reviews-wall__promo')" in response.text
    assert "promoHost.replaceChildren(promo)" in response.text
    assert "promoHost.addEventListener('click', (event) =>" in response.text
    assert "const target = document.querySelector(button.hash)" in response.text
    assert "history.pushState(null, '', button.hash)" in response.text
    assert "location.href = button.href" in response.text
    assert "const continueAfterWall" in response.text
    assert re.search(
        r"const step = \(direction\) => \{.*?"
        r"if \(targetIndex < triggers\.length\) \{\s*showSlide\(targetIndex\);.*?"
        r"if \(activeGroup === 'featured'\) \{\s*continueBelow\(\);.*?"
        r"continueAfterWall\(\);\s*\};",
        response.text,
        re.DOTALL,
    )
    assert "review-lightbox__cta" not in response.text
    assert "data-review-cta" not in response.text
    assert "const showCta" not in response.text
    assert "document.body.dataset.pricingTimer" not in response.text
    assert "document.body.dataset.pricingFill" not in response.text
    assert "document.body.dataset.supportTone" in response.text
    assert 'class="edb-pricing-timer"' not in response.text
    overlay_bar_rule = response.text.split(
        "#edb-pricing-neurozeh-v1 .edb-product-overlay-bar {", 1
    )[1].split("}", 1)[0]
    assert "position: fixed;" in overlay_bar_rule
    assert "bottom: 0;" in overlay_bar_rule
    assert "env(safe-area-inset-bottom)" in overlay_bar_rule


def test_homepage_release_candidate_matches_canonical_block_map() -> None:
    response = client.get("/preview/homepage-release-candidate")

    assert response.status_code == 200
    parser = RobotsMetaParser()
    parser.feed(response.text)
    block_map_path = Path(__file__).parents[2] / "content/public-site/homepage/block-map.json"
    block_map = json.loads(block_map_path.read_text(encoding="utf-8"))
    project_root = Path(__file__).parents[2]
    runtime_source = "backend/app/static/homepage-preview/release-candidate.html"

    assert block_map["runtimeSource"] == runtime_source
    assert block_map["acceptedSnapshot"] == (
        "backend/app/static/homepage-preview/versions/v2026-09-22-3.html"
    )
    assert parser.block_order == [block["id"] for block in block_map["blocks"]]
    for block in block_map["blocks"]:
        assert parser.block_fields[block["id"]] == set(block["fields"])
        assert parser.block_field_counts.get(block["id"], {}) == {
            field: 1 for field in block["fields"]
        }
        assert parser.block_widths[block["id"]] == block["width"]
        assert block["selector"] == f'[data-homepage-block="{block["id"]}"]'
    assert [block["order"] for block in block_map["blocks"]] == list(
        range(10, 10 * (len(block_map["blocks"]) + 1), 10)
    )
    runtime_owned_blocks = {
        "hero-label", "hero-title", "hero-intro", "hero-outro",
        "recognition-intro", "recognition-explanation", "approach", "inside",
        "experience-proof", "reviews-featured-heading", "reviews-voice-1",
        "reviews-voice-2", "reviews-featured", "method-proof", "reviews-voice-3",
        "pricing-heading", "pricing-trust", "approach-article-link", "anya-heading",
        "anya-intro", "anya-slider", "anya-outro", "anya-cta", "result", "faq",
        "final-cta", "reviews-after-cat", "reviews-voice-more", "reviews-wall",
        "reviews-wall-cta", "free-intensive", "cookie-notice",
    }
    for block in block_map["blocks"]:
        sources = block["source"] if isinstance(block["source"], list) else [block["source"]]
        if block["id"] in runtime_owned_blocks:
            assert runtime_source in sources
        for source in sources:
            if source.startswith(("backend/", "content/")) and "*" not in source:
                assert (project_root / source).exists(), source
    assert "backend/app/static/homepage-preview/mobile.html" not in {
        source
        for block in block_map["blocks"]
        for source in (
            block["source"] if isinstance(block["source"], list) else [block["source"]]
        )
    }


def test_current_homepage_product_details_open_in_closable_popup() -> None:
    response = client.get("/preview/homepage-release-candidate")

    assert response.status_code == 200
    assert 'class="edb-product-overlay-dialog" role="dialog" aria-modal="true"' in response.text
    assert 'class="edb-product-overlay-close" type="button" aria-label="Закрыть описание"' in response.text
    assert 'class="edb-product-overlay-shade" type="button"' in response.text
    assert "max-height: calc(100dvh - 32px);" in response.text
    assert "overscroll-behavior: contain;" in response.text
    assert "overlayClose.addEventListener('click', closeOverlay);" in response.text
    assert "root.querySelector('.edb-product-overlay-shade').addEventListener('click', closeOverlay);" in response.text
    assert "if (event.key === 'Escape') { event.preventDefault(); closeOverlay(); }" in response.text
    assert "overlayTrigger.focus();" in response.text


def test_homepage_uses_one_shared_vertical_rhythm_without_stacked_section_gaps() -> None:
    response = client.get("/preview/homepage-mobile")

    assert response.status_code == 200
    for token in (
        "--space-element: clamp(14px, 1.8vw, 18px)",
        "--space-related: clamp(26px, 3vw, 34px)",
        "--space-block: clamp(40px, 4.5vw, 52px)",
        "--space-section: clamp(56px, 6vw, 72px)",
        "--space-major: clamp(68px, 7.5vw, 88px)",
    ):
        assert token in response.text

    assert ".inside-gallery{width:var(--content-frame);max-width:100%;margin:0 auto;padding:8px 0 0}" in response.text
    assert ".method-proof{padding-top:var(--space-section);padding-bottom:0}" in response.text
    assert ".reviews-voice{width:100%;margin:0 auto;padding:var(--space-block) 0 0}" in response.text
    assert ".free-intensive{padding-top:var(--space-section);padding-bottom:0}" in response.text
    assert ".author-section{padding-top:var(--space-section);padding-bottom:0}" in response.text
    assert ".faq-section{min-height:0;padding:var(--space-section) var(--page-gutter) 0}" in response.text
    assert ".chain-block--recognition{--recognition-scene-top:clamp(24px,4vw,52px);padding-top:calc(var(--space-section) - var(--recognition-scene-top))}" in response.text
    assert ".argument{padding:var(--recognition-scene-top) 0 0;background:#fff}" in response.text
    assert "padding:8px 0 clamp(68px,10vw,104px)" not in response.text
    assert "min-height:100vh;padding:64px var(--page-gutter) 88px" not in response.text


def test_homepage_method_overlays_and_post_anya_cta_keep_their_public_contract() -> None:
    response = client.get("/preview/homepage-mobile")

    assert response.status_code == 200
    for marker in (
        "Я не являюсь медицинским специалистом и не прикидываюсь им!",
        "Я — тренер по питанию.",
        "USDA, CDC, Health Canada, Роспотребнадзора и Минздрава",
        "Моё образование",
        "Фитнес-нутрициолог",
        "Диплом № 342419695163",
        "Сертификат № 10900",
    ):
        assert marker in response.text
    assert response.text.count('class="voice-widget"') == 2
    assert "const widgets = [...document.querySelectorAll('[data-voice-widget]')];" in response.text
    assert "widgets.forEach((widget) =>" in response.text
    assert "document.documentElement.classList.add('method-overlay--locked');" in response.text
    assert "document.documentElement.classList.remove('method-overlay--locked');" in response.text
    assert "if (event.key !== 'Tab') return;" in response.text
    assert "[tabindex]:not([tabindex=\"-1\"])" in response.text
    assert "document.querySelectorAll('[data-voice-audio]').forEach((otherAudio) =>" in response.text
    assert "if (otherAudio !== audio && !otherAudio.paused) otherAudio.pause();" in response.text
    assert re.search(
        r'<a class="[^"]*anya-story__cta[^"]*" '
        r'data-homepage-block="anya-cta"[^>]*href="#pricing">'
        r'Начать прямо сейчас</a>',
        response.text,
    )


def test_release_candidate_has_navigable_education_originals_gallery() -> None:
    response = client.get("/preview/homepage-release-candidate")

    assert response.status_code == 200
    for marker in (
        "Открыть оригиналы документов",
        'data-method-overlay="education-originals"',
        "data-education-gallery-next",
        "data-education-gallery-zoom",
        "/public-site-assets/education-certificate-10900.webp",
        "/public-site-assets/education-diploma-1092.webp",
        "/public-site-assets/education-diploma-supplement.jpg",
    ):
        assert marker in response.text
    assert 'class="method-gallery__page" src=' not in response.text
    for interaction in (
        "const loadPage = (page)",
        "data-education-gallery-prev]').addEventListener('click'",
        "data-education-gallery-next]').addEventListener('click'",
        "zoom.addEventListener('click', toggleZoom)",
    ):
        assert interaction in response.text


def test_release_candidate_gives_a_hero_route_to_pricing_and_opens_mobile_outline() -> None:
    response = client.get("/preview/homepage-release-candidate")

    assert response.status_code == 200
    assert 'class="hero-pricing-cta pinned-action" href="#pricing" inert><span class="cta-arrow" aria-hidden="true">→</span><span>Начать прямо сейчас</span><span class="cta-hand" aria-hidden="true"><svg' in response.text
    assert 'id="homepage-guarantee" class="hero-guarantee"' in response.text
    assert 'class="hero-pricing-cta" href="#pricing" data-analytics-cta="pricing_hero"><span class="cta-arrow" aria-hidden="true">→</span><span>Начать прямо сейчас</span></a>' in response.text
    assert '<a href="#approach-title">или читайте подробнее о моём подходе ниже</a>' in response.text
    assert "<strong>100% возврат в первые 3 дня</strong>" in response.text
    assert "<strong>Старт сразу после оплаты</strong>" not in response.text.split('class="hero-guarantee"', 1)[1].split("<template>", 1)[0]
    assert 'class="chain-block chain-block--pricing" id="pricing"' in response.text
    assert 'utm_content=homepage_approach' in response.text
    assert '<h1 id="faq-title" data-analytics-section="faq">Важные вопросы</h1>' in response.text
    assert "Полную программу по дням читайте после описания тарифов" in response.text
    assert 'class="site-menu-outline-title">Содержание</h2>' in response.text
    assert 'src="/public-site-assets/site-menu.js?v=20261018"' in response.text


def test_release_candidate_copy_uses_the_full_content_frame() -> None:
    html = client.get("/preview/homepage-release-candidate").text

    assert "--content-reading: var(--content-frame);" in html
    assert ".contact-copy{width:100%;" in html
    assert ".anya-story__header p{margin:" in html
    assert ".contact-copy{max-width:640px;" not in html
    assert ".anya-story__header p{max-width:580px;" not in html
    assert ".action-group{width:100%;" in html


def test_release_candidate_meme_trims_transparent_vertical_padding_without_changing_asset() -> None:
    html = client.get("/preview/homepage-release-candidate").text

    assert ".author-section__meme{display:block;overflow:hidden;width:min(100%,760px);aspect-ratio:1434/877;" in html
    assert ".author-section__meme img{display:block;width:100%;height:100%;object-fit:cover;object-position:center 36%}" in html
    assert 'src="/media/reviews/site-images-v1/d10548e57849d90ce96bfbf5cd491839bd93a573e6858969615afa7b262d6686.webp"' in html


def test_homepage_versions_preserve_snapshots_and_separate_current_runtime_and_next_draft() -> None:
    expected_previous_sha256 = "5c53b02ae2e7d5dbacbbd6a6da4fbbfdbe6116de8745cda75964d2cb30950169"
    expected_version_2_sha256 = "135162a19ba1ae1d19fa39f11dbc8304fe8c25e5ea2968856142d8843db01c76"
    expected_baseline_sha256 = "71932b268a233dd1a65d7eb6bb5a2f90e79336de386434aee459abaf6e1b91f7"
    root = Path(__file__).resolve().parents[2]
    preview_dir = root / "backend" / "app" / "static" / "homepage-preview"
    versions_dir = preview_dir / "versions"
    manifest = json.loads((versions_dir / "manifest.json").read_text(encoding="utf-8"))
    previous = next(item for item in manifest["versions"] if item["id"] == "v2026-09-22")
    version_2 = next(item for item in manifest["versions"] if item["id"] == "v2026-09-22-2")
    baseline = next(item for item in manifest["versions"] if item["id"] == "v2026-09-22-3")
    draft = next(item for item in manifest["versions"] if item["id"] == "next")
    baseline_path = versions_dir / baseline["file"]
    baseline_source = baseline_path.read_text(encoding="utf-8")
    normalized_baseline = baseline_path.read_bytes().replace(b"\r\n", b"\n")
    previous_path = versions_dir / previous["file"]
    version_2_path = versions_dir / version_2["file"]

    assert manifest["active_runtime"] == "release-candidate"
    assert manifest["baseline"] == baseline["id"]
    assert manifest["working_draft"] == draft["id"]
    assert manifest["snapshot_scope"] == "homepage_html_source"
    assert manifest["checksum_normalization"] == "utf8_lf"
    assert previous["status"] == "previous"
    assert version_2["status"] == "previous"
    assert baseline["status"] == "active"
    assert draft["status"] == "local_draft"
    assert previous["sha256"] == expected_previous_sha256
    assert hashlib.sha256(previous_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == expected_previous_sha256
    assert client.get(previous["route"]).status_code == 200
    assert baseline["sha256"] == expected_baseline_sha256
    assert hashlib.sha256(normalized_baseline).hexdigest() == expected_baseline_sha256
    assert version_2["sha256"] == expected_version_2_sha256
    assert hashlib.sha256(version_2_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == expected_version_2_sha256
    version_2_response = client.get(version_2["route"])
    assert version_2_response.status_code == 200
    assert version_2_response.text == version_2_path.read_text(encoding="utf-8")
    assert version_2_response.headers["x-robots-tag"] == "noindex, nofollow"

    baseline_response = client.get(baseline["route"])
    assert baseline_response.status_code == 200
    assert baseline_response.text == baseline_source
    assert baseline_response.headers["x-robots-tag"] == "noindex, nofollow"
    assert baseline_response.headers["cache-control"] == "no-cache"
    assert "Полную программу по дням читайте после описания тарифов" in baseline_response.text

    runtime_response = client.get("/preview/homepage-release-candidate")
    assert runtime_response.status_code == 200
    assert "<!-- homepage-slot:" not in runtime_response.text
    assert 'data-homepage-block="hero-title"' in runtime_response.text

    draft_response = client.get(draft["route"])
    assert draft_response.status_code == 200
    assert "Следующая главная — локальный черновик" in draft_response.text
    for required_fragment in (
        '<main class="homepage-chain">',
        'data-homepage-block="hero-video"',
        'data-homepage-block="recognition-explanation"',
        'data-homepage-block="inside"',
        'id="pricing"',
        'id="faq"',
        'id="contacts"',
        'data-pricing-endpoint="/api/pricing/site/preview"',
    ):
        assert required_fragment in draft_response.text
    embedded_draft_response = client.get(f'{draft["route"]}?embed=tilda&hero_label=pill')
    assert embedded_draft_response.status_code == 200
    assert 'data-tilda-homepage-embed="true"' in embedded_draft_response.text
    assert '<p class="site-eyebrow"' in embedded_draft_response.text
    assert 'Мастер-класс · 21 день' in embedded_draft_response.text
    assert "get('hero_label')" not in embedded_draft_response.text
    assert 'dataset.heroLabelVariant' not in embedded_draft_response.text
    assert '<p class="hero-pricing-note">или читайте подробнее о моём подходе 👇</p>' in embedded_draft_response.text
    assert '<p class="hero-pricing-note"><em>* Больше отзывов — в конце страницы.</em></p>' in embedded_draft_response.text
    assert "requestAnimationFrame(alignOpenedItem);" in embedded_draft_response.text
    assert "window.setTimeout(alignOpenedItem, 240);" in embedded_draft_response.text
    assert "Везде в Мастер-классе ссылки на современные" in embedded_draft_response.text
    assert "В учебных материалах есть ссылки на современные" not in embedded_draft_response.text
    assert "background:#fff6c9" in embedded_draft_response.text
    assert "approach-link-shimmer" not in embedded_draft_response.text
    assert '<blockquote class="hero-guarantee"><p>Гарантирую 100% возврат в первые 3 дня' in embedded_draft_response.text
    assert '<p>Старт — сразу после оплаты, доступ к материалам и всем обновлениям — навсегда!</p></blockquote>' in embedded_draft_response.text
    assert ".hero-guarantee::before{position:absolute;top:0;bottom:0" in embedded_draft_response.text
    assert "background:linear-gradient(100deg,#2f78ef 0%,#635cf7 55%,#b35fab 100%)" in embedded_draft_response.text
    assert "background:linear-gradient(135deg,#ff4745 0%,#ff6940 52%,#f4bd36 100%)" in embedded_draft_response.text
    assert "Выбрать тариф — начать прямо сейчас!</a>" in embedded_draft_response.text
    assert embedded_draft_response.text.count("04. Как всё будет устроено") == 2
    assert "02. Почему теперь получится" not in embedded_draft_response.text
    assert '<article class="faq-item" data-open="false"><button class="faq-question" type="button" aria-expanded="false" aria-controls="faq-answer-1">' in embedded_draft_response.text
    assert ".homepage-program__copy{color:var(--site-text);font-size:var(--type-body);font-weight:500;line-height:1.62}" in embedded_draft_response.text
    assert ".contact-copy{max-width:640px;margin:0 0 22px;color:var(--site-text);font-size:var(--type-body);font-weight:500;line-height:1.62}" in embedded_draft_response.text
    assert ".chain-block--final h1{display:grid;width:100%;max-width:var(--content-frame)" in embedded_draft_response.text
    assert ".meme-card{position:relative;align-self:center;width:100%" in embedded_draft_response.text
    assert ".action-group{width:min(100%,680px);margin:26px auto 0}" in embedded_draft_response.text
    assert ".reviews-wall-cta__button--pricing{width:100%" in embedded_draft_response.text
    assert "И не только знает, но и сам похудел за пару лет на 30 кг." in embedded_draft_response.text
    assert "На время Мастер-класса я советую вообще не считать калории" in embedded_draft_response.text
    assert "В первый же день я расскажу, как вести дневник питания" in embedded_draft_response.text
    assert "О новых материалах будут приходить уведомления в Telegram или MAX." in embedded_draft_response.text
    assert "Познакомьтесь с моим подходом к похудению поближе" in embedded_draft_response.text
    author_lifetime_position = embedded_draft_response.text.index("Разберитесь один раз — наслаждайтесь всю жизнь!")
    author_prompt_position = embedded_draft_response.text.index("Вам разве не надоело такое похудение? 👇")
    author_meme_position = embedded_draft_response.text.index("reviews-promo-before-after-transparent.png")
    author_closing_position = embedded_draft_response.text.index("Один раз научитесь, как быстро настроить похудение лично под вас")
    assert author_lifetime_position < author_prompt_position < author_meme_position < author_closing_position
    pricing_position = embedded_draft_response.text.index('id="pricing"')
    approach_note_position = embedded_draft_response.text.index('class="approach-article-note"')
    anya_position = embedded_draft_response.text.index('id="anya-story"')
    assert pricing_position < approach_note_position < anya_position
    assert '<a href="https://похудение-это-есть.рф/intensive">«Как должно выглядеть адекватное похудение от А до Я!»</a>' in embedded_draft_response.text
    assert client.get("/preview/homepage-version/not-registered").status_code == 404


def test_tilda_embed_mode_uses_production_pricing_and_checkout() -> None:
    response = client.get("/preview/homepage-mobile?embed=tilda")

    assert response.status_code == 200
    assert 'data-tilda-homepage-embed="true"' in response.text
    assert 'data-pricing-endpoint="/api/pricing/site"' in response.text
    assert 'data-checkout-endpoint="/api/payments/robokassa/checkout"' in response.text
    assert 'data-checkout-mode="robokassa"' in response.text
    assert 'data-pricing-endpoint="/api/pricing/site/preview"' not in response.text
    assert 'data-checkout-endpoint="/api/pricing/site/checkout"' not in response.text
    assert "function submitPaymentForm(paymentForm)" in response.text
    assert "root.dataset.checkoutMode === 'tilda'" in response.text
    assert 'class="edb-pricing-intensive-offer"' in response.text
    assert "function renderIntensiveOffer(offer)" in response.text
    assert "amount.className = 'edb-checkout-amount'" in response.text


def test_release_candidate_keeps_a_valid_intensive_offer_for_catalog_and_checkout() -> None:
    response = client.get("/preview/homepage-release-candidate?embed=tilda")

    assert response.status_code == 200
    assert "const offerStorageKey = 'edabalans_intensive_offer_v1'" in response.text
    assert "function readActiveOfferToken()" in response.text
    assert "function saveActiveOfferExpiry(offer)" in response.text
    assert "intensive_offer: activeOfferToken || null" in response.text
    assert "tariff.personal_sale_amount ?? tariff.sale_amount" in response.text


def test_release_candidate_keeps_source_context_separate_from_intensive_offer() -> None:
    response = client.get("/preview/homepage-release-candidate?embed=tilda")

    assert "const sourceContextStorageKey = 'edabalans_checkout_source_v1'" in response.text
    assert "function readSourceContext()" in response.text
    assert "source_context: activeSourceContext || ''" in response.text


def test_release_candidate_mounts_the_existing_account_offers_module_for_buyers() -> None:
    response = client.get("/preview/homepage-release-candidate?embed=tilda")

    assert response.status_code == 200
    assert 'class="edb-pricing-owned-offers" hidden' in response.text
    assert 'data-edabalans-app="masterclass-offers"' in response.text
    assert 'data-edabalans-account-offer="true"' in response.text
    assert 'data-edabalans-manual="true"' in response.text
    assert 'data-edabalans-account-url="/lk"' in response.text
    assert 'class="edb-pricing-owner-note"' in response.text
    assert 'data-pricing-owner-title' in response.text
    assert 'data-production-href="/lk"' in response.text
    assert "function showOwnedOffers()" in response.text
    assert "function ownsMasterclass(account)" in response.text
    assert "function showPublicPricingLoading()" in response.text
    assert "function showOwnedPricing()" in response.text
    assert "`${publicAppHost}/api/account-auth/account`" in response.text
    assert "`${publicAppHost}/embed.js`" in response.text
    assert "ownedOffers.hidden = true;" in response.text
    assert "pricingList.hidden = true;" in response.text
    assert 'class="edb-pricing-intro" data-homepage-block="pricing-heading" data-block-width="wide" hidden' in response.text
    assert "pricingIntro.hidden = false;" not in response.text
    assert 'class="edb-pricing-list" data-homepage-block="pricing-cards" data-homepage-field="catalog" data-block-width="wide" hidden' in response.text
    assert 'class="edb-pricing-assurances" data-homepage-block="pricing-trust" data-homepage-field="text" data-block-width="content" hidden' in response.text
    assert 'class="edb-pricing-details" data-homepage-block="pricing-program" data-homepage-field="links" data-block-width="content" hidden' in response.text
    assert ".edb-pricing-list[hidden]" in response.text
    assert "pricingAssurances.hidden = true;" in response.text
    assert "pricingList.hidden = !hasTariffs;" in response.text
    assert "pricingAssurances.hidden = !hasTariffs;" in response.text
    assert "pricingDetails.hidden = !hasTariffs;" not in response.text


def test_homepage_reviews_preview_uses_playable_voice_featured_order_and_21_wall_reviews() -> None:
    response = client.get("/preview/homepage-reviews-wall")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert '<template data-temporarily-disabled="reviews-voice">' not in response.text
    preview_dir = Path(__file__).parents[1] / "app/static/homepage-preview"
    mobile_source = (preview_dir / "mobile.html").read_text(encoding="utf-8")

    def library_fragment(name: str) -> str:
        start_marker = f"<!-- library:{name}:start -->"
        end_marker = f"<!-- library:{name}:end -->"
        start = mobile_source.index(start_marker) + len(start_marker)
        end = mobile_source.index(end_marker, start)
        return mobile_source[start:end].strip()

    assert library_fragment("reviews-voice") in response.text
    assert library_fragment("reviews-featured") in response.text
    assert (
        library_fragment("reviews-wall").replace(
            'href="#pricing"', 'href="/preview/homepage-mobile#pricing"'
        )
        in response.text
    )
    assert library_fragment("reviews-lightbox") in response.text
    assert library_fragment("reviews-script") in response.text
    static_redirect = (preview_dir / "reviews-wall.html").read_text(encoding="utf-8")
    assert 'class="reviews-wall__item"' not in static_redirect
    assert 'href="./mobile.html#reviews-wall"' in static_redirect
    parser = RobotsMetaParser()
    parser.feed(response.text)
    expected_featured_sources = [
        "https://optim.tildacdn.com/tild3462-3461-4633-b639-613964313736/-/format/webp/Frame_492445363_1.jpg.webp",
        "https://optim.tildacdn.com/tild6336-3032-4033-b434-613563326139/-/format/webp/Frame_492445372_1.jpg.webp",
        "https://optim.tildacdn.com/tild6238-3062-4138-b234-336662303539/-/contain/758x1058/center/center/-/format/webp/Frame_492445364_2.jpg.webp",
        "https://optim.tildacdn.com/tild6634-6636-4463-b361-663039303138/-/format/webp/__29_1.jpg.webp",
        "/preview/homepage-mobile/anya-before-after.webp?v=1",
    ]
    expected_tilda_asset_ids = [
        "tild3133-3832-4464-b037-623236633763",
        "tild3438-6233-4630-a533-336566346264",
        "tild3537-6466-4733-a337-623831303937",
        "tild3763-3332-4166-b234-326266323263",
        "tild3562-3438-4937-a663-386133663562",
        "tild3038-3638-4630-b132-616433356430",
        "tild3635-3435-4565-b535-313163343663",
        "tild6630-6530-4236-a638-343130303032",
        "tild3363-3531-4861-b430-383064316239",
        "tild6339-3131-4637-b335-623438313365",
        "tild3566-3132-4161-b964-666430616538",
        "tild6538-6330-4538-b766-343366643330",
        "tild3734-3437-4164-b265-326365313164",
        "tild3962-6238-4435-b935-326636626263",
        "tild6635-3630-4165-a332-373434623264",
        "tild3264-3637-4930-b066-613665343762",
        "tild6661-3731-4966-a466-316131393864",
        "tild3065-6139-4561-b334-643739396331",
        "tild3861-3865-4437-b330-313263383230",
        "tild3263-3566-4161-a438-313262653237",
        "tild3933-6339-4537-b036-656633366263",
    ]
    assert parser.block_image_source_order["reviews-featured"] == expected_featured_sources
    wall_sources = parser.block_image_source_order["reviews-wall"]
    promo_sources = [
        "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/media/reviews/site-images-remaining-v1/53bf73845c9e30d56de3fabec906b8bdaf7066f4915b0849f2b986bbd74ed596.webp",
        "/preview/homepage-mobile/reviews-promo-can-dont-want.jpg?v=1",
        "/preview/homepage-mobile/reviews-promo-cant-do.jpg?v=1",
        "/preview/homepage-mobile/reviews-promo-hudet-budem.jpg?v=1",
        "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/media/reviews/site-images-remaining-v1/6c823768417a1e6ca57ce31ebdc4e0520f667235f5dfdf23367e15f11eb0fdb5.webp",
    ]
    assert [wall_sources[index] for index in (2, 7, 12, 17, 22)] == promo_sources
    actual_tilda_asset_ids = [
        source.split("/")[3]
        for source in wall_sources
        if source.startswith("https://optim.tildacdn.com/")
    ]
    assert actual_tilda_asset_ids == expected_tilda_asset_ids
    assert response.text.count('class="reviews-featured__item"') == 5
    assert response.text.count('class="reviews-wall__item"') == 21
    assert response.text.count('class="reviews-wall__promo"') == 5
    wall_start = response.text.index('<section class="reviews-wall"')
    wall_end = response.text.index("</section>", wall_start)
    wall_markup = response.text[wall_start:wall_end]
    direct_child_tags = re.findall(r"^    <([a-z][\w-]*)\b", wall_markup, re.MULTILINE)
    assert direct_child_tags == [
        tag
        for review_index in range(1, 22)
        for tag in (
            ["button", "article"]
            if review_index in {2, 6, 10, 14, 18}
            else ["button"]
        )
    ]
    promo_positions = []
    search_from = wall_start
    for _ in range(5):
        search_from = response.text.index('class="reviews-wall__promo"', search_from)
        promo_positions.append(search_from)
        search_from += 1
    for promo_position, previous_review, next_review in zip(
        promo_positions,
        (2, 6, 10, 14, 18),
        (3, 7, 11, 15, 19),
        strict=True,
    ):
        assert response.text.index(
            f'data-review-index="{previous_review}"', wall_start
        ) < promo_position < response.text.index(
            f'data-review-index="{next_review}"', wall_start
        )
    assert all(source in response.text for source in promo_sources)
    assert "Давай не как в прошлый раз?" in response.text
    assert "Точно не хочешь?" in response.text
    assert "Давай помогу!" in response.text
    assert '<p class="reviews-wall__promo-copy">Ну... да!</p>' in response.text
    assert '<p class="reviews-wall__promo-copy">ПОРА!!!</p>' in response.text
    assert (
        '<a class="reviews-wall__promo-button" '
        'href="/preview/homepage-mobile#pricing">Начать прямо сейчас</a>'
        in response.text
    )
    assert response.text.count(
        'href="/preview/homepage-mobile#pricing">Начать прямо сейчас</a>'
    ) == 5
    assert "promoButton.href = './mobile.html#pricing'" in response.text
    assert "linear-gradient(145deg,#fff 0%,#fbfeff 55%,#f3fbff 100%)" in response.text
    assert "border-radius:clamp(7px,2vw,12px)" in response.text
    assert "border:1px solid rgba(132,205,239,.22)" in response.text
    assert "font-size:clamp(19px,5vw,34px)" in response.text
    assert "width:min(86%,190px)" in response.text
    assert "color:#52a9d8" in response.text
    assert "box-shadow:0 8px 12px -6px rgba(25,73,108,.4)" in response.text
    assert "background:linear-gradient(135deg,#ffd47d,#e8ae45)" in response.text
    assert "background:linear-gradient(135deg,#ff934f,#ffd47d)" in response.text
    assert 'data-homepage-block="reviews-voice-1"' in response.text
    assert 'data-homepage-block="reviews-voice-2"' in response.text
    assert response.text.count('class="voice-widget"') == 2
    assert 'data-voice-audio' in response.text
    assert 'data-voice-play' in response.text
    assert 'data-voice-upload' in response.text
    assert 'data-voice-file' in response.text
    assert 'data-voice-seek' in response.text
    assert 'accept="audio/*"' in response.text
    assert 'src="/media/reviews/site-images-v1/sergey-avatar-8072cb7bd602b741.webp"' in response.text
    assert (
        '<div class="voice-widget__author" data-homepage-field="author">Анна К.</div>'
        in response.text
    )
    assert 'О том, что изменилось в питании и что стало проще в обычной жизни' in response.text
    assert 'О том, что изменилось в питании<br>' not in response.text
    assert 'тестовое аудио · нажмите на аватар, чтобы заменить' not in response.text
    assert "voice-widget__telegram" not in response.text
    assert "voice-widget__upload-badge" not in response.text
    assert "const seconds = 12.8" in response.text
    assert "URL.createObjectURL" in response.text
    assert "audio.play()" in response.text
    assert "fileInput.addEventListener('change'" in response.text
    assert "audio.addEventListener('error'" in response.text
    assert 'aria-valuetext="0:00 из 0:13"' in response.text
    assert 'aria-live="polite"' in response.text
    assert "seek.disabled = true" in response.text
    assert "seek.disabled = false" in response.text
    assert "--bubble-mask:" in response.text
    assert "margin-left:-8px" in response.text
    assert "-webkit-mask:var(--bubble-mask)" in response.text
    assert "mask:var(--bubble-mask)" in response.text
    assert "filter:drop-shadow(0 0 1.2px rgba(29,91,130,.24)) drop-shadow(0 4px 4.8px rgba(29,91,130,.18))" in response.text
    assert ".voice-widget__bubble::before" not in response.text
    assert "voice-widget__tail" not in response.text
    assert "viewBox='0 0 12 24'" in response.text
    assert 'class="telegram-chat"' not in response.text
    assert 'data-homepage-block="reviews-featured"' in response.text
    assert 'data-review-index="1"' in response.text
    assert 'data-review-index="21"' in response.text
    assert 'data-review-index="22"' not in response.text
    assert "grid-template-columns:repeat(2,minmax(0,1fr))" in response.text
    assert "--reviews-wall-gap:calc(clamp(10px,3vw,18px) + 5px)" in response.text
    assert "wall.dataset.layout = 'ordered-masonry'" in response.text
    assert "column = promoIndex % 2" in response.text
    assert "const itemTop = Math.max(columnHeights[column], orderFloor)" in response.text
    assert "item.dataset.masonryColumn = String(column + 1)" in response.text
    assert "items.forEach((item) => resizeObserver.observe(item))" in response.text
    assert "transform:rotate(var(--tilt))" in response.text
    assert ".reviews-featured__item:nth-child(4){transform:translateY(-33%) rotate(var(--tilt))}" in response.text
    assert "filter:drop-shadow(0 5px 5px rgba(25,73,108,.23))" in response.text
    assert ".reviews-wall__item{filter:drop-shadow(0 7px 7px rgba(25,73,108,.21))}" in response.text
    tilts = [
        float(value.removesuffix("deg"))
        for value in re.findall(r'style="--tilt:(-?\d*\.?\d+deg)"', response.text)
    ]
    assert len(tilts) == 31
    assert all(0 < abs(tilt) <= 2 for tilt in tilts)
    assert min(tilts) < 0 < max(tilts)
    assert "tild6131-3266-4736-b265-396265366664" not in response.text
    assert "tild6338-3130-4939-a335-653164356231" not in response.text
    assert "tild3438-6466-4063-b435-336239383962" not in response.text
    assert response.text.count('aria-label="Открыть отзыв ') == 21
    assert response.text.count('aria-label="Открыть избранный отзыв ') == 5
    assert "featured: [...document.querySelectorAll('.reviews-featured__item')]" in response.text
    assert 'data-review-lightbox role="dialog" aria-modal="true"' in response.text
    assert 'data-review-stage' in response.text
    assert 'data-review-prev' in response.text
    assert 'data-review-next' in response.text
    assert "stage.addEventListener('pointerdown'" in response.text
    assert "stage.addEventListener('pointerup'" in response.text
    assert "event.key === 'Escape'" in response.text
    assert "event.key === 'ArrowLeft'" in response.text
    assert "event.key === 'ArrowRight'" in response.text
    assert "wallSection.scrollIntoView" in response.text
    assert "const showSlide" in response.text
    assert "const continueAfterWall" in response.text
    assert 'data-review-promo hidden' in response.text
    assert "wall: [...document.querySelector('[data-homepage-block=\"reviews-wall\"]')" in response.text
    assert "trigger.classList.contains('reviews-wall__promo')" in response.text
    assert "promo.removeAttribute('data-masonry-column')" in response.text
    assert "promoHost.replaceChildren(promo)" in response.text
    assert "promoHost.addEventListener('click', (event) =>" in response.text
    assert "const target = document.querySelector(button.hash)" in response.text
    assert "history.pushState(null, '', button.hash)" in response.text
    assert "location.href = button.href" in response.text
    assert "review-lightbox__cta" not in response.text
    assert "data-review-cta" not in response.text
    assert "const showCta" not in response.text
    assert '/preview/homepage-mobile/final-cta-cat-clock.webp?v=2' not in parser.image_sources
    assert "width:min(82vw,520px)" in response.text
    assert ".review-lightbox__prev{left:max(calc(50% - min(41vw,260px) + 8px)" in response.text
    assert ".review-lightbox__next{right:max(calc(50% - min(41vw,260px) + 8px)" in response.text


def test_homepage_vsl_uses_first_player_click_and_server_analytics() -> None:
    response = client.get("/preview/homepage-mobile/vsl-player.html")

    assert response.status_code == 200
    assert "boost: 0.3" in response.text
    assert "const width = visualProgress(ratio) * 100" in response.text
    assert "miniProgressFill.style.width = width" in response.text
    assert "progressFill.style.width = width" in response.text
    assert "inset:auto 0 3px;height:4px" in response.text
    assert "endpoint: '/api/public/video-analytics'" in response.text
    assert "previewVideo.currentTime = 0" in response.text
    assert "analyticsApi.markEngaged()" in response.text
    assert "mvp--controls-hidden" in response.text
    assert "mvp-card-wave" in response.text
    assert "setTimeout(()=>root.classList.add('mvp--controls-hidden'), 1000)" in response.text
    assert "Рассказываю кое-что интересное" not in response.text
    assert response.text.count("Нажмите, чтобы включить звук") == 1
    autoplay_setup = response.text.split("if (MODULES.autoplay) {", 1)[1].split(
        "} else {", 1
    )[0]
    assert "previewVideo.loop = true;" in autoplay_setup
    assert "if (!passiveAutoplayAllowed || soundEngaged) return;" in autoplay_setup
    assert "previewVideo.play().catch(()=>{});" in autoplay_setup
    assert "playAndTakeFocus" not in autoplay_setup
    sound_engagement = response.text.split("function enableSoundAndWatch(){", 1)[1].split(
        "\n  }", 1
    )[0]
    assert "soundEngaged = true;" in sound_engagement
    assert "previewVideo.loop = false;" in sound_engagement
    assert "soundCard.hidden = true;" in sound_engagement
    assert "announceActivePlayer();" not in sound_engagement
    assert "previewVideo.pause();" in sound_engagement
    assert "previewVideo.src = mediaPreset.source;" in sound_engagement
    assert "previewVideo.load();" in sound_engagement
    assert "playAndTakeFocus(previewVideo);" in sound_engagement
    assert "showControls(true);" in sound_engagement
    active_player = response.text.split(
        "function playAndTakeFocus(target = video){", 1
    )[1].split(
        "\n  }", 1
    )[0]
    assert "target.play();" in active_player
    assert "result.then(started, failed)" in active_player
    assert "analyticsApi.markEngaged();" in active_player
    assert "announceActivePlayer();" in active_player
    assert "edabalans:player-active" in response.text
    assert "edabalans:pause-player" in response.text
    assert "event.source !== parent" in response.text
    pause_handler = response.text.split(
        "if (event.data?.type !== 'edabalans:pause-player') return;", 1
    )[1].split("\n  });", 1)[0]
    assert "passiveAutoplayAllowed = false;" in pause_handler
    assert "previewVideo.removeEventListener('canplay', autoplayStart);" in pause_handler
    assert "videos.forEach(item=>item.pause());" in pause_handler
    first_player_click = response.text.split(
        "function engageFromFirstPlayerClick(event){", 1
    )[1].split("\n  }", 1)[0]
    assert "if (soundEngaged || event.button !== 0) return;" in first_player_click
    assert "event.preventDefault();" in first_player_click
    assert "event.stopImmediatePropagation();" in first_player_click
    assert "enableSoundAndWatch();" in first_player_click
    assert (
        "root.addEventListener('click', engageFromFirstPlayerClick, true);"
        in response.text
    )
    assert "soundCard.addEventListener('click', enableSoundAndWatch);" in response.text
    assert "edabalans:video-play" not in response.text
    assert "Содержание" not in response.text
    assert "event.pointerType === 'mouse' && event.button !== 0" in response.text
    anya_drag = response.text.split("if (PLAYER_CONTEXT === 'anya-review') {", 1)[1].split(
        "root.addEventListener('click', engageFromFirstPlayerClick, true);", 1
    )[0]
    assert "enableSoundAndWatch" not in anya_drag
    assert "homepage-anya-review-2026-09-01" in response.text
    assert "homepage-vsl-2026-09-02" in response.text
    assert "PLAYER_CONTEXT === 'anya-review'" in response.text
    assert "root.classList.toggle('mvp--anya-review', PLAYER_CONTEXT === 'anya-review');" in response.text
    assert "#modular-video-player.mvp--anya-review .mvp__video{inset:0;width:100%;height:100%;object-fit:contain}" in response.text
    assert "const playerQuery = new URLSearchParams(location.search);" in response.text
    assert "const PLAYER_CONTEXT = playerQuery.get('context') || 'homepage-vsl';" in response.text
    assert "const TRUSTED_PARENT_ORIGINS = new Set([" in response.text
    assert "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai" in response.text
    assert "const parentOrigin = (() => {" in response.text
    assert "postToParent({ type:'edabalans:player-active', context:PLAYER_CONTEXT });" in response.text
    assert 'class="mvp__video mvp__video--preview"' in response.text
    assert 'class="mvp__video mvp__video--main"' not in response.text
    assert "mvp--awaiting-sound .mvp__controls" in response.text
    assert "mvp__loader" not in response.text
    media_presets = response.text.split("const MEDIA_PRESETS = {", 1)[1].split(
        "\n  };\n  const mediaPreset", 1
    )[0]
    assert "'homepage-vsl':" in media_presets
    homepage_vsl_preset = response.text.split("const homepageVslPreset = {", 1)[1].split(
        "\n  };\n  const MEDIA_PRESETS", 1
    )[0]
    assert "https://storage.yandexcloud.net/sergey-media-private/own-projects/public-site/video/vsl-preview-7732d9b66436.mp4" in homepage_vsl_preset
    assert "https://storage.yandexcloud.net/sergey-media-private/own-projects/public-site/video/vsl-full-521d85c5bbeb.mp4" in homepage_vsl_preset
    assert "https://storage.yandexcloud.net/sergey-media-private/own-projects/public-site/video/anya-preview-733ed14e9a75.mp4" in media_presets
    assert "https://storage.yandexcloud.net/sergey-media-private/own-projects/public-site/video/anya-full-ffa5eb920df8.mp4" in media_presets
    anya_media_preset = media_presets.split("'anya-review': {", 1)[1].split(
        "\n    }", 1
    )[0]
    assert "volume: 0.5" in anya_media_preset
    assert "volume: 1" in homepage_vsl_preset
    assert "vsl-preview-50aafade0534.mp4" in homepage_vsl_preset
    assert "homepage-vsl-2026-09-02" in homepage_vsl_preset
    assert "previewVideo.volume = mediaPreset.volume ?? 1;" in response.text
    assert "volumeSlider.value = String(video.volume);" in response.text
    assert "previewVideo.addEventListener('ended'" in response.text
    assert "mainVideo" not in response.text
    assert "analyticsApi.trackTimeUpdate(item);" in response.text


def test_homepage_media_coordinator_pauses_other_audio_and_video() -> None:
    response = client.get("/preview/homepage-mobile/media-coordinator.js")

    assert response.status_code == 200
    assert "document.addEventListener('play'" in response.text
    assert "pauseLocalMedia(media);" in response.text
    assert "pauseOtherFrames();" in response.text
    assert "['edabalans:player-starting','edabalans:player-active']" in response.text
    assert "event.data?.type === 'edabalans:player-idle'" in response.text
    assert "if (activeFrame === frame) activeFrame = null;" in response.text
    assert "pauseOtherFrames(frame);" in response.text
    assert "if (frame.dataset.mediaContext === 'anya-review') return;" in response.text
    assert "pauseOtherFrames(frame);" not in response.text.split("document.addEventListener('load'", 1)[1]
    assert "window.EdaMediaCoordinator = Object.freeze" in response.text


def test_public_player_supports_intensive_single_source_seekable_mode() -> None:
    response = client.get("/preview/homepage-mobile/vsl-player.html")

    assert response.status_code == 200
    assert "'intensive-day-1': {" in response.text
    assert response.text.count("https://storage.yandexcloud.net/sergey-media-private/own-projects/public-site/video/intensive-day-1-e486a05fa7a1.mp4") == 2
    assert "videoId: 'intensive-day-1-2026-09-03'" in response.text
    assert "const PLAYER_CONTEXT = playerQuery.get('context')" in response.text
    assert "const mediaPreset = MEDIA_PRESETS[PLAYER_CONTEXT];" in response.text
    assert "Object.hasOwn(MEDIA_PRESETS, PLAYER_CONTEXT)" in response.text
    assert "const videos = [previewVideo];" in response.text
    assert "allowSeek: true" in response.text
    assert "acceleratedProgress: false" in response.text
    autoplay_setup = response.text.split("if (MODULES.autoplay) {", 1)[1].split(
        "} else {", 1
    )[0]
    assert "previewVideo.loop = true;" in autoplay_setup
    assert "mediaPreset.singleSource" not in autoplay_setup
    sound_engagement = response.text.split("function enableSoundAndWatch(){", 1)[1].split(
        "\n  }", 1
    )[0]
    assert "previewVideo.loop = false;" in sound_engagement
    assert "previewVideo.src = mediaPreset.source;" in response.text
    assert "const seekEnabled = mediaPreset.allowSeek ?? (PLAYER_MODE !== 'engagement');" in response.text
    assert "if (!seekEnabled) return;" in response.text
    assert ".mvp--seekable .mvp__progress{cursor:pointer;pointer-events:auto}" in response.text
    assert "if (delta > 0 && delta <= 2)" in response.text
    assert "seekEnabled ? watchedDuration : t" in response.text
    assert "const completionRatio = coveredSeconds / fullDuration;" in response.text
    assert "const speedOptions = [" in response.text
    assert "item.playbackRate = value" in response.text
    assert "btn.addEventListener('click', ()=>setSpeed" in response.text
    assert "endpoint: '/api/public/video-analytics'" in response.text
    assert "session_id: sessionId" in response.text
    assert "page_path:" in response.text


def test_homepage_uses_accepted_vsl_copy_without_editorial_placeholders() -> None:
    response = client.get("/preview/homepage-mobile")
    parser = RobotsMetaParser()
    parser.feed(response.text)

    for marker in (
        "За три недели вы научитесь делать похудение проще",
        "Вместо очередной голодовки",
        "А худеть как-то надо...",
        "Весь день держалась — вечером сорвалась",
        "Еда — единственное удовольствие",
        "Да, для похудения — нужен дефицит калорий.",
        "Вы будете вести дневник питания по фотографиям",
        "О моём подходе",
        "Не ждите идеального момента или идеальных условий",
        "За моими плечами 600+ разобранных дневников питания",
        "И на все эти проблемы уже подбирал решения!",
        "Есть сомнения?",
        "Обо мне",
        "Всего через три недели у вас может быть повод написать что-то подобное",
    ):
        assert marker in response.text
    for forbidden in (
        "Здесь будет короткий итог истории Ани.",
        "Лаааааадно...",
        "Вот вам еще отзывов!",
        "COPY SLOT",
        "DECISION",
        "DESIGN-QUESTION",
        "OFF-PAGE",
        "NOTE:",
        "Это примечание пока",
        "продолжение главного аргумента",
        "Как устроен Мастер-класс",
    ):
        assert forbidden not in response.text

    expected_fields = {
        "hero-intro": {
            "text": "За три недели вы научитесь делать похудение проще, а пользоваться этим потом будете — всю жизнь!",
        },
        "hero-outro": {
            "paragraph-1": "Вместо очередной голодовки — я покажу вам со стороны ваше привычное питание и пищевые привычки.",
            "paragraph-2": "Вы научитесь лучше насыщаться за те же калории и соберете свою систему питания, в которой не нужно будет так много силы воли ради простого похудения.",
            "paragraph-3": "Я расскажу, что это за навыки, научу, как их освоить, покажу как применять и создам вокруг вас обстановку, чтобы эти навыки закрепились!",
        },
        "recognition-intro": {
            "html": "Казалось бы, слова вроде правильные... Но что если вы уже не можете есть ещё меньше, а двигаться больше — ну никак не получается? А худеть как-то надо...",
        },
        "recognition-scene": {
            "pain-1": "Весь день держалась — вечером сорвалась",
            "pain-2": "Ем и так мало — вес стоит",
            "pain-3": "Вроде похудела — вес опять вернулся",
            "pain-4": "Еда — единственное удовольствие",
            "pain-5": "Всё знаю — ничего не делаю...",
        },
        "recognition-explanation": {
            "paragraph-1": "Да, для похудения — нужен дефицит калорий. Но здоровое питание и пищевые привычки именно для того и нужны, чтобы у вас глаза на лоб не полезли от этого дефицита.",
            "paragraph-2": "Тяга к сладкому, частым перекусам, постоянный голод, невозможность вовремя остановиться, срывы и прочие оказии — это не ваши характеристики как личности, а просто недостаток навыков, как жить в дефиците калорий.",
        },
        "anya-outro": {
            "paragraph-1": "Не ждите идеального момента или идеальных условий, когда и на работе вдруг не будет стресса, и дома куда-то пропадут все домашние дела.",
            "paragraph-2": "Мы оба знаем, что этого не произойдет в обозримом будущем. И мы оба знаем, что с каждым годом худеть будет только тяжелее.",
        },
        "free-intensive": {
            "title": "Есть сомнения?",
            "paragraph-1": "Если вы ещё не понимаете, почему это именно то, что нужно вам для успешного похудения, и хотите познакомиться с моим подходом поближе — я записал бесплатный интенсив в четырёх частях «Последнее похудение».",
            "paragraph-2": "Там я рассказываю, как должна выглядеть история адекватного похудения от А до Я!",
            "cta": "Открыть бесплатный интенсив",
        },
        "anya-intro": {
            "text": "Если долго находиться в моем информационном поле — могут быть последствия. Осторожно!",
        },
        "author": {
            "title": "Обо мне",
            "paragraph-1": "Топовый автор сообщества \"Мы Худеем\" на Pikabu.ru, велосипедист, триатлет (железный человек), путешественник, любитель тефтелей с чесноком и пюрешкой.",
            "paragraph-2": "Разок меня тоже бес попутал — набрал до 95кг. Потом одумался, поменял образ жизни и похудел до 70кг ни дня не сидя на диете и даже не зная, что существует приложение по учету калорий.",
            "paragraph-3": "С того времени 10 лет спокойно живу в новом весе и радуюсь жизни.",
        },
        "reviews-after-cat": {
            "title": "Больше отзывов",
            "text": "Всего через три недели у вас может быть повод написать что-то подобное 👇",
        },
    }
    for block_id, fields in expected_fields.items():
        actual = parser.block_field_text[block_id]
        for field_id, expected in fields.items():
            assert " ".join(actual[field_id].split()) == expected
    assert 'data-homepage-field="pain-6" aria-label="Я так больше не хочу."' in response.text
    assert '<span class="final-old">не могу</span>. <span class="final-new">не хочу</span>' in response.text
    assert "<strong>Но здоровое питание и пищевые привычки именно для того</strong> и нужны" in response.text
    assert "<strong>это не ваши характеристики как личности, а просто недостаток навыков,</strong>" in response.text
    assert "Вот что пишут те, кто уже прошёл Мастер-класс" in response.text
    assert "Если долго находиться в моем информационном поле — могут быть последствия. Осторожно!" in response.text
    assert "font-size: var(--type-body);" in response.text
    author_start = response.text.index('data-homepage-block="author"')
    author_end = response.text.index('data-homepage-block="faq"', author_start)
    author_html = response.text[author_start:author_end]
    assert author_html.index('data-homepage-field="title"') < author_html.index('data-homepage-field="paragraph-1"')
    assert author_html.index('data-homepage-field="paragraph-1"') < author_html.index('data-homepage-field="media"')
    assert author_html.index('data-homepage-field="media"') < author_html.index('data-homepage-field="paragraph-2"')
    assert author_html.index('data-homepage-field="paragraph-2"') < author_html.index('data-homepage-field="paragraph-3"')

    approach_path = Path(__file__).parents[2] / "content/public-site/homepage/approach.md"
    approach = approach_path.read_text(encoding="utf-8")
    assert "Вместо ПП еды — **пищевые привычки**" in approach
    assert "Вместо подсчета граммов — **дневник по фото**" in approach
    assert "Вместо случайных попыток — понятный порядок действий" in approach
    assert "ПП-рецептов" not in approach
    assert "Значит, пора менять подход!" in response.text
    assert "Вместо ПП еды — " in response.text
    assert "Вместо подсчета граммов — " in response.text
    assert "Вместо случайных попыток — понятный порядок действий" in response.text


def test_homepage_mobile_preview_assets_are_public_noindex_and_allowlisted() -> None:
    assets = {
        "anya-before-after.webp",
        "crying-character.png",
        "direct-intensive-max-qr.svg",
        "direct-intensive-telegram-qr.svg",
        "final-cta-cat-clock.webp",
        "max-full-colored-dark-official.png",
        "money-bag-ruble-v1.webp",
        "montserrat-cyrillic.woff2",
        "montserrat-latin.woff2",
        "media-coordinator.js",
        "masterclass-inside-01.webp",
        "masterclass-inside-02.webp",
        "masterclass-inside-03.webp",
        "masterclass-inside-04.webp",
        "reviews-promo-before-after.jpg",
        "reviews-promo-before-after-transparent.png",
        "reviews-promo-can-dont-want.jpg",
        "reviews-promo-cant-do.jpg",
        "reviews-promo-hudet-budem.jpg",
        "reviews-promo-time-cat.png",
        "vsl-player.html",
        "weight-loss-after-masterclass.svg",
        "weight-loss-before-masterclass.svg",
    }

    for asset_name in assets:
        response = client.get(f"/preview/homepage-mobile/{asset_name}")
        assert response.status_code == 200, asset_name
        expected_cache = "public, max-age=300" if asset_name == "masterclass-inside-04.webp" else "no-cache"
        assert response.headers["cache-control"] == expected_cache, asset_name
        assert response.headers["x-robots-tag"] == "noindex, nofollow", asset_name
        assert response.content, asset_name

    telegram_qr = client.get("/preview/homepage-mobile/direct-intensive-telegram-qr.svg")
    max_qr = client.get("/preview/homepage-mobile/direct-intensive-max-qr.svg")
    assert "<metadata>https://t.me/Fitness_Talks_bot?start=BMB6Y</metadata>" in telegram_qr.text
    assert "<metadata>https://max.ru/id230409966750_bot?start=BMB6Y</metadata>" in max_qr.text
    telegram_qr_bytes = telegram_qr.content.replace(b"\r\n", b"\n")
    max_qr_bytes = max_qr.content.replace(b"\r\n", b"\n")
    assert hashlib.sha256(telegram_qr_bytes).hexdigest() == "41751d439caf0f379e8288807564935dd92e3c19b48d6d4fd395687e565150ef"
    assert hashlib.sha256(max_qr_bytes).hexdigest() == "8c9c8acf23ed04f80479ad345efb6c532189ee78505e312cff5c1c2a433e141f"

    assert client.get("/preview/homepage-mobile/../app_routes.py").status_code == 404
    assert client.get("/preview/homepage-mobile/not-allowlisted.svg").status_code == 404
def test_direct_intensive_preview_is_a_t123_ready_noindex_landing() -> None:
    response = client.get("/preview/direct-intensive")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.headers["access-control-allow-origin"] == "*"
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in response.text
    assert response.text.index('name="viewport"') < response.text.index('id="edb-direct-intensive-v1"')
    assert 'id="edb-direct-intensive-v1"' in response.text
    assert "Какие три ошибки в начале похудения, сразу ставят на нём жирный крест!" in response.text
    assert "Как худеть, когда сила воли" not in response.text
    assert "accent:'Надо менять подход!'" in response.text
    assert "Не можете взять себя в руки и постоянно срываетесь?" in response.text
    assert "Это НЕ черта вашего характера!!" in response.text
    assert "Если худеть только на силе воли, конечно, она будет заканчиваться, а значит..." in response.text
    assert "Научитесь, как с помощью изменения пищевых привычек" in response.text
    assert "чтобы силы воли понадобилось меньше!" in response.text
    assert "Почему ВАМ вечно нужно себя ограничивать" in response.text
    assert "пока другие ЕДЯТ всё подряд" in response.text
    assert "От чего зависят ваши пищевые привычки и как их менять!" in response.text
    assert "как начать их менять" not in response.text
    assert "eyebrow:'Бесплатный интенсив'" not in response.text
    assert "Когда каждая попытка</span>" not in response.text
    assert "👇 Читайте прямо сейчас 👇" in response.text
    assert "👇 и меняйтесь прямо сейчас 👇" in response.text
    assert "В нём вы узнаете:" not in response.text
    assert "Вы узнаете:" not in response.text
    assert 'data-edabalans-footer="advertising"' in response.text
    assert "data-edabalans-site-footer" in response.text
    assert "footerScript.src = appOrigin + '/site-footer.js'" in response.text
    assert "telegramNote:'Только с VPN'" in response.text
    assert "edb-di-mobile-vpn-note" not in response.text
    assert "© 2026 Сергей Воронцов" not in response.text
    assert "https://go.похудение-это-есть.рф/legal/privacy" not in response.text
    assert "apiUrl:appOrigin+'/api/messaging/start-link'" in response.text
    assert "telegramUrl:'https://t.me/Fitness_Talks_bot/channel?startapp=ya'" in response.text
    assert "telegramAlias:'ya',maxAlias:'BMB6Y'" in response.text
    assert "maxUrl:'https://max.ru/id230409966750_bot?start=BMB6Y'" in response.text
    assert "pathPrefix:'/id230409966750_bot',parameter:'start'" in response.text
    assert "landing_variant:ACTIVE_VARIANT" in response.text
    assert "root.dataset.landingVariant=ACTIVE_VARIANT" in response.text

    source = client.get("/preview/direct-intensive/t123")
    assert source.status_code == 200
    assert source.headers["content-type"].startswith("text/plain")
    assert source.headers["x-robots-tag"] == "noindex, nofollow"
    assert source.text == re.sub(r' data-qr-origin="[^"]+"', "", response.text)


def test_direct_intensive_loader_is_stable_cross_origin_tilda_embed() -> None:
    response = client.get("/preview/direct-intensive/loader.js")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/javascript")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert "document.getElementById('edb-direct-intensive-host')" in response.text
    assert "window.__edbDirectIntensiveVariant = explicitVariant" in response.text
    assert "fetch(appHost + '/preview/direct-intensive'" in response.text
    assert "var explicitVariant = 'instead'" in response.text
    assert "host.replaceWith(document.importNode(landing, true))" in response.text
    assert "landing.style.width = '100vw'" in response.text
    assert "landing.style.marginLeft = 'calc(50% - 50vw)'" in response.text


def test_direct_intensive_explicit_loaders_choose_their_landing_without_query_params() -> None:
    for variant in ("instead", "motivation-hero", "topics"):
        response = client.get(f"/landing/direct/{variant}.js")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/javascript")
        assert f"var explicitVariant = '{variant}'" in response.text
        assert "?variant=" not in response.text

    assert client.get("/landing/direct/not-a-variant.js").status_code == 404
    assert "parsed.querySelectorAll('script')" in response.text


def test_direct_intensive_preview_contains_controlled_copy_variants() -> None:
    response = client.get("/preview/direct-intensive")

    assert "const VARIANTS={" in response.text
    assert "?variant=" not in response.text
    assert "requestedVariant=window.__edbDirectIntensiveVariant||new URLSearchParams(location.search).get('variant')" in response.text
    assert "?requestedVariant:'instead'" in response.text
    assert "headingLines:['Заканчивайте худеть','только на силе воли']" in response.text
    assert "это не ваша личная черта как личности.'" in response.text
    assert "Это просто недостаток навыков, как жить в условиях стресса от похудения." in response.text
    assert "сделать похудение проще — чтобы силы воли понадобилось меньше!" in response.text
    assert "Читайте бесплатно мою инструкцию «Как сделать похудение проще»." in response.text
    assert "Там я перечислил три шага, которые все игнорируют, но именно они помогут сделать похудение комфортнее. Практические задания внутри." in response.text
    assert "openingStyle:'hero-split'" in response.text
    assert "edb-di-hero-split" in response.text
    assert "splitArrows:false" in response.text
    assert "motivation-hero" in response.text
    assert "Пора менять подход!" in response.text
    assert "motivation-lines" not in response.text
    assert "motivation-frame" not in response.text
    assert "А вместо случайных попыток — понятный порядок действий. Читайте, как всё это сделать в моем бесплатном интенсиве «" in response.text
    assert "{text:'Последнее похудение',strong:true}" in response.text
    assert "afterList:[{text:'А вместо случайных попыток" in response.text
    assert "Научитесь, как с помощью изменения пищевых привычек" in response.text
    assert "читайте прямо сейчас. 👇" not in response.text
    assert "openingStyle:'plain-accent'" in response.text
    assert "openingStyle:'plain-accent'" in response.text
    assert "Надо менять подход!" in response.text
    assert "👇 Читайте прямо сейчас 👇" in response.text
    assert "Вместо ограничений — " in response.text
    assert "Вместо ПП-еды — " in response.text
    assert "Вместо уменьшения калорий — " in response.text
    assert "Вместо подсчета граммов — " in response.text
    assert "Вместо погони за цифрами — " in response.text
    assert "Вместо случайных попыток — " in response.text
    assert "{text:'баланс',strong:true}" in response.text
    assert "{text:'дневник питания',strong:true}" in response.text


def test_direct_intensive_a1_preserves_previous_t123_source() -> None:
    response = client.get("/preview/direct-intensive-a1")
    source = client.get("/preview/direct-intensive-a1/t123")

    assert response.status_code == 200
    assert source.status_code == 200
    assert source.text == re.sub(r' data-qr-origin="[^"]+"', "", response.text)
    assert "© 2026 Сергей Воронцов" in response.text
    assert "Политика обработки персональных данных" in response.text
    assert "appOrigin+'/legal/privacy'" in response.text
    assert "edb-di-sticky-actions" not in response.text


def test_direct_intensive_preview_declares_measurable_events() -> None:
    response = client.get("/preview/direct-intensive")

    assert "direct_intensive_view" in response.text
    assert "telegramClickEvent:'intensive_telegram_click'" in response.text
    assert "maxClickEvent:'intensive_max_click'" in response.text
    assert "direct_intensive_telegram_click" not in response.text
    assert "direct_intensive_max_click" not in response.text
    assert "direct_intensive_qr_shown" in response.text
    assert "direct_intensive_qr_selected" in response.text
    assert "mc.yandex.ru/metrika/tag.js" not in response.text
    assert "edb_direct_intensive_attribution_v1" in response.text
    assert "method:'POST'" in response.text
    assert "credentials:'omit'" in response.text
    assert "setTimeout(()=>resolve(channelConfig[channel].fallbackUrl),500)" in response.text
    assert "`/preview/direct-intensive/qr/${option.dataset.edbQr}`" not in response.text


def test_direct_intensive_prefetch_contract_is_allowlisted_and_fail_open() -> None:
    response = client.get("/preview/direct-intensive")

    assert "new Set(['utm_source','utm_medium','utm_campaign','utm_content','utm_term','yclid'])" in response.text
    assert "body:JSON.stringify({messenger:config.apiMessenger,entry,alias:config.alias,landing_variant:ACTIVE_VARIANT,...attribution,browser_context:window.EdabalansBrowserJourney?.context()||null})" in response.text
    assert "if(!response.ok)throw new Error(`start-link ${response.status}`)" in response.text
    assert ".catch(()=>config.fallbackUrl)" in response.text
    assert "states[channel]={button:prepare(channel,'button'),qr:prepare(channel,'qr')}" in response.text
    assert "body:JSON.stringify({payload:state.payload})" in response.text
    assert "keepalive:true" in response.text
    assert "payload.qr_url" in response.text
    assert "location.assign(destination)" in response.text
    assert "window.qrcode(0,'M')" in response.text
    assert "image.dataset.edbDestination=url" in response.text


def test_direct_intensive_dynamic_qr_preserves_safe_attribution() -> None:
    telegram = client.get(
        "/preview/direct-intensive/qr/telegram"
        "?utm_source=yandex&utm_medium=cpc&utm_campaign=search&utm_content=cat"
        "&utm_term=start&utm_id=campaign-77&yclid=click-901&ignored=secret"
    )
    max_qr = client.get(
        "/preview/direct-intensive/qr/max"
        "?utm_source=yandex&utm_medium=cpc&utm_campaign=search&utm_content=cat"
        "&utm_term=start&utm_id=campaign-77&yclid=click-901&ignored=secret"
    )

    assert telegram.status_code == 200
    assert max_qr.status_code == 200
    assert telegram.headers["content-type"].startswith("image/svg+xml")
    assert telegram.headers["cache-control"] == "no-cache"
    assert telegram.headers["x-robots-tag"] == "noindex, nofollow"
    assert telegram.headers["access-control-allow-origin"] == "*"
    telegram_destination = ET.fromstring(telegram.content).findtext(
        "{http://www.w3.org/2000/svg}metadata"
    )
    max_destination = ET.fromstring(max_qr.content).findtext(
        "{http://www.w3.org/2000/svg}metadata"
    )
    expected_attribution = {
        "utm_source": ["yandex"],
        "utm_medium": ["cpc"],
        "utm_campaign": ["search"],
        "utm_content": ["cat"],
        "utm_term": ["start"],
        "utm_id": ["campaign-77"],
        "yclid": ["click-901"],
    }
    assert telegram_destination is not None
    assert max_destination is not None
    assert parse_qs(urlsplit(telegram_destination).query) == expected_attribution
    assert parse_qs(urlsplit(max_destination).query) == {
        "to": ["max"],
        **expected_attribution,
    }
    assert "ignored" not in telegram.text
    assert telegram.content != max_qr.content
    assert client.get("/preview/direct-intensive/qr/unknown").status_code == 404


def test_direct_intensive_dynamic_qr_handles_oversized_attribution() -> None:
    query = "&".join(
        [f"utm_custom_{index}={'x' * 500}" for index in range(10)]
        + ["yclid=priority-click"]
    )

    response = client.get(f"/preview/direct-intensive/qr/telegram?{query}")

    assert response.status_code == 200
    ET.fromstring(response.content)
    assert "yclid=priority-click" in response.text


def test_direct_intensive_preview_uses_one_responsive_content_grid() -> None:
    response = client.get("/preview/direct-intensive")

    assert "--edb-content-max:650px" in response.text
    assert "--edb-page-gutter:clamp(16px,4.16vw,32px)" in response.text
    assert "calc(100% - var(--edb-page-gutter) - var(--edb-page-gutter))" in response.text
    assert ".edb-di-actions{display:grid;width:min(calc(100% - 16px),520px)" in response.text
    assert ".edb-di-sticky-actions{display:none}" in response.text
    assert "@media (max-width:899px)" in response.text
    assert ".edb-di-actions--inline{display:none}" in response.text
    assert "position:fixed" in response.text
    assert "padding-bottom:calc(70px + env(safe-area-inset-bottom))" in response.text
    assert "font-size:clamp(15.8px,5.3vw,32px)" in response.text
    assert 'class="edb-di-button-note"' in response.text
    assert ".edb-di-qr{display:none" in response.text
    assert "@media (min-width:900px)" in response.text
    assert ".edb-di-qr{display:block" in response.text


def test_direct_intensive_preview_has_desktop_only_qr_selector() -> None:
    response = client.get("/preview/direct-intensive")

    assert 'role="listbox"' in response.text
    assert 'role="option"' in response.text
    assert 'aria-selected="true"' in response.text
    assert "direct-intensive-${kind}-qr.svg" in response.text
    assert 'aria-hidden="${selected?\'true\':\'false\'}"' in response.text
    assert "Нажмите, чтобы показать этот QR-код" in response.text
    assert "Если на компьютере нет мессенджера, отсканируйте QR-код телефоном." in response.text
    assert "filter:blur(4px) grayscale(1) contrast(.72)" in response.text
    assert "background:rgba(244,250,254,.36)" in response.text
    assert "font:800 20px/1.25" in response.text
    assert ".edb-di-item{padding:15px 17px 15px 56px}" in response.text
    assert "desktopQr.addEventListener('change',trackQrVisibility)" in response.text
    assert "if(option.getAttribute('aria-selected')==='true')return" in response.text
    assert "emit(CONTENT.analytics.qrShownEvent,{channel:option.dataset.edbQr})" in response.text


def test_direct_intensive_preview_has_one_accepted_visual_variant() -> None:
    response = client.get("/preview/direct-intensive")

    assert "FONT_VARIANTS" not in response.text
    assert "DESIGN_VARIANTS" not in response.text
    assert "data-font-variant" not in response.text
    assert "data-design-variant" not in response.text


def test_main_site_serves_the_accepted_homepage_directly_with_public_pricing():
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 200
    assert "location" not in response.headers
    assert "x-robots-tag" not in response.headers
    assert '<meta name="robots" content="noindex,nofollow">' not in response.text
    assert 'rel="canonical" href="https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/"' in response.text
    assert 'data-pricing-endpoint="/api/pricing/site"' in response.text
    assert 'data-pricing-endpoint="/api/pricing/site/preview"' not in response.text
    assert 'https://app.edabalans.ru/' not in response.text


def test_homepage_navigation_links_directly_to_blog_on_desktop_and_menu():
    response = client.get('/')
    assert response.status_code == 200
    html = response.text
    menu = html.split('class="site-menu-quick-links"', 1)[1].split('class="site-menu-outline-title"', 1)[0]
    assert 'href="/blog">Блог</a>' in menu
    assert 'href="/blog/author/sergey-vorontsov">Об авторе</a>' not in menu
    assert 'class="desktop-header"' in html
    assert html.count('data-site-menu-toggle') >= 1
    assert 'href="#method-proof">О моём подходе</a>' in html
    assert 'href="#voice-reviews">Голосовые отзывы</a>' in html
