import io
import base64
import os
import shutil
import subprocess
import uuid
import wave
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.account_auth_routes import ACCOUNT_MANAGER_EMAIL, ACCOUNT_VIEW_HEADER, COOKIE_NAME
from app.account_security import token_hash
from app.access_service import DISCUSSION_ACCESS, grant_resources
from app.database import Base, get_db
from app.legal_service import accept_current_legal_documents, current_legal_versions
from app import masterclass_discussion as discussion
from app import masterclass_discussion_push as push
from app.course_structure_routes import editor_payload
from app.course_structure_service import course_context, publish_course_structure
from app.models import AccountCredential, AccountSession, MasterclassDiscussionPost, MasterclassDiscussionProfile, MessengerAccount, Resource, User, UserAccess, UserEmail

BASE = discussion.day_path(4)
ORIGIN = "https://testserver"


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    settings = SimpleNamespace(masterclass_discussion_pilot=True, masterclass_discussion_push_enabled=True, masterclass_discussion_media_dir=str(tmp_path))
    monkeypatch.setattr(discussion, "get_settings", lambda: settings)
    monkeypatch.setattr(push, "get_settings", lambda: settings)
    engine = create_engine("sqlite://", connect_args={"check_same_thread":False}, poolclass=StaticPool)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(push, "SessionLocal", factory)
    with factory.begin() as db:
        for name, email in (("owner", ACCOUNT_MANAGER_EMAIL), ("member", "member@example.test"),
                            ("manager", "manager@example.test")):
            user = User(display_name=name, status="active")
            db.add(user)
            db.flush()
            db.add(UserEmail(user_id=user.id, email_original=email, email_normalized=email,
                             is_primary=True, source="test"))
            db.add(AccountCredential(user_id=user.id, password_hash="unused", password_version=1, issued_via="test"))
            db.add(AccountSession(
                user_id=user.id, token_hash=token_hash(name), password_version=1,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            ))
        db.add(MasterclassDiscussionPost(day_number=4, client_nonce="fixture", source_label="Учебный пример",
                                        body="Как отметить блюдо?", archived=True))

    from app import main
    monkeypatch.setattr(main, "SessionLocal", factory)
    app = FastAPI()
    app.middleware("http")(main.protect_native_account_host)
    app.include_router(discussion.router)

    def database():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = database

    def client(name=None):
        result = TestClient(app, base_url=ORIGIN, headers={"Origin":ORIGIN})
        if name:
            result.cookies.set(COOKIE_NAME, name)
        return result

    yield client, factory, settings
    engine.dispose()


def test_pilot_allows_only_direct_owner(pilot):
    client, factory, settings = pilot
    for name in (None, "member", "manager"):
        other = client(name)
        status = other.get(BASE + "/status").json()
        assert status == {"mode":"locked","notice":discussion.NOTICE}
        assert other.get(BASE + "/thread").status_code == 403
        assert other.get(BASE + "/posts/1/photo").status_code == 403
        assert other.post(BASE + "/read", json={"ids":[1]}).status_code == 403
    with factory() as db:
        member = db.scalar(select(User).join(UserEmail).where(UserEmail.email_normalized == "member@example.test"))
    direct = client("owner")
    assert direct.get(BASE + "/thread", headers={ACCOUNT_VIEW_HEADER:str(member.id)}).status_code == 403
    assert direct.get(BASE + "/status").json() == {"mode":"owner","unread":1,"total":1}
    assert direct.post(BASE + "/read", headers={"Origin":"https://elsewhere.test"}, json={"ids":[1]}).status_code == 403
    settings.masterclass_discussion_pilot = False
    assert direct.get(BASE + "/status").json() == {"mode":"off"}
    assert direct.get(BASE + "/thread").status_code == 403


def give_discussion_access(factory):
    with factory.begin() as db:
        member = db.scalar(select(User).join(UserEmail).where(UserEmail.email_normalized == "member@example.test"))
        member.access_review_status = "completed"
        accept_current_legal_documents(db, member.id, list(current_legal_versions()), source="test")
        for code in ("ACCESS_MASTERCLASS", DISCUSSION_ACCESS):
            db.add(Resource(code=code, name=code, status="active"))
        db.flush()
        grant_resources(
            db, member, ["ACCESS_MASTERCLASS", DISCUSSION_ACCESS], source="test",
            unlock_modes={"ACCESS_MASTERCLASS": "fully_unlocked"},
            start_modes={"ACCESS_MASTERCLASS": "open"},
        )
        db.flush()
        access = db.scalar(select(UserAccess).join(Resource).where(Resource.code == DISCUSSION_ACCESS))
        assert access.expires_at - access.granted_at == timedelta(days=30)


