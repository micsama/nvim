"""Train the native transducer on Apple Silicon. Keep the exporter tensor layout."""
import argparse
import os
import json
import math
import time

import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
import numpy as np

from training.model.key_actions import Alphabet, OUT, RUN, START, UNKNOWN, ROOT, paired_rows

ABC = Alphabet(json.loads((OUT / "table.json").read_text()))
VOCAB = len(ABC.tokens)
LEGAL = mx.array(ABC.legal(), mx.int32)
K, H = 384, 256
SEED = 206


def initialize(kind, *, width=H, layers=4):
    # layers: text blocks for "history", encoder layers for "keys". width: text width,
    # which also sizes the fuse hidden layer and the phrase query.
    weights = {}

    def linear(name, inputs, outputs, zero=False):
        shape = (outputs, inputs)
        weights[name+".weight"] = mx.zeros(shape) if zero else mx.random.normal(shape) / math.sqrt(inputs)
        weights[name+".bias"] = mx.zeros((outputs,))

    def norm(name, width):
        weights[name+".weight"] = mx.ones((width,))
        weights[name+".bias"] = mx.zeros((width,))

    if kind == "keys":
        weights["symbols.weight"] = mx.random.normal((VOCAB, K)) * .15
        weights["pos.weight"] = mx.random.normal((97, K)) * .04
        linear("noise", 1, K, zero=True)
        for i in range(layers):
            name = f"layers.{i}."
            norm(name+"norm1", K)
            norm(name+"norm2", K)
            linear(name+"self_attn.in_proj", K, K*3)
            for suffix in ("weight", "bias"):
                weights[name+"self_attn.in_proj_"+suffix] = weights.pop(name+"self_attn.in_proj."+suffix)
            linear(name+"self_attn.out_proj", K, K)
            linear(name+"linear1", K, K*3)
            linear(name+"linear2", K*3, K)
        norm("norm", K)
        linear("out", K, VOCAB)
    elif kind == "history":
        weights["embed.weight"] = mx.random.normal((VOCAB, width)) * .2
        weights["position.weight"] = mx.random.normal((97, width)) * .025
        for i in range(layers):
            name = f"blocks.{i}."
            norm(name+"norm", width)
            linear(name+"qkv", width, width*3)
            linear(name+"proj", width, width)
            norm(name+"ff.0", width)
            linear(name+"ff.1", width, 3*width)
            linear(name+"ff.3", 3*width, width)
        norm("norm", width)
        linear("out", width, VOCAB)
    elif kind == "fuse":
        linear("0", K+width, width)
        linear("2", width, K+1, zero=True)
    elif kind == "english":
        weights["weight"] = mx.zeros((K, 5))
    elif kind == "phrases":
        linear("query", K+width, 8)
        linear("score.0", 18, 32)
        linear("score.2", 32, 1, zero=True)
    else:
        raise ValueError(kind)
    return weights


def linear(p, name, x, sep="."):
    return mx.addmm(p[name+sep+"bias"], x, p[name+sep+"weight"].T)


def norm(p, name, x):
    return mx.fast.layer_norm(x, p[name+".weight"], p[name+".bias"], 1e-5)


def attend(qkv, heads, mask):
    batch, length, width = qkv.shape
    dim = width // (3*heads)
    q, k, v = qkv.reshape(batch, length, 3, heads, dim).transpose(2, 0, 3, 1, 4)
    if length <= 8 and isinstance(mask, str):
        # MLX's short-query vector kernel has no backward pass.
        pos = mx.arange(length)
        causal = pos[:, None] >= pos[None, :]
        scores = (q @ k.swapaxes(-1, -2)) * dim**-.5
        out = mx.softmax(mx.where(causal, scores, -1e4), axis=-1) @ v
    else:
        out = mx.fast.scaled_dot_product_attention(q, k, v, scale=dim**-.5, mask=mask)
    return out.transpose(0, 2, 1, 3).reshape(batch, length, heads*dim)


def dropout(x, rate):
    if rate == 0:
        return x
    return x * mx.random.bernoulli(1-rate, x.shape) / (1-rate)


