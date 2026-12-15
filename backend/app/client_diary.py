"""Append-only training corrections in the existing CRM note store."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, StrictFloat, StrictStr, model_validator
from sqlalchemy import select

from app.models import ClientNote

PREFIX = "Правка тренировки · "


class TrainingCorrection(BaseModel):
    date: date
    key: Literal["training", "trainingName", "diaryTraining", "diaryTrainingName"]
    value: StrictStr | StrictFloat | None = Field(default=None)

    @model_validator(mode="after")
    def valid_value(self):
        if self.key in {"trainingName", "diaryTrainingName"}:
            if not isinstance(self.value, str) or len(self.value) > (4000 if self.key == "diaryTrainingName" else 180):
                raise ValueError("Описание из дневника: до 4000 символов" if self.key == "diaryTrainingName" else "Название тренировки: до 180 символов")
        elif self.value is not None:
            if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
                raise ValueError("Расход должен быть числом")
            if not 0 <= self.value <= 100_000:
                raise ValueError("Недопустимый расход")
        return self

    def note_body(self):
        return PREFIX + self.model_dump_json()


def correction_notes(db, user_id):
    rows = db.scalars(select(ClientNote).where(
        ClientNote.user_id == user_id, ClientNote.body.startswith(PREFIX)
    ).order_by(ClientNote.created_at, ClientNote.id))
    result = []
    for row in rows:
        try:
            item = TrainingCorrection.model_validate_json(row.body[len(PREFIX):])
        except ValueError:
            continue
        result.append({**item.model_dump(mode="json"), "id": str(row.id),
                       "who": row.author, "at": row.created_at.isoformat()})
    return result


def readable_note(body):
    if not body.startswith(PREFIX):
        return body
    try:
        item = TrainingCorrection.model_validate_json(body[len(PREFIX):])
    except ValueError:
        return body
    label = {"trainingName": "Тренировка", "training": "Расход тренировки, ккал", "diaryTrainingName": "Тренировки из дневника", "diaryTraining": "Расход тренировок из дневника, ккал"}[item.key]
    return f"{item.date}\n{label}: {item.value if item.value is not None else 'не указан'}"
