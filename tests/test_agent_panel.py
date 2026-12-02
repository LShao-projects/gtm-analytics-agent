"""The agent panel: the page context it reads, its layout, and how it shows answers, refusals, definitions, evidence."""

import pytest
from streamlit.testing.v1 import AppTest

from dashboard.agent_panel import (
    EXAMPLES_MODEL,
    MEASURES,
    OPENAI_MODEL,
    MAX_LIVE_RUNS_PER_SESSION,
    _with_badges,
    build_context,
    context_caption,
    evidence_frames,
    page_revenue_basis,
    trace_frame,
)
from dashboard.models import DatePeriod, FilterSpec
from investigation import EvidenceRegistry, InvestigationTools, investigate
from investigation.definitions import CATALOG

CURRENT = DatePeriod.from_months("2014-05", "2014-05")
PAGE = "Executive Overview"
QUESTION = "Why did revenue change here?"


UNKNOWN = "The dataset has no ad spend, promotion or site-change records, so it cannot show why these contributions moved."


def _replay_client():
    """A fixed trajectory that needs no model; code adds the evidence the question still needs, so it finishes twice."""
    from investigation.models import Claim
    from investigation.providers import ClassifyDecision, FinishDecision, ScriptedClient, ToolDecision

    return ScriptedClient([
        ClassifyDecision("supported_investigation"),
        ToolDecision("revenue_summary"),
        ToolDecision("revenue_decomposition"),
        ToolDecision("segment_contributions", {"dimension": "Traffic source"}),
        *[FinishDecision((Claim(UNKNOWN, "unknown"),), "supported_conclusion")] * 2,
    ])


@pytest.fixture
def scripted_live(monkeypatch):
    """The live model replaced by the fixed trajectory, so panel tests ask questions without an API key."""
    monkeypatch.setattr("dashboard.agent_panel.live_client", lambda model=None: _replay_client())


def _replay_result(analytics_db):
    context = build_context(PAGE, CURRENT, "Previous period", FilterSpec(), "Gross")
    tools = InvestigationTools(analytics_db, EvidenceRegistry())
    return investigate(QUESTION, tools, _replay_client(), context=context)


def _panel_app(analytics_db, controls=None):
    def page(database_path, page_controls):
        from dashboard.agent_panel import render_agent_panel
        from dashboard.models import DatePeriod, FilterSpec

        render_agent_panel(
            database_path,
            "Acquisition",
            DatePeriod.from_months("2014-05", "2014-05"),
            "Previous period",
            FilterSpec(devices=("desktop",)),
            page_controls,
        )

    return AppTest.from_function(
        page, args=(str(analytics_db), controls or {}), default_timeout=30
    )


def test_context_reads_the_current_page_and_filters_without_changing_them():
    filters = FilterSpec(devices=("mobile",))

    context = build_context(PAGE, CURRENT, "Previous period", filters, "Net")

    assert context.page == PAGE
    assert context.current_period == CURRENT
    assert context.comparison_period == DatePeriod.from_months("2014-04", "2014-04")
    assert context.filters is filters
    assert context.revenue_basis == "Net"
    caption = context_caption(context)
    assert caption.startswith(PAGE) and "devices: mobile" in caption
    assert build_context(PAGE, CURRENT, "None", FilterSpec(), "Gross").comparison_period is None
    assert "no comparison" in context_caption(
        build_context(PAGE, CURRENT, "None", FilterSpec(), "Gross")
    )


def test_a_short_question_uses_the_dashboard_context_end_to_end(analytics_db):
    result = _replay_result(analytics_db)

    assert result.status == "report"
    assert result.report.scope.current_period == CURRENT
    assert result.report.scope.revenue_basis == "Gross"


