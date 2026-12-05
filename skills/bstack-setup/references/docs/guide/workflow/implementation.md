# Workflow: Implementation, tickets, and stopping points

Part of [Project workflow](../workflow.md). Read this document once tickets are approved
and implementation is authorized.

## Implementation modes and test gate

After `tickets/` are published, **stop before implementation** so the owner selects one of
three execution modes (all using `tdd`). Honor the owner's choice; if asked to recommend,
explain the work and token tradeoff:

- **`/implement` (direct in-session):** implement tickets sequentially in the current
  session without per-ticket subagents. Best for a single task, tightly coupled files, or
  saving repeated-context tokens.
- **`/implement-spec` (native subagents):** parallel unblocked frontier tickets within the
  active harness. Fresh implementer subagents work in isolated worktrees, and a merger
  subagent integrates them on the integration branch before running full tests.
- **`/implement-crew` (mixed local + external crew):** runs `implement-spec` while
  dispatching frontier tickets or exploration to external agents (`codex`, `agy`,
  `claude`) in isolated worktrees and live Herdr tabs alongside local work.

Each subagent, external helper, and merger starts with fresh context by default (reusing
an external helper's warm tab for a closely coupled next-wave ticket requires owner
approval). External helpers edit only code, tests, and their own ticket file (never
`spec.md`) and record their runner/model in ticket `Comments` so post-implementation
Expert Review avoids the family that actually wrote the code. Retain completed tickets,
and get owner permission before removing worktrees, branches, or external helper tabs.

The **test gate** verifies every promised behavior works and relevant suites pass. Run the
complete change review after all implementation tickets finish, not after every ticket.
Commit verified tickets or coherent groups and continue without asking at each routine
step.

## Work through a ticket

Tickets use `to-tickets`'s native `<local-ticket-template>` (`# <NN>: <Title>`, `What to
build`, `Blocked by`, `Status`, acceptance checkboxes, and a link to `../spec.md`). Do not
add a `## Context` section duplicating spec paths or decisions, and do not create
administrative gate-only tickets that build no behavior.

1. **Read acceptance criteria.** Use the test approach agreed in `spec.md`. If a criterion
   cannot be met as written or two requirements contradict each other, stop and ask the
   owner rather than weakening acceptance or deciding silently. Record the owner's answer
   in `spec.md` and correct the overruled text.
2. **Test the behavior, then implement it.** For new behavior or a bug fix, observe the
   test fail before the change and pass after it. For behavior-preserving refactors,
   existing or characterization tests may suffice (name them in the ticket). For compiler,
   bytecode, or binary transformations, verify both preserved program behavior and the
   intended transformation effect, individually and in supported combinations.
3. **Run relevant checks.** Run tests the ticket adds or touches (and do the same after
   review repairs). Run the full local suite in the default configuration once per change,
   after the last ticket and before code review. Do not repeat locally configurations CI
   already runs (other build configurations, sanitizers, simulators); run one locally only
   to diagnose its CI failure. Any check CI cannot run runs when relevant code changes and
   once on the landing candidate. Establish the root cause of any failure before editing
   code.
4. **Record the result concisely.** Update the ticket's `Status` and check off every
   satisfied acceptance checkbox. Keep `## Comments` to 1–5 lines covering final test
   counts, CI build reference, any `Untested paths: ... / why acceptable` note, and
   non-obvious pitfalls; omit trial logs.
5. **Commit and continue** with the next unblocked ticket.

Every test must verify observable behavior (return value, specific error, state change, or
artifact output) and fail when that behavior is removed. Documentation and configuration
changes use checks suited to them (link validation, schema/config loading) without
unrelated product suites.

## CI during implementation

Once remote CI exists, push the working branch after each coherent group of tickets (or
after a lightweight task's local checks pass) and continue without waiting synchronously
when other work remains. Diagnose any CI failure before fixing it. Stop to ask the owner
about code review once local checks pass without waiting for a trailing CI build; fix any
CI failure reported during review alongside review findings. Normal branch pushes need no
approval and do not replace the [CI gate](review-and-landing.md#ci-gate).

## Execution notes and probes

Keep raw logs and throwaway experiments in session scratch space, never in tracked files.
Commit a reproducible program whose output backs a recorded decision: as a regression test
in the owning suite when later changes depend on it, otherwise under `probes/`
(`work-docs/<change>/probes/` or beside the research note) with a short header naming what
it proves, the command, the toolchain, and the observed output.

Record out-of-scope problems in `work-docs/backlog.md` with context and evidence, or in
the relevant iteration plan when already scheduled.

## Decisions made in implementation

When implementation or a review repair settles a point not covered in `spec.md` (or
`task.md`), handle it by impact:

1. **Internal implementation detail** (leaves design, contracts, and goals unchanged):
   implement directly without editing `spec.md` or asking the owner.
2. **Finding that shakes the approved design or goals** (approach fails, architecture
   invariant breaks, or acceptance criterion cannot be met): stop and ask the owner
   immediately ([Stopping points](#stopping-points)).
3. **Open point with real behavioral or external consequences** that does not overturn the
   design (such as behavior on a missing optional input): choose, record in `spec.md` or
   `task.md` marked `(pending owner confirmation)`, and continue.
   [Final acceptance](review-and-landing.md#final-acceptance) presents every pending item
   for confirmation.

Ask immediately when a new user-facing name arises
([Grill questions](planning.md#grill-questions)). When uncertain between categories, treat
the decision as the heavier kind.

## Stopping points

After implementation starts, routine coding, testing, in-scope `Blocker` repairs within an
approved review stage, and working-branch commits continue without further prompts. Stop
and consult the owner for:

- before starting each review stage (spec design review and post-implementation code
  review), to confirm whether to run it and which runner(s), model(s), and effort(s) to
  use;
- a finding that shakes the approved design or goals, an architecture conflict, a review
  fix that noticeably complicates the architecture, or scope expansion;
- contradictory requirements in `spec.md` or `tickets/`, a weaker acceptance criterion, or
  required verification that cannot run;
- a new user-facing name;
- exhausted review rounds: **even when full autonomous execution is authorized, never
  exceed the 2-round hard cap on spec design review or code review**; stop and bring
  unresolved blockers after Round 2 to the owner;
- landing on `main`, pushing `main`, force pushes, or any destructive or hard-to-reverse
  action.
