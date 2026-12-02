"""Renders fact claims and answer references from evidence records, so the figures an answer reports come from
evidence rather than from model text. Also composes the code-written answer and formats evidence rows."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Mapping

from investigation.evidence import EvidenceRecord, EvidenceRegistry
from investigation.models import FACT_LEVELS, Claim, ClaimLevel

# Contributions below half a cent are rounding noise, matching the evidence tolerance.
_NEGLIGIBLE = 0.005


class FactError(ValueError):
    """A fact claim or answer reference that cannot be rendered from its cited evidence."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _format(value: float | int | None, value_format: str = "decimal") -> str:
    """Format a value like the dashboard's exact-value display."""
    if value is None:
        return "Not available"
    if value_format == "currency":
        return f"{'-' if value < 0 else ''}${abs(value):,.2f}"
    if value_format == "percent":
        return f"{value:.2%}"
    if value_format == "integer":
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def number_text(value: float | int | None, value_format: str) -> str:
    """A value as an evidence line shows it, in any format an evidence value or a calculation takes: a difference of
    two rates ("pp") is shown in percentage points with its sign."""
    if value is None:
        return "Not available"
    if value_format == "pp":
        return f"{value * 100:+.2f} pp"
    return _format(value, value_format)


def _signed_money(value: float) -> str:
    return f"{'+' if value > 0 else ''}{_format(value, 'currency')}"


format_value = _format
signed_money = _signed_money


@dataclass(frozen=True)
class _Contributor:
    label: str
    contribution: float
    current: float | None
    comparison: float | None
    value_format: str


def _contributors(
    record: EvidenceRecord, payload: Mapping[str, object]
) -> list[_Contributor]:
    if record.tool_name == "revenue_decomposition":
        return [
            _Contributor(
                str(row["driver"]),
                float(row["contribution"]),
                row["current"],
                row["comparison"],
                str(row["value_format"]),
            )
            for row in payload["drivers"]
        ]
    return [
        _Contributor(
            str(row["segment"]),
            float(row["absolute_delta"]),
            float(row["current"]),
            float(row["comparison"]),
            "currency",
        )
        for row in payload["segments"]
    ]


def _subject(
    record: EvidenceRecord, payload: Mapping[str, object], row: _Contributor
) -> str:
    if record.tool_name == "segment_contributions":
        return f"{payload['dimension']} segment {row.label}"
    return row.label


def _movement(record: EvidenceRecord, row: _Contributor) -> str:
    if row.current is None or row.comparison is None:
        return ""
    what = "segment revenue" if record.tool_name == "segment_contributions" else "value"
    return (
        f" ({what} moved from {_format(row.comparison, row.value_format)}"
        f" to {_format(row.current, row.value_format)})"
    )


def _largest_against(rows: list[_Contributor], observed_change: float) -> _Contributor | None:
    direction = 1 if observed_change > 0 else -1
    against = [row for row in rows if row.contribution * direction < -_NEGLIGIBLE]
    return max(against, key=lambda row: abs(row.contribution), default=None)


def _primary_and_offset(
    rows: list[_Contributor], observed_change: float
) -> tuple[_Contributor | None, _Contributor | None]:
    """Largest contributor moving with the change, plus a larger opposing one if any."""
    direction = 1 if observed_change > 0 else -1
    with_change = [row for row in rows if row.contribution * direction > _NEGLIGIBLE]
    primary = max(with_change, key=lambda row: abs(row.contribution), default=None)
    largest_against = _largest_against(rows, observed_change)
    if largest_against is not None and (
        primary is None or abs(largest_against.contribution) > abs(primary.contribution)
    ):
        return primary, largest_against
    return primary, None


# A contributor moving against the change is worth naming when it offsets at least this share of it.
OFFSET_SHARE = 0.10


def offsetting_contributor(record: EvidenceRecord) -> str | None:
    """The decomposition term or segment that moved most against the change, if it offsets OFFSET_SHARE of it or more."""
    payload = record.as_dict()
    if record.tool_name not in ("revenue_decomposition", "segment_contributions") or payload.get("available") is False:
        return None
    observed = float(payload["observed_change"])
    if abs(observed) < _NEGLIGIBLE:
        return None
    row = _largest_against(_contributors(record, payload), observed)
    return row.label if row is not None and abs(row.contribution) >= OFFSET_SHARE * abs(observed) else None


_FILTER_WORDS = (
    ("traffic_sources", "{} traffic"),
    ("campaigns", "the {} campaign"),
    ("devices", "{} devices"),
    ("session_types", "{} sessions"),
    ("ad_contents", "ad content {}"),
    ("referrer_types", "{} referrals"),
)


def filter_phrase(filters) -> str:
    """The scope's filters as words after a revenue subject (" from Paid Social traffic"), or "" when unfiltered."""
    parts = []
    for field, pattern in _FILTER_WORDS:
        values = getattr(filters, field, None)
        if values is not None:
            parts.append(pattern.format(" or ".join(values) if values else "nothing"))
    return f" from {' and '.join(parts)}" if parts else ""


def _render_revenue_change(
    record: EvidenceRecord, payload: Mapping[str, object], key: str | None
) -> str:
    scope = record.scope
    text = (
        f"{payload['revenue_basis']} revenue{filter_phrase(scope.filters)} was "
        f"{_format(payload['current_revenue'], 'currency')} in {scope.current_period.label}"
    )
    if payload["comparison_revenue"] is None:
        return f"{text}."
    relative = payload["relative_change"]
    relative_text = (
        f"{relative:+.2%}" if relative is not None else "relative change unavailable"
    )
    return (
        f"{text} versus {_format(payload['comparison_revenue'], 'currency')} in "
        f"{scope.comparison_period.label}, a change of "
        f"{_signed_money(payload['absolute_change'])} ({relative_text})."
    )


UNAVAILABLE_DECOMPOSITION = (
    "The change cannot be decomposed because a period has no sessions or no orders."
)
BRANCH_TOOLS = ("funnel_steps", "product_refunds")


def _branch_rows(record: EvidenceRecord, payload: Mapping[str, object]) -> list[_Contributor]:
    """Funnel steps (step conversion) or products (recorded refunds) with both period values."""
    if record.tool_name == "funnel_steps":
        rows, label, value_format = payload["steps"], "transition", "percent"
    else:
        rows, label, value_format = payload["products"], "product", "currency"
    return [
        _Contributor(
            str(row[label]),
            float(row["current"]) - float(row["comparison"]),
            row["current"],
            row["comparison"],
            value_format,
        )
        for row in rows
        if row["current"] is not None and row["comparison"] is not None
    ]


def branch_primary(record: EvidenceRecord, payload: Mapping[str, object]) -> _Contributor | None:
    """The funnel step that moved most in percentage points with overall funnel conversion, or the product whose
    refunds moved most."""
    rows = _branch_rows(record, payload)
    if record.tool_name == "funnel_steps":
        now, before = payload["total_current"], payload["total_comparison"]
        if now is None or before is None or now == before:
            return None
        direction = 1 if now > before else -1
        rows = [row for row in rows if row.contribution * direction > 0]
    else:
        rows = [row for row in rows if abs(row.contribution) > _NEGLIGIBLE]
    return max(rows, key=lambda row: abs(row.contribution), default=None)


def _branch_movement(row: _Contributor) -> str:
    change = f"{row.contribution * 100:+.2f} pp" if row.value_format == "percent" else _signed_money(row.contribution)
    return (
        f"from {_format(row.comparison, row.value_format)} to "
        f"{_format(row.current, row.value_format)} ({change})"
    )


def _render_branch_contribution(record: EvidenceRecord, payload: Mapping[str, object], key: str | None) -> str:
    row = next((row for row in _branch_rows(record, payload) if row.label == key), None)
    if row is None:
        raise FactError("unknown_fact_key", f"Evidence has no step or product named {key!r}")
    what = "Step conversion for" if record.tool_name == "funnel_steps" else "Recorded refunds for"
    return f"{what} {row.label} moved {_branch_movement(row)}."


def _render_branch_primary(record: EvidenceRecord, payload: Mapping[str, object]) -> str:
    row = branch_primary(record, payload)
    if record.tool_name == "funnel_steps":
        if row is None:
            return "No funnel step moved in the direction of the overall funnel conversion change."
        return (f"Of the steps that moved with overall funnel conversion, {row.label} moved most in percentage points: "
                f"step conversion went {_branch_movement(row)}.")
    if row is None:
        return "Recorded refunds did not change for any product."
    return f"Recorded refunds changed most for {row.label}: {_branch_movement(row)}."


def _require_decomposition(payload: Mapping[str, object]) -> None:
    if payload.get("available") is False:
        raise FactError("decomposition_unavailable", UNAVAILABLE_DECOMPOSITION)


def _render_contribution(
    record: EvidenceRecord, payload: Mapping[str, object], key: str | None
) -> str:
    _require_decomposition(payload)
    if record.tool_name in BRANCH_TOOLS:
        return _render_branch_contribution(record, payload, key)
    row = next((row for row in _contributors(record, payload) if row.label == key), None)
    if row is None:
        raise FactError("unknown_fact_key", f"Evidence has no contributor named {key!r}")
    return (
        f"{_subject(record, payload, row)} contributed "
        f"{_signed_money(row.contribution)} to the "
        f"{_signed_money(float(payload['observed_change']))} "
        f"{payload['revenue_basis']} revenue change{_movement(record, row)}."
    )


