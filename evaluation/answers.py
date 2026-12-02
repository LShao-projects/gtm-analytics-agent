"""Write a run's answers as one review table: each question beside the complete answer the dashboard would show.

    .venv/bin/python -m evaluation.answers evaluation/results/20261129-125717-agent-development

`run_eval` writes the same table as `answers.md` after every run. One row per case: the first failing run if any
run failed, otherwise run 1, with the share of runs that passed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dashboard.agent_panel import LEVEL_LABELS, evidence_title
from evaluation.build_cases import case_files


def _escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", "<br>")


def _span(months: list[str]) -> str:
    return months[0] if months[0] == months[1] else f"{months[0]} 至 {months[1]}"


def question_cell(case: dict) -> str:
    """The question, plus the page settings or earlier turn it was asked from."""
    lines = [_escape(case["question"])]
    page = case.get("page")
    if page:
        settings = [page["name"]] if page.get("name") else []
        if page.get("current"):
            compared = f"对比 {_span(page['comparison'])}" if page.get("comparison") else "没有选比较期"
            settings += [f"{_span(page['current'])} {compared}", page["basis"]]
            settings += [f"{key.replace('_', ' ')} = {', '.join(values)}" for key, values in page["filters"].items()]
        lines.append(f"（页面设置：{'，'.join(settings)}）")
    if case["contract"]["type"] == "follow_up":
        lines.append(f"（用 Follow up 按钮追问，接在 {case['contract']['first_turn']} 之后）")
    return "<br>".join(lines)


def reply_cell(turn: dict) -> str:
    """A stored turn as the dashboard shows it."""
    status = turn["status"]
    if status == "refusal":
        return _escape(turn["refusal"])
    if status == "boundary":
        return _escape(turn["sentences"][0])
    if status == "definition":
        return "（引用 Data Guide 定义）" + "<br>".join(f"• {_escape(topic)}" for topic in turn["definitions"])
    if status == "clarification":
        return f"（反问，字段 {turn['clarification']}）"
    if status == "failure":
        return f"（没有回答，停止原因 {turn['stop_reason']}）"
    if turn.get("answer"):
        lines = [_escape(turn["answer"])]
        if any(step["kind"] == "answer_by_code" for step in turn["trace"]):
            lines.insert(0, "（这条回答由代码按核对过的事实写出）")
        if turn["evidence"]:
            titles = "；".join(evidence_title(item["id"], item["tool"], item["payload"]) for item in turn["evidence"])
            lines.append(f"（证据：{_escape(titles)}）")
    else:
        lines = []
        for level, heading in LEVEL_LABELS.items():
            sentences = [s for claim, s in zip(turn["claims"], turn["sentences"]) if claim["level"] == level]
            if sentences:
                lines.append(f"*{heading}*")
                lines += [f"• {_escape(sentence)}" for sentence in sentences]
    return "<br>".join(lines)


def answers_table(records: list[dict], cases: dict[str, dict], title: str) -> str:
    by_case: dict[str, list[dict]] = {}
    for record in records:
        by_case.setdefault(record["case_id"], []).append(record)
    lines = [f"# {title}", "", "一行一道题。完整回答按 dashboard 显示的样子列出；一道题跑了几次时，显示第一次没通过的那次，没有就显示第 1 次。", "",
             "| 题目 | 问题 | 完整回答 | 通过 | 没通过的检查 |", "|---|---|---|---|---|"]
    for case_id, runs in by_case.items():
        shown = next((run for run in runs if not run["grade"]["passed"]), runs[0])
        failed = sorted({name for run in runs for name, ok in run["grade"]["checks"].items() if not ok})
        passed = sum(run["grade"]["passed"] for run in runs)
        label = f"{passed}/{len(runs)}" + (f"（显示第 {shown['run']} 次）" if len(runs) > 1 else "")
        lines.append(f"| {case_id} | {question_cell(cases[case_id])} | {reply_cell(shown['turns'][-1])} | {label} | "
                     f"{', '.join(failed) or '无'} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dirs", nargs="+", type=Path, help="result folders holding runs.jsonl")
    args = parser.parse_args()
    cases = {path.stem: json.loads(path.read_text()) for path in case_files()}
    for directory in args.dirs:
        records = [json.loads(line) for line in (directory / "runs.jsonl").read_text().splitlines()]
        (directory / "answers.md").write_text(answers_table(records, cases, f"完整回答：{directory.name}"))
        print(f"Wrote {directory / 'answers.md'}")


if __name__ == "__main__":
    main()
