"""Gold-set case files: inventory, split isolation, agreement with gold-set.md, and recomputation."""

import json
import re
from pathlib import Path

import pytest

from dashboard.data import DEFAULT_DATABASE
from evaluation import build_cases
from evaluation.build_cases import (
    CASES,
    DOLLARS,
    RATE,
    IndependentEngine,
    case_files,
    ToolsEngine,
    expected_for,
    flatten,
    graded,
    is_count,
    is_rate,
    reconcile,
    rounded,
)

ROOT = Path(__file__).parents[1]
CASE_DIR = ROOT / "evaluation/cases"
GOLD_SET = ROOT / "evaluation/gold-set.md"
NUMBER = re.compile(r"[-+]?\$[\d,]+\.\d{2}|[-+]?\d+\.\d{2}%|[-+]\d+\.\d{2} pp|\b\d{1,3}(?:,\d{3})+\b")
NOT_CASE_VALUES = {"$0.01", "1,000"}  # the freezing tolerance and the sample threshold in a note


def load(case_id: str) -> dict:
    return json.loads((CASE_DIR / f"{case_id}.json").read_text())


def test_case_files_match_the_reviewed_set():
    files = sorted(path.stem for path in case_files())
    assert files == sorted(case.case_id for case in CASES)
    single = [case for case in CASES if case.first_turn is None]
    follow_ups = [case for case in CASES if case.first_turn is not None]
    assert len(single) == 87 and len(follow_ups) == 5
    assert sum(case.split == "development" for case in single) == 24
    assert sum(case.split == "held_out" for case in single) == 9
    assert sum(case.split == "final_test" for case in single) == 12
    assert sum(case.split == "gaps" for case in single) == 14
    assert sum(case.split == "test3" for case in single) == 28
    for case in CASES:
        assert load(case.case_id)["status"] in {"RECONCILED", "FROZEN"}


def test_an_as_of_month_belongs_to_one_split():
    months = {"development": set(), "held_out": set(), "final_test": set(), "gaps": set(), "test3": set()}
    for case in CASES:
        if case.as_of_month:
            months[case.split].add(case.as_of_month)
    assert months["development"].isdisjoint(months["held_out"])
    assert months["final_test"].isdisjoint(months["development"] | months["held_out"])


def test_the_second_test_set_reuses_no_window_another_case_asks_about():
    """Every reportable month is used by some earlier case (the all-months trend cases cover them all), so T3 cannot
    keep to unused months: it uses no window another case uses, and no single month another case asks about alone."""
    def window(case):
        page = case.scope or case.page
        return (page.start, page.end) if page else None

    earlier = {window(case) for case in CASES if case.split != "test3"} - {None}
    single = {start for start, end in earlier if start == end}
    for case in CASES:
        if case.split == "test3" and window(case):
            start, end = window(case)
            assert (start, end) not in earlier and not (start == end and start in single), case.case_id


def test_follow_ups_keep_the_split_of_their_first_turn():
    by_id = {case.case_id: case for case in CASES}
    for case in CASES:
        if case.first_turn:
            assert case.split == by_id[case.first_turn].split
            assert load(case.case_id)["contract"]["first_turn"] == case.first_turn


def _formatted_numbers(expected: dict) -> tuple[set[str], set[str]]:
    signed, unsigned = set(), set()
    for path, value in flatten(expected):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        if is_count(path):
            unsigned.add(f"{value:,}")
        elif is_rate(path):
            unsigned.add(f"{abs(value) * 100:.2f}%")
            signed.add(f"{value * 100:+.2f}%")
        else:
            unsigned.add(f"${abs(value):,.2f}")
            signed.add(f"{'+' if value >= 0 else '-'}${abs(value):,.2f}")
    for before, after in expected.get("funnel_step_conversion_comparison_then_current", {}).values():
        if before is not None and after is not None:
            signed.add(f"{(after - before) * 100:+.2f} pp")
    return signed, unsigned


def test_every_number_in_gold_set_markdown_comes_from_a_case_file():
    signed, unsigned = set(), set()
    for case in CASES:
        more_signed, more_unsigned = _formatted_numbers(load(case.case_id)["expected"])
        signed |= more_signed
        unsigned |= more_unsigned
    missing = [
        token
        for token in NUMBER.findall(GOLD_SET.read_text())
        if token not in NOT_CASE_VALUES and token not in (signed if token[0] in "+-" else unsigned)
    ]
    assert missing == []


