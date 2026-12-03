# Autonomous Marketing & Revenue Investigation Agent

A Streamlit revenue dashboard for the Maven Fuzzy Factory e-commerce dataset, plus a bounded AI agent that answers
questions about it: why revenue or another measure changed between two periods, how it moved across the page's months,
and how one period breaks down. The agent reports observed drivers and contributions, not causes. Every amount, rate
and count in its answers is filled in by code from recorded evidence; the model itself types only period labels and
thresholds quoted from the question.

## Submissions

1. **Project proposal:** [`proposal.pdf`](proposal.pdf)
2. **Midpoint video:** https://youtu.be/LwekXtHABow
3. **Final video:** https://youtu.be/JO7aBAhdmCU

## Results

On the final test (T3), the 20 most common dashboard questions, frozen before the agent saw them and run once:

| Final test, 20 questions | Agent (`gpt-5.4-mini`, 3 runs each) | No-LLM baseline (1 run each) |
|---|---|---|
| Questions passed on every run | **15/20** | 7/20 |
| Runs passed | 54/60 | 7/20 |
| Number or scope errors | 0/57 | 2/19 |
| Correct main driver (investigation and trend questions) | 15/15 | 4/5 |
| Answers that disagree with their evidence (AI judge, reported apart) | 4/57 | 0/19 |
| Answers written by code because the model's answer still failed the checks after two repairs | 1/57 | always |
| Median time per answer | 8.6 s | under 1 s |

The baseline uses the same tools and checks but keyword rules instead of an LLM, so the gap is what the model adds.
The baseline passes the five change questions and the definition (the agent passes four of those five and the
definition). On the 14 questions that need the model to choose a breakdown, a month or a calculation, the agent passes
10 and the baseline 1 ([per-question table](evaluation/results/t3-results.md)). Every test set the agent took, each new, frozen and run once:

| Test set | Agent | Baseline | Agent model |
|---|---|---|---|
| Test 1 (cases `H-`) | 9/10 | 8/10 | Gemini |
| Test 2 (cases `T-`) | 7/8 | 5/8 | Gemini |
| Test 3 (cases `T2-`) | 11/13 | 9/13 | `gpt-5.4-mini` |
| **Final test (cases `T3-`)** | **15/20** | **7/20** | `gpt-5.4-mini` |

