"""Public dev probes for end-to-end lexicon models. Keep added words in memory."""
import argparse
from collections import Counter, defaultdict
import json
from statistics import median

import numpy as np
import torch

from general.check_new_words import held_out, DATA
from general.check_span import cases
from general.check_switch import copy_cases
from general.key_actions import OUT
from general.key_lexicon import Hints
from general.key_memory import load

PROBE = OUT / "lex-probe.jsonl"


def other_training():
    # Exclude all additional source texts used by the direct and switch checkpoints.
    for name in ("extra", "more", "balanced"):
        for line in (DATA / (name+".tsv")).open():
            yield line.rstrip().split("\t")[2]
    # A raw token inside a longer document can also occur alone in a training window.
    from general.key_actions import Alphabet, START
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    for split in ("direct-data", "switch-data"):
        with np.load(OUT / split / "rows.npz") as data:
            for k in data.files:
                rows = data[k][:, 0]
                for ids in rows:
                    left = ids[:np.argmax(ids == START)]
                    yield "".join(abc.tokens[c] for c in left)


def prepare():
    rows = held_out(Hints(), additional=other_training())
    print(Counter(row[0] for row in rows))
    with PROBE.open("w") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=f)


def run(net, queries, words=True):
    for i in range(0, len(queries), 32):
        for ranked in net.search(queries[i:i+32], words=words):
            yield [t for _, t, *_ in ranked]


def measure(counts, before, after, gold):
    a, b = before[0] in gold, after[0] in gold
    counts.update(n=1, before=int(a), after=int(b), gain=int(b and not a),
                  lost=int(a and not b), before3=int(not gold.isdisjoint(before)),
                  after3=int(not gold.isdisjoint(after)))


def standard(net):
    from general.check_dialogue import DEV, read
    rows = list(cases(False)) + list(copy_cases(net.abc))
    words = Hints().words
    rows += [("collision", r["left"], r["keys"], set(r["targets"]))
             for r in read(DEV / "dev.jsonl") if r["left"] and r["keys"] in words]
    qs = [(left, raw) for _, left, raw, _ in rows]
    stats = defaultdict(Counter)
    for row, before, after in zip(rows, run(net, qs, False), run(net, qs), strict=True):
        group, _, raw, gold = row
        keys = [group]
        if group.startswith("mixed-dev/"):
            keys.append("mixed")
        elif not group.startswith("copy-") and group != "collision":
            keys.append("dialogue")
        for k in keys:
            measure(stats[k], before, after, gold)
        if group == "collision":
            stats[group].update(latin_before=int(before[0]==raw), latin_after=int(after[0]==raw))
    for k, v in sorted(stats.items()):
        print(k, json.dumps(v), flush=True)


def at_offset(text, word, start):
    offset = 0
    for i, c in enumerate(text):
        if offset == start:
            return text.startswith(word, i)
        offset += 1 if c.isascii() else 2
    return False


def added(net):
    rows = [json.loads(line) for line in PROBE.open()]
    queries = [(r[1], r[2]) for r in rows]
    base = list(run(net, queries))
    lex = Hints()
    han, en = int(median(n for _,_,n in lex.pairs)), int(median(n for _,n in lex.words.values()))
    for group, _, _, _, word, code, _ in rows:
        if group == "han":
            lex.pairs.append((word, code, han))
        if group == "english":
            lex.words[word] = [word, en]
    net.set_lexicon(lex)
    stats = defaultdict(Counter)
    for row, before, after in zip(rows, base, run(net, queries), strict=True):
        group, _, raw, gold, word, code, start = row
        counters = stats[group]
        measure(counters, before, after, {gold})
        counters["changed"] += int(before[0] != after[0])
        if word:
            hits = net.matches.lookup(raw)[start]
            entries = net.matches.entries[hits]
            counters["retrieved"] += int(any(
                e[0] == 0 and e[1] == len(code) and e[3] == net.abc.ids[word[0]]
                and e[4] == net.abc.ids[word[-1]] and e[5] == int(group == "english") for e in entries))
            counters["term_before"] += int(at_offset(before[0], word, start))
            counters["term_after"] += int(at_offset(after[0], word, start))
    for k, v in sorted(stats.items()):
        print("added", k, json.dumps(v), flush=True)


def bench(net):
    import time
    from general.check_keys import probe_groups
    times = []
    for _, rows in probe_groups(6):
        for row in rows:
            raw = row["raw"].lower()
            for end in range(1, min(len(raw), 32)+1):
                start = time.perf_counter()
                net.search([("", raw[:end])])
                times.append(1000*(time.perf_counter()-start))
    print("ms P50 P95", np.percentile(times[10:], [50, 95]).round(2).tolist())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["prepare", "memory", "channels"])
    p.add_argument("--bench", action="store_true")
    args = p.parse_args()
    torch.set_num_threads(1)
    if args.mode == "prepare":
        prepare()
    else:
        net = load(args.mode)
        if args.bench:
            bench(net)
        else:
            standard(net)
            added(net)
