"""Paired continuation experiments on a common encoder and syllable table."""
import argparse
import json
import time
from pathlib import Path

import mlx.core as mx
import mlx.optimizers as optim
from mlx.utils import tree_flatten, tree_map
import numpy as np

from general import train
from general.lattice import K, RANK, CONTEXT_WEIGHT
from general.lccc import BASE, DIR
from general.windows import Windows, word_breaker

PRIVATE = BASE.parent
OLD = PRIVATE / "scale-data/modern.npy"
EDGES = PRIVATE / "lattice-half/edges.npz"
BATCH = 128  # source spans, before pairing


def windows(cfg):
    table = cfg["table"]
    allowed = np.full((len(table), max(map(len, table.values()))), -1, np.int32)
    offset = 0
    for i, chars in enumerate(table.values()):
        allowed[i, :len(chars)] = offset + np.arange(len(chars))
        offset += len(chars)
    allowed[0, 0] = 0
    return Windows(cfg, allowed)


def sources(mode, count):
    tags = OLD.with_name("modern-lccc.npy")
    if not OLD.exists() or (mode == "matched" and not tags.exists()):
        indices = []
        rows, _, _, cfg = train.dataset(social=True, cursor=True, expanded="modern-pairs",
                                         lccc_indices=indices)
        assert list(cfg["table"].items()) == list(json.loads((BASE/"config.json").read_text())["table"].items())
        np.save(OLD, rows.astype(np.int16))
        mask = np.zeros(len(rows), bool)
        mask[indices] = True
        np.save(tags, mask)
    old = np.load(OLD, mmap_mode="r")
    rng = np.random.default_rng(173)
    if mode == "full":
        blocks = [old] + [np.load(DIR/f"extra-{i}.npy", mmap_mode="r") for i in range(2)]
        combined = np.concatenate(blocks)
        return combined, rng.permutation(len(combined))
    order = rng.choice(len(old), count, replace=False)
    rows = old[order]
    if mode in ("mix", "matched"):
        # Same number of steps, source lengths and targets as the old-data control.
        # Alternate replacements between shards. No replacement within a shard.
        lengths = (rows[:, 0] > 0).sum(1)
        selected = np.load(tags)[order] if mode == "matched" else None
        for i in range(2):
            extra = np.load(DIR/f"extra-{i}.npy", mmap_mode="r")
            sizes = (extra[:, 0] > 0).sum(1)
            replaced = 0
            for n in range(3, 25):
                if selected is None:
                    dst = np.flatnonzero(lengths == n)[2*i::4]
                else:
                    dst = np.flatnonzero((lengths == n) & selected)[i::2]
                src = np.flatnonzero(sizes == n)
                rows[dst] = extra[rng.choice(src, len(dst), replace=False)]
                replaced += len(dst)
            print("shard", i, "replacements", replaced)
    return rows, np.arange(count)


def batches(data, order, w):
    segment = word_breaker(DIR.parent / "sources/jieba/jieba-dict.txt")
    rng = np.random.default_rng(17)
    for start in range(0, len(order), 65536):
        rows = data[order[start:start+65536]]
        batch = w.sliding(rows, rng, 8, segment=segment, paired=True)
        # Partial labels from sliding are absolute reading IDs. Full labels are local.
        x, y = batch[:, 0], batch[:, 1]
        partial = (x >= w.n) & (y >= 0)
        y[partial] -= w.mask.argmax(1)[x[partial]-w.n]
        # Bucket by source length so the matched control has identical updates.
        lengths = (rows[:, 0] != 0).sum(1)
        groups = []
        lo = 0
        for hi in (4, 8, 12, 16, 24):
            idx = np.flatnonzero((lengths > lo) & (lengths <= hi))
            groups.extend((idx[i:i+BATCH], hi) for i in range(0, len(idx), BATCH))
            lo = hi
        rng.shuffle(groups)
        for idx, hi in groups:
            yield batch.reshape(-1, 2, 2, 24)[idx, :, :, :hi].reshape(-1, 2, hi)


def chain_loss(unary, edges, valid):
    """NLL on the retained readings. Column zero holds the observed reading."""
    alpha = unary[:, 0]
    for i in range(1, unary.shape[1]):
        update = unary[:, i] + mx.logsumexp(alpha[:, :, None] + edges[:, i-1], axis=1)
        # A known Han prefix and right padding incur neither emissions nor transitions.
        step = mx.where(valid[:, i-1, None], update, unary[:, i])
        alpha = mx.where(valid[:, i, None], step, alpha)
    gold = (unary[:, :, 0] * valid).sum(1)
    gold += (edges[:, :, 0, 0] * (valid[:, :-1] & valid[:, 1:])).sum(1)
    return (mx.logsumexp(alpha, axis=1) - gold).sum() / valid.sum()


def encoder(cfg, deepen, source=BASE):
    train.D = cfg["width"]
    size = len(cfg["table"]) + len(cfg["initials"]) + len(cfg["context_chars"])
    model = train.ContextEncoder(size, cfg)
    model.load_weights(str(source/"encoder.safetensors"))
    model.set_dtype(mx.float32)
    if deepen:
        # Two pre-norm residual layers begin as identities, preserving every logit.
        from mlx.nn import TransformerEncoderLayer
        t = cfg["transformer"]
        for _ in range(2):
            layer = TransformerEncoderLayer(t["width"], t["heads"], t["ffn"])
            layer.attention.out_proj.weight *= 0
            layer.linear2.weight *= 0
            layer.linear2.bias *= 0
            model.blocks.layers.append(layer)
            t["layers"] += 1
    return model


