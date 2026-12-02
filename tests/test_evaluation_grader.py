"""The grader passes reference runs built from the frozen cases and fails each kind of wrong run."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from dashboard.models import DatePeriod, FilterSpec
from evaluation.grader import BRANCH_TOOLS, grade, interpretations
from evaluation.judge import CONSISTENT, MISSING_ITEM, NAMES_CAUSE, NOT_DECOMPOSABLE, UNSUPPORTED, Verdict
from investigation.definitions import lookup
from investigation.evidence import EvidenceRegistry
from investigation.models import Claim, InvestigationReport, ResolvedScope
from investigation.orchestrator import InvestigationResult, TraceStep

CASE_DIR = Path(__file__).parents[1] / "evaluation/cases"
UNKNOWN = "The data has no ad spend records, so why revenue changed is unknown."


class FakeJudge:
    """The given label (FAIL by default) for an answer with any listed text, PASS otherwise; records every call."""

    def __init__(self, *failing: str, label: str = "FAIL") -> None:
        self.failing, self.label = failing, label
        self.calls: list[tuple[str, str, str]] = []

    def __call__(self, criterion: str, source_text: str, answer: str) -> Verdict:
        self.calls.append((criterion, source_text, answer))
        return Verdict(self.label if any(text in answer for text in self.failing) else "PASS", answer, "fake")

    def asked(self, criterion: str) -> list[tuple[str, str]]:
        return [(source_text, answer) for name, source_text, answer in self.calls if name == criterion]


def case(case_id: str) -> dict:
    return json.loads((CASE_DIR / f"{case_id}.json").read_text())


def scope_for(page: dict, *, basis: str | None = None, comparison: list[str] | None = None) -> ResolvedScope:
    basis = basis or page["basis"]
    return ResolvedScope(
        question="q",
        current_period=DatePeriod.from_months(*page["current"]),
        comparison_period=DatePeriod.from_months(*(comparison or page["comparison"])),
        filters=FilterSpec(**{key: tuple(values) for key, values in page["filters"].items()}),
        revenue_basis=basis,
        metric="net_revenue" if basis == "Net" else "gross_revenue",
        requires_comparison=True,
        revenue_basis_source="dashboard",
        current_period_source="dashboard",
        comparison_period_source="dashboard",
    )


def reference_run(
    record: dict,
    *,
    scope: ResolvedScope | None = None,
    change_offset: float = 0.0,
    swap_primary: bool = False,
    drop_segments: bool = False,
    drop_branch: bool = False,
    unknown: str | None = UNKNOWN,
    tool_steps: int | None = None,
    answer: str = "Revenue moved mostly because of one measure [EV-001].",
) -> InvestigationResult:
    """A report whose claims cite evidence holding the frozen expected values."""
    expected = record["expected"]
    scope = scope or scope_for(record["page"])
    registry = EvidenceRegistry()
    change = expected["revenue_change"]
    summary = registry.register("revenue_summary", scope, {"absolute_change": change + change_offset})
    claims = [Claim("", "verified_fact", (summary.evidence_id,), "revenue_change")]
    if expected.get("decomposition"):
        drivers = dict(expected["decomposition"])
        if swap_primary:
            primary = expected["primary_contributor"]
            other = next(name for name, value in drivers.items() if name != primary and value * change > 0)
            drivers[other] = drivers[primary] * 2
        record_ = registry.register(
            "revenue_decomposition",
            scope,
            {"observed_change": change, "drivers": [{"driver": k, "contribution": v} for k, v in drivers.items()]},
        )
        claims.append(Claim("", "observed_contribution", (record_.evidence_id,), "primary_contributor"))
    if not drop_segments:
        for dimension, segments in expected.get("segments", {}).items():
            rows = [{"segment": name, "absolute_delta": delta} for name, delta in segments.items()]
            record_ = registry.register(
                "segment_contributions", scope, {"dimension": dimension, "observed_change": change, "segments": rows}
            )
            claims += [Claim("", "observed_contribution", (record_.evidence_id,), "contribution", name) for name in segments]
    branch = expected.get("expected_branch") or (record["contract"].get("tool") if record["contract"].get("tool") == "funnel" else None)
    if branch and not drop_branch:
        item = expected["largest_funnel_step"] if branch == "funnel" else expected["largest_refund_change"]["product"]
        record_ = registry.register(BRANCH_TOOLS[branch], scope, {"item": item})
        claims.append(Claim("", "observed_contribution", (record_.evidence_id,), "contribution", item))
    if unknown:
        claims.append(Claim(unknown, "unknown"))
    steps = len(registry.records) if tool_steps is None else tool_steps
    return InvestigationResult(
        "report",
        "supported_conclusion",
        "supported_investigation",
        tuple(TraceStep(index + 1, "tool_call", "call") for index in range(steps)),
        registry.records,
        report=InvestigationReport(scope, tuple(claims), "supported_conclusion"),
        answer=answer,
    )


@pytest.mark.parametrize("case_id", ["D-01", "D-02", "D-04", "D-05", "D-12", "H-03", "H-05", "F-D1", "F-D2", "F-H1"])
def test_reference_runs_pass_every_check(case_id):
    grade_ = grade(case(case_id), reference_run(case(case_id)), judge=FakeJudge())
    assert grade_.passed, grade_.checks


@pytest.mark.parametrize(
    ("case_id", "change", "failing"),
    [
        ("D-01", {"swap_primary": True}, "primary"),
        ("D-01", {"drop_segments": True}, "segments"),
        ("D-01", {"drop_branch": True}, "branch"),
        ("D-01", {"change_offset": 1.0}, "revenue_change"),
        ("D-01", {"unknown": None}, "unknown"),
        ("D-04", {"drop_branch": True}, "branch"),
        ("D-12", {"unknown": None}, "unknown_names_cause"),
        ("F-D1", {"drop_branch": True}, "tool"),
    ],
)
def test_each_wrong_run_fails_its_check(case_id, change, failing):
    grade_ = grade(case(case_id), reference_run(case(case_id), **change), judge=FakeJudge())
    assert grade_.checks[failing] is False
    assert not grade_.passed


def test_mixed_question_asks_the_judge_about_the_unknowns_with_the_card_as_reference():
    d12 = case("D-12")
    judge = FakeJudge("cannot explain")
    failed = grade(d12, reference_run(d12, unknown="The data cannot explain this change."), judge=judge)
    [(source_text, answer)] = judge.asked(NAMES_CAUSE)
    assert answer == "- The data cannot explain this change."
    assert d12["question"] in source_text and "cannot tell whether cutting ads caused the drop" in source_text
    assert "Keywords" not in source_text
    assert failed.checks["unknown_names_cause"] is False
    assert failed.judgments["unknown_names_cause"].label == "FAIL"


def test_a_wrong_period_or_basis_fails_the_scope_check():
    d01, fd2 = case("D-01"), case("F-D2")
    wrong_period = reference_run(d01, scope=scope_for(d01["page"], comparison=["2013-06", "2013-06"]))
    wrong_basis = reference_run(fd2, scope=scope_for(fd2["page"], basis="Gross"))
    assert grade(d01, wrong_period, judge=FakeJudge()).checks["scope"] is False
    assert grade(fd2, wrong_basis, judge=FakeJudge()).checks["scope"] is False


def test_tool_call_cap_applies_only_when_given():
    d01 = case("D-01")
    run = reference_run(d01, tool_steps=9)
    assert grade(d01, run, judge=FakeJudge(), cap=8).checks["tool_calls"] is False
    assert "tool_calls" not in grade(d01, run, judge=FakeJudge()).checks


def _plain(**fields) -> SimpleNamespace:
    base = dict(status="refusal", stop_reason="", question_class=None, evidence=(), report=None,
                trace=(), sentences=(), definitions=(), clarification=None)
    return SimpleNamespace(**{**base, **fields})


def test_refusal_needs_the_class_and_a_missing_item_the_judge_accepts():
    d11 = case("D-11")
    judge = FakeJudge("ROAS")
    unnamed = _plain(question_class="unanswerable_from_data")
    complete = _plain(question_class="unanswerable_from_data", missing_kind="data", missing_item="advertising expenditure")
    figure_only = _plain(question_class="unanswerable_from_data", missing_kind="data", missing_item="ROAS")
    wrong_class = _plain(question_class="unsupported_capability", missing_kind="data", missing_item="ad spend")
    assert {name for name, ok in grade(d11, unnamed, judge=judge).checks.items() if not ok} == {"missing_kind", "missing_item"}
    assert judge.calls == []
    assert grade(d11, complete, judge=judge).passed
    assert grade(d11, figure_only, judge=judge).checks["missing_item"] is False
    assert grade(d11, wrong_class, judge=judge).checks["routing"] is False
    source_text, answer = judge.asked(MISSING_ITEM)[0]
    assert answer == "advertising expenditure"
    assert "name the missing data: advertising spend" in source_text and "Keywords" not in source_text


def test_an_unjudgeable_check_fails_and_is_listed():
    refusal = _plain(question_class="unanswerable_from_data", missing_kind="data", missing_item="something")
    grade_ = grade(case("D-11"), refusal, judge=FakeJudge("something", label="UNJUDGEABLE"))
    assert grade_.checks["missing_item"] is False
    assert grade_.unjudgeable == ["missing_item"]


def test_boundary_definition_and_clarification_contracts():
    judge = FakeJudge()
    boundary = _plain(status="boundary", stop_reason="out_of_range")
    assert grade(case("D-08"), boundary, judge=judge).passed
    report = _plain(status="report", stop_reason="supported_conclusion")
    assert grade(case("D-08"), report, judge=judge).checks["routing"] is False

    both, _ = lookup(("Executive Overview / Revenue", "Executive Overview / Net Revenue"))
    one, _ = lookup(("Executive Overview / Revenue",))
    assert grade(case("D-14"), _plain(status="definition", definitions=both), judge=judge).passed
    assert grade(case("D-14"), _plain(status="definition", definitions=one), judge=judge).checks["entries"] is False

    asked = _plain(status="clarification", clarification=SimpleNamespace(field="comparison_period"))
    assert grade(case("D-15"), asked, judge=judge).passed
    assert judge.calls == []


def test_zero_denominator_needs_no_primary_and_a_sentence_the_judge_accepts():
    d10 = case("D-10")
    scope = scope_for(d10["page"])
    registry = EvidenceRegistry()
    summary = registry.register("revenue_summary", scope, {"absolute_change": d10["expected"]["revenue_change"]})
    thirds = registry.register(
        "revenue_decomposition",
        scope,
        {"observed_change": 1193.76, "drivers": [{"driver": "Sessions", "contribution": 397.92}]},
    )
    revenue = Claim("", "verified_fact", (summary.evidence_id,), "revenue_change")
    primary = Claim("", "observed_contribution", (thirds.evidence_id,), "primary_contributor")
    sentence = ("A split into sessions, order rate and order value is not possible without prior sessions.",)

    def run(claims, sentences):
        return InvestigationResult("report", "supported_conclusion", "supported_investigation", (), registry.records,
                                   report=InvestigationReport(scope, claims, "supported_conclusion"), sentences=sentences)

    judge = FakeJudge("relative change unavailable")
    assert grade(d10, run((revenue,), sentence), judge=judge).passed
    assert judge.asked(NOT_DECOMPOSABLE)[0][1] == f"- {sentence[0]}"
    assert grade(d10, run((revenue, primary), sentence), judge=judge).checks["no_primary"] is False
    assert grade(d10, run((revenue,), ()), judge=judge).checks["says_unavailable"] is False
    relative_only = ("Gross revenue rose by $1,193.76 (relative change unavailable).",)
    assert grade(d10, run((revenue,), relative_only), judge=judge).checks["says_unavailable"] is False


def test_each_hypothesis_or_unknown_is_judged_and_uncited_numbers_are_counted_by_code():
    d01 = case("D-01")
    scope = scope_for(d01["page"])
    texts = ("Fewer ad clicks caused the drop.", "Revenue may have fallen 12% in June 2014.",
             "The dataset does not record the reasons for product refunds.")
    claims = (Claim("", "verified_fact", ("E1",), "revenue_change"), Claim(texts[0], "hypothesis"),
              Claim(texts[1], "hypothesis"), Claim(texts[2], "unknown"))
    run = InvestigationResult("report", "supported_conclusion", "supported_investigation", (), (),
                              report=InvestigationReport(scope, claims, "supported_conclusion"))
    judge = FakeJudge("caused the drop")
    uncited, verdicts = interpretations(d01, run, judge)
    assert uncited == 1
    assert [text for text, _ in verdicts] == list(texts)
    assert [verdict.label for _, verdict in verdicts] == ["FAIL", "PASS", "PASS"]
    assert {source_text for source_text, _ in judge.asked(UNSUPPORTED)} == {f"Question: {d01['question']}"}


def test_report_answers_are_judged_for_answering_the_question_and_for_agreeing_with_the_evidence():
    d01, d12 = case("D-01"), case("D-12")
    judge = FakeJudge("wrong period")
    plain = grade(d01, reference_run(d01), judge=judge)
    off_topic = grade(d01, reference_run(d01, answer="Sessions grew in the wrong period."), judge=judge)
    mixed = grade(d12, reference_run(d12, answer="I can show the change but not the ad spend effect."), judge=judge)

    assert plain.checks["answers_question"] and plain.consistency.passed and not plain.inconsistent
    assert off_topic.checks["answers_question"] is False and off_topic.inconsistent
    assert "states_scope" in mixed.checks and "states_scope" not in plain.checks
    consistency_source = next(source for criterion, source, _ in judge.calls if criterion == CONSISTENT)
    assert "Evidence:\n- EV-001 (revenue_summary)" in consistency_source
    assert [answer for answer, _ in plain.interpretations][0] == "Revenue moved mostly because of one measure [EV-001]."


def _one_period_result(record: dict, answer: str, status: str = "report") -> InvestigationResult:
    page = record["page"]
    scope = ResolvedScope(
        question="q", current_period=DatePeriod.from_months(*page["current"]), comparison_period=None,
        filters=FilterSpec(**{key: tuple(values) for key, values in page["filters"].items()}),
        revenue_basis=page["basis"], metric="gross_revenue", requires_comparison=False,
        revenue_basis_source="dashboard", current_period_source="dashboard", comparison_period_source=None,
    )
    report = InvestigationReport(scope, (Claim("The data cannot show why.", "unknown"),), "supported_conclusion", answer)
    return InvestigationResult(status, "supported_conclusion", "supported_investigation", (), (), report=report,
                               answer=answer)


def test_a_figure_question_passes_only_when_the_answer_shows_every_figure_it_asks_for():
    record = case("T3-11")
    share = record["expected"]["required_text"][0]

    shown = grade(record, _one_period_result(record, f"Paid Search brought {share} of sessions [EV-001]."),
                  judge=FakeJudge())
    assert shown.checks["figures"] and shown.checks["scope"] and shown.passed
    missing = grade(record, _one_period_result(record, "Paid Search brought most sessions [EV-001]."), judge=FakeJudge())
    assert not missing.checks["figures"] and not missing.passed


def test_a_yes_or_no_figure_question_checks_its_first_word_even_after_the_opening():
    record = case("P-05")
    value = record["expected"]["required_text"][0]
    word = record["expected"]["figures"]["starts_with"]
    other = "Yes" if word == "No" else "No"

    right = grade(record, _one_period_result(record, f"{word}: revenue per session was {value} [EV-001]."),
                  judge=FakeJudge())
    opened = grade(record, _one_period_result(
        record, f"I can show revenue per session, but not why. {word}: it was {value} [EV-001]."), judge=FakeJudge())
    wrong = grade(record, _one_period_result(record, f"{other}: revenue per session was {value} [EV-001]."),
                  judge=FakeJudge())
    assert right.checks["starts_with"] and opened.checks["starts_with"] and not wrong.checks["starts_with"]
