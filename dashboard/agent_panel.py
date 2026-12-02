"""Read-only investigation agent panel: a chat column docked to the right of the dashboard.

The panel is open by default and collapses to a narrow rail. It reads the page's period, comparison, filters, page
controls and revenue basis. It changes the page's settings only when the viewer shows an example replay, which sets
the period, comparison, revenue basis and global filters to the ones the example was asked with.
"""

from __future__ import annotations

import html
import os
import re
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard.data import validate_database
from dashboard.examples import control_state, examples_for, replay
from dashboard.filters import comparison_period
from dashboard.labels import display_label
from dashboard.models import DatePeriod, FilterSpec
from investigation import (
    Budgets,
    DashboardContext,
    EvidenceRegistry,
    InvestigationResult,
    InvestigationTools,
    OpenAIClient,
    investigate,
    trace_to_json,
)
from investigation.context import data_coverage
from investigation.orchestrator import PreviousTurn
from investigation.facts import calculation_text, format_value, signed_money

MAX_LIVE_RUNS_PER_SESSION = 30
MAX_THREAD_ENTRIES = 6
OPENAI_MODEL = "OpenAI (live)"
EXAMPLES_MODEL = "Example replays (no model call)"
LEVEL_LABELS = {
    "verified_fact": "Fact",
    "observed_contribution": "Observed contribution",
    "hypothesis": "Hypothesis (untested)",
    "unknown": "Unknown",
}
# Provenance note shown in the investigation trace for reports and definitions; other statuses show none.
_PROVENANCE = {
    "report": "Every number is filled in by code from the evidence; the model chose the facts and wrote the wording.",
    "definition": "Definitions are quoted by code from the Data Guide; the model only chose which ones.",
}

# Styles the panel's interior, open and collapsed; its grid column and sticky height are set by the
# workspace layout in dashboard/ui.py. The thread's scroll box is a column-reverse flex container,
# so a short thread sits at the bottom above the input and a long one stays scrolled to the newest
# message. The collapse and expand buttons are tabs on the panel's left edge, vertically centered;
# their containing block is the sticky grid cell, so the panel's overflow:hidden does not clip them.
PANEL_CSS = """
<style>
.st-key-agent_panel {
  height:100%; box-sizing:border-box; padding:.7rem 1rem .9rem; overflow:hidden;
  background:var(--white); border-left:1px solid var(--line);
  display:flex; flex-direction:column; gap:.45rem; flex-wrap:nowrap;
}
.st-key-agent_panel > * { flex:0 0 auto; }
.st-key-agent_panel > div:first-child div[data-testid="stHorizontalBlock"] { flex-wrap:nowrap !important; }
.st-key-agent_panel > div:first-child div[data-testid="stColumn"]:first-child {
  flex:1 1 0 !important; width:auto !important;
}
.st-key-agent_panel > div:first-child div[data-testid="stColumn"]:not(:first-child) {
  flex:0 0 auto !important; width:auto !important; min-width:0 !important;
}
.st-key-agent_panel > div:has(> .st-key-agent_thread) {
  flex:1 1 0; min-height:0; overflow-y:auto; display:flex; flex-direction:column-reverse;
}
.st-key-agent_thread { flex:0 0 auto; }
.st-key-agent_panel_collapsed {
  height:100%; box-sizing:border-box; padding:.7rem .3rem; overflow:hidden;
  background:var(--white); border-left:1px solid var(--line);
  display:flex; flex-direction:column; align-items:center; gap:.6rem;
}
.st-key-agent_panel_collapsed > * { flex:0 0 auto; }
.st-key-agent_panel_collapsed [data-testid="stMarkdownContainer"] { margin-bottom:0; }
[class*="st-key-agent_turn_user_"], [class*="st-key-agent_turn_agent_"] {
  border-radius:12px; padding:.6rem .8rem .7rem; gap:.35rem;
}
[class*="st-key-agent_turn_user_"] { background:#EEF2FB; margin-top:.9rem; }
[class*="st-key-agent_turn_agent_"] { background:var(--white); border:1px solid var(--line); margin-top:.45rem; }
[class*="st-key-agent_turn_"] [data-testid="stMarkdown"],
[class*="st-key-agent_turn_"] [data-testid="stMarkdownContainer"] { margin-bottom:0 !important; }
[class*="st-key-agent_turn_"] [data-testid="stMarkdownContainer"] p { margin-bottom:.25rem; }
[class*="st-key-agent_turn_agent_"] [data-testid="stExpander"] { margin-top:.15rem; }
.agent-context { color:var(--muted); font-size:.72rem; line-height:1.45; padding-top:.1rem; }
.agent-turn { display:flex; align-items:center; gap:.5rem; min-height:30px; padding-bottom:.35rem; }
.agent-avatar {
  flex:0 0 26px; width:26px; height:26px; border-radius:50%; color:#FFFFFF;
  display:inline-flex; align-items:center; justify-content:center;
}
.agent-avatar.user { background:#5F78C7; }
.agent-avatar.agent { background:#12805C; }
.agent-name { color:var(--ink); font-size:.82rem; font-weight:650; }
.agent-rail-label {
  writing-mode:vertical-rl; color:var(--muted); font-size:.78rem; font-weight:650;
  letter-spacing:.04em; line-height:1.3; white-space:nowrap;
}
.st-key-agent_panel button[kind="tertiary"],
.st-key-agent_panel_collapsed button[kind="tertiary"] { padding:.1rem .35rem; min-height:0; }
.st-key-agent_collapse, .st-key-agent_expand {
  position:absolute; left:-10px; top:50%; transform:translateY(-50%); z-index:6;
}
.st-key-agent_collapse button[kind="tertiary"], .st-key-agent_expand button[kind="tertiary"] {
  width:20px; height:56px; min-height:56px; padding:0; border-radius:10px;
  background:var(--white); border:1px solid #D3D8E6; color:var(--navy);
  box-shadow:0 2px 8px rgba(24,39,75,.12);
}
.st-key-agent_collapse button[kind="tertiary"]:hover, .st-key-agent_expand button[kind="tertiary"]:hover {
  background:#F2EFFF; border-color:#B9B1E8;
}
.st-key-agent_collapse span[role="img"], .st-key-agent_expand span[role="img"] { font-size:1.3rem; }
</style>
"""


