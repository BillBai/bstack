"""Concise unit tests for scripts/_bstack_lib.py and scripts/bstack-host."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOST_SCRIPT = REPO_ROOT / "scripts" / "bstack-host"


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
) -> Path:
    wins = existing_windows if existing_windows is not None else [
        {
            "window_id": "window:w2",
            "label": "work:worker",
            "focused_block_id": "block:b2",
            "layers": [{"blocks": [{"block_id": "block:b2", "label": "work-worker"}]}],
        }
    ]
    script = f"""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path

log_file = Path({str(log_file)!r})
args = sys.argv[1:]
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if args[:2] == ["whoami", "--json"]:
    print(json.dumps({{
        "session_id": "session:s1",
        "window_id": "window:w1",
        "block_id": "block:b0",
        "session_label": "demo",
    }}))
    sys.exit(0)

if args[:2] == ["window", "new"]:
    print(json.dumps({{"window_id": "window:w2", "block_ids": ["block:b2"]}}))
    sys.exit(0)

if args[:2] == ["window", "ls"]:
    print(json.dumps({{"session_id": "session:s1", "windows": {wins!r}}}))
    sys.exit(0)

if args[:2] == ["block", "rename"]:
    sys.exit(0)

if args[:2] == ["block", "call"]:
    method = args[-1]
    if method == "program_status":
        if {emit_osc!r}:
            print(json.dumps({{"records": [{{"state": "idle", "app": "antigravity", "updated_at": "t0"}}]}}))
        else:
            print(json.dumps({{"records": []}}))
    elif method == "process":
        print(json.dumps({{"last_exit": {last_exit!r}, "foreground": {{"name": "agy", "pid": 123}}}}))
    elif method == "modes":
        print(json.dumps({{"modes": [{{"name": "bracketed_paste", "set": True}}]}}))
    sys.exit(0)

if args[:1] == ["capture"]:
    print({capture_text!r})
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
            Path(report).write_text("## Blockers\\n\\nNone.\\n", encoding="utf-8")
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
            Path(report).write_text("## Blockers\\n\\nNone.\\n", encoding="utf-8")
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
                    "--model", "gpt-6.2-astra",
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


if __name__ == "__main__":
    unittest.main()
