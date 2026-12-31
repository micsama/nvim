"""Build text-only train buckets for History. No transcription or key alignment."""
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json

import numpy as np
import pyarrow.parquet as pq

from training.corpus import lccc, modern
from training.model.key_actions import Alphabet, OUT, START

DEST = OUT / "causal-data"
WIDTHS = (6, 10, 14, 18, 24)
BATCH = 40


def initialize(extra=()):
    global exclusions, terms, translate, blocked
    exclusions = defaultdict(set)
    held = lccc.heldout()
    held.update(extra)
    for p in ("benchmark-v1/dialogue-dev", "mixed-v1/dev", "mixed-v1/test"):
        for line in (OUT.parent / (p+".jsonl")).open():
            r = json.loads(line)
            held.update(r.get("left", "")+t for t in r["targets"] if len(r.get("left", ""))+len(t) >= 3)
    for name in ("test", "dev"):
        held.update(line.rstrip().split("\t")[2] for line in (lccc.DIR/(name+".tsv")).open())
    for t in held:
        if len(t) >= 3:
            exclusions[t[:3]].add(len(t))
    # Match v1's contiguous visible text rule, including longer source clauses.
    for key, sizes in list(exclusions.items()):
        exclusions[key] = tuple(sizes)
    blocked = held
    terms = {r[4] for r in map(json.loads, (OUT/"lex-probe.jsonl").open()) if r[0] == "han"}
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    translate = str.maketrans({c: chr(i) for c, i in abc.ids.items()})


def overlaps(t):
    for i in range(len(t)-2):
        for n in exclusions.get(t[i:i+3], ()):
            if i+n <= len(t) and t[i:i+n] in blocked:
                return True
    return any(t[i:i+2] in terms for i in range(len(t)-1))


def chunk(args):
    path, start, end = args
    source = pq.ParquetFile(path)
    col = source.read_row_groups(range(start, end), columns=["dialog"]).column(0)
    turns = (s for batch in col.chunks for s in batch.flatten().to_pylist())
    counts = Counter(dialogs=len(col))
    rows = []
    for t in modern.clauses(turns):
        counts["clauses"] += 1
        encoded = t.translate(translate)
        if max(encoded) >= "\u4e00":
            counts["outside"] += 1
        elif overlaps(t):
            counts["held"] += 1
        else:
            rows.append(encoded.encode("utf-16le"))
    return counts, rows


def prepare():
    DEST.mkdir(exist_ok=True)
    initialize()
    seen = set()
    for line in (modern.DATA/"modern.tsv").open():
        text = line.rstrip().split("\t")[2]
        seen.add(text.translate(translate).encode("utf-16le"))
    start_token = START.to_bytes(2,"little")
    with ProcessPoolExecutor(5, initializer=initialize) as pool:
        for i, digest in enumerate(lccc.SHARDS):
            path = lccc.DIR / f"train-{i}.parquet"
            assert sha256(path.read_bytes()).hexdigest() == digest
            source = pq.ParquetFile(path)
            total = source.num_row_groups
            tasks = [(path,j,min(j+BATCH,total)) for j in range(0,total,BATCH)]
            buffers = {k: bytearray() for k in WIDTHS}
            counts = Counter()
            for j, (stats, rows) in enumerate(pool.map(chunk, tasks), 1):
                counts.update(stats)
                for row in rows:
                    if row in seen:
                        counts["duplicate"] += 1
                        continue
                    seen.add(row)
                    n = len(row)//2
                    w = next(k for k in WIDTHS if k >= n)
                    buffers[w].extend(start_token + row.ljust(w*2, b"\0"))
                    counts["tokens"] += n
                    counts["kept"] += 1
                if j % 10 == 0 or j == len(tasks):
                    print(i, j, "/", len(tasks), dict(counts), flush=True)
            assert counts["dialogs"] == source.metadata.num_rows
            meta = dict(source="LCCC-base", style="dialogue", split="train",
                        shard=i, sha256=digest, stats=dict(counts), buckets={})
            for w, buf in buffers.items():
                data = np.frombuffer(buf, dtype="<i2").reshape(-1,w+1)
                name = f"train-{i}-{w}.npy"
                np.save(DEST/name, data)
                meta["buckets"][name] = len(data)
            (DEST / f"train-{i}.json").write_text(json.dumps(meta))
            print("ready", i, flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true")
    if parser.parse_args().fetch:
        for i in range(len(lccc.SHARDS)):
            lccc.download(i)
    prepare()
