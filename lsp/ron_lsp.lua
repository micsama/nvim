---@type vim.lsp.Config
return {
	cmd = { "ron-lsp" },
	filetypes = { "ron" },
	root_markers = { "Cargo.toml", ".git" },
}
