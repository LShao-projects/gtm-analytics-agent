"""Example replays: each recorded run replays to the answer it gave, and showing one sets the page to its settings."""

import pytest
from streamlit.testing.v1 import AppTest

from dashboard.data import DEFAULT_DATABASE, validate_database
from dashboard.examples import control_state, examples_for, load_examples, replay

PAGES = ("Executive Overview", "Acquisition", "Website Funnel", "Products & Refunds", "Data Guide")
needs_database = pytest.mark.skipif(not DEFAULT_DATABASE.is_file(), reason="the real Maven database is not built")


def test_every_page_has_three_examples_and_the_follow_up_has_both_turns():
    assert [len(examples_for(page)) for page in PAGES] == [3, 3, 3, 3, 3]
    follow_up = next(example for example in load_examples() if example["case_id"] == "F-D1")
    assert [turn["question"] for turn in follow_up["turns"]] == [
        "why did revenue go up so much in nov 2013 vs oct 2013", "Why did the order rate drop?"]


def test_showing_an_example_sets_the_period_comparison_basis_and_filters():
    example = next(example for example in load_examples() if example["case_id"] == "T2-09")

    state = control_state(example)

    assert state["global_date_window__value"] == "Custom"
    assert (state["global_custom_start__value"], state["global_custom_end__value"]) == ("2012-07", "2012-07")
    assert state["global_compare__value"] == "Previous period"
    assert (state["global_device__selected"], state["global_device__all"]) == (("desktop",), False)
    assert (state["global_source__selected"], state["global_source__all"]) == ((), True)
    assert control_state(next(example for example in load_examples() if example["case_id"] == "T2-06")) == {}


@needs_database
@pytest.mark.parametrize("example", load_examples(), ids=lambda example: example["case_id"])
def test_each_example_replays_to_the_answer_it_gave(example):
    turns = replay(example, example["page"], DEFAULT_DATABASE, validate_database(DEFAULT_DATABASE))

    assert len(turns) == len(example["turns"])
    for (question, result, _), stored in zip(turns, example["turns"]):
        assert question == stored["question"]
        assert result.status == stored["status"]
        if result.status != "definition":
            assert (result.answer or result.refusal) == stored["answer"]


@needs_database
def test_the_panel_shows_an_example_and_its_settings_without_a_model():
    def page(database_path):
        import streamlit as st

        from dashboard.agent_panel import EXAMPLES_MODEL, render_agent_panel
        from dashboard.models import DatePeriod, FilterSpec

        st.session_state.setdefault("agent_model_saved", EXAMPLES_MODEL)
        render_agent_panel(database_path, "Acquisition", DatePeriod.from_months("2014-05", "2014-05"),
                           "Previous period", FilterSpec(), {})

    app = AppTest.from_function(page, args=(str(DEFAULT_DATABASE),), default_timeout=60).run()
    assert not app.exception and len(app.chat_input) == 0
    app.selectbox[0].select("Why did revenue change here? (Jul 2012, previous period; devices: desktop)")
    next(button for button in app.button if button.label == "Show this example").click().run()

    assert not app.exception
    asked, result, caption = app.session_state["agent_thread"][0]
    assert asked == "Why did revenue change here?" and result.status == "report"
    assert caption.startswith("Example replay of recorded run T2-09")
    assert app.session_state["global_date_window__value"] == "Custom"
    assert any("Shapley value" in caption.value for caption in app.caption), "evidence says how it was calculated"

    app.selectbox[0].select(app.selectbox[0].options[1])
    next(button for button in app.button if button.label == "Show this example").click().run()
    assert len(app.session_state["agent_thread"]) == 1, "showing another example replaces the thread"


def test_every_evidence_table_says_how_it_is_calculated():
    from dashboard.agent_panel import EVIDENCE_METHODS
    from investigation.tools import TOOL_NAMES

    assert set(EVIDENCE_METHODS) == set(TOOL_NAMES)
    assert "Shapley" in EVIDENCE_METHODS["revenue_decomposition"]
