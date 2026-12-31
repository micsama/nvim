# round-0.5 · 整句准确率和输入延迟

本轮以 [round-0.4](round-0.4.md) 和本机安装的 `v0.3.0-mlx` 为对照。实验目录均相对于 `private/key-actions/runs/`。只提交源码、来源清单和汇总。原文、权重、逐条预测和个人输入留在本机。

## 怎么比较

- 以 `debug/bench.py` 关闭个人词回放完整候选。固定中文集有 47,794 条，另按相同随机种子从领域验证集取 6,982 条。全码和末字半码分别计数。多个参考答案中匹配任一即命中。固定集会反复用于比较，不能再当作最后一次盲测。
- `debug/after_english.py` 用 600 条输入检查英文前文。另看 [18 条固定用例](../TASKS.md#固定回归用例)，这些用例用于解释变化，不单独给词改分。
- `scripts/profile.sh` 以 50 ms 按键间隔测第 15 键起的引擎 P95。训练和测速分时运行，不含宿主通信和绘制。X1 的目标是较 round-0.4 最佳组整句首选提高 1 个百分点，长输入 P95 不高于 v0.3.0-mlx。
- 先用现有验证集筛方向，值得保留的方案再做整句回放。相同思路连续两次没有净收益就停止。实验不更换系统输入法。

## 起点

| 组合 | 整句首选 | 前三 | 领域首选 | 固定用例首选 / 前三 |
|---|---:|---:|---:|---:|
| v0.3.0-mlx | 70.69% | 83.80% | 17.16% | 3 / 8 |
| round-0.4 甲 | 71.15% | 84.10% | 20.67% | 7 / 9 |
| **round-0.4 乙** | **71.36%** | **84.35%** | **22.20%** | **8 / 10** |

检查 round-0.4 全部按键训练窗口，按独立输出目标计数。「磨砂」「舆情」「基座」各出现一次，「磨砂玻璃」「多音字」「液态玻璃」均没有出现。这项统计不包括长句里的子串，也不代表文字模型没有见过它们。

## X1 · 文字模型和按键层数

两组共用 round-0.4 的按键数据、英文和短语缓存与 `domains-v2-6x384-206`。八层直接用 `round-0.4/mac-switch`，四层取其中第 1、3、6、8 层，用同一批 950,896 条按键样本蒸馏一轮。损失由 25% 真实动作交叉熵和 75% 温度 2 的教师分布交叉熵组成，后者乘温度平方。比较的是两种可用的按键模型，四层多一次蒸馏，无法单独归因于删层。

在 `flytype/` 下用本机 MLX 环境依次复跑。每次用空目录，复用的四项均只读。

```sh
for name in x1-k4 x1-k8; do
  export FLYTYPE_RUN=$name FLYTYPE_HISTORY=domains-v2-6x384-206
  d=private/key-actions/runs/$name
  mkdir -p "$d/Resources"
  for item in switch-data matched-data joint-lexicon "$FLYTYPE_HISTORY"; do
    ln -s "../round-0.4/$item" "$d/$item"
  done
  if [ "$name" = x1-k4 ]; then
    python -m training.eval.probe_mlx distill-switch --teacher ../round-0.4/mac-switch
  else
    ln -s ../round-0.4/mac-switch "$d/mac-switch"
  fi
  python -m training.model.train_joint_mlx joint phrases qat
  cp private/key-actions/runs/round-0.4/Resources/readings.json "$d/Resources/"
  python -m training.model.export_transducer "$d/Resources" --model transduce-phrases-lccc-qat --bits 4
done
```

## X2 · 整词样本

在空目录执行 `FLYTYPE_RUN=x2 python -m training.corpus.word_data`。从 jieba 的 2–8 字词中排除人名、地名、机构和数词标签，按 log(1 + 词频) 不放回抽样，同码多词的抽样权重翻倍。新增 55,000 条，占 613,229 条 switch 数据的 8.97%。其中 14,249 条为末字半码，13,810 条带随机短前文，27,622 条存在同码词。公共词库不变。

用 `python debug/bench.py --rows private/key-actions/runs/x2/words.jsonl <Resources>` 比较 2,000 个中频整词，空前文、全码。按目标词留出，允许曾经训练过同音的其他词。若连同音输入也剔除，双字词仅剩 8 条，失去代表性。保留的词未作为基础及 round-0.4 按键训练的独立目标，新增样本也排除了这批全码和末字半码。词仍可能在文字预训练、长句或公共词库中出现。下表每格为首选 / 前三命中率（%）。

| 组合 | 全部 2,000 | 双字 1,051 | 三字及以上 949 |
|---|---:|---:|---:|
| v0.3.0-mlx | 54.60 / 78.20 | 34.63 / 67.36 | 76.71 / 90.20 |
| round-0.4 甲 | 61.15 / 82.70 | 35.78 / 70.03 | 89.25 / 96.73 |
| round-0.4 乙 | 63.05 / 83.70 | 38.92 / 71.74 | 89.78 / 96.94 |

## X3 · 日常书面语

[材料与切分](../DATA.md#everyday--日常书面语)。新增 1,638,041 段日常文字，复用 domains-v1 的 2,437,828 段，共 4,075,869 段、37,819,303 字。每组续训一轮，学习率峰值 0.00015。原配比保留 100 份，日常语料加 50 份（办公 12、家居 8、数码 10、软件 10、购物 6、餐饮 4）。按有效字数校正损失，每批归一化，实际占比会浮动。

| 语料内子串次数 | 磨砂 | 磨砂玻璃 | 一键 | 登记 | 等级 | 隔壁 | 个比 |
|---|---:|---:|---:|---:|---:|---:|---:|
| domains-v1 | 16 | 1 | 127 | 494 | 596 | 188 | 114 |
| everyday 新增 | 74 | 10 | 1,062 | 2,647 | 674 | 423 | 60 |

这是原文覆盖情况，不给这些词单独加权。新增数据已覆盖多类真实写法，本轮不同时混入模型生成的文本。

| 组合 | 日常首选 / 前三 | 检索短句首选 | 相关正文首选 | 评论首选 |
|---|---:|---:|---:|---:|
| v0.3.0-mlx | 59.33 / 73.29 | 58.73 | 64.27 | 55.00 |
| round-0.4 乙 | 60.11 / 74.22 | 59.80 | 64.87 | 55.67 |

复跑时在 `x3-text/` 链接 round-0.4 的两份 `domains-v2-*-206` 检查点。用 `FLYTYPE_RUN=x3-text python -m training.eval.probe_mlx everyday` 依次训练两个尺寸。整句日常回放用 `python debug/bench.py --rows private/everyday/daily.jsonl <Resources>`。

## X9 · 中英混排的英文写法

[英文写法表](../../data/english-names.tsv) 共 686 项。统计公开训练样本及按文档去重的 MDN 片段。只收纯字母输入，总次数至少 5 次，非小写比例至少 30%，首选写法至少出现 3 次。跳过系统词典中的普通单词和少量噪声，再补产品名、空格与标点。可在 Mac 上用 `python -c 'from training.model.key_lexicon import prepare_names; prepare_names()'` 重建。日常导出直接读表。

只格式化中文旁已经解出的英文，保留候选分、按键消耗数和排序。用户用回车确认的写法优先。自动格式化跳过手动大写、纯英文、终端和编辑器，Caps Lock 沿用系统事件处理。官方名带数字的输入目前不支持，数字键仍用于选词。

| 核心回放 | 结果 |
|---|---|
| 无前文 `github`，前文「我用」+ `github` | github、GitHub |
| 前文「我用」+ `macbookpro`、`vscode`、`nodejs` | MacBook Pro、VS Code、Node.js |
| `woysgithubkdfa`，前文「我用」+ `gitHub` | 我用GitHub开发、gitHub |
| 前文「我用」+ `macbookpro` 按回车，随后再打 | 保留 macbookpro，记住小写 |
| 重新导出 v0.3.0-mlx 和 round-0.4 乙 | 两组的 joint.bin 分别与改动前逐字节相同 |

`CursorCheck` 在 v0.3.0-mlx 的独立资源目录通过选词、回车、反馈和个人词检查。宿主判断只检查了标识符，未切换系统输入法做跨应用联调。
