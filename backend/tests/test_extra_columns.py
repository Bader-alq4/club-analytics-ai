from datetime import date

from app.importer import import_file, run_import
from app.models import ParticipantIdentity, Registration


def test_extra_real_world_columns_are_tolerated_and_not_stored(db_session, extra_columns_csv_path):
    report = import_file(
        db_session,
        extra_columns_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    assert report.success
    assert report.added == 2
    assert report.rejected == 0

    reg = db_session.query(Registration).filter_by(source_registration_id="R-3001").one()
    # Registration only has the columns the spec documents. Guardian Email,
    # Registrant, and Registrant Email have nowhere to land even if someone
    # tried to read them.
    assert not hasattr(reg, "birthdate")
    assert not hasattr(reg, "guardian_email")

    # Birthdate is the one extra column that *is* read and stored, but only on
    # ParticipantIdentity (the restricted names table), for Phase 3 matching.
    identity = db_session.query(ParticipantIdentity).filter_by(full_name_clean="Casey Nguyen").one()
    assert identity.birthdate == date(2010, 1, 1)


def test_missing_required_column_still_rejects_with_a_specific_reason(db_session, tmp_path):
    csv_path = tmp_path / "missing_status.csv"
    csv_path.write_text(
        "Registration ID,Date,Participant,Participant Group,Order Number,"
        "Order Balance,Payment Status,Roster Status,Waitlist Status\n"
        "R-1,01/01/2025,Jordan Smith,U15 Boys,O-1,0.00,Paid,Active,No\n"
    )

    report = run_import(
        db_session,
        str(csv_path),
        season_year=2025,
        season_type="Spring",
    )

    assert not report.success
    assert report.fatal_reason == "CSV is missing required columns: Status"
