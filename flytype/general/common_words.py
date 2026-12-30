"""Binary word membership for reranking complete paths. No frequency at runtime."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "private/scale-data/common-words.txt"


def build():
    with (ROOT / "data/corpus/sources/jieba/jieba-dict.txt").open() as source:
        words = {w for w, count, _ in map(str.split, source)
                 if int(count) >= 20 and re.fullmatch("[一-鿿]{2,6}", w)}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text("".join(w + "\n" for w in sorted(words)))
    print(len(words), "common words")


def bonus(text, words):
    """Maximize the number of within-word links, with no overlapping spans."""
    best = [0]
    for end in range(1, len(text)+1):
        value = best[-1]
        for start in range(max(0, end-6), end-1):
            if text[start:end] in words:
                value = max(value, best[start] + end-start-1)
        best.append(value)
    return .6 * best[-1]


if __name__ == "__main__":
    build()
