"""Unit tests for the optional destructive-git pre-shell guard template and install.sh."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD_SCRIPT = (
    REPO_ROOT / "skills" / "bstack-setup" / "references" / "hooks" / "guard-destructive-git.sh"
)
INSTALL_SCRIPT = REPO_ROOT / "install.sh"


class TestGuardDestructiveGit(unittest.TestCase):
    def run_guard(
        self, payload: dict, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        full_env = os.environ.copy()
        if env:
            full_env.update(env)
        return subprocess.run(
            [str(GUARD_SCRIPT)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=full_env,
            check=False,
        )

    def test_pure_bash_fast_path_skips_python_for_non_git_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            sentinel = Path(tmp) / "python_called"
            fake_py = fake_bin / "python3"
            fake_py.write_text(
                f"#!/bin/bash\ntouch {str(sentinel)!r}\nexit 99\n", encoding="utf-8"
            )
            fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)

            res = self.run_guard(
                {"tool_input": {"command": "ls -la && pytest -q"}},
                env={"PATH": f"{fake_bin}:{os.environ['PATH']}"},
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertFalse(sentinel.exists(), "python3 should not be invoked for non-git commands")

    def test_allows_safe_git_and_non_invocation_text(self) -> None:
        safe_commands = [
            "git status --porcelain",
            "git push origin feat/topic",
            'echo "git reset --hard"',
            'git commit -m "avoid git push --force in scripts"',
            "cat <<'EOF'\ngit reset --hard\nEOF\n",
        ]
        for cmd in safe_commands:
            res = self.run_guard({"tool_input": {"command": cmd}})
            self.assertEqual(res.returncode, 0, f"Unexpectedly blocked: {cmd}\n{res.stderr}")

    def test_blocks_destructive_git_across_tool_schemas(self) -> None:
        destructive_cmds = [
            "git reset --hard HEAD~1",
            "git clean -fd",
            "git clean --force",
            "git checkout .",
            "git restore .",
            "git stash drop",
            "git stash clear",
            "git branch -D old-branch",
            "git push -f origin main",
            "git push --force origin feat",
            "git push --force-with-lease origin feat",
            "git push origin +main",
            "git -C sub/repo reset --hard",
            "cd sub && git reset --hard",
        ]
        for cmd in destructive_cmds:
            # Claude Code / Codex / pi schema
            res_cc = self.run_guard({"tool_input": {"command": cmd}})
            self.assertEqual(res_cc.returncode, 2, f"Expected exit 2 for {cmd}")
            self.assertIn("BLOCKED:", res_cc.stderr)

            # Cursor schema
            res_cur = self.run_guard({"command": cmd})
            self.assertEqual(res_cur.returncode, 2, f"Expected Cursor exit 2 for {cmd}")
            self.assertIn("BLOCKED:", res_cur.stderr)

            # agy camelCase schema
            res_agy = self.run_guard(
                {
                    "hookEventName": "PreToolUse",
                    "toolCall": {"args": {"CommandLine": cmd}},
                }
            )
            self.assertEqual(res_agy.returncode, 0, f"Expected agy exit 0 for {cmd}")
            data = json.loads(res_agy.stdout)
            self.assertEqual(data["decision"], "deny")
            self.assertIn("BLOCKED:", data["reason"])


class TestInstallScript(unittest.TestCase):
    def test_install_check_and_uninstall_skills_and_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            (fake_home / ".claude").mkdir(parents=True)
            (fake_home / ".gemini").mkdir(parents=True)
            bin_dir = fake_home / ".local" / "bin"
            env = os.environ.copy()
            env["HOME"] = str(fake_home)
            env["PATH"] = f"{bin_dir}:{env['PATH']}"

            # Dry run creates nothing
            dry = subprocess.run(
                [str(INSTALL_SCRIPT), "--dry-run", "--bin-dir", str(bin_dir)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertFalse((bin_dir / "bstack-review").exists())

            # Install
            inst = subprocess.run(
                [str(INSTALL_SCRIPT), "--install", "--bin-dir", str(bin_dir)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(inst.returncode, 0, inst.stdout + inst.stderr)
            self.assertTrue((bin_dir / "bstack-host").is_symlink())
            self.assertTrue((bin_dir / "bstack-board").is_symlink())
            self.assertTrue((bin_dir / "bstack-review").is_symlink())
            self.assertTrue((bin_dir / "bstack-check-acceptance").is_symlink())
            self.assertFalse((bin_dir / "_bstack_lib.py").exists())
            self.assertTrue((fake_home / ".claude" / "skills" / "bstack-setup").is_symlink())
            self.assertTrue((fake_home / ".agents" / "skills" / "bstack-control").is_symlink())
            self.assertTrue((fake_home / ".agents" / "skills" / "bstack-drive").is_symlink())
            self.assertTrue((fake_home / ".agents" / "skills" / "bstack-pair").is_symlink())
            self.assertTrue((fake_home / ".agents" / "skills" / "bstack-imp-crew").is_symlink())
            self.assertTrue((fake_home / ".claude" / "skills" / "bstack-pair").is_symlink())
            self.assertTrue((fake_home / ".gemini" / "config" / "skills" / "bstack-setup").is_symlink())
            self.assertTrue((fake_home / ".gemini" / "config" / "skills" / "bstack-pair").is_symlink())

            # Check passes
            chk = subprocess.run(
                [str(INSTALL_SCRIPT), "--check", "--bin-dir", str(bin_dir)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

            # Uninstall cleans up
            uninst = subprocess.run(
                [str(INSTALL_SCRIPT), "--uninstall", "--bin-dir", str(bin_dir)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(uninst.returncode, 0, uninst.stdout + uninst.stderr)
            self.assertFalse((bin_dir / "bstack-review").exists())
            self.assertFalse((bin_dir / "bstack-check-acceptance").exists())
            self.assertFalse((fake_home / ".agents" / "skills" / "bstack-setup").exists())

            # Check after uninstall reports missing
            chk_after = subprocess.run(
                [str(INSTALL_SCRIPT), "--check", "--bin-dir", str(bin_dir)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(chk_after.returncode, 1)


if __name__ == "__main__":
    unittest.main()
