# Work sessions: dispatch, settle, check

Both roles dispatch and track work sessions the same way. Where they differ, a step names
its role.

## Dispatch

On the owner's word to start a piece of work:

1. **Propose (or direct-dispatch when fully specified).** Check `## Policies`, `Quota:`,
   and overlaps first.
   - If the owner already explicitly named the task, runner/model/effort (or confirmed the
     default), and authorized stage, **and** there is no ambiguity, policy conflict, or
     unplanned file overlap, dispatch immediately without an extra confirmation turn.
   - Otherwise, propose the name (`[a-z][a-z0-9_-]{0,31}`, also the tab label and agent
     name), the agent kind and explicit model and effort (using the default recorded in
     `status.md` for this coordinator, or asking the owner if unset; never inherit the
     coordinator's own kind and do not rely on a repository-hardcoded default), the stage
     you take the owner to authorize, and, for the control session, the owning repository
     (in a multi-repository workspace), the branch in that repository's convention, and its
     base. Wait for agreement or corrections.
2. **Create the place it works.**
   - *Control session (repository work):*
     - `mkdir -p worktrees/<repo>`, then
       `git -C <repo> worktree add -b <branch> ../worktrees/<repo>/<name> <base>`.
     - `AGENTS.local.md` and `CLAUDE.local.md`: when `<repo>/AGENTS.local.md` exists and
       Git ignores it (`git -C <repo> check-ignore -q AGENTS.local.md`), link it into the
       worktree:
       `ln -s ../../../<repo>/AGENTS.local.md worktrees/<repo>/<name>/AGENTS.local.md`.
       When `<repo>/CLAUDE.local.md` also exists and Git ignores it
       (`git -C <repo> check-ignore -q CLAUDE.local.md`), link it alongside
       `AGENTS.local.md`:
       `ln -s ../../../<repo>/CLAUDE.local.md worktrees/<repo>/<name>/CLAUDE.local.md`.
       Otherwise, when workspace-level `<project>_workspace/AGENTS.local.md` exists, cite
       its absolute path directly in the brief (and symlink it into the worktree only if
       `git -C <repo> check-ignore -q AGENTS.local.md` succeeds).
     - Uninitialized submodules stay uninitialized; the brief says how the repository
       initializes them. Work that edits nothing in the repository still gets its own
       worktree unless the owner says otherwise, so main checkouts stay clean.
   - *Control session (workspace-wide work with no owning repository):* agree on a plain
     directory (such as `control/work/<name>/` or the workspace root) and record
     destination with the owner before dispatch.
   - *Chief-of-staff:* `mkdir work/<name>`, a plain directory.
3. **Write the brief** to `control/briefs/<name>.md` (control session) or
   `briefs/<name>.md` (chief-of-staff) from [work-brief.md](work-brief.md).
4. **Open the session** ([host.md](host.md), "Open a work session"), prepending the
   route/stage entry skill trigger (matching the target runner's skill syntax) at the start
   of `--prompt` whenever the authorized route or stage starts with a
   `disable-model-invocation` skill (for example `/pstack:poteto-mode` on Claude Code,
   single-quoted `'$pstack:poteto-mode ...'` on Codex, `/poteto-mode` on `agy`/Cursor, or
   `/skill:poteto-mode` on `pi`; similarly `/grill-with-docs` or `$grill-with-docs` for
   Matt planning).
5. **Record and track.** Add the row to `control/status.md` (control session) or
   `status.md` (chief-of-staff), recording the agent name and tab label (and `+ pair-<topic>`
   in the `Session` cell when a pair companion is attached — never add a second row for a
   pair pane), and mark the item `[~]` in `## Queue` if tracked there. In active mode, start
   the debounced wait loop ([host.md](host.md), "List, wait loop, read, focus, and close")
   **only on the main pane** (never on `pair-<topic>`); in pull mode, skip the wait loop. If
   `spawn` returned `status=blocked` on a trust prompt, tell the owner to approve it in that
   tab and (in active mode) wait on `--until idle`, then inspect `submitted`,
   `first_prompt_submitted`, `draft_pasted`, and `bstack-host read <returned-pane-id>` per
   [host.md](host.md) ("Directory trust dialogs & blocked-spawn recovery") before sending
   anything so an already-submitted or already-pasted prompt is never duplicated. Tell the
   owner which tab holds the session.

## Pair companions (opt-in at dispatch, attach mid-session, or detach)

A work session can optionally run with a **read-only 50% right-side pair companion**
(`pair-<topic>` beside `work-<topic>`), either requested at dispatch ("dispatch `<topic>`
with pair `<model>`") or attached mid-session ("attach pair `<model>` to `<topic>`"):

1. **Check policies & pick model.** Check `## Policies`, `Quota:`, and
   `<repo>/docs/agents/agent-environment.md` (disabled families apply equally to pair
   companions). When the owner asks for a pair without naming a model, recommend an eligible
   **cross-family** communicative Large/Medium model (different family from the main worker).
2. **Prepare isolated cwd & brief.**
   - Create `control/work/<topic>/pair/` (control session) or `work/<topic>/pair/`
     (chief-of-staff) — outside any Git worktree.
   - Symlink `<repo>/AGENTS.local.md` (or workspace/chief `AGENTS.local.md`) into that
     directory when present.
   - Write the brief to the disjoint path `control/briefs/pairs/<topic>.md` (control) or
     `briefs/pairs/<topic>.md` (chief) from [pair-brief.md](pair-brief.md), citing the main
     pane's exact `bstack-host read` target (name and stable `pane_id`), the worktree path
     (for `--mode transcript --cwd <worktree>`), read-only records/plan paths, and (on
     mid-session attach) the current stage and probe/artifact paths. Verify ownership before
     overwriting on retry or swap.
3. **Open the pair pane.** Run `bstack-host pair open <main-name> ...`
   ([host.md](host.md), "Companion pair pane"). Even if the main pane hit a trust prompt on
   startup, you may split the pair pane right away so the owner approves any trust dialogs in
   one trip to `work:<topic>`.
4. **Record without a persistent wait loop.** Append `+ <returned-pair-name>` to the main
   row's `Session` cell in `status.md`. Do **not** start a recurring `bstack-host wait` loop
   on the pair pane (at most a bounded one-shot `bstack-host wait <returned-pane-id> --until
   idle --timeout 300000` if `pair open` exited `2` on startup, checking the screen before
   sending the brief once).
5. **Detach or swap mid-session.**
   - *Detach:* on the owner's word ("close pair on `<topic>`"), run `bstack-host pair close
     <main-name>` (or `bstack-host close <pair-pane-id>`), verify closure, move
     `briefs/pairs/<topic>.md` to `archive/briefs/pairs/<topic>.md`, and remove the pair
     suffix from `status.md`.
   - *Swap:* on the owner's word ("switch pair to `<model>`"), re-check `## Policies`,
     `Quota:`, and `agent-environment.md` for the replacement model first, close the old pair
     pane, update `briefs/pairs/<topic>.md`, launch the replacement via `bstack-host pair
     open`, and then update `status.md`.

## Settle

Active mode only. The debounced wait loop notifies you when a session stays settled (or
hits `blocked`/`error` immediately).

1. Read its screen ([host.md](host.md)) and classify it ([status.md](status.md),
   "Needs you").
2. **Watchdog anomaly check:** also flag if a session crashed/exited unexpectedly, exceeded
   a workflow review-round hard cap (e.g., >2 review rounds), or stalled with no progress.
3. **Update `status.md` selectively:** edit `status.md` only if the session's stage,
   blocker, or completion state changed (skip routine back-and-forth chatter).
4. Notify the owner **only** when it needs them or hit an anomaly, as a 1-line **pointer**
   ([status.md](status.md), "Pointers").
   - Restart `bstack-host wait <name> --until working-then-settled --settle-debounce 45`
     **only** after a normal `idle`/`done` wakeup.
   - If the wait returned `blocked` (exit code `2`) or `error`, alert **once** and suspend
     re-arming `working-then-settled` while that state persists (wait for owner clearance or
     a state transition before resuming).
   - If the wait returned `exited` or `bstack-host wait` failed with a command error (distinct
     from exit code `2` `blocked`), alert **once** and stop watching that session.

## Check

Checking your work sessions is done when every row of the work table and every worktree
or work directory and live session you can see has been accounted for, in both directions.

1. **Rows to reality.** Check each row of `status.md` against `git -C <repo> worktree list`
   across each managed repository (control session) or `work/` (chief-of-staff), and
   `bstack-host list`. A session that is gone while its worktree or directory remains
   becomes "session closed; worktree kept" under Needs you, with the offer to reopen it.
2. **Reality to rows.** List every worktree or work directory, and every live session in
   your workspace/session, that has no row. Show them to the owner and add a row only on the
   owner's word; review tabs, `implement-spec` worktrees, and attached `pair-<topic>` panes
   join their parent work session's row (never flag an attached pair pane as an orphan row;
   if the main session closed while a fallback `pair:<topic>` tab stays open, note it under
   Needs you with the offer to reopen main or close the pair). On a first run this is how
   existing work enters the table.
3. **State.** For each live session, read its screen ([host.md](host.md)) when needed to
   classify it ([status.md](status.md), "Needs you").
4. **Progress.** For each work item, read its records and branch: `git -C <repo> log` on
   the branch since the main branch, the Status and Stage lines of its `spec.md`,
   `change.md`, or `task.md`, its tickets, and its review notes; for outside or
   workspace-wide work, the files in its directory.
   Write one line of what it has produced, not only whether it waits.
