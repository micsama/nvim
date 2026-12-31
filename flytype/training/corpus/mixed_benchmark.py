"""Freeze public script boundaries independently of the mixed-input training run."""
from collections import Counter, defaultdict
import json
import re
import tarfile

from training.corpus import benchmark, tech
from training.corpus.dataset import ROOT
from training.corpus.prepare import convert
from training.corpus.prepare_data import digest

LABELS = ROOT/"data/corpus/script-labels.jsonl"


def typed(row):
    return "".join(c if c.isascii() else k for c,k in row["alignment"])


OUT = ROOT / "private/mixed-v1"


def mdn():
    # Separate articles, outside web/ training and the three Chinese v1 sections.
    with tarfile.open(tech.ARCHIVE, "r|gz") as archive:
        for entry in archive:
            path = entry.name.partition("/")[2]
            if not re.fullmatch(r"files/zh-cn/(learn_web_development|mozilla|mdn)/.*/index.md", path):
                continue
            split = ("dev", "test")[int(digest(path), 16) % 2]
            article = archive.extractfile(entry).read().decode()
            article = re.sub(r"\A---.*?\n---|^ *~~~.*?^ *~~~|^ *```.*?^ *```", "\n", article, flags=re.S | re.M)
            article = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", article)
            article = re.sub(r"{{.*?}}|<[^>\n]*>|https?://\S+", "，", article)
            for part in re.findall("[一-鿿A-Za-z0-9 ]+", article):
                # Do not concatenate multiple distinct English words into one token.
                if re.search(r"[A-Za-z0-9] +[A-Za-z0-9]", part):
                    continue
                text = part.replace(" ", "")
                if 3 <= len(text) <= 24 and re.search("[一-鿿]", text) and re.search("[A-Za-z]", text):
                    yield split, text


def sources():
    for line in (ROOT / "data/mixed-terms.tsv").open():
        split, text = line.split()
        yield split, "term", text
    for line in (benchmark.DATA / "lccc/mixed.tsv").open():
        split, _, text, *_ = line.split("\t")
        if split != "train" and re.search("[a-zA-Z]", text):
            yield split, "mixed", text
    for split, text in mdn():
        yield split, "mixed", text


def inputs():
    table = json.loads((ROOT / "private/cursor-modern/config.json").read_text())["table"]
    for split in ("test", "dev"):
        for line in (benchmark.OUT / f"{split}.jsonl").open():
            row = json.loads(line)
            k = row["keys"]
            if len(k) % 2 == 0:
                yield split, "han", k, "Z"*len(k), row["targets"]
    for split, group, text in sources():
        try:
            row = convert(text)
        except ValueError:
            continue
        if any(c not in table.get(k, "") for c,k in row["alignment"] if not c.isascii()):
            continue
        yield split, group, typed(row), row["mask"], [text]
        if group == "mixed":
            for word in re.findall("[a-zA-Z0-9]+", text):
                if re.fullmatch("[a-zA-Z]{2,24}", word):
                    yield split, "english", word, "E"*len(word), [word]


def variants(raw, mask):
    yield raw, mask
    if mask.endswith("ZZ"):
        yield raw[:-1], mask[:-1]


def freeze():
    source = defaultdict(list)
    for split, *entry in inputs():
        source[split].append(entry)
    OUT.mkdir(exist_ok=True)
    held = set()
    for split in ("test", "dev"):
        groups = defaultdict(set)
        for group, raw, mask, targets in source[split]:
            # The segmenter sees no left context. Keep both endings in one split.
            forms = list(variants(raw, mask))
            if any(s.lower() in held for s, _ in forms):
                continue
            for s, m in forms:
                groups[group, s, m].update(targets)
        counts = Counter()
        with (OUT / f"{split}.jsonl").open("x") as out:
            for (group, raw, mask), targets in sorted(groups.items()):
                held.add(raw.lower())
                mode = "half" if mask.count("Z") % 2 else "full"
                counts[group, mode] += 1
                print(json.dumps(dict(group=group, raw=raw, mask=mask, targets=sorted(targets)),
                                 ensure_ascii=False), file=out)
        print(split, dict(counts))


def records(split):
    with (OUT / f"{split}.jsonl").open() as f:
        yield from map(json.loads, f)


def reserved():
    return {row["raw"].lower() for split in ("dev", "test") for row in records(split)}


if __name__ == "__main__":
    freeze()
