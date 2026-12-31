# 待清理清单

2026-12-31 记录，尚未删除任何东西。安装状态见[版本简史](VERSIONS.md)。

**开始条件**：`switch → lccc → joint → phrases → qat` 五个阶段全部跑完。每个阶段都会重新加载 `general/`，中途改动可能让后面的阶段出错。

```bash
pgrep -fl 'train_joint_mlx|continue-joint'   # 没有输出，且五个阶段的权重都已生成，才能动手
```

## 不能删

- `build/local-shell/`：甲 0.2.13 双拼过渡版 的源码、构建脚本和资源。不在 git 里，内容与最近 8 个提交都不完全一致。
- `cursor/Model.swift`、`cursor/Decode.{c,h}`、`cursor/Parallel.h`：甲的引擎。
- `private/cursor-modern-mean-pairs`、`private/lattice-half`：甲的权重来源。
- `private/key-actions/`、`build/continue-joint.py`、`build/local-replay.py`、`build/verify-mlx.py`：乙的训练数据和当天脚本。
- 对比实验：混输对照（`build-mixed.sh`、`Script.swift`、`#if MIXED`）、KeyLab、各版模型权重和评测脚本。

## 一、训练完就能删

- [ ] 10 个早期试探脚本，约 650 行。没有外部引用，git 里可找回。

  `general/` 下的 `bench_qwen` `chat_probe` `chat_terms` `count_terms` `judge` `objective` `phrase_probe` `pinyin_probe` `probe` `recall`

  其中 `recall`、`objective`、`bench_qwen`、`phrase_probe`、`pinyin_probe` 依赖的本机文件已经不在。`score.py` 仍被其他脚本使用，要留。
- [ ] 11 份旧构建备份，约 800 MB。都是 0.2.11 / 0.2.12 的旧 app，模型权重另有副本，旧 app 本身删后无法找回。

  `build/.cursor.` 加后缀 `1OgB8F` `LWqjBz` `a6seTL` `ZU3bJn` `pKINUn` `ytPuwk` `1vd2hW` `Ph6hkS` `FD9Fbk` `bplEuB` `ujRfNc`

  保留最新的 `build/.cursor.isNzK5`。

## 二、删前要再确认

- [ ] `build/` 里的界面调试残留，约 1.5 MB：`PanelProbe.app` `PanelProbe.swift` `PanelStatus` `PanelStatus.swift` `review.sHr8Dm` `rows.5fd590`。还没看过内容。
- [ ] `checkpoints/{base,small,tiny,tiny-raw,char-lm,context-v1}`，约 188 MB。最早一代模型，在脚本和文档里没搜到路径引用。不在 git 里，先确认不再用于对比。

## 三、乙正式替换甲之后再定

- [ ] 甲的引擎，以及只为它保留的 C 函数：`cursor_logits` `script_logits` `global_context` `parallel()`。`keep_warm` 和 `dense/attention/normalize` 仍要留。
- [ ] 混输对照。`build-mixed.sh` 需要的 `private/cursor-balanced-large` 已不存在，按现状构建不了。
- [ ] KeyLab：`app/KeyLab.swift`、`build-keylab.sh`、`general/key_trial.py`。
- [ ] `build/local-shell/` 和甲的权重。确认不需要退回甲再删。

## 四、代码简化（不是删除）

- [ ] `build-cursor.sh`：备份旧 app 的逻辑写了三遍，源文件列表和版本号各两遍。旧备份只增不减，应只留最近一份。
- [ ] `app/Panel.swift`：末尾约 75 行自检代码编进了正式输入法，挪到自检里。
- [ ] `app/Composition.swift`：`ConversionEngine` 只有一个实现。`weakest`、`continuation` 恒为 nil，Python 也不读。
- [ ] `cursor/PersonalLexicon.swift`：重复的 `enabled && !failed` 收成一个属性。
- [ ] `app/Trial.swift`：上屏和候选窗逻辑与 `Controller` 重复，窗口标题和位置各设了两次。
- [ ] `cursor/Transducer.c`：只有 `Transducer.swift` 调用，精简逐项范围检查。
- [ ] `general/joint_quant.py`：导出只用 `packed()`，把 `compare()` 拆出去。`qat` 阶段结束前不要动。

看着多余但有用，别动：`IMKCandidates` 回退、密码框检查、慢应用退避、`RecentCommits`、`keep_warm`。

## 五、文档

- [x] `README.md`、`TASKS.md` 已注明当前安装甲 0.2.13；乙正式替换后删掉这条说明。
- [ ] `TASKS.md` 里 0.2.11 / 0.2.12 的验收记录已过时。

清完后跑一遍构建和 `--check`，再删掉这份清单。
