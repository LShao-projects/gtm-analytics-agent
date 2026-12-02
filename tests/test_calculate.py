"""The calculate tool and the evidence values that formulas and answers cite: arithmetic on evidence, never on
typed numbers."""

import pytest

from dashboard.agent_panel import evidence_frames
from dashboard.data import DEFAULT_DATABASE
from dashboard.filters import comparison_period
from dashboard.models import DatePeriod, FilterSpec
from investigation.context import resolve_scope
from investigation.evidence import EvidenceRegistry
from investigation.facts import reference_number, render_answer
from investigation.models import Ask, Claim, DashboardContext, ResolvedScope
from investigation.orchestrator import NOT_AVAILABLE_REFUSAL, Budgets, describe_evidence, investigate
from investigation.providers import (
    ClassifyDecision, FinishDecision, ScriptedClient, ToolBatch, ToolDecision, _CallOut, _StepOut, _to_decision,
)
from investigation.tools import InvestigationTools, ToolInputError
from investigation.validator import answer_issues

needs_database = pytest.mark.skipif(not DEFAULT_DATABASE.is_file(), reason="the real Maven database is not built")
LATEST_12 = DatePeriod.from_months("2014-03", "2015-02")
GROWTH = "({EV-001:orders} - {EV-001:comparison_orders}) / {EV-001:comparison_orders}"


def _context(mode="Previous period", filters=FilterSpec(), page="Executive Overview"):
    return DashboardContext(page=page, current_period=LATEST_12, comparison_period=comparison_period(LATEST_12, mode),
                            comparison_mode=mode, filters=filters, revenue_basis="Gross")


def _scope(asks_change=True, **context) -> ResolvedScope:
    scope = resolve_scope("How did it change?", _context(**context), asks_change=asks_change, revenue_basis="Gross")
    assert isinstance(scope, ResolvedScope)
    return scope


def _tools():
    registry = EvidenceRegistry()
    return InvestigationTools(DEFAULT_DATABASE, registry), registry


@needs_database
def test_a_calculation_reads_evidence_values_and_keeps_the_formula_with_them():
    tools, registry = _tools()
    scope = _scope()
    tools.revenue_summary(scope)
    record = tools.calculate(scope, expression=GROWTH, label="Orders growth", unit="percent")

    payload = record.as_dict()
    assert payload["value"] == pytest.approx((19023 - 8562) / 8562)
    assert payload["shown"] == "(19,023 - 8,562) ÷ 8,562"
    assert [item["reference"] for item in payload["inputs"]] == [
        "{EV-001:orders}", "{EV-001:comparison_orders}", "{EV-001:comparison_orders}"]
    assert describe_evidence(record) == (
        "EV-002 (calculate): Orders growth = (19,023 - 8,562) ÷ 8,562 = 122.18%. Cite it as {EV-002:value}.")
    assert render_answer("Orders grew {EV-002:value}.", registry) == "Orders grew 122.18% [EV-002]."
    # The same formula is the same evidence.
    assert tools.calculate(scope, expression=GROWTH, label="Orders growth", unit="percent") is record


@needs_database
def test_calculations_build_on_each_other_and_a_zero_divisor_is_not_available():
    tools, registry = _tools()
    scope = _scope()
    tools.revenue_summary(scope)
    tools.calculate(scope, expression=GROWTH, label="Orders growth", unit="percent")
    tools.calculate(scope, expression=GROWTH.replace("orders", "sessions"), label="Sessions growth", unit="percent")
    gap = tools.calculate(scope, expression="{EV-002:value} - {EV-003:value}", label="Growth gap", unit="pp")
    nothing = tools.calculate(scope, expression="{EV-001:orders} / ({EV-001:change} - {EV-001:change})",
                              label="Orders per nothing", unit="number")

    assert render_answer("Orders grew faster than sessions, by {EV-004:value}.", registry) == (
        "Orders grew faster than sessions, by +29.25 pp [EV-004].")
    assert gap.as_dict()["shown"] == "122.18% - 92.93%"
    assert nothing.as_dict()["value"] is None
    assert render_answer("That ratio is {EV-005:value}.", registry) == "That ratio is Not available [EV-005]."