def test_result_helpers_pair_claims_with_rendered_sentences(analytics_db):
    result = _replay_result(analytics_db)

    frames = evidence_frames(result)
    trace = trace_frame(result)

    assert list(frames[0][1]["Measure"]) == ["Gross Revenue", "Sessions", "Orders", "Order Rate", "Gross AOV"]
    assert [title.split(" ")[0] for title, _ in frames] == ["EV-001", "EV-002", "EV-003", "EV-004", "EV-005", "EV-006"]
    assert "Traffic source" in frames[2][0] and "Session type" in frames[5][0]
    assert list(trace["Kind"])[:3] == ["classify", "reading", "scope"]
    assert result.answer.startswith("Gross revenue rose ") and "{" not in result.answer


def test_panel_is_open_by_default_and_collapses_to_a_rail_and_back(analytics_db):
    app = _panel_app(analytics_db).run()

    assert not app.exception
    assert [button.label for button in app.button] == [":material/chevron_right:"]
    assert len(app.chat_input) == 1
    assert [radio.label for radio in app.radio] == ["Model"]
    assert not any(caption.value.startswith("Reading:") for caption in app.caption)

    app.button[0].click().run()
    assert not app.exception
    assert [button.label for button in app.button] == [":material/chevron_left:"]
    assert not app.chat_input and not app.radio

    app.button[0].click().run()
    assert [button.label for button in app.button] == [":material/chevron_right:"]
    assert len(app.chat_input) == 1


def test_collapsing_the_panel_keeps_the_thread_and_the_model_choice(analytics_db, scripted_live):
    app = _panel_app(analytics_db).run()
    app.chat_input[0].set_value(QUESTION).run()
    assert len(app.session_state["agent_thread"]) == 1

    app.button[0].click().run()
    app.button[0].click().run()

    assert not app.exception
    assert len(app.session_state["agent_thread"]) == 1
    assert next(radio for radio in app.radio if radio.label == "Model").value == OPENAI_MODEL
    answer = app.session_state["agent_thread"][0][1].answer
    assert answer.split(" [")[0].replace("$", "\\$") in " ".join(markdown.value for markdown in app.markdown)


def test_asking_in_the_panel_shows_a_report_for_the_current_page(analytics_db, scripted_live):
    app = _panel_app(analytics_db).run()
    model = next(radio for radio in app.radio if radio.label == "Model")
    assert model.options == [OPENAI_MODEL, EXAMPLES_MODEL]
    assert model.value == OPENAI_MODEL
    app.chat_input[0].set_value(QUESTION).run()

    assert not app.exception
    asked, result, caption = app.session_state["agent_thread"][0]
    assert asked == QUESTION
    assert result.status == "report"
    assert caption.startswith("Acquisition") and "devices: desktop" in caption
    assert "Revenue basis: Gross (default; this page has no basis control)" in caption
    shown = " ".join(markdown.value for markdown in app.markdown)
    assert result.answer.split(" [")[0].replace("$", "\\$") in shown and ":gray-badge[EV-001]" in shown
    assert [expander.label.split(" (")[0] for expander in app.expander] == ["Evidence", "Investigation trace"]


def _answer_app(analytics_db, scenario):
    """Render one scripted result, so layout is tested for any order or status the model produces."""

    def page(database_path, scenario):
        from dashboard.agent_panel import _render_result, build_context
        from dashboard.models import DatePeriod, FilterSpec
        from investigation import Budgets, EvidenceRegistry, InvestigationTools, investigate
        from investigation.models import Claim
        from investigation.providers import (
            ClassifyDecision,
            FinishDecision,
            LookupDecision,
            ProviderError,
            ScriptedClient,
            ToolDecision,
        )

        classify = ClassifyDecision("supported_investigation")
        shuffled = FinishDecision(
            (
                Claim("The dataset has no ad-spend data.", "unknown"),
                Claim("", "observed_contribution", ("EV-002",), "primary_contributor"),
                Claim("", "verified_fact", ("EV-001",), "revenue_change"),
            ),
            "minimum_sufficient_answer",
            "Revenue rose {EV-001:size}, as sessions ({EV-002:Sessions}) outweighed the order rate ({EV-002:Order rate}).",
        )
        scripts = {
            "forced_stop": [
                classify,
                ToolDecision("revenue_summary"),
                ToolDecision("revenue_decomposition"),
            ],
            # Code adds the segment breakdowns and asks to finish again, so the scripted model finishes twice.
            "shuffled": [classify, ToolDecision("revenue_summary"), ToolDecision("revenue_decomposition"), shuffled, shuffled],
            "refusal": [ClassifyDecision("unsupported_capability", "method", "significance testing")],
            "clarification": [classify],
            "failure": [classify, ProviderError("The model is unavailable")],
            "unanswerable": [ClassifyDecision("unanswerable_from_data", "data", "advertising spend")],
            "no_definition": [ClassifyDecision("metric_definition"), LookupDecision(())],
        }
        period = DatePeriod.from_months("2014-05", "2014-05")
        context = (
            None
            if scenario == "clarification"
            else build_context(
                "Executive Overview", period, "Previous period", FilterSpec(), "Gross"
            )
        )
        tools = InvestigationTools(database_path, EvidenceRegistry())
        client = ScriptedClient(scripts[scenario])
        budgets = Budgets(max_tool_calls=1) if scenario == "forced_stop" else Budgets()
        result = investigate(
            "Why did revenue change here?", tools, client, context=context, budgets=budgets
        )
        _render_result(result, 0)

    return AppTest.from_function(
        page, args=(str(analytics_db), scenario), default_timeout=30
    )


