"""On real development prefixes, can changing only the context fix both readings?"""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
import random
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def inventory():
    """Count opportunities, excluding arbitrary left contexts added by word_data."""
    import numpy as np

    root = ROOT/"private/key-actions"
    groups = defaultdict(dict)
    for path in (root/"direct-data", root/"runs/clean-switch/switch-data"):
        with np.load(path/"rows.npz") as parts:
            for rows in parts.values():
                # Two to four Han, at least two preceding characters. One slot
                # sequence uniquely identifies an output for a fixed key string.
                keep = ((rows[:, 1, 0] >= 3) & (rows[:, 4, 1] > 0)
                        & (rows[:, 4, 4] < 0) & (rows[:, 4] != 0).all(1))
                for ids, pos, _, _, labels in rows[keep]:
                    start = pos[0]
                    keys = tuple(ids[start:][ids[start:] > 0])
                    context = ids[max(0, start-9):start-1].tobytes()
                    target = labels[labels > 0].tobytes()
                    seen = groups[keys]
                    if seen.setdefault(context, target) != target:
                        seen[context] = None
    for half in (0, 1):
        total = possible = repeated = 0
        for keys, seen in groups.items():
            if len(keys) % 2 != half:
                continue
            counts = Counter(v for v in seen.values() if v)
            if len(counts) >= 2:
                total += 1
                size = sum(counts.values())
                possible += min(size//2, size-max(counts.values()))
                repeated += sum(n >= 2 for n in counts.values()) >= 2
        print("末字半码" if half else "全码", "同码组", total, "最多不重复配对", possible,
              "至少两个目标各有两个前文", repeated)


def pairs(path):
    # Limit each key string to one pair. Select it before looking at predictions.
    groups = defaultdict(list)
    for r in map(json.loads, path.open()):
        if r["group"] == "word" and r["left"]:
            groups[r["keys"]].append((r["left"], frozenset(r["targets"])))
    rng = random.Random(206)
    for keys, rows in sorted(groups.items()):
        eligible = [(a, b) for a, b in combinations(rows, 2)
                    if a[0] != b[0] and a[1].isdisjoint(b[1])]
        if eligible:
            yield keys, rng.choice(eligible)


def replay(resources, samples, lengths):
    queries = dict.fromkeys((left[-n:] if n else "", keys) for keys, pair in samples
                            for left, _ in pair for n in lengths)
    typed = "".join(left+"\t"+keys+"\n" for left, keys in queries)
    proc = subprocess.run([ROOT/"build/CursorCheck", resources, "--decode"], input=typed,
                          capture_output=True, text=True, check=True)
    return dict(zip(queries, map(json.loads, proc.stdout.splitlines()), strict=True))


def summarize(samples, result, n):
    hits = both = covered = gain = lost = both_covered = same_first = 0
    for keys, pair in samples:
        correct, in_three, first_choices = [], [], []
        for left, targets in pair:
            choices = result[left[-n:] if n else "", keys]
            first = bool(targets.intersection(choices[:1]))
            blank = bool(targets.intersection(result["", keys][:1]))
            correct.append(first)
            in_three.append(bool(targets.intersection(choices[:3])))
            first_choices.append(choices[:1])
            hits += first
            covered += in_three[-1]
            gain += first and not blank
            lost += blank and not first
        both += all(correct)
        both_covered += all(in_three)
        same_first += bool(first_choices[0]) and first_choices[0] == first_choices[1]
    print(n, len(samples), hits, covered, both, gain, lost, both_covered, same_first, sep="\t")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("resources", nargs="*")
    cli.add_argument("--rows", type=Path, default=ROOT/"private/benchmark-v1/joint-dev.jsonl",
                     help="JSONL with word cases, including the context adaptation holdout")
    cli.add_argument("--inventory", action="store_true", help="count contrasts in training windows")
    args = cli.parse_args()
    if args.inventory:
        inventory()
    if not args.resources:
        if args.inventory:
            raise SystemExit
        cli.error("pass a model resource directory or --inventory")
    samples = list(pairs(args.rows))
    lengths = (0, 2, 8)
    for resources in args.resources:
        result = replay(resources, samples, lengths)
        for half in (0, 1):
            print(resources, "末字半码" if half else "全码")
            print("前文长度\t对数\t首选条数\t前三条数\t两边都对\t救回\t改错\t两边都进前三\t首选相同")
            group = [s for s in samples if len(s[0]) % 2 == half]
            for n in lengths:
                summarize(group, result, n)