def build_context(
    page: str,
    period: DatePeriod,
    mode: str,
    filters: FilterSpec,
    revenue_basis: str,
    unapplied: tuple[str, ...] = (),
) -> DashboardContext:
    """The context a question is asked with: the page, the period and the comparison period its mode gives, the
    filters, the revenue basis and the page controls the agent cannot apply."""
    return DashboardContext(
        page=page,
        current_period=period,
        comparison_period=comparison_period(period, mode),
        comparison_mode=mode,
        filters=filters,
        revenue_basis=revenue_basis,
        unapplied_controls=unapplied,
    )


def _chosen(label: str, values: object) -> str | None:
    """Return "Label: a, b" for a control narrowed to some values, "Label: none" for an empty tuple, or None when
    values is None (the control keeps every value)."""
    if values is None:
        return None
    return f"{label}: {', '.join(map(str, values)) or 'none'}"


def agent_filters(page: str, filters: FilterSpec, controls: Mapping[str, object]) -> tuple[FilterSpec, tuple[str, ...]]:
    """The filters the agent applies on this page, and the page controls its tools cannot apply.

    On Acquisition, ad content and referrer type are session filters the tools share with the dashboard. Landing page,
    product-detail page, billing path, the product, item-role and order-size choices, a Purchase date refund basis and
    a time grain other than Month change what the page shows but no tool can apply them, so they are listed for the
    reader instead of being dropped silently.
    """
    if page == "Acquisition":
        filters = replace(filters, ad_contents=controls.get("ad_contents"), referrer_types=controls.get("referrers"))
        unapplied = (_chosen("Landing page", controls.get("landings")),)
    elif page == "Website Funnel":
        version = controls.get("version", "All")
        unapplied = (
            _chosen("Landing page", controls.get("landings")),
            _chosen("Product-detail page", controls.get("products")),
            None if version == "All" else f"Billing path: {version}",
        )
    elif page == "Products & Refunds":
        unapplied = tuple(
            f"{label}: {controls[key]}" for key, label, every in (
                ("product_scope", "Product", "All products"), ("role_scope", "Item role", "All item roles"),
                ("size_scope", "Order size", "All order sizes"),
            ) if key in controls and controls[key] not in (every, "Multi-item orders")
        )
        if controls.get("basis") == "Purchase date":
            unapplied += ("Refund basis: Purchase date (the agent dates refunds by refund date)",)
    elif page == "Executive Overview" and controls.get("grain", "Month") != "Month":
        unapplied = (f"Time grain: {controls['grain']} (the agent reads months)",)
    else:
        unapplied = ()
    return filters, tuple(item for item in unapplied if item)


