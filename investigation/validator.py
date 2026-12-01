from __future__ import annotations

from calendar import month_abbr, month_name
from dataclasses import dataclass
import math
import re

from investigation.evidence import EvidenceRecord, EvidenceRegistry
from investigation.facts import (
    FACT_TEMPLATES,
    PERIOD_TOOLS,
    REFERENCE,
    ROW_FIELD_ALIASES,
    FactError,
    _branch_rows,
    answer_sentences,
    named_label,
    period_rows,
    render_answer,
    render_fact,
    row_labels,
    row_shares,
    split_reference,
)
from investigation.models import FACT_LEVELS, Claim, InvestigationReport, ResolvedScope


_NUMBER = re.compile(r"\d")
MAX_ANSWER_SENTENCES = 4
MAX_ANSWER_WORDS = 90
_CONCLUSIVE_STOPS = frozenset({"supported_conclusion", "minimum_sufficient_answer"})
_BOUNDARY_STOPS = frozenset(
    {"data_boundary", "diminishing_information", "tool_budget_reached", "timeout"}
)


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    evidence_id: str | None = None


@dataclass(frozen=True)
class ValidationResult:
    issues: tuple[ValidationIssue, ...]

    @property
    def passed(self) -> bool:
        return not self.issues


def _close(left: object, right: object, *, tolerance: float = 0.005) -> bool:
    try:
        return math.isclose(float(left), float(right), rel_tol=0, abs_tol=tolerance)
    except (TypeError, ValueError):
        return False


def validate_evidence(record: EvidenceRecord) -> ValidationResult:
    payload = record.as_dict()
    issues: list[ValidationIssue] = []
    try:
        if record.tool_name == "revenue_summary":
            current = payload["current_revenue"]
            comparison = payload["comparison_revenue"]
            absolute_change = payload["absolute_change"]
            relative_change = payload["relative_change"]
            if comparison is None:
                if absolute_change is not None or relative_change is not None:
                    issues.append(
                        ValidationIssue(
                            "summary_without_comparison",
                            "A single-period summary cannot report comparison changes.",
                            record.evidence_id,
                        )
                    )
            else:
                expected_change = float(current) - float(comparison)
                if not _close(absolute_change, expected_change):
                    issues.append(
                        ValidationIssue(
                            "absolute_change_mismatch",
                            "Revenue change does not equal current minus comparison.",
                            record.evidence_id,
                        )
                    )
                if float(comparison) == 0:
                    if relative_change is not None:
                        issues.append(
                            ValidationIssue(
                                "zero_comparison_relative_change",
                                "Relative change must be unavailable when comparison is zero.",
                                record.evidence_id,
                            )
                        )
                elif not _close(relative_change, expected_change / float(comparison)):
                    issues.append(
                        ValidationIssue(
                            "relative_change_mismatch",
                            "Relative change does not match the period values.",
                            record.evidence_id,
                        )
                    )
        elif record.tool_name in {"revenue_decomposition", "segment_contributions"}:
            if payload.get("available", True):
                if not _close(payload["contribution_sum"], payload["observed_change"]):
                    issues.append(
                        ValidationIssue(
                            "contribution_reconciliation_failed",
                            "Contributions do not reconcile to the observed revenue change.",
                            record.evidence_id,
                        )
                    )
                expected_error = float(payload["contribution_sum"]) - float(
                    payload["observed_change"]
                )
                if not _close(payload["reconciliation_error"], expected_error):
                    issues.append(
                        ValidationIssue(
                            "reconciliation_error_mismatch",
                            "Reported reconciliation error is inconsistent with the evidence.",
                            record.evidence_id,
                        )
                    )
        elif record.tool_name in PERIOD_TOOLS:
            for row in period_rows(record):
                str(row)
        elif record.tool_name in {"funnel_steps", "product_refunds"}:
            rows = payload["steps" if record.tool_name == "funnel_steps" else "products"]
            for row in rows:
                for value in (row["comparison"], row["current"]):
                    if value is not None:
                        float(value)
        else:
            issues.append(
                ValidationIssue(
                    "unregistered_evidence_tool",
                    f"Evidence came from an unregistered tool: {record.tool_name}",
                    record.evidence_id,
                )
            )
    except (KeyError, TypeError, ValueError):
        issues.append(
            ValidationIssue(
                "invalid_evidence_schema",
                "Evidence payload is missing required fields or contains invalid values.",
                record.evidence_id,
            )
        )
    return ValidationResult(tuple(issues))


