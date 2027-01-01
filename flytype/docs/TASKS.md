# 小鹤前文 · 当前任务

**2027-01-01**　M4 Pro 的候选包为 [v0.4.0-rc1](RETRAIN.md#构建-v040-rc1)，已构建，未安装。M4 Pro 在用 v0.3.0-mlx。M1 Pro 已装 [W2 CUDA](results/w2-cuda.md)。应用外壳均为 0.3.0，按模型名区分。历次版本见[版本简史](VERSIONS.md)。

M1 Pro 有三个[独立试打窗口](../README.md#独立试打)。先试只换前缀的窗口，再试新整词层和中英切换。经常分段输入英文时还可以对照迁移版。窗口都不注册系统输入源。固定测试、英文上屏后重新输入和停手时的正确前缀长度见[本机实验](results/w2-context-words.md)。

方向和优先级见[接下来的方向](ROADMAP.md)，数据缺口见[语料清单](DATA.md)。这里只放近期要做、要验收的事。

## 近期任务

1. **末字半码**　[同码词回放](results/round-0.5.md#保留正确路径能救回多少)里，大多数漏选出在末字。检查给定词干后可接受的多种补全，区分模型低分与显示时被前缀挤掉。
2. **真实前文**　W7 直接追加同码用法没有稳定增益。[下一轮](W2-NEXT.md#接手顺序)固定训练词和步数，比较用原句替换随机前文的影响。
3. **中英文切换**　[跨项目回放](results/round-0.5.md#跨项目工程输入)中，英文组合词提示只在单独输入标识符时有明确收益。继续观察混写中的错误切分和误纠正。
4. **个人词与长句**　从主动选词里区分新词记忆和通用词排错，跟踪重新选择和翻页次数。空格默认上屏不当作正确标注。

## 固定回归用例

每次发布都要回放，关闭个人词。用 `CursorCheck --decode` 看完整候选，`--predict` 看逐键输入后实际显示的前三项。下表的名次指期望答案所在的位置。前文为空时，行首仍要有一个制表符。

完成 `--check`、`--w2`、`--word-trial` 或 `--transfer-trial` 构建后，在 `flytype/` 执行以下命令。它直接读取下表，可传入多个资源目录，不需要下载训练语料。

```sh
.venv/bin/python -m debug.bench --fixed "$HOME/Library/Input Methods/Xiaohe.app/Contents/Resources"
```

| 前文 | 按键 | 期望 | v0.3.0-mlx 首选 | v0.4.0-rc1 首选 | 完整 / 显示名次 |
|---|---|---|---|---|---|
| 隔壁刚刚看完你的 | `jply` | 结论 | 杰伦 | 结论 | 1 / 1 |
| 你的 | `jply` | 结论 | 杰伦 | 结论 | 1 / 1 |
| （空） | `uiuiwuvewwjyjp` | 识时务者为俊杰 | 是事务者为俊杰 | 事实无这位俊杰 | — / — |
| 中国有句古话说的好 | `uiuiwuvewwjyjp` | 识时务者为俊杰 | 事实无这位俊杰 | 诗诗舞者为俊杰 | — / — |
| （空） | `gebi` | 隔壁 | 个比 | 隔壁 | 1 / 1 |
| （空） | `yiuiernn` | 一石二鸟 | 一事儿鸟 | 一石二鸟 | 1 / 1 |
| （空） | `lkwd` | 另外 | 另外 | 另外 | 1 / 1 |
| （空） | `wouvwujnle` | 我睡午觉了 | 我睡午觉了 | 我睡午觉了 | 1 / 1 |
| （空） | `jpoz` | 解耦 | 解耦 | 解耦 | 1 / 1 |
| （空） | `yijmjmqy` | 一键建群 | 一件剪裙 | 一件件裙 | 3 / — |
| （空） | `wiaini` | 我爱你 | wiaini（非法码，见邻键纠错） | wiaini | — / 2 |
| 我请一个隔壁的agent | `ld` | 来 | l的 | 来 | 1 / 1 |
| 用agent | `ld` | 来 | l的 | 来 | 1 / 1 |
| （空） | `moua` | 磨砂 | 没啥（「没」登记了 mò 读音，模型拿口语里的「没啥」去填 mo） | 没啥 | 3 / 3 |
| 读音 | `dgji` | 登记 | 等级（前三里没有登记） | 等级 | — / — |
| （空） | `mouaboli` | 磨砂玻璃 | 没啥玻璃 | 抹杀玻璃 | 2 / 2 |
| （空） | `doybzi` | 多音字 | 多因子（前三里没有多音字） | 多因子 | 2 / 2 |
| 然后 | `ykggjua` | 应该干啥 | 应更具啊（「该」只打声母 g；全码 `ykgdgjua` 正常） | 应更具安 | — / 2 |

「—」表示不在前三。候选版完整首选 9/18，完整前三 13/18，显示前三 14/18。「一键建群」在完整第三，显示第三是前缀「一」。「我爱你」「应该干啥」通过纠错进入显示第二。另测 `jpo`、`jpou` 和 `jpoz` 均首选「解耦」。「测试集」「梳理」首选，「一码归一码」全码和末字半码均未进前三。

英文后接短中文用 `python debug/after_english.py <Resources>` 复测。600 条合成样本中，v0.3.0-mlx → v0.4.0-rc1 接 1 字首选 134 → 207 / 403，接 2 字 123 → 119 / 197。真实跨项目文档用 `--projects`，共 6,900 条，详见[英文边界结果](results/round-0.5.md#跨项目工程输入)。

长期观察项和甲时期的验收记录见[甲 0.2.11～0.2.12 的验收记录](results/acceptance-0.2.md)。

## 如何复测

先在 `flytype/` 按[候选构建](RETRAIN.md#构建-v040-rc1)或 [W2 构建](RETRAIN.md#分阶段训练与导出)指定模型。当前构建从本地 safetensors 导出，检查完整码表、分段选词、英文输入、反馈与个人词库。

```sh
build/FlyCursor.app/Contents/MacOS/FlyCursor --check
build/小鹤前文试打.app/Contents/MacOS/FlyCursor --smoke
```

第一条检查输入法包、控制器和模型。候选版应输出 `transduce-phrases-v0.4.0-rc1`，W2 应输出 `transduce-phrases-w2-cuda-qat`，未指定模型的默认构建输出 `transduce-phrases-lccc-qat`。第二条在独立窗口模拟按键，将截图写入 `build/results/`。两项都不切换输入源，不写日常选词记录。

### 系统切换与耗时

安装后可单独运行以下测试。测试会临时切换 ABC 和小鹤，结束时恢复原输入源。运行期间让测试窗口保持在前台。

```sh
xcrun clang -fobjc-arc debug/SwitchCheck.m -framework Carbon -framework Cocoa -o build/SwitchCheck
build/SwitchCheck --panel
build/SwitchCheck
build/SwitchCheck --profile
```

`--panel` 在自测窗口输入 `nihc` 后用 Esc 取消，连续三轮检查预编辑和小鹤候选窗是否同时在屏幕上，并检查最后候选窗是否消失。窗口失去焦点就停止。只查窗口属性，不截图。普通模式连续五轮比较 `nihc` 加空格的英文原文和「你好」。若开启反馈，这些上屏会进入日志。`--profile` 每轮输入 14 个字母后按 Esc，共 270 键，不提交文字。

开启反馈后，每 128 个处理键更新一次 `~/Library/Application Support/FlypyLab/Feedback/timing.json`。各数组为毫秒计的 P50、P95、P99。`engine` 含测宽，`marked` 含预编辑和上屏。各阶段分位数不能相加，`total` 不含异步绘制和刷新。打字时 `keep_warm` 让一个性能核心保持高频，最后一键 0.6 秒后停止，低电量模式下不启用；不保温时，按键间隙的降频会使各阶段慢数倍。`anchor` 只在每次组字的第一键同步查询，之后在候选显示后再核对。