def test_lifetime_discussion_right_opens_discussions_and_push_until_revoked(pilot):
    client, factory, _ = pilot
    give_discussion_access(factory)
    with factory.begin() as db:
        right = db.scalar(select(UserAccess).join(Resource).where(Resource.code == DISCUSSION_ACCESS))
        member_id = right.user_id
        right.expires_at = None
    participant = client("member")
    assert participant.get(BASE + "/status").json()["mode"] == "member"
    assert participant.get(BASE + "/thread").status_code == 200
    with factory.begin() as db:
        assert push.can_receive_day(db, member_id, 4)
        right = db.scalar(select(UserAccess).join(Resource).where(Resource.code == DISCUSSION_ACCESS))
        right.revoked_at = datetime.now(UTC)
    assert participant.get(BASE + "/thread").status_code == 403
    with factory() as db:
        assert not push.can_receive_day(db, member_id, 4)


def test_discussion_access_expires_without_exposing_thread_or_attachments(pilot):
    client, factory, _ = pilot
    give_discussion_access(factory)
    participant = client("member")
    assert participant.get(BASE + "/status").json()["mode"] == "member"
    assert participant.get(BASE + "/thread").status_code == 200
    assert participant.post(BASE + "/read", json={"ids":[1]}).status_code == 200
    with factory.begin() as db:
        access = db.scalar(select(UserAccess).join(Resource).where(Resource.code == DISCUSSION_ACCESS))
        access.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert participant.get(BASE + "/status").json()["mode"] == "expired"
    assert participant.get(BASE + "/thread").status_code == 403
    assert participant.get(BASE + "/posts/1/photo").status_code == 403
    assert participant.post(BASE + "/read", json={"ids":[1]}).status_code == 403
    assert client("owner").get(BASE + "/thread").status_code == 200


def test_registered_account_profiles_are_initialized_once(pilot):
    client, factory, _ = pilot
    owner = client("owner")
    with factory.begin() as db:
        unregistered = User(display_name="CRM only", status="active")
        db.add(unregistered)
        db.flush()
        assert discussion.populate_registered_profiles(db) == 3
        assert db.get(MasterclassDiscussionProfile, unregistered.id) is None
    profile = owner.get(BASE + "/thread").json()["profile"]
    assert profile["name"] == "Сергей Воронцов" and profile["defaultName"] == "Сергей Воронцов"
    assert owner.put(BASE + "/profile", data={"name":"Сергей","about":"Мой профиль","visible":"true"}).status_code == 200
    with factory.begin() as db:
        assert discussion.populate_registered_profiles(db) == 0
    assert owner.get(BASE + "/thread").json()["profile"]["about"] == "Мой профиль"


def test_discussions_are_independent_and_private_for_all_days(pilot):
    client, factory, _ = pilot
    owner = client("owner")
    other_day = discussion.day_path(5)
    empty = owner.get(other_day + "/status")
    assert empty.json() == {"mode": "owner", "unread": 0, "total": 0}
    assert owner.get(discussion.day_path(999) + "/thread").status_code == 404
    assert client("member").get(other_day + "/status").json()["mode"] == "locked"
    assert client("member").get(other_day + "/thread").status_code == 403
    with factory.begin() as db:
        source = MasterclassDiscussionPost(day_number=5, client_nonce="other-archive", source_label="Архив",
                                           body="Другой день", archived=True)
        db.add(source)
        db.flush()
        other_post = source.id

    assert owner.get(other_day + "/thread").json()["firstUnread"] == other_post
    assert owner.post(other_day + "/read", json={"ids":[1]}).json()["unread"] == 1
    assert owner.post(other_day + "/read", json={"ids":[other_post]}).json()["unread"] == 0
    assert owner.get(other_day + "/status").json()["total"] == 1
    assert owner.get(BASE + "/status").json() == {"mode":"owner","unread":1,"total":1}
    assert owner.get(BASE + f"/thread?around={other_post}").status_code == 404
    assert owner.post(BASE + "/posts", data={"text":"Ответ","reply_to":other_post,"nonce":str(uuid.uuid4())}).status_code == 404

    first_data = {"text":"Сообщение пятого дня","nonce":str(uuid.uuid4())}
    sent = owner.post(other_day + "/posts", data=first_data).json()
    assert sent["total"] == 2 and sent["unread"] == 0
    assert sent["posts"][0]["isAuthor"] and sent["posts"][0]["isOwn"]
    assert owner.post(BASE + "/posts", data=first_data).json()["total"] == 2
    assert owner.post(BASE + "/posts", data=first_data).json()["total"] == 2
    assert owner.get(other_day + "/status").json()["total"] == 2


