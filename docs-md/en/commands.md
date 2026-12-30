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

## `dm board`

If you use an input method (IME), Enter during composition does not save from either the add-card field or the edit-title field. Press Enter after confirming the text to save. Check the edit case with `DM_BINARY=./target/debug/dm node scripts/test-kanban-edit-composition.cjs`.

The three columns are named landmarks. Each reports its card count and, when filtering, the visible count out of the total. The Chromium check is `DM_BINARY=./target/debug/dm node scripts/test-kanban-column-landmarks.cjs`.

Card action buttons expose the card title as an accessible description without changing the action name. The Chromium accessibility-tree check is `DM_BINARY=./target/debug/dm node scripts/test-kanban-action-context.cjs`.

You can type the next title while a card saves. The submit button prevents duplicate requests; once the first response arrives, only its unchanged text is cleared. The legacy-board browser check holds a real POST and verifies both cards survive a reload exactly once.

![Next title typed while the first card is saving (actual Chromium test)](../../assets/kanban-next-card-draft.webp)

Use the board’s **Theme** control to follow your system or force Light or Dark. System mode updates live; an explicit preference is remembered by this browser for the same address and port, never in `.dm/board.json`. Button transitions are disabled with reduced motion. Browser check: start `dm board 19127` in a separate empty directory, then run `node scripts/test-kanban-theme.cjs`.

With `DM_BINARY` set to the tested executable, run `node scripts/test-kanban-fixture-isolation.cjs` to check that two temporary boards stay separate and the test deletes a board even when its callback fails. This check does not start Chromium.

Two-edit check: the fresh write persists, the stale write returns 409 without changing disk bytes, and an explicit retry preserves both intended changes.

`DM_BINARY=/path/to/dm node scripts/test-kanban-owned-edit-conflict.cjs`.

The separate `scripts/test-kanban-restart.cjs` check starts two sequential server processes for one temporary board. It verifies that edits and card identity survive a restart, a stale save still returns 409 without changing the file, and an explicit retry preserves the saved description and the neighboring card.
The `scripts/test-kanban-id-boundary.cjs` fixture exhausts the counter in two sequential processes. A rejected add returns 409 without changing the file; stale operations on the deleted final ID return 404.
The restart fixture also checks anchored order after reopening the board and confirms a wrong-column move anchor returns 409 without writing to disk.

Light and dark themes in Chromium at 390 px:

To check a live reduced-motion change while the move dialog is open, run `DM_BINARY=./target/debug/dm node scripts/test-kanban-reduced-motion.cjs`. The disposable board verifies button transitions, retained keyboard focus, Escape cancellation without writing, one explicit save and persistence after reload.

![Light Kanban theme](../../assets/kanban-theme-light.webp)
![Dark Kanban theme](../../assets/kanban-theme-dark.webp)

### Card order

On desktop, drag a card before another card or to the end of a column. The insertion marker previews the target. Press Esc before releasing the mouse to cancel the drag without writing to the board; the next drag works normally. Use the arrow buttons or destination buttons without dragging. The board shows the new order only after a successful save and keeps the old list on failure. If you start typing in the board search while a move saves, the refresh preserves the input focus. On a touchscreen, drag by the ⠿ handle: swiping on the card body scrolls the page. Cancelling a gesture does not change the board. On a touch screen, a second finger or Esc on a connected keyboard cancels an active drag without changing the board. Releasing a card outside the columns does not save a move. Editing from multiple server processes is not supported yet.

Run `DM_BINARY=./target/debug/dm node scripts/test-kanban-slow-move.cjs` to verify search focus and text through one saved move and a delayed refresh. In PowerShell, set `$env:DM_BINARY` to `dm.exe` first. The test starts a disposable board.

Run `DM_BINARY=./target/debug/dm node scripts/test-kanban-filter-during-move.cjs`
to check search, tag and priority filters together during one delayed move.
The test starts its own disposable board. It verifies that focus stays in
search, actions remain disabled while filtered, and reset/reload do not
replay the move or reorder hidden cards.

