"""Local NumPy inference for the fixed BypBERT tiny checkpoint. No remote code."""

from pathlib import Path
from time import perf_counter_ns
import json, numpy as np

folder = Path(__file__).resolve().parents[1] / "models/semantic"


def load_weights():
    path = folder / "model.safetensors"
    if path.stat().st_size != 34764608:
        raise ValueError("Incomplete or different checkpoint")
    raw = path.read_bytes()
    off = 8 + int.from_bytes(raw[:8], "little")
    hdr = json.loads(raw[8:off])
    w = {}
    for k, v in hdr.items():
        if k == "__metadata__":
            continue
        assert v["dtype"] == "F32"
        a, b = v["data_offsets"]
        w[k] = np.frombuffer(
            raw, offset=off + a, count=(b - a) // 4, dtype="<f4"
        ).reshape(v["shape"])
    return w


def gelu(x):
    return (x * 0.5) * (1 + np.tanh(0.79788456 * x * (1 + 0.044715 * x * x)))


class Tiny:
    def __init__(self):
        self.w = w = load_weights()
        self.v = json.loads((folder / "tokenizer.json").read_text())["model"]["vocab"]
        self.emb = w["bert.embeddings.word_embeddings.weight"]
        self.pos = (
            w["bert.embeddings.position_embeddings.weight"]
            + w["bert.embeddings.token_type_embeddings.weight"][0]
        )
        for i in range(4):
            p = f"bert.encoder.layer.{i}.attention.self."
            for suffix in [".weight", ".bias"]:
                w[p + "qkv" + suffix] = np.concatenate(
                    [w.pop(p + k + suffix) for k in ["query", "key", "value"]]
                )

    def norm(self, x, p):
        y = x - x.mean(axis=-1, keepdims=True)
        return (
            y
            / np.sqrt((y * y).mean(axis=-1, keepdims=True) + 1e-12)
            * self.w[p + ".weight"]
            + self.w[p + ".bias"]
        )

    def lin(self, x, p):
        return x @ self.w[p + ".weight"].T + self.w[p + ".bias"]

    def hidden(self, ids):
        b, n = ids.shape
        x = self.norm(self.emb[ids] + self.pos[:n], "bert.embeddings.LayerNorm")
        for i in range(4):
            p = f"bert.encoder.layer.{i}."
            q, k, v = (
                self.lin(x, p + "attention.self.qkv")
                .reshape(b, n, 3, 4, 64)
                .transpose(2, 0, 3, 1, 4)
            )
            a = (q @ k.swapaxes(-1, -2)) * 0.125
            a = np.exp(a - a.max(axis=-1, keepdims=True))
            a /= a.sum(axis=-1, keepdims=True)
            att = (a @ v).transpose(0, 2, 1, 3).reshape(b, n, 256)
            h = self.norm(
                x + self.lin(att, p + "attention.output.dense"),
                p + "attention.output.LayerNorm",
            )
            x = self.norm(
                h
                + self.lin(
                    gelu(self.lin(h, p + "intermediate.dense")), p + "output.dense"
                ),
                p + "output.LayerNorm",
            )
        return x

    def inputs(self, left, candidates, right=""):
        v = self.v
        c = np.array([[v[t] for t in w] for w in candidates], dtype=np.int32)
        tokens = ["[CLS]", *left, *(["[MASK]"] * c.shape[1]), *right, "[SEP]"]
        ids = np.array([[v[t] for t in tokens]], dtype=np.int32)
        return ids, len(left) + 1, c

    def forward(self, ids, start, c):
        x = self.hidden(ids)[:, start : start + c.shape[1]]
        z = self.norm(
            gelu(self.lin(x, "cls.predictions.transform.dense")),
            "cls.predictions.transform.LayerNorm",
        )
        return (
            np.einsum("bnd,cnd->bcn", z, self.emb[c])
            + self.w["cls.predictions.bias"][c]
        ).sum(axis=-1)

    def pair(self, left, a, b, right=""):
        v = self.forward(*self.inputs(left, [a, b], right))[0]
        return v[0] - v[1]


