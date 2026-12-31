"""Replay the domain dev set. Distinguish a pure Han LM probe from native IME results."""
import argparse
from collections import Counter, defaultdict
import json
import subprocess

import numpy as np

from general.domain_data import ABC, DEST, benchmark, decode, idioms, sayings
from general.key_actions import ROOT, START
from general.prepare import convert


def audit():
    held = set()
    docs = set()
    codes = set()
    for split in ("dev", "test"):
        rows = list(map(json.loads, (DEST/(split+".jsonl")).open()))
        titles = {r["doc"] for r in rows}
        texts = {r["targets"][0] for r in rows}
        keys = {r["keys"] for r in rows}
        assert not (titles & docs or texts & held or keys & codes)
        docs.update(titles)
        held.update(texts)
        codes.update(keys)
        for a, b in zip(rows[::2], rows[1::2], strict=True):
            assert dict(a, keys=a["keys"][:-1]) == b
            for row in (a, b):
                ABC.align(row["left"], row["keys"], row["targets"][0])
        print(split, len(titles), "documents/terms", len(texts), "texts", len(rows), "queries")
    with (DEST/"documents.tsv").open() as f:
        assert not any(line.split("\t", 2)[1] in docs for line in f)
    with np.load(DEST/"mix.npz") as mix:
        training = [block for k in mix.files for block in decode(mix[k])]
    assert not next(benchmark.matches(held, training), None)
    print("disjoint, full/half pairs aligned")
    return set("".join(training).splitlines())


def recall(training):
    # Deliberately seen phrases measure memorization and never count as held-out.
    pool = sorted({w for w, _ in idioms()} | set(sayings()))
    for word in pool:
        if word not in training:
            continue
        try:
            keys = convert(word)["keys"]
            ABC.align("", keys, word)
        except ValueError:
            continue
        yield dict(group="seen-long" if len(word) > 4 else "seen-short",
                   keys=keys, left="", targets=[word])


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
    from general import train_joint_mlx as m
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
    from general import train_joint_mlx as m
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
    args = parser.parse_args()
    training = audit()
    rows = list(map(json.loads, (DEST/"dev.jsonl").open()))
    if args.resources:
        replay(rows, args.resources)
    if args.probe:
        probe(rows+list(recall(training)), args.probe)
