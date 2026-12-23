"""Find and review cross-season player matches. Safe to re-run.

Run from the `backend/` directory, with DATABASE_URL set:

    .venv/bin/python scripts/review_matches.py run       # find matches across all seasons
    .venv/bin/python scripts/review_matches.py review    # walk through the ones needing a decision
    .venv/bin/python scripts/review_matches.py decide 12 reject   # change a past decision

`review` shows names and birthdates. That's the point: nobody can judge "same kid?"
without them, so it's for the owner's own terminal only. No admin UI for this yet; at
about 50 players a season, a script is the right size.
"""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.matching import (
    PersonSnapshot,
    ReviewItem,
    decide_match,
    list_pending_reviews,
    persist_all_matches,
)
from app.models import ParticipantMatch

REASON_TEXT = {
    "birthdate_missing": "birthdate missing on one side",
    "birthdate_mismatch": "birthdate differs",
    "birthdate_match": "same name and birthdate on more than one record",
}

ANSWERS = {
    "y": "confirmed", "yes": "confirmed",
    "n": "rejected", "no": "rejected",
    "s": "skip", "skip": "skip",
    "q": "quit", "quit": "quit",
}


def cmd_run(db: Session, out: Callable[[str], None] = print) -> int:
    report = persist_all_matches(db)
    out(
        f"{report.new_auto} new automatic matches, "
        f"{report.new_pending} new to review, "
        f"{report.updated} updated from newer data, "
        f"{report.already_recorded} unchanged."
    )
    waiting = db.query(ParticipantMatch).filter_by(status="pending").count()
    out(f"Waiting for your review: {waiting}.")
    if waiting:
        out("Next: run `review` to go through them.")
    return 0


def _person_line(person: PersonSnapshot, season_width: int, division_width: int) -> str:
    born = f"born {person.birthdate.isoformat()}" if person.birthdate else "birthdate unknown"
    return (
        f"  {person.season:<{season_width}}  ·  {person.division:<{division_width}}  ·  "
        f"{person.name}  ·  {born}"
    )


def format_item(item: ReviewItem, position: int, total: int) -> str:
    season_width = max(len(item.earlier.season), len(item.later.season))
    division_width = max(len(item.earlier.division), len(item.later.division))
    reason = REASON_TEXT.get(item.reason, item.reason)
    header = f"[{position} of {total}]  Match #{item.match_id}  ·  {reason}"
    return "\n".join(
        [
            header,
            _person_line(item.earlier, season_width, division_width),
            _person_line(item.later, season_width, division_width),
        ]
    )


def _ask(prompt: str, ask: Callable[[str], str], out: Callable[[str], None]) -> str:
    while True:
        try:
            answer = ask(prompt).strip().lower()
        except EOFError:
            return "quit"
        if answer in ANSWERS:
            return ANSWERS[answer]
        out("  Please answer y, n, s, or q.")


def cmd_review(
    db: Session,
    ask: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
) -> int:
    items = list_pending_reviews(db)
    if not items:
        out("Nothing to review.")
        return 0

    counts = {"confirmed": 0, "rejected": 0, "skip": 0}
    for position, item in enumerate(items, start=1):
        out("")
        out(format_item(item, position, len(items)))
        answer = _ask("Same person?  [y]es  [n]o  [s]kip  [q]uit: ", ask, out)
        if answer == "quit":
            break
        counts[answer] += 1
        if answer != "skip":
            decide_match(db, item.match_id, answer)

    remaining = db.query(ParticipantMatch).filter_by(status="pending").count()
    out("")
    out(
        f"Done. {counts['confirmed']} confirmed, {counts['rejected']} rejected, "
        f"{counts['skip']} skipped. {remaining} still waiting for review."
    )
    return 0


def cmd_decide(db: Session, match_id: int, action: str, out: Callable[[str], None] = print) -> int:
    decision = {"confirm": "confirmed", "reject": "rejected"}[action]
    try:
        match = decide_match(db, match_id, decision)
    except ValueError as exc:
        out(f"Error: {exc}")
        return 1
    out(f"Match {match.id} is now {match.status}.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Find and review cross-season player matches.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="Find matches across every imported season")
    commands.add_parser("review", help="Walk through matches that need a decision")
    decide = commands.add_parser("decide", help="Set or change the decision on one match")
    decide.add_argument("match_id", type=int)
    decide.add_argument("action", choices=["confirm", "reject"])
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.command == "run":
            code = cmd_run(db)
        elif args.command == "review":
            code = cmd_review(db)
        else:
            code = cmd_decide(db, args.match_id, args.action)
    finally:
        db.close()
    sys.exit(code)


if __name__ == "__main__":
    main()
