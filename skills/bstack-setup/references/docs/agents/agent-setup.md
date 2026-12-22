# Agent setup

This guide covers setting up a new machine or environment to work on `<project-name>`.
Daily model tiers, provider IDs, and task-routing rules are maintained in
[agent-environment.md](agent-environment.md).

## 1. Agent CLIs and local preferences

Set up the primary interactive agents you use — **Claude Code**, **Codex**, and **`agy`
(Antigravity)** — along with **Cursor CLI (`agent` / `cursor-agent`)** and **`pi`** for
supplementary and backup model providers, and **`herdr`** or **`rex`** (recommended) for
launching and observing delegated cross-family sessions in separate tabs.

Keep API credentials and authentication tokens in user-global configuration rather than
committing them to this repository.

Put personal agent preferences for this repository (conversation language, explanation
style, reporting habits) in a root `AGENTS.local.md`. To have **Claude Code** load those
personal preferences automatically on every session without tracking them in Git:

1. Create a root `CLAUDE.local.md` containing a single line:
   ```text
   @AGENTS.local.md
   ```
2. Keep both `/AGENTS.local.md` and `/CLAUDE.local.md` in `.gitignore` so neither file is
   ever committed.
3. When creating a Git worktree for a work session, symlink `AGENTS.local.md` and (when
   present) `CLAUDE.local.md` into the worktree root.
4. *(Optional, reduces Claude Code `--add-dir` prompts)* Add `~/.cache/bstack/reviews` and
   your `<project>_workspace` roots to `permissions.additionalDirectories` in
   `~/.claude/settings.json`; `bstack-host` and `bstack-review` automatically skip passing
   redundant `--add-dir` CLI flags to Claude Code for directories already listed there.

## 2. Skills and helper tools

- **Required skills:** Matt Pocock's engineering skills (`grill-with-docs`, `grilling`,
  `domain-modeling`, `to-spec`, `to-tickets`, `implement`, `implement-spec`,
  `code-review`, `prototype`, `research`, `retro`, and `tdd`) and **`pstack`**
  (`poteto-mode`, `architect`, `arena`, `interrogate`, `show-me-your-work`, `setup-pstack`)
  for prototypes, the `pstack` formal route, and contested-claim repros, installed and
  invocable via each harness's native trigger across active harnesses (`claude`, `codex`,
  `agy`, `cursor`, and `pi`).
- **Recommended helper tools:** **`herdr`** or **`rex`** (terminal multiplexer for
  watching delegated agent sessions in separate tabs) and **`bstack`** (running
  `bstack/install.sh` symlinks `bstack` skills and installs `bstack-host`, `bstack-review`,
  and `bstack-check-acceptance` into `~/.local/bin/`). Keep shared user-level skills
  aligned across harnesses (for example, run `rex skill setup` for Rex, and symlink shared
  skills into `~/.gemini/config/skills/` or register `~/.agents/skills` in
  `~/.gemini/config/skills.json` for `agy`).

Project-specific skill settings live in [domain.md](domain.md),
[issue-tracker.md](issue-tracker.md), and [triage-labels.md](triage-labels.md).

## 3. Agent hooks

Hook scripts live in `.agents/hooks/` as the canonical implementations. Each agent tool
keeps only a thin adapter or configuration pointing at them (for example
`.claude/settings.json`, `.codex/hooks.json`, `.agents/hooks.json` for `agy`,
`.cursor/hooks.json` for Cursor CLI, and `.pi/extensions/` for `pi`), and
`.agents/hooks/README.md` lists the scripts and adapters. A git hook in the same
directory is enabled once per clone with
`git config core.hooksPath "$(git rev-parse --show-toplevel)/.agents/hooks"`.

An optional cross-tool destructive-git guard template is provided by `bstack`
(`skills/bstack-setup/references/hooks/`). It runs before each shell command, short-circuits
non-`git` commands in pure Bash (without spawning Python), parses only real `git`
invocations (ignoring `echo`, quoted messages, and heredocs), and blocks `reset --hard`,
`clean` with `-f`/`--force`, `checkout .` / `restore .`, `stash drop` / `stash clear`,
`branch -D`, and force pushes (`--force`, `-f`, `--force-with-lease`,
`--force-if-includes`, `+refspec`). Claude Code, Codex, Cursor, and `pi` treat exit code
2 as a denial; `agy` reads `toolCall.args.CommandLine` from camelCase JSON and denies with
`{"decision":"deny","reason":"..."}` on stdout, handled transparently by `_lib.sh`.

## 4. Reference checkouts

Clone read-only prior-art and upstream reference repositories into `../ref/` in the parent
workspace as needed; see [prior-art-and-refs.md](../guide/prior-art-and-refs.md).

## 5. Environment check

Before starting a change on a new setup, verify that:

1. Your primary agent CLIs run cleanly and can access the models listed in
   [agent-environment.md](agent-environment.md).
2. The required Matt Pocock and `pstack` skills are installed and invocable via your
   active harness's native trigger (for example `/pstack:poteto-mode` and
   `/grill-with-docs` on Claude Code, `$pstack:poteto-mode` and `$grill-with-docs` on
   Codex, `/poteto-mode` on `agy` and Cursor, `/skill:poteto-mode` on `pi`), and
   `bstack-host` / `bstack-review` / `bstack-check-acceptance` are on your `PATH`.
3. `AGENTS.local.md` and (for Claude Code) `CLAUDE.local.md` are ignored by Git.
4. Git author identity is configured for this repository.
