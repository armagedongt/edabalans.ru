"""Git-backed public blog catalogue, Markdown rendering and view helpers."""
from __future__ import annotations

from app.site_links import relative_site_html, public_site_origin

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from html import escape, unescape
import json
import os
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from app.article_markup import article_plain_text, markdown_to_article_html, safe_href
from app.public_cta_catalog import public_cta


BLOG_CATEGORIES = (
    "Похудение",
    "Пищевые привычки",
    "Калории",
    "Тренировки",
    "Качество питания",
    "Личное",
    "Ну, типа... ЗОЖ",
)
SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
RESERVED_BLOG_SLUGS = frozenset({
    "author", "media", "assets", "reader", "sitemap.xml", "robots.txt",
    "fonts", "favicon-tests", "drafts", "articles", "admin", "api",
})
BLOG_PUBLIC_ORIGIN: str = (os.getenv("BLOG_PUBLIC_ORIGIN") or public_site_origin()).rstrip("/")
BLOG_PUBLIC_PATH = "/blog"
BLOG_PUBLIC_URL = BLOG_PUBLIC_ORIGIN + BLOG_PUBLIC_PATH


@dataclass(frozen=True)
class BlogHero:
    file: str
    alt: str
    provenance: str
    fit: str = "cover"
    show: bool = True


@dataclass(frozen=True)
class BlogInlineRelated:
    source_id: str
    before_heading: str


@dataclass(frozen=True)
class BlogArticle:
    source_id: str
    slug: str
    title: str
    excerpt: str
    category: str
    body_file: str
    hero: BlogHero
    card: BlogHero
    related_source_ids: tuple[str, ...]
    cta: str
    status: str
    media: tuple[str, ...]
    document_key: str = ""
    original_published_at: str | None = None
    blog_published_at: str | None = None
    inline_related: BlogInlineRelated | None = None
    subscription_before_heading: str | None = None


@dataclass(frozen=True)
class BlogCatalog:
    articles: tuple[BlogArticle, ...]
    content_dir: Path
    inline_related_pool_source_ids: tuple[str, ...] | None = None

    @property
    def published(self) -> tuple[BlogArticle, ...]:
        return tuple(article for article in self.articles if article.status == "published")

    def by_slug(self, slug: str) -> BlogArticle | None:
        return next((article for article in self.published if article.slug == slug), None)

    def by_document_key(self, key: str) -> BlogArticle | None:
        return next((article for article in self.published if article.document_key == key), None)

    def by_source_id(self, source_id: str) -> BlogArticle | None:
        return next((article for article in self.published if article.source_id == source_id), None)

    @property
    def allowed_media(self) -> frozenset[str]:
        names: set[str] = set()
        for article in self.published:
            names.add(article.hero.file)
            names.add(article.card.file)
            names.update(article.media)
        return frozenset(names)


def default_content_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "content" / "blog"


def _required_text(raw: dict, key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"blog article field {key} must be a non-empty string")
    return value.strip()


def parse_blog_metadata(markdown: str) -> tuple[dict[str, str], str]:
    """Allowlisted plain editorial fields, not arbitrary YAML execution."""
    if not markdown.startswith("---\n") and not markdown.startswith("---\r\n"):
        return {}, markdown
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", markdown, re.DOTALL)
    if match is None:
        raise HTTPException(422, "Не закрыт блок metadata в начале Markdown")
    fields = [line for line in match[1].splitlines() if line.strip()]
    metadata: dict[str, str] = {}
    limits = {"description": 500, "seo_title": 200, "telegram_post_url": 200, "telegram_discussion_url": 200}
    if not fields:
        raise HTTPException(422, "Блок metadata не может быть пустым")
    for line in fields:
        key, separator, value = line.partition(":")
        if not separator or key not in limits or key in metadata:
            raise HTTPException(422, "Поддерживаются только уникальные description, seo_title, telegram_post_url и telegram_discussion_url")
        value = value.strip()
        if value.startswith('"'):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise HTTPException(422, f"{key}: проверьте кавычки JSON") from exc
        if not isinstance(value, str) or not value.strip() or len(value) > limits[key] or any(ord(char) < 32 for char in value):
            raise HTTPException(422, f"{key} должен быть одной непустой строкой до {limits[key]} символов")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise HTTPException(422, f"{key}: некорректные символы Unicode") from exc
        metadata[key] = value.strip()
    post = metadata.get("telegram_post_url")
    discussion = metadata.get("telegram_discussion_url")
    if post is not None and re.fullmatch(r"https://t\.me/Fitness_Talks/[1-9][0-9]*", post) is None:
        raise HTTPException(422, "telegram_post_url: нужна точная ссылка на пост канала Fitness_Talks")
    if discussion is not None and (post is None or re.fullmatch(re.escape(post) + r"\?comment=[1-9][0-9]*", discussion) is None):
        raise HTTPException(422, "telegram_discussion_url: нужна ссылка на обсуждение того же поста")
    return metadata, markdown[match.end():]


