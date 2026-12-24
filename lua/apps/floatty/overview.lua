-- =============================================================================
-- apps.floatty.overview — 跨项目 AI 列表：汇总所有 nvim 里的 AI，选中就跳过去
-- 只在打开列表时读取一次，不轮询。
-- =============================================================================
local M = {}
local uv = vim.uv
local store = require("utils.json_store")
local claude = require("apps.floatty.claude")
local controller = require("apps.floatty.controller")
local instances = require("apps.floatty.instances")
local notifications = require("apps.floatty.notifications")
local options = require("config.floatty")
local ns = vim.api.nvim_create_namespace("apps.floatty.overview")

-- rank 越小越靠前；dim 表示整行变暗
local STATES = {
	waiting = { rank = 1, icon = claude.STATUS_GLYPHS.waiting.icon, text = "等授权", hl = "DiagnosticWarn" },
	finished = { rank = 2, icon = "✓", text = "刚完成", hl = "String" },
	busy = { rank = 3, icon = claude.STATUS_GLYPHS.busy.icon, text = "运行中", hl = "Function" },
	idle = { rank = 4, icon = claude.STATUS_GLYPHS.idle.icon, text = "空闲", dim = true },
	-- 没有实时状态的（Codex / Grok）只能确定它开着
	open = { rank = 4, icon = "·", text = "已打开", dim = true },
}

local function notify(msg)
	vim.notify(msg, vim.log.levels.WARN, { title = "Floatty" })
end

local function claude_entry(session)
	return {
		state = STATES[session.status] and session.status or "idle",
		since = (session.statusUpdatedAt or 0) / 1000,
		title = session.name,
	}
end

--- 不在已登记 nvim 里的 Claude（Ghostty 等终端里开的）：跳不过去，只数个数。
local function count_external(seen)
	local total, waiting = 0, 0
	for _, app in ipairs(controller.APPS) do
		for _, choice in ipairs(app.choices or {}) do
			local dir = choice.claude and (choice.claude.dir or (vim.env.HOME .. "/.claude")) .. "/sessions/"
			for file in dir and vim.fs.dir(dir) or function() end do
				local session = file:match("^%d+%.json$") and not seen[dir .. file] and store.read(dir .. file, nil)
				if session and session.kind == "interactive" and session.pid and uv.kill(session.pid, 0) == 0 then
					total = total + 1
					waiting = waiting + (session.status == "waiting" and 1 or 0)
				end
			end
		end
	end
	return { total = total, waiting = waiting }
end

