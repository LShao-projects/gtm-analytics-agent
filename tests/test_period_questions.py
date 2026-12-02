"""Questions about one period or the trend across the page's months, asked on any page and with any setting."""

import itertools

import pytest

from dashboard.agent_panel import agent_filters
from dashboard.data import DEFAULT_DATABASE
from dashboard.filters import comparison_period
from dashboard.models import DatePeriod, FilterSpec
from investigation.context import resolve_scope
from investigation.evidence import EvidenceRegistry
from investigation.facts import FactError, render_answer
from investigation.models import Claim, ClarificationRequest, DashboardContext, ResolvedScope
from investigation.orchestrator import _needed_calls, investigate
from investigation.providers import ClassifyDecision, FinishDecision, ScriptedClient, ToolBatch, ToolDecision
from investigation.tools import CHANGE_TOOLS, PERIOD_TOOLS, InvestigationTools, ToolInputError
from investigation.validator import answer_issues

needs_database = pytest.mark.skipif(not DEFAULT_DATABASE.is_file(), reason="the real Maven database is not built")
LATEST_12 = DatePeriod.from_months("2014-03", "2015-02")


def _context(period=LATEST_12, mode="None", filters=FilterSpec(), page="Executive Overview"):
    return DashboardContext(page=page, current_period=period, comparison_period=comparison_period(period, mode),
                            comparison_mode=mode, filters=filters, revenue_basis="Gross")


def _scope(question="What made revenue drop in this chart?", asks_change=True, **context) -> ResolvedScope:
    scope = resolve_scope(question, _context(**context), asks_change=asks_change, revenue_basis="Gross")
    assert isinstance(scope, ResolvedScope)
    return scope


def test_a_change_across_several_months_with_no_comparison_reads_the_trend_but_one_month_still_asks():
    scope = _scope()
    assert scope.comparison_period is None and scope.current_period == LATEST_12
    assert _needed_calls("revenue", scope, EvidenceRegistry(), asks_change=True) == [("revenue_trend", {})]
    assert _needed_calls("revenue", scope, EvidenceRegistry(), asks_change=False) == []

    june = DatePeriod.from_months("2014-06", "2014-06")
    asked = resolve_scope("Why did revenue change?", _context(period=june), revenue_basis="Gross")
    assert isinstance(asked, ClarificationRequest) and asked.field == "comparison_period"


@needs_database
def test_the_trend_finds_the_largest_rise_and_drop_and_splits_them():
    trend = InvestigationTools(DEFAULT_DATABASE).revenue_trend(_scope()).as_dict()

    assert (trend["first"]["month"], trend["last"]["month"], trend["peak"]["month"]) == (
        "March 2014", "February 2015", "December 2014")
    assert trend["rise"]["month"] == "November 2014" and trend["rise"]["change"] == pytest.approx(24257.00)
    assert trend["drop"]["month"] == "January 2015" and trend["drop"]["change"] == pytest.approx(-12611.48)
    drivers = {row["driver"]: row["contribution"] for row in trend["drop"]["drivers"]}
    assert drivers["Sessions"] == pytest.approx(-22122.31, abs=0.01)
    assert sum(drivers.values()) == pytest.approx(-12611.48, abs=0.01)


@needs_database
def test_one_period_breakdowns_name_the_largest_row():
    tools = InvestigationTools(DEFAULT_DATABASE)
    scope = _scope("Which traffic source brings the most revenue?", asks_change=False)

    sources = tools.segment_breakdown(scope, dimension="Traffic source").as_dict()["segments"]
    assert sources[0]["segment"] == "Paid Search" and sources[0]["share"] == pytest.approx(0.778232, abs=1e-6)
    devices = {row["segment"]: row["order_rate"] for row in tools.segment_breakdown(scope, dimension="Device").as_dict()["segments"]}
    assert devices["desktop"] == pytest.approx(0.094998, abs=1e-6) and devices["mobile"] == pytest.approx(0.034494, abs=1e-6)
    steps = tools.funnel_breakdown(scope).as_dict()["steps"]
    assert max(steps, key=lambda row: row["lost"])["transition"] == "Landing → Products"
    assert steps[0]["lost"] == 106927
    products = tools.product_breakdown(scope).as_dict()["products"]
    assert products[0]["product"] == "The Original Mr. Fuzzy" and products[0]["refunds"] == pytest.approx(33843.23)


