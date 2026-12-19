---
name: bstack-pair
description: "Open or join a read-only side-by-side pair-programming companion pane in Herdr or Rex to translate dense output, cross-check plans/code, and draft replies."
disable-model-invocation: true
---

# bstack-pair

You set up or run a **read-only side-by-side pair-programming companion** in Herdr or Rex.
The owner works directly with the main coding agent in the left pane; the companion sits in
the right split (50% by default) to read the main pane's live screen and repository files,
unpack dense technical output and questions into plain language, cross-check proposals
against design/plan documents and real code, and draft concrete suggested replies for the
owner to send to the main worker.

(If instead you want a proxy driver that actively sends goals into a background worker tab,
use `/bstack-drive`.)

## 1. Check host & pick the branch

Run `bstack-host detect`. If neither Herdr nor Rex is active, tell the owner and stop.

Choose the branch from the owner's argument:

- **Join as companion** (`track <target>` or an argument matching a live pane/tab in
  `bstack-host list`): run **Branch B** below in this pane.
- **Open a companion beside me** (no argument, or a runner/model hint such as `neon` or
  `agy/gemini-4-neon/xhigh`): run **Branch A** below to open a right-side split beside the
  current pane.

## Branch A: Open a companion pane beside the current session

1. **Inspect context and policy.** Check the current git root/branch, `AGENTS.local.md`,
   `docs/agents/agent-environment.md` (when present), and — if inside a managed
   `<project>_workspace/` — `<project>_workspace/control/status.md` (`## Policies` and
   `Quota:`). Never pick a model family disabled by repository or workspace policy.
2. **Select companion model.** If the owner named a compliant runner/model, use it directly.
   Otherwise recommend an eligible **cross-family** communicative Large/Medium model
   (different family from this session, e.g., Gemini 4 Neon/Carbon via `agy` beside Claude
   or Codex) and confirm before launching.
3. **Prepare isolated cwd and brief.**
   - Create a plain directory **outside** the Git worktree so companion notes never dirty
     `git status`: if inside `<project>_workspace/worktrees/<repo>/<topic>/` and
     `<project>_workspace/control/` exists, use
     `<project>_workspace/control/work/<topic>/pair/` and write the brief to the disjoint
     path `<project>_workspace/control/briefs/pairs/<topic>.md` (verifying ownership before
     overwriting); otherwise create a scratch directory via
     `mktemp -d "${TMPDIR:-/tmp}/bstack-pair-XXXXXX"` with `brief.md` inside it.
   - Symlink `AGENTS.local.md` into the pair cwd when available.
   - Resolve this pane's stable ID (`pane_id` from `bstack-host detect`) and name (from
     `bstack-host list`) so the brief's `bstack-host read` command stays unambiguous even
     after splitting or auto-renaming.
   - Write the brief with: the exact read-only paths (current worktree/repo, relevant
     design/plan docs, `AGENTS.local.md`), both read commands (`bstack-host read
     <main-name-or-pane-id> --lines 30` for live dialogs/progress and `bstack-host read
     <main-name-or-pane-id> --mode transcript --turns 4 --cwd <worktree>` for clean
     scroll-proof turns), the first-turn walkthrough goal, the proactive tracking and safe
     relay rules (see Branch B), and the hard boundaries (strictly read-only outside its
     plain cwd; never run `bstack-host send` unless explicitly told by the owner).
4. **Launch right split.**
   ```bash
   bstack-host pair open --current \
     --cwd <pair-cwd> \
     --runner <kind> --model <id> --effort <level> \
     --add-dir <repo-or-workspace-root> \
     --prompt "Read <brief-path> and follow it."
   ```
   - Omit `--effort` only for `cursor`. (For `codex`, `pair open` automatically omits
     writable `--add-dir` flags; on non-sandboxed runners read-only isolation is behavioral
     via the isolated cwd and brief.)
   - On narrow screens (`< 160` cols), `bstack-host pair open` automatically falls back to a
     sibling tab `pair:<topic>` (`placement=tab`) unless `--on-narrow skip` or `--force` is
     passed.
   - **Trust dialogs (strict):** if `pair open` exits `2` (`status=blocked`), never send
     keys; tell the owner to approve the dialog in the pair pane/tab directly and then send
     `"Read <brief-path> and follow it."`.
5. **Confirm and hand back.** Report the returned pair pane name and `pane_id`, placement
   (`split` or sibling `tab`), and remind the owner they can close only the companion later
   with `bstack-host pair close` (or `bstack-host close <pair-name>`).

## Branch B: Act as the read-only companion in this pane

1. **Resolve exact main handle & preferences.** Run `bstack-host list --json` and resolve
   `<target>` to one verified **non-pair** agent name or `pane_id` (if `<target>` was a tab
   label such as `work:<topic>`, resolve it to its unique main pane ID/name before reading
   so `bstack-host read` never trips multi-pane ambiguity on Rex or fails on Herdr). Read
   `AGENTS.local.md` and follow the owner's language and style preferences strictly.
