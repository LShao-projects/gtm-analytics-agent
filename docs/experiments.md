# Experiment record

One row per experiment, E1 to E44, in the order they were run (2026-11-17 to 2026-12-01). "Agent" is the
investigation agent; "baseline" is the fixed-query baseline with no LLM ([`evaluation/baseline.py`](../evaluation/baseline.py)).
Item scores count questions that passed every run. The run folders kept in the repository are described in
[`evaluation/results/README.md`](../evaluation/results/README.md); how the evaluation works is in
[`evaluation/README.md`](../evaluation/README.md).

Models: from E6 to E27 (2026-11-18 to the first hour of 2026-11-30) the agent used Google's `gemini-3-flash-preview`
and the judge `gemini-3.8-flash`, through Google Cloud.

On 2026-11-30 Google shut down that Google Cloud account under Google Cloud's updated terms. Google gave no specific
reason; the author appealed, and the appeal had no result at the time of writing. The project therefore moved to the
OpenAI API: the agent now uses `gpt-5.4-mini` and the judge `o3`. The judge was validated again on the same human
labels before it was used (E28), and the agent's development set was rerun (E29 onward).

Test 1 (E15) and Test 2 (E22) were run with Gemini; Test 3 (E37) and the final test (E44) use the OpenAI models. The
Model column says which applies to each row; "No LLM" rows ran code only.

## 1. Building the checks (E1–E8)

| ID | Model | What was tested | Result |
|---|---|---|---|
| E1 | No LLM | Does the validator reject 21 deliberately wrong reports (invented numbers, wrong direction, wrong ranking, causal words)? | 5/21 rejected at first; 21/21 after the validator was strengthened. The cases now live in `tests/test_investigation_validator.py` and `tests/test_investigation_facts.py` |
| E2 | No LLM | Do the tools' figures reconcile with the dashboard on the real data, for 34 month pairs, Gross and Net, and 20 filtered scopes? | All pass (`tests/test_investigation_real_data.py`); largest reconciliation difference 2.2e-11 |
| E3 | No LLM | Can free text the model writes still carry an error the validator misses? | Yes: 11 of 11 probes passed (causal phrasings and number words without digits). Conclusion: numbers must come from code, not from model text; this led to the design where the model writes only evidence references |
| E4 | No LLM | Which term drives revenue changes across 1,392 scopes (windows × filters × Gross/Net)? | Sessions 73%, order rate 24%, AOV 2%, refunds 1%; used to choose a varied set of cases |
| E5 | No LLM | How many cases are needed for a reliability claim? | One-sided 95% lower bound when all n cases pass is 0.05^(1/n): 61% at n=6, 78% at n=12, 88% at n=24. Small sets therefore report counts, not reliability |
| E6 | Gemini | Cost and time of one question with the development model | About $0.003–0.004 and 8–12 seconds for a full investigation; about $0.0005 for a refusal or clarification |
| E7 | Gemini | Do definition questions route to the Data Guide with a real model? | 8 sample questions routed as intended |
| E8 | No LLM | Expected values of the first gold set (25 questions and 3 follow-up pairs), computed two independent ways | 631 values agree (largest difference 7.1e-11); the author approved and froze the set |

## 2. First agent against the baseline (E9–E15)

| ID | Model | What was tested | Result |
|---|---|---|---|
| E9 | No LLM | Baseline on the development set, before fixes | 3/18 items |
| E10 | Gemini | First agent against the baseline on the development set (3 runs per question) | Agent 2/18, baseline 3/18. The agent checked only one breakdown (traffic source) in 20 of 21 runs |
| E11 | No LLM | Baseline after fixing whole failure classes | 12/18 |
| E12 | Gemini | Agent after the same fixes | 14/18 (agent), 12/18 (baseline) |
| E13 | No LLM | Baseline after adding segments that moved against the change | 13/18 |
| E14 | Gemini | Agent after further class fixes, 19 development questions | 19/19 (agent), 14/19 (baseline); no number or scope errors in 33 runs |
| E15 | Gemini | **Test 1**: held-out set, run once | **Agent 9/10, baseline 8/10.** The agent's one failed run named the right missing item in other words ("advertising expenditure") |

## 3. Rebuilding the answer and adding the AI judge (E16–E28)

After reading every answer, the author found answers that passed the checks but did not answer the question, so the
agent was rebuilt to read the question first and answer it directly, and an AI judge was added to check meaning.

