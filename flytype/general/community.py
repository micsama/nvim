"""Local-only, capped community adaptation set for the fixed balanced vocabulary."""
import csv
import json
import random
import re
from collections import Counter

from general.expand import DATA, ROOT, SRC, convert, exclusions
from general.rednote import skip


def posts():
    links = set()
    for path in sorted((SRC / "tieba-posts").glob("*page_*.json")):
        page = path.stem.split("_")[-1]
        for i, post in enumerate(json.loads(path.read_text())):
            if post["链接"] in links:
                continue
            links.add(post["链接"])
            for j, text in enumerate([post["标题"], post["楼主内容"], *post["回复列表"]]):
                yield f"tieba-posts:forum:{page}:{i}:{j}", text
    with (SRC / "weibo-posts/train.csv").open() as f:
        for i, row in enumerate(csv.DictReader(f)):
            yield f"weibo-posts:post:{i}", row["text"]


def fragments():
    for line in (DATA / "comment-review.jsonl").open():
        row = json.loads(line)
        if row["keys"]:
            yield f'{row["source"]}:comment:{row["row"]}:{row["turn"]}', row["keys"], row["text"]
    for ref, body in posts():
        if not body or skip.search(body):
            continue
        for text in re.split(r"[，。！？、；,!?\s]+", body):
            if re.fullmatch("[一-鿿]{3,24}", text):
                try:
                    yield ref, convert(text)["keys"], text
                except ValueError:
                    continue


def prepare():
    table = json.loads((ROOT / "private/cursor-balanced/config.json").read_text())["table"]
    blocked, seen = exclusions()
    for name in ("extra", "more", "balanced"):
        seen.update(line.rstrip().split("\t")[2] for line in (DATA / (name + ".tsv")).open())
    for split in ("dev", "test"):
        blocked.update(line.split("\t")[1] for line in (DATA / f"lccc/{split}.tsv").open())
    pools = {}
    for ref, keys, text in fragments():
        if text in seen or keys in blocked or skip.search(text):
            continue
        if re.search(r"(.)\1{2}|广告|抽奖|代购|转发|加群|关注我|招聘|推广|回复|私聊", text):
            continue
        if all(c in table.get(keys[2*i:2*i+2], "") for i, c in enumerate(text)):
            pools.setdefault(ref.split(":")[0], []).append((ref, keys, text))
            seen.add(text)
    rng = random.Random(17)
    counts = Counter()
    with (DATA / "community.tsv").open("w") as out:
        for source, pool in pools.items():
            for record in rng.sample(pool, min(40000, len(pool))):
                print(*record, sep="\t", file=out)
                counts[source] += 1
    print(counts, sum(counts.values()))


if __name__ == "__main__":
    prepare()
