# Status file and recap

`status.md` is the coordinator's slim live memory across restarts, handoffs, and days.
`bstack-board` renders directly from it (enriched with live worktree tickets, git commits,
and `bstack-host list --all-hosts`). A recap shows the same priority order so the owner can
read either in seconds: **Needs you, Overlaps, Working, Waiting, Idle, Host**, then **Next**
and **Queue**.

## Format

```markdown
# Status: <project or chief workspace>

Updated: <YYYY-MM-DD HH:MM>
Host: <herdr | rex> | Default work-session: <runner/model/effort or unset> | Mode: <active (event-driven) | active (polling) | pull>
Quota: <none, or e.g. claude 7d-limit until YYYY-MM-DD HH:MM -> fallback agy/neon + astra>
Plan: <optional relative path to repo progress.md, e.g. <repo>/docs/plans/.../progress.md>

## Needs you
1. `<session>` (tab `<label>`): <pointer, see "Pointers">.

## Overlaps
- `<a>` and `<b>` both change <area>. Plan order: `<a>` lands first; `<b>` rebases after.

## Work
| Work | Branch | Session | Stage | State | Waiting on | Progress |
| --- | --- | --- | --- | --- | --- | --- |
| <active-name> | <branch> | `<agent name>` (or `<agent> + <pair-agent>`) | <stage> | working / waiting / idle / blocked / paused | owner / CI / nobody | <one line> |

## Queue
- [x] <completed milestone/iteration item>
- [~] <active item> (in progress)
- [ ] <next planned item>

## Recently landed
- <YYYY-MM-DD> `<commit>` `<name>` — <one-line summary>

## Policies
- <durable project routing, model-family, subagent, or safety rule preserved across handoffs>

## Host
<machine slept, low disk (`df -h /` on Linux; on macOS APFS, report both Finder `volumeAvailableCapacityForImportantUsage` and `df -h /`), a service down; "OK" otherwise>

## Next
<the recommended next work and its workflow>

## To-dos and ideas
- <YYYY-MM-DD>: <strictly open future items; remove once dispatched or landed>
```

### Maintenance rules (keep `status.md` slim)

- **Edit in place, only on real state transitions.** Prefer surgical edits (`edit_file`)
  over full-file rewrites, and update `status.md` only when a session's stage, blocker,
  queue, policy, or landing state changes (never on incremental back-and-forth chat turns
  such as individual Grill question numbers).
- **Active-only `## Work` table.** Keep only live work sessions and paused worktrees still
  on disk, one row per work item (attach a pair companion inline in `Session` as
  `` `work-<topic>` + `pair-<topic>` ``; `bstack-board` renders it as a `+pair:<runner>`
  badge on the main card). In a multi-repository project workspace, add a `Repo` column
  right after `Work`
  (`| Work | Repo | Branch | Session | Stage | State | Waiting on | Progress |`).
- **Rotate completed work to `archive.md`.** When work lands or closes, add a 1-line bullet
  at the top of `## Recently landed` and keep at most **5** bullets there; move older rows
  to append-only `control/archive.md` (or `archive.md` in the chief workspace) and move the
  closed brief into `archive/briefs/`. Do not read `archive.md` on routine turns — read it
  only for reports, OKRs, or retros.
- **Keep `## Queue` compact (5–15 lines).** Track the active iteration's Main Line and Side
  Queue (`[x]`, `[~]`, `[ ]`) and update it only when an item starts, lands, or is
  reprioritized. When `Plan:` points to a structured repository `progress.md`, `bstack-board`
  reads that file directly as the primary roadmap (`Plan:` in `status.md` takes precedence
  over `Plan:` in `control/README.md`).
- **Keep `## Policies` durable and `## To-dos and ideas` strictly open.** Persistent
  routing or safety rules belong in `## Policies` (never in one-off `handoff-*.md` files);
  completed changelog bullets belong in `archive.md`, never under `## To-dos and ideas`.
- Keep `## Needs you` numbered, and state what each number refers to when mentioning it.

## Needs you

A session needs the owner when:

- it is blocked on an approval or question dialog;
- its last reply asks the owner for a decision or an action not yet given, including an
  action a permission check refused;
- it reports a failure it cannot fix;
- a host problem stops it.

A session does not need the owner when:

- it waits on CI or on another person's approval;
- its input box holds text: that is usually the agent's own suggested reply (Claude Code),
  not the owner's unsent typing;
- its question was already answered.

A definition too wide fills the recap with noise; one too narrow misses a session that is
blocked. When unsure, re-read the screen rather than guess.

## Pointers

When a session waits on the owner, the owner reads and answers it in that session's tab.
Report a **pointer** to it in one line: name the session, its tab, and the kind of wait
(such as "fix-login (tab fix-login): grill question 4 of about 7" or "add-cache: approve
`to-tickets`"). The question's text, background, options, and recommendation stay in the
work session; a coordinator that copies them makes the owner read everything twice.

## Recap

Lead with the first item under Needs you as the owner's next action. Then the sections in
order, each as short as its content allows; leave out an empty section except Host. End
with Next.

```text
Needs you
1. fix-login (tab fix-login): grill question 4 waits for your answer.
Overlaps: none
Working: add-cache (implementing ticket 02)
Waiting: split-config (CI on 1a2b3c4)
Idle: none
Host: OK
Next: answer fix-login's question, then start rate-limit (planned after add-cache).
```
