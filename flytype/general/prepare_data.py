"""Derive one clean full-code example per public Mandarin sentence, with attribution."""

import bz2
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from general.dataset import ROOT, read_rows
from general.prepare import convert

BASE = ROOT / "data/corpus/tatoeba"
DATA = BASE / "cmn.tsv.bz2"
ORIGIN = "https://downloads.tatoeba.org/exports/per_language/cmn/cmn_sentences_detailed.tsv.bz2"
SHA = "75c63bf363f524c806fb4a62f25f7764fba047140cb52f8d4a54ed3443111ca3"


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def build():
    assert hashlib.sha256(DATA.read_bytes()).hexdigest() == SHA
    detailed = [
        line.split("\t")
        for line in bz2.decompress(DATA.read_bytes()).decode().splitlines()
    ]
    sentences = [v[2] for v in detailed]
    cleaned = subprocess.run(
        [str(BASE / "simplify")],
        input="\n".join(sentences),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert len(cleaned) == len(sentences)
    readings = json.loads((ROOT.parent / "flypy-lab/cursor/assets/readings.json").read_text())
    mdn = read_rows(ROOT / "data/examples.jsonl")
    fixed = [
        line.split("\t")
        for line in (ROOT / "data/cases.tsv").read_text().splitlines()
    ]
    long_keys = [k for g, k, t in fixed]
    blockkeys = {k for g, k, t in fixed}
    blocked = {t for g, k, t in fixed}
    for group in ["dev", "test"]:
        for row in mdn[group]:
            for t in re.findall("[一-鿿]{3,}", row["target"]):
                blocked.add(t)
                blockkeys.add(convert(t)["keys"])
    training = []

    def legal(k, t):
        return len(k) == 2 * len(t) and all(
            c in readings.get(k[i * 2 : i * 2 + 2], "") for i, c in enumerate(t)
        )

    for row in mdn["train"]:
        for t in re.findall("[一-鿿]{3,24}", row["target"]):
            k = convert(t)["keys"]
            if k not in blockkeys and t not in blocked and legal(k, t):
                training.append((k, t, row["doc"]))
    reserved = {k for k, t, d in training}
    seen = set()
    unique = {}
    stats = Counter()
    for fields, s in zip(detailed, cleaned, strict=True):
        idx, lang, _, author, *_ = fields
        if author in {"", "\\N"} or lang != "cmn":
            continue
        t = re.sub(r"[，。？！、：；“”‘’…,.?!;: \t]+", "", s)
        if not re.fullmatch("[一-鿿]{4,24}", t) or t in seen:
            continue
        seen.add(t)
        try:
            k = convert(t)["keys"]
        except ValueError:
            continue
        if not legal(k, t):
            stats["misaligned"] += 1
            continue
        if (
            k in blockkeys
            or k in reserved
            or t in blocked
            or any(key in k for key in long_keys)
        ):
            stats["excluded"] += 1
            continue
        if k not in unique:
            unique[k] = (t, idx, author)
    groups = defaultdict(list)
    for i, k in enumerate(sorted(unique, key=digest)):
        t, idx, author = unique[k]
        part = "test" if i < 1500 else "dev" if i < 3000 else "train"
        groups[part].append((k, t, idx, author))
    assert len(groups["train"]) > 20000
    with (BASE / "aligned.tsv").open("w") as f:
        for part, rows in groups.items():
            for row in rows:
                print(part, *row, sep="\t", file=f)
    with (BASE / "mdn.tsv").open("w") as f:
        for row in training:
            print(*row, sep="\t", file=f)
    with (BASE / "blind.tsv").open("w") as f:
        for k, t, *_ in groups["test"][:512]:
            print("heldout", k, t, sep="\t", file=f)
    authors = Counter(author for rows in groups.values() for _, _, _, author in rows)
    (ROOT / "general/contributors.txt").write_text(
        "Tatoeba Mandarin sentences, CC BY 2.0 FR\n"
        + ORIGIN
        + "\nhttps://creativecommons.org/licenses/by/2.0/fr/\nSimplified, cleaned and converted to Xiaohe keys. Attribution by source user and retained sentence count.\n"
        + "\n".join(f"{a}\t{n}" for a, n in sorted(authors.items()))
        + "\n"
    )
    train = groups["train"]
    meta = dict(
        source=ORIGIN,
        sha256=SHA,
        total=len(detailed),
        filtered=dict(stats),
        rows={g: len(r) for g, r in groups.items()},
        authors=len(authors),
        mdn=len(training),
        train_han=len(set("".join(r[1] for r in training + train))),
        tatoeba_han=sum(len(r[1]) for r in train),
        snapshot=hashlib.sha256((BASE / "aligned.tsv").read_bytes()).hexdigest(),
    )
    print(meta)
    (ROOT / "results/general-data.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    build()