def test_marked_reply_is_one_post_and_read_is_idempotent(pilot):
    client, _, _ = pilot
    owner = client("owner")
    data = {"nonce":str(uuid.uuid4()),"text":"Ответ к вопросу","reply_to":1,"featured":"true"}
    response = owner.post(BASE + "/posts", data=data)
    assert response.status_code == 200, response.text
    answer = response.json()["posts"][-1]
    assert answer["marked"] and answer["replyTo"] == 1
    assert owner.post(BASE + "/posts", data=data).json()["posts"][-1]["id"] == answer["id"]
    thread = owner.get(BASE + "/thread").json()
    assert len(thread["posts"]) == thread["total"] == 2
    assert thread["answers"] == {"1":answer["id"]}
    assert thread["firstUnread"] == 1 and thread["unread"] == 1
    new = owner.post(BASE + "/posts", data=dict(data, nonce=str(uuid.uuid4()), text="Новый ответ")).json()
    assert new["answers"]["1"] != answer["id"]
    older = next(post for post in owner.get(BASE + "/thread").json()["posts"] if post["id"] == answer["id"])
    assert not older["marked"]
    for _ in range(2):
        assert owner.post(BASE + "/read", json={"ids":[1, answer["id"], 999]}).json() == {"unread":0}


def test_paginated_thread_counts_all_posts_and_finds_first_unread(pilot):
    client, factory, _ = pilot
    owner = client("owner")
    with factory.begin() as db:
        db.add_all(MasterclassDiscussionPost(day_number=4, client_nonce=f"old-{number}", body="Архив", archived=True)
                   for number in range(discussion.PAGE_SIZE))
    assert owner.post(BASE + "/read", json={"ids":[1]}).status_code == 200
    thread = owner.get(BASE + "/thread").json()
    assert len(thread["posts"]) == discussion.PAGE_SIZE
    assert thread["total"] == discussion.PAGE_SIZE + 1 and thread["more"]
    assert thread["firstUnread"] == 2
    assert thread["latestId"] == discussion.PAGE_SIZE + 1
    with factory.begin() as db:
        db.add(MasterclassDiscussionPost(day_number=5, client_nonce="other-day", body="Другой день"))
        db.add(MasterclassDiscussionPost(day_number=4, client_nonce="new-post", body="Новое сообщение"))
    update = owner.get(BASE + "/thread", params={"after": thread["latestId"]}).json()
    assert [post["text"] for post in update["posts"]] == ["Новое сообщение"]
    assert not update["more"]


def test_empty_thread_uses_zero_cursor_without_reloading_profile(pilot):
    client, factory, _ = pilot
    owner = client("owner")
    base = discussion.day_path(5)
    initial = owner.get(base + "/thread").json()
    assert initial["posts"] == [] and initial["latestId"] == 0
    with factory.begin() as db:
        db.add(MasterclassDiscussionPost(day_number=5, client_nonce="first-message", body="Первое сообщение"))
    update = owner.get(base + "/thread", params={"after": 0}).json()
    assert [post["text"] for post in update["posts"]] == ["Первое сообщение"]
    assert "profile" not in update and "player" not in update


def test_own_message_can_be_edited_and_removed_in_first_24_hours(pilot, monkeypatch):
    client, _, _ = pilot
    owner = client("owner")
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buffer, "PNG")
    sent = owner.post(BASE + "/posts", data={"nonce": str(uuid.uuid4()), "text": "Исходный текст"},
                      files={"photo": ("sample.png", buffer.getvalue(), "image/png")})
    post = sent.json()["posts"][-1]
    link = f"{BASE}/posts/{post['id']}"
    reply = owner.post(BASE + "/posts", data={
        "nonce": str(uuid.uuid4()), "text": "Ответ", "reply_to": post["id"],
    }).json()["posts"][-1]
    initial = owner.get(BASE + "/thread").json()
    assert client("member").patch(link, json={"text": "Чужая правка"}).status_code == 403
    assert owner.patch(link, headers={"Origin": "https://elsewhere.test"}, json={"text": "Правка"}).status_code == 403
    assert owner.patch(f"{discussion.day_path(5)}/posts/{post['id']}", json={"text": "Правка"}).status_code == 404
    edited = owner.patch(link, json={"text": "Исправленный текст"}).json()["posts"][0]
    assert edited["text"] == "Исправленный текст" and edited["photo"] == post["photo"]
    assert edited["changedAt"] and edited["editableUntil"] == post["editableUntil"]
    poll = {"after": initial["latestId"], "changed_since": initial["checkedAt"]}
    assert owner.get(BASE + "/thread", params=poll).json()["updates"] == [edited]

    # The deadline is computed from publication, even after an edit.
    deadline = datetime.fromisoformat(post["at"]) + timedelta(hours=24)
    assert datetime.fromisoformat(post["editableUntil"]) == deadline

    class Clock(datetime):
        current = deadline

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz)

    monkeypatch.setattr(discussion, "datetime", Clock)
    assert owner.patch(link, json={"text": "Поздно"}).status_code == 403
    assert owner.delete(link).status_code == 403
    Clock.current = deadline - timedelta(seconds=1)
    removed = owner.delete(link).json()
    assert removed["posts"][0]["removed"] and removed["total"] == initial["total"] - 1
    assert owner.delete(link).status_code == 200
    assert owner.get(post["photo"]).status_code == 404
    assert not (discussion.root() / f"post-{post['id']}.webp").exists()
    assert owner.get(BASE + "/thread", params=poll).json()["updates"][0]["removed"]
    messages = owner.get(BASE + "/thread", params={"around": reply["id"]}).json()["posts"]
    assert next(item for item in messages if item["id"] == post["id"]).keys() == {
        "id", "removed", "archived", "replyTo", "isOwn", "changedAt",
    }
    assert next(item for item in messages if item["id"] == reply["id"])["replyTo"] == post["id"]


