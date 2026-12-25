# Dev Manager (`dm`)

> A unified development manager: microservice orchestration, git automation,
> code analysis and deployment — from a single console.

[По-русски](./README.md) · [Documentation](./docs/en/)

`dm` simplifies working with a microservice monorepo (or multi-repo): a single
`dm.yaml` describes the whole project, and `dm start` brings up every service
with hot reload, multiplexes their logs into one console and watches for code
changes. Git, tests, linters and deploy — also through `dm`.

---

## Features

- 🚀 **Process orchestration** — launch every microservice with a start order
  (`order`) and delays (`delay_ms`); guaranteed recursive kill of the whole
  process subtree on stop/restart.
- 📜 **Unified log console** — colored `[service]` prefixes; `STDERR` identifies a stream, not a Dev Manager error (`ERR`). Malformed UTF-8 is shown as `�` without stopping the stream.
- 🔄 **Hot reload** — the file watcher tracks changes and restarts the affected
  service (modules are ready; the full watcher→supervisor wiring lands next).
- 🔧 **Git automation** — `dm commit "msg"` commits to every repo,
  `dm commit <svc> "msg"` to a specific one, `dm commit auto` builds the message
  from the list of changed **functions/classes/structs** via tree-sitter.
- 📦 **Single `.env`** — variables grouped by `[service]` sections are dispatched
  to each service with one `dm env sync` command.
- 🔍 **Code analysis** — DRY / KISS / duplicate and unused-code detection for
  Rust, JavaScript, TypeScript, Go (extensible via the `LanguageParser` trait).
- 🌐 **SSH deployment** — targets with `manual`/`after_commit`/`after_push` triggers.
- 🪟🐧 **Cross-platform** — Windows and Linux on equal footing; one-liner install
  with automatic PATH registration.

---

## Installation

### Windows (PowerShell)
```powershell
iwr -useb https://raw.githubusercontent.com/Nopass0/dev_manager/main/scripts/install.ps1 | iex
```

### Linux / macOS
```sh
curl -fsSL https://raw.githubusercontent.com/Nopass0/dev_manager/main/scripts/install.sh | sh
```

Both scripts download the right binary for your OS/arch, extract it and **add
its directory to PATH** (persistently). Restart your terminal afterwards.

> ⚠️ Replace `Nopass0/dev_manager` with the real repository path after publishing.

### From source (for development)
```sh
git clone https://github.com/Nopass0/dev_manager
cd dev_manager
cargo build --release      # binary: target/release/dm
cargo install --path crates/dm-cli   # install to ~/.cargo/bin
```

**Build requirements:** Rust nightly 1.93 (pinned in `rust-toolchain.toml`), a
C compiler (MSVC Build Tools on Windows, gcc/clang on Linux) — required by the
tree-sitter grammars. System `git` — for git commands.

---

## Quick start

```sh
# 1. Create a config in your project root:
dm init                      # → dm.yaml from a template

# 2. Edit dm.yaml for your services (see dm.example.yaml)

# 3. (opt.) set up a single .env and dispatch it:
dm env sync

# 4. Start every service with hot reload:
dm start                     # Ctrl+C for a clean shutdown

# In another terminal:
dm status                    # status table
dm commit "feat: new endpoint"   # commit to every repo
dm commit auto               # message from changed symbols
dm push                      # push each repo to its own origin
dm lint                      # DRY/KISS/unused/duplicates
dm test                      # run tests
```

---

## Minimal `dm.yaml`

```yaml
version: 1
project_name: my-app
env_file: .env

services:
  api:
    path: ./services/api
    language: rust
    watch: true
    restart_on_change: true
    order: 10              # starts first
  web:
    path: ./services/web
    language: vite
    order: 20
    delay_ms: 500          # wait half a second

linter:
  dr: true
  kiss: true
  unused_code: true
  duplicates: true
```

The full schema and every option — in [docs/en/configuration.md](./docs/en/configuration.md).

---

## Commands

| Command | Description |
|---|---|
| `dm init` | Create `dm.yaml` in the current directory |
| `dm start` | Start every service (watcher/hot-reload) |
| `dm stop` | Stop services |
| `dm restart <svc>` | Restart a service |
| `dm status` | Service status |
| `dm logs [svc]` | Service logs |
| `dm commit [target] "msg"` | Commit (every repo or a specific one); `auto` — auto message |
| `dm push` | Push every repository |
| `dm test [svc]` | Run service tests |
| `dm lint [svc]` | Code analysis (DRY/KISS/unused/duplicates) |
| `dm deploy <name>` | Deploy by target from `deploy:` |
| `dm cache clear` | Clear build caches (target, node_modules/.cache…) |
| `dm env sync` | Dispatch the single `.env` |
| `dm install` | Install this binary into PATH |
| `dm version` | Version and build info |

