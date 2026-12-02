"""The agent's registered tools: revenue_summary, change tools for two periods, one-period tools and calculate."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pandas as pd

from dashboard.data import query_df
from dashboard.metrics import (
    PRODUCT_ROLE_VALUES,
    VALID_ORDER_SIZES,
    funnel_breakdown as funnel_by_segment,
    funnel_summary,
    overview_drivers,
    overview_kpis,
    overview_trend,
    product_performance,
    revenue_driver_contributions,
    segment_contributions as calculate_segment_contributions,
)
from dashboard.models import DatePeriod
from investigation.calculate import CALCULATION_UNITS, CalculationError, calculate as evaluate_formula
from investigation.evidence import EvidenceRecord, EvidenceRegistry
from investigation.models import ResolvedScope


SUPPORTED_SEGMENT_DIMENSIONS = (
    "Traffic source",
    "UTM source",
    "Campaign",
    "Device",
    "Session type",
)
CHANGE_TOOLS = ("revenue_decomposition", "segment_contributions", "funnel_steps", "product_refunds")
# Tools that need only the current period, so they work without a comparison period.
PERIOD_TOOLS = ("revenue_trend", "segment_breakdown", "funnel_breakdown", "product_breakdown")
# Arithmetic on values already in the evidence; it reads no data of its own.
CALCULATE = "calculate"
TOOL_NAMES = ("revenue_summary", *CHANGE_TOOLS, *PERIOD_TOOLS, CALCULATE)
# The SUPPORTED_SEGMENT_DIMENSIONS that funnel_by_segment can compare final observed conversion by (not UTM source).
FUNNEL_SEGMENT_DIMENSIONS = ("Device", "Traffic source", "Campaign", "Session type")
# The one-period tool to use instead of a change tool when the scope has no comparison period.
PERIOD_ALTERNATIVE = {
    "revenue_decomposition": "revenue_trend",
    "segment_contributions": "segment_breakdown",
    "funnel_steps": "funnel_breakdown",
    "product_refunds": "product_breakdown",
}


class ToolInputError(ValueError):
    """A tool call that its scope or arguments do not allow; the message says why."""


class UnsupportedToolError(ValueError):
    """A call to a tool name that is not registered."""


def _clean_value(value: object) -> float | int | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, int):
        return value
    return float(value)


def _kpi_payload(values: dict[str, float | int]) -> dict[str, float | int | None]:
    return {key: _clean_value(value) for key, value in values.items()}


def _needs_comparison(tool: str) -> str:
    return (f"{tool} compares two periods and the scope has no comparison period; "
            f"use {PERIOD_ALTERNATIVE[tool]} for the current period alone")


def _month_name(period: str) -> str:
    """Format a "YYYY-MM" period, such as "2014-11", as "November 2014"."""
    return DatePeriod.from_months(period, period).start.strftime("%B %Y")


class InvestigationTools:
    """Registered read-only tools over the dashboard metric layer, plus calculate; each returns an evidence record."""

    def __init__(
        self,
        database_path: str | Path,
        registry: EvidenceRegistry | None = None,
    ) -> None:
        self.database_path = Path(database_path)
        self.registry = registry or EvidenceRegistry()

    def call(
        self,
        tool_name: str,
        scope: ResolvedScope,
        **arguments: object,
    ) -> EvidenceRecord:
        """Run a registered tool by name and return its evidence record; an unknown name raises UnsupportedToolError."""
        tools: dict[str, Callable[..., EvidenceRecord]] = {
            "revenue_summary": self.revenue_summary,
            "revenue_decomposition": self.revenue_decomposition,
            "segment_contributions": self.segment_contributions,
            "funnel_steps": self.funnel_steps,
            "product_refunds": self.product_refunds,
            "revenue_trend": self.revenue_trend,
            "segment_breakdown": self.segment_breakdown,
            "funnel_breakdown": self.funnel_breakdown,
            "product_breakdown": self.product_breakdown,
            CALCULATE: self.calculate,
        }
        tool = tools.get(tool_name)
        if tool is None:
            raise UnsupportedToolError(f"Tool is not registered: {tool_name}")
        return tool(scope, **arguments)

    def _period_kpis(
        self, scope: ResolvedScope
    ) -> tuple[dict[str, float | int], dict[str, float | int] | None]:
        current = overview_kpis(
            self.database_path,
            scope.filters,
            scope.current_period,
            revenue_basis=scope.revenue_basis,
        )
        comparison = (
            overview_kpis(
                self.database_path,
                scope.filters,
                scope.comparison_period,
                revenue_basis=scope.revenue_basis,
            )
            if scope.comparison_period is not None
            else None
        )
        return current, comparison

    def revenue_summary(self, scope: ResolvedScope) -> EvidenceRecord:
        """Each period's revenue and Executive Overview measures and, with a comparison period, the revenue change."""
        current, comparison = self._period_kpis(scope)
        current_revenue = float(current["revenue"])
        comparison_revenue = (
            float(comparison["revenue"]) if comparison is not None else None
        )
        absolute_change = (
            current_revenue - comparison_revenue
            if comparison_revenue is not None
            else None
        )
        relative_change = (
            absolute_change / comparison_revenue
            if absolute_change is not None and comparison_revenue != 0
            else None
        )
        return self.registry.register(
            "revenue_summary",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "current": _kpi_payload(current),
                "comparison": _kpi_payload(comparison) if comparison else None,
                "current_revenue": current_revenue,
                "comparison_revenue": comparison_revenue,
                "absolute_change": absolute_change,
                "relative_change": relative_change,
            },
        )

    def revenue_decomposition(self, scope: ResolvedScope) -> EvidenceRecord:
        """How the revenue change splits into sessions, order rate and order value (plus recorded-refund impact for Net
        revenue), with the parts' gap to the observed change; unavailable when a period has no sessions or no orders."""
        if scope.comparison_period is None:
            raise ToolInputError(_needs_comparison("revenue_decomposition"))
        current, comparison = self._period_kpis(scope)
        assert comparison is not None
        frame = revenue_driver_contributions(
            current,
            comparison,
            revenue_basis=scope.revenue_basis,
        )
        drivers = [
            {
                "driver": str(row.driver),
                "current": _clean_value(row.current),
                "comparison": _clean_value(row.comparison),
                "value_format": str(row.value_format),
                "contribution": float(row.contribution),
            }
            for row in frame.itertuples(index=False)
        ]
        observed_change = float(current["revenue"]) - float(comparison["revenue"])
        contribution_sum = float(frame["contribution"].sum())
        return self.registry.register(
            "revenue_decomposition",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "observed_change": observed_change,
                "contribution_sum": contribution_sum,
                "reconciliation_error": contribution_sum - observed_change,
                "available": bool(drivers),
                "drivers": drivers,
            },
        )

    def segment_contributions(
        self,
        scope: ResolvedScope,
        *,
        dimension: str = "Traffic source",
    ) -> EvidenceRecord:
        """Each segment's revenue in both periods, its change and its share of the total change, for one dimension."""
        if scope.comparison_period is None:
            raise ToolInputError(_needs_comparison("segment_contributions"))
        if dimension not in SUPPORTED_SEGMENT_DIMENSIONS:
            raise ToolInputError(f"Unsupported segment dimension: {dimension}")

        current = overview_drivers(
            self.database_path,
            scope.filters,
            scope.current_period,
            dimension=dimension,
            revenue_basis=scope.revenue_basis,
        )
        comparison = overview_drivers(
            self.database_path,
            scope.filters,
            scope.comparison_period,
            dimension=dimension,
            revenue_basis=scope.revenue_basis,
        )
        frame = calculate_segment_contributions(
            current, comparison, value_column="revenue"
        )
        segments = [
            {
                "segment": str(row.segment),
                "current": float(row.current),
                "comparison": float(row.comparison),
                "absolute_delta": float(row.absolute_delta),
                "share_of_total_delta": _clean_value(row.share_of_total_delta),
            }
            for row in frame.itertuples(index=False)
        ]
        observed_change = float(current["revenue"].sum()) - float(
            comparison["revenue"].sum()
        )
        contribution_sum = float(frame["absolute_delta"].sum())
        return self.registry.register(
            "segment_contributions",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "dimension": dimension,
                "observed_change": observed_change,
                "contribution_sum": contribution_sum,
                "reconciliation_error": contribution_sum - observed_change,
                "segments": segments,
            },
        )


    def funnel_steps(self, scope: ResolvedScope) -> EvidenceRecord:
        """Step conversion of each website-funnel step in both periods (the Website Funnel page)."""
        if scope.comparison_period is None:
            raise ToolInputError(_needs_comparison("funnel_steps"))
        current = funnel_summary(self.database_path, scope.filters, scope.current_period)
        comparison = funnel_summary(self.database_path, scope.filters, scope.comparison_period)
        steps = [
            {
                "transition": str(now.transition),
                "comparison": _clean_value(before.step_conversion),
                "current": _clean_value(now.step_conversion),
            }
            for now, before in zip(current.itertuples(), comparison.itertuples())
            if pd.notna(now.transition)
        ]
        return self.registry.register(
            "funnel_steps",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "total_comparison": _clean_value(comparison.iloc[-1]["total_conversion"]),
                "total_current": _clean_value(current.iloc[-1]["total_conversion"]),
                "steps": steps,
            },
        )

    def product_refunds(self, scope: ResolvedScope) -> EvidenceRecord:
        """Recorded refunds by product in both periods, dated when the refund was recorded."""
        if scope.comparison_period is None:
            raise ToolInputError(_needs_comparison("product_refunds"))
        products = tuple(
            query_df(self.database_path, "SELECT product_name FROM products ORDER BY product_id")["product_name"]
        )

        def refunds(period) -> dict[str, float]:
            """Recorded refunds by product in `period`, dated when each refund was recorded."""
            frame = product_performance(
                self.database_path,
                scope.filters,
                period,
                products=products,
                item_roles=tuple(PRODUCT_ROLE_VALUES),
                order_sizes=tuple(sorted(VALID_ORDER_SIZES)),
                date_basis="Refund date",
            )
            return {str(row.product): float(row.refunded_amount) for row in frame.itertuples()}

        current, comparison = refunds(scope.current_period), refunds(scope.comparison_period)
        rows = [
            {"product": name, "comparison": comparison.get(name, 0.0), "current": current.get(name, 0.0)}
            for name in products
        ]
        return self.registry.register(
            "product_refunds",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "total_comparison": sum(row["comparison"] for row in rows),
                "total_current": sum(row["current"] for row in rows),
                "products": rows,
            },
        )

    def _products(self) -> tuple[str, ...]:
        return tuple(query_df(self.database_path, "SELECT product_name FROM products ORDER BY product_id")["product_name"])

    def _month_drivers(self, scope: ResolvedScope, month: str) -> list[dict[str, object]]:
        """How the month's revenue change from the month before splits into sessions, order rate and order value
        (plus recorded-refund impact for Net revenue)."""
        current = DatePeriod.from_months(month, month)
        previous = (current.start - pd.Timedelta(days=1)).strftime("%Y-%m")
        before = DatePeriod.from_months(previous, previous)
        now = overview_kpis(self.database_path, scope.filters, current, revenue_basis=scope.revenue_basis)
        then = overview_kpis(self.database_path, scope.filters, before, revenue_basis=scope.revenue_basis)
        frame = revenue_driver_contributions(now, then, revenue_basis=scope.revenue_basis)
        return [
            {
                "driver": str(row.driver),
                "comparison": _clean_value(row.comparison),
                "current": _clean_value(row.current),
                "value_format": str(row.value_format),
                "contribution": float(row.contribution),
            }
            for row in frame.itertuples(index=False)
        ]

    def revenue_trend(self, scope: ResolvedScope) -> EvidenceRecord:
        """Revenue month by month across the current period (at least two months): the first, last, highest and lowest
        month, and the largest rise and drop from one month to the next, each split into sessions, order rate and order
        value (plus recorded-refund impact for Net revenue)."""
        if scope.current_period.month_count < 2:
            raise ToolInputError("revenue_trend needs a current period of at least two months")
        frame = overview_trend(
            self.database_path, scope.filters, scope.current_period, grain="Month", revenue_basis=scope.revenue_basis
        )
        months = [
            {
                "month": _month_name(str(row.period)),
                "period": str(row.period),
                "revenue": float(row.revenue),
                "sessions": int(row.sessions),
                "change": None if index == 0 else float(row.revenue) - float(frame["revenue"].iloc[index - 1]),
            }
            for index, row in enumerate(frame.itertuples(index=False))
        ]
        moves = [month for month in months[1:] if month["change"] is not None]
        rise = max(moves, key=lambda month: month["change"])
        drop = min(moves, key=lambda month: month["change"])

        def move(month: dict[str, object] | None) -> dict[str, object] | None:
            """The revenue change into `month` from the month before and how it splits; None when there is no month."""
            if month is None:
                return None
            index = months.index(month)
            return {
                "month": month["month"],
                "previous_month": months[index - 1]["month"],
                "comparison": months[index - 1]["revenue"],
                "current": month["revenue"],
                "change": month["change"],
                "drivers": self._month_drivers(scope, str(month["period"])),
            }

        peak = max(months, key=lambda month: month["revenue"])
        low = min(months, key=lambda month: month["revenue"])
        return self.registry.register(
            "revenue_trend",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "months": months,
                "first": {"month": months[0]["month"], "revenue": months[0]["revenue"]},
                "last": {"month": months[-1]["month"], "revenue": months[-1]["revenue"]},
                "peak": {"month": peak["month"], "revenue": peak["revenue"]},
                "low": {"month": low["month"], "revenue": low["revenue"]},
                "rise": move(rise if rise["change"] > 0 else None),
                "drop": move(drop if drop["change"] < 0 else None),
            },
        )

    def segment_breakdown(self, scope: ResolvedScope, *, dimension: str = "Traffic source") -> EvidenceRecord:
        """Each segment's revenue, share of revenue, sessions, orders, order rate and revenue per session in the current
        period, and its final observed conversion (sessions that reached the thank-you page) for the dimensions in
        FUNNEL_SEGMENT_DIMENSIONS; with a comparison period, also its sessions then and how many sessions it
        gained or lost."""
        if dimension not in SUPPORTED_SEGMENT_DIMENSIONS:
            raise ToolInputError(f"Unsupported segment dimension: {dimension}")
        frame = overview_drivers(
            self.database_path, scope.filters, scope.current_period, dimension=dimension,
            revenue_basis=scope.revenue_basis,
        )
        before: dict[str, int] = {}
        if scope.comparison_period is not None:
            earlier = overview_drivers(
                self.database_path, scope.filters, scope.comparison_period, dimension=dimension,
                revenue_basis=scope.revenue_basis,
            )
            before = {str(row.segment): int(row.sessions) for row in earlier.itertuples(index=False)}
        reached: dict[str, float | None] = {}
        if dimension in FUNNEL_SEGMENT_DIMENSIONS:
            funnel = funnel_by_segment(self.database_path, scope.filters, scope.current_period, compare_by=dimension)
            reached = {str(row.segment): _clean_value(row.conversion_rate) for row in funnel.itertuples(index=False)}
        total = float(frame["revenue"].sum()) if len(frame) else 0.0
        segments = sorted(
            (
                {
                    "segment": str(row.segment),
                    "revenue": float(row.revenue),
                    "share": float(row.revenue) / total if total else None,
                    "sessions": int(row.sessions),
                    "orders": int(row.orders),
                    "order_rate": int(row.orders) / int(row.sessions) if int(row.sessions) else None,
                    "revenue_per_session": float(row.revenue) / int(row.sessions) if int(row.sessions) else None,
                    "final_conversion": reached.get(str(row.segment)),
                    "sessions_before": before.get(str(row.segment), 0) if scope.comparison_period else None,
                    "sessions_change": int(row.sessions) - before.get(str(row.segment), 0)
                    if scope.comparison_period else None,
                }
                for row in frame.itertuples(index=False)
            ),
            key=lambda row: (-row["revenue"], row["segment"]),
        )
        return self.registry.register(
            "segment_breakdown",
            scope,
            {"revenue_basis": scope.revenue_basis, "dimension": dimension, "total": total, "segments": segments},
        )

    def funnel_breakdown(self, scope: ResolvedScope) -> EvidenceRecord:
        """Each website-funnel step in the current period: sessions that reached its first page, those that went on to
        its second page, step conversion and sessions lost; and the overall observed conversion."""
        frame = funnel_summary(self.database_path, scope.filters, scope.current_period)
        steps = [
            {
                "transition": str(row.transition),
                "reached": int(previous.sessions),
                "continued": int(row.sessions),
                "conversion": _clean_value(row.step_conversion),
                "lost": int(row.drop_off),
            }
            for previous, row in zip(frame.itertuples(), frame.iloc[1:].itertuples())
            if pd.notna(row.transition)
        ]
        return self.registry.register(
            "funnel_breakdown",
            scope,
            {
                "revenue_basis": scope.revenue_basis,
                "sessions": int(frame.iloc[0]["sessions"]),
                "total_conversion": _clean_value(frame.iloc[-1]["total_conversion"]),
                "steps": steps,
            },
        )

    def product_breakdown(self, scope: ResolvedScope) -> EvidenceRecord:
        """Each product in the current period: recorded refunds (dated when the refund was recorded) and their share,
        gross product revenue, units sold, gross margin, and the purchase-cohort refund rate (items bought in the
        period that were later refunded)."""
        products = self._products()

        def performance(basis: str):
            """Every product's current-period performance over all item roles and order sizes, dated by `basis`."""
            return product_performance(
                self.database_path,
                scope.filters,
                scope.current_period,
                products=products,
                item_roles=tuple(PRODUCT_ROLE_VALUES),
                order_sizes=tuple(sorted(VALID_ORDER_SIZES)),
                date_basis=basis,
            )

        by_refund_date = {str(row.product): row for row in performance("Refund date").itertuples()}
        cohort = {str(row.product): _clean_value(row.refund_rate) for row in performance("Purchase date").itertuples()}
        refunds = {name: float(row.refunded_amount) for name, row in by_refund_date.items()}
        total = sum(refunds.values())

        def product_row(name: str) -> dict[str, object]:
            """One product's row: refunds and their share, revenue, units, gross margin and cohort refund rate."""
            row = by_refund_date.get(name)
            return {
                "product": name,
                "refunds": refunds.get(name, 0.0),
                "share": refunds.get(name, 0.0) / total if total else None,
                "revenue": float(row.revenue) if row is not None else 0.0,
                "units": int(row.units) if row is not None else 0,
                "gross_margin": float(row.gross_margin) if row is not None else 0.0,
                "cohort_refund_rate": cohort.get(name),
            }

        rows = sorted((product_row(name) for name in products), key=lambda row: (-row["refunds"], row["product"]))
        return self.registry.register(
            "product_breakdown",
            scope,
            {"revenue_basis": scope.revenue_basis, "total": total, "products": rows},
        )

    def calculate(self, scope: ResolvedScope, *, expression: str = "", label: str = "", unit: str = "") -> EvidenceRecord:
        """Arithmetic on values already in the evidence (a share, a growth rate, a difference, a per-unit value): the
        formula reads only evidence references, and the record keeps the formula with each input's value."""
        label, expression = " ".join(str(label or "").split()), " ".join(str(expression or "").split())
        if not label:
            raise ToolInputError("Name what the calculation gives in label, such as 'Paid Search share of sessions'.")
        if unit not in CALCULATION_UNITS:
            raise ToolInputError(f"unit is one of {', '.join(CALCULATION_UNITS)}")
        try:
            result = evaluate_formula(expression, self.registry)
        except CalculationError as error:
            raise ToolInputError(str(error)) from error
        return self.registry.register(
            CALCULATE, scope, {"label": label, "expression": expression, "unit": unit, **result}
        )
