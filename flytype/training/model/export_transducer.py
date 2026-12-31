"""Pack transducer weights in the native inference order, without PyTorch."""
import argparse
import json
from math import log1p
from pathlib import Path
import shutil

import numpy as np
from safetensors.numpy import load_file

from training.model.key_actions import Alphabet, OUT, RUN
from training.model.key_lexicon import Hints
from training.model.joint_quant import packed


def export(dest, model="transduce-adapt", bits=32):
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    assert len(abc.tokens) == 7995
    path = RUN / model / "model.safetensors"
    weights = load_file(path if path.exists() else OUT / model / "model.safetensors")
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "joint.bin").open("wb") as f:
        def tensor(name):
            v = weights.pop(name)
            assert v.dtype == np.float32 and np.isfinite(v).all()
            packed(v, bits).tofile(f)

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
        assert f.tell() == {32: 100183004, 8: 26219804, 4: 13762844}[bits]
    if model.startswith("transduce-phrases"):
        from training.model.joint_lexicon import PUBLIC
        with (dest / "phrases.bin").open("wb") as f:
            for prefix in ("query", "score.0", "score.2"):
                layer("phrases."+prefix)
            assert f.tell() == 5769 * 4
        shutil.copyfile(PUBLIC, dest / "public.tsv")
    assert not weights
    words = {k: log1p(n)/5 for k, (_, n) in Hints().words.items()}
    meta = dict(tokens=abc.tokens, readings=abc.choices, english=words, model=model, bits=bits)
    (dest / "joint.json").write_text(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--model", choices=["transduce-"+name+suffix for name in ("adapt","phrases")
                                             for suffix in ("","-lccc")]+["transduce-phrases-lccc-qat"],
                        default="transduce-adapt")
    parser.add_argument("--bits", type=int, choices=(4,8,32), default=32)
    export(**vars(parser.parse_args()))
