# 小鹤前文 · 当前任务

**当前安装**　0.3.0 MLX 联合版（`transduce-phrases-lccc-qat`，INT4），2026-12-31 本机训练，Git 标签 `flytype/v0.3.0-mlx`。历次版本见[版本简史](VERSIONS.md)。

方向和优先级见[接下来的方向](ROADMAP.md)，数据缺口见[语料清单](DATA.md)。这里只放近期要做、要验收的事。

## 近期任务

1. **整句与延迟**　[round-0.4 乙](results/round-0.4.md) 首选 71.36%，作为 [round-0.5](results/round-0.5.md) 的对照。比较六层文字模型搭四层、八层按键编码器。
2. **训练数据**　整词、办公、家居、购物、数码语料已经备好。先看双字词和日常书面语，再核对长句和技术输入。
3. **排序和纠错**　试读音、词尾、整句竞争训练。内部半码和邻键纠错要单列正常输入与英文误改。
4. **个人词库**　核对长词拆选时是否误学局部，区分主动选前缀和默认上屏。

## 固定回归用例

每次发布都要回放，关闭个人词。前文为空时用 `\t按键` 格式喂给 `CursorCheck --decode`。

| 前文 | 按键 | 期望 | v0.3.0-mlx |
|---|---|---|---|
| 隔壁刚刚看完你的 | `jply` | 结论 | 杰伦 |
| 你的 | `jply` | 结论 | 杰伦 |
| （空） | `uiuiwuvewwjyjp` | 识时务者为俊杰 | 是事务者为俊杰 |
| 中国有句古话说的好 | `uiuiwuvewwjyjp` | 识时务者为俊杰 | 事实无这位俊杰 |
| （空） | `gebi` | 隔壁 | 个比 |
| （空） | `yiuiernn` | 一石二鸟 | 一事儿鸟 |
| （空） | `lkwd` | 另外 | 另外 |
| （空） | `wouvwujnle` | 我睡午觉了 | 我睡午觉了 |
| （空） | `jpoz` | 解耦 | 解耦 |
| （空） | `yijmjmqy` | 一键建群 | 一件剪裙 |
| （空） | `wiaini` | 我爱你 | wiaini（非法码，见邻键纠错） |
| 我请一个隔壁的agent | `ld` | 来 | l的 |
| 用agent | `ld` | 来 | l的 |
| （空） | `moua` | 磨砂 | 没啥（「没」登记了 mò 读音，模型拿口语里的「没啥」去填 mo） |
| 读音 | `dgji` | 登记 | 等级（前三里没有登记） |
| （空） | `mouaboli` | 磨砂玻璃 | 没啥玻璃 |
| （空） | `doybzi` | 多音字 | 多因子（前三里没有多音字） |
| 然后 | `ykggjua` | 应该干啥 | 应更具啊（「该」只打声母 g；全码 `ykgdgjua` 正常） |

英文前文后接短中文另有批量评测 `python debug/after_english.py <Resources>`（600 条合成样本）。v0.3.0-mlx：后接 1 字 134/403（无英文前文 341），后接 2 字 123/197（无英文前文 168）。

长期观察项和甲时期的验收记录见[甲 0.2.11～0.2.12 的验收记录](results/acceptance-0.2.md)。

## 如何复测

先在 `flytype/` 运行 `bash scripts/build.sh --check`。当前构建从本地 safetensors 导出，检查完整码表、分段选词、英文输入、反馈与个人词库。

```sh
build/FlyCursor.app/Contents/MacOS/FlyCursor --check
build/小鹤前文试打.app/Contents/MacOS/FlyCursor --smoke
```

第一条检查输入法包、控制器和模型，默认构建输出应包含 `transduce-adapt`；构建当前安装版要加 `FLYTYPE_MODEL=transduce-phrases-lccc-qat FLYTYPE_BITS=4`，见 [RETRAIN.md](RETRAIN.md)。第二条在独立窗口模拟按键，将截图写入 `build/results/`。两项都不切换输入源，不写日常选词记录。

### 系统切换与耗时

安装后可单独运行以下测试。测试会临时切换 ABC 和小鹤，结束时恢复原输入源。运行期间让测试窗口保持在前台。

```sh
xcrun clang -fobjc-arc debug/SwitchCheck.m -framework Carbon -framework Cocoa -o build/SwitchCheck
build/SwitchCheck
build/SwitchCheck --profile
```

普通模式连续五轮比较 `nihc` 加空格的英文原文和「你好」。若开启反馈，这些上屏会进入日志。`--profile` 每轮输入 14 个字母后按 Esc，共 270 键，不提交文字。

开启反馈后，每 128 个处理键更新一次 `~/Library/Application Support/FlypyLab/Feedback/timing.json`。各数组为毫秒计的 P50、P95、P99。`engine` 含测宽，`marked` 含预编辑和上屏。各阶段分位数不能相加，`total` 不含异步绘制和刷新。打字时 `keep_warm` 让一个性能核心保持高频，最后一键 0.6 秒后停止，低电量模式下不启用；不保温时，按键间隙的降频会使各阶段慢数倍。`anchor` 只在每次组字的第一键同步查询，之后在候选显示后再核对。
