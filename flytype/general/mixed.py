"""Build script labels from public training dialogues and forum titles."""
import json
import re
from collections import Counter

from general.expand import DATA, ROOT, SRC
from general.mixed_benchmark import reserved, variants
from general.prepare import convert
from general.script_model import DATA as LABELS


def training():
    # LCCC starts at three Han characters. Shorter key strings otherwise
    # occur almost exclusively as English tokens in this training set.
    for i, line in enumerate((SRC / "jieba/jieba-dict.txt").open()):
        word, count, _ = line.split()
        if int(count) >= 20 and re.fullmatch("[一-鿿]{1,2}", word):
            try:
                row = convert(word)
            except ValueError:
                continue
            yield "jieba", i, row

    for name in ("social", "mixed"):
        for line in (DATA / f"lccc/{name}.tsv").open():
            split, k, text, doc, _ = line.split("\t")
            if split != "train":
                continue
            if name == "social":
                row = dict(keys=k, target=text, mask="Z"*len(k), alignment=list(zip(text, re.findall("..", k))))
            else:
                row = convert(text)
                assert row["keys"] == k
            yield "lccc", int(doc), row

    import pyarrow.parquet as pq
    source = pq.ParquetFile(SRC / "v2ex/v2ex-train-00002.parquet")
    for batch in source.iter_batches(columns=["id", "title"]):
        for item in batch.to_pylist():
            title = item["title"]
            if re.search(r"https?://|www\.|@|\d{5}|加群|私聊|微信号|手机号", title):
                continue
            for segment in re.findall("[一-鿿A-Za-z0-9 ]+", title):
                if re.search("[A-Za-z0-9] +[A-Za-z0-9]", segment):
                    continue
                text = segment.replace(" ", "")
                if not (3 <= len(text) <= 32 and re.search("[一-鿿]", text) and re.search("[a-zA-Z]", text)):
                    continue
                try:
                    row = convert(text)
                except ValueError:
                    continue
                yield "v2ex", int(item["id"]), row
                break


def prepare():
    held = reserved()
    codes = json.loads((ROOT / "private/cursor-modern/config.json").read_text())["table"]
    counts = Counter()
    seen = set()
    dev = []
    # Early stopping uses a small portion of the training documents only.
    with LABELS.open("w") as out:
        def emit(source, split, row):
            k, mask = row["keys"], row["mask"]
            if (k, mask) in seen or any(s in held for s, _ in variants(k, mask)):
                return
            if any(not word.isascii() and code not in codes for word, code in row["alignment"]):
                return
            assert len(k) == len(mask) <= 64
            assert "".join(code for _, code in row["alignment"]) == k
            seen.add((k, mask))
            kind = "mixed" if "E" in mask and "Z" in mask else mask[0]
            counts[source, split, kind] += 1
            print(json.dumps(dict(row, source=source, split=split), ensure_ascii=False), file=out)

        for source, doc, row in training():
            entries = [row]
            if "E" in row["mask"]:
                for word in re.findall("[a-zA-Z0-9]+", row["target"]):
                    if re.fullmatch("[a-zA-Z]{2,24}", word):
                        entries.append(convert(word))
            for item in entries:
                if doc % 50 == 0:
                    dev.append((source, item))
                else:
                    emit(source, "train", item)
        held.update(s for k, mask in seen for s, _ in variants(k, mask))
        for source, row in dev:
            emit(source, "dev", row)
    print(counts)


if __name__ == "__main__":
    prepare()