def test_owner_can_hide_an_archived_message_but_cannot_edit_it(pilot):
    client, factory, _ = pilot
    owner = client("owner")
    assert owner.patch(BASE + "/posts/1", json={"text": "Правка"}).status_code == 403
    assert client("member").delete(BASE + "/posts/1").status_code == 403
    assert owner.delete(BASE + "/posts/1").status_code == 200
    assert owner.get(BASE + "/status").json() == {"mode": "owner", "unread": 0, "total": 0}
    with factory.begin() as db:
        author = db.scalar(select(User).where(User.display_name == "member"))
        post = MasterclassDiscussionPost(day_number=4, client_nonce="participant-post", body="Сообщение участника",
                                        author_id=author.id, photo=True)
        db.add(post)
        db.flush()
        post_id = post.id
    (discussion.root() / f"post-{post_id}.webp").write_bytes(b"private attachment")
    link = BASE + f"/posts/{post_id}"
    assert owner.patch(link, json={"text": "Чужая правка"}).status_code == 403
    hidden = owner.delete(link).json()["posts"][0]
    assert hidden["removed"] and "text" not in hidden and "photo" not in hidden
    assert owner.get(link + "/photo").status_code == 404
    with factory() as db:
        assert db.get(MasterclassDiscussionPost, post_id).body == "Сообщение участника"
    assert (discussion.root() / f"post-{post_id}.webp").exists()


def test_discussion_intro_comes_from_each_day_and_can_be_cleared(pilot):
    client, factory, _ = pilot
    owner = client("owner")
    assert "Расскажите о себе" in owner.get(discussion.day_path(1) + "/thread").json()["introduction"]
    assert "после материалов дня" in owner.get(BASE + "/thread").json()["introduction"]
    assert "Поделитесь результатом" in owner.get(discussion.day_path(20) + "/thread").json()["introduction"]
    with factory() as db:
        version = discussion.active_course_version(db)
        editor_days = editor_payload(db)["active"]["manifest"]["days"]
        assert {day["number"] for day in editor_days if "discussionIntro" in day} == {1, 20}
        manifest = {
            **version.payload,
            "days": [
                {**day, "discussionIntro": "" if day["number"] == 20 else "Сохранённый текст"}
                if day["number"] in {1, 4, 20} else day for day in version.payload["days"]
            ],
        }
        publish_course_structure(db, manifest=manifest, expected_version=version.version_no, admin="test")
        saved = editor_payload(db)["active"]["manifest"]["days"]
        assert {day["number"] for day in saved if "discussionIntro" in day} == {1, 20}
        assert saved[19]["discussionIntro"] == ""
        assert all("discussionIntro" not in day for day in course_context(db).manifest["days"])
    assert owner.get(discussion.day_path(1) + "/thread").json()["introduction"] == "Сохранённый текст"
    assert "после материалов дня" in owner.get(BASE + "/thread").json()["introduction"]
    assert owner.get(discussion.day_path(20) + "/thread").json()["introduction"] == ""


@pytest.mark.parametrize("day_number", [8, 16, 19])
def test_discussion_unavailable_on_selected_days(pilot, day_number):
    client, factory, _ = pilot
    give_discussion_access(factory)
    for who in ("owner", "member"):
        viewer = client(who)
        path = discussion.day_path(day_number)
        assert viewer.get(path + "/status").json() == {"mode": "off"}
        denied = {404} if who == "owner" else {403, 404}
        assert viewer.get(path + "/thread").status_code in denied
        assert viewer.post(path + "/posts", data={"nonce": str(uuid.uuid4()), "text": "Вопрос"}).status_code in denied