def context_caption(context: DashboardContext, basis_note: str = "") -> str:
    """The context line shown with each question: page, period versus comparison, active filters, revenue basis with
    its note, and the page controls the agent does not apply."""
    comparison = (
        context.comparison_period.label if context.comparison_period else "no comparison"
    )
    active = [
        f"{name.replace('_', ' ')}: {', '.join(values)}"
        for name, values in vars(context.filters).items()
        if values is not None
    ]
    return (
        f"{context.page}. {context.current_period.label} versus {comparison}. "
        f"Filters: {'; '.join(active) or 'none'}. "
        f"Revenue basis: {context.revenue_basis}{basis_note}."
        + (f" Not applied by the agent: {'; '.join(context.unapplied_controls)}." if context.unapplied_controls else "")
    )


def page_revenue_basis(controls: Mapping[str, object]) -> tuple[str, str]:
    """The revenue basis the page shows, and a note when it has no Gross/Net control (Gross is then the default)."""
    basis = controls.get("basis")
    if basis in ("Gross", "Net"):
        return str(basis), ""
    return "Gross", " (default; this page has no basis control)"


# Evidence measure -> display name, or (display name, value format) when it is not a dollar amount; an unlisted
# measure is a dollar amount labeled with its key in title case.
MEASURES = {
    "revenue": "Revenue",
    "gross_revenue": "Gross Revenue",
    "net_revenue": "Net Revenue",
    "orders": ("Orders", "integer"),
    "sessions": ("Sessions", "integer"),
    "conversion_rate": ("Order Rate", "percent"),
    "aov": "Gross AOV",
    "gross_margin": "Gross Margin",
    "margin_after_recorded_refunds": "Margin After Recorded Refunds",
    "refund_amount": "Refund Amount",
    "refund_rate": ("Refund Event Ratio", "percent"),
}


# The revenue summary rows shown for each basis: the revenue asked about and the factors it splits into.
SUMMARY_MEASURES = {
    "Gross": ("gross_revenue", "sessions", "orders", "conversion_rate", "aov"),
    "Net": ("net_revenue", "gross_revenue", "refund_amount", "sessions", "orders", "conversion_rate", "aov"),
}


def _measure(key: str) -> tuple[str, str]:
    name = MEASURES.get(key, key.replace("_", " ").title())
    return name if isinstance(name, tuple) else (name, "currency")


def _move(comparison, current, value_format: str) -> str:
    if comparison is None and current is None:
        return ""
    return f"{format_value(comparison, value_format)} to {format_value(current, value_format)}"


def evidence_title(evidence_id: str, tool_name: str, payload: Mapping[str, object]) -> str:
    """How an evidence record is titled wherever it is cited, e.g. "EV-003 Segment contributions (Device)"."""
    title = f"{evidence_id} {tool_name.replace('_', ' ').capitalize()}"
    return f"{title} ({payload['dimension']})" if "dimension" in payload else title


