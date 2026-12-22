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
  reviews, `pstack` cross-vendor seats, `/bstack-imp-crew` external waves, `/bstack-drive`
  sessions, and `/bstack-pair` read-only side-by-side companions.
- **External cross-family review selection (always owner-confirmed):** Matt's built-in
  same-family `code-review` runs automatically inside `/implement` and `/implement-spec`.
  For optional **Spec Design Review** and **post-implementation cross-family Expert
  review**, never auto-start the stage or pick a reviewer silently. Ask the owner whether
  to run it and which eligible runner(s), model(s), and effort(s) to use
  ([review-and-landing.md](../guide/workflow/review-and-landing.md#code-review)),
  respecting disabled-family policy, preferring a family other than the
  author/implementer's (for `/bstack-imp-crew`, avoid the family that actually wrote the
  majority of code), and noting practical tradeoffs. Confirmed models carry into a
  targeted Round 2 up to the 2-round hard cap. If the owner explicitly declines a proposed
  review, record `Skipped by owner` in `review.md` or `change.md` (when an on-demand Spec
  Design Review was never proposed, no `review.md` entry is needed).
- **`pi` permission:** selecting a `pi` model during review confirmation authorizes it;
  for ad-hoc lookups or unexpected fallbacks from another harness, ask before the first
  `pi` run. When `pi` stands in for an unavailable native harness, record the reason and
  actual model/effort in `review.md` or `change.md`.

## pstack harness mapping

`pstack` skills use Cursor tool and slug names natively. Across active primary harnesses,
map `pstack` roles and cross-vendor seats as follows (respecting any disabled-family
project policy in [Runner availability and project policy](#runner-availability-and-project-policy)):

| Harness | Same-family subagents (`poteto-agent`, `swarm`, `how`, `why`) | Model & effort configuration | Cross-vendor seats (`arena` cross-judge, cross-family `interrogate`, `show-me-your-work` trail audit) |
| --- | --- | --- | --- |
| **Claude Code** | Follow `pstack`'s bundled `docs/harness/claude-code.md` (`Agent` tool, `isolation: "worktree"`). | `~/.claude/rules/pstack-models.md` (via `/pstack:setup-pstack`): routine `feature`, `refactoring`, `judgment and prose`, and `swarm workers` default to `opus high`; escalate to `opus xhigh` for high-risk logic, concurrency/ABI boundaries, library swaps, or hard bugs; `bug-fix`/`perf-issue`/`hillclimb`/`interrogate` keep `opus xhigh`; `fable high` in panels. | Dispatch non-Claude seats via `bstack-host` / `bstack-review` to Codex or `agy`. |
| **Codex** | Native Codex subagents in isolated worktrees. | OpenAI Large/Medium tiers above (`gpt-6.3-astra` at `high` for routine slices, `xhigh` for high-risk slices and adversarial reviews; `gpt-6.2-sol` for light work); ignore Cursor `.mdc` slugs. | Dispatch non-OpenAI seats via `bstack-host` / `bstack-review` to eligible primary harnesses. |
| **`agy`** | Native `invoke_subagent` (isolated `branch` / `share` workspace where needed). | Gemini Large/Medium tiers (`Gemini Neon (High)` / `Gemini Carbon (High)` for routine slices, `Gemini Neon (XHigh)` for high-risk slices and adversarial reviews); ignore Cursor `.mdc` slugs. | Dispatch non-Gemini seats via `bstack-host` / `bstack-review` to eligible primary harnesses. |

**Default effort rule across every harness:** routine implementation, mechanical
refactoring, and prose/documentation default to **`high`**; high-risk tasks and
adversarial reviews (`interrogate`, `bug-fix`, `perf-issue`, `hillclimb`) keep
**`xhigh`** (or the model/runner's highest supported effort when `xhigh` is unavailable —
for example `high` for `gemini-4-carbon` on `agy`, or `max` on `pi`). Projects that forbid
a family (for example a no-Claude project) drop that family's row and override `pstack`'s
built-in defaults exclusively with eligible families. Note that the no-manual-disk-read
rule applies to invoking top-level `disable-model-invocation` entry skills; once
`poteto-mode` is natively active, follow its bundled harness adapter and child-agent
instructions normally.

**Cross-vendor approval & transcript boundary:** never auto-launch any cross-vendor
`pstack` seat (`arena` cross-judge, cross-family `interrogate`, or `show-me-your-work`
trail audit) without explicit owner authorization of the runner, model, effort, and data
scope (at Gate 1 or a human gate), obeying disabled-family policy on every seat. Without
upfront authorization, keep `decisions.tsv` local and defer any cross-vendor audit to the
owner at Gate 2. Only when the owner explicitly authorizes a cross-model
`show-me-your-work` trail audit and parent-transcript sharing, pass both the
`decisions.tsv` path and the parent session's read-only transcript path via `bstack-host`
or `bstack-review`.

## Unavailable models and Codex content-filter fallback

- **Unavailable models:** verify the runner accepts the confirmed model/effort and check
  what it actually ran. Never substitute silently or count a missing run as passed.
- **Codex content-filter refusal:** do not retry the exact same payload in a loop.
  1. **For an interrupted formal review (Spec Design Review or Expert Code Review):** stop
     and follow
     [review-and-landing.md](../guide/workflow/review-and-landing.md#convergence-and-review-records)
     immediately — preserve partial findings, record required vs optional uncovered scope
     in `review.md` (or `change.md` `## Verification`), and let the owner decide before
     dispatching anything else.
  2. **For upfront input preparation or non-review tasks (or after owner re-scope
     approval):** split large diffs/prompts into focused per-module or per-file chunks and
     strip noisy logs, fixtures, or hex/binary dumps; if a clean technical chunk still
     trips the filter, report the refusal and scope to the owner and recommend switching
     to another eligible primary family.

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
- **Interactive external sessions (`/bstack-imp-crew`, `/bstack-drive`, `/bstack-pair`,
  coordinators, and cross-vendor `pstack` seats):**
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
