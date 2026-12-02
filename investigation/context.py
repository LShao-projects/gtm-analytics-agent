"""A question's scope from its words and the dashboard's settings: the periods it names or the page shows, its revenue
basis, the time words the agent cannot turn into whole months, and whether the periods fall within complete months of
data."""

from __future__ import annotations

from datetime import datetime, timedelta
import re

from dashboard.data import DatabaseMetadata, core_end, reporting_months
from dashboard.filters import comparison_period as _comparison_period
from dashboard.models import DatePeriod, FilterSpec
from investigation.models import (
    ClarificationRequest,
    DashboardContext,
    DataCoverage,
    ResolvedScope,
    RevenueBasis,
    ScopeSource,
)


_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_MONTH_NAME_PATTERN = "|".join(sorted(_MONTHS, key=len, reverse=True))
_EXPLICIT_MONTH_PATTERNS = (
    re.compile(
        rf"\b(?P<month>{_MONTH_NAME_PATTERN})\.?\s+(?P<year>20\d{{2}})\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?P<year>20\d{2})-(?P<month>0?[1-9]|1[0-2])\b"),
    # The Chinese form: the year, then the month's number, with the characters for year and month.
    re.compile(r"(?P<year>20\d{2})\s*\u5e74\s*(?P<month>1[0-2]|0?[1-9])\s*\u6708"),
)


_YEAR = r"(?P<year>20\d{2})"
# A quarter's number as an ordinal ("first", "1st") or as a Chinese numeral from one to four.
_QUARTER_WORDS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
                  "\u4e00": 1, "\u4e8c": 2, "\u4e09": 3, "\u56db": 4}
_QUARTER_PATTERNS = (
    re.compile(rf"\bQ(?P<quarter>[1-4])\s*(?:of\s+|,\s*)?{_YEAR}\b", re.IGNORECASE),
    re.compile(rf"\b{_YEAR}\s*Q(?P<quarter>[1-4])\b", re.IGNORECASE),
    re.compile(rf"\b(?P<quarter>first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter\s+(?:of\s+)?{_YEAR}\b",
               re.IGNORECASE),
    # The Chinese form: the year, then the quarter's number, with the characters for year and quarter.
    re.compile(rf"{_YEAR}\s*\u5e74\s*\u7b2c?\s*(?P<quarter>[\u4e00\u4e8c\u4e09\u56db1-4])\s*\u5b63\u5ea6?"),
)
_YEAR_PATTERN = re.compile(r"(?<![\d-])(?P<year>20\d{2})(?![\d-])")
_BARE_MONTH = re.compile(rf"\b(?P<month>{_MONTH_NAME_PATTERN})\b\.?", re.IGNORECASE)
# Month names that are also common words count only when written with a capital letter.
_WORD_MONTHS = {"may", "march"}
# _COUNTED_BACK: a time counted back from today ("last week", "yesterday", or a Chinese equivalent); a time counted
# forward ("next three months") is not included. Such a question asks about a past period, so the agent asks which
# months it means even when it would otherwise refuse the question as unsupported (for a weekly grain, for example).
# _UNREADABLE_TIME: time words the agent cannot turn into whole months (see unreadable_time). Neither pattern matches
# "this month", "this quarter" or "these months", which mean the period the page shows.
_COUNTED_BACK = re.compile(
    r"\b(?:last|previous|past|prior|recent)\s+(?:\d+\s+|few\s+|couple\s+of\s+|two\s+|three\s+|six\s+"
    r"|twelve\s+)?(?:days?|weeks?|months?|quarters?|years?)\b"
    r"|\b(?:yesterday|today|this\s+week)\b"
    r"|\u4e0a\u5468|\u4e0a\u4e2a?\u661f\u671f|\u4e0a\u4e2a?\u6708|\u4e0a\u5b63\u5ea6|\u4e0a\u4e00\u5b63\u5ea6|\u53bb\u5e74|\u6628\u5929|\u4eca\u5929|\u672c\u5468|\u8fd9\u5468|\u6700\u8fd1|\u8fd1\u671f|\u8fc7\u53bb",
    re.IGNORECASE,
)
_UNREADABLE_TIME = re.compile(
    r"\b(?:last|previous|past|prior|next|coming|recent)\s+(?:\d+\s+|few\s+|couple\s+of\s+|two\s+|three\s+|six\s+"
    r"|twelve\s+)?(?:days?|weeks?|months?|quarters?|years?)\b"
    r"|\b(?:yesterday|today|daily|weekly|weekends?|weeks?|days?)\b"
    r"|\b(?:ytd|mtd|year[- ]to[- ]date|month[- ]to[- ]date)\b"
    r"|(?<!20\d\d\s)(?<!20\d\d)\bQ[1-4]\b(?!\s*(?:of\s+|,\s*)?20\d{2})",
    re.IGNORECASE,
)


