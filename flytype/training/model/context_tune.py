"""Train on real commit points while retaining W2's copy and alternate paths."""

import argparse
import json
import shutil
import time

import mlx.core as mx
import mlx.nn as nn
import numpy as np

from training.corpus.context_windows import BASE, CACHE, CONTRAST
from training.model import train_joint_mlx as m
from training.model.refine_mlx import quantized

W2 = BASE / "transduce-phrases-w2-cuda-qat"
STAGE = "transduce-phrases-context-joint-qat"
TOP = 24
WIDTH = 384


def buckets(folder=CACHE):
    for path in sorted(folder.glob("rows-*.npy"), key=lambda p: int(p.stem.split("-")[-1])):
        yield np.load(path, mmap_mode="r")


def tables(folder=CACHE):
    return tuple(mx.array(np.load(folder / f"{name}.npy")) for name in ("english", "phrases"))


def extract(bare, folder=CACHE):
    """First cache W2 targets. After tuning, cache states before the word layer."""
    start = time.monotonic()
    dest = m.RUN / ("contrast" if folder == CONTRAST else "bare") if bare else folder
    dest.mkdir(parents=True, exist_ok=True)
    source = m.RUN / STAGE if bare else W2
    model = {k: quantized(v) for k, v in m.load(source).items()}
    phrase = model.pop("phrases") if bare else None
    hints = tables(folder)
    parts = list(buckets(folder))
    n = sum(int((r[:, 4] >= 0).sum()) for r in parts)
    arrays = dict(base=(TOP, np.float16), meta=(8, np.int32))
    if bare:
        arrays.update(
            x=(WIDTH, np.float16), h=(WIDTH, np.float16), token=(TOP, np.int16), teacher=(TOP, np.float16)
        )
    else:
        arrays["slots"] = (TOP, np.int16)
    dests = {
        name: np.lib.format.open_memmap(dest / f"{name}.npy", mode="w+", dtype=dtype, shape=(n, width))
        for name, (width, dtype) in arrays.items()
    }

    @mx.compile
    def step(batch):
        limit = batch.shape[-1] // 2
        scores, x, h, allowed = m.joint_scores(
            model, batch, hints, training=False, return_states=True, actions_limit=limit
        )
        teacher = scores
        if bare:
            items = hints[1][batch[:, 6:, :limit].transpose(0, 2, 1)]
            teacher = m.phrase_scores(phrase, x, h, scores, items, False)
        # This shortlist only reduces the training cache. Always keep the
        # target. Native search considers the full legal action set.
        top = mx.argsort(-teacher, axis=-1)[..., :TOP]
        gold = mx.maximum(batch[:, 4, :limit], 0)
        chosen = mx.where(
            (top == gold[..., None]).any(-1, keepdims=True),
            top,
            mx.concatenate([top[..., :-1], gold[..., None]], -1),
        )
        label = mx.argmax((chosen == gold[..., None]).astype(mx.int32), -1)

        def logp(values):
            result = mx.take_along_axis(nn.log_softmax(values, -1), chosen, -1)
            return mx.maximum(result, -1e4).astype(mx.float16)

        result = dict(base=logp(scores))
        if bare:
            result.update(
                x=x.astype(mx.float16),
                h=h.astype(mx.float16),
                token=mx.take_along_axis(allowed, chosen, -1).astype(mx.int16),
                teacher=logp(teacher),
            )
        else:
            result["slots"] = chosen.astype(mx.int16)
        return result, label

    cursor = 0
    for rows in parts:
        width = rows.shape[-1]
        ids = np.load(folder / f"lines-{width}.npy")
        size = 4096 // width
        for i in range(0, len(rows), size):
            batch = rows[i : i + size]
            row, col = np.nonzero(batch[:, 4] >= 0)
            assert col.max() < width // 2
            output, label = step(mx.array(batch))
            mx.eval(output, label)
            end = cursor + len(row)
            for name, tensor in output.items():
                dests[name][cursor:end] = np.asarray(tensor)[row, col]
            counts = (batch[:, 4] >= 0).sum(1)
            left = batch[:, 1, 0] - 1
            lengths = (batch[:, 0] != 0).sum(1) - left - 1
            # Source line, position, remaining actions, context length, half
            # code, reading table, target slot and index in the cached shortlist.
            dests["meta"][cursor:end] = np.stack(
                [
                    ids[i + row],
                    col,
                    counts[row] - col - 1,
                    left[row],
                    lengths[row] % 2,
                    batch[row, 3, col],
                    batch[row, 4, col],
                    np.asarray(label)[row, col],
                ],
                1,
            )
            cursor = end
        print(
            "width", width, "actions", cursor, n, "seconds", round(time.monotonic() - start, 1), flush=True
        )
    assert cursor == n
    for value in dests.values():
        value.flush()
    if bare:
        from training.corpus.word_paths import match_prefixes

        match_prefixes(folder, dests["meta"])


