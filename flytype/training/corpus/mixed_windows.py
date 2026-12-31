"""Real switches from training documents. Leave five other projects for transfer."""

import argparse
from collections import Counter, defaultdict
from itertools import chain
import json
from math import log1p
import random
import re
import tarfile

import numpy as np

from training.corpus import benchmark, causal_data, course_text, engineering, tech
from training.corpus.context_windows import CACHE, CONTRAST, DATA, SEED, excluded, visible
from training.corpus.domain_data import ABC, split_for
from training.corpus.prepare import convert
from training.model.key_actions import OUT
from training.model.key_lexicon import Hints

DEST = CACHE / "mixed"
LATIN = re.compile("[a-z]{2,}")
HAN = re.compile("[一-鿿]{4,}")


def mdn():
    docs = {r["doc"] for r in map(json.loads, (tech.OUT / "train.jsonl").open())}
    with tarfile.open(tech.ARCHIVE, "r|gz") as archive:
        for entry in archive:
            name = entry.name.partition("/")[2]
            if entry.isfile() and name in docs:
                yield "mdn", name, archive.extractfile(entry).read().decode()


def chapters(collection, split):
    sources = engineering.SOURCES if collection is engineering else course_text.COURSES
    for source, doc, body in course_text.chapters(collection.BASE, sources):
        if split_for(source + "/" + doc) == split:
            yield source, doc, body


def samples(docs, split):
    rng = random.Random(SEED)
    for source, doc, body in docs:
        for n, text in enumerate(engineering.clauses(body)):
            match = LATIN.search(text)
            if not match:
                continue
            try:
                raw = convert(text)["keys"]
                ABC.align("", raw, text)
            except (ValueError, KeyError):
                continue
            start = 0
            if split == "train" and match.start() and rng.random() < 0.42:
                start = max(0, match.start() - rng.choice((0, 0, 1, 2, 4)))
            left, target = text[max(0, start - 8) : start], text[start:]
            if target.isascii():
                continue
            first = sum(1 if c.isascii() else 2 for c in text[:start])
            raw = raw[first:]
            if not target[-1].isascii() and rng.random() < 0.5:
                raw = raw[:-1]
            if len(raw) <= 48:
                yield dict(
                    source=source,
                    doc=doc,
                    clause=n,
                    style="technical-mixed",
                    split=split,
                    left=left,
                    keys=raw,
                    target=target,
                )


def controls():
    held = excluded()
    for part in ("dev", "test"):
        for row in map(json.loads, (OUT.parent / f"mixed-v1/{part}.jsonl").open()):
            held.add(row["raw"].lower())
    return held


def prior_han(candidates, held):
    # domain_data.freeze excludes every substring of the original training
    # sources. Requiring each Han stretch of at least four characters to occur
    # there protects even the separate domain test archive on other machines.
    def original():
        for name in ("modern", "more", "balanced", "extra"):
            for line in (DATA / f"{name}.tsv").open():
                ref, _, text = line.rstrip().split("\t")[:3]
                if ref not in ("idiom", "poetry", "rednote"):
                    yield text

    spans = {s for r in candidates for s in HAN.findall(r["left"] + r["target"])}
    known = {s for s, _ in benchmark.matches(spans, original())}
    seen = set()
    for r in candidates:
        left, text = r["left"], r["target"]
        if not known.issuperset(HAN.findall(left + text)):
            # Keep the actual switch and up to three adjacent Han characters
            # on either side. Slice the original pronunciation with the text.
            span = LATIN.search(text)
            a, b = max(0, span.start() - 3), min(len(text), span.end() + 3)
            start, end = (sum(1 if c.isascii() else 2 for c in text[:i]) for i in (a, b))
            left = left[-(3 - span.start()) :] if span.start() < 3 else ""
            text, raw = text[a:b], r["keys"][start:end]
            if text.isascii() or raw in held:
                continue
            r = dict(r, left=left, target=text, keys=raw, crop=a)
        if left + text not in seen:
            seen.add(left + text)
            yield r


def prepare():
    DEST.mkdir(parents=True, exist_ok=True)
    engineering.fetch(engineering.BASE, engineering.SOURCES)
    held, seen, extra = controls(), set(), set()
    for split, docs in (
        ("transfer", chapters(course_text, "dev")),
        ("dev", chapters(engineering, "dev")),
        ("train", chain(mdn(), chapters(engineering, "train"))),
    ):
        causal_data.initialize(chain(visible(), extra))
        selected = []
        for r in samples(docs, split):
            text = r["left"] + r["target"]
            if text in seen or r["keys"] in held or causal_data.overlaps(text):
                continue
            seen.add(text)
            selected.append(r)
            if split != "train":
                held.add(r["keys"])
                extra.add(text)
        if split == "train":
            selected = list(prior_han(selected, held))
        print(split, len(selected), Counter(r["source"] for r in selected), flush=True)
        if split == "dev":
            selected = random.Random(SEED).sample(selected, min(len(selected), 1500))
        with (DEST / f"{split}.jsonl").open("w") as dest:
            for r in selected:
                print(json.dumps(r, ensure_ascii=False), file=dest)


