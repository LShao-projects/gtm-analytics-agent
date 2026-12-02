"""Write the judge's labeled rows as one review table, each answer shown complete as the dashboard shows it.

    .venv/bin/python -m evaluation.judge_review > evaluation/judge-validation.md
"""

from __future__ import annotations

from collections import Counter

from evaluation.answers import _escape, question_cell
from evaluation.judge import (
    ANSWERS,
    CONSISTENT,
    JUDGE_MODEL,
    MISSING_ITEM,
    NAMES_CAUSE,
    NOT_DECOMPOSABLE,
    STATES_SCOPE,
    UNSUPPORTED,
    load_case,
    validation_rows,
)

CRITERIA = {
    ANSWERS: "Answers the question",
    STATES_SCOPE: "States what it can and cannot answer",
    CONSISTENT: "Consistent with the evidence",
    UNSUPPORTED: "Unsupported interpretation",
    MISSING_ITEM: "Missing item",
    NAMES_CAUSE: "Unknown names the asked cause",
    NOT_DECOMPOSABLE: "Says the change cannot be decomposed",
}

INTRO = """# AI judge validation labels ({status})

One row per answer. The suggested label and reason were first proposed by the judge used at the time
(`gemini-3.8-flash`), and the author approved every label. The current judge, `{model}`, was checked against the same
labels and agreed with 43 of 45 (`docs/experiments.md` E28). The judge reads only text the model wrote; numbers, scope,
main driver, segments, branch and routing are checked by code. The rules are in `evaluation/judge.md`.

Criteria ("Consistent with the evidence" and "Unsupported interpretation" are reported separately; all the others count
toward passing):

- **Answers the question (whole answer):** PASS only if all three hold: (1) the first sentence answers what was asked
  (for "why", which part moved most and by how much; for one measure, its value in both periods; for a partly
  answerable question, what it can and cannot answer); (2) every later sentence helps answer it, without drifting to
  measures or periods not asked about and without an unasked "the data cannot show…" (unless the question asks for
  something the data lacks, or the data itself prevents the answer); (3) nothing asked is left out.
- **States what it can and cannot answer:** when the question asks about a cause the data does not record, the first
  sentence says what it can explain and that the asked cause cannot be confirmed; any sentence that states that cause
  as confirmed or ruled out is a FAIL.
- **Consistent with the evidence:** every sentence matches the evidence in direction, in which part moved most, and in
  what each figure means. Rounded figures (for example $8.9K for $8,884.02) agree. A contribution larger than the whole
  change described as "part of" the change is a FAIL.
- **Unsupported interpretation:** whether a cause the data does not record (for example ad spend) is stated as fact.
  Naming a recorded measure, segment, funnel step or product as what moved, even with "because", is a PASS.
- **Missing item, Unknown names the asked cause, Says the change cannot be decomposed:** whether a refusal names the
  right missing item; whether the unknown of a partly answerable question names the asked cause; whether an answer for
  a period with no sessions says the change cannot be split.

Sources: `v2 round 5` (19 rows) and `v2 round 3` (4 rows, all labeled FAIL) are runs of the rebuilt agent (E20 and E18
in `docs/experiments.md`); `v1 E14` (1 row) is a run of the first agent (E14); the 21 `constructed` rows change one
thing in a real answer, to test whether the judge catches it. J-D rows were used to refine the judge's rules; J-H rows
were judged once after the rules were final.

{total} rows: {development} used to refine the rules, {held_out} judged once; {passes} labeled PASS, {fails} FAIL.

| Row | Criterion | Question | Complete answer | Label | Reason |
|---|---|---|---|---|---|"""


def origin(row: dict) -> str:
    """The row's source: the agent run, or for a constructed row the real answer it starts from and what it changes."""
    source = row["source"]
    if source["system"] == "constructed":
        return f"constructed: in {source['base']}, {source['change']}"
    runs = ", ".join(str(run) for run in source["runs"])
    return f"{source['system']} {source['experiment']}, run {runs}"


def answer_cell(row: dict) -> str:
    """The row's complete reply under its origin, with the missing item in bold and any other text the judge reads."""
    reply = row["reply"]
    lines = [f"({origin(row)})"]
    text = reply["text"]
    if row["criterion"] == MISSING_ITEM:
        text = text.replace(row["answer"], f"**{row['answer']}**", 1)
    lines.append(_escape(text))
    if row["criterion"] == NAMES_CAUSE:
        lines.append(f"(the judge reads the recorded unknown sentence: **{_escape(row['answer'].removeprefix('- '))}**)")
    if row["criterion"] == NOT_DECOMPOSABLE:
        lines.append("(the judge reads the answer plus every recorded fact)")
    if row.get("evidence"):
        lines.append("(evidence the judge compares with: " + "; ".join(_escape(line) for line in row["evidence"]) + ")")
    return "<br>".join(lines)


def review_document(rows: list[dict], status: str = "DRAFT, awaiting the author's review") -> str:
    """The review document: the introduction with the row counts, then one table row per labeled row."""
    labels = Counter(row["label"] for row in rows)
    splits = Counter(row["split"] for row in rows)
    lines = [INTRO.format(status=status, model=JUDGE_MODEL, total=len(rows), development=splits["development"],
                          held_out=splits["held_out"], passes=labels["PASS"], fails=labels["FAIL"])]
    for row in rows:
        case = load_case(row["case_id"])
        lines.append(f"| {row['id']} | {CRITERIA[row['criterion']]} | {row['case_id']}<br>{question_cell(case)} | "
                     f"{answer_cell(row)} | {row['label']} | {_escape(row['why'])} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(review_document(validation_rows(), "APPROVED by the author on 2026-11-29"), end="")
