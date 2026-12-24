-- =============================================================================
-- apps.floatty.instances — 每个 nvim 登记自己开着的 AI，供跨项目列表读取
-- 每个实例只写自己的文件（stdpath("state")/floatty-instances/<instance_id>.json），
-- 没有 AI 时删除。Claude 的实时状态不抄进来，读取方直接看它的 sessions JSON。
-- =============================================================================
local M = {}
local uv = vim.uv
local store = require("utils.json_store")
local instance_id = require("apps.floatty.notifications").instance_id
local root = vim.fn.stdpath("state") .. "/floatty-instances"
local own_path = root .. "/" .. instance_id .. ".json"
local last_written

--- @param terms table[]  { id, name, icon, cwd, notification_id, claude_json, claude_name }
function M.write(terms)
	if #terms == 0 then
		return M.remove()
	end
	table.sort(terms, function(a, b)
		return a.id < b.id
	end)
	local data = { instance_id = instance_id, pid = uv.os_getpid(), socket = vim.v.servername, terms = terms }
	if vim.deep_equal(data, last_written) then
		return
	end
	vim.fn.mkdir(root, "p", 448)
	if store.write(own_path, data) then
		last_written = data
	end
end

function M.remove()
	if last_written then
		uv.fs_unlink(own_path)
		last_written = nil
	end
end

--- 所有还活着的实例；崩溃留下的登记顺手删掉。
function M.list()
	local result = {}
	for name, kind in vim.fs.dir(root) do
		if kind == "file" and name:match("^%d+%-.+%.json$") then
			local path = root .. "/" .. name
			local data = store.read(path, nil)
			if data and data.pid and data.socket and type(data.terms) == "table" then
				-- socket 路径含进程号和随机目录，两者都在才算活着，可挡住进程号复用
				if uv.kill(data.pid, 0) == 0 and uv.fs_stat(data.socket) then
					data.own = data.instance_id == instance_id
					result[#result + 1] = data
				else
					uv.fs_unlink(path)
				end
			end
		end
	end
	return result
end

return M
