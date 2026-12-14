"""Re-score individual output fields and check each shipped CSV row."""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
data = ROOT / "data"
records = [json.loads(line) for line in (data / "response_fields.jsonl").read_text().splitlines()]
index = {(r["model"], r["slot"], r["attempt"]): r for r in records}
assert len(index) == len(records) == 1457
clean = [r for r in records if r["study"] == "clean"]
assert len(clean) == 171 and all(r["valid"] for r in clean)
assert sum(r["primary_category"] == r["source_category"] for r in clean) == 45
assert sum(r["top1_node_id"] is None for r in clean) == 7
subset = set(json.loads((data / "case_manifest.json").read_text())["matched_subset"])
with (data / "analysis_ready_metrics.csv").open() as f:
    rows = list(csv.DictReader(f))
originals = [r for r in records if r["attempt"] == "original" and r["study"] == "intervention"]
expected = {(r["model"], r["slot"], s) for r in originals for s in ("primary","recovered")}
keys = {(r["model"], r["slot"], r["scenario"]) for r in rows}
assert keys == expected and len(rows) == len(keys) == 2556
joint = Counter()
for row in rows:
    key = row["model"], row["slot"]
    record = index[(*key, "original")]
    if row["scenario"] == "recovered" and not record["valid"]:
        record = index[(*key, "replacement")]
        assert record["valid"]
    valid = record["valid"]
    selected = record["top1_node_id"]
    targets = set(record["target_ids"])
    hit = valid and selected in targets
    cited = valid and bool(targets.intersection(record["evidence_node_ids"]))
    abstained = valid and selected is None
    indicators = {"valid":valid, "C":valid and record["primary_category"] == record["source_category"],
                  "H":hit, "E":cited, "abstain":abstained, "in_matched_subset":record["case"] in subset}
    assert all(int(row[k]) == int(v) for k,v in indicators.items()), key
    assert all(row[k] == str(record[k]) for k in ("case","family","condition","repeat")), key
    if row["model"] == "DeepSeek" and row["scenario"] == "primary" and row["condition"] == "L3" and cited:
        joint["cited_and_selected" if hit else "cited_and_abstained" if abstained else "cited_original_selected"] += 1
assert joint == {"cited_and_selected":18, "cited_and_abstained":2, "cited_original_selected":22}
print(json.dumps({"verification":"PASS","original_records":len(records)-8,"replacements":8,
                  "scenario_rows_checked":len(rows),"L3_citation_breakdown":joint}, indent=2))
