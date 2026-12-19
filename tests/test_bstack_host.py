"""Concise unit tests for scripts/_bstack_lib.py and scripts/bstack-host."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOST_SCRIPT = REPO_ROOT / "scripts" / "bstack-host"
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import _bstack_lib as lib  # noqa: E402


def make_mock_rex(
    path: Path,
    log_file: Path,
    *,
    emit_osc: bool = True,
    write_report: Path | None = None,
    stay_open: bool = False,
    always_working: bool = False,
    capture_text: str = "line1\nline2\nready prompt",
    last_exit: int | None = None,
    existing_windows: list[dict] | None = None,
    block_program_status: dict[str, list[dict] | None] | None = None,
    block_processes: dict[str, dict] | None = None,
    block_captures: dict[str, str] | None = None,
) -> Path:
    wins = existing_windows if existing_windows is not None else [
        {
            "window_id": "window:w2",
            "label": "work:worker",
            "focused_block_id": "block:b2",
            "layers": [{"blocks": [{"block_id": "block:b2", "label": "work-worker"}]}],
        }
    ]
    per_block_status = block_program_status or {}
    per_block_proc = block_processes or {}
    per_block_cap = block_captures or {}
    script = f"""#!/usr/bin/env python3
import json, re, sys, time
from pathlib import Path

log_file = Path({str(log_file)!r})
created_file = Path(str(log_file) + ".created.json")
args = sys.argv[1:]
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

def _flag_val(flag: str) -> str:
    return args[args.index(flag) + 1] if flag in args and args.index(flag) + 1 < len(args) else ""

def _write_report_file(report_str: str) -> None:
    rp = Path(report_str)
    prompt_p = rp.parent / "prompt.md"
    run_id = ""
    if prompt_p.is_file():
        m = re.search(r"Review run ID:\\s*`([^`]+)`", prompt_p.read_text(encoding="utf-8", errors="replace"))
        if m:
            run_id = m.group(1)
    if run_id:
        rp.write_text(
            "## Blockers\\n\\nNone.\\n\\n## Suggestions & Alternatives\\n\\nNone.\\n\\n"
            f"## Review Metadata\\n- review_run_id: {{run_id}}\\n- review_status: complete\\n"
            "- covered_scope: all changed files\\n- uncovered_scope: none\\n",
            encoding="utf-8",
        )
    else:
        rp.write_text("## Blockers\\n\\nNone.\\n", encoding="utf-8")

if args[:2] == ["whoami", "--json"]:
    print(json.dumps({{
        "session_id": "session:s1",
        "window_id": "window:w1",
        "block_id": "block:b0",
        "session_label": "demo",
    }}))
    sys.exit(0)

if args[:2] == ["window", "new"]:
    # Record newly created window so subsequent window ls / close sees block:b2 -> window:w2
    win_label = ""
    i = 2
    while i < len(args):
        if args[i] in ("-s", "-c"):
            i += 2
            continue
        if args[i] == "--":
            break
        if not args[i].startswith("-"):
            win_label = args[i]
            break
        i += 1
    created = [{{"window_id": "window:w2", "label": win_label or "rev:mock", "focused_block_id": "block:b2", "layers": [{{"blocks": [{{"block_id": "block:b2", "label": ""}}]}}]}}]
    created_file.write_text(json.dumps(created), encoding="utf-8")
    print(json.dumps({{"window_id": "window:w2", "block_ids": ["block:b2"]}}))
    sys.exit(0)

if args[:2] == ["window", "ls"]:
    all_wins = list({wins!r})
    if created_file.is_file():
        existing_ids = {{w.get("window_id") for w in all_wins if isinstance(w, dict)}}
        for cw in json.loads(created_file.read_text(encoding="utf-8")):
            if cw.get("window_id") not in existing_ids:
                all_wins.append(cw)
    print(json.dumps({{"session_id": "session:s1", "windows": all_wins}}))
    sys.exit(0)

if args[:2] == ["block", "rename"]:
    if created_file.is_file() and len(args) >= 2:
        new_lbl = args[-1]
        bid_arg = args[-2]
        cw_list = json.loads(created_file.read_text(encoding="utf-8"))
        for cw in cw_list:
            for ly in cw.get("layers") or []:
                for blk in ly.get("blocks") or []:
                    if blk.get("block_id") == bid_arg:
                        blk["label"] = new_lbl
        created_file.write_text(json.dumps(cw_list), encoding="utf-8")
    sys.exit(0)

if args[:2] == ["block", "call"]:
    method = args[-1]
    bid = _flag_val("-b")
    per_status = {per_block_status!r}
    per_proc = {per_block_proc!r}
    if method == "program_status":
        if bid in per_status:
            if per_status[bid] is None:
                sys.exit(1)
            print(json.dumps({{"records": per_status[bid]}}))
        elif {emit_osc!r}:
            print(json.dumps({{"records": [{{"state": "idle", "app": "antigravity", "updated_at": "t0"}}]}}))
        else:
            print(json.dumps({{"records": []}}))
    elif method == "process":
        if bid in per_proc:
            print(json.dumps(per_proc[bid]))
        else:
            print(json.dumps({{"last_exit": {last_exit!r}, "foreground": {{"name": "agy", "pid": 123}}}}))
    elif method == "modes":
        print(json.dumps({{"modes": [{{"name": "bracketed_paste", "set": True}}]}}))
    sys.exit(0)

if args[:1] == ["capture"]:
    bid = _flag_val("-b")
    per_cap = {per_block_cap!r}
    print(per_cap.get(bid, {capture_text!r}))
    sys.exit(0)

if args[:1] in (["send"], ["send-key"]):
    sys.exit(0)

if args[:1] == ["events"]:
    report = {str(write_report) if write_report else None!r}
    if {always_working!r}:
        for i in range(10):
            sys.stdout.write(json.dumps({{
                "type": "session_event",
                "payload": {{
                    "session_id": "session:s1",
                    "event": {{
                        "type": "block_event",
                        "payload": {{
                            "block_id": "block:b2",
                            "creator_name": "com.superlogical.terminal",
                            "name": "program_status_changed",
                            "payload": {{"id": "", "record": {{"state": "working", "updated_at": f"w{{i}}"}}}},
                        }},
                    }},
                }},
            }}) + "\\n")
            sys.stdout.flush()
            time.sleep(0.1)
        sys.exit(0)
    if {emit_osc!r}:
        if report:
            _write_report_file(report)
        # Write both working and done in a single burst without closing (proves B1 fix)
        burst = ""
        for st, ts in [("working", "t1"), ("done", "t2")]:
            burst += json.dumps({{
                "type": "session_event",
                "payload": {{
                    "session_id": "session:s1",
                    "event": {{
                        "type": "block_event",
                        "payload": {{
                            "block_id": "block:b2",
                            "creator_name": "com.superlogical.terminal",
                            "name": "program_status_changed",
                            "payload": {{"id": "", "record": {{"state": st, "updated_at": ts}}}},
                        }},
                    }},
                }},
            }}) + "\\n"
        sys.stdout.write(burst)
        sys.stdout.flush()
        if {stay_open!r}:
            time.sleep(5)
    else:
        if report:
            _write_report_file(report)
        time.sleep(0.4)
    sys.exit(0)

if args[:2] == ["window", "close"]:
    sys.exit(0)