After a save, columns whose cards, order, and data have not changed keep
the same buttons and open details. Changed columns are rebuilt from the
full response. Stale-position checks and saved ordering are unchanged.
Check with `DM_BINARY=/path/to/dm node scripts/test-kanban-unchanged-column.cjs`.

To compare two builds without touching a project, run
`DM_BASELINE_BINARY=/path/to/baseline/dm DM_BINARY=/path/to/updated/dm node scripts/bench-kanban-browser.cjs`
with Playwright/Chromium. The script alternates the two executables across fresh
120- and 600-card boards and reports the browser timings for a complete DOM
and a shared move button. It also checks one write, exact persisted card data and
reload order. Each move is split into click-to-request, move response headers,
time until refresh, fetching and decoding the task list, and time from that
decoded result until the destination card is in the DOM. These markers use the
same browser fetch instrumentation in both builds. The last interval includes
client code and DOM updates, not an isolated rendering measurement.
These timings are not frame rates or a hardware performance claim.

`DM_BINARY=./target/debug/dm node scripts/test-kanban-late-focus.cjs` checks that a delayed move keeps focus on the same action on a different card. Its disposable board also verifies that the successful move is not replayed.

`DM_BINARY=./target/debug/dm node scripts/test-kanban-edit-focus.cjs` checks Tab and Enter on Edit on the same moving card. Opening and cancelling Edit must not replay the saved move.

`DM_BINARY=./target/debug/dm node scripts/test-kanban-escape-drag.cjs` starts its own disposable board and confirms that pressing Esc during a mouse drag sends no write.

![Actual Chromium: moving one card keeps focus on Edit on the other](../../assets/kanban-late-card-focus.webp)

![Board after moving cards and reloading](../../assets/kanban-ordered-move.png)

Long boards scroll vertically while dragging near the viewport edge. The highlighted insertion slot determines where the card is saved. Reduced-motion preference lowers the scroll speed; mobile layouts still offer explicit card buttons.

![Board after dragging through a long column](../../assets/kanban-edge-scroll.png)

An empty column shows a drop hint. Search does not change the saved order. These Chromium captures use disposable cards.

![Empty Done column with a visible drop hint](../../assets/kanban-empty-column.png)

![Mobile results with a separate empty-column hint](../../assets/kanban-search-mobile.png)

![Mobile board after reordering by the touch handle](../../assets/kanban-touch-reordered.webp)

Use “Move…” to select a destination and exact insertion point with the keyboard. Escape cancels an unsaved choice and returns focus to the trigger. On success, focus returns to the card in its new position. A failed save leaves the list unchanged and keeps the selected destination and error visible.

![Kanban dialog showing the destination and insertion point](../../assets/kanban-move-dialog.webp)

Cards with existing descriptions, labels or nonzero priorities show a collapsed Details section. Open it with the keyboard, mouse or touch. Opening it does not edit the card, write the project file or change the order. Search checks the title, description and each label separately. The separate **Label** list uses existing card labels (case-insensitive and Unicode-normalized) and can be combined with text search. The Priority list selects a numeric value or unprioritized cards and can be combined with text search and label. Clear all active filters to move or delete cards; filters never write to the board.

**Edit** remains available on filtered cards. It saves only the title (up to 512 UTF-8 bytes) and description (up to 4096 bytes), preserving the ID, position, labels and priority. If another tab changed the text, the form keeps your draft and blocks overwriting the newer text. Copy what you need and reopen the card.

If the response to Edit is lost, choose **Check status** before attempting to save again. The draft remains visible and read-only during uncertainty. The check uses only a fresh read: identical replacement text closes the dialog; unchanged original text enables a manual Save; any other text (or missing card) preserves the draft and prevents overwriting it. Cancel closes the draft and leaves the global **Refresh board** guard in place. No edit is replayed automatically. To reproduce in the isolated browser fixture, set `DM_BINARY` and run `node scripts/test-kanban-lost-edit-response.cjs`.

