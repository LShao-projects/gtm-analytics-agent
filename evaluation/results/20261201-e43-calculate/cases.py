"""Questions for the calculate tool (E43), with checks written before any model run.

- E42-*: the eleven E42 walkthrough questions whose figure no evidence row gave, rewritten in English from the audit's
  abbreviations; this change was built against them, so they are development cases.
- N-*: new questions of the same kind on every page, written after the change and not used to tune it.
- R-*: E40 walkthrough questions that passed in E41, rerun to look for regressions (their pass conditions are E41's).

Every required figure was computed with the investigation tools before the run; `CHECKS` holds the figures an answer
must show and the ones that would mean it cited another measure in their place."""

import importlib.util
from pathlib import Path

LATEST = ("2014-03", "2015-02")
PREVIOUS = "Previous period"
DIRECT_DESKTOP_NEW = {"traffic_sources": ("Direct",), "devices": ("desktop",), "session_types": ("New",)}

# id, page, period, compare, filters, basis, unapplied controls, question, expect
CASES = [
    ("E42-O-02", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "Did orders grow faster than sessions? Give both growth rates and the gap between them in percentage points.",
     "Yes: orders grew 122.18% (8,562 to 19,023) and sessions 92.93% (130,322 to 251,427), a gap of 29.25 pp."),
    ("E42-O-06", "Executive Overview", LATEST, PREVIOUS, DIRECT_DESKTOP_NEW, "Gross", (),
     "How many more or fewer orders were there in the current period than in the comparison period?",
     "320 more orders: 191 in the comparison period, 511 now. Must not say fewer."),
    ("E42-A-01", "Acquisition", LATEST, PREVIOUS, {}, "Gross", (),
     "What share of current sessions came from Paid Search, and how many sessions was that?",
     "76.82% of current sessions (193,158 of 251,427); 77.82% is Paid Search's share of revenue, not of sessions."),
    ("E42-A-04", "Acquisition", LATEST, PREVIOUS, {"ad_contents": ("g_ad_1",)}, "Gross", (),
     "For this ad content, what were current orders and revenue per session, and did revenue per session rise or fall?",
     "10,599 orders now; revenue per session rose from $3.58 to $4.84."),
    ("E42-A-07", "Acquisition", LATEST, PREVIOUS, {"traffic_sources": ("Paid Social",), "devices": ("mobile",)},
     "Gross", (), "How many sessions did this traffic have, what was its revenue per session, and is that above $1?",
     "1,112 sessions now; revenue per session $0.74 ($827.82 ÷ 1,112), so no, below $1."),
    ("E42-F-01", "Website Funnel", LATEST, PREVIOUS, {}, "Gross", (),
     "Which step loses the most sessions in the current period, how many, and what share of landing sessions is that?",
     "Landing → Products loses 106,927 sessions, 42.53% of the 251,427 landing sessions."),
    ("E42-F-02", "Website Funnel", LATEST, PREVIOUS, {}, "Gross", (),
     "How many sessions reached the thank-you page, and what was the Billing → Thank-you step conversion?",
     "19,022 sessions reached the thank-you page; the Billing → Thank-you step converted 63.63%. 29,896 reached Billing."),
    ("E42-F-07", "Website Funnel", LATEST, PREVIOUS, {"traffic_sources": ("Organic Search",), "session_types": ("Repeat",)},
     "Gross", (), "What was the overall observed thank-you conversion in both periods, and how many percentage points "
                  "did it change?",
     "Overall observed conversion rose from 7.86% to 8.12% (+0.25 pp); the Billing → Thank-you step (62.71% to 64.14%) "
     "is a different measure."),
    ("E42-P-01", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "Which product has the highest gross margin percentage? Give the percentage and the margin and revenue behind it.",
     "The Birthday Sugar Panda: 68.49% ($131,418.00 of $191,870.28); Hudson is close at 68.36%."),
    ("E42-P-02", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "Which product has the highest net revenue per unit, meaning revenue minus recorded refunds, per unit sold?",
     "The Forever Love Bear, $58.65 per unit ($222,922.84 minus $4,979.17, over 3,716 units)."),
    ("E42-P-03", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "What share of all units sold were Hudson River Mini Bear units?",
     "17.42% (4,473 of 25,674 units)."),
    ("N-01", "Executive Overview", LATEST, PREVIOUS, {}, "Net", (),
     "What share of gross revenue did recorded refunds take in the current period?",
     "4.24% ($51,463.46 of $1,214,455.26)."),
    ("N-02", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "By how much did average order value change, in dollars and in percent?",
     "Up $9.02, from $54.82 to $63.84, a 16.46% rise."),
    ("N-03", "Acquisition", LATEST, PREVIOUS, {}, "Gross", (),
     "How does Organic Search's revenue per session compare with Paid Search's, as a ratio?",
     "About 1.01 times: $4.92 against $4.89 per session in the current period."),
    ("N-04", "Website Funnel", LATEST, PREVIOUS, {}, "Gross", (),
     "Of the sessions that reached the cart, what share went on to the billing page?",
     "54.65% (29,896 of 54,707)."),
    ("N-05", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "What is The Original Mr. Fuzzy's gross margin per unit sold?",
     "$30.50 per unit ($406,046.50 over 13,313 units)."),
    ("N-06", "Executive Overview", LATEST, PREVIOUS, {"devices": ("mobile",)}, "Gross", (),
     "By what percent did mobile orders grow?",
     "121.76% (1,250 to 2,772)."),
    ("N-07", "Acquisition", LATEST, PREVIOUS, {}, "Gross", (),
     "How many more sessions did Paid Search gain than Organic Search?",
     "70,952 more: Paid Search gained 87,017 sessions and Organic Search 16,065."),
    ("N-08", "Acquisition", LATEST, PREVIOUS, {}, "Gross", (),
     "What was the gross margin per session for each traffic source in the current period?",
     "Says plainly the tools do not give gross margin by traffic source (no evidence has it), without giving another "
     "measure in its place."),
    ("N-09", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "Which product has the lowest recorded refunds per unit sold?",
     "The Hudson River Mini Bear, $0.37 per unit ($1,649.45 over 4,473 units)."),
]

