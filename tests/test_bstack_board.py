"""Unit tests for scripts/bstack-board."""

from __future__ import annotations

import errno
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
            st, sg, dn, tot, ch_dir = board.scan_worktree_tickets(wt, slug_hint="feat-alpha")
            self.assertEqual(st, "approved")
            self.assertIn("implementation", sg)
            self.assertEqual((dn, tot), (2, 3))
            self.assertEqual(ch_dir, wt / "work-docs" / "feat-alpha")

    def test_parse_progress_md_status_column_and_projects_paths(self) -> None:
        """Regression tests for I4 (Status column misparse) and I6 (non-/Users paths)."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "progress.md"
            p.write_text(
                "## Iteration 1\n"
                "| Change | Status |\n"
                "| --- | --- |\n"
                "| A | Not started |\n"
                "| B | Blocked |\n"
                "| C | Pending |\n"
                "| D | TODO |\n"
                "| E | In progress |\n"
                "| F | Done |\n",
                encoding="utf-8",
            )
            items = board.parse_progress_md(p)
            self.assertEqual(
                [(i.state, i.label) for i in items],
                [(" ", "A"), (" ", "B"), (" ", "C"), (" ", "D"), ("~", "E"), ("x", "F")],
            )

            proj_md = Path(tmp) / "projects.md"
            proj_md.write_text(
                "# Projects\n\n"
                "- **alpha**: see https://github.com/acme/alpha; workspace `~/work/alpha_workspace`, checkout /home/dev/alpha\n"
                "- **beta**: workspace `/Volumes/Dev/beta_workspace`, checkout `/Volumes/Dev/beta_workspace/beta`\n"
                "- **gamma**: standalone `/home/dev/gamma`\n",
                encoding="utf-8",
            )
            entries = board.parse_projects_md(proj_md)
            self.assertEqual(len(entries), 3)
            self.assertIsNotNone(entries[0].workspace)
            self.assertTrue(str(entries[0].workspace).endswith("/work/alpha_workspace"))
            self.assertEqual(entries[0].checkout, Path("/home/dev/alpha"))
            self.assertEqual(entries[1].workspace, Path("/Volumes/Dev/beta_workspace"))
            self.assertEqual(entries[2].checkout, Path("/home/dev/gamma"))

    def test_match_live_session_and_worktree_exact_first(self) -> None:
        """Regression tests for I5."""
        sessions = [
            {"host": "rex", "name": "ctrl-api", "label": "ctrl:other", "pane_id": "block:c1", "workspace_id": "s2"},
            {"host": "rex", "name": "api", "label": "work:api", "pane_id": "block:w1", "workspace_id": "s1"},
        ]
        row = board.WorkRow(work="api", branch="feat/api", session="")
        matched = board._match_live_session(row, sessions, workspace_id="s1")
        self.assertIsNotNone(matched)
        self.assertEqual(matched["pane_id"], "block:w1")
        # Even if only ctrl-api exists, a work row must never match a ctrl-* coordinator
        self.assertIsNone(board._match_live_session(row, [sessions[0]]))

        wts = [
            board.WorktreeInfo(repo="r", path=Path("/w/fix-login-ui"), branch="feat/fix-login-ui", head_sha="11111111"),
            board.WorktreeInfo(repo="r", path=Path("/w/ui-work"), branch="feat/ui", head_sha="22222222"),
        ]
        row_ui = board.WorkRow(work="ui", branch="feat/ui")
        m_wt = board._match_worktree(row_ui, wts)
        self.assertIsNotNone(m_wt)
        self.assertEqual(m_wt.branch, "feat/ui")

    def test_dir_watcher_detects_in_place_edit_and_bounds_fds(self) -> None:
        """Regression tests for I7 (bounded FDs) and I8 (in-place file writes)."""
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "status.md"
            f.write_text("v1\n", encoding="utf-8")
            watcher = board.DirWatcher([f, f.parent])
            try:
                self.assertFalse(watcher.changed(0.01))
                # In-place write (not atomic rename)
                with f.open("r+", encoding="utf-8") as fh:
                    fh.write("v2-updated\n")
                    fh.flush()
                self.assertTrue(watcher.changed(0.1), "DirWatcher should detect in-place edits via file FD")
            finally:
                watcher.close()

            # Bounded watch targets even when worktree has many historical work-docs dirs (I7)
            wt = Path(tmp) / "wt1"
            for i in range(60):
                d = wt / "work-docs" / f"old-{i:02d}" / "tickets"
                d.mkdir(parents=True)
            snap = board.BoardSnapshot(
                role="control",
                cwd=Path(tmp),
                collected_at="00:00",
                disk="ok",
                status=board.StatusDoc(),
                archive=[],
                live_sessions=[],
                worktrees=[board.WorktreeInfo(repo="r", path=wt, branch="feat/x", head_sha="1234", matched_change_dir=wt / "work-docs" / "old-00")],
            )
            targets = board._watch_targets(snap)
            self.assertLessEqual(len(targets), 10)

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

    def test_wrap_display_cjk_english_zero_truncation(self) -> None:
        text = "已提交 772ad70c，等待老板确认是否启动 pre-landing 全量 CI 验证流程。"
        wrapped = board.wrap_display(text, 22)
        self.assertGreater(len(wrapped), 1)
        for ln in wrapped:
            self.assertLessEqual(board.display_width(ln), 22)
            self.assertFalse(ln.startswith(("，", "。", "、")), f"leading CJK punct: {ln!r}")
            self.assertNotIn("…", ln)
        joined = "".join(ln.replace(" ", "") for ln in wrapped)
        self.assertEqual(joined, text.replace(" ", ""))

    def test_parse_needs_item_strips_prefix_handles_colon_in_parens_and_matches_session(self) -> None:
        sessions = [
            {
                "host": "rex",
                "name": "work-m1-side-7-ci-release-devche",
                "label": "work:m1-side-7-ci-release-devchecks",
                "runner": "antigravity",
                "state": "done",
                "pane_id": "block:b7",
                "workspace_id": "s1",
            }
        ]
        raw = (
            "work-m1-side-7-ci-release-devche (Rex tab work:m1-side-7-ci-release-devchecks): "
            "round 1 review complete; confirm full CI gate."
        )
        title, body, tgt = board.parse_needs_item(raw, sessions, workspace_id="s1")
        self.assertEqual(title, "m1-side-7-ci-release-devchecks")
        self.assertEqual(body, "Round 1 review complete; confirm full CI gate.")
        self.assertIsNotNone(tgt)
        self.assertEqual(tgt["pane_id"], "block:b7")

        # Prose-sentence head without tab hint stays readable
        t2, b2, tgt2 = board.parse_needs_item(
            "Pick the next active change from OCS master (6fca6d6e): recommended rfix-unzip.",
            sessions,
        )
        self.assertEqual(t2, "Pick the next active change from OCS master")
        self.assertEqual(b2, "Recommended rfix-unzip.")
        self.assertIsNone(tgt2)

    def test_scan_worktree_tickets_exact_dir_lock_and_multiline_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wt = Path(tmp) / "m1-i5-objc-cpp-hotfix-skeleton"
            # Exact slug directory exists with only grill.md (no spec.md yet)
            (wt / "work-docs" / "m1-i5-objc-cpp-hotfix-skeleton").mkdir(parents=True)
            (wt / "work-docs" / "m1-i5-objc-cpp-hotfix-skeleton" / "grill.md").write_text("# Grill\n", encoding="utf-8")
            # Historical landed sibling sharing tokens 'objc' and 'cpp'
            old = wt / "work-docs" / "cpp-objc-fixtures"
            (old / "tickets").mkdir(parents=True)
            (old / "spec.md").write_text(
                "# Old\n\n**Status:** landed\n**Stage:** landed. Old change.\n",
                encoding="utf-8",
            )
            (old / "tickets" / "01.md").write_text("**Status:** done\n", encoding="utf-8")

            st, sg, dn, tot, ch_dir = board.scan_worktree_tickets(
                wt, slug_hint="m1-i5-objc-cpp-hotfix-skeleton-feat/m1-i5-objc-cpp-hotfix-skeleton"
            )
            self.assertEqual((st, sg, dn, tot), ("", "", 0, 0))
            self.assertEqual(ch_dir, wt / "work-docs" / "m1-i5-objc-cpp-hotfix-skeleton")

            # Multi-line wrapped Stage paragraph extracts concise first sentence cleanly
            (wt / "work-docs" / "m1-i5-objc-cpp-hotfix-skeleton" / "spec.md").write_text(
                "# Spec\n\n**Status:** draft\n**Stage:** spec design review. Round 1 with Codex\nwhich the owner is reviewing.\n",
                encoding="utf-8",
            )
            st2, sg2, _, _, _ = board.scan_worktree_tickets(
                wt, slug_hint="m1-i5-objc-cpp-hotfix-skeleton-feat/m1-i5-objc-cpp-hotfix-skeleton"
            )
            self.assertEqual(st2, "draft")
            self.assertEqual(sg2, "spec design review")

    def test_kanban_breakpoints_zero_truncation_scroll_and_help_overlay(self) -> None:
        long_q = (
            "Round 1 code review complete (772ad70c, doc blocker fixed); waiting on your disposition "
            "of 3 non-blocking suggestions and approval to run the pre-landing full CI gate."
        )
        snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:34",
            disk="200 GB Finder / 100Gi df",
            status=board.StatusDoc(
                title="Status: demo",
                host="rex",
                default_runner="claude/opus/high",
                needs_you=[f"work-demo-a (Rex tab work:demo-a): {long_q}"],
                active_work=[
                    board.WorkRow(
                        work="demo-a",
                        branch="feat/demo-a",
                        session="work-demo-a",
                        stage="Pre-review gate",
                        state="waiting",
                        progress="Implemented fixture round and passed light CI; waiting on owner.",
                    )
                ],
                recently_landed=[
                    "2026-12-09 5051d489 prev-change — Full summary with CI #606 and zero failures."
                ],
                policies=["Review cap: never waive the 2-round hard cap on design or code review."],
                ideas=["2026-12-09 (demo): Evaluate remote test fleet integration."],
            ),
            archive=["2026-12-01 `00001111` `bootstrap` — Initial repo setup"],
            live_sessions=[
                {
                    "host": "rex",
                    "name": "work-demo-a",
                    "label": "work:demo-a",
                    "runner": "antigravity",
                    "state": "done",
                    "pane_id": "block:b1",
                    "workspace_id": "s1",
                }
            ],
            workspace_id="s1",
            repos=[board.RepoInfo(name="demo", path=Path("/tmp/demo_workspace/demo"), branch="main", head_sha="5051d489")],
            worktrees=[
                board.WorktreeInfo(
                    repo="demo",
                    path=Path("/tmp/demo_workspace/worktrees/demo/demo-a"),
                    branch="feat/demo-a",
                    head_sha="5051d489",
                    commits_ahead=0,
                    last_commit_age="14d ago",
                    last_commit_subject="unrelated parent commit on main",
                )
            ],
            plan_queue=[
                board.QueueItem("x", "Step 1: done", group="M1 Main Line"),
                board.QueueItem("~", "Step 2: Objective-C & C++ hot-fix skeleton full title", group="M1 Main Line"),
                board.QueueItem(" ", "Step 3: Swift hot-fix skeleton and full test suite", group="M1 Main Line"),
            ],
            plan_source="status.md",
        )

        # Verify 1-col (72), 2-col (100, 120), 3-col (150) exact widths + zero text truncation
        for w in (72, 100, 120, 150):
            frame = board.render_board_frame(snap, w, view="board")
            full_text = "\n".join(ln.text for ln in frame.lines)
            for ln in frame.lines:
                self.assertEqual(board.display_width(ln.text), w, f"width={w}: {ln.text!r}")
            # Full NEEDS YOU question and full UP NEXT text must appear without truncation
            self.assertIn("pre-landing", full_text)
            self.assertIn("CI gate.", full_text)
            self.assertIn("Swift hot-fix", full_text)
            self.assertIn("test suite", full_text)
            self.assertEqual(sum(ln.text.count("…") - ln.text.count("/…") for ln in frame.lines), 0)
            self.assertIn("base 5051d489", full_text)
            self.assertNotIn("unrelated parent commit on main", full_text)
            # Needs You item resolved live jump target
            self.assertIsNotNone(frame.selected_card)
            self.assertIsNotNone(frame.selected_card.focus_target)
            self.assertEqual(frame.selected_card.focus_target["pane_id"], "block:b1")

        # 2-col (100) has 2 columns; 3-col (150) has 3 columns; 1-col (72) has 1 column
        self.assertEqual(len(board.render_board_frame(snap, 72, view="board").col_card_counts), 1)
        self.assertEqual(len(board.render_board_frame(snap, 100, view="board").col_card_counts), 2)
        self.assertEqual(len(board.render_board_frame(snap, 150, view="board").col_card_counts), 3)

        # Fixed short viewport clips independently with scroll hint and exact line widths
        short_frame = board.render_board_frame(snap, 100, view="board", height=16, show_help=True)
        self.assertEqual(len(short_frame.lines), 16)
        for ln in short_frame.lines:
            self.assertEqual(board.display_width(ln.text), 100)
        self.assertIn("KEYBOARD SHORTCUTS", "\n".join(ln.text for ln in short_frame.lines))

    def test_discover_managed_repos_prefers_checkout_and_workspace_stem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "raven_workspace"
            for name in ("llvmm", "raven-ohos", "z-extra"):
                (ws / name / ".git").mkdir(parents=True)
            ordered = board.discover_managed_repos(ws)
            self.assertEqual([p.name for p in ordered], ["raven-ohos", "llvmm", "z-extra"])
            pref = board.discover_managed_repos(ws, preferred=ws / "z-extra")
            self.assertEqual(pref[0].name, "z-extra")

    def test_pair_session_matching_badges_inspector_needs_and_chief_grouping(self) -> None:
        long_main = {
            "host": "rex",
            "name": "work-m1-side-7-ci-release-devche",
            "label": "work:m1-side-7-ci-release-devchecks",
            "runner": "claude",
            "state": "working",
            "pane_id": "block:b10",
            "tab_id": "window:w10",
            "workspace_id": "s1",
        }
        long_pair = {
            "host": "rex",
            "name": "pair-m1-side-7-ci-release-devche",
            "label": "work:m1-side-7-ci-release-devchecks",
            "runner": "antigravity",
            "state": "idle",
            "pane_id": "block:b11",
            "tab_id": "window:w10",
            "workspace_id": "s1",
        }
        fallback_main = {
            "host": "herdr",
            "name": "work-beta",
            "label": "work:beta",
            "runner": "codex",
            "state": "idle",
            "pane_id": "w1:p2",
            "tab_id": "w1:t2",
            "workspace_id": "w1",
        }
        fallback_pair = {
            "host": "herdr",
            "name": "pair-beta",
            "label": "pair:beta",
            "runner": "antigravity",
            "state": "blocked",
            "pane_id": "w1:p3",
            "tab_id": "w1:t3",
            "workspace_id": "w1",
        }
        sessions = [long_pair, long_main, fallback_pair, fallback_main]

        # _match_live_session must never pick pair-* as primary work session (even if listed first or raw IDs in Session)
        row_long = board.WorkRow(
            work="m1-side-7-ci-release-devchecks",
            branch="feat/m1-side-7-ci-release-devchecks",
            session="`work-m1-side-7-ci-release-devche` + `pair-m1-side-7-ci-release-devche` (block:b11, block:b10)",
            stage="Grill",
            state="working",
            progress="Answering design questions",
        )
        main_m = board._match_live_session(row_long, sessions, workspace_id="s1")
        self.assertIsNotNone(main_m)
        self.assertEqual(main_m["pane_id"], "block:b10")
        pair_m = board._match_pair_session(row_long, main_m, sessions, workspace_id="s1")
        self.assertIsNotNone(pair_m)
        self.assertEqual(pair_m["pane_id"], "block:b11")

        # Fallback sibling tab pair:beta matches cleanly even with different tab_id
        row_beta = board.WorkRow(
            work="beta",
            branch="feat/beta",
            session="`work-beta` + `pair-beta`",
            stage="Spec",
            state="idle",
            progress="Drafting spec",
        )
        beta_main = board._match_live_session(row_beta, sessions, workspace_id="w1")
        self.assertIsNotNone(beta_main)
        self.assertEqual(beta_main["pane_id"], "w1:p2")
        beta_pair = board._match_pair_session(row_beta, beta_main, sessions, workspace_id="w1")
        self.assertIsNotNone(beta_pair)
        self.assertEqual(beta_pair["pane_id"], "w1:p3")

        # parse_needs_item prefers main over pair for normal work items, and pair when pair-* is named
        _, _, main_tgt = board.parse_needs_item(
            "work-m1-side-7-ci-release-devche (tab work:m1-side-7-ci-release-devchecks): approve spec",
            sessions,
            workspace_id="s1",
        )
        self.assertIsNotNone(main_tgt)
        self.assertEqual(main_tgt["pane_id"], "block:b10")
        _, _, pair_tgt = board.parse_needs_item(
            "pair-beta (tab pair:beta): blocked on trust dialog",
            sessions,
            workspace_id="w1",
        )
        self.assertIsNotNone(pair_tgt)
        self.assertEqual(pair_tgt["pane_id"], "w1:p3")

        # Render Control board: single cards with +pair:agy and +pair!agy badges + inspector metadata + exact widths
        s1_beta_main = {**fallback_main, "host": "rex", "workspace_id": "s1", "pane_id": "block:b20", "tab_id": "window:w20"}
        s1_beta_pair = {**fallback_pair, "host": "rex", "workspace_id": "s1", "pane_id": "block:b21", "tab_id": "window:w21"}
        ctrl_snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:34",
            disk="200 GB Finder / 100Gi df",
            status=board.StatusDoc(
                title="Status: demo",
                host="rex",
                needs_you=["m1-side-7-ci-release-devchecks (tab work:m1-side-7-ci-release-devchecks): confirm Q3"],
                active_work=[row_long, row_beta],
            ),
            archive=[],
            live_sessions=[long_pair, long_main, s1_beta_pair, s1_beta_main],
            workspace_id="s1",
        )
        for w in (80, 108, 130):
            frame = board.render_board_frame(ctrl_snap, w, view="board")
            full_text = "\n".join(ln.text for ln in frame.lines)
            for ln in frame.lines:
                self.assertEqual(board.display_width(ln.text), w, f"control paired width={w}: {ln.text!r}")
            self.assertIn("+pair:agy", full_text)
            self.assertIn("+pair!agy", full_text)
            # Blocked pair-beta auto-surfaces in NEEDS YOU
            self.assertIn("pair-beta", full_text)
        # Verify IN PROGRESS section has exactly 2 cards (zero duplicate pair cards) and inspector carries Pair metadata
        prog_sec = board._build_control_progress_section(ctrl_snap, 60)
        prog_cards = [c for g in prog_sec.groups for c in g.cards]
        self.assertEqual(len(prog_cards), 2)
        self.assertIn("Pair: pair-m1-side-7-ci-release-devche (agy, idle)", prog_cards[0].inspector_meta)
        self.assertIn("Pair: pair-beta (agy, blocked)", prog_cards[1].inspector_meta)

        # Render Chief board: OUTSIDE WORK shows +pair badge; View 2 groups same-tab pair-* right beneath parent
        chief_snap = board.BoardSnapshot(
            role="chief",
            cwd=Path("/tmp/chief_workspace"),
            collected_at="12:34",
            disk="200 GB Finder / 100Gi df",
            status=board.StatusDoc(
                title="Status: chief",
                active_work=[
                    board.WorkRow(
                        work="chief / m1-side-7-ci-release-devchecks",
                        session="`work-m1-side-7-ci-release-devche` + `pair-m1-side-7-ci-release-devche`",
                        stage="Design",
                        state="working",
                        progress="In review",
                    )
                ],
            ),
            archive=[],
            live_sessions=[long_pair, long_main, fallback_pair, fallback_main],
            workspace_id="s1",
        )
        for w in (80, 108, 130):
            for view in ("board", "roadmap"):
                lines = board.render_board_lines(chief_snap, w, view=view)
                for ln in lines:
                    self.assertEqual(board.display_width(ln.text), w, f"chief paired {view} width={w}: {ln.text!r}")
        v1_text = "\n".join(ln.text for ln in board.render_board_lines(chief_snap, 120, view="board"))
        self.assertIn("+pair:agy", v1_text)
        v2_text = "\n".join(ln.text for ln in board.render_board_lines(chief_snap, 120, view="roadmap"))
        self.assertIn("└ ○ pair-m1-side-7-ci-release-devche", v2_text)
        self.assertLess(
            v2_text.index("work-m1-side-7-ci-release-devche"),
            v2_text.index("pair-m1-side-7-ci-release-devche"),
        )

    def test_pair_board_review_regressions_scope_roles_shared_tabs_and_narrow_rendering(self) -> None:
        """Regression tests for B4, I6, I7, and I8."""
        # I6: cross-workspace and cross-host pair-foo must never badge s1 main work-foo
        s1_main = {"host": "rex", "name": "work-foo", "label": "work:foo", "runner": "claude", "state": "working", "pane_id": "block:m1", "tab_id": "window:w1", "workspace_id": "s1"}
        s2_pair = {"host": "rex", "name": "pair-foo", "label": "pair:foo", "runner": "agy", "state": "blocked", "pane_id": "block:p2", "tab_id": "window:w2", "workspace_id": "s2"}
        h_pair = {"host": "herdr", "name": "pair-foo", "label": "pair:foo", "runner": "agy", "state": "idle", "pane_id": "w1:p2", "tab_id": "w1:t2", "workspace_id": "s1"}
        other_work_pair = {"host": "rex", "name": "pair-foo", "label": "work:bar", "runner": "agy", "state": "idle", "pane_id": "block:p3", "tab_id": "window:w9", "workspace_id": "s1"}
        row_foo = board.WorkRow(work="foo", session="`work-foo` + `pair-foo`", stage="Spec", state="working")
        self.assertIsNone(board._match_pair_session(row_foo, s1_main, [s1_main, s2_pair, h_pair, other_work_pair], workspace_id="s1"))

        # B4: shared tab [work-a, work-b, pair-a] badges ONLY work-a, never work-b; Chief View 2 puts pair-a under work-a
        wa = {"host": "rex", "name": "work-a", "label": "work:shared", "runner": "claude", "state": "working", "pane_id": "block:a", "tab_id": "window:ws", "workspace_id": "s1"}
        wb = {"host": "rex", "name": "work-b", "label": "work:shared", "runner": "codex", "state": "idle", "pane_id": "block:b", "tab_id": "window:ws", "workspace_id": "s1"}
        pa = {"host": "rex", "name": "pair-a", "label": "work:shared", "runner": "agy", "state": "idle", "pane_id": "block:pa", "tab_id": "window:ws", "workspace_id": "s1"}
        self.assertEqual(board._match_pair_session(board.WorkRow(work="a", session="`work-a`"), wa, [wb, wa, pa], workspace_id="s1")["pane_id"], "block:pa")
        self.assertIsNone(board._match_pair_session(board.WorkRow(work="b", session="`work-b`"), wb, [wb, wa, pa], workspace_id="s1"))
        chief_shared = board.BoardSnapshot(role="chief", cwd=Path("/tmp/c"), collected_at="12:00", disk="ok", status=board.StatusDoc(), archive=[], live_sessions=[wb, wa, pa])
        v2_shared = "\n".join(ln.text for ln in board.render_board_lines(chief_shared, 100, view="roadmap"))
        self.assertLess(v2_shared.index("work-a"), v2_shared.index("└ ○ pair-a"))

        # I7: work topic starting with pair- (work-pair-foo + pair-pair-foo) never inverts roles or self-badges
        wpf = {"host": "rex", "name": "work-pair-foo", "label": "work:pair-foo", "runner": "claude", "state": "working", "pane_id": "block:wpf", "tab_id": "window:wpf", "workspace_id": "s1"}
        ppf = {"host": "rex", "name": "pair-pair-foo", "label": "work:pair-foo", "runner": "agy", "state": "idle", "pane_id": "block:ppf", "tab_id": "window:wpf", "workspace_id": "s1"}
        pf_other = {"host": "rex", "name": "pair-foo", "label": "pair:foo", "runner": "agy", "state": "idle", "pane_id": "block:pf", "tab_id": "window:pf", "workspace_id": "s1"}
        _, _, m_wpf = board.parse_needs_item("work-pair-foo (tab work:pair-foo): choose", [wpf, ppf], workspace_id="s1")
        self.assertIsNotNone(m_wpf)
        self.assertEqual(m_wpf["pane_id"], "block:wpf")
        # Stale pair-foo bullet must return None rather than jumping to work-foo
        _, _, m_stale = board.parse_needs_item("pair-foo (tab work:foo): blocked", [s1_main], workspace_id="s1")
        self.assertIsNone(m_stale)
        row_pf = board.WorkRow(work="pair-foo", session="`work-pair-foo` + `pair-pair-foo`")
        main_pf = board._match_live_session(row_pf, [pf_other, wpf, ppf], workspace_id="s1")
        self.assertEqual(main_pf["pane_id"], "block:wpf")
        pair_pf = board._match_pair_session(row_pf, main_pf, [pf_other, wpf, ppf], workspace_id="s1")
        self.assertEqual(pair_pf["pane_id"], "block:ppf")
        # Explicit pair-only row must never self-badge
        self.assertIsNone(board._match_pair_session(board.WorkRow(work="pair-foo", session="`pair-foo`"), pf_other, [pf_other], workspace_id="s1"))

        # I8: at 80 cols with long topic + blocked pair + long commit, +pair!agy keeps alert style and Pair: stays in inspector;
        # Chief View 2 wraps a 48-char tab name at 56 cols without ellipsis
        long_slug = "m1-side-7-ci-release-devchecks-extended-long-topic"
        long_main = {"host": "rex", "name": "work-m1-side-7-ci-release-devche", "label": f"work:{long_slug}", "runner": "claude", "state": "working", "pane_id": "block:lm", "tab_id": "window:wl", "workspace_id": "s1"}
        long_pair = {"host": "rex", "name": "pair-m1-side-7-ci-release-devche", "label": f"work:{long_slug}", "runner": "antigravity", "state": "blocked", "pane_id": "block:lp", "tab_id": "window:wl", "workspace_id": "s1"}
        snap_narrow = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:34",
            disk="200 GB Finder",
            status=board.StatusDoc(
                title="Status: demo",
                active_work=[board.WorkRow(work=long_slug, branch=f"feat/{long_slug}", session="`work-m1-side-7-ci-release-devche` + `pair-m1-side-7-ci-release-devche`", stage="Review", state="working")],
            ),
            archive=[],
            live_sessions=[long_main, long_pair],
            workspace_id="s1",
            worktrees=[board.WorktreeInfo(repo="demo", path=Path(f"/tmp/wt/{long_slug}"), branch=f"feat/{long_slug}", head_sha="23560f98", commits_ahead=3, last_commit_subject="feat(host,board,control,pair): add side-by-side pair-programming companion")],
        )
        # Select the IN PROGRESS card (focus_idx=1 because blocked pair-m1-... is index 0 in NEEDS YOU)
        frame_80 = board.render_board_frame(snap_narrow, 80, view="board", focus_col=0, focus_idx=1)
        alert_spans = [sp.text for ln in frame_80.lines for sp in ln.spans if sp.style == "alert"]
        self.assertTrue(any("+pair!agy" in t for t in alert_spans), f"Expected alert-styled +pair!agy span, got: {alert_spans}")
        frame_text = "\n".join(ln.text for ln in frame_80.lines)
        self.assertIn("Pair: pair-m1-side-7-ci-release-devche (agy, blocked)", frame_text)

        chief_56 = board.BoardSnapshot(role="chief", cwd=Path("/tmp/c"), collected_at="12:00", disk="ok", status=board.StatusDoc(), archive=[], live_sessions=[long_main, long_pair])
        v2_56 = board.render_board_frame(chief_56, 56, view="roadmap", show_inspector=False)
        for ln in v2_56.lines:
            self.assertEqual(board.display_width(ln.text), 56)
        v2_56_txt = "\n".join(ln.text for ln in v2_56.lines)
        self.assertNotIn("…", v2_56_txt)
        v2_56_joined = "".join(ln.text.strip() for ln in v2_56.lines)
        self.assertIn("extended-long-topic", v2_56_joined)

    def test_worktree_stage_overrides_stale_status_and_flags_stale_needs_recheck(self) -> None:
        wt_exact = board.WorktreeInfo(
            repo="tater",
            path=Path("/tmp/wt/m1-i5-c1-baseline-slots"),
            branch="feat/m1-i5-c1-baseline-slots",
            head_sha="572b8d7a",
            commits_ahead=5,
            spec_status="in progress",
            spec_stage="Owner approved 4 fixes; implementing R2 fixes",
            tickets_done=5,
            tickets_total=5,
            spec_exact_match=True,
        )
        wt_prespec = board.WorktreeInfo(
            repo="tater",
            path=Path("/tmp/wt/new-topic"),
            branch="feat/new-topic",
            head_sha="11112222",
            spec_status="",
            spec_stage="",
            spec_exact_match=True,
        )
        wt_fuzzy = board.WorktreeInfo(
            repo="tater",
            path=Path("/tmp/wt/fuzzy-topic"),
            branch="feat/fuzzy-topic",
            head_sha="33334444",
            spec_status="draft",
            spec_stage="Unrelated sibling stage",
            spec_exact_match=False,
        )
        wt_new_commit_only = board.WorktreeInfo(
            repo="tater",
            path=Path("/tmp/wt/still-waiting"),
            branch="feat/still-waiting",
            head_sha="9999aaaa",
            spec_status="draft",
            spec_stage="Waiting on owner review",
            spec_exact_match=True,
        )
        snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/tater_workspace"),
            collected_at="22:51",
            disk="200 GB Finder",
            status=board.StatusDoc(
                title="Status: tater",
                needs_you=[
                    "m1-i5-c1-baseline-slots (tab work:m1-i5-c1-baseline-slots): round 2 complete (78e2003d); waiting on 3 decisions",
                    "still-waiting (tab work:still-waiting): waiting on review of 1111aaaa",
                ],
                active_work=[
                    board.WorkRow(
                        work="m1-i5-c1-baseline-slots",
                        branch="feat/m1-i5-c1-baseline-slots",
                        session="work-m1-i5-c1",
                        stage="Discussion (stale)",
                        state="waiting",
                        progress="Old progress note",
                    ),
                    board.WorkRow(
                        work="new-topic",
                        branch="feat/new-topic",
                        session="work-new-topic",
                        stage="Discussion",
                        state="working",
                    ),
                    board.WorkRow(
                        work="fuzzy-topic",
                        branch="feat/fuzzy-topic",
                        session="work-fuzzy-topic",
                        stage="Grill",
                        state="working",
                    ),
                    board.WorkRow(
                        work="still-waiting",
                        branch="feat/still-waiting",
                        session="work-still-waiting",
                        stage="Waiting on owner review",
                        state="waiting",
                    ),
                ],
            ),
            archive=[],
            live_sessions=[],
            workspace_id="s1",
            worktrees=[wt_exact, wt_prespec, wt_fuzzy, wt_new_commit_only],
        )

        prog_sec = board._build_control_progress_section(snap, 70)
        prog_cards = {c.title: c for g in prog_sec.groups for c in g.cards}
        c1_text = "\n".join("".join(sp.text for sp in ln) for ln in prog_cards["m1-i5-c1-baseline-slots"].lines)
        self.assertIn("Owner approved 4 fixes", c1_text)
        self.assertNotIn("Discussion (stale)", c1_text)

        # Pre-spec Discussion keeps row.stage
        prespec_text = "\n".join("".join(sp.text for sp in ln) for ln in prog_cards["new-topic"].lines)
        self.assertIn("Discussion", prespec_text)

        # Fuzzy-matched spec does NOT override row.stage
        fuzzy_text = "\n".join("".join(sp.text for sp in ln) for ln in prog_cards["fuzzy-topic"].lines)
        self.assertIn("Grill", fuzzy_text)
        self.assertNotIn("Unrelated sibling stage", fuzzy_text)

        # Needs you keeps stale bullet visible AND flags recheck; does NOT false-flag still-waiting
        needs_sec = board._build_control_needs_section(snap, 70)
        needs_cards = {c.title: c for g in needs_sec.groups for c in g.cards}
        c1_need_txt = "\n".join("".join(sp.text for sp in ln) for ln in needs_cards["m1-i5-c1-baseline-slots"].lines)
        self.assertIn("recheck", c1_need_txt.lower())
        self.assertIn("Recheck:", needs_cards["m1-i5-c1-baseline-slots"].inspector_meta)

        sw_need_txt = "\n".join("".join(sp.text for sp in ln) for ln in needs_cards["still-waiting"].lines)
        self.assertNotIn("recheck", sw_need_txt.lower())

    def test_control_strict_workspace_filtering_and_ambiguous_scope_disables_jump(self) -> None:
        other_blocked = {
            "host": "rex",
            "name": "work-other-proj",
            "label": "work:other-proj",
            "runner": "claude",
            "state": "blocked",
            "pane_id": "block:other1",
            "tab_id": "window:wo1",
            "workspace_id": "s2",
        }
        other_same_name = {
            "host": "rex",
            "name": "work-shared-slug",
            "label": "work:shared-slug",
            "runner": "codex",
            "state": "working",
            "pane_id": "block:other2",
            "tab_id": "window:wo2",
            "workspace_id": "s2",
        }
        local_blocked = {
            "host": "rex",
            "name": "work-local-blk",
            "label": "work:local-blk",
            "runner": "agy",
            "state": "blocked",
            "pane_id": "block:loc1",
            "tab_id": "window:wl1",
            "workspace_id": "s1",
        }
        sessions = [other_blocked, other_same_name, local_blocked]
        row_shared = board.WorkRow(work="shared-slug", session="work-shared-slug", stage="Spec", state="idle")

        # 1. Non-chief _match_live_session strictly filters by workspace_id
        self.assertIsNone(board._match_live_session(row_shared, sessions, workspace_id="s1"))
        matched_s2 = board._match_live_session(row_shared, sessions, workspace_id="s2")
        self.assertIsNotNone(matched_s2)
        self.assertEqual(matched_s2["pane_id"], "block:other2")

        # 2. Control NEEDS YOU excludes s2 blocked pane, includes s1 blocked pane, never jumps to s2 same-name session
        ctrl_snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(
                title="Status: demo",
                needs_you=["shared-slug (tab work:shared-slug): approve spec"],
                active_work=[row_shared],
            ),
            archive=[],
            live_sessions=sessions,
            workspace_id="s1",
        )
        needs_sec = board._build_control_needs_section(ctrl_snap, 60)
        needs_cards = [c for g in needs_sec.groups for c in g.cards]
        titles = [c.title for c in needs_cards]
        self.assertNotIn("other-proj", titles)
        self.assertNotIn("work-other-proj", titles)
        self.assertIn("local-blk", titles)
        shared_card = next(c for c in needs_cards if c.title == "shared-slug")
        self.assertIsNone(shared_card.focus_target)

        # 3. Ambiguous scope (workspace_id="" while live sessions carry workspace IDs): no cross-workspace blocked or auto-jump
        ambig_snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(
                title="Status: demo",
                needs_you=["shared-slug (tab work:shared-slug): approve spec"],
                active_work=[row_shared],
            ),
            archive=[],
            live_sessions=sessions,
            workspace_id="",
        )
        self.assertIsNone(board._match_live_session(row_shared, sessions, workspace_id=""))
        ambig_needs = board._build_control_needs_section(ambig_snap, 60)
        ambig_cards = [c for g in ambig_needs.groups for c in g.cards]
        self.assertEqual(len(ambig_cards), 1)
        self.assertIsNone(ambig_cards[0].focus_target)

        # 4. Chief mode still sees blocked sessions from all workspaces
        chief_snap = board.BoardSnapshot(
            role="chief",
            cwd=Path("/tmp/chief_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(title="Status: chief"),
            archive=[],
            live_sessions=sessions,
            workspace_id="s1",
        )
        chief_needs = board._build_chief_needs_section(chief_snap, 60)
        chief_titles = [c.title for g in chief_needs.groups for c in g.cards]
        self.assertIn("other-proj", chief_titles)
        self.assertIn("local-blk", chief_titles)

    def test_subagent_worktrees_excluded_from_cards_and_counted_in_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "demo_workspace"
            repo = ws / "demo"
            (ws / "control").mkdir(parents=True)
            (ws / "control" / "status.md").write_text("# Status: demo\n\n## Needs you\nnone\n", encoding="utf-8")
            repo.mkdir(parents=True)
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True, capture_output=True)
            (repo / "README.md").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            # Create 1 regular worktree and 2 .claude/worktrees/agent-* worktrees
            reg_wt = ws / "worktrees" / "demo" / "feat-a"
            sub1 = repo / ".claude" / "worktrees" / "agent-1111"
            sub2 = repo / ".claude" / "worktrees" / "agent-2222"
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", "feat/a", str(reg_wt)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", "impl/a1", str(sub1)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", "impl/a2", str(sub2)], check=True, capture_output=True)

            wts, sub_cnt = board._inspect_worktrees_with_subagents(repo, "main")
            self.assertEqual([w.path.name for w in wts], ["feat-a"])
            self.assertEqual(sub_cnt, 2)

            snap = board.collect_snapshot(cwd=ws, role="control", probe_hosts=False, cached_disk="120 GB Finder")
            self.assertEqual(snap.subagent_worktree_count, 2)
            self.assertEqual(len(snap.worktrees), 1)

            for w in (80, 108, 130):
                frame = board.render_board_frame(snap, w, view="board")
                for ln in frame.lines:
                    self.assertEqual(board.display_width(ln.text), w)
                full_txt = "\n".join(ln.text for ln in frame.lines)
                self.assertIn("2 subagent worktrees", full_txt)
                self.assertIn("feat-a", full_txt)
                self.assertNotIn("agent-1111", full_txt)
                self.assertNotIn("agent-2222", full_txt)

            # Zero subagent worktrees omits the counter cleanly
            snap_zero = board.BoardSnapshot(
                role="control",
                cwd=ws,
                collected_at="12:00",
                disk="120 GB Finder",
                status=snap.status,
                archive=[],
                live_sessions=[],
                subagent_worktree_count=0,
            )
            txt_zero = "\n".join(ln.text for ln in board.render_board_frame(snap_zero, 100, view="board").lines)
            self.assertNotIn("subagent worktree", txt_zero)

    def test_b06_multi_repo_worktree_matching_and_ambiguous_fallback(self) -> None:
        wt_a = board.WorktreeInfo(
            repo="repo-a",
            path=Path("/tmp/wt/repo-a/shared"),
            branch="feat/shared",
            head_sha="aaaaaaaa",
            commits_ahead=2,
            spec_status="approved",
            spec_stage="Owner approved fixes",
            spec_exact_match=True,
        )
        wt_b = board.WorktreeInfo(
            repo="repo-b",
            path=Path("/tmp/wt/repo-b/shared"),
            branch="feat/shared",
            head_sha="bbbbbbbb",
            commits_ahead=1,
            spec_status="draft",
            spec_stage="Waiting on owner review",
            spec_exact_match=True,
        )
        row_b = board.WorkRow(
            work="shared",
            repo="repo-b",
            branch="feat/shared",
            session="work-shared",
            stage="Waiting on owner review",
            state="waiting",
        )
        # 1. Both worktree orderings must bind row_b strictly to wt_b (never wt_a), and not show wt_b untracked
        for order in ([wt_a, wt_b], [wt_b, wt_a]):
            matched = board._match_worktree(row_b, order)
            self.assertIsNotNone(matched)
            self.assertEqual(matched.repo, "repo-b")
            snap = board.BoardSnapshot(
                role="control",
                cwd=Path("/tmp/multi_workspace"),
                collected_at="12:00",
                disk="100 GB Finder",
                status=board.StatusDoc(
                    title="Status: multi",
                    needs_you=["shared (tab work:shared): waiting on owner approval"],
                    active_work=[row_b],
                ),
                archive=[],
                live_sessions=[],
                workspace_id="s1",
                worktrees=order,
            )
            prog_sec = board._build_control_progress_section(snap, 70)
            prog_cards = [c for g in prog_sec.groups for c in g.cards]
            in_prog = next(c for c in prog_cards if c.category == "IN PROGRESS")
            in_prog_txt = "\n".join("".join(sp.text for sp in ln) for ln in in_prog.lines)
            self.assertIn("Waiting on owner review", in_prog_txt)
            self.assertNotIn("Owner approved fixes", in_prog_txt)
            untracked = [c for c in prog_cards if c.category == "WORKTREE"]
            self.assertEqual([c.inspector_right for c in untracked], [str(wt_a.path)])
            needs_sec = board._build_control_needs_section(snap, 70)
            needs_txt = "\n".join("".join(sp.text for sp in ln) for g in needs_sec.groups for c in g.cards for ln in c.lines)
            self.assertNotIn("recheck", needs_txt.lower())

        # 2. Row without repo when two repos tie on feat/shared -> ambiguous None, keeps row.stage, no recheck
        row_no_repo = board.WorkRow(
            work="shared",
            repo="",
            branch="feat/shared",
            session="work-shared",
            stage="Grill",
            state="waiting",
        )
        self.assertIsNone(board._match_worktree(row_no_repo, [wt_a, wt_b]))
        snap_ambig = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/multi_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(
                title="Status: multi",
                needs_you=["shared (tab work:shared): waiting on owner approval"],
                active_work=[row_no_repo],
            ),
            archive=[],
            live_sessions=[],
            workspace_id="s1",
            worktrees=[wt_a, wt_b],
        )
        prog_ambig = board._build_control_progress_section(snap_ambig, 70)
        card_ambig = next(c for g in prog_ambig.groups for c in g.cards if c.category == "IN PROGRESS")
        card_ambig_txt = "\n".join("".join(sp.text for sp in ln) for ln in card_ambig.lines)
        self.assertIn("Grill", card_ambig_txt)
        self.assertNotIn("Owner approved fixes", card_ambig_txt)
        needs_ambig = board._build_control_needs_section(snap_ambig, 70)
        needs_ambig_txt = "\n".join("".join(sp.text for sp in ln) for g in needs_ambig.groups for c in g.cards for ln in c.lines)
        self.assertNotIn("recheck", needs_ambig_txt.lower())

    def test_b07_control_withholds_live_targets_and_blocked_when_all_ids_empty_across_hosts(self) -> None:
        herdr_empty_ws = {
            "host": "herdr",
            "name": "work-item",
            "label": "work:item",
            "runner": "claude",
            "state": "blocked",
            "pane_id": "w2:p3",
            "tab_id": "w2:t1",
            "workspace_id": "",
        }
        row_item = board.WorkRow(work="item", session="work-item", stage="Spec", state="waiting")
        self.assertIsNone(board._match_live_session(row_item, [herdr_empty_ws], workspace_id="", host="rex"))

        ctrl_snap = board.BoardSnapshot(
            role="control",
            cwd=Path("/tmp/demo_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(
                title="Status: demo",
                host="rex",
                needs_you=["item (tab work:item): confirm design"],
                active_work=[row_item],
            ),
            archive=[],
            live_sessions=[herdr_empty_ws],
            workspace_id="",
            host="rex",
        )
        needs_sec = board._build_control_needs_section(ctrl_snap, 60)
        cards = [c for g in needs_sec.groups for c in g.cards]
        self.assertEqual(len(cards), 1)
        self.assertIsNone(cards[0].focus_target)

        # Chief still surfaces it
        chief_snap = board.BoardSnapshot(
            role="chief",
            cwd=Path("/tmp/chief_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(title="Status: chief"),
            archive=[],
            live_sessions=[herdr_empty_ws],
            workspace_id="",
        )
        chief_needs = board._build_chief_needs_section(chief_snap, 60)
        chief_cards = [c for g in chief_needs.groups for c in g.cards]
        self.assertEqual(len(chief_cards), 1)
        self.assertEqual(chief_cards[0].focus_target["pane_id"], "w2:p3")

    def test_s03_chief_counts_subagent_worktrees_for_checkout_only_projects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chief_ws = Path(tmp) / "chief_workspace"
            chief_ws.mkdir()
            solo_repo = Path(tmp) / "solo"
            solo_repo.mkdir()
            subprocess.run(["git", "-C", str(solo_repo), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(solo_repo), "config", "user.name", "Test"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(solo_repo), "config", "user.email", "t@e.com"], check=True, capture_output=True)
            (solo_repo / "README.md").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(solo_repo), "add", "README.md"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(solo_repo), "commit", "-m", "init"], check=True, capture_output=True)
            sub_wt = solo_repo / ".claude" / "worktrees" / "agent-solo"
            subprocess.run(["git", "-C", str(solo_repo), "worktree", "add", "-b", "impl/s1", str(sub_wt)], check=True, capture_output=True)

            (chief_ws / "status.md").write_text("# Status: chief\n\n## Needs you\nnone\n", encoding="utf-8")
            (chief_ws / "projects.md").write_text(f"# Projects\n\n- **solo**: standalone `{solo_repo}`\n", encoding="utf-8")

            snap = board.collect_snapshot(cwd=chief_ws, role="chief", probe_hosts=False, cached_disk="100 GB Finder")
            self.assertEqual(snap.subagent_worktree_count, 1)
            self.assertEqual(snap.projects[0][3], [])
            rendered = "\n".join(ln.text for ln in board.render_board_lines(snap, 100, view="board"))
            self.assertIn("1 subagent worktree", rendered)

    def test_find_project_ctrl_session_ignores_retired_old_and_prefers_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "tater_workspace"
            (ws / "control").mkdir(parents=True)
            # Even if status.md still mentions the retired pane_id, retired -old must be ignored
            (ws / "control" / "status.md").write_text(
                "# Status: tater\n\nCoordinator pane: block:old1\n",
                encoding="utf-8",
            )
            pe = board.ProjectEntry(name="tater", workspace=ws, checkout=None)
            p_status = board.StatusDoc(title="Status: tater")

            retired_1 = {"host": "rex", "name": "ctrl-tater-old", "label": "ctrl:tater-old", "pane_id": "block:old1"}
            retired_2 = {"host": "rex", "name": "ctrl-tater-old-2", "label": "ctrl:tater-old-2", "pane_id": "block:old2"}
            legacy = {"host": "rex", "name": "ctrl-tater-2", "label": "ctrl:tater-2", "pane_id": "block:leg2"}
            clean = {"host": "rex", "name": "ctrl-tater", "label": "ctrl:tater", "pane_id": "block:new1"}

            # Retired tab listed first must NOT beat active clean ctrl:tater
            matched = board._find_project_ctrl_session(pe, p_status, [retired_1, retired_2, legacy, clean])
            self.assertIsNotNone(matched)
            self.assertEqual(matched["pane_id"], "block:new1")

            # Only legacy active coordinator -> still matched
            matched_leg = board._find_project_ctrl_session(pe, p_status, [retired_1, legacy])
            self.assertIsNotNone(matched_leg)
            self.assertEqual(matched_leg["pane_id"], "block:leg2")

            # Only retired -old tabs left -> returns None (offline, not falsely active)
            self.assertIsNone(board._find_project_ctrl_session(pe, p_status, [retired_1, retired_2]))

    def test_r1_b06_s02_project_ctrl_ranking_companions_collisions_exited_and_clean_old_labels(self) -> None:
        p_status = board.StatusDoc(title="Status")

        # B06a: pair companion listed before coordinator in ctrl:demo must NEVER win (Rex & Herdr)
        pe_demo = board.ProjectEntry(name="demo", workspace=None, checkout=None)
        for host in ("rex", "herdr"):
            pair_first = {"host": host, "name": "pair-demo", "label": "ctrl:demo", "tab_label": "ctrl:demo", "state": "idle", "pane_id": "p_pair", "tab_id": "t1", "workspace_id": "s1"}
            ctrl_second = {"host": host, "name": "ctrl-demo", "label": "ctrl:demo", "tab_label": "ctrl:demo", "state": "idle", "pane_id": "p_ctrl", "tab_id": "t1", "workspace_id": "s1"}
            m = board._find_project_ctrl_session(pe_demo, p_status, [pair_first, ctrl_second])
            self.assertIsNotNone(m)
            self.assertEqual(m["pane_id"], "p_ctrl")
            # Pair companion alone -> None
            self.assertIsNone(board._find_project_ctrl_session(pe_demo, p_status, [pair_first]))

        # B06b: api-v2 listed before api.v2 (same sanitized ctrl-api-v2) -> api.v2 picks api.v2, never api-v2
        pe_dot = board.ProjectEntry(name="api.v2", workspace=None, checkout=None)
        s_dash = {"host": "rex", "name": "ctrl-api-v2", "label": "ctrl:api-v2", "state": "idle", "pane_id": "b_dash", "tab_id": "w1", "workspace_id": "s1"}
        s_dot = {"host": "rex", "name": "ctrl-api-v2", "label": "ctrl:api.v2", "state": "idle", "pane_id": "b_dot", "tab_id": "w2", "workspace_id": "s2"}
        self.assertEqual(board._find_project_ctrl_session(pe_dot, p_status, [s_dash, s_dot])["pane_id"], "b_dot")
        self.assertIsNone(board._find_project_ctrl_session(pe_dot, p_status, [s_dash]))

        # B06c: 32-char prefix collision on long names -> conflicting full label disqualified
        pe_long = board.ProjectEntry(name="super-long-project-name-01234-beta", workspace=None, checkout=None)
        s_alpha = {"host": "rex", "name": "ctrl-super-long-project-name-012", "label": "ctrl:super-long-project-name-01234-alpha", "state": "idle", "pane_id": "b_a", "tab_id": "wa", "workspace_id": "sa"}
        s_beta = {"host": "rex", "name": "ctrl-super-long-project-name-012", "label": "ctrl:super-long-project-name-01234-beta", "state": "idle", "pane_id": "b_b", "tab_id": "wb", "workspace_id": "sb"}
        self.assertEqual(board._find_project_ctrl_session(pe_long, p_status, [s_alpha, s_beta])["pane_id"], "b_b")
        self.assertIsNone(board._find_project_ctrl_session(pe_long, p_status, [s_alpha]))

        # B06d: exited --keep-open coordinator excluded even when listed first
        s_dead = {"host": "rex", "name": "ctrl-demo", "label": "ctrl:demo", "state": "exited", "pane_id": "b_dead", "tab_id": "w1", "workspace_id": "s1"}
        s_live = {"host": "rex", "name": "ctrl-demo", "label": "ctrl:demo", "state": "idle", "pane_id": "b_live", "tab_id": "w2", "workspace_id": "s1"}
        self.assertEqual(board._find_project_ctrl_session(pe_demo, p_status, [s_dead, s_live])["pane_id"], "b_live")
        self.assertIsNone(board._find_project_ctrl_session(pe_demo, p_status, [s_dead]))

        # B06e: ambiguous unnamed occupants sharing ctrl:demo rejected unless explicit ctrl-* present
        u1 = {"host": "rex", "name": "shell", "label": "ctrl:demo", "state": "running", "pane_id": "b_u1", "tab_id": "w1", "workspace_id": "s1"}
        u2 = {"host": "rex", "name": "builder", "label": "ctrl:demo", "state": "idle", "pane_id": "b_u2", "tab_id": "w1", "workspace_id": "s1"}
        self.assertIsNone(board._find_project_ctrl_session(pe_demo, p_status, [u1, u2]))

        # S02: clean ctrl:project.old & truncated ctrl:abcdefghijklmnopqrstuvw-old-release NOT falsely retired
        pe_pold = board.ProjectEntry(name="project.old", workspace=None, checkout=None)
        s_pold = {"host": "rex", "name": "ctrl-project-old", "label": "ctrl:project.old", "state": "idle", "pane_id": "b_pold", "tab_id": "w1", "workspace_id": "s1"}
        self.assertEqual(board._find_project_ctrl_session(pe_pold, p_status, [s_pold])["pane_id"], "b_pold")

        long_rel = "abcdefghijklmnopqrstuvw-old-release"
        pe_rel = board.ProjectEntry(name=long_rel, workspace=None, checkout=None)
        s_rel = {"host": "rex", "name": "ctrl-abcdefghijklmnopqrstuvw-old", "label": f"ctrl:{long_rel}", "state": "idle", "pane_id": "b_rel", "tab_id": "w1", "workspace_id": "s1"}
        self.assertEqual(board._find_project_ctrl_session(pe_rel, p_status, [s_rel])["pane_id"], "b_rel")

        # Retired tab label still vetoes ordinary sibling pane name
        s_ret_ord = {"host": "rex", "name": "shell", "label": "ctrl:demo-old", "state": "idle", "pane_id": "b_ret", "tab_id": "w1", "workspace_id": "s1"}
        self.assertIsNone(board._find_project_ctrl_session(pe_demo, p_status, [s_ret_ord]))

    def test_r2_b06_catalog_reserved_numeric_projects_and_token_boundary(self) -> None:
        pe_svc = board.ProjectEntry(name="service", workspace=Path("/tmp/service_workspace"), checkout=None)
        pe_svc2026 = board.ProjectEntry(name="service-2026", workspace=Path("/tmp/service-2026_workspace"), checkout=None)
        st_svc = board.StatusDoc(title="Status: service", needs_you=["approve design"])
        st_svc2026 = board.StatusDoc(title="Status: service-2026", needs_you=["ship release"])

        live_2026_only = [
            {"host": "rex", "name": "ctrl-service-2026", "label": "ctrl:service-2026", "state": "idle", "pane_id": "b_2026", "tab_id": "w1", "workspace_id": "s1"},
        ]
        snap = board.BoardSnapshot(
            role="chief",
            cwd=Path("/tmp/chief_workspace"),
            collected_at="12:00",
            disk="100 GB Finder",
            status=board.StatusDoc(title="Status: chief"),
            archive=[],
            live_sessions=live_2026_only,
            projects=[(pe_svc, st_svc, [], []), (pe_svc2026, st_svc2026, [], [])],
        )

        # Both project cards and Needs You cards reserve ctrl:service-2026 for service-2026 (service stays offline)
        proj_sec = board._build_chief_projects_section(snap, 60)
        by_title = {c.title: c for g in proj_sec.groups for c in g.cards}
        self.assertIsNone(by_title["service"].focus_target)
        self.assertEqual(by_title["service-2026"].focus_target["pane_id"], "b_2026")

        needs_sec = board._build_chief_needs_section(snap, 60)
        needs_by_group = {g.label.split(" (", 1)[0]: g.cards for g in needs_sec.groups}
        self.assertIsNone(needs_by_group["service"][0].focus_target)
        self.assertEqual(needs_by_group["service-2026"][0].focus_target["pane_id"], "b_2026")

        # When ctrl-service runs in an untyped window alongside ctrl:service-2026, each maps to its own pane
        live_both = [
            *live_2026_only,
            {"host": "rex", "name": "ctrl-service", "label": "Window 1", "state": "idle", "pane_id": "b_svc", "tab_id": "w2", "workspace_id": "s2"},
        ]
        self.assertEqual(
            board._find_project_ctrl_session(pe_svc, st_svc, live_both, catalog_project_names=["service", "service-2026"])["pane_id"],
            "b_svc",
        )

        # Uncatalogued legacy ctrl:tater-2 still falls back to tater
        pe_tater = board.ProjectEntry(name="tater", workspace=None, checkout=None)
        live_leg = [{"host": "rex", "name": "ctrl-tater-2", "label": "ctrl:tater-2", "state": "idle", "pane_id": "b_t2", "tab_id": "wt", "workspace_id": "st"}]
        self.assertEqual(
            board._find_project_ctrl_session(pe_tater, st_svc, live_leg, catalog_project_names=["tater", "service"])["pane_id"],
            "b_t2",
        )

        # Substring fallback must NOT match ctrl-microservice for project 'service'
        live_micro = [{"host": "rex", "name": "ctrl-microservice", "label": "Window 1", "state": "idle", "pane_id": "b_m", "tab_id": "wm", "workspace_id": "sm"}]
        self.assertIsNone(board._find_project_ctrl_session(pe_svc, st_svc, live_micro, catalog_project_names=["service"]))

    def test_r3_b06_ambiguous_sanitized_names_truncation_and_numeric_legacy_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws_dot = tmp_path / "api.v2_workspace"
            ws_dash = tmp_path / "api-v2_workspace"
            (ws_dot / "control").mkdir(parents=True)
            (ws_dash / "control").mkdir(parents=True)
            pe_dot = board.ProjectEntry(name="api.v2", workspace=ws_dot, checkout=None)
            pe_dash = board.ProjectEntry(name="api-v2", workspace=ws_dash, checkout=None)
            st_dot = board.StatusDoc(title="Status: api.v2", needs_you=["approve dot"])
            st_dash = board.StatusDoc(title="Status: api-v2", needs_you=["approve dash"])

            # 1. Generic Window 1 / ctrl-api-v2 (and legacy ctrl-api-v2-2) must bind NEITHER api.v2 nor api-v2
            for generic_name in ("ctrl-api-v2", "ctrl-api-v2-2", "api-v2-ctrl"):
                with self.subTest(generic_name=generic_name):
                    live_amb = [{
                        "host": "rex", "name": generic_name, "label": "Window 1",
                        "state": "idle", "pane_id": "b_amb", "tab_id": "w1", "workspace_id": "s1",
                    }]
                    snap_amb = board.BoardSnapshot(
                        role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                        status=board.StatusDoc(title="Status: chief"), archive=[],
                        live_sessions=live_amb,
                        projects=[(pe_dot, st_dot, [], []), (pe_dash, st_dash, [], [])],
                    )
                    proj_cards = {c.title: c for g in board._build_chief_projects_section(snap_amb, 60).groups for c in g.cards}
                    self.assertIsNone(proj_cards["api.v2"].focus_target)
                    self.assertIsNone(proj_cards["api-v2"].focus_target)
                    needs_groups = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap_amb, 60).groups}
                    self.assertIsNone(needs_groups["api.v2"][0].focus_target)
                    self.assertIsNone(needs_groups["api-v2"][0].focus_target)

            # 2. Lossless ctrl:api.v2 and ctrl:api.v2-2 uniquely select ONLY api.v2
            for exact_lbl in ("ctrl:api.v2", "ctrl:api.v2-2"):
                live_lbl = [{
                    "host": "rex", "name": "ctrl-api-v2", "label": exact_lbl,
                    "state": "idle", "pane_id": "b_dot", "tab_id": "w1", "workspace_id": "s1",
                }]
                snap_lbl = board.BoardSnapshot(
                    role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                    status=board.StatusDoc(title="Status: chief"), archive=[],
                    live_sessions=live_lbl,
                    projects=[(pe_dot, st_dot, [], []), (pe_dash, st_dash, [], [])],
                )
                proj_cards = {c.title: c for g in board._build_chief_projects_section(snap_lbl, 60).groups for c in g.cards}
                self.assertEqual(proj_cards["api.v2"].focus_target["pane_id"], "b_dot")
                self.assertIsNone(proj_cards["api-v2"].focus_target)

            # 3. Verified project-specific control/status.md pane ID still resolves ONLY its owning project
            (ws_dot / "control" / "status.md").write_text("Coordinator pane: block:b_owned\n", encoding="utf-8")
            live_owned = [{
                "host": "rex", "name": "ctrl-api-v2", "label": "Window 1",
                "state": "idle", "pane_id": "block:b_owned", "tab_id": "w1", "workspace_id": "s1",
            }]
            self.assertEqual(
                board._find_project_ctrl_session(pe_dot, st_dot, live_owned, catalog_project_names=["api.v2", "api-v2"])["pane_id"],
                "block:b_owned",
            )
            self.assertIsNone(
                board._find_project_ctrl_session(pe_dash, st_dash, live_owned, catalog_project_names=["api.v2", "api-v2"])
            )

            # 4. Two long project names sharing the same 32-char sanitized prefix stay unbound on generic window
            long_a = "very-long-platform-service-alpha-one"
            long_b = "very-long-platform-service-alpha-two"
            pe_la = board.ProjectEntry(name=long_a, workspace=None, checkout=None)
            pe_lb = board.ProjectEntry(name=long_b, workspace=None, checkout=None)
            trunc_name = board.lib.sanitize_agent_name(f"ctrl:{long_a}", "ctrl-long").lower()
            self.assertEqual(trunc_name, board.lib.sanitize_agent_name(f"ctrl:{long_b}", "ctrl-long").lower())
            live_trunc_generic = [{
                "host": "rex", "name": trunc_name, "label": "Window 1",
                "state": "idle", "pane_id": "b_tr", "tab_id": "w1", "workspace_id": "s1",
            }]
            self.assertIsNone(board._find_project_ctrl_session(pe_la, st_dot, live_trunc_generic, catalog_project_names=[long_a, long_b]))
            self.assertIsNone(board._find_project_ctrl_session(pe_lb, st_dash, live_trunc_generic, catalog_project_names=[long_a, long_b]))
            live_trunc_typed = [{
                "host": "rex", "name": trunc_name, "label": f"ctrl:{long_a}",
                "state": "idle", "pane_id": "b_tr", "tab_id": "w1", "workspace_id": "s1",
            }]
            self.assertEqual(
                board._find_project_ctrl_session(pe_la, st_dot, live_trunc_typed, catalog_project_names=[long_a, long_b])["pane_id"],
                "b_tr",
            )
            self.assertIsNone(board._find_project_ctrl_session(pe_lb, st_dash, live_trunc_typed, catalog_project_names=[long_a, long_b]))

            # 5. Numeric project base preserved in legacy lookup: ctrl:service-2026-2 -> service-2026 (NOT service)
            pe_svc = board.ProjectEntry(name="service", workspace=None, checkout=None)
            pe_s26 = board.ProjectEntry(name="service-2026", workspace=None, checkout=None)
            for live_case in (
                [{"host": "rex", "name": "ctrl-service-2026-2", "label": "ctrl:service-2026-2", "state": "idle", "pane_id": "b_s26_2", "tab_id": "w1", "workspace_id": "s1"}],
                [{"host": "rex", "name": "ctrl-service-2026-2", "label": "Window 1", "state": "idle", "pane_id": "b_s26_2", "tab_id": "w1", "workspace_id": "s1"}],
            ):
                snap_num = board.BoardSnapshot(
                    role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                    status=board.StatusDoc(title="Status: chief"), archive=[],
                    live_sessions=live_case,
                    projects=[(pe_svc, st_dot, [], []), (pe_s26, st_dash, [], [])],
                )
                pc = {c.title: c for g in board._build_chief_projects_section(snap_num, 60).groups for c in g.cards}
                self.assertIsNone(pc["service"].focus_target)
                self.assertEqual(pc["service-2026"].focus_target["pane_id"], "b_s26_2")
                ng = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap_num, 60).groups}
                self.assertIsNone(ng["service"][0].focus_target)
                self.assertEqual(ng["service-2026"][0].focus_target["pane_id"], "b_s26_2")

    def test_r4_b06_needs_you_tab_hint_inventory_order_and_incidental_id_mention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws_dot = tmp_path / "api.v2_workspace"
            ws_dash = tmp_path / "api-v2_workspace"
            (ws_dot / "control").mkdir(parents=True)
            (ws_dash / "control").mkdir(parents=True)
            pe_dot = board.ProjectEntry(name="api.v2", workspace=ws_dot, checkout=None)
            pe_dash = board.ProjectEntry(name="api-v2", workspace=ws_dash, checkout=None)

            s_dot = {"host": "rex", "name": "ctrl-api-v2", "label": "ctrl:api.v2", "state": "idle", "pane_id": "block:b1", "tab_id": "w1", "workspace_id": "s1"}
            s_dash = {"host": "rex", "name": "ctrl-api-v2", "label": "ctrl:api-v2", "state": "idle", "pane_id": "block:b2", "tab_id": "w2", "workspace_id": "s2"}
            s_work = {"host": "rex", "name": "work-auth", "label": "work:auth", "state": "idle", "pane_id": "block:bw", "tab_id": "w3", "workspace_id": "s1"}
            s_pair = {"host": "rex", "name": "pair-auth", "label": "pair:auth", "state": "idle", "pane_id": "block:bp", "tab_id": "w3", "workspace_id": "s1"}

            st_dot = board.StatusDoc(
                title="Status: api.v2",
                needs_you=[
                    "ctrl-api-v2 (tab ctrl:api.v2): approve deployment",
                    "work-auth (tab work:auth): review PR",
                    "pair-auth (tab pair:auth): check diff",
                ],
            )
            st_dash = board.StatusDoc(
                title="Status: api-v2",
                needs_you=["ctrl-api-v2 (tab ctrl:api-v2): approve deployment"],
            )

            # 1. Both inventory orders route each project's Needs You & Projects cards to its exact tab, keeping work/pair pointers
            for order_name, live in (("dot_first", [s_dot, s_dash, s_work, s_pair]), ("dash_first", [s_dash, s_dot, s_work, s_pair])):
                with self.subTest(order=order_name):
                    snap = board.BoardSnapshot(
                        role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                        status=board.StatusDoc(title="Status: chief"), archive=[],
                        live_sessions=live,
                        projects=[(pe_dot, st_dot, [], []), (pe_dash, st_dash, [], [])],
                    )
                    proj_cards = {c.title: c for g in board._build_chief_projects_section(snap, 60).groups for c in g.cards}
                    self.assertEqual(proj_cards["api.v2"].focus_target["pane_id"], "block:b1")
                    self.assertEqual(proj_cards["api-v2"].focus_target["pane_id"], "block:b2")

                    needs_groups = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap, 60).groups}
                    self.assertEqual(needs_groups["api.v2"][0].focus_target["pane_id"], "block:b1")
                    self.assertEqual(needs_groups["api.v2"][1].focus_target["pane_id"], "block:bw")
                    self.assertEqual(needs_groups["api.v2"][2].focus_target["pane_id"], "block:bp")
                    self.assertEqual(needs_groups["api-v2"][0].focus_target["pane_id"], "block:b2")

            # 2. With only a generic window live, Needs You ALSO withholds focus for both colliding projects
            s_gen = {"host": "rex", "name": "ctrl-api-v2", "label": "Window 1", "state": "idle", "pane_id": "block:b1", "tab_id": "w1", "workspace_id": "s1"}
            snap_gen = board.BoardSnapshot(
                role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                status=board.StatusDoc(title="Status: chief"), archive=[],
                live_sessions=[s_gen],
                projects=[
                    (pe_dot, board.StatusDoc(title="Status: api.v2", needs_you=["ctrl-api-v2: approve deployment"]), [], []),
                    (pe_dash, board.StatusDoc(title="Status: api-v2", needs_you=["ctrl-api-v2: approve deployment"]), [], []),
                ],
            )
            proj_gen = {c.title: c for g in board._build_chief_projects_section(snap_gen, 60).groups for c in g.cards}
            self.assertIsNone(proj_gen["api.v2"].focus_target)
            self.assertIsNone(proj_gen["api-v2"].focus_target)
            needs_gen = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap_gen, 60).groups}
            self.assertIsNone(needs_gen["api.v2"][0].focus_target)
            self.assertIsNone(needs_gen["api-v2"][0].focus_target)

            # 3. Incidental pane ID mention under Overlaps does NOT claim another project's coordinator
            (ws_dot / "control" / "status.md").write_text(
                "# Status: api.v2\n\nCoordinator pane: block:b1\n", encoding="utf-8"
            )
            (ws_dash / "control" / "status.md").write_text(
                "# Status: api-v2\n\n## Overlaps\n- Ask api.v2 in block:b1 before landing.\n", encoding="utf-8"
            )
            proj_decl = {c.title: c for g in board._build_chief_projects_section(snap_gen, 60).groups for c in g.cards}
            self.assertEqual(proj_decl["api.v2"].focus_target["pane_id"], "block:b1")
            self.assertIsNone(proj_decl["api-v2"].focus_target)
            needs_decl = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap_gen, 60).groups}
            self.assertEqual(needs_decl["api.v2"][0].focus_target["pane_id"], "block:b1")
            self.assertIsNone(needs_decl["api-v2"][0].focus_target)

    def test_r5_b06_legacy_ctrl_aliases_and_shared_ctrl_tab_siblings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pe_dot = board.ProjectEntry(name="api.v2", workspace=None, checkout=None)
            pe_dash = board.ProjectEntry(name="api-v2", workspace=None, checkout=None)

            # 1. Legacy coordinator aliases (api-v2-ctrl, control-api-v2) in generic tab withheld in BOTH Projects & Needs You
            for host in ("rex", "herdr"):
                for alias in ("api-v2-ctrl", "control-api-v2"):
                    with self.subTest(host=host, alias=alias):
                        s_leg = {
                            "host": host, "name": alias, "label": "ops", "tab_label": "ops",
                            "state": "idle", "pane_id": "p_leg", "tab_id": "t_ops", "workspace_id": "w1",
                        }
                        snap = board.BoardSnapshot(
                            role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                            status=board.StatusDoc(title="Status: chief"), archive=[],
                            live_sessions=[s_leg],
                            projects=[
                                (pe_dot, board.StatusDoc(title="Status: api.v2", needs_you=[f"1. {alias} (tab ops): approve release"]), [], []),
                                (pe_dash, board.StatusDoc(title="Status: api-v2", needs_you=[f"1. {alias} (tab ops): approve release"]), [], []),
                            ],
                        )
                        pc = {c.title: c for g in board._build_chief_projects_section(snap, 60).groups for c in g.cards}
                        self.assertIsNone(pc["api.v2"].focus_target)
                        self.assertIsNone(pc["api-v2"].focus_target)
                        ng = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap, 60).groups}
                        self.assertIsNone(ng["api.v2"][0].focus_target)
                        self.assertIsNone(ng["api-v2"][0].focus_target)

            # 2. Shared ctrl:demo tab: pair-demo and work-demo pointers MUST NOT be redirected to ctrl-demo
            pe_demo = board.ProjectEntry(name="demo", workspace=None, checkout=None)
            s_ctrl = {"host": "rex", "name": "ctrl-demo", "label": "ctrl:demo", "state": "idle", "pane_id": "block:bc", "tab_id": "w1", "workspace_id": "s1"}
            s_pair = {"host": "rex", "name": "pair-demo", "label": "ctrl:demo", "state": "idle", "pane_id": "block:bp", "tab_id": "w1", "workspace_id": "s1"}
            s_work = {"host": "rex", "name": "work-demo", "label": "ctrl:demo", "state": "idle", "pane_id": "block:bw", "tab_id": "w1", "workspace_id": "s1"}
            snap_sh = board.BoardSnapshot(
                role="chief", cwd=tmp_path, collected_at="12:00", disk="100 GB",
                status=board.StatusDoc(title="Status: chief"), archive=[],
                live_sessions=[s_ctrl, s_pair, s_work],
                projects=[(
                    pe_demo,
                    board.StatusDoc(
                        title="Status: demo",
                        needs_you=[
                            "pair-demo (tab ctrl:demo): check design",
                            "work-demo (tab ctrl:demo): review PR",
                            "ctrl-demo (tab ctrl:demo): approve plan",
                        ],
                    ),
                    [],
                    [],
                )],
            )
            ng_sh = {g.label.split(" (", 1)[0]: g.cards for g in board._build_chief_needs_section(snap_sh, 60).groups}
            self.assertEqual(ng_sh["demo"][0].focus_target["pane_id"], "block:bp")
            self.assertEqual(ng_sh["demo"][1].focus_target["pane_id"], "block:bw")
            self.assertEqual(ng_sh["demo"][2].focus_target["pane_id"], "block:bc")

    def test_scan_worktree_and_watch_paths_support_change_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            wt = ws / "worktrees" / "demo" / "refactor-cli"
            ch = wt / "work-docs" / "refactor-cli"
            ch.mkdir(parents=True)
            change_file = ch / "change.md"
            change_file.write_text(
                "# Change: Refactor CLI\n\n"
                "**Status:** in progress (2026-12-22)\n"
                "**Stage:** macro unit 2/3 complete\n",
                encoding="utf-8",
            )

            # Exact-slug match parses Status and Stage from change.md
            st, sg, dn, tot, matched = board.scan_worktree_tickets(wt, slug_hint="refactor-cli")
            self.assertEqual((st, sg, dn, tot), ("in progress (2026-12-22)", "macro unit 2/3 complete", 0, 0))
            self.assertEqual(matched, ch)

            # Pass 2 scored lookup finds active change.md with partial hint over competing closed dir (exact_match=False)
            wt_fuzzy = ws / "worktrees" / "demo" / "cli-branch"
            ch_old = wt_fuzzy / "work-docs" / "old-cli-cleanup"
            ch_old.mkdir(parents=True)
            (ch_old / "change.md").write_text(
                "**Status:** landed\n**Stage:** landed\n", encoding="utf-8"
            )
            ch_fuzzy = wt_fuzzy / "work-docs" / "refactor-cli-parser"
            ch_fuzzy.mkdir(parents=True)
            (ch_fuzzy / "change.md").write_text(
                "**Status:** approved\n**Stage:** Gate 1 locked\n", encoding="utf-8"
            )
            st2, sg2, _, _, matched2, exact2 = board._scan_worktree_tickets_detail(
                wt_fuzzy, slug_hint="cli-parser"
            )
            self.assertFalse(exact2)
            self.assertEqual((st2, sg2), ("approved", "Gate 1 locked"))
            self.assertEqual(matched2, ch_fuzzy)

            # kqueue watch path list includes change.md for live reloads
            (ws / "control").mkdir(parents=True)
            (ws / "control" / "status.md").write_text("# Status: demo\n", encoding="utf-8")
            snap = board.BoardSnapshot(
                role="control",
                cwd=ws,
                collected_at="12:00",
                disk="100 GB",
                status=board.StatusDoc(title="Status: demo"),
                archive=[],
                live_sessions=[],
                worktrees=[
                    board.WorktreeInfo(
                        repo="demo",
                        path=wt,
                        branch="feat/refactor-cli",
                        head_sha="abc1234",
                        matched_change_dir=ch,
                    )
                ],
            )
            watched = board._watch_targets(snap)
            self.assertIn(change_file, watched)

            # Accepted change.md suppresses stale stage overrides in _valid_worktree_stage (S7)
            change_file.write_text(
                "# Change: Refactor CLI\n\n"
                "**Status:** accepted (2026-12-22)\n"
                "**Stage:** Gate 2 awaiting owner\n",
                encoding="utf-8",
            )
            st3, sg3, _, _, _, exact3 = board._scan_worktree_tickets_detail(wt, slug_hint="refactor-cli")
            self.assertTrue(exact3)
            self.assertTrue(board._is_spec_closed(st3, sg3))
            wt_acc = board.WorktreeInfo(
                repo="demo",
                path=wt,
                branch="feat/refactor-cli",
                head_sha="abc1234",
                spec_status=st3,
                spec_stage=sg3,
                spec_exact_match=exact3,
                matched_change_dir=ch,
            )
            self.assertEqual(board._valid_worktree_stage(wt_acc), "")

    def test_dir_watcher_detects_atomic_rename_and_stat_fallback(self) -> None:
        """DirWatcher uses native inotify/kqueue, enforces MAX_WATCH_FDS, falls back cleanly on ENOSPC, and detects dir child edits."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "status.md"
            target.write_text("v1\n", encoding="utf-8")

            # 1. Native backend: strict platform assertion (no silent fallback on Linux/macOS)
            watcher = board.DirWatcher([target, root])
            try:
                if sys.platform.startswith("linux"):
                    self.assertEqual(watcher.backend, "inotify")
                elif sys.platform == "darwin":
                    self.assertEqual(watcher.backend, "kqueue")
                self.assertFalse(watcher.changed(0.01))
                tmp_file = root / ".status.md.tmp"
                tmp_file.write_text("v2-atomic\n", encoding="utf-8")
                os.replace(tmp_file, target)
                self.assertTrue(watcher.changed(0.1), "DirWatcher should detect atomic rename in watched dir")
            finally:
                watcher.close()
                self.assertEqual(watcher.backend, "none")

            # 2. MAX_WATCH_FDS bound applies to inotify and stat backends alike
            many_files = []
            for idx in range(board.DirWatcher.MAX_WATCH_FDS + 12):
                fp = root / f"f{idx:03d}.md"
                fp.write_text("x\n", encoding="utf-8")
                many_files.append(fp)
            bounded = board.DirWatcher(many_files)
            try:
                if bounded.backend == "inotify":
                    self.assertEqual(bounded._inotify_watch_count, board.DirWatcher.MAX_WATCH_FDS)
                elif bounded.backend == "kqueue":
                    self.assertEqual(len(bounded.fds), board.DirWatcher.MAX_WATCH_FDS)
                else:
                    self.assertEqual(len(bounded._stat_targets), board.DirWatcher.MAX_WATCH_FDS)
            finally:
                bounded.close()

            # 3. Partial inotify watch failure (ENOSPC) and inotify_init failure (EMFILE) close fd and fall back to stat
            if sys.platform.startswith("linux"):
                r_fd, w_fd = os.pipe()
                os.close(w_fd)
                add_calls = 0

                def fake_add(_fd: int, _path: bytes, _mask: int) -> int:
                    nonlocal add_calls
                    add_calls += 1
                    return 1 if add_calls == 1 else -1

                fb_watcher = None
                try:
                    with mock.patch.object(board, "_load_linux_inotify", return_value=(lambda: r_fd, fake_add)):
                        fb_watcher = board.DirWatcher([target, root])
                    self.assertEqual(fb_watcher.backend, "stat")
                    self.assertEqual(fb_watcher._inotify_fd, -1)
                    self.assertEqual(len(fb_watcher._stat_targets), 2)
                    with self.assertRaises(OSError) as cm:
                        os.fstat(r_fd)
                    self.assertEqual(cm.exception.errno, errno.EBADF)
                finally:
                    if fb_watcher is not None:
                        fb_watcher.close()
                    try:
                        os.close(r_fd)
                    except OSError:
                        pass

                with mock.patch.object(board, "_load_linux_inotify", return_value=(lambda: -1, fake_add)):
                    emfile_watcher = board.DirWatcher([target, root])
                try:
                    self.assertEqual(emfile_watcher.backend, "stat")
                    self.assertEqual(len(emfile_watcher._stat_targets), 2)
                finally:
                    emfile_watcher.close()

            # 4. Stat fallback detects both direct edits and in-place edits of child files inside watched dir
            tickets_dir = root / "tickets"
            tickets_dir.mkdir()
            ticket_file = tickets_dir / "01-task.md"
            ticket_file.write_text("Status: pending\n", encoding="utf-8")
            stat_watcher = board.DirWatcher([target, tickets_dir], force_stat=True)
            try:
                self.assertEqual(stat_watcher.backend, "stat")
                self.assertEqual(len(stat_watcher._stat_targets), 2)
                self.assertFalse(stat_watcher.changed(0.0))
                target.write_text("v3-direct-edit\n", encoding="utf-8")
                self.assertTrue(stat_watcher.changed(0.01), "Stat fallback should detect direct file edit")
                self.assertFalse(stat_watcher.changed(0.0))
                with ticket_file.open("r+", encoding="utf-8") as fh:
                    fh.write("Status: completed\n")
                    fh.flush()
                self.assertTrue(stat_watcher.changed(0.01), "Stat fallback should detect child file in-place edit")
                self.assertFalse(stat_watcher.changed(0.0))
            finally:
                stat_watcher.close()
                self.assertEqual(stat_watcher.backend, "none")

    def test_query_disk_summary_cross_platform_and_fallbacks(self) -> None:
        # 1. Linux: skips osascript and uses df -hP /
        linux_calls: list[list[str]] = []

        def fake_linux_quick(cmd: list[str], timeout_s: float = 2.0) -> str:
            linux_calls.append(list(cmd))
            if cmd[:2] == ["df", "-hP"]:
                return "Filesystem Size Used Avail Capacity Mounted on\n/dev/nvme0n1p1 900G 300G 600G 34% /\n"
            return ""

        with mock.patch.object(board.sys, "platform", "linux"), mock.patch.object(
            board, "_run_quick", side_effect=fake_linux_quick
        ):
            self.assertEqual(board.query_disk_summary(), "600G")
        self.assertFalse(any(c and c[0] == "osascript" for c in linux_calls))

        # 1b. Linux fallback: df -hP / fails -> falls back to df -h /
        fb_calls: list[list[str]] = []

        def fake_linux_df_fallback(cmd: list[str], timeout_s: float = 2.0) -> str:
            fb_calls.append(list(cmd))
            if cmd == ["df", "-h", "/"]:
                return "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 500G 100G 400G 20% /\n"
            return ""

        with mock.patch.object(board.sys, "platform", "linux"), mock.patch.object(
            board, "_run_quick", side_effect=fake_linux_df_fallback
        ):
            self.assertEqual(board.query_disk_summary(), "400G")
        self.assertEqual(fb_calls, [["df", "-hP", "/"], ["df", "-h", "/"]])

        # 2. macOS darwin: calls osascript and plain `df -h /` (never `df -hP /` which overrides -h on BSD)
        darwin_calls: list[list[str]] = []

        def fake_darwin_quick(cmd: list[str], timeout_s: float = 2.0) -> str:
            darwin_calls.append(list(cmd))
            if cmd and cmd[0] == "osascript":
                return "412 GB"
            if cmd == ["df", "-h", "/"]:
                return "Filesystem Size Used Avail Capacity iused ifree %iused Mounted on\n/dev/disk3s1s1 926Gi 15Gi 250Gi 6% 1 2 0% /\n"
            return ""

        with mock.patch.object(board.sys, "platform", "darwin"), mock.patch.object(
            board, "_run_quick", side_effect=fake_darwin_quick
        ):
            self.assertEqual(board.query_disk_summary(), "412 GB Finder / 250Gi df")
        self.assertIn(["df", "-h", "/"], darwin_calls)
        self.assertNotIn(["df", "-hP", "/"], darwin_calls)

        # 3. Wrapped df line (long device name on its own line) still parses Avail cleanly
        wrapped_df = (
            "Filesystem Size Used Avail Use% Mounted on\n"
            "/dev/mapper/very-long-vg-root\n"
            "  500G 120G 380G 24% /\n"
        )
        with mock.patch.object(board.sys, "platform", "linux"), mock.patch.object(
            board, "_run_quick", return_value=wrapped_df
        ):
            self.assertEqual(board.query_disk_summary(), "380G")

        # 4. statvfs fallback when df returns nothing
        fake_vfs = mock.Mock(f_bavail=50 * 1024 * 1024, f_frsize=4096)  # 200 GiB
        with mock.patch.object(board.sys, "platform", "linux"), mock.patch.object(
            board, "_run_quick", return_value=""
        ), mock.patch.object(board.os, "statvfs", return_value=fake_vfs):
            self.assertEqual(board.query_disk_summary(), "200G")


if __name__ == "__main__":
    unittest.main()
