from concurrent.futures import ThreadPoolExecutor
from datetime import date
import os
from threading import Barrier, Lock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from fastapi import HTTPException

os.environ.setdefault("DATABASE_URL", "sqlite://")

from app import timeboard
from app.client_board_calendar import (
    change_reminder, client_card_url, client_consultations, client_reminders,
    schedule_consultation, schedule_reminder,
)


@pytest.fixture(autouse=True)
def board_file(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEBOARD_DB", str(tmp_path / "calendar.sqlite3"))
    monkeypatch.setenv("ACCOUNT_PUBLIC_URL", "https://example.test/lk")


def apply(*ops):
    revision, _ = timeboard.state()
    return timeboard.apply(timeboard.Packet(v=1, baseRevision=revision, ops=list(ops)))


def test_same_consultation_can_be_scheduled_from_board_and_edited_in_timeboard():
    customer = uuid4()
    day = date(2026, 12, 8)
    appointment = schedule_consultation(customer, "Вера Соколова", day, time="15:30", duration=45)
    revision, entries = timeboard.state()
    assert revision == 1
    assert entries[0]["url"] == client_card_url(customer) + "&kind=consultation"
    assert entries[0]["cat"] == "work"
    assert not entries[0]["shareWithSonya"]
    assert client_consultations() == {customer: [appointment]}

    apply({"op": "update", "id": appointment["id"], "date": "2026-12-09", "done": True})
    updated, = client_consultations()[customer]
    assert updated["id"] == appointment["id"]
    assert updated["date"] == "2026-12-09"
    assert updated["time"] == "15:30"
    assert updated["duration"] == 45
    assert updated["done"] is True

    apply({"op": "remove", "id": appointment["id"]})
    assert client_consultations() == {}


def test_only_work_entries_linked_to_exact_admin_client_profile_count():
    customer = uuid4()
    day = "2026-12-08"
    base = {"op": "add", "date": day, "title": "Встреча"}
    canonical = client_card_url(customer) + "&kind=consultation"
    foreign = canonical.replace(urlsplit(canonical).netloc, "wrong.invalid")
    apply(
        {**base, "cat": "work", "url": canonical},
        {**base, "cat": "work", "url": foreign},
        {**base, "cat": "work", "url": canonical + "&user=" + str(uuid4())},
        {**base, "cat": "finance", "url": canonical},
        {**base, "cat": "work", "note": "Ссылка " + canonical},
    )
    assert len(client_consultations()[customer]) == 1


def test_concurrent_retries_share_one_timeboard_entry(monkeypatch):
    customer = uuid4()
    day = date(2026, 12, 8)
    read_state = timeboard.state
    barrier = Barrier(2, timeout=5)
    lock = Lock()
    reads = 0

    def overlap_initial_read():
        nonlocal reads
        snapshot = read_state()
        with lock:
            reads += 1
            should_wait = reads <= 2
        if should_wait:
            barrier.wait()
        return snapshot

    monkeypatch.setattr(timeboard, "state", overlap_initial_read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(schedule_consultation, customer, None, day, time="13:00")
        second = pool.submit(schedule_consultation, customer, None, day, time="13:00")
        assert first.result() == second.result()

    revision, entries = read_state()
    assert revision == 1 and len(entries) == 1


def test_invalid_timeboard_fields_are_rejected_without_writing():
    customer = uuid4()
    with pytest.raises(HTTPException) as error:
        schedule_consultation(customer, "Клиент", date(2026, 12, 8), time="25:00")
    assert error.value.status_code == 422
    assert timeboard.state() == (0, [])



def test_reminders_sync_in_both_directions_without_counting_as_consultations():
    customer, other = uuid4(), uuid4()
    day = date(2026, 12, 8)
    consultation = schedule_consultation(customer, "Вера Соколова", day)
    reminder = schedule_reminder(customer, "Спросить про рецепты", day)
    assert reminder == schedule_reminder(customer, "Спросить про рецепты", day)
    assert client_consultations() == {customer: [consultation]}
    assert client_reminders() == {customer: [reminder]}
    assert not change_reminder(other, reminder["id"], done=True)
    assert not change_reminder(customer, consultation["id"], done=True)

    _, entries = timeboard.state()
    raw_id = next(entry["id"] for entry in entries if entry["url"].endswith("&kind=reminder"))
    apply({"op": "update", "id": raw_id, "date": "2026-12-09", "done": True})
    assert client_reminders()[customer] == [{**reminder, "date": "2026-12-09", "done": True}]

    assert change_reminder(customer, reminder["id"], date=date(2026, 12, 10), done=False)
    _, entries = timeboard.state()
    raw = next(entry for entry in entries if entry["id"] == raw_id)
    assert raw["date"] == "2026-12-10" and raw["done"] is False
    apply({"op": "remove", "id": raw_id})
    assert not change_reminder(customer, reminder["id"], done=True)
