"""The investigation loop run with scripted models: routes, budgets, answer checks and repairs, and follow-up turns."""

import itertools
from dataclasses import replace
import json

import pytest

from dashboard.models import DatePeriod, FilterSpec
from investigation.definitions import CATALOG, MAX_DEFINITIONS, topic_labels
from investigation.evidence import EvidenceRegistry
from investigation.models import Claim, DashboardContext, DataCoverage
from investigation.orchestrator import (
    PreviousTurn,
    DEFINITION_MISS,
    REFUSAL_KINDS,
    SUPPORTED_ITEMS,
    Budgets,
    investigate,
    trace_to_json,
)
from investigation.prompts import build_prompt
from investigation.providers import (
    ClassifyDecision,
    FinishDecision,
    LookupDecision,
    ModelView,
    ProviderError,
    ScriptedClient,
    ToolBatch,
    ToolDecision,
)
from investigation.tools import InvestigationTools

QUESTION = "Why did gross revenue change from April 2014 to May 2014?"
CLASSIFY = ClassifyDecision("supported_investigation", revenue_basis="Gross")
SUMMARY = ToolDecision("revenue_summary")
DECOMPOSITION = ToolDecision("revenue_decomposition")
SEGMENTS = ToolDecision("segment_contributions", {"dimension": "Device"})
# The four breakdowns a revenue question needs, listed in one step so a finish after it is checked at once.
SEGMENT_BATCH = ToolBatch(tuple(
    ToolDecision("segment_contributions", {"dimension": dimension})
    for dimension in ("Traffic source", "Campaign", "Device", "Session type")
))
ANSWER = ("Revenue rose {EV-001:size} from April to May 2014, as sessions added {EV-002:Sessions:size}, "
          "partly offset by the order rate ({EV-002:Order rate}).")
GOOD_FINISH = FinishDecision(
    (
        Claim("", "verified_fact", ("EV-001",), "revenue_change"),
        Claim("", "observed_contribution", ("EV-002",), "primary_contributor"),
        Claim("The dataset has no ad-spend data.", "unknown"),
    ),
    "supported_conclusion",
    ANSWER,
)


# An answer for a partly answerable question: its first sentence gives the change and what moved most.
PARTIAL_ANSWER = ("Revenue changed {EV-001:change}, as sessions added {EV-002:Sessions:size}, partly offset by the order "
                  "rate ({EV-002:Order rate}).")


def finish_with(answer: str, claims=GOOD_FINISH.claims) -> FinishDecision:
    return FinishDecision(tuple(claims), "supported_conclusion", answer)


def _run(analytics_db, decisions, question=QUESTION, **options):
    """Run scripted decisions; a closing finish is given twice, because code asks to finish again after it adds the
    evidence the question still needs."""
    if decisions and isinstance(decisions[-1], FinishDecision):
        decisions = [*decisions, decisions[-1]]
    client = ScriptedClient(decisions)
    tools = InvestigationTools(analytics_db, EvidenceRegistry())
    return investigate(question, tools, client, **options), client


def _kinds(result):
    return [step.kind for step in result.trace]


def test_supported_investigation_returns_a_validated_report(analytics_db):
    result, client = _run(
        analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH]
    )

    assert result.status == "report"
    assert result.stop_reason == "supported_conclusion"
    assert _kinds(result)[:5] == ["classify", "reading", "scope", "tool_call", "tool_call"]
    added = [step.detail for step in result.trace if step.kind == "tool_call"][2:]
    assert [detail.split("'")[3] for detail in added] == ["Traffic source", "Campaign", "Device", "Session type"]
    assert all("added by code" in detail for detail in added)
    assert _kinds(result)[-2:] == ["facts_recorded", "finish"]
    assert result.sentences[0].startswith("Gross revenue was $130.00 in May 1")
    assert {claim.evidence_ids[0] for claim in result.report.claims if claim.fact == "primary_contributor"} == {
        "EV-002", "EV-003", "EV-004", "EV-005", "EV-006"}
    assert result.answer.startswith("Revenue rose $80.00 (160.00%) ") and "{" not in result.answer
    assert result.report.answer == ANSWER
    assert len(client.views[2].evidence) == 1
    assert client.views[3].tools_left == 6
    assert all(step.new_evidence for step in result.trace if step.kind == "tool_call")


def test_missing_scope_asks_one_question_without_investigating(analytics_db):
    result, client = _run(analytics_db, [ClassifyDecision("supported_investigation")], question="Why did revenue change?")

    assert result.status == "clarification"
    assert result.clarification.field == "revenue_basis"
    assert len(client.views) == 1
    assert result.evidence == ()


@pytest.mark.parametrize(
    ("question_class", "item"),
    [("unanswerable_from_data", "advertising spend"), ("unsupported_capability", "significance testing")],
)
def test_a_refusal_names_what_is_missing_and_says_it_cannot_answer(analytics_db, question_class, item):
    kind = REFUSAL_KINDS[question_class]
    result, client = _run(analytics_db, [ClassifyDecision(question_class, kind, item)])
    where = "the dashboard data does not contain" if kind == "data" else "the investigation tools cannot do"

    assert result.status == "refusal"
    assert (result.missing_kind, result.missing_item) == (kind, item)
    assert result.refusal == result.refusal_reason == (
        f"This question needs {item}, which {where}, so I cannot answer this question."
    )
    assert result.refusal_scope == SUPPORTED_ITEMS and "UTM source" in SUPPORTED_ITEMS[0]
    assert result.evidence == ()
    assert len(client.views) == 1


def test_the_reading_prompt_lists_the_recorded_data_so_the_model_judges_what_is_missing():
    prompt = build_prompt(ModelView("classify", QUESTION, "", (), 8, None))

    assert "The store records only these tables and columns: website_sessions (" in prompt
    assert "order_item_refunds (" in prompt and "refund_amount_usd" in prompt


def test_the_reading_sets_the_basis_and_whether_a_change_is_asked(analytics_db):
    lookup = ClassifyDecision("supported_investigation", asks_change=False, revenue_basis="Net")
    result, _ = _run(analytics_db, [lookup, SUMMARY, finish_with("Net revenue was {EV-001:current}.", (GOOD_FINISH.claims[0], GOOD_FINISH.claims[2]))],
                     question="What was revenue in May 2014?")

    assert (result.report.scope.revenue_basis, result.report.scope.revenue_basis_source) == ("Net", "question")
    assert result.report.scope.comparison_period is None


def test_a_refusal_that_never_names_its_missing_item_is_a_failure(analytics_db):
    result, _ = _run(
        analytics_db,
        [ClassifyDecision("unsupported_capability"), ClassifyDecision("unsupported_capability", "data", "x")],
        budgets=Budgets(max_repairs=1),
    )

    assert (result.status, result.stop_reason) == ("failure", "invalid_refusal")


def test_unknown_question_class_is_a_failure(analytics_db):
    result, _ = _run(analytics_db, [ClassifyDecision("write_poetry")])

    assert (result.status, result.stop_reason) == ("failure", "unknown_question_class")


def test_tool_budget_stops_with_a_partial_validated_report(analytics_db):
    result, _ = _run(
        analytics_db,
        [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENTS],
        budgets=Budgets(max_tool_calls=2),
    )

    assert result.status == "report"
    assert result.stop_reason == "tool_budget_reached"
    assert _kinds(result)[-2:] == ["stop", "answer_by_code"]
    assert len(result.evidence) == 2
    assert result.report.claims[-1].level == "unknown"
    assert "remain unknown" in result.sentences[-1]


def test_repeated_calls_are_not_executed_and_end_the_run(analytics_db):
    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, SUMMARY, SUMMARY])

    assert result.stop_reason == "diminishing_information"
    assert _kinds(result).count("tool_call") == 1
    assert _kinds(result).count("repeated_call") == 2
    assert "already called" in client.views[3].last_error
    assert len(result.evidence) == 1


def test_bad_tools_and_arguments_are_reported_back_and_recoverable(analytics_db):
    result, client = _run(
        analytics_db,
        [
            CLASSIFY,
            ToolDecision("arbitrary_sql"),
            ToolDecision("segment_contributions", {"dimension": "Zip code"}),
            SUMMARY,
            DECOMPOSITION,
            GOOD_FINISH,
        ],
        budgets=Budgets(max_no_new_evidence=3),
    )

    assert result.status == "report"
    assert _kinds(result).count("tool_error") == 2
    assert "not registered" in client.views[2].last_error
    assert "Unsupported segment dimension" in client.views[3].last_error


