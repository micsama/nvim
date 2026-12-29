# 小鹤前文 0.2.4

Apple Silicon 上的 macOS 双拼输入法。Swift + InputMethodKit，使用本地 cursor-v2 和基础汉字码表。运行不联网。当前单独维护的训练工程在相邻的 [flytype](../flytype/general/README.md)。

[任务与验收](TASKS.md) · [试打窗口](results/cursor-trial.png) · [候选窗](results/cursor-row.png) · [展开](results/cursor-expanded.png)

## 从源码使用

在仓库根目录执行。需要 Xcode 命令行工具和 Python 3。构建使用已提交的 FP16 权重和 Python 标准库，无需下载训练集或安装 MLX。

```sh
cd flypy-lab
bash build-cursor.sh --check
bash build/安装小鹤.command
```

从菜单栏选择「小鹤前文」。系统设置中「小鹤」是输入法，「小鹤前文」是它唯一的中文模式。如系统要求确认，请按提示允许。若列表里暂时没有，在系统设置的「键盘 → 文字输入 → 编辑」里添加。更新前先切到其他输入源，脚本保留旧副本，不终止正在输入的进程。若菜单仍显示旧版本，下次登录会使用新版本。

## 按键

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

## 早期实验

[交互架构图与整句实验](docs/architecture.html)

**0.1.6 旧版入口**　[小鹤试打.app](build/小鹤试打.app) · [试打说明与构建方法](app/README.md) · [窗口预览](results/trial.png)

Swift 试打版和 InputMethodKit 开发包已构建，使用 librime，包含四类领域词和本机选词记忆。试打版 0.1.6 支持[自训整句模型](../flytype/general/README.md)、[多行候选](results/expanded.png)、光标前文、原生预编辑和扩展区单字选择，见[覆盖检查](results/ime.txt)。下文为早期独立的模型与命令行实验。

## 在本机试用

从本目录运行。上屏前文放在第一个参数，当前一个完整音节的小鹤双拼码放在第二个参数。

```sh
./run.sh 如 go
./run.sh 通 go
./run.sh 用引号包 go
./run.sh 我们可以尝 ui
./run.sh
```

最后一行会跑 Swift 和 NumPy 的首选一致性检查。首次编译使用 Xcode 命令行工具与 Accelerate，权重在 models/live/。训练词表很小，未见的字无法选出。运行不读其他应用。

本地完整复现用 `./reproduce.sh`。依赖见 requirements.txt，可用 PYTHON 指定解释器。本机已验证的路径为 `PYTHON=/Users/xingji/.venvs/base/bin/python3 ./reproduce.sh`。脚本会更新实验生成的权重和结果，复用本地语料与预训练权重，不联网。只看四组语义示例用 `python3 src/demo.py`。原始记录在 results/，复跑记录以 replay- 开头。

## 已经训练和验证的部分

| 实验 | 数据和方法 | 读数及边界 |
|---|---|---|
| 中文同码选字 | NumPy 随机初始化，159,456 参数，交叉熵和 Adam。29,640 个训练位置，8 轮中按开发集选最好的一轮 | 在 15,348 个测试位置，词频 59.78%，前 8 个音节码加当前码 76.56%，前 8 个已知汉字加当前码 78.54%。完整上屏前文为真值，未模拟连续错选 |
| 已有更多按键 | 同一架构允许多看最多 3 个实际后续双拼音节 | 已知前文时 87.57%。仅适用于用户已经继续输入的情况 |
| 双拼和英文边界 | 结构化平均感知机，英文词表与合法双拼约束 | 7 篇复核文章，450 个混合片段，1,804 个全中文片段。加入 JS 词表后混合片段切分全对 67.78%，全中文误切 24 个。排除和训练中文撞码的额外词后为 68.00% 和 9 个。硬排除也会挡住真正的 keys |
| 近期词记忆 | 按文章重置，每条预测后以 25% 概率提供各英文片段的正确文本，30 次模拟 | 上述 68.00% 到 78.33%。这是理想无噪声反馈，仅说明值得验证 |
| 语义 | 第三方 BypBERT 冻结，64 条手写样本训练线性分类层，并对比每组同码的平均分差校准 | 4 组固定冲突，常规 32 例，原模型、线性层、按组校准分别 16、28、32 例正确。另 32 个压力例分别 16、20、25 例。候选及边界已知，例子由同一人构造，不能估算真实混输准确率 |

