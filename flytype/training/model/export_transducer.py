"""Pack transducer weights in the native inference order, without PyTorch."""
import argparse
import json
from math import log1p
from pathlib import Path
import shutil

import numpy as np
from safetensors.numpy import load_file

from training.model.key_actions import Alphabet, OUT, ROOT, RUN
from training.model.key_lexicon import Hints
from training.model.joint_quant import packed, restored


def export_words(dest, embeddings):
    """Precompute each character's projection once, using the deployed INT4 rows."""
    weights = load_file(RUN / "paths/model.safetensors")

    def pop(key):
        w = weights.pop("paths." + key)
        assert w.dtype == np.float32 and np.isfinite(w).all()
        return w

    with (dest/"word.bin").open("wb") as f:
        vectors = np.tanh(5*embeddings @ pop("word.weight").T + pop("word.bias"))
        vectors.tofile(f)
        for layer in ("query", "hidden", "out"):
            for part in ("weight", "bias"):
                pop(f"{layer}.{part}").tofile(f)
        assert f.tell() == (7995*16 + 769*24 + 30*48 + 49*4)*4
    assert not weights


def export(dest, model="transduce-adapt", bits=32, english_parts=None, word_reader=False,
           path_prefix=False):
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    assert len(abc.tokens) == 7995
    path = RUN / model / "model.safetensors"
    weights = load_file(path if path.exists() else OUT / model / "model.safetensors")
    layers = sum(k.endswith("norm1.weight") for k in weights if k.startswith("keys."))
    blocks = sum(k.endswith(".qkv.weight") for k in weights if k.startswith("history."))
    width = weights["history.embed.weight"].shape[1]
    boundary = "boundary.w" in weights
    dest.mkdir(parents=True, exist_ok=True)
    if word_reader:
        if model != "transduce-phrases-context-joint-qat" or bits != 4 or width != 384:
            raise ValueError("word reader requires the context-tuned INT4 model")
        export_words(dest, restored(weights["history.embed.weight"], bits))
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
        for i in range(layers):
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
        for i in range(blocks):
            p = f"history.blocks.{i}."
            for name in ("norm", "qkv", "proj", "ff.0", "ff.1", "ff.3"):
                layer(p+name)
        for name in ("history.norm", "fuse.0", "fuse.2", "keys.out", "history.out"):
            layer(name)
        if (layers, width, blocks) == (8, 256, 4):
            assert f.tell() == {32: 100183004, 8: 26219804, 4: 13762844}[bits]
        if boundary:
            for name in ("boundary.w", "boundary.b", "boundary.v"):
                weights.pop(name).tofile(f)
    if model.startswith("transduce-phrases"):
        from training.model.joint_lexicon import PUBLIC
        with (dest / "phrases.bin").open("wb") as f:
            for prefix in ("query", "score.0", "score.2"):
                layer("phrases."+prefix)
            assert f.tell() == ((384+width+1)*8 + 19*32 + 33) * 4
        shutil.copyfile(PUBLIC, dest / "public.tsv")
    assert not weights
    words = {k: log1p(n)/5 for k, (_, n) in Hints().words.items()}
    names = dict(line.split("\t") for line in (ROOT/"data/english-names.tsv").read_text().splitlines())
    meta = dict(tokens=abc.tokens, readings=abc.choices, english=words, names=names, model=model, bits=bits,
                layers=layers, width=width, blocks=blocks)
    if english_parts is not None:
        counts = json.loads(english_parts.read_text())
        meta["englishParts"] = {k: log1p(n)/5 for k,n in counts.items() if k not in words}
    if boundary:
        meta["endWeight"] = .5
    if word_reader:
        meta["wordReader"] = True
    if path_prefix:
        meta["pathPrefix"] = True
    edits = RUN/"key-edits/model.safetensors"
    if edits.exists():
        from training.model.key_edits import LETTERS, NEAR
        repair = load_file(edits)
        tensors = ["emb"] + [f"{part}{i}" for i in range(6) for part in "kbgh"] + ["out", "bias"]
        with (dest/"edits.bin").open("wb") as f:
            for name in tensors:
                repair.pop("repair."+name).tofile(f)
        assert not repair
        meta["neighbors"] = [NEAR[c] for c in LETTERS]
    (dest / "joint.json").write_text(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--model", default="transduce-adapt")
    parser.add_argument("--bits", type=int, choices=(4,8,32), default=32)
    parser.add_argument("--english-parts", type=Path, help="experimental training-only identifier counts")
    parser.add_argument("--word-reader", action="store_true", help="shared public and personal word reader")
    parser.add_argument("--path-prefix", action="store_true", help="show a prefix by expected savings")
    export(**vars(parser.parse_args()))
