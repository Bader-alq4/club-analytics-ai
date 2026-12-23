"""Read-only enrollment counts. Backend-computed, never estimated by an LLM."""

from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from app.models import Division, ImportJob, Registration, Season

UNMAPPED = "unmapped"


def season_chronology_key(season: Season) -> tuple[int, int, str]:
    """Real calendar order: by year, Spring before Fall (not alphabetical)."""
    return (season.year, 0 if season.type == "Spring" else 1, season.name)


def seasons_in_order(db: Session) -> list[Season]:
    return sorted(db.query(Season).all(), key=season_chronology_key)


def list_seasons(db: Session) -> list[str]:
    """Just the names, oldest first in calendar order, so the frontend can offer a season picker."""
    return [s.name for s in seasons_in_order(db)]


def enrolled_registrations(db: Session, season: Season) -> dict[int, Registration]:
    """Each enrolled participant's registration for the season. This is the single definition
    of "enrolled" that every count in the app builds on.

    A participant can end up with more than one Complete registration in a season (the
    "duplicate person" case, flagged during import). They're counted once, using their
    most recent registration's division to decide the bucket, a documented
    simplification, not a guess at who they "really" are.
    """
    completed = (
        db.query(Registration)
        .filter(Registration.season_id == season.id, Registration.status == "Complete")
        .all()
    )
    latest_by_participant: dict[int, Registration] = {}
    for reg in completed:
        current = latest_by_participant.get(reg.participant_id)
        if current is None or (reg.registration_date or date.min) >= (current.registration_date or date.min):
            latest_by_participant[reg.participant_id] = reg
    return latest_by_participant


def get_enrollment_summary(db: Session, season_name: str) -> dict:
    season = db.query(Season).filter_by(name=season_name).one_or_none()
    if season is None:
        return {
            "season": season_name,
            "found": False,
            "total_enrolled": None,
            "by_division": {},
            "last_updated": None,
        }

    last_job = (
        db.query(ImportJob)
        .filter(ImportJob.season_id == season.id, ImportJob.status == "succeeded")
        .order_by(ImportJob.finished_at.desc())
        .first()
    )
    last_updated = last_job.finished_at.isoformat() if last_job and last_job.finished_at else None

    latest_by_participant = enrolled_registrations(db, season)

    division_names = {d.id: d.name for d in db.query(Division).all()}
    by_division: dict[str, int] = defaultdict(int)
    for reg in latest_by_participant.values():
        label = division_names.get(reg.division_id, UNMAPPED) if reg.division_id else UNMAPPED
        by_division[label] += 1

    return {
        "season": season_name,
        "found": True,
        "total_enrolled": len(latest_by_participant),
        "by_division": dict(by_division),
        "last_updated": last_updated,
    }
