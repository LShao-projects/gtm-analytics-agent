"""Round 3 of E43, after the round-3 fixes: the round-2 failures (four left from round 1, H2-04 and H2-05), eight new
unseen questions (H3-*) and the same eight regression questions. Expected figures for H3 were computed with the
investigation tools before any model run."""

from cases import LATEST, PREVIOUS
from cases2 import CASES as ROUND2, CHECKS as ROUND2_CHECKS

RETRIED = ("E42-A-04", "E42-A-07", "N-02", "N-04", "H2-04", "H2-05")

NEW = [
    ("H3-01", "Executive Overview", LATEST, PREVIOUS, {}, "Net", (),
     "How much did net revenue per order change between the two periods?",
     "Up $8.56, from $52.58 to $61.14 per order."),
    ("H3-02", "Executive Overview", LATEST, PREVIOUS, {"devices": ("desktop",)}, "Gross", (),
     "By how many percentage points did the order rate change for this traffic?",
     "Up 1.27 pp, from 8.23% to 9.50%."),
    ("H3-03", "Website Funnel", LATEST, PREVIOUS, {}, "Gross", (),
     "What share of sessions that reached the billing page went on to the thank-you page?",
     "63.63%."),
    ("H3-04", "Acquisition", LATEST, PREVIOUS, {}, "Gross", (),
     "Was Organic Search's order rate above 7% in the current period?",
     "Yes: 7.82%."),
    ("H3-05", "Acquisition", LATEST, PREVIOUS, {}, "Gross", (),
     "How many orders did Direct traffic bring in the current period, and from how many sessions?",
     "1,846 orders from 24,740 sessions."),
    ("H3-06", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "What share of all recorded refunds came from The Birthday Sugar Panda?",
     "21.36%."),
    ("H3-07", "Executive Overview", LATEST, PREVIOUS, {"session_types": ("Repeat",)}, "Gross", (),
     "By what percent did revenue from this traffic grow?",
     "207.78% (about $80.73K to $248.48K)."),
    ("H3-08", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "What was gross margin in the comparison period, and how much did it grow in dollars?",
     "$290.18K in the comparison period; it grew $478.33K."),
]

CASES = [case for case in ROUND2 if case[0] in RETRIED or case[0].startswith("R-")] + NEW
CHECKS = {
    **{case_id: ROUND2_CHECKS[case_id] for case_id in RETRIED},
    "H3-01": (["$8.56"], []),
    "H3-02": (["1.27 pp"], []),
    "H3-03": (["63.63%"], []),
    "H3-04": (["Yes", "7.82%"], []),
    "H3-05": (["1,846", "24,740"], []),
    "H3-06": (["21.36%"], []),
    "H3-07": (["207.78%"], []),
    "H3-08": (["$290.18K", "$478.33K"], []),
}