@needs_database
@pytest.mark.parametrize(("expression", "label", "unit", "error"), [
    ("{EV-001:orders} * 100", "Orders", "number", "typed number"),
    ("{EV-001:orders} ** {EV-001:orders}", "Orders", "number", "only"),
    ("__import__('os')", "Orders", "number", "reads evidence values"),
    ("{EV-001:orders}.real", "Orders", "number", "only"),
    ("{EV-009:orders}", "Orders", "number", "no evidence has that ID"),
    ("{EV-001}", "Orders", "number", "names no value"),
    ("{EV-001:clicks}", "Orders", "number", "takes"),
    (GROWTH, "", "percent", "label"),
    (GROWTH, "Orders growth", "ratio", "unit is one of"),
])
def test_a_formula_with_anything_but_arithmetic_on_evidence_is_refused(expression, label, unit, error):
    tools, _ = _tools()
    scope = _scope()
    tools.revenue_summary(scope)
    with pytest.raises(ToolInputError, match=error):
        tools.calculate(scope, expression=expression, label=label, unit=unit)


@needs_database
def test_references_read_the_summary_measures_funnel_counts_and_rows_as_numbers():
    tools, registry = _tools()
    scope = _scope()
    summary = tools.revenue_summary(scope)
    funnel = tools.funnel_breakdown(_scope(asks_change=False))
    steps = tools.funnel_steps(scope)
    products = tools.product_breakdown(_scope(asks_change=False))
    decomposition = tools.revenue_decomposition(scope)

    assert reference_number(summary, "order_rate") == (pytest.approx(19023 / 251427), "percent")
    assert reference_number(summary, "comparison_aov")[1] == "currency"
    assert reference_number(funnel, "Billing → Thank-you:continued") == (19022, "integer")
    assert reference_number(funnel, "Billing → Thank-you:reached") == (29896, "integer")
    assert reference_number(funnel, "overall") == (pytest.approx(19022 / 251427), "percent")
    assert reference_number(steps, "overall:to") == (pytest.approx(19022 / 251427), "percent")
    assert reference_number(steps, "overall")[1] == "pp"
    assert reference_number(products, "The Hudson River Mini bear:units") == (4473, "integer")
    assert reference_number(decomposition, "Order rate:from")[1] == "percent"
    assert render_answer("Overall conversion rose from {EV-003:overall:from} to {EV-003:overall:to}.", registry) \
        .startswith("Overall conversion rose from ")


@needs_database
def test_evidence_lines_say_whose_share_it_is_and_which_page_each_funnel_count_belongs_to():
    tools, _ = _tools()
    one_period = _scope(asks_change=False)
    summary = describe_evidence(tools.revenue_summary(_scope()))
    segments = describe_evidence(tools.segment_breakdown(one_period, dimension="Traffic source"))
    funnel = describe_evidence(tools.funnel_breakdown(one_period))
    products = describe_evidence(tools.product_breakdown(one_period))

    assert "orders 8,562 to 19,023" in summary and ":comparison_" in summary and "gross margin" in summary
    assert "Paid Search revenue $945,128.15, share of Gross revenue 77.82%, sessions 193,158" in segments
    assert "Billing → Thank-you: 29,896 reached Billing (:reached), 10,874 lost (:lost), 19,022 went on to Thank-you" in funnel
    assert "overall observed conversion" in funnel
    assert "share of recorded refunds" in products


def _finish(answer, not_available=""):
    return FinishDecision((Claim("The data cannot show why.", "unknown"),), "supported_conclusion", answer,
                          not_available=not_available)


SHARE_READING = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False, focus="sessions",
                                 asks=(Ask("segment", dimension="Traffic source", measure="sessions"),))
SHARE_QUESTION = "What share of current sessions came from Paid Search?"
SHARE_ANSWER = "Paid Search traffic brought {EV-003:value} of current sessions, {EV-001:Paid Search:sessions} in all."


