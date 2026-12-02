"""Example replays: recorded runs of the agent, replayed through the same pipeline as a live run without a model call.

`examples.json` (written by `evaluation/build_examples.py`) holds, for each example, the dashboard settings its
evaluation case was asked with and the model's recorded decisions for each turn. Replaying them recomputes the tools,
checks and answer, so someone without an API key can see what the agent does on each page.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from dashboard.filters import comparison_period
from dashboard.models import DatePeriod, FilterSpec
from investigation import Budgets, EvidenceRegistry, InvestigationResult, InvestigationTools, investigate
from investigation.context import data_coverage
from investigation.models import Claim, DashboardContext
from investigation.orchestrator import PreviousTurn
from investigation.providers import (
    ClassifyDecision,
    Decision,
    FinishDecision,
    LookupDecision,
    ScriptedClient,
    ToolBatch,
    ToolDecision,
)

EXAMPLES_PATH = Path(__file__).with_name("examples.json")
# Dashboard filter controls and the FilterSpec field each one sets.
FILTER_CONTROLS = (
    ("traffic_sources", "global_source"),
    ("campaigns", "global_campaign"),
    ("devices", "global_device"),
    ("session_types", "global_session_type"),
)


@cache
def load_examples() -> tuple[dict, ...]:
    """Every example in `examples.json`, read once and cached; empty when the file does not exist."""
    return tuple(json.loads(EXAMPLES_PATH.read_text())) if EXAMPLES_PATH.exists() else ()


def examples_for(page: str) -> list[dict]:
    """The examples asked on the given dashboard page, in the order `examples.json` lists them."""
    return [example for example in load_examples() if example["page"] == page]


def _decision(step: dict) -> Decision:
    kind = step["type"]
    if kind == "classify":
        return ClassifyDecision(
            step["question_class"],
            step.get("missing_kind"),
            step.get("missing_item"),
            step.get("focus"),
            step.get("answerable_part") or "",
            step.get("unanswerable_part") or "",
            step.get("thought") or "",
            True if step.get("asks_change") is None else step["asks_change"],
            step.get("revenue_basis"),
        )
    if kind == "lookup":
        return LookupDecision(tuple(step["topics"]))
    if kind == "tools":
        calls = tuple(ToolDecision(tool, arguments, step["thought"]) for tool, arguments in step["calls"])
        return calls[0] if len(calls) == 1 else ToolBatch(calls, step["thought"])
    claims = (Claim(step["unknown"], "unknown"),) if step.get("unknown") else ()
    return FinishDecision(claims, step["stop_reason"], step["answer"])


def example_context(example: dict, page: str, coverage) -> DashboardContext:
    """The dashboard state the example was asked from, shown on the page the viewer is on."""
    settings = example["settings"]
    if settings is None:
        return DashboardContext(page=page, current_period=None, coverage=coverage)
    current = DatePeriod.from_months(*settings["current"])
    return DashboardContext(
        page=page,
        current_period=current,
        comparison_period=comparison_period(current, settings["compare"]),
        comparison_mode=settings["compare"],
        filters=FilterSpec(**{field: tuple(values) for field, values in settings["filters"].items()}),
        revenue_basis=settings["basis"],
        coverage=coverage,
    )


# The recorded runs allowed one repair of the answer; a replay keeps that budget so it stops where the run did.
RECORDED_REPAIRS = 1


def replay(example: dict, page: str, path: str | Path, metadata) -> list[tuple[str, InvestigationResult, DashboardContext]]:
    """Each turn of the example, replayed in order; a second turn is a follow-up to the first."""
    context = example_context(example, page, data_coverage(metadata))
    turns, previous = [], None
    for turn in example["turns"]:
        client = ScriptedClient([_decision(step) for step in turn["decisions"]])
        client.name = "example replay (recorded gpt-5.4-mini run)"
        tools = InvestigationTools(path, EvidenceRegistry())
        result = investigate(turn["question"], tools, client, context=context, previous=previous,
                             budgets=Budgets(max_repairs=RECORDED_REPAIRS))
        turns.append((turn["question"], result, context))
        previous = PreviousTurn(turn["question"], result)
    return turns


def control_state(example: dict) -> dict[str, object]:
    """Session-state values that set the dashboard's period, comparison, basis and filters to the example's own."""
    settings = example["settings"]
    if settings is None:
        return {}
    state: dict[str, object] = {
        "global_date_window__value": "Custom",
        "global_custom_start__value": settings["current"][0],
        "global_custom_end__value": settings["current"][1],
        "global_compare__value": settings["compare"],
        "overview_basis__value": settings["basis"],
    }
    for field, control in FILTER_CONTROLS:
        chosen = tuple(settings["filters"].get(field, ()))
        state[f"{control}__selected"] = chosen
        state[f"{control}__all"] = not chosen
    return state
