"""Read the public projections of the archived source trees, requests and responses."""
import json
from pathlib import Path


class Archive:
    def __init__(self, root):
        self.data = Path(root) / "data"
        self.traces = self.read("trace_structure.json")
        self.requests = self.read("request_index.json")
        records = (self.data / "response_fields.jsonl").read_text().splitlines()
        self.originals = {}
        for line in records:
            record = json.loads(line)
            if record["attempt"] == "original":
                key = record["model"], record["slot"]
                assert key not in self.originals
                self.originals[key] = record
        assert len(self.originals) == 1449 and len(self.requests) == 579

    def read(self, name):
        return json.loads((self.data / name).read_bytes())

    def request(self, answer):
        slot = answer["slot"]
        if answer["model"] == "DeepSeek":
            slot = slot.rsplit("__r", 1)[0]
        item = self.requests[answer["model"] + "/" + slot]
        assert item["case_id"] == answer["case"]
        assert item["canonical_category"] == answer["source_category"]
        assert set(item["target_ids"]) == set(answer["target_ids"])
        return item

    def node(self, case, item, node_id):
        trace = self.traces[case]
        if str(node_id) in item["added"]:
            return item["added"][str(node_id)]
        return trace["parents"][node_id], trace["types"][node_id]
