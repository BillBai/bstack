# Host mechanics for coordinators (`bstack-host`)

Coordinators run inside either **Herdr** (`HERDR_ENV=1`) or **Rex** (`REX_BLOCK` set),
using the unified `bstack-host` CLI so workflows stay identical across both hosts.

| Concept | Herdr | Rex UI / CLI | Naming format |
| --- | --- | --- | --- |
| Project container | `workspace` | Session (`rex new`) | `<project>` or `chief` |
| Task tab | `tab` | Tab / `window` (`rex window new`) | `<type>:<topic>` (`ctrl:`, `work:`, `rev:`, `crew:`, `drive:`) |
| Terminal pane / agent | `pane` / agent | Pane / `block` (`$REX_BLOCK`) | sanitized `<type>-<topic>` (e.g. `work-fix-login`) |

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
  prompt), notify the owner to approve it directly in that tab before sending the brief.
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

## List, wait loop, read, and close

- **List live sessions:** `bstack-host list` (current workspace/session) or
  `bstack-host list --all` (chief-of-staff across all projects); pass `--all-panes`
  to include unnamed/shell companion split panes in Rex.
- **Wait loop (active mode only):** run in a background shell:
  ```bash
  bstack-host wait <name> --until working-then-settled
  ```
  Restart after each wakeup while tracking the session. A session can become `working`
  without user input (idle compaction or its own background task finishing), so check its
  screen before reporting progress.
- **Read a screen:** `bstack-host read <name> --lines 40` (or `--mode visible` while
  actively streaming). Keep line counts modest so terminal dumps do not bloat context.
- **Resume after machine sleep (Claude Code):** if a session stopped with
  `"API Error: Your computer went to sleep mid-response"`, run
  `bstack-host send <name> "Continue the task."` and note the stop under Host in `status.md`.
- **Close a work session (owner permission only):** `bstack-host close <name>` (in Rex,
  closes the entire tab/window including any companion split pane). Leave review tabs or
  worktrees opened by a work session itself untouched unless asked.
- **Remove a worktree (owner permission only):** confirm the worktree and any initialized
  submodule are clean and submodule commits are on their remote; a worktree with an
  initialized submodule needs `git -C <repo> worktree remove --force <worktree>`.