def _mask(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def _named_periods(question: str) -> tuple[DatePeriod, ...]:
    """The periods a question names, in the order it names them: months (June 2014, 2014-06), quarters (Q1 2014),
    whole years (2013), and months without a year that share the one year the question writes (May and June 2014)."""
    found: list[tuple[int, DatePeriod]] = []
    text = question
    years: set[int] = set()
    for pattern in _EXPLICIT_MONTH_PATTERNS:
        for match in pattern.finditer(question):
            token = match.group("month").lower().rstrip(".")
            month = _MONTHS[token] if token in _MONTHS else int(token)
            year = int(match.group("year"))
            years.add(year)
            found.append((match.start(), _month_period(datetime(year, month, 1))))
            text = _mask(text, match.start(), match.end())
    for pattern in _QUARTER_PATTERNS:
        for match in pattern.finditer(text):
            quarter = match.group("quarter").lower()
            number = _QUARTER_WORDS.get(quarter) or int(quarter)
            year = int(match.group("year"))
            years.add(year)
            first = f"{year}-{3 * number - 2:02d}"
            found.append((match.start(), DatePeriod.from_months(first, f"{year}-{3 * number:02d}")))
            text = _mask(text, match.start(), match.end())
    standalone = list(_YEAR_PATTERN.finditer(text))
    bare = [
        match for match in _BARE_MONTH.finditer(text)
        if match.group("month").lower() not in _WORD_MONTHS or match.group("month")[0].isupper()
    ]
    shared = years | {int(match.group("year")) for match in standalone}
    if bare and len(shared) == 1:
        year = shared.pop()
        for match in bare:
            token = match.group("month").lower().rstrip(".")
            found.append((match.start(), _month_period(datetime(year, _MONTHS[token], 1))))
        standalone = [] if not years else standalone
    for match in standalone:
        year = match.group("year")
        found.append((match.start(), DatePeriod.from_months(f"{year}-01", f"{year}-12")))
    ordered: list[DatePeriod] = []
    for _, period in sorted(found, key=lambda item: item[0]):
        if period not in ordered:
            ordered.append(period)
    return tuple(ordered)


def without_dates(text: str) -> str:
    """`text` with every month, quarter and year written in a fixed format (June 2014, Q1 2014, 2013) taken out."""
    for pattern in (*_EXPLICIT_MONTH_PATTERNS, *_QUARTER_PATTERNS, _YEAR_PATTERN):
        text = pattern.sub(" ", text)
    return text


def _clipped(period: DatePeriod, coverage: DataCoverage | None) -> DatePeriod:
    """A named quarter or year cut to the complete months the data covers, when it only partly overlaps them."""
    if coverage is None or period.month_count == 1:
        return period
    first = max(period.start, datetime.strptime(coverage.first_month, "%Y-%m"))
    last_month = min((period.end - timedelta(days=1)).strftime("%Y-%m"), coverage.last_month)
    if first.strftime("%Y-%m") > last_month:
        return period
    return DatePeriod.from_months(first.strftime("%Y-%m"), last_month)


def _month_period(value: datetime) -> DatePeriod:
    month = value.strftime("%Y-%m")
    return DatePeriod.from_months(month, month)


def span(period: DatePeriod) -> str:
    """A period in months, as a reader names it: "Apr 2012", "Apr–Dec 2012" or "Dec 2014–Feb 2015"."""
    first, last = period.start, period.end - timedelta(days=1)
    if (first.year, first.month) == (last.year, last.month):
        return first.strftime("%b %Y")
    if first.year == last.year:
        return f"{first:%b}–{last:%b %Y}"
    return f"{first:%b %Y}–{last:%b %Y}"


def previous_period(period: DatePeriod) -> DatePeriod:
    """The period of the same length that ends where `period` starts."""
    return _comparison_period(period, "Previous period")


def _period_key(period: DatePeriod) -> tuple[datetime, datetime]:
    return period.start, period.end


def _revenue_basis(
    stated: str | None, context: DashboardContext | None
) -> tuple[RevenueBasis | None, ScopeSource | None, ClarificationRequest | None]:
    if stated == "both":
        return None, None, ClarificationRequest(
            field="revenue_basis",
            question="Should I investigate Gross Revenue or Net Revenue?",
            reason="The question names both revenue bases.",
        )
    if stated in ("Gross", "Net"):
        return stated, "question", None
    if context is not None and context.revenue_basis is not None:
        return context.revenue_basis, "dashboard", None

    metric = context.primary_metric.lower() if context and context.primary_metric else ""
    if metric == "gross revenue":
        return "Gross", "dashboard", None
    if metric == "net revenue":
        return "Net", "dashboard", None
    return None, None, ClarificationRequest(
        field="revenue_basis",
        question="Should I investigate Gross Revenue or Net Revenue?",
        reason="No revenue basis is explicit in the question or dashboard context.",
    )


# Words that look ahead, in English (next, coming, forecast, prediction, projection, will) or Chinese.
_LOOKS_AHEAD = re.compile(r"\b(?:next|coming|forecast\w*|predict\w*|project(?:ed|ion)?|will)\b|\u9884\u6d4b|\u672a\u6765|\u4e0b\u4e2a?\u6708|\u660e\u5e74",
                          re.IGNORECASE)


# A period named after "compared with", "versus" or "than" is the comparison, not the period asked about.
_COMPARED_TO = re.compile(
    r"\b(?:(?:compared?|comparing)\s+(?:it\s+|this\s+|that\s+|these\s+|them\s+)?(?:with|to|against)|versus|vs\.?|than)"
    r"\s+(?:the\s+)?(?:month\s+of\s+|quarter\s+of\s+)?"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|q[1-4]\b|20\d\d)",
    re.IGNORECASE,
)