def test_consecutive_tool_errors_stop_the_run(analytics_db):
    result, _ = _run(
        analytics_db,
        [CLASSIFY, ToolDecision("arbitrary_sql"), ToolDecision("revenue_summary", {"x": 1})],
    )

    assert result.stop_reason == "diminishing_information"
    assert _kinds(result).count("tool_error") == 2


def test_a_rejected_report_is_repaired_once(analytics_db):
    bad = FinishDecision(
        (Claim("Revenue fell by a lot.", "interpretation"),), "supported_conclusion"
    )
    result, client = _run(
        analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, bad, GOOD_FINISH]
    )

    assert result.status == "report"
    assert "validation_rejected" in _kinds(result)
    assert "claim_level_not_allowed" in client.views[5].last_error


def test_invalid_model_text_that_stays_invalid_is_never_shown(analytics_db):
    """On the last try the model's unknown sentence and answer still type a number: code writes the unknown and the
    answer from the verified facts, so none of the model's text is shown."""
    bad = FinishDecision(
        (
            Claim("", "verified_fact", ("EV-001",), "revenue_change"),
            Claim("Revenue fell by $1,234.", "unknown"),
        ),
        "data_boundary",
        "Revenue fell by $1,234.",
    )
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, bad, bad], budgets=Budgets(max_repairs=1))

    kinds = [step.kind for step in result.trace]
    assert result.status == "report"
    assert "unknown_replaced" in kinds and "answer_by_code" in kinds
    assert "1,234" not in result.answer
    assert [claim.text for claim in result.report.claims if claim.level == "unknown"] == [
        "The data cannot show why customers behaved this way."]


def test_finish_stop_reason_must_be_a_finishing_one(analytics_db):
    bad = FinishDecision(GOOD_FINISH.claims, "timeout")
    result, client = _run(
        analytics_db,
        [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, bad, GOOD_FINISH],
    )

    assert result.status == "report"
    assert "invalid_stop_reason" in client.views[5].last_error


def test_time_budget_stops_the_run(analytics_db):
    ticks = itertools.count(0, 3)
    result, _ = _run(
        analytics_db,
        [CLASSIFY, SUMMARY, GOOD_FINISH],
        budgets=Budgets(max_seconds=5),
        clock=lambda: float(next(ticks)),
    )

    assert result.stop_reason == "timeout"
    assert result.status == "report"
    assert result.report.claims[-1].level == "unknown"


def test_iteration_budget_ends_a_run_that_never_finishes(analytics_db):
    result, _ = _run(
        analytics_db,
        [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENTS],
        budgets=Budgets(max_iterations=2),
    )

    assert result.stop_reason == "diminishing_information"
    assert result.status == "report"
    assert len(result.evidence) == 2


def test_provider_errors_become_structured_failures(analytics_db):
    first, _ = _run(analytics_db, [ProviderError("down")])
    later, _ = _run(analytics_db, [CLASSIFY, ProviderError("down")])

    assert (first.status, first.stop_reason) == ("failure", "provider_error")
    assert (later.status, later.stop_reason) == ("failure", "provider_error")


def test_trace_is_serializable_and_names_the_model(analytics_db):
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH])

    saved = json.loads(trace_to_json(result))

    assert saved["model"] == "scripted"
    assert saved["stop_reason"] == "supported_conclusion"
    assert [step["kind"] for step in saved["trace"]][0] == "classify"
    assert saved["answer"] == result.answer


DEFINE = ClassifyDecision("metric_definition")
REVENUE_TOPIC = "Executive Overview / Revenue"
PAGE_CONTEXT = DashboardContext("Acquisition", DatePeriod.from_months("2014-06", "2014-06"))


def test_definition_question_quotes_the_data_guide_without_tools(analytics_db):
    result, client = _run(
        analytics_db,
        [DEFINE, LookupDecision((REVENUE_TOPIC,))],
        question="What is gross revenue?",
        context=PAGE_CONTEXT,
    )

    assert (result.status, result.stop_reason) == ("definition", "definition_answered")
    assert result.sentences == (CATALOG[REVENUE_TOPIC].text,)
    assert [definition.topic for definition in result.definitions] == [REVENUE_TOPIC]
    assert result.evidence == () and result.report is None
    assert _kinds(result) == ["classify", "lookup"]
    view = client.views[1]
    assert view.phase == "define" and REVENUE_TOPIC in view.topics
    assert "Acquisition" in view.scope_summary


def test_an_unknown_topic_label_is_repaired_once(analytics_db):
    result, client = _run(
        analytics_db,
        [DEFINE, LookupDecision(("Gross revenue",)), LookupDecision((REVENUE_TOPIC,))],
    )

    assert result.status == "definition"
    assert "lookup_rejected" in _kinds(result)
    assert "Gross revenue" in client.views[2].last_error


def test_labels_that_never_match_get_the_fixed_miss_text(analytics_db):
    result, _ = _run(
        analytics_db,
        [DEFINE, LookupDecision(("nope",)), LookupDecision(("still nope",))],
        budgets=Budgets(max_repairs=1),
    )

    assert (result.status, result.stop_reason) == ("refusal", "no_matching_definition")
    assert result.refusal == DEFINITION_MISS and result.definitions == ()


def test_an_empty_choice_means_the_guide_has_no_answer(analytics_db):
    result, client = _run(analytics_db, [DEFINE, LookupDecision(())])

    assert (result.status, result.stop_reason) == ("refusal", "no_matching_definition")
    assert len(client.views) == 2


def test_only_the_first_few_definitions_are_returned(analytics_db):
    result, _ = _run(
        analytics_db,
        [DEFINE, LookupDecision(topic_labels()[: MAX_DEFINITIONS + 2])],
    )

    assert len(result.definitions) == MAX_DEFINITIONS


def test_definition_route_failures_are_structured(analytics_db):
    broken, _ = _run(analytics_db, [DEFINE, ProviderError("down")])
    wrong, _ = _run(analytics_db, [DEFINE, ToolDecision("revenue_summary")])

    assert (broken.status, broken.stop_reason) == ("failure", "provider_error")
    assert (wrong.status, wrong.stop_reason) == ("failure", "unexpected_decision")


def test_prompts_offer_the_definition_route_and_its_labels():
    classify = build_prompt(ModelView("classify", "What is Order rate?", "", (), 6, None))
    define = build_prompt(
        ModelView(
            "define",
            "What is Order rate?",
            "Current page: X",
            (),
            0,
            None,
            topics=("Executive Overview / Order Rate",),
        )
    )

    assert "metric_definition" in classify
    assert "Executive Overview / Order Rate" in define




def test_a_period_outside_the_data_gets_a_boundary_result_without_tool_calls(analytics_db):
    coverage = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")
    context = DashboardContext("Executive Overview", None, coverage=coverage)
    result, _ = _run(
        analytics_db,
        [CLASSIFY],
        question="Why did gross revenue change from May 2016 to June 2016?",
        context=context,
    )
    assert (result.status, result.stop_reason) == ("boundary", "out_of_range")
    assert "tool_call" not in _kinds(result)
    assert "complete months from Apr 2012 to Feb 2015" in result.sentences[0]


def test_prompts_read_the_question_first_and_guide_tools_by_its_focus():
    from investigation.prompts import CLASSIFY_RULES, SYSTEM_RULES

    assert "partially_answerable" in CLASSIFY_RULES and "unanswerable_part" in CLASSIFY_RULES
    assert "A figure that needs data the store does not record is unanswerable_from_data" in CLASSIFY_RULES
    assert "caused or\n  explains a change is partially_answerable" in CLASSIFY_RULES
    assert "When your thought finds any part the data can answer, the class is supported_investigation or" in CLASSIFY_RULES
    assert "focus order_rate: revenue_decomposition for the order rate in both periods, then funnel_steps" in SYSTEM_RULES
    assert "segment_contributions once for each of Traffic source,\n  Campaign, Device and Session type (four calls)" in SYSTEM_RULES
    assert "write a thought of one short sentence" in SYSTEM_RULES
    assert "One step may list several calls that do not need each other's results" in SYSTEM_RULES
    assert "hypothesis" not in SYSTEM_RULES


def test_evidence_lines_list_every_share_and_the_largest_move_against_the_change():
    from investigation.context import resolve_scope
    from investigation.orchestrator import describe_evidence

    def segment(name, comparison, current):
        return {"segment": name, "current": current, "comparison": comparison,
                "absolute_delta": current - comparison, "share_of_total_delta": None}

    record = EvidenceRegistry().register(
        "segment_contributions",
        resolve_scope(QUESTION, revenue_basis="Gross"),
        {"revenue_basis": "Gross", "dimension": "Session type", "observed_change": -100.0,
         "contribution_sum": -100.0, "reconciliation_error": 0.0,
         "segments": [segment("New", 120.0, 0.0), segment("Repeat", 20.0, 40.0)]},
    )

    assert describe_evidence(record).endswith(
        "Keys: New, Repeat. Share of the revenue drop: New 120.00%, Repeat -20.00%. Moved against the change: Repeat."
    )


