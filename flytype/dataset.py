"""No IME dependency. Targets are aligned with the actual observed keys."""

import json
import random
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
SKIP, COPY, EMIT = range(3)
VOCAB = 8192
FIRST_HAN = 128
MAX_CONTEXT = 24
MAX_KEYS = 96
ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
XY = {
    c: (x + (0, 0.25, 0.75)[y], y)
    for y, row in enumerate(ROWS)
    for x, c in enumerate(row)
}
NEIGHBORS = {
    c: [d for d, (u, v) in XY.items() if 0 < (x - u) ** 2 + (y - v) ** 2 < 1.6]
    for c, (x, y) in XY.items()
}
ERRORS = ("replace", "transpose", "missing", "extra")


def read_rows(path):
    rows = [
        json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()
    ]
    groups = {s: [r for r in rows if r["split"] == s] for s in ("train", "dev", "test")}
    if not groups["dev"]:
        docs = sorted({r["doc"] for r in groups["train"]})
        if len(docs) < 2:
            raise ValueError("Provide dev or at least two training documents")
        groups["dev"] = [r for r in groups["train"] if r["doc"] == docs[-1]]
        groups["train"] = [r for r in groups["train"] if r["doc"] != docs[-1]]
    seen, files = set(), set()
    for split, chunk in groups.items():
        if not chunk:
            raise ValueError(f"Empty split {split}")
        names = {r["doc"] for r in chunk}
        keys = {r["keys"].lower() for r in chunk}
        if seen & keys or files & names:
            raise ValueError("Document or keystream leakage across splits")
        seen |= keys
        files |= names
    return groups


def vocabulary(train):
    # No test text, word list or phonetic candidate tables enter this mapping.
    han = sorted({c for row in train for c in row["target"] if "一" <= c <= "鿿"})
    if len(han) > VOCAB - FIRST_HAN:
        raise ValueError("Expand the alphabet for this corpus")
    gb = [
        bytes([a, b]).decode("gb2312", "ignore")
        for a in range(0xB0, 0xF8)
        for b in range(0xA1, 0xFF)
    ]
    han = list(
        dict.fromkeys(
            han + [c for c in gb if c] + list(map(chr, range(0x4E00, 0xA000)))
        )
    )
    return [chr(i) for i in range(FIRST_HAN)] + han[: VOCAB - FIRST_HAN]


def units(row):
    # The previous lab lowercased Latin keys. Restore the exact spelling for COPY.
    result = []
    for text, code in row["alignment"]:
        if text.isascii():
            if not text.isalnum() or text.lower() != code.lower():
                raise ValueError(text)
            result.extend((c, c) for c in text)
        elif len(text) == 1 and len(code) == 2 and code.isascii() and code.isalpha():
            result.append((text, code.lower()))
        else:
            raise ValueError((text, code))
    if "".join(c for c, _ in result) != row["target"].replace(" ", ""):
        raise ValueError("Misaligned target")
    if "".join(k for _, k in result).lower() != row["keys"].lower():
        raise ValueError("Misaligned keys")
    return result


def corrupt(code, kind, rng):
    i = rng.randrange(2)
    if kind == "missing":
        return code[1 - i]
    if kind == "transpose":
        return code[::-1]
    alt = rng.choice(NEIGHBORS[code[i]])
    return code[:i] + alt + code[i + int(kind == "replace") :]


def sample(parts, rng, kind=None, augment=False):
    parts = parts.copy()
    context = ""
    if augment and len(parts) > 2 and rng.random() < 0.35:
        cut = rng.randrange(1, len(parts) - 1)
        context = "".join(c for c, _ in parts[:cut])[-MAX_CONTEXT:]
        parts = parts[cut:]
    # Random key prefixes supervise only completed characters. A half syllable
    # has no future target. No information about future keys reaches the model.
    pending = ""
    if augment and rng.random() < 0.25:
        end = rng.randrange(1, len(parts) + 1)
        parts = parts[:end]
        if len(parts[-1][1]) == 2 and rng.random() < 0.5:
            pending = parts.pop()[1][0]
    indices = [
        i
        for i, (c, k) in enumerate(parts)
        if not c.isascii() and (kind != "transpose" or k[0] != k[1])
    ]
    if indices and kind:
        idx = rng.choice(indices)
        c, code = parts[idx]
        parts[idx] = c, corrupt(code, kind, rng)
    keys = "".join(k for _, k in parts) + pending
    labels = []
    for c, k in parts:
        labels.extend([(SKIP, "")] * (len(k) - 1))
        labels.append((COPY if c.isascii() else EMIT, c))
    if pending:
        labels.append((SKIP, ""))
    return context, keys, labels


def features(context, keys, mapping):
    if not keys or len(keys) > MAX_KEYS or not (keys.isascii() and keys.isalnum()):
        raise ValueError(f"Expect 1–{MAX_KEYS} ASCII letters/digits")
    ctx = [mapping.get(c, 1) for c in context[-MAX_CONTEXT:]]
    ids = ctx + list(keys.encode("ascii"))
    # Sliding bigrams, never fixed 2-key segmentation. Odd offsets survive edits.
    pairs = [0] * (len(ctx) + 1)
    for a, b in zip(keys.lower(), keys.lower()[1:]):
        pairs.append(
            1 + (ord(a) - 97) * 26 + ord(b) - 97 if a.isalpha() and b.isalpha() else 0
        )
    positions = list(range(128 - len(ctx), 128)) + list(range(len(keys)))
    return ids, pairs, positions


def batches(records, mapping, size, seed, training=False, noise=0.18, fixed_error=None):
    rng = random.Random(seed)
    buckets = {}
    for parts in records:
        kind = rng.choice(ERRORS) if training and rng.random() < noise else fixed_error
        item = sample(parts, rng, kind, training)
        width = ((len(item[0]) + len(item[1]) + 15) // 16) * 16
        buckets.setdefault(width, []).append(item)
    groups = []
    for width, items in buckets.items():
        if training:
            rng.shuffle(items)
        groups.extend((width, items[i : i + size]) for i in range(0, len(items), size))
    if training:
        rng.shuffle(groups)
    for width, items in groups:
        data = np.zeros((5, len(items), width), dtype=np.int32)
        data[3].fill(-1)
        for i, (ctx, keys, labels) in enumerate(items):
            n = len(ctx) + len(keys)
            data[:3, i, :n] = features(ctx, keys, mapping)
            for j, (op, char) in enumerate(labels, len(ctx)):
                data[3, i, j] = op
                if op == EMIT:
                    data[4, i, j] = mapping.get(char, 1)
        yield data, items
