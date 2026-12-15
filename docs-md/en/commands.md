# `dm` commands

> Section: [Documentation](./README.md)

## `dm init`
Creates `dm.yaml` in the current directory from the built-in template. Skips if
the file already exists.

## `dm start [--no-watch] [--no-restart]`
Starts every service in `order`/`delay_ms`. Logs are multiplexed into one
console with colored prefixes. **Ctrl+C** cleanly stops the whole process tree.
- `--no-watch` — disable the file watcher.
- `--no-restart` — do not restart crashed processes.

## `dm stop`
Stops services. In the current version services live within the `dm start`
process — to stop, press Ctrl+C there. (A daemon mode with a PID file is on the
roadmap for the next iteration.)

## `dm restart <svc>`
Restarts a specific service (currently an informational hint; the full watcher
arrives in the next iteration).

## `dm status`
A table of services and their status (`pending/starting/running/stopped/crashed/exited`).

## `dm logs [svc]`

`OUT` is child stdout, `STDERR` is the child diagnostic stream, and `ERR` is a Dev Manager error. A stderr line alone does not imply a failed process; check its exit status.
Service logs. Stream live from an active `dm start`.

## `dm commit [target] [message]`
Git automation:
- `dm commit "msg"` — commits to **every** repository with one message.
- `dm commit <svc> "msg"` — only to service `<svc>`'s repository.
- `dm commit auto` — the message is built from the list of changed symbols
  (functions/classes/structs) via tree-sitter.

Equivalent to `git add -A && git commit -m "msg"` per repository. See
[multi-repo.md](./multi-repo.md).

## `dm push`
Pushes every repository to its `origin`. Each to its own remote.

## `dm test [svc]`
Runs tests. Uses `tests.cmd` from the config; if unset — the per-language
default (`cargo test`, `npm test`, `go test ./...`, `bun test`, `pytest`).

A failed test or a launch error returns a nonzero exit status after the summary.
When testing all services, the remaining tests still run. Services with no
configured or default test command are skipped and not counted as passed.

## `dm lint [svc]`
Code analysis: DRY, KISS, duplicate and unused-code detection. Enabled checks
come from the `linter:` section of `dm.yaml`. See [code-analysis.md](./code-analysis.md).

## `dm deploy <name>`
Runs a deploy by target name from the `deploy:` section. See [deploy.md](./deploy.md).

## `dm cache clear`
Deletes service build caches: `target`, `node_modules/.cache`, `.next/cache`,
`dist`, `build`, `__pycache__`, `.pytest_cache`.

## `dm env sync`
Dispatches the single `.env` to services per `[service]` sections. See
[env-sync.md](./env-sync.md).

## `dm install`
Installs the current binary into the system PATH (`%LOCALAPPDATA%\Programs\dm`
on Windows, `~/.local/bin` on Unix). Idempotent.

## `dm version`
Prints version and build info.

## Global options
- `--help` / `-h` — command help.
- `RUST_LOG=debug` — verbose logging of `dm` internals.


### Interactive Lua processes

`proc_io.spawn` uses interactive stdin and stdout. `p.write("yes")`
appends the newline; `p.read_all()` blocks until stdout reaches EOF.
`p.wait()` closes stdin and returns the child exit status, which does
not change the enclosing Lua command status unless the script raises
an error. Use `dm_os.exec` for capturing stdout and stderr separately
from noninteractive commands. `proc_io.read_all` has no built-in deadline. EOF belongs to stdout, not
to the process: a child can close stdout, still receive stdin, and exit later.
Use `p.wait()` to obtain the exit code. On Linux, when `p.kill()` terminates
the direct child by signal, call `p.wait()` to reap it; it returns `-1`.
This does not promise to terminate descendants or impose a read deadline.

For a child that can finish without stdin EOF and may produce more than
the pipe can hold, drain stdout before calling `wait()`. If the child emits
a large reply only after input EOF, call `p.close_stdin()`, then `p.read_all()`,
then `p.wait()`. Closing input returns true once and false once closed;
it does not wait for the child or close stdout.

`proc_io.read_line()` retains leading whitespace but trims all trailing
whitespace, not only LF or CRLF. A blank line and end-of-stream both
return the empty string. Use a known reply count when empty replies
are significant. `write(line)` adds a newline and returns false after
`close_stdin()` or `wait()` has closed the input.

On Linux, run the isolated fixture with a trusted existing binary:
`python3 scripts/smoke-lua-proc-io.py /path/to/dm`. The two-child case checks that waiting on one process closes only its stdin; the other child still accepts another line.
