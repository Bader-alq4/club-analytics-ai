import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from starlette.middleware.sessions import SessionMiddleware

from app import auth
from app.assistant.api import router as assistant_router
from app.auth import require_owner, require_user
from app.comparison import get_season_comparison
from app.db import DbSession
from app.enrollment import get_enrollment_summary, list_seasons
from app.importer import MAX_YEAR, MIN_YEAR, SEASON_TYPES, import_file, season_name
from app.matching import persist_all_matches
from app.models import Registration, Season, User
from app.retention import get_player_lists, get_returning_summary

UploadedFile = Annotated[UploadFile, File()]
CurrentUser = Annotated[User, Depends(require_user)]
OwnerUser = Annotated[User, Depends(require_owner)]

# Create FastAPI app instance
app = FastAPI(
    title="Next Up Intelligence API",
    version="0.1.0",
)

# Signs the login session cookie. SESSION_SECRET_KEY must be set for real use;
# the random fallback just means "every restart logs everyone out" in dev if it's
# missing, rather than silently running with an insecure, predictable key.
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("SESSION_SECRET_KEY", os.urandom(32).hex()),
    https_only=False,  # set to True when the app is served over HTTPS
)

app.include_router(assistant_router)


# Health check endpoint
@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/auth/login")
async def auth_login(request: Request):
    return await auth.login(request)


@app.get("/auth/callback")
async def auth_callback_route(request: Request, db: DbSession):
    return await auth.auth_callback(request, db)


@app.get("/auth/logout")
def auth_logout(request: Request):
    return auth.logout(request)


@app.get("/auth/me")
def auth_me(user: CurrentUser):
    return {"email": user.email, "role": user.role}


@app.get("/seasons")
def seasons(db: DbSession, user: CurrentUser):
    return list_seasons(db)


@app.get("/enrollment-summary")
def enrollment_summary(season: str, db: DbSession, user: CurrentUser):
    return get_enrollment_summary(db, season)


@app.get("/returning-summary")
def returning_summary(season: str, db: DbSession, user: CurrentUser):
    return asdict(get_returning_summary(db, season))


@app.get("/player-lists")
def player_lists(season: str, db: DbSession, user: CurrentUser):
    # The one endpoint that returns names (owner-approved). Fetched only when someone
    # clicks "Show names" on the dashboard, never with the page.
    return asdict(get_player_lists(db, season))


@app.get("/season-comparison")
def season_comparison(season: str, db: DbSession, user: CurrentUser):
    return asdict(get_season_comparison(db, season))


def _check_season(season_type: str, year: int) -> None:
    if season_type not in SEASON_TYPES:
        raise HTTPException(status_code=400, detail="season_type must be Spring or Fall")
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise HTTPException(status_code=400, detail=f"year must be between {MIN_YEAR} and {MAX_YEAR}")


@app.get("/season-preview")
def season_preview(season_type: str, year: int, db: DbSession, user: OwnerUser):
    """What an import with this Spring/Fall + year would do, shown before importing."""
    _check_season(season_type, year)
    name = season_name(season_type, year)
    season = db.query(Season).filter_by(name=name).one_or_none()
    registrations = (
        db.query(Registration).filter_by(season_id=season.id).count() if season else 0
    )
    return {"season": name, "exists": season is not None, "registrations": registrations}


@app.post("/import")
async def import_csv(
    db: DbSession,
    user: OwnerUser,
    file: UploadedFile,
    year: Annotated[int, Form()],
    season_type: Annotated[str, Form()],
):
    _check_season(season_type, year)

    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp_path = Path(tmp.name)
        tmp.write(await file.read())

    try:
        report = import_file(db, str(tmp_path), season_type=season_type, season_year=year)
    finally:
        tmp_path.unlink(missing_ok=True)

    # Re-match right away so returning/new counts never go stale after an upload.
    # Confirming close calls stays a deliberate manual step (scripts/review_matches.py).
    matching = asdict(persist_all_matches(db)) if report.success else None
    return {**asdict(report), "matching": matching}
