from adapt import *

stress = {
    "keys": (
        [
            "部署后请验证所有接口均",
            "这个字典的缓存服务当前不",
            "线上数据库是否",
            "产品团队确认新功能已经",
        ],
        [
            "打印字典的",
            "列出对象的全部",
            "这里要访问对象的属性名，也就是",
            "循环读取这个映射的",
        ],
    ),
    "go": (
        [
            "这个接口我们已经测",
            "后端工程师说之前用",
            "这个项目的源代码我读",
            "这套编程语言我也学",
        ],
        [
            "这个软件用的语言叫",
            "除了其他语言我也在学",
            "这本书是一本编程入门书，讲的是",
            "我打算把服务端改写成",
        ],
    ),
    "ai": (
        [
            "他对写代码一直充满热",
            "设计师对这个界面又恨又",
            "他对人工智能的热情源于对数学的热",
            "写程序是因为热",
        ],
        [
            "现在孩子们都在学",
            "这张照片是用什么做的？用",
            "这段话听起来像是",
            "朋友给我推荐了一款会写歌的",
        ],
    ),
    "ui": (
        ["我调试这个组件", "我打开设计稿", "用户点击按钮", "开发这个应用"],
        [
            "这个按钮属于软件的",
            "这家公司的主要工作是设计",
            "我们今天只讨论界面，也就是",
            "请改改软件的",
        ],
    ),
}
m = Tiny()
beta = np.load("models/semantic/mixed-head.npy")
for name, data in [("standard", test), ("stress", stress)]:
    all_hits = []
    for l, r, a, b in mixed:
        k = "".join(b).replace("##", "")
        scores = [[features(m, t, a, b)[1] for t in group] for group in train[k]]
        center = np.mean(scores)
        for sign, items in zip([1, -1], data[k]):
            for t in items:
                v, raw = features(m, t, a, b)
                scores = [raw, raw - center, np.r_[v, 1] @ beta]
                all_hits.append(np.array(scores) * sign > 0)
    print(
        name,
        "raw | calibrated per key | head",
        np.sum(all_hits, 0),
        "of",
        len(all_hits),
    )
for t in [
    "我希望外",
    "我希望外壳用起来",
    "获取这个对象的",
    "这个服务现在是否",
    "刚才有个接口不",
]:
    v, d = features(m, t, "可用", ["key", "##s"])
    print(t, d, np.r_[v, 1] @ beta)