@needs_database
def test_a_calculated_share_answers_the_question_and_uses_no_tool_call_of_its_own():
    client = ScriptedClient([
        SHARE_READING,
        ToolBatch((ToolDecision("segment_breakdown", {"dimension": "Traffic source"}), ToolDecision("revenue_summary"))),
        ToolDecision("calculate", {"expression": "{EV-001:Paid Search:sessions} / {EV-002:sessions}",
                                   "label": "Paid Search share of current sessions", "unit": "percent"}),
        _finish(SHARE_ANSWER), _finish(SHARE_ANSWER),
    ])
    tools, _ = _tools()
    result = investigate(SHARE_QUESTION, tools, client, context=_context(), budgets=Budgets(max_tool_calls=2))

    assert result.status == "report", result.issues
    assert result.answer == "Paid Search traffic brought 76.82% of current sessions, 193,158 in all [EV-003, EV-001]."
    frames = dict(evidence_frames(result))
    assert list(frames["EV-003 Calculate"].columns) == ["Calculation", "Formula", "Result"]
    assert frames["EV-003 Calculate"].iloc[0]["Formula"] == "193,158 ÷ 251,427"


@needs_database
def test_a_calculated_value_counts_as_giving_the_row_it_reads():
    tools, registry = _tools()
    scope = _scope(asks_change=False)
    tools.product_breakdown(scope)
    tools.calculate(scope, expression="{EV-001:The Forever Love Bear:revenue} / {EV-001:The Forever Love Bear:units}",
                    label="Forever Love Bear revenue per unit", unit="currency")
    answer = "The Forever Love Bear brought the most revenue per unit, {EV-002:value}."
    asks = (Ask("product", measure="revenue"),)

    codes = [issue.code for issue in answer_issues(answer, scope, registry, question="x", asks=asks)]
    assert "asked_item_not_first" not in codes and "asked_item_missing" not in codes


@needs_database
def test_a_formula_that_does_not_compute_goes_back_to_the_model_and_the_calculation_budget_holds():
    bad = ToolDecision("calculate", {"expression": "{EV-002:sessions} * 100", "label": "Share", "unit": "percent"})
    good = ToolDecision("calculate", {"expression": "{EV-001:Paid Search:sessions} / {EV-002:sessions}",
                                      "label": "Paid Search share of current sessions", "unit": "percent"})
    client = ScriptedClient([
        SHARE_READING,
        ToolBatch((ToolDecision("segment_breakdown", {"dimension": "Traffic source"}), ToolDecision("revenue_summary"))),
        bad, good, _finish(SHARE_ANSWER), _finish(SHARE_ANSWER),
    ])
    tools, _ = _tools()
    result = investigate(SHARE_QUESTION, tools, client, context=_context(), budgets=Budgets(max_calculations=1))

    errors = [step.detail for step in result.trace if step.kind == "tool_error"]
    assert "typed number" in errors[0] and "calculation budget reached" in errors[1]
    assert "typed number" in client.views[3].last_error
    # The bad formula spends the one calculation, so the answer citing the refused one is rejected; the run still ends.
    assert result.status in ("report", "failure")


@needs_database
def test_what_the_tools_do_not_give_leads_the_answer_or_is_the_whole_reply():
    question = "Which quarter had the most orders, and how many orders were there this year?"
    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False, focus="revenue")
    answer = "There were {EV-001:orders} orders in the current period."

    led = investigate(question, _tools()[0], ScriptedClient([
        reading, ToolDecision("revenue_summary"),
        _finish(answer, "orders by quarter"), _finish(answer, "orders by quarter")]), context=_context())
    assert led.status == "report", led.issues
    assert led.answer == ("The investigation tools do not give orders by quarter. There were 19,023 orders in the "
                          "current period [EV-001].")

    alone = investigate(question, _tools()[0], ScriptedClient([
        reading, ToolDecision("revenue_summary"), _finish("", "orders by quarter"), _finish("", "orders by quarter")]),
        context=_context())
    assert alone.status == "refusal" and alone.refusal == NOT_AVAILABLE_REFUSAL.format("orders by quarter")

    figures = investigate(question, _tools()[0], ScriptedClient([
        reading, ToolDecision("revenue_summary"), _finish(answer, "orders above 500"), _finish(answer, "orders above 500"),
        _finish(answer, "orders by quarter")]), context=_context())
    assert any("figures_in_not_available" in step.detail for step in figures.trace if step.kind == "validation_rejected")
    assert figures.answer.startswith("The investigation tools do not give orders by quarter.")


