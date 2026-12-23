
from app.enrollment import get_enrollment_summary
from app.importer import import_file, normalize_division_label


def test_normalize_division_label_strips_suffixes_and_team_names():
    assert normalize_division_label("U16 Boys - Local") == "U16 Boys"
    assert normalize_division_label("U16 Boys - International ") == "U16 Boys"
    assert normalize_division_label("U17 Girls Black (Cammidge) - Local") == "U17 Girls"
    assert normalize_division_label("U17 Girls Red (Chan) - Provincial") == "U17 Girls"
    assert normalize_division_label("U14 Boys - Travel") == "U14 Boys"


def test_normalize_division_label_leaves_unrecognized_text_unchanged():
    assert normalize_division_label("Mini Mites Program") == "Mini Mites Program"


def test_normalize_division_label_handles_any_age_number():
    # The pattern isn't hardcoded to known ages. U11 has never shown up in a
    # real file yet, but normalization already handles it the same way.
    assert normalize_division_label("U11 Boys - Local") == "U11 Boys"
    assert normalize_division_label("U99 Girls - Travel") == "U99 Girls"


def test_import_merges_suffix_and_team_variants_into_one_division(db_session, division_label_variants_csv_path):
    report = import_file(
        db_session,
        division_label_variants_csv_path,
        season_year=2025,
        season_type="Spring",
    )

    assert report.success
    assert report.added == 6
    # Only the unrecognized "Mini Mites Program" label should be flagged.
    assert any("Mini Mites Program" in w for w in report.warnings)
    assert not any("U16 Boys" in w for w in report.warnings)
    assert not any("U17 Girls" in w for w in report.warnings)
    assert not any("U14 Boys" in w for w in report.warnings)

    summary = get_enrollment_summary(db_session, "Spring 2025")
    assert summary["by_division"]["U16 Boys"] == 2  # Local + International suffixes merged
    assert summary["by_division"]["U17 Girls"] == 2  # Black (Cammidge) + Red (Chan) merged
    assert summary["by_division"]["U14 Boys"] == 1
    assert summary["by_division"]["unmapped"] == 1  # "Mini Mites Program"
