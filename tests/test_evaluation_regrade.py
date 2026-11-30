"""Re-grading keeps every stored structured check and judges the stored text again."""

import json
from pathlib import Path

import pytest

from evaluation.judge import MISSING_ITEM, NAMES_CAUSE, UNSUPPORTED, Verdict
from evaluation.regrade import changes, regrade, stored_result

CASE_DIR = Path(__file__).parents[1] / "evaluation/cases"


def case(case_id: str) -> dict:
    return json.loads((CASE_DIR / f"{case_id}.json").read_text())


class Recorder:
    """PASS for every answer; records what was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def __call__(self, criterion: str, source_text: str, answer: str) -> Verdict:
        self.calls.append((criterion, answer))
        return Verdict("PASS", answer, "fake")


def _turn(**fields) -> dict:
    return {"status": "report", "claims": [], "sentences": [], "refusal": None, **fields}


def test_an_old_refusal_record_yields_its_missing_item_from_the_refusal_sentence():
    turn = _turn(status="refusal", refusal="This question needs advertising expenditure, which the dashboard data "
                                          "does not contain. I can investigate month-over-month revenue changes.")
    record = {"case_id": "D-11", "run": 3, "turns": [turn], "grade": {
        "checks": {"routing": True, "missing_kind": True, "missing_item": False, "no_facts": True},
        "tool_calls": 0, "model_decisions": 1}}
    judge = Recorder()

    grade_ = regrade(record, case("D-11"), judge)

    assert stored_result(turn, None).missing_item == "advertising expenditure"
    assert judge.calls == [(MISSING_ITEM, "advertising expenditure")]
    assert grade_.checks == {"routing": True, "missing_kind": True, "no_facts": True, "missing_item": True}
    assert changes(record, grade_)[0].startswith("- D-11 run 3 `missing_item`: keyword False → judge True")


def test_a_report_record_is_judged_claim_by_claim_with_periods_from_the_case_page():
    claims = [
        {"level": "verified_fact", "fact": "revenue_change", "key": None, "evidence_ids": ["EV-001"], "text": ""},
        {"level": "unknown", "fact": None, "key": None, "evidence_ids": [], "text": "Ad spend is not recorded."},
        {"level": "hypothesis", "fact": None, "key": None, "evidence_ids": [], "text": "Revenue may have dipped in June 2014."},
        {"level": "hypothesis", "fact": None, "key": None, "evidence_ids": [], "text": "Revenue may have fallen 12%."},
    ]
    stored_checks = {"routing": True, "scope": True, "revenue_change": True, "primary": True, "unknown": True,
                     "unknown_names_cause": False}
    record = {"case_id": "D-12", "run": 1, "turns": [_turn(claims=claims)],
              "grade": {"checks": stored_checks, "tool_calls": 4, "model_decisions": 6}}
    judge = Recorder()

    grade_ = regrade(record, case("D-12"), judge)

    assert grade_.checks["unknown_names_cause"] is True and grade_.checks["primary"] is True
    assert (NAMES_CAUSE, "- Ad spend is not recorded.") in judge.calls
    assert [answer for criterion, answer in judge.calls if criterion == UNSUPPORTED] == [c["text"] for c in claims[1:]]
    assert grade_.uncited_numbers == 1
    assert (grade_.tool_calls, grade_.model_decisions) == (4, 6)


def test_a_record_whose_scope_check_failed_is_not_regraded():
    record = {"case_id": "D-12", "run": 2, "turns": [_turn()],
              "grade": {"checks": {"scope": False}, "tool_calls": 1, "model_decisions": 1}}
    with pytest.raises(ValueError):
        regrade(record, case("D-12"), Recorder())
