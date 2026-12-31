# 本地 Qwen 辅助复核与候选排序蒸馏

本轮只使用 LCCC 公开训练分片。Qwen 只在 Mac 离线打分。试打窗口、系统输入法均不加载教师或本次实验的排序层。训练原文保持不变。本机日志、主动改选和用户反馈没有发送给教师。

## 小规模验证

按原始行哈希稳定抽样，截取 2–6 字和最多八字前文，包含全码与半码。保留并行修正模型前三项都是中文且前两项分差不超过 3 的输入。原文不在前三时加入原文，所有候选必须能与实际按键对齐。记录来源、文体、原始行号和文档号，按前文和键串去重。

256 组共有 872 个候选，其中 104 组额外补入了原文。教师按条件负对数似然总和给同一输入的候选打分。各候选包含相同数量的汉字，分词差异仍可能影响似然。4B 首选符合原文 142 组，9B 为 143 组。两者都支持原文 127 组，分歧 52 组，一致偏向其他候选 77 组。原文参与候选构造，以上数字只反映复核意见，不能与输入法的独立预测准确率比较。

对一致偏向其他答案的 77 组，4 组没有后文，其余 73 组用 9B 对候选所在的完整句子重新评分。62 组转为支持原文，11 组仍有分歧。复看这 11 组时发现口语、昵称和多个同样合理的说法。教师可能把少见但合理的表达改成常见写法。全部保留原文，后文只用于离线复核，不进入学生特征或训练标签。

只使用 127 组一致支持原文的样本训练八参数线性排序层。特征包括并行修正模型的字分数、前文衔接及双字词频。对照只用原文，蒸馏组各用一半原文标签和一半教师软标签，教师温度为 2。未微调输入法主干。评估时只重排学生自己的纯中文前三，不补入参考答案。其他输入保持原样。

| [开发回放](dialogue.md) | 首选命中 / 880 | 相对原模型改对 | 改错 |
|---|---:|---:|---:|
| 原并行修正 | 504 | — | — |
| 仅原文 | 496 | 33 | 41 |
| 4B 蒸馏 | 499 | 33 | 38 |
| 9B 蒸馏 | 499 | 33 | 38 |

本轮不部署。原文缺席前三的样本单靠重排无法找回，后续应区分候选缺失和排序错误。开发回放有同一来源的多个输入变体，不能估计真实使用分布。

## 复现

已准备并行修正权重、词表、公开开发快照和本机 MLX 缓存时，在 flytype 下使用已有 PyTorch 环境。评分单独使用已有的 MLX 环境。所有衍生数据与权重位于忽略目录 `private/key-actions/teacher-pilot/`。

```sh
python -m general.key_teacher prepare
dir=private/key-actions/teacher-pilot
for size in 4b 9b; do
    private/scorer/bin/python -m general.score "$dir/input.jsonl" --size "$size" --batch 8 -o "$dir/$size.jsonl"
done
python -m general.key_teacher pilot
python -m general.key_teacher audit-input
private/scorer/bin/python -m general.score "$dir/audit-input.jsonl" --size 9b --batch 8 -o "$dir/audit-9b.jsonl"
python -m general.key_teacher audit
```

[教师模型版本和离线评分](../../general/score.py) · [抽样、复核和排序训练](../../general/key_teacher.py)