def _render_primary_contributor(
    record: EvidenceRecord, payload: Mapping[str, object], key: str | None
) -> str:
    _require_decomposition(payload)
    if record.tool_name in BRANCH_TOOLS:
        return _render_branch_primary(record, payload)
    observed = float(payload["observed_change"])
    basis = payload["revenue_basis"]
    if abs(observed) < _NEGLIGIBLE:
        return f"{basis} revenue did not change."
    primary, offset = _primary_and_offset(_contributors(record, payload), observed)
    if primary is None:
        return (
            f"No contributor moved in the direction of the "
            f"{_signed_money(observed)} {basis} revenue change."
        )
    text = (
        f"{_subject(record, payload, primary)} was the largest contributor in the "
        f"direction of the {_signed_money(observed)} {basis} revenue change "
        f"({_signed_money(primary.contribution)})."
    )
    if offset is not None:
        text += (
            f" A larger offsetting contribution came from "
            f"{_subject(record, payload, offset)} ({_signed_money(offset.contribution)})."
        )
    return text


@dataclass(frozen=True)
class FactTemplate:
    """One kind of fact claim: the claim level it must have, the tools whose evidence it may cite, whether it takes a
    key, and the function that renders its sentence."""

    level: ClaimLevel
    tools: tuple[str, ...]
    needs_key: bool
    render: Callable[[EvidenceRecord, Mapping[str, object], str | None], str]


FACT_TEMPLATES: Mapping[str, FactTemplate] = {
    "revenue_change": FactTemplate(
        "verified_fact", ("revenue_summary",), False, _render_revenue_change
    ),
    "contribution": FactTemplate(
        "observed_contribution",
        ("revenue_decomposition", "segment_contributions", *BRANCH_TOOLS),
        True,
        _render_contribution,
    ),
    "primary_contributor": FactTemplate(
        "observed_contribution",
        ("revenue_decomposition", "segment_contributions", *BRANCH_TOOLS),
        False,
        _render_primary_contributor,
    ),
}


def render_fact(claim: Claim, record: EvidenceRecord) -> str:
    """Render a fact claim from its single evidence record, or raise FactError."""
    template = FACT_TEMPLATES.get(claim.fact or "")
    if template is None:
        raise FactError(
            "unknown_fact_kind",
            f"Fact claims must name one of {sorted(FACT_TEMPLATES)}",
        )
    if claim.level != template.level:
        raise FactError("fact_level_mismatch", f"{claim.fact} is a {template.level} claim")
    if record.tool_name not in template.tools:
        raise FactError(
            "evidence_tool_mismatch",
            f"{claim.fact} needs evidence from {', '.join(template.tools)}",
        )
    if template.needs_key and not claim.key:
        raise FactError("fact_key_required", f"{claim.fact} needs a key")
    if not template.needs_key and claim.key:
        raise FactError("unexpected_fact_key", f"{claim.fact} takes no key")
    try:
        return template.render(record, record.as_dict(), claim.key)
    except FactError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise FactError(
            "invalid_evidence_schema", "Evidence payload cannot be rendered"
        ) from error


def render_claim(claim: Claim, registry: EvidenceRegistry) -> str:
    """Return the report sentence: rendered for facts, the model's text otherwise."""
    if claim.level not in FACT_LEVELS:
        return claim.text
    if len(claim.evidence_ids) != 1:
        raise FactError(
            "fact_requires_single_evidence",
            "A fact claim cites exactly one evidence record",
        )
    record = registry.get(claim.evidence_ids[0])
    if record is None:
        raise FactError(
            "unknown_evidence_reference", f"Unknown evidence: {claim.evidence_ids[0]}"
        )
    return render_fact(claim, record)


# An answer writes each figure as a reference, such as {EV-001:change}, {EV-002:Order rate:from} or
# {EV-003:Paid Search:share}; a bare {EV-003} cites a record without naming a figure from it. ":change" is signed and
# ":size" is unsigned. Outside parentheses a change is shown without its sign, because the sentence says the direction
# in words ("fell $8.94K"); inside parentheses it keeps its sign ("Paid Search traffic (-$7.00K)").
REFERENCE = re.compile(r"\{(EV-\d+)(?::([^{}]+))?\}")
# The measures the revenue summary records for each period, as the Executive Overview cards show them: the name a
# reference uses (with comparison_ in front for the comparison period), the summary's key, the format and the words.
SUMMARY_MEASURES = {
    "sessions": ("sessions", "integer", "sessions"),
    "orders": ("orders", "integer", "orders"),
    "order_rate": ("conversion_rate", "percent", "order rate"),
    "aov": ("aov", "currency", "average order value"),
    "gross_revenue": ("gross_revenue", "currency", "gross revenue"),
    "net_revenue": ("net_revenue", "currency", "net revenue"),
    "recorded_refunds": ("refund_amount", "currency", "recorded refunds"),
    "refund_event_ratio": ("refund_rate", "percent", "refund event ratio"),
    "gross_margin": ("gross_margin", "currency", "gross margin"),
    "margin_after_refunds": ("margin_after_recorded_refunds", "currency", "margin after recorded refunds"),
}
REFERENCE_FIELDS = {
    "revenue_summary": ("change", "size", "current", "comparison", *SUMMARY_MEASURES,
                        *(f"comparison_{name}" for name in SUMMARY_MEASURES)),
    "rows": ("change", "size", "from", "to", "share"),
}
# The funnel's overall observed conversion (sessions that reached the thank-you page ÷ landing sessions), cited as a
# row of funnel evidence: {EV-002:overall:from} in a comparison, {EV-003:overall} in one period.
OVERALL = "overall"
# A row's value in the comparison or the current period may also be named as the summary names them.
ROW_FIELD_ALIASES = {"comparison": "from", "current": "to"}


def row_shares(record: EvidenceRecord) -> dict[str, float]:
    """Each row's share of the change its record explains ({} when there is no change to share).

    Decomposition terms and segments share the revenue change, and products share the change in recorded refunds,
    because their changes add up to it. Funnel steps have no shares: they are compared in percentage points, the
    measure their primary step is chosen by.
    """
    payload = record.as_dict()
    if payload.get("available") is False:
        return {}
    if record.tool_name in ("revenue_decomposition", "segment_contributions"):
        rows = _contributors(record, payload)
        total = float(payload["observed_change"])
    elif record.tool_name == "product_refunds":
        rows = _branch_rows(record, payload)
        total = sum(row.contribution for row in rows)
    else:
        return {}
    if abs(total) < 1e-9:
        return {}
    return {row.label: row.contribution / total for row in rows}


def shared_change(record: EvidenceRecord) -> str:
    """What a record's shares divide, in words: "revenue drop", "order-rate rise" or "refund rise"."""
    payload = record.as_dict()
    if record.tool_name == "funnel_steps":
        measure, rising = "order-rate", payload["total_current"] > payload["total_comparison"]
    elif record.tool_name == "product_refunds":
        measure, rising = "refund", sum(row.contribution for row in _branch_rows(record, payload)) > 0
    else:
        measure, rising = "revenue", float(payload["observed_change"]) > 0
    return f"{measure} {'rise' if rising else 'drop'}"


def _percent(share: float) -> str:
    return f"{0.0 if abs(share) < 0.00005 else share:.2%}"


def share_phrase(share: float, change: str) -> str:
    """A share in words that say what it is a share of; a share beyond the whole change says so."""
    if share > 1.005:
        return f"more than the whole {change}"
    return f"{_percent(share)} of the {change}"


def share_text(record: EvidenceRecord) -> str:
    """The rows' shares of the change as one evidence sentence ("" when there are none)."""
    shares = row_shares(record)
    if not shares:
        return ""
    listed = ", ".join(f"{label} {_percent(share)}" for label, share in shares.items())
    return f"Share of the {shared_change(record)}: {listed}."


def _unsigned(text: str) -> str:
    return text.lstrip("+-")


def approx(value: float | int | None, value_format: str = "currency") -> str:
    """A value in the dashboard's compact display ($8.94K, 7.57%); exact values stay in the evidence tables."""
    if value is None:
        return "Not available"
    if value_format == "currency":
        size = abs(value)
        if size >= 1_000_000:
            text = f"${size / 1_000_000:.2f}M"
        elif size >= 1_000:
            text = f"${size / 1_000:.2f}K"
        else:
            text = f"${size:,.2f}"
        return f"-{text}" if value < 0 else text
    if value_format == "percent":
        return f"{value:.2%}"
    if value_format == "integer":
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def _approx_signed(value: float) -> str:
    return f"{'+' if value > 0 else ''}{approx(value, 'currency')}"


_PERIOD_WORDS = ("from", "to", "comparison", "current")


