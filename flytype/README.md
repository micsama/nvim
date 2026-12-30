# 小鹤前文 0.2.12

macOS 上的小鹤双拼输入法。输入、候选排序和个人词库都在本机运行。当前使用 **现代中文 + 半码 + 常用词 + 成语诗文**（`lattice-modern-mean-pairs-common-phrases`），支持整句连打、末字只打首键、选定前半句后继续转换。

[安装与更新](#安装与更新) · [选词与按键](#选词与按键) · [个人词库与日志](#个人词库与日志) · [错例排查](BADCASE.md) · [训练与评测](general/README.md) · [下一步与验收](TASKS.md)

## 目录与入口

从仓库根目录执行 `cd flytype`。输入法、训练和错例排查共用这个目录，以下命令都从这里运行。

| 目录 | 内容 |
|---|---|
| [app/](app/) | macOS 输入法、候选窗、试打窗口和安装器 |
| [cursor/](cursor/) | 原生解码、个人词库、日志和自检。训练和输入法共用[双拼码表](cursor/assets/readings.json)，只收 macOS 自带字体能显示的字，模型不认识的字按码表顺序列出，GB2312 字在前 |
| [general/](general/README.md) | [复训](general/README.md#教材版与半码增强)、[回放](general/README.md#本机输入回放)和[错例工具](BADCASE.md) |
| [data/](data/) 和 [checkpoints/](checkpoints/) | 语料来源、校验清单和两套基线权重。大语料留在本机 `data/corpus/` |
| `private/` | 本机模型、词表和 `private/typing-test/` 下的错例笔记 |
| `build/` 和 [results/](results/scale.md) | 本机构建和复测输出写入 `build/`，保留的评测报告和截图放在 `results/` |

## 安装与更新

需要 Apple Silicon、macOS 14 或更高版本、Xcode 命令行工具和 Python 3。**程序版本相同也可能搭配不同模型**，请以输入法菜单中显示的版本和模型名为准。

### 使用当前模型

先[准备环境](#准备环境)和[本地模型与词表](#在另一台-mac-复用当前模型)。构建通过后才会执行安装。

```sh
bash build-cursor.sh --modern --check && bash build/安装小鹤.command
```

- **首次安装**会将应用放在 `~/Library/Input Methods/Xiaohe.app`。从菜单栏选择「小鹤前文」，应看到「小鹤前文 0.2.12 · 现代中文 + 半码 + 常用词 + 成语诗文」。若菜单中没有，打开「系统设置 → 键盘 → 文字输入 → 编辑」，添加「小鹤」下的「小鹤前文」。
- **更新**时直接用同一条命令。小鹤正在使用时，安装器会自动切到已启用的系统「简体双拼」，退出旧进程，备份并替换程序，再切回小鹤。切换或退出失败时保留原安装。已在用其他输入源，或更新期间改选了其他输入源，安装器会保留该选择。
- 内容相同且已经启用时跳过安装。换版的备份在 `~/Library/Application Support/FlypyLab/previous.*/old.bundle`，具体路径见安装输出。

### 只有 Git 仓库时

仓库自带 `cursor-v2` 基线权重。当前模型的权重和词表单独保存在本地，单靠 `git pull` 无法取得。可先构建基线，切到 ABC 后打开[独立试打窗口](results/cursor-trial.png)。

```sh
bash build-cursor.sh --check && open build/小鹤前文试打.app
```

两种构建共用 `build/FlyCursor.app` 和同一个系统输入源。安装脚本使用上一次成功生成的应用。要装当前模型，请用上面的 `--modern` 命令重新构建并安装。

## 选词与按键

**整句和半码**　可以一次打完很长的句子再上屏，单次约 240 字以内都能转换。最后一个字可以只打首键，例如 `wom` 可以对应「我们」「我妈」「我妹」等。光标左侧的文字和本次已经选好的字共同构成前文，最多取末尾八个连续的已知汉字。

**先选确定的部分**　整句排第一，后面给出可单选的前缀。候选从长到短排，单字之前最多三个多字候选，只放把握足够、又不与更长候选重复的。单字开始后不再出现更长的候选，全部摊开供逐字选。原始字母不占候选位，按回车即可上屏。比如在「这些」后输入 `dsxihcwuhjyi`，选「东西」只消耗 `dsxi`，再按「这些东西」的前文转换 `hcwuhjyi`。直接按空格仍确认高亮项。

**展开逐字选**　自绘候选窗按词的实际宽度逐行排版，每行最多 9 项，同时最多显示 5 行。选字或选前缀后还有按键待转换，窗口保持展开，高亮回到新列表的第一项。下图是 `dnduvingti` 的试打结果，另见[连续选两字后](results/expanded-after-picks.png)。

![长词完整显示，数字对应高亮行](results/expanded-words.png)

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

输入法菜单只留忘记最近学习的词、记录开关和「设置…」，其余都在设置页调整。颜色和深浅默认跟随应用图标，无需逐个应用设置。颜色取图标主色，黑白图标用石墨色。图标以黑色为主时用深色，否则按输入框的文字颜色判断，判断不了时跟随系统。关闭跟随后可自选颜色和深浅，对所有应用生效。材质可选液态玻璃、柔光玻璃（两者需 macOS 26 起，后者更不透明、更易读）、磨砂和纯色。「文字清晰」调节字后的垫底和柔边，深浅判断不准时也能看清。设置页还可调颜色、饱和度、底色浓度、渐变、不透明度和颗粒，拖动时候选窗实时变化，试打和正式输入法共用一份设置。系统开启「减弱动态效果」或「降低透明度」时，分别关闭动画和改用纯色。

未组字时 Tab 交给当前应用。中英文切换由 macOS 的 [Caps Lock 设置](https://support.apple.com/zh-cn/guide/chinese-input-method/cim119a8d473/mac)控制。

安装兼容的 Nerd Font 后，完整输入 `git`、`nvim` 等名称可按 2 选图标。支持的名称见 [Symbols.swift](app/Symbols.swift)，目标编辑器也需要兼容字体。

## 个人词库与日志

两个开关默认开启，互相独立。关闭后已有文件仍保留。以下路径都相对于 `~/Library/Application Support/FlypyLab/`，内容以明文保存在本机。

| 设置页开关 | 作用 | 文件 |
|---|---|---|
| 本机个人词库与主动选词学习 | 记住主动选择，为下次同码输入加分。关闭后暂停学习和加分 | `Personal/terms.json` |
| 记录本机选词和前文 | 保存中文上屏时的前文、按键、候选、分数、选择和退格信息 | `Feedback/ime.jsonl` |

要教会小鹤一个名字或术语，在**同一次组字**里打完双拼，再点选整词、按数字选词，或逐字选完。移动到其他候选后确认也算主动选择。学习范围为 2–12 个汉字。重复选择会增加权重，加分随时间减弱，选一次不保证排第一。

- **英文词**　用回车上屏的字母会记进同一个词库，下次剩余按键与它完全相同时成为候选，不分大小写匹配，按记住的写法上屏。按键能读成中文时，它排在中文首选之后，读不成时排第一。切换窗口或输入源时自动上屏的字母不学。
- 直接空格或标点接受首选不加分。只主动选了前缀、后半段直接空格时，只学前缀。分开上屏的文字不会自动拼成词。
- 上屏后两秒内紧接着退格可撤销本次学习，也可在菜单里点「忘记最近学习的……」。个人词库只保存按键、文字、权重和更新时间。
- 独立试打和离线回放不读取系统个人词库。试打和混输对照分别写入 `Feedback/trial.jsonl` 和 `Feedback/comparison.jsonl`，各有记录开关。
- 系统开启安全输入时小鹤放行按键。取消组字、回车提交的原文不会写入选词日志，回车提交的字母只进个人词库。日志可能包含当前应用里的前文，未经脱敏，不会自动上传或训练。可从菜单打开日志目录，或查看[本机输入回放](general/README.md#本机输入回放)。

## 输入源排查

运行 `build/Register --diagnose` 只读检查安装和注册状态。`installed=1` 表示安装存在。父输入法和 `.Shuangpin` 模式都应有 `registered=1 enabled=1`。子模式还需 `selectable=1`，正使用小鹤时应为 `selected=1`。`current` 显示实际选中的输入源。

若只能看见拼音、仍能用空格上屏，先结束组字并切到其他输入源。在「活动监视器」中退出小鹤的 `FlyCursor` 进程，再从菜单切回「小鹤前文」，让 macOS 重新启动它。输入 `nihc`，确认按空格前能看见候选窗。

## 模型与训练

`cursor-modern` 是在教材版上用现代中文增量续训的主模型。它根据双拼和已确定的汉字给每个位置打分，`lattice-half` 再考虑相邻字搭配。公开词句和本机个人词库提供额外候选与加分。使用 `--phrases` 仍可构建教材版作为对照。详见[训练与解码](general/README.md#训练与解码)和[模型对照结果](results/scale.md)。

### 准备环境

在 Apple Silicon Mac 上安装 Xcode 命令行工具和 Python 3.12。在 `flytype/` 下创建本机训练环境。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 在另一台 Mac 复用当前模型

Git 中的 `checkpoints/` 只带 `social-v1` 和 `cursor-v2`。要复用现有的现代中文版和词表，在两台机器上使用相同版本的源码，将下列文件按相对路径单独复制到新机的 `flytype/`。无需复制整个 `private/`、虚拟环境或大型语料。

| 用途 | 相对于 `flytype/` 的文件 |
|---|---|
| 主模型 | `private/cursor-modern-mean-pairs/config.json`、`private/cursor-modern-mean-pairs/encoder.safetensors` |
| 对照字表 | `private/cursor-balanced/config.json`，用于检查解码器和主模型兼容性 |
| 联合解码器 | `private/lattice-half/config.json`、`private/lattice-half/edges.npz` |
| 公开词句 | `private/scale-data/phrase-prior.tsv` |
| 常用词 | `private/scale-data/common-words.txt` |
| 随包许可 | `data/corpus/sources/THUOCL/THUOCL-LICENSE`、`data/corpus/sources/idiom/idiom-LICENSE`、`data/corpus/sources/poetry/poetry-LICENSE`、`data/corpus/sources/jieba/jieba-LICENSE` |

然后按[当前模型安装说明](#使用当前模型)执行。仅有上述文件时，`--check` 会执行原生自检。要再跑 9,384 条公开输入的逐例对照，需同时准备 `data/corpus/lccc/test.tsv` 和 `data/corpus/tatoeba/aligned.tsv`。前一个文件存在时，构建脚本会自动尝试公开回放。

## 数据与用途

| 数据 | 用途 |
|---|---|
| [基础来源](data/sources.tsv)、[扩展来源](data/catalog.tsv)、[下载清单](data/downloads.tsv)、[教材](data/books.tsv) | 记录语料出处、版本和许可。原文快照留在 `data/corpus/` |
| [教材版快照](data/training-books.sha256) | 核对主模型和解码器训练用的 8 个文件 |
| [现代中文增量](data/training-modern.sha256) | [公开对话和技术语料续训](general/README.md#现代中文增量)，另用[本机选词验证集](general/README.md#固定日常输入与主动选词)评测 |
| [扩容快照](data/training-scale.sha256) | 核对精选词句、词典、诗文与教材分块 |
| [旧版快照](data/training.sha256) | 用于早期混输与[社区实验](results/community.md)。其中 `more.tsv` 和 `balanced.tsv` 与教材版不同 |
| `private/typing-test/` | 本机输入观测、人工标注和回放。默认空格上屏不作正确答案 |

LCCC 使用[微博对话语料](https://github.com/thu-coai/CDial-GPT)的固定分片，见[划分与摘要](results/social-data.json)。[Tatoeba 普通话例句](https://tatoeba.org/zh-cn/downloads)转简体后切句、转码，见[作者与署名](general/contributors.txt)（CC BY 2.0 FR）。MDN 中文 JavaScript 文档按路径划分，保留[来源与许可](data/sources.tsv)。原始语料、个人日志、训练副本与本地实验权重均不提交。

## 可选的个人语料箱

已有输入法构建产物、`data/corpus/tatoeba/aligned.tsv` 和 `data/corpus/lccc/social.tsv` 时可运行以下命令。应用图标取自输入法，两个语料文件用于排除留出键串。

```sh
bash general/build-inbox.sh
python -m general.check_inbox
open 小鹤语料箱.app
```

粘贴后按 ⌘ Return，或将 UTF-8 的 TXT、Markdown 文件放进 `private/投放/`。窗口打开时会自动整理，也可以运行 `python -m general.inbox`。原文留在本机，切句、注音、转双拼和去重后的副本写入 `private/examples.jsonl`。

语料箱只处理主动投放的材料。`python -m general.train --personal` 用其中的纯中文片段和基础训练数据生成单独的 `private/personal-v1`，不会替换系统输入法。本机日常选词学习由[个人词库](#个人词库与日志)负责。
