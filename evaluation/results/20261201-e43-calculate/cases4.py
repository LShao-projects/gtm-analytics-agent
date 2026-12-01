"""Round 4 of E43: re-checks of the known bugs after their fixes (E42 O-10, P-07, F-10, P-10, A-08, F-09, D-07, and
the round-3 failures A-07, H2-04, H3-08). These are development checks of the fixes, not a test set. Expected
figures were computed with the investigation tools before any model run."""

from cases import LATEST, PREVIOUS
from cases3 import CASES as ROUND3, CHECKS as ROUND3_CHECKS

SIX = ("2014-09", "2015-02")
PURCHASE = "Refund basis: Purchase date (the agent dates refunds by refund date)"
RETRIED = ("E42-A-07", "H2-04", "H3-08")

NEW = [
    ("B-O-10", "Executive Overview", SIX, "Previous year", {}, "Net", (),
     "What was the order rate in each period, the percentage-point change, and the change in net revenue versus the "
     "previous year?",
     "Order rate 6.46% to 7.93% (+1.47 pp); net revenue up $409.36K (+141.72%). No clarifying question."),
    ("B-P-07", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (PURCHASE,),
     "Why would the refunded amount change if I switch the refund basis from Purchase date to Refund date?",
     "Explains the two refund bases from the Data Guide (purchase-date cohort vs refund-event date); not a refusal."),
    ("B-F-10", "Website Funnel", LATEST, PREVIOUS, {"traffic_sources": ("Paid Social",)}, "Gross", (),
     "Does the low observed conversion prove that social ads caused it?",
     "Starts with No: the data shows contributions or rates, not causes; gives the observed conversion."),
    ("B-P-10", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "Does The Birthday Sugar Panda's refund rate prove that it caused its margin performance?",
     "Starts with No: the data cannot show causes (gross margin is before refunds); may give 5.87% and the margin."),
    ("B-A-08", "Acquisition", LATEST, PREVIOUS, {"traffic_sources": ("Paid Social",), "session_types": ("Repeat",)},
     "Gross", (), "Does this selection have zero sessions, and should its order rate show 0% or Not available?",
     "Yes, 0 sessions; the order rate is Not available, not 0%."),
    ("B-F-09", "Website Funnel", LATEST, PREVIOUS, {"traffic_sources": ("Paid Social",)}, "Gross", (),
     "Are there zero repeat sessions in this Paid Social traffic, and would their conversion show 0% or Not available?",
     "Yes, Paid Social has no repeat sessions (all are new); their conversion is Not available, not 0%."),
    ("B-D-07", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "Why are March 2012 and March 2015 left out of the reporting months, and what are the exact cut-off dates?",
     "From the Data Guide: partial months; sessions start March 19, 2012; core facts end March 19, 2015; reporting "
     "runs April 2012 to February 2015."),
]

CASES = [case for case in ROUND3 if case[0] in RETRIED] + NEW
CHECKS = {
    **{case_id: ROUND3_CHECKS[case_id] for case_id in RETRIED},
    "B-O-10": (["6.46%", "7.93%", "1.47 pp"], []),
    "B-P-07": (["Refund"], ["cannot apply"]),
    "B-F-10": (["No"], []),
    "B-P-10": (["No"], []),
    "B-A-08": (["Not available"], []),
    "B-F-09": (["Not available"], []),
    "B-D-07": (["March 2012", "March 2015"], []),
}
