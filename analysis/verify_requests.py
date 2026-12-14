"""Rebuild and hash the archived analyzer request bodies using local trace data."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_bytes())


def import_generator():
    path = ROOT / "experiments/deepseek_interventions_20261107/run.py"
    spec = importlib.util.spec_from_file_location("trace_interventions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--upstream", type=Path, help="local checkout of the pinned TxRCA-Bench commit")
    source.add_argument("--l0", type=Path, help="local data folder with cases/<chain>/<case>/variants/<case>__L0.json")
    args = parser.parse_args()
    templates = read(ROOT / "data/prompt_templates.json")
    requests = read(ROOT / "data/request_index.json")
    generator = import_generator()
    count = 0
    verified = 0
    for case in read(ROOT / "data/source_index.json"):
        cid, chain = case["case_id"], case["chain"]
        if args.upstream:
            path = args.upstream / "transactions" / chain / case["tx_hash"] / "trace/call_trace.json"
            tree = read(path)["result"]
        else:
            path = args.l0 / "cases" / chain / cid / "variants" / (cid + "__L0.json")
            tree = read(path)
        digest = hashlib.sha256(json.dumps(tree,ensure_ascii=False).encode()).hexdigest()
        if digest != case["trace_sha256"]:
            raise ValueError(f"Upstream trace content or serialization differs for {cid}")
        verified += 1
        if case["selection"] != "formal":
            continue
        original = generator.base.flatten(tree)
        sites = generator.select_sites(original)
        for label, item in requests.items():
            if item["case_id"] != cid:
                continue
            rows = original
            if "family" in item:
                rows, targets, _ = generator.inject(original, cid, item["family"], item["condition"], sites)
                assert targets == item["target_ids"]
            text = "\n".join(json.dumps(row, separators=(",", ":"), ensure_ascii=False) for row in rows)
            payload = copy.deepcopy(templates[item["template"]])
            if "messages" in payload:
                msg, field = payload["messages"][1], "content"
            else:
                msg, field = payload["contents"][0]["parts"][0], "text"
            msg[field] = msg[field].replace("<CHAIN>", chain).replace("<CALL_TREE_JSONL>", text)
            blob = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode()
            if hashlib.sha256(blob).hexdigest() != item["request_sha256"]:
                raise ValueError(f"Archived request hash mismatch for {label}")
            count += 1
    assert (verified,count) == (71,579)
    print(f"PASS: {verified} source traces and {count} archived formal request hashes")


if __name__ == "__main__":
    main()
