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


def _strip_fenced_lines(md_text: str) -> list[tuple[int, str]]:
    import re

    out: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    for lineno, line in enumerate(md_text.splitlines(), start=1):
        m_f = re.match(r"^\s*(```+|~~~+)", line)
        if m_f:
            ch = m_f.group(1)[0]
            if not in_fence:
                in_fence, fence_char = True, ch
            elif ch == fence_char:
                in_fence, fence_char = False, ""
            continue
        if not in_fence:
            out.append((lineno, line))
    return out


def _github_heading_slug(text: str) -> str:
    import re

    cleaned = re.sub(r"`([^`]*)`", r"\1", text.strip())
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = cleaned.lower()
    cleaned = re.sub(r"[^\w\s-]", "", cleaned)
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned


def _extract_heading_slugs(md_text: str) -> set[str]:
    import re

    slugs: set[str] = set()
    counts: dict[str, int] = {}
    for _, line in _strip_fenced_lines(md_text):
        m_h = re.match(r"^#{1,6}\s+(.+?)\s*#*$", line)
        if not m_h:
            continue
        base = _github_heading_slug(m_h.group(1))
        if not base:
            continue
        n = counts.get(base, 0)
        counts[base] = n + 1
        slugs.add(base if n == 0 else f"{base}-{n}")
    return slugs


def _scan_markdown_links(md_path: Path, text: str, heading_cache: dict[Path, set[str]]) -> list[str]:
    import re

    # Join non-fenced lines while preserving original line numbers for error reporting.
    kept = _strip_fenced_lines(text)
    if not kept:
        return []
    line_starts: list[tuple[int, int]] = []
    parts: list[str] = []
    offset = 0
    for lineno, line in kept:
        # Blank out inline code spans without changing character offsets dramatically.
        scrubbed = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), line)
        line_starts.append((offset, lineno))
        parts.append(scrubbed)
        offset += len(scrubbed) + 1
    joined = "\n".join(parts)

    def _lineno_for(pos: int) -> int:
        res = line_starts[0][1]
        for st, ln in line_starts:
            if st <= pos:
                res = ln
            else:
                break
        return res

    link_re = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)]+)\)")
    errors: list[str] = []
    for m_l in link_re.finditer(joined):
        raw_target = m_l.group(1).strip()
        if (
            not raw_target
            or raw_target.startswith(("http://", "https://", "mailto:"))
            or "<" in raw_target
        ):
            continue
        rel_part, _, anchor = raw_target.partition("#")
        target_path = md_path if not rel_part else (md_path.parent / rel_part).resolve()
        lineno = _lineno_for(m_l.start())
        if not target_path.exists():
            errors.append(f"{md_path}:{lineno}: broken link '{raw_target}'")
            continue
        if anchor and target_path.is_file():
            if target_path not in heading_cache:
                heading_cache[target_path] = _extract_heading_slugs(
                    target_path.read_text(encoding="utf-8")
                )
            if anchor not in heading_cache[target_path]:
                errors.append(f"{md_path}:{lineno}: missing anchor '#{anchor}' in '{raw_target}'")
    return errors


def _scan_paths_for_patterns(paths: list[Path], patterns: list[str]) -> list[str]:
    hits: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        for pat in patterns:
            if pat and pat in text:
                hits.append(f"{path}: matched pattern")
    return hits