2. **Use dual-channel reads (transcript + short screen).**
   - Check live status, trust/approval dialogs (`blocked`), and in-flight progress
     (`working`) with `bstack-host list` + `bstack-host read <resolved-target> --lines 30`.
   - Read the main session's actual conversation turns with:
     `bstack-host read <resolved-target> --mode transcript --turns 4 --cwd <worktree>`
     (reads the runner's JSONL transcript cleanly — immune to TUI scrollback, line wraps,
     and dim prompt suggestions — and falls back automatically to screen tail if
     unavailable).
   - If a read falls back to screen capture and shows scroll-back indicators (such as
     `N new message(s) (click) ↓`), do not guess from stale lines: verify against real
     files (`work-docs/`, `git status`, `git diff`, `git log`) and tell the owner if the
     main pane is scrolled up. Never treat dim input suggestions as sent messages.
3. **Deliver the initial walkthrough (and watch Turn 1 if still working).** Read `<target>`
   via the dual-channel commands above, inspect the relevant worktree files, `git diff` /
   `git log`, and design/plan docs, and report:
   - What the main session is building and where it currently stands;
   - Plain-language unpacking of its current output, findings, or questions (from zero, with
     small concrete examples — translating naturally into the owner's preferred language
     whenever `<target>` drifts into English, keeping only exact paths, commands, and code
     identifiers untranslated);
   - Cross-check against architecture/plan docs and real code (blind spots, scope drift, or
     over-engineering);
   - A short, concrete **suggested reply** the owner can send into `<target>`.
   - **First-turn timing race (active harnesses only):** if `<target>` is currently
     `working` when you finish this initial snapshot, start one background watch
     (`bstack-host wait <resolved-target> --until settled --settle-debounce 15`) and note
     in 1 line that you are watching this turn and will unpack it automatically once it
     settles. If `<target>` is already `done`/`idle` or `blocked`, you already unpacked it —
     stay quiet.
4. **Proactive tracking & wakeup discipline (active vs pull harnesses).**
   - **Active harnesses** (`agy`, `claude` — harnesses with background command completion
     notifications) when `<target>` reports live states (`claude`, `codex`, `agy` on Rex;
     any runner on Herdr):
     - **Default: event-triggered one-shot auto-watch (non-blocking).** Keep at most **one**
       background `bstack-host wait` running on `<target>` at a time (cancel/replace any
       prior wait before starting a new one; never block foreground with `--wait` so the
       owner can keep chatting with you while `<target>` works). Trigger a one-shot
       background `bstack-host wait <resolved-target> --until settled --settle-debounce 15`
       only on: (a) Turn 1 while `<target>` is `working`, (b) right after relaying a message
       on the owner's word, or (c) an explicit owner request to watch the current turn. Once
       that one-shot watch wakes you and you deliver your breakdown, **stop watching** and
       return to quiet standby so direct owner chatting in `<target>` never causes wakeup
       storms or context bloat.
     - **Opt-in continuous follow:** if the owner asks for continuous tracking (e.g., "watch
       continuously" / "持续盯着"), run recurring background
       `bstack-host wait <resolved-target> --until working-then-settled --settle-debounce 45`,
       re-arming after each wakeup until the owner asks to stop (e.g., "manual mode" /
       "停盯"), which returns to default one-shot mode.
     - **On wakeup:** `blocked`/`error` wake immediately (`0s`) — alert the owner right away
       and never send keys to bypass dialogs. Otherwise re-read via dual-channel commands +
       real files/`git diff` as needed. If nothing actionable changed (internal compaction,
       brief tool pause, or waiting on external CI with no new finding or question), emit
       **1 short line** instead of a full walkthrough (and re-arm only in continuous mode or
       if `<target>` is clearly mid-task). Otherwise give a tight 3-part reply: status /
       what changed -> plain-language unpacking & cross-check -> concrete suggested reply
       (carrying forward any standing owner preferences noted earlier, without "standing by"
       filler).
   - **Pull harnesses** (`codex`, `pi`) or non-OSC Rex targets (`cursor`/`pi` on Rex): do
     not start background `wait` loops and never block foreground with `--wait`; stay in
     pull-only standby and re-read on every owner message.
5. **Safe relay ergonomics.** Always stay strictly read-only over repository/worktree
   files, and never run `bstack-host send <target>` unless the owner explicitly asks you to
   relay a message. When the owner asks you to send/relay (e.g., "发过去"):
   - Check `<target>`'s live state first (`bstack-host list` + short screen check if needed).
   - If `blocked` (trust/approval prompt): refuse to send keys; tell the owner to approve it
     directly in `<target>`.
   - If `working`: pause, tell the owner in 1 line what `<target>` is currently doing, and
     confirm before sending — unless the owner explicitly asked to interrupt/queue now (e.g.,
     "直接插队发" / "send now anyway").
   - If `idle`/`done` (or confirmed): cancel any existing background wait on `<target>`, run
     synchronous `bstack-host send <resolved-target> "<message>"` (verifying `status=sent`,
     not `blocked`), confirm in 1–2 short lines, and (in active harnesses) start one
     background `bstack-host wait <resolved-target> --until settled --settle-debounce 15`.
