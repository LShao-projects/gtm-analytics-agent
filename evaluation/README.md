# How the agent is evaluated

The agent is graded against frozen question cases and compared with a baseline that uses no LLM. Code checks every
value that can be computed; an AI judge from a different model line checks only the text the model wrote.

Each pass through the evaluation loop uses a new test set, frozen before the agent sees it. The numbered steps
match the sections under "Start here" below.

```mermaid
%%{init: {"theme": "base", "fontFamily": "Arial, sans-serif", "themeVariables": {"fontFamily": "Arial, sans-serif", "fontSize": "14px", "lineColor": "#94a3b8", "clusterBkg": "#ffffff", "clusterBorder": "#e2e8f0"}, "flowchart": {"curve": "step", "rankSpacing": 36, "nodeSpacing": 44, "diagramPadding": 12}}}%%
flowchart LR
    W("<b>1. Write questions</b><br/>a new test set<br/><i>AI drafts</i>")
    C("<b>2. Compute answers</b><br/>twice, must agree<br/><i>Code</i>")
    R("<b>3. Review and freeze</b><br/>used only once<br/><i>Author approves</i>")
    X("<b>4. Run agent, baseline</b><br/>agent 3 runs, baseline 1<br/><i>AI + Code</i>")
    G("<b>5. Grade</b><br/>Code: numbers<br/>AI judge: meaning")
    S("<b>6. Score</b><br/>agent vs baseline<br/><i>Code</i>")
    FIX("<b>AI fixes the agent,</b><br/><b>drafts NEW questions</b>")
    READ("<b>Author reads</b><br/><b>the failures</b>")
    W --> C --> R --> X --> G --> S
    W <-.- FIX <-.- READ <-.- S
    linkStyle 5,6,7 stroke:#9b8cc4,stroke-width:1.5px

    classDef default fill:#f8fafc,stroke:#cbd5e1,color:#334155,stroke-width:1px,font-family:Arial
    classDef ai fill:#f3eefa,stroke:#b9a1d3,color:#51366b,stroke-width:1px,font-family:Arial
    classDef author fill:#fbf0ea,stroke:#e0b39d,color:#7a3a1d,stroke-width:1px,font-family:Arial
    classDef result fill:#eef7f4,stroke:#a5c9bc,color:#285749,stroke-width:1px,font-family:Arial
    class W,FIX ai
    class R,READ author
    class S result
```

Colors show who did each step: purple an AI (an LLM), coral the author, gray code with no LLM; green is the score.
The AIs: the agent is `gpt-5.4-mini`, the judge `o3`; Claude drafted questions and fixes, and `gpt-5.5` worded the
final set. The author approved every question set except the 14 gaps cases, and the 45 labels the judge was checked
against.

Questions passed (all 3 runs) in each pass, by the agent and by the no-LLM baseline on the same questions:

| Pass | Agent | Baseline |
|---|---|---|
| Test 1 | 9/10 | 8/10 |
| Test 2 | 7/8 | 5/8 |
| Test 3 | 11/13 | 9/13 |
| **Final test (T3)** | **15/20** | **7/20** |

The map below names the file behind each step.

```
write questions ──► compute answers twice ──► review, freeze ──► run agent / baseline ──► grade ──► score
 t3.py               build_cases.py            cases/*.json        run_eval.py             grader.py   results/<run>/
 write_t3_questions  independent.py            gold-set.md         baseline.py             judge.py    t3_results.py
                                               t3_review.py                                regrade.py
```

## Start here: every file by step

All files sit in one folder; this map says which step of the loop above each one belongs to. Files marked
"T3 only" were written for the last test set; the rest serve every test set.

### 1. Write questions

| File | What it does |
|---|---|
| [`t3.py`](t3.py) (T3 only) | Each T3 item's page, settings and intent; draws its time window with a fixed seed from windows no earlier case uses |
| [`t3_slots.json`](t3_slots.json) (T3 only) | The drawn settings of every T3 item, written by `t3.py` |
| [`write_t3_questions.py`](write_t3_questions.py) (T3 only) | Asks a different model (`gpt-5.5`) to word each main-set question from its page and intent, without seeing the agent |
| [`t3_questions.json`](t3_questions.json) (T3 only) | That model's prompt, reply and date, kept as the record of the wording |

### 2. Compute answers twice

| File | What it does |
|---|---|
| [`build_cases.py`](build_cases.py) | Defines the earlier cases, reads T3's from `t3.py`, computes every expected value with the agent's tools and the dashboard's metric functions, compares it with `independent.py`, and writes a case file only when both agree; `--freeze` records the author's approval |
| [`independent.py`](independent.py) | The second computation: plain SELECTs over the six raw tables and pandas, importing neither `dashboard.metrics` nor `investigation.tools` |

### 3. Review and freeze

