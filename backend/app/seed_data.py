"""The club's known divisions, shared by the real seed script and the tests,
so they can never drift apart.

U11 through U18, both genders, are seeded even though not every age group has
shown up in real data yet (only U14-U18 Boys and U15/17/18 Girls have been
confirmed so far). Seeding the full range now means a new team at an age
that hasn't been used before is recognized automatically the next time a CSV
is imported, instead of needing a code change. Anything outside this range
(or that doesn't look like "U<number> Boys/Girls" at all) still gets flagged
as unmapped rather than guessed (see app/importer.py's
normalize_division_label()).
"""

from sqlalchemy.orm import Session

from app.models import Division, DivisionMapping

REAL_DIVISIONS = [f"U{age} {gender}" for age in range(11, 19) for gender in ("Boys", "Girls")]


def seed_divisions(db: Session) -> dict:
    """Insert any of REAL_DIVISIONS not already present, and a 1:1 mapping for
    each. Safe to re-run: existing divisions are left untouched."""
    created = []
    skipped = []
    for name in REAL_DIVISIONS:
        existing = db.query(Division).filter_by(name=name).one_or_none()
        if existing is not None:
            skipped.append(name)
            continue
        division = Division(name=name)
        db.add(division)
        db.flush()
        db.add(DivisionMapping(source_label=name, division_id=division.id))
        created.append(name)
    db.commit()
    return {"created": created, "skipped": skipped}
