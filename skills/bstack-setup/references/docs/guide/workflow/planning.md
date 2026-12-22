# Workflow: Matt route planning, spec, and tickets

Part of [Project workflow](../workflow.md). Read this document during milestone/iteration
planning or on the Matt Pocock formal route (`grill-with-docs`, `to-spec`, optional Spec
Design Review, and `to-tickets`).

## Milestone and iteration planning

Plan a milestone across one or more sessions with the owner: clarify goals, non-goals,
acceptance criteria, overall technical direction, and needed research or prototypes, then
split the milestone into candidate iterations in `iteration-plan.md`.

Before starting an iteration, refine its scope, technical design, acceptance criteria, and
experiments in `iteration.md` (plus `design/` or `research/` as needed), then break the
work into concrete changes in `change-plan.md` with clear expected outcomes and
dependencies.

If implementation or measurements reveal facts that alter an approved milestone goal,
iteration scope, core technical choice, or acceptance criterion, bring that decision back
to the owner at the owning level before continuing dependent work.

Each change should deliver one independently verifiable result that can land on its own.
Record non-blocking discoveries during implementation in `work-docs/backlog.md` or as
follow-up changes, and keep only the work needed for the approved behavior, correctness,
and acceptance criteria in the current change.

## Matt formal route planning stages

Keep planning in one continuous conversation context through `to-tickets` (per Matt's
`ask-matt` context-hygiene rule). Do not prepare implementation code before the owner
approves the plan.

1. **Natural opening explanation.** Unless the owner already laid out the full context in
   their prompt, start by explaining in plain language what this change aims to do, where
   it sits in the system, and the background needed to evaluate it — using a small flow
   sketch or concrete example when helpful, without forcing a rigid fixed template. Let
   the owner confirm or adjust the direction before starting the interview.
