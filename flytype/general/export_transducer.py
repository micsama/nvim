"""Pack transduce-adapt weights in the native inference order, without PyTorch."""
import json
from math import log1p
from pathlib import Path
import sys

import numpy as np
from safetensors.numpy import load_file

from general.key_actions import Alphabet, OUT
from general.key_lexicon import Hints


def export(dest):
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    assert len(abc.tokens) == 7995
    weights = load_file(OUT / "transduce-adapt/model.safetensors")
    with (dest / "joint.bin").open("wb") as f:
        def tensor(name):
            v = weights.pop(name)
            assert v.dtype == np.float32 and np.isfinite(v).all()
            v.tofile(f)

        def layer(name, sep="."):
            for part in ("weight", "bias"):
                tensor(name + sep + part)

        tensor("keys.symbols.weight")
        tensor("keys.pos.weight")
        layer("keys.noise")
        tensor("english.weight")
        for i in range(8):
            p = f"keys.layers.{i}."
            layer(p+"norm1")
            layer(p+"self_attn.in_proj", "_")
            layer(p+"self_attn.out_proj")
            layer(p+"norm2")
            layer(p+"linear1")
            layer(p+"linear2")
        layer("keys.norm")
        tensor("history.embed.weight")
        tensor("history.position.weight")
        for i in range(4):
            p = f"history.blocks.{i}."
            for name in ("norm", "qkv", "proj", "ff.0", "ff.1", "ff.3"):
                layer(p+name)
        for name in ("history.norm", "fuse.0", "fuse.2", "keys.out", "history.out"):
            layer(name)
        assert not weights and f.tell() == 25045751 * 4
    words = {k: log1p(n)/5 for k, (_, n) in Hints().words.items()}
    meta = dict(tokens=abc.tokens, readings=abc.choices, english=words)
    (dest / "joint.json").write_text(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    export(Path(sys.argv[1]))
