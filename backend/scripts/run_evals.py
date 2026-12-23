"""Ask the real model every evaluation case and score the answers. Costs a little money
(OpenAI tokens), so it's run on demand, never in CI.

Run from the `backend/` directory, with OPENAI_API_KEY set (DATABASE_URL is not used:
everything runs on a fake in-memory database built from the test fixtures):

    .venv/bin/python scripts/run_evals.py                   # every case
    .venv/bin/python scripts/run_evals.py --case divisions  # one case (repeatable)
    .venv/bin/python scripts/run_evals.py --model another-model
    .venv/bin/python scripts/run_evals.py --json evals.json # also save full results

Exits 1 if the results miss the bar: numbers and privacy 100%, behavior and style 90%.
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.assistant.model import OpenAIModelClient
from app.assistant.usage import estimate_cost, prices_from_environment
from evals.harness import PASS_BAR, Report, fake_database, load_cases, run_case


def render(report: Report, model: str) -> str:
    lines = [f"Model: {model}", ""]
    for result in report.results:
        mark = "PASS" if result.passed else "FAIL"
        lines.append(f"{mark}  {result.case.id:<28} {result.outcome:<20} tools: {', '.join(result.tools_called) or 'none'}")
        for check in result.checks:
            if not check.passed:
                lines.append(f"        x {check.category}/{check.name}: {check.detail}")

    lines.append("")
    lines.append("By category")
    for name, (passed, total) in report.category_rates().items():
        rate = f"{passed / total:.0%}" if total else "N/A"
        lines.append(f"  {name:<9} {passed:>3}/{total:<3} {rate:>5}   (bar {PASS_BAR[name]:.0%})")

    usage = report.usage
    cost = estimate_cost(usage, prices_from_environment())
    cost_text = f"${cost:.4f}" if cost is not None else "unknown (no OPENAI_PRICE_* settings)"
    cases_passed = sum(r.passed for r in report.results)
    lines.append("")
    lines.append(f"Cases passed: {cases_passed}/{len(report.results)}")
    lines.append(
        f"Tokens: {usage.input_tokens:,} in ({usage.cached_tokens:,} cached), "
        f"{usage.output_tokens:,} out. Estimated cost: {cost_text}"
    )
    lines.append("Meets the bar: " + ("yes" if report.meets_bar() else "NO"))
    return "\n".join(lines)


def to_json(report: Report, model: str) -> dict:
    return {
        "model": model,
        "meets_bar": report.meets_bar(),
        "categories": {k: {"passed": p, "total": t} for k, (p, t) in report.category_rates().items()},
        "cases": [
            {
                "id": r.case.id,
                "passed": r.passed,
                "outcome": r.outcome,
                "tools": r.tools_called,
                "answer": r.answer.model_dump() if r.answer else None,
                "failed_checks": [vars(c) for c in r.checks if not c.passed],
            }
            for r in report.results
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", action="append", help="run only this case id (repeatable)")
    parser.add_argument("--model", help="override OPENAI_MODEL for this run")
    parser.add_argument("--json", type=Path, help="also write full results to this file")
    args = parser.parse_args()

    if args.model:
        os.environ["OPENAI_MODEL"] = args.model
    client = OpenAIModelClient.from_environment()
    if client is None:
        sys.exit("OPENAI_API_KEY is not set.")

    cases = load_cases()
    if args.case:
        unknown = set(args.case) - {c.id for c in cases}
        if unknown:
            sys.exit(f"No case named {', '.join(sorted(unknown))}.")
        cases = [c for c in cases if c.id in args.case]

    db = fake_database()
    results = []
    for case in cases:
        print(f"  {case.id} ...", file=sys.stderr, flush=True)
        results.append(run_case(db, client, case))
    report = Report(results)

    print(render(report, client.model))
    if args.json:
        args.json.write_text(json.dumps(to_json(report, client.model), indent=2, default=str))
    sys.exit(0 if report.meets_bar() else 1)


if __name__ == "__main__":
    main()
