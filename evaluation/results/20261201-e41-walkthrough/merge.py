"""Merge rerun cases into a round file (by id) and print a compact overview."""
import json, sys
base, *patches = sys.argv[1:]
rows = {json.loads(l)["id"]: json.loads(l) for l in open(base)}
for patch in patches:
    for line in open(patch):
        row = json.loads(line); rows[row["id"]] = row
order = [l and json.loads(l)["id"] for l in open(base)]
with open(base, "w") as handle:
    for case_id in order:
        handle.write(json.dumps(rows[case_id], ensure_ascii=False) + "\n")
for case_id in order:
    row = rows[case_id]
    flags = [kind for kind in ("answer_kept", "answer_by_code") if any(t.startswith(kind) for t in row.get("trace", []))]
    rejected = [t.split(" | ")[0][len("validation_rejected: "):] for t in row.get("trace", []) if t.startswith("validation_rejected")]
    print(f"{case_id} {row['status']}/{row.get('stop')} {','.join(flags)} rej={rejected} :: {row.get('answer','')[:160]}")