def conversations(held):
    """Include real forum/chat switches, sometimes after a committed Chinese span."""
    rng = random.Random(SEED)
    seen = set()
    for line, record in enumerate(map(json.loads, (DATA / "script-labels.jsonl").open()), 1):
        if record["split"] != "train" or "E" not in record["mask"]:
            continue
        text, keys = record["target"].lower(), record["keys"].lower()
        if not re.fullmatch("[一-鿿a-z]+", text) or not keys.isascii():
            continue
        match = LATIN.search(text)
        if not match or causal_data.overlaps(text):
            continue
        start = 0
        if match.start() and rng.random() < 0.55:
            start = max(0, match.start() - rng.choice((0, 0, 0, 1, 2, 3)))
        offset = sum(1 if c.isascii() else 2 for c in text[:start])
        raw = keys[offset:]
        left, target = text[max(0, start - 8) : start], text[start:]
        if not 3 <= len(raw) <= 48 or raw in held or (left, raw) in seen:
            continue
        try:
            ABC.align(left, raw, target)
        except (ValueError, KeyError):
            continue
        seen.add((left, raw))
        style = "dialogue-switch" if record["source"] == "lccc" else "forum-switch"
        yield dict(
            source=record["source"],
            file="script-labels",
            line=line,
            start=start,
            style=style,
            split="train",
            left=left,
            keys=raw,
            target=target,
        )


def technical_controls(held):
    """Match the register of the technical switches without any English spans."""
    rng = random.Random(SEED + 1)
    for line, record in enumerate((DATA / "balanced.tsv").open(), 1):
        ref, raw, text = record.rstrip().split("\t")[:3]
        if ref.partition(":")[0] != "mdn" or len(raw) != 2 * len(text) or not 3 <= len(text) <= 24:
            continue
        if rng.random() > 0.64 or causal_data.overlaps(text):
            continue
        keys = raw[:-1] if rng.random() < 0.5 else raw
        if keys in held:
            continue
        try:
            ABC.align("", keys, text)
        except ValueError:
            continue
        yield dict(
            source=ref,
            file="balanced",
            line=line,
            start=0,
            style="technical-control",
            split="train",
            left="",
            keys=keys,
            target=text,
        )


def protect_evaluation():
    held = controls()
    extra = set()
    for split in ("dev", "transfer"):
        for r in map(json.loads, (DEST / f"{split}.jsonl").open()):
            extra.add(r["left"] + r["target"])
            held.add(r["keys"])
    causal_data.initialize(chain(visible(), extra))
    return held


def training_rows():
    rng = random.Random(SEED)
    held = protect_evaluation()
    names = {}
    pattern = re.compile(r"(?<![A-Za-z0-9])([a-z]{3,12})([A-Z][a-z]{2,11})(?![A-Za-z0-9])")
    for _, doc, body in mdn():
        for match in pattern.finditer(body):
            word = match[0].lower()
            if word not in held and not causal_data.overlaps(word):
                names.setdefault(word, doc)
    choices = sorted(names)
    for r in map(json.loads, (DEST / "train.jsonl").open()):
        yield r
        if rng.random() > 0.4:
            continue
        # Replace one identifier, keeping its real surroundings. The generated
        # sentence only supervises script transitions, not the choice of Han.
        m = LATIN.search(r["target"])
        word = rng.choice(choices)
        start = sum(1 if c.isascii() else 2 for c in r["target"][: m.start()])
        keys = r["keys"][:start] + word + r["keys"][start + len(m[0]) :]
        text = r["target"][: m.start()] + word + r["target"][m.end() :]
        if len(keys) <= 48 and keys not in held and not causal_data.overlaps(r["left"] + text):
            yield dict(r, style="synthetic-switch", identifier_doc=names[word], keys=keys, target=text)
    for word, doc in names.items():
        yield dict(
            source="mdn", style="identifier", doc=doc, split="train", left="", keys=word, target=word
        )
    for n, r in enumerate(map(json.loads, (CACHE / "train.jsonl").open())):
        if rng.random() < 0.075 and r["keys"] not in held:
            yield dict(r, style="chinese-control", split="train", parent=n)
    yield from conversations(held)
    yield from technical_controls(held)


