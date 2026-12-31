"""Natural commit points from public W2 training articles, with provenance and no eval keys."""

import argparse
from collections import Counter, defaultdict
import json
import random
import re
import zipfile

import numpy as np

from training.corpus import causal_data
from training.corpus.key_direct_data import held_keys
from training.corpus.key_switch_data import DATA, personal_probes, word_breaker
from training.corpus.prepare import convert
from training.model.key_actions import Alphabet, OUT

BASE = OUT / "runs/w2"
CACHE = OUT / "context-data"
CONTRAST = CACHE / "contrast"
SEED = 206


def excluded():
    # The domain test archive may live on a different training machine. Its
    # construction already excludes every substring of the public sources used
    # below (domain_data.previous). No new domain documents are used here.
    held = held_keys()
    for name in ("benchmark-v1/joint-dev", "benchmark-v1/joint-test", "everyday/daily"):
        for line in (OUT.parent / f"{name}.jsonl").open():
            held.add(json.loads(line)["keys"])
    for line in (BASE / "words.jsonl").open():
        raw = json.loads(line)["keys"]
        held.update((raw, raw[:-1]))
    for line in (OUT / "lex-probe.jsonl").open():
        held.add(json.loads(line)[2])
    return held


def visible():
    for name in ("benchmark-v1/joint-dev", "benchmark-v1/joint-test", "everyday/daily"):
        for row in map(json.loads, (OUT.parent / f"{name}.jsonl").open()):
            yield from (row["left"] + t for t in row["targets"])


def annotated(known, rng):
    # Keep the original word boundaries of the training dialogs. Limit the
    # source to sentences already aligned in modern.tsv or extra.tsv.
    with zipfile.ZipFile(DATA / "sources/dulemon/DuLeMon.zip") as archive:
        for part in ("self", "both"):
            name = f"DuLeMon/{part}/train.json"
            for line, record in enumerate(archive.open(name), 1):
                for turn in json.loads(record)["conversation"]:
                    speech = turn.partition(":")[2].split("\t")[0]
                    for clause in re.split("[，。？！、：；“”‘’…,.?!;:~～]+", speech):
                        words = clause.split()
                        text = "".join(words)
                        if text not in known or rng.random() >= 0.45:
                            continue
                        keys = known.pop(text)
                        cuts = np.cumsum(list(map(len, words))).tolist()
                        spans = [
                            (a, b)
                            for i, a in enumerate(cuts)
                            for b in cuts[i + 1 : i + 4]
                            if 2 <= b - a <= 8
                        ]
                        if spans:
                            a, b = rng.choice(spans)
                            yield "dulemon", "conversation", name, line, text, keys, a, b


def fresh_dialogue(abc, rng, cut):
    # W2 already read these clauses during language training. Give the
    # conversion model actual keys and natural committed prefixes too.
    for shard in range(2):
        meta = json.loads((OUT / f"causal-data/train-{shard}.json").read_text())
        assert meta["split"] == "train"
        for name, n in sorted(meta["buckets"].items()):
            rows = np.load(OUT / "causal-data" / name, mmap_mode="r")
            for j in rng.sample(range(n), min(n, 10000)):
                text = "".join(abc.tokens[i] for i in rows[j, 1:] if i)
                if len(text) < 4 or causal_data.overlaps(text):
                    continue
                try:
                    raw = convert(text)["keys"]
                except (KeyError, ValueError):
                    continue
                starts = [a for a in cut(text) if 2 <= len(text) - a <= 8]
                a = rng.choice(starts) if starts and rng.random() < 0.63 else 0
                yield "lccc", "dialogue", name, j + 1, text, raw, a, len(text)


def genre(source):
    if source == "wiki":
        return "encyclopedia"
    if source in ("dulemon", "lccc", "crosswoz"):
        return "dialogue"
    return "forum" if source in ("v2ex", "tieba") else "technical"


