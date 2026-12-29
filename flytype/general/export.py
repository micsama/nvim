"""Export a public model for Accelerate."""

import json
import sys
from pathlib import Path
from array import array
import struct

ROOT = Path(__file__).resolve().parents[1]

cursor = "--cursor" in sys.argv
folder = ROOT / "checkpoints" / ("cursor-v2" if cursor else "social-v1")
cfg = json.loads((folder / "config.json").read_text())
# The two bundled checkpoints contain only FP16, little-endian tensors.
# Keep a clean macOS checkout buildable without the training environment.
blob = (folder / "encoder.safetensors").read_bytes()
start = 8 + int.from_bytes(blob[:8], "little")
header = json.loads(blob[8:start])


def write_tensor(key, file):
    tensor = header[key]
    assert tensor["dtype"] == "F16" and sys.byteorder == "little"
    a, b = tensor["data_offsets"]
    values = struct.iter_unpack("<e", memoryview(blob)[start + a : start + b])
    array("f", (x for (x,) in values)).tofile(file)


assert (
    len(cfg["table"]) == 404
    and cfg["nclasses"] == 5113
    and cfg["width"] == 128
    and cfg["dilation"] == [1, 1, 2, 4]
)
out = ROOT.parent / "flypy-lab/models" / ("cursor" if cursor else "social")
out.mkdir(exist_ok=True, parents=True)
with (out / "syllables.bin").open("wb") as f:
    write_tensor("embed.weight", f)
    for i in range(4):
        for part in ["mix", "norm"]:
            for tensor in ["weight", "bias"]:
                write_tensor(f"{part}.{i}.{tensor}", f)
    for key in ["head.weight", "head.bias"]:
        write_tensor(key, f)
    assert f.tell() == (1547257 if cursor else 909433) * 4
rows = list(cfg["table"].items())
if cursor:
    assert list(cfg["table"]) == sorted(cfg["table"])
    rows.extend((k, "") for k in cfg["initials"])
    rows.extend((c, "") for c in cfg["context_chars"])
(out / "syllables.json").write_text(json.dumps(rows, ensure_ascii=False))
