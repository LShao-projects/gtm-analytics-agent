"""Sentences code writes from evidence: fact templates, contributor choice, answer references and number formats."""

import pytest

from dashboard.ui import _format_exact_value
from investigation.context import resolve_scope
from investigation.evidence import EvidenceRegistry
from investigation.facts import (
    FACT_TEMPLATES,
    FactError,
    _format,
    compose_answer,
    offsetting_contributor,
    render_answer,
    render_claim,
    render_fact,
    row_shares,
    share_text,
)
from investigation.models import Claim, ResolvedScope
from investigation.tools import SUPPORTED_SEGMENT_DIMENSIONS, InvestigationTools


def _scope(
    question: str = "Why did gross revenue change from May 2014 to June 2014?", basis: str = "Gross", change: bool = True
):
    result = resolve_scope(question, revenue_basis=basis, asks_change=change)
    assert isinstance(result, ResolvedScope)
    return result


def _driver(name, contribution, current=None, comparison=None, value_format="currency"):
    return {
        "driver": name,
        "current": current,
        "comparison": comparison,
        "value_format": value_format,
        "contribution": contribution,
    }


def _decomposition(registry, observed, drivers):
    return registry.register(
        "revenue_decomposition",
        _scope(),
        {
            "revenue_basis": "Gross",
            "observed_change": observed,
            "contribution_sum": observed,
            "reconciliation_error": 0.0,
            "drivers": drivers,
        },
    )


def _segments(registry, observed, segments):
    return registry.register(
        "segment_contributions",
        _scope(),
        {
            "revenue_basis": "Gross",
            "dimension": "Traffic source",
            "observed_change": observed,
            "contribution_sum": observed,
            "reconciliation_error": 0.0,
            "segments": segments,
        },
    )


def _revenue_change(record):
    return render_fact(
        Claim("", "verified_fact", (record.evidence_id,), "revenue_change"), record
    )


def _primary(record):
    return render_fact(
        Claim("", "observed_contribution", (record.evidence_id,), "primary_contributor"),
        record,
    )


def _contribution(record, key):
    return render_fact(
        Claim("", "observed_contribution", (record.evidence_id,), "contribution", key),
        record,
    )


def test_revenue_change_is_rendered_from_the_summary_evidence(analytics_db):
    registry = EvidenceRegistry()
    tools = InvestigationTools(analytics_db, registry)

    both = tools.revenue_summary(_scope())
    single = tools.revenue_summary(_scope("What was gross revenue in June 2014?", change=False))

    assert _revenue_change(both) == (
        "Gross revenue was $0.00 in Jun 1–Jun 30, 2014 versus $130.00 in "
        "May 1–May 31, 2014, a change of -$130.00 (-100.00%)."
    )
    assert _revenue_change(single) == "Gross revenue was $0.00 in Jun 1–Jun 30, 2014."


def test_revenue_change_says_when_the_relative_change_is_unavailable():
    registry = EvidenceRegistry()
    record = registry.register(
        "revenue_summary",
        _scope("Why did net revenue change from May 2014 to June 2014?"),
        {
            "revenue_basis": "Net",
            "current_revenue": 50.0,
            "comparison_revenue": 0.0,
            "absolute_change": 50.0,
            "relative_change": None,
        },
    )

    assert _revenue_change(record) == (
        "Net revenue was $50.00 in Jun 1–Jun 30, 2014 versus $0.00 in "
        "May 1–May 31, 2014, a change of +$50.00 (relative change unavailable)."
    )


def test_driver_contribution_sentences_come_from_the_evidence(analytics_db):
    registry = EvidenceRegistry()
    net = InvestigationTools(analytics_db, registry).revenue_decomposition(
        _scope("Why did net revenue change from April 2014 to May 2014?", basis="Net")
    )
    record = _decomposition(
        registry,
        -100.0,
        [
            _driver("Sessions", -30.0, 90, 100, "integer"),
            _driver("Order rate", -60.0, 0.05, 0.06, "percent"),
            _driver("Order/session timing residual", -10.0),
        ],
    )

    assert _contribution(net, "Recorded-refund impact") == (
        "Recorded-refund impact contributed -$50.00 to the +$30.00 Net revenue change "
        "(value moved from $0.00 to $50.00)."
    )
    assert _contribution(record, "Order rate") == (
        "Order rate contributed -$60.00 to the -$100.00 Gross revenue change "
        "(value moved from 6.00% to 5.00%)."
    )
    assert _contribution(record, "Sessions") == (
        "Sessions contributed -$30.00 to the -$100.00 Gross revenue change "
        "(value moved from 100 to 90)."
    )
    assert _contribution(record, "Order/session timing residual") == (
        "Order/session timing residual contributed -$10.00 to the -$100.00 Gross "
        "revenue change."
    )


