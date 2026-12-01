# agent on gaps

- Started: 2026-11-30 20:27:36
- Command: `python -m evaluation.run_eval --system agent --split gaps --runs 1`
- Model: openai:gpt-5.4-mini-2026-03-17; commit cac51e3 plus uncommitted changes, if any
- Cases: 14; runs per case: 1; tool-call cap graded: 8
- Model calls: 52; input tokens 156620; output tokens 8150; thinking tokens 2920; cached input tokens 99968; responses with extra steps after the first (only the first was used) 4
- AI judge: openai:o3, agreed with 43 of 45 human-labeled rows (docs/experiments.md E28); new calls 50 (other verdicts from the cache); input tokens 25293; output tokens 5563; thinking tokens 8768

| Metric | Value |
|---|---|
| Cases passed on every run (pass^k) | 12/14 |
| Runs passed | 12/14 |
| Routing correct (runs) | 14/14 |
| Number or scope errors (runs with a scope) | 0/14 |
| Driver correct (investigation runs) | 7/7 |
| Unsupported interpretations (AI judge; answers and unknown claims) | 0/28 |
| Answers that disagree with their evidence (AI judge) | 1/14 |
| Uncited numbers in hypothesis or unknown claims (code) | 0 |
| Unjudgeable checks (AI judge) | 0 |
| Answers written by code (the model gave none, or its answer failed the checks twice) | 3/14 |
| Mean completeness | 0.973 |
| Mean tool calls | 2.64 |
| Mean model decisions | 5.36 |
| Mean seconds per graded turn | 10.68 |

| Case | Type | Passed runs | Failed checks |
|---|---|---|---|
| G-01a | trend | 1/1 | none |
| G-01b | trend | 1/1 | none |
| G-01c | trend | 1/1 | none |
| G-02 | trend | 1/1 | none |
| G-03 | investigation | 1/1 | none |
| G-04 | trend | 1/1 | none |
| G-05 | breakdown | 1/1 | none |
| G-06 | breakdown | 1/1 | none |
| G-07 | breakdown | 0/1 | answers_question |
| G-08 | breakdown | 1/1 | none |
| G-09 | breakdown | 0/1 | answers_question, rows |
| G-10 | investigation | 1/1 | none |
| G-11 | investigation | 1/1 | none |
| G-12 | investigation | 1/1 | none |
