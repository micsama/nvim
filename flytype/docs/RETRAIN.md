# 跨机复训与 INT4 试打

切到 `mini.nvim` 分支并更新，进入 `flytype/`。Git 只带代码、清单和统计。CUDA 流程从已有的 switch-large 按键主干重训，其他电脑还需基础训练输入。个人词表、反馈日志和本地错例不参与同步。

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
