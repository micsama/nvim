from semantic import *
import time

m = Tiny()
for left, right in [("我希望外", "起来"), ("这个服务是否", ""), ("获取这个对象的", "")]:
    print(
        left,
        right,
        "壳用 可用 keys",
        m.forward(*m.inputs(left, ["壳用", "可用", ["key", "##s"]], right)),
    )
text = "我想试试看这个输入法能不能理解完整的上下文然后选择正确的候选词"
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
seq = [m.inputs((text[i:] + text[:i])[:28], cand) for i in range(len(text))]
for a in seq:
    m.forward(*a)
ms = []
for i in range(240):
    time.sleep(0.100)
    a = seq[i % len(seq)]
    t = perf_counter_ns()
    m.forward(*a)
    ms.append((perf_counter_ns() - t) / 1e6)
print(
    "240 paced forwards, idle gap 100ms, 32 tokens, 16 two-token options, ms p50 p95 p99 max",
    np.percentile(ms, [50, 95, 99, 100]).round(3),
)
np.savetxt("results/paced-ms.txt", ms, fmt="%.6f")
