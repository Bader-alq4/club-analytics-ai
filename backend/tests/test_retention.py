"""Fixture seasons (see tests/fixtures/matching_season_*.csv):

  Spring 2025: Jordan (U15 Boys), Alex (U15 Boys, no birthdate), Taylor (U17 Girls),
               Morgan (U16 Boys)
  Fall 2025:   Jordan (U16 Boys), Alex (U16 Boys), Taylor (U18 Girls, different
               birthdate), Casey (U15 Boys)
  Spring 2026: Jordan (U16 Boys), Morgan (U17 Boys; skipped Fall, came back),
               Riley (U15 Girls)

Automatic matches: Jordan across all three, Morgan Spring 2025 -> Spring 2026.
Needing review: Alex and Taylor, Spring 2025 -> Fall 2025.
"""

from dataclasses import asdict

import pytest

from app.enrollment import get_enrollment_summary
from app.importer import import_file
from app.matching import decide_match, list_pending_reviews, persist_all_matches
from app.retention import get_player_lists, get_returning_summary, season_year_start

SEASONS = ["Spring 2025", "Fall 2025", "Spring 2026"]


def decide_by_name(db, name, decision):
    item = next(i for i in list_pending_reviews(db) if i.later.name == name)
    decide_match(db, item.match_id, decision)