def contrasts():
    """Sample authentic short segments on which a full dictionary match competes."""
    from training.model.joint_lexicon import Lexicon

    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    held = excluded()
    causal_data.initialize(visible())
    cut = word_breaker(DATA / "sources/jieba/jieba-dict.txt")
    rng = random.Random(SEED)
    seen = {(r["left"], r["keys"]) for r in map(json.loads, (CACHE / "train.jsonl").open())}
    options = {k: {w for w, _ in items} for k, items in Lexicon(abc).groups.items() if k not in held}
    events = defaultdict(list)
    for corpus in ("more", "balanced", "modern"):
        for line_no, line in enumerate((DATA / f"{corpus}.tsv").open(), 1):
            ref, raw, text = line.rstrip().split("\t")[:3]
            source = ref.partition(":")[0]
            if source in ("idiom", "poetry", "rednote", "THUOCL_IT"):
                continue
            if not 4 <= len(text) <= 24 or len(raw) != 2 * len(text) or causal_data.overlaps(text):
                continue
            bounds = cut(text)
            plans = []
            for index, i in enumerate(bounds[:-1]):
                if i < 2:
                    continue
                for j in bounds[index + 1 : index + 4]:
                    if j - i not in (2, 3):
                        continue
                    target = text[i:j]
                    for half in (0, 1):
                        code = raw[2 * i : 2 * j - half]
                        if options.get(code):
                            plans.append((i, target, code, target in options[code]))
            if not plans:
                continue
            start, target, code, known = rng.choice(plans)
            left = text[max(0, start - 8) : start]
            if (left, code) in seen or left + target in causal_data.blocked:
                continue
            try:
                abc.align(left, code, target)
            except (KeyError, ValueError):
                continue
            seen.add((left, code))
            events[known].append(
                dict(
                    source=ref,
                    style=genre(source),
                    file=corpus,
                    line=line_no,
                    start=start,
                    left=left,
                    keys=code,
                    target=target,
                )
            )
    # Balance real counterexamples against real uses from the same pool.
    positives, negatives = events[True], events[False]
    print("whole-word matches", len(positives), "conflicts", len(negatives), flush=True)
    selected = negatives + rng.sample(positives, min(len(negatives), len(positives)))
    rng.shuffle(selected)
    yield from selected


def generate():
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    held = excluded()
    causal_data.initialize(visible())
    reserved = personal_probes()
    cut = word_breaker(DATA / "sources/jieba/jieba-dict.txt")
    rng = random.Random(SEED)
    seen = set()

    def keep(left, raw, target):
        if (
            raw in held
            or (left, raw, target) in seen
            or causal_data.overlaps(left + target)
            or left + target in causal_data.blocked
        ):
            return False
        try:
            abc.align(left, raw, target)
        except (KeyError, ValueError):
            return False
        seen.add((left, raw, target))
        return True

    known = {}
    for corpus in ("modern", "more", "balanced"):
        for line_no, line in enumerate((DATA / f"{corpus}.tsv").open(), 1):
            ref, keys, text = line.rstrip().split("\t")[:3]
            source = ref.partition(":")[0]
            if source == "dulemon":
                known[text] = keys
            if source in ("idiom", "poetry", "rednote", "THUOCL_IT") or len(keys) != 2 * len(text):
                continue
            style = genre(source)
            if not 4 <= len(text) <= 24 or rng.random() > (
                0.42 if style in ("technical", "encyclopedia") else 0.21
            ):
                continue
            if reserved.search(text) or causal_data.overlaps(text):
                continue
            n = len(text)
            # Ordinary phrases, clauses from an empty caret and long inputs keep
            # the learner exposed to the full range of previous-output lengths.
            if rng.random() < (0.31 if n >= 12 else 0.18):
                start, end = 0, n
            else:
                cuts = cut(text)
                spans = [
                    (a, b)
                    for i, a in enumerate(cuts[1:], 1)
                    for b in cuts[i + 1 : i + 4]
                    if 2 <= b - a <= 9
                ]
                if not spans:
                    continue
                start, end = rng.choice(spans)
            left = text[max(0, start - 12) : start]
            target = text[start:end]
            raw = keys[2 * start : 2 * end]
            if rng.random() < 0.5:
                raw = raw[:-1]
            if keep(left, raw, target):
                yield dict(
                    source=ref,
                    style=style,
                    file=corpus,
                    line=line_no,
                    start=start,
                    left=left,
                    keys=raw,
                    target=target,
                )
    for line in (DATA / "extra.tsv").open():
        ref, keys, text = line.rstrip().split("\t")[:3]
        if ref.partition(":")[0] == "dulemon":
            known[text] = keys
    for source in (annotated(known, rng), fresh_dialogue(abc, rng, cut)):
        for tag, style, file, index, text, keys, start, end in source:
            if causal_data.overlaps(text) or len(keys) != len(text) * 2:
                continue
            left, target = text[max(0, start - 8) : start], text[start:end]
            raw = keys[2 * start : 2 * end - int(rng.random() < 0.5)]
            if keep(left, raw, target):
                yield dict(
                    source=tag,
                    style=style,
                    file=file,
                    line=index,
                    start=start,
                    left=left,
                    keys=raw,
                    target=target,
                )
    for i, row in enumerate(map(json.loads, (BASE / "word-context.jsonl").open()), 1):
        for left in (row["left"], ""):
            if keep(left, row["keys"], row["target"]):
                yield dict(
                    source=row["source"],
                    style=row["style"] if left else "dictionary",
                    file="word-context",
                    line=i,
                    start=row["start"],
                    left=left,
                    keys=row["keys"],
                    target=row["target"],
                )


