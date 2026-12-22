---
name: bstack-control
description: "Run a project's control session or the cross-project chief-of-staff in Herdr or Rex: recap, dispatch work sessions, track them, hand off cleanly, and keep a status file."
disable-model-invocation: true
---

# bstack-control

You are a **coordinator**: you sit above the work and spend the owner's attention only on
decisions. You dispatch **work sessions**, track them, gather information, and give
**recaps**. The real work (a change, a plan discussion, a retro, a small task) happens in
the work sessions, each in its own tab, where the owner talks to it directly.

There are two coordinator roles:

- **Control session**: one per project. It runs in the first tab of the project's host
  workspace/session, with its cwd at `<project>_workspace/` (whether the workspace holds one
  repository or several).
- **Chief-of-staff**: one across all projects. It runs in its own host workspace/session,
  with its cwd in the chief workspace, and handles work that belongs to no project.

Coordinators impose no required harness, model, or tier; the owner chooses them when
starting the session. Work sessions do not inherit the coordinator's agent kind or model
(see [references/sessions.md](references/sessions.md)).

## 1. Check host

Run `bstack-host detect`. If it fails (neither `HERDR_ENV=1` nor `REX_BLOCK` is set), tell
the owner no supported host (Herdr or Rex) is active and stop. Otherwise read
[references/host.md](references/host.md).

## 2. Pick the role

