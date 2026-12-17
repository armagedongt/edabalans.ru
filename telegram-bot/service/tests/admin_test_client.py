from fastapi.testclient import TestClient


def authenticated_admin_client(monkeypatch):
    import app.main as main

    username = "admin@example.test"
    password = "local-test-password"
    monkeypatch.setattr(main.settings, "admin_username", username)
    monkeypatch.setattr(main.settings, "admin_password", password)
    client = TestClient(main.app)
    client.auth = (username, password)
    return client