def test_the_model_calls_calculate_with_a_formula_label_and_unit():
    step = _StepOut(action="call_tools", thought="share", calls=[
        _CallOut(tool="calculate", label="Share", expression="{EV-001:a} / {EV-001:b}", unit="percent"),
        _CallOut(tool="segment_breakdown", dimension="Device"),
    ])
    batch = _to_decision(step)
    assert batch.calls[0].arguments == {"expression": "{EV-001:a} / {EV-001:b}", "label": "Share", "unit": "percent"}
    assert batch.calls[1].arguments == {"dimension": "Device"}
    finish = _to_decision(_StepOut(action="finish", answer=["x"], not_available=" orders by quarter "))
    assert finish.not_available == "orders by quarter"


def _codes(answer, scope, registry, **options):
    return [issue.code for issue in answer_issues(answer, scope, registry, **options)]


@needs_database
def test_a_calculated_first_sentence_answers_the_question_and_other_measures_do_not_lead_with_revenue():
    tools, registry = _tools()
    scope = _scope()
    tools.revenue_summary(scope)
    tools.revenue_decomposition(scope)
    tools.calculate(scope, expression=GROWTH, label="Orders growth", unit="percent")
    answer = "Orders grew {EV-003:value}, from {EV-001:comparison_orders} to {EV-001:orders}."

    assert "reason_not_first" not in _codes(answer, scope, registry, question="How did orders change?")
    assert "reason_not_first" not in _codes(answer, scope, registry, question="How did orders change?",
                                            asks=(Ask("change", measure="orders"),))
    assert "asked_item_not_first" not in _codes(answer, scope, registry, question="Did AOV add to revenue?",
                                                asks=(Ask("term", term="Gross AOV"),))
    # Orders named without a calculation, for a change in orders, need not lead with what moved revenue either.
    plain = "Orders rose from {EV-001:comparison_orders} to {EV-001:orders}."
    assert "reason_not_first" not in _codes(plain, scope, registry, question="How did orders change?",
                                            asks=(Ask("change", measure="orders"),))
    # A revenue change still leads with what moved most.
    assert "reason_not_first" in _codes(plain, scope, registry, question="Why did revenue change?")


@needs_database
def test_a_threshold_the_question_states_may_follow_a_comparison_word_and_nothing_else_may():
    tools, registry = _tools()
    scope = _scope()
    tools.revenue_summary(scope)
    tools.calculate(scope, expression="{EV-001:current} / {EV-001:sessions}", label="Revenue per session",
                    unit="currency")
    question = "Is revenue per session above $1?"

    assert "uncited_number" not in _codes("No: revenue per session was {EV-002:value}, below $1.", scope, registry,
                                          question=question)
    assert "uncited_number" in _codes("No: revenue per session was {EV-002:value}, below $2.", scope, registry,
                                      question=question)
    assert "uncited_number" in _codes("Revenue per session was $1 and {EV-002:value}.", scope, registry,
                                      question=question)


@needs_database
def test_summary_measures_take_their_period_like_a_row_and_a_reversed_from_to_is_caught():
    tools, registry = _tools()
    scope = _scope()
    tools.revenue_summary(scope)

    assert render_answer("AOV rose from {EV-001:aov:from} to {EV-001:aov:to}.", registry) == (
        "AOV rose from $54.82 to $63.84 [EV-001].")
    assert render_answer("Revenue went from {EV-001:revenue:from} to {EV-001:revenue:current}.", registry) == (
        "Revenue went from $469.35K to $1.21M [EV-001].")
    reversed_ = "Average order value went from {EV-001:aov} to {EV-001:comparison_aov}."
    assert "periods_reversed" in _codes(reversed_, scope, registry)
    assert "periods_reversed" not in _codes(reversed_.replace("{EV-001:aov} to {EV-001:comparison_aov}",
                                                              "{EV-001:comparison_aov} to {EV-001:aov}"), scope, registry)