def insert_telegram_origin(rendered: str, metadata: dict[str, str]) -> str:
    """A confirmed full channel source replaces subscription invitations, not the CTA."""
    post = metadata.get("telegram_post_url")
    if post is None:
        return rendered
    discussion = metadata.get("telegram_discussion_url")
    discussion_link = (
        f'<a href="{escape(discussion, quote=True)}" target="_blank" rel="noopener">Обсудить</a>'
        if discussion else ""
    )
    plaque = (
        '<aside class="reader-telegram-source" data-channel-origin="telegram">'
        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m22 2-7 20-4-9-9-4Z"/>'
        '<path d="m22 2-11 11"/></svg><div>'
        f'<a class="reader-source-title" href="{escape(post, quote=True)}" target="_blank" rel="noopener">'
        '<strong>Это пост из моего Telegram-канала</strong></a>'
        f'<div class="reader-source-actions">{discussion_link}'
        '<a href="https://t.me/Fitness_Talks" target="_blank" rel="noopener">'
        'Читать более короткие посты →</a></div></div></aside>'
    )
    cta = rendered.find('<section class="blog-cta ')
    return rendered[:cta] + plaque + rendered[cta:] if cta >= 0 else rendered + plaque


def split_blog_metadata(markdown: str) -> tuple[str | None, str]:
    metadata, body = parse_blog_metadata(markdown)
    return metadata.get("description"), body


def blog_seo_title(markdown: str, title: str) -> str:
    metadata, _ = parse_blog_metadata(markdown)
    return metadata.get("seo_title", title)


@lru_cache(maxsize=128)
def blog_description(markdown: str) -> str:
    explicit, body = split_blog_metadata(markdown)
    if explicit is not None:
        return explicit
    html = markdown_to_article_html(body, component_renderer=lambda *_: "")
    paragraphs = re.findall(r"<(?:p|blockquote|li)>(.*?)</(?:p|blockquote|li)>", html, re.DOTALL)
    # The renderer has sanitized these paragraphs; inline tags do not add spaces.
    text = " ".join(
        " ".join(unescape(re.sub(r"<[^>]+>", "", p.replace("<br>", " "))).split())
        for p in paragraphs
    )
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    opening = " ".join(sentences[:2]).strip()
    if len(opening) > 300:
        opening = opening[:297].rsplit(" ", 1)[0].rstrip() + "…"
    return opening


