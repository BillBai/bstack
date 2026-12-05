# Project workflow

This document is the routing entry for how `<project-name>` plans, implements, verifies,
reviews, and lands work. Matt Pocock's engineering skills and `pstack` (`/poteto-mode`)
provide templates and playbooks; this workflow defines track selection, human gates,
record ownership, and review caps. Read only the phase sub-document that matches your
current stage.

## Stage router

| Stage / need | Read |
| --- | --- |
| Milestone or iteration planning, Discussion, Grill, `spec.md`, Spec Design Review, Tickets, or Briefing | [`workflow/planning.md`](workflow/planning.md) |
| `/implement`, `/implement-spec`, `/implement-crew`, working a ticket, test gate, probes, or stopping points | [`workflow/implementation.md`](workflow/implementation.md) |
| Code review (`bstack-review`), `review.md` template, CI gate, acceptance (`bstack-check-acceptance`), landing, or Retro | [`workflow/review-and-landing.md`](workflow/review-and-landing.md) |

## 1. Planning levels and records

| Level | Typical scale | Purpose | Primary records |
| --- | --- | --- | --- |
| Project | Multi-quarter | Stage sequence, goals, repository boundaries | `docs/plans/roadmap.md` |
| Milestone | ~2–3 months | Goals, non-goals, acceptance criteria, overall design, iteration breakdown | `docs/plans/m<n>-<slug>/` |
| Iteration | ~2 weeks (~10 changes) | Scope, acceptance criteria, technical design, ordered change breakdown | `docs/plans/m<n>-<slug>/i<n>-<slug>/` |
| Change | ~1 hour to ~1 day | Prototypes/research, lightweight tasks, or full changes | `research/` or `docs/topics/`; `work-docs/<change>/` (`task.md` or `spec.md` + `tickets/` + `review.md`) |
| Retro | End of iteration or milestone | Whole-codebase review, bug audit, refactoring triage, workflow review | `retro.md` at iteration or milestone level |

Current system design, parts, boundaries, and invariants live in
[`docs/arch/architecture.md`](../arch/architecture.md). Update it in the same change when
the architecture changes.

### Plans directory layout and record ownership

```text
docs/plans/
├── roadmap.md
└── m<n>-<slug>/
    ├── milestone.md, iteration-plan.md, progress.md
    ├── design/, research/, retro.md
    └── i<n>-<slug>/
        ├── iteration.md, change-plan.md
        └── design/, research/, retro.md
```

Create optional files and subdirectories (`design/`, `research/`, `retro.md`,
`progress.md`, `change-plan.md`) only when needed. Superseded documents move to
`docs/archive/`.

- **Where decisions live:** do not create a separate `decision-log.md`. Record scope and
  acceptance decisions in `roadmap.md`, `milestone.md`, or `iteration.md`; architecture
  tradeoffs in `design/` (and `docs/adr/` when [domain.md](../agents/domain.md) ADR
  criteria hold); change-scoped choices in `spec.md` or `task.md`. Preserve verbatim owner
  decisions and corrections in their original language; when the owner only accepts a
  recommendation, record that without quoting.
- **`progress.md`:** records start date, landing/end date, calendar duration, and links
  only (never intermediate stages, person-hours, or summed parallel durations).
- **`AGENTS.md` Current Focus:** single routing entry naming the active milestone, current
  iteration, and current change (noting that in-flight records live on its branch). It
  carries no stage text; `Status` and `Stage` at the top of `spec.md` or `task.md` are the
  only record of a change's stage.

## 2. Starting and resuming work

Start every session by reading `AGENTS.md` **Current Focus**, the linked milestone and
iteration documents, and active `work-docs/` records. Resume from repository files rather
than chat history.

Inspect `git status` and the current branch before editing. Start each code change on its
own branch from the agreed base, preserve unrelated uncommitted edits, and place parallel
worktrees in `<project>_workspace/worktrees/<repo>/<name>/`.

Project skill configurations:

- [issue-tracker.md](../agents/issue-tracker.md) — `work-docs/` layout and status fields.
- [triage-labels.md](../agents/triage-labels.md) — canonical triage labels.
- [domain.md](../agents/domain.md) — `GLOSSARY.md` and ADR conventions.
- [agent-environment.md](../agents/agent-environment.md) — runner, model, effort, and
  `bstack-review` dispatch.

Use installed original skills (`mattpocock-skills` and `pstack`); never copy them into the
repository. Skills declaring `disable-model-invocation: true` (`grill-with-docs`,
`to-spec`, `to-tickets`, `implement`, `implement-spec`, `implement-crew`, `talk-to`,
`poteto-mode`, `interrogate`) stay out of automatic tool lists by design. Once the owner
authorizes a stage or track, read its `SKILL.md` directly and follow it. Skill
availability never authorizes advancing stages.

## 3. Choosing the execution track

Match each task to one of three tracks:

1. **Prototype or research:** empirical probe, design comparison, or primary-source
   investigation before production code is committed.
   - Run `/poteto-mode` (`Prototype` or `Investigation`) or Matt Pocock's `prototype` /
     `research` skill. Keep throwaway experiments in session scratch space (commit a
     reproducible probe under `probes/` only when a recorded decision rests on its output).
   - Capture the question, reproduction command, measured evidence, and recommendation in
     `research/<slug>.md` or `docs/topics/<slug>.md`. Create no `work-docs/` directory and
     run no review stage.
2. **Lightweight task:** focused bug fix, small feature, tool/script improvement, or local
   refactor that changes no public API, wire/package format, or core architecture
   invariant.
   - Create a branch and write the top of `work-docs/<change>/task.md` (`Status`, `Stage`,
     `## TL;DR` with problem, intended behavior, and `Out of scope`) before editing code.
   - Execute with `/poteto-mode` (`Bug fix`, `Feature`, or `Refactoring`) with three
     overrides: (1) skip Cursor-only steps (`/deslop`, `control-ui`, `Opening a PR`) and
     run this repository's checks and CI; (2) select subagent models via `/setup-pstack`
     or [agent-environment.md](../agents/agent-environment.md); (3) keep human gates
     before code review and before landing.
   - Complete the single file `task.md` (under ~40 lines; optional `## Decisions`,
     `## Verification`, `## Review`; no `spec.md`, `tickets/`, or separate `review.md`),
     run `bstack-check-acceptance work-docs/<change>/`, pass the CI gate, and open the
     acceptance report with the **three-part background structure** (current code behavior
     -> existing problem -> how this change fixes it, plus a one-line flow sketch) before
     waiting for the owner's landing instruction.
3. **Full change (Matt Pocock workflow):** cross-module vertical slice, core architecture
   change, or change to a public API, format, or ABI contract.
   - Uses `work-docs/<change>/` (`m<x>-i<y>-<slug>` inside an iteration, `m0-i0-<slug>`
     before M1, or a descriptive slug outside an iteration) and proceeds through
     [`workflow/planning.md`](workflow/planning.md),
     [`workflow/implementation.md`](workflow/implementation.md), and
     [`workflow/review-and-landing.md`](workflow/review-and-landing.md).

## 4. Autonomous execution guardrail

Even when the owner authorizes full autonomous execution (for example, "execute the
remaining stages end-to-end"), **never exceed the hard cap of 2 rounds for spec design
review and 2 rounds for post-implementation code review**. If blockers remain unresolved
after Round 2 of either stage, stop and bring the dispute to the owner. Landing on `main`,
pushing `main`, force pushes, and destructive actions always require explicit owner
instruction.
