# Autonomous Marketing & Revenue Investigation Agent

A Streamlit revenue dashboard for the Maven Fuzzy Factory e-commerce dataset, plus a bounded AI agent that investigates revenue changes, the trend across the page's months, and how one period breaks down. The agent reports observed drivers and contributions, not causes.

## What it does

- **Dashboard:** Executive Overview, Acquisition, Website Funnel, Products & Refunds, and a Data Guide. Filters sit above each page.
- **Investigation agent** (right panel, collapsible): reads the page's period, filters and revenue basis and works in a ReAct-style loop. It first states how it reads the question (what is asked, which measure, whether it asks about a change, the revenue basis it names, and what it can and cannot answer), writes a one-line thought before every step (a step may list several tool calls), and then answers. The periods and revenue basis come from that reading and the page settings; no step of the agent matches keywords.
  - The answer leads with the reason, in two to four sentences, the way an analyst reports to a manager, for example: "Gross revenue fell $8.88K (9.99%), mostly because the order rate slipped from 7.57% to 6.99%, which cost $6.73K [EV-001, EV-002]." (June 2014 versus May 2014.) Figures use the dashboard's format (two decimals, $K and $M). For a partly answerable question, code puts what it can and cannot answer before the facts and what the data lacks after them; other answers carry no caveat unless the data itself prevents the answer.
  - Before it accepts an answer, code checks that the evidence covers what the question needs (for a revenue question: the summary, the decomposition, the four segment breakdowns, and the funnel or refund branch of the part that moved most); anything missing is fetched and the model answers again with it. Code, not the model, records the facts behind the answer from that evidence.
  - Every number in an answer is filled in by code from recorded evidence, and each sentence ends with the evidence it cites (badges that match the Evidence tables). Below the answer, **Evidence** shows each record as a table with one line on how it is calculated (for example, the revenue decomposition is a Shapley split of sessions × order rate × AOV), and **Investigation trace** shows every step. Each evidence line lists every row with its values in both periods, so the model sees which row a figure belongs to, and the share of the change of each decomposition term, segment and product, so it can judge how large a part is; funnel steps are compared in percentage points only. Code checks only the answer's structure (every number is an evidence reference; each item is one sentence that cites evidence and names in words every row it cites; the first sentence gives the value of what moved most (or of the measure asked about); the earlier period comes before the later one; no number repeats; a decomposition term larger than the whole change comes with the term that offset it; at most four sentences and about 90 words); a closing sentence that cites nothing is taken as what the data cannot show and moved to the unknown claim; whether the wording fits the evidence is judged by meaning during evaluation. If the model's answer fails twice, code writes the answer from the verified facts.
  - Every run has budgets (8 tool calls, 1 repeat, 90 seconds, 12 iterations) and ends with a stop reason and a trace that includes each thought.
  - Definition questions are answered from the Data Guide. A question the data or tools cannot answer gets one sentence that names the missing data or method, for example "This question needs ad spend, which the dashboard data does not contain, so I cannot answer this question."; code checks the named data against the data catalog. A partly answerable question (for example whether a cut in ad spend caused a drop) is answered for the part the data covers, saying first what it can and cannot answer.
  - A period outside the data returns a boundary result; when a period has no sessions or orders, the answer says the change cannot be split into its parts.
  - A **Follow up** button under each answer asks the next question with the earlier scope; without it, every question starts fresh.
  - The agent uses the page's global filters, and on Acquisition also its Ad content and Referrer type filters. Page controls its tools cannot apply (Acquisition and Funnel landing page, Funnel product-detail page and billing path, Products & Refunds product, item role, order size and purchase-date refund basis) are listed above the question box and under each question as "Not applied by the agent", so a mismatch with the page is visible.
  - The periods a question names override the page: months (June 2014, May and June 2014), quarters (Q1 2014, 2014年第一季度) and years (2013, from 2013 to 2014); a named quarter or year is cut to the months the data covers. One named period is compared with the period of the same length before it when the page's comparison does not cover it (a several-month period whose previous period starts before the data is read from its own trend). A time the agent cannot turn into whole months ("last month", "the past 3 months", a week or a day, "Q3" with no year) gets a clarifying question instead of the page's period. Whenever code changes the period a question asked for (a year cut to the months with data, a default comparison, a trend read because the earlier period has no data), a "Period:" line under the answer says so; a question about the first month of data, or a comparison before it, names both periods and says no comparison is made. With no comparison period, a change question is read from the trend of the page's months (which month rose or fell most, and why); only a one-month page with no comparison and no month in the question gets a clarifying question.
  - A question about one period (which traffic source, campaign, device or session type brings the most revenue or has the highest order rate, where the funnel loses the most sessions, which product has the most refunds) is answered from one-period breakdowns, with or without a comparison period.
