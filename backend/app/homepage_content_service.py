from __future__ import annotations

from app.site_links import HOMEPAGE_OFFER_SOURCE, relative_site_html

import hashlib
import json
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.article_markup import inline_markdown, safe_href, safe_image_src, canonical_image_src, PUBLIC_IMAGE_ORIGIN
from app.managed_documents import active_document, ensure_seed_document, publish_document
from app.models import ManagedDocumentVersion
from app.public_site_content_service import render_reader_subscription


ROOT = Path(__file__).resolve().parents[2]
CONTENT_ROOT = ROOT / "content" / "public-site" / "homepage"
DOCUMENT_TYPE = "public-site-homepage"
DOCUMENT_KEY = "homepage"
SCHEMA_VERSION = 1
KEY = r"[a-z0-9][a-z0-9.-]*"
SOURCE_SLOT = re.compile(rf"<!-- homepage:({KEY}) -->\n([\s\S]*?)\n<!-- /homepage:\1 -->")
IMAGE_SLOT = re.compile(rf"<!-- homepage-image:({KEY}) -->\n([^\n]+)\n<!-- /homepage-image:\1 -->")
TEMPLATE_SLOT = re.compile(rf"<!-- homepage-slot:({KEY}) -->")
INLINE_COMPONENT = re.compile(r"homepage_inline\(([a-z0-9-]+)\)")
RAW_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
ENTITY = re.compile(r"&(?:#[0-9]+|#x[0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]+);")


