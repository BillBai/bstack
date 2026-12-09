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
4. **Open the session** ([host.md](host.md), "Open a work session").
5. **Record and track.** Add the row to `control/status.md` (control session) or
   `status.md` (chief-of-staff), recording the agent name and tab label, and mark the item
   `[~]` in `## Queue` if tracked there. In active mode, start the debounced wait loop
   ([host.md](host.md), "List, wait loop, read, focus, and close"); in pull mode, skip the
   wait loop. If `spawn` returned `status=blocked` on a trust prompt, tell the owner to
   approve it in that tab and (in active mode) wait on `--until idle` to deliver the brief
   automatically once approved. Tell the owner which tab holds the session.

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
   ([status.md](status.md), "Pointers"). Then restart the debounced wait loop.

## Check

Checking your work sessions is done when every row of the work table and every worktree
or work directory and live session you can see has been accounted for, in both directions.

1. **Rows to reality.** Check each row of `status.md` against `git -C <repo> worktree list`
   across each managed repository (control session) or `work/` (chief-of-staff), and
   `bstack-host list`. A session that is gone while its worktree or directory remains
   becomes "session closed; worktree kept" under Needs you, with the offer to reopen it.
2. **Reality to rows.** List every worktree or work directory, and every live session in
   your workspace/session, that has no row. Show them to the owner and add a row only on the
   owner's word; review tabs and worktrees a work session opened itself join that
   session's row. On a first run this is how existing work enters the table.
3. **State.** For each live session, read its screen ([host.md](host.md)) when needed to
   classify it ([status.md](status.md), "Needs you").
4. **Progress.** For each work item, read its records and branch: `git -C <repo> log` on
   the branch since the main branch, the Status and Stage lines of its `spec.md` or
   `task.md`, its tickets, and its review notes; for outside or workspace-wide work, the
   files in its directory.
   Write one line of what it has produced, not only whether it waits.
