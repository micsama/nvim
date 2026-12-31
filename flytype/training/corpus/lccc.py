"""Prepare both LCCC-base training shards without changing the old split."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import cache as memoize
import json

import numpy as np
import pyarrow.parquet as pq

from training.corpus import benchmark, modern
from training.corpus.benchmark import records
from training.corpus.dataset import ROOT
from training.corpus.prepare import convert
from training.corpus.social import DIR

SHARDS = (
    "1e8bbfff077ec1a7c74672d156f93b1d443ed8f240383ac3a317eb2afa6a5e5f",
    "67fe9ee3bd379842002c320154c9bb0db0e8413d95262553aa19f2c431d27620",
)
BASE = ROOT / "private/cursor-modern-mean-pairs"


@memoize
def reading_lookup():
    # Only the historical alignment path needs a cursor checkpoint.
    table = json.loads((BASE / "config.json").read_text())["table"]
    return {(key, c): (i, j) for i, (key, chars) in enumerate(table.items())
            for j, c in enumerate(chars)}


def heldout():
    visible = {t for _, t in records() if len(t) >= 3}
    for part in ("dev", "test"):
        for line in (benchmark.OUT / f"{part}.jsonl").open():
            row = json.loads(line)
            visible.update(row["left"] + t for t in row["targets"])
        for line in (benchmark.DATA / f"tech/{part}.jsonl").open():
            t = json.loads(line)["text"]
            if len(t) >= 3:
                visible.add(t)
    return visible


def align(texts):
    lookup = reading_lookup()
    aligned = []
    for text in texts:
        try:
            keys = convert(text)["keys"]
        except ValueError:
            continue
        if all((keys[2*i:2*i+2], c) in lookup for i, c in enumerate(text)):
            aligned.append((keys, text))
    return aligned


def chunks(source, seen, stats):
    for batch in source.iter_batches(batch_size=4096, columns=["dialog"]):
        stats["dialogs"] += len(batch)
        items = []
        for text in modern.clauses(t for dialog in batch.column(0).to_pylist() for t in dialog):
            stats["clauses"] += 1
            if text not in seen:
                seen.add(text)
                items.append(text)
        stats["unique_new"] += len(items)
        yield items


def prepare(i):
    from itertools import batched
    source = pq.ParquetFile(DIR / f"train-{i}.parquet")
    blocked, seen = modern.reserved()
    seen.update(line.rstrip().split("\t")[2] for line in (benchmark.DATA / "modern.tsv").open())
    for prev in range(i):
        seen.update(line.rstrip().split("\t")[1] for line in (DIR / f"extra-{prev}.tsv").open())
    visible = heldout()
    stats = Counter()
    dest = DIR / f"extra-{i}.tsv"
    print("shard", i, source.metadata.num_rows, "dialogs, excluding", len(seen), "texts", flush=True)
    with ProcessPoolExecutor(6) as pool, dest.with_suffix(".tmp").open("w") as out:
        # Bound outstanding work even when workers convert more slowly than we read.
        for batches in batched(chunks(source, seen, stats), 18):
            aligned = [pair for block in pool.map(align, batches) for pair in block]
            skip = {t for _, t in benchmark.matches(visible, (t for _, t in aligned))}
            stats["aligned"] += len(aligned)
            for k, t in aligned:
                if t in skip or k in blocked:
                    continue
                out.write(k + "\t" + t + "\n")
                stats["kept"] += 1
                stats["characters"] += len(t)
            if stats["dialogs"] % (4096*18*5) == 0:
                print(i, dict(stats), flush=True)
    assert stats["dialogs"] == source.metadata.num_rows and stats["kept"]
    dest.with_suffix(".tmp").replace(dest)
    print(i, dict(stats), flush=True)


def encode(rows):
    lookup = reading_lookup()
    data = np.zeros((len(rows), 2, 24), dtype=np.int16)
    data[:, 1] = -1
    for i, (keys, text) in enumerate(rows):
        data[i, :, :len(text)] = np.asarray([lookup[keys[2*j:2*j+2], c]
                                            for j, c in enumerate(text)]).T
    return data


def cache(i):
    from itertools import batched
    src = DIR / f"extra-{i}.tsv"
    dest = src.with_suffix(".npy")
    with src.open() as f:
        n = sum(1 for _ in f)
    rows = np.lib.format.open_memmap(dest.with_suffix(".partial"), "w+", np.int16, shape=(n, 2, 24))
    with src.open() as f, ProcessPoolExecutor(4) as pool:
        batches = batched((line.rstrip().split("\t") for line in f), 8192)
        start = 0
        for group in batched(batches, 12):
            for block in pool.map(encode, group):
                rows[start:start+len(block)] = block
                start += len(block)
    assert start == n
    rows.flush()
    dest.with_suffix(".partial").replace(dest)
    print(dest, n, flush=True)


def download(i):
    from training.corpus.corpus import fetch, LCCC
    fetch(DIR / f"train-{i}.parquet", LCCC + f"train-{i:05d}-of-00002.parquet", SHARDS[i])


if __name__ == "__main__":

    parser = argparse.ArgumentParser()
    parser.add_argument("shard", type=int, choices=(0, 1))
    args = parser.parse_args()
    download(args.shard)
    prepare(args.shard)
    cache(args.shard)