def run(output, mode, objective, count, deepen, source, take=None):
    cfg = json.loads((BASE/"config.json").read_text())
    if source != BASE:
        assert (source/"config.json").read_bytes() == (BASE/"config.json").read_bytes()
    w = windows(cfg)
    allowed = mx.array(w.lattice_choices())
    mx.random.seed(17)
    model = encoder(cfg, deepen, source)
    with np.load(EDGES) as f:
        factors = {k: mx.array(f[k]) for k in f.files}
    params, opts = {}, {}
    if objective != "edges":
        params["model"] = model.parameters()
        opts["model"] = optim.AdamW(learning_rate=2e-5)
    if objective != "chars":
        params["edges"] = factors
        opts["edges"] = optim.AdamW(learning_rate=1e-4)
    for key, opt in opts.items():
        opt.init(params[key])
    state = {k: o.state for k, o in opts.items()}
    frozen = model.parameters()
    mx.random.seed(37)

    def loss(p, b):
        model.update(tree_map(lambda v: v.astype(mx.bfloat16), p.get("model", frozen)))
        x, y = b[:, 0], b[:, 1]
        valid = y >= 0
        h = model.states(x, .15)
        choices = allowed[mx.where(valid, x, 0)]
        logits = mx.take_along_axis(model.head(h), mx.maximum(choices, 0), axis=2)
        scores = mx.where(choices >= 0, logits, -1e4).astype(mx.float32)
        label = mx.maximum(y, 0)
        ce = train.nn.losses.cross_entropy(scores, label)
        ce = (ce * valid).sum() / valid.sum()
        if objective == "chars":
            return ce
        # The selected indices are discrete. Gradients flow through the selected
        # logits, the shared hidden states, and the learned pair potentials.
        costs = mx.where(mx.arange(choices.shape[2]) == label[:, :, None], -1e5, -scores)
        order = mx.argsort(mx.stop_gradient(costs), axis=2)[:, :, :K]
        ids = mx.maximum(mx.take_along_axis(choices, order, axis=2), 0)
        unary = mx.take_along_axis(scores, order, axis=2)
        f = p["edges"]
        h = h.astype(mx.float32)
        gate = 1 + mx.tanh(h[:, :-1] @ f["before"] + h[:, 1:] @ f["after"])
        edges = (f["left"][ids[:, :-1]] * gate[:, :, None]) @ f["right"][ids[:, 1:]].swapaxes(-1, -2)
        nll = chain_loss(unary, edges, valid)
        return nll if objective == "edges" else .75*nll + .25*ce

    grad = mx.value_and_grad(loss)

    def step(p, s, b):
        val, g = grad(p, b)
        updated = {}
        for k, opt in opts.items():
            opt.state = s[k]
            updated[k] = opt.apply_gradients(g[k], p[k])
        return updated, {k: o.state for k, o in opts.items()}, val

    step = mx.compile(step, inputs=mx.random.state, outputs=mx.random.state)
    data, order = sources(mode, count)
    if take is not None:
        order = order[:take]
    output.mkdir(parents=True, exist_ok=False)
    info = dict(source=mode, warm_start=source.name, rows=len(order), objective=objective, layers=cfg["transformer"]["layers"],
                encoder_params=sum(v.size for _, v in tree_flatten(model.parameters())),
                edge_params=sum(v.size for v in factors.values()))
    print(info, flush=True)
    start = time.perf_counter()
    seen = chars = 0
    for i, b in enumerate(batches(data, order, w), 1):
        params, state, value = step(params, state, mx.array(b))
        mx.eval(params, state, value)
        seen += len(b)
        chars += int((b[:, 1] >= 0).sum())
        if i == 1 or i % 250 == 0:
            print(i, seen, chars, round(value.item(), 5), round(time.perf_counter()-start, 1), flush=True)
        if not np.isfinite(value.item()):
            raise ValueError("non-finite loss")
    assert seen == 2*len(order)
    info.update(inputs=seen, targets=chars, steps=i, seconds=time.perf_counter()-start)
    print(info, flush=True)
    (output/"training.json").write_text(json.dumps(info, indent=2))
    (output/"config.json").write_text(json.dumps(cfg, ensure_ascii=False))
    mx.save_safetensors(str(output/"encoder.safetensors"),
                        {k: v.astype(mx.float16) for k, v in tree_flatten(params.get("model", frozen))})
    decoder = output / "decoder"
    decoder.mkdir()
    np.savez(decoder/"edges.npz", **{k: np.array(v) for k, v in params.get("edges", factors).items()})
    (decoder/"config.json").write_text(json.dumps(dict(base=output.name, k=K, rank=RANK,
                                                     contextWeight=CONTEXT_WEIGHT, variant=objective)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--data", choices=["old", "mix", "matched", "full"], required=True)
    parser.add_argument("--objective", choices=["chars", "edges", "joint"], required=True)
    parser.add_argument("--after", type=Path, default=BASE,
                        help="Freeze this character model for the second stage of separate training")
    parser.add_argument("--rows", type=int, default=262144)
    parser.add_argument("--take", type=int, help="Train only on the first N sampled rows for a nested comparison")
    parser.add_argument("--deepen", action="store_true")
    args = parser.parse_args()
    if args.after != BASE and args.objective != "edges":
        parser.error("--after is for the CRF stage only")
    run(args.output, args.data, args.objective, args.rows, args.deepen, args.after, args.take)