@needs_database
def test_references_into_one_period_evidence_render_and_pass_the_answer_checks():
    registry = EvidenceRegistry()
    tools = InvestigationTools(DEFAULT_DATABASE, registry)
    scope = _scope()
    tools.revenue_trend(scope)
    tools.segment_breakdown(scope, dimension="Traffic source")
    answer = ("Revenue dropped most in {EV-001:drop:month}, falling {EV-001:drop} from {EV-001:drop:previous_month}, "
              "mostly because sessions fell from {EV-001:drop:Sessions:from} to {EV-001:drop:Sessions:to}, which cost "
              "{EV-001:drop:Sessions}.\n"
              "Paid Search brings the most revenue ({EV-002:Paid Search}, {EV-002:Paid Search:share}).")

    assert render_answer(answer, registry) == (
        "Revenue dropped most in January 2015, falling $12.61K (8.71%) from December 2014, mostly because sessions fell "
        "from 29,722 to 25,337, which cost $22.12K [EV-001]. Paid Search brings the most revenue ($945.13K, 77.82% of "
        "Gross revenue) [EV-002]."
    )
    assert answer_issues(answer, scope, registry) == []
    with pytest.raises(FactError, match="name a point"):
        render_answer("Revenue was {EV-001:January 2015}.", registry)
    unnamed = "Revenue fell most in {EV-001:drop:month} ({EV-001:drop:Order rate})."
    assert "label_not_named" in [issue.code for issue in answer_issues(unnamed, scope, registry)]


@needs_database
def test_a_trend_question_with_no_comparison_gets_a_report_and_code_adds_the_trend():
    question = "What made revenue drop in this chart?"
    answer = ("Revenue dropped most in {EV-002:drop:month}, falling {EV-002:drop}, mostly because sessions fell, which "
              "cost {EV-002:drop:Sessions}.")
    finish = FinishDecision((Claim("The data cannot show why fewer people visited.", "unknown"),),
                            "supported_conclusion", answer)
    client = ScriptedClient([ClassifyDecision("supported_investigation", revenue_basis="Gross"),
                             ToolDecision("revenue_summary"), finish, finish])
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())

    result = investigate(question, tools, client, context=_context())

    assert result.status == "report", result.issues
    assert [record.tool_name for record in result.evidence] == ["revenue_summary", "revenue_trend"]
    assert result.answer.startswith("Revenue dropped most in January 2015, falling $12.61K (8.71%)")
    assert any(claim.fact == "period_fact" for claim in result.report.claims)


@needs_database
def test_code_writes_a_one_period_answer_when_the_model_writes_none():
    question = "Which traffic source brings the most revenue?"
    client = ScriptedClient([
        ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False),
        ToolDecision("segment_breakdown", {"dimension": "Traffic source"}),
        FinishDecision((Claim("The data cannot show why.", "unknown"),), "supported_conclusion", ""),
    ])
    result = investigate(question, InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry()), client,
                         context=_context(mode="Previous period"))

    assert result.status == "report"
    assert result.report.scope.comparison_period is None
    assert result.answer == "Paid Search traffic brought the most Gross revenue ($945.13K, 77.82% of Gross revenue) [EV-001]."


# Every page setting: windows, comparisons, filters (including the Acquisition page's own), revenue bases and question
# shapes. A scope either resolves or asks for the comparison only when one month has nothing to compare with; every
# tool that fits the scope returns evidence, and a change tool without a comparison says which tool to use instead.
WINDOWS = (("2014-06", "2014-06"), ("2012-04", "2012-04"), ("2014-03", "2015-02"), ("2012-04", "2015-02"))
COMPARES = ("None", "Previous period", "Previous year")
FILTERS = (
    FilterSpec(), FilterSpec(traffic_sources=("Paid Social",)), FilterSpec(devices=("mobile",)),
    FilterSpec(campaigns=("brand",)), FilterSpec(session_types=("New",)), FilterSpec(ad_contents=("g_ad_2",)),
    FilterSpec(referrer_types=("Organic",)), FilterSpec(traffic_sources=("Paid Social",), devices=("desktop",)),
)
QUESTIONS = (("Why did revenue change?", True), ("What made revenue jump in August 2012?", True),
             ("Which traffic source brings the most revenue?", False))


