"""Shared corpus splits and character indices for MLX and PyTorch."""
from collections import defaultdict
import json
import numpy as np
from general.dataset import ROOT

BASE = ROOT / "data/corpus/tatoeba"
ADAPT = ("adapt-control", "adapt-community")
BALANCED = ("balanced", "balanced-large")
LIBRARY = ("library", "library-control")
SCALE = ("scale", *LIBRARY)
MODERN = ("modern", "modern-words", "modern-pairs")
CHUNKED = (*SCALE, *MODERN)
GLOBAL = ("global-small", "global-large", *CHUNKED, *BALANCED, *ADAPT)


def codes(key):
    return [key[i : i + 2] for i in range(0, len(key), 2)]


def encode_rows(width, dilations, social=False, personal=False, cursor=False, trial=False,
                expanded=False, core=None, lccc_indices=None):
    groups = defaultdict(list)
    for line in (BASE / "aligned.tsv").read_text().splitlines():
        g, k, t, *_ = line.split("\t")
        groups[g].append((k, t))
    mdn = [line.split("\t")[:2] for line in (BASE / "mdn.tsv").read_text().splitlines()]
    groups["train"] += mdn * 3
    if social:
        source = BASE.parent / "lccc"
        for line in (source / "social.tsv").read_text().splitlines():
            split, k, t, *_ = line.split("\t")
            if split == "train":
                if lccc_indices is not None:
                    lccc_indices.append(len(groups["train"]))
                groups["train"].append((k, t))
        for split in ("dev", "test"):
            for line in (source / (split + ".tsv")).read_text().splitlines():
                _, k, t = line.split("\t")
                groups[split].append((k, t))
    if personal:
        from general.inbox import PRIVATE, collect

        collect()
        private_rows = [
            json.loads(s) for s in (PRIVATE / "examples.jsonl").read_text().splitlines()
        ]
        examples = [
            (r["keys"], r["target"])
            for r in private_rows
            if r["kind"] in {"short", "han"}
        ]
        if not examples:
            raise SystemExit("语料箱还没有可用于全码模型的中文片段")
        groups["train"] += examples * min(8, max(1, 10000 // len(examples)))
    if expanded:
        from itertools import chain
        files = ["extra.tsv"] if expanded is True else ["extra.tsv", "more.tsv"]
        if expanded in (*BALANCED, *ADAPT, *CHUNKED):
            files.append("balanced.tsv")
        if expanded in MODERN:
            files.append("modern.tsv")
        if core is not None:
            core.extend(range(len(groups["train"])))
        for line in chain.from_iterable((BASE.parent / name).open() for name in files):
            source, k, t = line.rstrip().split("\t")
            if lccc_indices is not None and source == "lccc":
                lccc_indices.append(len(groups["train"]))
            if core is not None and source in {"mdn","dulemon","idiom","crosswoz","THUOCL_poem","THUOCL_IT"}:
                core.append(len(groups["train"]))
            groups["train"].append((k, t))
        if core is not None:
            import re
            rows = groups["train"]
            core[:] = [i for i in core if len(rows[i][1]) >= 3 and
                       not re.search(r"(.)\1{2}|加群|返现|私聊|代购|推广|抽奖",rows[i][1])]
            existing = {t for k,t in rows}
            for line in (BASE.parent/"tech/train.jsonl").open():
                r = json.loads(line)
                if r["text"] not in existing:
                    rows.append((r["keys"],r["text"]))
            for line in (BASE.parent/"poetry.tsv").open():
                _,k,t = line.rstrip().split("\t")
                if t not in existing:
                    rows.append((k,t))
            print("prepared",len(rows),"core",len(core),flush=True)
    seen = set()
    for g in ("train", "dev", "test"):
        keys = set(k for k, t in groups[g])
        assert seen.isdisjoint(keys)
        seen.update(keys)
    buckets = defaultdict(set)
    for k, t in groups["train"]:
        for code, c in zip(codes(k), t, strict=True):
            buckets[code].add(c)
    table = {"": ""}
    table.update({k: "".join(sorted(v)) for k, v in sorted(buckets.items())})
    inputs = {v: i for i, v in enumerate(table)}
    offsets = np.cumsum([0] + list(map(len, table.values())))[:-1].tolist()
    nclasses = sum(map(len, table.values()))
    config = dict(table=table, nclasses=nclasses, width=width, dilation=list(dilations))

    def encode(group):
        rows = np.zeros((len(group), 2, 24), np.int32)
        rows[:, 1] = -1
        for i, (k, t) in enumerate(group):
            for j, (code, c) in enumerate(zip(codes(k), t, strict=True)):
                rows[i, 0, j] = inputs.get(code, 0)
                rows[i, 1, j] = table.get(code, "").find(c)
        return rows

    if trial:
        from general.trial import samples
        extra, checks = samples(groups, table)
        old = groups["train"]
        indices = np.random.default_rng(17).choice(len(old), 16000, replace=False)
        groups["train"] = [old[i] for i in indices] + extra
    batches = encode(groups["train"])
    dev = encode(groups["dev"])
    if cursor:
        # Validation loss needs aligned spans. Test replay counts all examples.
        lengths = np.array([len(t) for _, t in groups["dev"]])
        dev = dev[(dev[:, 1] >= 0).sum(1) == lengths]
    ids = np.full((len(table), max(map(len, table.values()))), -1, dtype=np.int32)
    for i, chars in enumerate(table.values()):
        ids[i, : len(chars)] = offsets[i] + np.arange(len(chars))
    ids[0, 0] = 0
    if trial:
        dev = {"original": dev, **{k: encode(v) for k, v in checks.items()}}
    return batches, dev, ids, config


def modern_chunks(rows, windows, rng, context_limit, variant):
    from general.windows import word_breaker

    segment = None
    if variant != "modern":
        segment = word_breaker(BASE.parent / "sources/jieba/jieba-dict.txt")
    order = rng.permutation(len(rows))
    for i in range(0, len(rows), 65536):
        yield windows.sliding(rows[order[i:i+65536]], rng, context_limit,
                              segment=segment, paired=variant == "modern-pairs")


def length_batches(chunk, variant):
    lengths = (chunk[:, 0] != 0).sum(1)
    lo = 0
    for hi in ((4, 8, 12, 16, 24) if variant in SCALE else (8, 12, 16, 24)):
        bucket = np.ascontiguousarray(chunk[(lo < lengths) & (lengths <= hi), :, :hi])
        lo = hi
        # Paired runs train on both endings of the same 128 source spans.
        size = 256 if variant == "modern-pairs" or (variant in SCALE and hi <= 8) else 128
        for i in range(0, len(bucket), size):
            yield bucket[i:i+size]
