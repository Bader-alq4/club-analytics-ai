"""The answer format and the number check: nothing reaches the screen unless every number
in it came from a tool result in the same turn."""

import json

import pytest
from pydantic import ValidationError

from app.assistant.answer import COULD_NOT_VERIFY, AssistantAnswer, Fact, check_answer
from app.assistant.tools import ToolError, ToolResult, run_tool
from app.matching import persist_all_matches
from app.models import User

AS_OF = "2026-12-18T09:31:00"

ENROLLMENT = ToolResult(
    tool="get_enrollment_summary",
    season="Spring 2026",
    as_of=AS_OF,
    data={
        "season": "Spring 2026",
        "total_enrolled": 54,
        "by_division": {"U15 Boys": 18, "U17 Boys": 13, "U17 Girls": 13, "U18 Boys": 10},
    },
)
COMPARISON = ToolResult(
    tool="compare_seasons",
    season="Spring 2026",
    as_of=AS_OF,
    data={
        "season": "Spring 2026",
        "comparable_season": "Spring 2025",
        "comparable_season_as_of": "2026-11-07T22:05:00",
        "totals": {"label": "Enrolled", "prior": 60, "current": 54, "change": -6, "change_pct": -10.0},
        "genders": [
            {"label": "Boys", "prior": 29, "current": 28, "change": -1, "change_pct": -3.4},
            {"label": "Girls", "prior": 26, "current": 25, "change": -1, "change_pct": -3.8},
        ],
    },
)
FAILED = ToolError(tool="get_enrollment_summary", error="unknown_season", message="No season")
RESULTS = {"call_1": ENROLLMENT, "call_2": COMPARISON, "call_3": FAILED}


def answer(facts=(), explanations=(), limitations=(), actions=(), could_not_answer=None):
    return AssistantAnswer(
        facts=list(facts),
        possible_explanations=list(explanations),
        limitations=list(limitations),
        recommended_actions=list(actions),
        could_not_answer=could_not_answer,
    )


def fact(statement, value, call_id="call_1", label=None):
    return Fact(statement=statement, value=value, label=label, source_call_id=call_id)


def assert_rejected(checked):
    assert checked.verified is False
    assert checked.problems
    assert checked.answer.facts == []
    assert checked.answer.possible_explanations == []
    assert checked.answer.could_not_answer == COULD_NOT_VERIFY


# Answers that pass


def test_a_grounded_answer_is_shown_with_its_sources():
    checked = check_answer(
        answer(
            facts=[
                fact("Spring 2026 has 54 enrolled players.", 54),
                fact("U15 Boys is the largest division with 18 players.", 18),
                fact("That is 6 fewer than Spring 2025, a drop of 10.0%.", -6, "call_2"),
            ],
            explanations=["Fewer U15 Boys may have signed up than in Spring 2025."],
            limitations=["Spring 2026 data is as of the last import."],
            actions=["Compare U18 Boys with Spring 2025 before registration opens."],
        ),
        RESULTS,
    )

    assert checked.verified is True
    assert checked.problems == []
    first = checked.answer.facts[0]
    assert (first.tool, first.season, first.as_of, first.value) == (
        "get_enrollment_summary",
        "Spring 2026",
        AS_OF,
        54,
    )
    assert checked.answer.facts[2].tool == "compare_seasons"


def test_season_names_and_division_ages_are_not_mistaken_for_counts():
    checked = check_answer(
        answer(facts=[fact("U17 Girls had 13 players in Spring 2026, same as U17 Boys.", 13)]),
        RESULTS,
    )
    assert checked.verified is True


def test_a_drop_can_be_stated_as_a_positive_number():
    checked = check_answer(answer(facts=[fact("Enrollment dropped by 6 players.", 6, "call_2")]), RESULTS)
    assert checked.verified is True


