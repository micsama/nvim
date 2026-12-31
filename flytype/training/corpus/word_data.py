"""X2. Add whole words to a copy of switch-data. Leave the baseline caches alone."""
import argparse
from collections import Counter, defaultdict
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


def context_pool():
    """Collect actual uses of W2 words. Leave training, word targets and probes untouched."""
    from training.corpus.domain_data import decode
    from training.corpus.key_switch_data import word_breaker

    cut = word_breaker(DATA/"sources/jieba/jieba-dict.txt")
    reserved = personal_probes()
    words = {}
    for line in (RUN/"word-train.tsv").open():
        left, keys, word = line.rstrip("\n").split("\t")
        words[word] = keys, bool(left)
    found = defaultdict(dict)
    for source in ("everyday", "domains-v1"):
        with np.load(OUT.parent/source/"mix.npz") as parts:
            for bucket, rows in parts.items():
                for block in decode(rows):
                    for text in block.splitlines():
                        if len(text) < 4 or not re.fullmatch("[一-鿿]+", text):
                            continue
                        cuts = cut(text)
                        for i, j in zip(cuts, cuts[1:]):
                            word = text[i:j]
                            if i < 2 or word not in words or len(found[word]) >= 2:
                                continue
                            left = text[max(0, i-12):i]
                            if left in found[word] or reserved.search(left+word):
                                continue
                            try:
                                raw = convert(text)["keys"][2*i:2*j]
                            except (ValueError, KeyError):
                                continue
                            keys, _ = words[word]
                            if keys in (raw, raw[:-1]):
                                found[word][left] = dict(source=source, style=bucket.split("-")[0],
                                                         text=text, start=i)
    stats = Counter()
    with (RUN/"word-context.jsonl").open("w") as out:
        for word, (keys, had_prefix) in words.items():
            stats[had_prefix, len(found[word])] += 1
            for left, origin in found[word].items():
                print(json.dumps(dict(left=left, keys=keys, target=word, had_prefix=had_prefix,
                                      **origin), ensure_ascii=False), file=out)
    print("had prefix, available contexts (up to two)", stats)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--context-pool", action="store_true", help="audit real contexts for an existing run")
    if cli.parse_args().context_pool:
        context_pool()
    else:
        prepare()
