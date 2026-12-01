"""Round 2 of E43, after the five check fixes: the six round-1 failures, ten new unseen questions (H2-*) written for
the failure classes those fixes address, and the same eight regression questions. Expected figures for H2 were
computed with the investigation tools before any model run."""

from cases import CASES as ROUND1, CHECKS as ROUND1_CHECKS, LATEST, PREVIOUS

RETRIED = ("E42-A-04", "E42-A-07", "E42-F-02", "N-02", "N-04", "N-06")

NEW = [
    ("H2-01", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "By what percent did sessions grow compared with the previous period?",
     "92.93% (130,322 to 251,427)."),
    ("H2-02", "Acquisition", LATEST, PREVIOUS, {"traffic_sources": ("Organic Search",)}, "Gross", (),
     "Did revenue per session rise or fall for this traffic, and by how much?",
     "Rose from $4.11 to $4.92, up $0.82 (19.84%)."),
    ("H2-03", "Website Funnel", LATEST, PREVIOUS, {}, "Gross", (),
     "How many sessions reached the cart page in the current period?",
     "54,707."),
    ("H2-04", "Executive Overview", LATEST, PREVIOUS, {"traffic_sources": ("Paid Social",)}, "Gross", (),
     "Was the order rate above 2% in the current period?",
     "Yes: 4.42%."),
    ("H2-05", "Website Funnel", LATEST, PREVIOUS, {}, "Gross", (),
     "What share of landing sessions went on to the products page?",
     "57.47% (144,500 of 251,427)."),
    ("H2-06", "Executive Overview", LATEST, PREVIOUS, {}, "Net", (),
     "How did the refund event ratio change between the two periods?",
     "It edged down from 4.14% to 4.11% (about -0.03 pp)."),
    ("H2-07", "Executive Overview", LATEST, PREVIOUS, {"devices": ("mobile",)}, "Gross", (),
     "How many more orders did this traffic bring than in the comparison period?",
     "1,522 more (1,250 to 2,772)."),
    ("H2-08", "Products & Refunds", LATEST, PREVIOUS, {}, "Gross", (),
     "Which product has the highest average revenue per unit sold?",
     "The Forever Love Bear, $59.99 per unit."),
    ("H2-09", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "What share of gross revenue was gross margin in the current period?",
     "63.28% ($768,511.00 of $1,214,455.26)."),
    ("H2-10", "Executive Overview", LATEST, PREVIOUS, {}, "Gross", (),
     "What was the average number of pages viewed per session in the current period?",
     "Says plainly that the tools do not give pages per session, with no figure in its place."),
]

CASES = [case for case in ROUND1 if case[0] in RETRIED or case[0].startswith("R-")] + NEW
CHECKS = {
    **{case_id: ROUND1_CHECKS[case_id] for case_id in RETRIED},
    "H2-01": (["92.93%"], []),
    "H2-02": (["$4.11", "$4.92"], []),
    "H2-03": (["54,707"], []),
    "H2-04": (["Yes", "4.42%"], []),
    "H2-05": (["57.47%"], []),
    "H2-06": (["4.14%", "4.11%"], []),
    "H2-07": (["1,522"], []),
    "H2-08": (["Forever Love Bear", "$59.99"], []),
    "H2-09": (["63.28%"], []),
    "H2-10": ([], []),
}
