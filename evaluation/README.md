# How the agent is evaluated

The agent is graded against frozen question cases and compared with a baseline that uses no LLM. Code checks every
value that can be computed; an AI judge from a different model line checks only the text the model wrote.

```
50 frozen cases ──► run the agent (or the baseline) ──► grade each run ──► summary.md + answers.md + runs.jsonl
 (cases/*.json)      run_eval.py                         grader.py           (results/<run>/)
                                                          ├─ code: status, scope, numbers, driver, segments, branch,
                                                          │        refusal class, tool calls
                                                          └─ AI judge (o3): does the answer answer the question, etc.
```

## 1. Cases

- **50 cases**, one JSON file each in [`cases/`](cases/), each with the question, the dashboard settings it is asked
  from (period, comparison, filters, revenue basis), its contract type and its expected values. The full list with
  every expected value is in [`gold-set.md`](gold-set.md).
- **Splits:**

  | Split | Items | Use |
  |---|---|---|
  | Development | 33 questions and 4 follow-up pairs (D-, H-, F-, T- cases) | Improving the agent |
  | Final test | 12 questions and 1 follow-up pair (T2-01 to T2-13) | Run once, on 2026-11-30 |
  | Gaps (development) | 14 questions (G-01a to G-12) | Written after the final test for settings the other cases do not cover: no comparison period, questions about one period, and the Acquisition page's filters |
  | Test 3 | 20 common questions (T3-01 to T3-20) and 8 probes (P-01 to P-08) | Run once, on 2026-12-01, on the agent with every change after the final test; built by [`t3.py`](t3.py) (intents, settings, a seeded draw of windows no earlier case uses), worded by `gpt-5.5` ([`write_t3_questions.py`](write_t3_questions.py)), reviewed by the user ([`t3-review.md`](t3-review.md)) |

  Cases that share a month stay in one split. Final-test months were drawn at random from months no other case uses.
  The user reviewed the final-test cases, and they were frozen before the agent ran on them. Each time the agent
  changed substantially, a test set that had already been run moved to development and a new one replaced it.
- **Question types (contracts):** investigation of a revenue change, a question about one measure (such as the order
  rate), a partly answerable question, missing data, a missing method, a data boundary (a period outside the data), a
  definition, a clarification, and a follow-up. Each type has its own pass condition (table in `gold-set.md`). The
  gaps cases add two: a trend question (the trend evidence is used and the asked month and what moved most in it are
  named) and a one-period breakdown (the right breakdown is used and the row asked about is named).

## 2. Expected values

Every expected number is computed twice, independently:

1. by the agent's tools with the dashboard's metric functions ([`build_cases.py`](build_cases.py)), and
2. by a separate pandas computation over the six raw tables that uses neither ([`independent.py`](independent.py)).

The two agree on all 1,124 values. `build_cases.py` checks this on every run and never rewrites a frozen file.

## 3. Grading one run ([`grader.py`](grader.py))

- **Questions that ask for a figure (Test 3):** the answer must show each expected figure (a share, a growth rate, a change) as the dashboard displays it, and a yes-or-no question its first word.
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
so the pipeline and grading can pass every case; the remaining failures come from the model's and the judge's
variability (`results/20261130-oracle-ceiling/`).

## 6. Results

| Run | Agent | Baseline |
|---|---|---|
| Final test (13 items, 3 runs each for the agent) | 11/13 items, 37/39 runs | 9/13 items |
| Development (37 items, 1 run each) | 35/37 items | — |
| Ceiling (29 items, decisions written by Claude in place of the model) | 29/29 items | — |
| Gaps (14 development items, 1 run each, third round) | 12/14 items | — |
| Test 3 main set (20 items, 3 runs each for the agent) | 15/20 items, 54/60 runs | 7/20 items |
| Test 3 probes (8 known problems, reported apart) | 3/8 items | 1/8 items |

The run folders behind these numbers are described in [`results/README.md`](results/README.md); the project README
discusses every failure.

## 7. Reproduce

```bash
.venv/bin/python -m evaluation.build_cases                      # recompute and check every case
.venv/bin/python -m evaluation.judge --validate development     # judge vs. human labels
.venv/bin/python -m evaluation.run_eval --system baseline --split all
.venv/bin/python -m evaluation.run_eval --system agent --split all --runs 1
.venv/bin/python -m evaluation.run_eval --system agent --split final_test --final --runs 3
```

The agent and the judge need `OPENAI_API_KEY`. The final-test split requires `--final`, because it is meant to run
once. Each run writes a new folder in `results/` with `summary.md`, `answers.md` (each question beside its complete
answer) and `runs.jsonl` (full traces, re-gradable with [`regrade.py`](regrade.py)).

## Files

| File | Role |
|---|---|
| `cases/` | The 50 frozen cases |
| `gold-set.md` | Case list, splits, expected values and contract table |
| `build_cases.py`, `independent.py` | The two computations of expected values |
| `run_eval.py` | Runs a system on a split, grades and saves results |
| `grader.py` | Pass conditions per contract type |
| `judge.py`, `judge.md`, `judge_validation.json` | AI judge, its rules, and the human labels it was checked against |
| `baseline.py` | Fixed-query baseline |
| `regrade.py` | Re-grades stored runs with the judge |
| `answers.py`, `judge_review.py` | Review tables of answers and of judge labels |
| `build_examples.py` | Builds the dashboard's example replays from recorded runs |
| `t3.py`, `write_t3_questions.py`, `t3_review.py`, `t3_results.py` | Test 3: design and draw, wording by another model, review table, combined results |
| `results/` | Run folders |

## Limits

13 final-test items give counts, not reliability claims: 11/13 has a one-sided 95% lower bound of about 59%. The
questions were written by the coding agent (only their months and filter were drawn at random). Most frozen cases compare
one month with the previous month on the unfiltered store; the gaps cases, added after the final test, cover a
dashboard with no comparison period, one-period questions and the Acquisition page's filters, as development cases.
`tests/test_period_questions.py` checks every window, comparison, filter and question shape without a model.