def summary_field(parts: list[str]) -> str | None:
    """The summary field a reference names: {EV-001:aov} and {EV-001:comparison_aov}, or the same measure written like a
    row with its period in either order, {EV-001:aov:from} or {EV-001:comparison:aov} for the comparison period and
    {EV-001:aov:to} for the current one (revenue itself as {EV-001:revenue:from}); {EV-001:aov:change} and
    {EV-001:aov:size} name the measure's own change between the periods, returned as "aov:change" and "aov:size".
    None when it names no summary field."""
    if len(parts) == 1 and parts[0] in REFERENCE_FIELDS["revenue_summary"]:
        return parts[0]
    if len(parts) != 2:
        return None
    measure, side = parts
    if measure in _PERIOD_WORDS and side not in _PERIOD_WORDS:
        measure, side = side, measure
    if measure not in SUMMARY_MEASURES and measure != "revenue":
        return None
    if side in ("change", "size"):
        return f"{measure}:{side}"
    side = ROW_FIELD_ALIASES.get(side, side)
    if side not in ("from", "to"):
        return None
    if measure == "revenue":
        return "comparison" if side == "from" else "current"
    return f"comparison_{measure}" if side == "from" else measure


def _summary_change(payload: Mapping[str, object], field: str) -> tuple[float | None, str]:
    """A summary measure's own change between the periods ("aov:change") and the format it is shown in: a rate's
    change in percentage points; None when a period has no value."""
    measure, kind = field.split(":")
    if measure == "revenue":
        current, comparison, value_format = payload["current_revenue"], payload["comparison_revenue"], "currency"
    else:
        current, value_format = summary_measure(payload, measure)
        comparison, _ = summary_measure(payload, f"comparison_{measure}")
    if current is None or comparison is None:
        return None, value_format
    change = float(current) - float(comparison)
    return (abs(change) if kind == "size" else change), "pp" if value_format == "percent" else value_format


def summary_measure(payload: Mapping[str, object], field: str) -> tuple[float | int | None, str]:
    """A summary measure's exact value and format, such as ("comparison_orders") → (8562, "integer"); None when the
    measure has no value (an order rate with no sessions). FactError when the summary has no comparison period."""
    side, name = ("comparison", field[len("comparison_"):]) if field.startswith("comparison_") else ("current", field)
    key, value_format, _ = SUMMARY_MEASURES[name]
    values = payload.get(side)
    if not values:
        raise FactError("no_comparison", "The revenue summary has no comparison period")
    return values.get(key), value_format


def _summary_value(payload: Mapping[str, object], field: str) -> str:
    if ":" in field:
        change, value_format = _summary_change(payload, field)
        signed = field.endswith(":change")
        if change is None:
            return "Not available"
        if value_format == "pp":
            return number_text(change, "pp") if signed else _unsigned(number_text(change, "pp"))
        if value_format == "currency":
            return _approx_signed(change) if signed else approx(change, "currency")
        return f"{change:+,.0f}" if signed else f"{change:,.0f}"
    if field not in ("change", "size", "current", "comparison"):
        value, value_format = summary_measure(payload, field)
        return approx(value, value_format)
    if field in ("change", "size"):
        if payload["absolute_change"] is None:
            raise FactError("no_comparison", "The revenue summary has no comparison period")
        relative = payload["relative_change"]
        if field == "size":
            return (f"{approx(abs(payload['absolute_change']))} "
                    f"({f'{abs(relative):.2%}' if relative is not None else 'from zero'})")
        return (f"{_approx_signed(payload['absolute_change'])} "
                f"({f'{relative:+.2%}' if relative is not None else 'from zero'})")
    value = payload[f"{field}_revenue"]
    if value is None:
        raise FactError("no_comparison", "The revenue summary has no comparison period")
    return approx(value, "currency")


def _row_value(record: EvidenceRecord, payload: Mapping[str, object], label: str, field: str) -> str:
    _require_decomposition(payload)
    rows = _branch_rows(record, payload) if record.tool_name in BRANCH_TOOLS else _contributors(record, payload)
    row = next((row for row in rows if row.label == label), None)
    if row is None:
        row = next((row for row in rows if row.label.casefold() == label.casefold()), None)
    if row is None:
        raise FactError("unknown_fact_key", f"{record.evidence_id} lists no {label!r}")
    if field == "share":
        if record.tool_name == "funnel_steps":
            raise FactError(
                "no_share",
                f"Funnel steps are compared in percentage points; cite the step's change, as in "
                f"{{{record.evidence_id}:{row.label}}}",
            )
        share = row_shares(record).get(row.label)
        if share is None:
            raise FactError("no_share", f"{record.evidence_id} has no change to share")
        if share < -0.005:
            raise FactError(
                "share_against_change",
                f"{row.label} moved against the change; cite its amount, as in {{{record.evidence_id}:{row.label}}}",
            )
        return share_phrase(share, shared_change(record))
    if field in ("change", "size"):
        change = f"{row.contribution * 100:+.2f} pp" if record.tool_name == "funnel_steps" else _approx_signed(row.contribution)
        return _unsigned(change) if field == "size" else change
    return approx(row.comparison if field == "from" else row.current, row.value_format)


# A full stop inside these does not end a sentence.
_ABBREVIATION = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|vs|e\.g|i\.e|etc)$", re.IGNORECASE)


def one_sentence_per_item(text: str, registry: EvidenceRegistry) -> str:
    """The answer with each item that holds several sentences split into one item per sentence. A full stop inside a
    reference, a row label ("The Original Mr. Fuzzy") or an abbreviation does not end a sentence."""
    labels = {label for record in registry.records for label in row_labels(record)}
    items: list[str] = []
    for line in text.splitlines():
        protected = [match.span() for match in REFERENCE.finditer(line)]
        for label in labels:
            protected += [match.span() for match in re.finditer(re.escape(label), line, re.IGNORECASE)]
        start = 0
        for end in re.finditer(r"[.!?]\s+(?=[A-Z])", line):
            if any(left <= end.start() < right for left, right in protected) or _ABBREVIATION.search(line[:end.start()]):
                continue
            items.append(line[start:end.start() + 1].strip())
            start = end.end()
        items.append(line[start:].strip())
    return "\n".join(item for item in items if item)


def tidy_references(text: str, registry: EvidenceRegistry) -> str:
    """The answer with a measure word dropped from references that repeat it inside a row of a comparison record:
    {EV-002:Shipping → Billing:conversion:from} is {EV-002:Shipping → Billing:from}, since a funnel step's row already
    is its conversion. Other references are left as written."""
    def tidy(match: re.Match[str]) -> str:
        """The matched reference with the word between its row label and its field dropped, or unchanged."""
        record = registry.get(match.group(1))
        parts = [part.strip() for part in (match.group(2) or "").split(":")]
        if (record is None or record.tool_name in PERIOD_TOOLS or record.tool_name == "revenue_summary"
                or len(parts) != 3 or parts[2] not in REFERENCE_FIELDS["rows"]
                or parts[0].casefold() not in {label.casefold() for label in row_labels(record)}):
            return match.group(0)
        return f"{{{match.group(1)}:{parts[0]}:{parts[2]}}}"

    return REFERENCE.sub(tidy, text)


def calculation_text(value: float | None, unit: str) -> str:
    """A calculated value in the dashboard's display: a ratio as a percentage, a difference of rates in percentage
    points, an amount in its compact form ($8.94K); "Not available" when a divisor was zero."""
    if value is None:
        return "Not available"
    if unit == "pp":
        return number_text(value, "pp")
    return approx(value, unit if unit in ("currency", "percent", "integer") else "decimal")


def _overall_value(record: EvidenceRecord, payload: Mapping[str, object], field: str) -> str:
    """The funnel's overall observed conversion in a funnel_steps record: :from and :to in each period, the plain
    reference its change in percentage points."""
    current, comparison = payload.get("total_current"), payload.get("total_comparison")
    if field in ("from", "to"):
        return approx(comparison if field == "from" else current, "percent")
    if field in ("change", "size"):
        if current is None or comparison is None:
            raise FactError("no_value", f"{record.evidence_id} has no overall conversion in one of the periods")
        change = number_text(float(current) - float(comparison), "pp")
        return _unsigned(change) if field == "size" else change
    raise FactError("unknown_reference_field", f"{{{record.evidence_id}:{OVERALL}}} takes :from, :to or :size")


def reference_value(record: EvidenceRecord, path: str | None) -> str:
    """The rendered value one answer reference points at ("" for a bare citation), or FactError."""
    if path is None:
        return ""
    if record.tool_name in PERIOD_TOOLS:
        try:
            return period_reference_value(record, path)
        except FactError:
            raise
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise FactError("invalid_evidence_schema", "Evidence payload cannot be rendered") from error
    payload = record.as_dict()
    parts = [part.strip() for part in path.split(":")]
    if record.tool_name == "calculate":
        if parts != ["value"]:
            raise FactError("unknown_reference_field", f"{record.evidence_id} takes :value, as in {{{record.evidence_id}:value}}")
        return calculation_text(payload["value"], str(payload["unit"]))
    if record.tool_name == "revenue_summary":
        field = summary_field(parts)
        if field is None:
            raise FactError(
                "unknown_reference_field",
                f"{record.evidence_id} takes {', '.join(REFERENCE_FIELDS['revenue_summary'])}",
            )
        return _summary_value(payload, field)
    field = ROW_FIELD_ALIASES.get(parts[1], parts[1]) if len(parts) > 1 else "change"
    if record.tool_name == "funnel_steps" and parts[0].casefold() == OVERALL and len(parts) <= 2:
        return _overall_value(record, payload, field)
    if len(parts) > 2 or field not in REFERENCE_FIELDS["rows"]:
        raise FactError(
            "unknown_reference_field", f"{record.evidence_id} references end in :size, :from, :to, :share or nothing"
        )
    try:
        return _row_value(record, payload, parts[0], field)
    except FactError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise FactError("invalid_evidence_schema", "Evidence payload cannot be rendered") from error


