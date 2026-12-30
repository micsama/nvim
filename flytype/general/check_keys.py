"""Small deterministic development probe for the offline raw-key decoder."""
from collections import defaultdict, Counter
from hashlib import sha256
import json

import torch
import argparse

from general.key_actions import OUT
from general.key_model import make_model, RUNS


def probe_groups(limit=200):
    groups = defaultdict(list)
    for line in (OUT.parent / "mixed-v1/dev.jsonl").open():
        row = json.loads(line)
        tail = "half" if row["mask"].count("Z") % 2 else "full"
        groups[row["group"], tail].append(row)
    for group, rows in sorted(groups.items()):
        rows.sort(key=lambda r: sha256((r["raw"] + r["mask"]).encode()).digest())
        yield group, rows[:limit]


def check(run="base"):
    torch.set_num_threads(1)
    model = make_model(run).eval()
    abc = model.abc
    for raw, text, ends in [("cuda", "粗大", [2, 4]), ("cuda", "cuda", [1, 2, 3, 4]),
                            ("wom", "我们", [2, 3]), ("woysGitHub", "我用GitHub",
                                                      [2, 4, 5, 6, 7, 8, 9, 10])]:
        steps = abc.align("最近", raw, text)
        assert [s[0]-3 for s in steps] == [0] + ends[:-1]
        assert ends[-1] == len(raw)
    for group, rows in probe_groups():
        metrics = Counter()
        for row in rows:
            raw = row["raw"].lower()
            paths = model.search("", raw)
            for p in paths:
                assert len(p.ends) == len(p.text) and p.ends[-1] == len(raw)
                assert all(a < b for a, b in zip((0,)+p.ends, p.ends))
                steps = abc.align("", raw, p.text)
                assert [s[0]-1 for s in steps] == [0]+list(p.ends[:-1])
            best = paths[0]
            mask = "".join(("E" if c.isascii() else "Z")*(b-a)
                           for a, b, c in zip((0,)+best.ends, best.ends, best.text))
            gold = {t.lower() for t in row["targets"]}
            metrics["n"] += 1
            metrics["boundary"] += mask == row["mask"]
            metrics["top1"] += best.text in gold
            metrics["top3"] += any(p.text in gold for p in paths[:3])
        print(*group, dict(metrics), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", choices=RUNS, default="base")
    check(parser.parse_args().run)
