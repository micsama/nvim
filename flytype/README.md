# 小鹤前文 0.3.0

macOS 上的小鹤双拼输入法。输入、候选排序和个人词库都在本机运行。默认构建使用 **乙 · 中英联合模型**（`transduce-phrases-lccc-qat`，INT4），支持整句连打、末字只打首键、选定前半句后继续转换。

> 2027-01-01 在 RTX 5070 上完成 [W2 复训和 M1 Pro 回放](docs/results/w2-cuda.md)。已有 W2 权重时直接运行 `bash scripts/build.sh --w2`。换电脑请先看[复用当前模型](#在另一台-mac-复用当前模型)或[复训步骤](docs/RETRAIN.md)。[下一步实验](docs/W2-NEXT.md)

在 M1 Pro 上可以打开[三个独立试打窗口](#独立试打)。先试原 W2 的前缀展示，再对比整词和中英切换。三个窗口都使用[按文字前缀复用的缓存](docs/results/w2-context-words.md#让同一个文字前缀只占一个缓存位置)，不替换正在使用的输入法。

[版本简史](docs/VERSIONS.md) · [安装与更新](#安装与更新) · [选词与按键](#选词与按键) · [个人词库与日志](#个人词库与日志) · [错例排查](docs/BADCASE.md) · [复训](docs/RETRAIN.md) · [下一步与验收](docs/TASKS.md) · [全部文档](docs/README.md)

## 目录与入口

从仓库根目录执行 `cd flytype`。输入法、训练和错例排查共用这个目录，以下命令都从这里运行。

| 目录 | 内容 |
|---|---|
| [ime/](ime) | 输入法本体。`engine/` 是原生解码、个人词库和日志，`app/` 是候选窗、设置和安装器，`assets/` 是[双拼码表](ime/assets/readings.json)和随包许可 |
| [training/](training) | Python 训练包。`corpus/` 下载和处理语料、生成评测集，`model/` 是联合模型、训练、量化和导出，`eval/` 是回放、评测和[错例工具](docs/BADCASE.md) |
| [debug/](debug) | 自检 `Check.swift`、逐键计时 `Profile.swift`、操作次数回放 `Effort.swift`、系统输入源测速 `SwitchCheck.m`、试打窗口 |
| [scripts/](scripts) | 构建 `build.sh`、复训 `retrain.sh`、原生与 PyTorch 对照 `check-model.sh`、计时 `profile.sh`、语料箱 |
| [data/](data) | 语料来源、校验清单和许可署名。大语料留在本机 `data/corpus/` |
| [docs/](docs/README.md) | 版本、方向、实验报告 |
| `private/`、`checkpoints/`、`build/` | 本机模型、词表、评测快照和构建产物，不入库 |

训练模块从 `flytype/` 运行，例如 `python -m training.model.train_joint_mlx`。2026-12-31 重组目录时删掉了甲和早期实验的代码，需要时看 Git 标签 `flytype/pre-restructure`。

## 安装与更新

需要 Apple Silicon、macOS 14 或更高版本、Xcode 命令行工具和 Python 3。**程序版本相同也可能搭配不同模型**，请以输入法菜单中显示的版本和模型名为准。

### 使用当前模型

先[准备环境](#准备环境)和[本地模型与词表](#在另一台-mac-复用当前模型)。使用本轮 W2 时执行以下命令，构建和自检通过后才安装。

```sh
bash scripts/build.sh --w2 && bash build/安装小鹤.command
```

已有旧的 MLX 联合版权重并希望继续用它时，把 `--w2` 改成 `--check`。

- **首次安装**会将应用放在 `~/Library/Input Methods/Xiaohe.app`。从菜单栏选择「小鹤前文」，应看到「小鹤前文 0.3.0 · 乙 · 中英联合模型」。若菜单中没有，打开「系统设置 → 键盘 → 文字输入 → 编辑」，添加「小鹤」下的「小鹤前文」。
- **更新**时直接用同一条命令。小鹤正在使用时，安装器会自动切到已启用的系统「简体双拼」，退出旧进程，替换程序，再切回小鹤。切换或退出失败时保留原安装。已在用其他输入源，或更新期间改选了其他输入源，安装器会保留该选择。
- 内容相同且已经启用时跳过安装。替换成功后删除被替换的程序。

### 独立试打

**只换前缀展示**可以直接使用[现有 W2 资源](#在另一台-mac-复用当前模型)。试打窗口里切到 ABC。打一整串按键，首选后半句不合适时，可以用数字先选正确的前半句。模型、公共词表和英文提示与系统 W2 相同。窗口使用空的临时个人词表，系统个人记录不参与比较。

```sh
bash scripts/build.sh --prefix-trial
open "build/小鹤前缀试打.app"
```

**W2 整词试打版**在 Mac 上接着训练了前文、整词和中英切换。用[独立资源包](#整词试打资源包)或[在 Mac 上复训](docs/RETRAIN.md#在-mac-上复训整词试打版)后执行以下命令。切到 ABC，在试打窗口里输入。空格选整句，数字也可以只选前半句。个人词退出即清空，窗口不记录输入日志，也不会替换系统输入法。测量结果见[整词试打报告](docs/results/w2-context-words.md)。

```sh
bash scripts/build.sh --word-trial
open "build/小鹤 W2 整词试打.app"
```

**W2 迁移试打版**适合对比英文已经上屏后继续输入中文或英文的情况。它把切换训练产生的权重变化迁回原 W2，使用同一套整词层、前缀策略和试打程序。单独输入英文时，整词试打版的首选更好。详见[上屏后的对照](docs/results/w2-context-words.md#英文已经上屏以后)。使用下方迁移版资源包或[训练后迁移](docs/RETRAIN.md#在-mac-上复训整词试打版)。

```sh
bash scripts/build.sh --transfer-trial
open "build/小鹤 W2 迁移试打.app"
```

**W2 试打版**在相同的 INT4 模型上测试文字前缀缓存和英文组合词。使用下方跨机包或按[实验记录](docs/results/w2-mac.md)准备词频，执行以下命令。窗口内切到 ABC 输入，个人词只在本次试打中生效，退出后清空。不会注册或切换系统输入法。

```sh
bash scripts/build.sh --w2-trial
open "build/小鹤 W2 试打.app"
```

**INT4 试打版**采用扩大预训练的联合模型，支持句内中文公共词和个人词。准备好本地权重后运行 `bash scripts/build.sh --int4-trial`，打开 `build/小鹤 INT4 试打.app`，切到 ABC 输入。试打使用临时词库，不更改已安装输入法。[复训和同步](docs/RETRAIN.md) · [量化实测](docs/results/int4.md)

常规构建还生成 `build/小鹤前文试打.app`，使用相同的原生引擎和模型资源。使用 ABC 输入源时打开这个窗口即可试打。

## 选词与按键

**整句和半码**　前文和本次已经选好的字共同构成输入条件，最多读 32 个字符，遇到空格或标点停下。整串键与未上屏的文字历史共同决定接下来输出汉字还是复制字母。汉字通常消耗两键，末字允许只打首键。超过 48 键的输入按输出边界分段，保留后续按键重叠区。

**零声母**　支持 `ai/ad`、`an/aj`、`ao/ac`、`ei/ew`、`en/ef` 和 `ou/oz`。个人中文词共享读音，回车保留输入的原始字母。

**先选确定的部分**　空格确认高亮项。首选是完整转换，候选窗还提供按完整路径一致性选取的前缀和首字。选择前缀时只消耗对应的键。首行放不下第二个长句时，会优先在余下空间显示能放下的前缀和单字，长句仍可翻行选择。呈现顺序与完整候选前三可能不同。

**词表**　英文拼写表提供覆盖每个键的最长匹配、相对位置、长度、对数词频和首尾标记。当前整串命中英文词、中文首选时，英文紧随其后。汉字按双拼读音表选择，表外生僻字仍可以从展开列表查找。本机 INT4 版在逐字解码时同时使用公共中文词条和个人词，未使用甲版独立的成语诗文加分。

**展开逐字选**　自绘候选窗按词的实际宽度逐行排版，每行最多 9 项，同时最多显示 5 行。选字或选前缀后还有按键待转换，窗口保持展开，高亮回到新列表的第一项。

| 组字时按键 | 操作 |
|---|---|
| 空格 | 确认高亮项 |
| 1–9 或鼠标 | 数字选高亮行中对应的项，鼠标可点任意可见项 |
| Tab、`=` / Shift + Tab、`-` | 展开并下移一行 / 上移一行，回到首行时收起 |
| ← → / ↑ ↓ | 前后逐项移动，可跨行 / 上下逐行移动 |
| Page Up / Page Down | 展开后按页移动 |
| 退格 | 已分段选字时恢复整串按键，否则删掉末键 |
| Esc | 展开时先收起，收起时取消组字 |
| 回车 | 提交已选汉字和剩余原始按键，保留英文大小写。剩余按键是 2–24 个字母时，[记为英文词](#个人词库与日志) |

输入法菜单只留忘记最近学习的词、记录开关和「设置…」，其余都在设置页调整。颜色和深浅默认跟随应用图标，无需逐个应用设置。颜色取图标主色，黑白图标用石墨色。图标以黑色为主时用深色，否则按输入框的文字颜色判断，判断不了时跟随系统。外观设置只有三组，试打和正式输入法共用，改动实时生效。系统开启「减弱动态效果」或「降低透明度」时，分别关闭动画和改用纯色。

- **颜色**：跟随应用、白、黑，加一个「浓淡」滑块。候选窗从左到右带一点淡淡的主题色，也由它控制。
- **质感**：液态玻璃、柔光玻璃（两者需 macOS 26 起，后者更不透明、更易读）、磨砂、纯色选一种，再用「通透」和「颗粒」两个滑块调。颗粒可叠在任意一种上，拉到最左就是没有。纯色不分通透。
- **动效**：安静、灵动（默认）、Q 弹。三组都不在每次按键时动候选窗，文字只淡入和轻微归位。「挂件」是窗口尾部的小贴纸，会跟着打字轻弹，默认不显示，选「安静」时不动。

其余参数统一调好，写在 [Look.swift](ime/app/Look.swift) 和 [Motion.swift](ime/app/Motion.swift)。设计取舍和踩过的坑见[候选窗界面](docs/UI.md)。

未组字时 Tab 交给当前应用。中英文切换由 macOS 的 [Caps Lock 设置](https://support.apple.com/zh-cn/guide/chinese-input-method/cim119a8d473/mac)控制。

安装兼容的 Nerd Font 后，完整输入 `git`、`nvim` 等名称可按 2 选图标。支持的名称见 [Symbols.swift](ime/engine/Symbols.swift)，目标编辑器也需要兼容字体。

## 个人词库与日志

两个开关默认开启，互相独立。关闭后已有文件仍保留。以下路径都相对于 `~/Library/Application Support/FlypyLab/`，内容以明文保存在本机。

| 设置页开关 | 作用 | 文件 |
|---|---|---|
| 本机个人词库与主动选词学习 | 记住主动选择，为下次同码输入加分。关闭后暂停学习和加分 | `Personal/terms.json` |
| 记录本机选词和前文 | 保存中文上屏时的前文、按键、候选、分数、选择和退格信息 | `Feedback/ime.jsonl` |

要教会小鹤一个名字或术语，在**同一次组字**里打完双拼，再点选整词、按数字选词，或逐字选完。移动到其他候选后确认也算主动选择。学习范围为 2–12 个汉字。重复选择会增加权重，加分随时间减弱，选一次不保证排第一。

- **英文词**　用回车上屏的字母会记进同一个词库，下次剩余按键与它完全相同时成为候选，不分大小写匹配，按记住的写法上屏。模型首选英文时使用记住的写法，中文排第一时英文放在第二位。切换窗口或输入源时自动上屏的字母不学。
- 直接空格或标点接受首选不加分。只主动选了前缀、后半段直接空格时，只学前缀。分开上屏的文字不会自动拼成词。
- 上屏后两秒内紧接着退格可撤销本次学习，也可在菜单里点「忘记最近学习的……」。个人词库只保存按键、文字、权重和更新时间。
- 独立试打和离线回放不读取系统个人词库。前缀、整词、迁移等带临时个人词的试打窗口不记录输入。带「记录选词和前文」开关的普通试打窗口开启记录后写入 `Feedback/trial.jsonl`。
- 系统开启安全输入时小鹤放行按键。取消组字、回车提交的原文不会写入选词日志，回车提交的字母只进个人词库。日志可能包含当前应用里的前文，未经脱敏，不会自动上传或训练。可从菜单打开日志目录，或查看[本机输入回放](docs/TRAINING.md#本机输入回放)。

## 输入源排查

运行 `build/Register --diagnose` 只读检查安装和注册状态。`installed=1` 表示安装存在。父输入法和 `.Shuangpin` 模式都应有 `registered=1 enabled=1`。子模式还需 `selectable=1`，正使用小鹤时应为 `selected=1`。`current` 显示实际选中的输入源。

若只能看见拼音、仍能用空格上屏，先结束组字并切到其他输入源。在「活动监视器」中退出小鹤的 `FlyCursor` 进程，再从菜单切回「小鹤前文」，让 macOS 重新启动它。输入 `nihc`，确认按空格前能看见候选窗。

## 模型与训练

本机权重使用 Apple Silicon 和 MLX 训练。跨机版本使用 Linux / WSL 和 PyTorch CUDA，详见[两套训练流程](docs/RETRAIN.md)。Mac 构建用 NumPy 和 safetensors 导出权重，输入法用 Swift、C 和 Accelerate 直接运行，不依赖 Python 服务。甲时期的训练与离线对照已存档，见[训练与评测](docs/TRAINING.md)。

### 准备环境

在 Apple Silicon Mac 上安装 Xcode 命令行工具和 Python 3.12。在 `flytype/` 下创建本机训练环境。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 在另一台 Mac 复用当前模型

使用相同版本的源码，将下列文件按相对路径单独复制到新机的 `flytype/`。不需要复制个人词库、日志或整套训练语料。

| 用途 | 相对于 `flytype/` 的文件 |
|---|---|
| W2 权重 | `private/key-actions/runs/w2/transduce-phrases-w2-cuda-qat/model.safetensors` |
| 公共中文词条 | `private/key-actions/joint-lexicon/public.tsv` |
| 动作表及词表 | `private/key-actions/table.json`、`private/key-actions/hints.json` |
| 随包许可 | `data/corpus/sources/THUOCL/THUOCL-LICENSE`、`data/corpus/sources/jieba/jieba-LICENSE` |
| 仅 W2 试打需要的英文词频 | `private/identifier-parts/counts.json` |

在 `mini.nvim` 上执行 `git pull --ff-only origin mini.nvim`，再进入 `flytype/`。Git 只带源码和清单。原版 [W2 清单](data/w2-mac.sha256)含六个文件，[独立试打清单](data/w2-trial.sha256)另加一个。已有自己的训练结果时使用对应权重和词表，跳过原版文件校验。

```sh
# 原 Mac 打包。只需要系统版时可省去第二份清单。
mkdir -p build
cut -c67- data/w2-mac.sha256 data/w2-trial.sha256 | COPYFILE_DISABLE=1 tar -czf build/w2-mac.tar.gz -T -
# 把包单独传到新 Mac 的下载目录。在新机准备好 .venv 后，从 flytype/ 执行
tar -xzf ~/Downloads/w2-mac.tar.gz
shasum -a 256 -c data/w2-mac.sha256
shasum -a 256 -c data/w2-trial.sha256  # 仅独立试打需要
# 只试打时到此为止，执行上方的 --w2-trial。安装系统版才执行下面两行。
bash scripts/build.sh --w2 && bash build/安装小鹤.command
"$HOME/Library/Input Methods/Xiaohe.app/Contents/MacOS/FlyCursor" --check
```

最后一行应显示 `transduce-phrases-w2-cuda-qat`。默认 MLX 构建的模型放在 `private/key-actions/transduce-phrases-lccc-qat/model.safetensors`，用[旧版安装选项](#使用当前模型)。

### 整词试打资源包

只想试打时，按需将已构建的应用打包，传给另一台 Apple Silicon Mac。解压后打开独立窗口。应用使用本机临时签名，未做公证。

```sh
.venv/bin/python -m zipfile -c build/w2-prefix-trial.zip "build/小鹤前缀试打.app"
.venv/bin/python -m zipfile -c build/w2-word-trial.zip "build/小鹤 W2 整词试打.app"
.venv/bin/python -m zipfile -c build/w2-transfer-trial.zip "build/小鹤 W2 迁移试打.app"
```

需要重建时，按[整词版清单](data/w2-words-mac.sha256)或[迁移版清单](data/w2-transfer-mac.sha256)传输对应资源包。每个包都含两份 safetensors、公共词表、动作表、英文提示和许可。原始语料和个人输入均不在包中。

```sh
# 已有模型的 Mac，在 flytype/ 下打包
variant=words  # 迁移版使用 transfer
cut -c67- "data/w2-$variant-mac.sha256" | COPYFILE_DISABLE=1 tar -czf "build/w2-$variant-mac.tar.gz" -T -

# 新 Mac 拉取同一版本源码，准备 Python 环境后进入 flytype/
variant=words  # 与资源包名称一致
tar -xzf "$HOME/Downloads/w2-$variant-mac.tar.gz"
shasum -a 256 -c "data/w2-$variant-mac.sha256"
```

校验后按[独立试打](#独立试打)中的命令构建并打开对应窗口。整词版用 `--word-trial`，迁移版用 `--transfer-trial`。

## 数据与用途

| 数据 | 用途 |
|---|---|
| [基础来源](data/sources.tsv)、[扩展来源](data/catalog.tsv)、[下载清单](data/downloads.tsv)、[教材](data/books.tsv) | 记录语料出处、版本和许可。原文快照留在 `data/corpus/` |
| [教材版快照](data/training-books.sha256) | 核对主模型和解码器训练用的 8 个文件 |
| [现代中文增量](data/training-modern.sha256) | [公开对话和技术语料续训](docs/TRAINING.md#现代中文增量)，另用[本机选词验证集](docs/TRAINING.md#固定日常输入与主动选词)评测 |
| [扩容快照](data/training-scale.sha256) | 核对精选词句、词典、诗文与教材分块 |
| [旧版快照](data/training.sha256) | 用于早期混输与[社区实验](docs/results/community.md)。其中 `more.tsv` 和 `balanced.tsv` 与教材版不同 |
| `private/typing-test/` | 本机输入观测、人工标注和回放。默认空格上屏不作正确答案 |

LCCC 使用[微博对话语料](https://github.com/thu-coai/CDial-GPT)的固定分片，见[划分与摘要](data/social-data.json)。[Tatoeba 普通话例句](https://tatoeba.org/zh-cn/downloads)转简体后切句、转码，见[作者与署名](data/contributors.txt)（CC BY 2.0 FR）。MDN 中文 JavaScript 文档按路径划分，保留[来源与许可](data/sources.tsv)。原始语料、个人日志、训练副本与本地实验权重均不提交。

## 可选的个人语料箱

已有输入法构建产物、`data/corpus/tatoeba/aligned.tsv` 和 `data/corpus/lccc/social.tsv` 时可运行以下命令。应用图标取自输入法，两个语料文件用于排除留出键串。

```sh
bash scripts/build-inbox.sh
python -m training.corpus.check_inbox
open build/小鹤语料箱.app
```

粘贴后按 ⌘ Return，或将 UTF-8 的 TXT、Markdown 文件放进 `private/投放/`。窗口打开时会自动整理，也可以运行 `python -m training.corpus.inbox`。原文留在本机，切句、注音、转双拼和去重后的副本写入 `private/examples.jsonl`。

语料箱只处理主动投放的材料，不会替换系统输入法。本机日常选词学习由[个人词库](#个人词库与日志)负责。
