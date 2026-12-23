from datetime import date

import pytest

from app.enrollment import seasons_in_order
from app.importer import import_file
from app.matching import (
    decide_match,
    find_cross_season_matches,
    list_pending_reviews,
    persist_all_matches,
    persist_matches,
)
from app.models import ParticipantIdentity, ParticipantMatch, Registration, Season


@pytest.fixture()
def two_seasons_imported(db_session, matching_season_a_csv_path, matching_season_b_csv_path):
    import_file(
        db_session,
        matching_season_a_csv_path,
        season_year=2025,
        season_type="Spring",
    )
    import_file(
        db_session,
        matching_season_b_csv_path,
        season_year=2025,
        season_type="Fall",
    )
    return db_session


def candidates_by_reason(candidates, reason):
    return [c for c in candidates if c.reason == reason]


def test_same_name_and_birthdate_is_an_auto_match(two_seasons_imported):
    candidates = find_cross_season_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    auto = candidates_by_reason(candidates, "birthdate_match")
    assert len(auto) == 1
    assert auto[0].status == "auto"


def test_same_name_with_birthdate_missing_on_one_side_is_a_review_candidate(two_seasons_imported):
    candidates = find_cross_season_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    review = candidates_by_reason(candidates, "birthdate_missing")
    assert len(review) == 1
    assert review[0].status == "review"


def test_same_name_with_mismatched_birthdates_is_a_review_candidate(two_seasons_imported):
    candidates = find_cross_season_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    review = candidates_by_reason(candidates, "birthdate_mismatch")
    assert len(review) == 1
    assert review[0].status == "review"


def test_a_name_with_no_counterpart_in_the_other_season_is_not_a_candidate(two_seasons_imported):
    """Casey Davis only exists in Fall 2025 (new), Morgan White only in Spring 2025
    (didn't return). Neither should produce a candidate."""
    candidates = find_cross_season_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    assert len(candidates) == 3  # Jordan Smith, Alex Lee, Taylor Brown only


def test_missing_season_returns_no_candidates(db_session):
    assert find_cross_season_matches(db_session, "Spring 2025", "Fall 2025") == []


def test_first_persist_run_records_every_candidate(two_seasons_imported):
    report = persist_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    assert report.new_auto == 1
    assert report.new_pending == 2
    assert report.already_recorded == 0
    assert two_seasons_imported.query(ParticipantMatch).count() == 3


def test_second_persist_run_does_not_duplicate_rows(two_seasons_imported):
    persist_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    report = persist_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    assert report.new_auto == 0
    assert report.new_pending == 0
    assert report.already_recorded == 3
    assert two_seasons_imported.query(ParticipantMatch).count() == 3


def test_persist_never_overwrites_an_existing_decision(two_seasons_imported):
    persist_matches(two_seasons_imported, "Spring 2025", "Fall 2025")
    auto_match = two_seasons_imported.query(ParticipantMatch).filter_by(status="auto").one()
    auto_match.status = "rejected"
    two_seasons_imported.commit()

    persist_matches(two_seasons_imported, "Spring 2025", "Fall 2025")

    refreshed = two_seasons_imported.get(ParticipantMatch, auto_match.id)
    assert refreshed.status == "rejected"


def season_of(db, participant_id):
    season_id = db.query(Registration.season_id).filter_by(participant_id=participant_id).first()[0]
    return db.get(Season, season_id)


def test_seasons_are_ordered_chronologically_not_alphabetically(three_seasons_imported):
    names = [s.name for s in seasons_in_order(three_seasons_imported)]

    assert names == ["Spring 2025", "Fall 2025", "Spring 2026"]


def test_persist_all_compares_every_earlier_season_to_every_later_one(three_seasons_imported):
    report = persist_all_matches(three_seasons_imported)

    # Spring 2025 -> Fall 2025: Jordan (auto), Alex + Taylor (review)
    # Spring 2025 -> Spring 2026: Jordan (auto), Morgan (auto, skipped Fall and came back)
    # Fall 2025 -> Spring 2026: Jordan (auto)
    assert report.new_auto == 4
    assert report.new_pending == 2
    assert report.already_recorded == 0


