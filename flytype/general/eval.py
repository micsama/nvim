"""Frozen full-code evaluation; only aggregate counts leave the local corpus folder."""

import json
import numpy as np
from safetensors.numpy import load_file
from general.prepare_data import ROOT, BASE


class Predictor:
    def __init__(self, name):
        folder = ROOT / "checkpoints" / name
        self.cfg = json.loads((folder / "config.json").read_text())
        self.w = {
            k: v.astype(np.float32)
            for k, v in load_file(folder / "encoder.safetensors").items()
        }
        self.code = {}
        offset = 0
        for i, (k, chars) in enumerate(self.cfg["table"].items()):
            self.code[k] = (i, chars, slice(offset, offset + len(chars)))
            offset += len(chars)
        assert self.w["head.weight"].shape == (offset, 128)

        self.context = {}
        if "initials" in self.cfg:
            for key in self.cfg["initials"]:
                buckets = [
                    v for k, v in self.code.items() if len(k) == 2 and k.startswith(key)
                ]
                self.code[key] = (
                    len(self.code),
                    "".join(v[1] for v in buckets),
                    slice(buckets[0][2].start, buckets[-1][2].stop),
                )
            self.context = {
                c: i + len(self.code) for i, c in enumerate(self.cfg["context_chars"])
            }

    def scores(self, keys, left=""):
        parts = [self.code.get(keys[i : i + 2]) for i in range(0, len(keys), 2)]
        if None in parts or not parts:
            return []
        w = self.w
        prefix = []
        for ch in reversed(left[-sum(self.cfg["dilation"]) :]):
            if ch not in self.context:
                break
            prefix.append(self.context[ch])
        h = w["embed.weight"][prefix[::-1] + [p[0] for p in parts]] * 8
        for i, d in enumerate(self.cfg["dilation"]):
            padded = np.pad(h, ((d, d), (0, 0)))
            x = np.concatenate([padded[: -2 * d], h, padded[2 * d :]], axis=1)
            z = h + np.maximum(0, x @ w[f"mix.{i}.weight"].T + w[f"mix.{i}.bias"])
            centered = z - z.mean(axis=-1, keepdims=True)
            h = (
                centered
                / np.sqrt((centered**2).mean(axis=-1, keepdims=True) + 1e-5)
                * w[f"norm.{i}.weight"]
                + w[f"norm.{i}.bias"]
            )
        return [
            (chars, w["head.weight"][sl] @ x + w["head.bias"][sl])
            for x, (_, chars, sl) in zip(h[len(prefix) :], parts)
        ]


def direct(scores, limit=9):
    """Exact k-best for additive position scores. No seed, word list or reranker."""
    if not scores or limit < 1:
        return []
    texts, totals = [""], np.zeros(1)
    for chars, logits in scores:
        if len(chars) != len(set(chars)):
            # A polyphone can occur more than once under an initial.
            best = {}
            for c, v in zip(chars, logits):
                best[c] = max(best.get(c, -np.inf), v)
            chars, logits = "".join(best), np.array(list(best.values()))
        scores2 = totals[:, None] + logits[None, :]
        ids = np.argsort(-scores2.ravel(), kind="stable")[:limit]
        texts = [texts[i // len(chars)] + chars[i % len(chars)] for i in ids]
        totals = scores2.ravel()[ids]
    return texts


def predict(scores, first, prior):
    if not scores:
        return ""
    if prior and (
        len(first) != len(scores)
        or any(c not in tok for (tok, _), c in zip(scores, first))
    ):
        return first
    result = []
    for i, (chars, logits) in enumerate(scores):
        best = int(logits.argmax())
        if prior and logits[best] <= logits[chars.index(first[i])] + prior:
            result.append(first[i])
        else:
            result.append(chars[best])
    return "".join(result)


def rows(path, group=None):
    for line in path.read_text().splitlines():
        g, k, t, _, items = line.split("\t")
        if group is None or g == group:
            yield k, t, items.split(",")


def compute(p, records):
    return [(t, items, p.scores(k)) for k, t, items in records]


def metrics(rs, prior):
    stats = dict(
        n=len(rs), baseline=0, exact=0, recovered=0, regressed=0, top9=0, baseline9=0
    )
    for target, items, s in rs:
        predicted = predict(s, items[0], prior)
        good = items[0] == target
        hit = predicted == target
        stats["baseline"] += good
        stats["baseline9"] += target in items
        stats["exact"] += hit
        stats["recovered"] += hit and not good
        stats["regressed"] += good and not hit
        options = (
            list(dict.fromkeys([items[0], predicted, *items[1:]]))[:9]
            if prior
            else direct(s)
        )
        stats["top9"] += target in options
    return stats


def run():
    social = BASE.parent / "lccc"
    report = {}
    for model in ("context-v1", "social-v1"):
        p = Predictor(model)
        dev = compute(p, rows(social / "dev-015.tsv"))

        # Tune on development only, prefer a correct default twice as strongly as a recovery.
        def score(b):
            d = metrics(dev, b)
            return d["recovered"] - 2 * d["regressed"], b

        prior = max([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0], key=score)
        result = dict(
            prior=prior, han=len(set("".join(p.cfg["table"].values()))), groups={}
        )
        for g, source in [
            ("weibo", rows(social / "test-015.tsv")),
            ("tatoeba", rows(BASE / "test-015.tsv")),
            ("daily", rows(ROOT / "data/eval-014.tsv", "daily")),
            ("mdn", rows(ROOT / "data/eval-014.tsv", "mdn")),
        ]:
            values = compute(p, source)
            result["groups"][g] = dict(
                standalone=metrics(values, 0), combined=metrics(values, prior)
            )
            print(model, prior, g, result["groups"][g], flush=True)
        report[model] = result
    (ROOT / "results/social-eval.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    run()
