"""Shared host (Herdr / Rex) and runner helpers for bstack scripts.

Single source of truth for:
- Runner CLI invocation flags across claude, codex, agy, cursor, and pi
- Host detection (Herdr via HERDR_ENV=1, Rex via REX_BLOCK)
- Unified tab/window, coordinator workspace/session, prompt, wait, read, and close actions
"""

from __future__ import annotations

import json
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SUPPORTED_RUNNERS = ("claude", "codex", "agy", "cursor", "pi")
TAB_TYPES = ("ctrl", "work", "rev", "crew", "drive")
SETTLED_STATES = frozenset({"idle", "done", "blocked", "error"})
SHELL_NAMES = frozenset({"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "csh"})

AGENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
TRUST_DIALOG_RE = re.compile(
    r"(trust this (workspace|directory|folder)|do you trust the files in this folder)",
    re.IGNORECASE,
)

MODELS_TABLE = """\
Canonical runners and model identifiers (docs/agents/agent-environment.md):

  claude : fable | opus | sonnet | haiku                      (--effort high|xhigh|medium|low)
  codex  : gpt-6.2-astra | gpt-6.2-sol | gpt-6.1-terra        (--effort xhigh|high|medium|low)
  agy    : gemini-4-neon | gemini-4-carbon | gemini-4-hydrogen (--effort xhigh|high|medium|low; carbon max: high)
  cursor : claude-opus-5-5-<effort> | claude-sonnet-5-5-<effort> | gemini-4-neon-<effort> | gemini-4-carbon-<effort> | grok-4.7-<effort>
  pi     : <provider>/<model-id>                              (--effort high|max|medium|low)
"""


class BstackError(RuntimeError):
    """User-facing error raised by bstack host/runner operations."""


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
    if cleaned.lower().startswith(prefix):
        topic = cleaned[len(prefix) :].strip()
    else:
        topic = cleaned
    return f"{tab_type}:{topic}" if topic else tab_type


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


def build_runner_args(
    runner: str,
    model: str | None = None,
    effort: str | None = None,
    cwd: str | None = None,
    add_dirs: list[str] | tuple[str, ...] = (),
    extra_args: list[str] | tuple[str, ...] = (),
    require_model: bool = False,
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

    add_dir_flags: list[str] = []
    for d in add_dirs:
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
    prefix = f"/skill:{skill}" if runner == "pi" else f"/{skill}"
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


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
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


def _extract_herdr_tab_id(data: Any) -> str:
    tab = (data.get("result") or {}).get("tab") if isinstance(data, dict) else None
    if isinstance(tab, dict) and isinstance(tab.get("tab_id"), str):
        return tab["tab_id"]
    return ""


def _extract_herdr_workspace_id(data: Any) -> str:
    ws = (data.get("result") or {}).get("workspace") if isinstance(data, dict) else None
    if isinstance(ws, dict) and isinstance(ws.get("workspace_id"), str):
        return ws["workspace_id"]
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
    ) -> dict[str, Any]:
        del report_file
        ws = workspace_id or self.env.get("HERDR_WORKSPACE_ID", "")
        tab_cmd = [
            self.bin, "tab", "create",
            "--workspace", ws or "<HERDR_WORKSPACE_ID>",
            "--cwd", cwd,
            "--label", label,
            "--env", "DISABLE_AUTO_UPDATE=true",
            "--no-focus",
        ]
        start_cmd = [
            self.bin, "agent", "start", name,
            "--kind", runner,
            "--pane", "<root-pane>",
            "--", *runner_args,
        ]
        planned = [tab_cmd, start_cmd]
        if first_prompt:
            planned.append([self.bin, "agent", "prompt", name, first_prompt, "--wait"])
        if prompt:
            p_cmd = [self.bin, "agent", "prompt", name, prompt]
            if wait:
                p_cmd.append("--wait")
            if timeout_ms is not None:
                p_cmd.extend(["--timeout", str(timeout_ms)])
            planned.append(p_cmd)

        if dry_run:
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

        tab_data = _parse_json(_run(tab_cmd).stdout, "herdr tab create")
        pane_id = _extract_herdr_pane_id(tab_data)
        tab_id = _extract_herdr_tab_id(tab_data)

        real_start = [
            self.bin, "agent", "start", name,
            "--kind", runner,
            "--pane", pane_id,
            "--", *runner_args,
        ]
        _run(real_start)

        if first_prompt:
            _run([self.bin, "agent", "prompt", name, first_prompt, "--wait"])
        if prompt:
            p_cmd = [self.bin, "agent", "prompt", name, prompt]
            if wait:
                p_cmd.append("--wait")
            if timeout_ms is not None:
                p_cmd.extend(["--timeout", str(timeout_ms)])
            _run(p_cmd)

        return {
            "host": "herdr",
            "status": "completed" if (prompt and wait) else "launched",
            "workspace_id": ws,
            "tab_id": tab_id,
            "pane_id": pane_id,
            "label": label,
            "name": name,
            "runner": runner,
        }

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
        start_cmd = [
            self.bin, "agent", "start", name,
            "--kind", runner,
            "--pane", "<root-pane>",
            "--", *runner_args,
        ]
        planned = [ws_cmd, [self.bin, "tab", "rename", "<root-tab>", tab_label], start_cmd]
        if first_prompt:
            planned.append([self.bin, "agent", "prompt", name, first_prompt, "--wait"])
        planned.append([self.bin, "agent", "prompt", name, skill_cmd])

        if dry_run:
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
        ws_id = _extract_herdr_workspace_id(ws_data)
        tab_id = _extract_herdr_tab_id(ws_data)
        if tab_id:
            _run([self.bin, "tab", "rename", tab_id, tab_label], check=False)

        _run([
            self.bin, "agent", "start", name,
            "--kind", runner,
            "--pane", pane_id,
            "--", *runner_args,
        ])
        if first_prompt:
            _run([self.bin, "agent", "prompt", name, first_prompt, "--wait"])
        _run([self.bin, "agent", "prompt", name, skill_cmd])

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

    def list_sessions(self, workspace_id: str = "", all_workspaces: bool = False) -> list[dict[str, str]]:
        self.ensure_available()
        data = _parse_json(_run([self.bin, "agent", "list"]).stdout, "herdr agent list")
        raw = (data.get("result") or {}).get("agents")
        if raw is None:
            raw = data.get("agents") if isinstance(data, dict) else []
        ws_filter = "" if all_workspaces else (workspace_id or self.env.get("HERDR_WORKSPACE_ID", ""))
        items: list[dict[str, str]] = []
        for a in raw or []:
            if not isinstance(a, dict):
                continue
            ws = str(a.get("workspace_id") or "")
            if ws_filter and ws and ws != ws_filter:
                continue
            items.append({
                "name": str(a.get("name") or a.get("agent_name") or a.get("pane_id") or ""),
                "label": str(a.get("tab_label") or a.get("name") or ""),
                "runner": str(a.get("kind") or a.get("agent_kind") or ""),
                "state": str(a.get("status") or a.get("agent_status") or "unknown"),
                "pane_id": str(a.get("pane_id") or ""),
                "tab_id": str(a.get("tab_id") or ""),
                "workspace_id": ws,
            })
        return items

    def send(
        self,
        *,
        target: str,
        text: str,
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
    ) -> dict[str, Any]:
        del report_file, workspace_id
        self.ensure_available()
        cmd = [self.bin, "agent", "prompt", target, text]
        if wait:
            cmd.append("--wait")
        if timeout_ms is not None:
            cmd.extend(["--timeout", str(timeout_ms)])
        _run(cmd)
        return {"host": "herdr", "target": target, "status": "settled" if wait else "sent"}

    def wait(
        self,
        *,
        target: str,
        until: str = "settled",
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
    ) -> dict[str, Any]:
        del report_file, workspace_id
        self.ensure_available()
        t_args = ["--timeout", str(timeout_ms)] if timeout_ms is not None else []
        if until == "working-then-settled":
            _run([self.bin, "agent", "wait", target, "--until", "working", *t_args])
            res = _run([self.bin, "agent", "wait", target, *t_args])
        elif until == "settled":
            res = _run([self.bin, "agent", "wait", target, *t_args])
        elif until in ("working", "idle", "done", "blocked"):
            res = _run([self.bin, "agent", "wait", target, "--until", until, *t_args])
        else:
            raise BstackError(f"Unsupported --until state '{until}'")

        state = until
        try:
            payload = json.loads(res.stdout)
            st = (payload.get("result") or {}).get("status") or (
                (payload.get("result") or {}).get("agent") or {}
            ).get("status")
            if isinstance(st, str) and st:
                state = st
        except Exception:
            pass
        return {"host": "herdr", "target": target, "state": state}

    def read(self, *, target: str, mode: str = "recent", lines: int = 40, workspace_id: str = "") -> str:
        del workspace_id
        self.ensure_available()
        if mode == "visible":
            return _run([self.bin, "agent", "read", target, "--source", "visible"]).stdout
        res = _run(
            [self.bin, "agent", "read", target, "--source", "recent-unwrapped", "--lines", str(lines)],
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
        return _run([self.bin, "agent", "read", target, "--source", "visible"]).stdout

    def close(self, *, target: str, workspace_id: str = "") -> dict[str, str]:
        del workspace_id
        self.ensure_available()
        tab_id = target
        if ":t" not in target:
            data = _parse_json(_run([self.bin, "agent", "get", target]).stdout, "herdr agent get")
            agent = (data.get("result") or {}).get("agent") or data.get("result") or {}
            tab_id = str(agent.get("tab_id") or "")
            if not tab_id:
                raise BstackError(f"Could not resolve Herdr tab_id for '{target}'")
        _run([self.bin, "tab", "close", tab_id])
        return {"host": "herdr", "closed": tab_id}


class RexBackend:
    host_name = "rex"

    def __init__(self, binary: str | None = None, env: dict[str, str] | None = None) -> None:
        self.env = os.environ if env is None else env
        self.bin = binary or self.env.get("REX_BIN") or "rex"
        self.startup_timeout_s = float(self.env.get("BSTACK_REX_STARTUP_TIMEOUT", "30"))
        self.report_settle_s = float(self.env.get("BSTACK_REPORT_SETTLE_SEC", "3.0"))
        self.send_delay_s = float(self.env.get("BSTACK_REX_SEND_DELAY", "0.1"))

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

    def _window_ls(self, session_id: str = "") -> dict[str, Any]:
        cmd = [self.bin, "window", "ls", *self._session_arg(session_id), "--json"]
        return _parse_json(_run(cmd).stdout, "rex window ls")

    def _block_program_status(self, block_id: str) -> dict[str, Any] | None:
        res = _run([self.bin, "block", "call", "-b", block_id, "program_status"], check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        try:
            data = json.loads(res.stdout)
            records = data.get("records") or []
            return records[0] if records and isinstance(records[0], dict) else None
        except json.JSONDecodeError:
            return None

    def _block_process(self, block_id: str) -> dict[str, Any]:
        res = _run([self.bin, "block", "call", "-b", block_id, "process"], check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return {}
        try:
            data = json.loads(res.stdout)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _block_bracketed_paste(self, block_id: str) -> bool:
        res = _run([self.bin, "block", "call", "-b", block_id, "modes"], check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return False
        try:
            data = json.loads(res.stdout)
            for m in data.get("modes") or []:
                if isinstance(m, dict) and m.get("name") == "bracketed_paste":
                    return bool(m.get("set"))
        except json.JSONDecodeError:
            pass
        return False

    def _resolve_target(self, target: str, session_id: str = "") -> dict[str, str]:
        data = self._window_ls(session_id)
        resolved_session = str(data.get("session_id") or session_id or self.env.get("REX_BLOCK", ""))
        windows = data.get("windows") or []

        def _iter_blocks(win: dict[str, Any]) -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            for layer in win.get("layers") or []:
                for blk in layer.get("blocks") or []:
                    if isinstance(blk, dict):
                        found.append(blk)
            return found

        for win in windows:
            if not isinstance(win, dict):
                continue
            win_id = str(win.get("window_id") or "")
            win_label = str(win.get("label") or "")
            focused_block = str(win.get("focused_block_id") or "")
            blocks = _iter_blocks(win)
            if not focused_block and blocks:
                focused_block = str(blocks[0].get("block_id") or "")

            for blk in blocks:
                blk_id = str(blk.get("block_id") or "")
                blk_label = str(blk.get("label") or "")
                if target == blk_id or (blk_label and target.lower() == blk_label.lower()):
                    return {
                        "session_id": resolved_session,
                        "window_id": win_id,
                        "block_id": blk_id,
                        "label": win_label or blk_label,
                    }
            if target == win_id or (win_label and target.lower() == win_label.lower()):
                return {
                    "session_id": resolved_session,
                    "window_id": win_id,
                    "block_id": focused_block,
                    "label": win_label,
                }

        if target.startswith("block:"):
            return {
                "session_id": resolved_session,
                "window_id": "",
                "block_id": target,
                "label": target,
            }
        raise BstackError(f"Rex target not found: '{target}'")

    def _send_line(self, block_id: str, text: str) -> None:
        _run([self.bin, "send", "-b", block_id, text])
        if self.send_delay_s > 0:
            time.sleep(self.send_delay_s)
        _run([self.bin, "send-key", "-b", block_id, "enter"])

    def _wait_for_startup(self, block_id: str) -> str:
        """Wait until the launched runner is ready for input, or stops on a trust dialog."""
        deadline = time.monotonic() + self.startup_timeout_s
        saw_agent_proc = False
        stable_screen = ""
        stable_since: float | None = None

        while time.monotonic() < deadline:
            status = self._block_program_status(block_id)
            if status:
                st = str(status.get("state") or "")
                if st == "blocked":
                    return "blocked"
                if st in ("idle", "done"):
                    return "ready"

            proc = self._block_process(block_id)
            fg_name = str((proc.get("foreground") or {}).get("name") or "").lower()
            if fg_name and fg_name not in SHELL_NAMES:
                saw_agent_proc = True
            elif saw_agent_proc and fg_name in SHELL_NAMES:
                return "exited"

            if saw_agent_proc:
                cap = _run([self.bin, "capture", "-b", block_id, "--trim", "--unwrap"], check=False).stdout
                if TRUST_DIALOG_RE.search(cap):
                    return "blocked"
                if self._block_bracketed_paste(block_id):
                    return "ready"
                if cap.strip():
                    if cap == stable_screen:
                        if stable_since is not None and (time.monotonic() - stable_since) >= 1.5:
                            return "ready"
                    else:
                        stable_screen = cap
                        stable_since = time.monotonic()

            time.sleep(min(0.25, max(0.05, self.send_delay_s)))

        return "ready"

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
    ) -> dict[str, Any]:
        session_id = workspace_id or self.env.get("REX_BLOCK", "")
        win_cmd = [
            self.bin, "window", "new",
            *(["-s", session_id] if session_id else []),
            label,
            "-c", cwd,
            "--focus=false",
            "--json",
        ]
        launch_line = shlex.join(["env", "DISABLE_AUTO_UPDATE=true", runner_binary(runner), *runner_args])
        planned = [
            win_cmd,
            [self.bin, "send", "-b", "<block-id>", launch_line],
            [self.bin, "send-key", "-b", "<block-id>", "enter"],
        ]
        if first_prompt:
            planned.append([self.bin, "send", "-b", "<block-id>", first_prompt])
            planned.append([self.bin, "send-key", "-b", "<block-id>", "enter"])
        if prompt:
            planned.append([self.bin, "send", "-b", "<block-id>", prompt])
            planned.append([self.bin, "send-key", "-b", "<block-id>", "enter"])

        if dry_run:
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

        created = _parse_json(_run(win_cmd).stdout, "rex window new")
        window_id = str(created.get("window_id") or "")
        block_ids = created.get("block_ids") or []
        if not window_id or not block_ids:
            raise BstackError(f"Failed to parse window_id/block_ids from rex window new: {created}")
        block_id = str(block_ids[0])
        _run([self.bin, "block", "rename", block_id, name], check=False)

        # Wait briefly for interactive shell prompt before launching runner
        if self.send_delay_s > 0:
            time.sleep(min(0.4, self.send_delay_s * 3))
        self._send_line(block_id, launch_line)

        ready_state = self._wait_for_startup(block_id)
        if ready_state == "blocked":
            return {
                "host": "rex",
                "status": "blocked",
                "workspace_id": session_id,
                "tab_id": window_id,
                "pane_id": block_id,
                "label": label,
                "name": name,
                "runner": runner,
                "note": "Runner paused on a trust/approval prompt; approve it directly in the Rex tab.",
            }

        if first_prompt:
            self.send(target=block_id, text=first_prompt, wait=True, timeout_ms=timeout_ms, workspace_id=session_id)

        final_status = "launched"
        if prompt:
            res = self.send(
                target=block_id,
                text=prompt,
                wait=wait,
                timeout_ms=timeout_ms,
                report_file=report_file,
                workspace_id=session_id,
            )
            final_status = "completed" if wait and res.get("status") == "settled" else "launched"

        return {
            "host": "rex",
            "status": final_status,
            "workspace_id": session_id,
            "tab_id": window_id,
            "pane_id": block_id,
            "label": label,
            "name": name,
            "runner": runner,
        }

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
        new_cmd = [self.bin, "new", ws_label, "-c", cwd, "--window", tab_label, "--json"]
        launch_line = shlex.join(["env", "DISABLE_AUTO_UPDATE=true", runner_binary(runner), *runner_args])
        skill_cmd = skill_invocation(runner, "bstack-control", role)
        planned = [
            new_cmd,
            [self.bin, "block", "rename", "<block-id>", name],
            [self.bin, "send", "-b", "<block-id>", launch_line],
            [self.bin, "send-key", "-b", "<block-id>", "enter"],
        ]
        if first_prompt:
            planned.append([self.bin, "send", "-b", "<block-id>", first_prompt])
            planned.append([self.bin, "send-key", "-b", "<block-id>", "enter"])
        planned.append([self.bin, "send", "-b", "<block-id>", skill_cmd])
        planned.append([self.bin, "send-key", "-b", "<block-id>", "enter"])

        if dry_run:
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
        _run([self.bin, "block", "rename", block_id, name], check=False)

        if self.send_delay_s > 0:
            time.sleep(min(0.4, self.send_delay_s * 3))
        self._send_line(block_id, launch_line)
        ready_state = self._wait_for_startup(block_id)
        if ready_state != "blocked":
            if first_prompt:
                self.send(target=block_id, text=first_prompt, wait=True, workspace_id=session_id)
            self._send_line(block_id, skill_cmd)

        return {
            "host": "rex",
            "status": "blocked" if ready_state == "blocked" else "launched",
            "workspace_id": session_id,
            "tab_id": window_id,
            "pane_id": block_id,
            "label": ws_label,
            "tab_label": tab_label,
            "name": name,
            "role": role,
        }

    def list_sessions(self, workspace_id: str = "", all_workspaces: bool = False) -> list[dict[str, str]]:
        self.ensure_available()
        sessions_to_inspect: list[tuple[str, str]] = []
        if all_workspaces:
            ls_data = _parse_json(_run([self.bin, "ls", "--json"]).stdout, "rex ls")
            for s in ls_data.get("sessions") or []:
                if isinstance(s, dict) and s.get("session_id"):
                    sessions_to_inspect.append((str(s["session_id"]), str(s.get("label") or "")))
        else:
            sessions_to_inspect.append((workspace_id or self.env.get("REX_BLOCK", ""), ""))

        items: list[dict[str, str]] = []
        for sid, _slabel in sessions_to_inspect:
            data = self._window_ls(sid)
            real_sid = str(data.get("session_id") or sid)
            for win in data.get("windows") or []:
                if not isinstance(win, dict):
                    continue
                win_id = str(win.get("window_id") or "")
                win_label = str(win.get("label") or "")
                block_id = str(win.get("focused_block_id") or "")
                if not block_id:
                    for layer in win.get("layers") or []:
                        blks = layer.get("blocks") or []
                        if blks and isinstance(blks[0], dict):
                            block_id = str(blks[0].get("block_id") or "")
                            break
                if not block_id:
                    continue

                ps = self._block_program_status(block_id)
                proc = self._block_process(block_id)
                fg = str((proc.get("foreground") or {}).get("name") or "")
                if ps:
                    state = str(ps.get("state") or "unknown")
                    app = str(ps.get("effective_app") or ps.get("app") or fg or "unknown")
                elif fg.lower() in SHELL_NAMES:
                    state = "shell"
                    app = fg
                else:
                    state = "running" if fg else "unknown"
                    app = fg or "unknown"

                items.append({
                    "name": win_label or block_id,
                    "label": win_label,
                    "runner": app,
                    "state": state,
                    "pane_id": block_id,
                    "tab_id": win_id,
                    "workspace_id": real_sid,
                })
        return items

    def send(
        self,
        *,
        target: str,
        text: str,
        wait: bool = False,
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
    ) -> dict[str, Any]:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        block_id = resolved["block_id"]
        session_id = resolved["session_id"]

        before_ps = self._block_program_status(block_id)
        before_updated = str(before_ps.get("updated_at") or "") if before_ps else ""

        self._send_line(block_id, text)
        if not wait:
            return {"host": "rex", "target": block_id, "status": "sent"}

        res = self._wait_block(
            block_id=block_id,
            session_id=session_id,
            until="settled",
            timeout_ms=timeout_ms,
            report_file=report_file,
            ignore_updated_at=before_updated,
        )
        return {"host": "rex", "target": block_id, "status": "settled", "state": res["state"]}

    def wait(
        self,
        *,
        target: str,
        until: str = "settled",
        timeout_ms: int | None = None,
        report_file: str = "",
        workspace_id: str = "",
    ) -> dict[str, Any]:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        return self._wait_block(
            block_id=resolved["block_id"],
            session_id=resolved["session_id"],
            until=until,
            timeout_ms=timeout_ms,
            report_file=report_file,
        )

    def _wait_block(
        self,
        *,
        block_id: str,
        session_id: str,
        until: str,
        timeout_ms: int | None = None,
        report_file: str = "",
        ignore_updated_at: str = "",
    ) -> dict[str, Any]:
        valid = ("settled", "working", "idle", "done", "blocked", "error", "working-then-settled")
        if until not in valid:
            raise BstackError(f"Unsupported --until state '{until}'")

        deadline = (time.monotonic() + timeout_ms / 1000.0) if timeout_ms is not None else None
        phase = "working" if until == "working-then-settled" else until

        # Check current snapshot first (except when waiting after a freshly sent prompt)
        if not ignore_updated_at:
            cur = self._block_program_status(block_id)
            if cur:
                cur_state = str(cur.get("state") or "")
                if phase == "working" and cur_state == "working":
                    if until == "working":
                        return {"host": "rex", "target": block_id, "state": "working"}
                    phase = "settled"
                elif phase == "settled" and cur_state in SETTLED_STATES and until != "working-then-settled":
                    return {"host": "rex", "target": block_id, "state": cur_state}
                elif phase == cur_state:
                    return {"host": "rex", "target": block_id, "state": cur_state}

        ev_cmd = [self.bin, "events", "-s", session_id or block_id, "--json"]
        proc = subprocess.Popen(
            ev_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1
        )
        report_path = Path(report_file) if report_file else None
        last_report_sig: tuple[int, int] | None = None
        report_stable_since: float | None = None
        saw_osc_status = False

        try:
            assert proc.stdout is not None
            fd = proc.stdout.fileno()
            while True:
                now = time.monotonic()
                if deadline is not None and now >= deadline:
                    raise BstackError(f"Timed out waiting for Rex block '{block_id}' ({until})")

                poll_s = 0.5
                if deadline is not None:
                    poll_s = min(poll_s, max(0.05, deadline - now))

                ready, _, _ = select.select([fd], [], [], poll_s)
                if ready:
                    line = proc.stdout.readline()
                    if line == "":
                        # Event stream ended; fall back to snapshot / report check
                        if report_path and report_path.is_file() and report_path.stat().st_size > 0:
                            return {"host": "rex", "target": block_id, "state": "done"}
                        cur = self._block_program_status(block_id)
                        if cur and str(cur.get("state") or "") in SETTLED_STATES:
                            return {"host": "rex", "target": block_id, "state": str(cur["state"])}
                        break

                    line = line.strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    inner = ((ev.get("payload") or {}).get("event") or {})
                    if inner.get("type") != "block_event":
                        continue
                    bpay = inner.get("payload") or {}
                    if bpay.get("block_id") != block_id:
                        continue

                    ev_name = bpay.get("name")
                    epay = bpay.get("payload") or {}

                    if ev_name == "program_status_changed":
                        rec = epay.get("record") or {}
                        st = str(rec.get("state") or "")
                        upd = str(rec.get("updated_at") or "")
                        if ignore_updated_at and upd == ignore_updated_at:
                            continue
                        saw_osc_status = True
                        if phase == "working":
                            if st == "working":
                                if until == "working":
                                    return {"host": "rex", "target": block_id, "state": "working"}
                                phase = "settled"
                        elif phase == "settled":
                            if st in SETTLED_STATES:
                                return {"host": "rex", "target": block_id, "state": st}
                        elif st == phase:
                            return {"host": "rex", "target": block_id, "state": st}

                    elif ev_name == "child_exited":
                        return {"host": "rex", "target": block_id, "state": "exited"}

                    elif ev_name == "process_changed":
                        fg = str((epay.get("foreground") or {}).get("name") or "").lower()
                        if fg in SHELL_NAMES and phase in ("settled", "done", "idle"):
                            return {"host": "rex", "target": block_id, "state": "exited"}

                # Fallback for runners without OSC 7501 when waiting on a report file
                if report_path and not saw_osc_status and phase in ("settled", "done"):
                    if report_path.is_file():
                        st_info = report_path.stat()
                        if st_info.st_size > 0:
                            sig = (st_info.st_size, st_info.st_mtime_ns)
                            if sig == last_report_sig:
                                if (
                                    report_stable_since is not None
                                    and (time.monotonic() - report_stable_since) >= self.report_settle_s
                                ):
                                    return {"host": "rex", "target": block_id, "state": "done"}
                            else:
                                last_report_sig = sig
                                report_stable_since = time.monotonic()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()

        raise BstackError(f"Rex event stream ended before block '{block_id}' reached '{until}'")

    def read(self, *, target: str, mode: str = "recent", lines: int = 40, workspace_id: str = "") -> str:
        del mode
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        out = _run([self.bin, "capture", "-b", resolved["block_id"], "--trim", "--unwrap"]).stdout
        all_lines = out.splitlines()
        if lines > 0 and len(all_lines) > lines:
            return "\n".join(all_lines[-lines:]) + "\n"
        return out

    def close(self, *, target: str, workspace_id: str = "") -> dict[str, str]:
        self.ensure_available()
        resolved = self._resolve_target(target, workspace_id)
        if resolved["window_id"]:
            _run([self.bin, "window", "close", resolved["window_id"]])
            return {"host": "rex", "closed": resolved["window_id"]}
        _run([self.bin, "block", "close", resolved["block_id"]])
        return {"host": "rex", "closed": resolved["block_id"]}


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


def format_list_table(items: list[dict[str, str]]) -> str:
    if not items:
        return "(no live sessions)"
    headers = ("NAME", "RUNNER", "STATE", "PANE", "TAB")
    rows = [
        (i["name"], i["runner"], i["state"], i["pane_id"], i["tab_id"])
        for i in items
    ]
    widths = [max(len(headers[c]), *(len(r[c]) for r in rows)) for c in range(len(headers))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
    lines.extend(fmt.format(*r) for r in rows)
    return "\n".join(lines)
