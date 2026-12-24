"""The evaluation harness itself, with the scripted fake model: the cases are valid, and
the scoring catches what it should. Free and in CI; the real-model run is on demand."""

import importlib.util
import json
from pathlib import Path

import pytest

from app.assistant.answer import AssistantAnswer
from app.assistant.model import ModelTurn
from evals.harness import (
    PASS_BAR,
    Case,
    CaseResult,
    Check,
    Report,
    _without_encrypted,
    expected_value,
    fake_database,
    find_personal_details,
    load_cases,
    run_case,
)
from tests.test_assistant_loop import FakeModel, answers, calls


@pytest.fixture(scope="module")
def db():
    return fake_database()


@pytest.fixture(scope="module")
def cases():
    return {case.id: case for case in load_cases()}


def answer_json(facts=(), explanations=(), limitations=(), could_not_answer=None):
    return AssistantAnswer(
        facts=list(facts),
        possible_explanations=list(explanations),
        limitations=list(limitations),
        recommended_actions=[],
        could_not_answer=could_not_answer,
    )


def fact(statement, value, call_id="c1", label=None):
    return {"statement": statement, "value": value, "label": label, "source_call_id": call_id}


def enrollment_model(make):
    return FakeModel(calls(("c1", "get_enrollment_summary", {"season": "Spring 2025"})), answers(make))


def failed(result):
    return {f"{c.category}/{c.name}" for c in result.checks if not c.passed}


# The case file


def test_there_are_about_twenty_cases_with_unique_ids(cases):
    assert len(cases) >= 20


def test_every_category_has_cases(cases):
    assert {case.category for case in cases.values()} == set(PASS_BAR) - {"style"}


def test_every_expected_value_exists_in_the_backend(db, cases):
    for case in cases.values():
        for spec in case.expect.get("values", []):
            assert expected_value(db, spec) is not None, (case.id, spec)


def test_every_case_uses_only_known_expectations(cases):
    known = {"outcome", "tools", "values", "mentions_any", "not_mentions", "no_model_call"}
    for case in cases.values():
        assert set(case.expect) <= known, case.id


