"""Unit and smoke tests for scripts/bstack-review."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "bstack-review"


def git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def make_test_repo(root: Path) -> tuple[str, str]:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Test User")
    git(root, "config", "user.email", "test@example.com")
    (root / "app.txt").write_text("v1\n", encoding="utf-8")
    git(root, "add", "app.txt")
    git(root, "commit", "-m", "initial")
    base = git(root, "rev-parse", "HEAD")

    (root / "app.txt").write_text("v1\nv2\n", encoding="utf-8")
    git(root, "add", "app.txt")
    git(root, "commit", "-m", "second change")
    cand = git(root, "rev-parse", "HEAD")
    return base, cand


def make_mock_herdr(path: Path, log_file: Path, behavior: str = "write_report") -> Path:
    script = f"""#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path

log_file = Path({str(log_file)!r})
args = sys.argv[1:]
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if args[:2] == ["tab", "create"]:
    print(json.dumps({{
        "id": "cli:tab:create",
        "result": {{
            "tab": {{"tab_id": "w1:t1", "workspace_id": "w1"}},
            "root_pane": {{
                "pane_id": "w1:p1",
                "tab_id": "w1:t1",
                "workspace_id": "w1",
                "agent_status": "unknown",
            }},
        }},
    }}))
    sys.exit(0)

if args[:2] == ["agent", "start"]:
    if "--pane" not in args or args[args.index("--pane") + 1] != "w1:p1":
        sys.stderr.write(json.dumps({{"error": {{"code": "agent_pane_not_found"}}}}) + "\\n")
        sys.exit(1)
    sys.exit(0)

if args[:2] == ["agent", "prompt"]:
    text = args[3]
    m = re.search(r"report to ([^\\s]+?)\\.$", text)
    report_path = Path(m.group(1)) if m else None
    behavior = {behavior!r}
    repo = Path(os.environ["MOCK_REPO"])
    if behavior == "write_report" and report_path:
        report_path.write_text("## Blockers\\n\\nNone.\\n\\n## Suggestions & Alternatives\\n\\nNone.\\n", encoding="utf-8")
    elif behavior == "dirty_repo":
        if report_path:
            report_path.write_text("Report\\n", encoding="utf-8")
        (repo / "stray.txt").write_text("untracked\\n", encoding="utf-8")
    elif behavior == "move_head":
        if report_path:
            report_path.write_text("Report\\n", encoding="utf-8")
        (repo / "extra.txt").write_text("extra\\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "extra.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "bad reviewer commit"], check=True)
    elif behavior == "empty_report":
        pass
    sys.exit(0)

