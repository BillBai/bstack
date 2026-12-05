# Workflow: Planning, spec, and tickets

Part of [Project workflow](../workflow.md). Read this document during milestone/iteration
planning, Discussion, Grill, `to-spec`, Spec Design Review, and `to-tickets`.

## Milestone and iteration planning

Plan a milestone across one or more sessions with the owner, starting with Discussion and
continuing with a grill: clarify goals, non-goals, acceptance criteria, overall technical
direction, and needed research or prototypes, then split the milestone into candidate
iterations in `iteration-plan.md`.

Before starting an iteration, refine its scope, technical design, acceptance criteria, and
experiments in `iteration.md` (plus `design/` or `research/` as needed), then break the
work into concrete changes in `change-plan.md` with expected outcomes and dependencies.

If implementation or measurements reveal facts that alter an approved milestone goal,
iteration scope, core technical choice, or acceptance criterion, bring that decision back
to the owner at the owning level before continuing dependent work.

## Full-change planning stages

The owner advances each stage. Finish the authorized stage, present its result, and stop;
do not prepare later stages' code in advance.

1. **Discussion.** Before any list of questions, the owner and agent agree on background
   and direction. In the opening round, present the context using the **three-part
   background structure plus a one-line flow sketch**:
   1. **Current code behavior:** what the existing code or system does today.
   2. **Existing problem:** what fails, lacks capability, or creates risk.
   3. **How this change fixes it:** the proposed direction and rough design, accompanied
      by a **one-line flow sketch** (for example, `input -> validate -> transform -> output`).
   Ask only what is needed to clarify the owner's intent; detailed decisions wait for the
   grill. Close with a short summary of background, goal, and rough design for the owner
   to confirm or correct. **The grill starts when the owner agrees with the summary.**
