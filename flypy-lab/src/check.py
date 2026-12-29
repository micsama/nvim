"""Compare vocabulary strategies on development articles and fresh held-out articles."""

from variants import allowed
import experiment as e
from experiment import root
from prepare import clauses, convert
from risk import collisions
from random import Random
import json, hashlib, re
from time import perf_counter_ns


def documents(rows):
    seen = {r["keys"] for r in rows}
    extra = []
    with (root / "data/confirm.tsv").open("w") as log:
        for f in sorted((root / "data/confirm").rglob("*.md")):
            doc = f.relative_to(root / "data/confirm").with_suffix("").as_posix()
            url = (
                "https://github.com/mdn/translated-content/blob/main/files/zh-cn/web/"
                + doc
                + "/index.md"
            )
            print(
                doc, url, hashlib.sha256(f.read_bytes()).hexdigest(), sep="\t", file=log
            )
            for r in clauses(f):
                if r["keys"] in seen:
                    continue
                seen.add(r["keys"])
                extra.append(dict(r, doc=doc, split="confirm"))
    return extra


def model():
    m = json.loads((root / "models/segmenter.json").read_text())
    legal = allowed()
    for a in "abcdefghijklmnopqrstuvwxyz":
        for b in "abcdefghijklmnopqrstuvwxyz":
            if a + b not in legal:
                m["weights"]["zk" + a + "k" + b] = -1e9
    return m


def setup():
    rows = [
        json.loads(x) for x in (root / "data/examples.jsonl").read_text().splitlines()
    ]
    c = collisions(rows)
    js = set((root / "data/js-words.txt").read_text().splitlines())
    base = model()
    original = set(base["vocab"])
    gated = original | {w for w in js if not c[w]}
    return rows, base, {"base": original, "JS": original | js, "gated": gated}


def simulate(te, base, vocab, p):
    n = sum("E" in r["mask"] for r in te)
    nz = len(te) - n
    cache = {}
    scores = []
    errors = []
    f1 = []
    spans = []
    for seed in range(30 if p == 0.25 else 1):
        rng = Random(seed)
        last = None
        right = fp = tp = ng = np = 0
        for r in te:
            if last != r["doc"]:
                last = r["doc"]
                extra = set()
            x = r["keys"]
            gold = e.spans(r["mask"])
            key = (x, tuple(sorted(w for w in extra if w in x)))
            if key not in cache:
                m = dict(base, vocab=vocab | extra)
                cache[key] = e.spans(e.predict(x, m))
            pred = cache[key]
            if gold:
                right += gold == pred
            elif pred:
                fp += 1
            tp += len(gold & pred)
            np += len(pred)
            ng += len(gold)
            for i, j in sorted(gold):
                if rng.random() < p:
                    extra.add(x[i:j])
        scores.append(right)
        errors.append(fp)
        f1.append(200 * tp / (np + ng))
        spans.append(ng)
    avg = lambda xs: sum(xs) / len(xs)
    print(
        f"feedback {p:4} | mixed {avg(scores):6.1f}/{n} ({avg(scores) * 100 / n:.2f}%) | zh errors {avg(errors):5.1f}/{nz} ({avg(errors) * 100 / nz:.2f}%) | span F1 {avg(f1):.2f}% on {ng} true spans"
    )


def demo():
    rows, m, vocabs = setup()
    print("Gated extra terms:", sorted(vocabs["JS"] - vocabs["gated"]))
    for text in (
        "我希望外壳用起来和macOS原生输入法差不多",
        "那么这个方法可用吗",
        "这个对象的keys",
        "用Go写",
        "这个PR先别merge",
    ):
        x = convert(text)["keys"]
        print(text, x)
        for k in ["JS", "gated"]:
            v = vocabs[k] | {"macos", "pr", "merge", "go"}
            mask = e.predict(x, dict(m, vocab=v))
            print(k, [x[i:j] for i, j in sorted(e.spans(mask))])
    for label, te in [
        ("development", [r for r in rows if r["split"] == "test"]),
        ("confirm", documents(rows)),
    ]:
        print(label, len(te), len({r["doc"] for r in te}))
        if not te:
            continue
        for k, v in vocabs.items():
            print(k, len(v))
            for p in (0, 0.25, 1):
                simulate(te, m, v, p)
        mm = dict(m, vocab=vocabs["gated"])
        times = []
        for r in te:
            x = r["keys"]
            t = perf_counter_ns()
            e.predict(x, mm)
            times.append((perf_counter_ns() - t) / 1e6)
        print(
            "no cache, segmentation only (ms) p50 p95 p99",
            *[round(sorted(times)[int(q * len(times))], 4) for q in (0.5, 0.95, 0.99)],
        )


if __name__ == "__main__":
    demo()
