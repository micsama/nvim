# 小鹤实验室

## 0.2.4 系统输入源与独立试打

组字时按 Tab 展开并下移，Shift + Tab 上移。系统版用 macOS 的 Caps Lock 切换输入源，切走时原样提交剩余字母。见[按键说明](../README.md#按键)。

[系统安装、前文日志和暂停方式](../README.md)。打开 [小鹤前文试打](../build/小鹤前文试打.app)，切到 ABC 键盘。在「如」或「通」后打 `go`，也可以试着在「我们明天」后打 `zdquba`。窗口用一个模型直接输出整句，支持尾部半音节和单字翻页。最多看同一行紧邻光标的 8 个已知汉字，遇到标点或未学过的字就停止。连续中文支持至多 24 个音节，未学过的音节仍能查单字。回车可提交原文，暂未接入自动混输、错键恢复和选词记忆。

在 flypy-lab 目录用 `bash build-cursor.sh --check` 构建并验证。使用仓库内的 cursor/assets/readings.json 和 [cursor-v2 权重](../../flytype/general/README.md)，无需启动 Rime。

## 0.1.6 对照版

打开 [小鹤试打](../build/小鹤试打.app)，切到 ABC 键盘。输入 `womfmktmzdquba` 试「我们明天再去吧」，或输入 `ifyu` 分别选「陈」「昱」，观察光标处的预编辑。试打版选词记忆只保留到退出。

| 按键 | 操作 |
|---|---|
| 空格、数字 1–9 | 确认高亮项，或选择当前行对应项 |
| =、− | 展开并移到下一行，或返回上一行 |
| 方向键、Page Up / Down | 移动高亮、整屏翻动 |
| Esc | 收起面板，再按取消输入 |
| 回车 | 提交原文，保留英文大小写 |

[候选窗](../results/expanded.png) · [架构与逐句结果](../docs/architecture.html) · [自训模型和数据](../../flytype/general/README.md)

### 一次输入怎样变成文字

Swift 外壳通过 ConversionEngine 调用引擎。Rime 用小鹤双拼提供基础候选、分段选择和单字翻页。social-v1 处理 4 至 24 字、读音可对齐的全码整句，5 字起可换首选。BypBERT 根据前文比较短候选和未完成的词尾。英文原文、领域词和明确选过的词参与排序。任意中英分段和错键恢复仍在实验中。

开始组字时向当前控件查询光标前最多 40 个 UTF-16 单元，使用同一行末尾最多 20 个字符。查不到时用本次会话记录。光标前文不上网、不写入选词文件。

[系统输入源](../build/FlypyLab.app) 是本机签名开发包，尚未安装。它默认用 IMKCandidates 显示单行，展开时用 AppKit 自绘。启用后，明确选过的 1 至 8 字词、双拼码、日期和确认次数存入本机明文文件 `~/Library/Application Support/FlypyLab/choices.json`，最多 512 条，90 天后失效。菜单可以暂停和清除。

### 构建和验证

在 flypy-lab 目录执行。需要 Xcode 命令行工具和装有 pypinyin 0.55.0 的 Python。首次运行 `./app/bootstrap.sh` 准备[依赖](NOTICE.txt)。模型文件位于 models/semantic 和 models/social，缺失时可用基础解码。

```sh
./build-ime.sh
./check-ime.sh build/小鹤试打.app/Contents/Resources/Rime
./build/小鹤试打.app/Contents/MacOS/FlypyLab --smoke
```

[引擎测试](../results/ime.txt)逐页核对 420 个键码和 41,851 个汉字。[窗口测试](../results/smoke.txt)覆盖预编辑、候选选择、翻页和整句提交。系统宿主和按键到显示的 P95 还需实测。
