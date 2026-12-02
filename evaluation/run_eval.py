"""Run one system over one split, grade every run, and save traces and a summary.

From the repository root:

    .venv/bin/python -m evaluation.run_eval --system baseline --split development
    .venv/bin/python -m evaluation.run_eval --system agent --split development --runs 3
    .venv/bin/python -m evaluation.run_eval --system agent --split held_out --final
    .venv/bin/python -m evaluation.run_eval --system agent --split all --runs 1

The agent system calls a live OpenAI model and costs money. Both systems are graded with the AI judge in
`evaluation/judge.py`; its verdicts are cached. The held-out split needs --final because it runs once. `--split all`
runs the development and held-out cases as development: the held-out cases were spent by their one run. The
`final_test` and `test3` splits also run once and need --final. A follow-up pair asks its first turn, then the
follow-up as a follow-up to that turn, with the same page settings. Each invocation writes `runs.jsonl` (one line per
run: trace, evidence, claims, answer, grade and the judge's verdicts), `summary.md` and `answers.md` (every question
beside its complete answer) under `evaluation/results/`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from functools import cache
from pathlib import Path

from dashboard.data import DEFAULT_DATABASE, validate_database
from dashboard.filters import comparison_period
from dashboard.models import DatePeriod, FilterSpec
from evaluation.answers import answers_table
from evaluation.baseline import BASELINE_BUDGETS, FixedQueryClient
from evaluation.build_cases import case_files
from evaluation.grader import Grade, grade
from evaluation.judge import JUDGE_VALIDATION, Judge, judge_client
from investigation.context import data_coverage
from investigation.evidence import EvidenceRegistry
from investigation.models import DashboardContext, DataCoverage
from investigation.orchestrator import Budgets, InvestigationResult, PreviousTurn, investigate
from investigation.tools import InvestigationTools

RESULTS_DIR = Path(__file__).parent / "results"
PAGE = "Executive Overview"


def load_cases() -> dict[str, dict]:
    """Every case file, keyed by case id."""
    return {path.stem: json.loads(path.read_text()) for path in case_files()}


@cache
def coverage() -> DataCoverage | None:
    """The default database's complete reporting months and source edges, computed once."""
    return data_coverage(validate_database(DEFAULT_DATABASE))


def context_for(page: dict | None) -> DashboardContext:
    """The dashboard state a case is asked from: its page (Executive Overview unless the case names one), period,
    comparison, filters, revenue basis and the page controls the agent cannot apply; a case without page settings has
    no period selected."""
    name = (page or {}).get("name", PAGE)
    if page is None or not page.get("current"):
        return DashboardContext(page=name, current_period=None, coverage=coverage())
    current = DatePeriod.from_months(*page["current"])
    return DashboardContext(
        page=name,
        current_period=current,
        comparison_period=comparison_period(current, page["compare"]),
        comparison_mode=page["compare"],
        filters=FilterSpec(**{key: tuple(values) for key, values in page["filters"].items()}),
        revenue_basis=page["basis"],
        coverage=coverage(),
        unapplied_controls=tuple(page.get("unapplied", ())),
    )


def serialize(result: InvestigationResult, seconds: float) -> dict:
    """One turn's result as a JSON-ready record: status, trace, evidence, claims, answer, reading and refusal fields."""
    claims = result.report.claims if result.report else ()
    return {
        "status": result.status,
        "stop_reason": result.stop_reason,
        "question_class": result.question_class,
        "model": result.model,
        "seconds": round(seconds, 3),
        "trace": [vars(step) for step in result.trace],
        "evidence": [
            {"id": record.evidence_id, "tool": record.tool_name, "payload": record.as_dict()}
            for record in result.evidence
        ],
        "claims": [
            {"level": claim.level, "fact": claim.fact, "key": claim.key,
             "evidence_ids": list(claim.evidence_ids), "text": claim.text}
            for claim in claims
        ],
        "sentences": list(result.sentences),
        "answer": result.answer,
        "answer_template": result.report.answer if result.report else "",
        "reading": vars(result.reading) if result.reading else None,
        "refusal": result.refusal,
        "missing_kind": result.missing_kind,
        "missing_item": result.missing_item,
        "clarification": result.clarification.field if result.clarification else None,
        "definitions": [definition.topic for definition in result.definitions],
        "issues": [vars(issue) for issue in result.issues],
    }


