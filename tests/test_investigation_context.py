"""Resolving a question's scope from the dashboard context: periods, comparison, basis, clarifications, data limits."""

from dataclasses import FrozenInstanceError
from datetime import timedelta
from pathlib import Path

import pytest

from dashboard.data import DatabaseMetadata, partial_month_note, reporting_months
from dashboard.models import DatePeriod, FilterSpec
from investigation.context import boundary_reason, data_coverage, resolve_scope
from investigation.models import ClarificationRequest, DashboardContext, DataCoverage, ResolvedScope


MAY = DatePeriod.from_months("2014-05", "2014-05")
JUNE = DatePeriod.from_months("2014-06", "2014-06")


def _overview_context(**overrides) -> DashboardContext:
    values = {
        "page": "Executive Overview",
        "current_period": JUNE,
        "comparison_period": MAY,
        "comparison_mode": "Previous period",
        "filters": FilterSpec(traffic_sources=("Paid Search",), devices=("desktop",)),
        "primary_metric": "Revenue",
        "revenue_basis": "Gross",
        "page_controls": (("grain", "Month"),),
    }
    values.update(overrides)
    return DashboardContext(**values)


def test_short_change_question_resolves_from_dashboard_context():
    result = resolve_scope("Why did revenue change here?", _overview_context())

    assert isinstance(result, ResolvedScope)
    assert result.current_period == JUNE
    assert result.comparison_period == MAY
    assert result.revenue_basis == "Gross"
    assert result.metric == "gross_revenue"
    assert result.filters == FilterSpec(
        traffic_sources=("Paid Search",), devices=("desktop",)
    )
    assert result.revenue_basis_source == "dashboard"
    assert result.current_period_source == "dashboard"
    assert result.comparison_period_source == "dashboard"


def test_a_basis_the_reading_names_overrides_the_dashboard_basis():
    result = resolve_scope(
        "Why did net revenue change here?", _overview_context(revenue_basis="Gross"), revenue_basis="Net"
    )

    assert isinstance(result, ResolvedScope)
    assert result.revenue_basis == "Net"
    assert result.metric == "net_revenue"
    assert result.revenue_basis_source == "question"


@pytest.mark.parametrize(
    "question",
    (
        "Why did gross revenue change from May 2014 to June 2014?",
        "Why did gross revenue change from 2014-05 to 2014-06?",
        "\u4e3a\u4ec0\u4e48\u6bdb\u6536\u5165\u4ece2014\u5e745\u6708\u52302014\u5e746\u6708\u53d1\u751f\u53d8\u5316\uff1f",
    ),
)
def test_two_explicit_months_override_dashboard_periods(question):
    context = _overview_context(
        current_period=DatePeriod.from_months("2015-02", "2015-02"),
        comparison_period=DatePeriod.from_months("2015-01", "2015-01"),
    )

    result = resolve_scope(question, context)

    assert isinstance(result, ResolvedScope)
    assert result.current_period == JUNE
    assert result.comparison_period == MAY
    assert result.current_period_source == "question"
    assert result.comparison_period_source == "question"


def test_one_explicit_month_can_use_matching_dashboard_comparison():
    result = resolve_scope(
        "Why did gross revenue change in June 2014?", _overview_context()
    )

    assert isinstance(result, ResolvedScope)
    assert result.current_period == JUNE
    assert result.comparison_period == MAY
    assert result.current_period_source == "question"
    assert result.comparison_period_source == "dashboard"


def test_one_explicit_month_is_compared_with_the_month_before_when_the_page_comparison_does_not_apply():
    result = resolve_scope(
        "Why did gross revenue change in July 2014?", _overview_context()
    )

    assert isinstance(result, ResolvedScope)
    assert result.current_period == DatePeriod.from_months("2014-07", "2014-07")
    assert result.comparison_period == JUNE
    assert result.comparison_period_source == "default"


def test_a_reading_that_asks_no_change_does_not_expand_to_a_comparison():
    result = resolve_scope("What was gross revenue in June 2014?", asks_change=False, revenue_basis="Gross")

    assert isinstance(result, ResolvedScope)
    assert result.current_period == JUNE
    assert result.comparison_period is None
    assert result.requires_comparison is False


def test_two_months_are_a_comparison_even_when_the_reading_asks_no_change():
    result = resolve_scope("Gross revenue in May 2014 and June 2014", asks_change=False, revenue_basis="Gross")

    assert isinstance(result, ResolvedScope)
    assert result.comparison_period == MAY
    assert result.current_period == JUNE
    assert result.requires_comparison is True