def _period_tokens(scope: ResolvedScope) -> tuple[str, ...]:
    """Period labels and month names that may appear in prose without being a quantity."""
    tokens: set[str] = set()
    for period in (scope.current_period, scope.comparison_period):
        if period is None:
            continue
        tokens.add(period.label)
        first = period.start.year * 12 + period.start.month - 1
        for index in range(first, first + period.month_count):
            year, zero_based_month = divmod(index, 12)
            month = zero_based_month + 1
            quarter = (month - 1) // 3 + 1
            tokens.update(
                {
                    f"{month_name[month]} {year}",
                    f"{month_abbr[month]} {year}",
                    f"{year}-{month:02d}",
                    f"Q{quarter} {year}",
                    f"{year} Q{quarter}",
                    str(year),
                }
            )
    return tuple(sorted(tokens, key=len, reverse=True))


def _has_uncited_number(text: str, scope: ResolvedScope) -> bool:
    for token in _period_tokens(scope):
        text = re.sub(re.escape(token), " ", text, flags=re.IGNORECASE)
    return _NUMBER.search(text) is not None


def _fact_issues(claim: Claim, records: list[EvidenceRecord]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if claim.text:
        issues.append(
            ValidationIssue(
                "fact_claim_has_free_text",
                "Fact claims carry no text; code renders the sentence from evidence.",
            )
        )
    if len(claim.evidence_ids) > 1:
        issues.append(
            ValidationIssue(
                "fact_requires_single_evidence",
                "A fact claim cites exactly one evidence record.",
            )
        )
    if claim.fact not in FACT_TEMPLATES:
        issues.append(
            ValidationIssue(
                "unknown_fact_kind",
                f"Fact claims must name one of {sorted(FACT_TEMPLATES)}.",
            )
        )
    elif len(claim.evidence_ids) == 1 and len(records) == 1:
        try:
            render_fact(claim, records[0])
        except FactError as error:
            issues.append(ValidationIssue(error.code, str(error), records[0].evidence_id))
    return issues


def _free_text_issues(claim: Claim, scope: ResolvedScope) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if claim.fact is not None or claim.key is not None:
        issues.append(
            ValidationIssue(
                "free_text_claim_has_fact_fields",
                f"{claim.level} claims carry text, not a fact kind or key.",
            )
        )
    if not claim.text.strip():
        issues.append(
            ValidationIssue("empty_claim_text", f"{claim.level} claims need text.")
        )
    if _has_uncited_number(claim.text, scope):
        issues.append(
            ValidationIssue(
                "uncited_number",
                "Numbers appear only in fact claims, which code renders from evidence.",
            )
        )
    text = claim.text.strip()
    if claim.level == "unknown" and text and (text[0].islower() or text[-1] not in ".!?。！？"):
        issues.append(
            ValidationIssue(
                "unknown_not_a_sentence",
                "Write the unknown claim as one complete sentence that starts with a capital letter and ends with a "
                "period; code may show it as the answer's last sentence.",
            )
        )
    return issues


def _claim_issues(
    claim: Claim, scope: ResolvedScope, registry: EvidenceRegistry
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    is_fact = claim.level in FACT_LEVELS
    if is_fact and not claim.evidence_ids:
        issues.append(
            ValidationIssue(
                "missing_evidence_reference",
                f"{claim.level} claims require an Evidence ID.",
            )
        )
    records: list[EvidenceRecord] = []
    for evidence_id in claim.evidence_ids:
        record = registry.get(evidence_id)
        if record is None:
            issues.append(
                ValidationIssue(
                    "unknown_evidence_reference",
                    f"Claim references unknown evidence: {evidence_id}",
                    evidence_id,
                )
            )
        elif record.scope != scope:
            issues.append(
                ValidationIssue(
                    "evidence_scope_mismatch",
                    "Claim evidence was calculated for a different resolved scope.",
                    evidence_id,
                )
            )
        else:
            records.append(record)
    issues.extend(
        _fact_issues(claim, records) if is_fact else _free_text_issues(claim, scope)
    )
    return issues


def _completeness_issues(report: InvestigationReport) -> list[ValidationIssue]:
    if not report.claims:
        return [ValidationIssue("empty_report", "A report needs at least one claim.")]
    levels = {claim.level for claim in report.claims}
    if report.stop_reason in _CONCLUSIVE_STOPS and not levels & FACT_LEVELS:
        return [
            ValidationIssue(
                "conclusion_without_fact",
                f"A {report.stop_reason} stop needs at least one evidence-backed fact claim.",
            )
        ]
    if report.stop_reason in _BOUNDARY_STOPS and "unknown" not in levels:
        return [
            ValidationIssue(
                "boundary_without_unknown",
                f"A {report.stop_reason} stop must state what remains unknown.",
            )
        ]
    return []


def _tool(registry: EvidenceRegistry, evidence_id: str) -> str:
    record = registry.get(evidence_id)
    return record.tool_name if record is not None else ""


def _number_key(evidence_id: str, path: str, tool_name: str = "") -> tuple[str, str, str] | None:
    """The number a reference shows: a change and its unsigned size are the same number. A month is not a number."""
    row, field = split_reference(path, tool_name)
    if field in ("month", "previous_month"):
        return None
    if row:
        field = ROW_FIELD_ALIASES.get(field, field)
    return evidence_id, row.casefold(), "change" if field in ("", "change", "size", "value") else field


def _missing_offsets(answer: str, registry: EvidenceRegistry) -> list[str]:
    """Decomposition terms whose amount or share the answer cites that moved more than the whole change, when the answer
    neither cites nor names in words, in a sentence citing that record, a term that moved against it; each item names
    the term to add. A term's values in the two periods (:from, :to) are not its contribution, so they do not count.
    Segments are left out: each breakdown is computed on its own, so one segment often moves more than the whole change
    without any one other segment explaining the difference."""
    cited: dict[str, set[str]] = {}
    prose: dict[str, list[str]] = {}
    for sentence in answer_sentences(answer):
        words = _words(REFERENCE.sub(" ", sentence))
        for match in REFERENCE.finditer(sentence):
            prose.setdefault(match.group(1), []).append(words)
            parts = [part.strip() for part in (match.group(2) or "").split(":")]
            if parts[0] and (len(parts) == 1 or parts[1] in ("change", "size", "share")):
                cited.setdefault(match.group(1), set()).add(parts[0].casefold())
    missing = []
    for evidence_id, labels in cited.items():
        record = registry.get(evidence_id)
        if record is None or record.tool_name != "revenue_decomposition":
            continue
        shares = row_shares(record)
        by_label = {label.casefold(): share for label, share in shares.items()}
        if not any(by_label.get(label, 0.0) > 1.005 for label in labels):
            continue
        against = [label for label, share in shares.items() if share < 0]
        if any(by_label.get(label, 0.0) < 0 for label in labels) or any(
            _names(words, label) for label in against for words in prose.get(evidence_id, [])
        ):
            continue
        missing.append(f"{evidence_id} ({min(shares, key=shares.get)})")
    return missing


# A sentence ends at a full stop, question mark or exclamation mark followed by a capital letter.
_SENTENCE_END = re.compile(r"[.!?]\s+(?=[A-Z])")


def _words(text: str) -> str:
    """Text in lower case, with hyphens and underscores read as spaces, for finding a row's label in prose."""
    return " ".join(re.sub(r"[-_]", " ", text.casefold()).split())


def _names(words: str, label: str) -> bool:
    """Whether prose already reduced by `_words` names a row's label as whole words."""
    return re.search(rf"(?<!\w){re.escape(_words(label))}(?!\w)", words) is not None


def _unnamed_rows(sentence: str, registry: EvidenceRegistry) -> list[str]:
    """Labels of the rows a sentence cites by reference without naming them in its own words."""
    prose = _words(REFERENCE.sub(" ", sentence))
    missing: list[str] = []
    for match in REFERENCE.finditer(sentence):
        record = registry.get(match.group(1))
        if record is None or not match.group(2):
            continue
        label = named_label(record, match.group(2))
        if label and label not in missing and not _names(prose, label):
            missing.append(label)
    return missing


def _several_sentences(item: str, registry: EvidenceRegistry) -> bool:
    """Whether one item of the answer holds more than one sentence. Row labels such as a product name may contain a
    full stop, so each is first replaced by a word that keeps the case of its first letter."""
    prose = REFERENCE.sub(" ", item)
    for record in registry.records:
        for label in row_labels(record):
            prose = re.sub(
                re.escape(label), lambda found: "Row" if found.group(0)[:1].isupper() else "row", prose, flags=re.IGNORECASE
            )
    return _SENTENCE_END.search(prose.strip()) is not None


# The decomposition term a question about each measure asks for; a revenue question asks for the term that moved most.
_FOCUS_TERMS = {"order_rate": "Order rate", "sessions": "Sessions", "aov": "Gross AOV", "refunds": "Recorded-refund impact"}


def _asked_term(decomposition: EvidenceRecord, focus: str) -> str | None:
    """The decomposition term the first sentence must give a value for, or None when there is none to give."""
    if focus in _FOCUS_TERMS:
        return _FOCUS_TERMS[focus]
    shares = row_shares(decomposition)
    return max(shares, key=shares.get) if shares else None


# A question that asks for one item of the investigation, which its first sentence must then give: what moved against
# the change, or which segment of one breakdown moved most.
# Only words that name the opposite direction whichever way the change went: "what hurt revenue?" asks for the main
# driver of a drop, so it is not among them.
_AGAINST = re.compile(r"\bagainst\b|\boffset\w*|\bopposite\b|反向|抵消", re.IGNORECASE)
_WHICH_SEGMENT = (
    ("UTM source", re.compile(r"\bwhich\s+utm\s+sources?\b|哪个\s*utm", re.IGNORECASE)),
    ("Campaign", re.compile(r"\bwhich\s+(?:\w+\s+)?campaigns?\b|哪个\s*campaign|哪个活动", re.IGNORECASE)),
    ("Traffic source", re.compile(r"\bwhich\s+(?:\w+\s+)?(?:traffic\s+)?(?:sources?|channels?)\b|哪个渠道|哪个来源",
                                  re.IGNORECASE)),
    ("Device", re.compile(r"\bwhich\s+(?:\w+\s+)?devices?\b|哪个设备|哪种设备", re.IGNORECASE)),
    ("Session type", re.compile(r"\bwhich\s+(?:\w+\s+)?session\s+types?\b|new\s+or\s+repeat", re.IGNORECASE)),
)


def asked_item(question: str) -> tuple[str, str | None] | None:
    """("against", None) when the question asks what moved against the change, ("segment", dimension) when it asks which
    segment of one breakdown moved most, and None when it asks about the change as a whole."""
    if _AGAINST.search(question):
        return "against", None
    for dimension, pattern in _WHICH_SEGMENT:
        if pattern.search(question):
            return "segment", dimension
    return None


def _against_rows(registry: EvidenceRegistry) -> list[tuple[str, str]]:
    """(evidence id, row label) for every recorded row that moved against its record's change."""
    rows = []
    for record in registry.records:
        payload = record.as_dict()
        if payload.get("available") is False:
            continue
        if record.tool_name == "funnel_steps":
            now, before = payload.get("total_current"), payload.get("total_comparison")
            if now is None or before is None or now == before:
                continue
            direction = 1 if now > before else -1
            rows += [(record.evidence_id, row.label) for row in _branch_rows(record, payload)
                     if row.contribution * direction < 0]
        else:
            rows += [(record.evidence_id, label) for label, share in row_shares(record).items() if share < 0]
    return rows


def _segment_rows(registry: EvidenceRegistry, dimension: str) -> list[tuple[str, str]]:
    """(evidence id, row label) for every segment of one breakdown, of the change or of the current period."""
    rows = []
    for record in registry.records:
        payload = record.as_dict()
        if payload.get("dimension") != dimension:
            continue
        if record.tool_name == "segment_contributions":
            rows += [(record.evidence_id, label) for label in row_shares(record)]
        elif record.tool_name == "segment_breakdown":
            rows += [(record.evidence_id, str(row["segment"])) for row in payload["segments"]]
    return rows


def _asked_item_issue(sentence: str, item: tuple[str, str | None], registry: EvidenceRegistry) -> ValidationIssue | None:
    """An issue when the first sentence does not give a value of a row the question asks for, or None."""
    kind, dimension = item
    rows = _against_rows(registry) if kind == "against" else _segment_rows(registry, dimension or "")
    if not rows or any(_gives_value(sentence, evidence_id, label) for evidence_id, label in rows):
        return None
    examples = ", ".join(f"{{{evidence_id}:{label}}}" for evidence_id, label in rows[:4])
    asked = "what moved against the change" if kind == "against" else f"which {dimension.lower()} moved most"
    return ValidationIssue(
        "asked_item_not_first",
        f"The question asks {asked}, so the first sentence answers that with its value, such as {examples}; do not "
        "repeat the whole change first.",
    )


def _gives_value(sentence: str, evidence_id: str, term: str) -> bool:
    """Whether a sentence cites a value of `term` from `evidence_id` (an amount, share or a period value)."""
    for match in REFERENCE.finditer(sentence):
        parts = [part.strip() for part in (match.group(2) or "").split(":")]
        if match.group(1) == evidence_id and parts[0] and parts[0].casefold() == term.casefold():
            return True
    return False


# Two value references with only spaces between them, or one after the sentence's closing punctuation. Bare citations
# such as {EV-003} name no figure, so they may stand together.
_VALUE = r"\{EV-\d+:[^{}]+\}"
_SIDE_BY_SIDE = re.compile(rf"{_VALUE}\s+(?={_VALUE})")
_AFTER_THE_END = re.compile(rf"[.!?]\s*{_VALUE}")


def _numbers_without_words(sentence: str) -> bool:
    """Whether a sentence leaves references with no words to say what they are: side by side, or after its end."""
    return bool(_SIDE_BY_SIDE.search(sentence) or _AFTER_THE_END.search(sentence))


_EARLIER, _LATER = {"comparison", "from"}, {"current", "to"}


def _reversed_periods(sentence: str, registry: EvidenceRegistry | None = None) -> bool:
    """Whether a sentence cites a value's later period before its earlier one, as in "fell from {EV-001:current} to
    {EV-001:comparison}"; the order of the references is checked, not the words around them."""
    seen_later: set[tuple[str, str]] = set()
    for match in REFERENCE.finditer(sentence):
        label, field = split_reference(match.group(2) or "", _tool(registry, match.group(1)) if registry else "")
        key = (match.group(1), label.casefold())
        if field in _LATER:
            seen_later.add(key)
        elif field in _EARLIER and key in seen_later:
            return True
    return False


def answer_issues(
    answer: str,
    scope: ResolvedScope,
    registry: EvidenceRegistry,
    max_words: int | None = None,
    max_sentences: int | None = None,
    focus: str = "revenue",
    question: str = "",
) -> list[ValidationIssue]:
    """Structural checks only: references resolve, every number is a reference, every item is one sentence that cites
    evidence and names in words each row it cites, the first sentence cites the decomposition when the question compares
    two periods, a decomposition term beyond the whole change comes with what offset it, no number repeats, and the
    answer is short. Whether the wording matches the evidence is judged by meaning elsewhere."""
    issues: list[ValidationIssue] = []
    try:
        render_answer(answer, registry)
    except FactError as error:
        issues.append(ValidationIssue(error.code, str(error)))
    if _has_uncited_number(REFERENCE.sub(" ", answer), scope):
        issues.append(
            ValidationIssue("uncited_number", "Write every number as an evidence reference such as {EV-001:change}.")
        )
    sentences = answer_sentences(answer)
    if any(not REFERENCE.sub(" ", sentence).strip(" .,;:!?") for sentence in sentences):
        issues.append(
            ValidationIssue(
                "empty_sentence", "Each item of the answer is a sentence with words; a reference alone is not."
            )
        )
    if any(not REFERENCE.search(sentence) for sentence in sentences):
        issues.append(
            ValidationIssue(
                "uncited_sentence",
                "Cite evidence in every sentence, with a value reference such as {EV-002:Order rate} or a bare "
                "reference such as {EV-003}. What the data cannot show goes in the unknown claim, not the answer.",
            )
        )
    unnamed = list(dict.fromkeys(label for sentence in sentences for label in _unnamed_rows(sentence, registry)))
    if unnamed:
        issues.append(
            ValidationIssue(
                "label_not_named",
                "Name in words, in the same sentence, each row you cite, as its evidence line lists it: "
                f"{', '.join(unnamed)}. A reference gives the values of the row it names, so the words around it must "
                "name that same row; a funnel step's conversion is not the order rate.",
            )
        )
    if any(_numbers_without_words(sentence) for sentence in sentences):
        issues.append(
            ValidationIssue(
                "numbers_without_words",
                "Put each reference next to the words that say what it is, inside the sentence: never two references "
                "side by side with only a space between them, and nothing after the sentence's full stop.",
            )
        )
    if any(_reversed_periods(sentence, registry) for sentence in sentences):
        issues.append(
            ValidationIssue(
                "periods_reversed",
                "Give the earlier period first: from {EV-001:comparison} to {EV-001:current}, or from "
                "{EV-002:Order rate:from} to {EV-002:Order rate:to}.",
            )
        )
    if any(_several_sentences(sentence, registry) for sentence in sentences):
        issues.append(ValidationIssue("several_sentences_in_one_item", "Write exactly one sentence per item of the answer."))
    decomposition = next(
        (record for record in registry.records
         if record.tool_name == "revenue_decomposition" and record.as_dict().get("available") is not False),
        None,
    )
    term = _asked_term(decomposition, focus) if decomposition is not None else None
    item = asked_item(question) if scope.comparison_period is not None else None
    item_issue = _asked_item_issue(sentences[0], item, registry) if sentences and item else None
    if item_issue is not None:
        issues.append(item_issue)
    elif item is None and sentences and scope.comparison_period is not None and term is not None and not _gives_value(
        sentences[0], decomposition.evidence_id, term
    ):
        issues.append(
            ValidationIssue(
                "reason_not_first",
                "The first sentence answers the question: give the change and what moved most with its value, for "
                f"example {{{decomposition.evidence_id}:{term}:size}} or {{{decomposition.evidence_id}:{term}:from}} to "
                f"{{{decomposition.evidence_id}:{term}:to}}; the evidence line already lists it.",
            )
        )
    missing = _missing_offsets(answer, registry)
    if missing:
        issues.append(
            ValidationIssue(
                "offset_missing",
                "A decomposition term you cite moved more than the whole change; also name the term that moved against "
                f"it, in a sentence citing that record: {', '.join(missing)}.",
            )
        )
    numbers = [key for match in REFERENCE.finditer(answer) if match.group(2)
               if (key := _number_key(match.group(1), match.group(2), _tool(registry, match.group(1)))) is not None]
    if len(numbers) != len(set(numbers)):
        issues.append(
            ValidationIssue(
                "repeated_number",
                "Write each number once; refer back to it in words, for example 'most of the drop'.",
            )
        )
    limit = max_words or MAX_ANSWER_WORDS
    most = max_sentences or MAX_ANSWER_SENTENCES
    prose = [REFERENCE.sub(" ", sentence) for sentence in sentences]
    words = sum(len(text.split()) for text in prose) + len(REFERENCE.findall(answer))
    if len(sentences) > most or words > limit:
        issues.append(
            ValidationIssue("answer_too_long", f"Answer in at most {most} sentences and about {limit} words.")
        )
    return issues


def validate_report(
    report: InvestigationReport, registry: EvidenceRegistry
) -> ValidationResult:
    issues: list[ValidationIssue] = []
    for claim in report.claims:
        issues.extend(_claim_issues(claim, report.scope, registry))
    issues.extend(_completeness_issues(report))

    cited = dict.fromkeys(
        evidence_id for claim in report.claims for evidence_id in claim.evidence_ids
    )
    for evidence_id in cited:
        record = registry.get(evidence_id)
        if record is not None:
            issues.extend(validate_evidence(record).issues)
    return ValidationResult(tuple(issues))

