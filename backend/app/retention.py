"""Returning, new, and non-returning counts for a season. Totals only, never a list of
players, and never a guess: anything that can't be known yet is None.

Rules (spec §7):

- Two records are the same person only via a `participant_matches` row that is "auto"
  or "confirmed". "rejected" means different people. "pending" is counted in neither
  direction; it's reported as awaiting review instead.
- Returning = linked to someone in any earlier season; otherwise new. Unknowable (None)
  for the earliest imported season, since those players may predate the data.
- Re-registered = linked to someone in any later season. Unknowable (None) for the
  latest imported season. Split into "the very next season" (the next imported season
  in calendar order) and "after a gap" (skipped at least one season, came back later).
- Eligibility goes by birth year, per *season year*: a season year runs Fall Y through
  Spring Y+1 (e.g. Fall 2026 + Spring 2027 = 2026-27), and U18 that year is born Y-17 or
  later (2026-27: born 2009+; born 2008 is too old). So Fall and the following Spring
  share eligibility, so nobody can age out between them; aging out only happens going
  from a Spring into the next Fall.
- Aged out = didn't re-register, played U18 (Boys or Girls) that season, and is too old
  for U18 in the next season's season year. U18 spans more than one birth year, so a
  player who could still have played U18 did not re-register. They didn't age out.
  With no birthdate on file, playing U18 is the best available signal and counts.
- A player in any lower division is never aged out, even in a season where nothing above
  it ran, and neither is a player in an unmapped division. Everyone else who didn't
  re-register is "did not re-register". No other reason is ever inferred.
- Retention rate = re-registered ÷ (enrolled − aged out): of the players who *could*
  have come back, the share who did. None when there's no later season yet, or nobody
  could have come back. Players still awaiting a match review count as not (yet)
  re-registered, so the rate can only go up as reviews are settled.
- in_last_u18_year = this season's U18 players in their final eligible season year, and
  ages_out_after = the last season of that year (Spring). A planning number, known even
  for the most recent season. No birthdate on file counts, as for aged out.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.enrollment import UNMAPPED, enrolled_registrations, seasons_in_order
from app.importer import DIVISION_LABEL_PATTERN
from app.matching import find_cross_season_matches
from app.models import (
    Division,
    ParticipantIdentity,
    ParticipantMatch,
    Registration,
    Season,
)

LINKED_STATUSES = ("auto", "confirmed")
TOP_DIVISION_AGE = 18


@dataclass
class ReturningSummary:
    season: str
    found: bool
    enrolled: int | None = None
    returning: int | None = None
    new: int | None = None
    returning_awaiting_review: int | None = None
    reregistered: int | None = None
    next_season: str | None = None
    reregistered_next_season: int | None = None
    reregistered_after_gap: int | None = None
    # For those who came back after a gap: the season they first came back in, oldest
    # first, e.g. [{"season": "Fall 2026", "count": 2}].
    came_back_after_gap_in: list[dict] | None = None
    aged_out: int | None = None
    did_not_reregister: int | None = None
    retention_awaiting_review: int | None = None
    retention_rate: float | None = None
    in_last_u18_year: int | None = None
    ages_out_after: str | None = None
    matching_current: bool = True


def _division_age(division_name: str) -> int | None:
    match = DIVISION_LABEL_PATTERN.match(division_name)
    return int(match.group(1)) if match else None


def season_year_start(season_type: str, year: int) -> int:
    """The season year runs Fall Y through Spring Y+1, named by its first year."""
    return year if season_type == "Fall" else year - 1


def _next_season(season: Season) -> tuple[str, int]:
    """Spring Y is followed by Fall Y; Fall Y by Spring Y+1."""
    return ("Fall", season.year) if season.type == "Spring" else ("Spring", season.year + 1)


def _u18_eligible(birth_year: int, start_year: int) -> bool:
    """U18 in season year Y-(Y+1) is born Y-17 or later."""
    return start_year - birth_year <= TOP_DIVISION_AGE - 1


def _aged_out(division_age: int | None, birthdate: date | None, next_start_year: int) -> bool:
    if division_age != TOP_DIVISION_AGE:
        return False
    if birthdate is None:
        return True
    return not _u18_eligible(birthdate.year, next_start_year)


def _in_last_u18_year(division_age: int | None, birthdate: date | None, start_year: int) -> bool:
    if division_age != TOP_DIVISION_AGE:
        return False
    if birthdate is None:
        return True
    return not _u18_eligible(birthdate.year, start_year + 1)


def _link_state(statuses: list[str]) -> str:
    if any(status in LINKED_STATUSES for status in statuses):
        return "linked"
    if "pending" in statuses:
        return "pending"
    return "none"


def is_matching_current(db: Session) -> bool:
    """False if any season pair has a candidate that `persist_all_matches` hasn't
    recorded yet, i.e. a season was imported after matching was last run."""
    recorded = {
        (earlier, later)
        for earlier, later in db.query(
            ParticipantMatch.earlier_participant_id, ParticipantMatch.later_participant_id
        ).all()
    }
    seasons = seasons_in_order(db)
    for i, earlier in enumerate(seasons):
        for later in seasons[i + 1 :]:
            for candidate in find_cross_season_matches(db, earlier.name, later.name):
                if (candidate.earlier_participant_id, candidate.later_participant_id) not in recorded:
                    return False
    return True


@dataclass
class _SeasonFacts:
    """Everything needed to classify each enrolled player of one season."""

    season: Season
    enrolled: dict[int, Registration]
    has_earlier: bool
    next_season: Season | None
    backward: dict[int, list[str]]
    forward: dict[int, list[str]]
    forward_links: dict[int, set[int]]
    age: dict[int, int | None]
    birthdates: dict[int, date | None]
    this_start: int
    next_start: int

    def forward_category(self, pid: int) -> str:
        """The one place a player's "did they come back?" category is decided."""
        state = _link_state(self.forward[pid])
        if state == "linked":
            return "reregistered"
        if state == "pending":
            return "awaiting_review"
        if _aged_out(self.age[pid], self.birthdates.get(pid), self.next_start):
            return "aged_out"
        return "did_not_reregister"

    def in_last_u18_year(self, pid: int) -> bool:
        return _in_last_u18_year(self.age[pid], self.birthdates.get(pid), self.this_start)