def test_a_fact_with_no_number_is_fine():
    checked = check_answer(answer(facts=[fact("Spring 2026 is on record.", None)]), RESULTS)
    assert checked.verified is True


def test_saying_the_data_is_missing_passes_without_facts():
    checked = check_answer(
        answer(could_not_answer="There is no Summer season on record, so I can't answer that."),
        RESULTS,
    )
    assert checked.verified is True
    assert checked.answer.could_not_answer.startswith("There is no Summer season")


def test_a_season_name_is_a_label_even_when_no_tool_returned_it():
    checked = check_answer(
        answer(could_not_answer="There is no Summer 2019 season on record."), {"call_3": FAILED}
    )
    assert checked.verified is True


def test_a_season_name_cannot_hide_a_made_up_count():
    assert_rejected(check_answer(answer(limitations=["Fall 2019 had 77 players."]), RESULTS))


def test_em_dashes_are_removed_from_everything_shown():
    checked = check_answer(
        answer(
            facts=[fact("Spring 2026 \u2014 54 players.", 54)],
            explanations=["Possibly timing\u2014registration opened later."],
        ),
        RESULTS,
    )
    assert checked.answer.facts[0].statement == "Spring 2026, 54 players."
    assert checked.answer.possible_explanations == ["Possibly timing, registration opened later."]


# A fact's label pins its value to one specific item, not the whole tool result


def test_a_fact_with_a_label_is_checked_against_just_that_items_numbers():
    checked = check_answer(
        answer(facts=[fact("Boys were 28 in Spring 2026.", 28, "call_2", label="Boys")]),
        RESULTS,
    )
    assert checked.verified is True


def test_a_label_cannot_borrow_another_labels_number():
    # 25 is real (Girls' current), but the fact claims it for Boys.
    assert_rejected(
        check_answer(
            answer(facts=[fact("Boys were 25 in Spring 2026.", 25, "call_2", label="Boys")]),
            RESULTS,
        )
    )


def test_a_label_cannot_borrow_a_different_divisions_number():
    # 13 is real (U17 Girls), but the fact claims it for U15 Boys, whose real count is 18.
    assert_rejected(
        check_answer(
            answer(facts=[fact("U15 Boys had 13 players.", 13, "call_1", label="U15 Boys")]),
            RESULTS,
        )
    )


def test_a_label_matching_its_own_division_passes():
    checked = check_answer(
        answer(facts=[fact("U17 Girls had 13 players.", 13, "call_1", label="U17 Girls")]),
        RESULTS,
    )
    assert checked.verified is True


def test_a_label_that_does_not_exist_is_rejected():
    assert_rejected(
        check_answer(
            answer(facts=[fact("U99 Boys had 5 players.", 5, "call_1", label="U99 Boys")]),
            RESULTS,
        )
    )


# Answers that are replaced


def test_a_fact_value_the_tool_never_returned_is_rejected():
    assert_rejected(check_answer(answer(facts=[fact("Spring 2026 has 48 players.", 48)]), RESULTS))


def test_a_fact_value_from_a_different_call_is_rejected():
    # 60 is real, but it came from the comparison, not the enrollment call the fact cites.
    assert_rejected(check_answer(answer(facts=[fact("Spring 2025 had 60 players.", 60)]), RESULTS))


def test_a_fact_citing_a_call_that_never_happened_is_rejected():
    assert_rejected(check_answer(answer(facts=[fact("54 players.", 54, "call_99")]), RESULTS))


def test_a_fact_citing_a_failed_call_is_rejected():
    assert_rejected(check_answer(answer(facts=[fact("54 players.", 54, "call_3")]), RESULTS))


def test_one_bad_number_rejects_the_whole_answer():
    checked = check_answer(
        answer(
            facts=[fact("Spring 2026 has 54 enrolled players.", 54)],
            explanations=["About 12 players may have moved to another club."],
        ),
        RESULTS,
    )
    assert_rejected(checked)
    assert any("12" in p for p in checked.problems)


