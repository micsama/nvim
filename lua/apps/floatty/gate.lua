-- =============================================================================
-- Claude 启动闸门：出口国家与期望不符（或探测不可用）时，先经用户确认。
-- 判定数据来自 apps.network 的探测缓存；本模块 require 时无副作用。
-- =============================================================================
local M = {}
local options = require("config.floatty")

--- 该 cfg 是否受闸门约束：除 exempt_profile 外的 Claude，且配置了期望国家。
function M.required(cfg)
	local gate = options.claude_gate
	return cfg ~= nil
		and cfg.claude ~= nil
		and gate ~= nil
		and gate.expected_country ~= nil
		and (cfg.claude.profile == nil or cfg.claude.profile ~= gate.exempt_profile)
end

--- 启动前检查：出口国家与期望一致 → 同步返回 true 放行；否则弹确认框，
--- 仅在用户明确选"仍要打开"后回调 on_ok。探测失败/过期/未测出同样走确认（fail-closed）。
function M.check(on_ok)
	local expected = options.claude_gate.expected_country
	local s = require("apps.network").exit_summary()
	if s.country == expected then
		return true
	end
	-- 取消放第一位：内置 ui.select 回车即选中高亮项，默认动作必须是"不打开"。
	vim.ui.select({ "取消", "仍要打开" }, {
		prompt = ("出口 %s · %s（要求 %s），仍要打开 Claude？"):format(s.label, s.detail, expected),
	}, function(choice)
		if choice == "仍要打开" then
			on_ok()
		end
	end)
	return false
end

return M
