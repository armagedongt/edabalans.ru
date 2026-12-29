"""Private planning board. Only the order and local titles are writable."""
import re
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.managed_documents import active_document, document_hash, publish_document
from app.models import ManagedDocumentVersion

TYPE = "post-order"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Slot(Model):
    id: str = Field(pattern=r"^(?:p[1-9][0-9]{0,4}|blank)$")
    name: str = Field(max_length=500)
    pin: bool


Column = Annotated[list[Slot], Field(max_length=400)]
Columns = Annotated[list[Column], Field(min_length=3, max_length=3)]


class Order(Model):
    channel: Columns
    bot: Columns

    @model_validator(mode="after")
    def check_pins(self):
        for column in self.channel + self.bot:
            if sum(slot.pin for slot in column) > 1:
                raise ValueError("one pin per column")
        return self


class SaveOrder(Model):
    version: int = Field(ge=1)
    order: Order


class Previous(Model):
    name: str
    pos: str
    body: str


class Card(Model):
    name: str
    ref: str
    extra: str
    body: str
    url: str
    photo: str
    previous: Previous | None
    notes: list[str]
    approved: tuple[bool, bool, bool]
    review: bool
    outdated: bool
    external: bool
    sourceRef: str
    number: int

    @model_validator(mode="after")
    def check_urls(self):
        for url in (self.url, self.photo):
            if url and not re.fullmatch(r"https://t\.me/(?:Fitness_Talks|c/[0-9]+|vrgrgf)/[0-9]+", url):
                raise ValueError("invalid post URL")
        return self


class Snapshot(Model):
    cards: dict[str, Card]
    order: Order


def seed(db: Session, snapshot: Snapshot, actor: str) -> None:
    """Import once, in the caller's transaction, after checking the backup."""
    ids = [slot.id for column in snapshot.order.channel + snapshot.order.bot for slot in column]
    if len(ids) != len(snapshot.cards) or set(ids) != set(snapshot.cards) or "blank" in ids:
        raise ValueError("invalid source order")
    if any(active_document(db, TYPE, key) for key in ("source", "working")):
        raise ValueError("board already initialized")
    for key, payload in (("source", snapshot.model_dump()), ("working", snapshot.order.model_dump())):
        db.add(ManagedDocumentVersion(
            document_type=TYPE, document_key=key, schema_version=1,
            version_no=1, payload=payload, content_hash=document_hash(payload),
            is_active=True, created_by=actor,
        ))
    db.flush()


def read_board(db: Session) -> dict:
    source = active_document(db, TYPE, "source")
    current = active_document(db, TYPE, "working")
    if not source or not current:
        raise HTTPException(404, "Порядок постов ещё не загружен")
    return {"version": current.version_no, "order": current.payload,
            "original": source.payload["order"], "cards": source.payload["cards"]}


def save_board(db: Session, body: SaveOrder, actor: str) -> dict:
    board = read_board(db)
    original = board["original"]
    for name in ("channel", "bot"):
        ids = {card["id"] for col in original[name] for card in col}
        pins = {card["id"] for col in original[name] for card in col if card["pin"]}
        for column in getattr(body.order, name):
            for slot in column:
                if slot.id not in ids and slot.id != "blank":
                    raise HTTPException(422, "Карточка не относится к этой доске")
                if slot.pin and slot.id not in pins:
                    raise HTTPException(422, "Нельзя назначить новый закреп")
    revision = publish_document(
        db, document_type=TYPE, document_key="working", schema_version=1,
        expected_version=body.version, payload=body.order.model_dump(), admin=actor,
    )
    return {"version": revision.version_no}
