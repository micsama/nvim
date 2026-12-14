-- Floatty 常用配置：快捷键、应用、Claude 目录、窗口比例、Runner 和动画。
-- 修改后重启 Neovim；应用运行状态由 apps.floatty 单独维护。
local HOME = vim.env.HOME
local runners = { python = "uv run %s", lua = "lua %s", sh = "bash %s", go = "go run %s", rust = "cargo run" }
local autoclose_ms = 100 -- on_exit 后多久自动关窗（留时间瞥一眼结果）

local apps = {
	-- [Type 1: 直达型]
	{ key = "<D-g>", name = "Terminal", icon = " ", hl = "Function" },
	{
		key = "<D-i>",
		name = "Lazygit",
		icon = "󰊢  ",
		cmd = "lazygit",
		w = 0.98,
		h = 0.95,
		hl = "String",
		idle_ttl_ms = 60000, -- 隐藏超过 1 分钟未重新打开则自动关闭，省待机 CPU
	},

	-- [Type 2: 菜单型] (只有这种需要 choices)
	{
		key = "<D-e>",
		pick_key = "<M-e>",
		name = "AI",
		icon = "󰚩  ",
		w = 0.9,
		h = 0.95,
		hl = "Number",
		shell = "zsh",
		-- resume：上次 Neovim 关掉时会话还活着，下次在同一目录打开就用这条命令续接
		choices = {
			{ name = "Codex", cmd = "codex", resume = "codex resume --last", codex = true },
			{
				name = "Codex 1",
				cmd = "codex",
				resume = "codex resume --last",
				codex = true,
				env = { CODEX_HOME = HOME .. "/.codex1" },
				codex_dir = HOME .. "/.codex1",
			},
			{ name = "😭[Claude]😭", claude = { dir = nil } },
			{ name = "Claude", claude = { dir = HOME .. "/.claude1" } },
			{ name = "Grok", cmd = "grok", resume = "grok -c" },
			{ name = "Shell", cmd = vim.o.shell },
		},
	},

	-- [Type 3: 动态型]
	{ key = "<D-r>", name = "Runner", icon = "󰐊 ", is_runner = true, w = 0.75, h = 0.6, hl = "Constant" },
}

return {
	apps = apps,
	runners = runners,
	autoclose_ms = autoclose_ms,
	-- Claude 启动闸门：出口探测国家与 expected_country 不符（含探测失败/过期）时，打开需确认
	claude_gate = { expected_country = "AU" },
	window = { w = 0.8, h = 0.8, border = "rounded", zindex = 50 },
	notifications = { enabled = true, poll_ms = 1000, timeout_ms = 5000, retention_s = 86400 },
	pulse = { enabled = true, period_s = 4.8, interval_ms = 80 },
}
