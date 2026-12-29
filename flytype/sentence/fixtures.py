"""Frozen external everyday prompts plus a deterministic sample of MDN test only."""

import hashlib

from prepare import convert
from dataset import ROOT, read_rows


def cases():
    groups = read_rows(ROOT / "data/examples.jsonl")
    used = {r["keys"] for r in groups["train"] + groups["dev"]}
    daily = [
        convert(s) for s in (ROOT / "data/daily.txt").read_text().splitlines() if s
    ]
    assert len(daily) == len({r["keys"] for r in daily}) == 32
    assert not used.intersection(r["keys"] for r in daily)
    test = [
        r
        for r in groups["test"]
        if "E" not in r["mask"]
        and 5 <= len(r["target"]) <= 14
        and " " not in r["target"]
    ]
    test.sort(key=lambda r: hashlib.sha256(r["keys"].encode()).hexdigest())
    for name, group in [("daily", daily), ("mdn", test[:96])]:
        for r in group:
            yield name, r["keys"], r["target"]


if __name__ == "__main__":
    for row in cases():
        print(*row, sep="\t")
