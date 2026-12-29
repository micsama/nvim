"""Measure the first three ranked choices for the gated trial."""
from collections import Counter
from general.eval import Predictor, direct, ROOT
from general.joint_eval import load_decoder
from general.lattice import ranked
from general.staged_eval import cases


def compare():
    base = ROOT/"private/cursor-balanced"
    model = Predictor(base)
    _, factors = load_decoder("gated", base)
    results = {}
    for group, left, keys, target in cases(poetry=False):
        counts = results.setdefault(group, Counter())
        counts["total"] += 1
        raw, states = model.features(keys, left)
        if not raw:
            continue
        limit = 12 if len(raw) <= 4 else 3
        original = direct(raw, limit)
        if len(raw) == 1:
            old = new = original
        else:
            scores = [(c,v,model.code[keys[2*i:2*i+2]][2].start) for i,(c,v) in enumerate(raw)]
            new = ranked(scores, factors, states, 3)
            old = list(dict.fromkeys(new[:1] + original))
            new = list(dict.fromkeys(new + original))
        counts["top1"] += new[0] == target
        counts["old3"] += target in old[:3]
        counts["joint3"] += target in new[:3]
    return results


if __name__ == "__main__":
    print(compare())
