from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from api import index
import server


def configure_healthy_startup(monkeypatch):
    monkeypatch.setattr(server, "DATABASE_URL", "postgresql://test:test@localhost/test")
    monkeypatch.setattr(server, "JWT_SECRET_KEY", "x" * 32)
    monkeypatch.setattr(server, "init_db", lambda: None)


def test_static_frontend_and_api_routes_are_served(monkeypatch):
    configure_healthy_startup(monkeypatch)

    with TestClient(index.app) as client:
        homepage = client.get("/")
        asset = client.get("/app.js")
        session = client.get("/api/session")

    assert homepage.status_code == 200
    assert "Ration Connect" in homepage.text
    assert asset.status_code == 200
    assert "fetch(" in asset.text
    assert session.status_code == 200
    assert session.json() == {
        "authenticated": False,
        "role": None,
        "name": "",
        "email": "",
    }


def test_static_frontend_stays_available_when_database_config_is_missing(monkeypatch, caplog):
    monkeypatch.setattr(server, "DATABASE_URL", "")
    monkeypatch.setattr(server, "JWT_SECRET_KEY", "x" * 32)

    with TestClient(index.app) as client:
        homepage = client.get("/")
        api_response = client.get("/api/session")

    assert homepage.status_code == 200
    assert api_response.status_code == 503
    assert "temporarily unavailable" in api_response.json()["error"]
    assert "DATABASE_URL" in caplog.text


def test_database_startup_failure_returns_safe_api_error(monkeypatch):
    configure_healthy_startup(monkeypatch)

    def fail_initialization():
        raise RuntimeError("connection string must not appear in responses")

    monkeypatch.setattr(server, "init_db", fail_initialization)

    with TestClient(index.app) as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    assert "connection string" not in response.text


def test_database_outage_is_not_reported_as_an_invalid_session(monkeypatch, caplog):
    configure_healthy_startup(monkeypatch)

    def fail_connection():
        raise server.psycopg.OperationalError("database temporarily unavailable")

    monkeypatch.setattr(server, "connect", fail_connection)
    now = datetime.now(timezone.utc)
    token = server.jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "jti": str(uuid.uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": server.JWT_ISSUER,
            "aud": server.JWT_AUDIENCE,
        },
        server.JWT_SECRET_KEY,
        algorithm="HS256",
    )

    with TestClient(index.app) as client:
        client.cookies.set("rc_access", token)
        response = client.get("/api/state")

    assert response.status_code == 503
    assert "temporarily unavailable" in response.text
    assert "database temporarily unavailable" not in response.text
    assert "Ration Connect API request failed" in caplog.text
