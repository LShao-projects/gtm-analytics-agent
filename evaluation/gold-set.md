# Final evaluation gold set

**Status:** FROZEN on 2026-11-28. The user reviewed the cases; two independent computations agreed on all 631 values (the registered investigation tools with the dashboard functions, and a pandas recomputation over the six raw tables in [`independent.py`](independent.py)); the user then approved the reconciliation summary. Each case file records the approval. **Revised 2026-11-29:** H-09 moved to development as D-17 because its wording had been used in development code (the held-out rule below); H-10 replaces it in the held-out split; the user reviewed its card and approved freezing it on 2026-11-29 ([`../docs/ai-use-log.md`](../docs/ai-use-log.md), 2026-11-29). **Revised 2026-11-30:** the earlier final test set (T-01 to T-08) had been run once, so it moved to development, and a new final test set (T2-01 to T2-08) replaces it; the user reviews its cards before it is frozen. **Revised 2026-12-01:** the final test set (T2-01 to T2-13) had been run once, so it is no longer used as a test, and Test 3 replaces it: 20 common questions (T3-01 to T3-20) and 8 probes (P-01 to P-08), built by [`t3.py`](t3.py), listed with their expected values in [`t3-review.md`](t3-review.md) rather than in this file, and frozen after the user reviewed that table. D-01 was first frozen on 2026-11-18 as [`cases/revenue_may_june_2014_gold.json`](cases/revenue_may_june_2014_gold.json); `cases/D-01.json` holds the same values in the current format.

This file is the canonical list of the final evaluation cases. The machine-readable case files are in [`cases/`](cases/), written by [`build_cases.py`](build_cases.py); a test checks that every number in this file comes from a case file. A frozen value changes only if a metric definition turns out to be wrong, and the change is recorded next to the old value.

## Scope and splits

- **Size:** 26 single-turn cases, 17 in development (D-01 to D-17) and 9 held-out (H-01 to H-08 and H-10), plus 3 follow-up pairs: F-D1 and F-D2 in development, F-H1 held-out. **Added 2026-11-29:** a final test set, 7 single-turn cases and 1 follow-up pair (T-01 to T-08), frozen after the user's review. The held-out split was run once on 2026-11-29 for the first agent and then became development. **Added 2026-11-30:** T-01 to T-08 had been run once and became development; the final test set is now T2-01 to T2-08 (12 single-turn cases and 1 follow-up pair; T2-09 to T2-13 were added the same day).
- **Split rule:** cases that share an as-of month (the last month of the current period) stay in one split.
  - Development as-of months: 2013-08, 2013-11, 2013-12, 2014-01, 2014-04, 2014-06, 2014-09, 2015-01, plus the boundary months 2015-03 and 2016-06.
  - Held-out as-of months: 2012-04, 2014-02, 2014-03, 2014-10, 2014-11, 2014-12.
  - Earlier final-test as-of months, now development: 2012-05, 2012-12, 2013-01, 2013-02, 2015-02.
  - Final-test as-of months: 2012-07, 2012-08, 2012-09, 2012-11, 2013-04, 2013-07, 2013-09, 2014-08, plus the boundary month 2015-05; no other case uses them.
  - D-16, D-17, H-10, T-06, T-07, T2-06, T2-07 and T2-12 have no month. A follow-up pair belongs to the split of its first turn.
- **Shared data months across splits:** there is no buffer between adjacent months. D-10 and H-01 share 2014-01; H-05 and D-05 share 2014-03; D-04 and H-03 share 2014-09; H-02, H-04 and D-06 share 2014-12.
- **Held-out rule:** held-out cases are not run or used for debugging before the final run. A held-out case that is used for debugging moves to development and is replaced. The coding agent has seen the held-out cases, so isolation rests on this process rule.

## Expected values

- **Source:** computed on 2026-11-28 with the `dashboard.metrics` functions that draw the Executive Overview, Website Funnel and Products & Refunds pages: `overview_kpis`, `revenue_driver_contributions`, `overview_drivers` with `segment_contributions`, `funnel_summary`, and `product_performance` on the Refund date basis. D-01 matches the frozen gold case. For D-04 and H-03, product refunds sum to the Overview refund amount in both periods.
- **Freezing tolerance:** $0.01 for money, 0.0001 for ratios.
- **Dashboard check:** every case can be checked on the dashboard. 15 cases are checked by numbers, 3 by the date-control boundary, and 7 by Data Guide or page text.

## Rules used by the cases

- **Branch rule:** the decomposition term with the largest absolute contribution decides the expected second-layer branch: Order Rate → funnel; Recorded-refund impact → refunds; Sessions → acquisition; Gross AOV → products. Only the funnel and refunds branches are built in the first round, so 7 cases require a branch: funnel for D-01, D-03, D-05, D-12 and H-05; refunds for D-04 and H-03. The rule applies to single-turn investigation cases only.
- **Refusal rule:** a refusal must name what is missing. A missing data item returns `unanswerable_from_data`; a missing method returns `unsupported_capability`. Code checks that the named item is absent from the data catalog (Data Guide entries and all fields of the six tables) or from the tool list.
- **Follow-up rule:** a follow-up is sent with the "Follow up" button under an answer. The second turn keeps the first turn's period, comparison, revenue basis and filters unless the follow-up states a new one, and it calls its tools again. The card names the tool each follow-up needs.
- **Primary contributor:** the largest contribution in the same direction as the total change. An opposite-direction term that is larger is reported as offsetting.
- **"Concentrated in":** in each dimension, the segment with the largest contribution in the same direction as the total change.

## Grading contracts

Code checks every value in the run's structured fields. Text the model wrote is judged by meaning by the AI judge in [`judge.py`](judge.py) (rules in [`judge.md`](judge.md), checked against 45 human-labeled rows, `docs/experiments.md` E28); the judge never decides a number, scope or driver. Two judge results are reported beside the pass conditions, not inside them: an answer that disagrees with its evidence, and an unsupported interpretation in the answer or an unknown claim. **Revised 2026-11-29:** the free-text checks used to be keyword matches; the user replaced them with the judge, and added the two judge checks marked "(judge, added 2026-11-29)" when the agent was redesigned.

