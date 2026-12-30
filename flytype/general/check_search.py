"""Separate reading coverage from first-order path ranking on held-out input."""
from collections import Counter, defaultdict
import argparse
import json
from pathlib import Path

import numpy as np

from general.benchmark import OUT
from general.eval import Predictor, ROOT
from general.lattice import blend_context, K


def paths(model, factors, keys, left):
    raw, h = blend_context(model, keys, left, *model.features(keys, left))
    a, b, before, after = factors
    gates = 1 + np.tanh(h[:-1] @ before + h[1:] @ after)
    prev = None
    for i, (chars, z) in enumerate(raw):
        offset = model.code[keys[2*i:2*i+2]][2].start
        order = np.argsort(-z, kind="stable")
        ids = offset + order
        edge = None if not i else (a[prev] * gates[i-1]) @ b[ids].T
        yield "".join(chars[j] for j in order), z[order], edge
        prev = ids


def best(nodes, width):
    # Exact Viterbi. Once the ending reading matches, all suffixes share
    # the same next transition, so the best prefix is enough for top one.
    back = []
    score = nodes[0][1][:width]
    for _, z, edge in nodes[1:]:
        pairs = score[:, None] + edge[:width, :width]
        idx = pairs.argmax(axis=0)
        score = z[:width] + pairs[idx, np.arange(len(idx))]
        back.append(idx)
    j = score.argmax()
    result = [nodes[-1][0][j]]
    for i in reversed(range(len(back))):
        j = back[i][j]
        result.append(nodes[i][0][j])
    return "".join(reversed(result))


def compare(checkpoint, split, reference=None):
    model = Predictor(checkpoint.resolve())
    directory = checkpoint/"decoder" if (checkpoint/"decoder").is_dir() else ROOT/"private/lattice-half"
    with np.load(directory/"edges.npz") as f:
        factors = tuple(f[k] for k in ("left", "right", "before", "after"))
    hits = bytearray()
    metrics = defaultdict(Counter)
    for r in map(json.loads, (OUT/f"{split}.jsonl").open()):
        nodes = list(paths(model, factors, r["keys"], r["left"]))
        targets = r["targets"]
        retained = any(all(t in c[:K] for t, (c, _, _) in zip(s, nodes, strict=True)) for s in targets)
        possible = any(all(t in c for t, (c, _, _) in zip(s, nodes, strict=True)) for s in targets)
        hit = best(nodes, K) in targets
        wide = best(nodes, None) in targets
        assert not hit or retained
        hits.append(hit)
        mode = "half" if len(r["keys"]) % 2 else "full"
        m = metrics[r["group"] + "/" + mode]
        m.update(dict(n=1, hit=hit, unavailable=not possible, pruned=possible and not retained,
                      ranked=retained and not hit, all_readings=wide,
                      gained=wide and not hit, lost=hit and not wide))
    if reference:
        other = reference.read_bytes()
        print("Native top-1 hit flag differences", sum(a != b for a, b in zip(hits, other, strict=True)))
    print(json.dumps(metrics, indent=2))
    print("total", dict(sum(metrics.values(), Counter())))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("checkpoint", type=Path)
    p.add_argument("--split", default="dev", choices=["dev", "local"])
    p.add_argument("--reference", type=Path, help="Per-query hit flags from general.fit_eval")
    args = p.parse_args()
    compare(args.checkpoint, args.split, args.reference)