def names_a_period(question: str) -> bool:
    """Whether the question names a month, quarter or year the agent can read."""
    return bool(_named_periods(" ".join(question.split())))


def counts_back(question: str) -> bool:
    """Whether the question names a time counted back from today, and nothing ahead of it, so it asks about a past
    period the reader can name in months."""
    return bool(_COUNTED_BACK.search(question)) and not _LOOKS_AHEAD.search(question)


_COUNT_WORDS = {"two": 2, "three": 3, "six": 6, "twelve": 12}
# A year counted back ("last year", "the previous year"), or its Chinese form.
_YEAR_BACK = re.compile(r"\b(?:last|previous|past|prior)\s+years?\b|\u53bb\u5e74", re.IGNORECASE)
_MONTHS_BACK = re.compile(r"\b(?:last|previous|past|prior|recent)\s+(\d+|two|three|six|twelve)\s+months?\b",
                          re.IGNORECASE)
# One unit counted back with no number ("last month", "the previous quarter"), and the months in that unit.
# _UNIT_BACK also matches the Chinese forms of last month and last quarter.
_UNIT_BACK = re.compile(r"\b(?:last|previous|past|prior)\s+(month|quarter|year)\b|(\u4e0a\u4e2a?\u6708)|(\u4e0a\u4e00?\u5b63\u5ea6)",
                        re.IGNORECASE)
_UNIT_MONTHS = {"month": 1, "quarter": 3, "year": 12}


def _restates_page(text: str, context: DashboardContext | None) -> bool:
    """Whether a time counted back only restates the page's own setting: "the previous year" on a page that compares
    with the previous year; "last month" (or quarter, or year) on a page that shows one such unit and compares it with
    the one before or with nothing; or "the last six months" on a page that shows six months."""
    if context is None or context.current_period is None:
        return False
    if _YEAR_BACK.fullmatch(text) and context.comparison_mode == "Previous year":
        return True
    unit = _UNIT_BACK.fullmatch(text)
    if unit is not None:
        name = (unit.group(1) or ("month" if unit.group(2) else "quarter")).lower()
        return (context.current_period.month_count == _UNIT_MONTHS[name]
                and context.comparison_mode in ("Previous period", "None"))
    months = _MONTHS_BACK.fullmatch(text)
    if months is None:
        return False
    count = months.group(1).lower()
    return int(_COUNT_WORDS.get(count, count if count.isdigit() else 0)) == context.current_period.month_count


def unreadable_time(question: str, context: DashboardContext | None = None) -> bool:
    """Whether the question names a time the agent cannot turn into whole months (a week, a day, a time counted back
    from today), leaving out a time that only restates the page's periods, which the page already gives."""
    times = [match.group(0) for match in _UNREADABLE_TIME.finditer(question)]
    if counts_back(question):
        times += [match.group(0) for match in _COUNTED_BACK.finditer(question)]
    return any(not _restates_page(text, context) for text in times)


