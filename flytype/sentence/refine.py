"""Explore full-span homophone edits using frozen BypBERT and a single Rime hypothesis."""

import json
from time import perf_counter
import numpy as np
from dataset import ROOT
from semantic import Tiny, gelu


def refine(model, readings, keys, seed):
    n = len(seed)
    codes = [keys[i : i + 2] for i in range(0, len(keys), 2)]
    v = model.v
    if len(codes) != n or any(
        c not in v or c not in readings[q] for c, q in zip(seed, codes)
    ):
        return [seed]
    ix = np.arange(n)
    ids = np.tile([101, *[v[c] for c in seed], 102], (n, 1))
    ids[ix, ix + 1] = 103
    x = model.hidden(ids)[ix, ix + 1]
    z = model.norm(
        gelu(model.lin(x, "cls.predictions.transform.dense")),
        "cls.predictions.transform.LayerNorm",
    )
    paths = [("", 0.0)]
    for i, q in enumerate(codes):
        chars = [c for c in readings[q] if c in v]
        tokens = [v[c] for c in chars]
        logits = model.emb[tokens] @ z[i] + model.w["cls.predictions.bias"][tokens]
        # A fixed 10:1 prior for keeping the original character, uniform for all edits.
        logits[chars.index(seed[i])] += np.log(10)
        top = np.argsort(-logits)[:9]
        paths = sorted(
            ((s + chars[j], cost + float(logits[j])) for s, cost in paths for j in top),
            key=lambda p: -p[1],
        )[:9]
    return [s for s, _ in paths]


if __name__ == "__main__":
    model = Tiny()
    readings = json.loads((ROOT.parent / "flypy-lab/build/readings.json").read_text())
    rows = json.loads((ROOT / "results/sentences.json").read_text())
    times = []
    for r in rows:
        start = perf_counter()
        r["refined"] = refine(model, readings, r["keys"], r["app"][0])
        times.append(1000 * (perf_counter() - start))
    print("NumPy full sentence P50/P95 ms", np.percentile(times, [50, 95]))
    for g in ["daily", "mdn"]:
        group = [r for r in rows if r["group"] == g]
        print(
            g,
            "top1",
            sum(r["refined"][0] == r["target"] for r in group),
            "top9",
            sum(r["target"] in r["refined"] for r in group),
        )
        for r in group:
            if r["app"][0] != r["refined"][0]:
                print(r["target"], r["app"][0], r["refined"][0])
    (ROOT / "results/refined.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2)
    )