def reference_number(record: EvidenceRecord, path: str | None) -> tuple[float | int | None, str]:
    """The exact number one reference points at and its format, for arithmetic on evidence: the same references an
    answer cites, read as numbers. None when the value does not exist (a rate with no sessions); FactError when the
    reference names no number (a bare citation, a month) or nothing in the record."""
    eid = record.evidence_id
    if not path:
        raise FactError("no_value", f"{{{eid}}} names no value; name the value, as in {{{eid}:change}}")
    payload = record.as_dict()
    parts = [part.strip() for part in path.split(":")]
    tool = record.tool_name
    if tool == "calculate":
        if parts != ["value"]:
            raise FactError("unknown_reference_field", f"{eid} takes :value")
        return payload["value"], str(payload["unit"])
    if tool == "revenue_summary":
        field = summary_field(parts)
        if field is None:
            raise FactError("unknown_reference_field", f"{eid} takes {', '.join(REFERENCE_FIELDS['revenue_summary'])}")
        if field in ("current", "comparison"):
            return payload[f"{field}_revenue"], "currency"
        if field in ("change", "size"):
            change = payload["absolute_change"]
            return (abs(change) if field == "size" and change is not None else change), "currency"
        if ":" in field:
            return _summary_change(payload, field)
        return summary_measure(payload, field)
    if tool == "revenue_trend":
        row, field = split_reference(path, tool)
        point = row.casefold()
        if point in TREND_POINTS and point not in TREND_MOVES and field in ("", "value"):
            return payload[point]["revenue"], "currency"
        if point in TREND_MOVES:
            move = _moves(record, payload, point)
            if field in ("", "change", "value", "size"):
                change = float(move["change"])
                return (abs(change) if field == "size" else change), "currency"
            if field in ("from", "comparison", "to", "current"):
                return move["comparison" if field in ("from", "comparison") else "current"], "currency"
        raise FactError("unknown_reference_field", f"A calculation reads a trend point's revenue ({{{eid}:peak}}) or a "
                                                   f"move's change, :from or :to ({{{eid}:drop:from}})")
    if tool in PERIOD_TOOLS:
        row, field = split_reference(path, tool)
        rows_key, label_key, default, fields = BREAKDOWN_FIELDS[tool]
        if tool == "funnel_breakdown" and row.casefold() == OVERALL:
            return payload.get("total_conversion"), "percent"
        if row.casefold() == "total" and "total" in payload and field in ("", "value"):
            return payload["total"], "currency"
        item = _breakdown_row(payload[rows_key], label_key, row)
        if item is None:
            raise FactError("unknown_fact_key", f"{eid} lists no {row!r}")
        name = default if field in ("", "value") else field
        if name not in fields:
            raise FactError("unknown_reference_field", f"{eid} rows take {', '.join(':' + item for item in fields)}")
        return item.get(name), "percent" if name == "share" else _FIELD_FORMATS[name].replace("signed_", "")
    field = ROW_FIELD_ALIASES.get(parts[1], parts[1]) if len(parts) > 1 else "change"
    if len(parts) > 2 or field not in REFERENCE_FIELDS["rows"]:
        raise FactError("unknown_reference_field", f"{eid} references end in :from, :to, :size, :share or nothing")
    if tool == "funnel_steps" and parts[0].casefold() == OVERALL:
        current, comparison = payload.get("total_current"), payload.get("total_comparison")
        if field in ("from", "to"):
            return (comparison if field == "from" else current), "percent"
        if field in ("change", "size") and current is not None and comparison is not None:
            change = float(current) - float(comparison)
            return (abs(change) if field == "size" else change), "pp"
        return None, "pp"
    _require_decomposition(payload)
    rows = _branch_rows(record, payload) if tool in BRANCH_TOOLS else _contributors(record, payload)
    found = next((row for row in rows if row.label.casefold() == parts[0].casefold()), None)
    if found is None:
        raise FactError("unknown_fact_key", f"{eid} lists no {parts[0]!r}")
    if field in ("from", "to"):
        return (found.comparison if field == "from" else found.current), found.value_format
    if field == "share":
        return row_shares(record).get(found.label), "percent"
    unit = "pp" if tool == "funnel_steps" else "currency"
    return (abs(found.contribution) if field == "size" else found.contribution), unit


def calculation_line(payload: Mapping[str, object]) -> str:
    """A calculation as its evidence line shows it: what it gives, the formula with each input's value, the result."""
    return f"{payload['label']} = {payload['shown']} = {number_text(payload['value'], str(payload['unit']))}"


_ROW_KEYS = {
    "revenue_decomposition": ("drivers", "driver"),
    "segment_contributions": ("segments", "segment"),
    "funnel_steps": ("steps", "transition"),
    "product_refunds": ("products", "product"),
    "segment_breakdown": ("segments", "segment"),
    "funnel_breakdown": ("steps", "transition"),
    "product_breakdown": ("products", "product"),
}


def row_labels(record: EvidenceRecord) -> list[str]:
    """The labels of a record's rows, as its evidence line and answer references name them."""
    payload = record.as_dict()
    if record.tool_name not in _ROW_KEYS or payload.get("available") is False:
        return []
    rows, label = _ROW_KEYS[record.tool_name]
    return [str(row[label]) for row in payload.get(rows) or []]


def answer_sentences(text: str) -> list[str]:
    """The answer's sentences: one per line, as the writer gave them."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def cited_records(sentence: str) -> list[str]:
    """The evidence IDs a sentence references, in order of first use."""
    return list(dict.fromkeys(match.group(1) for match in REFERENCE.finditer(sentence)))


def cite(sentence: str, evidence_ids) -> str:
    """The sentence with its evidence IDs in brackets before its closing punctuation."""
    ids = list(dict.fromkeys(evidence_ids))
    if not ids:
        return sentence
    text = sentence.rstrip()
    marker = f" [{', '.join(ids)}]"
    if not text:
        return marker.strip()
    return f"{text[:-1].rstrip()}{marker}{text[-1]}" if text[-1] in ".!?" else f"{text}{marker}"


def _unsigned_path(record: EvidenceRecord, path: str | None) -> str | None:
    """The same reference asking for its value without a sign."""
    if path is None or record.tool_name == "calculate":
        return path
    if record.tool_name in PERIOD_TOOLS:
        return period_unsigned_path(path, record.tool_name)
    parts = [part.strip() for part in path.split(":")]
    if record.tool_name == "revenue_summary":
        if parts == ["change"]:
            return "size"
        field = summary_field(parts)
        return f"{field.split(':')[0]}:size" if field and field.endswith(":change") else path
    if len(parts) == 1 or parts[1] == "change":
        return f"{parts[0]}:size"
    return path


# Words a figure can follow directly ("rose by $8.94K", "the $8.94K drop", "added $8.94K"). After any other word, such
# as a row label or a measure ("gross margin $5.70K"), the figure is put in parentheses with its sign.
_LEADS_INTO_FIGURE = frozenset("""
    to from of by at for in on with and or versus vs than about around nearly roughly almost only just over under up down
    back between a an the was were is are be being been added adding add adds took taking take takes cost costs costing
    rose rising rise rises fell falling fall falls grew growing grow dropped dropping drop contributed contributing
    contributes increased decreased jumped reached reaching totaling totalling generating generated explains explained
    loses lost losing gained gaining gain gains earned brought bringing saw had has accounting accounts worth slipped
    climbed moved improved offset sold bought peaked ended started hit while against moving improving declining
    slipping climbing hitting behind above below near plus minus supplied supplying provided providing represented
    representing accounted comprised making made alongside sent sending including
