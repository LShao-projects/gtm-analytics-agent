"""Provider-neutral model interface plus a scripted model and an OpenAI client."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Literal, Optional, Protocol

from pydantic import BaseModel

from investigation.facts import BREAKDOWN_FIELDS, SUMMARY_MEASURES
from investigation.models import Ask, Claim
from investigation.prompts import build_prompt, system_rules
from investigation.calculate import CALCULATION_UNITS
from investigation.tools import CALCULATE, SUPPORTED_SEGMENT_DIMENSIONS, TOOL_NAMES


class ProviderError(RuntimeError):
    """The model could not produce a usable decision."""


@dataclass(frozen=True)
class ModelView:
    """Everything a model may see when it chooses the next step."""

    phase: Literal["classify", "investigate", "define"]
    question: str
    scope_summary: str
    evidence: tuple[str, ...]
    tools_left: int
    last_error: str | None
    topics: tuple[str, ...] = ()
    previous: str = ""
    reading: str = ""


FOCUSES = ("revenue", "order_rate", "sessions", "aov", "refunds")
# The parts of a revenue change a question may ask about, and the measures an ask may name: a breakdown row's field
# or a revenue_summary measure.
ASK_TERMS = ("Sessions", "Order rate", "Gross AOV", "Recorded-refund impact")
ASK_MEASURES = tuple(sorted({name for _, _, _, fields in BREAKDOWN_FIELDS.values() for name in fields}
                            | set(SUMMARY_MEASURES)))
MAX_ASKS = 3


@dataclass(frozen=True)
class ClassifyDecision:
    """The model's reading of the question: its class, the measure it asks about, and what can and cannot be answered."""

    question_class: str
    missing_kind: str | None = None
    missing_item: str | None = None
    focus: str | None = None
    answerable_part: str = ""
    unanswerable_part: str = ""
    thought: str = ""
    asks_change: bool = True
    revenue_basis: str | None = None
    # What the question asks for, in order (at most MAX_ASKS); empty when the reading lists none.
    asks: tuple[Ask, ...] = ()
    # Whether the question asks yes or no, so the answer starts with Yes or No.
    yes_no: bool = False


@dataclass(frozen=True)
class ToolDecision:
    """One tool call the model chose: the tool, its arguments and the thought behind it."""

    tool: str
    arguments: dict[str, object] = field(default_factory=dict)
    thought: str = ""


@dataclass(frozen=True)
class ToolBatch:
    """Several tool calls chosen in one step; they run in order before the next step."""

    calls: tuple[ToolDecision, ...]
    thought: str = ""


@dataclass(frozen=True)
class FinishDecision:
    """A finished investigation: the model's unknown claims, its stop reason and its answer, one sentence per line.

    Code records the facts behind the answer from the evidence, so claims from a model carry only text."""

    claims: tuple[Claim, ...]
    stop_reason: str
    answer: str = ""
    thought: str = ""
    # What the question asks for that no evidence value or calculation from the evidence gives, named without figures.
    not_available: str = ""


@dataclass(frozen=True)
class LookupDecision:
    """The define step's choice: the Data Guide labels whose definitions answer the question."""

    topics: tuple[str, ...]


Decision = ClassifyDecision | ToolDecision | ToolBatch | FinishDecision | LookupDecision


class ModelClient(Protocol):
    """The model interface the orchestrator calls: a name that identifies the model, and a decision for each step."""

    name: str

    def decide(self, view: ModelView) -> Decision:
        """The decision for the step `view` describes: a reading, tool calls, a finished answer or Data Guide labels."""
        ...


class ScriptedClient:
    """Replays a fixed list of decisions; used to test control flow without a model."""

    name = "scripted"

    def __init__(self, decisions: list[Decision | Exception]) -> None:
        self._decisions = list(decisions)
        self.views: list[ModelView] = []

    def decide(self, view: ModelView) -> Decision:
        """Record the view and return the next scripted decision; a scripted exception is raised instead."""
        self.views.append(view)
        if not self._decisions:
            raise ProviderError("The scripted model has no decisions left")
        decision = self._decisions.pop(0)
        if isinstance(decision, Exception):
            raise decision
        return decision


