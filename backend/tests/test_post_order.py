import os

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.main import app
from app.models import ManagedDocumentVersion
from app.post_order import SaveOrder, Snapshot, read_board, save_board, seed


def test_private_board():
    with TestClient(app) as client:
        assert 'data-admin-workspace="post-order"' not in client.get("/admin/post-order").text
        for path in ("/admin/static/post-order.js", "/admin/static/post-order.css", "/admin/api/post-order"):
            assert client.get(path).status_code == 401
        assert client.put("/admin/api/post-order", json={}).status_code == 401


def test_source_and_order_are_separate():
    engine = create_engine("sqlite:///:memory:")
    ManagedDocumentVersion.__table__.create(engine)
    card = dict(name="Пример", ref="№1", extra="", body="Текст", url="", photo="",
                previous=None, notes=[], approved=(True, True, True), review=False, outdated=False,
                external=False, sourceRef="№1", number=1)
    slot = dict(id="p1", name="Пример", pin=True)
    order = dict(channel=[[slot], [], []], bot=[[], [], []])
    source = Snapshot.model_validate(dict(cards={"p1": card}, order=order))
    with Session(engine) as db:
        with pytest.raises(HTTPException) as missing:
            read_board(db)
        assert missing.value.status_code == 404
        seed(db, source, "admin")
        db.commit()
        with pytest.raises(ValueError):
            seed(db, source, "admin")
        draft = SaveOrder(version=1, order=source.order.model_copy(deep=True))
        draft.order.channel[1].append(draft.order.channel[0][0].model_copy(update={"pin": False}))
        assert save_board(db, draft, "admin") == {"version": 2}
        with pytest.raises(HTTPException) as stale:
            save_board(db, draft, "admin")
        assert stale.value.status_code == 409
        db.rollback()
        with pytest.raises(ValidationError):
            SaveOrder.model_validate(dict(version=2, order=order, cards={}))
        draft.version = 2
        draft.order.channel[1][0].id = "p999"
        with pytest.raises(HTTPException) as invalid:
            save_board(db, draft, "admin")
        assert invalid.value.status_code == 422
        for version in range(2, 26):
            draft.version = version
            draft.order.channel[1][0].id = "p1"
            draft.order.channel[1][0].name = str(version)
            save_board(db, draft, "admin")
        board = read_board(db)
        assert board["original"] == order
        assert board["cards"]["p1"]["body"] == "Текст"
        assert board["version"] == 26
        assert save_board(db, SaveOrder(version=26, order=source.order), "admin") == {"version": 27}
        assert read_board(db)["order"] == order
