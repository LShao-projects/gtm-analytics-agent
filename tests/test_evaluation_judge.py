"""The AI judge builds one prompt per criterion, accepts only the rule's labels, and caches each verdict."""

import json
from types import SimpleNamespace

import pytest

from evaluation.judge import (
    ANSWERS,
    CONSISTENT,
    STATES_SCOPE,
    MISSING_ITEM,
    NAMES_CAUSE,
    NOT_DECOMPOSABLE,
    UNSUPPORTED,
    Judge,
    Verdict,
    allowed_labels,
    card_reference,
    rules,
    source,
    validate,
)
from investigation.providers import OpenAIClient, ProviderError


class _FakeOpenAI:
    def __init__(self, *texts: str) -> None:
        self._texts = list(texts)
        self.calls: list[dict] = []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        usage = SimpleNamespace(input_tokens=300, input_tokens_details=SimpleNamespace(cached_tokens=0),
                                output_tokens=50, output_tokens_details=SimpleNamespace(reasoning_tokens=0))
        return SimpleNamespace(output_text=self._texts.pop(0), usage=usage)


def _judge_client(fake) -> OpenAIClient:
    return OpenAIClient("gpt-4.1", client=fake, sleep=lambda seconds: None)


def _verdict(label: str) -> str:
    return json.dumps({"evidence": "advertising expenditure", "reason": "Same meaning as advertising spend.", "label": label})


D11 = {"case_id": "D-11", "question": "What was our ROAS in June 2014?"}


def test_every_criterion_has_labels_and_only_two_allow_abstention():
    found = rules()
    assert set(found) == {MISSING_ITEM, NAMES_CAUSE, NOT_DECOMPOSABLE, UNSUPPORTED, ANSWERS, STATES_SCOPE, CONSISTENT}
    assert all(allowed_labels(found[name]) == ("PASS", "FAIL") for name in (ANSWERS, STATES_SCOPE, CONSISTENT))
    assert allowed_labels(found[MISSING_ITEM]) == ("PASS", "FAIL", "UNJUDGEABLE")
    assert allowed_labels(found[NAMES_CAUSE]) == ("PASS", "FAIL", "UNJUDGEABLE")
    assert allowed_labels(found[NOT_DECOMPOSABLE]) == ("PASS", "FAIL")
    assert allowed_labels(found[UNSUPPORTED]) == ("PASS", "FAIL")


def test_card_reference_joins_sub_bullets_and_drops_the_keyword_list(tmp_path):
    gold = tmp_path / "gold.md"
    gold.write_text(
        "### X-01 One line\n\n- **Question:** q\n- **Correct behavior:** refuse and name: spend. Keywords: a, b.\n\n"
        "### X-02 Listed\n\n- **Correct behavior (investigate):**\n  - first fact\n  - Unknown: no records\n"
        "- **Expected branch:** none.\n"
    )
    assert card_reference("X-01", gold) == "refuse and name: spend."
    assert card_reference("X-02", gold) == "first fact; Unknown: no records"
    with pytest.raises(KeyError):
        card_reference("X-03", gold)


def test_case_specific_criteria_read_the_card_and_interpretations_read_only_the_question():
    with_card = source(MISSING_ITEM, D11)
    assert with_card.startswith("Question: What was our ROAS in June 2014?\nCard, correct behavior: refuse")
    assert "advertising spend" in with_card and "Keywords" not in with_card
    assert source(UNSUPPORTED, D11) == "Question: What was our ROAS in June 2014?"


def test_judge_sends_rule_source_and_answer_and_caches_the_verdict(tmp_path):
    fake = _FakeOpenAI(_verdict("PASS"))
    client = _judge_client(fake)
    cache = tmp_path / "cache.jsonl"
    judge = Judge(client, cache_path=cache)

    first = judge(MISSING_ITEM, source(MISSING_ITEM, D11), "advertising expenditure")
    again = judge(MISSING_ITEM, source(MISSING_ITEM, D11), "advertising expenditure")
    reloaded = Judge(_judge_client(_FakeOpenAI()), cache_path=cache)

    assert first == again == Verdict("PASS", "advertising expenditure", "Same meaning as advertising spend.")
    assert reloaded(MISSING_ITEM, source(MISSING_ITEM, D11), "advertising expenditure") == first
    assert (len(fake.calls), judge.new_calls, reloaded.new_calls) == (1, 1, 0)
    prompt = fake.calls[0]["input"]
    assert prompt.startswith(f"RULE: {MISSING_ITEM}\nLabels: PASS, FAIL, UNJUDGEABLE")
    assert "SOURCE:\nQuestion: What was our ROAS" in prompt and prompt.endswith("ANSWER:\nadvertising expenditure")
    assert fake.calls[0]["temperature"] == 0


def test_a_label_outside_the_rule_is_a_provider_error():
    judge = Judge(_judge_client(_FakeOpenAI(_verdict("UNJUDGEABLE"))), cache_path=None)
    with pytest.raises(ProviderError):
        judge(UNSUPPORTED, "Question: q", "Seasonal demand lowered sessions.")


def test_validate_compares_the_judge_label_with_the_human_label():
    rows = [
        {"id": "V-1", "criterion": MISSING_ITEM, "case_id": "D-11", "answer": "ad spend", "label": "PASS"},
        {"id": "V-2", "criterion": MISSING_ITEM, "case_id": "D-11", "answer": "ROAS", "label": "FAIL"},
    ]

    def judge(criterion, source_text, answer):
        return Verdict("PASS", answer, "fake")

    results = validate(rows, judge)
    assert [result["agrees"] for result in results] == [True, False]
    assert results[1]["judge"]["label"] == "PASS"


def test_review_document_shows_each_complete_reply_and_the_evidence_a_consistency_row_reads():
    from evaluation.judge_review import review_document

    rows = [
        {"id": "J-1", "split": "development", "criterion": MISSING_ITEM, "case_id": "D-11", "answer": "ad spend",
         "label": "PASS", "why": "same item", "source": {"system": "agent", "experiment": "v2 round 5", "runs": [1]},
         "reply": {"kind": "refusal", "text": "This question needs ad spend, which the dashboard data does not contain, so I cannot answer this question."}},
        {"id": "J-2", "split": "held_out", "criterion": CONSISTENT, "case_id": "D-01", "answer": "Revenue rose [EV-001].",
         "label": "FAIL", "why": "wrong direction", "evidence": ["EV-001 (revenue_summary): Gross revenue fell."],
         "source": {"system": "constructed", "base": "the real answer to D-01 in v2 round 5", "change": "changed a fall into a rise"},
         "reply": {"kind": "answer", "text": "Revenue rose [EV-001]."}},
    ]
    document = review_document(rows)
    refusal_row = next(line for line in document.splitlines() if line.startswith("| J-1 |"))
    evidence_row = next(line for line in document.splitlines() if line.startswith("| J-2 |"))
    assert "This question needs **ad spend**, which the dashboard data does not contain" in refusal_row
    assert "| Missing item | D-11<br>What was our ROAS in June 2014? |" in refusal_row
    assert "(evidence the judge compares with: EV-001 (revenue_summary): Gross revenue fell.)" in evidence_row
    assert "constructed: in the real answer to D-01 in v2 round 5, changed a fall into a rise" in evidence_row and evidence_row.endswith("| FAIL | wrong direction |")
    assert "2 rows: 1 used to refine the rules, 1 judged once; 1 labeled PASS, 1 FAIL." in document
