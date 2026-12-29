"""Offline data, split and checkpoint tests. Does not touch any IME session."""

import json
import random
from hashlib import sha256
from safetensors import safe_open
from dataset import ROOT, ERRORS, units, read_rows, features, sample, vocabulary
from prepare import convert


def verify():
    data = ROOT / "data/examples.jsonl"
    assert (
        sha256(data.read_bytes()).hexdigest()
        == "15a196f0a04b45a7c731806ae23846bd1626474d7b91811addbe6b3d0b645c42"
    )
    rows = read_rows(data)
    assert [len(rows[s]) for s in ("train", "dev", "test")] == [3566, 308, 2091]
    chars = vocabulary(rows["train"])
    assert len(chars) == len(set(chars)) == 8192
    mapping = {c: i for i, c in enumerate(chars)}
    assert convert("嗯鞥昂")["keys"] == "enegah"
    assert convert("你好")["keys"] == "nihc"
    assert convert("女儿")["keys"] == "nver"
    assert features("我", "niHc", mapping)[1] == [
        0,
        0,
        1 + 13 * 26 + 8,
        1 + 8 * 26 + 7,
        1 + 7 * 26 + 2,
    ]
    rng = random.Random(7)
    for group in rows.values():
        for record in group:
            u = units(record)
            for err in (None, *ERRORS):
                ctx, keys, labels = sample(u, rng, err)
                assert len(labels) == len(keys) and not ctx
                assert "".join(t for _, t in labels) == record["target"].replace(
                    " ", ""
                )
                if err in ("missing", "extra"):
                    assert len(keys) == len(record["keys"]) + (
                        1 if err == "extra" else -1
                    )
                if err == "replace":
                    assert (
                        sum(a != b for a, b in zip(keys.lower(), record["keys"])) == 1
                    )
            ctx, keys, labels = sample(u, rng, None, True)
            assert len(labels) == len(keys)
            assert record["target"].replace(" ", "").endswith("".join(c for c, _ in u))
            assert len(features(ctx, keys, mapping)[0]) <= 128
    files = list((ROOT / "checkpoints").glob("*/model*.safetensors"))
    for path in files:
        with safe_open(path, framework="numpy") as f:
            assert "tokens.weight" in f.keys() and "action.weight" in f.keys()
            assert f.get_tensor("action.weight").shape[0] == 3
        assert json.loads((path.parent / "tokenizer.json").read_text()) == chars
    print(
        "PASS: 5965 samples, splits, Xiaohe, noisy alignments,",
        len(files),
        "SafeTensors files",
    )


if __name__ == "__main__":
    verify()
