"""Replay fixed inputs twice. Change only the available text before the caret."""

from collections import Counter, defaultdict
import json
import sys
import numpy as np
from general.eval import Predictor, direct
from general.prepare_data import ROOT, BASE


def records():
    for path in [BASE.parent / "lccc/test.tsv", BASE / "aligned.tsv"]:
        for line in path.read_text().splitlines():
            part, keys, text, *_ = line.split("\t")
            if part == "test":
                yield keys, text
    for line in (ROOT / "data/cases.tsv").read_text().splitlines():
        _, keys, text = line.split("\t")
        yield keys, text


def spans(inputs):
    rng = np.random.default_rng(72)
    for k, t in inputs:
        start = int(rng.integers(1, len(t)))
        end = int(rng.integers(start + 1, len(t) + 1))
        yield t[:start], k[2 * start : 2 * end], t[start:end]


def replay(checkpoint="cursor-v2"):
    p = Predictor(checkpoint)
    cases = list(records())
    for k, t in cases:
        print("full", "", k, direct(p.scores(k), 1)[0], t, sep="\t")
    for left, k, t in spans(cases):
        for label, keys in [("complete", k), ("partial", k[:-1])]:
            print(label, left, keys, direct(p.scores(keys, left), 1)[0], t, sep="\t")


def unseen(tests):
    # Exclude exact visible prefix+answer spans occurring anywhere in training.
    missing = {left[-8:] + t for left, _, t in tests}
    lengths = {len(t) for t in missing}
    for path in [
        BASE / "aligned.tsv",
        BASE / "mdn.tsv",
        BASE.parent / "lccc/social.tsv",
    ]:
        for line in path.read_text().splitlines():
            cols = line.split("\t")
            if path.name == "mdn.tsv":
                text = cols[1]
            elif cols[0] == "train":
                text = cols[2]
            else:
                continue
            for n in lengths:
                if n > len(text):
                    continue
                for i in range(len(text) - n + 1):
                    missing.discard(text[i : i + n])
    return missing


def main():
    p = Predictor("cursor-v2")
    base = Predictor("social-v1")
    cases = list(records())
    report = defaultdict(Counter)
    bylen = defaultdict(list)
    tests = list(spans(cases))
    novel = unseen(tests)
    for left, k, t in tests:
        bylen[len(left)].append(left)
    for k, t in cases:
        res = report["full"]
        res["n"] += 1
        options = direct(p.scores(k))
        res["v1"] += direct(base.scores(k), 1) == [t]
        res["v2"] += options[:1] == [t]
        res["v2_top3"] += t in options[:3]
        res["v2_top9"] += t in options
    for (left, k, t), (whole, _) in zip(tests, cases, strict=True):
        prev = bylen[len(left)]
        shuffled = prev.pop()
        for name, keys in [("complete", k), ("partial", k[:-1])]:
            a, b, c = [direct(p.scores(keys, x)) for x in ("", left, shuffled)]
            left_keys = whole[2 * max(0, len(left) - 8) : 2 * len(left)]
            phonetic = direct(p.scores(left_keys + keys)[-len(t) :], 1)
            groups = [name, name + ("_one" if len(t) == 1 else "_multi")]
            if left[-8:] + t in novel:
                groups.append(name + "_unseen")
            for group in groups:
                res = report[group]
                res["n"] += 1
                res["empty"] += a[:1] == [t]
                res["left"] += b[:1] == [t]
                res["left_keys"] += phonetic == [t]
                res["other"] += c[:1] == [t]
                res["empty3"] += t in a[:3]
                res["left3"] += t in b[:3]
                res["gained"] += b[:1] == [t] and a[:1] != [t]
                res["lost"] += b[:1] != [t] and a[:1] == [t]
    report["epoch"] = json.loads((ROOT / "results/cursor-training.json").read_text())[
        "best_epoch"
    ]
    out = json.dumps(report, indent=2)
    print(out)
    dest = ROOT / "results/cursor-eval.json"
    dest.write_text(out + "\n")


if __name__ == "__main__":
    replay(*sys.argv[2:]) if sys.argv[1:2] == ["--replay"] else main()
