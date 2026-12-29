"""Paired comparison. No online changes to model weights."""

import experiment as e
from prepare import encode, convert
from pypinyin.constants import PINYIN_DICT
from pypinyin.contrib.tone_convert import to_normal
from pathlib import Path
from collections import Counter
import json
from time import perf_counter_ns

root = Path(__file__).resolve().parents[1]


def allowed():
    codes = set()
    for ps in set(PINYIN_DICT.values()):
        for p in ps.split(","):
            try:
                k = encode(to_normal(p))
            except (ValueError, IndexError):
                continue
            if len(k) == 2 and k.isascii() and k.isalpha():
                codes.add(k)
    return codes


def run():
    rows = [
        json.loads(x) for x in (root / "data/examples.jsonl").read_text().splitlines()
    ]
    tr = [r for r in rows if r["split"] == "train"]
    te = [r for r in rows if r["split"] == "test"]
    vocab = {r["keys"][a:b] for r in tr for a, b in e.spans(r["mask"])}
    legal = allowed()
    print("legal", len(legal))
    assert all(
        r["keys"][i : i + 2] in legal
        for r in tr + te
        for a, b in e.spans(r["mask"].translate(str.maketrans("EZ", "ZE")))
        for i in range(a, b, 2)
    )
    base = json.loads((root / "models/segmenter.json").read_text())
    for rule in [False, True]:
        m = dict(base, vocab=vocab.copy())
        if rule:
            for a in "abcdefghijklmnopqrstuvwxyz":
                for b in "abcdefghijklmnopqrstuvwxyz":
                    if a + b not in legal:
                        m["weights"]["zk" + a + "k" + b] = -1e9
        for memory in [False, True]:
            print("legal filter", rule, "per-document memory", memory)
            last = None
            c = Counter()
            times = []
            for r in te:
                if last != r["doc"]:
                    last = r["doc"]
                    m["vocab"] = vocab.copy()
                x = r["keys"]
                y = r["mask"]
                start = perf_counter_ns()
                z = e.predict(x, m)
                times.append((perf_counter_ns() - start) / 1e6)
                gold, pred = e.spans(y), e.spans(z)
                c["correct_spans"] += len(gold & pred)
                c["true_spans"] += len(gold)
                c["pred_spans"] += len(pred)
                c["mixed_exact" if gold else "zh_exact"] += int(y == z)
                c["mixed" if gold else "zh"] += 1
                for i, j in gold:
                    label = "seen" if x[i:j] in vocab else "new"
                    c[label] += 1
                    c[label + "_correct"] += int((i, j) in pred)
                if memory:
                    m["vocab"].update(x[i:j] for i, j in gold)
            print(dict(c))
            print(
                "span_F1 %.2f%% mixed_exact %.2f%% zh_false_english %.2f%%"
                % (
                    200 * c["correct_spans"] / (c["true_spans"] + c["pred_spans"]),
                    100 * c["mixed_exact"] / c["mixed"],
                    100 * (1 - c["zh_exact"] / c["zh"]),
                )
            )
            print(
                "segmentation only (ms) p50 p95 p99",
                *[
                    round(sorted(times)[int(q * len(times))], 4)
                    for q in (0.5, 0.95, 0.99)
                ],
            )
    for t in (
        "我希望外壳用起来和macOS原生输入法差不多",
        "用Go写",
        "路过这里",
        "这个UI",
        "时间",
        "这个PR先别merge",
        "用AI写",
        "我爱你",
        "这个bug修好了",
    ):
        r = convert(t)
        x = r["keys"]
        m["vocab"] = vocab.copy()
        before = e.predict(x, m)
        m["vocab"].update(["go", "ui", "pr", "merge", "macos", "ai", "bug"])
        print(
            t, x, "target", r["mask"], "no terms", before, "with terms", e.predict(x, m)
        )


if __name__ == "__main__":
    run()
