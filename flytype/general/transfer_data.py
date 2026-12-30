"""Move prepared training splits and optional local feedback between machines without weights."""
import argparse
import hashlib
import os
from general.review import LOG
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/corpus"
MANIFEST = ROOT / "data/training.sha256"


def check(blob, digest, name):
    if hashlib.sha256(blob).hexdigest() != digest:
        raise ValueError(f"snapshot mismatch: {name}")


def transfer(action, archive, feedback=False, books=False):
    os.umask(0o077)
    logs = ['ime.jsonl','comparison.jsonl'] if feedback else []
    manifest = MANIFEST.with_name("training-books.sha256") if books else MANIFEST
    entries = [line.split("  ", 1) for line in manifest.read_text().splitlines()]
    if action == "pack":
        archive.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=3) as z:
            for digest, name in entries:
                blob = (DATA/name).read_bytes()
                check(blob, digest, name)
                z.writestr(name, blob)
            for name in logs:
                path = LOG.with_name(name)
                if path.exists():
                    z.writestr("feedback/"+name, path.read_bytes())
    else:
        with ZipFile(archive) as z:
            files = {name: DATA/name for digest,name in entries}
            for digest,name in entries:
                check(z.read(name), digest, name)
            for name in logs:
                if "feedback/"+name in z.namelist():
                    files["feedback/"+name] = ROOT/"private/feedback"/name
            for name,path in files.items():
                if path.exists() and path.read_bytes() != z.read(name):
                    raise FileExistsError(path)
            for name,path in files.items():
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(z.read(name))
    print(action, len(entries), archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["pack","restore"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--feedback",action="store_true")
    parser.add_argument("--books", action="store_true", help="use the Chinese textbook training split")
    args = parser.parse_args()
    transfer(args.action, args.archive, args.feedback, args.books)
