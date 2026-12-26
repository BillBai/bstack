# bstack

Personal user-invoked agent skills for bootstrapping, migrating, and maintaining multi-agent engineering repositories across **Herdr** and **Rex**.

Every skill in `bstack` sets `disable-model-invocation: true` (and `allow_implicit_invocation: false` for Codex) so it consumes **zero context tokens** during normal sessions and loads only when explicitly invoked by the user.

## Installation

### Recommended: Local checkout + symlinks (instant updates across all agents)

Clone the repository and run `install.sh` to symlink `skills/*` into your local user skill directories (`~/.claude/skills/` for Claude Code, `~/.tclaude/skills/` for `tclaude`, `~/.agents/skills/` for Codex and `pi`, and `~/.gemini/config/skills/` for Antigravity) and symlink executable `scripts/*` into `~/.local/bin/` (override with `--bin-dir`):

```bash
git clone https://github.com/BillBai/bstack.git ~/Workspace/bstack
~/Workspace/bstack/install.sh
```

Check or remove symlinks at any time:

```bash
~/Workspace/bstack/install.sh --check
~/Workspace/bstack/install.sh --uninstall
```

Because the skill directories are symlinked directly to `~/Workspace/bstack/skills/*`, editing reference files locally or running `git -C ~/Workspace/bstack pull` takes effect immediately across all installed harnesses without refreshing plugin caches.

### Alternative: Plugin managers

- **Claude Code:**
  ```bash
  claude plugin marketplace add BillBai/bstack
  claude plugin install bstack@bstack
  ```
- **Codex:**
  ```bash
  codex plugin marketplace add BillBai/bstack
  codex plugin add bstack@bstack
  ```

Pick either `install.sh` symlinks or plugin installation per agent, not both, to avoid duplicate skill entries. Note: `/bstack-control`, `/bstack-imp-crew`, `/bstack-drive`, and `/bstack-pair` invoke `bstack-host` on `PATH`; if you install via a plugin manager, add this repository's `scripts/` directory to your `PATH` (or symlink `scripts/*` into `~/.local/bin/`).

## Skills

| Command | Mode | Description |
| --- | --- | --- |
| [`/bstack-setup`](./skills/bstack-setup/SKILL.md) | User-invoked only | Bootstrap a new repository, migrate an existing repository, or incrementally update an already-adopted repository to the `bstack` engineering workflow and multi-agent configuration. |
| [`/bstack-control`](./skills/bstack-control/SKILL.md) | User-invoked only | Run a project's control session or the cross-project chief-of-staff in Herdr or Rex: recap the state, dispatch work sessions into their own worktrees and tabs, track them, hand off cleanly, and keep a status file. |
| [`/bstack-imp-crew`](./skills/bstack-imp-crew/SKILL.md) | User-invoked only | Implement a spec and its tickets wave-by-wave along the task-graph frontier across local work and external agents (`codex`, `agy`, `claude`) in isolated worktrees and live Herdr/Rex tabs. |
| [`/bstack-drive`](./skills/bstack-drive/SKILL.md) | User-invoked only | Bridge the communication gap with a capable but hard-to-read live coding agent (such as Codex Astra) in a Herdr or Rex tab: unpack dense output into plain language while letting the worker do the heavy thinking and coding. |
| [`/bstack-pair`](./skills/bstack-pair/SKILL.md) | User-invoked only | Open or join a read-only 50% side-by-side pair-programming companion pane (`pair-<topic>`) beside a live work pane in Herdr or Rex to translate dense output, cross-check plans/code, and draft replies without editing files or messaging the worker unasked. |

### Companion skills

`bstack-setup` configures repositories to work directly with [Matt Pocock's engineering skills](https://github.com/mattpocock/skills) (`grill-with-docs`, `grilling`, `domain-modeling`, `to-spec`, `to-tickets`, `implement`, `implement-spec`, `code-review`, and `tdd`), wiring their local issue-tracker, triage-label, and glossary conventions to `work-docs/<change>/` and `GLOSSARY.md`. Repositories set up with `/bstack-setup` do not need to run `/setup-matt-pocock-skills`.

## Helper scripts

Installed into `~/.local/bin/` by `install.sh` (backed by the shared [`scripts/_bstack_lib.py`](./scripts/_bstack_lib.py) module, which is kept non-executable so `install.sh` leaves it in place):

| Script | Description |
| --- | --- |
| [`bstack-host`](./scripts/bstack-host) | Unified Herdr / Rex host and runner CLI (`detect`, `spawn`, `open-coordinator`, `handoff`, `rename`, `pair`, `list`, `send`, `wait`, `read`, `focus`, `close`, `board`, `models`) used by all `bstack` skills and `bstack-review`. |
| [`bstack-board`](./scripts/bstack-board) | Zero-dependency Python `curses` + `kqueue`/`inotify` companion Kanban/Dashboard pane for `control` and `chief` tabs (reads `status.md`, worktree tickets, git commits, optional repo `progress.md`, and `bstack-host list --all-hosts`). |
| [`bstack-review`](./scripts/bstack-review) | Validate a pinned `base..candidate` range, export diff and commit list to `~/.cache/bstack/reviews/` (override with `BSTACK_REVIEW_ROOT` or `--out-dir`), launch a read-only cross-family review in a new Herdr or Rex tab, and verify `git status --porcelain`, `HEAD`, and the output report. |
| [`bstack-check-acceptance`](./scripts/bstack-check-acceptance) | Check `work-docs/<change>/` for cross-line `pending owner confirmation` markers, residual `grill.md`, and unchecked checkboxes in completed tickets. |

An optional cross-tool pre-shell destructive-git guard template lives under [`skills/bstack-setup/references/hooks/`](./skills/bstack-setup/references/hooks/).

## Updating the workflow or agent configuration

All canonical documents live as plain Markdown files under [`skills/bstack-setup/references/`](./skills/bstack-setup/references/), mirroring the target repository layout 1-to-1:

1. Edit the relevant Markdown files in `skills/bstack-setup/references/` (for example, updating model versions in `docs/agents/agent-environment.md` or refining rules in `docs/guide/workflow.md` and `root-AGENTS.md`), commit, and push.
2. Pull `~/Workspace/bstack` on any machine.
3. Run `/bstack-setup` inside any existing project to compare its workflow and agent files against the latest references and selectively apply updates without touching project-owned plans, glossaries, or `Current Focus`.
