"""Chinese course material for the local balanced model. Never read IME logs."""
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import re
import subprocess
from urllib.parse import quote

from training.corpus.dataset import ROOT


BASE = ROOT / "data/corpus/books"
BOOKS = {
    "hello-algo": r"docs/chapter_(?!appendix)[^/]+/[^/]+\.md",
    "rCore-Tutorial-Book-v3": r"source/chapter\d+/[^/]+\.rst",
    "build-web-application-with-golang": r"zh/\d+\.\d+\.md",
    "d2l-zh": r"chapter_(?!appendix)[^/]+/[^/]+(?<!_origin)\.md",
}


def catalog():
    with (ROOT / "data/books.tsv").open() as f:
        for row in csv.DictReader(f, delimiter="\t"):
            book = row["repository"].split("/")[-1]
            yield book, row


def fetch(book, row):
    root = BASE / book
    root.mkdir(parents=True, exist_ok=True)
    repo, ref = row["repository"], row["revision"]

    def download(url):
        return subprocess.check_output(["curl", "-fsSL", "--retry", "3", "--max-time", "90", url])

    tree = json.loads(download(f"https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"))
    if tree["truncated"]:
        raise ValueError("incomplete tree")
    names = sorted(item["path"] for item in tree["tree"] if item["type"] == "blob"
                   and re.fullmatch(BOOKS[book], item["path"]))

    def chapter(name):
        path = root / name
        if not path.exists():
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(download(f"https://raw.githubusercontent.com/{repo}/{ref}/{quote(name)}"))
        return hashlib.sha256(path.read_bytes()).hexdigest() + "  " + name + "\n"

    with ThreadPoolExecutor(5) as pool:
        manifest = "".join(pool.map(chapter, names)).encode()
    if hashlib.sha256(manifest).hexdigest() != row["manifest_sha256"]:
        raise ValueError(f"unexpected chapter set for {book}")
    (root / "manifest.sha256").write_bytes(manifest)


def passages(book, row, *, split_long=False):
    root = BASE / book
    manifest = (root / "manifest.sha256").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != row["manifest_sha256"]:
        raise ValueError(book)
    for entry in manifest.decode().splitlines():
        digest, name = entry.split("  ", 1)
        if not re.fullmatch(BOOKS[book], name):
            raise ValueError(name)
        data = (root / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(name)
        body = data.decode("utf-8")
        body = re.sub(r"^[ \t]*```.*?^[ \t]*```[^\n]*", "\n", body, flags=re.M | re.S)
        body = re.sub(r"^\.\. (?:code-block|code)::.*?\n(?=\S)", "", body, flags=re.M | re.S)
        body = re.sub(r"!\[.*?\]\(.*?\)|`[^`\n]+`|https?://\S+", " ", body)
        for text in re.findall(r"[一-鿿]+", body):
            if split_long:
                while len(text) > 24:
                    width = 23 if len(text) == 25 else 24
                    yield text[:width]
                    text = text[width:]
            if 2 <= len(text) <= 24:
                yield text


def sources():
    for book, row in catalog():
        yield book, 20000, passages(book, row)


if __name__ == "__main__":
    for book, row in catalog():
        fetch(book, row)
        print(book, "verified")
