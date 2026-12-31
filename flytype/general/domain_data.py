"""Freeze domain probes before mixing public data for the history model."""
import argparse
from collections import Counter, defaultdict
from hashlib import blake2b
import json
import random
import re

import numpy as np

from general import benchmark, causal_data as data, course_text, modern
from general.expand import DATA, SRC
from general.key_actions import Alphabet, OUT, START
from general.prepare import convert

DEST = OUT.parent/"domains-v1"
ABC = Alphabet(json.loads((OUT/"table.json").read_text()))
KNOWN = set(ABC.ids)
FIXED = {"一石二鸟", "一码归一码", "一键建群", "我睡午觉了"}


def partition(doc):
    return int.from_bytes(blake2b(doc.encode(), digest_size=4).digest(), "big") % 100


def decode(rows):
    table = dict(enumerate(ABC.tokens))
    table.update({0: "\n", START: "\n"})
    for i in range(0, len(rows), 50000):
        yield rows[i:i+50000].tobytes().decode("utf-16le").translate(table)


def previous():
    # Superset of the v0.3.0-mlx training sources, including its direct windows.
    for name in ("modern", "more", "extra", "balanced", "lccc/social"):
        for line in (DATA/(name+".tsv")).open():
            ref, _, text, *_ = line.rstrip().split("\t")
            if ref not in ("idiom", "poetry", "rednote"):
                yield text
    for r in map(json.loads, (DATA/"script-labels.jsonl").open()):
        if r["split"] == "train":
            yield r["target"]
    for r in map(json.loads, (OUT/"extra-sources.jsonl").open()):
        yield r[3]+r[5]
    for line in (OUT/"joint-lexicon/public.tsv").open():
        yield line.split("\t")[1]
    for path in sorted(data.DEST.glob("train-*.npy")):
        yield from decode(np.load(path, mmap_mode="r"))


def idioms():
    for item in json.loads((SRC/"idiom/idiom-idiom.json").read_text()):
        word = item["word"]
        if not re.fullmatch("[一-鿿]{4,12}", word) or not KNOWN.issuperset(word):
            continue
        example = item["example"].split("★")[0].replace("～", word)
        yield word, [s for s in modern.clauses([example]) if word in s]


def sayings():
    for line in (SRC/"THUOCL/THUOCL_chengyu.txt").open():
        if line.strip():
            yield line.split()[0]


def clauses(text):
    for s in re.split(r"[，。；！？、：“”「」『』…\n,;:!?]+", text):
        s = s.strip()
        if (4 <= len(s) <= 24 and re.fullmatch("[一-鿿]+", s)
                and KNOWN.issuperset(s) and not re.search(r"(.)\1\1", s)):
            yield s


def freeze():
    DEST.mkdir(exist_ok=True)
    if (DEST/"dev.jsonl").exists():
        raise FileExistsError("domains-v1 is frozen. Reuse it with the mix command.")
    data.initialize()
    pools = defaultdict(list)
    rng = random.Random(206)
    # Never train on the other paragraphs of an evaluation article or chapter.
    with (DEST/"documents.tsv").open("w") as out:
        for name, doc, body in course_text.documents():
            source = name.removesuffix("-train")
            group = source if source in ("news", "wiki", "history", "prose", "criticism") else "course"
            doc = source+"/"+doc
            bucket = partition(doc)
            held = (group in ("news", "wiki", "course") and name != "wiki-train"
                    and bucket < {"course": 20, "wiki": 2, "news": 12}[group])
            items = list(clauses(body))
            if not held:
                for text in items:
                    print(source, doc, text, sep="\t", file=out)
                continue
            rng.shuffle(items)
            split = "dev" if bucket % 2 else "test"
            limit = 20 if group == "course" else 1
            for text in items:
                if 6 <= len(text) <= 16 and not data.overlaps(text):
                    pools[split, group].append((doc, "", text))
                    limit -= 1
                    if not limit:
                        break
    for word, examples in idioms():
        if word in FIXED or data.overlaps(word):
            continue
        for example in examples:
            left = example.partition(word)[0]
            if len(left) >= 2 and KNOWN.issuperset(left) and not data.overlaps(left+word):
                split = "dev" if partition(word) % 2 else "test"
                pools[split, "idiom"].append((word, left, word))
                break
    long_words = set(sayings()) | {w for w, _ in idioms()}
    for word in sorted(long_words):
        if 5 <= len(word) <= 12 and KNOWN.issuperset(word) and not data.overlaps(word):
            split = "dev" if partition(word) % 2 else "test"
            pools[split, "saying"].append((word, "", word))
    print("candidates", {str(k): len(v) for k, v in pools.items()}, flush=True)
    targets = {t for pool in pools.values() for _, _, t in pool}
    seen = {t for t, _ in benchmark.matches(targets, previous())}
    print("seen in pretraining or lexicon", len(seen), flush=True)
    reserved = set()
    counts = Counter()
    for split in ("dev", "test"):
        with (DEST/(split+".jsonl")).open("w") as out:
            for group in ("idiom", "wiki", "news", "course", "saying"):
                pool = pools[split, group]
                rng.shuffle(pool)
                for doc, left, text in pool:
                    if text in seen or any(s in left+text for s in FIXED):
                        continue
                    try:
                        keys = convert(left+text)["keys"][2*len(left):]
                        ABC.align(left, keys, text)
                    except ValueError:
                        continue
                    if keys[:-1] in reserved:
                        continue
                    reserved.add(keys[:-1])
                    seen.add(text)
                    for label, prefix in [(group, left)] + ([("idiom-bare", "")] if group == "idiom" else []):
                        for raw in (keys, keys[:-1]):
                            print(json.dumps(dict(group=label, doc=doc, left=prefix, keys=raw,
                                                  targets=[text]), ensure_ascii=False), file=out)
                    counts[split, group] += 1
                    if counts[split, group] == (100 if group == "saying" else 500):
                        break
                if not counts[split, group]:
                    raise ValueError((split, group))
    print(counts)


