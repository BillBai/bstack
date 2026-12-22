"""Unit and smoke tests for scripts/bstack-check-acceptance."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "bstack-check-acceptance"


class TestBstackCheckAcceptance(unittest.TestCase):
    def run_checker(self, target: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SCRIPT), *extra_args, str(target)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_clean_change_passes_and_supports_implemented_and_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-clean"
            (change / "tickets").mkdir(parents=True)
            (change / "spec.md").write_text(
                "Status: complete\nStage: acceptance\n\nAll decisions confirmed.\n",
                encoding="utf-8",
            )
            (change / "tickets" / "01-core.md").write_text(
                "# 01: Core\n\nStatus: completed\n**Blocked by:** None (can start immediately).\n\n"
                "- [x] Implement core\n- [x] Add tests\n"
                "\n```markdown\n- [ ] Example checkbox in fenced code block is ignored\n```\n",
                encoding="utf-8",
            )
            (change / "tickets" / "02-impl.md").write_text(
                "# 02: Impl\n\n**Status:** implemented\n**Blocked by:** 01 — Verify 3 modes.\n\n- [x] Done\n",
                encoding="utf-8",
            )
            (change / "tickets" / "03-done.md").write_text(
                "# 03: Final\n\n- **Status:** `done`\n**Blocked by:** 01, 02 (D01's order).\n\n- [x] Shipped\n",
                encoding="utf-8",
            )

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("[PASS] pending owner confirmation: 0 found", res.stdout)
            self.assertIn("[PASS] residual grill.md: none", res.stdout)
            self.assertIn("[PASS] completed tickets with unchecked checkboxes: 0 found", res.stdout)
            self.assertIn("[PASS] incomplete tickets: 0 found", res.stdout)
            self.assertIn("[PASS] completed tickets blocked by incomplete dependencies: 0 found", res.stdout)

    def test_detects_cross_line_and_wrapped_blockquote_pending_across_subdirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-pending"
            (change / "tickets").mkdir(parents=True)
            (change / "spec.md").write_text(
                "Decision A (pending\n  owner\nconfirmation).\n\n"
                "> Decision B (PENDING OWNER\n> confirmation)\n\n"
                "> Decision C (pending\n> owner confirmation)\n",
                encoding="utf-8",
            )
            (change / "tickets" / "01-t.md").write_text(
                "# 01\nStatus: done\n\n> Note: pending\n> > owner confirmation\n",
                encoding="utf-8",
            )

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("[FAIL] pending owner confirmation: 4 found", res.stdout)
            self.assertIn("spec.md:1:", res.stdout)
            self.assertIn("spec.md:5:", res.stdout)
            self.assertIn("spec.md:8:", res.stdout)
            self.assertIn("tickets/01-t.md:4:", res.stdout)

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

    def test_detects_unchecked_box_in_completed_implemented_and_done_tickets(self) -> None:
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
            (change / "tickets" / "03-impl.md").write_text(
                "# 03: Impl\n\n**Status:** implemented\n\n"
                "- [ ] Forgot impl box\n",
                encoding="utf-8",
            )
            (change / "tickets" / "04-done-word.md").write_text(
                "# 04: Done word\n\nStatus: done\n\n"
                "+ [ ] Forgot done box\n",
                encoding="utf-8",
            )

            res = self.run_checker(change)
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn(
                "[FAIL] completed tickets with unchecked checkboxes: 4 found", res.stdout
            )
            self.assertIn("tickets/01-done.md:6:", res.stdout)
            self.assertIn("tickets/02-complete.md:5:", res.stdout)
            self.assertIn("tickets/03-impl.md:5:", res.stdout)
            self.assertIn("tickets/04-done-word.md:5:", res.stdout)

    def test_incomplete_tickets_fail_final_acceptance_but_pass_with_allow_wip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i1-wip"
            (change / "tickets").mkdir(parents=True)
            (change / "spec.md").write_text("Status: approved\n", encoding="utf-8")
            (change / "tickets" / "01-core.md").write_text(
                "# 01: Core\n\nStatus: done\n**Blocked by:** None.\n\n- [x] Core done\n",
                encoding="utf-8",
            )
            (change / "tickets" / "02-wip.md").write_text(
                "# 02: WIP\n\nStatus: in progress\n**Blocked by:** 01.\n\n- [ ] Still pending\n",
                encoding="utf-8",
            )

            # Final acceptance (default) errors on incomplete ticket 02
            res_final = self.run_checker(change)
            self.assertEqual(res_final.returncode, 1, res_final.stdout + res_final.stderr)
            self.assertIn("[FAIL] incomplete tickets: 1 found", res_final.stdout)
            self.assertIn("tickets/02-wip.md", res_final.stdout)
            self.assertIn("[PASS] completed tickets blocked by incomplete dependencies: 0 found", res_final.stdout)

            # Non-final check (--allow-wip) succeeds when no completed ticket violates Blocked by
            res_wip = self.run_checker(change, "--allow-wip")
            self.assertEqual(res_wip.returncode, 0, res_wip.stdout + res_wip.stderr)
            self.assertIn("[SKIP] incomplete tickets check (--allow-wip)", res_wip.stdout)

    def test_completed_ticket_blocked_by_incomplete_upstream_fails_even_with_allow_wip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "m1-i5-deps"
            (change / "tickets").mkdir(parents=True)
            (change / "spec.md").write_text("Status: approved\n", encoding="utf-8")
            (change / "tickets" / "01-slot-rule.md").write_text(
                "# 01: Slot rule\n\nStatus: in progress\n**Blocked by:** None.\n\n- [ ] Reopened\n",
                encoding="utf-8",
            )
            (change / "tickets" / "02-unrelated-wip.md").write_text(
                "# 02: Unrelated\n\nStatus: not started\n",
                encoding="utf-8",
            )
            (change / "tickets" / "03-compile-route.md").write_text(
                "# 03: Compile route\n\n**Status:** implemented\n"
                "**Blocked by:** [01-slot-rule.md](01-slot-rule.md)\n\n- [x] Done\n",
                encoding="utf-8",
            )
            (change / "tickets" / "04-layout-capture.md").write_text(
                "# 04: Layout capture\n\nStatus: not started\n",
                encoding="utf-8",
            )
            (change / "tickets" / "05-xcode.md").write_text(
                "# 05: Xcode\n\n**Status:** done\n"
                "**Blocked by:** 03 (compile route);\n"
                "04 (layout filter — verify 2 modes).\n\n- [x] Checked\n",
                encoding="utf-8",
            )

            # Both default and --allow-wip must catch 03->01 and 05->04 (and NOT false-match prose "2 modes" to 02!)
            for extra in ((), ("--allow-wip",)):
                res = self.run_checker(change, *extra)
                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                self.assertIn(
                    "[FAIL] completed tickets blocked by incomplete dependencies: 2 found",
                    res.stdout,
                )
                self.assertIn("tickets/03-compile-route.md is blocked by incomplete ticket tickets/01-slot-rule.md", res.stdout)
                self.assertIn("tickets/05-xcode.md is blocked by incomplete ticket tickets/04-layout-capture.md", res.stdout)
                self.assertNotIn("02-unrelated-wip.md", res.stdout.split("blocked by incomplete dependencies")[1])

    def test_b08_blocked_by_ignores_technical_prose_and_parses_bullet_link_continuations(self) -> None:
        cases = [
            # (blocked_by_block, expected_upstream_rels)
            ("**Blocked by:** 01 (64-bit ABI)\n", ["tickets/01-core.md"]),
            ("**Blocked by:** 01 (2-phase init)\n", ["tickets/01-core.md"]),
            ("**Blocked by:** None (2-phase init)\n", []),
            ("**Blocked by:** None (supports modes 1 and 2)\n", []),
            ("**Blocked by:** 01 (supports modes 1 & 2)\n", ["tickets/01-core.md"]),
            ("**Blocked by:**\n- [01-core.md](01-core.md)\n", ["tickets/01-core.md"]),
            ("**Blocked by:**\n\n- [core](01-core.md)\n", ["tickets/01-core.md"]),
            ("**Blocked by:** [core](01-core.v2.md)\n", []),
            ("**Blocked by:** 01 (supports\n2 modes)\n", ["tickets/01-core.md"]),
        ]
        for idx, (blk_block, expected_ups) in enumerate(cases):
            with self.subTest(case=idx, blk_block=blk_block):
                with tempfile.TemporaryDirectory() as tmp:
                    change = Path(tmp) / f"case-{idx}"
                    (change / "tickets").mkdir(parents=True)
                    (change / "spec.md").write_text("Status: approved\n", encoding="utf-8")
                    (change / "tickets" / "01-core.md").write_text("# 01\nStatus: in progress\n", encoding="utf-8")
                    (change / "tickets" / "02-extra.md").write_text("# 02\nStatus: in progress\n", encoding="utf-8")
                    (change / "tickets" / "03-done.md").write_text(
                        f"# 03\nStatus: done\n{blk_block}\n- [x] ok\n", encoding="utf-8"
                    )

                    for mode_args in ((), ("--allow-wip",)):
                        res = self.run_checker(change, *mode_args)
                        if expected_ups:
                            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                            self.assertIn(
                                f"[FAIL] completed tickets blocked by incomplete dependencies: {len(expected_ups)} found",
                                res.stdout,
                            )
                            dep_section = res.stdout.split("blocked by incomplete dependencies")[1]
                            for up in expected_ups:
                                self.assertIn(f"tickets/03-done.md is blocked by incomplete ticket {up}", dep_section)
                            self.assertNotIn("02-extra.md", dep_section)
                        else:
                            self.assertIn(
                                "[PASS] completed tickets blocked by incomplete dependencies: 0 found",
                                res.stdout,
                            )
                            if mode_args == ("--allow-wip",):
                                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                            else:
                                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)

    def test_pstack_change_md_clean_and_pending_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clean = Path(tmp) / "pstack-clean"
            clean.mkdir()
            (clean / "change.md").write_text(
                "**Status:** in progress (2026-12-22)\n"
                "**Stage:** Gate 2 acceptance\n\n"
                "## Why\nStreamline parser.\n\n## Verification\nAll suites passed.\n",
                encoding="utf-8",
            )
            res_ok = self.run_checker(clean)
            self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
            self.assertIn("[PASS] pending owner confirmation: 0 found", res_ok.stdout)
            self.assertIn("[PASS] incomplete tickets: 0 found", res_ok.stdout)

            pending = Path(tmp) / "pstack-pending"
            pending.mkdir()
            (pending / "change.md").write_text(
                "**Status:** in progress\n**Stage:** Gate 2\n\n"
                "Fallback timeout defaults to 30s (pending\nowner confirmation).\n",
                encoding="utf-8",
            )
            res_fail = self.run_checker(pending)
            self.assertEqual(res_fail.returncode, 1, res_fail.stdout + res_fail.stderr)
            self.assertIn("[FAIL] pending owner confirmation: 1 found", res_fail.stdout)
            self.assertIn("change.md:4:", res_fail.stdout)

    def test_missing_directory_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = self.run_checker(Path(tmp) / "does-not-exist")
            self.assertEqual(res.returncode, 2)
            self.assertIn("Error: change directory not found", res.stderr)


if __name__ == "__main__":
    unittest.main()
