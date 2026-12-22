---
name: bstack-imp-crew
description: "Run implement-spec while dispatching tickets and exploration to external agents (Codex, agy, Claude) in isolated worktrees and Herdr/Rex tabs alongside local work."
disable-model-invocation: true
---

# bstack-imp-crew

Read and follow Matt Pocock's `implement-spec` skill (`task graph`, `frontier`,
`integration branch`, `context pointers`, `worktrees`, `tdd`, and `merger`), with these
adaptations so any ticket or exploration step can run on an **external agent** instead of
only a built-in subagent:

1. **Check the host first.** Live external sessions require Herdr or Rex — run
   `bstack-host detect`. If neither is active, tell the owner and ask whether to use
   `/implement` or `/implement-spec` instead. Ensure `spec.md` and `tickets/` are committed
   on the integration branch before creating worktrees.
2. **Assign wave by wave, not all at once.** For the current frontier (and optional
   exploration step), propose which tickets stay local (direct in-session or native
   subagent) and which go to an external agent (`codex`, `agy`, or `claude`, with model
   and effort from `docs/agents/agent-environment.md`). Wait for owner confirmation before
   dispatching each wave, unless the owner asks to run multiple waves continuously.
3. **Run each external agent in its own worktree and tab.**
   - Create an isolated worktree from the integration branch tip (e.g.
     `../worktrees/<repo>/<change>-t<NN>/` on branch `<change>/t<NN>`), and symlink
     gitignored `AGENTS.local.md` when present.
   - Launch a background tab via `bstack-host spawn --type crew --label <change>-t<NN> --cwd <worktree> --runner <kind> --model <id> --effort <level> --add-dir <scratch-dir> --prompt "<short pointer prompt>"`
     (for **Codex** in a linked worktree, also pass
     `--add-dir "$(git rev-parse --git-common-dir)"` so `git commit` works under
     `workspace-write`). Never bypass trust or approval dialogs.
   - Keep the brief short and pointer-based (`spec.md`, `tickets/<NN>-*.md`, and any
     exploration notes). Instruct the helper to edit only code/tests and its own ticket
     file (**never `spec.md`**, so parallel helpers do not conflict), record its model in
     ticket `Comments` (`Implemented by <runner>/<model>`), commit on its branch, and
     write a brief summary (status, changes, tests, any pending decisions) to
     `<scratch-dir>/t<NN>.md` outside the repo.
4. **Monitor, explain, and relay.** Watch external tabs
   (`bstack-host wait <name> --until working-then-settled` in active harnesses;
   `bstack-host list` / `read` on demand in pull harnesses) while doing local work. When a helper needs input or produces dense output, alert the owner with the
   tab name and explain what it is saying in plain language against `git diff` and
   `spec.md`. Relay owner instructions via `bstack-host send`; never make design decisions
   on the owner's behalf.
5. **Verify and merge on the integration branch.** Check `<scratch-dir>/t<NN>.md`,
   `git diff --stat`, key hunks, and re-run relevant tests (rather than reading every line
   of diff into context), then merge its branch into the integration branch (using a fresh
   merger on conflicts), fold pending decisions into `spec.md`, and advance to the next
   frontier wave.
6. **Honor `bstack` gates.** Adapt `implement-spec`'s closing steps for local `work-docs/`
   repositories:
   - Skip draft PR / ready-for-review steps; let `implement-spec`'s built-in same-family
     two-axis `code-review` (`Standards` and `Spec`) run automatically with the base ref
     and explicit `work-docs/<change>/spec.md` path and apply confirmed fixes.
   - After all tickets merge, built-in `code-review` finishes, and the full local test
     suite passes, **stop and ask the owner** whether to run an optional cross-family
     **Expert review** and which runner(s), model(s), and effort(s) to use (avoiding the
     model family that actually implemented most of the code).
   - **Keep worktrees, branches, and helper tabs** until the owner approves cleanup
     (`bstack-host close <name>`).
