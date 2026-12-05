from datetime import date
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app import client_board_records as records


def test_material_keeps_summary_and_original_separate_and_private(tmp_path, monkeypatch):
    path = tmp_path / "followups.sqlite3"
    monkeypatch.setattr(records, "storage_path", lambda: path)
    monkeypatch.setattr(records, "get_settings", lambda: SimpleNamespace(app_auth_secret="synthetic-secret"))
    buyer, other_buyer = uuid4(), uuid4()
    body = "  Исходник консультации\r\nСогласовали план действий.\n "
    entry = records.MaterialInput(kind="consultation", title="Первая встреча",
                                  body=body, summary="Главное из встречи",
                                  meeting_date=date(2026, 12, 4))

    assert records.saved_materials(buyer) == []
    assert not path.exists()
    saved = records.save_material(buyer, entry, "owner")
    record_id = UUID(saved["id"])

    assert records.save_material(buyer, entry, "owner")["id"] == saved["id"]
    assert records.saved_materials(buyer) == [saved]
    assert records.saved_materials(other_buyer) == []
    assert saved["summary"] == "Главное из встречи"
    assert saved["meeting_date"] == "2026-12-04"
    assert "body" not in saved
    assert records.get_material(buyer, record_id)["body"] == body
    with pytest.raises(HTTPException) as error:
        records.get_material(other_buyer, record_id)
    assert error.value.status_code == 404
    assert all(value.encode() not in path.read_bytes() for value in (body, entry.title, entry.summary))


def test_material_refuses_blank_or_oversized_raw_text():
    with pytest.raises(ValidationError):
        records.MaterialInput(kind="diary", title="Дневник", body=" \r\n\t ")
    with pytest.raises(ValidationError):
        records.MaterialInput(kind="calories", title="Выгрузка", body="я" * records.MAX_BODY_BYTES)



def test_only_dated_consultation_results_mark_the_first_consultation_held(tmp_path, monkeypatch):
    monkeypatch.setattr(records, "storage_path", lambda: tmp_path / "followups.sqlite3")
    monkeypatch.setattr(records, "get_settings", lambda: SimpleNamespace(app_auth_secret="synthetic-secret"))
    consulted, future, plain_transcript, no_date = [uuid4() for _ in range(4)]
    today = date(2026, 12, 5)
    for user, kind, meeting in (
        (consulted, "consultation", date(2026, 12, 4)),
        (future, "consultation", date(2026, 12, 6)),
        (plain_transcript, "transcript", date(2026, 12, 1)),
        (no_date, "consultation", None),
    ):
        material = records.MaterialInput(kind=kind, title="Запись", body="Текст", meeting_date=meeting)
        records.save_material(user, material, "owner")

    assert records.consulted_user_ids([consulted, future, plain_transcript, no_date], today) == {consulted}


def test_summary_can_be_added_later_without_rewriting_original(tmp_path, monkeypatch):
    monkeypatch.setattr(records, "storage_path", lambda: tmp_path / "followups.sqlite3")
    monkeypatch.setattr(records, "get_settings", lambda: SimpleNamespace(app_auth_secret="synthetic-secret"))
    buyer, other_buyer = uuid4(), uuid4()
    original = records.MaterialInput(kind="transcript", title="Переписка", body="Сохраняемый текст")

    record_id = UUID(records.save_material(buyer, original, "owner")["id"])
    summary = records.MaterialSummary(summary="Краткая сводка")
    edited = records.update_material_summary(buyer, record_id, summary, "owner")

    assert "body" not in edited
    assert records.get_material(buyer, record_id)["body"] == original.body
    assert records.saved_materials(buyer)[0]["summary"] == summary.summary
    assert records.save_material(buyer, original, "owner")["summary"] == summary.summary
    with pytest.raises(HTTPException) as error:
        records.update_material_summary(other_buyer, record_id, summary, "owner")
    assert error.value.status_code == 404



def test_voice_original_is_encrypted_and_scoped_to_the_client(tmp_path, monkeypatch):
    path = tmp_path / "followups.sqlite3"
    monkeypatch.setattr(records, "storage_path", lambda: path)
    monkeypatch.setattr(records, "get_settings", lambda: SimpleNamespace(app_auth_secret="synthetic-secret"))
    buyer, other_buyer = uuid4(), uuid4()
    audio = b"OggS\x00\xffsynthetic bytes of a voice original"

    voice = records.save_audio(buyer, r"C:\fakepath\Голос участника.OPUS", audio, "owner")
    record_id = UUID(voice["id"])

    assert voice["filename"] == "Голос участника.opus"
    assert voice["kind"] == "audio"
    assert voice["sha256"] == sha256(audio).hexdigest()
    assert voice["bytes"] == len(audio)
    assert records.save_audio(buyer, "Копия.opus", audio, "owner")["id"] == voice["id"]
    assert records.saved_materials(buyer) == [voice]
    assert records.get_material(buyer, record_id) == voice
    assert records.get_audio(buyer, record_id) == (voice, audio)
    assert not records.consulted_user_ids([buyer])
    assert audio not in path.read_bytes()
    with pytest.raises(HTTPException) as error:
        records.get_audio(other_buyer, record_id)
    assert error.value.status_code == 404

    text = records.MaterialInput(kind="transcript", title="Текст", body="Точная расшифровка")
    text_id = UUID(records.save_material(buyer, text, "owner")["id"])
    with pytest.raises(HTTPException) as error:
        records.get_audio(buyer, text_id)
    assert error.value.status_code == 404


@pytest.mark.parametrize(("filename", "size", "status"), [
    pytest.param("voice.opus", 0, 422, id="empty"),
    pytest.param("voice.html", 10, 415, id="extension"),
    pytest.param("voice.opus", records.MAX_AUDIO_BYTES + 1, 413, id="size"),
])
def test_voice_invalid_input_never_reaches_storage(tmp_path, monkeypatch, filename, size, status):
    path = tmp_path / "followups.sqlite3"
    monkeypatch.setattr(records, "storage_path", lambda: path)

    with pytest.raises(HTTPException) as error:
        records.save_audio(uuid4(), filename, b"a" * size, "owner")

    assert error.value.status_code == status
    assert not path.exists()
