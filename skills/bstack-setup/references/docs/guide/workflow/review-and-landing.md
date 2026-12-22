# Workflow: Review, acceptance, landing, and retro

Part of [Project workflow](../workflow.md). Read this document after implementation and
local checks pass, or when running an agent retro or an iteration health audit.

## Code review

Separate **route-native verification** (runs automatically as part of the route) from
**optional external cross-family Expert review** (always owner-confirmed):

1. **Route-native checks and review (automatic, no pre-review stop):**
   - **Direct small fix:** no formal review stage by default; proceed to the CI gate and
     acceptance report (the owner may still request a spot review at acceptance).
   - **Matt formal route:** `/implement` and `/implement-spec` run Matt's native
     two-axis `code-review` (`Standards` and `Spec` in separate fresh contexts, reported
     separately without merging or reranking findings; pass `work-docs/<change>/spec.md`
     explicitly) and apply confirmed fixes before reporting done.
   - **`pstack` formal route:** runs real-artifact verification
     (`principle-prove-it-works`), with `interrogate` or `show-me-your-work` used on
     demand when the task warrants them (keeping `decisions.tsv` local unless the owner
     explicitly authorized a cross-vendor audit and data scope upfront).
2. **External cross-family Expert review & cross-vendor audits (always owner-confirmed):**
   - **Never start an external cross-family Expert review or cross-vendor audit
     automatically.** Once local checks and any route-native review pass on a formal
     change, ask the owner whether to run an independent cross-family **Expert reviewer**
     (or any deferred cross-vendor trail audit) and which eligible runner(s), model(s),
     and effort(s) from [agent-environment.md](../../agents/agent-environment.md) to use.
     On the `pstack` formal route, combine this prompt with final acceptance and
     landing/push approval at Gate 2 while full CI starts in the background
     ([workflow/pstack.md](pstack.md#workflow-constraints)).
   - The implementer never acts as its own Expert reviewer. The Expert reviewer evaluates
     architecture and module responsibilities, concurrency and lock/memory ordering,
     ownership and lifetime, hot-path and resource cost, and behavioral correctness.
   - If the owner skips Expert review, record `Skipped by owner` in `review.md` (Matt
     route) or `## Verification` of `change.md` (`pstack` route).

Inside Herdr or Rex (`HERDR_ENV=1` or `REX_BLOCK`), launch cross-family reviewers with
`bstack-review`
([agent-environment.md](../../agents/agent-environment.md#dispatching-cross-family-tasks-and-reviews)),
which validates the pinned `base..candidate` range, exports inputs outside the repo, opens
a background tab (`rev:<model>:<topic>`), and verifies `git status --porcelain`, `HEAD`,
and `<out-dir>/report.md`. If `bstack-review` exits `2` (`status=blocked` on a trust or
approval dialog), ask the owner to approve the dialog in that tab and then run the
printed `bstack-review --resume <out-dir>` command (never send keys to bypass it; resume
runs the same `HEAD`, `git status`, and report checks). Outside Herdr and Rex, perform
the same pinned export and post-run checks manually.

## Review criteria and report structure

External cross-family reviews (optional Spec Design Review and Expert Code Review) follow
the same scope and two-bucket format (Matt's native `code-review` retains its own separate
`Standards` and `Spec` axes):

1. **Scope:** behavioral correctness, architecture and module boundaries, ownership,
   concurrency and lifetime safety, resource cost, and maintainability. Apply the
   project's stated trust boundary and proportional defense: treat real architectural
   flaws and reachable contract bugs as blockers, and avoid demanding heavy defensive
   subsystems for contrived or out-of-model scenarios. Mechanical formatting, line
   wrapping, item numbering, wording preferences, license headers, and hand-counted
   inventories belong to automated checks and stay out of review reports.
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
3. **`Suggestions & Alternatives` (open divergent ideas, encouraged and non-blocking):**
   - Reviewers are encouraged to propose simpler overall designs, cleaner module
     boundaries, readability improvements, or future evolution risks.
   - **Execution guardrails:** implementing agents never edit code for this bucket on
     their own, and items here never trigger another review round. Select worthwhile ideas
     for the owner at final acceptance to adopt, log in `work-docs/backlog.md`, or skip
     without defensive rebuttals.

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
  - **Never run a third round automatically**, even when full autonomous execution is
    authorized; bring any remaining dispute after Round 2 to the owner.
- **Read-only routine reviews, runnable repros for high-risk or contested claims:**
  routine Expert reviews stay fast and read-only (with optional targeted read-only
  inspection or test commands). Invoke `pstack`'s `interrogate` skill (minimal runnable
  reproduction) for contested claims or high-risk invariants.
- **Full reports stay outside the repository** in `<dir>/<report>.md`. Record only the
  compact disposition summary in `work-docs/<change>/review.md` (or `## Verification` of
  `change.md` on the `pstack` route), omitting non-blocking suggestions and minor cleanup.
- **Interrupted or content-filtered reviews:** if a review stops early due to a content
  filter, timeout, or runner error, preserve all partial findings already written,
  separate required contracted scope from optional extra checks, record the gap on the
  `Uncovered scope & disposition` line of `review.md` (or under `## Verification` in
  `change.md`), and bring the disposition to the owner (narrow scope, switch reviewer, or
  accept the gap). Never auto-resend the same payload, silently re-scope and re-dispatch
  before the owner decides, silently switch models, or spend an extra round via recovery.

### Compact `review.md` template

Keep each round concise:

```markdown
## Round <N> (<YYYY-MM-DD>) — <Design review | Expert review>
- Scope: `<base>..<candidate>` | Reviewers: `<runner>/<model>/<effort>`
- Fixed blockers:
  - `<file:line or section>`: <defect and fix>
- Rejected / deferred:
  - `<item>`: <reason or backlog link>
- Uncovered scope & disposition: `none` (or `<required vs optional gaps and owner disposition>`)
- Verification: `<command>` (<passed> passed, <failed> failed, <skipped> skipped); CI `#<id>`
- Verdict: converged (or Round 2 targeted check needed)
```

## CI gate

Changes to product code, tests, build files, or CI configuration must pass the applicable
remote CI pipeline (`full` mode when the project defines `light` vs `full` tiers) on the
reviewed candidate commit once before landing (once remote CI exists), plus any required
check CI cannot run (such as physical-device tests). On the `pstack` formal route, launch
`full` CI in the background as soon as final local checks pass alongside Gate 2; if an
owner-requested Expert review triggers code changes, rerun `full` CI on the updated
candidate commit before landing.

Do not sit idle while remote CI or a full local test suite runs: overlap non-conflicting
work (read-only reviews against a pinned commit, non-CI device checks, record updates, or
planning the next change). Changes touching only pipeline-ignored paths (records and agent
guidance, listed in the project's build guide) are exempt and use document checks; before
remote CI exists, state that explicitly in verification notes. Push the working branch to
trigger CI without asking (normal push only, never force-push), and use the project's CI
skill or script when available to find, watch, and inspect builds. Record the build link,
tested commit, mode, and result in `spec.md`, the relevant ticket, `change.md`, or
`review.md` (and in the acceptance report for direct small fixes). A missing, running,
canceled, `light`-only, or failed build leaves the gate open.

## Final acceptance

Before presenting final acceptance:

1. For formal changes with a `work-docs/<change>/` directory, run
   `bstack-check-acceptance work-docs/<change>/`:
   - Fix any blocking structural failure immediately (residual `grill.md`, incomplete or
     unchecked tickets when `tickets/` exists, or completed tickets blocked by incomplete
     dependencies).
   - Use the reported `pending owner confirmation` list as the complete inventory of
     decisions to present for owner confirmation in the acceptance summary (do not remove
     pending markers before the owner confirms them).
2. Verify that acceptance criteria, tests, CI, and records agree with the implementation,
   and stop any lingering background monitoring shell before waiting on the owner.

Present the final acceptance summary in natural plain language adapted to the change (no
rigid fixed template), covering the six
[shared minimum change result](../workflow.md#shared-minimum-change-result) items: goal
and context, key design choices, scope, verification/CI results, review outcomes
(including worthwhile `Suggestions & Alternatives`), deferred items, and every decision
marked `pending owner confirmation` for the owner to confirm one by one.

A confirmed decision loses its `pending owner confirmation` marker. Landing waits until
every pending decision is confirmed and a clean `bstack-check-acceptance` rerun exits `0`,
unless the owner says otherwise.

## Landing

Landing locally on `main` (fast-forward) and pushing `main` each require explicit owner
instruction (a single owner reply may authorize both, or authorize local landing only):

1. For formal changes, record the owner's acceptance in `spec.md` or `change.md` (`Status:
   accepted`, removing any confirmed `pending owner confirmation` markers), verify a clean
   `bstack-check-acceptance work-docs/<change>/` rerun (exit `0`), and when the change is
   tracked on `progress.md` or `Current Focus`, update those in the same commit on the
   change branch. Do not make a second post-landing commit solely to backfill the landed
   commit SHA (Git history records the landed commit).
2. Confirm any commits after the CI gate's tested commit touch only pipeline-ignored
   paths; otherwise rerun the CI gate first.
3. Fast-forward `main` locally to the change branch. If it cannot fast-forward, stop and
   ask the owner.
4. **Push only what the owner authorized:** normal working-branch pushes remain
   independent; push `main` only when the owner explicitly authorized pushing `main`.
5. For each ref actually pushed, verify separately that `git rev-parse <ref>` equals
   `git ls-remote origin refs/heads/<ref>` (one ref per call).

Do not delete branches or worktrees unless asked.

## Agent Retro and Iteration Audit

Keep these two activities distinct so neither crowds out the other:

### Agent Retro (Matt `/retro`)

Run after a session or change (especially one that hit friction) to improve the **agent's
environment**, not product code. Follow Matt's `retro` skill against the session record:
tighten navigation pointers, turn recurring mechanical mistakes into automated checks or
hooks, prune ineffective rules from `AGENTS.md`, and trim expensive tool patterns.

### Iteration Audit (whole-codebase health)

Run at the end of each iteration and milestone, or when requested by the owner (scaling
depth to what changed; record a skip and reason in `retro.md` if skipped). This is a
read-only technical health review across accumulated changes:

- **Whole-codebase review and bug audit:** inspect cross-change interactions, module
  boundaries, duplicated abstractions, dead code, error handling, and missing test
  coverage at a pinned commit (using read-only reviewers or Matt's
  `improve-codebase-architecture` as needed).
- **Finding classification:** record the baseline commit and classify findings in
  `retro.md` as **reproduced defects**, **design risks**, or **fragile practices /
  technical debt**.
- **Disposition:** handle each item deliberately rather than making ad-hoc edits during
  the read-only review:
  1. Defects blocking current iteration or milestone acceptance -> fix immediately via
     the matching route in
     [Choosing the execution mode](../workflow.md#3-choosing-the-execution-mode).
  2. Non-trivial refactorings or improvements -> standalone changes routed by uncertainty
     and design needs.
  3. Items assigned to an upcoming iteration -> add to `iteration-plan.md` or next
     `change-plan.md`.
  4. Unscheduled items -> record in `work-docs/backlog.md`.
