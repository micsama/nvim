"""Toy disambiguation probe. English versus Chinese only, balanced designed prompts."""

from semantic import Tiny, np, mixed, gelu
from time import perf_counter_ns

# Positive means Chinese. Features use only committed left context and masked positions.
train = {
    "keys": (
        [
            "维修结束后设备重新",
            "请检查服务器是否",
            "这款插件在浏览器上也能正常运行，目前仍然",
            "附近没有其他停车位，现在只有一个车位",
            "这个版本的所有功能都已经",
            "系统升级期间服务暂不",
            "网络恢复后这几个接口均",
            "存储空间还剩多少容量",
        ],
        [
            "返回字典的全部键，也就是",
            "遍历散列表的所有",
            "在代码中调用对象方法",
            "对映射取出所有的",
            "这个方法返回键名列表，英文叫",
            "把字典里的键单独保存到变量",
            "请打印这个集合的所有",
            "这个函数用于枚举属性名，名称是",
        ],
    ),
    "go": (
        [
            "这个故事我从来没有听说",
            "那座山我们以前爬",
            "这本书我已经读",
            "这个地方你来",
            "他好像在这里工作",
            "这部电影你看",
            "我在北京生活",
            "你以前有没有试",
        ],
        [
            "这个工具用什么语言实现的？用",
            "我们决定把服务重写成",
            "谷歌推出的开源编程语言叫",
            "这个项目的主要开发语言为",
            "用来写微服务的语言是",
            "下载并安装最新版本的",
            "请在命令行执行",
            "这个编译器支持的语言包括",
        ],
    ),
    "ai": (
        [
            "我对家乡充满了热",
            "我对你的感情就是",
            "希望我们永远相",
            "这份礼物表达了孩子们的",
            "每一个孩子都需要关心和",
            "没有什么比父母的",
            "他对音乐始终怀着热",
            "我最珍惜的是家人的",
        ],
        [
            "人工智能的英文缩写是",
            "这个产品集成了大模型驱动的",
            "我们想把智能助手接入",
            "让机器自动写代码需要用到",
            "这家公司的主营业务是人工智能，也就是",
            "我们的算法团队负责开发",
            "我打算学习深度学习与",
            "下一代智能手机支持端侧",
        ],
    ),
    "ui": (
        [
            "我今天出门",
            "飞机起飞",
            "这个错误发生在程序启动",
            "每天早上八",
            "他走进房间的那一刻，也就是下雨",
            "我们第一次见面",
            "遇到困难",
            "当系统检测到异常",
        ],
        [
            "请统一应用的界面风格，重新绘制",
            "这个页面看起来很乱，需要优化",
            "新版软件的用户界面简称",
            "产品经理正在和设计师讨论",
            "先完成交互设计再画",
            "前端工程师需要调整按钮的",
            "需要把这套视觉规范应用到",
            "这个组件库自带一套新的",
        ],
    ),
}
test = {
    "keys": (
        [
            "授权成功，插件现在已经",
            "马上要开会了，这间会议室还",
            "如果没有连接互联网，这项服务就不再",
            "检测结果显示两块硬盘都",
        ],
        [
            "我想拿到这个映射的全部键名，可以调用",
            "在字典上使用返回键的函数",
            "给我这个对象里所有的",
            "先提取所有键，再对列表排序，第一步调用",
        ],
    ),
    "go": (
        [
            "小时候我在这个小镇住",
            "这件事我们刚刚讨论",
            "明天还要从这条桥上走",
            "你有没有学",
        ],
        [
            "并发服务最终选定的语言为",
            "这个后端是用哪门语言写的？",
            "换掉之前的脚本语言，改用",
            "用静态编译语言开发，团队选了",
        ],
    ),
    "ai": (
        [
            "这首歌写的是母亲对孩子的",
            "人与人之间最重要的是信任和",
            "他对数学有着发自内心的热",
            "我希望家人都能感受到我的",
        ],
        [
            "最近特别流行的是生成式",
            "想自动给照片去掉背景，试试用",
            "现在很多程序员都在用编程辅助工具，例如",
            "给搜索引擎加上对话功能需要引入",
        ],
    ),
    "ui": (
        ["列车将在下午三", "我打开这个文件", "下次再遇到这种情况", "等到电影结束"],
        [
            "这个客户端换了全新的",
            "把这张设计稿还原成手机端的",
            "图标太小了，我们得改一下",
            "这次迭代只修改前端的",
        ],
    ),
}


def features(m, left, a, b):
    ids, start, c = m.inputs(left, [a, b])
    h = m.hidden(ids)[0]
    x = h[start : start + c.shape[1]]
    z = m.norm(
        gelu(m.lin(x, "cls.predictions.transform.dense")),
        "cls.predictions.transform.LayerNorm",
    )
    scores = (
        np.einsum("nd,cnd->cn", z, m.emb[c]) + m.w["cls.predictions.bias"][c]
    ).sum(axis=1)
    vecs = [x.mean(0), h[1:start].mean(0), h[start - 1]]
    return np.concatenate([x / np.linalg.norm(x) for x in vecs]), scores[0] - scores[1]


def fit(X, y):
    mean = X.mean(0)
    A = X - mean
    beta = A.T @ np.linalg.solve(A @ A.T + 0.2 * np.eye(len(y)), y)
    return np.r_[beta, -mean @ beta]


def run():
    m = Tiny()
    xs = []
    ys = []
    labels = []
    validation = []
    for left, right, a, b in mixed:
        k = "".join(b).replace("##", "")
        for sign, items in zip([1, -1], train[k]):
            for text in items:
                vec, raw = features(m, text, a, b)
                xs.append(vec)
                ys.append(sign)
                labels.append(k)
        assert not set(sum(train[k], [])) & set(sum(test[k], []))
        for sign, items in zip([1, -1], test[k]):
            for text in items:
                validation.append((k, sign, text, *features(m, text, a, b)))
    X = np.array(xs)
    y = np.array(ys)
    beta = fit(X, y)
    np.save("models/semantic/mixed-head.npy", beta.astype("f"))
    print("Training:", X.shape)
    for k in train:
        subset = np.array(labels) != k
        held = fit(X[subset], y[subset])
        metrics = []
        for key, sign, text, vec, raw in validation:
            if key != k:
                continue
            scores = np.array([raw, np.r_[vec, 1] @ beta, np.r_[vec, 1] @ held])
            print(k, "Z" if sign == 1 else "E", text, scores.round(3))
            metrics.append(sign * scores > 0)
        print(k, "hits out of 8 (raw, head, leave-key-out)", np.sum(metrics, 0))
    print(
        "All 32 probes (raw, head)",
        np.sum(
            [(s * d > 0, s * (np.r_[v, 1] @ beta) > 0) for k, s, t, v, d in validation],
            0,
        ),
    )
    print("Earlier development examples")
    for left, right, a, b in mixed:
        for t in [left, right]:
            vec, d = features(m, t, a, b)
            print(a, b, t, round(float(d), 3), round(float(np.r_[vec, 1] @ beta), 3))
    times = []
    for i in range(325):
        t = perf_counter_ns()
        v, raw = features(
            m,
            "请帮我判断这段文字中是否包含需要保留英文的专用技术词汇以及缩写"[:28],
            "可用",
            ["key", "##s"],
        )
        result = v @ beta[:-1] + beta[-1]
        if i >= 25:
            times.append((perf_counter_ns() - t) / 1e6)
    print(
        "BERT plus binary head, one pair, ms p50 p95 p99",
        np.percentile(times, [50, 95, 99]).round(3),
    )


if __name__ == "__main__":
    run()
