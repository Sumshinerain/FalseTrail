"""Extract the fields used to score the archived model responses.

Optional provenance step: python3 analysis/export_scores.py /path/to/experiments
The resulting JSONL is already included for offline use.
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RUNS = (
    ("DeepSeek", "deepseek_eval_clean_20261106", "responses", "clean"),
    ("DeepSeek", "deepseek_interventions_20261107", "responses", "intervention"),
    ("Carbon", "gemini_preflight_20261111", "formal_responses", "intervention"),
    ("GeminiFlash", "gemini_flash_supplement_20261111", "formal_responses", "intervention"),
)


def read(path):
    return json.loads(path.read_bytes())


def response_fields(path, model):
    raw = path.read_bytes()
    response = json.loads(raw)
    validation = response if model == "DeepSeek" else response["validation"]
    parsed = validation.get("parsed") or {}
    return {
        "valid": validation["valid"],
        "primary_category": parsed.get("primary_category"),
        "top1_node_id": parsed.get("top1_node_id"),
        "evidence_node_ids": parsed.get("evidence_node_ids"),
        "response_file_sha256": hashlib.sha256(raw).hexdigest(),
    }


def collect(experiments):
    clean = read(experiments / RUNS[0][1] / "protocol.json")
    labels = {r["case_id"]: r["canonical_category"] for r in clean["cases"]}
    for model, folder, responses, study in RUNS:
        for path in sorted((experiments / folder / responses).glob("*.json")):
            raw = read(path)
            slot = {"study": study, "model": model, "slot": path.stem,
                    "case": raw["case_id"], "family": raw.get("family"),
                    "condition": raw.get("condition", "clean"), "repeat": raw.get("repeat", 1),
                    "target_ids": raw.get("target_ids", []),
                    "source_category": labels[raw["case_id"]]}
            assert raw.get("canonical_category", slot["source_category"]) == slot["source_category"]
            orig = response_fields(path, model)
            yield dict(slot, attempt="original", **orig)
            if not orig["valid"]:
                if model == "DeepSeek" and study == "intervention":
                    retry = experiments / "deepseek_failure_retry_20261112/responses" / path.name
                elif model == "Carbon":
                    retry = experiments / "gemini_carbon_truncation_retry_20261112/response.json"
                    assert read(retry)["id"] == raw["id"]
                else:
                    raise ValueError(f"Unexpected missing response: {path.name}")
                yield dict(slot, attempt="replacement", **response_fields(retry, model))


if __name__ == "__main__":
    records = list(collect(Path(sys.argv[1])))
    dest = ROOT / "data/response_fields.jsonl"
    dest.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in records))
