"""Chinese CS texts and engineering manuals. Keep Latin names in prose."""
import argparse
from collections import Counter, defaultdict
import json
import random
import re

import numpy as np

from training.corpus import benchmark, causal_data as data, course_text, modern
from training.corpus.domain_data import ABC, KNOWN, decode, previous, split_for
from training.corpus.prepare import convert
from training.model.key_actions import OUT, START

BASE = modern.DATA/"engineering"
DEST = OUT.parent/"engineering"
SOURCES = {
    "OpenXiangShan/XiangShan-Design-Doc": ("8062a13ca4eba8e715bcfba2a48fd2accf965ab1", r"docs/zh/.+\.md"),
    "cworld1/cn-learning": ("5b82104369b3365934af4f2c37957f059aac63ca", r"0[1-6]-.+\.md"),
    "progit/progit2-zh": ("ff9895f47bcf3e90b9ea838adc171e889983d79c", r"book/.+/sections/.+\.asc"),
    "pingcap/docs-cn": ("f6df7d271ae52a513c20dd9931b6a34395a41b65",
                        r"(?!.*(?:releases|release-notes|changelog|example-sql|\.github/)).+\.md"),
    "kubernetes/website": ("c6e0a8a90e50af8bab133a1f876779a7dd9df4e4",
                           r"content/zh-cn/docs/(?:concepts|tasks|setup|tutorials)/.+\.md"),
}
PROJECTS = {
    "vuejs-translations/docs-zh-cn": ("8913dbccca4c5004f51d2f54c5e1c42e284b7cd9",
                                      r"src/(guide|api|tutorial)/.+\.md"),
    "reactjs/zh-hans.react.dev": ("337378d3566cadf2b525fa665533edba867a1975",
                                  r"src/content/(learn|reference)/.+\.mdx?"),
}


def clauses(text):
    text = re.sub(r"(?ms)\A---\n.*?^---\s*$|<!--.*?-->|^\s*(`{3,}|~~~+|----+)\s*[^\n]*\n.*?^\s*\1\s*$",
                  "\n", text)
    text = re.sub(r"!\[.*?\]\(.*?\)|<[^>\n]*>|\$[^$\n]+\$|\{\{[^\n]*?\}\}", "。", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([A-Za-z]+)`", r"\1", text)
    text = re.sub(r"`[^`\n]*`", "。", text)
    for line in text.lower().splitlines():
        if not re.search("[一-鿿]", line) or re.search(r"https?://|www\.|@", line):
            continue
        # Strip spacing around Chinese but never join adjacent English words.
        line = re.sub(r"(?<=[一-鿿])\s+(?=\w)|(?<=\w)\s+(?=[一-鿿])", "", line)
        for part in re.split("[，。？！、：；“”‘’…,.?!;:~～（）()]+", line):
            t = part.strip(" *#=\t")
            if (4 <= len(t) <= 24 and re.fullmatch("[a-z一-鿿]+", t)
                    and len(re.findall("[一-鿿]", t)) >= 3 and not re.search(r"(.)\1\1", t)
                    and KNOWN.issuperset(t)):
                yield t


def fetch(folder, sources):
    folder.mkdir(exist_ok=True)
    for repo, (rev, _) in sources.items():
        course_text.get(f"https://codeload.github.com/{repo}/tar.gz/{rev}", folder/(repo.split("/")[1]+".tar.gz"))


def prepare():
    fetch(BASE, SOURCES)
    DEST.mkdir(exist_ok=True)
    held = {r["targets"][0] for split in ("dev", "test")
            for r in map(json.loads, (OUT.parent/f"domains-v1/{split}.jsonl").open())}
    for path in (OUT.parent/"everyday/daily.jsonl", OUT/"runs/w2/words.jsonl"):
        held.update(r["left"]+r["targets"][0] for r in map(json.loads, path.open()))
    data.initialize(held)
    counts, sizes = Counter(), Counter()
    seen = set()
    buffers = defaultdict(bytearray)
    for source, doc, body in course_text.chapters(BASE, SOURCES):
        if split_for(source+"/"+doc) != "train":
            continue
        for t in clauses(body):
            if t in seen or data.overlaps(t):
                continue
            seen.add(t)
            group = "mixed" if any(c.isascii() for c in t) else "tech"
            counts[source, group] += 1
            sizes[source] += len(t)
            w = next(w for w in data.WIDTHS if w >= len(t))
            row = (chr(START)+t.translate(data.translate)).encode("utf-16le")
            buffers[group, w].extend(row.ljust(2*(w+1), b"\0"))
    print("windows", sum(counts.values()), dict(counts))
    print("characters", sum(sizes.values()), dict(sizes))
    np.savez(DEST/"mix.npz", **{f"{g}-{w}": np.frombuffer(b, "<i2").reshape(-1, w+1)
                               for (g, w), b in buffers.items()})


def validation(projects=False):
    # Match the complete text against training, even when it was inside a longer clause.
    folder, sources = BASE, SOURCES
    if projects:
        folder, sources = BASE.with_name("engineering-eval"), PROJECTS
        fetch(folder, sources)
    pool = {}
    for source, doc, body in course_text.chapters(folder, sources):
        if projects or split_for(source+"/"+doc) == "dev":
            for t in clauses(body):
                if len(t) >= 6:
                    pool.setdefault(t, source)

    def training():
        yield from previous()
        for source in ("domains-v1", "everyday", "engineering"):
            with np.load(OUT.parent/source/"mix.npz") as parts:
                for rows in parts.values():
                    yield from decode(rows)

    corpus = (t.lower() for t in training()) if projects else training()
    known = {t for t, _ in benchmark.matches(set(pool), corpus)}
    rng = random.Random(206)
    choices = [t for t in pool if t not in known]
    rng.shuffle(choices)
    counts, seen = Counter(), set()
    path = DEST/"engineering.jsonl"
    if projects:
        seen.update(r["keys"] for r in map(json.loads, path.open()))
        path = DEST/"projects.jsonl"
    with path.open("w") as out:
        for t in choices:
            group = "mixed" if any(c.isascii() for c in t) else "tech"
            if not projects and counts[group] >= 1500:
                continue
            try:
                raw = convert(t)["keys"]
                ABC.align("", raw, t)
            except ValueError:
                continue
            if raw in seen:
                continue
            seen.add(raw)
            counts[group] += 1
            row = dict(group=group, left="", keys=raw, targets=[t], source=pool[t])
            print(json.dumps(row, ensure_ascii=False), file=out)
    print("validation", counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", action="store_true", help="only build the cross-project evaluation")
    args = parser.parse_args()
    if not args.projects:
        prepare()
    validation(args.projects)
