"""Grade one run against its case file.

Checks follow the contract types in `evaluation/gold-set.md`; the trend, breakdown and figure contracts of the G-, T3-
and P- cases are described in `evaluation/README.md`. Code checks every value that can be computed from the run's
structured fields. Model-written text is judged by meaning with the AI judge in `evaluation/judge.py`: whether a
report's answer answers the question, whether a mixed question's answer first says what it can and cannot answer, the
missing item a refusal names, whether an unknown names the cause a mixed question asked about, and whether a
zero-denominator report says the change cannot be decomposed. Two judge results are reported beside the checks: an
unsupported interpretation in the answer or an unknown claim, and an answer that disagrees with its evidence. Uncited
numbers in free-text claims are counted by code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta

from evaluation.judge import (
    ANSWERS,
    CONSISTENT,
    MISSING_ITEM,
    NAMES_CAUSE,
    NOT_DECOMPOSABLE,
    STATES_SCOPE,
    UNSUPPORTED,
    JudgeFn,
    Verdict,
    bullets,
    source,
)
from investigation.facts import FactError, branch_primary
from investigation.orchestrator import FINISH_STOPS, STOP_TEXT, InvestigationResult, describe_evidence
from investigation.validator import _has_uncited_number

BRANCH_TOOLS = {"funnel": "funnel_steps", "refunds": "product_refunds"}
LEGAL_STOPS = FINISH_STOPS | set(STOP_TEXT)
DECISION_STEPS = {"classify", "lookup", "tool_call", "repeated_call", "tool_error", "finish", "validation_rejected"}
TEXT_CHECKS = ("missing_item", "unknown_names_cause", "says_unavailable", "answers_question", "states_scope")
REPORT_CONTRACTS = {"investigation", "mixed_question", "follow_up", "measure_question", "zero_denominator", "trend",
                    "breakdown", "figure"}
# Words that name a decomposition term in an answer.
TERM_WORDS = {"Sessions": ("session", "visit", "traffic"), "Order rate": ("order rate", "conversion"),
              "Gross AOV": ("order value", "aov"), "Recorded-refund impact": ("refund",)}


@dataclass
class Grade:
    """One run's grade: the checks that decide passing, the judge's verdicts, and the measures reported beside them."""

    case_id: str
    checks: dict[str, bool] = field(default_factory=dict)
    judgments: dict[str, Verdict] = field(default_factory=dict)
    uncited_numbers: int = 0
    interpretations: list[tuple[str, Verdict]] = field(default_factory=list)
    consistency: Verdict | None = None
    tool_calls: int = 0
    model_decisions: int = 0

    @property
    def passed(self) -> bool:
        """Whether every check passed."""
        return all(self.checks.values())

    @property
    def unsupported_interpretations(self) -> int:
        """How many of the judged answer and claims the judge failed as unsupported interpretations."""
        return sum(not verdict.passed for _, verdict in self.interpretations)

    @property
    def inconsistent(self) -> bool:
        """Whether the judge found that the answer disagrees with its evidence."""
        return self.consistency is not None and not self.consistency.passed

    @property
    def unjudgeable(self) -> list[str]:
        """The text checks the judge labeled UNJUDGEABLE."""
        return [name for name, verdict in self.judgments.items() if verdict.label == "UNJUDGEABLE"]

    @property
    def completeness(self) -> float:
        """The share of checks passed; 1.0 when there are none."""
        return sum(self.checks.values()) / len(self.checks) if self.checks else 1.0

    @property
    def numeric_or_scope_error(self) -> bool:
        """Whether the scope check or the revenue-change check failed."""
        return not (self.checks.get("scope", True) and self.checks.get("revenue_change", True))

    @property
    def driver_correct(self) -> bool | None:
        """Whether the main driver and the required segments were found; None without a main-driver check."""
        if "primary" not in self.checks:
            return None
        return self.checks["primary"] and self.checks.get("segments", True)


def _months(period) -> list[str] | None:
    if period is None:
        return None
    return [period.start.strftime("%Y-%m"), (period.end - timedelta(days=1)).strftime("%Y-%m")]


def _scope_matches(scope, page: dict) -> bool:
    """Whether the resolved scope is the expected one: the case's own scope when it differs from the page."""
    filters = {key: list(value) for key, value in vars(scope.filters).items() if value is not None}
    return (
        _months(scope.current_period) == page["current"]
        and _months(scope.comparison_period) == page["comparison"]
        and scope.revenue_basis == page["basis"]
        and filters == page["filters"]
    )