The project moved from Gemini to the OpenAI API on 2026-11-30, when its Google Cloud account was shut down
([`docs/experiments.md`](docs/experiments.md)). Details of every test are in the [Evaluation](#evaluation) section and
[`evaluation/README.md`](evaluation/README.md).

## What it does

- **Dashboard:** Executive Overview, Acquisition, Website Funnel, Products & Refunds, and a Data Guide, with filters
  above each analysis page.
- **Investigation agent** (right panel, collapsible): reads the page's period, filters and revenue basis, then answers
  in up to four sentences that lead with the answer, for example: "Gross revenue fell $8.88K (9.99%), mostly because
  the order rate slipped from 7.57% to 6.99%, which cost $6.73K." (June 2014 versus May 2014). "Because" here names the
  part of the revenue decomposition that moved, not a cause of customer behavior.

How a question becomes an answer (purple steps are the model, the rest is code):

```mermaid
%%{init: {"theme": "base", "fontFamily": "Arial, sans-serif", "themeVariables": {"fontFamily": "Arial, sans-serif", "fontSize": "14px", "lineColor": "#94a3b8", "edgeLabelBackground": "#ffffff"}, "flowchart": {"curve": "step", "rankSpacing": 26, "nodeSpacing": 18, "diagramPadding": 12}}}%%
flowchart LR
    Q("<b>Question</b><br/>+ page settings<br/><i>User</i>")
    R("<b>Read</b><br/>type, measure, asks<br/><i>Model</i>")
    C("<b>Route</b><br/>or stop: refuse, ask back<br/><i>Code</i>")
    T("<b>Time scope</b><br/>which months<br/><i>Code</i>")
    L("<b>ReAct loop</b><br/>thought, tool calls<br/><i>Model, code budget</i>")
    W("<b>Write answer</b><br/>evidence refs only<br/><i>Model</i>")
    K("<b>Check, fill numbers</b><br/>repair up to 2 times<br/><i>Code</i>")
    A("<b>Answer</b><br/>+ evidence, trace<br/><i>Shown in panel</i>")
    Q --> R --> C --> T --> L --> W --> K --> A

    classDef default fill:#f8fafc,stroke:#cbd5e1,color:#334155,stroke-width:1px,font-family:Arial
    classDef model fill:#f3eefa,stroke:#b9a1d3,color:#51366b,stroke-width:1px,font-family:Arial
    classDef result fill:#eef7f4,stroke:#a5c9bc,color:#285749,stroke-width:1px,font-family:Arial
    class R,L,W model
    class A result
```

- **Read:** the model states how it reads the question: its type, the measure, whether it asks about a change, the
  revenue basis, and what can and cannot be answered.
- **Route:** code checks that reading. A question the data or tools cannot answer gets one sentence naming the missing
  data or method ("This question needs ad spend, which the dashboard data does not contain, so I cannot answer this
  question."); a definition is quoted from the Data Guide; a time the agent cannot turn into whole months gets a
  clarifying question; a period outside the data says which months the data covers.
- **Time scope:** code takes the periods from the question (months, quarters, years) or else from the page, and says
  under the answer when it changed what was asked.
- **ReAct loop:** before every step the model writes a thought, then calls read-only tools: revenue summary,
  decomposition (a Shapley split of sessions × order rate × average order value, plus refunds for Net revenue),
  contributions by traffic source, UTM source, campaign, device or session type, funnel steps, product refunds, the
  monthly trend, one-period breakdowns, and `calculate` for a share, growth rate or difference computed by code from
  values already in the evidence. Code limits each run to 8 tool calls, 1 repeated call, 12 steps and 90 seconds, and
  adds any evidence the question needs that the model skipped.
- **Write and check:** the model writes the answer with evidence references in place of numbers; code fills in every
  computed number, checks that the first sentence answers what was asked and that each sentence cites its evidence, and sends a
  failing answer back up to two times before writing one itself from the verified facts.
- **On the page:** each answer shows its evidence tables and the full trace of thoughts and tool calls. A **Follow up**
  button asks the next question with the same scope. Page controls the tools cannot apply (landing page, product-detail
  page, billing path, product choices) are listed under the question as "Not applied by the agent".
- **Not supported:** A/B-test analysis, forecasts, what-if estimates and causes the data does not record.

## Design choices

- **Registered read-only tools, not model-written SQL:** the model can only call 10 registered tools. They read the
  data through the dashboard's own metric functions on a database opened read-only, so the model cannot run an
  arbitrary query or compute a measure differently from the charts.
- **Numbers from code:** in E3, all 11 probe answers with hidden errors (causal phrasing, numbers written as words) got
  past the validator, so the model writes evidence references and code fills in the values.
- **One metric layer, computed twice:** the agent's tools and the charts share `dashboard/metrics.py` (reconciled on
  the real data in E2), and a separate pandas recomputation over the raw tables (`evaluation/independent.py`) checks
  every expected value.
- **Shapley split of revenue change:** the split does not depend on the order in which sessions, order rate and
  average order value are taken, and the parts reconcile to the observed change.
- **Budgets enforced by code:** 8 tool calls, 1 repeated call, 2 steps without new evidence, 12 steps, 90 seconds, 6
  calculations and 2 repairs per run, so a run cannot loop or run up cost, and each run records why it stopped.
- **Model behind a small interface:** the agent talks to a `ModelClient` and reads each decision through a strict JSON
  schema, so the tests run the whole agent with a scripted client and no API key.

## Run it

Requires Python 3.10 or newer. The data and database are not in this repository. Fetch the pinned public data first:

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

**No API key?** Choose **Example replays (no model call)** in the same settings. Each of the four analysis pages offers three recorded runs of the agent (gpt-5.4-mini) taken from the evaluation, including one two-turn follow-up on Website Funnel. Showing an example sets the dashboard's period, comparison, revenue basis and filters to the ones it was asked with, then replays the model's recorded decisions through the unchanged tools, checks and renderer, so every number is recomputed from the local database. You cannot ask a new question in this mode. The examples are built by `.venv/bin/python -m evaluation.build_examples`.

## Test

```bash
.venv/bin/python -m pytest -q
```

613 tests in 31 files cover the metric layer, dashboard behavior, the agent's tools, validator and orchestrator, and the evaluation code; most files are named after the module they check (`tests/test_metrics.py` checks `dashboard/metrics.py`). They use a scripted model and a fake OpenAI client, so they need no API key and cost nothing. Most use a small SQLite fixture (`tests/conftest.py`); tests that need the real database, including the recomputation of every frozen case, are skipped if it is not built.

## Evaluation

Each test set is written, given expected values by two independent computations (the agent's tools with the
dashboard's metric functions, and a pandas recomputation over the raw tables; 1,828 values agree across all 92 cases),
reviewed by the author, frozen, and run once. The agent then improves on development questions only, and the next test
set is new. The loop, the files behind each step and how to reproduce every result are in
[`evaluation/README.md`](evaluation/README.md); the record of all 44 experiments is in
[`docs/experiments.md`](docs/experiments.md).

- **Grading:** code checks every value it can compute: status, scope, numbers, main driver, segments, funnel or refund
  branch, refusal class and tool calls. An AI judge (`o3`, a different model line from the agent) judges the text the
  model wrote by meaning, one rule per call, with a quoted excerpt and a reason. It agreed with 43 of 45 author-approved
  labels, first proposed by the earlier Gemini judge (E28).
- **Baseline:** the same tools, scope rules and checks, with keyword routing, a fixed set of tool calls and answers
  written by code ([`evaluation/baseline.py`](evaluation/baseline.py)).
- **Ceiling check:** with Claude (Opus 5.5) making the model's three decisions without seeing the expected answers, all
  29 original development questions passed, so on those questions the failures come from the model and the judge, not
  from a case the pipeline cannot pass (E34).
- **Final test failures:** of the six failed runs, two were agent errors: T3-04 gave the order rate's change but not
  where in the funnel it moved, and T3-06 reversed a growth formula, saying average order value fell 19.79% when it
  rose 24.67%. The other four answered correctly but added a sentence on another measure, which the judge's rule
  counts as off-topic.
- **Probes:** 8 extra questions, one per known problem, reported apart: agent 3/8, baseline 1/8. P-01, P-03 and P-05,
  probes of problems fixed during development, passed every run; the other five failed (see Limitations).
- **Cost and time:** about $1.84 for the final test at list prices, including the judge. The median answer took 8.6
  seconds against under 1 second for the baseline, from the time each run records; the agent is slower because it
  writes a thought before every step. Results are combined from two run folders because the API quota ran out partway
  ([`evaluation/results/t3-results.md`](evaluation/results/t3-results.md)).

## How it was developed

Each step was added because the one before it missed something ([`docs/experiments.md`](docs/experiments.md) has
every experiment):

1. **Checks first (E1–E9):** the validator, two independent computations of every expected value, and a baseline with
   no LLM.
2. **First comparison (E10–E15):** the first agent lost to the baseline (2/18 against 3/18) because it checked only one
   breakdown. Fixing whole failure classes, never single questions, brought it to 19/19 on development and 9/10 on
   Test 1.
3. **Answers that answer the question (E16–E28):** reading every answer showed some passed the checks without
   answering the question. The agent was rebuilt to read the question first and answer it directly (median length
   from 159 to about 50 words), and the AI judge was added and validated against author-approved labels.
4. **Coverage (E38–E43):** a sweep of every page setting found three gaps (no comparison period, one-period questions,
   page filters), and three rounds of 50 questions asked through the live dashboard found more. Fixes included the
   trend and one-period tools, follow-ups that keep their scope, and the `calculate` tool, after which questions that
   need one more calculation went from 0/11 to 8/11.
5. **Final test (E44):** 20 new common questions, worded by another model (`gpt-5.5`) that saw only a description of the
   dashboard and each question's page, settings and intent.

## Limitations

- **Data:** the dataset is fictional and has no ad spend, refund reasons, weather or technical logs, so the agent can
  say which part of revenue moved but not why customers behaved that way.
- **Test size:** the test sets are small: 15/20 has a one-sided 95% lower bound of about 54%, and 11/13 about 59%.
  What each question asks was chosen with the coding assistant; only the final test's wording came from another model.
- **Model reliability:** the checks verify numbers, scope and main drivers, not every formula or sentence the model
  writes: a reversed growth formula got past the agent's own checks (T3-06; the evaluation failed that run), an answer
  can cite the right evidence and still describe it loosely, and five of the eight probes still fail. The AI judge
  agreed with 43 of 45 author-approved labels and still makes occasional errors.
- **Coverage:** the agent works in whole months. Page controls its tools cannot apply are found by keyword, so a
  question that names one in other words can be answered from the unfiltered data, and follow-ups keep their scope
  only through the Follow up button. Page settings and wordings outside the tests can still give wrong or awkward
  answers.

## Layout

- `app.py`: Streamlit entry point
- `dashboard/`: pages, metrics, charts, filters and the agent panel; the Data Guide page (`dashboard/guide.py`) shows
  every table, field, join and metric definition
- `investigation/`: the agent (orchestrator, tools, `calculate`, evidence, validator, fact rendering, model providers)
- `evaluation/`: cases, the two computations, baseline, grader, AI judge, runner and results ([`README`](evaluation/README.md))
- `scripts/build_database.py`: builds the SQLite database from the CSVs
- `tests/`: unit tests
- `docs/experiments.md`: experiment record

## Resources

- Data: [Maven Analytics toy store database](https://mavenanalytics.io/data-playground/toy-store-e-commerce-database), via the public copy above (pinned commit).
- Libraries: Streamlit, streamlit-shadcn-ui, pandas, Plotly, openai, pytest.
- Models: OpenAI `gpt-5.4-mini` (agent) and `o3` (evaluation judge) through the Responses API; Google
  `gemini-3-flash-preview` and `gemini-3.8-flash` were used until 2026-11-30.

## AI assistance

- **Coding assistant:** Claude (Opus 5.5) helped write the code, tests and documentation, drafted the earlier test
  questions, reviewed answers in one fix loop (E41), and made the model's decisions in the ceiling check (E34).
- **Other models in the evaluation:** `gpt-5.5` worded the final test's questions; an AI agent (GPT) asked the
  live-dashboard questions in E39, E40 and E42.
- **Slides:** OpenAI Codex made the slides for the proposal and the midpoint video; Claude made the final video's
  slides and helped edit its script.
- **The author:** led the project and set its direction, reviewed and approved every test set and the 45 judge labels,
  read the agent's answers after each round, and decided each change.
