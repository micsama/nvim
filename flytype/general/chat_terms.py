"""Count short ASCII terms once per public conversation or topic."""
import json
import re
from collections import Counter

import pyarrow.parquet as pq

from general.social import DIR, dialogs

ROOT = DIR.parent / "sources"
TOKEN = re.compile(r"(?<![a-zA-Z0-9_])[a-zA-Z]{2,8}(?![a-zA-Z0-9_])")
LINK = re.compile(r"https?://\S+|[@#]\w+|\S+@\S+")


def tieba():
    with (ROOT / "tieba/tieba-train.jsonl").open() as rows:
        for row in rows:
            yield re.findall(r"<\|im_start\|>(?:user|assistant)\n(.*?)<\|im_end\|>", json.loads(row)["text"], re.S)


def count(records):
    counts = Counter()
    for texts in records:
        counts.update({word.lower() for text in texts if text
                       for word in TOKEN.findall(LINK.sub(" ", text))})
    return counts


if __name__ == "__main__":
    topics = pq.read_table(ROOT / "v2ex/v2ex-train-00002.parquet", columns=["title", "content"])
    sources = {"lccc": count(dialogs("train")), "tieba": count(tieba()),
               "v2ex": count(zip(*[col.to_pylist() for col in topics.columns]))}
    total = sum(sources.values(), Counter())
    with (DIR.parent / "chat-terms.tsv").open("w") as out:
        print("term", *sources, sep="\t", file=out)
        for word in sorted(total, key=lambda w: (-total[w], w)):
            if total[word] >= 3:
                print(word, *(c[word] for c in sources.values()), sep="\t", file=out)