@needs_database
@pytest.mark.parametrize("window, compare", list(itertools.product(WINDOWS, COMPARES)), ids=str)
def test_every_setting_resolves_and_every_fitting_tool_returns_evidence(window, compare):
    tools = InvestigationTools(DEFAULT_DATABASE)
    period = DatePeriod.from_months(*window)
    settings = [(FilterSpec(), "Net"), *((filters, "Gross") for filters in FILTERS)]
    for (filters, basis), (question, asks_change) in itertools.product(settings, QUESTIONS):
        context = DashboardContext(page="Acquisition", current_period=period, comparison_period=comparison_period(period, compare),
                                   comparison_mode=compare, filters=filters, revenue_basis=basis)
        scope = resolve_scope(question, context, asks_change=asks_change, revenue_basis=basis)
        if isinstance(scope, ClarificationRequest):
            assert (scope.field, compare, window[0] == window[1], "August" not in question, asks_change) == (
                "comparison_period", "None", True, True, True), (question, window, compare)
            continue
        # Every tool on the unfiltered scope; on a filtered one, the tools that read the filters differently.
        # The funnel tools take about a second each, so they run once per window and comparison.
        every = filters == FilterSpec()
        funnel = every and basis == "Net" and question == QUESTIONS[0][0]
        chosen = [tool for tool in (*CHANGE_TOOLS, *PERIOD_TOOLS) if funnel or "funnel" not in tool]
        for tool in chosen if every else ("revenue_decomposition", "revenue_trend", "segment_breakdown"):
            arguments = {"dimension": "Device"} if "segment" in tool else {}
            if tool in CHANGE_TOOLS and scope.comparison_period is None:
                with pytest.raises(ToolInputError, match="use "):
                    tools.call(tool, scope, **arguments)
            elif tool == "revenue_trend" and scope.current_period.month_count < 2:
                with pytest.raises(ToolInputError, match="at least two months"):
                    tools.call(tool, scope, **arguments)
            else:
                tools.call(tool, scope, **arguments)


def test_the_agent_applies_acquisition_filters_and_lists_page_controls_it_cannot_apply():
    filters, unapplied = agent_filters(
        "Acquisition", FilterSpec(devices=("mobile",)),
        {"ad_contents": ("g_ad_2",), "referrers": None, "landings": ("/lander-2",)},
    )
    assert (filters.devices, filters.ad_contents, filters.referrer_types) == (("mobile",), ("g_ad_2",), None)
    assert unapplied == ("Landing page: /lander-2",)

    _, unapplied = agent_filters("Website Funnel", FilterSpec(), {"landings": None, "products": ("/the-original-mr-fuzzy",),
                                                                   "version": "/billing-2"})
    assert unapplied == ("Product-detail page: /the-original-mr-fuzzy", "Billing path: /billing-2")
    _, unapplied = agent_filters("Products & Refunds", FilterSpec(), {
        "product_scope": "All products", "role_scope": "Primary", "size_scope": "All order sizes", "basis": "Refund date"})
    assert unapplied == ("Item role: Primary",)
    _, unapplied = agent_filters("Executive Overview", FilterSpec(), {"grain": "Week", "basis": "Gross"})
    assert unapplied == ("Time grain: Week (the agent reads months)",)
    assert agent_filters("Executive Overview", FilterSpec(), {"grain": "Month"})[1] == ()


def _graded(case_id: str, decisions: list):
    from evaluation.grader import grade
    from evaluation.judge import Verdict
    from evaluation.run_eval import context_for, load_cases

    case = load_cases()[case_id]
    client = ScriptedClient(decisions)
    result = investigate(case["question"], InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry()), client,
                         context=context_for(case["page"]))
    return grade(case, result, judge=lambda criterion, source, answer: Verdict("PASS", "", ""))


