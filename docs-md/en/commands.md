# `dm` commands

> Section: [Documentation](./README.md)

## `dm init`
Creates `dm.yaml` in the current directory from the built-in template. Skips if
the file already exists.

## `dm config path`
From a nested service directory, run `dm config path` to see which project
file Dev Manager found. It prints only the absolute path. The search starts
in the current directory and walks up; in one directory, `dm.yaml` takes
precedence over `dm.yml`. It does not read the file, select an environment
overlay, or validate the project. If no file is found, the command exits
nonzero and prints nothing to stdout.
For scripts, `dm config path --json` prints one JSON line:
`{"path":"/absolute/project/dm.yaml"}`. Use a JSON parser to preserve
spaces, backslashes and other escaped characters. A missing or non-UTF-8 path
produces no JSON on stdout and exits nonzero; plain output is unchanged.


Run `dm config path --from "examples/fullstack" --json` from the repository root to start the search in that example. Relative directories are resolved from your current directory. A missing path or a file passed as `--from` fails without writing to stdout.

## `dm config list [--from DIR]`

`dm config list --from "examples/fullstack"` prints the nearest raw YAML
file from that directory. It does not parse the YAML, expand variables,
read overlays, or change your working directory. Without the flag, search
starts in the current directory as before. A missing directory or file passed
as `--from` returns an error without writing to stdout.

## `dm config get --json`

From a nested directory, run `dm config get services.api.path --json`. Use `--from DIR` to read the nearest project from a different existing directory without changing your working directory. A missing directory or a file fails without writing to stdout.
It prints one JSON value (string, number, boolean, or `null`) from
the nearest YAML file without expanding environment variables or
applying defaults. A missing key, mapping, sequence, or number not
representable in JSON fails without stdout. Without `--json`, output
and behavior are unchanged.

## `dm config validate [--from DIR]`

Check another existing project without changing your working directory:
`dm config validate --from "examples/fullstack"`. This uses the same
validation and output as `dm config validate` without the flag. If the
directory is missing, a file is passed, or the selected configuration is
invalid, the command exits nonzero without changing any files.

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
