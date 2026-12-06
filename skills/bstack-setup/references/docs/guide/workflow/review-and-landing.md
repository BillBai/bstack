# Workflow: Review, acceptance, landing, and retro

Part of [Project workflow](../workflow.md). Read this document after implementation and
local checks pass, or when running an iteration/milestone retro.

## Code review

**Never start code review automatically.** After implementation and local checks pass,
stop and ask the owner whether to run code review and which eligible runner(s), model(s),
and effort(s) from [agent-environment.md](../../agents/agent-environment.md) to use:

- **Lightweight task:** default to **1 correctness review round** with a single
  fresh-context reviewer (or skip when instructed, recording `Skipped by owner` under
  `## Review` in `task.md`).
- **Full change:** default to **1 concurrent review round** dispatching Matt Pocock's
  `code-review` (`Standards` and `Spec` axes in separate fresh contexts, under 400 words
  per axis) in parallel with an independent cross-family **Expert reviewer** (the
  implementer never acts as its own expert reviewer), then merging and fixing confirmed
  `Blockers` in a single repair pass. For unusually high-risk changes, the owner may choose
  sequential Regular-then-Expert stages. If skipped, record `Skipped by owner` in
  `work-docs/<change>/review.md`.

Inside Herdr or Rex (`HERDR_ENV=1` or `REX_BLOCK`), launch cross-family reviewers with
`bstack-review`
([agent-environment.md](../../agents/agent-environment.md#dispatching-cross-family-tasks-and-reviews)),
which validates the pinned `base..candidate` range, exports inputs outside the repo, opens
a background tab (`rev:<model>:<topic>`), and verifies `git status --porcelain`, `HEAD`,
and `<out-dir>/report.md`. If `bstack-review` exits `2` (`status=blocked` on a trust or
approval dialog), ask the owner to approve the dialog in that tab and then run the
printed `bstack-review --resume <out-dir>` command (never send keys to bypass it; resume
runs the same `HEAD`, `git status`, and report checks). Outside Herdr and Rex,
perform the same pinned export and post-run checks manually.

## Review criteria and report structure

All review stages (spec design, regular `Standards`/`Spec`, expert, and lightweight
correctness review) use the same scope and two-bucket format:

1. **Scope:** behavioral correctness, architecture and module boundaries, ownership,
   concurrency and lifetime safety, resource cost, and maintainability. Mechanical
   formatting, line wrapping, item numbering, wording preferences, license headers, and
   hand-counted inventories belong to automated checks and stay out of review reports.
2. **`Blockers` (must satisfy all three conditions; cite exact file/line or section,
   trigger path, and consequence):**
   - **Realistic trigger:** reachable under the target platform's actual runtime behavior
     and stated contracts (not assuming platform-managed resource exhaustion or compounded
     cascading faults unless the module carries an explicit no-allocation or real-time
     contract).
   - **Material harm:** wrong output, state corruption, concurrency hazards, leaks or
     unbounded growth, violations of spec or architecture invariants, misleading comments
     that would induce bugs, or clear responsibility misplacement.
   - **Proportionate fix:** improves correctness or clarity without adding architectural
     complexity for negligible-value edge states.
3. **`Suggestions & Alternatives` (open divergent ideas, non-blocking):**
   - Reviewers are encouraged to propose simpler overall designs, cleaner module
     boundaries, readability improvements, or future evolution risks.
   - **Execution guardrails:** implementing agents never edit code for this bucket on
     their own, and items here never trigger another review round. Select worthwhile ideas
     (typically 1–3) for the owner at briefing or final acceptance to adopt, backlog, or
     skip without defensive rebuttals.

## Convergence and review records

- **Default 1 round, 2-round hard cap**
  ([workflow.md](../workflow.md#4-autonomous-execution-guardrail)):
  - When Round 1 repairs fix localized defects with failing-then-passing tests and leave
    core control flow, concurrency, and memory ownership unchanged, **converge immediately
    after Round 1**.
  - Run **Round 2** only when Round 1 repairs change core control flow, concurrency,
    memory safety, or high-risk contracts (or when the owner requests it). Scope Round 2
    strictly to verifying Round 1 dispositions and reviewing the **incremental diff of
    Round 1 repairs**; reviewers do not re-roam unchanged files for new style points.
  - Never run a third round automatically; bring any remaining dispute after Round 2 to
    the owner.
- **Static/read-only routine reviews, runnable repros only for contested claims:** routine
  reviews stay static/read-only (with optional targeted read-only commands). Invoke
  `pstack`'s `interrogate` skill (minimal runnable reproduction) only when a high-risk
  finding is contested.
- **Full reports stay outside the repository** in `<dir>/<report>.md`. Record only the
  compact disposition summary in `work-docs/<change>/review.md` (or under `## Review` in
  `task.md` for lightweight tasks), omitting non-blocking suggestions and minor cleanup.

### Compact `review.md` template

Keep each round to ~8 lines:

```markdown
## Round <N> (<YYYY-MM-DD>) — <Design review | Code review>
- Scope: `<base>..<candidate>` | Reviewers: `<runner>/<model>/<effort>`
- Fixed blockers:
  - `<file:line or section>`: <defect and fix>
- Rejected / deferred:
  - `<item>`: <reason or backlog link>
- Verification: `<command>` (<passed> passed, <failed> failed, <skipped> skipped); CI `#<id>`
- Verdict: converged (or Round 2 targeted check needed)
```

## CI gate

Changes to product code, tests, build files, or CI configuration must pass the applicable
remote CI pipeline on the reviewed candidate commit before landing (once remote CI
exists), plus any required check CI cannot run. Changes touching only pipeline-ignored
paths (records and agent guidance, listed in the project's build guide) are exempt and use
document checks; before remote CI exists, state that explicitly in verification notes.
Push the working branch to trigger CI without asking (normal push only, never force-push).
Use the project's CI skill or script when available to find the commit's build, wait in
the background, and read failing logs. Record the build, tested commit, and result in
`task.md`, the relevant ticket, or `review.md`. A missing, running, canceled, or failed
build leaves the gate open.

## Final acceptance

Before presenting final acceptance:

1. Run `bstack-check-acceptance work-docs/<change>/` to verify zero unresolved
   `pending owner confirmation` markers (across wrapped lines), zero residual `grill.md`,
   and zero unchecked checkboxes in completed tickets.
2. Verify that acceptance criteria, tests, CI, and records agree with the implementation.

Present the final acceptance summary:

- **For lightweight tasks and side-branch acceptance reports**, open with the three-part
  background structure plus one-line flow sketch
  ([planning.md](planning.md#full-change-planning-stages)).
- Cover delivered behavior, verification and CI results, review outcome, selected
  `Suggestions & Alternatives` worth the owner's decision, deferred items, and every
  decision marked `pending owner confirmation` for the owner to confirm one by one.

A confirmed decision loses its `pending owner confirmation` marker. Landing waits until
every pending decision is confirmed, unless the owner says otherwise.

## Landing

Landing requires explicit owner instruction. On that instruction:

1. Record the owner's acceptance in `spec.md` (`Status` and `Comments`) or `task.md`
   (`Status`) on the change branch, and commit.
2. Confirm commits after the CI gate's tested commit touch only pipeline-ignored paths;
   otherwise rerun the CI gate first.
3. Fast-forward the main branch to the change branch. If it cannot fast-forward, stop and
   ask the owner.
4. Record the landing: `spec.md` or `task.md` `Status` gives the landed commit and date,
   `progress.md` gives the landing date when tracked, and `Current Focus` moves on if the
   current change ended. Commit on the change branch and fast-forward `main` again.
5. Push the change branch and `main`.
6. Verify each pushed ref separately: `git rev-parse <ref>` equals
   `git ls-remote origin refs/heads/<ref>` (one ref per call).

Do not delete branches or worktrees unless asked.

## Retro

Run a retro at the end of each iteration and milestone, or when requested by the owner.
Scale depth to what changed. If skipped, record the skip and reason in `retro.md`.

A retro covers plan reflection and technical health across accumulated changes:

- **Whole-codebase review and bug audit:** inspect cross-change interactions, module
  boundaries, duplicated abstractions, dead code, error handling, and missing test
  coverage at a pinned commit (using read-only reviewers as needed).
- **Workflow review (when useful):** where each stage's time went (from session
  transcripts) and where owner corrections or missteps occurred.
- **Finding classification:** record baseline commit and classify findings in `retro.md`
  as **reproduced defects**, **design risks**, or **fragile practices / technical debt**.
- **Disposition:** handle each item deliberately instead of making ad-hoc edits during the
  read-only review:
  1. Defects blocking current iteration or milestone acceptance -> fix immediately as a
     lightweight task or scoped full change.
  2. Non-trivial refactorings or improvements -> standalone changes routed through
     [Choosing the execution track](../workflow.md#3-choosing-the-execution-track).
  3. Items assigned to an upcoming iteration -> add to `iteration-plan.md` or next
     `change-plan.md`.
  4. Unscheduled items -> record in `work-docs/backlog.md`.
