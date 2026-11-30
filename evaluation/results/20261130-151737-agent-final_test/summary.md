# agent on final_test

- Started: 2026-11-30 15:17:37
- Command: `python -m evaluation.run_eval --system agent --split final_test --final --runs 3`
- Model: openai:gpt-5.4-mini-2026-03-17; commit 73135f3 plus uncommitted changes, if any
- Cases: 13; runs per case: 3; tool-call cap graded: 8
- Model calls: 124; input tokens 275550; output tokens 23436; thinking tokens 8238; cached input tokens 185344; responses with extra steps after the first (only the first was used) 15
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 97 (other verdicts from the cache); input tokens 55597; output tokens 11213; thinking tokens 19072

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 11/13 |
| Runs passed | 37/39 |
| Routing correct (runs) | 39/39 |
| Number or scope errors (runs with a scope) | 0/24 |
| Driver correct (investigation runs) | 21/21 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 2/48 |
| Answers that disagree with their evidence (AI judge) | 0/24 |
| Uncited numbers in hypothesis or unknown claims (code) | 0 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 7/24 |
| Mean completeness | 0.993 |
| Mean tool calls | 3.54 |
| Mean model decisions | 5.85 |
| Mean seconds per graded turn | 7.91 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| T2-01 | investigation | 2/3 | answers_question |
| T2-02 | investigation | 3/3 | none |
| T2-03 | investigation | 3/3 | none |
| T2-04 | measure_question | 2/3 | answers_question |
| T2-05 | mixed_question | 3/3 | none |
| T2-06 | refusal | 3/3 | none |
| T2-07 | refusal | 3/3 | none |
| T2-08 | follow_up | 3/3 | none |
| T2-09 | investigation | 3/3 | none |
| T2-10 | investigation | 3/3 | none |
| T2-11 | data_boundary | 3/3 | none |
| T2-12 | definition | 3/3 | none |
| T2-13 | clarification | 3/3 | none |