def ask(
    question: str, context: DashboardContext, client, budgets: Budgets, previous: PreviousTurn | None = None
) -> tuple[InvestigationResult, float]:
    """Investigate one question with fresh tools; returns the result and the seconds it took."""
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    start = time.monotonic()
    result = investigate(question, tools, client, context=context, previous=previous, budgets=budgets)
    return result, time.monotonic() - start


def grade_record(grade_: Grade, seconds: float) -> dict:
    """A grade as a JSON-ready record, with the judge's verdicts and the graded turn's seconds."""
    return {
        "passed": grade_.passed,
        "checks": grade_.checks,
        "completeness": round(grade_.completeness, 3),
        "uncited_numbers": grade_.uncited_numbers,
        "unsupported_interpretations": grade_.unsupported_interpretations,
        "judgments": {name: vars(verdict) for name, verdict in grade_.judgments.items()},
        "interpretations": [{"text": text, **vars(verdict)} for text, verdict in grade_.interpretations],
        "consistency": vars(grade_.consistency) if grade_.consistency else None,
        "tool_calls": grade_.tool_calls,
        "model_decisions": grade_.model_decisions,
        "seconds": round(seconds, 3),
    }


def run_case(
    case: dict, cases: dict[str, dict], client, budgets: Budgets, cap: int | None, judge: Judge
) -> tuple[dict, Grade]:
    """One graded run of one case."""
    turns, previous = [], None
    if case["contract"]["type"] == "follow_up":
        first = cases[case["contract"]["first_turn"]]
        context = context_for(first["page"])
        first_result, first_seconds = ask(first["question"], context, client, budgets)
        turns.append({"turn": "first", "question": first["question"], **serialize(first_result, first_seconds)})
        previous = PreviousTurn(first["question"], first_result)
    else:
        context = context_for(case["page"])
    result, seconds = ask(case["question"], context, client, budgets, previous)
    grade_ = grade(case, result, judge=judge, cap=cap)
    turns.append({"turn": "graded", "question": case["question"], **serialize(result, seconds)})
    record = {
        "case_id": case["case_id"],
        "contract": case["contract"]["type"],
        "turns": turns,
        "grade": grade_record(grade_, seconds),
    }
    return record, grade_


def _share(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator}" if denominator else "n/a"


def select_cases(cases: dict[str, dict], split: str, only: list[str] | None = None) -> list[dict]:
    """The cases one invocation runs. `all` is the development split plus the spent held-out split; `final_test`, `gaps`
    and `test3` run only when named."""
    spent = {"development", "held_out"}
    selected = [case for case in cases.values() if case["split"] == split or (split == "all" and case["split"] in spent)]
    return [case for case in selected if not only or case["case_id"] in only]


