"""Build the frozen Xiaohe benchmark from local public corpora and reviewed choices."""
import argparse
from collections import Counter, defaultdict
from itertools import accumulate, chain
import json
import os
import re
import tarfile
import zipfile

from training.corpus import social, tech, validation
from training.corpus.dataset import ROOT
from training.corpus.prepare_data import BASE, digest
from training.corpus.prepare import READ, convert

DATA = ROOT / "data/corpus"
OUT = ROOT / "private/benchmark-v1"


def records():
    for path in [BASE.parent / "lccc/test.tsv", BASE / "aligned.tsv"]:
        for line in path.read_text().splitlines():
            part, keys, text, *_ = line.split("\t")
            if part == "test":
                yield keys, text
    for line in (ROOT / "data/cases.tsv").read_text().splitlines():
        _, keys, text = line.split("\t")
        yield keys, text


def word_span(words):
    # One stable window per clause. DuLeMon supplies the original token boundaries.
    text = "".join(words)
    ends = list(accumulate(map(len, words), initial=0))
    windows = [(a, b) for i, a in enumerate(ends[1:], 1) for b in ends[i+1:i+4]
               if 2 <= b-a <= 8]
    if windows:
        yield windows[int(digest(text), 16) % len(windows)]


def conversation(split):
    from training.corpus.modern import clauses

    with zipfile.ZipFile(DATA / "sources/dulemon/DuLeMon.zip") as archive:
        for part in ("self", "both"):
            for line in archive.open(f"DuLeMon/{part}/{split}.json"):
                for turn in json.loads(line)["conversation"]:
                    speech = turn.partition(":")[2].split("\t")[0]
                    for phrase in re.split("[，。？！、：；“”‘’…,.?!;:~～]+", speech):
                        words = phrase.split()
                        text = "".join(words)
                        if not re.fullmatch("[一-鿿]{3,24}", text) or re.search(r"(.)\1{2}", text):
                            continue
                        for a, b in word_span(words):
                            yield split, "word", text, a, b

    # Skip every dialogue already used for model selection or historical replay.
    old = {line.split("\t")[1] for line in (social.DIR / f"{split}.tsv").open()}
    used = set()
    for line in (social.DIR / "social.tsv").open():
        if line.startswith(split + "\t"):
            _, keys, _, doc, _ = line.split("\t")
            if keys in old:
                used.add(int(doc))
    source = "validation" if split == "dev" else "test"
    for i, turns in enumerate(social.dialogs(source)):
        if i not in used:
            for text in clauses(turns):
                if len(text) >= 12:
                    yield split, "long", text, 0, len(text)


def technical():
    # All three sections lie outside the web/ subtree used by training.corpus.tech.
    with tarfile.open(tech.ARCHIVE, "r|gz") as archive:
        for member in archive:
            path = member.name.partition("/")[2]
            if not re.fullmatch(r"files/zh-cn/(glossary|webassembly|games)/.*/index.md", path):
                continue
            split = ("dev", "test")[int(digest(path), 16) % 2]
            body = archive.extractfile(member).read().decode()
            for text in tech.segments(body):
                yield split, "tech", text, 0, len(text)


def training_texts():
    # Same files as train.dataset(expanded="modern"). Multiplicity does not affect membership.
    for name in ("lccc/social", "tatoeba/aligned"):
        for line in (DATA / f"{name}.tsv").open():
            if line.startswith("train\t"):
                yield line.split("\t")[2].strip()
    for line in (DATA / "tatoeba/mdn.tsv").open():
        yield line.split("\t")[1]
    for name in ("extra", "more", "balanced", "modern"):
        for line in (DATA / f"{name}.tsv").open():
            yield line.rstrip().split("\t")[2]


def matches(samples, texts):
    """Match visible context + answer anywhere in a longer row (at least 3 Han)."""
    lengths = defaultdict(set)
    for s in samples:
        lengths[s[:3]].add(len(s))
    for text in texts:
        for i in range(len(text)-2):
            for n in lengths.get(text[i:i+3], ()):
                if i+n <= len(text) and text[i:i+n] in samples:
                    yield text[i:i+n], text


def public():
    # Keep word windows whose left context the frozen encoder can actually read.
    known = set(json.loads((ROOT / "private/cursor-modern/config.json").read_text())["context_chars"])
    candidates = {"test": set(), "dev": set()}
    for split, group, text, a, b in chain(conversation("dev"), conversation("test"), technical()):
        left, target = text[max(0, a-8):a], text[a:b]
        if not known.issuperset(left):
            continue
        try:
            # Determine polyphone readings in the original clause, then slice the keys.
            keys = convert(text)["keys"][2*a:2*b]
        except ValueError:
            continue
        if all(c in READ.get(keys[2*i:2*i+2], "") for i, c in enumerate(target)):
            candidates[split].add((group, left, keys, target, text))

    visible = {left+t for rows in candidates.values() for _, left, _, t, _ in rows}
    legacy = {t for _, t in records()}
    trained = {s for s, _ in matches(visible | legacy, training_texts())}
    print("Historical sentences seen in training:", len(legacy & trained), "/", len(legacy))
    previous = legacy | {json.loads(line)["text"] for s in ("dev", "test")
                         for line in (DATA / f"tech/{s}.jsonl").open()}
    previous.update(line.split("\t")[2].strip() for line in (social.DIR / "dev.tsv").open())
    previous.update(line.split("\t")[2].strip() for line in (DATA / "tatoeba/aligned.tsv").open()
                    if line.startswith("dev\t"))
    excluded = trained | {s for s, _ in matches(visible, previous)}
    reserved = set()
    for split, rows in candidates.items():  # test has priority over dev
        accepted = defaultdict(set)
        for group, left, keys, target, text in rows:
            if left+target in excluded or text in excluded or (left, keys[:-1]) in reserved:
                continue
            for k in (keys, keys[:-1]):
                accepted[group, left, k].add(target)
        print(split, "before filtering", len(rows), "seen in training",
              sum(left+t in trained for _, left, _, t, _ in rows))
        yield split, accepted
        if split == "test":
            # An identical half-code query may come from different final syllables.
            reserved = {(left, k) for _, left, k in accepted if len(k) % 2}
            test = {left+t for (_, left, _), answers in accepted.items() for t in answers}
            dev = {left+t for _, left, _, t, _ in candidates["dev"]}
            excluded.update(text for *_, text in rows)
            excluded.update(s for s, _ in matches(dev, test))
            excluded.update(s for _, s in matches(test, dev))


def freeze(split, accepted):
    if not accepted:
        raise ValueError(f"Empty {split} split")
    counts = Counter()
    with (OUT / f"{split}.jsonl").open("x") as f:
        for (group, left, keys), answers in sorted(accepted.items()):
            row = dict(group=group, left=left, keys=keys, targets=sorted(answers))
            print(json.dumps(row, ensure_ascii=False), file=f)
            counts[group, "half" if len(keys) % 2 else "full"] += 1
    print(split, dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", help="Previously reviewed validation-*.jsonl snapshot name")
    args = parser.parse_args()
    os.umask(0o077)
    OUT.mkdir(exist_ok=True)
    if args.local:
        rows = validation.read(validation.OUT / f"validation-{args.local}.jsonl")
        local = validation.groups(rows)
        freeze("local", {(f"{period}/{kind}", left, k): answers
                         for (period, kind, left, k), answers in local.items()})
    else:
        for name, queries in public():
            freeze(name, queries)
