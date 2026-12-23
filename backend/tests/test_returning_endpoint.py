from dataclasses import asdict

from fastapi.testclient import TestClient

from app.comparison import get_season_comparison
from app.db import get_db
from app.main import app
from app.matching import persist_all_matches
from app.models import User
from app.retention import get_returning_summary
from tests.auth_helpers import fake_login


def login_as_director(db_session):
    db_session.add(User(email="director@example.com", role="director", is_active=True))
    db_session.commit()
    client, _ = fake_login(db_session, "director@example.com")
    return client


def test_requires_login(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        response = TestClient(app).get("/returning-summary", params={"season": "Fall 2025"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_director_gets_the_same_numbers_as_the_backend(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    client = login_as_director(three_seasons_imported)
    try:
        response = client.get("/returning-summary", params={"season": "Fall 2025"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == asdict(get_returning_summary(three_seasons_imported, "Fall 2025"))


def test_response_has_counts_only_no_names(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    client = login_as_director(three_seasons_imported)
    try:
        body = client.get("/returning-summary", params={"season": "Fall 2025"}).text
    finally:
        app.dependency_overrides.clear()

    for name in ("Jordan", "Alex", "Taylor", "Casey"):
        assert name not in body


def test_unknown_season_is_not_found_rather_than_zero(db_session):
    client = login_as_director(db_session)
    try:
        body = client.get("/returning-summary", params={"season": "Fall 2099"}).json()
    finally:
        app.dependency_overrides.clear()

    assert body["found"] is False
    assert body["enrolled"] is None


def test_season_comparison_requires_login(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        response = TestClient(app).get("/season-comparison", params={"season": "Spring 2026"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_season_comparison_matches_the_backend_and_has_no_names(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    client = login_as_director(three_seasons_imported)
    try:
        response = client.get("/season-comparison", params={"season": "Spring 2026"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == asdict(get_season_comparison(three_seasons_imported, "Spring 2026"))
    for name in ("Jordan", "Morgan", "Riley"):
        assert name not in response.text


def test_player_lists_require_login(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        response = TestClient(app).get("/player-lists", params={"season": "Spring 2025"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_a_signed_in_director_can_see_the_player_lists(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    client = login_as_director(three_seasons_imported)
    try:
        response = client.get("/player-lists", params={"season": "Spring 2025"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert set(response.json()) == {"season", "found", "aged_out", "did_not_reregister", "in_last_u18_year", "ages_out_after"}
