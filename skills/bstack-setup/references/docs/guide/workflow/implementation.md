# Workflow: Matt route implementation, tickets, and stopping points

Part of [Project workflow](../workflow.md). Read this document once tickets are approved
and implementation is authorized on the Matt Pocock formal route.

## Implementation modes and test gate

After the owner approves the plan and ticket breakdown, honor the owner's chosen execution
mode (all using Matt's `tdd` skill at the testing seams pre-confirmed in `spec.md`
`Testing Decisions`):

- **`/implement` (direct in-session):** default when a change is mostly sequential, shares
  files or interfaces, or shares a heavy build tree where separate worktrees would trigger
  cold rebuilds.
- **`/implement-spec` (native subagents):** tickets whose blockers allow genuine parallel
  work across independent build streams or disjoint modules. Implementer subagents work in
  separate worktrees and branches, and a merger subagent integrates their work on the
  integration branch before running the test gate there. Skip `implement-spec`'s draft PR
  and ready-for-review steps because `<project-name>` tracks changes in local `work-docs/`
  and lands via [Landing](review-and-landing.md#landing).
- **`/bstack-imp-crew` (mixed local + external crew):** runs `implement-spec` while
  dispatching frontier tickets or exploration to external agents (`codex`, `agy`,
  `claude`) in isolated worktrees and live Herdr or Rex tabs alongside local work.

**Native `/code-review` runs automatically.** Let `/implement` and `/implement-spec`
execute Matt's built-in same-family two-axis `code-review` (`Standards` and `Spec`, kept
as separate unmerged axes) and apply confirmed fixes without pausing to ask first. Pass
`work-docs/<change>/spec.md` explicitly when invoking `code-review` (its default lookup
checks only `docs/`, `specs/`, and `.scratch/`), and fix confirmed documented-standard
violations and Spec gaps without blindly refactoring for non-blocking Fowler code-smell
heuristics. Keep review-repair passes in the current hot worktree when helpful to avoid
cold rebuilds.

Optional `pstack` tools may be used during Matt implementation without switching routes:
maintain `work-docs/<change>/decisions.tsv` via `show-me-your-work` on long multi-ticket
runs, or run `interrogate` before Expert review when high-risk runtime, concurrency, or
compiler invariants warrant runnable adversarial checks.

For `/implement-spec` and `/bstack-imp-crew`, the existing change branch is the integration
branch. Make the approved spec and tickets available from that branch before dispatch.
Distinguish **before-start dependencies** (upstream code or contracts needed to begin
writing) from **before-acceptance dependencies** (upstream behavior needed only to verify
the integrated result): start a ticket only after its before-start blockers are complete,
coordinate shared files and build outputs before parallel work, and mark a ticket complete
only after every dependent behavior is verified on the integration branch. If an upstream
ticket reopens, note on downstream tickets which verifications must rerun. The test gate
applies to the integrated result; a passing ticket branch alone does not show that its
merge works.

Each subagent, external helper, and merger starts with fresh context by default (reusing
an external helper's warm tab for a closely coupled next-wave ticket requires owner
approval). External helpers edit only code, tests, and their own ticket file (never
`spec.md`) and record their runner/model in ticket `Comments` so any subsequent Expert
review avoids the family that actually wrote the code. Retain completed tickets. After a
`/implement-spec` subagent branch is merged and verified on the integration branch, the
primary agent may remove clean `.claude/worktrees/agent-*` worktrees it created; top-level
change worktrees, branches, and external helper tabs require the owner's permission before
removal.

The **test gate** verifies that the change delivers what it promised and that relevant
suites pass. Commit verified tickets or coherent groups and continue without asking at
routine steps.

## Work through a ticket

Tickets use `to-tickets`'s native `<local-ticket-template>` (`# <NN>: <Title>`, `What to
build`, `Blocked by`, `Status`, acceptance checkboxes, and a link to `../spec.md`). Do not
add a `## Context` section duplicating spec paths or decisions, and do not create
administrative gate-only tickets that build no behavior.

1. **Read acceptance criteria.** Use the test seams confirmed in `spec.md`
   `Testing Decisions`. If a criterion cannot be met as written or two requirements
   contradict each other, stop and ask the owner rather than weakening acceptance or
   deciding silently. Record the owner's answer in `spec.md` and correct the overruled text.
2. **Test the behavior, then implement it.** Drive Matt's `tdd` skill at the agreed seams.
   For new behavior or a bug fix, observe the test fail before the change and pass after
   it. For behavior-preserving refactors, existing or characterization tests may suffice
   (name them in the ticket). For compiler, bytecode, or binary transformations, verify
   both preserved program behavior and the intended transformation effect, individually
   and in supported combinations.
