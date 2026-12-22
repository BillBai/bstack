# Workflow: pstack formal route

Part of [Project workflow](../workflow.md). Read this document when running a formal
change through `pstack` (`/poteto-mode` and its companion skills).

Choose this route for formal changes with high technical uncertainty best settled through
code, probes, or competing designs, complex refactors, performance work, root-cause hunts,
or multi-unit autonomous execution. Small edits with no design tradeoffs use the
[direct small fix](../workflow.md#3-choosing-the-execution-mode) path instead.

Run `pstack`'s installed skills natively without restating their playbooks or principles
here. Entry skills marked `disable-model-invocation: true` are invoked via each harness's
native trigger (such as `/pstack:poteto-mode` on Claude Code, `$pstack:poteto-mode` or
`$poteto-mode` on Codex, `/poteto-mode` on `agy` and Cursor, or `/skill:poteto-mode` on
`pi`) by the owner or by a coordinator's dispatch prompt rather than by reading `SKILL.md`
off disk; if a `pstack` session starts without `poteto-mode` active, ask the owner (or
coordinator) to invoke it.

## Workflow constraints

`<project-name>` places only three workflow constraints on top of native `pstack`:

1. **Two human gates (pre-work discussion and lock, then continuous run to final delivery).**
   - **Gate 1 — Discussion and boundary lock:** open with a plain-language explanation of
     the goal, background, and place in the system (with a small diagram or example when
     helpful; keep it brief when the owner already stated the full context). Ground in the
     codebase and gather empirical evidence via scratchpad probes first, then discuss and
     lock **only external behavior, public boundaries, key tradeoffs, the macro-unit plan,
     and a falsifiable done predicate** in one shot (plus, if any cross-vendor `pstack`
     helper or audit seat is planned during execution, explicit owner authorization of its
     runner, model, effort, and data scope including whether parent transcripts may be
     shared). Leave internal sub-splits and behavior-preserving steps out of upfront
     walkthroughs. Write the locked summary into `work-docs/<change>/change.md` once Gate 1
     settles, and wait for the owner's instruction to start.
   - **Continuous execution:** once the owner approves starting, run continuously through
     all locked units without pausing to narrate or request approval for internal
     sub-splits item by item. Interrupt only for an unplanned external or behavioral
     change, a new user-facing name, a broken project invariant or goal conflict, or a
     gate failure that cannot be resolved locally. Handle internal details directly;
     record any minor non-breaking external choice once in `change.md` marked
     `(pending owner confirmation)`.
   - **Gate 2 — Combined delivery, optional Expert review, and landing/push approval:** once
     all units and final local checks pass, update `change.md`, run
     `bstack-check-acceptance work-docs/<change>/` to inventory any remaining
     `pending owner confirmation` items (resolving any other blocking checker failure
     first), push the change branch and launch the project's full CI in the background
     immediately (when remote CI exists and any touched path is outside its ignore list;
     run any required non-CI platform or device checks when applicable) rather than sitting
     idle, stop any lingering background monitoring shell, and present one plain-language
     acceptance summary (citing the full CI build reference or its final result if already
     done, plus every `pending owner confirmation` item). In that same turn, ask the owner
     explicitly: (1) whether to run an optional cross-family
     [Expert review](review-and-landing.md#code-review) (or any deferred cross-vendor
     `decisions.tsv` audit) and which runner/model/effort to use, (2) whether to approve
     landing locally on `main` (fast-forward), and (3) whether to push `main` after landing
     (allowing local-only landing without pushing `main`). Once confirmed pending markers
     are cleared, require a clean `bstack-check-acceptance work-docs/<change>/` rerun (exit
     `0`) and passing full CI before landing (on either Expert-review branch), and push
     `main` only when explicitly authorized.
2. **Tiered pacing (fast parallel sub-groups; heavy gates and `change.md` per macro unit).**
   - **Inside a macro unit:** keep the main session focused on slicing, reviewing diffs,
     integrating results, and running unit gates. Delegate concrete edits to fresh-context
     `poteto-agent` subagents, using parallel independent worktrees and `swarm` for
     disjoint sub-groups. Routine implementation and mechanical refactoring default down
     to **`high`** effort ([agent-environment.md](../../agents/agent-environment.md#pstack-harness-mapping));
     escalate to **`xhigh`** only for high-risk logic, tricky concurrency or ABI
     boundaries, library replacements, or hard bugs. Before committing a sub-group, run
     only build/compilation and the targeted unit or module tests covering that slice
     (plus any repository pre-commit format check); do not run full equivalence harnesses,
     full test suites, remote CI pushes, or `change.md` updates per sub-group.
   - **At each macro-unit boundary (and final closeout):** run once — any full equivalence
     check, the relevant full test suite, `bstack-check-acceptance` (at wrap-up), a
     working-branch push for light CI (in the background without waiting idly), and one
     concise rollup update to `change.md` folded into the unit commit (no fragmented
     standalone `docs:` commits per decision or question). Use native tools such as
     `architect`, `arena`, `interrogate`, and `show-me-your-work` (`decisions.tsv`) only
     when the task warrants them.
3. **Hard workflow red lines only.**
   - Follow `<project-name>`'s existing product, architecture, and code invariants and
     automated guards (`AGENTS.md`, [architecture.md](../../arch/architecture.md), project
     style and build guides, and `.agents/hooks/`) — do not duplicate those rules here.
   - Workflow red lines: never auto-launch any external cross-family review or
     cross-vendor audit/transcript handoff (including Expert review, `show-me-your-work`
     cross-model trail audit, cross-family `interrogate`, or `arena` cross-judge) without
     explicit owner authorization of runner, model, effort, and data scope (granted at
     Gate 1 or at a human gate; keep `decisions.tsv` local and defer to Gate 2 when
     unapproved; disabled-family policies apply to every seat); never exceed the **2-round
     hard cap** on external cross-family review loops (even under full autonomous
     execution); pass the final [CI gate](review-and-landing.md#ci-gate) (plus any required
     non-CI platform or device checks) and a clean `bstack-check-acceptance` rerun before
     landing code changes; require explicit owner instruction for irreversible actions
     (landing on `main`, pushing `main`, force-pushing, deleting remote refs, or deleting
     worktrees/branches not created in this run); stop leftover background monitoring
     shells before waiting on the owner.

## The `change.md` record

Because `<project-name>` tracks changes locally in Git under `work-docs/`,
`work-docs/<change>/change.md` serves as the in-repo equivalent of `pstack`'s PR body.
Keep it concise (the six `Opening a PR` sections — `Why`, `What changed`, `Scope`,
`Tradeoffs`, `Blast Radius`, `Verification` — prepended with `**Status:**` and
`**Stage:**`), covering the
[shared minimum change result](../workflow.md#shared-minimum-change-result) without
turning it into a turn-by-turn diary. Update it only when Gate 1 locks, at macro-unit
boundaries, and at final closeout, folding updates into substantive commits.

Keep prototypes and arena candidates in session scratch space or temporary worktrees
(commit a reproducible script under `work-docs/<change>/probes/` only when a recorded
decision rests on its output), and remove temporary multi-phase plans when done.

## Environment bridges

1. **Skip Cursor-only steps:** replace `/deslop`, `control-ui`, `control-cli`,
   `Opening a PR`, `Babysit`, and `Shipping` with repository checks, test runners, remote
   CI, and [Landing](review-and-landing.md#landing).
2. **Preserve load-bearing low-level comments under `/no-comments`:** drop narrating or
   redundant comments, but preserve comments documenting external platform or ABI
   constraints and concurrency or lifetime invariants that types or assertions cannot yet
   encode.
3. **Dispatch authorized cross-vendor seats via `bstack`:** run same-family parallelism
   natively and dispatch owner-authorized non-native vendor seats (`arena` cross-judge,
   cross-family `interrogate`, cross-model trail audit) via `bstack-host` / `bstack-review`
   ([agent-environment.md](../../agents/agent-environment.md#pstack-harness-mapping)) —
   never automatically without Gate 1 or human-gate approval covering runner, model,
   effort, data scope, and disabled-family policy.
