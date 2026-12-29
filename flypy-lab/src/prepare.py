"""Offline Mandarin / Latin -> synthetic Xiaohe keys, character aligned."""

from pathlib import Path
from pypinyin import lazy_pinyin
import re, json, hashlib
from collections import Counter

root = Path(__file__).resolve().parents[1]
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


test = {
    "modules",
    "closures",
    "using_promises",
    "indexed_collections",
    "regular_expressions",
}
if __name__ == "__main__":
    for t, k in [
        ("嗯鞥昂", "enegah"),
        ("一行代码", "yihhddma"),
        ("去银行", "quybhh"),
        ("你好", "nihc"),
        ("这个PR先别merge", "vegeprxmbpmerge"),
        ("中文输入法", "vswfuurufa"),
        ("性能最好", "xkngzvhc"),
        ("女儿", "nver"),
        ("学习", "xtxi"),
        ("我们", "womf"),
        ("AI", "ai"),
        ("爱", "ai"),
        ("过", "go"),
        ("时", "ui"),
    ]:
        assert convert(t)["keys"] == k, (t, k, convert(t))
    print("14 checks passed")
    for t in (
        "我希望外壳用起来和macOS原生输入法差不多",
        "这个PR先别merge",
        "性能最好16ms以下",
        "模型跑在M4上",
        "你看看呢",
        "一行代码",
        "用Go写",
        "路过这里",
        "这个UI",
        "时间",
    ):
        print(t, convert(t)["keys"])
    counts = Counter()
    seen = set()
    with (
        (root / "data/examples.jsonl").open("w") as out,
        (root / "data/manifest.tsv").open("w") as links,
    ):
        for f in sorted(
            (root / "data/corpus").glob("*.md"), key=lambda f: (f.stem in test, f.name)
        ):
            split = "test" if f.stem in test else "train"
            url = (
                "https://github.com/mdn/translated-content/blob/main/files/zh-cn/web/javascript/guide/"
                + f.stem
                + "/index.md"
            )
            print(
                split,
                url,
                hashlib.sha256(f.read_bytes()).hexdigest(),
                sep="\t",
                file=links,
            )
            for r in clauses(f):
                if r["keys"] in seen:
                    continue
                seen.add(r["keys"])
                counts[split, "mixed" if "E" in r["mask"] else "zh"] += 1
                print(
                    json.dumps(dict(**r, doc=f.stem, split=split), ensure_ascii=False),
                    file=out,
                )
    print(counts)