def definitions() -> tuple[list[dict], str]:
    mapping = json.loads((CONTENT_ROOT / "block-map.json").read_text(encoding="utf-8"))
    slots = mapping["textSlots"]
    # New fields with release defaults can render before the active editorial revision is updated.
    required = []
    for slot in slots:
        if slot.get("seedDefault"):
            continue
        contract = {k: v for k, v in slot.items() if k not in ("previousDefault", "previousComponents")}
        if "previousComponents" in slot:
            contract["inlineComponents"] = slot["previousComponents"]
        required.append(contract)
    digest = hashlib.sha256(json.dumps(required, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return [slot for slot in slots if slot["key"] not in mapping.get("sharedSlots", {})], digest


def without_shared_slots(markdown: str) -> str:
    mapping = json.loads((CONTENT_ROOT / "block-map.json").read_text(encoding="utf-8"))
    shared = mapping.get("sharedSlots", {})
    return SOURCE_SLOT.sub(lambda match: "" if match[1] in shared else match[0], markdown)


def image_definitions() -> list[dict]:
    return json.loads((CONTENT_ROOT / "block-map.json").read_text(encoding="utf-8")).get("imageSlots", [])


def source_with_images(markdown: str) -> str:
    if IMAGE_SLOT.search(markdown):
        return markdown
    lines = [markdown.rstrip(), "", "## Фотографии существующих блоков", ""]
    for slot in image_definitions():
        src = slot["originalSrc"]
        if src.startswith("/"):
            src = PUBLIC_IMAGE_ORIGIN + src
        lines.extend([f"<!-- homepage-image:{slot['key']} -->",
                      f"![{slot['alt']}]({src})", f"<!-- /homepage-image:{slot['key']} -->", ""])
    return "\n".join(lines)


class InlineValidator(HTMLParser):
    """The homepage keeps its original inline vocabulary, never a second layout."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in {"strong", "em", "del", "mark", "small", "span", "a", "br"}:
            raise HTTPException(422, "В тексте главной разрешена только строчная разметка")
        attributes = dict(attrs)
        if tag == "a" and not safe_href(attributes.get("href") or ""):
            raise HTTPException(422, "Недопустимая ссылка в тексте главной")
        if tag != "br":
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag != "br":
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            raise HTTPException(422, "Незакрытая строчная разметка в тексте главной")


def compile_inline(source: str, definition: dict) -> str:
    protected: list[str] = []

    def protect(value: str) -> str:
        protected.append(value)
        return f"\x00{len(protected) - 1}\x00"

    components = definition.get("inlineComponents", {})
    component_names = INLINE_COMPONENT.findall(source)
    if sorted(component_names) != sorted(components):
        raise HTTPException(422, f"Сохраните встроенные элементы поля {definition['key']}")
    source = INLINE_COMPONENT.sub(lambda match: protect(match.group(0)), source)
    if RAW_TAG.findall(source) != definition["requiredMarkup"]:
        raise HTTPException(422, f"Сохраните оформление поля {definition['key']}; структуру меняют через Codex")

    def protect_tag(match: re.Match[str]) -> str:
        if match.group(0) not in definition["requiredMarkup"]:
            raise HTTPException(422, "Произвольный HTML в тексте главной запрещён")
        return protect(match.group(0))

    source = RAW_TAG.sub(protect_tag, source)
    if re.search(r"<\s*[!/a-zA-Z]|-->|homepage_inline\(", source):
        raise HTTPException(422, "Некорректная вставка в тексте главной")
    # Preserve original entities and literal quotation marks byte for byte.
    source = ENTITY.sub(lambda match: protect(match.group(0)), source)
    try:
        rendered = inline_markdown(source)
        # Original text-node quotes stay literal; generated href attributes stay escaped.
        rendered = re.sub(r"(<[^>]*>)|([^<]+)", lambda match: match.group(1) or
                          match.group(2).replace("&quot;", '"').replace("&#x27;", "'"), rendered)
    except ValueError as exc:
        raise HTTPException(422, "Некорректная ссылка в тексте главной") from exc
    for index, value in enumerate(protected):
        rendered = rendered.replace(f"\x00{index}\x00", value)
    validator = InlineValidator()
    # Locked buttons belong to the template, not to the editable HTML vocabulary.
    validator.feed(INLINE_COMPONENT.sub("", rendered))
    validator.close()
    if validator.stack:
        raise HTTPException(422, "Незакрытая строчная разметка в тексте главной")
    return INLINE_COMPONENT.sub(lambda match: components[match.group(1)], rendered)


def compile_homepage(markdown: str) -> dict:
    if not markdown.strip() or len(markdown.encode("utf-8")) > 500_000 or "\x00" in markdown:
        raise HTTPException(422, "Некорректный Markdown главной")
    markdown = without_shared_slots(markdown)
    slots, schema_hash = definitions()
    known = {item["key"]: item for item in slots}
    fragments: dict[str, str] = {}
    for match in SOURCE_SLOT.finditer(markdown.replace("\r", "")):
        key, source = match.groups()
        if key not in known or key in fragments or not source.strip():
            raise HTTPException(422, "Неизвестное, повторяющееся или пустое поле главной")
        fragments[key] = compile_inline(source, known[key])
    remainder = SOURCE_SLOT.sub("", markdown.replace("\r", ""))
    images = {}
    image_slots = {slot["key"]: slot for slot in image_definitions()}
    for match in IMAGE_SLOT.finditer(remainder):
        key, content = match.groups()
        image = re.fullmatch(r"!\[(.*?)\]\((https://[^\s)]+|/(?!/)[^\s)]+)\)", content)
        if key not in image_slots or key in images or image is None or not safe_image_src(image[2], allow_relative=True):
            raise HTTPException(422, "Некорректное поле фотографии главной")
        src = image[2]
        if src in {"https://edabalans.ru" + image_slots[key]["originalSrc"],
                   PUBLIC_IMAGE_ORIGIN + image_slots[key]["originalSrc"]}:
            src = image_slots[key]["originalSrc"]
        src = canonical_image_src(src)
        images[key] = {"src": src, "alt": image[1]}
    if images and set(images) != set(image_slots):
        raise HTTPException(422, "Сохраните все поля фотографий главной")
    remainder = IMAGE_SLOT.sub("", remainder)
    if any(line.strip() and not re.fullmatch(r"#{1,2} [^<>]+", line) for line in remainder.splitlines()):
        raise HTTPException(422, "Текст главной должен находиться внутри служебных полей")
    if any(key not in fragments and not slot.get("seedDefault") for key, slot in known.items()):
        raise HTTPException(422, "В Markdown главной отсутствуют обязательные поля")
    return {"schemaVersion": SCHEMA_VERSION, "schema_hash": schema_hash,
            "markdown": markdown.replace("\r", ""), "fragments": fragments, "images": images}


def active_homepage(db: Session) -> ManagedDocumentVersion:
    current = active_document(db, DOCUMENT_TYPE, DOCUMENT_KEY)
    if current is not None:
        return current
    return ensure_seed_document(db, document_type=DOCUMENT_TYPE, document_key=DOCUMENT_KEY,
                                schema_version=SCHEMA_VERSION,
                                payload=compile_homepage((CONTENT_ROOT / "homepage.md").read_text(encoding="utf-8")))


def missing_release_slots(slots: list[dict], fragments: dict) -> list[tuple[dict, str]]:
    missing = [slot for slot in slots if slot.get("seedDefault") and slot["key"] not in fragments]
    if not missing:
        return []
    seed = (CONTENT_ROOT / "homepage.md").read_text(encoding="utf-8")
    fields = {match[1]: match[2] for match in SOURCE_SLOT.finditer(seed)}
    return [(slot, fields[slot["key"]]) for slot in missing]


def release_defaults(slots: list[dict], payload: dict) -> tuple[str, dict]:
    """Apply approved defaults only to unedited fields of an older revision."""
    markdown = without_shared_slots(payload["markdown"])
    fragments = dict(payload["fragments"])
    previous = {slot["key"]: slot for slot in slots if "previousDefault" in slot}
    seed = (CONTENT_ROOT / "homepage.md").read_text(encoding="utf-8")
    fields = {match[1]: match[2] for match in SOURCE_SLOT.finditer(seed)}

    def replace(match: re.Match[str]) -> str:
        key, value = match.groups()
        slot = previous.get(key)
        if not slot or value != slot["previousDefault"]:
            return match[0]
        old = dict(slot)
        if "previousComponents" in slot:
            old["inlineComponents"] = slot["previousComponents"]
        if fragments.get(key) != compile_inline(value, old):
            return match[0]
        fragments[key] = compile_inline(fields[key], slot)
        return match[0].replace(value, fields[key], 1)

    return SOURCE_SLOT.sub(replace, markdown), fragments


def serialize_homepage(version: ManagedDocumentVersion) -> dict:
    slots, _ = definitions()
    markdown, _ = release_defaults(slots, version.payload)
    for slot, value in missing_release_slots(slots, version.payload["fragments"]):
        key = slot["key"]
        markdown = markdown.rstrip() + f"\n\n<!-- homepage:{key} -->\n{value}\n<!-- /homepage:{key} -->\n"
    return {"markdown": source_with_images(markdown), "version": version.version_no,
            "updated_at": version.created_at.isoformat(), "updated_by": version.created_by,
            "schema_hash": version.payload["schema_hash"]}


def publish_homepage(db: Session, *, markdown: str, expected_version: int, admin: str) -> ManagedDocumentVersion:
    active_homepage(db)
    from app.editorial_media import markdown_media
    markdown_media(db, "homepage", markdown)
    return publish_document(db, document_type=DOCUMENT_TYPE, document_key=DOCUMENT_KEY,
                            schema_version=SCHEMA_VERSION, payload=compile_homepage(markdown),
                            expected_version=expected_version, admin=admin)


def render_homepage(db: Session, template: str) -> str:
    document = active_homepage(db)
    slots, schema_hash = definitions()
    keys = TEMPLATE_SLOT.findall(template)
    if (document.payload["schema_hash"] != schema_hash or len(keys) != len(set(keys))
            or set(keys) != {slot["key"] for slot in slots}):
        raise HTTPException(503, "Редакционная карта главной не соответствует шаблону")
    _, fragments = release_defaults(slots, document.payload)
    for slot, value in missing_release_slots(slots, fragments):
        fragments[slot["key"]] = compile_inline(value, slot)
    approach_slot = "approach-article-link.aside-01"
    fragments[approach_slot] = fragments[approach_slot].replace(
        'href="https://похудение-это-есть.рф/intensive"',
        f'href="/intensive?utm_source=homepage&amp;utm_medium=internal&amp;utm_content={HOMEPAGE_OFFER_SOURCE}"',
    )
    template = TEMPLATE_SLOT.sub(lambda match: fragments[match.group(1)], template)
    if "{{READER_HOMEPAGE}}" in template:
        card = (Path(__file__).resolve().parent / "static/blog/reader-subscription.html").read_text(encoding="utf-8")
        reader = render_reader_subscription(db, card, popup=False)
        reader = reader.replace(
            "Познакомьтесь с моим подходом поближе — читайте статью-инструкцию в моем канале ",
            "Если хотите познакомиться с моим подходом поближе, читайте статью в моём канале ",
        )
        template = template.replace("{{READER_HOMEPAGE}}", reader)
    slots = {slot["originalSrc"]: slot for slot in image_definitions()}
    images = document.payload.get("images", {})
    def replace_image(match):
        tag = match[0]
        src = re.search(r'\bsrc="([^"]+)"', tag)
        if src is None or src[1] not in slots:
            return tag
        slot = slots[src[1]]
        value = images.get(slot["key"], {"src": slot["originalSrc"], "alt": slot["alt"]})
        value = {**value, "src": canonical_image_src(value["src"])}
        if value == {"src": slot["originalSrc"], "alt": slot["alt"]}:
            return tag
        tag = re.sub(r'\bsrc="[^"]*"', lambda _: 'src="'+escape(value["src"], quote=True)+'"', tag, count=1)
        return re.sub(r'\balt="[^"]*"', lambda _: 'alt="'+escape(value["alt"], quote=True)+'"', tag, count=1)
    return relative_site_html(re.sub(r"<img\b[^>]*>", replace_image, template))
