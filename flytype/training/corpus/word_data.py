"""X2. Add whole words to a copy of switch-data. Leave the baseline caches alone."""
from collections import Counter
import json
import math
import random
import re

import numpy as np

from training.corpus.key_switch_data import DATA, DEST, held_switch_keys, personal_probes
from training.corpus.prepare import convert
from training.model.key_actions import Alphabet, OUT, RUN, add

# Freeze the original vocabulary exclusion even if the training mix changes.
REFERENCE = OUT / "runs/round-0.4/switch-data"


def dictionary(abc):
    for line in (DATA / "sources/jieba/jieba-dict.txt").open():
        word, count, tag = line.split()
        if not re.fullmatch("[一-鿿]{2,8}", word) or tag.startswith(("nr", "ns", "nt", "m")):
            continue
        try:
            keys = convert(word)["keys"]
            abc.align("", keys, word)
        except ValueError:
            continue
        yield word, keys, int(count)


def previous_words(abc):
    # Hold out whole targets. Excluding every homophone would eliminate short words.
    table = abc.legal()
    for path in [*OUT.glob("train-*.npy"), *OUT.glob("extra-*.npy"),
                 OUT/"direct-data/rows.npz", REFERENCE/"rows.npz"]:
        parts = np.load(path, mmap_mode="r")
        for rows in (parts.values() if path.suffix == ".npz" else [parts]):
            valid = (rows[:, 4, 1] > 0) & (rows[:, 4, 8] < 0) & (rows[:, 4] != 0).all(1)
            codes, slots = rows[valid, 3, :8], rows[valid, 4, :8]
            for seq in table[codes, np.maximum(0, slots)].tolist():
                yield "".join(abc.tokens[i] for i in seq)


def prepare():
    DEST.mkdir(parents=True)
    rng = random.Random(206)
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    items = list(dictionary(abc))
    held = held_switch_keys()
    reserved = personal_probes()
    used = set(previous_words(abc))
    mid = [(word, k) for word, k, n in items if 20 <= n < 200 and word not in used and k not in held]
    rng.shuffle(mid)
    probe = {}
    for word, keys in mid:
        if keys not in held:
            probe[keys] = word
            held.update((keys, keys[:-1]))
            if len(probe) == 2000:
                break
    assert len(probe) == 2000
    with (RUN / "words.jsonl").open("w") as out:
        for keys, word in probe.items():
            group = "双字" if len(word) == 2 else "三字以上"
            print(json.dumps(dict(left="", keys=keys, targets=[word], group=group), ensure_ascii=False), file=out)

    # Weighted sampling without replacement. Flatten frequencies, favour ambiguity.
    collisions = Counter(k for _, k, _ in items)
    pool = []
    for word, k, n in items:
        if k in held:
            continue
        weight = math.log1p(n) * (2 if collisions[k] > 1 else 1)
        pool.append((rng.expovariate(weight), word, k))
    prefixes = []
    for line in (DATA / "modern.tsv").open():
        text = line.rstrip().split("\t")[2]
        if len(text) >= 6 and rng.random() < .02:
            prefixes.append(text[:rng.randint(2, 5)])
    buckets = {}
    counts = Counter()
    with (RUN / "word-train.tsv").open("w") as out:
        for _, word, k in sorted(pool)[:55000]:
            left = rng.choice(prefixes) if rng.random() < .25 else ""
            raw = k[:-1] if k[:-1] not in held and rng.random() < .35 else k
            if reserved.search(left+word):
                continue
            add(buckets, "switch", abc, left, raw, word)
            counts.update(total=1, half=int(raw != k), context=bool(left), ambiguous=collisions[k] > 1)
            print(left, raw, word, sep="\t", file=out)
    with np.load(OUT/"runs/clean-switch/switch-data/rows.npz") as parts:
        arrays = dict(parts)
    for (_, width), rows in buckets.items():
        arrays[str(width)] = np.concatenate([arrays[str(width)], np.stack(rows)])
    np.savez_compressed(DEST/"rows.npz", **arrays)
    print("eligible", len(pool), "held", len(probe), "added", dict(counts),
          "switch", sum(map(len, arrays.values())))


if __name__ == "__main__":
    prepare()