3. **Run relevant checks.** Run targeted tests the ticket adds or touches (and do the same
   after review repairs). Run the full local suite in the default configuration once per
   change, after the last ticket and before landing (it may run in the background while
   overlapping read-only review, Expert review confirmation, or record updates). Do not
   repeat locally configurations CI already runs (other build configurations, sanitizers,
   simulators); run one locally only to diagnose its CI failure. Any check CI cannot run
   runs when relevant code changes and once on the landing candidate. Establish the root
   cause of any failure before editing code.
4. **Record the result concisely.** Update the ticket's `Status` and check off every
   satisfied acceptance checkbox. Keep `## Comments` to 1–5 lines covering final test
   counts, CI build reference, any `Untested paths: ... / why acceptable` note, and
   non-obvious pitfalls; omit step-by-step trial logs.
5. **Commit and continue** with the next unblocked ticket.

Every test must verify observable behavior (return value, specific error, state change, or
artifact output) and fail when that behavior is removed. Documentation and configuration
changes use checks suited to them (link validation, schema/config loading) without
unrelated product suites.

## CI during implementation

**Do not sit idle while remote CI or a full local test suite runs.** Keep advancing
non-conflicting work in parallel:

- **During implementation:** once remote CI exists, push the working branch after each
  coherent group of tickets passes and continue working on the next unblocked ticket,
  probes, or record updates while light CI runs in the background.
- **Around full local tests and review:** run the full local suite or remote CI in the
  background while overlapping read-only work — Matt's native `code-review`, asking the
  owner about optional Expert review, running a read-only Expert review against a pinned
  commit, updating `spec.md` records, or running non-CI platform/device checks beside
  remote CI. Avoid mutating source files that an in-flight local build or test is actively
  compiling.

Follow branch builds according to harness capabilities: active harnesses with background
completion notifications (such as Claude Code and `agy`) can watch builds in the
background (stopping any lingering watcher before waiting on the owner); pull-mode
harnesses (such as Codex and `pi`) check build status before the next push and before
review. Diagnose any failed build before fixing it; normal working-branch pushes need no
approval and do not replace the final [CI gate](review-and-landing.md#ci-gate).

## Execution notes and probes

Keep raw logs and throwaway experiments in build outputs or session scratch space, never
in tracked files. Commit a reproducible program whose output backs a recorded decision: as
a regression test in the owning suite when later changes depend on it, otherwise under
`probes/` (`work-docs/<change>/probes/` or beside the research note) with a short header
naming what it proves, the command, the toolchain, and the observed output. Generated
outputs are not committed.

Record out-of-scope problems in `work-docs/backlog.md` with context and evidence, or in
the relevant iteration plan when already scheduled.

## Decisions made in implementation

When implementation or a review repair settles a point not covered in `spec.md` (or
`change.md`), handle it by impact:

1. **Internal implementation detail or behavior-preserving fix** (leaves design,
   contracts, and goals unchanged): implement directly without writing it back into
   `spec.md` or `change.md`, marking it `pending owner confirmation`, or asking the owner.
   Measure local tool or compiler facts immediately rather than leaving them unconfirmed.
2. **Finding that shakes the approved design or goals** (approach fails, architecture
   invariant breaks, or acceptance criterion cannot be met): stop and ask the owner
   immediately ([Stopping points](#stopping-points)).
3. **Open point with real behavioral or external consequences** that does not overturn the
   design (such as behavior on a missing optional input): choose, record it once in
   `spec.md` (or `change.md`) marked `(pending owner confirmation)` (link to it from
   tickets rather than duplicating the marker), and continue. Bring accumulated
   unconfirmed external decisions to the owner early if several pile up, and confirm every
   remaining one at [Final acceptance](review-and-landing.md#final-acceptance).

Ask immediately when a new user-facing name arises
([Grill questions](planning.md#grill-questions)). When uncertain between categories, treat
the decision as the heavier kind.

## Stopping points

After implementation starts, routine coding, testing, Matt's built-in same-family
`code-review` and its fixes, in-scope `Blocker` repairs within an approved Expert review,
and working-branch commits continue without further prompts. A test that fails at first
calls for diagnosis, not escalation. Stop and consult the owner for:

- before starting an optional external cross-family Expert review, to confirm whether to
  run it and which eligible runner(s), model(s), and effort(s) to use;
- a material unresolved requirement or design decision;
- a finding that shakes the approved design or goals, an architecture conflict, a review
  fix that noticeably complicates the architecture, or scope expansion;
- contradictory requirements in `spec.md` or `tickets/`, a weaker acceptance criterion, or
  required verification that cannot run;
- a new user-facing name;
- exhausted external review rounds (the
  [2-round hard cap](../workflow.md#4-autonomous-execution-guardrail) — bring unresolved
  blockers after Round 2 to the owner);
- landing on `main`, pushing `main`, force pushes, or any destructive or hard-to-reverse
  action.