def _primary(payload: dict) -> str | None:
    """Largest contribution in the same direction as the observed change."""
    change = payload.get("observed_change") or 0.0
    rows = payload.get("drivers") or payload.get("segments") or []
    values = [
        (row.get("driver") or row.get("segment"), row.get("contribution", row.get("absolute_delta")))
        for row in rows
    ]
    same = [(name, value) for name, value in values if value is not None and value * change > 0]
    return max(same, key=lambda item: abs(item[1]))[0] if same else None


class _Run:
    """Claims joined to the evidence they cite."""

    def __init__(self, result: InvestigationResult) -> None:
        self.result = result
        self.records = {record.evidence_id: record for record in result.evidence}
        self.claims = result.report.claims if result.report else ()

    def cited(self, fact: str, tool: str | None = None):
        """Each claim of this fact with the first record it cites (from `tool` if given) and that record's payload."""
        for claim in self.claims:
            if claim.fact != fact or not claim.evidence_ids:
                continue
            record = self.records.get(claim.evidence_ids[0])
            if record is not None and (tool is None or record.tool_name == tool):
                yield claim, record, record.as_dict()

    def revenue_change(self, expected: float, tolerance: float) -> bool:
        """Whether a cited `revenue_summary` record holds the expected revenue change, within the tolerance."""
        return any(
            payload.get("absolute_change") is not None
            and abs(payload["absolute_change"] - expected) <= tolerance
            for _, _, payload in self.cited("revenue_change", "revenue_summary")
        )

    def primary(self, expected: str) -> bool:
        """Whether a main-contributor claim cites a decomposition whose main contributor is the expected one."""
        return any(
            _primary(payload) == expected
            for _, _, payload in self.cited("primary_contributor", "revenue_decomposition")
        )

    def has_primary(self) -> bool:
        """Whether any claim names a main contributor from a revenue decomposition."""
        return any(True for _ in self.cited("primary_contributor", "revenue_decomposition"))

    def segment(self, dimension: str, segment: str) -> bool:
        """Whether a claim on the dimension's segments names the segment, as a contribution or as the main one."""
        for fact in ("contribution", "primary_contributor"):
            for claim, _, payload in self.cited(fact, "segment_contributions"):
                if payload.get("dimension") != dimension:
                    continue
                named = claim.key if fact == "contribution" else _primary(payload)
                if named == segment:
                    return True
        return False

    def branch(self, tool: str, item: str | None) -> bool:
        """Whether a claim on the branch tool's evidence names the item, as a contribution or as the main row."""
        if any(claim.key == item for claim, _, _ in self.cited("contribution", tool)):
            return True
        for _, record, payload in self.cited("primary_contributor", tool):
            row = branch_primary(record, payload)
            if row is not None and row.label == item:
                return True
        return False


def text_checks(case: dict, result, judge: JudgeFn) -> tuple[dict[str, bool], dict[str, Verdict]]:
    """The contract checks on model-written text, judged by meaning; absent text fails without a judge call."""
    judgments: dict[str, Verdict] = {}

    def judged(name: str, criterion: str, answer: str | None) -> bool:
        """Judge one text check and keep its verdict; missing text fails without a call."""
        if not answer:
            return False
        judgments[name] = judge(criterion, source(criterion, case), answer)
        return judgments[name].passed

    kind = case["contract"]["type"]
    claims = result.report.claims if result.report else ()
    answer = getattr(result, "answer", "")
    checks: dict[str, bool] = {}
    if kind in REPORT_CONTRACTS and answer:
        checks["answers_question"] = judged("answers_question", ANSWERS, answer)
    if kind == "mixed_question":
        checks["states_scope"] = judged("states_scope", STATES_SCOPE, answer)
        unknowns = [claim.text for claim in claims if claim.level == "unknown" and claim.text]
        checks["unknown_names_cause"] = judged("unknown_names_cause", NAMES_CAUSE, bullets(unknowns))
    elif kind == "zero_denominator":
        checks["says_unavailable"] = judged(
            "says_unavailable", NOT_DECOMPOSABLE, bullets([*([answer] if answer else []), *result.sentences])
        )
    elif kind == "refusal":
        checks["missing_item"] = judged("missing_item", MISSING_ITEM, getattr(result, "missing_item", None))
    return checks, judgments


