"""Build the owner's read-only Direct view on the server, outside the checkout."""
import argparse
import hashlib
import json
import re
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

MOSCOW = timezone(timedelta(hours=3))
DESTINATION = Path("/srv/edabalans-instagram-direct")
STORY_LABELS = {"reply_to": "Ответ на историю", "mention": "Упоминание в истории"}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def read_json(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError("Unexpected symbolic link")
    return json.loads(path.read_bytes())


def save_media(path: Path, item: dict, target: Path) -> dict | None:
    if path.is_symlink() or not path.is_file():
        return None
    with path.open("rb") as stream:
        header = stream.read(16)
    if "image_data" in item and header.startswith(b"\xff\xd8\xff"):
        kind = "image/jpeg"
    elif "image_data" in item and header.startswith(b"\x89PNG\r\n\x1a\n"):
        kind = "image/png"
    elif "video_data" in item and header[4:8] == b"ftyp":
        kind = "video/mp4"
    else:
        return None
    key = digest(path.parent.name + "/" + path.name)
    shutil.copyfile(path, target / key)
    return {"key": key, "type": kind}


def instagram_links(row: dict) -> list[dict]:
    """Keep public Instagram permalinks only, never signed media or tracking URLs."""
    links = []
    shares = (row.get("shares") or {}).get("data") or []
    candidates = [("Публикация", item.get("url")) for item in shares]
    story = row.get("story") or {}
    for field, label in (("mention", "Упоминание в истории"), ("reply", "Ответ на историю"),
                         ("reply_to", "Ответ на историю")):
        entry = story.get(field)
        if entry:
            candidates.append((label, entry.get("link")))
    for label, value in candidates:
        if not isinstance(value, str):
            continue
        try:
            url = urlsplit(value)
        except ValueError:
            continue
        if url.scheme != "https" or url.netloc.lower() not in {"instagram.com", "www.instagram.com"}:
            continue
        if not re.fullmatch(r"/(?:(?:p|reel|reels|tv)/[A-Za-z0-9_-]+|stories/[A-Za-z0-9_.]+/[0-9]+)/?", url.path):
            continue
        link = {"label": label, "url": "https://www.instagram.com" + url.path}
        if link not in links:
            links.append(link)
    return links


def template_buttons(template: dict) -> list[dict]:
    buttons = []
    for item in template.get("cta") or []:
        if item.get("type") != "web_url" or not isinstance(item.get("url"), str):
            continue
        address = item["url"].strip()
        try:
            url = urlsplit(address)
            host = url.hostname or ""
            if url.port is not None and not 0 < url.port <= 65535:
                continue
        except ValueError:
            continue
        if (url.scheme not in {"https", "http"} or not host or url.username or url.password
                or any(c.isspace() or c in "\\\x00" for c in address)
                or host.endswith((".cdninstagram.com", ".fbcdn.net"))):
            continue
        buttons.append({"label": (item.get("title") or "").strip() or "Открыть ссылку", "url": address})
    return buttons


def message(row: dict, path: Path, target: Path, owner_id: str, story_type: str | None = None) -> tuple[dict, dict]:
    sender = row["from"]
    recipient, = row["to"]["data"]
    outgoing = sender["id"] == owner_id
    if outgoing == (recipient["id"] == owner_id):
        raise ValueError("Unexpected participants")
    peer = recipient if outgoing else sender
    stamp = datetime.fromisoformat(row["created_time"])
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    text = (row.get("message") or "").strip()
    parts = [text] if text else []
    media = []
    buttons = []
    for index, item in enumerate(row.get("attachments", {}).get("data", [])):
        template = item.get("generic_template")
        if isinstance(template, dict):
            buttons.extend(template_buttons(template))
            for entry in template.get("elements") or [template]:
                title = (entry.get("title") or "").strip()
                if title and title not in parts:
                    parts.append(title)
        else:
            media.append(save_media(path.with_suffix(f".{index}.media"), item, target))
    links = instagram_links(row)
    if story_type:
        if parts or media or links or buttons:
            raise ValueError("Story map points to a nonempty message")
        parts.append(STORY_LABELS[story_type] + " · Ссылка недоступна")
    elif not parts and not media and not links:
        story = row.get("story") or {}
        if story.get("mention") or story.get("reply_to") or story.get("reply"):
            kind = "mention" if story.get("mention") else "reply_to"
            parts.append(STORY_LABELS[kind] + " · Ссылка недоступна")
    if not parts and not media and not links:
        parts.append("Содержимое недоступно")
    result = {"time": stamp.astimezone(MOSCOW).isoformat(), "out": outgoing,
              "text": "\n".join(parts), "images": media}
    if links:
        result["links"] = links
    if buttons:
        result["buttons"] = buttons
    if any("generic_template" in item for item in row.get("attachments", {}).get("data", [])):
        result["template"] = True
    return result, peer


def build(source: Path, target: Path, story_types: dict | None = None) -> list[dict]:
    pending = dict(story_types or {})
    if any(not re.fullmatch(r"[a-f0-9]{64}", key) or kind not in STORY_LABELS
           for key, kind in pending.items()):
        raise ValueError("Invalid story map")
    chats = []
    for index in source.glob("*/index.json"):
        if index.parent.is_symlink():
            raise ValueError("Unexpected directory")
        meta = read_json(index)
        if index.parent.name != digest(meta["chat"]["id"]):
            raise ValueError("Invalid conversation ID")
        rows = []
        for path in index.parent.glob("*.json"):
            if path == index:
                continue
            row = read_json(path)
            if path.stem != digest(row["id"]):
                raise ValueError("Invalid message ID")
            rows.append(message(row, path, target, source.name, pending.pop(path.stem, None)))
        if not rows or len(rows) != meta["listed"]:
            raise ValueError("Incomplete conversation")
        rows.sort(key=lambda pair: pair[0]["time"])
        peer = rows[-1][1]
        if any(person["id"] != peer["id"] for _, person in rows):
            raise ValueError("Mixed conversation")
        chat = {"name": peer.get("name") or "@" + peer["username"],
                "username": peer.get("username"), "nickname": peer.get("nickname"),
                "login": peer.get("login"), "messages": [row for row, _ in rows]}
        avatar = save_media(index.parent / "avatar.media", {"image_data": {}}, target)
        if avatar:
            chat["avatar"] = avatar
        chats.append(chat)
    if pending:
        raise ValueError("Unmatched entries in story map")
    chats.sort(key=lambda chat: chat["messages"][-1]["time"], reverse=True)
    return chats


def prepare(source: Path, destination: Path, uid: int, expected: tuple[int, int, int],
            story_types: dict | None = None) -> None:
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Destination already exists")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        target = Path(temp) / "direct"
        target.mkdir(mode=0o700)
        chats = build(source, target, story_types)
        totals = (len(chats), sum(len(c["messages"]) for c in chats), len(list(target.iterdir())))
        if totals != expected:
            raise ValueError("Archive totals differ from the verified export")
        (target / "chats.json").write_text(json.dumps(chats, ensure_ascii=False), encoding="utf-8")
        for path in target.iterdir():
            path.chmod(0o400)
            shutil.chown(path, user=uid)
        target.chmod(0o500)
        shutil.chown(target, user=uid)
        target.rename(destination)
    print("Conversations, messages, local attachments:", *totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--uid", type=int, required=True)
    parser.add_argument("--expected", type=int, nargs=3, required=True)
    parser.add_argument("--story-types", type=Path)
    parser.add_argument("--destination", type=Path, default=DESTINATION)
    args = parser.parse_args()
    prepare(args.source, args.destination, args.uid, tuple(args.expected),
            read_json(args.story_types) if args.story_types else None)
