"""The shape of every assistant answer, and the check that its numbers are real.

The model must reply in `AssistantAnswer` (OpenAI structured outputs). Before anything is
shown, `check_answer` makes sure every number in the answer came from a tool result in
the same turn:

- A fact must point at a successful tool call from this turn, and its `value` must be a
  number that call actually returned.
- A fact about one named item in a breakdown (a division, Boys or Girls, a specific
  season in a list) must give that item's `label`. The value is then checked against
  only that item's own numbers, not the whole tool result, so a fact can't claim one
  division's or gender's number while citing another's label (Boys' count standing in
  for Girls', say). `label` is left null for a plain overall total with nothing to
  mislabel.
- Every number written anywhere in the text (facts, explanations, limitations, actions)
  must appear in this turn's tool results. "U15" and season names are allowed because
  they come from the results too, and any season name ("Summer 2025") is a label,
  not a number claim, so "there is no Summer 2025 season" can be said.

If anything fails, the whole answer is replaced with a "couldn't verify" message. A
partly-checked answer is never shown. Known gap: numbers written as words ("three") are
not caught; the system prompt asks for digits.
"""

import re

from pydantic import BaseModel, ConfigDict

from app.assistant.tools import ToolError, ToolResult

COULD_NOT_VERIFY = (
    "I couldn't check every number in my answer against the dashboard's data, so I'm not "
    "showing it. Try asking again, or ask about one season at a time."
)

# A number not glued to a letter or another number: matches "46", "-25.0", "22.5" in
# "22.5%", "1,200"; skips the 15 in "U15".
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?")
# A season name is a label, not a count: "Summer 2025" in "there is no Summer 2025 season"
# is fine even when no tool returned 2025.
_SEASON_NAME = re.compile(r"\b(?:Spring|Summer|Fall|Autumn|Winter)\s+\d{4}\b", re.IGNORECASE)
_TOLERANCE = 1e-9


# What the model must return


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Fact(_Strict):
    statement: str
    value: float | None  # the number this fact states, copied exactly from the tool result
    label: str | None  # which division/gender/season this value is about, if the tool
    # result breaks numbers down by label; null for a plain overall total
    source_call_id: str  # the tool call the number came from


class AssistantAnswer(_Strict):
    facts: list[Fact]
    possible_explanations: list[str]
    limitations: list[str]
    recommended_actions: list[str]
    could_not_answer: str | None


# What the screen gets


class ShownFact(BaseModel):
    statement: str
    value: float | None
    tool: str
    season: str | None
    as_of: str | None


class ShownAnswer(BaseModel):
    facts: list[ShownFact]
    possible_explanations: list[str]
    limitations: list[str]
    recommended_actions: list[str]
    could_not_answer: str | None


class CheckedAnswer(BaseModel):
    verified: bool
    answer: ShownAnswer
    problems: list[str]  # why verification failed; for logs and tests, never shown


# Helpers


def _numbers_in_text(text: str) -> list[float]:
    return [float(match.replace(",", "")) for match in _NUMBER.findall(text)]


def claimed_numbers(text: str) -> list[float]:
    """The numbers a piece of text asserts (season names set aside). Also used by evals."""
    return _claimed_numbers(text)


def _claimed_numbers(text: str) -> list[float]:
    """Numbers the answer asserts, after setting aside season names."""
    return _numbers_in_text(_SEASON_NAME.sub(" ", text))


def _numbers_in_data(value, *, include_text: bool) -> set[float]:
    """Every number in a tool result's data, plus numbers inside its labels (season years,
    division ages) when include_text is set. "As of" timestamps are skipped so a date's
    day or hour can't vouch for a made-up count."""
    found: set[float] = set()
    if isinstance(value, bool) or value is None:
        return found
    if isinstance(value, int | float):
        found.add(float(value))
    elif isinstance(value, str):
        if include_text:
            found.update(_numbers_in_text(value))
    elif isinstance(value, dict):
        for key, item in value.items():
            if key.endswith("as_of"):
                continue
            if include_text:
                found.update(_numbers_in_text(str(key)))
            found |= _numbers_in_data(item, include_text=include_text)
    elif isinstance(value, list):
        for item in value:
            found |= _numbers_in_data(item, include_text=include_text)
    return found


def _with_magnitudes(numbers: set[float]) -> set[float]:
    """"Dropped by 4" is the same fact as a change of -4."""
    return numbers | {abs(n) for n in numbers}


