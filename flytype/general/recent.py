"""Quarantine public dialogue fragments for review before sampling."""
import json
import re
from collections import Counter
from general.expand import SRC, DATA, exclusions, convert

SOURCES = {"bili-lyi":"train.jsonl","rednote-pairs":"train_pairs_new.jsonl"}


def prepare():
    blocked, seen = exclusions()
    for name in ("extra","more","balanced"):
        seen.update(line.rstrip().split("\t")[2] for line in (DATA/(name+".tsv")).open())
    stats = Counter()
    with (DATA/"comment-review.jsonl").open("w") as out:
        for source,file in SOURCES.items():
            for i,line in enumerate((SRC/source/file).open()):
                for j,m in enumerate(json.loads(line)["conversations"]):
                    if m["from"]=="system":
                        continue
                    for text in re.split(r'[，。？！、；,!?\n"\s]+',m["value"]):
                        if text in seen or not re.fullmatch(r"[一-鿿a-zA-Z0-9]{3,24}",text):
                            continue
                        if not re.search("[一-鿿]{2}",text) or re.search(
                            r"(.)\1{2}|\d{5}|私信|加群|转发|微信|抽奖|返现|关注我|主页|链接|回复|代购",text):
                            continue
                        mixed = not re.fullmatch("[一-鿿]+",text)
                        try:
                            keys = None if mixed else convert(text)["keys"]
                        except ValueError:
                            continue
                        if keys in blocked:
                            continue
                        seen.add(text)
                        stats[source,"mixed" if mixed else "han"]+=1
                        print(json.dumps(dict(source=source,style="comment",row=i,turn=j,
                            role=m["from"],text=text,keys=keys),ensure_ascii=False),file=out)
    print(stats)


if __name__=="__main__":
    prepare()
