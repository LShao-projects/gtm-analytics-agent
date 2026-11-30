from dataclasses import FrozenInstanceError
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
        "为什么毛收入从2014年5月到2014年6月发生变化？",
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
