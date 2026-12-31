"""Align every eligible verse, title and author from the pinned archive on macOS."""
import json
import re
import subprocess
import tarfile
from collections import Counter
from multiprocessing import get_context
from training.corpus.expand import DATA
from training.corpus.inbox import reserved
from training.corpus.prepare import READ, convert


def samples():
    works = Counter()
    with tarfile.open(DATA/"sources/poetry/poetry.tar.gz") as archive:
        for entry in archive:
            path = entry.name.split("/",1)[-1]
            if not re.fullmatch(r"(全唐诗/poet\.(tang|song)|宋词/ci\.song)\.\d+\.json",path):
                continue
            source = path.split("/")[1].rsplit(".",2)[0]
            for i,work in enumerate(json.load(archive.extractfile(entry))):
                works[source] += 1
                ref = f"{path}#{i}"
                yield ref,"title",work.get("title") or work.get("rhythmic","")
                yield ref,"author",work["author"]
                for paragraph in work["paragraphs"]:
                    for text in re.split("[，。？！；、]",paragraph):
                        if text:
                            yield ref,"verse",text
    print("works",works,flush=True)


def align(text):
    try:
        row = convert(text)
    except ValueError:
        return None
    if all(c in READ.get(k,"") for c,k in row["alignment"]):
        return row["keys"]


def simplifier():
    script = 'import Foundation; while let s = readLine() { print(s.applyingTransform(StringTransform("Traditional-Simplified"), reverse:false)!) }'
    binary = DATA/"simplify"
    subprocess.run(["xcrun","swiftc","-module-cache-path",str(DATA/"swift-cache"),"-o",str(binary),"-"],input=script,text=True,check=True)
    return binary


def prepare():
    blocked = reserved()
    for part in ("dev","test"):
        blocked.update(json.loads(l)["keys"] for l in (DATA/f"tech/{part}.jsonl").open())
    seen = set()
    stats = Counter()
    binary = simplifier()
    tmp = DATA/"poetry.tmp"
    import itertools
    rows = samples()
    with get_context("spawn").Pool(4) as pool, tmp.open("w") as out:
        while batch := list(itertools.islice(rows,50000)):
            raw = []
            for ref,kind,text in batch:
                if re.fullmatch("[一-鿿]{2,24}",text):
                    raw.append((ref,kind,text))
                else:
                    stats["format"]+=1
            converted = subprocess.run([binary],input="".join(t+"\n" for _,_,t in raw),
                text=True,capture_output=True,check=True).stdout.splitlines()
            unique = []
            for (ref,kind,_),text in zip(raw,converted,strict=True):
                if text in seen:
                    stats["duplicate"]+=1
                    continue
                seen.add(text)
                unique.append((ref,kind,text))
            keys = pool.imap(align,(t for _,_,t in unique),chunksize=512)
            for (ref,kind,text),k in zip(unique,keys,strict=True):
                if not k or k in blocked:
                    stats["reserved" if k else "unaligned"]+=1
                    continue
                print(f"poetry:{kind}:{ref}",k,text,sep="\t",file=out)
                stats[kind]+=1
            print(sum(stats.values()),stats["verse"],flush=True)
    tmp.replace(DATA/"poetry.tsv")
    print(stats)


if __name__=="__main__":
    prepare()
