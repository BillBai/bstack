"""Unit and smoke tests for scripts/bstack-check-acceptance."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "bstack-check-acceptance"


class TestBstackCheckAcceptance(unittest.TestCase):
    def run_checker(self, target: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SCRIPT), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_clean_change_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-clean"
            (change / "tickets").mkdir(parents=True)
            (change / "spec.md").write_text(
                "Status: complete\nStage: acceptance\n\nAll decisions confirmed.\n",
                encoding="utf-8",
            )
            (change / "tickets" / "01-core.md").write_text(
                "# 01: Core\n\nStatus: completed\n\n- [x] Implement core\n- [x] Add tests\n"
                "\n```markdown\n- [ ] Example checkbox in fenced code block is ignored\n```\n",
                encoding="utf-8",
            )
            (change / "tickets" / "02-wip.md").write_text(
                "# 02: WIP\n\nStatus: in progress\n\n- [ ] Still pending\n",
                encoding="utf-8",
            )

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("[PASS] pending owner confirmation: 0 found", res.stdout)
            self.assertIn("[PASS] residual grill.md: none", res.stdout)
            self.assertIn("[PASS] completed tickets with unchecked checkboxes: 0 found", res.stdout)

    def test_detects_cross_line_pending_owner_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-pending"
            change.mkdir()
            (change / "spec.md").write_text(
                "Decision A (pending\n  owner\nconfirmation).\n\n"
                "> Decision B (PENDING OWNER\n> confirmation)\n",
                encoding="utf-8",
            )

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("[FAIL] pending owner confirmation: 2 found", res.stdout)
            self.assertIn("spec.md:1:", res.stdout)
            self.assertIn("spec.md:5:", res.stdout)

    def test_detects_residual_grill_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-grill"
            change.mkdir()
            (change / "spec.md").write_text("Status: approved\n", encoding="utf-8")
            (change / "grill.md").write_text("Leftover grill notes\n", encoding="utf-8")

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("[FAIL] residual grill.md: 1 found", res.stdout)
            self.assertIn("grill.md", res.stdout)

    def test_detects_unchecked_box_in_completed_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-tickets"
            (change / "tickets").mkdir(parents=True)
            (change / "tickets" / "01-done.md").write_text(
                "# 01: Done\n\nStatus: completed (2026-11-20)\n\n"
                "- [x] First criterion\n"
                "- [ ] Forgot to check this box\n",
                encoding="utf-8",
            )
            (change / "tickets" / "02-complete.md").write_text(
                "# 02: Complete\n\n**Status:** complete\n\n"
                "* [ ] Unchecked with asterisk\n",
                encoding="utf-8",
            )

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn(
                "[FAIL] completed tickets with unchecked checkboxes: 2 found", res.stdout
            )
            self.assertIn("tickets/01-done.md:6:", res.stdout)
            self.assertIn("tickets/02-complete.md:5:", res.stdout)

    def test_missing_directory_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = self.run_checker(Path(tmp) / "does-not-exist")
            self.assertEqual(res.returncode, 2)
            self.assertIn("Error: change directory not found", res.stderr)


if __name__ == "__main__":
    unittest.main()
