from app.main import app
from app.models import ParticipantMatch, Season, User
from tests.auth_helpers import fake_login


def login_as_owner(db_session):
    db_session.add(User(email="owner@example.com", role="owner", is_active=True))
    db_session.commit()
    return fake_login(db_session, "owner@example.com")


def test_import_endpoint_runs_the_importer(db_session, sample_csv_path):
    client, _ = login_as_owner(db_session)

    try:
        with open(sample_csv_path, "rb") as f:
            response = client.post(
                "/import",
                files={"file": ("teamsnap_sample.csv", f, "text/csv")},
                data={
                    "year": "2025",
                    "season_type": "Spring",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["rows_received"] == 9
    assert body["added"] == 7
    assert body["rejected"] == 2


def test_import_endpoint_rejects_bad_season_type(db_session, sample_csv_path):
    client, _ = login_as_owner(db_session)

    try:
        with open(sample_csv_path, "rb") as f:
            response = client.post(
                "/import",
                files={"file": ("teamsnap_sample.csv", f, "text/csv")},
                data={
                    "year": "2025",
                    "season_type": "Summer",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400


def upload(client, path, year, season_type):
    with open(path, "rb") as f:
        return client.post(
            "/import",
            files={"file": ("export.csv", f, "text/csv")},
            data={"year": year, "season_type": season_type},
        )


def test_successful_upload_matches_against_earlier_seasons(
    db_session, matching_season_a_csv_path, matching_season_b_csv_path
):
    client, _ = login_as_owner(db_session)
    try:
        first = upload(client, matching_season_a_csv_path, "2025", "Spring")
        second = upload(client, matching_season_b_csv_path, "2025", "Fall")
    finally:
        app.dependency_overrides.clear()

    assert first.json()["matching"] == {"new_auto": 0, "new_pending": 0, "updated": 0, "already_recorded": 0}
    assert second.json()["matching"] == {"new_auto": 1, "new_pending": 2, "updated": 0, "already_recorded": 0}
    assert db_session.query(ParticipantMatch).count() == 3


def test_failed_upload_runs_no_matching(db_session, bad_header_csv_path):
    client, _ = login_as_owner(db_session)
    try:
        response = upload(client, bad_header_csv_path, "2025", "Spring")
    finally:
        app.dependency_overrides.clear()

    assert response.json()["success"] is False
    assert response.json()["matching"] is None


def test_reimporting_the_same_type_and_year_updates_rather_than_creates(db_session, sample_csv_path):
    client, _ = login_as_owner(db_session)
    try:
        first = upload(client, sample_csv_path, "2025", "Spring").json()
        second = upload(client, sample_csv_path, "2025", "Spring").json()
    finally:
        app.dependency_overrides.clear()

    assert (first["season"], first["season_created"]) == ("Spring 2025", True)
    assert (second["season"], second["season_created"]) == ("Spring 2025", False)
    assert db_session.query(Season).count() == 1


def test_season_preview_says_whether_it_will_update_or_create(db_session, sample_csv_path):
    client, _ = login_as_owner(db_session)
    try:
        before = client.get("/season-preview", params={"season_type": "Spring", "year": 2025}).json()
        upload(client, sample_csv_path, "2025", "Spring")
        after = client.get("/season-preview", params={"season_type": "Spring", "year": 2025}).json()
    finally:
        app.dependency_overrides.clear()

    assert before == {"season": "Spring 2025", "exists": False, "registrations": 0}
    assert after == {"season": "Spring 2025", "exists": True, "registrations": 7}


def test_a_mistyped_year_is_rejected_before_anything_is_created(db_session, sample_csv_path):
    client, _ = login_as_owner(db_session)
    try:
        response = upload(client, sample_csv_path, "20025", "Spring")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400
    assert db_session.query(Season).count() == 0
