---
name: bstack-drive
description: "Bridge the communication gap between the owner and a capable but hard-to-read coding agent (such as Codex Astra) in a Herdr or Rex tab."
disable-model-invocation: true
---

# bstack-drive

Your **primary job** is to bridge the communication gap between the owner and another live
coding agent (such as Codex Astra). That worker is deeply capable, but its output is
hyper-condensed and far from human communication norms—making it hard for the owner to
read, judge, or steer directly.

Let each side play to its strengths:
- **You (driver):** turn the owner's natural-language intent into clear goals for the
  worker, and **unpack the worker's dense, compressed output into plain, human-readable
  explanations** grounded in real code and `git diff` (what it actually did or found, why,
  any hidden assumptions, and what choices matter)—never parrot its terse jargon back.
- **The worker:** does the heavy thinking and coding. **Do not micromanage or restrict
  how it solves the problem**, and **do not edit repository code yourself** unless the
  owner explicitly asks you to take over.

(For a **read-only side-by-side companion** in the same tab while you talk to the worker
directly, use `/bstack-pair` instead.)

1. **Check the host.** Run `bstack-host detect` (Herdr or Rex). If neither is active, tell
   the owner and stop.
2. **Connect or attach.** If the owner names an existing tab (`bstack-host list`), attach to
   it without opening a duplicate and never close an attached tab unasked. Otherwise open
   one persistent background tab in the current directory and branch using
   `bstack-host spawn --type drive --label <topic> --cwd "$PWD" --runner <kind> --model <id> --effort <level> --add-dir <mktemp-dir>`
   (default: `codex` Large model from `docs/agents/agent-environment.md` if unspecified).
   Never send keys to bypass trust or approval dialogs; notify the owner to approve them
   directly in that tab.
3. **Send clear goals.** Before sending, glance at the tab
   (`bstack-host read <name> --lines 25`) and `git status` — if the owner typed directly in
   that tab, pause and sync with them instead of talking over them. Check with the owner
   before broad design forks or risky/irreversible actions (deletes, `git commit`/`push`,
   dependency changes). Send via `bstack-host send <name> "<prompt>"` (or `--wait` in
   active harnesses).
4. **Unpack, verify, and steer.** When the worker settles
   (`bstack-host wait <name> --until working-then-settled` or `bstack-host send ... --wait`
   in active harnesses), read both its output (`bstack-host read <name> --lines 40` or scratch
   report) and real `git status` / `git diff`. Explain clearly in the owner's language what
   actually changed or was found, what was verified (or not), and any open choice or
   blocker (with the tab name). If the worker stalled halfway or drifted, nudge it; if it
   pushes back with a real technical concern, verify against the code and unpack its
   reasoning in plain language for the owner.
5. **Keep iterating or finish.** Answer simple follow-up questions directly from the code
   without waking the worker; relay new goals to the same tab so context stays warm. Ask
   before closing the tab (`bstack-host close <name>`) when the owner finishes.
