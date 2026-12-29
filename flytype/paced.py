"""Measure per-key wall clock time including host transfer and greedy decoding."""

from time import perf_counter_ns, sleep
import json
import mlx.core as mx
import numpy as np
from dataset import ROOT, read_rows, units
from predict import Predictor


def measure():
    test = read_rows(ROOT / "data/examples.jsonl")["test"]
    streams = [
        "".join(code for _, code in units(row))
        for row in test
        if 8 <= len(row["keys"]) <= 32
    ]
    prefixes = [s[: n + 1] for s in streams for n in range(len(s))][:160]
    report = {"gap_ms": 75, "samples": len(prefixes), "context": "我想", "units": "ms"}
    for device in (mx.gpu, mx.cpu):
        mx.set_default_device(device)
        predictor = Predictor(ROOT / "checkpoints/tiny")

        # Include each first encounter with a shape separately, then replay it.
        def run(pause):
            elapsed = []
            for keys in prefixes:
                if pause:
                    sleep(pause)
                start = perf_counter_ns()
                predictor.predict(keys, "我想")
                elapsed.append((perf_counter_ns() - start) / 1e6)
            return dict(
                zip(
                    ["p50", "p95", "p99", "max"],
                    map(float, np.percentile(elapsed, [50, 95, 99, 100])),
                )
            )

        name = "gpu" if device == mx.gpu else "cpu"
        report[name] = {"first_pass": run(0), "warm": run(0), "paced": run(0.075)}
        print(name, report[name], flush=True)
        (ROOT / "results/paced.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    measure()