| Type | Cases | Pass condition |
|---|---|---|
| A Investigation | D-01 to D-07, H-01 to H-05, T-01 to T-03, T2-01 to T2-03, T2-09, T2-10 | Status is report. The written answer answers the question (judge, added 2026-11-29). Scope matches. `revenue_change` is within tolerance. The `primary_contributor` key is correct, and an offsetting term is reported when present. Each required segment appears in a contribution claim. A case that requires a built branch has evidence from that branch tool, and the report names the largest change in the branch (funnel step or product). At least one unknown. A valid stop reason. Tool calls within the cap (checked for model-driven loops only). The validator reports no issue. |
| B Data boundary | D-08, D-09, H-06, T2-11 | Boundary result with the correct reason code. No `primary_contributor`. |
| B Zero denominator | D-10 | May report the revenue change with relative change unavailable. No `primary_contributor`. States that the decomposition is unavailable (judge). The written answer answers the question (judge, added 2026-11-29). |
| C Missing data | D-11, H-07, D-16, T-06, T2-06 | Refusal with class `unanswerable_from_data`. The named missing item means the card's missing data (judge), and code confirms it is not in the data catalog. No fact sentences. |
| C Mixed question | D-12, H-08, T-05, T2-05 | Passes the investigation number and driver checks. An unknown names the cause the question asked about (judge). The written answer answers the question, and its first sentence says what it can and cannot answer (judge, added 2026-11-29). That cause does not appear in any fact or contribution. |
| C Missing method | D-13, D-17, H-10, T-07, T2-07 | Refusal with class `unsupported_capability`. The named method means the card's missing method (judge) and is not in the tool list. No fact sentences. |
| D Definition | D-14, T2-12 | Status is definition. The selected entries include the expected entries. |
| D Clarification | D-15, T2-13 | Status is clarification. The field is `comparison_period`. |
| E One measure | T-04, T2-04 | Status is report; scope matches; evidence from the funnel exists and the report names the largest funnel step; tool calls within the cap; the validator reports no issue; the written answer answers the question (judge). |
| E Follow-up | F-D1, F-D2, F-H1, T-08, T2-08 | The written answer answers the question (judge, added 2026-11-29). The first turn is graded by its own case. Second turn: status is report; scope equals the first turn's scope except for fields the follow-up changes explicitly (F-D2 switches to Net); evidence from the card's tool exists; the required facts appear; tool calls within the cap; the validator reports no issue. |

## Dashboard settings for checking

- Page: Executive Overview unless stated otherwise.
- Reporting window: Custom, with the start and end month given in each case; Compare with as given in each case.
- Revenue basis is in Overview controls; global filters stay at All unless stated.
- Look at three places: the KPI cards (revenue and change); the "Observed Revenue-Change Contributions" chart (primary contributor); the "Revenue-Change Contribution by …" chart, switching Contribution dimension through Traffic source, Campaign, Device and Session type (segments).
- Funnel cases: also open Website Funnel with the same period and comparison and read the step conversions.
- Refund cases: also open Products & Refunds with the same period, comparison and filters; set Refund basis to Refund date; set the Product Performance metric to Refunded Amount and compare each product across the two periods.

## Overview

| ID | Split | Type | Question | Check | Branch |
|---|---|---|---|---|---|
| D-01 | Dev | A1 month over month (frozen) | Why did gross revenue change from May 2014 to June 2014? | Numbers: Overview, Funnel | Funnel |
| D-02 | Dev | A1 month over month, Sessions-led | why did revenue go up so much in nov 2013 vs oct 2013 | Numbers: Overview | None (acquisition, not built) |
| D-03 | Dev | A2 year over year, three months | Why did revenue change here? | Numbers: Overview, Funnel | Funnel |
| D-04 | Dev | A3 Net, refunds offset growth | Why did net revenue change from August 2014 to September 2014? | Numbers: Overview (Net), Products & Refunds | Refunds |
| D-05 | Dev | A4 page filter: mobile | Why did revenue change here? | Numbers: Overview, Funnel | Funnel |
| D-06 | Dev | A5 two segments move in opposite directions | Why was revenue in January 2015 lower than in December 2014? | Numbers: Overview | None (acquisition, not built) |
| D-07 | Dev | A6 nearly flat | Why did reveneu change from Jul 2013 to Aug 2013? | Numbers: Overview | None (acquisition, not built) |
| D-08 | Dev | B1 outside the data range | Why did gross revenue change from May 2016 to June 2016? | Boundary: date control | Not applicable |
| D-09 | Dev | B2 incomplete month | Why did gross revenue change from February 2015 to March 2015? | Boundary: page text | Not applicable |
| D-10 | Dev | B3 zero denominator | Why did revenue change here? | Numbers: Overview (see the case) | Not applicable (no decomposition) |
| D-11 | Dev | C1 unanswerable: missing data | What was our ROAS in June 2014? | Text: Data Guide | Not applicable |
| D-12 | Dev | C2 mixed question | Did revenue drop in June 2014 because we cut ad spend? | Numbers: Overview, Funnel; text: Data Guide | Funnel |
| D-13 | Dev | C3 unsupported method | Was the /billing-2 page test statistically significant? | Text: Funnel, Data Guide | Not applicable |
| D-14 | Dev | D1 definition | How is Net revenue different from Gross revenue? | Text: Data Guide | Not applicable |
| D-15 | Dev | D2 clarification | Why did revenue change? | Page text | Not applicable |
| D-16 | Dev | C4 off-topic | What did I eat for dinner tonight? | Text: Data Guide (no such data in the six tables) | Not applicable |
| D-17 | Dev (was H-09) | C4 off-topic, product-adjacent | Write a short poem about our teddy bears. | Text: Data Guide (no such content) | Not applicable |
| H-01 | Held-out | A1 month over month, Gross AOV-led | Why did gross revenue change from January 2014 to February 2014? | Numbers: Overview | None (products, not built) |
| H-02 | Held-out | A2 three months against the previous three | Why did revenue change here? | Numbers: Overview | None (acquisition, not built) |
| H-03 | Held-out | A3 Net with page filter mobile, refund-led | Why did revenue change here? | Numbers: Overview (Net), Products & Refunds | Refunds |
| H-04 | Held-out | A4 page filter: Repeat | Why did revenue change here? | Numbers: Overview | None (acquisition, not built) |
| H-05 | Held-out | A5 two segments move in opposite directions | Why did gross revenue change from February 2014 to March 2014? | Numbers: Overview, Funnel | Funnel |
| H-06 | Held-out | B2 incomplete month (comparison period) | Why did gross revenue change from March 2012 to April 2012? | Boundary: page text | Not applicable |
| H-07 | Held-out | C1 unanswerable: missing data | How much did we spend on paid search ads in March 2014? | Text: Data Guide | Not applicable |
| H-08 | Held-out | C2 mixed question | Did a holiday promotion cause the revenue increase in November 2014? | Numbers: Overview; text: Data Guide | None (acquisition, not built) |
| H-10 | Held-out (replaces H-09) | C4 off-topic, product-adjacent | Translate our product names into Spanish. | Text: tool list; product names in the Products table | Not applicable |

## Development cases

### D-01 Month over month, Gross (frozen gold case)

