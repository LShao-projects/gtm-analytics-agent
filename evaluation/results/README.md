# Evaluation results

Each folder written by `evaluation/run_eval.py` is one evaluation run, named `<date>-<time>-<system>-<split>`; the
`20261130-oracle-ceiling`, `20261201-e41-walkthrough` and `20261201-e43-calculate` folders hold one-off experiment
scripts and their runs. The last column names the related section of the project README; the project README's other
results, including the Gemini runs of Test 1 and Test 2, have no folder here (`docs/experiments.md` records them).

| Folder | What ran | Result | Project README |
|---|---|---|---|
| `20261130-151737-agent-final_test` | The agent (`gpt-5.4-mini`) on the 13 frozen Test 3 items (split `final_test`), 3 runs each, run once on 2026-11-30 | 11/13 items passed on every run; 37/39 runs | Results, Test 3 |
| `20261130-152814-baseline-final_test` | The fixed-query baseline (no LLM) on the same 13 items | 9/13 items | Results, Test 3 |
| `20261130-145325-agent-all` | The agent on the 37 development items, 1 run each; the last development round before Test 3 | 35/37 items | Evaluation |
| `20261130-202736-agent-gaps` | The agent on the 14 development items written after Test 3 (G-01a to G-12: no comparison period, one-period questions, the Acquisition page's filters), 1 run each; the third of three rounds | 12/14 items | How it was developed |
| `20261201-e41-walkthrough` | The agent on the 50 questions of the second dashboard walkthrough (E40), three rounds of one run each while fixing it, graded by parallel review agents; plus 12 unseen questions written for the failure classes fixed | Round 3: 46 PASS, 4 PARTIAL, 0 FAIL (E40: 35/4/11); unseen: 8 of the first 10 PASS, 2 of 2 after their fixes | How it was developed |
| `20261201-e43-calculate` | The agent with the `calculate` tool on 11 E42 walkthrough questions that need a derived figure (reworded from the E42 walkthrough's grading notes), 9 new questions of that kind and 8 E41 questions as a regression check, 1 run each; graded by required figures plus reading each answer | Round 1: derived figures 14/20 (E42 questions 8/11, new 6/9), regression 7/8 as in E41. Round 2 after check fixes (`run2.jsonl`): 2 of the 6 round-1 failures pass, 7 of 10 new questions pass. Round 3 (`run3.jsonl`): 3 of the 6 round-2 failures pass, 7 of 8 new questions pass; regression 7/8 (R-P-12 called an amount a rate). Round 4 (`run4.jsonl`): re-checks of known-bug fixes, 8/10 | How it was developed |
| `20261201-135849-agent-test3` | The agent on the final test (split `test3`), 3 runs each; stopped after 10 of 28 cases when the day's OpenAI quota ran out (the other 18 cases failed with provider errors and produced no answer) | Used for the 10 finished cases | Results, final test |
| `20261201-142701-agent-test3` | The agent on the 18 final-test cases that had not run, same code and cases, 3 runs each | 13/18 items, 48/54 runs | Results, final test |
| `20261201-144340-baseline-test3` | The fixed-query baseline on all 28 final-test cases, 1 run each | Main set 7/20, probes 1/8 | Results, final test |
| `t3-results.md` | The final test combined from the two agent folders and the baseline (`evaluation/t3_results.py`) | Main set 15/20 items (54/60 runs); probes 3/8 | Results, final test |
| `20261130-oracle-ceiling` | The model's three jobs (reading the question, choosing tools, writing the answer) done by Claude (Opus 5.5) in place of `gpt-5.4-mini`, without seeing the expected answers, for the 29 original development items, with everything else unchanged, then graded with the same judge | 29/29 items | Ceiling check |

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
