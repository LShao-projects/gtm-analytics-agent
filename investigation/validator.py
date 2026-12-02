"""Code checks of evidence records (their arithmetic), report claims (their evidence and form) and the model's answer
(its references, sentences, and what it leads with and covers)."""

from __future__ import annotations

from calendar import month_abbr, month_name
from dataclasses import dataclass
import math
import re

from investigation.evidence import EvidenceRecord, EvidenceRegistry
from dashboard.labels import display_label
from investigation.facts import (
    BREAKDOWN_FIELDS,
    FACT_TEMPLATES,
    PERIOD_TOOLS,
    REFERENCE,
    ROW_FIELD_ALIASES,
    FactError,
    _branch_rows,
    branch_primary,
    answer_sentences,
    named_label,
    period_rows,
    render_answer,
    render_fact,
    row_labels,
    row_shares,
    split_reference,
    summary_field,
)
from investigation.models import FACT_LEVELS, Ask, Claim, InvestigationReport, ResolvedScope


_NUMBER = re.compile(r"\d")
MAX_ANSWER_SENTENCES = 4
MAX_ANSWER_WORDS = 90
_CONCLUSIVE_STOPS = frozenset({"supported_conclusion", "minimum_sufficient_answer"})
_BOUNDARY_STOPS = frozenset(
    {"data_boundary", "diminishing_information", "tool_budget_reached", "timeout"}
)


@dataclass(frozen=True)
class ValidationIssue:
    """One problem a check found: its code, a message that explains it, and the evidence record it concerns, if any."""

    code: str
    message: str
    evidence_id: str | None = None


@dataclass(frozen=True)
class ValidationResult:
    """The issues a check found; it passes when there are none."""

    issues: tuple[ValidationIssue, ...]

    @property
    def passed(self) -> bool:
        """Whether the check found no issues."""
        return not self.issues


def _close(left: object, right: object, *, tolerance: float = 0.005) -> bool:
    try:
        return math.isclose(float(left), float(right), rel_tol=0, abs_tol=tolerance)
    except (TypeError, ValueError):
        return False


def validate_evidence(record: EvidenceRecord) -> ValidationResult:
    """Issues in one evidence record: summary changes that do not match its period values, contributions that do not
    add up to the observed change, missing fields or invalid values, or a tool that is not registered."""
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


def _free_text_issues(claim: Claim, scope: ResolvedScope, question: str = "") -> list[ValidationIssue]:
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
    if _has_uncited_number(_without_compared_numbers(claim.text, question), scope):
        issues.append(
            ValidationIssue(
                "uncited_number",
                "Numbers appear only in fact claims, which code renders from evidence.",
            )
        )
    text = claim.text.strip()
    # The Chinese full stop, exclamation mark and question mark also end a sentence.
    if claim.level == "unknown" and text and (text[0].islower() or text[-1] not in ".!?\u3002\uff01\uff1f"):
        issues.append(
            ValidationIssue(
                "unknown_not_a_sentence",
                "Write the unknown claim as one complete sentence that starts with a capital letter and ends with a "
                "period; code may show it as the answer's last sentence.",
            )
        )
    return issues