sys.stderr.write(f"unexpected mock herdr args: {{args}}\\n")
sys.exit(9)
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class TestBstackReview(unittest.TestCase):
    def run_review(
        self, args: list[str], env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        full_env = os.environ.copy()
        if env:
            full_env.update(env)
        return subprocess.run(
            [str(SCRIPT), *args],
            capture_output=True,
            text=True,
            env=full_env,
            check=False,
        )

    def test_agy_end_to_end_export_launch_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_file = tmp_path / "herdr.log"
            mock_herdr = make_mock_herdr(tmp_path / "mock-herdr", log_file, "write_report")
            base, cand = make_test_repo(repo)

            res = self.run_review(
                [
                    "--runner", "agy",
                    "--model", "gemini-4-neon",
                    "--effort", "xhigh",
                    "--range", f"{base}..{cand}",
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                    "--workspace", "ws-123",
                    "--prompt", "Focus on correctness.",
                ],
                env={"HERDR_BIN": str(mock_herdr), "MOCK_REPO": str(repo)},
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("status=completed", res.stdout)
            self.assertIn("pane_id=w1:p1", res.stdout)
            self.assertIn("git_status_verified=unchanged", res.stdout)
            self.assertTrue((out_dir / "commits.txt").is_file())
            self.assertTrue((out_dir / "diff-stat.txt").is_file())
            self.assertTrue((out_dir / "diff.patch").is_file())
            self.assertIn("+v2", (out_dir / "diff.patch").read_text(encoding="utf-8"))
            self.assertIn("Focus on correctness.", (out_dir / "prompt.md").read_text(encoding="utf-8"))

            calls = log_file.read_text(encoding="utf-8")
            self.assertIn("--env", calls)
            self.assertIn("DISABLE_AUTO_UPDATE=true", calls)
            self.assertIn("--no-focus", calls)
            self.assertIn("--dangerously-skip-permissions", calls)
            self.assertNotIn("send-keys", calls)

    def test_runner_flags_in_dry_run_for_all_runners(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            base, cand = make_test_repo(repo)
            cases = [
                (["--runner", "claude", "--model", "opus", "--effort", "xhigh"], "--permission-mode auto"),
                (["--runner", "codex", "--model", "gpt-6.2-astra", "--effort", "xhigh"], "-s workspace-write"),
                (["--runner", "agy", "--model", "gemini-4-neon", "--effort", "xhigh"], "--dangerously-skip-permissions"),
                (["--runner", "cursor", "--model", "claude-opus-5-5-xhigh"], "--trust --force"),
                (["--runner", "pi", "--model", "provider/claude-opus-5.5", "--effort", "high"], "--thinking high --no-mcp"),
            ]
            for extra_args, expected_snippet in cases:
                res = self.run_review(
                    [*extra_args, "--range", f"{base}..{cand}", "--repo", str(repo), "--dry-run"]
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn(expected_snippet, res.stdout)
                self.assertIn("DISABLE_AUTO_UPDATE=true", res.stdout)

    def test_fails_when_reviewer_dirties_git_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_file = tmp_path / "herdr.log"
            mock_herdr = make_mock_herdr(tmp_path / "mock-herdr", log_file, "dirty_repo")
            base, cand = make_test_repo(repo)

            res = self.run_review(
                [
                    "--runner", "codex",
                    "--model", "gpt-6.2-astra",
                    "--effort", "xhigh",
                    "--base", base,
                    "--candidate", cand,
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                    "--workspace", "ws-123",
                ],
                env={"HERDR_BIN": str(mock_herdr), "MOCK_REPO": str(repo)},
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("git status --porcelain changed", res.stderr)

    def test_fails_when_reviewer_moves_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_file = tmp_path / "herdr.log"
            mock_herdr = make_mock_herdr(tmp_path / "mock-herdr", log_file, "move_head")
            base, cand = make_test_repo(repo)

            res = self.run_review(
                [
                    "--runner", "claude",
                    "--model", "opus",
                    "--effort", "high",
                    "--base", base,
                    "--candidate", cand,
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                    "--workspace", "ws-123",
                ],
                env={"HERDR_BIN": str(mock_herdr), "MOCK_REPO": str(repo)},
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("HEAD changed during review", res.stderr)

    def test_fails_when_report_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_file = tmp_path / "herdr.log"
            mock_herdr = make_mock_herdr(tmp_path / "mock-herdr", log_file, "empty_report")
            base, cand = make_test_repo(repo)

            res = self.run_review(
                [
                    "--runner", "agy",
                    "--model", "gemini-4-carbon",
                    "--effort", "high",
                    "--base", base,
                    "--candidate", cand,
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                    "--workspace", "ws-123",
                ],
                env={"HERDR_BIN": str(mock_herdr), "MOCK_REPO": str(repo)},
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Expected non-empty review report", res.stderr)

    def test_rejects_invalid_ranges_and_in_repo_out_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            base, cand = make_test_repo(repo)

            # Three-dot range rejected
            res = self.run_review(
                ["--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                 "--range", f"{base}...{cand}", "--repo", str(repo), "--dry-run"]
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("two-dot range", res.stderr)

            # Empty range rejected unless --allow-empty-range
            res = self.run_review(
                ["--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                 "--range", f"{cand}..{cand}", "--repo", str(repo), "--dry-run"]
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("0 commits", res.stderr)

            res_ok = self.run_review(
                ["--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                 "--range", f"{cand}..{cand}", "--repo", str(repo),
                 "--allow-empty-range", "--dry-run"]
            )
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

            # Reversed (non-ancestor) range rejected
            res = self.run_review(
                ["--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                 "--range", f"{cand}..{base}", "--repo", str(repo), "--allow-empty-range", "--dry-run"]
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("not an ancestor", res.stderr)

            # Output directory inside repo rejected
            res = self.run_review(
                ["--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                 "--range", f"{base}..{cand}", "--repo", str(repo),
                 "--out-dir", str(repo / "tmp-out"), "--dry-run"]
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("outside the repository", res.stderr)

    def test_rex_end_to_end_export_launch_and_verify(self) -> None:
        from test_bstack_host import make_mock_rex

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                emit_osc=True,
                stay_open=True,
                write_report=out_dir / "report.md",
                existing_windows=[],
            )
            base, cand = make_test_repo(repo)

            res = self.run_review(
                [
                    "--host", "rex",
                    "--session", "session:s1",
                    "--runner", "agy",
                    "--model", "gemini-4-neon",
                    "--effort", "xhigh",
                    "--range", f"{base}..{cand}",
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                ],
                env={
                    "REX_BIN": str(mock_rex),
                    "REX_BLOCK": "block:b0",
                    "BSTACK_REX_SEND_DELAY": "0",
                    "BSTACK_REX_PASTE_SETTLE_SEC": "0",
                },
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("status=completed", res.stdout)
            self.assertIn("host=rex", res.stdout)
            self.assertIn("agent_name=rev-neon-main", res.stdout)
            self.assertIn("git_status_verified=unchanged", res.stdout)
            self.assertTrue((out_dir / "diff.patch").is_file())
            self.assertIn("DISABLE_AUTO_UPDATE=true", log_file.read_text(encoding="utf-8"))

    def test_rex_review_blocked_exits_2_and_resume_runs_post_checks(self) -> None:
        from test_bstack_host import make_mock_rex

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_file = tmp_path / "rex.log"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                log_file,
                emit_osc=False,
                capture_text="Adding a new directory:\nIs this a directory you created or one you trust?\n",
                existing_windows=[],
            )
            base, cand = make_test_repo(repo)

            res = self.run_review(
                [
                    "--host", "rex",
                    "--session", "session:s1",
                    "--runner", "claude",
                    "--model", "opus",
                    "--effort", "xhigh",
                    "--range", f"{base}..{cand}",
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                ],
                env={
                    "REX_BIN": str(mock_rex),
                    "REX_BLOCK": "block:b0",
                    "BSTACK_REX_SEND_DELAY": "0",
                },
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("status=blocked", res.stdout)
            self.assertIn("bstack-review --resume", res.stdout)
            self.assertTrue((out_dir / "review-state.json").is_file())

            # After owner approves dialog, --resume delivers, waits, and verifies HEAD & git status
            mock_rex_ready = make_mock_rex(
                tmp_path / "mock-rex-ready",
                tmp_path / "rex-ready.log",
                emit_osc=True,
                stay_open=True,
                write_report=out_dir / "report.md",
                existing_windows=[{
                    "window_id": "window:w2",
                    "label": "rev:opus:main",
                    "focused_block_id": "block:b2",
                    "layers": [{"blocks": [{"block_id": "block:b2", "label": "rev-opus-main"}]}],
                }],
            )
            res2 = self.run_review(
                ["--resume", str(out_dir)],
                env={
                    "REX_BIN": str(mock_rex_ready),
                    "REX_BLOCK": "block:b0",
                    "BSTACK_REX_SEND_DELAY": "0",
                },
            )
            self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
            self.assertIn("status=completed", res2.stdout)
            self.assertIn("git_status_verified=unchanged", res2.stdout)
            self.assertFalse((out_dir / "review-state.json").exists())

    def test_long_branch_disambiguation_and_non_utf8_patch(self) -> None:
        from test_bstack_host import make_mock_rex

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            base, _ = make_test_repo(repo)
            git(repo, "config", "core.autocrlf", "false")
            git(repo, "checkout", "-b", "feat/coordinator-handoff-and-monitoring-v2")
            (repo / "latin1.txt").write_bytes(b"caf\xe9\r\n")
            git(repo, "add", "latin1.txt")
            git(repo, "commit", "-m", "add latin1 crlf file")
            cand = git(repo, "rev-parse", "HEAD")

            occupied_name = "rev-astra-coordinator-handoff-an"
            mock_rex = make_mock_rex(
                tmp_path / "mock-rex",
                tmp_path / "rex.log",
                emit_osc=True,
                stay_open=True,
                write_report=out_dir / "report.md",
                existing_windows=[{
                    "window_id": "window:w1",
                    "label": "rev:astra:coordinator-handoff-and-monitoring-v2",
                    "focused_block_id": "block:b1",
                    "layers": [{"blocks": [{"block_id": "block:b1", "label": occupied_name}]}],
                }],
            )
            res = self.run_review(
                [
                    "--host", "rex",
                    "--session", "session:s1",
                    "--runner", "codex",
                    "--model", "gpt-6.2-astra",
                    "--effort", "xhigh",
                    "--range", f"{base}..{cand}",
                    "--repo", str(repo),
                    "--out-dir", str(out_dir),
                ],
                env={
                    "REX_BIN": str(mock_rex),
                    "REX_BLOCK": "block:b0",
                    "BSTACK_REX_SEND_DELAY": "0",
                    "BSTACK_REX_PASTE_SETTLE_SEC": "0",
                },
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("agent_name=rev-astra-coordinator-handoff-2", res.stdout)
            self.assertIn(b"caf\xe9\r\n", (out_dir / "diff.patch").read_bytes())

    def test_default_review_root_and_claude_additional_directories_dedup(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            (fake_home / ".claude").mkdir(parents=True)
            (fake_home / ".claude" / "settings.json").write_text(
                json.dumps({"permissions": {"additionalDirectories": ["~/.cache/bstack/reviews"]}}),
                encoding="utf-8",
            )
            repo = tmp_path / "repo"
            base, cand = make_test_repo(repo)
            env = {"HOME": str(fake_home), "BSTACK_REVIEW_ROOT": ""}

            # Claude omits redundant --add-dir when covered by ~/.claude/settings.json
            r_claude = self.run_review(
                ["--runner", "claude", "--model", "opus", "--effort", "xhigh",
                 "--range", f"{base}..{cand}", "--repo", str(repo), "--dry-run"],
                env=env,
            )
            self.assertEqual(r_claude.returncode, 0, r_claude.stdout + r_claude.stderr)
            self.assertIn(f"out_dir={fake_home / '.cache' / 'bstack' / 'reviews' / 'dry-run'}", r_claude.stdout)
            self.assertNotIn("--add-dir", r_claude.stdout)

            # Claude still passes --add-dir for an uncovered directory
            extra = tmp_path / "other-dir"
            r_claude_extra = self.run_review(
                ["--runner", "claude", "--model", "opus", "--effort", "xhigh",
                 "--range", f"{base}..{cand}", "--repo", str(repo),
                 "--add-dir", str(extra), "--dry-run"],
                env=env,
            )
            self.assertEqual(r_claude_extra.returncode, 0, r_claude_extra.stdout + r_claude_extra.stderr)
            self.assertIn(f"--add-dir {extra}", r_claude_extra.stdout)

            # Codex still receives --add-dir even when Claude settings cover the review root
            r_codex = self.run_review(
                ["--runner", "codex", "--model", "gpt-6.2-astra", "--effort", "xhigh",
                 "--range", f"{base}..{cand}", "--repo", str(repo), "--dry-run"],
                env=env,
            )
            self.assertEqual(r_codex.returncode, 0, r_codex.stdout + r_codex.stderr)
            self.assertIn("--add-dir", r_codex.stdout)


if __name__ == "__main__":
    unittest.main()
