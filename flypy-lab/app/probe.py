"""Run from flypy-lab. Keep feedback separate from the build and benchmark."""
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from prepare import convert


def examples():
    for word in Path("app/idiom-check.txt").read_text().split():
        yield "idioms", convert(word)["keys"], word
    for line in Path("data/examples.jsonl").open():
        item = json.loads(line)
        if item["split"] != "test":
            continue
        pairs = item["alignment"]
        for size in (2, 4):
            for i in range(len(pairs) - size + 1):
                window = pairs[i : i + size]
                if all("一" <= c <= "鿿" and len(c) == 1 for c, _ in window):
                    yield ("mdn" + str(size), "".join(k for _, k in window),
                           "".join(c for c, _ in window))
    for keys in ["cc", "wocc", "didi", "dididi", "hzhz", "hajimi", "vfdujxdu", "hjmagslc"]:
        yield "probe", keys, "?"


if __name__ == "__main__":
    for row in dict.fromkeys(examples()):
        print(*row, sep="\t")