def test_prompts_ask_for_offsets_keys_only_on_contributions_and_the_missing_input():
    from investigation.prompts import CLASSIFY_RULES, SYSTEM_RULES

    assert "Moved against the change" in SYSTEM_RULES
    assert "Code records the facts behind the answer from the evidence\nyou called, so you write no claims." in SYSTEM_RULES
    assert "code calls it and asks you to finish again" in SYSTEM_RULES
    assert "not the figure the question asks for" in CLASSIFY_RULES
    assert "\"Because\" may only point at what the evidence shows" in SYSTEM_RULES
    assert "Do not write what the data cannot show, even with a citation; that goes in the unknown sentence." in SYSTEM_RULES
    assert "How large a part is comes only from the shares its evidence line lists." in SYSTEM_RULES
    assert "{EV-001:change}" in SYSTEM_RULES and "{EV-002:Order rate:from}" in SYSTEM_RULES
    assert "{EV-003:Paid Search:share}" in SYSTEM_RULES
    assert "asks_change" in CLASSIFY_RULES and "revenue_basis" in CLASSIFY_RULES


def test_a_follow_up_keeps_the_earlier_scope_but_takes_the_basis_its_reading_names(analytics_db):
    earlier, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH])
    result, client = _run(
        analytics_db,
        [ClassifyDecision("supported_investigation", revenue_basis="Net"), SUMMARY, DECOMPOSITION, GOOD_FINISH],
        question="What about net revenue?",
        previous=PreviousTurn(QUESTION, earlier),
    )

    scope = result.report.scope
    assert (scope.revenue_basis, scope.revenue_basis_source) == ("Net", "question")
    assert scope.current_period == DatePeriod.from_months("2014-05", "2014-05")
    assert scope.comparison_period == DatePeriod.from_months("2014-04", "2014-04")
    assert client.views[0].previous.startswith(f"Earlier question: {QUESTION} Earlier findings: Gross revenue was")
    assert "ad-spend" not in client.views[1].previous


def test_without_an_earlier_turn_the_same_words_do_not_inherit_a_scope(analytics_db):
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY], question="What about net revenue?")
    assert result.status == "clarification"


PARTIAL = ClassifyDecision(
    "partially_answerable", "data", "ad spend", "revenue",
    "how gross revenue changed", "whether cutting ad spend caused the drop", "Revenue is answerable; ad spend is not.",
    revenue_basis="Gross",
)


def test_a_partly_answerable_question_is_investigated_and_names_what_is_missing(analytics_db):
    finish = finish_with(PARTIAL_ANSWER)
    result, client = _run(analytics_db, [PARTIAL, SUMMARY, DECOMPOSITION, finish])

    assert (result.status, result.question_class) == ("report", "partially_answerable")
    assert (result.missing_kind, result.missing_item) == ("data", "ad spend")
    assert _kinds(result)[:3] == ["thought", "classify", "reading"]
    assert "cannot answer: whether cutting ad spend caused the drop (missing data: ad spend)" in client.views[1].reading
    assert result.answer.startswith("I can show how gross revenue changed")


def test_a_partial_reading_must_name_what_it_cannot_answer_and_finish_with_an_unknown(analytics_db):
    vague = ClassifyDecision("partially_answerable", "data", "ad spend", "revenue", "how revenue changed")
    closing = "Revenue changed {EV-001:change}. The data has no ad spend, so it cannot show whether a cut caused this."
    no_unknown = finish_with("Revenue changed {EV-001:change}.", GOOD_FINISH.claims[:2])
    result, client = _run(analytics_db, [vague, PARTIAL, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, no_unknown, finish_with(closing)])

    assert result.status == "report"
    assert "reading_rejected" in _kinds(result)
    assert "unanswerable_part" in client.views[1].last_error
    assert "partial_without_unknown" in client.views[6].last_error


def test_thoughts_are_kept_in_the_trace_before_their_step(analytics_db):
    result, _ = _run(
        analytics_db,
        [ClassifyDecision("supported_investigation", thought="It asks why gross revenue changed.", revenue_basis="Gross"),
         ToolDecision("revenue_summary", thought="First the size of the change."), DECOMPOSITION,
         FinishDecision(GOOD_FINISH.claims, "supported_conclusion", ANSWER, "The evidence answers it.")],
    )

    steps = [(step.kind, step.detail) for step in result.trace]
    assert steps[0] == ("thought", "It asks why gross revenue changed.")
    assert steps[4:6] == [("thought", "First the size of the change."), ("tool_call", "revenue_summary {}")]
    assert ("thought", "The evidence answers it.") in steps and steps[-1] == ("finish", "supported_conclusion")


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ("Revenue changed {EV-001:total}.", "unknown_reference_field"),
        ("Sessions contributed {EV-002:Visitors}.", "unknown_fact_key"),
        ("Revenue fell by about 12 percent.", "uncited_number"),
        ("Revenue moved {EV-001:size}, a change of {EV-001:change} from April.", "repeated_number"),
        ("Revenue changed {EV-001:change}, " + "and that is a long story " * 20 + "in May.", "answer_too_long"),
        ("One {EV-001}.\nTwo {EV-001}.\nThree {EV-001}.\nFour {EV-001}.\nFive {EV-001:change}.", "answer_too_long"),
        ("Revenue changed {EV-001:change}.\nMost of it came from Paid Search.\nThe order rate moved {EV-002}.",
         "uncited_sentence"),
        ("Revenue changed {EV-001:change}.\nIt was about twelve percent of sales, or 12 points.", "uncited_sentence"),
        ("Revenue rose {EV-001:size}, as visits added {EV-002:Sessions:size}, partly offset by the order rate "
         "({EV-002:Order rate}).", "label_not_named"),
        ("Revenue rose {EV-001:size}.\nSessions added {EV-002:Sessions:size}, partly offset by the order rate "
         "({EV-002:Order rate}).", "reason_not_first"),
        ("Revenue rose {EV-001:size}, mostly from more sessions {EV-002}.", "reason_not_first"),
        ("Revenue moved from {EV-001:current} to {EV-001:comparison}, as sessions added {EV-002:Sessions:size}, partly "
         "offset by the order rate ({EV-002:Order rate}).", "periods_reversed"),
        ("Revenue rose {EV-001:size}, as sessions added {EV-002:Sessions:size}.", "offset_missing"),
        ("Revenue rose {EV-001:size}.\n{EV-002}", "empty_sentence"),
    ],
)
def test_a_bad_answer_is_sent_back_with_its_problem(analytics_db, answer, code):
    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, finish_with(answer), GOOD_FINISH])

    assert result.status == "report"
    assert code in client.views[5].last_error


def test_hypothesis_claims_are_no_longer_reported(analytics_db):
    with_guess = finish_with(ANSWER, (*GOOD_FINISH.claims, Claim("A campaign change may have lowered sessions.", "hypothesis")))
    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, with_guess, GOOD_FINISH])

    assert result.status == "report"
    assert "claim_level_not_allowed" in client.views[5].last_error


def test_answer_checks_are_structural_and_leave_wording_to_the_judge(analytics_db):
    answer = ("Revenue changed {EV-001:change}, driven by sessions ({EV-002:Sessions}) and partly offset by the order rate "
              "({EV-002:Order rate}).\nThat is mostly because more people visited {EV-002}.")
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, finish_with(answer)])

    assert result.status == "report" and "validation_rejected" not in _kinds(result)


def test_code_frames_a_partial_answer_with_what_it_can_answer_and_the_unknown(analytics_db):
    too_long = finish_with("Revenue changed {EV-001:change}.\nSessions contributed {EV-002:Sessions}.\nThat is all {EV-002}.")
    result, client = _run(analytics_db, [PARTIAL, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, too_long, finish_with(PARTIAL_ANSWER)])

    assert result.status == "report"
    assert "answer_too_long" in client.views[5].last_error
    assert result.answer.startswith(
        "I can show how gross revenue changed, but not whether cutting ad spend caused the drop. Revenue changed "
    )
    assert result.answer.endswith("The dataset has no ad-spend data.")


def test_without_a_model_answer_code_writes_one_from_the_claims(analytics_db):
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, finish_with("")])

    assert result.status == "report" and "validation_rejected" not in _kinds(result)
    assert ("answer_by_code", "the model wrote no answer") in [(step.kind, step.detail) for step in result.trace]
    assert "EV-001" in result.answer and "EV-002" in result.answer and "{" not in result.answer
    assert result.answer.startswith("Gross revenue rose $80.00 (160.00%), mostly because visits rose: sessions went from 1 to 3")
    assert "partly offset by the order rate (-$" in result.answer and "ad-spend" not in result.answer


