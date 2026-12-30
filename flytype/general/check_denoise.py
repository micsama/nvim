"""Parallel masked prediction with complete legal paths over key offsets."""
import argparse
from collections import Counter
import json
import math

import torch
from torch.nn.utils.rnn import pad_sequence
from safetensors.torch import load_file

from general.check_keys import probe_groups
from general.key_denoise import Alphabet, CONT, Denoiser, OUT, SIZES


def paths(abc, raw, logp, width=3):
    """Pair each non-final Han start with a continuation, never a free-standing blank."""
    buckets = [[] for _ in range(len(raw)+1)]
    buckets[0] = [(0., "", "", ())]
    best, slots = logp[:, 2:].topk(width)
    for i, key in enumerate(raw):
        opts = [(key, 1, float(logp[i, 0]))]
        k = raw[i:i+2]
        for p, j in zip(best[i].tolist(), slots[i].tolist()):
            if math.isfinite(p):
                if len(k) == 2:
                    p += float(logp[i+1, CONT])
                opts.append((abc.choices[k][j], len(k), p))
        for score, text, mask, spans in sorted(buckets[i], reverse=True)[:width]:
            for c, n, lp in opts:
                label = "E" if c.isascii() else "Z"
                buckets[i+n].append((score+lp, text+c, mask+label*n,
                                     spans+((lp/n, i, n, abc.ids[c]),)))
    return sorted(buckets[-1], reverse=True)[:width]


@torch.no_grad()
def decode(model, queries, rounds=3, *, trace=None):
    ids = pad_sequence([torch.tensor(model.abc.input(left, raw)) for left, raw in queries],
                       batch_first=True)
    active, codes = model.layout(ids)
    visible = torch.zeros_like(ids)
    for r in range(rounds):
        level = (active & visible.eq(0)).sum(1, keepdim=True) / active.sum(1, keepdim=True)
        lp = model.predict(ids, codes, visible, level).log_softmax(-1)
        predictions = []
        if trace is not None:
            trace.append([visible[i, active[i]].tolist() for i in range(len(queries))])
        visible.zero_()
        for i, (_, raw) in enumerate(queries):
            ranked = paths(model.abc, raw, lp[i, active[i]])
            predictions.append(ranked)
            # Keep high-confidence spans intact. Reconsider the rest next round.
            spans = ranked[0][3]
            keep = int(len(spans)*(r+1)/rounds)
            offset = int(active[i].nonzero()[0, 0])
            for _, j, n, token in sorted(spans, reverse=True)[:keep]:
                visible[i, offset+j] = token
                if n == 2:
                    visible[i, offset+j+1] = CONT
        yield predictions


def evaluate(model, rounds):
    for (group, mode), cases in probe_groups():
        results = [Counter() for _ in range(rounds)]
        for start in range(0, len(cases), 32):
            rows = cases[start:start+32]
            first = []
            for r, outputs in enumerate(decode(model, [("", x["raw"].lower()) for x in rows], rounds)):
                for j, (row, ranked) in enumerate(zip(rows, outputs, strict=True)):
                    gold = {s.lower() for s in row["targets"]}
                    chosen = ranked[0][1] in gold
                    if not r:
                        first.append(chosen)
                    results[r].update(n=1, top1=int(chosen), top3=int(any(p[1] in gold for p in ranked)),
                                      boundary=int(ranked[0][2] == row["mask"]),
                                      fixed=int(chosen and not first[j]), broken=int(first[j] and not chosen))
        print(group, mode, json.dumps(results), flush=True)


def load_model(size):
    model = Denoiser(Alphabet(json.loads((OUT/"table.json").read_text())), size).eval()
    model.load_state_dict(load_file(OUT/("denoise-"+size)/"model.safetensors"))
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("size", choices=SIZES)
    parser.add_argument("keys", nargs="*")
    parser.add_argument("--left", default="")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    torch.set_num_threads(1)
    model = load_model(args.size)
    if args.keys:
        for outputs in decode(model, [(args.left, k) for k in args.keys], args.rounds):
            print([[p[1] for p in ranked] for ranked in outputs])
    else:
        evaluate(model, args.rounds)
