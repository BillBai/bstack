# bstack-pair: side-by-side pair-programming companion design

Status: approved by owner and implemented (2026-12-17) across `bstack-host`, `bstack-board`,
`bstack-control`, and `/bstack-pair`.

## Goal

Productize a side-by-side pair-programming mode across both **Rex** and **Herdr**:

- **Left pane (main worker):** A strong coding agent (`work-<topic>`) working directly in
  its worktree inside tab `work:<topic>`.
- **Right pane (read-only pair companion):** A communicative companion agent (`pair-<topic>`,
  50% split by default) in an isolated plain directory that reads the main pane's live screen
  (`bstack-host read`) and the worktree/plan docs on demand, translates dense technical
  output into plain language, cross-checks proposals against architecture docs and real code,
  and drafts concrete suggested replies for the owner — without editing repository files or
  messaging the main pane unless explicitly instructed verbatim.

## Decisions

### P1. Separate `/bstack-pair` skill + `bstack-control` integration (keeping `/bstack-drive` distinct)
- `/bstack-drive` is a proxy driver that actively sends goals (`bstack-host send` + `wait`)
  into a background worker tab. Mixing active driving with a strictly read-only companion in
  one skill risks behavioral bleed.
- `skills/bstack-pair/SKILL.md` (`disable-model-invocation: true`, zero context tokens until
  invoked) supports both standalone invocations: spawning a right split beside the current
  pane (`Branch A`) and joining an already-opened pane as the read-only companion tracking a
  target pane (`Branch B`).
- `bstack-control` integrates pairing first-class via `references/pair-brief.md` and
  `bstack-host pair`, supporting opt-in at dispatch, mid-session attach, and pair-only
  detach/swap while obeying project disabled-family policies and recommending cross-family
  models.

### P2. Dedicated `bstack-host pair open | close | status` subcommand
- Parallels `bstack-host board` while sharing internal `_bootstrap_block` (Rex) and
  `_bootstrap_agent_in_pane` (Herdr) launch/trust-dialog helpers with `spawn`.
- Deterministic pane naming (`pair-<topic>`, 32-char `AGENT_NAME_RE` safe, requiring a
  non-empty `pair-` suffix on generated and explicit names) preserves tab label
  `work:<topic>`. On Rex, an unnamed anchor block is automatically renamed to a unique,
  non-reserved name (never `pair-*`, `shell`, or `bstack-board`, failing closed on rename
  failure) before splitting so multi-pane filtering never hides or mislabels the main pane.
- Strict fail-closed directory trust handling: checks live status and visible dialog before
  sending text and before Enter; never sends keys on trust/approval prompts; returns
  `status=blocked` with exit code `2` (including on retries against an already-blocked pair).
- Pair-specific launch policy: omits writable `--add-dir` flags on `codex` (limiting writes
  to the isolated plain `--cwd`), while documenting behavioral read-only isolation on
  non-sandboxed runners.

### P3. Width guard (`--min-cols 160`) and graceful narrow-screen fallback
- Defaults to `--ratio 50 --min-cols 160 --on-narrow fallback-tab` (with `--on-narrow skip`
  and `--force` overrides).
- Reuses Rex `_effective_window_columns()` (avoiding false 80-col skips on unfocused new
  tabs) and Herdr `_pane_columns()`. When a screen is narrower than `160` cols, falls back
  cleanly to a sibling background tab `pair:<topic>` (`placement=tab`) with a clear warning.

### P4. Role-aware pane-safe `bstack-host close`
- Adds explicit `--pane` / `--tab` flags and role-aware safe `auto` defaults across Rex and
  Herdr:
  - `bstack-host close pair-<topic>` (or `bstack-host pair close <main>`) closes **only**
    the pair pane, never the sibling `work-<topic>` session.
  - `bstack-host close work-<topic>` closes the whole tab when its only companions are
    `pair-*`, `bstack-board`, or unnamed shells (preserving one-shot cleanup).
  - `bstack-host close work:<topic>` (tab label) closes the whole tab cleanly without
    triggering multi-pane ambiguity errors.
  - When two unrelated named non-pair agents share a tab, `close <agent>` closes only the
    targeted pane unless `--tab` is passed.

