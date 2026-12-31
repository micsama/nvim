"""Freeze domain probes before mixing public data for the history model."""
import argparse
from collections import Counter, defaultdict
from hashlib import blake2b
import json
import re

import numpy as np

from training.corpus import benchmark, causal_data as data, course_text, modern
from training.corpus.expand import DATA, SRC
from training.model.key_actions import Alphabet, OUT, START
from training.corpus.prepare import convert

DEST = OUT.parent/"domains-v1"
ABC = Alphabet(json.loads((OUT/"table.json").read_text()))
KNOWN = set(ABC.ids)
FIXED = {"一石二鸟", "一码归一码", "一键建群", "我睡午觉了"}


def split_for(doc):
    bucket = int.from_bytes(blake2b(doc.encode(), digest_size=4).digest(), "big") % 10
    return "dev" if bucket == 1 else "test" if bucket == 0 else "train"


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


def training_idioms():
    """Only aligned dictionary entries actually present in the training partition."""
    with np.load(DEST/"mix.npz") as mix:
        training = {s for k in mix.files if k.startswith("idiom-")
                    for block in decode(mix[k]) for s in block.splitlines()}
    for word in sorted(({w for w, _ in idioms()} | set(sayings())) & training):
        try:
            keys = convert(word)["keys"]
            ABC.align("", keys, word)
        except ValueError:
            continue
        yield word, keys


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
    splits = Counter()
    # Never train on the other paragraphs of an evaluation article or chapter.
    with (DEST/"documents.tsv").open("w") as out:
        for name, doc, body in course_text.documents():
            source = name.removesuffix("-train")
            group = source if source in ("news", "wiki") else (
                "literature" if source in ("history", "prose", "criticism") else "course")
            doc = source+"/"+doc
            split = "train" if name == "wiki-train" else split_for(doc)
            splits[group, split] += 1
            for text in clauses(body):
                if split == "train":
                    print(source, doc, text, sep="\t", file=out)
                elif len(text) >= 6 and not data.overlaps(text):
                    pools[split, group].append((doc, "", text))
    terms = dict.fromkeys(sayings(), ())
    terms.update(idioms())
    for word, examples in terms.items():
        split = split_for(word)
        splits["term", split] += 1
        if (split == "train" or word in FIXED or not KNOWN.issuperset(word)
                or not 4 <= len(word) <= 12 or data.overlaps(word)):
            continue
        left = ""
        for text in examples:
            prefix = text.partition(word)[0]
            if len(prefix) >= 2 and KNOWN.issuperset(prefix) and not data.overlaps(prefix+word):
                left = prefix
                break
        group = "saying" if len(word) > 4 else "idiom"
        pools[split, group].append((word, left, word))
    print("source split", dict(splits), flush=True)
    print("candidates", {str(k): len(v) for k, v in pools.items()}, flush=True)
    targets = {t for pool in pools.values() for _, _, t in pool}
    seen = {t for t, _ in benchmark.matches(targets, previous())}
    print("seen in pretraining or lexicon", len(seen), flush=True)
    reserved = set()
    counts = Counter()
    for split in ("dev", "test"):
        with (DEST/(split+".jsonl")).open("w") as out:
            for group in ("idiom", "saying", "course", "literature", "news", "wiki"):
                pool = pools[split, group]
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
                    for label, prefix in [(group, "")] + ([(group+"-context", left)] if left else []):
                        for raw in (keys, keys[:-1]):
                            print(json.dumps(dict(group=label, doc=doc, left=prefix, keys=raw,
                                                  targets=[text]), ensure_ascii=False), file=out)
                    counts[split, group] += 1
    print(counts)


def sources():
    from training.corpus.books import catalog, passages
    for word, examples in idioms():
        if split_for(word) == "train":
            yield "idiom", "idiom", word
            for text in examples:
                yield "idiom", "example", text
    for word in sayings():
        if split_for(word) == "train":
            yield "idiom", "saying", word
    for line in (DEST/"documents.tsv").open():
        name, _, text = line.rstrip().split("\t")
        group = (name if name in ("wiki", "news") else
                 "literature" if name in ("history", "criticism", "prose") else "course")
        yield group, name, text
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


def weibo(seed, needed):
    # Rotate the very large existing training shards. Cover all lengths in proportion.
    rng = np.random.default_rng(seed)
    files = sorted(data.DEST.glob("train-*.npy"))
    total = sum(json.loads(p.read_text())["stats"]["tokens"] for p in data.DEST.glob("train-*.json"))
    names = {w for w, _, tag in map(str.split, (SRC/"jieba/jieba-dict.txt").open())
             if tag == "nr" and len(w) == 3}
    counts = Counter()
    for path in files:
        rows = np.load(path, mmap_mode="r")
        for block in decode(rows[rng.choice(len(rows), round(len(rows)*needed/total), replace=False)]):
            for text in block.split("\n"):
                if text:
                    matches = [text[j:j+3] for j in range(len(text)-2) if text[j:j+3] in names]
                    counts.update(matches)
                    count = max((counts[m] for m in matches), default=0)
                    if count <= 5 or rng.random() < (5/count)**.5:
                        yield "lccc", "lccc", text


def mix(seed):
    held = {r["targets"][0] for split in ("dev", "test")
            for r in map(json.loads, (DEST/(split+".jsonl")).open())}
    data.initialize(held)
    seen = set()
    counts, chars, details = Counter(), Counter(), Counter()
    buffers = defaultdict(bytearray)

    def collect(items):
        for group, source, text in items:
            if not 3 <= len(text) <= 24 or not KNOWN.issuperset(text) or text in seen or data.overlaps(text):
                continue
            seen.add(text)
            width = next(n for n in data.WIDTHS if n >= len(text))
            row = (chr(START)+text.translate(data.translate)).encode("utf-16le")
            buffers[group, width].extend(row.ljust((width+1)*2, b"\0"))
            counts[group] += 1
            chars[group] += len(text)
            details[source] += len(text)

    collect(sources())
    collect(weibo(seed, sum(chars.values())//9))
    print("windows", sum(counts.values()), dict(counts))
    print("characters", sum(chars.values()), dict(chars))
    print("by source", dict(details))
    np.savez(DEST/"mix.npz", **{f"{group}-{width}": np.frombuffer(buf, "<i2").reshape(-1,width+1)
                               for (group, width), buf in sorted(buffers.items())})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "mix"])
    parser.add_argument("--seed", type=int, default=206)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze()
    else:
        mix(args.seed)
