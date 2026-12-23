from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.importer import import_file
from app.seed_data import seed_divisions

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture()
def db_session():
    """A fresh in-memory SQLite DB per test, seeded with the same known
    division list (app/seed_data.py) that a real database gets. "U9 Boys" in
    the sample fixture CSV deliberately isn't in that list (it's outside the
    U11-U18 range), so it still exercises the unmapped-division warning path.

    StaticPool + check_same_thread=False: SQLite's :memory: database is
    normally tied to the one connection/thread that created it. FastAPI's
    TestClient dispatches requests on a different thread, which would
    otherwise see a completely different, empty database. StaticPool forces
    every access to reuse the same single connection regardless of thread.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()

    seed_divisions(session)

    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def sample_csv_path() -> str:
    return str(FIXTURES_DIR / "teamsnap_sample.csv")


@pytest.fixture()
def bad_header_csv_path() -> str:
    return str(FIXTURES_DIR / "bad_header.csv")


@pytest.fixture()
def division_label_variants_csv_path() -> str:
    return str(FIXTURES_DIR / "division_label_variants.csv")


@pytest.fixture()
def extra_columns_csv_path() -> str:
    return str(FIXTURES_DIR / "extra_columns.csv")


@pytest.fixture()
def matching_season_a_csv_path() -> str:
    return str(FIXTURES_DIR / "matching_season_a.csv")


@pytest.fixture()
def matching_season_b_csv_path() -> str:
    return str(FIXTURES_DIR / "matching_season_b.csv")


@pytest.fixture()
def matching_season_c_csv_path() -> str:
    return str(FIXTURES_DIR / "matching_season_c.csv")


@pytest.fixture()
def three_seasons_imported(
    db_session, matching_season_a_csv_path, matching_season_b_csv_path, matching_season_c_csv_path
):
    """Spring 2025 -> Fall 2025 -> Spring 2026, deliberately imported out of order so
    anything relying on insertion order instead of real chronology fails."""
    for path, year, season_type in [
        (matching_season_c_csv_path, 2026, "Spring"),
        (matching_season_b_csv_path, 2025, "Fall"),
        (matching_season_a_csv_path, 2025, "Spring"),
    ]:
        import_file(
            db_session,
            path,
            season_year=year,
            season_type=season_type,
        )
    return db_session
