"""No IME dependency. Targets are aligned with the actual observed keys."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def read_rows(path):
    rows = [
        json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()
    ]
    groups = {s: [r for r in rows if r["split"] == s] for s in ("train", "dev", "test")}
    if not groups["dev"]:
        docs = sorted({r["doc"] for r in groups["train"]})
        if len(docs) < 2:
            raise ValueError("Provide dev or at least two training documents")
        groups["dev"] = [r for r in groups["train"] if r["doc"] == docs[-1]]
        groups["train"] = [r for r in groups["train"] if r["doc"] != docs[-1]]
    seen, files = set(), set()
    for split, chunk in groups.items():
        if not chunk:
            raise ValueError(f"Empty split {split}")
        names = {r["doc"] for r in chunk}
        keys = {r["keys"].lower() for r in chunk}
        if seen & keys or files & names:
            raise ValueError("Document or keystream leakage across splits")
        seen |= keys
        files |= names
    return groups
