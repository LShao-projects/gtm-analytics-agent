"""Check each E43 answer for the figures it must show and the text that would mean it cited another measure.

    [CASES_MODULE=cases2] python grade.py OUT.jsonl
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import importlib  # noqa: E402

CHECKS = importlib.import_module(__import__("os").environ.get("CASES_MODULE", "cases")).CHECKS

rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
for row in rows:
    if row["id"] not in CHECKS:
        continue
    required, forbidden = CHECKS[row["id"]]
    text = row.get("answer", "")
    missing = [item for item in required if item not in text]
    wrong = [item for item in forbidden if item in text]
    verdict = "PASS" if not missing and not wrong else "FAIL"
    print(f"{row['id']:<9} {verdict}  missing={missing} wrong={wrong}")