class TestWorkflowTemplatesAndSkills(unittest.TestCase):
    def test_markdown_links_and_anchors_across_skills_and_design_docs(self) -> None:
        roots = [REPO_ROOT / "skills", REPO_ROOT / "docs" / "design"]
        md_files = sorted(
            p for root in roots for p in root.rglob("*.md") if p.is_file()
        )
        self.assertTrue(md_files)
        heading_cache: dict[Path, set[str]] = {}
        errors: list[str] = []
        for md_path in md_files:
            errors.extend(
                _scan_markdown_links(md_path, md_path.read_text(encoding="utf-8"), heading_cache)
            )
        self.assertEqual(errors, [], "\n".join(errors))

        # Verify multiline wrapped Markdown links are also caught by the scanner.
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "doc.md"
            sample.write_text("See [wrapped\nlabel](missing-file.md) here.\n", encoding="utf-8")
            sample_errs = _scan_markdown_links(sample, sample.read_text(encoding="utf-8"), {})
            self.assertEqual(len(sample_errs), 1)
            self.assertIn("missing-file.md", sample_errs[0])

    def test_template_contracts_runner_skill_syntax_and_no_manual_disk_read(self) -> None:
        import re

        pstack_doc = (
            REPO_ROOT / "skills" / "bstack-setup" / "references" / "docs" / "guide" / "workflow" / "pstack.md"
        )
        self.assertTrue(pstack_doc.is_file(), "Generic workflow/pstack.md reference must exist")

        for wf_rel in ("bootstrap.md", "migrate.md", "update.md"):
            wf_text = (REPO_ROOT / "skills" / "bstack-setup" / "workflows" / wf_rel).read_text(encoding="utf-8")
            self.assertIn("docs/guide/workflow/{planning,implementation,pstack,review-and-landing}.md", wf_text)

        # Preserve model catalog entries and pstack harness mapping in agent-environment.md
        env_doc = (
            REPO_ROOT / "skills" / "bstack-setup" / "references" / "docs" / "agents" / "agent-environment.md"
        ).read_text(encoding="utf-8")
        for expected in ("Opus 5.6", "GLM-5.4", "MiniMax M4", "## pstack harness mapping"):
            self.assertIn(expected, env_doc)

        # Native skill invocation triggers across Claude Code, Codex ($), agy/Cursor, and pi
        for rel_path in (
            "skills/bstack-control/references/host.md",
            "skills/bstack-control/references/pair-brief.md",
            "skills/bstack-pair/SKILL.md",
            "skills/bstack-setup/references/docs/guide/workflow.md",
            "skills/bstack-setup/references/docs/guide/workflow/pstack.md",
            "skills/bstack-setup/references/docs/agents/agent-setup.md",
        ):
            doc = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
            self.assertIn("/pstack:poteto-mode", doc, f"{rel_path} missing Claude trigger")
            self.assertIn("$pstack:poteto-mode", doc, f"{rel_path} missing Codex $ trigger")
            self.assertIn("/skill:", doc, f"{rel_path} missing pi trigger")

        # Reject affirmative manual SKILL.md disk-reading workarounds across skills/
        affirmative_disk_read_re = re.compile(
            r"(?<!never\s)(?<!not\s)(?<!than\s)(?<!bypass\s)(?:read\s+its\s+`?SKILL\.md`?\s+directly"
            r"|manually\s+read\s+`?SKILL\.md`?\s+off\s+disk)",
            re.IGNORECASE,
        )
        for path in sorted((REPO_ROOT / "skills").rglob("*.md")):
            for lineno, line in _strip_fenced_lines(path.read_text(encoding="utf-8")):
                low = line.lower()
                if any(neg in low for neg in ("never ", "do not ", "rather than", "instead of", "not by ")):
                    continue
                self.assertIsNone(
                    affirmative_disk_read_re.search(line),
                    f"{path.relative_to(REPO_ROOT)}:{lineno}: affirmative manual SKILL.md disk-read wording",
                )

    def test_private_pattern_scanner_uses_external_input_without_hardcoding_secrets(self) -> None:
        # Synthetic self-test proves scanner detects leaks without embedding real private identifiers.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            clean_f = tmp_path / "clean.md"
            dirty_f = tmp_path / "dirty.md"
            clean_f.write_text("Generic <project-name> template.\n", encoding="utf-8")
            dirty_f.write_text("Leaked SYNTHETIC_PRIVATE_TOKEN_XYZ.\n", encoding="utf-8")
            hits = _scan_paths_for_patterns([clean_f, dirty_f], ["SYNTHETIC_PRIVATE_TOKEN_XYZ"])
            self.assertEqual(len(hits), 1)
            self.assertIn("dirty.md", hits[0])

        # Optional local audit when caller supplies an untracked patterns file via env var.
        pat_file = os.environ.get("BSTACK_PRIVATE_PATTERNS_FILE", "").strip()
        if pat_file:
            patterns = [
                ln.strip()
                for ln in Path(pat_file).read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            tracked_paths = [
                p
                for root in (REPO_ROOT / "skills", REPO_ROOT / "scripts", REPO_ROOT / "docs", REPO_ROOT / "tests")
                for p in root.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts
            ]
            self.assertEqual(_scan_paths_for_patterns(tracked_paths, patterns), [])


if __name__ == "__main__":
    unittest.main()
