"""Export a public model for Accelerate."""

import json
import sys
import argparse
from pathlib import Path
from array import array
import struct
import shutil

ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser()
parser.add_argument("--cursor", action="store_true")
parser.add_argument("--checkpoint", type=Path)
parser.add_argument("--out", type=Path)
parser.add_argument("--lattice",type=Path)
parser.add_argument("--phrases", action="store_true")
parser.add_argument("--words", action="store_true")
args = parser.parse_args()
cursor = args.cursor
if (args.phrases or args.words) and (not cursor or not args.lattice or args.lattice.name != "lattice-half"):
    parser.error("--phrases and --words require --cursor and lattice-half")
folder = args.checkpoint or ROOT / "checkpoints" / ("cursor-v2" if cursor else "social-v1")
cfg = json.loads((folder / "config.json").read_text())
if cfg.get("architecture")=="transformer":
    parser.error("Transformer checkpoints currently support offline evaluation only")
# The two bundled checkpoints contain only FP16, little-endian tensors.
# Keep a clean macOS checkout buildable without the training environment.
blob = (folder / "encoder.safetensors").read_bytes()
start = 8 + int.from_bytes(blob[:8], "little")
header = json.loads(blob[8:start])


def write_tensor(key, file):
    tensor = header[key]
    assert sys.byteorder == "little"
    a, b = tensor["data_offsets"]
    if tensor["dtype"] == "F32":
        file.write(blob[start + a : start + b])
        return
    assert tensor["dtype"] == "F16"
    values = struct.iter_unpack("<e", memoryview(blob)[start + a : start + b])
    array("f", (x for (x,) in values)).tofile(file)


out = args.out or ROOT / "build/models" / ("cursor" if cursor else "social")
out.mkdir(exist_ok=True, parents=True)
stem = "script" if "alphabet" in cfg else "syllables"
with (out / (stem+".bin")).open("wb") as f:
    write_tensor("embed.weight", f)
    for i in range(len(cfg["dilation"])):
        for part in ["mix", "norm"]:
            for tensor in ["weight", "bias"]:
                write_tensor(f"{part}.{i}.{tensor}", f)
    if "transformer" in cfg:
        tc = cfg["transformer"]
        def affine(name):
            write_tensor(name+".weight", f)
            write_tensor(name+".bias", f)
        affine("up")
        for i in range(tc["layers"]):
            prefix = f"blocks.layers.{i}."
            affine(prefix+"ln1")
            for name in ("query","key","value"):
                write_tensor(prefix+"attention."+name+"_proj.weight", f)
            f.write(bytes(3*tc["width"]*4))
            write_tensor(prefix+"attention.out_proj.weight", f)
            f.write(bytes(tc["width"]*4))
            for name in ("ln2","linear1","linear2"):
                affine(prefix+name)
        affine("blocks.ln")
        affine("down")
    if stem=="script" and cfg["heads"]:
        for part in ("qkv", "project", "final_norm"):
            for tensor in ("weight", "bias"):
                write_tensor(f"{part}.{tensor}", f)
    for key in ["head.weight", "head.bias"]:
        write_tensor(key, f)
if stem == "script":
    (out / "script.json").write_text(json.dumps(cfg))
    sys.exit()
rows = list(cfg["table"].items())
if cursor:
    assert list(cfg["table"]) == sorted(cfg["table"])
    rows = dict(cfg, table=rows, checkpoint=folder.resolve().name)
if args.lattice:
    import numpy as np
    meta = json.loads((args.lattice/"config.json").read_text())
    if meta.get("variant") in ("refine", "second"):
        parser.error("This decoder currently supports offline evaluation only")
    name = args.lattice.name
    if ((folder.name in ("cursor-scale", "cursor-library", "cursor-library-control") and name == "lattice-prefix")
            or (folder.name.startswith("cursor-modern") and name == "lattice-half")):
        # Keep the decoder fixed for the data comparison. Character and code
        # ordering must match, including the offsets used by the edge tables.
        original = json.loads((folder.parent / meta["base"] / "config.json").read_text())
        if cfg != original or list(cfg["table"]) != list(original["table"]):
            parser.error("Incompatible vocabulary or encoder")
        rows["encoder"] = folder.name
        name = folder.name.replace("cursor-", "lattice-")
    elif meta["base"] != folder.name:
        parser.error("Lattice was trained with a different encoder")
    if args.words:
        shutil.copyfile(ROOT/"private/scale-data/common-words.txt", out/"common-words.txt")
        (out/"Licenses").mkdir(exist_ok=True)
        shutil.copyfile(ROOT/"data/corpus/sources/jieba/jieba-LICENSE", out/"Licenses/jieba-LICENSE")
        name += "-common"
    if args.phrases:
        shutil.copyfile(ROOT/"private/scale-data/phrase-prior.tsv", out/"phrase-prior.tsv")
        name = "lattice-phrases" if name == "lattice-half" else name + "-phrases"
    rows.update(checkpoint=name, rank=meta["rank"], topK=meta["k"])
    if "contextWeight" in meta:
        rows["contextWeight"] = meta["contextWeight"]
    with np.load(args.lattice/"edges.npz") as edges, (out/"edges.bin").open("wb") as fp:
        for key in ("left","right","before","after"):
            edges[key].astype("<f4").tofile(fp)
(out / "syllables.json").write_text(json.dumps(rows, ensure_ascii=False))