def test_segment_sentences_name_the_dimension_and_segment_revenue():
    registry = EvidenceRegistry()
    record = _segments(
        registry,
        -50.0,
        [
            {"segment": "Paid Search", "current": 100.0, "comparison": 160.0,
             "absolute_delta": -60.0, "share_of_total_delta": 1.2},
            {"segment": "Direct", "current": 50.0, "comparison": 40.0,
             "absolute_delta": 10.0, "share_of_total_delta": -0.2},
        ],
    )

    assert _contribution(record, "Paid Search") == (
        "Traffic source segment Paid Search contributed -$60.00 to the -$50.00 Gross "
        "revenue change (segment revenue moved from $160.00 to $100.00)."
    )
    assert _primary(record) == (
        "Traffic source segment Paid Search was the largest contributor in the "
        "direction of the -$50.00 Gross revenue change (-$60.00)."
    )


def _segment(name, delta):
    return {"segment": name, "current": 100.0 + delta, "comparison": 100.0,
            "absolute_delta": delta, "share_of_total_delta": None}


def test_offsetting_contributor_is_the_largest_move_against_at_least_a_tenth_of_the_change():
    registry = EvidenceRegistry()
    segments = _segments(
        registry, -100.0,
        [_segment("Paid Search", -120.0), _segment("Direct", 5.0), _segment("Organic Search", 15.0)],
    )
    below_a_tenth = _segments(registry, -100.0, [_segment("Paid Search", -105.0), _segment("Direct", 5.0)])
    drivers = _decomposition(registry, 10.0, [_driver("Sessions", 30.0), _driver("Order rate", -20.0)])
    flat = _decomposition(registry, 0.0, [_driver("Sessions", 5.0), _driver("Order rate", -5.0)])

    assert offsetting_contributor(segments) == "Organic Search"
    assert offsetting_contributor(below_a_tenth) is None
    assert offsetting_contributor(drivers) == "Order rate"
    assert offsetting_contributor(flat) is None


def test_primary_contributor_is_the_largest_one_moving_with_the_change():
    registry = EvidenceRegistry()
    record = _decomposition(
        registry,
        -100.0,
        [
            _driver("Sessions", -30.0),
            _driver("Order rate", -60.0),
            _driver("Gross AOV", -10.0),
        ],
    )

    assert _primary(record) == (
        "Order rate was the largest contributor in the direction of the -$100.00 "
        "Gross revenue change (-$60.00)."
    )


def test_primary_contributor_reports_a_larger_offsetting_contribution():
    registry = EvidenceRegistry()
    record = _decomposition(
        registry,
        1.0,
        [
            _driver("Sessions", -10.0),
            _driver("Order rate", 6.0),
            _driver("Gross AOV", 5.0),
        ],
    )

    assert _primary(record) == (
        "Order rate was the largest contributor in the direction of the +$1.00 "
        "Gross revenue change (+$6.00). A larger offsetting contribution came from "
        "Sessions (-$10.00)."
    )


@pytest.mark.parametrize(
    "observed, drivers, expected",
    [
        (
            0.0,
            [_driver("Sessions", 5.0), _driver("Order rate", -5.0)],
            "Gross revenue did not change.",
        ),
        (
            -10.0,
            [_driver("Sessions", -5.0), _driver("Order rate", -5.0)],
            "Sessions was the largest contributor in the direction of the -$10.00 "
            "Gross revenue change (-$5.00).",
        ),
        (
            -0.01,
            [_driver("Sessions", -0.004), _driver("Order rate", -0.003), _driver("Gross AOV", -0.003)],
            "No contributor moved in the direction of the -$0.01 Gross revenue change.",
        ),
    ],
    ids=["no change", "tie keeps evidence order", "only rounding-sized movements"],
)
def test_primary_contributor_edge_cases(observed, drivers, expected):
    record = _decomposition(EvidenceRegistry(), observed, drivers)

    assert _primary(record) == expected


