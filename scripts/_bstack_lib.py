"""Shared host (Herdr / Rex) and runner helpers for bstack scripts.

Single source of truth for:
- Runner CLI invocation flags across claude, codex, agy, cursor, and pi
- Host detection (Herdr via HERDR_ENV=1, Rex via REX_BLOCK)
- Unified tab/window, coordinator workspace/session, prompt, wait, read, and close actions
"""

from __future__ import annotations

import json
import math
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

SUPPORTED_RUNNERS = ("claude", "codex", "agy", "cursor", "pi")
TAB_TYPES = ("ctrl", "work", "rev", "crew", "drive", "pair")
SETTLED_STATES = frozenset({"idle", "done", "blocked", "error"})
IMMEDIATE_SETTLED_STATES = frozenset({"blocked", "error", "exited"})
BOARD_PANE_LABEL = "bstack-board"
PAIR_NAME_PREFIX = "pair-"
PAIR_TAB_PREFIX = "pair:"
KNOWN_MODEL_TOKENS = (
    "fable", "opus", "sonnet", "haiku",
    "astra", "sol", "terra",
    "neon", "carbon", "hydrogen",
    "grok", "kimi", "minimax", "deepseek", "glm",
)

AGENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
HERDR_TAB_ID_RE = re.compile(r"^w\d+:t\d+$")
HERDR_PANE_ID_RE = re.compile(r"^w\d+:p\d+$")
RETIRED_CTRL_SUFFIX_RE = re.compile(r"-old(?:-[1-9]\d*)?$", re.IGNORECASE)
LEGACY_CTRL_SUFFIX_RE = re.compile(r"(?:-old(?:-[1-9]\d*)?|-[1-9]\d*)+$", re.IGNORECASE)
TRUST_DIALOG_RE = re.compile(
    r"(trust this (workspace|directory|folder)"
    r"|do you trust the files"
    r"|adding a new directory"
    r"|one you trust\?"
    r"|hooks need review"
    r"|trust all and continue"
    r"|yes,\s*add it"
    r"|yes,\s*proceed"
    r"|yes,\s*just this once"
    r"|don't ask again for this command"
    r"|new mcp server found"
    r"|use this and all future mcp servers)",
    re.IGNORECASE,
)
OSC_READY_RUNNERS = frozenset({"claude", "agy"})
OSC_FG_NAMES = frozenset({"claude", "claude-code", "agy", "antigravity"})
NON_OSC_READY_RUNNERS = frozenset({"codex", "cursor", "pi"})
NON_OSC_FG_NAMES = frozenset({"codex", "cursor", "cursor-agent", "agent", "pi"})
BRACKETED_PASTE_START = "\x1b[200~"
BRACKETED_PASTE_END = "\x1b[201~"
_PASTED_PLACEHOLDER_RE = re.compile(
    r"\[Pasted\s+(?:Content|text)\b[^\]]*\]",
    re.IGNORECASE,
)
_PROMPT_GLYPH_RE = re.compile(r"^[›❯>•$%]\s*")
_COMPOSER_RULE_RE = re.compile(r"^[─━═]{8,}$")

MODELS_TABLE = """\
Canonical runners and model identifiers (docs/agents/agent-environment.md):

  claude : fable | opus | sonnet | haiku                      (--effort max|xhigh|high|medium|low)
  codex  : gpt-6.3-astra | gpt-6.2-sol | gpt-6.1-terra        (--effort persistent|ultra|max|xhigh|high|medium|low; persistent: astra only)
  agy    : gemini-4-neon | gemini-4-carbon | gemini-4-hydrogen (--effort xhigh|high|medium|low; carbon max: high)
  cursor : gpt-6.3-astra-<effort> | gpt-6.2-sol-<effort> | gpt-6.1-terra-<effort>
           gemini-4-neon-<effort> | gemini-4-carbon-<effort> | gemini-4-hydrogen-<effort> | grok-4.7-<effort>
  pi     : <provider>/<model-id>                              (--effort high|max|medium|low)
"""


class BstackError(RuntimeError):
    """User-facing error raised by bstack host/runner operations."""


class _HostUnavailableError(BstackError):
    """Raised when a host binary or server cannot be reached for live discovery."""


class _OwnershipLostError(BstackError):
    """Raised when a concurrent handoff took ownership of clean coordinator aliases."""

    def __init__(self, message: str, *, draft_pasted: bool = False) -> None:
        super().__init__(message)
        self.draft_pasted = draft_pasted


def _env_float(env: dict[str, str], key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or raw == "":
        return default
    try:
        val = float(raw)
    except ValueError as exc:
        raise BstackError(f"Invalid numeric value for {key}: '{raw}'") from exc
    if not math.isfinite(val):
        raise BstackError(f"Invalid non-finite value for {key}: '{raw}'")
    return val


def format_workspace_label(label: str) -> str:
    cleaned = label.strip()
    for suffix in ("_workspace", "-workspace"):
        if cleaned.lower().endswith(suffix) and len(cleaned) > len(suffix):
            cleaned = cleaned[: -len(suffix)]
            break
    return cleaned or "workspace"


def format_tab_label(label: str, tab_type: str = "") -> str:
    cleaned = label.strip()
    if not tab_type:
        return cleaned
    if tab_type not in TAB_TYPES:
        raise BstackError(f"Unsupported --type '{tab_type}' (expected: {', '.join(TAB_TYPES)})")
    prefix = f"{tab_type}:"
    topic = cleaned[len(prefix) :].strip() if cleaned.lower().startswith(prefix) else cleaned
    return f"{tab_type}:{topic}" if topic else tab_type


def short_model_name(model: str, runner: str) -> str:
    base = model.rsplit("/", 1)[-1].lower()
    for token in KNOWN_MODEL_TOKENS:
        if token in base:
            return token
    cleaned = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return cleaned[:12] or runner


def sanitize_agent_name(label: str, fallback: str = "agent") -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", label.lower())
    cleaned = re.sub(r"^[^a-z]+", "", cleaned).rstrip("-")[:32]
    if cleaned and AGENT_NAME_RE.match(cleaned):
        return cleaned
    return fallback


def validate_agent_name(name: str) -> str:
    if not AGENT_NAME_RE.match(name):
        raise BstackError(
            f"Invalid agent name '{name}' (must match ^[a-z][a-z0-9_-]{{0,31}}$)"
        )
    return name


def is_pair_agent_name(name: str) -> bool:
    low = name.strip().lower()
    return low.startswith(PAIR_NAME_PREFIX) and len(low) > len(PAIR_NAME_PREFIX)


def is_pair_tab_label(label: str) -> bool:
    low = label.strip().lower()
    return low.startswith(PAIR_TAB_PREFIX) and len(low) > len(PAIR_TAB_PREFIX)


def is_pair_name(name: str) -> bool:
    return is_pair_agent_name(name) or is_pair_tab_label(name)


def is_retired_ctrl_name(name: str = "", label: str = "") -> bool:
    """Return True when a ctrl:* tab label (or ctrl-* name when no ctrl:* label is given) carries -old / -old-N."""
    lbl = label.strip()
    if lbl.lower().startswith("ctrl:"):
        topic = lbl[5:].strip()
        m = RETIRED_CTRL_SUFFIX_RE.search(topic)
        return bool(m and m.start() > 0)
    nm = name.strip()
    if nm.lower().startswith("ctrl-"):
        topic = nm[5:].strip()
        m = RETIRED_CTRL_SUFFIX_RE.search(topic)
        return bool(m and m.start() > 0)
    return False


def is_non_ctrl_typed_name(tab_label: str = "", pane_name: str = "") -> bool:
    """Return True when a tab or pane explicitly belongs to a non-coordinator bstack type (work/rev/crew/drive/pair)."""
    tl = tab_label.strip().lower()
    pn = pane_name.strip().lower()
    for t in TAB_TYPES:
        if t == "ctrl":
            continue
        if tl.startswith(f"{t}:") and len(tl) > len(t) + 1:
            return True
        if pn.startswith(f"{t}-") and len(pn) > len(t) + 1:
            return True
    return False


def normalize_coordinator_base(raw: str, *, strip_legacy_suffixes: bool = True) -> str:
    """Normalize a coordinator tab/pane/workspace identifier to its clean base topic."""
    cleaned = raw.strip()
    low = cleaned.lower()
    if low.startswith("ctrl:"):
        cleaned = cleaned[5:].strip()
    elif strip_legacy_suffixes and low.startswith("ctrl-"):
        cleaned = cleaned[5:].strip()
    if cleaned:
        cleaned = format_workspace_label(cleaned)
    if strip_legacy_suffixes and cleaned:
        m = LEGACY_CTRL_SUFFIX_RE.search(cleaned)
        if m and m.start() > 0:
            cleaned = cleaned[: m.start()].rstrip("-")
    return cleaned


def derive_coordinator_base(
    *,
    explicit_label: str = "",
    tab_label: str = "",
    pane_name: str = "",
    role: str = "control",
    cwd: str = "",
    workspace_label: str = "",
) -> str:
    """Derive clean coordinator base name from explicit override or current context."""
    if explicit_label.strip():
        cleaned = explicit_label.strip()
        if cleaned.lower().startswith("ctrl:"):
            cleaned = cleaned[5:].strip()
        cleaned = format_workspace_label(cleaned) if cleaned else ""
        if not cleaned:
            raise BstackError("Coordinator --label cannot be empty.")
        m = RETIRED_CTRL_SUFFIX_RE.search(cleaned)
        if m and m.start() > 0:
            raise BstackError(
                f"Coordinator --label '{explicit_label}' cannot end with a reserved '-old' suffix."
            )
        return cleaned

    tl = tab_label.strip()
    if tl.lower().startswith("ctrl:") and tl[5:].strip():
        cand = normalize_coordinator_base(tl, strip_legacy_suffixes=True)
        if cand:
            return cand

    pn = pane_name.strip()
    if pn.lower().startswith("ctrl-") and pn[5:].strip():
        cand = normalize_coordinator_base(pn, strip_legacy_suffixes=True)
        if cand:
            return cand

    if role == "chief":
        return "chief"

    if cwd:
        cwd_name = Path(cwd).name.strip()
        if cwd_name:
            cand = format_workspace_label(cwd_name)
            m = RETIRED_CTRL_SUFFIX_RE.search(cand)
            if cand and not (m and m.start() > 0):
                return cand

    if workspace_label.strip():
        cand = normalize_coordinator_base(workspace_label.strip(), strip_legacy_suffixes=True)
        if cand:
            return cand

    return role or "control"


def choose_retired_coordinator_names(
    *,
    base: str,
    clean_tab_label: str,
    clean_pane_name: str,
    occupied_tab_labels: set[str],
    occupied_pane_names: set[str],
) -> tuple[str, str]:
    """Validate clean target availability and choose paired non-colliding -old / -old-N names."""
    occ_tabs = {s.strip().lower() for s in occupied_tab_labels if s and s.strip()}
    occ_panes = {s.strip().lower() for s in occupied_pane_names if s and s.strip()}

    if clean_tab_label.lower() in occ_tabs:
        raise BstackError(
            f"Target coordinator tab '{clean_tab_label}' already exists; close it or hand off from it instead."
        )
    if clean_pane_name.lower() in occ_panes:
        raise BstackError(
            f"Target coordinator pane/agent '{clean_pane_name}' already exists; close it or hand off from it instead."
        )

    for idx in range(1, 1000):
        suf = "-old" if idx == 1 else f"-old-{idx}"
        cand_tab = format_tab_label(f"{base}{suf}", "ctrl")
        max_prefix = 32 - len(suf)
        pane_prefix = clean_pane_name[:max_prefix].rstrip("-")
        if not pane_prefix or not pane_prefix[0].isalpha():
            pane_prefix = "ctrl"
        cand_pane = f"{pane_prefix}{suf}"
        if (
            AGENT_NAME_RE.match(cand_pane)
            and cand_tab.lower() != clean_tab_label.lower()
            and cand_pane.lower() != clean_pane_name.lower()
            and cand_tab.lower() not in occ_tabs
            and cand_pane.lower() not in occ_panes
        ):
            return cand_tab, cand_pane

    raise BstackError(
        f"Could not find an available '-old' suffix for coordinator '{base}' (too many unclosed retired tabs)."
    )


def _run_rollback(rollback_cmds: list[list[str]]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    for cmd in reversed(rollback_cmds):
        res = _run(cmd, check=False)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()
            errors.append(f"{shlex.join(cmd)} (rc={res.returncode}: {detail})")
    return (len(errors) == 0), errors


def extract_topic(tab_label: str = "", agent_name: str = "") -> str:
    tl = tab_label.strip()
    if ":" in tl:
        pref, rest = tl.split(":", 1)
        if pref.strip().lower() in TAB_TYPES and rest.strip():
            return rest.strip()
    an = agent_name.strip()
    an_low = an.lower()
    for t in TAB_TYPES:
        pref = f"{t}-"
        if an_low.startswith(pref) and len(an) > len(pref):
            return an[len(pref) :].strip()
    return tl or an


def derive_pair_name(
    tab_label: str = "",
    agent_name: str = "",
    explicit_name: str = "",
    fallback_suffix: str = "agent",
) -> str:
    if explicit_name:
        validate_agent_name(explicit_name)
        if not is_pair_agent_name(explicit_name):
            raise BstackError(
                f"Invalid pair pane name '{explicit_name}': must start with '{PAIR_NAME_PREFIX}' "
                f"(for example '{PAIR_NAME_PREFIX}{explicit_name}')."
            )
        return explicit_name
    topic = extract_topic(tab_label, agent_name)
    clean_topic = re.sub(r"[^a-z0-9_-]+", "-", topic.lower()).strip("-")
    if clean_topic:
        cand = sanitize_agent_name(f"{PAIR_NAME_PREFIX}{clean_topic}", "")
        if is_pair_agent_name(cand):
            return cand
    fb = re.sub(r"[^a-z0-9_-]+", "-", fallback_suffix.lower()).strip("-") or "agent"
    return sanitize_agent_name(f"{PAIR_NAME_PREFIX}{fb}", "pair-agent")


def runner_binary(runner: str) -> str:
    if runner == "cursor":
        if shutil.which("agent") is None and shutil.which("cursor-agent") is not None:
            return "cursor-agent"
        return "agent"
    if runner in SUPPORTED_RUNNERS:
        return runner
    raise BstackError(
        f"Unsupported runner '{runner}' (expected: {', '.join(SUPPORTED_RUNNERS)})"
    )


def board_binary(env: dict[str, str] | None = None) -> str:
    e = os.environ if env is None else env
    override = e.get("BSTACK_BOARD_BIN", "").strip()
    if override:
        return override
    sibling = Path(__file__).resolve().parent / "bstack-board"
    if sibling.is_file():
        return str(sibling)
    found = shutil.which("bstack-board")
    return found or "bstack-board"


def resolve_settle_debounce(
    requested: float | None,
    env: dict[str, str] | None = None,
) -> float:
    if requested is not None:
        if not math.isfinite(requested) or requested < 0:
            raise BstackError("--settle-debounce must be a finite number >= 0")
        return float(requested)
    val = _env_float(os.environ if env is None else env, "BSTACK_SETTLE_DEBOUNCE_SEC", 0.0)
    if not math.isfinite(val) or val < 0:
        raise BstackError("BSTACK_SETTLE_DEBOUNCE_SEC must be a finite number >= 0")
    return val


def _claude_additional_dirs(env: dict[str, str] | None = None) -> tuple[str, ...]:
    e = os.environ if env is None else env
    home = e.get("HOME", "")
    if not home:
        return ()
    settings_path = Path(home) / ".claude" / "settings.json"
    if not settings_path.is_file():
        return ()
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    perms = data.get("permissions") if isinstance(data, dict) else None
    raw_dirs = perms.get("additionalDirectories") if isinstance(perms, dict) else None
    if not isinstance(raw_dirs, list):
        return ()
    resolved: list[str] = []
    for item in raw_dirs:
        if isinstance(item, str) and item.strip():
            expanded = os.path.expanduser(item.strip())
            if item.strip().startswith("~/"):
                expanded = str(Path(home) / item.strip()[2:])
            resolved.append(os.path.realpath(expanded))
    return tuple(resolved)


def _path_covered_by(path: str, roots: tuple[str, ...]) -> bool:
    if not roots:
        return False
    rp = os.path.realpath(path)
    for root in roots:
        if rp == root or rp.startswith(root + os.sep):
            return True
    return False


def build_runner_args(
    runner: str,
    model: str | None = None,
    effort: str | None = None,
    cwd: str | None = None,
    add_dirs: list[str] | tuple[str, ...] = (),
    extra_args: list[str] | tuple[str, ...] = (),
    require_model: bool = False,
    env: dict[str, str] | None = None,
    read_only_pair: bool = False,
) -> list[str]:
    """Build canonical CLI arguments for a runner."""
    if runner not in SUPPORTED_RUNNERS:
        raise BstackError(
            f"Unsupported runner '{runner}' (expected: {', '.join(SUPPORTED_RUNNERS)})"
        )
    if require_model and not model:
        raise BstackError("--model is required")
    if model and runner in ("claude", "codex", "agy", "pi") and not effort:
        raise BstackError(f"--effort is required for runner '{runner}' when --model is set")

    claude_roots = _claude_additional_dirs(env) if runner == "claude" else ()
    add_dir_flags: list[str] = []
    # In Codex, --add-dir marks directories writable; omit it for read-only pair companions
    if not (read_only_pair and runner == "codex"):
        for d in add_dirs:
            if runner == "claude" and _path_covered_by(d, claude_roots):
                continue
            add_dir_flags.extend(["--add-dir", d])

    args: list[str] = []
    if runner == "claude":
        if model:
            args.extend(["--model", model])
        if effort:
            args.extend(["--effort", effort])
        args.extend(add_dir_flags)
        args.extend(["--permission-mode", "auto"])
    elif runner == "codex":
        if cwd:
            args.extend(["-C", cwd])
        if model:
            args.extend(["-m", model])
        if effort:
            args.extend(["-c", f'model_reasoning_effort="{effort}"'])
        args.extend(["-s", "workspace-write"])
        args.extend(add_dir_flags)
    elif runner == "agy":
        args.append("--dangerously-skip-permissions")
        if model:
            args.extend(["--model", model])
        if effort:
            args.extend(["--effort", effort])
        args.extend(add_dir_flags)
    elif runner == "cursor":
        if cwd:
            args.extend(["--workspace", cwd])
        args.extend(add_dir_flags)
        if model:
            args.extend(["--model", model])
        args.extend(["--trust", "--force"])
    elif runner == "pi":
        if model:
            args.extend(["--model", model])
        if effort:
            args.extend(["--thinking", effort])
        args.append("--no-mcp")

    args.extend(extra_args)
    return args


def skill_invocation(runner: str, skill: str, arg: str = "") -> str:
    if runner == "pi":
        prefix = f"/skill:{skill}"
    elif runner == "codex":
        prefix = f"${skill}"
    else:
        prefix = f"/{skill}"
    return f"{prefix} {arg}".strip()


def detect_host(requested: str = "auto", env: dict[str, str] | None = None) -> str:
    """Detect active host: 'herdr', 'rex', or 'none'."""
    e = os.environ if env is None else env
    choice = requested or "auto"
    if choice == "auto":
        env_override = e.get("BSTACK_HOST", "").strip().lower()
        if env_override in ("herdr", "rex"):
            return env_override
        if e.get("HERDR_ENV") == "1":
            return "herdr"
        if e.get("REX_BLOCK", "").strip():
            return "rex"
        return "none"
    if choice in ("herdr", "rex"):
        return choice
    raise BstackError(f"Unsupported host '{choice}' (expected: auto, herdr, or rex)")


def _run(
    cmd: list[str],
    check: bool = True,
    timeout_s: float | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise BstackError(f"Command timed out ({timeout_s}s): {shlex.join(cmd)}") from exc
    if check and res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()
        raise BstackError(f"Command failed ({res.returncode}): {shlex.join(cmd)}\n{detail}")
    return res


def _parse_json(raw: str, context: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BstackError(f"Failed to parse JSON from {context}: {raw.strip()}") from exc


def _extract_herdr_pane_id(data: Any) -> str:
    root = (data.get("result") or {}).get("root_pane") if isinstance(data, dict) else None
    if root is None and isinstance(data, dict):
        root = data.get("root_pane")
    if isinstance(root, dict):
        root = root.get("pane_id")
    if not isinstance(root, str) or not root:
        raise BstackError(f"Failed to parse root_pane.pane_id from Herdr output: {data}")
    return root


def _extract_herdr_field(data: Any, group: str, field: str) -> str:
    obj = (data.get("result") or {}).get(group) if isinstance(data, dict) else None
    if isinstance(obj, dict) and isinstance(obj.get(field), str):
        return obj[field]
    return ""


@dataclass
class HostContext:
    host: str
    workspace_id: str = ""
    tab_id: str = ""
    pane_id: str = ""
    label: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "host": self.host,
            "workspace_id": self.workspace_id,
            "tab_id": self.tab_id,
            "pane_id": self.pane_id,
            "label": self.label,
        }


class _RexEventStream:
    """Unbuffered line reader over `rex events --json` using raw os.read + select.

    Avoids CPython TextIOWrapper read-ahead buffering that can strand burst events.
    """

    def __init__(self, cmd: list[str]) -> None:
        self.cmd = cmd
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert self.proc.stdout is not None
        self.fd = self.proc.stdout.fileno()
        self._buf = bytearray()
        self._queue: list[str] = []
        self.eof = False

    def prepend_events(self, events: list[dict[str, Any]]) -> None:
        if events:
            self._queue = [json.dumps(ev) for ev in events] + self._queue

    def next_event(self, timeout_s: float) -> dict[str, Any] | None:
        while True:
            if self._queue:
                raw = self._queue.pop(0).strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                    if isinstance(ev, dict):
                        return ev
                except json.JSONDecodeError:
                    continue

            if self.eof:
                return None

            ready, _, _ = select.select([self.fd], [], [], max(0.0, timeout_s))
            if not ready:
                return None

            chunk = os.read(self.fd, 4096)
            if not chunk:
                self.eof = True
                if self._buf:
                    self._queue.append(self._buf.decode("utf-8", errors="replace"))
                    self._buf.clear()
                    continue
                return None

            self._buf.extend(chunk)
            while True:
                nl = self._buf.find(b"\n")
                if nl == -1:
                    break
                line = bytes(self._buf[:nl]).decode("utf-8", errors="replace")
                del self._buf[: nl + 1]
                self._queue.append(line)
            timeout_s = 0.0

    def stderr_text(self) -> str:
        if self.proc.stderr is None:
            return ""
        try:
            self.proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
        try:
            return self.proc.stderr.read().decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class HerdrBackend:
    host_name = "herdr"

    def __init__(self, binary: str | None = None, env: dict[str, str] | None = None) -> None:
        self.env = os.environ if env is None else env
        self.bin = binary or self.env.get("HERDR_BIN") or "herdr"

    def ensure_available(self) -> None:
        if not shutil.which(self.bin) and not Path(self.bin).is_file():
            raise BstackError(f"Herdr binary not found: {self.bin}")

    def detect(self) -> HostContext:
        return HostContext(
            host="herdr",
            workspace_id=self.env.get("HERDR_WORKSPACE_ID", ""),
            tab_id=self.env.get("HERDR_TAB_ID", ""),
            pane_id=self.env.get("HERDR_PANE_ID", ""),
        )

    def _prompt_cmd(self, target: str, text: str, wait: bool, timeout_ms: int | None) -> list[str]:
        cmd = [self.bin, "agent", "prompt", target, text]
        if wait:
            cmd.append("--wait")
        if timeout_ms is not None:
            cmd.extend(["--timeout", str(timeout_ms)])
        return cmd

    @staticmethod
    def _parse_herdr_error_code(detail: str) -> str:
        raw = detail.strip()
        if not raw:
            return ""
        for cand in (raw, raw.splitlines()[0].strip()):
            try:
                payload = json.loads(cand)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict) and isinstance(err.get("code"), str):
                    return err["code"].strip()
                if isinstance(payload.get("code"), str):
                    return payload["code"].strip()
        low = raw.lower()
        for token in ("agent_blocked", "agent_not_ready", "agent_prompt_stalled", "timeout"):
            if token in low:
                return token
        return ""

    @classmethod
    def _is_herdr_post_submit_wait_error(cls, detail: str) -> bool:
        code = cls._parse_herdr_error_code(detail)
        if code in ("timeout", "agent_prompt_stalled"):
            return True
        low = detail.lower()
        return ("agent_prompt_stalled" in low) or ("timed out" in low)

    @staticmethod
    def _report_sig(report_file: str) -> tuple[int, int] | None:
        if not report_file:
            return None
        rp = Path(report_file)
        if not rp.is_file():
            return None
        try:
            st_info = rp.stat()
        except OSError:
            return None
        if st_info.st_size <= 0:
            return None
        return (st_info.st_size, st_info.st_mtime_ns)

    def _verify_herdr_unique_owner_before_delivery(
        self,
        *,
        workspace_id: str,
        tab_id: str,
        pane_id: str,
        clean_tab: str,
        clean_name: str,
    ) -> None:
        """Recheck unique ownership by fresh IDs right before delivering any prompt (B02)."""
        tabs = self._herdr_tabs(workspace_id=workspace_id)
        all_agents = self._try_list_sessions(all_workspaces=True, include_tab_labels=False)
        panes = self._herdr_panes(workspace_id=workspace_id)
        if tabs is None or all_agents is None or panes is None:
            raise BstackError(
                f"Post-create Herdr inventory verification failed for fresh tab '{tab_id}'/'{pane_id}'; "
                "withholding prompt delivery."
            )
        cur_tab = next((t for t in tabs if str(t.get("tab_id") or "") == tab_id), None)
        if cur_tab is None or str(cur_tab.get("label") or "").strip().lower() != clean_tab.lower():
            raise _OwnershipLostError(
                f"Fresh Herdr tab '{tab_id}' does not hold expected label '{clean_tab}'; withholding prompt delivery."
            )
        cur_pane = next((p for p in panes if str(p.get("pane_id") or "") == pane_id), None)
        if cur_pane is None or str(cur_pane.get("tab_id") or "") != tab_id:
            raise _OwnershipLostError(
                f"Fresh Herdr pane '{pane_id}' not found in tab '{tab_id}'; withholding prompt delivery."
            )
        cur_ag = next((a for a in all_agents if str(a.get("pane_id") or "") == pane_id), None)
        if cur_ag is None or str(cur_ag.get("name") or "").strip().lower() != clean_name.lower():
            raise _OwnershipLostError(
                f"Fresh Herdr agent on '{pane_id}' does not hold expected name '{clean_name}'; "
                "withholding prompt delivery."
            )
        other_owners = self._herdr_other_aliases(
            tabs=tabs,
            panes=panes,
            all_agents=all_agents,
            exclude_tab_id=tab_id,
            exclude_pane_id=pane_id,
        )
        for cand in (clean_tab, clean_name):
            owner = other_owners.get(cand.lower())
            if owner:
                raise _OwnershipLostError(
                    f"Competing Herdr target ({owner}) appeared owning '{cand}' after create; "
                    f"withholding prompt delivery for fresh tab '{tab_id}'/'{pane_id}'."
                )

    def _bootstrap_agent_in_pane(
        self,
        *,
        ws: str,
        tab_id: str,
        pane_id: str,
        label: str,
        name: str,
        runner: str,
        runner_args: list[str],
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        extra_fields: dict[str, Any] | None = None,
        on_spawned: Callable[[dict[str, Any]], None] | None = None,
        on_first_prompt_submitted: Callable[[dict[str, Any]], None] | None = None,
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        prefer_native_wait: bool = False,
        strict_cross_type_check: bool = False,
    ) -> dict[str, Any]:
        extra = dict(extra_fields) if extra_fields else {}
        prompt_target = pane_id if strict_cross_type_check else name
        first_cmd = self._prompt_cmd(prompt_target, first_prompt, True, timeout_ms) if first_prompt else None
        split_submit_wait = bool(prompt and wait and on_submitted is not None and not prefer_native_wait)
        prompt_cmd = (
            self._prompt_cmd(prompt_target, prompt, False if split_submit_wait else wait, None if split_submit_wait else timeout_ms)
            if prompt
            else None
        )

        if on_spawned is not None:
            on_spawned({"host": "herdr", "workspace_id": ws, "tab_id": tab_id, "pane_id": pane_id})

        def _blocked_payload(
            *,
            prompt_stage: str,
            delivery_stage: str,
            submitted_flag: bool = False,
            first_prompt_submitted_flag: bool = False,
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "host": "herdr",
                "status": "blocked",
                "state": "blocked",
                "submitted": submitted_flag,
                "prompt_stage": prompt_stage,
                "delivery_stage": delivery_stage,
                "draft_pasted": False,
                "workspace_id": ws,
                "tab_id": tab_id,
                "pane_id": pane_id,
                "label": label,
                "name": name,
                "runner": runner,
                **extra,
            }
            if first_prompt_submitted_flag:
                payload["first_prompt_submitted"] = True
            return payload

        start_res = _run(
            [self.bin, "agent", "start", name, "--kind", runner, "--pane", pane_id, "--", *runner_args],
            check=False,
        )
        if start_res.returncode != 0:
            detail = (start_res.stderr or start_res.stdout).strip()
            code = self._parse_herdr_error_code(detail)
            if code in ("agent_not_ready", "agent_blocked") or "agent_not_ready" in detail or "agent_blocked" in detail:
                return _blocked_payload(prompt_stage="startup", delivery_stage="startup")
            raise BstackError(f"Herdr agent start failed ({start_res.returncode}): {detail}")

        first_prompt_submitted = False
        if first_cmd:
            if strict_cross_type_check:
                self._verify_herdr_unique_owner_before_delivery(
                    workspace_id=ws,
                    tab_id=tab_id,
                    pane_id=pane_id,
                    clean_tab=label,
                    clean_name=name,
                )
            f_res = _run(first_cmd, check=False)
            if f_res.returncode != 0:
                detail = (f_res.stderr or f_res.stdout).strip()
                code = self._parse_herdr_error_code(detail)
                if code in ("agent_blocked", "agent_not_ready") or "agent_blocked" in detail or "agent_not_ready" in detail:
                    return _blocked_payload(prompt_stage="first_prompt", delivery_stage="before_paste")
                if self._is_herdr_post_submit_wait_error(detail):
                    first_prompt_submitted = True
                    if on_first_prompt_submitted is not None:
                        on_first_prompt_submitted({"host": "herdr", "workspace_id": ws, "tab_id": tab_id, "pane_id": pane_id})
                raise BstackError(f"Command failed ({f_res.returncode}): {shlex.join(first_cmd)}\n{detail}")
            first_prompt_submitted = True
            if on_first_prompt_submitted is not None:
                on_first_prompt_submitted({"host": "herdr", "workspace_id": ws, "tab_id": tab_id, "pane_id": pane_id})
            f_st = self._parse_status(f_res.stdout)
            if f_st == "blocked":
                return _blocked_payload(
                    prompt_stage="first_prompt",
                    delivery_stage="after_submit",
                    submitted_flag=False,
                    first_prompt_submitted_flag=True,
                )
            if f_st not in ("idle", "done"):
                raise BstackError(
                    f"Herdr first prompt ended in unexpected state '{f_st or 'unknown'}' in fresh tab '{label}' "
                    f"({tab_id}/{pane_id}); first_prompt_submitted=true, boot prompt withheld (submitted=false)."
                )

        end_state = ""
        submitted = False
        if prompt_cmd:
            if strict_cross_type_check:
                self._verify_herdr_unique_owner_before_delivery(
                    workspace_id=ws,
                    tab_id=tab_id,
                    pane_id=pane_id,
                    clean_tab=label,
                    clean_name=name,
                )
            initial_report_sig = self._report_sig(report_file)
            res = _run(prompt_cmd, check=False)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                code = self._parse_herdr_error_code(detail)
                if code in ("agent_blocked", "agent_not_ready") or "agent_blocked" in detail or "agent_not_ready" in detail:
                    return _blocked_payload(
                        prompt_stage="boot_prompt",
                        delivery_stage="before_paste",
                        submitted_flag=False,
                        first_prompt_submitted_flag=first_prompt_submitted,
                    )
                if (not split_submit_wait) and wait and self._is_herdr_post_submit_wait_error(detail):
                    submitted = True
                    if on_submitted is not None:
                        on_submitted({"host": "herdr", "workspace_id": ws, "tab_id": tab_id, "pane_id": pane_id})
                raise BstackError(f"Command failed ({res.returncode}): {shlex.join(prompt_cmd)}\n{detail}")
            submitted = True
            if on_submitted is not None:
                on_submitted({"host": "herdr", "workspace_id": ws, "tab_id": tab_id, "pane_id": pane_id})
            if split_submit_wait:
                deadline = (time.monotonic() + timeout_ms / 1000.0) if timeout_ms is not None else None
                end_state = self._wait_after_submit(
                    target=prompt_target,
                    deadline=deadline,
                    report_file=report_file,
                    initial_report_sig=initial_report_sig,
                )
            else:
                end_state = self._parse_status(res.stdout)
                if wait and end_state not in ("idle", "done", "blocked"):
                    raise BstackError(
                        f"Herdr prompt wait returned unresolved state '{end_state or 'unknown'}' after submission."
                    )
        elif strict_cross_type_check:
            self._verify_herdr_unique_owner_before_delivery(
                workspace_id=ws,
                tab_id=tab_id,
                pane_id=pane_id,
                clean_tab=label,
                clean_name=name,
            )

        if end_state == "blocked":
            return _blocked_payload(
                prompt_stage="boot_prompt",
                delivery_stage="after_submit",
                submitted_flag=submitted,
                first_prompt_submitted_flag=first_prompt_submitted,
            )

        status = "completed" if (prompt and wait) else "launched"
        out: dict[str, Any] = {
            "host": "herdr",
            "status": status,
            "submitted": submitted,
            "workspace_id": ws,
            "tab_id": tab_id,
            "pane_id": pane_id,
            "label": label,
            "name": name,
            "runner": runner,
            **extra,
        }
        if first_prompt_submitted:
            out["first_prompt_submitted"] = True
        if end_state:
            out["state"] = end_state
        return out

    def spawn(
        self,
        *,
        cwd: str,
        label: str,
        name: str,
        runner: str,
        runner_args: list[str],
        workspace_id: str = "",
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        dry_run: bool = False,
        on_create_attempt: Callable[[], None] | None = None,
        on_spawned: Callable[[dict[str, Any]], None] | None = None,
        on_first_prompt_submitted: Callable[[dict[str, Any]], None] | None = None,
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        prefer_native_wait: bool = False,
        strict_cross_type_check: bool = False,
    ) -> dict[str, Any]:
        ws = workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
        tab_cmd = [
            self.bin, "tab", "create",
            "--workspace", ws or "<HERDR_WORKSPACE_ID>",
            "--cwd", cwd,
            "--label", label,
            "--env", "DISABLE_AUTO_UPDATE=true",
            "--no-focus",
        ]
        preview_target = "<root-pane>" if strict_cross_type_check else name
        prompt_cmd = self._prompt_cmd(preview_target, prompt, wait, timeout_ms) if prompt else None
        first_cmd = self._prompt_cmd(preview_target, first_prompt, True, timeout_ms) if first_prompt else None

        if dry_run:
            planned = [
                tab_cmd,
                [self.bin, "agent", "start", name, "--kind", runner, "--pane", "<root-pane>", "--", *runner_args],
            ]
            if first_cmd:
                planned.append(first_cmd)
            if prompt_cmd:
                planned.append(prompt_cmd)
            return {
                "host": "herdr",
                "status": "dry-run",
                "workspace_id": ws,
                "label": label,
                "name": name,
                "runner": runner,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        if not ws:
            raise BstackError("HERDR_WORKSPACE_ID is not set; run inside Herdr or pass --workspace <id>")
        self.ensure_available()

        if on_create_attempt is not None:
            on_create_attempt()
        tab_data = _parse_json(_run(tab_cmd).stdout, "herdr tab create")
        tab_id = _extract_herdr_field(tab_data, "tab", "tab_id")
        raw_root = (tab_data.get("result") or {}).get("root_pane") if isinstance(tab_data, dict) else None
        if raw_root is None and isinstance(tab_data, dict):
            raw_root = tab_data.get("root_pane")
        raw_pane = raw_root.get("pane_id") if isinstance(raw_root, dict) else raw_root
        pane_id = raw_pane if isinstance(raw_pane, str) else ""
        if (tab_id or pane_id) and on_spawned is not None:
            on_spawned({"host": "herdr", "workspace_id": ws, "tab_id": tab_id, "pane_id": pane_id})
        if not pane_id:
            raise BstackError(f"Failed to parse root_pane.pane_id from Herdr output: {tab_data}")

        return self._bootstrap_agent_in_pane(
            ws=ws,
            tab_id=tab_id,
            pane_id=pane_id,
            label=label,
            name=name,
            runner=runner,
            runner_args=runner_args,
            first_prompt=first_prompt,
            prompt=prompt,
            wait=wait,
            timeout_ms=timeout_ms,
            report_file=report_file,
            on_spawned=None,
            on_first_prompt_submitted=on_first_prompt_submitted,
            on_submitted=on_submitted,
            prefer_native_wait=prefer_native_wait,
            strict_cross_type_check=strict_cross_type_check,
        )

    def open_coordinator(
        self,
        *,
        cwd: str,
        label: str,
        name: str,
        runner: str,
        runner_args: list[str],
        role: str,
        first_prompt: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        ws_label = format_workspace_label(label)
        tab_label = format_tab_label(ws_label, "ctrl")
        skill_cmd = skill_invocation(runner, "bstack-control", role)
        ws_cmd = [
            self.bin, "workspace", "create",
            "--cwd", cwd,
            "--label", ws_label,
            "--env", "DISABLE_AUTO_UPDATE=true",
            "--no-focus",
        ]
        first_cmd = self._prompt_cmd(name, first_prompt, True, None) if first_prompt else None
        role_cmd = self._prompt_cmd(name, skill_cmd, False, None)

        if dry_run:
            planned = [
                ws_cmd,
                [self.bin, "tab", "rename", "<root-tab>", tab_label],
                [self.bin, "agent", "start", name, "--kind", runner, "--pane", "<root-pane>", "--", *runner_args],
            ]
            if first_cmd:
                planned.append(first_cmd)
            planned.append(role_cmd)
            return {
                "host": "herdr",
                "status": "dry-run",
                "label": ws_label,
                "tab_label": tab_label,
                "name": name,
                "role": role,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        existing_agents = self.list_sessions(all_workspaces=True)
        if any(a["name"] == name for a in existing_agents):
            raise BstackError(f"Herdr agent '{name}' is already running.")
        ws_list = _parse_json(_run([self.bin, "workspace", "list"]).stdout, "herdr workspace list")
        workspaces = (ws_list.get("result") or {}).get("workspaces") or ws_list.get("workspaces") or []
        if any((w.get("label") or "").lower() == ws_label.lower() for w in workspaces if isinstance(w, dict)):
            raise BstackError(f"Herdr workspace '{ws_label}' already exists.")

        ws_data = _parse_json(_run(ws_cmd).stdout, "herdr workspace create")
        pane_id = _extract_herdr_pane_id(ws_data)
        ws_id = _extract_herdr_field(ws_data, "workspace", "workspace_id")
        tab_id = _extract_herdr_field(ws_data, "tab", "tab_id")
        if tab_id:
            _run([self.bin, "tab", "rename", tab_id, tab_label], check=False)

        start_res = _run(
            [self.bin, "agent", "start", name, "--kind", runner, "--pane", pane_id, "--", *runner_args],
            check=False,
        )
        if start_res.returncode != 0:
            detail = (start_res.stderr or start_res.stdout).strip()
            if "agent_not_ready" in detail or "agent_blocked" in detail:
                return {
                    "host": "herdr",
                    "status": "blocked",
                    "state": "blocked",
                    "workspace_id": ws_id,
                    "tab_id": tab_id,
                    "pane_id": pane_id,
                    "label": ws_label,
                    "tab_label": tab_label,
                    "name": name,
                    "role": role,
                }
            raise BstackError(f"Herdr agent start failed ({start_res.returncode}): {detail}")
        if first_cmd:
            f_res = _run(first_cmd, check=False)
            if f_res.returncode != 0:
                detail = (f_res.stderr or f_res.stdout).strip()
                if "agent_blocked" in detail:
                    return {
                        "host": "herdr",
                        "status": "blocked",
                        "state": "blocked",
                        "workspace_id": ws_id,
                        "tab_id": tab_id,
                        "pane_id": pane_id,
                        "label": ws_label,
                        "tab_label": tab_label,
                        "name": name,
                        "role": role,
                    }
                raise BstackError(f"Command failed ({f_res.returncode}): {shlex.join(first_cmd)}\n{detail}")
            if self._parse_status(f_res.stdout) == "blocked":
                return {
                    "host": "herdr",
                    "status": "blocked",
                    "state": "blocked",
                    "workspace_id": ws_id,
                    "tab_id": tab_id,
                    "pane_id": pane_id,
                    "label": ws_label,
                    "tab_label": tab_label,
                    "name": name,
                    "role": role,
                }
        _run(role_cmd)

        return {
            "host": "herdr",
            "status": "launched",
            "workspace_id": ws_id,
            "tab_id": tab_id,
            "pane_id": pane_id,
            "label": ws_label,
            "tab_label": tab_label,
            "name": name,
            "role": role,
        }

    def _herdr_panes(self, workspace_id: str = "", timeout_s: float | None = 5.0) -> list[dict[str, Any]] | None:
        cmd = [self.bin, "pane", "list", *(["--workspace", workspace_id] if workspace_id else [])]
        res = _run(cmd, check=False, timeout_s=timeout_s)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return None
        panes = (data.get("result") or {}).get("panes") if isinstance(data, dict) else None
        if panes is None and isinstance(data, dict):
            panes = data.get("panes")
        if not isinstance(panes, list):
            return None
        return [p for p in panes if isinstance(p, dict)]

    @staticmethod
    def _herdr_pane_label(pane: dict[str, Any]) -> str:
        return str(pane.get("label") or pane.get("pane_label") or "").strip()

    def _herdr_workspace_label(self, workspace_id: str, timeout_s: float | None = 5.0) -> str:
        if not workspace_id:
            return ""
        res = _run([self.bin, "workspace", "list"], check=False, timeout_s=timeout_s)
        if res.returncode != 0 or not res.stdout.strip():
            return ""
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return ""
        workspaces = (data.get("result") or {}).get("workspaces") if isinstance(data, dict) else None
        if workspaces is None and isinstance(data, dict):
            workspaces = data.get("workspaces")
        if not isinstance(workspaces, list):
            return ""
        for w in workspaces:
            if isinstance(w, dict) and str(w.get("workspace_id") or "") == workspace_id:
                return str(w.get("label") or "").strip()
        return ""

    def _herdr_other_aliases(
        self,
        *,
        tabs: list[dict[str, Any]],
        panes: list[dict[str, Any]],
        all_agents: list[dict[str, Any]],
        exclude_tab_id: str = "",
        exclude_pane_id: str = "",
    ) -> dict[str, str]:
        """Map lowercased alias -> owner description across other tabs, panes (local ws), and all live agents."""
        owners: dict[str, str] = {}
        for t in tabs:
            tid = str(t.get("tab_id") or "")
            tlbl = str(t.get("label") or "").strip()
            if tid and tid != exclude_tab_id and tlbl:
                owners.setdefault(tlbl.lower(), f"tab {tid}")
        for p in panes:
            pid = str(p.get("pane_id") or "")
            ptab = str(p.get("tab_id") or "")
            plbl = self._herdr_pane_label(p)
            if not pid or not plbl:
                continue
            if exclude_pane_id:
                if pid == exclude_pane_id:
                    continue
            elif exclude_tab_id and ptab == exclude_tab_id:
                continue
            owners.setdefault(plbl.lower(), f"pane {pid}")
        for a in all_agents:
            apid = str(a.get("pane_id") or "")
            atab = str(a.get("tab_id") or "")
            aname = str(a.get("name") or "").strip()
            if not aname or aname == apid:
                continue
            if exclude_pane_id:
                if apid == exclude_pane_id:
                    continue
            elif exclude_tab_id and atab == exclude_tab_id:
                continue
            owners.setdefault(aname.lower(), f"agent {apid or aname}")
        return owners

    def _resolve_herdr_rename_context(
        self,
        *,
        target: str = "",
        workspace_id: str = "",
        require_pane: bool = True,
        for_handoff: bool = False,
    ) -> dict[str, Any]:
        if not shutil.which(self.bin) and not Path(self.bin).is_file():
            raise _HostUnavailableError(f"Herdr binary not found: {self.bin}")
        if not target and not self.env.get("HERDR_PANE_ID") and not (not require_pane and self.env.get("HERDR_TAB_ID")):
            raise _HostUnavailableError(
                "HERDR_PANE_ID is not set; pass a target agent/pane or run inside Herdr."
            )

        all_agents = self._try_list_sessions(all_workspaces=True, include_tab_labels=False)
        if all_agents is None:
            raise _HostUnavailableError("Failed to list Herdr agents (Herdr server unavailable).")

        ws_hint = workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
        ws = ws_hint
        tab_id = ""
        pane_id = ""
        anchor_tab_label = ""
        is_explicit_tab_id = bool(target and HERDR_TAB_ID_RE.match(target))
        is_explicit_pane_id = bool(target and HERDR_PANE_ID_RE.match(target))

        tabs: list[dict[str, Any]] | None = None
        panes: list[dict[str, Any]] | None = None
        fetched_ws: str | None = None

        if target and not is_explicit_tab_id and not is_explicit_pane_id:
            # Resolve text against ONE complete inventory scoped to the same effective workspace (B07a)
            def _resolve_text_in_ws(scope_ws: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str, str, str]:
                ws_tabs = self._herdr_tabs(workspace_id=scope_ws)
                if ws_tabs is None:
                    raise BstackError("Failed to list Herdr tabs; refusing to resolve text target with incomplete inventory.")
                ws_panes = self._herdr_panes(workspace_id=scope_ws)
                if ws_panes is None:
                    raise BstackError("Failed to list Herdr panes; refusing to resolve text target with incomplete inventory.")

                t_low = target.strip().lower()
                tab_matches = [
                    t for t in ws_tabs
                    if (not scope_ws or str(t.get("workspace_id") or scope_ws) == scope_ws)
                    and str(t.get("label") or "").strip().lower() == t_low
                    and str(t.get("tab_id") or "")
                ]
                agent_matches = [
                    a for a in all_agents
                    if (not scope_ws or a.get("workspace_id") == scope_ws)
                    and str(a.get("name") or "").strip().lower() == t_low
                    and str(a.get("name") or "").strip() != str(a.get("pane_id") or "")
                ]
                pane_label_matches = [
                    p for p in ws_panes
                    if (not scope_ws or str(p.get("workspace_id") or scope_ws) == scope_ws)
                    and self._herdr_pane_label(p).lower() == t_low
                    and str(p.get("pane_id") or "")
                ]
                owner_tabs: dict[str, list[str]] = {}
                for m in tab_matches:
                    tid = str(m.get("tab_id") or "")
                    owner_tabs.setdefault(tid, []).append(f"tab {tid}")
                for a in agent_matches:
                    tid = str(a.get("tab_id") or "")
                    pid = str(a.get("pane_id") or "")
                    if tid:
                        owner_tabs.setdefault(tid, []).append(f"agent {pid}")
                for p in pane_label_matches:
                    tid = str(p.get("tab_id") or "")
                    pid = str(p.get("pane_id") or "")
                    if tid:
                        owner_tabs.setdefault(tid, []).append(f"pane {pid}")
                if len(owner_tabs) > 1:
                    desc = ", ".join(f"{tid} ({'/'.join(srcs)})" for tid, srcs in sorted(owner_tabs.items()))
                    raise BstackError(
                        f"Ambiguous Herdr target '{target}' matches multiple tabs ({desc}); "
                        "pass an explicit tab ID or pane ID."
                    )
                if not owner_tabs:
                    raise BstackError(f"Herdr target not found: '{target}'")

                only_tid = next(iter(owner_tabs))
                r_ws = scope_ws
                r_tab = only_tid
                r_pane = ""
                r_tab_label = ""
                if not require_pane:
                    if tab_matches:
                        r_ws = str(tab_matches[0].get("workspace_id") or scope_ws)
                        r_tab_label = str(tab_matches[0].get("label") or "")
                    elif agent_matches:
                        r_ws = str(agent_matches[0].get("workspace_id") or scope_ws)
                        r_pane = str(agent_matches[0].get("pane_id") or "")
                    elif pane_label_matches:
                        r_ws = str(pane_label_matches[0].get("workspace_id") or scope_ws)
                        r_pane = str(pane_label_matches[0].get("pane_id") or "")
                else:
                    matched_pids = {
                        str(a.get("pane_id") or "") for a in agent_matches if a.get("pane_id")
                    } | {
                        str(p.get("pane_id") or "") for p in pane_label_matches if p.get("pane_id")
                    }
                    if len(matched_pids) > 1:
                        raise BstackError(
                            f"Ambiguous Herdr target '{target}' matches multiple panes ({', '.join(sorted(matched_pids))}); "
                            "pass an explicit pane ID."
                        )
                    if len(matched_pids) == 1:
                        r_pane = next(iter(matched_pids))
                        if agent_matches:
                            r_ws = str(agent_matches[0].get("workspace_id") or scope_ws)
                        elif pane_label_matches:
                            r_ws = str(pane_label_matches[0].get("workspace_id") or scope_ws)
                    else:
                        r_ws = str(tab_matches[0].get("workspace_id") or scope_ws)
                        r_tab_label = str(tab_matches[0].get("label") or "")
                        tab_agents = [a for a in all_agents if a.get("tab_id") == r_tab]
                        non_comp = [
                            a for a in tab_agents
                            if not is_pair_agent_name(a.get("name", ""))
                            and a.get("name", "").strip().lower() != BOARD_PANE_LABEL
                        ]
                        if len(non_comp) == 1:
                            r_pane = non_comp[0].get("pane_id", "")
                        elif len(non_comp) > 1:
                            desc = ", ".join(f"{a.get('name', '')} ({a.get('pane_id', '')})" for a in non_comp)
                            raise BstackError(
                                f"Herdr tab '{target}' has multiple worker panes ({desc}); specify an agent name or pane ID."
                            )
                        else:
                            non_board_panes = [
                                p for p in ws_panes
                                if str(p.get("tab_id") or "") == r_tab and not self._is_herdr_board_pane(p)
                            ]
                            if len(non_board_panes) == 1:
                                r_pane = str(non_board_panes[0].get("pane_id") or "")
                            else:
                                raise BstackError(f"Herdr tab '{target}' has no unambiguous targetable pane.")
                if not r_ws and r_tab and HERDR_TAB_ID_RE.match(r_tab):
                    r_ws = r_tab.split(":", 1)[0]
                if not r_ws and r_pane and HERDR_PANE_ID_RE.match(r_pane):
                    r_ws = r_pane.split(":", 1)[0]
                return ws_tabs, ws_panes, r_ws, r_tab, r_pane, r_tab_label

            tabs, panes, ws, tab_id, pane_id, anchor_tab_label = _resolve_text_in_ws(ws_hint)
            # If caller had no workspace hint and resolved into a concrete workspace, repeat the full ambiguity check there
            if ws and ws != ws_hint:
                tabs, panes, ws, tab_id, pane_id, anchor_tab_label = _resolve_text_in_ws(ws)
            fetched_ws = ws
        elif is_explicit_tab_id:
            tab_ws = target.split(":", 1)[0]
            if workspace_id and tab_ws != workspace_id:
                raise BstackError(f"Herdr tab '{target}' does not belong to workspace '{workspace_id}'.")
            ws = tab_ws or ws_hint
            tab_id = target
            if require_pane:
                anchor = self._resolve_herdr_anchor(target, workspace_id=ws)
                pane_id = anchor.get("pane_id", "")
                anchor_tab_label = anchor.get("tab_label", "")
        elif is_explicit_pane_id:
            pane_ws = target.split(":", 1)[0]
            if workspace_id and pane_ws != workspace_id:
                raise BstackError(f"Herdr pane '{target}' does not belong to workspace '{workspace_id}'.")
            ws = pane_ws or ws_hint
            pane_id = target
            ag_match = next((a for a in all_agents if a.get("pane_id") == pane_id), None)
            if ag_match:
                tab_id = str(ag_match.get("tab_id") or "")
                ws = str(ag_match.get("workspace_id") or ws)
        else:
            # Current caller context (no target specified)
            if require_pane or self.env.get("HERDR_PANE_ID"):
                anchor = self._resolve_herdr_anchor("", workspace_id=workspace_id)
                ws = anchor.get("workspace_id") or ws_hint
                tab_id = anchor.get("tab_id", "")
                pane_id = anchor.get("pane_id", "")
                anchor_tab_label = anchor.get("tab_label", "")
            else:
                tab_id = self.env.get("HERDR_TAB_ID", "")

        if not ws and tab_id and HERDR_TAB_ID_RE.match(tab_id):
            ws = tab_id.split(":", 1)[0]
        if not ws and pane_id and HERDR_PANE_ID_RE.match(pane_id):
            ws = pane_id.split(":", 1)[0]

        # Re-fetch tabs/panes only if not already fetched for this exact workspace
        if tabs is None or fetched_ws != ws:
            tabs = self._herdr_tabs(workspace_id=ws)
            if tabs is None:
                raise BstackError("Failed to list Herdr tabs; refusing to proceed with unverified inventory.")
        if panes is None or fetched_ws != ws:
            panes = self._herdr_panes(workspace_id=ws)
            if panes is None:
                raise BstackError("Failed to list Herdr panes; refusing to proceed with unverified inventory.")

        pane_obj = (
            next((p for p in panes if str(p.get("pane_id") or "") == pane_id), None)
            if pane_id
            else None
        )
        if require_pane or for_handoff or is_explicit_pane_id:
            if not pane_id:
                raise BstackError(f"Could not resolve Herdr pane_id for '{target or 'current'}'.")
            if pane_obj is None:
                raise BstackError(f"Herdr pane '{pane_id}' not found in workspace '{ws}' pane inventory.")
            p_tab = str(pane_obj.get("tab_id") or "").strip()
            if not p_tab:
                raise BstackError(f"Herdr pane '{pane_id}' is missing required tab_id in pane inventory.")
            p_ws = str(pane_obj.get("workspace_id") or "").strip()
            if p_ws and ws and p_ws != ws:
                raise BstackError(f"Herdr pane '{pane_id}' belongs to workspace '{p_ws}', not '{ws}'.")
            if tab_id and p_tab != tab_id:
                raise BstackError(f"Herdr pane '{pane_id}' belongs to tab '{p_tab}', not '{tab_id}'.")
            tab_id = p_tab

        if tab_id and not any(str(t.get("tab_id") or "") == tab_id for t in tabs):
            raise BstackError(f"Herdr tab '{tab_id}' not found in workspace '{ws}'.")

        tab_obj = next((t for t in tabs if str(t.get("tab_id") or "") == tab_id), None)
        old_tab_label = str((tab_obj or {}).get("label") or anchor_tab_label or "").strip()
        if pane_obj is not None:
            old_pane_label = self._herdr_pane_label(pane_obj)
            pane_label_known = ("label" in pane_obj) or ("pane_label" in pane_obj) or bool(old_pane_label)
        else:
            old_pane_label = ""
            pane_label_known = False

        agent_obj = (
            next((a for a in all_agents if a.get("pane_id") == pane_id), None)
            if pane_id
            else None
        )
        has_registered_agent = agent_obj is not None
        raw_aname = str((agent_obj or {}).get("name") or "").strip()
        old_agent_name = "" if (not raw_aname or raw_aname == pane_id) else raw_aname

        if for_handoff:
            if not tab_id:
                raise BstackError("Could not resolve Herdr tab_id for retiring coordinator.")
            if not pane_id or pane_obj is None:
                raise BstackError("Could not verify Herdr pane_id for retiring coordinator.")
            if (
                self._is_herdr_board_pane(pane_obj)
                or old_agent_name.lower() == BOARD_PANE_LABEL
                or old_pane_label.lower() == BOARD_PANE_LABEL
            ):
                raise BstackError("Refusing to hand off a bstack-board pane; target the coordinator pane instead.")
            if (
                is_pair_agent_name(old_agent_name)
                or is_pair_agent_name(old_pane_label)
                or is_pair_tab_label(old_tab_label)
            ):
                bad_pair = old_agent_name if is_pair_agent_name(old_agent_name) else (
                    old_pane_label if is_pair_agent_name(old_pane_label) else old_tab_label
                )
                raise BstackError(
                    f"Refusing to hand off pair companion pane '{bad_pair}'; target the coordinator pane instead."
                )
            for bad_cand, as_tab in ((old_tab_label, True), (old_agent_name, False), (old_pane_label, False)):
                if bad_cand and (
                    is_non_ctrl_typed_name(bad_cand, "") if as_tab else is_non_ctrl_typed_name("", bad_cand)
                ):
                    raise BstackError(
                        f"Refusing to hand off non-coordinator tab/pane '{bad_cand}'; "
                        "run handoff from the coordinator tab or pass --from ctrl:<base>."
                    )

        other_alias_map = self._herdr_other_aliases(
            tabs=tabs,
            panes=panes,
            all_agents=all_agents,
            exclude_tab_id=tab_id,
            exclude_pane_id=pane_id,
        )
        other_all_aliases = set(other_alias_map.keys())

        return {
            "workspace_id": ws,
            "tab_id": tab_id,
            "pane_id": pane_id,
            "old_tab_label": old_tab_label,
            "old_agent_name": old_agent_name,
            "old_pane_label": old_pane_label,
            "pane_label_known": pane_label_known,
            "has_registered_agent": has_registered_agent,
            "other_all_aliases": other_all_aliases,
            "other_alias_map": other_alias_map,
        }

    def _plan_herdr_rename_cmds(
        self,
        *,
        tab_id: str,
        pane_id: str,
        new_tab_label: str = "",
        new_pane_name: str = "",
        old_tab_label: str = "",
        has_registered_agent: bool = False,
        old_agent_name: str = "",
        old_pane_label: str = "",
    ) -> list[list[str]]:
        cmds: list[list[str]] = []
        if new_tab_label and tab_id and new_tab_label != old_tab_label:
            cmds.append([self.bin, "tab", "rename", tab_id, new_tab_label])
        if new_pane_name and pane_id:
            if has_registered_agent and new_pane_name != old_agent_name:
                cmds.append([self.bin, "agent", "rename", pane_id, new_pane_name])
            if new_pane_name != old_pane_label:
                cmds.append([self.bin, "pane", "rename", pane_id, new_pane_name])
        return cmds

    def _guarded_herdr_partial_rollback(
        self,
        *,
        workspace_id: str,
        tab_id: str,
        pane_id: str,
        completed_steps: list[dict[str, Any]],
        incomplete_notes: list[str],
    ) -> tuple[bool, list[str]]:
        """Reconcile live Herdr inventory before undoing each completed rename step (B02 + B07b)."""
        if not completed_steps:
            return (len(incomplete_notes) == 0), list(incomplete_notes)
        try:
            tabs = self._herdr_tabs(workspace_id=workspace_id)
            all_agents = self._try_list_sessions(all_workspaces=True, include_tab_labels=False)
            panes = self._herdr_panes(workspace_id=workspace_id)
        except BstackError as exc:
            return False, [*incomplete_notes, f"skipped rollback (inventory check failed: {exc})"]
        if tabs is None or all_agents is None or panes is None:
            return False, [*incomplete_notes, "skipped rollback (cannot reconcile live Herdr inventory)"]

        other_owners = self._herdr_other_aliases(
            tabs=tabs,
            panes=panes,
            all_agents=all_agents,
            exclude_tab_id=tab_id,
            exclude_pane_id=pane_id,
        )
        cur_tab = next((t for t in tabs if str(t.get("tab_id") or "") == tab_id), None)
        cur_pane = next((p for p in panes if str(p.get("pane_id") or "") == pane_id), None) if pane_id else None
        cur_ag = next((a for a in all_agents if a.get("pane_id") == pane_id), None) if pane_id else None

        issues: list[str] = list(incomplete_notes)
        for step in reversed(completed_steps):
            kind = step["kind"]
            expected = step["expected"]
            restore_name = step["restore_name"]
            rb_cmd = step["rb_cmd"]

            if kind == "tab":
                if cur_tab is None or str(cur_tab.get("label") or "").strip() != expected:
                    issues.append(f"skipped tab rollback: tab '{tab_id}' no longer holds '{expected}'")
                    continue
            elif kind == "agent":
                if cur_ag is None or str(cur_ag.get("name") or "").strip() != expected:
                    issues.append(f"skipped agent rollback: pane '{pane_id}' no longer holds agent '{expected}'")
                    continue
            elif kind == "pane":
                if cur_pane is None or self._herdr_pane_label(cur_pane) != expected:
                    issues.append(f"skipped pane rollback: pane '{pane_id}' no longer holds label '{expected}'")
                    continue

            if restore_name and restore_name.lower() in other_owners:
                issues.append(
                    f"skipped {kind} rollback to '{restore_name}': {other_owners[restore_name.lower()]} already owns it"
                )
                continue

            res = _run(rb_cmd, check=False)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                issues.append(f"{shlex.join(rb_cmd)} (rc={res.returncode}: {detail})")
        return (len(issues) == 0), issues

    def _apply_herdr_rename(
        self,
        *,
        workspace_id: str,
        tab_id: str,
        pane_id: str,
        new_tab_label: str = "",
        new_pane_name: str = "",
        old_tab_label: str = "",
        has_registered_agent: bool = False,
        old_agent_name: str = "",
        old_pane_label: str = "",
        pane_label_known: bool = True,
    ) -> tuple[list[list[str]], list[str]]:
        rollback_cmds: list[list[str]] = []
        completed_steps: list[dict[str, Any]] = []
        incomplete_notes: list[str] = []

        def _exec(
            kind: str,
            cmd: list[str],
            rb: list[str] | None,
            expected: str,
            restore_name: str,
            missing_note: str = "",
        ) -> None:
            res = _run(cmd, check=False)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                rb_note = ""
                if completed_steps or incomplete_notes:
                    rb_ok, rb_issues = self._guarded_herdr_partial_rollback(
                        workspace_id=workspace_id,
                        tab_id=tab_id,
                        pane_id=pane_id,
                        completed_steps=completed_steps,
                        incomplete_notes=incomplete_notes,
                    )
                    if rb_ok:
                        rb_note = " (rolled back prior rename steps)"
                    else:
                        rb_note = f" (incomplete/skipped rollback: {'; '.join(rb_issues)})"
                raise BstackError(f"Herdr rename failed ({res.returncode}): {shlex.join(cmd)}\n{detail}{rb_note}")
            if rb:
                rollback_cmds.append(rb)
                completed_steps.append({
                    "kind": kind,
                    "rb_cmd": rb,
                    "expected": expected,
                    "restore_name": restore_name,
                })
            elif missing_note:
                incomplete_notes.append(missing_note)

        if new_tab_label and new_tab_label != old_tab_label:
            _exec(
                "tab",
                [self.bin, "tab", "rename", tab_id, new_tab_label],
                [self.bin, "tab", "rename", tab_id, old_tab_label] if old_tab_label else None,
                new_tab_label,
                old_tab_label,
                missing_note=f"tab {tab_id} had no prior label to restore",
            )
        if new_pane_name and has_registered_agent and new_pane_name != old_agent_name:
            _exec(
                "agent",
                [self.bin, "agent", "rename", pane_id, new_pane_name],
                (
                    [self.bin, "agent", "rename", pane_id, old_agent_name]
                    if old_agent_name
                    else [self.bin, "agent", "rename", pane_id, "--clear"]
                ),
                new_pane_name,
                old_agent_name,
            )
        if new_pane_name and new_pane_name != old_pane_label:
            if old_pane_label:
                pane_rb: list[str] | None = [self.bin, "pane", "rename", pane_id, old_pane_label]
                pane_note = ""
            elif pane_label_known:
                pane_rb = [self.bin, "pane", "rename", "--clear", pane_id]
                pane_note = ""
            else:
                pane_rb = None
                pane_note = f"pane {pane_id} prior label field was absent and could not be safely cleared"
            _exec(
                "pane",
                [self.bin, "pane", "rename", pane_id, new_pane_name],
                pane_rb,
                new_pane_name,
                old_pane_label,
                missing_note=pane_note,
            )
        return rollback_cmds, incomplete_notes

    def _reconcile_herdr_rollback(
        self,
        *,
        workspace_id: str,
        tab_id: str,
        pane_id: str,
        retired_tab: str,
        retired_name: str,
        old_tab_label: str,
        old_agent_name: str,
        old_pane_label: str,
        has_registered_agent: bool,
        clean_tab: str,
        clean_name: str,
        create_attempted: bool,
    ) -> tuple[bool, str]:
        """Reconcile live Herdr inventory across all cross-type aliases before rolling back (B02 + B07b + B04s)."""
        try:
            tabs = self._herdr_tabs(workspace_id=workspace_id)
            all_agents = self._try_list_sessions(all_workspaces=True, include_tab_labels=False)
            panes = self._herdr_panes(workspace_id=workspace_id)
        except BstackError as exc:
            return False, f"cannot reconcile live Herdr inventory after failure: {exc}"
        if tabs is None or all_agents is None or panes is None:
            return False, "cannot reconcile live Herdr inventory after failure"

        cur_tab = next((t for t in tabs if str(t.get("tab_id") or "") == tab_id), None)
        if cur_tab is None or str(cur_tab.get("label") or "").strip() != retired_tab:
            return False, f"retiring tab '{tab_id}' no longer holds '{retired_tab}'"
        cur_pane = next((p for p in panes if str(p.get("pane_id") or "") == pane_id), None)
        if cur_pane is None or str(cur_pane.get("tab_id") or "") != tab_id:
            return False, f"retiring pane '{pane_id}' is no longer in tab '{tab_id}'"
        if self._herdr_pane_label(cur_pane) != retired_name:
            return False, f"retiring pane '{pane_id}' no longer holds label '{retired_name}'"
        if has_registered_agent:
            cur_ag = next((a for a in all_agents if a.get("pane_id") == pane_id), None)
            if cur_ag is None or str(cur_ag.get("name") or "").strip() != retired_name:
                return False, f"retiring agent on '{pane_id}' no longer holds name '{retired_name}'"

        other_owners = self._herdr_other_aliases(
            tabs=tabs,
            panes=panes,
            all_agents=all_agents,
            exclude_tab_id=tab_id,
            exclude_pane_id=pane_id,
        )
        names_to_check: list[str] = []
        for nm in (old_tab_label, old_agent_name, old_pane_label):
            if nm and nm.strip():
                names_to_check.append(nm.strip())
        if create_attempted:
            names_to_check.extend([clean_tab, clean_name])

        for nm in names_to_check:
            owner = other_owners.get(nm.lower())
            if owner:
                return False, f"{owner} already owns '{nm}'"

        return True, ""

    def _verify_herdr_clean_before_create(
        self,
        *,
        workspace_id: str,
        clean_tab: str,
        clean_name: str,
        expected_retired_tab_id: str = "",
        expected_retired_pane_id: str = "",
        expected_retired_tab: str = "",
        expected_retired_name: str = "",
        has_registered_agent: bool = False,
    ) -> None:
        """Fail-closed pre-create inventory recheck right before `herdr tab create` (B02)."""
        tabs = self._herdr_tabs(workspace_id=workspace_id)
        all_agents = self._try_list_sessions(all_workspaces=True, include_tab_labels=False)
        panes = self._herdr_panes(workspace_id=workspace_id)
        if tabs is None or all_agents is None or panes is None:
            raise BstackError("Pre-create Herdr inventory verification failed; withholding tab create.")
        if expected_retired_tab_id:
            ret_tab = next((t for t in tabs if str(t.get("tab_id") or "") == expected_retired_tab_id), None)
            if ret_tab is None or (expected_retired_tab and str(ret_tab.get("label") or "").strip() != expected_retired_tab):
                raise BstackError(
                    f"Pre-create Herdr inventory missing expected retired tab '{expected_retired_tab_id}' "
                    f"('{expected_retired_tab}'); withholding tab create."
                )
        if expected_retired_pane_id:
            ret_pane = next((p for p in panes if str(p.get("pane_id") or "") == expected_retired_pane_id), None)
            if ret_pane is None or (expected_retired_name and self._herdr_pane_label(ret_pane) != expected_retired_name):
                raise BstackError(
                    f"Pre-create Herdr inventory missing expected retired pane '{expected_retired_pane_id}' "
                    f"('{expected_retired_name}'); withholding tab create."
                )
            if expected_retired_tab_id and str(ret_pane.get("tab_id") or "") != expected_retired_tab_id:
                raise BstackError(
                    f"Pre-create Herdr inventory shows retired pane '{expected_retired_pane_id}' moved out of "
                    f"tab '{expected_retired_tab_id}'; withholding tab create."
                )
            if has_registered_agent:
                ret_ag = next((a for a in all_agents if str(a.get("pane_id") or "") == expected_retired_pane_id), None)
                if ret_ag is None or (expected_retired_name and str(ret_ag.get("name") or "").strip() != expected_retired_name):
                    raise BstackError(
                        f"Pre-create Herdr inventory missing expected retired agent on '{expected_retired_pane_id}' "
                        f"('{expected_retired_name}'); withholding tab create."
                    )
        owners = self._herdr_other_aliases(tabs=tabs, panes=panes, all_agents=all_agents)
        for cand in (clean_tab, clean_name):
            owner = owners.get(cand.lower())
            if owner:
                raise BstackError(
                    f"Competing Herdr target ({owner}) appeared owning '{cand}' before create; withholding launch."
                )

    def _validate_herdr_rename_target(
        self,
        *,
        ctx: dict[str, Any],
        target: str,
        new_tab: str,
        new_name: str,
    ) -> None:
        if new_tab and not ctx["tab_id"]:
            raise BstackError(f"Could not resolve Herdr tab_id for '{target or 'current'}'.")
        if new_name and not ctx["pane_id"]:
            raise BstackError(f"Could not resolve Herdr pane_id for '{target or 'current'}'.")
        other_map = ctx["other_alias_map"]
        if new_tab and new_tab.lower() in other_map:
            raise BstackError(
                f"Herdr alias '{new_tab}' already owned by {other_map[new_tab.lower()]}; choose a unique name."
            )
        if new_name and new_name.lower() in other_map:
            raise BstackError(
                f"Herdr alias '{new_name}' already owned by {other_map[new_name.lower()]}; choose a unique name."
            )

    def rename(
        self,
        *,
        target: str = "",
        tab_label: str = "",
        name: str = "",
        workspace_id: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        new_tab = tab_label.strip()
        new_name = validate_agent_name(name.strip()) if name.strip() else ""
        if not new_tab and not new_name:
            raise BstackError("Specify at least one of --tab-label or --name.")
        if new_name and new_name.lower() in (BOARD_PANE_LABEL, "shell"):
            raise BstackError(f"Cannot assign reserved name '{new_name}' via rename.")

        if dry_run:
            try:
                ctx = self._resolve_herdr_rename_context(
                    target=target,
                    workspace_id=workspace_id,
                    require_pane=bool(new_name),
                    for_handoff=False,
                )
            except _HostUnavailableError:
                if target:
                    tab_ref = target if HERDR_TAB_ID_RE.match(target) else f"<tab-of:{target}>"
                    pane_ref = target if HERDR_PANE_ID_RE.match(target) else f"<pane-of:{target}>"
                else:
                    tab_ref = self.env.get("HERDR_TAB_ID") or "<current-tab>"
                    pane_ref = self.env.get("HERDR_PANE_ID") or "<current-pane>"
                planned: list[list[str]] = []
                if new_tab:
                    planned.append([self.bin, "tab", "rename", tab_ref, new_tab])
                if new_name:
                    planned.append([self.bin, "agent", "rename", pane_ref, new_name])
                    planned.append([self.bin, "pane", "rename", pane_ref, new_name])
                return {
                    "host": "herdr",
                    "status": "dry-run",
                    "live_discovery": False,
                    "tab_id": tab_ref,
                    "pane_id": pane_ref if new_name else "",
                    "tab_label": new_tab,
                    "name": new_name,
                    "planned_commands": [shlex.join(c) for c in planned],
                }

            self._validate_herdr_rename_target(ctx=ctx, target=target, new_tab=new_tab, new_name=new_name)
            planned = self._plan_herdr_rename_cmds(
                tab_id=ctx["tab_id"],
                pane_id=ctx["pane_id"],
                new_tab_label=new_tab,
                new_pane_name=new_name,
                old_tab_label=ctx["old_tab_label"],
                has_registered_agent=ctx["has_registered_agent"],
                old_agent_name=ctx["old_agent_name"],
                old_pane_label=ctx["old_pane_label"],
            )
            return {
                "host": "herdr",
                "status": "dry-run",
                "live_discovery": True,
                "workspace_id": ctx["workspace_id"],
                "tab_id": ctx["tab_id"],
                "pane_id": ctx["pane_id"],
                "old_tab_label": ctx["old_tab_label"],
                "tab_label": new_tab or ctx["old_tab_label"],
                "old_name": ctx["old_agent_name"] or ctx["old_pane_label"],
                "name": new_name or ctx["old_agent_name"] or ctx["old_pane_label"],
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        ctx = self._resolve_herdr_rename_context(
            target=target,
            workspace_id=workspace_id,
            require_pane=bool(new_name),
            for_handoff=False,
        )
        self._validate_herdr_rename_target(ctx=ctx, target=target, new_tab=new_tab, new_name=new_name)

        self._apply_herdr_rename(
            workspace_id=ctx["workspace_id"],
            tab_id=ctx["tab_id"],
            pane_id=ctx["pane_id"],
            new_tab_label=new_tab,
            new_pane_name=new_name,
            old_tab_label=ctx["old_tab_label"],
            has_registered_agent=ctx["has_registered_agent"],
            old_agent_name=ctx["old_agent_name"],
            old_pane_label=ctx["old_pane_label"],
            pane_label_known=ctx["pane_label_known"],
        )
        return {
            "host": "herdr",
            "status": "renamed",
            "workspace_id": ctx["workspace_id"],
            "tab_id": ctx["tab_id"],
            "pane_id": ctx["pane_id"],
            "old_tab_label": ctx["old_tab_label"],
            "tab_label": new_tab or ctx["old_tab_label"],
            "old_name": ctx["old_agent_name"] or ctx["old_pane_label"],
            "name": new_name or ctx["old_agent_name"] or ctx["old_pane_label"],
        }

    def handoff(
        self,
        *,
        cwd: str,
        role: str,
        runner: str,
        runner_args: list[str],
        label: str = "",
        from_target: str = "",
        workspace_id: str = "",
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        boot_prompt = prompt or skill_invocation(runner, "bstack-control", role)

        if dry_run:
            try:
                ctx = self._resolve_herdr_rename_context(
                    target=from_target,
                    workspace_id=workspace_id,
                    require_pane=True,
                    for_handoff=True,
                )
            except _HostUnavailableError:
                base = derive_coordinator_base(explicit_label=label, role=role, cwd=cwd)
                clean_tab = format_tab_label(base, "ctrl")
                clean_name = sanitize_agent_name(clean_tab, f"ctrl-{role}")
                retired_tab, retired_name = choose_retired_coordinator_names(
                    base=base,
                    clean_tab_label=clean_tab,
                    clean_pane_name=clean_name,
                    occupied_tab_labels=set(),
                    occupied_pane_names=set(),
                )
                ws_hint = workspace_id or (
                    from_target.split(":", 1)[0]
                    if (HERDR_PANE_ID_RE.match(from_target) or HERDR_TAB_ID_RE.match(from_target))
                    else self.env.get("HERDR_WORKSPACE_ID", "")
                )
                if from_target:
                    tab_ref = from_target if HERDR_TAB_ID_RE.match(from_target) else f"<tab-of:{from_target}>"
                    pane_ref = from_target if HERDR_PANE_ID_RE.match(from_target) else f"<pane-of:{from_target}>"
                else:
                    tab_ref = self.env.get("HERDR_TAB_ID") or "<current-tab>"
                    pane_ref = self.env.get("HERDR_PANE_ID") or "<current-pane>"
                rename_cmds = [
                    [self.bin, "tab", "rename", tab_ref, retired_tab],
                    [self.bin, "agent", "rename", pane_ref, retired_name],
                    [self.bin, "pane", "rename", pane_ref, retired_name],
                ]
                sp_plan = self.spawn(
                    cwd=cwd,
                    label=clean_tab,
                    name=clean_name,
                    runner=runner,
                    runner_args=runner_args,
                    workspace_id=ws_hint,
                    first_prompt=first_prompt,
                    prompt=boot_prompt,
                    wait=wait,
                    timeout_ms=timeout_ms,
                    report_file=report_file,
                    dry_run=True,
                    strict_cross_type_check=True,
                )
                return {
                    "host": "herdr",
                    "status": "dry-run",
                    "live_discovery": False,
                    "role": role,
                    "base": base,
                    "workspace_id": ws_hint,
                    "label": clean_tab,
                    "name": clean_name,
                    "runner": runner,
                    "retired_tab_id": tab_ref,
                    "retired_pane_id": pane_ref,
                    "retired_label": retired_tab,
                    "retired_name": retired_name,
                    "planned_commands": [shlex.join(c) for c in rename_cmds] + list(sp_plan.get("planned_commands") or []),
                }

            ws_label = self._herdr_workspace_label(ctx["workspace_id"])
            base = derive_coordinator_base(
                explicit_label=label,
                tab_label=ctx["old_tab_label"],
                pane_name=ctx["old_agent_name"] or ctx["old_pane_label"],
                role=role,
                cwd=cwd,
                workspace_label=ws_label,
            )
            clean_tab = format_tab_label(base, "ctrl")
            clean_name = sanitize_agent_name(clean_tab, f"ctrl-{role}")
            retired_tab, retired_name = choose_retired_coordinator_names(
                base=base,
                clean_tab_label=clean_tab,
                clean_pane_name=clean_name,
                occupied_tab_labels=ctx["other_all_aliases"],
                occupied_pane_names=ctx["other_all_aliases"],
            )
            rename_cmds = self._plan_herdr_rename_cmds(
                tab_id=ctx["tab_id"],
                pane_id=ctx["pane_id"],
                new_tab_label=retired_tab,
                new_pane_name=retired_name,
                old_tab_label=ctx["old_tab_label"],
                has_registered_agent=ctx["has_registered_agent"],
                old_agent_name=ctx["old_agent_name"],
                old_pane_label=ctx["old_pane_label"],
            )
            sp_plan = self.spawn(
                cwd=cwd,
                label=clean_tab,
                name=clean_name,
                runner=runner,
                runner_args=runner_args,
                workspace_id=ctx["workspace_id"],
                first_prompt=first_prompt,
                prompt=boot_prompt,
                wait=wait,
                timeout_ms=timeout_ms,
                report_file=report_file,
                dry_run=True,
                strict_cross_type_check=True,
            )
            return {
                "host": "herdr",
                "status": "dry-run",
                "live_discovery": True,
                "role": role,
                "base": base,
                "workspace_id": ctx["workspace_id"],
                "label": clean_tab,
                "name": clean_name,
                "runner": runner,
                "retired_tab_id": ctx["tab_id"],
                "retired_pane_id": ctx["pane_id"],
                "retired_from_label": ctx["old_tab_label"],
                "retired_from_name": ctx["old_agent_name"] or ctx["old_pane_label"],
                "retired_label": retired_tab,
                "retired_name": retired_name,
                "planned_commands": [shlex.join(c) for c in rename_cmds] + list(sp_plan.get("planned_commands") or []),
            }

        self.ensure_available()
        ctx = self._resolve_herdr_rename_context(
            target=from_target,
            workspace_id=workspace_id,
            require_pane=True,
            for_handoff=True,
        )
        ws = ctx["workspace_id"]
        tab_id = ctx["tab_id"]
        pane_id = ctx["pane_id"]
        ws_label = self._herdr_workspace_label(ws)
        base = derive_coordinator_base(
            explicit_label=label,
            tab_label=ctx["old_tab_label"],
            pane_name=ctx["old_agent_name"] or ctx["old_pane_label"],
            role=role,
            cwd=cwd,
            workspace_label=ws_label,
        )
        clean_tab = format_tab_label(base, "ctrl")
        clean_name = sanitize_agent_name(clean_tab, f"ctrl-{role}")
        retired_tab, retired_name = choose_retired_coordinator_names(
            base=base,
            clean_tab_label=clean_tab,
            clean_pane_name=clean_name,
            occupied_tab_labels=ctx["other_all_aliases"],
            occupied_pane_names=ctx["other_all_aliases"],
        )

        rollback_cmds, incomplete_rb_notes = self._apply_herdr_rename(
            workspace_id=ws,
            tab_id=tab_id,
            pane_id=pane_id,
            new_tab_label=retired_tab,
            new_pane_name=retired_name,
            old_tab_label=ctx["old_tab_label"],
            has_registered_agent=ctx["has_registered_agent"],
            old_agent_name=ctx["old_agent_name"],
            old_pane_label=ctx["old_pane_label"],
            pane_label_known=ctx["pane_label_known"],
        )

        create_attempted = False
        first_prompt_submitted = False
        boot_submitted = False
        fresh_spawned: dict[str, Any] = {}

        def _mark_create_attempt() -> None:
            nonlocal create_attempted
            create_attempted = True

        def _mark_first_prompt_submitted(_info: dict[str, Any]) -> None:
            nonlocal first_prompt_submitted
            first_prompt_submitted = True

        def _mark_submitted(_info: dict[str, Any]) -> None:
            nonlocal boot_submitted
            boot_submitted = True

        try:
            self._verify_herdr_clean_before_create(
                workspace_id=ws,
                clean_tab=clean_tab,
                clean_name=clean_name,
                expected_retired_tab_id=tab_id,
                expected_retired_pane_id=pane_id,
                expected_retired_tab=retired_tab,
                expected_retired_name=retired_name,
                has_registered_agent=ctx["has_registered_agent"],
            )
            res = self.spawn(
                cwd=cwd,
                label=clean_tab,
                name=clean_name,
                runner=runner,
                runner_args=runner_args,
                workspace_id=ws,
                first_prompt=first_prompt,
                prompt=boot_prompt,
                wait=wait,
                timeout_ms=timeout_ms,
                report_file=report_file,
                dry_run=False,
                on_create_attempt=_mark_create_attempt,
                on_spawned=lambda info: fresh_spawned.update(info),
                on_first_prompt_submitted=_mark_first_prompt_submitted,
                on_submitted=_mark_submitted,
                prefer_native_wait=True,
                strict_cross_type_check=True,
            )
        except BstackError as exc:
            if fresh_spawned:
                ft = fresh_spawned.get("tab_id", "")
                fp = fresh_spawned.get("pane_id", "")
                if isinstance(exc, _OwnershipLostError):
                    flags = []
                    if first_prompt_submitted:
                        flags.append("first_prompt_submitted=true")
                    if exc.draft_pasted:
                        flags.append("draft_pasted=true")
                    flags.append("submitted=false")
                    raise BstackError(
                        f"Handoff renamed retiring coordinator ({tab_id}/{pane_id}) to '{retired_tab}' / '{retired_name}' "
                        f"and created fresh tab '{clean_tab}' ({ft}/{fp}), but lost coordinator ownership before delivery "
                        f"({', '.join(flags)}): {exc}. "
                        "Do not send the boot prompt to this displaced pane; inspect the active coordinator tab instead."
                    ) from exc
                if boot_submitted:
                    raise BstackError(
                        f"Handoff renamed retiring coordinator ({tab_id}/{pane_id}) to '{retired_tab}' / '{retired_name}' "
                        f"and launched fresh tab '{clean_tab}' ({ft}/{fp}); boot prompt was ALREADY SUBMITTED "
                        f"(submitted=true), but waiting for settlement failed/timed out: {exc}. "
                        f"Inspect the fresh pane with 'bstack-host read {fp}' — do not replay the boot prompt "
                        "or close the fresh tab solely due to wait timeout."
                    ) from exc
                if first_prompt_submitted:
                    raise BstackError(
                        f"Handoff renamed retiring coordinator ({tab_id}/{pane_id}) to '{retired_tab}' / '{retired_name}' "
                        f"and created fresh tab '{clean_tab}' ({ft}/{fp}); first prompt was ALREADY SUBMITTED "
                        f"(first_prompt_submitted=true), while boot prompt was NOT sent (submitted=false): {exc}. "
                        f"Inspect the fresh pane with 'bstack-host read {fp}' — do not replay the first prompt or "
                        "blindly close the fresh tab; send the boot prompt only after confirming first-prompt settlement."
                    ) from exc
                raise BstackError(
                    f"Handoff renamed retiring coordinator ({tab_id}/{pane_id}) to '{retired_tab}' / '{retired_name}', "
                    f"and created fresh tab '{clean_tab}' ({ft}/{fp}), "
                    f"which then failed before boot prompt submission: {exc}. "
                    "Inspect or close the failed fresh tab before retrying."
                ) from exc

            can_rb, conflict_reason = self._reconcile_herdr_rollback(
                workspace_id=ws,
                tab_id=tab_id,
                pane_id=pane_id,
                retired_tab=retired_tab,
                retired_name=retired_name,
                old_tab_label=ctx["old_tab_label"],
                old_agent_name=ctx["old_agent_name"],
                old_pane_label=ctx["old_pane_label"],
                has_registered_agent=ctx["has_registered_agent"],
                clean_tab=clean_tab,
                clean_name=clean_name,
                create_attempted=create_attempted,
            )
            if not can_rb:
                raise BstackError(
                    f"Handoff spawn failed and preserved retiring coordinator ({tab_id}/{pane_id}) as "
                    f"'{retired_tab}' / '{retired_name}' (skipped rollback: {conflict_reason}): {exc}"
                ) from exc

            rb_ok, rb_errs = _run_rollback(rollback_cmds)
            orig_desc = ctx["old_tab_label"] or ctx["old_agent_name"] or pane_id
            if rb_ok and not incomplete_rb_notes:
                raise BstackError(
                    f"Handoff spawn failed before creating fresh tab; rolled back retiring coordinator "
                    f"to '{orig_desc}': {exc}"
                ) from exc
            all_issues = [*rb_errs, *incomplete_rb_notes]
            raise BstackError(
                f"Handoff spawn failed before creating fresh tab AND rollback was incomplete ({'; '.join(all_issues)}); "
                f"retiring coordinator may remain '{retired_tab}' / '{retired_name}': {exc}"
            ) from exc

        res.update({
            "role": role,
            "base": base,
            "retired_tab_id": tab_id,
            "retired_pane_id": pane_id,
            "retired_from_label": ctx["old_tab_label"],
            "retired_from_name": ctx["old_agent_name"] or ctx["old_pane_label"],
            "retired_label": retired_tab,
            "retired_name": retired_name,
        })
        if res.get("status") == "blocked" or res.get("state") == "blocked":
            pstage = str(res.get("prompt_stage") or "startup")
            if res.get("submitted"):
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    "paused on an approval prompt after boot prompt submission (submitted=true). "
                    "Approve it directly in the Herdr tab; do not replay the boot prompt."
                )
            elif res.get("first_prompt_submitted"):
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    f"paused on an approval prompt during {pstage} after first prompt submission "
                    "(first_prompt_submitted=true, submitted=false). Approve it directly in the Herdr tab, "
                    "do not replay the first prompt, then send only the withheld boot prompt once settled."
                )
            else:
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    f"paused on a trust/approval prompt during {pstage} before boot prompt delivery "
                    "(submitted=false, draft_pasted=false). Approve it directly in the Herdr tab, inspect with "
                    "read, then send any withheld first prompt / boot prompt only if missing."
                )
        return res

    def _herdr_tabs(self, workspace_id: str = "", timeout_s: float | None = 5.0) -> list[dict[str, Any]] | None:
        cmd = [self.bin, "tab", "list", *(["--workspace", workspace_id] if workspace_id else [])]
        res = _run(cmd, check=False, timeout_s=timeout_s)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return None
        tabs = (data.get("result") or {}).get("tabs") if isinstance(data, dict) else None
        if tabs is None and isinstance(data, dict):
            tabs = data.get("tabs")
        if not isinstance(tabs, list):
            return None
        return [t for t in tabs if isinstance(t, dict)]

    def _herdr_tab_label_map(self, workspace_id: str = "", timeout_s: float | None = 5.0) -> dict[str, str] | None:
        tabs = self._herdr_tabs(workspace_id=workspace_id, timeout_s=timeout_s)
        if tabs is None:
            return None
        out: dict[str, str] = {}
        for t in tabs:
            tid = str(t.get("tab_id") or "")
            lbl = str(t.get("label") or "")
            if tid and lbl:
                out[tid] = lbl
        return out

    def _herdr_panes_in_tab_checked(
        self,
        tab_id: str,
        workspace_id: str = "",
        timeout_s: float | None = 5.0,
    ) -> list[dict[str, Any]] | None:
        if not tab_id:
            return None
        cmd = [self.bin, "pane", "list", *(["--workspace", workspace_id] if workspace_id else [])]
        res = _run(cmd, check=False, timeout_s=timeout_s)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return None
        panes = (data.get("result") or {}).get("panes") if isinstance(data, dict) else None
        if panes is None and isinstance(data, dict):
            panes = data.get("panes")
        if not isinstance(panes, list):
            return None
        return [p for p in panes if isinstance(p, dict) and str(p.get("tab_id") or "") == tab_id]

    @staticmethod
    def _is_herdr_board_pane(pane: dict[str, Any]) -> bool:
        candidates = (
            pane.get("label"),
            pane.get("pane_label"),
            pane.get("title"),
            pane.get("name"),
            pane.get("terminal_title_stripped"),
            pane.get("terminal_title"),
        )
        return any(str(c or "").strip().lower() == BOARD_PANE_LABEL for c in candidates)

    def _normalize_herdr_agents(
        self,
        raw: Any,
        ws_filter: str,
        tab_labels: dict[str, str] | None,
    ) -> list[dict[str, str]]:
        tmap = tab_labels or {}
        items: list[dict[str, str]] = []
        for a in raw or []:
            if not isinstance(a, dict):
                continue
            ws = str(a.get("workspace_id") or "")
            if ws_filter and ws and ws != ws_filter:
                continue
            name = str(a.get("name") or a.get("agent_name") or a.get("pane_id") or "")
            tid = str(a.get("tab_id") or "")
            real_tab_label = str(tmap.get(tid) or a.get("tab_label") or "")
            items.append({
                "host": "herdr",
                "name": name,
                "label": real_tab_label or name,
                "tab_label": real_tab_label,
                "runner": str(a.get("agent") or a.get("kind") or a.get("agent_kind") or ""),
                "state": str(a.get("agent_status") or a.get("status") or "unknown"),
                "pane_id": str(a.get("pane_id") or ""),
                "tab_id": tid,
                "workspace_id": ws,
            })
        return items

    def list_sessions(
        self,
        workspace_id: str = "",
        all_workspaces: bool = False,
        all_panes: bool = False,
        timeout_s: float | None = None,
    ) -> list[dict[str, str]]:
        del all_panes
        self.ensure_available()
        data = _parse_json(_run([self.bin, "agent", "list"], timeout_s=timeout_s).stdout, "herdr agent list")
        raw = (data.get("result") or {}).get("agents")
        if raw is None:
            raw = data.get("agents") if isinstance(data, dict) else []
        ws_filter = "" if all_workspaces else (workspace_id or self.env.get("HERDR_WORKSPACE_ID", ""))
        tmap = self._herdr_tab_label_map(workspace_id=ws_filter, timeout_s=timeout_s or 5.0)
        return self._normalize_herdr_agents(raw, ws_filter, tmap)

    def _parse_status(self, raw: str) -> str:
        try:
            payload = json.loads(raw)
            res = payload.get("result") or {}
            agent = res.get("agent") if isinstance(res.get("agent"), dict) else {}
            for cand in (
                agent.get("agent_status"),
                agent.get("status"),
                res.get("agent_status"),
                res.get("status"),
            ):
                if isinstance(cand, str) and cand:
                    return cand
        except Exception:
            pass
        return ""

    _HERDR_WAIT_TIMEOUT_RE = re.compile(
        r"\b(timed\s+out|wait\s+timeout|wait_timeout|deadline\s+exceeded)\b",
        re.IGNORECASE,
    )

    @classmethod
    def _is_herdr_wait_timeout(cls, res: subprocess.CompletedProcess[str]) -> bool:
        """Recognize only genuine Herdr wait-expiry responses (never arbitrary command failures)."""
        if res.returncode == 2:
            return False
        for stream in (res.stdout, res.stderr):
            raw = (stream or "").strip()
            if not raw or not raw.startswith("{"):
                continue
            try:
                obj = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(obj, dict) and isinstance(obj.get("error"), dict):
                code = str(obj["error"].get("code") or "").strip().lower()
                msg = str(obj["error"].get("message") or "").strip()
                if code in ("timeout", "wait_timeout", "timed_out", "deadline_exceeded"):
                    return True
                if code:
                    return False
                return bool(cls._HERDR_WAIT_TIMEOUT_RE.search(msg))
        detail = (res.stderr or res.stdout or "").strip()
        if not detail:
            return False
        return bool(cls._HERDR_WAIT_TIMEOUT_RE.search(detail))

    def _wait_after_submit(
        self,
        *,
        target: str,
        deadline: float | None,
        report_file: str = "",
        initial_report_sig: tuple[int, int] | None = None,
    ) -> str:
        """Wait for a submitted Herdr prompt using only supported CLI states and turn-start / fresh-report evidence (B05-H)."""
        def _rem_ms() -> int | None:
            if deadline is None:
                return None
            rem = int((deadline - time.monotonic()) * 1000)
            if rem <= 0:
                raise BstackError(f"Timed out waiting for Herdr agent '{target}' (settled)")
            return rem

        def _has_fresh_report() -> bool:
            if not report_file:
                return False
            sig = self._report_sig(report_file)
            if sig is None:
                return False
            return initial_report_sig is None or sig != initial_report_sig

        def _settle_after_fresh_report() -> str:
            if deadline is None or (deadline - time.monotonic()) > 0.01:
                res = self.wait(target=target, until="settled", timeout_ms=_rem_ms())
                st = str(res.get("state") or "")
                if st in ("idle", "done", "blocked"):
                    return st
                raise BstackError(f"Herdr wait returned unresolved state '{st or 'unknown'}' for '{target}'.")
            g_res = _run([self.bin, "agent", "get", target], check=False)
            if g_res.returncode == 0 and g_res.stdout.strip():
                g_st = self._parse_status(g_res.stdout)
                if g_st in ("idle", "done", "blocked"):
                    return g_st
                raise BstackError(
                    f"Timed out waiting for Herdr agent '{target}' to settle (last state: '{g_st or 'unknown'}')."
                )
            raise BstackError(f"Timed out waiting for Herdr agent '{target}' (settled)")

        if _has_fresh_report():
            return _settle_after_fresh_report()

        while True:
            rem = _rem_ms()
            if report_file:
                slice_ms = min(rem, 250) if rem is not None else 250
                t_args = ["--timeout", str(max(1, slice_ms))]
            else:
                slice_ms = rem
                t_args = ["--timeout", str(rem)] if rem is not None else []
            t0 = time.monotonic()
            w_res = _run(
                [self.bin, "agent", "wait", target, "--until", "working", "--until", "blocked", *t_args],
                check=False,
            )
            if w_res.returncode == 0:
                w_st = self._parse_status(w_res.stdout)
                if w_st in IMMEDIATE_SETTLED_STATES:
                    return w_st
                if w_st == "working":
                    res2 = self.wait(target=target, until="settled", timeout_ms=_rem_ms())
                    st2 = str(res2.get("state") or "")
                    if st2 in ("idle", "done", "blocked"):
                        return st2
                    raise BstackError(f"Herdr wait returned unresolved state '{st2 or 'unknown'}' for '{target}'.")
                raise BstackError(
                    f"Herdr wait for turn start returned unexpected state '{w_st or 'unknown'}' for '{target}'."
                )

            detail = (w_res.stderr or w_res.stdout).strip()
            if not self._is_herdr_wait_timeout(w_res):
                raise BstackError(f"Herdr wait failed for '{target}' ({w_res.returncode}): {detail}")
            if _has_fresh_report():
                return _settle_after_fresh_report()
            if not report_file or (deadline is not None and time.monotonic() >= deadline):
                raise BstackError(
                    f"Timed out waiting for Herdr agent '{target}' to start working after submission: {detail}"
                )
            elapsed = time.monotonic() - t0
            if slice_ms is not None and elapsed < (slice_ms / 2000.0):
                nap = 0.05 if deadline is None else min(0.05, max(0.0, deadline - time.monotonic()))
                if nap > 0:
                    time.sleep(nap)

    def send(
        self,
        *,
        target: str,
        text: str,
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
        runner: str = "",
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        require_idle: bool = False,
        require_settled: bool = False,
    ) -> dict[str, Any]:
        del workspace_id, runner
        self.ensure_available()
        if require_idle or require_settled:
            cur_res = _run([self.bin, "agent", "get", target], check=False)
            if cur_res.returncode == 0 and cur_res.stdout.strip():
                cur_st = self._parse_status(cur_res.stdout)
                if require_settled:
                    if cur_st == "blocked":
                        return {
                            "host": "herdr",
                            "target": target,
                            "status": "blocked",
                            "state": "blocked",
                            "submitted": False,
                        }
                    if cur_st not in ("idle", "done"):
                        raise BstackError(
                            f"Refusing to send to Herdr agent '{target}': expected idle/done state, observed '{cur_st or 'unknown'}'."
                        )
                elif cur_st in ("working", "done", "error", "exited"):
                    raise BstackError(
                        f"Refusing to send to Herdr agent '{target}': state changed to '{cur_st}' before send."
                    )
            elif require_settled:
                detail = (cur_res.stderr or cur_res.stdout).strip()
                raise BstackError(
                    f"Refusing to send to Herdr agent '{target}': could not verify settled state ({detail or cur_res.returncode})."
                )
        initial_report_sig = self._report_sig(report_file)
        split_submit_wait = bool(wait and on_submitted is not None)
        cmd = self._prompt_cmd(target, text, False if split_submit_wait else wait, None if split_submit_wait else timeout_ms)
        res = _run(cmd, check=False)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()
            code = self._parse_herdr_error_code(detail)
            if code in ("agent_blocked", "agent_not_ready") or "agent_blocked" in detail or "agent_not_ready" in detail:
                return {"host": "herdr", "target": target, "status": "blocked", "state": "blocked", "submitted": False}
            raise BstackError(f"Command failed ({res.returncode}): {shlex.join(cmd)}\n{detail}")
        if on_submitted is not None:
            on_submitted({"host": "herdr", "target": target})
        if split_submit_wait:
            deadline = (time.monotonic() + timeout_ms / 1000.0) if timeout_ms is not None else None
            st = self._wait_after_submit(
                target=target,
                deadline=deadline,
                report_file=report_file,
                initial_report_sig=initial_report_sig,
            )
        else:
            st = self._parse_status(res.stdout) if wait else "sent"
            if wait and not st:
                st = "done"
        return {
            "host": "herdr",
            "target": target,
            "status": "blocked" if st == "blocked" else ("settled" if wait else "sent"),
            "state": st,
            "submitted": True,
        }

    def wait(
        self,
        *,
        target: str,
        until: str = "settled",
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
        settle_debounce_s: float = 0.0,
        runner: str = "",
    ) -> dict[str, Any]:
        del report_file, workspace_id, runner
        self.ensure_available()

        def _timeout_args(deadline: float | None) -> list[str]:
            if deadline is None:
                return []
            rem_ms = max(1, int((deadline - time.monotonic()) * 1000))
            return ["--timeout", str(rem_ms)]

        deadline = (time.monotonic() + timeout_ms / 1000.0) if timeout_ms is not None else None
        if until == "working-then-settled":
            w_res = _run(
                [
                    self.bin, "agent", "wait", target,
                    "--until", "working", "--until", "blocked",
                    *_timeout_args(deadline),
                ]
            )
            w_state = self._parse_status(w_res.stdout)
            if w_state in IMMEDIATE_SETTLED_STATES:
                return {"host": "herdr", "target": target, "state": w_state}
            res = _run([self.bin, "agent", "wait", target, *_timeout_args(deadline)])
        elif until == "settled":
            res = _run([self.bin, "agent", "wait", target, *_timeout_args(deadline)])
        elif until in ("working", "idle", "done", "blocked"):
            res = _run([self.bin, "agent", "wait", target, "--until", until, *_timeout_args(deadline)])
        else:
            raise BstackError(f"Unsupported --until state '{until}'")

        state = self._parse_status(res.stdout) or until
        if until in ("settled", "working-then-settled") and settle_debounce_s > 0:
            while state not in IMMEDIATE_SETTLED_STATES:
                deb_ms = max(1, int(settle_debounce_s * 1000))
                if deadline is not None:
                    rem_ms = int((deadline - time.monotonic()) * 1000)
                    if rem_ms <= 0:
                        break
                    deb_ms = min(deb_ms, rem_ms)
                deb_cmd = [
                    self.bin, "agent", "wait", target,
                    "--until", "working", "--until", "blocked",
                    "--timeout", str(deb_ms),
                ]
                rework = _run(deb_cmd, check=False)
                if rework.returncode == 0:
                    w_state = self._parse_status(rework.stdout)
                    if w_state in IMMEDIATE_SETTLED_STATES:
                        state = w_state
                        break
                    res = _run([self.bin, "agent", "wait", target, *_timeout_args(deadline)])
                    state = self._parse_status(res.stdout) or "settled"
                    continue
                if not self._is_herdr_wait_timeout(rework):
                    detail = (rework.stderr or rework.stdout).strip()
                    raise BstackError(f"Command failed ({rework.returncode}): {shlex.join(deb_cmd)}\n{detail}")
                cur_res = _run([self.bin, "agent", "get", target], check=False)
                if cur_res.returncode != 0:
                    detail = (cur_res.stderr or cur_res.stdout).strip()
                    raise BstackError(
                        f"Failed to verify Herdr agent '{target}' status after debounce ({cur_res.returncode}): {detail}"
                    )
                cur_st = self._parse_status(cur_res.stdout)
                if cur_st == "working":
                    res = _run([self.bin, "agent", "wait", target, *_timeout_args(deadline)])
                    state = self._parse_status(res.stdout) or "settled"
                    continue
                if cur_st:
                    state = cur_st
                break

        return {"host": "herdr", "target": target, "state": state}

    def _herdr_read_screen(self, target: str, *, mode: str = "recent", lines: int = 40) -> str:
        if mode == "visible":
            return _run([self.bin, "agent", "read", target, "--source", "visible"]).stdout
        res = _run(
            [self.bin, "agent", "read", target, "--source", "recent-unwrapped", "--lines", str(lines)],
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
        return _run([self.bin, "agent", "read", target, "--source", "visible"]).stdout

    @staticmethod
    def _extract_herdr_agent_identity(
        agent: dict[str, Any],
    ) -> tuple[str, int, str, tuple[str, str] | None]:
        """Extract (runner, pid, cwd, session_ref) from a Herdr AgentInfo record."""
        sref_raw = agent.get("agent_session")
        sref_agent = ""
        session_ref: tuple[str, str] | None = None
        if isinstance(sref_raw, dict):
            sk = str(sref_raw.get("kind") or "").strip().lower()
            sv = str(sref_raw.get("value") or "").strip()
            sref_agent = str(sref_raw.get("agent") or "").strip()
            if sk in ("id", "path") and sv:
                session_ref = (sk, sv)
        runner = ""
        for r_cand in (
            agent.get("agent"),
            agent.get("display_agent"),
            agent.get("kind"),
            agent.get("agent_kind"),
            agent.get("runner"),
            sref_agent,
        ):
            runner = normalize_transcript_runner(str(r_cand or ""))
            if runner:
                break
        agent_cwd = str(agent.get("cwd") or agent.get("working_dir") or "").strip()
        try:
            pid = int(agent.get("pid") or 0)
            if pid < 0:
                pid = 0
        except (TypeError, ValueError):
            pid = 0
        return runner, pid, agent_cwd, session_ref

    def _try_raw_herdr_agents(self) -> list[dict[str, Any]] | None:
        try:
            res = _run([self.bin, "agent", "list"], check=False, timeout_s=5.0)
        except (BstackError, OSError):
            return None
        if res.returncode != 0 or not res.stdout.strip():
            return None
        try:
            data = json.loads(res.stdout)
        except (json.JSONDecodeError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        res_obj = data.get("result")
        raw = res_obj.get("agents") if isinstance(res_obj, dict) else None
        if raw is None:
            raw = data.get("agents")
        if not isinstance(raw, list):
            return None
        return [a for a in raw if isinstance(a, dict)]

    def read(
        self,
        *,
        target: str,
        mode: str = "recent",
        lines: int = 40,
        workspace_id: str = "",
        turns: int = 4,
        max_chars: int = 4000,
        cwd: str = "",
    ) -> str:
        self.ensure_available()
        if mode == "transcript":
            runner = ""
            pid = 0
            agent_cwd = ""
            session_ref: tuple[str, str] | None = None
            got_agent = False
            try:
                get_res = _run([self.bin, "agent", "get", target], check=False, timeout_s=5.0)
            except (BstackError, OSError):
                get_res = None
            if get_res is not None and get_res.returncode == 0 and get_res.stdout.strip():
                try:
                    data = json.loads(get_res.stdout)
                except (json.JSONDecodeError, ValueError):
                    data = None
                if isinstance(data, dict):
                    res_obj = data.get("result")
                    if isinstance(res_obj, dict):
                        agent = res_obj.get("agent") if isinstance(res_obj.get("agent"), dict) else res_obj
                    else:
                        agent = {}
                    if isinstance(agent, dict) and agent:
                        runner, pid, agent_cwd, session_ref = self._extract_herdr_agent_identity(agent)
                        got_agent = bool(runner or session_ref)
            if not got_agent:
                ws_scope = workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
                raw_agents = self._try_raw_herdr_agents()
                matches: list[dict[str, Any]] = []
                for a in raw_agents or []:
                    aws = str(a.get("workspace_id") or "")
                    if ws_scope and aws and aws != ws_scope:
                        continue
                    if target in (
                        str(a.get("name") or ""),
                        str(a.get("agent_name") or ""),
                        str(a.get("pane_id") or ""),
                    ):
                        matches.append(a)
                if len(matches) == 1:
                    runner, pid, agent_cwd, session_ref = self._extract_herdr_agent_identity(matches[0])
            cwd_hints = [c for c in (agent_cwd, cwd) if c]
            text, reason = read_target_transcript(
                runner=runner,
                pid=pid,
                cwd_hints=cwd_hints,
                session_ref=session_ref,
                turns=turns,
                max_chars=max_chars,
                env=self.env,
            )
            if text is not None:
                return text
            screen = _sanitize_utf8_text(self._herdr_read_screen(target, mode="recent", lines=lines))
            return f"[transcript unavailable ({reason}); falling back to screen tail]\n{screen}"
        return self._herdr_read_screen(target, mode=mode, lines=lines)

    def _try_list_sessions(
        self,
        workspace_id: str = "",
        all_workspaces: bool = False,
        *,
        include_tab_labels: bool = True,
    ) -> list[dict[str, str]] | None:
        raw = self._try_raw_herdr_agents()
        if raw is None:
            return None
        ws_filter = "" if all_workspaces else (workspace_id or self.env.get("HERDR_WORKSPACE_ID", ""))
        tmap = self._herdr_tab_label_map(workspace_id=ws_filter) if include_tab_labels else None
        return self._normalize_herdr_agents(raw, ws_filter, tmap)

    def _find_herdr_tabs_by_label(self, target_label: str, workspace_id: str = "") -> list[dict[str, str]]:
        """Locate Herdr tabs by REAL tab label only (never synthesized from agent names)."""
        want = target_label.strip().lower()
        ws_filter = workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
        tabs = self._herdr_tabs(workspace_id=ws_filter)
        if tabs is not None:
            matches: list[dict[str, str]] = []
            for t in tabs:
                tws = str(t.get("workspace_id") or "")
                if workspace_id and tws and tws != workspace_id:
                    continue
                if str(t.get("label") or "").strip().lower() == want:
                    matches.append({
                        "tab_id": str(t.get("tab_id") or ""),
                        "workspace_id": tws,
                        "label": str(t.get("label") or ""),
                    })
            return [m for m in matches if m["tab_id"]]
        # Legacy/mock fallback only when `tab list` is unavailable: use explicit `tab_label` field only
        listed = self._try_list_sessions(
            workspace_id=workspace_id,
            all_workspaces=not bool(workspace_id),
            include_tab_labels=False,
        )
        if listed is None:
            return []
        seen: dict[str, dict[str, str]] = {}
        for a in listed:
            real_lbl = a.get("tab_label", "").strip()
            tid = a.get("tab_id", "")
            if tid and real_lbl and real_lbl.lower() == want and tid not in seen:
                seen[tid] = {
                    "tab_id": tid,
                    "workspace_id": a.get("workspace_id", ""),
                    "label": real_lbl,
                }
        return list(seen.values())

    def close(
        self,
        *,
        target: str,
        workspace_id: str = "",
        scope: str = "auto",
        expected_tab_id: str = "",
        require_exclusive_tab: bool = False,
    ) -> dict[str, str]:
        if scope not in ("auto", "pane", "tab"):
            raise BstackError(f"Unsupported close scope '{scope}' (expected: auto, pane, or tab)")
        self.ensure_available()
        if HERDR_TAB_ID_RE.match(target):
            if scope == "pane":
                raise BstackError("--pane cannot be used with a Herdr tab ID target.")
            if workspace_id and not target.startswith(f"{workspace_id}:"):
                raise BstackError(f"Herdr tab '{target}' does not belong to workspace '{workspace_id}'.")
            _run([self.bin, "tab", "close", target])
            return {"host": "herdr", "closed": target, "scope": "tab"}

        get_res = _run([self.bin, "agent", "get", target], check=False)
        agent: dict[str, Any] = {}
        if get_res.returncode == 0 and get_res.stdout.strip():
            data = _parse_json(get_res.stdout, "herdr agent get")
            agent = (data.get("result") or {}).get("agent") or data.get("result") or {}
        else:
            # Allow closing a tab strictly by a verified REAL tab label (never synthetic agent name)
            tab_matches = self._find_herdr_tabs_by_label(target, workspace_id=workspace_id)
            if len(tab_matches) == 1:
                if scope == "pane":
                    raise BstackError(f"--pane requires a specific agent name or pane ID, not tab label '{target}'.")
                tid = tab_matches[0]["tab_id"]
                _run([self.bin, "tab", "close", tid])
                return {"host": "herdr", "closed": tid, "scope": "tab"}
            if len(tab_matches) > 1:
                ids = ", ".join(m["tab_id"] for m in tab_matches)
                raise BstackError(f"Ambiguous Herdr tab label '{target}' matches multiple tabs ({ids}).")
            detail = (get_res.stderr or get_res.stdout).strip()
            raise BstackError(
                f"Command failed ({get_res.returncode}): {shlex.join([self.bin, 'agent', 'get', target])}\n{detail}"
            )

        agent_ws = str(agent.get("workspace_id") or "")
        if workspace_id and agent_ws and agent_ws != workspace_id:
            raise BstackError(
                f"Herdr target '{target}' belongs to workspace '{agent_ws}', not '{workspace_id}'."
            )
        agent_name = str(agent.get("name") or agent.get("agent_name") or target)
        pane_id = str(agent.get("pane_id") or "")
        tab_id = str(agent.get("tab_id") or "")

        if scope == "pane":
            if not pane_id:
                raise BstackError(f"Could not resolve Herdr pane_id for '{target}'")
            _run([self.bin, "pane", "close", pane_id])
            return {"host": "herdr", "closed": pane_id, "scope": "pane"}

        if scope == "tab":
            if not tab_id:
                raise BstackError(f"Could not resolve Herdr tab_id for '{target}'")
            if expected_tab_id and tab_id != expected_tab_id:
                raise BstackError(
                    f"Refusing to close Herdr tab '{tab_id}' for '{target}': expected saved tab '{expected_tab_id}'."
                )
            if require_exclusive_tab:
                ws_scope = agent_ws or workspace_id
                panes = self._herdr_panes_in_tab_checked(tab_id, workspace_id=ws_scope)
                if panes is None:
                    raise BstackError(
                        f"Refusing to close Herdr tab '{tab_id}' for '{target}': could not verify tab ownership."
                    )
                other_panes = [
                    p for p in panes
                    if str(p.get("pane_id") or "") not in (pane_id, "")
                    and not self._is_herdr_board_pane(p)
                ]
                if other_panes:
                    raise BstackError(
                        f"Refusing to close Herdr tab '{tab_id}' for '{target}': tab contains other panes."
                    )
            _run([self.bin, "tab", "close", tab_id])
            return {"host": "herdr", "closed": tab_id, "scope": "tab"}

        # Role-aware safe auto scope: never widen to tab close unless topology is confirmed safe
        target_is_pair = is_pair_agent_name(agent_name) or is_pair_agent_name(target)
        if target_is_pair:
            if not pane_id:
                raise BstackError(f"Could not resolve Herdr pane_id for pair target '{target}'")
            _run([self.bin, "pane", "close", pane_id])
            return {"host": "herdr", "closed": pane_id, "scope": "pane"}

        if tab_id and pane_id:
            ws_scope = agent_ws or workspace_id
            siblings = self._try_list_sessions(
                workspace_id=ws_scope,
                all_workspaces=not bool(ws_scope),
                include_tab_labels=False,
            )
            panes = self._herdr_panes_in_tab_checked(tab_id, workspace_id=ws_scope)
            if siblings is None or panes is None:
                # Incomplete topology discovery: fail safe by closing only the resolved pane
                _run([self.bin, "pane", "close", pane_id])
                return {"host": "herdr", "closed": pane_id, "scope": "pane"}

            same_tab_agents = [s for s in siblings if s.get("tab_id") == tab_id]
            pair_pane_ids = {
                s.get("pane_id", "") for s in same_tab_agents if is_pair_agent_name(s.get("name", ""))
            }
            unrelated_agents = [
                s for s in same_tab_agents
                if s.get("pane_id") != pane_id
                and not is_pair_agent_name(s.get("name", ""))
                and s.get("name", "").strip().lower() != BOARD_PANE_LABEL
            ]
            unrelated_panes = [
                p for p in panes
                if str(p.get("pane_id") or "") not in (pane_id, "")
                and str(p.get("pane_id") or "") not in pair_pane_ids
                and not self._is_herdr_board_pane(p)
            ]
            if unrelated_agents or unrelated_panes:
                _run([self.bin, "pane", "close", pane_id])
                return {"host": "herdr", "closed": pane_id, "scope": "pane"}

            _run([self.bin, "tab", "close", tab_id])
            return {"host": "herdr", "closed": tab_id, "scope": "tab"}

        if pane_id:
            _run([self.bin, "pane", "close", pane_id])
            return {"host": "herdr", "closed": pane_id, "scope": "pane"}
        if tab_id:
            _run([self.bin, "tab", "close", tab_id])
            return {"host": "herdr", "closed": tab_id, "scope": "tab"}
        raise BstackError(f"Could not resolve Herdr pane_id or tab_id for '{target}'")

    def focus(self, *, target: str, workspace_id: str = "") -> dict[str, str]:
        del workspace_id
        self.ensure_available()
        _run([self.bin, "agent", "focus", target])
        return {"host": "herdr", "focused": target}

    def _herdr_layout(self, pane_id: str = "") -> dict[str, Any]:
        cmd = [self.bin, "pane", "layout", *(["--pane", pane_id] if pane_id else ["--current"])]
        res = _run(cmd, check=False, timeout_s=5.0)
        if res.returncode != 0 or not res.stdout.strip():
            return {}
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return {}
        layout = (data.get("result") or {}).get("layout") if isinstance(data, dict) else None
        return layout if isinstance(layout, dict) else {}

    def _resolve_herdr_tab_id(self, tab_id: str = "", pane_id: str = "") -> str:
        tid = tab_id or self.env.get("HERDR_TAB_ID", "")
        if tid:
            return tid
        anchor = pane_id or self.env.get("HERDR_PANE_ID", "")
        if not anchor:
            return ""
        layout = self._herdr_layout(anchor)
        return str(layout.get("tab_id") or "")

    def _herdr_panes_in_tab(self, tab_id: str) -> list[dict[str, Any]]:
        if not tab_id:
            return []
        res = _run([self.bin, "pane", "list"], check=False, timeout_s=5.0)
        if res.returncode != 0 or not res.stdout.strip():
            return []
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return []
        panes = (data.get("result") or {}).get("panes") or data.get("panes") or []
        if not isinstance(panes, list):
            return []
        return [p for p in panes if isinstance(p, dict) and str(p.get("tab_id") or "") == tab_id]

    def _find_board_pane(self, tab_id: str = "", pane_id: str = "") -> str:
        tid = self._resolve_herdr_tab_id(tab_id=tab_id, pane_id=pane_id)
        if not tid:
            raise BstackError("Herdr tab_id could not be determined; pass --tab <tab_id> or run inside Herdr.")
        for p in self._herdr_panes_in_tab(tid):
            candidates = (
                p.get("label"),
                p.get("pane_label"),
                p.get("title"),
                p.get("name"),
                p.get("terminal_title_stripped"),
                p.get("terminal_title"),
            )
            if any(str(c or "").strip().lower() == BOARD_PANE_LABEL for c in candidates):
                pid = str(p.get("pane_id") or p.get("id") or "")
                if pid:
                    return pid
        return ""

    def _pane_columns(self, pane_id: str) -> int:
        layout = self._herdr_layout(pane_id)
        if not layout:
            return 0
        panes = layout.get("panes") or []
        if isinstance(panes, list):
            for p in panes:
                if not isinstance(p, dict):
                    continue
                if pane_id and str(p.get("pane_id") or "") != pane_id:
                    continue
                rect = p.get("rect")
                if isinstance(rect, dict) and isinstance(rect.get("width"), int) and rect["width"] > 0:
                    return int(rect["width"])
        area = layout.get("area")
        if isinstance(area, dict) and isinstance(area.get("width"), int) and area["width"] > 0:
            return int(area["width"])
        return 0

    def board_status(self, *, tab_id: str = "", pane_id: str = "") -> dict[str, Any]:
        self.ensure_available()
        bp = self._find_board_pane(tab_id=tab_id, pane_id=pane_id)
        return {"host": "herdr", "open": bool(bp), "pane_id": bp}

    def board_open(
        self,
        *,
        cwd: str,
        role: str,
        ratio: int = 45,
        min_cols: int = 180,
        cols: int | None = None,
        pane_id: str = "",
        tab_id: str = "",
        force: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        anchor = pane_id or self.env.get("HERDR_PANE_ID", "")
        right_pct = max(20, min(70, int(ratio)))
        # Herdr split --ratio is the first (left) child's fraction; convert from right-pane %
        left_ratio = max(0.30, min(0.80, 1.0 - (right_pct / 100.0)))
        board_cmd = [board_binary(self.env), "--role", role, "--cwd", cwd]
        board_shell_cmd = shlex.join(board_cmd)
        split_cmd = [
            self.bin, "pane", "split",
            *(["--pane", anchor] if anchor else ["--current"]),
            "--direction", "right",
            "--ratio", f"{left_ratio:.2f}",
            "--cwd", cwd,
            "--no-focus",
        ]
        if dry_run:
            planned = [
                split_cmd,
                [self.bin, "pane", "rename", "<board-pane>", BOARD_PANE_LABEL],
                [self.bin, "pane", "run", "<board-pane>", board_shell_cmd],
            ]
            return {
                "host": "herdr",
                "status": "dry-run",
                "action": "open",
                "role": role,
                "cwd": cwd,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        existing = self._find_board_pane(tab_id=tab_id, pane_id=anchor)
        if existing:
            return {"host": "herdr", "status": "already-open", "pane_id": existing}

        detected_cols = cols if cols is not None else self._pane_columns(anchor)
        if not force and min_cols > 0 and detected_cols > 0 and detected_cols < min_cols:
            return {
                "host": "herdr",
                "status": "skipped",
                "reason": f"terminal width {detected_cols} < min_cols {min_cols}",
                "cols": detected_cols,
            }

        sp_data = _parse_json(_run(split_cmd).stdout, "herdr pane split")
        res_obj = sp_data.get("result") if isinstance(sp_data, dict) else {}
        new_pane = ""
        if isinstance(res_obj, dict):
            pane_obj = res_obj.get("pane") if isinstance(res_obj.get("pane"), dict) else res_obj
            new_pane = str(pane_obj.get("pane_id") or res_obj.get("pane_id") or "")
        if not new_pane:
            raise BstackError(f"Failed to parse pane_id from herdr pane split: {sp_data}")

        _run([self.bin, "pane", "rename", new_pane, BOARD_PANE_LABEL])
        _run([self.bin, "pane", "run", new_pane, board_shell_cmd])
        return {"host": "herdr", "status": "opened", "pane_id": new_pane, "role": role}

    def board_close(self, *, tab_id: str = "", pane_id: str = "", dry_run: bool = False) -> dict[str, Any]:
        self.ensure_available()
        existing = self._find_board_pane(tab_id=tab_id, pane_id=pane_id)
        if not existing:
            return {"host": "herdr", "status": "not-open"}
        close_cmd = [self.bin, "pane", "close", existing]
        if dry_run:
            return {
                "host": "herdr",
                "status": "dry-run",
                "action": "close",
                "pane_id": existing,
                "planned_commands": [shlex.join(close_cmd)],
            }
        _run(close_cmd)
        return {"host": "herdr", "status": "closed", "pane_id": existing}

    def board_toggle(self, **kwargs: Any) -> dict[str, Any]:
        self.ensure_available()
        existing = self._find_board_pane(tab_id=kwargs.get("tab_id", ""), pane_id=kwargs.get("pane_id", ""))
        if existing:
            return self.board_close(
                tab_id=kwargs.get("tab_id", ""),
                pane_id=kwargs.get("pane_id", ""),
                dry_run=bool(kwargs.get("dry_run", False)),
            )
        return self.board_open(**kwargs)

    def _resolve_herdr_anchor(self, target: str = "", workspace_id: str = "") -> dict[str, str]:
        ws_env = self.env.get("HERDR_WORKSPACE_ID", "")
        ws_default = workspace_id or ws_env
        if not target:
            pane_id = self.env.get("HERDR_PANE_ID", "")
            tab_id = self.env.get("HERDR_TAB_ID", "")
            if not pane_id:
                raise BstackError("HERDR_PANE_ID is not set; pass a target agent/pane or run inside Herdr.")
            pane_ws = pane_id.split(":", 1)[0] if HERDR_PANE_ID_RE.match(pane_id) else ws_env
            if workspace_id and pane_ws and pane_ws != workspace_id:
                raise BstackError(
                    f"Current Herdr pane '{pane_id}' belongs to workspace '{pane_ws}', not '{workspace_id}'."
                )
            layout = self._herdr_layout(pane_id)
            if layout:
                lay_tid = str(layout.get("tab_id") or "")
                if lay_tid:
                    tab_id = lay_tid
                lay_ws = str(layout.get("workspace_id") or (lay_tid.split(":", 1)[0] if HERDR_TAB_ID_RE.match(lay_tid) else ""))
                if workspace_id and lay_ws and lay_ws != workspace_id:
                    raise BstackError(
                        f"Current Herdr pane '{pane_id}' belongs to workspace '{lay_ws}', not '{workspace_id}'."
                    )
                if lay_ws:
                    pane_ws = lay_ws
            listed = self._try_list_sessions(workspace_id=pane_ws or ws_default, all_workspaces=not bool(pane_ws or ws_default))
            if listed:
                for a in listed:
                    if a.get("pane_id") == pane_id:
                        return a
            tmap = self._herdr_tab_label_map(workspace_id=pane_ws or ws_default) or {}
            real_lbl = tmap.get(tab_id, "")
            return {
                "host": "herdr",
                "name": pane_id,
                "label": real_lbl or pane_id,
                "tab_label": real_lbl,
                "runner": "",
                "state": "unknown",
                "pane_id": pane_id,
                "tab_id": tab_id,
                "workspace_id": pane_ws or ws_default,
            }

        get_res = _run([self.bin, "agent", "get", target], check=False)
        if get_res.returncode == 0 and get_res.stdout.strip():
            data = _parse_json(get_res.stdout, "herdr agent get")
            a = (data.get("result") or {}).get("agent") or data.get("result") or {}
            a_ws = str(a.get("workspace_id") or "")
            if workspace_id and a_ws and a_ws != workspace_id:
                raise BstackError(f"Herdr target '{target}' belongs to workspace '{a_ws}', not '{workspace_id}'.")
            a_tid = str(a.get("tab_id") or "")
            tmap = self._herdr_tab_label_map(workspace_id=a_ws or ws_default) or {}
            real_lbl = str(tmap.get(a_tid) or a.get("tab_label") or "")
            a_name = str(a.get("name") or a.get("agent_name") or target)
            return {
                "host": "herdr",
                "name": a_name,
                "label": real_lbl or a_name,
                "tab_label": real_lbl,
                "runner": str(a.get("agent") or a.get("kind") or a.get("agent_kind") or ""),
                "state": str(a.get("agent_status") or a.get("status") or "unknown"),
                "pane_id": str(a.get("pane_id") or ""),
                "tab_id": a_tid,
                "workspace_id": a_ws or ws_default,
            }

        listed = self._try_list_sessions(workspace_id=workspace_id, all_workspaces=not bool(workspace_id))
        if listed is None:
            raise BstackError(f"Herdr target '{target}' lookup failed (agent list unavailable).")
        exact = [a for a in listed if a.get("pane_id") == target or a.get("name", "").lower() == target.lower()]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            ids = ", ".join(a.get("pane_id", "") for a in exact)
            raise BstackError(f"Ambiguous Herdr target '{target}' matches multiple panes ({ids}).")

        # Tab ID or REAL tab label lookup (never synthetic agent name)
        tab_ids: list[str] = []
        if HERDR_TAB_ID_RE.match(target):
            if workspace_id and not target.startswith(f"{workspace_id}:"):
                raise BstackError(f"Herdr tab '{target}' does not belong to workspace '{workspace_id}'.")
            tab_ids = [target]
        else:
            tab_matches = self._find_herdr_tabs_by_label(target, workspace_id=workspace_id)
            if len(tab_matches) > 1:
                ids = ", ".join(m["tab_id"] for m in tab_matches)
                raise BstackError(f"Ambiguous Herdr tab label '{target}' matches multiple tabs ({ids}).")
            if len(tab_matches) == 1:
                tab_ids = [tab_matches[0]["tab_id"]]

        if tab_ids:
            tid = tab_ids[0]
            by_tab = [a for a in listed if a.get("tab_id") == tid]
            if is_pair_tab_label(target):
                pair_occupants = [a for a in by_tab if is_pair_agent_name(a.get("name", ""))]
                if len(pair_occupants) == 1:
                    return pair_occupants[0]
                if len(pair_occupants) > 1:
                    desc = ", ".join(f"{a.get('name', '')} ({a.get('pane_id', '')})" for a in pair_occupants)
                    raise BstackError(f"Herdr pair tab '{target}' has multiple companions ({desc}); pass an explicit pair name or pane ID.")
                raise BstackError(f"Herdr tab '{target}' contains no live pair-* companion.")
            non_pair = [
                a for a in by_tab
                if not is_pair_agent_name(a.get("name", ""))
                and a.get("name", "").strip().lower() != BOARD_PANE_LABEL
            ]
            if len(non_pair) == 1:
                return non_pair[0]
            if len(non_pair) > 1:
                desc = ", ".join(f"{a.get('name', '')} ({a.get('pane_id', '')})" for a in non_pair)
                raise BstackError(f"Herdr tab '{target}' has multiple worker panes ({desc}); specify an agent name or pane ID.")
            if len(by_tab) == 1:
                return by_tab[0]
            raise BstackError(f"Herdr tab '{target}' has no targetable agent pane.")

        if HERDR_PANE_ID_RE.match(target):
            pane_ws = target.split(":", 1)[0]
            if workspace_id and pane_ws != workspace_id:
                raise BstackError(f"Herdr pane '{target}' belongs to workspace '{pane_ws}', not '{workspace_id}'.")
            layout = self._herdr_layout(target)
            if layout:
                lay_tid = str(layout.get("tab_id") or "")
                lay_ws = str(layout.get("workspace_id") or (lay_tid.split(":", 1)[0] if HERDR_TAB_ID_RE.match(lay_tid) else pane_ws))
                if workspace_id and lay_ws and lay_ws != workspace_id:
                    raise BstackError(f"Herdr pane '{target}' belongs to workspace '{lay_ws}', not '{workspace_id}'.")
                tmap = self._herdr_tab_label_map(workspace_id=lay_ws) or {}
                real_lbl = tmap.get(lay_tid, "")
                return {
                    "host": "herdr",
                    "name": target,
                    "label": real_lbl or target,
                    "tab_label": real_lbl,
                    "runner": "",
                    "state": "unknown",
                    "pane_id": target,
                    "tab_id": lay_tid,
                    "workspace_id": lay_ws,
                }
        raise BstackError(f"Herdr target not found: '{target}'")

    def _herdr_pane_is_confirmed_sole(self, tab_id: str, pane_id: str, workspace_id: str) -> bool:
        panes = self._herdr_panes_in_tab_checked(tab_id, workspace_id=workspace_id)
        if panes is None:
            return False
        non_board = [p for p in panes if not self._is_herdr_board_pane(p)]
        return len(non_board) == 1 and str(non_board[0].get("pane_id") or "") == pane_id

    def _find_herdr_pair(
        self,
        *,
        tab_id: str = "",
        anchor_pane_id: str = "",
        workspace_id: str = "",
        topic: str = "",
        pair_name: str = "",
    ) -> dict[str, Any] | None:
        agents = self._try_list_sessions(workspace_id=workspace_id, all_workspaces=not bool(workspace_id))
        if agents is None:
            raise BstackError("Failed to list Herdr agents while inspecting pair state.")
        # Pass 1: same-tab companion (ownership-aware when multiple workers share a tab)
        if tab_id:
            same_tab = [a for a in agents if a.get("tab_id") == tab_id]
            workers_in_tab = [
                a for a in same_tab
                if not is_pair_agent_name(a.get("name", ""))
                and a.get("name", "").strip().lower() != BOARD_PANE_LABEL
            ]
            pair_in_tab = [
                a for a in same_tab
                if a.get("pane_id") != anchor_pane_id and is_pair_agent_name(a.get("name", ""))
            ]
            if pair_in_tab:
                exact_name = [a for a in pair_in_tab if pair_name and a.get("name", "").lower() == pair_name.lower()]
                if len(exact_name) == 1:
                    return {**exact_name[0], "placement": "split", "confirmed_sole_pane": False}
                if len(workers_in_tab) <= 1:
                    if len(pair_in_tab) == 1:
                        return {**pair_in_tab[0], "placement": "split", "confirmed_sole_pane": False}
                    desc = ", ".join(f"{a.get('name', '')} ({a.get('pane_id', '')})" for a in pair_in_tab)
                    raise BstackError(f"Herdr tab '{tab_id}' has multiple pair panes ({desc}); target an explicit pair name.")

        # Pass 2: cross-tab fallback — ONLY verified pair:<full_topic> fallback tabs with a positive pair-* occupant
        cand_label = f"{PAIR_TAB_PREFIX}{topic}".lower() if topic else ""
        if not cand_label:
            return None
        fallback_matches: list[dict[str, Any]] = []
        for a in agents:
            if a.get("pane_id") == anchor_pane_id:
                continue
            if workspace_id and a.get("workspace_id") and a.get("workspace_id") != workspace_id:
                continue
            real_tl = a.get("tab_label", "").strip().lower()
            if real_tl != cand_label:
                continue
            if not is_pair_agent_name(a.get("name", "")):
                continue
            fallback_matches.append(a)
        if not fallback_matches:
            return None
        if len(fallback_matches) > 1:
            exact_fb = [a for a in fallback_matches if pair_name and a.get("name", "").lower() == pair_name.lower()]
            if len(exact_fb) == 1:
                chosen = exact_fb[0]
            else:
                desc = ", ".join(f"{a.get('name', '')} ({a.get('pane_id', '')})" for a in fallback_matches)
                raise BstackError(f"Multiple companion panes match fallback tab '{cand_label}' ({desc}); target an explicit pair name.")
        else:
            chosen = fallback_matches[0]
        c_tid = chosen.get("tab_id", "")
        c_pid = chosen.get("pane_id", "")
        c_ws = chosen.get("workspace_id") or workspace_id
        sole = self._herdr_pane_is_confirmed_sole(c_tid, c_pid, c_ws)
        return {
            **chosen,
            "placement": "tab" if sole else "split",
            "confirmed_sole_pane": sole,
        }

    def pair_status(self, *, target: str = "", workspace_id: str = "") -> dict[str, Any]:
        self.ensure_available()
        anchor = self._resolve_herdr_anchor(target, workspace_id=workspace_id)
        ws = anchor.get("workspace_id") or workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
        if is_pair_agent_name(anchor.get("name", "")):
            a_tid = anchor.get("tab_id", "")
            a_pid = anchor.get("pane_id", "")
            real_tl = anchor.get("tab_label", "")
            sole = is_pair_tab_label(real_tl) and self._herdr_pane_is_confirmed_sole(a_tid, a_pid, ws)
            return {
                "host": "herdr",
                "open": True,
                "name": anchor.get("name", ""),
                "pane_id": a_pid,
                "tab_id": a_tid,
                "workspace_id": ws,
                "label": anchor.get("label", ""),
                "tab_label": real_tl,
                "runner": anchor.get("runner", ""),
                "state": anchor.get("state", "unknown"),
                "placement": "tab" if sole else "split",
                "confirmed_sole_pane": sole,
            }
        topic = extract_topic(anchor.get("tab_label", ""), anchor.get("name", ""))
        pair_name = derive_pair_name(
            anchor.get("tab_label", ""),
            anchor.get("name", ""),
            fallback_suffix=anchor.get("pane_id", "agent"),
        )
        found = self._find_herdr_pair(
            tab_id=anchor.get("tab_id", ""),
            anchor_pane_id=anchor.get("pane_id", ""),
            workspace_id=ws,
            topic=topic,
            pair_name=pair_name,
        )
        if not found:
            return {
                "host": "herdr",
                "open": False,
                "anchor_name": anchor.get("name", ""),
                "anchor_pane_id": anchor.get("pane_id", ""),
                "tab_id": anchor.get("tab_id", ""),
                "workspace_id": ws,
            }
        return {
            "host": "herdr",
            "open": True,
            "name": found.get("name", ""),
            "pane_id": found.get("pane_id", ""),
            "tab_id": found.get("tab_id", ""),
            "workspace_id": found.get("workspace_id", ws),
            "label": found.get("label", ""),
            "tab_label": found.get("tab_label", ""),
            "runner": found.get("runner", ""),
            "state": found.get("state", "unknown"),
            "placement": found.get("placement", "split"),
            "confirmed_sole_pane": bool(found.get("confirmed_sole_pane", False)),
            "anchor_name": anchor.get("name", ""),
            "anchor_pane_id": anchor.get("pane_id", ""),
        }

    def pair_open(
        self,
        *,
        target: str = "",
        cwd: str,
        name: str = "",
        runner: str,
        runner_args: list[str],
        ratio: int = 50,
        min_cols: int = 160,
        cols: int | None = None,
        on_narrow: str = "fallback-tab",
        force: bool = False,
        workspace_id: str = "",
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if on_narrow not in ("fallback-tab", "skip"):
            raise BstackError(f"Unsupported --on-narrow '{on_narrow}' (expected: fallback-tab or skip)")
        right_pct = max(25, min(70, int(ratio)))
        left_ratio = max(0.30, min(0.75, 1.0 - (right_pct / 100.0)))

        if dry_run:
            pair_name = derive_pair_name(
                tab_label=target if ":" in target else "",
                agent_name=target if ":" not in target else "",
                explicit_name=name,
            )
            ws_hint = workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
            if cols is not None and not force and min_cols > 0 and cols > 0 and cols < min_cols:
                if on_narrow == "skip":
                    return {
                        "host": "herdr",
                        "status": "dry-run",
                        "would_skip": True,
                        "reason": f"terminal width {cols} < min_cols {min_cols}",
                        "name": pair_name,
                        "runner": runner,
                        "cols": cols,
                        "min_cols": min_cols,
                        "on_narrow": on_narrow,
                        "planned_commands": [],
                    }
                fb_topic = extract_topic(target if ":" in target else "", target if ":" not in target else "") or pair_name.removeprefix(PAIR_NAME_PREFIX)
                fb_label = format_tab_label(fb_topic, "pair")
                fb_plan = self.spawn(
                    cwd=cwd,
                    label=fb_label,
                    name=pair_name,
                    runner=runner,
                    runner_args=runner_args,
                    workspace_id=ws_hint,
                    first_prompt=first_prompt,
                    prompt=prompt,
                    wait=wait,
                    timeout_ms=timeout_ms,
                    report_file=report_file,
                    dry_run=True,
                )
                fb_plan.update({
                    "placement": "tab",
                    "cols": cols,
                    "min_cols": min_cols,
                    "on_narrow": on_narrow,
                    "fallback_reason": f"terminal width {cols} < min_cols {min_cols}; would open sibling tab {fb_label}",
                })
                return fb_plan
            anchor_ref = (
                target
                if (target and HERDR_PANE_ID_RE.match(target))
                else (self.env.get("HERDR_PANE_ID", "<current-pane>") if not target else f"<pane-of:{target}>")
            )
            split_cmd = [
                self.bin, "pane", "split",
                "--pane", anchor_ref,
                "--direction", "right",
                "--ratio", f"{left_ratio:.2f}",
                "--cwd", cwd,
                "--env", "DISABLE_AUTO_UPDATE=true",
                "--no-focus",
            ]
            planned = [
                split_cmd,
                [self.bin, "agent", "start", pair_name, "--kind", runner, "--pane", "<pair-pane>", "--", *runner_args],
            ]
            if first_prompt:
                planned.append(self._prompt_cmd(pair_name, first_prompt, True, None))
            if prompt:
                planned.append(self._prompt_cmd(pair_name, prompt, wait, timeout_ms))
            return {
                "host": "herdr",
                "status": "dry-run",
                "placement": "split",
                "name": pair_name,
                "runner": runner,
                "ratio": right_pct,
                "min_cols": min_cols,
                "on_narrow": on_narrow,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        anchor = self._resolve_herdr_anchor(target, workspace_id=workspace_id)
        ws = anchor.get("workspace_id") or workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
        anchor_pane = anchor.get("pane_id", "")
        anchor_tab = anchor.get("tab_id", "")
        anchor_tab_label = anchor.get("tab_label", "")
        anchor_label = anchor.get("label", "")
        anchor_name = anchor.get("name", "")
        if not anchor_pane:
            raise BstackError(f"Could not resolve anchor pane_id for '{target or 'current'}'")

        topic = extract_topic(anchor_tab_label, anchor_name)
        pair_name = derive_pair_name(
            anchor_tab_label,
            anchor_name,
            explicit_name=name,
            fallback_suffix=anchor_pane,
        )

        existing = self._find_herdr_pair(
            tab_id=anchor_tab,
            anchor_pane_id=anchor_pane,
            workspace_id=ws,
            topic=topic,
            pair_name=pair_name,
        )
        if existing:
            ex_state = str(existing.get("state") or "unknown")
            if ex_state == "blocked":
                return {
                    "host": "herdr",
                    "status": "blocked",
                    "state": "blocked",
                    "already_open": True,
                    "submitted": False,
                    "placement": existing.get("placement", "split"),
                    "workspace_id": existing.get("workspace_id", ws),
                    "tab_id": existing.get("tab_id", anchor_tab),
                    "pane_id": existing.get("pane_id", ""),
                    "anchor_pane_id": anchor_pane,
                    "anchor_name": anchor_name,
                    "label": existing.get("label", anchor_label),
                    "name": existing.get("name", pair_name),
                    "runner": existing.get("runner", ""),
                }
            return {
                "host": "herdr",
                "status": "already-open",
                "state": ex_state,
                "placement": existing.get("placement", "split"),
                "workspace_id": existing.get("workspace_id", ws),
                "tab_id": existing.get("tab_id", anchor_tab),
                "pane_id": existing.get("pane_id", ""),
                "anchor_pane_id": anchor_pane,
                "anchor_name": anchor_name,
                "label": existing.get("label", anchor_label),
                "name": existing.get("name", pair_name),
                "runner": existing.get("runner", ""),
            }

        all_agents = self._try_list_sessions(all_workspaces=True, include_tab_labels=False)
        if all_agents is None:
            raise BstackError("Failed to list Herdr agents before launching pair pane.")
        if any(a.get("name", "").lower() == pair_name.lower() for a in all_agents):
            raise BstackError(
                f"Herdr agent '{pair_name}' already exists in another tab/workspace; "
                "pass an explicit --name pair-<unique> to disambiguate."
            )

        detected_cols = cols if cols is not None else self._pane_columns(anchor_pane)
        if not force and min_cols > 0 and detected_cols > 0 and detected_cols < min_cols:
            if on_narrow == "fallback-tab":
                fb_topic = topic or pair_name.removeprefix(PAIR_NAME_PREFIX)
                fb_label = format_tab_label(fb_topic, "pair")
                res = self.spawn(
                    cwd=cwd,
                    label=fb_label,
                    name=pair_name,
                    runner=runner,
                    runner_args=runner_args,
                    workspace_id=ws,
                    first_prompt=first_prompt,
                    prompt=prompt,
                    wait=wait,
                    timeout_ms=timeout_ms,
                    report_file=report_file,
                    dry_run=False,
                )
                res.update({
                    "placement": "tab",
                    "anchor_pane_id": anchor_pane,
                    "anchor_name": anchor_name,
                    "cols": detected_cols,
                    "fallback_reason": (
                        f"terminal width {detected_cols} < min_cols {min_cols}; "
                        f"opened sibling tab {fb_label}"
                    ),
                })
                return res
            return {
                "host": "herdr",
                "status": "skipped",
                "reason": f"terminal width {detected_cols} < min_cols {min_cols}",
                "cols": detected_cols,
                "min_cols": min_cols,
            }

        split_cmd = [
            self.bin, "pane", "split",
            "--pane", anchor_pane,
            "--direction", "right",
            "--ratio", f"{left_ratio:.2f}",
            "--cwd", cwd,
            "--env", "DISABLE_AUTO_UPDATE=true",
            "--no-focus",
        ]
        sp_data = _parse_json(_run(split_cmd).stdout, "herdr pane split")
        res_obj = sp_data.get("result") if isinstance(sp_data, dict) else {}
        new_pane = ""
        if isinstance(res_obj, dict):
            pane_obj = res_obj.get("pane") if isinstance(res_obj.get("pane"), dict) else res_obj
            new_pane = str(pane_obj.get("pane_id") or res_obj.get("pane_id") or "")
        if not new_pane:
            raise BstackError(f"Failed to parse pane_id from herdr pane split: {sp_data}")

        return self._bootstrap_agent_in_pane(
            ws=ws,
            tab_id=anchor_tab,
            pane_id=new_pane,
            label=anchor_tab_label or anchor_label or pair_name,
            name=pair_name,
            runner=runner,
            runner_args=runner_args,
            first_prompt=first_prompt,
            prompt=prompt,
            wait=wait,
            timeout_ms=timeout_ms,
            extra_fields={
                "placement": "split",
                "anchor_pane_id": anchor_pane,
                "anchor_name": anchor_name,
                "cols": detected_cols,
            },
        )

    def pair_close(self, *, target: str = "", workspace_id: str = "", dry_run: bool = False) -> dict[str, Any]:
        self.ensure_available()
        st = self.pair_status(target=target, workspace_id=workspace_id)
        if not st.get("open"):
            return {"host": "herdr", "status": "not-open"}
        placement = str(st.get("placement") or "split")
        pane_id = str(st.get("pane_id") or "")
        tab_id = str(st.get("tab_id") or "")
        confirmed_sole = bool(st.get("confirmed_sole_pane", False))
        real_tl = str(st.get("tab_label") or "")
        if placement == "tab" and tab_id and confirmed_sole and is_pair_tab_label(real_tl):
            close_cmd = [self.bin, "tab", "close", tab_id]
        else:
            close_cmd = [self.bin, "pane", "close", pane_id]
        if dry_run:
            return {
                "host": "herdr",
                "status": "dry-run",
                "action": "close",
                "name": st.get("name", ""),
                "pane_id": pane_id,
                "tab_id": tab_id,
                "placement": placement,
                "planned_commands": [shlex.join(close_cmd)],
            }
        _run(close_cmd)
        return {
            "host": "herdr",
            "status": "closed",
            "name": st.get("name", ""),
            "pane_id": pane_id,
            "tab_id": tab_id,
            "placement": placement,
        }


class RexBackend:
    host_name = "rex"

    def __init__(self, binary: str | None = None, env: dict[str, str] | None = None) -> None:
        self.env = os.environ if env is None else env
        self.bin = binary or self.env.get("REX_BIN") or "rex"
        self._explicit_startup_timeout = bool(self.env.get("BSTACK_REX_STARTUP_TIMEOUT", "").strip())
        self.startup_timeout_s = _env_float(self.env, "BSTACK_REX_STARTUP_TIMEOUT", 30.0)
        self.report_settle_s = _env_float(self.env, "BSTACK_REPORT_SETTLE_SEC", 3.0)
        self.send_delay_s = _env_float(self.env, "BSTACK_REX_SEND_DELAY", 0.1)
        self.paste_settle_s = _env_float(self.env, "BSTACK_REX_PASTE_SETTLE_SEC", 0.5)
        self.submit_confirm_s = _env_float(self.env, "BSTACK_REX_SUBMIT_CONFIRM_SEC", 1.0)
        self.enter_retry_delay_s = _env_float(self.env, "BSTACK_REX_ENTER_RETRY_DELAY", 0.3)
        self.enter_retries = max(0, int(_env_float(self.env, "BSTACK_REX_ENTER_RETRIES", 2.0)))

    def ensure_available(self) -> None:
        if not shutil.which(self.bin) and not Path(self.bin).is_file():
            raise BstackError(f"Rex binary not found: {self.bin}")

    def _session_arg(self, session_id: str = "") -> list[str]:
        target = session_id or self.env.get("REX_BLOCK", "")
        return ["-s", target] if target else []

    def detect(self) -> HostContext:
        block_id = self.env.get("REX_BLOCK", "")
        ctx = HostContext(host="rex", pane_id=block_id)
        if shutil.which(self.bin) or Path(self.bin).is_file():
            res = _run([self.bin, "whoami", "--json"], check=False)
            if res.returncode == 0 and res.stdout.strip():
                try:
                    data = json.loads(res.stdout)
                    ctx.workspace_id = str(data.get("session_id") or "")
                    ctx.tab_id = str(data.get("window_id") or "")
                    ctx.pane_id = str(data.get("block_id") or block_id)
                    ctx.label = str(data.get("session_label") or "")
                except json.JSONDecodeError:
                    pass
        return ctx

    def _window_ls(
        self,
        session_id: str = "",
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        cmd = [
            self.bin,
            *([] if autostart else ["--autostart=false"]),
            "window", "ls", *self._session_arg(session_id), "--json",
        ]
        data = _parse_json(_run(cmd, timeout_s=timeout_s).stdout, "rex window ls")
        if not isinstance(data, dict) or not isinstance(data.get("windows"), list):
            raise BstackError("Malformed rex window ls response: missing 'windows' list.")
        return data

    def _query_block_program_status(
        self,
        block_id: str,
        session_id: str = "",
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
    ) -> tuple[bool, dict[str, Any] | None]:
        """Return (ok, record) where ok=False indicates the status lookup failed."""
        res = _run(
            [
                self.bin,
                *([] if autostart else ["--autostart=false"]),
                "block", "call", *self._session_arg(session_id), "-b", block_id, "program_status",
            ],
            check=False,
            timeout_s=timeout_s,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return False, None
        try:
            payload = json.loads(res.stdout)
        except json.JSONDecodeError:
            return False, None
        if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
            return False, None
        records = payload["records"]
        if not records:
            return True, None
        if not isinstance(records[0], dict):
            return False, None
        return True, records[0]

    def _block_program_status(
        self, block_id: str, session_id: str = "", *, timeout_s: float | None = None
    ) -> dict[str, Any] | None:
        _, record = self._query_block_program_status(block_id, session_id, timeout_s=timeout_s)
        return record

    def _block_process(
        self,
        block_id: str,
        session_id: str = "",
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        res = _run(
            [
                self.bin,
                *([] if autostart else ["--autostart=false"]),
                "block", "call", *self._session_arg(session_id), "-b", block_id, "process",
            ],
            check=False,
            timeout_s=timeout_s,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {}
        try:
            data = json.loads(res.stdout)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _block_bracketed_paste(
        self, block_id: str, session_id: str = "", *, timeout_s: float | None = None
    ) -> bool:
        res = _run(
            [self.bin, "block", "call", *self._session_arg(session_id), "-b", block_id, "modes"],
            check=False,
            timeout_s=timeout_s,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return False
        try:
            for m in json.loads(res.stdout).get("modes") or []:
                if isinstance(m, dict) and m.get("name") == "bracketed_paste":
                    return m.get("set") is True
        except json.JSONDecodeError:
            pass
        return False

    def _capture_text_checked(
        self,
        block_id: str,
        session_id: str = "",
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
    ) -> tuple[bool, str, str]:
        res = _run(
            [
                self.bin,
                *([] if autostart else ["--autostart=false"]),
                "capture",
                *self._session_arg(session_id),
                "-b",
                block_id,
                "--trim",
                "--unwrap",
            ],
            check=False,
            timeout_s=timeout_s,
        )
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
            return False, "", detail
        return True, res.stdout, ""

    def _capture_text(
        self,
        block_id: str,
        session_id: str = "",
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
        check: bool = False,
    ) -> str:
        ok, out, err = self._capture_text_checked(
            block_id, session_id, autostart=autostart, timeout_s=timeout_s
        )
        if check and not ok:
            raise BstackError(f"Rex capture failed for '{block_id}': {err}")
        return out

    def _capture_dialog_tail_checked(
        self,
        block_id: str,
        session_id: str = "",
        lines: int = 25,
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
    ) -> tuple[bool, str, str]:
        ok, raw, err = self._capture_text_checked(
            block_id, session_id, autostart=autostart, timeout_s=timeout_s
        )
        if not ok:
            return False, "", err
        return True, "\n".join(raw.splitlines()[-lines:]), ""

    def _capture_dialog_tail(
        self,
        block_id: str,
        session_id: str = "",
        lines: int = 25,
        *,
        autostart: bool = True,
        timeout_s: float | None = None,
        check: bool = False,
    ) -> str:
        ok, tail, err = self._capture_dialog_tail_checked(
            block_id, session_id, lines=lines, autostart=autostart, timeout_s=timeout_s
        )
        if check and not ok:
            raise BstackError(f"Rex capture failed for '{block_id}': {err}")
        return tail

    def _iter_window_blocks(self, win: dict[str, Any]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for layer in win.get("layers") or []:
            for blk in layer.get("blocks") or []:
                if isinstance(blk, dict):
                    found.append(blk)
        return found

    @staticmethod
    def _is_named_block_label(label: str) -> bool:
        norm = label.strip()
        return bool(norm) and norm.lower() != "shell"

    @staticmethod
    def _is_board_block_label(label: str) -> bool:
        return label.strip().lower() == BOARD_PANE_LABEL

    def _block_size(self, block_id: str, session_id: str = "", *, timeout_s: float = 5.0) -> dict[str, Any]:
        if not block_id:
            return {}
        res = _run(
            [self.bin, "block", "call", *self._session_arg(session_id), "-b", block_id, "size"],
            check=False,
            timeout_s=timeout_s,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {}
        try:
            data = json.loads(res.stdout)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _block_columns(self, block_id: str, session_id: str = "") -> int:
        cols = self._block_size(block_id, session_id).get("columns")
        return int(cols) if isinstance(cols, int) and cols > 0 else 0

    @staticmethod
    def _is_unrendered_size(size_data: dict[str, Any], *, is_active_window: bool) -> bool:
        """Detect an uninitialized background-tab PTY that no GUI client has sized yet."""
        if not size_data:
            return True
        desired = size_data.get("desired")
        owner = size_data.get("owner")
        if isinstance(desired, list) and len(desired) == 0 and not owner:
            return True
        if "desired" not in size_data and "owner" not in size_data:
            cols = size_data.get("columns")
            rows = size_data.get("rows")
            if cols == 80 and rows == 24 and not is_active_window:
                return True
        return False

    @classmethod
    def _extract_layout_widths(cls, node: dict[str, Any] | None) -> dict[str, float]:
        if not isinstance(node, dict):
            return {}
        bid = node.get("block_id")
        if isinstance(bid, str) and bid:
            rect = node.get("rect")
            w = float(rect[2]) if isinstance(rect, list) and len(rect) >= 4 and isinstance(rect[2], (int, float)) else 1.0
            return {bid: w}
        sp = node.get("split")
        if isinstance(sp, dict):
            out = cls._extract_layout_widths(sp.get("before"))
            out.update(cls._extract_layout_widths(sp.get("after")))
            return out
        return {}

    def _estimate_window_columns_from_view(
        self,
        view_data: dict[str, Any],
        session_id: str,
        *,
        skip_window_id: str = "",
        max_probes: int = 4,
    ) -> int:
        windows = [w for w in (view_data.get("windows") or []) if isinstance(w, dict)]
        if not windows:
            return 0
        active_wid = str(view_data.get("active_window_id") or "")
        ordered_wins = sorted(
            windows,
            key=lambda w: (0 if (active_wid and str(w.get("window_id") or "") == active_wid) else 1),
        )
        probes = 0
        for win in ordered_wins:
            w_id = str(win.get("window_id") or "")
            if skip_window_id and w_id == skip_window_id:
                continue
            layers = [ly for ly in (win.get("layers") or []) if isinstance(ly, dict)]
            tiled = next((ly for ly in layers if ly.get("kind") == "tiled"), layers[0] if layers else None)
            widths = self._extract_layout_widths(tiled.get("layout") if isinstance(tiled, dict) else None)
            blocks = [b for b in self._iter_window_blocks(win) if str(b.get("block_id") or "")]
            focused_bid = str(win.get("focused_block_id") or "")
            blocks.sort(
                key=lambda b: (
                    0 if b.get("owner") else 1,
                    0 if str(b.get("block_id") or "") == focused_bid else 1,
                )
            )
            for blk in blocks:
                if probes >= max_probes:
                    return 0
                bid = str(blk.get("block_id") or "")
                probes += 1
                sz = self._block_size(bid, session_id, timeout_s=3.0)
                cols = sz.get("columns")
                if not isinstance(cols, int) or cols <= 0:
                    continue
                if self._is_unrendered_size(sz, is_active_window=(bool(active_wid) and w_id == active_wid)):
                    continue
                zoomed_bid = str(win.get("zoomed_block_id") or "")
                w_frac = 1.0 if (zoomed_bid and bid == zoomed_bid) else widths.get(bid, 1.0)
                if 0.05 <= w_frac <= 1.0:
                    return int(round(cols / w_frac))
                return int(cols)
        return 0

    def _effective_window_columns(
        self,
        *,
        anchor: str,
        session_id: str,
        window_id: str,
        view_data: dict[str, Any] | None = None,
    ) -> tuple[int, str]:
        """Return (effective_full_columns, source) avoiding 80-col unrendered tab false skips."""
        active_wid = str((view_data or {}).get("active_window_id") or "")
        is_active = (bool(window_id and active_wid and window_id == active_wid)) or (not active_wid)
        anchor_sz = self._block_size(anchor, session_id) if anchor else {}
        anchor_cols = anchor_sz.get("columns")
        if (
            isinstance(anchor_cols, int)
            and anchor_cols > 0
            and not self._is_unrendered_size(anchor_sz, is_active_window=is_active)
        ):
            return int(anchor_cols), "block"

        if view_data:
            est = self._estimate_window_columns_from_view(view_data, session_id, skip_window_id=window_id)
            if est > 0:
                return est, "sibling_window"

        # Fresh unfocused session (e.g. open-coordinator): inspect sibling sessions of connected GUI app clients
        res = _run([self.bin, "--autostart=false", "client", "ls", "--json"], check=False, timeout_s=3.0)
        if res.returncode == 0 and res.stdout.strip():
            try:
                cdata = json.loads(res.stdout)
            except json.JSONDecodeError:
                cdata = {}
            sibling_sids: list[str] = []
            for cl in (cdata.get("clients") or []) if isinstance(cdata, dict) else []:
                if not isinstance(cl, dict):
                    continue
                info = cl.get("info") if isinstance(cl.get("info"), dict) else {}
                if info.get("kind") != "app" or cl.get("connection_state") != "connected":
                    continue
                for s_cand in cl.get("session_ids") or []:
                    if isinstance(s_cand, str) and s_cand and s_cand != session_id and s_cand not in sibling_sids:
                        sibling_sids.append(s_cand)
            for other_sid in sibling_sids[:3]:
                try:
                    other_view = self._window_ls(other_sid, autostart=False, timeout_s=3.0)
                except BstackError:
                    continue
                est = self._estimate_window_columns_from_view(other_view, other_sid)
                if est > 0:
                    return est, "sibling_session"

        return 0, "unknown"

    def _resolve_target_with_view(
        self,
        target: str,
        session_id: str = "",
        *,
        allow_window_match: bool = False,
    ) -> tuple[dict[str, str], dict[str, Any]]:
        data = self._window_ls(session_id)
        resolved_session = str(data.get("session_id") or session_id or self.env.get("REX_BLOCK", ""))
        matches: list[dict[str, str]] = []

        for win in data.get("windows") or []:
            if not isinstance(win, dict):
                continue
            win_id = str(win.get("window_id") or "")
            win_label = str(win.get("label") or "")
            blocks = [b for b in self._iter_window_blocks(win) if str(b.get("block_id") or "")]
            non_board_blocks = [
                b for b in blocks if not self._is_board_block_label(str(b.get("label") or ""))
            ]
            focused_block = str(win.get("focused_block_id") or "") or (
                str(non_board_blocks[0].get("block_id") or "")
                if non_board_blocks
                else (str(blocks[0].get("block_id") or "") if blocks else "")
            )
            is_multi_pane = len(non_board_blocks) > 1

            matched_block = False
            matched_explicit_block = False
            for blk in blocks:
                blk_id = str(blk.get("block_id") or "")
                blk_label = str(blk.get("label") or "")
                is_named = self._is_named_block_label(blk_label)
                if is_named:
                    effective_label = blk_label
                elif is_multi_pane:
                    effective_label = "shell"
                else:
                    effective_label = blk_label
                is_explicit_match = target == blk_id or (is_named and target.lower() == blk_label.lower())
                if is_explicit_match or (effective_label and target.lower() == effective_label.lower()):
                    matches.append({
                        "session_id": resolved_session,
                        "window_id": win_id,
                        "block_id": blk_id,
                        "label": win_label or blk_label,
                        "block_label": blk_label,
                        "match_kind": "block",
                    })
                    matched_block = True
                    if is_explicit_match:
                        matched_explicit_block = True
            matches_window = target == win_id or (win_label and target.lower() == win_label.lower())
            if matches_window:
                if is_multi_pane and not matched_explicit_block:
                    if allow_window_match:
                        non_pair_blocks = [
                            b for b in non_board_blocks
                            if not is_pair_name(str(b.get("label") or ""))
                        ]
                        chosen_block = (
                            str(non_pair_blocks[0].get("block_id") or "")
                            if len(non_pair_blocks) == 1
                            else focused_block
                        )
                        chosen_label = ""
                        for b in non_board_blocks:
                            if str(b.get("block_id") or "") == chosen_block:
                                chosen_label = str(b.get("label") or "")
                                break
                        matches.append({
                            "session_id": resolved_session,
                            "window_id": win_id,
                            "block_id": chosen_block,
                            "label": win_label,
                            "block_label": chosen_label,
                            "match_kind": "window",
                        })
                        continue
                    desc = ", ".join(
                        f"{b.get('label')} ({b.get('block_id')})"
                        if self._is_named_block_label(str(b.get("label") or ""))
                        else str(b.get("block_id") or "")
                        for b in non_board_blocks
                    )
                    raise BstackError(
                        f"Rex window '{win_label or win_id}' has multiple split panes ({desc}); "
                        "target a specific agent name or block ID."
                    )
                if not matched_block:
                    chosen_block = (
                        str(non_board_blocks[0].get("block_id") or "")
                        if len(non_board_blocks) == 1
                        else focused_block
                    )
                    chosen_label = ""
                    for b in blocks:
                        if str(b.get("block_id") or "") == chosen_block:
                            chosen_label = str(b.get("label") or "")
                            break
                    matches.append({
                        "session_id": resolved_session,
                        "window_id": win_id,
                        "block_id": chosen_block,
                        "label": win_label,
                        "block_label": chosen_label,
                        "match_kind": "window",
                    })

        if len(matches) == 1:
            return matches[0], data
        if len(matches) > 1:
            ids = ", ".join(m["block_id"] for m in matches)
            raise BstackError(f"Ambiguous Rex target '{target}' matches multiple panes ({ids}); pass a full block ID.")
        if target.startswith("block:") and not session_id:
            return {
                "session_id": resolved_session,
                "window_id": "",
                "block_id": target,
                "label": target,
                "block_label": "",
                "match_kind": "block",
            }, data
        raise BstackError(f"Rex target not found: '{target}'")

    def _resolve_target(self, target: str, session_id: str = "") -> dict[str, str]:
        resolved, _ = self._resolve_target_with_view(target, session_id, allow_window_match=False)
        return resolved

    def _check_duplicate_in_session(self, session_id: str, label: str, name: str) -> None:
        res = _run([self.bin, "window", "ls", *self._session_arg(session_id), "--json"], check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return
        for win in data.get("windows") or []:
            if not isinstance(win, dict):
                continue
            wlabel = str(win.get("label") or "")
            if wlabel and wlabel.lower() == label.lower():
                raise BstackError(f"Rex window '{label}' already exists in this session.")
            for blk in self._iter_window_blocks(win):
                blabel = str(blk.get("label") or "")
                if blabel and blabel.lower() == name.lower():
                    raise BstackError(f"Rex pane/agent '{name}' already exists in this session.")

    @staticmethod
    def _format_send_payload(text: str, *, bracketed_paste: bool) -> str:
        """Normalize line endings and wrap non-empty text in DECSET 2004 bracketed paste when supported."""
        if not text:
            return text
        sanitized = text.replace("\r\n", "\n").replace("\r", "\n")
        if not bracketed_paste:
            return sanitized
        sanitized = sanitized.replace(BRACKETED_PASTE_START, "").replace(BRACKETED_PASTE_END, "")
        return f"{BRACKETED_PASTE_START}{sanitized}{BRACKETED_PASTE_END}"

    def _pre_enter_delay_s(self, text: str, *, bracketed_paste: bool) -> float:
        """Compute adaptive pre-Enter settle delay while respecting explicit 0s override."""
        if self.send_delay_s <= 0:
            return 0.0
        nbytes = len(text.encode("utf-8"))
        has_nl = "\n" in text or "\r" in text
        if bracketed_paste:
            if nbytes >= 512 or has_nl:
                adaptive = 0.15 + 0.05 * (nbytes // 1024)
                return max(self.send_delay_s, min(0.5, adaptive))
            return self.send_delay_s
        if nbytes >= 256 or has_nl:
            adaptive = 0.35 + 0.05 * (nbytes // 512)
            return max(self.send_delay_s, min(1.0, adaptive))
        return self.send_delay_s

    @staticmethod
    def _extract_composer_lines(tail: str) -> list[str]:
        """Isolate the framed composer input region when Unicode box rules are present."""
        raw_lines = tail.splitlines()
        rule_idxs = [i for i, ln in enumerate(raw_lines) if _COMPOSER_RULE_RE.match(ln.strip())]
        if len(rule_idxs) >= 2:
            region = raw_lines[rule_idxs[-2] + 1 : rule_idxs[-1]]
        elif len(rule_idxs) == 1:
            region = raw_lines[: rule_idxs[-1]]
        else:
            region = raw_lines
        return [ln.strip() for ln in region if ln.strip()]

    @classmethod
    def _draft_visible_in_tail(cls, text: str, baseline_tail: str, candidate_tail: str) -> bool:
        """Return True when candidate_tail's composer region visibly contains a newly pasted unsubmitted draft."""
        if not text or not candidate_tail.strip():
            return False
        text_compact = re.sub(r"\s+", "", text)
        base_counts = Counter(cls._extract_composer_lines(baseline_tail))
        cand_lines = cls._extract_composer_lines(candidate_tail)
        cand_counts = Counter(cand_lines)
        new_bodies: list[str] = []
        for ln, cnt in cand_counts.items():
            if cnt <= base_counts.get(ln, 0):
                continue
            if _PASTED_PLACEHOLDER_RE.search(ln):
                return True
            if not text_compact:
                continue
            has_prompt = bool(_PROMPT_GLYPH_RE.match(ln))
            body = _PROMPT_GLYPH_RE.sub("", ln).strip() if has_prompt else ln
            body_compact = re.sub(r"\s+", "", body)
            if not body_compact:
                continue
            new_bodies.append(body_compact)
            if body_compact == text_compact:
                return True
            if len(body_compact) >= 6 and body_compact in text_compact:
                return True
            if has_prompt:
                lead = re.split(r"\s{2,}", body, maxsplit=1)[0]
                lead_compact = re.sub(r"\s+", "", lead)
                if lead_compact and (
                    lead_compact == text_compact
                    or (len(lead_compact) >= 6 and lead_compact in text_compact)
                ):
                    return True
        if "\n" in text or "\r" in text:
            raw_lines = [
                re.sub(r"\s+", "", ln)
                for ln in text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
                if ln.strip()
            ]
            if len(raw_lines) >= 2 and new_bodies:
                new_body_set = set(new_bodies)
                if all(rl in new_body_set for rl in raw_lines[-3:]):
                    return True
        return False

    @staticmethod
    def _remaining_timeout_strict(
        deadline: float | None, *, block_id: str, stage: str
    ) -> float | None:
        """Return positive remaining seconds before deadline, or raise BstackError if already expired."""
        if deadline is None:
            return None
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise BstackError(f"Timed out ({stage}) for Rex block '{block_id}'")
        return rem

    def _confirm_enter_submission(
        self,
        *,
        block_id: str,
        session_id: str,
        text: str,
        pre_paste_tail: str,
        pre_enter_ps: dict[str, Any] | None,
        stream: _RexEventStream,
        ignored_upds: set[str],
        require_settled: bool = False,
        ensure_owner: Callable[[], None] | None = None,
        deadline: float | None = None,
        for_wait: bool = False,
    ) -> dict[str, Any]:
        """Verify Enter transitioned an OSC-settled block and retry Enter-only (never re-pasting) if stuck."""
        pre_st = str(pre_enter_ps.get("state") or "") if pre_enter_ps else ""
        baseline_upd = str(pre_enter_ps.get("updated_at") or "") if pre_enter_ps else ""
        if self.submit_confirm_s <= 0 or pre_st not in ("idle", "done") or not baseline_upd:
            return {"outcome": "unverified_pass", "enter_attempts": 1}

        s_args = self._session_arg(session_id)
        max_attempts = 1 + max(0, self.enter_retries)
        attempts = 1

        def _rem_probe_timeout() -> float | None:
            if deadline is None:
                return None
            return deadline - time.monotonic()

        def _deadline_expired() -> bool:
            return deadline is not None and time.monotonic() >= deadline

        def _is_fresh_transition(st_val: str, upd_val: str) -> bool:
            if upd_val and upd_val in ignored_upds:
                return False
            if st_val in ("working", "blocked", "error", "exited"):
                return True
            return bool(upd_val and upd_val != baseline_upd)

        def _classify_blocked_event(
            detail: str,
            *,
            buffered_events: list[dict[str, Any]],
            attempt_no: int,
        ) -> dict[str, Any]:
            """Always verify whether the pasted draft is still unsubmitted before treating blocked as submitted."""
            if _deadline_expired():
                return {
                    "outcome": "capture_failed",
                    "state": "capture_failed",
                    "detail": "deadline expired before verifying blocked draft state",
                    "enter_attempts": attempt_no,
                }
            try:
                cap_ok, tail, _ = self._capture_dialog_tail_checked(
                    block_id, session_id, timeout_s=_rem_probe_timeout()
                )
            except BstackError as exc:
                return {
                    "outcome": "capture_failed",
                    "state": "capture_failed",
                    "detail": str(exc),
                    "enter_attempts": attempt_no,
                }
            draft_stuck = cap_ok and bool(tail) and self._draft_visible_in_tail(text, pre_paste_tail, tail)
            if draft_stuck:
                return {
                    "outcome": "blocked_unsubmitted",
                    "state": "blocked",
                    "detail": detail,
                    "enter_attempts": attempt_no,
                }
            if for_wait and buffered_events:
                stream.prepend_events(buffered_events)
            return {
                "outcome": "blocked_after_submit",
                "state": "blocked",
                "detail": detail,
                "enter_attempts": attempt_no,
            }

        def _drain_stream_for_confirmation(buffered: list[dict[str, Any]]) -> tuple[str, str]:
            while True:
                ev = stream.next_event(0.0)
                if ev is None:
                    break
                buffered.append(ev)
                parsed = self._parse_block_event(ev, block_id)
                if not parsed:
                    continue
                ev_name, epay = parsed
                if ev_name == "child_exited":
                    return "confirmed", "exited"
                if ev_name == "program_status_changed":
                    rec = epay.get("record") or {}
                    st = str(rec.get("state") or "")
                    upd = str(rec.get("updated_at") or "")
                    if _is_fresh_transition(st, upd):
                        if st == "blocked":
                            return "blocked_event", "blocked"
                        return "confirmed", st
            return "", ""

        while True:
            buffered: list[dict[str, Any]] = []
            now = time.monotonic()
            win_s = self.submit_confirm_s
            if deadline is not None:
                rem = deadline - now
                if rem <= 0:
                    if for_wait:
                        return {"outcome": "unconfirmed_clear", "enter_attempts": attempts}
                    return {
                        "outcome": "capture_failed",
                        "state": "capture_failed",
                        "detail": "deadline expired during post-Enter submission confirmation",
                        "enter_attempts": attempts,
                    }
                win_s = min(win_s, max(0.05, rem * 0.4) if for_wait else rem)
            win_deadline = now + win_s
            next_snap_at = now + min(0.2, max(0.05, win_s * 0.5))

            if stream.eof and attempts > 1 and self.enter_retry_delay_s > 0:
                settle_pause = min(0.2, win_s)
                if deadline is not None:
                    settle_pause = min(settle_pause, max(0.0, deadline - time.monotonic()))
                if settle_pause > 0:
                    time.sleep(settle_pause)

            while True:
                now = time.monotonic()
                if now >= win_deadline:
                    break
                poll_s = min(0.05, max(0.005, win_deadline - now))
                ev = stream.next_event(poll_s)
                if ev is not None:
                    buffered.append(ev)
                    parsed = self._parse_block_event(ev, block_id)
                    if parsed:
                        ev_name, epay = parsed
                        if ev_name == "child_exited":
                            if for_wait and buffered:
                                stream.prepend_events(buffered)
                            return {"outcome": "confirmed", "state": "exited", "enter_attempts": attempts}
                        if ev_name == "program_status_changed":
                            rec = epay.get("record") or {}
                            st = str(rec.get("state") or "")
                            upd = str(rec.get("updated_at") or "")
                            if _is_fresh_transition(st, upd):
                                if st == "blocked":
                                    return _classify_blocked_event(
                                        "program_status=blocked", buffered_events=buffered, attempt_no=attempts
                                    )
                                if for_wait and buffered:
                                    stream.prepend_events(buffered)
                                return {"outcome": "confirmed", "state": st, "enter_attempts": attempts}
                elif stream.eof:
                    break
                else:
                    now2 = time.monotonic()
                    if now2 >= next_snap_at and now2 < win_deadline:
                        next_snap_at = now2 + 0.2
                        snap_to = _rem_probe_timeout()
                        if snap_to is not None and snap_to <= 0:
                            break
                        try:
                            snap = self._block_program_status(
                                block_id, session_id, timeout_s=snap_to
                            )
                        except BstackError as exc:
                            return {
                                "outcome": "capture_failed",
                                "state": "capture_failed",
                                "detail": str(exc),
                                "enter_attempts": attempts,
                            }
                        if snap:
                            s_st = str(snap.get("state") or "")
                            s_upd = str(snap.get("updated_at") or "")
                            if _is_fresh_transition(s_st, s_upd):
                                if s_st == "blocked":
                                    return _classify_blocked_event(
                                        "program_status=blocked", buffered_events=buffered, attempt_no=attempts
                                    )
                                if for_wait and buffered:
                                    stream.prepend_events(buffered)
                                return {"outcome": "confirmed", "state": s_st, "enter_attempts": attempts}

            if _deadline_expired():
                if for_wait:
                    if buffered:
                        stream.prepend_events(buffered)
                    return {"outcome": "unconfirmed_clear", "enter_attempts": attempts}
                return {
                    "outcome": "capture_failed",
                    "state": "capture_failed",
                    "detail": "deadline expired during post-Enter submission confirmation",
                    "enter_attempts": attempts,
                }
            try:
                blk_state, blk_detail, post_ps, post_tail = self._is_blocked_with_status_and_tail(
                    block_id, session_id, timeout_s=_rem_probe_timeout()
                )
            except BstackError as exc:
                return {
                    "outcome": "capture_failed",
                    "state": "capture_failed",
                    "detail": str(exc),
                    "enter_attempts": attempts,
                }
            post_st = str(post_ps.get("state") or "") if post_ps else ""
            post_upd = str(post_ps.get("updated_at") or "") if post_ps else ""

            if post_ps and _is_fresh_transition(post_st, post_upd):
                if blk_state == "blocked" or post_st == "blocked":
                    draft_stuck = bool(post_tail) and self._draft_visible_in_tail(text, pre_paste_tail, post_tail)
                    if draft_stuck:
                        return {
                            "outcome": "blocked_unsubmitted",
                            "state": "blocked",
                            "detail": blk_detail,
                            "enter_attempts": attempts,
                        }
                    if for_wait and buffered:
                        stream.prepend_events(buffered)
                    return {
                        "outcome": "blocked_after_submit",
                        "state": "blocked",
                        "detail": blk_detail,
                        "enter_attempts": attempts,
                    }
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "confirmed", "state": post_st, "enter_attempts": attempts}

            if blk_state == "blocked":
                draft_stuck = bool(post_tail) and self._draft_visible_in_tail(text, pre_paste_tail, post_tail)
                if draft_stuck and post_upd == baseline_upd:
                    return {
                        "outcome": "blocked_unsubmitted",
                        "state": "blocked",
                        "detail": blk_detail,
                        "enter_attempts": attempts,
                    }
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {
                    "outcome": "blocked_after_submit",
                    "state": "blocked",
                    "detail": blk_detail,
                    "enter_attempts": attempts,
                }

            if blk_state == "unverified":
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {
                    "outcome": "capture_failed",
                    "state": "capture_failed",
                    "detail": blk_detail,
                    "enter_attempts": attempts,
                }

            draft_stuck = self._draft_visible_in_tail(text, pre_paste_tail, post_tail)
            if not draft_stuck:
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "unconfirmed_clear", "enter_attempts": attempts}

            if attempts >= max_attempts:
                return {
                    "outcome": "unsubmitted",
                    "state": "unsubmitted",
                    "observed_state": post_st or pre_st,
                    "enter_attempts": attempts,
                }

            backoff_s = max(0.0, self.enter_retry_delay_s) * attempts
            if deadline is not None:
                rem_after = deadline - time.monotonic()
                if rem_after <= 0.05:
                    return {
                        "outcome": "unsubmitted",
                        "state": "unsubmitted",
                        "observed_state": post_st or pre_st,
                        "enter_attempts": attempts,
                    }
                backoff_s = min(backoff_s, max(0.0, rem_after * 0.25))
            if backoff_s > 0:
                time.sleep(backoff_s)

            ev_outcome, ev_st = _drain_stream_for_confirmation(buffered)
            if ev_outcome:
                if ev_outcome == "blocked_event":
                    return _classify_blocked_event(
                        "program_status=blocked", buffered_events=buffered, attempt_no=attempts
                    )
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": ev_outcome, "state": ev_st, "enter_attempts": attempts}

            if _deadline_expired():
                return {
                    "outcome": "unsubmitted",
                    "state": "unsubmitted",
                    "observed_state": post_st or pre_st,
                    "enter_attempts": attempts,
                }
            try:
                blk2, det2, ps2, tail2 = self._is_blocked_with_status_and_tail(
                    block_id, session_id, timeout_s=_rem_probe_timeout()
                )
            except BstackError as exc:
                return {
                    "outcome": "capture_failed",
                    "state": "capture_failed",
                    "detail": str(exc),
                    "enter_attempts": attempts,
                }
            ps2_st = str(ps2.get("state") or "") if ps2 else ""
            ps2_upd = str(ps2.get("updated_at") or "") if ps2 else ""
            if ps2 and _is_fresh_transition(ps2_st, ps2_upd):
                if blk2 == "blocked" or ps2_st == "blocked":
                    still_stuck = bool(tail2) and self._draft_visible_in_tail(text, pre_paste_tail, tail2)
                    if still_stuck:
                        return {"outcome": "blocked_unsubmitted", "state": "blocked", "detail": det2, "enter_attempts": attempts}
                    if for_wait and buffered:
                        stream.prepend_events(buffered)
                    return {"outcome": "blocked_after_submit", "state": "blocked", "detail": det2, "enter_attempts": attempts}
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "confirmed", "state": ps2_st, "enter_attempts": attempts}
            if blk2 == "blocked":
                still_stuck = bool(tail2) and self._draft_visible_in_tail(text, pre_paste_tail, tail2)
                if still_stuck and ps2_upd == baseline_upd:
                    return {"outcome": "blocked_unsubmitted", "state": "blocked", "detail": det2, "enter_attempts": attempts}
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "blocked_after_submit", "state": "blocked", "detail": det2, "enter_attempts": attempts}
            if blk2 == "unverified":
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "capture_failed", "state": "capture_failed", "detail": det2, "enter_attempts": attempts}
            if require_settled and ps2_st not in ("idle", "done"):
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "confirmed", "state": ps2_st, "enter_attempts": attempts}
            if not self._draft_visible_in_tail(text, pre_paste_tail, tail2):
                if for_wait and buffered:
                    stream.prepend_events(buffered)
                return {"outcome": "unconfirmed_clear", "enter_attempts": attempts}
            if ensure_owner is not None:
                try:
                    ensure_owner()
                except _OwnershipLostError as exc:
                    raise _OwnershipLostError(
                        f"{exc} (pasted draft remained unsubmitted before Enter retry; draft_pasted=true, submitted=false)",
                        draft_pasted=True,
                    ) from exc

            retry_key_to = _rem_probe_timeout()
            if retry_key_to is not None and retry_key_to <= 0:
                return {
                    "outcome": "unsubmitted",
                    "state": "unsubmitted",
                    "observed_state": post_st or pre_st,
                    "enter_attempts": attempts,
                }
            _run([self.bin, "send-key", *s_args, "-b", block_id, "enter"], timeout_s=retry_key_to)
            attempts += 1

    def _send_line_with_status(
        self,
        block_id: str,
        text: str,
        session_id: str = "",
        *,
        require_settled: bool = False,
        ensure_owner: Callable[[], None] | None = None,
        stream: _RexEventStream | None = None,
        before_updated: str = "",
        pre_paste_tail: str = "",
        confirm_deadline: float | None = None,
        for_wait: bool = False,
    ) -> tuple[str, dict[str, Any] | None, str, set[str], dict[str, Any]]:
        """Send text (with bracketed paste when supported) and Enter with ownership, drain, and post-Enter verification."""
        s_args = self._session_arg(session_id)

        def _rem_pre_paste(stage: str) -> float | None:
            return self._remaining_timeout_strict(confirm_deadline, block_id=block_id, stage=stage)

        def _rem_post_paste() -> float | None:
            if confirm_deadline is None:
                return None
            return confirm_deadline - time.monotonic()

        if ensure_owner is not None:
            ensure_owner()
        use_bp = bool(text) and self._block_bracketed_paste(
            block_id, session_id, timeout_s=_rem_pre_paste("before send")
        )
        payload = self._format_send_payload(text, bracketed_paste=use_bp)
        _run([self.bin, "send", *s_args, "-b", block_id, "--", payload], timeout_s=_rem_pre_paste("before send"))
        delay_s = self._pre_enter_delay_s(text, bracketed_paste=use_bp)
        if delay_s > 0 and confirm_deadline is not None:
            delay_s = min(delay_s, max(0.0, (confirm_deadline - time.monotonic()) * 0.4))
        if delay_s > 0:
            time.sleep(delay_s)
        pre_blk_to = _rem_post_paste()
        if pre_blk_to is not None and pre_blk_to <= 0:
            return "timeout_before_enter", None, "deadline expired before pre-Enter dialog check", set(), {}
        try:
            blk_state, blk_detail, pre_enter_ps, _ = self._is_blocked_with_status_and_tail(
                block_id, session_id, timeout_s=pre_blk_to
            )
        except BstackError as exc:
            if "timed out" in str(exc).lower():
                return "timeout_before_enter", None, str(exc), set(), {}
            return "capture_failed", None, str(exc), set(), {}
        if blk_state == "blocked":
            return "blocked", pre_enter_ps, blk_detail, set(), {}
        if blk_state == "unverified":
            return "capture_failed", pre_enter_ps, blk_detail, set(), {}
        if require_settled:
            settled_to = _rem_post_paste()
            if settled_to is not None and settled_to <= 0:
                return "timeout_before_enter", pre_enter_ps, "deadline expired before pre-Enter status check", set(), {}
            try:
                cur_ps = self._block_program_status(block_id, session_id, timeout_s=settled_to)
            except BstackError as exc:
                if "timed out" in str(exc).lower():
                    return "timeout_before_enter", pre_enter_ps, str(exc), set(), {}
                return "capture_failed", pre_enter_ps, str(exc), set(), {}
            cur_st = str(cur_ps.get("state") or "") if cur_ps else ""
            if cur_ps is not None:
                pre_enter_ps = cur_ps
            if cur_st == "blocked":
                return "blocked", pre_enter_ps, "program_status=blocked", set(), {}
            if cur_st not in ("idle", "done"):
                return f"busy:{cur_st or 'none'}", pre_enter_ps, "", set(), {}
        if ensure_owner is not None:
            try:
                ensure_owner()
            except _OwnershipLostError as exc:
                raise _OwnershipLostError(
                    f"{exc} (text pasted before Enter; draft_pasted=true, submitted=false)",
                    draft_pasted=True,
                ) from exc

        drained_upds: set[str] = set()
        if stream is not None:
            pre_enter_upd = str(pre_enter_ps.get("updated_at") or "") if pre_enter_ps else ""
            pre_events: list[dict[str, Any]] = []
            while True:
                ev = stream.next_event(0.0)
                if ev is None:
                    break
                pre_events.append(ev)
            if pre_events:
                watermark_idx = -1
                for idx, ev in enumerate(pre_events):
                    parsed = self._parse_block_event(ev, block_id)
                    if not parsed:
                        continue
                    ev_name, epay = parsed
                    if ev_name == "child_exited":
                        return "exited", pre_enter_ps, f"exit_code={epay.get('exit_code')}", drained_upds, {}
                    if ev_name == "program_status_changed":
                        upd = str((epay.get("record") or {}).get("updated_at") or "")
                        if pre_enter_upd and upd == pre_enter_upd:
                            watermark_idx = idx
                drop_until = -1
                if watermark_idx >= 0:
                    drop_until = watermark_idx
                elif pre_enter_upd and pre_enter_upd != before_updated:
                    drop_until = len(pre_events) - 1
                if drop_until >= 0:
                    for ev in pre_events[: drop_until + 1]:
                        parsed = self._parse_block_event(ev, block_id)
                        if parsed and parsed[0] == "program_status_changed":
                            upd = str((parsed[1].get("record") or {}).get("updated_at") or "")
                            if upd:
                                drained_upds.add(upd)
                    remaining = pre_events[drop_until + 1 :]
                else:
                    remaining = pre_events

                stale_upds: set[str] = set(drained_upds)
                if before_updated:
                    stale_upds.add(before_updated)
                if pre_enter_upd:
                    stale_upds.add(pre_enter_upd)
                post_last_state = ""
                for ev in remaining:
                    parsed = self._parse_block_event(ev, block_id)
                    if not parsed or parsed[0] != "program_status_changed":
                        continue
                    rec = parsed[1].get("record") or {}
                    st = str(rec.get("state") or "")
                    upd = str(rec.get("updated_at") or "")
                    if upd and upd in stale_upds:
                        continue
                    if st:
                        post_last_state = st
                if post_last_state == "blocked":
                    return "blocked", pre_enter_ps, "program_status=blocked", drained_upds, {}
                if require_settled and post_last_state and post_last_state not in ("idle", "done"):
                    return f"busy:{post_last_state}", pre_enter_ps, "", drained_upds, {}
                if remaining:
                    stream.prepend_events(remaining)

        pre_enter_st = str(pre_enter_ps.get("state") or "") if pre_enter_ps else ""
        pre_enter_upd = str(pre_enter_ps.get("updated_at") or "") if pre_enter_ps else ""
        should_confirm = bool(
            self.submit_confirm_s > 0
            and pre_enter_st in ("idle", "done")
            and pre_enter_upd
        )
        enter_to = _rem_post_paste()
        if enter_to is not None and enter_to <= 0:
            return "timeout_before_enter", pre_enter_ps, "deadline expired before sending Enter", set(), {}
        local_stream: _RexEventStream | None = None
        if should_confirm and stream is None:
            local_stream = _RexEventStream([self.bin, "events", "-s", session_id or block_id, "--json"])
        confirm_stream = stream if stream is not None else local_stream
        try:
            try:
                _run([self.bin, "send-key", *s_args, "-b", block_id, "enter"], timeout_s=enter_to)
            except BstackError as exc:
                return "timeout_before_enter", pre_enter_ps, str(exc), drained_upds, {}
            if not should_confirm or confirm_stream is None:
                return "sent", pre_enter_ps, "", drained_upds, {"outcome": "unverified_pass", "enter_attempts": 1}
            ignored_upds: set[str] = set(drained_upds)
            if before_updated:
                ignored_upds.add(before_updated)
            if pre_enter_upd:
                ignored_upds.add(pre_enter_upd)
            confirm_info = self._confirm_enter_submission(
                block_id=block_id,
                session_id=session_id,
                text=text,
                pre_paste_tail=pre_paste_tail,
                pre_enter_ps=pre_enter_ps,
                stream=confirm_stream,
                ignored_upds=ignored_upds,
                require_settled=require_settled,
                ensure_owner=ensure_owner,
                deadline=confirm_deadline,
                for_wait=for_wait,
            )
            outcome = str(confirm_info.get("outcome") or "confirmed")
            if outcome in ("confirmed", "unconfirmed_clear", "unverified_pass"):
                return "sent", pre_enter_ps, "", drained_upds, confirm_info
            return outcome, pre_enter_ps, str(confirm_info.get("detail") or ""), drained_upds, confirm_info
        finally:
            if local_stream is not None:
                local_stream.close()

    def _send_line(
        self,
        block_id: str,
        text: str,
        session_id: str = "",
        *,
        require_settled: bool = False,
    ) -> str:
        """Send text and Enter unless a trust/approval dialog, capture error, or resumed work intervenes before Enter."""
        line_res, _, _, _, _ = self._send_line_with_status(
            block_id, text, session_id, require_settled=require_settled
        )
        return line_res

    def _parse_block_event(self, ev: dict[str, Any], block_id: str) -> tuple[str, dict[str, Any]] | None:
        inner = (ev.get("payload") or {}).get("event") or {}
        if inner.get("type") != "block_event":
            return None
        bpay = inner.get("payload") or {}
        if bpay.get("block_id") != block_id:
            return None
        return str(bpay.get("name") or ""), (bpay.get("payload") or {})

    def _wait_for_startup(self, block_id: str, session_id: str, runner: str) -> tuple[str, str]:
        """Fail-closed startup gate: returns (state, detail) where state is ready/blocked/exited/timeout."""
        timeout_s = self.startup_timeout_s
        if runner == "cursor" and not self._explicit_startup_timeout and timeout_s < 60.0:
            timeout_s = 60.0
        deadline = time.monotonic() + timeout_s
        paste_seen_at: float | None = None
        require_osc = runner in OSC_READY_RUNNERS
        stream = _RexEventStream([self.bin, "events", "-s", session_id or block_id, "--json"])
        try:
            while time.monotonic() < deadline:
                # 1. Drain any already-queued events without spinning on client_connected noise
                while True:
                    ev = stream.next_event(0.0)
                    if ev is None:
                        break
                    parsed = self._parse_block_event(ev, block_id)
                    if parsed:
                        ev_name, epay = parsed
                        if ev_name == "child_exited":
                            code = epay.get("exit_code")
                            tail = "\n".join(self._capture_text(block_id, session_id).splitlines()[-5:])
                            return "exited", f"exit_code={code}" + (f"\n{tail}" if tail else "")
                        if ev_name == "program_status_changed":
                            st = str((epay.get("record") or {}).get("state") or "")
                            if st == "blocked":
                                return "blocked", "program_status=blocked"
                            if st in ("idle", "done"):
                                cap_ok, cap_tail, _ = self._capture_dialog_tail_checked(block_id, session_id)
                                if cap_ok:
                                    if TRUST_DIALOG_RE.search(cap_tail):
                                        return "blocked", "trust/approval dialog detected"
                                    return "ready", ""

                # 2. Check process exit (fail closed on immediate crash / missing binary)
                proc = self._block_process(block_id, session_id)
                if proc.get("last_exit") is not None:
                    tail = "\n".join(self._capture_text(block_id, session_id).splitlines()[-5:])
                    return "exited", f"last_exit={proc.get('last_exit')}" + (f"\n{tail}" if tail else "")

                # 3. Check bottom dialog region for trust/approval prompts before accepting any ready signal
                cap_ok, cap, _ = self._capture_dialog_tail_checked(block_id, session_id)
                if cap_ok and TRUST_DIALOG_RE.search(cap):
                    return "blocked", "trust/approval dialog detected"

                # 4. Positive OSC 7501 signal (require verified screen capture so unreadable dialogs never pass)
                status = self._block_program_status(block_id, session_id)
                if status:
                    st = str(status.get("state") or "")
                    if st == "blocked":
                        return "blocked", "program_status=blocked"
                    if st in ("idle", "done") and cap_ok:
                        return "ready", ""

                # 5. Bracketed-paste TUI fallback only for runners without native OSC 7501 ready
                if not require_osc:
                    if cap_ok and self._block_bracketed_paste(block_id, session_id) and cap.strip():
                        if paste_seen_at is None:
                            paste_seen_at = time.monotonic()
                        elif (time.monotonic() - paste_seen_at) >= self.paste_settle_s:
                            return "ready", ""
                    else:
                        paste_seen_at = None

                time.sleep(min(0.25, max(0.02, deadline - time.monotonic())))
            return "timeout", f"timed out after {self.startup_timeout_s}s"
        finally:
            stream.close()

    def _launch_argv(self, runner: str, runner_args: list[str]) -> list[str]:
        return ["env", "DISABLE_AUTO_UPDATE=true", runner_binary(runner), *runner_args]

    def _bootstrap_block(
        self,
        *,
        block_id: str,
        session_id: str,
        window_id: str,
        label: str,
        name: str,
        runner: str,
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        extra_fields: dict[str, Any] | None = None,
        on_spawned: Callable[[dict[str, Any]], None] | None = None,
        on_first_prompt_submitted: Callable[[dict[str, Any]], None] | None = None,
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        strict_cross_type_check: bool = False,
    ) -> dict[str, Any]:
        extra = dict(extra_fields) if extra_fields else {}
        if on_spawned is not None:
            on_spawned({"host": "rex", "workspace_id": session_id, "tab_id": window_id, "pane_id": block_id})
        ready_state, ready_detail = self._wait_for_startup(block_id, session_id, runner)
        if ready_state == "blocked":
            return {
                "host": "rex",
                "status": "blocked",
                "state": "blocked",
                "submitted": False,
                "prompt_stage": "startup",
                "delivery_stage": "startup",
                "draft_pasted": False,
                "workspace_id": session_id,
                "tab_id": window_id,
                "pane_id": block_id,
                "label": label,
                "name": name,
                "runner": runner,
                "note": "Runner paused on a trust/approval prompt; approve it directly in the Rex tab.",
                **extra,
            }
        if ready_state != "ready":
            suffix = f" ({ready_detail})" if ready_detail else ""
            raise BstackError(
                f"Runner '{runner}' failed to reach ready state in Rex tab '{label}': {ready_state}{suffix}"
            )

        owner_check = (
            (lambda: self._verify_rex_unique_owner_before_delivery(session_id, window_id, block_id, label, name))
            if strict_cross_type_check
            else None
        )

        first_prompt_submitted = False
        fp_wait = False
        if first_prompt:
            if owner_check is not None:
                owner_check()
            fp_wait = (
                strict_cross_type_check
                or runner in OSC_READY_RUNNERS
                or self._block_program_status(block_id, session_id) is not None
            )
            fp_res = self._send_to_block(
                block_id=block_id,
                session_id=session_id,
                text=first_prompt,
                wait=fp_wait,
                timeout_ms=timeout_ms if timeout_ms is not None else 15000,
                runner=runner,
                on_submitted=on_first_prompt_submitted,
                ensure_owner=owner_check,
            )
            first_prompt_submitted = bool(fp_res.get("submitted", False))
            if fp_res.get("status") == "blocked" or fp_res.get("state") == "blocked":
                out_blk: dict[str, Any] = {
                    "host": "rex",
                    "status": "blocked",
                    "state": "blocked",
                    "submitted": False,
                    "prompt_stage": "first_prompt",
                    "delivery_stage": str(fp_res.get("delivery_stage") or ("after_submit" if first_prompt_submitted else "before_paste")),
                    "draft_pasted": bool(fp_res.get("draft_pasted", False)),
                    "workspace_id": session_id,
                    "tab_id": window_id,
                    "pane_id": block_id,
                    "label": label,
                    "name": name,
                    "runner": runner,
                    **extra,
                }
                if first_prompt_submitted:
                    out_blk["first_prompt_submitted"] = True
                return out_blk
            if fp_res.get("status") == "error":
                raise BstackError(
                    f"Rex first prompt delivery failed ({fp_res.get('state')}) in fresh tab "
                    f"'{label}' ({window_id}/{block_id}); "
                    f"draft_pasted={str(bool(fp_res.get('draft_pasted'))).lower()}, "
                    f"submitted=false: {fp_res.get('note', '')}"
                )
            if fp_wait:
                fp_state = str(fp_res.get("state") or "")
                if fp_state not in ("idle", "done"):
                    raise BstackError(
                        f"Rex first prompt ended in unexpected state '{fp_state or 'unknown'}' in fresh tab "
                        f"'{label}' ({window_id}/{block_id}); "
                        f"first_prompt_submitted={str(first_prompt_submitted).lower()}, "
                        "boot prompt withheld (submitted=false)."
                    )
            elif self.send_delay_s > 0:
                time.sleep(min(1.0, self.send_delay_s * 5))

        final_status = "launched"
        end_state = ""
        submitted = False
        delivery_stage = ""
        draft_pasted = False
        if prompt:
            if owner_check is not None:
                owner_check()
            boot_require_settled = bool(strict_cross_type_check and first_prompt and fp_wait and first_prompt_submitted)
            res = self._send_to_block(
                block_id=block_id,
                session_id=session_id,
                text=prompt,
                wait=wait,
                timeout_ms=timeout_ms,
                report_file=report_file,
                runner=runner,
                on_submitted=on_submitted,
                require_settled=boot_require_settled,
                ensure_owner=owner_check,
            )
            submitted = bool(res.get("submitted", False))
            delivery_stage = str(res.get("delivery_stage") or "")
            draft_pasted = bool(res.get("draft_pasted", False))
            if res.get("status") == "blocked" or res.get("state") == "blocked":
                final_status = "blocked"
                end_state = "blocked"
            elif res.get("status") == "error":
                raise BstackError(
                    f"Rex boot prompt delivery failed ({res.get('state')}) in fresh tab '{label}' "
                    f"({window_id}/{block_id}); first_prompt_submitted={str(first_prompt_submitted).lower()}, "
                    f"draft_pasted={str(draft_pasted).lower()}, submitted=false: {res.get('note', '')}"
                )
            elif wait:
                end_state = str(res.get("state") or "")
                if end_state in ("idle", "done"):
                    final_status = "completed"
                else:
                    raise BstackError(
                        f"Rex runner '{name}' ended in unexpected state '{end_state}' before completing."
                    )

        out: dict[str, Any] = {
            "host": "rex",
            "status": final_status,
            "submitted": submitted,
            "workspace_id": session_id,
            "tab_id": window_id,
            "pane_id": block_id,
            "label": label,
            "name": name,
            "runner": runner,
            **extra,
        }
        if first_prompt_submitted:
            out["first_prompt_submitted"] = True
        if final_status == "blocked":
            out["prompt_stage"] = "boot_prompt"
            if delivery_stage:
                out["delivery_stage"] = delivery_stage
            out["draft_pasted"] = draft_pasted
        if end_state:
            out["state"] = end_state
        return out

    def _verify_rex_clean_before_create(
        self,
        session_id: str,
        label: str,
        name: str,
        *,
        expected_retired_window_id: str = "",
        expected_retired_block_id: str = "",
        expected_retired_label: str = "",
        expected_retired_name: str = "",
    ) -> None:
        """Fail-closed cross-type pre-create duplicate and retiree check right before `rex window new` (B02)."""
        view_data = self._window_ls(session_id)
        windows = [w for w in view_data["windows"] if isinstance(w, dict)]
        if expected_retired_window_id:
            ret_win = next((w for w in windows if str(w.get("window_id") or "") == expected_retired_window_id), None)
            if ret_win is None or (expected_retired_label and str(ret_win.get("label") or "").strip() != expected_retired_label):
                raise BstackError(
                    f"Pre-create Rex inventory missing expected retired window '{expected_retired_window_id}' "
                    f"('{expected_retired_label}'); withholding launch."
                )
            if expected_retired_block_id:
                ret_blk = next(
                    (b for b in self._iter_window_blocks(ret_win) if str(b.get("block_id") or "") == expected_retired_block_id),
                    None,
                )
                if ret_blk is None or (expected_retired_name and str(ret_blk.get("label") or "").strip() != expected_retired_name):
                    raise BstackError(
                        f"Pre-create Rex inventory missing expected retired block '{expected_retired_block_id}' "
                        f"('{expected_retired_name}'); withholding launch."
                    )
        for win in windows:
            wid = str(win.get("window_id") or "")
            wlabel = str(win.get("label") or "").strip()
            if wlabel and wlabel.lower() in (label.lower(), name.lower()):
                raise BstackError(
                    f"Competing Rex window '{wid}' appeared owning '{wlabel}' before create; withholding launch."
                )
            for blk in self._iter_window_blocks(win):
                bid = str(blk.get("block_id") or "")
                blabel = str(blk.get("label") or "").strip()
                if self._is_named_block_label(blabel) and blabel.lower() in (label.lower(), name.lower()):
                    raise BstackError(
                        f"Competing Rex block '{bid}' (in window '{wid}') appeared owning '{blabel}' before create; "
                        "withholding launch."
                    )

    def _verify_rex_unique_owner_before_delivery(
        self,
        session_id: str,
        window_id: str,
        block_id: str,
        label: str,
        name: str,
    ) -> None:
        """Recheck unique ownership by fresh Rex IDs right before delivering any prompt (B02)."""
        view_data = self._window_ls(session_id)
        windows = [w for w in view_data["windows"] if isinstance(w, dict)]
        cur_win = next((w for w in windows if str(w.get("window_id") or "") == window_id), None)
        if cur_win is None or str(cur_win.get("label") or "").strip().lower() != label.lower():
            raise _OwnershipLostError(
                f"Fresh Rex window '{window_id}' does not hold expected label '{label}'; withholding prompt delivery."
            )
        cur_blk = next(
            (b for b in self._iter_window_blocks(cur_win) if str(b.get("block_id") or "") == block_id),
            None,
        )
        if cur_blk is None or str(cur_blk.get("label") or "").strip().lower() != name.lower():
            raise _OwnershipLostError(
                f"Fresh Rex block '{block_id}' in window '{window_id}' does not hold expected name '{name}'; "
                "withholding prompt delivery."
            )
        target_aliases = {label.lower(), name.lower()}
        for win in windows:
            wid = str(win.get("window_id") or "")
            wlabel = str(win.get("label") or "").strip()
            if wid != window_id and wlabel and wlabel.lower() in target_aliases:
                raise _OwnershipLostError(
                    f"Competing Rex window '{wid}' appeared owning '{wlabel}' after create; "
                    f"withholding prompt delivery for fresh tab '{window_id}'/'{block_id}'."
                )
            for blk in self._iter_window_blocks(win):
                bid = str(blk.get("block_id") or "")
                blabel = str(blk.get("label") or "").strip()
                if bid != block_id and self._is_named_block_label(blabel) and blabel.lower() in target_aliases:
                    raise _OwnershipLostError(
                        f"Competing Rex block '{bid}' (in window '{wid}') appeared owning '{blabel}' after create; "
                        f"withholding prompt delivery for fresh tab '{window_id}'/'{block_id}'."
                    )

    def spawn(
        self,
        *,
        cwd: str,
        label: str,
        name: str,
        runner: str,
        runner_args: list[str],
        workspace_id: str = "",
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        dry_run: bool = False,
        on_create_attempt: Callable[[], None] | None = None,
        on_spawned: Callable[[dict[str, Any]], None] | None = None,
        on_first_prompt_submitted: Callable[[dict[str, Any]], None] | None = None,
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        require_block_rename: bool = False,
        strict_cross_type_check: bool = False,
        expected_retired_window_id: str = "",
        expected_retired_block_id: str = "",
        expected_retired_label: str = "",
        expected_retired_name: str = "",
    ) -> dict[str, Any]:
        session_id = workspace_id or self.env.get("REX_BLOCK", "")
        win_cmd = [
            self.bin, "window", "new",
            *(["-s", session_id] if session_id else []),
            label,
            "-c", cwd,
            "--focus=false",
            "--interactive",
            "--keep-open",
            "--json",
            "--", *self._launch_argv(runner, runner_args),
        ]

        if dry_run:
            s_args = self._session_arg(session_id)
            planned = [
                win_cmd,
                [self.bin, "block", "rename", *s_args, "<block-id>", name],
            ]
            for text in [t for t in (first_prompt, prompt) if t]:
                planned.append([self.bin, "send", *s_args, "-b", "<block-id>", "--", text])
                planned.append([self.bin, "send-key", *s_args, "-b", "<block-id>", "enter"])
            return {
                "host": "rex",
                "status": "dry-run",
                "workspace_id": session_id,
                "label": label,
                "name": name,
                "runner": runner,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        if not session_id:
            raise BstackError("REX_BLOCK is not set; run inside Rex or pass --session <id>")
        if strict_cross_type_check:
            self._verify_rex_clean_before_create(
                session_id,
                label,
                name,
                expected_retired_window_id=expected_retired_window_id,
                expected_retired_block_id=expected_retired_block_id,
                expected_retired_label=expected_retired_label,
                expected_retired_name=expected_retired_name,
            )
        else:
            self._check_duplicate_in_session(session_id, label, name)

        if on_create_attempt is not None:
            on_create_attempt()
        created = _parse_json(_run(win_cmd).stdout, "rex window new")
        raw_wid = created.get("window_id") if isinstance(created, dict) else None
        window_id = raw_wid.strip() if isinstance(raw_wid, str) else ""
        raw_blocks = created.get("block_ids") if isinstance(created, dict) else None
        raw_bid = raw_blocks[0] if (isinstance(raw_blocks, list) and raw_blocks) else None
        block_id = raw_bid.strip() if isinstance(raw_bid, str) else ""
        if (window_id or block_id) and on_spawned is not None:
            on_spawned({"host": "rex", "workspace_id": session_id, "tab_id": window_id, "pane_id": block_id})
        if not window_id or not block_id:
            raise BstackError(f"Failed to parse window_id/block_ids from rex window new: {created}")
        ren = _run([self.bin, "block", "rename", *self._session_arg(session_id), block_id, name], check=False)
        if require_block_rename and ren.returncode != 0:
            detail = (ren.stderr or ren.stdout).strip() or f"exit {ren.returncode}"
            raise BstackError(
                f"Failed to rename fresh Rex block '{block_id}' in window '{window_id}' to '{name}': {detail}"
            )
        if strict_cross_type_check:
            self._verify_rex_unique_owner_before_delivery(session_id, window_id, block_id, label, name)

        return self._bootstrap_block(
            block_id=block_id,
            session_id=session_id,
            window_id=window_id,
            label=label,
            name=name,
            runner=runner,
            first_prompt=first_prompt,
            prompt=prompt,
            wait=wait,
            timeout_ms=timeout_ms,
            report_file=report_file,
            on_spawned=None,
            on_first_prompt_submitted=on_first_prompt_submitted,
            on_submitted=on_submitted,
            strict_cross_type_check=strict_cross_type_check,
        )

    def open_coordinator(
        self,
        *,
        cwd: str,
        label: str,
        name: str,
        runner: str,
        runner_args: list[str],
        role: str,
        first_prompt: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        ws_label = format_workspace_label(label)
        tab_label = format_tab_label(ws_label, "ctrl")
        skill_cmd = skill_invocation(runner, "bstack-control", role)
        new_cmd = [
            self.bin, "new", ws_label,
            "-c", cwd,
            "--window", tab_label,
            "--interactive",
            "--keep-open",
            "--json",
            "--", *self._launch_argv(runner, runner_args),
        ]

        if dry_run:
            planned = [
                new_cmd,
                [self.bin, "block", "rename", "-s", "<session-id>", "<block-id>", name],
            ]
            for text in [t for t in (first_prompt, skill_cmd) if t]:
                planned.append([self.bin, "send", "-s", "<session-id>", "-b", "<block-id>", "--", text])
                planned.append([self.bin, "send-key", "-s", "<session-id>", "-b", "<block-id>", "enter"])
            return {
                "host": "rex",
                "status": "dry-run",
                "label": ws_label,
                "tab_label": tab_label,
                "name": name,
                "role": role,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        ls_data = _parse_json(_run([self.bin, "ls", "--json"]).stdout, "rex ls")
        for s in ls_data.get("sessions") or []:
            if isinstance(s, dict) and (s.get("label") or "").lower() == ws_label.lower():
                raise BstackError(f"Rex session '{ws_label}' already exists.")

        created = _parse_json(_run(new_cmd).stdout, "rex new")
        session_id = str(created.get("session_id") or "")
        init_wins = created.get("initial_windows") or []
        block_ids = (init_wins[0].get("block_ids") or []) if init_wins and isinstance(init_wins[0], dict) else []
        window_id = str(init_wins[0].get("window_id") or "") if init_wins and isinstance(init_wins[0], dict) else ""
        if not session_id or not block_ids:
            raise BstackError(f"Failed to parse session_id/block_ids from rex new: {created}")
        block_id = str(block_ids[0])
        _run([self.bin, "block", "rename", "-s", session_id, block_id, name], check=False)

        ready_state, ready_detail = self._wait_for_startup(block_id, session_id, runner)
        if ready_state == "blocked":
            return {
                "host": "rex",
                "status": "blocked",
                "state": "blocked",
                "workspace_id": session_id,
                "tab_id": window_id,
                "pane_id": block_id,
                "label": ws_label,
                "tab_label": tab_label,
                "name": name,
                "role": role,
                "note": "Coordinator paused on a trust/approval prompt; approve it directly in Rex.",
            }
        if ready_state != "ready":
            suffix = f" ({ready_detail})" if ready_detail else ""
            raise BstackError(
                f"Coordinator '{name}' failed to reach ready state in Rex session '{ws_label}': {ready_state}{suffix}"
            )

        if first_prompt:
            fp_wait = runner in OSC_READY_RUNNERS or self._block_program_status(block_id, session_id) is not None
            fp_res = self._send_to_block(
                block_id=block_id,
                session_id=session_id,
                text=first_prompt,
                wait=fp_wait,
                timeout_ms=15000,
            )
            if fp_res.get("status") == "blocked" or fp_res.get("state") == "blocked":
                return {
                    "host": "rex",
                    "status": "blocked",
                    "state": "blocked",
                    "workspace_id": session_id,
                    "tab_id": window_id,
                    "pane_id": block_id,
                    "label": ws_label,
                    "tab_label": tab_label,
                    "name": name,
                    "role": role,
                }
            if fp_res.get("status") == "error":
                raise BstackError(
                    f"Coordinator '{name}' first prompt delivery failed ({fp_res.get('state')}) in Rex session "
                    f"'{ws_label}' ({window_id}/{block_id}); draft_pasted={str(bool(fp_res.get('draft_pasted'))).lower()}, "
                    f"submitted=false: {fp_res.get('note', '')}"
                )
            if not fp_wait and self.send_delay_s > 0:
                time.sleep(min(1.0, self.send_delay_s * 5))
        role_res = self._send_to_block(block_id=block_id, session_id=session_id, text=skill_cmd, wait=False)
        if role_res.get("status") == "blocked" or role_res.get("state") == "blocked":
            return {
                "host": "rex",
                "status": "blocked",
                "state": "blocked",
                "workspace_id": session_id,
                "tab_id": window_id,
                "pane_id": block_id,
                "label": ws_label,
                "tab_label": tab_label,
                "name": name,
                "role": role,
            }
        if role_res.get("status") == "error":
            raise BstackError(
                f"Coordinator '{name}' boot prompt delivery failed ({role_res.get('state')}) in Rex session "
                f"'{ws_label}' ({window_id}/{block_id}); draft_pasted={str(bool(role_res.get('draft_pasted'))).lower()}, "
                f"submitted=false: {role_res.get('note', '')}"
            )

        return {
            "host": "rex",
            "status": "launched",
            "workspace_id": session_id,
            "tab_id": window_id,
            "pane_id": block_id,
            "label": ws_label,
            "tab_label": tab_label,
            "name": name,
            "role": role,
        }

    def _resolve_rex_rename_context(
        self,
        *,
        target: str = "",
        workspace_id: str = "",
        require_pane: bool = True,
        for_handoff: bool = False,
    ) -> dict[str, Any]:
        if not shutil.which(self.bin) and not Path(self.bin).is_file():
            raise _HostUnavailableError(f"Rex binary not found: {self.bin}")

        sid = ""
        win_id = ""
        blk_id = ""
        old_tab_label = ""
        old_pane_name = ""

        def _pick_sole_non_board(target_win: dict[str, Any], label_hint: str) -> tuple[str, str]:
            blocks = [
                b for b in self._iter_window_blocks(target_win)
                if str(b.get("block_id") or "")
            ]
            non_board = [
                b for b in blocks
                if not self._is_board_block_label(str(b.get("label") or ""))
            ]
            if len(non_board) == 1:
                return str(non_board[0].get("block_id") or ""), str(non_board[0].get("label") or "")
            if len(non_board) > 1:
                desc = ", ".join(
                    f"{b.get('label')} ({b.get('block_id')})"
                    if self._is_named_block_label(str(b.get("label") or ""))
                    else str(b.get("block_id") or "")
                    for b in non_board
                )
                raise BstackError(
                    f"Rex window '{label_hint}' has multiple non-board panes ({desc}); "
                    "pass an explicit pane name or block ID."
                )
            raise BstackError(f"Rex window '{label_hint}' has no targetable pane.")

        if target:
            try:
                view_data = self._window_ls(workspace_id)
            except BstackError as exc:
                raise _HostUnavailableError(str(exc)) from exc
            sid = str(view_data.get("session_id") or workspace_id or self.env.get("REX_BLOCK", ""))
            windows = [w for w in (view_data.get("windows") or []) if isinstance(w, dict)]

            if target.startswith("window:"):
                w_obj = next((w for w in windows if str(w.get("window_id") or "") == target), None)
                if w_obj is None:
                    raise BstackError(f"Rex window not found: '{target}'")
                win_id = str(w_obj.get("window_id") or "")
                old_tab_label = str(w_obj.get("label") or "")
                if require_pane:
                    blk_id, old_pane_name = _pick_sole_non_board(w_obj, old_tab_label or win_id)
            elif target.startswith("block:"):
                found_pair: tuple[dict[str, Any], dict[str, Any]] | None = None
                for w in windows:
                    for b in self._iter_window_blocks(w):
                        if str(b.get("block_id") or "") == target:
                            found_pair = (w, b)
                            break
                    if found_pair:
                        break
                if found_pair is None:
                    raise BstackError(f"Rex block not found: '{target}'")
                w_obj, b_obj = found_pair
                win_id = str(w_obj.get("window_id") or "")
                old_tab_label = str(w_obj.get("label") or "")
                blk_id = str(b_obj.get("block_id") or "")
                old_pane_name = str(b_obj.get("label") or "")
            else:
                t_low = target.strip().lower()
                win_matches = [
                    w for w in windows
                    if str(w.get("label") or "").strip().lower() == t_low
                ]
                blk_matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
                for w in windows:
                    for b in self._iter_window_blocks(w):
                        b_lbl = str(b.get("label") or "").strip()
                        if self._is_named_block_label(b_lbl) and b_lbl.lower() == t_low:
                            blk_matches.append((w, b))

                owner_wids: dict[str, list[str]] = {}
                for w in win_matches:
                    wid = str(w.get("window_id") or "")
                    if wid:
                        owner_wids.setdefault(wid, []).append(f"window {wid}")
                for w, b in blk_matches:
                    wid = str(w.get("window_id") or "")
                    bid = str(b.get("block_id") or "")
                    if wid:
                        owner_wids.setdefault(wid, []).append(f"block {bid}")

                if not owner_wids:
                    raise BstackError(f"Rex target not found: '{target}'")
                if len(owner_wids) > 1:
                    desc = ", ".join(f"{wid} ({'/'.join(srcs)})" for wid, srcs in sorted(owner_wids.items()))
                    raise BstackError(
                        f"Ambiguous Rex target '{target}' matches multiple windows ({desc}); "
                        "pass an explicit window or block ID."
                    )

                only_wid = next(iter(owner_wids))
                w_obj = next(w for w in windows if str(w.get("window_id") or "") == only_wid)
                win_id = only_wid
                old_tab_label = str(w_obj.get("label") or "")
                if not require_pane:
                    if len(blk_matches) == 1:
                        blk_id = str(blk_matches[0][1].get("block_id") or "")
                        old_pane_name = str(blk_matches[0][1].get("label") or "")
                else:
                    if len(blk_matches) > 1:
                        bids = ", ".join(str(b.get("block_id") or "") for _, b in blk_matches)
                        raise BstackError(
                            f"Ambiguous Rex target '{target}' matches multiple panes ({bids}); pass a full block ID."
                        )
                    if len(blk_matches) == 1:
                        blk_id = str(blk_matches[0][1].get("block_id") or "")
                        old_pane_name = str(blk_matches[0][1].get("label") or "")
                    else:
                        blk_id, old_pane_name = _pick_sole_non_board(w_obj, old_tab_label or win_id)
        else:
            ctx = self.detect()
            cur_blk = ctx.pane_id or self.env.get("REX_BLOCK", "")
            if not cur_blk:
                raise _HostUnavailableError("REX_BLOCK is not set; pass a target or run inside Rex.")
            sid_hint = workspace_id or ctx.workspace_id or cur_blk
            try:
                view_data = self._window_ls(sid_hint)
            except BstackError as exc:
                raise _HostUnavailableError(str(exc)) from exc
            sid = str(view_data.get("session_id") or sid_hint)
            for w in view_data.get("windows") or []:
                if not isinstance(w, dict):
                    continue
                for b in self._iter_window_blocks(w):
                    if str(b.get("block_id") or "") == cur_blk:
                        win_id = str(w.get("window_id") or "")
                        old_tab_label = str(w.get("label") or "")
                        blk_id = cur_blk
                        old_pane_name = str(b.get("label") or "")
                        break
                if win_id:
                    break
            if not win_id:
                raise BstackError(f"Rex block '{cur_blk}' not found in session '{sid}'.")

        if for_handoff:
            if not win_id or not blk_id:
                raise BstackError(f"Could not resolve Rex window/block for '{target or 'current'}'.")
            if self._is_board_block_label(old_pane_name):
                raise BstackError("Refusing to hand off a bstack-board pane; target the coordinator pane instead.")
            if is_pair_agent_name(old_pane_name) or is_pair_tab_label(old_tab_label):
                bad_pair = old_pane_name if is_pair_agent_name(old_pane_name) else old_tab_label
                raise BstackError(
                    f"Refusing to hand off pair companion pane '{bad_pair}'; target the coordinator pane instead."
                )
            for bad_cand, as_tab in ((old_tab_label, True), (old_pane_name, False)):
                if bad_cand and (
                    is_non_ctrl_typed_name(bad_cand, "") if as_tab else is_non_ctrl_typed_name("", bad_cand)
                ):
                    raise BstackError(
                        f"Refusing to hand off non-coordinator tab/pane '{bad_cand}'; "
                        "run handoff from the coordinator tab or pass --from ctrl:<base>."
                    )

        other_tab_labels: set[str] = set()
        other_pane_names: set[str] = set()
        for w in view_data.get("windows") or []:
            if not isinstance(w, dict):
                continue
            w_id = str(w.get("window_id") or "")
            w_lbl = str(w.get("label") or "").strip()
            if w_id != win_id and w_lbl:
                other_tab_labels.add(w_lbl.lower())
            for b in self._iter_window_blocks(w):
                b_id = str(b.get("block_id") or "")
                b_lbl = str(b.get("label") or "").strip()
                if b_id != blk_id and self._is_named_block_label(b_lbl):
                    other_pane_names.add(b_lbl.lower())

        return {
            "session_id": sid,
            "session_label": str(view_data.get("label") or "").strip(),
            "window_id": win_id,
            "block_id": blk_id,
            "old_tab_label": old_tab_label,
            "old_pane_name": old_pane_name,
            "other_tab_labels": other_tab_labels,
            "other_pane_names": other_pane_names,
            "other_all_aliases": other_tab_labels | other_pane_names,
        }

    def _plan_rex_rename_cmds(
        self,
        *,
        session_id: str,
        window_id: str,
        block_id: str,
        new_tab_label: str = "",
        new_pane_name: str = "",
        old_tab_label: str = "",
        old_pane_name: str = "",
    ) -> list[list[str]]:
        s_args = self._session_arg(session_id)
        cmds: list[list[str]] = []
        if new_tab_label and window_id and new_tab_label != old_tab_label:
            cmds.append([self.bin, "window", "rename", *s_args, window_id, new_tab_label])
        if new_pane_name and block_id and new_pane_name != old_pane_name:
            cmds.append([self.bin, "block", "rename", *s_args, block_id, new_pane_name])
        return cmds

    def _guarded_rex_partial_rollback(
        self,
        *,
        session_id: str,
        window_id: str,
        block_id: str,
        completed_steps: list[dict[str, Any]],
    ) -> tuple[bool, list[str]]:
        """Reconcile live Rex inventory before undoing each completed rename step (B02)."""
        if not completed_steps:
            return True, []
        try:
            view_data = self._window_ls(session_id)
        except BstackError as exc:
            return False, [f"skipped rollback (cannot reconcile live Rex inventory: {exc})"]

        windows = [w for w in (view_data.get("windows") or []) if isinstance(w, dict)]
        cur_win = next((w for w in windows if str(w.get("window_id") or "") == window_id), None)
        cur_blk = (
            next((b for b in self._iter_window_blocks(cur_win) if str(b.get("block_id") or "") == block_id), None)
            if (cur_win is not None and block_id)
            else None
        )
        other_owners: dict[str, str] = {}
        for w in windows:
            wid = str(w.get("window_id") or "")
            wlbl = str(w.get("label") or "").strip()
            if wid and wid != window_id and wlbl:
                other_owners.setdefault(wlbl.lower(), f"window {wid}")
            for b in self._iter_window_blocks(w):
                bid = str(b.get("block_id") or "")
                blbl = str(b.get("label") or "").strip()
                if bid and bid != block_id and self._is_named_block_label(blbl):
                    other_owners.setdefault(blbl.lower(), f"block {bid}")

        issues: list[str] = []
        for step in reversed(completed_steps):
            kind = step["kind"]
            expected = step["expected"]
            restore_name = step["restore_name"]
            rb_cmd = step["rb_cmd"]

            if kind == "window":
                if cur_win is None or str(cur_win.get("label") or "").strip() != expected:
                    issues.append(f"skipped window rollback: window '{window_id}' no longer holds '{expected}'")
                    continue
            elif kind == "block":
                if cur_blk is None or str(cur_blk.get("label") or "").strip() != expected:
                    issues.append(f"skipped block rollback: block '{block_id}' no longer holds '{expected}'")
                    continue

            if restore_name and (kind == "window" or self._is_named_block_label(restore_name)):
                owner = other_owners.get(restore_name.lower())
                if owner:
                    issues.append(f"skipped {kind} rollback to '{restore_name}': {owner} already owns it")
                    continue

            res = _run(rb_cmd, check=False)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                issues.append(f"{shlex.join(rb_cmd)} (rc={res.returncode}: {detail})")
        return (len(issues) == 0), issues

    def _apply_rex_rename(
        self,
        *,
        session_id: str,
        window_id: str,
        block_id: str,
        new_tab_label: str = "",
        new_pane_name: str = "",
        old_tab_label: str = "",
        old_pane_name: str = "",
    ) -> list[list[str]]:
        s_args = self._session_arg(session_id)
        rollback_cmds: list[list[str]] = []
        completed_steps: list[dict[str, Any]] = []

        def _exec(kind: str, cmd: list[str], rb: list[str], expected: str, restore_name: str) -> None:
            res = _run(cmd, check=False)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                rb_note = ""
                if completed_steps:
                    rb_ok, rb_issues = self._guarded_rex_partial_rollback(
                        session_id=session_id,
                        window_id=window_id,
                        block_id=block_id,
                        completed_steps=completed_steps,
                    )
                    rb_note = (
                        " (rolled back prior rename steps)"
                        if rb_ok
                        else f" (incomplete/skipped rollback: {'; '.join(rb_issues)})"
                    )
                raise BstackError(f"Rex rename failed ({res.returncode}): {shlex.join(cmd)}\n{detail}{rb_note}")
            rollback_cmds.append(rb)
            completed_steps.append({
                "kind": kind,
                "rb_cmd": rb,
                "expected": expected,
                "restore_name": restore_name,
            })

        if new_tab_label and new_tab_label != old_tab_label:
            _exec(
                "window",
                [self.bin, "window", "rename", *s_args, window_id, new_tab_label],
                [self.bin, "window", "rename", *s_args, window_id, old_tab_label],
                new_tab_label,
                old_tab_label,
            )
        if new_pane_name and new_pane_name != old_pane_name:
            _exec(
                "block",
                [self.bin, "block", "rename", *s_args, block_id, new_pane_name],
                [self.bin, "block", "rename", *s_args, block_id, old_pane_name],
                new_pane_name,
                old_pane_name,
            )
        return rollback_cmds

    def _reconcile_rex_rollback(
        self,
        *,
        session_id: str,
        window_id: str,
        block_id: str,
        retired_tab: str,
        retired_name: str,
        old_tab_label: str,
        old_pane_name: str,
        clean_tab: str,
        clean_name: str,
        create_attempted: bool,
    ) -> tuple[bool, str]:
        """Reconcile live Rex inventory before rolling back a failed handoff."""
        try:
            view_data = self._window_ls(session_id)
        except BstackError:
            return False, "cannot reconcile live Rex inventory after failure"

        windows = [w for w in (view_data.get("windows") or []) if isinstance(w, dict)]
        cur_win = next((w for w in windows if str(w.get("window_id") or "") == window_id), None)
        if cur_win is None or str(cur_win.get("label") or "").strip() != retired_tab:
            return False, f"retiring window '{window_id}' no longer holds '{retired_tab}'"
        cur_blk = next(
            (b for b in self._iter_window_blocks(cur_win) if str(b.get("block_id") or "") == block_id),
            None,
        )
        if cur_blk is None or str(cur_blk.get("label") or "").strip() != retired_name:
            return False, f"retiring block '{block_id}' no longer holds '{retired_name}'"

        names_to_check: set[str] = set()
        if old_tab_label.strip():
            names_to_check.add(old_tab_label.strip().lower())
        if old_pane_name.strip() and self._is_named_block_label(old_pane_name):
            names_to_check.add(old_pane_name.strip().lower())
        if create_attempted:
            names_to_check.add(clean_tab.lower())
            names_to_check.add(clean_name.lower())

        for w in windows:
            wid = str(w.get("window_id") or "")
            wlbl = str(w.get("label") or "").strip()
            if wid != window_id and wlbl and wlbl.lower() in names_to_check:
                return False, f"window '{wid}' already owns '{wlbl}'"
            for b in self._iter_window_blocks(w):
                bid = str(b.get("block_id") or "")
                blbl = str(b.get("label") or "").strip()
                if bid != block_id and self._is_named_block_label(blbl) and blbl.lower() in names_to_check:
                    return False, f"block '{bid}' (in window '{wid}') already owns '{blbl}'"

        return True, ""

    def _validate_rex_rename_target(
        self,
        *,
        ctx: dict[str, Any],
        target: str,
        new_tab: str,
        new_name: str,
    ) -> None:
        if new_tab and not ctx["window_id"]:
            raise BstackError(f"Could not resolve Rex window_id for '{target or 'current'}'.")
        if new_name and not ctx["block_id"]:
            raise BstackError(f"Could not resolve Rex block_id for '{target or 'current'}'.")
        other_aliases = ctx["other_all_aliases"]
        if new_tab and new_tab.lower() in other_aliases:
            raise BstackError(f"Rex label/alias '{new_tab}' already exists in this session.")
        if new_name and new_name.lower() in other_aliases:
            raise BstackError(f"Rex pane/alias '{new_name}' already exists in this session.")

    def rename(
        self,
        *,
        target: str = "",
        tab_label: str = "",
        name: str = "",
        workspace_id: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        new_tab = tab_label.strip()
        new_name = validate_agent_name(name.strip()) if name.strip() else ""
        if not new_tab and not new_name:
            raise BstackError("Specify at least one of --tab-label or --name.")
        if new_name and new_name.lower() in (BOARD_PANE_LABEL, "shell"):
            raise BstackError(f"Cannot assign reserved name '{new_name}' via rename.")

        if dry_run:
            try:
                ctx = self._resolve_rex_rename_context(
                    target=target,
                    workspace_id=workspace_id,
                    require_pane=bool(new_name),
                    for_handoff=False,
                )
            except _HostUnavailableError:
                sid_hint = workspace_id or self.env.get("REX_BLOCK", "")
                s_args = self._session_arg(sid_hint)
                if target:
                    win_ref = target if target.startswith("window:") else f"<window-of:{target}>"
                    blk_ref = target if target.startswith("block:") else f"<block-of:{target}>"
                else:
                    win_ref = "<current-window>"
                    blk_ref = self.env.get("REX_BLOCK") or "<current-block>"
                planned: list[list[str]] = []
                if new_tab:
                    planned.append([self.bin, "window", "rename", *s_args, win_ref, new_tab])
                if new_name:
                    planned.append([self.bin, "block", "rename", *s_args, blk_ref, new_name])
                return {
                    "host": "rex",
                    "status": "dry-run",
                    "live_discovery": False,
                    "workspace_id": sid_hint,
                    "tab_id": win_ref,
                    "pane_id": blk_ref if new_name else "",
                    "tab_label": new_tab,
                    "name": new_name,
                    "planned_commands": [shlex.join(c) for c in planned],
                }

            self._validate_rex_rename_target(ctx=ctx, target=target, new_tab=new_tab, new_name=new_name)
            planned = self._plan_rex_rename_cmds(
                session_id=ctx["session_id"],
                window_id=ctx["window_id"],
                block_id=ctx["block_id"],
                new_tab_label=new_tab,
                new_pane_name=new_name,
                old_tab_label=ctx["old_tab_label"],
                old_pane_name=ctx["old_pane_name"],
            )
            return {
                "host": "rex",
                "status": "dry-run",
                "live_discovery": True,
                "workspace_id": ctx["session_id"],
                "tab_id": ctx["window_id"],
                "pane_id": ctx["block_id"],
                "old_tab_label": ctx["old_tab_label"],
                "tab_label": new_tab or ctx["old_tab_label"],
                "old_name": ctx["old_pane_name"],
                "name": new_name or ctx["old_pane_name"],
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        ctx = self._resolve_rex_rename_context(
            target=target,
            workspace_id=workspace_id,
            require_pane=bool(new_name),
            for_handoff=False,
        )
        self._validate_rex_rename_target(ctx=ctx, target=target, new_tab=new_tab, new_name=new_name)

        self._apply_rex_rename(
            session_id=ctx["session_id"],
            window_id=ctx["window_id"],
            block_id=ctx["block_id"],
            new_tab_label=new_tab,
            new_pane_name=new_name,
            old_tab_label=ctx["old_tab_label"],
            old_pane_name=ctx["old_pane_name"],
        )
        return {
            "host": "rex",
            "status": "renamed",
            "workspace_id": ctx["session_id"],
            "tab_id": ctx["window_id"],
            "pane_id": ctx["block_id"],
            "old_tab_label": ctx["old_tab_label"],
            "tab_label": new_tab or ctx["old_tab_label"],
            "old_name": ctx["old_pane_name"],
            "name": new_name or ctx["old_pane_name"],
        }

    def handoff(
        self,
        *,
        cwd: str,
        role: str,
        runner: str,
        runner_args: list[str],
        label: str = "",
        from_target: str = "",
        workspace_id: str = "",
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        boot_prompt = prompt or skill_invocation(runner, "bstack-control", role)
        if wait and runner in NON_OSC_READY_RUNNERS and not report_file and timeout_ms is None:
            raise BstackError(
                f"Rex handoff with --wait on non-OSC runner '{runner}' without --report-file lacks a "
                "completion signal; omit --wait (and inspect with 'bstack-host read'), or pass --timeout <ms> "
                "or --report-file to bound waiting."
            )

        if dry_run:
            try:
                ctx = self._resolve_rex_rename_context(
                    target=from_target,
                    workspace_id=workspace_id,
                    require_pane=True,
                    for_handoff=True,
                )
            except _HostUnavailableError:
                base = derive_coordinator_base(explicit_label=label, role=role, cwd=cwd)
                clean_tab = format_tab_label(base, "ctrl")
                clean_name = sanitize_agent_name(clean_tab, f"ctrl-{role}")
                retired_tab, retired_name = choose_retired_coordinator_names(
                    base=base,
                    clean_tab_label=clean_tab,
                    clean_pane_name=clean_name,
                    occupied_tab_labels=set(),
                    occupied_pane_names=set(),
                )
                sid_hint = workspace_id or self.env.get("REX_BLOCK", "")
                s_args = self._session_arg(sid_hint)
                if from_target:
                    win_ref = from_target if from_target.startswith("window:") else f"<window-of:{from_target}>"
                    blk_ref = from_target if from_target.startswith("block:") else f"<block-of:{from_target}>"
                else:
                    win_ref = "<current-window>"
                    blk_ref = self.env.get("REX_BLOCK") or "<current-block>"
                rename_cmds = [
                    [self.bin, "window", "rename", *s_args, win_ref, retired_tab],
                    [self.bin, "block", "rename", *s_args, blk_ref, retired_name],
                ]
                sp_plan = self.spawn(
                    cwd=cwd,
                    label=clean_tab,
                    name=clean_name,
                    runner=runner,
                    runner_args=runner_args,
                    workspace_id=sid_hint,
                    first_prompt=first_prompt,
                    prompt=boot_prompt,
                    wait=wait,
                    timeout_ms=timeout_ms,
                    report_file=report_file,
                    dry_run=True,
                )
                move_cmd = [self.bin, "window", "move", *s_args, "<fresh-window>", "--before", win_ref]
                return {
                    "host": "rex",
                    "status": "dry-run",
                    "live_discovery": False,
                    "role": role,
                    "base": base,
                    "workspace_id": sid_hint,
                    "label": clean_tab,
                    "name": clean_name,
                    "runner": runner,
                    "retired_tab_id": win_ref,
                    "retired_pane_id": blk_ref,
                    "retired_label": retired_tab,
                    "retired_name": retired_name,
                    "planned_commands": (
                        [shlex.join(c) for c in rename_cmds]
                        + list(sp_plan.get("planned_commands") or [])
                        + [shlex.join(move_cmd)]
                    ),
                }

            base = derive_coordinator_base(
                explicit_label=label,
                tab_label=ctx["old_tab_label"],
                pane_name=ctx["old_pane_name"],
                role=role,
                cwd=cwd,
                workspace_label=ctx["session_label"],
            )
            clean_tab = format_tab_label(base, "ctrl")
            clean_name = sanitize_agent_name(clean_tab, f"ctrl-{role}")
            retired_tab, retired_name = choose_retired_coordinator_names(
                base=base,
                clean_tab_label=clean_tab,
                clean_pane_name=clean_name,
                occupied_tab_labels=ctx["other_all_aliases"],
                occupied_pane_names=ctx["other_all_aliases"],
            )
            rename_cmds = self._plan_rex_rename_cmds(
                session_id=ctx["session_id"],
                window_id=ctx["window_id"],
                block_id=ctx["block_id"],
                new_tab_label=retired_tab,
                new_pane_name=retired_name,
                old_tab_label=ctx["old_tab_label"],
                old_pane_name=ctx["old_pane_name"],
            )
            sp_plan = self.spawn(
                cwd=cwd,
                label=clean_tab,
                name=clean_name,
                runner=runner,
                runner_args=runner_args,
                workspace_id=ctx["session_id"],
                first_prompt=first_prompt,
                prompt=boot_prompt,
                wait=wait,
                timeout_ms=timeout_ms,
                report_file=report_file,
                dry_run=True,
            )
            move_cmd = [
                self.bin, "window", "move",
                *self._session_arg(ctx["session_id"]),
                "<fresh-window>", "--before", ctx["window_id"],
            ]
            return {
                "host": "rex",
                "status": "dry-run",
                "live_discovery": True,
                "role": role,
                "base": base,
                "workspace_id": ctx["session_id"],
                "label": clean_tab,
                "name": clean_name,
                "runner": runner,
                "retired_tab_id": ctx["window_id"],
                "retired_pane_id": ctx["block_id"],
                "retired_from_label": ctx["old_tab_label"],
                "retired_from_name": ctx["old_pane_name"],
                "retired_label": retired_tab,
                "retired_name": retired_name,
                "planned_commands": (
                    [shlex.join(c) for c in rename_cmds]
                    + list(sp_plan.get("planned_commands") or [])
                    + [shlex.join(move_cmd)]
                ),
            }

        self.ensure_available()
        ctx = self._resolve_rex_rename_context(
            target=from_target,
            workspace_id=workspace_id,
            require_pane=True,
            for_handoff=True,
        )
        sid = ctx["session_id"]
        win_id = ctx["window_id"]
        blk_id = ctx["block_id"]
        base = derive_coordinator_base(
            explicit_label=label,
            tab_label=ctx["old_tab_label"],
            pane_name=ctx["old_pane_name"],
            role=role,
            cwd=cwd,
            workspace_label=ctx["session_label"],
        )
        clean_tab = format_tab_label(base, "ctrl")
        clean_name = sanitize_agent_name(clean_tab, f"ctrl-{role}")
        retired_tab, retired_name = choose_retired_coordinator_names(
            base=base,
            clean_tab_label=clean_tab,
            clean_pane_name=clean_name,
            occupied_tab_labels=ctx["other_all_aliases"],
            occupied_pane_names=ctx["other_all_aliases"],
        )

        rollback_cmds = self._apply_rex_rename(
            session_id=sid,
            window_id=win_id,
            block_id=blk_id,
            new_tab_label=retired_tab,
            new_pane_name=retired_name,
            old_tab_label=ctx["old_tab_label"],
            old_pane_name=ctx["old_pane_name"],
        )

        create_attempted = False
        first_prompt_submitted = False
        boot_submitted = False
        fresh_spawned: dict[str, Any] = {}

        def _mark_create_attempt() -> None:
            nonlocal create_attempted
            create_attempted = True

        def _mark_first_prompt_submitted(_info: dict[str, Any]) -> None:
            nonlocal first_prompt_submitted
            first_prompt_submitted = True

        def _mark_submitted(_info: dict[str, Any]) -> None:
            nonlocal boot_submitted
            boot_submitted = True

        try:
            res = self.spawn(
                cwd=cwd,
                label=clean_tab,
                name=clean_name,
                runner=runner,
                runner_args=runner_args,
                workspace_id=sid,
                first_prompt=first_prompt,
                prompt=boot_prompt,
                wait=wait,
                timeout_ms=timeout_ms,
                report_file=report_file,
                dry_run=False,
                on_create_attempt=_mark_create_attempt,
                on_spawned=lambda info: fresh_spawned.update(info),
                on_first_prompt_submitted=_mark_first_prompt_submitted,
                on_submitted=_mark_submitted,
                require_block_rename=True,
                strict_cross_type_check=True,
                expected_retired_window_id=win_id,
                expected_retired_block_id=blk_id,
                expected_retired_label=retired_tab,
                expected_retired_name=retired_name,
            )
        except BstackError as exc:
            if fresh_spawned:
                ft = fresh_spawned.get("tab_id", "")
                fp = fresh_spawned.get("pane_id", "")
                if isinstance(exc, _OwnershipLostError):
                    flags = []
                    if first_prompt_submitted:
                        flags.append("first_prompt_submitted=true")
                    if exc.draft_pasted:
                        flags.append("draft_pasted=true")
                    flags.append("submitted=false")
                    raise BstackError(
                        f"Handoff renamed retiring coordinator ({win_id}/{blk_id}) to '{retired_tab}' / '{retired_name}' "
                        f"and created fresh tab '{clean_tab}' ({ft}/{fp}), but lost coordinator ownership before delivery "
                        f"({', '.join(flags)}): {exc}. "
                        "Do not send the boot prompt to this displaced pane; inspect the active coordinator tab instead."
                    ) from exc
                if boot_submitted:
                    raise BstackError(
                        f"Handoff renamed retiring coordinator ({win_id}/{blk_id}) to '{retired_tab}' / '{retired_name}' "
                        f"and launched fresh tab '{clean_tab}' ({ft}/{fp}); boot prompt was ALREADY SUBMITTED "
                        f"(submitted=true), but waiting for settlement failed/timed out: {exc}. "
                        f"Inspect the fresh pane with 'bstack-host read {fp}' — do not replay the boot prompt "
                        "or close the fresh tab solely due to wait timeout."
                    ) from exc
                if first_prompt_submitted:
                    raise BstackError(
                        f"Handoff renamed retiring coordinator ({win_id}/{blk_id}) to '{retired_tab}' / '{retired_name}' "
                        f"and created fresh tab '{clean_tab}' ({ft}/{fp}); first prompt was ALREADY SUBMITTED "
                        f"(first_prompt_submitted=true), while boot prompt was NOT sent (submitted=false): {exc}. "
                        f"Inspect the fresh pane with 'bstack-host read {fp}' — do not replay the first prompt or "
                        "blindly close the fresh tab; send the boot prompt only after confirming first-prompt settlement."
                    ) from exc
                raise BstackError(
                    f"Handoff renamed retiring coordinator ({win_id}/{blk_id}) to '{retired_tab}' / '{retired_name}', "
                    f"and created fresh tab '{clean_tab}' ({ft}/{fp}), "
                    f"which then failed before boot prompt submission: {exc}. "
                    "Inspect or close the failed fresh tab before retrying."
                ) from exc

            can_rb, conflict_reason = self._reconcile_rex_rollback(
                session_id=sid,
                window_id=win_id,
                block_id=blk_id,
                retired_tab=retired_tab,
                retired_name=retired_name,
                old_tab_label=ctx["old_tab_label"],
                old_pane_name=ctx["old_pane_name"],
                clean_tab=clean_tab,
                clean_name=clean_name,
                create_attempted=create_attempted,
            )
            if not can_rb:
                raise BstackError(
                    f"Handoff spawn failed and preserved retiring coordinator ({win_id}/{blk_id}) as "
                    f"'{retired_tab}' / '{retired_name}' (skipped rollback: {conflict_reason}): {exc}"
                ) from exc

            rb_ok, rb_errs = _run_rollback(rollback_cmds)
            orig_desc = ctx["old_tab_label"] or ctx["old_pane_name"] or blk_id
            if rb_ok:
                raise BstackError(
                    f"Handoff spawn failed before creating fresh tab; rolled back retiring coordinator "
                    f"to '{orig_desc}': {exc}"
                ) from exc
            raise BstackError(
                f"Handoff spawn failed before creating fresh tab AND rollback was incomplete ({'; '.join(rb_errs)}); "
                f"retiring coordinator may remain '{retired_tab}' / '{retired_name}': {exc}"
            ) from exc

        fresh_wid = str(res.get("tab_id") or "")
        if fresh_wid and win_id and fresh_wid != win_id:
            mv = _run(
                [self.bin, "window", "move", *self._session_arg(sid), fresh_wid, "--before", win_id],
                check=False,
            )
            if mv.returncode == 0:
                res["moved_before"] = win_id
            else:
                mv_err = (mv.stderr or mv.stdout).strip() or f"exit {mv.returncode}"
                res["move_warning"] = f"Failed to move fresh window '{fresh_wid}' before '{win_id}': {mv_err}"

        res.update({
            "role": role,
            "base": base,
            "retired_tab_id": win_id,
            "retired_pane_id": blk_id,
            "retired_from_label": ctx["old_tab_label"],
            "retired_from_name": ctx["old_pane_name"],
            "retired_label": retired_tab,
            "retired_name": retired_name,
        })
        if res.get("status") == "blocked" or res.get("state") == "blocked":
            pstage = str(res.get("prompt_stage") or "startup")
            if res.get("submitted"):
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    "paused on an approval prompt after boot prompt submission (submitted=true). "
                    "Approve it directly in the Rex tab; do not replay the boot prompt."
                )
            elif res.get("draft_pasted"):
                extra_boot = " Boot prompt is still withheld." if pstage == "first_prompt" else ""
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    f"paused on an approval prompt after pasting {pstage} text before Enter "
                    "(draft_pasted=true, submitted=false). Approve it directly in the Rex tab, inspect the "
                    f"input box for the pending draft, and submit without duplicating text.{extra_boot}"
                )
            elif res.get("first_prompt_submitted"):
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    f"paused on an approval prompt during {pstage} after first prompt submission "
                    "(first_prompt_submitted=true, submitted=false). Approve it directly in the Rex tab, "
                    "do not replay the first prompt, then send only the withheld boot prompt once settled."
                )
            else:
                res["note"] = (
                    f"Retiring coordinator was renamed to '{retired_tab}'; fresh coordinator '{clean_tab}' "
                    f"paused on a trust/approval prompt during {pstage} before boot prompt delivery "
                    "(submitted=false, draft_pasted=false). Approve it directly in the Rex tab, inspect with "
                    "read, then send any withheld first prompt / boot prompt only if missing."
                )
        return res

    def list_sessions(
        self,
        workspace_id: str = "",
        all_workspaces: bool = False,
        all_panes: bool = False,
        autostart: bool = True,
        timeout_s: float | None = None,
    ) -> list[dict[str, str]]:
        self.ensure_available()
        sessions_to_inspect: list[str] = []
        if all_workspaces:
            ls_cmd = [self.bin, *([] if autostart else ["--autostart=false"]), "ls", "--json"]
            ls_data = _parse_json(_run(ls_cmd, timeout_s=timeout_s).stdout, "rex ls")
            for s in ls_data.get("sessions") or []:
                if isinstance(s, dict) and s.get("session_id"):
                    sessions_to_inspect.append(str(s["session_id"]))
        else:
            sessions_to_inspect.append(workspace_id or self.env.get("REX_BLOCK", ""))

        items: list[dict[str, str]] = []
        for sid in sessions_to_inspect:
            data = self._window_ls(sid, autostart=autostart, timeout_s=timeout_s)
            real_sid = str(data.get("session_id") or sid)
            for win in data.get("windows") or []:
                if not isinstance(win, dict):
                    continue
                win_id = str(win.get("window_id") or "")
                win_label = str(win.get("label") or "")
                blocks = [b for b in self._iter_window_blocks(win) if str(b.get("block_id") or "")]
                if not blocks:
                    fb = str(win.get("focused_block_id") or "")
                    if fb:
                        blocks = [{"block_id": fb, "label": ""}]
                if not all_panes:
                    blocks = [
                        b for b in blocks
                        if not self._is_board_block_label(str(b.get("label") or ""))
                    ]
                is_multi_pane = len(blocks) > 1
                has_named_pane = any(
                    self._is_named_block_label(str(b.get("label") or ""))
                    for b in blocks
                )
                for blk in blocks:
                    block_id = str(blk.get("block_id") or "")
                    blk_label = str(blk.get("label") or "")
                    is_named = self._is_named_block_label(blk_label)

                    ps_ok, ps = self._query_block_program_status(
                        block_id, real_sid, autostart=autostart, timeout_s=timeout_s
                    )
                    if not all_panes and is_multi_pane and has_named_pane and not is_named and ps_ok and ps is None:
                        continue

                    if is_named:
                        display_name = blk_label
                    elif is_multi_pane:
                        display_name = "shell"
                    else:
                        display_name = win_label or block_id

                    proc = self._block_process(
                        block_id, real_sid, autostart=autostart, timeout_s=timeout_s
                    )
                    fg = str((proc.get("foreground") or {}).get("name") or "")
                    if ps:
                        state = str(ps.get("state") or "unknown")
                        app = str(ps.get("effective_app") or ps.get("app") or fg or "unknown")
                    elif proc.get("last_exit") is not None:
                        state = "exited"
                        app = fg or "exited"
                    else:
                        if fg and TRUST_DIALOG_RE.search(
                            self._capture_dialog_tail(block_id, real_sid, autostart=autostart, timeout_s=timeout_s)
                        ):
                            state = "blocked"
                        else:
                            state = "running" if fg else "unknown"
                        app = fg or "unknown"

                    items.append({
                        "host": "rex",
                        "name": display_name,
                        "label": win_label,
                        "runner": app,
                        "state": state,
                        "pane_id": block_id,
                        "tab_id": win_id,
                        "workspace_id": real_sid,
                    })
        return items

    def _has_trust_dialog(self, block_id: str, session_id: str = "", *, check: bool = False) -> bool:
        return bool(TRUST_DIALOG_RE.search(self._capture_dialog_tail(block_id, session_id, check=check)))

    def _is_blocked_with_status_and_tail(
        self, block_id: str, session_id: str = "", *, timeout_s: float | None = None
    ) -> tuple[str, str, dict[str, Any] | None, str]:
        """Return (state, detail, ps_record, tail) sampling program_status right after capture."""
        ok, tail, err = self._capture_dialog_tail_checked(block_id, session_id, timeout_s=timeout_s)
        ps = self._block_program_status(block_id, session_id, timeout_s=timeout_s)
        if ps and str(ps.get("state") or "") == "blocked":
            return "blocked", "program_status=blocked", ps, tail if ok else ""
        if not ok:
            return "unverified", err or "rex capture failed", ps, ""
        if TRUST_DIALOG_RE.search(tail):
            return "blocked", "trust/approval dialog detected", ps, tail
        return "clear", "", ps, tail

    def _is_blocked_with_status(
        self, block_id: str, session_id: str = ""
    ) -> tuple[str, str, dict[str, Any] | None]:
        """Return (state, detail, ps_record) sampling program_status right after capture (minimizing pre-Enter window)."""
        st, detail, ps, _ = self._is_blocked_with_status_and_tail(block_id, session_id)
        return st, detail, ps

    def _is_blocked_checked(self, block_id: str, session_id: str = "") -> tuple[str, str]:
        """Return (state, detail) where state is 'blocked', 'clear', or 'unverified'."""
        st, detail, _ = self._is_blocked_with_status(block_id, session_id)
        return st, detail

    def _is_blocked(self, block_id: str, session_id: str = "", *, check_capture: bool = False) -> bool:
        st, detail = self._is_blocked_checked(block_id, session_id)
        if check_capture and st == "unverified":
            raise BstackError(f"Rex capture failed for '{block_id}': {detail}")
        return st == "blocked"

    def _handle_send_line_outcome(
        self,
        *,
        block_id: str,
        session_id: str,
        line_res: str,
        line_detail: str,
        confirm_info: dict[str, Any],
        require_settled: bool,
        on_submitted: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any] | None:
        """Convert non-'sent' outcomes from _send_line_with_status into structured returns or errors."""
        attempts = int(confirm_info.get("enter_attempts") or 1)
        if line_res == "exited":
            raise BstackError(
                f"Rex block '{block_id}' exited before Enter ({line_detail}); text pasted, Enter withheld."
            )
        if line_res == "blocked":
            return {
                "host": "rex",
                "target": block_id,
                "status": "blocked",
                "state": "blocked",
                "submitted": False,
                "delivery_stage": "pasted_before_enter",
                "draft_pasted": True,
                "text_typed": True,
                "note": (
                    "Target pane became blocked after pasting text and before Enter "
                    "(draft_pasted=true, submitted=false); approve the dialog directly in Rex."
                ),
            }
        if line_res == "blocked_unsubmitted":
            return {
                "host": "rex",
                "target": block_id,
                "status": "blocked",
                "state": "blocked",
                "submitted": False,
                "delivery_stage": "after_enter_unsubmitted",
                "draft_pasted": True,
                "text_typed": True,
                "enter_attempts": attempts,
                "note": (
                    "Target pane became blocked while pasted draft remained unsubmitted "
                    "(draft_pasted=true, submitted=false); approve the dialog directly in Rex and inspect the pane."
                ),
            }
        if line_res == "blocked_after_submit":
            if on_submitted is not None:
                on_submitted({"host": "rex", "workspace_id": session_id, "pane_id": block_id})
            out_blk: dict[str, Any] = {
                "host": "rex",
                "target": block_id,
                "status": "blocked",
                "state": "blocked",
                "submitted": True,
                "delivery_stage": "after_submit",
                "draft_pasted": False,
                "note": (
                    "Target pane paused on a trust/approval prompt after submitting text; "
                    "approve it directly in Rex."
                ),
            }
            if attempts > 1:
                out_blk["enter_attempts"] = attempts
            return out_blk
        if line_res == "unsubmitted":
            obs_st = str(confirm_info.get("observed_state") or "idle")
            return {
                "host": "rex",
                "target": block_id,
                "status": "error",
                "state": "unsubmitted",
                "submitted": False,
                "delivery_stage": "after_enter_unsubmitted",
                "draft_pasted": True,
                "text_typed": True,
                "enter_attempts": attempts,
                "note": (
                    f"Pasted text remained unsubmitted in Rex block '{block_id}' after {attempts} Enter "
                    f"attempt(s) (program_status stayed '{obs_st}'); inspect the pane and press Enter "
                    "directly without re-pasting."
                ),
            }
        if line_res == "timeout_before_enter":
            return {
                "host": "rex",
                "target": block_id,
                "status": "error",
                "state": "timeout",
                "submitted": False,
                "delivery_stage": "pasted_before_enter",
                "draft_pasted": True,
                "text_typed": True,
                "note": (
                    f"Operation timed out after pasting text and before sending Enter ({line_detail}); "
                    "inspect the pane and submit or clear the pending draft without re-pasting."
                ),
            }
        if line_res == "capture_failed":
            after_enter = bool(confirm_info)
            stage = "after_enter_unconfirmed" if after_enter else "pasted_before_enter"
            if require_settled or after_enter:
                out_cf: dict[str, Any] = {
                    "host": "rex",
                    "target": block_id,
                    "status": "error",
                    "state": "capture_failed",
                    "submitted": False,
                    "delivery_stage": stage,
                    "draft_pasted": True,
                    "text_typed": True,
                    "note": (
                        "Dialog/submission check failed after Enter (text may still be unsubmitted in the input box); "
                        "inspect the pane before retrying."
                        if after_enter
                        else "Dialog check failed before Enter (text may already be in the input box); "
                        "inspect the pane before retrying."
                    ),
                }
                if after_enter and attempts > 1:
                    out_cf["enter_attempts"] = attempts
                return out_cf
            raise BstackError(
                f"Cannot verify approval screen for Rex block '{block_id}' before sending Enter "
                f"(text pasted, Enter withheld): {line_detail}"
            )
        if line_res.startswith("busy:"):
            obs = line_res.split(":", 1)[1]
            raise BstackError(
                f"Refusing to press Enter in Rex block '{block_id}': state changed to '{obs}' after typing text; "
                "inspect any partial draft in the pane before retrying."
            )
        return None

    def _send_to_block(
        self,
        *,
        block_id: str,
        session_id: str,
        text: str,
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        runner: str = "",
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        require_idle: bool = False,
        require_settled: bool = False,
        ensure_owner: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        if timeout_ms is not None and timeout_ms <= 0:
            raise BstackError(f"--timeout must be > 0 ms (got {timeout_ms})")
        op_deadline = (time.monotonic() + timeout_ms / 1000.0) if timeout_ms is not None else None
        init_timeout = self._remaining_timeout_strict(op_deadline, block_id=block_id, stage="before send")
        blk_state, blk_detail, _, pre_paste_tail = self._is_blocked_with_status_and_tail(
            block_id, session_id, timeout_s=init_timeout
        )
        if blk_state == "blocked":
            return {
                "host": "rex",
                "target": block_id,
                "status": "blocked",
                "state": "blocked",
                "submitted": False,
                "delivery_stage": "before_paste",
                "draft_pasted": False,
                "note": "Target pane is blocked on a trust/approval prompt; approve it directly in Rex.",
            }
        if blk_state == "unverified":
            raise BstackError(
                f"Cannot verify approval screen for Rex block '{block_id}' before sending input: {blk_detail}"
            )

        if not wait:
            if require_idle or require_settled:
                ps_to = self._remaining_timeout_strict(op_deadline, block_id=block_id, stage="before send")
                cur_ps = self._block_program_status(block_id, session_id, timeout_s=ps_to)
                cur_st = str(cur_ps.get("state") or "") if cur_ps else ""
                if require_settled:
                    if cur_st == "blocked":
                        return {
                            "host": "rex",
                            "target": block_id,
                            "status": "blocked",
                            "state": "blocked",
                            "submitted": False,
                            "delivery_stage": "before_paste",
                            "draft_pasted": False,
                            "note": "Target pane is blocked on a trust/approval prompt; approve it directly in Rex.",
                        }
                    if cur_st not in ("idle", "done"):
                        raise BstackError(
                            f"Refusing to send to Rex block '{block_id}': expected idle/done state, observed '{cur_st or 'none'}'."
                        )
                elif cur_st != "idle":
                    raise BstackError(
                        f"Refusing to send to Rex block '{block_id}': expected idle state, observed '{cur_st or 'none'}'."
                    )
            line_res, _, line_detail, _, confirm_info = self._send_line_with_status(
                block_id,
                text,
                session_id,
                require_settled=require_settled,
                ensure_owner=ensure_owner,
                pre_paste_tail=pre_paste_tail,
                confirm_deadline=op_deadline,
            )
            handled = self._handle_send_line_outcome(
                block_id=block_id,
                session_id=session_id,
                line_res=line_res,
                line_detail=line_detail,
                confirm_info=confirm_info,
                require_settled=require_settled,
                on_submitted=on_submitted,
            )
            if handled is not None:
                return handled
            if on_submitted is not None:
                on_submitted({"host": "rex", "workspace_id": session_id, "pane_id": block_id})
            out_sent: dict[str, Any] = {
                "host": "rex",
                "target": block_id,
                "status": "sent",
                "submitted": True,
                "delivery_stage": "after_submit",
                "draft_pasted": False,
            }
            attempts = int(confirm_info.get("enter_attempts") or 1)
            if attempts > 1:
                out_sent["enter_attempts"] = attempts
            return out_sent

        initial_report_sig: tuple[int, int] | None = None
        if report_file:
            rp0 = Path(report_file)
            if rp0.is_file():
                try:
                    st0 = rp0.stat()
                    if st0.st_size > 0:
                        initial_report_sig = (st0.st_size, st0.st_mtime_ns)
                except OSError:
                    pass

        wait_deadline = op_deadline
        self._remaining_timeout_strict(wait_deadline, block_id=block_id, stage="before send")
        # Subscribe FIRST, then re-verify not blocked (and still idle/settled when required) before sending
        stream = _RexEventStream([self.bin, "events", "-s", session_id or block_id, "--json"])
        try:
            ps_to2 = self._remaining_timeout_strict(wait_deadline, block_id=block_id, stage="before send")
            before_ps = self._block_program_status(block_id, session_id, timeout_s=ps_to2)
            before_st = str(before_ps.get("state") or "") if before_ps else ""
            if before_st == "blocked":
                return {
                    "host": "rex",
                    "target": block_id,
                    "status": "blocked",
                    "state": "blocked",
                    "submitted": False,
                    "delivery_stage": "before_paste",
                    "draft_pasted": False,
                    "note": "Target pane is blocked on a trust/approval prompt; approve it directly in Rex.",
                }
            cap_to = self._remaining_timeout_strict(wait_deadline, block_id=block_id, stage="before send")
            cap_ok, cap_tail, cap_err = self._capture_dialog_tail_checked(block_id, session_id, timeout_s=cap_to)
            if not cap_ok:
                raise BstackError(
                    f"Cannot verify approval screen for Rex block '{block_id}' before sending input: {cap_err}"
                )
            if TRUST_DIALOG_RE.search(cap_tail):
                return {
                    "host": "rex",
                    "target": block_id,
                    "status": "blocked",
                    "state": "blocked",
                    "submitted": False,
                    "delivery_stage": "before_paste",
                    "draft_pasted": False,
                    "note": "Target pane is blocked on a trust/approval prompt; approve it directly in Rex.",
                }
            if require_settled and before_st not in ("idle", "done"):
                raise BstackError(
                    f"Refusing to send to Rex block '{block_id}': expected idle/done state before send, observed '{before_st or 'none'}'."
                )
            if require_idle and before_st != "idle":
                raise BstackError(
                    f"Refusing to send to Rex block '{block_id}': expected idle state before send, observed '{before_st or 'none'}'."
                )
            before_updated = str(before_ps.get("updated_at") or "") if before_ps else ""
            line_res, pre_enter_ps, line_detail, drained_upds, confirm_info = self._send_line_with_status(
                block_id,
                text,
                session_id,
                require_settled=require_settled,
                ensure_owner=ensure_owner,
                stream=stream,
                before_updated=before_updated,
                pre_paste_tail=cap_tail,
                confirm_deadline=wait_deadline,
                for_wait=True,
            )
            handled = self._handle_send_line_outcome(
                block_id=block_id,
                session_id=session_id,
                line_res=line_res,
                line_detail=line_detail,
                confirm_info=confirm_info,
                require_settled=require_settled,
                on_submitted=on_submitted,
            )
            if handled is not None:
                return handled
            if on_submitted is not None:
                on_submitted({"host": "rex", "workspace_id": session_id, "pane_id": block_id})
            ignore_updated_ats: set[str] = set(drained_upds)
            if before_updated:
                ignore_updated_ats.add(before_updated)
            pre_enter_updated = str(pre_enter_ps.get("updated_at") or "") if pre_enter_ps else ""
            if pre_enter_updated:
                ignore_updated_ats.add(pre_enter_updated)
            advanced_baseline = pre_enter_updated if (pre_enter_updated and pre_enter_updated != before_updated) else ""
            rem_timeout_ms = timeout_ms
            if wait_deadline is not None:
                rem_timeout_ms = max(1, int((wait_deadline - time.monotonic()) * 1000))
            res = self._wait_on_stream(
                stream=stream,
                block_id=block_id,
                session_id=session_id,
                until="settled",
                timeout_ms=rem_timeout_ms,
                report_file=report_file,
                ignore_updated_at=before_updated,
                ignore_updated_ats=ignore_updated_ats,
                runner=runner,
                ignore_initial_idle=(before_ps is None and pre_enter_ps is None),
                ignore_report_sig=initial_report_sig,
                post_submit=True,
                pre_enter_baseline_upd=advanced_baseline,
            )
            st = str(res["state"])
            out_wait: dict[str, Any] = {
                "host": "rex",
                "target": block_id,
                "status": "blocked" if st == "blocked" else "settled",
                "state": st,
                "submitted": True,
                "delivery_stage": "after_submit",
                "draft_pasted": False,
            }
            attempts = int(confirm_info.get("enter_attempts") or 1)
            if attempts > 1:
                out_wait["enter_attempts"] = attempts
            return out_wait
        finally:
            stream.close()

    def send(
        self,
        *,
        target: str,
        text: str,
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
        runner: str = "",
        on_submitted: Callable[[dict[str, Any]], None] | None = None,
        require_idle: bool = False,
        require_settled: bool = False,
    ) -> dict[str, Any]:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        return self._send_to_block(
            block_id=resolved["block_id"],
            session_id=resolved["session_id"],
            text=text,
            wait=wait,
            timeout_ms=timeout_ms,
            report_file=report_file,
            runner=runner,
            on_submitted=on_submitted,
            require_idle=require_idle,
            require_settled=require_settled,
        )

    def wait(
        self,
        *,
        target: str,
        until: str = "settled",
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
        settle_debounce_s: float = 0.0,
        runner: str = "",
    ) -> dict[str, Any]:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        block_id = resolved["block_id"]
        session_id = resolved["session_id"]
        stream = _RexEventStream([self.bin, "events", "-s", session_id or block_id, "--json"])
        try:
            return self._wait_on_stream(
                stream=stream,
                block_id=block_id,
                session_id=session_id,
                until=until,
                timeout_ms=timeout_ms,
                report_file=report_file,
                settle_debounce_s=settle_debounce_s,
                runner=runner,
            )
        finally:
            stream.close()

    def _wait_on_stream(
        self,
        *,
        stream: _RexEventStream,
        block_id: str,
        session_id: str = "",
        until: str,
        timeout_ms: int | None = None,
        report_file: str = "",
        ignore_updated_at: str = "",
        ignore_updated_ats: set[str] | None = None,
        settle_debounce_s: float = 0.0,
        runner: str = "",
        ignore_initial_idle: bool = False,
        ignore_report_sig: tuple[int, int] | None = None,
        post_submit: bool = False,
        pre_enter_baseline_upd: str = "",
    ) -> dict[str, Any]:
        valid = ("settled", "working", "idle", "done", "blocked", "working-then-settled")
        if until not in valid:
            raise BstackError(f"Unsupported --until state '{until}'")

        deadline = (time.monotonic() + timeout_ms / 1000.0) if timeout_ms is not None else None
        phase = "working" if until == "working-then-settled" else until
        ignored_upds: set[str] = set(ignore_updated_ats or ())
        if ignore_updated_at:
            ignored_upds.add(ignore_updated_at)

        last_osc_state: str | None = None
        saw_working = False
        saw_working_event = False
        saw_working_snap_upd = ""
        last_working_event_upd = ""
        pending_settled_state: str | None = None
        pending_settled_since: float | None = None
        use_debounce = settle_debounce_s > 0 and until in ("settled", "working-then-settled")
        dialog_blocked_pending = False
        paste_seen_at: float | None = None
        report_path = Path(report_file) if report_file else None

        def _is_ignored_upd(upd_val: str) -> bool:
            return bool(upd_val and upd_val in ignored_upds)

        def _fresh_report_sig() -> tuple[int, int] | None:
            if report_path is None or not report_path.is_file():
                return None
            try:
                st_info = report_path.stat()
            except OSError:
                return None
            if st_info.st_size <= 0:
                return None
            sig = (st_info.st_size, st_info.st_mtime_ns)
            if ignore_report_sig is not None and sig == ignore_report_sig:
                return None
            return sig

        def _classify_settled_state(st_val: str, upd_val: str, *, source: str) -> tuple[str, str]:
            """Unified settlement classifier for idle/done/immediate records across snapshot, stream, and EOF (B05-R)."""
            nonlocal saw_working, last_osc_state, saw_working_snap_upd
            if _is_ignored_upd(upd_val):
                return "ignore", ""
            if st_val in IMMEDIATE_SETTLED_STATES:
                return "accept", st_val
            if st_val not in ("idle", "done"):
                return "accept", st_val

            live_st = st_val if source in ("snapshot", "eof") else ""
            live_upd = upd_val if source in ("snapshot", "eof") else ""
            if source == "event" and (post_submit or ignore_initial_idle or report_path is not None):
                live_ps = self._block_program_status(block_id, session_id)
                if live_ps:
                    live_st = str(live_ps.get("state") or "")
                    live_upd = str(live_ps.get("updated_at") or "")
                if live_st == "working":
                    if (not saw_working_event) or (not live_upd) or (live_upd != last_working_event_upd):
                        saw_working = True
                        last_osc_state = "working"
                        if live_upd:
                            saw_working_snap_upd = live_upd
                        return "ignore", ""
                if live_st in IMMEDIATE_SETTLED_STATES and not _is_ignored_upd(live_upd):
                    return "override", live_st
                if pre_enter_baseline_upd and live_st in ("idle", "done") and live_upd == pre_enter_baseline_upd:
                    return "ignore", ""
                if (not saw_working_event) and live_st in ("idle", "done") and _is_ignored_upd(live_upd):
                    return "ignore", ""

            if report_path is not None and _fresh_report_sig() is not None:
                return "accept", st_val

            if post_submit or ignore_initial_idle:
                if saw_working_event:
                    return "accept", st_val
                if saw_working:
                    # Credit a fresh working snapshot when verified by a newer live idle/done transition
                    if source in ("snapshot", "eof"):
                        if (not upd_val) or (upd_val != saw_working_snap_upd and not _is_ignored_upd(upd_val)):
                            return "accept", st_val
                        return "ignore", ""
                    if (
                        live_st in ("idle", "done")
                        and (not upd_val or upd_val != saw_working_snap_upd)
                        and (not live_upd or (live_upd != saw_working_snap_upd and not _is_ignored_upd(live_upd)))
                    ):
                        return "accept", st_val
                return "ignore", ""

            return "accept", st_val

        if deadline is not None and time.monotonic() >= deadline:
            raise BstackError(f"Timed out waiting for Rex block '{block_id}' ({until})")
        cur_snap_to = (deadline - time.monotonic()) if deadline is not None else None
        if cur_snap_to is not None and cur_snap_to <= 0:
            raise BstackError(f"Timed out waiting for Rex block '{block_id}' ({until})")
        cur_snap = self._block_program_status(
            block_id,
            session_id,
            timeout_s=cur_snap_to,
        )
        if cur_snap:
            cur_state = str(cur_snap.get("state") or "")
            cur_upd = str(cur_snap.get("updated_at") or "")
            is_fresh = (not ignored_upds) or (bool(cur_upd) and cur_upd not in ignored_upds)
            if is_fresh:
                if phase == "working":
                    if cur_state:
                        last_osc_state = cur_state
                    if cur_state == "working":
                        saw_working = True
                        if cur_upd:
                            saw_working_snap_upd = cur_upd
                        if until == "working":
                            return {"host": "rex", "target": block_id, "state": "working"}
                        phase = "settled"
                    elif until == "working-then-settled" and cur_state in IMMEDIATE_SETTLED_STATES:
                        return {"host": "rex", "target": block_id, "state": cur_state}
                elif phase == "settled" and (cur_state in SETTLED_STATES or cur_state in IMMEDIATE_SETTLED_STATES) and until != "working-then-settled":
                    act, eff_st = _classify_settled_state(cur_state, cur_upd, source="snapshot")
                    if act == "override":
                        return {"host": "rex", "target": block_id, "state": eff_st}
                    if act == "accept":
                        last_osc_state = eff_st
                        if eff_st in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                            return {"host": "rex", "target": block_id, "state": "blocked"}
                        if not use_debounce or eff_st in IMMEDIATE_SETTLED_STATES:
                            return {"host": "rex", "target": block_id, "state": eff_st}
                        pending_settled_state = eff_st
                        pending_settled_since = time.monotonic()
                elif phase == cur_state:
                    if cur_state:
                        last_osc_state = cur_state
                    if cur_state in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                        dialog_blocked_pending = True
                    else:
                        return {"host": "rex", "target": block_id, "state": cur_state}
                elif cur_state:
                    last_osc_state = cur_state
                    if cur_state == "working":
                        saw_working = True
                        if cur_upd:
                            saw_working_snap_upd = cur_upd
        elif until in ("working-then-settled", "settled"):
            # B05: catch kept-open non-OSC panes whose process already exited before events subscribed
            init_proc = self._block_process(block_id, session_id)
            if init_proc.get("last_exit") is not None:
                return {"host": "rex", "target": block_id, "state": "exited"}

        last_report_sig: tuple[int, int] | None = None
        report_stable_since: float | None = None
        first_poll = True

        while True:
            now = time.monotonic()
            if pending_settled_state is not None and pending_settled_since is not None:
                if (now - pending_settled_since) >= settle_debounce_s:
                    cur = self._block_program_status(block_id, session_id)
                    cur_st = str(cur.get("state") or "") if cur else ""
                    if cur_st == "working":
                        pending_settled_state = None
                        pending_settled_since = None
                        last_osc_state = "working"
                    else:
                        final_st = cur_st if (cur_st in SETTLED_STATES or cur_st in IMMEDIATE_SETTLED_STATES) else pending_settled_state
                        if final_st in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                            return {"host": "rex", "target": block_id, "state": "blocked"}
                        return {"host": "rex", "target": block_id, "state": final_st}

            if deadline is not None and now >= deadline:
                if pending_settled_state is not None:
                    if pending_settled_state in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                        return {"host": "rex", "target": block_id, "state": "blocked"}
                    return {"host": "rex", "target": block_id, "state": pending_settled_state}
                raise BstackError(f"Timed out waiting for Rex block '{block_id}' ({until})")

            poll_s = 0.5 if deadline is None else min(0.5, max(0.02, deadline - now))
            if pending_settled_since is not None:
                rem_deb = max(0.02, settle_debounce_s - (now - pending_settled_since))
                poll_s = min(poll_s, rem_deb)
            if dialog_blocked_pending or (phase in ("idle", "settled") and last_osc_state is None):
                poll_s = min(poll_s, 0.0 if first_poll else (0.1 if phase == "settled" else 0.2))
                if paste_seen_at is not None:
                    rem_paste = max(0.02, self.paste_settle_s - (now - paste_seen_at))
                    poll_s = min(poll_s, rem_paste)
            first_poll = False
            ev = stream.next_event(poll_s)

            if ev is not None:
                parsed = self._parse_block_event(ev, block_id)
                if parsed:
                    ev_name, epay = parsed
                    if ev_name == "program_status_changed":
                        rec = epay.get("record") or {}
                        st = str(rec.get("state") or "")
                        upd = str(rec.get("updated_at") or "")
                        if _is_ignored_upd(upd):
                            if pre_enter_baseline_upd and upd == pre_enter_baseline_upd:
                                saw_working = False
                                saw_working_event = False
                                saw_working_snap_upd = ""
                                last_working_event_upd = ""
                                pending_settled_state = None
                                pending_settled_since = None
                            continue
                        if phase == "working":
                            if st:
                                last_osc_state = st
                            if st == "working":
                                saw_working = True
                                saw_working_event = True
                                if upd:
                                    saw_working_snap_upd = upd
                                    last_working_event_upd = upd
                                if until == "working":
                                    return {"host": "rex", "target": block_id, "state": "working"}
                                phase = "settled"
                            elif until == "working-then-settled" and st in IMMEDIATE_SETTLED_STATES:
                                return {"host": "rex", "target": block_id, "state": st}
                        elif phase == "settled":
                            if st == "working":
                                last_osc_state = "working"
                                saw_working = True
                                saw_working_event = True
                                if upd:
                                    saw_working_snap_upd = upd
                                    last_working_event_upd = upd
                                pending_settled_state = None
                                pending_settled_since = None
                            elif st in SETTLED_STATES or st in IMMEDIATE_SETTLED_STATES:
                                act, eff_st = _classify_settled_state(st, upd, source="event")
                                if act == "ignore":
                                    continue
                                if act == "override":
                                    last_osc_state = eff_st
                                    return {"host": "rex", "target": block_id, "state": eff_st}
                                last_osc_state = eff_st
                                if eff_st in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                                    return {"host": "rex", "target": block_id, "state": "blocked"}
                                if not use_debounce or eff_st in IMMEDIATE_SETTLED_STATES:
                                    return {"host": "rex", "target": block_id, "state": eff_st}
                                pending_settled_state = eff_st
                                pending_settled_since = time.monotonic()
                            elif st:
                                last_osc_state = st
                        elif st == phase:
                            if st:
                                last_osc_state = st
                            if st in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                                dialog_blocked_pending = True
                            else:
                                return {"host": "rex", "target": block_id, "state": st}
                        elif phase in ("idle", "done") and st and st != phase:
                            last_osc_state = st
                            if st == "working":
                                saw_working = True
                                saw_working_event = True
                                if upd:
                                    saw_working_snap_upd = upd
                            dialog_blocked_pending = False
                        elif st:
                            last_osc_state = st
                            if st == "working":
                                saw_working = True
                                saw_working_event = True
                                if upd:
                                    saw_working_snap_upd = upd
                    elif ev_name == "child_exited":
                        return {"host": "rex", "target": block_id, "state": "exited"}

            elif stream.eof:
                if pending_settled_state is not None and pending_settled_since is not None:
                    rem = settle_debounce_s - (time.monotonic() - pending_settled_since)
                    if rem > 0:
                        if deadline is not None:
                            rem = min(rem, max(0.0, deadline - time.monotonic()))
                        if rem > 0:
                            time.sleep(rem)
                    cur = self._block_program_status(block_id, session_id)
                    cur_st = str(cur.get("state") or "") if cur else ""
                    if cur_st == "working":
                        err = stream.stderr_text()
                        detail = f": {err}" if err else ""
                        raise BstackError(
                            f"Rex event stream ended while block '{block_id}' resumed working{detail}"
                        )
                    final_st = cur_st if (cur_st in SETTLED_STATES or cur_st in IMMEDIATE_SETTLED_STATES) else pending_settled_state
                    if final_st in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                        return {"host": "rex", "target": block_id, "state": "blocked"}
                    return {"host": "rex", "target": block_id, "state": final_st}
                cur = self._block_program_status(block_id, session_id)
                if cur:
                    cur_st = str(cur.get("state") or "")
                    cur_upd = str(cur.get("updated_at") or "")
                    is_fresh = (not ignored_upds) or (bool(cur_upd) and cur_upd not in ignored_upds)
                    if cur_st == "working":
                        if is_fresh and phase == "working" and until == "working":
                            return {"host": "rex", "target": block_id, "state": "working"}
                        last_osc_state = "working"
                        saw_working = True
                        if cur_upd:
                            saw_working_snap_upd = cur_upd
                    elif is_fresh:
                        if phase == "working" and until == "working-then-settled" and cur_st in IMMEDIATE_SETTLED_STATES:
                            return {"host": "rex", "target": block_id, "state": cur_st}
                        if phase == "settled" and (cur_st in SETTLED_STATES or cur_st in IMMEDIATE_SETTLED_STATES):
                            act, eff_st = _classify_settled_state(cur_st, cur_upd, source="eof")
                            if act in ("accept", "override"):
                                if eff_st in ("idle", "done") and self._has_trust_dialog(block_id, session_id):
                                    return {"host": "rex", "target": block_id, "state": "blocked"}
                                return {"host": "rex", "target": block_id, "state": eff_st}
                        if phase == cur_st:
                            if not (cur_st in ("idle", "done") and self._has_trust_dialog(block_id, session_id)):
                                return {"host": "rex", "target": block_id, "state": cur_st}
                if (
                    report_path
                    and phase in ("settled", "done")
                    and last_osc_state != "working"
                    and _fresh_report_sig() is not None
                ):
                    if last_osc_state is None and self._block_process(block_id, session_id).get("last_exit") is not None:
                        return {"host": "rex", "target": block_id, "state": "exited"}
                    if self._has_trust_dialog(block_id, session_id):
                        return {"host": "rex", "target": block_id, "state": "blocked"}
                    return {"host": "rex", "target": block_id, "state": "done"}
                if last_osc_state is None and phase in ("settled", "working") and self._has_trust_dialog(block_id, session_id):
                    return {"host": "rex", "target": block_id, "state": "blocked"}
                err = stream.stderr_text()
                detail = f": {err}" if err else ""
                raise BstackError(f"Rex event stream ended before block '{block_id}' reached '{until}'{detail}")

            # Re-check trust dialog clearance for OSC runners that stayed idle/done across dialog approval
            if dialog_blocked_pending and phase in ("idle", "done"):
                if not self._has_trust_dialog(block_id, session_id):
                    cur = self._block_program_status(block_id, session_id)
                    cur_st = str(cur.get("state") or "") if cur else ""
                    if cur_st == phase:
                        return {"host": "rex", "target": block_id, "state": cur_st}
                    if cur_st:
                        last_osc_state = cur_st
                    dialog_blocked_pending = False

            # Non-OSC-7501 runner readiness, approval-dialog, & exit fallback (B05 + S01)
            if last_osc_state is None and (
                phase in ("idle", "settled") or (phase == "working" and until == "working-then-settled")
            ):
                proc = self._block_process(block_id, session_id)
                if proc.get("last_exit") is not None:
                    return {"host": "rex", "target": block_id, "state": "exited"}
                if phase == "settled" or (phase == "working" and until == "working-then-settled"):
                    cap_ok, cap, _ = self._capture_dialog_tail_checked(block_id, session_id)
                    if cap_ok and TRUST_DIALOG_RE.search(cap):
                        return {"host": "rex", "target": block_id, "state": "blocked"}
                if phase == "idle":
                    fg = str((proc.get("foreground") or {}).get("name") or "").strip().lower()
                    is_known_non_osc = (
                        (runner in NON_OSC_READY_RUNNERS)
                        if runner
                        else (fg in NON_OSC_FG_NAMES)
                    )
                    if is_known_non_osc:
                        cap = self._capture_dialog_tail(block_id, session_id)
                        if TRUST_DIALOG_RE.search(cap):
                            paste_seen_at = None
                        elif self._block_bracketed_paste(block_id, session_id) and cap.strip():
                            now_p = time.monotonic()
                            if paste_seen_at is None:
                                paste_seen_at = now_p
                                if self.paste_settle_s <= 0:
                                    return {"host": "rex", "target": block_id, "state": "idle"}
                            elif (now_p - paste_seen_at) >= self.paste_settle_s:
                                return {"host": "rex", "target": block_id, "state": "idle"}
                        else:
                            paste_seen_at = None

            # Report-file fallback ONLY when block has never emitted OSC 7501 or is not actively working
            if report_path and phase in ("settled", "done") and last_osc_state != "working":
                sig = _fresh_report_sig()
                if sig is not None:
                    if sig == last_report_sig:
                        if (
                            report_stable_since is not None
                            and (time.monotonic() - report_stable_since) >= self.report_settle_s
                        ):
                            live_rep_ps = self._block_program_status(block_id, session_id)
                            live_rep_st = str(live_rep_ps.get("state") or "") if live_rep_ps else ""
                            if live_rep_st == "working":
                                last_osc_state = "working"
                                saw_working = True
                                report_stable_since = None
                                continue
                            if live_rep_st in IMMEDIATE_SETTLED_STATES:
                                return {"host": "rex", "target": block_id, "state": live_rep_st}
                            if last_osc_state is None and self._block_process(block_id, session_id).get("last_exit") is not None:
                                return {"host": "rex", "target": block_id, "state": "exited"}
                            if self._has_trust_dialog(block_id, session_id):
                                return {"host": "rex", "target": block_id, "state": "blocked"}
                            return {"host": "rex", "target": block_id, "state": "done"}
                    else:
                        last_report_sig = sig
                        report_stable_since = time.monotonic()

    def _rex_read_screen(self, block_id: str, session_id: str, *, lines: int = 40) -> str:
        out = self._capture_text(block_id, session_id, check=True)
        all_lines = out.splitlines()
        if lines > 0 and len(all_lines) > lines:
            return "\n".join(all_lines[-lines:]) + "\n"
        return out

    @staticmethod
    def _extract_rex_proc_identity(
        proc: dict[str, Any],
        ps: dict[str, Any] | None,
    ) -> tuple[str, int, str]:
        """Bind runner, PID, and CWD from the same process record (preferring runner child over transient fg tool)."""
        def _rec_runner(rec: dict[str, Any]) -> str:
            for cand in (rec.get("name"), rec.get("argv0"), rec.get("path")):
                norm = normalize_transcript_runner(str(cand or ""))
                if norm:
                    return norm
            return ""

        def _rec_pid(rec: dict[str, Any]) -> int:
            try:
                val = int(rec.get("pid") or 0)
                return val if val > 0 else 0
            except (TypeError, ValueError):
                return 0

        child = proc.get("child") if isinstance(proc.get("child"), dict) else {}
        fg = proc.get("foreground") if isinstance(proc.get("foreground"), dict) else {}

        for rec in (child, fg):
            r = _rec_runner(rec)
            if r:
                return r, _rec_pid(rec), str(rec.get("cwd") or "").strip()

        if isinstance(ps, dict):
            for cand in (ps.get("effective_app"), ps.get("app")):
                r = normalize_transcript_runner(str(cand or ""))
                if r:
                    return r, 0, str(fg.get("cwd") or child.get("cwd") or "").strip()

        return "", 0, str(fg.get("cwd") or child.get("cwd") or "").strip()

    def read(
        self,
        *,
        target: str,
        mode: str = "recent",
        lines: int = 40,
        workspace_id: str = "",
        turns: int = 4,
        max_chars: int = 4000,
        cwd: str = "",
    ) -> str:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        blk_id = resolved["block_id"]
        sid = resolved["session_id"]
        if mode == "transcript":
            try:
                proc = self._block_process(blk_id, sid)
            except (BstackError, OSError):
                proc = {}
            ps: dict[str, Any] | None = None
            runner, pid, live_cwd = self._extract_rex_proc_identity(proc, None)
            if not runner:
                try:
                    ps = self._block_program_status(blk_id, sid)
                except (BstackError, OSError):
                    ps = None
                runner, pid, live_cwd = self._extract_rex_proc_identity(proc, ps)
            cwd_hints: list[str] = []
            for raw_cwd in (live_cwd, cwd):
                val = str(raw_cwd or "").strip()
                if val and val not in cwd_hints:
                    cwd_hints.append(val)
            text, reason = read_target_transcript(
                runner=runner,
                pid=pid,
                cwd_hints=cwd_hints,
                turns=turns,
                max_chars=max_chars,
                env=self.env,
            )
            if text is not None:
                return text
            screen = _sanitize_utf8_text(self._rex_read_screen(blk_id, sid, lines=lines))
            return f"[transcript unavailable ({reason}); falling back to screen tail]\n{screen}"
        return self._rex_read_screen(blk_id, sid, lines=lines)

    def close(
        self,
        *,
        target: str,
        workspace_id: str = "",
        scope: str = "auto",
        expected_tab_id: str = "",
        require_exclusive_tab: bool = False,
    ) -> dict[str, str]:
        if scope not in ("auto", "pane", "tab"):
            raise BstackError(f"Unsupported close scope '{scope}' (expected: auto, pane, or tab)")
        self.ensure_available()
        resolved, view_data = self._resolve_target_with_view(
            target, workspace_id, allow_window_match=(scope != "pane")
        )
        s_args = self._session_arg(resolved["session_id"])
        win_id = resolved["window_id"]
        blk_id = resolved["block_id"]

        if scope == "pane":
            if resolved.get("match_kind") == "window" or not blk_id:
                raise BstackError("--pane requires a specific agent name or block ID.")
            _run([self.bin, "block", "close", *s_args, blk_id])
            return {"host": "rex", "closed": blk_id, "scope": "pane"}

        if scope == "tab":
            if expected_tab_id and win_id != expected_tab_id:
                raise BstackError(
                    f"Refusing to close Rex window '{win_id or '<unknown>'}' for '{target}': "
                    f"expected saved tab '{expected_tab_id}'."
                )
            if require_exclusive_tab:
                if not win_id:
                    raise BstackError(
                        f"Refusing to close Rex tab for '{target}': could not verify owning window."
                    )
                target_win = next(
                    (
                        w for w in (view_data.get("windows") or [])
                        if isinstance(w, dict) and str(w.get("window_id") or "") == win_id
                    ),
                    None,
                )
                if target_win is None:
                    raise BstackError(
                        f"Refusing to close Rex window '{win_id}' for '{target}': window missing from view."
                    )
                other_blocks = [
                    b for b in self._iter_window_blocks(target_win)
                    if str(b.get("block_id") or "") not in (blk_id, "")
                    and not self._is_board_block_label(str(b.get("label") or ""))
                ]
                if other_blocks:
                    raise BstackError(
                        f"Refusing to close Rex window '{win_id}' for '{target}': tab contains other panes."
                    )
            if win_id:
                _run([self.bin, "window", "close", *s_args, win_id])
                return {"host": "rex", "closed": win_id, "scope": "tab"}
            _run([self.bin, "block", "close", *s_args, blk_id])
            return {"host": "rex", "closed": blk_id, "scope": "pane"}

        # Role-aware safe auto scope
        if resolved.get("match_kind") == "window" and win_id:
            _run([self.bin, "window", "close", *s_args, win_id])
            return {"host": "rex", "closed": win_id, "scope": "tab"}

        target_win = next(
            (w for w in (view_data.get("windows") or []) if isinstance(w, dict) and str(w.get("window_id") or "") == win_id),
            None,
        )
        siblings = [
            b for b in (self._iter_window_blocks(target_win) if target_win else [])
            if str(b.get("block_id") or "") and str(b.get("block_id") or "") != blk_id
        ]
        non_board_siblings = [
            b for b in siblings
            if not self._is_board_block_label(str(b.get("label") or ""))
        ]
        target_is_pair = is_pair_agent_name(resolved.get("block_label", "")) or is_pair_agent_name(target)
        if target_is_pair and non_board_siblings:
            _run([self.bin, "block", "close", *s_args, blk_id])
            return {"host": "rex", "closed": blk_id, "scope": "pane"}

        unrelated_named_siblings = [
            b for b in non_board_siblings
            if self._is_named_block_label(str(b.get("label") or ""))
            and not is_pair_agent_name(str(b.get("label") or ""))
        ]
        if unrelated_named_siblings and blk_id:
            _run([self.bin, "block", "close", *s_args, blk_id])
            return {"host": "rex", "closed": blk_id, "scope": "pane"}

        if win_id:
            _run([self.bin, "window", "close", *s_args, win_id])
            return {"host": "rex", "closed": win_id, "scope": "tab"}
        _run([self.bin, "block", "close", *s_args, blk_id])
        return {"host": "rex", "closed": blk_id, "scope": "pane"}

    def _select_session_in_client(self, session_id: str, window_id: str = "") -> tuple[bool, str]:
        """Ask the connected Rex GUI client to show (session_id, window_id) via Remote Control."""
        if not session_id:
            return False, ""
        cmd = [self.bin, "--autostart=false", "do", "session.select", f"session_id={session_id}"]
        if window_id:
            cmd.append(f"window_id={window_id}")
        res = _run(cmd, check=False, timeout_s=3.0)
        if res.returncode == 0:
            return True, ""
        detail = (res.stderr or res.stdout).strip()
        if "not accepting actions" in detail.lower() or "remote control" in detail.lower():
            return False, "Enable Rex Settings > General > Remote Control for cross-session jump"
        return False, detail

    def focus(self, *, target: str, workspace_id: str = "") -> dict[str, str]:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        target_sid = resolved["session_id"]
        target_wid = resolved["window_id"]
        target_bid = resolved["block_id"]
        s_args = self._session_arg(target_sid)
        if target_wid:
            _run([self.bin, "window", "focus", *s_args, target_wid])
        if target_bid:
            _run([self.bin, "block", "focus", *s_args, target_bid], check=False)

        out: dict[str, str] = {"host": "rex", "focused": target_wid or target_bid}
        if target_sid:
            cur_sid = self.detect().workspace_id if self.env.get("REX_BLOCK") else ""
            is_cross_session = bool(cur_sid and cur_sid != target_sid)
            switched, err = self._select_session_in_client(target_sid, target_wid)
            if switched:
                out["client_switched"] = "true"
            elif is_cross_session and err:
                out["note"] = err
        return out

    def _find_board_in_window_with_view(
        self,
        *,
        window_id: str = "",
        block_id: str = "",
        session_id: str = "",
    ) -> tuple[str, str, str, dict[str, Any]]:
        """Return (resolved_session_id, resolved_window_id, existing_board_block_id, window_ls_data)."""
        ctx = self.detect()
        sid = session_id or ctx.workspace_id or self.env.get("REX_BLOCK", "")
        explicit_block = bool(block_id) and not bool(window_id)
        wid = window_id or ("" if explicit_block else ctx.tab_id)
        bid = block_id or ctx.pane_id or self.env.get("REX_BLOCK", "")
        data = self._window_ls(sid)
        real_sid = str(data.get("session_id") or sid)
        target_win: dict[str, Any] | None = None
        for win in data.get("windows") or []:
            if not isinstance(win, dict):
                continue
            w_id = str(win.get("window_id") or "")
            blocks = self._iter_window_blocks(win)
            if wid and w_id == wid:
                target_win = win
                break
            if bid and any(str(b.get("block_id") or "") == bid for b in blocks):
                target_win = win
                wid = w_id
                break
        if target_win is None:
            return real_sid, wid, "", data
        for blk in self._iter_window_blocks(target_win):
            if self._is_board_block_label(str(blk.get("label") or "")):
                return real_sid, wid, str(blk.get("block_id") or ""), data
        return real_sid, wid, "", data

    def _find_board_in_window(self, *, window_id: str = "", block_id: str = "", session_id: str = "") -> tuple[str, str, str]:
        """Return (resolved_session_id, resolved_window_id, existing_board_block_id)."""
        sid, wid, existing, _ = self._find_board_in_window_with_view(
            window_id=window_id, block_id=block_id, session_id=session_id
        )
        return sid, wid, existing

    def board_status(self, *, tab_id: str = "", pane_id: str = "", workspace_id: str = "") -> dict[str, Any]:
        self.ensure_available()
        sid, wid, board_bid = self._find_board_in_window(window_id=tab_id, block_id=pane_id, session_id=workspace_id)
        return {"host": "rex", "open": bool(board_bid), "pane_id": board_bid, "tab_id": wid, "workspace_id": sid}

    def board_open(
        self,
        *,
        cwd: str,
        role: str,
        ratio: int = 45,
        min_cols: int = 180,
        cols: int | None = None,
        pane_id: str = "",
        tab_id: str = "",
        workspace_id: str = "",
        force: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        anchor = pane_id or self.env.get("REX_BLOCK", "")
        pct = max(20, min(70, int(ratio)))
        board_cmd = [board_binary(self.env), "--role", role, "--cwd", cwd]
        split_cmd = [
            self.bin, "split",
            *(["-s", workspace_id] if workspace_id else []),
            *(["-b", anchor] if anchor else []),
            "--split=right",
            "--ratio", str(pct),
            "--label", BOARD_PANE_LABEL,
            "--focus=false",
            "-c", cwd,
            "--json",
            "--", *board_cmd,
        ]
        if dry_run:
            return {
                "host": "rex",
                "status": "dry-run",
                "role": role,
                "cwd": cwd,
                "planned_commands": [shlex.join(split_cmd)],
            }

        self.ensure_available()
        sid, wid, existing, view_data = self._find_board_in_window_with_view(
            window_id=tab_id, block_id=anchor, session_id=workspace_id
        )
        if existing:
            return {"host": "rex", "status": "already-open", "pane_id": existing, "tab_id": wid, "workspace_id": sid}

        if cols is not None:
            detected_cols, cols_source = cols, "override"
        else:
            detected_cols, cols_source = self._effective_window_columns(
                anchor=anchor, session_id=sid, window_id=wid, view_data=view_data
            )
        if not force and min_cols > 0 and detected_cols > 0 and detected_cols < min_cols:
            return {
                "host": "rex",
                "status": "skipped",
                "reason": f"terminal width {detected_cols} < min_cols {min_cols}",
                "cols": detected_cols,
                "cols_source": cols_source,
            }

        real_split = [
            self.bin, "split",
            *self._session_arg(sid),
            *(["-b", anchor] if anchor else []),
            "--split=right",
            "--ratio", str(pct),
            "--label", BOARD_PANE_LABEL,
            "--focus=false",
            "-c", cwd,
            "--json",
            "--", *board_cmd,
        ]
        created = _parse_json(_run(real_split).stdout, "rex split")
        new_bid = str(
            created.get("block_id")
            or (created.get("block") or {}).get("block_id")
            or ((created.get("block_ids") or [""])[0])
            or ""
        )
        return {
            "host": "rex",
            "status": "opened",
            "pane_id": new_bid,
            "tab_id": wid,
            "workspace_id": sid,
            "role": role,
            "cols": detected_cols,
            "cols_source": cols_source,
        }

    def board_close(
        self,
        *,
        tab_id: str = "",
        pane_id: str = "",
        workspace_id: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        self.ensure_available()
        sid, wid, existing = self._find_board_in_window(window_id=tab_id, block_id=pane_id, session_id=workspace_id)
        if not existing:
            return {"host": "rex", "status": "not-open", "tab_id": wid, "workspace_id": sid}
        close_cmd = [self.bin, "block", "close", *self._session_arg(sid), existing]
        if dry_run:
            return {
                "host": "rex",
                "status": "dry-run",
                "action": "close",
                "pane_id": existing,
                "tab_id": wid,
                "workspace_id": sid,
                "planned_commands": [shlex.join(close_cmd)],
            }
        _run(close_cmd)
        return {"host": "rex", "status": "closed", "pane_id": existing, "tab_id": wid, "workspace_id": sid}

    def board_toggle(self, **kwargs: Any) -> dict[str, Any]:
        self.ensure_available()
        _, _, existing = self._find_board_in_window(
            window_id=kwargs.get("tab_id", ""),
            block_id=kwargs.get("pane_id", ""),
            session_id=kwargs.get("workspace_id", ""),
        )
        if existing:
            return self.board_close(
                tab_id=kwargs.get("tab_id", ""),
                pane_id=kwargs.get("pane_id", ""),
                workspace_id=kwargs.get("workspace_id", ""),
                dry_run=bool(kwargs.get("dry_run", False)),
            )
        return self.board_open(**kwargs)

    def _find_rex_pair_in_view(
        self,
        view_data: dict[str, Any],
        *,
        window_id: str = "",
        anchor_block_id: str = "",
        topic: str = "",
        pair_name: str = "",
    ) -> dict[str, str] | None:
        windows = [w for w in (view_data.get("windows") or []) if isinstance(w, dict)]
        # Pass 1: same-window companion (ownership-aware when multiple workers share a window)
        if window_id:
            for win in windows:
                if str(win.get("window_id") or "") != window_id:
                    continue
                blocks = [b for b in self._iter_window_blocks(win) if str(b.get("block_id") or "")]
                non_board = [b for b in blocks if not self._is_board_block_label(str(b.get("label") or ""))]
                workers_in_win = [
                    b for b in non_board if not is_pair_agent_name(str(b.get("label") or ""))
                ]
                pair_in_win = [
                    b for b in non_board
                    if str(b.get("block_id") or "") != anchor_block_id
                    and is_pair_agent_name(str(b.get("label") or ""))
                ]
                if pair_in_win:
                    exact = [
                        b for b in pair_in_win
                        if pair_name and str(b.get("label") or "").lower() == pair_name.lower()
                    ]
                    if len(exact) == 1:
                        b = exact[0]
                        return {
                            "window_id": window_id,
                            "label": str(win.get("label") or ""),
                            "block_id": str(b.get("block_id") or ""),
                            "name": str(b.get("label") or pair_name),
                            "placement": "split",
                        }
                    if len(workers_in_win) <= 1:
                        if len(pair_in_win) == 1:
                            b = pair_in_win[0]
                            return {
                                "window_id": window_id,
                                "label": str(win.get("label") or ""),
                                "block_id": str(b.get("block_id") or ""),
                                "name": str(b.get("label") or pair_name),
                                "placement": "split",
                            }
                        desc = ", ".join(
                            f"{b.get('label')} ({b.get('block_id')})" for b in pair_in_win
                        )
                        raise BstackError(
                            f"Rex window '{win.get('label') or window_id}' has multiple pair panes ({desc}); "
                            "target an explicit pair name."
                        )

        # Pass 2: cross-window fallback — ONLY genuine pair:<full_topic> fallback windows with a pair-* occupant
        cand_wlabel = f"{PAIR_TAB_PREFIX}{topic}".lower() if topic else ""
        if not cand_wlabel:
            return None
        fallback_matches: list[dict[str, str]] = []
        for win in windows:
            wid = str(win.get("window_id") or "")
            wlbl = str(win.get("label") or "")
            if wlbl.strip().lower() != cand_wlabel:
                continue
            blocks = [b for b in self._iter_window_blocks(win) if str(b.get("block_id") or "")]
            non_board = [b for b in blocks if not self._is_board_block_label(str(b.get("label") or ""))]
            for blk in non_board:
                bid = str(blk.get("block_id") or "")
                blbl = str(blk.get("label") or "")
                if bid == anchor_block_id or not is_pair_agent_name(blbl):
                    continue
                fallback_matches.append({
                    "window_id": wid,
                    "label": wlbl,
                    "block_id": bid,
                    "name": blbl,
                    "placement": "tab" if len(non_board) == 1 else "split",
                })
        if not fallback_matches:
            return None
        if len(fallback_matches) == 1:
            return fallback_matches[0]
        exact_fb = [m for m in fallback_matches if pair_name and m["name"].lower() == pair_name.lower()]
        if len(exact_fb) == 1:
            return exact_fb[0]
        desc = ", ".join(f"{m['name']} ({m['block_id']})" for m in fallback_matches)
        raise BstackError(
            f"Multiple companion panes match fallback tab '{cand_wlabel}' ({desc}); target an explicit pair name."
        )

    def _resolve_rex_pair_anchor(
        self,
        target: str = "",
        workspace_id: str = "",
    ) -> tuple[dict[str, str], dict[str, Any]]:
        if target:
            resolved, view_data = self._resolve_target_with_view(target, workspace_id, allow_window_match=True)
            if resolved.get("match_kind") == "window":
                wid = resolved["window_id"]
                win = next(
                    (w for w in (view_data.get("windows") or []) if isinstance(w, dict) and str(w.get("window_id") or "") == wid),
                    None,
                )
                blocks = [b for b in (self._iter_window_blocks(win) if win else []) if str(b.get("block_id") or "")]
                non_board = [b for b in blocks if not self._is_board_block_label(str(b.get("label") or ""))]
                if is_pair_tab_label(target):
                    pair_blocks = [b for b in non_board if is_pair_agent_name(str(b.get("label") or ""))]
                    if len(pair_blocks) == 1:
                        pb = pair_blocks[0]
                        resolved = {
                            **resolved,
                            "block_id": str(pb.get("block_id") or ""),
                            "block_label": str(pb.get("label") or ""),
                            "match_kind": "block",
                        }
                        return resolved, view_data
                    if len(pair_blocks) > 1:
                        desc = ", ".join(f"{b.get('label')} ({b.get('block_id')})" for b in pair_blocks)
                        raise BstackError(
                            f"Rex pair window '{resolved['label'] or wid}' has multiple companions ({desc}); "
                            "target an explicit pair name or block ID."
                        )
                    raise BstackError(f"Rex window '{resolved['label'] or wid}' contains no live pair-* companion.")
                workers = [b for b in non_board if not is_pair_agent_name(str(b.get("label") or ""))]
                if len(workers) == 1:
                    wb = workers[0]
                    resolved = {
                        **resolved,
                        "block_id": str(wb.get("block_id") or ""),
                        "block_label": str(wb.get("label") or ""),
                    }
                elif len(workers) > 1:
                    desc = ", ".join(
                        f"{b.get('label')} ({b.get('block_id')})"
                        if self._is_named_block_label(str(b.get("label") or ""))
                        else str(b.get("block_id") or "")
                        for b in workers
                    )
                    raise BstackError(
                        f"Rex window '{resolved['label'] or wid}' has multiple worker panes ({desc}); "
                        "target a specific agent name or block ID."
                    )
            return resolved, view_data
        ctx = self.detect()
        anchor_bid = ctx.pane_id or self.env.get("REX_BLOCK", "")
        if not anchor_bid:
            raise BstackError("REX_BLOCK is not set; pass a target agent/pane or run inside Rex.")
        sid = workspace_id or ctx.workspace_id or anchor_bid
        resolved, view_data = self._resolve_target_with_view(anchor_bid, sid, allow_window_match=True)
        return resolved, view_data

    def _describe_rex_block_state(self, block_id: str, session_id: str) -> tuple[str, str]:
        _, ps = self._query_block_program_status(block_id, session_id)
        proc = self._block_process(block_id, session_id)
        fg = str((proc.get("foreground") or {}).get("name") or "")
        if ps:
            st = str(ps.get("state") or "unknown")
            if st != "blocked" and TRUST_DIALOG_RE.search(self._capture_dialog_tail(block_id, session_id)):
                st = "blocked"
            return str(ps.get("effective_app") or ps.get("app") or fg or "unknown"), st
        if proc.get("last_exit") is not None:
            return fg or "exited", "exited"
        if fg and TRUST_DIALOG_RE.search(self._capture_dialog_tail(block_id, session_id)):
            return fg, "blocked"
        return fg or "unknown", ("running" if fg else "unknown")

    def _rex_anchor_layout_fraction(self, view_data: dict[str, Any], window_id: str, block_id: str) -> float:
        win = next(
            (w for w in (view_data.get("windows") or []) if isinstance(w, dict) and str(w.get("window_id") or "") == window_id),
            None,
        )
        if not win:
            return 1.0
        layers = [ly for ly in (win.get("layers") or []) if isinstance(ly, dict)]
        tiled = next((ly for ly in layers if ly.get("kind") == "tiled"), layers[0] if layers else None)
        widths = self._extract_layout_widths(tiled.get("layout") if isinstance(tiled, dict) else None)
        frac = widths.get(block_id, 1.0)
        return frac if 0.05 <= frac <= 1.0 else 1.0

    def _unique_rex_anchor_name(
        self,
        wlabel: str,
        anchor_bid: str,
        existing_labels: set[str],
        pair_name: str,
    ) -> str:
        base = sanitize_agent_name(wlabel, "work-main") if wlabel else "work-main"
        if (
            not base
            or base == "shell"
            or base == BOARD_PANE_LABEL
            or is_pair_name(base)
        ):
            base = sanitize_agent_name(f"work-{base}", "work-main")
        if is_pair_name(base) or base in ("shell", BOARD_PANE_LABEL):
            short_id = re.sub(r"[^a-z0-9]+", "", anchor_bid.lower())[-8:] or "main"
            base = sanitize_agent_name(f"work-{short_id}", "work-main")
        reserved = {l.lower() for l in existing_labels} | {pair_name.lower(), "shell", BOARD_PANE_LABEL}
        if base.lower() not in reserved:
            return base
        for n in range(2, 100):
            suf = f"-{n}"
            cand = (base[: 32 - len(suf)].rstrip("-") or "work") + suf
            if cand.lower() not in reserved and AGENT_NAME_RE.match(cand) and not is_pair_name(cand):
                return cand
        short_id = re.sub(r"[^a-z0-9]+", "", anchor_bid.lower())[-8:] or "main"
        return sanitize_agent_name(f"work-{short_id}", "work-main")

    def pair_status(self, *, target: str = "", workspace_id: str = "") -> dict[str, Any]:
        self.ensure_available()
        resolved, view_data = self._resolve_rex_pair_anchor(target, workspace_id=workspace_id)
        sid = resolved["session_id"]
        wid = resolved["window_id"]
        bid = resolved["block_id"]
        wlabel = resolved["label"]
        blabel = resolved.get("block_label", "")

        if is_pair_agent_name(blabel):
            target_win = next(
                (w for w in (view_data.get("windows") or []) if isinstance(w, dict) and str(w.get("window_id") or "") == wid),
                None,
            )
            non_board = [
                b for b in (self._iter_window_blocks(target_win) if target_win else [])
                if str(b.get("block_id") or "") and not self._is_board_block_label(str(b.get("label") or ""))
            ]
            sole_fallback = len(non_board) == 1 and is_pair_tab_label(wlabel)
            runner, state = self._describe_rex_block_state(bid, sid)
            return {
                "host": "rex",
                "open": True,
                "name": blabel,
                "pane_id": bid,
                "tab_id": wid,
                "workspace_id": sid,
                "label": wlabel,
                "runner": runner,
                "state": state,
                "placement": "tab" if sole_fallback else "split",
                "confirmed_sole_pane": sole_fallback,
            }

        topic = extract_topic(wlabel, blabel)
        pair_name = derive_pair_name(wlabel, blabel, fallback_suffix=bid)
        found = self._find_rex_pair_in_view(
            view_data,
            window_id=wid,
            anchor_block_id=bid,
            topic=topic,
            pair_name=pair_name,
        )
        if not found:
            return {
                "host": "rex",
                "open": False,
                "anchor_name": blabel or wlabel or bid,
                "anchor_pane_id": bid,
                "tab_id": wid,
                "workspace_id": sid,
            }
        runner, state = self._describe_rex_block_state(found["block_id"], sid)
        sole_fallback = found["placement"] == "tab" and is_pair_tab_label(found["label"])
        return {
            "host": "rex",
            "open": True,
            "name": found["name"],
            "pane_id": found["block_id"],
            "tab_id": found["window_id"],
            "workspace_id": sid,
            "label": found["label"],
            "runner": runner,
            "state": state,
            "placement": found["placement"],
            "confirmed_sole_pane": sole_fallback,
            "anchor_name": blabel or wlabel or bid,
            "anchor_pane_id": bid,
        }

    def pair_open(
        self,
        *,
        target: str = "",
        cwd: str,
        name: str = "",
        runner: str,
        runner_args: list[str],
        ratio: int = 50,
        min_cols: int = 160,
        cols: int | None = None,
        on_narrow: str = "fallback-tab",
        force: bool = False,
        workspace_id: str = "",
        first_prompt: str = "",
        prompt: str = "",
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if on_narrow not in ("fallback-tab", "skip"):
            raise BstackError(f"Unsupported --on-narrow '{on_narrow}' (expected: fallback-tab or skip)")
        pct = max(25, min(70, int(ratio)))

        if dry_run:
            sid_hint = workspace_id or self.env.get("REX_BLOCK", "")
            pair_name = derive_pair_name(
                tab_label=target if ":" in target else "",
                agent_name=target if ":" not in target else "",
                explicit_name=name,
            )
            if cols is not None and not force and min_cols > 0 and cols > 0 and cols < min_cols:
                if on_narrow == "skip":
                    return {
                        "host": "rex",
                        "status": "dry-run",
                        "would_skip": True,
                        "reason": f"terminal width {cols} < min_cols {min_cols}",
                        "workspace_id": sid_hint,
                        "name": pair_name,
                        "runner": runner,
                        "cols": cols,
                        "min_cols": min_cols,
                        "on_narrow": on_narrow,
                        "planned_commands": [],
                    }
                fb_topic = extract_topic(target if ":" in target else "", target if ":" not in target else "") or pair_name.removeprefix(PAIR_NAME_PREFIX)
                fb_label = format_tab_label(fb_topic, "pair")
                fb_plan = self.spawn(
                    cwd=cwd,
                    label=fb_label,
                    name=pair_name,
                    runner=runner,
                    runner_args=runner_args,
                    workspace_id=sid_hint,
                    first_prompt=first_prompt,
                    prompt=prompt,
                    wait=wait,
                    timeout_ms=timeout_ms,
                    report_file=report_file,
                    dry_run=True,
                )
                fb_plan.update({
                    "placement": "tab",
                    "cols": cols,
                    "min_cols": min_cols,
                    "on_narrow": on_narrow,
                    "fallback_reason": f"terminal width {cols} < min_cols {min_cols}; would open sibling tab {fb_label}",
                })
                return fb_plan
            anchor_ref = (
                target
                if target.startswith("block:")
                else (self.env.get("REX_BLOCK", "<current-block>") if not target else f"<block-of:{target}>")
            )
            s_args = self._session_arg(sid_hint)
            split_cmd = [
                self.bin, "split",
                *s_args,
                "-b", anchor_ref,
                "--split=right",
                "--ratio", str(pct),
                "--label", pair_name,
                "--focus=false",
                "-c", cwd,
                "--interactive",
                "--keep-open",
                "--json",
                "--", *self._launch_argv(runner, runner_args),
            ]
            planned = [split_cmd]
            for text in [t for t in (first_prompt, prompt) if t]:
                planned.append([self.bin, "send", *s_args, "-b", "<pair-block>", "--", text])
                planned.append([self.bin, "send-key", *s_args, "-b", "<pair-block>", "enter"])
            return {
                "host": "rex",
                "status": "dry-run",
                "placement": "split",
                "workspace_id": sid_hint,
                "name": pair_name,
                "runner": runner,
                "ratio": pct,
                "min_cols": min_cols,
                "on_narrow": on_narrow,
                "planned_commands": [shlex.join(c) for c in planned],
            }

        self.ensure_available()
        resolved, view_data = self._resolve_rex_pair_anchor(target, workspace_id=workspace_id)
        sid = resolved["session_id"]
        wid = resolved["window_id"]
        anchor_bid = resolved["block_id"]
        wlabel = resolved["label"]
        anchor_blabel = resolved.get("block_label", "")
        if not anchor_bid:
            raise BstackError(f"Could not resolve Rex anchor block for '{target or 'current'}'")

        topic = extract_topic(wlabel, anchor_blabel)
        pair_name = derive_pair_name(
            wlabel,
            anchor_blabel,
            explicit_name=name,
            fallback_suffix=anchor_bid,
        )

        existing = self._find_rex_pair_in_view(
            view_data,
            window_id=wid,
            anchor_block_id=anchor_bid,
            topic=topic,
            pair_name=pair_name,
        )
        if existing:
            ex_runner, ex_state = self._describe_rex_block_state(existing["block_id"], sid)
            if ex_state == "exited":
                raise BstackError(
                    f"Existing Rex pair pane '{existing['name']}' ({existing['block_id']}) has exited; "
                    f"close it with 'bstack-host pair close {existing['name']}' before reopening."
                )
            if ex_state == "blocked":
                return {
                    "host": "rex",
                    "status": "blocked",
                    "state": "blocked",
                    "already_open": True,
                    "submitted": False,
                    "placement": existing["placement"],
                    "workspace_id": sid,
                    "tab_id": existing["window_id"],
                    "pane_id": existing["block_id"],
                    "anchor_pane_id": anchor_bid,
                    "anchor_name": anchor_blabel or wlabel or anchor_bid,
                    "label": existing["label"] or wlabel,
                    "name": existing["name"],
                    "runner": ex_runner,
                    "note": "Existing pair pane is blocked on a trust/approval prompt; approve it directly in Rex.",
                }
            return {
                "host": "rex",
                "status": "already-open",
                "state": ex_state,
                "placement": existing["placement"],
                "workspace_id": sid,
                "tab_id": existing["window_id"],
                "pane_id": existing["block_id"],
                "anchor_pane_id": anchor_bid,
                "anchor_name": anchor_blabel or wlabel or anchor_bid,
                "label": existing["label"] or wlabel,
                "name": existing["name"],
                "runner": ex_runner,
            }

        # Check duplicate block name across session without rejecting the existing window label
        existing_block_labels = {
            str(b.get("label") or "").lower()
            for w in (view_data.get("windows") or [])
            if isinstance(w, dict)
            for b in self._iter_window_blocks(w)
            if str(b.get("label") or "")
        }
        if pair_name.lower() in existing_block_labels:
            raise BstackError(
                f"Rex pane/agent '{pair_name}' already exists in another tab; "
                "pass an explicit --name pair-<unique> to disambiguate."
            )

        # Auto-name an unnamed anchor block (never as pair-*, shell, or board; fail closed on rename failure)
        anchor_name = anchor_blabel
        if not self._is_named_block_label(anchor_blabel):
            cand_anchor = self._unique_rex_anchor_name(wlabel, anchor_bid, existing_block_labels, pair_name)
            ren = _run([self.bin, "block", "rename", *self._session_arg(sid), anchor_bid, cand_anchor], check=False)
            if ren.returncode != 0:
                detail = (ren.stderr or ren.stdout).strip()
                raise BstackError(
                    f"Failed to name unnamed Rex anchor block '{anchor_bid}' before splitting: {detail}"
                )
            anchor_name = cand_anchor

        if cols is not None:
            detected_cols, cols_source = cols, "override"
        else:
            detected_cols, cols_source = self._effective_window_columns(
                anchor=anchor_bid, session_id=sid, window_id=wid, view_data=view_data
            )
            if detected_cols > 0 and cols_source in ("sibling_window", "sibling_session"):
                w_frac = self._rex_anchor_layout_fraction(view_data, wid, anchor_bid)
                if w_frac < 0.99:
                    detected_cols = int(round(detected_cols * w_frac))

        if not force and min_cols > 0 and detected_cols > 0 and detected_cols < min_cols:
            if on_narrow == "fallback-tab":
                fb_topic = topic or pair_name.removeprefix(PAIR_NAME_PREFIX)
                fb_label = format_tab_label(fb_topic, "pair")
                res = self.spawn(
                    cwd=cwd,
                    label=fb_label,
                    name=pair_name,
                    runner=runner,
                    runner_args=runner_args,
                    workspace_id=sid,
                    first_prompt=first_prompt,
                    prompt=prompt,
                    wait=wait,
                    timeout_ms=timeout_ms,
                    report_file=report_file,
                    dry_run=False,
                )
                res.update({
                    "placement": "tab",
                    "anchor_pane_id": anchor_bid,
                    "anchor_name": anchor_name,
                    "cols": detected_cols,
                    "cols_source": cols_source,
                    "fallback_reason": (
                        f"terminal width {detected_cols} < min_cols {min_cols}; "
                        f"opened sibling tab {fb_label}"
                    ),
                })
                return res
            return {
                "host": "rex",
                "status": "skipped",
                "reason": f"terminal width {detected_cols} < min_cols {min_cols}",
                "cols": detected_cols,
                "cols_source": cols_source,
                "min_cols": min_cols,
            }

        split_cmd = [
            self.bin, "split",
            *self._session_arg(sid),
            "-b", anchor_bid,
            "--split=right",
            "--ratio", str(pct),
            "--label", pair_name,
            "--focus=false",
            "-c", cwd,
            "--interactive",
            "--keep-open",
            "--json",
            "--", *self._launch_argv(runner, runner_args),
        ]
        created = _parse_json(_run(split_cmd).stdout, "rex split")
        new_bid = str(
            created.get("block_id")
            or (created.get("block") or {}).get("block_id")
            or ((created.get("block_ids") or [""])[0])
            or ""
        )
        if not new_bid:
            raise BstackError(f"Failed to parse block_id from rex split: {created}")

        return self._bootstrap_block(
            block_id=new_bid,
            session_id=sid,
            window_id=wid,
            label=wlabel or pair_name,
            name=pair_name,
            runner=runner,
            first_prompt=first_prompt,
            prompt=prompt,
            wait=wait,
            timeout_ms=timeout_ms,
            report_file=report_file,
            extra_fields={
                "placement": "split",
                "anchor_pane_id": anchor_bid,
                "anchor_name": anchor_name,
                "cols": detected_cols,
                "cols_source": cols_source,
            },
        )

    def pair_close(self, *, target: str = "", workspace_id: str = "", dry_run: bool = False) -> dict[str, Any]:
        self.ensure_available()
        st = self.pair_status(target=target, workspace_id=workspace_id)
        if not st.get("open"):
            return {"host": "rex", "status": "not-open"}
        sid = str(st.get("workspace_id") or "")
        s_args = self._session_arg(sid)
        placement = str(st.get("placement") or "split")
        blk_id = str(st.get("pane_id") or "")
        win_id = str(st.get("tab_id") or "")
        confirmed_sole = bool(st.get("confirmed_sole_pane", False))
        if placement == "tab" and win_id and confirmed_sole:
            close_cmd = [self.bin, "window", "close", *s_args, win_id]
        else:
            close_cmd = [self.bin, "block", "close", *s_args, blk_id]
        if dry_run:
            return {
                "host": "rex",
                "status": "dry-run",
                "action": "close",
                "name": st.get("name", ""),
                "pane_id": blk_id,
                "tab_id": win_id,
                "workspace_id": sid,
                "placement": placement,
                "planned_commands": [shlex.join(close_cmd)],
            }
        _run(close_cmd)
        return {
            "host": "rex",
            "status": "closed",
            "name": st.get("name", ""),
            "pane_id": blk_id,
            "tab_id": win_id,
            "workspace_id": sid,
            "placement": placement,
        }


_TRANSCRIPT_RUNNER_ALIASES = {
    "claude": "claude",
    "claude-code": "claude",
    "codex": "codex",
    "agy": "agy",
    "antigravity": "agy",
    "antigravity-cli": "agy",
    "pi": "pi",
    "cursor": "cursor",
    "cursor-agent": "cursor",
    "agent": "cursor",
}

_CODEX_SCAFFOLD_PREFIXES = (
    "<environment_context>",
    "<permissions instructions>",
    "<INSTRUCTIONS>",
    "<collaboration_mode>",
    "<turn_aborted>",
    "<user_instructions>",
)

_CODEX_SCAN_LIMIT = 500
_META_LINE_MAX_BYTES = 2 * 1024 * 1024


def _sanitize_utf8_text(text: str) -> str:
    """Replace lone UTF-16 surrogates so stdout writing never fails with UnicodeEncodeError."""
    return text.encode("utf-8", errors="replace").decode("utf-8")


def normalize_transcript_runner(raw: str) -> str:
    """Normalize a host/process runner token or executable path to a supported runner key."""
    token = raw.strip()
    if not token:
        return ""
    base = Path(token).name.lower()
    if base in _TRANSCRIPT_RUNNER_ALIASES:
        return _TRANSCRIPT_RUNNER_ALIASES[base]
    low = token.lower()
    if low in _TRANSCRIPT_RUNNER_ALIASES:
        return _TRANSCRIPT_RUNNER_ALIASES[low]
    return ""


_LSOF_LINUX_SUFFIX_RE = re.compile(r" \((?:path (?:dev|inode)=[^)]+|stat: [^)]+)\)$")


def _normalize_open_path(raw: str, *, strip_lsof_suffix: bool = False) -> str | None:
    path = _LSOF_LINUX_SUFFIX_RE.sub("", raw) if strip_lsof_suffix else raw
    if not path.startswith("/") or path.endswith(" (deleted)"):
        return None
    return path


def _dedup_open_paths(raw_paths: list[str], *, strip_lsof_suffix: bool = False) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in raw_paths:
        norm = _normalize_open_path(raw, strip_lsof_suffix=strip_lsof_suffix)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _proc_open_paths(pid: int) -> tuple[bool, list[str]]:
    """Read open/mapped/cwd filesystem paths from Linux /proc/<pid>/{fd,cwd,maps} without spawning lsof."""
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return False, []
    proc_dir = proc_root / str(pid)
    fd_dir = proc_dir / "fd"
    try:
        fd_entries = list(fd_dir.iterdir())
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        # /proc is mounted, so an exited or inaccessible PID cannot be inspected via unprivileged lsof either
        return True, []
    except OSError:
        return False, []

    raw_paths: list[str] = []

    # 1. Open file descriptors
    for entry in fd_entries:
        try:
            raw_paths.append(os.readlink(entry))
        except OSError:
            continue

    # 2. Current working directory (matches lsof's `cwd` entry)
    try:
        raw_paths.append(os.readlink(proc_dir / "cwd"))
    except OSError:
        pass

    # 3. Memory-mapped files (covers files mmapped and then closed)
    try:
        with (proc_dir / "maps").open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\r\n").split(None, 5)
                if len(parts) == 6:
                    raw_paths.append(parts[5])
    except OSError:
        pass

    return True, _dedup_open_paths(raw_paths)


def _lsof_open_paths(pid: int, env: dict[str, str] | None = None) -> list[str]:
    """Return open/mapped/cwd paths for pid (via /proc on Linux unless BSTACK_LSOF_BIN is set, else lsof)."""
    if pid <= 0:
        return []
    e = os.environ if env is None else env
    explicit_lsof = e.get("BSTACK_LSOF_BIN")
    if not explicit_lsof and sys.platform.startswith("linux"):
        ok, proc_paths = _proc_open_paths(pid)
        if ok:
            return proc_paths
    lsof_bin = explicit_lsof or "lsof"
    try:
        res = _run([lsof_bin, "-Fn", "-p", str(pid)], check=False, timeout_s=10.0)
    except (BstackError, OSError):
        return []
    if res.returncode != 0 and not res.stdout:
        return []
    raw_lines = [line[1:] for line in res.stdout.splitlines() if line.startswith("n") and len(line) > 1]
    return _dedup_open_paths(raw_lines, strip_lsof_suffix=True)


def _cwd_variants(cwd_hints: list[str]) -> list[str]:
    """Return deduplicated logical/physical directory aliases (including macOS /private <-> logical)."""
    out: list[str] = []

    def _add(p: str) -> None:
        if p and p not in out:
            out.append(p)

    for raw in cwd_hints:
        s = raw.strip()
        if not s:
            continue
        absp = os.path.abspath(s)
        realp = os.path.realpath(s)
        _add(absp)
        _add(realp)
        for p in (absp, realp):
            if p.startswith("/private/"):
                logical = p[len("/private"):]
                if logical and os.path.realpath(logical) == realp:
                    _add(logical)
            elif p.startswith(("/tmp", "/var")):
                phys = f"/private{p}"
                if os.path.realpath(phys) == realp:
                    _add(phys)
    return out


def _same_dir(a: str, b: str) -> bool:
    if not a or not b:
        return False
    a_vars = {os.path.abspath(a), os.path.realpath(a)}
    b_vars = {os.path.abspath(b), os.path.realpath(b)}
    return bool(a_vars & b_vars)


def _safe_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return -1.0


def _is_within(path: Path, root: Path) -> bool:
    """Ensure resolved path stays strictly inside the runner's store directory."""
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, ValueError):
        return False


def _is_safe_session_id(sid: str) -> bool:
    return bool(sid) and "/" not in sid and "\\" not in sid and ".." not in sid and "\x00" not in sid


def _iter_jsonl_dicts(
    fh: Any,
    *,
    prefilter: tuple[str, ...] = (),
) -> Iterator[tuple[int, dict[str, Any]]]:
    """Yield (line_idx, parsed_dict) tolerating malformed lines and mid-stream I/O errors."""
    try:
        for idx, line in enumerate(fh):
            if prefilter and not any(tok in line for tok in prefilter):
                continue
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(obj, dict):
                yield idx, obj
    except OSError:
        return


def _codex_session_meta(path: Path) -> tuple[dict[str, Any], bool]:
    """Read line-1 Codex session_meta; returns (payload, parse_ok)."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            first = fh.readline(_META_LINE_MAX_BYTES)
        if not first:
            return {}, False
        if not first.endswith("\n") and len(first) >= _META_LINE_MAX_BYTES:
            return {}, False
        obj = json.loads(first.strip())
        if isinstance(obj, dict) and obj.get("type") == "session_meta":
            pl = obj.get("payload")
            if isinstance(pl, dict):
                return pl, True
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return {}, False


def _is_codex_subagent(meta: dict[str, Any]) -> bool:
    src = meta.get("source")
    return isinstance(src, dict) and "subagent" in src


def _claude_file_cwd(path: Path) -> str:
    """Read the verified cwd field from the head of a Claude JSONL transcript."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, obj in _iter_jsonl_dicts(fh):
                if idx > 40:
                    break
                c = obj.get("cwd")
                if isinstance(c, str) and c.strip():
                    return c.strip()
    except OSError:
        pass
    return ""


def _pi_file_cwd(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            first = fh.readline(_META_LINE_MAX_BYTES).strip()
        if not first:
            return ""
        obj = json.loads(first)
        if isinstance(obj, dict) and obj.get("type") == "session":
            c = obj.get("cwd")
            if isinstance(c, str) and c.strip():
                return c.strip()
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return ""


def _runner_store_root(runner: str, home: Path) -> Path | None:
    if runner == "claude":
        return home / ".claude" / "projects"
    if runner == "codex":
        return home / ".codex" / "sessions"
    if runner == "agy":
        return home / ".gemini" / "antigravity-cli" / "brain"
    if runner == "pi":
        return home / ".pi" / "agent" / "sessions"
    if runner == "cursor":
        return home / ".cursor" / "projects"
    return None


def _resolve_claude_by_session_id(
    sid: str,
    projects_root: Path,
    cwds: list[str],
) -> tuple[Path | None, str]:
    if not _is_safe_session_id(sid):
        return None, "invalid claude session ID"
    for c in cwds:
        enc = re.sub(r"[^A-Za-z0-9-]", "-", c)
        cand = projects_root / enc / f"{sid}.jsonl"
        if cand.is_file() and _is_within(cand, projects_root):
            return cand, ""
    if projects_root.is_dir():
        try:
            for proj_dir in projects_root.iterdir():
                if not proj_dir.is_dir():
                    continue
                cand = proj_dir / f"{sid}.jsonl"
                if cand.is_file() and _is_within(cand, projects_root):
                    return cand, ""
        except OSError:
            pass
    return None, f"claude session '{sid}' transcript file not yet created"


def _resolve_by_session_ref(
    runner: str,
    session_ref: tuple[str, str],
    home: Path,
    cwds: list[str],
) -> tuple[Path | None, str]:
    kind, val = session_ref
    store_root = _runner_store_root(runner, home)
    if store_root is None:
        return None, f"unsupported runner '{runner}' for session ref"

    if kind == "path":
        cand = Path(val)
        if not (cand.is_file() and _is_within(cand, store_root)):
            return None, f"{runner} session_ref path unavailable or outside store"
        if runner == "codex":
            meta, ok = _codex_session_meta(cand)
            if not ok or _is_codex_subagent(meta):
                return None, "codex session_ref path is not an eligible top-level session"
        return cand, ""

    if kind == "id":
        if not _is_safe_session_id(val):
            return None, f"invalid {runner} session ID"
        if runner == "claude":
            return _resolve_claude_by_session_id(val, store_root, cwds)
        if runner == "agy":
            cand = store_root / val / ".system_generated" / "logs" / "transcript.jsonl"
            if cand.is_file() and _is_within(cand, store_root):
                return cand, ""
            return None, f"agy session '{val}' transcript file not yet created"
        if runner == "codex":
            if store_root.is_dir():
                try:
                    matches = [
                        p for p in store_root.rglob(f"*{val}*.jsonl")
                        if p.is_file() and _is_within(p, store_root)
                    ]
                except OSError:
                    matches = []
                elig: list[Path] = []
                for p in matches:
                    meta, ok = _codex_session_meta(p)
                    if not ok or _is_codex_subagent(meta):
                        continue
                    mid = str(meta.get("id") or "").strip()
                    if mid:
                        if mid == val:
                            elig.append(p)
                    elif p.stem == val or p.stem.endswith(f"-{val}"):
                        elig.append(p)
                if len(elig) == 1:
                    return elig[0], ""
                if len(elig) > 1:
                    return None, f"ambiguous codex session ID '{val}'"
            return None, f"codex session '{val}' transcript file not yet created"
        if runner == "pi":
            if store_root.is_dir():
                try:
                    matches = [
                        p for p in store_root.rglob(f"*{val}*.jsonl")
                        if p.is_file() and _is_within(p, store_root)
                    ]
                except OSError:
                    matches = []
                elig_pi: list[Path] = []
                for p in matches:
                    try:
                        with p.open("r", encoding="utf-8", errors="replace") as fh:
                            first = json.loads(fh.readline(_META_LINE_MAX_BYTES).strip())
                    except (OSError, json.JSONDecodeError, ValueError):
                        first = {}
                    fid = str(first.get("id") or "").strip() if isinstance(first, dict) and first.get("type") == "session" else ""
                    if fid:
                        if fid == val:
                            elig_pi.append(p)
                    elif p.stem == val or p.stem.endswith(f"_{val}"):
                        elig_pi.append(p)
                if len(elig_pi) == 1:
                    return elig_pi[0], ""
                if len(elig_pi) > 1:
                    return None, f"ambiguous pi session ID '{val}'"
            return None, f"pi session '{val}' transcript file not yet created"
        if runner == "cursor":
            if store_root.is_dir():
                try:
                    matches = [
                        p for p in store_root.glob(f"*/agent-transcripts/{val}/{val}.jsonl")
                        if p.is_file() and _is_within(p, store_root)
                    ]
                except OSError:
                    matches = []
                if len(matches) == 1:
                    return matches[0], ""
                if len(matches) > 1:
                    return None, f"ambiguous cursor session ID '{val}'"
            return None, f"cursor session '{val}' transcript file not yet created"

    return None, f"unsupported session_ref kind '{kind}'"


def resolve_transcript_path(
    *,
    runner: str,
    pid: int = 0,
    cwd_hints: list[str] | None = None,
    session_ref: tuple[str, str] | None = None,
    env: dict[str, str] | None = None,
) -> tuple[Path | None, str]:
    """Resolve the active JSONL transcript path fail-closed (never attributing another session)."""
    norm_runner = normalize_transcript_runner(runner)
    if not norm_runner:
        return None, f"unsupported runner '{runner or 'unknown'}'"
    e = os.environ if env is None else env
    home = Path(e.get("HOME") or os.path.expanduser("~"))
    cwds = _cwd_variants(cwd_hints or [])

    # Tier 1: explicit host session reference (never fall through to CWD history if missing)
    if session_ref is not None:
        return _resolve_by_session_ref(norm_runner, session_ref, home, cwds)

    if norm_runner == "claude":
        projects_root = home / ".claude" / "projects"
        # Tier 2: exact PID session registry
        if pid > 0:
            sess_file = home / ".claude" / "sessions" / f"{pid}.json"
            if sess_file.is_file():
                try:
                    raw_s = sess_file.read_text(encoding="utf-8", errors="replace")
                    sdata = json.loads(raw_s)
                except (OSError, json.JSONDecodeError, ValueError):
                    return None, f"unreadable claude session registry for pid {pid}"
                if not isinstance(sdata, dict):
                    return None, f"invalid claude session registry for pid {pid}"
                sid = str(sdata.get("sessionId") or "").strip()
                if sid:
                    sess_cwds = _cwd_variants([str(sdata.get("cwd") or ""), *cwds])
                    return _resolve_claude_by_session_id(sid, projects_root, sess_cwds)
        # Tier 3: unambiguous CWD match (verified against actual file cwd metadata)
        if cwds and projects_root.is_dir():
            seen: set[Path] = set()
            candidates: list[Path] = []
            for c in cwds:
                enc = re.sub(r"[^A-Za-z0-9-]", "-", c)
                pdir = projects_root / enc
                if pdir.is_dir() and _is_within(pdir, projects_root):
                    try:
                        for f in pdir.iterdir():
                            if (
                                f.is_file()
                                and f.suffix == ".jsonl"
                                and not f.name.startswith("agent-")
                                and _is_within(f, projects_root)
                            ):
                                rf = f.resolve()
                                if rf in seen:
                                    continue
                                fcwd = _claude_file_cwd(f)
                                if fcwd and not any(_same_dir(fcwd, target_c) for target_c in cwds):
                                    continue
                                seen.add(rf)
                                candidates.append(f)
                    except OSError:
                        pass
            if len(candidates) == 1:
                return candidates[0], ""
            if len(candidates) > 1:
                return None, f"ambiguous: {len(candidates)} claude transcripts match cwd without session identity"
        return None, "no transcript file found for claude"

    if norm_runner == "codex":
        sessions_root = home / ".codex" / "sessions"
        # Tier 2: exact PID open files (fail closed on multiple eligible or unresolved open rollouts)
        if pid > 0:
            open_cands: list[Path] = []
            seen_open: set[Path] = set()
            unresolved_open = 0
            for raw_p in _lsof_open_paths(pid, env=e):
                if not raw_p.endswith(".jsonl"):
                    continue
                p = Path(raw_p)
                if not p.is_file():
                    continue
                if sessions_root.is_dir() and not _is_within(p, sessions_root):
                    continue
                rp = p.resolve()
                if rp in seen_open:
                    continue
                seen_open.add(rp)
                meta, ok = _codex_session_meta(p)
                if not ok:
                    unresolved_open += 1
                    continue
                if _is_codex_subagent(meta):
                    continue
                open_cands.append(p)
            if len(open_cands) == 1 and unresolved_open == 0:
                return open_cands[0], ""
            if len(open_cands) > 1 or (len(open_cands) == 1 and unresolved_open > 0):
                return None, f"ambiguous: {len(open_cands) + unresolved_open} open codex transcripts for pid {pid}"
            if unresolved_open > 0:
                return None, "codex open rollout metadata unresolved or exceeded parser limit"
        # Tier 3: unambiguous CWD match (must complete scan before asserting uniqueness)
        if cwds and sessions_root.is_dir():
            try:
                files = [p for p in sessions_root.rglob("*.jsonl") if p.is_file() and _is_within(p, sessions_root)]
            except OSError:
                files = []
            files.sort(key=_safe_mtime, reverse=True)
            matches: list[Path] = []
            for p in files[:_CODEX_SCAN_LIMIT]:
                meta, ok = _codex_session_meta(p)
                if not ok or _is_codex_subagent(meta):
                    continue
                mcwd = str(meta.get("cwd") or "")
                if any(_same_dir(mcwd, c) for c in cwds):
                    matches.append(p)
                    if len(matches) > 1:
                        return None, "ambiguous: multiple codex transcripts match cwd without session identity"
            if len(files) > _CODEX_SCAN_LIMIT:
                return None, f"codex CWD scan incomplete ({len(files)} files exceed limit {_CODEX_SCAN_LIMIT})"
            if len(matches) == 1:
                return matches[0], ""
        return None, "no transcript file found for codex"

    if norm_runner == "agy":
        brain_root = home / ".gemini" / "antigravity-cli" / "brain"
        if pid > 0:
            seen_dirs: set[Path] = set()
            agy_cands: list[Path] = []
            for raw_p in _lsof_open_paths(pid, env=e):
                m = re.match(r"^(.*?/brain/([^/]+))(?:/|$)", raw_p)
                if not m:
                    continue
                conv_dir_str, conv_id = m.group(1), m.group(2)
                if not _is_safe_session_id(conv_id) or conv_id.startswith("."):
                    continue
                conv_path = Path(conv_dir_str)
                try:
                    rconv = conv_path.resolve()
                except OSError:
                    continue
                if rconv in seen_dirs:
                    continue
                seen_dirs.add(rconv)
                tfile = conv_path / ".system_generated" / "logs" / "transcript.jsonl"
                if tfile.is_file() and (not brain_root.is_dir() or _is_within(tfile, brain_root)):
                    agy_cands.append(tfile)
            if len(agy_cands) == 1:
                return agy_cands[0], ""
            if len(agy_cands) > 1:
                return None, f"ambiguous: {len(agy_cands)} open agy transcripts for pid {pid}"
        return None, "no open agy transcript found (refusing blind CWD guess)"

    if norm_runner == "pi":
        sess_root = home / ".pi" / "agent" / "sessions"
        if pid > 0:
            pi_seen: set[Path] = set()
            pi_open: list[Path] = []
            for raw_p in _lsof_open_paths(pid, env=e):
                if not raw_p.endswith(".jsonl") or "/.pi/agent/sessions/" not in raw_p:
                    continue
                p = Path(raw_p)
                if not p.is_file() or (sess_root.is_dir() and not _is_within(p, sess_root)):
                    continue
                rp = p.resolve()
                if rp not in pi_seen:
                    pi_seen.add(rp)
                    pi_open.append(p)
            if len(pi_open) == 1:
                return pi_open[0], ""
            if len(pi_open) > 1:
                return None, f"ambiguous: {len(pi_open)} open pi transcripts for pid {pid}"
        if cwds and sess_root.is_dir():
            seen_pi: set[Path] = set()
            pi_matches: list[Path] = []
            # Check direct encoded dirs first, plus verified session cwd across session dirs
            cand_dirs: list[Path] = []
            for c in cwds:
                enc = f"--{c.lstrip('/').replace('/', '-')}--"
                sdir = sess_root / enc
                if sdir.is_dir() and _is_within(sdir, sess_root) and sdir not in cand_dirs:
                    cand_dirs.append(sdir)
            for sdir in cand_dirs:
                try:
                    for f in sdir.iterdir():
                        if f.is_file() and f.suffix == ".jsonl" and _is_within(f, sess_root):
                            rf = f.resolve()
                            if rf in seen_pi:
                                continue
                            fcwd = _pi_file_cwd(f)
                            if fcwd and not any(_same_dir(fcwd, target_c) for target_c in cwds):
                                continue
                            seen_pi.add(rf)
                            pi_matches.append(f)
                except OSError:
                    pass
            if len(pi_matches) == 1:
                return pi_matches[0], ""
            if len(pi_matches) > 1:
                return None, f"ambiguous: {len(pi_matches)} pi transcripts match cwd without session identity"
        return None, "no transcript file found for pi"

    if norm_runner == "cursor":
        proj_root = home / ".cursor" / "projects"
        if pid > 0:
            cur_seen: set[Path] = set()
            cur_open: list[Path] = []
            for raw_p in _lsof_open_paths(pid, env=e):
                if not raw_p.endswith(".jsonl") or "/agent-transcripts/" not in raw_p:
                    continue
                p = Path(raw_p)
                if not p.is_file() or (proj_root.is_dir() and not _is_within(p, proj_root)):
                    continue
                rp = p.resolve()
                if rp not in cur_seen:
                    cur_seen.add(rp)
                    cur_open.append(p)
            if len(cur_open) == 1:
                return cur_open[0], ""
            if len(cur_open) > 1:
                return None, f"ambiguous: {len(cur_open)} open cursor transcripts for pid {pid}"
        if cwds and proj_root.is_dir():
            seen_cur: set[Path] = set()
            cur_matches: list[Path] = []
            for c in cwds:
                enc = re.sub(r"[^A-Za-z0-9-]", "-", c.lstrip("/"))
                tdir = proj_root / enc / "agent-transcripts"
                if tdir.is_dir() and _is_within(tdir, proj_root):
                    try:
                        for p in tdir.glob("*/*.jsonl"):
                            if p.is_file() and _is_within(p, proj_root):
                                rp = p.resolve()
                                if rp not in seen_cur:
                                    seen_cur.add(rp)
                                    cur_matches.append(p)
                    except OSError:
                        pass
            if len(cur_matches) == 1:
                return cur_matches[0], ""
            if len(cur_matches) > 1:
                return None, f"ambiguous: {len(cur_matches)} cursor transcripts match cwd without session identity"
        return None, "no transcript file found for cursor"

    return None, f"unsupported runner '{norm_runner}'"


def _extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") in ("text", "input_text", "output_text"):
                txt = item.get("text")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
        return "\n".join(parts).strip()
    return ""


def _is_codex_scaffold_user(text: str) -> bool:
    if text == "# AGENTS.md instructions":
        return True
    if text.startswith(("# AGENTS.md instructions\n", "# AGENTS.md instructions\r\n", "# AGENTS.md instructions for ")):
        return True
    return any(text.startswith(pref) for pref in _CODEX_SCAFFOLD_PREFIXES)


def _clean_claude_user_text(text: str) -> str:
    cleaned = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<local-command-caveat>.*?</local-command-caveat>", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def _clean_agy_user_text(text: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.DOTALL)
    if m:
        return m.group(1).strip()
    cleaned = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def _clean_cursor_user_text(text: str) -> str:
    m = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, flags=re.DOTALL)
    if m:
        return m.group(1).strip()
    cleaned = re.sub(r"<timestamp>.*?</timestamp>", "", text, flags=re.DOTALL)
    return cleaned.strip()


def _recover_agy_full_content(
    compact_path: Path,
    targets: list[tuple[int, int, str]],
) -> dict[int, str]:
    """Recover untruncated AGY content by validating containment, step_index, and record type."""
    full_path = compact_path.with_name("transcript_full.jsonl")
    if not targets or not full_path.is_file() or not _is_within(full_path, compact_path.parent):
        return {}

    by_step: dict[int, list[tuple[int, str]]] = {}
    for line_idx, step_idx, exp_type in targets:
        by_step.setdefault(step_idx, []).append((line_idx, exp_type))

    step_hits: dict[int, list[tuple[str, str]]] = {}
    try:
        with full_path.open("r", encoding="utf-8", errors="replace") as fh:
            for _, obj in _iter_jsonl_dicts(fh, prefilter=('"USER_INPUT"', '"PLANNER_RESPONSE"')):
                otype = str(obj.get("type") or "")
                content = obj.get("content")
                if not isinstance(content, str) or not content.strip():
                    continue
                raw_step = obj.get("step_index")
                if isinstance(raw_step, int) and not isinstance(raw_step, bool) and raw_step in by_step:
                    step_hits.setdefault(raw_step, []).append((otype, content.strip()))
    except OSError:
        return {}

    recovered: dict[int, str] = {}
    for step_idx, reqs in by_step.items():
        hits = step_hits.get(step_idx) or []
        for line_idx, exp_type in reqs:
            typed_vals = {txt for otype, txt in hits if otype == exp_type}
            if len(typed_vals) == 1:
                recovered[line_idx] = next(iter(typed_vals))
    return recovered


def _parse_claude_turns(fh: Any, limit: int) -> tuple[list[tuple[str, str]], int]:
    recent: deque[tuple[str, str]] = deque(maxlen=limit)
    total = 0
    for _, obj in _iter_jsonl_dicts(fh, prefilter=('"user"', '"assistant"')):
        if obj.get("isSidechain") or obj.get("isMeta"):
            continue
        role = obj.get("type")
        if role not in ("user", "assistant"):
            continue
        msg = obj.get("message")
        if not isinstance(msg, dict):
            continue
        txt = _extract_text_content(msg.get("content"))
        if role == "user":
            txt = _clean_claude_user_text(txt)
        if txt:
            recent.append((role, txt))
            total += 1
    return list(recent), total


def _parse_codex_turns(fh: Any, limit: int) -> tuple[list[tuple[str, str]], int]:
    recent: deque[tuple[str, str]] = deque(maxlen=limit)
    total = 0
    last_entry: tuple[str, str, str] | None = None
    for _, obj in _iter_jsonl_dicts(fh, prefilter=('"message"', '"user_message"', '"agent_message"')):
        otype = obj.get("type")
        pl = obj.get("payload")
        if not isinstance(pl, dict):
            continue
        source_kind = ""
        item: tuple[str, str] | None = None
        if otype == "response_item" and pl.get("type") == "message":
            role = pl.get("role")
            if role in ("user", "assistant"):
                txt = _extract_text_content(pl.get("content"))
                if txt and not (role == "user" and _is_codex_scaffold_user(txt)):
                    source_kind = "response_item"
                    item = (role, txt)
        elif otype == "event_msg" and pl.get("type") in ("user_message", "agent_message"):
            role = "user" if pl.get("type") == "user_message" else "assistant"
            raw_msg = pl.get("message")
            txt = raw_msg.strip() if isinstance(raw_msg, str) else ""
            if txt and not (role == "user" and _is_codex_scaffold_user(txt)):
                source_kind = "event_msg"
                item = (role, txt)
        if item is not None:
            # Deduplicate cross-source mirrors (response_item <-> event_msg) while preserving repeated same-source messages
            if last_entry is not None and last_entry[0] != source_kind and last_entry[1] == item[0] and last_entry[2] == item[1]:
                last_entry = (source_kind, item[0], item[1])
                continue
            recent.append(item)
            last_entry = (source_kind, item[0], item[1])
            total += 1
    return list(recent), total


def _parse_agy_turns(fh: Any, path: Path, limit: int) -> tuple[list[tuple[str, str]], int]:
    recent: deque[tuple[int, int | None, str, str, str, bool]] = deque(maxlen=limit)
    total = 0
    for idx, obj in _iter_jsonl_dicts(fh, prefilter=('"USER_INPUT"', '"PLANNER_RESPONSE"')):
        otype = obj.get("type")
        tf = obj.get("truncated_fields")
        trunc = isinstance(tf, list) and ("content" in tf)
        raw_step = obj.get("step_index")
        step_idx = raw_step if (isinstance(raw_step, int) and not isinstance(raw_step, bool)) else None
        if otype == "USER_INPUT":
            raw_c = obj.get("content")
            if isinstance(raw_c, str):
                txt = _clean_agy_user_text(raw_c)
                if txt:
                    recent.append((idx, step_idx, "USER_INPUT", "user", txt, trunc))
                    total += 1
        elif otype == "PLANNER_RESPONSE":
            raw_c = obj.get("content")
            if isinstance(raw_c, str) and raw_c.strip():
                recent.append((idx, step_idx, "PLANNER_RESPONSE", "assistant", raw_c.strip(), trunc))
                total += 1
    needed = [(idx, step_idx, otype) for idx, step_idx, otype, _, _, trunc in recent if trunc and step_idx is not None]
    full_map = _recover_agy_full_content(path, needed)
    out_turns: list[tuple[str, str]] = []
    for idx, _, _, role, txt, _ in recent:
        full_txt = full_map.get(idx, txt)
        if role == "user":
            full_txt = _clean_agy_user_text(full_txt)
        out_turns.append((role, full_txt))
    return out_turns, total


def _parse_pi_turns(fh: Any, limit: int) -> tuple[list[tuple[str, str]], int]:
    recent: deque[tuple[str, str]] = deque(maxlen=limit)
    total = 0
    for _, obj in _iter_jsonl_dicts(fh, prefilter=('"message"',)):
        if obj.get("type") != "message":
            continue
        msg = obj.get("message")
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        txt = _extract_text_content(msg.get("content"))
        if txt:
            recent.append((role, txt))
            total += 1
    return list(recent), total


def _parse_cursor_turns(fh: Any, limit: int) -> tuple[list[tuple[str, str]], int]:
    recent: deque[tuple[str, str]] = deque(maxlen=limit)
    total = 0
    for _, obj in _iter_jsonl_dicts(fh, prefilter=('"user"', '"assistant"')):
        role = obj.get("role")
        if role not in ("user", "assistant"):
            continue
        msg = obj.get("message")
        if not isinstance(msg, dict):
            continue
        txt = _extract_text_content(msg.get("content"))
        if role == "user":
            txt = _clean_cursor_user_text(txt)
        if txt:
            recent.append((role, txt))
            total += 1
    return list(recent), total


def parse_transcript_turns(path: Path, runner: str, *, turns: int = 4) -> tuple[list[tuple[str, str]], int]:
    """Parse recent human-readable (role, text) turns from a runner's JSONL transcript."""
    norm_runner = normalize_transcript_runner(runner)
    limit = max(1, int(turns))
    if not norm_runner or not path.is_file():
        return [], 0
    try:
        fh = path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return [], 0
    with fh:
        if norm_runner == "claude":
            return _parse_claude_turns(fh, limit)
        if norm_runner == "codex":
            return _parse_codex_turns(fh, limit)
        if norm_runner == "agy":
            return _parse_agy_turns(fh, path, limit)
        if norm_runner == "pi":
            return _parse_pi_turns(fh, limit)
        if norm_runner == "cursor":
            return _parse_cursor_turns(fh, limit)
    return [], 0


def _truncate_turn_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    probe_marker = f"\n... [omitted {len(text)} chars] ...\n"
    if max_chars <= len(probe_marker) + 2:
        return text[:max_chars]
    avail = max_chars - len(probe_marker)
    head_len = max(1, avail // 3)
    tail_len = max(1, avail - head_len)
    omitted = len(text) - head_len - tail_len
    if omitted <= 0:
        return text[:max_chars]
    marker = f"\n... [omitted {omitted} chars] ...\n"
    out = f"{text[:head_len].rstrip()}{marker}{text[-tail_len:].lstrip()}"
    if len(out) > max_chars:
        return out[:max_chars]
    return out


def read_target_transcript(
    *,
    runner: str,
    pid: int = 0,
    cwd_hints: list[str] | None = None,
    session_ref: tuple[str, str] | None = None,
    turns: int = 4,
    max_chars: int = 4000,
    env: dict[str, str] | None = None,
) -> tuple[str | None, str]:
    """Return formatted recent transcript turns or (None, reason) for screen fallback."""
    norm_runner = normalize_transcript_runner(runner)
    if not norm_runner:
        return None, f"unsupported runner '{runner or 'unknown'}'"
    path, reason = resolve_transcript_path(
        runner=norm_runner,
        pid=pid,
        cwd_hints=cwd_hints,
        session_ref=session_ref,
        env=env,
    )
    if path is None:
        return None, reason or f"no transcript file found for {norm_runner}"
    selected, total = parse_transcript_turns(path, norm_runner, turns=turns)
    if not selected:
        return None, f"no conversation turns parsed from {path.name}"
    header = f"[transcript runner={norm_runner} file={path.name} showing={len(selected)}/{total} turns]"
    blocks = [header]
    for role, txt in selected:
        clean_txt = _sanitize_utf8_text(_truncate_turn_text(txt, max_chars))
        blocks.append(f"\n--- [{role}] ---\n{clean_txt}")
    return _sanitize_utf8_text("\n".join(blocks) + "\n"), ""


def get_backend(host: str = "auto", env: dict[str, str] | None = None) -> HerdrBackend | RexBackend:
    resolved = detect_host(host, env=env)
    if resolved == "herdr":
        return HerdrBackend(env=env)
    if resolved == "rex":
        return RexBackend(env=env)
    raise BstackError(
        "No supported terminal host detected (expected HERDR_ENV=1 for Herdr or REX_BLOCK for Rex; "
        "or pass --host herdr|rex)."
    )


def list_all_hosts_sessions(
    *,
    all_panes: bool = False,
    env: dict[str, str] | None = None,
    errors_out: list[str] | None = None,
    timeout_s: float = 5.0,
) -> list[dict[str, str]]:
    """Best-effort query live sessions across both Rex and Herdr without autostarting missing servers."""
    combined: list[dict[str, str]] = []
    rex = RexBackend(env=env)
    try:
        combined.extend(
            rex.list_sessions(all_workspaces=True, all_panes=all_panes, autostart=False, timeout_s=timeout_s)
        )
    except (BstackError, OSError, ValueError, KeyError, TypeError) as exc:
        if errors_out is not None:
            errors_out.append(f"rex: {exc}")

    herdr = HerdrBackend(env=env)
    try:
        combined.extend(herdr.list_sessions(all_workspaces=True, all_panes=all_panes, timeout_s=timeout_s))
    except (BstackError, OSError, ValueError, KeyError, TypeError) as exc:
        if errors_out is not None:
            errors_out.append(f"herdr: {exc}")

    return combined


def format_list_table(items: list[dict[str, str]], show_host: bool = False) -> str:
    if not items:
        return "(no live sessions)"
    if show_host:
        headers = ("HOST", "NAME", "TAB", "RUNNER", "STATE", "PANE")
        rows = [
            (i.get("host", ""), i["name"], i["label"], i["runner"], i["state"], i["pane_id"])
            for i in items
        ]
    else:
        headers = ("NAME", "TAB", "RUNNER", "STATE", "PANE")
        rows = [
            (i["name"], i["label"], i["runner"], i["state"], i["pane_id"])
            for i in items
        ]
    widths = [max(len(headers[c]), *(len(r[c]) for r in rows)) for c in range(len(headers))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
    lines.extend(fmt.format(*r) for r in rows)
    return "\n".join(lines)
