"""Re-grade stored runs with the AI judge, keeping every check that code computed.

    .venv/bin/python -m evaluation.regrade evaluation/results/<run folder>

The structured checks come from the stored grade. The judge re-scores the checks on model-written text and every
hypothesis or unknown claim from the stored text, so no system runs again. Writes `regraded.jsonl` and `regraded.md`
next to `runs.jsonl`.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from dashboard.models import DatePeriod
from evaluation.grader import TEXT_CHECKS, Grade, interpretations, text_checks
from evaluation.judge import Judge, JudgeFn, judge_client
from evaluation.run_eval import grade_record, load_cases, summarize
from investigation.models import Claim

# Stored runs without a `missing_item` field: the item is read from the refusal sentence those runs recorded.
_REFUSAL_ITEM = re.compile(
    r"This question needs (.+), which the (?:dashboard data does not contain|investigation tools cannot do)\."
)


def stored_result(turn: dict, page: dict | None) -> SimpleNamespace:
    """The parts of a stored turn that the text checks read; report periods come from the case page."""
    item = turn.get("missing_item")
    if item is None and turn.get("refusal"):
        match = _REFUSAL_ITEM.match(turn["refusal"])
        item = match.group(1) if match else None
    report = None
    if turn["status"] == "report":
        claims = tuple(
            Claim(claim["text"] or "", claim["level"], tuple(claim["evidence_ids"]), claim["fact"], claim["key"])
            for claim in turn["claims"]
        )
        scope = SimpleNamespace(
            current_period=DatePeriod.from_months(*page["current"]) if page else None,
            comparison_period=DatePeriod.from_months(*page["comparison"]) if page else None,
        )
        report = SimpleNamespace(claims=claims, scope=scope)
    return SimpleNamespace(
        missing_item=item, report=report, sentences=tuple(turn["sentences"]), answer=turn.get("answer") or ""
    )


def regrade(record: dict, case: dict, judge: JudgeFn) -> Grade:
    """One stored run graded again: its stored structured checks plus the judge's verdicts on its text. A run whose
    scope check failed is refused, since its report periods are not the case page's."""
    stored = record["grade"]
    if stored["checks"].get("scope") is False:
        raise ValueError(f"{record['case_id']} run {record['run']}: the report's periods differ from the case page")
    result = stored_result(record["turns"][-1], case.get("page"))
    judged, judgments = text_checks(case, result, judge)
    uncited, verdicts = interpretations(case, result, judge)
    kept = {name: ok for name, ok in stored["checks"].items() if name not in TEXT_CHECKS}
    return Grade(
        case_id=record["case_id"],
        checks={**kept, **judged},
        judgments=judgments,
        uncited_numbers=uncited,
        interpretations=verdicts,
        tool_calls=stored["tool_calls"],
        model_decisions=stored["model_decisions"],
    )


def changes(record: dict, grade_: Grade) -> list[str]:
    """Text checks whose result differs from the stored grade, with the judge's quoted evidence."""
    lines = []
    for name in TEXT_CHECKS:
        before, after = record["grade"]["checks"].get(name), grade_.checks.get(name)
        if before is not None and before != after:
            verdict = grade_.judgments.get(name)
            why = f": judge quoted \"{verdict.evidence}\"; {verdict.reason}" if verdict else ": no text to judge"
            lines.append(f"- {record['case_id']} run {record['run']} `{name}`: stored {before} → judge {after}{why}")
    return lines


def main() -> None:
    """Re-grade each result folder given and write `regraded.jsonl` and `regraded.md` next to its `runs.jsonl`."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dirs", nargs="+", type=Path, help="result folders holding runs.jsonl")
    args = parser.parse_args()

    client = judge_client()
    judge = Judge(client)
    cases = load_cases()
    for directory in args.dirs:
        calls_before = judge.new_calls
        stored = [json.loads(line) for line in (directory / "runs.jsonl").read_text().splitlines()]
        grades = [regrade(record, cases[record["case_id"]], judge) for record in stored]
        records = [
            {"case_id": record["case_id"], "run": record["run"], "contract": record["contract"],
             "stored_grade": record["grade"], "grade": grade_record(grade_, record["grade"]["seconds"])}
            for record, grade_ in zip(stored, grades)
        ]
        with (directory / "regraded.jsonl").open("w") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        changed = [line for record, grade_ in zip(stored, grades) for line in changes(record, grade_)]
        header = [
            f"# Re-graded {directory.name}",
            "",
            f"- Re-graded: {datetime.now():%Y-%m-%d %H:%M:%S} with `python -m evaluation.regrade {directory}`",
            f"- Structured checks are the stored ones; text checks and interpretations are judged by {client.name}.",
            f"- Stored grade: {sum(record['grade']['passed'] for record in stored)}/{len(stored)} runs passed.",
            f"- Judge calls beyond the cache for this folder: {judge.new_calls - calls_before}.",
            "",
            "Text checks that changed:",
            *(changed or ["- none"]),
        ]
        (directory / "regraded.md").write_text(summarize(records, grades, header))
        print(f"{directory.name}: {sum(g.passed for g in grades)}/{len(grades)} runs passed; {len(changed)} text checks changed")
    print(f"Judge {client.name}: new calls {judge.new_calls}; input tokens {client.input_tokens}; "
          f"output tokens {client.output_tokens}; thinking tokens {client.thinking_tokens}")


if __name__ == "__main__":
    main()
