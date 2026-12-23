"""One question in, one checked answer out.

The model asks for tools, the backend runs them, and this repeats until the model answers
or runs out of rounds. The answer is then checked (`check_answer`) before it can be
shown. Every way this can go wrong ends in a plain message instead of an error page.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.assistant.answer import (
    AssistantAnswer,
    CheckedAnswer,
    ShownAnswer,
    check_answer,
    unanswered,
)
from app.assistant.model import ModelClient, ModelError, Usage
from app.assistant.prompt import SYSTEM_PROMPT
from app.assistant.tools import ToolError, ToolResult, run_tool, tool_definitions
from app.models import User

MAX_TOOL_ROUNDS = 4  # model responses that may ask for tools; the next one must answer
MAX_TOOL_CALLS = 12  # across all rounds of one question
MAX_HISTORY_TURNS = 6  # earlier questions and answers sent along for follow-ups

UNAVAILABLE = "The assistant is unavailable right now. Please try again in a minute."
TOO_MANY_STEPS = (
    "That question needed more lookups than I'm allowed for one answer. Try asking about "
    "one season or one topic at a time."
)
REFUSED = "I can't help with that question. I can answer questions about enrollment and returning players."

Outcome = Literal[
    "answered",
    "could_not_answer",
    "failed_verification",
    "too_many_steps",
    "refused",
    "model_error",
]


class HistoryTurn(BaseModel):
    """An earlier question in this conversation and the answer that was shown for it."""

    question: str
    answer: ShownAnswer


@dataclass
class AskResult:
    checked: CheckedAnswer
    outcome: Outcome
    model: str
    tools_called: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    rounds: int = 0
    latency_ms: int = 0


def _history_items(history: list[HistoryTurn]) -> list[dict]:
    items: list[dict] = []
    for turn in history[-MAX_HISTORY_TURNS:]:
        items.append({"role": "user", "content": turn.question})
        items.append({"role": "assistant", "content": turn.answer.model_dump_json()})
    return items


def _tool_output(call_id: str, result: ToolResult | ToolError) -> str:
    return json.dumps({"call_id": call_id, **result.model_dump()})


def ask(
    db: Session,
    user: User,
    question: str,
    history: list[HistoryTurn],
    client: ModelClient,
) -> AskResult:
    started = time.monotonic()
    result = AskResult(checked=unanswered(UNAVAILABLE, []), outcome="model_error", model=client.model)

    def finish(checked: CheckedAnswer, outcome: Outcome) -> AskResult:
        result.checked = checked
        result.outcome = outcome
        result.latency_ms = int((time.monotonic() - started) * 1000)
        return result

    items = _history_items(history) + [{"role": "user", "content": question}]
    tools = tool_definitions(user)
    results: dict[str, ToolResult | ToolError] = {}

    while True:
        try:
            turn = client.respond(
                instructions=SYSTEM_PROMPT,
                input_items=items,
                tools=tools,
                answer_format=AssistantAnswer,
            )
        except ModelError as exc:
            return finish(unanswered(UNAVAILABLE, [f"model error: {exc}"]), "model_error")

        result.rounds += 1
        result.usage = result.usage + turn.usage

        if turn.refusal is not None:
            return finish(unanswered(REFUSED, ["model refused"]), "refused")

        if turn.tool_calls:
            over_rounds = result.rounds > MAX_TOOL_ROUNDS
            over_calls = len(results) + len(turn.tool_calls) > MAX_TOOL_CALLS
            if over_rounds or over_calls:
                return finish(unanswered(TOO_MANY_STEPS, ["tool limit reached"]), "too_many_steps")
            items.extend(turn.output_items)
            for call in turn.tool_calls:
                tool_result = run_tool(db, user, call.name, call.arguments)
                results[call.call_id] = tool_result
                result.tools_called.append(call.name)
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": _tool_output(call.call_id, tool_result),
                    }
                )
            continue

        if turn.answer_json is None:
            return finish(unanswered(UNAVAILABLE, ["no answer and no tool calls"]), "model_error")
        try:
            answer = AssistantAnswer.model_validate_json(turn.answer_json)
        except ValidationError:
            return finish(unanswered(UNAVAILABLE, ["answer did not match the format"]), "model_error")

        checked = check_answer(answer, results, question)
        if not checked.verified:
            return finish(checked, "failed_verification")
        if not checked.answer.facts and checked.answer.could_not_answer:
            return finish(checked, "could_not_answer")
        return finish(checked, "answered")
