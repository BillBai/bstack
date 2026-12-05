# Local agent rules

Personal rules for agents working in this checkout. Git ignores this file, and each member
edits it freely, on any topic. It adds to `AGENTS.md` and cannot relax its working rules.
For Claude Code auto-loading, keep a gitignored `CLAUDE.local.md` at the repository root
containing `@AGENTS.local.md`.

## Language

- Discuss work with me in Chinese. Write natural Chinese without jargon such as 落地, 对齐,
  or 闭环, and without single-character slang verbs such as 崩, 挂, or 抛.
- Write repository prose, code comments, and commit messages in English.

## Working preferences

- Explain each point from zero in short plain sentences, with one small example such as a
  code snippet or a flow sketch.
- Never list bare record, ticket, or finding IDs. State the concrete issue or conclusion
  first, then put the ID in parentheses (for example, "Missing null guard on empty config
  (F3)", not "F3").
- In a control session, report waiting work sessions only as one-line pointers (session
  name, tab, and wait kind); never copy the work session's original question, options, or
  background.
- When returning to an older session or reporting acceptance for a side branch or
  lightweight task, open with a one-sentence background summary before presenting results
  or next steps.
- When a design or fix keeps getting more convoluted across edits, stop patching and
  dispatch a fresh-context review or re-evaluation to find a simpler design.
- Correctness comes first. When evidence shows an earlier decision of mine is wrong,
  recommend the correct design and cite the evidence.
- Design on merit. Do not add constraints that neither the requirements nor the
  architecture ask for, such as keeping a diff small or matching an old output byte for
  byte.
- In review reports, lead with architecture, ownership, dependencies, and readability,
  then edge-case defects.
- Before implementing a plan of several changes, walk me through it in the conversation:
  the background first, then one change per message.
