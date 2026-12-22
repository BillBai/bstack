# Project workflow

This document is the routing entry for how `<project-name>` plans, implements, verifies,
reviews, and lands work. Matt Pocock's engineering skills and `pstack` (`/poteto-mode` and
its companion skills) run in their native forms; this workflow defines only the project
overlay: execution-mode selection, the shared minimum change result, human authority
gates, CI/device gates, and review caps. Read only the phase sub-document that matches
your current stage. Runners, models, `pstack` harness mapping, and `bstack-host` /
`bstack-review` dispatch live in [agent-environment.md](../agents/agent-environment.md);
machine setup lives in [agent-setup.md](../agents/agent-setup.md).

## Stage router

| Stage / need | Read |
| --- | --- |
| Milestone or iteration planning, Matt formal route planning (`grill-with-docs`, `to-spec`, optional Spec Design Review, `to-tickets`) | [`workflow/planning.md`](workflow/planning.md) |
| Matt formal route implementation (`/implement`, `/implement-spec`, `/bstack-imp-crew`, test gate, CI during implementation, probes, stopping points) | [`workflow/implementation.md`](workflow/implementation.md) |
| pstack formal route (`/poteto-mode`, `architect`, `arena`, `figure-it-out`, `interrogate`, `show-me-your-work`, `change.md`) | [`workflow/pstack.md`](workflow/pstack.md) |
| External Expert review (`bstack-review`), `review.md` template, CI gate, final acceptance (`bstack-check-acceptance`), landing, Agent Retro, or Iteration Audit | [`workflow/review-and-landing.md`](workflow/review-and-landing.md) |

## 1. Planning levels, records, and minimum change result

| Level | Typical scale | Purpose | Primary records |
| --- | --- | --- | --- |
| Project | Multi-quarter | Stage sequence, goals, repository boundaries | `docs/plans/roadmap.md` |
| Milestone | ~2–3 months | Goals, non-goals, acceptance criteria, overall design, iteration breakdown | `docs/plans/m<n>-<slug>/` |
| Iteration | ~2 weeks | Scope, acceptance criteria, technical design, ordered change breakdown | `docs/plans/m<n>-<slug>/i<n>-<slug>/` |
| Change | One focused task or vertical slice | Research/prototypes, direct small fixes, or formal changes (Matt or pstack route) | `research/` or `docs/topics/` (research/prototypes); commit + acceptance report (direct small fixes); `work-docs/<change>/` (`spec.md` + `tickets/` + optional `review.md` for Matt, or `change.md` + optional `decisions.tsv` for pstack) |
| Audit / Retro | End of iteration, milestone, or session | Whole-codebase health audit (`retro.md`) and agent-environment retro (Matt `/retro`) | `retro.md` at iteration or milestone level |

Current system design, parts, boundaries, and invariants live in
[`docs/arch/architecture.md`](../arch/architecture.md). Update it in the same change when
the architecture changes.

### Shared minimum change result

Every product change — whether a direct small fix, a Matt formal change, or a `pstack`
formal change — must produce the same six pieces of information (split between the commit
message and acceptance report for a direct small fix so the tested commit does not need
amending after CI, in `spec.md` for a Matt change, or in `change.md` for a `pstack`
change):

1. **Product goal:** what observable capability or fix is delivered.
2. **Background and current problem:** relevant system context and why the change is needed.
3. **Architecture and technical decisions:** chosen shape, key tradeoffs, verbatim owner
   quotes beside owner-shaped decisions, and any post-approval external choice marked
   `(pending owner confirmation)`.
4. **Scope:** what is in scope, what is out of scope, and the acceptance criteria or done
   predicate.
5. **Verification evidence:** local tests, real-artifact checks, remote CI build reference
   and commit SHA (when remote CI exists), non-CI platform/device checks when applicable,
   and review verdict.
6. **Acceptance state:** current `Status` and `Stage` (or acceptance verdict for direct
   small fixes).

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
  criteria hold, reflected in `docs/arch/architecture.md`); change-scoped choices in
  `spec.md` or `change.md`. Preserve verbatim owner decisions and corrections in their
  original language beside the decision; when the owner only accepts a recommendation,
  record that without quoting.
- **`progress.md`:** records start date, landing/end date, calendar duration, and links
  only (never intermediate stages, person-hours, or summed parallel durations).
- **`AGENTS.md` Current Focus:** single routing entry naming the active milestone, current
  iteration, and current change (noting that in-flight records live on its branch). It
  carries no stage text; `Status` and `Stage` at the top of `spec.md` or `change.md` are
  the only record of a formal change's stage.

## 2. Starting and resuming work

Start every session by reading `AGENTS.local.md` (when present), `AGENTS.md` **Current
Focus**, the active change's records under `work-docs/` when present, and only the single
workflow sub-document for the current stage. Consult milestone/iteration overview docs by
section on demand rather than preloading full histories. Resume from repository files
rather than assuming prior chat history. Use Matt's `handoff` only when switching
harnesses, directories, or handing off mid-phase.

**Natural opening explanation (formal changes):** before diving into detailed design
questions or implementation on any formal change (Matt or `pstack`), open with a plain,
natural explanation of what the change aims to do, where it sits in the system, and the
background the owner needs to follow along — with a small diagram or concrete example when
helpful. Adapt naturally to the task rather than forcing a rigid fixed template; keep it
brief when the owner already stated the full context.

Inspect `git status` and the current branch before editing. Start each code change on its
own branch from the agreed base, preserve unrelated uncommitted edits, and place parallel
worktrees in `<project>_workspace/worktrees/<repo>/<name>/`.

Project skill configurations:

- [issue-tracker.md](../agents/issue-tracker.md) — `work-docs/` layout and status fields.
- [triage-labels.md](../agents/triage-labels.md) — canonical triage labels.
- [domain.md](../agents/domain.md) — `GLOSSARY.md` and ADR conventions.
- [agent-environment.md](../agents/agent-environment.md) — runner, model, effort, `pstack`
  harness mapping, and `bstack-host` / `bstack-review` dispatch.

Use installed original skills (`mattpocock-skills`, `pstack`, and `bstack`); never copy
them into the repository. Keep installed skill copies synchronized across active harnesses
([agent-setup.md](../agents/agent-setup.md#2-skills-and-helper-tools)). Skills declaring
`disable-model-invocation: true` (`poteto-mode`, `grill-with-docs`, `to-spec`,
`to-tickets`, `implement`, `implement-spec`, `bstack-imp-crew`) are invoked via each
harness's native trigger — slash commands (`/skill-name`, using plugin prefixes on Claude
Code where applicable such as `/pstack:poteto-mode`; unprefixed `/poteto-mode` on `agy`
and Cursor), `$` skill mentions on Codex (such as `$pstack:poteto-mode` or
`$grill-with-docs`, never `/` slash commands), or `/skill:<name>` on `pi` — by the owner
or by a coordinator's dispatch prompt. Do not bypass skill invocation by reading `SKILL.md`
manually off disk; if a session needs one of these entry skills and it was not invoked, ask
the owner (or coordinator) to trigger it.

## 3. Choosing the execution mode

Match each piece of work by its uncertainty and design needs rather than by ticket counts
or line-count thresholds:

1. **Prototype or research (no production code changes):** empirical probe, design
   comparison, or primary-source investigation that settles an open question before
   production code is written.
   - Run Matt's `prototype` / `research` or `pstack`'s `Prototype` / `Investigation`
     playbook, checking local reference checkouts first when present.
   - Keep throwaway experiments in session scratch space (commit a reproducible script
     under `probes/` only when a recorded decision rests on its output).
   - Capture the question, reproduction command, measured evidence, and recommendation in
     the owning plan's `research/<slug>.md` or `docs/topics/<slug>.md`. Create no
     `work-docs/` directory and run no review stage.
2. **Direct small fix:** straightforward bug fix, script tweak, test addition, or
   documentation edit with no design tradeoffs, no public API or wire/package format
   change, and no architecture invariant impact.
   - Work on a dedicated branch. Create **no `work-docs/<change>/` directory** and do not
     wrap the edit in `to-spec`/`to-tickets` or `/poteto-mode`.
   - Implement directly (with a failing-then-passing regression test for code behavior
     changes), run relevant local checks, and pass the
     [CI gate](workflow/review-and-landing.md#ci-gate) (exempt when all touched paths
     match the pipeline's ignore list).
   - Direct small fixes have no formal review stage by default; once checks pass, present
     a concise, plain-language acceptance summary covering the six shared minimum change
     result items — put goal, background, scope, decisions, and local checks in the commit
     message, and report the final tested commit SHA, CI build reference, and acceptance
     verdict in the acceptance report so the tested commit stays unchanged — then wait for
     the owner's instruction to land on `main`.
   - If even a small change involves behavioral tradeoffs or rationale future readers will
     need, route it as a formal change (Matt or `pstack`) so it leaves a durable record in
     `work-docs/<change>/`.
3. **Matt Pocock formal route (default for clear design direction):** formal product
   changes where requirements, user-facing interfaces, terminology, and independently
   verifiable vertical slices are best settled upfront with the owner.
   - Uses `work-docs/<change>/spec.md` + `tickets/` (`m<x>-i<y>-<slug>` inside an
     iteration, `m0-i0-<slug>` before M1, or a descriptive slug outside an iteration) and
     proceeds through [`workflow/planning.md`](workflow/planning.md),
     [`workflow/implementation.md`](workflow/implementation.md), and
     [`workflow/review-and-landing.md`](workflow/review-and-landing.md).
   - Individual `pstack` tools may be borrowed at any seam without switching routes:
     `prototype` or `architect` / `arena` when a technical fork cannot be settled on
     paper, `show-me-your-work` (`decisions.tsv`) on long multi-ticket runs, or
     `interrogate` when high-risk invariants warrant executable adversarial checks.
4. **pstack formal route (high technical uncertainty or complex orchestration):** formal
   product changes with major technical unknowns best settled through code, probes, and
   competing designs, complex refactors, performance work, root-cause hunts, or
   multi-unit autonomous execution.
   - Runs native `poteto-mode` under three project-overlay workflow constraints in
     [`workflow/pstack.md`](workflow/pstack.md): two human gates (pre-work discussion
     locking external behavior and key tradeoffs, then combined delivery / optional Expert
     review / landing and push approval), tiered pacing (parallel `high`-effort sub-groups
     with targeted checks; heavy gates, light CI, and concise
     `work-docs/<change>/change.md` rollups per macro unit), and hard workflow red lines
     only.

## 4. Autonomous execution guardrail

Even when the owner authorizes full autonomous execution (for example, "execute the
remaining stages end-to-end"), **never exceed the hard cap of 2 rounds for any external
cross-family review loop** (optional Spec Design Review or Expert Code Review). If
blockers remain unresolved after Round 2, stop and bring the dispute to the owner. Landing
on `main`, pushing `main`, force pushes, deleting remote refs, and other destructive or
hard-to-reverse actions always require explicit owner instruction.

Before pausing to wait for the owner's reply at any human gate, stop any lingering
background monitoring shell (such as a CI watcher or polling loop) so no stray background
process keeps the session in a working state.