@needs_database
def test_an_earlier_answer_with_only_shape_issues_stands_when_a_later_repair_breaks_a_hard_check():
    question = "Which traffic source has the most sessions?"
    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False, focus="sessions",
                               asks=(Ask("segment", dimension="Traffic source", measure="sessions"),))
    shape_only = _finish("The store had {EV-002:sessions} sessions in the current period.")
    typed = _finish("Paid Search had 193,158 sessions.")
    client = ScriptedClient([
        reading,
        ToolBatch((ToolDecision("segment_breakdown", {"dimension": "Traffic source"}), ToolDecision("revenue_summary"))),
        shape_only, typed, typed,
    ])
    result = investigate(question, _tools()[0], client, context=_context(page="Acquisition"))

    assert result.status == "report"
    assert result.answer == "The store had 251,427 sessions in the current period [EV-002]."
    kept = [step.detail for step in result.trace if step.kind == "answer_kept"]
    assert kept and kept[0].startswith("an earlier answer is kept") and "uncited_number" in kept[0]
    assert "answer_by_code" not in [step.kind for step in result.trace]


@needs_database
def test_the_last_answers_valid_first_sentences_stand_before_an_earlier_answer():
    question = "Which traffic source has the most sessions?"
    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False, focus="sessions",
                               asks=(Ask("segment", dimension="Traffic source", measure="sessions"),))
    earlier = _finish("The store had {EV-002:sessions} sessions in the current period.")
    typed = _finish("Paid Search had 193,158 sessions.")
    last = _finish("Paid Search traffic had the most sessions, {EV-001:Paid Search:sessions}.\n"
                   "That was 76% of them.")
    client = ScriptedClient([
        reading,
        ToolBatch((ToolDecision("segment_breakdown", {"dimension": "Traffic source"}), ToolDecision("revenue_summary"))),
        earlier, typed, last,
    ])
    result = investigate(question, _tools()[0], client, context=_context(page="Acquisition"))

    assert result.answer == "Paid Search traffic had the most sessions, 193,158 [EV-001]."
    kept = [step.detail for step in result.trace if step.kind == "answer_kept"]
    assert kept and kept[0].startswith("the answer's first 1 sentence(s) are kept")


@needs_database
def test_from_marks_a_start_only_before_to_and_a_funnel_step_is_named_by_its_two_pages():
    tools, registry = _tools()
    scope = _scope(asks_change=False)
    tools.segment_breakdown(scope, dimension="Traffic source")
    tools.funnel_breakdown(scope)

    source = "Paid Search brought {EV-001:Paid Search:orders} orders from {EV-001:Paid Search:sessions} sessions."
    assert "current_value_as_start" not in _codes(source, scope, registry)
    change = "Paid Search sessions went from {EV-001:Paid Search:sessions} to {EV-001:Paid Search:orders}."
    assert "current_value_as_start" in _codes(change, scope, registry)
    pages = "Of the landing sessions, {EV-002:Landing → Products:conversion} went on to the products page."
    assert "label_not_named" not in _codes(pages, scope, registry)
    one_page = "Of the landing sessions, {EV-002:Landing → Products:conversion} went on."
    assert "label_not_named" in _codes(one_page, scope, registry)