def _season_facts(db: Session, season: Season) -> _SeasonFacts:
    enrolled = enrolled_registrations(db, season)
    participant_ids = set(enrolled)

    ordered = seasons_in_order(db)
    position = [s.id for s in ordered].index(season.id)

    backward: dict[int, list[str]] = {pid: [] for pid in participant_ids}
    forward: dict[int, list[str]] = {pid: [] for pid in participant_ids}
    forward_links: dict[int, set[int]] = {pid: set() for pid in participant_ids}
    matches = db.query(ParticipantMatch).filter(
        or_(
            ParticipantMatch.later_participant_id.in_(participant_ids),
            ParticipantMatch.earlier_participant_id.in_(participant_ids),
        )
    )
    # Each participant belongs to exactly one season, so a match where they're the
    # "later" side always points back to an earlier season, and vice versa.
    for match in matches:
        if match.later_participant_id in backward:
            backward[match.later_participant_id].append(match.status)
        if match.earlier_participant_id in forward:
            forward[match.earlier_participant_id].append(match.status)
            if match.status in LINKED_STATUSES:
                forward_links[match.earlier_participant_id].add(match.later_participant_id)

    division_names = {d.id: d.name for d in db.query(Division).all()}
    birthdates = dict(
        db.query(ParticipantIdentity.participant_id, ParticipantIdentity.birthdate)
        .filter(ParticipantIdentity.participant_id.in_(participant_ids))
        .all()
    )
    return _SeasonFacts(
        season=season,
        enrolled=enrolled,
        has_earlier=position > 0,
        next_season=ordered[position + 1] if position < len(ordered) - 1 else None,
        backward=backward,
        forward=forward,
        forward_links=forward_links,
        age={
            pid: _division_age(division_names[reg.division_id]) if reg.division_id else None
            for pid, reg in enrolled.items()
        },
        birthdates=birthdates,
        this_start=season_year_start(season.type, season.year),
        next_start=season_year_start(*_next_season(season)),
    )


