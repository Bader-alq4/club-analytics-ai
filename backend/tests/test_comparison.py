"""Fixture seasons (see tests/fixtures/matching_season_*.csv):

  Spring 2025: Jordan (U15 Boys), Alex (U15 Boys), Taylor (U17 Girls), Morgan (U16 Boys)
  Fall 2025:   Jordan, Alex (U16 Boys), Taylor (U18 Girls), Casey (U15 Boys)
  Spring 2026: Jordan (U16 Boys), Morgan (U17 Boys), Riley (U15 Girls)
"""

import pytest

from app.comparison import Change, _change, _movers, get_season_comparison
from app.enrollment import get_enrollment_summary
from app.matching import persist_all_matches


@pytest.fixture()
def matched(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    return three_seasons_imported


def test_spring_is_compared_with_the_previous_spring(matched):
    result = get_season_comparison(matched, "Spring 2026")

    assert result.comparable_season == "Spring 2025"
    assert result.totals == Change("Enrolled", 4, 3, -1, -25.0)


def test_each_division_shows_prior_current_and_change(matched):
    result = get_season_comparison(matched, "Spring 2026")

    assert result.divisions == [
        Change("U15 Boys", 2, None, None, None),  # didn't run in Spring 2026
        Change("U15 Girls", None, 1, None, None),  # didn't run in Spring 2025
        Change("U16 Boys", 1, 1, 0, 0.0),
        Change("U17 Boys", None, 1, None, None),
        Change("U17 Girls", 1, None, None, None),
    ]


def test_boys_and_girls_totals(matched):
    result = get_season_comparison(matched, "Spring 2026")

    assert result.genders == [
        Change("Boys", 3, 2, -1, -33.3),
        Change("Girls", 1, 1, 0, 0.0),
    ]


def test_composition_says_where_this_seasons_players_came_from(matched):
    result = get_season_comparison(matched, "Spring 2026")

    # Jordan and Morgan played Spring 2025; Riley is new.
    assert result.composition.back_from_comparable == 2
    assert result.composition.returning_from_other_seasons == 0
    assert result.composition.new == 1
    assert result.composition.awaiting_review == 0


def test_no_season_a_year_earlier_means_no_comparison_not_zero(matched):
    result = get_season_comparison(matched, "Fall 2025")

    assert result.comparable_season is None
    assert result.totals == Change("Enrolled", None, 4, None, None)
    assert all(d.prior is None and d.change is None for d in result.divisions)
    assert all(g.prior is None for g in result.genders)
    # Still knows where players came from, just none from a "Fall 2024".
    assert result.composition.back_from_comparable == 0
    assert result.composition.returning_from_other_seasons == 1  # Jordan, from Spring 2025
    assert result.composition.awaiting_review == 2  # Alex and Taylor, not yet reviewed


def test_earliest_season_has_no_composition(matched):
    assert get_season_comparison(matched, "Spring 2025").composition is None


@pytest.mark.parametrize("season", ["Spring 2025", "Fall 2025", "Spring 2026"])
def test_everything_adds_up_to_the_enrolled_total(matched, season):
    result = get_season_comparison(matched, season)
    enrolled = get_enrollment_summary(matched, season)["total_enrolled"]

    assert result.totals.current == enrolled
    assert sum(d.current or 0 for d in result.divisions) == enrolled
    assert sum(g.current for g in result.genders) == enrolled
    if result.composition:
        c = result.composition
        assert c.back_from_comparable + c.returning_from_other_seasons + c.new + c.awaiting_review == enrolled


def test_percent_change_is_not_shown_when_prior_is_zero():
    assert _change("Girls", 0, 5) == Change("Girls", 0, 5, 5, None)


def test_unknown_season(db_session):
    assert get_season_comparison(db_session, "Fall 2099").found is False


def test_movers_lists_divisions_that_started_and_stopped(matched):
    movers = get_season_comparison(matched, "Spring 2026").movers

    assert movers.started == ["U15 Girls", "U17 Boys"]
    assert movers.stopped == ["U15 Boys", "U17 Girls"]
    # The only division in both seasons (U16 Boys) didn't change -> no gain or drop.
    assert (movers.biggest_gain, movers.biggest_drop) == ([], [])


def test_movers_reports_the_biggest_gain_and_drop_including_ties():
    movers = _movers(
        [
            Change("U15 Boys", 14, 10, -4, -28.6),
            Change("U16 Boys", 10, 12, 2, 20.0),
            Change("U17 Girls", 11, 25, 14, 127.3),
            Change("U17 Boys", 11, 25, 14, 127.3),
            Change("U18 Girls", None, 9, None, None),
        ]
    )

    assert [d.label for d in movers.biggest_gain] == ["U17 Girls", "U17 Boys"]
    assert [d.label for d in movers.biggest_drop] == ["U15 Boys"]
    assert movers.started == ["U18 Girls"]


def test_no_comparable_season_means_no_movers(matched):
    assert get_season_comparison(matched, "Fall 2025").movers is None
