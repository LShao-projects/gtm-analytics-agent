"""Write the judge's labeled rows as one Chinese review table, each answer shown complete as the dashboard shows it.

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
    ANSWERS: "回答了问题",
    STATES_SCOPE: "先说清能答和不能答",
    CONSISTENT: "与证据一致",
    UNSUPPORTED: "没依据的原因",
    MISSING_ITEM: "缺失项",
    NAMES_CAUSE: "unknown 点名原因",
    NOT_DECOMPOSABLE: "说明无法拆分",
}

INTRO = """# AI judge 人工标签表（{status}）

一行一个回答。“建议”和“理由”由当时的 judge（`{model}`）给出，标签经用户批准；现在用的 judge 是 `o3`，用同一批标签检验过，45 条里 43 条一致（`docs/experiments.md` E28）。judge 只判断模型写的文字；数字、scope、主要因素、segment、分支和路由仍由代码检查。判断标准原文在 `evaluation/judge.md`。

**你要做的：** 看“建议”和“理由”对不对。不对的行，告诉我行号和你认为的正确标签。

判断项（前两项计入是否通过；“与证据一致”和“没依据的原因”单独报告，不计入）：

- **回答了问题（看整段）：** 三条都满足才算 PASS：① 第一句在回答被问的事（问为什么，就说哪部分变得最多、多少；问某个指标，就给这个指标两期的值；只能答一部分的，就说能答什么、不能答什么）；② 后面每一句都在帮着回答这个问题，不扯到没问的指标或时期，也不加没人问的“数据看不到什么”（问到数据没有的东西、或数据挡住了答案时除外）；③ 问到的部分没有漏答。
- **先说清能答和不能答：** 问题问到数据没记录的原因时，第一句有没有说能讲什么、无法确认被问的原因；有任何一句把这个原因说成已确认或已排除，算 FAIL。
- **与证据一致：** 回答里每一句是否和证据相符：变化方向、哪部分变得最多、每个数字的含义。约数（例如 $8.9K 对 $8,884.02）算一致。比总变化还大的贡献被说成“总变化的一部分”，算 FAIL。
- **没依据的原因：** 有没有把数据里没记录的原因（例如广告费）当成事实。说数据里有的指标、segment、funnel 步骤、产品带来了变化，哪怕用 “because”，也算 PASS。
- **缺失项、unknown 点名原因、说明无法拆分：** 和上一版标签表相同（拒答写的缺失项对不对；只能答一部分时 unknown 有没有点名被问的原因；上月没有 session 时有没有说没法拆分）。

来源：`v2 第 5 轮` 是你看过的最新一轮；`v2 第 3 轮` 里有两条真实出错的回答；`v1 E14` 是改版前的回答；`假答案` 是在一条真实回答上改了一处，用来检验 judge 能不能抓错。行号 J-D 用来调整判断标准，J-H 在判断标准定稿后只判一次。

共 {total} 行：调整用 {development} 行，只判一次的 {held_out} 行；建议 PASS {passes} 行，FAIL {fails} 行。

| 行 | 判断项 | 问题 | 完整回答 | 建议 | 理由 |
|---|---|---|---|---|---|"""


def origin(row: dict) -> str:
    source = row["source"]
    if source["system"] == "constructed":
        return f"假答案：在 {source['base']}里，{source['change']}"
    runs = "、".join(str(run) for run in source["runs"])
    return f"{source['system']} {source['experiment']} 第 {runs} 次"


def answer_cell(row: dict) -> str:
    reply = row["reply"]
    lines = [f"（{origin(row)}）"]
    text = reply["text"]
    if row["criterion"] == MISSING_ITEM:
        text = text.replace(row["answer"], f"**{row['answer']}**", 1)
    lines.append(_escape(text))
    if row["criterion"] == NAMES_CAUSE:
        lines.append(f"（judge 读的是记录里的 unknown 句：**{_escape(row['answer'].removeprefix('- '))}**）")
    if row["criterion"] == NOT_DECOMPOSABLE:
        lines.append("（judge 读的是回答加上 Details 里的全部记录）")
    if row.get("evidence"):
        lines.append("（judge 对照的证据：" + "；".join(_escape(line) for line in row["evidence"]) + "）")
    return "<br>".join(lines)


def review_document(rows: list[dict], status: str = "DRAFT，待用户审核") -> str:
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
    print(review_document(validation_rows()), end="")
