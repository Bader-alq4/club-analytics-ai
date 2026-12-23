"""Add (or update) an invited user. Safe to re-run.

Run from the `backend/` directory, with DATABASE_URL set:

    .venv/bin/python scripts/add_user.py --email you@example.com --role owner

There's no admin UI for this yet. With only two users (the owner and the
executive director), a script is simpler than building one.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal
from app.models import User


def add_user(email: str, role: str, is_active: bool = True) -> tuple[User, bool]:
    """Returns (user, created). Updates role/is_active if the email already exists."""
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email).one_or_none()
        created = user is None
        if user is None:
            user = User(email=email, role=role, is_active=is_active)
            db.add(user)
        else:
            user.role = role
            user.is_active = is_active
        db.commit()
        db.refresh(user)
        return user, created
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Add or update an invited user.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", required=True, choices=["owner", "director"])
    parser.add_argument("--deactivate", action="store_true", help="Mark this user inactive instead")
    args = parser.parse_args()

    user, created = add_user(args.email, args.role, is_active=not args.deactivate)
    action = "Added" if created else "Updated"
    print(f"{action}: {user.email} (role={user.role}, active={user.is_active})")


if __name__ == "__main__":
    main()
