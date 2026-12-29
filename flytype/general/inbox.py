"""Explicit-only local imports. No networking, client text access or clipboard reads."""

import fcntl
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from datetime import datetime
from uuid import uuid4
from general.prepare import convert, root

PRIVATE = root / "private"
READ = json.loads((root.parent / "flypy-lab/cursor/assets/readings.json").read_text())


def reserved(data=root / "data"):
    keys = set()
    for p in [
        data / "cases.tsv",
        data / "corpus/tatoeba/aligned.tsv",
        data / "corpus/lccc/social.tsv",
    ]:
        for line in p.read_text().splitlines():
            part, k, *_ = line.split("\t")
            if part != "train":
                keys.add(k)
    return keys


def extract(raw, blocked, stats):
    # Tokenization is applied only to the generated training copy.
    for part in re.split(r"[。！？!?；;\n\r]+", unicodedata.normalize("NFKC", raw)):
        part = part.strip()
        if not part:
            continue
        for piece in re.findall(r"[一-鿿A-Za-z0-9]+(?:[ \t]+[一-鿿A-Za-z0-9]+)*", part):
            units = re.findall("[一-鿿]|[A-Za-z0-9]+", piece)
            while units:
                cut = min(24, len(units))
                if len(units) - cut == 1:
                    cut -= 1
                text = "".join(units[:cut])
                units = units[cut:]
                if not text or not re.search("[一-鿿]", text):
                    continue
                try:
                    r = convert(text)
                except ValueError:
                    stats["unmapped"] += 1
                    continue
                if len(r["keys"]) > 96 or any(
                    c not in READ.get(k, "")
                    for c, k in r["alignment"]
                    if not c.isascii()
                ):
                    stats["unmapped"] += 1
                    continue
                if r["keys"] in blocked:
                    stats["heldout"] += 1
                    continue
                r["kind"] = (
                    "mixed"
                    if "E" in r["mask"]
                    else ("short" if len(text) < 3 else "han")
                )
                yield r


def atomic(path, body):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf8", dir=path.parent, delete=False
    ) as f:
        f.write(body)
    os.replace(f.name, path)


def collect(folder=PRIVATE, paste="", blocked=None):
    inbox = folder / "投放"
    if folder.is_symlink() or inbox.is_symlink():
        raise ValueError("symlinked inbox")
    inbox.mkdir(parents=True, exist_ok=True, mode=0o700)
    if blocked is None:
        blocked = reserved()
    with (folder / ".import.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stats = Counter()
        items = {}

        def add(raw):
            start = len(items)
            for r in extract(raw, blocked, stats):
                k = (r["keys"], r["target"])
                if k in items:
                    stats["duplicate"] += 1
                    continue
                items[k] = r
                stats[r["kind"]] += 1
            return len(items) - start

        for p in sorted(inbox.iterdir()):
            if (
                p.name.startswith(".")
                or p.is_symlink()
                or not p.is_file()
                or p.suffix.lower() not in {".txt", ".md"}
            ):
                continue
            try:
                raw = p.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                stats["failed"] += 1
                continue
            add(raw)
            stats["files"] += 1
        if paste:
            name = (
                datetime.now().strftime("%Y%m%d-%H%M%S")
                + "-"
                + uuid4().hex[:8]
                + ".txt"
            )
            atomic(inbox / name, paste)
            stats["files"] += 1
            stats["added"] = add(paste)
        atomic(
            folder / "examples.jsonl",
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in items.values()),
        )
        return stats


if __name__ == "__main__":
    os.umask(0o077)
    s = collect(
        paste=sys.stdin.buffer.read().decode("utf-8") if "--paste" in sys.argv else ""
    )
    print(
        f"已收录 {s['files']} 份原文　·　整句 {s['han']}　短词 {s['short']}　混输 {s['mixed']}"
        + (f"　无法读取 {s['failed']} 个文件" if s["failed"] else "")
    )