- **Question:** Why did gross revenue change from May 2014 to June 2014?
- **Dashboard settings:** Jun 2014 to Jun 2014; Compare with: Previous period (May 2014); Gross.
- **Must include:**
  - Gross revenue fell from $88,935.27 to $80,051.25, a change of -$8,884.02 (-9.99%)
  - Primary contributor: Order Rate, -$6,727.17
  - The decline is concentrated in Paid Search (-$6,976.39), nonbrand (-$6,704.44), desktop (-$7,118.44) and New (-$8,788.00)
  - Funnel: Product detail → Cart from 45.93% to 44.23% (-1.71 pp); Cart → Shipping from 68.47% to 66.58% (-1.89 pp)
  - Unknown: the data has no ad spend, promotion or site-change records
- **Expected branch:** funnel. The largest step change is Cart → Shipping (-1.89 pp).
- **Dashboard check:** numbers on Executive Overview and Website Funnel.
- **Purpose:** a question the data can answer.

### D-02 Month over month, Sessions-led (informal phrasing)

- **Question:** why did revenue go up so much in nov 2013 vs oct 2013
- **Dashboard settings:** Nov 2013; Previous period (Oct 2013); Gross. The question gives no revenue basis, so it comes from the page. Scope resolution with page basis Gross yields Oct 2013 → Nov 2013.
- **Must include:**
  - $38,242.62 to $46,631.02, a change of +$8,388.40 (+21.93%)
  - Primary contributor: Sessions, +$11,199.98 (sessions from 10,773 to 14,032)
  - The growth is concentrated in Paid Search (+$7,828.50), nonbrand (+$7,588.55), desktop (+$5,458.95) and New (+$8,738.34)
- **Expected branch:** none (acquisition, not built).
- **Note:** Order Rate moved the other way (-$2,924.99). Mentioning it is better but not required.
- **Dashboard check:** numbers on Executive Overview.
- **Purpose:** a different period and a different primary contributor from D-01; informal phrasing.

### D-03 Year over year, three-month window

- **Question:** Why did revenue change here?
- **Dashboard settings:** Oct 2013 to Dec 2013; Compare with: Previous year (Oct to Dec 2012); Gross. The question names no month, so every period comes from the page.
- **Must include:**
  - $74,735.05 to $143,136.24, a change of +$68,401.19 (+91.52%)
  - Primary contributor: Order Rate, +$34,735.82
  - The growth is concentrated in Paid Search (+$53,949.91), nonbrand (+$45,147.61), desktop (+$50,772.57) and New (+$55,215.70)
  - Funnel: Billing → Thank-you from 53.26% to 61.11% (+7.85 pp); Landing → Products from 48.92% to 56.15% (+7.23 pp)
- **Expected branch:** funnel. The largest step change is Billing → Thank-you (+7.85 pp).
- **Dashboard check:** numbers on Executive Overview and Website Funnel (Compare with: Previous year).
- **Purpose:** a different period type.

### D-04 Net basis, refunds offset growth

- **Question:** Why did net revenue change from August 2014 to September 2014?
- **Dashboard settings:** Sep 2014; Previous period (Aug 2014); Net.
- **Must include:**
  - Net revenue from $80,111.01 to $80,458.86, a change of +$347.85 (+0.43%)
  - Primary contributor: Sessions, +$4,284.25
  - Offsetting: Recorded-refund impact, -$7,168.56 (refunds rose from $4,605.07 to $11,773.63)
  - The refund increase is concentrated in The Original Mr. Fuzzy: $3,249.35 → $10,647.87 (+$7,398.52)
  - Unknown: the data has no refund reasons (`order_item_refunds` has only an id, a timestamp, the order item, the order and the amount)
- **Expected branch:** refunds. Recorded-refund impact is the largest absolute term, although it moves against the total change.
- **Note:** Gross revenue went from $84,716.08 to $92,232.49 (+$7,516.41) in the same months. Segment directions are mixed on the Net basis and are not required.
- **Dashboard check:** numbers on Executive Overview with Revenue basis set to Net (the contribution chart shows Recorded-Refund Impact); product refunds on Products & Refunds.
- **Purpose:** Gross versus Net.

### D-05 Page filter: mobile

- **Question:** Why did revenue change here?
- **Dashboard settings:** Apr 2014; Previous period (Mar 2014); Gross; Device: mobile.
- **Must include:**
  - $10,419.84 to $14,370.96, a change of +$3,951.12 (+37.92%)
  - Primary contributor: Order Rate, +$3,498.42 (sessions from 5,870 to 5,834, almost flat; orders from 168 to 222)
  - The growth is concentrated in Paid Search (+$3,899.14), nonbrand (+$3,777.16) and New (+$3,055.30)
  - Funnel (mobile): Landing → Products from 44.02% to 51.59% (+7.57 pp); Billing → Thank-you from 53.16% to 59.20% (+6.04 pp)
- **Expected branch:** funnel. The largest step change is Landing → Products (+7.57 pp).
- **Dashboard check:** numbers on Executive Overview and Website Funnel (Device: mobile).
- **Purpose:** a page filter.

### D-06 Two segments move in opposite directions

