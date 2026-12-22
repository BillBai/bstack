# Agent environment

Operational reference for mapping workflow roles and tiers ([workflow.md](../guide/workflow.md))
to a model family, runner, model ID, and thinking effort. Runner launch flags and host
plumbing live solely in `bstack-host` and `bstack-review` (run `--help` or
`bstack-host models` to inspect).

## Available agents, runners, and hosts

- **Primary native runners:** **Claude Code** (`claude`, Claude family), **Codex**
  (`codex`, OpenAI GPT family), and **`agy`** (Antigravity, Gemini family).
- **Supplementary / backup runners:** **Cursor CLI** (`agent` / `cursor-agent`, OpenAI
  GPT-6.3 Astra / GPT-6.2 Sol / GPT-6.1 Terra, Gemini 4 Carbon / Neon / Hydrogen, and
  `grok-4.7`) and **`pi`** (additional families and restricted backup endpoints when a
  primary harness is unavailable).
- **Managed hosts:** **Herdr** (`HERDR_ENV=1`) or **Rex** (`REX_BLOCK` set). When either
  is active, cross-family sessions launch in a new background tab via `bstack-review` or
  `bstack-host` so the owner can inspect or step in directly.

A change's **model family** is the family of the model it runs on (Claude, OpenAI, or
Gemini), not the harness. Review rules compare model families.

## Runner availability and project policy

Configure this section per repository:

- **Primary families:** Claude, OpenAI, and Gemini. Keep the repository ready to operate
  cleanly when any single primary harness is temporarily unavailable.
- **Restricted channels:** reserve `pi` backups and limited Cursor CLI models for
  owner-selected reviews or targeted tasks, not routine interactive work or coordinators.
- **Disabled families:** if a project forbids a family by policy (for example a no-Claude
  project), state it here; review candidates exclude that family across every runner.

## Model tiers and current identifiers

Update this table when model versions change; the rest of the workflow names tiers only.
Only Claude has an XL tier (`Fable`); all other families start at Large. Replace
`<provider>` with your configured `pi` provider name.

| Family | Tier | Current version | Runner / provider model ID | Effort syntax |
| --- | --- | --- | --- | --- |
| Claude | XL / Large / Medium / Small | Claude Fable 5.2 / Opus 5.6 / Sonnet 5.6 / Haiku 5.5 | `claude`: `fable` / `opus` / `sonnet` / `haiku`; `pi`: `<provider>/claude-opus-5.6` / `claude-sonnet-5.6` | `claude`: `max`/`xhigh`/`high`/`medium`/`low`; `pi`: `high`/`max`/`medium`/`low` |
| OpenAI | Large / Medium / Small | GPT-6.3 Astra / GPT-6.2 Sol / GPT-6.1 Terra | `codex`: `gpt-6.3-astra` / `gpt-6.2-sol` / `gpt-6.1-terra`; `cursor`: `gpt-6.3-astra-<effort>` / `gpt-6.2-sol-<effort>` / `gpt-6.1-terra-<effort>` | `codex`: `persistent`/`ultra`/`max`/`xhigh`/`high`/`medium`/`low` (`persistent`: `astra` only); `cursor`: encoded in model ID (`max`/`xhigh`/`high`/`medium`/`low`) |
| Gemini | Large & Medium / Small | Gemini 4 Carbon, Gemini 4 Neon / Gemini 4 Hydrogen | `agy`: `gemini-4-carbon` / `gemini-4-neon` / `gemini-4-hydrogen`; `cursor`: `gemini-4-carbon-<effort>` / `gemini-4-neon-<effort>` / `gemini-4-hydrogen-<effort>` | `agy`: `xhigh`/`high`/`medium`/`low` (`carbon` max: `high`); `cursor`: encoded in model ID |
| Grok | Small | Grok 4.7 | `cursor`: `grok-4.7-<effort>` | encoded in model ID |
| Kimi | Medium | Kimi K3.1 Pro | `pi`: `<provider>/kimi-k3.1-pro` | `--thinking <level>` |
| MiniMax | Medium | MiniMax M4 / MiniMax M4 Highspeed | `pi`: `<provider>/minimax-m4` / `minimax-m4-highspeed` | `--thinking <level>` |
| DeepSeek | Small | DeepSeek-V4.1-Flash | `pi`: `<provider>/deepseek-v4.1-flash` | `--thinking <level>` |
| GLM | Small | GLM-5.4 | `pi`: `<provider>/glm-5.4` | `--thinking <level>` |

`Carbon` and `Neon` both cover Gemini's Large and Medium slots while their relative
strength is evaluated. In Cursor CLI, use only the models listed above. Confirm exact
model IDs accepted by installed CLIs with `agy models`, `agent models`, or `pi --list-models`.

## Role division, eligibility, and effort defaults

