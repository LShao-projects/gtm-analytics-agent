# Evaluation results

Each folder is one evaluation run, named `<date>-<time>-<system>-<split>`. The numbers in the project README come from
the folders below.

| Folder | What ran | Result | Project README |
|---|---|---|---|
| `20261130-151737-agent-final_test` | The agent (`gpt-5.4-mini`) on the 13 frozen final-test items, 3 runs each, run once on 2026-11-30 | 11/13 items passed on every run; 37/39 runs | Final test table, Agent column |
| `20261130-152814-baseline-final_test` | The fixed-query baseline (no LLM) on the same 13 items | 9/13 items | Final test table, baseline column |
| `20261130-145325-agent-all` | The agent on the 37 development items, 1 run each; the last development round before the final test | 35/37 items | Development check |
| `20261130-202736-agent-gaps` | The agent on the 14 development items written after the final test (G-01a to G-12: no comparison period, one-period questions, the Acquisition page's filters), 1 run each; the third of three rounds | 12/14 items | Changes after the final test |
| `20261201-e41-walkthrough` | The agent on the 50 questions of the second dashboard walkthrough (E40), three rounds of one run each while fixing it, graded by parallel review agents; plus 12 unseen questions written for the failure classes fixed | Round 3: 46 PASS, 4 PARTIAL, 0 FAIL (E40: 35/4/11); unseen: 8 of the first 10 PASS, 2 of 2 after their fixes | Changes after the final test |
| `20261130-oracle-ceiling` | The model's three jobs (reading the question, choosing tools, writing the answer) done by hand for the 29 original development items, with everything else unchanged, then graded with the same judge | 29/29 items | Ceiling check |

## Files in a run folder

| File | Contents |
|---|---|
| `summary.md` | The command, model, token counts and the metric table |
| `answers.md` | Each question with its dashboard settings, the complete answer as the dashboard shows it, and its grade |
| `runs.jsonl` | One JSON line per run: the trace (each thought, tool call and check), the evidence, the answer and every grading check, so a run can be regraded with `evaluation/regrade.py` |

The ceiling folder holds the hand-written decisions (`oracle_answers.json`), the script that replays them
(`oracle.py`), the graded runs (`oracle_pass1.json`, `oracle_pass2.json`, `oracle_pass2_o3.json`) and their answer
table (`answers_oracle_pass2_o3.md`).

New runs of `evaluation/run_eval.py` are written here as new folders.