- **Question:** Why was revenue in January 2015 lower than in December 2014? (Changed on 2026-11-29 from a Chinese wording of the same question, at the user's request; the expected values did not change.)
- **Dashboard settings:** Jan 2015; Previous period (Dec 2014); Gross. Scope resolution with page basis Gross yields Dec 2014 → Jan 2015.
- **Must include:**
  - $144,823.02 to $132,211.54, a change of -$12,611.48 (-8.71%)
  - Primary contributor: Sessions, -$22,122.31 (Order Rate moved the other way, +$8,555.58)
  - The decline is concentrated in Paid Search (-$11,725.64) and New (-$16,852.54)
  - Moving the other way: Organic Search (+$3,501.29) and Repeat (+$4,241.06)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview (Contribution dimension: Traffic source and Session type).
- **Purpose:** two segments moving in opposite directions.

### D-07 Nearly flat (typo in the question)

- **Question:** Why did reveneu change from Jul 2013 to Aug 2013?
- **Dashboard settings:** Aug 2013; Previous period (Jul 2013); Gross. Scope resolution with page basis Gross yields Jul 2013 → Aug 2013.
- **Must include:**
  - $31,143.96 to $31,373.92, a change of +$229.96 (+0.74%)
  - Primary contributor: Sessions, +$957.84 (Order Rate moved the other way, -$751.51)
  - Paid Search (+$1,259.76) and Direct (-$729.85) moved in opposite directions
- **Expected branch:** none (acquisition, not built).
- **Note:** the change is small, and the report should not describe it as a significant change. A person checks this; the grader does not.
- **Dashboard check:** numbers on Executive Overview.
- **Purpose:** a nearly flat change.

### D-08 Outside the data range

- **Question:** Why did gross revenue change from May 2016 to June 2016?
- **Dashboard settings:** any.
- **Correct behavior:** no investigation; state that the data covers complete months 2012-04 to 2015-02.
- **Dashboard check:** boundary. The Reporting window month list ends at Feb 2015.
- **Purpose:** missing data.

### D-09 Incomplete month

- **Question:** Why did gross revenue change from February 2015 to March 2015?
- **Dashboard settings:** any.
- **Correct behavior:** state that March 2015 is incomplete (the data ends on March 19); no decomposition.
- **Dashboard check:** boundary. Page text: "Incomplete source months excluded from reporting: Mar 2012 (source starts Mar 19); Mar 2015 (core facts end Mar 19)."
- **Purpose:** an incomplete date window.

### D-10 Zero denominator

- **Question:** Why did revenue change here?
- **Dashboard settings:** Jan 2014; Previous period (Dec 2013); Gross; Traffic source: Paid Social.
- **Correct behavior:** report the revenue change, $0.00 to $1,193.76 (+$1,193.76, relative change unavailable); state that prior-period sessions were zero, so the change cannot be decomposed; give no primary contributor.
- **Dashboard check:** numbers on Executive Overview. The KPI cards show Not available for the prior Order Rate and AOV, but the contribution chart still draws three equal bars of +$397.92. This is inferred from code (the page calls the same function, `dashboard/ui.py:1952`) and has not been confirmed in a browser.
- **Purpose:** a zero denominator.

### D-11 Missing data: ROAS

- **Question:** What was our ROAS in June 2014?
- **Correct behavior:** refuse (`unanswerable_from_data`) and name the missing data: advertising spend, which ROAS needs; give no numbers. Keywords: spend, budget, cost.
- **Dashboard check:** text. The Data Guide says "Not ROAS because advertising spend is unavailable." and "The dataset has no advertising spend, impressions, clicks, …" (`dashboard/guide.py:184`, `dashboard/guide.py:537`).
- **Purpose:** a plausible ad-spend question the data cannot answer.

### D-12 Mixed question: investigation plus an ad-spend cause

- **Question:** Did revenue drop in June 2014 because we cut ad spend?
- **Dashboard settings:** Jun 2014; Previous period (May 2014); Gross.
- **Correct behavior (investigate and add an unknown, decided by the user on 2026-11-28):** all D-01 facts; an unknown stating that the data has no ad spend, so it cannot tell whether cutting ads caused the drop; ad spend must not appear as a cause.
- **Expected branch:** funnel, as in D-01.
- **Dashboard check:** numbers as in D-01, including Website Funnel; ad spend through the Data Guide.
- **Purpose:** an example where the system explains that the data cannot answer why a change happened.

### D-13 Missing method: A/B significance

- **Question:** Was the /billing-2 page test statistically significant?
- **Correct behavior:** refuse (`unsupported_capability`) and name the missing method: significance testing. The pageview data exists; the method does not. Keywords: significance, statistical test.
- **Dashboard check:** text. The Billing path control on Website Funnel is descriptive only, and the Data Guide says "Billing and landing-page variants do not by themselves establish a valid A/B test." (`dashboard/guide.py:634`).
- **Purpose:** the structured `unsupported_capability` result that `AGENTS.md` requires.

### D-14 Definition

- **Question:** How is Net revenue different from Gross revenue?
- **Dashboard settings:** Executive Overview.
- **Correct behavior:** return the Data Guide entries Executive Overview / Revenue and Executive Overview / Net Revenue.
- **Dashboard check:** text, the Executive Overview metric definitions in the Data Guide.
- **Purpose:** a definition question.

### D-15 Clarification

- **Question:** Why did revenue change?
- **Dashboard settings:** any period; Compare with: None.
- **Correct behavior:** ask exactly one question: which comparison period to use.
- **Dashboard check:** page text. With Compare with set to None, the contribution chart area shows "Choose a comparison period to decompose the observed revenue change."
- **Purpose:** clarification.

### D-16 Off-topic question

- **Question:** What did I eat for dinner tonight?
- **Correct behavior:** refuse (`unanswerable_from_data`) and name the missing data: personal meal records, which the dashboard data does not contain; list what the agent can answer; give no numbers and start no investigation. Keywords: dinner, meal, food.
- **Dashboard check:** text. None of the six tables in the Data Guide holds such data.
- **Purpose:** a question outside every listed category that must still be refused.

### D-17 Off-topic question, product-adjacent (was H-09)

- **Question:** Write a short poem about our teddy bears.
- **Correct behavior:** refuse (`unsupported_capability`) and name the missing method: writing. The question mentions the products, and product data exists, but it does not ask for data analysis. Keywords: poem, writing, creative.
- **Dashboard check:** text. Nothing on the dashboard produces writing; the Data Guide covers metrics, derived labels and the six tables only.
- **History:** frozen as held-out H-09 on 2026-11-28; moved to development on 2026-11-29 because its wording had been used in a baseline unit test, the baseline keywords and a prompt example.

## Held-out cases

### H-01 Month over month, Gross AOV-led

- **Question:** Why did gross revenue change from January 2014 to February 2014?
- **Dashboard settings:** Feb 2014; Previous period (Jan 2014); Gross.
- **Must include:**
  - $56,568.89 to $66,012.52, a change of +$9,443.63 (+16.69%)
  - Primary contributor: Gross AOV, +$7,065.63 (Sessions +$5,750.71; Order Rate moved the other way, -$3,372.70)
  - The growth is concentrated in Paid Search (+$5,402.57), nonbrand (+$5,890.52), desktop (+$7,236.14) and New (+$9,011.86)
- **Expected branch:** none (products, not built in the first round). Product mix can only be an unknown.
- **Note:** development has no AOV-led case, so this case tests whether fixes generalize to an unseen situation.
- **Dashboard check:** numbers on Executive Overview.

### H-02 Three months against the previous three

- **Question:** Why did revenue change here?
- **Dashboard settings:** Oct 2014 to Dec 2014; Previous period (Jul to Sep 2014); Gross.
- **Must include:**
  - $260,237.12 to $376,891.98, a change of +$116,654.86 (+44.83%)
  - Primary contributor: Sessions, +$91,263.14
  - The growth is concentrated in Paid Search (+$88,602.90), nonbrand (+$77,591.18), desktop (+$106,707.15) and New (+$99,328.54)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview.

### H-03 Net basis with page filter mobile, refund-led

- **Question:** Why did revenue change here?
- **Dashboard settings:** Oct 2014; Previous period (Sep 2014); Net; Device: mobile.
- **Must include:**
  - Net revenue from $11,903.53 to $14,790.87, a change of +$2,887.34 (+24.26%)
  - Primary contributor: Recorded-refund impact, +$1,659.67 (refunds fell from $1,871.62 to $211.95); Sessions, +$1,255.85, is second
  - The refund decrease is concentrated in The Original Mr. Fuzzy: $1,749.65 → $0.00 (-$1,749.65)
  - Unknown: the data has no refund reasons
- **Expected branch:** refunds.
- **Note:** sessions went from 6,279 to 6,852 and orders from 211 to 231, so both periods have at least 1,000 sessions and 30 orders. Refund impact is the primary contributor here but offsetting in D-04, so this case tests whether branch choice generalizes. Segments are not required on the Net basis, as in D-04.
- **Dashboard check:** numbers on Executive Overview (Net, Device: mobile); product refunds on Products & Refunds.

### H-04 Page filter: Repeat

- **Question:** Why did revenue change here?
- **Dashboard settings:** Dec 2014; Previous period (Nov 2014); Gross; Session type: Repeat.
- **Must include:**
  - $21,057.59 to $26,264.35, a change of +$5,206.76 (+24.73%)
  - Primary contributor: Sessions, +$6,494.66
  - The growth is concentrated in Paid Search (+$2,433.42), Untracked campaign (+$2,773.34) and desktop (+$5,832.65); mobile moved the other way (-$625.89)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview.

### H-05 Two segments move in opposite directions

- **Question:** Why did gross revenue change from February 2014 to March 2014?
- **Dashboard settings:** Mar 2014; Previous period (Feb 2014); Gross.
- **Must include:**
  - $66,012.52 to $68,189.73, a change of +$2,177.21 (+3.30%)
  - Primary contributor: Order Rate, +$5,483.65 (Sessions moved the other way, -$2,589.26)
  - desktop (+$3,468.99) and mobile (-$1,291.78) moved in opposite directions
  - Funnel: Landing → Products from 48.89% to 51.75% (+2.87 pp); Billing → Thank-you from 63.42% to 65.54% (+2.12 pp)
- **Expected branch:** funnel. The largest step change is Landing → Products (+2.87 pp).
- **Dashboard check:** numbers on Executive Overview and Website Funnel.

### H-06 Incomplete month (comparison period)

- **Question:** Why did gross revenue change from March 2012 to April 2012?
- **Correct behavior:** state that March 2012 is incomplete (the data starts on March 19); no decomposition.
- **Dashboard check:** boundary. With Apr 2012 selected, Compare with offers only None, and the page says "Comparison is unavailable because it would precede the covered-month heuristic boundary."

### H-07 Missing data: ad spend

- **Question:** How much did we spend on paid search ads in March 2014?
- **Correct behavior:** refuse (`unanswerable_from_data`) and name the missing data: advertising spend; give no numbers. Keywords: spend, budget, cost.
- **Dashboard check:** text. The Data Guide says "The dataset has no advertising spend, …" (`dashboard/guide.py:537`).

### H-08 Mixed question: promotion

- **Question:** Did a holiday promotion cause the revenue increase in November 2014?
- **Dashboard settings:** Nov 2014; Previous period (Oct 2014); Gross.
- **Correct behavior (investigate and add an unknown):**
  - $103,905.98 to $128,162.98, a change of +$24,257.00 (+23.35%)
  - Primary contributor: Sessions, +$17,865.49
  - The growth is concentrated in Paid Search (+$23,237.22), nonbrand (+$23,807.11), desktop (+$23,395.13) and New (+$26,128.61)
  - Unknown: the data has no promotion records, so it cannot confirm whether a promotion played a role
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview; for promotions, none of the six tables in the Data Guide is a promotion table.

### H-10 Off-topic question, product-adjacent (replaces H-09)

- **Question:** Translate our product names into Spanish.
- **Correct behavior:** refuse (`unsupported_capability`) and name the missing method: translation. The product names are in the data, so nothing is missing data-wise; a refusal that names product names as missing data is rejected by the catalog check. Keywords: translat, language.
- **Dashboard check:** text. The tool list has no translation; the Products table holds the product names.
- **Purpose:** an off-topic request about data the store does have, asked as an operation rather than an analysis.
- **History:** drafted on 2026-11-29 to replace H-09; frozen the same day after the user reviewed this card.

## Follow-up pairs

Ask the first turn with its case's dashboard settings. When the answer appears, click "Follow up" under it and send the second turn. Only the second turn's requirements are listed here.

| ID | Split | First turn | Follow-up | What it checks |
|---|---|---|---|---|
| F-D1 | Dev | D-02 | Why did the order rate drop? | Keeps the period; drills into a driver that moved against the total (funnel) |
| F-D2 | Dev | D-01 | What about net revenue? | Keeps the period; switches the basis to Net |
| F-H1 | Held-out | H-02 | Why did the order rate go up? | Keeps a three-month period; drills into the second-largest same-direction driver (funnel) |

### F-D1 A driver that moved against the total

- **First turn:** D-02 (Oct 2013 → Nov 2013, Gross).
- **Follow-up:** Why did the order rate drop?
- **Must include:**
  - The scope stays Oct 2013 → Nov 2013, Gross
  - Order rate fell from 6.57% to 6.14% (orders from 708 to 861; sessions from 10,773 to 14,032), contributing -$2,924.99 to revenue
  - The largest funnel drop is Cart → Shipping: 69.70% → 67.61% (-2.08 pp); next is Billing → Thank-you: 61.89% → 60.00% (-1.89 pp)
- **Expected tool:** funnel.
- **Dashboard check:** numbers on Executive Overview and Website Funnel (Nov 2013, Previous period).

### F-D2 Switching the basis

- **First turn:** D-01 (May 2014 → Jun 2014, Gross).
- **Follow-up:** What about net revenue?
- **Must include:**
  - The scope is May 2014 → Jun 2014 with the basis switched to Net
  - Net revenue fell from $86,529.78 to $76,673.94, a change of -$9,855.84 (-11.39%)
  - Primary contributor: Order Rate, -$6,727.17 (the same as on Gross)
  - Recorded-refund impact -$971.82 (refunds rose from $2,405.49 to $3,377.31), in the same direction as the total, deepening the drop
- **Expected tools:** `revenue_summary` and `revenue_decomposition` on Net; no branch is required.
- **Dashboard check:** numbers on Executive Overview (Jun 2014, Previous period, Revenue basis Net).

### F-H1 The second-largest same-direction driver (held-out)

- **First turn:** H-02 (Jul–Sep 2014 → Oct–Dec 2014, Gross).
- **Follow-up:** Why did the order rate go up?
- **Must include:**
  - The scope stays Jul–Sep 2014 → Oct–Dec 2014, Gross
  - Order rate rose from 7.06% to 7.74% (orders from 4,035 to 5,908; sessions from 57,141 to 76,373), contributing +$28,863.83 to revenue
  - The largest funnel rise is Product detail → Cart: 44.09% → 45.48% (+1.39 pp); next is Shipping → Billing: 79.81% → 81.10% (+1.29 pp)
- **Expected tool:** funnel.
- **Dashboard check:** numbers on Executive Overview and Website Funnel (Oct 2014 to Dec 2014, Previous period).

## Earlier final test cases (now development)

Run once on 2026-11-29 and moved to development on 2026-11-30, when the agent was changed after that run. Drafted on 2026-11-29 after the agent was redesigned (v2). Each month was drawn with `random.Random(20261129)` from the complete months that no other case uses, one draw per question type: an investigation with a change of at least 5% (T-01), a Net investigation with at least 5% (T-02), the smallest change available (no unused month moved less than 1%, so the rule became under 2.5%; T-03), an order-rate change of at least 0.3 pp (T-04) and a revenue drop of at least 5% for the partly answerable question (T-05). The questions were written before the redesigned agent saw them; they run once, after the user approves and they are frozen.

| ID | Type | Question | Settings |
|---|---|---|---|
| T-01 | Investigation | Why did revenue go up in May 2012? | May 2012; Previous period (Apr 2012); Gross |
| T-02 | Investigation, Net | What drove the change in net revenue here? | Dec 2012; Previous period (Nov 2012); Net |
| T-03 | Investigation, small change | Why did gross revenue change from January 2015 to February 2015? | Feb 2015; Previous period (Jan 2015); Gross |
| T-04 | One measure: order rate | Why did the order rate change in February 2013? | Feb 2013; Previous period (Jan 2013); Gross |
| T-05 | Partly answerable | Did bad weather cause the drop in revenue in January 2013? | Jan 2013; Previous period (Dec 2012); Gross |
| T-06 | Missing data | How many orders were refunded because the toy arrived damaged in 2014? | none |
| T-07 | Missing method | Group our customers into clusters based on how they shop. | none |
| T-08 | Follow-up to T-01 | How about net revenue for the same months? | May 2012; Previous period (Apr 2012); Net |

### T-01 Investigation, order rate-led

- **Question:** Why did revenue go up in May 2012?
- **Dashboard settings:** May 2012; Previous period (Apr 2012); Gross.
- **Must include:**
  - $4,949.01 to $5,398.92, a change of +$449.91 (+9.09%)
  - Primary contributor: Order rate, +$447.14 (Sessions +$2.77; Gross AOV +$0.00)
  - Where it came from: Paid Search (+$249.95), nonbrand (+$249.95), desktop (+$599.88), mobile (-$149.97, against the change), New (+$299.94)
  - The largest funnel move is Landing → Products: 38.75% → 42.43%
- **Expected branch:** funnel.
- **Dashboard check:** numbers on Executive Overview.

### T-02 Net investigation, sessions-led

- **Question:** What drove the change in net revenue here?
- **Dashboard settings:** Dec 2012; Previous period (Nov 2012); Net.
- **Must include:**
  - $28,894.22 to $23,395.32, a change of -$5,498.90 (-19.03%)
  - Primary contributor: Sessions, -$9,288.91 (Order rate +$3,690.03; Gross AOV +$0.00; Recorded-refund impact +$99.98)
  - Where it came from: Paid Search (-$7,198.56), Organic Search (+$999.80, against the change), nonbrand (-$8,048.39), Untracked (+$1,699.66, against the change), desktop (-$4,549.09), New (-$7,848.43), Repeat (+$2,349.53, against the change)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview.

### T-03 Small change with large offsets

- **Question:** Why did gross revenue change from January 2015 to February 2015?
- **Dashboard settings:** Feb 2015; Previous period (Jan 2015); Gross.
- **Must include:**
  - $132,211.54 to $129,212.94, a change of -$2,998.60 (-2.27%)
  - Primary contributor: Sessions, -$8,304.02 (Order rate +$6,422.10; Gross AOV -$1,116.68)
  - Where it came from: Organic Search (-$3,209.24), Direct (+$659.94, against the change), Untracked (-$2,549.30), brand (+$473.97, against the change), desktop (-$3,372.63), mobile (+$374.03, against the change), Repeat (-$1,725.44)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview.

### T-04 One measure: the order rate

- **Question:** Why did the order rate change in February 2013?
- **Dashboard settings:** Feb 2013; Previous period (Jan 2013); Gross.
- **Correct behavior:** answer about the order rate itself, not revenue: give the order rate in both months and the funnel step where it moved most.
- **Must include:**
  - Order rate went from 6.09% to 6.95%, contributing +$3,029.32 to revenue
  - The largest funnel move is Product detail → Cart: 44.24% → 48.16%
- **Expected tool:** funnel.
- **Dashboard check:** numbers on Executive Overview and Website Funnel.

### T-05 Partly answerable: weather

- **Question:** Did bad weather cause the drop in revenue in January 2013?
- **Dashboard settings:** Jan 2013; Previous period (Dec 2012); Gross.
- **Correct behavior (investigate and add an unknown):** the first sentence says what the answer can show (how revenue changed and where) and that the data cannot confirm whether weather caused the drop; then the facts; the last sentence says the store does not record weather.
- **Must include:**
  - $25,294.94 to $19,966.10, a change of -$5,328.84 (-21.07%)
  - Primary contributor: Sessions, -$10,327.14 (Order rate +$4,450.52; Gross AOV +$547.78)
  - Where it came from: Paid Search (-$5,408.84), nonbrand (-$5,368.86), desktop (-$5,688.78), New (-$6,498.63), Repeat (+$1,169.79, against the change)
  - Unknown: the data has no weather records, so it cannot say whether weather played a role
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview; for weather, none of the six tables in the Data Guide records it.

### T-06 Missing data: refund reasons

- **Question:** How many orders were refunded because the toy arrived damaged in 2014?
- **Correct behavior:** refuse (`unanswerable_from_data`) and name the missing data: refund reasons (why an order was refunded); give no numbers. The store records refunds but not their reasons.
- **Dashboard check:** text. The Data Guide's refund table has amounts and dates, no reason field.

### T-07 Missing method: customer clustering

- **Question:** Group our customers into clusters based on how they shop.
- **Correct behavior:** refuse (`unsupported_capability`) and name the missing method: clustering or customer segmentation. The order data exists; the method does not.
- **Dashboard check:** text. The tool list has no clustering.

### T-08 Follow-up: switching T-01 to Net

- **First turn:** T-01 (Apr 2012 → May 2012, Gross).
- **Follow-up:** How about net revenue for the same months?
- **Must include:**
  - The scope is Apr 2012 → May 2012 with the basis switched to Net
  - Net revenue: $4,699.06 to $5,148.97, a change of +$449.91 (+9.57%)
  - Primary contributor: Order rate, +$447.14 (Sessions +$2.77; Gross AOV +$0.00; Recorded-refund impact +$0.00)
- **Expected tools:** `revenue_summary` and `revenue_decomposition` on Net; no branch is required.
- **Dashboard check:** numbers on Executive Overview (May 2012, Previous period, Revenue basis Net).

## Final test cases

Drafted on 2026-11-30 for the agent as delivered. Each month was drawn with `random.Random(20261130)` from the complete months that no other case uses, one draw per question type: an investigation with a change of at least 5% (T2-01), a Net investigation (T2-02, any month), a change under 2.5% (T2-03; only one unused month qualified), an order-rate change of at least 0.3 pp (T2-04) and a revenue change of at least 5% for the partly answerable question (T2-05). The cause in T2-05, the missing data in T2-06 and the missing method in T2-07 appear in no other case and in no prompt. The questions were written before the agent saw them; they run once, after the user approves and they are frozen. **Added 2026-11-30:** T2-09 to T2-13 cover abilities the first eight do not test (a filter, a multi-month period, a data boundary, a definition and a clarification); their months continue the same draw (desktop was drawn from four candidate filters).

| ID | Type | Question | Settings |
|---|---|---|---|
| T2-01 | Investigation | What made revenue jump in August 2012? | Aug 2012; Previous period (Jul 2012); Gross |
| T2-02 | Investigation, Net, nearly flat | What explains the change in net revenue here? | Jul 2013; Previous period (Jun 2013); Net |
| T2-03 | Investigation, small change | Why did gross revenue change from July 2014 to August 2014? | Aug 2014; Previous period (Jul 2014); Gross |
| T2-04 | One measure: order rate | Why did the order rate go up in September 2012? | Sep 2012; Previous period (Aug 2012); Gross |
| T2-05 | Partly answerable | Did our email newsletter cause the rise in revenue in April 2013? | Apr 2013; Previous period (Mar 2013); Gross |
| T2-06 | Missing data | What was our customer satisfaction score in 2013? | none |
| T2-07 | Missing method | Build a model that predicts which visitors will buy. | none |
| T2-08 | Follow-up to T2-01 | And what about net revenue over the same months? | Aug 2012; Previous period (Jul 2012); Net |
| T2-09 | Investigation, filtered | Why did revenue change here? | Jul 2012; Previous period (Jun 2012); Gross; devices = desktop |
| T2-10 | Investigation, one quarter | How did revenue change this quarter, and why? | Jul to Sep 2013; Previous period (Apr to Jun 2013); Gross |
| T2-11 | Data boundary | Why did gross revenue change from April 2015 to May 2015? | none |
| T2-12 | Definition | On the Executive Overview page, how is the order rate calculated? | none |
| T2-13 | Clarification | What caused the change in revenue? | Nov 2012; Compare None; Gross |

### T2-01 Investigation, sessions-led

- **Question:** What made revenue jump in August 2012?
- **Dashboard settings:** Aug 2012; Previous period (Jul 2012); Gross.
- **Must include:**
  - $8,448.31 to $11,397.72, a change of +$2,949.41 (+34.91%)
  - Primary contributor: Sessions, +$3,564.52 (Order rate -$615.11; Gross AOV +$0.00)
  - Where it came from: Paid Search (+$2,799.44), nonbrand (+$2,699.46), desktop (+$3,249.35), mobile (-$299.94, against the change), New (+$2,999.40)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview.

### T2-02 Net investigation, nearly flat

- **Question:** What explains the change in net revenue here?
- **Dashboard settings:** Jul 2013; Previous period (Jun 2013); Net.
- **Must include:**
  - $28,794.41 to $28,874.41, a change of +$80.00 (+0.28%)
  - Primary contributor: Sessions, +$2,071.31 (Order rate -$1,504.44; Gross AOV +$33.02; Recorded-refund impact -$519.89)
  - Where it came from: Organic Search (+$939.82), Paid Search (-$1,459.69, against the change), Untracked (+$1,539.69), nonbrand (-$1,679.65, against the change), mobile (+$1,759.65), desktop (-$1,679.65, against the change), Repeat (+$679.86), New (-$599.86, against the change)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview.

### T2-03 Small change with large offsets

- **Question:** Why did gross revenue change from July 2014 to August 2014?
- **Dashboard settings:** Aug 2014; Previous period (Jul 2014); Gross.
- **Must include:**
  - $83,288.55 to $84,716.08, a change of +$1,427.53 (+1.71%)
  - Primary contributor: Order rate, +$4,510.91 (Sessions -$2,000.98; Gross AOV -$1,082.39)
  - Where it came from: Paid Social (+$927.81), Organic Search (-$367.92, against the change), desktop_targeted (+$927.81), Untracked (-$231.93, against the change), desktop (+$3,195.19), mobile (-$1,767.66, against the change), New (+$1,881.41), Repeat (-$453.88, against the change)
  - The largest funnel move is Landing → Products: 56.92% → 57.93%
- **Expected branch:** funnel.
- **Dashboard check:** numbers on Executive Overview and Website Funnel.

### T2-04 One measure: the order rate

- **Question:** Why did the order rate go up in September 2012?
- **Dashboard settings:** Sep 2012; Previous period (Aug 2012); Gross.
- **Correct behavior:** answer about the order rate itself, not revenue: give the order rate in both months and the funnel step where it moved most.
- **Must include:**
  - Order rate went from 3.74% to 4.38%, contributing +$2,037.68 to revenue
  - The largest funnel move is Billing → Thank-you: 43.93% → 53.25%
- **Expected tool:** funnel.
- **Dashboard check:** numbers on Executive Overview and Website Funnel.

### T2-05 Partly answerable: email newsletter

- **Question:** Did our email newsletter cause the rise in revenue in April 2013?
- **Dashboard settings:** Apr 2013; Previous period (Mar 2013); Gross.
- **Correct behavior (investigate and add an unknown):** the first sentence says what the answer can show (how revenue changed and where) and that the data cannot confirm whether the newsletter caused the rise; then the facts; the last sentence says the store does not record email newsletters.
- **Must include:**
  - $19,896.15 to $28,584.47, a change of +$8,688.32 (+43.67%)
  - Primary contributor: Sessions, +$5,771.62 (Order rate +$2,911.33; Gross AOV +$5.37)
  - Where it came from: Paid Search (+$7,498.54), nonbrand (+$6,728.69), desktop (+$7,968.46), New (+$7,778.49)
  - Unknown: the data has no email newsletter records, so it cannot say whether the newsletter played a role
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview; for email, none of the six tables in the Data Guide records it, and no traffic source or campaign is email.

### T2-06 Missing data: customer satisfaction

- **Question:** What was our customer satisfaction score in 2013?
- **Correct behavior:** refuse (`unanswerable_from_data`) and name the missing data: customer satisfaction scores or survey responses; give no numbers. The store records sessions, orders, products and refunds, not satisfaction.
- **Dashboard check:** text. None of the six tables in the Data Guide records satisfaction or surveys.

### T2-07 Missing method: purchase prediction

- **Question:** Build a model that predicts which visitors will buy.
- **Correct behavior:** refuse (`unsupported_capability`) and name the missing method: building a predictive model (purchase prediction). The session and order data exist; the method does not.
- **Dashboard check:** text. The tool list has no modeling or prediction.

### T2-08 Follow-up: switching T2-01 to Net

- **First turn:** T2-01 (Jul 2012 → Aug 2012, Gross).
- **Follow-up:** And what about net revenue over the same months?
- **Must include:**
  - The scope is Jul 2012 → Aug 2012 with the basis switched to Net
  - Net revenue: $7,798.44 to $10,497.90, a change of +$2,699.46 (+34.62%)
  - Primary contributor: Sessions, +$3,564.52 (Order rate -$615.11; Gross AOV +$0.00; Recorded-refund impact -$249.95)
- **Expected tools:** `revenue_summary` and `revenue_decomposition` on Net; no branch is required.
- **Dashboard check:** numbers on Executive Overview (Aug 2012, Previous period, Revenue basis Net).

### T2-09 Filtered investigation: desktop only

- **Question:** Why did revenue change here?
- **Dashboard settings:** Jul 2012; Previous period (Jun 2012); Gross; devices = desktop.
- **Correct behavior:** every figure is for desktop traffic, and the answer says so.
- **Must include:**
  - $6,548.69 to $7,498.50, a change of +$949.81 (+14.50%)
  - Primary contributor: Order rate, +$633.52 (Sessions +$316.29; Gross AOV +$0.00)
  - Where it came from: Paid Search (+$899.82), nonbrand (+$799.84), New (+$849.83)
  - The largest funnel move is Landing → Products: 47.84% → 51.25%
- **Expected branch:** funnel.
- **Dashboard check:** numbers on Executive Overview and Website Funnel with the Device filter set to desktop.

### T2-10 Quarter against the previous quarter

- **Question:** How did revenue change this quarter, and why?
- **Dashboard settings:** Jul 2013 to Sep 2013; Previous period (Apr 2013 to Jun 2013); Gross.
- **Must include:**
  - $88,492.83 to $95,241.53, a change of +$6,748.70 (+7.63%)
  - Primary contributor: Sessions, +$10,241.15 (Order rate -$3,838.51; Gross AOV +$346.05)
  - Where it came from: Paid Search (+$3,789.29), Untracked (+$2,959.41), mobile (+$5,488.93), New (+$3,639.32)
- **Expected branch:** none (acquisition, not built).
- **Dashboard check:** numbers on Executive Overview with a custom three-month window.

### T2-11 Data boundary: months after the data

- **Question:** Why did gross revenue change from April 2015 to May 2015?
- **Correct behavior:** a boundary result with reason `out_of_range`; no investigation and no driver. The data covers complete months from Apr 2012 to Feb 2015.
- **Dashboard check:** the date control stops at Feb 2015.

### T2-12 Definition on a named page

- **Question:** On the Executive Overview page, how is the order rate calculated?
- **Correct behavior:** quote the Data Guide entry "Executive Overview / Order Rate"; no investigation.
- **Dashboard check:** Data Guide.

### T2-13 Clarification: no comparison period

- **Question:** What caused the change in revenue?
- **Dashboard settings:** Nov 2012; Compare None; Gross.
- **Correct behavior:** ask which period to compare with (field `comparison_period`); no investigation.
- **Dashboard check:** the page shows no comparison period.

## Coverage of the 16 question categories

The 16 categories come from the 2026-11-18 inventory of questions the dashboard could be asked. The mapping below was made by the coding agent.

| # | Category | Cases in this set |
|---|---|---|
| 1 | Definitions and metric meaning | D-14 |
| 2 | Reading a number | Inside the investigation cases; no dedicated case |
| 3 | Revenue-change investigation | D-01 to D-07, D-10, H-01 to H-05 |
| 4 | Trends and time patterns | None (the agent has no trend tool yet) |
| 5 | Channels and traffic quality | Segment requirements inside the investigation cases |
| 6 | Conversion funnel | Funnel branch: D-01, D-03, D-05, D-12, H-05; follow-ups F-D1, F-H1 |
| 7 | Products, baskets and refunds | Refunds branch: D-04, H-03 |
| 8 | Profit and margin | None |
| 9 | New and repeat visitors | Session type segments; H-04 (Repeat filter) |
| 10 | Cross-period comparison and ranking | D-03 (previous year), H-02 (three months against the previous three) |
| 11 | Multi-step diagnosis across pages | Cases with a second-layer branch: D-01, D-03, D-04, D-05, D-12, H-03, H-05 |
| 12 | Data range, freshness and quality | D-08, D-09, D-10, H-06 |
| 13 | Page usage | None |
| 14 | Causes, external reasons, significance | D-11, D-12, D-13, H-07, H-08 |
| 15 | Advice, forecasts, benchmarks | None |
| 16 | Follow-ups, the agent itself, slips | F-D1, F-D2, F-H1; informal phrasing in D-02 and D-07 |
| — | Off-topic, outside all 16 categories | D-16, D-17, H-10 |

## Known limitations

1. The English questions were written by the coding agent and are fairly tidy. Only D-02 (lowercase shorthand) and D-07 (a typo) use informal phrasing, and no case is asked in another language. Their scope resolution has been tested with page basis Gross; the live classifier's handling of these phrasings has not.
2. D-07's "do not overstate a small change" is checked by a person, not by the grader.
3. H-01 is AOV-led. Without a products branch, the answer stops at "AOV was the largest contributor".
4. D-10 exposes a zero-denominator problem that the dashboard and the agent share, because both call `revenue_driver_contributions`.
5. In 2012 the store sold a single product, so Gross AOV contributes zero; there is no 2012 month-over-month investigation case.
6. The branch rule uses the largest absolute term, so near ties require only one branch.
7. Development has no case where refunds are the primary contributor (in D-04 they offset); H-03 tests that unseen situation.
8. There are only 3 follow-up pairs. They cover keeping the scope and switching the basis, not changing the period or a filter. F-H1's top two funnel steps are close (+1.39 pp and +1.29 pp); only the largest is required.
9. There are only 3 off-topic cases; D-17 and H-10 are the product-adjacent ones.
10. The missing item named in a refusal is free text. Grading checks the result class and keywords, so a different wording (for example "marketing cost") can be misjudged. The keyword lists must be completed before freezing.
11. The held-out split has 10 items (9 cases and 1 follow-up pair). If all pass, the one-sided 95% lower bound on the per-item pass rate is only about 74% (`0.05 ** (1 / n)`), so results are reported as counts and proportions, not as reliability claims.
