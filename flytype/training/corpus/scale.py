"""Build full-coverage training blocks in the existing balanced vocabulary."""
import json
import os
import re
import subprocess
import tarfile
from collections import Counter
import numpy as np
from training.corpus.expand import DATA, ROOT, SRC, convert, exclusions

BLOCKS = ("archive", "words", "phrases")
CACHE = ROOT / "private/scale-data"


def anthology():
    # Preserve both half-lines and unpunctuated couplets, useful for continuous typing.
    rows = []
    with tarfile.open(SRC / "poetry/poetry.tar.gz") as archive:
        for entry in archive:
            if not entry.name.endswith(("唐诗三百首.json", "宋词三百首.json")):
                continue
            for work in json.load(archive.extractfile(entry)):
                rows.append(("title", work.get("title") or work.get("rhythmic", "")))
                for p in work["paragraphs"]:
                    for line in re.split("[。！？；]", p):
                        parts = re.split("[，、]", line)
                        rows.extend(("line", part) for part in parts)
                        if len(parts) > 1:
                            rows.append(("couplet", "".join(parts)))
    rows = [(tag, t) for tag, t in rows if re.fullmatch("[一-鿿]{2,24}", t)]
    binary = DATA / "simplify"
    if not binary.exists():
        from training.corpus.poetry import simplifier
        binary = simplifier()
    han = subprocess.run([binary], input="".join(t + "\n" for _, t in rows),
                         text=True, capture_output=True, check=True).stdout.splitlines()
    for (tag, _), text in zip(rows, han, strict=True):
        yield tag, text


def phrases():
    yield from anthology()
    for kind in ("chengyu", "poem"):
        for line in (SRC / f"THUOCL/THUOCL_{kind}.txt").open():
            if line.strip():
                yield kind, line.split()[0]
    for item in json.loads((SRC / "idiom/idiom-idiom.json").read_text()):
        yield "idiom", item["word"]


def words():
    for line in (SRC / "jieba/jieba-dict.txt").open():
        text, _, pos = line.split()
        yield "jieba:" + pos, text


def textbooks():
    from training.corpus.books import catalog, passages
    for book, row in catalog():
        for text in passages(book, row, split_long=True):
            yield book, text


def prepare(books_only=False):
    os.umask(0o077)
    CACHE.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((ROOT / "private/cursor-balanced/config.json").read_text())
    lookup = {(key, ch): (i, j) for i, (key, chars) in enumerate(cfg["table"].items())
              for j, ch in enumerate(chars)}
    blocked, _ = exclusions()
    seen = set()
    sources = [("phrases", phrases()), ("words", words()), ("archive", None)]
    if books_only:
        sources = [("textbooks", textbooks())]
    for name, source in sources:
        stats = Counter()
        if source is None:
            # poetry.tsv was already deduplicated by text at conversion time.
            items = (line.rstrip().split("\t") for line in (DATA / "poetry.tsv").open())
        else:
            items = ((ref, None, text) for ref, text in source)
        dest = CACHE / (name + ".tsv")
        with dest.with_suffix(".tmp").open("w") as out:
            for ref, keys, text in items:
                if text in seen:
                    stats["duplicate"] += 1
                    continue
                if keys is None:
                    if not re.fullmatch("[一-鿿]{2,24}", text):
                        stats["format"] += 1
                        continue
                    try:
                        keys = convert(text)["keys"]
                    except ValueError:
                        stats["unaligned"] += 1
                        continue
                if keys in blocked:
                    stats["reserved"] += 1
                    continue
                if len(keys) != 2*len(text) or any(
                    (keys[2*i:2*i+2], ch) not in lookup for i, ch in enumerate(text)
                ):
                    stats["outside_table"] += 1
                    continue
                if source is not None:
                    seen.add(text)
                print(ref, keys, text, sep="\t", file=out)
                stats["accepted"] += 1
        dest.with_suffix(".tmp").replace(dest)
        print(name, stats, flush=True)
        count = stats["accepted"]
        assert count > 0
        rows = np.lib.format.open_memmap(dest.with_suffix(".npy"), "w+", np.int16,
                                         shape=(count, 2, 24))
        rows[:, 0] = 0
        rows[:, 1] = -1
        with dest.open() as f:
            for i, line in enumerate(f):
                _, keys, text = line.rstrip().split("\t")
                for j, ch in enumerate(text):
                    rows[i, :, j] = lookup[keys[2*j:2*j+2], ch]
        rows.flush()
    (CACHE / "table.json").write_text(json.dumps(cfg["table"], ensure_ascii=False))


def blocks(cfg, names=BLOCKS):
    assert list(json.loads((CACHE / "table.json").read_text()).items()) == list(cfg["table"].items())
    return {name: np.load(CACHE / (name + ".npy"), mmap_mode="r") for name in names}


def epoch_chunks(train, extra, windows, rng, context_limit, epoch):
    # Visit the entire corpus before rebalancing towards everyday input.
    if epoch == 0:
        assert train.min() >= -1 and train.max() <= np.iinfo(np.int16).max
        rows = np.concatenate([train.astype(np.int16), *extra.values()])
        modes = None
    else:
        phrases = extra["phrases"]
        rows = np.concatenate([train, phrases, phrases, phrases])
        modes = np.repeat([0, 0, 1, 2], [len(train), len(phrases), len(phrases), len(phrases)])
    order = rng.permutation(len(rows))
    print("epoch", epoch + 1, "windows", len(order), flush=True)
    for offset in range(0, len(order), 65536):
        idx = order[offset:offset+65536]
        data = rows[idx].astype(np.int32)
        if modes is None:
            yield windows.sliding(data, rng, context_limit, whole=True, half_rate=.2)
        else:
            output = windows.sliding(data, rng, context_limit)
            for mode in (1, 2):
                selected = modes[idx] == mode
                output[selected] = windows.sliding(data[selected], rng, context_limit,
                                                   whole=True, half_rate=mode-1)
            yield output


def library_chunks(train, extra, windows, rng, context_limit, epoch):
    # Rehearse all curated phrases without conditioning their first syllable
    # on preceding text. Re-draw where the modern sentences start each pass.
    books, phrases = extra["textbooks"], extra["phrases"]
    rows = np.concatenate([
        windows.sliding(train, rng, context_limit),
        windows.sliding(books, rng, context_limit, whole=epoch == 0),
        windows.sliding(phrases, rng, context_limit, whole=True, half_rate=0),
        windows.sliding(phrases, rng, context_limit, whole=True, half_rate=1),
    ])
    rng.shuffle(rows)
    for start in range(0, len(rows), 65536):
        yield rows[start:start+65536]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--books", action="store_true", help="prepare uncapped textbook passages")
    prepare(parser.parse_args().books)