TIME_CLARIFICATION = ClarificationRequest(
    field="current_period",
    question="Which months should I use? I read whole months, quarters and years, such as June 2014, Q1 2014 or 2013.",
    reason="The question names a time the agent cannot turn into whole months (a week, a day, or a period counted "
           "back from today).",
)


def resolve_scope(
    question: str,
    context: DashboardContext | None = None,
    *,
    asks_change: bool = True,
    revenue_basis: str | None = None,
) -> ResolvedScope | ClarificationRequest:
    """Resolve the periods and revenue basis a question needs, without calculating metrics.

    Whether the question asks about a change and which revenue basis it names ("Gross", "Net", "both" or None) come
    from the reading of the question; this function applies them with the months the question names and the
    dashboard settings, and asks for whatever is still missing or conflicting.
    """

    normalized_question = " ".join(question.split())
    if not normalized_question:
        return ClarificationRequest(
            field="question",
            question="What revenue question would you like to investigate?",
            reason="The question is blank.",
        )

    basis, basis_source, basis_error = _revenue_basis(revenue_basis, context)
    if basis_error is not None:
        return basis_error

    if unreadable_time(normalized_question, context):
        return TIME_CLARIFICATION
    coverage = context.coverage if context is not None else None
    asked = _named_periods(normalized_question)
    named = tuple(_clipped(period, coverage) for period in asked)
    notes = [
        f"The data covers complete months from {_month_label(coverage.first_month)} to "
        f"{_month_label(coverage.last_month)}, so {span(before)} is read as {span(after)}."
        for before, after in zip(asked, named) if before != after
    ]
    requires_comparison = asks_change or len(named) == 2
    if len(named) > 2:
        return ClarificationRequest(
            field="current_period",
            question="Which two periods should I compare?",
            reason="The question names more than two distinct periods.",
        )

    current_period: DatePeriod | None
    comparison_period: DatePeriod | None
    current_source: ScopeSource
    comparison_source: ScopeSource | None

    if len(named) == 2:
        comparison_period, current_period = sorted(named, key=lambda period: period.start)
        current_source = "question"
        comparison_source = "question"
    elif (len(named) == 1 and context is not None and context.current_period is not None
          and _COMPARED_TO.search(normalized_question)):
        # "How did this compare with March 2012?": the named period is what the page's period is compared with.
        current_period, current_source = context.current_period, "dashboard"
        comparison_period, comparison_source = named[0], "question"
        requires_comparison = True
    elif len(named) == 1:
        current_period = named[0]
        current_source = "question"
        comparison_period = None
        comparison_source = None
        if requires_comparison:
            context_current_matches = (
                context is not None
                and context.current_period is not None
                and _period_key(context.current_period) == _period_key(current_period)
            )
            if context_current_matches and context.comparison_period is not None:
                comparison_period = context.comparison_period
                comparison_source = "dashboard"
            else:
                # A change in a named period is read as a change from the period of the same length before it; when
                # that period starts before the data does, a period of several months is read from its own trend.
                comparison_period = previous_period(current_period)
                comparison_source = "default"
                if (current_period.month_count > 1 and coverage is not None
                        and comparison_period.start.strftime("%Y-%m") < coverage.first_month):
                    notes.append(
                        f"The data starts in {_month_label(coverage.first_month)}, so there is no complete "
                        f"{span(comparison_period)} to compare {span(current_period)} with; this reads the monthly "
                        f"trend within {span(current_period)} instead."
                    )
                    comparison_period, comparison_source, requires_comparison = None, None, False
                elif comparison_period.start.strftime("%Y-%m") >= (coverage.first_month if coverage else ""):
                    notes.append(
                        f"{span(current_period)} is compared with {span(comparison_period)}, the "
                        f"{'month' if current_period.month_count == 1 else 'period of the same length'} before it."
                    )
    else:
        if context is None or context.current_period is None:
            return ClarificationRequest(
                field="current_period",
                question="Which current period should I analyze?",
                reason="No current period is explicit or available from the dashboard.",
            )
        current_period = context.current_period
        current_source = "dashboard"
        comparison_period = context.comparison_period if requires_comparison else None
        comparison_source = (
            "dashboard" if requires_comparison and comparison_period is not None else None
        )
        if requires_comparison and comparison_period is None and current_period.month_count > 1:
            # With no comparison period, a change across the page's months is read from their trend.
            requires_comparison = False
        elif (requires_comparison and comparison_period is None and coverage is not None
              and previous_period(current_period).start.strftime("%Y-%m") < coverage.first_month):
            # The page's one month is the first month of data: the month before it is what a comparison would need,
            # and the boundary check says it is not in the data, instead of asking which comparison to use.
            comparison_period, comparison_source = previous_period(current_period), "default"

    if requires_comparison and comparison_period is None:
        return ClarificationRequest(
            field="comparison_period",
            question="Which comparison period should I use?",
            reason="The question asks about a change, but no comparison period is available.",
        )

    assert basis is not None
    assert basis_source is not None
    assert current_period is not None
    return ResolvedScope(
        question=normalized_question,
        current_period=current_period,
        comparison_period=comparison_period,
        filters=context.filters if context is not None else FilterSpec(),
        revenue_basis=basis,
        metric="net_revenue" if basis == "Net" else "gross_revenue",
        requires_comparison=requires_comparison,
        revenue_basis_source=basis_source,
        current_period_source=current_source,
        comparison_period_source=comparison_source,
        note=" ".join(notes),
    )



