from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app


def fake_login(db_session, email: str):
    """Simulate a successful Google callback without ever talking to Google,
    only the token-exchange step is faked; everything our own code does with
    the result (the allowlist check, setting the session) runs for real."""
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)
    fake_token = {"userinfo": {"email": email}}
    with patch("app.auth.oauth.google.authorize_access_token", new=AsyncMock(return_value=fake_token)):
        response = client.get("/auth/callback", follow_redirects=False)
    return client, response
