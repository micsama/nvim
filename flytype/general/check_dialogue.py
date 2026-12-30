"""Replay a small sample from public development sets. Local counts are opt-in."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import chain
import json
from pathlib import Path

from general.typing_test import LOG, ROOT, predict, read, samples
from general.windows import word_breaker

DATA = ROOT / "data/corpus"
DEV = ROOT / "private/benchmark-v1"
SNAPSHOT = DEV / "dialogue-dev.jsonl"
RES = Path.home() / "Library/Input Methods/Xiaohe.app/Contents/Resources"


def training():
    from general.benchmark import training_texts

    yield from training_texts()
    for line in (DATA / "script-labels.jsonl").open():
        row = json.loads(line)
        if row["split"] == "train":
            yield row["target"]
    for line in (ROOT / "private/key-actions/extra-sources.jsonl").open():
        _, _, _, left, _, target = json.loads(line)
        yield left + target


def examples():
    from general.benchmark import matches

    # Sample before decoding. Keep the same sentences across the paired conditions.
    rows = defaultdict(list)
    for line in (DATA / "lccc/dev.tsv").open():
        split, keys, text = line.rstrip().split("\t")
        assert split == "dev" and len(keys) == 2 * len(text)
        group = "4-6" if len(text) <= 6 else "7-10" if len(text) <= 10 else "11-24"
        rows[group].append((keys, text))
    pools = defaultdict(list)
    for line in (DEV / "dev.jsonl").open():
        r = json.loads(line)
        if r["group"] in ("word", "tech") and len(r["keys"]) % 2 == 0:
            pools[r["group"]].append(r)
    visible = {t for _, t in chain.from_iterable(rows.values())}
    visible.update(r["left"] + t for r in chain.from_iterable(pools.values()) for t in r["targets"])
    seen = {s for s, _ in matches(visible, training())}
    segment = word_breaker(DATA / "sources/jieba/jieba-dict.txt")
    for group, pool in rows.items():
        pool = [pair for pair in pool if pair[1] not in seen]
        for keys, text in sorted(pool, key=lambda row: sha256(row[0].encode()).digest())[:40]:
            cuts = segment(text)
            # Prefer a word boundary on both sides; require some prior context.
            choices = [i for i in cuts if 0 < i <= len(text)-2 and i+2 in cuts]
            if not choices:
                choices = list(range(1, len(text)-1))
            index = int(sha256(text.encode()).hexdigest(), 16) % len(choices)
            start = choices[index]
            for label, left, raw, target in (
                (group, "", keys, text),
                ("two", "", keys[start*2:start*2+4], text[start:start+2]),
                ("two-context", text[max(0, start-8):start], keys[start*2:start*2+4], text[start:start+2]),
            ):
                for mode, k in (("full", raw), ("half", raw[:-1])):
                    yield dict(source="LCCC", style="dialogue", ref=keys, group=label,
                               mode=mode, left=left, keys=k, targets=[target])

    # Paired full/half queries from the frozen DuLeMon and MDN dev split.
    for group in ("word", "tech"):
        pool = [r for r in pools[group] if all(r["left"] + t not in seen for t in r["targets"])]
        pool.sort(key=lambda r: sha256((r["left"] + r["keys"]).encode()).digest())
        for row in pool[:40]:
            row.update(source="DuLeMon" if group == "word" else "MDN",
                       style="dialogue" if group == "word" else "technical", ref=row["keys"])
            yield dict(row, mode="full")
            yield dict(row, mode="half", keys=row["keys"][:-1])


def alternatives(rows, size):
    import torch
    from general.key_model import make_model
    from general.check_denoise import decode, load_model

    torch.set_num_threads(1)
    gru = make_model("words").eval()
    if size == "refine":
        from general.key_refine import load_refiner
        model = load_refiner("large")
    else:
        model = load_model(size)
    for i in range(0, len(rows), 32):
        queries = [(r["left"], r["keys"]) for r in rows[i:i+32]]
        last = model.search(queries) if size == "refine" else list(decode(model, queries))[-1]
        for (left, keys), paths in zip(queries, last, strict=True):
            yield {"gru": [p.text for p in gru.search(left, keys)[:3]],
                   size: [p[1] for p in paths]}


def report(rows, size):
    stats = defaultdict(Counter)
    trials = alternatives(rows, size) if size else ({} for _ in rows)
    for r, base, others in zip(rows, predict(RES, rows), trials, strict=True):
        gold = set(r["targets"])
        before = bool(gold.intersection(base[:1]))
        length = (len(r["keys"]) + 1) // 2
        for name, candidates in {"installed": base, **others}.items():
            score = stats[r["group"], r["mode"], name]
            first = bool(gold.intersection(candidates[:1]))
            three = not gold.isdisjoint(candidates)
            score.update(n=1, first=int(first), three=int(three),
                         gained=int(first and not before), lost=int(before and not first),
                         shorter=int(any(len(c) < length for c in candidates)),
                         extra=int(gold.isdisjoint(base) and three))
    for key, values in sorted(stats.items()):
        print(*key, dict(values))


def local(model):
    events = [e for e in read(LOG) if e["model"] == model]
    stats = defaultdict(Counter)
    for event in samples(events):
        n = len(event["query"])
        group = "<=4 keys" if n <= 4 else "5-8 keys" if n <= 8 else "9+ keys"
        stats[group][event["signal"]] += 1
        stats[group].update(n=1, odd=n % 2,
                            unedited_default=int(event["signal"] == "default" and not event["edits"]))
    for key, values in stats.items():
        print(key, dict(values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--local-counts", action="store_true")
    parser.add_argument("--compare", choices=["small", "medium", "large", "refine"])
    args = parser.parse_args()
    if args.prepare:
        rows = list(examples())
        assert len(rows) == 880
        SNAPSHOT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    model = json.loads((RES / "syllables.json").read_text())["checkpoint"]
    print(model)
    if args.local_counts:
        local(model)
    rows = list(read(SNAPSHOT))
    if len(rows) != 880:
        raise ValueError("Run general.check_dialogue --prepare to create the 880 public queries")
    report(rows, args.compare)
