from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.crm_history import add_question, evidence_for, questions, set_question_state, unassigned_evidence
from app.database import Base
from app.importers.crm_history import apply_plan, plan
from app.models import Payment, User


def test_history_import_keeps_payment_and_admin_decision_on_replay():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(display_name="First")
        existing_payment = Payment(source="test", external_order_id="test", product_name_raw="Test",
                                   amount=Decimal("1000.00"), payment_status="paid")
        db.add_all([user, existing_payment])
        db.flush()
        owner = str(user.id)
        package = {
            "schema": 1,
            "evidence": [
                {"key": "receipt/1", "owner": owner, "state": "archive",
                 "source": "test", "data": {"amount": "1000.00", "url": "https://docs.google.com/example"}},
                {"key": "receipt/2", "owner": None, "state": "archive",
                 "source": "test", "data": {"amount": "2000.00", "url": "https://docs.google.com@example.org/example"}},
            ],
            "issues": [{"key": "issue/1", "owner": owner, "state": "open",
                        "source": "Оплата", "data": {"caption": "Уточнить состав", "note": ""}}],
            "names": [{"owner": owner, "before": "First", "after": "Сергей"}],
            "payment_links": [{"payment_id": str(existing_payment.id), "owner": owner,
                               "amount": "1000.00", "source": "test"}],
        }
        counts, problems, records, links, names = plan(db, package)
        assert not problems
        assert counts == {"evidence_insert": 2, "issues_insert": 1, "payment_links_update": 1, "names_update": 1}
        apply_plan(db, records, links, names)
        db.commit()
        listed = questions(db, "open", 0, 10)["rows"]
        assert len(listed) == 1
        question_id = listed[0]["id"]
        updated = set_question_state(db, UUID(question_id), "closed", "Подтверждено", 0, "test")
        assert updated["version"] == 1
        with pytest.raises(ValueError, match="Вопрос изменился"):
            set_question_state(db, UUID(question_id), "open", "Старая заметка", 0, "test")
        db.commit()
        counts, problems, records, links, names = plan(db, package)
        assert not (problems or records or links or names)
        assert counts == {"evidence_existing": 2, "issues_existing": 1, "payment_links_existing": 1, "names_existing": 1}
        assert questions(db, "closed", 0, 10)["rows"][0]["note"] == "Подтверждено"
        assert evidence_for(db, user.id)[0]["data"]["amount"] == "1000.00"
        assert evidence_for(db, user.id)[0]["source_link"] == "https://docs.google.com/example"
        assert unassigned_evidence(db, 0, 10)["rows"][0]["data"]["amount"] == "2000.00"
        assert "source_link" not in unassigned_evidence(db, 0, 10)["rows"][0]
        assert existing_payment.user_id == user.id

        other = User(display_name="Someone else")
        db.add(other)
        db.flush()
        existing_payment.user_id = other.id
        db.flush()
        _, problems, _, links, _ = plan(db, package)
        assert problems == [{"payment_id": str(existing_payment.id), "reason": "Платёж изменился или уже закреплён за другой карточкой"}]
        assert not links


def test_manual_question_without_customer_is_persisted():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        add_question(db, "Платёж без аккаунта", "Нужен подтверждённый контакт", None, "test")
        db.commit()
    with Session(engine) as db:
        result = questions(db, "open", 0, 10, "Ручной вопрос")
        assert result["rows"][0]["owner"] is None
        assert result["state_counts"] == {"open": 1, "deferred": 0, "closed": 0}
        assert result["category_counts"] == {"Ручной вопрос": 1}
        assert questions(db, "open", 0, 10, "Оплата")["rows"] == []
