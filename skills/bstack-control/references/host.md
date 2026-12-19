# Host mechanics for coordinators (`bstack-host`)

Coordinators run inside either **Herdr** (`HERDR_ENV=1`) or **Rex** (`REX_BLOCK` set),
using the unified `bstack-host` CLI so workflows stay identical across both hosts.

| Concept | Herdr | Rex UI / CLI | Naming format |
| --- | --- | --- | --- |
| Project container | `workspace` | Session (`rex new`) | `<project>` or `chief` |
| Task tab | `tab` | Tab / `window` (`rex window new`) | `<type>:<topic>` (`ctrl:`, `work:`, `rev:`, `crew:`, `drive:`, `pair:`) |
| Terminal pane / agent | `pane` / agent | Pane / `block` (`$REX_BLOCK`) | sanitized `<type>-<topic>` (e.g. `work-fix-login`, `pair-fix-login`) |

All runner CLI flags (`claude`, `codex`, `agy`, `cursor`, `pi`), `DISABLE_AUTO_UPDATE=true`,
and background launch (`--no-focus` / `--focus=false`) are handled by `bstack-host`.

## Check host

```bash
bstack-host detect
```

If it exits non-zero, tell the owner no supported host (Herdr or Rex) is active and stop.

## Open a work session

```bash
bstack-host spawn \
  --type work --label <topic> \
  --cwd <abs path to worktree or work dir> \
  --runner <kind> --model <id> --effort <level> \
  --add-dir <abs path to <project>_workspace> \
  --first-prompt "<optional AGENTS.local.md first prompt>" \
  --prompt "Read <brief path> and follow it."
```

- Omit `--effort` only for `cursor` (where effort is encoded in the model ID).
- Pass `--add-dir <project_workspace>` so worktree sessions can read `control/briefs/<name>.md`
  and workspace-level `AGENTS.local.md`.
- **Directory trust dialogs (strict):** never send keys to bypass a trust or approval
  prompt. If `bstack-host spawn` reports `status=blocked` (or a screen read shows a trust
  prompt), notify the owner to approve it directly in that tab, and in active mode start a
  background wait (`bstack-host wait <name> --until idle`) so that as soon as the owner
  approves the trust dialog manually, you can confirm readiness and deliver `"Read <brief
  path> and follow it."` without waiting for the owner to report back.
- **Check it arrived:** if unsure a freshly started agent received the prompt, run
  `bstack-host read <name> --lines 20` and resend via `bstack-host send <name> "<text>"`
  only if it did not appear.

## Open a coordinator (new project or chief)

```bash
bstack-host open-coordinator \
  --cwd <abs path to workspace> \
  --label <project or chief> \
  --runner <kind> --model <id> --effort <level> \
  --role <control|chief> \
  --first-prompt "<optional AGENTS.local.md first prompt>"
```

`bstack-host open-coordinator` refuses to open a duplicate if that workspace/session or
agent name is already live. Tell the owner to switch to `<label>`; your part ends there.

## Handoff (rollover inside the same workspace/session)

When this coordinator's context window gets heavy or the owner asks for a `handoff`:

1. Stop or cancel any outstanding background wait loops and recurring refresh jobs in this
   old coordinator first (so the old session cannot overwrite `status.md` after transfer),
   then flush the latest state, to-dos, default work-session selection, and operating mode
   into `status.md` (`control/status.md` or chief `status.md`).
2. Spawn a fresh coordinator tab in the **same** workspace/session (pick a fresh topic such
   as `<project>-2` or `chief-2`, formatted as `ctrl:<topic>`):
   ```bash
   bstack-host spawn \
     --type ctrl --label <project-2 or chief-2> \
     --cwd "$PWD" \
     --runner <coordinator-kind> --model <id> --effort <level> \
     --first-prompt "<optional AGENTS.local.md first prompt>" \
     --prompt "/bstack-control <role>"
   ```
   (Use `/skill:bstack-control <role>` when `--runner pi`.)
3. Confirm the new tab booted and read `status.md` (`bstack-host read <fresh-label> --lines 25`).
4. Stop starting new wait loops in the old session and tell the owner the new tab label;
   leave closing the old tab to the owner (or close only on their explicit word).

## Companion pair pane (`bstack-host pair`)

Attach, inspect, or close a read-only 50% right-side pair companion (`pair-<topic>`) beside
a work session (`work-<topic>`) in the same tab:

```bash
bstack-host pair open <main-pane> \
  --cwd <abs path to control/work/<topic>/pair or work/<topic>/pair> \
  --runner <kind> --model <id> --effort <level> \
  --add-dir <abs path to <project>_workspace> \
  --first-prompt "<optional AGENTS.local.md first prompt>" \
  --prompt "Read <pair brief path> and follow it."

bstack-host pair status <main-pane>
bstack-host pair close <main-pane>
```

- **Width guard & narrow fallback:** defaults to `--ratio 50 --min-cols 160 --on-narrow
  fallback-tab` (non-focusing `--focus=false` / `--no-focus`). On wide screens
  (`>= 160` cols), splits to the right inside `work:<topic>` keeping the tab label unchanged
  while naming the right pane `pair-<topic>`. On narrower screens, falls back to a sibling
  tab `pair:<topic>` (`placement=tab`) with a warning (pass `--on-narrow skip` to skip
  instead, or `--force` to split anyway).
- **Read-only boundary & CWD:** always pass an isolated plain `--cwd` outside any Git
  worktree (e.g., `control/work/<topic>/pair/`). For `codex`, `pair open` automatically
  omits `--add-dir` so repository/workspace paths are not marked writable under
  `workspace-write`; on runners without a write-root sandbox (`claude`, `agy`, `cursor`,
  `pi`), read-only isolation over repository files is behavioral via the isolated cwd and
  explicit brief rules.
