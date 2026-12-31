"""Compare the native packed model variants on identical development queries."""
import argparse
from collections import Counter, defaultdict
import json
import shutil
import subprocess
from pathlib import Path

from training.model.export_transducer import export


def check(model, exe):
    from training.eval.check_transduce import dev_cases
    rows = list(dev_cases())
    lines = "".join(f"{l}\t{k}\n" for _,l,k,_ in rows)
    for bits in (32, 8, 4):
        folder = Path("build/precision") / model / str(bits)
        export(folder, model, bits)
        size = sum(path.stat().st_size for path in folder.glob("*.bin"))
        shutil.copyfile("ime/assets/readings.json", folder/"readings.json")
        run = subprocess.run([exe, folder, "--decode"], text=True, input=lines,
                             stdout=subprocess.PIPE, check=True)
        output = [json.loads(line) for line in run.stdout.splitlines()]
        if bits == 32:
            before = output
        counts = defaultdict(Counter)
        for (group, _, _, gold), old, new in zip(rows, before, output, strict=True):
            a, b = old[0] in gold, new[0] in gold
            counts["mixed" if group.startswith("mixed-dev") else "dialogue"].update(
                n=1, first=int(b), three=int(not gold.isdisjoint(new)), changed=int(old[0]!=new[0]),
                gain=int(b and not a), lost=int(a and not b))
        print(model, bits, "weight payload bytes", size, json.dumps(counts), flush=True)
        if bits == 8:
            before = output  # Report INT4 gains and losses relative to INT8.


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("model")
    p.add_argument("--exe", default="build/CursorCheck")
    check(**vars(p.parse_args()))
