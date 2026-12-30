"""Prepare additional public training pairs with per-source caps."""
import json
import random
import re
import zipfile
from collections import Counter
from general.dataset import ROOT
from general.inbox import reserved
from general.prepare import READ, convert

DATA = ROOT / "data/corpus"
SRC = DATA / "sources"


def dialogue(raw=False):
    with zipfile.ZipFile(SRC / "dulemon/DuLeMon.zip") as z:
        for part in ("self", "both"):
            for line in z.open(f"DuLeMon/{part}/train.json"):
                for turn in json.loads(line)["conversation"]:
                    text = turn.partition(":")[2].split("\t")[0]
                    yield text if raw else text.replace(" ", "").strip("。，？！~～")


def sources():
    yield "rednote", 12000, (json.loads(l)["text"] for l in (DATA/"rednote-review.jsonl").open())
    yield "dulemon", 90000, dialogue()
    yield "mdn", 40000, (json.loads(l)["text"] for l in (DATA/"tech/train.jsonl").open())
    words = [s.split() for s in (SRC/"jieba/jieba-dict.txt").read_text().splitlines()]
    yield "jieba", 55000, (w for w,n,pos in sorted(words, key=lambda x:-int(x[1])) if pos not in {"nr","nrfg","nrt"})
    for f in sorted((SRC/"THUOCL").glob("*.txt")):
        yield f.stem, 2500, (s.split()[0] for s in f.read_text().splitlines() if s.strip())
    yield "idiom", 12000, (r["word"] for r in json.loads((SRC/"idiom/idiom-idiom.json").read_text()))


def crosswoz():
    with zipfile.ZipFile(SRC/"crosswoz/crosswoz-train.json.zip") as z:
        dialogs = json.loads(z.read(z.namelist()[0]))
    for d in dialogs.values():
        for m in d["messages"]:
            if m["role"] == "usr":
                yield m["content"]


def conversation_sources(books=False):
    yield "crosswoz", 20000, crosswoz()
    import pyarrow.parquet as pq
    titles = pq.read_table(SRC/"v2ex/v2ex-train-00002.parquet", columns=["title"])["title"]
    yield "v2ex", 30000, titles.to_pylist()
    if books:
        from general.books import sources as course_sources
        yield from course_sources()
    else:
        yield "github", 100, (json.loads(l)["text"] for l in (SRC/"github/github-titles.jsonl").open())
    yield "tieba", 15000, (text for l in (SRC/"tieba/tieba-train.jsonl").open()
        for text in re.findall(r"<\|im_start\|>user\n(.*?)<\|im_end\|>",json.loads(l)["text"],re.S))
    wiki = pq.ParquetFile(SRC/"wiki/wiki-02.parquet")
    yield "wiki", 30000, (s for batch in wiki.iter_batches(columns=["text"]) for doc in batch.column(0).to_pylist()
                          for s in re.split("[。！？]",doc[:180])[:2])


def preserve_mixed():
    """Keep unaligned originals separate from the Han-only training projection."""
    styles = dict(crosswoz="dialogue", dulemon="dialogue", v2ex="forum-title",
                  github="issue-title", tieba="forum", wiki="encyclopedia")
    def records():
        for line in (DATA/"rednote-review.jsonl").open():
            row = json.loads(line)
            yield dict(row, style="comment" if row["source"]=="xhs-comments" else "post")
        for name, _, items in conversation_sources():
            if name == "github":
                for line in (SRC/"github/github-titles.jsonl").open():
                    row = json.loads(line)
                    yield dict(source=name, style=styles[name], url=row["source"], text=row["text"])
                continue
            for text in items:
                yield dict(source=name, style=styles[name], text=text)
        for text in dialogue(raw=True):
            yield dict(source="dulemon", style=styles["dulemon"], text=text)

    reserved_text = {json.loads(l)["text"] for l in (DATA/"rednote-sample.jsonl").open()}
    counts = Counter()
    with (DATA/"mixed-script.jsonl").open("w") as out:
        for row in records():
            text = row["text"]
            if text and re.search("[一-鿿]", text) and re.search("[a-zA-Z]", text):
                row["split"] = "reserved" if text in reserved_text else "unassigned"
                print(json.dumps(row, ensure_ascii=False), file=out)
                counts[row["source"]] += 1
    print(counts, sum(counts.values()))


