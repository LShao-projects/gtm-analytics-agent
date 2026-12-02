"""Write the dashboard's example replays from recorded evaluation runs.

    .venv/bin/python -m evaluation.build_examples

Each example is a real run of the agent (OpenAI gpt-5.4-mini) that passed its case: the model's decisions are read
back from the run's trace (its reading of the question, each step's tool calls, every answer it wrote) and stored with
the case's page settings in `dashboard/examples.json`, with each answer as the current renderer writes it from those
decisions. The dashboard replays the decisions through the unchanged pipeline, so the tools, checks and rendered answer
are recomputed, and no model is called.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime
from pathlib import Path

from evaluation.run_eval import RESULTS_DIR, load_cases

OUTPUT = Path(__file__).resolve().parents[1] / "dashboard" / "examples.json"
FINAL = "20261130-151737-agent-final_test"
DEVELOPMENT = "20261130-145325-agent-all"

# Three examples per dashboard page: (page, case, run folder).
CHOSEN = (
    ("Executive Overview", "T2-01", FINAL),
    ("Executive Overview", "T2-10", FINAL),
    ("Executive Overview", "T2-05", FINAL),
    ("Acquisition", "T2-09", FINAL),
    ("Acquisition", "D-05", DEVELOPMENT),
    ("Acquisition", "D-10", DEVELOPMENT),
    ("Website Funnel", "T2-04", FINAL),
    ("Website Funnel", "T2-03", FINAL),
    ("Website Funnel", "F-D1", DEVELOPMENT),
    ("Products & Refunds", "D-04", DEVELOPMENT),
    ("Products & Refunds", "H-03", DEVELOPMENT),
    ("Products & Refunds", "T2-02", FINAL),
    ("Data Guide", "T2-12", FINAL),
    ("Data Guide", "T2-06", FINAL),
    ("Data Guide", "T2-07", FINAL),
)
READING_FIELDS = ("question_class", "missing_kind", "missing_item", "focus", "answerable_part", "unanswerable_part",
                  "thought", "asks_change", "revenue_basis")


def decisions(turn: dict) -> list[dict]:
    """The model's decisions in the order the agent asked for them, read back from one turn's trace."""
    reading = turn.get("reading")
    if reading is None:
        reading = {"question_class": turn["question_class"]}
    steps: list[dict] = [{"type": "classify", **{key: reading.get(key) for key in READING_FIELDS if key in reading}}]
    if turn["status"] == "definition":
        return [*steps, {"type": "lookup", "topics": turn["definitions"]}]
    unknown = next((claim["text"] for claim in turn["claims"] if claim["level"] == "unknown"), "")
    current: dict | None = None
    scope_seen = False
    for step in turn["trace"]:
        kind, detail = step["kind"], str(step["detail"])
        if kind == "scope":
            scope_seen = True
            continue
        if not scope_seen:
            continue
        if kind == "thought":
            current = {"type": "tools", "thought": detail, "calls": []}
            steps.append(current)
        elif kind in ("tool_call", "repeated_call") and "added by code" not in detail and current is not None:
            tool, _, arguments = detail.partition(" ")
            current["calls"].append([tool, ast.literal_eval(arguments) if arguments.strip() else {}])
        elif kind == "validation_rejected" and current is not None:
            current.update(type="finish", answer=detail.split(" | answer: ", 1)[1] if " | answer: " in detail else "")
        elif kind == "finish" and current is not None and current["type"] != "finish":
            current.update(type="finish", answer=turn["answer_template"])
    for step in steps:
        if step["type"] == "tools" and not step["calls"]:
            # A finish that code answered by adding the evidence the question needs: the trace keeps no answer for it,
            # so it reuses the final answer.
            step.update(type="finish", answer=turn["answer_template"])
        if step["type"] == "finish":
            step.update(unknown=unknown, stop_reason=turn["stop_reason"] if turn["status"] == "report" else
                        "supported_conclusion")
            step.pop("calls", None)
    return steps


def setup_label(settings: dict | None) -> str:
    """The example's dashboard settings in a few words, so examples with the same question can be told apart."""
    if settings is None:
        return ""
    month = lambda value: datetime.strptime(value, "%Y-%m").strftime("%b %Y")  # noqa: E731
    start, end = settings["current"]
    current = month(end) if start == end else f"{month(start)} to {month(end)}"
    parts = [f"{current}, {settings['compare'].lower()}" if settings["compare"] != "None" else f"{current}, no comparison"]
    parts += [f"{field.replace('_', ' ')}: {', '.join(values)}" for field, values in settings["filters"].items()]
    if settings["basis"] == "Net":
        parts.append("Net")
    return f" ({'; '.join(parts)})"


def example(page: str, case_id: str, folder: str, cases: dict) -> dict:
    """One dashboard example from the case's first passing run in the folder: its turns, settings, label and source."""
    rows = [json.loads(line) for line in (RESULTS_DIR / folder / "runs.jsonl").read_text().splitlines()]
    record = next(row for row in rows if row["case_id"] == case_id and row["grade"]["passed"])
    case = cases[case_id]
    first = cases[case["contract"]["first_turn"]] if case["contract"]["type"] == "follow_up" else None
    turns = [
        {
            "question": turn["question"],
            "decisions": decisions(turn),
            "status": turn["status"],
            "answer": turn["answer"] or turn["refusal"] or "",
        }
        for turn in record["turns"]
    ]
    return {
        "page": page,
        "case_id": case_id,
        "label": (turns[0]["question"] if len(turns) == 1 else f"{turns[0]['question']} → {turns[1]['question']}")
        + setup_label((first or case)["page"]),
        "settings": (first or case)["page"],
        "turns": turns,
        "source": f"evaluation/results/{folder}, run {record['run']}",
    }


def with_rendered_answers(examples: list[dict]) -> list[dict]:
    """Store each turn's answer as the current renderer writes it from the recorded decisions."""
    from dashboard.data import DEFAULT_DATABASE, validate_database
    from dashboard.examples import replay

    metadata = validate_database(DEFAULT_DATABASE)
    for item in examples:
        for turn, (_, result, _) in zip(item["turns"], replay(item, item["page"], DEFAULT_DATABASE, metadata)):
            if result.status != turn["status"]:
                raise ValueError(f"{item['case_id']} replays to {result.status}, recorded {turn['status']}")
            if result.status != "definition":
                turn["answer"] = result.answer or result.refusal or ""
    return examples


def main() -> None:
    """Write every chosen example, with its rendered answers, to `dashboard/examples.json`."""
    cases = load_cases()
    examples = with_rendered_answers([example(page, case_id, folder, cases) for page, case_id, folder in CHOSEN])
    OUTPUT.write_text(json.dumps(examples, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(examples)} examples written to {OUTPUT}")


if __name__ == "__main__":
    main()
