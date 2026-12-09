"""Unit tests for scripts/bstack-board."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BOARD_SCRIPT = REPO_ROOT / "scripts" / "bstack-board"


def _load_board_module():
    loader = importlib.machinery.SourceFileLoader("bstack_board_mod", str(BOARD_SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


board = _load_board_module()


class TestBstackBoard(unittest.TestCase):
    def test_cjk_display_width_and_truncation(self) -> None:
        self.assertEqual(board.display_width("hello"), 5)
        self.assertEqual(board.display_width("中文测试"), 8)
        self.assertEqual(board.display_width("a中b"), 4)
        tr = board.truncate_display("中文测试abc", 6)
        self.assertLessEqual(board.display_width(tr), 6)
        self.assertTrue(tr.endswith("…"))
        padded = board.pad_display("进度: 中", 12)
        self.assertEqual(board.display_width(padded), 12)

    def test_parse_status_md_slim_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "status.md"
            p.write_text(
                "# Status: demo\n\n"
                "Updated: 2026-12-09 10:00\n"
                "Host: rex | Default work-session: claude/opus/high | Mode: active (event-driven)\n"
                "Quota: claude 7d-limit -> fallback agy/neon\n"
                "Plan: demo/docs/plans/progress.md\n\n"
                "## Needs you\n"
                "1. `feat-a` (tab `work:feat-a`): approve spec.\n\n"
                "## Overlaps\n"
                "none\n\n"
                "## Work\n"
                "| Work | Branch | Session | Stage | State | Waiting on | Progress |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n"
                "| `feat-a` | `feat/a` | `work-feat-a` | Spec | waiting | owner | Draft ready |\n"
                "| `old-b` | `feat/b` | closed | Landed | closed | nobody | Done |\n\n"
                "## Queue\n"
                "### Main Line\n"
                "- [x] Step 1: init\n"
                "- [~] Step 2: feat-a\n"
                "- [ ] Step 3: feat-c\n\n"
                "## Recently landed\n"
                "- 2026-12-08 `abcdef12` `old-b` — Shipped B\n\n"
                "## Policies\n"
                "- Always run unit tests before review.\n\n"
                "## To-dos and ideas\n"
                "- 2026-12-09: Add dark theme.\n",
                encoding="utf-8",
            )
            doc = board.parse_status_md(p)
            self.assertEqual(doc.host, "rex")
            self.assertEqual(doc.default_runner, "claude/opus/high")
            self.assertIn("7d-limit", doc.quota)
            self.assertEqual(doc.plan_path, "demo/docs/plans/progress.md")
            self.assertEqual(len(doc.needs_you), 1)
            self.assertEqual(doc.overlaps, [])
            self.assertEqual(len(doc.active_work), 1)
            self.assertEqual(len(doc.closed_work), 1)
            self.assertEqual([(q.state, q.group) for q in doc.queue], [("x", "Main Line"), ("~", "Main Line"), (" ", "Main Line")])
            self.assertEqual(len(doc.recently_landed), 1)
            self.assertEqual(len(doc.policies), 1)
            self.assertEqual(len(doc.ideas), 1)

    def test_parse_progress_md_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "progress.md"
            p.write_text(
                "# M1 progress\n\n"
                "## Iteration 1\n"
                "| Change | Scope | Started | Landed | Duration | Record |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| C1 | Foundation | 2026-12-05 | 2026-12-08 | 4d | spec.md |\n"
                "| C2 | Pass upgrade | 2026-12-09 | — | — | — |\n"
                "| C3 | String enc | — | — | — | — |\n",
                encoding="utf-8",
            )
            items = board.parse_progress_md(p)
            self.assertEqual([(i.state, i.label.split(":")[0]) for i in items], [("x", "C1"), ("~", "C2"), (" ", "C3")])

    def test_scan_worktree_tickets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wt = Path(tmp) / "feat-alpha"
            tdir = wt / "work-docs" / "feat-alpha" / "tickets"
            tdir.mkdir(parents=True)
            (wt / "work-docs" / "feat-alpha" / "spec.md").write_text(
                "# Alpha\n\n**Status:** approved\n**Stage:** implementation (tickets 01-03)\n",
                encoding="utf-8",
            )
            (tdir / "01-a.md").write_text("# 01\n**Status:** done\n- [x] ok\n", encoding="utf-8")
            (tdir / "02-b.md").write_text("# 02\n- [x] a\n- [x] b\n", encoding="utf-8")
            (tdir / "03-c.md").write_text("# 03\n- [x] a\n- [ ] pending\n", encoding="utf-8")
            st, sg, dn, tot = board.scan_worktree_tickets(wt, slug_hint="feat-alpha")
            self.assertEqual(st, "approved")
            self.assertIn("implementation", sg)
            self.assertEqual((dn, tot), (2, 3))

    def test_render_control_and_chief_exact_box_widths(self) -> None:
        ctrl_snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:34",
            disk="200 GB Finder / 100Gi df",
            status=board.StatusDoc(
                title="Status: demo",
                host="rex",
                default_runner="claude/opus/high",
                quota="claude limit -> fallback agy/neon",
                needs_you=["feat-a (tab work:feat-a): 等待老板确认设计方案"],
                active_work=[
                    board.WorkRow(
                        work="feat-a (M1 主线第 1 步)",
                        branch="feat/a",
                        session="work-feat-a",
                        stage="Implementation",
                        state="working",
                        progress="推进中",
                    )
                ],
                recently_landed=["2026-12-08 `12345678` `init-core` — 初始版本落地"],
                policies=["关键安全合规任务仅派发 agy/neon"],
                ideas=["2026-12-09: 调研远程测试机"],
            ),
            archive=["2026-12-01 `00001111` `bootstrap` — 仓库初始化"],
            live_sessions=[
                {"host": "rex", "name": "work-feat-a", "label": "work:feat-a", "runner": "claude", "state": "working", "pane_id": "block:b2"}
            ],
            repos=[board.RepoInfo(name="demo", path=Path("/tmp/demo_workspace/demo"), branch="main", head_sha="12345678")],
            worktrees=[
                board.WorktreeInfo(
                    repo="demo",
                    path=Path("/tmp/demo_workspace/worktrees/demo/feat-a"),
                    branch="feat/a",
                    head_sha="99887766",
                    commits_ahead=5,
                    last_commit_age="3m ago",
                    last_commit_subject="feat: add core pipeline",
                    spec_stage="implementation",
                    tickets_done=3,
                    tickets_total=5,
                )
            ],
            plan_queue=[
                board.QueueItem("x", "Step 1: init-core", group="Main"),
                board.QueueItem("~", "Step 2: feat-a", group="Main"),
                board.QueueItem(" ", "Step 3: feat-b", group="Main"),
            ],
            plan_source="status.md",
        )
        for w in (80, 108, 130):
            for view in ("board", "roadmap", "archive", "ideas"):
                lines = board.render_board_lines(ctrl_snap, w, view=view)
                self.assertGreater(len(lines), 3)
                for ln in lines:
                    self.assertEqual(
                        board.display_width(ln.text),
                        w,
                        f"control view={view} width={w} bad line ({board.display_width(ln.text)}): {ln.text!r}",
                    )

        chief_snap = board.BoardSnapshot(
            role="chief",
            cwd=Path("/tmp/chief_workspace"),
            collected_at="12:34",
            disk="200 GB Finder / 100Gi df",
            status=board.StatusDoc(
                title="Status: chief",
                needs_you=["chief / retro (tab work:retro): waiting"],
                active_work=[board.WorkRow(work="chief / retro", state="working", progress="进行中")],
                ideas=["整理月报模板"],
            ),
            archive=["2026-12-01 `sync-fleet` — 同步配置"],
            live_sessions=[
                {"host": "rex", "name": "ctrl-demo", "label": "ctrl:demo", "runner": "agy", "state": "idle", "pane_id": "block:b1"},
                {"host": "herdr", "name": "work-beta", "label": "work:beta", "runner": "claude", "state": "blocked", "pane_id": "w1:p2"},
            ],
            projects=[
                (
                    board.ProjectEntry(name="demo", workspace=Path("/tmp/demo_workspace")),
                    ctrl_snap.status,
                    ctrl_snap.repos,
                    ctrl_snap.worktrees,
                )
            ],
        )
        for w in (80, 108, 130):
            for view in ("board", "roadmap", "archive", "ideas"):
                lines = board.render_board_lines(chief_snap, w, view=view)
                self.assertGreater(len(lines), 3)
                for ln in lines:
                    self.assertEqual(
                        board.display_width(ln.text),
                        w,
                        f"chief view={view} width={w} bad line ({board.display_width(ln.text)}): {ln.text!r}",
                    )

    def test_cli_once_runs_cleanly_on_temp_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "proj_workspace"
            (ws / "control").mkdir(parents=True)
            (ws / "control" / "status.md").write_text(
                "# Status: proj\n\nUpdated: 2026-12-09 10:00\n\n## Needs you\nnone\n\n## Queue\n- [ ] First task\n",
                encoding="utf-8",
            )
            res = subprocess.run(
                [str(BOARD_SCRIPT), "--once", "--cols", "96", "--cwd", str(ws), "--no-host-probe"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("PROJ BOARD", res.stdout)
            self.assertIn("First task", res.stdout)


if __name__ == "__main__":
    unittest.main()