纯中文从训练文章中按码建立候选。复核集共 17,342 字，排除 312 个正确字未召回位置和 1,682 个只有一个候选的位置后得到 15,348。测试文档与训练、开发文档分离，按键串精确去重，仍同属 MDN，不能推及聊天、长句或日常输入。多音字靠词组转音和少量例外，保留错标风险。分词、标点、大小写、实际停顿、错键和用户行为均需另测。

### 延迟怎么读

本机 Apple M4 Pro，24 GiB。models/live/ 的 8 个汉字各嵌入 32 维，当前键码与 3 个空位各 32 维。拼成 384 维输入，经过 96 维 tanh，与同码候选向量点积，加上对数词频。Swift 只测预先编码到排序的耗时，15,348 个位置首选与 NumPy 全部一致。此处不包含 IMK、绘图和输入事件。

34.76 MB 预训练参照用 NumPy、Accelerate、FP32、近似 GELU，4 层 256 维。给同一上下文的两个遮盖位置一次性打分，按候选取相应输出向量，16 个等长候选共享计算。首轮 32 token 连续 300 次 P95 为 1.15 ms，间隔 100 ms 的 240 次 P95 为 3.795 ms。后者改变前文但候选固定。8 条 32 token 输入组成同一批的 P95 为 5.77 ms。没有测试 Core ML 和 ANE，也没测真实打字到显示。复跑有波动，见 results/semantic.txt、paced.txt 及 replay 文件。

## 文件和来源

- src/prepare.py 生成逐字符对齐的双拼合成数据，含 14 项回归检查。参考 [Rime 小鹤双拼](https://github.com/rime/rime-double-pinyin/blob/master/double_pinyin_flypy.schema.yaml)，明确指定昂 ah、嗯 en、鞥 eg。无辅码。
- src/train_native.py、live.py、export.py 和 Rank.swift 依次实现训练、无后续键的版本、导出及原生推理。models/native.npz 是允许后续按键版，models/live/ 供 Swift 使用。
- src/experiment.py、variants.py、check.py、risk.py 负责中英切分和记忆实验。data/js-words.txt 从 Node 内建对象与关键词生成。src/semantic.py、adapt.py、demo.py、stress.py、paced.py 分别对应语义推理、适配、示例、压力测试与间歇测速。
- data/corpus 和 data/confirm 来自 Mozilla 贡献者的 [MDN 中文文档](https://github.com/mdn/translated-content)，15 篇训练、5 篇开发、7 篇复核。逐篇来源与 SHA-256 见 data/manifest.tsv 和 data/confirm.tsv。原文和摘出的合成键串数据按 [MDN 署名与版权说明](https://developer.mozilla.org/zh-CN/docs/MDN/Writing_guidelines/Attrib_copyright_license) 保留原许可，文档除另有说明外采用 [CC BY-SA 2.5 或更高](https://creativecommons.org/licenses/by-sa/2.5/)。处理包括去除代码块、切片、统一大小写、转码、去重。
- models/semantic 里的 [eebyp/BypBERT-tiny-zh-v1](https://huggingface.co/eebyp/BypBERT-tiny-zh-v1) 为外部预训练参照。原始权重、配置、分词表未修改，许可见 LICENSE.APACHE。mixed-head.npy 是本实验训练的轻量分类层。
- 大体积数据、权重和本机程序由本目录的 .gitignore 排除，仅存在于本地。未安装输入法，未改动编辑器配置。

下一版的候选图、网络结构、数据策略和两档延迟预算见 [DESIGN.md](DESIGN.md)。

## 早期外壳模块验证（独立原型）

运行 `./shell-test.sh` 可测试会话逻辑并生成 [三款候选条预览](results/skins.png)。需要 Xcode 命令行工具，无需安装输入法。shell/Engine.swift 定义候选来源、排序接口、会话和视图。基础候选读取 data/base.json，仅覆盖本次训练语料的单音节并保留原始输入。shell/main.swift 测试切换视图、选中锁定、过期结果丢弃和模拟提交。shell/Preview.swift 用相同的五个示例词演示样式，shell/Strip.swift 用 Core Graphics 与 Core Text 绘图，当前固定宽度。

产品代码现已移至 app/，与 shell/ 下的单音节模块实验分开。
