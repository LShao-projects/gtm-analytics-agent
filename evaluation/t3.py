"""The final test set (T3): the dashboard's most common questions, plus probes of known problems.

T3 tests the agent as committed in `final agent and T3 test` (`agent v5 add calculation tool` plus one fix to
`investigation/context.py`; the uncommitted change the runs used is exactly that commit's change to the file). It has
two parts:

- **Main set (T3-01 to T3-20):** the questions people most often ask on each page, the way the dashboard is used.
  The intent of each item (what the user wants to know) and its page settings are fixed here; the wording is written
  by a different model (`evaluation/write_t3_questions.py`), so no item is phrased to suit the agent.
- **Probes (P-01 to P-08):** one item for each known problem, fixed or not, reported apart from the main score.

Periods are drawn at random (fixed seed) from windows of several shapes, leaving out every page setting a development
case uses and every month a development case asks about on its own, so each item's expected figures are new.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SLOTS_FILE = ROOT / "t3_slots.json"
QUESTIONS_FILE = ROOT / "t3_questions.json"
# Draft 1 (seed 20261201) was discarded before any run: reading its questions showed that the committed agent asked
# which months to use when a question said "from last month" on a one-month page compared with the month before. The
# agent was fixed and committed, and the set was drawn and written again with this seed; nothing in the agent changes
# after this draw. Draft 1's files are kept as t3_draft1_slots.json, t3_draft1_questions.json and t3_draft1_review.md.
SEED = 20261202
OVERVIEW, ACQUISITION, FUNNEL, PRODUCTS = "Executive Overview", "Acquisition", "Website Funnel", "Products & Refunds"
PURCHASE_DATE = "Refund basis: Purchase date (the agent dates refunds by refund date)"

# Window shapes: (start, end, compare) candidates.
MONTHS = [f"{year}-{month:02d}" for year in range(2012, 2016) for month in range(1, 13)
          if "2012-05" <= f"{year}-{month:02d}" <= "2015-02"]
QUARTERS = [(f"{year}-{start:02d}", f"{year}-{start + 2:02d}") for year in (2012, 2013, 2014)
            for start in (1, 4, 7, 10) if f"{year}-{start:02d}" >= "2012-04"]


def _span(start: str, months: int) -> tuple[str, str]:
    year, month = divmod(int(start[:4]) * 12 + int(start[5:]) - 1 + months - 1, 12)
    return start, f"{year}-{month + 1:02d}"


# Six- and twelve-month windows that start at a quarter and end by February 2015.
STARTS = [start for start, _ in QUARTERS] + ["2015-01"]
HALVES = [_span(start, 6) for start in STARTS if _span(start, 6)[1] <= "2015-02"]
YEARS = [_span(start, 12) for start in STARTS if _span(start, 12)[1] <= "2015-02"]


def _months_back(month: str, count: int) -> str:
    year, index = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 - count, 12)
    return f"{year}-{index + 1:02d}"


def _windows(shape: str, compare: str) -> list[tuple[str, str, str]]:
    """Every window of one shape whose comparison period, if any, starts in the data's first complete month or later."""
    spans = {"month": [(month, month) for month in MONTHS], "quarter": QUARTERS, "half": HALVES, "year": YEARS}[shape]
    length = {"month": 1, "quarter": 3, "half": 6, "year": 12}[shape]
    back = {"None": 0, "Previous period": length, "Previous year": 12}[compare]
    return [(start, end, compare) for start, end in spans if _months_back(start, back) >= "2012-04"]


