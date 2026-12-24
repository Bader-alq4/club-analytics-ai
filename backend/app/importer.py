"""TeamSnap CSV import.

Design notes (documented here since the spec leaves these underspecified):

- Fatal errors (missing required header columns) reject the whole file with zero DB
  writes. Extra, unexpected columns are allowed. A real export has been seen with
  Birthdate, Guardian Email, Registrant, and Registrant Email alongside the documented
  ones. None of those are required, and Guardian Email/Registrant/Registrant Email are
  still never read or stored. Birthdate is the one exception: it's read and stored on
  `ParticipantIdentity` (for Phase 3 matching), but it's still optional: a missing or
  unparseable value just leaves `birthdate=None`, never a rejection.
- Birthdate backfill: if a person already on file for the season has no birthdate and
  the file has one, it's filled in (seasons imported before birthdate was stored get it
  on re-import). A stored birthdate is never overwritten; if the file disagrees, the
  stored one is kept and a warning is raised.
- Per-row "rejected" = a hard parse failure (missing Registration ID/Participant, or an
  unparseable Date). No registration is saved for that row.
- Per-row "warning" = a soft issue where a registration is still saved: an unmapped
  Participant Group (saved with division_id=None, bucketed as "unmapped" in reports), a
  birthdate that disagrees with the one on file, or the same person appearing in this
  file under more than one Registration ID ("duplicate person in season" per the
  counting rules). The duplicate check looks only at this file, so re-importing the
  same file reports exactly the same warnings as the first import.
- Name matching only merges two rows into one person when nothing rules that out. A row
  whose birthdate disagrees with a name already stored from an earlier import is still
  kept as that same person (the stored birthdate is never overwritten; see above). But
  two rows in the *same* file sharing a cleaned name with different birthdates are two
  different people, not one: each gets its own participant, with a warning explaining
  why, instead of silently merging and undercounting enrollment by one.
- Re-running the same file is idempotent: a row whose values are unchanged from what's
  already stored counts as "skipped", not "updated" or "added".
- Everything in one run commits or rolls back together (via `import_file`); `run_import`
  itself never commits.
"""

import csv
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.models import (
    DivisionMapping,
    ImportIssue,
    ImportJob,
    Participant,
    ParticipantIdentity,
    Registration,
    Season,
)

DIVISION_LABEL_PATTERN = re.compile(r"^U(\d+)\s+(Boys|Girls)")

EXPECTED_HEADERS = {
    "Registration ID",
    "Status",
    "Date",
    "Participant",
    "Participant Group",
    "Order Number",
    "Order Balance",
    "Payment Status",
    "Roster Status",
    "Waitlist Status",
}


@dataclass
class ImportReport:
    success: bool
    season: str
    season_created: bool = False  # True if this import created the season, False if it updated it
    rows_received: int = 0
    added: int = 0
    updated: int = 0
    skipped: int = 0
    rejected: int = 0
    birthdates_added: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    fatal_reason: str | None = None


def clean_name(raw: str) -> str:
    """Trim and collapse whitespace, then title-case.

    This is a simple heuristic and will mis-capitalize names like "McDonald" or
    "O'Brien". That's a known limitation, not a guess at anything that affects enrollment
    counts. Revisit if real data shows this matters.
    """
    collapsed = re.sub(r"\s+", " ", raw.strip())
    return collapsed.title()


def normalize_division_label(raw: str) -> str:
    """Reduce a raw Participant Group value to just its age group and gender.

    TeamSnap's real export has been seen to add team names and tier suffixes to
    this field, e.g. "U17 Girls Black (Cammidge) - Local" or "U16 Boys -
    International". None of that (team, color, coach name, Local/Provincial/
    International/Travel) affects which division someone is in. Only the age
    group and gender do. If the text doesn't start with a recognizable "U<n>
    Boys"/"U<n> Girls" pattern, it's returned as-is, so an unexpected label
    still gets flagged as unmapped rather than silently matched to the wrong
    thing.
    """
    stripped = raw.strip()
    match = DIVISION_LABEL_PATTERN.match(stripped)
    if match:
        number, gender = match.groups()
        return f"U{number} {gender}"
    return stripped


