"""Open course notes, literature and written Chinese. Raw sources stay under data/corpus."""
import bz2
import html
import re
import subprocess
import tarfile
import time
from urllib.parse import quote
import xml.etree.ElementTree as ET

import pyarrow.parquet as pq

from training.corpus.expand import DATA, SRC

BASE = DATA / "courses"
# Keep these separate from books.tsv, which also defines the v1 training inputs.
COURSES = {
    "CyC2018/CS-Notes": ("fee5d2f7394c75bd5fb61b110c05a12a1b64c30c", r"notes/.*\.md"),
    "OI-wiki/OI-wiki": ("f20789c1b594dc76073ccfe4e5ecf03d2df62067",
                        r"docs/(basic|dp|ds|graph|math|geometry|string|search|misc)/.*\.md"),
    "rust-lang-cn/book-cn": ("f6fcd04bae91268d9af8d28aba1e8b811fbf938a", r"src/ch.*\.md"),
    "datawhalechina/pumpkin-book": ("7592ac1b42d4251e72895018839eef8d034d3c53",
                                     r"docs/chapter\d+/chapter\d+\.md"),
    "PKU-minic/online-doc": ("fe61e5baa40e5472bda499d1ff7e794dc724b5e0", r"docs/lv.*\.md"),
}
GUTENBERG = (24112, 25297, 25346)


def get(url, path):
    if path.exists():
        return
    tmp = path.with_suffix(".part")
    subprocess.run(["curl", "-fsSL", "--retry", "2", url, "-o", tmp], check=True)
    tmp.replace(path)


def fetch():
    (BASE / "history").mkdir(parents=True, exist_ok=True)
    for repo, (rev, _) in COURSES.items():
        get(f"https://codeload.github.com/{repo}/tar.gz/{rev}", BASE/(repo.split("/")[1]+".tar.gz"))
    get("https://dumps.wikimedia.org/zhwikinews/latest/zhwikinews-latest-pages-articles.xml.bz2",
        BASE / "news.xml.bz2")
    for i in GUTENBERG:
        get(f"https://www.gutenberg.org/cache/epub/{i}/pg{i}.txt", BASE/f"pg{i}.txt")
    wiki = "https://zh.wikisource.org/wiki/"
    get(wiki+quote("中國小說史略"), BASE/"index.html")
    for title in dict.fromkeys(re.findall('title="(中國小說史略/[^"]+)"', (BASE/"index.html").read_text())):
        path = BASE/"history"/(title.split("/")[1]+".html")
        if not path.exists():
            time.sleep(3)
            get(wiki+quote(title), path)


def chapters(folder, sources):
    for repo, (_, pattern) in sources.items():
        name = repo.split("/")[1]
        with tarfile.open(folder/(name+".tar.gz"), "r|gz") as archive:
            for entry in archive:
                doc = entry.name.partition("/")[2]
                if not entry.isfile() or not re.fullmatch(pattern, doc):
                    continue
                yield name, doc, archive.extractfile(entry).read().decode("utf-8-sig")


def courses():
    for name, doc, text in chapters(BASE, COURSES):
        text = re.sub(r"(?ms)^[ \t]*(\x60{3,}|~~~).*?^[ \t]*\1[^\n]*", "\n", text)
        text = re.sub(r"!\[.*?\]\(.*?\)|\x60[^\x60\n]+\x60|<[^>\n]*>|\$[^$\n]+\$", " ", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        yield name, doc, text


def literature():
    for path in sorted((BASE/"history").glob("*.html")):
        body = re.sub("<sup.*?</sup>", "", path.read_text(), flags=re.S)
        text = "\n".join(re.findall("<p>(.*?)</p>", body, re.S))
        yield "history", path.stem, html.unescape(re.sub("<[^>]*>", "", text))
    for i in GUTENBERG:
        body = (BASE/f"pg{i}.txt").read_text()
        body = re.split(r"\*\*\* (?:START|END) OF .*?\*\*\*", body)[1]
        yield "criticism" if i == 24112 else "prose", str(i), re.sub(r"(?<=\w)\n(?=\w)", "", body)


def news():
    with bz2.open(BASE/"news.xml.bz2") as source:
        for _, page in ET.iterparse(source):
            if not page.tag.endswith("}page"):
                continue
            doc = page.findtext("{*}id")
            article = page.findtext("{*}ns") == "0" and page.find("{*}redirect") is None
            text = page.findtext("{*}revision/{*}text") or ""
            page.clear()
            if not article:
                continue
            text = re.split(r"(?m)^==|^\{\{(?:[Ss]ources|消息來源|消息来源)", text, 1)[0]
            text = re.sub(r"(?s)<!--.*?-->|<ref\b.*?</ref>|\{\{.*?\}\}", " ", text)
            text = re.sub(r"\[\[(?:[^][]*\|)?([^][]+)\]\]", r"\1", text)
            yield "news", doc, text


def encyclopedia():
    # The v0.3.0 direct decoder used cleaned sentences from the first 180 characters.
    used = {s.rstrip().split("\t")[2] for s in (DATA/"more.tsv").open() if s.startswith("wiki\t")}
    wiki = pq.ParquetFile(SRC/"wiki/wiki-02.parquet")
    for batch in wiki.iter_batches(batch_size=1024, columns=["id", "text"]):
        for doc, text in zip(*[c.to_pylist() for c in batch.columns]):
            first = re.split("[。！？]", text[:180])[:2]
            shared = any(re.sub("[，、 ]", "", t.strip('“”"。！？!?， \n')) in used for t in first)
            yield "wiki-train" if shared else "wiki", doc, text


def simplified_chars():
    # Move this tiny table with the inputs when reproducing the split on Linux.
    cache = BASE / "simplified.txt"
    if cache.exists():
        return cache.read_text().splitlines()
    from training.corpus.poetry import simplifier
    chars = "".join(map(chr, range(0x4e00, 0xa000)))
    binary = DATA/"simplify"
    result = subprocess.run([binary if binary.exists() else simplifier()], text=True, check=True,
                            input="\n".join(chars), capture_output=True).stdout.splitlines()
    cache.write_text("\n".join(result))
    return result


def documents():
    chars = map(chr, range(0x4e00, 0xa000))
    mapping = {ord(a): b for a, b in zip(chars, simplified_chars(), strict=True) if a != b}
    for source in (courses, literature, news, encyclopedia):
        for name, doc, text in source():
            yield name, doc, text.translate(mapping)


if __name__ == "__main__":
    fetch()
