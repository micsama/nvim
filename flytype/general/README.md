# 小鹤语料箱与整句模型

打开 [小鹤语料箱](../小鹤语料箱.app)，粘贴后按 ⌘ Return。也可以把 UTF-8 的 TXT 或 Markdown 放进 [投放文件夹](../private/投放)。窗口打开时会自动整理，关闭期间放入的文件下次启动时一起整理。

原文以本地明文保存。训练副本在 private/examples.jsonl，切句后自动注音、转小鹤双拼、去重并排除留出键码，不按关键词删内容。删除原文文件后重新整理，副本也会更新。不会主动读取剪贴板、聊天软件或试打历史。没有安排定时训练。

## 0.2 前文试打

[系统输入源与本机日志说明](../../flypy-lab/README.md)。语料箱与真实反馈日志相互独立。Git 中只带代码、模型、必要资源和公开测试结果，大型语料快照留在本机。

[小鹤前文试打](../../flypy-lab/build/小鹤前文试打.app) 直接用 cursor-v2 生成候选。它从 social-v1 权重开始训练，增加已上屏汉字和末尾半个音节两类输入。运行时只加载这一份模型，1,547,257 个参数，FP16 safetensors 约 3.1 MB，Accelerate 用的 FP32 文件约 6.2 MB。

先按原句划分训练和评测，再在每轮训练时随机选光标和停键位置。例句「我们明天再去吧」可变成前文「我们明天」、按键 `zdqu`、答案「再去」。也可以停在 `zdq`，仍以「再去」为答案。前文只作输入，后面的「吧」不可见。对末尾半音节，训练和解码都允许所有首键相同的字。20% 的样本保留整句，其他样本随机切窗，其中一半去掉末键。训练使用原有 331,167 条公开中文样本，按抽样次数计，未读取个人投放内容。

[训练记录](../results/cursor-training.json) · [片段与整句评测](../results/cursor-eval.json) · [原生回放](../../flypy-lab/results/cursor-native.txt)

评测从 3,128 条完整测试句各抽一个有前文的片段，固定种子 72。complete 和 partial 对同一片段分别保留、去掉末键。empty 没有前文，other 在相同长度分组内逆序配对前文，left_keys 用前文对应的双拼，left 用原字。unseen 排除训练中出现过相同「末尾至多八字前文＋答案」的片段。full 另测空前文原句，不能跟较短片段的首选率直接比较。评测的 top9 是正确答案出现在模型前九个整句候选中的次数，0.2.2 对短词会展示最多 12 个整词，较长句展示前三个，其余位置留给单字和原文。

| 片段首选完全正确 | 无前文 | 前文转双拼 | 前文原字 |
|---|---:|---:|---:|
| 完整键码 | 51.50% | 68.96% | 70.52% |
| 最后少一键 | 22.47% | 40.86% | 43.29% |

从头打原句的首选完全正确率为 47.70%，0.1.6 为 48.69%。[窗口按键测试](../../flypy-lab/results/cursor-smoke.txt)记录连续合成按键从调用 keyDown 到返回的耗时，不含屏幕显示等待。整句排序实验使用开发集，独立于应用权重，见[训练目标对照](../results/cursor-objective.json)。

在 flytype 目录复现，需已有公开语料快照和 social-v1。

```sh
.venv/bin/python -m general.check_windows
.venv/bin/python -m general.train --cursor
.venv/bin/python -m general.eval_cursor
.venv/bin/python -m general.objective
bash ../flypy-lab/build-cursor.sh --check
```

## 0.1.6 对照模型

0.1.6 使用公开文本训练的 social-v1，独立于语料箱。每个完整音节一个向量，4 层双向空洞卷积并行计算同音字分数，通道宽度 128，间隔 1、1、2、4。共有 909,433 个参数，训练见过 4,957 个汉字。FP16 权重在 checkpoints/social-v1/encoder.safetensors，应用使用 3.64 MB 的 FP32 权重和 Accelerate。输入端仍由 Rime 提供初始解码。

只对 4 至 24 字的对齐中文全码句生效。模型接收本次键码，未接入上轮对话。4 字仅补候选，5 字起可改首选。已有完整专名、手动选字、超出训练字表的路径仍交给原引擎。开发集上按修对数减两倍误改数选出 2.5 的原字分数加成。详见[实际候选回放](../results/native-016.json)和[独立对照](../results/social-eval.json)。

## 语料

- [LCCC-base](https://huggingface.co/datasets/thu-coai/lccc) 来自 Huang 等人的[微博对话项目](https://github.com/thu-coai/CDial-GPT)。本次用训练首分片开头的 132,000 组对话，提取 242,437 条纯中文训练片段。中英数字混输另存 16,119 条，尚未用于这个全码模型。保留对话编号和轮次。验证和测试取官方分别留出的回复各 1,500 条，按键码去重。是历史清洗数据，不代表实时网络用语。原始样本保存在 data/corpus/lccc，训练分片使用版本 81d998c10513b24cd560be3448d693e80d753fdc 的 base/lccc-train-00000-of-00002.parquet 前 16 MiB 和尾部 2 MiB 的元数据，只读取完整行组。见[分组与摘要](../results/social-data.json)。
- [Tatoeba 普通话例句](https://tatoeba.org/zh-cn/downloads)，[作者](contributors.txt)，CC BY 2.0 FR。转简体、切句、转码，保留 77,789 条训练例句。MDN contributors 中文 JavaScript 文档提取 3,647 个训练片段，每轮采样三次，[出处](../data/sources.tsv)，CC BY-SA 2.5。对照模型 context-v1 只用这两类。两次训练数据量和字表也不同，改善不能全部归因于文体。
- 0.1.6 对照评测均为空前文、自动转音、无错键的整句回放。多音字可能标错。原首选均保留在首页。技术组 96 句首选总分持平，修对和误改各 7 句。

## 本地开发

在 flytype 目录运行。已有本地快照，重新整理微博分片需要 pyarrow 23.0.1。语料箱使用同目录的虚拟环境。公开模型和个人模型分开保存在 checkpoints 和 private，个人训练只使用纯中文片段，不会自动替换应用内的模型。

```sh
bash general/build-inbox.sh
.venv/bin/python -m general.check_inbox
.venv/bin/python -m general.inbox
# 显式训练个人版
.venv/bin/python -m general.train --personal
# 从已有快照复现公开模型
.venv/bin/python -m general.train --social
.venv/bin/python -m general.eval
.venv/bin/python -m general.export
.venv/bin/python -m general.verify_native
```

## 去掉 Rime 底稿的离线对照

[直接解码结果](../results/direct-016.json)来自同一批 3,128 条完整键码。运行 `.venv/bin/python -m general.verify_native` 可复测。direct 仅接收各位置的合法同音字及模型分数，按总分提取完整句子。模型看到整串键码，但生成第几个字不依赖前面具体选了哪个字。旧版 standalone 的 top9 曾合并基础候选，现已改为只统计模型生成的句子。

| 整句完全正确 | 首选 | 前 3 | 前 9 |
|---|---:|---:|---:|
| 0.1.6 | 1,523 | 1,750 | 1,750 |
| social-v1 直接解码 | 1,513 | 1,935 | 2,253 |

现版候选还包含单字和词组，直接解码的 9 个位置都给整句。对照使用空前文和正确键码，不能反映半音节、错键和真实选词操作。0.1.6 保留原引擎。
