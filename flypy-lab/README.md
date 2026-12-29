# 小鹤前文 0.2.6

Apple Silicon 上的 macOS 双拼输入法。Swift + InputMethodKit，使用本地 cursor-v2 和基础汉字码表。运行不联网。当前单独维护的训练工程在相邻的 [flytype](../flytype/general/README.md)。

[任务与验收](TASKS.md) · [试打窗口](results/cursor-trial.png) · [候选窗](results/cursor-row.png) · [展开](results/cursor-expanded.png)

## 试打和对比

按[迁移与训练](../flytype/general/README.md#迁移与训练)生成本地权重后，在 flypy-lab 执行 `bash build-mixed.sh`。打开 build/小鹤混输试打.app，切到 ABC，组字时可以点击切换模型。数字 1–9 选词，Option 加数字输入字面数字。试打窗口可选 778 万参数的 balanced、同模型加联合解码、1579 万参数的 balanced-large。联合解码为多字输入计算前三条整句路径，末字只打声母时也生效。单字仍由基础模型预测。三组候选写入本机 comparison.jsonl，可暂停。系统输入法单独记录 ime.jsonl。

## 从源码使用

在仓库根目录执行。需要 Xcode 命令行工具和 Python 3。构建使用已提交的 FP16 权重和 Python 标准库，无需下载训练集或安装 MLX。

```sh
cd flypy-lab
bash build-cursor.sh --check
bash build/安装小鹤.command
```

从菜单栏选择「小鹤前文」。系统设置中「小鹤」是输入法，「小鹤前文」是它唯一的中文模式。如系统要求确认，请按提示允许。若列表里暂时没有，在系统设置的「键盘 → 文字输入 → 编辑」里添加。更新前先切到其他输入源，脚本保留旧副本，不终止正在输入的进程。若菜单仍显示旧版本，下次登录会使用新版本。

## 输入源排查

在 flypy-lab 运行 `build/Register --diagnose`。它只读取当前用户的安装和系统注册状态，不切换输入源。未就绪时退出码为 1。

- `installed=0` 表示当前用户目录缺少对应应用，先执行安装脚本。
- `registered=0` 表示系统未列出该输入源。安装时若出现 `status=`，保留错误码和对应的输入源 ID。
- 父输入法和 Shuangpin 模式都需要 `enabled=1`。父项可以是 `selectable=0`，子模式需要 `selectable=1`。
- 在菜单中选中小鹤前文后再次检查，子模式应显示 `selected=1`。切回 ABC 后应恢复为 0。

### 切换回归测试

安装后在 flypy-lab 运行以下命令。测试会临时切换输入源，在自己的窗口连续五轮输入 `nihc` 加空格，检查 ABC 原文和小鹤「你好」，结束时恢复原输入源。运行期间保持测试窗口在前台。若开启本机反馈，测试上屏也会计入记录。

```sh
xcrun clang -fobjc-arc app/SwitchCheck.m -framework Carbon -framework Cocoa -o build/SwitchCheck
build/SwitchCheck
```

## 按键

自绘候选窗按 19 点字体的实际宽度排版。带翻页按钮时目标宽度为 644 点，单字每行最多 9 项，三字词约 6 项，四字词约 5 项。混排按剩余空间计算。展开和翻页沿用首行列数，按屏幕上标出的数字选词。少量候选会自然收窄。系统候选窗由 macOS 排版。

系统版使用 macOS 的 [Caps Lock 切换输入法](https://support.apple.com/zh-cn/guide/chinese-input-method/cim119a8d473/mac)。在「系统设置 → 键盘 → 文字输入 → 编辑」中开启「使用大写锁定键切换‘ABC’输入法」。轻按切到 ABC，再按切回，长按锁定大写。切走时保留已选的汉字，剩余字母按原大小写上屏。

| 组字时 | 操作 |
|---|---|
| Tab 或 = | 展开并移到下一行，继续按逐行下移 |
| Shift + Tab 或 − | 上移，回到首行时收起 |
| 空格、数字 1–9 | 确认高亮项或选当前行的候选 |
| 回车、Esc | 原样上屏，或收起后取消 |

没有组字时 Tab 和 Shift + Tab 由当前应用处理。也可以打开 build/小鹤前文试打.app，切到 ABC 在窗口内单独测试。系统切换请用安装后的输入源验证。中文最多并行解码 24 个音节，支持尾部半音节。完整混输、纠错和个性化训练尚未接入。

## 真实反馈

两个版本各有记录开关，默认开启。系统版在输入法菜单里切换「记录本机选词和前文」，试打版在窗口底部操作。文件按用户存放在 `~/Library/Application Support/FlypyLab/Feedback/`，可以通过「查看日志」或「打开反馈日志」进入。日志是本机明文，未脱敏，没有自动同步、训练或上传。暂停后可在访达中移走旧日志。

- ime.jsonl 和 trial.jsonl 分别记录已确认的中文转换。每段含模型实际使用的前文、双拼、候选、选择位置和结果。每次上屏保留时间、模型、动作、组字期间的退格次数。紧接上屏两秒内收到的首次退格另记一行，沿用同一 ID，仅作弱信号。
- 前文最多八个连续的模型已知汉字，包括当前应用原有文字。遇到不支持光标查询的控件会尝试同一会话近期上屏内容，移动光标后可能不准确。系统安全输入开启时放行。取消、回车提交的英文原文、剪贴板和全局按键流不写入反馈。
- timing.json 保存最近一组 128 次按键处理的耗时分位数，单位毫秒，依次为 P50、P95、P99。total 截止处理函数返回，不含屏幕刷新。各阶段分位数不能相加。
- 运行 `python3 ../flytype/general/feedback.py` 查看本机汇总。日志和训练原文不纳入仓库。两台 Mac 各自生成数据，不要相互覆盖。

## 目录

- `app/` 包含系统输入源、试打窗口、候选窗和安装工具。
- `cursor/` 包含推理引擎、码表、反馈记录和原生测试。
- `results/` 保存当前版本的截图和验收记录。
- `build/` 和 `models/` 由构建脚本生成。

## 按键耗时复测

按上面的切换测试编译 SwitchCheck。系统版开启本机反馈时，运行 `build/SwitchCheck --profile`，保持测试窗口前台。它切到 ABC 再切回小鹤，在自己的文本框中输入 18 轮 `womfmktmzdquba`，每键处理后等待 50 ms，每轮按 Esc 取消，不测确认上屏。结束后查看 `~/Library/Application Support/FlypyLab/Feedback/timing.json` 的更新时间和内容。每 128 个处理键覆盖一次，最后一个完整批次用于比较。

各数组依次为 P50、P95、P99，单位毫秒。engine 包含测宽 measure，marked 包含组字 preedit 和提交 insert。未发生的步骤记 0，不能用全部按键的 insert 分位数推断单次上屏耗时。total 不含异步绘制和屏幕刷新。试打程序的 --smoke 单独报告候选窗 draw 回调，仍不等于按键到显示的延迟。

## Nerd Font 图标

安装兼容字体后，直接输入完整英文名，按 2 选图标。忽略大小写，保留原首选，回车仍可提交原文。只匹配未分段的完整按键。映射在 app/Symbols.swift，图标不参与模型训练。自绘候选窗也使用字体中的上下箭头，缺字时使用原有线条。

支持 git、github、lua、nvim、neovim、vim、terminal、python、rust、docker、apple、linux、folder、file、code、bug、star。图标是私用区字符，目标编辑器也需要兼容字体才能正常显示。
