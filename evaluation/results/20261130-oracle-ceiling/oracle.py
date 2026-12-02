"""Ceiling test: Claude (Opus 5.5) plays the model by hand; the real orchestrator, checks and grader run unchanged.

Pass 1: readings and tool choices written by hand from each question and its page settings; the answer is left to
code. Pass 2 (--answers FILE): the same, with answers written by hand from pass 1's evidence lines.
The judge is replaced by a stand-in that passes every text check and records which ones were asked, so only the
code-graded checks can fail here, and no paid API is called. With --judge the real judge grades the text instead;
oracle_pass2_o3.json is that run, graded by o3. judge_client() takes a model name, so main() must call it with no
argument to reach o3.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the repository root
from evaluation.grader import TEXT_CHECKS, grade  # noqa: E402
from evaluation.judge import Verdict  # noqa: E402
from evaluation.answers import answers_table  # noqa: E402
from evaluation.run_eval import ask, context_for, grade_record, load_cases, select_cases, serialize  # noqa: E402
from investigation.models import Claim  # noqa: E402
from investigation.orchestrator import Budgets, PreviousTurn, describe_evidence  # noqa: E402
from investigation.providers import (  # noqa: E402
    ClassifyDecision as R,
    FinishDecision,
    LookupDecision,
    ToolBatch,
    ToolDecision,
)

DIMENSIONS = ("Traffic source", "Campaign", "Device", "Session type")
BRANCH = {"Order rate": "funnel_steps", "Recorded-refund impact": "product_refunds"}
WHY = "how revenue changed and where the change came from"

# Hand-written reading of each question, from the question and its page settings only (no gold expectations).
READINGS = {
    "D-01": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Gross"),
    "D-02": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-03": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-04": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Net"),
    "D-05": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-06": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-07": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-08": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Gross"),
    "D-09": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Gross"),
    "D-10": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-11": R("unanswerable_from_data", "data", "ad spend"),
    "D-12": R("partially_answerable", "data", "ad spend", "revenue", "how revenue changed in June 2014 and where the change came from",
              "whether cutting ad spend caused the drop"),
    "D-13": R("unsupported_capability", "method", "statistical significance testing"),
    "D-14": R("metric_definition"),
    "D-15": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "D-16": R("unanswerable_from_data", "data", "personal meal records"),
    "D-17": R("unsupported_capability", "method", "creative writing such as poems"),
    "F-D1": R("supported_investigation", focus="order_rate", answerable_part="how the order rate changed and where in the funnel"),
    "F-D2": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Net"),
    "F-H1": R("supported_investigation", focus="order_rate", answerable_part="how the order rate changed and where in the funnel"),
    "H-01": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Gross"),
    "H-02": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "H-03": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "H-04": R("supported_investigation", focus="revenue", answerable_part=WHY),
    "H-05": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Gross"),
    "H-06": R("supported_investigation", focus="revenue", answerable_part=WHY, revenue_basis="Gross"),
    "H-07": R("unanswerable_from_data", "data", "paid search ad spend"),
    "H-08": R("partially_answerable", "data", "holiday promotion records", "revenue",
              "how revenue changed in November 2014 and where the change came from",
              "whether a holiday promotion caused the increase"),
    "H-10": R("unsupported_capability", "method", "translation"),
}
TOPICS = {"D-14": ("Executive Overview / Revenue", "Executive Overview / Net Revenue")}
UNKNOWN = "The data cannot show why customers behaved this way, only which recorded parts of revenue moved."
UNKNOWNS = {
    "D-12": "The store does not record ad spend, so it cannot show whether cutting ad spend caused the drop.",
    "H-08": "The store does not record holiday promotions, so it cannot show whether a promotion caused the increase.",
}
LINE = re.compile(r"^(EV-\d+) \((\w+)(?:, ([^)]+))?\)")


class Oracle:
    """Plays the model for one case: its hand-written reading, rule-based tool choices, then any hand-written answer."""

    name = "oracle:claude-opus-5.5-by-hand"

    def __init__(self, case_id: str, answers: dict[str, str]):
        self.case_id, self.answers = case_id, answers

    def decide(self, view):
        """Returns the reading, the definition lookup, the next tools not yet called, or the finish."""
        reading = READINGS[self.case_id]
        if view.phase == "classify":
            return reading
        if view.phase == "define":
            return LookupDecision(TOPICS[self.case_id])
        called = {(m.group(2), m.group(3)) for m in (LINE.match(line) for line in view.evidence) if m}
        focus = reading.focus or "revenue"
        first = ["revenue_summary", "revenue_decomposition"] if focus == "revenue" else ["revenue_decomposition"]
        need = [ToolDecision(tool) for tool in first if (tool, None) not in called]
        if need:
            return need[0] if len(need) == 1 else ToolBatch(tuple(need), "The change and its parts first.")
        if focus == "revenue":
            segments = [ToolDecision("segment_contributions", {"dimension": d}) for d in DIMENSIONS
                        if ("segment_contributions", d) not in called]
            if segments:
                return ToolBatch(tuple(segments), "Where the change came from, by each breakdown.")
        branch = {"order_rate": "funnel_steps", "refunds": "product_refunds"}.get(focus)
        if focus == "revenue":
            decomposition = next((line for line in view.evidence if "(revenue_decomposition)" in line), "")
            rows = re.findall(r"(Sessions|Order rate|Gross AOV|Recorded-refund impact) [^;]*?contribution ([+-]\$[\d,]+(?:\.\d+)?)",
                              decomposition)
            if rows and "unavailable" not in decomposition:
                dominant = max(rows, key=lambda row: abs(float(row[1].replace("$", "").replace(",", ""))))[0]
                branch = BRANCH.get(dominant)
        if branch and (branch, None) not in called:
            return ToolDecision(branch, {}, "Where in the funnel or which product moved.")
        unknown = UNKNOWNS.get(self.case_id, UNKNOWN)
        return FinishDecision((Claim(unknown, "unknown"),), "supported_conclusion", self.answers.get(self.case_id, ""))


class StandInJudge:
    """Passes every text check and remembers what it was asked; the real judge is o3."""

    def __init__(self):
        self.asked: list[str] = []

    def __call__(self, criterion, source_text, answer):
        self.asked.append(criterion)
        return Verdict("PASS", "", "stand-in")


def main():
    """Runs and grades each case that has a reading, then writes the results (argv[1]) and their answers table."""
    answers_path = sys.argv[sys.argv.index("--answers") + 1] if "--answers" in sys.argv else None
    answers = json.loads(Path(answers_path).read_text()) if answers_path else {}
    cases = load_cases()
    out = {"cases": {}}
    records = []
    real_judge = None
    if "--judge" in sys.argv:
        from evaluation.judge import Judge, judge_client

        real_judge = Judge(judge_client("openai"))
    for case in select_cases(cases, "all"):
        cid, contract = case["case_id"], case["contract"]
        if cid not in READINGS:
            continue  # cases added to development after this test was written
        previous, turns = None, []
        if contract["type"] == "follow_up":
            first = cases[contract["first_turn"]]
            context = context_for(first["page"])  # as evaluation/run_eval.py run_case: both turns use the first page
            first_result, _ = ask(first["question"], context, Oracle(first["case_id"], answers), Budgets())
            previous = PreviousTurn(first["question"], first_result)
            turns.append(("first", first["case_id"], first_result))
        else:
            context = context_for(case["page"])
        result, _ = ask(case["question"], context, Oracle(cid, answers), Budgets(), previous)
        turns.append(("graded", cid, result))
        judge = real_judge or StandInJudge()
        graded = grade(case, result, judge=judge, cap=Budgets().max_tool_calls)
        code_checks = {name: ok for name, ok in graded.checks.items() if name not in TEXT_CHECKS}
        text_checks = sorted({name for name in graded.checks if name in TEXT_CHECKS})
        record = {
            "status": result.status, "stop": result.stop_reason,
            "code_failed": sorted(name for name, ok in code_checks.items() if not ok),
            "text_checks_for_judge": text_checks,
            "answer": result.answer or result.refusal or "", "issues": [i.code for i in result.issues],
            "turns": [],
            "text_failed": {name: {"label": v.label, "quote": v.evidence, "reason": v.reason}
                            for name, v in graded.judgments.items() if not v.passed},
            "consistency": None if graded.consistency is None else {
                "label": graded.consistency.label, "quote": graded.consistency.evidence, "reason": graded.consistency.reason},
            "interpretations_failed": [{"text": text, "quote": v.evidence, "reason": v.reason}
                                       for text, v in graded.interpretations if not v.passed],
            "passed": graded.passed,
        }
        for label, owner, res in turns:
            record["turns"].append({
                "turn": label, "owner": owner, "status": res.status,
                "by_code": any(s.kind == "answer_by_code" for s in res.trace),
                "rejected": [s.detail.split(" | ")[0] for s in res.trace if s.kind == "validation_rejected"],
                "added_by_code": [s.detail for s in res.trace if s.kind == "tool_call" and "added by code" in s.detail],
                "evidence": [describe_evidence(r) for r in res.evidence],
                "answer": res.answer,
            })
        out["cases"][cid] = record
        records.append({
            "case_id": cid, "contract": contract["type"], "run": 1, "grade": grade_record(graded, 0.0),
            "turns": [{"turn": label, "question": (cases[owner]["question"]), **serialize(res, 0.0)}
                      for label, owner, res in turns],
        })
        failed = record["code_failed"] + sorted(record["text_failed"])
        flag = "PASS" if graded.passed else "FAIL " + ",".join(failed)
        if record["consistency"] and record["consistency"]["label"] != "PASS":
            flag += " | consistency " + record["consistency"]["label"]
        if record["interpretations_failed"]:
            flag += f" | interpretations failed {len(record['interpretations_failed'])}"
        by_code = [t["owner"] for t in record["turns"] if t["by_code"]]
        rejected = [(t["owner"], t["rejected"]) for t in record["turns"] if t["rejected"]]
        print(f"{cid:5} {result.status:13} code checks {flag:40} by code: {by_code or '-'} rejected: {rejected or '-'}")
    Path(sys.argv[1]).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    table = Path(sys.argv[1]).with_name(f"answers_{Path(sys.argv[1]).stem}.md")
    title = "Answers: ceiling check (Claude in place of the model" + (", graded by o3)" if real_judge else ", stand-in judge)")
    table.write_text(answers_table(records, cases, title))
    if real_judge is not None:
        client = real_judge.client
        print(f"judge {client.name}: new calls {real_judge.new_calls}; input {client.input_tokens}; "
              f"output {client.output_tokens}; reasoning {client.thinking_tokens}")


if __name__ == "__main__":
    main()
