"""Joining the final test's (T3) run folders, and the answers.md cell of a question asked without a period."""

import json

from evaluation.answers import question_cell
from evaluation.t3_results import collect


def _write(folder, case_id, stop_reasons):
    folder.mkdir()
    lines = [json.dumps({"case_id": case_id, "run": index + 1, "turns": [{"stop_reason": stop}],
                         "grade": {"passed": stop != "provider_error", "checks": {}}})
             for index, stop in enumerate(stop_reasons)]
    (folder / "runs.jsonl").write_text("\n".join(lines) + "\n")


def test_each_case_comes_from_the_first_folder_where_every_run_finished(tmp_path):
    _write(tmp_path / "first", "T3-03", ["provider_error"] * 3)
    _write(tmp_path / "second", "T3-03", ["supported_conclusion"] * 3)
    chosen = collect([tmp_path / "first", tmp_path / "second"])
    assert chosen["T3-03"][0] == "second" and len(chosen["T3-03"][1]) == 3


def test_a_question_asked_without_a_period_names_only_its_page():
    case = {"question": "How is average order value calculated?", "contract": {"type": "definition"},
            "page": {"name": "Executive Overview", "unapplied": []}}
    assert question_cell(case) == "How is average order value calculated?<br>(page settings: Executive Overview)"
