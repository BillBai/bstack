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


def make_mock_herdr(
    path: Path,
    log_file: Path,
    behavior: str = "write_report",
    read_output: str = "Content filter blocked the response.\n",
) -> Path:
    script = f"""#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path

log_file = Path({str(log_file)!r})
args = sys.argv[1:]
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

def _run_id_for(report_path: Path) -> str:
    pp = report_path.parent / "prompt.md"
    if pp.is_file():
        m = re.search(r"Review run ID:\\s*`([^`]+)`", pp.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    return "rev-unknown"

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

if args[:2] == ["tab", "close"]:
    sys.exit(0)

if args[:2] == ["agent", "get"]:
    print(json.dumps({{
        "result": {{
            "agent": {{
                "name": "rev-mock",
                "pane_id": "w1:p1",
                "tab_id": "w1:t1",
                "workspace_id": "w1",
                "agent_status": "done",
            }}
        }}
    }}))
    sys.exit(0)

if args[:2] == ["agent", "list"]:
    print(json.dumps({{
        "result": {{
            "agents": [{{
                "name": "rev-mock",
                "pane_id": "w1:p1",
                "tab_id": "w1:t1",
                "workspace_id": "w1",
                "agent_status": "done",
            }}]
        }}
    }}))
    sys.exit(0)

if args[:2] == ["agent", "read"]:
    sys.stdout.write({read_output!r})
    sys.exit(0)

if args[:2] == ["agent", "wait"]:
    print(json.dumps({{"result": {{"agent": {{"agent_status": "done"}}}}}}))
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
        rid = _run_id_for(report_path)
        report_path.write_text(
            "## Blockers\\n\\nNone.\\n\\n## Suggestions & Alternatives\\n\\nNone.\\n\\n"
            f"## Review Metadata\\n- review_run_id: {{rid}}\\n- review_status: complete\\n"
            "- covered_scope: app.txt\\n- uncovered_scope: none\\n",
            encoding="utf-8",
        )
    elif behavior == "twelve_byte_partial" and report_path:
        (report_path.parent / "notes.md").write_text("- Module 1 blocker found\\n", encoding="utf-8")
        report_path.write_text("## Blockers\\n", encoding="utf-8")
    elif behavior == "explicit_partial" and report_path:
        rid = _run_id_for(report_path)
        (report_path.parent / "notes.md").write_text("- Draft notes before cutoff\\n", encoding="utf-8")
        report_path.write_text(
            "## Blockers\\n\\n- B1: real issue\\n\\n## Review Metadata\\n"
            f"- review_run_id: {{rid}}\\n- review_status: partial\\n"
            "- covered_scope: module_a\\n- uncovered_scope: module_b, tests\\n",
            encoding="utf-8",
        )
    elif behavior == "mismatched_run_id" and report_path:
        report_path.write_text(
            "## Blockers\\n\\nNone.\\n\\n## Review Metadata\\n"
            "- review_run_id: rev-wrong000000\\n- review_status: complete\\n"
            "- covered_scope: app.txt\\n- uncovered_scope: none\\n",
            encoding="utf-8",
        )
    elif behavior == "dirty_repo":
        if report_path:
            rid = _run_id_for(report_path)
            report_path.write_text(
                f"Report\\n\\n## Review Metadata\\n- review_run_id: {{rid}}\\n- review_status: complete\\n"
                "- covered_scope: app.txt\\n- uncovered_scope: none\\n",
                encoding="utf-8",
            )
        (repo / "stray.txt").write_text("untracked\\n", encoding="utf-8")
    elif behavior == "move_head":
        if report_path:
            rid = _run_id_for(report_path)
            report_path.write_text(
                f"Report\\n\\n## Review Metadata\\n- review_run_id: {{rid}}\\n- review_status: complete\\n"
                "- covered_scope: app.txt\\n- uncovered_scope: none\\n",
                encoding="utf-8",
            )
        (repo / "extra.txt").write_text("extra\\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "extra.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "bad reviewer commit"], check=True)
    elif behavior == "empty_report":
        if report_path:
            (report_path.parent / "notes.md").write_text("- Partial notes from interrupted run\\n", encoding="utf-8")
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
                (["--runner", "codex", "--model", "gpt-6.3-astra", "--effort", "xhigh"], "-s workspace-write"),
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
                    "--model", "gpt-6.3-astra",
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
                    "--model", "gpt-6.3-astra",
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
                ["--runner", "codex", "--model", "gpt-6.3-astra", "--effort", "xhigh",
                 "--range", f"{base}..{cand}", "--repo", str(repo), "--dry-run"],
                env=env,
            )
            self.assertEqual(r_codex.returncode, 0, r_codex.stdout + r_codex.stderr)
            self.assertIn("--add-dir", r_codex.stdout)

    def test_partial_12_byte_report_and_explicit_partial_fail_with_diagnostics_and_keep_tab(self) -> None:
        import json

        for behavior, expected_err in (
            ("twelve_byte_partial", "12 bytes"),
            ("explicit_partial", "marked partial"),
            ("mismatched_run_id", "mismatched review_run_id"),
            ("empty_report", "Expected non-empty review report"),
        ):
            with self.subTest(behavior=behavior):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)
                    repo = tmp_path / "repo"
                    out_dir = tmp_path / "out"
                    log_file = tmp_path / "herdr.log"
                    mock_herdr = make_mock_herdr(
                        tmp_path / "mock-herdr",
                        log_file,
                        behavior,
                        read_output="ERROR: content_filter triggered on chunk 3\n",
                    )
                    base, cand = make_test_repo(repo)
                    res = self.run_review(
                        [
                            "--runner", "codex",
                            "--model", "gpt-6.3-astra",
                            "--effort", "xhigh",
                            "--range", f"{base}..{cand}",
                            "--repo", str(repo),
                            "--out-dir", str(out_dir),
                            "--workspace", "ws-123",
                        ],
                        env={"HERDR_BIN": str(mock_herdr), "MOCK_REPO": str(repo)},
                    )
                    self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                    self.assertIn("status=partial", res.stdout)
                    self.assertIn(expected_err, res.stderr)
                    # Terminal tail diagnostics printed automatically
                    self.assertIn("content_filter triggered", res.stderr)
                    # State file preserved on partial/missing report
                    self.assertTrue((out_dir / "review-state.json").is_file())
                    st = json.loads((out_dir / "review-state.json").read_text(encoding="utf-8"))
                    self.assertEqual(st["status"], "partial")
                    # Partial notes surfaced when notes.md is non-empty
                    if behavior in ("twelve_byte_partial", "explicit_partial", "empty_report"):
                        self.assertIn(f"partial_notes={out_dir / 'notes.md'}", res.stdout)
                    # Tab MUST remain open (never auto-closed on failure/partial)
                    calls = log_file.read_text(encoding="utf-8")
                    self.assertNotIn('"tab", "close"', calls)

    def test_auto_close_on_clean_pass_and_keep_tab_flag(self) -> None:
        from test_bstack_host import make_mock_rex

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            base, cand = make_test_repo(repo)

            # 1. Herdr clean pass auto-closes tab by default
            out1 = tmp_path / "out1"
            log1 = tmp_path / "h1.log"
            mh1 = make_mock_herdr(tmp_path / "mh1", log1, "write_report")
            r1 = self.run_review(
                [
                    "--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                    "--range", f"{base}..{cand}", "--repo", str(repo),
                    "--out-dir", str(out1), "--workspace", "w1",
                ],
                env={"HERDR_BIN": str(mh1), "MOCK_REPO": str(repo)},
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertIn("tab_closed=true", r1.stdout)
            self.assertIn('"tab", "close"', log1.read_text(encoding="utf-8"))

            # 2. Herdr with --keep-tab leaves tab open
            out2 = tmp_path / "out2"
            log2 = tmp_path / "h2.log"
            mh2 = make_mock_herdr(tmp_path / "mh2", log2, "write_report")
            r2 = self.run_review(
                [
                    "--runner", "agy", "--model", "gemini-4-neon", "--effort", "high",
                    "--range", f"{base}..{cand}", "--repo", str(repo),
                    "--out-dir", str(out2), "--workspace", "w1", "--keep-tab",
                ],
                env={"HERDR_BIN": str(mh2), "MOCK_REPO": str(repo)},
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertIn("tab_closed=false", r2.stdout)
            self.assertNotIn('"tab", "close"', log2.read_text(encoding="utf-8"))

            # 3. Rex clean pass auto-closes window:w2; --keep-tab keeps it open
            out3 = tmp_path / "out3"
            log3 = tmp_path / "r3.log"
            mr3 = make_mock_rex(
                tmp_path / "mr3", log3, emit_osc=True, stay_open=True,
                write_report=out3 / "report.md", existing_windows=[],
            )
            r3 = self.run_review(
                [
                    "--host", "rex", "--session", "session:s1",
                    "--runner", "agy", "--model", "gemini-4-neon", "--effort", "xhigh",
                    "--range", f"{base}..{cand}", "--repo", str(repo), "--out-dir", str(out3),
                ],
                env={"REX_BIN": str(mr3), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            self.assertIn("tab_closed=true", r3.stdout)
            self.assertIn('"window", "close"', log3.read_text(encoding="utf-8"))

            out4 = tmp_path / "out4"
            log4 = tmp_path / "r4.log"
            mr4 = make_mock_rex(
                tmp_path / "mr4", log4, emit_osc=True, stay_open=True,
                write_report=out4 / "report.md", existing_windows=[],
            )
            r4 = self.run_review(
                [
                    "--host", "rex", "--session", "session:s1",
                    "--runner", "agy", "--model", "gemini-4-neon", "--effort", "xhigh",
                    "--range", f"{base}..{cand}", "--repo", str(repo), "--out-dir", str(out4),
                    "--keep-tab",
                ],
                env={"REX_BIN": str(mr4), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
            self.assertIn("tab_closed=false", r4.stdout)
            self.assertNotIn('"window", "close"', log4.read_text(encoding="utf-8"))

    def test_no_wait_persists_state_and_resumes_cleanly(self) -> None:
        import json
        from test_bstack_host import make_mock_rex

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            log_launch = tmp_path / "rex-launch.log"
            log_resume = tmp_path / "rex-resume.log"
            base, cand = make_test_repo(repo)

            mr_launch = make_mock_rex(
                tmp_path / "mr-launch", log_launch, emit_osc=True, stay_open=True, existing_windows=[],
            )
            res1 = self.run_review(
                [
                    "--host", "rex", "--session", "session:s1",
                    "--runner", "agy", "--model", "gemini-4-neon", "--effort", "xhigh",
                    "--range", f"{base}..{cand}", "--repo", str(repo),
                    "--out-dir", str(out_dir), "--parent-work", "workflow-retro-b1-b2",
                    "--no-wait",
                ],
                env={"REX_BIN": str(mr_launch), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(res1.returncode, 0, res1.stdout + res1.stderr)
            self.assertIn("status=launched", res1.stdout)
            self.assertNotIn('"window", "close"', log_launch.read_text(encoding="utf-8"))

            state_path = out_dir / "review-state.json"
            self.assertTrue(state_path.is_file())
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st["parent_work"], "workflow-retro-b1-b2")
            self.assertEqual(st["pane_id"], "block:b2")
            self.assertEqual(st["base_sha"], base)
            self.assertEqual(st["candidate_sha"], cand)
            self.assertEqual(st["model"], "gemini-4-neon")
            self.assertEqual(st["delivery_state"], "delivered")
            self.assertTrue(st["submitted"])

            # Reviewer writes complete report; --resume verifies without resending and auto-closes tab
            (out_dir / "report.md").write_text(
                "## Blockers\n\nNone.\n\n## Review Metadata\n"
                f"- review_run_id: {st['run_id']}\n- review_status: complete\n"
                "- covered_scope: app.txt\n- uncovered_scope: none\n",
                encoding="utf-8",
            )
            mr_resume = make_mock_rex(
                tmp_path / "mr-resume",
                log_resume,
                emit_osc=True,
                stay_open=True,
                existing_windows=[{
                    "window_id": "window:w2",
                    "label": st["label"],
                    "focused_block_id": "block:b2",
                    "layers": [{"blocks": [{"block_id": "block:b2", "label": st["agent_name"]}]}],
                }],
            )
            res2 = self.run_review(
                ["--resume", str(out_dir)],
                env={"REX_BIN": str(mr_resume), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
            self.assertIn("status=completed", res2.stdout)
            self.assertIn("tab_closed=true", res2.stdout)
            self.assertFalse(state_path.exists())
            # Must NEVER resend prompt during --resume after --no-wait
            resume_log = log_resume.read_text(encoding="utf-8")
            self.assertNotIn('"send"', resume_log)
            self.assertIn('"window", "close"', resume_log)

    def test_resume_after_timeout_never_deletes_draft_or_resends_prompt(self) -> None:
        import json
        from test_bstack_host import make_mock_rex

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            out_dir = tmp_path / "out"
            base, cand = make_test_repo(repo)

            # Step 1: Launch pauses on trust dialog -> blocked (delivery_state=not_sent)
            mr_blocked = make_mock_rex(
                tmp_path / "mr-blocked",
                tmp_path / "blocked.log",
                emit_osc=False,
                capture_text="Adding a new directory:\nIs this a directory you created or one you trust?\n",
                existing_windows=[],
            )
            r1 = self.run_review(
                [
                    "--host", "rex", "--session", "session:s1",
                    "--runner", "claude", "--model", "opus", "--effort", "high",
                    "--range", f"{base}..{cand}", "--repo", str(repo), "--out-dir", str(out_dir),
                ],
                env={"REX_BIN": str(mr_blocked), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r1.returncode, 2, r1.stdout + r1.stderr)
            st1 = json.loads((out_dir / "review-state.json").read_text(encoding="utf-8"))
            self.assertEqual(st1["delivery_state"], "not_sent")

            # Step 2: First --resume delivers prompt, reviewer writes 21-byte draft + notes, then wait times out
            draft_text = "## Blockers\n\n- draft\n"
            self.assertEqual(len(draft_text.encode("utf-8")), 21)
            log_r1 = tmp_path / "resume1.log"
            mr_timeout = tmp_path / "mr-timeout"
            mr_timeout.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys, time\n"
                "from pathlib import Path\n"
                f"log_f = Path({str(log_r1)!r})\n"
                f"out_d = Path({str(out_dir)!r})\n"
                "args = sys.argv[1:]\n"
                "with log_f.open('a', encoding='utf-8') as fh: fh.write(json.dumps(args) + '\\n')\n"
                "if args[:2] == ['window', 'ls']:\n"
                f"    print(json.dumps({{'session_id': 'session:s1', 'windows': [{{'window_id': 'window:w2', "
                f"'label': {st1['label']!r}, 'focused_block_id': 'block:b2', "
                f"'layers': [{{'blocks': [{{'block_id': 'block:b2', 'label': {st1['agent_name']!r}}}]}}]}}]}}))\n"
                "    sys.exit(0)\n"
                "if args[:2] == ['block', 'call'] and args[-1] == 'program_status':\n"
                "    print(json.dumps({'records': [{'state': 'working', 'app': 'claude', 'updated_at': 't1'}]}))\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['capture']:\n"
                "    print('Working on module 2...\\n')\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['send']:\n"
                f"    (out_d / 'report.md').write_text({draft_text!r}, encoding='utf-8')\n"
                "    (out_d / 'notes.md').write_text('- module 1 note\\n', encoding='utf-8')\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['send-key']:\n"
                "    sys.exit(0)\n"
                "if args[:1] == ['events']:\n"
                "    time.sleep(2.0)\n"
                "    sys.exit(0)\n"
                "sys.exit(0)\n",
                encoding="utf-8",
            )
            mr_timeout.chmod(mr_timeout.stat().st_mode | stat.S_IXUSR)

            r2 = self.run_review(
                ["--resume", str(out_dir), "--timeout", "200"],
                env={"REX_BIN": str(mr_timeout), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
            self.assertIn("status=partial", r2.stdout)
            self.assertIn(f"partial_notes={(out_dir / 'notes.md').resolve()}", r2.stdout)
            # Delivery was recorded BEFORE timeout!
            st2 = json.loads((out_dir / "review-state.json").read_text(encoding="utf-8"))
            self.assertEqual(st2["delivery_state"], "delivered")
            self.assertTrue(st2["submitted"])
            self.assertEqual((out_dir / "report.md").read_text(encoding="utf-8"), draft_text)

            # Step 3: Second --resume MUST NOT delete the 21-byte draft and MUST NOT send a second prompt
            log_r2 = tmp_path / "resume2.log"
            mr_resume2 = make_mock_rex(
                tmp_path / "mr-resume2",
                log_r2,
                emit_osc=True,
                stay_open=True,
                capture_text="still finishing...\n",
                existing_windows=[{
                    "window_id": "window:w2",
                    "label": st1["label"],
                    "focused_block_id": "block:b2",
                    "layers": [{"blocks": [{"block_id": "block:b2", "label": st1["agent_name"]}]}],
                }],
            )
            r3 = self.run_review(
                ["--resume", str(out_dir), "--timeout", "500"],
                env={"REX_BIN": str(mr_resume2), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            # Still incomplete 21-byte report -> partial (exit 1), draft intact, ZERO send calls!
            self.assertEqual(r3.returncode, 1, r3.stdout + r3.stderr)
            self.assertIn("status=partial", r3.stdout)
            self.assertEqual((out_dir / "report.md").read_text(encoding="utf-8"), draft_text)
            self.assertEqual((out_dir / "notes.md").read_text(encoding="utf-8"), "- module 1 note\n")
            r2_calls = log_r2.read_text(encoding="utf-8")
            self.assertNotIn('"send"', r2_calls)
            self.assertNotIn('"window", "close"', r2_calls)

            # Step 4: delivery_pending with no files/idle pane refuses to resend automatically
            (out_dir / "report.md").unlink()
            (out_dir / "notes.md").unlink()
            st2["delivery_state"] = "delivery_pending"
            st2["submitted"] = False
            (out_dir / "review-state.json").write_text(json.dumps(st2, indent=2), encoding="utf-8")
            log_r3 = tmp_path / "resume3.log"
            mr_unknown = make_mock_rex(
                tmp_path / "mr-unknown",
                log_r3,
                emit_osc=True,
                existing_windows=[{
                    "window_id": "window:w2",
                    "label": st1["label"],
                    "focused_block_id": "block:b2",
                    "layers": [{"blocks": [{"block_id": "block:b2", "label": st1["agent_name"]}]}],
                }],
            )
            r4 = self.run_review(
                ["--resume", str(out_dir)],
                env={"REX_BIN": str(mr_unknown), "REX_BLOCK": "block:b0", "BSTACK_REX_SEND_DELAY": "0"},
            )
            self.assertEqual(r4.returncode, 1, r4.stdout + r4.stderr)
            self.assertIn("status=unknown", r4.stdout)
            self.assertIn("delivery_state=delivery_pending", r4.stdout)
            self.assertNotIn('"send"', log_r3.read_text(encoding="utf-8"))

    def test_exclude_pathspecs_and_large_diff_guidance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            base, _ = make_test_repo(repo)
            (repo / "probes").mkdir()
            (repo / "probes" / "dump.txt").write_text("PROBE_DATA\n" * 100, encoding="utf-8")
            (repo / "fixtures").mkdir()
            (repo / "fixtures" / "big.bin.txt").write_text("FIXTURE_LINE\n" * 100, encoding="utf-8")
            (repo / "src.py").write_text("x = 1\n" * 45000, encoding="utf-8")  # > 250 KB
            git(repo, "add", ".")
            git(repo, "commit", "-m", "add probes fixtures and large src")
            cand = git(repo, "rev-parse", "HEAD")

            out_dir = tmp_path / "out"
            log_file = tmp_path / "herdr.log"
            mock_herdr = make_mock_herdr(tmp_path / "mh", log_file, "write_report")
            res = self.run_review(
                [
                    "--runner", "codex", "--model", "gpt-6.3-astra", "--effort", "xhigh",
                    "--range", f"{base}..{cand}", "--repo", str(repo),
                    "--out-dir", str(out_dir), "--workspace", "ws-1",
                    "--exclude", "probes/**", "--exclude", "fixtures/*",
                ],
                env={"HERDR_BIN": str(mock_herdr), "MOCK_REPO": str(repo)},
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            patch_txt = (out_dir / "diff.patch").read_text(encoding="utf-8")
            stat_txt = (out_dir / "diff-stat.txt").read_text(encoding="utf-8")
            prompt_txt = (out_dir / "prompt.md").read_text(encoding="utf-8")

            # Excluded paths omitted from diff.patch, preserved in diff-stat.txt, noted in prompt.md
            self.assertNotIn("PROBE_DATA", patch_txt)
            self.assertNotIn("FIXTURE_LINE", patch_txt)
            self.assertIn("src.py", patch_txt)
            self.assertIn("probes/dump.txt", stat_txt)
            self.assertIn("fixtures/big.bin.txt", stat_txt)
            self.assertIn("probes/**", prompt_txt)
            self.assertIn("fixtures/*", prompt_txt)
            # Large diff (>250 KB) triggers Large Diff Guidance + draft notes protocol
            self.assertIn("Large Diff Guidance", prompt_txt)
            self.assertIn("diff-stat.txt", prompt_txt)
            self.assertIn("notes.md", prompt_txt)
            self.assertIn("review_run_id:", prompt_txt)


if __name__ == "__main__":
    unittest.main()