class _ReadingOut(BaseModel):
    """The classify step: how the model reads the question."""

    thought: str = ""
    question_class: Literal[
        "metric_definition",
        "supported_investigation",
        "partially_answerable",
        "unsupported_capability",
        "unanswerable_from_data",
    ]
    focus: Optional[Literal["revenue", "order_rate", "sessions", "aov", "refunds"]] = None
    asks_change: Optional[bool] = None
    revenue_basis: Optional[Literal["Gross", "Net", "both", "not_stated"]] = None
    answerable_part: Optional[str] = None
    unanswerable_part: Optional[str] = None
    missing_kind: Optional[Literal["data", "method"]] = None
    missing_item: Optional[str] = None
    asks: list[_AskOut] = []
    yes_no: Optional[bool] = None


class _AskOut(BaseModel):
    """One thing the question asks for."""

    item: Literal["change", "term", "against", "segment", "funnel_step", "product"]
    term: Optional[Literal[ASK_TERMS]] = None  # type: ignore[valid-type]
    dimension: Optional[Literal[SUPPORTED_SEGMENT_DIMENSIONS]] = None  # type: ignore[valid-type]
    measure: Optional[Literal[ASK_MEASURES]] = None  # type: ignore[valid-type]


class _CallOut(BaseModel):
    tool: Literal[TOOL_NAMES]  # type: ignore[valid-type]
    dimension: Optional[Literal[SUPPORTED_SEGMENT_DIMENSIONS]] = None  # type: ignore[valid-type]
    # calculate only: what the result is, the formula over evidence references, and how the result is shown.
    label: Optional[str] = None
    expression: Optional[str] = None
    unit: Optional[Literal[CALCULATION_UNITS]] = None  # type: ignore[valid-type]


class _StepOut(BaseModel):
    """An investigate step: the tool calls to run next, or the finished answer."""

    thought: str = ""
    action: Literal["call_tools", "finish"]
    calls: list[_CallOut] = []
    stop_reason: Optional[Literal["supported_conclusion", "minimum_sufficient_answer", "data_boundary"]] = None
    answer: list[str] = []
    unknown: str = ""
    not_available: str = ""


class _LookupOut(BaseModel):
    """The define step: Data Guide labels that answer the question."""

    topics: list[str] = []


PHASE_SCHEMAS: dict[str, type[BaseModel]] = {"classify": _ReadingOut, "investigate": _StepOut, "define": _LookupOut}


def _decide(client, view: ModelView) -> Decision:
    """Ask `client` for the step `view` needs, with the schema and instructions of that phase only."""
    step = client.generate(build_prompt(view), PHASE_SCHEMAS[view.phase], system_instruction=system_rules(view.phase))
    return _to_decision(step)


def _strict_schema(schema: type[BaseModel]) -> dict:
    """`schema` as an OpenAI strict JSON schema: every field required, no extra fields, no defaults."""
    from openai.lib._pydantic import to_strict_json_schema

    def strip(node):
        """A copy of `node` without default or title keywords at any depth; names under properties and $defs stay."""
        if isinstance(node, dict):
            return {
                key: ({name: strip(field) for name, field in value.items()} if key in ("properties", "$defs") else strip(value))
                for key, value in node.items()
                if key not in ("default", "title")
            }
        if isinstance(node, list):
            return [strip(item) for item in node]
        return node

    return strip(to_strict_json_schema(schema))