# Hand-written controlled probes. Neither the targets nor the hidden keys are used as context.
single = [
    ("我们现在居住的城", "大家开会用的会议", "市", "室"),
    ("这是一首唐代的古", "他的职业是小学教", "诗", "师"),
    ("今天放学后我要回", "把这两个数相", "家", "加"),
    ("我给妈妈买了一束鲜", "在纸上画一幅油", "花", "画"),
    ("水在低温下会结成", "战场上有很多士", "冰", "兵"),
    ("他最喜欢的颜色是天", "这场比赛的项目是投", "蓝", "篮"),
    ("今晚的月亮很", "这辆车的重", "亮", "量"),
    ("过马路一定要注意安", "每个公民都有投票", "全", "权"),
]
double = [
    ("看一下现在的北京时间再约个", "理论还需要结合", "时间", "实践"),
    ("公民享有受教育的", "官员不得滥用手中的", "权利", "权力"),
    ("睡前妈妈给孩子讲了一个", "今天股票大跌导致整个", "故事", "股市"),
    ("他的梦想终于变成了", "屏幕无法正常", "现实", "显示"),
    ("我们用勾股定理推导出计算", "拟录用人员名单现予以", "公式", "公示"),
    ("这是一个典型的化学", "居民向政府部门", "反应", "反映"),
    ("这次会议采用线上的", "车辆在高速公路上", "形式", "行驶"),
    ("我们要理解这次改革的", "如果大家对决议没有", "意义", "异议"),
]
mixed = [
    (
        "服务已经恢复，现在可以正常使用，所有功能均",
        "获取这个对象的",
        "可用",
        ["key", "##s"],
    ),
    ("我已经去", "后端服务使用的编程语言是", "过", ["go"]),
    ("爸爸妈妈都很", "我们准备用生成式", "爱", ["ai"]),
    ("今天上午九", "这个应用需要重新设计", "时", ["ui"]),
]


def test(m):
    from prepare import convert

    for data in (single, double, mixed):
        hits = both = 0
        for l, r, a, b in data:
            k = convert(a)["keys"]
            assert k == (
                convert(b)["keys"]
                if isinstance(b, str)
                else "".join(b).replace("##", "")
            ), (a, b, k)
            x = m.pair(l, a, b)
            y = m.pair(r, a, b)
            hits += int(x > 0) + int(y < 0)
            both += int(x > 0 and y < 0)
            print(k, a, b, l, round(float(x), 2), r, round(float(y), 2))
        print(
            "top1",
            hits,
            "/",
            2 * len(data),
            "both contexts correct",
            both,
            "/",
            len(data),
        )


def bench(m):
    prompts = "我想试试看这个输入法能不能理解完整的上下文然后选择正确的候选词" * 4
    cand = [
        "时间",
        "实践",
        "事件",
        "世界",
        "实现",
        "视线",
        "市场",
        "实际",
        "需求",
        "数据",
        "输入",
        "重点",
        "训练",
        "使用",
        "开发",
        "设计",
    ]
    for n, b in [(16, 1), (32, 1), (64, 1), (32, 8)]:
        args = m.inputs(prompts[: n - 4], cand)
        args = (np.repeat(args[0], b, axis=0), *args[1:])
        for _ in range(20):
            z = m.forward(*args)
        assert np.isfinite(z).all() and z.shape == (b, len(cand))
        times = []
        for _ in range(300):
            t = perf_counter_ns()
            m.forward(*args)
            times.append((perf_counter_ns() - t) / 1e6)
        print(
            "tokens",
            n,
            "batch",
            b,
            "score 16 candidates per item, ms p50 p95 p99",
            np.round(np.percentile(times, [50, 95, 99]), 3),
            flush=True,
        )


if __name__ == "__main__":
    m = Tiny()
    test(m)
    bench(m)
