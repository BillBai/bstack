#!/bin/bash
# Shared helpers so one set of hook scripts works across agent tools.
#
# Three input-schema families exist among supported tools:
#   * Claude Code / Codex / pi — snake_case JSON (`tool_input.command`,
#     `hook_event_name`); guards deny with stderr + `exit 2`.
#   * Cursor                   — snake_case JSON with top-level `.command`
#     (event schema v1); guards deny with stderr + `exit 2`.
#   * agy (Antigravity)        — camelCase JSON (`hookEventName`,
#     `toolCall.args.CommandLine`); guards deny with JSON `{"decision":"deny",...}` on
#     stdout (exit 0) and allow with empty stdout (exit 0).
#
# Not executable on its own; sourced by sibling hook scripts.

HOOK_STDIN=""
_HOOK_IS_AGY_SET=""
_HOOK_IS_AGY=0

hook_read_input() {
  HOOK_STDIN="$(cat)"
  _HOOK_IS_AGY_SET=""
  _HOOK_IS_AGY=0
}

# Succeeds when the hook payload uses agy's camelCase JSON schema.
hook_is_agy() {
  if [ -z "$_HOOK_IS_AGY_SET" ]; then
    if printf '%s' "$HOOK_STDIN" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(1)
agy_keys = ("hookEventName", "toolCall", "conversationId", "continuationActive", "transcriptPath")
sys.exit(0 if isinstance(data, dict) and any(k in data for k in agy_keys) else 1)
' 2>/dev/null; then
      _HOOK_IS_AGY=1
    else
      _HOOK_IS_AGY=0
    fi
    _HOOK_IS_AGY_SET=1
  fi
  [ "$_HOOK_IS_AGY" -eq 1 ]
}

# Print the first non-empty value found among the given dot-paths, trying each in order.
hook_field() {
  printf '%s' "$HOOK_STDIN" | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
def dig(obj, path):
    cur = obj
    for key in path.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            return None
    return cur
for path in sys.argv[1:]:
    val = dig(data, path)
    if isinstance(val, bool):
        print("true" if val else "false")
        break
    if isinstance(val, (int, float)) or (isinstance(val, str) and val):
        print(val)
        break
' "$@" 2>/dev/null || true
}

# The shell command about to run (PreToolUse Bash / run_command / beforeShellExecution).
hook_command() { hook_field "tool_input.command" "command" "toolCall.args.CommandLine"; }

# The git invocations in the shell command, one per line: "<dir>\t<subcommand args...>".
hook_git_invocations() {
  hook_command | python3 "$(dirname "${BASH_SOURCE[0]}")/git_invocations.py" 2>/dev/null || true
}

# The directory the tool runs the command in, when present in the payload.
hook_cwd() { hook_field "cwd"; }

# Deny a PreToolUse command using the calling tool's contract.
hook_deny() {
  local reason="$1"
  if hook_is_agy; then
    python3 -c 'import json, sys; print(json.dumps({"decision": "deny", "reason": sys.argv[1]}))' "$reason"
    exit 0
  fi
  printf '%s\n' "$reason" >&2
  exit 2
}

# Allow a PreToolUse command to proceed without overriding tool policy.
hook_allow() {
  exit 0
}

# Resolve the repository checkout the agent is working in (handles linked worktrees
# and submodules when input includes cwd).
hook_project_dir() {
  local project cwd top common
  if [ -n "${CLAUDE_PROJECT_DIR:-}" ]; then
    project="$CLAUDE_PROJECT_DIR"
  elif ! project="$(git rev-parse --show-toplevel 2>/dev/null)"; then
    project="."
  fi
  cwd="$(hook_cwd)"
  if [ -n "$cwd" ] && top="$(git -C "$cwd" rev-parse --show-superproject-working-tree --show-toplevel 2>/dev/null)"; then
    top="$(head -n 1 <<<"$top")"
    common="$(git -C "$project" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
    if [ -n "$common" ] && [ "$common" = "$(git -C "$top" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" ]; then
      project="$top"
    fi
  fi
  printf '%s' "$project"
}
