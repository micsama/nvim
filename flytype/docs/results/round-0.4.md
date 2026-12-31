# round-0.4：一轮合并多项数据改动

2026-12-31 开始。目的是把几处已知的数据缺口放进同一轮训练，用对照组拆开各自的贡献，而不是每修一个错例就重训一次。v0.3.0-mlx 的权重和缓存不动，本轮所有产物在 `private/key-actions/runs/round-0.4*/`（用 `FLYTYPE_RUN` 隔离，见 `training/model/key_actions.py`）。

## 改了什么

**按键数据（`training/corpus/key_switch_data.py`）**

- 英文词后接 1～2 个中文字（`after-english-short`，45,533 条）。原来要求英文后至少接 2 字，单字被跳过，导致「我请一个隔壁的agent」+`ld` 出「l的」。用户习惯短句短句地打，这种情况很常见。
- 书面、课程、成语片段（`domain-*`，113,398 条），取自 domains-v1 的训练侧：维基 1.5%、新闻 14%、课程 50%、文学 40%、成语及例句 50%。此前按键数据几乎全是对话和技术文本，融合层没见过书面语。
- 切换数据合计 558,229 条，v0.3.0-mlx 为 394,347 条。

**文字模型（`training/eval/probe_mlx.py`）**

- `lccc`：给 6×384 补一轮 LCCC 对话续训，日程与 `mac-lm-lccc` 相同。
- `domains-v2`：从已读过对话的 `mac-lm-lccc` 和 `probe-lm-6x384-206-lccc` 出发，再续训 domains-v1 混合语料。想解决 domains-v1 里对话退步的问题。

**联合训练**：`FLYTYPE_HISTORY=<检查点>` 指定融合层所用的文字模型，默认 `mac-lm-lccc`。

## 对照组

| 组 | 按键数据 | 文字模型 | 目录 |
|---|---|---|---|
| 基线 | v0.3.0-mlx | mac-lm-lccc | 已安装 |
| 甲 | round-0.4 | mac-lm-lccc | `runs/round-0.4` |
| 乙 | round-0.4 | domains-v2-4x256 | `runs/round-0.4b` |

6×384 这轮只比文字模型。接进输入法要改 `export_transducer.py`（写死 4 层和字节数）和 `ime/engine/Transducer.c`（写死 `H=256`）。

## 评测

- `python debug/after_english.py <Resources>`：英文前文后接 1～2 字。
- `docs/TASKS.md` 的固定回归用例。
- `python -m training.eval.domain_eval --resources <Resources>`：长句、技术、书面、成语分组。
- 独立测试集首选率与前三命中率。

## 结果

（训练中）