def test_an_answer_that_fails_twice_is_replaced_by_code_when_the_claims_are_valid(analytics_db):
    bad = finish_with("Revenue fell about twelve percent because of weather.")
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, bad, bad], budgets=Budgets(max_repairs=1))

    assert result.status == "report"
    assert _kinds(result).count("validation_rejected") == 2
    detail = next(step.detail for step in result.trace if step.kind == "answer_by_code")
    assert detail == "the model's answer failed its checks: reason_not_first; uncited_sentence"
    assert "weather" not in result.answer


def test_a_code_written_partial_answer_opens_with_what_it_can_and_cannot_answer(analytics_db):
    result, _ = _run(analytics_db, [PARTIAL, SUMMARY, DECOMPOSITION, finish_with("")])

    assert result.status == "report"
    assert result.answer.startswith(
        "I can show how gross revenue changed, but not whether cutting ad spend caused the drop. "
    )
    assert result.answer.endswith("The dataset has no ad-spend data.")


def test_code_written_segments_give_their_own_amounts_and_never_a_share_of_the_total(analytics_db):
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENTS, finish_with("")])

    assert "By segment, the largest moves in that direction were " in result.answer
    assert "devices (" in result.answer and "Most of it" not in result.answer


def test_a_code_written_order_rate_answer_leaves_out_revenue_segments(analytics_db):
    reading = ClassifyDecision("supported_investigation", focus="order_rate", revenue_basis="Gross")
    funnel = ToolDecision("funnel_steps")
    claims = (Claim("", "observed_contribution", ("EV-001",), "primary_contributor"),
              Claim("", "observed_contribution", ("EV-002",), "primary_contributor"), Claim("No ad data.", "unknown"))
    result, _ = _run(analytics_db, [reading, DECOMPOSITION, funnel, SEGMENTS, finish_with("", claims)])

    assert result.status == "report"
    assert result.answer.startswith("The order rate ") and "By segment" not in result.answer
    assert " in percentage points was at the " in result.answer and "mostly" not in result.answer


def test_an_unknown_claim_must_be_a_complete_sentence(analytics_db):
    fragment = finish_with(ANSWER, (*GOOD_FINISH.claims[:2], Claim("whether ad spend caused it.", "unknown")))
    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, fragment, GOOD_FINISH])

    assert result.status == "report"
    assert "unknown_not_a_sentence" in client.views[5].last_error


def test_a_large_part_named_only_by_its_period_values_needs_no_offset(analytics_db):
    answer = "Revenue rose {EV-001:size} as sessions went from {EV-002:Sessions:from} to {EV-002:Sessions:to}."
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, finish_with(answer)])

    assert result.status == "report" and "validation_rejected" not in _kinds(result)


def test_a_follow_up_that_names_both_bases_is_asked_back_instead_of_reusing_the_earlier_scope(analytics_db):
    earlier, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH])
    result, _ = _run(
        analytics_db,
        [ClassifyDecision("supported_investigation", revenue_basis="both")],
        question="How do gross and net revenue compare?",
        previous=PreviousTurn(QUESTION, earlier),
    )

    assert result.status == "clarification" and result.clarification.field == "revenue_basis"


def test_a_follow_up_about_one_new_month_does_not_inherit_the_earlier_comparison(analytics_db):
    earlier, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH])
    lookup = ClassifyDecision("supported_investigation", asks_change=False)
    result, _ = _run(
        analytics_db,
        [lookup, SUMMARY, finish_with("Gross revenue was {EV-001:current}.", (GOOD_FINISH.claims[0], GOOD_FINISH.claims[2]))],
        question="What was revenue in June 2014?",
        previous=PreviousTurn(QUESTION, earlier),
    )

    assert result.report.scope.current_period == DatePeriod.from_months("2014-06", "2014-06")
    assert result.report.scope.comparison_period is None


def test_a_partial_reading_with_digits_is_sent_back(analytics_db):
    with_digits = ClassifyDecision("partially_answerable", "data", "ad spend", "revenue",
                                   "how gross revenue changed", "whether the 20% ad cut caused it", revenue_basis="Gross")
    result, client = _run(analytics_db, [with_digits, PARTIAL, SUMMARY, DECOMPOSITION, finish_with(PARTIAL_ANSWER)])

    assert "reading_rejected" in _kinds(result)
    assert "with no figures" in client.views[1].last_error
    assert "I can show how gross revenue changed, but not whether cutting ad spend caused the drop." in result.answer


def test_a_code_written_sessions_answer_is_about_sessions(analytics_db):
    reading = ClassifyDecision("supported_investigation", focus="sessions", revenue_basis="Gross")
    result, _ = _run(analytics_db, [reading, SUMMARY, DECOMPOSITION, finish_with("")])

    assert result.answer.startswith("Sessions rose from 1 to 3, which added $95.00 to revenue")


def test_a_code_written_one_measure_answer_names_the_filters(analytics_db):
    context = DashboardContext(
        "Executive Overview", DatePeriod.from_months("2014-05", "2014-05"), DatePeriod.from_months("2014-04", "2014-04"),
        "Previous period", FilterSpec(devices=("desktop",)), "Revenue", "Gross",
    )
    reading = ClassifyDecision("supported_investigation", focus="sessions")
    result, _ = _run(analytics_db, [reading, SUMMARY, DECOMPOSITION, finish_with("")], question="Why did sessions change?",
                     context=context)

    assert result.answer.startswith("Sessions from desktop devices ")


def test_a_follow_up_that_names_no_period_keeps_the_earlier_comparison_even_when_read_as_one_period(analytics_db):
    earlier, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH])
    lookup = ClassifyDecision("supported_investigation", asks_change=False)
    result, _ = _run(
        analytics_db,
        [lookup, SUMMARY, DECOMPOSITION, GOOD_FINISH],
        question="What was behind it?",
        previous=PreviousTurn(QUESTION, earlier),
    )

    scope = result.report.scope
    assert scope.current_period == DatePeriod.from_months("2014-05", "2014-05")
    assert scope.comparison_period == DatePeriod.from_months("2014-04", "2014-04")
    assert (scope.requires_comparison, scope.comparison_period_source) == (True, "previous")


def test_a_one_period_follow_up_about_the_same_month_does_not_inherit_the_comparison(analytics_db):
    earlier, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH])
    lookup = ClassifyDecision("supported_investigation", asks_change=False)
    result, _ = _run(
        analytics_db,
        [lookup, SUMMARY, finish_with("Gross revenue was {EV-001:current}.", (GOOD_FINISH.claims[0], GOOD_FINISH.claims[2]))],
        question="What was revenue in May 2014?",
        previous=PreviousTurn(QUESTION, earlier),
    )

    assert result.report.scope.current_period == DatePeriod.from_months("2014-05", "2014-05")
    assert result.report.scope.comparison_period is None


def test_digits_in_a_refusal_reading_are_not_rejected(analytics_db):
    reading = ClassifyDecision("unanswerable_from_data", "data", "ad spend", unanswerable_part="the ROAS for June 2014")
    result, _ = _run(analytics_db, [reading])

    assert result.status == "refusal" and "reading_rejected" not in _kinds(result)


def test_a_partial_reading_may_name_a_month_with_its_year(analytics_db):
    with_month = ClassifyDecision("partially_answerable", "data", "ad spend", "revenue",
                                  "how gross revenue changed in May 2014", "whether cutting ad spend caused it",
                                  revenue_basis="Gross")
    result, _ = _run(analytics_db, [with_month, SUMMARY, DECOMPOSITION, finish_with(PARTIAL_ANSWER)])

    assert "reading_rejected" not in _kinds(result)
    assert result.answer.startswith("I can show how gross revenue changed in May 2014, but not whether cutting ad spend")


def test_a_question_that_does_not_name_a_basis_uses_the_page_basis():
    from investigation.providers import _ReadingOut, _to_decision

    reading = _to_decision(_ReadingOut(question_class="supported_investigation", revenue_basis="not_stated"))
    assert reading.revenue_basis is None


def test_calls_listed_in_one_step_run_in_order_and_a_call_listed_twice_runs_once(analytics_db):
    batch = ToolBatch((SUMMARY, DECOMPOSITION, SUMMARY), "Both records are needed.")
    result, client = _run(analytics_db, [CLASSIFY, batch, GOOD_FINISH])

    calls = [step.detail for step in result.trace if step.kind == "tool_call"]
    assert calls[:2] == ["revenue_summary {}", "revenue_decomposition {}"]
    assert "repeated_call" not in _kinds(result)
    assert _kinds(result).count("thought") == 1
    assert len(client.views[2].evidence) == 2
    assert result.status == "report"


