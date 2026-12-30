"""Separate phrase memorization, held-out text and reviewed local input."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
from general.eval_cursor import records, spans
from general.scale import CACHE
from general.typing_test import BUILD, OUT, read


def evaluate(resources, cases):
    accepted = defaultdict(set)
    for group, left, keys, text in cases:
        accepted[group, left, keys].add(text)
    metrics = defaultdict(Counter)
    inputs = "".join(left + "\t" + keys + "\n" for _, left, keys in accepted)
    output = subprocess.run([BUILD / "CursorCheck", resources, "--decode"], text=True,
                            input=inputs, capture_output=True, check=True)
    for ((group, _, _), targets), row in zip(accepted.items(), output.stdout.splitlines(), strict=True):
        candidates = json.loads(row)
        counts = metrics[group]
        counts["total"] += 1
        counts["top1"] += bool(targets.intersection(candidates[:1]))
        counts["top3"] += bool(targets.intersection(candidates[:3]))
    return metrics


def memorization():
    for line in (CACHE / "phrases.tsv").open():
        tag, keys, text = line.rstrip().split("\t")
        group = "idiom" if tag in ("chengyu", "idiom") else "verse"
        yield group, "", keys, text
        yield group + "-half", "", keys[:-1], text


def heldout():
    rows = list(records())
    for keys, text in rows:
        yield "full", "", keys, text
    for left, keys, text in spans(rows):
        yield "span", left, keys, text
        yield "half", left, keys[:-1], text


def personal():
    for name in ("confirmed", "reviewed"):
        for r in read(OUT / (name + ".jsonl")):
            yield name, r["left"], r["keys"], r["target"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("resources", type=Path)
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    for source in [heldout, memorization] + ([personal] if args.local else []):
        print(source.__name__, json.dumps(evaluate(args.resources, source())), flush=True)
