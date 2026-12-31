"""Isolated MLX capacity experiments. Training never loads development examples."""
import argparse
from collections import defaultdict
import json

import mlx.core as mx
import mlx.nn as nn
import numpy as np

from training.model import train_joint_mlx as m

BENCH = ("benchmark-v1/joint-dev.jsonl",)
DOMAINS = BENCH + ("domains-v1/dev.jsonl",)
DAILY = ("everyday/daily.jsonl",)


def evaluate_history(name, paths=BENCH):
    # Score the next character with gold history. Compare all characters for
    # NLL and only homophones for conditional accuracy. Full keys avoid repeats.
    groups = defaultdict(list)
    for line in (line for path in paths for line in (m.OUT.parent / path).open()):
        row = json.loads(line)
        raw, left, text = row["keys"], row["left"], row["targets"][0]
        if len(raw) % 2:
            continue
        assert len(raw) == 2*len(text)
        seq = [m.ABC.ids.get(c, m.UNKNOWN) for c in left+text]
        codes = [m.ABC.code(raw, i) for i in range(0, len(raw), 2)]
        groups[row["group"]].append(([m.START]+seq[:-1], [0]*len(left)+seq[len(left):],
                                     [0]*len(left)+codes))
    weights = m.load(name)["history"]
    print(name, "parameters", sum(w.size for w in weights.values()))
    for group, data in groups.items():
        data.sort(key=lambda row: len(row[0]))
        count = known = hits = 0
        nll = 0.
        for start in range(0, len(data), 128):
            part = data[start:start+128]
            width = max(len(x) for x, _, _ in part)
            ids, target, code = [mx.array([values+[0]*(width-len(values)) for values in col])
                                 for col in zip(*part)]
            logits = m.linear(weights, "out", m.history(weights, ids, 0.))
            losses = nn.losses.cross_entropy(logits, target)
            legal = m.LEGAL[code][..., 1:]
            subset = mx.take_along_axis(logits, mx.maximum(legal, 0), -1)
            best = mx.argmax(mx.where(legal >= 0, subset, -1e9), -1, keepdims=True)
            pred = mx.take_along_axis(legal, best, -1)[..., 0]
            valid = target != 0
            available = valid & (legal == target[..., None]).any(-1)
            stats = [(losses*valid).sum(), valid.sum(), available.sum(), ((pred == target)&available).sum()]
            mx.eval(*stats)
            nll += stats[0].item()
            count += stats[1].item()
            known += stats[2].item()
            hits += stats[3].item()
        print(name, group, "NLL", round(nll/count, 5), "targets", count,
              "homophone correct / legal", hits, known, round(hits/known, 5), flush=True)


def language(width, layers, seed):
    name = f"probe-lm-{layers}x{width}-{seed}"
    mx.random.seed(seed)
    params = {"history": m.initialize("history", width=width, layers=layers)}
    m.train(name, params, m.language_rows(), m.language_loss, {"history": .0012},
            epochs=2, tokens=12288, warmup=180, seed=seed)
    evaluate_history(name)


