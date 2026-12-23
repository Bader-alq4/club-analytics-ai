"""How much the assistant is being used, and what it is costing. Counts only: no
question or answer text exists to show.

Run from the `backend/` directory, with DATABASE_URL set:

    .venv/bin/python scripts/assistant_usage.py            # last 14 days, months, users
    .venv/bin/python scripts/assistant_usage.py --days 30

Costs are estimates from the OPENAI_PRICE_* settings (see app/assistant/usage.py).
OpenAI's own billing page is the real bill.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.assistant.usage import UsageTotals, usage_summary
from app.db import SessionLocal


def cost_text(totals: UsageTotals) -> str:
    if totals.questions and totals.questions_without_cost == totals.questions:
        return "cost unknown (no prices set)"
    text = f"${totals.cost_usd:.4f}"
    if totals.questions_without_cost:
        text += f" + {totals.questions_without_cost} without a price"
    return text


def line(label: str, totals: UsageTotals) -> str:
    tokens = totals.input_tokens + totals.output_tokens
    return f"  {label:<28} {totals.questions:>4} questions  {tokens:>9,} tokens  {cost_text(totals)}"


def render(summary, days: int) -> str:
    out = []
    if not summary.total.questions:
        return "No questions have been asked yet."

    out.append("Total")
    out.append(line("all time", summary.total))
    outcomes = ", ".join(f"{name} {count}" for name, count in summary.total.outcomes.most_common())
    out.append(f"  outcomes: {outcomes}")

    out.append("")
    out.append(f"By day (last {days} days with questions)")
    for day, totals in list(summary.by_day.items())[:days]:
        out.append(line(day.isoformat(), totals))

    out.append("")
    out.append("By month")
    for month, totals in summary.by_month.items():
        out.append(line(month, totals))

    out.append("")
    out.append("By user")
    for email, totals in summary.by_user.items():
        out.append(line(email, totals))
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=14)
    args = parser.parse_args()
    with SessionLocal() as db:
        print(render(usage_summary(db), args.days))


if __name__ == "__main__":
    main()
