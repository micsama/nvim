"""Dev only. Replay the same English keys with and without their original left context."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re

import torch

from general.check_direct import replay
from general.check_span import cases
from general.key_actions import OUT
from general.span_search import Decoder


def copy_cases(abc):
    rows = [json.loads(line) for line in (OUT.parent / "mixed-v1/dev.jsonl").open()]
    # Limit to words explicitly reserved for English dev. Exclude strings
    # that cannot legally map to an all-Han alternative.
    words = {r["raw"].lower() for r in rows if r["group"] == "english"}
    pairs = set()
    for r in rows:
        if r["group"] != "mixed":
            continue
        for text in r["targets"]:
            for m in re.finditer("[a-zA-Z0-9]+", text):
                start = m.start()
                raw = m.group().lower()
                if not start or text[start-1].isascii() or raw not in words:
                    continue
                if all(abc.choices.get(raw[i:i+2]) for i in range(0, len(raw), 2)):
                    pairs.add((text[max(0, start-12):start].lower(), raw))
    # Retain at most one context per spelling, independent of any model.
    selected = {}
    for left, raw in sorted(pairs, key=lambda p: sha256("|".join(p).encode()).digest()):
        selected.setdefault(raw, left)
    for raw, left in selected.items():
        yield "copy-empty", "", raw, {raw}
        yield "copy-left", left, raw, {raw}


def report(mode):
    decoder = Decoder(mode)
    rows = list(cases(False)) + list(copy_cases(decoder.abc))
    stats = defaultdict(Counter)
    for (group, *_), results in zip(rows, replay(decoder, rows), strict=True):
        names = [group]
        if group.startswith("mixed-dev/"):
            names.append("mixed")
        elif not group.startswith("copy-"):
            names.append("dialogue")
        for name in names:
            base, base3 = results["base"]
            joint, joint3 = results["joint"]
            stats[name].update(n=1, base=int(base), base3=int(base3),
                               joint=int(joint), joint3=int(joint3))
    for group, values in sorted(stats.items()):
        print(mode, group, json.dumps(values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["direct", "switch", "deep", "rank"])
    args = parser.parse_args()
    torch.set_num_threads(1)
    report(args.mode)