def test_d01_matches_the_frozen_gold_file():
    gold = json.loads((CASE_DIR / "revenue_may_june_2014_gold.json").read_text())["expected"]
    new = load("D-01")["expected"]
    for key, pair in gold["kpis_comparison_then_current"].items():
        tolerance = RATE if key == "conversion_rate" else DOLLARS
        assert new["kpis_comparison_then_current"][key] == pytest.approx(pair, abs=tolerance), key
    assert new["revenue_change"] == pytest.approx(gold["gross_change"], abs=DOLLARS)
    assert new["decomposition"] == pytest.approx(gold["gross_decomposition"], abs=DOLLARS)
    for dimension, segments in new["segments"].items():
        for segment, delta in segments.items():
            assert delta == pytest.approx(gold["segment_contributions"][dimension][segment], abs=DOLLARS)
    for step, pair in gold["funnel_step_conversion_comparison_then_current"].items():
        stored = new["funnel_step_conversion_comparison_then_current"][step]
        assert stored == pytest.approx(pair, abs=RATE), step


def test_a_frozen_case_is_never_overwritten_with_different_values(tmp_path, monkeypatch):
    monkeypatch.setattr(build_cases, "CASE_DIR", tmp_path)
    frozen = {"case_id": "X-01", "status": "FROZEN", "frozen_on": "2026-11-28", "approved_by": "User",
              "expected": {"revenue_change": 1.0}}
    (tmp_path / "X-01.json").write_text(json.dumps(frozen))

    with pytest.raises(SystemExit):
        build_cases.write({"case_id": "X-01", "status": "RECONCILED", "expected": {"revenue_change": 2.0}}, None)
    build_cases.write({"case_id": "X-01", "status": "RECONCILED", "expected": {"revenue_change": 1.0}}, None)
    frozen["expected"]["known_issue_dashboard_decomposition"] = {"Sessions": 3.0}
    (tmp_path / "X-01.json").write_text(json.dumps(frozen))
    build_cases.write({"case_id": "X-01", "status": "RECONCILED", "expected": {"revenue_change": 1.0}}, None)

    assert json.loads((tmp_path / "X-01.json").read_text()) == frozen


@pytest.mark.skipif(not DEFAULT_DATABASE.is_file(), reason="the real Maven database is not built")
def test_both_computations_reproduce_every_case_file():
    engines = (ToolsEngine(DEFAULT_DATABASE), IndependentEngine(DEFAULT_DATABASE))
    for case in CASES:
        stored = graded(load(case.case_id)["expected"])
        for engine in engines:
            _, _, _, problems = reconcile(rounded(expected_for(case, engine)), stored)
            assert problems == [], (case.case_id, type(engine).__name__, problems)


def test_development_runs_never_include_the_final_test_cases():
    from evaluation.run_eval import load_cases, select_cases

    cases = load_cases()
    everything = {case["case_id"] for case in select_cases(cases, "all")}
    final = {case["case_id"] for case in select_cases(cases, "final_test")}
    assert final == {f"T2-{index:02d}" for index in range(1, 14)}
    assert everything.isdisjoint(final) and len(everything) == 37
    gaps = {case["case_id"] for case in select_cases(cases, "gaps")}
    assert len(gaps) == 14 and gaps.isdisjoint(everything | final)
    assert [case["case_id"] for case in select_cases(cases, "all", ["D-01", "T2-01"])] == ["D-01"]


def test_t3_cases_are_their_own_split_with_page_names_and_reconciled_figures():
    import json
    from pathlib import Path

    cases = [json.loads(path.read_text()) for path in sorted((Path(__file__).parents[1] / "evaluation/cases").glob("*.json"))
             if path.stem.startswith(("T3-", "P-"))]
    assert len(cases) == 28 and {item["split"] for item in cases} == {"test3"}
    assert all((item["page"] or {}).get("name") for item in cases)
    figures = [item for item in cases if item["contract"]["type"] == "figure"]
    assert figures and all(item["expected"]["required_text"] or item["contract"].get("starts_with")
                           for item in figures)