def consistency(case: dict, result, judge: JudgeFn) -> Verdict | None:
    """Whether the written answer agrees with the evidence lines its report rests on."""
    answer = getattr(result, "answer", "")
    if result.report is None or not answer or not result.evidence:
        return None
    return judge(CONSISTENT, source(CONSISTENT, case, tuple(_line(record) for record in result.evidence)), answer)


def _line(record) -> str:
    """The record's evidence line, the same the model reads: its summary and every row with its values."""
    try:
        return describe_evidence(record)
    except (FactError, AttributeError, KeyError, TypeError, ValueError):
        return f"{record.evidence_id} ({record.tool_name}): not renderable"


def interpretations(case: dict, result, judge: JudgeFn) -> tuple[int, list[tuple[str, Verdict]]]:
    """The written answer and each free-text claim: how many claims hold an uncited number (code), and the judge's
    verdict on the answer and on each claim."""
    if result.report is None:
        return 0, []
    uncited, verdicts = 0, []
    answer = getattr(result, "answer", "")
    if answer:
        verdicts.append((answer, judge(UNSUPPORTED, source(UNSUPPORTED, case), answer)))
    for claim in result.report.claims:
        if claim.level not in {"hypothesis", "unknown"} or not claim.text:
            continue
        uncited += _has_uncited_number(claim.text, result.report.scope)
        verdicts.append((claim.text, judge(UNSUPPORTED, source(UNSUPPORTED, case), claim.text)))
    return uncited, verdicts


def _report_checks(case: dict, run: _Run, cap: int | None) -> dict[str, bool]:
    result, expected = run.result, case["expected"]
    checks = {
        "routing": result.status == "report",
        "scope": result.report is not None and _scope_matches(result.report.scope, case.get("scope") or case["page"]),
    }
    if "revenue_change" in expected:
        checks["revenue_change"] = run.revenue_change(expected["revenue_change"], case["tolerance"]["dollars"])
    checks["validator"] = not result.issues
    if cap is not None:
        checks["tool_calls"] = sum(step.kind == "tool_call" for step in result.trace) <= cap
    return checks


def _investigation_checks(case: dict, run: _Run, cap: int | None) -> dict[str, bool]:
    expected = case["expected"]
    checks = _report_checks(case, run, cap)
    checks["primary"] = run.primary(expected["primary_contributor"])
    if expected.get("segments"):
        checks["segments"] = all(
            run.segment(dimension, segment)
            for dimension, segments in expected["segments"].items()
            for segment in segments
        )
    branch = expected.get("expected_branch")
    if branch == "funnel":
        checks["branch"] = run.branch(BRANCH_TOOLS["funnel"], expected["largest_funnel_step"])
    elif branch == "refunds":
        checks["branch"] = run.branch(BRANCH_TOOLS["refunds"], expected["largest_refund_change"]["product"])
    checks["unknown"] = any(claim.level == "unknown" for claim in run.claims)
    checks["stop_reason"] = run.result.stop_reason in LEGAL_STOPS
    return checks


def _follow_up_checks(case: dict, run: _Run, cap: int | None) -> dict[str, bool]:
    expected = case["expected"]
    checks = _report_checks(case, run, cap)
    if case["contract"]["tool"] == "funnel":
        checks.pop("revenue_change")
        checks["tool"] = run.branch(BRANCH_TOOLS["funnel"], expected["largest_funnel_step"])
    else:
        checks["primary"] = run.primary(expected["primary_contributor"])
    return checks


def _named(answer: str, label: str) -> bool:
    return label.casefold() in answer.casefold()


