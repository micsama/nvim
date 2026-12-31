"""Hold out complete projects when checking transfer of identifier hints."""

import argparse
from collections import Counter, defaultdict
from importlib.metadata import distribution
import json
from pathlib import Path
import random
import re
import subprocess
import tarfile

from debug.bench import ROOT, identifiers, mixed_cases, temporary_config
from debug.compare_w2 import query
from training.corpus import tech
from training.corpus.mixed_windows import DEST as MIXED

DEST = ROOT / "private/identifier-parts"
NAMES = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][a-z]{2,11})([A-Z][a-z]{2,11})(?![A-Za-z0-9])")


def symbols():
    """Select CamelCase names in installed public library sources, never user input."""
    for name in ("pyarrow", "numpy", "mlx"):
        d = distribution(name)
        for f in sorted(d.files, key=str):
            if f.suffix not in (".h", ".hpp", ".py", ".pyi"):
                continue
            for i, line in enumerate(Path(d.locate_file(f)).read_text(errors="replace").splitlines(), 1):
                for m in NAMES.finditer(line):
                    yield dict(
                        source=name,
                        version=d.version,
                        style="identifier",
                        doc=str(f),
                        line=i,
                        split="dev",
                        parts=[v.lower() for v in m.groups()],
                    )


def unseen(resources):
    # The held-out libraries never supply components or counts. Exclude full
    # words known to the hints or found in MDN and the new switch training set.
    meta = json.loads((resources / "joint.json").read_text())
    known = set(meta["english"])
    parts = known.union(meta["englishParts"])
    docs = {r["doc"] for r in map(json.loads, (tech.OUT / "train.jsonl").open())}
    examples = {}
    for item in symbols():
        token = "".join(item["parts"])
        if token not in known:
            examples.setdefault(token, item)
    with tarfile.open(tech.ARCHIVE, "r|gz") as archive:
        for entry in archive:
            if entry.isfile() and entry.name.partition("/")[2] in docs:
                text = archive.extractfile(entry).read().decode().lower()
                for word in re.findall("[a-z]{6,24}", text):
                    examples.pop(word, None)
    for r in map(json.loads, (tech.DATA / "script-labels.jsonl").open()):
        if r["split"] == "train":
            for word in re.findall("[a-z]+", r["target"].lower()):
                examples.pop(word, None)
    for r in map(json.loads, (MIXED / "fit.jsonl").open()):
        for word in re.findall("[a-z]+", r["left"] + r["target"]):
            examples.pop(word, None)
    for token, r in sorted(examples.items()):
        hit = all(part in parts for part in r["parts"])
        yield dict(r, group="both" if hit else "unknown", keys=token, targets=[token], left="")


def transitions():
    # Actual Chinese suffixes, attached to an unseen identifier. These are
    # synthetic transitions, reported separately from the original samples.
    choices = []
    for r in mixed_cases():
        for text in r["targets"]:
            m = re.fullmatch("[a-z]+([一-鿿]{1,2})", text)
            if m and len(r["keys"]) == len(text) + len(m[1]):
                choices.append((r["keys"][-2 * len(m[1]) :], m[1]))
    return sorted(set(choices))


def prepare(root):
    items = list(unseen(root))
    endings = transitions()
    print("original names", len(items), "suffix choices", len(endings))
    rng = random.Random(206)
    with (DEST / "external-dev.jsonl").open("w") as f:
        for row in items:
            print(json.dumps(row, ensure_ascii=False), file=f)
            if endings:
                keys, text = rng.choice(endings)
                example = dict(
                    row,
                    style="synthetic-switch",
                    group=row["group"] + "-switch",
                    keys=row["keys"] + keys,
                    targets=[row["keys"] + text],
                )
                print(json.dumps(example, ensure_ascii=False), file=f)


def continue_name(root, exe):
    """An English prefix is already committed. The next input can still be English."""
    pairs = [
        r["parts"]
        for r in map(json.loads, (DEST / "external-dev.jsonl").open())
        if r["style"] == "identifier"
    ]
    rows = query(exe, root, ["--decode"], [f"{left}\t{raw}\n" for left, raw in pairs])
    counts = Counter()
    for (_, raw), options in zip(pairs, rows, strict=True):
        counts.update(n=1, first=int(raw == options[0]), top3=int(raw in options[:3]))
    print("committed first part", dict(counts))


def compare(base, trial, exe):
    rows = list(map(json.loads, (DEST / "external-dev.jsonl").open()))
    hits = subprocess.run(
        [exe, trial, "--identifier-hits"],
        input="".join(r["keys"] + "\n" for r in rows),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    lines = ["\t" + r["keys"] + "\n" for r in rows]
    old, new = [query(exe, root, ["--decode"], lines) for root in (base, trial)]
    stats = defaultdict(Counter)
    for row, hit, a, b in zip(rows, map(int, hits.stdout.splitlines()), old, new, strict=True):
        (y,) = row["targets"]
        stats[row["group"]].update(
            n=1,
            trigger=int(hit >= 0),
            base=int(y == a[0]),
            trial=int(y == b[0]),
            gained=int(y == b[0] != a[0]),
            lost=int(y == a[0] != b[0]),
        )
    for group, counts in sorted(stats.items()):
        print(group, dict(counts))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trial", type=Path)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument(
        "--continue-name", action="store_true", help="commit the first part and type the rest"
    )
    args = cli.parse_args()
    if args.prepare:
        prepare(args.trial)
    elif args.continue_name:
        continue_name(args.trial, ROOT / "build/CursorCheck")
    else:
        config = json.loads((args.trial / "joint.json").read_text())
        del config["englishParts"]
        with temporary_config(args.trial, config) as base:
            identifiers(base, args.trial)
            compare(base, args.trial, ROOT / "build/CursorCheck")
