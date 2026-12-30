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

## `dm git stash|branch|rebase`

Runs the requested Git operation in each configured repository. Inspect
the individual results: a failure does not stop the remaining repositories
and does not roll back operations that already succeeded. After the summary,
Dev Manager exits nonzero if any repository failed. If Git cannot stash in one repository because its index is locked, a stash created in another repository stays there; resolve the failed repository separately. A nonexistent configured repository path also fails independently: the other repository may still switch branches, and the missing path is not created.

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

## Read binary output from a Lua child

In a Lua script, `proc_io.spawn` creates a child with a separate stdout
stream. `p.read_all()` blocks until stdout reaches EOF and returns the
remaining bytes as a Lua string. It keeps NUL and invalid UTF-8. Reading
again after EOF returns an empty string; a read failure raises a Lua error.
Stderr is not included. EOF means the stdout pipe is closed; the child can
still be running. Use `p.wait()` to wait for it and get its exit status.
There is no built-in read deadline. For a text line, use `p.read_line()`.
Each child has its own stdout and exit status. The CLI smoke test covers an empty pipe and a binary pipe open at the same time.

The CLI smoke also checks a child that reads stdin until EOF, exits with code 44, and leaves six exact stdout bytes readable after `p.wait()`. This is safe for the tiny fixture only: drain stdout while a child can emit substantial output, because waiting first may block on a full pipe.