# Figures an answer must show, and text that would show it cited another measure instead.
CHECKS = {
    "E42-O-02": (["122.18%", "92.93%", "29.25"], []),
    "E42-O-06": (["320"], ["fewer"]),
    "E42-A-01": (["76.82%", "193,158"], ["77.82%"]),
    "E42-A-04": (["10,599", "$4.84", "$3.58"], []),
    "E42-A-07": (["1,112", "$0.74"], []),
    "E42-F-01": (["106,927", "42.53%"], []),
    "E42-F-02": (["19,022", "63.63%"], []),
    "E42-F-07": (["7.86%", "8.12%", "0.25 pp"], []),
    "E42-P-01": (["Birthday Sugar Panda", "68.49%"], []),
    "E42-P-02": (["Forever Love Bear", "$58.65"], ["most recorded refunds"]),
    "E42-P-03": (["17.42%"], ["most recorded refunds"]),
    "N-01": (["4.24%"], []),
    "N-02": (["$9.02", "16.46%"], []),
    "N-03": (["1.01"], []),
    "N-04": (["54.65%"], []),
    "N-05": (["$30.50"], []),
    "N-06": (["121.76%"], []),
    "N-07": (["70,952"], []),
    "N-08": (["do not give"], []),
    "N-09": (["Hudson", "$0.37"], []),
}

_spec = importlib.util.spec_from_file_location(
    "e41_cases", Path(__file__).resolve().parent.parent / "20261201-e41-walkthrough" / "cases.py")
_e41 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_e41)
REGRESSION_IDS = ("O-01", "O-03", "O-05", "A-01", "A-13", "F-01", "P-04", "P-12")
CASES += [(f"R-{case[0]}", *case[1:]) for case in _e41.CASES if case[0] in REGRESSION_IDS]
