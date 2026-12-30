"""Check v1 against the expanded set of training sources. Keep both splits immutable."""
from collections import Counter
import json

from general.benchmark import matches, OUT
from general.check_dialogue import training


def audit():
    rows = {}
    for split in ("dev", "test"):
        rows[split] = [json.loads(line) for line in (OUT / f"{split}.jsonl").open()]
    texts = {r["left"] + t for part in rows.values() for r in part for t in r["targets"]}
    found = {s for s, _ in matches(texts, training())}
    for split, part in rows.items():
        clean = [r for r in part if all(r["left"] + t not in found for t in r["targets"])]
        print(split, len(part), "excluded", len(part)-len(clean), Counter(r["group"] for r in clean))
        with (OUT / f"joint-{split}.jsonl").open("w") as f:
            for r in clean:
                print(json.dumps(r, ensure_ascii=False), file=f)


if __name__ == "__main__":
    audit()
