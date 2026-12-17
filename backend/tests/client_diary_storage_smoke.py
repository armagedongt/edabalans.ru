"""Run only in an isolated Linux container with synthetic RO source/RW volumes.

No production credentials, database or client files may be mounted for this check.
The caller supplies only the documented synthetic source and legacy share fixture.
"""
import io
import os
from pathlib import Path
import stat
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from hashlib import sha256

assert os.environ.get("CLIENT_DIARY_STORAGE_SYNTHETIC") == "1"
assert os.environ.get("DATABASE_URL") == "sqlite+pysqlite:///:memory:"

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import crm_routes
from app.account_auth_routes import COOKIE_NAME, token_hash
from app.client_diary_share_store import backup, restore
from app.database import Base, get_db
from app.main import app
from app.models import AccountCredential, AccountSession, User


def main():
    source = crm_routes.PRIVATE_DIARY_DIR
    target = crm_routes.PRIVATE_DIARY_SHARE_DIR
    owner = uuid.UUID("11111111-1111-4111-8111-111111111111")
    legacy_token = "L" * 43
    legacy_stem = "shared-" + sha256(legacy_token.encode("ascii")).hexdigest()
    sentinel = source / "synthetic-source.txt"
    names = {sentinel.name, f"{owner}.share", legacy_stem + ".html", legacy_stem + ".owner"}
    assert {p.name for p in source.iterdir()} == names
    assert sentinel.read_bytes() == b"synthetic-only\n"
    assert (source / f"{owner}.share").read_text() == legacy_token
    assert (source / (legacy_stem + ".html")).read_bytes() == b"synthetic-legacy"
    before = {p.name: sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    assert os.getuid() == 100 and os.getgid() == 101
    assert os.statvfs(source).f_flag & os.ST_RDONLY
    assert not os.access(source, os.W_OK)
    assert os.access(target, os.W_OK)
    assert target.stat().st_uid == 100 and target.stat().st_gid == 101
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert list(target.iterdir()) == []

    engine = create_engine("sqlite+pysqlite:///:memory:",
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def database():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = database
    other = uuid.uuid4()
    now = datetime.now(UTC)
    with factory() as db:
        for uid, session in ((owner, "synthetic-owner"), (other, "synthetic-other")):
            db.add(User(id=uid, display_name="Synthetic storage acceptance"))
            db.flush()
            db.add(AccountCredential(user_id=uid, password_hash="unused", issued_via="test"))
            db.add(AccountSession(user_id=uid, token_hash=token_hash(session), password_version=1,
                                  expires_at=now + timedelta(hours=1), last_seen_at=now))
        db.commit()
    client = TestClient(app, base_url="https://testserver")
    def read(key, who=None):
        return client.post("/client-diary-share", content="key=" + key,
                           headers={"Cookie": f"{COOKIE_NAME}=synthetic-{who}"} if who else {})
    assert read(legacy_token).status_code == 401
    assert read(legacy_token, "owner").content == b"synthetic-legacy"
    endpoint = f"/admin/api/users/{owner}/diary/share"
    payload = {"startDate": "2026-12-01", "fromDate": "2026-12-01", "toDate": "2026-12-02",
               "categories": [], "days": [{"date": "2026-12-01", "weight": 80, "steps": 4000}]}
    assert client.post(endpoint, json=payload).status_code == 401
    assert client.post("/admin/api/login", json={"username": "admin@example.test",
                                                "password": "synthetic-only-password"}).status_code == 200
    result = client.post(endpoint, json=payload)
    assert result.status_code == 200, result.text
    url = result.json()["url"]
    token = url.split("#")[1]
    assert token == legacy_token
    payload["days"][0]["weight"] = 81
    assert client.post(endpoint, json=payload).json()["url"] == url

    assert read(token).status_code == 401
    assert read(token, "other").status_code == 404
    response = read(token, "owner")
    assert response.status_code == 200 and 'clientView:true' in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "sandbox" in response.headers["content-security-policy"]
    expected = response.content

    archive = io.BytesIO()
    backup(target, archive)
    checksum = sha256(archive.getvalue()).hexdigest()
    archive_path = Path("/tmp/synthetic-store.tar")
    archive_path.write_bytes(archive.getvalue())
    checksum_path = archive_path.with_suffix(".tar.sha256")
    checksum_path.write_text(checksum + "  " + archive_path.name + "\n", encoding="ascii")
    subprocess.run(["sha256sum", "-c", checksum_path.name], cwd="/tmp", check=True)
    restored = Path("/tmp/synthetic-restored-shares")
    archive.seek(0)
    restore(archive, restored)
    assert stat.S_IMODE(restored.stat().st_mode) == 0o700
    for path in restored.iterdir():
        assert path.stat().st_uid == 100
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    crm_routes.PRIVATE_DIARY_SHARE_DIR = restored
    assert read(token, "owner").content == expected
    assert read(token).status_code == 401
    assert client.post(endpoint, json=payload).json()["url"] == url
    (restored / f"{owner}.share").unlink()
    assert read(token, "owner").status_code == 404
    revoked_archive = io.BytesIO()
    backup(restored, revoked_archive)
    revoked_archive.seek(0)
    revoked_root = Path("/tmp/synthetic-restored-revoked-shares")
    restore(revoked_archive, revoked_root)
    crm_routes.PRIVATE_DIARY_SHARE_DIR = revoked_root
    assert read(token, "owner").status_code == 404
    new = client.post(endpoint, json=payload)
    assert new.status_code == 200 and new.json()["url"] != url
    assert read(token, "owner").status_code == 404
    assert read(new.json()["url"].split("#")[1], "owner").status_code == 200
    assert {p.name: sha256(p.read_bytes()).hexdigest() for p in source.iterdir()} == before
    client.close()
    app.dependency_overrides.pop(get_db)
    print("PASS synthetic RO-source/RW-volume create/update/auth/revoke/backup/restore; archive SHA256=" + checksum)


if __name__ == "__main__":
    main()
