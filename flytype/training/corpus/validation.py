"""Freeze local typing observations, then replay reviewed choices on the same queries."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re

from training.corpus.typing_test import LOG, OUT, predict, read, samples

SCORED = ("common", "technical", "single")


def snapshot(rows, since, until):
    for row in rows:
        if not row["time"]:
            continue
        time = datetime.fromisoformat(row["time"])
        if time > until:
            continue
        active = row["signal"] in ("explicit", "segmented") and row["keys"] == row["query"]
        if time < since and not active:
            continue
        item = {k: row[k] for k in ("id", "time", "signal", "keys", "left")}
        item["period"] = "daily" if time >= since else "earlier"
        if active:
            item["target"] = row["committed"]
            item["kind"] = "pending"
        yield item


def freeze(path, until):
    since = datetime.fromisoformat((OUT / "since.txt").read_text().strip())
    if until.tzinfo is None or until < since:
        raise ValueError("Use an end time with timezone after since.txt")
    if not LOG.is_file():
        raise FileNotFoundError(LOG)
    # A correction within two seconds of the last commit still invalidates the choice.
    batch = list(snapshot(samples(list(read(LOG))), since, until))
    with path.open("x") as f:
        for item in batch:
            print(json.dumps(item, ensure_ascii=False), file=f)


def groups(rows):
    accepted = defaultdict(set)
    for row in rows:
        if row.get("kind") not in SCORED:
            continue
        if row["signal"] not in ("explicit", "segmented") or not row.get("target"):
            raise ValueError("Only reviewed active choices can be scored")
        accepted[row["period"], row["kind"], row["left"], row["keys"]].add(row["target"])
    return accepted


def compare(rows, resources, baseline=None, misses=False):
    accepted = groups(rows)
    daily = [r for r in rows if r["period"] == "daily"]
    print("daily signals", dict(Counter(r["signal"] for r in daily)))
    print("choice labels", dict(Counter(r["kind"] for r in rows if "kind" in r)))
    if not resources:
        return
    defaults = [r for r in daily if r["signal"] == "default"]
    queries = [dict(left=left, keys=k) for _, _, left, k in accepted] + defaults
    new = predict(resources, queries)
    old = predict(baseline, queries) if baseline else [None] * len(queries)
    if len(new) != len(queries) or len(old) != len(queries):
        raise ValueError("Incomplete native replay")
    totals = defaultdict(Counter)
    for i, ((period, kind, left, keys), targets) in enumerate(accepted.items()):
        count = totals[period, kind]
        count["queries"] += 1
        for n in (1, 3):
            hit = not targets.isdisjoint(new[i][:n])
            count[f"top{n}"] += hit
            if baseline:
                before = not targets.isdisjoint(old[i][:n])
                count[f"old{n}"] += before
                count[f"gain{n}"] += hit and not before
                count[f"loss{n}"] += before and not hit
        if misses and targets.isdisjoint(new[i][:3]):
            print("miss", period, kind, left, keys, sorted(targets), new[i])
    for group, counts in sorted(totals.items()):
        print(*group, dict(counts))
    if baseline:
        changed = sum(old[i][:1] != new[i][:1] for i in range(len(accepted), len(new)))
        print("default top1 changed", changed, "/", len(defaults))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name", help="Name of a local snapshot in private/typing-test/")
    parser.add_argument("--freeze", type=datetime.fromisoformat, metavar="END")
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--misses", action="store_true", help="Print local text for reviewed misses")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w-]+", args.name):
        parser.error("Invalid snapshot name")
    if (args.baseline or args.misses) and not args.resources:
        parser.error("--baseline and --misses require --resources")
    os.umask(0o077)
    path = OUT / ("validation-" + args.name + ".jsonl")
    if args.freeze:
        freeze(path, args.freeze)
    if not path.is_file():
        parser.error("Unknown snapshot. Use --freeze once.")
    compare(list(read(path)), args.resources, args.baseline, args.misses)