""".split())


def _follows_a_word(before: str) -> bool:
    """Whether the text before a figure ends in a word that cannot lead into it, so the figure needs parentheses."""
    tail = re.search(r"([\w'’.-]+)\s*$", before)
    if tail is None or not before.rstrip() or before.rstrip()[-1] in "([{:,;—–-+$":
        return False
    return tail.group(1).casefold().rstrip(".") not in _LEADS_INTO_FIGURE


_CHANGE_WORD = r"(?:rise|drop|increase|decrease|decline|change|growth|fall|gain|jump|move)s?"
_REPEATED_WHOLE = re.compile(
    rf"((?:% of the|whole) [\w-]+(?: [\w-]+)*? {_CHANGE_WORD})\s+(?:of|in) (?:the|this|that) "
    rf"(?:[\w-]+ ){{0,2}}{_CHANGE_WORD}\b"
)


# A unit the value already carries, written again in words after it: "9.32 pp percentage points", "7.57% percent".
_UNIT_TWICE = re.compile(r"(\bpp|%)\s+(?:percentage\s+points?|percent|pp\b)", re.IGNORECASE)
# A measure that did not move reads "at $49.99", not "from $49.99 to $49.99" or "at $49.99 to $49.99".
_SAME_VALUE = re.compile(r"\b(?:from|at)\s+(\$?-?[\d,]+(?:\.\d+)?[KM%]?(?:\s?pp)?)\s+to\s+\1(?![\w%]|\.\d)")
# A breakdown share already names its whole ("92.93% of Gross revenue"), so "of gross revenue" after it is dropped.
_REPEATED_SHARE = re.compile(
    r"(% of (?P<whole>(?:Gross|Net) revenue|recorded refunds)\)?)\s+of (?:the )?(?:total )?(?P=whole)\b", re.IGNORECASE)


def _render_sentence(sentence: str, registry: EvidenceRegistry) -> str:
    # Parentheses are counted outside the references, so a label with parentheses does not change the depth.
    masked = REFERENCE.sub(lambda match: "_" * len(match.group(0)), sentence)

    def value(match: re.Match[str]) -> str:
        """One reference's rendered value: as the reference asks inside parentheses, wrapped in parentheses after a
        word that cannot lead into a figure, and without its sign otherwise."""
        record = registry.get(match.group(1))
        if record is None:
            raise FactError("unknown_evidence_reference", f"Unknown evidence: {match.group(1)}")
        before = masked[: match.start()]
        in_parentheses = before.count("(") > before.count(")")
        if in_parentheses:
            return reference_value(record, match.group(2))
        if match.group(2) and not before.rstrip().endswith("_") and _follows_a_word(before):
            # A value that carries its own parentheses ("$8.94K (12.00%)") reads as "$8.94K, 12.00%" inside them.
            return "(" + re.sub(r" \((.*)\)$", r", \1", reference_value(record, match.group(2))) + ")"
        return reference_value(record, _unsigned_path(record, match.group(2)))

    rendered = REFERENCE.sub(value, sentence)
    # A share already says what it is a share of ("84.87% of the revenue rise"), so the model's own "of the rise" after
    # it is dropped.
    rendered = _REPEATED_WHOLE.sub(r"\1", rendered)
    rendered = _REPEATED_SHARE.sub(r"\1", rendered)
    rendered = _SAME_VALUE.sub(r"at \1", rendered)
    rendered = _UNIT_TWICE.sub(lambda match: match.group(1), rendered)
    # A bare citation renders as nothing, so parentheses that held only citations are dropped.
    rendered = re.sub(r"\s*\(\s*(?:[,;]\s*)*\)", "", rendered)
    return re.sub(r"\s+([.,;:!?)])", r"\1", re.sub(r"\s{2,}", " ", rendered)).strip()


def render_answer(text: str, registry: EvidenceRegistry) -> str:
    """The answer with every reference replaced by its value and each sentence citing its records; raises FactError."""
    return " ".join(cite(_render_sentence(sentence, registry), cited_records(sentence)) for sentence in answer_sentences(text))


# Wording for the answer code writes from validated claims when the model gives none that passes its checks: each
# decomposition term's rise phrase, fall phrase and measure name.
_DRIVER_WORDS = {
    "Sessions": ("visits rose", "visits fell", "sessions"),
    "Order rate": ("more visitors bought", "fewer visitors bought", "the order rate"),
    "Gross AOV": ("shoppers spent more per order", "shoppers spent less per order", "average order value"),
    "Recorded-refund impact": ("refunds rose", "refunds fell", "recorded refunds"),
}
_SEGMENT_WORDS = {
    "Traffic source": "{} traffic",
    "UTM source": "{}",
    "Campaign": "the {} campaign",
    "Device": "{} devices",
    "Session type": "{} sessions",
}
# A change smaller than this share of the comparison revenue is described as essentially flat.
FLAT_SHARE = 0.01


def _cited_record(claims, registry: EvidenceRegistry, fact: str, tools: tuple[str, ...]) -> list[EvidenceRecord]:
    found = []
    for claim in claims:
        if claim.fact == fact and claim.evidence_ids:
            record = registry.get(claim.evidence_ids[0])
            if record is not None and record.tool_name in tools and record not in found:
                found.append(record)
    return found


def _rises(row: _Contributor) -> bool:
    return row.current is not None and row.comparison is not None and row.current > row.comparison


def _revenue_subject(record: EvidenceRecord, basis: str) -> str:
    return f"{basis} revenue{filter_phrase(record.scope.filters)}"


def _revenue_moved(summary: EvidenceRecord) -> str:
    """The revenue change as a clause whose direction is in words, from the summary evidence."""
    payload = summary.as_dict()
    eid, change = summary.evidence_id, payload["absolute_change"]
    subject = _revenue_subject(summary, payload["revenue_basis"])
    if (payload.get("current") or {}).get("sessions") == 0:
        return (f"There were no sessions and no orders{filter_phrase(summary.scope.filters)} in this period, so "
                f"{subject} was {{{eid}:current}}")
    if change is None:
        return f"{subject} was {{{eid}:current}}"
    if abs(change) < _NEGLIGIBLE:
        return f"{subject} did not change {{{eid}}}"
    return f"{subject} {'rose' if change > 0 else 'fell'} {{{eid}:size}}"


def _measure(row: _Contributor) -> str:
    return _DRIVER_WORDS.get(row.label, (row.label,) * 3)[2]


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _driver_sentence(summary, decomposition: EvidenceRecord) -> str:
    """The revenue change first, then what explains it.

    One part explains it ("mostly" only above half of the change) unless a part moving against the change is larger;
    then every part on each side is named. An essentially flat change names what offset what.
    """
    payload = decomposition.as_dict()
    observed = float(payload["observed_change"])
    basis = payload["revenue_basis"]
    rows = _contributors(decomposition, payload)
    primary, larger_against = _primary_and_offset(rows, observed)
    against = _largest_against(rows, observed)
    eid = decomposition.evidence_id
    direction = 1 if observed > 0 else -1
    def named(rows_on_side):
        """Each row as its measure name with a reference to its contribution in parentheses."""
        return [f"{_measure(row)} ({{{eid}:{row.label}}})" for row in rows_on_side]

    with_change = named(row for row in rows if row.contribution * direction > _NEGLIGIBLE)
    against_change = named(row for row in rows if row.contribution * direction < -_NEGLIGIBLE)
    subject = _revenue_moved(summary) if summary is not None else f"{_revenue_subject(decomposition, basis)} changed"
    if abs(observed) < _NEGLIGIBLE:
        moved = named(row for row in rows if abs(row.contribution) >= _NEGLIGIBLE)
        return f"{subject}: {_listed(moved)} cancelled out." if len(moved) > 1 else f"{subject} {{{eid}}}."
    relative = summary.as_dict().get("relative_change") if summary is not None else None
    if relative is not None and abs(relative) < FLAT_SHARE and abs(observed) >= _NEGLIGIBLE:
        text = (f"{_revenue_subject(decomposition, basis)} was essentially flat, {'up' if observed > 0 else 'down'} "
                f"{{{summary.evidence_id}:size}}")
        if with_change and against_change:
            verb = "was" if len(with_change) == 1 else "were"
            text += f": {_listed(with_change)} {verb} offset by {_listed(against_change)}"
        return f"{text}."
    if primary is None:
        return f"{subject} {{{eid}}}."
    if larger_against is not None:
        return f"{subject}: {_listed(with_change)} outweighed {_listed(against_change)}."
    up, down, measure = _DRIVER_WORDS.get(primary.label, (primary.label, primary.label, primary.label))
    share = primary.contribution / observed if observed else 0.0
    lead = "mostly because" if share > 0.5 else "and the largest part was that"
    text = (f"{subject}, {lead} {up if _rises(primary) else down}: {measure} went from "
            f"{{{eid}:{primary.label}:from}} to {{{eid}:{primary.label}:to}}, which "
            f"{'added' if primary.contribution > 0 else 'cost'} {{{eid}:{primary.label}:size}}")
    if against is not None and (share > 1 or abs(against.contribution) >= OFFSET_SHARE * abs(observed)):
        text += f", partly offset by {_measure(against)} ({{{eid}:{against.label}}})"
    return f"{text}."


# Dimensions the code-written answer names first; UTM source repeats traffic source, so it comes last.
_SEGMENT_ORDER = ("Traffic source", "Campaign", "Device", "Session type", "UTM source")


def _segment_phrase(dimension: str, label: str) -> str:
    return _SEGMENT_WORDS.get(dimension, "{}").format(label.lower() if dimension == "Session type" else label)


def _segment_sentence(segments: list[EvidenceRecord], after_change: bool = True) -> str:
    """Each dimension's largest move with the change, with its own amount; a segment that moved more than the whole
    change is named with the segment of its dimension that moved most against it."""
    named = []
    ordered = sorted(segments, key=lambda record: _SEGMENT_ORDER.index(record.as_dict()["dimension"])
                     if record.as_dict()["dimension"] in _SEGMENT_ORDER else len(_SEGMENT_ORDER))
    for record in ordered:
        payload = record.as_dict()
        dimension, eid = payload["dimension"], record.evidence_id
        primary, _ = _primary_and_offset(_contributors(record, payload), float(payload["observed_change"]))
        if primary is None:
            continue
        phrase = f"{_segment_phrase(dimension, primary.label)} ({{{eid}:{primary.label}}})"
        shares = row_shares(record)
        if shares.get(primary.label, 0.0) > 1.005:
            against = min(shares, key=shares.get)
            how = "offset in part by" if abs(shares[against]) < abs(shares[primary.label]) else "more than offset by"
            phrase += f", {how} {_segment_phrase(dimension, against)} ({{{eid}:{against}}})"
        named.append(phrase)
    if not named:
        return ""
    named = named[:3]
    if len(named) == 1:
        listed = named[0]
    elif any(" offset " in phrase for phrase in named):
        listed = f"{'; '.join(named[:-1])}; and {named[-1]}"
    else:
        listed = f"{', '.join(named[:-1])} and {named[-1]}"
    return f"By segment, the largest moves{' in that direction' if after_change else ''} were {listed}."


def _branch_sentence(branch: EvidenceRecord) -> str:
    row = branch_primary(branch, branch.as_dict())
    if row is None:
        return ""
    eid = branch.evidence_id
    if branch.tool_name == "funnel_steps":
        return (f"In the purchase path, the {row.label} step moved most in percentage points in the same direction as "
                f"overall conversion ({{{eid}:{row.label}:from}} to {{{eid}:{row.label}:to}}).")
    return f"Refunds changed most for {row.label} ({{{eid}:{row.label}:from}} to {{{eid}:{row.label}:to}})."


# The decomposition row each one-measure focus is about, and the name the answer gives it.
_FOCUS_ROWS = {"sessions": ("Sessions", "Sessions"), "aov": ("Gross AOV", "Average order value")}


def compose_answer(
    claims, registry: EvidenceRegistry, focus: str = "revenue", partial: bool = False, opening: str = ""
) -> str:
    """An answer written by code from validated claims, with evidence references and one sentence per line.

    It returns "" when no sentence fits the claims.

    It states a limit of the data only when the limit is part of the answer (a partly answerable question, or a run
    that stopped early); `opening` is the sentence that says what can and cannot be answered.
    """
    summary = next(iter(_cited_record(claims, registry, "revenue_change", ("revenue_summary",))), None)
    decomposition = next(iter(_cited_record(claims, registry, "primary_contributor", ("revenue_decomposition",))), None)
    segments = _cited_record(claims, registry, "primary_contributor", ("segment_contributions",))
    branch = next(iter(_cited_record(claims, registry, "primary_contributor", BRANCH_TOOLS)), None)
    unavailable = next((record for record in registry.records if record.tool_name == "revenue_decomposition"
                        and record.as_dict().get("available") is False), None)
    rows = {row.label: row for row in _contributors(decomposition, decomposition.as_dict())} if decomposition else {}
    sentences = []
    if unavailable is not None and decomposition is None:
        if summary is not None:
            sentences.append(
                f"{_revenue_moved(summary)}, but the change cannot be split into sessions, order rate and order value, "
                f"because a period has no sessions or no orders {{{unavailable.evidence_id}}}."
            )
    elif focus == "order_rate" and "Order rate" in rows and branch is not None and branch.tool_name == "funnel_steps":
        step = branch_primary(branch, branch.as_dict())
        if step is not None:
            eid, bid = decomposition.evidence_id, branch.evidence_id
            rose = _rises(rows["Order rate"])
            sentences.append(
                f"The order rate{filter_phrase(decomposition.scope.filters)} {'rose' if rose else 'fell'} from "
                f"{{{eid}:Order rate:from}} to "
                f"{{{eid}:Order rate:to}}; the largest {'rise' if rose else 'drop'} in percentage points was at the "
                f"{step.label} step ({{{bid}:{step.label}:from}} to {{{bid}:{step.label}:to}})."
            )
            branch = None
    elif focus in _FOCUS_ROWS and _FOCUS_ROWS[focus][0] in rows:
        label, name = _FOCUS_ROWS[focus]
        row, eid = rows[label], decomposition.evidence_id
        added = row.contribution > 0
        if row.current == row.comparison:
            sentences.append(
                f"{name}{filter_phrase(decomposition.scope.filters)} stayed at {{{eid}:{label}:to}}, so its "
                f"contribution to the revenue change was {{{eid}:{label}:size}}."
            )
        else:
            sentences.append(
                f"{name}{filter_phrase(decomposition.scope.filters)} {'rose' if _rises(row) else 'fell'} from "
                f"{{{eid}:{label}:from}} to {{{eid}:{label}:to}}, which "
                f"{'added' if added else 'took'} {{{eid}:{label}:size}} {'to' if added else 'off'} revenue."
            )
    elif decomposition is not None:
        sentences.append(_driver_sentence(summary, decomposition))
    elif summary is not None:
        sentences.append(f"{_revenue_moved(summary)}.")
    if focus == "revenue":
        sentences.append(_segment_sentence(segments, after_change=bool(sentences)))
    if branch is not None:
        sentences.append(_branch_sentence(branch))
    period = compose_period_answer(claims, registry, focus)
    if period:
        # One-period sentences follow the revenue sentence rather than replace it, so one answer can give both.
        sentences = [*sentences, *period]
    sentences = [sentence for sentence in sentences if sentence]
    if not sentences:
        return ""
    if not partial:
        return "\n".join(sentences[:3])
    return "\n".join([*([opening] if opening else []), *sentences[: 2 if opening else 3], closing_sentence(claims)])


def closing_sentence(claims) -> str:
    """What the data cannot show, from the first unknown claim, for an answer that must end with its limit."""
    unknown = next((claim.text for claim in claims if claim.level == "unknown" and claim.text), "")
    return unknown or "The data cannot show the rest of the question."


def evidence_rows(record: EvidenceRecord) -> list[str]:
    """Every row of an evidence record with its values, for the model and for a reader who checks an answer against
    the evidence."""
    payload = record.as_dict()
    if record.tool_name in PERIOD_TOOLS:
        return period_rows(record)
    if record.tool_name == "calculate":
        return [calculation_line(payload)]
    if record.tool_name == "revenue_summary":
        if payload.get("comparison_revenue") is None:
            return [f"revenue {_format(payload['current_revenue'], 'currency')}"]
        relative = payload["relative_change"]
        return [f"revenue {_format(payload['comparison_revenue'], 'currency')} to "
                f"{_format(payload['current_revenue'], 'currency')}, change {_signed_money(payload['absolute_change'])}"
                f" ({f'{relative:+.2%}' if relative is not None else 'relative change unavailable'})"]
    if payload.get("available") is False:
        return ["unavailable: a period has no sessions or no orders"]
    if record.tool_name in BRANCH_TOOLS:
        rows = _branch_rows(record, payload)
        unit = "step conversion" if record.tool_name == "funnel_steps" else "recorded refunds"
        return [f"{row.label} {unit} {_branch_movement(row)}" for row in rows]
    lines = []
    for row in _contributors(record, payload):
        moved = f" {_format(row.comparison, row.value_format)} to {_format(row.current, row.value_format)}" \
            if row.current is not None and row.comparison is not None else ""
        lines.append(f"{row.label}{moved}, contribution {_signed_money(row.contribution)}")
    return lines


# One-period evidence: a trend across the current period's months, and breakdowns of the current period alone.
PERIOD_TOOLS = ("revenue_trend", "segment_breakdown", "funnel_breakdown", "product_breakdown")
# A trend reference names a point, not a month, and code renders the month: {EV-001:drop:month} is "January 2015".
TREND_POINTS = ("first", "last", "peak", "low", "rise", "drop")
TREND_MOVES = ("rise", "drop")
# For each breakdown tool: the key of the payload's row list, the row label key, the value a row shows by default,
# and every value a reference may name.
BREAKDOWN_FIELDS = {
    "segment_breakdown": ("segments", "segment", "revenue",
                          ("revenue", "share", "sessions", "orders", "order_rate", "revenue_per_session",
                           "final_conversion", "sessions_before", "sessions_change")),
    "funnel_breakdown": ("steps", "transition", "lost", ("lost", "reached", "continued", "conversion")),
    "product_breakdown": ("products", "product", "refunds",
                          ("refunds", "share", "revenue", "units", "gross_margin", "cohort_refund_rate")),
}
_FIELD_FORMATS = {
    "revenue": "currency", "refunds": "currency", "sessions": "integer", "orders": "integer", "lost": "integer",
    "reached": "integer", "continued": "integer", "order_rate": "percent", "conversion": "percent",
    "sessions_before": "integer",
    "sessions_change": "signed_integer", "units": "integer", "gross_margin": "currency",
    "cohort_refund_rate": "percent", "revenue_per_session": "currency", "final_conversion": "percent",
}
# How a field reads in an evidence line, where its name alone would be unclear.
_FIELD_WORDS = {
    "sessions_before": "sessions in the comparison period", "sessions_change": "change in sessions",
    "revenue": "revenue", "gross_margin": "gross margin", "cohort_refund_rate": "purchase-cohort refund rate",
    "revenue_per_session": "revenue per session", "final_conversion": "final observed conversion",
}


def _field_value(value: object, name: str, exact: bool = False) -> str:
    """A breakdown field's value, rounded as the dashboard shows it or exact for an evidence line; a change in
    sessions carries its sign."""
    if _FIELD_FORMATS[name] == "signed_integer":
        return f"{int(value):+,}"
    return (_format if exact else approx)(value, _FIELD_FORMATS[name])
# The last part of a reference that names which value it shows, rather than which row, for each tool.
_CHANGE_FIELDS = frozenset({"change", "size", "from", "to", "share", "current", "comparison"})
VALUE_FIELDS = {
    "revenue_trend": _CHANGE_FIELDS | {"month", "previous_month", "value"},
    **{tool: frozenset({"value", *fields}) for tool, (_, _, _, fields) in BREAKDOWN_FIELDS.items()},
}
# A segment's change in sessions outside parentheses is shown without its sign; code asks for it, the model does not.
VALUE_FIELDS["segment_breakdown"] |= {"sessions_change_size"}
VALUE_FIELDS["calculate"] = frozenset({"value"})


def split_reference(path: str, tool_name: str = "") -> tuple[str, str]:
    """A reference path as (row, field): "drop:Sessions:from" is ("drop:Sessions", "from"); a path with no field
    names the row's default value. Which words are fields depends on the tool that made the record."""
    fields = VALUE_FIELDS.get(tool_name, _CHANGE_FIELDS)
    parts = [part.strip() for part in path.split(":")]
    if len(parts) > 1 and parts[-1].casefold() in fields:
        return ":".join(parts[:-1]), parts[-1].casefold()
    if len(parts) == 1 and parts[0].casefold() in fields:
        return "", parts[0].casefold()
    return ":".join(parts), ""


