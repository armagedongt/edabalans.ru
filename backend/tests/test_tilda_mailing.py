from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from sqlalchemy import select

from test_account_password_auth import setup, settings
from app import account_onboarding_service as delivery
from app.main import app
from app.models import AccountOnboarding, AdminAppEdit, Resource, User, UserAccess, UserEmail


def test_retired_campaign_history_and_rights_remain_in_crm(monkeypatch):
    client, factory = setup()
    now = datetime.now(timezone.utc)
    body = {"email": "archived@example.test", "subject": "Сохранённая тема",
            "message_text": "Сохранённое письмо"}
    with factory() as db:
        recipient = User(display_name="Archive fixture")
        other = User(display_name="Other fixture")
        resource = Resource(code="ACCESS_RECIPES", name="Recipes", status="active")
        db.add_all([recipient, other, resource])
        db.flush()
        db.add(UserAccess(user_id=recipient.id, resource_id=resource.id,
                          source="test", granted_at=now))
        letter = AccountOnboarding(user_id=recipient.id, delivery_mode="tilda_transfer",
                                   email_status="sent", email_sent_at=now,
                                   expires_at=now + timedelta(days=1),
                                   claim_bundle_encrypted=delivery._encrypt_bundle(body, settings()))
        excluded = AccountOnboarding(user_id=recipient.id, delivery_mode="tilda_transfer",
                                   email_status="excluded", expires_at=now + timedelta(days=1),
                                   claim_bundle_encrypted=delivery._encrypt_bundle(body, settings()))
        ordinary = AccountOnboarding(user_id=recipient.id, delivery_mode="admin_message",
                                   email_status="sent", expires_at=now + timedelta(days=1),
                                   claim_bundle_encrypted=delivery._encrypt_bundle(body, settings()))
        db.add_all([letter, excluded, ordinary])
        db.flush()
        db.add(AdminAppEdit(admin_username="fixture", target_user_id=recipient.id, app_code="crm",
                            action="launch_tilda_letter", details={"delivery_id": str(letter.id)}))
        db.commit()
        user_id, other_id, letter_id, excluded_id, ordinary_id = recipient.id, other.id, letter.id, excluded.id, ordinary.id
    path = f"/admin/api/users/{user_id}"
    url = f"{path}/tilda-transfer-letters/{letter_id}"
    assert client.get(url).status_code == 401
    assert client.post("/admin/api/login", json={"username": "admin@example.com",
                                                "password": "test-admin-password"}).status_code == 200
    profile = client.get(path).json()
    history = {row["id"]: row for row in profile["tilda_transfer_letters"]}
    assert set(history) == {str(letter_id), str(excluded_id)}
    assert history[str(letter_id)]["status"] == "sent"
    assert history[str(letter_id)]["sent_at"]
    assert history[str(excluded_id)]["status"] == "excluded"
    assert history[str(excluded_id)]["sent_at"] is None
    assert all("message_text" not in row for row in history.values())
    assert client.get(f"{path}/tilda-transfer-letters/{ordinary_id}").status_code == 404
    assert any(row["code"] == "ACCESS_RECIPES" for row in profile["accesses"])
    assert client.get(f"/admin/api/users/{other_id}/tilda-transfer-letters/{letter_id}").status_code == 404
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["recipient"] == body["email"]
    assert response.json()["subject"] == body["subject"]
    assert response.json()["text"] == body["message_text"]
    assert [event["action"] for event in response.json()["audit"]] == ["launch_tilda_letter"]
    navigation = client.get("/admin/api/navigation").json()
    assert all(entry["url"] != "/admin/tilda-mailing" for module in navigation["modules"]
               for entry in module["admin_catalog"])
    assert client.get("/admin/tilda-mailing").status_code == 404
    assert client.get("/admin/api/tilda-mailing").status_code == 404
    retired_detail = f"/admin/api/tilda-mailing/{letter_id}"
    assert client.get(retired_detail).status_code == 404
    assert client.put(retired_detail, json={
        "subject": "Retired", "text": "No changes", "included": True,
    }).status_code == 404
    assert client.get("/admin/tilda-mailing/tilda-mailing.js").status_code == 404
    assert client.post("/admin/api/tilda-mailing/launch", json={"expected_count": 1, "confirm_send": True}).status_code == 404
    with factory() as db:
        original = db.get(AccountOnboarding, letter_id)
        assert original.email_status == "sent"
        assert delivery._decrypt_bundle(original.claim_bundle_encrypted, settings()) == body
        assert set(db.scalars(select(AdminAppEdit.action).where(AdminAppEdit.target_user_id == user_id))) == {
            "launch_tilda_letter", "view_tilda_letter"
        }
    app.dependency_overrides.clear()


def test_retired_pending_letters_cannot_send_and_regular_mail_still_sends(monkeypatch):
    _, factory = setup()
    monkeypatch.setattr(delivery, "SessionLocal", factory)
    sender = Mock()
    monkeypatch.setattr(delivery, "_send_message", sender)
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = User(display_name="Worker fixture")
        db.add(user)
        db.flush()
        db.add(UserEmail(user_id=user.id, email_original="worker@example.test",
                         email_normalized="worker@example.test", source="fixture"))
        archived = AccountOnboarding(user_id=user.id, delivery_mode="tilda_transfer",
                                     email_status="pending", expires_at=now + timedelta(days=1),
                                     claim_bundle_encrypted=delivery._encrypt_bundle(
                                         {"email": "worker@example.test", "subject": "Retired", "message_text": "Old"}, settings()))
        active = AccountOnboarding(user_id=user.id, delivery_mode="admin_message",
                                   email_status="pending", expires_at=now + timedelta(days=1),
                                   claim_bundle_encrypted=delivery._encrypt_bundle(
                                       {"email": "worker@example.test", "message_text": "Current"}, settings()))
        db.add_all([archived, active])
        db.commit()
        archived_id, active_id = archived.id, active.id
    assert delivery.process_due_account_email(settings()) is True
    assert delivery.process_due_account_email(settings()) is False
    sender.assert_called_once()
    assert "Current" in sender.call_args.args[0].get_content()
    with factory() as db:
        assert db.get(AccountOnboarding, archived_id).email_status == "pending"
        assert db.get(AccountOnboarding, active_id).email_status == "sent"
    app.dependency_overrides.clear()
