"""Stage public MDN training candidates separately from the frozen cursor-v2 data."""
import hashlib
import json
import re
import tarfile
from collections import Counter
from contextlib import ExitStack
from general.dataset import ROOT
from general.prepare import convert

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
    readings = json.loads((ROOT.parent / "flypy-lab/cursor/assets/readings.json").read_text())
    vocab = json.loads((ROOT / "checkpoints/cursor-v2/config.json").read_text())["table"]
    stats, outside = Counter(), Counter()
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
                if any(c not in readings.get(k, "") for c,k in row["alignment"]):
                    stats["misaligned"] += 1
                    continue
                seen.add(key)
                missing = [k+c for c,k in row["alignment"] if c not in vocab.get(k, "")]
                outside.update(missing)
                stats["needs_new_vocab"] += bool(missing)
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
                  stats=stats, new_pairs=len(outside),
                  output=hashes)
    (OUT / "summary.json").write_text(json.dumps(report, indent=2))
    print(report)
