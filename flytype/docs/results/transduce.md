# 乙 · 按键与文字历史联合生成

[后续实验与原生计时](lccc-joint.md)涵盖两份 LCCC 扩展分片、局部交叉注意力、束宽和词表方案。

0.3.0 系统输入法和前文试打均使用 `transduce-adapt`。Swift 负责搜索、词库和首行，C 与 Accelerate 负责按键编码、因果文字历史和联合打分。权重从 safetensors 导出到本地应用资源，不依赖 Python 服务。命令行对照用 `python -m training.eval.check_transduce transduce-adapt --split trial`。

## 查重后的 v1 测试

按原规则将可见前文和目标拼接，在旧训练来源、训练划分的 script-labels 及 extra-sources 中逐条查连续子串。任一目标命中就排除整个查询。开发集剔除 8 条，测试集剔除 14 条，冻结原文件和校验值未变。甲取安装前 CursorCheck 的完整候选，乙取同一模型的 CUDA 束搜索完整候选。以下不含个人词、符号、前缀或英文补位。早先抽测的 fresh 等批次来自同一测试文件，不能视为从未观察过的独立人群。

| 测试组 | 条数 | 甲首选 / 前三 | 新乙首选 / 前三 |
|---|---:|---:|---:|
| 词段全码 | 13,663 | 11,525 / 12,848 | 12,043 / 13,077 |
| 词段半码 | 13,661 | 8,248 / 10,398 | 9,864 / 11,805 |
| 长句全码 | 3,873 | 1,383 / 1,933 | 1,705 / 2,325 |
| 长句半码 | 3,873 | 997 / 1,491 | 1,378 / 1,979 |
| 技术全码 | 6,362 | 4,071 / 5,082 | 4,443 / 5,385 |
| 技术半码 | 6,362 | 3,156 / 4,245 | 3,904 / 4,896 |
| 合计 | 47,794 | 29,380 / 35,997 | 33,337 / 39,467 |

测试集首选 61.47% → 69.75%，增加 3,957 次。开发集清理后新乙首选 35,842 / 55,346。下文保留本轮早期未补充查重的开发记录。历史模型的构建和结果须使用当时的代码与权重。

```sh
shasum -a 256 -c data/benchmark-v1.sha256
.venv/bin/python -m training.eval.audit_transducer
# 将 private/benchmark-v1/joint-{dev,test}.jsonl 放到训练机相对路径后运行
python -m training.eval.check_transduce transduce-adapt --device cuda --split joint-test
python -m training.eval.check_transduce transduce-adapt --device cuda --split joint-dev
```

## macOS 原生版

按键状态每次重算。已上屏前文和各条路径的因果注意力键值按前缀复用，候选变化时重新打分。按 4 条路径的相对概率估计前缀支持度，供分段选择。窗口内的英文第二位、个人词、符号和单字展开属于展示行为。推理最多取 32 个前文字符，反馈记录单独限制为最多 8 个末尾连续汉字。超过 48 键时按模型的实际输出边界分段衔接，保留约 8 键重叠。仅英文词表作为网络输入，中文公共双字词动作仍留作实验。

从小开发回放每隔 12 条取一条，共 160 条，使用安装后的正式资源。原生输出的完整候选前三与 PyTorch 逐条一致。逐键输入后窗口首选 160 条一致。前缀和英文补位会改变显示的第二、第三项。

## 同输入结果

[固定 v1 中文开发集](benchmark-v1.md) 共 55,354 条。甲在 Mac 用已安装资源和 CursorCheck 的 `--decode` 取完整候选。乙在 RTX 5070 上按消耗的键数分组，每组保留四条路径。每个单元格为整段首选 / 前三命中数。没有调入个人词或界面补选。