# Percentage of non-padding training characters, not rows. Fallback within a
# domain only, e.g. a small social corpus should never cause more Weibo replay.
SHARES = {
    "lccc": 10, "chat": 14, "community": 4,
    "wiki": 13, "news": 13,
    "course": 18, "mdn": 10, "v2ex": 8,
    "literature": 3, "idiom": 7,
}


def sources(rng):
    for line in (DEST/"documents.tsv").open():
        name, _, text = line.rstrip().split("\t")
        group = (name if name in ("wiki", "news") else
                 "literature" if name in ("history", "criticism", "prose") else "course")
        yield group, name, text
    from general.books import catalog, passages
    for book, row in catalog():
        for text in passages(book, row):
            yield "course", book, text
    for line in (DATA/"tech/train.jsonl").open():
        yield "mdn", "mdn", json.loads(line)["text"]
    for line in (DATA/"modern.tsv").open():
        source, _, text = line.rstrip().split("\t")
        name = source.partition(":")[0]
        if name in ("dulemon", "crosswoz", "v2ex"):
            yield "v2ex" if name == "v2ex" else "chat", name, text
    for r in map(json.loads, (DATA/"rednote-review.jsonl").open()):
        for text in modern.clauses([r["text"]]):
            yield "community", r["source"], text
    for line in (DATA/"more.tsv").open():
        if line.startswith("tieba\t"):
            yield "community", "tieba", line.rstrip().split("\t")[2]
    for word, examples in idioms():
        yield "idiom", "idiom", word
        for text in examples:
            yield "idiom", "example", text
    for word in sayings():
        yield "idiom", "saying", word
    # Uniform draw from each prefiltered LCCC shard and length bucket.
    for path in sorted(data.DEST.glob("train-*.npy")):
        rows = np.load(path, mmap_mode="r")
        for block in decode(rows[rng.choice(len(rows), len(rows)//10, replace=False)]):
            for text in block.split("\n"):
                if text:
                    yield "lccc", "lccc", text


def mix(size, seed):
    assert sum(SHARES.values()) == 100
    held = {r["targets"][0] for split in ("dev", "test")
            for r in map(json.loads, (DEST/(split+".jsonl")).open())}
    data.initialize(held)
    rng = np.random.default_rng(seed)
    pools = defaultdict(list)
    for group, source, text in sources(rng):
        if 3 <= len(text) <= 24 and KNOWN.issuperset(text):
            pools[group].append((source, text))
    names = {w for w, _, tag in map(str.split, (SRC/"jieba/jieba-dict.txt").open())
             if tag == "nr" and len(w) == 3}
    frequencies = Counter()
    seen = set()
    counts, details = Counter(), Counter()
    buckets = defaultdict(list)
    for group, pct in SHARES.items():
        pool = pools.pop(group)
        for i in rng.permutation(len(pool)):
            source, text = pool[i]
            if text in seen or data.overlaps(text):
                continue
            seen.add(text)
            if group == "lccc":
                matches = [text[j:j+3] for j in range(len(text)-2) if text[j:j+3] in names]
                frequencies.update(matches)
                count = max((frequencies[m] for m in matches), default=0)
                if count > 5 and rng.random() > (5/count)**.5:
                    continue
            width = next(n for n in data.WIDTHS if n >= len(text))
            buckets[width].append([START]+[ABC.ids[c] for c in text]+[0]*(width-len(text)))
            counts[group] += len(text)
            details[source] += len(text)
            if counts[group] >= size*pct//100:
                break
        print(group, counts[group], "/", size*pct//100, flush=True)
    print("characters", sum(counts.values()), "by source", dict(details))
    np.savez(DEST/"mix.npz", **{str(k): np.asarray(v, np.int16) for k, v in sorted(buckets.items())})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "mix"])
    parser.add_argument("--size", type=int, default=2400000)
    parser.add_argument("--seed", type=int, default=206)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze()
    else:
        mix(args.size, args.seed)
