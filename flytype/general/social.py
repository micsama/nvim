"""Prepare public LCCC-base Weibo conversations locally. Never exports post text."""

import re
import json
import hashlib
import multiprocessing
from collections import Counter
from general.dataset import ROOT
from general.prepare import convert
from general.prepare_data import BASE, digest

DIR = BASE.parent / "lccc"
READ = json.loads((ROOT.parent / "flypy-lab/cursor/assets/readings.json").read_text())


def dialogs(name):
    import pyarrow.parquet as pq

    if name == "train":
        meta = pq.read_metadata(DIR / "train.footer")
        source = DIR / "train.part"
        parquet = pq.ParquetFile(source, metadata=meta)
        for i in range(meta.num_row_groups):
            column = meta.row_group(i).column(0)
            if (
                column.dictionary_page_offset + column.total_compressed_size
                > source.stat().st_size
            ):
                break
            yield from parquet.read_row_group(i).column("dialog").to_pylist()
    else:
        yield from pq.read_table(DIR / (name + ".parquet")).column("dialog").to_pylist()


def clean(values):
    output = []
    for i, utterance in enumerate(values):
        text = re.sub(r"\s+", "", utterance)
        if re.search(
            r"@|https?://|www\.|[0-9]{5,}|[零〇一二三四五六七八九]{7,}|微信号|手机号|加我QQ|\uFFFD",
            text,
            re.I,
        ):
            continue
        # Preserve informal reduplication, end particles and interjections.
        text = re.sub(r"[，。？！、：；“”‘’…,.?!;:~～]+", "", text)
        if (
            len(text) > 24
            or len(text) < 3
            or not re.fullmatch("[一-鿿a-zA-Z0-9]+", text)
        ):
            continue
        if len(re.findall("[一-鿿]", text)) < 3:
            continue
        try:
            r = convert(text)
        except ValueError:
            continue
        if any(c not in READ.get(q, "") for c, q in r["alignment"] if not c.isascii()):
            continue
        output.append((i, r["keys"], text, "E" in r["mask"]))
    return output


def prepare():
    fixed = [
        r.split("\t")[1] for r in (ROOT / "data/cases.tsv").read_text().splitlines()
    ]
    taken = set(fixed)
    old = {
        line.split("\t")[1] for line in (BASE / "aligned.tsv").read_text().splitlines()
    }
    old.update(
        line.split("\t")[0] for line in (BASE / "mdn.tsv").read_text().splitlines()
    )
    taken.update(old)
    counts = {}
    with (
        multiprocessing.get_context("spawn").Pool(5) as pool,
        (DIR / "social.tsv").open("w") as dest,
        (DIR / "mixed.tsv").open("w") as mixed,
    ):
        for source, part in [
            ("test", "test"),
            ("validation", "dev"),
            ("train", "train"),
        ]:
            stat = Counter()
            for di, dialog in enumerate(
                pool.imap(clean, dialogs(source), chunksize=256)
            ):
                stat["dialogs"] += 1
                used = 0
                for turn, key, text, english in dialog:
                    if key in taken or any(k in key for k in fixed):
                        stat["duplicate_or_reserved"] += 1
                        continue
                    taken.add(key)
                    if english:
                        print(part, key, text, di, turn, sep="\t", file=mixed)
                        stat["mixed"] += 1
                        continue
                    if used >= 2 and part == "train":
                        continue
                    if part != "train" and (used >= 1 or len(text) < 4 or turn == 0):
                        continue
                    print(part, key, text, di, turn, sep="\t", file=dest)
                    used += 1
                    stat["samples"] += 1
                    stat["characters"] += len(text)
                    stat["replies"] += int(turn > 0)
            counts[part] = dict(stat)
            print(part, dict(stat), flush=True)
    for part in ("dev", "test"):
        values = [
            r.split("\t")[:3]
            for r in (DIR / "social.tsv").read_text().splitlines()
            if r.startswith(part + "\t")
        ]
        values.sort(key=lambda row: digest(row[1]))
        with (DIR / (part + ".tsv")).open("w") as f:
            for row in values[:1500]:
                print(*row, sep="\t", file=f)
        assert len(values) >= 1500
    files = {
        f: hashlib.sha256((DIR / f).read_bytes()).hexdigest()
        for f in (
            "train.footer",
            "train.part",
            "validation.parquet",
            "test.parquet",
            "social.tsv",
            "mixed.tsv",
        )
    }
    (ROOT / "results/social-data.json").write_text(
        json.dumps(dict(stats=counts, sha256=files), indent=2)
    )


if __name__ == "__main__":
    prepare()