# How each evidence table is calculated, shown under its title.
EVIDENCE_METHODS = {
    "revenue_summary": "Order rate = orders ÷ sessions. AOV (average order value) = revenue ÷ orders.",
    "revenue_decomposition": (
        "Revenue = sessions × order rate × AOV. The revenue change is split among the three with the Shapley value "
        "(the average effect of changing each one first, second or last), so the parts add up to the change. "
        "This is an accounting split, not a causal effect."
    ),
    "segment_contributions": "Change = the segment's revenue in the current period minus the comparison period. "
    "The segments' changes add up to the total change.",
    "funnel_steps": "Step conversion = sessions that reach the next step ÷ sessions at this step. "
    "Change is in percentage points (pp).",
    "product_refunds": "Change = the product's recorded refund amount in the current period minus the comparison "
    "period.",
    "revenue_trend": "Revenue month by month across the current period. Each month's change is its revenue minus the "
    "month before; the largest rise and drop are split into sessions, order rate and AOV with the Shapley value.",
    "segment_breakdown": "Each segment's revenue in the current period and its share of the total. Order rate = orders ÷ "
    "sessions. Revenue per session = revenue ÷ sessions. Final observed conversion = sessions that reached the "
    "thank-you page ÷ sessions, as on the Website Funnel page. Change in sessions = current-period sessions minus "
    "comparison-period sessions.",
    "funnel_breakdown": "Sessions lost = sessions that reached the step minus those that reached the next one. Step "
    "conversion = sessions that reach the next step ÷ sessions at this step. Overall observed conversion = sessions that "
    "reached the thank-you page ÷ landing sessions.",
    "product_breakdown": "Each product's recorded refunds in the current period, dated when the refund was recorded, "
    "and its share of all refunds; its gross revenue, units and gross margin (revenue minus COGS); and its "
    "purchase-cohort refund rate = items bought in the period that were later refunded ÷ items bought.",
    "calculate": "Arithmetic on values from the evidence above, computed by code: the formula shows each value it "
    "read. Not available means a divisor was zero or a value it needs does not exist.",
}


