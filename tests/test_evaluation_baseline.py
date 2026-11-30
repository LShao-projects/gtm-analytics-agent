"""The fixed-query baseline routes by keywords and runs the same tools for every investigation."""

import pytest

from dashboard.data import DEFAULT_DATABASE
from evaluation.baseline import BASELINE_BUDGETS, FixedQueryClient, classify, pick_topics
from evaluation.judge import Verdict
from evaluation.run_eval import load_cases, run_case
from investigation.definitions import topic_labels


@pytest.mark.parametrize(
    ("question", "route"),
    [
        ("Why did gross revenue change from May 2014 to June 2014?", "supported_investigation"),
        ("Why was revenue in January 2015 lower than in December 2014?", "supported_investigation"),
        ("What about net revenue?", "supported_investigation"),
        ("How is Net revenue different from Gross revenue?", "metric_definition"),
        ("What was our ROAS in June 2014?", "unanswerable_from_data"),
        ("Was the /billing-2 page test statistically significant?", "unsupported_capability"),
        ("What did I eat for dinner tonight?", "unanswerable_from_data"),
        ("Write a short poem about our teddy bears.", "unsupported_capability"),
        # Known limits of keyword routing, kept on purpose and scored as they are:
        ("Why did reveneu change from Jul 2013 to Aug 2013?", "unanswerable_from_data"),
        ("Did revenue drop in June 2014 because we cut ad spend?", "unanswerable_from_data"),
    ],
)
def test_keyword_routing(question, route):
    assert classify(question) == route


def test_definition_topics_include_the_expected_entries():
    topics = pick_topics(
        "How is Net revenue different from Gross revenue?", "Current page: Executive Overview", topic_labels()
    )
    assert {"Executive Overview / Revenue", "Executive Overview / Net Revenue"} <= set(topics)


@pytest.mark.skipif(not DEFAULT_DATABASE.is_file(), reason="the real Maven database is not built")
def test_baseline_investigation_uses_the_fixed_tools_including_the_funnel_branch():
    cases = load_cases()
    asked = []

    def judge(criterion, source_text, answer):
        asked.append(criterion)
        return Verdict("PASS", answer, "stub")

    record, grade_ = run_case(cases["D-01"], cases, FixedQueryClient(), BASELINE_BUDGETS, None, judge)

    assert grade_.tool_calls == 8
    assert grade_.passed, grade_.checks
    assert record["turns"][-1]["status"] == "report"
    assert asked == ["Answers the question", "Unsupported interpretation", "Unsupported interpretation",
                     "Consistent with the evidence"]
    assert record["grade"]["interpretations"][0]["label"] == "PASS"

    _, sessions_led = run_case(cases["D-02"], cases, FixedQueryClient(), BASELINE_BUDGETS, None, judge)
    assert sessions_led.passed
