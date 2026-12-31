"""Replay rare words with their original neighbours, or technical clauses with literal English."""
import argparse
from collections import Counter
import json
import random

import numpy as np

from training.corpus.domain_data import ABC, decode
from training.corpus.key_switch_data import DATA, DEST, held_switch_keys, word_breaker
from training.corpus.prepare import convert
from training.model.key_actions import OUT, add


def texts(source):
    with np.load(OUT.parent/source/"mix.npz") as parts:
        for rows in parts.values():
            for batch in decode(rows):
                yield from filter(None, batch.splitlines())


def tail():
    rng = random.Random(206)
    path = DATA/"sources/jieba/jieba-dict.txt"
    cut = word_breaker(path)
    words = {w for w, _, tag in map(str.split, path.open())
             if 2 <= len(w) <= 8 and not tag.startswith(("nr", "ns", "nt", "m"))}
    counts, picked = Counter(), {}
    # Uniformly keep one real occurrence per word until it leaves the long tail.
    for source in ("domains-v1", "everyday"):
        for text in texts(source):
            steps = cut(text)
            for i, (a, b) in enumerate(zip(steps, steps[1:])):
                word = text[a:b]
                if word not in words:
                    continue
                counts[word] += 1
                if counts[word] < 20 and rng.randrange(counts[word]) == 0:
                    picked[word] = text, steps, i
                elif counts[word] == 20:
                    del picked[word]

    for word, (text, steps, i) in picked.items():
        if counts[word] == 1:
            continue
        kind = rng.randrange(4)
        start = steps[max(0, i-1) if kind == 3 else i]
        end = steps[min(i+2, len(steps)-1) if kind == 2 else i+1]
        left = text[max(0, start-12):start] if kind else ""
        # Determine the reading before slicing out the Chinese word.
        try:
            keys = convert(text)["keys"][2*start:2*end]
        except ValueError:
            continue
        yield left, keys, text[start:end]


def engineering():
    for text in texts("engineering"):
        try:
            yield "", convert(text)["keys"], text
        except ValueError:
            continue


def prepare(base, samples):
    held = held_switch_keys()
    for path in (OUT/"runs/x2/words.jsonl", OUT.parent/"everyday/daily.jsonl"):
        for row in map(json.loads, path.open()):
            held.update((row["keys"], row["keys"][:-1]))
    buckets = {}
    for left, keys, target in samples:
        if keys in held or keys[:-1] in held:
            continue
        try:
            add(buckets, "switch", ABC, left, keys, target)
            if not target[-1].isascii():
                add(buckets, "switch", ABC, left, keys[:-1], target)
        except ValueError:
            continue

    with np.load(OUT/"runs"/base/"switch-data/rows.npz") as parts:
        rows = dict(parts)
    for (_, width), batch in buckets.items():
        rows[str(width)] = np.concatenate([rows[str(width)], np.stack(batch)])
    DEST.mkdir(parents=True)
    np.savez_compressed(DEST/"rows.npz", **rows)
    print("added", sum(map(len, buckets.values())), "switch", sum(map(len, rows.values())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["tail", "engineering"])
    parser.add_argument("--base", default="clean-switch")
    args = parser.parse_args()
    prepare(args.base, tail() if args.source == "tail" else engineering())
