"""Replay the domain dev set. Distinguish a pure Han LM probe from native IME results."""
import argparse
from collections import Counter, defaultdict
from itertools import batched
import gzip
import json
import re
import subprocess

import numpy as np

from training.corpus import benchmark
from training.corpus.course_text import BASE
from training.corpus.domain_data import ABC, DEST, decode, idioms, previous, sayings
from training.model.key_actions import ROOT, START
from training.corpus.prepare import convert, encode


def audit():
    held = set()
    docs = set()
    codes = set()
    for split in ("dev", "test"):
        titles, texts, keys = set(), set(), set()
        with (DEST/(split+".jsonl")).open() as f:
            for a, b in batched(map(json.loads, f), 2):
                assert dict(a, keys=a["keys"][:-1]) == b
                titles.add(a["doc"])
                texts.add(a["targets"][0])
                for row in (a, b):
                    keys.add(row["keys"])
                    ABC.align(row["left"], row["keys"], row["targets"][0])
        assert not (titles & docs or texts & held or keys & codes)
        docs.update(titles)
        held.update(texts)
        codes.update(keys)
        print(split, len(titles), "documents/terms", len(texts), "texts", len(keys), "distinct keys")
    with (DEST/"documents.tsv").open() as f:
        assert not any(line.split("\t", 2)[1] in docs for line in f)
    with np.load(DEST/"mix.npz") as mix:
        blocks = (block for k in mix.files for block in decode(mix[k]))
        assert not next(benchmark.matches(held, blocks), None)
    print("disjoint, full/half pairs aligned")


def recall():
    # Deliberately seen phrases measure memorization and never count as held-out.
    with np.load(DEST/"mix.npz") as mix:
        training = {s for k in mix.files if k.startswith("idiom-")
                    for block in decode(mix[k]) for s in block.splitlines()}
    for word in sorted(({w for w, _ in idioms()} | set(sayings())) & training):
        try:
            keys = convert(word)["keys"]
            ABC.align("", keys, word)
        except ValueError:
            continue
        yield dict(group="seen-long" if len(word) > 4 else "seen-short",
                   keys=keys, left="", targets=[word])


def proverbs():
    """Independent CC-CEDICT validation only. Use the dictionary reading for polyphones."""
    words = {}
    with gzip.open(BASE/"cedict-full.gz", "rt") as entries:
        for entry in entries:
            if entry.startswith("#") or not re.search(r"\b(idiom|proverb|saying)\b", entry, re.I):
                continue
            word = entry.split()[1].replace("，", "")
            if not re.fullmatch("[一-鿿]{5,16}", word):
                continue
            sounds = re.findall(r"([a-z:]+)[1-5]", entry.partition("]")[0].lower())
            try:
                keys = "".join(encode(s.replace("u:", "v")) for s in sounds)
                if len(keys) != 2*len(word):
                    continue
                ABC.align("", keys, word)
            except ValueError:
                continue
            words[word] = keys
    excluded = {r["targets"][0] for split in ("dev", "test")
                for r in map(json.loads, (DEST/(split+".jsonl")).open())}
    excluded.update(t for t, _ in benchmark.matches(words, previous()))
    with np.load(DEST/"mix.npz") as mix:
        blocks = (b for k in mix.files for b in decode(mix[k]))
        excluded.update(t for t, _ in benchmark.matches(words, blocks))
    with (DEST/"proverbs.jsonl").open("w") as out:
        for word in sorted(words.keys() - excluded):
            for raw in (words[word], words[word][:-1]):
                print(json.dumps(dict(group="proverb", left="", keys=raw, targets=[word]),
                                 ensure_ascii=False), file=out)
    print("CC-CEDICT phrases", len(words), "unseen", len(words.keys() - excluded))


def replay(rows, resources):
    raw = "".join(r["left"]+"\t"+r["keys"]+"\n" for r in rows)
    out = subprocess.run([ROOT/"build/CursorCheck", resources, "--decode"], input=raw,
                         capture_output=True, text=True, check=True)
    stats = defaultdict(Counter)
    for row, line in zip(rows, out.stdout.splitlines(), strict=True):
        pred = json.loads(line)
        hits = stats[row["group"], "half" if len(row["keys"]) % 2 else "full"]
        hits.update(n=1, top1=pred[0] in row["targets"], top3=bool(set(row["targets"]) & set(pred)))
    for group, counts in stats.items():
        print(*group, dict(counts))


def beam(weights, rows):
    """Four paths, raw LM log-likelihood under full Han keys. No correct prefix supplied."""
    import mlx.core as mx
    import mlx.nn as nn
    from training.model import train_joint_mlx as m
    tokens = mx.array([[START]+[ABC.ids[c] for c in r["left"]] for r in rows])[:, None, :]
    scores = mx.zeros((len(rows), 1))
    for i in range(0, len(rows[0]["keys"]), 2):
        ids = [ABC.code(r["keys"], i) for r in rows]
        width = max(len(ABC.choices[r["keys"][i:i+2]]) for r in rows)
        legal = m.LEGAL[mx.array(ids), 1:1+width]
        n, paths, length = tokens.shape
        x = m.history(weights, tokens.reshape(n*paths, length), 0.)[:, -1]
        logp = nn.log_softmax(m.linear(weights, "out", x), -1).reshape(n, paths, -1)
        values = mx.take_along_axis(logp, mx.maximum(legal[:, None], 0), -1)
        values = mx.where(legal[:, None] >= 0, values+scores[..., None], -mx.inf).reshape(n, -1)
        order = mx.argsort(-values, axis=1)[:, :4]
        scores = mx.take_along_axis(values, order, 1)
        prev = mx.take_along_axis(tokens, (order//width)[..., None], 1)
        char = mx.take_along_axis(legal, order % width, 1)
        tokens = mx.concatenate([prev, char[..., None]], axis=-1)
        mx.eval(tokens, scores)
    start = 1+len(rows[0]["left"])
    for ids in tokens[:, 0, start:].tolist():
        yield "".join(ABC.tokens[i] for i in ids)


def probe(rows, names):
    import mlx.core as mx
    from training.model import train_joint_mlx as m
    mx.set_cache_limit(512*1024**2)
    mx.set_memory_limit(5*1024**3)
    groups = defaultdict(list)
    for r in rows:
        if not len(r["keys"]) % 2:
            groups[len(r["left"]), len(r["keys"])].append(r)
    for name in names:
        weights = m.load(name)["history"]
        total, correct = Counter(), Counter()
        for items in groups.values():
            for i in range(0, len(items), 256):
                batch = items[i:i+256]
                for row, text in zip(batch, beam(weights, batch), strict=True):
                    group = row["group"]
                    total[group] += 1
                    correct[group] += text in row["targets"]
        print(name, {k: (correct[k], total[k]) for k in total}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources")
    parser.add_argument("--probe", nargs="+")
    parser.add_argument("--proverbs", action="store_true", help="prepare an independent validation set")
    parser.add_argument("--phrases", action="store_true", help="replay fixed phrases only, including CC-CEDICT")
    args = parser.parse_args()
    if args.proverbs:
        proverbs()
    elif args.resources or args.probe:
        with (DEST/"dev.jsonl").open() as f:
            rows = [r for r in map(json.loads, f) if not args.phrases or r["group"].startswith(("idiom","saying"))]
        if args.phrases:
            with (DEST/"proverbs.jsonl").open() as f:
                rows.extend(map(json.loads, f))
        if args.resources:
            replay(rows, args.resources)
        if args.probe:
            probe(rows+list(recall()), args.probe)
    else:
        audit()
