# W2 在 M1 Pro 上的三项实验

2027-01-01 · [W2 CUDA 基线](w2-cuda.md) · [换一台 Mac](../../README.md#在另一台-mac-复用当前模型) · [接手顺序](../W2-NEXT.md#接手顺序)

本轮开始时安装的输入法使用 `0679076` 对应的 `transduce-phrases-w2-cuda-qat`，INT4。新代码见 `a06bb67`。以下工作都在 M1 Pro 上完成，保留原安装。

| 方向 | 观察 | 去向 |
|---|---|---|
| 在相同双拼、不同前文下学习不同答案 | 两种小规模微调均未提高 6,000 条通用开发输入的首选率 | 保留 W2 权重 |
| 保留两次解码的文字前缀 | 逐键回放的候选行保持一致，部分文字计算可以跳过 | 已合入原生引擎，重新构建后生效 |
| 识别没收录的两段英文组合词 | 纯英文多对 7 条，混打多对 2 条，仍会漏判 | 仅 `--w2-trial` 使用 |

## 另一台 Mac 的最短路径

从 `mini.nvim` 拉代码并准备 [Python 环境](../../README.md#准备环境)。以下命令在 `flytype/` 执行。把单独传输的 `w2-mac.tar.gz` 放在下载目录，按 [文件清单](../../README.md#在另一台-mac-复用当前模型) 解压并核对六个基础文件和一个可选词频文件。

```sh
bash scripts/build.sh --w2-trial
open "build/小鹤 W2 试打.app"
```

窗口里切到 ABC 后输入。试打只用临时个人词表，不写反馈日志。需要系统版时使用 `bash scripts/build.sh --w2` 构建并自检，再运行 `bash build/安装小鹤.command`。新代码的系统版只启用缓存改动。直接执行默认构建会选旧的 MLX 联合版。

在只放入仓库文件、七个资源文件和已有 Python 环境的干净目录中，已分别构建并验签系统版、试打版。系统版的 `joint.bin`、`joint.json`、`phrases.bin`、`readings.json`、`public.tsv` 与已安装版逐字节一致，试打版的五份资源与本机试打包一致。资源包不含训练语料、输入记录和个人词库，复训和数据集回放还需[准备对应数据](../RETRAIN.md)。

在新 Mac 上检查时，先运行 `build/Register --diagnose` 查看哪一个输入源被选中。再用下方命令核对安装包内的权重。两项检查都不会切换输入源。

```sh
"$HOME/Library/Input Methods/Xiaohe.app/Contents/MacOS/FlyCursor" --check
```

## 同样的键换个前文，能否两次都选对

从日常、领域两套训练材料找回 69,454 处真实用法。只取两个汉字的目标词，每次取前面至多 8 个字。按前三个键把全码和末字半码放在同一组，用种子 206 留出八分之一的组，并从微调训练中排除留出组的原句。相同前文对应多个互相冲突的答案时不配对。最终 9,198 对训练，619 对留出，其中全码 483 对、半码 136 对。

对每一对前文，分别计算两种正确答案在这两个前文下的四条合法路径。每条路径单独给出已输出的字和词表信息。比较两个前文下 A 相对 B 的对数概率差，让只靠词频就领先的答案少占便宜。保留原动作交叉熵，防止所有候选一起变差。

- **融合层**只更新两塔相遇的部分。144 步训练循环用时 20.4 秒，峰值 1.03 GB。
- **文字塔**更新最后两层，同时拿两个词在空前文下的输出与原 W2 对齐。144 步用时 29.5 秒，峰值 1.38 GB。

两版都以 MLX 做 INT4 量化感知微调，再经相同的原生引擎回放，关闭个人词。固定同码对来自 `joint-dev`，每个键串预先选一对。通用开发输入按长句、技术、词组各取 1,000 条全码及对应半码。

| 评价 | 原 W2 | 融合层 | 文字塔 |
|---|---:|---:|---:|
| 微调留出，两边首选都对 / 619 | 69 | 71 | 71 |
| 微调留出，逐条首选 / 1,238 | 461 | 471 | 470 |
| 微调留出，逐条前三 / 1,238 | 781 | 800 | 790 |
| 固定全码，两边首选都对 / 88 | 39 | 39 | 39 |
| 固定半码，两边首选都对 / 482 | 151 | 153 | 147 |
| 固定同码，逐条首选 / 1,140 | 689 | 687 | 682 |
| 通用开发首选 / 6,000 | 4,002 | 3,980 | 3,998 |
| 通用开发前三 | 80.32% | 80.35% | 80.12% |

619 对只相对本轮微调留出，基础 W2 接触过相同来源的文字。融合层在固定半码上多答对两对，逐条却少对两条。两次实验都没有理由替换当前权重。结合 [W5 成语用法](round-0.5.md)，更值得尝试在联合训练时用真实前文替代随机前文，同时保留普通句子，避免最后只对少量同码对集中训练。

### 重跑语境实验

需要 [W2 数据](../RETRAIN.md) 中的 `word-train.tsv`、两套文字 mix、分词词典、模拟个人词留出名单和本地开发集。两个试验用不同输出目录，底座固定为 `runs/w2`。复用原生自检程序前先执行一次 `bash scripts/build.sh --w2`。

```sh
source .venv/bin/activate
FLYTYPE_RUN=w2 python -m training.corpus.word_data --context-pool
base=build/FlyCursor.app/Contents/Resources
for mode in fuse history; do
  (
    export FLYTYPE_RUN="w2-context-$mode"
    run="private/key-actions/runs/$FLYTYPE_RUN"
    python -m training.model.context_mlx --mode "$mode"
    python -m training.model.export_transducer "$run/Resources" --model transduce-phrases-context-qat --bits 4
    cp ime/assets/readings.json "$run/Resources/"
    python debug/context_pairs.py --rows "$run/context-dev.jsonl" "$base" "$run/Resources"
    python debug/context_pairs.py "$base" "$run/Resources"
    python -m debug.bench --dev "$base" "$run/Resources"
  )
done
```

## 再保留一次解码的文字前缀

用户补全一个双拼音节后，上一键掉出束搜索的文字前缀可能回来。只要前文和已生成文字完全相同，因果文字塔就能复用先前的 K、V 和末层表示。双向按键塔、词表证据和候选分数仍按新输入计算。前文改变或组合结束时清空映射。

使用三个轮转区，分别保存本次和前两次解码的状态。前文最多 32 字加起点。一个窗口最多 48 键，只有偏移 1～47 的路径需要存储，每个偏移最多四条。C 层节点数由 545 增到 597。W2 有六层、宽 384，额外预留约 0.99 MiB，另有 Swift 字典开销。没有把用户内容写到磁盘。

用同一份不含英文组合词的 W2 资源，分别编译 `0679076` 和新引擎。用相同的计时代码，按旧、新、新、旧顺序回放，逐事件核对按键长度和候选行全部文字及顺序。计时范围为引擎处理单键，排除等待、JSON 编码、宿主通信、取光标和绘制。时间单位为毫秒。

| 连续回放 | 每版事件数，含两轮 | 旧 P50 / P95 | 新 P50 / P95 |
|---|---:|---:|---:|
| 1～14 键 | 5,062 | 3.858 / 7.753 | 3.617 / 6.650 |
| 15 键起 | 3,008 | 5.573 / 14.079 | 5.070 / 12.545 |

192 串输入包括中文 144 串、混打 32 串、英文 16 串。隔一串对长度足够的输入插入退格、重打和多打一键再删除。每轮共 4,035 次按键，没有一行候选变化。另测 48 键边界、长输入分段、零声母、切换语境与退格，共 353 次操作，候选也一致。

从这批输入中每四对取一对，得到中文 36 串、混打 8 串、纯英文 4 串。每键前等待 50 ms，按系统输入法处理按键的顺序调用 `TypingPace`。每轮 1,121 次操作，四轮候选行一致。

| 带间隔回放 | 每版事件数，含两轮 | 旧 P50 / P95 | 新 P50 / P95 | P95 降幅 |
|---|---:|---:|---:|---:|
| 1～14 键 | 1,310 | 3.985 / 8.250 | 3.770 / 7.256 | 12.0% |
| 15 键起 | 932 | 5.650 / 14.344 | 5.191 / 13.322 | 7.1% |

原有四串分项回放中，长段 1,815 次文字路径请求的命中数从 1,545 增至 1,565，实际需要计算的文字批次由 135 降至 120。在每键前等待 50 ms 时，这四串的短段 P95 从 4.592 到 4.479，长段从 10.321 到 10.145。长段只有 90 个事件，主要来自同一句。不能用连续回放的降幅预测用户看到候选的时间。

### 重跑缓存对照

需有 `private/benchmark-v1/joint-dev.jsonl` 和 `private/mixed-v1/dev.jsonl`。从仓库的 `flytype/` 运行，先用 `bash scripts/build.sh --w2` 准备资源。对照引擎放在本地构建目录。两份二进制都使用当前计时工具，`--trace` 编译时关闭分项计数。计时期间避免同时训练或编译。

```sh
d="$PWD/build/FlyCursor.app/Contents/Resources"
old=$(mktemp -d "$PWD/build/old-engine.XXXXXX")
(cd .. && git archive 0679076:flytype ime/engine) | tar -xf - -C "$old"
mkdir -p "$old/debug" "$old/scripts"
cp debug/Profile.swift "$old/debug/"
cp scripts/profile.sh "$old/scripts/"
bash "$old/scripts/profile.sh" "$d" --trace </dev/null
bash scripts/profile.sh "$d" --trace </dev/null
a="$old/build/profile-joint/Profile"
b=build/profile-joint/Profile
.venv/bin/python -m debug.bench --trace "$a" "$b" "$d"
.venv/bin/python -m debug.bench --trace "$a" "$b" --paced "$d"
```

## 未收录的英文组合词

先前直接扩入系统英文词典时，纯中文净少对 9 条。这次保留 W2 原有的 3,106 个完整词，只用 [MDN 中文 Web 文档快照](https://github.com/mdn/translated-content/tree/65a7a74d9af4fd389a600f729de576ee5e5edd34/files/zh-cn/web) 的训练文章统计两段式标识符中的组成部分。来源和归属见 [NOTICE](../../ime/app/NOTICE.txt)，压缩包校验值见 [tech.py](../../training/corpus/tech.py)。

按原文档划分，训练侧 4,289 篇文章中找到匹配项，共 3,679 种完整拼写、1,846 个部件。只统计形如 `appendChild` 的两段字母，每段长 3～12。去掉原词表已经识别的部件，额外导出 1,275 项。开发侧有 224 篇含匹配项。排除训练侧已提取的完整拼写和原词表中的词，得到 85 种待测拼写。这个条件只保证本次提取没有直接收录整个词，无法排除模型在其他语料见过它。

试打时先检查整串是否可以按中文解读。仍有歧义时保留已知英文词后接合法中文的切法，包括末字只打一键。其余情况只尝试从开头或完整中文音节之后，把末尾最多 24 键解释成两个已知部件。优先更长的后缀，同一跨度取两段中较弱的频率作为证据，再选证据最强的切分。借用原模型已有的位置、长度、频率、起点、终点五个输入特征，由原模型决定是否复制。没有指定某个单词一定排第一。

| 集合 | 输入数 | 触发 | 实际解码数 | 首选命中前 → 后 | 救回 / 改错 |
|---|---:|---:|---:|---:|---:|
| 纯英文 | 538 | 38 | 538 | 396 → 403 | 7 / 0 |
| 混打 | 11,325 | 27 | 27 | 14 → 16 | 2 / 0 |
| 同源新拼写 | 85 | 41 | 85 | 74 → 77 | 3 / 0 |
| 纯中文 | 47,360 | 0 | 0 | 未改变输入特征 | — |
| 术语 | 40 | 0 | 0 | 未改变输入特征 | — |

原模型与试打模型除可选的 `englishParts` 字段外使用相同的模型资源。回放范围限定为小写字母输入、最多 48 键。混打只对触发的 27 条做完整回放。纯中文与术语这两组做了特征检查。上表只能说明现有样本内的变化。

在关闭个人词的试打引擎中，`badcase` 和 `woysbadcase` 首选为原文和「我用badcase」。「JavaScript教程」和「分别放在不同的fieldset里」仍可首选。空前文 `cuda` 为「粗大、cuda」，前文「显卡驱动支持」为「CUDA、粗大」。`debugmode` 仍被拆开，句子中间的新组合词也没有专门建模。下一步先换项目看误判，再决定是否把部件信号加入联合训练。

### 重建部件表和复测

已有七文件跨机包就能试打。复做实验还需要 `data/corpus/tech/{mdn.tar.gz,train.jsonl,dev.jsonl}` 和 `private/mixed-v1/dev.jsonl`。原始 MDN 下载与分篇见 [corpus.py](../../training/corpus/corpus.py)。`identifiers` 在 `private/identifier-parts/` 分别生成训练词频、含来源和文体的文档清单、开发输入。只有训练词频进入试打资源。

```sh
.venv/bin/python -m training.corpus.tech identifiers
shasum -a 256 -c data/w2-trial.sha256
bash scripts/build.sh --w2
bash scripts/build.sh --w2-trial
.venv/bin/python -m debug.bench --identifiers build/FlyCursor.app/Contents/Resources \
  "build/小鹤 W2 试打.app/Contents/Resources"
```
