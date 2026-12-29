"""Build local key-level Latin/digit labels, keeping LCCC evaluation independent."""
import json
import re
from collections import Counter
from general.expand import DATA
from general.inbox import READ, reserved
from general.prepare import convert


def prepare():
    blocked = reserved()
    for split in ("dev", "test"):
        blocked.update(json.loads(line)["keys"] for line in (DATA/f"tech/{split}.jsonl").open())
    seen = set()
    counts = Counter()
    with (DATA/"script-labels.jsonl").open("w") as out:
        def emit(row, source, style, split):
            k = row["keys"]
            if k in seen or (split == "train" and k in blocked):
                return
            assert len(k) == len(row["mask"])
            assert "".join(c for c, _ in row["alignment"]) == row["target"]
            assert "".join(code for _, code in row["alignment"]) == k
            seen.add(k)
            counts[source,split,"E" in row["mask"]] += 1
            print(json.dumps(dict(row, source=source, style=style, split=split), ensure_ascii=False), file=out)

        for name in ("mixed","social"):
            for line in (DATA/f"lccc/{name}.tsv").open():
                split,k,text,*_ = line.rstrip().split("\t")
                if name == "social":
                    row = dict(keys=k,target=text,mask="Z"*len(k),alignment=list(zip(text,re.findall("..",k))))
                else:
                    row = convert(text)
                    assert row["keys"] == k
                emit(row,"lccc","dialogue",split)

        # Project one contiguous clause per record. Leave originals untouched.
        for line in (DATA/"mixed-script.jsonl").open():
            r = json.loads(line)
            if r["split"] == "reserved" or re.search(r"https?://|www\.|@|\d{6}", r["text"]):
                continue
            for clause in re.findall("[一-鿿A-Za-z0-9 ]+", r["text"]):
                text = clause.replace(" ", "")
                if not (3 <= len(text) <= 32 and re.search("[一-鿿]",text) and re.search("[a-zA-Z]",text)):
                    continue
                try:
                    row = convert(text)
                except ValueError:
                    continue
                if any(not c.isascii() and c not in READ.get(k,"") for c,k in row["alignment"]):
                    continue
                emit(row,r["source"],r["style"],"train")
                break
    print(counts)


if __name__ == "__main__":
    prepare()