def parse_date(raw: str) -> date | None:
    try:
        return datetime.strptime(raw.strip(), "%m/%d/%Y").date()
    except (ValueError, AttributeError):
        return None


SEASON_TYPES = ("Spring", "Fall")
# Sanity bounds that catch a mistyped year (e.g. 20026) before it creates a season.
MIN_YEAR, MAX_YEAR = 2000, 2100


def season_name(season_type: str, year: int) -> str:
    """The one way a season is named: chosen as Spring/Fall + year, never typed, so
    "spring 2026" or "Spring2026" can't create a separate duplicate season."""
    return f"{season_type} {year}"


def get_or_create_season(db: Session, name: str, year: int, season_type: str) -> Season:
    season = db.query(Season).filter_by(name=name).one_or_none()
    if season is None:
        season = Season(name=name, year=year, type=season_type)
        db.add(season)
        db.flush()
    return season


def run_import(db: Session, file_path: str, *, season_type: str, season_year: int) -> ImportReport:
    """Parse and stage one CSV's rows into `db`. Does not commit or roll back."""
    name = season_name(season_type, season_year)
    report = ImportReport(success=False, season=name)

    with open(file_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        actual_headers = set(reader.fieldnames) if reader.fieldnames else set()
        missing = EXPECTED_HEADERS - actual_headers
        if missing:
            report.fatal_reason = "CSV is missing required columns: " + ", ".join(sorted(missing))
            return report
        # Extra columns (e.g. Birthdate, Guardian Email, Registrant, Registrant
        # Email: seen in a real export but not in the spec's documented
        # TeamSnap columns) are allowed and simply never read below. Nothing
        # outside EXPECTED_HEADERS is ever stored.
        rows = list(reader)

    report.rows_received = len(rows)

    report.season_created = db.query(Season).filter_by(name=name).one_or_none() is None
    season = get_or_create_season(db, name, season_year, season_type)

    existing_identities = (
        db.query(ParticipantIdentity)
        .join(Registration, Registration.participant_id == ParticipantIdentity.participant_id)
        .filter(Registration.season_id == season.id)
        .all()
    )
    pre_existing_ids = {i.participant_id for i in existing_identities}
    name_to_participants: dict[str, list[int]] = {}
    for i in existing_identities:
        name_to_participants.setdefault(i.full_name_clean.lower(), []).append(i.participant_id)
    identities = {i.participant_id: i for i in existing_identities}
    registration_ids_in_file: dict[int, set[str]] = {}

    for i, row in enumerate(rows, start=1):
        reg_id = (row.get("Registration ID") or "").strip()
        raw_name = row.get("Participant") or ""
        name = clean_name(raw_name)
        reg_date = parse_date(row.get("Date", ""))
        status = (row.get("Status") or "").strip()

        if not reg_id or not name:
            report.rejected += 1
            report.errors.append(f"row {i}: missing Registration ID or Participant name")
            continue
        if reg_date is None:
            report.rejected += 1
            report.errors.append(f"row {i}: unparseable Date")
            continue

        raw_group = (row.get("Participant Group") or "").strip()
        source_label = normalize_division_label(raw_group)
        mapping = db.query(DivisionMapping).filter_by(source_label=source_label).one_or_none()
        division_id = mapping.division_id if mapping else None
        if mapping is None:
            report.warnings.append(f"row {i}: unmapped Participant Group '{raw_group}'")

        name_key = name.lower()
        birthdate = parse_date(row.get("Birthdate") or "")

        # Look for a candidate under this name that this row's birthdate doesn't rule
        # out. A conflict against a pre-existing (earlier import) identity still counts
        # as the same person, history wins. A conflict against someone new-this-file is
        # a different person sharing a name, not a match.
        compatible_id = None
        conflicting_pre_existing_id = None
        conflict_within_file = False
        for candidate_id in name_to_participants.get(name_key, []):
            candidate = identities[candidate_id]
            if candidate.birthdate is not None and birthdate is not None and candidate.birthdate != birthdate:
                if candidate_id in pre_existing_ids:
                    conflicting_pre_existing_id = conflicting_pre_existing_id or candidate_id
                else:
                    conflict_within_file = True
                continue
            compatible_id = candidate_id
            break

        if compatible_id is not None:
            participant_id = compatible_id
            identity = identities[participant_id]
            if identity.birthdate is None and birthdate is not None:
                identity.birthdate = birthdate
                report.birthdates_added += 1
        elif conflicting_pre_existing_id is not None:
            participant_id = conflicting_pre_existing_id
            identity = identities[participant_id]
            report.warnings.append(
                f"row {i}: birthdate differs from the one already on file "
                f"(registration {reg_id}); kept the existing one"
            )
        else:
            if conflict_within_file:
                report.warnings.append(
                    f"row {i}: another registration under this name in this file has a "
                    f"different birthdate (registration {reg_id}); counted as a different "
                    f"person, not a duplicate"
                )
            participant = Participant()
            db.add(participant)
            db.flush()
            identity = ParticipantIdentity(
                participant_id=participant.id,
                full_name_raw=raw_name,
                full_name_clean=name,
                birthdate=birthdate,
            )
            db.add(identity)
            name_to_participants.setdefault(name_key, []).append(participant.id)
            identities[participant.id] = identity
            participant_id = participant.id

        seen_ids = registration_ids_in_file.setdefault(participant_id, set())
        if seen_ids - {reg_id}:
            report.warnings.append(f"row {i}: duplicate participant in season (registration {reg_id})")
        seen_ids.add(reg_id)

        new_values = {
            "division_id": division_id,
            "participant_id": participant_id,
            "registration_date": reg_date,
            "status": status,
            "order_number": (row.get("Order Number") or "").strip() or None,
            "order_balance": (row.get("Order Balance") or "").strip() or None,
            "payment_status": (row.get("Payment Status") or "").strip() or None,
            "roster_status": (row.get("Roster Status") or "").strip() or None,
        }

        existing_reg = (
            db.query(Registration)
            .filter_by(season_id=season.id, source_registration_id=reg_id)
            .one_or_none()
        )
        if existing_reg is None:
            db.add(Registration(season_id=season.id, source_registration_id=reg_id, **new_values))
            report.added += 1
        else:
            changed = any(getattr(existing_reg, key) != value for key, value in new_values.items())
            if changed:
                for key, value in new_values.items():
                    setattr(existing_reg, key, value)
                report.updated += 1
            else:
                report.skipped += 1

    report.success = True
    return report


def import_file(db: Session, file_path: str, *, season_type: str, season_year: int) -> ImportReport:
    """Run one import as a single all-or-nothing unit and record its history."""
    name = season_name(season_type, season_year)
    try:
        report = run_import(db, file_path, season_type=season_type, season_year=season_year)
    except Exception as exc:  # noqa: BLE001 - surfaced in the report, not swallowed
        db.rollback()
        return ImportReport(success=False, season=name, fatal_reason=f"unexpected error: {exc}")

    if not report.success:
        db.rollback()
        return report

    season = db.query(Season).filter_by(name=name).one()
    job = ImportJob(
        season_id=season.id,
        status="succeeded",
        rows_received=report.rows_received,
        rows_added=report.added,
        rows_updated=report.updated,
        rows_skipped=report.skipped,
        rows_rejected=report.rejected,
        finished_at=datetime.now(UTC),
    )
    db.add(job)
    db.flush()
    for message in report.warnings:
        db.add(ImportIssue(import_job_id=job.id, level="warning", reason=message))
    for message in report.errors:
        db.add(ImportIssue(import_job_id=job.id, level="error", reason=message))
    db.commit()
    return report
