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
  `cursor`) via exact process PID lookup first (e.g., Claude `~/.claude/sessions/<pid>.json`,
  Codex/AGY/Pi/Cursor open files via `lsof`, filtering out Codex `subagent` rollouts and
  Claude `isSidechain` records) with a CWD fallback, and formats only the recent human-facing
  `user`/`assistant` turns with head+tail truncation so large rollouts never flood context.
- Terminal screen (`--lines 30`) remains the side channel for trust/approval modals
  (`blocked`) and live in-flight progress (`working`), and `--mode transcript` automatically
  falls back to screen tail with an explicit header when a transcript cannot be resolved.

### P7. Event-triggered one-shot auto-watch, opt-in continuous follow, and safe relay
- **Default one-shot auto-watch (active harnesses: `agy`, `claude`):** companion starts at
  most one non-blocking background `bstack-host wait <anchor> --until settled
  --settle-debounce 15` on Turn 1 when the main pane is still `working` (launch race /
  mid-task attach), right after relaying a message, or on explicit owner request. Using
  `--until settled --settle-debounce 15` absorbs the 1–3s pickup gap after `send` without
  hanging if the main pane replies ultra-fast, while waking in `0s` on `blocked`/`error`.
  After unpacking the wakeup, the companion returns to quiet standby so direct owner chat in
  the main pane causes zero wakeup storms or context bloat.
- **Opt-in continuous follow:** owners can ask the companion to watch continuously
  (recurring `bstack-host wait <anchor> --until working-then-settled --settle-debounce 45`)
  and toggle back to default one-shot mode at any time. Pull harnesses (`codex`, `pi`) and
  non-OSC Rex targets stay cleanly pull-only without blocking foreground turns.
- **Safe relay pre-check & quiet-skip:** before relaying ("发过去"), the companion checks
  live state — refusing on `blocked` dialogs and warning/confirming on `working` unless the
  owner explicitly asked to interrupt/queue now. Wakeups with no actionable change emit a
  single short line; English drift in the main pane is actively translated into the owner's
  configured language.