def prepare(folder, records):
    folder.mkdir(parents=True, exist_ok=True)
    stats = Counter()
    with (folder / "train.jsonl").open("w") as f:
        for row in records:
            print(json.dumps(row, ensure_ascii=False), file=f)
            stats.update([row["style"]])
            stats["n"] += 1
            stats["left"] += bool(row["left"])
            stats["half"] += len(row["keys"]) % 2
            stats["actions"] += len(row["target"])
    print(dict(stats))


def align(folder):
    """Match the same public spans and literal features as the Swift engine."""
    from training.model import joint_lexicon as zh
    from training.model.key_lexicon import Hints
    from training.model.key_matches import Matches, LIMIT

    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    lex = zh.Lexicon(abc)
    english = Matches(abc, Hints())
    table = english.entries[:, [0, 1, 6, 7, 8]]
    table[:, :2] /= 8
    np.save(folder / "english.npy", table)
    entries = {(0.0,) * 9: 0}
    buckets = defaultdict(list)
    for line, record in enumerate(map(json.loads, (folder / "train.jsonl").open())):
        n = len(record["left"]) + len(record["keys"]) + 1
        buckets[(n + 7) // 8 * 8].append((line, record))
    for width, items in sorted(buckets.items()):
        items.sort(key=lambda pair: len(pair[1]["target"]))
        rows = np.zeros((len(items), 6 + zh.WIDTH, width), np.int32)
        np.save(folder / f"lines-{width}.npy", np.array([i for i, _ in items], np.int32))
        for r, (_, record) in zip(rows, items, strict=True):
            left, raw, target = (record[k] for k in ("left", "keys", "target"))
            ids = abc.input(left, raw)
            r[0, : len(ids)] = ids
            r[4] = -100
            r[1:5, : len(target)] = np.asarray(abc.align(left, raw, target)).T
            r[5, len(left) + 1 : len(ids)] = english.lookup(raw)[:, 2 * LIMIT]
            matches = lex.lookup(raw)
            for i in range(len(target)):
                for j, f in enumerate(zh.select(matches[2 * i], target[:i])):
                    r[6 + j, i] = entries.setdefault(f, len(entries))
        np.save(folder / f"rows-{width}.npy", rows)
        print(width, len(items), "lexical features", len(entries), flush=True)
    np.save(folder / "phrases.npy", np.array(list(entries), np.float32))


def spans(folder):
    """Retrieve whole words from the typed keys, before reading the next label."""
    from training.model import joint_lexicon as zh
    from training.model.key_actions import han_keys

    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    lex = zh.Lexicon(abc)
    groups = {}
    for key, terms in lex.groups.items():
        groups[key] = [
            (tuple(abc.ids[c] for c in word) + (0,) * (4 - len(word)), fs[0][1], fs[0][2], word)
            for word, fs in terms
        ]
    rows = list(map(json.loads, (folder / "train.jsonl").open()))
    n = sum((len(r["keys"]) + 1) // 2 for r in rows)
    ids = np.lib.format.open_memmap(
        folder / "term_ids.npy", mode="w+", shape=(n, zh.PUBLIC_LIMIT, 4), dtype=np.int16
    )
    info = np.lib.format.open_memmap(
        folder / "term_info.npy", mode="w+", shape=(n, zh.PUBLIC_LIMIT, 5), dtype=np.float16
    )
    cursor = 0
    counts = Counter()
    for path in sorted(folder.glob("lines-*.npy"), key=lambda p: int(p.stem.split("-")[-1])):
        for index in np.load(path):
            record = rows[index]
            raw = han_keys(record["keys"])
            actions = (len(raw) + 1) // 2
            for step in range(actions - 1):
                first = 2 * step
                items = []
                for size in (8, 6, 4):
                    if len(raw) - first >= size - 1:
                        items.extend(groups.get(raw[first : first + size], ()))
                if not items:
                    continue
                candidates = items[: zh.PUBLIC_LIMIT]
                counts["positions"] += 1
                counts["matches"] += len(candidates)
                for j, (tokens, freq, rel, word) in enumerate(candidates):
                    ids[cursor + step, j] = tokens
                    # Column 3 is an auxiliary training label. Never a feature.
                    correct = record["target"].startswith(word, step)
                    info[cursor + step, j] = freq, rel, step + len(word) == actions, correct, len(word)
            cursor += actions
    assert cursor == n
    print("span evidence", dict(counts), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--contrast", action="store_true", help="extra public-word supervision after the main windows"
    )
    args = cli.parse_args()
    dest = CONTRAST if args.contrast else CACHE
    prepare(dest, contrasts() if args.contrast else generate())
    align(dest)
    spans(dest)