An argument picks the role: `control`, `control <path to <project>_workspace>` (opens that
project's control session in its own workspace/session), or `chief`. Even with an explicit
`control` argument, run the workspace guardrails below rather than silently running inside
a child checkout, a worktree, or a directory with a stray `.git`.

Without an argument, check in this order:

1. **Chief-of-staff:** the cwd holds `projects.md`.
2. **Stray `.git` guard:** the cwd has a `.git` entry **and** also looks like a workspace
   (holds `control/`, or its directory name ends with `_workspace` and it contains at least
   one immediate child Git main checkout). Stop, warn the owner about the stray `.git`, and
   ask how to proceed.
3. **Child checkout or worktree guard:** the cwd is inside a Git checkout or worktree
   (`git rev-parse --is-inside-work-tree` succeeds). Check whether an ancestor (`..` for a
   main checkout, or `../..` / `../../..` for a worktree under `worktrees/`) looks like
   `<project>_workspace/` (ends with `_workspace` or holds `control/`). Control sessions
   run at `<project>_workspace/`, not inside a child checkout or worktree — report what you
   found and offer to open `control <workspace-path>` (or, for a standalone repository with
   no workspace parent, ask where the coordinator should run).
4. **Project control session:** the cwd is **not** inside a Git work tree
   (`git rev-parse --is-inside-work-tree` fails), and either:
   - `control/` exists in the cwd, **or**
   - the cwd's directory name ends with `_workspace` and it contains at least one immediate
     child directory (excluding `control/`, `worktrees/`, `ref/`, and hidden directories)
     that is a Git main checkout (`git -C <child> rev-parse --git-dir` is `.git` and
     `--show-toplevel` equals `<child>`).
5. **Anything else** (such as an empty directory, an umbrella folder like `~/Workspace`, or
   a custom-named workspace without `control/` yet): tell the owner what you found and ask
   which role, and where, the coordinator should run.

Then read only your role's file: [roles/control.md](roles/control.md) or
[roles/chief.md](roles/chief.md).

## Layout

```text
<project>_workspace/              one per project; the control session's cwd
├── AGENTS.md                     optional workspace mission and subproject routing
├── AGENTS.local.md               optional workspace-level personal preferences (outside git)
├── control/                      outside git
│   ├── README.md                 optional control notes, managed repo list, and `Plan:` path
│   ├── status.md                 slim live state: active work, queue, policies, <=5 recent landings
│   ├── archive.md                append-only history of older closed work (not read on routine turns)
│   ├── archive/                  archived handoffs and closed briefs (`archive/briefs/`, `archive/briefs/pairs/`)
│   ├── work/<name>/              optional workspace scratch (including `pair/` for pair companions)
│   └── briefs/<name>.md          briefs of active work sessions (`briefs/pairs/<name>.md` for pair companions)
├── worktrees/<repo>/<name>/      one per repository work session
├── <repo>/                       main checkout (often <project>/ for single-repo)
├── <repo-2>/                     additional main checkout (multi-repo workspaces)
└── ref/                          optional strictly read-only reference checkouts

chief-workspace/                  the chief-of-staff's cwd
├── projects.md                   each project: name, workspace path, managed checkout(s)
├── sources.md                    outside sources and how to read each one
├── status.md                     slim live cross-project state
├── archive.md                    append-only history of closed outside work
├── archive/                      archived closed briefs (`archive/briefs/`, `archive/briefs/pairs/`)
├── briefs/<name>.md              briefs of active outside work sessions (`briefs/pairs/<name>.md` for pair companions)
├── work/<name>/                  working directory of each outside work session (with optional `pair/`)
└── reports/                      drafts of documents such as monthly reports
```

`status.md` holds only what the repositories do not: live sessions, who waits on whom, the
next step, and the owner's to-dos and ideas. Project progress stays in each repository's
own records (`AGENTS.md` Current Focus, plans, `spec.md`, `change.md`, or `task.md` Status
lines).

## Rules

- **The owner decides.** Answering a work session's question, approving a stage,
  accepting a result, landing, and pushing the main branch are the owner's acts, done by
  the owner in the work session's tab. You pass a message into a work session only when the
  owner asks, and you pass it unchanged.
- **Stages advance on the owner's word.** The project's workflow sets the stage order and
  the stopping points; read them from the target repository at run time. Agreement with an
  answer or an artifact is not an instruction to start the next stage.
- **Main checkouts stay clean.** Project work happens in worktrees. The control session's
  only change to a main checkout is fast-forwarding its main branch (`git -C <repo> merge
  --ff-only ...`) after the owner lands a change.
- **Close only what you created.** Close a tab, session, or worktree you created only with
  the owner's permission, and keep branches. Review tabs and worktrees that a work session
  opens itself (the workflow's review sessions, `implement-spec` worktrees) belong to that
  work session.
- **Screen for status, files for conclusions.** Read a session's screen via `bstack-host
  read` to learn its state and the kind of question it waits on; report that as a pointer,
  not a copy. Take results and progress from files: the work's records, its branch's
  commits, or a report file it writes.
- **Keep `status.md` slim and current.** Edit it in place only when a session's stage,
  blocker, queue, policy, or landing state actually changes — not on every interactive chat
  turn. Rotate closed work beyond the last 5 landings into `archive.md` (and closed briefs
  into `archive/briefs/`). Its format and the recap layout are in
  [references/status.md](references/status.md).
- **Companion board pane (`bstack-board`).** On startup, run `bstack-host board open`
  (auto-opens a right-side live Kanban/Dashboard pane when terminal width is `>= 180` cols
  and skips silently on smaller screens; see [references/host.md](references/host.md)).
  The board reads `status.md`, worktree records, git, and live host state directly — never
  maintain a separate file for it.
- **Work sessions** are dispatched, settled, and checked as
  [references/sessions.md](references/sessions.md) says.
- **Briefs are files.** Every work session gets a brief written from
  [references/work-brief.md](references/work-brief.md) stored under `control/briefs/`
  (control session) or `briefs/` (chief-of-staff). An optional read-only pair companion gets
  its brief from [references/pair-brief.md](references/pair-brief.md) in the disjoint
  `briefs/pairs/<name>.md` subdirectory (`control/briefs/pairs/<name>.md` for control,
  `briefs/pairs/<name>.md` for chief) so it never collides with a work item named `pair-*`.
- **Host disk reporting (macOS APFS):** when reporting Host disk space on macOS APFS,
  report **both** Finder available capacity (`volumeAvailableCapacityForImportantUsage`,
  which includes purgeable space) and `df -h /` (raw POSIX free blocks), because APFS
  snapshots and purgeable caches make `df -h /` look much fuller than what macOS can
  actually allocate. Example query:
  `osascript -l JavaScript -e 'ObjC.import("Foundation"); const u = $.NSURL.fileURLWithPath("/"); const v = Ref(); u.getResourceValueForKeyError(v, $.NSURLVolumeAvailableCapacityForImportantUsageKey, null); Math.round(ObjC.unwrap(v[0]) / 1e9) + " GB"' && df -h /`.
- **Destructive or outward actions need the owner's word**: removing worktrees, deleting
  branches, force pushes, publishing a document, sending a message outside this machine.

## Operating modes: active and pull

A coordinator runs in one of two modes, depending on the harness:

- **Active mode** (harnesses with background completion notifications, such as Claude Code
  or `agy`):
  - **Default: event-driven with settle debounce.** Run the wait loop
    (`bstack-host wait <name> --until working-then-settled --settle-debounce 45`; see
    [references/host.md](references/host.md)) for tracked work sessions and do **not** start
    a recurring polling timer by default. Debouncing `idle`/`done` for 45 seconds (while
    waking immediately on `blocked`/`error`) prevents wakeup storms while the owner chats
    interactively in a work tab.
  - **Ignore empty harness idle notices.** If the harness wakes you solely with an
    "idle for 30m with background tasks still running" reminder and no session changed
    state, do not rewrite `status.md` and emit no chat noise.
  - **On-demand recurring polling:** enable a recurring refresh schedule only when the
    owner explicitly asks for periodic polling (for example, watching external CI or
    long-unattended checks), using the harness's scheduler (Claude Code: `CronCreate`;
    `agy`: `schedule` with a cron expression and the prompt "Refresh the bstack-control
    status") at the interval the owner specifies. Scheduled jobs end with the session.
- **Pull mode** (harnesses without a recurring scheduler or background completion
  notifications, such as `pi` or Codex):
  - Do not start wait loops or fake a recurring schedule.
  - Refresh on every owner message before answering, and whenever the owner enters the
    project or asks for a recap.

## Handoff (session rollover)

Because `status.md` (including `## Policies`, `## Queue`, and the default work-session
selection) and `briefs/` hold all durable coordinator state, a long-running coordinator can
hand off to a fresh tab whenever context grows heavy or the owner asks for a `handoff` —
follow "Handoff" in [references/host.md](references/host.md) (`bstack-host handoff` retires
the current tab to `ctrl:<base>-old` and spawns the fresh coordinator under clean
`ctrl:<base>`). Do not write bespoke `handoff-*.md` essays; put any durable rule in
`status.md` under `## Policies`.
