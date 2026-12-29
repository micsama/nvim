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

从头打原句的首选完全正确率为 47.70%。[窗口按键测试](../../flypy-lab/results/cursor-smoke.txt)记录连续合成按键从调用 keyDown 到返回的耗时，不含屏幕显示等待。整句排序实验使用开发集，独立于应用权重，见[训练目标对照](../results/cursor-objective.json)。

在 flytype 目录复现，需已有公开语料快照和 social-v1。

```sh
.venv/bin/python -m general.check_windows
.venv/bin/python -m general.train --cursor
.venv/bin/python -m general.eval_cursor
.venv/bin/python -m general.objective
bash ../flypy-lab/build-cursor.sh --check
```

## 语料

- [LCCC-base](https://huggingface.co/datasets/thu-coai/lccc) 来自 Huang 等人的[微博对话项目](https://github.com/thu-coai/CDial-GPT)。本次用训练首分片开头的 132,000 组对话，提取 242,437 条纯中文训练片段。中英数字混输另存 16,119 条，尚未用于这个全码模型。保留对话编号和轮次。验证和测试取官方分别留出的回复各 1,500 条，按键码去重。是历史清洗数据，不代表实时网络用语。原始样本保存在 data/corpus/lccc，训练分片使用版本 81d998c10513b24cd560be3448d693e80d753fdc 的 base/lccc-train-00000-of-00002.parquet 前 16 MiB 和尾部 2 MiB 的元数据，只读取完整行组。见[分组与摘要](../results/social-data.json)。
- [Tatoeba 普通话例句](https://tatoeba.org/zh-cn/downloads)，[作者](contributors.txt)，CC BY 2.0 FR。转简体、切句、转码，保留 77,789 条训练例句。MDN contributors 中文 JavaScript 文档提取 3,647 个训练片段，每轮采样三次，[出处](../data/sources.tsv)，CC BY-SA 2.5。对照模型 context-v1 只用这两类。两次训练数据量和字表也不同，改善不能全部归因于文体。

## 本地开发

在 flytype 目录运行。先运行 `bash ../flypy-lab/build-cursor.sh` 生成应用图标。语料箱整理和训练需要本地快照（data/corpus/tatoeba/aligned.tsv 和 data/corpus/lccc/social.tsv），缺失时会停止整理以保护留出集，重新整理微博分片需要 pyarrow 23.0.1。语料箱使用同目录的虚拟环境。公开模型和个人模型分开保存在 checkpoints 和 private，个人训练只使用纯中文片段，不会自动替换应用内的模型。

```sh
bash general/build-inbox.sh
.venv/bin/python -m general.check_inbox
.venv/bin/python -m general.inbox
# 显式训练个人版
.venv/bin/python -m general.train --personal
# 从已有快照复现公开模型
.venv/bin/python -m general.train --social
.venv/bin/python -m general.train --cursor
.venv/bin/python -m general.eval_cursor
.venv/bin/python -m general.export --cursor
```

## 两阶段扩容实验

在 flytype 目录用已有的原始语料和 extra.tsv、more.tsv、tech/train.jsonl 运行。

```sh
.venv/bin/python -m general.poetry
.venv/bin/python -m general.train --experiment staged
for stage in pretrain posttrain; do
  .venv/bin/python -m general.regression "$PWD/private/cursor-staged/$stage"
done
```

general.poetry 读取本机固定版本的 chinese-poetry 压缩包，遍历全唐诗、宋诗和宋词，使用 macOS Foundation 转简体。逐条保留可编码的 2 至 24 字诗句、作者和题名，按文本去重，记录首次出现的文件与作品序号。自动注音仍可能错读多音字。保留原始压缩包以便重新处理。

staged 从 cursor-v2 按标签迁移到 256 宽模型。先训练一轮完整扩充集合，再降低学习率，用过滤短句、连续重复字和部分推广语的现代对话、技术资料、成语和诗词词条训练两轮。主训练集沿用原有 MDN 重复采样，条数按训练行统计。后训练集按来源和规则筛选，未逐句人工确认。两阶段均用开发集选权重，保存在 private/cursor-staged 下。个人日志仅用于本机回放。

## 独立混输试打

先准备 cursor-expanded、下节两个 global 模型和各来源快照，再从 flytype 运行以下命令。

```sh
.venv/bin/python -m general.expand --mixed-script
.venv/bin/python -m general.mixed
.venv/bin/python -m general.script_model --architecture attention
.venv/bin/python -m general.script_model --architecture technical
.venv/bin/python -m general.decode_mixed --architecture technical --split test woysGitHub woys16ms
bash ../flypy-lab/build-mixed.sh
open ../flypy-lab/build/小鹤混输试打.app
```

切到 ABC 后在窗口中按键。组字时按 1–9 选择候选，按住 Option 加数字输入版本号中的数字，空格上屏。未组字时普通数字直接交给编辑器。英文大小写按键保留，英文、完整音节和末尾半音节按模型打分选路径，全小写混输也可排首位。版本号中的句点和连字符可接在数字后面。混输试打不注册系统输入源。窗口顶部可在组字时切换当前版、小型版和大型版，保留已有按键。三者共用 technical 混输模型。

窗口中的日志开关控制本机明文文件 `~/Library/Application Support/FlypyLab/Feedback/comparison.jsonl`。仅在选词、空格或标点确认时保存按键、最多八字上文、三个模型在同一完整键串下的前三候选、模型切换顺序、最后一次选择的排名与上屏文字。取消和回车原文不记录，关闭记录后不会补写之前的内容。选过前缀时，整串候选与末段排名含义不同。可用 `.venv/bin/python -m general.comparison` 查看分歧统计。空格接受不当作正确答案。

独立边界模型给每个键预测汉字首键、汉字尾键或原样复制。按有效双拼组合解码后，中文段用选中的主模型分别预测。测试集按 LCCC 原划分，键串去重。离线评测统计边界和混合路径整句命中。输入保留英文原始大小写，合成数据覆盖版本号的句点和连字符，测试结果不代表真实连续打字准确率。

训练与回放可用 --architecture 选择模型。conv 为卷积对照，attention 为卷积加全局自注意力，transformer 为三层双向编码器。独立试打窗口使用 technical，从 attention 继续训练，加入通用版本号和单位的合成样本。训练时随机截去最后一个中文音节的尾键，让半音节与原样复制通过模型分数竞争。评测时 false_partial 统计中文测试句去掉尾键后被识别出英文的句数。

## 中文主模型的全局上下文实验

从同一个 cursor-wide 初始化，在 256 宽卷积表示上增加残差分支。分支由输入投影、四层双向 Transformer 编码器和输出投影组成。global-small 的分支宽度为 256，global-large 为 512。两版每头 64 维，前馈层宽度为分支宽度的三倍。主模型继续训练一轮，沿用 wide 的数据、键码表和字表。支持离线回放及独立试打窗口。

```sh
.venv/bin/python -m general.train --experiment global-large
.venv/bin/python -m general.train --experiment global-small
.venv/bin/python -m general.staged_eval private/cursor-{wide,global-small,global-large}
```

最后一条命令依赖本机已冻结的个人复核样本。个人样本不用于训练。比较大小应使用两个 global 版本，wide 未额外训练这一轮，不能单独据此归因架构差异。

### 小型 Transformer 混合续训

在生成 extra.tsv、more.tsv、tech/train.jsonl、poetry.tsv 和 cursor-global-small 后运行

```sh
.venv/bin/python -m general.balanced
.venv/bin/python -m general.train --experiment balanced
.venv/bin/python -m general.staged_eval private/cursor-balanced
```

固定小型模型的字表和结构。原有 595254 条训练记录每轮混入 V2EX 标题及正文 16 万、MDN 技术片段 9 万和诗词 10 万。新增文本按来源记录，按文本去重，排除预留的双拼码。续训三轮，学习率依次为 8e-5、5e-5、2.5e-5，按开发集损失保存最佳权重。个人回放仅用于评测。staged_eval 的 seen-poetry 取自整个诗词库，仅部分进入本实验，不能视为全部见过或独立测试。

### Transformer 与整句联合解码

运行 `.venv/bin/python -m general.lattice`，再运行 `.venv/bin/python -m general.lattice --test`。默认冻结 cursor-balanced，传入 `--base wide` 可对照卷积模型。两个实验使用各自编码器的原训练集，评价解码收益时只比较同一编码器前后。

每个音节取 8 个字，句子得分为 Transformer 逐字分数之和加上每对相邻字的左右向量内积。训练时保证正确字在候选内，在候选图上用前向算法计算条件负对数似然。推理时用 Viterbi 搜索最高分路径。加 `--gated` 从静态转移继续训练。相邻 Transformer 隐藏状态预测 32 维门控向量，逐维调节左右向量乘积。3128 条公开整句首选从 1461 提升到 1572（静态）和 1598（动态）。动态版原生首选与 Python 一致。

## 迁移与训练

在 flytype 目录运行。旧机使用 `.venv/bin/python -m general.transfer_data pack private/transfer.zip --feedback`，将生成的文件单独安全传到新 Mac。压缩包未加密，包含输入内容，勿上传仓库。省略 --feedback 可仅迁移训练数据。两台机器需使用相同版本的 data/training.sha256。

```sh
set -e
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m general.transfer_data restore private/transfer.zip --feedback
for model in wide global-small balanced global-large balanced-large; do
  python -m general.train --experiment "$model"
done
python -m general.lattice
python -m general.lattice --gated
python -m general.script_model --architecture attention
python -m general.script_model --architecture technical
```

以上从仓库已有的 cursor-v2 初始化，重新训练。balanced-large 从 global-large 追加三轮。压缩包只含主模型及混输训练所需的处理后数据、划分和可选日志，不含模型、优化器、原始语料、人工评审衍生文件。日志恢复到 private/feedback，使用 `FLY_FEEDBACK=private/feedback python -m general.comparison` 可查看试打统计。训练不读该目录。

### 社区语料与联合解码对照

先训练 balanced 和 lattice-gated。准备 data/downloads.tsv 中的 bili-lyi、rednote-pairs、tieba-posts 和 weibo-posts 源文件，以及 general.expand.exclusions 使用的预留集。执行以下命令生成本机实验数据。如果已有 community.tsv，直接从校验步骤开始。

```sh
python -m general.recent
python -m general.community
(cd data/corpus && shasum -a 256 -c ../community.sha256)
for variant in control community second refine; do
  python -m general.lattice --adapt "$variant"
done
for variant in adapt-control adapt-community; do
  python -m general.train --experiment "$variant"
done
python -m general.check_lattice
python -m general.joint_rank
python -m general.joint_eval gated control community second refine
python -m general.joint_eval gated --fuse balanced-large
for mode in encoder average fuse; do
  for variant in adapt-control adapt-community; do
    python -m general.joint_eval gated "--$mode" "$variant"
  done
done
```

community.tsv 存放来源、文体和原行位置，以及双拼码与中文片段。每源最多 4 万条，去掉重复文本、预留码、疑似推广和当前字表外的样本。混输片段仍保留在 comment-review.jsonl 中。B 站只有一个 UP 主，来源合并过原始划分且许可未标明。这里只做本机探索，不将数据和权重发布到 Git。基础迁移包独立于这组实验，迁移实验时另带 community.tsv 并核对 data/community.sha256。

每组续训两轮，使用 194166 行。control 从原训练集无放回抽样，其他组保留相同的前 97083 行，后半换成社区数据。控制的是行数，各来源长度不同，实际字数略有差异。编码器从 cursor-balanced 起步，按开发集损失选轮次。解码器冻结此编码器，从 lattice-gated 起步，按开发集整句首选数选轮次。

- community 保留动态一阶 CRF。second 新增间隔一个字的低秩关联，用连续两个字作状态求精确最优路径。
- refine 用相邻位置候选的概率分布传递两轮消息，以逐字交叉熵训练。second 和 refine 仅在离线实验中使用。
- --fuse 对两个编码器的逐字分数取均值，门控仍读取原小模型的隐藏状态。--encoder 切换到另一编码器并复用冻结的门控参数。--average 在两个同结构模型之间逐参数取均值，只需一次前向计算。
- joint_eval 默认只打印合计。单模型加 --replay 可生成三组公开输入供 CursorCheck 使用。个人复核与弱标签来自本机，缺少时省略。弱标签只衡量原输出保留率。

[社区语料、解码与模型大小的实验结果](../results/community.md)
