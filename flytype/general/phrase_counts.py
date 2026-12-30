"""An optional, corpus-derived prior for complete idioms and lines of verse."""
import math
from collections import Counter, defaultdict
from general.scale import CACHE, DATA

PATH = CACHE / "phrase-prior.tsv"


def modern():
    for name in ("tatoeba/aligned", "lccc/social"):
        for line in (DATA / (name + ".tsv")).open():
            split, keys, text, *_ = line.rstrip().split("\t")
            if split == "train":
                yield keys, text
    for name in ("extra", "more", "balanced"):
        for line in (DATA / (name + ".tsv")).open():
            source, keys, text = line.rstrip().split("\t")
            if not source.startswith(("poetry:", "THUOCL_poem", "THUOCL_chengyu", "idiom")):
                yield keys, text


def build():
    # Count natural competitors too, so common phrases can outweigh a rare verse.
    # Only the curated collection supplies new candidates. No personal data.
    terms = defaultdict(Counter)
    for line in (CACHE / "phrases.tsv").open():
        _, keys, text = line.rstrip().split("\t")
        if len(text) >= 3:
            terms[keys][text] += 1
            terms[keys[:-1]][text] += 1
    lengths = defaultdict(set)
    for keys in terms:
        lengths[keys[:4]].add(len(keys))
    other = Counter()
    for keys, text in modern():
        for start in range(0, len(keys)-4, 2):
            for width in lengths.get(keys[start:start+4], ()):
                if start + width > len(keys):
                    continue
                code = keys[start:start+width]
                counts = terms.get(code)
                if counts:
                    word = text[start//2:(start+width+1)//2]
                    if word in counts:
                        counts[word] += 1
                    else:
                        other[code] += 1
    tmp = PATH.with_suffix(".tmp")
    with tmp.open("w") as out:
        for keys, counts in sorted(terms.items()):
            mass = sum(math.log1p(v) for v in counts.values()) + math.log1p(other[keys])
            fields = [keys]
            for text, n in counts.most_common():
                fields.extend([text, f"{math.log1p(n)/mass:.7f}"])
            print(*fields, sep="\t", file=out)
    tmp.replace(PATH)
    print("keys", len(terms), "with other spellings", len(other), "bytes", PATH.stat().st_size)


def load():
    rows = {}
    for line in PATH.open():
        key, *fields = line.rstrip().split("\t")
        rows[key] = [(word, float(p)) for word, p in zip(fields[::2], fields[1::2], strict=True)]
    return rows


def bonuses(prior, keys):
    weight = 2.8 if len(keys) % 2 == 0 else 2.3
    return [(word, p * weight) for word, p in prior.get(keys, ())]


if __name__ == "__main__":
    build()
