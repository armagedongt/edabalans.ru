"""Build the owner's read-only Direct view on the server, outside the checkout."""
import argparse
import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

MOSCOW = timezone(timedelta(hours=3))
DESTINATION = Path("/srv/edabalans-instagram-direct")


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


def message(row: dict, path: Path, target: Path, owner_id: str) -> tuple[dict, dict]:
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
    for index, item in enumerate(row.get("attachments", {}).get("data", [])):
        template = item.get("generic_template")
        if isinstance(template, dict):
            for entry in template.get("elements") or [template]:
                title = (entry.get("title") or "").strip()
                if title and title not in parts:
                    parts.append(title)
        else:
            media.append(save_media(path.with_suffix(f".{index}.media"), item, target))
    if not parts and not media:
        parts.append("Содержимое недоступно")
    return {"time": stamp.astimezone(MOSCOW).isoformat(), "out": outgoing,
            "text": "\n".join(parts), "images": media}, peer


def build(source: Path, target: Path) -> list[dict]:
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
            rows.append(message(row, path, target, source.name))
        if not rows or len(rows) != meta["listed"]:
            raise ValueError("Incomplete conversation")
        rows.sort(key=lambda pair: pair[0]["time"])
        peer = rows[-1][1]
        if any(person["id"] != peer["id"] for _, person in rows):
            raise ValueError("Mixed conversation")
        chats.append({"name": peer.get("name") or "@" + peer["username"],
                      "username": peer.get("username"), "nickname": peer.get("nickname"),
                      "login": peer.get("login"), "messages": [row for row, _ in rows]})
    chats.sort(key=lambda chat: chat["messages"][-1]["time"], reverse=True)
    return chats


def prepare(source: Path, destination: Path, uid: int, expected: tuple[int, int, int]) -> None:
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Destination already exists")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        target = Path(temp) / "direct"
        target.mkdir(mode=0o700)
        chats = build(source, target)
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
    args = parser.parse_args()
    prepare(args.source, DESTINATION, args.uid, tuple(args.expected))
