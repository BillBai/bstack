# Pre-shell destructive-git guard (optional template)

Optional cross-tool hook template for repositories whose agents run with broad shell
permissions. Copy these files into `<repo>/.agents/hooks/` and wire thin per-tool adapters
to `.agents/hooks/guard-destructive-git.sh`.

## Files

- [`_lib.sh`](_lib.sh) — shared input/output helpers across Claude Code, Codex, `pi`,
  Cursor, and `agy` (Antigravity).
- [`git_invocations.py`](git_invocations.py) — extracts real `git` invocations from a shell
  command (ignores `git` text inside `echo`, quoted commit messages, and heredoc bodies;
  tracks `cd <dir>` and `git -C <dir>`).
- [`guard-destructive-git.sh`](guard-destructive-git.sh) — blocks `reset --hard`, `clean`
  with `-f`/`--force`, `checkout .` / `restore .`, `stash drop` / `stash clear`,
  `branch -D`, and force pushes (`--force`, `-f`, `--force-with-lease`,
  `--force-if-includes`, `+refspec`). Non-`git` commands short-circuit in pure Bash before
  spawning Python.

## Thin per-tool adapters

Keep `.agents/hooks/` as the canonical source and point each tool's configuration at
`.agents/hooks/guard-destructive-git.sh`:

### Claude Code (`.claude/settings.json`)

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR/.agents/hooks/guard-destructive-git.sh\""
          }
        ]
      }
    ]
  }
}
```

### Codex (`.codex/hooks.json`)

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": ".agents/hooks/guard-destructive-git.sh"
          }
        ]
      }
    ]
  }
}
```

### `agy` / Antigravity (`.agents/hooks.json`)

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "type": "command",
            "command": ".agents/hooks/guard-destructive-git.sh"
          }
        ]
      }
    ]
  }
}
```

### Cursor (`.cursor/hooks.json`)

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      {
        "command": ".agents/hooks/guard-destructive-git.sh"
      }
    ]
  }
}
```

### `pi`

Add a small extension under `.pi/extensions/` that pipes `{"tool_input":{"command": ...}}`
to `.agents/hooks/guard-destructive-git.sh` before shell execution and blocks when exit
code `2` is returned.
