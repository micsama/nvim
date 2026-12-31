# 小鹤前文 · 训练与评测

> 存档文档。文中的代码路径和命令对应 Git 标签 `flytype/pre-restructure`，相关代码已从主线删除。

[INT4 训练、跨机同步和 macOS 试打](RETRAIN.md) · [量化实测](results/int4.md)

[端到端模型蓝图](END_TO_END.md) · [复用现有模型](../README.md#在另一台-mac-复用当前模型) · [复训](#教材版与半码增强) · [公开回放](#公开回放) · [本机输入回放](#本机输入回放) · [实验结果](results/scale.md) · [4 位量化对照](results/quantization.md)

以下命令在 `flytype/` 目录运行。Linux 训练见 [PyTorch CUDA 续训](#linux-或-wsl-续训)。Mac 上先[准备环境](../README.md#准备环境)并激活 `.venv`。构建只生成应用，安装见[小鹤前文](../README.md#安装与更新)。

## 训练与解码

0.3.0 使用[联合模型](results/transduce.md)。Mac 构建入口为 `bash scripts/build.sh --check`，会自动运行 `training.model.export_transducer`，权重和词表见[复用说明](../README.md#在另一台-mac-复用当前模型)。以下旧版编码器、CRF 与独立实验命令用于说明历史结果，不能用旧版模型资源替换当前应用的 joint.bin 和 joint.json。

### 前文与待转换按键

光标左边的「今天」和在 `jbtmwom` 中已经选好的「今天」用同样的方式输入模型。前者直接读光标前的字，后者来自本次组字。两者可以拼接，推理时保留末尾最多八个连续的已知汉字。余下的 `wom` 才需要转换。尚未选定任何字时，`jbtmwom` 整串都要解码。

1. **现代中文基线 `cursor-modern`** 使用宽度 256 的卷积网络和四层双向 Transformer，共 7,781,090 个参数。输入是固定汉字和待转换音节，输出是每个待选位置上各个字的分数。教材版训练先划分原句，再在每轮随机选择左右边界。20% 保留整句，其余窗口一半去掉末键。前文只参与编码，损失只计算待转换位置，右侧未输入的字不可见。现代中文版在此基础上[增加对话与技术文本续训一轮](#现代中文增量)。
2. **联合解码器 `lattice-half`** 冻结主模型，用一阶 CRF 学习相邻字的搭配。每个音节最多保留 8 个候选读音，相邻位置的隐藏状态控制 32 维转移分数。逐字分与转移分相加，用 Viterbi 搜索整句。每个末读音保留三条路径，最后按文字去重。单字直接使用逐字分。
3. **有前文时** 分别用带前文和空前文的输入计算逐字分与门控所需的隐藏状态，再按 75% 和 25% 混合。无前文时只算一次。前文相同、剩余按键相同时，光标前文与分段选字的结果应相同。

### 同码多解

半码增强从训练集抽取 10 万个至少两个音节的片段，每个生成全码和末字只保留首键的半码，共 20 万条。**全码和半码分别汇总答案**。例如 `wom` 可以对应多个完整写法，两种输入的首选可以不同。

每条训练输入保留原始答案和同码的常见写法，合计最多八条。只计入候选图中能完整走通的答案，避免把不同答案中的字任意拼接。损失中 75% 奖励这些答案的总概率，25% 按 `log(1 + 出现次数)` 归一化后的分布计算交叉熵。这组系数与推理时的前文混合互相独立。

当前主模型训练使用固定汉字前文，`lattice-half` 的多答案续训使用从句首开始的片段。让联合解码器也带固定汉字续训的是独立对照版 `lattice-prefix`，与候选窗提供的可选前缀是两件事。

### 整词和个人加分

对当前还没选定的按键，合并模型生成的候选、公开词句和个人词库。词库可以补进搜索漏掉的整词，引擎会用同一套逐字分和转移分补算原分。分数随候选传到选择和日志环节，见 Model.swift 和 [PersonalLexicon.swift](../ime/engine/PersonalLexicon.swift)。

| 字段 | 多字候选的计算方式 |
|---|---|
| `raw` | 模型对整条路径的原分，超出模型字表时缺省 |
| `base` | `d / sqrt(1 + (d/s)^2)`。`d` 是相对最高原分的差，参照项排除仅由个人词库补入的候选。空前文 `s=2.4`，有前文 `s=4.5`。原分缺省取 `-s` |
| `phrase` | 公开词表中的统计权重乘以全码 2.8 或半码 2.3 |
| `personal` | 每次上屏按主动选词次数增加 1–3 点强度，上限 12，每 45 天减半。加分为 `min(3.2, 1.05 × log2(1 + 强度))`。半码取同码加分的 75% 和匹配全码加分的 55% 中的最大值 |
| `final` | `base + phrase + personal`。同分时优先原分高的候选 |

以上分数用于排序，没有概率含义。原始字母和图标没有中文模型分。训练和离线回放均不加载用户的个人词库。

### 可选的常用词重排

Python 参考排序和导出均用 `--words` 开启。先运行 `python -m general.common_words`，生成 `private/scale-data/common-words.txt`。每行一个 2–6 字中文词，共 71,851 个。jieba 频次至少 20 才收录，导出不带词频。导出时一并复制 jieba 许可。

每条完整候选按不重叠的最优分词累计 `common = 0.6 × Σ(词长 − 1)`。未收录的字可以跳过。先保留每个末读音的三条路径，合并重复文字，补齐公开词句，再按 `base + phrase + common` 排序，同分看 `raw`。常用词自身不补候选。两种词表都开启时，模型名后缀为 `-common-phrases`。Swift 端接入后用同一份词表和参考结果检查首选。

```sh
python -m general.common_words
trial=$(mktemp -d build/common.XXXXXX)
python general/export.py --cursor --checkpoint private/cursor-modern --lattice private/lattice-half --phrases --words --out "$trial"
cp ime/assets/readings.json "$trial/"
python -m general.joint_eval phrases --encoder modern --words --replay > "$trial/reference.tsv"
```

换主模型时省略 `--words`。训练名中的 `modern-words` 指训练窗口按词边界切分，与运行时常用词加分相互独立。

### 置信度与部分解码

对整句首选的每个前缀，用后向动态规划累加候选图中所有共享这个开头的路径概率。末字半码时，同一汉字的多个读音合并计算。概率只在保留的候选图中归一化，尚未用真实输入校准。

自 `1f014ae` 起，首选整句固定，其余整句和前缀共用最多两个位置。先扣除已展示的更长候选覆盖的概率，再考虑这次选择能省下的字数。温度为 1.5，门槛随句长变化，详见[候选展示方案](PLAN.md#1-候选展示不臃肿)。展示策略与本轮的主模型对照分开验收。

前缀的 `raw` 只覆盖已消费部分，展示分为整句首选的 `final + ln(mass)`，不会超过整句首选。`score.boundary.mass` 和 `next` 记录这个前缀和再多一个字的累计概率。选定后只消耗对应按键，剩下的部分用新的前文重新解码。

## 教材版与半码增强

同名训练目录会被重新写入。复现旧实验时另用工作目录，避免混用两版 `more.tsv`、`balanced.tsv` 和同名权重。

### 迁移与训练

有教材版快照时，在旧机打包，单独传到新机，再在新机恢复。两端用相同的 [training-books.sha256](../data/training-books.sha256)。恢复前会检查摘要，遇到已有文件且内容不同会停止。

```sh
# 旧机
python -m general.transfer_data pack private/books.zip --books
# 新机
python -m general.transfer_data restore private/books.zip --books
```

这份包只含 8 个已处理的训练和评测文件。可跳过下面的原始语料准备以及 `training.corpus.balanced`，直接训练。要构建当前版还需[准备词表和许可](#整词统计对照)。包不含权重、词表或个人词库。只有显式加 `--feedback` 才会处理选词和混输日志，压缩包未加密，恢复的日志在 `private/feedback/`。

### 从原始语料准备

没有快照时使用下面的流程。下载来源见[清单](../data/downloads.tsv)。文件摘要不匹配时先核对来源版本。自动注音仍可能错读多音字。

```sh
python -m training.corpus.corpus
python -m training.corpus.corpus THUOCL jieba crosswoz v2ex wiki dulemon xhs-comments xhs-notes poetry tieba idiom
python -m training.corpus.books
python -m general.rednote
python -m training.corpus.expand
python -m training.corpus.expand --books
python -m training.corpus.poetry
```

`training.corpus.expand --books` 在 `more.tsv` 中用[四本教材](../data/books.tsv)替代旧版 GitHub 标题。去掉代码、重复文本与预留键串，保留 2–24 字片段，每本最多 2 万条。当前训练集收录《Hello 算法》9,957 条、《rCore 操作系统教程》20,000 条、《Go Web 编程》8,456 条、《动手学深度学习》20,000 条，共 58,413 条。后文的扩容实验另行处理长段落和条数上限。

### 训练主模型和联合解码器

```sh
python -m general.check_windows
python -m general.train --experiment wide
python -m general.train --experiment global-small
# 恢复教材版快照后已有 balanced.tsv，跳过下一条
python -m training.corpus.balanced
(cd data/corpus && shasum -a 256 -c ../training-books.sha256)
python -m general.train --experiment balanced
python -m general.lattice
python -m general.lattice --gated
python -m general.lattice --adapt half
```

`wide` 从本地的 `cursor-v2` 按字码映射迁移。`global-small` 增加全局上下文，`balanced` 混入 V2EX、MDN 和诗文后续训三轮，每轮 1,003,662 条，按开发集损失选权重。解码器依次训练静态转移、动态门控和半码增强，最后一步续训两轮。

### 整词统计对照

教材版应用只需 `cursor-balanced`、`lattice-half`、`phrase-prior.tsv` 和许可文件。已有[最小文件集](../README.md#在另一台-mac-复用当前模型)时直接构建，无需重新训练扩容模型。

- **从原始语料开始**，完成上面的主模型训练后运行 `python -m training.corpus.scale`，生成 `private/scale-data/phrases.tsv` 等分块。此步骤依赖 `poetry.tsv`、诗文压缩包、词典、`rednote-sample.jsonl` 和 `tech/` 留出集。
- **从教材快照恢复**，可以另外复制对应的 `private/scale-data/phrases.tsv` 和三份许可文件。用 `python -m general.phrase_counts` 生成词表。若直接复用已生成的 `phrase-prior.tsv`，构建时可跳过提取和计数。

```sh
# 已有 phrases.tsv 时生成统计表
python -m general.phrase_counts
bash scripts/build.sh --phrases --check
```

54,026 条精选记录中，三字及以上的成语、题名、名句和诗文按全码和末字半码分别统计，导出 104,304 个键串。每个收录答案有一次初始计数，再计入日常语料中的出现次数。其他同码写法合并计数，只影响权重。按 `log(1 + 次数)` 归一化，仅导出收录的词句和分值。个人反馈不进入统计表。

## 固定评测集 v1

[200 条公开对话和技术片段的小样本回放](results/dialogue.md)按输入长度比较正式版首行和乙方案原始候选。它只用开发集，可在更新模型后快速复测。

[分组、查重和 0.2.12 基线](results/benchmark-v1.md)。平时用开发集选参数，定版时才跑测试集，本机主动改选另算。公开样本和本机快照都在 `private/benchmark-v1/`。回放直接读整串候选，展示调整另外用 `--predict` 检查。

已经生成过样本时直接运行以下命令。假定 `build/CursorCheck` 已编译，下面导出同一主模型和解码器，不加载个人词和公开词表。

```sh
shasum -a 256 -c data/benchmark-v1.sha256
python -m general.check_benchmark
base=$(mktemp -d build/benchmark.XXXXXX)
python general/export.py --cursor --checkpoint private/cursor-modern --lattice private/lattice-half --out "$base"
cp ime/assets/readings.json "$base/"
python -m general.benchmark_eval "$base"
python -m general.benchmark_eval "$base" --split local
```

验收用 `--split test`。对照词表时给导出命令加 `--phrases`，用独立目录。用 `--baseline "$base"` 同时统计救回和改错的首选。两次回放用同一份原生程序，可用 `--checker 路径` 指定。每条样本含 `group`、`left`、`keys` 和可接受的 `targets`。前三与首选均以整段匹配为准。

新机器首次生成公开快照时，准备[教材版](#从原始语料准备)、[现代中文增量](#现代中文增量)和 `private/cursor-modern/config.json`，保留 LCCC 的验证与测试分片、DuLeMon 原包和 MDN 压缩包。运行 `python -m training.corpus.benchmark` 后按上面校验。只在本机从[已复核快照](#固定日常输入与主动选词)提取第四组，用 `python -m training.corpus.benchmark --local benchmark-v1`。两条生成命令都保留已存在的文件。新训练数据也要按可见前文和答案查重，`training.corpus.benchmark.matches` 可直接传入新增的文本迭代器。

## 公开回放

先用 `--modern --check`（现代中文）或 `--phrases --check`（教材版）构建，再按需运行。下列对照依赖公开测试输入，`scale_eval` 还需要 `private/scale-data/phrases.tsv`。公开测试从 3,128 条原句各取一段带前文的片段，种子为 72，同时测试该片段去掉末键的情况。

```sh
resources=build/FlyCursor.app/Contents/Resources
python -m general.check_lattice
python -m general.check_prefix "$resources"
python -m general.scale_eval "$resources"
```

`check_lattice` 用穷举核对小规模路径搜索。`check_prefix` 独立计算前缀概率，并在去掉词库影响后比较有无联合转移的得失。`scale_eval` 按同组、同前文、同键串合并可接受答案，分别报告日常留出集和已收录词句的首选、前三命中。切勿把收录词句的记忆率当作日常输入准确率。

### 检查分数和展示顺序

每行输入前文、制表符和按键。空前文也要保留制表符。`--scores` 返回带分数的候选和可选前缀，`--decode` 看完整答案的前三项，`--predict` 模拟逐键输入看首行实际可见的前三项。

```sh
resources=build/FlyCursor.app/Contents/Resources
printf '这些\tdsxihcwuhjyi\n' | build/CursorCheck "$resources" --scores
printf '\tyiuiernn\n' | build/CursorCheck "$resources" --decode
printf '今天\twom\n' | build/CursorCheck "$resources" --predict
```

以下命令单独导出无词表版，用来核对两版的权重、码表和加入词表后的 Swift / Python 排序。不会覆盖已构建的输入法。

```sh
resources=build/FlyCursor.app/Contents/Resources
half=$(mktemp -d build/half.XXXXXX)
encoder=$(python -c 'import json,sys; print(json.load(open(sys.argv[1])).get("encoder", "cursor-balanced"))' "$resources/syllables.json")
python general/export.py --cursor --checkpoint "private/$encoder" --lattice private/lattice-half --out "$half"
cp ime/assets/readings.json "$half/"
python -m general.check_phrases "$half" "$resources"
```

## 本机输入回放

单条复现、双拼转全拼、查看主动改选或留下待查笔记，用[错例排查工具](BADCASE.md)。以下命令用于批量比较。

```sh
python -m general.feedback
python -m training.corpus.typing_test --resources build/FlyCursor.app/Contents/Resources
```

第一条只读统计。第二条按事件 ID 整理本机 `ime.jsonl`，在 `private/typing-test/` 生成明文回放文件。省略 `--resources` 只整理记录。回放不写输入法日志。第二条可用 `FLY_FEEDBACK=private/feedback` 指向单独恢复的日志目录。

### 区分打字习惯的变化

当用户开始认真选词时，在本机 `private/typing-test/since.txt` 记录一次带时区的 ISO 8601 分界时间。回放按上屏时间、版本和模型分组，分界时刻起的主动选词另分全码和末字半码，统计最终选择有多少未进入原候选前三。这个分界只影响统计，保留全部历史记录和标注。

排除紧接退格的记录后，每次组字最多计一次前缀提供和一次前缀选取。即使后面又主动选了其他字，也能从各段分数识别前缀。日志只覆盖上屏时留下的选词步骤，无法据此还原每次翻页或中途取消的输入。

| 记录 | 怎么理解 |
|---|---|
| `observations.jsonl` | 每次中文上屏的观测。`default` 是默认接受，`prefix` 表示主动选择仅涉及前缀，紧接退格的事件归为 `deleted` |
| `active.jsonl` | 保留 2–12 字且字数与键串一致的主动整词选择 `explicit` 和主动分段选择 `segmented`。排除默认接受、仅选前缀、紧接退格和缺少选择信号的旧记录 |
| `annotations.jsonl` | 独立维护的人工标注，每行含 `id`、`target` 和 `status`。重复回放保留原标注 |
| `confirmed`、`reviewed`、`suggested`、`conflict` 各组 | 分别为用户明确纠正、按上下文复核、有歧义的建议和同一输入的冲突标注。只有前两组分别统计命中 |

`query` 为首段选择时的完整按键，`keys` 是各段最终消耗的按键拼接。两者相同时才适合比较原始展示与回放。`beforePersonal` 是去掉个人加分和个人独有词后的整词前三，`shown` 取日志中的前三个中文候选，可能含前缀或单字，也可能跨行。两者差异还会受到候选位置影响。

原日志的 `picks` 保留各段的前文、按键、选择方式、排名、前九个位置中有分数的中文候选和所选项分数。主动改选受候选展示影响，默认空格也可能只是一路上屏，两者都不会被自动标成正确答案。

### 在同一批输入上比较模型

将旧模型导出到独立目录，两个模型使用相同的前文、按键和当前候选窗布局，均关闭个人加分。`paired top1` 和 `paired top3` 分别统计首选与首行前三的原文命中，`gained` 和 `lost` 分开列出改善与退步。只对去重后的明确纠正和复核样本计分，分组输出。两批样本均经过筛选，不能推算日常准确率。

```sh
base=build/baseline-v2
python general/export.py --cursor --out "$base"
cp ime/assets/readings.json "$base/"
resources=build/FlyCursor.app/Contents/Resources
python -m training.corpus.typing_test --resources "$resources" --baseline "$base"
```

### 固定日常输入与主动选词

训练不读取选词日志。先设置上文的 `since.txt`，选一个已经结束的时间段，在本机冻结验证集。以下日期和快照名可替换。再次使用同名快照时省略 `--freeze`，不会覆盖已复核的记录。

```sh
python -m training.corpus.validation daily --freeze 2026-12-30T15:08:25+08:00
python -m training.corpus.validation daily --resources build/FlyCursor.app/Contents/Resources
```

在 `private/typing-test/validation-daily.jsonl` 里复核带 `target` 的记录，按整次组字的意图改 `kind`。通用表达用 `common`，技术表达用 `technical`，单字用 `single`。人名和个人偏好用 `personal`，拿不准就保留 `pending`。后两组不计入模型成绩。分段选词时要看后半段有没有误上屏。新出现的词不根据是否命中模型自动分类。

- 按时间区分早期试打和日常输入。只对主动选择且键串没变的记录生成待复核目标。排除立即回删和只确认前缀的记录。默认接受仅比较首选是否变化。
- 同一组内按前文和键串去重，多个复核答案都可接受。两版都关闭个人加分，报告首行第一和前三的命中、改善和退步。主动选择集中在旧版的难例，得分不能外推为日常准确率。
- 用 `--misses` 在本机查看没进前三的输入，再用[错例工具](BADCASE.md)复现。快照和原始记录均留在本机。

## Linux 或 WSL 续训

已有教材版权重时，可在带 NVIDIA GPU 的 Linux 上训练 `modern` 和 `modern-pairs`。从现有 Python 环境运行，需支持 BF16 的 CUDA 版 PyTorch、NumPy 和 safetensors。实测环境为 Python 3.12、PyTorch 2.13.0+cu132、RTX 5070。MLX 仍负责 Mac 上的完整训练流程，Linux 入口直接读取已处理的公开样本。

两端使用相同源码。按相对路径复制 `private/cursor-balanced/{config.json,encoder.safetensors}`、下方两份清单所列的九份数据与 `data/corpus/sources/jieba/{jieba-dict.txt,jieba-LICENSE}`。保留来源清单，个人日志和用户词库留在原机。

```sh
set -e
python -c 'import torch; print(torch.__version__, torch.cuda.get_device_name()); assert torch.cuda.is_bf16_supported()'
(cd data/corpus && sha256sum -c ../training-books.sha256 ../training-modern.sha256)
python -u -m general.train_cuda modern modern-pairs
python -m general.average pairs
```

两个实验分别从同一份教材版权重开始。单独补跑时只给出缺少的实验名。每轮结束保存一次，轮内中断需要重跑该轮。批次按 8、12、16、24 个位置分组，每步 128 个原片段，配对版每步 256 个窗口。参数和 AdamW 状态保留 FP32，前向使用 BF16 自动混合精度。两个后端共用 `train_data.py` 和 `windows.py`，随机数和低精度计算可能造成结果差异。

这份现代中文权重属于旧版对照。当前 Mac 构建使用[乙的本机资源](../README.md#在另一台-mac-复用当前模型)。

## 现代中文增量

从教材版主模型续训一个独立的 `cursor-modern`。需要教材版快照、原始公开来源和教材章节。提取范围是本机已有的 LCCC、DuLeMon、CrossWOZ 训练对话、V2EX、MDN 训练集、四本教材与 THUOCL IT。按文本去重，保留同码不同答案，排除公开预留键串和当前字表不支持的组合。新增文本不设每来源条数上限。

```sh
python -m general.check_modern
python -m training.corpus.modern
(cd data/corpus && shasum -a 256 -c ../training-books.sha256 ../training-modern.sha256)
python -m general.train --experiment modern
```

训练共 2,144,527 行，包含原有 1,003,662 行与 1,140,865 行增量。学习率 0.00004，每行取一个滑动窗口，共一轮，40% 的窗口尝试省掉末键。保留已有的 `lattice-half` 解码器与公开词表。用独立目录导出并比较，沿用之前冻结的快照名。下例假定 `build/FlyCursor.app` 是教材版对照，若已构建现代中文版，先用 `--phrases --check` 重新构建教材版。

```sh
trial=$(mktemp -d build/modern.XXXXXX)
python general/export.py --cursor --checkpoint private/cursor-modern --lattice private/lattice-half --phrases --out "$trial"
cp ime/assets/readings.json "$trial/"
python -m training.corpus.validation daily --resources "$trial" --baseline build/FlyCursor.app/Contents/Resources
python -m general.scale_eval "$trial" --local
```

这组命令只做离线回放。单独检查公开语料里本来就出现过的验证答案，区分记忆和泛化。用户对话、私人词库、验证集都不参与本次训练。

### 分词滑窗对照

`modern-words` 从同一个 `cursor-balanced` 续训，沿用 `modern` 的语料、学习率、窗口长度分布和末字省键比例。唯一的采样改动是移动起点。非整句样本用本地 jieba 词频表做动态规划分词，优先取长度相同、两端都在词边界的最近窗口。等距时优先保留更多前文。如果找不到这种窗口，就从词首打到词中，模拟仍在输入的状态。原有字音对齐保持不变。分词只用于构造训练数据，输入法运行时不需要分词器。

[窗口对照结果](results/benchmark-v1.md#分词滑窗)。用 `python -m general.check_windows` 运行自检，`python -m general.train --experiment modern-words` 启动独立实验。产物在 `private/cursor-modern-words/`。评测沿用[固定评测集](#固定评测集-v1)的导出命令，将 `--checkpoint` 改为 `private/cursor-modern-words`，仍用 `private/lattice-half`。

### 同一窗口的全码与半码

`python -m general.train --experiment modern-pairs` 从教材版权重开始，复用 `modern-words` 的分词滑窗。每段只切一次，保留抽到的输入，再补一份末键状态相反的输入。两份的前文、预测范围和目标汉字相同。全码按音节学习，半码按末字首键学习。相同半码对应的不同真实答案分别参与训练，没有要求两种输入的首选相同。

每步最多 128 个原始片段、256 条输入。与 `modern-words` 相比，片段和更新步数保持一致，模型处理的输入条数翻倍。样本按批生成。权重单独写到 `private/cursor-modern-pairs/`，用同一个 `lattice-half` 对照。[样本核验结果](results/benchmark-v1.md#全码与半码配对)

### 合并两种滑窗的权重

`python -m general.average words` 或 `python -m general.average pairs` 将旧版 `cursor-modern` 与指定实验的同名参数等权平均。两个模型都从同一份 `cursor-balanced` 训练一轮，配置和字码顺序相同。先按 FP32 求均值，再以 FP16 保存为 `private/cursor-modern-mean-words` 或 `private/cursor-modern-mean-pairs`。应用端仍只有一份编码器，解码器不变。导出时指定该目录，参考回放使用对应的 `--encoder modern-mean-words` 或 `--encoder modern-mean-pairs`。

### 对话扩充、模型容量和联合训练

[开发集对照结果](results/benchmark-v1.md#对话扩充与模型容量)。先准备现代中文语料、固定评测集 v1、`cursor-modern-mean-pairs` 和 `lattice-half`。旧的 `train.part` 仍用于复现原始快照。下面的命令下载同一版本的两个完整训练分片，分片 1 会排除分片 0 已接受的文本。

```sh
python -m training.corpus.lccc 0
python -m training.corpus.lccc 1
shasum -a 256 -c data/lccc-full.sha256
python -m general.check_fit
```

按原对话切分短句，剔除重复文本、预留按键、字音表无法表示的组合，以及包含公开评测可见前文和答案的文本。新增原文、编码数组、模型和逐例命中标记留在本机。仅训练分片参与续训。相同键串可以保留不同文本。

以下命令生成独立的实验目录。每组使用相同的 262,144 个源行位置、长度和随机种子。每个窗口各生成一份全码和一份末字半码。每步至多 128 对，前文不计损失。用已构建的同一个 `build/CursorCheck` 回放。

```sh
run=$(mktemp -d private/capacity.XXXXXX)
for source in old mix matched; do
  python -m general.fit "$run/$source" --data "$source" --objective chars
  python -m general.fit "$run/$source-separate" --data "$source" --objective edges --after "$run/$source"
  python -m general.fit "$run/$source-joint" --data "$source" --objective joint
done
for source in old mix; do
  python -m general.fit "$run/$source-crf" --data "$source" --objective edges
  python -m general.fit "$run/$source-deep" --data "$source" --objective chars --deepen
done
for size in 16384 65536; do
  python -m general.fit "$run/edges-$size" --data old --objective edges --take "$size"
done
for model in private/cursor-modern-mean-pairs "$run"/*; do
  python -m general.fit_eval "$model" --out "$run/results"
done
for model in private/cursor-modern-mean-pairs "$run/old" "$run/mix" "$run/matched"; do
  python -m general.fit_eval "$model" --no-crf --out "$run/results"
done
for k in 4 6; do
  python -m general.fit_eval private/cursor-modern-mean-pairs --top-k "$k" --out "$run/results"
done
python -m general.check_search private/cursor-modern-mean-pairs --reference "$run/results/cursor-modern-mean-pairs-dev.bits"
```

- `old` 只取原语料。`mix` 将约一半源行替换成同长度的新对话。`matched` 只替换原来的 LCCC 行。新对话从两个分片按长度无放回抽取。`full` 另用于遍历全部新旧行一轮，忽略 `--rows`，来源比例会随数据量改变。
- `chars` 只更新逐字模型，`edges` 只更新 CRF。`--after` 指定先练好的逐字模型。`joint` 同时更新两者。AdamW 的学习率分别为 0.00002 和 0.0001。每个可训练组件更新 2,058 次，两阶段各训练一遍。`--take` 只使用抽样序列的前 N 行，单独比较 CRF 续训量。
- 联合训练将每个位置的真实读音和其余最高的七个读音组成候选图。整句负对数似然占 75%，完整音节桶的逐字交叉熵占 25%。两项都参与主模型更新，固定前文和填充不计入转移。选择前八个读音的离散操作不求导。不同真实写法按各自出现的训练样本学习。
- `--deepen` 在四层网络末尾增加两层，初始残差为零。自检验证扩容前后的输出、半码标签和小图枚举的损失及梯度。
- `fit_eval` 关闭词表和个性化，保留 75% 有前文与 25% 空前文的推理混合。`--no-crf` 仅将转移分置零。`check_search` 使用同一打分函数对比保留前八个读音和保留全部读音的最优路径。

### 复现平均权重与成语诗文版

模型标识为 `lattice-modern-mean-pairs-phrases`。[验收结果与自检差异](results/benchmark-v1.md#最终验收)。旧版构建曾改用平均权重并启用常用词。以下命令可在独立目录核对不含常用词的版本。假定已生成 `private/cursor-modern-mean-pairs`，并且已有基线应用及检查工具。

```sh
stage=$(mktemp -d build/paired.XXXXXX)
ditto build/FlyCursor.app "$stage/FlyCursor.app"
cp build/Register build/安装小鹤.command "$stage/"
res="$stage/FlyCursor.app/Contents/Resources"
python general/export.py --cursor --checkpoint private/cursor-modern-mean-pairs --lattice private/lattice-half --phrases --out "$res"
codesign --force --sign - "$stage/FlyCursor.app"
codesign --verify --deep --strict "$stage/FlyCursor.app"
python -m general.joint_eval phrases --encoder modern-mean-pairs --replay | build/CursorCheck "$res" --parity
python -m general.check_prefix "$res"
```

上述命令只生成和核对应用。`--parity` 只核对码表和逐键首选，完整的交互自检另跑 `build/CursorCheck "$res" </dev/null`。确认要安装时运行 `bash "$stage/安装小鹤.command"`。

## 中英混打离线评测

[评测集和结果](results/mixed-v1.md)。准备固定评测集 v1 后，首次运行 `python -m training.corpus.mixed_benchmark` 生成公开快照，已有快照不要重复生成。分段模型只看按键，无需汉字前文。先排除所有评测输入，再生成训练标签。

```sh
shasum -a 256 -c data/mixed-v1.sha256
python -m training.corpus.mixed
python -m general.check_mixed
python -m general.script_model --architecture attention
python -m general.script_model --architecture technical
python -m general.decode_mixed --architecture attention --split dev
python -m general.decode_mixed --architecture technical --split dev
```

先看 `han` 组的 `false_english / n`。其他组用 `mask / n` 比较整个分段结果，分别回放保留大小写和全部小写的实际按键。定版后换成 `--split test`，附加 `--resources 路径` 用 `build/CursorCheck` 解码预测出的中文段，报告 `exact` 与忽略大小写后的 `ignore_case`。Python 只计分段耗时，不能代表输入法端到端按键耗时。

## 全量扩容与动态滑窗

这是保留的实验路线。与当前应用的[对照结果](results/scale.md)显示，扩容后成语和诗文记忆改善，日常输入退步。实验固定字表与 `lattice-prefix`，只更新主模型。需要原始语料、教材章节和上文的教材版训练产物。

```sh
python -m general.lattice --adapt prefix
python -m training.corpus.scale
python -m training.corpus.scale --books
(cd private/scale-data && shasum -a 256 -c ../../data/training-scale.sha256)
python -m general.train --experiment scale
python -m general.train --experiment library
python -m general.train --experiment library-control
```

- `prefix` 让全码与半码共享切分位置，固定前文不计损失，至少保留两个待选音节。按固定汉字和剩余按键汇总答案。
- `scale` 第一阶段遍历 4,185,862 行，保留整句，20% 去掉末键。第二阶段遍历主训练集和精选词句，每轮重新取窗。25% 保留整句，55% 偏向 2–4 字，20% 在所有可用长度中选择。句中开始时一半机会携带最多八字前文，40% 省略末键。每条精选词句另保留全码和半码整句各一条。
- `library` 在扩容后追加三轮训练。每轮使用 69,252 条教材片段、77,789 条 Tatoeba 例句和 54,026 条精选词句的全码与半码配对。`library-control` 直接从 `cursor-balanced` 开始相同补练，用于分离前期扩容的影响。

在 `bash scripts/build.sh --phrases --check` 中替换模型参数即可构建对照。每次构建共用同一应用路径，回放后重新选择要安装的模型。

| 构建参数 | 主模型 | 解码器与词表 |
|---|---|---|
| `--modern` | modern | half + 成语诗文，现代中文基线 |
| `--phrases` | balanced | half + 成语诗文，教材版对照 |
| `--gated-half` | balanced | half，无公开词表 |
| `--gated` | balanced | gated，半码续训前 |
| `--gated-prefix` | balanced | prefix，固定前文续训 |
| `--scale` / `--library` | scale / library | prefix，扩容与补练对照 |
| 省略模型参数 | cursor-v2 | 本地基线，无联合解码器 |

早期的混输、社区语料和大模型比较使用另一版数据，其[记录与复现命令](results/community.md)单独保留。
