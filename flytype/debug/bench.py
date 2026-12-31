"""Replay complete sentences in CursorCheck. Use --rows for a single diagnostic set."""
import argparse
import collections
import json
from pathlib import Path
import random
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def cases(path):
    if path:
        return [dict(r, set=path.stem) for r in map(json.loads, path.open())]
    rows = [dict(r, set="test") for r in map(json.loads, (ROOT/"private/benchmark-v1/joint-test.jsonl").open())]
    domain = collections.defaultdict(list)
    for r in map(json.loads, (ROOT/"private/domains-v1/dev.jsonl").open()):
        domain[r["group"]].append(r)
    rng = random.Random(3)
    for group in domain.values():
        rows.extend(dict(r, set="domain") for r in rng.sample(group, min(1500, len(group))))
    return rows


def replay(rows, resources):
    query = "".join(f"{r['left']}\t{r['keys']}\n" for r in rows)
    out = subprocess.run([str(ROOT/"build/CursorCheck"), resources, "--decode"],
                         input=query, stdout=subprocess.PIPE, text=True, check=True)
    stats = collections.defaultdict(collections.Counter)
    for r, choices in zip(rows, map(json.loads, out.stdout.splitlines()), strict=True):
        groups = [r["group"], "全部"]
        if r["set"] == "test":
            groups.append("半码" if len(r["keys"]) % 2 else "全码")
        for group in groups:
            stats[r["set"] + ":" + group].update(
                n=1, first=int(bool(choices) and choices[0] in r["targets"]),
                three=int(any(c in r["targets"] for c in choices[:3])))
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resources", nargs="+")
    parser.add_argument("--rows", type=Path, help="JSONL with group, left, keys and targets")
    args = parser.parse_args()
    rows = cases(args.rows)
    results = [replay(rows, root) for root in args.resources]
    print("分组", "数量", *(f"首选{k}\t前三{k}" for k in range(len(results))), sep="\t")
    for group in sorted(results[0]):
        n = results[0][group]["n"]
        print(group, n, *(f"{s[group][key]/n:.2%}" for s in results for key in ("first", "three")), sep="\t")
