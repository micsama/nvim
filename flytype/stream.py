"""Prewarmed fixed shapes and one host read per keystroke for MLX."""

import argparse
import json
from time import perf_counter_ns, sleep
import mlx.core as mx
import numpy as np
from dataset import ROOT, COPY, EMIT, FIRST_HAN, features, read_rows, units
from predict import Predictor


class Stream:
    sizes = (16, 32, 64, 128)

    def __init__(self, predictor):
        self.p = predictor
        net = self.p.net

        @mx.compile
        def run(ids, pairs, pos):
            x, a = net.encode(ids, pairs, pos)
            act = a.argmax(-1)
            han = net.han(x).argmax(-1).astype(mx.int32) + FIRST_HAN
            return mx.where(act == EMIT, han, mx.where(act == COPY, ids, 0))

        self.run = run

    def warmup(self):
        for width in self.sizes:
            t = mx.ones((1, width), dtype=mx.int32)
            mx.eval(self.run(t, t, t))

    def predict(self, keys, context=""):
        cols = features(context, keys, self.p.mapping)
        n = len(cols[0])
        width = next(size for size in self.sizes if size >= n)
        args = [
            mx.array([values + [0] * (width - n)], dtype=mx.int32) for values in cols
        ]
        values = self.run(*args).tolist()[0]
        return "".join(self.p.chars[v] for v in values[n - len(keys) : n] if v)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*")
    ap.add_argument("--context", default="")
    ap.add_argument("--model", default="tiny")
    ap.add_argument("--bits", type=int, choices=[4, 8, 16], default=16)
    ap.add_argument("--bench", action="store_true")
    args = ap.parse_args()
    p = Predictor(ROOT / "checkpoints" / args.model, args.bits)
    s = Stream(p)
    start = perf_counter_ns()
    s.warmup()
    init = (perf_counter_ns() - start) / 1e6
    for keys in args.keys:
        print(keys, "→", s.predict(keys, args.context))
    if args.bench:
        test = read_rows(ROOT / "data/examples.jsonl")["test"]
        streams = [
            "".join(code for _, code in units(row))
            for row in test
            if 8 <= len(row["keys"]) <= 32
        ]
        prefixes = [v[: n + 1] for v in streams for n in range(len(v))][:160]
        results = {
            "model": args.model,
            "bits": args.bits,
            "warmup_ms": init,
            "samples": len(prefixes),
            "gap_ms": 75,
        }
        for pause in (0, 0.075):
            elapsed = []
            answers = []
            for keys in prefixes:
                if pause:
                    sleep(pause)
                start = perf_counter_ns()
                answers.append(s.predict(keys, "我想"))
                elapsed.append((perf_counter_ns() - start) / 1e6)
            results["paced" if pause else "warm"] = dict(
                zip(
                    ["p50", "p95", "p99", "max"],
                    map(float, np.percentile(elapsed, [50, 95, 99, 100])),
                )
            )
        results["same_as_unpadded"] = sum(
            p.predict(k, "我想") == t for k, t in zip(prefixes, answers)
        )
        print(results)
        (ROOT / "results" / f"stream-{args.model}-{args.bits}.json").write_text(
            json.dumps(results, indent=2)
        )