![Actual Chromium edit dialog with preserved draft and status check](../../assets/kanban-lost-edit-mobile.webp)

If the change was saved but the board could not show fresh data, choose **Refresh board**. It fetches the board again without resending your change or clearing filters. Expanded details stay open when the board updates in the same tab, including after a move; reloading the page resets them. If you focus Details on the moving card while the move is pending, focus stays on that control after the move.

![Actual local board: card editor in Chromium at 390 px](../../assets/kanban-card-edit-mobile.webp)

**Clear filters** clears the title query, label, and priority, then focuses the search box. It leaves the draft title and saved board alone. Escape in the search box clears only the title query. Enter in the search box with any active filter focuses Edit on the first visible match without opening it or saving anything. The jump button does the same, including with just a label or priority selected. It is disabled for zero results. With two or more matches, the adjacent last-result button focuses Edit on the last visible card; neither button saves data or opens the editor. With no matches, focus stays in search. Escape on a visible result’s card or Edit button returns to search without clearing filters. Use Up and Down on the card or Edit to focus the previous or next visible result, in board order. Home and End jump to the first and last visible result. Page Up and Page Down focus the first result in the previous or next matching column, skipping columns without matches. Navigation keeps focus on the card or its Edit button, whichever you started from. Left and Right keep the same visible row in the nearest matching column, or use its last result when it has fewer rows. At either end focus stays on that card. Ctrl+Shift+F focuses board search without clearing filters; it does not take focus from a text field or a dialog.

[Mobile browser capture of the last-result button](../../assets/kanban-touch-last-result.webp).

If a saved rename changes which cards match, the results update without clearing your search. The first- and last-result buttons target the updated list; using them does not save another change. If the last match leaves the list, focus returns to search so you can change the query.

[Mobile browser capture after Page Down: focus in Done, no matching cards in the skipped column](../../assets/kanban-filter-columns-mobile.webp).

[Chromium capture at 390 px: Clear filters is available on mobile](../../assets/kanban-clear-filters-mobile.webp).

[Actual Chromium at 390 px: jump to the first filtered card](../../assets/kanban-jump-results-mobile.webp).
[Actual Chromium at 390 px: Enter focuses Edit with only a priority filter](../../assets/kanban-filter-enter-mobile.webp). Run `DM_BINARY=./target/debug/dm node scripts/test-kanban-filter-enter.cjs` to reproduce without changing a real board.
[Actual Chromium at 390 px: Escape returns to search with the priority filter still active](../../assets/kanban-return-focus.webp).
[Actual Chromium at 390 px: ArrowDown focuses Edit on the second visible result](../../assets/kanban-arrow-results.webp).
[Focus after pressing End](../../assets/kanban-end-result.webp).

[Actual 390 px Chromium capture with an active label filter](../../assets/kanban-tag-filter-mobile.webp). If another tab removes the selected label, the filter stays active until you clear it or select another label.
[Chromium capture at 390 px: label and priority applied together](../../assets/kanban-priority-filter-mobile.webp).
[Actual description and label search at 390 px](../../assets/kanban-metadata-search-mobile.webp): CAFÉ finds two cards through separate metadata fields.

[Actual 390 px Chromium capture: a deleted last label remains selected](../../assets/kanban-missing-tag-mobile.webp). With Playwright and Chromium installed, run `DM_BINARY=./target/debug/dm node scripts/test-kanban-missing-tag.cjs` (set `DM_BINARY` to the built executable on Windows). It starts its own temporary board and two browser tabs.

![Live local board: legacy card details opened at 390 px](../../assets/kanban-card-details.webp)

![Actual Chromium capture at 390 px: Details stays focused after the card moves](../../assets/kanban-move-details-focus.webp)