def evidence_frames(result: InvestigationResult) -> list[tuple[str, pd.DataFrame]]:
    """One narrow, formatted (title, table) pair per evidence record, for the panel's Evidence expander."""
    frames = []
    for record in result.evidence:
        payload = record.as_dict()
        title = evidence_title(record.evidence_id, record.tool_name, payload)
        if record.tool_name == "revenue_summary":
            current, comparison = payload["current"], payload["comparison"] or {}
            rows = []
            for key in SUMMARY_MEASURES.get(payload.get("revenue_basis"), SUMMARY_MEASURES["Net"]):
                value = current.get(key)
                name, value_format = _measure(key)
                rows.append(
                    (
                        name,
                        format_value(comparison.get(key), value_format) if comparison else "",
                        format_value(value, value_format),
                    )
                )
            frame = pd.DataFrame(rows, columns=["Measure", "Comparison", "Current"])
        elif record.tool_name == "revenue_decomposition":
            frame = pd.DataFrame(
                [
                    (
                        row["driver"],
                        _move(row["comparison"], row["current"], row["value_format"]),
                        signed_money(row["contribution"]),
                    )
                    for row in payload["drivers"]
                ],
                columns=["Driver", "Comparison to Current", "Contribution"],
            )
        elif record.tool_name == "revenue_trend":
            frame = pd.DataFrame(
                [
                    (
                        month["month"],
                        format_value(month["revenue"], "currency"),
                        signed_money(month["change"]) if month["change"] is not None else "",
                    )
                    for month in payload["months"]
                ],
                columns=["Month", "Revenue", "Change on the month before"],
            )
        elif record.tool_name == "segment_breakdown":
            frame = pd.DataFrame(
                [
                    (
                        display_label(row["segment"]),
                        format_value(row["revenue"], "currency"),
                        format_value(row["share"], "percent") if row["share"] is not None else "",
                        format_value(row["sessions"], "integer"),
                        f"{row['sessions_change']:+,}" if row.get("sessions_change") is not None else "",
                        format_value(row["order_rate"], "percent") if row["order_rate"] is not None else "",
                        format_value(row["final_conversion"], "percent") if row.get("final_conversion") is not None
                        else "",
                        format_value(row["revenue_per_session"], "currency")
                        if row.get("revenue_per_session") is not None else "",
                    )
                    for row in payload["segments"]
                ],
                columns=["Segment", "Revenue", "Share", "Sessions", "Change in sessions", "Order rate",
                         "Final observed conversion", "Revenue per session"],
            )
            for column, key in (("Change in sessions", "sessions_change"), ("Final observed conversion", "final_conversion"),
                                ("Revenue per session", "revenue_per_session")):
                if all(row.get(key) is None for row in payload["segments"]):
                    frame = frame.drop(columns=column)
        elif record.tool_name == "funnel_breakdown":
            frame = pd.DataFrame(
                [
                    (
                        row["transition"],
                        format_value(row["reached"], "integer"),
                        format_value(row["conversion"], "percent"),
                        format_value(row["lost"], "integer"),
                    )
                    for row in payload["steps"]
                ],
                columns=["Step", "Sessions reaching it", "Step conversion", "Sessions lost"],
            )
        elif record.tool_name == "calculate":
            frame = pd.DataFrame(
                [(payload["label"], payload["shown"], calculation_text(payload["value"], str(payload["unit"])))],
                columns=["Calculation", "Formula", "Result"],
            )
        elif record.tool_name == "product_breakdown":
            frame = pd.DataFrame(
                [
                    (
                        row["product"],
                        format_value(row.get("revenue"), "currency"),
                        format_value(row.get("units"), "integer"),
                        format_value(row.get("gross_margin"), "currency"),
                        format_value(row["refunds"], "currency"),
                        format_value(row["share"], "percent") if row["share"] is not None else "",
                        format_value(row.get("cohort_refund_rate"), "percent"),
                    )
                    for row in payload["products"]
                ],
                columns=["Product", "Revenue", "Units", "Gross margin", "Recorded refunds", "Share of refunds",
                         "Purchase-cohort refund rate"],
            )
        elif record.tool_name == "funnel_steps":
            frame = pd.DataFrame(
                [
                    (
                        row["transition"],
                        _move(row["comparison"], row["current"], "percent"),
                        _points(row["comparison"], row["current"]),
                    )
                    for row in payload["steps"]
                ],
                columns=["Step", "Comparison to Current", "Change"],
            )
        elif record.tool_name == "product_refunds":
            frame = pd.DataFrame(
                [
                    (
                        row["product"],
                        _move(row["comparison"], row["current"], "currency"),
                        signed_money(row["current"] - row["comparison"])
                        if row["current"] is not None and row["comparison"] is not None
                        else "",
                    )
                    for row in payload["products"]
                ],
                columns=["Product", "Comparison to Current", "Change"],
            )
        else:
            frame = pd.DataFrame(
                [
                    (
                        display_label(row["segment"]),
                        _move(row["comparison"], row["current"], "currency"),
                        signed_money(row["absolute_delta"]),
                    )
                    for row in payload["segments"]
                ],
                columns=["Segment", "Comparison to Current", "Change"],
            )
        frames.append((title, frame))
    return frames


def _points(comparison: float | None, current: float | None) -> str:
    return f"{(current - comparison) * 100:+.2f} pp" if current is not None and comparison is not None else ""


def trace_frame(result: InvestigationResult) -> pd.DataFrame:
    """The trace as a table, one row per step: kind, detail, evidence ID and seconds since the run started."""
    return pd.DataFrame(
        {
            "Step": [step.index for step in result.trace],
            "Kind": [step.kind for step in result.trace],
            "Detail": [step.detail for step in result.trace],
            "Evidence": [step.evidence_id or "" for step in result.trace],
            "Seconds": [step.elapsed_seconds for step in result.trace],
        }
    )


def live_client(model: str | None = None) -> OpenAIClient:
    """The live OpenAI client; `model` overrides the agent's default model (or GTM_OPENAI_MODEL)."""
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set.")
    return OpenAIClient(model or os.environ.get("GTM_OPENAI_MODEL", "gpt-5.4-mini-2026-03-17"))


def _plain(text: str) -> str:
    """Escape dollar signs so Streamlit markdown does not read amounts as math."""
    return text.replace("$", "\\$")