- **Scope:** Gross or Net revenue change between two periods, or a change in sessions, order rate, average order value or refunds: the change, its decomposition into sessions, order rate and AOV (plus refunds for Net), the contributors by traffic source, UTM source, campaign, device or session type, and two branches, the website-funnel step and the product refunds that moved most. Also the monthly trend of the current period (start, end, peak, and the largest monthly rise and drop with their decomposition) and one-period breakdowns by segment, funnel step and product. A/B-test analysis and forecasts are not supported.

## Run it

The data and database are not in this repository. Fetch the pinned public data first:

```bash
git clone https://github.com/saraswathiTR/Maven-Fuzzy-Factory-E-Commerce-Business-Intelligence.git tmp/maven-fuzzy-source
git -C tmp/maven-fuzzy-source checkout --detach e9a5f12296021570172de75cc98fd22e4c3a705c

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/build_database.py --force
.venv/bin/streamlit run app.py
```

Open the printed URL (normally `http://localhost:8501`) in a window at least 1280 px wide; narrower windows show the agent below the page. The dashboard works at this point; the agent needs a model, below.

## Connect the agent to a model

The agent calls OpenAI `gpt-5.4-mini-2026-03-17` through the Responses API with a strict JSON schema; the evaluation's AI judge calls `o3`. No key is stored in the repository.

1. Create an API key and export it in your shell, for example in `~/.zshrc`:

   ```bash
   export OPENAI_API_KEY="your key"
   ```

2. Restart Streamlit. In the agent panel, open the settings icon and keep **OpenAI (live)** selected.

`GTM_OPENAI_MODEL` overrides the agent model.

**No API key?** Choose **Example replays (no model call)** in the same settings. Each page offers three recorded runs of the agent (gpt-5.4-mini) taken from the evaluation, including one two-turn follow-up on Website Funnel. Showing an example sets the dashboard's period, comparison, revenue basis and filters to the ones it was asked with, then replays the model's recorded decisions through the unchanged tools, checks and renderer, so every number is recomputed from the local database. You cannot ask a new question in this mode. The examples are built by `.venv/bin/python -m evaluation.build_examples`.

## Test

```bash
.venv/bin/python -m pytest -q
```

Tests cover the metric layer, dashboard behavior, the agent's tools, validator and orchestrator, and the evaluation code: every frozen case in `evaluation/cases/` is recomputed by two independent computations against the real database. Tests that need the database are skipped if it is missing.

## Evaluation

The agent is graded against frozen cases and compared with a baseline that uses no LLM. How the evaluation works is in [`evaluation/README.md`](evaluation/README.md); the cases and their grading contracts are in [`evaluation/gold-set.md`](evaluation/gold-set.md); the run folders behind each number are described in [`evaluation/results/README.md`](evaluation/results/README.md).