def exclusions():
    blocked = reserved()
    for line in (DATA/"rednote-sample.jsonl").open():
        t = re.sub("[，、 ]", "", json.loads(line)["text"])
        if re.fullmatch("[一-鿿]{3,24}", t):
            try:
                blocked.add(convert(t)["keys"])
            except ValueError:
                pass
    for part in ("dev", "test"):
        blocked.update(json.loads(l)["keys"] for l in (DATA/f"tech/{part}.jsonl").open())
    seen = set()
    for name in ("lccc/social.tsv","tatoeba/aligned.tsv","tatoeba/mdn.tsv"):
        seen.update(l.split("\t")[2 if name!="tatoeba/mdn.tsv" else 1].strip()
                    for l in (DATA/name).open())
    return blocked, seen


def prepare(more=False, books=False):
    blocked, seen = exclusions()
    counts = Counter()
    if more:
        seen.update(line.rstrip().split("\t")[2] for line in (DATA/"extra.tsv").open())
    with (DATA/("more.tsv" if more else "extra.tsv")).open("w") as out:
        for name,limit,items in (conversation_sources(books) if more else sources()):
            if not more:
                items = list(items)
            if name in ("mdn","dulemon","idiom"):
                random.Random(17).shuffle(items)
            for t in items:
                if more:
                    if not t or re.search("加群|返现|私聊|私信|联系方式|微信号|手机号|广告|招聘|代购|推广|抽奖", t):
                        continue
                    t = re.sub("[，、 ]", "", t.strip('“”"。！？!?， \n'))
                if t in seen or not re.fullmatch("[一-鿿]{2,24}",t):
                    continue
                seen.add(t)
                try:
                    r = convert(t)
                except ValueError:
                    continue
                if r["keys"] in blocked or any(c not in READ.get(k,"") for c,k in r["alignment"]):
                    continue
                print(name,r["keys"],t,sep="\t",file=out)
                counts[name]+=1
                if counts[name]>=limit:
                    break
    print(counts, sum(counts.values()))


if __name__ == "__main__":
    import sys
    if "--mixed-script" in sys.argv:
        preserve_mixed()
    else:
        prepare("--more" in sys.argv or "--books" in sys.argv, "--books" in sys.argv)


def transfer(model, cfg):
    """Transfer cursor-v2 by label, never by shifted tensor positions."""
    import mlx.core as mx
    import numpy as np
    from safetensors.numpy import load_file
    from mlx.utils import tree_flatten, tree_unflatten

    base = ROOT / "checkpoints/cursor-v2"
    old = json.loads((base/"config.json").read_text())
    weights = load_file(base/"encoder.safetensors")

    def labels(c):
        return ([*c["table"], *c["initials"], *c["context_chars"]],
                [(k,ch) for k,chars in c["table"].items() for ch in chars])

    before, after = labels(old), labels(cfg)
    result = []
    for name, value in tree_flatten(model.parameters()):
        if name not in weights:
            # Start the additional residual layer with a small contribution.
            result.append((name, value * 0.05 if name.startswith("mix.") else value))
            continue
        source = weights[name].astype(np.float32)
        if cfg["width"] == 2 * old["width"]:
            # Interleave duplicate hidden channels. Dropout breaks symmetry.
            if source.ndim == 2:
                source = np.repeat(source, 2, axis=1)
                if name != "embed.weight":
                    source *= 0.5
            if not name.startswith(("embed.", "head.")):
                source = np.repeat(source, 2, axis=0)
        if name.startswith(("head.", "embed.")):
            axis = int(name.startswith("head."))
            index = {label:i for i,label in enumerate(after[axis])}
            positions = [index[label] for label in before[axis]]
            dest = np.array(value).copy()
            if name == "head.bias":
                dest.fill(-3)
            dest[positions] = source
            source = dest
        result.append((name, mx.array(source, dtype=mx.float32)))
    model.update(tree_unflatten(result))
