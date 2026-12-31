# 待清理清单

2026-12-31 已完成目录重组：删掉甲、混输对照、KeyLab 和 84 个旧实验模块，代码分成 `ime/`、`training/`、`debug/`、`scripts/`。重组前的完整状态在 Git 标签 `flytype/pre-restructure`。下面只列还没做的事。

以下路径后续验证要读，**不改位置**：`private/domains-v1/`、`private/key-actions/`、`private/benchmark-v1/`。

## 一、本机文件，删前要确认（不在 git 里，删了找不回）

- [ ] `build/local-shell/`：甲 0.2.13 的源码快照和构建脚本。乙已正式替换甲，确认不再退回后可删。
- [ ] 甲的权重：`private/cursor-modern-mean-pairs`、`private/lattice-half`。
- [ ] `build/.cursor.isNzK5`（0.2.12 时期的最后一份旧 app 备份）、`build/.cursor.eTwN0M`（12-31 一次中断构建留下的暂存，32 MB）。`scripts/build.sh` 现在失败时会自动清理暂存目录，以后不会再堆。
- [ ] `build/` 里的界面调试残留，约 1.5 MB：`PanelProbe.app` `PanelProbe.swift` `PanelStatus` `PanelStatus.swift` `review.sHr8Dm` `rows.5fd590`。
- [ ] `private/` 根下未入库的脚本：`context_trial.py`、`probe_overlap.py` 依赖已删除的甲模块，跑不了了；`results_ime.py`、`typed_delta.py`、`window_coverage.py` 还能用，要长期用就挪进 `training/eval/` 入库。日志可以收进 `private/logs/`。
- [ ] `build/` 下隔壁留的临时脚本（`compare-local.py`、`continue-joint.py`、`verify-mlx.py` 等）已改成新模块路径，有价值的挪进 `training/` 或 `debug/`，其余删掉。

## 二、代码简化（不是删除）

- [ ] `ime/app/Panel.swift`：末尾约 75 行自检代码编进了正式输入法，挪到 `debug/`。
- [ ] `ime/engine/Composition.swift`：`ConversionEngine` 只有一个实现。`weakest`、`continuation` 恒为 nil，Python 也不读。
- [ ] `ime/engine/PersonalLexicon.swift`：重复的 `enabled && !failed` 收成一个属性。
- [ ] `debug/Trial.swift`：上屏和候选窗逻辑与 `Controller` 重复，窗口标题和位置各设了两次。
- [ ] `ime/engine/Transducer.c`：只有 `Transducer.swift` 调用，精简逐项范围检查。
- [ ] `training/model/joint_quant.py`：导出只用 `packed()`，把 `compare()` 拆出去。
- [ ] `training/model/transduce.py` 的 `encode` 里仍加着去噪实验留下的 `visible`、`noise` 输入，带权重，要等下次重训时一起去掉。
- [ ] 保留模块里还有甲时期的函数没清干净（比如 `training/corpus/expand.py`、`benchmark.py` 里只给旧评测用的部分）。下次改到时顺手删，以 ruff 和 `scripts/build.sh --check` 为准。
- [ ] `scripts/check-model.sh` 写死了 `transduce-adapt`（CUDA 版权重名），本机没有这份权重。改成读参数或默认用已装模型。

看着多余但有用，别动：`IMKCandidates` 回退、密码框检查、慢应用退避、`RecentCommits`、`keep_warm`。

## 三、文档

- [ ] `TASKS.md` 里 0.2.11 / 0.2.12 的验收记录已过时，挪进 `VERSIONS.md` 或 `results/acceptance-0.2.md`。
- [ ] 存档文档（`TRAINING.md`、`PLAN.md`、早期 `results/`）里的旧路径没有逐条改，开头已注明以 `flytype/pre-restructure` 为准。

清完后跑一遍 `bash scripts/build.sh --check`，再删掉这份清单。
