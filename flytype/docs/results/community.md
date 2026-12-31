# 历史实验 · 社区数据、联合解码和混输试打

本实验使用[早期数据快照](../../data/training.sha256)，复现命令在[文末](#复现实验)。当前教材版使用不同的训练数据，结果见[日常输入和词句对照](scale.md)。

整句、给定前文的片段、末字半码各有 3128 条，来自同一批公开样本。除前三候选表外，公开列统计首选完全命中数。个人列使用固定的 148 条复核错例，保留列为 1066 条弱标签的一致数。个人两列均不代表自然打字准确率。

## 冻结 778 万参数的 balanced

| 解码器 | 整句 | 片段 | 半码 | 个人 | 保留 |
|---|---:|---:|---:|---:|---:|
| 逐字 | 1461 | 2213 | 1363 | 68 | 1027 |
| 动态一阶 gated | 1598 | 2268 | 1380 | 85 | 1032 |
| 旧数据续训 control | 1595 | 2273 | 1379 | 83 | 1031 |
| 社区混合续训 community | 1600 | 2260 | 1382 | 83 | 1029 |
| 二阶 second | 1594 | 2258 | 1388 | 83 | 1030 |
| 两轮概率传递 refine | 1554 | 2241 | 1366 | 78 | 1032 |

后四行从 gated 出发，使用相同行数，训练两轮，开发集均选中第一轮。二阶模型的半码较强，但额外开销未换来一致的整句或个人收益。试打窗口保留 gated。

## 续训编码器

新增 97083 条，合计 946673 汉字，来自 B 站 40000 条、贴吧 40000 条、微博 12483 条和小红书评论对 4600 条。按文本去重后有 96984 个不同双拼码。与公开整句的目标文本或完整码重叠 0 条，截取的片段和半码分别重叠 9 和 7 条。两组均抽取 194166 行训练两轮。开发集交叉熵从 0.58484 变为旧数据组 0.58687、社区混合组 0.58359。

| 编码器与解码方式 | 整句 | 片段 | 半码 | 个人 | 保留 |
|---|---:|---:|---:|---:|---:|
| 旧数据续训 | 1469 | 2224 | 1350 | 68 | 1024 |
| 社区混合续训 | 1457 | 2207 | 1357 | 74 | 1031 |
| 旧数据续训 + gated | 1603 | 2274 | 1375 | 86 | 1023 |
| 社区混合续训 + gated | 1595 | 2249 | 1371 | 86 | 1029 |
| 原版与旧数据组平均权重 + gated | 1602 | 2281 | 1384 | 85 | 1031 |
| 原版与社区组平均权重 + gated | 1608 | 2262 | 1387 | 86 | 1032 |
| 原版与旧数据组平均分数 + gated | 1598 | 2280 | 1386 | 85 | 1031 |
| 原版与社区组平均分数 + gated | 1610 | 2264 | 1389 | 85 | 1032 |

社区数据对个人错例有一定帮助，但收益随解码方式变化。测试集用于多轮探索，几个样本的差值不足以判断上线收益。

## 试打版的前三候选

比较时两组都开启半码联合解码。每个读音保留三条前缀路径，末尾再合并同字多音。候选仍受每个音节最多 8 种读音限制。

| 样本 | 只联合排首选时的前三 | 联合排前三 | 首行可直接选到的前三 |
|---|---:|---:|---:|
| 公开整句 | 1995 | 2089 | 1981 |
| 公开片段 | 2656 | 2688 | 2682 |
| 公开半码 | 1869 | 1888 | 1882 |
| 个人错例 | 108 | 122 | 未测 |
| 弱标签保留 | 1060 | 1058 | 未测 |

原生 CursorCheck 依次输入 92792 个键，首选与离线回放一致 9384/9384。训练并行期间，单键引擎用时中位 0.79 ms，P95 为 1.28 ms，P99 为 1.68 ms。这里没有计算候选窗绘制和系统事件派发时间。

## 大模型和双模型融合

balanced-large 与小版使用同样的 945254 条训练记录，各自从同宽度的 global 模型起步。大版有 15785442 个参数，4 层 8 头，宽度 512，前馈层 1536。三轮开发集损失依次为 0.59405、0.59000、0.58494，选第三轮。

| 编码器与解码方式 | 整句 | 片段 | 半码 | 个人 | 保留 |
|---|---:|---:|---:|---:|---:|
| 大版逐字 | 1458 | 2208 | 1379 | 67 | 1030 |
| 大小版平均分数 | 1463 | 2207 | 1383 | 67 | 1028 |
| 大小版平均分数 + 小版 gated | 1604 | 2266 | 1391 | 85 | 1033 |

单独加宽对半码有帮助，个人错例没有改善。双模型融合需要两次编码，个人错例与单个小版加联合解码持平。试打窗口提供小版、联合解码和大版三个独立选项，未启用双模型融合。

## 复现实验

在单独的工作目录中[准备环境](../../README.md#准备环境)，从 `flytype/` 运行。旧机使用 `python -m general.transfer_data pack private/transfer.zip` 保存旧版快照。两端均省略 `--books`。旧快照带有混输标签，社区对照还需要另存的 `data/corpus/community.tsv`。

```sh
python -m general.transfer_data restore private/transfer.zip
for model in wide global-small balanced global-large balanced-large; do
  python -m general.train --experiment "$model"
done
python -m general.lattice
python -m general.lattice --gated
```

### 社区语料与联合解码对照

已有社区快照时从校验开始。重建时需备齐 [下载清单](../../data/downloads.tsv) 中的 bili-lyi、rednote-pairs、tieba-posts、weibo-posts 和 `training.corpus.expand.exclusions` 所需的预留集，依次运行 `python -m general.recent` 和 `python -m general.community`。按来源最多取 4 万条，过滤重复、预留键串和字表外样本。部分来源许可未标明，原始数据与实验权重留在本机。

```sh
(cd data/corpus && shasum -a 256 -c ../community.sha256)
for variant in control community second refine; do
  python -m general.lattice --adapt "$variant"
done
for variant in adapt-control adapt-community; do
  python -m general.train --experiment "$variant"
done
python -m general.joint_rank
python -m general.joint_eval gated control community second refine
python -m general.joint_eval gated --fuse balanced-large
for mode in encoder average fuse; do
  for variant in adapt-control adapt-community; do
    python -m general.joint_eval gated "--$mode" "$variant"
  done
done
```

### 独立混输试打

```sh
python -m general.script_model --architecture attention
python -m general.script_model --architecture technical
bash build-mixed.sh
open build/小鹤混输试打.app
```

切到 ABC 后在窗口内切换三个模型。按数字选词，Option 加数字输入字面数字。三者共用 technical 分段模型。此窗口不注册系统输入源。开启记录后，组字确认时会将三个模型的前三项和实际选择写入本机 `comparison.jsonl`，可用 `python -m general.comparison` 查看分歧。