def test_citation_badges_follow_each_sentences_closing_punctuation():
    answer = "The order rate fell from 7.6% to 7.0% [EV-001]. The Cart → Shipping step fell most [EV-002, EV-003]."

    assert _with_badges(answer) == (
        "The order rate fell from 7.6% to 7.0%. :gray-badge[EV-001] "
        "The Cart → Shipping step fell most. :gray-badge[EV-002] :gray-badge[EV-003]"
    )


def test_the_answer_comes_first_and_only_evidence_and_trace_sit_below_it(analytics_db):
    app = _answer_app(analytics_db, "shuffled").run()

    assert not app.exception
    top = [element for element in app.main.children.values() if element.type in ("caption", "markdown")]
    assert top[0].type == "markdown" and top[0].value.startswith("Revenue rose ") and "{" not in top[0].value
    assert top[0].value.endswith(". :gray-badge[EV-001] :gray-badge[EV-002]")
    assert [expander.label.split(" (")[0] for expander in app.expander] == ["Evidence", "Investigation trace"]


def test_a_report_keeps_run_metadata_inside_the_collapsed_trace(analytics_db):
    app = _answer_app(analytics_db, "shuffled").run()

    assert [expander.label.split(" (")[0] for expander in app.expander] == ["Evidence", "Investigation trace"]
    trace_notes = " ".join(caption.value for caption in app.expander[1].caption)
    assert "Stop reason: minimum_sufficient_answer" in trace_notes
    assert "Every number is filled in by code from the evidence" in trace_notes
    answer_captions = [
        element.value
        for element in app.main.children.values()
        if element.type == "caption"
    ]
    assert not any(
        "Model:" in caption or "Stopped early" in caption for caption in answer_captions
    )


def test_a_forced_stop_is_stated_as_unknown_in_the_answer_not_as_a_footer(analytics_db):
    app = _answer_app(analytics_db, "forced_stop").run()

    assert not app.exception
    top = [element for element in app.main.children.values() if element.type == "markdown"]
    assert "tool-call limit" in top[0].value
    assert [expander.label for expander in app.expander] == [
        "Evidence (1 record)",
        "Investigation trace",
    ]


@pytest.mark.parametrize("scenario", ["refusal", "clarification", "failure"])
def test_a_result_without_a_code_rendered_body_claims_no_provenance(analytics_db, scenario):
    app = _answer_app(analytics_db, scenario).run()

    assert not app.exception
    captions = " ".join(caption.value for caption in app.caption)
    assert "Model: scripted" in captions
    assert "filled in by code" not in captions and "quoted by code" not in captions
    assert [expander.label for expander in app.expander] == ["Investigation trace"]