def named_label(record: EvidenceRecord, path: str) -> str | None:
    """The row label a reference cites that its sentence must name in words; None for a revenue summary field, a trend
    point alone (code renders its month) or a reference with no row."""
    row, _ = split_reference(path, record.tool_name)
    if not row or record.tool_name == "revenue_summary":
        return None
    if record.tool_name == "revenue_trend":
        parts = row.split(":")
        return parts[1] if len(parts) > 1 else None
    return row


def _moves(record: EvidenceRecord, payload: Mapping[str, object], point: str) -> Mapping[str, object]:
    move = payload.get(point)
    if move is None:
        raise FactError("no_trend_move", f"Revenue did not {'rise' if point == 'rise' else 'fall'} in any month of "
                                         f"{record.evidence_id}; cite another point")
    return move


def _move_drivers(record: EvidenceRecord, move: Mapping[str, object]) -> list[_Contributor]:
    return [
        _Contributor(str(row["driver"]), float(row["contribution"]), row["current"], row["comparison"],
                     str(row["value_format"]))
        for row in move["drivers"]
    ]


def _trend_value(record: EvidenceRecord, payload: Mapping[str, object], row: str, field: str) -> str:
    parts = [part.strip() for part in row.split(":")] if row else []
    point = parts[0].casefold() if parts else ""
    if point not in TREND_POINTS:
        raise FactError(
            "unknown_fact_key",
            f"{record.evidence_id} references name a point: {', '.join(TREND_POINTS)}, as in "
            f"{{{record.evidence_id}:drop:month}} or {{{record.evidence_id}:drop:Sessions}}",
        )
    if point not in TREND_MOVES:
        if len(parts) > 1 or field not in ("", "value", "month"):
            raise FactError("unknown_reference_field", f"{{{record.evidence_id}:{point}}} takes only :month")
        value = payload[point]
        return str(value["month"]) if field == "month" else approx(value["revenue"], "currency")
    move = _moves(record, payload, point)
    if len(parts) == 1:
        if field == "month":
            return str(move["month"])
        if field == "previous_month":
            return str(move["previous_month"])
        if field in ("from", "comparison"):
            return approx(move["comparison"], "currency")
        if field in ("to", "current"):
            return approx(move["current"], "currency")
        if field in ("", "change", "size", "value"):
            change, before = float(move["change"]), float(move["comparison"])
            if field == "size":
                return approx(abs(change), "currency") + (f" ({abs(change) / before:.2%})" if before else "")
            return _approx_signed(change)
        raise FactError("unknown_reference_field", f"{{{record.evidence_id}:{point}}} takes :month, :previous_month, "
                                                   ":from, :to or :size")
    label = parts[1]
    rows = _move_drivers(record, move)
    driver = next((item for item in rows if item.label.casefold() == label.casefold()), None)
    if driver is None:
        raise FactError("unknown_fact_key", f"{record.evidence_id} {point} lists no {label!r}; its parts are "
                                            f"{', '.join(item.label for item in rows)}")
    if field == "share":
        change = float(move["change"])
        share = driver.contribution / change if change else None
        if share is None:
            raise FactError("no_share", f"{record.evidence_id} {point} has no change to share")
        if share < -0.005:
            raise FactError("share_against_change", f"{driver.label} moved against the {point}; cite its amount")
        return share_phrase(share, f"{point} in {move['month']}")
    if field in ("", "change"):
        return _approx_signed(driver.contribution)
    if field == "size":
        return approx(abs(driver.contribution), "currency")
    if field in ("from", "comparison"):
        return approx(driver.comparison, driver.value_format)
    if field in ("to", "current"):
        return approx(driver.current, driver.value_format)
    raise FactError("unknown_reference_field", f"A part of {point} takes :size, :from, :to or :share")