2. **Grill (`grill-with-docs`).** Resolve open decisions in detail starting from the
   discussion summary without re-asking settled points. Verify codebase and reference
   facts first and follow [Grill questions](#grill-questions). Create a temporary
   `work-docs/<change>/grill.md` only when a grill spans multiple sessions; delete
   `grill.md` once consolidated into `spec.md`. **Stop after the grill and wait for the
   owner to invoke `to-spec`.**
3. **Spec and design review (`to-spec`).** Write `spec.md` per [The spec](#the-spec)
   (deleting any temporary `grill.md`), then **stop and ask the owner** whether to run
   [Design review of a spec](#design-review-of-a-spec) and which runner, model, and effort
   to use (recording `Skipped by owner` in `review.md` if skipped).
4. **Tickets and combined briefing (`to-tickets`).**
   - *Standard path (design review skipped or raises no core design dispute):* apply clear
     fixes to `spec.md`, draft the ticket breakdown (`to-tickets` steps 1–4 without
     writing `tickets/<NN>-<slug>.md` yet), and present the spec, worthwhile design
     suggestions, and proposed breakdown in a **single combined briefing**
     ([Briefing on a spec or tickets](#briefing-on-a-spec-or-tickets)).
   - *Dispute path (design review challenges an approved decision, goal, or module
     boundary):* hold off on drafting tickets, brief the owner on the disputed decision
     first, revise `spec.md` once settled (running a targeted Round 2 design review only
     if warranted), and then draft tickets and present the combined briefing.
   - **Stop and wait for the owner to approve the ticket breakdown** before publishing
     `tickets/<NN>-<slug>.md` using `to-tickets`'s native local template (step 5). After
     publishing tickets, **stop before implementation** so the owner selects the
     implementation mode (`/implement`, `/implement-spec`, or `/implement-crew`);
     approving both the breakdown and an implementation mode in the same reply publishes
     tickets and starts implementation.

Agreement with grill answers or an artifact does not authorize implementation; only the
grill follows from agreement with the discussion summary. Creating or switching to a
branch does not approve implementation. Record only the approval the owner actually gave.

## Grill questions

- Ask one to three questions per message unless the owner says otherwise. Heavy decisions
  go alone; small independent questions may go two or three together. This overrides the
  grilling skill's single round of the full question list.
- Each question states its background (what it is, facts, what each option leads to, with
  a small example where helpful), a recommended answer with its reason, and progress as
  "question N of about M".
- Respect already-approved decisions. Update `GLOSSARY.md` and offer ADRs as
  `domain-modeling` calls for.
- **User-facing names.** When a change adds or renames anything users or the owner read
  (CLI commands/options, public API names, user-facing files/directories, user-facing
  messages), present the whole set as one list: name, meaning, and plain-word alternative
  checked against `GLOSSARY.md`. Record the approved list in `spec.md`.

## The spec

`spec.md` begins with `Status`, `Stage`, and `Triage` lines:

- **Status:** written, approved, in progress, or complete with date (and landed commit +
  date after landing).
- **Stage:** current workflow stage and what is finished in it. Together with `Status`,
  these two lines are the sole record of a full change's stage.

Follow the metadata with a concise **`## TL;DR`** (what the change does and why, key
decisions, and out of scope, readable in a few minutes), then `to-spec`'s native sections
(`Problem Statement`, `Solution`, `User Stories`, `Implementation Decisions`, `Testing
Decisions`, `Out of Scope`, `Further Notes`). Do not embed a long prose walkthrough in
`spec.md` (generate plain-language walkthroughs in conversation on demand). Do not list
exhaustive file paths in `Implementation Decisions`, do not duplicate the ticket list in
`Further Notes`, and keep `## Comments` to explicit owner approvals and verbatim owner
quotes.

## Design review of a spec

When the owner approves running a design review, dispatch the confirmed Large/XL model
(recommending a family other than the spec author's) with fresh context and read-only
repository boundaries via `bstack-review` inside Herdr (or writing its report to
`<dir>/<report>.md` outside the repository; see
[agent-environment.md](../../agents/agent-environment.md)). Pass `spec.md`, cited plan or
design documents, `docs/arch/architecture.md`, and `GLOSSARY.md`.

The reviewer judges soundness, simpler or cleaner alternatives (module boundaries,
ownership, maintainability), architecture invariants, and internal consistency using the
shared two-bucket structure (`Blockers` and `Suggestions & Alternatives` in
[review-and-landing.md](review-and-landing.md#review-criteria-and-report-structure)).

Default to **1 round**, with a **hard cap of 2 rounds** (this cap still holds even when
the owner authorizes full autonomous execution). Fix clear `Blockers` directly; bring any
finding that alters an approved decision or complicates the architecture to the owner. Run
Round 2 only when Round 1 materially changed the core design, scoping Round 2 strictly to
revised sections and Round 1 dispositions. Record the concise summary in
`work-docs/<change>/review.md` using the
[compact `review.md` template](review-and-landing.md#compact-reviewmd-template).

## Briefing on a spec or tickets

The owner decides from the briefing, not from reading every file. Present in the owner's
conversation language with concrete names and decisions:

1. **What the change does and why:** problem and observable result.
2. **Every decision:** choice made, weighed alternatives, and rationale (tools, formats,
   placement).
3. **Verification and boundaries:** tests and checks proving behavior, and out of scope.
4. **Tickets:** ordered list, blockers, and end-to-end slice delivered (without repeating
   settled spec prose).
5. **What the owner must do:** open decisions with recommended answers, worthwhile items
   selected from design review `Suggestions & Alternatives`, and the approval needed to
   start implementation.

## Planning the next change beside the current one

Once the owner approves the current change's implementation, the next change may start its
Discussion and Grill in its own session and branch. Its implementation waits until the
current change lands, unless `bstack-control`'s overlap check confirms zero shared area
and no plan dependency and the owner approves parallel implementation. `Current Focus`
keeps naming the current change until it lands.

After the current change lands and before the next change starts implementing, rebase the
next change's unpushed branch onto `main`, check its `spec.md` and `tickets/` (or
`task.md`) against landed code, update stale references, and escalate any difference that
shakes the design to the owner.
