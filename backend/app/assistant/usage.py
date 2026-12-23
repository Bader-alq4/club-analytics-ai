"""Cost logging: one `assistant_requests` row per question, and summaries of them.

Prices are settings, not code, because OpenAI changes them. Set them from OpenAI's
pricing page, in US dollars per 1 million tokens:

    OPENAI_PRICE_INPUT_PER_1M
    OPENAI_PRICE_CACHED_INPUT_PER_1M   (optional; falls back to the input price)
    OPENAI_PRICE_OUTPUT_PER_1M

Without the input and output prices, the cost is recorded as unknown (None), never
guessed. Token counts are always recorded, so costs can be worked out later.

Days are counted in APP_TIMEZONE (an IANA name such as "America/Toronto"), default UTC.
"""

import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, tzinfo
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.assistant.loop import AskResult
from app.assistant.model import Usage
from app.models import AssistantRequest, User

_PER_MILLION = Decimal(1_000_000)
_COST_PLACES = Decimal("0.000001")


@dataclass(frozen=True)
class Prices:
    """US dollars per 1 million tokens."""

    input: Decimal
    cached_input: Decimal
    output: Decimal


def _price(name: str) -> Decimal | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    value = Decimal(raw)
    if value < 0:
        raise ValueError(f"{name} can't be negative")
    return value


def prices_from_environment() -> Prices | None:
    input_price = _price("OPENAI_PRICE_INPUT_PER_1M")
    output_price = _price("OPENAI_PRICE_OUTPUT_PER_1M")
    if input_price is None or output_price is None:
        return None
    cached = _price("OPENAI_PRICE_CACHED_INPUT_PER_1M")
    return Prices(input_price, cached if cached is not None else input_price, output_price)


def estimate_cost(usage: Usage, prices: Prices | None) -> Decimal | None:
    """Cached tokens are part of the input count, billed at the cached rate. Reasoning
    tokens are already part of the output count, so they aren't added again."""
    if prices is None:
        return None
    uncached = max(usage.input_tokens - usage.cached_tokens, 0)
    cost = (
        uncached * prices.input
        + usage.cached_tokens * prices.cached_input
        + usage.output_tokens * prices.output
    ) / _PER_MILLION
    return cost.quantize(_COST_PLACES)


def record_request(
    db: Session, user: User, result: AskResult, prices: Prices | None
) -> AssistantRequest:
    row = AssistantRequest(
        user_id=user.id,
        model=result.model,
        outcome=result.outcome,
        rounds=result.rounds,
        tools_called=list(result.tools_called),
        input_tokens=result.usage.input_tokens,
        cached_tokens=result.usage.cached_tokens,
        output_tokens=result.usage.output_tokens,
        reasoning_tokens=result.usage.reasoning_tokens,
        estimated_cost_usd=estimate_cost(result.usage, prices),
        latency_ms=result.latency_ms,
    )
    db.add(row)
    db.commit()
    return row


def record_blocked_question(db: Session, user: User, model: str) -> AssistantRequest:
    """A question stopped before reaching the model: logged so the owner can see the
    block working, with no tokens and no cost."""
    row = AssistantRequest(
        user_id=user.id,
        model=model,
        outcome="blocked_name",
        rounds=0,
        tools_called=[],
        input_tokens=0,
        cached_tokens=0,
        output_tokens=0,
        reasoning_tokens=0,
        estimated_cost_usd=0,
        latency_ms=0,
    )
    db.add(row)
    db.commit()
    return row


# Summaries


def app_timezone() -> tzinfo:
    return ZoneInfo(os.environ.get("APP_TIMEZONE") or "UTC")


def local_day(moment: datetime, tz: tzinfo) -> date:
    """Stored times are UTC without a zone attached."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(tz).date()


# Questions that never reached the model (a player name was blocked) cost nothing and
# don't count toward the daily limit.
NOT_COUNTED_TOWARD_LIMIT = ("blocked_name",)


def start_of_local_day(now: datetime, tz: tzinfo) -> datetime:
    """Midnight of `now`'s local day, as a naive UTC time like the stored ones."""
    local_midnight = datetime.combine(local_day(now, tz), time(0), tzinfo=tz)
    return local_midnight.astimezone(UTC).replace(tzinfo=None)


def questions_today(db: Session, user: User, tz: tzinfo, now: datetime | None = None) -> int:
    since = start_of_local_day(now or datetime.now(UTC), tz)
    return (
        db.query(AssistantRequest)
        .filter(
            AssistantRequest.user_id == user.id,
            AssistantRequest.created_at >= since,
            AssistantRequest.outcome.not_in(NOT_COUNTED_TOWARD_LIMIT),
        )
        .count()
    )


@dataclass
class UsageTotals:
    questions: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    questions_without_cost: int = 0  # prices weren't configured; their cost is unknown
    outcomes: Counter = field(default_factory=Counter)

    def add(self, row: AssistantRequest) -> None:
        self.questions += 1
        self.input_tokens += row.input_tokens
        self.cached_tokens += row.cached_tokens
        self.output_tokens += row.output_tokens
        if row.estimated_cost_usd is None:
            self.questions_without_cost += 1
        else:
            self.cost_usd += Decimal(str(row.estimated_cost_usd))
        self.outcomes[row.outcome] += 1


@dataclass
class UsageSummary:
    total: UsageTotals
    by_day: dict[date, UsageTotals]  # newest first
    by_month: dict[str, UsageTotals]  # "2026-12", newest first
    by_user: dict[str, UsageTotals]  # app user's email (staff, not players)


def usage_summary(db: Session, tz: tzinfo | None = None) -> UsageSummary:
    tz = tz or app_timezone()
    emails = {user.id: user.email for user in db.query(User).all()}
    total = UsageTotals()
    by_day: dict[date, UsageTotals] = defaultdict(UsageTotals)
    by_month: dict[str, UsageTotals] = defaultdict(UsageTotals)
    by_user: dict[str, UsageTotals] = defaultdict(UsageTotals)

    for row in db.query(AssistantRequest).all():
        day = local_day(row.created_at, tz)
        total.add(row)
        by_day[day].add(row)
        by_month[day.strftime("%Y-%m")].add(row)
        by_user[emails.get(row.user_id, f"user {row.user_id}")].add(row)

    return UsageSummary(
        total=total,
        by_day=dict(sorted(by_day.items(), reverse=True)),
        by_month=dict(sorted(by_month.items(), reverse=True)),
        by_user=dict(sorted(by_user.items())),
    )
