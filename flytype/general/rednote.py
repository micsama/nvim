"""Extract a conservative review sample, without author or post identifiers."""
import csv
import json
import re
from collections import Counter
import pyarrow.parquet as pq
from general.corpus import DATA


def records():
    root = DATA / "sources"
    comments = root / "xhs-comments/xiaohongshu_comments_2026.parquet"
    for row in pq.read_table(comments, columns=["posted_at", "text", "topic_keyword"]).to_pylist():
        yield "xhs-comments", row["topic_keyword"], str(row["posted_at"])[:10], row["text"]
    with (root / "xhs-notes/rednote_notes.csv").open() as notes:
        for row in csv.DictReader(notes):
            yield "xhs-notes", row["search_keyword"], row["published_at"], row["post_text"]


# Skip ambiguous substitutions instead of guessing what the author meant.
skip = re.compile(r"@|https?://|www\.|[0-9]{5}|私信|私聊|求带|加我|返现|下单|领券|橱窗|种草|链接|置顶|扣[一1]|评论区|小红薯|薇信|微[信x]号|加[薇微v]|[🛰🆚]|(?<![a-z])(?:vx|wx|v信)(?![a-z])", re.I)


if __name__ == "__main__":
    seen = set()
    counts = Counter()
    with (DATA / "rednote-review.jsonl").open("w") as out:
        for source, topic, date, body in records():
            if re.search("起号|运营|带货|副业赚钱|跨境电商", topic):
                continue
            if date[:4] not in {"2025", "2026"} or not body or skip.search(body):
                continue
            for text in re.split(r"[。！？!?\n]+", body):
                text = text.strip()
                if not 3 <= len(text) <= 48 or text in seen:
                    continue
                if not re.fullmatch(r"[一-龥a-zA-Z0-9 ，、]+", text) or len(re.findall("[一-龥]", text)) < 3:
                    continue
                seen.add(text)
                counts[source, date[:4]] += 1
                print(json.dumps(dict(source=source, topic=topic, date=date, text=text), ensure_ascii=False), file=out)
    print(counts)

    # Keep the full review pool and draw a separate, reproducible topic sample.
    import random
    rows = (DATA / "rednote-review.jsonl").read_text().splitlines()
    random.Random(42).shuffle(rows)
    topics = Counter()
    with (DATA / "rednote-sample.jsonl").open("w") as out:
        for line in rows:
            topic = json.loads(line)["topic"]
            if topics[topic] < 50:
                print(line, file=out)
                topics[topic] += 1
    print(len(topics), sum(topics.values()), topics.most_common(3))