def test_a_call_repeated_in_a_later_step_is_flagged(analytics_db):
    result, client = _run(analytics_db, [CLASSIFY, ToolBatch((SUMMARY, DECOMPOSITION)), ToolBatch((SUMMARY, SEGMENTS)), GOOD_FINISH])

    assert _kinds(result).count("repeated_call") == 1
    assert "was already called" in client.views[3].last_error
    assert result.status == "report"


def test_code_records_the_facts_whatever_facts_the_model_claims(analytics_db):
    wrong = finish_with(ANSWER, (Claim("", "verified_fact", ("EV-002",), "revenue_change"), GOOD_FINISH.claims[2]))
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, wrong])

    assert result.status == "report" and "validation_rejected" not in _kinds(result)
    facts = [(claim.fact, claim.evidence_ids) for claim in result.report.claims if claim.fact]
    assert facts[0] == ("revenue_change", ("EV-001",))
    assert ("primary_contributor", ("EV-002",)) in facts
    assert [claim.text for claim in result.report.claims if claim.level == "unknown"] == [GOOD_FINISH.claims[2].text]


def test_a_finish_before_the_needed_evidence_gets_it_added_and_is_asked_once_more(analytics_db):
    order_rate = ClassifyDecision("supported_investigation", focus="order_rate", revenue_basis="Gross")
    first = finish_with("The order rate fell {EV-001:Order rate:size} {EV-001}.")
    result, client = _run(analytics_db, [order_rate, DECOMPOSITION, first], question="Why did the order rate change?",
                          context=DashboardContext("Executive Overview", DatePeriod.from_months("2014-05", "2014-05"),
                                                   DatePeriod.from_months("2014-04", "2014-04"), "Previous period"))

    added = [step.detail for step in result.trace if step.kind == "tool_call" and "added by code" in step.detail]
    assert added == ["funnel_steps {} (added by code: the question needs it)"]
    assert client.views[-1].last_error.startswith("The question also needs EV-002, which code added")
    assert len(client.views) == 4 and result.status == "report"


def test_the_needed_evidence_follows_the_focus_and_the_term_that_moved_most():
    from investigation.context import resolve_scope
    from investigation.orchestrator import _needed_calls

    scope = resolve_scope(QUESTION, revenue_basis="Net")
    registry = EvidenceRegistry()

    def decomposition(order_rate, refunds):
        return {"revenue_basis": "Net", "observed_change": order_rate + refunds, "available": True,
                "drivers": [{"driver": "Order rate", "contribution": order_rate},
                            {"driver": "Recorded-refund impact", "contribution": refunds}]}

    assert _needed_calls("sessions", scope, registry) == [("revenue_decomposition", {})]
    assert _needed_calls("order_rate", scope, registry)[-1] == ("funnel_steps", {})
    assert [call for call, _ in _needed_calls("revenue", scope, registry)] == [
        "revenue_summary", "revenue_decomposition", *["segment_contributions"] * 4]
    registry.register("revenue_decomposition", scope, decomposition(-5.0, -9.0))
    assert _needed_calls("revenue", scope, registry)[-1] == ("product_refunds", {})
    one_month = resolve_scope("What was revenue in May 2014?", asks_change=False, revenue_basis="Net")
    assert _needed_calls("revenue", one_month, EvidenceRegistry()) == []


CAVEAT = "The data cannot show whether a price change caused it."


def test_a_closing_sentence_without_evidence_moves_to_the_unknown_claim(analytics_db):
    with_caveat = finish_with(f"{ANSWER}\n{CAVEAT}")
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, with_caveat])

    assert result.status == "report" and "validation_rejected" not in _kinds(result)
    assert result.report.answer == ANSWER
    assert ("limit_moved", f"code moved the closing sentence without evidence to the unknown claim: {CAVEAT}") in [
        (step.kind, step.detail) for step in result.trace]
    assert [claim.text for claim in result.report.claims if claim.level == "unknown"] == [GOOD_FINISH.claims[2].text]


def test_a_moved_sentence_becomes_the_unknown_when_the_model_wrote_none(analytics_db):
    no_unknown = finish_with(f"{ANSWER}\n{CAVEAT}", ())
    result, _ = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, no_unknown])

    assert result.status == "report"
    assert [claim.text for claim in result.report.claims if claim.level == "unknown"] == [CAVEAT]


def test_only_decomposition_terms_beyond_the_whole_change_need_their_offset():
    from investigation.context import resolve_scope
    from investigation.validator import _missing_offsets

    scope = resolve_scope(QUESTION, revenue_basis="Gross")
    registry = EvidenceRegistry()
    segments = registry.register("segment_contributions", scope, {
        "revenue_basis": "Gross", "dimension": "Session type", "observed_change": -100.0, "contribution_sum": -100.0,
        "reconciliation_error": 0.0, "segments": [
            {"segment": "New", "current": 0.0, "comparison": 120.0, "absolute_delta": -120.0, "share_of_total_delta": None},
            {"segment": "Repeat", "current": 40.0, "comparison": 20.0, "absolute_delta": 20.0, "share_of_total_delta": None},
        ]})
    decomposition = registry.register("revenue_decomposition", scope, {
        "revenue_basis": "Gross", "observed_change": -100.0, "available": True, "drivers": [
            {"driver": "Sessions", "contribution": -120.0, "current": 1, "comparison": 2, "value_format": "integer"},
            {"driver": "Order rate", "contribution": 20.0, "current": 0.5, "comparison": 0.4, "value_format": "percent"},
        ]})

    assert _missing_offsets(f"New visitors cost {{{segments.evidence_id}:New:size}}.", registry) == []
    assert _missing_offsets(f"Sessions cost {{{decomposition.evidence_id}:Sessions:size}}.", registry) == [
        f"{decomposition.evidence_id} (Order rate)"]


def test_a_row_label_counts_as_named_with_spaces_for_hyphens_and_a_label_may_hold_a_full_stop():
    from investigation.context import resolve_scope
    from investigation.validator import _several_sentences, _unnamed_rows

    scope = resolve_scope(QUESTION, revenue_basis="Net")
    registry = EvidenceRegistry()
    decomposition = registry.register("revenue_decomposition", scope, {
        "revenue_basis": "Net", "observed_change": -10.0, "available": True, "drivers": [
            {"driver": "Recorded-refund impact", "contribution": -10.0, "current": -20.0, "comparison": -10.0,
             "value_format": "currency"}]})
    refunds = registry.register("product_refunds", scope, {
        "revenue_basis": "Net", "products": [{"product": "The Original Mr. Fuzzy", "current": 20.0, "comparison": 10.0}]})
    term = f"{{{decomposition.evidence_id}:Recorded-refund impact:size}}"

    assert _unnamed_rows(f"The recorded refund impact took {term} off revenue.", registry) == []
    assert _unnamed_rows(f"Refunds took {term} off revenue.", registry) == ["Recorded-refund impact"]
    product = f"{{{refunds.evidence_id}:The Original Mr. Fuzzy}}"
    assert not _several_sentences(f"Refunds rose most for The Original Mr. Fuzzy ({product}).", registry)
    assert _several_sentences(f"Refunds rose ({product}). The Original Mr. Fuzzy led.", registry)


def test_evidence_lines_show_every_row_with_its_values_and_funnel_lines_show_no_shares(analytics_db):
    from investigation.orchestrator import describe_evidence

    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, ToolDecision("funnel_steps"),
                                         GOOD_FINISH])
    lines = {record.tool_name: describe_evidence(record) for record in result.evidence}

    assert "Rows: Sessions 1 to 3, contribution +$95.00; Order rate" in lines["revenue_decomposition"]
    assert lines["revenue_decomposition"].endswith("Moved against the change: Order rate.")
    assert " Rows: " in lines["funnel_steps"] and " pp)" in lines["funnel_steps"]
    assert "Share of" not in lines["funnel_steps"]
    assert any("Rows: Sessions 1 to 3" in entry for entry in client.views[-1].evidence)


