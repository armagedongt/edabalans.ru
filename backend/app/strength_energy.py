"""Published norms for the journal and the training course."""
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.managed_documents import ensure_seed_document, publish_document, restore_document

RULES_TYPE = "strength-energy"
RULES_KEY = "workout"
ENERGY_UNITS = {"reps", "per_side", "seconds"}


class RulesModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Category(RulesModel):
    seconds: float = Field(gt=0, le=60)
    rest: int = Field(ge=0, le=1800)
    met_points: float = Field(ge=0, le=20)


class Categories(RulesModel):
    light: Category
    medium: Category
    heavy: Category


class Slowdown(RulesModel):
    reps: int = Field(ge=0, le=100)
    seconds: float = Field(ge=0, le=30)


class Slowdowns(RulesModel):
    rpe8: Slowdown
    rpe9: Slowdown
    rpe10: Slowdown


class EnergyRules(RulesModel):
    categories: Categories
    setup: int = Field(ge=0, le=1800)
    transition: int = Field(ge=0, le=1800)
    preparation: int = Field(ge=0, le=1800)
    finish: int = Field(ge=0, le=1800)
    warmup_rest: int = Field(ge=0, le=1800)
    warmup_weight: float = Field(gt=0, le=1)
    warmup_work_rpe: int = Field(ge=1, le=10)
    slowdown: Slowdowns
    met_base: float = Field(ge=1, le=20)
    recovery_percent: float = Field(ge=0, le=100)
    rounding_kcal: int = Field(ge=1, le=100)


class PublishEnergyRules(RulesModel):
    expected_version: int = Field(ge=1)
    rules: EnergyRules


class RestoreEnergyRules(RulesModel):
    expected_version: int = Field(ge=1)


SEED = EnergyRules(
    categories={
        "light": {"seconds": 2.5, "rest": 120, "met_points": 0},
        "medium": {"seconds": 3, "rest": 120, "met_points": 1},
        "heavy": {"seconds": 3.5, "rest": 150, "met_points": 2},
    },
    setup=5, transition=120, preparation=60, finish=60,
    warmup_rest=60, warmup_weight=0.5, warmup_work_rpe=8,
    slowdown={
        "rpe8": {"reps": 3, "seconds": 0.5},
        "rpe9": {"reps": 3, "seconds": 0.75},
        "rpe10": {"reps": 4, "seconds": 1},
    },
    met_base=5, recovery_percent=10, rounding_kcal=5,
)


def exercise_energy(category, unit) -> dict:
    if category not in Categories.model_fields or unit not in ENERGY_UNITS:
        raise ValueError("Укажите категорию упражнения и единицу записи")
    return {"energy_category": category, "energy_unit": unit}


def active_rules(db: Session):
    return ensure_seed_document(
        db, document_type=RULES_TYPE, document_key=RULES_KEY,
        schema_version=1, payload=SEED.model_dump(),
    )


def rules_payload(version) -> dict:
    if version.schema_version != 1:
        raise HTTPException(503, "Эта редакция правил расчёта недоступна")
    return {"version": version.version_no, "rules": version.payload}


def publish_rules(db: Session, body: PublishEnergyRules, owner: str):
    return publish_document(
        db, document_type=RULES_TYPE, document_key=RULES_KEY, schema_version=1,
        payload=body.rules.model_dump(), expected_version=body.expected_version, admin=owner,
    )


def restore_rules(db: Session, version: int, expected: int, owner: str):
    return restore_document(
        db, document_type=RULES_TYPE, document_key=RULES_KEY, version_no=version,
        expected_version=expected, admin=owner,
        prepare_payload=lambda payload, _current, _next: EnergyRules.model_validate(payload).model_dump(),
    )
