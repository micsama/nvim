"""Paired dev experiment. No test inputs, no writes to deployed weights."""

import json
from itertools import product
import numpy as np
import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
from mlx.utils import tree_map
from general.train import Encoder, dataset, ROOT
from general.windows import Windows


def rival_gap(scores, gold, valid):
    # With additive sequence scores, change all positions that improve
    # the sentence. If none improve, make the single cheapest change.
    truth = mx.take_along_axis(scores, gold[..., None], axis=-1)[..., 0]
    alternatives = mx.arange(scores.shape[-1]) != gold[..., None]
    wrong = mx.max(mx.where(alternatives, scores, -1e4), axis=-1)
    gaps = mx.where(valid, wrong - truth, -1e4)
    best = gaps.max(axis=1)
    return mx.where(best > 0, mx.maximum(gaps, 0).sum(axis=1), best)


def verify():
    rng = np.random.default_rng(61)
    scores = rng.normal(size=(32, 4, 3)).astype(np.float32)
    truth = rng.integers(3, size=(32, 4), dtype=np.int32)
    targets = []
    for row, g in zip(scores, truth):
        vals = [
            sum(row[i, k] - row[i, g[i]] for i, k in enumerate(seq))
            for seq in product(range(3), repeat=4)
            if tuple(g) != seq
        ]
        targets.append(max(vals))
    got = rival_gap(mx.array(scores), mx.array(truth), mx.array(truth >= 0))
    np.testing.assert_allclose(np.array(got), targets, atol=1e-5)


def main():
    verify()
    train, dev, allowed, cfg = dataset(social=True, cursor=True)
    windows = Windows(cfg, np.array(allowed))
    rng = np.random.default_rng(321)

    def sample(raw):
        # Complete final syllables only. The partial-key head is held out here.
        data = windows.sample(raw, rng)
        partial = (data[:, 0] >= windows.n) & (data[:, 1] >= 0)
        data[:, 0][partial] = raw[:, 0][partial]
        data[:, 1][partial] = raw[:, 1][partial]
        return data

    chunks = sample(dev)
    train = sample(train[rng.choice(len(train), 65536, replace=False)])
    model = Encoder(
        windows.n + len(windows.initials) + len(windows.chars), cfg["nclasses"]
    )
    model.load_weights(str(ROOT / "checkpoints/cursor-v2/encoder.safetensors"))
    frozen = tree_map(lambda w: w.astype(mx.float32), model.parameters())

    def scores(p, b, drop):
        model.update(tree_map(lambda w: w.astype(mx.bfloat16), p))
        x, y = b[:, 0], b[:, 1]
        keep = allowed[mx.where(x < windows.n, x, 0)]
        logits = mx.take_along_axis(model(x, drop), mx.maximum(keep, 0), axis=-1)
        return mx.where(keep < 0, -1e4, logits).astype(mx.float32), y

    def correct(p, data):
        def batch(d):
            z, y = scores(p, mx.array(d), 0)
            return np.array(mx.all((z.argmax(-1) == y) | (y < 0), axis=1))

        return np.concatenate(
            [batch(data[i : i + 128]) for i in range(0, len(data), 128)]
        )

    def fit(weight):
        mx.random.seed(98)
        p = tree_map(lambda w: w, frozen)
        opt = optim.AdamW(learning_rate=0.0001)
        opt.init(p)

        def loss(p, b):
            z, y = scores(p, b, 0.15)
            gold = mx.maximum(y, 0)
            valid = y >= 0
            ce = (nn.losses.cross_entropy(z, gold) * valid).sum() / valid.sum()
            if not weight:
                return ce
            gap = rival_gap(z, gold, valid)
            return ce + weight * mx.logaddexp(gap, 0).mean()

        grad = mx.value_and_grad(loss)

        def step(p, state, b):
            opt.state = state
            _, g = grad(p, b)
            return opt.apply_gradients(g, p), opt.state

        step = mx.compile(step, inputs=mx.random.state, outputs=mx.random.state)
        state = opt.state
        for i in range(0, len(train), 128):
            p, state = step(p, state, mx.array(train[i : i + 128]))
            mx.eval(p, state)
        return p

    report = dict(seed=321, train_rows=len(train), ranking_weight=0.1)
    control, ranking = fit(0), fit(0.1)
    for name, data in [("full_dev", dev), ("window_dev", chunks)]:
        base, a, b = [correct(p, data) for p in (frozen, control, ranking)]
        report[name] = dict(
            n=len(data),
            original=int(base.sum()),
            ce=int(a.sum()),
            ce_and_ranking=int(b.sum()),
            fixed_vs_ce=int((b & ~a).sum()),
            broken_vs_ce=int((a & ~b).sum()),
        )
    print(report)
    (ROOT / "results/cursor-objective.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
