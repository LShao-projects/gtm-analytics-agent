"""Fixed-query baseline: the agent's tools, scope rules, fact templates and validator, without an LLM.

Keyword rules route the question. An investigation always makes the same tool calls and reports
the same claim kinds, plus a contribution for each contributor an evidence line flags as moving
against the change. It writes no answer of its own, so code writes it from the validated claims, the same way it
does when the agent's answer fails its checks. The class plugs into `investigation.orchestrator.investigate` as a
model client, so the only difference from the agent is who reads the question, chooses tools and writes the answer.
"""

from __future__ import annotations

import re

from investigation.facts import UNAVAILABLE_DECOMPOSITION
from investigation.models import Claim
from investigation.providers import (
    ClassifyDecision,
    Decision,
    FinishDecision,
    LookupDecision,
    ModelView,
    ToolDecision,
)
from investigation.orchestrator import Budgets

DIMENSIONS = ("Traffic source", "UTM source", "Campaign", "Device", "Session type")
UNSUPPORTED_WORDS = ("significan", "forecast", "predict", "a/b test", "poem", "write a", "essay")
UNANSWERABLE_WORDS = ("roas", "ad spend", "spend", "budget", "promotion", "competitor", "redesign", "advertis")
DEFINITION_WORDS = (
    "what is",
    "what's",
    "what does",
    "mean",
    "definition",
    "defined",
    "how is",
    "calculated",
    "different from",
    "difference between",
)
DATA_WORDS = (
    "revenue",
    "sales",
    "order",
    "session",
    "conversion",
    "traffic",
    "campaign",
    "product",
    "refund",
    "aov",
    "funnel",
    "device",
)
UNKNOWN_TEXT = (
    "The dataset has no ad spend, promotion or site-change records, "
    "so why this change happened is unknown."
)
BASELINE_BUDGETS = Budgets(max_tool_calls=12, max_iterations=20)
_EVIDENCE_LINE = re.compile(r"^(\S+) \((\w+)(?:, ([^)]+))?\)")
FOCUS_WORDS = (
    ("order_rate", ("order rate", "conversion")),
    ("refunds", ("refund",)),
    ("aov", ("aov", "order value")),
    ("sessions", ("session", "traffic", "visit")),
)
# The baseline reads scope by keywords too: whether the question asks about a change, and the revenue basis it names.
# The \u escapes are the Chinese words for why, change, compare, fall, decrease, rise and growth (CHANGE_WORDS), gross
# and total revenue (GROSS_WORDS) and net revenue (NET_WORDS).
CHANGE_WORDS = re.compile(
    r"\b(why|change|changed|compare|comparison|versus|vs\.?|decline|declined|"
    r"decrease|decreased|drop|dropped|increase|increased|grew|growth)\b|"
    r"\u4e3a\u4ec0\u4e48|\u53d8\u5316|\u5bf9\u6bd4|\u6bd4\u8f83|\u4e0b\u964d|\u4e0b\u8dcc|\u51cf\u5c11|\u4e0a\u6da8|\u4e0a\u5347|\u589e\u957f",
    re.IGNORECASE,
)
GROSS_WORDS = re.compile(r"\bgross\s+revenue\b|\u6bdb\u6536\u5165|\u603b\u6536\u5165", re.IGNORECASE)
NET_WORDS = re.compile(r"\bnet\s+revenue\b|\u51c0\u6536\u5165", re.IGNORECASE)


def classify(question: str) -> str:
    """Route by keywords: unsupported, unanswerable, definition, no data words, else investigate."""
    text = question.lower()
    if any(word in text for word in UNSUPPORTED_WORDS):
        return "unsupported_capability"
    if any(word in text for word in UNANSWERABLE_WORDS):
        return "unanswerable_from_data"
    if any(word in text for word in DEFINITION_WORDS) and "why" not in text:
        return "metric_definition"
    if not any(word in text for word in DATA_WORDS):
        return "unanswerable_from_data"
    return "supported_investigation"


def missing(question: str) -> tuple[str | None, str | None]:
    """The missing kind and item a keyword refusal names: the matched keyword, or a generic item."""
    text = question.lower()
    method = next((word for word in UNSUPPORTED_WORDS if word in text), None)
    if method:
        return "method", method
    data = next((word for word in UNANSWERABLE_WORDS if word in text), None)
    if data:
        return "data", data
    if not any(word in text for word in DATA_WORDS):
        return "data", "the requested information"
    return None, None


def focus(question: str) -> str:
    """The measure a question names, by keyword; revenue when it names none."""
    text = question.lower()
    return next((name for name, words in FOCUS_WORDS if any(word in text for word in words)), "revenue")


def asks_change(question: str) -> bool:
    """Whether the question asks about a change, by keyword."""
    return bool(CHANGE_WORDS.search(question))


def stated_basis(question: str) -> str | None:
    """The revenue basis the question names by keyword: Gross, Net, both, or None."""
    gross, net = bool(GROSS_WORDS.search(question)), bool(NET_WORDS.search(question))
    return "both" if gross and net else "Gross" if gross else "Net" if net else None


def pick_topics(question: str, scope_note: str, labels: tuple[str, ...]) -> tuple[str, ...]:
    """Data Guide labels whose name appears in the question; current page and longer names first."""
    text = question.lower()
    page = scope_note.removeprefix("Current page: ")
    matches = [label for label in labels if label.rsplit(" / ", 1)[-1].lower() in text]
    matches.sort(key=lambda label: (not label.startswith(page), -len(label.rsplit(" / ", 1)[-1])))
    return tuple(matches[:3])


class FixedQueryClient:
    """Deterministic stand-in for the model: the same tool calls for every investigation."""

    name = "fixed-query-baseline"

    @staticmethod
    def plan(view: ModelView) -> list[tuple[str, str | None]]:
        """Every investigation: summary, decomposition, five dimensions, funnel; refunds for Net."""
        steps = [
            ("revenue_summary", None),
            ("revenue_decomposition", None),
            *(("segment_contributions", dimension) for dimension in DIMENSIONS),
            ("funnel_steps", None),
        ]
        if view.scope_summary.startswith("Net"):
            steps.append(("product_refunds", None))
        return steps

    def decide(self, view: ModelView) -> Decision:
        """The keyword reading, a Data Guide lookup, the next planned tool call, or a finish after the last call."""
        if view.phase == "classify":
            return ClassifyDecision(
                classify(view.question),
                *missing(view.question),
                focus(view.question),
                asks_change=asks_change(view.question),
                revenue_basis=stated_basis(view.question),
            )
        if view.phase == "define":
            return LookupDecision(pick_topics(view.question, view.scope_summary, view.topics))
        done = [(*_EVIDENCE_LINE.match(line).groups(), "unavailable." in line) for line in view.evidence]
        called = {(tool, dimension) for _, tool, dimension, _ in done}
        for tool, dimension in self.plan(view):
            if (tool, dimension) not in called:
                return ToolDecision(tool, {"dimension": dimension} if dimension else {})
        # Code records the facts from the evidence; the baseline adds only what the data cannot show.
        claims = [Claim(UNKNOWN_TEXT, "unknown")]
        if any(unavailable for *_, unavailable in done):
            claims.insert(0, Claim(UNAVAILABLE_DECOMPOSITION, "unknown"))
        return FinishDecision(tuple(claims), "supported_conclusion")
