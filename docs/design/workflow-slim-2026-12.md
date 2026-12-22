# Slim workflow & proactive `/skill-name` invocation (2026-12): design decisions

Status: accepted and landed on `main` (2026-12-22); reviewed by Codex `gpt-6.3-astra`
(`xhigh`, Round 1, all blockers B1–B6 and selected suggestions S4/S5/S6/S7 resolved).

Historical 2026-11 design snapshots (`workflow-sync-2026-11.md`, `workflow-lean-2026-11.md`,
`multi-family-agents-2026-11.md`, `control-workspace-cwd-2026-11.md`) remain unchanged for
provenance.

## Motivation

Empirical runs of multi-unit refactors and Matt Pocock 1.3.2 updates surfaced three
workflow friction points:

1. **Over-heavy `pstack` overlays:** per-unit human walkthrough pauses, serial full
   equivalence checks on every sub-unit commit, default `xhigh` effort on mechanical
   refactors, and frequent turn-by-turn record churn slowed autonomous `pstack` execution
   without improving quality.
2. **Bypassing native slash-skill invocation:** instructing sessions to read
   `disable-model-invocation: true` `SKILL.md` files manually off disk bypassed harness
   skill registration and plugin scoping. Conversely, putting an entry skill in
   `bstack-host spawn --first-prompt` fires it with empty arguments and risks hitting the
   15-second Rex `--first-prompt` wait timeout.
3. **Matt 1.3.2 incompatibilities with local `work-docs/` repos:** `code-review` defaults
   to searching `docs/`/`specs/`/`.scratch/` rather than `work-docs/<change>/spec.md`,
   `tdd` subagents could pause mid-ticket to re-confirm seams already agreed in `to-spec`,
   and `implement-spec` includes draft PR steps that do not apply to local-record repos.

## Decisions

### D1. Proactive native skill invocation (no manual `SKILL.md` disk reads)

- Abolish instructions telling agents to read `disable-model-invocation` `SKILL.md` files
  manually off disk across `bstack-setup`, `bstack-control`, and `bstack-pair`.
- Coordinators (`bstack-control`) prepend the route/stage entry skill trigger directly at
  the start of `bstack-host spawn --prompt` (and drafted stage-transition prompts for
  `bstack-host send`, preserving verbatim owner quotes unchanged), matching the target
  runner's native skill syntax: Claude Code plugin-prefixed slash commands where
  registered (`/pstack:poteto-mode`, `/grill-with-docs`), Codex `$` skill mentions
  single-quoted in the shell (`'$pstack:poteto-mode ...'`, `'$grill-with-docs ...'`,
  never `/` slash commands which stock Codex CLI rejects; `scripts/_bstack_lib.py`
  `skill_invocation` updated accordingly for `codex` -> `$bstack-control`), unprefixed
  slash commands (`/poteto-mode`, `/grill-with-docs`) on `agy` and Cursor, and
  `/skill:<name>` on `pi`.
- Keep entry skills in `--prompt`, never `--first-prompt`; update `bstack-host` CLI help
  text accordingly, and apply `handoff`'s delivery-state recovery rules (`submitted`,
  `first_prompt_submitted`, `draft_pasted`, `prompt_stage`) to blocked `spawn` recovery so
  an already-submitted or already-pasted prompt is never duplicated.
- `bstack-pair` (and `control.md` explain-on-demand) places the runner-appropriate native
  skill trigger directly at the start of any suggested reply entering a stage that
  requires an entry skill (`poteto-mode`, `grill-with-docs`, `to-spec`, `to-tickets`,
  `implement`, `implement-spec`, `bstack-imp-crew`).

### D2. Native `pstack` formal route with three project-overlay constraints

- Upgrade `skills/bstack-setup/references/docs/guide/workflow.md` to four execution modes
  (Prototype/research, Direct small fix with no `work-docs/`, Matt formal route, and
  `pstack` formal route) plus a shared 6-item minimum change result.
- Add `skills/bstack-setup/references/docs/guide/workflow/pstack.md` defining only three
  workflow constraints on top of native `/poteto-mode`:
  1. **Two human gates:** Gate 1 locks external behavior, public boundaries, key tradeoffs,
     macro-unit plan, done predicate, and any upfront cross-vendor seat/data-scope
     authorization in one shot, followed by continuous execution; Gate 2 inventories
     remaining `pending owner confirmation` items via `bstack-check-acceptance` (requiring
     a clean rerun before landing), launches full CI in the background immediately, and
     combines final acceptance with explicit questions for optional cross-family Expert
     review, local landing on `main`, and whether to push `main`.
  2. **Tiered pacing:** parallel isolated-worktree sub-groups at `high` default effort
     (`xhigh` reserved for high-risk logic, concurrency/ABI boundaries, library swaps, or
     hard bugs) running build + targeted tests per sub-group; full equivalence checks, full
     suites, light CI, and concise `work-docs/<change>/change.md` rollups once per macro
     unit and at closeout.
  3. **Hard workflow red lines only:** single pointer to existing repo invariants and
     automated guards without duplicating them, documenting only workflow red lines (never
     auto-start any external cross-family review or cross-vendor transcript audit + 2-round
     hard cap, owner approval for irreversible actions including separate landing vs
     pushing `main`, final CI/device gate before landing, stop leftover background
     monitors before waiting on the owner).
- Update `skills/bstack-setup/workflows/{bootstrap,migrate,update}.md` and supporting
  references (`root-AGENTS.md`, `docs/README.md`, `issue-tracker.md`, `agent-setup.md`).

### D3. Matt 1.3.2 compatibility notes and `pstack` default effort mapping

- `planning.md`: `to-spec` confirmed `Testing Decisions` serve directly as pre-confirmed
  `tdd` seams; Spec Design Review is on-demand.
- `implementation.md`: `implement-spec` skips draft PR steps for local `work-docs/` repos;
  built-in automatic `code-review` receives `work-docs/<change>/spec.md` explicitly and
  does not blindly refactor for non-blocking Fowler code-smell heuristics.
- `review-and-landing.md`: separates route-native verification from owner-confirmed
  external Expert review, adds interrupted/content-filtered review disposition rules,
  avoids post-landing SHA-backfill commits, and splits Agent Retro (`/retro`) from
  Iteration Audit.
- `agent-environment.md`: preserves the `4379ce6` model catalog (Claude 5.6, Cursor
  GPT/Gemini/Grok, `pi` GLM-5.4 / MiniMax M4) and adds `## pstack harness mapping`
  defaulting routine implementation/refactoring/prose to `high` and keeping `xhigh` for
  high-risk tasks and adversarial reviews (respecting disabled-family policies).

### D4. `bstack-board` support for `change.md`

- Extend `scripts/bstack-board` (`CHANGE_RECORD_NAMES = ("spec.md", "change.md", "task.md")`
  and `"accepted"` in `_is_spec_closed`) so `pstack` formal-route `work-docs/<change>/change.md`
  records parse `Status`/`Stage`, suppress stale stage overrides once accepted, and
  register in `kqueue` file watches alongside `spec.md` and backwards-compatible `task.md`.
