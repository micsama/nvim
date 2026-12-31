"""Score whole terms along legal character paths, using no personal data."""

import math

import mlx.core as mx
import mlx.nn as nn
import numpy as np

from training.corpus.context_windows import CACHE, CONTRAST
from training.model import train_joint_mlx as m
from training.model.joint_lexicon import PUBLIC_LIMIT


def initialize():
    p = {}
    for name, inputs, outputs in (
        ("query", 768, 24),
        ("word", 384, 16),
        ("hidden", 29, 48),
        ("out", 48, 4),
    ):
        scale = 0.01 if name == "out" else math.sqrt(1 / inputs)
        p[name + ".weight"] = mx.random.normal((outputs, inputs)) * scale
        p[name + ".bias"] = mx.zeros(outputs)
    return p


def read_words(p, x, h, embeddings, words, scalar, key, text, rate):
    """Shared by all positions. Leading dimensions can include time or just batch."""
    query = mx.tanh(m.linear(p, "query", mx.concatenate([x, h], -1).astype(mx.float32)))
    # Gather frozen inputs first. Gathering projected words instead scatters
    # gradients into repeated rows, with an unstable reduction order on Metal.
    projected = mx.tanh(m.linear(p, "word", 5 * embeddings[words].astype(mx.float32)))
    affinity = (projected * query[..., None, None, :16]).sum(-1) / 4
    signals = [mx.where(words > 0, value, 0.0) for value in (key, text, affinity)]
    shared = mx.broadcast_to(query[..., None, 16:], words.shape[:-1] + (8,))
    inputs = mx.concatenate([scalar, *signals, shared], -1)
    return m.linear(p, "out", m.dropout(nn.silu(m.linear(p, "hidden", inputs)), rate))


def personal_objective(scores, selected, z, strength, frequency, label):
    """Preserve alternate readings while learning from repeated corrections."""
    logit = mx.maximum(mx.where(selected, scores, -1e4).max(-1), -15) - mx.logsumexp(
        mx.where(selected, -1e4, scores), axis=-1
    )
    prior = mx.stop_gradient(logit[:, None])
    # PersonalLexicon stores 1.05*log2(1+count), capped at 3.2. The first
    # unit saturates after one full selection. Repeats have their own slope.
    bonus = mx.minimum(1.0, strength * (3.2 / 1.05)) * nn.softplus(z[:, 2:3]) + strength * nn.softplus(
        z[:, 3:4]
    )
    value = prior + mx.minimum(bonus, 12.0)
    # Simulations mix confirmed and conflicting spells. A repeated correction
    # of a word absent from the public list gets more positive training mass.
    evidence = mx.where(frequency > 0, 1.0, 4.0) * (1.0 + 3.0 * strength)
    y = (label * evidence + mx.sigmoid(prior)) / (1.0 + evidence)
    repeat = mx.where(frequency == 0, 0.28 * strength**2, 0.0)
    weight = 1 + (0.29 + 0.24 * strength + repeat) * (2 * label - 1)
    return weight * (nn.softplus(value) - y * value)


def load(root, name):
    return np.load(root / f"{name}.npy", mmap_mode="r")


def joined(name, original=CACHE, extra=CONTRAST):
    """A positive path reference is one plus an absolute public term index."""
    a, b = mx.array(load(original, name)), mx.array(load(extra, name))
    if name == "paths":
        b = mx.where(b > 0, b + len(a) * PUBLIC_LIMIT, 0)
    table = mx.concatenate([a, b], 0)
    mx.eval(table)
    return table


