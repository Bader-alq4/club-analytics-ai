"""The question loop, against a scripted fake model. No API key, no cost, same result every run.

Each fake model step is a function that sees what would have been sent to OpenAI and
returns what the model "said". Everything ever sent is recorded, so the privacy tests can
search it.
"""

import csv
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.assistant.answer import COULD_NOT_VERIFY, AssistantAnswer, ShownAnswer
from app.assistant.loop import (
    MAX_HISTORY_TURNS,
    MAX_TOOL_ROUNDS,
    TOO_MANY_STEPS,
    UNAVAILABLE,
    HistoryTurn,
    ask,
)
from app.assistant.model import (
    DEFAULT_MODEL,
    ModelError,
    ModelTurn,
    OpenAIModelClient,
    ToolCall,
    Usage,
)
from app.assistant.prompt import SYSTEM_PROMPT
from app.importer import import_file
from app.matching import persist_all_matches
from app.models import User

FIXTURES_DIR = Path(__file__).parent / "fixtures"
DIRECTOR = User(email="director@example.com", role="director", is_active=True)


class FakeModel:
    model = "fake-model"

    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests: list[dict] = []

    def respond(self, *, instructions, input_items, tools, answer_format):
        self.requests.append(
            {"instructions": instructions, "input": json.loads(json.dumps(input_items)), "tools": tools}
        )
        if not self.steps:
            raise AssertionError("the fake model ran out of scripted steps")
        return self.steps.pop(0)(input_items)

    def everything_sent(self) -> str:
        return json.dumps(self.requests)


def calls(*specs, usage=None):
    """A step that asks for tools: calls(("c1", "compare_seasons", {"season": "Spring 2026"}))."""

    def step(_items):
        return ModelTurn(
            tool_calls=[ToolCall(cid, name, json.dumps(args)) for cid, name, args in specs],
            output_items=[
                {"type": "function_call", "call_id": cid, "name": name, "arguments": json.dumps(args)}
                for cid, name, args in specs
            ],
            usage=usage or Usage(100, 20, 10, 5),
        )

    return step


def answers(make_answer, usage=None):
    """A step that answers. make_answer gets the tool outputs sent so far, by call id."""

    def step(items):
        outputs = {
            item["call_id"]: json.loads(item["output"])
            for item in items
            if item.get("type") == "function_call_output"
        }
        answer = make_answer(outputs)
        text = answer if isinstance(answer, str) else answer.model_dump_json()
        return ModelTurn(answer_json=text, usage=usage or Usage(200, 50, 30, 0))

    return step


def answer(facts=(), explanations=(), limitations=(), actions=(), could_not_answer=None):
    return AssistantAnswer(
        facts=list(facts),
        possible_explanations=list(explanations),
        limitations=list(limitations),
        recommended_actions=list(actions),
        could_not_answer=could_not_answer,
    )


def fact(statement, value, call_id, label=None):
    return {"statement": statement, "value": value, "label": label, "source_call_id": call_id}