| File | What it does |
|---|---|
| [`cases/`](cases/) | One JSON file per case: question, page settings, contract type, expected values and, once frozen, the approval (the 14 gaps cases are reconciled but not frozen) |
| [`gold-set.md`](gold-set.md) | Contract table (what each question type must output), splits, and the history of every freeze and move |
| [`t3_review.py`](t3_review.py) → [`t3-review.md`](t3-review.md) (T3 only) | The short table the author reviewed before T3 was frozen |

### 4. Run agent and baseline

| File | What it does |
|---|---|
| [`run_eval.py`](run_eval.py) | Runs the agent or the baseline on one split, grades every run, and writes a folder in `results/` |
| [`baseline.py`](baseline.py) | The no-LLM baseline: keyword routing, a fixed set of tool calls, answers written by code |
| [`answers.py`](answers.py) | Writes a run's `answers.md`: each question beside the complete answer the dashboard would show |

### 5. Grade

| File | What it does |
|---|---|
| [`grader.py`](grader.py) | Code checks per question type: status, scope, numbers, main driver, segments, branch, figures |
| [`judge.py`](judge.py), [`judge.md`](judge.md) | The AI judge (`o3`) and its seven rules; it reads only text the model wrote |
| [`regrade.py`](regrade.py) | Re-judges stored runs without running the agent again |
| [`judge_validation.json`](judge_validation.json) | The 45 human-labeled rows the judge was checked against |
| [`judge_review.py`](judge_review.py) → [`judge-validation.md`](judge-validation.md) | The review table of those labels, each answer shown in full |

### 6. Score

| File | What it does |
|---|---|
| [`results/`](results/) | One folder per run: `summary.md`, `answers.md`, `runs.jsonl` (full traces) |
| [`t3_results.py`](t3_results.py) → [`results/t3-results.md`](results/t3-results.md) (T3 only) | Joins T3's two run folders (the quota ran out partway) into one result table |

### Other

| File | What it does |
|---|---|
| [`build_examples.py`](build_examples.py) | Writes the dashboard's example replays (`dashboard/examples.json`) from passed runs |

Case-file prefixes: `D` and `F` development; `H` (test 1), `T` (test 2) and `T2` (test 3), each run once and then
used for development; `G` development cases for settings the others miss; `T3` the last test, `P` its probes of
known problems. The `split` field inside a frozen file keeps the name it was frozen with, except that T-01 to T-08
(frozen as `final_test`) and D-17 (frozen as held-out H-09) now say `development`.

## 1. Cases

- **93 case files** in [`cases/`](cases/): 92 cases plus `revenue_may_june_2014_gold.json`, the first case frozen on
  2026-11-18 (the same values as `D-01`). Each holds the question, the dashboard settings it is asked from (period,
  comparison, filters, revenue basis), its contract type and its expected values. The D-, F-, H-, T- and T2- cases are
  listed with their expected values in [`gold-set.md`](gold-set.md), T3 and its probes in
  [`t3-review.md`](t3-review.md), and the gaps cases (G-) only in their case files.
- **Splits:**

  | Test set | Split name in code | Items | Use |
  |---|---|---|---|
  | Development | `development`, `all` | 33 questions and 4 follow-up pairs (D-, F-, and the used H- and T- cases) | Improving the agent |
  | Test 3 | `final_test` | 12 questions and 1 follow-up pair (T2-01 to T2-13) | Run once, on 2026-11-30; development afterwards |
  | Gaps (development) | `gaps` | 14 questions (G-01a to G-12) | Written after Test 3 for settings the other cases do not cover: no comparison period, questions about one period, and the Acquisition page's filters |
  | **Final test** | `test3` | 20 common questions (T3-01 to T3-20) and 8 probes (P-01 to P-08) | Run once, on 2026-12-01; built by [`t3.py`](t3.py) (intents, settings, a seeded draw of windows no earlier case uses), worded by `gpt-5.5` ([`write_t3_questions.py`](write_t3_questions.py)), reviewed by the author ([`t3-review.md`](t3-review.md)) |

  Test 1 (H- cases) and Test 2 (T- cases) were run once each on 2026-11-29 and then used for development. The split
  names in code are older than these test names: `final_test` holds Test 3 and `test3` holds the final test.
  Through Test 3, cases that share an as-of month stayed in one split, and the months of Test 2 and Test 3 were drawn at
  random from months no earlier case used. By the final test every month was in use, so its windows were drawn from
  windows no earlier case uses, and none is a single month another case asks about alone. The author reviewed each test
  set, and it was frozen before the agent ran on it.
- **Question types (contracts):** investigation of a revenue change, a question about one measure (such as the order
  rate), a partly answerable question, missing data, a missing method, a data boundary (a period outside the data), a
  definition, a clarification, and a follow-up. Each type has its own pass condition (table in `gold-set.md`). The
  gaps cases add two: a trend question (the trend evidence is used and the asked month and what moved most in it are
  named) and a one-period breakdown (the right breakdown is used and the row asked about is named).

## 2. Expected values

Every expected number is computed twice, independently:

