"""Additional public Han spans for continuing the small Transformer."""
import json
import random
import re
from collections import Counter
import pyarrow.parquet as pq
from training.corpus.expand import DATA, SRC, ROOT, convert, exclusions


def forum_text():
    files = pq.ParquetFile(SRC/"v2ex/v2ex-train-00002.parquet")
    for batch in files.iter_batches(columns=["id","title","content"], batch_size=1024):
        for row in batch.to_pylist():
            for field in ("title","content"):
                for text in re.split(r"[。！？；，、\n]",row[field]):
                    text = text.strip()
                    if re.fullmatch("[一-鿿]{4,24}",text) and not re.search(
                        r"(.)\1{2}|加群|返现|私聊|微信号|手机号|招聘|广告|代购|推广|抽奖", text
                    ):
                        yield f"v2ex:forum:{row['id']}:{field}", text


def forum():
    for ref, text in forum_text():
        try:
            keys = convert(text)["keys"]
        except ValueError:
            continue
        yield ref, keys, text


def tech():
    for i,line in enumerate((DATA/"tech/train.jsonl").open()):
        row = json.loads(line)
        yield f"mdn:technical:{i}",row["keys"],row["text"]


def poetry():
    with (DATA/"poetry.tsv").open() as f:
        for line in f:
            yield line.rstrip().split("\t")


def prepare():
    table = json.loads((ROOT/"private/cursor-global-small/config.json").read_text())["table"]
    blocked, seen = exclusions()
    for file in ("extra.tsv","more.tsv"):
        seen.update(l.rstrip().split("\t")[2] for l in (DATA/file).open())
    rng = random.Random(17)
    counts = Counter()
    with (DATA/"balanced.tsv").open("w") as out:
        for name,source,limit in (("mdn",tech(),90000),("poetry",poetry(),100000),("v2ex",forum(),160000)):
            pool = []
            for ref,k,t in source:
                if t in seen or k in blocked or len(k)!=2*len(t) or len(t)>24:
                    continue
                if not all(c in table.get(k[2*i:2*i+2],"") for i,c in enumerate(t)):
                    continue
                seen.add(t)
                pool.append((ref,k,t))
                if name=="v2ex" and len(pool)>=limit:
                    break
            for row in rng.sample(pool,min(limit,len(pool))):
                print(*row,sep="\t",file=out)
                counts[name]+=1
            print(counts,flush=True)


if __name__=="__main__":
    prepare()
