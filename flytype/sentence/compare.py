"""Compare the same complete, correctly keyed Han sentences with empty history."""

import json
import mlx.core as mx
import numpy as np
from dataset import ROOT, features, FIRST_HAN
from predict import Predictor, decode
from sentence.lm import load, T
from sentence.fixtures import cases

READINGS = json.loads((ROOT.parent / "flypy-lab/build/readings.json").read_text())


def extend(paths, scores, letters, width=9):
    if not letters:
        return []
    total = scores + np.array([cost for _, cost in paths])[:, None]
    best = np.argsort(-total.ravel(), kind="stable")[:width]
    out = []
    for i in best:
        j, k = divmod(int(i), len(letters))
        out.append((paths[j][0] + letters[k], float(total[j, k])))
    return out


class Beam:
    """Keep each complete prefix. Backspacing pops a cached search frontier."""

    def __init__(self, net, chars):
        self.net = net
        self.ids = {c: i for i, c in enumerate(chars)}
        self.legal = {k: [c for c in v if c in self.ids] for k, v in READINGS.items()}
        self.reset()

    def reset(self, context=""):
        self.context = context[-20:]
        self.keys = []
        self.stack = [[("", 0.0)]]

    def push(self, key):
        paths = self.stack[-1]
        letters = self.legal.get(key, [])
        self.keys.append(key)
        if not letters or not paths:
            self.stack.append([])
            return []
        x = mx.array(
            [
                [1] + [self.ids.get(c, 2) for c in (self.context + p)[-T + 1 :]]
                for p, _ in paths
            ]
        )
        logits = self.net(x, last=True)
        # Compare log P(text) across parents, without renormalizing each homophone set.
        logp = logits - mx.logsumexp(logits, axis=-1, keepdims=True)
        scores = np.asarray(logp[:, mx.array([self.ids[c] for c in letters])])
        self.stack.append(extend(paths, scores, letters))
        return self.text()

    def pop(self):
        if self.keys:
            self.keys.pop()
            self.stack.pop()
        return self.text()

    def text(self):
        return [p for p, _ in self.stack[-1] if p]


def parallel(p, keys, codes):
    args = [mx.array([v]) for v in features("", keys, p.mapping)]
    z, act = p.net.encode(*args, padded=False)
    h = p.net.han(z[:, -len(keys) :])
    a, b = act[0, -len(keys) :].argmax(-1), h[0].argmax(-1) + FIRST_HAN
    raw = decode(keys, a.tolist(), b.tolist(), p.chars)
    # For this clean-key control, force emission at the second key of each syllable.
    scores = np.asarray(h[0, 1::2].astype(mx.float32))
    paths = [("", 0.0)]
    for code, v in zip(codes, scores):
        letters = [c for c in READINGS[code] if c in p.mapping]
        if not letters:
            return raw, []
        logits = v[[p.mapping[c] - FIRST_HAN for c in letters]]
        paths = extend(paths, logits[None, :], letters)
    return raw, [s for s, _ in paths]


def evaluate():
    reference = list(cases())
    assert len(reference) == 128
    net, vocab = load()
    beam = Beam(net, vocab)
    tiny = Predictor(ROOT / "checkpoints/tiny")
    results = []
    for line, (group, keys, target) in zip(
        (ROOT / "results/014.tsv").read_text().splitlines(), reference, strict=True
    ):
        g, k, t, base, app = line.split("\t")
        assert (g, k, t) == (group, keys, target)
        codes = [keys[i : i + 2] for i in range(0, len(keys), 2)]
        assert len(codes) == len(target) and all(
            c in READINGS[code] for c, code in zip(target, codes)
        )
        raw, aligned = parallel(tiny, keys, codes)
        beam.reset()
        for code in codes:
            lm = beam.push(code)
        for out in [aligned, lm]:
            assert len(set(out)) == len(out) <= 9
            assert all(
                len(s) == len(codes) and all(c in READINGS[q] for c, q in zip(s, codes))
                for s in out
            )
        results.append(
            dict(
                group=group,
                keys=keys,
                target=target,
                base=base.split(","),
                app=app.split(","),
                tiny=[raw],
                aligned=aligned,
                lm=lm,
                seen=all(c in beam.ids for c in target),
            )
        )
    beam.reset("输入")
    first = beam.push("fa")
    beam.push("de")
    assert first and beam.pop() == first
    assert not beam.push("xx?") and beam.pop() == first
    for group in ("daily", "mdn"):
        rows = [r for r in results if r["group"] == group]
        print(group, len(rows), "representable in LM", sum(r["seen"] for r in rows))
        for name in ("base", "app", "tiny", "aligned", "lm"):
            print(
                name,
                "top1",
                sum(r[name][:1] == [r["target"]] for r in rows),
                "top9",
                sum(r["target"] in r[name] for r in rows),
                "empty",
                sum(not r[name] for r in rows),
            )
    (ROOT / "results/sentences.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2)
    )


if __name__ == "__main__":
    evaluate()
