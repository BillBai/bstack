#!/bin/bash
# Pre-shell hook: block destructive git commands across agent tools.
#
# Denies via hook_deny (stderr + exit 2 on Claude Code / Codex / Cursor / pi;
# JSON {"decision":"deny",...} on agy) when a git invocation discards work or rewrites a
# remote branch:
#   reset --hard; clean with -f/--force; checkout or restore of the whole tree (`.`);
#   stash drop or clear; branch -D; push with --force, -f, --force-with-lease,
#   --force-if-includes, or a +refspec.
#
# Non-git commands short-circuit in pure Bash before spawning Python.

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$DIR/_lib.sh"
hook_read_input

# Pure Bash fast-path short-circuit: skip Python parsing when stdin contains no `git`.
case "$HOOK_STDIN" in
  *git*) ;;
  *) hook_allow ;;
esac

# Succeeds when the git subcommand and arguments discard work or rewrite a branch.
destructive() {
  local sub="$1" a
  shift
  case "$sub" in
    reset)
      for a in "$@"; do [ "$a" = --hard ] && return 0; done ;;
    clean)
      for a in "$@"; do
        case "$a" in --force) return 0 ;; --*) ;; -*f*) return 0 ;; esac
      done ;;
    checkout | restore)
      for a in "$@"; do [ "$a" = . ] && return 0; done ;;
    stash)
      case "${1:-}" in drop | clear) return 0 ;; esac ;;
    branch)
      for a in "$@"; do
        case "$a" in --*) ;; -*D*) return 0 ;; esac
      done ;;
    push)
      for a in "$@"; do
        case "$a" in
          --force | --force-with-lease | --force-with-lease=* | --force-if-includes) return 0 ;;
          --*) ;;
          -*f*) return 0 ;;
          +*) return 0 ;;
        esac
      done ;;
  esac
  return 1
}

while IFS=$'\t' read -r run_dir rest; do
  [ -n "$rest" ] || continue
  read -r -a args <<<"$rest"
  if destructive "${args[@]}"; then
    hook_deny "BLOCKED: Destructive git command detected.
  Command: git $rest (in $run_dir)
  Ask the user for explicit confirmation before running destructive git operations."
  fi
done < <(hook_git_invocations)

hook_allow