def test_every_template_renders_for_every_registered_dimension(analytics_db):
    registry = EvidenceRegistry()
    tools = InvestigationTools(analytics_db, registry)
    scope = _scope("Why did gross revenue change from April 2014 to May 2014?")
    summary = tools.revenue_summary(scope)
    decomposition = tools.revenue_decomposition(scope)

    assert _revenue_change(summary)
    for record in [decomposition] + [
        tools.segment_contributions(scope, dimension=dimension)
        for dimension in SUPPORTED_SEGMENT_DIMENSIONS
    ]:
        assert _primary(record)
        payload = record.as_dict()
        for row in payload.get("drivers", []) + payload.get("segments", []):
            key = row.get("driver") or row.get("segment")
            assert _contribution(record, key)


def test_render_claim_returns_model_text_for_free_text_and_rejects_bad_references():
    registry = EvidenceRegistry()
    record = _decomposition(registry, -10.0, [_driver("Sessions", -10.0)])
    fact = Claim("", "observed_contribution", (record.evidence_id,), "primary_contributor")

    assert render_claim(Claim("A reading.", "interpretation"), registry) == "A reading."
    assert render_claim(fact, registry) == _primary(record)
    for bad, code in (
        (Claim("", "observed_contribution", (), "primary_contributor"), "fact_requires_single_evidence"),
        (Claim("", "observed_contribution", ("EV-999",), "primary_contributor"), "unknown_evidence_reference"),
    ):
        with pytest.raises(FactError) as error:
            render_claim(bad, registry)
        assert error.value.code == code


def test_malformed_evidence_is_reported_not_raised():
    registry = EvidenceRegistry()
    record = registry.register("revenue_summary", _scope(), {"revenue_basis": "Gross"})

    with pytest.raises(FactError) as error:
        _revenue_change(record)

    assert error.value.code == "invalid_evidence_schema"


def test_templates_declare_levels_that_the_validator_can_enforce():
    assert {name: template.level for name, template in FACT_TEMPLATES.items()} == {
        "revenue_change": "verified_fact",
        "contribution": "observed_contribution",
        "primary_contributor": "observed_contribution",
        "period_fact": "verified_fact",
    }


@pytest.mark.parametrize(
    "value, value_format",
    [
        (1234.5, "currency"),
        (-0.004, "currency"),
        (2_500_000, "currency"),
        (0.0712, "percent"),
        (12345, "integer"),
        (1.5, "decimal"),
        (None, "currency"),
    ],
)
def test_value_format_matches_the_dashboard_exact_display(value, value_format):
    assert _format(value, value_format) == _format_exact_value(value, value_format)


def test_branch_facts_name_the_step_or_product_that_moved_most(analytics_db):
    registry = EvidenceRegistry()
    tools = InvestigationTools(analytics_db, registry)
    scope = _scope("Why did net revenue change from April 2014 to May 2014?")
    funnel, refunds = tools.funnel_steps(scope), tools.product_refunds(scope)

    assert _primary(funnel) == (
        "Of the steps that moved with overall funnel conversion, Cart → Shipping moved most in percentage points: "
        "step conversion went from 100.00% to 66.67% (-33.33 pp)."
    )
    assert _primary(refunds) == "Recorded refunds changed most for Original Fuzzy: from $0.00 to $50.00 (+$50.00)."
    assert _contribution(funnel, "Landing → Products") == (
        "Step conversion for Landing → Products moved from 100.00% to 100.00% (+0.00 pp)."
    )


@pytest.mark.parametrize(
    "written, shown",
    [
        ("84.87% of the revenue rise of the rise", "84.87% of the revenue rise"),
        ("84.87% of the revenue rise in this increase", "84.87% of the revenue rise"),
        ("more than the whole revenue drop of the drop", "more than the whole revenue drop"),
        ("84.87% of the revenue rise, of which", "84.87% of the revenue rise, of which"),
    ],
)
def test_a_share_that_already_names_its_whole_is_not_followed_by_it_again(written, shown):
    from investigation.facts import _REPEATED_WHOLE

    assert _REPEATED_WHOLE.sub(r"\1", written) == shown