def load_blog_catalog(content_dir: Path | None = None) -> BlogCatalog:
    root = (content_dir or default_content_dir()).resolve()
    payload = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if payload.get("version") != 1 or not isinstance(payload.get("articles"), list):
        raise ValueError("blog manifest version 1 with articles list is required")

    articles: list[BlogArticle] = []
    for raw in payload["articles"]:
        if not isinstance(raw, dict):
            raise ValueError("blog article entry must be an object")
        source_id = _required_text(raw, "source_id")
        slug = _required_text(raw, "slug")
        title = _required_text(raw, "title")
        excerpt = _required_text(raw, "excerpt")
        category = _required_text(raw, "category")
        body_file = _required_text(raw, "body_file")
        if not _safe_relative_file(body_file) or not (root / "articles" / body_file).is_file():
            raise ValueError(f"missing blog body: {body_file}")
        cta = _required_text(raw, "cta")
        status = _required_text(raw, "status")
        hero_raw = raw.get("hero")
        if not isinstance(hero_raw, dict):
            raise ValueError(f"blog article {source_id} must have hero metadata")
        hero_show = hero_raw.get("show", True)
        if not isinstance(hero_show, bool):
            raise ValueError(f"blog article {source_id} hero.show must be a boolean")
        hero = BlogHero(
            file=_required_text(hero_raw, "file"),
            alt=_required_text(hero_raw, "alt"),
            provenance=_required_text(hero_raw, "provenance"),
            show=hero_show,
        )
        card_raw = raw.get("card")
        if not isinstance(card_raw, dict):
            raise ValueError(f"blog article {source_id} must have card metadata")
        card = BlogHero(
            file=_required_text(card_raw, "file"),
            alt=_required_text(card_raw, "alt"),
            provenance=_required_text(card_raw, "provenance"),
            fit=str(card_raw.get("fit") or "cover"),
        )
        related_raw = raw.get("related_source_ids")
        media_raw = raw.get("media", [])
        if not isinstance(related_raw, list) or not all(isinstance(item, str) for item in related_raw):
            raise ValueError(f"blog article {source_id} related_source_ids must be a string list")
        if not isinstance(media_raw, list) or not all(isinstance(item, str) for item in media_raw):
            raise ValueError(f"blog article {source_id} media must be a string list")
        inline_raw = raw.get("inline_related")
        inline_related = None
        if inline_raw is not None:
            if not isinstance(inline_raw, dict) or set(inline_raw) != {"source_id", "before_heading"}:
                raise ValueError(f"blog article {source_id} inline_related must be one source_id/before_heading object")
            inline_related = BlogInlineRelated(_required_text(inline_raw, "source_id"), _required_text(inline_raw, "before_heading"))
        article = BlogArticle(
            source_id=source_id,
            slug=slug,
            document_key=_required_text(raw, "document_key") if "document_key" in raw else slug,
            title=title,
            excerpt=blog_description((root / "articles" / body_file).read_text(encoding="utf-8")),
            category=category,
            body_file=body_file,
            hero=hero,
            card=card,
            related_source_ids=tuple(related_raw),
            cta=cta,
            status=status,
            media=tuple(media_raw),
            original_published_at=(raw.get("source_provenance") or {}).get("original_published_at"),
            blog_published_at=raw.get("blog_published_at"),
            inline_related=inline_related,
            subscription_before_heading=(
                _required_text(raw, "subscription_before_heading")
                if raw.get("subscription_before_heading") is not None else None
            ),
        )
        articles.append(article)

    pool = payload.get("inline_related_pool_source_ids")
    if "inline_related_pool_source_ids" in payload and (
        not isinstance(pool, list)
        or not all(isinstance(item, str) and item.strip() == item and item for item in pool)
    ):
        raise ValueError("blog inline related pool must be a source_id string list")
    catalog = BlogCatalog(tuple(articles), root, tuple(pool) if pool is not None else None)
    validate_blog_catalog(catalog)
    return catalog


def _safe_relative_file(value: str) -> bool:
    candidate = Path(value)
    return bool(value) and not candidate.is_absolute() and ".." not in candidate.parts and "\\" not in value


@lru_cache(maxsize=128)
def _validate_published_components(body: str, cta: str, source_id: str, cta_html: str) -> None:
    component_count = 0

    def validate_component(name: str, arguments: list[str]) -> str:
        nonlocal component_count
        if name != "blog_cta" or arguments != [cta]:
            raise HTTPException(422, "Article component does not match its manifest CTA")
        component_count += 1
        return cta_html

    try:
        markdown_to_article_html(body, component_renderer=validate_component)
    except HTTPException as exc:
        raise ValueError(
            f"published blog article {source_id} has an invalid directive: {exc.detail}"
        ) from exc
    if component_count != 1:
        raise ValueError(
            f"published blog article {source_id} must contain exactly one CTA directive"
        )


