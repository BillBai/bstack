# <project-name>

`<project-name>` is <one-sentence statement of what the project is and accomplishes>. It
contains <core components owned by this repository>:

- **`<component-1>`:** <concise responsibility and output>.
- **`<component-2>`:** <concise responsibility and output>.

See the [roadmap](docs/plans/roadmap.md) for scope and repository boundaries.

## Current Focus

**<M1 — milestone title>** is the active milestone. Read its
[milestone plan](docs/plans/m1-skeleton/milestone.md) and
[iteration plan](docs/plans/m1-skeleton/iteration-plan.md). Its iterations have not been
planned yet.

No change is currently active; the next step is M1 iteration planning with the owner.

## Required reading

Read every item that matches your task:

- **Always:** read `AGENTS.local.md` at the repository root when it exists. It is
  gitignored and holds each member's personal rules (conversation language, explanation
  style, reporting preferences). It cannot relax the working rules below.
- **Current work:** start with **Current Focus** above and read the linked milestone
  documents.
- **Any non-trivial work:** read [workflow](docs/guide/workflow.md) and the active
  change's records under `work-docs/` when present.
- **Architecture, design, or invariants:** read
  [the architecture](docs/arch/architecture.md).
- **Design discussions or naming:** read [GLOSSARY.md](GLOSSARY.md) and
  [domain documentation](docs/agents/domain.md).
- **Prior art or upstream references:** read
  [prior art and references](docs/guide/prior-art-and-refs.md).
- **Task delegation or model selection:** read
  [agent environment](docs/agents/agent-environment.md).
- **Agent hooks or hook wiring:** read `.agents/hooks/README.md` when the repository
  has hooks.

## Working rules

- **Workflow and stopping points.** Route every task through
  [workflow](docs/guide/workflow.md) (research/prototype, direct small fix, Matt Pocock
  formal route, or `pstack` formal route) and read only the phase sub-document for the
  current stage. Formal changes start with a natural plain-language explanation of the
  goal, background, and place in the system before diving into questions or code. After
  implementation starts, work continues until a workflow stopping condition applies;
  optional external cross-family reviews and cross-vendor audits never start automatically
  and always require explicit owner authorization of runner(s), model(s), effort(s), and
  data scope. Full autonomous execution never overrides the 2-round hard cap on external
  cross-family review loops. Normal working-branch pushes to trigger CI need no
  confirmation; landing on `main`, pushing `main`, force-pushing, deleting remote refs,
  and other destructive or hard-to-reverse actions require explicit owner instruction.
- **Work records.** Record planning and design decisions in their owning document under
  `docs/plans/`, research conclusions in `research/` or `docs/topics/`, and a formal
  change's design decisions and verification evidence in `work-docs/<change>/spec.md`
  (Matt route) or `work-docs/<change>/change.md` (`pstack` route), with compact
  cross-family review dispositions in `review.md` or `change.md`. Direct small fixes with
  no design tradeoffs need no `work-docs/` directory and carry their summary in the commit
  message and acceptance report. Preserve verbatim owner decisions and corrections in
  their original language beside the decision they shaped. A formal change's stage lives
  only in the `Status` and `Stage` lines of its `spec.md` or `change.md`; Current Focus
  routes and carries no stage text.
- **Reference checkouts.** Keep `../ref/` checkouts in the parent workspace read-only. New
  implementation lives in this repository.
- **Agent guidance.** Edit `AGENTS.md` and `.agents/` (including hook scripts in
  `.agents/hooks/`) as canonical sources. Keep `CLAUDE.md`, `.agents/hooks.json` (`agy`),
  and per-tool directories (`.claude/`, `.codex/`, `.pi/`) as thin wiring pointing at
  them, and preserve user-global settings.

## Writing

These rules apply to repository documents, code comments, commit messages, and owner
reports:

- Lead with the conclusion or recommendation, followed by necessary background and
  numbered points. Do not announce structure ("In short", "下面详细展开").
- Answer the question asked without unrequested proposals, offers to start work, or
  commentary on how large or hard the work is.
- Use ordinary technical terms without metaphors, idioms, or coined shorthand. Keep
  verbatim owner quotes in their original language.
- Keep one idea per sentence and keep paragraphs short.
- Define a name, abbreviation, or number on first use, and add recurring project terms to
  `GLOSSARY.md`. State what each cited number refers to.
- Live documents describe the current design. Historical reasoning belongs in the relevant
  decision section, `spec.md`, or ADR.
- Contrast only options that were actually raised or weighed.
- Report verification with the command or suite and passed, failed, and skipped counts.
  Write passed and failed, not red and green. Durable prose and commit messages omit the
  counts.
- Ask one to three questions at a time, and ask heavy decisions alone. Give a recommended
  answer and brief reason for each question.
