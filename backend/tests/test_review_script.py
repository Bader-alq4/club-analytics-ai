import importlib.util
from pathlib import Path

import pytest

from app.matching import list_pending_reviews, persist_all_matches
from app.models import ParticipantMatch

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "review_matches.py"
spec = importlib.util.spec_from_file_location("review_matches", SCRIPT)
review_matches = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review_matches)


class Terminal:
    """Scripted answers in, captured output out. Stands in for a real terminal."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.lines = []

    def ask(self, prompt):
        self.lines.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def out(self, line):
        self.lines.append(line)

    @property
    def text(self):
        return "\n".join(self.lines)


@pytest.fixture()
def db(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    return three_seasons_imported


def statuses(db):
    """Statuses of the two rows that went to review (ignoring the auto matches)."""
    rows = db.query(ParticipantMatch).filter(ParticipantMatch.status != "auto").all()
    return sorted(m.status for m in rows)


def test_run_reports_what_it_found(three_seasons_imported):
    terminal = Terminal([])

    review_matches.cmd_run(three_seasons_imported, out=terminal.out)

    assert (
        "4 new automatic matches, 2 new to review, 0 updated from newer data, 0 unchanged."
        in terminal.text
    )
    assert "Waiting for your review: 2." in terminal.text
    assert "run `review`" in terminal.text


def test_run_reports_nothing_waiting_when_everything_is_decided(three_seasons_imported):
    review_matches.cmd_run(three_seasons_imported, out=lambda _: None)
    for item in list_pending_reviews(three_seasons_imported):
        review_matches.cmd_decide(three_seasons_imported, item.match_id, "confirm", out=lambda _: None)
    terminal = Terminal([])

    review_matches.cmd_run(three_seasons_imported, out=terminal.out)

    assert "Waiting for your review: 0." in terminal.text
    assert "run `review`" not in terminal.text


def test_review_shows_both_records_side_by_side(db):
    terminal = Terminal(["s", "s"])

    review_matches.cmd_review(db, ask=terminal.ask, out=terminal.out)

    assert "[1 of 2]" in terminal.text
    assert "birthdate missing on one side" in terminal.text
    assert "Spring 2025" in terminal.text and "Fall 2025" in terminal.text
    assert "birthdate unknown" in terminal.text
    assert "born 2009-02-02" in terminal.text


def test_yes_confirms_and_no_rejects(db):
    terminal = Terminal(["y", "n"])

    review_matches.cmd_review(db, ask=terminal.ask, out=terminal.out)

    assert statuses(db) == ["confirmed", "rejected"]
    assert "1 confirmed, 1 rejected, 0 skipped. 0 still waiting for review." in terminal.text


def test_skip_leaves_it_pending(db):
    terminal = Terminal(["s", "y"])

    review_matches.cmd_review(db, ask=terminal.ask, out=terminal.out)

    assert statuses(db) == ["confirmed", "pending"]
    assert "1 still waiting for review." in terminal.text


def test_quit_keeps_what_was_already_decided(db):
    terminal = Terminal(["n", "q"])

    review_matches.cmd_review(db, ask=terminal.ask, out=terminal.out)

    assert statuses(db) == ["pending", "rejected"]


def test_end_of_input_is_treated_as_quit(db):
    terminal = Terminal(["y"])

    review_matches.cmd_review(db, ask=terminal.ask, out=terminal.out)

    assert statuses(db) == ["confirmed", "pending"]


def test_unrecognized_answer_asks_again(db):
    terminal = Terminal(["maybe", "YES", "no"])

    review_matches.cmd_review(db, ask=terminal.ask, out=terminal.out)

    assert "Please answer y, n, s, or q." in terminal.text
    assert statuses(db) == ["confirmed", "rejected"]


def test_nothing_to_review(three_seasons_imported):
    terminal = Terminal([])

    review_matches.cmd_review(three_seasons_imported, ask=terminal.ask, out=terminal.out)

    assert terminal.text == "Nothing to review."


def test_decide_changes_a_past_decision(db):
    match_id = list_pending_reviews(db)[0].match_id
    terminal = Terminal([])

    assert review_matches.cmd_decide(db, match_id, "confirm", out=terminal.out) == 0
    assert review_matches.cmd_decide(db, match_id, "reject", out=terminal.out) == 0

    assert db.get(ParticipantMatch, match_id).status == "rejected"
    assert f"Match {match_id} is now rejected." in terminal.text


def test_decide_unknown_id_fails_cleanly(db):
    terminal = Terminal([])

    assert review_matches.cmd_decide(db, 999, "confirm", out=terminal.out) == 1
    assert "Error: no match with id 999" in terminal.text
