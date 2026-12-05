"""Client appointments and reminders backed by the administrative Timeboard."""

import json
from datetime import date as CalendarDate
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError

from app import timeboard
from app.site_links import admin_site_origin


CARD_PATH = "/admin/client-board/"
CalendarKind = Literal["consultation", "reminder"]
RETRIES = 3


def client_card_url(user_id: UUID) -> str:
    return f"{admin_site_origin()}{CARD_PATH}?user={user_id}"


def _linked_client(entry: dict, origin: str) -> tuple[UUID, CalendarKind] | None:
    if entry.get("cat") != "work" or not entry.get("url"):
        return None
    try:
        link = urlsplit(entry["url"])
        expected = urlsplit(origin)
        if (
            link.scheme != expected.scheme
            or not link.hostname
            or link.hostname.encode("idna").decode("ascii").lower() != expected.hostname
            or (link.port or (443 if link.scheme == "https" else 80))
            != (expected.port or (443 if expected.scheme == "https" else 80))
            or link.username is not None
            or link.path not in {CARD_PATH, CARD_PATH.rstrip("/")}
        ):
            return None
        query = parse_qs(link.query, keep_blank_values=True)
        if len(query.get("user", [])) != 1:
            return None
        user_id = UUID(query["user"][0])
        if set(query) == {"user", "kind"}:
            if query["kind"] == ["consultation"]:
                return user_id, "consultation"
            if query["kind"] == ["reminder"]:
                return user_id, "reminder"
    except (ValueError, UnicodeError):
        return None
    return None


def is_client_board_entry(entry: dict) -> bool:
    return _linked_client(entry, admin_site_origin()) is not None


def _consultation(entry: dict) -> dict:
    return {
        "id": entry["id"],
        "title": entry["title"],
        "date": entry["date"],
        "time": entry.get("time"),
        "duration": entry.get("duration"),
        "done": entry.get("done", False),
    }


def _reminder(entry: dict) -> dict:
    return {
        "id": str(UUID(entry["id"])),
        "label": entry["title"],
        "date": entry["date"],
        "done": entry.get("done", False),
    }


def _calendar(kind: CalendarKind) -> dict[UUID, list[dict]]:
    _, entries = timeboard.state()
    result: dict[UUID, list[dict]] = {}
    origin = admin_site_origin()
    for entry in entries:
        target = _linked_client(entry, origin)
        if target is not None and target[1] == kind:
            value = _consultation(entry) if kind == "consultation" else _reminder(entry)
            result.setdefault(target[0], []).append(value)
    for calendar in result.values():
        calendar.sort(key=lambda item: (item["date"], item.get("time") or "", item["id"]))
    return result


def client_consultations() -> dict[UUID, list[dict]]:
    return _calendar("consultation")


def client_reminders() -> dict[UUID, list[dict]]:
    return _calendar("reminder")


def _apply_change(revision: int, operation: dict) -> dict:
    try:
        packet = timeboard.Packet.model_validate({"v": 1, "baseRevision": revision, "ops": [operation]})
    except ValidationError as error:
        raise HTTPException(422, "Проверьте поля записи в Тайм-доске.") from error
    result = timeboard.apply(packet)
    return json.loads(result.body)["changes"][0]["after"]


def _schedule(user_id: UUID, kind: CalendarKind, operation: dict) -> dict:
    origin = admin_site_origin()
    for attempt in range(RETRIES):
        revision, entries = timeboard.state()
        for entry in entries:
            if (
                entry["date"] == operation["date"].isoformat()
                and entry.get("time") == operation.get("time")
                and _linked_client(entry, origin) == (user_id, kind)
                and (kind == "consultation" or (
                    entry["title"] == operation["title"].strip() and not entry.get("done")
                ))
            ):
                return entry
        try:
            return _apply_change(revision, operation)
        except HTTPException as error:
            if error.status_code != 409 or attempt == RETRIES - 1:
                raise
    raise AssertionError("Timeboard retry loop ended without a result")


def schedule_consultation(
    user_id: UUID, client_name: str | None, date: CalendarDate, *,
    time: str | None = None, duration: int | None = None,
) -> dict:
    clean_name = " ".join((client_name or "").split())
    suffix = " · Консультация"
    title = clean_name[:160 - len(suffix)].rstrip() + suffix if clean_name else "Консультация"
    return _consultation(_schedule(user_id, "consultation", {
        "op": "add",
        "date": date,
        "cat": "work",
        "title": title,
        "time": time,
        "duration": duration,
        "url": f"{client_card_url(user_id)}&kind=consultation",
    }))


def schedule_reminder(user_id: UUID, label: str, date: CalendarDate) -> dict:
    return _reminder(_schedule(user_id, "reminder", {
        "op": "add",
        "date": date,
        "cat": "work",
        "title": label,
        "url": f"{client_card_url(user_id)}&kind=reminder",
    }))


def change_reminder(
    user_id: UUID, reminder_id: UUID | str, *, done: bool | None = None,
    date: CalendarDate | None = None,
) -> bool:
    entry_id = UUID(str(reminder_id)).hex
    operation = {"op": "update", "id": entry_id}
    if done is not None:
        operation["done"] = done
    if date is not None:
        operation["date"] = date
    origin = admin_site_origin()
    for attempt in range(RETRIES):
        revision, entries = timeboard.state()
        if not any(
            entry["id"] == entry_id and _linked_client(entry, origin) == (user_id, "reminder")
            for entry in entries
        ):
            return False
        try:
            _apply_change(revision, operation)
            return True
        except HTTPException as error:
            if error.status_code != 409 or attempt == RETRIES - 1:
                raise
    raise AssertionError("Timeboard retry loop ended without a result")
