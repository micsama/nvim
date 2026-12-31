# 跨机复训与 INT4 试打

切到 `mini.nvim` 分支并更新，进入 `flytype/`。Git 只带代码、清单和统计。CUDA 流程从已有的 switch-large 按键主干重训，其他电脑还需基础训练输入。个人词表、反馈日志和本地错例不参与同步。

## Apple Silicon 训练

在 `flytype/` 使用 [Mac 环境](../README.md#准备环境)。准备下面 CUDA 流程列出的训练输入和两个缓存目录，MLX 会自行训练按键主干，无需 `switch-large/model.safetensors`。按顺序执行，各阶段可从前一个已完成的检查点继续。输出目录与 CUDA 版同名，若要比较两台机器，请先另存各自的权重。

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

切到 ABC 输入。试打窗口不更改系统输入法，退出清空个人词。若要构建同一模型的系统版，在已有环境执行 `FLYTYPE_MODEL=transduce-phrases-lccc-qat FLYTYPE_BITS=4 bash scripts/build.sh --check`，再按 [安装说明](../README.md#安装与更新)执行安装器。默认构建仍用原版。详见 [INT4 对比](results/int4.md)。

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

把 `private/key-actions/` 下的 `table.json`、`hints.json` 和 `transduce-adapt/model.safetensors` 拷回 Mac 的相同路径，再运行 `bash scripts/build.sh --check`。