def test_profile_and_private_photo_are_bound_to_native_account(pilot):
    client, _, _ = pilot
    owner = client("owner")
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buffer, "PNG")
    picture = ("image.png", buffer.getvalue(), "image/png")
    profile = owner.put(BASE + "/profile", data={"name":"Сергей","about":"Мой профиль","visible":"true"},
                        files={"photo":picture}).json()["profile"]
    assert profile["name"] == "Сергей" and profile["about"] == "Мой профиль"
    assert client("member").get(profile["avatar"]).status_code == 403
    assert owner.get(profile["avatar"]).headers["content-type"] == "image/webp"
    profile_on_another_day = owner.get(discussion.day_path(5) + "/thread").json()["profile"]
    assert profile_on_another_day["name"] == "Сергей" and profile_on_another_day["about"] == "Мой профиль"
    assert owner.get(profile_on_another_day["avatar"]).status_code == 200
    entry = owner.post(BASE + "/posts", data={"nonce":str(uuid.uuid4())}, files={"photo":picture}).json()["posts"][0]
    content = owner.get(entry["photo"], headers={"Range":"bytes=0-9"})
    assert content.status_code == 206 and len(content.content) == 10
    assert content.headers["cache-control"] == "private, no-store"
    assert client("member").get(entry["photo"]).status_code == 403
    assert owner.get(entry["photo"].replace(BASE, discussion.day_path(5))).status_code == 404
    assert owner.put(BASE + "/profile", data={"name":"Сергей","visible":"false"}).json()["profile"] is None
    assert owner.get(profile["avatar"]).status_code == 404
    removed = owner.put(BASE + "/profile", data={"name":"Сергей","visible":"true","remove_photo":"true"})
    assert removed.json()["avatar"] is None
    assert owner.get(profile["avatar"]).status_code == 404


def test_participant_identity_is_visible_only_in_owner_session(pilot):
    client, factory, _ = pilot
    owner, member = client("owner"), client("member")
    now = datetime.now(UTC)
    with factory.begin() as db:
        participant = db.scalar(select(User).where(User.display_name == "member"))
        participant.display_name = "Имя из аккаунта"
        member_id = participant.id
        db.add_all([
            UserEmail(user_id=member_id, email_original="Secondary@example.test",
                      email_normalized="secondary@example.test", is_primary=False, source="test"),
            MasterclassDiscussionProfile(user_id=member_id, display_name="Смелая лиса", visible=True),
            MessengerAccount(user_id=member_id, platform="telegram", platform_user_id="100",
                             username="old_nick", linked_at=now - timedelta(days=1), is_deliverable=False, source="test"),
            MessengerAccount(user_id=member_id, platform="telegram", platform_user_id="101",
                             username="linked_nick", linked_at=now, is_deliverable=True, source="test"),
            MessengerAccount(user_id=member_id, platform="max", platform_user_id="102",
                             username="max_nick", linked_at=now, is_deliverable=True, source="test"),
            MasterclassDiscussionPost(day_number=4, author_id=member_id, client_nonce="identity", body="Вопрос"),
        ])

    thread = owner.get(BASE + "/thread")
    assert thread.headers["cache-control"] == "private, no-store"
    assert "ownerIdentity" not in thread.json()["posts"][0]
    question = thread.json()["posts"][1]
    assert question["name"] == "Смелая лиса"
    identity = {"name":"Имя из аккаунта","email":"member@example.test","telegram":"linked_nick","telegramLinked":True}
    assert question["ownerIdentity"] == identity
    answer = owner.post(BASE + "/posts", data={
        "text":"Ответ", "reply_to":question["id"], "nonce":str(uuid.uuid4()),
    })
    assert answer.headers["cache-control"] == "private, no-store"
    assert answer.json()["posts"][0]["ownerIdentity"] == identity
    assert member.get(BASE + "/thread").status_code == 403

    give_discussion_access(factory)
    public_thread = member.get(BASE + "/thread")
    assert public_thread.status_code == 200
    assert public_thread.json()["posts"][1]["name"] == "Смелая лиса"
    for post in public_thread.json()["posts"] + public_thread.json()["related"]:
        assert "ownerIdentity" not in post
    assert "linked_nick" not in public_thread.text and "member@example.test" not in public_thread.text
    assert owner.get(BASE + "/thread", headers={ACCOUNT_VIEW_HEADER:str(member_id)}).status_code == 403


def test_empty_display_name_has_stable_two_word_alias(pilot):
    client, _, _ = pilot
    owner = client("owner")
    names = []
    for about in ("Первое описание", "Другое описание"):
        saved = owner.put(BASE + "/profile", data={"name":"", "about":about, "visible":"true"})
        assert saved.status_code == 200
        names.append(saved.json()["profile"]["name"])
    assert names[0] == names[1]
    assert len(names[0].split()) == 2
    assert names[0] != "Сергей Воронцов"