class OpenAIClient:
    """An OpenAI model through the Responses API with a strict JSON schema; the key comes from OPENAI_API_KEY."""

    def __init__(
        self,
        model: str = "gpt-5.4-mini-2026-03-17",
        *,
        client: object | None = None,
        min_interval: float = 0.25,
        sleep=time.sleep,
        clock=time.monotonic,
    ) -> None:
        if client is None:
            from openai import OpenAI

            client = OpenAI()
        self._client = client
        self.model = model
        self.name = f"openai:{model}"
        self.min_interval = min_interval
        self._sleep, self._clock, self._last_call = sleep, clock, None
        self.calls = 0
        self.input_tokens = 0
        self.cached_input_tokens = 0
        self.output_tokens = 0
        self.thinking_tokens = 0
        self.usage_missing = False
        self.extra_outputs = 0

    def _first_object(self, text: str) -> object:
        """The first JSON object in `text`. The model sometimes writes later steps after it; those are counted, not run."""
        found, end = json.JSONDecoder().raw_decode(text.lstrip())
        if text.lstrip()[end:].strip():
            self.extra_outputs += 1
        return found

    @property
    def reasons(self) -> bool:
        """Reasoning models take an effort level instead of a temperature."""
        return self.model.startswith(("gpt-5", "o"))

    def decide(self, view: ModelView) -> Decision:
        """Ask the model for the step `view` describes and return its decision."""
        return _decide(self, view)

    def generate(self, contents: str, schema: type[BaseModel], *, system_instruction: str) -> BaseModel:
        """One JSON response validated against `schema`, with token usage counted and calls spaced out."""
        if self._last_call is not None:
            wait = self.min_interval - (self._clock() - self._last_call)
            if wait > 0:
                self._sleep(wait)
        sampling = {"reasoning": {"effort": "low"}} if self.reasons else {"temperature": 0}
        try:
            response = self._client.responses.create(
                model=self.model,
                instructions=system_instruction,
                input=contents,
                text={"format": {"type": "json_schema", "name": schema.__name__.strip("_"),
                                 "schema": _strict_schema(schema), "strict": True}},
                max_output_tokens=8192,
                store=False,
                **sampling,
            )
            self._last_call = self._clock()
            self.calls += 1
            usage = getattr(response, "usage", None)
            if usage is None:
                self.usage_missing = True
            else:
                output = usage.output_tokens or 0
                reasoning = getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", None) or 0
                self.input_tokens += usage.input_tokens or 0
                self.cached_input_tokens += getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None) or 0
                self.output_tokens += output - reasoning
                self.thinking_tokens += reasoning
            return schema.model_validate(self._first_object(response.output_text))
        except Exception as error:
            self._last_call = self._clock()
            raise ProviderError(f"{type(error).__name__}: {str(error)[:300]}") from error


def _asks(asks: list) -> tuple[Ask, ...]:
    """The reading's asks, at most MAX_ASKS; a part of the change that names no term is dropped, since no row answers it."""
    read = [Ask(ask.item, ask.term, ask.dimension, ask.measure) for ask in asks]
    return tuple(ask for ask in read if ask.item != "term" or ask.term)[:MAX_ASKS]


def _to_decision(step: BaseModel) -> Decision:
    if isinstance(step, _ReadingOut):
        return ClassifyDecision(
            step.question_class,
            step.missing_kind,
            step.missing_item,
            step.focus,
            step.answerable_part or "",
            step.unanswerable_part or "",
            step.thought,
            True if step.asks_change is None else step.asks_change,
            None if step.revenue_basis == "not_stated" else step.revenue_basis,
            _asks(step.asks),
            bool(step.yes_no),
        )
    if isinstance(step, _LookupOut):
        return LookupDecision(tuple(step.topics))
    assert isinstance(step, _StepOut)
    if step.action == "call_tools":
        calls = tuple(ToolDecision(call.tool, _arguments(call), step.thought) for call in step.calls)
        return calls[0] if len(calls) == 1 else ToolBatch(calls, step.thought)
    claims = (Claim(step.unknown.strip(), "unknown"),) if step.unknown.strip() else ()
    answer = "\n".join(sentence.strip() for sentence in step.answer if sentence.strip())
    return FinishDecision(claims, step.stop_reason or "", answer, step.thought, step.not_available.strip())


def _arguments(call: _CallOut) -> dict[str, object]:
    """A tool call's arguments: a dimension for the segment tools, the formula, its label and unit for calculate."""
    if call.tool == CALCULATE:
        return {"expression": call.expression or "", "label": call.label or "", "unit": call.unit or ""}
    return {"dimension": call.dimension} if call.dimension else {}