@pytest.fixture()
def matched(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    return three_seasons_imported


@pytest.fixture()
def reviewed(matched):
    decide_by_name(matched, "Alex Lee", "confirmed")
    decide_by_name(matched, "Taylor Brown", "rejected")
    return matched


def counts(summary):
    return {
        "returning": summary.returning,
        "new": summary.new,
        "returning_awaiting_review": summary.returning_awaiting_review,
        "reregistered": summary.reregistered,
        "aged_out": summary.aged_out,
        "did_not_reregister": summary.did_not_reregister,
        "retention_awaiting_review": summary.retention_awaiting_review,
    }


def test_earliest_season_does_not_claim_anyone_is_new(reviewed):
    summary = get_returning_summary(reviewed, "Spring 2025")

    assert summary.enrolled == 4
    assert summary.returning is None
    assert summary.new is None
    assert summary.returning_awaiting_review is None


def test_earliest_season_retention(reviewed):
    summary = get_returning_summary(reviewed, "Spring 2025")

    # Jordan, Alex (confirmed), Morgan (came back a season later) re-registered.
    # Taylor didn't (match rejected). She played U17, the top Girls division that
    # ran that season, but only U18 is aging out, so she did not re-register.
    assert summary.reregistered == 3
    assert summary.aged_out == 0
    assert summary.did_not_reregister == 1
    assert summary.retention_awaiting_review == 0


def test_middle_season_looks_both_ways(reviewed):
    summary = get_returning_summary(reviewed, "Fall 2025")

    assert summary.enrolled == 4
    # Back: Jordan + Alex returning; Taylor (rejected) and Casey are new.
    assert (summary.returning, summary.new, summary.returning_awaiting_review) == (2, 2, 0)
    # Forward to Spring 2026: only Jordan re-registered. Taylor played U18 Girls, but
    # her birthdate (2011) means she's still U18-eligible next season, so she did not
    # re-register rather than aging out. Alex played U16 Boys, the top Boys division
    # that ran, but not U18, so he did not re-register either, same as Casey.
    assert summary.reregistered == 1
    assert summary.aged_out == 0
    assert summary.did_not_reregister == 3
    assert summary.retention_awaiting_review == 0


def test_latest_season_does_not_claim_anyone_left(reviewed):
    summary = get_returning_summary(reviewed, "Spring 2026")

    assert summary.enrolled == 3
    assert (summary.returning, summary.new) == (2, 1)  # Jordan, Morgan back; Riley new
    assert summary.reregistered is None
    assert summary.aged_out is None
    assert summary.did_not_reregister is None
    assert summary.retention_awaiting_review is None


def test_pending_matches_are_counted_as_awaiting_review_not_guessed(matched):
    spring = get_returning_summary(matched, "Spring 2025")
    fall = get_returning_summary(matched, "Fall 2025")

    assert (spring.reregistered, spring.retention_awaiting_review) == (2, 2)
    assert (spring.aged_out, spring.did_not_reregister) == (0, 0)
    assert (fall.returning, fall.returning_awaiting_review, fall.new) == (1, 2, 1)


@pytest.mark.parametrize("season", SEASONS)
def test_every_player_lands_in_exactly_one_bucket(reviewed, season):
    summary = get_returning_summary(reviewed, season)

    if summary.returning is not None:
        assert summary.returning + summary.new + summary.returning_awaiting_review == summary.enrolled
    if summary.reregistered is not None:
        assert (
            summary.reregistered
            + summary.aged_out
            + summary.did_not_reregister
            + summary.retention_awaiting_review
        ) == summary.enrolled


@pytest.mark.parametrize("season", SEASONS)
def test_enrolled_matches_the_dashboard_total(reviewed, season):
    assert get_returning_summary(reviewed, season).enrolled == (
        get_enrollment_summary(reviewed, season)["total_enrolled"]
    )


def test_unknown_season_is_not_a_guess(db_session):
    summary = get_returning_summary(db_session, "Fall 2099")

    assert summary.found is False
    assert summary.enrolled is None
    assert set(counts(summary).values()) == {None}


def test_matching_current_tracks_whether_matching_was_run(
    db_session, matching_season_a_csv_path, matching_season_b_csv_path, matching_season_c_csv_path
):
    def load(path, season_type, season_year):
        import_file(db_session, path, season_type=season_type, season_year=season_year)

    load(matching_season_a_csv_path, season_type="Spring", season_year=2025)
    load(matching_season_b_csv_path, season_type="Fall", season_year=2025)
    assert get_returning_summary(db_session, "Spring 2025").matching_current is False

    persist_all_matches(db_session)
    assert get_returning_summary(db_session, "Spring 2025").matching_current is True

    load(matching_season_c_csv_path, season_type="Spring", season_year=2026)
    assert get_returning_summary(db_session, "Spring 2025").matching_current is False


HEADER = (
    "Registration ID,Status,Date,Participant,Participant Group,Order Number,"
    "Order Balance,Payment Status,Roster Status,Waitlist Status,Birthdate\n"
)


SPRING_2025 = ("Spring 2025", 2025, "Spring")
FALL_2025 = ("Fall 2025", 2025, "Fall")
SPRING_2026 = ("Spring 2026", 2026, "Spring")
FALL_2026 = ("Fall 2026", 2026, "Fall")


def two_season_summary(db, tmp_path, first_rows, first=SPRING_2025, second=FALL_2025):
    """Import `first_rows` as the first season and one unrelated player as the second,
    so nobody from the first season re-registers, then summarize the first season."""
    first_csv = tmp_path / "first.csv"
    first_csv.write_text(HEADER + "".join(first_rows))
    second_csv = tmp_path / "second.csv"
    second_csv.write_text(
        HEADER + "R-99,Complete,09/10/2025,Lee Park,U12 Boys,O-99,0.00,Paid,Active,No,03/03/2013\n"
    )
    import_file(db, str(first_csv), season_type=first[2], season_year=first[1])
    import_file(db, str(second_csv), season_type=second[2], season_year=second[1])
    persist_all_matches(db)
    return get_returning_summary(db, first[0])


def u18_row(birthdate):
    return f"R-1,Complete,01/10/2025,Sam Hart,U18 Boys,O-1,0.00,Paid,Active,No,{birthdate}\n"


def test_u18_player_too_old_for_next_season_aged_out(db_session, tmp_path):
    # Born 2007: 18 on Dec 31 2025, so not eligible for U18 in Fall 2025.
    summary = two_season_summary(db_session, tmp_path, [u18_row("02/02/2007")])

    assert (summary.aged_out, summary.did_not_reregister) == (1, 0)


def test_first_year_u18_player_who_could_play_again_did_not_age_out(db_session, tmp_path):
    # Born 2008: still 17 on Dec 31 2025, so eligible for U18 again in Fall 2025.
    summary = two_season_summary(db_session, tmp_path, [u18_row("02/02/2008")])

    assert (summary.aged_out, summary.did_not_reregister) == (0, 1)


def test_u18_player_without_birthdate_falls_back_to_aged_out(db_session, tmp_path):
    summary = two_season_summary(db_session, tmp_path, [u18_row("")])

    assert (summary.aged_out, summary.did_not_reregister) == (1, 0)


def test_nobody_ages_out_between_fall_and_the_following_spring(db_session, tmp_path):
    """Fall 2025 and Spring 2026 are the same season year (2025-26, U18 = born 2008+),
    so a 2008-born U18 player can still play in Spring 2026."""
    summary = two_season_summary(
        db_session, tmp_path, [u18_row("02/02/2008")], first=FALL_2025, second=SPRING_2026
    )

    assert (summary.aged_out, summary.did_not_reregister) == (0, 1)


def test_aging_out_happens_going_from_spring_into_fall(db_session, tmp_path):
    """The owner's example: 2026-27 U18 is born 2009, so a 2008-born player in Spring
    2026 (2025-26) is too old for Fall 2026."""
    summary = two_season_summary(
        db_session, tmp_path, [u18_row("02/02/2008")], first=SPRING_2026, second=FALL_2026
    )

    assert (summary.aged_out, summary.did_not_reregister) == (1, 0)


def test_season_year_runs_fall_through_spring():
    assert season_year_start("Fall", 2026) == 2026
    assert season_year_start("Spring", 2027) == 2026
    assert season_year_start("Spring", 2026) == 2025


def test_too_old_but_not_in_u18_is_never_aged_out(db_session, tmp_path):
    summary = two_season_summary(
        db_session,
        tmp_path,
        ["R-1,Complete,01/10/2025,Max Cole,U17 Boys,O-1,0.00,Paid,Active,No,05/05/2006\n"],
    )

    assert (summary.aged_out, summary.did_not_reregister) == (0, 1)


def test_only_u18_counts_as_aged_out_for_both_genders(db_session, tmp_path):
    summary = two_season_summary(
        db_session,
        tmp_path,
        [
            "R-1,Complete,01/10/2025,Sam Hart,U18 Boys,O-1,0.00,Paid,Active,No,02/02/2007\n",
            "R-2,Complete,01/11/2025,Ava Ross,U18 Girls,O-2,0.00,Paid,Active,No,04/04/2007\n",
            "R-3,Complete,01/12/2025,Max Cole,U17 Boys,O-3,0.00,Paid,Active,No,05/05/2008\n",
        ],
    )

    assert summary.aged_out == 2  # Sam, Ava
    assert summary.did_not_reregister == 1  # Max played U17 and could still play U18


def test_no_u18_that_season_means_nobody_aged_out(db_session, tmp_path):
    """Top division that ran was U16 Boys / U17 Girls, so still not aging out."""
    summary = two_season_summary(
        db_session,
        tmp_path,
        [
            "R-1,Complete,01/10/2025,Sam Hart,U16 Boys,O-1,0.00,Paid,Active,No,02/02/2009\n",
            "R-2,Complete,01/11/2025,Ava Ross,U17 Girls,O-2,0.00,Paid,Active,No,04/04/2008\n",
        ],
    )

    assert summary.aged_out == 0
    assert summary.did_not_reregister == 2


def test_unmapped_division_is_never_aged_out(db_session, tmp_path):
    # "U9 Boys" isn't a known division, so its age is unknown.
    summary = two_season_summary(
        db_session,
        tmp_path,
        ["R-1,Complete,01/10/2025,Pat Quinn,U9 Boys,O-1,0.00,Paid,Active,No,01/01/2016\n"],
    )

    assert summary.aged_out == 0
    assert summary.did_not_reregister == 1


def test_reregistered_splits_into_next_season_and_after_a_gap(reviewed):
    summary = get_returning_summary(reviewed, "Spring 2025")

    # Jordan and Alex were back in Fall 2025; Morgan skipped Fall and came back in Spring 2026.
    assert summary.next_season == "Fall 2025"
    assert (summary.reregistered_next_season, summary.reregistered_after_gap) == (2, 1)


@pytest.mark.parametrize("season", SEASONS)
def test_the_split_always_adds_up_to_reregistered(reviewed, season):
    summary = get_returning_summary(reviewed, season)

    if summary.reregistered is None:
        assert summary.reregistered_next_season is None
        assert summary.reregistered_after_gap is None
        assert summary.next_season is None
    else:
        assert summary.reregistered_next_season + summary.reregistered_after_gap == summary.reregistered


def test_retention_rate_is_reregistered_over_players_who_could_come_back(reviewed):
    # Spring 2025: 3 of 4 re-registered, nobody aged out -> 75%.
    assert get_returning_summary(reviewed, "Spring 2025").retention_rate == 75.0
    # Fall 2025: 1 of 4 re-registered (Taylor is U18 but still eligible, so not aged out).
    assert get_returning_summary(reviewed, "Fall 2025").retention_rate == 25.0
    # Latest season: nobody has had the chance to come back yet.
    assert get_returning_summary(reviewed, "Spring 2026").retention_rate is None


def test_retention_rate_leaves_aged_out_players_out_of_the_denominator(db_session, tmp_path):
    summary = two_season_summary(
        db_session,
        tmp_path,
        [
            "R-1,Complete,01/10/2025,Sam Hart,U18 Boys,O-1,0.00,Paid,Active,No,02/02/2007\n",
            "R-2,Complete,01/11/2025,Max Cole,U17 Boys,O-2,0.00,Paid,Active,No,05/05/2009\n",
        ],
    )

    # Sam aged out, so only Max could have come back; he didn't -> 0 of 1.
    assert (summary.aged_out, summary.retention_rate) == (1, 0.0)


def test_retention_rate_is_none_when_nobody_could_have_come_back(db_session, tmp_path):
    summary = two_season_summary(db_session, tmp_path, [u18_row("02/02/2007")])

    assert summary.aged_out == 1
    assert summary.retention_rate is None


def test_counts_u18_players_in_their_last_u18_year(db_session, tmp_path):
    # Spring 2025 is 2024-25 (U18 = born 2007+). Born 2007 is the last eligible year;
    # born 2008 can play U18 again in 2025-26.
    summary = two_season_summary(
        db_session,
        tmp_path,
        [
            "R-1,Complete,01/10/2025,Sam Hart,U18 Boys,O-1,0.00,Paid,Active,No,02/02/2007\n",
            "R-2,Complete,01/11/2025,Ava Ross,U18 Girls,O-2,0.00,Paid,Active,No,04/04/2008\n",
        ],
    )

    assert summary.in_last_u18_year == 1
    assert summary.ages_out_after == "Spring 2025"


def test_last_u18_year_is_known_even_for_the_latest_season(db_session, tmp_path):
    """The owner's example: 2026-27 U18 is born 2009, so a 2009-born player in Fall 2026
    is in their last U18 year and ages out after Spring 2027; born 2010 has another year."""
    csv_path = tmp_path / "only.csv"
    csv_path.write_text(
        HEADER
        + "R-1,Complete,09/10/2026,Sam Hart,U18 Boys,O-1,0.00,Paid,Active,No,02/02/2009\n"
        + "R-2,Complete,09/11/2026,Ava Ross,U18 Girls,O-2,0.00,Paid,Active,No,04/04/2010\n"
    )
    import_file(db_session, str(csv_path), season_type="Fall", season_year=2026)

    summary = get_returning_summary(db_session, "Fall 2026")

    assert summary.reregistered is None  # latest season: retention not known yet
    assert summary.in_last_u18_year == 1
    assert summary.ages_out_after == "Spring 2027"


AGE_OUT_ROWS = [
    "R-1,Complete,01/10/2025,Sam Hart,U18 Boys,O-1,0.00,Paid,Active,No,02/02/2007\n",
    "R-2,Complete,01/11/2025,Ava Ross,U18 Girls,O-2,0.00,Paid,Active,No,04/04/2007\n",
    "R-3,Complete,01/12/2025,Kim Lowe,U18 Girls,O-3,0.00,Paid,Active,No,06/06/2008\n",
    "R-4,Complete,01/13/2025,Max Cole,U17 Boys,O-4,0.00,Paid,Active,No,05/05/2008\n",
]


def test_player_lists_names_exactly_the_players_counted(db_session, tmp_path):
    summary = two_season_summary(db_session, tmp_path, AGE_OUT_ROWS)

    names = get_player_lists(db_session, "Spring 2025")

    assert [(p.name, p.division) for p in names.aged_out] == [
        ("Sam Hart", "U18 Boys"),
        ("Ava Ross", "U18 Girls"),
    ]
    assert len(names.aged_out) == summary.aged_out
    assert len(names.in_last_u18_year) == summary.in_last_u18_year
    assert names.ages_out_after == "Spring 2025"


def test_player_lists_has_no_birthdates_or_ids(db_session, tmp_path):
    two_season_summary(db_session, tmp_path, AGE_OUT_ROWS)

    payload = asdict(get_player_lists(db_session, "Spring 2025"))

    text = str(payload)
    assert "birth" not in text and "2007" not in text and "participant_id" not in text


@pytest.mark.parametrize("season", SEASONS)
def test_player_lists_always_agrees_with_the_counts(reviewed, season):
    summary = get_returning_summary(reviewed, season)
    names = get_player_lists(reviewed, season)

    assert (None if names.aged_out is None else len(names.aged_out)) == summary.aged_out
    assert len(names.in_last_u18_year) == summary.in_last_u18_year


def test_latest_season_has_no_aged_out_list_yet(reviewed):
    assert get_player_lists(reviewed, "Spring 2026").aged_out is None


def test_says_which_season_the_after_a_gap_players_came_back_in(reviewed):
    summary = get_returning_summary(reviewed, "Spring 2025")

    # Morgan skipped Fall 2025 and came back in Spring 2026.
    assert summary.came_back_after_gap_in == [{"season": "Spring 2026", "count": 1}]
    assert sum(x["count"] for x in summary.came_back_after_gap_in) == summary.reregistered_after_gap


def test_no_gap_returns_means_an_empty_list(reviewed):
    assert get_returning_summary(reviewed, "Fall 2025").came_back_after_gap_in == []
    assert get_returning_summary(reviewed, "Spring 2026").came_back_after_gap_in is None


def test_did_not_reregister_names_exactly_the_players_counted(db_session, tmp_path):
    summary = two_season_summary(db_session, tmp_path, AGE_OUT_ROWS)

    names = get_player_lists(db_session, "Spring 2025")

    # Kim (U18, born 2008, could play again) and Max (U17) didn't come back.
    assert [(p.name, p.division) for p in names.did_not_reregister] == [
        ("Max Cole", "U17 Boys"),
        ("Kim Lowe", "U18 Girls"),
    ]
    assert len(names.did_not_reregister) == summary.did_not_reregister


@pytest.mark.parametrize("season", SEASONS)
def test_did_not_reregister_list_always_agrees_with_the_count(reviewed, season):
    summary = get_returning_summary(reviewed, season)
    names = get_player_lists(reviewed, season)

    expected = summary.did_not_reregister
    assert (None if names.did_not_reregister is None else len(names.did_not_reregister)) == expected