def encode(p, ids, rate, english=None):
    x = p["symbols.weight"][ids] + p["pos.weight"][:ids.shape[1]]
    x = x + p["symbols.weight"][0] + p["noise.weight"][:, 0] + p["noise.bias"]
    if english is not None:
        x = x + english
    mask = (ids != 0)[:, None, None, :]
    for i in range(sum(k.endswith("norm1.weight") for k in p)):
        name = f"layers.{i}."
        qkv = linear(p, name+"self_attn.in_proj", norm(p, name+"norm1", x), "_")
        y = linear(p, name+"self_attn.out_proj", attend(qkv, 8, mask))
        x = x + dropout(y, rate)
        y = nn.relu(linear(p, name+"linear1", norm(p, name+"norm2", x)))
        x = x + dropout(linear(p, name+"linear2", dropout(y, rate)), rate)
    return norm(p, "norm", x)


def history(p, ids, rate):
    x = p["embed.weight"][ids] + p["position.weight"][:ids.shape[1]]
    for i in range(sum(k.endswith(".qkv.weight") for k in p)):
        name = f"blocks.{i}."
        qkv = linear(p, name+"qkv", norm(p, name+"norm", x))
        x = x + linear(p, name+"proj", attend(qkv, x.shape[-1]//64, "causal"))
        y = nn.gelu(linear(p, name+"ff.1", norm(p, name+"ff.0", x)))
        x = x + dropout(linear(p, name+"ff.3", y), rate)
    return norm(p, "norm", x)


def cast(p):
    return {name: value.astype(mx.bfloat16) for name, value in p.items()}


def key_scores(weights, batch, rate):
    p = cast(weights)
    ids, pos, _, code = batch[:, :4].transpose(1, 0, 2)
    enc = encode(p, ids, rate)
    x = enc[mx.arange(len(ids))[:, None], pos]
    allowed = LEGAL[code]
    logits = mx.take_along_axis(linear(p, "out", x), mx.maximum(allowed, 0), -1)
    return mx.where(allowed >= 0, logits.astype(mx.float32), -1e6)


def key_loss(params, batch):
    # Train on the emitted actions directly. Every key is visible, all answers hidden.
    scores = key_scores(params["keys"], batch, .1)
    labels = batch[:, 4]
    active = labels >= 0
    ce = nn.losses.cross_entropy(scores, mx.maximum(labels, 0))
    return (ce*active).sum() / active.sum()


def base_rows():
    return [np.load(path, mmap_mode="r") for split in ("train", "extra")
            for path in sorted(OUT.glob(split+"-*.npy"))]


def focused_rows():
    rows = []
    for split in ("direct-data", "switch-data"):
        with np.load((RUN if split == "switch-data" else OUT) / split / "rows.npz") as parts:
            rows.extend(parts[k] for k in parts.files)
    return rows


def save(params, stage, info):
    dest = RUN / stage
    dest.mkdir(parents=True, exist_ok=True)
    weights = {group+"."+name: value for group, p in params.items() for name, value in p.items()}
    tmp = dest / "next.safetensors"
    mx.save_safetensors(str(tmp), weights)
    tmp.replace(dest / "model.safetensors")
    (dest / "training.json").write_text(json.dumps(info, indent=2))


def load(stage):
    params = {}
    path = RUN / stage / "model.safetensors"
    for key, value in mx.load(str(path if path.exists() else OUT / stage / "model.safetensors")).items():
        group, name = key.split(".", 1)
        params.setdefault(group, {})[name] = value
    return params


def train(stage, params, rows, loss, rates, epochs=1, tokens=6144, warmup=100, seed=SEED):
    rng = np.random.default_rng(seed)
    sizes = [min(2048, tokens//row.shape[-1]) for row in rows]
    per_epoch = sum(math.ceil(len(row)/n) for row, n in zip(rows, sizes))
    total = epochs*per_epoch
    print(stage, "windows/epoch", sum(map(len, rows)), "steps", total, flush=True)
    optimizers = {k: optim.AdamW(learning_rate=lr, bias_correction=True,
                                 betas=(.9, .98 if stage.startswith("mac-lm") else .999),
                                 weight_decay=0 if stage.endswith("qat") else .01)
                  for k, lr in rates.items()}
    for k, opt in optimizers.items():
        opt.init(params[k])
    states = {k: opt.state for k, opt in optimizers.items()}
    grad = mx.value_and_grad(loss)

    def step(params, states, batch, scale):
        value, grads = grad(params, batch)
        grads, magnitude = optim.clip_grad_norm(grads, 1.)
        updated = {}
        for k, opt in optimizers.items():
            opt.state = states[k]
            opt.learning_rate = scale*rates[k]
            updated[k] = opt.apply_gradients(grads[k], params[k])
        return updated, {k: opt.state for k, opt in optimizers.items()}, value, magnitude

    run = mx.compile(step, inputs=mx.random.state, outputs=mx.random.state)
    mx.eval(params, states)
    start = time.monotonic()
    step_id = 0
    for epoch in range(epochs):
        batches = []
        for row, n in zip(rows, sizes):
            order = rng.permutation(len(row))
            batches.extend((row, order[i:i+n]) for i in range(0, len(row), n))
        rng.shuffle(batches)
        running = 0.
        for row, idx in batches:
            step_id += 1
            factor = min(step_id/warmup, 1.) * (.55+.45*math.cos(math.pi*step_id/total))
            batch = mx.array(row[idx], dtype=mx.int32)
            params, states, value, magnitude = run(params, states, batch, mx.array(factor))
            mx.eval(params, states, value, magnitude)
            running += value.item()
            if step_id in (1, 10, 50) or step_id%200 == 0 or step_id == total:
                print(stage, step_id, total, round(value.item(), 5), round(magnitude.item(), 3),
                      round(time.monotonic()-start, 1), round(mx.get_peak_memory()/1e9, 2), flush=True)
            if not math.isfinite(running):
                raise ValueError("non-finite loss")
        save(params, stage, dict(stage=stage, epoch=epoch+1, steps=step_id, seed=seed,
                                mean_loss=running/per_epoch, seconds=time.monotonic()-start))
    return params


def train_keys():
    train("mac-keys", {"keys": initialize("keys", layers=8)}, base_rows(), key_loss,
          {"keys": .00065}, tokens=8192, warmup=200)


def train_switch():
    train("mac-switch", load("mac-keys"), focused_rows(), key_loss, {"keys": .00018}, tokens=8192)


def language_rows(lccc=False):
    data = ROOT / "data/corpus"

    def sources():
        for line in (data / "modern.tsv").open():
            yield line.rstrip().split("\t")[2]
        for line in (data / "script-labels.jsonl").open():
            row = json.loads(line)
            if row["split"] == "train" and "E" in row["mask"]:
                yield row["target"].lower()

    buckets = {n: [] for n in (8, 16, 24, 32, 48, 64)}
    for text in sources():
        if 2 <= len(text) <= 64:
            width = next(n for n in buckets if n >= len(text))
            ids = [ABC.ids.get(c, UNKNOWN) for c in text]
            buckets[width].append([START]+ids+[0]*(width-len(text)))
    base = [np.asarray(part, np.int16) for part in buckets.values() if part]
    if not lccc:
        return base
    folder = OUT / "causal-data"
    extra = []
    for shard in range(2):
        meta = json.loads((folder / f"train-{shard}.json").read_text())
        for name, count in meta["buckets"].items():
            part = np.load(folder / name, mmap_mode="r")
            assert len(part) == count and meta["split"] == "train"
            extra.append(part)
    return base*2 + extra


def language_loss(params, batch, weights=None):
    p = cast(params["history"])
    hidden = history(p, batch[:, :-1], .1)
    targets = batch[:, 1:]
    scores = linear(p, "out", hidden)
    loss = nn.losses.cross_entropy(scores, targets).astype(mx.float32)
    valid = targets != 0
    if weights is not None:
        valid = valid * weights[:, None]
    return (loss*valid).sum() / valid.sum()


def train_history():
    train("mac-lm", {"history": initialize("history")}, language_rows(), language_loss,
          {"history": .0012}, epochs=2, tokens=12288, warmup=180)


def train_lccc():
    train("mac-lm-lccc", load("mac-lm"), language_rows(lccc=True), language_loss,
          {"history": .00055}, tokens=12288, warmup=180)


def evidence_rows():
    from training.model import joint_lexicon, key_matches
    from training.model.key_matches import samples, CACHE, LIMIT
    from training.model.joint_lexicon import ROOT as lexicon
    # A fresh FLYTYPE_RUN regenerates switch data, so its evidence caches start empty.
    if not (CACHE / "entries.npy").exists():
        key_matches.prepare()
    if not (lexicon / "entries.npy").exists():
        joint_lexicon.prepare()
    rows = []
    for name, part in samples():
        english = np.load(CACHE / (name+".npy"), mmap_mode="r")[:, :, 2*LIMIT]
        phrases = np.load(lexicon / (name+".npy"), mmap_mode="r")
        rows.append(np.concatenate((part, english[:, None], phrases), axis=1))
    table = np.load(CACHE / "entries.npy")[:, [0, 1, 6, 7, 8]]
    table[:, :2] /= 8
    return rows, mx.array(table), mx.array(np.load(lexicon / "entries.npy"))


def phrase_scores(p, x, h, scores, items, training):
    slots = items[..., 0].astype(mx.int32)
    valid = slots != 0
    if training:
        valid = valid & mx.random.bernoulli(.85, (len(x), 1, 1))
    logp = nn.log_softmax(scores, axis=-1)
    prob = mx.maximum(mx.take_along_axis(logp, slots, -1), -16.)/4
    copy = mx.broadcast_to(mx.maximum(logp[..., :1], -16.)/4, slots.shape)
    query = mx.tanh(linear(p, "query", mx.concatenate([x, h], -1).astype(mx.float32)))
    q = mx.broadcast_to(query[..., None, :], slots.shape+(8,))
    stats = mx.concatenate([items[..., 1:], prob[..., None], copy[..., None], q], -1)
    value = linear(p, "score.2", nn.silu(linear(p, "score.0", stats)))[..., 0]
    value = mx.where(valid, 6*mx.tanh(value/6), 0.)
    # Maximum per action, including negative corrections. Padding has slot zero.
    row = mx.arange(len(x))[:, None, None]
    col = mx.arange(x.shape[1])[None, :, None]
    delta = mx.full(scores.shape, -7.).at[row, col, slots].maximum(value)
    return scores + mx.where(delta > -7., delta, 0.)


def joint_scores(params, batch, tables=None, training=True):
    keys = cast(params["keys"])
    text = cast(params["history"])
    ids, pos, prev, code, _ = batch[:, :5].transpose(1, 0, 2)
    row = mx.arange(len(ids))[:, None]
    offset = mx.arange(ids.shape[1])[None, :]
    left = pos[:, :1]-1
    # At left+i the input is the preceding output, or the last committed character.
    prefix = mx.concatenate([mx.full((len(ids), 1), START), ids[:, :-1]], axis=1)
    hist = mx.where(offset <= left, prefix, prev[row, mx.maximum(offset-left, 0)])
    rate = .1 if training else 0.
    english = None
    if tables is not None:
        features = tables[0][batch[:, 5]]
        if training:
            features = features * mx.random.bernoulli(.75, (len(ids), 1, 1))
        english = (features @ params["english"]["weight"].T).astype(mx.bfloat16)
    x = encode(keys, ids, rate, english)[row, pos]
    index = mx.minimum(left+offset, ids.shape[1]-1)
    h = history(text, hist, rate)[row, index]
    fuse = cast(params["fuse"])
    hidden = nn.silu(linear(fuse, "0", mx.concatenate([x, h], -1)))
    delta = linear(fuse, "2", hidden)
    allowed = LEGAL[code]
    actions = mx.maximum(allowed, 0)
    tokens = mx.concatenate([ids[row, pos][..., None], actions[..., 1:]], axis=-1)
    key_out = mx.take_along_axis(linear(keys, "out", x+delta[..., :K]), actions, -1)
    text_out = mx.take_along_axis(linear(text, "out", h), tokens, -1)
    scores = key_out.astype(mx.float32) + mx.sigmoid(delta[..., K:]-1.5)*text_out.astype(mx.float32)
    scores = mx.where(allowed >= 0, scores, -1e6)
    if "phrases" in params:
        items = tables[1][batch[:, 6:].transpose(0, 2, 1)]
        scores = phrase_scores(params["phrases"], x, h, scores, items, training)
    return scores


def fake_int4(value):
    if value.ndim != 2 or value.size < 65536 or value.shape[1] % 64:
        return value
    blocks = value.reshape(-1, 64)
    scale = (mx.abs(blocks).max(axis=1, keepdims=True)/7).astype(mx.float16).astype(mx.float32)
    scale = mx.where(scale == 0, 1., scale)
    rounded = mx.clip(mx.round(blocks/scale), -7, 7)*scale
    return value + mx.stop_gradient(rounded.reshape(value.shape)-value)


def objective(tables=None, teacher=None):
    def loss(params, batch):
        if teacher is not None:
            params = {k: {n: fake_int4(v) for n, v in p.items()} for k, p in params.items()}
        scores = joint_scores(params, batch, tables, training=teacher is None)
        labels = batch[:, 4]
        ce = nn.losses.cross_entropy(scores, mx.maximum(labels, 0))
        if teacher is not None:
            soft = joint_scores(teacher, batch, tables, training=False)
            logp = nn.log_softmax(scores/1.5, axis=-1)
            distill = -(mx.softmax(soft/1.5, axis=-1)*logp).sum(-1)
            ce = .2*ce + .8*1.5**2*distill
        valid = labels >= 0
        return (ce*valid).sum() / valid.sum()
    return loss


def train_joint():
    # FLYTYPE_HISTORY picks the text model the fuse layer is trained against.
    history = os.environ.get("FLYTYPE_HISTORY", "mac-lm-lccc")
    params = {**load("mac-switch"), **load(history)}
    params["fuse"] = initialize("fuse", width=params["history"]["embed.weight"].shape[1])
    rows = list(paired_rows(ABC, focused_rows()+base_rows()))
    train("mac-joint", params, rows, objective(),
          {"keys": .000095, "history": .00014, "fuse": .001}, tokens=6144)


def train_phrases():
    rows, english, phrases = evidence_rows()
    tables = (english, phrases)
    params = load("mac-joint")
    params["english"] = initialize("english")
    params = train("transduce-adapt-lccc", params, rows, objective(tables),
                   {"keys": .000016, "history": .000025, "fuse": .0001, "english": .003})
    params["phrases"] = initialize("phrases", width=params["history"]["embed.weight"].shape[1])
    train("transduce-phrases-lccc", params, rows, objective(tables),
          {"keys": .000003, "history": .000005, "fuse": .000025, "english": .0001, "phrases": .008})


def train_qat():
    rows, english, phrases = evidence_rows()
    teacher = load("transduce-phrases-lccc")
    # Compiled updates must not share an input array with the frozen teacher.
    student = load("transduce-phrases-lccc")
    train("transduce-phrases-lccc-qat", student, rows, objective((english, phrases), teacher),
          {k: .000015 for k in teacher}, warmup=40)


if __name__ == "__main__":
    mx.set_cache_limit(512 * 1024**2)
    mx.set_memory_limit(5 * 1024**3)
    stages = {"keys": train_keys, "switch": train_switch, "history": train_history,
              "lccc": train_lccc, "joint": train_joint,
              "phrases": train_phrases, "qat": train_qat}
    parser = argparse.ArgumentParser()
    parser.add_argument("stages", choices=stages, nargs="+")
    for stage in parser.parse_args().stages:
        mx.random.seed(SEED)
        stages[stage]()
        mx.clear_cache()