def test_posts_from_participants_without_profiles_have_distinct_aliases(pilot):
    client, factory, _ = pilot
    with factory.begin() as db:
        for number in (1, 2):
            user = User(id=uuid.UUID(int=number), display_name=f"Имя из аккаунта {number}", status="active")
            db.add(user)
            db.flush()
            db.add(MasterclassDiscussionPost(day_number=4, author_id=user.id, client_nonce=f"alias-{number}",
                                              body=f"Вопрос {number}", archived=False))
    owner = client("owner")
    entries = owner.get(BASE + "/thread").json()["posts"]
    aliases = [entry["name"] for entry in entries if entry["text"].startswith("Вопрос ")]
    assert len(set(aliases)) == 2 and all(len(name.split()) == 2 for name in aliases)
    assert owner.get(BASE + "/thread").json()["posts"] == entries
    assert entries[0]["name"] == "Учебный пример"


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                    reason="audio conversion and inspection are installed in the target image")
def test_voice_transcodes_and_supports_ranges(pilot):
    client, _, _ = pilot
    owner = client("owner")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        out.writeframes(b"\x10\x02" * 8000)
    sample = ("test.wav", buffer.getvalue(), "audio/wav")
    preview = owner.post(BASE + "/voice-preview", files={"voice":sample})
    assert preview.status_code == 200 and preview.headers["content-type"] == "audio/mpeg"
    answer = owner.post(BASE + "/posts", data={"nonce":str(uuid.uuid4())}, files={"voice":sample})
    assert answer.status_code == 200, answer.text
    uri = answer.json()["posts"][0]["voice"]
    assert owner.get(uri, headers={"Range":"bytes=0-31"}).status_code == 206
    for audio in (preview.content, owner.get(uri).content):
        bitrate = subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=bit_rate",
             "-of", "default=noprint_wrappers=1:nokey=1", "pipe:0"],
            input=audio,
        )
        assert bitrate.strip() == b"128000"
    assert client("member").get(uri).status_code == 403


def test_participant_flow_uses_account_defaults_and_queues_owner_notice(pilot, monkeypatch):
    client, _, _ = pilot
    owner, participant = client("owner"), client("member")
    day = discussion.day_path(5)
    key = owner.post(day + "/push/key").json()["key"]
    subscription = {
        "endpoint":"https://fcm.googleapis.com/fcm/send/discussion-owner",
        "keys":{"p256dh":key, "auth":base64.urlsafe_b64encode(b"1" * 16).decode().rstrip("=")},
        "replies":True, "new_posts":True,
    }
    assert owner.put(day + "/push/subscription", json=subscription).status_code == 200
    assert participant.get(day + "/thread").status_code == 403

    # Exercise participant behavior in the isolated test app while keeping the production gate closed.
    monkeypatch.setattr(discussion, "owner", discussion.native_session_actor)
    initial = participant.get(day + "/thread").json()
    default = initial["profile"]["defaultName"]
    assert len(default.split()) == 2 and not initial["canAuthor"]
    outgoing = participant.post(day + "/posts", data={"text":"Вопрос участника","nonce":str(uuid.uuid4())})
    assert outgoing.status_code == 200
    question = outgoing.json()["posts"][0]
    assert question["isOwn"] and not question["isAuthor"] and question["name"] == default
    denied = participant.post(day + "/posts", data={
        "text":"Недопустимая отметка","nonce":str(uuid.uuid4()),"reply_to":question["id"],"featured":"true",
    })
    assert denied.status_code == 403
    received = owner.get(day + "/thread").json()
    assert received["unread"] == 1 and not received["posts"][0]["isOwn"]
    sent = []
    monkeypatch.setattr(push, "webpush", lambda **kwargs: sent.append(kwargs))
    assert push.deliver_one()
    assert len(sent) == 1 and "course_day=5" in sent[0]["data"]
    assert not push.deliver_one()