_CITATION = re.compile(r" \[((?:EV-\d+)(?:, EV-\d+)*)\]([.!?]?)")


def _with_badges(text: str) -> str:
    """The answer with each sentence's cited evidence IDs shown as badges after its closing punctuation."""
    return _CITATION.sub(
        lambda match: match.group(2) + "".join(f" :gray-badge[{eid}]" for eid in match.group(1).split(", ")),
        text,
    )


_USER_ICON = (
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">'
    '<circle cx="12" cy="8" r="4"/><path d="M4 20c0-4.2 3.6-6.5 8-6.5s8 2.3 8 6.5z"/></svg>'
)
_AGENT_ICON = (
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">'
    '<rect x="5" y="8" width="14" height="11" rx="3"/><rect x="11" y="4" width="2" height="4" rx="1"/>'
    '<circle cx="9.5" cy="13.5" r="1.5" fill="#12805C"/><circle cx="14.5" cy="13.5" r="1.5" fill="#12805C"/></svg>'
)


def _escaped(text: str) -> str:
    return html.escape(text).replace("$", "&#36;")


def _turn_header(kind: str) -> None:
    """The speaker's avatar and name; the message follows below at full width."""
    icon, name = (_USER_ICON, "You") if kind == "user" else (_AGENT_ICON, "Investigation agent")
    st.markdown(
        f'<div class="agent-turn"><span class="agent-avatar {kind}">{icon}</span>'
        f'<span class="agent-name">{name}</span></div>',
        unsafe_allow_html=True,
    )


def _render_definitions(result: InvestigationResult) -> None:
    """Show each Data Guide entry as a title and labeled parts, quoted as the Guide wrote them."""
    for index, definition in enumerate(result.definitions):
        if index:
            st.divider()
        st.markdown(f"Data Guide entry: **{_plain(definition.name)}** :gray-badge[{_plain(definition.context)}]")
        for label, value in definition.fields:
            st.markdown(f":gray[{label}]  \n{_plain(value)}")
        st.caption(f"Source: {definition.source}")


def _render_answer(result: InvestigationResult) -> None:
    if result.status == "clarification":
        st.info(_plain(result.clarification.question))
    elif result.status == "refusal":
        st.warning(_plain(result.refusal_reason))
    elif result.status == "boundary":
        st.warning(_plain(result.sentences[0]))
    elif result.status == "definition":
        _render_definitions(result)
    elif result.status == "failure":
        st.error(
            f"The investigation stopped without a report ({result.stop_reason}). "
            "No unverified answer is shown."
        )
        for issue in result.issues:
            st.caption(_plain(f"{issue.code}: {issue.message}"))
    else:
        st.markdown(_with_badges(_plain(result.answer)))
        if result.report is not None and result.report.scope.note:
            st.caption(_plain(f"Period: {result.report.scope.note}"))


def _render_details(result: InvestigationResult, position: int) -> None:
    """Evidence and trace stay collapsed, with run metadata inside, so the answer stays uncluttered."""
    count = len(result.evidence)
    if count:
        with st.expander(f"Evidence ({count} record{'' if count == 1 else 's'})"):
            for record, (title, frame) in zip(result.evidence, evidence_frames(result)):
                st.markdown(f"**{title}**")
                if record.tool_name in EVIDENCE_METHODS:
                    st.caption(_plain(EVIDENCE_METHODS[record.tool_name]))
                st.table(frame.map(_plain).set_index(frame.columns[0]))
    with st.expander("Investigation trace"):
        st.caption(f"Model: {result.model or 'none'}. Stop reason: {result.stop_reason}.")
        if result.status in _PROVENANCE:
            st.caption(_PROVENANCE[result.status])
        st.dataframe(trace_frame(result), hide_index=True, width="stretch")
        st.download_button(
            "Download trace (JSON)",
            trace_to_json(result),
            file_name="investigation_trace.json",
            mime="application/json",
            key=f"agent_trace_download_{position}",
        )


