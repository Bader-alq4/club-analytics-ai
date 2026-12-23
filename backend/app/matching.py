"""Cross-season player matching.

Design notes (documented here since the spec leaves these underspecified):

- Only Complete registrations are considered, matching the existing "Enrolled" counting
  rule (`app/enrollment.py`), so someone who never actually enrolled isn't a candidate.
- A person can have more than one Complete Registration in a season (the existing
  "duplicate person" case, flagged at import time). This still collapses to one
  (participant_id, name, birthdate) per season, the same deduplication enrollment
  counting already relies on.
- Two different real people sharing the same cleaned name within one season isn't
  specially handled beyond what's below: if a name has more than one earlier-season
  candidate and exactly one shares the later person's birthdate, that one is the auto
  match; otherwise every candidate for that name becomes a review item, since the
  birthdate didn't disambiguate it.
- In practice the importer already merges same-name people within a season into one
  participant (the "duplicate person in season" rule), so within one season pair each
  person has at most one candidate. Confirming a match therefore never needs to resolve
  competing candidates for the same person.
- Season chronology is (year, Spring before Fall). Every earlier season is compared
  against every later one, since returning in *any* later season counts (spec §7).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.enrollment import UNMAPPED, season_chronology_key, seasons_in_order
from app.models import (
    Division,
    ParticipantIdentity,
    ParticipantMatch,
    Registration,
    Season,
)

DECISIONS = ("confirmed", "rejected")  # the owner's calls, never changed by re-running the matcher


@dataclass
class MatchCandidate:
    earlier_participant_id: int
    later_participant_id: int
    status: str  # "auto" | "review"
    reason: str  # "birthdate_match" | "birthdate_missing" | "birthdate_mismatch"


def _season_identities(db: Session, season_name: str) -> list[tuple[int, str, date | None]]:
    """(participant_id, full_name_clean, birthdate) for each distinct enrolled person in a season."""
    season = db.query(Season).filter_by(name=season_name).one_or_none()
    if season is None:
        return []

    rows = (
        db.query(
            ParticipantIdentity.participant_id,
            ParticipantIdentity.full_name_clean,
            ParticipantIdentity.birthdate,
        )
        .join(Registration, Registration.participant_id == ParticipantIdentity.participant_id)
        .filter(Registration.season_id == season.id, Registration.status == "Complete")
        .distinct()
        .all()
    )
    return list(rows)


def find_cross_season_matches(
    db: Session, earlier_season_name: str, later_season_name: str
) -> list[MatchCandidate]:
    """Match enrolled people in `later_season_name` back to `earlier_season_name`.

    Only returns a candidate when the later person's cleaned name matches at least
    one earlier person's. A later person with no name match at all isn't returned;
    they're either new or non-returning from this pair's perspective, not a candidate.
    """
    earlier = _season_identities(db, earlier_season_name)
    later = _season_identities(db, later_season_name)

    by_name: dict[str, list[tuple[int, date | None]]] = defaultdict(list)
    for participant_id, name, birthdate in earlier:
        by_name[name].append((participant_id, birthdate))

    candidates: list[MatchCandidate] = []
    for later_participant_id, name, later_birthdate in later:
        earlier_entries = by_name.get(name)
        if not earlier_entries:
            continue

        exact_matches = [
            participant_id
            for participant_id, birthdate in earlier_entries
            if birthdate is not None and later_birthdate is not None and birthdate == later_birthdate
        ]
        if len(exact_matches) == 1:
            candidates.append(
                MatchCandidate(exact_matches[0], later_participant_id, "auto", "birthdate_match")
            )
            continue

        # Either no earlier entry's birthdate matches, more than one does (an
        # otherwise-unseen duplicate-birthdate collision), or a birthdate is missing
        # on one side. None of those are a confident automatic match.
        for participant_id, birthdate in earlier_entries:
            if birthdate is None or later_birthdate is None:
                reason = "birthdate_missing"
            elif birthdate == later_birthdate:
                reason = "birthdate_match"
            else:
                reason = "birthdate_mismatch"
            candidates.append(MatchCandidate(participant_id, later_participant_id, "review", reason))

    return candidates


@dataclass
class MatchRunReport:
    new_auto: int = 0
    new_pending: int = 0
    updated: int = 0
    already_recorded: int = 0


def persist_matches(db: Session, earlier_season_name: str, later_season_name: str) -> MatchRunReport:
    """Run the matcher for a season pair and bring `participant_matches` up to date.

    The owner's decisions ("confirmed"/"rejected") are never touched. Rows the matcher
    produced itself ("auto"/"pending") are re-checked against the current data and
    updated if the answer changed, e.g. a pair that was "pending" because one side had
    no birthdate becomes "auto" once that birthdate is filled in. Never creates a second
    row for the same pair. Safe to call again at any time.
    """
    report = MatchRunReport()

    for candidate in find_cross_season_matches(db, earlier_season_name, later_season_name):
        status = "auto" if candidate.status == "auto" else "pending"
        existing = (
            db.query(ParticipantMatch)
            .filter_by(
                earlier_participant_id=candidate.earlier_participant_id,
                later_participant_id=candidate.later_participant_id,
            )
            .one_or_none()
        )
        if existing is not None:
            if existing.status in DECISIONS or (existing.status, existing.reason) == (
                status,
                candidate.reason,
            ):
                report.already_recorded += 1
            else:
                existing.status = status
                existing.reason = candidate.reason
                report.updated += 1
            continue

        db.add(
            ParticipantMatch(
                earlier_participant_id=candidate.earlier_participant_id,
                later_participant_id=candidate.later_participant_id,
                status=status,
                reason=candidate.reason,
            )
        )
        if status == "auto":
            report.new_auto += 1
        else:
            report.new_pending += 1

    db.commit()
    return report


def persist_all_matches(db: Session) -> MatchRunReport:
    """Run `persist_matches` for every (earlier, later) season pair, oldest first."""
    seasons = seasons_in_order(db)
    total = MatchRunReport()
    for i, earlier in enumerate(seasons):
        for later in seasons[i + 1 :]:
            report = persist_matches(db, earlier.name, later.name)
            total.new_auto += report.new_auto
            total.new_pending += report.new_pending
            total.updated += report.updated
            total.already_recorded += report.already_recorded
    return total


@dataclass
class PersonSnapshot:
    name: str
    birthdate: date | None
    season: str
    division: str


@dataclass
class ReviewItem:
    match_id: int
    reason: str
    earlier: PersonSnapshot
    later: PersonSnapshot


def _snapshot(db: Session, participant_id: int) -> tuple[PersonSnapshot, Season]:
    identity = db.query(ParticipantIdentity).filter_by(participant_id=participant_id).one()
    registration = (
        db.query(Registration)
        .filter_by(participant_id=participant_id, status="Complete")
        .order_by(Registration.registration_date.desc())
        .first()
    )
    season = db.get(Season, registration.season_id)
    division = db.get(Division, registration.division_id) if registration.division_id else None
    snapshot = PersonSnapshot(
        name=identity.full_name_clean,
        birthdate=identity.birthdate,
        season=season.name,
        division=division.name if division else UNMAPPED,
    )
    return snapshot, season


def list_pending_reviews(db: Session) -> list[ReviewItem]:
    """Every match still awaiting the owner's decision, with the names, birthdates,
    seasons, and divisions needed to judge it. For the owner's own terminal only:
    never an API response, the dashboard, or an LLM."""
    keyed = []
    for match in db.query(ParticipantMatch).filter_by(status="pending").all():
        earlier, earlier_season = _snapshot(db, match.earlier_participant_id)
        later, later_season = _snapshot(db, match.later_participant_id)
        sort_key = (season_chronology_key(later_season), later.name, season_chronology_key(earlier_season))
        keyed.append((sort_key, ReviewItem(match.id, match.reason, earlier, later)))
    return [item for _, item in sorted(keyed, key=lambda pair: pair[0])]


def decide_match(db: Session, match_id: int, decision: str) -> ParticipantMatch:
    """Record the owner's decision. Any row can be decided, including re-deciding one
    already confirmed or rejected. The owner's explicit call is final."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}, got {decision!r}")
    match = db.get(ParticipantMatch, match_id)
    if match is None:
        raise ValueError(f"no match with id {match_id}")
    match.status = decision
    db.commit()
    return match