def train():
    folder = m.RUN / "bare"
    data = {
        name: joined(name, folder, m.RUN / "contrast")
        for name in ("x", "h", "token", "base", "teacher", "meta")
    }
    assert np.array_equal(load(CACHE, "meta")[:, :7], load(folder, "meta")[:, :7])
    master = m.load(m.RUN / "transduce-phrases-context-joint-qat")
    heads = [
        m.fake_int4(master[group][name]).astype(mx.float16)
        for group, name in (
            ("keys", "out.weight"),
            ("keys", "out.bias"),
            ("history", "out.weight"),
            ("history", "out.bias"),
            ("history", "embed.weight"),
        )
    ]
    key, kb, text, tb, embed = heads
    terms = joined("term_ids").reshape(-1, 4)
    info = joined("term_info").reshape(-1, 5)
    marked = load(CACHE, "memory_ids")
    memory, meta = mx.array(marked), mx.array(load(CACHE, "memory_info"))
    paths = joined("paths")
    mx.eval(data, heads, terms, info, memory, meta, paths)
    del master
    primary = load(CACHE, "paths")
    public = np.concatenate(
        [np.nonzero(primary[:, 0])[0], len(primary) + np.nonzero(load(CONTRAST, "paths")[:, 0])[0]]
    )
    # One row per public decision, plus independent exposures to a simulated
    # personal term in a second view of that same decision.
    rows = np.concatenate(
        [
            np.stack([public, -np.ones_like(public)], 1),
            np.stack([marked[:, 0] + marked[:, 1], np.arange(len(marked))], 1),
        ]
    )
    chars = mx.arange(4)

    def loss(params, batch):
        i = batch[:, 0]
        personal = batch[:, 1:2] >= 0
        row = mx.maximum(batch[:, 1:2], 0)
        extra = memory[row]
        strength, mf, mr, ml, mh, me, label = meta[row].transpose(2, 0, 1)
        refs = paths[i] - 1
        valid = refs >= 0
        start = mx.where(valid, refs // PUBLIC_LIMIT, i[:, None])
        ref = mx.maximum(refs, 0)

        def extend(value, last):
            return mx.concatenate([value, last], 1)

        first = extend(start, extra[:, :, 0])
        step = extend(i[:, None] - start, extra[:, :, 1])
        words = extend(terms[ref].astype(mx.int32), extra[:, :, 2:])
        freq, relative, end, target, length = info[ref].astype(mx.float32).transpose(2, 0, 1)
        half = end * data["meta"][i, 4:5]
        base = data["base"][i].astype(mx.float32)
        token = data["token"][i]
        current = mx.take_along_axis(words, step[..., None], axis=-1)
        align = (current == token[:, None]) & extend(valid, personal)[..., None]
        initial = mx.maximum(mx.where(align, base[:, None], -1e4).max(-1), -12)
        rival = mx.maximum(mx.where(align, -1e4, base[:, None]).max(-1), -12)
        idx = data["meta"][first]
        scalar = mx.stack(
            [
                extend(freq, mf),
                extend(relative, mr),
                extend(length / 4, ml),
                extend(end, me),
                extend(half, mh),
                initial / 4,
                idx[:, :, 1] == 0,
                step / 3,
                rival / 4,
            ],
            -1,
        )
        x, h = data["x"][i], data["h"][i]
        local = data["x"][first[..., None] + mx.minimum(chars, idx[:, :, 2:3])]
        k = ((key[words] * local).sum(-1) + kb[words]).astype(mx.float32) / 5
        lm = ((text[words] * h[:, None, None, :]).sum(-1) + tb[words]).astype(mx.float32) / 5
        z = read_words(params["paths"], x, h, embed, words, scalar, k, lm, 0.08)

        # Same-slot matches compete. A shared initial never earns extra votes
        # merely because the dictionary contains more entries starting with it.
        change = 5 * mx.tanh(z[:, :-1, 0] / 5)
        delta = mx.where(align[:, :-1], change[..., None], -9.0).max(1)
        scores = base + mx.where(delta > -9.0, delta, 0.0)
        prior = data["teacher"][i].astype(mx.float32)
        logp = nn.log_softmax(mx.where(token > 0, scores, -1e4), -1)
        nll = -mx.take_along_axis(logp, data["meta"][i, 7:8], axis=-1)[:, 0]
        teacher = -(mx.softmax(prior, axis=-1) * nn.log_softmax(scores, -1)).sum(-1)
        # The auxiliary target checks the entire term, even at its first action.
        aux = nn.softplus(z[:, :-1, 1]) - target * z[:, :-1, 1]
        regular = 0.8 * nll + 0.2 * teacher + 0.18 * (aux * valid).sum(-1) / mx.maximum(valid.sum(-1), 1)
        learned = personal_objective(scores, align[:, -1], z[:, -1], strength, mf, label)
        return mx.where(personal, learned, regular[:, None]).mean()

    m.train(
        "paths",
        {"paths": initialize()},
        [rows.astype(np.int32)],
        loss,
        {"paths": 0.0032},
        tokens=640,
        warmup=100,
    )