def aligned_rows():
    """Give each padded training row indices into the flat action cache."""
    cursor = 0
    parts = []
    for rows in buckets():
        width = rows.shape[-1]
        counts = (rows[:, 4] >= 0).sum(-1)
        assert counts.max() <= width // 2
        index = np.arange(width)[None, :]
        starts = cursor + np.cumsum(counts) - counts
        at = np.where(index < counts[:, None], starts[:, None] + index, 0).astype(np.int32)
        parts.append(np.concatenate([rows, at[:, None, :]], 1))
        cursor += counts.sum()
    slots = np.load(CACHE / "slots.npy", mmap_mode="r")
    meta = np.load(CACHE / "meta.npy", mmap_mode="r")
    assert cursor == len(meta)
    assert np.array_equal(slots[np.arange(cursor), meta[:, 7]], meta[:, 6])
    logp = np.load(CACHE / "base.npy", mmap_mode="r")
    return parts, mx.array(slots), mx.array(logp)


def tune():
    rows, slots, top = aligned_rows()
    original = m.load(W2)
    frozen = {k: quantized(v) for k, v in m.load(W2).items()}
    hints = tables()
    layers = {"keys": ("layers.2.", "layers.3."), "history": ("blocks.4.", "blocks.5."), "fuse": ("",)}
    params = {
        k: {n: v for n, v in original[k].items() if n.startswith(prefix)} for k, prefix in layers.items()
    }

    def objective(params, batch):
        model = frozen.copy()
        for group, weights in params.items():
            model[group] = {**frozen[group], **{n: m.fake_int4(v) for n, v in weights.items()}}
        length = batch.shape[-1] // 2
        scores = m.joint_scores(model, batch[:, :-1], hints, training=False, actions_limit=length)
        labels = batch[:, 4, :length]
        valid = labels >= 0
        at = batch[:, -1, :length]
        teacher = mx.softmax(top[at].astype(mx.float32), axis=-1)
        predicted = nn.log_softmax(scores, axis=-1)
        # These windows are all Chinese. Supervise Han choices conditionally
        # and preserve W2's entire distribution (including copying) separately.
        target = mx.take_along_axis(scores, mx.maximum(labels[..., None], 0), -1)[..., 0]
        ce = mx.logsumexp(scores[..., 1:], axis=-1) - target
        anchor = -(teacher * mx.take_along_axis(predicted, slots[at], -1)).sum(-1)
        return mx.where(valid, 0.62 * ce + 0.38 * anchor, 0.0).sum() / valid.sum()

    fitted = m.train(
        "context-joint-qat",
        params,
        rows,
        objective,
        {"keys": 0.000008, "history": 0.000012, "fuse": 0.000035},
        tokens=4096,
        warmup=75,
    )
    for group, delta in fitted.items():
        original[group].update(delta)
    m.save(original, STAGE, dict(base=W2.name, seed=m.SEED, windows=sum(map(len, rows))))


def paired_loss(model, packed, english, batch):
    """Compare both complete answers under each context, before the word layer."""
    # Per pair the order is cA-A, cA-B, cB-A, cB-B. Each has its own
    # autoregressive history. A shared preference for A cancels in the gap.
    paths = batch.reshape(-1, 6, 16)
    scores = m.joint_scores(model, paths, english, training=False, actions_limit=3)
    labels = paths[:, 4, :3]
    logp = nn.log_softmax(scores, -1)
    nll = -mx.take_along_axis(logp, mx.maximum(0, labels)[..., None], -1)[..., 0]
    cost = mx.where(labels >= 0, nll, 0.0).sum(-1).reshape(len(batch), 4)
    gap = cost[:, 1] + cost[:, 2] - cost[:, 0] - cost[:, 3]

    # Only the two observed inputs receive ordinary supervised and teacher
    # losses. The swapped paths participate exclusively in the contrast.
    real = paths.reshape(len(batch), 4, 6, 16)[:, ::3].reshape(-1, 6, 16)
    reference = m.joint_scores(packed, real, english, training=False, actions_limit=3)
    pred = logp.reshape(len(batch), 4, 3, -1)[:, ::3].reshape(reference.shape)
    prior = -(mx.softmax(reference, -1) * pred).sum(-1)
    mask = real[:, 4, :3] >= 0
    return (
        0.08 * nn.softplus(-gap / 2).mean()
        + 0.10 * (cost[:, 0] + cost[:, 3]).sum() / mask.sum()
        + 0.60 * mx.where(mask, prior, 0.0).sum() / mask.sum()
    )


