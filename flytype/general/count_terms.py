"""Count literal substrings in the public training split, excluding dev/test."""
from collections import Counter
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parents[1] / "data/corpus"
SOURCES = [("LCCC", "lccc/social.tsv", 1), ("Tatoeba", "tatoeba/aligned.tsv", 1),
           ("MDN", "tatoeba/mdn.tsv", 3)]


def count(terms):
    totals = []
    for name, file, weight in SOURCES:
        counts = Counter()
        with (BASE / file).open() as rows:
            for line in rows:
                fields = line.rstrip("\n").split("\t")
                if name != "MDN" and fields[0] != "train":
                    continue
                text = fields[1 if name == "MDN" else 2]
                counts[None] += 1
                for term in terms:
                    counts[term] += text.count(term)
        totals.append((counts, weight))
    print("词语", *(s[0] for s in SOURCES), "原始合计", "采样合计", sep="\t")
    for term in [None, *terms]:
        values = [c[term] for c, _ in totals]
        print(term or "样本数", *values, sum(values), sum(c[term]*w for c,w in totals), sep="\t")


if __name__ == "__main__":
    count(sys.argv[1:] or "目录 木路 目路 任务 人务 人物 长期任务 长期人务 一码归一码 咦妈诡异吗 一码 归一 诡异 渲染 耗时 优化".split())