def summarize(records: list[dict], grades: list[Grade], header: list[str]) -> str:
    """The summary in markdown: the header, a table of metrics over all runs, and one row per case."""
    runs_by_case: dict[str, list[Grade]] = {}
    for grade_ in grades:
        runs_by_case.setdefault(grade_.case_id, []).append(grade_)
    with_scope = [g for g in grades if "scope" in g.checks]
    with_driver = [g for g in grades if g.driver_correct is not None]
    seconds = [record["grade"]["seconds"] for record in records]
    reports = [record["turns"][-1] for record in records if record["turns"][-1]["status"] == "report"]
    by_code = sum(any(step["kind"] == "answer_by_code" for step in turn["trace"]) for turn in reports)
    lines = [*header, "", "| Metric | Value |", "|---|---|"]
    lines += [
        f"| Cases passed on every run (pass^k) | {_share(sum(all(g.passed for g in runs) for runs in runs_by_case.values()), len(runs_by_case))} |",
        f"| Runs passed | {_share(sum(g.passed for g in grades), len(grades))} |",
        f"| Routing correct (runs) | {_share(sum(g.checks.get('routing', False) for g in grades), len(grades))} |",
        f"| Number or scope errors (runs with a scope) | {_share(sum(g.numeric_or_scope_error for g in with_scope), len(with_scope))} |",
        f"| Driver correct (investigation runs) | {_share(sum(bool(g.driver_correct) for g in with_driver), len(with_driver))} |",
        f"| Unsupported interpretations (AI judge; answers and unknown claims) | {sum(g.unsupported_interpretations for g in grades)}/{sum(len(g.interpretations) for g in grades)} |",
        f"| Answers that disagree with their evidence (AI judge) | {_share(sum(g.inconsistent for g in grades), sum(g.consistency is not None for g in grades))} |",
        f"| Uncited numbers in hypothesis or unknown claims (code) | {sum(g.uncited_numbers for g in grades)} |",
        f"| Unjudgeable checks (AI judge) | {sum(len(g.unjudgeable) for g in grades)} |",
        f"| Answers written by code (the model gave none, or its answer still failed the checks after its last repair) | {_share(by_code, len(reports))} |",
        f"| Mean completeness | {sum(g.completeness for g in grades) / len(grades):.3f} |",
        f"| Mean tool calls | {sum(g.tool_calls for g in grades) / len(grades):.2f} |",
        f"| Mean model decisions | {sum(g.model_decisions for g in grades) / len(grades):.2f} |",
        f"| Mean seconds per graded turn | {sum(seconds) / len(seconds):.2f} |",
    ]
    lines += ["", "| Case | Type | Passed runs | Failed checks |", "|---|---|---|---|"]
    for case_id, runs in runs_by_case.items():
        kind = next(record["contract"] for record in records if record["case_id"] == case_id)
        failed = sorted({name + (" (unjudgeable)" if name in g.unjudgeable else "")
                         for g in runs for name, ok in g.checks.items() if not ok})
        lines.append(f"| {case_id} | {kind} | {_share(sum(g.passed for g in runs), len(runs))} | {', '.join(failed) or 'none'} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    """Run one system over the chosen split and write `runs.jsonl`, `summary.md` and `answers.md` to a new folder."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--system", choices=("baseline", "agent"), required=True)
    parser.add_argument("--split", choices=("development", "held_out", "all", "final_test", "gaps", "test3"),
                        default="development")
    parser.add_argument("--runs", type=int, help="runs per case; default 1 for baseline, 3 for agent")
    parser.add_argument("--final", action="store_true", help="required for the held-out and final-test splits")
    parser.add_argument("--cases", nargs="*", help="only these case ids")
    args = parser.parse_args()
    if args.split in ("held_out", "final_test", "test3") and not args.final:
        parser.error(f"the {args.split} split runs once; pass --final")

    from dashboard.agent_panel import live_client  # same credentials and model resolution as the dashboard

    if args.system == "baseline":
        client, budgets, cap = FixedQueryClient(), BASELINE_BUDGETS, None
    else:
        client, budgets = live_client(), Budgets()
        cap = budgets.max_tool_calls
    judge_model = judge_client()
    judge = Judge(judge_model)
    runs = args.runs or (1 if args.system == "baseline" else 3)
    cases = load_cases()
    selected = select_cases(cases, args.split, args.cases)

    started = datetime.now()
    out = RESULTS_DIR / f"{started:%Y%m%d-%H%M%S}-{args.system}-{args.split}"
    out.mkdir(parents=True)
    records, grades = [], []
    with (out / "runs.jsonl").open("w") as handle:
        for case in selected:
            for index in range(runs):
                record, grade_ = run_case(case, cases, client, budgets, cap, judge)
                record["run"] = index + 1
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                records.append(record)
                grades.append(grade_)

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    header = [
        f"# {args.system} on {args.split}",
        "",
        f"- Started: {started:%Y-%m-%d %H:%M:%S}",
        f"- Command: `{' '.join(['python -m evaluation.run_eval', *sys.argv[1:]])}`",
        f"- Model: {getattr(client, 'name', '')}; commit {commit} plus uncommitted changes, if any",
        f"- Cases: {len(selected)}; runs per case: {runs}; tool-call cap graded: {cap if cap is not None else 'no'}",
    ]
    if args.system == "agent":
        header.append(
            f"- Model calls: {client.calls}; input tokens {client.input_tokens}; "
            f"output tokens {client.output_tokens}; thinking tokens {client.thinking_tokens}; "
            f"cached input tokens {getattr(client, 'cached_input_tokens', 'not reported')}; "
            f"responses with extra steps after the first (only the first was used) {getattr(client, 'extra_outputs', 'not reported')}"
        )
    header.append(
        f"- AI judge: {judge_model.name}, {JUDGE_VALIDATION}; "
        f"new calls {judge.new_calls} (other verdicts from the cache); "
        f"input tokens {judge_model.input_tokens}; output tokens {judge_model.output_tokens}; "
        f"thinking tokens {judge_model.thinking_tokens}"
    )
    summary = summarize(records, grades, header)
    (out / "summary.md").write_text(summary)
    (out / "answers.md").write_text(answers_table(records, cases, f"Answers: {out.name}"))
    print(summary)
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