--- @return table[] entries  按 等授权（最久的在前）→ 刚完成 → 运行中 → 空闲（最近的在前）排序
--- @return table external   { total, waiting }
function M.collect()
	local entries, seen = {}, {}
	local events = notifications.latest_events()
	for _, instance in ipairs(instances.list()) do
		for _, term in ipairs(instance.terms) do
			local entry
			local event = events[term.notification_id]
			local session = term.claude_json and store.read(term.claude_json, nil)
			if session then
				seen[term.claude_json] = true
				entry = claude_entry(session)
			else
				entry = { state = "open", since = 0, title = term.claude_name }
				if event and event.kind == "permission_requested" then
					entry.state, entry.since = "waiting", event.created_at
				elseif event then
					entry.since = event.created_at
				end
			end
			entry.on_screen = instance.own and controller.is_on_screen(term.id)
			entry.seen_at = term.seen_at or 0
			-- 完成后还没看过；Claude 已开始新一轮（busy）的不算
			if
				(entry.state == "idle" or entry.state == "open")
				and event
				and event.kind == "turn_finished"
				and event.created_at > entry.seen_at
				and not entry.on_screen
			then
				entry.state, entry.since = "finished", event.created_at
			end
			entry.name, entry.cwd = term.name, term.cwd or ""
			entry.instance, entry.term_id = instance, term.id
			entries[#entries + 1] = entry
		end
	end
	table.sort(entries, function(a, b)
		local ra, rb = STATES[a.state].rank, STATES[b.state].rank
		if ra ~= rb then
			return ra < rb
		end
		if a.since ~= b.since then
			if a.state == "waiting" then
				return a.since < b.since
			end
			return a.since > b.since
		end
		return a.cwd .. a.name < b.cwd .. b.name
	end)
	return entries, count_external(seen)
end

local function pad(text, width)
	return text .. (" "):rep(width - vim.fn.strdisplaywidth(text))
end

--- 只留人起的名字：nvim-<pid>-<时分秒> 和 <项目>-<两位十六进制> 是自动生成的
local function own_title(title, project)
	if
		not title
		or title:match("^nvim%-%d+%-%d+$")
		or (title:sub(1, #project) == project and title:sub(#project + 1):match("^%-%x%x$"))
	then
		return nil
	end
	return title
end

--- @return string[] lines, table[] marks  marks[i] = { 状态图标和文字的结束字节 }
local function render(entries)
	local project_width, name_width, names = 0, 0, {}
	for _, e in ipairs(entries) do
		local project, prefix = vim.fs.basename(e.cwd), options.project_prefix
		e.title = own_title(e.title, project)
		if prefix ~= "" and #project > #prefix and vim.startswith(project, prefix) then
			project = project:sub(#prefix + 1)
		end
		e.project = project
		project_width = math.max(project_width, vim.fn.strdisplaywidth(project))
		name_width = math.max(name_width, vim.fn.strdisplaywidth(e.name))
		names[e.name] = true
	end
	local mixed = vim.tbl_count(names) > 1 -- 全是同一种 AI 时不显示这一列
	local lines, ends = {}, {}
	for i, e in ipairs(entries) do
		local st = STATES[e.state]
		local head = (" %s  %s %s"):format(i < 10 and i or " ", st.icon, pad(st.text, 6))
		local cells = { head, pad(e.project, project_width) }
		if mixed then
			cells[#cells + 1] = pad(e.name, name_width)
		end
		cells[#cells + 1] = e.title
		cells[#cells + 1] = e.on_screen and "（当前）" or nil
		lines[i], ends[i] = table.concat(cells, "  "):gsub("%s+$", "") .. " ", #head
	end
	return lines, ends
end

local function jump(entry)
	if entry.instance.own then
		if not controller.show(entry.term_id) then
			notify("这个 AI 已经退出")
		end
		return
	end
	local ok, channel = pcall(vim.fn.sockconnect, "pipe", entry.instance.socket, { rpc = true })
	if not ok or channel == 0 then
		return notify("连不上目标 Neovim，它可能刚关闭")
	end
	-- 只通知、不等回复：目标正忙时不会拖住当前窗口
	vim.rpcnotify(
		channel,
		"nvim_exec_lua",
		"require('apps.floatty.overview').reveal(...)",
		{ entry.instance.instance_id, entry.term_id }
	)
	vim.defer_fn(function()
		pcall(vim.fn.chanclose, channel)
	end, 1000)
end

local reveal_id
--- 由别的 nvim 远程调用：先把自己的窗口切到前台，再显示指定的 AI。
function M.reveal(target_instance, term_id)
	if target_instance ~= notifications.instance_id then
		return
	end
	if vim.fn.exists(":NeovideFocus") == 2 then
		vim.cmd.NeovideFocus()
	end
	-- 和 map_terminal_action 同理：先用真实按键回到 Normal，再动窗口
	reveal_id = term_id
	local keys = "<C-\\><C-n><Cmd>lua require('apps.floatty.overview').reveal_now()<CR>"
	vim.api.nvim_feedkeys(vim.keycode(keys), "n", false)
end

function M.reveal_now()
	local id = reveal_id
	reveal_id = nil
	if id and not controller.show(id) then
		notify("这个 AI 已经退出")
		if controller.window_context(vim.api.nvim_get_current_win()) then
			vim.cmd.startinsert() -- 原来就在另一个 AI 里，还它输入状态
		end
	end
end

local close_current
--- 关掉已打开的列表；没开着时返回 false。
local function close_list()
	if not close_current then
		return false
	end
	close_current()
	return true
end

--- 直达键：没看过的等授权 → 刚完成 → 看过但仍在等授权的（最久没看的在前）；都没有就开列表。
--- 跳过去即记为看过，所以连按会自然轮到下一个，不用另存轮转位置。
function M.next()
	close_list()
	local best, best_group
	for _, e in ipairs(M.collect()) do
		if not e.on_screen then
			local group = e.state == "waiting" and (e.seen_at < e.since and 1 or 3) or e.state == "finished" and 2
			-- collect() 已排好序，同组取第一个；第 3 组改按上次看的时间
			if
				group
				and (not best or group < best_group or (group == 3 and best_group == 3 and e.seen_at < best.seen_at))
			then
				best, best_group = e, group
			end
		end
	end
	if best then
		return jump(best)
	end
	M.pick()
end

--- 居中小窗：数字直接跳，j/k + 回车也行；q、Esc、再按一次快捷键或离开窗口即关闭。
function M.pick()
	if close_list() then
		return
	end
	local entries, external = M.collect()
	local footer
	if external.total > 0 then
		footer = ("另有 %d 个在别的终端里"):format(external.total)
		if external.waiting > 0 then
			footer = ("%s，%d 个等授权"):format(footer, external.waiting)
		end
	end
	if #entries == 0 then
		local msg = "Neovide 里没有正在运行的 AI" .. (footer and "，" .. footer or "")
		return vim.notify(msg, vim.log.levels.INFO, { title = "Floatty" })
	end

	local lines, ends = render(entries)
	local width = footer and vim.fn.strdisplaywidth(footer) + 4 or 24
	for _, line in ipairs(lines) do
		width = math.max(width, vim.fn.strdisplaywidth(line))
	end
	width = math.min(width, vim.o.columns - 4)
	local height = math.min(#lines, vim.o.lines - 6)

	local origin = vim.api.nvim_get_current_win()
	local inserting = vim.api.nvim_get_mode().mode:sub(1, 1) == "i"
	local cursor = vim.api.nvim_win_get_cursor(origin)
	if inserting then
		vim.cmd.stopinsert()
	end

	local buf = vim.api.nvim_create_buf(false, true)
	vim.api.nvim_buf_set_lines(buf, 0, -1, false, lines)
	for i, e in ipairs(entries) do
		local st = STATES[e.state]
		vim.api.nvim_buf_set_extmark(buf, ns, i - 1, 0, {
			end_col = st.dim and #lines[i] or ends[i],
			hl_group = st.dim and "FloattyOrphan" or st.hl,
		})
	end
	vim.bo[buf].modifiable = false
	vim.bo[buf].bufhidden = "wipe"
	local win = vim.api.nvim_open_win(buf, true, {
		relative = "editor",
		width = width,
		height = height,
		row = math.floor((vim.o.lines - height) / 2) - 1,
		col = math.floor((vim.o.columns - width) / 2),
		style = "minimal",
		border = options.window.border,
		zindex = options.window.zindex + 10,
		title = " 所有项目的 AI ",
		title_pos = "center",
		footer = footer and (" %s "):format(footer) or nil,
		footer_pos = footer and "center" or nil,
	})
	vim.wo[win].cursorline = true
	vim.wo[win].wrap = false

	local close
	function close()
		if close_current == close then
			close_current = nil
		end
		if vim.api.nvim_win_is_valid(win) then
			vim.api.nvim_win_close(win, true)
		end
	end
	close_current = close

	--- 回到原来的窗口，并还原输入状态
	local function restore()
		if not vim.api.nvim_win_is_valid(origin) then
			return
		end
		vim.api.nvim_set_current_win(origin)
		if controller.window_context(origin) then
			local job = vim.b.terminal_job_id
			if job and vim.fn.jobwait({ job }, 0)[1] == -1 then
				vim.cmd.startinsert()
			end
		elseif inserting then
			local at_end = cursor[2] >= #vim.api.nvim_get_current_line()
			vim.api.nvim_win_set_cursor(origin, cursor)
			vim.cmd.startinsert({ bang = at_end })
		end
	end
	local function cancel()
		close()
		restore()
	end
	local function choose(index)
		local entry = entries[index]
		if not entry then
			return
		end
		close()
		restore()
		jump(entry)
	end

	local function map(lhs, fn)
		vim.keymap.set("n", lhs, fn, { buffer = buf, nowait = true })
	end
	for i = 1, math.min(#entries, 9) do
		map(tostring(i), function()
			choose(i)
		end)
	end
	map("<CR>", function()
		choose(vim.api.nvim_win_get_cursor(win)[1])
	end)
	map("q", cancel)
	map("<Esc>", cancel)
	map(options.overview_key, cancel)
	map(options.next_key, cancel)
	vim.api.nvim_create_autocmd("WinLeave", { buffer = buf, once = true, callback = vim.schedule_wrap(close) })
end

return M
