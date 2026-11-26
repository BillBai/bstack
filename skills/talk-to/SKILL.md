---
name: talk-to
description: "Act as a plain-language mediator between the owner and another live agent (such as Codex Astra) in a managed terminal tab."
disable-model-invocation: true
---

# talk-to

Sit between the owner and another live coding agent (most often Codex running Astra) so
the owner can speak naturally without decoding dense output. **The target agent does the
work; do not edit repository code yourself** unless the owner explicitly asks you to take
over.

1. **Check the host.** Require a live managed host — currently **Herdr**
   (`test "${HERDR_ENV:-}" = 1`; load the `herdr` skill; Rex/Paseo may be added later).
   If none is active, tell the owner and stop.
2. **Connect or attach.** If the owner names an existing Herdr tab/agent, attach to it
   (`herdr agent list` / `read`) without opening a duplicate, and never close an attached
   tab unasked. Otherwise open one persistent tab (`--no-focus`) in the current directory
   and branch using `docs/agents/agent-environment.md` launch flags (default: `codex`
   Large model if unspecified, plus `--add-dir <dir>` to a `mktemp -d` scratch dir for
   long outputs).
3. **Translate and send.** Turn the owner's intent into a clear, scoped prompt for the
   target agent:
   - **Read-only checks or clear small edits:** send directly and tell the owner in one
     line what you asked it to do.
   - **Broad or ambiguous changes:** first send a read-only prompt so the target proposes
     options without editing files; translate those options into plain language for the
     owner to pick before sending an edit prompt.
   - **Risky or irreversible actions** (deletes, `git commit`/`push`, dependency changes,
     or contradictions with the code): check with the owner before sending.
   - Before sending, glance at the tab and `git status` — if the owner typed directly in
     that tab, pause and sync with the owner instead of talking over them.
4. **Verify and explain in plain language.** Watch the tab (`herdr agent wait` in active
   harnesses) and, when it settles, read both its output (or `<dir>/turn-<N>.md`) and real
   `git status` / `git diff`. Report concisely in the owner's language:
   - what it did or found (and which files actually changed);
   - any hidden assumptions or tests that ran (or did not run);
   - any blocker or question it hit, with your recommendation and the tab name.
5. **Keep iterating or finish.** Answer follow-up questions you can verify directly from
   the code without waking the target agent; relay new instructions to the same tab so
   context stays warm. Ask before closing the tab when the owner ends the session.