| Workload | Default tier / family pattern | Default effort |
| --- | --- | --- |
| Architecture, grilling, specs, briefings | Primary **XL** (`Fable`) or **Large** (`Opus`, `Neon`/`Carbon`, `Astra`) | XL: `high`; Large: `xhigh` (or model max) |
| Implementation & refactoring | Primary **Large** (`Opus`, `Astra`, `Neon`/`Carbon`) | `high` or `medium` (`xhigh` for tricky concurrency/state machines) |
| Spec design review & post-implementation Expert review | **Cross-family Large/XL** (never the author/implementer's own family) | XL: `high`; Large: `xhigh` (or model max) |
| Hard debugging & second opinions | Primary **Large/XL**, cross-checked by a second family when stuck | `xhigh` / `high` |
| Read-only lookups, log triage, reference summaries | **Medium** or **Small** (leads with file/line citations; main agent verifies before acting) | `medium` / `high` |

- **Eligibility:** only primary-family **Large** and **XL** tiers implement, merge
  `implement-spec` work, or run design, regular, or expert reviews.
- **Task routing:** the owner picks the main session's primary agent at start (never
  hardcode one in project docs). Use native **subagents** for same-family subtasks; use
  target-family native agents (or owner-selected Cursor CLI / `pi`) for cross-family
  reviews, `/bstack-imp-crew` external waves, `/bstack-drive` sessions, and `/bstack-pair`
  read-only side-by-side companions.
- **`/poteto-mode` delegation:** map subagent roles via `/setup-pstack`
  (`~/.claude/rules/pstack-models.md` or `~/.cursor/rules/pstack-models.mdc`) or the
  Large/Medium tiers above.
- **Review selection (always owner-confirmed):** never auto-start a review stage or pick a
  reviewer silently. Before each review stage
  ([review-and-landing.md](../guide/workflow/review-and-landing.md#code-review)), present
  eligible Large/XL candidates respecting disabled-family policy, recommend a cross-family
  reviewer (for `/bstack-imp-crew`, avoid the family that actually wrote the majority of
  code), and note practical tradeoffs. Confirmed models carry into a targeted Round 2 up
  to the 2-round hard cap.
- **`pi` permission:** selecting a `pi` model during review confirmation authorizes it;
  for ad-hoc lookups or unexpected fallbacks from another harness, ask before the first
  `pi` run. When `pi` stands in for an unavailable native harness, record the reason and
  actual model/effort in `review.md` or `task.md`.

## Unavailable models and Codex content-filter fallback

- **Unavailable models:** verify the runner accepts the confirmed model/effort and check
  what it actually ran. Never substitute silently or count a missing run as passed.
- **Codex content-filter refusal:** do not retry the exact same payload in a loop.
  1. Split large diffs/prompts into focused per-module or per-file chunks and strip noisy
     logs, fixtures, or hex/binary dumps.
  2. If a clean technical chunk still trips the filter, report the refusal and scope to
     the owner and recommend switching that task/round to another eligible primary family.

## Dispatching cross-family tasks and reviews

All host and runner launch mechanics (Herdr `HERDR_ENV=1` and Rex `REX_BLOCK`,
`DISABLE_AUTO_UPDATE=true`, background tabs, and per-runner flags) live in `bstack-review`
and `bstack-host`:

- **Cross-family reviews (inside Herdr or Rex):** launch with a single command:
  ```sh
  bstack-review \
    --runner <claude|codex|agy|cursor|pi> \
    --model <model-id> \
    [--effort <level>] \
    --range <base>..<candidate> \
    --prompt-file <instructions.md>
  ```
  `bstack-review` validates the pinned two-dot range, exports `commits.txt`,
  `diff-stat.txt`, and `diff.patch` outside the repo, launches the reviewer in a new
  background tab, and verifies `git status --porcelain`, `HEAD`, and `<out-dir>/report.md`.
- **Interactive external sessions (`/bstack-imp-crew`, `/bstack-drive`, `/bstack-pair`, coordinators):**
  use `bstack-host spawn`, `bstack-host pair`, `bstack-host send`, `bstack-host wait`,
  `bstack-host read`, and `bstack-host close` (`bstack-host --help`). For Codex in a linked
  worktree, also pass `--add-dir "$(git rev-parse --git-common-dir)"` so `git commit` works
  under `workspace-write`.
- **Outside Herdr and Rex:** invoke the external CLI non-interactively for reviews/lookups
  using the same file-based handoff (`<dir>/<report>.md` outside the repo) and manual
  `git status --porcelain` + `HEAD` verification. Live collaborative skills
  (`/bstack-imp-crew`, `/bstack-drive`, `/bstack-pair`) require Herdr or Rex rather than
  degrading to headless mode.
- **Boundaries (always enforced):**
  1. **File-based review handoff:** always write complete review reports to
     `<dir>/<report>.md` outside the repo (never rely on screen-scraping). Reviewers may
     read files and run targeted read-only verification commands, but must never modify
     tracked files, leave non-ignored untracked files, or move `HEAD`.
  2. **Human confirmation boundary:** never send keys to bypass a directory trust dialog
     or approval prompt; notify the owner to approve it directly in that tab.
  3. **Post-run checks:** missing, truncated, or errored runs never count as passing.
