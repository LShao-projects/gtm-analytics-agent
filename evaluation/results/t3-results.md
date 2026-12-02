# T3 results

**Main set:** 15/20 cases passed on every run; 54/60 runs; baseline 7/20 cases (one run each).

| Case | Type | Agent runs passed | Agent failed checks | Baseline | Run folder |
|---|---|---|---|---|---|
| T3-01 | investigation | 3/3 | none | PASS | `20261201-135849-agent-test3` |
| T3-02 | investigation | 3/3 | none | PASS | `20261201-135849-agent-test3` |
| T3-03 | investigation | 3/3 | none | PASS | `20261201-142701-agent-test3` |
| T3-04 | measure_question | 1/3 | answers_question | PASS | `20261201-142701-agent-test3` |
| T3-05 | figure | 2/3 | answers_question | FAIL (answers_question, figures, scope) | `20261201-142701-agent-test3` |
| T3-06 | figure | 2/3 | answers_question, figures | FAIL (answers_question, figures) | `20261201-142701-agent-test3` |
| T3-07 | trend | 3/3 | none | FAIL (answers_question, month, primary, trend) | `20261201-142701-agent-test3` |
| T3-08 | breakdown | 3/3 | none | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-09 | breakdown | 3/3 | none | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-10 | breakdown | 3/3 | none | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-11 | figure | 3/3 | none | FAIL (answers_question, figures) | `20261201-142701-agent-test3` |
| T3-12 | investigation | 3/3 | none | PASS | `20261201-142701-agent-test3` |
| T3-13 | breakdown | 3/3 | none | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-14 | figure | 3/3 | none | PASS | `20261201-142701-agent-test3` |
| T3-15 | breakdown | 2/3 | answers_question | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-16 | figure | 2/3 | answers_question | FAIL (answers_question, figures, scope) | `20261201-142701-agent-test3` |
| T3-17 | breakdown | 3/3 | none | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-18 | breakdown | 3/3 | none | FAIL (answers_question, rows, tool) | `20261201-142701-agent-test3` |
| T3-19 | figure | 3/3 | none | FAIL (answers_question, figures) | `20261201-142701-agent-test3` |
| T3-20 | definition | 3/3 | none | PASS | `20261201-142701-agent-test3` |

**Probes:** 3/8 cases passed on every run; 10/24 runs; baseline 1/8 cases (one run each).

| Case | Type | Agent runs passed | Agent failed checks | Baseline | Run folder |
|---|---|---|---|---|---|
| P-01 | figure | 3/3 | none | PASS | `20261201-135849-agent-test3` |
| P-02 | definition | 0/3 | entries | FAIL (entries, routing) | `20261201-135849-agent-test3` |
| P-03 | figure | 3/3 | none | FAIL (answers_question, starts_with) | `20261201-135849-agent-test3` |
| P-04 | definition | 0/3 | entries, routing | FAIL (entries, routing) | `20261201-135849-agent-test3` |
| P-05 | figure | 3/3 | none | FAIL (answers_question, figures, starts_with) | `20261201-135849-agent-test3` |
| P-06 | figure | 0/3 | figures, routing, scope, stop_reason | FAIL (answers_question, figures) | `20261201-135849-agent-test3` |
| P-07 | figure | 1/3 | answers_question | FAIL (answers_question, figures, scope) | `20261201-135849-agent-test3` |
| P-08 | figure | 0/3 | figures | FAIL (answers_question, figures) | `20261201-135849-agent-test3` |