2. **Grill (`grill-with-docs`).** Follow Matt's `grilling` and `domain-modeling` skills to
   resolve open product, interface, and architectural decisions and keep `GLOSSARY.md` and
   ADRs current.
   - **Check local facts and probes first.** Verify codebase facts and local reference
     checkouts (when present) before asking the owner or searching the web. Before locking
     any uncertain assumption about external tool behavior or transform equivalence into
     `spec.md`, run a quick counterexample probe in temporary scratch space and report the
     probe inputs, observed output, and remaining unknown boundaries beside your
     recommendation.
   - **Borrow `pstack` design tools when paper discussion is not enough.** When a
     technical fork cannot be settled reliably on paper, run a `pstack` `prototype`,
     `architect`, or `arena` comparison and bring the measured result back into the
     conversation.
   - Follow [Grill questions](#grill-questions). Create a temporary
     `work-docs/<change>/grill.md` only when a grill spans multiple sessions; delete
     `grill.md` once its resolved points and verbatim owner quotes are consolidated into
     `spec.md`.
3. **Spec (`to-spec`) and optional design review.** Follow `to-spec` natively: confirm the
   testing seams with the owner first, then publish `work-docs/<change>/spec.md` per
   [The spec](#the-spec) (deleting any temporary `grill.md`). Testing seams confirmed here
   and recorded in `Testing Decisions` serve directly as the pre-confirmed seams for `tdd`
   during implementation so subagents do not pause mid-ticket to re-confirm them.
   - **Spec Design Review is on-demand, not mandatory.** By default proceed straight to
     `to-tickets`. Propose running [Design review of a spec](#design-review-of-a-spec)
     only when the change introduces a major cross-module architecture shift, a new
     binary/wire/package format, or a hard-to-reverse protocol, or when the owner asks for
     one. If skipped, no `review.md` entry is needed.
4. **Tickets (`to-tickets`) and implementation approval.** Follow `to-tickets` natively:
   - Draft vertical tracer-bullet slices (each sized to fit a single fresh context window,
     or expand–contract for wide refactors; distinguish before-start dependencies from
     before-acceptance dependencies as
     [implementation.md](implementation.md#implementation-modes-and-test-gate) describes).
   - **Quiz the owner on the proposed breakdown first** (covering goals, key decisions,
     testing boundaries, ticket order/granularity, and recommended implementation mode:
     `/implement`, `/implement-spec`, or `/bstack-imp-crew`) **before** writing
     `tickets/<NN>-<slug>.md` files.
   - Once the owner confirms the breakdown, write `tickets/<NN>-<slug>.md` using
     `to-tickets`'s native `<local-ticket-template>` and **stop for the owner's approval
     to start implementation** (if the owner already confirmed both the breakdown and
     start mode in one reply, publish tickets and proceed directly).

Agreement with grill answers or opening context does not authorize implementation. An
instruction to create or switch to a branch does not approve implementation. Record only
the approval the owner actually gave.

## Grill questions

- Reserve Grill questions for decisions only the owner can make: task scope and pruning,
  user-facing interfaces and artifact shapes, and architectural direction or tradeoffs.
  Verify measurable tool or codebase facts with quick probes. Decide straightforward
  internal implementation details directly and record them in the spec. When upstream
  architecture documents or prior specs already settle scope and direction, keep Grill
  brief or skip it.
- Follow `grilling`'s design-tree frontier discipline and honor personal pacing rules in
  `AGENTS.local.md` (default: 1–3 questions per message, heavy decisions alone).
- Give each question its background, a recommended answer, and its reason. Respect
  already-approved decisions.
- **User-facing names.** When a change adds or renames anything users or the owner read
  (CLI commands/options, public API names, user-facing files/directories, user-facing
  messages), present the whole set as one list checked against
  [`GLOSSARY.md`](../../../GLOSSARY.md), with each name, its meaning, and a plain-word
  alternative. Record the settled list in `spec.md`.

## The spec

`work-docs/<change>/spec.md` begins with `Status`, `Stage`, and `Triage` lines:

- **Status:** `draft`, `approved`, `in progress`, or `accepted` (with the date).
- **Stage:** the current stage and progress (such as `tickets 2/4 complete`). Update
  `Status` and `Stage` alongside substantive stage-completion commits rather than creating
  standalone status-only commits.

Follow the metadata lines with a concise **`## TL;DR`** (what the change does and why, key
decisions and tradeoffs, and what is out of scope — the owner's quick-read layer), then
`to-spec`'s native template sections (`Problem Statement`, `Solution`, `User Stories`,
`Implementation Decisions`, `Testing Decisions`, `Out of Scope`, `Further Notes`). Keep
`User Stories` grounded in concrete caller, CLI, or runtime behavior scenarios rather than
padded boilerplate. Do not embed a long prose walkthrough in `spec.md` (generate
walkthroughs in conversation on demand), do not duplicate the ticket list in
`Further Notes`, and record final CI verification pointers plus explicit owner approvals
and verbatim quotes in `Implementation Decisions`, `Further Notes`, or `## Comments` so
`spec.md` carries the full
[shared minimum change result](../workflow.md#shared-minimum-change-result).

## Design review of a spec

Run only when requested by the owner or agreed upon for high-reversal-cost architecture,
format, or protocol changes. Dispatch the confirmed Large/XL model (preferring a family
other than the spec author's) with fresh context and read-only repository boundaries via
`bstack-review` inside Herdr or Rex (or writing `<dir>/<report>.md` outside the
repository; see
[agent-environment.md](../../agents/agent-environment.md#dispatching-cross-family-tasks-and-reviews)).
Pass `spec.md`, cited plan or design documents, `docs/arch/architecture.md`, and
`GLOSSARY.md`.

Apply the shared two-bucket structure (`Blockers` and `Suggestions & Alternatives` in
[review-and-landing.md](review-and-landing.md#review-criteria-and-report-structure)).
Default to **1 round**, subject to the
[2-round hard cap](../workflow.md#4-autonomous-execution-guardrail). Fix clear `Blockers`
directly; put any finding that alters an approved decision or noticeably complicates the
architecture to the owner before changing the spec. Run Round 2 only when Round 1
materially revised the core design, scoped strictly to the revised sections and Round 1
dispositions. Record a concise summary in `work-docs/<change>/review.md` using the
[compact `review.md` template](review-and-landing.md#compact-reviewmd-template).

## Planning the next change beside the current one

Once the owner approves the current change's implementation, the owner may start the next
change's planning in its own session on its own branch. By default its implementation
waits until the current change lands, unless `bstack-control`'s overlap check confirms zero
shared area and no plan dependency and the owner approves parallel implementation.
`Current Focus` keeps naming the current change until it lands.

After the current change lands and before the next change starts implementing, rebase the
next change's unpushed branch onto `main`, check its records (`spec.md` and `tickets/`, or
`change.md`) against the landed code, update stale references, and escalate any design
conflict to the owner before coding.