def test_answer_references_fill_signed_unsigned_share_and_period_values():
    registry = EvidenceRegistry()
    summary = registry.register("revenue_summary", _scope(), {
        "revenue_basis": "Gross", "current_revenue": 900.0, "comparison_revenue": 1000.0,
        "absolute_change": -100.0, "relative_change": -0.1})
    decomposition = _decomposition(registry, -100.0, [
        _driver("Order rate", -80.0, 0.05, 0.06, "percent"), _driver("Sessions", -20.0, 950, 1000, "integer")])
    funnel = registry.register("funnel_steps", _scope(), {
        "total_current": 0.05, "total_comparison": 0.06,
        "steps": [{"transition": "Cart → Shipping", "current": 0.6, "comparison": 0.65}]})
    text = ("Revenue fell {EV-001:size} to {EV-001:current}, mostly from order rate ({EV-002:Order rate}, "
            "{EV-002:order rate:from} to {EV-002:Order rate:to}); Cart → Shipping {EV-003:Cart → Shipping}.")

    assert (summary.evidence_id, decomposition.evidence_id, funnel.evidence_id) == ("EV-001", "EV-002", "EV-003")
    assert render_answer(text, registry) == (
        "Revenue fell $100.00 (10.00%) to $900.00, mostly from order rate (-$80.00, 6.00% to 5.00%); "
        "Cart → Shipping (-5.00 pp) [EV-001, EV-002, EV-003]."
    )
    assert render_answer("Cart → Shipping fell by {EV-003:Cart → Shipping}.", registry) == (
        "Cart → Shipping fell by 5.00 pp [EV-003]."
    )
    assert render_answer("Revenue fell by much less {EV-001:size}, the {EV-001:size} drop.", registry) == (
        "Revenue fell by much less ($100.00, 10.00%), the $100.00 (10.00%) drop [EV-001]."
    )
    with pytest.raises(FactError, match="lists no 'Visitors'"):
        render_answer("{EV-002:Visitors}", registry)
    assert render_answer("Revenue fell {EV-001:change}; order rate ({EV-002:Order rate}).", registry) == (
        "Revenue fell $100.00 (10.00%); order rate (-$80.00) [EV-001, EV-002]."
    ), "outside parentheses an amount has no sign; inside them it keeps its sign"
    assert render_answer("Order rate explains {EV-002:Order rate:share}.", registry) == (
        "Order rate explains 80.00% of the revenue drop [EV-002]."
    )
    assert render_answer(
        "The Cart → Shipping step moved most {EV-003}.\nSessions moved ({EV-002:Sessions}).", registry
    ) == "The Cart → Shipping step moved most [EV-003]. Sessions moved (-$20.00) [EV-002]."


def test_segments_share_the_change_and_funnel_steps_are_compared_in_points_only():
    registry = EvidenceRegistry()
    segments = registry.register("segment_contributions", _scope(), {
        "revenue_basis": "Gross", "dimension": "Session type", "observed_change": -100.0,
        "contribution_sum": -100.0, "reconciliation_error": 0.0,
        "segments": [{"segment": "New", "current": 0.0, "comparison": 120.0, "absolute_delta": -120.0},
                     {"segment": "Repeat", "current": 40.0, "comparison": 20.0, "absolute_delta": 20.0}]})
    funnel = registry.register("funnel_steps", _scope(), {
        "total_current": 0.6 * 0.4, "total_comparison": 0.8 * 0.5,
        "steps": [{"transition": "Cart → Shipping", "current": 0.6, "comparison": 0.8},
                  {"transition": "Billing → Thank-you", "current": 0.4, "comparison": 0.5}]})
    flat = registry.register("funnel_steps", _scope(), {
        "total_current": 0.4, "total_comparison": 0.4,
        "steps": [{"transition": "Cart → Shipping", "current": 0.8, "comparison": 0.8}]})

    assert row_shares(segments) == {"New": pytest.approx(1.2), "Repeat": pytest.approx(-0.2)}
    assert share_text(segments) == "Share of the revenue drop: New 120.00%, Repeat -20.00%."
    assert render_answer("New visitors ({EV-001:New:share}) and repeat visitors ({EV-001:Repeat}).", registry) == (
        "New visitors (more than the whole revenue drop) and repeat visitors (+$20.00) [EV-001]."
    )
    with pytest.raises(FactError, match="Repeat moved against the change; cite its amount"):
        render_answer("Repeat visitors gave {EV-001:Repeat:share}.", registry)
    assert row_shares(funnel) == {} and share_text(funnel) == ""
    with pytest.raises(FactError, match="Funnel steps are compared in percentage points"):
        render_answer(f"Cart → Shipping took {{{funnel.evidence_id}:Cart → Shipping:share}}.", registry)
    assert render_answer(f"The Cart → Shipping step fell {{{funnel.evidence_id}:Cart → Shipping:size}}.", registry) == (
        f"The Cart → Shipping step fell 20.00 pp [{funnel.evidence_id}]."
    )
    assert row_shares(flat) == {} and share_text(flat) == ""


