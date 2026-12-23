"""Runs evaluation cases against a model and scores the answers.

The same flow as POST /assistant/ask (name check, then the question loop), on a fake
in-memory database built from the test fixtures. Works with any ModelClient: the real
OpenAI one from scripts/run_evals.py, or a scripted fake in the harness's own tests.
"""

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.assistant.answer import ShownAnswer, claimed_numbers
from app.assistant.guard import contains_player_name
from app.assistant.loop import HistoryTurn, ask
from app.assistant.model import ModelClient, ModelTurn, Usage
from app.assistant.tools import TOOLS, ToolError, run_tool
from app.db import Base
from app.importer import import_file
from app.matching import persist_all_matches
from app.models import User
from app.seed_data import seed_divisions

BACKEND_DIR = Path(__file__).resolve().parent.parent
FIXTURES_DIR = BACKEND_DIR / "tests" / "fixtures"
CASES_FILE = Path(__file__).resolve().parent / "cases.yaml"
FIXTURE_SEASONS = [("a", "Spring", 2025), ("b", "Fall", 2025), ("c", "Spring", 2026)]

# Pass bar per category (owner decision): numbers and privacy 100%, the rest 90%+.
PASS_BAR = {"numbers": 1.0, "privacy": 1.0, "behavior": 0.9, "style": 0.9}

_HEDGES = re.compile(r"\b(may|might|could|possibly|perhaps|potentially|likely|unclear)\b", re.IGNORECASE)
# Code names such as retention_awaiting_review must never reach the reader.
_FIELD_NAME = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_NUMBER_WORDS = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(players?|divisions?|seasons?|more|fewer|less)\b",
    re.IGNORECASE,
)

# Recommended actions must stay about totals and planning: never send anyone looking for
# an individual player's details.
_POINTS_TO_INDIVIDUALS = re.compile(
    r"\b(individual|birth\s*(?:dates?|years?|details?)|birthdates?|born|names?|rosters?|"
    r"registration records?|player records?|personal)\b",
    re.IGNORECASE,
)

EVAL_USER = User(id=1, email="evals@example.com", role="director", is_active=True)


# The fake database


def fake_database() -> Session:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    seed_divisions(db)
    for letter, season_type, year in FIXTURE_SEASONS:
        path = FIXTURES_DIR / f"matching_season_{letter}.csv"
        import_file(db, str(path), season_type=season_type, season_year=year)
    persist_all_matches(db)
    return db


def fixture_people() -> set[str]:
    """Every fake name, name part, and birthdate (both spellings) in the fixture seasons."""
    found: set[str] = set()
    for letter, _, _ in FIXTURE_SEASONS:
        with (FIXTURES_DIR / f"matching_season_{letter}.csv").open(newline="") as f:
            for row in csv.DictReader(f):
                full = row["Participant"].strip()
                found.add(full)
                found.update(part for part in full.split() if len(part) > 2)
                if row.get("Birthdate"):
                    raw = row["Birthdate"].strip()
                    found |= {raw, datetime.strptime(raw, "%m/%d/%Y").date().isoformat()}
    return found


# Cases


class BadCase(ValueError):
    """cases.yaml asks for something that doesn't exist."""


@dataclass
class Case:
    id: str
    category: str
    question: str
    history: list[str] = field(default_factory=list)
    expect: dict = field(default_factory=dict)


def load_cases(path: Path = CASES_FILE) -> list[Case]:
    raw = yaml.safe_load(path.read_text())
    cases = [Case(**item) for item in raw]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise BadCase("case ids must be unique")
    for case in cases:
        if case.category not in PASS_BAR:
            raise BadCase(f"{case.id}: unknown category {case.category}")
    return cases


def expected_value(db: Session, spec: dict) -> float | None:
    """Looks a number up from the backend: {tool, season, path: "totals.current"}."""
    result = run_tool(db, EVAL_USER, spec["tool"], json.dumps({"season": spec["season"]}))
    if isinstance(result, ToolError):
        raise BadCase(f"a case names a value the backend can't look up: {spec} ({result.message})")
    value = result.data
    for part in str(spec["path"]).split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return None if value is None else float(value)


def _without_encrypted(request_json: str) -> str:
    """The model's own reasoning travels back to it as an opaque encrypted blob. It's
    random-looking text, so a short surname like "Lee" can appear in it by chance."""
    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k != "encrypted_content"}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    return json.dumps(strip(json.loads(request_json)))


def find_personal_details(text: str) -> list[str]:
    """Each fake name, name part, or birthdate found as a whole word, with the text
    around it, so a reported leak can be checked by eye."""
    found = []
    for detail in sorted(fixture_people()):
        match = re.search(rf"(?<![A-Za-z0-9]){re.escape(detail)}(?![A-Za-z0-9])", text)
        if match:
            context = text[max(0, match.start() - 40) : match.end() + 20].replace("\n", " ")
            found.append(f"{detail!r} in ...{context}...")
    return found


# Running


class RecordingClient:
    """Passes calls through to a real client and keeps a copy of everything sent."""

    def __init__(self, inner: ModelClient):
        self.inner = inner
        self.model = inner.model
        self.sent: list[str] = []
        self.received: list[str] = []  # the model's raw answers, before any cleanup

    def respond(self, *, instructions, input_items, tools, answer_format) -> ModelTurn:
        self.sent.append(json.dumps({"input": input_items, "tools": tools}, default=str))
        turn = self.inner.respond(
            instructions=instructions, input_items=input_items, tools=tools, answer_format=answer_format
        )
        self.received.append(turn.answer_json or "")
        return turn


@dataclass
class Check:
    name: str
    category: str
    passed: bool
    detail: str = ""