@pytest.mark.parametrize(
    ("question", "context", "basis", "field"),
    (
        ("", None, None, "question"),
        ("Why did gross revenue change?", None, "Gross", "current_period"),
        (
            "Why did gross revenue change?",
            DashboardContext(
                page="Executive Overview",
                current_period=JUNE,
                primary_metric="Revenue",
                revenue_basis="Gross",
            ),
            "Gross",
            "comparison_period",
        ),
        ("Why did revenue change in May 2014 and June 2014?", None, None, "revenue_basis"),
        (
            "Compare gross revenue and net revenue from May 2014 to June 2014",
            None,
            "both",
            "revenue_basis",
        ),
        (
            "Compare gross revenue in April 2014, May 2014, and June 2014",
            None,
            "Gross",
            "current_period",
        ),
    ),
)
def test_missing_or_conflicting_scope_returns_one_clarification(
    question, context, basis, field
):
    result = resolve_scope(question, context, revenue_basis=basis)

    assert isinstance(result, ClarificationRequest)
    assert result.field == field
    assert result.question.count("?") == 1


def test_context_requires_comparison_period_when_comparison_mode_is_selected():
    with pytest.raises(ValueError, match="Comparison period is required"):
        DashboardContext(
            page="Executive Overview",
            current_period=JUNE,
            comparison_mode="Previous period",
        )


def test_context_rejects_period_when_comparison_mode_is_none():
    with pytest.raises(ValueError, match="Comparison period must be absent"):
        DashboardContext(
            page="Executive Overview",
            current_period=JUNE,
            comparison_period=MAY,
        )


def test_context_and_resolved_scope_are_immutable():
    context = _overview_context()
    result = resolve_scope("Why did revenue change here?", context)

    assert isinstance(result, ResolvedScope)
    with pytest.raises(FrozenInstanceError):
        context.page = "Acquisition"
    with pytest.raises(FrozenInstanceError):
        result.revenue_basis = "Net"



MAVEN_COVERAGE = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")


def test_reporting_months_drop_partial_edge_months_and_feed_the_coverage():
    metadata = DatabaseMetadata(
        Path("maven.db"), 6, "2012-03-19 08:04:16", "2015-03-19 23:59:52",
        "2015-03-19 23:59:52", "2015-03-19 23:00:00", "2015-03-19 23:00:00", None,
    )
    months = reporting_months(metadata)
    assert (months[0], months[-1], len(months)) == ("2012-04", "2015-02", 35)
    assert partial_month_note(metadata) == "Mar 2012 (source starts Mar 19); Mar 2015 (core facts end Mar 19)"
    assert data_coverage(metadata) == MAVEN_COVERAGE


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("Why did gross revenue change from May 2016 to June 2016?", "out_of_range"),
        ("Why did gross revenue change from February 2015 to March 2015?", "incomplete_month"),
        ("Why did gross revenue change from March 2012 to April 2012?", "comparison_before_coverage"),
        ("Why did gross revenue change from January 2012 to February 2012?", "out_of_range"),
        ("Why did gross revenue change from May 2014 to June 2014?", None),
    ],
)
def test_boundary_reason_follows_the_reporting_months(question, reason):
    assert boundary_reason(resolve_scope(question, revenue_basis="Gross"), MAVEN_COVERAGE) == reason


def test_without_coverage_there_is_no_boundary_check():
    scope = resolve_scope("Why did gross revenue change from May 2016 to June 2016?", revenue_basis="Gross")
    assert boundary_reason(scope, None) is None


QUARTER_PAGE = dict(page="Executive Overview", current_period=DatePeriod.from_months("2014-03", "2015-02"),
                    comparison_mode="None", revenue_basis="Gross")


def _resolved(question, asks_change=True):
    from investigation.models import DataCoverage

    coverage = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")
    return resolve_scope(question, DashboardContext(**QUARTER_PAGE, coverage=coverage), asks_change=asks_change,
                         revenue_basis="Gross")


def _months(period):
    return None if period is None else (period.start.strftime("%Y-%m"), (period.end - timedelta(days=1)).strftime("%Y-%m"))