def _breakdown_value(record: EvidenceRecord, payload: Mapping[str, object], row: str, field: str) -> str:
    rows_key, label_key, default, fields = BREAKDOWN_FIELDS[record.tool_name]
    if row.casefold() == "total" and field in ("", "value") and "total" in payload:
        return approx(payload["total"], "currency")
    if record.tool_name == "funnel_breakdown" and row.casefold() == OVERALL and field in ("", "value", "conversion"):
        return approx(payload.get("total_conversion"), "percent")
    item = _breakdown_row(payload[rows_key], label_key, row)
    if item is None:
        raise FactError("unknown_fact_key", f"{record.evidence_id} lists no {row!r}")
    name = field or default
    if name == "value":
        name = default
    if name == "sessions_change_size" and record.tool_name == "segment_breakdown":
        if item.get("sessions_change") is None:
            raise FactError("no_value", f"{record.evidence_id} has no sessions change for {row!r}; the scope has no "
                                        "comparison period")
        return f"{abs(int(item['sessions_change'])):,}"
    if name not in fields:
        raise FactError("unknown_reference_field", f"{record.evidence_id} rows take {', '.join(':' + f for f in fields)}")
    if item.get(name) is None:
        raise FactError("no_value", f"{record.evidence_id} has no {name.replace('_', ' ')} for {row!r}"
                        + ("; the scope has no comparison period" if name.startswith("sessions_") else ""))
    if name == "share":
        if item["share"] is None:
            raise FactError("no_share", f"{record.evidence_id} has no total to share")
        whole = "recorded refunds" if record.tool_name == "product_breakdown" else f"{payload['revenue_basis']} revenue"
        return f"{_percent(float(item['share']))} of {whole}"
    return _field_value(item[name], name)


def _breakdown_row(rows: list, label_key: str, row: str) -> Mapping[str, object] | None:
    """The breakdown row a reference names; a breakdown of one row (the page filtered to one segment) is that row even
    when the reference names no row, as in {EV-001:sessions}."""
    if not row and len(rows) == 1:
        return rows[0]
    return next((item for item in rows if str(item[label_key]).casefold() == row.casefold()), None)


def period_reference_value(record: EvidenceRecord, path: str) -> str:
    """The rendered value of a reference into one-period evidence, or FactError."""
    row, field = split_reference(path, record.tool_name)
    payload = record.as_dict()
    if record.tool_name == "revenue_trend":
        return _trend_value(record, payload, row, field)
    return _breakdown_value(record, payload, row, field)


def period_unsigned_path(path: str, tool_name: str) -> str:
    """A trend move or its part, or a segment's change in sessions, outside parentheses shows its size without a sign."""
    if tool_name == "segment_breakdown":
        row, field = split_reference(path, tool_name)
        return f"{row}:sessions_change_size" if field == "sessions_change" else path
    if tool_name != "revenue_trend":
        return path
    row, field = split_reference(path, tool_name)
    point = row.split(":")[0].casefold() if row else ""
    if point in TREND_MOVES and field in ("", "change"):
        return f"{row}:size"
    return path


def _top(record: EvidenceRecord, payload: Mapping[str, object]) -> Mapping[str, object] | None:
    """The row with the largest default value, or None when no row has one above zero (an empty selection)."""
    rows_key, _, default, _ = BREAKDOWN_FIELDS[record.tool_name]
    rows = [row for row in payload[rows_key] if row.get(default) is not None and row[default] > 0]
    return max(rows, key=lambda row: row[default], default=None) if rows else None