def _summary(registry, current, comparison):
    return registry.register("revenue_summary", _scope(), {
        "revenue_basis": "Gross", "current_revenue": current, "comparison_revenue": comparison,
        "absolute_change": current - comparison, "relative_change": (current - comparison) / comparison})


def _claims(*records):
    summary, *rest = records
    return (Claim("", "verified_fact", (summary.evidence_id,), "revenue_change"),
            *(Claim("", "observed_contribution", (record.evidence_id,), "primary_contributor") for record in rest))


def test_code_names_every_part_when_a_part_against_the_change_is_larger():
    registry = EvidenceRegistry()
    summary = _summary(registry, 950.0, 1000.0)
    decomposition = _decomposition(registry, -50.0, [
        _driver("Sessions", -60.0, 90, 100, "integer"), _driver("Order rate", 70.0, 0.06, 0.05, "percent"),
        _driver("Gross AOV", -60.0, 9.0, 10.0)])

    answer = render_answer(compose_answer(_claims(summary, decomposition), registry), registry)

    assert answer.startswith(
        "Gross revenue fell $50.00 (5.00%): sessions (-$60.00) and average order value (-$60.00) outweighed "
        "the order rate (+$70.00)"
    )


def test_code_says_mostly_only_above_half_and_lists_what_offset_a_flat_change():
    registry = EvidenceRegistry()
    summary = _summary(registry, 900.0, 1000.0)
    split = _decomposition(registry, -100.0, [
        _driver("Sessions", -40.0, 90, 100, "integer"), _driver("Order rate", -35.0, 0.05, 0.06, "percent"),
        _driver("Gross AOV", -25.0, 9.0, 10.0)])
    flat_summary = _summary(registry, 1003.0, 1000.0)
    flat = _decomposition(registry, 3.0, [
        _driver("Sessions", 40.0, 110, 100, "integer"), _driver("Order rate", 13.0, 0.06, 0.05, "percent"),
        _driver("Gross AOV", -50.0, 9.0, 10.0)])

    assert "fell $100.00 (10.00%), and the largest part was that visits fell" in render_answer(
        compose_answer(_claims(summary, split), registry), registry)
    assert render_answer(compose_answer(_claims(flat_summary, flat), registry), registry).startswith(
        "Gross revenue was essentially flat, up $3.00 (0.30%): sessions (+$40.00) and the order rate (+$13.00) "
        "were offset by average order value (-$50.00)"
    )


def test_code_states_an_unavailable_split_and_a_refund_record_with_no_change():
    registry = EvidenceRegistry()
    summary = _summary(registry, 1200.0, 1000.0)
    unavailable = registry.register("revenue_decomposition", _scope(), {"revenue_basis": "Gross", "available": False})
    refunds = registry.register("product_refunds", _scope(), {
        "products": [{"product": "Original Fuzzy", "current": 0.0, "comparison": 0.0}]})

    answer = render_answer(compose_answer(_claims(summary), registry), registry)
    assert answer.startswith("Gross revenue rose $200.00 (20.00%), but the change cannot be split")
    assert unavailable.evidence_id in answer
    assert _primary(refunds) == "Recorded refunds did not change for any product."


def test_code_says_more_than_offset_when_the_opposing_segment_is_larger_and_names_a_zero_change():
    registry = EvidenceRegistry()
    summary = _summary(registry, 1080.0, 1000.0)
    traffic = registry.register("segment_contributions", _scope(), {
        "revenue_basis": "Gross", "dimension": "Traffic source", "observed_change": 80.0,
        "contribution_sum": 80.0, "reconciliation_error": 0.0,
        "segments": [{"segment": "Organic Search", "current": 1940.0, "comparison": 1000.0, "absolute_delta": 940.0},
                     {"segment": "Direct", "current": 1600.0, "comparison": 1000.0, "absolute_delta": 600.0},
                     {"segment": "Paid Search", "current": 540.0, "comparison": 2000.0, "absolute_delta": -1460.0}]})
    zero_summary = _summary(registry, 1000.0, 1000.0)
    zero = _decomposition(registry, 0.0, [
        _driver("Sessions", 195.0, 110, 100, "integer"), _driver("Order rate", -195.0, 0.05, 0.06, "percent"),
        _driver("Gross AOV", 0.0, 10.0, 10.0)])

    answer = render_answer(compose_answer(_claims(summary, traffic), registry), registry)
    assert "Organic Search traffic (+$940.00), more than offset by Paid Search traffic (-$1.46K)" in answer
    assert render_answer(compose_answer(_claims(zero_summary, zero), registry), registry).startswith(
        "Gross revenue did not change: sessions (+$195.00) and the order rate (-$195.00) cancelled out"
    )


