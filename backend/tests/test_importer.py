
from app.importer import import_file
from app.models import ImportIssue, ImportJob, ParticipantIdentity, Registration


def run(db_session, sample_csv_path):
    return import_file(
        db_session,
        sample_csv_path,
        season_year=2025,
        season_type="Spring",
    )


def test_first_import_counts(db_session, sample_csv_path):
    report = run(db_session, sample_csv_path)

    assert report.success
    assert report.rows_received == 9
    assert report.rejected == 2  # bad date (R-1007), missing name (R-1009)
    assert report.added == 7
    assert report.updated == 0
    assert report.skipped == 0


def test_reimport_is_idempotent(db_session, sample_csv_path):
    run(db_session, sample_csv_path)
    before = db_session.query(Registration).count()

    report = run(db_session, sample_csv_path)

    assert report.added == 0
    assert report.updated == 0
    assert report.skipped == 7
    assert db_session.query(Registration).count() == before


def test_bad_header_rejects_whole_file_and_changes_nothing(db_session, bad_header_csv_path):
    report = import_file(
        db_session,
        bad_header_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    assert not report.success
    assert report.fatal_reason is not None
    assert db_session.query(Registration).count() == 0
    assert db_session.query(ImportJob).count() == 0


def test_name_cleanup(db_session, sample_csv_path):
    run(db_session, sample_csv_path)

    cleaned = [i.full_name_clean for i in db_session.query(ParticipantIdentity).all()]
    assert "Alex Lee" in cleaned
    assert "  alex   lee " not in cleaned


def test_duplicate_person_in_season_is_flagged_not_duplicated(db_session, sample_csv_path):
    report = run(db_session, sample_csv_path)

    assert any("duplicate participant" in w for w in report.warnings)
    # Two registration rows, same participant, same season (Jordan Smith, R-1001 & R-1008).
    smith_identities = (
        db_session.query(ParticipantIdentity).filter_by(full_name_clean="Jordan Smith").all()
    )
    assert len(smith_identities) == 1


def test_unmapped_division_is_flagged_not_guessed(db_session, sample_csv_path):
    report = run(db_session, sample_csv_path)

    assert any("unmapped Participant Group 'U9 Boys'" in w for w in report.warnings)
    morgan_reg = (
        db_session.query(Registration)
        .join(ParticipantIdentity, ParticipantIdentity.participant_id == Registration.participant_id)
        .filter(ParticipantIdentity.full_name_clean == "Morgan White")
        .one()
    )
    assert morgan_reg.division_id is None


def test_payment_fields_are_stored_but_not_interpreted(db_session, sample_csv_path):
    run(db_session, sample_csv_path)

    reg = db_session.query(Registration).filter_by(source_registration_id="R-1002").one()
    assert reg.payment_status == "Partial"
    assert reg.order_balance == "25.00"


def test_import_report_has_no_participant_names(db_session, sample_csv_path):
    report = run(db_session, sample_csv_path)

    full_text = " ".join(report.warnings + report.errors)
    for name in ["Jordan Smith", "Alex Lee", "Taylor Brown", "Jamie Wilson", "Morgan White"]:
        assert name not in full_text


def test_import_job_and_issues_are_recorded(db_session, sample_csv_path):
    run(db_session, sample_csv_path)

    job = db_session.query(ImportJob).one()
    assert job.status == "succeeded"
    assert job.rows_received == 9

    issue_levels = {issue.level for issue in db_session.query(ImportIssue).filter_by(import_job_id=job.id)}
    assert "warning" in issue_levels