def test_member_push_rechecks_active_day_access_at_delivery(pilot, monkeypatch):
    client, factory, _ = pilot
    give_discussion_access(factory)
    owner, participant, other = client("owner"), client("member"), client("manager")
    day = discussion.day_path(5)
    key = owner.post(day + "/push/key").json()["key"]
    keys = {"p256dh": key, "auth": base64.urlsafe_b64encode(b"1" * 16).decode().rstrip("=")}
    for browser, label in ((participant, "participant"), (other, "other")):
        body = {"endpoint": f"https://fcm.googleapis.com/fcm/send/{label}", "keys": keys,
                "replies": True, "new_posts": True}
        assert browser.put(day + "/push/subscription", json=body).status_code == 200
    question = participant.post(day + "/posts", data={"text": "Вопрос", "nonce": str(uuid.uuid4())})
    assert question.status_code == 200
    post_id = question.json()["posts"][0]["id"]
    reply = {"text": "Ответ", "reply_to": post_id, "nonce": str(uuid.uuid4())}
    assert owner.post(day + "/posts", data=reply).status_code == 200
    sent = []
    monkeypatch.setattr(push, "webpush", lambda **kwargs: sent.append(kwargs))
    assert push.deliver_one()
    assert len(sent) == 1
    assert sent[0]["subscription_info"]["endpoint"].endswith("/participant")
    assert '"kind": "reply"' in sent[0]["data"]
    assert not push.deliver_one()

    assert owner.post(day + "/posts", data=dict(reply, nonce=str(uuid.uuid4()))).status_code == 200
    with factory.begin() as db:
        access = db.scalar(select(UserAccess).join(Resource).where(Resource.code == DISCUSSION_ACCESS))
        access.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert push.deliver_one()
    assert len(sent) == 1
    assert not push.deliver_one()
    assert owner.post(day + "/posts", data=dict(reply, nonce=str(uuid.uuid4()))).status_code == 200
    assert not push.deliver_one()


def test_webpush_checks_provider_and_delivers_synchronously_in_test_queue(pilot, monkeypatch):
    client, _, _ = pilot
    owner = client("owner")
    config = owner.post(BASE + "/push/key")
    assert config.status_code == 200 and len(config.json()["key"]) == 87
    keys = {"p256dh":config.json()["key"], "auth":base64.urlsafe_b64encode(b"1" * 16).decode().rstrip("=")}
    body = {"endpoint":"https://localhost/push","keys":keys,"replies":True,"new_posts":False}
    assert owner.put(BASE + "/push/subscription", json=body).status_code == 422
    body["endpoint"] = "https://fcm.googleapis.com/fcm/send/test"
    assert owner.put(BASE + "/push/subscription", json=body).status_code == 200
    endpoint = {"endpoint":body["endpoint"]}
    options = owner.post(BASE + "/push/preferences", json=endpoint).json()
    assert options == {"enabled":True,"replies":True,"new_posts":False}
    message = {"endpoint":body["endpoint"],"kind":"reply","nonce":str(uuid.uuid4())}
    assert client("member").post(BASE + "/push/test", json=message).status_code == 403
    for _ in range(2):
        assert owner.post(BASE + "/push/test", json=message).status_code == 200
    sent = []
    monkeypatch.setattr(push, "webpush", lambda **kwargs: sent.append(kwargs))
    assert push.deliver_one()
    assert len(sent) == 1 and "discussion_post=1" in sent[0]["data"]
    assert not push.deliver_one()
    other_endpoint = {"endpoint":"https://fcm.googleapis.com/fcm/send/other-device"}
    assert owner.put(BASE + "/push/subscription", json=dict(body, **other_endpoint)).status_code == 200
    assert owner.put(BASE + "/push/subscription", json=dict(body, replies=False, new_posts=True)).status_code == 200
    assert owner.post(BASE + "/push/preferences", json=endpoint).json() == {
        "enabled":True,"replies":False,"new_posts":True,
    }
    assert owner.request("DELETE", BASE + "/push/subscription", json=endpoint).status_code == 200
    defaults = owner.post(BASE + "/push/preferences", json=endpoint).json()
    assert defaults == {"enabled":False,"replies":True,"new_posts":True}
    assert owner.post(BASE + "/push/preferences", json=other_endpoint).json() == options


def test_notification_consent_is_available_to_signed_in_accounts_with_delivery_off(pilot):
    client, factory, settings = pilot
    settings.masterclass_discussion_push_enabled = False
    settings.masterclass_discussion_pilot = False
    member, manager = client("member"), client("manager")
    assert member.get(BASE + "/push/status").json() == {"available": True, "delivery_enabled": False}
    key = member.post(BASE + "/push/key").json()["key"]
    body = {
        "endpoint": "https://fcm.googleapis.com/fcm/send/member-consent",
        "keys": {"p256dh": key, "auth": base64.urlsafe_b64encode(b"1" * 16).decode().rstrip("=")},
        "replies": True, "new_posts": False,
    }
    endpoint = {"endpoint": body["endpoint"]}
    assert member.put(BASE + "/push/subscription", json=body).status_code == 200
    assert member.post(BASE + "/push/preferences", json=endpoint).json() == {
        "enabled": True, "replies": True, "new_posts": False,
    }
    assert manager.post(BASE + "/push/preferences", json=endpoint).json()["enabled"] is False
    assert manager.request("DELETE", BASE + "/push/subscription", json=endpoint).status_code == 200
    assert member.post(BASE + "/push/preferences", json=endpoint).json()["enabled"] is True
    assert member.put(BASE + "/push/subscription", json=dict(body, replies=False, new_posts=True)).status_code == 200
    assert member.post(BASE + "/push/preferences", json=endpoint).json()["new_posts"] is True
    with factory() as db:
        assert db.scalars(select(push.Delivery)).all() == []
    assert member.request("DELETE", BASE + "/push/subscription", json=endpoint).status_code == 200
    assert member.post(BASE + "/push/preferences", json=endpoint).json()["enabled"] is False
    assert member.get(BASE + "/thread").status_code == 403