def _claim_issues(
    claim: Claim, scope: ResolvedScope, registry: EvidenceRegistry, question: str = ""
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
        _fact_issues(claim, records) if is_fact else _free_text_issues(claim, scope, question)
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
    """A key for the number a reference shows, so a number cited twice can be found: a change and its unsigned size
    share one key, and a month field returns None, since a month is not a number."""
    row, field = split_reference(path, tool_name)
    if field in ("month", "previous_month"):
        return None
    if row:
        field = ROW_FIELD_ALIASES.get(field, field)
    return evidence_id, row.casefold(), "change" if field in ("", "change", "size", "value") else field


def _missing_offsets(answer: str, registry: EvidenceRegistry) -> list[str]:
    """For each revenue decomposition record where the answer cites a term (its change, size or share) that moved more
    than the whole change, an item "<evidence id> (<term>)" naming the term that moved most against the change; the
    record is skipped when the answer already cites a term that moved against the change or names one in a sentence
    citing that record. Period values (:from, :to) are not contributions, so they do not count. Segment records are
    not checked: each breakdown is computed on its own, so one segment often exceeds the whole change with no single
    segment offsetting it."""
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


def _names_step(words: str, label: str) -> bool:
    """Whether prose already reduced by `_words` names a funnel step by its two pages in order, as in "landing sessions
    that went on to the products page" for Landing → Products."""
    first, arrow, second = label.partition("→")
    if not arrow:
        return False
    pages = [re.escape(_words(page.strip())) for page in (first, second)]
    return re.search(rf"(?<!\w){pages[0]}(?!\w).*(?<!\w){pages[1]}(?!\w)", words) is not None


# Other words that name a decomposition term, as the code-written answers themselves name it.
_TERM_NAMES = {
    "recorded-refund impact": ("recorded refunds", "recorded refund"),
    "gross aov": ("average order value", "aov", "order value"),
}


def _unnamed_rows(sentence: str, registry: EvidenceRegistry) -> list[str]:
    """Labels of the rows a sentence cites by reference without naming them in its own words."""
    prose = _words(REFERENCE.sub(" ", sentence))
    missing: list[str] = []
    for match in REFERENCE.finditer(sentence):
        record = registry.get(match.group(1))
        if record is None or not match.group(2):
            continue
        label = named_label(record, match.group(2))
        if not label or label in missing:
            continue
        names = (label, display_label(label),
                 *(_TERM_NAMES.get(label.casefold(), ()) if record.tool_name == "revenue_decomposition" else ()))
        if not any(_names(prose, name) for name in names) and not _names_step(prose, label):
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


# Asks read from the question's words when its reading lists none: what moved against the change (_AGAINST) or which
# segment of one breakdown moved most (_WHICH_SEGMENT). _AGAINST takes only words that mean the opposite direction
# whichever way the change went; "what hurt revenue?" asks for the main driver of a drop, so it does not match.
# Except for session type, these patterns also match the Chinese forms of their words.
_AGAINST = re.compile(r"\bagainst\b|\boffset\w*|\bopposite\b|\u53cd\u5411|\u62b5\u6d88", re.IGNORECASE)
_WHICH_SEGMENT = (
    ("UTM source", re.compile(r"\bwhich\s+utm\s+sources?\b|\u54ea\u4e2a\s*utm", re.IGNORECASE)),
    ("Campaign", re.compile(r"\bwhich\s+(?:\w+\s+)?campaigns?\b|\u54ea\u4e2a\s*campaign|\u54ea\u4e2a\u6d3b\u52a8", re.IGNORECASE)),
    ("Traffic source", re.compile(r"\bwhich\s+(?:\w+\s+)?(?:traffic\s+)?(?:sources?|channels?)\b|\u54ea\u4e2a\u6e20\u9053|\u54ea\u4e2a\u6765\u6e90",
                                  re.IGNORECASE)),
    ("Device", re.compile(r"\bwhich\s+(?:\w+\s+)?devices?\b|\u54ea\u4e2a\u8bbe\u5907|\u54ea\u79cd\u8bbe\u5907", re.IGNORECASE)),
    ("Session type", re.compile(r"\bwhich\s+(?:\w+\s+)?session\s+types?\b|new\s+or\s+repeat", re.IGNORECASE)),
)
# Issue codes about what the answer leads with and what it covers. When the repairs run out and these are the only
# issues, the model's answer is kept if its first sentence gives a value, since a code-written answer would cover the
# asks no better.
SHAPE_CODES = frozenset({"reason_not_first", "asked_item_not_first", "asked_item_missing", "yes_no_not_first",
                         "limit_in_answer"})
# Phrases that say what the data cannot show. A partly answerable answer must not use them: code already states the
# limit in the sentences it adds before and after the model's facts.
_STATES_LIMIT = re.compile(
    r"\b(?:cannot|can't|can not|could not|does not|doesn't|do not|don't)\s+(?:show|tell|prove|say|establish|determine|"
    r"confirm|attribute)\b", re.IGNORECASE)
# Which tools' rows answer each kind of ask, and the measures only a one-period breakdown gives (a change tool's rows
# give the change in revenue, step conversion or recorded refunds).
_ASK_TOOLS = {
    "segment": ("segment_contributions", "segment_breakdown"),
    "funnel_step": ("funnel_steps", "funnel_breakdown"),
    "product": ("product_refunds", "product_breakdown"),
}
_BREAKDOWN_ONLY = {
    "segment": frozenset({"sessions", "orders", "order_rate", "revenue_per_session", "final_conversion",
                          "sessions_before", "sessions_change"}),
    "funnel_step": frozenset({"lost", "reached"}),
    "product": frozenset({"revenue", "units", "gross_margin", "cohort_refund_rate"}),
}


def leads_with_a_value(answer: str) -> bool:
    """Whether the answer's first sentence cites at least one evidence value. Once the repairs run out, an answer that
    fails only shape checks is kept only when this holds; one with no figure up front adds nothing over the answer
    code writes."""
    sentences = answer_sentences(answer)
    return bool(sentences) and re.search(_VALUE, sentences[0]) is not None


def asked_item(question: str) -> tuple[str, str | None] | None:
    """("against", None) when the question's words ask what moved against the change, ("segment", dimension) when they
    ask which segment of one breakdown moved most, and None otherwise."""
    if _AGAINST.search(question):
        return "against", None
    for dimension, pattern in _WHICH_SEGMENT:
        if pattern.search(question):
            return "segment", dimension
    return None


def question_asks(question: str) -> tuple[Ask, ...]:
    """The asks the question's words show, for a reading that names none."""
    item = asked_item(question)
    if item is None:
        return ()
    kind, dimension = item
    return (Ask("against"),) if kind == "against" else (Ask("segment", dimension=dimension),)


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


AskRow = tuple[str, str, "frozenset[str] | None"]


def ask_rows(ask: Ask, registry: EvidenceRegistry) -> list[AskRow]:
    """(evidence id, row label, reference fields) for every evidence row that answers `ask`; fields is None when any
    value of the row answers it. The whole change ("change") has no rows of its own."""
    if ask.item == "against":
        return [(evidence_id, label, None) for evidence_id, label in _against_rows(registry)]
    rows: list[AskRow] = []
    for record in registry.records:
        payload = record.as_dict()
        if ask.item == "change" or payload.get("available") is False:
            continue
        if ask.item == "term":
            if record.tool_name == "revenue_decomposition":
                rows += [(record.evidence_id, label, None) for label in row_labels(record)
                         if label.casefold() == (ask.term or "").casefold()]
            continue
        if record.tool_name not in _ASK_TOOLS[ask.item]:
            continue
        if ask.item == "segment" and ask.dimension and payload.get("dimension") != ask.dimension:
            continue
        fields = None
        if record.tool_name in BREAKDOWN_FIELDS and ask.measure:
            _, _, default, measures = BREAKDOWN_FIELDS[record.tool_name]
            if ask.measure not in measures:
                continue
            fields = frozenset({ask.measure, *(("", "value") if ask.measure == default else ())})
        elif ask.measure in _BREAKDOWN_ONLY[ask.item]:
            continue
        rows += [(record.evidence_id, label, fields) for label in row_labels(record)]
    return rows


# Words that say a row is absent or did not move, as in "No UTM source lost sessions" or "there was no Paid Social".
_ABSENT = re.compile(r"\b(?:no|none|not|never|neither|nor|without)\b|n't\b", re.IGNORECASE)


def _cites(sentence: str, rows: list[AskRow], registry: EvidenceRegistry) -> bool:
    """Whether a sentence gives a value of one of `rows` (a reference to the row, with a field the row allows), or says
    that no row fits while citing the record that lists them (an absent row has no value to give)."""
    wanted = {(evidence_id, label.casefold()): fields for evidence_id, label, fields in rows}
    for match in REFERENCE.finditer(sentence):
        record = registry.get(match.group(1))
        if record is None or not match.group(2):
            continue
        row, field = split_reference(match.group(2), record.tool_name)
        fields = wanted.get((match.group(1), row.casefold()), frozenset())
        if fields is None or field in fields:
            return True
    records = {evidence_id for evidence_id, _, _ in rows}
    return bool(_ABSENT.search(REFERENCE.sub(" ", sentence))) and any(
        match.group(1) in records for match in REFERENCE.finditer(sentence)
    )


def _ask_words(ask: Ask) -> str:
    measure = f" by {ask.measure.replace('_', ' ')}" if ask.measure else ""
    if ask.item == "term":
        return f"how much {ask.term} added to or took from the change"
    if ask.item == "against":
        return "what moved against the change"
    if ask.item == "segment":
        return f"which {ask.dimension or 'segment'} stands out{measure}"
    if ask.item == "funnel_step":
        return f"which funnel step stands out{measure}"
    return f"which product stands out{measure}"


def _examples(rows: list[AskRow], ask: Ask) -> str:
    def reference(evidence_id: str, label: str, fields) -> str:
        """The reference an example gives for one row; it names the asked measure when only some of the row's values
        answer the ask."""
        field = ask.measure if fields and ask.measure else ""
        return f"{{{evidence_id}:{label}{':' + field if field else ''}}}"

    return ", ".join(reference(*row) for row in rows[:4])


# The decomposition term whose values a summary measure repeats.
_SUMMARY_TERMS = {"sessions": "Sessions", "order_rate": "Order rate", "aov": "Gross AOV"}


def _with_inputs(sentence: str, registry: EvidenceRegistry, depth: int = 0) -> str:
    """The sentence followed by extra references: the inputs of each calculation it cites, so a calculated value (a
    share of a row, a row's growth) counts as giving a value of the rows it reads; and, for each summary measure it
    cites (sessions, order rate or average order value, in either period or as a change), the decomposition term that
    holds the same measure, so citing the measure counts as giving that term."""
    added = []
    decomposition = next((record.evidence_id for record in registry.records
                          if record.tool_name == "revenue_decomposition" and record.as_dict().get("available") is not False),
                         None)
    for match in REFERENCE.finditer(sentence):
        record = registry.get(match.group(1))
        if record is None or depth >= 3:
            continue
        if record.tool_name == "calculate":
            inputs = " ".join(str(item["reference"]) for item in record.as_dict()["inputs"])
            added.append(_with_inputs(inputs, registry, depth + 1))
        elif record.tool_name == "revenue_summary" and decomposition and match.group(2):
            field = summary_field([part.strip() for part in match.group(2).split(":")]) or ""
            measure = field.split(":")[0].removeprefix("comparison_")
            if measure in _SUMMARY_TERMS:
                added.append(f"{{{decomposition}:{_SUMMARY_TERMS[measure]}:to}}")
    return " ".join([sentence, *added])


def _cites_calculation(sentence: str, registry: EvidenceRegistry) -> bool:
    """Whether a sentence cites a calculation's result. A calculation is made for a figure no evidence row gives, the
    one the question asks for, so a first sentence that gives one answers the question."""
    return any((record := registry.get(match.group(1))) is not None and record.tool_name == "calculate" and match.group(2)
               for match in REFERENCE.finditer(sentence))


def _ask_issues(sentences: list[str], asks: tuple[Ask, ...], registry: EvidenceRegistry) -> list[ValidationIssue]:
    """Issues when the first sentence does not give a value for the first ask, or no sentence gives one for a later ask;
    an ask with no evidence row is not held to it."""
    calculated_first = _cites_calculation(sentences[0], registry)
    sentences = [_with_inputs(sentence, registry) for sentence in sentences]
    issues = []
    first = asks[0]
    rows = ask_rows(first, registry)
    if first.item != "change" and rows and not calculated_first and not _cites(sentences[0], rows, registry):
        issues.append(ValidationIssue(
            "asked_item_not_first",
            f"The question asks {_ask_words(first)}, so the first sentence answers that with its value, such as "
            f"{_examples(rows, first)}; do not repeat the whole change first.",
        ))
    missing = []
    for ask in asks[1:]:
        rows = ask_rows(ask, registry)
        if rows and not any(_cites(sentence, rows, registry) for sentence in sentences):
            missing.append(f"{_ask_words(ask)} (such as {_examples(rows, ask)})")
    if missing:
        issues.append(ValidationIssue(
            "asked_item_missing",
            f"The question also asks {'; and '.join(missing)}: give each its value in the answer.",
        ))
    return issues


def _primary_rows(registry: EvidenceRegistry) -> list[tuple[str, str]]:
    """(evidence id, row label) for the row that moved most with the change in each segment, funnel or product record:
    naming one of these first also answers "why", as the decomposition term that moved most does."""
    rows = []
    for record in registry.records:
        payload = record.as_dict()
        if payload.get("available") is False:
            continue
        if record.tool_name == "funnel_steps":
            primary = branch_primary(record, payload)
            if primary is not None:
                rows.append((record.evidence_id, primary.label))
        elif record.tool_name in ("segment_contributions", "product_refunds"):
            shares = row_shares(record)
            if shares:
                rows.append((record.evidence_id, max(shares, key=shares.get)))
    return rows


def _gives_value(sentence: str, evidence_id: str, term: str) -> bool:
    """Whether a sentence cites a value of `term` from `evidence_id` (an amount, share or a period value)."""
    for match in REFERENCE.finditer(sentence):
        parts = [part.strip() for part in (match.group(2) or "").split(":")]
        if match.group(1) == evidence_id and parts[0] and parts[0].casefold() == term.casefold():
            return True
    return False


# A bare reference right after words that lead into a figure ("revenue was {EV-001}") renders as "revenue was".
_BARE_AFTER_LEAD_IN = re.compile(
    r"\b(?:was|were|is|are|at|of|to|by|from|totaled|totalled|totaling|totalling|reached|about|around|roughly|nearly)"
    r"\s+\{EV-\d+\}", re.IGNORECASE)
# A breakdown of the current period alone; "from" before one of its values presents a current value as a start.
_ONE_PERIOD_BREAKDOWNS = frozenset({"segment_breakdown", "funnel_breakdown", "product_breakdown"})
_CHANGE_VERB = (r"(?:fell|falls?|rose|rises?|grew|grows?|dropped|drops?|declined|increased|decreased|went|moved|"
                r"changed|climbed|slipped|jumped|edged|shrank|improved|worsened)")
# A one-period value presented as the start of a change: after a change verb ("fell from {EV-003:mobile}") or before
# "to" and another value ("from {EV-003:mobile} to {EV-002:…}"). "Orders from {EV-003:Direct:sessions} sessions" says
# where the orders came from, so it is not one.
_FROM_REFERENCE = re.compile(
    rf"\b{_CHANGE_VERB}\b(?:\s+[\w-]+){{0,3}}?\s+from\s+\{{(EV-\d+):([^{{}}]+)\}}"
    rf"|\bfrom\s+\{{(EV-\d+):([^{{}}]+)\}}(?=[^.{{}}]{{0,40}}?\bto\s+\{{)", re.IGNORECASE)
_YES_OR_NO = re.compile(r"\W*(?:yes|no)\b", re.IGNORECASE)


# Two value references with only spaces between them, or one after the sentence's closing punctuation. Bare citations
# such as {EV-003} name no figure, so they may stand together.
_VALUE = r"\{EV-\d+:[^{}]+\}"
_SIDE_BY_SIDE = re.compile(rf"{_VALUE}\s+(?={_VALUE})")
_AFTER_THE_END = re.compile(rf"[.!?]\s*{_VALUE}")


def _numbers_without_words(sentence: str) -> bool:
    """Whether a sentence leaves references with no words to say what they are: side by side, or after its end."""
    return bool(_SIDE_BY_SIDE.search(sentence) or _AFTER_THE_END.search(sentence))


_EARLIER, _LATER = {"comparison", "from"}, {"current", "to"}
_SUMMARY_FROM_TO = re.compile(r"\bfrom\s+\{(EV-\d+):([^{}]+)\}\s+to\s+\{(EV-\d+):([^{}]+)\}", re.IGNORECASE)
# The measures of an asked change that the revenue decomposition splits (None is revenue itself).
_DECOMPOSED_MEASURES = (None, "revenue", "sessions", "order_rate", "refunds", "aov", "recorded_refunds")
# A number the question itself states, repeated right after a comparison word ("below $1", "more than 20%").
_COMPARED_NUMBER = re.compile(
    r"\b(?:above|below|over|under|exceed(?:s|ed|ing)?|(?:more|less|fewer|greater|higher|lower|rather)\s+than|"
    r"at\s+(?:least|most)|not|instead\s+of)\s+(\$?\d+(?:,\d{3})*(?:\.\d+)?%?)", re.IGNORECASE)
_STATED_NUMBER = re.compile(r"\$?\d+(?:,\d{3})*(?:\.\d+)?%?")


def _without_compared_numbers(text: str, question: str) -> str:
    """The answer without the numbers the question states where they follow a comparison word, so "below $1" answers
    "is it above $1?"; any other typed number still counts as one."""
    stated = set(_STATED_NUMBER.findall(question))
    return _COMPARED_NUMBER.sub(lambda match: " " if match.group(1) in stated else match.group(0), text)


def _summary_period(path: str) -> tuple[str, bool] | None:
    """(measure, whether it is the comparison period's value) for a reference to one period of a summary measure."""
    field = summary_field([part.strip() for part in path.split(":")])
    if field is None or field in ("change", "size") or ":" in field:
        return None
    if field in ("current", "comparison"):
        return "revenue", field == "comparison"
    if field.startswith("comparison_"):
        return field[len("comparison_"):], True
    return field, False


def _reversed_periods(sentence: str, registry: EvidenceRegistry | None = None) -> bool:
    """Whether a sentence cites a value's later period before its earlier one, as in "fell from {EV-001:current} to
    {EV-001:comparison}"; the order of the references is checked, not the words around them. A summary measure named
    by its period ("from {EV-001:aov} to {EV-001:comparison_aov}") is checked where "from" leads into it."""
    for match in _SUMMARY_FROM_TO.finditer(sentence):
        if registry is None or match.group(1) != match.group(3) or _tool(registry, match.group(1)) != "revenue_summary":
            continue
        start, end = _summary_period(match.group(2)), _summary_period(match.group(4))
        if start and end and start[0] == end[0] and not start[1] and end[1]:
            return True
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
    asks: tuple[Ask, ...] = (),
    yes_no: bool = False,
    partial: bool = False,
) -> list[ValidationIssue]:
    """Structural checks only: references resolve and every number is a reference; each item is one sentence with
    words that cites evidence, names each row it cites and keeps each value beside its words; periods run earlier to
    later; no bare reference follows a lead-in word, and no current-period value from a one-period breakdown is given
    as the start of a change; the first sentence answers the first ask (or gives the change and what moved most) and
    every other ask gets a value; an answer to a yes-or-no question starts with Yes or No; a partly answerable answer
    says nothing about what the data cannot show; a decomposition term beyond the whole change comes with what offset
    it; no number repeats; and the answer is short. Whether the wording matches the evidence is not checked here; the
    evaluation grades it with an AI judge."""
    issues: list[ValidationIssue] = []
    try:
        render_answer(answer, registry)
    except FactError as error:
        issues.append(ValidationIssue(error.code, str(error)))
    if _has_uncited_number(_without_compared_numbers(REFERENCE.sub(" ", answer), question), scope):
        issues.append(
            ValidationIssue("uncited_number", "Write every number as an evidence reference such as {EV-001:change}; a "
                                              "number the question states may follow a comparison word, as in 'below $1'.")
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
    bare = list(dict.fromkeys(match.group(0) for match in _BARE_AFTER_LEAD_IN.finditer(answer)))
    if bare:
        issues.append(ValidationIssue(
            "value_missing",
            f"{', '.join(bare)}: a bare reference such as {{EV-001}} shows no value, so the words before it lead into "
            "nothing; cite the value itself, such as {EV-001:current} or {EV-002:total}.",
        ))
    late = list(dict.fromkeys(
        match.group(0) for match in _FROM_REFERENCE.finditer(answer)
        if _tool(registry, evidence_id := match.group(1) or match.group(3)) in _ONE_PERIOD_BREAKDOWNS
        and split_reference(match.group(2) or match.group(4), _tool(registry, evidence_id))[1] != "sessions_before"
    ))
    if late:
        issues.append(ValidationIssue(
            "current_value_as_start",
            f"{', '.join(late)} is a current-period value from a one-period breakdown, so it cannot follow 'from': give "
            "the earlier value from a record that compares the two periods (its :from value), or drop 'from'.",
        ))
    if any(_several_sentences(sentence, registry) for sentence in sentences):
        issues.append(ValidationIssue("several_sentences_in_one_item", "Write exactly one sentence per item of the answer."))
    decomposition = next(
        (record for record in registry.records
         if record.tool_name == "revenue_decomposition" and record.as_dict().get("available") is not False),
        None,
    )
    term = _asked_term(decomposition, focus) if decomposition is not None else None
    asked = tuple(asks) or question_asks(question)
    if sentences and asked:
        issues.extend(_ask_issues(sentences, asked, registry))
    if partial and any(_STATES_LIMIT.search(REFERENCE.sub(" ", sentence)) for sentence in sentences):
        issues.append(ValidationIssue(
            "limit_in_answer",
            "Code already says what the question's other part cannot be answered with, before and after your facts; "
            "write only the facts the evidence shows, with no sentence or clause about what the data cannot show.",
        ))
    if yes_no and sentences and not _YES_OR_NO.match(REFERENCE.sub(" ", sentences[0])):
        issues.append(ValidationIssue(
            "yes_no_not_first",
            "The question asks yes or no: start the first sentence with Yes or No, then give the value that shows it.",
        ))
    # The decomposition splits revenue, so only a change in revenue or one of its terms leads with what moved most; a
    # change in another measure (orders, revenue per session) is answered with that measure.
    leads_with_change = (not asked or asked[0].item == "change") and (
        not asked or asked[0].measure in _DECOMPOSED_MEASURES)
    first = _with_inputs(sentences[0], registry) if sentences else ""
    if (leads_with_change and sentences and scope.comparison_period is not None and term is not None
            and not _cites_calculation(sentences[0], registry)
            and not _gives_value(first, decomposition.evidence_id, term)
            and not any(_gives_value(first, evidence_id, label) for evidence_id, label in _primary_rows(registry))):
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
    report: InvestigationReport, registry: EvidenceRegistry, question: str = ""
) -> ValidationResult:
    """Issues in a report's claims (their evidence, scope and form, and the fact or unknown its stop reason needs) and
    in each evidence record they cite; answer_issues checks the answer."""
    issues: list[ValidationIssue] = []
    for claim in report.claims:
        issues.extend(_claim_issues(claim, report.scope, registry, question))
    issues.extend(_completeness_issues(report))

    cited = dict.fromkeys(
        evidence_id for claim in report.claims for evidence_id in claim.evidence_ids
    )
    for evidence_id in cited:
        record = registry.get(evidence_id)
        if record is not None:
            issues.extend(validate_evidence(record).issues)
    return ValidationResult(tuple(issues))