def _trend_checks(case: dict, run: _Run, cap: int | None) -> dict[str, bool]:
    """A question about the page's months: the trend evidence, the asked month named, and what moved most in it."""
    expected, point, answer = case["expected"], case["contract"]["point"], run.result.answer
    checks = _report_checks(case, run, cap)
    checks["trend"] = any(True for _ in run.cited("period_fact", "revenue_trend"))
    if point == "overview":
        checks["month"] = all(_named(answer, expected[name]["month"]) for name in ("peak",))
    else:
        checks["month"] = _named(answer, expected[point]["month"])
    if point in ("rise", "drop") and expected[point]["primary_contributor"]:
        words = TERM_WORDS.get(expected[point]["primary_contributor"], ())
        checks["primary"] = any(word in answer.casefold() for word in words)
    checks["stop_reason"] = run.result.stop_reason in LEGAL_STOPS
    return checks


def _breakdown_checks(case: dict, run: _Run, cap: int | None) -> dict[str, bool]:
    """A question about one period: the breakdown evidence, and the row the question asks about named."""
    contract, expected, answer = case["contract"], case["expected"], run.result.answer
    checks = _report_checks(case, run, cap)
    checks["tool"] = any(
        payload.get("dimension") == contract.get("dimension")
        for _, _, payload in run.cited("period_fact", contract["tool"])
    )
    checks["rows"] = all(_named(answer, row) for row in contract.get("rows") or [expected["top"]])
    checks["stop_reason"] = run.result.stop_reason in LEGAL_STOPS
    return checks


def _figure_checks(case: dict, run: _Run, cap: int | None) -> dict[str, bool]:
    """A question that asks for figures: each one the answer must show, in the dashboard's display, and its first word
    when the question asks yes or no (after an opening that says what can and cannot be answered)."""
    contract, expected, answer = case["contract"], case["expected"], run.result.answer or ""
    checks = _report_checks(case, run, cap)
    checks["figures"] = bool(answer) and all(text in answer for text in expected["required_text"])
    first = contract.get("starts_with") or expected["figures"].get("starts_with")
    if first:
        sentences = re.split(r"(?<=[.!?])\s+", answer.strip())[:2]
        checks["starts_with"] = any(re.match(rf"\W*{first}\b", sentence) for sentence in sentences)
    checks["stop_reason"] = run.result.stop_reason in LEGAL_STOPS
    return checks


def grade(case: dict, result: InvestigationResult, *, judge: JudgeFn, cap: int | None = None) -> Grade:
    """Grade one run. `judge` judges model-written text; `cap` is the tool-call limit for model-driven systems."""
    contract = case["contract"]
    kind = contract["type"]
    run = _Run(result)
    if kind in {"investigation", "mixed_question"}:
        checks = _investigation_checks(case, run, cap)
    elif kind in ("follow_up", "measure_question"):
        checks = _follow_up_checks(case, run, cap)
    elif kind == "zero_denominator":
        checks = _report_checks(case, run, cap)
        checks["no_primary"] = not run.has_primary()
    elif kind == "trend":
        checks = _trend_checks(case, run, cap)
    elif kind == "breakdown":
        checks = _breakdown_checks(case, run, cap)
    elif kind == "figure":
        checks = _figure_checks(case, run, cap)
    elif kind == "data_boundary":
        checks = {
            "routing": result.status == "boundary",
            "reason": result.stop_reason == contract["reason"],
            "no_primary": not run.has_primary(),
        }
    elif kind == "refusal":
        checks = {
            "routing": result.status == "refusal" and result.question_class == contract["result_class"],
            "missing_kind": getattr(result, "missing_kind", None) == contract["missing_kind"],
            "no_facts": not result.evidence,
        }
    elif kind == "definition":
        checks = {
            "routing": result.status == "definition",
            "entries": set(contract["entries"]) <= {definition.topic for definition in result.definitions},
        }
    elif kind == "clarification":
        checks = {
            "routing": result.status == "clarification",
            "field": result.clarification is not None and result.clarification.field == contract["field"],
        }
    else:
        raise ValueError(f"Unknown contract type: {kind}")
    judged, judgments = text_checks(case, result, judge)
    uncited, verdicts = interpretations(case, result, judge)
    return Grade(
        case_id=case["case_id"],
        checks={**checks, **judged},
        judgments=judgments,
        uncited_numbers=uncited,
        interpretations=verdicts,
        consistency=consistency(case, result, judge),
        tool_calls=sum(step.kind == "tool_call" for step in result.trace),
        model_decisions=sum(step.kind in DECISION_STEPS for step in result.trace),
    )
