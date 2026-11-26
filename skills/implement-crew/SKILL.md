---
name: implement-crew
description: "Run implement-spec while allowing tickets and exploration to be dispatched to external agents (Codex, agy, Claude) in isolated worktrees alongside local work."
disable-model-invocation: true
---

# implement-crew

Read and follow Matt Pocock's `implement-spec` skill (`task graph`, `frontier`,
`integration branch`, `context pointers`, `worktrees`, `tdd`, and `merger`), with these
adaptations so any ticket or exploration step can run on an **external agent** instead of
only a built-in subagent:

1. **Check the host first.** Live external sessions require a supported managed host —
   currently **Herdr** (`test "${HERDR_ENV:-}" = 1`; load the `herdr` skill). If not in a
   supported host, tell the owner and ask whether to use `/implement` or `/implement-spec`
   instead. Make sure `spec.md` and `tickets/` are committed on the integration branch
   before creating worktrees.
2. **Assign wave by wave, not all at once.** For the current frontier (and optional
   exploration step), propose which tickets stay local (direct in-session or native
   subagent) and which go to an external agent (`codex`, `agy`, or `claude`, with model
   and effort from `docs/agents/agent-environment.md`). Wait for owner confirmation before
   dispatching each wave, unless the owner asks you to run multiple waves continuously.
3. **Run each external agent in its own worktree and tab.**
   - Create an isolated worktree from the integration branch tip (e.g.
     `../worktrees/<repo>/<change>-t<NN>/` on branch `<change>/t<NN>`), and symlink
     gitignored `AGENTS.local.md` when present.
   - Open a background tab (`--no-focus`) using the flags in
     `docs/agents/agent-environment.md`. For **Codex** in a linked worktree, also pass
     `--add-dir "$(git rev-parse --git-common-dir)"` so `git commit` works inside
     `workspace-write`.
   - Keep the brief short and pointer-based (`spec.md`, `tickets/<NN>-*.md`, and any
     exploration notes). Instruct the helper to edit only code/tests and its own ticket
     file (**never `spec.md`**, so parallel helpers do not conflict), record its model in
     ticket `Comments` (`Implemented by <runner>/<model>`), commit on its branch, and
     write a brief summary (status, changes, tests, any pending decisions) to a scratch
     file `<dir>/t<NN>.md` outside the repo.
4. **Monitor, explain, and relay.** Watch external tabs (`herdr agent wait` in active
   harnesses; check on demand in pull harnesses) while doing local work. When a helper
   needs input or produces hard-to-read output (such as dense Codex Astra output), alert
   the owner with the tab name and explain what it is saying in plain language against
   `git diff` and `spec.md`. If the owner tells you what the helper should do next,
   translate and relay that instruction; never make design decisions on the owner's
   behalf.
5. **Verify and merge on the integration branch.** Do not read every line of a helper's
   diff into your context — check `<dir>/t<NN>.md`, `git diff --stat`, key hunks, and
   re-run the relevant tests, then merge its branch into the integration branch (using a
   fresh merger on conflicts), fold any pending decisions into `spec.md`, and advance to
   the next frontier wave.
6. **Honor `bstack` gates.** Override `implement-spec` steps 7 and 9:
   - After all tickets merge and the full local test suite passes, **stop and ask the
     owner** whether to run code review and which reviewer(s) to use (for Expert Review,
     avoid the model family that actually implemented most of the code).
   - **Keep worktrees, branches, and helper tabs** until the owner approves cleanup.
