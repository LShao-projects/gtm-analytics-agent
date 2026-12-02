"""Run the round-1 E43 cases (or, with CASES_MODULE=cases2, cases3 or cases4, those of rounds 2 to 4) through the
dashboard panel's agent entry (build_context + investigate) and save each run. From the repository root:

    PYTHONPATH=. .venv/bin/python evaluation/results/20261201-e43-calculate/run.py OUT.jsonl [ID,ID,...]
"""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import importlib  # noqa: E402
CASES = importlib.import_module(__import__("os").environ.get("CASES_MODULE", "cases")).CASES

from dashboard.agent_panel import build_context, live_client  # noqa: E402
from dashboard.data import DEFAULT_DATABASE, validate_database  # noqa: E402
from dashboard.models import DatePeriod, FilterSpec  # noqa: E402
from investigation.context import data_coverage  # noqa: E402
from investigation.evidence import EvidenceRegistry  # noqa: E402
from investigation.orchestrator import Budgets, describe_evidence, investigate  # noqa: E402
from investigation.tools import InvestigationTools  # noqa: E402

out = Path(sys.argv[1])
wanted = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
coverage = data_coverage(validate_database(DEFAULT_DATABASE))
clients = []


def run(case):
    """Runs one case with a live client and returns its output row, or a crash row if the run raised."""
    case_id, page, period, compare, filters, basis, unapplied, question, expect = case
    client = live_client()
    clients.append(client)
    context = replace(
        build_context(page, DatePeriod.from_months(*period), compare, FilterSpec(**filters), basis, tuple(unapplied)),
        coverage=coverage,
    )
    tools = InvestigationTools(DEFAULT_DATABASE, EvidenceRegistry())
    started = time.time()
    try:
        result = investigate(question, tools, client, context=context, budgets=Budgets())
    except Exception as error:  # a crash is a result too
        return {"id": case_id, "question": question, "expect": expect, "status": "crash", "error": repr(error)}
    reading = result.reading
    text = (result.answer or result.refusal or (result.clarification.question if result.clarification else "")
            or "\n".join(d.text for d in (result.definitions or ())) or " ".join(result.sentences or ()))
    return {
        "id": case_id, "page": page, "period": period, "compare": compare, "filters": {k: list(v) for k, v in filters.items()},
        "basis": basis, "unapplied": list(unapplied), "question": question, "expect": expect,
        "status": result.status, "stop": result.stop_reason, "seconds": round(time.time() - started, 1),
        "reading": None if reading is None else {
            "class": reading.question_class, "focus": reading.focus, "asks_change": reading.asks_change,
            "asks": [[a.item, a.term, a.dimension, a.measure] for a in reading.asks], "yes_no": reading.yes_no},
        "trace": [f"{s.kind}: {s.detail}"[:300] for s in result.trace
                  if s.kind in ("tool_call", "tool_error", "validation_rejected", "answer_kept", "answer_by_code",
                                "finish", "stop", "boundary", "clarification", "lookup", "refusal", "scope", "not_available")],
        "answer": text,
        "template": result.report.answer if result.report is not None else "",
        "evidence": [describe_evidence(record) for record in tools.registry.records],
    }


cases = [case for case in CASES if wanted is None or case[0] in wanted]
with ThreadPoolExecutor(max_workers=4) as pool:
    rows = list(pool.map(run, cases))
with out.open("w") as handle:
    for row in rows:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
calls = sum(c.calls for c in clients)
inp = sum(c.input_tokens for c in clients); cached = sum(c.cached_input_tokens for c in clients)
outp = sum(c.output_tokens for c in clients)
high = inp * 0.75e-6 + outp * 4.5e-6
low = (inp - cached) * 0.75e-6 + cached * 0.075e-6 + outp * 4.5e-6
print(json.dumps({"runs": len(rows), "calls": calls, "input": inp, "cached": cached, "output": outp,
                  "cost_no_cache_discount": round(high, 4), "cost_with_cache_discount": round(low, 4)}))