def test_every_match_points_from_an_earlier_season_to_a_later_one(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    order = [s.id for s in seasons_in_order(three_seasons_imported)]

    for match in three_seasons_imported.query(ParticipantMatch).all():
        earlier = season_of(three_seasons_imported, match.earlier_participant_id)
        later = season_of(three_seasons_imported, match.later_participant_id)
        assert order.index(earlier.id) < order.index(later.id)


def test_persist_all_is_safe_to_rerun(three_seasons_imported):
    persist_all_matches(three_seasons_imported)

    report = persist_all_matches(three_seasons_imported)

    assert (report.new_auto, report.new_pending, report.already_recorded) == (0, 0, 6)


def test_pending_reviews_carry_what_the_owner_needs_to_decide(three_seasons_imported):
    persist_all_matches(three_seasons_imported)

    items = list_pending_reviews(three_seasons_imported)

    assert [i.later.name for i in items] == ["Alex Lee", "Taylor Brown"]
    alex, taylor = items
    assert alex.reason == "birthdate_missing"
    assert (alex.earlier.season, alex.earlier.division, alex.earlier.birthdate) == (
        "Spring 2025",
        "U15 Boys",
        None,
    )
    assert (alex.later.season, alex.later.division, alex.later.birthdate) == (
        "Fall 2025",
        "U16 Boys",
        date(2009, 2, 2),
    )
    assert taylor.reason == "birthdate_mismatch"
    assert taylor.earlier.birthdate != taylor.later.birthdate


def test_auto_matches_are_never_listed_for_review(three_seasons_imported):
    persist_all_matches(three_seasons_imported)

    names = {i.later.name for i in list_pending_reviews(three_seasons_imported)}

    assert "Jordan Smith" not in names
    assert "Morgan White" not in names


def test_deciding_removes_it_from_the_review_list(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    first = list_pending_reviews(three_seasons_imported)[0]

    decide_match(three_seasons_imported, first.match_id, "confirmed")

    remaining = list_pending_reviews(three_seasons_imported)
    assert first.match_id not in [i.match_id for i in remaining]
    assert three_seasons_imported.get(ParticipantMatch, first.match_id).status == "confirmed"


def test_a_decision_can_be_changed_later(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    match_id = list_pending_reviews(three_seasons_imported)[0].match_id

    decide_match(three_seasons_imported, match_id, "confirmed")
    decide_match(three_seasons_imported, match_id, "rejected")

    assert three_seasons_imported.get(ParticipantMatch, match_id).status == "rejected"


def test_a_decision_survives_rerunning_the_matcher(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    match_id = list_pending_reviews(three_seasons_imported)[0].match_id
    decide_match(three_seasons_imported, match_id, "rejected")

    persist_all_matches(three_seasons_imported)

    assert three_seasons_imported.get(ParticipantMatch, match_id).status == "rejected"


def test_unknown_match_id_is_an_error(three_seasons_imported):
    with pytest.raises(ValueError, match="no match with id 999"):
        decide_match(three_seasons_imported, 999, "confirmed")


def test_invalid_decision_is_an_error(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    match_id = list_pending_reviews(three_seasons_imported)[0].match_id

    with pytest.raises(ValueError, match="decision must be one of"):
        decide_match(three_seasons_imported, match_id, "maybe")

    assert three_seasons_imported.get(ParticipantMatch, match_id).status == "pending"


def _without_birthdates(source, dest):
    """Copy a fixture CSV with its Birthdate column removed, like a season imported
    before birthdate was stored."""
    import csv

    with open(source, newline="") as f:
        rows = list(csv.DictReader(f))
    fields = [k for k in rows[0] if k != "Birthdate"]
    with open(dest, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in fields})
    return str(dest)


@pytest.fixture()
def earlier_season_missing_birthdates(
    db_session, matching_season_a_csv_path, matching_season_b_csv_path, tmp_path
):
    """Spring 2025 imported with no birthdates, Fall 2025 with them, then matched."""
    import_file(
        db_session,
        _without_birthdates(matching_season_a_csv_path, tmp_path / "a.csv"),
        season_type="Spring", season_year=2025,
    )
    import_file(
        db_session, matching_season_b_csv_path, season_type="Fall", season_year=2025
    )
    persist_all_matches(db_session)
    return db_session


def match_for(db, later_name):
    for match in db.query(ParticipantMatch).all():
        identity = db.query(ParticipantIdentity).filter_by(participant_id=match.later_participant_id).one()
        if identity.full_name_clean == later_name:
            return match
    raise AssertionError(f"no match for {later_name}")


def test_missing_birthdates_first_put_every_name_match_in_review(earlier_season_missing_birthdates):
    db = earlier_season_missing_birthdates
    assert {m.status for m in db.query(ParticipantMatch)} == {"pending"}
    assert {m.reason for m in db.query(ParticipantMatch)} == {"birthdate_missing"}


def test_backfilled_birthdates_upgrade_pending_matches_on_rerun(
    earlier_season_missing_birthdates, matching_season_a_csv_path
):
    db = earlier_season_missing_birthdates
    import_file(db, matching_season_a_csv_path, season_type="Spring", season_year=2025)

    report = persist_all_matches(db)

    # Jordan: same birthdate on both sides now -> automatic.
    assert (match_for(db, "Jordan Smith").status, match_for(db, "Jordan Smith").reason) == (
        "auto",
        "birthdate_match",
    )
    # Taylor: both birthdates now known and they differ -> still review, more precise reason.
    assert (match_for(db, "Taylor Brown").status, match_for(db, "Taylor Brown").reason) == (
        "pending",
        "birthdate_mismatch",
    )
    # Alex: the earlier file has no birthdate for him at all -> unchanged.
    assert match_for(db, "Alex Lee").reason == "birthdate_missing"
    assert (report.updated, report.already_recorded, report.new_auto, report.new_pending) == (2, 1, 0, 0)


def test_owner_decisions_are_never_changed_by_new_data(
    earlier_season_missing_birthdates, matching_season_a_csv_path
):
    db = earlier_season_missing_birthdates
    jordan = match_for(db, "Jordan Smith")
    decide_match(db, jordan.id, "rejected")
    import_file(db, matching_season_a_csv_path, season_type="Spring", season_year=2025)

    persist_all_matches(db)

    # The data now says "automatic", but the owner said no. The owner wins.
    assert db.get(ParticipantMatch, jordan.id).status == "rejected"