| 组别 | 输入 | 甲 | 乙续训 more | 乙加英文提示 adapt |
|---|---:|---:|---:|---:|
| 词段全码 | 12,568 | 10,624 / 11,834 | 11,143 / 12,062 | 11,153 / 12,067 |
| 词段半码 | 12,568 | 7,611 / 9,709 | 9,271 / 11,050 | 9,293 / 11,036 |
| 长句全码 | 8,144 | 2,846 / 4,057 | 3,484 / 4,794 | 3,468 / 4,763 |
| 长句半码 | 8,144 | 2,114 / 3,131 | 2,876 / 4,146 | 2,832 / 4,083 |
| 技术全码 | 6,965 | 4,382 / 5,480 | 4,745 / 5,822 | 4,868 / 5,895 |
| 技术半码 | 6,965 | 3,331 / 4,599 | 4,106 / 5,258 | 4,235 / 5,389 |
| 合计 | 55,354 | 30,908 / 38,810 | 35,625 / 43,132 | 35,849 / 43,233 |

首选从 55.84% 到 64.76%，多 4,941 次。按码长回放的同源句有相关性。这里用开发集做方案选择，不能推算个人日常上屏率。

另回放 [rank 报告](switch.md) 已用过的 fresh 批次。甲和 rank 沿用原记录，甲取可见首行。乙取完整候选。纯英文和中英相邻只保留字母按键，忽略大小写。此批已反复比较，后续定版需另留独立样本。

| 首选 | 中文 1,200 | 词段 400 | 长句 400 | 技术 400 | 英文 200 | 中英相邻 200 |
|---|---:|---:|---:|---:|---:|---:|
| 甲 | 645 | 310 | 115 | 220 | 131 | 0 |
| 原试打乙 rank | 671 | 302 | 146 | 223 | 171 | 143 |
| 联合模型 | 717 | 317 | 144 | 256 | 147 | 144 |
| more | 751 | 323 | 175 | 253 | 155 | 149 |
| adapt | 746 | 322 | 165 | 259 | 162 | 157 |

## 做了哪些尝试

[文字模型](../../training/model/causal.py)使用四层宽 256 的因果 Transformer。纯文字基线对完整字表归一化后过滤非法输出。[联合模型](../../training/model/transduce.py)复用 switch 的八层宽 384 双向按键编码器。每次根据已消耗的键找到当前编码，结合已上屏前文和当前候选的文字历史，预测复制及合法汉字的条件概率。融合层同时预测按键表示的残差和文字分数权重。没有使用 GRU、外部纠错或单独重排。

| 版本 | 中文开发 880 首选 / 前三 | 综合开发 1,040 首选 / 前三 | 本步训练秒数 |
|---|---:|---:|---:|
| 原试打乙 rank | 550 / 671 | 651 / 771 | — |
| causal 纯文字 | 510 / 622 | 500 / 574 | 82.5 |
| transduce 联合 | 572 / 706 | 632 / 775 | 46.8 |
| words 中文整词动作 | 557 / 695 | 634 / 783 | 112.2 |
| limited 限制前瞻 | 398 / 562 | 354 / 475 | 46.0 |
| english 加英文输入特征 | 566 / 710 | 644 / 784 | 44.1 |
| more 联合版扩大训练 | 593 / 721 | 668 / 809 | 258.7 |
| adapt 从 more 训练英文提示 | 587 / 723 | 666 / 813 | 44.0 |

各版本用同一批公开开发查询。综合开发含中文、纯英文、中英相邻和词内夹英文。时间仅计各自训练循环，单个模型种子 206。语料、样本顺序和训练量有差别，不能把差值全部归因于某一层。

- 文字预训练读 modern.tsv 和 script-labels.jsonl 训练划分中含英文的文本。按长度过滤后共 1,200,666 行，每轮 10,898,639 个目标字符，共三轮。没有使用缺失的两份 LCCC 扩展分片。
- 联合版、words 和 limited 用 direct-data 和 switch-data 的 393,503 个训练窗口，共 893 步。limited 前五层各多看一个键，后三层仅看当前位置和过去，合计最多右看五键。短训后损失明显。这个实验直接改了预训练主干的掩码，尚不能据此判断从头训练的交错式 wait-k。
- more 复用联合模型，再混入 train 和 extra 的 611,986 和 1,112,017 个窗口，含原有的 393,503 个窗口总计 2,117,506 个，训练 4,534 步。窗口可来自同一句文本。
- english 和 adapt 沿用 matched-data 对应的种子 147 抽样，393,503 个窗口分 699 步。按每键覆盖的最长英文词加入相对位置、长度、对数词频和首尾标记。训练随机丢弃整行提示，英文仍按键逐字复制。adapt 在 more 上加入零初始化投影，主干用较低学习率。最终 25,045,751 个参数。