- **Cases:** 50 frozen cases. Expected values come from two independent computations (the agent's tools with the dashboard functions, and a pandas recomputation over the raw tables), which agree on all 1,124 values.
  - Development: 33 questions and 4 follow-up pairs, used to improve the agent.
  - Final test: 12 questions and 1 follow-up pair (T2-01 to T2-13): investigations (Gross, Net, a nearly flat month, a filter, a quarter), one question about the order rate only, a partly answerable question, missing data, a missing method, a data boundary, a definition, a clarification and a follow-up. Their months were drawn at random from months no other case uses; the user reviewed them, they were frozen before the agent saw them, and they were run once, on 2026-11-30.
  - Each time the agent changed substantially, a test set that had already been run and inspected moved to development and a new one replaced it.
- **Grader:** code checks every value it can compute: status, scope, revenue change, primary contributor, segments, funnel or refund branch, refusal class and tool calls.
  - An AI judge (`o3`, a different model line from the agent) judges the model-written text by meaning, one criterion per call, and returns a label with a quoted excerpt and a reason. Checks that count toward passing: the answer answers the question; a partly answerable question first says what it can and cannot answer; a refusal names the right missing item; an unknown names the asked cause; a zero-denominator answer says the change cannot be split.
  - Two judge results are reported separately: answers that disagree with their evidence, and unsupported interpretations.
  - The judge agreed with 43 of 45 human labels (26/27 rows used to fix its rules, 17/18 rows judged once). Both misses are lenient verdicts on the two separately reported checks.
- **Baseline:** the same tools, scope rules and checks, with keyword routing, a fixed sequence of tool calls and code-written answers (`evaluation/baseline.py`).

Final test results (run once; the agent answered each item 3 times):

| | Agent (`gpt-5.4-mini`) | Fixed-query baseline |
|---|---|---|
| Items passed on every run | 11/13 | 9/13 |
| Runs passed | 37/39 | 9/13 |
| Routing correct | 39/39 | 13/13 |
| Numeric or scope errors | 0/24 | 3/8 |
| Correct driver (investigations) | 21/21 | 4/7 |
| Answers that disagree with their evidence (judge) | 0/24 | 0/8 |
| Unsupported interpretations (judge) | 2/48 | 0/16 |
| Answers written by code after the model's answer failed the checks twice | 7/24 | 8/8 (always) |
| Mean seconds per answer | 7.9 | 0.25 |

- **The agent's two failed runs:**
  - Agent error (T2-01, 1 of 3 runs): the first sentence named the main driver (sessions) without its amount, and a few figures were left at the end of a sentence without words around them.
  - Judge error (T2-04, 1 of 3 runs): the answer gave the order rate in both months and, in the next sentence, the funnel step that moved most, which the judge's own rule allows; the judge still failed it.
- **The two unsupported interpretations** were both judge errors: the judge said the store does not record device type, which it does.
- **The baseline's failures:** three questions use words its keyword list does not know as a change ("jump", "rise", "what about"), so it answered about one month only and got the scope and numbers wrong; one refusal named no missing item.
- **Sample size:** with 13 items, 11/13 has a one-sided 95% lower bound of about 59%, so these are counts, not reliability claims.
- **Development check** (37 items, 1 run each, the last round before the final test): 35/37, with no numeric or scope error and the right driver in 20/20 investigations. The two failures were a reversed period ("fell from $80.1K to $88.9K"; a check for it was added before the final test) and a refusal that repeated the question instead of naming the missing data.
- **Ceiling check:** to separate the mechanism from the model, the model's three jobs (reading the question, choosing tools, writing the answer) were done by Claude (Opus 5.5) in place of `gpt-5.4-mini`, without seeing the expected answers, for the 29 original development items while everything else ran unchanged; all 29 passed, including the judge's checks (`evaluation/results/20261130-oracle-ceiling/`). The remaining failures therefore come from the model's and the judge's variability, not from a case the pipeline cannot pass.
- **Cost:** about $0.85 for the final test, including the judge.

Second test set (T3), run once on 2026-12-01 on the current agent, which includes every change listed under "Changes after the final test":

- **Cases:** a main set of 20 of the dashboard's most common questions (Executive Overview 7, Acquisition 5, Website Funnel 4, Products & Refunds 3, a Data Guide definition 1) and 8 probes, one for each known problem, reported apart. What each question asks and its page settings are fixed in [`evaluation/t3.py`](evaluation/t3.py); periods were drawn with a fixed seed from windows no earlier case uses; the wording was written by `gpt-5.5`, which saw only what a user sees of the dashboard. Expected values come from the same two independent computations (303 values agree). The user reviewed the cases ([`evaluation/t3-review.md`](evaluation/t3-review.md)) and they were frozen before the agent saw them. A first draft was discarded before any run because its questions showed that "from last month" made the agent ask which months to use; that was fixed, and the set was drawn and written again (`evaluation/t3_draft1_*`).
- **Grading:** as for the final test, plus one contract for questions that ask for a figure (a share, a growth rate, a change): the answer must show each expected figure as the dashboard displays it.

| Main set (20 questions) | Agent (`gpt-5.4-mini`, 3 runs each) | Fixed-query baseline (1 run each) |
|---|---|---|
| Questions passed on every run | 15/20 | 7/20 |
| Runs passed | 54/60 | 7/20 |
| Numeric or scope errors | 0/57 | 2/19 |
| Correct driver (investigations) | 15/15 | — |
| Answers that disagree with their evidence (judge) | 4/57 | 0/19 |
| Answers written by code after the model's answer failed the checks twice | 1/57 | always |

- **The six failed runs:** two agent errors (T3-04: the answer gave the order rate's change but not where in the funnel it moved; T3-06: it said average order value fell by $12.76 when it rose from $51.73 to $64.49, and gave -19.79% instead of +24.67%). The other four answered correctly and failed only the judge's rule that every later sentence stays on the measure asked about: each added a sentence on revenue or the overall conversion.
- **The baseline** answered the five change questions and the definition. Of the six figure questions it passed one (T3-14), where the order rate it always reports happens to equal the overall conversion asked about; it passed none of the one-period breakdowns or the trend question, which need the model to choose a breakdown or a month.
- **Probes (8):** the three fixed problems held in every run (the page's comparison called "the previous year", "does the data prove a cause?" answered No, a one-row breakdown against a stated threshold). Still present: a question about why the reporting months start and end where they do was refused as missing data instead of answered from the Data Guide entry; a question whether a selection is empty and how its rate is shown was answered with the definition only; a question asking for three values passed 1 of 3 runs. One probe picked the two refund-rate definitions instead of "Refunded Amount" (arguable). One answer was right ("not available") but failed the check, which matches "Not available" case-sensitively; it is counted as graded.
- **Interruption:** the run stopped after 10 of 28 cases when the day's OpenAI quota ran out; the other 18 had produced no answer and were run later the same day with the same code and cases. Results are combined in [`evaluation/results/t3-results.md`](evaluation/results/t3-results.md).
- **Sample size:** 15/20 has a one-sided 95% lower bound of about 54%.
- **Cost:** about $1.84 at list prices, including the judge.

To reproduce:

```bash
.venv/bin/python -m evaluation.build_cases
.venv/bin/python -m evaluation.judge --validate development
.venv/bin/python -m evaluation.run_eval --system baseline --split all
.venv/bin/python -m evaluation.run_eval --system agent --split all --runs 1
.venv/bin/python -m evaluation.run_eval --system agent --split final_test --final --runs 3
.venv/bin/python -m evaluation.run_eval --system agent --split test3 --final --runs 3
.venv/bin/python -m evaluation.t3_results evaluation/results/<first run> evaluation/results/<second run> --baseline evaluation/results/<baseline run>
```

`build_cases` recomputes every case with both computations and never rewrites a frozen file. The agent run and the judge need `OPENAI_API_KEY` (above). The judge's held-out rows and the final-test split require `--final` because each is meant to run once. Every run writes `answers.md`, a table of each question beside the complete answer.

## Layout

- `dashboard/`: metrics, charts, filters, and UI
- `investigation/`: agent (context, tools, evidence, validator, fact templates, providers, orchestrator)
- `evaluation/`: how the evaluation works (`README.md`), gold set, case builder, independent recomputation, fixed-query baseline, grader, runner, AI judge (`judge.py`, rules in `judge.md`, human labels in `judge_validation.json`), and answer tables (`answers.py`)
- `scripts/build_database.py`: builds the SQLite database from the CSVs
- `docs/data-contract.md`: tables, joins, and metric definitions

## Changes after the final test

The final test ran once, on 2026-11-30, and its results above are unchanged. These changes came after it and were developed with the unit tests and development questions (the first three and the example replays were also checked in the browser); the second test set (T3, above) tests the agent with all of them:

- Answers use the dashboard's number format (two decimals) instead of one decimal.
- The Details panel under an answer was removed (it repeated the answer); the evidence tables show only the rows the question uses and a line on how each is calculated.
- A question that names one month with no comparison for it is compared with the month before, instead of getting a clarifying question.
- The Acquisition page's Ad content and Referrer type filters reach the agent; page controls it cannot apply are listed under the question.
- Without an API key, the agent panel replays recorded runs of the agent (Example replays).
- New tools for the trend across the page's months and for one-period breakdowns; a change question on a page with no comparison period reads the trend instead of asking which period to compare; the question-reading step sees the page's filters.
- Questions that name a quarter or a year, or several months that share one year, are answered for that period; time words the agent cannot read as whole months get a clarifying question. Before, such a question was answered for the page's period without saying so.
- A new answer check sends back figures left without words (two figures side by side, or a figure after the full stop), the problem behind the agent's failed final-test run (T2-01).
- After a 50-question walkthrough of the live dashboard (`docs/experiments.md` E39): a follow-up that names no period keeps the earlier comparison (before, "Which campaign moved most?" could lose it and describe one period as a change); a question about a page control the tools cannot apply (such as "this landing page" or the selected product) stops and says so, instead of answering from the unfiltered data; a time counted back from today ("last week") gets a clarifying question instead of a refusal; and the funnel table no longer fails when a step has no sessions in one period.
- A question about one item of a change ("what moved against it?", "which campaign moved most?") is answered with that item first, instead of repeating the whole change; product revenue and billing-page comparisons are refused as missing methods instead of being answered with another measure.
- The product breakdown also gives each product's revenue, units, gross margin and purchase-cohort refund rate, and the segment breakdown gives each segment's change in sessions when a comparison period is set, so questions such as "which product earns the most?" and "which UTM source gained the most sessions?" are answered instead of refused (values checked against raw SQL).
- After a second walkthrough of 50 dashboard questions (`docs/experiments.md` E40, E41): the step that reads the question also lists what it asks for (a part of the change, what moved against it, which segment, step or product and by which measure, and whether it is a yes-or-no question). The first sentence must give the first of these with its value and the answer must cover the rest; a yes-or-no question starts with Yes or No. These checks of what the answer leads with get one more try and then keep the model's answer if it states a figure, instead of replacing it with a generic code-written one, which before this answered a different question. The model gets two repairs instead of one. A what-if question is refused as a missing method; a refusal that blames missing data for a period is checked against the data's months and becomes a boundary message; an answer that says a row is absent ("no UTM source lost sessions") counts as answering. The segment breakdown adds revenue per session and the Website Funnel page's final observed conversion; the Data Guide explains rates with no denominator (shown as Not available, not 0%).
- After a third walkthrough of 50 new dashboard questions (`docs/experiments.md` E42, E43): a `calculate` tool does arithmetic on values already in the evidence (a share, a growth rate, a difference, a per-unit value, a margin percentage). The model writes the formula with evidence references only, code computes it, and the Evidence panel shows the formula with each value, so no model types a number. The revenue summary now names every measure on the Executive Overview cards in both periods, the funnel evidence gives the overall observed conversion and the sessions that went on from each step, and a breakdown's share says whose share it is (revenue or recorded refunds). When the question asks for something no evidence or calculation gives, the answer says so first ("The investigation tools do not give …") instead of a code-written answer about another measure. On 20 questions that need such a figure, 14 passed in the first round, against none before (E43); after two more rounds of fixes to the answer checks (they no longer send back an answer that leads with a calculated figure, keep the valid first sentences of a last answer that breaks a later one, and let code rewrite an unknown sentence that still fails instead of failing the whole run), new questions written after each round passed 6/9, 7/10 and 7/8. A one-row breakdown cited without its row label, a reading that does not name the measure a change question asks about, and the model swapping a rate for an amount while repairing still fail (E43).
- Fixes of known problems before a second test set (`docs/experiments.md` E43, round 4): time words that restate the page's own periods ("versus the previous year" on a page that compares with the previous year) no longer get a clarifying question; a definition question that names the page's refund basis is answered instead of refused; "does the data prove that X caused Y?" is answered No; a breakdown of one row can be cited without its row label; the Data Guide explains which months are reported and why. Re-checked on 10 questions, one run each: 8 answered correctly. A question that asks both whether a selection is empty and how its rate is shown is still read as a definition or refused.
- These were developed against 14 new development questions (G-01a to G-12) about no comparison period, one-period questions and the Acquisition page's filters. Expected values come from the same two independent computations (1,525 values agree). The last of three rounds passed 12 of 14 with one run each ([`evaluation/README.md`](evaluation/README.md)); these questions are development cases, not a test set.

## Limitations

- The dataset is fictional and has no ad spend, refund reasons, weather or technical logs, so the agent can say which part of revenue moved but not why customers behaved that way.
- Evaluation is small: 13 final-test items and a second test set of 20 questions plus 8 probes. The final-test questions were written by the coding agent (only their months and the filter were drawn at random); the T3 main set was worded by another model, but what each question asks was chosen by the coding agent. The judge agreed with 43 of 45 human labels and still makes occasional errors (two in the final test).
- The answer checks are structural. They catch a missing amount for the main driver, a reversed period, an unnamed row and an uncited sentence, but not figures left without words around them (T2-01).
- A calculation is only as right as the inputs the model picks; the Evidence panel shows its formula with each value so a reader can check it. The checks of what an answer leads with still expect a revenue change for change questions, so they can send back a correct calculated answer about another measure (E43).
- When the model's answer fails the checks twice, code writes it from the verified facts (7 of 24 answers in the final test); these answers are correct but more formulaic. Since the E41 changes this happens only when an answer still has an error after two repairs, and the code-written answer does not follow the question's asks.
- What the question asks for is read by the model, and whether an answer gives it is checked by which evidence rows it cites, not by meaning: an answer can cite the right row and still describe it loosely, and a question whose asks the model misreads is checked against the wrong rows.
- Answers take about 8 seconds, because the agent writes a thought before every step.
- Follow-ups keep the earlier scope only when the Follow up button is used, and only the previous answer is carried over.
- The trend tool reads whole months only, so it does not follow the Overview page's weekly or quarterly grain; the panel says so when another grain is chosen.
- Landing page, product-detail page, billing path and product choices are not applied by the agent's tools; the panel lists them when they are set, and a question that mentions one is not answered. The check is by keyword, so a question that refers to such a control in other words can still be answered from the unfiltered data.
- The answers to the new one-period and trend questions were checked on 14 development questions only, one run each. The model sometimes still adds a caveat sentence with a citation, or describes a small dollar contribution as a level ("flat at $21.99").

## Resources

- Data: [Maven Analytics toy store database](https://mavenanalytics.io/data-playground/toy-store-e-commerce-database), via the public copy above (pinned commit).
- Libraries: Streamlit, streamlit-shadcn-ui, pandas, Plotly, openai, pytest.
- Models: OpenAI `gpt-5.4-mini` (agent) and `o3` (evaluation judge) through the Responses API.

## AI assistance

AI coding assistants were used for implementation, tests, and documentation of this project.
