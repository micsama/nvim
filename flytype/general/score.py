# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["mlx-lm==0.32.2", "mlx==0.33.0"]
# ///
"""Local text scoring. Only --download needs network access."""
import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import unicodedata

MODEL = "mlx-community/Qwen3.5-2B-4bit"
REV = "674aaa7240b91e8012fcad5d791b7dfe5ba90207"
MODELS = {
    "9b": ("mlx-community/Qwen3.5-9B-4bit", "8b2b98c00a6b4d291155e4890773ca8f769aee53"),
    "2b": (MODEL, REV),
    "4b": ("mlx-community/Qwen3.5-4B-4bit", "0e7ffd5c629ef7719d4cbc04069232580bfa9d9c"),
}
DEMO = [
    (prefix, word)
    for prefix, words in [
        ("浏览器正在", ("渲染", "炫然")),
        ("这次操作比较", ("耗时", "好事")),
        ("我们需要进一步", ("优化", "有花", "油画")),
    ]
    for word in words
]


def read_rows(path):
    if path is None:
        yield from DEMO
        return
    with path.open(encoding="utf-8-sig") as src:
        for n, line in enumerate(src, 1):
            if not line.strip():
                continue
            if path.suffix.lower() == ".jsonl":
                obj = json.loads(line)
                text = obj.get("target", obj.get("text"))
                left = obj.get("left", "")
                if not isinstance(text, str) or not isinstance(left, str):
                    raise ValueError(f"invalid text or left on line {n}")
                yield left, text
            else:
                for part in re.split(r"(?<=[。！？])", line):
                    if part.strip():
                        yield "", part


def clean(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def score(model, rows, revision=REV):
    import mlx.core as mx
    import mlx.nn as nn

    # Right padding cannot change earlier causal logits. Only count target tokens.
    size = max(len(ids) for _, _, ids, _ in rows)
    x = mx.array([ids + [0] * (size - len(ids)) for _, _, ids, _ in rows])
    logits = model(x[:, :-1])
    losses = nn.losses.cross_entropy(logits.astype(mx.float32), x[:, 1:], reduction="none")
    totals = mx.stack([losses[i, start - 1:len(ids) - 1].sum()
                       for i, (_, _, ids, start) in enumerate(rows)])
    for (left, text, ids, start), total in zip(rows, totals.tolist()):
        count = len(ids) - start
        yield dict(model=revision, left=left, text=text, tokens=count,
                   nll=round(total, 6), ppl=round(math.exp(total / count), 5))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--size", choices=MODELS, default="2b")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--batch", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--limit", type=int, help="maximum new samples")
    a = parser.parse_args()
    if a.input and not a.output:
        parser.error("provide -o scores.jsonl for corpus input")
    if a.output and a.input and a.output.resolve() == a.input.resolve():
        parser.error("output must differ from input")
    if a.limit is not None and a.limit < 1:
        parser.error("limit must be positive")
    os.environ["HF_HUB_OFFLINE"] = "0" if a.download else "1"
    from mlx_lm import load
    name, revision = MODELS[a.size]
    model, tok = load(name, revision=revision)
    if a.download:
        print("Model ready", name, file=sys.stderr)
        if not a.input:
            return
    seen = set()
    out = sys.stdout
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        out = a.output.open("a+", encoding="utf-8")
        fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out.seek(0)
        for line in out:
            row = json.loads(line)
            if row["model"] != revision:
                parser.error("output uses another model")
            seen.add((row["left"], row["text"]))
        out.seek(0, 2)

    pending = []
    started = time.monotonic()
    added = skipped = rejected = 0

    def flush():
        for row in score(model, pending, revision):
            print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=out, flush=True)
        pending.clear()

    for left, text in read_rows(a.input):
        left, text = clean(left), clean(text)
        if not text or len(left) + len(text) > 256 or "\ufffd" in text:
            rejected += 1
            continue
        if (left, text) in seen:
            skipped += 1
            continue
        # Use the same boundary for competing continuations, including single-token words.
        prefix = tok.encode(left, add_special_tokens=False) if left else [tok.eos_token_id]
        ids = prefix + tok.encode(text, add_special_tokens=False)
        if len(ids) > 128 or len(ids) <= len(prefix):
            rejected += 1
            continue
        seen.add((left, text))
        pending.append((left, text, ids, len(prefix)))
        added += 1
        if len(pending) == a.batch:
            flush()
            if added % 100 == 0:
                print(added, "scored", file=sys.stderr)
        if added == a.limit:
            break
    if pending:
        flush()
    print(f"new={added} duplicate={skipped} rejected={rejected} elapsed={time.monotonic()-started:.2f}s",
          file=sys.stderr)


if __name__ == "__main__":
    main()
