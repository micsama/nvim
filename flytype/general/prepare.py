"""Offline Mandarin / Latin -> synthetic Xiaohe keys, character aligned."""

from pathlib import Path
from pypinyin import lazy_pinyin
import re
import json
import hashlib


root = Path(__file__).resolve().parents[1]
READ = json.loads((root / "cursor/assets/readings.json").read_text())
special = {"嗯": "en", "鞥": "eng", "昂": "ang"}
initial = {"zh": "v", "ch": "i", "sh": "u"}
final = dict(
    zip(
        "iu ei uan ue ve un uo ie ong iong ing uai ai en eng iang uang ang ian an ou ia ua iao ao ui in".split(),
        "qwrtt yopsskkdfgllhmjzxxncvb".replace(" ", ""),
    )
)
assert len(final) == 27


def encode(p):
    if p[0] in "aoe":
        if len(p) == 1:
            return p * 2
        if len(p) == 2:
            return p
        if p in ("ang", "eng"):
            return p[0] + final[p]
        raise ValueError(p)
    sh = initial.get(p[:2], p[0])
    yun = p[2:] if p[:2] in initial else p[1:]
    if not yun or not yun.isascii() or len(yun) > 1 and yun not in final:
        raise ValueError(p)
    return sh + final.get(yun, yun)


def convert(t):
    parts = []
    mask = ""
    keys = ""
    for m in re.finditer(r"[一-鿿]+|[A-Za-z0-9]+|.", t):
        v = m.group()
        if "一" <= v[0] <= "鿿":
            pys = lazy_pinyin(v, errors="default")
            if len(pys) != len(v):
                raise ValueError(v)
            for s in re.finditer("一行代码|两行代码|这行代码", v):
                pys[s.start() + 1] = "hang"
            for c, p in zip(v, pys):
                k = encode(special.get(c, p))
                if not re.fullmatch("[a-z]{2}", k):
                    raise ValueError(p)
                parts.append([c, k])
                keys += k
                mask += "ZZ"
        elif v.isalnum() and v.isascii():
            parts.append([v, v.lower()])
            keys += v.lower()
            mask += "E" * len(v)
        elif not v.isspace():
            raise ValueError(v)
    return dict(target=t, keys=keys, mask=mask, alignment=parts)


def clauses(path):
    s = path.read_text()
    s = re.sub(
        r"\A---.*?\n---|^ *~~~.*?^ *~~~|^ *```.*?^ *```", "\n", s, flags=re.S | re.M
    )
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"{{.*?}}|<[^>\n]*>|https?://\S+", "，", s)
    for seg in re.findall(r"[一-鿿a-zA-Z \t]+", s):
        t = " ".join(seg.split())
        if len(re.findall("[一-鿿]", t)) >= 3 and len(t) <= 36:
            try:
                r = convert(t)
            except ValueError:
                continue
            if len(r["keys"]) <= 64:
                yield r


def prepare():
    seen = set()
    output = []
    source_map = []
    for line in (root / "data/manifest.tsv").read_text().splitlines():
        partition, url, sha = line.split("\t")
        name = url.split("/")[-2]
        path = root / "data/corpus" / (name + ".md")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Source changed: {name}")
        count = 0
        for row in clauses(path):
            if row["keys"] in seen:
                continue
            seen.add(row["keys"])
            output.append(
                json.dumps(dict(**row, doc=name, split=partition), ensure_ascii=False)
            )
            count += 1
        source_map.append((name, partition, url, sha, count))
    dev = max(name for name, part, *_ in source_map if part == "train")
    (root / "data/sources.tsv").write_text(
        "split\tdoc\trows\turl\tsha256\n"
        + "".join(
            f"{'dev' if name == dev else part}\t{name}\t{n}\t{url}\t{sha}\n"
            for name, part, url, sha, n in source_map
        )
    )
    result = "\n".join(output) + "\n"
    (root / "data/examples.jsonl").write_text(result)
    print(len(output), "examples", hashlib.sha256(result.encode()).hexdigest())


if __name__ == "__main__":
    prepare()
