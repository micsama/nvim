# FlyType · 原始按键到文字

[当前整句模型与本地语料箱](general/README.md) · [早期整句实验与复现](sentence/README.md) · [可交互架构和逐句对照](../flypy-lab/docs/architecture.html)

以下是早期独立的 MLX 模型实验。目录包含代码、语料快照、训练权重和测量记录。模型从零开始训练，不调用 Rime、不查同音词表，原始模型只返回一个结果。未接入 macOS 输入源。

## 本机试用

在本目录使用已经创建的 Python 3.12 环境。MLX 运行需要能访问 Metal 的 Apple Silicon Mac。

```sh
.venv/bin/python predict.py nihc hjuu vswf JavaScript
.venv/bin/python stream.py --model tiny --bits 8 --context 我想 nihc
.venv/bin/python check.py
```

重建环境可运行以下命令。目录里的 .venv 不适合跨机器移动。

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

## 训练数据

原文来自 [MDN 中文 JavaScript 指南](https://developer.mozilla.org/zh-CN/docs/Web/JavaScript/Guide)，作者为 MDN contributors。使用本机已有的 20 篇中文 Markdown 快照，原文许可见 [MDN 仓库](https://github.com/mdn/translated-content/blob/main/LICENSE.md)。本目录按 [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/) 标明并保留原文和改编语料的来源。没有使用个人输入日志、聊天记录或应用内文本。

[实际分组清单](data/sources.tsv) 列出了每篇的地址、SHA-256、用途和样本数。[原始清单](data/manifest.tsv) 中的 15 篇开发用文档再划出 working_with_objects 一篇作验证。训练和测试之间按来源文档及完整按键串去重，没有消除短语重合。此测试集在旧项目中也做过研究。

| 分组 | 文章 | 片段 | 包含拉丁字母或数字 | 汉字位置 |
|---|---:|---:|---:|---:|
| 训练 | 14 | 3,566 | 392 | 33,827 |
| 开发 | 1 | 308 | 53 | 3,310 |
| 测试 | 5 | 2,091 | 292 | 21,212 |

prepare.py 核对来源摘要，去除代码块、标记、标点并切段，借助 pypinyin 将中文转为小鹤键码，有少量读音校正。只保留至少有三个汉字的片段。按键串去重时不分大小写，构造训练对时从原文还原英文大小写，空格不计入输入或目标。拼音自动标注有误差。原始 JSONL 的 SHA-256 为 15a196f0a04b45a7c731806ae23846bd1626474d7b91811addbe6b3d0b645c42。

dataset.py 在训练时抽取部分已提交前文，随机截短输入，并以 18% 的概率尝试在一个完整中文音节内加入一次键盘邻键替换、换位、漏键或多键。原文仍为正确标签。未完成音节只给暂不输出标签。没有生成未来续写标签。数据不含独立英文命令，错键分布也没有用真实用户校准。

## 模型

每个已观测按键都有位置，前文最多 24 个字符，当前输入最多 96 个 ASCII 字母或数字。相邻键特征为滑动窗口，每一对字母都可用，不强制奇偶分组。Tiny-raw 对照移除此表。模型用双向 Transformer、合并的 QKV 投影和共享字符嵌入。一次前向并行输出每个位置的动作和汉字。动作包括跳过、原样复制、出汉字。训练只在需要出字的位置计算汉字损失，FP32 主权重和优化器、BF16 网络计算、FP32 交叉熵。开发集损失选轮次，未映射汉字跳过训练和开发的汉字损失，正式评测保留这些位置。

8192 个符号由 128 个 ASCII/保留位置、训练汉字和补齐字符构成。训练只见过 893 种汉字，字符表大小不代表掌握的汉字数。此模型没有整句搜索、候选列表或词库兜底。每个位置的表示能看到整串输入，最终动作和字符仍独立取最大值，可能产生不连贯或不合音的组合。

## 第一轮结果

M4 Pro，MLX 0.33.0，固定随机种子 17、8 轮、batch 48、AdamW 学习率 0.0006。时间从训练循环开始算，含验证与最优权重写盘，缓存状态不同。尺寸使用十进制 MB。

| FP16 权重 | 参数 | 耗时 | 大小 | 字符错误率 ↓ | 整段全对 ↑ |
|---|---:|---:|---:|---:|---:|
| [Tiny-raw](results/tiny-raw-16.json) | 5,286,147 | 11.4 秒 | 10.58 MB | 25.27% | 19.56% |
| [Tiny](results/tiny-16.json) | 5,459,459 | 19.4 秒 | 10.92 MB | 18.01% | 29.03% |
| [Small](results/small-16.json) | 14,094,339 | 29.9 秒 | 28.19 MB | 24.72% | 20.90% |
| [Base](results/base-16.json) | 29,811,715 | 55.3 秒 | 59.63 MB | 31.17% | 14.44% |

字符错误率为输出和目标的总编辑距离除以目标字符总数。测试用完整片段和空前文。Tiny 在 2,091 条中整段正确 607 条。测试时单独注入一次换位、邻键替换、多键、漏键，错误率依次为 24.04%、26.06%、31.86%、32.24%。只比较一组超参数、一次训练和窄领域语料，不能据此推断容量上限或聊天效果。

| Tiny 导出 | 权重大小 | 字符错误率 | 整段全对 |
|---|---:|---:|---:|
| FP16 | 10.92 MB | 18.01% | 607 |
| [Q8](results/tiny-8.json) | 6.01 MB | 18.03% | 606 |
| [Q4](results/tiny-4.json) | 3.39 MB | 18.02% | 599 |

量化为 MLX affine 分组权重量化，组长 64，动作头、位置和相邻按键表等保留 FP16。量化 Safetensors 需结合本项目的配置与加载代码使用。目录 checkpoints/ 下每个模型都有 tokenizer.json、config.json、training.json 和 model.safetensors。没有保存优化器状态，也没有安排自动训练。

## 单键性能

[原始推理](results/paced.json) 和 [固定长度预热版本](results/stream-tiny-8.json) 均用同一批 160 个渐长前缀、两个字前文、每键间隔 75 ms。统计包括 Python 构造输入、MLX 计算、同步取回和解码，不含 IMK、绘制或屏幕显示。各组合一次回放，非稳定保证。

| Tiny | P50 | P95 | P99 |
|---|---:|---:|---:|
| 动态长度 GPU FP16 | 1.79 ms | 5.20 ms | 5.97 ms |
| 动态长度 CPU FP16 | 3.75 ms | 6.94 ms | 8.36 ms |
| [预热 GPU FP16](results/stream-tiny-16.json) | 2.97 ms | 6.33 ms | 7.36 ms |
| 预热 GPU Q8 | 1.51 ms | 4.59 ms | 5.09 ms |

动态长度 GPU 首轮最大 110 ms，CPU 首轮最大约 7.3 秒。stream.py 提前运行 16、32、64、128 四个输入形状，合并成一次回读。预热费用另记。FP16、Q8 各自与同精度动态推理逐条比较，均为 160/160 一致。FP16 的 P95 反而升高。普通评测文件的 ms 数组是连续输入的 P50、P95、P99，不可与间隔测试混用。

## 复现

```sh
.venv/bin/python prepare.py
.venv/bin/python train.py --size tiny --epochs 8 --name experiment
.venv/bin/python evaluate.py experiment --noise
.venv/bin/python evaluate.py experiment --bits 8 4
.venv/bin/python stream.py --model experiment --bits 8 --bench
```

完整执行 ./reproduce.sh 会重新生成同名权重和结果，单次实验建议用独立的 --name。data/corpus、data/examples.jsonl、checkpoints 和虚拟环境保留在本机，未纳入 Git。移动时复制整个目录并重建虚拟环境。后续应先加入来源明确的对话、通用中文和独立英文样本，保留新的盲测集，再决定是否扩大模型。