@needs_database
def test_the_grader_passes_a_right_trend_answer_and_fails_one_about_the_wrong_month():
    unknown = (Claim("The data cannot show why fewer people visited.", "unknown"),)
    right = FinishDecision(unknown, "supported_conclusion",
                           "Revenue dropped most in {EV-001:drop:month}, falling {EV-001:drop}, mostly because sessions "
                           "fell, which cost {EV-001:drop:Sessions}.")
    wrong = FinishDecision(unknown, "supported_conclusion", "Revenue peaked in {EV-001:peak:month} at {EV-001:peak}.")
    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross")
    trend = ToolDecision("revenue_trend")

    assert _graded("G-01a", [reading, trend, right]).passed
    failed = _graded("G-01a", [reading, trend, wrong, wrong])
    assert not failed.passed and not failed.checks["month"]


@needs_database
def test_the_grader_checks_a_breakdown_names_the_largest_row():
    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False)
    call = ToolDecision("segment_breakdown", {"dimension": "Traffic source"})
    unknown = (Claim("The data cannot show why.", "unknown"),)
    right = FinishDecision(unknown, "supported_conclusion",
                           "Paid Search brings the most revenue ({EV-001:Paid Search}, {EV-001:Paid Search:share}).")

    graded = _graded("G-05", [reading, call, right])
    assert graded.passed, graded.checks


def test_numbers_left_without_words_are_sent_back():
    from investigation.validator import _numbers_without_words

    assert _numbers_without_words("Sessions fell, which softened it {EV-001:drop} {EV-001:drop:Sessions}.")
    assert _numbers_without_words("The rise came mostly from sessions. {EV-001:rise:month}")
    assert not _numbers_without_words("Paid Search led ({EV-001:Paid Search}, {EV-001:Paid Search:share}).")
    assert not _numbers_without_words("Paid Search and new visitors fell the most {EV-003} {EV-006}.")


def test_the_reading_of_a_question_sees_the_page_filters():
    from investigation.prompts import build_prompt

    client = ScriptedClient([ClassifyDecision("unanswerable_from_data", "data", "x")])
    investigate("When did Paid Social revenue peak?", InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry()), client,
                context=_context(filters=FilterSpec(traffic_sources=("Paid Social",))))
    prompt = build_prompt(client.views[0])
    assert "The page the question is asked on: current Mar 1, 2014–Feb 28, 2015, comparison none" in prompt
    assert "traffic_sources=Paid Social" in prompt


@needs_database
def test_code_answers_an_order_rate_comparison_with_order_rates():
    client = ScriptedClient([
        ClassifyDecision("supported_investigation", revenue_basis="Gross", asks_change=False, focus="order_rate"),
        ToolDecision("segment_breakdown", {"dimension": "Device"}),
        FinishDecision((Claim("The data cannot show why.", "unknown"),), "supported_conclusion", ""),
    ])
    result = investigate("How does the order rate compare between mobile and desktop?",
                         InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry()), client, context=_context())

    assert result.answer == "Desktop devices have the highest order rate (9.50%) and mobile devices the lowest (3.45%) [EV-001]."


def test_the_panel_says_which_page_controls_the_agent_does_not_apply_before_a_question():
    from streamlit.testing.v1 import AppTest

    def page(database_path):
        from dashboard.agent_panel import render_agent_panel
        from dashboard.models import DatePeriod, FilterSpec

        render_agent_panel(database_path, "Website Funnel", DatePeriod.from_months("2014-05", "2014-05"),
                           "Previous period", FilterSpec(), {"landings": ("/lander-2",), "products": None, "version": "All"})

    app = AppTest.from_function(page, args=(str(DEFAULT_DATABASE),), default_timeout=30).run()
    assert not app.exception
    assert "Not applied by the agent: Landing page: /lander-2." in [caption.value for caption in app.caption]


def _latest_year(comparison: bool):
    period = DatePeriod.from_months("2014-03", "2015-02")
    context = DashboardContext(
        "Acquisition", period, DatePeriod.from_months("2013-03", "2014-02") if comparison else None,
        "Previous period" if comparison else "None", FilterSpec(), None, "Gross",
    )
    return resolve_scope("Which product sold most?", context, asks_change=comparison)


