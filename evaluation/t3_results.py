"""T3's results from its run folders: the main set (T3-*) and the probes (P-*), each reported on its own.

T3 ran in two parts because the OpenAI quota ran out partway (docs/experiments.md E44): the first folder holds the
cases that finished, a later folder the cases whose runs had all failed with a provider error. Each case's runs come
from the one folder where it finished, so every case was answered in one run set.

    .venv/bin/python -m evaluation.t3_results AGENT_DIR [AGENT_DIR ...] --baseline BASELINE_DIR
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASE_DIR = ROOT / "cases"


def _runs(directory: Path) -> dict[str, list[dict]]:
    by_case: dict[str, list[dict]] = {}
    for line in (directory / "runs.jsonl").read_text().splitlines():
        record = json.loads(line)
        by_case.setdefault(record["case_id"], []).append(record)
    return by_case


def _finished(runs: list[dict]) -> bool:
    return all(run["turns"][-1]["stop_reason"] != "provider_error" for run in runs)


def collect(directories: list[Path]) -> dict[str, tuple[str, list[dict]]]:
    """Each case's runs from the first folder where all of them finished, with that folder's name."""
    chosen: dict[str, tuple[str, list[dict]]] = {}
    for directory in directories:
        for case_id, runs in _runs(directory).items():
            if case_id not in chosen and _finished(runs):
                chosen[case_id] = (directory.name, runs)
    return chosen


def _failed(runs: list[dict]) -> str:
    names = sorted({name for run in runs for name, ok in run["grade"]["checks"].items() if not ok})
    return ", ".join(names) or "none"


def table(chosen: dict[str, tuple[str, list[dict]]], baseline: dict[str, list[dict]] | None) -> str:
    """The results in markdown: unfinished cases, then the main set and the probes, each with totals and case rows."""
    cases = {path.stem: json.loads(path.read_text()) for path in CASE_DIR.glob("*.json")}
    missing = sorted(case_id for case_id, case in cases.items() if case["split"] == "test3" and case_id not in chosen)
    lines = ["# T3 results", ""]
    if missing:
        lines += [f"Not finished yet: {', '.join(missing)}.", ""]
    for part, prefix in (("Main set", "T3-"), ("Probes", "P-")):
        ids = sorted(case_id for case_id in chosen if case_id.startswith(prefix))
        if not ids:
            continue
        every = sum(all(run["grade"]["passed"] for run in chosen[case_id][1]) for case_id in ids)
        runs = [run for case_id in ids for run in chosen[case_id][1]]
        line = f"**{part}:** {every}/{len(ids)} cases passed on every run; {sum(r['grade']['passed'] for r in runs)}/{len(runs)} runs"
        if baseline:
            base = [case_id for case_id in ids if case_id in baseline]
            line += (f"; baseline {sum(baseline[case_id][0]['grade']['passed'] for case_id in base)}/{len(base)} cases "
                     "(one run each)")
        lines += [line + ".", "", "| Case | Type | Agent runs passed | Agent failed checks | Baseline | Run folder |",
                  "|---|---|---|---|---|---|"]
        for case_id in ids:
            folder, case_runs = chosen[case_id]
            base = ""
            if baseline and case_id in baseline:
                base_run = baseline[case_id][0]
                base = "PASS" if base_run["grade"]["passed"] else f"FAIL ({_failed(baseline[case_id])})"
            lines.append(f"| {case_id} | {cases[case_id]['contract']['type']} | "
                         f"{sum(run['grade']['passed'] for run in case_runs)}/{len(case_runs)} | {_failed(case_runs)} | "
                         f"{base} | `{folder}` |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    """Join the agent folders, add the baseline when one is given, and write and print the results table."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dirs", nargs="+", type=Path, help="agent result folders, first run first")
    parser.add_argument("--baseline", type=Path, help="the baseline's result folder")
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "t3-results.md")
    args = parser.parse_args()
    baseline = _runs(args.baseline) if args.baseline else None
    text = table(collect(args.dirs), baseline)
    args.out.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
