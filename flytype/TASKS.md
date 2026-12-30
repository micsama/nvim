# 小鹤前文 · 下一步与验收

**当前试用**　0.2.12 · 现代中文 + 半码 + 常用词 + 成语诗文（`lattice-modern-mean-pairs-common-phrases`），2026-12-30。已验证自动切换、备份、安装与恢复小鹤。教材版仍可通过 `--phrases` 构建。

[安装与使用](README.md) · [错例排查工具](BADCASE.md) · [训练与解码](general/README.md) · [公开评测与取舍](results/scale.md)

## 接下来做什么

整体评估、优先级和候选展示策略见[改进方案](PLAN.md)。下表是各项的观察与验证方法。

| 优先级 | 要回答的问题 | 怎么验证 |
|---|---|---|
| 1 | 主动选过的人名、术语，下次能否更快选到？ | 用[本机回放](general/README.md#本机输入回放)找出重复输入。分别统计全码、末字半码，记录原先缺词、排名提升和其他合理同音词被挤出的情况。把主动选择留作复核线索，排除紧接回删。 |
| 2 | 长句在什么位置开始错，给前缀是否省操作？ | 对照 `prefixOffered` 与 `prefixPicked`，比较完成组字的选词段数、回删和首行能直接选到的完整答案。优先看整句不对但开头可用的样本。 |
| 3 | 怎样减少生硬的整句组合？ | 固定评测输入，分开比较逐字分、联合解码、词表和个人加分。先查模型能否生成目标，再看排名。训练时允许同码多解，分别报告日常输入和收录词句的收益与退步。 |
| 4 | 日常应用里前文、窗口和延迟是否稳定？ | 在聊天窗口、文本编辑和 Neovide 复测切应用、换行、移动光标、连续选字、屏幕边缘与冷启动。若只见拼音，记录宿主、输入源与窗口模式，按[排查步骤](README.md#输入源排查)恢复。 |

## 0.2.12 验收与回访

- 安装后用实际应用资源回放，关闭个人加分时 `yijmjmqy` 首选为「一键建群」。前文「这些」后打 `dsxihcwuhjyi`，第二项为「东西」。全码与末字半码的选择、续打、退格、展开和空格自检通过。
- 先按输入法版本和日志里的模型名分组，分开看前缀展示、主动选择、选后剩余选词段数和立即回删。保留默认上屏的歧义。对照[公开回放](results/scale.md#断点前后的确定性)，也留意新增前缀占据第二项后，完整词是否变得难选。
- 现代中文版在 MDN 留出集上有退步。保留技术类主动改选作为单独一组，用[固定验证集](general/README.md#固定日常输入与主动选词)比较。

## 0.2.11 对照记录

- **候选窗**　`dnduvingti` 展开后五字候选完整显示。[鼠标选一字，再按数字选一字](results/expanded-after-picks.png)，剩余按键依次为 `duvingti`、`vingti`。两次均保持展开。跨行、翻页、Esc 收起及取消见[试打记录](results/cursor-smoke.txt)和[原生自检](results/phrases-native.txt)。
- **前文和选词**　直接在「今天」后打 `wom`、连打后选定「今天」、在「今」后选「天」三种输入的剩余候选一致。全码和末字半码都验证了前缀选取、退格还原、个人加分及撤销。
- **本机反馈**　[分期回放](general/README.md#区分打字习惯的变化)按打字习惯变化的时间分开统计。比较模型时用[同一批已复核输入](general/README.md#在同一批输入上比较模型)，改善和退步分开报告。原始日志、个人标注和统计分界留在本机。
- **码表和模型**　420 个双拼码的 50,658 个字码组合均可翻页找到。9,384 条公开回放的 Swift 与 Python 首选逐例相同。两端一致只说明实现相符，原文命中数见[分组结果](results/scale.md#教材版的公开回放)。
- **耗时**　连续回放 92,792 键，纯引擎 P95 为 0.966 ms。独立试打窗口以 50 ms 间隔模拟 168 键，同步处理 P95 为 3.925 ms。这两项均未测量真实应用中从按键到屏幕显示的时间。

## 如何复测

先在 `flytype/` 运行 `bash build-cursor.sh --modern --check`。本地有公开测试数据时，当前模型的回放结果写入 `build/variant-check.txt`。用 `bash build-cursor.sh --check` 复测基线时，输出写入 `build/cursor-native.txt`，保留的[原始基线](results/cursor-native.txt)不变。

```sh
build/FlyCursor.app/Contents/MacOS/FlyCursor --check
(cd build && mkdir -p results && ./小鹤前文试打.app/Contents/MacOS/FlyCursor --smoke)
```

第一条检查输入法包、控制器和模型，输出应包含 `lattice-modern-mean-pairs-common-phrases`。第二条在独立窗口模拟按键，将截图写入 `build/results/`。两项都不切换输入源，不写日常选词记录。

### 系统切换与耗时

安装后可单独运行以下测试。测试会临时切换 ABC 和小鹤，结束时恢复原输入源。运行期间让测试窗口保持在前台。

```sh
xcrun clang -fobjc-arc app/SwitchCheck.m -framework Carbon -framework Cocoa -o build/SwitchCheck
build/SwitchCheck
build/SwitchCheck --profile
```

普通模式连续五轮比较 `nihc` 加空格的英文原文和「你好」。若开启反馈，这些上屏会进入日志。`--profile` 每轮输入 14 个字母后按 Esc，共 270 键，不提交文字。

开启反馈后，每 128 个处理键更新一次 `~/Library/Application Support/FlypyLab/Feedback/timing.json`。各数组为毫秒计的 P50、P95、P99。`engine` 含测宽，`marked` 含预编辑和上屏。各阶段分位数不能相加，`total` 不含异步绘制和刷新。打字时 `keep_warm` 让一个性能核心保持高频，最后一键 0.6 秒后停止，低电量模式下不启用；不保温时，按键间隙的降频会使各阶段慢数倍。`anchor` 只在每次组字的第一键同步查询，之后在候选显示后再核对。