def test_notification_consent_requires_own_session_and_same_origin(pilot):
    client, factory, _ = pilot
    anonymous, member, owner = client(), client("member"), client("owner")
    assert anonymous.get(BASE + "/push/status").status_code == 401
    assert anonymous.post(BASE + "/push/key").status_code == 401
    with factory() as db:
        target = db.scalar(select(User).where(User.display_name == "member"))
    for actor in (owner, member):
        assert actor.get(BASE + "/push/status", headers={ACCOUNT_VIEW_HEADER: str(target.id)}).status_code == 403
        assert actor.post(BASE + "/push/key", headers={"Origin": "https://elsewhere.test"}).status_code == 403
    assert member.get(BASE + "/push/status").status_code == 200


def test_delivery_off_blocks_existing_queue_and_test_messages(pilot, monkeypatch):
    client, factory, settings = pilot
    owner = client("owner")
    key = owner.post(BASE + "/push/key").json()["key"]
    body = {
        "endpoint": "https://fcm.googleapis.com/fcm/send/paused-delivery",
        "keys": {"p256dh": key, "auth": base64.urlsafe_b64encode(b"1" * 16).decode().rstrip("=")},
        "replies": True, "new_posts": True,
    }
    assert owner.put(BASE + "/push/subscription", json=body).status_code == 200
    probe = {"endpoint": body["endpoint"], "kind": "reply", "nonce": str(uuid.uuid4())}
    assert owner.post(BASE + "/push/test", json=probe).status_code == 200
    with factory() as db:
        pending_ids = list(db.scalars(select(push.Delivery.id)))
    assert len(pending_ids) == 1
    settings.masterclass_discussion_push_enabled = False
    assert owner.post(BASE + "/push/test", json=dict(probe, nonce=str(uuid.uuid4()))).status_code == 409
    sent = []
    monkeypatch.setattr(push, "webpush", lambda **kwargs: sent.append(kwargs))
    assert push.deliver_one() is False
    assert sent == []
    monkeypatch.setattr(discussion, "owner", discussion.native_session_actor)
    assert client("member").post(BASE + "/posts", data={"text": "Без уведомления", "nonce": str(uuid.uuid4())}).status_code == 200
    with factory() as db:
        assert list(db.scalars(select(push.Delivery.id))) == pending_ids
        assert not db.get(push.Delivery, pending_ids[0]).processed


def test_browser_subscription_moves_to_current_account_without_old_queue(pilot):
    client, factory, settings = pilot
    owner, member = client("owner"), client("member")
    key = owner.post(BASE + "/push/key").json()["key"]
    keys = {"p256dh": key, "auth": base64.urlsafe_b64encode(b"1" * 16).decode().rstrip("=")}
    body = {"endpoint": "https://fcm.googleapis.com/fcm/send/shared-browser", "keys": keys,
            "replies": True, "new_posts": True}
    assert owner.put(BASE + "/push/subscription", json=body).status_code == 200
    assert owner.post(BASE + "/push/test", json={
        "endpoint": body["endpoint"], "kind": "reply", "nonce": str(uuid.uuid4()),
    }).status_code == 200
    settings.masterclass_discussion_push_enabled = False
    bad_keys = dict(keys, auth=base64.urlsafe_b64encode(b"2" * 16).decode().rstrip("="))
    assert member.put(BASE + "/push/subscription", json=dict(body, keys=bad_keys)).status_code == 409
    assert owner.post(BASE + "/push/preferences", json={"endpoint": body["endpoint"]}).json()["enabled"] is True
    assert member.put(BASE + "/push/subscription", json=body).status_code == 200
    assert member.put(BASE + "/push/subscription", json=body).status_code == 200
    assert owner.post(BASE + "/push/preferences", json={"endpoint": body["endpoint"]}).json()["enabled"] is False
    assert owner.request("DELETE", BASE + "/push/subscription", json={"endpoint": body["endpoint"]}).status_code == 200
    assert member.post(BASE + "/push/preferences", json={"endpoint": body["endpoint"]}).json()["enabled"] is True
    with factory() as db:
        assert len(db.scalars(select(push.Subscription)).all()) == 1
        assert all(item.processed for item in db.scalars(select(push.Delivery)).all())
