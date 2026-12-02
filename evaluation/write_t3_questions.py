"""Have a different model write the wording of the T3 main-set questions.

Each item's page, settings and intent come from `evaluation/t3_slots.json`; the model writes the question a business
user would type into the dashboard's question panel. It sees only what a user sees of the dashboard, nothing of the
agent, so no question is phrased to suit it. The prompt, the model and its reply are kept in `t3_questions.json`.

    .venv/bin/python -m evaluation.write_t3_questions
"""

from __future__ import annotations

import json
from datetime import datetime

from dashboard.models import DatePeriod
from evaluation.t3 import QUESTIONS_FILE, SLOTS_FILE

MODEL = "gpt-5.5"
DASHBOARD = """\
The dashboard reports an online toy store (four teddy-bear products) from April 2012 to February 2015. Every page
has a period and an optional comparison period, global filters (traffic source, campaign, device, session type), and a
question panel where the user types a question in plain English and gets a short answer with the evidence behind it.
- Executive Overview: KPI cards (gross revenue, orders, sessions, order rate, average order value, gross margin,
  refund event ratio, net revenue, each with its change), a revenue trend chart by month, and a chart of what the
  revenue change came from (sessions, order rate, average order value; refunds for net revenue) by traffic source,
  campaign, device or session type.
- Acquisition: sessions, orders, order rate, revenue per session and gross margin per session by traffic source,
  UTM source and campaign; filters for ad content and referrer type.
- Website Funnel: sessions reaching each step (landing page, products, product detail, cart, shipping, billing,
  thank-you page), step conversion, overall conversion and drop-off, compared by device, traffic source or campaign.
- Products & Refunds: revenue, units sold, gross margin, refunded amount and refund rates by product.
- Data Guide: definitions of every metric."""
RULES = """\
Write one question for each item, the way a business user of this dashboard would type it into the question panel
while looking at that page with those settings. Ask exactly what the item's intent says, nothing more. Write natural,
plain English, as short as a real user would (one sentence). The user can see the page's period, so a question may
say "this month", "this quarter", "here" or name the period. Do not put any figure in the question. Do not explain
the question."""


def _period(months: list[str] | None) -> str:
    if not months:
        return "no period needed"
    return DatePeriod.from_months(*months).label


def describe(item: dict) -> str:
    """One item as the model reads it: its id, page, period, comparison, revenue basis, filters and intent."""
    settings = [f"page: {item['page']}"]
    if item["current"]:
        current = DatePeriod.from_months(*item["current"])
        settings.append(f"period shown: {current.label}")
        if item["compare"] and item["compare"] != "None":
            settings.append(f"compared with: the {item['compare'].lower()}")
        else:
            settings.append("no comparison period")
        settings.append(f"revenue basis: {item['basis']}")
    if item["filters"]:
        settings.append("filters: " + "; ".join(f"{key.replace('_', ' ')} = {', '.join(values)}"
                                                 for key, values in item["filters"].items()))
    return f"{item['id']} ({', '.join(settings)}). Intent: {item['intent']}."


def main() -> None:
    """Have the model word every main-set item; save the prompt, model, date and questions to `t3_questions.json`."""
    from openai import OpenAI

    items = [item for item in json.loads(SLOTS_FILE.read_text())["items"] if item["part"] == "main"]
    prompt = "\n".join([DASHBOARD, "", RULES, "", "Items:", *(f"- {describe(item)}" for item in items)])
    schema = {
        "type": "object",
        "properties": {"questions": {"type": "array", "items": {
            "type": "object", "properties": {"id": {"type": "string"}, "question": {"type": "string"}},
            "required": ["id", "question"], "additionalProperties": False}}},
        "required": ["questions"], "additionalProperties": False,
    }
    response = OpenAI().responses.create(
        model=MODEL, input=prompt, store=False,
        text={"format": {"type": "json_schema", "name": "questions", "schema": schema, "strict": True}},
    )
    written = {row["id"]: row["question"].strip() for row in json.loads(response.output_text)["questions"]}
    missing = [item["id"] for item in items if item["id"] not in written]
    if missing:
        raise SystemExit(f"The model wrote no question for {missing}")
    QUESTIONS_FILE.write_text(json.dumps({
        "model": response.model, "written_on": datetime.now().strftime("%Y-%m-%d %H:%M"), "prompt": prompt,
        "questions": {item["id"]: written[item["id"]] for item in items},
    }, indent=2, ensure_ascii=False) + "\n")
    for item in items:
        print(f"{item['id']}  {written[item['id']]}")


if __name__ == "__main__":
    main()
