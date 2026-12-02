"""The OpenAI client on a fake API: strict-schema step parsing, token counts, call spacing, errors and judge calls."""

import json
from types import SimpleNamespace

import pytest

from evaluation.judge import MISSING_ITEM, UNSUPPORTED, Judge, Verdict
from investigation.models import Claim
from investigation.providers import (
    ClassifyDecision,
    FinishDecision,
    LookupDecision,
    ModelView,
    OpenAIClient,
    ProviderError,
    ToolBatch,
    ToolDecision,
)

QUESTION = "Why did revenue change in June 2014?"
VIEW = ModelView("investigate", QUESTION, "scope", ("EV-001 (revenue_summary): x",), 5, None)
READ_VIEW = ModelView("classify", QUESTION, "", (), 8, None)


class _FakeOpenAI:
    def __init__(self, *texts, usage="default"):
        self._texts = list(texts)
        self._usage = usage
        self.calls: list[dict] = []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        usage = self._usage
        if usage == "default":
            usage = SimpleNamespace(
                input_tokens=100,
                input_tokens_details=SimpleNamespace(cached_tokens=40),
                output_tokens=30,
                output_tokens_details=SimpleNamespace(reasoning_tokens=12),
            )
        return SimpleNamespace(output_text=self._texts.pop(0), usage=usage)


class _Clock:
    def __init__(self):
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def _client(*texts, model="gpt-5.4-mini-2026-03-17", **kwargs):
    fake = _FakeOpenAI(*texts, **kwargs)
    clock = _Clock()
    return OpenAIClient(model, client=fake, sleep=clock.sleep, clock=clock), fake, clock


def test_openai_client_parses_each_kind_of_step_with_a_strict_schema():
    client, fake, _ = _client(
        '{"question_class":"unsupported_capability","missing_kind":"method","missing_item":"significance testing",'
        '"asks_change":false,"revenue_basis":"not_stated"}',
        '{"action":"call_tools","calls":[{"tool":"segment_contributions","dimension":"Device"}]}',
        '{"action":"finish","stop_reason":"supported_conclusion","answer":["First.","Second."],'
        '"unknown":"The data cannot show why."}',
    )

    classify = client.decide(READ_VIEW)
    tool, finish = client.decide(VIEW), client.decide(VIEW)

    assert classify == ClassifyDecision("unsupported_capability", "method", "significance testing", asks_change=False)
    assert tool == ToolDecision("segment_contributions", {"dimension": "Device"})
    assert finish == FinishDecision(
        (Claim("The data cannot show why.", "unknown"),), "supported_conclusion", "First.\nSecond."
    )
    assert set(fake.calls[0]["text"]["format"]["schema"]["properties"]) >= {"question_class", "revenue_basis"}
    assert "calls" not in fake.calls[0]["text"]["format"]["schema"]["properties"]
    assert "Work step by step" not in fake.calls[0]["instructions"]
    sent = fake.calls[1]
    schema = sent["text"]["format"]
    assert schema["strict"] is True and schema["schema"]["additionalProperties"] is False
    assert set(schema["schema"]["required"]) == set(schema["schema"]["properties"])
    assert "default" not in json.dumps(schema["schema"])
    assert QUESTION in sent["input"] and sent["store"] is False
    assert sent["reasoning"] == {"effort": "low"} and "temperature" not in sent


def test_openai_client_counts_reasoning_apart_from_answer_tokens():
    client, _, _ = _client('{"action":"call_tools","calls":[{"tool":"revenue_summary"}]}')

    client.decide(VIEW)

    assert (client.calls, client.input_tokens, client.cached_input_tokens) == (1, 100, 40)
    assert (client.output_tokens, client.thinking_tokens, client.usage_missing) == (18, 12, False)
    assert client.name == "openai:gpt-5.4-mini-2026-03-17"


def test_openai_client_flags_missing_usage_instead_of_pretending_it_is_zero():
    client, _, _ = _client('{"action":"call_tools","calls":[{"tool":"revenue_summary"}]}', usage=None)

    client.decide(VIEW)

    assert client.usage_missing is True


def test_openai_client_spaces_calls_by_the_minimum_interval():
    client, _, clock = _client(*['{"action":"call_tools","calls":[{"tool":"revenue_summary"}]}'] * 3)
    client.min_interval = 1.0

    client.decide(VIEW)
    clock.now += 0.25
    client.decide(VIEW)
    clock.now += 5
    client.decide(VIEW)

    assert clock.slept == [pytest.approx(0.75)]


def test_openai_client_reports_unusable_output_as_provider_error():
    client, _, _ = _client("not json")
    with pytest.raises(ProviderError):
        client.decide(VIEW)


def test_a_non_reasoning_judge_model_samples_at_temperature_zero(tmp_path):
    verdict = json.dumps({"evidence": "advertising expenditure", "reason": "Same meaning.", "label": "PASS"})
    client, fake, _ = _client(verdict, model="gpt-4.1")

    found = Judge(client, cache_path=tmp_path / "cache.jsonl")(MISSING_ITEM, "Question: q", "advertising expenditure")

    assert found == Verdict("PASS", "advertising expenditure", "Same meaning.")
    assert fake.calls[0]["temperature"] == 0 and "reasoning" not in fake.calls[0]
    assert fake.calls[0]["text"]["format"]["schema"]["properties"]["label"]["enum"] == ["PASS", "FAIL", "UNJUDGEABLE"]


def test_an_openai_judge_label_outside_the_rule_is_a_provider_error():
    verdict = json.dumps({"evidence": "x", "reason": "y", "label": "UNJUDGEABLE"})
    client, _, _ = _client(verdict, model="gpt-4.1")
    with pytest.raises(ProviderError):
        Judge(client, cache_path=None)(UNSUPPORTED, "Question: q", "Seasonal demand lowered sessions.")


def test_openai_client_runs_only_the_first_step_when_the_model_writes_several():
    client, _, _ = _client(
        '{"action":"call_tools","calls":[{"tool":"revenue_decomposition"}]}'
        '{"action":"finish","stop_reason":"supported_conclusion","unknown":""}'
    )

    assert client.decide(VIEW) == ToolDecision("revenue_decomposition", {})
    assert client.extra_outputs == 1


def test_openai_client_reads_several_calls_in_one_step_and_a_lookup():
    client, fake, _ = _client(
        '{"action":"call_tools","thought":"Both are needed.","calls":[{"tool":"revenue_summary"},'
        '{"tool":"revenue_decomposition"}]}',
        '{"topics":["Executive Overview / Revenue"]}',
    )

    batch = client.decide(VIEW)
    lookup = client.decide(ModelView("define", QUESTION, "Current page: unknown", (), 0, None, ("Executive Overview / Revenue",)))

    assert batch == ToolBatch(
        (ToolDecision("revenue_summary", {}, "Both are needed."), ToolDecision("revenue_decomposition", {}, "Both are needed.")),
        "Both are needed.",
    )
    assert lookup == LookupDecision(("Executive Overview / Revenue",))
    assert fake.calls[0]["text"]["format"]["name"] == "StepOut" and fake.calls[1]["text"]["format"]["name"] == "LookupOut"
    assert "Work step by step" in fake.calls[0]["instructions"]
    assert "Work step by step" not in fake.calls[1]["instructions"]
