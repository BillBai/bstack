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


def make_mock_rex(path: Path, log_file: Path, *, emit_osc: bool = True, write_report: Path | None = None) -> Path:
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
    print(json.dumps({{
        "session_id": "session:s1",
        "windows": [{{
            "window_id": "window:w2",
            "label": "worker",
            "focused_block_id": "block:b2",
            "layers": [{{"blocks": [{{"block_id": "block:b2", "label": "worker"}}]}}],
        }}],
    }}))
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
        print(json.dumps({{"foreground": {{"name": "agy", "pid": 123}}}}))
    elif method == "modes":
        print(json.dumps({{"modes": [{{"name": "bracketed_paste", "set": True}}]}}))
    sys.exit(0)

if args[:1] == ["capture"]:
    print("line1\\nline2\\nready prompt")
    sys.exit(0)

if args[:1] in (["send"], ["send-key"]):
    sys.exit(0)

if args[:1] == ["events"]:
    report = {str(write_report) if write_report else None!r}
    if {emit_osc!r}:
        for st, ts in [("working", "t1"), ("done", "t2")]:
            if st == "done" and report:
                Path(report).write_text("## Blockers\\n\\nNone.\\n", encoding="utf-8")
            print(json.dumps({{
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
            }}), flush=True)
            time.sleep(0.02)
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
        clean = {k: v for k, v in os.environ.items() if k not in ("HERDR_ENV", "HERDR_WORKSPACE_ID", "REX_BLOCK", "BSTACK_HOST")}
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

    def test_rex_spawn_list_wait_read_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(tmp_path / "mock-rex", log_file, emit_osc=True)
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
                    "--label", "worker",
                    "--runner", "codex",
                    "--model", "gpt-6.2-astra",
                    "--effort", "xhigh",
                    "--prompt", "Read brief.md",
                    "--wait",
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
            self.assertIn("gpt-6.2-astra", calls)
            self.assertIn('"rename", "block:b2", "work-worker"', calls)

            ls = self.run_host(["list"], env)
            self.assertEqual(ls.returncode, 0, ls.stderr)
            self.assertIn("worker", ls.stdout)
            self.assertIn("antigravity", ls.stdout)

            rd = self.run_host(["read", "worker", "--lines", "2"], env)
            self.assertEqual(rd.returncode, 0, rd.stderr)
            self.assertIn("ready prompt", rd.stdout)

            cl = self.run_host(["close", "worker"], env)
            self.assertEqual(cl.returncode, 0, cl.stderr)
            self.assertIn("closed=window:w2", cl.stdout)

    def test_rex_report_file_fallback_without_osc_7501(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            report = tmp_path / "report.md"
            mock_rex = make_mock_rex(tmp_path / "mock-rex", tmp_path / "rex.log", emit_osc=False, write_report=report)
            env = {
                "REX_BLOCK": "block:b0",
                "REX_BIN": str(mock_rex),
                "BSTACK_REX_SEND_DELAY": "0",
                "BSTACK_REPORT_SETTLE_SEC": "0.05",
            }
            res = self.run_host(
                ["wait", "worker", "--until", "settled", "--report-file", str(report), "--timeout", "3000"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("state=done", res.stdout)


if __name__ == "__main__":
    unittest.main()