def switch(source, pair_context, after_commit):
    """Train copy vs Han inside the same joint distribution. No extra inference stage."""
    folder = CACHE / "mixed"
    full = m.load(source / STAGE)
    packed = {k: quantized(v) for k, v in m.load(source / STAGE).items() if k != "phrases"}
    with np.load(folder / "data.npz") as archive:
        rows = [archive[k] for k in sorted(archive)]
    hints = np.load(folder / "hints.npy")
    if pair_context:
        from training.corpus.mixed_windows import paired_controls

        controls, hints = paired_controls(hints)
        rows.append(controls)
    extra = {}
    if after_commit:
        from training.corpus.mixed_windows import committed_rows, pack

        extra, hints = pack(committed_rows(), "committed.jsonl", hints)
        rows.extend(extra.values())
    english = (mx.array(hints),)
    params = {
        "keys": {n: v for n, v in full["keys"].items() if n.startswith(("layers.2.", "layers.3."))},
        "english": full["english"],
        "fuse": full["fuse"],
    }

    def objective(weights, batch):
        model = packed.copy()
        for group, values in weights.items():
            model[group] = {**packed[group], **{n: m.fake_int4(v) for n, v in values.items()}}
        if batch.shape[1] == 6:  # Paired paths have no script-type channel.
            return paired_loss(model, packed, english, batch)
        kind = batch[:, 6, :1]
        labels = batch[:, 4]
        active = labels >= 0
        scores = m.joint_scores(model, batch[:, :6], english, training=False)
        reference = m.joint_scores(packed, batch[:, :6], english, training=False)
        logp = nn.log_softmax(scores, -1)
        copy = scores[..., 0] - mx.logsumexp(scores[..., 1:], axis=-1)
        script = nn.softplus(mx.where(labels == 0, -copy, copy))
        distill = -(mx.softmax(reference, axis=-1) * logp).sum(-1)
        nll = -mx.take_along_axis(logp, mx.maximum(0, labels)[..., None], -1)[..., 0]
        # Controls preserve the original Han scores. Only real mixed clauses
        # teach character choice. Synthetic switches teach boundaries alone.
        mixed = 0.7 * script + mx.where(kind == 1, 0.2 * nll, 0.0) + 0.24 * distill
        loss = mx.where(kind == 0, 0.2 * script + distill, mixed)
        return mx.where(active, loss, 0.0).sum() / active.sum()

    update = m.train(
        "switch-words-qat",
        params,
        rows,
        objective,
        {"keys": 0.000012, "english": 0.00014, "fuse": 0.000021},
        epochs=2,
        tokens=3584,
        warmup=35,
    )
    for group, delta in update.items():
        full[group].update(delta)
    m.save(
        full,
        STAGE,
        dict(
            seed=m.SEED,
            source=source.name,
            windows=sum(map(len, rows)),
            pairs=len(controls) if pair_context else 0,
            committed=sum(map(len, extra.values())),
        ),
    )


def transfer_switch(source):
    """Keep W2's text states and apply only the change learned in the switch stage."""
    info = json.loads((source / STAGE / "training.json").read_text())
    origin = BASE.parent / info["source"]
    if m.RUN == origin:
        raise ValueError("the switch training input must stay intact")
    before, after = m.load(origin / STAGE), m.load(source / STAGE)
    model = m.load(W2)
    for group, weights in model.items():
        for name, value in weights.items():
            weights[name] = value + (after[group][name] - before[group][name])
    m.save(model, STAGE, dict(base=BASE.name, before=origin.name, after=source.name))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "stage", choices=("teacher", "tune", "states", "contrast", "words", "switch", "transfer")
    )
    cli.add_argument(
        "--source", help="input run for switch training or the completed switch run to transfer"
    )
    cli.add_argument("--pair-context", action="store_true", help="rehearse both readings during switch")
    cli.add_argument("--after-commit", action="store_true", help="resume typing after committing English")
    args = cli.parse_args()
    stage = args.stage
    if m.RUN in (m.OUT, BASE):
        cli.error("set FLYTYPE_RUN to a separate experiment directory")
    mx.set_cache_limit(512 * 1024**2)
    mx.set_memory_limit(7 * 1024**3)
    mx.random.seed(m.SEED)
    if stage == "tune":
        tune()
    elif stage in ("switch", "transfer"):
        if not args.source or m.RUN == BASE.parent / args.source:
            cli.error("choose a different --source run")
        source = BASE.parent / args.source
        if stage == "switch":
            switch(source, args.pair_context, args.after_commit)
        else:
            transfer_switch(source)
        (m.RUN / "paths").mkdir(exist_ok=True)
        shutil.copyfile(source / "paths/model.safetensors", m.RUN / "paths/model.safetensors")
    elif stage == "words":
        from training.model.word_paths import train

        train()
    elif stage == "contrast":
        extract(True, CONTRAST)
    else:
        extract(bare=stage == "states")
