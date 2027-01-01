# 跨机复训与 INT4 试打

切到 `mini.nvim` 分支并更新，进入 `flytype/`。Git 只带代码、清单和统计。W2 直接训练按键主干，旧版 CUDA 入口需要已有的 switch-large。个人词表、反馈日志和本地错例不参与同步。

## Round 0.5 W2 在 Linux / WSL 上用 CUDA 复训

W2 的训练入口为 [train_w2.py](../training/model/train_w2.py)，使用已有的 CUDA PyTorch、NumPy、safetensors 环境。语料准备另需 pypinyin 0.55.0 与 pyarrow 23.0.1。下面从 `flytype/` 运行。旧版 `scripts/retrain.sh` 训练的是早期 8 层按键、4 层文字模型。

### 准备输入

- 可以直接复用已有 `private/key-actions` 中的 `table.json`、`hints.json`、`train-*.npy`、`extra-*.npy`、`direct-data/rows.npz`、`causal-data/`、`joint-lexicon/public.tsv`。基础语料还需 `data/corpus/modern.tsv`、`data/corpus/script-labels.jsonl` 与词尾阶段用的 `data/corpus/sources/jieba/jieba-dict.txt`。无需旧的 switch-large 权重。
- W2 还读取 `private/{domains-v1,everyday}/mix.npz`，以及 `private/key-actions/runs/{clean-switch,w2}/switch-data/rows.npz`。已有同批次文件可以直接复用。前者约 244 万和 164 万个文字窗口，后者为 557,556 和 612,545 个按键窗口。项目同时保留两套模型训练后端，共享 [语料读取、采样权重和词尾样本](../training/model/w2_data.py)。
- 从原始材料生成时，按 [DATA](DATA.md) 准备公开输入、留出集、模拟个人词和来源清单。Linux 可复用 Mac 上 `python -m training.corpus.course_text` 下载的 `data/corpus/courses/`。在 Mac 上执行 `.venv/bin/python -c 'from training.corpus.course_text import simplified_chars; simplified_chars()'`，连同生成的 `courses/simplified.txt` 一起传输，这样 Linux 无需 Swift。使用同一份新闻和文库快照，避免文章变化。

在未建立缓存的工作区生成数据。以首次发布整词对照时的原始切窗作为留出词筛选依据。旧切窗只用来恢复这份名单，训练用后续清理过的窗口。

```sh
python -m training.corpus.domain_data freeze
python -m training.corpus.domain_data mix
python -m training.corpus.everyday
git show 4bd3804:flytype/training/corpus/key_switch_data.py | FLYTYPE_RUN=round-0.4 python -
FLYTYPE_RUN=clean-switch python -m training.corpus.key_switch_data
FLYTYPE_RUN=w2 python -m training.corpus.word_data
```

### 分阶段训练与导出

```sh
export FLYTYPE_RUN=w2
python -u -m training.model.train_w2 keys history lccc domains switch everyday joint phrases qat boundary
```

每个阶段从上一阶段保存的 safetensors 读取。可从第一个未完成的阶段重跑。八层按键从头训练，`switch` 使用清洗窗口续训后蒸馏第 1、3、6、8 层。`history` 直接训练 W2 所用的 6×384 文字模型。英文和短语缓存首次由 `phrases` 生成，数据改变后需使用新的实验目录。量化感知训练保留浮点主权重，在前向中模拟分组 INT4。最后拟合词尾判断，导出时才压成 INT4。

将 `private/key-actions/runs/w2/transduce-phrases-w2-cuda-qat/` 按原路径传回 Mac。两端应使用相同的 `table.json`、`hints.json` 和 `joint-lexicon/public.tsv`。自检后可按 README 的安装命令更新输入法。

```sh
bash scripts/build.sh --w2
d=build/FlyCursor.app/Contents/Resources
.venv/bin/python debug/context_pairs.py "$d"
.venv/bin/python debug/bench.py "$d"
```

