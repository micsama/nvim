"""Restore cursor-v2 inputs and prepare a separate MDN expansion."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from training.corpus import prepare, prepare_data, social, tech
from training.corpus.dataset import ROOT

DATA = ROOT / "data/corpus"
LCCC = "https://huggingface.co/datasets/thu-coai/lccc/resolve/81d998c10513b24cd560be3448d693e80d753fdc/base/lccc-"
MDN = "https://codeload.github.com/mdn/translated-content/tar.gz/65a7a74d9af4fd389a600f729de576ee5e5edd34"


def verify(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"snapshot mismatch: {path}")


def fetch(path, url, sha, interval=None):
    if path.exists():
        verify(path, sha)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / path.name
        options = ["--range", interval] if interval else []
        subprocess.run(["curl", "-fsSL", "--retry", "3", *options, url, "-o", tmp], check=True)
        verify(tmp, sha)
        tmp.replace(path)


def restore():
    old = json.loads((ROOT / "data/social-data.json").read_text())["sha256"]
    train = LCCC + "train-00000-of-00002.parquet"
    fetch(social.DIR / "train.part", train, old["train.part"], "0-16777215")
    fetch(social.DIR / "train.footer", train, old["train.footer"], "-2097152")
    # Repacked upstream files. The decoded rows must match the archived hashes.
    for name, sha in [
        ("validation.parquet", "8e2409d9d0e7744cd35a72fa3b5a13b92a6587b95d3193810732177b8861c1a3"),
        ("test.parquet", "07dbb8324b95f7e9ad54fe94808f4878939a8257774f71def4e7f94c426a1398"),
    ]:
        fetch(social.DIR / name, LCCC + name, sha)
    fetch(prepare_data.DATA, prepare_data.ORIGIN, prepare_data.SHA)
    fetch(tech.ARCHIVE, MDN, tech.SHA)
    guides = {line.split("\t")[1].split("/main/")[1]
              for line in (ROOT / "data/manifest.tsv").read_text().splitlines()}
    with tarfile.open(tech.ARCHIVE, "r|gz") as archive:
        for member in archive:
            path = member.name.partition("/")[2]
            if path in guides:
                (DATA / (Path(path).parent.name + ".md")).write_bytes(archive.extractfile(member).read())
    prepare.prepare()
    cache = Path(os.environ.get("TMPDIR", "/tmp")) / "flytype-swift-cache"
    subprocess.run(["xcrun", "swiftc", "-O", "-module-cache-path", cache,
                    ROOT / "training/corpus/simplify.swift", "-o", prepare_data.BASE / "simplify"], check=True)
    prepare_data.build()
    verify(prepare_data.BASE / "aligned.tsv",
           json.loads((ROOT / "data/general-data.json").read_text())["snapshot"])
    verify(prepare_data.BASE / "mdn.tsv",
           "5b080b22db2b558a2893c34e75fc0015181a2473c1c12beaf37eecf7b15c2498")
    social.prepare()
    for name in ("social.tsv", "mixed.tsv"):
        verify(social.DIR / name, old[name])
    tech.prepare(guides, MDN)


if __name__ == "__main__":
    if sys.argv[1:]:
        groups = set(sys.argv[1:])
        for row in (ROOT / "data/downloads.tsv").read_text().splitlines()[1:]:
            source, name, sha, url = row.split("\t")
            if source in groups:
                fetch(DATA / "sources" / source / name, url, sha)
    else:
        restore()
