"""One-time (but safe to re-run) setup: seed the club's known divisions into
a real database.

Run from the `backend/` directory, with DATABASE_URL set:

    .venv/bin/python scripts/seed_divisions.py

Safe to run again later if the known division list in app/seed_data.py grows.
Anything already in the database is left alone.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal
from app.seed_data import seed_divisions


def main() -> None:
    db = SessionLocal()
    try:
        result = seed_divisions(db)
    finally:
        db.close()

    print(f"created: {len(result['created'])}")
    for name in result["created"]:
        print(f"  + {name}")
    print(f"already existed, left alone: {len(result['skipped'])}")


if __name__ == "__main__":
    main()
