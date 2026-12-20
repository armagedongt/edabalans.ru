from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    ContentComment,
    ContentImportRun,
    ContentItem,
    ContentItemVersion,
    ContentLink,
    ContentMedia,
    ContentMetricSnapshot,
    ContentSource,
)


PARSER_VERSION = "pikabu-browser-v1"
TELEGRAM_PARSER_VERSION = "telegram-desktop-json-v1"
REFERENCE_DOMAINS = ("pubmed.ncbi.nlm.nih.gov", "doi.org", "jamanetwork.com")


def _has_owner_latest(db: Session, item: ContentItem) -> bool:
    if not item.latest_version_id:
        return False
    version = db.get(ContentItemVersion, item.latest_version_id)
    return bool(version and version.parser_version == "owner-edit-v1")


def decode_pikabu_redirect(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname and parsed.hostname.endswith("pikabu.ru"):
        target = parse_qs(parsed.query).get("u")
        if target:
            return target[0]
    return url


def classify_link(url: str) -> tuple[str, bool]:
    hostname = (urlparse(url).hostname or "").lower()
    if hostname in {"t.me", "telegram.me"}:
        return "telegram", False
    if hostname.endswith("pikabu.ru") and "/story/" in urlparse(url).path:
        return "internal_post", False
    if any(hostname == item or hostname.endswith(f".{item}") for item in REFERENCE_DOMAINS):
        return "reference", True
    return "other", False


def normalized_payload(raw: dict) -> dict:
    external_id = str(raw.get("external_id") or raw.get("story_id") or "").strip()
    canonical_url = str(raw.get("canonical_url") or "").strip()
    title = str(raw.get("title") or "").strip()
    text_content = str(raw.get("text") or raw.get("text_content") or "").strip()
    if not external_id or not canonical_url or not title or not text_content:
        raise ValueError("external_id, canonical_url, title and text are required")
    if f"_{external_id}" not in urlparse(canonical_url).path:
        raise ValueError("canonical_url does not match external_id")

    links = []
    for position, item in enumerate(raw.get("links") or []):
        wrapped = str(item.get("wrapped_url") or item.get("wrapped") or item.get("url") or "")
        if not wrapped:
            continue
        target = decode_pikabu_redirect(str(item.get("target_url") or item.get("final") or wrapped))
        link_type, ignored = classify_link(target)
        links.append(
            {
                "visible_text": str(item.get("text") or "").strip() or None,
                "wrapped_url": wrapped,
                "target_url": target,
                "domain": (urlparse(target).hostname or "").lower() or None,
                "link_type": link_type,
                "is_cta": bool(item.get("is_cta")),
                "ignored_for_generation": ignored,
                "position": position,
            }
        )

    media = []
    for position, item in enumerate(raw.get("media") or []):
        source_url = str(item.get("source_url") or item.get("url") or "").strip()
        if not source_url:
            continue
        media.append(
            {
                "media_type": str(item.get("media_type") or item.get("type") or "other"),
                "source_url": source_url,
                "preview_url": item.get("preview_url"),
                "position": position,
                "metadata_json": item.get("metadata") or {},
            }
        )

    blocks = raw.get("blocks") or []
    published_at = raw.get("published_at")
    if isinstance(published_at, str) and published_at:
        published_at = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    else:
        published_at = None
    ending_text = str(raw.get("ending_text") or "").strip() or None
    cta_url = str(raw.get("cta_url") or "").strip() or None
    if cta_url:
        cta_url = decode_pikabu_redirect(cta_url)
        for link in links:
            if link["target_url"] == cta_url:
                link["is_cta"] = True
    result = {
        "external_id": external_id,
        "canonical_url": canonical_url,
        "title": title,
        "author_name": raw.get("author_name") or "armagedongt",
        "published_at": published_at,
        "status": raw.get("status") or "published",
        "source_tags": raw.get("tags") or [],
        "text_content": text_content,
        "blocks": blocks,
        "ending_text": ending_text,
        "ending_kind": raw.get("ending_kind"),
        "cta_text": raw.get("cta_text"),
        "cta_url": cta_url,
        "recommendations_status": raw.get("recommendations_status") or "review",
        "links": links,
        "media": media,
        "metrics": raw.get("metrics") or {},
        "comments": raw.get("comments") or [],
    }
    hash_body = json.dumps(
        {
            "title": title,
            "text": text_content,
            "blocks": blocks,
            "links": links,
            "media": media,
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    result["content_hash"] = hashlib.sha256(hash_body.encode("utf-8")).hexdigest()
    return result


def get_or_create_pikabu_source(db: Session) -> ContentSource:
    source = db.scalar(
        select(ContentSource).where(
            ContentSource.platform == "pikabu", ContentSource.account_key == "armagedongt"
        )
    )
    if source:
        return source
    source = ContentSource(
        platform="pikabu",
        account_key="armagedongt",
        display_name="armagedongt",
        canonical_url="https://pikabu.ru/@armagedongt",
    )
    db.add(source)
    db.flush()
    return source


def get_or_create_telegram_source(
    db: Session, *, channel_id: str, channel_username: str, display_name: str
) -> ContentSource:
    account_key = str(channel_id).strip()
    username = channel_username.strip().lstrip("@")
    source = db.scalar(
        select(ContentSource).where(
            ContentSource.platform == "telegram", ContentSource.account_key == account_key
        )
    )
    canonical_url = f"https://t.me/{username}"
    if source:
        source.display_name = display_name
        source.canonical_url = canonical_url
        return source
    source = ContentSource(
        platform="telegram",
        account_key=account_key,
        display_name=display_name,
        canonical_url=canonical_url,
    )
    db.add(source)
    db.flush()
    return source


def import_telegram_items(
    db: Session,
    rows: list[dict],
    *,
    channel_id: str,
    channel_username: str,
    display_name: str,
    mode: str = "desktop_json",
) -> dict:
    source = get_or_create_telegram_source(
        db,
        channel_id=channel_id,
        channel_username=channel_username,
        display_name=display_name,
    )
    run = ContentImportRun(
        source_id=source.id,
        mode=mode,
        status="running",
        parser_version=TELEGRAM_PARSER_VERSION,
    )
    db.add(run)
    db.flush()
    summary = {
        "discovered": len(rows),
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "metric_snapshots": 0,
        "failed": 0,
    }
    errors: list[dict] = []

    for data in rows:
        try:
            item = db.scalar(
                select(ContentItem).where(
                    ContentItem.source_id == source.id,
                    ContentItem.external_id == data["external_id"],
                )
            )
            created = item is None
            if item is None:
                item = ContentItem(
                    source_id=source.id,
                    external_id=data["external_id"],
                    canonical_url=data["canonical_url"],
                    title=data["title"],
                )
                db.add(item)
                db.flush()

            preserve_owner = _has_owner_latest(db, item)
            item.canonical_url = data["canonical_url"]
            if not preserve_owner:
                item.title = data["title"]
            item.author_name = data.get("author_name")
            item.published_at = data["published_at"]
            item.source_updated_at = data.get("source_updated_at")
            item.status = "published"
            item.source_tags = data.get("source_tags") or []
            item.ending_text = data.get("ending_text")
            item.ending_kind = data.get("ending_kind")
            item.cta_text = data.get("cta_text")
            item.cta_url = data.get("cta_url")
            item.recommendations_status = data.get("recommendations_status") or "absent"

            version = db.scalar(
                select(ContentItemVersion).where(
                    ContentItemVersion.item_id == item.id,
                    ContentItemVersion.content_hash == data["content_hash"],
                )
            )
            if version is None:
                next_no = (
                    db.scalar(
                        select(func.max(ContentItemVersion.version_no)).where(
                            ContentItemVersion.item_id == item.id
                        )
                    )
                    or 0
                ) + 1
                version = ContentItemVersion(
                    item_id=item.id,
                    version_no=next_no,
                    content_hash=data["content_hash"],
                    text_content=data["text_content"],
                    blocks=data["blocks"],
                    parser_version=TELEGRAM_PARSER_VERSION,
                    source_updated_at=data.get("source_updated_at"),
                )
                db.add(version)
                db.flush()
                for media in data.get("media") or []:
                    db.add(ContentMedia(item_id=item.id, version_id=version.id, **media))
                for link in data.get("links") or []:
                    db.add(ContentLink(item_id=item.id, version_id=version.id, **link))
                if not preserve_owner:
                    item.latest_version_id = version.id
                summary["created" if created else "updated"] += 1
            else:
                if not preserve_owner:
                    item.latest_version_id = version.id
                summary["unchanged"] += 1

            metrics = data.get("metrics") or {}
            if metrics:
                emotions = metrics.get("emotions") or []
                details_json = metrics.get("details_json") or {}
                previous = db.scalar(
                    select(ContentMetricSnapshot)
                    .where(
                        ContentMetricSnapshot.item_id == item.id,
                        ContentMetricSnapshot.metric_source == "telegram_desktop_export",
                    )
                    .order_by(ContentMetricSnapshot.captured_at.desc())
                    .limit(1)
                )
                if not previous or previous.emotions != emotions or previous.details_json != details_json:
                    db.add(
                        ContentMetricSnapshot(
                            item_id=item.id,
                            metric_source="telegram_desktop_export",
                            emotions=emotions,
                            details_json=details_json,
                        )
                    )
                    summary["metric_snapshots"] += 1
        except (KeyError, TypeError, ValueError) as exc:
            summary["failed"] += 1
            errors.append({"external_id": data.get("external_id"), "error": str(exc)})

    source.last_synced_at = datetime.now(timezone.utc)
    run.status = "partial" if summary["failed"] else "completed"
    run.finished_at = datetime.now(timezone.utc)
    run.summary = {**summary, "errors": errors}
    db.commit()
    return run.summary


def import_pikabu_items(db: Session, rows: list[dict], *, mode: str = "manual_json") -> dict:
    source = get_or_create_pikabu_source(db)
    run = ContentImportRun(
        source_id=source.id, mode=mode, status="running", parser_version=PARSER_VERSION
    )
    db.add(run)
    db.flush()
    summary = {"discovered": len(rows), "created": 0, "updated": 0, "unchanged": 0, "failed": 0}
    errors: list[dict] = []

    for raw in rows:
        try:
            data = normalized_payload(raw)
            item = db.scalar(
                select(ContentItem).where(
                    ContentItem.source_id == source.id,
                    ContentItem.external_id == data["external_id"],
                )
            )
            created = item is None
            if item is None:
                item = ContentItem(
                    source_id=source.id,
                    external_id=data["external_id"],
                    canonical_url=data["canonical_url"],
                    title=data["title"],
                )
                db.add(item)
                db.flush()
            preserve_owner = _has_owner_latest(db, item)
            item.canonical_url = data["canonical_url"]
            if not preserve_owner:
                item.title = data["title"]
            item.author_name = data["author_name"]
            item.published_at = data["published_at"]
            item.status = data["status"]
            item.source_tags = data["source_tags"]
            item.ending_text = data["ending_text"]
            item.ending_kind = data["ending_kind"]
            item.cta_text = data["cta_text"]
            item.cta_url = data["cta_url"]
            item.recommendations_status = data["recommendations_status"]

            version = db.scalar(
                select(ContentItemVersion).where(
                    ContentItemVersion.item_id == item.id,
                    ContentItemVersion.content_hash == data["content_hash"],
                )
            )
            if version is None:
                next_no = (db.scalar(select(func.max(ContentItemVersion.version_no)).where(ContentItemVersion.item_id == item.id)) or 0) + 1
                version = ContentItemVersion(
                    item_id=item.id,
                    version_no=next_no,
                    content_hash=data["content_hash"],
                    text_content=data["text_content"],
                    blocks=data["blocks"],
                    parser_version=PARSER_VERSION,
                )
                db.add(version)
                db.flush()
                for media in data["media"]:
                    db.add(ContentMedia(item_id=item.id, version_id=version.id, **media))
                for link in data["links"]:
                    db.add(ContentLink(item_id=item.id, version_id=version.id, **link))
                if not preserve_owner:
                    item.latest_version_id = version.id
                summary["created" if created else "updated"] += 1
            else:
                if not preserve_owner:
                    item.latest_version_id = version.id
                summary["unchanged"] += 1

            metrics = data["metrics"]
            if metrics:
                details = metrics.get("details_json") or {}
                if data["comments"]:
                    details = {
                        **details,
                        "comments_loaded": len(data["comments"]),
                        "comments_partial": (
                            metrics.get("comments_reported") is not None
                            and len(data["comments"]) < metrics.get("comments_reported")
                        ),
                    }
                db.add(
                    ContentMetricSnapshot(
                        item_id=item.id,
                        metric_source="pikabu_page",
                        views=metrics.get("views"),
                        rating=metrics.get("rating"),
                        pluses=metrics.get("pluses"),
                        minuses=metrics.get("minuses"),
                        saves=metrics.get("saves"),
                        comments_reported=metrics.get("comments_reported"),
                        emotions=metrics.get("emotions") or [],
                        details_json=details,
                    )
                )
            for comment in data["comments"]:
                external_id = str(comment.get("external_id") or "").strip()
                text_content = str(comment.get("text") or comment.get("text_content") or "").strip()
                if not external_id or not text_content:
                    continue
                row = db.scalar(
                    select(ContentComment).where(
                        ContentComment.item_id == item.id,
                        ContentComment.external_id == external_id,
                    )
                )
                if row is None:
                    row = ContentComment(item_id=item.id, external_id=external_id, text_content=text_content)
                    db.add(row)
                published_at = comment.get("published_at")
                if isinstance(published_at, str) and published_at:
                    published_at = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
                row.parent_external_id = str(comment.get("parent_external_id") or "").strip() or None
                row.depth = max(0, int(comment.get("depth") or 0))
                row.author_name = str(comment.get("author_name") or "").strip() or None
                row.author_external_id = str(comment.get("author_external_id") or "").strip() or None
                row.is_owner_comment = bool(comment.get("is_owner_comment"))
                row.published_at = published_at
                row.text_content = text_content
                row.permalink = str(comment.get("permalink") or "").strip() or None
                row.rating = comment.get("rating")
                row.pluses = comment.get("pluses")
                row.minuses = comment.get("minuses")
                row.emotions = comment.get("emotions") or []
                row.metadata_json = comment.get("metadata") or {}
        except (TypeError, ValueError) as exc:
            summary["failed"] += 1
            errors.append({"external_id": raw.get("external_id"), "error": str(exc)})

    source.last_synced_at = datetime.now(timezone.utc)
    run.status = "partial" if summary["failed"] else "completed"
    run.finished_at = datetime.now(timezone.utc)
    run.summary = {**summary, "errors": errors}
    db.commit()
    return run.summary


def content_summary(db: Session) -> dict:
    items = db.scalar(select(func.count(ContentItem.id))) or 0
    sources = db.scalar(select(func.count(ContentSource.id))) or 0
    by_source = dict(
        db.execute(
            select(ContentSource.platform, func.count(ContentItem.id))
            .join(ContentItem, ContentItem.source_id == ContentSource.id)
            .group_by(ContentSource.platform)
        ).all()
    )
    return {"items": items, "sources": sources, "by_source": by_source}


def telegram_app_deep_link(canonical_url: str, platform: str) -> str | None:
    if platform != "telegram":
        return None
    parsed = urlparse(canonical_url)
    parts = parsed.path.strip("/").split("/")
    if (parsed.hostname or "").lower() not in {"t.me", "telegram.me"} or len(parts) < 2:
        return None
    if not parts[1].isdigit():
        return None
    return f"tg://resolve?domain={parts[0]}&post={parts[1]}"


def list_content_items(
    db: Session, *, q: str = "", source: str = "", sort: str = "date",
    has_links: str = "", limit: int = 100, offset: int = 0
) -> list[dict]:
    statement = select(ContentItem, ContentSource).join(ContentSource, ContentSource.id == ContentItem.source_id)
    if q:
        pattern = f"%{q.strip()}%"
        statement = statement.where(or_(ContentItem.title.ilike(pattern), ContentItem.external_id.ilike(pattern)))
    if source:
        statement = statement.where(ContentSource.platform == source)
    rows = db.execute(statement).all()
    result = []
    for item, src in rows:
        metric = db.scalar(
            select(ContentMetricSnapshot)
            .where(ContentMetricSnapshot.item_id == item.id)
            .order_by(ContentMetricSnapshot.captured_at.desc())
            .limit(1)
        )
        link_count = db.scalar(
            select(func.count(ContentLink.id)).where(ContentLink.version_id == item.latest_version_id)
        ) or 0
        comments_loaded = db.scalar(
            select(func.count(ContentComment.id)).where(ContentComment.item_id == item.id)
        ) or 0
        reactions = sum(int(row.get("count") or 0) for row in (metric.emotions if metric else []))
        result.append({
            "id": str(item.id), "source": src.platform, "external_id": item.external_id,
            "title": item.title, "canonical_url": item.canonical_url,
            "app_deep_link": telegram_app_deep_link(item.canonical_url, src.platform),
            "published_at": item.published_at, "status": item.status,
            "ending_text": item.ending_text, "cta_url": item.cta_url,
            "recommendations_status": item.recommendations_status,
            "views": metric.views if metric else None, "rating": metric.rating if metric else None,
            "pluses": metric.pluses if metric else None, "minuses": metric.minuses if metric else None,
            "saves": metric.saves if metric else None,
            "comments_reported": metric.comments_reported if metric else None,
            "comments_loaded": comments_loaded,
            "reactions": reactions or None,
            "link_count": link_count,
        })
    if has_links == "yes":
        result = [item for item in result if item["link_count"] > 0]
    elif has_links == "no":
        result = [item for item in result if item["link_count"] == 0]
    sort_keys = {
        "date": lambda item: item["published_at"] or datetime.min.replace(tzinfo=timezone.utc),
        "views": lambda item: item["views"] if item["views"] is not None else -1,
        "likes": lambda item: item["pluses"] if item["pluses"] is not None else (item["reactions"] or -1),
        "rating": lambda item: item["rating"] if item["rating"] is not None else -1,
        "comments": lambda item: item["comments_reported"] if item["comments_reported"] is not None else item["comments_loaded"],
        "links": lambda item: item["link_count"],
    }
    result.sort(key=sort_keys.get(sort, sort_keys["date"]), reverse=True)
    return result[offset:offset + limit]


def get_content_item(db: Session, item_id: uuid.UUID, *, revision_id: uuid.UUID | None = None) -> dict | None:
    item = db.get(ContentItem, item_id)
    if not item:
        return None
    source = db.get(ContentSource, item.source_id)
    selected_id = revision_id or item.latest_version_id
    version = db.get(ContentItemVersion, selected_id) if selected_id else None
    if revision_id and (not version or version.item_id != item.id):
        return None
    links = db.scalars(select(ContentLink).where(ContentLink.version_id == version.id).order_by(ContentLink.position)).all() if version else []
    media = db.scalars(select(ContentMedia).where(ContentMedia.version_id == version.id).order_by(ContentMedia.position)).all() if version else []
    metric = db.scalar(
        select(ContentMetricSnapshot).where(ContentMetricSnapshot.item_id == item.id)
        .order_by(ContentMetricSnapshot.captured_at.desc()).limit(1)
    )
    comments_loaded = db.scalar(
        select(func.count(ContentComment.id)).where(ContentComment.item_id == item.id)
    ) or 0
    return {
        "id": str(item.id), "source": source.platform if source else None,
        "external_id": item.external_id, "canonical_url": item.canonical_url,
        "app_deep_link": telegram_app_deep_link(
            item.canonical_url, source.platform if source else ""
        ),
        "title": (version.editorial_metadata.get("title") or item.title) if revision_id else item.title,
        "published_at": item.published_at, "tags": item.source_tags,
        "text": version.text_content if version else None, "blocks": version.blocks if version else [],
        **({
            "version_id": str(version.id), "revision": version.version_no,
            "is_latest": version.id == item.latest_version_id,
            "title_is_current": not bool(version.editorial_metadata.get("title")),
            "formatting_requires_review": version.parser_version == "owner-edit-v1" or not version.blocks,
        } if revision_id else {}),
        "ending_text": item.ending_text, "ending_kind": item.ending_kind,
        "cta_text": item.cta_text, "cta_url": item.cta_url,
        "recommendations_status": item.recommendations_status,
        "links": [{"text": x.visible_text, "url": x.target_url, "type": x.link_type, "is_cta": x.is_cta, "ignored_for_generation": x.ignored_for_generation} for x in links],
        "media": [{"type": x.media_type, "source_url": x.source_url, "preview_url": x.preview_url, "position": x.position, "metadata": x.metadata_json} for x in media],
        "metrics": {
            "views": metric.views if metric else None, "rating": metric.rating if metric else None,
            "pluses": metric.pluses if metric else None, "minuses": metric.minuses if metric else None,
            "saves": metric.saves if metric else None,
            "comments_reported": metric.comments_reported if metric else None,
            "comments_loaded": comments_loaded,
            "emotions": metric.emotions if metric else [],
            "details": metric.details_json if metric else {},
            "captured_at": metric.captured_at if metric else None,
        },
    }


def list_content_comments(db: Session, item_id: uuid.UUID, *, owner_only: bool = False) -> list[dict]:
    statement = select(ContentComment).where(ContentComment.item_id == item_id)
    if owner_only:
        statement = statement.where(ContentComment.is_owner_comment.is_(True))
    rows = db.scalars(statement.order_by(ContentComment.published_at.asc().nullsfirst(), ContentComment.external_id)).all()
    return [{
        "id": str(row.id), "external_id": row.external_id,
        "parent_external_id": row.parent_external_id, "depth": row.depth,
        "author_name": row.author_name, "is_owner_comment": row.is_owner_comment,
        "published_at": row.published_at, "text": row.text_content,
        "permalink": row.permalink, "rating": row.rating,
        "pluses": row.pluses, "minuses": row.minuses, "emotions": row.emotions,
    } for row in rows]