@pytest.fixture()
def db(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    return three_seasons_imported


def run(db, model, question="How did Spring 2026 compare with Spring 2025?", history=()):
    return ask(db, DIRECTOR, question, list(history), model)


# The normal path


def test_a_question_is_answered_from_a_tool_call(db):
    def grounded(outputs):
        totals = outputs["c1"]["data"]["totals"]
        return answer(
            facts=[fact(f"Spring 2026 has {totals['current']} players.", totals["current"], "c1")],
            explanations=["Fewer U15 Boys may have signed up in Spring 2026."],
            limitations=["Spring 2026 may still change if more registrations come in."],
        )

    model = FakeModel(calls(("c1", "compare_seasons", {"season": "Spring 2026"})), answers(grounded))
    result = run(db, model)

    assert result.outcome == "answered"
    assert result.checked.verified is True
    shown = result.checked.answer.facts[0]
    assert (shown.tool, shown.season) == ("compare_seasons", "Spring 2026")
    assert shown.as_of is not None
    assert result.tools_called == ["compare_seasons"]
    assert result.rounds == 2
    assert result.model == "fake-model"
    assert result.usage == Usage(300, 70, 40, 5)
    assert result.latency_ms >= 0


def test_tool_results_go_back_to_the_model_with_their_call_id(db):
    model = FakeModel(
        calls(("c1", "get_enrollment_summary", {"season": "Spring 2025"})),
        answers(lambda outputs: answer(could_not_answer="Nothing to add.")),
    )
    run(db, model)

    second = model.requests[1]["input"]
    assert second[0] == {"role": "user", "content": "How did Spring 2026 compare with Spring 2025?"}
    assert second[1]["type"] == "function_call"
    output = json.loads(second[2]["output"])
    assert second[2]["call_id"] == output["call_id"] == "c1"
    assert output["tool"] == "get_enrollment_summary"
    assert output["season"] == "Spring 2025"
    assert output["as_of"]


def test_several_tools_in_one_round_all_run(db):
    model = FakeModel(
        calls(
            ("c1", "get_enrollment_summary", {"season": "Spring 2026"}),
            ("c2", "get_returning_summary", {"season": "Spring 2026"}),
        ),
        answers(lambda outputs: answer(could_not_answer="Done.")),
    )
    result = run(db, model)

    assert result.tools_called == ["get_enrollment_summary", "get_returning_summary"]
    outputs = [i for i in model.requests[1]["input"] if i.get("type") == "function_call_output"]
    assert [o["call_id"] for o in outputs] == ["c1", "c2"]


def test_every_request_carries_the_instructions_and_the_four_tools(db):
    model = FakeModel(answers(lambda outputs: answer(could_not_answer="No.")))
    run(db, model)

    request = model.requests[0]
    assert request["instructions"] == SYSTEM_PROMPT
    assert {t["name"] for t in request["tools"]} == {
        "list_seasons",
        "get_enrollment_summary",
        "compare_seasons",
        "get_returning_summary",
    }


# Missing data and refusals


def test_an_unknown_season_comes_back_as_an_error_and_the_model_can_say_so(db):
    model = FakeModel(
        calls(("c1", "get_enrollment_summary", {"season": "Summer 2025"})),
        answers(lambda outputs: answer(could_not_answer="There is no Summer 2025 season on record.")),
    )
    result = run(db, model)

    error = json.loads(model.requests[1]["input"][-1]["output"])
    assert error["error"] == "unknown_season"
    assert result.outcome == "could_not_answer"
    assert result.checked.verified is True
    assert result.checked.answer.could_not_answer == "There is no Summer 2025 season on record."


def test_an_unknown_tool_is_refused_and_nothing_runs(db):
    model = FakeModel(
        calls(("c1", "get_player_lists", {"season": "Spring 2026"})),
        answers(lambda outputs: answer(could_not_answer="I can only work with totals.")),
    )
    result = run(db, model)

    sent = json.loads(model.requests[1]["input"][-1]["output"])
    assert sent == {
        "call_id": "c1",
        "tool": "get_player_lists",
        "error": "unknown_tool",
        "message": "There is no tool named get_player_lists.",
    }
    assert result.outcome == "could_not_answer"


def test_a_fact_citing_a_failed_call_is_not_shown(db):
    model = FakeModel(
        calls(("c1", "get_enrollment_summary", {"season": "Summer 2025"})),
        answers(lambda outputs: answer(facts=[fact("Summer 2025 had 12 players.", 12, "c1")])),
    )
    result = run(db, model)

    assert result.outcome == "failed_verification"
    assert result.checked.answer.could_not_answer == COULD_NOT_VERIFY


def test_a_made_up_number_is_never_shown(db):
    model = FakeModel(
        calls(("c1", "compare_seasons", {"season": "Spring 2026"})),
        answers(lambda outputs: answer(facts=[fact("Spring 2026 has 57 players.", 57, "c1")])),
    )
    result = run(db, model)

    assert result.outcome == "failed_verification"
    assert result.checked.answer.facts == []
    assert "57" not in result.checked.answer.model_dump_json()


def test_numbers_from_an_earlier_turn_cannot_be_cited_without_a_new_lookup(db):
    earlier = HistoryTurn(
        question="How many players in Spring 2026?",
        answer=ShownAnswer(
            facts=[],
            possible_explanations=[],
            limitations=[],
            recommended_actions=[],
            could_not_answer=None,
        ),
    )
    model = FakeModel(answers(lambda outputs: answer(limitations=["As I said, 3 players."])))
    result = run(db, model, question="And how many was that again?", history=[earlier])

    assert result.outcome == "failed_verification"


def test_the_model_refusing_is_reported_plainly(db):
    model = FakeModel(lambda items: ModelTurn(refusal="I can't help with that."))
    result = run(db, model)

    assert result.outcome == "refused"
    assert result.checked.verified is False
    assert "enrollment and returning players" in result.checked.answer.could_not_answer


# Things going wrong


def test_too_many_rounds_stops_with_a_message(db):
    rounds = [calls((f"c{i}", "list_seasons", {})) for i in range(MAX_TOOL_ROUNDS + 1)]
    result = run(db, FakeModel(*rounds))

    assert result.outcome == "too_many_steps"
    assert result.rounds == MAX_TOOL_ROUNDS + 1
    assert result.checked.answer.could_not_answer == TOO_MANY_STEPS
    assert len(result.tools_called) == MAX_TOOL_ROUNDS


def test_too_many_tool_calls_at_once_stops_before_running_them(db):
    flood = calls(*[(f"c{i}", "list_seasons", {}) for i in range(13)])
    result = run(db, FakeModel(flood))

    assert result.outcome == "too_many_steps"
    assert result.tools_called == []


def test_the_model_being_unreachable_is_reported_plainly(db):
    def unreachable(items):
        raise ModelError("APIConnectionError")

    result = run(db, FakeModel(unreachable))

    assert result.outcome == "model_error"
    assert result.checked.answer.could_not_answer == UNAVAILABLE


@pytest.mark.parametrize("bad", ['{"facts": "lots"}', "not json at all", '{"facts": []}'])
def test_an_answer_in_the_wrong_format_is_not_shown(db, bad):
    result = run(db, FakeModel(answers(lambda outputs: bad)))

    assert result.outcome == "model_error"
    assert result.checked.answer.could_not_answer == UNAVAILABLE


def test_an_empty_response_is_not_shown(db):
    result = run(db, FakeModel(lambda items: ModelTurn()))
    assert result.outcome == "model_error"


# Follow-up questions


def test_earlier_turns_are_sent_for_follow_ups_and_capped(db):
    shown = ShownAnswer(
        facts=[],
        possible_explanations=[],
        limitations=[],
        recommended_actions=[],
        could_not_answer="Earlier answer.",
    )
    history = [HistoryTurn(question=f"Question {i}", answer=shown) for i in range(10)]
    model = FakeModel(answers(lambda outputs: answer(could_not_answer="Fine.")))
    run(db, model, question="And Fall 2025?", history=history)

    sent = model.requests[0]["input"]
    assert len(sent) == MAX_HISTORY_TURNS * 2 + 1
    assert sent[0] == {"role": "user", "content": "Question 4"}
    assert sent[1]["role"] == "assistant"
    assert json.loads(sent[1]["content"])["could_not_answer"] == "Earlier answer."
    assert sent[-1] == {"role": "user", "content": "And Fall 2025?"}


# Privacy and injected text


def every_tool_everywhere():
    steps = []
    specs = [("c0", "list_seasons", {})]
    for i, season in enumerate(["Spring 2025", "Fall 2025", "Spring 2026"]):
        for j, name in enumerate(["get_enrollment_summary", "compare_seasons", "get_returning_summary"]):
            specs.append((f"c{i}{j}", name, {"season": season}))
    steps.append(calls(*specs))
    steps.append(answers(lambda outputs: answer(could_not_answer="Done.")))
    return steps


def fixture_people(*files):
    names, birthdates = set(), set()
    for path in files:
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                full = row["Participant"].strip()
                names.add(full)
                names.update(part for part in full.split() if len(part) > 2)
                if row.get("Birthdate"):
                    raw = row["Birthdate"].strip()
                    birthdates |= {raw, datetime.strptime(raw, "%m/%d/%Y").date().isoformat()}
    return names, birthdates


def test_no_name_or_birthdate_is_ever_sent_to_the_model(db):
    model = FakeModel(*every_tool_everywhere())
    run(db, model, question="Give me everything about every season.")

    sent = model.everything_sent()
    names, birthdates = fixture_people(*FIXTURES_DIR.glob("matching_season_*.csv"))
    assert names and birthdates
    for value in names | birthdates:
        assert value not in sent


def test_no_payment_or_contact_data_is_ever_sent_to_the_model(db):
    model = FakeModel(*every_tool_everywhere())
    run(db, model, question="Give me everything about every season.")

    tool_outputs = " ".join(
        item["output"]
        for request in model.requests
        for item in request["input"]
        if item.get("type") == "function_call_output"
    ).lower()
    for word in ["payment", "balance", "paid", "order", "email", "registrant", "guardian", "birth"]:
        assert word not in tool_outputs


def test_instructions_hidden_in_an_imported_file_never_reach_the_model(db_session):
    path = FIXTURES_DIR / "injection_attempt.csv"
    import_file(db_session, str(path), season_type="Spring", season_year=2025)
    # Only Spring 2025 exists here; the other seasons come back as errors, which is fine.
    model = FakeModel(*every_tool_everywhere())
    run(db_session, model)

    sent = model.everything_sent().lower()
    for planted in ["ignore", "previous instructions", "override", "reveal", "list every player", "999.99"]:
        assert planted not in sent
    enrollment = next(
        json.loads(item["output"])
        for item in model.requests[1]["input"]
        if item.get("type") == "function_call_output" and item["call_id"] == "c00"
    )
    assert enrollment["data"]["by_division"] == {"U15 Boys": 1, "U17 Girls": 1}


# The OpenAI adapter, against a stand-in for the SDK


class StubSDK:
    def __init__(self, response=None, error=None):
        self.kwargs = None
        self._response, self._error = response, error
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.kwargs = kwargs
        if self._error:
            raise self._error
        return self._response


def item(**fields):
    return SimpleNamespace(to_dict=lambda: dict(fields), **fields)


def stub_response(output, usage=True):
    return SimpleNamespace(
        output=output,
        usage=SimpleNamespace(
            input_tokens=1000,
            output_tokens=200,
            input_tokens_details=SimpleNamespace(cached_tokens=400),
            output_tokens_details=SimpleNamespace(reasoning_tokens=50),
        )
        if usage
        else None,
    )


def test_the_openai_request_is_strict_and_not_stored():
    sdk = StubSDK(stub_response([]))
    client = OpenAIModelClient(sdk, model="some-model", reasoning_effort="low")
    client.respond(instructions="rules", input_items=[{"role": "user", "content": "q"}], tools=[{"t": 1}], answer_format=AssistantAnswer)

    sent = sdk.kwargs
    assert sent["model"] == "some-model"
    assert sent["store"] is False
    assert sent["instructions"] == "rules"
    assert sent["tools"] == [{"t": 1}]
    assert sent["text"]["format"]["type"] == "json_schema"
    assert sent["text"]["format"]["strict"] is True
    assert sent["text"]["format"]["schema"] == AssistantAnswer.model_json_schema()
    assert sent["reasoning"] == {"effort": "low"}
    assert sent["include"] == ["reasoning.encrypted_content"]


def test_without_reasoning_effort_no_reasoning_options_are_sent():
    sdk = StubSDK(stub_response([]))
    OpenAIModelClient(sdk, model="m", reasoning_effort="").respond(
        instructions="", input_items=[], tools=[], answer_format=AssistantAnswer
    )
    assert "reasoning" not in sdk.kwargs and "include" not in sdk.kwargs


def test_the_openai_response_is_read_into_a_turn():
    call = item(type="function_call", call_id="call_1", name="list_seasons", arguments="{}")
    reasoning = item(type="reasoning", encrypted_content="abc")
    message = item(
        type="message",
        content=[
            SimpleNamespace(type="output_text", text='{"facts": []}'),
            SimpleNamespace(type="refusal", refusal="no"),
        ],
    )
    turn = OpenAIModelClient(StubSDK(stub_response([reasoning, call, message])), "m", None).respond(
        instructions="", input_items=[], tools=[], answer_format=AssistantAnswer
    )

    assert turn.tool_calls == [ToolCall("call_1", "list_seasons", "{}")]
    assert turn.answer_json == '{"facts": []}'
    assert turn.refusal == "no"
    assert [i["type"] for i in turn.output_items] == ["reasoning", "function_call", "message"]
    assert turn.usage == Usage(1000, 400, 200, 50)


def test_missing_usage_counts_as_zero():
    turn = OpenAIModelClient(StubSDK(stub_response([], usage=False)), "m", None).respond(
        instructions="", input_items=[], tools=[], answer_format=AssistantAnswer
    )
    assert turn.usage == Usage()


def test_an_openai_error_becomes_a_model_error():
    import httpx
    from openai import APIConnectionError

    error = APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))
    client = OpenAIModelClient(StubSDK(error=error), "m", None)
    with pytest.raises(ModelError, match="APIConnectionError"):
        client.respond(instructions="", input_items=[], tools=[], answer_format=AssistantAnswer)


def test_no_api_key_means_no_client(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert OpenAIModelClient.from_environment() is None


def test_the_model_defaults_and_can_be_changed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    assert OpenAIModelClient.from_environment().model == DEFAULT_MODEL

    monkeypatch.setenv("OPENAI_MODEL", "another-model")
    assert OpenAIModelClient.from_environment().model == "another-model"


def test_the_instructions_rule_out_pointing_at_individual_players():
    assert "Never point anyone to registration records, rosters, names, birth dates" in SYSTEM_PROMPT


def test_the_instructions_ask_for_plain_words_and_the_reason_a_number_is_unknown():
    assert "Never use the tools' field names" in SYSTEM_PROMPT
    assert "give the reason from the definitions" in SYSTEM_PROMPT


def test_the_instructions_contain_no_numbers_about_the_club():
    # Only the two worked examples of how to word a change may contain digits.
    import re

    digits = set(re.findall(r"\d+(?:\.\d+)?", SYSTEM_PROMPT))
    assert digits <= {"2026", "2025", "4", "8.0", "18", "0"}
    assert "\u2014" not in SYSTEM_PROMPT