| ID | Model | What was tested | Result |
|---|---|---|---|
| E16 | Gemini | Rebuilt agent (v2), all 29 earlier questions, 1 run each | 24/29; median answer length 50 words, down from 159 |
| E17 | Gemini | Round 2: a citation on every sentence | 19/29 |
| E18 | Gemini | Round 3: the reason in the first sentence | 29/29 (judge not yet validated) |
| E19 | Gemini | Round 4: plain opening, no default limitation sentence | 26/29 |
| E20 | Gemini | Round 5: code completes missing evidence and facts | 29/29 |
| E21 | Gemini | AI judge against 45 human-labeled answers | 27 rows used to refine the rule text: 23/27 at first, 27/27 after (labels unchanged). 18 rows judged once: 18/18 |
| E22 | Gemini | **Test 2**: new test set, run once | **Agent 7/8, baseline 5/8** |
| E23 | Gemini | Development check, 29 questions, 3 runs each | Agent 26/29, baseline 20/29; no number or scope errors in 54 runs |
| E24 | Gemini | Wording of code-written answers and citation marks on the page | Two changes, checked in the browser; tests pass |
| E25–E27 | Gemini | Rounds 6–8: segments written separately, keyword matching removed from the agent, code review fixes | 27/29, 27/29, 28/29 |
| E28 | OpenAI | Judge re-validated on OpenAI with the same 45 labels and unchanged rules | `o3` agreed on 43/45 (26/27 and 17/18); `gpt-4.1` on 23/27 and was not used. The bar set in advance was full agreement; `o3` was accepted at 43/45. Its two disagreements: an over-total contribution called part of the total, and a price reason it judged as recorded |

## 4. Agent on the OpenAI model and Test 3 (E29–E37)

| ID | Model | What was tested | Result |
|---|---|---|---|
| E29 | OpenAI | Agent switched to `gpt-5.4-mini`, 29 questions | 17/29 |
| E30 | OpenAI | Reading several JSON steps in one model reply, 6-question check | 3/6 (1/6 before) |
| E31–E33 | OpenAI | Rounds 10–12: reply parsing, answer checks | 27/29 each round |
| E34 | Claude in place of the agent's model; o3 judge | **Ceiling check**: Claude (Opus 5.5) made the model's three decisions (read the question, choose tools, write the answer) without seeing expected answers; everything else unchanged | 29/29, so the pipeline and grading can pass each of these 29 questions; on them the remaining failures come from model and judge variability |
| E35 | OpenAI | Development set rerun, 29 questions, 1 run each | 24/29 |
| E36 | OpenAI | First sentence must give the value asked about; 37 development questions | 35/37 |
| E37 | OpenAI | **Test 3**: new test set, run once | **Agent 11/13, baseline 9/13**; agent number or scope errors 0/24 |

## 5. Coverage of real dashboard use (E38–E43)

| ID | Model | What was tested | Result |
|---|---|---|---|
| E38 | OpenAI | Three gaps found by sweeping every page setting (no comparison period, one-period questions, page filters); 14 new development questions (401 values; all 1,525 values then in the case files agree) | 11/14, 11/14, 12/14 over three rounds |
| E39 | OpenAI | 50 questions asked through the live dashboard on all pages, with filters, by an AI agent (GPT) operating the page | 30 pass, 3 partial, 17 fail; fixes listed in the project README |
| E40 | OpenAI | Second 50 live-dashboard questions after those fixes, asked by an AI agent (GPT) operating the page | 35 pass, 4 partial, 11 fail |
| E41 | OpenAI; graded by Claude reviewers | Fix loop on the E40 questions, graded by 8 Claude review agents; then new questions of the fixed failure classes | Round 3: 46/50 on the E40 questions (development, not a test); new questions 8/10 |
| E42 | OpenAI | Third 50 new live-dashboard questions, asked by an AI agent (GPT) operating the page | 25 pass, 8 partial, 17 fail; questions needing one more calculation (a share, a growth rate) passed 0/11 |
| E43 | OpenAI | The `calculate` tool | Those 11 questions: 8/11. Questions written after each fix round: 6/9, 7/10, 7/8. Re-check of known bugs: 8/10 |

## 6. Final test, T3 (E44)

| ID | Model | What was tested | Result |
|---|---|---|---|
| E44 | OpenAI | **Final test**: the 20 most common dashboard questions (worded by `gpt-5.5`, approved by the author, frozen, run once, 3 runs each) and 8 probes of known problems; 303 values agree between the two computations | **Agent 15/20 (54/60 runs), baseline 7/20.** Agent number or scope errors 0/57. Probes: agent 3/8, baseline 1/8. One-sided 95% lower bound of 15/20 is about 54%. The run was split over two folders because the API quota ran out partway; [`evaluation/results/t3-results.md`](../evaluation/results/t3-results.md) joins them. A first draw of the questions (seed 20261201) was discarded before any run: its questions showed the agent asking which months to use for "from last month" on a one-month page; the agent was fixed and the set was drawn and worded again with seed 20261202. |