def test_an_offset_named_in_words_in_a_sentence_citing_the_record_counts():
    from investigation.context import resolve_scope
    from investigation.validator import _missing_offsets

    scope = resolve_scope(QUESTION, revenue_basis="Gross")
    registry = EvidenceRegistry()
    decomposition = registry.register("revenue_decomposition", scope, {
        "revenue_basis": "Gross", "observed_change": -100.0, "available": True, "drivers": [
            {"driver": "Sessions", "contribution": -120.0, "current": 1, "comparison": 2, "value_format": "integer"},
            {"driver": "Order rate", "contribution": 20.0, "current": 0.5, "comparison": 0.4, "value_format": "percent"},
        ]})
    ref = decomposition.evidence_id

    assert _missing_offsets(f"Sessions cost {{{ref}:Sessions:size}}, while the order rate moved against it {{{ref}}}.",
                            registry) == []
    assert _missing_offsets(f"Sessions cost {{{ref}:Sessions:size}}.\nThe order rate rose {{{ref}}}.", registry) == []
    assert _missing_offsets(f"Sessions cost {{{ref}:Sessions:size}}, the main reason {{{ref}}}.", registry) == [
        f"{ref} (Order rate)"]


def test_a_question_about_one_measure_must_give_that_measure_first():
    from investigation.context import resolve_scope
    from investigation.validator import answer_issues

    scope = resolve_scope(QUESTION, revenue_basis="Gross")
    registry = EvidenceRegistry()
    ref = registry.register("revenue_decomposition", scope, {
        "revenue_basis": "Gross", "observed_change": 100.0, "available": True, "drivers": [
            {"driver": "Sessions", "contribution": 90.0, "current": 3, "comparison": 2, "value_format": "integer"},
            {"driver": "Order rate", "contribution": 10.0, "current": 0.5, "comparison": 0.4, "value_format": "percent"},
        ]}).evidence_id

    def codes(answer, focus):
        return {issue.code for issue in answer_issues(answer, scope, registry, focus=focus)}

    rate_first = f"The order rate rose from {{{ref}:Order rate:from}} to {{{ref}:Order rate:to}}."
    assert "reason_not_first" not in codes(rate_first, "order_rate")
    assert "reason_not_first" in codes(rate_first, "revenue")
    assert "reason_not_first" not in codes(f"Revenue rose as sessions added {{{ref}:Sessions:size}}.", "revenue")


def test_period_order_is_checked_by_reference_order_only():
    from investigation.validator import _reversed_periods

    assert _reversed_periods("It fell from {EV-002:Order rate:to} to {EV-002:Order rate:from}.")
    assert not _reversed_periods("It fell from {EV-002:Order rate:from} to {EV-002:Order rate:to}.")
    assert not _reversed_periods("Sessions reached {EV-002:Sessions:to}, and the order rate began at {EV-002:Order rate:from}.")


def _page_with(*unapplied):
    return DashboardContext(
        "Website Funnel", DatePeriod.from_months("2014-05", "2014-05"), DatePeriod.from_months("2014-04", "2014-04"),
        "Previous period", FilterSpec(), "Revenue", "Gross", unapplied_controls=unapplied,
    )


@pytest.mark.parametrize(
    "question, unapplied, label",
    [
        ("Where did this landing page get weaker?", ("Landing page: /lander-2",), "Landing page"),
        ("Why did revenue for the selected product change?", ("Product: The Original Mr. Fuzzy",), "Product"),
        ("Why did Mr. Fuzzy revenue change?", ("Product: The Original Mr. Fuzzy",), "Product"),
        ("How did the add-on items do?", ("Item role: Add-on items",), "Item role"),
    ],
)
def test_a_question_about_a_control_the_tools_cannot_apply_stops_and_names_it(analytics_db, question, unapplied, label):
    result, client = _run(analytics_db, [CLASSIFY], question=question, context=_page_with(*unapplied))

    value = unapplied[0].partition(": ")[2]
    assert (result.status, result.stop_reason, result.missing_kind) == ("refusal", "unsupported_capability", "method")
    assert result.refusal == (
        f"This question is about the page's {label} selection ({value}), which the investigation tools cannot apply, "
        "so I cannot answer this question."
    )
    assert result.evidence == () and len(client.views) == 1


def test_a_question_that_does_not_mention_the_unapplied_control_is_still_answered(analytics_db):
    result, _ = _run(
        analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH], context=_page_with("Landing page: /lander-2")
    )

    assert result.status == "report"


def test_a_landing_page_question_with_no_landing_page_selected_is_answered(analytics_db):
    result, _ = _run(
        analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, GOOD_FINISH], question="Why did landing page revenue change?",
        context=_page_with(),
    )

    assert result.status == "report"


@pytest.mark.parametrize("question", ["What happened in the funnel last week?", "\u4e0a\u5468 funnel \u53d1\u751f\u4e86\u4ec0\u4e48\uff1f"])
def test_a_past_time_the_reader_can_name_in_months_is_asked_back_instead_of_refused(analytics_db, question):
    result, _ = _run(analytics_db, [ClassifyDecision("unsupported_capability", "method", "weekly trends")],
                     question=question)

    assert (result.status, result.stop_reason) == ("clarification", "needs_clarification")
    assert result.clarification.field == "current_period"


@pytest.mark.parametrize(
    "question, decision",
    [
        ("Forecast revenue for the next three months.", ClassifyDecision("unsupported_capability", "method", "forecasting")),
        ("Predict next quarter's revenue from the last 12 months.",
         ClassifyDecision("unsupported_capability", "method", "forecasting")),
        ("How much ad spend did we have last month?", ClassifyDecision("unanswerable_from_data", "data", "ad spend")),
    ],
)
def test_a_forecast_or_missing_data_with_a_past_time_is_still_refused(analytics_db, question, decision):
    result, _ = _run(analytics_db, [decision], question=question)

    assert result.status == "refusal"


def test_a_control_question_the_reading_calls_missing_data_still_names_the_control(analytics_db):
    reading = ClassifyDecision("unanswerable_from_data", "data", "selected product revenue by period")
    result, _ = _run(analytics_db, [reading], question="Why did the selected product's revenue change?",
                     context=_page_with("Product: The Original Mr. Fuzzy"))

    assert (result.stop_reason, result.missing_kind) == ("unsupported_capability", "method")
    assert result.refusal.startswith("This question is about the page's Product selection (The Original Mr. Fuzzy)")


def _item_registry():
    from investigation.context import resolve_scope

    scope = resolve_scope(QUESTION, revenue_basis="Gross")
    registry = EvidenceRegistry()
    decomposition = registry.register("revenue_decomposition", scope, {
        "revenue_basis": "Gross", "observed_change": 100.0, "available": True, "drivers": [
            {"driver": "Sessions", "contribution": 120.0, "current": 3, "comparison": 2, "value_format": "integer"},
            {"driver": "Order rate", "contribution": -20.0, "current": 0.4, "comparison": 0.5, "value_format": "percent"},
        ]}).evidence_id
    segment = {"segment": "", "current": 0.0, "comparison": 0.0, "absolute_delta": 0.0, "share_of_total_delta": None}
    campaigns = registry.register("segment_contributions", scope, {
        "revenue_basis": "Gross", "dimension": "Campaign", "observed_change": 100.0, "contribution_sum": 100.0,
        "reconciliation_error": 0.0, "segments": [
            {**segment, "segment": "nonbrand", "current": 180.0, "comparison": 60.0, "absolute_delta": 120.0},
            {**segment, "segment": "brand", "current": 30.0, "comparison": 50.0, "absolute_delta": -20.0},
        ]}).evidence_id
    return scope, registry, decomposition, campaigns


@pytest.mark.parametrize(
    "question, item",
    [
        ("Which recorded contribution moved against the change?", ("against", None)),
        ("What offset the increase?", ("against", None)),
        ("\u54ea\u4e00\u9879\u662f\u53cd\u5411\u7684\uff1f", ("against", None)),
        ("Which campaign moved most?", ("segment", "Campaign")),
        ("Which traffic source grew the most?", ("segment", "Traffic source")),
        ("Which device drove it?", ("segment", "Device")),
        ("Why did revenue change?", None),
        ("What hurt revenue?", None),
    ],
)
def test_the_item_a_question_asks_for_is_read_from_its_words(question, item):
    from investigation.validator import asked_item

    assert asked_item(question) == item


def test_a_question_about_one_item_must_answer_it_first_instead_of_the_whole_change():
    from investigation.validator import answer_issues

    scope, registry, decomposition, campaigns = _item_registry()

    def codes(answer, question):
        return {issue.code for issue in answer_issues(answer, scope, registry, question=question)}

    whole = f"Revenue rose {{{decomposition}:Sessions:size}} as sessions grew, offset by the order rate."
    against = f"The order rate moved against the rise, taking {{{decomposition}:Order rate:size}}."
    campaign = f"The nonbrand campaign moved most, adding {{{campaigns}:nonbrand}}."
    assert "asked_item_not_first" in codes(whole, "Which contribution moved against the change?")
    assert "asked_item_not_first" not in codes(against, "Which contribution moved against the change?")
    assert "reason_not_first" not in codes(against, "Which contribution moved against the change?")
    assert "asked_item_not_first" in codes(whole, "Which campaign moved most?")
    assert "asked_item_not_first" not in codes(campaign, "Which campaign moved most?")
    assert "asked_item_not_first" not in codes(whole, "Why did revenue change?")


