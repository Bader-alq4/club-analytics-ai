"""Local CLI to import a TeamSnap CSV export.

Run from the `backend/` directory, e.g.:

    .venv/bin/python scripts/import_csv.py \\
        --file data/raw/spring_2025.csv \\
        --type Spring --year 2025

The season is always named from --type and --year ("Spring 2025"), so re-importing
the same type and year updates that season instead of creating a new one.

The real file never leaves this machine and is never opened by anything other than
this script's own CSV parsing. See app/importer.py for what that parsing does.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal
from app.importer import MAX_YEAR, MIN_YEAR, SEASON_TYPES, import_file
from app.matching import persist_all_matches


def year_arg(value: str) -> int:
    if not value.isdigit() or not MIN_YEAR <= int(value) <= MAX_YEAR:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a year between {MIN_YEAR} and {MAX_YEAR}")
    return int(value)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import a TeamSnap CSV export.")
    parser.add_argument("--file", required=True, help="Path to the CSV, e.g. data/raw/spring_2025.csv")
    parser.add_argument("--type", required=True, choices=SEASON_TYPES)
    parser.add_argument("--year", required=True, type=year_arg)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = import_file(db, args.file, season_type=args.type, season_year=args.year)
        matching = persist_all_matches(db) if report.success else None
    finally:
        db.close()

    action = "created new season" if report.season_created else "updated existing season"
    print(f"season: {report.season} ({action})")
    if report.fatal_reason:
        print(f"FAILED. No data was changed: {report.fatal_reason}")
        raise SystemExit(1)

    print(f"rows received: {report.rows_received}")
    print(f"added: {report.added}  updated: {report.updated}  skipped: {report.skipped}  rejected: {report.rejected}")
    if report.birthdates_added:
        print(f"birthdates filled in: {report.birthdates_added}")
    for message in report.warnings:
        print(f"warning: {message}")
    for message in report.errors:
        print(f"error: {message}")

    print(
        f"matched against other seasons: {matching.new_auto} new automatic, "
        f"{matching.new_pending} new to review, {matching.updated} updated from newer data"
    )
    if matching.new_pending or matching.updated:
        print("check what's waiting with: scripts/review_matches.py run")


if __name__ == "__main__":
    main()