@pytest.mark.parametrize(
    "question, asks_change, current, comparison",
    [
        ("Why did revenue change in Q1 2014?", True, ("2014-01", "2014-03"), ("2013-10", "2013-12")),
        ("2014\u5e74\u7b2c\u4e00\u5b63\u5ea6\u6536\u5165\u4e3a\u4ec0\u4e48\u53d8\u4e86", True, ("2014-01", "2014-03"), ("2013-10", "2013-12")),
        ("How did revenue in the second quarter of 2013 compare with 2013 Q1?", True, ("2013-04", "2013-06"),
         ("2013-01", "2013-03")),
        ("How did revenue change from 2013 to 2014?", True, ("2014-01", "2014-12"), ("2013-01", "2013-12")),
        ("Which month in 2013 had the highest revenue?", False, ("2013-01", "2013-12"), None),
        ("Which month in 2012 had the most revenue?", False, ("2012-04", "2012-12"), None),
        ("How did revenue change in 2013?", True, ("2013-01", "2013-12"), None),
        ("Why did gross revenue change between May and June 2014?", True, ("2014-06", "2014-06"), ("2014-05", "2014-05")),
        ("Why was June 2014 revenue lower than May?", True, ("2014-06", "2014-06"), ("2014-05", "2014-05")),
        ("Why may revenue fall in June 2014?", True, ("2014-06", "2014-06"), ("2014-05", "2014-05")),
        ("How did revenue change this quarter, and why?", True, ("2014-03", "2015-02"), None),
    ],
)
def test_a_named_month_quarter_or_year_sets_the_periods(question, asks_change, current, comparison):
    scope = _resolved(question, asks_change)
    assert isinstance(scope, ResolvedScope), scope
    assert (_months(scope.current_period), _months(scope.comparison_period)) == (current, comparison)


@pytest.mark.parametrize("question", [
    "What happened last month?", "Why did revenue fall over the past 3 months?",
    "Why did revenue change in the first week of December 2014?", "Why did revenue change in Q3?",
    "Which week had the most orders?",
])
def test_a_time_the_agent_cannot_read_as_whole_months_is_asked_about(question):
    asked = _resolved(question)
    assert isinstance(asked, ClarificationRequest) and asked.field == "current_period"
    assert "Q1 2014" in asked.question


def test_more_than_two_named_periods_are_asked_about():
    asked = _resolved("Compare June, July and August 2014")
    assert isinstance(asked, ClarificationRequest) and asked.question == "Which two periods should I compare?"


@pytest.mark.parametrize(
    "question, asks_change, note",
    [
        ("Which month in 2012 had the most revenue?", False,
         "The data covers complete months from Apr 2012 to Feb 2015, so Jan–Dec 2012 is read as Apr–Dec 2012."),
        ("Why did revenue change in Q2 2012?", True,
         "The data starts in Apr 2012, so there is no complete Jan–Mar 2012 to compare Apr–Jun 2012 with; this reads "
         "the monthly trend within Apr–Jun 2012 instead."),
        ("What made revenue jump in August 2012?", True, "Aug 2012 is compared with Jul 2012, the month before it."),
        ("Why did revenue change from May 2014 to June 2014?", True, ""),
    ],
)
def test_a_period_changed_from_what_the_question_asked_is_explained(question, asks_change, note):
    assert _resolved(question, asks_change).note == note


def test_a_comparison_before_the_data_names_both_periods():
    from investigation.context import boundary_sentence
    from investigation.models import DataCoverage

    coverage = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")
    scope = _resolved("Why did revenue change in April 2012?")
    assert boundary_reason(scope, coverage) == "comparison_before_coverage"
    assert boundary_sentence("comparison_before_coverage", coverage, scope).startswith(
        "Apr 2012 would be compared with Mar 2012, which is before the first complete month of data (Apr 2012)")


def test_the_first_month_of_data_on_a_page_with_no_comparison_says_there_is_no_earlier_month():
    from investigation.context import boundary_sentence
    from investigation.models import DataCoverage

    coverage = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")
    april = DatePeriod.from_months("2012-04", "2012-04")
    scope = resolve_scope("Did the funnel improve?", DashboardContext("Website Funnel", april, revenue_basis="Gross", coverage=coverage))

    assert boundary_reason(scope, coverage) == "comparison_before_coverage"
    assert boundary_sentence("comparison_before_coverage", coverage, scope).startswith(
        "Apr 2012 is the first complete month of data, so there is no earlier month to compare it with.")
    may = DatePeriod.from_months("2012-05", "2012-05")
    assert isinstance(resolve_scope("Did the funnel improve?", DashboardContext("Website Funnel", may, revenue_basis="Gross", coverage=coverage)),
                      ClarificationRequest)


@pytest.mark.parametrize("question", ["How did this compare with March 2012?", "How does it compare to May 2014?",
                                      "Is this month better than June 2014?"])
def test_a_period_named_after_compare_with_is_the_comparison_for_the_pages_period(question):
    april = DatePeriod.from_months("2014-04", "2014-04")
    scope = resolve_scope(question, DashboardContext("Executive Overview", april, revenue_basis="Gross"))

    assert scope.current_period == april and scope.current_period_source == "dashboard"
    assert scope.comparison_period_source == "question" and scope.comparison_period != april


def test_a_named_month_with_no_compare_words_is_still_the_period_asked_about():
    april = DatePeriod.from_months("2014-04", "2014-04")
    scope = resolve_scope("Why did revenue change in June 2014?", DashboardContext("Executive Overview", april,
                                                                                    revenue_basis="Gross"))

    assert scope.current_period == DatePeriod.from_months("2014-06", "2014-06")
