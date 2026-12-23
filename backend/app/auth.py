"""Google sign-in (OpenID Connect) and the invite-only access check.

Google only proves *who* someone is. Whether they're allowed in at all, and what
role they have, is decided entirely by the `users` table, never by Google. The
backend re-checks that table on every request (not just at login), so deactivating
a user takes effect immediately, not just on their next sign-in.
"""

import os
from typing import Annotated

from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import Depends, HTTPException, Request
from starlette.responses import RedirectResponse

from app.db import DbSession
from app.models import User

# Fixed addresses for the frontend and backend. The redirect URI has to exactly match
# what's registered in Google Cloud Console, so it isn't read from a generic
# "request host" at runtime.
BACKEND_URL = "http://localhost:8000"
FRONTEND_URL = "http://localhost:5173"

oauth = OAuth()
oauth.register(
    name="google",
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)


async def login(request: Request):
    redirect_uri = f"{BACKEND_URL}/auth/callback"
    return await oauth.google.authorize_redirect(request, redirect_uri)


async def auth_callback(request: Request, db: DbSession):
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError:
        # Most often "mismatching state": the sign-in was started in another tab, clicked
        # twice, or the server restarted mid-login. Nothing is logged in, so send the user
        # back to the sign-in screen with a message instead of a raw server error.
        return RedirectResponse(url=f"{FRONTEND_URL}/?login_error=interrupted")
    userinfo = token.get("userinfo")
    if userinfo is None or "email" not in userinfo:
        raise HTTPException(status_code=400, detail="Google did not return an email")

    email = userinfo["email"]
    user = db.query(User).filter_by(email=email, is_active=True).one_or_none()
    if user is None:
        raise HTTPException(status_code=403, detail="This Google account is not on the invite list")

    request.session["user_email"] = user.email
    return RedirectResponse(url=FRONTEND_URL)


def logout(request: Request):
    request.session.clear()
    return {"status": "logged out"}


def require_user(request: Request, db: DbSession) -> User:
    email = request.session.get("user_email")
    if not email:
        raise HTTPException(status_code=401, detail="Not logged in")
    user = db.query(User).filter_by(email=email, is_active=True).one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    return user


def require_owner(user: Annotated[User, Depends(require_user)]) -> User:
    if user.role != "owner":
        raise HTTPException(status_code=403, detail="Owner access required")
    return user