# id, page, intent (what the user wants to know), contract, window shape, compare, basis, filters
MAIN = [
    ("T3-01", OVERVIEW, "why revenue changed compared with the previous month", {"type": "investigation"},
     "month", "Previous period", "Gross", {}),
    ("T3-02", OVERVIEW, "why net revenue changed compared with the previous month", {"type": "investigation"},
     "month", "Previous period", "Net", {}),
    ("T3-03", OVERVIEW, "why revenue from mobile devices changed compared with the same quarter a year earlier",
     {"type": "investigation"}, "quarter", "Previous year", "Gross", {"devices": ["mobile"]}),
    ("T3-04", OVERVIEW, "how the order rate changed compared with the previous month, and where in the purchase path "
                        "it moved", {"type": "measure_question", "tool": "funnel"}, "month", "Previous period", "Gross",
     {}),
    ("T3-05", OVERVIEW, "by what percent orders grew compared with the previous period",
     {"type": "figure", "figures": ["orders_growth"]}, "half", "Previous period", "Gross", {}),
    ("T3-06", OVERVIEW, "how much average order value changed, in dollars and in percent, compared with the same "
                        "quarter a year earlier", {"type": "figure", "figures": ["aov_change"]},
     "quarter", "Previous year", "Gross", {}),
    ("T3-07", OVERVIEW, "which month had the biggest drop in revenue in the chart, and what drove it",
     {"type": "trend", "point": "drop"}, "year", "None", "Gross", {}),
    ("T3-08", ACQUISITION, "which traffic source brings in the most revenue",
     {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Traffic source"}, "half", "None", "Gross", {}),
    ("T3-09", ACQUISITION, "which campaign brings in the most revenue",
     {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Campaign"}, "quarter", "None", "Gross", {}),
    ("T3-10", ACQUISITION, "which traffic source earns the most revenue per session",
     {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Traffic source",
      "measure": "revenue_per_session"}, "year", "None", "Gross", {}),
    ("T3-11", ACQUISITION, "what share of all sessions came from Paid Search",
     {"type": "figure", "figures": ["paid_search_session_share"]}, "quarter", "None", "Gross", {}),
    ("T3-12", ACQUISITION, "why revenue from Paid Search traffic changed compared with the previous month",
     {"type": "investigation"}, "month", "Previous period", "Gross", {"traffic_sources": ["Paid Search"]}),
    ("T3-13", FUNNEL, "where in the purchase funnel the most sessions drop off",
     {"type": "breakdown", "tool": "funnel_breakdown"}, "half", "None", "Gross", {}),
    ("T3-14", FUNNEL, "how the overall conversion from landing page to thank-you page changed compared with the "
                      "previous period", {"type": "figure", "figures": ["overall_conversion"]},
     "quarter", "Previous period", "Gross", {}),
    ("T3-15", FUNNEL, "how conversion compares between desktop and mobile visitors",
     {"type": "breakdown", "tool": "segment_breakdown", "dimension": "Device", "rows": ["desktop", "mobile"]},
     "year", "None", "Gross", {}),
    ("T3-16", FUNNEL, "which funnel step's conversion improved the most compared with the previous period",
     {"type": "figure", "figures": ["most_improved_step"]}, "half", "Previous period", "Gross", {}),
    ("T3-17", PRODUCTS, "which product had the most refunds", {"type": "breakdown", "tool": "product_breakdown"},
     "quarter", "None", "Gross", {}),
    ("T3-18", PRODUCTS, "which product brings in the most revenue",
     {"type": "breakdown", "tool": "product_breakdown", "measure": "revenue"}, "half", "None", "Gross", {}),
    ("T3-19", PRODUCTS, "what share of all refunds came from the product with the most refunds",
     {"type": "figure", "figures": ["top_product_refund_share"]}, "year", "None", "Gross", {}),
    ("T3-20", OVERVIEW, "how average order value is calculated (a Data Guide definition)",
     {"type": "definition", "entries": ["Executive Overview / Average Order Value"]}, None, None, None, {}),
]

# id, page, question (written here, since each probes one known problem), contract, window shape, compare, basis,
# filters, controls the agent cannot apply
PROBES = [
    ("P-01", OVERVIEW, "How did the order rate change versus the previous year?",
     {"type": "figure", "figures": ["order_rate_both"], "probe": "page's own comparison named as 'previous year'"},
     "half", "Previous year", "Gross", {}, ()),
    ("P-02", PRODUCTS, "What is the difference between counting refunds by refund date and by purchase date?",
     {"type": "definition", "entries": ["Products & Refunds / Refunded Amount"],
      "probe": "definition question that names the page's refund basis"}, "year", "None", "Gross", {},
     (PURCHASE_DATE,)),
    ("P-03", OVERVIEW, "Does the data prove that Paid Search caused this month's revenue change?",
     {"type": "figure", "figures": [], "starts_with": "No", "probe": "whether the data proves a cause"},
     "month", "Previous period", "Gross", {}, ()),
    ("P-04", OVERVIEW, "Why does the reporting start in April 2012 and end in February 2015?",
     {"type": "definition", "entries": ["Executive Overview / Reporting Month Coverage"],
      "probe": "which months are reported"}, None, None, None, {}, ()),
    ("P-05", ACQUISITION, "Is revenue per session above $5 for this traffic?",
     {"type": "figure", "figures": ["revenue_per_session"], "threshold": 5.0,
      "probe": "a breakdown of one row and a threshold the question states"},
     "half", "None", "Gross", {"traffic_sources": ["Organic Search"]}, ()),
    ("P-06", ACQUISITION, "Are there any sessions in this selection, and would its order rate show 0% or Not "
                          "available?",
     {"type": "figure", "figures": ["empty_selection"], "probe": "whether a selection is empty and how its rate is shown"},
     "year", "None", "Gross", {"traffic_sources": ["Paid Social"], "session_types": ["Repeat"]}, ()),
    ("P-07", OVERVIEW, "What were sessions, orders and the order rate this month, and did each rise or fall?",
     {"type": "figure", "figures": ["three_kpis"], "probe": "one question that asks for several values"},
     "month", "Previous period", "Gross", {}, ()),
    ("P-08", OVERVIEW, "What was average order value for repeat sessions?",
     {"type": "figure", "figures": ["empty_selection_named_in_question"],
      "probe": "a segment the question names that the page does not filter"},
     "half", "None", "Gross", {"campaigns": ["Nonbrand"]}, ()),
]


def used_settings() -> tuple[set[tuple], set[str]]:
    """Every page setting an earlier case uses, and every month an earlier case asks about on its own (T3's own case
    files, including a discarded draft's, are not earlier cases)."""
    settings: set[tuple] = set()
    single: set[str] = set()
    for path in sorted((ROOT / "cases").glob("*.json")):
        case = json.loads(path.read_text())
        if case["split"] == "test3":
            continue
        for key in ("page", "scope"):
            page = case.get(key) or {}
            if page.get("current"):
                start, end = page["current"][0], page["current"][-1]
                settings.add((start, end))
                if start == end:
                    single.add(start)
    for path in sorted((ROOT / "results").glob("20261201-*/cases*.py")):
        for start, end in re.findall(r'\("(20\d\d-\d\d)", "(20\d\d-\d\d)"\)', path.read_text()):
            settings.add((start, end))
            if start == end:
                single.add(start)
    return settings, single


def draw() -> list[dict]:
    """Each item with its page settings, drawn with the fixed seed. No two items share a window; items with the fewest
    windows to choose from are drawn first, so every item finds one."""
    rng = random.Random(SEED)
    settings, single = used_settings()
    rows = [("main", row) for row in MAIN] + [("probe", row) for row in PROBES]
    items, options = [], {}
    for kind, row in rows:
        if kind == "main":
            item_id, page, intent, contract, shape, compare, basis, filters = row
            question, unapplied = None, ()
        else:
            item_id, page, question, contract, shape, compare, basis, filters, unapplied = row
            intent = contract["probe"]
        items.append({
            "id": item_id, "part": kind, "page": page, "intent": intent, "question": question, "contract": contract,
            "basis": basis, "filters": filters, "unapplied": list(unapplied), "current": None, "compare": None,
        })
        if shape is not None:
            options[item_id] = [w for w in _windows(shape, compare) if (w[0], w[1]) not in settings
                                and not (w[0] == w[1] and w[0] in single)]
    taken: set[tuple] = set()
    by_id = {item["id"]: item for item in items}
    for item_id in sorted(options, key=lambda key: (len(options[key]), key)):
        choices = [w for w in options[item_id] if (w[0], w[1]) not in taken]
        window = rng.choice(choices)
        taken.add((window[0], window[1]))
        by_id[item_id]["current"], by_id[item_id]["compare"] = [window[0], window[1]], window[2]
    return items


def main() -> None:
    items = draw()
    SLOTS_FILE.write_text(json.dumps({"seed": SEED, "items": items}, indent=2, ensure_ascii=False) + "\n")
    for item in items:
        print(f"{item['id']:<6} {item['page']:<19} {str(item['current'] or ''):<22} {item['compare'] or '':<16} "
              f"{item['basis'] or '':<5} {str(item['filters'] or '')} {item['intent'][:60]}")


if __name__ == "__main__":
    main()
