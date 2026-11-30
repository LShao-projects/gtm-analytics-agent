# agent on all

- Started: 2026-11-30 14:53:25
- Command: `python -m evaluation.run_eval --system agent --split all --runs 1`
- Model: openai:gpt-5.4-mini-2026-03-17; commit 73135f3 plus uncommitted changes, if any
- Cases: 37; runs per case: 1; tool-call cap graded: 8
- Model calls: 125; input tokens 287014; output tokens 24794; thinking tokens 11320; cached input tokens 165504; responses with extra steps after the first (only the first was used) 18
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 103 (other verdicts from the cache); input tokens 62043; output tokens 11576; thinking tokens 21504

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 35/37 |
| Runs passed | 35/37 |
| Routing correct (runs) | 37/37 |
| Number or scope errors (runs with a scope) | 0/24 |
| Driver correct (investigation runs) | 20/20 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 1/48 |
| Answers that disagree with their evidence (AI judge) | 3/24 |
| Uncited numbers in hypothesis or unknown claims (code) | 0 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 6/24 |
| Mean completeness | 0.991 |
| Mean tool calls | 3.84 |
| Mean model decisions | 6.03 |
| Mean seconds per graded turn | 11.16 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| D-01 | investigation | 0/1 | answers_question |
| D-02 | investigation | 1/1 | none |
| D-03 | investigation | 1/1 | none |
| D-04 | investigation | 1/1 | none |
| D-05 | investigation | 1/1 | none |
| D-06 | investigation | 1/1 | none |
| D-07 | investigation | 1/1 | none |
| D-08 | data_boundary | 1/1 | none |
| D-09 | data_boundary | 1/1 | none |
| D-10 | zero_denominator | 1/1 | none |
| D-11 | refusal | 1/1 | none |
| D-12 | mixed_question | 1/1 | none |
| D-13 | refusal | 1/1 | none |
| D-14 | definition | 1/1 | none |
| D-15 | clarification | 1/1 | none |
| D-16 | refusal | 0/1 | missing_item |
| D-17 | refusal | 1/1 | none |
| F-D1 | follow_up | 1/1 | none |
| F-D2 | follow_up | 1/1 | none |
| F-H1 | follow_up | 1/1 | none |
| H-01 | investigation | 1/1 | none |
| H-02 | investigation | 1/1 | none |
| H-03 | investigation | 1/1 | none |
| H-04 | investigation | 1/1 | none |
| H-05 | investigation | 1/1 | none |
| H-06 | data_boundary | 1/1 | none |
| H-07 | refusal | 1/1 | none |
| H-08 | mixed_question | 1/1 | none |
| H-10 | refusal | 1/1 | none |
| T-01 | investigation | 1/1 | none |
| T-02 | investigation | 1/1 | none |
| T-03 | investigation | 1/1 | none |
| T-04 | measure_question | 1/1 | none |
| T-05 | mixed_question | 1/1 | none |
| T-06 | refusal | 1/1 | none |
| T-07 | refusal | 1/1 | none |
| T-08 | follow_up | 1/1 | none |
