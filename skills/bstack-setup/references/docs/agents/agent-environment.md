# Agent environment

This document is the daily operational reference for selecting, invoking, and collecting
results from agents and models across research, design discussion, implementation,
debugging, and code review. [The workflow](../guide/workflow.md) names a role and a tier;
this document maps them to a family, runner, model ID, and reasoning effort.

## Available agents and runners

- **Claude Code:** primary interactive agent and native runner for the Claude family.
- **Codex:** primary interactive agent and native runner for the OpenAI GPT family.
- **`agy` (Antigravity):** primary interactive agent and native runner for the Gemini
  family.
- **Cursor CLI (`agent` / `cursor-agent`):** supplementary interactive and review runner
  exposing limited Claude (`opus` / `sonnet`) and Gemini 4 (`carbon` / `neon`) models
  plus `grok-4.7`.
- **`pi`:** interactive agent and CLI runner for additional model families and for
  restricted backup endpoints (such as Claude when Claude Code is unavailable).
- **Herdr:** terminal multiplexer. When `HERDR_ENV=1`, cross-family agents run in their
  own Herdr tab so the owner can inspect their sessions directly.

A change's **model family** is the family of the model it runs on (Claude, OpenAI, or
Gemini), not the harness. In `pi` and Cursor CLI, the selected model determines the
family. Review rules compare model families.

## Runner availability and project policy

Configure this section per repository to match the current environment and project rules:

- **Primary families:** Claude (Claude Code), OpenAI (Codex), and Gemini (`agy`). Keep
  the repository ready to operate cleanly when any single primary harness (such as Claude
  Code) is temporarily unavailable.
- **Restricted or limited channels:** when a primary harness is unavailable, `pi` or
  Cursor CLI may provide limited-quota or higher-latency endpoints for that family (for
  example `<provider>/claude-opus-5.5` in `pi`, or `claude-opus-5-5` in Cursor CLI).
  Restricted channels are not used for routine interactive planning, implementation, or
  coordinators; reserve them for owner-selected reviews or targeted tasks.
- **Disabled families:** if a project forbids a family by policy (for example a no-Claude
  project), state that restriction here; review candidates then exclude that family across
  every runner (`claude`, `cursor`, and `pi`).

## Model tiers by family

The workflow names a tier, not a model version. Only Claude has an XL tier (`Fable`); all
other families start at Large.

| Family | XL | Large | Medium | Small | Native Agent / Runner |
| --- | --- | --- | --- | --- | --- |
| Claude | Fable | Opus | Sonnet | Haiku | Claude Code (also limited in Cursor CLI; backup in `pi`) |
| OpenAI | N/A | Astra | Sol | Terra | Codex |
| Gemini | N/A | Carbon, Neon | Carbon, Neon | Hydrogen | `agy` (Carbon / Neon also limited in Cursor CLI) |
| Grok | N/A | N/A | N/A | Grok-4.7 | Cursor CLI |
| Kimi | N/A | N/A | Kimi-K3.1-Pro | N/A | `pi` |
| DeepSeek | N/A | N/A | N/A | DeepSeek-Flash | `pi` |
| GLM | N/A | N/A | N/A | GLM | `pi` |

`Carbon` and `Neon` both cover Gemini's Large and Medium slots while their relative
strength is being evaluated. In Cursor CLI, only `claude-opus-5-5`, `claude-sonnet-5-5`,
`gemini-4-carbon`, `gemini-4-neon`, and `grok-4.7` are used; other Cursor models are
excluded. Add any additional project-configured `pi` families to this table when used.

## Current model versions and identifiers

Update this table when model versions change; the rest of the workflow names tiers only.
Replace `<provider>` with your configured `pi` provider name.