_BOUNDARY_TEXT = {
    "out_of_range": "The requested period is outside the data, so there is nothing to compare.",
    "incomplete_month": "The requested period includes an incomplete month, so a comparison would be misleading.",
    "comparison_before_coverage": (
        "The comparison period would start before the first complete month, so no comparison is made."
    ),
}


def data_coverage(metadata: DatabaseMetadata) -> DataCoverage | None:
    """The first and last complete reporting months the dashboard offers, the date the source data starts and the date
    the core data ends, for one database; None when it has no complete reporting months."""
    months = reporting_months(metadata)
    final = core_end(metadata)
    if not months or final is None or not metadata.session_min:
        return None
    return DataCoverage(months[0], months[-1], metadata.session_min[:10], final.strftime("%Y-%m-%d"))


def _period_months(period: DatePeriod) -> list[str]:
    months, current = [], period.start
    while current < period.end:
        months.append(current.strftime("%Y-%m"))
        current = datetime(current.year + current.month // 12, current.month % 12 + 1, 1)
    return months


def boundary_reason(scope: ResolvedScope, coverage: DataCoverage | None) -> str | None:
    """Why a resolved scope falls outside the complete reporting months, or None when it does not."""
    if coverage is None:
        return None
    outside = [
        month
        for month in _period_months(scope.current_period)
        if not coverage.first_month <= month <= coverage.last_month
    ]
    if outside:
        edges = {coverage.source_start[:7], coverage.core_end[:7]}
        return "incomplete_month" if set(outside) <= edges else "out_of_range"
    if scope.comparison_period is not None and any(
        month < coverage.first_month for month in _period_months(scope.comparison_period)
    ):
        return "comparison_before_coverage"
    return None


def _month_label(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%b %Y")


def boundary_sentence(reason: str, coverage: DataCoverage, scope: ResolvedScope | None = None) -> str:
    """Why the question cannot be answered for the periods it asks about, naming them, and what the data covers."""
    covered = (f"The data covers complete months from {_month_label(coverage.first_month)} to "
               f"{_month_label(coverage.last_month)}; source data starts on {coverage.source_start} and core data "
               f"ends on {coverage.core_end}.")
    if scope is None:
        return f"{_BOUNDARY_TEXT[reason]} {covered}"
    current = span(scope.current_period)
    if (reason == "comparison_before_coverage" and scope.comparison_period is not None
            and scope.comparison_period_source == "default" and scope.current_period_source == "dashboard"
            and scope.current_period.month_count == 1):
        text = (f"{current} is the first complete month of data, so there is no earlier month to compare it with. "
                f"Choose a later month to see how it changed.")
    elif reason == "comparison_before_coverage" and scope.comparison_period is not None:
        text = (f"{current} would be compared with {span(scope.comparison_period)}, which is before the first complete "
                f"month of data ({_month_label(coverage.first_month)}), so no comparison is made. Choose a later "
                f"period, or set Compare with to None to read the trend of the months shown.")
    elif reason == "incomplete_month":
        text = (f"{current} includes a month the data covers only in part, so a comparison would be misleading.")
    else:
        text = f"{current} is outside the data, so there is nothing to compare."
    return f"{text} {covered}"
