-- ===========================================================================
-- Mini.nvim 插件集合
-- ===========================================================================

local map = require("utils.map").map

-- =============================================================================
-- 1) 编辑器核心功能增强
-- =============================================================================
require("mini.completion").setup({ fallback_action = "<C-x><C-f>" })

require("mini.pairs").setup()
require("mini.surround").setup()

-- =============================================================================
-- 2) 工作流与版本控制工具
-- =============================================================================

-- require('mini.extra').setup() -- 暂时注释，功能复杂，后续处理
local mini_diff = require("mini.diff")
mini_diff.setup({
	source = {
		mini_diff.gen_source.git(),
		mini_diff.gen_source.save(),
	},
	view = { style = "sign", signs = { add = "▎", change = "░", delete = "█" } },
})

-- =============================================================================
-- 3) MiniFiles 复制辅助
-- =============================================================================
require("mini.files").setup({
	mappings = { go_in_plus = "<CR>" },
	content = {
		filter = function(fs_entry)
			if vim.startswith(fs_entry.name, ".DS") then
				return false
			end
			return true
		end,
	},
	options = {
		permanent_delete = false,
	},
})

-- mini.files 打开时会包装 vim.ui.select/input，关闭时还原；但两个标签页同时开着会叠两层，
-- 关掉一个后残留的包装层会报 "attempt to call field 'select'"。离开标签页前先关掉。
vim.api.nvim_create_autocmd("TabLeave", {
	group = vim.api.nvim_create_augroup("plugins.mini_files", {}),
	callback = function()
		MiniFiles.close()
	end,
})

local function yank(mod)
	local p = vim.fn.fnamemodify(MiniFiles.get_fs_entry().path, mod)
	vim.fn.setreg("+", p)
	vim.notify("Copied: " .. p, nil, { title = "MiniFiles", icon = "📂" })
end

vim.api.nvim_create_autocmd("User", {
	pattern = "MiniFilesBufferCreate",
	callback = function(ev)
		map("n", "yp", function()
			yank(":.")
		end, { buffer = ev.data.buf_id })
		map("n", "yP", function()
			yank(":p")
		end, { buffer = ev.data.buf_id })
	end,
})

require("mini.git").setup()

-- =============================================================================
-- 4) UI/美化/显示
-- =============================================================================

require("mini.icons").setup({
	style = "glyph",
	directory = {
		workspace = { glyph = "󰉋", hl = "MiniIconsYellow" },
	},
})
MiniIcons.mock_nvim_web_devicons()
MiniIcons.tweak_lsp_kind()

require("mini.cursorword").setup()

-- =============================================================================
-- 5) 代码高亮与辅助
-- =============================================================================
local hipatterns = require("mini.hipatterns")
local function rgb_components_to_hex(r, g, b)
	r, g, b = tonumber(r), tonumber(g), tonumber(b)
	if r == nil or g == nil or b == nil or r > 255 or g > 255 or b > 255 then
		return nil
	end
	return string.format("#%02x%02x%02x", r, g, b)
end

local function rgb_match_to_hex(match)
	local r, g, b = match:match("%(%s*(%d+)%s*,%s*(%d+)%s*,%s*(%d+)")
	if r == nil then
		return nil
	end
	return rgb_components_to_hex(r, g, b)
end

local function hex_match_to_hex(match)
	local hex = match:match("Color::Hex%(%s*(0x[%x]+)%s*%)")
	if hex ~= nil then
		return "#" .. hex:sub(3)
	end

	hex = match:match("Color::Hex%(%s*(#[%x]+)%s*%)")
	if hex ~= nil then
		return hex
	end

	return nil
end

hipatterns.setup({ -- Highlight standalone 'FIXME', 'HACK', 'TODO', 'NOTE'
	highlighters = {
		fixme = { pattern = "%f[%w]()FIXME()%f[%W]", group = "MiniHipatternsFixme" },
		hack = { pattern = "%f[%w]()HACK()%f[%W]", group = "MiniHipatternsHack" },
		todo = { pattern = "%f[%w]()TODO()%f[%W]", group = "MiniHipatternsTodo" },
		note = { pattern = "%f[%w]()NOTE()%f[%W]", group = "MiniHipatternsNote" },
		hex_color = hipatterns.gen_highlighter.hex_color(), -- Highlight hex color codes
		rgb_color = {
			pattern = {
				"Color::Rgb%(%s*%d+%s*,%s*%d+%s*,%s*%d+%s*%)",
				"rgb%(%s*%d+%s*,%s*%d+%s*,%s*%d+%s*%)",
				"rgba%(%s*%d+%s*,%s*%d+%s*,%s*%d+%s*,%s*[%d%.]+%s*%)",
			},
			group = function(_, match)
				local hex = rgb_match_to_hex(match)
				if hex == nil then
					return nil
				end
				return hipatterns.compute_hex_color_group(hex, "bg")
			end,
		},
		rust_hex_color = {
			pattern = {
				"Color::Hex%(%s*0x[%x]+%s*%)",
				"Color::Hex%(%s*#[%x]+%s*%)",
			},
			group = function(_, match)
				local hex = hex_match_to_hex(match)
				if hex == nil then
					return nil
				end
				return hipatterns.compute_hex_color_group(hex, "bg")
			end,
		},
	},
})

vim.api.nvim_create_autocmd("InsertEnter", {
	group = vim.api.nvim_create_augroup("DzmfgMiniSnippets", { clear = true }),
	once = true,
	callback = function()
		local ms = require("mini.snippets")
		local gen_loader = ms.gen_loader
		ms.setup({
			mappings = {
				jump_next = "<tab>",
				jump_prev = "<s-tab>",
			},
			snippets = { gen_loader.from_lang({ lang_patterns = {
				markdown_inline = { "markdown.json" },
			} }) },
		})
		ms.start_lsp_server() -- 这里比较奇怪 开了会报错

		local map_multistep = require("mini.keymap").map_multistep
		map_multistep("i", "<Tab>", {
			"minisnippets_next",
			"pmenu_next",
			"increase_indent",
			"minisnippets_expand",
			"jump_after_close",
		})
		map_multistep("i", "<S-Tab>", { "minisnippets_prev", "pmenu_prev", "decrease_indent", "jump_before_open" })
		map_multistep("i", "<CR>", { "pmenu_accept", "minipairs_cr" })
		map_multistep("i", "<BS>", { "minipairs_bs", "hungry_bs" })
		map_multistep("s", "<Tab>", { "minisnippets_next" })
		map_multistep("s", "<S-Tab>", { "minisnippets_prev" })
	end,
})
