"""Repack the fixed, local masked LM. No inference server or downloaded code."""

from pathlib import Path
import json, sys, hashlib

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from semantic import Tiny, folder

if (
    hashlib.sha256((folder / "model.safetensors").read_bytes()).hexdigest()
    != "7357516dfa9c3b6fa9f09d63a2c11992778824616ff0b41872ffbac7ab420f63"
):
    raise ValueError("Unexpected masked LM checkpoint")
m = Tiny()
target = root / "build"
(target / "tokens.json").write_text(
    json.dumps({k: i for k, i in m.v.items() if len(k) == 1}, ensure_ascii=False)
)
with (target / "encoder.bin").open("wb") as f:

    def emit(x):
        x.astype("<f4").tofile(f)

    def layer(key):
        emit(m.w[key + ".weight"])
        emit(m.w[key + ".bias"])

    emit(m.emb)
    emit(m.pos)
    emit(m.w["cls.predictions.bias"])
    layer("bert.embeddings.LayerNorm")
    for i in range(4):
        base = f"bert.encoder.layer.{i}."
        for k in (
            "attention.self.qkv",
            "attention.output.dense",
            "attention.output.LayerNorm",
            "intermediate.dense",
            "output.dense",
            "output.LayerNorm",
        ):
            layer(base + k)
    layer("cls.predictions.transform.dense")
    layer("cls.predictions.transform.LayerNorm")
print("Packed local encoder bytes", (target / "encoder.bin").stat().st_size)
