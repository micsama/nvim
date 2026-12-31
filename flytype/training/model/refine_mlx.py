"""Refine one small head while keeping the deployed INT4 towers fixed."""
import argparse
from collections import defaultdict

import mlx.core as mx
import mlx.nn as nn
import numpy as np

from training.corpus.domain_data import decode
from training.corpus.key_switch_data import DATA, word_breaker
from training.model import train_joint_mlx as m


def word_ends():
    cut = word_breaker(DATA/"sources/jieba/jieba-dict.txt")
    rng = np.random.default_rng(m.SEED)
    buffers = defaultdict(bytearray)
    for source in ("everyday", "domains-v1"):
        with np.load(m.OUT.parent/source/"mix.npz") as parts:
            for rows in parts.values():
                subset = rows[rng.choice(len(rows), len(rows)//5, replace=False)]
                for batch in decode(subset):
                    for text in batch.splitlines():
                        if not 4 <= len(text) <= 24:
                            continue
                        w = next(w for w in (8, 16, 24) if len(text) <= w)
                        row = np.zeros((2, w+1), np.int16)
                        row[0, :len(text)+1] = [m.START] + [m.ABC.ids[c] for c in text]
                        row[1, 1:len(text)+1] = 1
                        row[1, cut(text)[1:]] = 2
                        buffers[w].extend(row.tobytes())
    return [np.frombuffer(b, np.int16).reshape(-1, 2, w+1) for w, b in buffers.items()]


def quantized(params):
    weights = {k: m.fake_int4(v) for k, v in params.items()}
    mx.eval(weights)
    return weights


def phrases(base):
    rows, english, han = m.evidence_rows()
    frozen = {k: quantized(v) for k, v in base.items() if k != "phrases"}
    objective = m.objective((english, han))

    def loss(params, batch):
        return objective({**frozen, **params}, batch)

    return m.train("read-words", {"phrases": base["phrases"]}, rows, loss,
                   {"phrases": .002}, tokens=8192, warmup=50)


def boundary(base):
    lm = m.cast(quantized(base["history"]))
    width = lm["embed.weight"].shape[1]
    mx.eval(lm)
    head = {"w": mx.random.normal((64, 2*width))/(2*width)**.5,
            "b": mx.zeros(64), "v": mx.zeros(64)}

    def loss(params, batch):
        p = params["boundary"]
        ids, labels = batch[:, 0], batch[:, 1, 1:]
        # Score the final token without computing another Transformer step.
        h = m.history(lm, ids[:, :-1], 0.)
        token = lm["embed.weight"][ids[:, 1:]] * 5
        features = mx.concatenate([h, token], -1).astype(mx.float32)
        logits = nn.silu(mx.addmm(p["b"], features, p["w"].T)) @ p["v"]
        ce = nn.losses.binary_cross_entropy(logits, (labels == 2).astype(mx.float32),
                                            with_logits=True, reduction="none")
        return (ce * (labels > 0)).sum() / (labels > 0).sum()

    return m.train("before-end", {"boundary": head}, word_ends(), loss,
                   {"boundary": .003}, tokens=12288, warmup=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("head", choices=["phrases", "boundary"])
    parser.add_argument("source", help="baseline under private/key-actions/runs")
    args = parser.parse_args()
    source = m.OUT/"runs"/args.source
    if m.RUN in (source, m.OUT):
        parser.error("set FLYTYPE_RUN to a new output directory")
    mx.set_cache_limit(512 * 1024**2)
    mx.set_memory_limit(5 * 1024**3)
    mx.random.seed(m.SEED)
    stage = "transduce-phrases-lccc-qat"
    base = m.load(source/stage)
    fitted = (phrases if args.head == "phrases" else boundary)(base)
    m.save({**base, **fitted}, stage, dict(base=args.source, fitted=args.head))
