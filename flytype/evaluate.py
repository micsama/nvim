import argparse
import json
from collections import Counter
import numpy as np
import mlx.core as mx
from safetensors import safe_open
from dataset import ROOT, COPY, EMIT, ERRORS, units, read_rows, batches
from model import load, quantize
from predict import Predictor, decode


def distance(ref, pred):
    prev = list(range(len(pred) + 1))
    for i, r in enumerate(ref, 1):
        row = [i]
        for j, p in enumerate(pred, 1):
            row.append(min(row[-1] + 1, prev[j] + 1, prev[j - 1] + (r != p)))
        prev = row
    return prev[-1]


def evaluate(net, chars, records, error=None):
    mapping = {c: i for i, c in enumerate(chars)}
    counter = Counter()
    for data, items in batches(records, mapping, 32, 123, fixed_error=error):
        a, h = net(*[mx.array(x) for x in data[:3]])
        mx.eval(a, h)
        a, h = np.array(a), np.array(h)
        for i, (_, keys, labels) in enumerate(items):
            target = "".join(c for _, c in labels)
            pred = decode(keys, a[i], h[i], chars)
            counter["edits"] += distance(target, pred)
            counter["chars"] += len(target)
            counter["exact"] += int(pred == target)
            counter["rows"] += 1
            for j, (action, c) in enumerate(labels):
                if action == EMIT:
                    counter["han"] += 1
                    counter["han_ok"] += int(a[i, j] == EMIT and chars[h[i, j]] == c)
                elif action == COPY:
                    counter["ascii"] += 1
                    counter["copy"] += int(a[i, j] == COPY)
    return {
        **counter,
        "cer": counter["edits"] / counter["chars"],
        "row_acc": counter["exact"] / counter["rows"],
        "han_acc": counter["han_ok"] / max(1, counter["han"]),
        "copy_recall": counter["copy"] / max(1, counter["ascii"]),
    }


def run(args):
    source = ROOT / args.data
    rows = read_rows(source)
    test = [units(r) for r in rows["test"]]
    print("Evaluation rows", len(test), flush=True)
    for name in args.models:
        folder = ROOT / "checkpoints" / name
        training = json.loads((folder / "training.json").read_text())
        for bits in args.bits:
            if bits != 16:
                net, _ = load(folder)
                quantize(net, bits)
                filename = folder / f"model.q{bits}.safetensors"
                net.save_weights(str(filename))
            else:
                filename = folder / "model.safetensors"
            with safe_open(filename, framework="numpy") as f:
                assert f.keys()
            p = Predictor(folder, bits)
            result = dict(
                model=name, bits=bits, bytes=filename.stat().st_size, training=training
            )
            result["clean"] = evaluate(p.net, p.chars, test)
            if args.noise:
                for kind in ERRORS:
                    eligible = [
                        u
                        for u in test
                        if any(
                            not c.isascii() and (kind != "transpose" or k[0] != k[1])
                            for c, k in u
                        )
                    ]
                    result[kind] = evaluate(p.net, p.chars, eligible, kind)
            result["ms"] = p.benchmark()
            print(
                name, bits, result["bytes"], result["clean"], result["ms"], flush=True
            )
            (ROOT / "results" / f"{name}-{bits}.json").write_text(
                json.dumps(result, indent=2)
            )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="+")
    ap.add_argument("--data", default="data/examples.jsonl")
    ap.add_argument("--bits", type=int, choices=[4, 8, 16], nargs="+", default=[16])
    ap.add_argument("--noise", action="store_true")
    run(ap.parse_args())
