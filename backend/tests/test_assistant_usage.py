"""Cost logging: what gets recorded per question, how cost is worked out, and the summaries."""

import importlib.util
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.assistant.answer import unanswered
from app.assistant.loop import AskResult
from app.assistant.model import Usage
from app.assistant.usage import (
    Prices,
    estimate_cost,
    local_day,
    prices_from_environment,
    record_request,
    usage_summary,
)
from app.models import AssistantRequest, User

PRICES = Prices(input=Decimal("0.75"), cached_input=Decimal("0.075"), output=Decimal("4.50"))


def load_script():
    path = Path(__file__).parent.parent / "scripts" / "assistant_usage.py"
    spec = importlib.util.spec_from_file_location("assistant_usage", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def users(db_session):
    owner = User(email="owner@example.com", role="owner", is_active=True)
    director = User(email="director@example.com", role="director", is_active=True)
    db_session.add_all([owner, director])
    db_session.commit()
    return owner, director


USAGE = Usage(1000, 400, 200, 50)


def result(outcome="answered", usage=USAGE, tools=("compare_seasons",)):
    return AskResult(
        checked=unanswered("x", []),
        outcome=outcome,
        model="some-model",
        tools_called=list(tools),
        usage=usage,
        rounds=2,
        latency_ms=1234,
    )


def add_row(db, user, when, cost, outcome="answered", tokens=(100, 0, 10)):
    db.add(
        AssistantRequest(
            user_id=user.id,
            created_at=when,
            model="m",
            outcome=outcome,
            rounds=1,
            tools_called=[],
            input_tokens=tokens[0],
            cached_tokens=tokens[1],
            output_tokens=tokens[2],
            reasoning_tokens=0,
            estimated_cost_usd=cost,
            latency_ms=10,
        )
    )
    db.commit()


# Cost


def test_cost_charges_cached_tokens_at_the_cached_rate():
    # 600 uncached input, 400 cached input, 200 output (reasoning is already inside output)
    expected = (600 * Decimal("0.75") + 400 * Decimal("0.075") + 200 * Decimal("4.50")) / 1_000_000
    assert estimate_cost(Usage(1000, 400, 200, 50), PRICES) == expected.quantize(Decimal("0.000001"))
    assert estimate_cost(Usage(1000, 400, 200, 50), PRICES) == Decimal("0.001380")


def test_no_prices_means_unknown_cost_not_zero():
    assert estimate_cost(Usage(1000, 0, 200, 0), None) is None


def test_no_tokens_costs_nothing():
    assert estimate_cost(Usage(), PRICES) == Decimal(0)


def test_prices_come_from_settings(monkeypatch):
    for name in ["OPENAI_PRICE_INPUT_PER_1M", "OPENAI_PRICE_CACHED_INPUT_PER_1M", "OPENAI_PRICE_OUTPUT_PER_1M"]:
        monkeypatch.delenv(name, raising=False)
    assert prices_from_environment() is None

    monkeypatch.setenv("OPENAI_PRICE_INPUT_PER_1M", "0.75")
    assert prices_from_environment() is None  # output price still missing

    monkeypatch.setenv("OPENAI_PRICE_OUTPUT_PER_1M", "4.50")
    assert prices_from_environment() == Prices(Decimal("0.75"), Decimal("0.75"), Decimal("4.50"))

    monkeypatch.setenv("OPENAI_PRICE_CACHED_INPUT_PER_1M", "0.075")
    assert prices_from_environment().cached_input == Decimal("0.075")


def test_a_negative_price_is_refused(monkeypatch):
    monkeypatch.setenv("OPENAI_PRICE_INPUT_PER_1M", "-1")
    monkeypatch.setenv("OPENAI_PRICE_OUTPUT_PER_1M", "4.50")
    with pytest.raises(ValueError):
        prices_from_environment()


# Recording


def test_one_row_per_question_with_tokens_cost_and_outcome(db_session, users):
    _, director = users
    row = record_request(db_session, director, result(), PRICES)

    stored = db_session.get(AssistantRequest, row.id)
    assert stored.user_id == director.id
    assert stored.model == "some-model"
    assert stored.outcome == "answered"
    assert stored.rounds == 2
    assert stored.tools_called == ["compare_seasons"]
    assert (stored.input_tokens, stored.cached_tokens, stored.output_tokens, stored.reasoning_tokens) == (
        1000,
        400,
        200,
        50,
    )
    assert Decimal(str(stored.estimated_cost_usd)) == Decimal("0.001380")
    assert stored.latency_ms == 1234
    assert stored.created_at is not None


def test_without_prices_the_cost_is_stored_as_unknown(db_session, users):
    owner, _ = users
    row = record_request(db_session, owner, result(), None)
    assert db_session.get(AssistantRequest, row.id).estimated_cost_usd is None


def test_no_question_or_answer_text_is_stored():
    columns = set(AssistantRequest.__table__.columns.keys())
    assert columns == {
        "id",
        "user_id",
        "created_at",
        "model",
        "outcome",
        "rounds",
        "tools_called",
        "input_tokens",
        "cached_tokens",
        "output_tokens",
        "reasoning_tokens",
        "estimated_cost_usd",
        "latency_ms",
    }


# Summaries


def test_days_are_counted_in_the_app_timezone():
    late_evening = datetime(2026, 12, 21, 4, 30)  # stored UTC: 9:30 pm on Dec 20 in UTC-7
    assert local_day(late_evening, ZoneInfo("UTC")).isoformat() == "2026-12-21"
    assert local_day(late_evening, ZoneInfo("America/Denver")).isoformat() == "2026-12-20"


def test_summary_totals_by_day_month_and_user(db_session, users):
    owner, director = users
    add_row(db_session, owner, datetime(2026, 11, 30, 18), 0.001)
    add_row(db_session, director, datetime(2026, 12, 1, 18), 0.002)
    add_row(db_session, director, datetime(2026, 12, 1, 19), None, outcome="model_error")

    summary = usage_summary(db_session, ZoneInfo("UTC"))

    assert summary.total.questions == 3
    assert summary.total.cost_usd == Decimal("0.003")
    assert summary.total.questions_without_cost == 1
    assert summary.total.outcomes == {"answered": 2, "model_error": 1}
    assert [d.isoformat() for d in summary.by_day] == ["2026-12-01", "2026-11-30"]
    assert list(summary.by_month) == ["2026-12", "2026-11"]
    assert summary.by_month["2026-12"].questions == 2
    assert summary.by_user["director@example.com"].questions == 2
    assert summary.by_user["owner@example.com"].cost_usd == Decimal("0.001")


def test_the_usage_script_prints_counts_and_marks_unknown_costs(db_session, users):
    owner, _ = users
    script = load_script()
    assert script.render(usage_summary(db_session, ZoneInfo("UTC")), 14) == "No questions have been asked yet."

    add_row(db_session, owner, datetime(2026, 12, 1, 18), None)
    text = script.render(usage_summary(db_session, ZoneInfo("UTC")), 14)
    assert "cost unknown (no prices set)" in text
    assert "2026-12-01" in text and "2026-12" in text and "owner@example.com" in text

    add_row(db_session, owner, datetime(2026, 12, 2, 18), 0.0025)
    text = script.render(usage_summary(db_session, ZoneInfo("UTC")), 14)
    assert "$0.0025 + 1 without a price" in text
