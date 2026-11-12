# 终端内 $EDITOR 交给父 Neovim 打开

状态：已实现（2026-11-12）。用原生 `nvim --server` 替换 neovim-remote（`nvr`）。

## 效果

在 Neovim 的 `:terminal`（含 Floatty）里执行 `config nu`、`config env` 等需要编辑器的命令时，文件在**父 Neovim 的新标签页**打开，不会在终端里再套一层 nvim。不在 Neovim 里时直接启动 nvim。

## 原理

```text
:terminal 子进程继承 $NVIM（父 nvim 的 RPC socket）
          ↓
nushell 调 $env.EDITOR（config nu / config env 先看 buffer_editor，未设则用 EDITOR）
          ↓
nvim-edit：有 $NVIM → nvim --server $NVIM --remote-tab <绝对路径>
           无 $NVIM → exec nvim
```

## 落地位置（不在本仓库）

| 文件 | 内容 |
| --- | --- |
| `~/.config/nushell/scripts/nvim-edit` | 包装脚本（POSIX sh，可执行） |
| `~/.config/nushell/env.nu` | `$env.EDITOR = ($nu.default-config-dir \| path join scripts nvim-edit)` |
| `~/.gitconfig` | `core.editor = ~/.config/nushell/scripts/nvim-edit`（绝对路径） |

`nvim-edit`：

```sh
#!/bin/sh
[ -z "$NVIM" ] && exec nvim "$@"

for arg do
  shift
  case $arg in
    /* | -* | +*) set -- "$@" "$arg" ;;
    *) set -- "$@" "$PWD/$arg" ;;
  esac
done
exec nvim --server "$NVIM" --remote-tab "$@"
```

必须写成可执行脚本而非 nu `def`：`$EDITOR` 也会被 git 等外部程序调用，nu 自定义命令对它们不可见。

## 为什么要转绝对路径

原生 `--remote-tab` 按**服务端 nvim 的 cwd** 解析相对路径，不是客户端所在目录。本配置的 BufEnter 会 `tcd` 到项目根，终端 cwd 经常与之不同，不转换就会打开错误（甚至新建空）的文件。实测：服务端 cwd 为 `a/`，在 `b/` 执行 `--remote-tab x.txt` 打开的是 `a/x.txt`。`nvr` 自己会做这个转换，换成原生后由脚本负责。

`/`、`-`、`+` 开头的参数（绝对路径、选项、`+行号`）原样透传。

## 为什么弃用 nvr

- 原配置为 `["nvr" "-s" "--remote-tab"]`，只用到「开新标签页 + 无 server 时回退」，原生加十几行脚本即可覆盖
- nvr 2.5.1 长期未更新，依赖已弃用的 `pkg_resources`，setuptools 移除后会直接失效
- 少一个 Python 依赖（原通过 `uv tool` 安装，可 `uv tool uninstall neovim-remote` 卸载）

## 已知限制

**不阻塞**：脚本让父 nvim 打开文件后立即返回，与原 `nvr --remote-tab` 行为一致。

- `config nu` / `config env`：无影响
- 在终端里直接 `git commit` / `git rebase -i`：git 认为编辑已结束，读到空提交信息而 abort。平时用 lazygit 提交，影响不大

原生 `nvim --server` 没有 `--remote-wait`。若以后需要阻塞，可单独为 `GIT_EDITOR` 用 `nvr --remote-wait`，或在脚本里通过 RPC 注册 `BufDelete` 回调并轮询等待。
