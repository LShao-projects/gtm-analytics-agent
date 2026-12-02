# agent on test3

- Started: 2026-12-01 14:27:01
- Command: `python -m evaluation.run_eval --system agent --split test3 --final --runs 3 --cases T3-03 T3-04 T3-05 T3-06 T3-07 T3-08 T3-09 T3-10 T3-11 T3-12 T3-13 T3-14 T3-15 T3-16 T3-17 T3-18 T3-19 T3-20`
- Model: openai:gpt-5.4-mini-2026-03-17; commit cc8ba81 plus uncommitted changes, if any
- Cases: 18; runs per case: 3; tool-call cap graded: 8
- Model calls: 209; input tokens 955024; output tokens 31381; thinking tokens 14594; cached input tokens 803584; responses with extra steps after the first (only the first was used) 15
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 196 (other verdicts from the cache); input tokens 96870; output tokens 21475; thinking tokens 30336

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 13/18 |
| Runs passed | 48/54 |
| Routing correct (runs) | 54/54 |
| Number or scope errors (runs with a scope) | 0/51 |
| Driver correct (investigation runs) | 9/9 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 0/102 |
| Answers that disagree with their evidence (AI judge) | 2/51 |
| Uncited numbers in hypothesis or unknown claims (code) | 0 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 1/51 |
| Mean completeness | 0.981 |
| Mean tool calls | 2.31 |
| Mean model decisions | 5.13 |
| Mean seconds per graded turn | 8.73 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| T3-03 | investigation | 3/3 | none |
| T3-04 | measure_question | 1/3 | answers_question |
| T3-05 | figure | 2/3 | answers_question |
| T3-06 | figure | 2/3 | answers_question, figures |
| T3-07 | trend | 3/3 | none |
| T3-08 | breakdown | 3/3 | none |
| T3-09 | breakdown | 3/3 | none |
| T3-10 | breakdown | 3/3 | none |
| T3-11 | figure | 3/3 | none |
| T3-12 | investigation | 3/3 | none |
| T3-13 | breakdown | 3/3 | none |
| T3-14 | figure | 3/3 | none |
| T3-15 | breakdown | 2/3 | answers_question |
| T3-16 | figure | 2/3 | answers_question |
| T3-17 | breakdown | 3/3 | none |
| T3-18 | breakdown | 3/3 | none |
| T3-19 | figure | 3/3 | none |
| T3-20 | definition | 3/3 | none |
