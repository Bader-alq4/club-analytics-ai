
from app.enrollment import get_enrollment_summary, list_seasons
from app.importer import import_file


def test_enrollment_summary_matches_fixture(db_session, sample_csv_path):
    import_file(
        db_session,
        sample_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    summary = get_enrollment_summary(db_session, "Spring 2025")

    assert summary["found"]
    # Complete rows: Jordan Smith (x2, same person), Alex Lee, Taylor Brown,
    # Jamie Wilson, Morgan White (unmapped division). Casey Davis is Incomplete.
    assert summary["total_enrolled"] == 5
    assert summary["by_division"] == {
        "U17 Boys": 1,  # Jordan Smith's most recent registration
        "U15 Boys": 1,  # Alex Lee
        "U17 Girls": 1,  # Taylor Brown
        "U18 Boys": 1,  # Jamie Wilson (waitlisted, but waitlist is ignored for counting)
        "unmapped": 1,  # Morgan White, Participant Group not yet mapped
    }
    assert sum(summary["by_division"].values()) == summary["total_enrolled"]


def test_enrollment_summary_unknown_season_is_not_a_guess(db_session):
    summary = get_enrollment_summary(db_session, "Fall 2099")

    assert summary["found"] is False
    assert summary["total_enrolled"] is None
    assert summary["last_updated"] is None


def test_enrollment_summary_reports_when_last_imported(db_session, sample_csv_path):
    import_file(
        db_session,
        sample_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    summary = get_enrollment_summary(db_session, "Spring 2025")

    assert summary["last_updated"] is not None


def test_list_seasons_returns_only_names(db_session, sample_csv_path):
    assert list_seasons(db_session) == []

    import_file(
        db_session,
        sample_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    assert list_seasons(db_session) == ["Spring 2025"]


def test_list_seasons_is_in_calendar_order_not_alphabetical(three_seasons_imported):
    # "Fall 2025" sorts before "Spring 2025" alphabetically; Spring comes first in the year.
    assert list_seasons(three_seasons_imported) == ["Spring 2025", "Fall 2025", "Spring 2026"]
