"""Compare joint decoders with identical inputs and optional encoder fusion."""
import argparse
import json
from collections import Counter

import numpy as np

from general.eval import Predictor, ROOT
from general.lattice import decode, decode_refined
from general.staged_eval import cases


def load_decoder(name, base):
    folder = ROOT / "private" / ("lattice-" + name)
    cfg = json.loads((folder / "config.json").read_text())
    assert cfg["base"] == base.name
    with np.load(folder / "edges.npz") as data:
        factors = [data[k] for k in data.files]
    return (decode_refined if cfg.get("variant") == "refine" else decode), factors


def compare(names, fuse, replay=False, encoder=None, average=None):
    base = ROOT / "private/cursor-balanced"
    model = Predictor(base if not encoder else ROOT / "private" / ("cursor-" + encoder))
    if encoder:
        original = json.loads((base/"config.json").read_text())
        assert all(model.cfg[key] == original[key] for key in ("width", "table"))
    decoders = {name: load_decoder(name, base) for name in names}
    if fuse:
        other = Predictor(ROOT / "private" / ("cursor-" + fuse))
        assert model.cfg["table"] == other.cfg["table"]
    if average:
        other = Predictor(ROOT / "private" / ("cursor-" + average))
        assert model.cfg == other.cfg
        model.w = {k: (v + other.w[k]) * .5 for k, v in model.w.items()}
    results = {}
    for group, left, keys, target in cases(poetry=False):
        if replay and not group.startswith("public-"):
            break
        counts = results.setdefault(group, Counter())
        counts["total"] += 1
        raw, states = model.features(keys, left)
        if not raw:
            continue
        if fuse:
            # Equal-weight product of experts. The gate still sees its own encoder.
            raw = [(c, (a+b)*.5) for (c,a), (_,b) in zip(raw, other.scores(keys,left), strict=True)]
        top = "".join(c[v.argmax()] for c, v in raw)
        counts["encoder"] += top == target
        scores = [(c,v,model.code[keys[2*i:2*i+2]][2].start) for i,(c,v) in enumerate(raw)]
        for name, (decoder, factors) in decoders.items():
            pred = decoder(scores, factors, states)
            counts[name] += pred == target
            if replay:
                print(group, left, keys, pred, target, sep="\t")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+")
    modes = parser.add_mutually_exclusive_group()
    alternatives = ["balanced-large", "adapt-community", "adapt-control"]
    modes.add_argument("--fuse", choices=alternatives)
    modes.add_argument("--encoder", choices=alternatives)
    modes.add_argument("--average", choices=["adapt-community", "adapt-control"])
    parser.add_argument("--replay", action="store_true", help="public rows for CursorCheck")
    args = parser.parse_args()
    if args.replay and len(args.names) != 1:
        parser.error("--replay requires one decoder")
    results = compare(args.names, args.fuse, args.replay, args.encoder, args.average)
    if not args.replay:
        print(json.dumps(results, indent=2))