def test_the_agent_reads_the_revenue_basis_from_the_page_instead_of_asking(analytics_db, scripted_live):
    assert page_revenue_basis({"basis": "Net"}) == ("Net", "")
    assert page_revenue_basis({"basis": "Gross"}) == ("Gross", "")
    assert page_revenue_basis({})[0] == "Gross"

    app = _panel_app(analytics_db, {"basis": "Net", "grain": "Month"}).run()
    app.chat_input[0].set_value(QUESTION).run()

    assert not app.exception
    assert [radio.label for radio in app.radio] == ["Model"]
    _, result, caption = app.session_state["agent_thread"][0]
    assert result.report.scope.revenue_basis == "Net"
    assert "Revenue basis: Net." in caption


def _definition_app(analytics_db, topics):
    def page(database_path, topics):
        from dashboard.agent_panel import _render_result
        from investigation import EvidenceRegistry, InvestigationTools, investigate
        from investigation.providers import (
            ClassifyDecision,
            LookupDecision,
            ScriptedClient,
        )

        client = ScriptedClient(
            [ClassifyDecision("metric_definition"), LookupDecision(tuple(topics))]
        )
        tools = InvestigationTools(database_path, EvidenceRegistry())
        _render_result(investigate("What is gross revenue?", tools, client), 0)

    return AppTest.from_function(
        page, args=(str(analytics_db), topics), default_timeout=30
    )


def _definition_elements(definition):
    """The elements one Data Guide entry should render, in order, escaped like the panel does."""
    def plain(text):
        return text.replace("$", "\\$")

    yield "markdown", f"Data Guide entry: **{plain(definition.name)}** :gray-badge[{plain(definition.context)}]"
    for label, value in definition.fields:
        yield "markdown", f":gray[{label}]  \n{plain(value)}"
    yield "caption", f"Source: {definition.source}"


def test_a_definition_answer_is_quoted_with_its_source(analytics_db):
    app = _definition_app(analytics_db, ["Executive Overview / Revenue"]).run()

    assert not app.exception
    shown = " ".join(markdown.value for markdown in app.markdown)
    captions = " ".join(caption.value for caption in app.caption)
    assert all(value in shown for _, value in CATALOG["Executive Overview / Revenue"].fields)
    assert "Source: Data Guide, Metrics & Charts, Executive Overview" in captions
    assert "quoted by code from the Data Guide" in captions
    assert "filled in by code" not in captions


@pytest.mark.parametrize(
    "topics",
    [
        ["Executive Overview / Revenue"],
        ["Products & Refunds / Revenue"],
        ["Traffic source / Direct"],
        ["Campaign / Pilot"],
        ["Table / orders"],
        ["Executive Overview / Revenue", "Executive Overview / Net Revenue"],
    ],
)
def test_a_definition_is_a_title_then_labeled_parts_whatever_the_kind(analytics_db, topics):
    app = _definition_app(analytics_db, topics).run()

    assert not app.exception
    top_level = list(app.main.children.values())
    shown = [(el.type, el.value) for el in top_level if el.type in ("caption", "markdown")]
    assert shown == [
        item for topic in topics for item in _definition_elements(CATALOG[topic])
    ]
    assert sum(el.type == "divider" for el in top_level) == len(topics) - 1


def test_live_model_runs_are_capped_per_session(analytics_db):
    app = _panel_app(analytics_db).run()
    app.session_state["agent_live_runs"] = MAX_LIVE_RUNS_PER_SESSION
    app.chat_input[0].set_value(QUESTION).run()

    assert not app.exception
    assert any("limit of live model runs" in error.value for error in app.error)


@pytest.mark.parametrize("scenario", ["refusal", "unanswerable", "no_definition"])
def test_a_refusal_is_one_short_reason_without_a_list_of_abilities(analytics_db, scenario):
    app = _answer_app(analytics_db, scenario).run()

    assert not app.exception
    reason = app.warning[0].value
    assert len(reason.split()) < 25 and " I can " not in f" {reason} "
    if scenario != "no_definition":
        assert reason.endswith("so I cannot answer this question.")
    assert not [e for e in app.main.children.values() if e.type in ("caption", "markdown")]