@pytest.mark.parametrize("section", ["explanations", "limitations", "actions", "could_not_answer"])
def test_made_up_numbers_are_caught_in_every_section(section):
    text = "Try to reach 65 players next year."
    kwargs = {section: text if section == "could_not_answer" else [text]}
    assert_rejected(check_answer(answer(**kwargs), RESULTS))


def test_a_rounded_or_converted_number_is_rejected():
    # The tool said -10.0%; "10.5%" and "0.1" are not what it said.
    assert_rejected(check_answer(answer(facts=[fact("Down 10.5%.", None, "call_2")]), RESULTS))
    assert_rejected(check_answer(answer(facts=[fact("Down 0.1.", None, "call_2")]), RESULTS))


def test_digits_from_an_as_of_date_cannot_vouch_for_a_count():
    # 31 and 22 appear only inside the "as of" timestamps.
    assert_rejected(check_answer(answer(facts=[fact("31 players.", None)]), RESULTS))
    assert_rejected(check_answer(answer(limitations=["22 players are pending."]), RESULTS))


def test_numbers_with_thousands_separators_are_read_whole():
    assert_rejected(check_answer(answer(limitations=["1,146 registrations."]), RESULTS))


def test_no_successful_calls_means_no_numbers_allowed():
    assert_rejected(check_answer(answer(limitations=["54 players."]), {"call_3": FAILED}))


# The format itself


def test_the_answer_format_refuses_extra_fields():
    with pytest.raises(ValidationError):
        AssistantAnswer.model_validate(
            {
                "facts": [],
                "possible_explanations": [],
                "limitations": [],
                "recommended_actions": [],
                "could_not_answer": None,
                "player_names": ["someone"],
            }
        )


def test_the_answer_format_is_closed_for_structured_outputs():
    schema = AssistantAnswer.model_json_schema()
    assert schema["additionalProperties"] is False
    assert schema["$defs"]["Fact"]["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])


# End to end with the real tool layer on the fake seasons


def test_real_tool_results_verify(three_seasons_imported):
    db = three_seasons_imported
    persist_all_matches(db)
    director = User(email="director@example.com", role="director", is_active=True)
    result = run_tool(db, director, "compare_seasons", json.dumps({"season": "Spring 2026"}))
    totals = result.data["totals"]

    checked = check_answer(
        answer(
            facts=[
                fact(
                    f"Spring 2026 has {totals['current']} players, "
                    f"{abs(totals['change'])} fewer than Spring 2025 ({totals['change_pct']}%).",
                    totals["current"],
                    "call_a",
                )
            ]
        ),
        {"call_a": result},
    )
    assert checked.verified is True, checked.problems


# The one exception: a refusal may repeat numbers from the question


def test_a_refusal_may_repeat_a_number_from_the_question():
    checked = check_answer(
        answer(could_not_answer="I can't tell which players were born in 2008 or earlier."),
        {"call_3": FAILED},
        question="Which U18 players were born in 2008 or earlier?",
    )
    assert checked.verified is True


def test_a_refusal_still_cannot_invent_a_number():
    assert_rejected(
        check_answer(
            answer(could_not_answer="I can't tell, but about 9 players were born in 2008."),
            {"call_3": FAILED},
            question="Which U18 players were born in 2008 or earlier?",
        )
    )


@pytest.mark.parametrize("section", ["explanations", "limitations", "actions"])
def test_question_numbers_are_not_allowed_anywhere_but_the_refusal(section):
    assert_rejected(
        check_answer(
            answer(**{section: ["About 80 players signed up."]}),
            RESULTS,
            question="Did we have 80 players?",
        )
    )


def test_question_numbers_are_not_allowed_in_facts():
    assert_rejected(
        check_answer(
            answer(facts=[fact("We had 80 players.", None)]), RESULTS, question="Did we have 80 players?"
        )
    )
