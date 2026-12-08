# Dev Manager: local MCP (experimental)

Launch `dm mcp serve --workspace /absolute/project --source src/main.rs`
from an MCP client. For Windows paths, use e.g. `C:/Projects/demo`.
Repeat `--source` for each trusted source file. Without sources you can
read only the project summary. See the [configuration example](mcp.md).

The stdio process opens no port and executes no tools or project configuration.
`project.info` returns only the project name, source count and read-only mode.
`code.search` returns relative paths and 1-based Unicode positions for literal,
case-sensitive matches, without snippets. The max result count is 100; the
default is 20. Restart to refresh the snapshot after code changes.

Use trusted workspaces and never select files with secrets. Sources are
explicit, regular, visible UTF-8 files in allowed code formats, up to 64 files
and 128 KiB each. Hidden directories and links are rejected; Unix hard links
are also rejected. This is not OS-level isolation from concurrent local changes.
There is no write, shell, Lua runner, network transport or deployment.

Run `cargo test --locked -p dm-mcp` and optionally run the official Python
MCP client smoke: `python scripts/test-mcp-client.py target/debug/dm` with
`mcp==1.26.0`. Supply the built `dm.exe` on Windows.