def test_a_product_breakdown_gives_revenue_units_margin_and_cohort_refund_rate():
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    record = tools.product_breakdown(_latest_year(False))
    row = next(row for row in record.as_dict()["products"] if row["product"] == "The Original Mr. Fuzzy")

    assert (row["units"], round(row["revenue"], 2), round(row["gross_margin"], 2)) == (13313, 665516.87, 406046.5)
    assert round(row["cohort_refund_rate"], 6) == 0.051078
    answer = ("Mr. Fuzzy brought the most revenue, {EV-001:The Original Mr. Fuzzy:revenue}, with a gross margin of "
              "{EV-001:The Original Mr. Fuzzy:gross_margin} and a purchase-cohort refund rate of "
              "{EV-001:The Original Mr. Fuzzy:cohort_refund_rate}.")
    assert render_answer(answer, tools.registry) == (
        "Mr. Fuzzy brought the most revenue, $665.52K, with a gross margin of $406.05K and a purchase-cohort refund "
        "rate of 5.11% [EV-001]."
    )


def test_a_segment_breakdown_with_a_comparison_gives_each_segments_change_in_sessions():
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    tools.segment_breakdown(_latest_year(True), dimension="UTM source")

    assert render_answer("gsearch gained the most sessions, {EV-001:gsearch:sessions_change}, up from "
                         "{EV-001:gsearch:sessions_before}.", tools.registry) == (
        "gsearch gained the most sessions, 72,496, up from 88,261 [EV-001]."
    )
    assert render_answer("gsearch moved most ({EV-001:gsearch:sessions_change}).", tools.registry) == (
        "gsearch moved most (+72,496) [EV-001]."
    )


def test_a_change_in_sessions_cannot_be_cited_without_a_comparison_period():
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    tools.segment_breakdown(_latest_year(False), dimension="UTM source")

    with pytest.raises(FactError, match="no comparison period"):
        render_answer("gsearch gained {EV-001:gsearch:sessions_change}.", tools.registry)


def test_a_which_utm_source_question_must_name_a_utm_source_first():
    from investigation.validator import asked_item

    scope = _latest_year(True)
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    tools.segment_breakdown(scope, dimension="UTM source")
    question = "Which UTM source increased sessions the most?"

    assert asked_item(question) == ("segment", "UTM source")
    codes = lambda answer: {issue.code for issue in answer_issues(answer, scope, tools.registry, question=question)}
    assert "asked_item_not_first" in codes("Sessions rose across sources, led by search {EV-001}.")
    assert "asked_item_not_first" not in codes("gsearch gained the most sessions, {EV-001:gsearch:sessions_change}.")


def test_a_segment_breakdown_gives_revenue_per_session_and_the_funnel_pages_final_conversion():
    from dashboard.metrics import funnel_breakdown

    scope = _latest_year(False)
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    rows = {row["segment"]: row for row in tools.segment_breakdown(scope, dimension="Campaign").as_dict()["segments"]}
    funnel = funnel_breakdown(DEFAULT_DATABASE, FilterSpec(), scope.current_period, compare_by="Campaign")

    for row in funnel.itertuples():
        assert rows[row.segment]["final_conversion"] == pytest.approx(row.conversion_rate)
    assert rows["brand"]["revenue_per_session"] == pytest.approx(rows["brand"]["revenue"] / rows["brand"]["sessions"])
    assert rows["nonbrand"]["final_conversion"] != pytest.approx(rows["nonbrand"]["order_rate"], abs=1e-6)
    utm = tools.segment_breakdown(scope, dimension="UTM source").as_dict()["segments"]
    assert all(row["final_conversion"] is None for row in utm)


def test_an_empty_selection_says_no_sessions_reached_the_funnel_instead_of_naming_a_step():
    from investigation.facts import _render_period_fact

    empty = resolve_scope("What are the current sessions?", DashboardContext(
        "Acquisition", DatePeriod.from_months("2014-03", "2015-02"), None, "None",
        FilterSpec(ad_contents=("g_ad_2",), referrer_types=("Organic",)), None, "Gross"), asks_change=False)
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    funnel = tools.funnel_breakdown(empty)

    text = _render_period_fact(funnel, funnel.as_dict(), None)
    assert text.startswith("No sessions") and "reached the website funnel" in text
    assert "lost the most" not in text


