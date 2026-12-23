"""A season compared with the same season one year earlier (Spring to Spring, Fall to
Fall). Totals only, never a list of players, and never a guess:

- No same-type season a year earlier on record -> every "prior" figure is None.
- A percentage change is None when the prior figure is zero or missing (spec §5).
- A division with nobody enrolled in a season "didn't run" that season -> None, not 0.

Composition explains where this season's players came from: back from that comparable
season, returning from some other earlier season, new, or still awaiting a match review.
The four always add up to this season's enrolled total.

Movers pick out the divisions with the largest gain and largest drop (among divisions
that ran in both seasons; ties are all reported), plus divisions that started or
stopped running between the two seasons.
"""

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.enrollment import enrolled_registrations, get_enrollment_summary
from app.importer import DIVISION_LABEL_PATTERN
from app.models import ParticipantMatch, Season
from app.retention import LINKED_STATUSES, get_returning_summary

GENDER_ORDER = {"Boys": 0, "Girls": 1, "Unknown": 2}


@dataclass
class Change:
    label: str
    prior: int | None
    current: int | None
    change: int | None
    change_pct: float | None


@dataclass
class Composition:
    back_from_comparable: int
    returning_from_other_seasons: int
    new: int
    awaiting_review: int


@dataclass
class Movers:
    """The divisions that changed most vs the comparable season. Lists, because ties
    are reported as ties rather than picking one arbitrarily."""

    biggest_gain: list[Change]
    biggest_drop: list[Change]
    started: list[str]  # ran this season, not the comparable one
    stopped: list[str]  # ran the comparable season, not this one


@dataclass
class SeasonComparison:
    season: str
    found: bool
    comparable_season: str | None = None
    totals: Change | None = None
    divisions: list[Change] = field(default_factory=list)
    genders: list[Change] = field(default_factory=list)
    composition: Composition | None = None
    movers: Movers | None = None


def _movers(divisions: list[Change]) -> Movers:
    both = [d for d in divisions if d.change is not None]
    top = max((d.change for d in both), default=0)
    bottom = min((d.change for d in both), default=0)
    return Movers(
        biggest_gain=[d for d in both if top > 0 and d.change == top],
        biggest_drop=[d for d in both if bottom < 0 and d.change == bottom],
        started=[d.label for d in divisions if d.prior is None and d.current is not None],
        stopped=[d.label for d in divisions if d.prior is not None and d.current is None],
    )


def _change(label: str, prior: int | None, current: int | None) -> Change:
    diff = current - prior if prior is not None and current is not None else None
    pct = round(diff / prior * 100, 1) if diff is not None and prior else None
    return Change(label, prior, current, diff, pct)


def _division_sort_key(name: str) -> tuple[int, int, str]:
    match = DIVISION_LABEL_PATTERN.match(name)
    if match is None:
        return (999, 9, name)
    age, gender = match.groups()
    return (int(age), 0 if gender == "Boys" else 1, name)


def _by_gender(by_division: dict[str, int]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for name, count in by_division.items():
        match = DIVISION_LABEL_PATTERN.match(name)
        gender = match.group(2) if match else "Unknown"
        totals[gender] = totals.get(gender, 0) + count
    return totals


def get_season_comparison(db: Session, season_name: str) -> SeasonComparison:
    season = db.query(Season).filter_by(name=season_name).one_or_none()
    if season is None:
        return SeasonComparison(season=season_name, found=False)

    comparable = (
        db.query(Season).filter_by(type=season.type, year=season.year - 1).one_or_none()
    )
    current = get_enrollment_summary(db, season.name)
    prior = get_enrollment_summary(db, comparable.name) if comparable else None

    result = SeasonComparison(
        season=season.name,
        found=True,
        comparable_season=comparable.name if comparable else None,
        totals=_change(
            "Enrolled", prior["total_enrolled"] if prior else None, current["total_enrolled"]
        ),
    )

    prior_divisions = prior["by_division"] if prior else {}
    division_names = sorted(
        set(current["by_division"]) | set(prior_divisions), key=_division_sort_key
    )
    for name in division_names:
        result.divisions.append(
            _change(
                name,
                prior_divisions.get(name) if prior else None,
                current["by_division"].get(name),
            )
        )

    if comparable:
        result.movers = _movers(result.divisions)

    # Unlike a division, a gender with nobody enrolled is a real zero, not "didn't run".
    current_genders = _by_gender(current["by_division"])
    prior_genders = _by_gender(prior_divisions) if prior else {}
    for gender in sorted(set(current_genders) | set(prior_genders), key=GENDER_ORDER.get):
        result.genders.append(
            _change(
                gender,
                prior_genders.get(gender, 0) if prior else None,
                current_genders.get(gender, 0),
            )
        )

    returning = get_returning_summary(db, season.name)
    if returning.returning is not None:
        current_ids = set(enrolled_registrations(db, season))
        back = 0
        if comparable:
            comparable_ids = set(enrolled_registrations(db, comparable))
            linked = db.query(ParticipantMatch.later_participant_id).filter(
                ParticipantMatch.status.in_(LINKED_STATUSES),
                ParticipantMatch.earlier_participant_id.in_(comparable_ids),
                ParticipantMatch.later_participant_id.in_(current_ids),
            )
            back = len({pid for (pid,) in linked})
        result.composition = Composition(
            back_from_comparable=back,
            returning_from_other_seasons=returning.returning - back,
            new=returning.new,
            awaiting_review=returning.returning_awaiting_review,
        )

    return result