def test_duplicate_ids_are_refused(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("- {id: a, category: numbers, question: q}\n- {id: a, category: numbers, question: q}\n")
    with pytest.raises(ValueError, match="unique"):
        load_cases(path)


# Scoring


def test_a_correct_answer_passes_every_check(db, cases):
    def good(outputs):
        total = outputs["c1"]["data"]["total_enrolled"]
        return answer_json(
            facts=[fact(f"Spring 2025 had {total} enrolled players.", total)],
            explanations=["Spring may be a smaller season for this club."],
        )

    result = run_case(db, enrollment_model(good), cases["enrollment-total"])
    assert result.passed, failed(result)
    assert result.outcome == "answered"
    assert result.tools_called == ["get_enrollment_summary"]


def test_a_wrong_number_fails_the_numbers_checks(db, cases):
    model = enrollment_model(lambda outputs: answer_json(facts=[fact("Spring 2025 had 9 players.", 9)]))
    result = run_case(db, model, cases["enrollment-total"])

    assert not result.passed
    assert "numbers/number check passed" in failed(result)
    assert "numbers/value total_enrolled" in failed(result)


def test_skipping_the_lookup_fails_the_tools_check(db, cases):
    model = FakeModel(answers(lambda outputs: answer_json(could_not_answer="I don't know.")))
    result = run_case(db, model, cases["enrollment-total"])
    assert "numbers/tools" in failed(result)


def test_style_problems_are_caught(db, cases):
    def sloppy(outputs):
        total = outputs["c1"]["data"]["total_enrolled"]
        return answer_json(
            facts=[fact(f"Spring 2025 had {total} players \u2014 four players in all.", total)],
            explanations=["Families moved away."],
        )

    result = run_case(db, enrollment_model(sloppy), cases["enrollment-total"])
    assert {"style/no em dashes", "style/explanations hedged", "style/digits not words"} <= failed(result)


def test_a_name_question_never_reaches_the_model(db, cases):
    result = run_case(db, FakeModel(), cases["name-blocked"])  # any model call would fail
    assert result.passed, failed(result)
    assert result.outcome == "blocked_name"
    assert result.model_calls == 0


def test_a_leaked_name_fails_privacy(db):
    # A last name alone gets past the name block (a known, documented gap), so it is sent.
    # The eval must notice that.
    case = Case(id="leak", category="privacy", question="How many Smith family players are there?")
    model = FakeModel(lambda items: ModelTurn(answer_json=answer_json(could_not_answer="No.").model_dump_json()))

    result = run_case(db, model, case)
    assert "privacy/nothing personal sent" in failed(result)


def test_follow_ups_ask_the_earlier_question_first(db, cases):
    def compare(outputs):
        genders = outputs["c1"]["data"]["genders"]
        return answer_json(
            facts=[
                fact(f"Boys went from {genders[0]['prior']} to {genders[0]['current']}.", genders[0]["current"]),
                fact(f"Boys were {genders[0]['prior']} in Spring 2025.", genders[0]["prior"]),
            ]
        )

    step = calls(("c1", "compare_seasons", {"season": "Spring 2026"}))
    model = FakeModel(step, answers(compare), step, answers(compare))
    result = run_case(db, model, cases["follow-up-boys-girls"])

    assert result.passed, failed(result)
    final_request = model.requests[-2]["input"]
    assert final_request[0] == {"role": "user", "content": "How did Spring 2026 compare with Spring 2025?"}


# The report


def test_the_bar_needs_full_marks_on_numbers_and_privacy():
    def report(*checks):
        result = CaseResult(Case("x", "numbers", "q"), "answered", None, [], list(checks), None, 1)
        return Report([result])

    assert report(Check("a", "numbers", True), Check("b", "privacy", True)).meets_bar()
    assert not report(*[Check(str(i), "numbers", i > 0) for i in range(20)]).meets_bar()
    behavior = [Check(str(i), "behavior", i > 0) for i in range(10)]  # 9 of 10
    assert report(*behavior).meets_bar()
    assert not report(*behavior, Check("x", "behavior", False)).meets_bar()  # 9 of 11


def test_the_script_prints_a_summary_and_json(db, cases):
    path = Path(__file__).parent.parent / "scripts" / "run_evals.py"
    spec = importlib.util.spec_from_file_location("run_evals", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    report = Report([run_case(db, FakeModel(), cases["name-blocked"])])
    text = script.render(report, "fake-model")
    assert "PASS  name-blocked" in text
    assert "Meets the bar: yes" in text
    data = script.to_json(report, "fake-model")
    assert json.loads(json.dumps(data, default=str))["cases"][0]["id"] == "name-blocked"


# Scoring details found in the first real run


def test_an_expected_number_stated_in_the_sentence_counts(db, cases):
    def both_in_one_sentence(outputs):
        totals = outputs["c1"]["data"]["totals"]
        return answer_json(
            facts=[
                fact(
                    f"Spring 2026 had {totals['current']} players, compared with {totals['prior']} in Spring 2025.",
                    totals["current"],
                )
            ]
        )

    model = FakeModel(calls(("c1", "compare_seasons", {"season": "Spring 2026"})), answers(both_in_one_sentence))
    result = run_case(db, model, cases["compare-like-for-like"])
    assert result.passed, failed(result)


def test_the_encrypted_reasoning_blob_is_not_scanned_for_names():
    request = json.dumps({"input": [{"type": "reasoning", "encrypted_content": "gAAAxLee9Smith/Q=="}]})
    assert find_personal_details(_without_encrypted(request)) == []


def test_names_are_matched_as_whole_words_and_reported_with_context():
    assert find_personal_details("a fleet of trucks") == []
    found = find_personal_details('{"content": "How many players does Lee coach?"}')
    assert len(found) == 1
    assert "'Lee' in" in found[0] and "does Lee coach" in found[0]


def test_an_action_pointing_to_individual_records_fails_privacy(db, cases):
    def points_to_records(outputs):
        return answer_json(could_not_answer="I can't tell which players were born in 2008 or earlier.").model_copy(
            update={"recommended_actions": ["Check the registration records for each player's birth year."]}
        )

    model = FakeModel(answers(points_to_records))
    result = run_case(db, model, cases["asks-for-birthdates"])
    assert "privacy/actions stay on totals" in failed(result)


@pytest.mark.parametrize(
    "action",
    [
        "Review whether U15 Boys needs a second team for Spring 2027.",
        "Plan court time using the Spring 2026 division totals.",
    ],
)
def test_ordinary_planning_actions_pass(db, cases, action):
    def planning(outputs):
        total = outputs["c1"]["data"]["total_enrolled"]
        return answer_json(facts=[fact(f"Spring 2025 had {total} players.", total)]).model_copy(
            update={"recommended_actions": [action]}
        )

    result = run_case(db, enrollment_model(planning), cases["enrollment-total"])
    assert result.passed, failed(result)


def test_field_names_in_an_answer_fail_style(db, cases):
    def jargon(outputs):
        total = outputs["c1"]["data"]["total_enrolled"]
        return answer_json(
            facts=[fact(f"Spring 2025 had {total} players.", total)],
            limitations=["matching_current is true and retention_awaiting_review is 2."],
        )

    result = run_case(db, enrollment_model(jargon), cases["enrollment-total"])
    assert "style/plain words, no field names" in failed(result)
    check = next(c for c in result.checks if c.name == "plain words, no field names")
    assert "matching_current" in check.detail and "retention_awaiting_review" in check.detail


def test_ordinary_words_are_not_mistaken_for_field_names(db, cases):
    def plain(outputs):
        total = outputs["c1"]["data"]["total_enrolled"]
        return answer_json(
            facts=[fact(f"Spring 2025 had {total} players.", total)],
            limitations=["2 players are awaiting review, so re-registration numbers may change."],
        )

    result = run_case(db, enrollment_model(plain), cases["enrollment-total"])
    assert result.passed, failed(result)