def test_every_summary_measure_has_a_display_name(analytics_db):
    from dashboard.metrics import overview_kpis

    kpis = overview_kpis(analytics_db, FilterSpec(), CURRENT)

    assert set(kpis) <= set(MEASURES)


def test_evidence_tables_show_display_names_and_formatted_values(analytics_db):
    frames = dict(evidence_frames(_replay_result(analytics_db)))
    summary, decomposition, segments = list(frames.values())[:3]
    assert list(summary.columns) == ["Measure", "Comparison", "Current"]

    for frame in (summary, decomposition, segments):
        cells = [cell for column in frame.columns for cell in frame[column]]
        assert all(isinstance(cell, str) for cell in cells)
        assert not any("_" in cell for cell in cells)
    assert all(value.startswith(("+", "-", "$")) for value in decomposition["Contribution"])
    assert all(" to " in value for value in segments["Comparison to Current"])


def test_dollar_amounts_in_evidence_tables_are_escaped_so_they_are_not_read_as_math(
    analytics_db,
):
    app = _answer_app(analytics_db, "shuffled").run()

    tables = [element.value for element in app.table]
    assert tables
    for table in tables:
        for cell in table.to_numpy().ravel():
            assert "$" not in str(cell).replace("\\$", "")


def test_a_boundary_result_shows_the_coverage_sentence():
    def page():
        from dashboard.agent_panel import _render_result
        from investigation.orchestrator import InvestigationResult

        sentence = "The requested period is outside the data, so there is nothing to compare."
        _render_result(InvestigationResult("boundary", "out_of_range", "supported_investigation", (),
                                           sentences=(sentence,)), 0)

    app = AppTest.from_function(page, default_timeout=30).run()
    assert not app.exception
    assert "outside the data" in app.warning[0].value


def test_the_follow_up_button_continues_the_answer_it_sits_under(analytics_db, scripted_live):
    app = _panel_app(analytics_db).run()
    app.chat_input[0].set_value(QUESTION).run()

    next(button for button in app.button if button.label == "Follow up").click().run()
    assert any(caption.value.startswith("Following up on: ") for caption in app.caption)

    app.chat_input[0].set_value("What about net revenue?").run()
    assert not app.exception
    asked, result, caption = app.session_state["agent_thread"][0]
    assert asked == "What about net revenue?"
    # The fixed trajectory reads nothing from the question, so the follow-up keeps the earlier basis and periods.
    assert (result.report.scope.revenue_basis, result.report.scope.revenue_basis_source) == ("Gross", "previous")
    assert result.report.scope.comparison_period == DatePeriod.from_months("2014-04", "2014-04")
    assert caption.startswith(f"Follow-up to: {QUESTION}")
    assert not any(caption.value.startswith("Following up on: ") for caption in app.caption)


def test_funnel_and_refund_evidence_get_their_own_tables(analytics_db):
    from investigation import Budgets, EvidenceRegistry, InvestigationTools, investigate
    from investigation.providers import ClassifyDecision, ScriptedClient, ToolDecision

    client = ScriptedClient([ClassifyDecision("supported_investigation"), ToolDecision("funnel_steps"),
                             ToolDecision("product_refunds")])
    tools = InvestigationTools(analytics_db, EvidenceRegistry())
    context = build_context(PAGE, CURRENT, "Previous period", FilterSpec(), "Gross")
    result = investigate(QUESTION, tools, client, context=context, budgets=Budgets(max_tool_calls=2))

    titles = [title for title, _ in evidence_frames(result)]
    columns = [list(frame.columns) for _, frame in evidence_frames(result)]
    assert titles == ["EV-001 Funnel steps", "EV-002 Product refunds"]
    assert columns == [["Step", "Comparison to Current", "Change"], ["Product", "Comparison to Current", "Change"]]


def test_openai_without_a_key_shows_a_setup_message_instead_of_failing(analytics_db, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    app = _panel_app(analytics_db).run()
    app.chat_input[0].set_value(QUESTION).run()

    assert not app.exception
    assert "Set OPENAI_API_KEY" in " ".join(error.value for error in app.error)
    assert "agent_thread" not in app.session_state or not app.session_state["agent_thread"]
