"""Read-only archive for the main channel. Never route archive data to delivery."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import BigInteger, DateTime, JSON, String, Text, case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.database import Base, SessionLocal

CHANNEL = "-1001878297271"
USERNAME = "fitness_talks"
logger = logging.getLogger(__name__)


class Revision(Base):
    __tablename__ = "tg_channel_archive_revisions"

    channel_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    revision: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    event_time: Mapped[int] = mapped_column(BigInteger)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[dict] = mapped_column(JSON)
    search_text: Mapped[str] = mapped_column(Text)


def _search_key(value: str) -> str:
    return " ".join(value.casefold().replace("ё", "е").split())


def _index(post: dict) -> str:
    parts = [post.get("text"), post.get("caption"), post.get("poll", {}).get("question")]
    for item in post.get("entities", []) + post.get("caption_entities", []):
        parts.append(item.get("url"))
    for row in post.get("reply_markup", {}).get("inline_keyboard", []):
        for button in row:
            parts.extend([button.get("text"), button.get("url")])
    parts.extend(post.get("links", []))
    for label, url in post.get("buttons", []):
        parts.extend([label, url])
    return _search_key(" ".join(part for part in parts if isinstance(part, str)))


def _store(session: Session, number: int, revision: int, post: dict, received: datetime) -> bool:
    insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(Revision).values(
        channel_id=CHANNEL, message_id=number, revision=revision,
        event_time=(post.get("edit_date") or post.get("date") or 1) if revision > 0 else 0,
        received_at=received, source=post, search_text=_index(post),
    ).on_conflict_do_nothing(index_elements=["channel_id", "message_id", "revision"])
    return bool(session.execute(statement).rowcount)


def observe(session: Session, update: dict, configured: str) -> None:
    """Called only for trusted updates, before any bridge consumes the event."""
    if configured.strip().casefold() not in (CHANNEL, "@" + USERNAME):
        return
    post = update.get("edited_channel_post") or update.get("channel_post")
    if not post or str(post.get("chat", {}).get("id")) != CHANNEL:
        return
    number, revision = post.get("message_id"), update.get("update_id")
    if type(number) is not int or type(revision) is not int or min(number, revision) < 1:
        return
    # A bridge may return early. Keep its transaction independent of archive availability.
    try:
        with Session(bind=session.get_bind()) as archive, archive.begin():
            _store(archive, number, revision, post, datetime.now(UTC))
    except Exception:
        logger.exception("Channel archive could not save post %s, update %s", number, revision)


def _summary(row: Revision) -> dict:
    post = row.source
    return {
        "message_id": row.message_id, "revision": row.revision,
        "received_at": row.received_at.isoformat(),
        "url": f"https://t.me/Fitness_Talks/{row.message_id}",
        "origin": "telegram" if row.revision > 0 else "public_snapshot",
        "preview": (post.get("text") or post.get("caption") or post.get("poll", {}).get("question") or "")[:160],
    }


def _revision_order():
    # Telegram events win. Public snapshots have observation times only.
    sequence = case((Revision.revision > 0, Revision.revision), else_=-Revision.revision)
    return Revision.event_time.desc(), sequence.desc()


def search(session: Session, query: str, before: int | None, limit: int) -> dict:
    latest = select(
        Revision.message_id, Revision.revision,
        func.row_number().over(
            partition_by=Revision.message_id,
            order_by=_revision_order(),
        ).label("position"),
    ).where(Revision.channel_id == CHANNEL).subquery()
    statement = select(Revision).join(
        latest, (Revision.message_id == latest.c.message_id) & (Revision.revision == latest.c.revision)
    ).where(Revision.channel_id == CHANNEL, latest.c.position == 1)
    if before:
        statement = statement.where(Revision.message_id < before)
    if query.strip():
        statement = statement.where(Revision.search_text.contains(_search_key(query), autoescape=True))
    rows = session.scalars(statement.order_by(Revision.message_id.desc()).limit(limit + 1)).all()
    return {"items": [_summary(row) for row in rows[:limit]],
            "next_before": rows[limit - 1].message_id if len(rows) > limit else None}


def read(session: Session, number: int, revision: int | None) -> dict:
    rows = session.scalars(select(Revision).where(
        Revision.channel_id == CHANNEL, Revision.message_id == number
    ).order_by(*_revision_order())).all()
    chosen = next((row for row in rows if revision is None or row.revision == revision), None)
    if chosen is None:
        raise HTTPException(404, "Нет сохранённой копии поста.")
    return {**_summary(chosen), "source": chosen.source, "history": [_summary(row) for row in rows]}


def import_snapshot(session: Session, snapshot: dict, *, refresh: bool = False) -> int:
    """Keep the original baseline and append newer public copies on explicit refresh."""
    if snapshot.get("channel_id") != CHANNEL or not isinstance(snapshot.get("items"), list):
        raise ValueError("Нужен снимок основного канала.")
    received = datetime.fromisoformat(snapshot["observed_at"])
    if not received.tzinfo:
        raise ValueError("Укажите часовой пояс снимка.")
    numbers = set()
    latest = {}
    if refresh:
        rows = session.scalars(select(Revision).where(Revision.channel_id == CHANNEL)
                               .order_by(*_revision_order()))
        for row in rows:
            latest.setdefault(row.message_id, row)
    added = 0
    for post in snapshot["items"]:
        number = post["message_id"]
        if type(number) is not int or number < 1 or number in numbers:
            raise ValueError("Повторный или некорректный номер поста.")
        if post.get("url") != f"https://t.me/Fitness_Talks/{number}":
            raise ValueError("Адрес поста не соответствует каналу.")
        numbers.add(number)
        revision = 0
        previous = latest.get(number)
        if previous:
            if previous.revision > 0 or previous.source == post:
                continue
            observed = previous.received_at
            if not observed.tzinfo:
                observed = observed.replace(tzinfo=UTC)
            if received <= observed:
                continue
            revision = previous.revision - 1
        added += _store(session, number, revision, post, received)
    return added


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Начальная загрузка публичного снимка из stdin")
    parser.add_argument("--refresh", action="store_true", help="Append newer public copies without replacing events")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        count = import_snapshot(db, json.load(sys.stdin), refresh=args.refresh)
        if args.apply:
            db.commit()
        else:
            db.rollback()
        print(json.dumps({"added": count, "applied": args.apply}))