def _render_result(result: InvestigationResult, position: int) -> None:
    _render_answer(result)
    _render_details(result, position)


def _toggle_collapsed() -> None:
    st.session_state["agent_collapsed"] = not st.session_state.get("agent_collapsed", False)


def _start_follow_up(position: int) -> None:
    st.session_state["agent_follow_up"] = position


def _cancel_follow_up() -> None:
    st.session_state.pop("agent_follow_up", None)


def _follow_up_target(entries: list) -> int | None:
    position = st.session_state.get("agent_follow_up")
    return position if position is not None and position < len(entries) else None


def _ask(
    question: str,
    path: str | Path,
    context: DashboardContext,
    caption: str,
    model_choice: str,
    previous: PreviousTurn | None = None,
) -> None:
    if (
        model_choice == OPENAI_MODEL
        and st.session_state.get("agent_live_runs", 0) >= MAX_LIVE_RUNS_PER_SESSION
    ):
        st.error("This session reached its limit of live model runs. Reload to reset it.")
        return
    try:
        client = live_client()
    except Exception as error:
        st.error(
            "The model could not be set up. Set OPENAI_API_KEY and restart Streamlit, "
            f"or choose Example replays in Settings. ({type(error).__name__})"
        )
        return
    tools = InvestigationTools(path, EvidenceRegistry())
    context = replace(context, coverage=data_coverage(validate_database(path)))
    with st.spinner("Investigating with read-only tools…"):
        result = investigate(question, tools, client, context=context, previous=previous, budgets=Budgets())
    if model_choice == OPENAI_MODEL:
        st.session_state["agent_live_runs"] = st.session_state.get("agent_live_runs", 0) + 1
    if previous is not None:
        caption = f"Follow-up to: {previous.question}  \n{caption}"
    thread = st.session_state.setdefault("agent_thread", [])
    thread.insert(0, (question, result, caption))
    del thread[MAX_THREAD_ENTRIES:]
    st.session_state.pop("agent_follow_up", None)


def _show_example(example: dict, page: str, path: str | Path) -> None:
    """Replace the thread with a recorded example, first turn first, replayed without a model call."""
    with st.spinner("Replaying a recorded run…"):
        turns = replay(example, page, path, validate_database(path))
    thread = []
    for index, (question, result, context) in enumerate(turns):
        caption = f"Example replay of recorded run {example['case_id']}  \n{context_caption(context)}"
        if index:
            caption = f"Follow-up to: {turns[0][0]}  \n{caption}"
        thread.insert(0, (question, result, caption))
    st.session_state["agent_thread"] = thread


def _example_picker(page: str) -> None:
    """Pick one of this page's examples; showing it also sets the page to the settings it was asked with."""
    examples = examples_for(page)
    if not examples:
        st.caption("This page has no example replays.")
        return
    st.caption(
        "Example replays are recorded runs of the agent (OpenAI gpt-5.4-mini) from the evaluation, replayed without "
        "a model call. Showing one also sets this page's period, comparison, basis and filters to the ones it was "
        "asked with. Switch to OpenAI (live) in Settings to ask your own question."
    )
    labels = [example["label"] for example in examples]
    chosen = st.selectbox("Example question", labels, key=f"agent_example_{page}")
    if st.button("Show this example", key="agent_example_show", type="primary"):
        example = examples[labels.index(chosen)]
        for key, value in control_state(example).items():
            st.session_state[key] = value
        st.session_state["filter_reset_generation"] = int(st.session_state.get("filter_reset_generation", 0)) + 1
        st.session_state["agent_pending_example"] = (page, example["case_id"])
        st.rerun(scope="app")


