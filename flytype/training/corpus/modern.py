"""Extend the balanced model's training set using only existing public sources."""

from collections import Counter
import json
import os
import re
from tempfile import NamedTemporaryFile

from training.corpus.balanced import forum_text, tech
from training.corpus.expand import DATA, ROOT, SRC, convert, crosswoz, dialogue, exclusions
from training.corpus.scale import textbooks
from training.corpus.social import dialogs


def clauses(turns):
    # Split on speech boundaries. Do not join Han on opposite sides of a URL or a number.
    for turn in turns:
        text = re.sub(r"\s+", "", turn)
        if re.search(r"@|https?://|www\.|[0-9]{5,}|[零〇一二三四五六七八九]{7,}|"
                     r"微信号|手机号|加群|私聊|返现|联系方式|抽奖|代购|推广", text):
            continue
        for part in re.split(r"[，。？！、：；“”‘’…,.?!;:~～]+", text):
            if re.fullmatch("[一-鿿]{3,24}", part) and not re.search(r"(.)\1{2}", part):
                yield part


def sources():
    turns = (turn for dialog in dialogs("train") for turn in dialog)
    for name, source in (("lccc", turns), ("dulemon", dialogue(raw=True)), ("crosswoz", crosswoz())):
        yield from ((name, None, text) for text in clauses(source))
    for name, text in textbooks():
        yield name, None, text
    yield from tech()
    for line in (SRC / "THUOCL/THUOCL_IT.txt").open():
        if line.strip():
            yield "THUOCL_IT", None, line.split()[0]
    for ref, text in forum_text():
        yield ref, None, text


def reserved():
    blocked, seen = exclusions()
    for name in ("extra", "more", "balanced"):
        with (DATA / (name + ".tsv")).open() as f:
            seen.update(line.rstrip().split("\t")[2] for line in f)
    # Also exclude held-out texts in case of a different reading of a polyphone.
    for part in ("dev", "test"):
        with (DATA / f"tech/{part}.jsonl").open() as f:
            seen.update(json.loads(line)["text"] for line in f)
    return blocked, seen


def additions(items, table, blocked, seen, counts):
    for ref, keys, text in items:
        if text in seen or not re.fullmatch("[一-鿿]{2,24}", text):
            continue
        if keys is None:
            try:
                keys = convert(text)["keys"]
            except ValueError:
                continue
        if keys in blocked or len(keys) != len(text) * 2:
            continue
        if any(ch not in table.get(keys[2*i:2*i+2], "") for i, ch in enumerate(text)):
            continue
        seen.add(text)
        counts[ref.partition(":")[0]] += 1
        yield ref, keys, text


def prepare():
    table = json.loads((ROOT / "private/cursor-balanced/config.json").read_text())["table"]
    blocked, seen = reserved()
    counts = Counter()
    with NamedTemporaryFile(mode="w", dir=DATA, delete=False) as out:
        for row in additions(sources(), table, blocked, seen, counts):
            print(*row, sep="\t", file=out)
    if not counts:
        raise ValueError("no additional training data")
    os.replace(out.name, DATA / "modern.tsv")
    print(dict(counts), "new rows", sum(counts.values()))


if __name__ == "__main__":
    prepare()
