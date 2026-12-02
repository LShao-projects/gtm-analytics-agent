# agent on test3

- Started: 2026-12-01 13:58:49
- Command: `python -m evaluation.run_eval --system agent --split test3 --final --runs 3`
- Model: openai:gpt-5.4-mini-2026-03-17; commit cc8ba81 plus uncommitted changes, if any
- Cases: 28; runs per case: 3; tool-call cap graded: 8
- Model calls: 96; input tokens 416005; output tokens 17063; thinking tokens 11999; cached input tokens 323584; responses with extra steps after the first (only the first was used) 10
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 84 (other verdicts from the cache); input tokens 47057; output tokens 9110; thinking tokens 15552

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 5/28 |
| Runs passed | 16/84 |
| Routing correct (runs) | 24/84 |
| Number or scope errors (runs with a scope) | 54/75 |
| Driver correct (investigation runs) | 6/15 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 0/42 |
| Answers that disagree with their evidence (AI judge) | 2/21 |
| Uncited numbers in hypothesis or unknown claims (code) | 1 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 0/21 |
| Mean completeness | 0.455 |
| Mean tool calls | 0.99 |
| Mean model decisions | 1.76 |
| Mean seconds per graded turn | 4.88 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| P-01 | figure | 3/3 | none |
| P-02 | definition | 0/3 | entries |
| P-03 | figure | 3/3 | none |
| P-04 | definition | 0/3 | entries, routing |
| P-05 | figure | 3/3 | none |
| P-06 | figure | 0/3 | figures, routing, scope, stop_reason |
| P-07 | figure | 1/3 | answers_question |
| P-08 | figure | 0/3 | figures |
| T3-01 | investigation | 3/3 | none |
| T3-02 | investigation | 3/3 | none |
| T3-03 | investigation | 0/3 | primary, revenue_change, routing, scope, stop_reason, unknown |
| T3-04 | measure_question | 0/3 | routing, scope, tool |
| T3-05 | figure | 0/3 | figures, routing, scope, stop_reason |
| T3-06 | figure | 0/3 | figures, routing, scope, stop_reason |
| T3-07 | trend | 0/3 | month, primary, routing, scope, stop_reason, trend |
| T3-08 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-09 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-10 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-11 | figure | 0/3 | figures, routing, scope, stop_reason |
| T3-12 | investigation | 0/3 | primary, revenue_change, routing, scope, stop_reason, unknown |
| T3-13 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-14 | figure | 0/3 | figures, routing, scope, stop_reason |
| T3-15 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-16 | figure | 0/3 | figures, routing, scope, stop_reason |
| T3-17 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-18 | breakdown | 0/3 | routing, rows, scope, stop_reason, tool |
| T3-19 | figure | 0/3 | figures, routing, scope, stop_reason |
| T3-20 | definition | 0/3 | entries, routing |