@needs_database
def test_an_unknown_sentence_may_state_the_questions_threshold_and_code_writes_one_that_cannot_stand():
    question = "Was the order rate above 2% in the current period?"
    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False, focus="order_rate",
                               yes_no=True)
    answer = "Yes: Paid Social traffic converted at {EV-001:Paid Social:order_rate}, above 2%."
    paid_social = _context(filters=FilterSpec(traffic_sources=("Paid Social",)))
    threshold = FinishDecision((Claim("The data cannot show why it stayed above 2%.", "unknown"),),
                               "supported_conclusion", answer)
    stated = investigate(question, _tools()[0], ScriptedClient([
        reading, ToolDecision("segment_breakdown", {"dimension": "Traffic source"}), threshold, threshold]),
        context=paid_social)
    assert stated.status == "report", stated.issues
    assert stated.answer.startswith("Yes: Paid Social traffic converted at 4.42%, above 2% [EV-001].")

    typed = FinishDecision((Claim("The data cannot show the 15 reasons behind it.", "unknown"),),
                           "supported_conclusion", answer)
    replaced = investigate(question, _tools()[0], ScriptedClient([
        reading, ToolDecision("segment_breakdown", {"dimension": "Traffic source"}), typed, typed, typed, typed]),
        context=paid_social)
    assert replaced.status == "report", replaced.issues
    assert "unknown_replaced" in [step.kind for step in replaced.trace]
    assert any(claim.text == "The data cannot show why customers behaved this way."
               for claim in replaced.report.claims if claim.level == "unknown")


@needs_database
def test_a_summary_measure_answers_its_decomposition_term_and_reads_its_own_change():
    tools, registry = _tools()
    scope = _scope()
    tools.revenue_summary(scope)
    tools.revenue_decomposition(scope)
    answer = "Average order value rose {EV-001:aov:size}, from {EV-001:comparison:aov} to {EV-001:aov}."

    assert render_answer(answer, registry) == "Average order value rose $9.02, from $54.82 to $63.84 [EV-001]."
    codes = _codes(answer, scope, registry, question="How did AOV change?", asks=(Ask("term", term="Gross AOV"),))
    assert "asked_item_not_first" not in codes and "reason_not_first" not in codes
    assert reference_number(registry.get("EV-001"), "order_rate:change")[1] == "pp"


@needs_database
def test_a_one_row_breakdown_is_cited_without_its_label_and_not_0_percent_may_answer_the_question():
    tools, registry = _tools()
    paid_social_mobile = _scope(asks_change=False, filters=FilterSpec(traffic_sources=("Paid Social",),
                                                                       devices=("mobile",)))
    tools.segment_breakdown(paid_social_mobile, dimension="Traffic source")

    assert render_answer("This traffic had {EV-001:sessions} sessions and earned {EV-001:revenue_per_session} per "
                         "session.", registry) == "This traffic had 1,112 sessions and earned $0.74 per session [EV-001]."
    answer = "No: this traffic earned {EV-001:revenue_per_session} per session, below $1."
    assert _codes(answer, paid_social_mobile, registry, question="Is revenue per session above $1?") == []

    empty = _scope(asks_change=False, filters=FilterSpec(traffic_sources=("Paid Social",), session_types=("Repeat",)))
    tools.revenue_summary(empty)
    zero = "Yes: there were {EV-002:sessions} sessions, so the order rate is {EV-002:order_rate}, not 0%."
    assert render_answer(zero, registry) == (
        "Yes: there were 0 sessions, so the order rate is Not available, not 0% [EV-002].")
    assert "uncited_number" not in _codes(zero, empty, registry, question="Is it zero sessions, and is the rate 0%?")


def test_the_reading_can_name_any_measure_the_evidence_gives():
    from investigation.providers import ASK_MEASURES

    assert {"gross_margin", "orders", "aov", "refund_event_ratio", "net_revenue"} <= set(ASK_MEASURES)


@needs_database
def test_a_unit_written_twice_is_shown_once_and_amounts_after_alongside_need_no_parentheses():
    tools, registry = _tools()
    tools.revenue_summary(_scope())

    assert render_answer("The order rate rose {EV-001:order_rate:size} pp.", registry) == (
        "The order rate rose 1.00 pp [EV-001].")
    assert render_answer("Revenue grew alongside {EV-001:orders:size} more orders.", registry) == (
        "Revenue grew alongside 10,461 more orders [EV-001].")
