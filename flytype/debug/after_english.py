"""Compare short Chinese conversions with and without a preceding English word."""
import argparse
from itertools import islice
import json
from pathlib import Path
import random
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def inserted():
    words = ("agent codex github docker python api bug commit prompt token model nvim "
             "readme json claude git mac linux cpu gpu ui app sdk wifi ok").split()
    rows = [(r["text"], r["keys"]) for r in map(json.loads, (ROOT/"data/corpus/tech/dev.jsonl").open())]
    for line in (ROOT/"data/corpus/lccc/dev.tsv").open():
        _, keys, text = line.rstrip("\n").split("\t")
        rows.append((text, keys))
    rng = random.Random(7)
    rng.shuffle(rows)
    for text, keys in rows:
        if len(text) < 4 or len(keys) != 2*len(text) or not all(c >= "\u4e00" for c in text):
            continue
        n = rng.choice([1, 1, 2])
        i = rng.randrange(2, len(text)-n+1)
        yield text[:i], rng.choice(words), keys[2*i:2*i+2*n], text[i:i+n]


def engineering(source="engineering"):
    # First real Latin-to-Han transition per validation fragment. Use its original reading.
    rng = random.Random(206)
    switch = source in ("dev", "transfer")
    folder = "key-actions/context-data/mixed" if switch else "engineering"
    for row in map(json.loads, (ROOT/f"private/{folder}/{source}.jsonl").open()):
        if switch:
            left, text = row["left"], row["target"]
        else:
            left = ""
            text, = row["targets"]
        m = re.search(r"([a-z]+)([一-鿿]{1,2})", text)
        if m:
            a, b = m.span(1)
            off = b + sum(not c.isascii() for c in text[:b])
            n = rng.randint(1, len(m[2]))
            keys = row["keys"][off:off+2*n]
            # Some switch windows stop on an initial. Compare full syllables only.
            if not switch or len(keys) == 2*n:
                yield left + text[:a], m[1], keys, text[b:b+n]


def predict(resources, queries):
    inp = "".join(f"{left}\t{keys}\n" for left, keys in queries)
    out = subprocess.run([ROOT/"build/CursorCheck", resources, "--predict"],
                         input=inp, stdout=subprocess.PIPE, text=True, check=True)
    return dict(zip(queries, (json.loads(s)[0] for s in out.stdout.splitlines()), strict=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resources")
    parser.add_argument("count", nargs="?", type=int)
    corpus = parser.add_mutually_exclusive_group()
    corpus.add_argument("--engineering", action="store_const", const="engineering", help="same projects, other documents")
    corpus.add_argument("--projects", action="store_const", const="projects", dest="engineering", help="other projects")
    corpus.add_argument("--switch-docs", choices=("dev", "transfer"), dest="engineering",
                        help="held-out articles or course projects for the W2 word trial")
    args = parser.parse_args()
    if args.engineering:
        rows = list(islice(engineering(args.engineering), args.count))
    else:
        rows = list(islice(inserted(), args.count or 600))
    names = dict(line.rstrip().split("\t") for line in (ROOT/"data/english-names.tsv").open()) if args.engineering else {}
    queries = dict.fromkeys((left+w, k) for left, word, k, _ in rows for w in ("", word, names.get(word, word)))
    first = predict(args.resources, queries)
    for n in (1, 2):
        group = [r for r in rows if len(r[-1]) == n]
        plain = sum(first[left, k] == t for left, w, k, t in group)
        english = sum(first[left+w, k] == t for left, w, k, t in group)
        latin = sum(any(c.isascii() and c.isalpha() for c in first[left+w, k]) for left, w, k, t in group)
        line = f"{n} 字  {len(group)} 条  无英文前文 {plain}  有英文前文 {english}  首选含字母 {latin}"
        if names:
            formatted = sum(first[left+names.get(w, w), k] == t for left, w, k, t in group)
            line += f"  英文前文按表改写 {formatted}"
        print(line)
    bad = ((left, w, k, t) for left, w, k, t in rows if first[left+w, k] != t and first[left, k] == t)
    for left, w, k, t in islice(bad, 8):
        print("  ", left[-4:]+w, k, "→", first[left+w, k], "应为", t)