Search matches card titles, descriptions and labels case-insensitively and shows visible/total counts. An empty column is marked differently from a column with no matching cards. While searching, card moves and deletion are disabled to preserve unambiguous positions. Press Escape in the search field (or clear it) to restore all cards and their saved order without rewriting the board. For the 104-card browser scenario, start a separate empty loopback board on port 19120 and run `node scripts/test-kanban-search.cjs`.
For a 1,000-card stress check, start a fresh empty board and set `DM_BOARD_SEARCH_SIZE=1000` before running the script again. It reports median and maximum search handler and DOM time, not frame rate.


When the board refreshes, card DOM nodes remain attached only when their content and movement positions are unchanged. Other cards are rebuilt with current actions. Check retained Details, unique accessible labels and exact saved order after two moves and reload: `DM_BINARY=./target/debug/dm node scripts/test-kanban-row-reuse.cjs`.

![Real Chromium screenshot: two filtered results out of 104 cards at 390 px](../../assets/kanban-search-mobile.webp)

Browser check: run `dm board 19117` in a new empty temporary directory. With Playwright and Chromium installed, run `node scripts/test-kanban-browser.cjs` from the repository. Run `node scripts/test-kanban-touch.cjs` against a separate empty board for real touch events. For the keyboard dialog, start `dm board 19119` in another empty directory and run `node scripts/test-kanban-move-dialog.cjs`. All three checks create their own cards and refuse a nonempty board. Switching back to the current column in the keyboard dialog restores the original position and sends no write.

To check a conflicting precise move, set `DM_BINARY` to the built executable and run `node scripts/test-kanban-dialog-stale-position.cjs`. The script creates its own empty loopback board. If the target card moves in another tab, the dialog reloads the choices without retrying the rejected write. Select a new position to save.

If another tab deleted the card, the move is not retried. The board refreshes the list, closes the stale dialog, and returns focus to the add-card field. Run the two-tab check with `node scripts/test-kanban-missing-move-card.cjs` and `DM_BINARY`. If the refresh also fails, the dialog stays open and asks the user to reload the page.

![Add-card focus after the other tab deleted the move source](../../assets/kanban-deleted-move-focus.webp)

Legacy storage check: run `node scripts/test-kanban-legacy-board.cjs ./target/debug/dm` after building the CLI (use `target/debug/dm.exe` on Windows). The script launches its own loopback instance and old-format fixture. A real write failure must leave both the UI and original file untouched. A precise retry must preserve IDs, descriptions, tags, priorities and all other card positions after reload. The on-disk checksum format is unchanged and detects accidental corruption; it is not authentication. The same browser check verifies that Escape discards a changed draft and returns focus to the card on a 390 px viewport, without a save request.

If another tab changes the selected card position, a conflict reloads the board contents without retrying the write. The move dialog lists updated positions and focuses the position control; choose again or press Escape. Run `node scripts/test-kanban-two-tabs.cjs` against a fresh board on port 19121. It also checks that two overlapping edits preserve both the saved text and the unsaved draft. To recover, copy what you need from the form, close it, reopen the refreshed card, and manually apply the chosen change. The browser test keeps the other tab’s title and checks that the new description survives a reload. It also verifies that a card renamed outside the active text filter returns focus to search and that clearing the filter restores the saved order without a write.

![The edit conflict retains the local draft](../../assets/kanban-edit-conflict.webp)

![Kanban move conflict after refreshing the current positions](../../assets/kanban-two-tabs-conflict.webp)

The add-form browser regression starts its own `dm board` child from a temporary directory, uses an isolated loopback port, and removes the fixture afterward. It never accepts an existing board URL. With Playwright and Chromium installed in your test environment, run `node scripts/test-kanban-queued-draft.cjs` from the repository root with `DM_BINARY` set to the tested executable. `DM_CHROMIUM_PATH` is optional. The test checks that a rejected save keeps the draft and never auto-retries.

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