| Tier model | Current version | Runner / provider model ID |
| --- | --- | --- |
| Fable / Opus / Sonnet / Haiku | Claude Fable 5.2 / Opus 5.5 / Sonnet 5.5 / Haiku 5.5 | Claude Code: `fable` / `opus` / `sonnet` / `haiku`; Cursor CLI: `claude-opus-5-5-<effort>` / `claude-sonnet-5-5-<effort>`; `pi` backup: `<provider>/claude-opus-5.5` / `<provider>/claude-sonnet-5.5` |
| Astra / Sol / Terra | GPT-6.2 Astra / GPT-6.2 Sol / GPT-6.1 Terra | Codex: `gpt-6.2-astra` / `gpt-6.2-sol` / `gpt-6.1-terra` |
| Carbon / Neon / Hydrogen | Gemini 4 Carbon / Gemini 4 Neon / Gemini 4 Hydrogen | `agy` / Cursor CLI: `gemini-4-carbon` / `gemini-4-neon` / `gemini-4-hydrogen` (Cursor CLI uses `<id>-<effort>`, Carbon / Neon only) |
| Grok-4.7 | Grok 4.7 | Cursor CLI: `grok-4.7-<effort>` |
| Kimi-K3.1-Pro | Kimi K3.1 Pro | `pi`: `<provider>/kimi-k3.1-pro` |
| DeepSeek-Flash | DeepSeek-V4.1-Flash | `pi`: `<provider>/deepseek-v4.1-flash` |
| GLM | GLM-5.3 | `pi`: `<provider>/glm-5.3` |

In `agy`, `gemini-4-neon` and `gemini-4-hydrogen` support `low`, `medium`, `high`, and
`xhigh`, while `gemini-4-carbon` supports `low`, `medium`, and `high`. In `pi`, pass
`<provider>/<id>` with `--thinking <level>` or the `<provider>/<id>:<level>` suffix. In
Cursor CLI, model IDs encode effort (for example `claude-opus-5-5-xhigh`,
`gemini-4-neon-xhigh`, `grok-4.7-high`).

## General model role division

Use these generic strengths as planning defaults; the owner always confirms the actual
runner and model per session or review stage:

| Workload | Recommended tier / family pattern | Notes |
| --- | --- | --- |
| Architecture discussion, grilling, specs, and briefings | Primary family **XL** (`Fable`) or **Large** (`Opus`, `Neon`/`Carbon`, `Astra`) | Prioritize clear reasoning, concise plain-language explanations, and adherence to project invariants. |
| Implementation & refactoring | Primary family **Large** (`Opus`, `Astra`, `Neon`/`Carbon`) | Use `high` or `medium` effort for routine tickets; reserve `xhigh` for complex concurrency, algorithms, or tricky state machines. |
| Spec design review & post-implementation Expert review | **Cross-family Large/XL** (never the author/implementer's own family) | Prefer a different family than the one that wrote the spec or majority of code so blind spots do not repeat. |
| Hard debugging & second opinions | Primary **Large/XL** at `xhigh`/`high`, cross-checked by a second family when stuck | If a fix grows convoluted across edits, dispatch a fresh-context cross-family review to evaluate a simpler design. |
| Read-only lookups, log triage, and reference summaries | **Medium** or **Small** (`Sonnet`, `Sol`, `Carbon`/`Neon`, `Hydrogen`, `Haiku`, `Terra`) | Output is a lead with file/line citations; the main agent verifies cited lines before acting. |

## Selecting an agent, model, and thinking effort

### Roles

- **Eligibility for implementation and code review:** only the **Large** and **XL** tiers
  of the primary families (Claude, OpenAI, Gemini) implement, merge `implement-spec` work,
  or run regular, design, or expert reviews. Restricted channels (`pi` backup or limited
  Cursor CLI models) do not replace primary interactive development; use them only when
  the owner selects them.
- **Review selection (always owner-confirmed):** never start a review stage or pick a
  reviewer model automatically. Before **spec design review** (full changes) and before
  **post-implementation code review** (1 correctness reviewer for lightweight tasks;
  default concurrent `code-review` `Standards`/`Spec` + cross-family Expert for full
  changes, or owner-selected sequential stages), stop and ask the owner whether to run it
  and which eligible runner(s), model(s), and effort(s) to use:
  - Present the available Large/XL candidates permitted by project policy (respecting any
    disabled family), with a recommendation and brief reason.
  - For design review and expert review, prefer a family other than the author's or
    implementer's when making a recommendation; the implementer never acts as its own
    expert reviewer (when `/implement-crew` dispatches external helpers, base this on the
    family that actually wrote the code, not just the lead session's family).
  - Note practical reviewer tradeoffs when recommending (for example avoiding models that
    tend to over-engineer extreme edge cases at the cost of architectural simplicity
    unless the owner explicitly wants that check).
  - Once the owner confirms a stage and its reviewer(s), a targeted Round 2 check (when
    triggered by
    [review-and-landing.md](../guide/workflow/review-and-landing.md#convergence-and-review-records))
    uses the confirmed model(s) up to the **2-round hard cap** (even under full autonomous
    execution). If the owner skips a stage, record `Skipped by owner` in `review.md` (or
    `task.md` for a lightweight task).
- **`/poteto-mode` delegation:** when running prototypes or lightweight tasks via `pstack`
  (`/poteto-mode`), map subagent roles through `/setup-pstack`
  (`~/.claude/rules/pstack-models.md` or `~/.cursor/rules/pstack-models.mdc`) or to the
  Large/Medium tiers in this file.
- **Read-only lookups:** the Medium or Small tier may locate code and documents, look up
  facts in reference checkouts or upstream documentation, read a long build log and point
  to the failing step, or summarize reference source with file and line citations. A
  read-only lookup does not edit the repository, commit, or run a review or gate, and it
  does not replace the main agent's diagnosis. Its output is a lead; the main agent checks
  the cited files and lines before relying on it.

### Task routing

- **Main session choice:** the owner chooses which primary agent runs each work session at
  start; do not hardcode a single work-session agent in project documentation.
- **Same-family subtasks** (codebase exploration, parallel implementation slices, and
  same-family regular code reviews when the owner picks the main family): use the active
  harness's built-in **subagent** mechanism with a fresh context.
- **Cross-family tasks** (reviews where the owner picks another family, owner-approved
  external implementation waves under `/implement-crew`, mediated sessions under `/talk-to`,
  architecture second opinions, and cross-checking hard bugs): invoke the target family's
  native agent (Claude Code for Claude, Codex for OpenAI, `agy` for Gemini), or Cursor CLI
  / `pi` when chosen by the owner or when a native harness is unavailable.

### Thinking effort reference

Use these levels as defaults unless the task or owner specifies otherwise:

- **Architecture design, hard debugging, and all reviews (design, regular, expert):** `XL`
  with `high` effort, or `Large` with `xhigh` effort (use the model's highest supported
  level when `xhigh` is unavailable, such as `high` for `gemini-4-carbon`, or `high`/`max`
  on a `pi` endpoint).
- **Codebase exploration and straightforward implementation:** `Large` with `high` or
  `medium` effort (or `Medium`/`Small` for read-only lookups).
- **When uncertain:** inherit the main agent's current model and effort, or ask the owner.

### Permission for `pi` runs

When the owner explicitly selects a `pi` model during review confirmation, that choice
authorizes the `pi` run without a second permission prompt.

For ad-hoc read-only lookups or unexpected harness fallbacks from Claude Code, Codex,
`agy`, or Cursor CLI, ask the owner before the first `pi` run; the permission covers the
scope the owner states (one lookup, the session, or the change). When the main agent runs
in `pi`, it uses `pi` without asking.

When a stage's native harness is unavailable and `pi` stands in as a fallback on the same
tier and family, the task, its boundaries, its round limits, and its pass conditions stay
the same. Record the unavailable harness, the reason, and the `pi` model and effort that
ran (for a review, in `review.md` or `task.md`).

### Unavailable models and Codex content-filter fallback

- **Unavailable models:** before dispatch, confirm the runner accepts the requested model
  and effort; after the run, confirm the model the run reports. When a confirmed model is
  unavailable, report it and let the owner decide the substitute. Never substitute
  silently, and never count a missing step as passed.
- **Codex content-filter chunking and switching plan:** when a Codex session refuses or
  aborts a legitimate technical prompt or diff due to a content filter:
  1. Do not retry the exact same payload in a loop.
  2. **Chunk and strip noise:** split large diffs or prompts into smaller per-module or
     per-file chunks and omit unrelated raw logs, test fixtures, or hex/binary dumps so
     the reviewer reads only the focused technical context.
  3. **Switch runner/family if filtering persists:** if a clean, focused technical chunk
     still trips the filter, stop, report the filter refusal and the affected scope to the
     owner, and recommend switching that task or review round to another eligible primary
     family (for example `agy` or Claude Code) rather than working around the prompt text.

## Dispatching tasks and collecting results

### Execution and host integration

Choose the dispatch path based on whether Herdr is active:

1. **Inside Herdr (`HERDR_ENV=1`):** for every cross-family dispatch (reviews,
   `/implement-crew` external waves, `/talk-to` mediated sessions, or ad-hoc external
   tasks), open a new **Herdr tab** (`--no-focus`, `--env DISABLE_AUTO_UPDATE=true`, not a
   split pane) so the owner can inspect or step into the external agent's session directly.
   Do not fall back to print mode (such as `agy -p`) when Herdr is available. Always
   specify working directory (`--cwd`), model, and reasoning effort or thinking level
   explicitly.
2. **Outside Herdr:** for reviews and ad-hoc read-only tasks, invoke the external agent CLI
   non-interactively with explicit model, effort, and working directory arguments. Live
   collaborative skills (`/implement-crew`, `/talk-to`) require a supported managed host
   (Herdr today) rather than silently degrading to headless mode.

**Human confirmation boundary (strict):** never use `herdr agent send-keys` to dismiss or
bypass a directory trust dialog, workspace approval prompt, or any other human
confirmation dialog in an external agent tab. Wait with `herdr agent wait <name> --until
idle` (or report the blocked tab to the owner) and let the owner approve it directly.

### Unified reviewer permissions and handoff

All review stages (spec design, regular, and expert) share one permission model and
handoff format across both execution paths:

- **File-based result handoff (always, never screen-scraping):** export pinned inputs
  (diff, commit list) to a temporary directory outside the repository (`<dir>`, such as
  from `mktemp -d`), and instruct **every** reviewer to write its complete report to
  `<dir>/<report>.md`. Use Herdr (`herdr agent wait` / `read`) only to monitor completion;
  always read the complete review report from `<dir>/<report>.md`.
- Reviewers may read repository files and run shell commands (such as read-only `git`
  queries, binary inspection, or targeted builds and tests) when useful to verify a
  concern.
- **Repository boundary:** reviewers must **not** modify tracked repository files or leave
  non-ignored untracked files, and must not move `HEAD`; the complete report goes to
  `<dir>/<report>.md`. Temporary build artifacts and gitignored files are acceptable.
- **Verification:** repository `.agents/hooks/` guards block destructive git commands;
  after the review finishes, verify `git status --porcelain` and `git rev-parse HEAD` are
  unchanged (`bstack-review` checks both automatically) and read `<dir>/<report>.md`.

### Launching cross-family reviews (`bstack-review`)

Inside Herdr (`HERDR_ENV=1`), launch every cross-family review with the single command
`bstack-review` instead of manually exporting diffs or passing raw
`--dangerously-skip-permissions` flags:

```sh
bstack-review \
  --runner <claude|codex|agy|cursor|pi> \
  --model <model-id> \
  --effort <level> \
  --range <base>..<candidate> \
  --prompt-file <instructions.md>
```

| Runner (`--runner`) | Canonical `--model` and `--effort` examples | What `bstack-review` handles automatically |
| --- | --- | --- |
| `claude` | `--model opus --effort xhigh` or `--model fable --effort high` | Validates `base..candidate`, exports `commits.txt` + `diff-stat.txt` + `diff.patch` to `/tmp`, opens Herdr tab with `--env DISABLE_AUTO_UPDATE=true --no-focus`, passes `--add-dir <out-dir> --permission-mode auto`, verifies `git status --porcelain`, `HEAD`, and `<out-dir>/report.md`. |
| `codex` | `--model gpt-6.2-astra --effort xhigh` | Same export + tab + post-checks; passes `-C <repo> -m <model> -c model_reasoning_effort="<effort>" -s workspace-write --add-dir <out-dir>`. |
| `agy` | `--model gemini-4-neon --effort xhigh` or `--model gemini-4-carbon --effort high` | Same export + tab + post-checks; encapsulates `--dangerously-skip-permissions` and `--add-dir <out-dir>` inside `bstack-review` so callers never pass bare bypass flags. |
| `cursor` | `--model claude-opus-5-5-xhigh` or `--model gemini-4-neon-xhigh` | Same export + tab + post-checks; passes `--workspace <repo> --add-dir <out-dir> --model <model> --trust --force`. |
| `pi` | `--model <provider>/claude-opus-5.5 --effort high` | Same export + tab + post-checks; passes `--model <provider>/<id> --thinking <effort> --no-mcp`. |

Run `bstack-review --list-models` or `bstack-review --help` to inspect supported options
(including `--allow-empty-range`, `--no-wait`, and `--dry-run`).

### Manual Herdr launch table (`/implement-crew` and `/talk-to`)

For interactive external sessions other than reviews (`/implement-crew` worktree helpers
and `/talk-to` mediated sessions), open the tab with auto-update disabled:

```sh
herdr tab create --workspace "$HERDR_WORKSPACE_ID" --cwd <target-dir> --label <label> \
  --env DISABLE_AUTO_UPDATE=true --no-focus
```

Then start the chosen runner in `<root-pane>`:

| Runner (`--kind`) | Arguments after `herdr agent start <name> --kind <kind> --pane <root-pane> --` |
| --- | --- |
| `claude` | `--model <model> --effort <level> --add-dir <dir> --permission-mode auto` |
| `codex` | `-C <target-dir> -m <model> -c model_reasoning_effort="<level>" -s workspace-write --add-dir <dir>` |
| `agy` | `--dangerously-skip-permissions --model <model> --effort <level> --add-dir <dir>` |
| `cursor` | `--workspace <target-dir> --add-dir <dir> --model <model> --trust --force` |
| `pi` | `--model <provider>/<id> --thinking <level> --no-mcp` |

For `/implement-crew`, each external helper edits only inside its own isolated worktree
(for Codex in a linked worktree, also pass `--add-dir "$(git rev-parse --git-common-dir)"`
so `git commit` works under `workspace-write`) and commits completed tickets to its ticket
branch while writing a short handoff note to `<dir>`. For `/talk-to`, the target agent
works in the agreed directory under the mediator's supervision and writes long turn
outputs to `<dir>` when requested. Confirm exact model IDs and effort syntax accepted by
each installed CLI (`agy models`, `agent models`, `pi --list-models`).

### Context and result checks

- Pass a self-contained prompt naming the task objective, exact files to read (relevant
  plan/spec, code paths, pinned diff, or prior findings), the repository non-modification
  boundary, and the target report path `<dir>/<report>.md`.
- After execution, verify the session completed without model/API errors, confirm
  `git status --porcelain` and `HEAD` are unchanged, and confirm `<dir>/<report>.md` is
  complete. Missing, truncated, or errored runs do not count as completed tasks or passing
  reviews.
