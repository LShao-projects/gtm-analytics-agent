# baseline on test3

- Started: 2026-12-01 14:43:40
- Command: `python -m evaluation.run_eval --system baseline --split test3 --final`
- Model: fixed-query-baseline; commit cc8ba81 plus uncommitted changes, if any
- Cases: 28; runs per case: 1; tool-call cap graded: no
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 100 (other verdicts from the cache); input tokens 53421; output tokens 10055; thinking tokens 18240

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 8/28 |
| Runs passed | 8/28 |
| Routing correct (runs) | 26/28 |
| Number or scope errors (runs with a scope) | 3/25 |
| Driver correct (investigation runs) | 4/5 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 0/50 |
| Answers that disagree with their evidence (AI judge) | 0/25 |
| Uncited numbers in hypothesis or unknown claims (code) | 0 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 25/25 |
| Mean completeness | 0.665 |
| Mean tool calls | 3.18 |
| Mean model decisions | 5.71 |
| Mean seconds per graded turn | 0.25 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| P-01 | figure | 1/1 | none |
| P-02 | definition | 0/1 | entries, routing |
| P-03 | figure | 0/1 | answers_question, starts_with |
| P-04 | definition | 0/1 | entries, routing |
| P-05 | figure | 0/1 | answers_question, figures, starts_with |
| P-06 | figure | 0/1 | answers_question, figures |
| P-07 | figure | 0/1 | answers_question, figures, scope |
| P-08 | figure | 0/1 | answers_question, figures |
| T3-01 | investigation | 1/1 | none |
| T3-02 | investigation | 1/1 | none |
| T3-03 | investigation | 1/1 | none |
| T3-04 | measure_question | 1/1 | none |
| T3-05 | figure | 0/1 | answers_question, figures, scope |
| T3-06 | figure | 0/1 | answers_question, figures |
| T3-07 | trend | 0/1 | answers_question, month, primary, trend |
| T3-08 | breakdown | 0/1 | answers_question, rows, tool |
| T3-09 | breakdown | 0/1 | answers_question, rows, tool |
| T3-10 | breakdown | 0/1 | answers_question, rows, tool |
| T3-11 | figure | 0/1 | answers_question, figures |
| T3-12 | investigation | 1/1 | none |
| T3-13 | breakdown | 0/1 | answers_question, rows, tool |
| T3-14 | figure | 1/1 | none |
| T3-15 | breakdown | 0/1 | answers_question, rows, tool |
| T3-16 | figure | 0/1 | answers_question, figures, scope |
| T3-17 | breakdown | 0/1 | answers_question, rows, tool |
| T3-18 | breakdown | 0/1 | answers_question, rows, tool |
| T3-19 | figure | 0/1 | answers_question, figures |
| T3-20 | definition | 1/1 | none |