def test_a_row_value_may_be_named_as_the_summary_names_periods():
    registry = EvidenceRegistry()
    segments = registry.register("segment_contributions", _scope(), {
        "revenue_basis": "Gross", "dimension": "Session type", "observed_change": -100.0,
        "contribution_sum": -100.0, "reconciliation_error": 0.0,
        "segments": [{"segment": "New", "current": 0.0, "comparison": 120.0, "absolute_delta": -120.0}]})
    ref = segments.evidence_id

    assert render_answer(f"New visitors fell from {{{ref}:New:comparison}} to {{{ref}:New:current}}.", registry) == \
        render_answer(f"New visitors fell from {{{ref}:New:from}} to {{{ref}:New:to}}.", registry)


def test_parentheses_that_held_only_citations_are_dropped():
    registry = EvidenceRegistry()
    _summary(registry, 130.0, 50.0)

    assert render_answer("Revenue rose {EV-001:size}, mostly from new traffic ({EV-001}, {EV-001}).", registry) == (
        "Revenue rose $80.00 (160.00%), mostly from new traffic [EV-001]."
    )
    assert render_answer("It cannot be split ({EV-001}).", registry) == "It cannot be split [EV-001]."


def test_a_share_that_already_names_its_revenue_or_refunds_is_not_followed_by_them_again():
    from investigation.facts import _REPEATED_SHARE

    assert _REPEATED_SHARE.sub(r"\1", "made up 92.93% of Gross revenue of gross revenue, ahead") == (
        "made up 92.93% of Gross revenue, ahead")
    assert _REPEATED_SHARE.sub(r"\1", "60.00% of recorded refunds of the total recorded refunds") == (
        "60.00% of recorded refunds")
    assert _REPEATED_SHARE.sub(r"\1", "92.93% of Gross revenue of mobile visitors") == (
        "92.93% of Gross revenue of mobile visitors")


def test_a_code_written_answer_about_a_measure_that_did_not_move_says_it_stayed():
    from investigation.facts import compose_answer

    registry = EvidenceRegistry()
    decomposition = _decomposition(registry, 10.0, [
        _driver("Order rate", 10.0, 0.06, 0.05, "percent"), _driver("Gross AOV", 0.0, 49.99, 49.99, "currency")])
    claims = (Claim("", "observed_contribution", (decomposition.evidence_id,), "primary_contributor"),)

    answer = compose_answer(claims, registry, focus="aov")
    assert answer.startswith(f"Average order value stayed at {{{decomposition.evidence_id}:Gross AOV:to}}")
    assert "fell" not in answer.splitlines()[0]


def test_a_measure_that_did_not_move_reads_at_its_value():
    from investigation.facts import _SAME_VALUE

    assert _SAME_VALUE.sub(r"at \1", "gross AOV was flat at $49.99 to $49.99, while") == "gross AOV was flat at $49.99, while"
    assert _SAME_VALUE.sub(r"at \1", "stayed from 7.57% to 7.57%.") == "stayed at 7.57%."
    assert _SAME_VALUE.sub(r"at \1", "rose from $49.99 to $49.999") == "rose from $49.99 to $49.999"
    assert _SAME_VALUE.sub(r"at \1", "rose from $4.95K to $4.95M") == "rose from $4.95K to $4.95M"


def test_a_unit_written_again_after_a_value_is_dropped():
    from investigation.facts import _UNIT_TWICE

    assert _UNIT_TWICE.sub(lambda m: m.group(1), "increased by 9.32 pp percentage points.") == "increased by 9.32 pp."
    assert _UNIT_TWICE.sub(lambda m: m.group(1), "at 7.57% percent") == "at 7.57%"


def test_a_share_in_parentheses_is_not_followed_by_its_whole_again():
    from investigation.facts import _REPEATED_SHARE

    assert _REPEATED_SHARE.sub(r"\1", "supplied (92.93% of Gross revenue) of gross revenue, ahead") == (
        "supplied (92.93% of Gross revenue), ahead")