sys.stderr.write(f"unexpected mock rex args: {{args}}\\n")
sys.exit(9)
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class TestBstackHost(unittest.TestCase):
    def run_host(self, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        clean = {
            k: v for k, v in os.environ.items()
            if k not in ("HERDR_ENV", "HERDR_WORKSPACE_ID", "REX_BLOCK", "BSTACK_HOST")
        }
        clean.update(env)
        return subprocess.run([str(HOST_SCRIPT), *args], capture_output=True, text=True, env=clean, check=False)

    def test_detect_herdr_rex_and_none(self) -> None:
        r_none = self.run_host(["detect"], {})
        self.assertEqual(r_none.returncode, 1)
        self.assertIn("host=none", r_none.stdout)

        r_herdr = self.run_host(["detect"], {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1"})
        self.assertEqual(r_herdr.returncode, 0, r_herdr.stderr)
        self.assertIn("host=herdr", r_herdr.stdout)
        self.assertIn("workspace_id=w1", r_herdr.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            mock_rex = make_mock_rex(Path(tmp) / "mock-rex", Path(tmp) / "rex.log")
            r_rex = self.run_host(["detect"], {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)})
            self.assertEqual(r_rex.returncode, 0, r_rex.stderr)
            self.assertIn("host=rex", r_rex.stdout)
            self.assertIn("workspace_id=session:s1", r_rex.stdout)

    def test_rex_spawn_burst_wait_list_read_close_and_dash_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            # stay_open=True with empty existing_windows proves B1 burst + duplicate check
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex", log_file, emit_osc=True, stay_open=True, existing_windows=[]
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
                "BSTACK_REX_PASTE_SETTLE_SEC": "0",
            }

            sp = self.run_host(
                [
                    "spawn",
                    "--type", "work",
                    "--cwd", str(tmp_path),
                    "--label", "worker",
                    "--runner", "codex",
                    "--model", "gpt-6.3-astra",
                    "--effort", "xhigh",
                    "--prompt", "- fix the bug",
                    "--wait",
                    "--timeout", "3000",
                ],
                env,
            )
            self.assertEqual(sp.returncode, 0, sp.stdout + sp.stderr)
            self.assertIn("host=rex", sp.stdout)
            self.assertIn("label=work:worker", sp.stdout)
            self.assertIn("name=work-worker", sp.stdout)
            self.assertIn("status=completed", sp.stdout)
            calls = log_file.read_text(encoding="utf-8")
            self.assertIn("DISABLE_AUTO_UPDATE=true", calls)
            self.assertIn("--interactive", calls)
            self.assertIn("--keep-open", calls)
            self.assertIn('"--", "- fix the bug"', calls)
            self.assertIn('"rename", "-s", "block:b0", "block:b2", "work-worker"', calls)

            # Now test list/read/close with the created window present
            mock_rex_after = make_mock_rex(tmp_path / "mock-rex2", tmp_path / "rex2.log", emit_osc=True)
            env2 = {**env, "REX_BIN": str(mock_rex_after)}
            ls = self.run_host(["list"], env2)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            self.assertIn("work-worker", ls.stdout)
            self.assertIn("work:worker", ls.stdout)

            rd = self.run_host(["read", "work-worker", "--lines", "2"], env2)
            self.assertEqual(rd.returncode, 0, rd.stderr)
            self.assertIn("ready prompt", rd.stdout)

            cl = self.run_host(["close", "work-worker"], env2)
            self.assertEqual(cl.returncode, 0, cl.stderr)
            self.assertIn("closed=window:w2", cl.stdout)

    def test_rex_startup_detects_claude_add_dir_trust_dialog_and_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            trust_screen = (
                "Adding a new directory:\n/private/tmp/bstack-review.abc\n"
                "Is this a directory you created or one you trust?\nYes, add it\n"
            )
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                emit_osc=False,
                capture_text=trust_screen,
                existing_windows=[],
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
                "BSTACK_REX_PASTE_SETTLE_SEC": "0",
            }
            sp = self.run_host(
                [
                    "spawn",
                    "--type", "rev",
                    "--cwd", str(tmp_path),
                    "--label", "opus:demo",
                    "--runner", "claude",
                    "--model", "opus",
                    "--effort", "xhigh",
                    "--prompt", "Read prompt.md",
                ],
                env,
            )
            self.assertEqual(sp.returncode, 2, sp.stdout + sp.stderr)
            self.assertIn("status=blocked", sp.stdout)
            # Must NEVER send keys or prompt into the trust dialog
            calls = log_file.read_text(encoding="utf-8")
            self.assertNotIn('"send"', calls)
            self.assertNotIn('"send-key"', calls)

    def test_rex_send_ignores_old_dialog_in_scrollback_and_rejects_split_window_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 30 normal lines after an old "Yes, proceed" in scrollback
            scrollback = "Yes, proceed\n" + "\n".join(f"normal output {i}" for i in range(30))
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex", log_file, emit_osc=False, capture_text=scrollback
            )
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_REX_SEND_DELAY": "0"}
            res = self.run_host(["send", "work-worker", "Check status."], env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("status=sent", res.stdout)

            # Two-pane split window must refuse bare window label targeting
            split_wins = [{
                "window_id": "window:w2",
                "label": "work:split",
                "focused_block_id": "block:b3",
                "layers": [{"blocks": [
                    {"block_id": "block:b2", "label": "work-split"},
                    {"block_id": "block:b3", "label": "shell"},
                ]}],
            }]
            mock_split = make_mock_rex(
                tmp_path / "mock-split", tmp_path / "split.log", existing_windows=split_wins
            )
            res_split = self.run_host(["send", "work:split", "hi"], {**env, "REX_BIN": str(mock_split)})
            self.assertEqual(res_split.returncode, 1)
            self.assertIn("multiple split panes", res_split.stderr)

    def test_rex_startup_fails_closed_on_immediate_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex", log_file, emit_osc=False, last_exit=127, existing_windows=[]
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
            }
            sp = self.run_host(
                [
                    "spawn",
                    "--type", "work",
                    "--cwd", str(tmp_path),
                    "--label", "broken",
                    "--runner", "agy",
                    "--model", "gemini-4-neon",
                    "--effort", "high",
                    "--prompt", "Read brief.md",
                ],
                env,
            )
            self.assertEqual(sp.returncode, 1)
            self.assertIn("exited", sp.stderr)
            self.assertNotIn('"send"', log_file.read_text(encoding="utf-8"))

    def test_rex_report_file_fallback_without_osc_7501(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            report = tmp_path / "report.md"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex", tmp_path / "rex.log", emit_osc=False, write_report=report
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
                "BSTACK_REPORT_SETTLE_SEC": "0.05",
            }
            res = self.run_host(
                ["wait", "work-worker", "--until", "settled", "--report-file", str(report), "--timeout", "3000"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("state=done", res.stdout)

    def test_rex_report_file_does_not_end_wait_while_agent_still_working(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            report = tmp_path / "report.md"
            report.write_text("partial draft\n", encoding="utf-8")
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex", tmp_path / "rex.log", emit_osc=True, always_working=True
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
                "BSTACK_REPORT_SETTLE_SEC": "0.05",
            }
            res = self.run_host(
                ["wait", "work-worker", "--until", "working-then-settled", "--report-file", str(report), "--timeout", "400"],
                env,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Timed out", res.stderr)

    def test_rex_send_refuses_blocked_approval_dialog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                emit_osc=False,
                capture_text="Approve command?\n> Yes, proceed\n  Yes, just this once\n",
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
            }
            res = self.run_host(["send", "work-worker", "Continue the task."], env)
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("status=blocked", res.stdout)
            calls = log_file.read_text(encoding="utf-8")
            self.assertNotIn('"send"', calls)
            self.assertNotIn('"send-key"', calls)

    def test_rex_send_ignores_old_dialog_in_scrollback_and_rejects_split_window_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 30 normal lines after an old "Yes, proceed" in scrollback
            scrollback = "Yes, proceed\n" + "\n".join(f"normal output {i}" for i in range(30))
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex", log_file, emit_osc=False, capture_text=scrollback
            )
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_REX_SEND_DELAY": "0"}
            res = self.run_host(["send", "work-worker", "Check status."], env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("status=sent", res.stdout)

            # Two-pane split window must refuse bare window label targeting
            split_wins = [{
                "window_id": "window:w2",
                "label": "work:split",
                "focused_block_id": "block:b3",
                "layers": [{"blocks": [
                    {"block_id": "block:b2", "label": "work-split"},
                    {"block_id": "block:b3", "label": "shell"},
                ]}],
            }]
            mock_split = make_mock_rex(
                tmp_path / "mock-split", tmp_path / "split.log", existing_windows=split_wins
            )
            res_split = self.run_host(["send", "work:split", "hi"], {**env, "REX_BIN": str(mock_split)})
            self.assertEqual(res_split.returncode, 1)
            self.assertIn("multiple split panes", res_split.stderr)

    def test_rex_list_hides_companion_shell_panes_by_default_and_shows_with_all_panes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wins = [
                {
                    "window_id": "window:w2",
                    "label": "work:foo",
                    "focused_block_id": "block:b3",
                    "layers": [{"blocks": [
                        {"block_id": "block:b2", "label": "work-foo"},
                        {"block_id": "block:b3", "label": "shell"},
                        {"block_id": "block:b4", "label": ""},
                    ]}],
                },
            ]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                tmp_path / "rex.log",
                existing_windows=wins,
                block_program_status={
                    "block:b2": [{"state": "idle", "app": "codex", "updated_at": "t0"}],
                    "block:b3": [],
                    "block:b4": [],
                },
                block_processes={
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 100}},
                    "block:b3": {"last_exit": None, "foreground": {"name": "lazygit", "pid": 101}},
                    "block:b4": {"last_exit": None, "foreground": {"name": "zsh", "pid": 102}},
                },
            )
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}

            # Default list hides unnamed/"shell" companion panes without OSC program_status
            ls_default = self.run_host(["list", "--json"], env)
            self.assertEqual(ls_default.returncode, 0, ls_default.stderr)
            items = json.loads(ls_default.stdout)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["name"], "work-foo")
            self.assertEqual(items[0]["label"], "work:foo")
            self.assertEqual(items[0]["pane_id"], "block:b2")

            # --all-panes shows companion panes with NAME="shell" (never falling back to win_label)
            ls_all = self.run_host(["list", "--all-panes", "--json"], env)
            self.assertEqual(ls_all.returncode, 0, ls_all.stderr)
            all_items = json.loads(ls_all.stdout)
            self.assertEqual(len(all_items), 3)
            by_pane = {i["pane_id"]: i for i in all_items}
            self.assertEqual(by_pane["block:b2"]["name"], "work-foo")
            self.assertEqual(by_pane["block:b3"]["name"], "shell")
            self.assertEqual(by_pane["block:b3"]["label"], "work:foo")
            self.assertEqual(by_pane["block:b3"]["runner"], "lazygit")
            self.assertEqual(by_pane["block:b4"]["name"], "shell")
            self.assertEqual(by_pane["block:b4"]["label"], "work:foo")
            self.assertEqual(by_pane["block:b4"]["runner"], "zsh")

    def test_rex_list_keeps_split_pane_with_osc_status_and_preserves_single_or_unnamed_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wins = [
                {
                    "window_id": "window:w2",
                    "label": "work:foo",
                    "focused_block_id": "block:b3",
                    "layers": [{"blocks": [
                        {"block_id": "block:b2", "label": "work-foo"},
                        {"block_id": "block:b3", "label": "shell"},
                        {"block_id": "block:b4", "label": "shell"},
                    ]}],
                },
                {
                    "window_id": "window:w3",
                    "label": "scratch",
                    "focused_block_id": "block:b5",
                    "layers": [{"blocks": [
                        {"block_id": "block:b5", "label": "shell"},
                    ]}],
                },
                {
                    "window_id": "window:w4",
                    "label": "",
                    "focused_block_id": "block:b6",
                    "layers": [{"blocks": [
                        {"block_id": "block:b6", "label": ""},
                    ]}],
                },
                {
                    "window_id": "window:w5",
                    "label": "two-shells",
                    "focused_block_id": "block:b7",
                    "layers": [{"blocks": [
                        {"block_id": "block:b7", "label": "shell"},
                        {"block_id": "block:b8", "label": ""},
                    ]}],
                },
            ]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                tmp_path / "rex.log",
                existing_windows=wins,
                block_program_status={
                    "block:b2": [{"state": "idle", "app": "codex", "updated_at": "t0"}],
                    "block:b3": [{"state": "working", "app": "claude", "updated_at": "t1"}],
                    "block:b4": [],
                    "block:b5": [],
                    "block:b6": [],
                    "block:b7": [],
                    "block:b8": [],
                },
                block_processes={
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 100}},
                    "block:b3": {"last_exit": None, "foreground": {"name": "claude", "pid": 101}},
                    "block:b4": {"last_exit": None, "foreground": {"name": "lazygit", "pid": 102}},
                    "block:b5": {"last_exit": None, "foreground": {"name": "zsh", "pid": 103}},
                    "block:b6": {"last_exit": None, "foreground": {"name": "zsh", "pid": 104}},
                    "block:b7": {"last_exit": None, "foreground": {"name": "zsh", "pid": 105}},
                    "block:b8": {"last_exit": None, "foreground": {"name": "htop", "pid": 106}},
                },
            )
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}

            ls = self.run_host(["list", "--json"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            items = json.loads(ls.stdout)
            by_pane = {i["pane_id"]: i for i in items}

            # Named agent pane and OSC-reporting split agent pane stay visible; lazygit companion is hidden
            self.assertIn("block:b2", by_pane)
            self.assertEqual(by_pane["block:b2"]["name"], "work-foo")
            self.assertIn("block:b3", by_pane)
            self.assertEqual(by_pane["block:b3"]["name"], "shell")
            self.assertEqual(by_pane["block:b3"]["runner"], "claude")
            self.assertEqual(by_pane["block:b3"]["state"], "working")
            self.assertNotIn("block:b4", by_pane)

            # Single-pane unnamed windows preserve win_label / block_id fallback
            self.assertEqual(by_pane["block:b5"]["name"], "scratch")
            self.assertEqual(by_pane["block:b6"]["name"], "block:b6")

            # Multi-pane window with no named panes stays visible, using "shell" (not win_label)
            self.assertEqual(by_pane["block:b7"]["name"], "shell")
            self.assertEqual(by_pane["block:b8"]["name"], "shell")

    def test_rex_read_send_wait_close_target_named_pane_with_companion_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            split_wins = [{
                "window_id": "window:w2",
                "label": "work:foo",
                "focused_block_id": "block:b3",
                "layers": [{"blocks": [
                    {"block_id": "block:b2", "label": "work-foo"},
                    {"block_id": "block:b3", "label": "shell"},
                ]}],
            }]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                emit_osc=True,
                existing_windows=split_wins,
                block_program_status={
                    "block:b2": [{"state": "idle", "app": "codex", "updated_at": "t0"}],
                    "block:b3": [],
                },
                block_processes={
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 100}},
                    "block:b3": {"last_exit": None, "foreground": {"name": "lazygit", "pid": 101}},
                },
                block_captures={
                    "block:b2": "agent output line\nready",
                    "block:b3": "lazygit status pane",
                },
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
            }

            # Named agent pane works cleanly for read, send, wait, and close
            rd = self.run_host(["read", "work-foo", "--lines", "10"], env)
            self.assertEqual(rd.returncode, 0, rd.stderr)
            self.assertIn("agent output line", rd.stdout)
            self.assertNotIn("lazygit", rd.stdout)

            sd = self.run_host(["send", "work-foo", "Continue."], env)
            self.assertEqual(sd.returncode, 0, sd.stdout + sd.stderr)
            self.assertIn("target=block:b2", sd.stdout)
            self.assertIn("status=sent", sd.stdout)
            logged = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]
            send_calls = [c for c in logged if c[:1] == ["send"]]
            key_calls = [c for c in logged if c[:1] == ["send-key"]]
            self.assertEqual(len(send_calls), 1)
            self.assertEqual(len(key_calls), 1)
            self.assertEqual(send_calls[0][send_calls[0].index("-b") + 1], "block:b2")
            self.assertEqual(key_calls[0][key_calls[0].index("-b") + 1], "block:b2")

            wt = self.run_host(["wait", "work-foo", "--until", "working-then-settled", "--timeout", "3000"], env)
            self.assertEqual(wt.returncode, 0, wt.stdout + wt.stderr)
            self.assertIn("target=block:b2", wt.stdout)
            self.assertIn("state=done", wt.stdout)

            # Bare window label still fails closed across read/send/wait
            for cmd in (
                ["read", "work:foo"],
                ["send", "work:foo", "hi"],
                ["wait", "work:foo", "--until", "settled", "--timeout", "1000"],
            ):
                res = self.run_host(cmd, env)
                self.assertEqual(res.returncode, 1, f"expected fail-closed for {cmd}")
                self.assertIn("multiple split panes", res.stderr)

            cl = self.run_host(["close", "work-foo"], env)
            self.assertEqual(cl.returncode, 0, cl.stderr)
            self.assertIn("closed=window:w2", cl.stdout)

    def test_rex_resolve_target_rejects_ambiguous_shell_across_empty_and_hidden_panes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            wins = [{
                "window_id": "window:w2",
                "label": "work:foo",
                "focused_block_id": "block:b4",
                "layers": [{"blocks": [
                    {"block_id": "block:b2", "label": "work-foo"},
                    {"block_id": "block:b3", "label": ""},
                    {"block_id": "block:b4", "label": "shell"},
                ]}],
            }]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                existing_windows=wins,
                block_program_status={
                    "block:b2": [{"state": "idle", "app": "codex", "updated_at": "t0"}],
                    "block:b3": [{"state": "working", "app": "claude", "updated_at": "t1"}],
                    "block:b4": [],
                },
                block_processes={
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 100}},
                    "block:b3": {"last_exit": None, "foreground": {"name": "claude", "pid": 101}},
                    "block:b4": {"last_exit": None, "foreground": {"name": "zsh", "pid": 102}},
                },
                block_captures={
                    "block:b2": "codex pane",
                    "block:b3": "claude agent output",
                    "block:b4": "hidden zsh prompt",
                },
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
            }

            # Default list displays block:b3 as NAME=shell while hiding block:b4
            ls = self.run_host(["list", "--json"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            items = json.loads(ls.stdout)
            self.assertEqual({i["pane_id"]: i["name"] for i in items}, {"block:b2": "work-foo", "block:b3": "shell"})

            # Targeting "shell" must fail closed as ambiguous across both block:b3 and hidden block:b4
            rd_amb = self.run_host(["read", "shell"], env)
            self.assertEqual(rd_amb.returncode, 1)
            self.assertIn("Ambiguous Rex target 'shell'", rd_amb.stderr)
            self.assertIn("block:b3", rd_amb.stderr)
            self.assertIn("block:b4", rd_amb.stderr)

            sd_amb = self.run_host(["send", "shell", "Continue."], env)
            self.assertEqual(sd_amb.returncode, 1)
            self.assertIn("Ambiguous Rex target 'shell'", sd_amb.stderr)
            logged_before = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]
            self.assertFalse(any(c[:1] in (["send"], ["send-key"]) for c in logged_before))

            # Targeting the full block ID reaches the visible Claude pane cleanly
            rd_ok = self.run_host(["read", "block:b3"], env)
            self.assertEqual(rd_ok.returncode, 0, rd_ok.stderr)
            self.assertIn("claude agent output", rd_ok.stdout)

            sd_ok = self.run_host(["send", "block:b3", "Continue."], env)
            self.assertEqual(sd_ok.returncode, 0, sd_ok.stdout + sd_ok.stderr)
            logged_after = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]
            send_calls = [c for c in logged_after if c[:1] == ["send"]]
            key_calls = [c for c in logged_after if c[:1] == ["send-key"]]
            self.assertEqual(len(send_calls), 1)
            self.assertEqual(len(key_calls), 1)
            self.assertEqual(send_calls[0][send_calls[0].index("-b") + 1], "block:b3")
            self.assertEqual(key_calls[0][key_calls[0].index("-b") + 1], "block:b3")

    def test_rex_resolve_target_rejects_bare_shell_when_split_tab_is_named_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            wins = [{
                "window_id": "window:w2",
                "label": "shell",
                "focused_block_id": "block:b2",
                "layers": [{"blocks": [
                    {"block_id": "block:b2", "label": "work-foo"},
                    {"block_id": "block:b3", "label": ""},
                ]}],
            }]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                existing_windows=wins,
                block_program_status={
                    "block:b2": [{"state": "idle", "app": "codex", "updated_at": "t0"}],
                    "block:b3": [],
                },
                block_processes={
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 100}},
                    "block:b3": {"last_exit": None, "foreground": {"name": "zsh", "pid": 101}},
                },
                block_captures={
                    "block:b2": "work-foo output",
                    "block:b3": "hidden zsh output",
                },
            )
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
            }

            ls = self.run_host(["list", "--json"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            self.assertEqual([i["pane_id"] for i in json.loads(ls.stdout)], ["block:b2"])

            # Bare "shell" matches the split tab label and generic alias -> must fail closed
            rd_tab = self.run_host(["read", "shell"], env)
            self.assertEqual(rd_tab.returncode, 1)
            self.assertIn("multiple split panes", rd_tab.stderr)

            sd_tab = self.run_host(["send", "shell", "Review marker"], env)
            self.assertEqual(sd_tab.returncode, 1)
            self.assertIn("multiple split panes", sd_tab.stderr)
            logged_before = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]
            self.assertFalse(any(c[:1] in (["send"], ["send-key"]) for c in logged_before))

            # Explicit agent name and full block ID continue to work cleanly
            rd_agent = self.run_host(["read", "work-foo"], env)
            self.assertEqual(rd_agent.returncode, 0, rd_agent.stderr)
            self.assertIn("work-foo output", rd_agent.stdout)

            rd_id = self.run_host(["read", "block:b3"], env)
            self.assertEqual(rd_id.returncode, 0, rd_id.stderr)
            self.assertIn("hidden zsh output", rd_id.stdout)

    def test_rex_list_retains_companion_pane_when_program_status_lookup_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wins = [{
                "window_id": "window:w2",
                "label": "work:foo",
                "focused_block_id": "block:b2",
                "layers": [{"blocks": [
                    {"block_id": "block:b2", "label": "work-foo"},
                    {"block_id": "block:b3", "label": "shell"},
                    {"block_id": "block:b4", "label": "shell"},
                    {"block_id": "block:b5", "label": "shell"},
                ]}],
            }]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                tmp_path / "rex.log",
                existing_windows=wins,
                block_program_status={
                    "block:b2": [{"state": "idle", "app": "codex", "updated_at": "t0"}],
                    "block:b3": None,  # lookup fails (non-zero exit)
                    "block:b4": [],    # confirmed empty records
                    "block:b5": [None, {"state": "working"}],  # malformed first record
                },
                block_processes={
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 100}},
                    "block:b3": {"last_exit": None, "foreground": {"name": "claude", "pid": 101}},
                    "block:b4": {"last_exit": None, "foreground": {"name": "lazygit", "pid": 102}},
                    "block:b5": {"last_exit": None, "foreground": {"name": "claude", "pid": 103}},
                },
            )
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}

            ls = self.run_host(["list", "--json"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            by_pane = {i["pane_id"]: i for i in json.loads(ls.stdout)}
            self.assertIn("block:b2", by_pane)
            self.assertIn("block:b3", by_pane)
            self.assertEqual(by_pane["block:b3"]["name"], "shell")
            self.assertEqual(by_pane["block:b3"]["runner"], "claude")
            self.assertNotIn("block:b4", by_pane)
            self.assertIn("block:b5", by_pane)
            self.assertEqual(by_pane["block:b5"]["name"], "shell")
            self.assertEqual(by_pane["block:b5"]["runner"], "claude")

    def test_herdr_list_accepts_all_panes_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mock_herdr = Path(tmp) / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "if sys.argv[1:3] == ['agent', 'list']:\n"
                "    print(json.dumps({'result': {'agents': [{'name': 'work-a', 'tab_label': 'work:a', "
                "'kind': 'codex', 'agent_status': 'idle', 'pane_id': 'w1:t1:p1', 'tab_id': 'w1:t1', "
                "'workspace_id': 'w1'}]}}))\n"
                "    sys.exit(0)\n"
                "sys.exit(9)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr)}
            res = self.run_host(["list", "--all-panes", "--json"], env)
            self.assertEqual(res.returncode, 0, res.stderr)
            items = json.loads(res.stdout)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["name"], "work-a")
            self.assertEqual(items[0]["host"], "herdr")

    def test_rex_wait_settle_debounce_resets_on_reworking_and_immediate_on_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_rex = tmp_path / "mock-rex"
            # Event sequence: working -> idle (t=0.05) -> working (t=0.15) -> blocked (t=0.25)
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                "'label': 'work:foo', 'focused_block_id': 'block:b2', "
                "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': [{'state': 'idle', 'app': 'claude', 'updated_at': 't0'}]}))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['events']:\n"
                "    def emit(st, upd):\n"
                "        sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {"
                "'type': 'block_event', 'payload': {'block_id': 'block:b2', 'name': 'program_status_changed', "
                "'payload': {'record': {'state': st, 'updated_at': upd}}}}}}) + '\\n')\n"
                "        sys.stdout.flush()\n"
                "    emit('working', 't1')\n"
                "    time.sleep(0.05)\n"
                "    emit('idle', 't2')\n"
                "    time.sleep(0.10)\n"
                "    emit('working', 't3')\n"
                "    time.sleep(0.10)\n"
                "    emit('blocked', 't4')\n"
                "    time.sleep(2.0)\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}
            res = self.run_host(
                ["wait", "work-foo", "--until", "working-then-settled", "--settle-debounce", "0.4", "--timeout", "3000", "--json"],
                env,
            )
            # First idle was cancelled by t3 working; t4 blocked returned immediately with exit code 2
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertEqual(json.loads(res.stdout)["state"], "blocked")

            # Reject non-finite debounce (N1)
            bad = self.run_host(["wait", "work-foo", "--settle-debounce", "inf"], env)
            self.assertNotEqual(bad.returncode, 0)

    def test_herdr_wait_settle_debounce_reloops_on_reworking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_file = tmp_path / "calls.txt"
            mock_herdr = tmp_path / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                f"import json, sys\nfrom pathlib import Path\n"
                f"sf = Path({str(state_file)!r})\n"
                "calls = sf.read_text().splitlines() if sf.exists() else []\n"
                "args = sys.argv[1:]\n"
                "calls.append(' '.join(args))\n"
                "sf.write_text('\\n'.join(calls) + '\\n')\n"
                "if args[:2] == ['agent', 'wait']:\n"
                "    if '--until' in args and 'working' in args and '--timeout' in args:\n"
                "        # First debounce sees agent resume working (rc=0); second debounce times out (rc=1)\n"
                "        deb_cnt = sum(1 for c in calls if '--timeout' in c and '--until working' in c)\n"
                "        if deb_cnt == 1:\n"
                "            print(json.dumps({'result': {'agent': {'agent_status': 'working'}}}))\n"
                "            sys.exit(0)\n"
                "        sys.stderr.write('wait timed out\\n')\n"
                "        sys.exit(1)\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr)}
            res = self.run_host(
                ["wait", "work-a", "--until", "working-then-settled", "--settle-debounce", "0.2", "--json"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual(json.loads(res.stdout)["state"], "idle")
            logged = state_file.read_text().splitlines()
            deb_waits = [c for c in logged if "--until working --until blocked --timeout" in c]
            self.assertEqual(len(deb_waits), 2, logged)

    def test_list_all_hosts_combines_rex_and_herdr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = [a for a in sys.argv[1:] if not a.startswith('--autostart')]\n"
                "if args[:2] == ['ls', '--json']:\n"
                "    print(json.dumps({'sessions': [{'session_id': 'session:s1'}]}))\n"
                "elif args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'ctrl:demo', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'ctrl-demo'}, "
                "{'block_id': 'block:b9', 'label': 'bstack-board'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': [{'state': 'idle', 'app': 'agy', 'updated_at': 't0'}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                "    print(json.dumps({'last_exit': None, 'foreground': {'name': 'agy', 'pid': 10}}))\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)

            mock_herdr = tmp_path / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "if sys.argv[1:3] == ['agent', 'list']:\n"
                "    print(json.dumps({'result': {'agents': [{'name': 'work-h', 'tab_label': 'work:h', "
                "'kind': 'claude', 'agent_status': 'working', 'pane_id': 'w1:p1', 'tab_id': 'w1:t1', "
                "'workspace_id': 'w1'}]}}))\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)

            env = {"REX_BIN": str(mock_rex), "HERDR_BIN": str(mock_herdr)}
            res = self.run_host(["list", "--all-hosts", "--json"], env)
            self.assertEqual(res.returncode, 0, res.stderr)
            items = json.loads(res.stdout)
            names = {(i["host"], i["name"]) for i in items}
            self.assertEqual(names, {("rex", "ctrl-demo"), ("herdr", "work-h")})
            # Board pane filtered out unless --all-panes is passed
            res_all = self.run_host(["list", "--all-hosts", "--all-panes", "--json"], env)
            self.assertEqual(res_all.returncode, 0, res_all.stderr)
            all_names = {(i["host"], i["name"]) for i in json.loads(res_all.stdout)}
            self.assertIn(("rex", "bstack-board"), all_names)

            # Reject --all-hosts combined with --host or --workspace (N2)
            bad_combo = self.run_host(["list", "--all-hosts", "--host", "rex"], env)
            self.assertNotEqual(bad_combo.returncode, 0)

            # Error isolation when one host binary is missing (N2 + I3)
            env_partial = {"REX_BIN": "/nonexistent/rex-bin", "HERDR_BIN": str(mock_herdr)}
            res_part = self.run_host(["list", "--all-hosts", "--json"], env_partial)
            self.assertEqual(res_part.returncode, 0, res_part.stderr)
            self.assertEqual([(i["host"], i["name"]) for i in json.loads(res_part.stdout)], [("herdr", "work-h")])
            self.assertIn("Warning: rex:", res_part.stderr)

    def test_rex_board_open_skip_narrow_idempotent_close_and_resolve(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            state_file = tmp_path / "board_open.txt"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                f"import json, sys\nfrom pathlib import Path\n"
                f"lf = Path({str(log_file)!r})\n"
                f"sf = Path({str(state_file)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "if args[:2] == ['whoami', '--json']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'window_id': 'window:w1', 'block_id': 'block:b1'}))\n"
                "elif args[:2] == ['window', 'ls']:\n"
                "    blocks = [{'block_id': 'block:b1', 'label': 'ctrl-demo'}]\n"
                "    if sf.exists(): blocks.append({'block_id': 'block:bboard', 'label': 'bstack-board'})\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'ctrl:demo', 'focused_block_id': 'block:b1', 'layers': [{'blocks': blocks}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'size':\n"
                "    print(json.dumps({'columns': 140, 'rows': 50}))\n"
                "elif args[:1] == ['split']:\n"
                "    sf.write_text('1')\n"
                "    print(json.dumps({'block_id': 'block:bboard'}))\n"
                "elif args[:2] == ['block', 'close']:\n"
                "    if sf.exists(): sf.unlink()\n"
                "elif args[:2] in (['window', 'focus'], ['block', 'focus']):\n"
                "    pass\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b1", "REX_BIN": str(mock_rex)}

            # Narrow terminal (140 < 180) skips automatically
            sk = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], env)
            self.assertEqual(sk.returncode, 0, sk.stderr)
            self.assertEqual(json.loads(sk.stdout)["status"], "skipped")

            # Wide override opens cleanly
            op = self.run_host(["board", "open", "--cwd", str(tmp_path), "--cols", "220", "--json"], env)
            self.assertEqual(op.returncode, 0, op.stderr)
            self.assertEqual(json.loads(op.stdout)["status"], "opened")

            # Second open is idempotent
            op2 = self.run_host(["board", "open", "--cwd", str(tmp_path), "--cols", "220", "--json"], env)
            self.assertEqual(json.loads(op2.stdout)["status"], "already-open")

            # Focusing window label works even when companion board pane is open
            foc = self.run_host(["focus", "ctrl:demo", "--json"], env)
            self.assertEqual(foc.returncode, 0, foc.stderr)

            # Toggle --dry-run while open must NOT close the board (I1)
            tog_dry = self.run_host(["board", "toggle", "--cwd", str(tmp_path), "--dry-run", "--json"], env)
            self.assertEqual(tog_dry.returncode, 0, tog_dry.stderr)
            td_data = json.loads(tog_dry.stdout)
            self.assertEqual(td_data["status"], "dry-run")
            self.assertEqual(td_data["action"], "close")
            self.assertTrue(state_file.exists(), "toggle --dry-run must not close open board")

            # Close removes only board pane
            cl = self.run_host(["board", "close", "--json"], env)
            self.assertEqual(json.loads(cl.stdout)["status"], "closed")

            # Outside any host, board returns skipped with exit 0 (N3)
            no_host = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], {"HERDR_ENV": "", "REX_BLOCK": ""})
            self.assertEqual(no_host.returncode, 0, no_host.stderr)
            self.assertEqual(json.loads(no_host.stdout)["status"], "skipped")

    def test_rex_list_with_board_preserves_unnamed_coordinator_with_and_without_osc(self) -> None:
        """Regression test for B2: board pane must not rename unnamed block to 'shell' or hide non-OSC runners."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wins = [
                {
                    "window_id": "window:w1",
                    "label": "ctrl:alpha",
                    "focused_block_id": "block:b1",
                    "layers": [{"blocks": [
                        {"block_id": "block:b1", "label": ""},
                        {"block_id": "block:bboard1", "label": "bstack-board"},
                    ]}],
                },
                {
                    "window_id": "window:w2",
                    "label": "ctrl:beta",
                    "focused_block_id": "block:b2",
                    "layers": [{"blocks": [
                        {"block_id": "block:b2", "label": ""},
                        {"block_id": "block:bboard2", "label": "bstack-board"},
                    ]}],
                },
            ]
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                tmp_path / "rex.log",
                existing_windows=wins,
                block_program_status={
                    "block:b1": [{"state": "idle", "app": "claude", "updated_at": "t0"}],
                    "block:b2": [],  # non-OSC runner (e.g., codex/cursor/pi)
                },
                block_processes={
                    "block:b1": {"last_exit": None, "foreground": {"name": "claude", "pid": 100}},
                    "block:b2": {"last_exit": None, "foreground": {"name": "codex", "pid": 101}},
                },
            )
            env = {"REX_BLOCK": "block:b1", "REX_BIN": str(mock_rex)}
            ls = self.run_host(["list", "--json"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            by_pane = {i["pane_id"]: i for i in json.loads(ls.stdout)}
            self.assertEqual(set(by_pane.keys()), {"block:b1", "block:b2"})
            self.assertEqual(by_pane["block:b1"]["name"], "ctrl:alpha")
            self.assertEqual(by_pane["block:b2"]["name"], "ctrl:beta")
            # And the reported names are directly targetable by read/send
            rd = self.run_host(["read", "ctrl:alpha", "--lines", "5"], env)
            self.assertEqual(rd.returncode, 0, rd.stderr)

    def test_rex_wait_eof_mid_debounce_raises_when_working(self) -> None:
        """Regression test for I11."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                "'label': 'work:foo', 'focused_block_id': 'block:b2', "
                "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': [{'state': 'working', 'app': 'claude', 'updated_at': 't9'}]}))\n"
                "elif args[:1] == ['events']:\n"
                "    sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {"
                "'type': 'block_event', 'payload': {'block_id': 'block:b2', 'name': 'program_status_changed', "
                "'payload': {'record': {'state': 'idle', 'updated_at': 't1'}}}}}}) + '\\n')\n"
                "    sys.stdout.flush()\n"
                "    # Stream closes immediately while block resumed working\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}
            res = self.run_host(
                ["wait", "work-foo", "--until", "working-then-settled", "--settle-debounce", "0.05", "--timeout", "1000"],
                env,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("resumed working", res.stderr)

    def test_herdr_wait_debounce_wakes_immediately_on_blocked(self) -> None:
        """Regression test for I2: blocked during Herdr debounce returns exit 2 immediately."""
        with tempfile.TemporaryDirectory() as tmp:
            mock_herdr = Path(tmp) / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['agent', 'wait']:\n"
                "    if '--timeout' in args and 'blocked' in args:\n"
                "        print(json.dumps({'result': {'agent': {'agent_status': 'blocked'}}}))\n"
                "        sys.exit(0)\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr)}
            res = self.run_host(
                ["wait", "work-a", "--until", "working-then-settled", "--settle-debounce", "10", "--json"],
                env,
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertEqual(json.loads(res.stdout)["state"], "blocked")

    def test_herdr_board_skip_open_toggle_dry_run_and_close(self) -> None:
        """Regression tests for B1, I1, I9, I10, and N9 on Herdr."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cwd_with_space = tmp_path / "my workspace"
            cwd_with_space.mkdir()
            state_file = tmp_path / "herdr_board.txt"
            width_file = tmp_path / "width.txt"
            width_file.write_text("140", encoding="utf-8")
            log_file = tmp_path / "herdr.log"
            mock_herdr = tmp_path / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                f"import json, sys\nfrom pathlib import Path\n"
                f"sf = Path({str(state_file)!r})\n"
                f"wf = Path({str(width_file)!r})\n"
                f"lf = Path({str(log_file)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "if args[:2] == ['pane', 'layout']:\n"
                "    w = int(wf.read_text().strip())\n"
                "    print(json.dumps({'result': {'layout': {'tab_id': 'w1:t1', 'area': {'width': w, 'height': 44}, "
                "'panes': [{'pane_id': 'w1:p1', 'rect': {'width': w, 'height': 44}}]}}}))\n"
                "elif args[:2] == ['pane', 'list']:\n"
                "    panes = [{'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'terminal_title_stripped': 'agy'}]\n"
                "    if sf.exists():\n"
                "        panes.append({'pane_id': 'w1:p9', 'tab_id': 'w1:t1', 'terminal_title_stripped': 'bstack-board'})\n"
                "    print(json.dumps({'result': {'panes': panes}}))\n"
                "elif args[:2] == ['pane', 'split']:\n"
                "    sf.write_text('1')\n"
                "    print(json.dumps({'result': {'pane': {'pane_id': 'w1:p9'}}}))\n"
                "elif args[:2] == ['pane', 'close']:\n"
                "    if sf.exists(): sf.unlink()\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            env = {
                "HERDR_ENV": "1",
                "HERDR_WORKSPACE_ID": "w1",
                "HERDR_TAB_ID": "w1:t1",
                "HERDR_PANE_ID": "w1:p1",
                "HERDR_BIN": str(mock_herdr),
            }

            # Narrow Herdr pane (140 < 180) skips via pane layout rect.width (B1)
            sk = self.run_host(["board", "open", "--cwd", str(cwd_with_space), "--json"], env)
            self.assertEqual(sk.returncode, 0, sk.stderr)
            self.assertEqual(json.loads(sk.stdout)["status"], "skipped")

            # Wide Herdr pane (220 >= 180) opens with left_ratio=0.55 (N9) & shell-quoted command (I9)
            width_file.write_text("220", encoding="utf-8")
            op = self.run_host(["board", "open", "--cwd", str(cwd_with_space), "--ratio", "45", "--json"], env)
            self.assertEqual(op.returncode, 0, op.stderr)
            self.assertEqual(json.loads(op.stdout)["status"], "opened")
            calls = [json.loads(l) for l in log_file.read_text().splitlines()]
            split_call = next(c for c in calls if c[:2] == ["pane", "split"])
            self.assertIn("0.55", split_call)
            run_call = next(c for c in calls if c[:2] == ["pane", "run"])
            self.assertEqual(len(run_call), 4, f"pane run should pass single shell-quoted string: {run_call}")
            self.assertIn("'my workspace'", run_call[3].replace(str(tmp_path) + "/", ""))

            # Toggle --dry-run does not close (I1)
            td = self.run_host(["board", "toggle", "--cwd", str(cwd_with_space), "--dry-run", "--json"], env)
            self.assertEqual(json.loads(td.stdout)["status"], "dry-run")
            self.assertTrue(state_file.exists())

            # Toggle real closes (I10)
            cl = self.run_host(["board", "toggle", "--cwd", str(cwd_with_space), "--json"], env)
            self.assertEqual(json.loads(cl.stdout)["status"], "closed")
            self.assertFalse(state_file.exists())

    def test_herdr_board_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_TAB_ID": "w1:t1", "HERDR_PANE_ID": "w1:p1"}
            res = self.run_host(["board", "open", "--cwd", tmp, "--role", "control", "--dry-run", "--json"], env)
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            self.assertEqual(data["status"], "dry-run")
            joined = "\n".join(data["planned_commands"])
            self.assertIn("pane split --pane w1:p1 --direction right --ratio 0.55", joined)
            self.assertIn("pane rename '<board-pane>' bstack-board", joined)
            self.assertIn("bstack-board --role control", joined)

    def test_rex_board_open_unfocused_tab_resolves_width_from_sibling_window_and_session(self) -> None:
        """Unfocused Rex tabs initialize at 80x24 (owner=null, desired=[]); reconstruct width safely."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            scenario_file = tmp_path / "scenario.txt"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"scen = Path({str(scenario_file)!r}).read_text().strip()\n"
                "args = [a for a in sys.argv[1:] if not a.startswith('--autostart')]\n"
                "if args[:2] == ['whoami', '--json']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'window_id': 'window:w_bg', 'block_id': 'block:b_bg'}))\n"
                "elif args[:2] == ['window', 'ls']:\n"
                "    sid = args[args.index('-s') + 1] if '-s' in args else 'session:s1'\n"
                "    if sid == 'session:s2':\n"
                "        print(json.dumps({\n"
                "            'session_id': 'session:s2', 'active_window_id': 'window:w_s2',\n"
                "            'windows': [{'window_id': 'window:w_s2', 'label': 'ctrl:other', 'focused_block_id': 'block:b_s2',\n"
                "                'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b_s2'},\n"
                "                    'blocks': [{'block_id': 'block:b_s2', 'label': 'ctrl-other', 'owner': 'client:app1'}]}]}]\n"
                "        }))\n"
                "    elif scen == 'fresh_session_wide':\n"
                "        print(json.dumps({\n"
                "            'session_id': 'session:s1', 'active_window_id': 'window:w_bg',\n"
                "            'windows': [{'window_id': 'window:w_bg', 'label': 'ctrl:new', 'focused_block_id': 'block:b_bg',\n"
                "                'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b_bg'},\n"
                "                    'blocks': [{'block_id': 'block:b_bg', 'label': 'ctrl-new'}]}]}]\n"
                "        }))\n"
                "    elif scen == 'headless':\n"
                "        print(json.dumps({\n"
                "            'session_id': 'session:s1', 'active_window_id': 'window:w_bg',\n"
                "            'windows': [{'window_id': 'window:w_bg', 'label': 'ctrl:new', 'focused_block_id': 'block:b_bg',\n"
                "                'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b_bg'},\n"
                "                    'blocks': [{'block_id': 'block:b_bg', 'label': 'ctrl-new'}]}]}]\n"
                "        }))\n"
                "    else:\n"
                "        zoom_id = 'block:b_sib' if scen == 'narrow_zoomed_sibling' else None\n"
                "        print(json.dumps({\n"
                "            'session_id': 'session:s1', 'active_window_id': 'window:w_act',\n"
                "            'windows': [\n"
                "                {'window_id': 'window:w_bg', 'label': 'ctrl:new', 'focused_block_id': 'block:b_bg',\n"
                "                 'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b_bg'},\n"
                "                     'blocks': [{'block_id': 'block:b_bg', 'label': 'ctrl-new'}]}]},\n"
                "                {'window_id': 'window:w_act', 'label': 'work:active', 'focused_block_id': 'block:b_sib',\n"
                "                 'zoomed_block_id': zoom_id,\n"
                "                 'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'split': {'direction': 'horizontal', 'ratio': 0.5,\n"
                "                     'before': {'rect': [0, 0, 0.5, 1], 'block_id': 'block:b_sib'},\n"
                "                     'after': {'rect': [0.5, 0, 0.5, 1], 'block_id': 'block:b_sib2'}}},\n"
                "                     'blocks': [{'block_id': 'block:b_sib', 'label': 'work-a', 'owner': 'client:app1'},\n"
                "                                {'block_id': 'block:b_sib2', 'label': 'shell', 'owner': 'client:app1'}]}]},\n"
                "            ]\n"
                "        }))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'size':\n"
                "    bid = args[args.index('-b') + 1]\n"
                "    if bid == 'block:b_bg':\n"
                "        print(json.dumps({'columns': 80, 'rows': 24, 'owner': None, 'desired': []}))\n"
                "    elif bid == 'block:b_sib':\n"
                "        c = 114 if scen == 'wide_sibling' else (140 if scen == 'narrow_zoomed_sibling' else 69)\n"
                "        print(json.dumps({'columns': c, 'rows': 50, 'owner': 'client:app1', 'desired': [{'client_id': 'client:app1', 'columns': c, 'rows': 50}]}))\n"
                "    elif bid == 'block:b_s2':\n"
                "        print(json.dumps({'columns': 232, 'rows': 67, 'owner': 'client:app1', 'desired': [{'client_id': 'client:app1', 'columns': 232, 'rows': 67}]}))\n"
                "elif args[:2] == ['client', 'ls']:\n"
                "    if scen == 'fresh_session_wide':\n"
                "        print(json.dumps({'clients': [{'client_id': 'client:app1', 'connection_state': 'connected', 'info': {'kind': 'app'}, 'session_ids': ['session:s1', 'session:s2']}]}))\n"
                "    else:\n"
                "        print(json.dumps({'clients': []}))\n"
                "elif args[:1] == ['split']:\n"
                "    print(json.dumps({'block_id': 'block:bboard'}))\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b_bg", "REX_BIN": str(mock_rex)}

            # 1. Wide monitor unfocused tab -> sibling split 114 / 0.5 = 228 >= 180 -> opens
            scenario_file.write_text("wide_sibling", encoding="utf-8")
            r1 = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], env)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            d1 = json.loads(r1.stdout)
            self.assertEqual(d1["status"], "opened")
            self.assertEqual(d1["cols"], 228)
            self.assertEqual(d1["cols_source"], "sibling_window")

            # 2. Narrow laptop unfocused tab -> sibling split 69 / 0.5 = 138 < 180 -> skips
            scenario_file.write_text("narrow_sibling", encoding="utf-8")
            r2 = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], env)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            d2 = json.loads(r2.stdout)
            self.assertEqual(d2["status"], "skipped")
            self.assertEqual(d2["cols"], 138)
            self.assertEqual(d2["cols_source"], "sibling_window")

            # 3. Narrow laptop with zoomed sibling pane -> must NOT divide 140 / 0.5 -> stays 140 -> skips
            scenario_file.write_text("narrow_zoomed_sibling", encoding="utf-8")
            r3 = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], env)
            self.assertEqual(r3.returncode, 0, r3.stderr)
            d3 = json.loads(r3.stdout)
            self.assertEqual(d3["status"], "skipped")
            self.assertEqual(d3["cols"], 140)
            self.assertEqual(d3["cols_source"], "sibling_window")

            # 4. Fresh unfocused coordinator session -> sibling app-client session (232) -> opens
            scenario_file.write_text("fresh_session_wide", encoding="utf-8")
            r4 = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], env)
            self.assertEqual(r4.returncode, 0, r4.stderr)
            d4 = json.loads(r4.stdout)
            self.assertEqual(d4["status"], "opened")
            self.assertEqual(d4["cols"], 232)
            self.assertEqual(d4["cols_source"], "sibling_session")

            # 5. Headless server with no GUI client -> unknown (0) -> opens without bogus 80-col skip
            scenario_file.write_text("headless", encoding="utf-8")
            r5 = self.run_host(["board", "open", "--cwd", str(tmp_path), "--json"], env)
            self.assertEqual(r5.returncode, 0, r5.stderr)
            d5 = json.loads(r5.stdout)
            self.assertEqual(d5["status"], "opened")
            self.assertEqual(d5["cols"], 0)
            self.assertEqual(d5["cols_source"], "unknown")

    def test_rex_focus_invokes_client_session_select_and_reports_remote_control_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mode_file = tmp_path / "mode.txt"
            log_file = tmp_path / "rex.log"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"mode = Path({str(mode_file)!r}).read_text().strip()\n"
                f"lf = Path({str(log_file)!r})\n"
                "raw_args = sys.argv[1:]\n"
                "with lf.open('a') as fh: fh.write(json.dumps(raw_args) + '\\n')\n"
                "args = [a for a in raw_args if not a.startswith('--autostart')]\n"
                "if args[:2] == ['whoami', '--json']:\n"
                "    print(json.dumps({'session_id': 'session:chief', 'window_id': 'window:w_chief', 'block_id': 'block:b_chief'}))\n"
                "elif args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:tater', 'windows': [{'window_id': 'window:w_work', "
                "'label': 'work:feat', 'focused_block_id': 'block:b_work', "
                "'layers': [{'blocks': [{'block_id': 'block:b_work', 'label': 'work-feat'}]}]}]}))\n"
                "elif args[:2] == ['do', 'session.select']:\n"
                "    if mode == 'blocked':\n"
                "        print('Error: Rex.app is not accepting actions. Turn on Remote Control in its Settings under General.', file=sys.stderr)\n"
                "        sys.exit(1)\n"
                "    print('null')\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b_chief", "REX_BIN": str(mock_rex)}

            # With Remote Control enabled: switches client session + window
            mode_file.write_text("ok", encoding="utf-8")
            r_ok = self.run_host(["focus", "block:b_work", "--session", "session:tater", "--json"], env)
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
            d_ok = json.loads(r_ok.stdout)
            self.assertEqual(d_ok["focused"], "window:w_work")
            self.assertEqual(d_ok["client_switched"], "true")
            self.assertNotIn("note", d_ok)
            calls = [json.loads(l) for l in log_file.read_text().splitlines()]
            do_call = next(c for c in calls if "session.select" in c)
            self.assertIn("session_id=session:tater", do_call)
            self.assertIn("window_id=window:w_work", do_call)

            # With Remote Control disabled on cross-session jump: surfaces clear actionable note
            mode_file.write_text("blocked", encoding="utf-8")
            r_blk = self.run_host(["focus", "block:b_work", "--session", "session:tater", "--json"], env)
            self.assertEqual(r_blk.returncode, 0, r_blk.stderr)
            d_blk = json.loads(r_blk.stdout)
            self.assertIn("Remote Control", d_blk.get("note", ""))

    def test_rex_pair_open_split_idempotent_status_list_read_and_safe_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_file = tmp_path / "state.json"
            state_file.write_text(json.dumps({"pair_open": False, "unrelated_win": True}), encoding="utf-8")
            log_file = tmp_path / "rex.log"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"sf = Path({str(state_file)!r})\n"
                f"lf = Path({str(log_file)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "st = json.loads(sf.read_text(encoding='utf-8'))\n"
                "def _flag(f): return args[args.index(f) + 1] if f in args and args.index(f) + 1 < len(args) else ''\n"
                "if args[:2] == ['whoami', '--json']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'window_id': 'window:w1', 'block_id': 'block:b0'}))\n"
                "elif args[:2] == ['window', 'ls']:\n"
                "    blocks = [{'block_id': 'block:b2', 'label': 'work-foo', 'owner': 'client:app1'}]\n"
                "    if st['pair_open']:\n"
                "        blocks.append({'block_id': 'block:b3', 'label': 'pair-foo', 'owner': 'client:app1'})\n"
                "    wins = [{'window_id': 'window:w2', 'label': 'work:foo', 'focused_block_id': 'block:b2',\n"
                "             'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b2'}, 'blocks': blocks}]}]\n"
                "    if st.get('unrelated_win'):\n"
                "        wins.append({'window_id': 'window:w9', 'label': 'work:shared', 'focused_block_id': 'block:b9a',\n"
                "                     'layers': [{'blocks': [{'block_id': 'block:b9a', 'label': 'work-a'}, {'block_id': 'block:b9b', 'label': 'work-b'}]}]})\n"
                "    print(json.dumps({'session_id': 'session:s1', 'active_window_id': 'window:w2', 'windows': wins}))\n"
                "elif args[:2] == ['block', 'call']:\n"
                "    method = args[-1]\n"
                "    bid = _flag('-b')\n"
                "    if method == 'size':\n"
                "        print(json.dumps({'columns': 220, 'rows': 50, 'owner': 'client:app1', 'desired': [{'columns': 220, 'rows': 50}]}))\n"
                "    elif method == 'program_status':\n"
                "        app = 'antigravity' if bid == 'block:b3' else 'claude'\n"
                "        print(json.dumps({'records': [{'state': 'idle', 'app': app, 'updated_at': 't0'}]}))\n"
                "    elif method == 'process':\n"
                "        fg = 'agy' if bid == 'block:b3' else 'claude'\n"
                "        print(json.dumps({'last_exit': None, 'foreground': {'name': fg, 'pid': 123}}))\n"
                "    elif method == 'modes':\n"
                "        print(json.dumps({'modes': [{'name': 'bracketed_paste', 'set': True}]}))\n"
                "elif args[:1] == ['split']:\n"
                "    st['pair_open'] = True\n"
                "    sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "    print(json.dumps({'block_id': 'block:b3'}))\n"
                "elif args[:1] == ['events']:\n"
                "    sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {\n"
                "        'type': 'block_event', 'payload': {'block_id': 'block:b3', 'name': 'program_status_changed',\n"
                "        'payload': {'record': {'state': 'idle', 'updated_at': 't1'}}}}}}) + '\\n')\n"
                "    sys.stdout.flush()\n"
                "elif args[:1] == ['capture']:\n"
                "    bid = _flag('-b')\n"
                "    print('pair screen' if bid == 'block:b3' else 'main screen')\n"
                "elif args[:2] == ['block', 'close']:\n"
                "    if 'block:b3' in args:\n"
                "        st['pair_open'] = False\n"
                "        sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "elif args[:2] == ['window', 'close']:\n"
                "    if 'window:w2' in args:\n"
                "        st['pair_open'] = False\n"
                "        sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "elif args[:1] in (['send'], ['send-key']):\n"
                "    pass\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
                "BSTACK_REX_PASTE_SETTLE_SEC": "0",
            }

            # 1. Open pair split beside work-foo
            op = self.run_host(
                [
                    "pair", "open", "work-foo",
                    "--cwd", str(tmp_path),
                    "--runner", "agy",
                    "--model", "gemini-4-neon",
                    "--effort", "xhigh",
                    "--prompt", "Read pair-foo.md",
                    "--json",
                ],
                env,
            )
            self.assertEqual(op.returncode, 0, op.stdout + op.stderr)
            op_data = json.loads(op.stdout)
            self.assertEqual(op_data["status"], "launched")
            self.assertEqual(op_data["placement"], "split")
            self.assertEqual(op_data["name"], "pair-foo")
            self.assertEqual(op_data["pane_id"], "block:b3")
            self.assertEqual(op_data["anchor_pane_id"], "block:b2")
            self.assertEqual(op_data["label"], "work:foo")
            calls = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
            split_call = next(c for c in calls if c[:1] == ["split"])
            self.assertIn("--split=right", split_call)
            self.assertIn("--ratio", split_call)
            self.assertEqual(split_call[split_call.index("--ratio") + 1], "50")
            self.assertIn("--label", split_call)
            self.assertEqual(split_call[split_call.index("--label") + 1], "pair-foo")
            self.assertIn("--focus=false", split_call)
            self.assertIn("DISABLE_AUTO_UPDATE=true", split_call)

            # 2. Second pair open is idempotent (already-open)
            op2 = self.run_host(
                [
                    "pair", "open", "work-foo",
                    "--cwd", str(tmp_path),
                    "--runner", "agy",
                    "--model", "gemini-4-neon",
                    "--effort", "xhigh",
                    "--json",
                ],
                env,
            )
            self.assertEqual(op2.returncode, 0, op2.stderr)
            self.assertEqual(json.loads(op2.stdout)["status"], "already-open")

            # 3. pair status, list, and unambiguous read on both panes
            pst = self.run_host(["pair", "status", "work-foo", "--json"], env)
            self.assertEqual(pst.returncode, 0, pst.stderr)
            pst_d = json.loads(pst.stdout)
            self.assertTrue(pst_d["open"])
            self.assertEqual(pst_d["name"], "pair-foo")
            self.assertEqual(pst_d["placement"], "split")

            ls = self.run_host(["list", "--json"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            names_in_w2 = {i["name"] for i in json.loads(ls.stdout) if i["tab_id"] == "window:w2"}
            self.assertEqual(names_in_w2, {"work-foo", "pair-foo"})

            self.assertIn("main screen", self.run_host(["read", "work-foo"], env).stdout)
            self.assertIn("pair screen", self.run_host(["read", "pair-foo"], env).stdout)
            amb = self.run_host(["read", "work:foo"], env)
            self.assertEqual(amb.returncode, 1)
            self.assertIn("work-foo (block:b2)", amb.stderr)
            self.assertIn("pair-foo (block:b3)", amb.stderr)

            # 4. Safe close: close pair-foo closes ONLY block:b3 (never window:w2!)
            log_file.write_text("", encoding="utf-8")
            cl_pair = self.run_host(["close", "pair-foo", "--json"], env)
            self.assertEqual(cl_pair.returncode, 0, cl_pair.stderr)
            cl_pd = json.loads(cl_pair.stdout)
            self.assertEqual(cl_pd["closed"], "block:b3")
            self.assertEqual(cl_pd["scope"], "pane")
            cl_calls = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(c[:2] == ["block", "close"] and "block:b3" in c for c in cl_calls))
            self.assertFalse(any(c[:2] == ["window", "close"] for c in cl_calls))

            # 5. Re-open, then pair close work-foo closes ONLY block:b3
            self.assertEqual(
                json.loads(
                    self.run_host(
                        ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--json"], env
                    ).stdout
                )["status"],
                "launched",
            )
            log_file.write_text("", encoding="utf-8")
            pcl = self.run_host(["pair", "close", "work-foo", "--json"], env)
            self.assertEqual(pcl.returncode, 0, pcl.stderr)
            self.assertEqual(json.loads(pcl.stdout)["status"], "closed")
            self.assertEqual(json.loads(pcl.stdout)["pane_id"], "block:b3")

            # 6. Re-open, then close work-foo --pane closes only block:b2; close work-foo closes whole window:w2; close work:foo closes whole window:w2
            self.run_host(["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--json"], env)
            cl_main_pane = self.run_host(["close", "work-foo", "--pane", "--json"], env)
            self.assertEqual(cl_main_pane.returncode, 0, cl_main_pane.stderr)
            self.assertEqual(json.loads(cl_main_pane.stdout), {"host": "rex", "closed": "block:b2", "scope": "pane"})

            cl_main_tab = self.run_host(["close", "work-foo", "--json"], env)
            self.assertEqual(cl_main_tab.returncode, 0, cl_main_tab.stderr)
            self.assertEqual(json.loads(cl_main_tab.stdout), {"host": "rex", "closed": "window:w2", "scope": "tab"})

            self.run_host(["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--json"], env)
            cl_by_tab_label = self.run_host(["close", "work:foo", "--json"], env)
            self.assertEqual(cl_by_tab_label.returncode, 0, cl_by_tab_label.stderr)
            self.assertEqual(json.loads(cl_by_tab_label.stdout), {"host": "rex", "closed": "window:w2", "scope": "tab"})

            # 7. Unrelated named siblings (work-a + work-b): close work-a closes ONLY block:b9a
            cl_unrel = self.run_host(["close", "work-a", "--json"], env)
            self.assertEqual(cl_unrel.returncode, 0, cl_unrel.stderr)
            self.assertEqual(json.loads(cl_unrel.stdout), {"host": "rex", "closed": "block:b9a", "scope": "pane"})

    def test_rex_pair_narrow_fallback_tab_skip_force_and_unnamed_anchor_rename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_file = tmp_path / "state.json"
            state_file.write_text(json.dumps({"fallback_open": False, "renamed_anchor": ""}), encoding="utf-8")
            log_file = tmp_path / "rex.log"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"sf = Path({str(state_file)!r})\n"
                f"lf = Path({str(log_file)!r})\n"
                "args = [a for a in sys.argv[1:] if not a.startswith('--autostart')]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "st = json.loads(sf.read_text(encoding='utf-8'))\n"
                "def _flag(f): return args[args.index(f) + 1] if f in args and args.index(f) + 1 < len(args) else ''\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    wins = [\n"
                "        {'window_id': 'window:w_bg', 'label': 'work:manual', 'focused_block_id': 'block:b_bg',\n"
                "         'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b_bg'},\n"
                "                     'blocks': [{'block_id': 'block:b_bg', 'label': st['renamed_anchor']}]}]},\n"
                "        {'window_id': 'window:w_act', 'label': 'ctrl:demo', 'focused_block_id': 'block:b_act',\n"
                "         'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:b_act'},\n"
                "                     'blocks': [{'block_id': 'block:b_act', 'label': 'ctrl-demo', 'owner': 'client:app1'}]}]},\n"
                "    ]\n"
                "    if st['fallback_open']:\n"
                "        wins.append({'window_id': 'window:w_fb', 'label': 'pair:manual', 'focused_block_id': 'block:b_fb',\n"
                "                     'layers': [{'blocks': [{'block_id': 'block:b_fb', 'label': 'pair-manual'}]}]})\n"
                "    print(json.dumps({'session_id': 'session:s1', 'active_window_id': 'window:w_act', 'windows': wins}))\n"
                "elif args[:2] == ['block', 'rename']:\n"
                "    if 'block:b_bg' in args:\n"
                "        st['renamed_anchor'] = args[-1]\n"
                "        sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "elif args[:2] == ['block', 'call']:\n"
                "    method = args[-1]\n"
                "    bid = _flag('-b')\n"
                "    if method == 'size':\n"
                "        if bid == 'block:b_bg':\n"
                "            print(json.dumps({'columns': 80, 'rows': 24, 'owner': None, 'desired': []}))\n"
                "        else:\n"
                "            print(json.dumps({'columns': 140, 'rows': 44, 'owner': 'client:app1', 'desired': [{'columns': 140, 'rows': 44}]}))\n"
                "    elif method == 'program_status':\n"
                "        print(json.dumps({'records': [{'state': 'idle', 'app': 'antigravity', 'updated_at': 't0'}]}))\n"
                "    elif method == 'process':\n"
                "        print(json.dumps({'last_exit': None, 'foreground': {'name': 'agy', 'pid': 10}}))\n"
                "elif args[:2] == ['window', 'new']:\n"
                "    st['fallback_open'] = True\n"
                "    sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "    print(json.dumps({'window_id': 'window:w_fb', 'block_ids': ['block:b_fb']}))\n"
                "elif args[:1] == ['split']:\n"
                "    print(json.dumps({'block_id': 'block:b_sp'}))\n"
                "elif args[:1] == ['events']:\n"
                "    pass\n"
                "elif args[:1] == ['capture']:\n"
                "    print('ready')\n"
                "elif args[:2] == ['window', 'close']:\n"
                "    if 'window:w_fb' in args:\n"
                "        st['fallback_open'] = False\n"
                "        sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b_act", "REX_BIN": str(mock_rex), "BSTACK_REX_SEND_DELAY": "0"}

            # 1. Narrow screen (140 < 160) with --on-narrow skip -> skipped, unnamed anchor auto-renamed
            sk = self.run_host(
                ["pair", "open", "work:manual", "--cwd", str(tmp_path), "--runner", "agy", "--on-narrow", "skip", "--json"],
                env,
            )
            self.assertEqual(sk.returncode, 0, sk.stderr)
            sk_d = json.loads(sk.stdout)
            self.assertEqual(sk_d["status"], "skipped")
            self.assertEqual(sk_d["cols"], 140)
            self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["renamed_anchor"], "work-manual")

            # 2. Default --on-narrow fallback-tab -> opens sibling tab pair:manual and pair close closes it
            fb = self.run_host(
                ["pair", "open", "work-manual", "--cwd", str(tmp_path), "--runner", "agy", "--json"],
                env,
            )
            self.assertEqual(fb.returncode, 0, fb.stdout + fb.stderr)
            fb_d = json.loads(fb.stdout)
            self.assertEqual(fb_d["status"], "launched")
            self.assertEqual(fb_d["placement"], "tab")
            self.assertEqual(fb_d["label"], "pair:manual")
            self.assertEqual(fb_d["name"], "pair-manual")
            self.assertEqual(fb_d["anchor_name"], "work-manual")
            self.assertIn("140 < min_cols 160", fb_d["fallback_reason"])

            st_fb = json.loads(self.run_host(["pair", "status", "work-manual", "--json"], env).stdout)
            self.assertTrue(st_fb["open"])
            self.assertEqual(st_fb["placement"], "tab")

            cl_fb = json.loads(self.run_host(["pair", "close", "work-manual", "--json"], env).stdout)
            self.assertEqual(cl_fb["status"], "closed")
            self.assertEqual(cl_fb["placement"], "tab")
            self.assertEqual(cl_fb["tab_id"], "window:w_fb")

            # 3. --force splits even at 140 cols
            fc = self.run_host(
                ["pair", "open", "work-manual", "--cwd", str(tmp_path), "--runner", "agy", "--force", "--json"],
                env,
            )
            self.assertEqual(fc.returncode, 0, fc.stdout + fc.stderr)
            self.assertEqual(json.loads(fc.stdout)["placement"], "split")

    def test_rex_and_herdr_pair_open_blocked_on_trust_dialog_never_sends_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rex_log = tmp_path / "rex.log"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"lf = Path({str(rex_log)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', 'label': 'work:foo',\n"
                "        'focused_block_id': 'block:b2', 'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                "elif args[:1] == ['split']:\n"
                "    print(json.dumps({'block_id': 'block:b3'}))\n"
                "elif args[:2] == ['block', 'call']:\n"
                "    m = args[-1]\n"
                "    if m == 'size': print(json.dumps({'columns': 220, 'rows': 50, 'owner': 'c1', 'desired': [{'columns': 220, 'rows': 50}]}))\n"
                "    elif m == 'program_status': print(json.dumps({'records': []}))\n"
                "    elif m == 'process': print(json.dumps({'last_exit': None, 'foreground': {'name': 'claude', 'pid': 1}}))\n"
                "elif args[:1] == ['capture']:\n"
                "    print('Do you trust the files in this folder?\\nYes, proceed')\n"
                "elif args[:1] == ['events']:\n"
                "    pass\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            r_rex = self.run_host(
                [
                    "pair", "open", "work-foo", "--cwd", str(tmp_path),
                    "--runner", "claude", "--model", "sonnet", "--effort", "high",
                    "--prompt", "Read pair.md", "--json",
                ],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r_rex.returncode, 2, r_rex.stdout + r_rex.stderr)
            d_rex = json.loads(r_rex.stdout)
            self.assertEqual(d_rex["status"], "blocked")
            self.assertFalse(d_rex["submitted"])
            rex_calls = rex_log.read_text(encoding="utf-8")
            self.assertNotIn('"send"', rex_calls)
            self.assertNotIn('"send-key"', rex_calls)

            herdr_log = tmp_path / "herdr.log"
            mock_herdr = tmp_path / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"lf = Path({str(herdr_log)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    print(json.dumps({'result': {'agent': {'name': 'work-foo', 'tab_label': 'work:foo',\n"
                "        'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1', 'kind': 'claude', 'agent_status': 'idle'}}}))\n"
                "elif args[:2] == ['agent', 'list']:\n"
                "    print(json.dumps({'result': {'agents': [{'name': 'work-foo', 'tab_label': 'work:foo',\n"
                "        'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1', 'kind': 'claude', 'agent_status': 'idle'}]}}))\n"
                "elif args[:2] == ['tab', 'list']:\n"
                "    tabs = [\n"
                "        {'tab_id': 'w1:t1', 'workspace_id': 'w1', 'label': 'work:foo', 'pane_count': 2 if st['pair_mode'] == 'split' else 1},\n"
                "        {'tab_id': 'w1:t9', 'workspace_id': 'w1', 'label': 'work:shared', 'pane_count': 2},\n"
                "    ]\n"
                "    if st['pair_mode'] == 'tab':\n"
                "        tabs.append({'tab_id': 'w1:t3', 'workspace_id': 'w1', 'label': 'pair:foo', 'pane_count': 1})\n"
                "    print(json.dumps({'result': {'tabs': tabs}}))\n"
                "elif args[:2] == ['pane', 'list']:\n"
                "    panes = [\n"
                "        {'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "        {'pane_id': 'w1:p9a', 'tab_id': 'w1:t9', 'workspace_id': 'w1'},\n"
                "        {'pane_id': 'w1:p9b', 'tab_id': 'w1:t9', 'workspace_id': 'w1'},\n"
                "    ]\n"
                "    if st['pair_mode'] == 'split':\n"
                "        panes.append({'pane_id': 'w1:p2', 'tab_id': 'w1:t1', 'workspace_id': 'w1'})\n"
                "    elif st['pair_mode'] == 'tab':\n"
                "        panes.append({'pane_id': 'w1:p3', 'tab_id': 'w1:t3', 'workspace_id': 'w1'})\n"
                "    print(json.dumps({'result': {'panes': panes}}))\n"
                "elif args[:2] == ['pane', 'layout']:\n"
                "    print(json.dumps({'result': {'layout': {'tab_id': 'w1:t1', 'panes': [{'pane_id': 'w1:p1', 'rect': {'width': 220, 'height': 50}}]}}}))\n"
                "elif args[:2] == ['pane', 'split']:\n"
                "    print(json.dumps({'result': {'pane': {'pane_id': 'w1:p2'}}}))\n"
                "elif args[:2] == ['agent', 'start']:\n"
                "    print('{\"error\": \"agent_blocked\"}', file=sys.stderr)\n"
                "    sys.exit(1)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            r_h = self.run_host(
                [
                    "pair", "open", "work-foo", "--cwd", str(tmp_path),
                    "--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                    "--prompt", "Read pair.md", "--json",
                ],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr)},
            )
            self.assertEqual(r_h.returncode, 2, r_h.stdout + r_h.stderr)
            d_h = json.loads(r_h.stdout)
            self.assertEqual(d_h["status"], "blocked")
            self.assertFalse(d_h["submitted"])
            self.assertNotIn('"prompt"', herdr_log.read_text(encoding="utf-8"))

    def test_herdr_pair_dry_run_split_fallback_status_and_safe_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_file = tmp_path / "herdr_state.json"
            state_file.write_text(json.dumps({"width": 140, "pair_mode": ""}), encoding="utf-8")
            log_file = tmp_path / "herdr.log"
            mock_herdr = tmp_path / "mock-herdr"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"sf = Path({str(state_file)!r})\n"
                f"lf = Path({str(log_file)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "st = json.loads(sf.read_text(encoding='utf-8'))\n"
                "def _agents():\n"
                "    arr = [\n"
                "        {'name': 'work-foo', 'tab_label': 'work:foo', 'kind': 'claude', 'agent_status': 'idle', 'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "        {'name': 'work-a', 'tab_label': 'work:shared', 'kind': 'claude', 'agent_status': 'idle', 'pane_id': 'w1:p9a', 'tab_id': 'w1:t9', 'workspace_id': 'w1'},\n"
                "        {'name': 'work-b', 'tab_label': 'work:shared', 'kind': 'codex', 'agent_status': 'idle', 'pane_id': 'w1:p9b', 'tab_id': 'w1:t9', 'workspace_id': 'w1'},\n"
                "    ]\n"
                "    if st['pair_mode'] == 'split':\n"
                "        arr.append({'name': 'pair-foo', 'tab_label': 'work:foo', 'kind': 'agy', 'agent_status': 'idle', 'pane_id': 'w1:p2', 'tab_id': 'w1:t1', 'workspace_id': 'w1'})\n"
                "    elif st['pair_mode'] == 'tab':\n"
                "        arr.append({'name': 'pair-foo', 'tab_label': 'pair:foo', 'kind': 'agy', 'agent_status': 'idle', 'pane_id': 'w1:p3', 'tab_id': 'w1:t3', 'workspace_id': 'w1'})\n"
                "    return arr\n"
                "if args[:2] == ['agent', 'list']:\n"
                "    print(json.dumps({'result': {'agents': _agents()}}))\n"
                "elif args[:2] == ['agent', 'get']:\n"
                "    tgt = args[2]\n"
                "    found = next((a for a in _agents() if a['name'] == tgt or a['pane_id'] == tgt), None)\n"
                "    if not found:\n"
                "        print('not found', file=sys.stderr)\n"
                "        sys.exit(1)\n"
                "    print(json.dumps({'result': {'agent': found}}))\n"
                "elif args[:2] == ['tab', 'list']:\n"
                "    tabs = [\n"
                "        {'tab_id': 'w1:t1', 'workspace_id': 'w1', 'label': 'work:foo', 'pane_count': 2 if st['pair_mode'] == 'split' else 1},\n"
                "        {'tab_id': 'w1:t9', 'workspace_id': 'w1', 'label': 'work:shared', 'pane_count': 2},\n"
                "    ]\n"
                "    if st['pair_mode'] == 'tab':\n"
                "        tabs.append({'tab_id': 'w1:t3', 'workspace_id': 'w1', 'label': 'pair:foo', 'pane_count': 1})\n"
                "    print(json.dumps({'result': {'tabs': tabs}}))\n"
                "elif args[:2] == ['pane', 'list']:\n"
                "    panes = [\n"
                "        {'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "        {'pane_id': 'w1:p9a', 'tab_id': 'w1:t9', 'workspace_id': 'w1'},\n"
                "        {'pane_id': 'w1:p9b', 'tab_id': 'w1:t9', 'workspace_id': 'w1'},\n"
                "    ]\n"
                "    if st['pair_mode'] == 'split':\n"
                "        panes.append({'pane_id': 'w1:p2', 'tab_id': 'w1:t1', 'workspace_id': 'w1'})\n"
                "    elif st['pair_mode'] == 'tab':\n"
                "        panes.append({'pane_id': 'w1:p3', 'tab_id': 'w1:t3', 'workspace_id': 'w1'})\n"
                "    print(json.dumps({'result': {'panes': panes}}))\n"
                "elif args[:2] == ['pane', 'layout']:\n"
                "    print(json.dumps({'result': {'layout': {'tab_id': 'w1:t1', 'panes': [{'pane_id': 'w1:p1', 'rect': {'width': st['width'], 'height': 50}}]}}}))\n"
                "elif args[:2] == ['pane', 'split']:\n"
                "    st['pair_mode'] = 'split'\n"
                "    sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "    print(json.dumps({'result': {'pane': {'pane_id': 'w1:p2'}}}))\n"
                "elif args[:2] == ['tab', 'create']:\n"
                "    st['pair_mode'] = 'tab'\n"
                "    sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "    print(json.dumps({'result': {'tab': {'tab_id': 'w1:t3'}, 'root_pane': {'pane_id': 'w1:p3'}}}))\n"
                "elif args[:2] == ['agent', 'start']:\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "elif args[:2] == ['agent', 'prompt']:\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "elif args[:2] == ['pane', 'close']:\n"
                "    if 'w1:p2' in args:\n"
                "        st['pair_mode'] = ''\n"
                "        sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "elif args[:2] == ['tab', 'close']:\n"
                "    if 'w1:t3' in args or 'w1:t1' in args:\n"
                "        st['pair_mode'] = ''\n"
                "        sf.write_text(json.dumps(st), encoding='utf-8')\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            env = {
                "HERDR_ENV": "1",
                "HERDR_WORKSPACE_ID": "w1",
                "HERDR_TAB_ID": "w1:t1",
                "HERDR_PANE_ID": "w1:p1",
                "HERDR_BIN": str(mock_herdr),
            }

            # 1. Dry run
            dr = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--dry-run", "--json"],
                env,
            )
            self.assertEqual(dr.returncode, 0, dr.stderr)
            dr_d = json.loads(dr.stdout)
            self.assertEqual(dr_d["status"], "dry-run")
            joined = "\n".join(dr_d["planned_commands"])
            self.assertIn("pane split --pane '<pane-of:work-foo>' --direction right --ratio 0.50", joined)
            self.assertIn("--env DISABLE_AUTO_UPDATE=true --no-focus", joined)
            self.assertIn("agent start pair-foo --kind agy", joined)

            # 2. Narrow skip and narrow fallback-tab
            sk = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--on-narrow", "skip", "--json"],
                env,
            )
            self.assertEqual(json.loads(sk.stdout)["status"], "skipped")

            fb = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--json"],
                env,
            )
            self.assertEqual(fb.returncode, 0, fb.stdout + fb.stderr)
            fb_d = json.loads(fb.stdout)
            self.assertEqual(fb_d["placement"], "tab")
            self.assertEqual(fb_d["label"], "pair:foo")
            self.assertEqual(
                json.loads(self.run_host(["pair", "close", "work-foo", "--json"], env).stdout)["tab_id"],
                "w1:t3",
            )

            # 3. Wide split + already-open + safe close
            state_file.write_text(json.dumps({"width": 220, "pair_mode": ""}), encoding="utf-8")
            sp = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--prompt", "Read pair.md", "--json"],
                env,
            )
            self.assertEqual(sp.returncode, 0, sp.stdout + sp.stderr)
            sp_d = json.loads(sp.stdout)
            self.assertEqual(sp_d["status"], "launched")
            self.assertEqual(sp_d["placement"], "split")
            self.assertEqual(sp_d["pane_id"], "w1:p2")

            sp2 = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--json"],
                env,
            )
            self.assertEqual(json.loads(sp2.stdout)["status"], "already-open")

            # close pair-foo -> pane close w1:p2 (work-foo safe!)
            cl_p = self.run_host(["close", "pair-foo", "--json"], env)
            self.assertEqual(cl_p.returncode, 0, cl_p.stderr)
            self.assertEqual(json.loads(cl_p.stdout), {"host": "herdr", "closed": "w1:p2", "scope": "pane"})

            # Re-open split, then close work-foo -> tab close w1:t1; close work-a (unrelated sibling) -> pane close w1:p9a
            self.run_host(["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--json"], env)
            cl_m = self.run_host(["close", "work-foo", "--json"], env)
            self.assertEqual(cl_m.returncode, 0, cl_m.stderr)
            self.assertEqual(json.loads(cl_m.stdout), {"host": "herdr", "closed": "w1:t1", "scope": "tab"})

            cl_u = self.run_host(["close", "work-a", "--json"], env)
            self.assertEqual(cl_u.returncode, 0, cl_u.stderr)
            self.assertEqual(json.loads(cl_u.stdout), {"host": "herdr", "closed": "w1:p9a", "scope": "pane"})

    def test_rex_and_herdr_pair_review_blocker_regressions(self) -> None:
        """Regression tests for B1-B6, I1-I5, and N1."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # B1: Rex transitions idle -> blocked at final pre-send snapshot -> zero send/send-key calls
            b1_log = tmp_path / "b1.log"
            b1_cnt = tmp_path / "b1_cnt.txt"
            b1_cnt.write_text("0", encoding="utf-8")
            mock_b1 = tmp_path / "mock-b1"
            mock_b1.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\nfrom pathlib import Path\n"
                f"lf = Path({str(b1_log)!r}); cf = Path({str(b1_cnt)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', 'label': 'work:foo',\n"
                "        'focused_block_id': 'block:b2', 'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                "elif args[:1] == ['split']:\n"
                "    print(json.dumps({'block_id': 'block:new'}))\n"
                "elif args[:2] == ['block', 'call']:\n"
                "    m = args[-1]\n"
                "    if m == 'size': print(json.dumps({'columns': 220, 'rows': 50, 'owner': 'c1', 'desired': [{'columns': 220, 'rows': 50}]}))\n"
                "    elif m == 'program_status':\n"
                "        n = int(cf.read_text()) + 1; cf.write_text(str(n))\n"
                "        # Call 1 (startup ready) = idle, Call 2 (_is_blocked) = idle, Call 3 (before_ps) = blocked\n"
                "        st = 'blocked' if n >= 3 else 'idle'\n"
                "        print(json.dumps({'records': [{'state': st, 'app': 'agy', 'updated_at': f't{n}'}]}))\n"
                "    elif m == 'process': print(json.dumps({'last_exit': None, 'foreground': {'name': 'agy', 'pid': 1}}))\n"
                "elif args[:1] == ['capture']: print('clean screen')\n"
                "elif args[:1] == ['events']: pass\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_b1.chmod(mock_b1.stat().st_mode | stat.S_IXUSR)
            r_b1 = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--prompt", "BRIEF", "--wait", "--timeout", "200", "--json"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_b1), "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r_b1.returncode, 2, r_b1.stdout + r_b1.stderr)
            d_b1 = json.loads(r_b1.stdout)
            self.assertEqual(d_b1["status"], "blocked")
            self.assertFalse(d_b1["submitted"])
            b1_calls = b1_log.read_text(encoding="utf-8")
            self.assertNotIn('"send"', b1_calls)
            self.assertNotIn('"send-key"', b1_calls)

            # B3, B4, B5, I1, I2, I3, I4, I5, N1 on Rex
            rex_log = tmp_path / "rex_reg.log"
            rex_mode = tmp_path / "rex_mode.txt"
            rex_mode.write_text("ok", encoding="utf-8")
            mock_rex = tmp_path / "mock-rex-reg"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\nfrom pathlib import Path\n"
                f"lf = Path({str(rex_log)!r}); mf = Path({str(rex_mode)!r})\n"
                "args = [a for a in sys.argv[1:] if not a.startswith('--autostart')]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "mode = mf.read_text().strip()\n"
                "def _flag(f): return args[args.index(f) + 1] if f in args and args.index(f) + 1 < len(args) else ''\n"
                "if args[:2] == ['whoami', '--json']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'window_id': 'window:wpp', 'block_id': 'block:m'}))\n"
                "elif args[:2] == ['window', 'ls']:\n"
                "    wins = [\n"
                "        {'window_id': 'window:wfoo', 'label': 'work:foo', 'focused_block_id': 'block:bf',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:bf', 'label': 'work-foo'}]}]},\n"
                "        {'window_id': 'window:wpf', 'label': 'pair:foo', 'focused_block_id': 'block:wo',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:wo', 'label': 'work-other'}, {'block_id': 'block:pf', 'label': 'pair-foo'}]}]},\n"
                "        {'window_id': 'window:wempty', 'label': 'pair:gone', 'focused_block_id': 'block:wg',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:wg', 'label': 'work-unrelated'}]}]},\n"
                "        {'window_id': 'window:wa', 'label': 'work:abcdefghijklmnopqrstuvwxyz1-a', 'focused_block_id': 'block:ba',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:ba', 'label': 'work-a'}, {'block_id': 'block:pa', 'label': 'pair-abcdefghijklmnopqrstuvwxyz1'}]}]},\n"
                "        {'window_id': 'window:wb', 'label': 'work:abcdefghijklmnopqrstuvwxyz1-b', 'focused_block_id': 'block:bb',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:bb', 'label': 'work-b'}]}]},\n"
                "        {'window_id': 'window:wsh', 'label': 'work:shared', 'focused_block_id': 'block:s1',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:s1', 'label': 'work-s1'}, {'block_id': 'block:s2', 'label': 'work-s2'}, {'block_id': 'block:ps1', 'label': 'pair-s1'}]}]},\n"
                "        {'window_id': 'window:wpp', 'label': 'Pair Programming', 'focused_block_id': 'block:m',\n"
                "         'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:m'}, 'blocks': [{'block_id': 'block:m', 'label': ''}]}]},\n"
                "        {'window_id': 'window:wsplit_unr', 'label': 'work:half', 'focused_block_id': 'block:bh1',\n"
                "         'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'split': {'direction': 'horizontal', 'ratio': 0.5,\n"
                "            'before': {'rect': [0, 0, 0.5, 1], 'block_id': 'block:bh1'},\n"
                "            'after': {'rect': [0.5, 0, 0.5, 1], 'block_id': 'block:bh2'}}},\n"
                "            'blocks': [{'block_id': 'block:bh1', 'label': 'work-half'}, {'block_id': 'block:bh2', 'label': 'shell'}]}]},\n"
                "        {'window_id': 'window:wact', 'label': 'ctrl:demo', 'focused_block_id': 'block:act',\n"
                "         'layers': [{'kind': 'tiled', 'layout': {'rect': [0, 0, 1, 1], 'block_id': 'block:act'},\n"
                "            'blocks': [{'block_id': 'block:act', 'label': 'ctrl-demo', 'owner': 'client:app1'}]}]},\n"
                "        {'window_id': 'window:wblk', 'label': 'work:blk', 'focused_block_id': 'block:bm',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:bm', 'label': 'work-blk'}, {'block_id': 'block:bp', 'label': 'pair-blk'}]}]},\n"
                "        {'window_id': 'window:wex', 'label': 'work:ex', 'focused_block_id': 'block:em',\n"
                "         'layers': [{'blocks': [{'block_id': 'block:em', 'label': 'work-ex'}, {'block_id': 'block:ep', 'label': 'pair-ex'}]}]},\n"
                "    ]\n"
                "    print(json.dumps({'session_id': 'session:s1', 'active_window_id': 'window:wact', 'windows': wins}))\n"
                "elif args[:2] == ['block', 'rename']:\n"
                "    if mode == 'rename_fail':\n"
                "        print('rename denied', file=sys.stderr); sys.exit(1)\n"
                "elif args[:2] == ['block', 'call']:\n"
                "    m = args[-1]; bid = _flag('-b')\n"
                "    if m == 'size':\n"
                "        if bid == 'block:bh1': print(json.dumps({'columns': 80, 'rows': 24, 'owner': None, 'desired': []}))\n"
                "        else: print(json.dumps({'columns': 220, 'rows': 50, 'owner': 'client:app1', 'desired': [{'columns': 220, 'rows': 50}]}))\n"
                "    elif m == 'program_status':\n"
                "        if bid in ('block:bp', 'block:ep'): print(json.dumps({'records': []}))\n"
                "        else: print(json.dumps({'records': [{'state': 'idle', 'app': 'agy', 'updated_at': 't0'}]}))\n"
                "    elif m == 'process':\n"
                "        if bid == 'block:ep': print(json.dumps({'last_exit': 1, 'foreground': {'name': 'agy', 'pid': 1}}))\n"
                "        else: print(json.dumps({'last_exit': None, 'foreground': {'name': 'agy', 'pid': 1}}))\n"
                "elif args[:1] == ['capture']:\n"
                "    bid = _flag('-b')\n"
                "    if bid == 'block:bp': print('Trust this folder?\\nYes, proceed')\n"
                "    else: print('ready')\n"
                "elif args[:1] == ['split']:\n"
                "    print(json.dumps({'block_id': 'block:newp'}))\n"
                "elif args[:1] == ['events']: pass\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env_r = {"REX_BLOCK": "block:m", "REX_BIN": str(mock_rex), "BSTACK_REX_SEND_DELAY": "0"}

            # B3: pair:foo has [work-other, pair-foo] -> BOTH work-foo and pair:foo target block:pf (block close), NEVER work-other
            for tgt in ("work-foo", "pair:foo"):
                r3 = self.run_host(["pair", "close", tgt, "--dry-run", "--json"], env_r)
                self.assertEqual(r3.returncode, 0, r3.stderr)
                d3 = json.loads(r3.stdout)
                self.assertEqual(d3["pane_id"], "block:pf")
                self.assertIn("block close", d3["planned_commands"][0])
                self.assertNotIn("window close", d3["planned_commands"][0])
            # B3: pair:gone has only work-unrelated -> must fail closed
            r3_empty = self.run_host(["pair", "close", "pair:gone", "--dry-run"], env_r)
            self.assertNotEqual(r3_empty.returncode, 0)

            # B4: 32-char collision across tabs -> work-b does NOT get A's already-open and does NOT close A's split
            r4_open = self.run_host(["pair", "open", "work-b", "--cwd", str(tmp_path), "--runner", "agy"], env_r)
            self.assertNotEqual(r4_open.returncode, 0)
            self.assertIn("already exists", r4_open.stderr)
            r4_cl = json.loads(self.run_host(["pair", "close", "work-b", "--dry-run", "--json"], env_r).stdout)
            self.assertEqual(r4_cl["status"], "not-open")
            # B4: shared tab [work-s1, work-s2, pair-s1] -> work-s2 is not-open, work:shared fails ambiguous
            self.assertEqual(json.loads(self.run_host(["pair", "close", "work-s2", "--dry-run", "--json"], env_r).stdout)["status"], "not-open")
            self.assertNotEqual(self.run_host(["pair", "open", "work:shared", "--cwd", str(tmp_path), "--runner", "agy"], env_r).returncode, 0)

            # B5: window titled "Pair Programming" renames unnamed block:m to work-pair-programming (NEVER pair-*)
            rex_log.write_text("", encoding="utf-8")
            r5 = self.run_host(["pair", "open", "--current", "--cwd", str(tmp_path), "--runner", "agy", "--json"], env_r)
            self.assertEqual(r5.returncode, 0, r5.stdout + r5.stderr)
            d5 = json.loads(r5.stdout)
            self.assertEqual(d5["anchor_name"], "work-pair-programming")
            self.assertFalse(d5["anchor_name"].startswith("pair-"))
            # B5: rename failure fails closed BEFORE splitting
            rex_mode.write_text("rename_fail", encoding="utf-8")
            rex_log.write_text("", encoding="utf-8")
            r5_fail = self.run_host(["pair", "open", "--current", "--cwd", str(tmp_path), "--runner", "agy"], env_r)
            self.assertNotEqual(r5_fail.returncode, 0)
            self.assertNotIn('"split"', rex_log.read_text(encoding="utf-8"))
            rex_mode.write_text("ok", encoding="utf-8")

            # I1: codex pair open omits --add-dir; N1: --ratio 35 and --dry-run --cols 100
            r_codex = self.run_host(
                ["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "codex", "--add-dir", "/tmp/ro-repo", "--ratio", "35", "--dry-run", "--json"],
                env_r,
            )
            self.assertEqual(r_codex.returncode, 0, r_codex.stderr)
            c_cmd = json.loads(r_codex.stdout)["planned_commands"][0]
            self.assertNotIn("--add-dir", c_cmd)
            self.assertIn("--ratio 35", c_cmd)
            r_dry_skip = json.loads(
                self.run_host(["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--cols", "100", "--on-narrow", "skip", "--dry-run", "--json"], env_r).stdout
            )
            self.assertTrue(r_dry_skip["would_skip"])

            # I2: custom --name without pair- prefix rejected; non-ASCII topic derives pair-agent
            self.assertNotEqual(
                self.run_host(["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--name", "buddy", "--dry-run"], env_r).returncode,
                0,
            )
            r_nonascii = json.loads(
                self.run_host(["pair", "open", "work:登录", "--cwd", str(tmp_path), "--runner", "agy", "--dry-run", "--json"], env_r).stdout
            )
            self.assertEqual(r_nonascii["name"], "pair-agent")

            # I3: simultaneous target + --current rejected
            self.assertNotEqual(self.run_host(["pair", "status", "work-foo", "--current"], env_r).returncode, 0)

            # I4: retry on blocked pair preserves exit 2; retry on exited pair fails closed; list sees blocked non-OSC pane
            r_blk_retry = self.run_host(["pair", "open", "work-blk", "--cwd", str(tmp_path), "--runner", "agy", "--json"], env_r)
            self.assertEqual(r_blk_retry.returncode, 2, r_blk_retry.stdout + r_blk_retry.stderr)
            self.assertTrue(json.loads(r_blk_retry.stdout)["already_open"])
            r_ex_retry = self.run_host(["pair", "open", "work-ex", "--cwd", str(tmp_path), "--runner", "agy"], env_r)
            self.assertNotEqual(r_ex_retry.returncode, 0)
            self.assertIn("exited", r_ex_retry.stderr)
            ls_items = json.loads(self.run_host(["list", "--json"], env_r).stdout)
            bp_item = next(i for i in ls_items if i["pane_id"] == "block:bp")
            self.assertEqual(bp_item["state"], "blocked")

            # I5: unfocused already-split Rex window (0.5 * 220 = 110 < 160) skips cleanly
            r_i5 = json.loads(
                self.run_host(["pair", "open", "work-half", "--cwd", str(tmp_path), "--runner", "agy", "--on-narrow", "skip", "--json"], env_r).stdout
            )
            self.assertEqual(r_i5["status"], "skipped")
            self.assertEqual(r_i5["cols"], 110)

            # B2, B6, I3, N1 on Herdr (real Herdr 0.9.5 schema: AgentInfo has NO tab_label, TabInfo via tab list)
            h_mode = tmp_path / "h_mode.txt"
            h_mode.write_text("schema_ok", encoding="utf-8")
            h_log = tmp_path / "h_reg.log"
            mock_h = tmp_path / "mock-h-reg"
            mock_h.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\nfrom pathlib import Path\n"
                f"mf = Path({str(h_mode)!r}); lf = Path({str(h_log)!r})\n"
                "args = sys.argv[1:]\n"
                "with lf.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "mode = mf.read_text().strip()\n"
                "agents = [\n"
                "    {'name': 'work-foo', 'agent': 'claude', 'agent_status': 'idle', 'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "    {'name': 'pair-foo', 'agent': 'agy', 'agent_status': 'idle', 'pane_id': 'w1:p2', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "    {'name': 'work-test', 'agent': 'codex', 'agent_status': 'idle', 'pane_id': 'w1:p5', 'tab_id': 'w1:t5', 'workspace_id': 'w1'},\n"
                "]\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    if mode == 'get_fail': sys.exit(1)\n"
                "    f = next((a for a in agents if a['name'] == args[2] or a['pane_id'] == args[2]), None)\n"
                "    if not f: sys.exit(1)\n"
                "    print(json.dumps({'result': {'agent': f}}))\n"
                "elif args[:2] == ['agent', 'list']:\n"
                "    if mode == 'list_fail': sys.exit(1)\n"
                "    print(json.dumps({'result': {'agents': agents}}))\n"
                "elif args[:2] == ['tab', 'list']:\n"
                "    if mode == 'list_fail': sys.exit(1)\n"
                "    print(json.dumps({'result': {'tabs': [\n"
                "        {'tab_id': 'w1:t1', 'workspace_id': 'w1', 'label': 'work:foo', 'pane_count': 2},\n"
                "        {'tab_id': 'w1:t5', 'workspace_id': 'w1', 'label': 'work:test', 'pane_count': 1},\n"
                "    ]}}))\n"
                "elif args[:2] == ['pane', 'list']:\n"
                "    if mode == 'list_fail': sys.exit(1)\n"
                "    print(json.dumps({'result': {'panes': [\n"
                "        {'pane_id': 'w1:p1', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "        {'pane_id': 'w1:p2', 'tab_id': 'w1:t1', 'workspace_id': 'w1'},\n"
                "        {'pane_id': 'w1:p5', 'tab_id': 'w1:t5', 'workspace_id': 'w1'},\n"
                "    ]}}))\n"
                "elif args[:2] == ['pane', 'layout']:\n"
                "    print(json.dumps({'result': {'layout': {'tab_id': 'w1:t1', 'workspace_id': 'w1', 'panes': [{'pane_id': 'w1:p1', 'rect': {'width': 220, 'height': 50}}]}}}))\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_h.chmod(mock_h.stat().st_mode | stat.S_IXUSR)
            env_h = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_TAB_ID": "w1:t1", "HERDR_PANE_ID": "w1:p1", "HERDR_BIN": str(mock_h)}

            # B6: real Herdr 0.9.5 schema (no tab_label on AgentInfo) + work:test not hijacked by HERDR_TAB_ID_RE
            st_h = json.loads(self.run_host(["pair", "status", "work:foo", "--workspace", "w1", "--json"], env_h).stdout)
            self.assertTrue(st_h["open"])
            self.assertEqual(st_h["pane_id"], "w1:p2")
            cl_wt = self.run_host(["close", "work:test", "--workspace", "w1", "--json"], env_h)
            self.assertEqual(cl_wt.returncode, 0, cl_wt.stderr)
            self.assertEqual(json.loads(cl_wt.stdout), {"host": "herdr", "closed": "w1:t5", "scope": "tab"})

            # B2: when discovery fails, pair close pair-foo and close work-foo NEVER widen to tab close!
            h_mode.write_text("list_fail", encoding="utf-8")
            pcl_fail = json.loads(self.run_host(["pair", "close", "pair-foo", "--dry-run", "--json"], env_h).stdout)
            self.assertIn("pane close w1:p2", pcl_fail["planned_commands"][0])
            cl_wf_fail = json.loads(self.run_host(["close", "work-foo", "--json"], env_h).stdout)
            self.assertEqual(cl_wf_fail, {"host": "herdr", "closed": "w1:p1", "scope": "pane"})

            # B2: when agent get fails transiently, synthetic name must NOT match as tab label!
            h_mode.write_text("get_fail", encoding="utf-8")
            r_gf = self.run_host(["close", "pair-foo"], env_h)
            self.assertNotEqual(r_gf.returncode, 0)
            h_mode.write_text("schema_ok", encoding="utf-8")

            # I3: Herdr --current --workspace w2 from w1:p1 must fail closed
            r_ws_bad = self.run_host(["pair", "open", "--current", "--workspace", "w2", "--cwd", str(tmp_path), "--runner", "agy", "--cols", "210"], env_h)
            self.assertNotEqual(r_ws_bad.returncode, 0)

            # N1: Herdr --ratio 35 inverts to left_ratio 0.65
            r_h35 = json.loads(
                self.run_host(["pair", "open", "work-foo", "--cwd", str(tmp_path), "--runner", "agy", "--ratio", "35", "--dry-run", "--json"], env_h).stdout
            )
            self.assertIn("--ratio 0.65", r_h35["planned_commands"][0])

    def test_rex_wait_working_then_settled_immediate_on_blocked_error_exited(self) -> None:
        """Regression test for _wait_on_stream: working-then-settled wakes immediately on blocked/error/exited."""
        cases = [
            # (initial_state, events_list, expected_state, expected_rc)
            ("blocked", [], "blocked", 2),
            ("error", [], "error", 0),
            ("exited", [], "exited", 0),
            ("idle", [("blocked", "t1")], "blocked", 2),
            ("idle", [("error", "t1")], "error", 0),
            ("idle", [("exited", "t1")], "exited", 0),
            ("idle", [("working", "t1"), ("blocked", "t2")], "blocked", 2),
            ("working", [("error", "t2")], "error", 0),
        ]
        for idx, (init_state, ev_seq, exp_state, exp_rc) in enumerate(cases):
            with self.subTest(case=idx, init_state=init_state, ev_seq=ev_seq):
                with tempfile.TemporaryDirectory() as tmp:
                    mock_rex = Path(tmp) / "mock-rex"
                    mock_rex.write_text(
                        "#!/usr/bin/env python3\n"
                        "import json, sys, time\n"
                        "args = sys.argv[1:]\n"
                        "if args[:2] == ['window', 'ls']:\n"
                        "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                        "'label': 'work:foo', 'focused_block_id': 'block:b2', "
                        "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                        "    sys.exit(0)\n"
                        "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                        f"    print(json.dumps({{'records': [{{'state': {init_state!r}, 'app': 'claude', 'updated_at': 't0'}}]}}))\n"
                        "    sys.exit(0)\n"
                        "if args[:1] == ['capture']:\n"
                        "    print('ready prompt')\n"
                        "    sys.exit(0)\n"
                        "if args[:1] == ['events']:\n"
                        f"    for st, upd in {ev_seq!r}:\n"
                        "        time.sleep(0.03)\n"
                        "        sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {\n"
                        "            'type': 'block_event', 'payload': {'block_id': 'block:b2', 'name': 'program_status_changed',\n"
                        "            'payload': {'record': {'state': st, 'updated_at': upd}}}}}}) + '\\n')\n"
                        "        sys.stdout.flush()\n"
                        "    time.sleep(3.0)\n"
                        "    sys.exit(0)\n"
                        "sys.exit(0)\n",
                        encoding="utf-8",
                    )
                    mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
                    env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}
                    res = self.run_host(
                        ["wait", "work-foo", "--until", "working-then-settled", "--settle-debounce", "45", "--timeout", "1500", "--json"],
                        env,
                    )
                    self.assertEqual(res.returncode, exp_rc, res.stdout + res.stderr)
                    self.assertEqual(json.loads(res.stdout)["state"], exp_state)

    def test_rex_wait_trust_dialog_blocks_false_idle_and_non_osc_bracketed_paste_ready(self) -> None:
        """Regression test for _wait_on_stream: trust dialog guard and non-OSC bracketed_paste readiness."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cap_file = tmp_path / "capture.txt"
            fg_file = tmp_path / "fg.txt"
            osc_file = tmp_path / "osc.txt"
            paste_file = tmp_path / "paste.txt"
            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "from pathlib import Path\n"
                f"cap_file = Path({str(cap_file)!r})\n"
                f"fg_file = Path({str(fg_file)!r})\n"
                f"osc_file = Path({str(osc_file)!r})\n"
                f"paste_file = Path({str(paste_file)!r})\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                "'label': 'work:foo', 'focused_block_id': 'block:b2', "
                "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call']:\n"
                "    m = args[-1]\n"
                "    if m == 'program_status':\n"
                "        st = osc_file.read_text(encoding='utf-8').strip()\n"
                "        recs = [{'state': st, 'app': fg_file.read_text(encoding='utf-8').strip(), 'updated_at': 't0'}] if st else []\n"
                "        print(json.dumps({'records': recs}))\n"
                "    elif m == 'process':\n"
                "        fg = fg_file.read_text(encoding='utf-8').strip()\n"
                "        print(json.dumps({'last_exit': None, 'foreground': {'name': fg, 'pid': 123}}))\n"
                "    elif m == 'modes':\n"
                "        is_set = paste_file.read_text(encoding='utf-8').strip() == '1'\n"
                "        print(json.dumps({'modes': [{'name': 'bracketed_paste', 'set': is_set}]}))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['capture']:\n"
                "    print(cap_file.read_text(encoding='utf-8'))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['events']:\n"
                "    time.sleep(3.0)\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_PASTE_SETTLE_SEC": "0.05",
            }

            trust_txt = "Do you trust the files in this folder?\nYes, proceed\n"
            ready_txt = "ready prompt >\n"

            # 1. OSC runner showing program_status=idle while trust dialog is on screen must NOT false-return idle
            osc_file.write_text("idle", encoding="utf-8")
            fg_file.write_text("claude", encoding="utf-8")
            paste_file.write_text("1", encoding="utf-8")
            cap_file.write_text(trust_txt, encoding="utf-8")

            r_block_idle = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "250"], env)
            self.assertNotEqual(r_block_idle.returncode, 0, "Should time out instead of returning false idle on trust dialog")

            # 2. Same state with --until settled returns blocked (exit 2) immediately
            r_settled_blk = self.run_host(["wait", "work-foo", "--until", "settled", "--timeout", "1000", "--json"], env)
            self.assertEqual(r_settled_blk.returncode, 2, r_settled_blk.stdout + r_settled_blk.stderr)
            self.assertEqual(json.loads(r_settled_blk.stdout)["state"], "blocked")

            # 3. Once trust dialog clears on OSC runner (still idle, no new OSC event), --until idle returns idle
            import threading
            def _clear_later(delay: float) -> None:
                import time as _t
                _t.sleep(delay)
                cap_file.write_text(ready_txt, encoding="utf-8")

            t = threading.Thread(target=_clear_later, args=(0.12,), daemon=True)
            t.start()
            r_osc_ok = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "2000", "--json"], env)
            t.join(timeout=1.0)
            self.assertEqual(r_osc_ok.returncode, 0, r_osc_ok.stdout + r_osc_ok.stderr)
            self.assertEqual(json.loads(r_osc_ok.stdout)["state"], "idle")

            # 4. Non-OSC runner (codex, no program_status): waits while trust dialog visible, then ready via bracketed_paste
            osc_file.write_text("", encoding="utf-8")
            fg_file.write_text("codex", encoding="utf-8")
            paste_file.write_text("1", encoding="utf-8")
            cap_file.write_text(trust_txt, encoding="utf-8")

            r_codex_still_blocked = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "250"], env)
            self.assertNotEqual(r_codex_still_blocked.returncode, 0)

            t2 = threading.Thread(target=_clear_later, args=(0.12,), daemon=True)
            t2.start()
            r_codex_ready = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "2000", "--json"], env)
            t2.join(timeout=1.0)
            self.assertEqual(r_codex_ready.returncode, 0, r_codex_ready.stdout + r_codex_ready.stderr)
            self.assertEqual(json.loads(r_codex_ready.stdout)["state"], "idle")

            # 5. Non-OSC runner (cursor) does NOT report ready while bracketed_paste is False
            fg_file.write_text("cursor", encoding="utf-8")
            paste_file.write_text("0", encoding="utf-8")
            cap_file.write_text(ready_txt, encoding="utf-8")
            r_cursor_not_ready = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "250"], env)
            self.assertNotEqual(r_cursor_not_ready.returncode, 0)

            # 6. OSC runner (claude) with empty OSC records does NOT trigger non-OSC bracketed_paste fallback
            fg_file.write_text("claude", encoding="utf-8")
            paste_file.write_text("1", encoding="utf-8")
            cap_file.write_text(ready_txt, encoding="utf-8")
            r_claude_no_osc = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "250"], env)
            self.assertNotEqual(r_claude_no_osc.returncode, 0)

            # 7. S01: plain shell (zsh) or empty foreground does NOT trigger non-OSC bracketed_paste readiness
            for non_runner in ("zsh", ""):
                fg_file.write_text(non_runner, encoding="utf-8")
                paste_file.write_text("1", encoding="utf-8")
                cap_file.write_text(ready_txt, encoding="utf-8")
                r_sh = self.run_host(["wait", "work-foo", "--until", "idle", "--timeout", "220"], env)
                self.assertNotEqual(r_sh.returncode, 0, f"foreground={non_runner!r} must not return idle via paste mode")

    def test_rex_wait_b05_already_exited_no_osc_and_codex_startup_idle_race(self) -> None:
        """Regression tests for B05 (already-exited non-OSC pane) and live Codex startup idle race."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 1. B05: kept-open non-OSC pane whose process already exited (last_exit=1, records=[]) with open stream
            mock_exited = tmp_path / "mock-rex-exited"
            mock_exited.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                "'label': 'work:foo', 'focused_block_id': 'block:b2', "
                "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': []}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                "    print(json.dumps({'last_exit': 1, 'foreground': None}))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['events']:\n"
                "    time.sleep(3.0)\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_exited.chmod(mock_exited.stat().st_mode | stat.S_IXUSR)
            r_ex = self.run_host(
                ["wait", "work-foo", "--until", "working-then-settled", "--timeout", "1000", "--json"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_exited)},
            )
            self.assertEqual(r_ex.returncode, 0, r_ex.stdout + r_ex.stderr)
            self.assertEqual(json.loads(r_ex.stdout)["state"], "exited")

            # 2. Codex startup initial idle race: before_ps=None, then events emit startup idle -> working -> done
            report_p = tmp_path / "report.md"
            sent_p = tmp_path / "sent.flag"
            mock_codex = tmp_path / "mock-rex-codex"
            mock_codex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "from pathlib import Path\n"
                f"rp = Path({str(report_p)!r})\n"
                f"sp = Path({str(sent_p)!r})\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                "'label': 'rev:codex', 'focused_block_id': 'block:b2', "
                "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'rev-codex'}]}]}]}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': []}))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['capture']:\n"
                "    print('codex ready >')\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['send']:\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['send-key']:\n"
                "    sp.write_text('1', encoding='utf-8')\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['events']:\n"
                "    def emit(st, upd):\n"
                "        sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {\n"
                "            'type': 'block_event', 'payload': {'block_id': 'block:b2', 'name': 'program_status_changed',\n"
                "            'payload': {'record': {'state': st, 'updated_at': upd}}}}}}) + '\\n')\n"
                "        sys.stdout.flush()\n"
                "    while not sp.exists():\n"
                "        time.sleep(0.01)\n"
                "    emit('idle', 't0_startup')\n"
                "    time.sleep(0.08)\n"
                "    emit('working', 't1_work')\n"
                "    time.sleep(0.08)\n"
                "    rp.write_text('complete report\\n', encoding='utf-8')\n"
                "    emit('done', 't2_done')\n"
                "    time.sleep(2.0)\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_codex.chmod(mock_codex.stat().st_mode | stat.S_IXUSR)
            r_cx = self.run_host(
                ["send", "rev-codex", "review prompt", "--wait", "--report-file", str(report_p), "--timeout", "2000", "--json"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_codex), "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r_cx.returncode, 0, r_cx.stdout + r_cx.stderr)
            self.assertEqual(json.loads(r_cx.stdout)["state"], "done")
            self.assertTrue(report_p.is_file())

            # 3. Startup idle race with working(t1) post-send snapshot + older queued idle(t0) -> working(t1) -> done(t2)
            report_p2 = tmp_path / "report2.md"
            sent_p2 = tmp_path / "sent2.flag"
            mock_codex_snap = tmp_path / "mock-rex-codex-snap"
            mock_codex_snap.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "from pathlib import Path\n"
                f"rp = Path({str(report_p2)!r})\n"
                f"sp = Path({str(sent_p2)!r})\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                "'label': 'rev:codex', 'focused_block_id': 'block:b2', "
                "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'rev-codex'}]}]}]}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    if not sp.exists():\n"
                "        print(json.dumps({'records': []}))\n"
                "    else:\n"
                "        print(json.dumps({'records': [{'state': 'working', 'app': 'codex', 'updated_at': 't1'}]}))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['capture']:\n"
                "    print('codex ready >')\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['send']:\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['send-key']:\n"
                "    sp.write_text('1', encoding='utf-8')\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['events']:\n"
                "    def emit(st, upd):\n"
                "        sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {\n"
                "            'type': 'block_event', 'payload': {'block_id': 'block:b2', 'name': 'program_status_changed',\n"
                "            'payload': {'record': {'state': st, 'updated_at': upd}}}}}}) + '\\n')\n"
                "        sys.stdout.flush()\n"
                "    while not sp.exists():\n"
                "        time.sleep(0.01)\n"
                "    emit('idle', 't0')\n"
                "    time.sleep(0.05)\n"
                "    emit('working', 't1')\n"
                "    time.sleep(0.05)\n"
                "    rp.write_text('complete report\\n', encoding='utf-8')\n"
                "    emit('done', 't2')\n"
                "    time.sleep(2.0)\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mock_codex_snap.chmod(mock_codex_snap.stat().st_mode | stat.S_IXUSR)
            r_cx2 = self.run_host(
                ["send", "rev-codex", "review prompt", "--wait", "--report-file", str(report_p2), "--timeout", "2000", "--json"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_codex_snap), "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r_cx2.returncode, 0, r_cx2.stdout + r_cx2.stderr)
            self.assertEqual(json.loads(r_cx2.stdout)["state"], "done")
            self.assertTrue(report_p2.is_file())

            # 4. B05 R2: Plain settled wait with transient first process failure ({} -> last_exit=1), with & without report
            for with_rep in (False, True):
                with self.subTest(settled_exit_with_report=with_rep):
                    proc_cnt = tmp_path / f"pcnt_{with_rep}.txt"
                    proc_cnt.write_text("0", encoding="utf-8")
                    rep_ex = tmp_path / f"rep_ex_{with_rep}.md"
                    if with_rep:
                        rep_ex.write_text("partial report\n", encoding="utf-8")
                    mock_tr = tmp_path / f"mock-rex-tr-{with_rep}"
                    mock_tr.write_text(
                        "#!/usr/bin/env python3\n"
                        "import json, sys, time\n"
                        "from pathlib import Path\n"
                        f"cf = Path({str(proc_cnt)!r})\n"
                        "args = sys.argv[1:]\n"
                        "if args[:2] == ['window', 'ls']:\n"
                        "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w2', "
                        "'label': 'work:foo', 'focused_block_id': 'block:b2', "
                        "'layers': [{'blocks': [{'block_id': 'block:b2', 'label': 'work-foo'}]}]}]}))\n"
                        "    sys.exit(0)\n"
                        "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                        "    print(json.dumps({'records': []}))\n"
                        "    sys.exit(0)\n"
                        "if args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                        "    n = int(cf.read_text()) + 1\n"
                        "    cf.write_text(str(n))\n"
                        "    if n == 1:\n"
                        "        sys.exit(1)\n"
                        "    print(json.dumps({'last_exit': 1, 'foreground': None}))\n"
                        "    sys.exit(0)\n"
                        "if args[:1] == ['events']:\n"
                        "    time.sleep(3.0)\n"
                        "    sys.exit(0)\n"
                        "sys.exit(0)\n",
                        encoding="utf-8",
                    )
                    mock_tr.chmod(mock_tr.stat().st_mode | stat.S_IXUSR)
                    cmd = ["wait", "work-foo", "--until", "settled", "--timeout", "1500", "--json"]
                    if with_rep:
                        cmd.extend(["--report-file", str(rep_ex)])
                    r_tr = self.run_host(
                        cmd,
                        {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_tr), "BSTACK_REPORT_SETTLE_SEC": "0"},
                    )
                    self.assertEqual(r_tr.returncode, 0, r_tr.stdout + r_tr.stderr)
                    self.assertEqual(json.loads(r_tr.stdout)["state"], "exited")

    def test_herdr_wait_protocol_22_strict_blocked_debounce_and_rejected_error(self) -> None:
        """Regression tests for B1: Herdr 0.9.5 valid --until set and non-timeout error propagation."""
        def _make_strict_herdr(path: Path, mode: str, calls_file: Path) -> None:
            path.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"cf = Path({str(calls_file)!r})\n"
                "calls = cf.read_text().splitlines() if cf.exists() else []\n"
                "args = sys.argv[1:]\n"
                "calls.append(' '.join(args))\n"
                "cf.write_text('\\n'.join(calls) + '\\n')\n"
                "VALID = {'idle', 'working', 'blocked', 'done', 'unknown'}\n"
                "if args[:2] == ['agent', 'wait']:\n"
                "    for i, tok in enumerate(args):\n"
                "        if tok == '--until' and i + 1 < len(args):\n"
                "            if args[i + 1] not in VALID:\n"
                "                sys.stderr.write(f'invalid agent status: {args[i + 1]}\\n')\n"
                "                sys.exit(2)\n"
                f"    mode = {mode!r}\n"
                "    has_to = '--timeout' in args\n"
                "    if mode == 'blocked_before_work':\n"
                "        print(json.dumps({'result': {'agent': {'agent_status': 'blocked'}}}))\n"
                "        sys.exit(0)\n"
                "    if mode == 'blocked_during_debounce':\n"
                "        st = 'blocked' if has_to else 'done'\n"
                "        print(json.dumps({'result': {'agent': {'agent_status': st}}}))\n"
                "        sys.exit(0)\n"
                "    if mode == 'genuine_timeout':\n"
                "        if has_to:\n"
                "            sys.stderr.write('wait timed out\\n')\n"
                "            sys.exit(1)\n"
                "        print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "        sys.exit(0)\n"
                "    if mode == 'rejected_debounce':\n"
                "        if has_to:\n"
                "            sys.stderr.write('agent not found: work-a\\n')\n"
                "            sys.exit(2)\n"
                "        print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "        sys.exit(0)\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            path.chmod(path.stat().st_mode | stat.S_IXUSR)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 1. Blocked before work -> immediate exit 2, single call, only valid --until values
            c1 = tmp_path / "c1.txt"
            h1 = tmp_path / "h1"
            _make_strict_herdr(h1, "blocked_before_work", c1)
            r1 = self.run_host(
                ["wait", "work-a", "--until", "working-then-settled", "--settle-debounce", "45", "--json"],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(h1)},
            )
            self.assertEqual(r1.returncode, 2, r1.stdout + r1.stderr)
            self.assertEqual(json.loads(r1.stdout)["state"], "blocked")
            logged1 = c1.read_text().splitlines()
            self.assertEqual(len(logged1), 1, logged1)
            self.assertNotIn("--until error", logged1[0])

            # 2. Blocked during debounce -> immediate exit 2
            c2 = tmp_path / "c2.txt"
            h2 = tmp_path / "h2"
            _make_strict_herdr(h2, "blocked_during_debounce", c2)
            r2 = self.run_host(
                ["wait", "work-a", "--until", "settled", "--settle-debounce", "15", "--json"],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(h2)},
            )
            self.assertEqual(r2.returncode, 2, r2.stdout + r2.stderr)
            self.assertEqual(json.loads(r2.stdout)["state"], "blocked")

            # 3. Genuine timeout during debounce -> succeeds with idle
            c3 = tmp_path / "c3.txt"
            h3 = tmp_path / "h3"
            _make_strict_herdr(h3, "genuine_timeout", c3)
            r3 = self.run_host(
                ["wait", "work-a", "--until", "settled", "--settle-debounce", "0.2", "--json"],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(h3)},
            )
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            self.assertEqual(json.loads(r3.stdout)["state"], "idle")

            # 4. Rejected command during debounce (rc=2) -> must fail loudly, NEVER skip debounce silently
            c4 = tmp_path / "c4.txt"
            h4 = tmp_path / "h4"
            _make_strict_herdr(h4, "rejected_debounce", c4)
            r4 = self.run_host(
                ["wait", "work-a", "--until", "settled", "--settle-debounce", "15", "--json"],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(h4)},
            )
            self.assertNotEqual(r4.returncode, 0, r4.stdout + r4.stderr)
            self.assertIn("agent not found", r4.stderr)

    def test_transcript_claude_pid_exact_and_herdr_agent_session_and_cwd_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            work_dir = tmp_path / "worktrees" / "demo_repo" / "feat_a"
            work_dir.mkdir(parents=True)
            resolved_wd = str(work_dir.resolve())
            enc_dir = re.sub(r"[^A-Za-z0-9-]", "-", resolved_wd)
            proj_dir = fake_home / ".claude" / "projects" / enc_dir
            proj_dir.mkdir(parents=True)
            sess_dir = fake_home / ".claude" / "sessions"
            sess_dir.mkdir(parents=True)

            # Exact PID-mapped transcript (older mtime than decoy)
            exact_jsonl = proj_dir / "sess-exact.jsonl"
            exact_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "user", "cwd": resolved_wd, "isSidechain": False, "message": {"content": "<system-reminder>ignore</system-reminder>\nFirst question"}}),
                    json.dumps({"type": "assistant", "cwd": resolved_wd, "isSidechain": False, "message": {"content": [{"type": "thinking", "thinking": "hidden"}, {"type": "text", "text": "First answer"}]}}),
                    json.dumps({"type": "assistant", "cwd": resolved_wd, "isSidechain": True, "message": {"content": [{"type": "text", "text": "Sidechain noise"}]}}),
                    json.dumps({"type": "user", "cwd": resolved_wd, "isMeta": True, "message": {"content": "Meta noise"}}),
                    json.dumps({"type": "user", "cwd": resolved_wd, "isSidechain": False, "message": {"content": [{"type": "tool_result", "content": "huge tool blob"}]}}),
                    "{malformed json line",
                    json.dumps({"type": "user", "cwd": resolved_wd, "isSidechain": False, "message": {"content": "Approve tickets 1..7"}}),
                    json.dumps({"type": "assistant", "cwd": resolved_wd, "isSidechain": False, "message": {"content": [{"type": "text", "text": "Implementation has started on Ticket 01."}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(exact_jsonl, (1700000000, 1700000000))

            # Newer decoy session in the same directory
            decoy_jsonl = proj_dir / "sess-newer.jsonl"
            decoy_jsonl.write_text(
                json.dumps({"type": "assistant", "cwd": resolved_wd, "isSidechain": False, "message": {"content": [{"type": "text", "text": "Newer CWD session reply"}]}}) + "\n",
                encoding="utf-8",
            )
            os.utime(decoy_jsonl, (1800000000, 1800000000))
            # Subagent file even newer — must be excluded on CWD fallback
            sub_jsonl = proj_dir / "agent-sub1.jsonl"
            sub_jsonl.write_text(
                json.dumps({"type": "assistant", "cwd": resolved_wd, "isSidechain": False, "message": {"content": [{"type": "text", "text": "Agent subfile noise"}]}}) + "\n",
                encoding="utf-8",
            )
            os.utime(sub_jsonl, (1900000000, 1900000000))

            (sess_dir / "42424.json").write_text(
                json.dumps({"pid": 42424, "sessionId": "sess-exact", "cwd": resolved_wd}),
                encoding="utf-8",
            )

            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:feat', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-feat'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                f"    print(json.dumps({{'child': {{'pid': 42424, 'name': 'claude', 'cwd': {resolved_wd!r}}}, "
                "'foreground': {'pid': 99999, 'name': 'pytest'}}))\n"
                "elif args[:1] == ['capture']:\n"
                "    print('scrolled up screen tail\\n1 new message (click) ↓')\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            r_rex = self.run_host(
                ["read", "work-feat", "--mode", "transcript", "--turns", "2"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "HOME": str(fake_home)},
            )
            self.assertEqual(r_rex.returncode, 0, r_rex.stdout + r_rex.stderr)
            self.assertIn("runner=claude file=sess-exact.jsonl showing=2/4 turns", r_rex.stdout)
            self.assertIn("Approve tickets 1..7", r_rex.stdout)
            self.assertIn("Implementation has started on Ticket 01.", r_rex.stdout)
            self.assertNotIn("Sidechain noise", r_rex.stdout)
            self.assertNotIn("Meta noise", r_rex.stdout)
            self.assertNotIn("Newer CWD session reply", r_rex.stdout)

            # Herdr protocol-22 agent_session (I1) pins exact session despite newer decoy
            mock_herdr_ref = tmp_path / "mock-herdr-ref"
            mock_herdr_ref.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['agent', 'get']:\n"
                f"    print(json.dumps({{'result': {{'agent': {{'name': 'work-feat', 'agent': 'claude', 'cwd': {resolved_wd!r}, "
                "'agent_status': 'done', 'agent_session': {'source': 'hook', 'agent': 'claude', 'kind': 'id', 'value': 'sess-exact'}}}}))\n"
                "elif args[:2] == ['agent', 'read']:\n"
                "    print('herdr fallback screen')\n",
                encoding="utf-8",
            )
            mock_herdr_ref.chmod(mock_herdr_ref.stat().st_mode | stat.S_IXUSR)
            r_href = self.run_host(
                ["read", "work-feat", "--mode", "transcript", "--turns", "2"],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr_ref), "HOME": str(fake_home)},
            )
            self.assertEqual(r_href.returncode, 0, r_href.stdout + r_href.stderr)
            self.assertIn("file=sess-exact.jsonl", r_href.stdout)
            self.assertIn("Implementation has started on Ticket 01.", r_href.stdout)

            # Herdr without session_ref in an AMBIGUOUS 2-session CWD must fail closed to screen (B2)
            mock_herdr_amb = tmp_path / "mock-herdr-amb"
            mock_herdr_amb.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    print(json.dumps({'result': {'agent': {'name': 'work-feat', 'agent': 'claude', 'agent_status': 'done'}}}))\n"
                "elif args[:2] == ['agent', 'read']:\n"
                "    print('herdr fallback screen')\n",
                encoding="utf-8",
            )
            mock_herdr_amb.chmod(mock_herdr_amb.stat().st_mode | stat.S_IXUSR)
            r_hamb = self.run_host(
                ["read", "work-feat", "--mode", "transcript", "--turns", "2", "--cwd", str(work_dir)],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr_amb), "HOME": str(fake_home)},
            )
            self.assertEqual(r_hamb.returncode, 0, r_hamb.stdout + r_hamb.stderr)
            self.assertIn("[transcript unavailable (ambiguous:", r_hamb.stdout)
            self.assertIn("herdr fallback screen", r_hamb.stdout)

            # Single unambiguous Claude file in CWD succeeds (still ignoring agent-sub1.jsonl)
            exact_jsonl.unlink()
            r_hsingle = self.run_host(
                ["read", "work-feat", "--mode", "transcript", "--turns", "2", "--cwd", str(work_dir)],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr_amb), "HOME": str(fake_home)},
            )
            self.assertEqual(r_hsingle.returncode, 0, r_hsingle.stdout + r_hsingle.stderr)
            self.assertIn("file=sess-newer.jsonl", r_hsingle.stdout)
            self.assertNotIn("Agent subfile noise", r_hsingle.stdout)

    def test_transcript_codex_pid_subagent_scaffold_mixed_and_cwd_ambiguity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            work_dir = tmp_path / "wt-p2"
            work_dir.mkdir()
            resolved_wd = str(work_dir.resolve())
            sdir = fake_home / ".codex" / "sessions" / "2026" / "12" / "18"
            sdir.mkdir(parents=True)

            guard_jsonl = sdir / "rollout-guard.jsonl"
            guard_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": resolved_wd, "source": {"subagent": {"other": "guardian"}}}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Guardian subagent output"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(guard_jsonl, (1900000000, 1900000000))

            # Newer eligible concurrent reviewer rollout in the same CWD (B2 + PID test hardening)
            reviewer_jsonl = sdir / "rollout-reviewer.jsonl"
            reviewer_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": resolved_wd, "source": "cli"}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Concurrent reviewer transcript"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(reviewer_jsonl, (1950000000, 1950000000))

            # Main rollout: bare # AGENTS.md instructions (I6), mixed response_item + mirrored & newer event_msg (I6)
            main_jsonl = sdir / "rollout-main.jsonl"
            main_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": resolved_wd, "source": "cli", "pad": "x" * 70000}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md instructions\nsetup block"}]}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md instructions for /tmp\nrules"}]}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>...</environment_context>"}]}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Please check AGENTS.md rules for P2"}]}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "All 3 review groups passed with zero blockers."}]}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "All 3 review groups passed with zero blockers."}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "Newer event-only follow-up note."}}),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(main_jsonl, (1800000000, 1800000000))

            pid_log = tmp_path / "lsof_pid.txt"
            mock_lsof = tmp_path / "mock-lsof"
            mock_lsof.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                f"open({str(pid_log)!r}, 'w').write(' '.join(sys.argv[1:]))\n"
                "if '55712' in sys.argv:\n"
                f"    print('n{guard_jsonl}')\n"
                f"    print('n{main_jsonl}')\n",
                encoding="utf-8",
            )
            mock_lsof.chmod(mock_lsof.stat().st_mode | stat.S_IXUSR)

            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:p2', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-p2'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                f"    print(json.dumps({{'child': {{'pid': 55712, 'name': 'codex', 'cwd': {resolved_wd!r}}}}}))\n"
                "elif args[:1] == ['capture']:\n"
                "    print('codex screen fallback')\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)

            r_cx = self.run_host(
                ["read", "work-p2", "--mode", "transcript", "--turns", "4"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(mock_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_cx.returncode, 0, r_cx.stdout + r_cx.stderr)
            self.assertIn("-p 55712", pid_log.read_text(encoding="utf-8"))
            self.assertIn("runner=codex file=rollout-main.jsonl showing=3/3 turns", r_cx.stdout)
            self.assertIn("Please check AGENTS.md rules for P2", r_cx.stdout)
            self.assertIn("All 3 review groups passed with zero blockers.", r_cx.stdout)
            self.assertIn("Newer event-only follow-up note.", r_cx.stdout)
            self.assertEqual(r_cx.stdout.count("All 3 review groups passed with zero blockers."), 1)
            self.assertNotIn("Guardian subagent output", r_cx.stdout)
            self.assertNotIn("Concurrent reviewer transcript", r_cx.stdout)
            self.assertNotIn("setup block", r_cx.stdout)

            # With empty lsof and TWO same-CWD non-subagent rollouts -> must fail closed to screen (B2)
            empty_lsof = tmp_path / "empty-lsof"
            empty_lsof.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            empty_lsof.chmod(empty_lsof.stat().st_mode | stat.S_IXUSR)
            r_amb = self.run_host(
                ["read", "work-p2", "--mode", "transcript", "--turns", "2"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(empty_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_amb.returncode, 0, r_amb.stdout + r_amb.stderr)
            self.assertIn("[transcript unavailable (ambiguous:", r_amb.stdout)
            self.assertIn("codex screen fallback", r_amb.stdout)

            # With only 1 non-subagent rollout (event_msg only) + CWD fallback -> succeeds
            main_jsonl.unlink()
            reviewer_jsonl.unlink()
            legacy_jsonl = sdir / "rollout-legacy.jsonl"
            legacy_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": resolved_wd, "source": "cli"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "Legacy user prompt"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "Legacy assistant answer"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            r_leg = self.run_host(
                ["read", "work-p2", "--mode", "transcript", "--turns", "2"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(empty_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_leg.returncode, 0, r_leg.stdout + r_leg.stderr)
            self.assertIn("file=rollout-legacy.jsonl", r_leg.stdout)
            self.assertIn("Legacy assistant answer", r_leg.stdout)

    def test_transcript_agy_shifted_full_recovery_and_ambiguity_and_safe_fallback(self) -> None:
        """Regression tests for I2 (shifted full log step+type check), B2 (multi-open ambiguity), and I5 (bool truncated_fields)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            logs_dir = fake_home / ".gemini" / "antigravity-cli" / "brain" / "conv-abc" / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            compact = logs_dir / "transcript.jsonl"
            full = logs_dir / "transcript_full.jsonl"

            # Compact has step 12 (USER_INPUT) and step 25 (PLANNER_RESPONSE truncated);
            # Full has EXTRA step 20 (GENERIC tool result) inserted at line index 1 so physical indices shift!
            compact.write_text(
                "\n".join([
                    json.dumps({"step_index": 12, "type": "USER_INPUT", "content": "<USER_REQUEST>\nCheck the diff\n</USER_REQUEST>\n<ADDITIONAL_METADATA>time</ADDITIONAL_METADATA>", "truncated_fields": True}),
                    json.dumps({"step_index": 25, "type": "PLANNER_RESPONSE", "content": "Shortened...", "truncated_fields": ["content"]}),
                ]) + "\n",
                encoding="utf-8",
            )
            full.write_text(
                "\n".join([
                    json.dumps({"step_index": 12, "type": "USER_INPUT", "content": "<USER_REQUEST>\nCheck the diff\n</USER_REQUEST>"}),
                    json.dumps({"step_index": 20, "type": "GENERIC", "content": "TOOL RESULT THAT MUST NOT BE ASSISTANT"}),
                    json.dumps({"step_index": 25, "type": "PLANNER_RESPONSE", "content": "Complete recovered AGY reply with closing recommendation."}),
                ]) + "\n",
                encoding="utf-8",
            )

            mock_lsof = tmp_path / "mock-lsof"
            mock_lsof.write_text(
                "#!/usr/bin/env python3\n"
                f"print('n{logs_dir.parent}')\n",
                encoding="utf-8",
            )
            mock_lsof.chmod(mock_lsof.stat().st_mode | stat.S_IXUSR)

            mock_rex = tmp_path / "mock-rex"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:agy', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-agy'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                "    print(json.dumps({'child': {'pid': 7777, 'name': 'agy', 'cwd': '/tmp'}}))\n"
                "elif args[:1] == ['capture']:\n"
                "    print('agy screen fallback line')\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)

            r_ok = self.run_host(
                ["read", "work-agy", "--mode", "transcript", "--turns", "4"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(mock_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertIn("runner=agy file=transcript.jsonl showing=2/2 turns", r_ok.stdout)
            self.assertIn("Check the diff", r_ok.stdout)
            self.assertNotIn("ADDITIONAL_METADATA", r_ok.stdout)
            self.assertNotIn("TOOL RESULT THAT MUST NOT BE ASSISTANT", r_ok.stdout)
            self.assertIn("Complete recovered AGY reply with closing recommendation.", r_ok.stdout)

            # Duplicate conflicting step 25 in full log -> safely retains compact text
            full.write_text(
                "\n".join([
                    json.dumps({"step_index": 25, "type": "PLANNER_RESPONSE", "content": "Conflict A"}),
                    json.dumps({"step_index": 25, "type": "PLANNER_RESPONSE", "content": "Conflict B"}),
                ]) + "\n",
                encoding="utf-8",
            )
            r_conf = self.run_host(
                ["read", "work-agy", "--mode", "transcript", "--turns", "2"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(mock_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_conf.returncode, 0, r_conf.stdout + r_conf.stderr)
            self.assertIn("Shortened...", r_conf.stdout)
            self.assertNotIn("Conflict A", r_conf.stdout)

            # Two open AGY conversations -> ambiguous -> falls back to screen (B2)
            logs_dir2 = fake_home / ".gemini" / "antigravity-cli" / "brain" / "conv-xyz" / ".system_generated" / "logs"
            logs_dir2.mkdir(parents=True)
            (logs_dir2 / "transcript.jsonl").write_text(
                json.dumps({"step_index": 0, "type": "PLANNER_RESPONSE", "content": "Other AGY session"}) + "\n",
                encoding="utf-8",
            )
            dual_lsof = tmp_path / "dual-lsof"
            dual_lsof.write_text(
                "#!/usr/bin/env python3\n"
                f"print('n{logs_dir.parent}')\n"
                f"print('n{logs_dir2.parent}')\n",
                encoding="utf-8",
            )
            dual_lsof.chmod(dual_lsof.stat().st_mode | stat.S_IXUSR)
            r_amb = self.run_host(
                ["read", "work-agy", "--mode", "transcript"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(dual_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_amb.returncode, 0, r_amb.stdout + r_amb.stderr)
            self.assertIn("[transcript unavailable (ambiguous:", r_amb.stdout)
            self.assertIn("agy screen fallback line", r_amb.stdout)

            # Without lsof match, AGY must NOT guess an unrelated conversation -> falls back to screen
            empty_lsof = tmp_path / "empty-lsof"
            empty_lsof.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            empty_lsof.chmod(empty_lsof.stat().st_mode | stat.S_IXUSR)
            r_fb = self.run_host(
                ["read", "work-agy", "--mode", "transcript"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_LSOF_BIN": str(empty_lsof), "HOME": str(fake_home)},
            )
            self.assertEqual(r_fb.returncode, 0, r_fb.stdout + r_fb.stderr)
            self.assertIn("[transcript unavailable", r_fb.stdout)
            self.assertIn("agy screen fallback line", r_fb.stdout)

    def test_transcript_fail_closed_known_missing_shell_child_malformed_and_send_if_settled(self) -> None:
        """Regression tests for B2 (known missing ID), I1 (zsh child + claude fg), I3 (--if-settled), I5 (malformed/surrogate), and N2 (symlink containment & exact max-chars)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            work_dir = tmp_path / "wt-b2"
            work_dir.mkdir()
            resolved_wd = str(work_dir.resolve())
            enc_dir = re.sub(r"[^A-Za-z0-9-]", "-", resolved_wd)
            proj_dir = fake_home / ".claude" / "projects" / enc_dir
            proj_dir.mkdir(parents=True)
            sess_dir = fake_home / ".claude" / "sessions"
            sess_dir.mkdir(parents=True)

            # 1. B2: Claude PID 101 points to missing "sess-new", while "sess-old.jsonl" exists -> must NOT return sess-old
            (proj_dir / "sess-old.jsonl").write_text(
                json.dumps({"type": "assistant", "cwd": resolved_wd, "message": {"content": [{"type": "text", "text": "OLD SESSION ANSWER"}]}}) + "\n",
                encoding="utf-8",
            )
            (sess_dir / "101.json").write_text(
                json.dumps({"pid": 101, "sessionId": "sess-new", "cwd": resolved_wd}),
                encoding="utf-8",
            )
            txt_miss, err_miss = lib.read_target_transcript(
                runner="claude", pid=101, cwd_hints=[resolved_wd], env={"HOME": str(fake_home)}
            )
            self.assertIsNone(txt_miss)
            self.assertIn("not yet created", err_miss)

            # Empty sess-new.jsonl also triggers fallback (never returns sess-old)
            (proj_dir / "sess-new.jsonl").write_text("", encoding="utf-8")
            txt_empty, err_empty = lib.read_target_transcript(
                runner="claude", pid=101, cwd_hints=[resolved_wd], env={"HOME": str(fake_home)}
            )
            self.assertIsNone(txt_empty)
            self.assertIn("no conversation turns", err_empty)
            (proj_dir / "sess-new.jsonl").unlink()

            # 2. N2: Symlink escape outside store root is rejected
            outside = tmp_path / "outside-secret.jsonl"
            outside.write_text(
                json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "SECRET"}]}}) + "\n",
                encoding="utf-8",
            )
            (proj_dir / "sess-esc.jsonl").symlink_to(outside)
            (sess_dir / "102.json").write_text(
                json.dumps({"pid": 102, "sessionId": "sess-esc", "cwd": resolved_wd}),
                encoding="utf-8",
            )
            txt_esc, _ = lib.read_target_transcript(
                runner="claude", pid=102, cwd_hints=[resolved_wd], env={"HOME": str(fake_home)}
            )
            self.assertIsNone(txt_esc)
            (proj_dir / "sess-esc.jsonl").unlink()

            # 3. I1: Rex child=zsh(15) + foreground=claude(103) must use PID 103 (not 15!)
            (proj_dir / "sess-103.jsonl").write_text(
                json.dumps({"type": "assistant", "cwd": resolved_wd, "message": {"content": [{"type": "text", "text": "FG CLAUDE 103 REPLY\ud800"}]}}) + "\n",
                encoding="utf-8",
            )
            (sess_dir / "103.json").write_text(
                json.dumps({"pid": 103, "sessionId": "sess-103", "cwd": resolved_wd}),
                encoding="utf-8",
            )
            mock_rex_fg = tmp_path / "mock-rex-fg"
            mock_rex_fg.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:fg', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-fg'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'process':\n"
                f"    print(json.dumps({{'child': {{'pid': 15, 'name': 'zsh', 'cwd': {resolved_wd!r}}}, "
                f"'foreground': {{'pid': 103, 'name': 'claude', 'cwd': {resolved_wd!r}}}}}))\n"
                "elif args[:1] == ['capture']:\n"
                "    print('fg screen fallback')\n",
                encoding="utf-8",
            )
            mock_rex_fg.chmod(mock_rex_fg.stat().st_mode | stat.S_IXUSR)
            r_fg = self.run_host(
                ["read", "work-fg", "--mode", "transcript", "--turns", "2"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex_fg), "HOME": str(fake_home)},
            )
            # Also exercises I5 lone surrogate sanitization on stdout!
            self.assertEqual(r_fg.returncode, 0, r_fg.stdout + r_fg.stderr)
            self.assertIn("file=sess-103.jsonl", r_fg.stdout)
            self.assertIn("FG CLAUDE 103 REPLY", r_fg.stdout)

            # 4. I5: Invalid raw UTF-8 in Claude PID file & JSON array from Herdr agent get fall back cleanly
            (sess_dir / "104.json").write_bytes(b"\xff\xfeinvalid")
            txt_bad_utf8, err_bad_utf8 = lib.read_target_transcript(
                runner="claude", pid=104, cwd_hints=[resolved_wd], env={"HOME": str(fake_home)}
            )
            self.assertIsNone(txt_bad_utf8)
            self.assertIn("unreadable claude session registry", err_bad_utf8)

            mock_herdr_arr = tmp_path / "mock-herdr-arr"
            mock_herdr_arr.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    print('[]')\n"
                "elif args[:2] == ['agent', 'read']:\n"
                "    print('herdr array fallback')\n",
                encoding="utf-8",
            )
            mock_herdr_arr.chmod(mock_herdr_arr.stat().st_mode | stat.S_IXUSR)
            r_arr = self.run_host(
                ["read", "work-a", "--mode", "transcript"],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr_arr), "HOME": str(fake_home)},
            )
            self.assertEqual(r_arr.returncode, 0, r_arr.stdout + r_arr.stderr)
            self.assertIn("[transcript unavailable", r_arr.stdout)
            self.assertIn("herdr array fallback", r_arr.stdout)

            # Rex capture failure surfaces non-zero error instead of silently returning empty screen (I5)
            mock_rex_cap_err = tmp_path / "mock-rex-cap-err"
            mock_rex_cap_err.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:ce', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-ce'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call']:\n"
                "    print(json.dumps({}))\n"
                "elif args[:1] == ['capture']:\n"
                "    sys.stderr.write('capture failed: block gone\\n')\n"
                "    sys.exit(1)\n",
                encoding="utf-8",
            )
            mock_rex_cap_err.chmod(mock_rex_cap_err.stat().st_mode | stat.S_IXUSR)
            r_cap_err = self.run_host(
                ["read", "work-ce", "--mode", "transcript"],
                {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex_cap_err), "HOME": str(fake_home)},
            )
            self.assertNotEqual(r_cap_err.returncode, 0)
            self.assertIn("capture failed", r_cap_err.stderr)

            # 5. I3: bstack-host send --if-settled guard on Rex (working rejected, done allowed, busy-before-enter rejected)
            send_log = tmp_path / "send_log.txt"
            state_mode = tmp_path / "state_mode.txt"
            mock_rex_send = tmp_path / "mock-rex-send"
            mock_rex_send.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"sl = Path({str(send_log)!r})\n"
                f"sm = Path({str(state_mode)!r})\n"
                "args = sys.argv[1:]\n"
                "mode = sm.read_text().strip()\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:s', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-s'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    if mode == 'flip_before_enter' and sl.exists() and 'send ' in sl.read_text():\n"
                "        st = 'working'\n"
                "    elif mode == 'flip_before_enter':\n"
                "        st = 'idle'\n"
                "    else:\n"
                "        st = mode\n"
                "    print(json.dumps({'records': [{'state': st, 'app': 'claude', 'updated_at': 't1'}]}))\n"
                "elif args[:1] == ['capture']:\n"
                "    print('clean prompt')\n"
                "elif args[:1] in (['send'], ['send-key']):\n"
                "    prev = sl.read_text() if sl.exists() else ''\n"
                "    sl.write_text(prev + ' '.join(args) + '\\n')\n",
                encoding="utf-8",
            )
            mock_rex_send.chmod(mock_rex_send.stat().st_mode | stat.S_IXUSR)
            s_env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex_send), "BSTACK_REX_SEND_DELAY": "0"}

            state_mode.write_text("working", encoding="utf-8")
            r_busy = self.run_host(["send", "work-s", "hello", "--if-settled"], s_env)
            self.assertNotEqual(r_busy.returncode, 0)
            self.assertFalse(send_log.exists())

            state_mode.write_text("done", encoding="utf-8")
            r_done = self.run_host(["send", "work-s", "hello", "--if-settled", "--json"], s_env)
            self.assertEqual(r_done.returncode, 0, r_done.stdout + r_done.stderr)
            self.assertEqual(json.loads(r_done.stdout)["submitted"], True)

            send_log.unlink()
            state_mode.write_text("flip_before_enter", encoding="utf-8")
            r_flip = self.run_host(["send", "work-s", "hello", "--if-settled"], s_env)
            self.assertNotEqual(r_flip.returncode, 0)
            self.assertIn("partial draft", r_flip.stderr)
            self.assertNotIn("send-key", send_log.read_text(encoding="utf-8"))

            # Herdr --if-settled: refuses working, allows done
            h_mode = tmp_path / "h_mode.txt"
            mock_herdr_s = tmp_path / "mock-herdr-s"
            mock_herdr_s.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"st = Path({str(h_mode)!r}).read_text().strip()\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    print(json.dumps({'result': {'agent': {'agent_status': st}}}))\n"
                "elif args[:2] == ['agent', 'prompt']:\n"
                "    print(json.dumps({'result': {'status': 'sent'}}))\n",
                encoding="utf-8",
            )
            mock_herdr_s.chmod(mock_herdr_s.stat().st_mode | stat.S_IXUSR)
            hs_env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr_s)}
            h_mode.write_text("working", encoding="utf-8")
            self.assertNotEqual(self.run_host(["send", "work-a", "hi", "--if-settled"], hs_env).returncode, 0)
            h_mode.write_text("done", encoding="utf-8")
            r_hd = self.run_host(["send", "work-a", "hi", "--if-settled", "--json"], hs_env)
            self.assertEqual(r_hd.returncode, 0, r_hd.stdout + r_hd.stderr)
            self.assertEqual(json.loads(r_hd.stdout)["submitted"], True)

    def test_rex_wait_recovery_after_blocked_snapshot(self) -> None:
        """Regression test for B3: --until working waits for real recovery after a blocked snapshot."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_rex = tmp_path / "mock-rex-rec"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:b', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-b'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': [{'state': 'blocked', 'app': 'claude', 'updated_at': 't0'}]}))\n"
                "elif args[:1] == ['events']:\n"
                "    time.sleep(0.08)\n"
                "    sys.stdout.write(json.dumps({'type': 'session_event', 'payload': {'event': {\n"
                "        'type': 'block_event', 'payload': {'block_id': 'block:b1', 'name': 'program_status_changed',\n"
                "        'payload': {'record': {'state': 'working', 'updated_at': 't1'}}}}}}) + '\\n')\n"
                "    sys.stdout.flush()\n"
                "    time.sleep(1.0)\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex)}
            r_first = self.run_host(["wait", "work-b", "--until", "working-then-settled", "--timeout", "1000", "--json"], env)
            self.assertEqual(r_first.returncode, 2)
            self.assertEqual(json.loads(r_first.stdout)["state"], "blocked")
            # Waiting specifically for --until working does NOT re-fire on blocked; it waits for recovery
            r_rec = self.run_host(["wait", "work-b", "--until", "working", "--timeout", "1000", "--json"], env)
            self.assertEqual(r_rec.returncode, 0, r_rec.stdout + r_rec.stderr)
            self.assertEqual(json.loads(r_rec.stdout)["state"], "working")

    def test_transcript_pi_cursor_ambiguity_exact_truncation_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            work_dir = tmp_path / "my_proj"
            work_dir.mkdir()
            resolved_dir = str(work_dir.resolve())

            # Pi session
            pi_enc = f"--{resolved_dir.lstrip('/').replace('/', '-')}--"
            pi_dir = fake_home / ".pi" / "agent" / "sessions" / pi_enc
            pi_dir.mkdir(parents=True)
            long_reply = "OPENING_SUMMARY " + ("middle filler " * 30) + "CLOSING_QUESTION?"
            (pi_dir / "2026-12-18_abc.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "session", "cwd": resolved_dir, "id": "abc"}),
                    json.dumps({"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": "Pi user ask"}]}}),
                    json.dumps({"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": long_reply}]}}),
                ]) + "\n",
                encoding="utf-8",
            )

            # Cursor session
            cur_enc = re.sub(r"[^A-Za-z0-9-]", "-", resolved_dir.lstrip("/"))
            cur_dir = fake_home / ".cursor" / "projects" / cur_enc / "agent-transcripts" / "uuid-1"
            cur_dir.mkdir(parents=True)
            (cur_dir / "uuid-1.jsonl").write_text(
                "\n".join([
                    json.dumps({"role": "user", "message": {"content": [{"type": "text", "text": "<timestamp>now</timestamp>\n<user_query>\nCursor ask\n</user_query>"}]}}),
                    json.dumps({"role": "assistant", "message": {"content": [{"type": "text", "text": "Cursor reply"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )

            # N2: exact --max-chars budget includes omission marker
            pi_txt, pi_err = lib.read_target_transcript(
                runner="pi", cwd_hints=[resolved_dir], turns=2, max_chars=90, env={"HOME": str(fake_home)}
            )
            self.assertEqual(pi_err, "")
            assert pi_txt is not None
            assistant_body = pi_txt.split("--- [assistant] ---\n", 1)[1].rstrip("\n")
            self.assertLessEqual(len(assistant_body), 90, assistant_body)
            self.assertIn("OPENING", assistant_body)
            self.assertIn("CLOSING_QUESTION?", assistant_body)
            self.assertIn("... [omitted", assistant_body)

            cur_txt, cur_err = lib.read_target_transcript(
                runner="cursor-agent", cwd_hints=[resolved_dir], turns=2, max_chars=0, env={"HOME": str(fake_home)}
            )
            self.assertEqual(cur_err, "")
            assert cur_txt is not None
            self.assertIn("Cursor ask", cur_txt)
            self.assertNotIn("<timestamp>", cur_txt)
            self.assertIn("Cursor reply", cur_txt)

            # B2: second same-CWD transcript makes Pi & Cursor CWD fallback fail closed
            (pi_dir / "2026-12-18_def.jsonl").write_text(
                json.dumps({"type": "session", "cwd": resolved_dir, "id": "def"}) + "\n",
                encoding="utf-8",
            )
            pi_amb, pi_amb_err = lib.read_target_transcript(
                runner="pi", cwd_hints=[resolved_dir], env={"HOME": str(fake_home)}
            )
            self.assertIsNone(pi_amb)
            self.assertIn("ambiguous", pi_amb_err)

            cur_dir2 = fake_home / ".cursor" / "projects" / cur_enc / "agent-transcripts" / "uuid-2"
            cur_dir2.mkdir(parents=True)
            (cur_dir2 / "uuid-2.jsonl").write_text(
                json.dumps({"role": "assistant", "message": {"content": [{"type": "text", "text": "Other"}]}}) + "\n",
                encoding="utf-8",
            )
            cur_amb, cur_amb_err = lib.read_target_transcript(
                runner="cursor", cwd_hints=[resolved_dir], env={"HOME": str(fake_home)}
            )
            self.assertIsNone(cur_amb)
            self.assertIn("ambiguous", cur_amb_err)

            # CLI arg validation
            mock_herdr = tmp_path / "mock-herdr"
            mock_herdr.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            env = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr)}
            bad_turns = self.run_host(["read", "work-a", "--mode", "transcript", "--turns", "0"], env)
            self.assertNotEqual(bad_turns.returncode, 0)
            bad_chars = self.run_host(["read", "work-a", "--mode", "transcript", "--max-chars", "-1"], env)
            self.assertNotEqual(bad_chars.returncode, 0)

    def test_r2_b2a_herdr_list_fallback_preserves_session_ref_and_handles_malformed_list(self) -> None:
        """Regression tests for B2a and Nit I5: Herdr list fallback preserves agent_session/cwd and tolerates array responses."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            work_dir = tmp_path / "wt-b2a"
            work_dir.mkdir()
            resolved_wd = str(work_dir.resolve())
            enc_dir = re.sub(r"[^A-Za-z0-9-]", "-", resolved_wd)
            proj_dir = fake_home / ".claude" / "projects" / enc_dir
            proj_dir.mkdir(parents=True)
            (proj_dir / "old.jsonl").write_text(
                json.dumps({"type": "assistant", "cwd": resolved_wd, "message": {"content": [{"type": "text", "text": "OLD ANSWER"}]}}) + "\n",
                encoding="utf-8",
            )

            # 1. get fails (rc=1), list returns unique agent WITH agent_session=new -> must fall back to screen, NOT old.jsonl
            list_payload = json.dumps({
                "result": {
                    "agents": [{
                        "name": "p",
                        "pane_id": "w1:p1",
                        "workspace_id": "w1",
                        "agent": "claude",
                        "cwd": resolved_wd,
                        "agent_session": {"source": "hook", "agent": "claude", "kind": "id", "value": "new"},
                    }]
                }
            })
            mock_herdr = tmp_path / "mock-herdr-b2a"
            mock_herdr.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['agent', 'get']:\n"
                "    sys.exit(1)\n"
                "elif args[:2] == ['agent', 'list']:\n"
                f"    print({list_payload!r})\n"
                "elif args[:2] == ['agent', 'read']:\n"
                "    print('herdr live screen fallback')\n",
                encoding="utf-8",
            )
            mock_herdr.chmod(mock_herdr.stat().st_mode | stat.S_IXUSR)
            r_miss = self.run_host(
                ["read", "p", "--mode", "transcript", "--workspace", "w1", "--cwd", str(work_dir)],
                {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mock_herdr), "HOME": str(fake_home)},
            )
            self.assertEqual(r_miss.returncode, 0, r_miss.stdout + r_miss.stderr)
            self.assertIn("[transcript unavailable", r_miss.stdout)
            self.assertIn("not yet created", r_miss.stdout)
            self.assertNotIn("OLD ANSWER", r_miss.stdout)
            self.assertIn("herdr live screen fallback", r_miss.stdout)

            # 2. Malformed list JSON (`[]` and `{"result": [1]}`) must fall back to screen without AttributeError (Nit I5)
            for payload in ("[]", '{"result": [1]}'):
                with self.subTest(malformed_list=payload):
                    mh_bad = tmp_path / f"mh-bad-{abs(hash(payload))}"
                    mh_bad.write_text(
                        "#!/usr/bin/env python3\n"
                        "import sys\n"
                        "args = sys.argv[1:]\n"
                        "if args[:2] == ['agent', 'get']: sys.exit(1)\n"
                        f"elif args[:2] == ['agent', 'list']: print({payload!r})\n"
                        "elif args[:2] == ['agent', 'read']: print('screen after bad list')\n",
                        encoding="utf-8",
                    )
                    mh_bad.chmod(mh_bad.stat().st_mode | stat.S_IXUSR)
                    r_bad = self.run_host(
                        ["read", "p", "--mode", "transcript"],
                        {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mh_bad), "HOME": str(fake_home)},
                    )
                    self.assertEqual(r_bad.returncode, 0, r_bad.stdout + r_bad.stderr)
                    self.assertIn("screen after bad list", r_bad.stdout)

    def test_r2_b2b_codex_incomplete_scan_mixed_open_and_exact_session_ref_i10_and_repeated_turns(self) -> None:
        """Regression tests for B2b (scan limit & mixed-source/empty open rollouts), I10 (exact ID & subagent path), and Nit I6 (repeated identical messages)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            work_dir = tmp_path / "wt-b2b"
            work_dir.mkdir()
            resolved_wd = str(work_dir.resolve())
            sdir = fake_home / ".codex" / "sessions" / "2026" / "12" / "18"
            sdir.mkdir(parents=True)

            # 1. B2b PID branch: mixed cli + exec open rollouts -> ambiguous (must NOT guess cli over exec)
            f_cli = sdir / "rollout-2026-12-18-id-cli.jsonl"
            f_cli.write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"id": "id-cli", "cwd": resolved_wd, "source": "cli"}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "continue"}]}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "continue"}]}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "continue"}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "CLI REPLY"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            f_exec = sdir / "rollout-exec.jsonl"
            f_exec.write_text(
                json.dumps({"type": "session_meta", "payload": {"id": "id-exec", "cwd": resolved_wd, "source": "exec"}}) + "\n",
                encoding="utf-8",
            )
            f_empty = sdir / "rollout-empty.jsonl"
            f_empty.write_text("", encoding="utf-8")

            lsof_mixed = tmp_path / "lsof-mixed"
            lsof_mixed.write_text(f"#!/usr/bin/env python3\nprint('n{f_cli}')\nprint('n{f_exec}')\n", encoding="utf-8")
            lsof_mixed.chmod(lsof_mixed.stat().st_mode | stat.S_IXUSR)
            p_m, r_m = lib.resolve_transcript_path(
                runner="codex", pid=10, cwd_hints=[resolved_wd], env={"HOME": str(fake_home), "BSTACK_LSOF_BIN": str(lsof_mixed)}
            )
            self.assertIsNone(p_m)
            self.assertIn("ambiguous", r_m)

            # Competing empty open rollout alongside valid cli rollout -> also ambiguous (must NOT ignore empty open file)
            lsof_emp = tmp_path / "lsof-emp"
            lsof_emp.write_text(f"#!/usr/bin/env python3\nprint('n{f_cli}')\nprint('n{f_empty}')\n", encoding="utf-8")
            lsof_emp.chmod(lsof_emp.stat().st_mode | stat.S_IXUSR)
            p_e, r_e = lib.resolve_transcript_path(
                runner="codex", pid=10, cwd_hints=[resolved_wd], env={"HOME": str(fake_home), "BSTACK_LSOF_BIN": str(lsof_emp)}
            )
            self.assertIsNone(p_e)
            self.assertIn("ambiguous", r_e)

            # 2. Nit I6: two separate response_item user turns both saying "continue" are BOTH preserved while event_msg mirror is deduped
            turns, total = lib.parse_transcript_turns(f_cli, "codex", turns=5)
            self.assertEqual(total, 3, turns)
            self.assertEqual([t[1] for t in turns], ["continue", "continue", "CLI REPLY"])

            # 3. I10: exact session_ref ID match rejects substring ("cli" != "id-cli"), and path ref rejects guardian subagent
            p_sub, _ = lib.resolve_transcript_path(
                runner="codex", session_ref=("id", "cli"), env={"HOME": str(fake_home)}
            )
            self.assertIsNone(p_sub)
            p_exact, _ = lib.resolve_transcript_path(
                runner="codex", session_ref=("id", "id-cli"), env={"HOME": str(fake_home)}
            )
            self.assertEqual(p_exact, f_cli)
            f_guard = sdir / "rollout-guard.jsonl"
            f_guard.write_text(
                json.dumps({"type": "session_meta", "payload": {"id": "id-guard", "cwd": resolved_wd, "source": {"subagent": {"other": "guardian"}}}}) + "\n",
                encoding="utf-8",
            )
            p_gp, r_gp = lib.resolve_transcript_path(
                runner="codex", session_ref=("path", str(f_guard)), env={"HOME": str(fake_home)}
            )
            self.assertIsNone(p_gp)
            self.assertIn("top-level", r_gp)

            # 4. B2b CWD scan boundary: with scan limit temporarily set to 3 and 4 files where 4th matches CWD, incomplete scan must NOT return single newest match
            old_limit = lib._CODEX_SCAN_LIMIT
            try:
                lib._CODEX_SCAN_LIMIT = 3
                sdir2 = tmp_path / "home2" / ".codex" / "sessions" / "2026" / "12" / "18"
                sdir2.mkdir(parents=True)
                # 4 files: newest (reviewer, target CWD), 2 unrelated, oldest (worker, target CWD at rank 4 > limit 3)
                files_spec = [
                    ("r4-worker.jsonl", resolved_wd, 1700000001),
                    ("r3-other.jsonl", "/other/a", 1700000002),
                    ("r2-other.jsonl", "/other/b", 1700000003),
                    ("r1-reviewer.jsonl", resolved_wd, 1700000004),
                ]
                for fname, fcwd, mt in files_spec:
                    fp = sdir2 / fname
                    fp.write_text(
                        json.dumps({"type": "session_meta", "payload": {"cwd": fcwd, "source": "cli"}}) + "\n",
                        encoding="utf-8",
                    )
                    os.utime(fp, (mt, mt))
                p_inc, r_inc = lib.resolve_transcript_path(
                    runner="codex", cwd_hints=[resolved_wd], env={"HOME": str(tmp_path / "home2")}
                )
                self.assertIsNone(p_inc)
                self.assertIn("incomplete", r_inc)
                # Removing 4th file brings count to <= limit (3) with 1 unambiguous match -> succeeds
                (sdir2 / "r4-worker.jsonl").unlink()
                p_ok, r_ok = lib.resolve_transcript_path(
                    runner="codex", cwd_hints=[resolved_wd], env={"HOME": str(tmp_path / "home2")}
                )
                self.assertEqual(r_ok, "")
                self.assertEqual(p_ok, sdir2 / "r1-reviewer.jsonl")
            finally:
                lib._CODEX_SCAN_LIMIT = old_limit

    def test_r2_b4_rex_guarded_relay_capture_fail_and_pre_enter_blocked_and_settled_exit(self) -> None:
        """Regression tests for B4 (capture failure stops guarded send), Nit I3 (pre-Enter blocked partial draft), and Nit I4 (exited during settled)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            send_log = tmp_path / "log.txt"
            mode_f = tmp_path / "mode.txt"
            mock_rex = tmp_path / "mock-rex-b4"
            mock_rex.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                f"sl = Path({str(send_log)!r})\n"
                f"mode = Path({str(mode_f)!r}).read_text().strip()\n"
                "args = sys.argv[1:]\n"
                "if args[:2] == ['window', 'ls']:\n"
                "    print(json.dumps({'session_id': 'session:s1', 'windows': [{'window_id': 'window:w1', "
                "'label': 'work:s', 'focused_block_id': 'block:b1', "
                "'layers': [{'blocks': [{'block_id': 'block:b1', 'label': 'work-s'}]}]}]}))\n"
                "elif args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    if mode == 'blocked_at_final_ps' and sl.exists() and 'send ' in sl.read_text():\n"
                "        # First pre-Enter call (from _is_blocked) returns idle, second (require_settled check) returns blocked\n"
                "        c = sl.read_text().count('PS_AFTER')\n"
                "        sl.write_text(sl.read_text() + 'PS_AFTER\\n')\n"
                "        st = 'idle' if c == 0 else 'blocked'\n"
                "    elif mode == 'exited_snap':\n"
                "        st = 'exited'\n"
                "    else:\n"
                "        st = 'idle'\n"
                "    print(json.dumps({'records': [{'state': st, 'app': 'claude', 'updated_at': 't1'}]}))\n"
                "elif args[:1] == ['capture']:\n"
                "    if mode == 'fail_first_capture':\n"
                "        sys.stderr.write('capture err 1\\n')\n"
                "        sys.exit(1)\n"
                "    if mode == 'fail_second_capture' and sl.exists() and 'send ' in sl.read_text():\n"
                "        sys.stderr.write('capture err 2\\n')\n"
                "        sys.exit(1)\n"
                "    print('clean prompt')\n"
                "elif args[:1] in (['send'], ['send-key']):\n"
                "    prev = sl.read_text() if sl.exists() else ''\n"
                "    sl.write_text(prev + ' '.join(args) + '\\n')\n"
                "elif args[:1] == ['events']:\n"
                "    pass\n",
                encoding="utf-8",
            )
            mock_rex.chmod(mock_rex.stat().st_mode | stat.S_IXUSR)
            env = {"REX_BLOCK": "block:b0", "REX_BIN": str(mock_rex), "BSTACK_REX_SEND_DELAY": "0"}

            # 1. B4 pre-text capture failure stops BEFORE typing anything
            mode_f.write_text("fail_first_capture", encoding="utf-8")
            r1 = self.run_host(["send", "work-s", "draft", "--if-settled", "--json"], env)
            self.assertNotEqual(r1.returncode, 0)
            self.assertFalse(send_log.exists())

            # 2. B4 pre-Enter capture failure withholds Enter and emits submitted=False, text_typed=True with non-zero rc
            mode_f.write_text("fail_second_capture", encoding="utf-8")
            r2 = self.run_host(["send", "work-s", "draft", "--if-settled", "--json"], env)
            self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
            d2 = json.loads(r2.stdout)
            self.assertFalse(d2["submitted"])
            self.assertTrue(d2["text_typed"])
            self.assertEqual(d2["state"], "capture_failed")
            self.assertNotIn("send-key", send_log.read_text(encoding="utf-8"))

            # 3. Nit I3: blocked at final pre-Enter program_status returns exit 2 + blocked + text_typed=True
            send_log.unlink()
            mode_f.write_text("blocked_at_final_ps", encoding="utf-8")
            r3 = self.run_host(["send", "work-s", "draft", "--if-settled", "--json"], env)
            self.assertEqual(r3.returncode, 2, r3.stdout + r3.stderr)
            d3 = json.loads(r3.stdout)
            self.assertEqual(d3["status"], "blocked")
            self.assertFalse(d3["submitted"])
            self.assertTrue(d3["text_typed"])
            self.assertNotIn("send-key", send_log.read_text(encoding="utf-8"))

            # 4. Nit I4: exited snapshot under --until settled returns immediately with exited
            mode_f.write_text("exited_snap", encoding="utf-8")
            r4 = self.run_host(["wait", "work-s", "--until", "settled", "--timeout", "1000", "--json"], env)
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
            self.assertEqual(json.loads(r4.stdout)["state"], "exited")

    def test_r2_i7_herdr_timeout_strict_and_i9_agy_missing_step_and_symlink_escape(self) -> None:
        """Regression tests for I7 (timeout-like target name / silent exit 1 / failed final get) and I9 (AGY invalid step & full symlink escape)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 1. I7: exit 1 with 'agent not found: fix-timeout', silent exit 1, and failed post-debounce agent get all fail loudly
            for case_name, wait_rc, wait_err, get_rc in (
                ("target_named_timeout", 1, "agent not found: fix-timeout\n", 0),
                ("silent_exit_1", 1, "", 0),
                ("failed_final_get", 1, "wait timed out\n", 1),
            ):
                with self.subTest(herdr_i7=case_name):
                    mh = tmp_path / f"mh-{case_name}"
                    mh.write_text(
                        "#!/usr/bin/env python3\n"
                        "import json, sys\n"
                        "args = sys.argv[1:]\n"
                        "if args[:2] == ['agent', 'wait']:\n"
                        "    if '--timeout' in args:\n"
                        f"        sys.stderr.write({wait_err!r})\n"
                        f"        sys.exit({wait_rc})\n"
                        "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n"
                        "    sys.exit(0)\n"
                        "if args[:2] == ['agent', 'get']:\n"
                        f"    if {get_rc} != 0:\n"
                        "        sys.stderr.write('daemon disconnected\\n')\n"
                        f"        sys.exit({get_rc})\n"
                        "    print(json.dumps({'result': {'agent': {'agent_status': 'idle'}}}))\n",
                        encoding="utf-8",
                    )
                    mh.chmod(mh.stat().st_mode | stat.S_IXUSR)
                    r = self.run_host(
                        ["wait", "fix-timeout", "--until", "settled", "--settle-debounce", "15", "--json"],
                        {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", "HERDR_BIN": str(mh)},
                    )
                    self.assertNotEqual(r.returncode, 0, f"{case_name}: {r.stdout} {r.stderr}")

            # 2. I9: invalid/missing/string/bool step_index retains compact text, and symlinked transcript_full outside conv dir is rejected
            logs_dir = tmp_path / "home" / ".gemini" / "antigravity-cli" / "brain" / "c1" / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            compact = logs_dir / "transcript.jsonl"
            full = logs_dir / "transcript_full.jsonl"
            compact.write_text(
                "\n".join([
                    json.dumps({"step_index": "25", "type": "PLANNER_RESPONSE", "content": "Compact string-step", "truncated_fields": ["content"]}),
                    json.dumps({"step_index": True, "type": "PLANNER_RESPONSE", "content": "Compact bool-step", "truncated_fields": ["content"]}),
                    json.dumps({"type": "PLANNER_RESPONSE", "content": "Compact missing-step", "truncated_fields": ["content"]}),
                ]) + "\n",
                encoding="utf-8",
            )
            full.write_text(
                "\n".join([
                    json.dumps({"step_index": 20, "type": "PLANNER_RESPONSE", "content": "WRONG LINE 0"}),
                    json.dumps({"step_index": 21, "type": "PLANNER_RESPONSE", "content": "WRONG LINE 1"}),
                    json.dumps({"step_index": 22, "type": "PLANNER_RESPONSE", "content": "WRONG LINE 2"}),
                ]) + "\n",
                encoding="utf-8",
            )
            turns, _ = lib.parse_transcript_turns(compact, "agy", turns=3)
            self.assertEqual([t[1] for t in turns], ["Compact string-step", "Compact bool-step", "Compact missing-step"])

            # Symlinked transcript_full.jsonl escaping conversation directory must be ignored
            full.unlink()
            outside = tmp_path / "outside-full.jsonl"
            outside.write_text(
                json.dumps({"step_index": 5, "type": "PLANNER_RESPONSE", "content": "OUTSIDE SECRET"}) + "\n",
                encoding="utf-8",
            )
            full.symlink_to(outside)
            compact.write_text(
                json.dumps({"step_index": 5, "type": "PLANNER_RESPONSE", "content": "Safe compact text", "truncated_fields": ["content"]}) + "\n",
                encoding="utf-8",
            )
            turns2, _ = lib.parse_transcript_turns(compact, "agy", turns=1)
            self.assertEqual(turns2, [("assistant", "Safe compact text")])


if __name__ == "__main__":
    unittest.main()