def _render_period_fact(record: EvidenceRecord, payload: Mapping[str, object], key: str | None) -> str:
    period = record.scope.current_period.label
    subject = f"{payload['revenue_basis']} revenue{filter_phrase(record.scope.filters)}"
    if record.tool_name == "revenue_trend":
        text = (f"{subject} went from {_format(payload['first']['revenue'], 'currency')} in {payload['first']['month']} "
                f"to {_format(payload['last']['revenue'], 'currency')} in {payload['last']['month']} and peaked at "
                f"{_format(payload['peak']['revenue'], 'currency')} in {payload['peak']['month']}.")
        for point, word in (("rise", "rise"), ("drop", "drop")):
            move = payload.get(point)
            if move is None:
                continue
            primary, _ = _primary_and_offset(_move_drivers(record, move), float(move["change"]))
            driver = f", mostly from {primary.label} ({_signed_money(primary.contribution)})" if primary else ""
            text += (f" The largest monthly {word} was {move['month']} versus {move['previous_month']} "
                     f"({_signed_money(float(move['change']))}){driver}.")
        return text
    top = _top(record, payload)
    if top is None:
        if record.tool_name == "segment_breakdown":
            return f"No {payload['dimension']} segment brought any {subject} in {period}."
        if record.tool_name == "funnel_breakdown":
            return f"No sessions{filter_phrase(record.scope.filters)} reached the website funnel in {period}."
        return f"No product had recorded refunds{filter_phrase(record.scope.filters)} in {period}."
    if record.tool_name == "segment_breakdown":
        return (f"{payload['dimension']} segment {top['segment']} brought the most {subject} in {period}: "
                f"{_format(top['revenue'], 'currency')} of {_format(payload['total'], 'currency')}.")
    if record.tool_name == "funnel_breakdown":
        return (f"The {top['transition']} step lost the most sessions in {period}: {_format(top['lost'], 'integer')} of "
                f"{_format(top['reached'], 'integer')} (step conversion {_format(top['conversion'], 'percent')}).")
    return (f"{top['product']} had the most recorded refunds in {period}: {_format(top['refunds'], 'currency')} of "
            f"{_format(payload['total'], 'currency')}.")


def period_rows(record: EvidenceRecord) -> list[str]:
    """Every row of one-period evidence with its values, for the model and for a reader checking an answer."""
    payload = record.as_dict()
    if record.tool_name == "revenue_trend":
        lines = [f"{month['month']} {_format(month['revenue'], 'currency')}"
                 + (f" ({_signed_money(month['change'])} on the month before)" if month["change"] is not None else "")
                 for month in payload["months"]]
        for point in TREND_MOVES:
            move = payload.get(point)
            if move is not None:
                parts = ", ".join(
                    f"{row.label} {_format(row.comparison, row.value_format)} to {_format(row.current, row.value_format)}"
                    f" contribution {_signed_money(row.contribution)}" for row in _move_drivers(record, move))
                lines.append(f"{point} {move['month']} versus {move['previous_month']}: {parts}")
        return lines
    if record.tool_name == "funnel_breakdown":
        # A step's counts belong to its two pages: sessions that reached the first, those lost, those that went on.
        lines = []
        for row in payload["steps"]:
            first, _, second = str(row["transition"]).partition(" → ")
            went_on = (f", {_field_value(row['continued'], 'continued', exact=True)} went on to {second} (:continued)"
                       if row.get("continued") is not None else "")
            lines.append(
                f"{row['transition']}: {_field_value(row['reached'], 'reached', exact=True)} reached {first} "
                f"(:reached), {_field_value(row['lost'], 'lost', exact=True)} lost (:lost){went_on}, step conversion "
                f"{_format(row['conversion'], 'percent')} (:conversion)")
        lines.append(f"overall observed conversion, landing to thank-you page, "
                     f"{_format(payload.get('total_conversion'), 'percent')} ({OVERALL})")
        return lines
    rows_key, label_key, _, fields = BREAKDOWN_FIELDS[record.tool_name]
    whole = "recorded refunds" if record.tool_name == "product_breakdown" else f"{payload['revenue_basis']} revenue"
    return [
        f"{row[label_key]} " + ", ".join(
            (f"share of {whole} {_percent(row[name])}" if name == "share" else
             f"{_FIELD_WORDS.get(name, name.replace('_', ' '))} {_field_value(row[name], name, exact=True)}")
            for name in fields if row.get(name) is not None)
        for row in payload[rows_key]
    ]


def period_keys(record: EvidenceRecord) -> str:
    """How the model cites one-period evidence, listed after its rows."""
    eid = record.evidence_id
    if record.tool_name == "revenue_trend":
        payload = record.as_dict()
        moves = [point for point in TREND_MOVES if payload.get(point) is not None]
        return (f"Points: first, last, peak, low{''.join(', ' + point for point in moves)}; cite {{{eid}:peak}} for a "
                f"value and {{{eid}:peak:month}} for its month; a move ({' or '.join(moves) or 'none'}) takes "
                f":month, :previous_month, :from, :to, and its parts Sessions, Order rate, Gross AOV as "
                f"{{{eid}:drop:Sessions}} or {{{eid}:drop:Sessions:from}}.")
    rows_key, label_key, default, fields = BREAKDOWN_FIELDS[record.tool_name]
    labels = ", ".join(str(row[label_key]) for row in record.as_dict()[rows_key])
    if record.tool_name == "funnel_breakdown":
        return (f"Keys: {labels}. A plain reference gives the step's sessions lost; :reached the sessions that reached "
                f"its first page, :continued those that went on to its second page, :conversion its step conversion. "
                f"{{{eid}:{OVERALL}}} gives the overall observed conversion (landing to thank-you page).")
    extra = ", ".join(":" + name for name in fields if name != default)
    total = (f" {{{eid}:total}} gives the total {default.replace('_', ' ')}." if "total" in record.as_dict() else "")
    return f"Keys: {labels}. A plain reference gives the row's {default.replace('_', ' ')}; also {extra}.{total}"


FACT_TEMPLATES = {
    **FACT_TEMPLATES,
    "period_fact": FactTemplate("verified_fact", PERIOD_TOOLS, False, _render_period_fact),
}


def _period_sentences(record: EvidenceRecord, focus: str = "revenue") -> list[str]:
    """What one-period evidence shows, as answer sentences with references, for an answer code writes. A segment
    breakdown read for a question about the order rate compares the segments' order rates instead of their revenue."""
    payload, eid = record.as_dict(), record.evidence_id
    subject = f"{payload['revenue_basis']} revenue{filter_phrase(record.scope.filters)}"
    if record.tool_name == "revenue_trend":
        sentences = [f"{subject} went from {{{eid}:first}} in {{{eid}:first:month}} to {{{eid}:last}} in "
                     f"{{{eid}:last:month}}, with its peak in {{{eid}:peak:month}}."]
        for point in TREND_MOVES:
            move = payload.get(point)
            if move is None:
                continue
            primary, _ = _primary_and_offset(_move_drivers(record, move), float(move["change"]))
            if primary is not None:
                sentences.append(
                    f"The largest monthly {point} was in {{{eid}:{point}:month}} ({{{eid}:{point}}}), mostly from "
                    f"{_measure(primary)} ({{{eid}:{point}:{primary.label}}}).")
        return sentences
    top = _top(record, payload)
    if top is None:
        return []
    if record.tool_name == "segment_breakdown" and focus == "order_rate":
        rated = [row for row in payload["segments"] if row["order_rate"] is not None]
        if len(rated) >= 2:
            high = max(rated, key=lambda row: row["order_rate"])
            low = min(rated, key=lambda row: row["order_rate"])
            first, second = (_segment_phrase(payload["dimension"], str(row["segment"])) for row in (high, low))
            return [f"{first[:1].upper()}{first[1:]} have the highest order rate ({{{eid}:{high['segment']}:order_rate}}) "
                    f"and {second} the lowest ({{{eid}:{low['segment']}:order_rate}})."]
    if record.tool_name == "segment_breakdown":
        label = str(top["segment"])
        phrase = _segment_phrase(payload["dimension"], label)
        return [f"{phrase[:1].upper()}{phrase[1:]} brought the most {subject} ({{{eid}:{label}}}, "
                f"{{{eid}:{label}:share}})."]
    if record.tool_name == "funnel_breakdown":
        label = str(top["transition"])
        return [f"The {label} step lost the most sessions ({{{eid}:{label}}}), with a step conversion of "
                f"{{{eid}:{label}:conversion}}."]
    label = str(top["product"])
    return [f"{label} had the most recorded refunds ({{{eid}:{label}}}, {{{eid}:{label}:share}})."]


def compose_period_answer(claims, registry: EvidenceRegistry, focus: str = "revenue") -> list[str]:
    """Sentences for the one-period records the claims cite, trend first."""
    records = _cited_record(claims, registry, "period_fact", PERIOD_TOOLS)
    records.sort(key=lambda record: record.tool_name != "revenue_trend")
    return [sentence for record in records for sentence in _period_sentences(record, focus)]