def identifier(raw, english, parts):
    """Same length, frequency and tie order as CursorModel.identifierHint."""

    def han(i):
        return all(raw[j : j + 2] in ABC.choices for j in range(i, len(raw), 2))

    if len(raw) < 6 or han(0):
        return None
    best = None
    for i in range(0, len(raw) - 2, 2):
        if i and raw[i - 2 : i] not in ABC.choices:
            break
        for j in range(i + 3, min(i + 24, len(raw)) + 1):
            first = raw[i:j]
            if first in english and han(j):
                return None
            a = english.get(first, parts.get(first))
            if not a:
                continue
            for stop in range(min(i + 24, len(raw)), j + 2, -1):
                second = raw[j:stop]
                b = english.get(second, parts.get(second))
                if b and han(stop):
                    candidate = (stop - i, min(a, b), -i)
                    if not best or candidate > best:
                        best = candidate
                    break
    return best


def features(raw, english, parts):
    extra = identifier(raw, english, parts)
    items = [(0.0,) * 5] * len(raw)
    for i in range(len(raw) - 2):
        for j in range(min(i + 24, len(raw)), i + 2, -1):
            freq = extra[1] if extra and (i, j - i) == (-extra[2], extra[0]) else english.get(raw[i:j])
            if not freq:
                continue
            for k in range(i, j):
                if ((j - i) / 8, freq) > items[k][1:3]:
                    items[k] = ((k - i) / 8, (j - i) / 8, freq, float(k == i), float(k == j - 1))
            break
    return items


def frequencies():
    english = {w: log1p(n) / 5 for w, (_, n) in Hints().words.items()}
    parts = json.loads((OUT.parent / "identifier-parts/counts.json").read_text())
    parts = {k: log1p(n) / 5 for k, n in parts.items()}
    return english, parts


def paired_controls(hints):
    """Retain one unambiguous pair of natural contexts per key during mixed training."""
    held = protect_evaluation()
    examples = defaultdict(dict)
    for folder in (CACHE, CONTRAST):
        source = str((folder / "train.jsonl").relative_to(CACHE))
        for line, r in enumerate(map(json.loads, (folder / "train.jsonl").open()), 1):
            left, keys, target = r["left"][-8:], r["keys"], r["target"]
            if len(left) < 2 or not 2 <= len(target) <= 3 or keys in held:
                continue
            # Exclude that context if the same visible input has multiple labels.
            by_left = examples[keys]
            previous = by_left.setdefault(left, (target, source, line))
            if previous and previous[0] != target:
                by_left[left] = None

    rng = random.Random(SEED)
    groups = [[], []]
    for keys, group in sorted(examples.items()):
        by_word = defaultdict(list)
        for left, record in group.items():
            if record:
                by_word[record[0]].append((left, *record))
        if len(by_word) < 2:
            continue
        a, b = (rng.choice(by_word[w]) for w in rng.sample(sorted(by_word), 2))
        texts = [context[0] + answer[1] for context in (a, b) for answer in (a, b)]
        if not any(t in causal_data.blocked or causal_data.overlaps(t) for t in texts):
            groups[len(keys) % 2].append((keys, a, b))
    count = min(8192, *map(len, groups))
    pairs = rng.sample(groups[0], count) + rng.sample(groups[1], count)

    # Keep all four traversals together when the trainer shuffles rows. Each
    # source pointer refers to the original labelled training window.
    english, parts = frequencies()
    table = {tuple(r): i for i, r in enumerate(hints)}
    rows = np.zeros((len(pairs), 4, 6, 16), np.int32)
    rows[:, :, 4, :] = -100
    with (DEST / "pairs.jsonl").open("w") as out:
        for i, (keys, a, b) in enumerate(pairs):
            spans = [
                table.setdefault(tuple(np.float32(x)), len(table)) for x in features(keys, english, parts)
            ]
            for j, (left, *_) in enumerate((a, b)):
                ids = ABC.input(left, keys)
                for k, (_, word, *_) in enumerate((a, b)):
                    row = rows[i, 2 * j + k]
                    row[0, : len(ids)] = ids
                    row[1:5, : len(word)] = np.asarray(ABC.align(left, keys, word)).T
                    row[5, len(left) + 1 : len(ids)] = spans
            refs = [dict(file=file, line=line) for _, _, file, line in (a, b)]
            print(json.dumps(dict(keys=keys, split="train", sources=refs)), file=out)
    print("context pairs, full and half", count, count, flush=True)
    return rows.reshape(-1, 6, 64), np.asarray(list(table), np.float32)


