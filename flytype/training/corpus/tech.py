"""Stage public MDN training candidates separately from the frozen cursor-v2 data."""
import hashlib
import json
import re
import tarfile
from collections import Counter
from contextlib import ExitStack
from training.corpus.dataset import ROOT
from training.corpus.prepare import READ, convert

DATA = ROOT / "data/corpus"
OUT = DATA / "tech"
ARCHIVE = OUT / "mdn.tar.gz"
SHA = "4c4905591d7d69f89493ac916e271cfb61d8baa0ab4005019ea5779cc66f8c50"
PREFIX = "files/zh-cn/web/"


def segments(body):
    body = re.sub(r"\A---.*?\n---|^ *~~~.*?^ *~~~|^ *```.*?^ *```", "\n", body, flags=re.S | re.M)
    body = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", body)
    body = re.sub(r"`[^`\n]*`|{{.*?}}|<[^>\n]*>|https?://\S+", " ", body)
    for text in re.findall("[一-鿿]+", body):
        if 3 <= len(text) <= 24:
            yield text


def prepare(docs, source):
    fixed = {line.split("\t")[1] for line in (ROOT / "data/cases.tsv").read_text().splitlines()}
    seen = set(fixed)
    for name in ["lccc/social.tsv", "tatoeba/aligned.tsv", "tatoeba/mdn.tsv"]:
        with (DATA / name).open() as rows:
            for line in rows:
                seen.add(line.split("\t")[0 if name.endswith("mdn.tsv") else 1])
    seen.update(json.loads(line)["keys"] for line in (ROOT / "data/examples.jsonl").open())
    stats = Counter()
    unique = set()
    parts = ("train", "dev", "test")
    with tarfile.open(ARCHIVE, "r|gz") as archive, ExitStack() as stack:
        files = {part: stack.enter_context((OUT / (part + ".tmp")).open("w")) for part in parts}
        for entry in archive:
            path = entry.name.partition("/")[2]
            if not entry.isfile() or not path.startswith(PREFIX) or not path.endswith("/index.md"):
                continue
            if path in docs:
                stats["old_docs"] += 1
                continue
            stats["documents"] += 1
            bucket = int(hashlib.sha256(path.encode()).hexdigest()[:8], 16) % 100
            split = "test" if bucket < 5 else "dev" if bucket < 10 else "train"
            dest = files[split]
            body = archive.extractfile(entry).read().decode("utf-8")
            for text in segments(body):
                if text in unique:
                    stats["repeat"] += 1
                    continue
                unique.add(text)
                try:
                    row = convert(text)
                except ValueError:
                    stats["invalid"] += 1
                    continue
                key = row["keys"]
                if key in seen or any(k in key for k in fixed):
                    stats["reserved_or_duplicate"] += 1
                    continue
                if any(c not in READ.get(k, "") for c,k in row["alignment"]):
                    stats["misaligned"] += 1
                    continue
                seen.add(key)
                stats[split] += 1
                stats["accepted"] += 1
                stats["characters"] += len(text)
                print(json.dumps(dict(text=text, keys=key, doc=path), ensure_ascii=False), file=dest)
    hashes = {}
    for part in parts:
        output = OUT / (part + ".jsonl")
        (OUT / (part + ".tmp")).replace(output)
        hashes[part] = hashlib.sha256(output.read_bytes()).hexdigest()
    report = dict(source=source, sha256=SHA, credit="MDN contributors, CC BY-SA 2.5 or later",
                  stats=stats,
                  output=hashes)
    (OUT / "summary.json").write_text(json.dumps(report, indent=2))
    print(report)


def identifiers(projects=False):
    """Collect English components from the training articles, never from the query."""
    from training.model.key_lexicon import Hints
    if not all(p.is_file() for p in (ARCHIVE, OUT/"train.jsonl", OUT/"dev.jsonl")):
        raise SystemExit("组合词试打需要跨机包中的 private/identifier-parts/counts.json。"
                         "从头提取请先准备 data/corpus/tech 下的 mdn.tar.gz、train.jsonl 和 dev.jsonl。")
    parts = Counter()
    documents = {}
    for split in ("train", "dev"):
        for row in map(json.loads, (OUT/f"{split}.jsonl").open()):
            assert documents.setdefault(row["doc"], split) == split
    # Restrict this probe to identifiers like appendChild. Count each occurrence
    # in the training documents, and each distinct spelling once on development.
    pattern = re.compile(r"(?<![A-Za-z0-9])([a-z]{3,12})([A-Z][a-z]{2,11})(?![A-Za-z0-9])")
    seen, candidates = set(), {}
    dest = ROOT/"private/identifier-parts"
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(ARCHIVE, "r|gz") as archive, (dest/"sources.jsonl").open("w") as out:
        for entry in archive:
            doc = entry.name.partition("/")[2]
            if not entry.isfile() or doc not in documents:
                continue
            split = documents[doc]
            row = dict(source="MDN", style="identifier", doc=doc, split=split)
            body = archive.extractfile(entry).read().decode()
            matches = list(pattern.finditer(body))
            if matches:
                print(json.dumps(dict(row, occurrences=len(matches))), file=out)
            for match in matches:
                word = match[0].lower()
                if split == "train":
                    seen.add(word)
                    parts.update((match[1], match[2].lower()))
                else:
                    candidates.setdefault(word, row)
    (dest/"counts.json").write_text(json.dumps(parts, sort_keys=True))
    words = Hints().words.keys()
    novel = sorted(candidates.keys() - seen - words)
    with (dest/"dev.jsonl").open("w") as out:
        for word in novel:
            print(json.dumps(dict(candidates[word], group="identifier", left="",
                                  keys=word, targets=[word])), file=out)
    print("MDN train identifiers", len(seen), "parts", len(parts), "dev novel", len(novel))
    if projects:
        from training.corpus import course_text, engineering
        from training.corpus.context_data import texts
        # Keep project examples out of the counts used by the model.
        known = words | seen | {w for t in texts("engineering") for w in re.findall("[a-z]+", t)}
        pieces = words | parts.keys()
        groups = {}
        folder = engineering.BASE.with_name("engineering-eval")
        for _, _, body in course_text.chapters(folder, engineering.PROJECTS):
            for match in pattern.finditer(body):
                word = match[0].lower()
                both = match[1] in pieces and match[2].lower() in pieces
                group = "parts" if both else "unknown"
                groups.setdefault(word, "seen" if word in known else group)
        with (dest/"projects.jsonl").open("w") as out:
            for word, group in sorted(groups.items()):
                print(json.dumps(dict(group=group, left="", keys=word, targets=[word])), file=out)
        print("project identifiers", Counter(groups.values()))


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("identifiers",))
    cli.add_argument("--projects", action="store_true", help="collect separate evaluation queries from the held-out projects")
    identifiers(cli.parse_args().projects)