## 动态词表与同码

沿用[公开新词探针](lexicon.md)。固定各自权重，临时把同一批未见词按词频中位数加给所有查询，不提供答案位置。目标词命中要求出现在指定键位。

| 版本 | 检索到目标 | 首选中的目标词 | 整段首选 | 已正确整段被改错 |
|---|---:|---:|---:|---:|
| words 中文 62 | 62 | 15 → 18 | 7 → 8 | 0 |
| english 英文 100 | 99 | 77 → 89 | 57 → 67 | 0 |
| adapt 英文 100 | 99 | 76 → 90 | 58 → 69 | 0 |

中文整词动作与单字一起归一化。训练对逐字和双字的合法切分求和，搜索合并同一键位的相同文字。每个码对最多取 12 个词，支持末字半码。100 条同码中文干扰中首选均未改变。优先保留英文提示，中文整词仍需提升命中后被采用的比例。

对 137 个也能解成中文的英文拼写，adapt 空前文首选英文 62 次，附真实前文 101 次。反向 123 条有前文且命中英文词表的中文，答对 82 条，误选全英文 7 条。空前文 `cuda` 是「粗大、促打、cuda」，前文「PyTorch启用」时是「cuda、粗大」，「这根管子很」时首选「粗大」。英文在无前文时仍未紧跟中文。“但凡涉及到了”仍未进前四。

## 逐键速度

[回放器](../../training/eval/check_transduce.py)仅保留上一帧实际到达的文字历史状态。前文改变时清空。每次都重算按键表示，把旧文字前缀在新键串上一次并行打分，按新分数展开束搜索，缺失的历史即时补算。单个键位的多个假设共享可输出字表，CPU 只读取对应投影行。没有沿用旧的路径概率。

Mac PyTorch 单线程，按综合开发组逐键重放，601 次推断，前 10 次不计时。adapt 全重算 P50 / P95 为 12.37 / 35.07 ms，批量复用为 8.16 / 16.29 ms，所测各帧完整前四的内容和顺序均一致。计时不含窗口通信和绘制。还需测原生集成、长尾输入和选词后续打。

## 复现

沿用 [switch](switch.md) 的权重、训练窗口、词表和两个公开开发集。在已有 Linux PyTorch CUDA 环境运行，文件按原相对路径放置。训练目录、权重、原始回放和日志均留在本地。

```sh
python -m training.model.causal
python -m training.model.transduce
python -m training.model.transduce --words
python -m training.model.transduce --limited
python -m training.model.transduce --extend
python -m training.model.key_matches
python -m training.model.transduce --english
python -m training.model.transduce --adapt
for model in causal transduce transduce-words transduce-limited transduce-more transduce-english transduce-adapt; do
    python -m training.eval.check_transduce "$model" --device cuda
done
for model in transduce-more transduce-adapt; do
    python -m training.eval.check_transduce "$model" --device cuda --split v1
done
```

取回各自 safetensors，在 Mac 使用已有 PyTorch 环境。new 需要已有 lex-probe.jsonl，生成方式见[新词探针](lexicon.md)。fresh 只用于固定版本复核。个人回放单独用 `--split local`，默认空格未当成正确标签。

```sh
# 当前安装版的原生完整候选
printf 'PyTorch启用\tcuda\n' | build/CursorCheck "$HOME/Library/Input Methods/Xiaohe.app/Contents/Resources" --decode
for split in new collision bench fresh; do
    python -m training.eval.check_transduce transduce-adapt --split "$split"
done
python -m training.eval.check_transduce transduce-adapt --keys woysgithubkdfa cuda
```
