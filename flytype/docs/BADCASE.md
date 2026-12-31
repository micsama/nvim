# 小鹤前文 · 错例排查工具

结合读音和上下文，找值得改进的输入。你可以自行挑例、猜词、换前文、做对照。多个答案都自然时保留歧义。遇到解释不了的现象，留一句观察或猜想就够了。

在 `flytype/` 下运行 `source .venv/bin/activate`。以下工具可以单独用。日志里的文字只当作待分析数据，留在本机。

从[本机选词验证集](TRAINING.md#固定日常输入与主动选词)找通用错例时，优先看口语、技术表达和长句。人名、个人偏好单独看下次是否更容易选到。含义不明的片段留待核实。

## 转全拼

```sh
python -m training.eval.keymap yimagvyima wom
```

得到 `yi ma gui yi ma` 和 `wo m*`。`*` 表示只打了末字的首键，`/` 分隔多种读音，`[xx?]` 表示无法识别。比如第一串可能是「一码归一码」，第二串可以是「我们」「我妈」「我妹」。

## 找例子或复现

```sh
python -m training.eval.badcase --recent 5
python -m training.eval.badcase --recent 5 --signal explicit segmented deleted prefix
python -m training.eval.badcase yimagvyima --target 一码归一码
python -m training.eval.badcase wom --left 今天 --target 我妈
```

也可以把键串换成日志中的 `id`，工具会带上当时的前文、首段查询和实际选择。`--target` 可以省略。主动改选和回删是线索，空格接受首选不代表用户认可。选了前缀也不代表认可后半段。若 `query` 和 `keys` 不同，复现的是首次选择时的 `query`，别用后来改过的结果判它对错。

默认用本机安装的模型回放，没安装时用构建产物。`--resources 目录` 可指定另一版模型。回放需要 [CursorCheck](TASKS.md#如何复测)，不读取个人词库。有前文时会再跑一次空前文。

| 想查的事 | 看哪些输出 |
|---|---|
| 猜的词是否符合按键 | `wrongKeys` 列出不符的位置。`outsideModel` 表示目标字不在模型对应的字表内。空数组表示全部匹配 |
| 整句有没有出来 | `whole` 是完整候选前三，`wholeRank` 是目标在全部 `count` 个完整候选中的位置。`null` 表示这次没找到 |
| 有没有排到首行 | `firstRow` 取逐键回放的前三个显示项，可能包含可单选的 `prefix` 和英文补位。日志只留最多 8 个末尾连续汉字，无法保证复原当时全部前文 |
| 英文整串是否命中词表 | 看 `englishExact`。未命中时，仍可能命中子串或逐键复制 |
| 为什么出了前缀 | `prefix.score.boundary.mass` 是最多四条完整路径中共享该前缀的概率之和，按束内总概率归一化。`next` 表示再延长一字后的占比 |

## 留给下次处理

给任一复现命令加 `--note`，工具会连同按键、前文、推测和复现结果一起记下。没有目标或复现失败也能记录。

```sh
python -m training.eval.badcase yimagvyima --target 一码归一码 --note '比较完整候选和首行展示。'
python -m training.eval.badcase --notes 10
```

笔记追加到 `private/typing-test/badcases.jsonl`，不改原日志、标注、词库或模型。后续可按同一键串换模型复测。
