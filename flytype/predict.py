import argparse
import json
from time import perf_counter_ns, sleep
import mlx.core as mx
import numpy as np
from dataset import ROOT, COPY, EMIT, FIRST_HAN, features
from model import load


def decode(keys, ops, ids, vocab):
    return "".join(
        k if a == COPY else vocab[t] if a == EMIT else ""
        for k, a, t in zip(keys, ops, ids)
    )


class Predictor:
    def __init__(self, folder, bits=16):
        self.net, self.chars = load(folder, bits=bits)
        self.mapping = {c: i for i, c in enumerate(self.chars)}

        def forward(ids, pairs, pos, offset):
            hidden, a = self.net.encode(ids, pairs, pos, padded=False)
            han = self.net.han(hidden[:, offset:, :])
            return a[:, offset:].argmax(-1), han.argmax(-1) + FIRST_HAN

        self.forward = mx.compile(forward)

    def predict(self, keys, context=""):
        ids, pairs, pos = features(context, keys, self.mapping)
        args = [mx.array([values], dtype=mx.int32) for values in (ids, pairs, pos)]
        a, h = self.forward(*args, len(ids) - len(keys))
        mx.eval(a, h)
        return decode(keys, a[0].tolist(), h[0].tolist(), self.chars)

    def benchmark(self, n=100, delay=0):
        # Warm each exact shape. Vary inputs, sync GPU and include preprocessing + decoding.
        results = {}
        for length in [8, 16, 32]:
            samples = [
                "".join(
                    np.random.default_rng(i).choice(
                        list("abcdefghijklmnopqrstuvwxyz"), length
                    )
                )
                for i in range(n + 10)
            ]
            times = []
            for i, s in enumerate(samples):
                if delay and i >= 10:
                    sleep(delay)
                start = perf_counter_ns()
                self.predict(s, "我想")
                if i >= 10:
                    times.append((perf_counter_ns() - start) / 1e6)
            results[length] = [
                round(float(v), 4) for v in np.percentile(times, [50, 95, 99])
            ]
        return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*")
    ap.add_argument("--context", default="")
    ap.add_argument("--model", default="tiny")
    ap.add_argument("--bits", type=int, choices=[4, 8, 16], default=16)
    ap.add_argument("--bench", action="store_true")
    args = ap.parse_args()
    p = Predictor(ROOT / "checkpoints" / args.model, args.bits)
    for keys in args.keys:
        print(keys, "→", p.predict(keys, args.context))
    if args.bench:
        print(json.dumps(p.benchmark(), indent=2))
