"""Replay a fixed split through complete candidates, independently of the UI."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from general.benchmark import OUT
from general.scale_eval import decode
from general.typing_test import BUILD


def measure(rows, predictions, baseline=None):
    totals = defaultdict(Counter)
    if baseline is None:
        baseline = [None] * len(rows)
    for row, candidates, previous in zip(rows, predictions, baseline, strict=True):
        group, keys, targets = row["group"], row["keys"], row["targets"]
        n = (len(keys)+1)//2
        mode = "half" if len(keys) % 2 else "full"
        # An invalid syllable may fall back to a first-character list.
        choices = [s for s in candidates[:3] if len(s) == n]
        top = choices[0] if choices else ""
        errors = min(sum(c != t for c, t in zip(top, target, strict=True)) for target in targets) if top else n
        counts = totals[f"{group}/{mode}"]
        counts["n"] += 1
        counts["top1"] += top in targets
        counts["top3"] += not set(targets).isdisjoint(choices)
        counts["errors"] += errors
        counts["chars"] += n
        counts["missing"] += not choices
        if previous is not None:
            before = bool(previous and previous[0] in targets)
            counts["gained"] += not before and top in targets
            counts["lost"] += before and top not in targets
    return totals


def replay(split, resources, checker, baseline=None):
    path = OUT / f"{split}.jsonl"
    rows = [json.loads(line) for line in path.open()]
    queries = [(r["left"], r["keys"]) for r in rows]
    previous = decode(baseline, queries, checker) if baseline else None
    return measure(rows, decode(resources, queries, checker), previous)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("resources", type=Path)
    parser.add_argument("--split", choices=("dev", "test", "local"), default="dev")
    parser.add_argument("--checker", type=Path, default=BUILD / "CursorCheck")
    parser.add_argument("--baseline", type=Path, help="Also count top-1 gains and losses")
    args = parser.parse_args()
    print(json.dumps(replay(args.split, args.resources, args.checker, args.baseline), indent=2))