def get_returning_summary(db: Session, season_name: str) -> ReturningSummary:
    season = db.query(Season).filter_by(name=season_name).one_or_none()
    if season is None:
        return ReturningSummary(season=season_name, found=False)

    facts = _season_facts(db, season)
    participant_ids = set(facts.enrolled)

    summary = ReturningSummary(
        season=season_name,
        found=True,
        enrolled=len(facts.enrolled),
        matching_current=is_matching_current(db),
        in_last_u18_year=sum(facts.in_last_u18_year(pid) for pid in participant_ids),
        ages_out_after=f"Spring {facts.this_start + 1}",
    )

    if facts.has_earlier:
        states = [_link_state(facts.backward[pid]) for pid in participant_ids]
        summary.returning = states.count("linked")
        summary.returning_awaiting_review = states.count("pending")
        summary.new = states.count("none")

    if facts.next_season is not None:
        next_season_ids = set(enrolled_registrations(db, facts.next_season))
        summary.next_season = facts.next_season.name
        summary.reregistered = summary.aged_out = summary.did_not_reregister = 0
        summary.retention_awaiting_review = 0
        summary.reregistered_next_season = summary.reregistered_after_gap = 0
        later_ids = set().union(*facts.forward_links.values())
        season_of = dict(
            db.query(Registration.participant_id, Registration.season_id)
            .filter(Registration.participant_id.in_(later_ids))
            .all()
        )
        order = {s.id: i for i, s in enumerate(seasons_in_order(db))}
        season_names = {s.id: s.name for s in seasons_in_order(db)}
        gap_counts: dict[int, int] = {}
        for pid in participant_ids:
            category = facts.forward_category(pid)
            if category == "reregistered":
                summary.reregistered += 1
                if facts.forward_links[pid] & next_season_ids:
                    summary.reregistered_next_season += 1
                else:
                    summary.reregistered_after_gap += 1
                    first_back = min((season_of[lp] for lp in facts.forward_links[pid]), key=order.get)
                    gap_counts[first_back] = gap_counts.get(first_back, 0) + 1
            elif category == "awaiting_review":
                summary.retention_awaiting_review += 1
            elif category == "aged_out":
                summary.aged_out += 1
            else:
                summary.did_not_reregister += 1

        summary.came_back_after_gap_in = [
            {"season": season_names[sid], "count": n}
            for sid, n in sorted(gap_counts.items(), key=lambda item: order[item[0]])
        ]

        could_return = summary.enrolled - summary.aged_out
        if could_return > 0:
            summary.retention_rate = round(summary.reregistered / could_return * 100, 1)

    return summary


@dataclass
class NamedPlayer:
    name: str
    division: str


@dataclass
class PlayerLists:
    """Names behind three counts. This is the only place the dashboard shows names
    (owner-approved): aged out, did not re-register, and in their last U18 year. Name
    and division only: no birthdates, no IDs."""

    season: str
    found: bool
    aged_out: list[NamedPlayer] | None = None  # None when there's no later season yet
    did_not_reregister: list[NamedPlayer] | None = None  # None when there's no later season yet
    in_last_u18_year: list[NamedPlayer] | None = None
    ages_out_after: str | None = None


def get_player_lists(db: Session, season_name: str) -> PlayerLists:
    season = db.query(Season).filter_by(name=season_name).one_or_none()
    if season is None:
        return PlayerLists(season=season_name, found=False)

    facts = _season_facts(db, season)
    names = dict(
        db.query(ParticipantIdentity.participant_id, ParticipantIdentity.full_name_clean)
        .filter(ParticipantIdentity.participant_id.in_(facts.enrolled))
        .all()
    )
    division_names = {d.id: d.name for d in db.query(Division).all()}

    def named(pids) -> list[NamedPlayer]:
        players = [
            NamedPlayer(
                name=names[pid],
                division=division_names.get(facts.enrolled[pid].division_id, UNMAPPED),
            )
            for pid in pids
        ]
        return sorted(players, key=lambda p: (p.division, p.name))

    def category(name: str) -> list[NamedPlayer] | None:
        if facts.next_season is None:
            return None
        return named(pid for pid in facts.enrolled if facts.forward_category(pid) == name)

    return PlayerLists(
        season=season.name,
        found=True,
        aged_out=category("aged_out"),
        did_not_reregister=category("did_not_reregister"),
        in_last_u18_year=named(pid for pid in facts.enrolled if facts.in_last_u18_year(pid)),
        ages_out_after=f"Spring {facts.this_start + 1}",
    )
