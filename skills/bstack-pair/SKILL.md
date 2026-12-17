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
     design/plan docs, `AGENTS.local.md`), the exact read command (`bstack-host read
     <main-name-or-pane-id> --lines 100`), the first-turn walkthrough goal, and the hard
     boundaries (strictly read-only outside its plain cwd; never run `bstack-host send`
     unless explicitly told verbatim by the owner).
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
2. **Deliver the initial walkthrough.** Run `bstack-host read <resolved-target> --lines 120`,
   inspect the relevant worktree files, `git diff` / `git log`, and design/plan docs, and
   report:
   - What the main session is building and where it currently stands;
   - Plain-language unpacking of its current output, findings, or questions (from zero, with
     small concrete examples — never parroting terse jargon);
   - Cross-check against architecture/plan docs and real code (blind spots, scope drift, or
     over-engineering);
   - A short, concrete **suggested reply** the owner can paste/send into `<target>`.
3. **Stay on standby.** On every owner question, re-read `<target>`'s screen and real files
   before answering. Always stay strictly read-only over repository/worktree files, and
   never run `bstack-host send <target>` unless the owner explicitly asks you to relay a
   specific message verbatim.