@st.fragment
def _panel(
    path: str | Path,
    page: str,
    period: DatePeriod,
    mode: str,
    filters: FilterSpec,
    controls: Mapping[str, object],
) -> None:
    if st.session_state.get("agent_collapsed", False):
        with st.container(key="agent_panel_collapsed"):
            st.button(
                ":material/chevron_left:",
                key="agent_expand",
                help="Open the investigation agent",
                type="tertiary",
                on_click=_toggle_collapsed,
            )
            st.markdown(
                "<div class='agent-rail-label'>Investigation agent</div>",
                unsafe_allow_html=True,
            )
        return

    with st.container(key="agent_panel"):
        title, settings = st.columns([0.87, 0.13], vertical_alignment="center")
        title.markdown("#### Investigation agent")
        models = (OPENAI_MODEL, EXAMPLES_MODEL)
        saved = st.session_state.get("agent_model_saved", OPENAI_MODEL)
        with settings.popover(":material/tune:", help="Settings", type="tertiary"):
            model_choice = st.radio(
                "Model",
                models,
                index=models.index(saved),
                help="Example replays show recorded runs of the agent for this page without a model call.",
            )
        st.session_state["agent_model_saved"] = model_choice
        st.button(
            ":material/chevron_right:",
            key="agent_collapse",
            help="Collapse",
            type="tertiary",
            on_click=_toggle_collapsed,
        )

        revenue_basis, basis_note = page_revenue_basis(controls)
        agent_scope, unapplied = agent_filters(page, filters, controls)
        context = build_context(page, period, mode, agent_scope, revenue_basis, unapplied)
        caption = context_caption(context, basis_note)

        thread_area = st.container(key="agent_thread")
        note_area = st.container()
        if model_choice == EXAMPLES_MODEL:
            question = None
            with note_area:
                _example_picker(page)
        else:
            if unapplied:
                with note_area:
                    st.caption(_plain(f"Not applied by the agent: {'; '.join(unapplied)}."))
            question = st.chat_input("Ask about what you see on this page", key="agent_question")
        pending = st.session_state.pop("agent_pending_example", None)
        if pending is not None and pending[0] == page:
            example = next((item for item in examples_for(page) if item["case_id"] == pending[1]), None)
            if example is not None:
                with thread_area:
                    _show_example(example, page, path)
        with thread_area:
            if question and question.strip():
                target = _follow_up_target(st.session_state.get("agent_thread", []))
                earlier = None
                if target is not None:
                    asked, result, _ = st.session_state["agent_thread"][target]
                    earlier = PreviousTurn(asked, result)
                _ask(question.strip(), path, context, caption, model_choice, earlier)
            entries = st.session_state.get("agent_thread", [])
            if not entries:
                st.caption("Ask a question about the numbers you see on this page.")
        with thread_area:
            for position in reversed(range(len(entries))):
                asked, result, asked_caption = entries[position]
                with st.container(key=f"agent_turn_user_{position}"):
                    _turn_header("user")
                    st.markdown(_plain(asked))
                    *notes, where = [line.strip() for line in asked_caption.split("\n")]
                    lines = [_escaped(note) for note in notes] + [f"Asked on {_escaped(where)}"]
                    st.markdown(f'<div class="agent-context">{"<br>".join(lines)}</div>', unsafe_allow_html=True)
                with st.container(key=f"agent_turn_agent_{position}"):
                    _turn_header("agent")
                    _render_result(result, position)
                    if model_choice == OPENAI_MODEL:
                        st.button(
                        "Follow up",
                        key=f"agent_follow_up_{position}",
                        help="Ask a follow-up that keeps this answer's period, basis and filters",
                        type="primary",
                        on_click=_start_follow_up,
                        args=(position,),
                        )
        target = _follow_up_target(st.session_state.get("agent_thread", []))
        if target is not None:
            with note_area:
                note, cancel = st.columns([0.88, 0.12], vertical_alignment="center")
                note.caption(f"Following up on: {_plain(st.session_state['agent_thread'][target][0])}")
                cancel.button(
                    ":material/close:",
                    key="agent_follow_up_cancel",
                    help="Ask a new question instead",
                    type="tertiary",
                    on_click=_cancel_follow_up,
                )


def render_agent_panel(
    path: str | Path,
    page: str,
    period: DatePeriod,
    mode: str,
    filters: FilterSpec,
    controls: Mapping[str, object],
) -> None:
    """Render the agent chat panel for the current page; it collapses to a narrow rail."""
    _panel(path, page, period, mode, filters, controls)
