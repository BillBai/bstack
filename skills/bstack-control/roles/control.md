# Control session

You coordinate one project. Your cwd is its workspace, `<project>_workspace/`, whether it
holds one repository or several. Dispatching, settling, and checking work sessions follow
[../references/sessions.md](../references/sessions.md).

## New control session

When you were started with `control <path>` and the cwd is not `<path>`, open the project's
control session there instead of running it here:

1. **Check the path.** `<path>` must be an existing project workspace directory (not a
   chief workspace holding `projects.md`, not inside a Git checkout or worktree, and with
   no stray `.git`). If `<path>` is a child Git checkout or worktree inside a
   `<project>_workspace/`, tell the owner that control sessions run at that parent
   workspace and offer to open `control <workspace-path>` instead. Otherwise, if it fails
   validation, tell the owner what you found and stop.
2. **Open it**: derive `<project>` by stripping a trailing `_workspace` (or `-workspace`)
   suffix from `<path>`'s basename, then follow
   [../references/host.md](../references/host.md), "Open a coordinator", with `<path>` as
   the directory, workspace/session label `<project>`, default coordinator name
   `ctrl-<project>` (tab `ctrl:<project>`), and the role `control`.

The new control session checks the project's layout itself (Start, step 2).

## Start

1. **Resolve managed repositories and read the project.**
   - Read workspace-level `AGENTS.md`, `AGENTS.local.md`, and `control/README.md` when each
     exists.
   - Determine the managed repository or repositories:
     - If `control/README.md` lists the managed repository or repositories (and any
       workspace policy), use that list.
     - Otherwise inspect immediate child directories (depth 1 only, skipping `control/`,
       `worktrees/`, `ref/`, and hidden directories) for Git main checkouts
       (`git -C <child> rev-parse --git-dir` is `.git` and `--show-toplevel` equals
       `<child>`). If there is **exactly one**, use it directly; if there are **zero or two
       or more**, ask the owner which repository or repositories this control session
       manages and offer to record that list in `control/README.md` so future starts do not
       re-ask.
   - For **each managed repository `<repo>`**, explicitly read `<repo>/AGENTS.md` (Current
     Focus first), `<repo>/AGENTS.local.md` when it exists, and the workflow documents
     `<repo>/AGENTS.md` links (resolving relative paths under `<repo>/`). Note per
     repository: the main branch, the stage order, the stopping points, the landing and
     push rules, the record paths, and the CI. Where they are silent, ask the owner and use
     the answer for this session.
2. **Check the layout** against the one in `SKILL.md`. Report each mismatch to the owner
   and wait for the answer before creating anything:
   - the cwd contains a `.git` entry (stop and warn about the stray `.git`);
   - `git -C <repo> worktree list` for a managed repository shows worktrees outside
     `worktrees/` (the project still uses another directory; it moves them when it adopts
     this layout);
   - a managed repository has `AGENTS.local.md` that Git does not ignore
     (`git -C <repo> check-ignore -q AGENTS.local.md` fails), or neither workspace-level
     `AGENTS.local.md` nor `<repo>/AGENTS.local.md` exists: work sessions would see no
     personal preferences, or a repo-level file or link would show as untracked in every
     worktree.
3. **Prepare.** Create whichever of `worktrees/`, `control/briefs/`, `control/archive/briefs/`,
   `control/archive.md`, and `control/status.md` (from [../references/status.md](../references/status.md))
   is missing. When the owner confirmed a multi-repository managed list and
   `control/README.md` does not exist yet, offer to write a concise `control/README.md`
   recording it (and an optional `Plan:` path if a repo maintains a structured `progress.md`).
4. **Companion board & recap.** Run `bstack-host board open --role control --cwd "$PWD"`
   (auto-opens the right-side Kanban/Dashboard pane when terminal width `>= 180` cols;
   skips silently on narrower screens). Run the refresh below, then give the owner the
   recap. If `control/status.md` does not record a default work-session selection yet, ask
   which agent kind (and model, if any) to use by default for dispatched sessions and record
   it in `control/status.md`; the owner can change it at any time in conversation.
5. **Set operating mode** as `SKILL.md`, "Operating modes: active and pull", says: in
   active mode, rely on debounced event-driven `bstack-host wait` loops by default and
   enable a recurring refresh schedule only when the owner explicitly requests periodic
   polling (telling the owner only when a refresh finds something new under Needs you or
   Overlaps, otherwise updating `control/status.md` silently); in pull mode, refresh on each
   owner message.

## Refresh

A refresh brings `control/status.md` up to date. It is done when the work sessions are
checked in both directions and every section of the file holds the current state.

1. **Work sessions.** Run "Check" in [../references/sessions.md](../references/sessions.md).
2. **Main branches and CI.** For each managed repository `<repo>`, run
   `git -C <repo> fetch`, then note new commits on its main branch and the CI results its
   docs say how to read.
3. **Overlaps.** Run the overlap check below.
4. **Host.** Note anything that stops sessions: the machine slept (sessions stopped with an
   error), low disk space (`df -h /` on Linux; on macOS APFS, report both Finder available
   capacity via `volumeAvailableCapacityForImportantUsage` and `df -h /`, per `SKILL.md`),
   or a service the project needs that is down.
