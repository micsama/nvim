"""Merge the two sampling strategies into one same-size encoder for deployment."""
import argparse
import json
import numpy as np
from safetensors.numpy import load_file, save_file
from general.dataset import ROOT


def average(variant):
    base = ROOT / "private/cursor-modern"
    other = base.with_name(f"cursor-modern-{variant}")
    dest = base.with_name(f"cursor-modern-mean-{variant}")
    cfg = (base / "config.json").read_bytes()
    assert cfg == (other / "config.json").read_bytes()
    a, b = (load_file(folder / "encoder.safetensors") for folder in (base, other))
    assert a.keys() == b.keys()
    weights = {k: ((w.astype(np.float32) + b[k].astype(np.float32)) * .5).astype(np.float16)
               for k, w in a.items()}
    dest.mkdir(exist_ok=True)
    save_file(weights, dest / "encoder.safetensors")
    (dest / "config.json").write_bytes(cfg)
    (dest / "training.json").write_text(json.dumps({"average": [base.name, other.name]}))
    print(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("variant", choices=["words", "pairs"])
    average(parser.parse_args().variant)
