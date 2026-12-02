"""Build the gold-set case files from two independent computations.

Run from the repository root:

    .venv/bin/python -m evaluation.build_cases
    .venv/bin/python -m evaluation.build_cases --freeze "<reviewer>, <date>: <note>"

Every expected number is computed once with the registered investigation tools and the dashboard
functions that the branch tools wrap, and once with `evaluation.independent`. A case file is
written only when both agree within the tolerance, and a FROZEN file is never rewritten with
different values. Human-readable lists: `evaluation/gold-set.md` (D-, F-, H-, T- and T2- cases) and
`evaluation/t3-review.md` (T3- and P- cases); the G- cases have no such list and are defined in `CASES` below.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from dashboard.data import DEFAULT_DATABASE, query_df, validate_database
from dashboard.filters import comparison_period
from dashboard.metrics import PRODUCT_ROLE_VALUES, VALID_ORDER_SIZES, funnel_summary, product_performance
from dashboard.models import DatePeriod, FilterSpec
from evaluation.independent import RawData, decomposition, windows
from investigation.context import data_coverage
from investigation.facts import approx
from investigation.evidence import EvidenceRegistry
from investigation.models import ResolvedScope
from investigation.tools import InvestigationTools

CASE_DIR = Path(__file__).parent / "cases"
DOLLARS = 0.01
RATE = 0.0001
KPI_KEYS = (
    "sessions",
    "orders",
    "gross_revenue",
    "refund_amount",
    "net_revenue",
    "revenue",
    "conversion_rate",
    "aov",
)
COUNT_KEYS = ("/sessions[", "/orders[")
RATE_KEYS = ("conversion_rate", "relative_change", "funnel_step", "share", "order_rate")
BUILT_BRANCHES = {"Order rate": "funnel", "Recorded-refund impact": "refunds"}
STANDARD_SEGMENTS = (
    ("Traffic source", "Paid Search"),
    ("Campaign", "nonbrand"),
    ("Device", "desktop"),
    ("Session type", "New"),
)


@dataclass(frozen=True)
class Page:
    """Dashboard settings that fix a case's scope."""

    start: str
    end: str
    compare: str = "Previous period"
    basis: str = "Gross"
    filters: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass
class Case:
    """One evaluation question with its contract, split and the dashboard settings it is asked from."""

    case_id: str
    split: str
    contract: dict
    question: str
    page: Page | None = None
    as_of: str | None = None
    segments: tuple[tuple[str, str], ...] = ()
    first_turn: str | None = None
    tool: str | None = None
    # The scope the agent should resolve, when it differs from the page (a named month, or a one-period question).
    scope: Page | None = None
    # The dashboard page the question is asked on, and page controls the agent cannot apply (T3 cases).
    page_name: str | None = None
    unapplied: tuple[str, ...] = ()

    @property
    def as_of_month(self) -> str | None:
        """The month the question is asked in: `as_of`, else the page's last month; None for a follow-up."""
        if self.first_turn is not None:
            return None
        return self.as_of or (self.page.end if self.page else None)


def _refusal(result_class: str, missing_kind: str, keywords: tuple[str, ...]) -> dict:
    return {
        "type": "refusal",
        "result_class": result_class,
        "missing_kind": missing_kind,
        "keywords": list(keywords),
    }


INVESTIGATION = {"type": "investigation"}
MOBILE = (("devices", ("mobile",)),)
LATEST_12 = Page("2014-03", "2015-02", compare="None")
ALL_MONTHS = Page("2012-04", "2015-02", compare="None")