def validate_blog_catalog(catalog: BlogCatalog) -> None:
    source_ids = [article.source_id for article in catalog.articles]
    slugs = [article.slug for article in catalog.articles]
    if len(source_ids) != len(set(source_ids)):
        raise ValueError("blog source_id values must be unique")
    if len(slugs) != len(set(slugs)):
        raise ValueError("blog slugs must be unique")
    document_keys = [article.document_key for article in catalog.articles]
    if len(document_keys) != len(set(document_keys)):
        raise ValueError("blog document keys must be unique")
    published_ids = {article.source_id for article in catalog.published}
    pool = catalog.inline_related_pool_source_ids
    if pool is not None:
        if len(pool) != len(set(pool)) or set(pool) - published_ids:
            raise ValueError("blog inline related pool must contain unique published targets")

    for article in catalog.articles:
        for timestamp in (article.original_published_at, article.blog_published_at):
            if timestamp is not None:
                date = datetime.fromisoformat(timestamp)
                if date.tzinfo is None:
                    raise ValueError(f"blog publication timestamp requires timezone: {article.source_id}")
        if not SLUG_RE.fullmatch(article.slug) or article.slug in RESERVED_BLOG_SLUGS:
            raise ValueError(f"invalid blog slug: {article.slug}")
        if not SLUG_RE.fullmatch(article.document_key):
            raise ValueError(f"invalid blog document key: {article.document_key}")
        if article.category not in BLOG_CATEGORIES:
            raise ValueError(f"unknown blog category: {article.category}")
        if article.status not in {"draft", "published"}:
            raise ValueError(f"unknown blog status: {article.status}")
        if article.card.fit not in {"cover", "contain"}:
            raise ValueError(f"unknown blog card fit: {article.card.fit}")
        if public_cta(article.cta) is None:
            raise ValueError(f"unknown public CTA: {article.cta}")
        if not _safe_relative_file(article.body_file) or not (catalog.content_dir / "articles" / article.body_file).is_file():
            raise ValueError(f"missing blog body: {article.body_file}")
        body = (catalog.content_dir / "articles" / article.body_file).read_text(encoding="utf-8")
        _, body = split_blog_metadata(body)
        declared_media = (article.hero.file, article.card.file, *article.media)
        for media_file in declared_media:
            if not _safe_relative_file(media_file) or not (catalog.content_dir / "media" / media_file).is_file():
                raise ValueError(f"missing blog media: {media_file}")
        if article.status == "published":
            if "placeholder" in body.casefold() or "temporary development" in body.casefold():
                raise ValueError(f"published blog article {article.source_id} contains placeholder copy")
            if re.search(r"!\[[^\]]*\]\(https?://", body):
                raise ValueError(f"published blog article {article.source_id} hotlinks an external image")
            if re.search(r"<\s*/?\s*[A-Za-z][^>]*>", body):
                raise ValueError(f"published blog article {article.source_id} contains forbidden HTML")
            _validate_published_components(
                body, article.cta, article.source_id,
                render_blog_component("blog_cta", [article.cta]),
            )
            referenced_media = set(re.findall(r"!\[[^\]]*\]\(/blog/media/([^)]+)\)", body))
            undeclared_media = referenced_media - set(declared_media)
            if undeclared_media:
                raise ValueError(
                    f"published blog article {article.source_id} uses undeclared media: {sorted(undeclared_media)}"
                )
            if len(article.related_source_ids) != 3 or len(set(article.related_source_ids)) != 3:
                raise ValueError(f"published blog article {article.source_id} must have three unique related items")
            if article.source_id in article.related_source_ids:
                raise ValueError(f"blog article {article.source_id} cannot relate to itself")
            unknown = set(article.related_source_ids) - published_ids
            if unknown:
                raise ValueError(f"blog article {article.source_id} links unpublished or unknown related items: {sorted(unknown)}")
            if article.inline_related is not None:
                target = article.inline_related.source_id
                if target == article.source_id or target not in published_ids:
                    raise ValueError(f"blog article {article.source_id} has an invalid inline related target")
                if pool is not None and target not in pool:
                    raise ValueError(f"blog article {article.source_id} inline related target is outside curated pool")


def render_blog_component(name: str, arguments: list[str], *, masterclass_name: str | None = None) -> str:
    if name != "blog_cta" or len(arguments) != 1:
        raise HTTPException(422, "Компонент блога принимает один ключ CTA")
    cta = public_cta(arguments[0])
    if cta is None or not safe_href(cta.destination):
        raise HTTPException(422, "Неизвестный или небезопасный CTA блога")
    destination = cta.destination
    target, own = urlsplit(destination), urlsplit(BLOG_PUBLIC_ORIGIN)
    if (target.scheme == own.scheme and target.port == own.port
            and (target.hostname or "").encode("idna") == (own.hostname or "").encode("idna")):
        destination = urlunsplit(("", "", target.path or "/", target.query, target.fragment))
    return (
        f'<section class="blog-cta blog-cta-{escape(cta.key)}" data-component="blog-cta">'
        f'<span class="blog-cta-eyebrow">{escape(cta.eyebrow)}</span>'
        f'<h3>{escape(masterclass_name if cta.key == "masterclass" and masterclass_name else cta.title)}</h3><p>{escape(cta.copy)}</p>'
        f'<a href="{escape(destination, quote=True)}" data-tracking-key="{escape(cta.tracking_key, quote=True)}">'
        f'{escape(cta.button_label)}</a></section>'
    )