### P5. Isolated CWD, single-row `status.md`, zero pair wait loops, and `bstack-board` badges
- Pair cwd lives outside Git worktrees at `control/work/<topic>/pair/` (or `work/<topic>/pair/`
  in chief), with briefs in the disjoint `control/briefs/pairs/<topic>.md`
  (`briefs/pairs/<topic>.md` in chief, archived under `archive/briefs/pairs/`) so companion
  briefs never collide with a work item named `pair-*`. Cleanup removes empty `pair/`
  directories while preserving non-empty saved notes.
- `status.md` keeps one row per work item (`Session`: `` `work-<topic>` + `pair-<topic>` ``);
  active coordinators run `bstack-host wait` **only** on the main pane (at most a one-shot
  `--until idle` on `pair-<topic>` if blocked on a startup trust dialog).
- `bstack-board` excludes `pair-*` from primary work matching, pairs by `(host, workspace_id,
  tab_id)` (immune to 32-char truncation) or name/tab fallback, renders a compact
  `+pair:<runner>` (or alert `+pair!<runner>`) badge + inspector line on the main card, and
  groups same-tab `pair-*` sessions beneath their parent in Chief View 2.

### P6. Dual-channel transcript + screen reads (`bstack-host read --mode transcript`)
- Terminal screen capture misses latest turns when full-screen TUIs (such as Claude Code)
  are scrolled up (`N new message(s) (click) ↓`), and stripping ANSI makes dim ghost-text
  prompt suggestions indistinguishable from typed input.
- `bstack-host read <target> --mode transcript [--turns N] [--max-chars M] [--cwd <dir>]`
  resolves the live runner's local JSONL transcript (`claude`, `codex`, `agy`, `pi`,
  `cursor`) fail-closed: Tier 1 exact host session ref (Herdr `agent_session`), Tier 2 exact
  process PID match bound to the runner's own process record (Claude
  `~/.claude/sessions/<pid>.json`; Codex/AGY/Pi/Cursor open files via `lsof`, filtering out
  Codex `subagent` rollouts and Claude `isSidechain` records), and Tier 3 unambiguous CWD
  match (only when 1 verified candidate exists; AGY never guesses from CWD). Known missing
  session IDs and ambiguous multi-session directories fall back cleanly to labeled screen
  capture rather than attributing another session's conversation.
- Output keeps bounded $O(\text{turns})$ memory, verifies `step_index` + record type when
  recovering truncated AGY entries from `transcript_full.jsonl`, reconciles mixed Codex
  `response_item` + `event_msg` logs, enforces exact `--max-chars` length budgets including
  omission markers, sanitizes lone UTF-16 surrogates, and keeps `--lines 30` screen capture
  as the side channel for trust/approval modals (`blocked`) and live `working` progress.

### P7. Event-triggered one-shot auto-watch, opt-in continuous follow, and safe relay
- **Default one-shot auto-watch (capability-gated):** starts at most one non-blocking
  background `bstack-host wait <anchor> --until settled --settle-debounce 15` only when both
  the companion harness supports background completion notifications (`agy`, `claude`) and
  the main pane reports live agent states (`idle`/`working`/`done`/`blocked`) — triggered on
  Turn 1 when still `working` (re-checking state before exit), right after a confirmed relay,
  or on explicit owner ask. Wakes in `0s` on `blocked` (and `error`/`exited` on Rex; Herdr
  uses its supported `working`/`blocked` status set and propagates non-timeout wait errors).
- **Opt-in continuous follow & incident-once discipline:** owners can enable recurring
  `bstack-host wait <anchor> --until working-then-settled --settle-debounce 45` (restored
  after relays) and toggle back to default one-shot mode anytime. On `blocked`/`error`, the
  companion alerts **once** and suspends re-arming until cleared; on `exited` or wait command
  failure, it alerts once and stops permanently.
- **Safe relay (`--if-settled`) & active translation:** ordinary relays ("发过去" for the
  last unambiguous draft) use `bstack-host send --if-settled` (refusing if the pane resumed
  `working` before text or before Enter, and requiring `status=sent` + `submitted=true`
  before confirming/watching), while explicit interruptions omit `--if-settled`. Wakeups with
  no actionable change emit a single short line; English drift in the main pane is actively
  translated into the owner's configured language.
