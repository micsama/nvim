"""Convert public text into full and final-initial training examples."""
import argparse
from collections import Counter
import json
import random

import numpy as np

from training.corpus import benchmark
from training.corpus.domain_data import ABC, decode, training_idioms
from training.corpus.key_switch_data import DATA, DEST, held_switch_keys, personal_probes, word_breaker
from training.corpus.prepare import convert
from training.model.key_actions import OUT, add


def texts(source):
    with np.load(OUT.parent/source/"mix.npz") as parts:
        for rows in parts.values():
            for batch in decode(rows):
                yield from filter(None, batch.splitlines())


def tail():
    rng = random.Random(206)
    path = DATA/"sources/jieba/jieba-dict.txt"
    cut = word_breaker(path)
    words = {w for w, _, tag in map(str.split, path.open())
             if 2 <= len(w) <= 8 and not tag.startswith(("nr", "ns", "nt", "m"))}
    counts, picked = Counter(), {}
    # Uniformly keep one real occurrence per word until it leaves the long tail.
    for source in ("domains-v1", "everyday"):
        for text in texts(source):
            steps = cut(text)
            for i, (a, b) in enumerate(zip(steps, steps[1:])):
                word = text[a:b]
                if word not in words:
                    continue
                counts[word] += 1
                if counts[word] < 20 and rng.randrange(counts[word]) == 0:
                    picked[word] = text, steps, i
                elif counts[word] == 20:
                    del picked[word]

    for word, (text, steps, i) in picked.items():
        if counts[word] == 1:
            continue
        kind = rng.randrange(4)
        start = steps[max(0, i-1) if kind == 3 else i]
        end = steps[min(i+2, len(steps)-1) if kind == 2 else i+1]
        left = text[max(0, start-12):start] if kind else ""
        # Determine the reading before slicing out the Chinese word.
        try:
            keys = convert(text)["keys"][2*start:2*end]
        except ValueError:
            continue
        yield left, keys, text[start:end]


def engineering():
    for text in texts("engineering"):
        try:
            yield "", convert(text)["keys"], text
        except ValueError:
            continue


def rehearsal():
    # Keep one fifth of the key groups out of the extra practice, including homophones.
    terms = dict(training_idioms())
    codes = sorted({k[:-1] for k in terms.values()})
    reserved = set(random.Random(206).sample(codes, len(codes)//5))
    for row in map(json.loads, (OUT.parent/"domains-v1/proverbs.jsonl").open()):
        reserved.update((row["keys"], row["keys"][:-1]))
    terms = {word: k for word, k in terms.items() if k not in reserved and k[:-1] not in reserved}
    for word, keys in terms.items():
        yield "", keys, word

    seen = set()
    for source in ("domains-v1", "everyday"):
        for word, sentence in benchmark.matches(terms, texts(source)):
            left = sentence.rpartition(word)[0][-12:]
            if len(left) >= 2 and (left, word) not in seen:
                seen.add((left, word))
                yield left, terms[word], word


def repeated():
    # A complete utterance elsewhere is evidence that the last few words
    # make a sensible conversion on their own. Keep one real lead-in per ending.
    def utterances():
        for line in (DATA/"modern.tsv").open():
            source, keys, text = line.rstrip().split("\t")
            if source != "lccc" and len(keys) == 2*len(text):
                yield text

    candidates = {t for t in utterances() if 4 <= len(t) <= 10}
    rng = random.Random(206)
    counts, picked = Counter(), {}
    cut = word_breaker(DATA/"sources/jieba/jieba-dict.txt")
    for corpus in (utterances(), texts("domains-v1"), texts("everyday")):
        for text in corpus:
            for n in range(min(10, len(text)-2), 3, -1):
                tail = text[-n:]
                if tail not in candidates or len(text)-n not in cut(text):
                    continue
                counts[tail] += 1
                if rng.randrange(counts[tail]) == 0:
                    picked[tail] = text
                break
    for word, text in picked.items():
        left = text[:-len(word)][-12:]
        try:
            keys = convert(text)["keys"][-2*len(word):]
        except ValueError:
            continue
        yield "", keys, word
        yield left, keys, word


def prepare(base, samples):
    held = held_switch_keys()
    for path in (OUT/"runs/w2/words.jsonl", OUT.parent/"everyday/daily.jsonl"):
        for row in map(json.loads, path.open()):
            held.update((row["keys"], row["keys"][:-1]))
    reserved = personal_probes()
    buckets = {}
    for left, keys, target in samples:
        if keys in held or keys[:-1] in held or reserved.search(left+target):
            continue
        try:
            add(buckets, "switch", ABC, left, keys, target)
            if not target[-1].isascii():
                add(buckets, "switch", ABC, left, keys[:-1], target)
        except ValueError:
            continue

    with np.load(OUT/"runs"/base/"switch-data/rows.npz") as parts:
        rows = dict(parts)
    for (_, width), batch in buckets.items():
        rows[str(width)] = np.concatenate([rows[str(width)], np.stack(batch)])
    DEST.mkdir(parents=True)
    np.savez_compressed(DEST/"rows.npz", **rows)
    print("added", sum(map(len, buckets.values())), "switch", sum(map(len, rows.values())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choices = {"tail": tail, "engineering": engineering, "rehearsal": rehearsal, "repeated": repeated}
    parser.add_argument("source", choices=choices)
    parser.add_argument("--base", default="clean-switch")
    args = parser.parse_args()
    prepare(args.base, choices[args.source]())
