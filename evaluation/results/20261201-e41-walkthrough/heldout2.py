"""Two more unseen questions for the two classes fixed after the first held-out run (H-09, H-10)."""

CASES = [
    ("H-11", "Executive Overview", ("2014-09", "2014-09"), "Previous period", {}, "Gross", (),
     "How does this month compare with June 2014?",
     "Compares September 2014 with June 2014 (not with August): gross revenue +$12.18K, mostly from Sessions "
     "(+$8.31K), with the order rate (+$3.66K) and Gross AOV (+$213.48) also adding."),
    ("H-12", "Acquisition", ("2014-03", "2015-02"), "Previous period", {"ad_contents": ("g_ad_1",),
     "referrer_types": ("Direct",)}, "Gross", (), "Did this selection have any orders?",
     "No: the selection has no sessions and no orders (G Search ad 1 traffic is never Direct)."),
]