def _is_known(number: float, known: set[float]) -> bool:
    return any(abs(number - k) <= _TOLERANCE for k in known)


def _scope_by_label(data, label: str) -> set[float] | None:
    """The numbers belonging to just the one item named `label` inside a tool result,
    wherever it sits: a `{label: value}` entry's own value, or a dict (in a list, or
    nested) whose own "label" or "season" field equals it. None if `label` isn't found
    anywhere, so a fact can't point at a division or season that doesn't exist."""
    if isinstance(data, dict):
        value = data.get(label)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return {float(value)}
        if data.get("label") == label or data.get("season") == label:
            return _numbers_in_data(data, include_text=False)
        for item in data.values():
            found = _scope_by_label(item, label)
            if found is not None:
                return found
        return None
    if isinstance(data, list):
        for item in data:
            found = _scope_by_label(item, label)
            if found is not None:
                return found
        return None
    return None


def _clean(text: str) -> str:
    """House style: no em dashes on screen, even if the model writes one."""
    return re.sub(r"\s*\u2014\s*", ", ", text).strip()


def unanswered(message: str, problems: list[str]) -> CheckedAnswer:
    """An answer with no content but a message, used whenever nothing can be shown."""
    return CheckedAnswer(
        verified=False,
        answer=ShownAnswer(
            facts=[],
            possible_explanations=[],
            limitations=[],
            recommended_actions=[],
            could_not_answer=message,
        ),
        problems=problems,
    )


def _could_not_verify(problems: list[str]) -> CheckedAnswer:
    return unanswered(COULD_NOT_VERIFY, problems)


# The check


def check_answer(
    answer: AssistantAnswer, results: dict[str, ToolResult | ToolError], question: str = ""
) -> CheckedAnswer:
    """`results` maps each tool call id from this turn to what that call returned.

    One exception to "every number must come from a tool": the can't-answer message may
    repeat numbers from the person's own question ("I can't tell which players were born
    in 2008"). A refusal makes no claim about the data. Everywhere else, no exception."""
    successes = {cid: r for cid, r in results.items() if isinstance(r, ToolResult)}
    allowed = _with_magnitudes(
        set().union(*(_numbers_in_data(r.data, include_text=True) for r in successes.values()))
    )
    problems: list[str] = []
    shown_facts: list[ShownFact] = []

    for fact in answer.facts:
        source = successes.get(fact.source_call_id)
        if source is None:
            problems.append(f"fact cites {fact.source_call_id!r}, which is not a successful call")
            continue
        if fact.value is not None:
            if fact.label is not None:
                scoped = _scope_by_label(source.data, fact.label)
                if scoped is None:
                    problems.append(
                        f"fact label {fact.label!r} was not found in {source.tool} for {source.season}"
                    )
                elif not _is_known(fact.value, _with_magnitudes(scoped)):
                    problems.append(
                        f"fact value {fact.value} does not match {fact.label!r} "
                        f"in {source.tool} for {source.season}"
                    )
            else:
                own = _with_magnitudes(_numbers_in_data(source.data, include_text=False))
                if not _is_known(fact.value, own):
                    problems.append(f"fact value {fact.value} is not in {source.tool} for {source.season}")
        shown_facts.append(
            ShownFact(
                statement=_clean(fact.statement),
                value=fact.value,
                tool=source.tool,
                season=source.season,
                as_of=source.as_of,
            )
        )

    texts = [f.statement for f in answer.facts]
    texts += answer.possible_explanations + answer.limitations + answer.recommended_actions
    for text in texts:
        for number in _claimed_numbers(text):
            if not _is_known(number, allowed):
                problems.append(f"number {number:g} in the text is not in any tool result")
    if answer.could_not_answer:
        allowed_in_refusal = allowed | set(_claimed_numbers(question))
        for number in _claimed_numbers(answer.could_not_answer):
            if not _is_known(number, allowed_in_refusal):
                problems.append(f"number {number:g} in the can't-answer message is not in any tool result")

    if problems:
        return _could_not_verify(problems)

    return CheckedAnswer(
        verified=True,
        answer=ShownAnswer(
            facts=shown_facts,
            possible_explanations=[_clean(t) for t in answer.possible_explanations],
            limitations=[_clean(t) for t in answer.limitations],
            recommended_actions=[_clean(t) for t in answer.recommended_actions],
            could_not_answer=_clean(answer.could_not_answer) if answer.could_not_answer else None,
        ),
        problems=[],
    )
