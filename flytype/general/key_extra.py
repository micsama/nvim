"""Additional public B-series training windows. Never read IME feedback."""
from collections import Counter
import json
import random
import re
import tarfile

import numpy as np

from general.key_actions import Alphabet, OUT, add, reserved
from general.mixed_benchmark import variants
from general.prepare import convert
from general.script_model import DATA, typed
from general.tech import ARCHIVE


def technical():
    # Match the exact article split used to produce the original training corpus.
    docs = {json.loads(line)["doc"] for line in (ARCHIVE.parent / "train.jsonl").open()}
    seen = set()
    with tarfile.open(ARCHIVE, "r|gz") as archive:
        for entry in archive:
            doc = entry.name.partition("/")[2]
            if doc not in docs:
                continue
            body = archive.extractfile(entry).read().decode()
            body = re.sub(r"\A---.*?\n---|^ *~~~.*?^ *~~~|^ *```.*?^ *```", "\n",
                          body, flags=re.S | re.M)
            body = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", body)
            body = re.sub(r"{{.*?}}|<[^>\n]*>|https?://\S+", "，", body)
            for chunk in re.findall("[一-鿿A-Za-z0-9 ]+", body):
                if re.search("[a-zA-Z0-9] +[a-zA-Z0-9]", chunk):
                    continue
                t = chunk.replace(" ", "")
                if not (3 <= len(t) <= 24 and re.search("[一-鿿]", t)
                        and re.search("[A-Za-z]", t)) or t in seen:
                    continue
                seen.add(t)
                try:
                    r = convert(t)
                except ValueError:
                    continue
                yield doc, r


def prepare():
    table = json.loads((OUT / "table.json").read_text())
    abc = Alphabet(table)
    blocked = set(reserved())
    for line in DATA.open():
        row = json.loads(line)
        if row["split"] == "dev":
            blocked.update(k for k, _ in variants(row["keys"], row["mask"]))
    counts = Counter()
    buckets = {}
    rng = random.Random(73)
    with (OUT / "extra-sources.jsonl").open("w") as manifest:
        def emit(source, style, ref, left, raw, text):
            if raw.lower() in blocked:
                return
            add(buckets, "extra", abc, left, raw, text)
            counts[source] += 1
            print(json.dumps([source, style, ref, left, raw, text], ensure_ascii=False),
                  file=manifest)

        for doc, row in technical():
            parts = row["alignment"]
            if any(not t.isascii() and t not in table.get(k, "") for t, k in parts):
                continue
            raw = typed(row)
            for half in range(2 if row["mask"].endswith("Z") else 1):
                keys = raw[:-1] if half else raw
                emit("MDN", "technical", doc, "", keys.lower(), row["target"].lower())
            if raw.lower() != raw:
                emit("MDN", "technical", doc, "", raw, row["target"])
            # A second view after committing the first Chinese segment.
            j = row["mask"].index("E")
            if j:
                emit("MDN", "technical", doc, row["target"][:j//2], raw[j:].lower(),
                     row["target"][j//2:].lower())
        print(counts, flush=True)
        # Independent modern.tsv training rows, one randomized view per utterance.
        for i, line in enumerate((DATA.parent / "modern.tsv").open()):
            ref, raw, text = line.rstrip().split("\t")
            source = ref.split(":")[0]
            n = len(text)
            start, stop = 0, n
            if rng.random() < .55:
                start = rng.randrange(n)
                stop = rng.randint(start + 1, n)
            left = text[:start] if rng.random() < .6 else ""
            last = stop*2 - (rng.random() < .4)
            keys = raw[2*start:last]
            if keys in blocked:
                continue
            style = "dialogue" if source in ("lccc", "dulemon", "crosswoz") else (
                "forum" if source == "v2ex" else "technical")
            emit(source, style, [i, ref], left, keys, text[start:stop])
    for (part, width), rows in sorted(buckets.items()):
        np.save(OUT / f"{part}-{width}.npy", np.stack(rows))
    print(counts, sum(counts.values()))


if __name__ == "__main__":
    prepare()