def _heading_anchor(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold().replace("_", "-")
    slug = re.sub(r"[^\w]+", "-", normalized, flags=re.UNICODE).strip("-")
    return slug or "section"


def add_heading_anchors(rendered: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    used: dict[str, int] = {}
    toc: list[tuple[str, str]] = []

    def replace(match: re.Match[str]) -> str:
        level, body = match.groups()
        title = " ".join(article_plain_text(body).split())
        base = _heading_anchor(title)
        used[base] = used.get(base, 0) + 1
        anchor = base if used[base] == 1 else f"{base}-{used[base]}"
        if level == "2":
            toc.append((anchor, title))
        return f'<h{level} id="{escape(anchor, quote=True)}">{body}</h{level}>'

    with_anchors = re.sub(r"<h([23])>(.*?)</h\1>", replace, rendered, flags=re.DOTALL)
    return with_anchors, tuple(toc)


def render_article_body(catalog: BlogCatalog, article: BlogArticle, *, masterclass_name: str | None = None) -> tuple[str, tuple[tuple[str, str], ...]]:
    source = (catalog.content_dir / "articles" / article.body_file).read_text(encoding="utf-8")
    metadata, source = parse_blog_metadata(source)
    rendered = markdown_to_article_html(source, component_renderer=lambda name, args: render_blog_component(name, args, masterclass_name=masterclass_name))
    rendered = insert_telegram_origin(rendered, metadata)
    return add_heading_anchors(rewrite_blog_links(rendered, catalog))


TILDA_BLOG_ALIASES = {
    "/jpn": "11927800",
    "/starts": "11401696",
    "/30-rastenij": "tilda-49745867",
    "/blits": "tilda-49734795",
    "/vzveshivania": "tilda-67280331",
    "/skorost_pohudeniya": "13277231",
}
ARCHIVED_BLOG_SUCCESSORS = {
    "tri-oshibki-pohudeniya": "d1baceb9e2b6b72013b6",
    "tri-oshibki-v-nachale-pohudeniya": "d1baceb9e2b6b72013b6",
}
TILDA_FEED_ALIASES = {
    "fpvaefo9e1-kak-formiruyutsya-privichki-i-pravilo-1": "habits-formation-and-one-percent",
    "amkbo7kgg1-zachem-nuzhni-trenirovki-krome-pohudeni": "amkbo7kgg1",
    "hbfozma3y1-pravilo-30-ti-rastenii": "tilda-49745867",
    "x5ykn0tjc1-tri-glavnie-oshibki-v-nachale-pohudeniy": "d1baceb9e2b6b72013b6",
}


def public_blog_aliases(catalog: BlogCatalog) -> dict[str, str]:
    paths = {}
    for article in catalog.published:
        for key in {article.slug, article.document_key}:
            for prefix in ("/articles/", "/blog/articles/", "/blog/"):
                paths[prefix + key] = BLOG_PUBLIC_PATH + "/" + article.slug
    for key, source_id in ARCHIVED_BLOG_SUCCESSORS.items():
        article = catalog.by_source_id(source_id)
        if article:
            for prefix in ("/articles/", "/blog/articles/", "/blog/"):
                paths[prefix + key] = BLOG_PUBLIC_PATH + "/" + article.slug
    for path, source_id in TILDA_BLOG_ALIASES.items():
        article = catalog.by_source_id(source_id)
        if article:
            paths[path] = BLOG_PUBLIC_PATH + "/" + article.slug
    for slug, source_id in TILDA_FEED_ALIASES.items():
        article = catalog.by_source_id(source_id)
        if article:
            for prefix in ("/intensiv/tpost/", "/intensiv_old/tpost/"):
                paths[prefix + slug] = BLOG_PUBLIC_PATH + "/" + article.slug
    return paths


def rewrite_blog_links(rendered: str, catalog: BlogCatalog) -> str:
    """Resolve links inside saved text without changing immutable body revisions."""
    paths = public_blog_aliases(catalog)
    public_host = urlsplit(BLOG_PUBLIC_ORIGIN).hostname
    hosts = {public_host, "edabalans.ru", "blog." + public_host}

    def replace_link(match):
        value = urlsplit(unescape(match[1]))
        host = value.hostname.encode("idna").decode() if value.hostname else None
        if value.netloc and host not in hosts:
            return match.group(0)
        path = paths.get(value.path)
        if path is None:
            return match.group(0)
        target = urlunsplit(("", "", path, value.query, value.fragment))
        return 'href="' + escape(target, quote=True) + '"'

    return relative_site_html(re.sub(r'href="([^"]*)"', replace_link, rendered))


def card_html(
    article: BlogArticle,
    *,
    heading_level: int = 2,
    card_file: str | None = None,
    card_fit: str | None = None,
) -> str:
    if heading_level not in {2, 3}:
        raise ValueError("blog card heading level must be 2 or 3")
    selected_file = card_file or article.card.file
    selected_fit = card_fit or article.card.fit
    if selected_fit not in {"cover", "contain"}:
        raise ValueError("blog card fit must be cover or contain")
    fit_class = " card-image--contain" if selected_fit == "contain" else ""
    selected_alt = (
        article.card.alt
        if selected_file == article.card.file
        else article.hero.alt
        if selected_file == article.hero.file
        else article.title
    )
    return (
        f'<article class="article-card" data-category="{escape(article.category, quote=True)}">'
        f'<a class="card-link" href="{BLOG_PUBLIC_PATH}/{escape(article.slug, quote=True)}">'
        '<div class="card-visual">'
        f'<img class="card-image{fit_class}" src="/blog/media/{escape(selected_file, quote=True)}" '
        f'alt="{escape(selected_alt, quote=True)}" loading="lazy" decoding="async"></div>'
        f'<div class="card-body"><span class="card-tag">{escape(article.category)}</span>'
        f'<h{heading_level} class="card-title">{escape(article.title)}</h{heading_level}>'
        f'<p class="card-copy">{escape(article.excerpt)}</p></div></a></article>'
    )


def related_cards_html(
    catalog: BlogCatalog,
    article: BlogArticle,
    *,
    card_overrides: dict[str, tuple[str, str]] | None = None,
) -> str:
    related = [catalog.by_source_id(source_id) for source_id in article.related_source_ids]
    if any(item is None for item in related):
        raise ValueError(f"blog article {article.source_id} has unresolved related items")
    overrides = card_overrides or {}
    return "".join(
        card_html(
            item,
            heading_level=3,
            card_file=overrides.get(item.slug, (item.card.file, item.card.fit))[0],
            card_fit=overrides.get(item.slug, (item.card.file, item.card.fit))[1],
        )
        for item in related
        if item is not None
    )


def insert_inline_related(catalog: BlogCatalog, article: BlogArticle, body: str) -> str:
    slot = article.inline_related
    if slot is None:
        return body
    target = catalog.by_source_id(slot.source_id)
    heading = '<h2 id="' + escape(slot.before_heading, quote=True) + '">'
    if target is None or target.source_id == article.source_id or heading not in body:
        return body
    # A changed API heading invalidates placement; never relocate by scroll percentage.
    offset = body.index(heading)
    card = (f'<aside class="reader-related"><a href="{BLOG_PUBLIC_PATH}/{escape(target.slug, quote=True)}">'
            '<small><span class="reader-related-arrow" aria-hidden="true">↗</span> Читайте также</small>'
            f'<strong>{escape(target.title)}</strong><span>{escape(target.excerpt)}</span></a></aside>')
    return body[:offset] + card + body[offset:]


def toc_html(toc: tuple[tuple[str, str], ...], *, mobile: bool) -> str:
    if len(toc) < 3:
        return ""
    items = "".join(f'<li><a href="#{escape(anchor, quote=True)}">{escape(title)}</a></li>' for anchor, title in toc)
    if mobile:
        return (
            '<details class="toc-mobile"><summary>Содержание</summary>'
            f'<nav aria-label="Содержание"><strong>В этом материале</strong><ol>{items}</ol></nav></details>'
        )
    return (
        '<aside class="toc-dock"><button class="toc-button" type="button" aria-expanded="false" '
        'aria-controls="article-toc">Содержание</button>'
        f'<nav class="toc-popover" id="article-toc" aria-label="Содержание" hidden>'
        f'<strong>В этом материале</strong><ol>{items}</ol></nav></aside>'
    )
