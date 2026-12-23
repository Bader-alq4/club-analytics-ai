from unittest.mock import AsyncMock, patch

from authlib.integrations.base_client.errors import MismatchingStateError
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from app.models import User
from tests.auth_helpers import fake_login


def test_callback_sets_a_session_for_an_allowed_user(db_session):
    db_session.add(User(email="owner@example.com", role="owner", is_active=True))
    db_session.commit()

    try:
        client, response = fake_login(db_session, "owner@example.com")
        assert response.status_code in (302, 307)

        me = client.get("/auth/me")
        assert me.status_code == 200
        assert me.json() == {"email": "owner@example.com", "role": "owner"}
    finally:
        app.dependency_overrides.clear()


def test_callback_rejects_an_email_not_on_the_allowlist(db_session):
    try:
        _, response = fake_login(db_session, "stranger@example.com")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_callback_rejects_a_deactivated_user(db_session):
    db_session.add(User(email="former@example.com", role="director", is_active=False))
    db_session.commit()

    try:
        _, response = fake_login(db_session, "former@example.com")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_protected_endpoints_require_login(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)
    try:
        assert client.get("/seasons").status_code == 401
        assert client.get("/enrollment-summary?season=Spring 2025").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_logout_clears_the_session(db_session):
    db_session.add(User(email="owner@example.com", role="owner", is_active=True))
    db_session.commit()

    try:
        client, _ = fake_login(db_session, "owner@example.com")
        assert client.get("/auth/me").status_code == 200

        client.get("/auth/logout")
        assert client.get("/auth/me").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_import_requires_owner_role_not_just_any_login(db_session, sample_csv_path):
    db_session.add(User(email="director@example.com", role="director", is_active=True))
    db_session.commit()

    try:
        client, _ = fake_login(db_session, "director@example.com")

        with open(sample_csv_path, "rb") as f:
            response = client.post(
                "/import",
                files={"file": ("teamsnap_sample.csv", f, "text/csv")},
                data={
                    "year": "2025",
                    "season_type": "Spring",
                },
            )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_import_allows_owner_role(db_session, sample_csv_path):
    db_session.add(User(email="owner@example.com", role="owner", is_active=True))
    db_session.commit()

    try:
        client, _ = fake_login(db_session, "owner@example.com")

        with open(sample_csv_path, "rb") as f:
            response = client.post(
                "/import",
                files={"file": ("teamsnap_sample.csv", f, "text/csv")},
                data={
                    "year": "2025",
                    "season_type": "Spring",
                },
            )
        assert response.status_code == 200
        assert response.json()["success"] is True
    finally:
        app.dependency_overrides.clear()


def test_interrupted_sign_in_returns_to_the_login_screen_not_a_server_error(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        with patch(
            "app.auth.oauth.google.authorize_access_token",
            new=AsyncMock(side_effect=MismatchingStateError()),
        ):
            response = client.get("/auth/callback", follow_redirects=False)
        me = client.get("/auth/me")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code in (302, 307)
    assert response.headers["location"].endswith("/?login_error=interrupted")
    assert me.status_code == 401  # nobody got logged in
