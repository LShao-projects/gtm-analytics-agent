# baseline on final_test

- Started: 2026-11-30 15:28:14
- Command: `python -m evaluation.run_eval --system baseline --split final_test --final`
- Model: fixed-query-baseline; commit 73135f3 plus uncommitted changes, if any
- Cases: 13; runs per case: 1; tool-call cap graded: no
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 36 (other verdicts from the cache); input tokens 20068; output tokens 4003; thinking tokens 6528

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 9/13 |
| Runs passed | 9/13 |
| Routing correct (runs) | 13/13 |
| Number or scope errors (runs with a scope) | 3/8 |
| Driver correct (investigation runs) | 4/7 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 0/16 |
| Answers that disagree with their evidence (AI judge) | 0/8 |
| Uncited numbers in hypothesis or unknown claims (code) | 0 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 8/8 |
| Mean completeness | 0.838 |
| Mean tool calls | 3.38 |
| Mean model decisions | 5.31 |
| Mean seconds per graded turn | 0.25 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| T2-01 | investigation | 0/1 | answers_question, primary, revenue_change, scope, segments |
| T2-02 | investigation | 1/1 | none |
| T2-03 | investigation | 1/1 | none |
| T2-04 | measure_question | 1/1 | none |
| T2-05 | mixed_question | 0/1 | answers_question, primary, revenue_change, scope, segments, states_scope, unknown_names_cause |
| T2-06 | refusal | 0/1 | missing_item |
| T2-07 | refusal | 1/1 | none |
| T2-08 | follow_up | 0/1 | answers_question, primary, revenue_change, scope |
| T2-09 | investigation | 1/1 | none |
| T2-10 | investigation | 1/1 | none |
| T2-11 | data_boundary | 1/1 | none |
| T2-12 | definition | 1/1 | none |
| T2-13 | clarification | 1/1 | none |