- **Idempotent & safe:** calling `pair open` when a pair pane is already attached returns
  `status=already-open` (or `status=blocked` with exit code `2` if it is still waiting on a
  trust prompt, and fails cleanly if a `--keep-open` pair process exited). `pair close
  <main-pane>` (or `bstack-host close <pair-name>`) closes **only** the pair pane (or its
  confirmed sole-pane fallback `pair:<topic>` tab), leaving the main work session untouched.
- **Directory trust dialogs (strict):** never send keys to bypass a trust prompt. If
  `pair open` exits `2` (`status=blocked`), notify the owner to approve it in that tab; in
  active mode you may run a **one-shot, bounded** `bstack-host wait <returned-pane-id>
  --until idle --timeout 300000` (using the returned `pane_id`, not an untruncated guessed
  name), verify the dialog cleared and the brief was not already submitted via
  `bstack-host read <returned-pane-id> --lines 25`, deliver `"Read <pair brief path> and
  follow it."` once, and then stop watching the pair pane (the pair companion manages its
  own one-shot or opt-in watches on the main pane).

## Companion board pane (`bstack-board`)

Open, toggle, or close the right-side live Kanban/Dashboard pane in the coordinator's tab:

```bash
bstack-host board open --role <control|chief> --cwd "$PWD"
bstack-host board toggle --role <control|chief> --cwd "$PWD"
bstack-host board close
bstack-host board status
```

- **Auto-width guard:** `board open` defaults to `--ratio 45 --min-cols 180`: it splits on
  the right without stealing focus (`--focus=false` / `--no-focus`) on wide monitors
  (`>= 180` cols) and skips cleanly on narrower laptop screens (pass `--force` to open
  anyway).
- **Zero interference:** `bstack-host list` and target resolution automatically ignore the
  `bstack-board` pane (pass `--all-panes` to include it). `board close` closes only the
  board pane, leaving the coordinator running.

## List, wait loop, read, focus, and close

- **List live sessions:** `bstack-host list` (current workspace/session),
  `bstack-host list --all` (all workspaces on the active host), or
  `bstack-host list --all-hosts` (best-effort across both Rex and Herdr when both servers
  are running — recommended for `chief` and multi-host transitions); pass `--all-panes`
  to include unnamed/shell and companion board split panes in Rex.
- **Wait loop (active mode only):** run in a background shell:
  ```bash
  bstack-host wait <name> --until working-then-settled --settle-debounce 45
  ```
  Restart after each normal `idle`/`done` wakeup while tracking the session.
  `--settle-debounce 45` requires an `idle`/`done` state to persist for 45 seconds before
  waking the coordinator (resetting if the session resumes `working` during interactive owner
  Q&A), while `blocked` (exit code `2`) — and `error`/`exited` on Rex — wake immediately
  (`0s`). On `blocked` or `error`, alert **once** and suspend re-arming
  `working-then-settled` until the state clears; on `exited` or a failed `bstack-host wait`
  command (non-zero other than exit code `2` `blocked`), alert **once** and stop watching. A
  session can still become `working` without user input (idle compaction or its own
  background task finishing), so check its screen before reporting.
- **Send safely (`--if-settled`):** pass `--if-settled --json` on
  `bstack-host send <name> "<text>"` when relaying into an interactive session that should
  only receive input while `idle` or `done` (refuses without sending if the session resumed
  `working` or if the dialog check fails before typing; if a dialog or capture failure
  intervenes before Enter, withholds Enter and reports `submitted: false` and
  `text_typed: true`).
- **Read a screen or transcript:**
  - `bstack-host read <name> --lines 40` (or `--mode visible` while actively streaming) for
    live status, trust/approval dialogs, and in-flight output. Keep line counts modest so
    terminal dumps do not bloat context.
  - `bstack-host read <name> --mode transcript --turns 4 [--max-chars 4000] [--cwd <dir>]`
    to read recent `user`/`assistant` turns cleanly from the runner's local JSONL
    transcript (`claude`, `codex`, `agy`, `pi`, `cursor`), avoiding scrolled-up alternate
    screens, wrapped tables, and dim prompt suggestions. Automatically falls back to screen
    tail with a `[transcript unavailable ...]` header if a transcript cannot be resolved.
- **Focus a session tab:** `bstack-host focus <name>` (used by `bstack-board` on `Enter`;
  accepts agent name or pane/block ID on both hosts, plus tab/window label on Rex).
- **Resume after machine sleep (Claude Code):** if a session stopped with
  `"API Error: Your computer went to sleep mid-response"`, run
  `bstack-host send <name> "Continue the task."` and note the stop under Host in `status.md`.
- **Close a work session or pair pane (owner permission only):** `bstack-host close <name>`
  uses role-aware safe defaults across both Rex and Herdr:
  - `bstack-host close pair-<topic>` (or `bstack-host pair close <main>`) closes **only**
    the pair pane, keeping `work-<topic>` alive.
  - `bstack-host close work-<topic>` closes the whole tab/window when its only companions
    are `pair-*`, `bstack-board`, or unnamed shells (pass `--pane` to close only that pane,
    or `--tab` / the tab label `work:<topic>` to force closing the entire tab).
  - If the pair fell back to a sibling tab `pair:<topic>` on a narrow screen, close the
    pair **first** (while the main pane is still live: `bstack-host pair close <main-pane>`
    or directly `bstack-host close <pair-name-or-pane-id>`) before closing `work-<topic>`.
  - Leave review tabs or worktrees opened by a work session itself untouched unless asked.
- **Remove a worktree (owner permission only):** confirm the worktree and any initialized
  submodule are clean and submodule commits are on their remote; a worktree with an
  initialized submodule needs `git -C <repo> worktree remove --force <worktree>`.