Details — in [docs/en/commands.md](./docs/en/commands.md).

---

## Architecture

A Cargo workspace of 7 crates with clear boundaries:

```
crates/
├── dm-core       dm.yaml config, single .env, project model, errors
├── dm-runtime    process orchestration, kill_tree, watcher, log streaming
├── dm-cli        the dm binary: clap commands, colored output
├── dm-vcs        git (via CLI), commit/push multi-repo, commit auto
├── dm-analysis   tree-sitter: symbols, doc comments, DRY/KISS/unused
├── dm-deploy     SSH deploy (russh, scaffold)
└── dm-installer  PATH install (Win+Linux), one-liner scripts
```

All code is documented with Rust doc-comments (`///` on every public
function/struct, `//!` at the top of each module). Generate HTML docs with:
```sh
cargo doc --workspace --open
```

Principles: **DRY**, **KISS**, a unified error system, feature flags for heavy
subsystems, 52 unit tests (`cargo test --workspace`).

---

## Documentation

- 📖 [Getting started](./docs/en/getting-started.md)
- ⚙️ [`dm.yaml` configuration](./docs/en/configuration.md)
- 🎛 [Commands](./docs/en/commands.md)
- 🌿 [Multi-repo commit/push](./docs/en/multi-repo.md)
- 🔬 [Code analysis](./docs/en/code-analysis.md)
- 🗂 [Single `.env`](./docs/en/env-sync.md)
- 🚀 [Deployment](./docs/en/deploy.md)
- 📥 [Installation](./docs/en/installation.md)

---

## License

[MIT](./LICENSE)

**Local Kanban:** Assistive technology can navigate named columns and read their visible and total card counts. Search card titles, descriptions and labels without changing their order. Use Ctrl+Shift+F to focus the board search from outside an editor. Enter in search and the jump button focus Edit on the first match for any active filter, including a tag or priority without a title query. Shift+Enter or the last-result button focuses Edit on the last match instead. While an input method is composing text, Enter confirms that text without moving focus; press Enter again to jump to the result. In the add-card and edit-title fields, confirming an IME candidate does not save a card; press Enter after confirming to save. Escape from a result’s card or Edit button returns to search without clearing filters. Navigation keeps focus on the card or its Edit button, whichever you started from. Use Up and Down on a result’s card or Edit button to move between visible matches, or Home and End to jump to the first or last result. Page Up and Page Down focus the first result in the previous or next matching column, skipping columns without matches. These keys do not move cards. Left and Right keep the visible row when possible in the nearest matching column; they skip empty results. Card actions also expose the card title to assistive technology, including after a move. Empty columns and search misses have distinct hints. Choose the exact destination and position with your keyboard or by dragging. Press Esc before dropping to cancel a mouse drag without saving. On a touch screen, a second finger or Esc on a connected keyboard cancels an active drag without changing the board. Releasing a card outside the columns does not save a move. [`dm board`](docs-md/en/commands.md#dm-board). The [legacy-board check](docs-md/en/commands.md#dm-board) verifies old data and a rejected save on a disposable copy. The board refreshes on a stale move without retrying it. If another tab has deleted the card, it closes the move dialog and returns focus to the add-card field. System, light and dark themes are available. Cards with a saved description, labels or priority show expandable Details without writing to disk. Open details stay expanded when the board updates in the same tab. If you focus Details while that card is moving, Enter still toggles it after the move. When you Tab to Edit instead, Enter opens the editor after the move. The label filter combines with title search and preserves card order. Filter by numeric priority or show cards without one. Clear filters resets title, label and priority without changing your draft or saved cards. Edit the title or description without changing the position, labels or priority. If another tab saves first, your draft stays in the form. If an edit response is lost, **Check status** reads the board without repeating the save; it reports the saved text, allows an explicit retry only if the original text remains, or preserves a conflicting draft. You can type the next card while the current one saves; its title stays in the input. A pending move does not steal focus from the board search or an action on another card. If a move response is lost or the board cannot reload after a confirmed save, **Refresh board** reads the current data without resending a change. [Actual Chromium recovery dialog](assets/kanban-lost-edit-mobile.webp).

The board follows reduced motion immediately without clearing a move already selected in the open dialog. Escape closes the dialog, returns focus and does not save the selected position.

When the board refreshes, unchanged card rows with the same movement actions stay in place. Open Details and the saved order are preserved.

Deleted Kanban card IDs are not reused, so stale browser tabs cannot move newly created cards by an old ID. When the 64-bit ID counter is exhausted, adding another card is refused even after deleting the last card and restarting.

If the board file is damaged (checksum mismatch, invalid UTF-8 or missing/invalid JSON), reads and mutations fail without replacing it with an empty board. After restoring a valid backup, retry the action explicitly.

The [add-form regression](docs-md/en/commands.md#dm-board) starts and removes its own disposable board.
