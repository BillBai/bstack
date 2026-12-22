# Issue tracker: Local Markdown

Work records are local Markdown files tracked in Git under `work-docs/`. Use these paths
in place of any skill's example `.scratch/`, `issues/`, or external issue-service paths.

## Directory and file layout

- **Change directories:** formal changes use `work-docs/<change>/`. A change inside an
  iteration names it `m<x>-i<y>-<slug>` (for example, `work-docs/m1-i1-core-pipeline/`),
  and pre-M1 setup uses `m0-i0-<slug>` (such as `work-docs/m0-i0-project-bootstrap/`).
  Work outside an iteration, such as a retro, a refactoring series, or a workflow change,
  uses a descriptive slug with no required pattern. Throwaway prototypes, standalone
  research notes, and direct small fixes with no design tradeoffs do not create
  `work-docs/` directories (research/prototypes live in `research/<slug>.md` or
  `docs/topics/<slug>.md`; direct small fixes carry their summary in the commit message
  and acceptance report).
- **`change.md` (`pstack` formal route):** concise single-file record for changes running
  on the `pstack` formal route ([workflow/pstack.md](../guide/workflow/pstack.md#the-changemd-record)).
  Begins with `**Status:**` and `**Stage:**`, followed by the six `Opening a PR` sections
  (`Why`, `What changed`, `Scope`, `Tradeoffs`, `Blast Radius`, `Verification`) covering
  the shared minimum change result, plus verbatim owner quotes and any
  `(pending owner confirmation)` markers. Updated only at Gate 1 lock, macro-unit
  boundaries, and final closeout (folded into substantive commits). Creates no `spec.md`,
  `tickets/`, or separate `review.md`; optional `decisions.tsv` may sit beside it when
  `show-me-your-work` is warranted.
- **`grill.md` (Matt formal route, temporary only):** optional draft created only when a
  grill spans multiple sessions to hold resolved points, verbatim owner quotes, and open
  questions before `spec.md` exists; delete `grill.md` once consolidated into `spec.md`.
- **`spec.md` (Matt formal route):** complete change design using `to-spec`'s native
  template sections, prepended with `Status`, `Stage`, `Triage` (see
  [triage-labels.md](triage-labels.md)), and a concise `## TL;DR` (see
  [workflow/planning.md](../guide/workflow/planning.md#the-spec)). Plain-language
  walkthroughs are generated in conversation on demand rather than stored in `spec.md`.
- **`tickets/<NN>-<slug>.md` (Matt formal route):** one file per vertical slice numbered
  from `01` in dependency order, using `to-tickets`'s native `<local-ticket-template>` and
  linking to `../spec.md`, without copying spec context or adding gate-only empty tickets.
  Keep `Status` and acceptance checkboxes current, and keep `## Comments` concise (1–5
  lines for final verification, CI build, `Untested paths`, and key pitfalls).
- **`review.md` (Matt formal route, optional):** compact per-round ledger (see
  [compact `review.md` template](../guide/workflow/review-and-landing.md#compact-reviewmd-template))
  across optional Spec Design Review and post-implementation Expert code review: pinned
  commits, reviewer models/efforts, one-line fixed blockers, rejected/deferred blockers
  with reasons, `Uncovered scope & disposition`, verification, and verdict. Full raw
  reports stay in temporary files outside the repository.
- **`probes/`:** optional directory created only when retaining reproducible programs that
  back a recorded decision.
- **`work-docs/backlog.md`:** cross-change deferred problems that are not yet scheduled in
  a milestone or iteration plan, with context and evidence links.

## Skill terms

In skill instructions, **publish** means write the local file, **fetch** means read it, and
**close** means mark the ticket complete and retain it in place. Design decisions belong
in `spec.md` (or `change.md`); tickets refer to them instead of copying them. Execution-mode
selection, stage progression, review convergence, CI, and landing rules are defined in
[workflow.md](../guide/workflow.md).