def mixed_rows(technical):
    """Replace one in four new dialogue turns by length-matched MDN training text."""
    from training.corpus import causal_data as data

    data.initialize()
    # Hold out the same text and new-term probes as for the dialogue shards.
    by_length = defaultdict(list)
    seen = set()
    corpus = m.ROOT / "data/corpus"
    for line in (corpus / "tech/train.jsonl").open():
        text = json.loads(line)["text"]
        if not (3 <= len(text) <= 24) or text in seen or data.overlaps(text):
            continue
        if all(c in m.ABC.ids for c in text):
            seen.add(text)
            by_length[len(text)].append([m.START]+[m.ABC.ids[c] for c in text])
    rng = np.random.default_rng(m.SEED)
    other = m.language_rows()
    selected = targets = 0
    for width in data.WIDTHS:
        files = [np.load(data.DEST / f"train-{s}-{width}.npy", mmap_mode="r") for s in range(2)]
        groups = []
        for part in files:
            sizes = np.count_nonzero(part, axis=1)-1
            groups.append({n: np.flatnonzero(sizes == n) for n in by_length if n <= width})
        batch = []
        for n in sorted(groups[0]):
            k = min(len(by_length[n])//2, *(len(g[n])//4 for g in groups))
            if not k:
                continue
            typed = np.asarray(by_length[n][:2*k], dtype=np.int16)
            for i, part in enumerate(files):
                block = part[rng.choice(groups[i][n], 4*k, replace=False)]
                if technical:
                    block[:k, :n+1] = typed[i*k:(i+1)*k]
                batch.append(block)
            selected += 2*k
            targets += 2*k*n
        if batch:
            other.append(np.concatenate(batch))
    print("MDN eligible / slots / slot tokens", len(seen), selected, targets,
          "total targets", sum(np.count_nonzero(p[:, 1:]) for p in other), flush=True)
    return other


def mix(large, technical):
    # Same sample and character counts, packed widths, minibatches and step budget.
    source = "probe-lm-6x384-206" if large else "mac-lm"
    name = source + ("-mix" if technical else "-dialogue")
    mx.random.seed(m.SEED)
    m.train(name, m.load(source), mixed_rows(technical), m.language_loss,
            {"history": .00025}, tokens=12288, warmup=80)
    evaluate_history(name)


def lccc(source):
    """Dialogue continuation of a base text model, the same schedule as mac-lm-lccc."""
    mx.random.seed(m.SEED)
    m.train(source+"-lccc", m.load(source), m.language_rows(lccc=True), m.language_loss,
            {"history": .00055}, tokens=12288, warmup=180)
    evaluate_history(source+"-lccc", DOMAINS)


def domains(seed, sources=(("mac-lm", "4x256"), ("probe-lm-6x384-206", "6x384")), tag="domains-v1"):
    # Mix domains inside each length bucket. Every row runs once, including wiki.
    shares = {"chat": 10, "community": 2, "lccc": 10, "wiki": 22, "news": 14,
              "course": 14, "mdn": 10, "v2ex": 12, "literature": 2, "idiom": 4}
    corpora = ["domains-v1"]
    rate = .00025
    if tag == "everyday":
        corpora.append("everyday")
        shares.update(office=12, home=8, device=10, software=10, shop=6, reviews=4)
        rate = .00015
    groups = list(shares)
    counts = np.zeros(len(groups))
    buckets = defaultdict(list)
    for corpus in corpora:
        with np.load(m.OUT.parent/corpus/"mix.npz") as parts:
            for key, values in parts.items():
                group, width = key.split("-")
                i = groups.index(group)
                counts[i] += np.count_nonzero(values[:, 1:])
                buckets[width].append(np.pad(values, ((0, 0), (1, 0)), constant_values=i))
    rows = [np.concatenate(parts) for parts in buckets.values()]
    weights = mx.array(list(shares.values())) / mx.array(counts, dtype=mx.float32) * (counts.sum()/sum(shares.values()))

    def loss(params, batch):
        return m.language_loss(params, batch[:, 1:], weights[batch[:, 0]])

    for source, size in sources:
        name = f"{tag}-{size}-{seed}"
        mx.random.seed(seed)
        m.train(name, m.load(source), rows, loss, {"history": rate},
                tokens=12288, warmup=120, seed=seed)
        if tag == "everyday":
            evaluate_history(source, DAILY)
        evaluate_history(name, DOMAINS + (DAILY if tag == "everyday" else ()))
    if tag == "domains-v1":
        evaluate_history("mac-lm-lccc", DOMAINS)


def four_layers(weights):
    keep = (0, 2, 5, 7)
    result = {}
    for name, value in weights.items():
        if name.startswith("layers."):
            _, index, key = name.split(".", 2)
            if int(index) not in keep:
                continue
            name = f"layers.{keep.index(int(index))}.{key}"
        result[name] = value
    return result


def distill_switch(source):
    """Compress the key encoder before training the fusion layer with a new LM."""
    mx.random.seed(m.SEED)
    teacher = m.load(source)["keys"]
    student = {"keys": four_layers(m.load(source)["keys"])}

    def loss(params, batch):
        truth = m.key_scores(teacher, batch, 0.)
        scores = m.key_scores(params["keys"], batch, 0.)
        return distillation_loss(scores, truth, batch[:, 4])

    m.train("mac-switch", student, m.focused_rows(), loss, {"keys": .00012}, tokens=8192)


def distillation_loss(logits, target, labels):
    temp = 2.
    soft = -(mx.softmax(target/temp, -1)*nn.log_softmax(logits/temp, -1)).sum(-1)
    ce = nn.losses.cross_entropy(logits, mx.maximum(labels, 0))
    valid = labels >= 0
    return ((.25*ce + .75*temp**2*soft)*valid).sum()/valid.sum()


def shrink(distill):
    # Hold history, fusion, English hints and phrase scoring fixed. Same initial
    # layers, examples, order, optimizer and schedule for both objectives.
    mx.random.seed(m.SEED)
    teacher = m.load("transduce-phrases-lccc")
    rows, en, han = m.evidence_rows()
    params = {"keys": four_layers(m.load("transduce-phrases-lccc")["keys"])}
    tag = "probe-keys-" + ("distill" if distill else "supervised")

    def loss(student, batch):
        logits = m.joint_scores({**teacher, **student}, batch, (en, han), training=False)
        labels = batch[:, 4]
        if distill:
            target = m.joint_scores(teacher, batch, (en, han), training=False)
            return distillation_loss(logits, target, labels)
        valid = labels >= 0
        value = nn.losses.cross_entropy(logits, mx.maximum(labels, 0))
        return (value*valid).sum()/valid.sum()

    m.train(tag, params, rows, loss, {"keys": .00012})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=("reference", "lm", "distill", "supervised", "mix", "dialogue", "domains",
                                               "lccc", "domains-v2", "distill-switch", "everyday"))
    parser.add_argument("--teacher", default="../round-0.4/mac-switch")
    parser.add_argument("--width", type=int, default=384)
    parser.add_argument("--layers", type=int, default=6)
    parser.add_argument("--seed", type=int, default=m.SEED)
    args = parser.parse_args()
    mx.set_cache_limit(512*1024**2)
    mx.set_memory_limit(5*1024**3)
    if args.experiment == "reference":
        for stage in ("mac-lm", "mac-lm-lccc"):
            evaluate_history(stage)
    elif args.experiment == "domains":
        domains(args.seed)
    elif args.experiment == "lccc":
        lccc("probe-lm-6x384-206")
    elif args.experiment == "domains-v2":
        # Start from models that already read the LCCC dialogue shards.
        domains(args.seed, (("mac-lm-lccc", "4x256"), ("probe-lm-6x384-206-lccc", "6x384")), "domains-v2")
    elif args.experiment == "everyday":
        domains(args.seed, [(f"domains-v2-{s}-206", s) for s in ("4x256", "6x384")], "everyday")
    elif args.experiment == "lm":
        language(args.width, args.layers, args.seed)
    elif args.experiment == "distill-switch":
        distill_switch(args.teacher)
    elif args.experiment in ("mix", "dialogue"):
        if (args.layers, args.width) not in ((4, 256), (6, 384)):
            parser.error("no reference checkpoint with those dimensions")
        mix(args.layers == 6, args.experiment == "mix")
    else:
        shrink(args.experiment == "distill")
