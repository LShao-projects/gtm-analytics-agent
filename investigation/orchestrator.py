"""Bounded single-agent loop in the ReAct style: a thought before every step.

Read the question first (its class, the measure it asks about, whether it asks about a change, the revenue basis it
names, and what can and cannot be answered). Then refuse, quote Data Guide definitions, or resolve scope from that
reading, the page's settings and the months, quarters and years the question names (June 2014, 2014-06, Q1 2014,
2013). A scope that still misses something or is unclear gets a clarifying question, and one outside the data's
coverage stops at that boundary; otherwise run a bounded loop of thought and tool calls (one step may list several
calls). Code overrides the reading in a few cases: from words in the question it refuses a what-if question or one
about a page control the tools cannot apply, and asks for months instead of refusing a question that counts back in
time (last week); it also checks a refusal that blames a period against the data's coverage. Before a finish is
accepted, code adds any evidence the question's focus still needs and asks the model to finish again with it. The
model writes a short answer, whose numbers code fills in from the evidence, and one sentence on what the data cannot
show; code records the facts behind the answer from the evidence, checks the answer's structure, and stops with an
explicit stop reason.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
import re
import time
from typing import Callable, Literal

from investigation.definitions import Definition, lookup, topic_labels
from investigation.evidence import EvidenceRecord
from investigation.facts import (
    OVERALL,
    REFERENCE,
    SUMMARY_MEASURES,
    UNAVAILABLE_DECOMPOSITION,
    FactError,
    answer_sentences,
    calculation_line,
    cite,
    evidence_rows,
    number_text,
    closing_sentence,
    compose_answer,
    offsetting_contributor,
    PERIOD_TOOLS,
    period_keys,
    render_answer,
    render_claim,
    render_fact,
    one_sentence_per_item,
    share_text,
    tidy_references,
)
from investigation.models import (
    Claim,
    ClarificationRequest,
    DashboardContext,
    InvestigationReport,
    ResolvedScope,
)
from investigation.context import (
    TIME_CLARIFICATION, boundary_reason, boundary_sentence, counts_back, names_a_period, resolve_scope, without_dates,
)
from investigation.providers import (
    FOCUSES,
    ClassifyDecision,
    FinishDecision,
    LookupDecision,
    ModelClient,
    ModelView,
    ProviderError,
    ToolBatch,
    ToolDecision,
)
from investigation.tools import (
    CALCULATE,
    SUPPORTED_SEGMENT_DIMENSIONS,
    InvestigationTools,
    ToolInputError,
    UnsupportedToolError,
)
from investigation.validator import (
    SHAPE_CODES, ValidationIssue, answer_issues, leads_with_a_value, validate_report,
)


# What the agent supports, kept in the structured refusal result; the answer itself does not list it.
SUPPORTED_ITEMS = (
    "explain a Gross or Net revenue change between two periods: how much revenue, sessions, order rate, "
    "average order value or refunds moved, how much came from sessions, order rate and average order value "
    "(plus recorded refunds for Net), which "
    f"{', '.join(SUPPORTED_SEGMENT_DIMENSIONS[:-1])} or {SUPPORTED_SEGMENT_DIMENSIONS[-1]} it came from, and which "
    "funnel step or product's refunds moved most",
    "read the trend across the page's months: where revenue started, ended and peaked, and which month rose or fell "
    "most and why",
    "break one period down: revenue, sessions, orders and order rate by segment, sessions lost at each funnel step, "
    "and recorded refunds by product",
    "quote the Data Guide definition of a dashboard metric, traffic source, campaign or table",
)
DEFINITION_MISS_REASON = "The Data Guide has no definition for that."
DEFINITION_ITEMS = (
    "the metrics on each dashboard page",
    "the derived traffic-source and campaign labels",
    "the six source tables",
)
DEFINITION_MISS = (
    f"{DEFINITION_MISS_REASON} It defines the metrics on each dashboard page, "
    "the derived traffic-source and campaign labels, and the six source tables. "
    "Ask about one of those, or ask me to investigate a month-over-month revenue change."
)
REFUSAL_KINDS = {"unanswerable_from_data": "data", "unsupported_capability": "method"}
PARTIAL = "partially_answerable"
INVESTIGATION_CLASSES = frozenset({"supported_investigation", PARTIAL})
REFUSAL_TEXT = {
    "data": "This question needs {}, which the dashboard data does not contain, so I cannot answer this question.",
    "method": "This question needs {}, which the investigation tools cannot do, so I cannot answer this question.",
}
# What a finished investigation found it cannot give: said first, before what the evidence does show, or alone.
NOT_AVAILABLE_TEXT = "The investigation tools do not give {}."
NOT_AVAILABLE_REFUSAL = "The investigation tools do not give {}, so I cannot answer this question."
# Words that refer to what the reader selected on the page ("this billing path", "the selected product").
_SELECTION = re.compile(r"\b(?:this|that|these|selected|chosen|current)\s+(?:\w+\s+){0,2}"
                        r"(?:page|path|product|role|items?|size|landing|billing|cohort)", re.IGNORECASE)
# A question about what would have happened under other conditions, in English or Chinese: the \u escapes match the
# Chinese for "suppose", and "if" followed by "would" with no ASCII or full-width question mark between them.
_COUNTERFACTUAL = re.compile(
    r"\bwould\b[^?.]*\bhave\s+been\b|\bwould\s+(?:revenue|sales|it|orders|sessions|conversion)\s+have\b"
    r"|\bwhat\s+if\b|\u5047\u5982|\u5982\u679c[^?\uff1f]*\u4f1a",
    re.IGNORECASE,
)
# Words in a stated missing item that mean the missing thing is a period's data, which code checks against coverage.
_PERIOD_WORDS = re.compile(
    r"\b(?:compar\w*|period|month|earlier|previous|prior|before|baseline|january|february|march|april|may|june|july|"
    r"august|september|october|november|december|20\d\d)\b", re.IGNORECASE)
UNAPPLIED_TEXT = (
    "This question is about the page's {} selection ({}), which the investigation tools cannot apply, so I cannot "
    "answer this question."
)
# Words that show a question is about a page control the tools cannot apply, by the control's label.
UNAPPLIED_WORDS = {
    "Landing page": r"landing[- ]page|\blander",
    "Product-detail page": r"product[- ]detail|product page|detail page",
    "Billing path": r"\bbilling",
    "Product": r"\b(?:selected|this|that|chosen) product\b",
    "Item role": r"item role|\badd-?ons?\b|primary (?:item|product)|cross-sell",
    "Order size": r"order size|multi-item|single-item",
}
STOP_TEXT = {
    "timeout": "The investigation reached its time limit.",
    "tool_budget_reached": "The investigation reached its tool-call limit.",
    "diminishing_information": "Further steps were adding no new evidence.",
}
ALLOWED_LEVELS = frozenset({"verified_fact", "observed_contribution", "unknown"})
FINISH_STOPS = frozenset(
    {"supported_conclusion", "minimum_sufficient_answer", "data_boundary"}
)
# A revenue question is answered across these segment dimensions; code calls any the model skipped.
REVENUE_DIMENSIONS = ("Traffic source", "Campaign", "Device", "Session type")
# In a partly answerable answer the model writes only the facts; code adds what it can and cannot answer before them
# and the limit after them, so the whole answer stays at four sentences.
PARTIAL_FACT_SENTENCES = 2
PARTIAL_FACT_WORDS = 70
RECORDED_TOOLS = ("revenue_decomposition", "segment_contributions", "funnel_steps", "product_refunds")
# A revenue question follows the decomposition term that moved most into its branch; a question about the order rate
# or refunds needs that branch itself.
BRANCH_FOR_TERM = {"Order rate": "funnel_steps", "Recorded-refund impact": "product_refunds"}
FOCUS_BRANCH = {"order_rate": "funnel_steps", "refunds": "product_refunds"}


@dataclass(frozen=True)
class Budgets:
    """The limits on one run: tool calls, repeated calls, steps without new evidence, loop iterations, wall time in
    seconds, repairs after a rejected model step, and calculations."""

    max_tool_calls: int = 8
    max_repeated_calls: int = 1
    max_no_new_evidence: int = 2
    max_iterations: int = 12
    max_seconds: float = 90.0
    max_repairs: int = 2
    # Calculations read only evidence already gathered, so they have their own budget beside the tool calls.
    max_calculations: int = 6


@dataclass(frozen=True)
class PreviousTurn:
    """The earlier question and answer that a follow-up continues."""

    question: str
    result: "InvestigationResult"

    def summary(self) -> str:
        """The earlier question and its code-rendered facts; model-written text is left out."""
        report = self.result.report
        facts = [
            sentence
            for claim, sentence in zip(report.claims if report else (), self.result.sentences)
            if claim.fact
        ]
        return f"Earlier question: {self.question} Earlier findings: {' '.join(facts) or 'none'}"


@dataclass(frozen=True)
class TraceStep:
    """One step of the run's trace: its number, kind and detail, the evidence it returned and whether that evidence
    was new, and the seconds since the run began."""

    index: int
    kind: str
    detail: str
    evidence_id: str | None = None
    new_evidence: bool | None = None
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class InvestigationResult:
    """The outcome of one run: its status, stop reason, question class, trace and evidence, and what it ends with (a
    report and its answer, definitions, a clarifying question, a refusal, a boundary sentence or a failure's issues)."""

    status: Literal["report", "definition", "clarification", "refusal", "boundary", "failure"]
    stop_reason: str
    question_class: str | None
    trace: tuple[TraceStep, ...]
    evidence: tuple[EvidenceRecord, ...] = ()
    report: InvestigationReport | None = None
    sentences: tuple[str, ...] = ()
    clarification: ClarificationRequest | None = None
    refusal: str | None = None
    refusal_reason: str | None = None
    refusal_scope: tuple[str, ...] = ()
    missing_kind: str | None = None
    missing_item: str | None = None
    issues: tuple[ValidationIssue, ...] = ()
    model: str = ""
    definitions: tuple[Definition, ...] = ()
    answer: str = ""
    reading: ClassifyDecision | None = None


def trace_to_json(result: InvestigationResult) -> str:
    """The result's model, status, stop reason, question class, answer, trace steps and issues as indented JSON."""
    return json.dumps(
        {
            "model": result.model,
            "status": result.status,
            "stop_reason": result.stop_reason,
            "question_class": result.question_class,
            "answer": result.answer,
            "trace": [step.__dict__ for step in result.trace],
            "issues": [issue.__dict__ for issue in result.issues],
        },
        ensure_ascii=False,
        indent=1,
    )


def _scope_summary(scope: ResolvedScope) -> str:
    comparison = scope.comparison_period.label if scope.comparison_period else "none"
    active = [
        f"{name}={values}"
        for name, values in vars(scope.filters).items()
        if values is not None
    ]
    return (
        f"{scope.revenue_basis} revenue, current {scope.current_period.label}, "
        f"comparison {comparison}, filters {', '.join(active) or 'none'}"
        + (f". Note for the reader, shown under your answer: {scope.note}" if scope.note else "")
    )


def _page_summary(context: DashboardContext | None) -> str:
    """The page's period, comparison and filters, so the reading of a question knows what the tools will read."""
    if context is None or context.current_period is None:
        return ""
    comparison = context.comparison_period.label if context.comparison_period else "none"
    active = [f"{name}={', '.join(values)}" for name, values in vars(context.filters).items() if values is not None]
    return (f"current {context.current_period.label}, comparison {comparison}, "
            f"filters {'; '.join(active) or 'none'}")


def describe_evidence(record: EvidenceRecord) -> str:
    """One evidence line, as the model and the consistency judge read it: the primary fact, every row with its values
    (both periods for a change tool, one period for a trend or one-period breakdown), the labels to cite, and, for a
    change tool, the rows' shares of the change and the row that moved most against it. The summary gives its measures
    instead of rows, a calculation its formula and result, and an unavailable record why the change cannot be
    decomposed."""
    payload = record.as_dict()
    if payload.get("available") is False:
        return f"{record.evidence_id} ({record.tool_name}): unavailable. {UNAVAILABLE_DECOMPOSITION} Keys: none."
    if record.tool_name == "calculate":
        return f"{record.evidence_id} (calculate): {calculation_line(payload)}. Cite it as {{{record.evidence_id}:value}}."
    if record.tool_name == "revenue_summary":
        claim = Claim("", "verified_fact", (record.evidence_id,), "revenue_change")
        return f"{record.evidence_id} (revenue_summary): {render_fact(claim, record)}{_summary_measures(payload)}"
    if record.tool_name in PERIOD_TOOLS:
        claim = Claim("", "verified_fact", (record.evidence_id,), "period_fact")
        dimension = f", {payload['dimension']}" if "dimension" in payload else ""
        return (f"{record.evidence_id} ({record.tool_name}{dimension}): {render_fact(claim, record)} "
                f"Rows: {'; '.join(evidence_rows(record))}. {period_keys(record)}")
    claim = Claim("", "observed_contribution", (record.evidence_id,), "primary_contributor")
    rows = [row for name in ("drivers", "segments", "steps", "products") for row in payload.get(name) or ()]
    keys = ", ".join(
        str(row.get("driver") or row.get("segment") or row.get("transition") or row.get("product")) for row in rows
    )
    dimension = f", {payload['dimension']}" if "dimension" in payload else ""
    shares = share_text(record)
    against = offsetting_contributor(record)
    offset = f" Moved against the change: {against}." if against else ""
    overall = ""
    if record.tool_name == "funnel_steps":
        overall = (f" Overall observed conversion (landing to thank-you page) from "
                   f"{number_text(payload.get('total_comparison'), 'percent')} to "
                   f"{number_text(payload.get('total_current'), 'percent')}: cite {{{record.evidence_id}:{OVERALL}:from}}, "
                   f"{{{record.evidence_id}:{OVERALL}:to}} and its change {{{record.evidence_id}:{OVERALL}}}.")
        keys = f"{keys}, {OVERALL}"
    return (
        f"{record.evidence_id} ({record.tool_name}{dimension}): {render_fact(claim, record)} "
        f"Rows: {'; '.join(evidence_rows(record))}. Keys: {keys}.{f' {shares}' if shares else ''}{offset}{overall}"
    )


def _summary_measures(payload) -> str:
    """The summary's measures in each period, as the Executive Overview cards show them, and how to cite them."""
    current, earlier = payload.get("current") or {}, payload.get("comparison") or {}
    if current.get("sessions") is None:
        return ""
    values = "; ".join(
        f"{words} {f'{number_text(earlier.get(key), fmt)} to ' if earlier else ''}{number_text(current.get(key), fmt)}"
        for key, fmt, words in SUMMARY_MEASURES.values()
    )
    names = ", ".join(f":{name}" for name in SUMMARY_MEASURES)
    period = "Comparison period to current period" if earlier else "Current period"
    return (f" {period}: {values}. Keys: change, size, current, comparison, and each measure by name ({names}), "
            "with comparison_ in front for the comparison period (:comparison_orders).")


def investigate(
    question: str,
    tools: InvestigationTools,
    client: ModelClient,
    *,
    context: DashboardContext | None = None,
    previous: PreviousTurn | None = None,
    budgets: Budgets = Budgets(),
    clock: Callable[[], float] = time.monotonic,
) -> InvestigationResult:
    """Answer one question within the budgets: read it, then refuse, quote definitions, ask a clarifying question,
    stop at the data's boundary, or investigate with the tools; return the result with its trace."""
    start = clock()
    trace: list[TraceStep] = []
    registry = tools.registry
    seen: set[str] = set()

    def add(kind: str, detail: str, evidence_id=None, new=None) -> None:
        """Append a numbered step to the trace, timed from the start of the run."""
        trace.append(
            TraceStep(len(trace) + 1, kind, detail, evidence_id, new, round(clock() - start, 3))
        )

    def result(status, stop_reason, question_class, **fields) -> InvestigationResult:
        """An InvestigationResult with the trace so far, all the evidence gathered and the model's name."""
        return InvestigationResult(
            status,
            stop_reason,
            question_class,
            tuple(trace),
            registry.records,
            model=getattr(client, "name", ""),
            **fields,
        )

    def failure(code: str, question_class, issues=()) -> InvestigationResult:
        """Record the failure in the trace and return a failure result, with the code as its stop reason."""
        add("failure", code)
        return result("failure", code, question_class, issues=tuple(issues))

    def define(page: str | None) -> InvestigationResult:
        """Quote Data Guide definitions: the model picks labels, code supplies every word."""
        labels = topic_labels()
        scope_note = f"Current page: {page}" if page else "Current page: unknown"
        last_error: str | None = None
        for _ in range(budgets.max_repairs + 1):
            try:
                decision = client.decide(
                    ModelView("define", question, scope_note, (), 0, last_error, labels)
                )
            except ProviderError as error:
                add("provider_error", str(error))
                return failure("provider_error", "metric_definition")
            if not isinstance(decision, LookupDecision):
                return failure("unexpected_decision", "metric_definition")
            add("lookup", ", ".join(decision.topics) or "none")
            if not decision.topics:
                break
            found, unknown = lookup(decision.topics)
            if found:
                return result(
                    "definition",
                    "definition_answered",
                    "metric_definition",
                    sentences=tuple(definition.text for definition in found),
                    definitions=found,
                )
            add("lookup_rejected", ", ".join(unknown))
            last_error = (
                f"No Data Guide label matches {', '.join(unknown)}; "
                "copy a label from the list exactly or return no topics."
            )
        add("refusal", "no_matching_definition")
        return result(
            "refusal",
            "no_matching_definition",
            "metric_definition",
            refusal=DEFINITION_MISS,
            refusal_reason=DEFINITION_MISS_REASON,
            refusal_scope=(*DEFINITION_ITEMS, SUPPORTED_ITEMS[0]),
        )

    # 1. classify; a refusal must name the missing data or method, and code checks the claim
    last_error: str | None = None
    for _ in range(budgets.max_repairs + 1):
        try:
            decision = client.decide(
                ModelView(
                    "classify", question, _page_summary(context), (), budgets.max_tool_calls, last_error,
                    previous=previous.summary() if previous else "",
                )
            )
        except ProviderError as error:
            add("provider_error", str(error))
            return failure("provider_error", None)
        if not isinstance(decision, ClassifyDecision):
            return failure("unexpected_decision", None)
        question_class = decision.question_class
        if decision.thought:
            add("thought", decision.thought)
        add("classify", question_class)
        last_error = _reading_problem(decision)
        if last_error is None:
            break
        add("refusal_rejected" if question_class in REFUSAL_KINDS else "reading_rejected", last_error)
    else:
        return failure("invalid_refusal" if question_class in REFUSAL_KINDS else "invalid_reading", question_class)
    reading = decision
    # A question about a page control the tools cannot apply stops here, whatever the reading says is missing:
    # the data has the figures, but not for what the reader selected.
    asked_control = _unapplied_control_asked(question, context, selection_only=question_class == "metric_definition")
    if asked_control:
        label, value = asked_control
        add("refusal", f"unapplied control: {label}: {value}")
        reason = UNAPPLIED_TEXT.format(label, value)
        return result(
            "refusal",
            "unsupported_capability",
            "unsupported_capability",
            refusal=reason,
            refusal_reason=reason,
            refusal_scope=SUPPORTED_ITEMS,
            missing_kind="method",
            missing_item=f"applying the page's {label} selection",
            reading=reading,
        )
    if question_class in INVESTIGATION_CLASSES and _COUNTERFACTUAL.search(question):
        # A what-if figure ("what would revenue have been if…") needs a counterfactual model; the decomposition's
        # contributions are not one, so the question is refused instead of answered from them.
        question_class = "unsupported_capability"
        reading = replace(reading, question_class=question_class, missing_kind="method",
                          missing_item="a counterfactual (what-if) estimate")
        add("classify", f"{question_class} (code: the question asks what would have happened)")
    period_refusal = _PERIOD_WORDS.search(reading.missing_item or "") or (
        question_class == "unanswerable_from_data" and names_a_period(question))
    if question_class in REFUSAL_KINDS and context is not None and context.coverage is not None and period_refusal:
        # A refusal that says a period's data is missing is checked against the data's coverage: when the period the
        # question needs falls outside it, the boundary says so with the months, instead of "the data does not
        # contain" them.
        probe = resolve_scope(question, context, asks_change=True, revenue_basis=reading.revenue_basis)
        outside = boundary_reason(probe, context.coverage) if isinstance(probe, ResolvedScope) else None
        if outside:
            add("boundary", outside)
            return result("boundary", outside, question_class,
                          sentences=(boundary_sentence(outside, context.coverage, probe),))
    if (question_class in REFUSAL_KINDS and context is not None and _PERIOD_WORDS.search(reading.missing_item or "")):
        # A refusal that blames a missing period or comparison is replaced by the investigation when the question
        # itself names the comparison period and both periods are inside the data: the tools can compare them.
        probe = resolve_scope(question, context, asks_change=True, revenue_basis=reading.revenue_basis)
        if (isinstance(probe, ResolvedScope) and probe.comparison_period_source == "question"
                and boundary_reason(probe, context.coverage) is None):
            question_class = "supported_investigation"
            reading = replace(reading, question_class=question_class, missing_kind=None, missing_item=None,
                              asks_change=True)
            add("classify", f"{question_class} (code: the question names the periods to compare)")
    if question_class == "unsupported_capability" and counts_back(question):
        # "What happened last week?" asks about a past the agent can read once the reader names its months.
        add("clarification", TIME_CLARIFICATION.field)
        return result("clarification", "needs_clarification", question_class, clarification=TIME_CLARIFICATION)
    if question_class in REFUSAL_KINDS:
        kind, item = reading.missing_kind, (reading.missing_item or "").strip()
        add("refusal", f"missing {kind}: {item}")
        reason = REFUSAL_TEXT[kind].format(item)
        return result(
            "refusal",
            question_class,
            question_class,
            refusal=reason,
            refusal_reason=reason,
            refusal_scope=SUPPORTED_ITEMS,
            missing_kind=kind,
            missing_item=item,
            reading=reading,
        )
    if question_class == "metric_definition":
        return define(context.page if context else None)
    if question_class not in INVESTIGATION_CLASSES:
        return failure("unknown_question_class", question_class)
    reading_text = _reading_summary(reading)
    add("reading", reading_text)
    focus = reading.focus if reading.focus in FOCUSES else "revenue"

    # 2. resolve scope deterministically
    if previous is not None and previous.result.report is not None:
        scope = _follow_up_scope(question, context, previous.result.report.scope, reading)
    else:
        scope = resolve_scope(
            question, context, asks_change=reading.asks_change, revenue_basis=reading.revenue_basis
        )
    if isinstance(scope, ClarificationRequest):
        add("clarification", scope.field)
        return result("clarification", "needs_clarification", question_class, clarification=scope)
    add("scope", _scope_summary(scope))
    coverage = context.coverage if context else None
    boundary = boundary_reason(scope, coverage)
    if boundary:
        add("boundary", boundary)
        return result("boundary", boundary, question_class, sentences=(boundary_sentence(boundary, coverage, scope),))

    def stopped(reason: str) -> InvestigationResult:
        """End a run that ran out of a budget before the model finished: report the facts the evidence so far supports
        and the limit reached, in an answer code writes, or fail when that report does not validate."""
        add("stop", reason)
        claims = list(_evidence_claims(registry))
        claims.append(
            Claim(
                f"{STOP_TEXT[reason]} Branches that were not checked remain unknown.",
                "unknown",
            )
        )
        report = InvestigationReport(scope, tuple(claims), reason)  # type: ignore[arg-type]
        outcome = validate_report(report, registry)
        if not outcome.passed:
            return failure("validation_failure", question_class, outcome.issues)
        return _report_result(report, reason, "the run stopped before the model finished", with_limit=True)

    def answer_problems(answer: str) -> list[ValidationIssue]:
        """The issues the answer checks find in an answer, with tighter word and sentence limits for the facts of a
        partly answerable one."""
        if question_class == PARTIAL:
            return answer_issues(answer, scope, registry, PARTIAL_FACT_WORDS, PARTIAL_FACT_SENTENCES, focus, question,
                                 reading.asks, partial=True)
        return answer_issues(answer, scope, registry, focus=focus, question=question, asks=reading.asks,
                             yes_no=reading.yes_no)

    def valid_prefix(answer: str) -> str:
        """The answer's longest run of first sentences that passes every check except those of shape and leads with a
        value; "" when even its first sentence fails. A later sentence that breaks a check is dropped, not the answer."""
        sentences = answer_sentences(answer)
        for end in range(len(sentences) - 1, 0, -1):
            part = "\n".join(sentences[:end])
            if leads_with_a_value(part) and all(issue.code in SHAPE_CODES for issue in answer_problems(part)):
                return part
        return ""

    opening = (
        f"I can show {reading.answerable_part.strip().rstrip('.;:,')}, "
        f"but not {reading.unanswerable_part.strip().rstrip('.;:,')}."
        if question_class == PARTIAL
        else ""
    )

    def _report_result(
        report: InvestigationReport, reason: str, why_code: str = "", with_limit: bool = False
    ) -> InvestigationResult:
        sentences = tuple(render_claim(claim, registry) for claim in report.claims)
        if report.answer and question_class == PARTIAL and not reading.yes_no:
            # Unless the question asks yes or no, a leading Yes or No after "I can show …, but not …" would read as an
            # answer to the part the data cannot show, so it is removed.
            report = replace(report, answer=_without_yes_or_no(report.answer))
        if report.answer:
            answer = render_answer(
                "\n".join([opening, report.answer, closing_sentence(report.claims)]) if opening else report.answer,
                registry,
            )
        else:
            written = compose_answer(
                report.claims, registry, focus, partial=with_limit or question_class == PARTIAL, opening=opening
            )
            add("answer_by_code", why_code or "the model wrote no answer")
            try:
                answer = render_answer(written, registry) if written else ""
            except FactError:
                answer = ""
            if not answer:
                answer = " ".join(cite(sentence, claim.evidence_ids) for claim, sentence in zip(report.claims, sentences))
        if not_available:
            answer = f"{NOT_AVAILABLE_TEXT.format(not_available.rstrip('.'))} {answer}".strip()
        missing = (reading.missing_kind, reading.missing_item) if question_class == PARTIAL else (None, None)
        return result(
            "report", reason, question_class, report=report, sentences=sentences, answer=answer, reading=reading,
            missing_kind=missing[0], missing_item=missing[1],
        )

    # 3. bounded tool loop
    calls: set[tuple] = set()
    tool_calls = repeats = no_new = repairs = calculations = 0
    last_error = None
    evidence_returned = False
    not_available = ""
    # The latest answer whose only issues were shape checks, with what it said the tools do not give; it stands when a
    # later repair breaks a hard check, instead of an answer code writes about the change.
    earlier: tuple[InvestigationReport, str, str] | None = None

    def complete_evidence() -> list[str]:
        """Run the calls the focus needs that the model skipped, within the tool budget; return the IDs code added."""
        nonlocal tool_calls
        added: list[str] = []
        while tool_calls < budgets.max_tool_calls:
            needed = _needed_calls(focus, scope, registry, reading.asks_change, reading.asks)
            if not needed:
                break
            tool, arguments = needed[0]
            label = f"{tool} {arguments}"
            tool_calls += 1
            calls.add((tool, tuple(sorted(arguments.items()))))
            try:
                record = tools.call(tool, scope, **arguments)
            except (ToolInputError, UnsupportedToolError, TypeError) as error:
                add("tool_error", f"{label} (added by code): {error}", new=False)
                break
            seen.add(record.evidence_id)
            added.append(record.evidence_id)
            add("tool_call", f"{label} (added by code: the question needs it)", record.evidence_id, True)
        return added
    for _ in range(budgets.max_iterations):
        if clock() - start > budgets.max_seconds:
            return stopped("timeout")
        view = ModelView(
            "investigate",
            question,
            _scope_summary(scope),
            tuple(describe_evidence(record) for record in registry.records),
            budgets.max_tool_calls - tool_calls,
            last_error,
            previous=previous.summary() if previous else "",
            reading=reading_text,
        )
        last_error = None
        try:
            decision = client.decide(view)
        except ProviderError as error:
            add("provider_error", str(error))
            return failure("provider_error", question_class)

        if getattr(decision, "thought", ""):
            add("thought", decision.thought)
        if isinstance(decision, (ToolDecision, ToolBatch)):
            batch = decision.calls if isinstance(decision, ToolBatch) else (decision,)
            if not batch:
                no_new += 1
                if no_new >= budgets.max_no_new_evidence:
                    return stopped("diminishing_information")
                last_error = "A call_tools step needs at least one call; list the calls or finish."
                continue
            in_step: set[tuple] = set()
            notes: list[str] = []
            for call in batch:
                signature = (call.tool, tuple(sorted(call.arguments.items())))
                if signature in in_step:
                    continue  # the same call listed twice in one step runs once
                in_step.add(signature)
                label = f"{call.tool} {dict(call.arguments)}"
                if signature in calls:
                    repeats += 1
                    no_new += 1
                    add("repeated_call", label, new=False)
                    if repeats > budgets.max_repeated_calls or no_new >= budgets.max_no_new_evidence:
                        return stopped("diminishing_information")
                    notes.append(f"{label} was already called; do not repeat calls.")
                    continue
                calculation = call.tool == CALCULATE
                if calculation:
                    if calculations >= budgets.max_calculations:
                        add("tool_error", f"{label}: calculation budget reached", new=False)
                        notes.append(f"No calculations are left ({budgets.max_calculations} used); finish with the "
                                     "evidence you have.")
                        continue
                    calculations += 1
                else:
                    if tool_calls >= budgets.max_tool_calls:
                        return stopped("tool_budget_reached")
                    tool_calls += 1
                calls.add(signature)
                try:
                    record = tools.call(call.tool, scope, **call.arguments)
                except (ToolInputError, UnsupportedToolError, TypeError) as error:
                    add("tool_error", f"{label}: {error}", new=False)
                    if not calculation:
                        # A failed tool call counts as a step without new evidence; a failed formula does not, since
                        # the model can fix it at the next step within the calculation budget.
                        no_new += 1
                        if no_new >= budgets.max_no_new_evidence:
                            return stopped("diminishing_information")
                    notes.append(f"{label} failed: {error}")
                    continue
                is_new = record.evidence_id not in seen
                seen.add(record.evidence_id)
                no_new = 0 if is_new else no_new + 1
                add("tool_call", label, record.evidence_id, is_new)
                if no_new >= budgets.max_no_new_evidence:
                    return stopped("diminishing_information")
            last_error = " ".join(notes) or None
            continue

        if isinstance(decision, FinishDecision):
            added = complete_evidence()
            if added and not evidence_returned:
                evidence_returned = True
                last_error = (
                    f"The question also needs {', '.join(added)}, which code added to the evidence; finish again with an "
                    "answer that uses all the evidence."
                )
                continue
            decision = replace(
                decision, answer=one_sentence_per_item(tidy_references(decision.answer, registry), registry))
            answer, closing = _closing_limit(decision.answer)
            if closing is not None:
                add("limit_moved", f"code moved the closing sentence without evidence to the unknown claim: {closing}")
                has_unknown = any(claim.level == "unknown" and claim.text.strip() for claim in decision.claims)
                decision = replace(
                    decision, answer=answer,
                    claims=decision.claims if has_unknown else (*decision.claims, Claim(closing, "unknown")),
                )
            decision = replace(decision, claims=tuple(_as_sentence(claim) for claim in decision.claims))
            facts = _evidence_claims(registry)
            add("facts_recorded", f"code recorded {len(facts)} facts from the evidence")
            decision = replace(decision, claims=(*facts, *(claim for claim in decision.claims if claim.fact is None)))
            report = InvestigationReport(scope, decision.claims, decision.stop_reason, decision.answer)  # type: ignore[arg-type]
            claim_issues = _finish_issues(decision, question_class)
            if not claim_issues:
                claim_issues = list(validate_report(report, registry, question).issues)
            if claim_issues and repairs >= budgets.max_repairs:
                # With no repairs left, problems outside the answer do not sink it: if the finish passes with the
                # recorded facts, code's own unknown sentence, a valid stop reason and a figure-free not_available, it
                # is used, and the answer is then checked on its own.
                settled = replace(
                    decision,
                    claims=(*facts, Claim(_default_unknown(question_class, reading), "unknown")),
                    stop_reason=decision.stop_reason if decision.stop_reason in FINISH_STOPS else "minimum_sufficient_answer",
                    not_available="" if any(ch.isdigit() for ch in without_dates(decision.not_available))
                    else decision.not_available,
                )
                settled_report = InvestigationReport(scope, settled.claims, settled.stop_reason, settled.answer)  # type: ignore[arg-type]
                if not (_finish_issues(settled, question_class) or validate_report(settled_report, registry, question).issues):
                    add("unknown_replaced", "code wrote the unknown sentence: "
                        + "; ".join(sorted({issue.code for issue in claim_issues})))
                    decision, report, claim_issues = settled, settled_report, []
            issues = claim_issues + (answer_problems(decision.answer) if decision.answer and not claim_issues else [])
            not_available = decision.not_available if not claim_issues else ""
            if not_available:
                # The answer opens by saying what the tools do not give, so the shape checks (SHAPE_CODES: what it
                # leads with and covers) are dropped.
                add("not_available", not_available)
                issues = [issue for issue in issues if issue.code not in SHAPE_CODES]
                if not decision.answer.strip():
                    reason = NOT_AVAILABLE_REFUSAL.format(not_available.rstrip("."))
                    return result(
                        "refusal", "not_available", question_class, refusal=reason, refusal_reason=reason,
                        refusal_scope=SUPPORTED_ITEMS, missing_kind="method", missing_item=not_available,
                        reading=reading,
                    )
            if not issues:
                add("finish", decision.stop_reason)
                return _report_result(report, decision.stop_reason)
            rejected = f" | answer: {decision.answer}" if decision.answer else ""
            add("validation_rejected", "; ".join(sorted({issue.code for issue in issues})) + rejected)
            shape_only = (not claim_issues and all(issue.code in SHAPE_CODES for issue in issues)
                          and leads_with_a_value(decision.answer))
            if shape_only:
                earlier = (report, decision.stop_reason, not_available)
            if repairs >= budgets.max_repairs:
                if shape_only:
                    # Only shape checks still fail and the answer leads with a value: the model's answer stands, since
                    # a code-written one would cover the asks no better.
                    add("answer_kept", "the model's answer is kept although it still fails: "
                        + "; ".join(sorted({issue.code for issue in issues})))
                    add("finish", decision.stop_reason)
                    return _report_result(report, decision.stop_reason)
                prefix = valid_prefix(decision.answer) if not claim_issues else ""
                if prefix:
                    add("answer_kept", f"the answer's first {len(answer_sentences(prefix))} sentence(s) are kept; the "
                        "rest failed: " + "; ".join(sorted({issue.code for issue in issues})))
                    add("finish", decision.stop_reason)
                    return _report_result(replace(report, answer=prefix), decision.stop_reason)
                if earlier is not None:
                    kept_report, kept_reason, not_available = earlier
                    add("answer_kept", "an earlier answer is kept, whose only issues were shape checks; the last one "
                        "failed: " + "; ".join(sorted({issue.code for issue in issues})))
                    add("finish", kept_reason)
                    return _report_result(kept_report, kept_reason)
                if not claim_issues:
                    add("finish", decision.stop_reason)
                    return _report_result(
                        replace(report, answer=""),
                        decision.stop_reason,
                        "the model's answer failed its checks: " + "; ".join(sorted({i.code for i in issues})),
                    )
                return failure("validation_failure", question_class, issues)
            repairs += 1
            last_error = "; ".join(f"{issue.code}: {issue.message}" for issue in issues)[:700]
            continue

        return failure("unexpected_decision", question_class)

    return stopped("diminishing_information")


def _follow_up_scope(
    question: str, context: DashboardContext | None, earlier: ResolvedScope, reading: ClassifyDecision
) -> ResolvedScope | ClarificationRequest:
    """Resolve a follow-up against the earlier scope, so only a period or basis it names itself changes.

    A follow-up that leaves something unresolved (both bases, a new month with no comparison that fits) gets its own
    clarifying question instead of the earlier scope. A follow-up that names no period keeps the earlier comparison, so
    "which campaign moved most?" keeps reading the change the thread is about; one that names the same period carries
    it over only when it asks about a change.
    """
    as_page = DashboardContext(
        page=context.page if context else "Investigation",
        current_period=earlier.current_period,
        comparison_period=earlier.comparison_period,
        comparison_mode="Previous period" if earlier.comparison_period else "None",
        filters=earlier.filters,
        revenue_basis=earlier.revenue_basis,
    )
    resolved = resolve_scope(
        question, as_page, asks_change=reading.asks_change, revenue_basis=reading.revenue_basis
    )
    if isinstance(resolved, ClarificationRequest):
        return resolved

    def source(value: str) -> str:
        """Where a scope value came from: the question or a default as is, otherwise the earlier scope ("previous"),
        which stood in for the page."""
        return value if value in ("question", "default") else "previous"

    comparison, comparison_source = resolved.comparison_period, resolved.comparison_period_source
    if (
        comparison is None
        and (reading.asks_change or resolved.current_period_source != "question")
        and resolved.current_period == earlier.current_period
        and earlier.comparison_period
    ):
        comparison, comparison_source = earlier.comparison_period, "previous"
    return replace(
        resolved,
        comparison_period=comparison,
        requires_comparison=comparison is not None,
        revenue_basis_source=source(resolved.revenue_basis_source),
        current_period_source=source(resolved.current_period_source),
        comparison_period_source=source(comparison_source) if comparison_source else None,
    )


def _unapplied_control_asked(
    question: str, context: DashboardContext | None, selection_only: bool = False
) -> tuple[str, str] | None:
    """The page control the tools cannot apply that the question is about, as (label, selection), or None.

    Answering such a question from the unfiltered data would describe something other than what the reader selected,
    so it stops instead. A question that does not mention the control is answered, with the control listed as not
    applied. With `selection_only` (a question read as a definition), only a question about the selection itself
    counts ("this billing path", the selected value), since "what does billing path mean?" needs no filter.
    """
    # A definition question may name the refund basis ("why does switching to Refund date change refunds?"): the Data
    # Guide defines both bases, and the basis changes figures, not definitions.
    controls = [control for control in (context.unapplied_controls if context else ())
                if not (selection_only and control.startswith("Refund basis:"))]
    if selection_only and not _SELECTION.search(question):
        names = [part.strip() for control in controls
                 for part in control.partition(": ")[2].split(" (")[0].split(",") if len(part.strip()) > 3]
        if not any(name.lower() in question.lower() for name in names):
            return None
    for control in controls:
        label, _, value = control.partition(": ")
        value = value.split(" (")[0]
        words = UNAPPLIED_WORDS.get(label)
        names = [name.strip() for name in value.split(",") if len(name.strip()) > 3]
        # Readers shorten a long name to its last two words ("Mr. Fuzzy" for "The Original Mr. Fuzzy").
        names += [" ".join(name.split()[-2:]) for name in names if len(name.split()) > 2]
        if (words and re.search(words, question, re.IGNORECASE)) or any(
            name.lower() in question.lower() for name in names
        ):
            return label, value
    return None


def _refusal_problem(decision: ClassifyDecision) -> str | None:
    """Why a named missing item cannot stand: the wrong kind of missing thing, or no named item."""
    kind = REFUSAL_KINDS.get(decision.question_class, decision.missing_kind)
    item = (decision.missing_item or "").strip()
    if kind not in ("data", "method") or decision.missing_kind != kind or not item:
        expected = kind if kind in ("data", "method") else "data or method"
        return f"For {decision.question_class}, set missing_kind to {expected} and name what is missing in missing_item."
    return None


def _reading_problem(decision: ClassifyDecision) -> str | None:
    """Why a reading of the question cannot stand; refusals and partial answers must name what is missing."""
    if decision.question_class in REFUSAL_KINDS or decision.question_class == PARTIAL:
        problem = _refusal_problem(decision)
        if problem is None and decision.question_class == PARTIAL and not (
            decision.answerable_part.strip() and decision.unanswerable_part.strip()
        ):
            return "For partially_answerable, name what you can answer in answerable_part and what you cannot in unanswerable_part."
        if (
            problem is None
            and decision.question_class == PARTIAL
            and any(ch.isdigit() for ch in without_dates(f"{decision.answerable_part} {decision.unanswerable_part}"))
        ):
            return (
                "Write answerable_part and unanswerable_part with no figures (a month such as June 2014 may keep its "
                "year); they become part of the answer."
            )
        return problem
    return None


def _without_yes_or_no(answer: str) -> str:
    """The answer with a leading Yes or No (and the punctuation after it) removed from its first sentence."""
    first, _, rest = answer.partition("\n")
    trimmed = re.sub(r"^\s*(?:yes|no)\b[\s,:;—–-]*", "", first, flags=re.IGNORECASE)
    if trimmed != first and trimmed:
        trimmed = trimmed[0].upper() + trimmed[1:]
    return "\n".join(part for part in (trimmed, rest) if part)


def _ask_text(ask) -> str:
    """One ask in words, for the model and the trace."""
    detail = [part for part in (ask.term, ask.dimension, ask.measure and ask.measure.replace("_", " ")) if part]
    return ask.item.replace("_", " ") + (f" ({', '.join(detail)})" if detail else "")


def _reading_summary(reading: ClassifyDecision) -> str:
    """The reading the investigation works from, stated for the model and the trace."""
    focus = reading.focus if reading.focus in FOCUSES else "revenue"
    parts = [f"question class {reading.question_class}", f"focus {focus}"]
    if reading.asks:
        parts.append("asks, in order: " + ", ".join(_ask_text(ask) for ask in reading.asks))
    if reading.yes_no:
        parts.append("asks yes or no")
    if reading.answerable_part:
        parts.append(f"answer: {reading.answerable_part}")
    if reading.question_class == PARTIAL:
        parts.append(f"cannot answer: {reading.unanswerable_part} (missing {reading.missing_kind}: {reading.missing_item})")
    return "; ".join(parts)


def _closing_limit(answer: str) -> tuple[str, str | None]:
    """The answer without a closing sentence that cites no evidence and states no figure, and that sentence.

    Such a sentence says what the data cannot show, which belongs in the unknown claim rather than the answer, so code
    moves it there instead of sending the answer back. Any other sentence without evidence is still sent back."""
    sentences = answer_sentences(answer)
    if len(sentences) < 2:
        return answer, None
    last = sentences[-1]
    if REFERENCE.search(last) or any(ch.isdigit() for ch in without_dates(last)):
        return answer, None
    return "\n".join(sentences[:-1]), last


def _evidence_claims(registry) -> tuple[Claim, ...]:
    """The facts the called evidence supports, recorded by code rather than the model: the revenue change, the headline
    fact of each trend or one-period breakdown, the primary contributor of every available decomposition, segment or
    branch record, and each contributor that offsets part of the change."""
    claims: list[Claim] = []
    for record in registry.records:
        if record.tool_name == "revenue_summary":
            claims.append(Claim("", "verified_fact", (record.evidence_id,), "revenue_change"))
        elif record.tool_name in PERIOD_TOOLS:
            claims.append(Claim("", "verified_fact", (record.evidence_id,), "period_fact"))
        elif record.tool_name in RECORDED_TOOLS and record.as_dict().get("available") is not False:
            claims.append(Claim("", "observed_contribution", (record.evidence_id,), "primary_contributor"))
            if against := offsetting_contributor(record):
                claims.append(Claim("", "observed_contribution", (record.evidence_id,), "contribution", against))
    return tuple(claims)


def _dominant_branch(registry) -> str | None:
    """The branch of the decomposition term that moved most in either direction, when the decomposition is available."""
    for record in registry.records:
        payload = record.as_dict()
        if record.tool_name == "revenue_decomposition" and payload.get("available") is not False and payload["drivers"]:
            dominant = max(payload["drivers"], key=lambda row: abs(float(row["contribution"])))
            return BRANCH_FOR_TERM.get(str(dominant["driver"]))
    return None


def _ask_calls(asks, scope: ResolvedScope, asks_change: bool) -> list[tuple[str, str | None]]:
    """The calls whose rows answer the reading's asks: a change tool when the question asks about a change between two
    periods, otherwise the one-period breakdown that lists the measure asked about."""
    compared = scope.comparison_period is not None
    wanted: list[tuple[str, str | None]] = []
    for ask in asks:
        if ask.item in ("term", "against") and compared:
            wanted.append(("revenue_decomposition", None))
        elif ask.item == "segment" and ask.dimension:
            change = compared and asks_change and ask.measure in (None, "revenue", "share")
            wanted.append(("segment_contributions" if change else "segment_breakdown", ask.dimension))
        elif ask.item == "funnel_step":
            change = compared and asks_change and ask.measure in (None, "conversion")
            wanted.append(("funnel_steps" if change else "funnel_breakdown", None))
        elif ask.item == "product":
            change = compared and asks_change and ask.measure in (None, "refunds", "share")
            wanted.append(("product_refunds" if change else "product_breakdown", None))
    return wanted


def _needed_calls(
    focus: str, scope: ResolvedScope, registry, asks_change: bool = True, asks=()
) -> list[tuple[str, dict[str, object]]]:
    """The calls the reading needs that the evidence does not have yet, in the order they run.

    First the calls whose rows answer what the question asks for (its asks). Then, when the scope has a comparison
    period, a revenue question needs the summary, the decomposition, the segment contributions for the four revenue
    dimensions and the branch of the term that moved most (when it has one); any other question needs the
    decomposition, and an order-rate or refunds question also its own branch. A question about a change over several
    months with no comparison period reads their monthly trend.
    """
    wanted = _ask_calls(asks, scope, asks_change)
    if scope.comparison_period is None:
        if asks_change and scope.current_period.month_count > 1:
            wanted.append(("revenue_trend", None))
    elif focus == "revenue":
        wanted += [("revenue_summary", None), ("revenue_decomposition", None),
                   *(("segment_contributions", dimension) for dimension in REVENUE_DIMENSIONS),
                   (_dominant_branch(registry), None)]
    else:
        wanted += [("revenue_decomposition", None), (FOCUS_BRANCH.get(focus), None)]
    called = {(record.tool_name, record.as_dict().get("dimension")) for record in registry.records}
    return [
        (tool, {"dimension": dimension} if dimension else {})
        for tool, dimension in dict.fromkeys(wanted)
        if tool and (tool, dimension) not in called
    ]


def _as_sentence(claim: Claim) -> Claim:
    """A model's unknown sentence with its missing full stop added by code, which needs no repair from the model. A
    sentence that already ends in . ! or ? (ASCII or the Chinese full-width forms) is kept, and one that starts in
    lower case is left as it is: it is usually a fragment ("whether ad spend caused it"), which the model rewrites."""
    text = claim.text.strip()
    if claim.level != "unknown" or not text or not text[0].isupper() or text[-1] in ".!?\u3002\uff01\uff1f":
        return claim
    return replace(claim, text=f"{text}.")


def _default_unknown(question_class: str, reading: ClassifyDecision) -> str:
    """The unknown sentence code writes when the model's cannot stand: the part a partly answerable question cannot
    answer, or what no question about this data can show."""
    part = reading.unanswerable_part.strip().rstrip(".") if question_class == PARTIAL else ""
    if part and not any(ch.isdigit() for ch in without_dates(part)):
        return f"The data cannot show {part}."
    return "The data cannot show why customers behaved this way."


def _finish_issues(decision: FinishDecision, question_class: str) -> list[ValidationIssue]:
    issues = [
        ValidationIssue(
            "claim_level_not_allowed",
            f"Level {claim.level!r} is not available; say what the data cannot show in an unknown claim.",
        )
        for claim in decision.claims
        if claim.level not in ALLOWED_LEVELS
    ]
    if question_class == PARTIAL and not any(claim.level == "unknown" for claim in decision.claims):
        issues.append(
            ValidationIssue("partial_without_unknown", "Add an unknown claim naming the part you cannot answer.")
        )
    if decision.stop_reason not in FINISH_STOPS:
        issues.append(
            ValidationIssue(
                "invalid_stop_reason",
                f"stop_reason must be one of {sorted(FINISH_STOPS)}.",
            )
        )
    if any(character.isdigit() for character in without_dates(decision.not_available)):
        issues.append(
            ValidationIssue(
                "figures_in_not_available",
                "Name what the evidence cannot give in words, with no figures, such as 'orders by quarter'.",
            )
        )
    return issues
