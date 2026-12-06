#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS_SRC_DIR="${SCRIPT_DIR}/skills"
SCRIPTS_SRC_DIR="${SCRIPT_DIR}/scripts"

MODE="install"
DRY_RUN=0
BIN_DIR="${BSTACK_BIN_DIR:-${HOME}/.local/bin}"

usage() {
  cat <<'EOF'
Usage: ./install.sh [--install | --check | --uninstall] [--dry-run] [--bin-dir <dir>]

Symlink bstack skills into user-level agent skill directories:
  - ~/.claude/skills/<skill>          (Claude Code, when ~/.claude exists)
  - ~/.tclaude/skills/<skill>         (tclaude, when ~/.tclaude exists)
  - ~/.agents/skills/<skill>          (Codex and pi; always linked as cross-agent default)
  - ~/.gemini/config/skills/<skill>   (Antigravity / agy, when ~/.gemini exists)

Symlink bstack CLI scripts (scripts/*) into:
  - ~/.local/bin/<script>             (override with --bin-dir <dir> or BSTACK_BIN_DIR)

Note: pi scans ~/.agents/skills/ automatically, so ~/.pi/agent/skills/ is intentionally
not linked in parallel to prevent duplicate skill entries in pi.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install)
      MODE="install"
      shift
      ;;
    --check)
      MODE="check"
      shift
      ;;
    --uninstall)
      MODE="uninstall"
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --bin-dir)
      if [[ $# -lt 2 ]]; then
        echo "Error: --bin-dir requires a directory path" >&2
        exit 1
      fi
      BIN_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ ! -d "${SKILLS_SRC_DIR}" ]]; then
  echo "Error: skills directory not found at ${SKILLS_SRC_DIR}" >&2
  exit 1
fi

TARGET_ROOTS=()
if [[ -d "${HOME}/.claude" ]]; then
  TARGET_ROOTS+=("${HOME}/.claude/skills")
fi
if [[ -d "${HOME}/.tclaude" ]]; then
  TARGET_ROOTS+=("${HOME}/.tclaude/skills")
fi
TARGET_ROOTS+=("${HOME}/.agents/skills")
if [[ -d "${HOME}/.gemini" ]]; then
  TARGET_ROOTS+=("${HOME}/.gemini/config/skills")
fi

run_cmd() {
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

STATUS_ERRORS=0

sync_link() {
  local src="$1"
  local dest="$2"
  local parent_dir
  parent_dir="$(dirname "${dest}")"

  case "${MODE}" in
    install)
      if [[ -L "${dest}" ]]; then
        local current_target
        current_target="$(readlink "${dest}")"
        if [[ "${current_target}" == "${src}" ]]; then
          echo "[ok] ${dest} -> ${src}"
        else
          echo "[error] ${dest} points to ${current_target} (expected ${src}); refusing to overwrite." >&2
          STATUS_ERRORS=$((STATUS_ERRORS + 1))
        fi
      elif [[ -e "${dest}" ]]; then
        echo "[error] ${dest} exists and is not a symlink; refusing to overwrite." >&2
        STATUS_ERRORS=$((STATUS_ERRORS + 1))
      else
        run_cmd mkdir -p "${parent_dir}"
        run_cmd ln -s "${src}" "${dest}"
        echo "[linked] ${dest} -> ${src}"
      fi
      ;;
    check)
      if [[ -L "${dest}" ]]; then
        local current_target
        current_target="$(readlink "${dest}")"
        if [[ "${current_target}" == "${src}" ]]; then
          echo "[ok] ${dest} -> ${src}"
        else
          echo "[mismatch] ${dest} -> ${current_target} (expected ${src})" >&2
          STATUS_ERRORS=$((STATUS_ERRORS + 1))
        fi
      elif [[ -e "${dest}" ]]; then
        echo "[conflict] ${dest} exists and is not a symlink" >&2
        STATUS_ERRORS=$((STATUS_ERRORS + 1))
      else
        echo "[missing] ${dest}" >&2
        STATUS_ERRORS=$((STATUS_ERRORS + 1))
      fi
      ;;
    uninstall)
      if [[ -L "${dest}" ]]; then
        local current_target
        current_target="$(readlink "${dest}")"
        if [[ "${current_target}" == "${src}" ]]; then
          run_cmd rm "${dest}"
          echo "[removed] ${dest}"
        else
          echo "[skip] ${dest} points to ${current_target}, not managed by ${SCRIPT_DIR}"
        fi
      elif [[ -e "${dest}" ]]; then
        echo "[skip] ${dest} is not a symlink; leaving untouched"
      else
        echo "[ok] ${dest} already absent"
      fi
      ;;
  esac
}

for skill_path in "${SKILLS_SRC_DIR}"/*; do
  [[ -d "${skill_path}" ]] || continue
  skill_name="$(basename "${skill_path}")"

  if [[ "${MODE}" == "install" || "${MODE}" == "check" ]]; then
    if [[ -e "${HOME}/.pi/agent/skills/${skill_name}" || -L "${HOME}/.pi/agent/skills/${skill_name}" ]]; then
      echo "[warn] ${HOME}/.pi/agent/skills/${skill_name} also exists; pi scans ~/.agents/skills/ too, which may list ${skill_name} twice."
    fi
  fi

  for target_root in "${TARGET_ROOTS[@]}"; do
    sync_link "${skill_path}" "${target_root}/${skill_name}"
  done
done

# Warn on (or uninstall) renamed legacy skill symlinks pointing to this repo.
for legacy_skill in implement-crew talk-to; do
  for target_root in "${TARGET_ROOTS[@]}"; do
    legacy_dest="${target_root}/${legacy_skill}"
    if [[ -L "${legacy_dest}" ]]; then
      legacy_target="$(readlink "${legacy_dest}")"
      if [[ "${legacy_target}" == "${SKILLS_SRC_DIR}/${legacy_skill}" ]]; then
        if [[ "${MODE}" == "uninstall" ]]; then
          run_cmd rm "${legacy_dest}"
          echo "[removed] ${legacy_dest}"
        else
          echo "[warn] stale legacy symlink ${legacy_dest} -> ${legacy_target}; remove it with: rm \"${legacy_dest}\""
        fi
      fi
    fi
  done
done

if [[ -d "${SCRIPTS_SRC_DIR}" ]]; then
  HAS_SCRIPTS=0
  for script_path in "${SCRIPTS_SRC_DIR}"/*; do
    [[ -f "${script_path}" && -x "${script_path}" ]] || continue
    HAS_SCRIPTS=1
    script_name="$(basename "${script_path}")"
    sync_link "${script_path}" "${BIN_DIR}/${script_name}"
  done

  if [[ "${HAS_SCRIPTS}" -eq 1 && ( "${MODE}" == "install" || "${MODE}" == "check" ) ]]; then
    case ":${PATH}:" in
      *":${BIN_DIR}:"*) ;;
      *)
        echo "[warn] ${BIN_DIR} is not in PATH; add it to your shell profile to invoke bstack scripts directly."
        ;;
    esac
  fi
fi

if [[ "${STATUS_ERRORS}" -gt 0 ]]; then
  exit 1
fi
