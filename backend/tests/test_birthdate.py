from datetime import date

from app.importer import import_file
from app.models import ParticipantIdentity


def test_csv_with_no_birthdate_column_still_imports_cleanly(db_session, sample_csv_path):
    """The original 10-column export has no Birthdate at all. It must stay backward
    compatible, not just tolerate blank cells in an otherwise-present column."""
    report = import_file(
        db_session,
        sample_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    assert report.success
    assert report.rejected == 2  # same known-bad rows as test_importer.py, unrelated to birthdate

    identities = db_session.query(ParticipantIdentity).all()
    assert len(identities) > 0
    assert all(identity.birthdate is None for identity in identities)


def test_blank_birthdate_cell_is_not_an_error(db_session, tmp_path):
    csv_path = tmp_path / "blank_birthdate.csv"
    csv_path.write_text(
        "Registration ID,Status,Date,Participant,Participant Group,Order Number,"
        "Order Balance,Payment Status,Roster Status,Waitlist Status,Birthdate\n"
        "R-1,Complete,01/01/2025,Jordan Smith,U15 Boys,O-1,0.00,Paid,Active,No,\n"
    )

    report = import_file(
        db_session,
        str(csv_path),
        season_year=2025,
        season_type="Spring",
    )

    assert report.success
    assert report.rejected == 0
    assert report.warnings == []

    identity = db_session.query(ParticipantIdentity).filter_by(full_name_clean="Jordan Smith").one()
    assert identity.birthdate is None


def _import(db, path):
    return import_file(db, str(path), season_type="Spring", season_year=2025)


def _with_birthdates(source, dest, birthdate="01/01/2010"):
    """Copy a fixture CSV, adding a Birthdate column to every row."""
    import csv

    with open(source, newline="") as f:
        rows = list(csv.DictReader(f))
    with open(dest, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[*rows[0].keys(), "Birthdate"])
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "Birthdate": birthdate})
    return dest


def test_reimport_fills_in_birthdates_missing_from_an_earlier_import(db_session, sample_csv_path, tmp_path):
    """A season imported before birthdate was stored gets it on re-import."""
    _import(db_session, sample_csv_path)
    assert all(i.birthdate is None for i in db_session.query(ParticipantIdentity))

    report = _import(db_session, _with_birthdates(sample_csv_path, tmp_path / "with_bd.csv"))

    people = db_session.query(ParticipantIdentity).all()
    assert all(i.birthdate == date(2010, 1, 1) for i in people)
    assert report.birthdates_added == len(people)
    assert (report.added, report.updated) == (0, 0)


def test_a_stored_birthdate_is_never_overwritten(db_session, sample_csv_path, tmp_path):
    _import(db_session, _with_birthdates(sample_csv_path, tmp_path / "first.csv", "01/01/2010"))

    report = _import(db_session, _with_birthdates(sample_csv_path, tmp_path / "second.csv", "05/05/2011"))

    assert all(i.birthdate == date(2010, 1, 1) for i in db_session.query(ParticipantIdentity))
    assert report.birthdates_added == 0
    assert any("birthdate differs from the one already on file" in w for w in report.warnings)
    assert not any("Smith" in w or "Lee" in w for w in report.warnings)  # no names in warnings


def test_two_different_people_sharing_a_name_in_one_file_are_not_merged(db_session, tmp_path):
    """Two rows in the same file, same cleaned name, different birthdates: two different
    kids who happen to share a name, not one kid registered twice."""
    csv_path = tmp_path / "shared_name.csv"
    csv_path.write_text(
        "Registration ID,Status,Date,Participant,Participant Group,Order Number,"
        "Order Balance,Payment Status,Roster Status,Waitlist Status,Birthdate\n"
        "R-1,Complete,01/01/2025,Jordan Smith,U15 Boys,O-1,0.00,Paid,Active,No,01/01/2010\n"
        "R-2,Complete,01/01/2025,Jordan Smith,U15 Boys,O-2,0.00,Paid,Active,No,06/15/2011\n"
    )

    report = _import(db_session, csv_path)

    assert report.added == 2
    identities = db_session.query(ParticipantIdentity).filter_by(full_name_clean="Jordan Smith").all()
    assert len(identities) == 2
    assert {i.birthdate for i in identities} == {date(2010, 1, 1), date(2011, 6, 15)}
    assert not any("duplicate participant" in w for w in report.warnings)
    assert any("different person, not a duplicate" in w for w in report.warnings)
    assert not any("Smith" in w for w in report.warnings)  # no names in warnings

    from app.enrollment import enrolled_registrations
    from app.models import Season

    season = db_session.query(Season).filter_by(name="Spring 2025").one()
    assert len(enrolled_registrations(db_session, season)) == 2


def test_reimporting_the_same_file_gives_the_same_warnings(db_session, sample_csv_path):
    first = _import(db_session, sample_csv_path)
    second = _import(db_session, sample_csv_path)

    assert second.warnings == first.warnings
    duplicates = [w for w in second.warnings if "duplicate participant" in w]
    assert len(duplicates) == 1  # only the person genuinely registered twice