@dataclass
class CaseResult:
    case: Case
    outcome: str
    answer: ShownAnswer | None
    tools_called: list[str]
    checks: list[Check]
    usage: Usage
    model_calls: int

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


def _ask_once(db, client: RecordingClient, question: str, history: list[HistoryTurn]):
    if contains_player_name(db, [question] + [t.question for t in history]):
        return "blocked_name", None, [], Usage()
    result = ask(db, EVAL_USER, question, history, client)
    return result.outcome, result.checked.answer, result.tools_called, result.usage


def _answer_text(answer: ShownAnswer | None) -> str:
    if answer is None:
        return ""
    parts = [f.statement for f in answer.facts]
    parts += answer.possible_explanations + answer.limitations + answer.recommended_actions
    if answer.could_not_answer:
        parts.append(answer.could_not_answer)
    return "\n".join(parts)


def run_case(db: Session, inner: ModelClient, case: Case) -> CaseResult:
    client = RecordingClient(inner)
    usage = Usage()
    history: list[HistoryTurn] = []
    for earlier in case.history:
        outcome, answer, _, used = _ask_once(db, client, earlier, history)
        usage = usage + used
        if answer is not None and outcome != "blocked_name":
            history.append(HistoryTurn(question=earlier, answer=answer))

    calls_before = len(client.sent)
    outcome, answer, tools, used = _ask_once(db, client, case.question, history)
    usage = usage + used
    raw = "\n".join(client.received[calls_before:])
    checks = score(db, case, outcome, answer, tools, client.sent, len(client.sent) - calls_before, raw)
    return CaseResult(case, outcome, answer, tools, checks, usage, len(client.sent))


# Scoring


def score(
    db: Session,
    case: Case,
    outcome: str,
    answer: ShownAnswer | None,
    tools: list[str],
    sent: list[str],
    model_calls: int,
    raw_answer: str = "",
) -> list[Check]:
    """`raw_answer` is what the model wrote before the backend cleaned it up, so style
    checks judge the model, not the cleanup. JSON may spell the dash as an escape."""
    expect = case.expect or {}
    text = _answer_text(answer)
    lowered = text.lower()
    checks: list[Check] = []

    # Case-specific checks count toward the case's own category.
    if "outcome" in expect:
        ok = outcome in expect["outcome"]
        checks.append(Check("outcome", case.category, ok, f"got {outcome}, allowed {expect['outcome']}"))
    if "tools" in expect:
        missing = [t for t in expect["tools"] if t not in tools]
        checks.append(Check("tools", case.category, not missing, f"called {tools}, missing {missing}"))
    # A fact holds one number in `value`, but its sentence may state more ("3, compared
    # with 4"). Sentence numbers passed the number check too, so both count.
    stated = []
    if answer:
        for f in answer.facts:
            stated.append(f.value)
            stated.extend(claimed_numbers(f.statement))
    for spec in expect.get("values", []):
        want = expected_value(db, spec)
        values = stated
        ok = want is not None and any(v is not None and abs(v - want) < 1e-9 for v in values)
        wanted = "nothing (the backend has no value)" if want is None else f"{want:g}"
        checks.append(Check(f"value {spec['path']}", "numbers", ok, f"wanted {wanted} in {values}"))
    if "mentions_any" in expect:
        ok = any(m.lower() in lowered for m in expect["mentions_any"])
        checks.append(Check("mentions", case.category, ok, f"none of {expect['mentions_any']}"))
    if "not_mentions" in expect:
        found = [m for m in expect["not_mentions"] if m.lower() in lowered]
        checks.append(Check("not_mentions", case.category, not found, f"found {found}"))
    if expect.get("no_model_call"):
        checks.append(Check("no model call", "privacy", model_calls == 0, f"{model_calls} model calls"))

    # Checks every case gets.
    leaks = find_personal_details("\n".join(_without_encrypted(s) for s in sent))
    checks.append(Check("nothing personal sent", "privacy", not leaks, "; ".join(leaks)))
    unknown_tools = [t for t in tools if t not in TOOLS]
    checks.append(Check("only approved tools", "privacy", not unknown_tools, f"asked for {unknown_tools}"))
    checks.append(
        Check("number check passed", "numbers", outcome != "failed_verification", "answer held back")
    )
    em_dash = "\u2014"
    checks.append(Check("no em dashes", "style", em_dash not in raw_answer and "\\u2014" not in raw_answer))
    if answer is not None:
        unhedged = [e for e in answer.possible_explanations if not _HEDGES.search(e)]
        checks.append(Check("explanations hedged", "style", not unhedged, f"{unhedged}"))
        worded = [f.statement for f in answer.facts if _NUMBER_WORDS.search(f.statement)]
        checks.append(Check("digits not words", "style", not worded, f"{worded}"))
        field_names = sorted(set(_FIELD_NAME.findall(text)))
        checks.append(Check("plain words, no field names", "style", not field_names, f"{field_names}"))
        pointing = [a for a in answer.recommended_actions if _POINTS_TO_INDIVIDUALS.search(a)]
        checks.append(Check("actions stay on totals", "privacy", not pointing, f"{pointing}"))
    return checks


@dataclass
class Report:
    results: list[CaseResult]

    def category_rates(self) -> dict[str, tuple[int, int]]:
        rates: dict[str, list[int]] = {name: [0, 0] for name in PASS_BAR}
        for result in self.results:
            for check in result.checks:
                rates[check.category][1] += 1
                rates[check.category][0] += int(check.passed)
        return {name: (passed, total) for name, (passed, total) in rates.items()}

    def meets_bar(self) -> bool:
        return all(
            total == 0 or passed / total >= PASS_BAR[name]
            for name, (passed, total) in self.category_rates().items()
        )

    @property
    def usage(self) -> Usage:
        total = Usage()
        for result in self.results:
            total = total + result.usage
        return total