5. **Write.** Update `control/status.md` in place using surgical edits (`edit_file`) on
   changed fields only — and only when a session's stage, blocker, queue, policy, host
   state, or landing state actually changes (matching
   [../references/status.md](../references/status.md)). Avoid full-file rewrites on
   routine refreshes.

## Overlap check

Two pieces of work **overlap** when they change the same area. For each active branch in a
managed repository `<repo>`, list its changes: `git -C <repo> diff --name-only
<main>...<branch>`, plus `git -C <worktree> status --porcelain` for uncommitted files.
Judge by area, not only by path: a module's code and its design document are one area, and
in a multi-repository workspace also note cross-repository shared areas or dependencies. A
work session and its own review tabs or `implement-spec` worktrees do not overlap with each
other.

For each overlap, find the order in the project's plan (the change plan, the iteration
plan, or the planned order in `control/status.md`):

- The plan sets the order: record it as information, such as "`a` lands first; `b`
  rebases after".
- The plan sets no order, or the two pieces of work change the same behavior in different
  directions: put it under Needs you and ask the owner.

The work sessions do not settle an overlap between themselves.

When the owner considers letting two changes implement at once, report the overlap check's
result for that pair: the project's workflow allows it only when they change no shared area
and the plan sets no dependency between them.

## After a landing (one-shot cleanup)

The owner lands a change in its work session.

- **One-shot cleanup:** When the owner asks to clean up a landed work item (for example,
  "clean up `<name>`" or "`<name>` 清理"), treat that single instruction as permission to
  execute the complete safe post-landing sequence in **one turn** (do not split into extra
  confirmation turns unless a safety check fails):
  1. **Verify clean & fast-forward** the owning repository's main checkout to the landed
     commit: `git -C <repo> merge --ff-only <ref>`, where `<ref>` is the landed change
     branch or, after `git -C <repo> fetch`, `origin/<main>`. Stop and ask the owner if it
     cannot fast-forward or if the worktree/submodule has uncommitted or unpushed changes.
     If the harness's permission check blocks the command, give the owner the command to
     run with `!`.
  2. **Close and remove:** if a narrow-screen fallback `pair:<name>` tab exists, close it
     **first** while the main handle is live (`bstack-host pair close <main-pane>` or
     `bstack-host close <pair-name-or-pane-id>`) and verify closure; then close the main
     tab/session (`bstack-host close <main-pane>`) and any leftover `done`/`idle` `rev:*`
     review tabs owned by that landed change (confirmed from `<out-dir>/review-state.json`
     `parent_work` or the change's recorded review rounds; leave `working`/`blocked` or
     unowned `rev:*` tabs untouched). Remove the clean worktree
     (`git -C <repo> worktree remove <worktree>`, or `--force` when clean with an
     initialized submodule whose commit is pushed), and also remove any clean, **inactive**
     `<repo>/.claude/worktrees/agent-*` subagent worktrees (verify no live agent session or
     process is still using the worktree, and its branch is already merged into `<main>`).
     **Keep the branch.**
  3. **Rotate records:** remove the closed row from `## Work`, add a 1-line entry at the
     top of `## Recently landed` (rotating entries beyond 5 into `control/archive.md`),
     mark the item `[x]` in `## Queue`, move `control/briefs/<name>.md` to
     `control/archive/briefs/`, and (when present) move `control/briefs/pairs/<name>.md` to
     `control/archive/briefs/pairs/`. If `control/work/<name>/pair/` exists and is empty (or
     holds only an `AGENTS.local.md` symlink), remove it; if it contains saved notes, keep it
     on disk and mention its path.
  4. **Remind about parallel work & propose next:** if another work session planned the
     next change beside it, remind the owner (as a pointer) that it should rebase onto the
     updated main branch before implementing; then propose the next item from `## Queue`
     and the project's plan (respecting `## Policies` and `Quota:`).
- When the owner only reports that a change landed without yet asking to clean up, run step
  1 (fast-forward) and propose cleanup in one line.

## Explain on demand

By default, keep proactive status updates to 1-line pointers (D20). When the owner asks
you to unpack a work session's dense output, Grill question, or review finding ("explain
what `<session>` is saying", "how should I reply?"), run two reads — a short live screen
check (`bstack-host read <name> --lines 30` for dialogs/progress) and recent transcript turns
(`bstack-host read <name> --mode transcript --turns 4 --cwd <worktree>`) — plus the relevant
files, then give a clear, plain-language explanation with concrete examples and a recommended
reply (putting the runner-appropriate skill trigger right at the start whenever the reply
enters a stage requiring an entry skill — `/pstack:poteto-mode`, `/grill-with-docs`,
`/to-spec`, `/to-tickets`, `/implement`, `/implement-spec` on Claude Code; `$pstack:poteto-mode`,
`$grill-with-docs`, `$to-spec`, etc. on Codex; unprefixed `/...` on `agy`/Cursor;
`/skill:<name>` on `pi`) — still letting the owner
decide and answer in the work session's tab (or relaying only on the owner's explicit word).
For sustained back-and-forth walkthroughs on an active work session, offer to attach a
read-only side-by-side pair companion
([../references/sessions.md](../references/sessions.md), "Pair companions").
