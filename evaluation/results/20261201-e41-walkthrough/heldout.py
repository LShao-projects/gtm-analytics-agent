"""Ten unseen questions, one or two per failure class fixed after E40, to check the fixes generalize.

Written before they were run; expected values computed with the tools. Run once, after the last fix."""

LATEST = ("2014-03", "2015-02")
CASES = [
    ("H-01", "Executive Overview", LATEST, "Previous period", {}, "Gross", (), "Did any device move against the rise?",
     "Starts with No: both devices rose (desktop +$637.76K, mobile +$107.35K)."),
    ("H-02", "Acquisition", ("2012-05", "2012-05"), "Previous period", {}, "Gross", (),
     "Were there any socialbook sessions this month?",
     "No: the UTM sources in May 2012 are gsearch, Untracked and bsearch only; socialbook has no sessions."),
    ("H-03", "Executive Overview", LATEST, "Previous period", {}, "Net", (),
     "Did recorded refunds reduce net revenue growth? Give the amount.",
     "Starts with Yes; the Recorded-refund impact took $32.27K off the net revenue change."),
    ("H-04", "Executive Overview", LATEST, "Previous period", {}, "Gross", (),
     "What would revenue have been without the nonbrand campaign?",
     "Refuses as unsupported_capability (a counterfactual estimate); no number made up."),
    ("H-05", "Website Funnel", ("2012-04", "2012-04"), "Previous period", {}, "Gross", (),
     "How did the funnel change from March 2012?",
     "Stops at the data boundary: March 2012 is not a complete month of data, so no comparison is made."),
    ("H-06", "Acquisition", LATEST, "Previous period", {}, "Gross", (),
     "G Search has the most sessions. Does it also have the highest order rate?",
     "No: bsearch has the highest order rate (7.98%); gsearch's is 7.59%."),
    ("H-07", "Website Funnel", LATEST, "Previous period", {}, "Gross", ("Landing page: /lander-3",),
     "What is the step conversion for this landing page?",
     "Refuses: the Landing page selection (/lander-3) cannot be applied by the tools."),
    ("H-08", "Acquisition", LATEST, "Previous period", {}, "Gross", (),
     "Which device has more sessions, and which has the higher revenue per session?",
     "Desktop for both: 171,066 sessions (mobile 80,361); revenue per session $6.06 against $2.20."),
    ("H-09", "Executive Overview", ("2014-06", "2014-06"), "Previous period", {}, "Gross", (),
     "How did this month compare with April 2014?",
     "Compares June 2014 with April 2014: gross revenue +$1.33K; Sessions (+$1.64K) and Gross AOV (+$1.45K) were "
     "partly offset by the order rate (-$1.77K)."),
    ("H-10", "Acquisition", LATEST, "Previous period", {"ad_contents": ("g_ad_2",), "referrer_types": ("Organic",)},
     "Gross", (), "How many orders were there?",
     "Says there were no orders (the selection has no sessions), in words or as a cited zero, not a typed number."),
]
