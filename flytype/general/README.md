# 小鹤前文 · 训练与评测

[端到端模型蓝图](END_TO_END.md) · [复用现有模型](../README.md#在另一台-mac-复用当前模型) · [复训](#教材版与半码增强) · [公开回放](#公开回放) · [本机输入回放](#本机输入回放) · [实验结果](../results/scale.md)

以下命令在 `flytype/` 目录运行，先[准备环境](../README.md#准备环境)并激活 `.venv`。构建只生成应用，安装见[小鹤前文](../README.md#安装与更新)。

## 训练与解码

### 前文与待转换按键

光标左边的「今天」和在 `jbtmwom` 中已经选好的「今天」用同样的方式输入模型。前者直接读光标前的字，后者来自本次组字。两者可以拼接，推理时保留末尾最多八个连续的已知汉字。余下的 `wom` 才需要转换。尚未选定任何字时，`jbtmwom` 整串都要解码。

1. **主模型 `cursor-modern`** 使用宽度 256 的卷积网络和四层双向 Transformer，共 7,781,090 个参数。输入是固定汉字和待转换音节，输出是每个待选位置上各个字的分数。教材版训练先划分原句，再在每轮随机选择左右边界。20% 保留整句，其余窗口一半去掉末键。前文只参与编码，损失只计算待转换位置，右侧未输入的字不可见。现代中文版在此基础上[增加对话与技术文本续训一轮](#现代中文增量)。
2. **联合解码器 `lattice-half`** 冻结主模型，用一阶 CRF 学习相邻字的搭配。每个音节最多保留 8 个候选读音，相邻位置的隐藏状态控制 32 维转移分数。逐字分与转移分相加，用 Viterbi 搜索整句。每个末读音保留三条路径，最后按文字去重。单字直接使用逐字分。
3. **有前文时** 分别用带前文和空前文的输入计算逐字分与门控所需的隐藏状态，再按 75% 和 25% 混合。无前文时只算一次。前文相同、剩余按键相同时，光标前文与分段选字的结果应相同。

### 同码多解

半码增强从训练集抽取 10 万个至少两个音节的片段，每个生成全码和末字只保留首键的半码，共 20 万条。**全码和半码分别汇总答案**。例如 `wom` 可以对应多个完整写法，两种输入的首选可以不同。

每条训练输入保留原始答案和同码的常见写法，合计最多八条。只计入候选图中能完整走通的答案，避免把不同答案中的字任意拼接。损失中 75% 奖励这些答案的总概率，25% 按 `log(1 + 出现次数)` 归一化后的分布计算交叉熵。这组系数与推理时的前文混合互相独立。

当前主模型训练使用固定汉字前文，`lattice-half` 的多答案续训使用从句首开始的片段。让联合解码器也带固定汉字续训的是独立对照版 `lattice-prefix`，与候选窗提供的可选前缀是两件事。

### 整词和个人加分

对当前还没选定的按键，合并模型生成的候选、公开词句和个人词库。词库可以补进搜索漏掉的整词，引擎会用同一套逐字分和转移分补算原分。分数随候选传到选择和日志环节，见 [Model.swift](../cursor/Model.swift) 和 [PersonalLexicon.swift](../cursor/PersonalLexicon.swift)。

| 字段 | 多字候选的计算方式 |
|---|---|
| `raw` | 模型对整条路径的原分，超出模型字表时缺省 |
| `base` | `d / sqrt(1 + (d/s)^2)`。`d` 是相对最高原分的差，参照项排除仅由个人词库补入的候选。空前文 `s=2.4`，有前文 `s=4.5`。原分缺省取 `-s` |
| `phrase` | 公开词表中的统计权重乘以全码 2.8 或半码 2.3 |
| `personal` | 每次上屏按主动选词次数增加 1–3 点强度，上限 12，每 45 天减半。加分为 `min(3.2, 1.05 × log2(1 + 强度))`。半码取同码加分的 75% 和匹配全码加分的 55% 中的最大值 |
| `final` | `base + phrase + personal`。同分时优先原分高的候选 |

以上分数用于排序，没有概率含义。原始字母和图标没有中文模型分。训练和离线回放均不加载用户的个人词库。

### 置信度与部分解码

对整句首选的每个前缀，用后向动态规划累加候选图中所有共享这个开头的路径概率。末字半码时，同一汉字的多个读音合并计算。概率只在保留的候选图中归一化，尚未用真实输入校准。

对整句首选，依次算出已确定前面各字时，下一个字的条件概率。从两个字开始，找到第一个断点，使前面各字中最低的条件概率仍比下一字高出至少 20 个百分点。前缀整体概率没有下限。例如前文「这些」后输入 `dsxihcwuhjyi`，现代中文版对「东」「西」「毫」的条件概率约为 99.9%、99.7%、57.0%，所以第二项可以选「东西」。

前缀的 `raw` 只覆盖已消费部分，展示分为整句首选的 `final + ln(mass)`，不会超过整句首选。`score.boundary.mass` 和 `next` 记录断点两侧的累计概率。`weakest` 和 `continuation` 记录这个断点实际比较的两个条件概率。选定后只消耗对应按键，剩下的部分用新的前文重新解码。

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

这份包只含 8 个已处理的训练和评测文件。可跳过下面的原始语料准备以及 `general.balanced`，直接训练。要构建当前版还需[准备词表和许可](#整词统计对照)。包不含权重、词表或个人词库。只有显式加 `--feedback` 才会处理选词和混输日志，压缩包未加密，恢复的日志在 `private/feedback/`。

### 从原始语料准备

没有快照时使用下面的流程。下载来源见[清单](../data/downloads.tsv)。文件摘要不匹配时先核对来源版本。自动注音仍可能错读多音字。

```sh
python -m general.corpus
python -m general.corpus THUOCL jieba crosswoz v2ex wiki dulemon xhs-comments xhs-notes poetry tieba idiom
python -m general.books
python -m general.rednote
python -m general.expand
python -m general.expand --books
python -m general.poetry
```

`general.expand --books` 在 `more.tsv` 中用[四本教材](../data/books.tsv)替代旧版 GitHub 标题。去掉代码、重复文本与预留键串，保留 2–24 字片段，每本最多 2 万条。当前训练集收录《Hello 算法》9,957 条、《rCore 操作系统教程》20,000 条、《Go Web 编程》8,456 条、《动手学深度学习》20,000 条，共 58,413 条。后文的扩容实验另行处理长段落和条数上限。

### 训练主模型和联合解码器

```sh
python -m general.check_windows
python -m general.train --experiment wide
python -m general.train --experiment global-small
# 恢复教材版快照后已有 balanced.tsv，跳过下一条
python -m general.balanced
(cd data/corpus && shasum -a 256 -c ../training-books.sha256)
python -m general.train --experiment balanced
python -m general.lattice
python -m general.lattice --gated
python -m general.lattice --adapt half
```

`wide` 从仓库中的 `cursor-v2` 按字码映射迁移。`global-small` 增加全局上下文，`balanced` 混入 V2EX、MDN 和诗文后续训三轮，每轮 1,003,662 条，按开发集损失选权重。解码器依次训练静态转移、动态门控和半码增强，最后一步续训两轮。

### 整词统计对照

教材版应用只需 `cursor-balanced`、`lattice-half`、`phrase-prior.tsv` 和许可文件。已有[最小文件集](../README.md#在另一台-mac-复用当前模型)时直接构建，无需重新训练扩容模型。

- **从原始语料开始**，完成上面的主模型训练后运行 `python -m general.scale`，生成 `private/scale-data/phrases.tsv` 等分块。此步骤依赖 `poetry.tsv`、诗文压缩包、词典、`rednote-sample.jsonl` 和 `tech/` 留出集。
- **从教材快照恢复**，可以另外复制对应的 `private/scale-data/phrases.tsv` 和三份许可文件。用 `python -m general.phrase_counts` 生成词表。若直接复用已生成的 `phrase-prior.tsv`，构建时可跳过提取和计数。

```sh
# 已有 phrases.tsv 时生成统计表
python -m general.phrase_counts
bash build-cursor.sh --phrases --check
```

54,026 条精选记录中，三字及以上的成语、题名、名句和诗文按全码和末字半码分别统计，导出 104,304 个键串。每个收录答案有一次初始计数，再计入日常语料中的出现次数。其他同码写法合并计数，只影响权重。按 `log(1 + 次数)` 归一化，仅导出收录的词句和分值。个人反馈不进入统计表。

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
cp cursor/assets/readings.json "$half/"
python -m general.check_phrases "$half" "$resources"
```

## 本机输入回放

单条复现、双拼转全拼、查看主动改选或留下待查笔记，用[错例排查工具](../BADCASE.md)。以下命令用于批量比较。

```sh
python -m general.feedback
python -m general.typing_test --resources build/FlyCursor.app/Contents/Resources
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
cp cursor/assets/readings.json "$base/"
resources=build/FlyCursor.app/Contents/Resources
python -m general.typing_test --resources "$resources" --baseline "$base"
```

### 固定日常输入与主动选词

训练不读取选词日志。先设置上文的 `since.txt`，选一个已经结束的时间段，在本机冻结验证集。以下日期和快照名可替换。再次使用同名快照时省略 `--freeze`，不会覆盖已复核的记录。

```sh
python -m general.validation daily --freeze 2026-12-30T15:08:25+08:00
python -m general.validation daily --resources build/FlyCursor.app/Contents/Resources
```

在 `private/typing-test/validation-daily.jsonl` 里复核带 `target` 的记录，按整次组字的意图改 `kind`。通用表达用 `common`，技术表达用 `technical`，单字用 `single`。人名和个人偏好用 `personal`，拿不准就保留 `pending`。后两组不计入模型成绩。分段选词时要看后半段有没有误上屏。新出现的词不根据是否命中模型自动分类。

- 按时间区分早期试打和日常输入。只对主动选择且键串没变的记录生成待复核目标。排除立即回删和只确认前缀的记录。默认接受仅比较首选是否变化。
- 同一组内按前文和键串去重，多个复核答案都可接受。两版都关闭个人加分，报告首行第一和前三的命中、改善和退步。主动选择集中在旧版的难例，得分不能外推为日常准确率。
- 用 `--misses` 在本机查看没进前三的输入，再用[错例工具](../BADCASE.md)复现。快照和原始记录均留在本机。

## 现代中文增量

从教材版主模型续训一个独立的 `cursor-modern`。需要教材版快照、原始公开来源和教材章节。提取范围是本机已有的 LCCC、DuLeMon、CrossWOZ 训练对话、V2EX、MDN 训练集、四本教材与 THUOCL IT。按文本去重，保留同码不同答案，排除公开预留键串和当前字表不支持的组合。新增文本不设每来源条数上限。

```sh
python -m general.check_modern
python -m general.modern
(cd data/corpus && shasum -a 256 -c ../training-books.sha256 ../training-modern.sha256)
python -m general.train --experiment modern
```

训练共 2,144,527 行，包含原有 1,003,662 行与 1,140,865 行增量。学习率 0.00004，每行取一个滑动窗口，共一轮，40% 的窗口尝试省掉末键。保留已有的 `lattice-half` 解码器与公开词表。用独立目录导出并比较，沿用之前冻结的快照名。下例假定 `build/FlyCursor.app` 是教材版对照，若已构建现代中文版，先用 `--phrases --check` 重新构建教材版。

```sh
trial=$(mktemp -d build/modern.XXXXXX)
python general/export.py --cursor --checkpoint private/cursor-modern --lattice private/lattice-half --phrases --out "$trial"
cp cursor/assets/readings.json "$trial/"
python -m general.validation daily --resources "$trial" --baseline build/FlyCursor.app/Contents/Resources
python -m general.scale_eval "$trial" --local
```

这组命令只做离线回放。单独检查公开语料里本来就出现过的验证答案，区分记忆和泛化。用户对话、私人词库、验证集都不参与本次训练。

## 全量扩容与动态滑窗

这是保留的实验路线。与当前应用的[对照结果](../results/scale.md)显示，扩容后成语和诗文记忆改善，日常输入退步。实验固定字表与 `lattice-prefix`，只更新主模型。需要原始语料、教材章节和上文的教材版训练产物。

```sh
python -m general.lattice --adapt prefix
python -m general.scale
python -m general.scale --books
(cd private/scale-data && shasum -a 256 -c ../../data/training-scale.sha256)
python -m general.train --experiment scale
python -m general.train --experiment library
python -m general.train --experiment library-control
```

- `prefix` 让全码与半码共享切分位置，固定前文不计损失，至少保留两个待选音节。按固定汉字和剩余按键汇总答案。
- `scale` 第一阶段遍历 4,185,862 行，保留整句，20% 去掉末键。第二阶段遍历主训练集和精选词句，每轮重新取窗。25% 保留整句，55% 偏向 2–4 字，20% 在所有可用长度中选择。句中开始时一半机会携带最多八字前文，40% 省略末键。每条精选词句另保留全码和半码整句各一条。
- `library` 在扩容后追加三轮训练。每轮使用 69,252 条教材片段、77,789 条 Tatoeba 例句和 54,026 条精选词句的全码与半码配对。`library-control` 直接从 `cursor-balanced` 开始相同补练，用于分离前期扩容的影响。

在 `bash build-cursor.sh --phrases --check` 中替换模型参数即可构建对照。每次构建共用同一应用路径，回放后重新选择要安装的模型。

| 构建参数 | 主模型 | 解码器与词表 |
|---|---|---|
| `--modern` | modern | half + 成语诗文，当前试用 |
| `--phrases` | balanced | half + 成语诗文，教材版对照 |
| `--gated-half` | balanced | half，无公开词表 |
| `--gated` | balanced | gated，半码续训前 |
| `--gated-prefix` | balanced | prefix，固定前文续训 |
| `--scale` / `--library` | scale / library | prefix，扩容与补练对照 |
| 省略模型参数 | cursor-v2 | 仓库基线，无联合解码器 |

早期的混输、社区语料和大模型比较使用另一版数据，其[记录与复现命令](../results/community.md)单独保留。