1. by the agent's tools with the dashboard's metric functions ([`build_cases.py`](build_cases.py)), and
2. by a separate pandas computation over the six raw tables that uses neither ([`independent.py`](independent.py)).

The two agree on all 1,828 values in the 92 case files (rechecked 2026-12-01). `build_cases.py` checks this on every
run and never rewrites a frozen file.

## 3. Grading one run ([`grader.py`](grader.py))

- **Questions that ask for a figure (final test):** the answer must show each expected figure (a share, a growth rate,
  a change) as the dashboard displays it, and the answer to a yes-or-no question must start its first or second
  sentence with the expected Yes or No.
- **Checked by code:** the status (report, refusal, definition, clarification, boundary); the periods, comparison,
  filters and revenue basis; the revenue change within $0.01; the main driver among sessions, order rate and average
  order value, and an offsetting term when one is larger; the required segments; the funnel step or product the case
  requires; the refusal class; tool calls within the budget.
- **Judged by an AI judge** ([`judge.py`](judge.py), rules in [`judge.md`](judge.md)): `o3`, a different model line
  from the agent (`gpt-5.4-mini`). It reads only text the model wrote and never decides a number. One criterion per
  call; each verdict is PASS, FAIL or UNJUDGEABLE with a quoted excerpt and a reason.
  - Count toward passing: the answer answers the question; a partly answerable question first says what it can and
    cannot answer; a refusal names the right missing item; an unknown names the cause that was asked; an answer whose
    change cannot be split says so.
  - Reported separately: answers that disagree with their evidence, and unsupported interpretations.
- **Judge validation:** the judge was compared with 45 human-labeled rows ([`judge_validation.json`](judge_validation.json))
  and agreed with 43 (26/27 rows used to fix its rules, 17/18 rows judged once).
- A run passes only when every counted check passes. An item passes when all its runs pass (pass^k).

## 4. Baseline ([`baseline.py`](baseline.py))

The same tools, scope rules and checks, but with keyword routing, a fixed sequence of tool calls and answers written
by code. It shows what the LLM adds over a fixed query.

## 5. Ceiling check

To separate the pipeline from the model, the model's three jobs (reading the question, choosing tools, writing the
answer) were done by Claude (Opus 5.5) in place of `gpt-5.4-mini`, without seeing the expected answers, for the 29 original development items while everything else ran unchanged. All 29 passed,
so the pipeline and grading can pass each of them; on those items the remaining failures come from the model's and the
judge's variability (`results/20261130-oracle-ceiling/`).

## 6. Results

| Run | Agent | Baseline |
|---|---|---|
| **Final test, main set (20 items, 3 runs each for the agent)** | **15/20 items, 54/60 runs** | **7/20 items** |
| Final test probes (8 known problems, reported apart) | 3/8 items | 1/8 items |
| Test 3 (13 items, 3 runs each for the agent) | 11/13 items, 37/39 runs | 9/13 items |
| Test 2 (8 items, Gemini) | 7/8 items | 5/8 items |
| Test 1 (10 items, Gemini) | 9/10 items | 8/10 items |
| Development before Test 3 (37 items, 1 run each) | 35/37 items | — |
| Ceiling (29 items, decisions written by Claude in place of the model) | 29/29 items | — |
| Gaps (14 development items, 1 run each, third round) | 12/14 items | — |

The run folders behind every row except Test 1 and Test 2 are described in [`results/README.md`](results/README.md); the
Gemini runs of Test 1 and Test 2 are not in the repository (their results are E15 and E22 in
[`../docs/experiments.md`](../docs/experiments.md)). The project README discusses the final test's failures.

## 7. Reproduce

```bash
.venv/bin/python -m evaluation.build_cases                      # recompute and check every case
.venv/bin/python -m evaluation.judge --validate development     # judge vs. human labels
.venv/bin/python -m evaluation.run_eval --system baseline --split all
.venv/bin/python -m evaluation.run_eval --system agent --split all --runs 1
.venv/bin/python -m evaluation.run_eval --system agent --split test3 --final --runs 3   # the final test
```

The agent and the judge need `OPENAI_API_KEY`. Test splits require `--final`, because each is meant to run once. Each run writes a new folder in `results/` with `summary.md`, `answers.md` (each question beside its complete
answer) and `runs.jsonl` (full traces, re-gradable with [`regrade.py`](regrade.py)).

## Limits

Test sets this small give counts, not reliability claims: the final test's 15/20 has a one-sided 95% lower bound of
about 54%, and Test 3's 11/13 about 59%. The final test's wording came from a different model; for the earlier sets,
the questions were written by the coding agent (Test 2 and Test 3 drew their months, and T2-09 its filter, at random;
Test 1's cases were chosen to cover different question types and main drivers). Most earlier cases
compare one month with the previous month on the unfiltered store; the gaps cases, added after Test 3, cover a
dashboard with no comparison period, one-period questions and the Acquisition page's filters, as development cases.
`tests/test_period_questions.py` checks every window, comparison, filter and question shape without a model.