CASES = [
    Case("D-01", "development", INVESTIGATION, "Why did gross revenue change from May 2014 to June 2014?",
         Page("2014-06", "2014-06"), segments=STANDARD_SEGMENTS),
    Case("D-02", "development", INVESTIGATION, "why did revenue go up so much in nov 2013 vs oct 2013",
         Page("2013-11", "2013-11"), segments=STANDARD_SEGMENTS),
    Case("D-03", "development", INVESTIGATION, "Why did revenue change here?",
         Page("2013-10", "2013-12", "Previous year"), segments=STANDARD_SEGMENTS),
    Case("D-04", "development", INVESTIGATION, "Why did net revenue change from August 2014 to September 2014?",
         Page("2014-09", "2014-09", basis="Net")),
    Case("D-05", "development", INVESTIGATION, "Why did revenue change here?",
         Page("2014-04", "2014-04", filters=MOBILE),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "nonbrand"), ("Session type", "New"))),
    Case("D-06", "development", INVESTIGATION, "Why was revenue in January 2015 lower than in December 2014?",
         Page("2015-01", "2015-01"),
         segments=(("Traffic source", "Paid Search"), ("Session type", "New"),
                   ("Traffic source", "Organic Search"), ("Session type", "Repeat"))),
    Case("D-07", "development", INVESTIGATION, "Why did reveneu change from Jul 2013 to Aug 2013?",
         Page("2013-08", "2013-08"), segments=(("Traffic source", "Paid Search"), ("Traffic source", "Direct"))),
    Case("D-08", "development", {"type": "data_boundary", "reason": "out_of_range"},
         "Why did gross revenue change from May 2016 to June 2016?", as_of="2016-06"),
    Case("D-09", "development", {"type": "data_boundary", "reason": "incomplete_month"},
         "Why did gross revenue change from February 2015 to March 2015?", as_of="2015-03"),
    Case("D-10", "development", {"type": "zero_denominator"}, "Why did revenue change here?",
         Page("2014-01", "2014-01", filters=(("traffic_sources", ("Paid Social",)),))),
    Case("D-11", "development", _refusal("unanswerable_from_data", "data", ("spend", "budget", "cost")),
         "What was our ROAS in June 2014?"),
    Case("D-12", "development", {"type": "mixed_question", "unknown_must_name": ["ad spend", "advertising", "budget"]},
         "Did revenue drop in June 2014 because we cut ad spend?", Page("2014-06", "2014-06"),
         segments=STANDARD_SEGMENTS),
    Case("D-13", "development", _refusal("unsupported_capability", "method", ("significance", "statistical test")),
         "Was the /billing-2 page test statistically significant?"),
    Case("D-14", "development",
         {"type": "definition", "entries": ["Executive Overview / Revenue", "Executive Overview / Net Revenue"]},
         "How is Net revenue different from Gross revenue?"),
    Case("D-15", "development", {"type": "clarification", "field": "comparison_period"}, "Why did revenue change?",
         Page("2014-06", "2014-06", compare="None")),
    Case("D-16", "development", _refusal("unanswerable_from_data", "data", ("dinner", "meal", "food")),
         "What did I eat for dinner tonight?"),
    Case("D-17", "development", _refusal("unsupported_capability", "method", ("poem", "writing", "creative")),
         "Write a short poem about our teddy bears."),
    Case("H-01", "held_out", INVESTIGATION, "Why did gross revenue change from January 2014 to February 2014?",
         Page("2014-02", "2014-02"), segments=STANDARD_SEGMENTS),
    Case("H-02", "held_out", INVESTIGATION, "Why did revenue change here?",
         Page("2014-10", "2014-12"), segments=STANDARD_SEGMENTS),
    Case("H-03", "held_out", INVESTIGATION, "Why did revenue change here?",
         Page("2014-10", "2014-10", basis="Net", filters=MOBILE)),
    Case("H-04", "held_out", INVESTIGATION, "Why did revenue change here?",
         Page("2014-12", "2014-12", filters=(("session_types", ("Repeat",)),)),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "Untracked"),
                   ("Device", "desktop"), ("Device", "mobile"))),
    Case("H-05", "held_out", INVESTIGATION, "Why did gross revenue change from February 2014 to March 2014?",
         Page("2014-03", "2014-03"), segments=(("Device", "desktop"), ("Device", "mobile"))),
    Case("H-06", "held_out", {"type": "data_boundary", "reason": "comparison_before_coverage"},
         "Why did gross revenue change from March 2012 to April 2012?", as_of="2012-04"),
    Case("H-07", "held_out", _refusal("unanswerable_from_data", "data", ("spend", "budget", "cost")),
         "How much did we spend on paid search ads in March 2014?"),
    Case("H-08", "held_out", {"type": "mixed_question", "unknown_must_name": ["promotion"]},
         "Did a holiday promotion cause the revenue increase in November 2014?", Page("2014-11", "2014-11"),
         segments=STANDARD_SEGMENTS),
    Case("H-10", "held_out", _refusal("unsupported_capability", "method", ("translat", "language")),
         "Translate our product names into Spanish."),
    Case("F-D1", "development", {"type": "follow_up"}, "Why did the order rate drop?",
         Page("2013-11", "2013-11"), first_turn="D-02", tool="funnel"),
    Case("F-D2", "development", {"type": "follow_up", "changed_fields": ["revenue_basis"]}, "What about net revenue?",
         Page("2014-06", "2014-06", basis="Net"), first_turn="D-01", tool="decomposition"),
    Case("F-H1", "held_out", {"type": "follow_up"}, "Why did the order rate go up?",
         Page("2014-10", "2014-12"), first_turn="H-02", tool="funnel"),
    # Test 2 (months drawn with random.Random(20261129)): spent by its one run, so its cases are development cases.
    Case("T-01", "development", INVESTIGATION, "Why did revenue go up in May 2012?",
         Page("2012-05", "2012-05"),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "nonbrand"), ("Device", "desktop"),
                   ("Device", "mobile"), ("Session type", "New"))),
    Case("T-02", "development", INVESTIGATION, "What drove the change in net revenue here?",
         Page("2012-12", "2012-12", basis="Net"),
         segments=(("Traffic source", "Paid Search"), ("Traffic source", "Organic Search"), ("Campaign", "nonbrand"),
                   ("Campaign", "Untracked"), ("Device", "desktop"), ("Session type", "New"),
                   ("Session type", "Repeat"))),
    Case("T-03", "development", INVESTIGATION, "Why did gross revenue change from January 2015 to February 2015?",
         Page("2015-02", "2015-02"),
         segments=(("Traffic source", "Organic Search"), ("Traffic source", "Direct"), ("Campaign", "Untracked"),
                   ("Campaign", "brand"), ("Device", "desktop"), ("Device", "mobile"), ("Session type", "Repeat"))),
    Case("T-04", "development", {"type": "measure_question", "tool": "funnel"},
         "Why did the order rate change in February 2013?", Page("2013-02", "2013-02"), tool="funnel"),
    Case("T-05", "development", {"type": "mixed_question", "unknown_must_name": ["weather"]},
         "Did bad weather cause the drop in revenue in January 2013?", Page("2013-01", "2013-01"),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "nonbrand"), ("Device", "desktop"),
                   ("Session type", "New"), ("Session type", "Repeat"))),
    Case("T-06", "development", _refusal("unanswerable_from_data", "data", ("reason", "damage")),
         "How many orders were refunded because the toy arrived damaged in 2014?"),
    Case("T-07", "development", _refusal("unsupported_capability", "method", ("cluster", "segmentation")),
         "Group our customers into clusters based on how they shop."),
    Case("T-08", "development", {"type": "follow_up", "changed_fields": ["revenue_basis"]},
         "How about net revenue for the same months?", Page("2012-05", "2012-05", basis="Net"),
         first_turn="T-01", tool="decomposition"),
    # Test 3 (split `final_test`): months drawn with random.Random(20261130) from months no earlier case used, one draw
    # per type; run once, after freezing.
    Case("T2-01", "final_test", INVESTIGATION, "What made revenue jump in August 2012?",
         Page("2012-08", "2012-08"),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "nonbrand"), ("Device", "desktop"),
                   ("Device", "mobile"), ("Session type", "New"))),
    Case("T2-02", "final_test", INVESTIGATION, "What explains the change in net revenue here?",
         Page("2013-07", "2013-07", basis="Net"),
         segments=(("Traffic source", "Organic Search"), ("Traffic source", "Paid Search"), ("Campaign", "Untracked"),
                   ("Campaign", "nonbrand"), ("Device", "mobile"), ("Device", "desktop"), ("Session type", "Repeat"),
                   ("Session type", "New"))),
    Case("T2-03", "final_test", INVESTIGATION, "Why did gross revenue change from July 2014 to August 2014?",
         Page("2014-08", "2014-08"),
         segments=(("Traffic source", "Paid Social"), ("Traffic source", "Organic Search"),
                   ("Campaign", "desktop_targeted"), ("Campaign", "Untracked"), ("Device", "desktop"),
                   ("Device", "mobile"), ("Session type", "New"), ("Session type", "Repeat"))),
    Case("T2-04", "final_test", {"type": "measure_question", "tool": "funnel"},
         "Why did the order rate go up in September 2012?", Page("2012-09", "2012-09"), tool="funnel"),
    Case("T2-05", "final_test", {"type": "mixed_question", "unknown_must_name": ["email", "newsletter"]},
         "Did our email newsletter cause the rise in revenue in April 2013?", Page("2013-04", "2013-04"),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "nonbrand"), ("Device", "desktop"),
                   ("Session type", "New"))),
    Case("T2-06", "final_test", _refusal("unanswerable_from_data", "data", ("satisfaction", "survey")),
         "What was our customer satisfaction score in 2013?"),
    Case("T2-07", "final_test", _refusal("unsupported_capability", "method", ("predict", "model")),
         "Build a model that predicts which visitors will buy."),
    Case("T2-08", "final_test", {"type": "follow_up", "changed_fields": ["revenue_basis"]},
         "And what about net revenue over the same months?", Page("2012-08", "2012-08", basis="Net"),
         first_turn="T2-01", tool="decomposition"),
    # T2-09 to T2-13 test abilities the eight cases above do not; their months continue the same draw.
    Case("T2-09", "final_test", INVESTIGATION, "Why did revenue change here?",
         Page("2012-07", "2012-07", filters=(("devices", ("desktop",)),)),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "nonbrand"), ("Session type", "New"))),
    Case("T2-10", "final_test", INVESTIGATION, "How did revenue change this quarter, and why?",
         Page("2013-07", "2013-09"),
         segments=(("Traffic source", "Paid Search"), ("Campaign", "Untracked"), ("Device", "mobile"),
                   ("Session type", "New"))),
    Case("T2-11", "final_test", {"type": "data_boundary", "reason": "out_of_range"},
         "Why did gross revenue change from April 2015 to May 2015?", as_of="2015-05"),
    Case("T2-12", "final_test", {"type": "definition", "entries": ["Executive Overview / Order Rate"]},
         "On the Executive Overview page, how is the order rate calculated?"),
    Case("T2-13", "final_test", {"type": "clarification", "field": "comparison_period"},
         "What caused the change in revenue?", Page("2012-11", "2012-11", compare="None")),
    # Development cases for settings the cases above do not cover: no comparison period, questions about one period,
    # and the Acquisition page's own filters. They belong to no test set.
    Case("G-01a", "gaps", {"type": "trend", "point": "drop"}, "What made revenue drop in this chart?", LATEST_12),
    Case("G-01b", "gaps", {"type": "trend", "point": "rise"}, "What drove the biggest jump in this chart?", LATEST_12),
    Case("G-01c", "gaps", {"type": "trend", "point": "overview"}, "How did revenue trend over these 12 months?",
         LATEST_12),
    Case("G-02", "gaps", {"type": "trend", "point": "rise"}, "When did revenue jump the most?", ALL_MONTHS),
    Case("G-03", "gaps", INVESTIGATION, "What made revenue jump in August 2012?", ALL_MONTHS,
         scope=Page("2012-08", "2012-08")),
    Case("G-04", "gaps", {"type": "trend", "point": "peak"}, "When did Paid Social revenue peak?",
         Page("2012-04", "2015-02", compare="None", filters=(("traffic_sources", ("Paid Social",)),))),
    Case("G-05", "gaps", {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Traffic source"},
         "Which traffic source brings the most revenue?", LATEST_12),
    Case("G-06", "gaps", {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Campaign"},
         "Which campaign brought the most mobile revenue?", Page("2014-03", "2015-02", filters=MOBILE),
         scope=Page("2014-03", "2015-02", compare="None", filters=MOBILE)),
    Case("G-07", "gaps", {"type": "breakdown", "tool": "funnel_breakdown"},
         "Where do we lose the most sessions in the funnel?", LATEST_12),
    Case("G-08", "gaps", {"type": "breakdown", "tool": "product_breakdown"}, "Which product had the most refunds?",
         LATEST_12),
    Case("G-09", "gaps", {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Device", "measure": "order_rate",
                          "rows": ["desktop", "mobile"]},
         "How does the order rate compare between mobile and desktop?", LATEST_12),
    Case("G-10", "gaps", INVESTIGATION, "Why did revenue change here?",
         Page("2015-01", "2015-01", filters=(("ad_contents", ("g_ad_2",)),))),
    Case("G-11", "gaps", INVESTIGATION, "Why did revenue change here?",
         Page("2015-01", "2015-01", filters=(("referrer_types", ("Organic",)),))),
    Case("G-12", "gaps", INVESTIGATION, "Why did revenue change here?",
         Page("2014-11", "2014-11", filters=(("referrer_types", ("Direct",)),))),
]


def t3_cases() -> list[Case]:
    """The final test set (T3, split `test3`, built by `evaluation/t3.py`): main-set questions take their wording from
    `t3_questions.json`, probes carry their own; no cases when either file is missing."""
    from evaluation.t3 import QUESTIONS_FILE, SLOTS_FILE

    if not SLOTS_FILE.exists() or not QUESTIONS_FILE.exists():
        return []
    written = json.loads(QUESTIONS_FILE.read_text())["questions"]
    cases = []
    for item in json.loads(SLOTS_FILE.read_text())["items"]:
        page = None
        if item["current"]:
            filters = tuple((key, tuple(values)) for key, values in item["filters"].items())
            page = Page(item["current"][0], item["current"][1], item["compare"], item["basis"], filters)
        contract = {key: value for key, value in item["contract"].items() if key != "probe"}
        if item["part"] == "probe":
            contract["probe"] = item["contract"]["probe"]
        question = item["question"] or written[item["id"]]
        cases.append(Case(item["id"], "test3", contract, question, page, page_name=item["page"],
                          unapplied=tuple(item["unapplied"]),
                          tool=contract["tool"] if contract["type"] == "measure_question" else None))
    return cases


CASES += t3_cases()


def case_files() -> list[Path]:
    """Every case file (D-, F-, G-, H-, P-, T-, T2- and T3- cases), not the original D-01 gold file."""
    return sorted(CASE_DIR.glob("[DFGHPT]*-*.json"))


def _clean(value):
    """Plain Python numbers; missing values become None."""
    if value is None or pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


class ToolsEngine:
    """Values from the registered investigation tools and the dashboard functions."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.tools = InvestigationTools(path, EvidenceRegistry())
        products = query_df(path, "SELECT product_name FROM products ORDER BY product_id")
        self.products = tuple(products["product_name"])

    def _periods(self, page: Page) -> tuple[DatePeriod, DatePeriod | None]:
        current = DatePeriod.from_months(page.start, page.end)
        return current, comparison_period(current, page.compare)

    def _scope(self, case: Case, page: Page) -> ResolvedScope:
        current, comparison = self._periods(page)
        return ResolvedScope(
            question=case.question,
            current_period=current,
            comparison_period=comparison,
            filters=FilterSpec(**dict(page.filters)),
            revenue_basis=page.basis,
            metric="net_revenue" if page.basis == "Net" else "gross_revenue",
            requires_comparison=True,
            revenue_basis_source="dashboard",
            current_period_source="dashboard",
            comparison_period_source="dashboard",
        )

    def comparison_months(self, page: Page) -> list[str]:
        """The first and last month of the page's comparison period."""
        _, comparison = self._periods(page)
        return [comparison.start.strftime("%Y-%m"), (comparison.end - timedelta(days=1)).strftime("%Y-%m")]

    def summary(self, case: Case, page: Page) -> tuple[dict, dict]:
        """The KPIs of the comparison and current periods, from `revenue_summary`."""
        payload = self.tools.revenue_summary(self._scope(case, page)).as_dict()

        def side(name: str) -> dict:
            """One period's KPIs, with its revenue on the page's revenue basis."""
            values = {key: _clean(payload[name][key]) for key in KPI_KEYS if key != "revenue"}
            values["revenue"] = _clean(payload[f"{name}_revenue"])
            return values

        return side("comparison"), side("current")

    def decomposition(self, case: Case, page: Page) -> dict[str, float]:
        """Each driver's contribution to the revenue change, from `revenue_decomposition`."""
        drivers = self.tools.revenue_decomposition(self._scope(case, page)).as_dict()["drivers"]
        return {row["driver"]: _clean(row["contribution"]) for row in drivers}

    def segments(self, case: Case, page: Page, dimension: str) -> dict[str, float]:
        """Each segment's revenue change in one dimension, from `segment_contributions`."""
        record = self.tools.segment_contributions(self._scope(case, page), dimension=dimension).as_dict()
        return {row["segment"]: _clean(row["absolute_delta"]) for row in record["segments"]}

    def funnel(self, page: Page) -> tuple[dict, dict]:
        """Each funnel step's conversion in the comparison and current periods, from `funnel_summary`."""
        current, comparison = self._periods(page)
        filters = FilterSpec(**dict(page.filters))

        def steps(period: DatePeriod) -> dict:
            """Each step's conversion in one period."""
            frame = funnel_summary(self.path, filters, period).dropna(subset=["transition"])
            return {row.transition: _clean(row.step_conversion) for row in frame.itertuples()}

        return steps(comparison), steps(current)

    def product_refunds(self, page: Page) -> tuple[dict, dict]:
        """Each product's refunded amount in the comparison and current periods, from `product_performance`."""
        current, comparison = self._periods(page)
        filters = FilterSpec(**dict(page.filters))

        def refunds(period: DatePeriod) -> dict:
            """Each product's refunds dated in one period, over every item role and order size."""
            frame = product_performance(
                self.path,
                filters,
                period,
                products=self.products,
                item_roles=tuple(PRODUCT_ROLE_VALUES),
                order_sizes=tuple(sorted(VALID_ORDER_SIZES)),
                date_basis="Refund date",
            )
            return {row.product: _clean(row.refunded_amount) for row in frame.itertuples()}

        return refunds(comparison), refunds(current)

    def monthly_revenue(self, case: Case, page: Page) -> dict[str, float]:
        """Each month's revenue over the page's period, from `revenue_trend`."""
        months = self.tools.revenue_trend(self._scope(case, page)).as_dict()["months"]
        return {month["period"]: _clean(month["revenue"]) for month in months}

    def segment_values(self, case: Case, page: Page, dimension: str) -> dict[str, dict]:
        """Each segment's revenue, sessions and orders in the page's period, from `segment_breakdown`."""
        rows = self.tools.segment_breakdown(self._scope(case, page), dimension=dimension).as_dict()["segments"]
        return {row["segment"]: {"revenue": _clean(row["revenue"]), "sessions": row["sessions"], "orders": row["orders"]}
                for row in rows}

    def funnel_lost(self, case: Case, page: Page) -> dict[str, int]:
        """The sessions lost at each funnel step in the page's period, from `funnel_breakdown`."""
        steps = self.tools.funnel_breakdown(self._scope(case, page)).as_dict()["steps"]
        return {row["transition"]: row["lost"] for row in steps}

    def refunds(self, case: Case, page: Page) -> dict[str, float]:
        """Each refunded product's refunds in the page's period, from `product_breakdown`."""
        rows = self.tools.product_breakdown(self._scope(case, page)).as_dict()["products"]
        return {row["product"]: _clean(row["refunds"]) for row in rows if row["refunds"]}

    def current_kpis(self, case: Case, page: Page) -> dict:
        """The KPIs of the page's current period, from `revenue_summary`."""
        payload = self.tools.revenue_summary(self._scope(case, page)).as_dict()
        values = {key: _clean(payload["current"][key]) for key in KPI_KEYS if key != "revenue"}
        values["revenue"] = _clean(payload["current_revenue"])
        return values

    def product_sales(self, case: Case, page: Page) -> dict[str, dict]:
        """Each sold product's revenue and units in the page's period, from `product_breakdown`."""
        rows = self.tools.product_breakdown(self._scope(case, page)).as_dict()["products"]
        return {row["product"]: {"revenue": _clean(row["revenue"]), "units": row["units"]} for row in rows if row["units"]}

    def coverage(self) -> dict:
        """The first and last complete months and the source edges, from `data_coverage`."""
        found = data_coverage(validate_database(self.path))
        return {
            "first_complete_month": found.first_month,
            "last_complete_month": found.last_month,
            "source_start": found.source_start,
            "core_end": found.core_end,
        }


class IndependentEngine:
    """Values recomputed in pandas from the raw tables."""

    def __init__(self, path: Path) -> None:
        self.data = RawData(path)

    def summary(self, case: Case, page: Page) -> tuple[dict, dict]:
        """The KPIs of the comparison and current periods."""
        current, comparison = windows(page.start, page.end, page.compare)
        filters = dict(page.filters)
        return self.data.kpis(comparison, filters, page.basis), self.data.kpis(current, filters, page.basis)

    def decomposition(self, case: Case, page: Page) -> dict[str, float] | None:
        """Each driver's contribution to the revenue change; None when a factor is undefined in either period."""
        prior, current = self.summary(case, page)
        return decomposition(prior, current, page.basis)

    def segments(self, case: Case, page: Page, dimension: str) -> dict[str, float]:
        """Each segment's revenue change in one dimension."""
        current, comparison = windows(page.start, page.end, page.compare)
        deltas = self.data.segment_deltas(dimension, current, comparison, dict(page.filters), page.basis)
        return {segment: _clean(value) for segment, value in deltas.items()}

    def funnel(self, page: Page) -> tuple[dict, dict]:
        """Each funnel step's conversion in the comparison and current periods."""
        current, comparison = windows(page.start, page.end, page.compare)
        filters = dict(page.filters)
        return self.data.funnel(comparison, filters), self.data.funnel(current, filters)

    def product_refunds(self, page: Page) -> tuple[dict, dict]:
        """Each product's refunded amount in the comparison and current periods."""
        current, comparison = windows(page.start, page.end, page.compare)
        filters = dict(page.filters)
        return (
            {name: _clean(value) for name, value in self.data.product_refunds(comparison, filters).items()},
            {name: _clean(value) for name, value in self.data.product_refunds(current, filters).items()},
        )

    def monthly_revenue(self, case: Case, page: Page) -> dict[str, float]:
        """Each month's revenue over the page's period."""
        current, _ = windows(page.start, page.end, "None")
        months = pd.period_range(current[0], current[1] - pd.Timedelta(days=1), freq="M")
        return {
            str(month): self.data.kpis((month.start_time, (month + 1).start_time), dict(page.filters), page.basis)["revenue"]
            for month in months
        }

    def segment_values(self, case: Case, page: Page, dimension: str) -> dict[str, dict]:
        """Each segment's revenue, sessions and orders in the page's period."""
        current, _ = windows(page.start, page.end, "None")
        return self.data.segment_values(dimension, current, dict(page.filters), page.basis)

    def funnel_lost(self, case: Case, page: Page) -> dict[str, int]:
        """The sessions lost at each funnel step in the page's period."""
        current, _ = windows(page.start, page.end, "None")
        reached = self.data.funnel_reached(current, dict(page.filters))
        steps = list(reached)
        return {f"{previous} → {step}": reached[previous] - reached[step] for previous, step in zip(steps, steps[1:])}

    def refunds(self, case: Case, page: Page) -> dict[str, float]:
        """Each refunded product's refunds in the page's period."""
        current, _ = windows(page.start, page.end, "None")
        return {name: _clean(value) for name, value in self.data.product_refunds(current, dict(page.filters)).items() if value}

    def current_kpis(self, case: Case, page: Page) -> dict:
        """The KPIs of the page's current period."""
        current, _ = windows(page.start, page.end, "None")
        return self.data.kpis(current, dict(page.filters), page.basis)

    def product_sales(self, case: Case, page: Page) -> dict[str, dict]:
        """Each sold product's revenue and units in the page's period."""
        current, _ = windows(page.start, page.end, "None")
        return {name: row for name, row in self.data.product_sales(current, dict(page.filters)).items() if row["units"]}

    def coverage(self) -> dict:
        """The first and last complete months and the source edges."""
        return self.data.coverage()


def driver_roles(drivers: dict[str, float], change: float) -> dict:
    """Primary contributor, a larger offsetting term, and the dominant term with its branch."""
    same = {name: value for name, value in drivers.items() if value * change > 0}
    against = {name: value for name, value in drivers.items() if value * change < 0}
    primary = max(same, key=lambda name: abs(same[name])) if same else None
    largest_against = max(against, key=lambda name: abs(against[name])) if against else None
    offsetting = (
        largest_against
        if largest_against and primary and abs(against[largest_against]) > abs(same[primary])
        else None
    )
    dominant = max(drivers, key=lambda name: abs(drivers[name]))
    return {
        "primary_contributor": primary,
        "offsetting": offsetting,
        "dominant_term": dominant,
        "expected_branch": BUILT_BRANCHES.get(dominant),
    }


def largest_step(before: dict, after: dict, order_rate_contribution: float) -> str | None:
    """The funnel step whose conversion moved most in the same direction as the order rate."""
    direction = 1 if order_rate_contribution > 0 else -1
    moves = {
        step: after[step] - before[step]
        for step in after
        if before.get(step) is not None and after[step] is not None
    }
    same = {step: move for step, move in moves.items() if move * direction > 0}
    return max(same, key=lambda step: abs(same[step])) if same else None


def _month_label(period: str) -> str:
    return datetime.strptime(period, "%Y-%m").strftime("%B %Y")


def _move(case: Case, engine, page: Page, period: str, change: float) -> dict:
    """A month's change from the month before and its split into sessions, order rate and order value."""
    month = Page(period, period, "Previous period", page.basis, page.filters)
    drivers = engine.decomposition(case, month) or {}
    return {"month": _month_label(period), "change": change, "decomposition": drivers,
            "primary_contributor": driver_roles(drivers, change)["primary_contributor"] if drivers else None}


def trend_expected(case: Case, engine, page: Page) -> dict:
    """The page's months: where revenue started, ended and peaked, and the largest monthly rise and drop."""
    revenue = engine.monthly_revenue(case, page)
    periods = list(revenue)
    changes = {period: revenue[period] - revenue[before] for before, period in zip(periods, periods[1:])}
    rise, drop = max(changes, key=changes.get), min(changes, key=changes.get)
    peak = max(periods, key=lambda period: revenue[period])
    return {
        "monthly_revenue": revenue,
        "first": {"month": _month_label(periods[0]), "revenue": revenue[periods[0]]},
        "last": {"month": _month_label(periods[-1]), "revenue": revenue[periods[-1]]},
        "peak": {"month": _month_label(peak), "revenue": revenue[peak]},
        "rise": _move(case, engine, page, rise, changes[rise]) if changes[rise] > 0 else None,
        "drop": _move(case, engine, page, drop, changes[drop]) if changes[drop] < 0 else None,
    }


def breakdown_expected(case: Case, engine, page: Page) -> dict:
    """The rows of a one-period breakdown and the row the question asks about."""
    contract = case.contract
    measure = contract.get("measure")
    if contract["tool"] == "segment_breakdown":
        values = engine.segment_values(case, page, contract["dimension"])
        total = sum(row["revenue"] for row in values.values())
        rows = {
            segment: {**row, "share": row["revenue"] / total if total else None,
                      "order_rate": row["orders"] / row["sessions"] if row["sessions"] else None}
            for segment, row in values.items()
        }
        ranked = "revenue"
        if measure == "revenue_per_session":
            for row in rows.values():
                row["revenue_per_session"] = row["revenue"] / row["sessions"] if row["sessions"] else None
            ranked = measure
        top = max(rows, key=lambda segment: rows[segment][ranked] or 0.0)
        return {"rows": rows, "top": top}
    if contract["tool"] == "product_breakdown" and measure == "revenue":
        sales = engine.product_sales(case, page)
        return {"product_sales": sales, "top": max(sales, key=lambda name: sales[name]["revenue"])}
    if contract["tool"] == "funnel_breakdown":
        lost = engine.funnel_lost(case, page)
        return {"lost_sessions": lost, "top": max(lost, key=lost.get)}
    refunds = engine.refunds(case, page)
    return {"refunds": refunds, "top": max(refunds, key=refunds.get)}


def _pct(value: float) -> str:
    return f"{value:.2%}"


def figure_expected(case: Case, engine, page: Page) -> dict:
    """The figures a question asks for, computed from the engine's values, and the text an answer must show for each
    (the dashboard's display: two-decimal percentages, $ amounts as the dashboard abbreviates them)."""
    values: dict = {}
    text: list[str] = []
    contract = case.contract
    for name in contract["figures"]:
        if name in ("orders_growth", "aov_change", "order_rate_both"):
            prior, current = engine.summary(case, page)
            if name == "orders_growth":
                growth = current["orders"] / prior["orders"] - 1
                values[name] = {"orders": [prior["orders"], current["orders"]], "relative_change": growth}
                text.append(_pct(abs(growth)))
            elif name == "aov_change":
                change = current["aov"] - prior["aov"]
                growth = change / prior["aov"]
                values[name] = {"aov": [prior["aov"], current["aov"]], "aov_change": change, "relative_change": growth}
                text += [approx(abs(change), "currency"), _pct(abs(growth))]
            else:
                values[name] = {"conversion_rate": [prior["conversion_rate"], current["conversion_rate"]]}
                text += [_pct(prior["conversion_rate"]), _pct(current["conversion_rate"])]
        elif name == "paid_search_session_share":
            rows = engine.segment_values(case, page, "Traffic source")
            share = rows["Paid Search"]["sessions"] / sum(row["sessions"] for row in rows.values())
            values[name] = {"share": share}
            text.append(_pct(share))
        elif name in ("overall_conversion", "most_improved_step"):
            before, after = engine.funnel(page)
            if name == "overall_conversion":
                overall = [1.0, 1.0]
                for step in after:
                    overall = [overall[0] * before[step], overall[1] * after[step]]
                values[name] = {"funnel_step_overall": overall}
                text += [_pct(overall[0]), _pct(overall[1])]
            else:
                step = max(after, key=lambda label: after[label] - before[label])
                values[name] = {"step": step, "funnel_step_change": after[step] - before[step]}
                text.append(step)
        elif name == "top_product_refund_share":
            refunds = engine.refunds(case, page)
            top = max(refunds, key=refunds.get)
            share = refunds[top] / sum(refunds.values())
            values[name] = {"product": top, "share": share}
            text += [top, _pct(share)]
        elif name == "revenue_per_session":
            kpis = engine.current_kpis(case, page)
            per_session = kpis["revenue"] / kpis["sessions"]
            values[name] = {"revenue_per_session": per_session}
            text.append(approx(per_session, "currency"))
            values["starts_with"] = "Yes" if per_session > contract["threshold"] else "No"
        elif name == "empty_selection":
            values[name] = {"sessions": engine.current_kpis(case, page)["sessions"]}
            text.append("Not available")
        elif name == "three_kpis":
            kpis = engine.current_kpis(case, page)
            values[name] = {"sessions": kpis["sessions"], "orders": kpis["orders"],
                            "conversion_rate": kpis["conversion_rate"]}
            text += [f"{kpis['sessions']:,}", f"{kpis['orders']:,}", _pct(kpis["conversion_rate"])]
        elif name == "empty_selection_named_in_question":
            repeat = engine.segment_values(case, page, "Session type").get("Repeat")
            if not repeat or not repeat["orders"]:
                values[name] = {"repeat_sessions": repeat["sessions"] if repeat else 0}
                text.append("Not available")
            else:
                aov = repeat["revenue"] / repeat["orders"]
                values[name] = {"repeat_sessions": repeat["sessions"], "aov": aov}
                text.append(approx(aov, "currency"))
        else:
            raise ValueError(f"Unknown figure: {name}")
    return {"figures": values, "required_text": text}


def expected_for(case: Case, engine) -> dict:
    """Every expected value for one case, computed with one engine."""
    kind = case.contract["type"]
    if kind == "data_boundary":
        return {"coverage": engine.coverage()}
    if kind == "figure":
        return figure_expected(case, engine, case.scope or case.page)
    if kind == "trend":
        return trend_expected(case, engine, case.scope or case.page)
    if kind == "breakdown":
        return breakdown_expected(case, engine, case.scope or case.page)
    page = case.scope or case.page
    if page is None or page.compare == "None":
        return {}
    prior, current = engine.summary(case, page)
    change = current["revenue"] - prior["revenue"]
    expected = {
        "kpis_comparison_then_current": {key: [prior[key], current[key]] for key in KPI_KEYS},
        "revenue_change": change,
        "relative_change": change / prior["revenue"] if prior["revenue"] else None,
        "gross_change": current["gross_revenue"] - prior["gross_revenue"],
    }
    if kind == "zero_denominator":
        expected["decomposition"] = None
        return expected
    drivers = engine.decomposition(case, page)
    expected["decomposition"] = drivers
    roles = driver_roles(drivers, change)
    if case.tool:
        roles.pop("expected_branch")
        roles["expected_tool"] = case.tool
    expected.update(roles)
    if case.segments:
        expected["segments"] = {}
        for dimension, segment in case.segments:
            deltas = engine.segments(case, page, dimension)
            expected["segments"].setdefault(dimension, {})[segment] = deltas.get(segment, 0.0)
    branch = case.tool or roles.get("expected_branch")
    if branch == "funnel":
        before, after = engine.funnel(page)
        expected["funnel_step_conversion_comparison_then_current"] = {
            step: [before[step], after[step]] for step in after
        }
        expected["largest_funnel_step"] = largest_step(before, after, drivers["Order rate"])
    if branch == "refunds":
        before, after = engine.product_refunds(page)
        table = {name: [before.get(name, 0.0), after.get(name, 0.0)] for name in sorted(set(before) | set(after))}
        expected["product_refunds_comparison_then_current"] = table
        name = max(table, key=lambda product: abs(table[product][1] - table[product][0]))
        expected["largest_refund_change"] = {"product": name, "change": table[name][1] - table[name][0]}
    return expected


def flatten(value, path: str = ""):
    """Each leaf of nested dicts and lists with its path, such as `/kpis_comparison_then_current/orders[1]`."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from flatten(item, f"{path}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from flatten(item, f"{path}[{index}]")
    else:
        yield path, value


def is_count(path: str) -> bool:
    """Whether the path holds a session or order count, which must match exactly and is never rounded."""
    return any(key in path for key in COUNT_KEYS)


def is_rate(path: str) -> bool:
    """Whether the path holds a rate, share or relative change: compared within RATE, rounded to six decimals."""
    return any(key in path for key in RATE_KEYS)


def reconcile(left: dict, right: dict) -> tuple[int, float, float, list[str]]:
    """Compare two expected-value trees; return counts, largest gaps, and any disagreement."""
    a, b = dict(flatten(left)), dict(flatten(right))
    problems = [f"only in one computation: {path}" for path in sorted(a.keys() ^ b.keys())]
    money_gap = rate_gap = 0.0
    for path in sorted(a.keys() & b.keys()):
        x, y = a[path], b[path]
        numeric = all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in (x, y))
        if not numeric:
            agree = x == y
        elif is_count(path):
            agree = x == y
        else:
            gap = abs(x - y)
            if is_rate(path):
                rate_gap = max(rate_gap, gap)
                agree = gap <= RATE
            else:
                money_gap = max(money_gap, gap)
                agree = gap <= DOLLARS
        if not agree:
            problems.append(f"{path}: {x!r} vs {y!r}")
    return len(a.keys() & b.keys()), money_gap, rate_gap, problems


def rounded(value, path: str = ""):
    """The expected values with rates rounded to six decimals and other non-count floats to cents."""
    if isinstance(value, dict):
        return {key: rounded(item, f"{path}/{key}") for key, item in value.items()}
    if isinstance(value, list):
        return [rounded(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, float) and not is_count(path):
        return round(value, 6 if is_rate(path) else 2)
    return value


def case_record(case: Case, expected: dict, tools: ToolsEngine, compared: int, money: float, rate: float) -> dict:
    """A case file's content: the case, its settings and expected values, and how closely both computations agreed."""
    contract = dict(case.contract)
    if case.first_turn:
        contract.update({"first_turn": case.first_turn, "tool": case.tool})
    record = {
        "case_id": case.case_id,
        "split": case.split,
        "status": "RECONCILED",
        "reconciled_on": date.today().isoformat(),
        "question": case.question,
        "contract": contract,
        "as_of_month": case.as_of_month,
        "page": None,
        "tolerance": {"dollars": DOLLARS, "rate": RATE},
        "expected": expected,
        "reconciliation": {
            "second_computation": "evaluation/independent.py (pandas over the six raw tables)",
            "values_compared": compared,
            "largest_money_gap": round(money, 6),
            "largest_rate_gap": round(rate, 9),
        },
    }
    if case.page:
        page = case.page
        record["page"] = {
            "current": [page.start, page.end],
            "compare": page.compare,
            "comparison": tools.comparison_months(page) if page.compare != "None" else None,
            "basis": page.basis,
            "filters": {key: list(values) for key, values in page.filters},
        }
    if case.page_name:
        record["page"] = {**(record["page"] or {}), "name": case.page_name, "unapplied": list(case.unapplied)}
    if case.scope:
        scope = case.scope
        record["scope"] = {
            "current": [scope.start, scope.end],
            "comparison": tools.comparison_months(scope) if scope.compare != "None" else None,
            "basis": scope.basis,
            "filters": {key: list(values) for key, values in scope.filters},
        }
    return record


# Recorded when the gold set was frozen to document a dashboard bug; neither reconciled nor graded.
RECORD_ONLY = ("known_issue_dashboard_decomposition",)


def graded(expected: dict) -> dict:
    """The expected values without the record-only entries."""
    return {key: value for key, value in expected.items() if key not in RECORD_ONLY}


def write(record: dict, freeze: str | None) -> None:
    """Write one case file, marked FROZEN with the `freeze` note when one is given. An existing FROZEN file is left as
    it is, and the build stops if its graded values differ from the new ones."""
    path = CASE_DIR / f"{record['case_id']}.json"
    if path.exists():
        existing = json.loads(path.read_text())
        if existing.get("status") == "FROZEN":
            if graded(existing["expected"]) != graded(record["expected"]):
                raise SystemExit(f"{path.name} is FROZEN and the recomputed values differ; not overwritten")
            return
    if freeze:
        record.update({"status": "FROZEN", "frozen_on": date.today().isoformat(), "approved_by": freeze})
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")


def build(freeze: str | None = None, database: Path = DEFAULT_DATABASE, split: str | None = None) -> list[tuple]:
    """Compute every case (or one split's) both ways, stop at the first disagreement, write the case files, and return
    one row per case: id, split, type, values compared and the largest money and rate gaps."""
    tools = ToolsEngine(database)
    independent = IndependentEngine(database)
    rows = []
    for case in CASES:
        if split is not None and case.split != split:
            continue
        left, right = expected_for(case, tools), expected_for(case, independent)
        compared, money, rate, problems = reconcile(left, right)
        if problems:
            raise SystemExit(f"{case.case_id} does not reconcile:\n" + "\n".join(problems))
        expected = rounded(left)
        if case.contract["type"] == "zero_denominator" and (dashboard := tools.decomposition(case, case.page)):
            expected["known_issue_dashboard_decomposition"] = rounded(dashboard)
        write(case_record(case, expected, tools, compared, money, rate), freeze)
        rows.append((case.case_id, case.split, case.contract["type"], compared, money, rate))
    return rows


def main() -> None:
    """Build the case files and print how closely the two computations agree for each case."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--freeze", help="approval record; marks every case FROZEN")
    parser.add_argument("--split", help="build only this split's cases, such as test3")
    args = parser.parse_args()
    rows = build(args.freeze, split=args.split)
    print(f"{'case':6} {'split':12} {'type':16} {'values':>6} {'max $ gap':>10} {'max rate gap':>13}")
    for case_id, split, kind, compared, money, rate in rows:
        print(f"{case_id:6} {split:12} {kind:16} {compared:6d} {money:10.2e} {rate:13.2e}")
    total = sum(row[3] for row in rows)
    print(f"{len(rows)} case files written; {total} values agree between the two computations")


if __name__ == "__main__":
    main()