def test_a_question_about_one_item_is_not_held_to_it_when_the_evidence_has_no_such_row():
    from investigation.validator import answer_issues

    scope, registry, decomposition, _ = _item_registry()
    whole = f"Revenue rose {{{decomposition}:Sessions:size}} as sessions grew."

    assert "asked_item_not_first" not in {
        issue.code for issue in answer_issues(whole, scope, registry, question="Which device moved most?")
    }


def test_the_reading_asks_decide_what_the_first_sentence_gives_and_what_the_answer_covers():
    from investigation.models import Ask
    from investigation.validator import answer_issues

    scope, registry, decomposition, campaigns = _item_registry()

    def codes(answer, asks, yes_no=False):
        return {issue.code for issue in answer_issues(answer, scope, registry, asks=asks, yes_no=yes_no)}

    against = f"The order rate worked against the rise, taking {{{decomposition}:Order rate:size}}."
    sessions = f"Sessions added {{{decomposition}:Sessions:size}}."
    assert "asked_item_not_first" not in codes(against, (Ask("term", term="Order rate"),))
    assert "asked_item_not_first" in codes(sessions, (Ask("term", term="Order rate"),))
    assert "reason_not_first" not in codes(against, (Ask("term", term="Order rate"),))
    assert "asked_item_missing" in codes(against, (Ask("against"), Ask("term", term="Sessions")))
    assert "asked_item_missing" not in codes(f"{against}\n{sessions}", (Ask("against"), Ask("term", term="Sessions")))
    assert "yes_no_not_first" in codes(against, (Ask("against"),), yes_no=True)
    assert "yes_no_not_first" not in codes(f"No: {against[0].lower()}{against[1:]}", (Ask("against"),), yes_no=True)
    assert "asked_item_not_first" not in codes(f"The brand campaign fell ({{{campaigns}:brand}}).",
                                                (Ask("segment", dimension="Campaign"),))


def test_a_measure_named_in_an_ask_must_be_the_one_cited():
    from investigation.context import resolve_scope
    from investigation.models import Ask
    from investigation.validator import answer_issues

    scope = resolve_scope(QUESTION, revenue_basis="Gross")
    registry = EvidenceRegistry()
    products = registry.register("product_breakdown", scope, {"revenue_basis": "Gross", "total": 30.0, "products": [
        {"product": "Bear", "refunds": 20.0, "share": 2 / 3, "revenue": 100.0, "units": 5, "gross_margin": 60.0,
         "cohort_refund_rate": 0.02},
        {"product": "Panda", "refunds": 10.0, "share": 1 / 3, "revenue": 50.0, "units": 2, "gross_margin": 30.0,
         "cohort_refund_rate": 0.05},
    ]}).evidence_id
    asks = (Ask("product", measure="refunds"), Ask("product", measure="cohort_refund_rate"))

    def codes(answer):
        return {issue.code for issue in answer_issues(answer, scope, registry, asks=asks)}

    refunds = f"Bear has the most refund dollars, {{{products}:Bear}}."
    rate = f"Panda has the highest refund rate, {{{products}:Panda:cohort_refund_rate}}."
    assert "asked_item_missing" in codes(refunds)
    assert codes(f"{refunds}\n{rate}").isdisjoint({"asked_item_missing", "asked_item_not_first"})
    assert "asked_item_not_first" in codes(f"{rate}\n{refunds}")


def test_an_answer_that_fails_only_its_shape_checks_after_a_repair_is_kept_when_it_leads_with_a_figure(analytics_db):
    from investigation.models import Ask

    reading = ClassifyDecision("supported_investigation", revenue_basis="Gross", asks=(Ask("term", term="Order rate"),))
    shape_only = ("Revenue rose {EV-001:size}, and sessions added {EV-002:Sessions:size} while the order rate worked "
                  "against it.")
    result, client = _run(analytics_db, [reading, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, finish_with(shape_only),
                                         finish_with(shape_only)])

    assert "asked_item_not_first" in client.views[5].last_error
    assert "answer_kept" in _kinds(result) and "answer_by_code" not in _kinds(result)
    assert result.answer.startswith("Revenue rose")

    no_figure = "Revenue rose because sessions grew while the order rate worked against it {EV-001}."
    result, _ = _run(analytics_db, [reading, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, finish_with(no_figure),
                                    finish_with(no_figure)])
    assert "answer_kept" not in _kinds(result) and "answer_by_code" in _kinds(result)


def test_the_asks_add_the_calls_whose_rows_answer_them_first():
    from investigation.context import resolve_scope
    from investigation.models import Ask
    from investigation.orchestrator import _needed_calls

    compared = resolve_scope(QUESTION, revenue_basis="Gross")
    one_period = resolve_scope("Which product sold most in May 2014?", revenue_basis="Gross", asks_change=False)
    registry = EvidenceRegistry()

    def first(asks, scope=compared, asks_change=True):
        return _needed_calls("revenue", scope, registry, asks_change, asks)[0]

    assert first((Ask("segment", dimension="UTM source", measure="sessions_change"),)) == (
        "segment_breakdown", {"dimension": "UTM source"})
    assert first((Ask("segment", dimension="Campaign"),)) == ("segment_contributions", {"dimension": "Campaign"})
    assert first((Ask("product", measure="cohort_refund_rate"),)) == ("product_breakdown", {})
    assert first((Ask("funnel_step"),)) == ("funnel_steps", {})
    assert first((Ask("product"),), one_period, False) == ("product_breakdown", {})
    assert _needed_calls("revenue", one_period, registry, False, ()) == []


def test_the_reading_keeps_at_most_three_asks_and_drops_a_part_with_no_term():
    from investigation.models import Ask
    from investigation.providers import _ReadingOut, _to_decision

    ask = {"item": "term", "term": None, "dimension": None, "measure": None}
    reading = _to_decision(_ReadingOut.model_validate({
        "question_class": "supported_investigation", "yes_no": True,
        "asks": [ask, {**ask, "term": "Gross AOV"}, {**ask, "item": "against"}, {**ask, "item": "funnel_step"},
                 {**ask, "item": "product", "measure": "units"}],
    }))

    assert reading.asks == (Ask("term", term="Gross AOV"), Ask("against"), Ask("funnel_step"))
    assert reading.yes_no is True
    assert _to_decision(_ReadingOut.model_validate({"question_class": "supported_investigation"})).asks == ()


def test_a_sentence_that_says_no_row_fits_answers_the_ask_by_citing_the_breakdown():
    from investigation.models import Ask
    from investigation.validator import answer_issues

    scope, registry, _, campaigns = _item_registry()
    asks = (Ask("segment", dimension="Campaign"),)

    def codes(answer):
        return {issue.code for issue in answer_issues(answer, scope, registry, asks=asks)}

    assert "asked_item_not_first" not in codes(f"No campaign lost revenue in this view {{{campaigns}}}.")
    assert "asked_item_not_first" in codes(f"Campaigns moved in this view {{{campaigns}}}.")


def test_an_ordinary_question_with_if_and_had_is_not_read_as_what_if():
    from investigation.orchestrator import _COUNTERFACTUAL

    assert not _COUNTERFACTUAL.search("Why did revenue drop even if sessions had been growing?")
    assert not _COUNTERFACTUAL.search("Which source had the most sessions?")


@pytest.mark.parametrize("question", [
    "If the order rate had stayed at April's level, what would revenue have been?",
    "What would gross revenue have been without the new campaign?",
    "What if sessions had not grown?",
])
def test_a_what_if_question_is_refused_as_a_missing_method_even_when_read_as_answerable(analytics_db, question):
    result, client = _run(analytics_db, [CLASSIFY], question=question)

    assert (result.status, result.stop_reason, result.missing_kind) == ("refusal", "unsupported_capability", "method")
    assert result.refusal == ("This question needs a counterfactual (what-if) estimate, which the investigation tools "
                              "cannot do, so I cannot answer this question.")
    assert len(client.views) == 1


