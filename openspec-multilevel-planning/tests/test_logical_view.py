"""自包含离线交互式逻辑执行计划网页渲染器测试（03.1 [C33] / 02.1 [C43]）。"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load_logical_view():
    try:
        import logical_view
        return logical_view
    except ImportError as exc:
        raise AssertionError(f"logical_view 尚未实现: {exc}")


def make_view_change(tmp: str):
    from tests.test_osmp_direct import sample_plan_dict

    change = Path(tmp) / "openspec" / "changes" / "demo-flow"
    change.mkdir(parents=True)
    plan = sample_plan_dict()
    (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return change, plan


class TestLogicalView(unittest.TestCase):
    def test_renders_progressive_review_unified_arch_diff_and_core_logic_forks(self):
        logical_view = load_logical_view()
        with tempfile.TemporaryDirectory() as tmp:
            change, plan = make_view_change(tmp)
            orders = logical_view.compute_work_orders(plan)
            # 01.1 与 01.2 共享 pkg/port.py，自动合并为同一工单；02.1 零相交独立成单；02.2 在下一波
            w1_orders = [wo for wo in orders if wo["wave"] == 1]
            self.assertEqual(len(w1_orders), 2, orders)
            merged = [wo for wo in w1_orders if len(wo["leaves"]) == 2]
            self.assertEqual(len(merged), 1, w1_orders)
            self.assertEqual(merged[0]["leaves"], ["01-core#01.1", "01-core#01.2"])
            self.assertIn("pkg/port.py", merged[0]["shared_touches"])

            rc, lines, html = logical_view.render_html(str(change))
            self.assertEqual(rc, 0, "\n".join(lines))
            out_file = change / "LOGICAL_PLAN.html"
            self.assertTrue(out_file.is_file())
            self.assertNotRegex(html, r'<(?:script|link)\b[^>]+https?://')
            self.assertNotRegex(html, r"[\U0001F300-\U0001FAFF]")
            for legacy_tok in ('class="view-tabs"', "frame-scrubber", "togglePlayer", "stepPlayer"):
                self.assertNotIn(legacy_tok, html)
            for marker in (
                'data-archify-artifact="explainer"',
                'id="answer"',
                'id="osmp-truth-envelope"',
                'id="osmp-decision-bar"',
                'id="osmp-delta-dialog"',
                "op-add",
                "+ ADD",
                "op-modify",
                "~ MOD",
                "op-remove",
                "- DEL",
                "authority",
                "projection",
                "--ack",
                "checkbox",
                "<svg",
                "01-core#01.1",
                "01-core#01.2",
                "UNSIGNED",
                'id="work-orders-dag"',
            ):
                self.assertIn(marker, html)
            idx_answer = html.index('id="answer"')
            idx_arch = html.index('data-unit-id="unit:architecture:diff"')
            idx_seq = html.index('data-unit-id="unit:sequence:')
            idx_wo = html.index('id="work-orders-dag"')
            self.assertLess(idx_answer, idx_arch)
            self.assertLess(idx_arch, idx_seq)
            self.assertLess(idx_seq, idx_wo)

    def test_directory_touch_merges_with_files_beneath_it(self):
        logical_view = load_logical_view()
        records = [
            {"full_id": "01-a#01.1", "touches": ["pkg/"], "wave": 1},
            {"full_id": "02-b#02.1", "touches": ["./pkg/a.py"], "wave": 1},
            {"full_id": "03-c#03.1", "touches": ["pkgx/a.py"], "wave": 1},
        ]
        orders = logical_view.group_touch_components(records)
        self.assertEqual([wo["leaves"] for wo in orders], [["01-a#01.1", "02-b#02.1"], ["03-c#03.1"]])

    def test_flags_unsigned_or_drifted_lock_banner(self):
        logical_view = load_logical_view()
        import plan_ir

        with tempfile.TemporaryDirectory() as tmp:
            change, plan = make_view_change(tmp)
            rc1, _, html_unsigned = logical_view.render_html(str(change))
            self.assertEqual(rc1, 0)
            self.assertIn("UNSIGNED", html_unsigned)

            loaded = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(loaded)
            ack = plan_ir.review_ack_digest(loaded)
            lock_dir = change / ".osmp"
            lock_dir.mkdir(parents=True, exist_ok=True)
            # 缺少 ack_digest 的 v1 旧锁一律判 DRIFTED
            (lock_dir / "plan.lock.json").write_text(
                json.dumps({"semantic_sha256": sha, "signed_at": "2026-12-13T00:00:00Z"}),
                encoding="utf-8",
            )
            rc_noack, _, html_noack = logical_view.render_html(str(change))
            self.assertEqual(rc_noack, 0)
            self.assertIn("DRIFTED", html_noack)

            (lock_dir / "plan.lock.json").write_text(
                json.dumps({"semantic_sha256": sha, "ack_digest": ack, "signed_at": "2026-12-14T00:00:00Z"}),
                encoding="utf-8",
            )
            rc2, _, html_signed = logical_view.render_html(str(change))
            self.assertEqual(rc2, 0)
            self.assertIn("SIGNED", html_signed)
            self.assertNotIn("Banner: UNSIGNED", html_signed)
            self.assertNotIn("Banner: DRIFTED", html_signed)

            plan["contracts"][0]["then"] = "篡改后的契约承诺"
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            rc3, _, html_drifted = logical_view.render_html(str(change))
            self.assertEqual(rc3, 0)
            self.assertIn("DRIFTED", html_drifted)

    def test_render_rejects_missing_plan(self):
        logical_view = load_logical_view()
        with tempfile.TemporaryDirectory() as tmp:
            empty_change = Path(tmp) / "openspec" / "changes" / "missing"
            empty_change.mkdir(parents=True)
            rc, lines, _ = logical_view.render_html(str(empty_change))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.startswith("FAIL ") and line.endswith("[view:计划缺失]") for line in lines), lines)

    def test_renders_five_svg_diagrams_inplace_unit_approval_and_resolved_commands(self):
        logical_view = load_logical_view()
        import plan_ir
        from tests.test_arch_logic_delta_direct import sample_v2_plan_dict, setup_v2_demo_repo

        self.assertTrue(hasattr(logical_view, "build_cli_commands"), "logical_view 缺少 build_cli_commands")
        self.assertTrue(hasattr(logical_view, "resolve_archify_cli"), "logical_view 缺少 resolve_archify_cli")
        self.assertTrue(hasattr(logical_view, "check_view_drift"), "logical_view 缺少 check_view_drift")

        validate_sh_abs = str((SCRIPTS / "validate.sh").resolve())
        plan = sample_v2_plan_dict()
        plan["core_logic"]["sequences"][0]["fork"]["branch_before"][0]["action"] = (
            "展示 owner=... | derived_from=- 与 failure_post(disk=...) 并暴露 bash scripts/validate.sh osmp sign openspec/changes/ 命令"
        )
        plan["contracts"][0]["then"] = "彻底消除 owner=... 与 failure_post(disk=...) 后通过校验"

        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo-v2"
            change.mkdir(parents=True)
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            rc, lines, html = logical_view.render_html(str(change))
            self.assertEqual(rc, 0, "\n".join(lines))

            self.assertNotRegex(html, r"<(?:script|link)\b[^>]+https?://")
            self.assertNotRegex(html, r"[\U0001F300-\U0001FAFF]")
            for legacy_tok in ('class="view-tabs"', "frame-scrubber", "togglePlayer", "stepPlayer"):
                self.assertNotIn(legacy_tok, html)

            for marker in (
                'data-archify-artifact="explainer"',
                'id="answer"',
                'id="osmp-truth-envelope"',
                'id="osmp-decision-bar"',
                'id="osmp-delta-dialog"',
                'id="work-orders-dag"',
                "<svg",
                "DISK",
                "MEM",
                "RETRY",
                "<details",
                "execCommand",
                "/api/sign",
                "/api/feedback",
                "osmp feedback",
                "osmp:v3:",
                validate_sh_abs,
                str(change.resolve()),
            ):
                self.assertIn(marker, html)

            for forbidden in (
                "owner=",
                "derived_from=",
                "failure_post(disk=",
                "bash scripts/validate.sh osmp sign openspec/changes/",
            ):
                self.assertNotIn(forbidden, html)

            units = plan_ir.derive_review_units(plan)
            self.assertGreater(len(units), 0)
            for u in units:
                uid = u["unit_id"]
                self.assertIn(f'data-unit-id="{uid}"', html)
                self.assertIn(f'data-jump-unit="{uid}"', html)

        with tempfile.TemporaryDirectory() as tmp_cmd, tempfile.TemporaryDirectory() as unrelated_dir:
            space_root = Path(tmp_cmd) / "dir with spaces"
            space_root.mkdir()
            _, space_change, env_space = setup_v2_demo_repo(str(space_root))
            loaded = plan_ir.load_plan(str(space_change))
            sha = plan_ir.semantic_hash(loaded)
            ack = plan_ir.review_ack_digest(loaded)

            cmds = logical_view.build_cli_commands(str(space_change), sha, ack)
            for k in ("validate_sh", "change_dir", "review_cmd", "sign_cmd", "step_cmd", "rule_cmd_prefix", "feedback_cmd_prefix"):
                self.assertIn(k, cmds)
                self.assertTrue(isinstance(cmds[k], str) and cmds[k].strip(), k)
            self.assertEqual(cmds["validate_sh"], validate_sh_abs)
            self.assertEqual(cmds["change_dir"], str(space_change.resolve()))
            self.assertIn("osmp feedback", cmds["feedback_cmd_prefix"])

            proc = subprocess.run(
                cmds["sign_cmd"],
                shell=True,
                cwd=unrelated_dir,
                env=env_space,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((space_change / ".osmp" / "plan.lock.json").is_file())

    def test_renders_archify_explainer_console_delta_and_decision_dock(self):
        import html as html_lib
        import plan_ir
        from tests.test_arch_logic_delta_direct import commit_all, init_git_repo, sample_v2_plan_dict

        logical_view = load_logical_view()
        long_sig = (
            "reconcile_archify_console_with_six_hash_cas_envelope("
            "change_dir: str, expected_envelope: dict, allow_feedback: bool = True, "
            "retry_limit: int = 3"
            ") -> ReviewConsoleManifest"
        )
        self.assertGreater(len(long_sig), 130)

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "src").mkdir(parents=True)
            (repo / "src" / "svc.py").write_text("VALUE = 1\n", encoding="utf-8")
            env = init_git_repo(repo)
            commit_all(repo, env, "baseline")

            marker = "LIVE_DIFF_MARKER_LOGICAL_VIEW_CONSOLE"
            (repo / "src" / "svc.py").write_text(f"{marker} = 2\n", encoding="utf-8")

            change = repo / "openspec" / "changes" / "console-v3"
            change.mkdir(parents=True)
            plan = sample_v2_plan_dict()
            plan["change"] = "console-v3"
            plan["architecture"]["modules"][0]["ports"][0]["signature"] = long_sig
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            rc, lines, html = logical_view.render_html(str(change))
            self.assertEqual(rc, 0, "\n".join(lines))

            html_path = change / "LOGICAL_PLAN.html"
            delta_path = change / ".osmp" / "archify" / "ARCHITECTURE_DELTA.html"
            manifest_path = change / ".osmp" / "archify" / "view-manifest.json"
            self.assertTrue(html_path.is_file())
            self.assertTrue(delta_path.is_file())
            self.assertTrue(manifest_path.is_file())

            drift_rc, drift_lines = logical_view.check_view_drift(str(change))
            self.assertEqual(drift_rc, 0, "\n".join(drift_lines))

            self.assertNotRegex(html, r"<(?:script|link)\b[^>]+https?://")
            self.assertNotRegex(html, r"[\U0001F300-\U0001FAFF]")
            for legacy_tok in ('class="view-tabs"', "frame-scrubber", "togglePlayer", "stepPlayer", "_wrap_pan_viewport"):
                self.assertNotIn(legacy_tok, html)

            for required in (
                'data-archify-artifact="explainer"',
                'id="answer"',
                'id="osmp-truth-envelope"',
                'id="osmp-decision-bar"',
                'id="osmp-delta-dialog"',
                "osmp:v3:",
                "/api/feedback",
                "osmp feedback",
                "<svg",
            ):
                self.assertIn(required, html)

            unescaped = html_lib.unescape(html)
            self.assertIn(long_sig, unescaped)
            self.assertIn(marker, unescaped)

            ans_start = html.index('id="answer"')
            ans_end = html.index("</section>", ans_start)
            ans_slice = html[ans_start:ans_end]
            for banned in ("SAFE", "LOW RISK", "MERGEABLE", "NO IMPACT", "VERIFIED PR"):
                self.assertNotIn(banned, ans_slice)

            units = plan_ir.derive_review_units(plan)
            self.assertGreater(len(units), 0)
            for u in units:
                uid = u["unit_id"]
                self.assertIn(f'data-unit-id="{uid}"', html)
                self.assertIn(f'data-jump-unit="{uid}"', html)

            plan["contracts"][0]["then"] += "（漂移检测）"
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            drift_rc2, drift_lines2 = logical_view.check_view_drift(str(change))
            self.assertNotEqual(drift_rc2, 0, "\n".join(drift_lines2))

    def test_rejects_missing_or_broken_archify_dependency(self):
        import os

        logical_view = load_logical_view()
        with tempfile.TemporaryDirectory() as tmp:
            change, _ = make_view_change(tmp)
            old_val = os.environ.get("OSMP_ARCHIFY_BIN")
            os.environ["OSMP_ARCHIFY_BIN"] = "/nonexistent/archify-missing"
            try:
                cli, err = logical_view.resolve_archify_cli()
                self.assertIsNone(cli)
                self.assertTrue(err.strip())
                rc, lines, html_out = logical_view.render_html(str(change))
            finally:
                if old_val is None:
                    os.environ.pop("OSMP_ARCHIFY_BIN", None)
                else:
                    os.environ["OSMP_ARCHIFY_BIN"] = old_val
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(
                any(line.startswith("FAIL ") and line.endswith("[view:archify依赖缺失]") for line in lines),
                lines,
            )
            self.assertEqual(html_out, "")
            self.assertFalse((change / "LOGICAL_PLAN.html").exists())

    def test_rejects_failed_archify_compile_without_clobbering_target(self):
        import os

        logical_view = load_logical_view()
        sentinel = "SENTINEL_EXISTING_CONSOLE_HTML_DO_NOT_CLOBBER"
        with tempfile.TemporaryDirectory() as tmp:
            change, _ = make_view_change(tmp)
            target = change / "LOGICAL_PLAN.html"
            target.write_text(sentinel, encoding="utf-8")
            old_val = os.environ.get("OSMP_ARCHIFY_FORCE_FAIL")
            os.environ["OSMP_ARCHIFY_FORCE_FAIL"] = "1"
            try:
                rc, lines, html_out = logical_view.render_html(str(change))
            finally:
                if old_val is None:
                    os.environ.pop("OSMP_ARCHIFY_FORCE_FAIL", None)
                else:
                    os.environ["OSMP_ARCHIFY_FORCE_FAIL"] = old_val
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(
                any(line.startswith("FAIL ") and line.endswith("[view:archify编译失败]") for line in lines),
                lines,
            )
            self.assertEqual(html_out, "")
            self.assertEqual(target.read_text(encoding="utf-8"), sentinel)


if __name__ == "__main__":
    unittest.main()
