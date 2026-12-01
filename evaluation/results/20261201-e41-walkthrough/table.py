"""Print a per-case table across rounds: E40 verdict, each round's verdict, and the latest reason when not PASS."""
import json, sys
E40 = {"O-01": "PASS", "O-02": "FAIL", "O-03": "FAIL", "O-04": "PASS", "O-05": "PASS", "O-06": "PASS", "O-07": "PASS",
       "O-08": "PASS", "O-09": "PASS", "O-10": "PASS", "O-11": "FAIL", "O-12": "PASS", "O-13": "PASS",
       "A-01": "PASS", "A-02": "FAIL", "A-03": "PASS", "A-04": "PASS", "A-05": "PASS", "A-06": "PASS", "A-07": "PASS",
       "A-08": "PASS", "A-09": "FAIL", "A-10": "PASS", "A-11": "PASS", "A-12": "PASS", "A-13": "FAIL",
       "F-01": "FAIL", "F-02": "FAIL", "F-03": "PASS", "F-04": "PASS", "F-05": "FAIL", "F-06": "PASS", "F-07": "PASS",
       "F-08": "PARTIAL", "F-09": "PASS", "F-10": "PASS", "F-11": "PARTIAL", "F-12": "PARTIAL",
       "P-01": "PASS", "P-02": "PASS", "P-03": "PARTIAL", "P-04": "PASS", "P-05": "PASS", "P-06": "PASS", "P-07": "PASS",
       "P-08": "PASS", "P-09": "PASS", "P-10": "PASS", "P-11": "FAIL", "P-12": "FAIL"}
rounds = [{v["id"]: v for v in json.load(open(path))} for path in sys.argv[1:]]
from collections import Counter
print("E40", Counter(E40.values()))
for index, verdicts in enumerate(rounds, 1):
    print(f"round {index}", Counter(v["verdict"] for v in verdicts.values()))
for case_id in E40:
    marks = [verdicts.get(case_id, {}).get("verdict", "-") for verdicts in rounds]
    last = rounds[-1].get(case_id, {})
    note = "" if last.get("verdict") == "PASS" else f" | {last.get('failure_class')}: {last.get('reason', '')[:150]}"
    print(f"{case_id} E40={E40[case_id]:7} " + " ".join(f"r{i + 1}={m:7}" for i, m in enumerate(marks)) + note)