`--w2` 展开为 `FLYTYPE_RUN=w2 FLYTYPE_MODEL=transduce-phrases-w2-cuda-qat FLYTYPE_BITS=4 bash scripts/build.sh --check`，包含原生自检。只需迁移这一版时见 [Mac 最小文件清单](../README.md#在另一台-mac-复用当前模型)。以上两条 Python 回放还需要本机的固定开发集和测试集。

在没有 CUDA 的 Mac 上，也可以用相同底座做 [MLX 语境微调、逐键对比和未收录英文组合词试打](results/w2-mac.md)。`bash scripts/build.sh --w2-trial` 只构建独立窗口。试打和系统构建都使用更新后的文字前缀缓存，仅试打版启用组合词提示。

复测个人词、翻页和选词时，使用 `--check`、`--w2`、`--word-trial` 或 `--transfer-trial` 构建时生成的 `build/CursorCheck` 和 `build/Effort`。引擎使用临时词表，不写入真实个人记录。

```sh
.venv/bin/python -m debug.bench --usage "$d"
.venv/bin/python -m debug.bench --compare-prefixes "$d"
.venv/bin/python -m debug.bench --mixed "$d"
.venv/bin/python -m debug.bench --english-dict /usr/share/dict/words "$d"
bash scripts/profile.sh "$d"
```

词典对照只在临时目录扩充英文提示，使用 macOS 自带词典。各项模型文件均沿用指定资源目录的内容，包括可选的纠错权重。计时请等其他批量回放跑完后再开始。分项与样本范围见 [W2 复训记录](results/w2-cuda.md)。

`--compare-prefixes` 可直接传 W4 或其他已有模型的资源目录。先按最终候选的前缀一致程度展示，再按最佳路径各步的累计概率估计能省多少次选择。两轮共享相同的权重和输入，脚本只在临时目录切换 `pathPrefix`。加 `--independent` 可再试第二批 1,920 条。手工导出时用 `--path-prefix` 开启该显示方式，无须训练整词层。现有系统构建默认保持原策略。

另可单独在训练机用 `python -m debug.cuda_batch keys` 或 `python -m debug.cuda_batch history` 测批量。使用相同数量、相同宽度的真实窗口，计入传输、前向、反向、梯度裁剪和 AdamW 更新，不写入检查点。

## 在 Mac 上复训整词试打版

这一条在 W2 CUDA 的 safetensors 上用 MLX 训练，部署时仍导出 INT4。要直接试用请看[资源包](../README.md#整词试打资源包)。整个过程不用访问个人输入记录。

1. 按上面的 W2 步骤准备原始权重、动作表、英文提示、公共中文词表、留出集和模拟个人词。保留 W2 整词阶段的 `word-train.tsv`、`words.jsonl` 以及两份文字 mix。原来训练 W2 的机器可以先生成 `word-context.jsonl`，之后整词微调只需要它与 `words.jsonl`，无须传输两份 mix。
2. 按 [DATA](DATA.md) 准备 `modern.tsv`、`more.tsv`、`balanced.tsv`、`extra.tsv`、`script-labels.jsonl`、DuLeMon、jieba、LCCC 的两个文字分片缓存、MDN 存档及其训练文档名单、课程资料。混写步骤首次执行会按 [engineering.py](../training/corpus/engineering.py) 的提交号下载工程文档。
3. 在 Apple Silicon 的 `flytype/` 下激活现有 Python 环境。训练缓存位于 `private/key-actions/context-data/`，两个实验目录位于 `private/key-actions/runs/`。一次完整运行依次执行下列步骤，重复实验时可以复用输入没有变化的缓存。

```sh
# 只在有原始 W2 训练数据且尚未生成语境文件时执行
FLYTYPE_RUN=w2 python -m training.corpus.word_data --context-pool

# 真实输入停点、同码用法、英文切换
python -m training.corpus.tech identifiers
python -m training.corpus.context_windows
python -m training.corpus.context_windows --contrast
python -m training.corpus.mixed_windows
python -m training.corpus.mixed_windows --audit

export FLYTYPE_RUN=w2-context-words
python -m training.model.context_tune teacher
python -m training.corpus.word_paths
python -m training.model.context_tune tune
python -m training.model.context_tune states
python -m training.model.context_tune contrast
python -m training.model.context_tune words

FLYTYPE_RUN=w2-word-trial python -m training.model.context_tune switch --source w2-context-words
unset FLYTYPE_RUN
bash scripts/build.sh --word-trial
```

`teacher` 用原 W2 给真实前文打分，`tune` 更新两塔末两层和融合层。更换底座或训练样本后重算这两步。更换微调权重后重算 `states` 和 `contrast`，分别保存普通句子和同码干扰样本在读词表前的状态。个人词训练样本由 `word_paths` 从公共语料模拟。整词训练借助原句决定已经输出的前缀是否匹配，不能根据未输入的后文找词。详细指标和未采用的方案见[实验记录](results/w2-context-words.md)。

对照同码成对训练时，从同一个 `w2-context-words` 开始。程序按键串各取一对真实前文，每对比较原始用法和交换答案后的完整路径。全码、末字半码各取至多 8,192 对，来源行号写到 `context-data/mixed/pairs.jsonl`。这一步和中英切换用同一个模型、训练入口和导出器。

```sh
export FLYTYPE_RUN=w2-switch-paired
python -m training.model.context_tune switch --source w2-context-words --pair-context
d=private/key-actions/runs/$FLYTYPE_RUN/Resources
mkdir -p "$d"
python -m training.model.export_transducer "$d" --model transduce-phrases-context-joint-qat \
  --bits 4 --word-reader --path-prefix --english-parts private/identifier-parts/counts.json
cp ime/assets/readings.json "$d/"
unset FLYTYPE_RUN
```

要试[上屏之后的切分](results/w2-context-words.md#英文已经上屏以后)，把上面输出目录的名字改成 `w2-switch-committed`，给 `switch` 命令保留 `--pair-context` 并加上 `--after-commit`。起点仍然是 `w2-context-words`。新切窗来自 `mixed/fit.jsonl`，保存在同目录的 `committed.jsonl`，其中的行号从 1 开始。再运行 `python -m training.corpus.mixed_windows --audit` 检查来源和评测保留项。两个额外训练选项都不改变导出格式。

可以把最后一轮切换训练的参数变化迁移到原始 W2。需要原始 W2、`w2-context-words` 和刚才训练出的 `w2-switch-committed`。程序从后者的 `training.json` 读取本轮起点，逐项计算 `W2 + (切换后 − 切换前)`，保留同一份整词层。输出目录要和三个输入目录分开。

```sh
export FLYTYPE_RUN=w2-switch-transfer
python -m training.model.context_tune transfer --source w2-switch-committed
d=private/key-actions/runs/$FLYTYPE_RUN/Resources
mkdir -p "$d"
python -m training.model.export_transducer "$d" --model transduce-phrases-context-joint-qat \
  --bits 4 --word-reader --path-prefix --english-parts private/identifier-parts/counts.json
cp ime/assets/readings.json "$d/"
unset FLYTYPE_RUN
bash scripts/build.sh --transfer-trial
open "build/小鹤 W2 迁移试打.app"
```

### 对照及回放

依次执行 `bash scripts/build.sh --w2` 和 `bash scripts/build.sh --word-trial`，将 W2 的资源目录设为 `base`，独立试打的权重设为 `trial`。每个数据分组先跑一次 `base`，再用相同的行顺序逐条比较新模型。原文、预测与耗时文件都保存在忽略目录。先跑开发集，定版后才使用 `--split test`。如果已训练上节的同码配对版，生成 `base` 结果后可再跑 `python -m debug.compare_w2 contrast "$d" --split dev` 和 `python -m debug.compare_w2 contrast "$d" --split switching`。

```sh
export VECLIB_MAXIMUM_THREADS=1
base=build/FlyCursor.app/Contents/Resources
trial="build/小鹤 W2 整词试打.app/Contents/Resources"
python -m debug.bench --fixed "$base" "$trial"
for split in screen dev documents switching; do
  python -m debug.compare_w2 base "$base" --split "$split"
  python -m debug.compare_w2 trial "$trial" --split "$split"
done
for model in "$base" "$trial"; do
  python -m debug.bench --usage "$model"
  python -m debug.bench --usage --independent "$model"
done
python -m debug.context_pairs "$base" "$trial"
python -m debug.compare_w2 base "$base" --only public
python -m debug.compare_w2 trial "$trial" --only public
python -m debug.compare_w2 base "$base" --only display
python -m debug.compare_w2 trial "$trial" --only display
python -m debug.bench --compare-prefixes "$trial"
python -m debug.bench --compare-prefixes --independent "$base"
python -m debug.after_english "$base"
python -m debug.after_english "$trial"
# 保持同一套试打权重，只去掉组合词提示。外部标识符取自当前环境的开源依赖
python -m debug.identifier_transfer "$trial" --prepare
python -m debug.identifier_transfer "$trial"
for model in "$base" "$trial"; do
  python -m debug.after_english "$model" --switch-docs dev
  python -m debug.after_english "$model" --switch-docs transfer
  python -m debug.identifier_transfer "$model" --continue-name
done
python -m debug.compare_w2 base "$base" --only paired
python -m debug.compare_w2 trial "$trial" --only paired
python -m debug.compare_w2 base "$base" --only paths
python -m debug.compare_w2 trial "$trial" --only paths

# 只在确定训练配方、模型和搜索方式之后运行一次
python -m debug.compare_w2 base "$base" --split test
python -m debug.compare_w2 trial "$trial" --split test

# 等训练和批量回放结束后再测每键处理时间
bash scripts/profile.sh "$trial" --trace </dev/null
python -m debug.bench --trace-models build/profile-joint/Profile --paced "$base" "$trial"
# 分项计时另编译，不把采样开销计入前一次对照
bash scripts/profile.sh "$trial" --stages </dev/null
python -m debug.bench --stages build/profile-joint/Stages --paced "$base" "$trial"

# 单独测各个已构建窗口的 AppKit 按键处理时间，自检截图仅写入 build/
bash scripts/build.sh --prefix-trial
"build/小鹤前缀试打.app/Contents/MacOS/FlyCursor" --smoke
"build/小鹤 W2 整词试打.app/Contents/MacOS/FlyCursor" --smoke
# 若已构建迁移版，再执行以下命令
"build/小鹤 W2 迁移试打.app/Contents/MacOS/FlyCursor" --smoke
```

`--usage` 的 `prefix_lost` 是至少有一次正确开头变短的输入数。`unrecovered` 只统计停手时仍短于此前最好长度的输入，`lost_chars` 是这些输入少掉的正确字数之和。`first_loss_at_stop` 统计最后一键才首次变短的输入。每个完整音节和实际停手点各观察一次，所有统计都在用户选词前完成。

`--paced` 固定抽取 48 串，每次按键前等 50 ms。用 `--trace-models` 对比两种配置的 P50 和 P95，用 `--stages` 分别对短段和长段按总时间排序，统计同一批最慢 5% 事件在各阶段的平均毫秒数。`history_batches` 是每键实际需要更新文字状态的搜索批次数，不含前文预填。`older_only_batches` 只算其中所有缺失状态都曾在更早按键中出现的批次，用来估计把前缀缓存留得更久能省多少次计算。

要复测[文字前缀缓存](results/w2-context-words.md#让同一个文字前缀只占一个缓存位置)，先取出改动前的引擎到独立目录。保持同一份资源，检查两版每个事件后的候选和顺序。去掉 `--paced` 会连续回放 192 串。

```sh
old=$(mktemp -d "$PWD/build/cache-base.XXXXXX")
git -C .. archive 9c6fa1c:flytype ime/engine debug/Profile.swift scripts/profile.sh | tar -xf - -C "$old"
resource="$PWD/$trial"
bash "$old/scripts/profile.sh" "$resource" --trace </dev/null
bash scripts/profile.sh "$resource" --trace </dev/null
python -m debug.bench --trace "$old/build/profile-joint/Profile" build/profile-joint/Profile --paced "$resource"
```

## round-0.5 · Mac 分组复训

先准备 [v0.3.0-mlx 的基础输入](#v030-mlx--apple-silicon-训练)、[round-0.4](results/round-0.4.md) 的原始 `switch-data` 及两个 `domains-v2` 文字模型，再按[数据步骤](DATA.md#低频词和技术片段转按键)生成需要的按键组合。下列命令在 `flytype/` 运行，使用全新的输出目录。已有对应产物可直接跳过该步。软链接指向只读输入。

四层按键与日常文字模型各训练一次，供 W 系列共用。八层教师从 `private/key-actions/mac-keys` 继续训练。

```sh
source .venv/bin/activate
r=private/key-actions/runs
mkdir -p "$r/clean-k4" "$r/x3-text"
FLYTYPE_RUN=clean-switch python -m training.model.train_joint_mlx switch
ln -s ../clean-switch/switch-data "$r/clean-k4/switch-data"
FLYTYPE_RUN=clean-k4 python -m training.eval.probe_mlx distill-switch --teacher ../clean-switch/mac-switch
for size in 4x256 6x384; do
  ln -s "../round-0.4/domains-v2-$size-206" "$r/x3-text/domains-v2-$size-206"
done
FLYTYPE_RUN=x3-text python -m training.eval.probe_mlx everyday
```

每组从相同的两份模型开始。将 `name` 改成已生成相应 `switch-data` 的目录名。英文和短语缓存随数据一起变，不能跨组复用。

```sh
name=w2
export FLYTYPE_HISTORY=everyday-6x384-206
ln -s ../clean-k4/mac-switch "$r/$name/mac-switch"
ln -s "../x3-text/$FLYTYPE_HISTORY" "$r/$name/$FLYTYPE_HISTORY"
FLYTYPE_RUN=$name python -m training.model.train_joint_mlx joint phrases qat
FLYTYPE_RUN=$name-end python -m training.model.refine_mlx boundary "$name"
d="$r/$name-end/Resources"
mkdir -p "$d"
cp ime/assets/readings.json "$d/"
FLYTYPE_RUN=$name-end python -m training.model.export_transducer "$d" --model transduce-phrases-lccc-qat --bits 4
python debug/bench.py "$d"
```

回放使用已编译的 `build/CursorCheck`。本轮中间组沿用收窄搜索之前的引擎，最终候选用随标签提交的引擎。纠错独立训练，见[省键与邻键](results/round-0.5.md#原生纠错备选)。

### 构建 v0.4.0-rc1

按上节用 `name=w4` 训到词尾，另用 `FLYTYPE_RUN=x5-clean python -m training.model.key_edits` 准备纠错。已有这两份权重可直接构建。第一次准备目录和链接，后续重建只运行最后两行。

```sh
d=private/key-actions/runs/v0.4.0-rc1
mkdir -p "$d"
ln -s ../w4-end/transduce-phrases-lccc-qat "$d/transduce-phrases-v0.4.0-rc1"
ln -s ../x5-clean/key-edits "$d/key-edits"
FLYTYPE_RUN=v0.4.0-rc1 FLYTYPE_MODEL=transduce-phrases-v0.4.0-rc1 FLYTYPE_BITS=4 bash scripts/build.sh --check
build/FlyCursor.app/Contents/MacOS/FlyCursor --check
```

最后一行应输出 `transduce-phrases-v0.4.0-rc1`。候选模型名写在资源目录的 `joint.json`，应用外壳仍为 0.3.0。命令只在 `build/` 构建和自检，不会替换已安装的输入法。代码标签不含权重。

只想对照前缀时，在保留上述候选版资源的机器运行以下命令。独立窗口复用同一套模型和纠错，只修改可选前缀。没有指定环境变量时，`--prefix-trial` 使用 W2 CUDA。

```sh
python -m debug.bench --compare-prefixes build/FlyCursor.app/Contents/Resources
FLYTYPE_RUN=v0.4.0-rc1 FLYTYPE_MODEL=transduce-phrases-v0.4.0-rc1 FLYTYPE_BITS=4 bash scripts/build.sh --prefix-trial
open "build/小鹤前缀试打.app"
```

## v0.3.0-mlx · Apple Silicon 训练

在 `flytype/` 使用 [Mac 环境](../README.md#准备环境)。准备下面 CUDA 流程列出的训练输入和两个缓存目录，MLX 会自行训练按键主干，无需 `switch-large/model.safetensors`。先在新终端执行，或清除上文的 `FLYTYPE_HISTORY` 和 `FLYTYPE_RUN`。按顺序执行，各阶段可从前一个已完成的检查点继续。输出目录与 CUDA 版同名。

```sh
for stage in keys switch history lccc joint phrases qat; do
  .venv/bin/python -u -m training.model.train_joint_mlx "$stage" || break
done
```

[本机记录](results/mac-mlx.md)列出了轮次和耗时。MLX 直接监督按键对应的输出动作，基础文字训练两轮，LCCC 续训一轮，联合训练一轮。架构和导出格式与 CUDA 版一致，训练日程有区别。安装见[当前模型](../README.md#使用当前模型)。

## Linux 或 WSL 训练

使用已有 CUDA PyTorch 环境。先按下文准备 [基础清单](../data/retrain.sha256) 所列文件。额外需要 `private/key-actions/causal-data/` 和 `private/key-actions/joint-lexicon/` 两个目录。已有缓存可直接复用。缺少时可在原预处理环境重新生成。

```sh
# 仅在重建缓存时运行，使用带 pypinyin、pyarrow、numpy 和 safetensors 的环境
python -m training.corpus.corpus jieba
python -m training.corpus.causal_data --fetch
python -m training.model.joint_lexicon
```

`--fetch` 会下载两份固定版本的 LCCC-base 训练分片并校验。生成时还需已有的公开留出材料，即 `data/corpus/lccc/{dev,test}.tsv`、`data/corpus/tatoeba/aligned.tsv`、`data/corpus/tech/{dev,test}.jsonl`、`private/benchmark-v1/{dev,test}.jsonl`、`private/mixed-v1/test.jsonl` 和 `private/key-actions/lex-probe.jsonl`。从另一台机器迁移时可在下文的基础包之外直接复制两个缓存目录，跳过这一步。

```sh
bash scripts/retrain.sh --int4
# 若已有 transduce-phrases-lccc 和对应的 matched-data、joint-lexicon，只重做量化感知训练
python -m training.model.qat
```

第一条命令依次训练文字模型、LCCC 扩展、联合解码、英文提示、中文词表和量化感知版本，最后评估开发集。第二条命令是已有模型时的快捷入口。新权重保存在 `private/key-actions/transduce-phrases-lccc-qat/model.safetensors`。量化发生在导出阶段，训练检查点仍保存浮点主权重。

## macOS 使用

按 [Mac 环境说明](../README.md#准备环境)准备 `.venv`。从训练机按相对路径复制 `private/key-actions/` 下的 `table.json`、`hints.json`、`joint-lexicon/public.tsv` 和上面的 QAT 权重。常规构建所需的词典许可证也应可用。

```sh
.venv/bin/python -m training.corpus.corpus jieba THUOCL
bash scripts/build.sh --int4-trial
open "build/小鹤 INT4 试打.app"
```

切到 ABC 输入。试打窗口不更改系统输入法，退出清空个人词。默认 `bash scripts/build.sh --check` 构建 `transduce-phrases-lccc-qat` 的 INT4 系统包，安装另见[安装说明](../README.md#安装与更新)。详见 [INT4 对比](results/int4.md)。

## 基础输入与原版复训


从已训好的按键主干 `switch-large` 开始，依次训练文字因果模型、联合模型、扩大语料续训和英文提示。主干及更早的实验链不在这里重训。RTX 5070 12 GB 上四步训练合计约 7 分钟，另加评测时间。

## 需要什么

- NVIDIA GPU，支持 BF16 的 CUDA 版 PyTorch，以及 NumPy、safetensors。缺少的包按报错补装。
- 本仓库的代码。
- [`data/retrain.sha256`](../data/retrain.sha256) 列出的训练输入。它们不进 git，需要从现有训练机按相对路径拷贝。个人日志和词库不在其中。

在现有训练机的工作目录打包，拷到新机器的 `flytype/` 下解开：

```sh
cut -c67- /path/to/repo/flytype/data/retrain.sha256 | tar -czf ~/flytype-retrain.tar.gz -T -
# 新机器，flytype/ 下
tar -xzf ~/flytype-retrain.tar.gz
bash scripts/retrain.sh
```

## 怎样算「差不多」

原模型的开发集首选 / 前三：

| 评测 | 结果 |
|---|---:|
| 中文开发 880 | 587 / 723 |
| 综合开发 1,040 | 666 / 813 |

种子固定，但显卡和 BF16 计算会带来小幅波动。查重后的完整结果见[结果记录](results/transduce.md)。

## 装回 Mac

把 `private/key-actions/` 下的 `table.json`、`hints.json` 和 `transduce-adapt/model.safetensors` 拷回 Mac 的相同路径，再运行 `FLYTYPE_MODEL=transduce-adapt FLYTYPE_BITS=32 bash scripts/build.sh --check`。
