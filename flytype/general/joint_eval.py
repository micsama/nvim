"""Compare joint decoders with identical inputs and optional encoder fusion."""
import argparse
import json
from collections import Counter

import numpy as np

from general.eval import Predictor, ROOT
from general.lattice import blend_context, decode, decode_refined, ranked
from general.phrase_counts import bonuses, load
from general.common_words import PATH
from general.staged_eval import cases


def load_decoder(name, base):
    folder = ROOT / "private" / ("lattice-" + ("half" if name == "phrases" else name))
    cfg = json.loads((folder / "config.json").read_text())
    assert cfg["base"] == base.name
    with np.load(folder / "edges.npz") as data:
        factors = [data[k] for k in data.files]
    return (decode_refined if cfg.get("variant") == "refine" else decode), factors


def compare(names, fuse, replay=False, encoder=None, average=None, words=None):
    base = ROOT / "private/cursor-balanced"
    model = Predictor(base if not encoder else ROOT / "private" / ("cursor-" + encoder))
    if encoder:
        original = json.loads((base/"config.json").read_text())
        assert all(model.cfg[key] == original[key] for key in ("width", "table"))
    decoders = {name: load_decoder(name, base) for name in names}
    prior = load() if "phrases" in names else {}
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
        for name, (decoder, factors) in decoders.items():
            values, h = blend_context(model, keys, left, raw, states) if name in ("half", "prefix", "phrases") else (raw, states)
            scores = [(c,v,model.code[keys[2*i:2*i+2]][2].start) for i,(c,v) in enumerate(values)]
            phrases = bonuses(prior, keys) if name == "phrases" else ()
            if phrases or words:
                pred = ranked(scores, factors, h, 3, phrases=phrases, words=words,
                              contextual=left[-1:] in model.context)[0]
            else:
                pred = decoder(scores, factors, h)
            counts[name] += pred == target
            if replay:
                print(group, left, keys, pred, target, sep="\t")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+")
    modes = parser.add_mutually_exclusive_group()
    alternatives = ["modern", "modern-words", "modern-pairs", "modern-mean-words", "modern-mean-pairs",
                    "scale", "library", "library-control",
                    "balanced-large", "adapt-community", "adapt-control"]
    modes.add_argument("--fuse", choices=alternatives)
    modes.add_argument("--encoder", choices=alternatives)
    modes.add_argument("--average", choices=["adapt-community", "adapt-control"])
    parser.add_argument("--replay", action="store_true", help="public rows for CursorCheck")
    parser.add_argument("--words", action="store_true")
    args = parser.parse_args()
    if args.replay and len(args.names) != 1:
        parser.error("--replay requires one decoder")
    if args.words and not set(args.names) <= {"half", "phrases"}:
        parser.error("--words requires half or phrases")
    words = set(PATH.read_text().splitlines()) if args.words else None
    results = compare(args.names, args.fuse, args.replay, args.encoder, args.average, words)
    if not args.replay:
        print(json.dumps(results, indent=2))