def committed_rows():
    """Simulate a commit inside a training window, preserving its original reading."""
    held = protect_evaluation()
    # Also reserve one and two complete syllables after the first English
    # span of each held-out article. Do not train on the short probe keys.
    for split in ("dev", "transfer"):
        for r in map(json.loads, (DEST / f"{split}.jsonl").open()):
            hit = re.search("([a-z]+)([一-鿿]{1,2})", r["target"])
            if hit:
                cut = hit.end(1)
                start = cut + sum(not c.isascii() for c in r["target"][:cut])
                for n in range(1, len(hit[2]) + 1):
                    held.add(r["keys"][start : start + 2 * n])

    rng = random.Random(SEED)
    known = set().union(*frequencies())
    seen = set()
    for line, r in enumerate(map(json.loads, (DEST / "fit.jsonl").open()), 1):
        text = r["target"]
        for span in re.finditer("([a-z]+)([一-鿿]*)", text):
            if r["style"] in ("identifier", "synthetic-switch"):
                # Include continuing an identifier, so Latin left context
                # alone cannot be used as a command to switch to Chinese.
                word = span[1]
                splits = [i for i in range(3, len(word) - 2) if word[:i] in known and word[i:] in known]
                if not splits:
                    continue
                cut = span.start() + rng.choice(splits)
                tail = text[cut : span.end(1)]
                candidates = [(tail, tail)]
            else:
                cut = span.end(1)
                start = cut + sum(not c.isascii() for c in text[:cut])
                lengths = list(range(1, min(5, len(span[2])) + 1))
                rng.shuffle(lengths)
                candidates = [(span[2][:n], r["keys"][start : start + 2 * n]) for n in lengths]
            left = (r["left"] + text[:cut])[-12:]
            for target, keys in candidates:
                if keys in held or (left, keys) in seen:
                    continue
                if left + target in causal_data.blocked or causal_data.overlaps(left + target):
                    continue
                seen.add((left, keys))
                yield dict(
                    source=r["source"],
                    style=r["style"],
                    split="train",
                    file="mixed/fit.jsonl",
                    line=line,
                    cut=cut,
                    left=left,
                    keys=keys,
                    target=target,
                )
                break


def pack(records, manifest, hints=None):
    buckets, stats = defaultdict(list), Counter()
    english, parts = frequencies()
    table = {(0.0,) * 5: 0} if hints is None else {tuple(r): i for i, r in enumerate(hints)}
    with (DEST / manifest).open("w") as f:
        for r in records:
            left, raw, target = (r[k] for k in ("left", "keys", "target"))
            labels = ABC.align(left, raw, target)
            ids = ABC.input(left, raw)
            width = (len(ids) + 7) // 8 * 8
            row = np.zeros((7, width), np.int32)
            row[0, : len(ids)] = ids
            row[1:5, : len(labels)] = np.asarray(labels).T
            row[4, len(labels) :] = -100
            spans = features(raw, english, parts)
            if hints is not None:
                spans = [tuple(np.float32(v)) for v in spans]
            row[5, len(left) + 1 : len(ids)] = [table.setdefault(v, len(table)) for v in spans]
            row[6, 0] = {
                "chinese-control": 0,
                "technical-control": 0,
                "technical-mixed": 1,
                "dialogue-switch": 1,
                "forum-switch": 1,
                "synthetic-switch": 2,
                "identifier": 2,
            }[r["style"]]
            stats[r["style"]] += 1
            print(json.dumps(r, ensure_ascii=False), file=f)
            buckets[width].append(row)
    print(stats, flush=True)
    return {str(w): np.stack(v) for w, v in buckets.items()}, np.asarray(list(table), np.float32)


def align():
    rows, hints = pack(training_rows(), "fit.jsonl")
    np.save(DEST / "hints.npy", hints)
    np.savez(DEST / "data.npz", **rows)


def audit():
    """Check all stages together, including evaluation articles added after the Han data."""
    held = protect_evaluation()
    paths = [CACHE / "train.jsonl", CONTRAST / "train.jsonl", DEST / "fit.jsonl"]
    if (DEST / "committed.jsonl").exists():
        paths.append(DEST / "committed.jsonl")
    for path in paths:
        counts = Counter()
        for row in map(json.loads, path.open()):
            text = row["left"] + row["target"]
            counts["windows"] += 1
            counts["held_key"] += row["keys"] in held
            counts["held_text_or_term"] += text in causal_data.blocked or causal_data.overlaps(text)
            counts["missing_source"] += not (
                row["style"] and row["source"] and (row.get("doc") or row.get("file"))
            )
        print(path.relative_to(CACHE), dict(counts), flush=True)
        if any(n for reason, n in counts.items() if reason != "windows"):
            raise ValueError(f"Check data exclusions and provenance in {path}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--align-only", action="store_true")
    mode.add_argument("--audit", action="store_true", help="check the three training sets")
    args = cli.parse_args()
    if args.audit:
        audit()
    else:
        if not args.align_only:
            prepare()
        align()
