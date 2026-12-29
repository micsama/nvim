"""Small offline demonstration for four fixed collisions with known segment boundaries."""

from adapt import train, mixed, Tiny, np


def offsets(m):
    return {
        "".join(b).replace("##", ""): float(
            np.mean(
                [
                    m.pair(t, a, b)
                    for group in train["".join(b).replace("##", "")]
                    for t in group
                ]
            )
        )
        for l, r, a, b in mixed
    }


if __name__ == "__main__":
    m = Tiny()
    bias = offsets(m)
    print("estimated bilingual prior offsets", bias)
    for text, word, right in [
        ("我希望外", "keys", "起来"),
        ("这个服务是否", "keys", ""),
        ("获取这个对象的", "keys", ""),
        ("后端服务使用的编程语言是", "go", ""),
        ("我已经去", "go", ""),
        ("爸爸妈妈都很", "ai", ""),
        ("我们准备用生成式", "ai", ""),
        ("这个应用需要重新设计", "ui", ""),
        ("今天上午九", "ui", ""),
    ]:
        a, b = next(
            (a, b) for l, r, a, b in mixed if "".join(b).replace("##", "") == word
        )
        labels = ([a, "壳用"] if word == "keys" else [a]) + [b]
        raw = m.forward(*m.inputs(text, labels, right))[0]
        scores = raw.copy()
        scores[-1] += bias[word]
        names = labels[:-1] + [
            {"ai": "AI", "ui": "UI", "keys": "keys", "go": "Go"}[word]
        ]
        print(
            text + "[" + word + "]" + right,
            "→",
            text + names[np.argmax(scores)] + right,
            "|",
            list(zip(names, [round(float(z), 2) for z in scores])),
        )
