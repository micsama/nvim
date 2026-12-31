"""Shared W2 training inputs. Keep the Mac and CUDA sampling order identical."""
from collections import defaultdict
import json

import numpy as np

from training.model.key_actions import OUT, ROOT, RUN, START, UNKNOWN


def language_rows(abc, lccc=False):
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
            ids = [abc.ids.get(c, UNKNOWN) for c in text]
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


def base_rows():
    return [np.load(path, mmap_mode="r") for split in ("train", "extra")
            for path in sorted(OUT.glob(split+"-*.npy"))]


def focused_rows(run=RUN):
    rows = []
    for split in ("direct-data", "switch-data"):
        with np.load((run if split == "switch-data" else OUT) / split / "rows.npz") as parts:
            rows.extend(parts[k] for k in parts.files)
    return rows


def evidence_data():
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
    return rows, np.load(CACHE / "entries.npy"), np.load(lexicon / "entries.npy")


def domain_rows(tag):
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
        with np.load(OUT.parent/corpus/"mix.npz") as parts:
            for key, values in parts.items():
                group, width = key.split("-")
                i = groups.index(group)
                counts[i] += np.count_nonzero(values[:, 1:])
                buckets[width].append(np.pad(values, ((0, 0), (1, 0)), constant_values=i))
    rows = [np.concatenate(parts) for parts in buckets.values()]
    weights = np.array(list(shares.values())) / counts * (counts.sum()/sum(shares.values()))
    return rows, weights.astype(np.float32), rate


def word_ends(abc, seed):
    from training.corpus.domain_data import decode
    from training.corpus.key_switch_data import DATA, word_breaker
    cut = word_breaker(DATA/"sources/jieba/jieba-dict.txt")
    rng = np.random.default_rng(seed)
    buffers = defaultdict(bytearray)
    for source in ("everyday", "domains-v1"):
        with np.load(OUT.parent/source/"mix.npz") as parts:
            for rows in parts.values():
                subset = rows[rng.choice(len(rows), len(rows)//5, replace=False)]
                for batch in decode(subset):
                    for text in batch.splitlines():
                        if not 4 <= len(text) <= 24:
                            continue
                        w = next(w for w in (8, 16, 24) if len(text) <= w)
                        row = np.zeros((2, w+1), np.int16)
                        row[0, :len(text)+1] = [START] + [abc.ids[c] for c in text]
                        row[1, 1:len(text)+1] = 1
                        row[1, cut(text)[1:]] = 2
                        buffers[w].extend(row.tobytes())
    return [np.frombuffer(b, np.int16).reshape(-1, 2, w+1) for w, b in buffers.items()]