def test_a_current_period_breakdown_value_cannot_follow_from():
    scope = _latest_year(True)
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    tools.segment_breakdown(scope, dimension="Device")

    def codes(answer):
        return {issue.code for issue in answer_issues(answer, scope, tools.registry)}

    assert "current_value_as_start" in codes("Mobile revenue fell from {EV-001:mobile} this year.")
    assert "current_value_as_start" not in codes("Mobile sessions grew from {EV-001:mobile:sessions_before}.")
    assert "current_value_as_start" not in codes("Mobile brought {EV-001:mobile} this year.")


def test_a_code_written_answer_for_an_empty_selection_says_there_were_no_sessions():
    from investigation.facts import compose_answer, render_answer

    empty = resolve_scope("What are the current sessions and revenue?", DashboardContext(
        "Acquisition", DatePeriod.from_months("2014-03", "2015-02"), None, "None",
        FilterSpec(ad_contents=("g_ad_2",), referrer_types=("Organic",)), None, "Gross"), asks_change=False)
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    summary = tools.revenue_summary(empty)
    claims = (Claim("", "verified_fact", (summary.evidence_id,), "revenue_change"),)

    answer = render_answer(compose_answer(claims, tools.registry), tools.registry)
    assert answer.startswith("There were no sessions and no orders from ad content g_ad_2")
    assert "Gross revenue" in answer and "$0.00" in answer


@needs_database
def test_a_time_that_restates_the_pages_own_periods_reads_them_and_any_other_still_asks():
    from investigation.orchestrator import _unapplied_control_asked

    six = DatePeriod.from_months("2014-09", "2015-02")
    previous_year = _context(period=six, mode="Previous year")
    for question in ("What was the order rate in each period and the change versus the previous year?",
                     "Over the last six months, how did the order rate change?"):
        scope = resolve_scope(question, previous_year, asks_change=True, revenue_basis="Gross")
        assert isinstance(scope, ResolvedScope) and scope.current_period == six
        assert scope.comparison_period == DatePeriod.from_months("2013-09", "2014-02")
    for context, question in ((previous_year, "What happened last week?"),
                              (previous_year, "How did revenue change over the last 3 months?"),
                              (_context(period=six, mode="Previous period"), "Versus the previous year, how did it change?")):
        assert isinstance(resolve_scope(question, context, asks_change=True, revenue_basis="Gross"), ClarificationRequest)

    march = DatePeriod.from_months("2013-03", "2013-03")
    for context, question, comparison in (
            (_context(period=march, mode="Previous period"), "Why did gross revenue change from last month?", "2013-02"),
            (_context(period=march, mode="Previous period"), "Why did it change compared with the previous month?",
             "2013-02"),
            (_context(period=DatePeriod.from_months("2013-01", "2013-03"), mode="Previous period"),
             "How did revenue change from last quarter?", ("2012-10", "2012-12"))):
        scope = resolve_scope(question, context, asks_change=True, revenue_basis="Gross")
        assert isinstance(scope, ResolvedScope), question
        assert scope.comparison_period == DatePeriod.from_months(*((comparison, comparison) if isinstance(comparison, str)
                                                                   else comparison))
    twelve = _context(period=LATEST_12, mode="Previous period")
    assert isinstance(resolve_scope("What happened last month?", twelve, asks_change=True, revenue_basis="Gross"),
                      ClarificationRequest)
    no_comparison = resolve_scope("Why did revenue change from last month?", _context(period=march, mode="None"),
                                  asks_change=True, revenue_basis="Gross")
    assert isinstance(no_comparison, ClarificationRequest) and no_comparison.field == "comparison_period"

    purchase_date = DashboardContext(
        page="Products & Refunds", current_period=LATEST_12, comparison_period=None, comparison_mode="None",
        filters=FilterSpec(), revenue_basis="Gross",
        unapplied_controls=("Refund basis: Purchase date (the agent dates refunds by refund date)",))
    definition = "Why does the refund amount change when I switch from Purchase date to Refund date?"
    assert _unapplied_control_asked(definition, purchase_date, selection_only=True) is None
    assert _unapplied_control_asked("What were Purchase date refunds for each product?", purchase_date) == (
        "Refund basis", "Purchase date")
