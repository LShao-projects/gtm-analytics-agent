"""Fact claims and answer references: code renders every number from evidence, so no model types one."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Mapping

from investigation.evidence import EvidenceRecord, EvidenceRegistry
from investigation.models import FACT_LEVELS, Claim, ClaimLevel

# Contributions below half a cent are rounding noise, matching the evidence tolerance.
_NEGLIGIBLE = 0.005


class FactError(ValueError):
    """A fact claim that cannot be rendered from its cited evidence."""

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


# An answer has one sentence per line and writes each number as a reference, such as {EV-001:change},
# {EV-002:Order rate}, {EV-002:Order rate:from} or {EV-003:Paid Search:share}. "change" is signed and "size" is the same
# value without its sign. Outside parentheses every amount is shown without a sign, because the sentence says the
# direction in words ("fell $8.9K"); inside parentheses it keeps its sign ("Paid Search traffic (-$7.0K)"). A share is
# shown with what it is a share of ("79% of the revenue drop"). A bare {EV-003} cites a record in a sentence that names
# no figure from it. Every rendered sentence ends with the records it cites, as in "[EV-002]".
REFERENCE = re.compile(r"\{(EV-\d+)(?::([^{}]+))?\}")
REFERENCE_FIELDS = {
    "revenue_summary": ("change", "size", "current", "comparison"),
    "rows": ("change", "size", "from", "to", "share"),
}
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


def _summary_value(payload: Mapping[str, object], field: str) -> str:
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


def reference_value(record: EvidenceRecord, path: str | None) -> str:
    """The rendered value one answer reference points at ("" for a bare citation), or FactError."""
    if path is None:
        return ""
    payload = record.as_dict()
    parts = [part.strip() for part in path.split(":")]
    if record.tool_name == "revenue_summary":
        if len(parts) != 1 or parts[0] not in REFERENCE_FIELDS["revenue_summary"]:
            raise FactError("unknown_reference_field", f"{record.evidence_id} takes change, size, current or comparison")
        return _summary_value(payload, parts[0])
    field = ROW_FIELD_ALIASES.get(parts[1], parts[1]) if len(parts) > 1 else "change"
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


_ROW_KEYS = {
    "revenue_decomposition": ("drivers", "driver"),
    "segment_contributions": ("segments", "segment"),
    "funnel_steps": ("steps", "transition"),
    "product_refunds": ("products", "product"),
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
    if path is None:
        return None
    parts = [part.strip() for part in path.split(":")]
    if record.tool_name == "revenue_summary":
        return "size" if parts == ["change"] else path
    if len(parts) == 1 or parts[1] == "change":
        return f"{parts[0]}:size"
    return path


def _render_sentence(sentence: str, registry: EvidenceRegistry) -> str:
    # Parentheses are counted outside the references, so a label with parentheses does not change the depth.
    masked = REFERENCE.sub(lambda match: "_" * len(match.group(0)), sentence)

    def value(match: re.Match[str]) -> str:
        record = registry.get(match.group(1))
        if record is None:
            raise FactError("unknown_evidence_reference", f"Unknown evidence: {match.group(1)}")
        before = masked[: match.start()]
        in_parentheses = before.count("(") > before.count(")")
        return reference_value(record, match.group(2) if in_parentheses else _unsigned_path(record, match.group(2)))

    rendered = REFERENCE.sub(value, sentence)
    # A bare citation renders as nothing, so parentheses that held only citations are dropped.
    rendered = re.sub(r"\s*\(\s*(?:[,;]\s*)*\)", "", rendered)
    return re.sub(r"\s+([.,;:!?)])", r"\1", re.sub(r"\s{2,}", " ", rendered)).strip()


def render_answer(text: str, registry: EvidenceRegistry) -> str:
    """The answer with every reference replaced by its value and each sentence citing its records; raises FactError."""
    return " ".join(cite(_render_sentence(sentence, registry), cited_records(sentence)) for sentence in answer_sentences(text))


# Code writes the answer itself, from validated claims, when the model gives none that passes its checks.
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
    """A reason-first answer with evidence references, one sentence per line, written by code from validated claims.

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
    """Every row of an evidence record with its values, for a reader who checks an answer against the evidence."""
    payload = record.as_dict()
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