def test_a_missing_period_refusal_becomes_the_data_boundary_when_the_period_is_outside_the_data(analytics_db):
    coverage = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")
    april = DashboardContext("Website Funnel", DatePeriod.from_months("2012-04", "2012-04"), revenue_basis="Gross",
                             coverage=coverage)
    refusal = ClassifyDecision("unanswerable_from_data", "data", "comparison-period funnel data")

    result, _ = _run(analytics_db, [refusal], question="Did the funnel improve?", context=april)
    assert (result.status, result.stop_reason) == ("boundary", "comparison_before_coverage")
    assert result.sentences[0].startswith("Apr 2012 is the first complete month of data")

    ad_spend = ClassifyDecision("unanswerable_from_data", "data", "ad spend")
    result, _ = _run(analytics_db, [ad_spend], question="How much did we spend on ads?", context=april)
    assert result.status == "refusal"


def test_a_definition_reading_of_a_question_about_the_selected_control_still_stops():
    from investigation.orchestrator import _unapplied_control_asked

    page = _page_with("Billing path: /billing-2")
    assert _unapplied_control_asked("What is the Billing → Thank-you rate for this billing path?", page, True) == (
        "Billing path", "/billing-2")
    assert _unapplied_control_asked("What does billing path mean?", page, True) is None
    assert _unapplied_control_asked("What does billing path mean?", page) == ("Billing path", "/billing-2")


def test_a_measure_word_repeated_inside_a_funnel_step_reference_is_dropped():
    from investigation.facts import tidy_references

    scope = resolve_scope_for_tests()
    registry = EvidenceRegistry()
    steps = registry.register("funnel_steps", scope, {
        "total_current": 0.05, "total_comparison": 0.06,
        "steps": [{"transition": "Shipping → Billing", "current": 0.70, "comparison": 0.71}]}).evidence_id
    breakdown = registry.register("product_breakdown", scope, {"revenue_basis": "Gross", "total": 1.0, "products": [
        {"product": "Bear", "refunds": 1.0, "share": 1.0, "revenue": 5.0, "units": 1, "gross_margin": 2.0,
         "cohort_refund_rate": 0.1}]}).evidence_id

    assert tidy_references(f"Slipped from {{{steps}:Shipping → Billing:conversion:from}}.", registry) == (
        f"Slipped from {{{steps}:Shipping → Billing:from}}.")
    assert tidy_references(f"Bear: {{{breakdown}:Bear:revenue}}.", registry) == f"Bear: {{{breakdown}:Bear:revenue}}."
    assert tidy_references(f"{{{steps}:Nope:conversion:from}}", registry) == f"{{{steps}:Nope:conversion:from}}"


def resolve_scope_for_tests():
    from investigation.context import resolve_scope

    return resolve_scope(QUESTION, revenue_basis="Gross")


def test_a_partly_answerable_answer_does_not_open_with_yes_or_no():
    from investigation.orchestrator import _without_yes_or_no

    assert _without_yes_or_no("No: gross revenue rose by {EV-001:size}.\nMore.") == (
        "Gross revenue rose by {EV-001:size}.\nMore.")
    assert _without_yes_or_no("Yes — mobile fell {EV-003:mobile}.") == "Mobile fell {EV-003:mobile}."
    assert _without_yes_or_no("Nothing moved {EV-001}.") == "Nothing moved {EV-001}."


def test_a_missing_method_refusal_about_a_comparison_becomes_the_data_boundary(analytics_db):
    coverage = DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19")
    april = DashboardContext("Website Funnel", DatePeriod.from_months("2012-04", "2012-04"), revenue_basis="Gross",
                             coverage=coverage)
    refusal = ClassifyDecision("unsupported_capability", "method", "funnel comparison over time")

    result, _ = _run(analytics_db, [refusal], question="Did the funnel improve?", context=april)
    assert (result.status, result.stop_reason) == ("boundary", "comparison_before_coverage")

    forecast = ClassifyDecision("unsupported_capability", "method", "forecasting")
    result, _ = _run(analytics_db, [forecast], question="Forecast revenue for next quarter.", context=april)
    assert result.status == "refusal"


def test_an_item_with_two_sentences_is_split_into_two_items_instead_of_sent_back(analytics_db):
    two = ("Revenue rose {EV-001:size}, as sessions added {EV-002:Sessions:size}. The order rate offset part of it "
           "({EV-002:Order rate}).")
    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, finish_with(two)])

    assert result.status == "report" and "validation_rejected" not in _kinds(result)
    assert len(result.report.answer.splitlines()) == 2


def test_a_full_stop_in_a_label_or_an_abbreviation_does_not_split_a_sentence():
    from investigation.facts import one_sentence_per_item

    scope = resolve_scope_for_tests()
    registry = EvidenceRegistry()
    registry.register("product_refunds", scope, {"revenue_basis": "Net", "products": [
        {"product": "The Original Mr. Fuzzy", "current": 20.0, "comparison": 10.0}]})

    assert one_sentence_per_item("The Original Mr. Fuzzy rose {EV-001:The Original Mr. Fuzzy}.", registry).count("\n") == 0
    assert one_sentence_per_item("Mr. Fuzzy rose {EV-001:The Original Mr. Fuzzy}.", registry).count("\n") == 0
    assert one_sentence_per_item("It rose {EV-001}. It fell {EV-001}.", registry) == "It rose {EV-001}.\nIt fell {EV-001}."


def test_a_bare_reference_after_words_that_need_a_figure_is_sent_back():
    from investigation.validator import answer_issues

    scope, registry, decomposition, _ = _item_registry()

    def codes(answer):
        return {issue.code for issue in answer_issues(answer, scope, registry)}

    assert "value_missing" in codes(f"Revenue was {{{decomposition}}}, and sessions rose.")
    assert "value_missing" in codes(f"Sessions rose by {{{decomposition}}}.")
    assert "value_missing" not in codes(f"Sessions added {{{decomposition}:Sessions:size}} {{{decomposition}}}.")
    assert "value_missing" not in codes(f"Sessions drove the rise {{{decomposition}}}.")


def test_a_refusal_of_a_comparison_the_question_names_becomes_an_investigation(analytics_db):
    june = DashboardContext("Executive Overview", DatePeriod.from_months("2014-05", "2014-05"),
                            DatePeriod.from_months("2014-04", "2014-04"), "Previous period", FilterSpec(), "Revenue",
                            "Gross", coverage=DataCoverage("2012-04", "2015-02", "2012-03-19", "2015-03-19"))
    refusal = ClassifyDecision("unsupported_capability", "method", "arbitrary period comparison to April 2014")

    result, _ = _run(analytics_db, [refusal, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, GOOD_FINISH],
                     question="How did this month compare with April 2014?", context=june)
    assert result.status == "report"
    assert result.report.scope.comparison_period == DatePeriod.from_months("2014-04", "2014-04")

    forecast = ClassifyDecision("unsupported_capability", "method", "forecasting next month")
    result, _ = _run(analytics_db, [forecast], question="Forecast next month's revenue.", context=june)
    assert result.status == "refusal"


def test_a_partly_answerable_answer_that_repeats_the_limit_is_sent_back_once():
    from investigation.validator import answer_issues

    scope, registry, decomposition, _ = _item_registry()
    fact = f"Sessions added {{{decomposition}:Sessions:size}}."
    limit = f"Sessions added {{{decomposition}:Sessions:size}}, but the data cannot show that this caused the rise."

    assert "limit_in_answer" not in {i.code for i in answer_issues(fact, scope, registry, partial=True)}
    assert "limit_in_answer" in {i.code for i in answer_issues(limit, scope, registry, partial=True)}
    assert "limit_in_answer" not in {i.code for i in answer_issues(limit, scope, registry)}


def test_a_partly_answerable_yes_or_no_question_keeps_its_no(analytics_db):
    """A partly answerable yes-or-no question keeps its "No" after the opening on what can and cannot be answered."""
    asked = replace(PARTIAL, yes_no=True)
    answer = ("No: revenue changed {EV-001:change}, as sessions added {EV-002:Sessions:size}, partly offset by the order "
              "rate ({EV-002:Order rate}).")
    result, _ = _run(analytics_db, [asked, SUMMARY, DECOMPOSITION, finish_with(answer)],
                     question="Does the data prove that cutting ad spend caused the change from April 2014 to May 2014?")

    assert result.status == "report", result.issues
    assert result.answer.startswith("I can show how gross revenue changed, but not whether cutting ad spend caused the "
                                    "drop. No: revenue changed")


def test_code_adds_the_full_stop_an_unknown_sentence_lacks(analytics_db):
    sloppy = FinishDecision(
        (Claim("The dataset has no ad-spend data", "unknown"),), "supported_conclusion", ANSWER)
    result, client = _run(analytics_db, [CLASSIFY, SUMMARY, DECOMPOSITION, SEGMENT_BATCH, sloppy])

    assert result.status == "report", result.issues
    assert "validation_rejected" not in _kinds(result)
    assert [claim.text for claim in result.report.claims if claim.level == "unknown"] == [
        "The dataset has no ad-spend data."]
