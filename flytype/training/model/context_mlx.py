"""Adapt W2 on two real contexts for the same keys. No inference changes."""
import argparse
from collections import defaultdict
import json
import random

import mlx.core as mx
import mlx.nn as nn
import numpy as np

from training.model import joint_lexicon as zh, train_joint_mlx as m
from training.model.key_lexicon import Hints
from training.model.key_matches import LIMIT, Matches
from training.model.refine_mlx import quantized

BASE = m.OUT / "runs/w2"
MODEL = "transduce-phrases-w2-cuda-qat"


def examples():
    # The source is built from the two training mixes only. Keep both spellings
    # of every key family together and hold out the source sentences as well.
    by_key = defaultdict(dict)
    for row in map(json.loads, (BASE / "word-context.jsonl").open()):
        if len(row["target"]) != 2:
            continue
        group = by_key[row["keys"]]
        left = row["left"][-8:]
        previous = group.setdefault(left, row)
        if previous is not None and previous["target"] != row["target"]:
            group[left] = None
    families = sorted({key[:3] for key, group in by_key.items()
                       if len({r["target"] for r in group.values() if r}) >= 2})
    rng = random.Random(m.SEED)
    held = set(rng.sample(families, len(families)//8))
    reserved = {r["text"] for k, group in by_key.items() if k[:3] in held
                for r in group.values() if r}
    train, dev = [], []
    for key, group in sorted(by_key.items()):
        is_dev = key[:3] in held
        words = defaultdict(list)
        for left, r in group.items():
            if r and (is_dev or r["text"] not in reserved):
                words[r["target"]].append((left, r["target"], r))
        # Pair different targets, using each occurrence at most once.
        for rows in words.values():
            rng.shuffle(rows)
        while len(words) >= 2:
            choices = list(words)
            rng.shuffle(choices)
            a, b = sorted(choices, key=lambda w: -len(words[w]))[:2]
            pair = (key, words[a].pop(), words[b].pop())
            if is_dev:
                dev.append(pair)
                break
            train.append(pair)
            for w in (a, b):
                if not words[w]:
                    del words[w]
    return train, dev


def pack(pairs, anchored):
    lex = zh.Lexicon(m.ABC)
    english = Matches(m.ABC, Hints())
    entries = {(0.,)*9: 0}
    # Four paths per pair: (cA,A), (cA,B), (cB,A), (cB,B).
    rows = np.zeros((len(pairs), 6 if anchored else 4, 6+zh.WIDTH, 8+1+4), np.int32)
    for paths, (keys, a, b) in zip(rows, pairs, strict=True):
        matches = lex.lookup(keys)
        en = english.lookup(keys)[:, 2*LIMIT]
        contexts = [a[0], b[0]] + ([""] if anchored else [])
        for j, left in enumerate(contexts):
            ids = m.ABC.input(left, keys)
            start = len(left)+1
            for i, (_, word, _) in enumerate((a, b)):
                row = paths[2*j+i]
                row[0, :len(ids)] = ids
                row[4] = -100
                row[1:5, :2] = np.array(m.ABC.align(left, keys, word)).T
                row[5, start:start+len(keys)] = en
                for step in range(2):
                    # Each counterfactual has its own causal history and lexicon matches.
                    for k, feat in enumerate(zh.select(matches[2*step], word[:step])):
                        row[6+k, step] = entries.setdefault(feat, len(entries))
    table = english.entries[:, [0, 1, 6, 7, 8]]
    table[:, :2] /= 8
    return rows, (mx.array(table), mx.array(list(entries), dtype=mx.float32))


def fit(pairs, mode):
    anchored = mode == "history"
    rows, tables = pack(pairs, anchored)
    base = m.load(BASE/MODEL)
    teacher = {k: quantized(v) for k, v in m.load(BASE/MODEL).items()}
    if anchored:
        # Give the causal tower direct supervision, keeping word frequencies
        # on the same two paths close to W2 when there is no context.
        params = {"history": {k: v for k, v in base["history"].items()
                              if k.startswith(("blocks.4.", "blocks.5."))}}
        rates = {"history": .00006}
    else:
        params, rates = {"fuse": base["fuse"]}, {"fuse": .00008}

    def loss(params, batch):
        student = teacher.copy()
        for group, delta in params.items():
            student[group] = {**teacher[group], **{k: m.fake_int4(v) for k, v in delta.items()}}
        flat = batch.flatten(0, 1)
        scores = m.joint_scores(student, flat, tables, training=False)[:, :2]
        nll = nn.losses.cross_entropy(scores, flat[:, 4, :2]).sum(-1).reshape(len(batch), -1)
        own = nll[:, 0]+nll[:, 3]
        other = nll[:, 1]+nll[:, 2]
        # Compare the log-odds of A vs B between contexts. A common popularity
        # bias cancels. Keep the real paths competitive with *all* legal outputs.
        contrast = nn.softplus((own-other)/2).mean()
        if not anchored:
            return own.mean()/4 + contrast
        blank = batch[:, 4:].flatten(0, 1)
        ref = m.joint_scores(teacher, blank, tables, training=False)[:, :2]
        pred = scores.reshape(len(batch), 6, 2, -1)[:, 4:].reshape(ref.shape)
        kl = (mx.softmax(ref, -1)*(nn.log_softmax(ref, -1)-nn.log_softmax(pred, -1))).sum(-1)
        return contrast + .2*own.mean()/4 + 2*kl.mean()

    fitted = m.train(f"context-{mode}-qat", params, [rows], loss, rates, tokens=832, warmup=15)
    for group, values in fitted.items():
        base[group].update(values)
    m.save(base, "transduce-phrases-context-qat",
           dict(base=MODEL, mode=mode, pairs=len(rows), seed=m.SEED))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode", choices=("fuse", "history"), default="fuse")
    cli.add_argument("--prepare", action="store_true", help="only create the held-out pair file")
    args = cli.parse_args()
    if m.RUN in (m.OUT, BASE):
        cli.error("set FLYTYPE_RUN to a separate run such as w2-context")
    mx.set_cache_limit(512 * 1024**2)
    mx.set_memory_limit(5 * 1024**3)
    mx.random.seed(m.SEED)
    train, dev = examples()
    print("train pairs", len(train), "dev pairs", len(dev), flush=True)
    m.RUN.mkdir(parents=True, exist_ok=True)
    with (m.RUN/"context-dev.jsonl").open("w") as out:
        for key, a, b in dev:
            for left, target, source in (a, b):
                row = dict(source, group="word", left=left, keys=key, targets=[target])
                print(json.dumps(row, ensure_ascii=False), file=out)
    if not args.prepare:
        fit(train, args.mode)
