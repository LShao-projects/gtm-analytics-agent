"""The T3 review table: each item's page and settings, question, key expected values and what a pass needs.

    .venv/bin/python -m evaluation.t3_review     # writes evaluation/t3-review.md from the built case files
"""

from __future__ import annotations

import json
from pathlib import Path

from dashboard.models import DatePeriod

ROOT = Path(__file__).resolve().parent
PASS_NEEDS = {
    "investigation": "report; revenue change within $0.01; main driver; funnel or refund branch when it applies; "
                     "judge: answers the question",
    "measure_question": "report; the funnel step that moved most; judge: answers the question",
    "trend": "trend evidence; names the month; names what moved most in it; judge",
    "breakdown": "the breakdown for that dimension; names the top row (or both rows); judge",
    "figure": "report; the answer shows every figure listed; the first word when listed; judge",
    "definition": "a Data Guide answer that includes the listed entry",
}


def settings(page: dict | None) -> str:
    """The page name and its settings in words: period, comparison, Net basis, filters and a control not applied."""
    if not page or not page.get("current"):
        return f"{(page or {}).get('name', 'Executive Overview')}; no period"
    parts = [page["name"], DatePeriod.from_months(*page["current"]).label,
             "no comparison" if page["compare"] == "None" else f"vs {page['compare'].lower()}"]
    if page["basis"] == "Net":
        parts.append("Net")
    if page["filters"]:
        parts.append("; ".join(f"{key.replace('_', ' ')}={', '.join(values)}" for key, values in page["filters"].items()))
    if page.get("unapplied"):
        parts.append("not applied: " + page["unapplied"][0].split(" (")[0])
    return "; ".join(parts)


def key_values(case: dict) -> str:
    """The expected values a pass depends on, in a few words for the case's contract type."""
    kind, expected, contract = case["contract"]["type"], case["expected"], case["contract"]
    if kind in ("investigation", "measure_question"):
        bits = [f"revenue change {expected['revenue_change']:+,.2f}", f"main driver {expected['primary_contributor']}"]
        if expected.get("largest_funnel_step"):
            bits.append(f"funnel step {expected['largest_funnel_step']}")
        if expected.get("largest_refund_change"):
            bits.append(f"product {expected['largest_refund_change']['product']}")
        return ", ".join(bits)
    if kind == "trend":
        drop = expected.get("drop") or {}
        return f"largest drop {drop.get('month')} ({drop.get('change', 0):+,.2f}), driver {drop.get('primary_contributor')}"
    if kind == "breakdown":
        return f"top: {expected['top']}" + (f"; rows {', '.join(contract['rows'])}" if contract.get("rows") else "")
    if kind == "figure":
        first = contract.get("starts_with") or expected["figures"].get("starts_with")
        parts = (", ".join(expected["required_text"]), f"starts with {first}" if first else "")
        return "; ".join(part for part in parts if part)
    return ", ".join(contract.get("entries", []))


def main() -> None:
    """Write `t3-review.md` from the test3 case files and print its table rows."""
    cases = [json.loads(path.read_text()) for path in sorted((ROOT / "cases").glob("*.json"))]
    cases = sorted((case for case in cases if case["split"] == "test3"),
                   key=lambda case: (case["case_id"].startswith("P-"), case["case_id"]))
    lines = [
        "# T3 review table", "",
        "Main set T3-01 to T3-20: the dashboard's most common questions; intents and settings in `evaluation/t3.py`, "
        "wording by `gpt-5.5` (`evaluation/t3_questions.json`). Probes P-01 to P-08: one known problem each, reported "
        "apart from the main score. Expected values: two independent computations that agree.", "",
        "| ID | Page and settings | Question | Type | Key expected values | Pass needs |",
        "|---|---|---|---|---|---|",
    ]
    for case in cases:
        lines.append(f"| {case['case_id']} | {settings(case['page'])} | {case['question']} | {case['contract']['type']} "
                     f"| {key_values(case)} | {PASS_NEEDS[case['contract']['type']]} |")
    (ROOT / "t3-review.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[6:]))


if __name__ == "__main__":
    main()
