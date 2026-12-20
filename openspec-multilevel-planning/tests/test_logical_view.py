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

    def test_renders_four_act_guided_brief_with_collapsed_contract_appendix(self):
        import html as html_lib
        import re
        from tests.test_executive_brief_direct import (
            _count_board_top_level_sections,
            _extract_class_elements,
            _extract_element_by_attr_marker,
            _extract_readable_svg_widths,
            _make_plan_with_design_brief,
            _setup_brief_repo,
            _strip_hidden_blocks,
            _visible_text,
        )

        logical_view = load_logical_view()
        long_sig = (
            "SharedPort.put_with_fenced_authority_snapshot("
            "key: str, val: str, expected_epoch: int = 0, strict_isolation: bool = True"
            ") -> QuorumReceipt"
        )
        plan = _make_plan_with_design_brief()
        plan["architecture"]["modules"][0]["ports"][0]["signature"] = long_sig

        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(
                tmp,
                "wo-02-four-act",
                plan,
                diff_marker="LIVE_DIFF_WO02_APPENDIX",
            )
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")

            p1 = html.find('data-osmp-act="act-1-background"')
            p2 = html.find('data-osmp-act="act-2-architecture"')
            p3 = html.find('data-osmp-act="act-3-algorithms"')
            p4 = html.find('data-osmp-act="act-4-tradeoffs"')
            p_app = html.find('<details id="osmp-contract-appendix"')
            self.assertTrue(0 <= p1 < p2 < p3 < p4 < p_app, (p1, p2, p3, p4, p_app))

            opening = re.search(r'<details\b[^>]*\bid="osmp-contract-appendix"[^>]*>', html, re.IGNORECASE)
            self.assertIsNotNone(opening)
            self.assertIsNone(re.search(r"\bopen\b", opening.group(0), re.IGNORECASE))

            for act_name in ("act-2-architecture", "act-3-algorithms"):
                sec = _extract_element_by_attr_marker(html, f'data-osmp-act="{act_name}"')
                self.assertRegex(sec, r'class="[^"]*\bpanel-body\b[^"]*\bguided\b[^"]*"')
                figs = _extract_class_elements(sec, "guide-figure")
                texts = _extract_class_elements(sec, "guide-text")
                self.assertTrue(figs, act_name)
                self.assertTrue(texts, act_name)
                for txt_html in texts:
                    self.assertNotIn("<table", txt_html.lower())
                widths = [w for fig in figs for w in _extract_readable_svg_widths(fig)]
                self.assertTrue(widths, act_name)
                for width in widths:
                    self.assertLessEqual(width, 860.0, f"{act_name} readableWidth={width:.1f}")

            act3_text = _visible_text(_extract_element_by_attr_marker(html, 'data-osmp-act="act-3-algorithms"'))
            for triad_tok in (
                "持有同一共享存储端口实例引用",
                "消除实例级私有字典双写",
                "零状态丢失",
            ):
                self.assertIn(triad_tok, act3_text)

            prim_html = html[:p_app]
            prim_no_hidden = _strip_hidden_blocks(prim_html)
            prim_text = _visible_text(prim_html)
            self.assertLessEqual(_count_board_top_level_sections(prim_no_hidden), 6)
            self.assertLessEqual(len(prim_text), 4500)
            for banned in (
                long_sig,
                "LIVE_DIFF_WO02_APPENDIX",
                "path_prefix=",
                "signature=",
                "symbols=",
                "01-core#01.1",
                "pkg/port.py",
                'id="work-orders-dag"',
                "legacy_kv [KEEP]",
                "metrics [KEEP]",
            ):
                self.assertNotIn(banned, prim_text)

            app_unesc = html_lib.unescape(html[p_app:])
            for required in (long_sig, "LIVE_DIFF_WO02_APPENDIX", 'id="work-orders-dag"', "DISK", "MEM", "RETRY"):
                self.assertIn(required, app_unesc)

    def test_unifies_critique_entry_restores_node_click_and_supports_draft_deletion(self):
        import re
        from tests.test_executive_brief_direct import (
            _make_plan_with_design_brief,
            _setup_brief_repo,
            _strip_hidden_blocks,
        )

        logical_view = load_logical_view()
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-dock", _make_plan_with_design_brief())
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")

            dock_m = re.search(r'<script\b[^>]*\bid="osmp-dock-data"[^>]*>([\s\S]*?)</script>', html, re.IGNORECASE)
            self.assertIsNotNone(dock_m)
            dock = json.loads(dock_m.group(1))
            dock_order = [u["unit_id"] for u in dock.get("units", [])]
            self.assertTrue(dock_order)

            prim_nh = _strip_hidden_blocks(html[: html.find('<details id="osmp-contract-appendix"')])
            chip_order = re.findall(r'data-jump-unit="([^"]+)"', prim_nh)
            dom_order = re.findall(r'<(?:section|tr)\b[^>]*\bdata-unit-id="([^"]+)"', prim_nh, re.IGNORECASE)
            self.assertEqual(dock_order, chip_order)
            self.assertEqual(dock_order, dom_order)

            dock_css_m = re.search(
                r'<style\b[^>]*\bid="osmp-dock-styles"[^>]*>([\s\S]*?)</style>',
                html,
                re.IGNORECASE,
            )
            self.assertIsNotNone(dock_css_m, "缺少 osmp-dock-styles 样式块")
            self.assertRegex(dock_css_m.group(1), r"\.ask-button[^{]*\{[^}]*display\s*:\s*none\s*!important")
            dock_js = logical_view._DOCK_JS
            self.assertNotRegex(dock_js, r'closest\(\s*["\']\[data-node-id\]["\']\s*\)[\s\S]{0,400}openNoteDialog')
            self.assertIn("data-edit-note", dock_js)
            self.assertIn("data-del-note", dock_js)
            self.assertIn("data-editing-id", dock_js)
            self.assertIn("state.notes.length > 0", dock_js)
            self.assertIn("tr[data-unit-id=", dock_js)

    def test_rejects_primary_viewport_coding_noise_and_open_appendix_drift(self):
        import re
        from tests.test_arch_logic_delta_direct import sample_v2_plan_dict
        from tests.test_executive_brief_direct import _setup_brief_repo, _visible_text

        logical_view = load_logical_view()
        legacy = copy.deepcopy(sample_v2_plan_dict())
        legacy["why"] += " 变更 pkg/port.py 函数 compute(k: str) -> int path_prefix=pkg/port.py signature=foo 01-core#01.1"
        legacy["architecture"]["edges"][0]["reason"] += " 见 pkg/blob.py symbols=BlobView"

        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-drift", legacy, diff_marker="LIVE_DIFF_DRIFT_GUARD")
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))

            drift_ok_rc, drift_ok_lines = logical_view.check_view_drift(str(cdir))
            self.assertEqual(drift_ok_rc, 0, "\n".join(drift_ok_lines))

            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")
            prim_text = _visible_text(html[: html.find('<details id="osmp-contract-appendix"')])
            for noisy_tok in ("pkg/port.py", "pkg/blob.py", "path_prefix=", "signature=", "symbols=", "01-core#01.1", "compute(k: str)"):
                self.assertNotIn(noisy_tok, prim_text)

            html_path = cdir / "LOGICAL_PLAN.html"
            tampered_open = re.sub(
                r'(<details\b[^>]*\bid="osmp-contract-appendix")',
                r"\1 open",
                html,
                count=1,
            )
            self.assertNotEqual(tampered_open, html)
            html_path.write_text(tampered_open, encoding="utf-8")
            rc_open, lines_open = logical_view.check_view_drift(str(cdir))
            self.assertNotEqual(rc_open, 0, "\n".join(lines_open))

            tampered_noise = html.replace("</body>", "<div>path_prefix=pkg/evil.py</div></body>", 1)
            html_path.write_text(tampered_noise, encoding="utf-8")
            rc_noise, lines_noise = logical_view.check_view_drift(str(cdir))
            self.assertNotEqual(rc_noise, 0, "\n".join(lines_noise))

    def test_renders_four_pass_decision_flow_lifecycle_switcher_and_tradeoffs_fork(self):
        import re
        from tests.test_executive_brief_direct import (
            _extract_element_by_attr_marker,
            _extract_readable_svg_widths,
            _make_plan_with_design_brief,
            _setup_brief_repo,
            _visible_text,
        )

        logical_view = load_logical_view()
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-four-pass", _make_plan_with_design_brief())
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")
            p_app = html.find('<details id="osmp-contract-appendix"')
            primary_html = html[:p_app]
            primary_text = _visible_text(primary_html)

            for banned_lbl in ("核心机制 1", "核心机制 2", "步骤 1", "机制1"):
                self.assertNotIn(banned_lbl, primary_text)

            # 第三幕：decision_flow（? 判定门 + removed 旧路径）+ state_lifecycle + 切换器 + 渐进展开
            act3_sec = _extract_element_by_attr_marker(primary_html, 'data-osmp-act="act-3-algorithms"')
            self.assertIn("osmp-alg-switcher", act3_sec)
            self.assertIn("[判定分叉图]", act3_sec)
            self.assertIn("[状态生命周期图]", act3_sec)
            self.assertIn("osmp-progressive-steps", act3_sec)
            self.assertNotIn("is-step-open", act3_sec)
            self.assertIn("osmp-inspector-prompt", act3_sec)
            self.assertIn('data-node-id="decision_gate"', act3_sec)
            self.assertIn('data-node-id="blocked_legacy"', act3_sec)
            self.assertIn('data-change="removed"', act3_sec)
            self.assertRegex(act3_sec, r'data-node-label="[^"]*\?"')
            for w in _extract_readable_svg_widths(act3_sec):
                self.assertLessEqual(w, 860.0)

            sm_match = re.search(r'<section\b[^>]*id="(panel_unit_state_machine_[^"]+)"[^>]*>', primary_html)
            self.assertIsNotNone(sm_match, "缺少状态机机制面板")
            self.assertIn("osmp-alg-folded", sm_match.group(0))
            sm_sec = _extract_element_by_attr_marker(primary_html, f'id="{sm_match.group(1)}"')
            self.assertIn('data-edge-id="tr_', sm_sec)
            for w in _extract_readable_svg_widths(sm_sec):
                self.assertLessEqual(w, 860.0)

            # 第四幕：同时保留 .panel-body.guided 分叉 SVG 与底部单行极简 .osmp-tradeoffs-table 拍板条
            act4_sec = _extract_element_by_attr_marker(primary_html, 'data-osmp-act="act-4-tradeoffs"')
            self.assertRegex(act4_sec, r'class="[^"]*\bpanel-body\b[^"]*\bguided\b[^"]*"')
            self.assertIn("osmp-tradeoffs-strip", act4_sec)
            self.assertIn("osmp-tradeoffs-table", act4_sec)
            self.assertIn("data-fork-node=", act4_sec)
            self.assertIn('data-change="added"', act4_sec)
            self.assertIn('data-change="removed"', act4_sec)
            for w in _extract_readable_svg_widths(act4_sec):
                self.assertLessEqual(w, 860.0)

            # 图文双向点选联动 JS 就位，且点击节点不弹批注对话框
            dock_js = logical_view._DOCK_JS
            self.assertIn("activateAlgPanel", dock_js)
            self.assertIn("openStepInPanel", dock_js)
            self.assertIn("ol.osmp-progressive-steps > li", dock_js)
            self.assertIn(".block-diagram [data-node-id]", dock_js)
            self.assertNotRegex(dock_js, r'closest\(\s*["\']\[data-node-id\]["\']\s*\)[\s\S]{0,400}openNoteDialog')

    def test_renders_progressive_inspector_single_adr_slots_and_circle_padding(self):
        import re
        from tests.test_executive_brief_direct import (
            _extract_element_by_attr_marker,
            _extract_readable_svg_widths,
            _make_plan_with_design_brief,
            _setup_brief_repo,
        )

        logical_view = load_logical_view()
        plan = _make_plan_with_design_brief()
        # 追加第二条 ADR，验证每条 ADR 独立 2 泳道 × 3 列高清图槽切换。
        plan["adrs"].append({
            "id": "ADR-2",
            "title": "单一附录收底全部底层签名与工单泳道",
            "decision": "将所有文件路径、函数签名与波次工单全部移入页尾默认折叠附录。",
            "rejected_alternatives": [
                {"option": "继续在主视口展开底层键值大表", "reason": "会稀释高层设计注意力"}
            ],
            "tradeoff": "查阅底层明细需点击下钻按钮或展开附录。",
            "high_risk": False,
        })
        plan["design_brief"]["tradeoffs"].append({
            "adr_id": "ADR-2",
            "topic": "单一附录收底底层签名与工单泳道",
            "chosen": "移入页尾默认折叠附录",
            "rejected": "继续平铺键值大表（稀释高层注意力）",
            "impact": "查阅明细需下钻展开附录",
        })
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-inspector", plan)
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")
            p_app = html.find('<details id="osmp-contract-appendix"')
            primary_html = html[:p_app]
            appendix_html = html[p_app:]

            # 1. 圆圈序号净空保护、追问按钮彻底隐藏、单舞台切换隐藏与移除蚂蚁图限高。
            dock_css_m = re.search(
                r'<style\b[^>]*\bid="osmp-dock-styles"[^>]*>([\s\S]*?)</style>',
                html,
                re.IGNORECASE,
            )
            self.assertIsNotNone(dock_css_m)
            css = dock_css_m.group(1)
            self.assertIn("padding: 6px 10px 14px 38px !important;", css)
            self.assertIn('[aria-controls^="explainer-follow-up-"]', css)
            self.assertIn("section.panel.osmp-alg-folded { display: none !important; }", css)
            self.assertNotIn("max-height: 350px", css)
            self.assertNotIn("max-height: 400px", css)

            # 2. 结构化三栏穿透抽屉初始收起为单行提示条，JSON 数据源与下钻附录锚点全部真实闭合。
            drawer_ids = re.findall(r'class="osmp-inspector-drawer is-collapsed"\s+data-inspector-for="([^"]+)"', primary_html)
            self.assertGreaterEqual(len(drawer_ids), 4, f"缺少收起态穿透抽屉提示条: {drawer_ids}")
            for pid in drawer_ids:
                self.assertIn(f'class="osmp-inspector-prompt" data-expand-inspector="{pid}"', primary_html)
            insp_m = re.search(
                r'<script\b[^>]*\bid="osmp-inspector-data"[^>]*>([\s\S]*?)</script>',
                html,
                re.IGNORECASE,
            )
            self.assertIsNotNone(insp_m, "缺少 osmp-inspector-data")
            insp_data = json.loads(insp_m.group(1))
            for pid in drawer_ids:
                self.assertIn(pid, insp_data)
                cards = insp_data[pid].get("cards") or {}
                self.assertTrue(cards, f"{pid} 穿透卡为空")
                for card in cards.values():
                    self.assertEqual(len(card.get("sections") or []), 3)
                    anc = str(card.get("drill_anchor") or "")
                    self.assertTrue(anc)
                    self.assertIn(f'id="{anc}"', appendix_html, f"附录缺少下钻锚点 {anc}")

            # 3. 每个第三幕机制面板头部均渲染同一组单舞台切换栏。
            self.assertGreaterEqual(primary_html.count('class="osmp-alg-switcher"'), 2)
            self.assertIn("data-alg-check-for=", primary_html)

            # 4. 第四幕每条 ADR 独立高清 2 泳道 × 3 列图槽，首条可见、次条默认 hidden，紧凑 3 列一体选择器。
            act4_sec = _extract_element_by_attr_marker(primary_html, 'data-osmp-act="act-4-tradeoffs"')
            slots = re.findall(r'<div class="osmp-adr-fig-slot"[^>]*>', act4_sec)
            self.assertEqual(len(slots), 2, f"期望 2 个 ADR 独立图槽，实得 {slots}")
            self.assertIn('data-adr-fig="unit:adr:ADR-1"', slots[0])
            self.assertNotIn("hidden", slots[0])
            self.assertIn('data-adr-fig="unit:adr:ADR-2"', slots[1])
            self.assertIn("hidden", slots[1])
            for w in _extract_readable_svg_widths(act4_sec):
                self.assertLessEqual(w, 860.0)
            self.assertIn("分叉图切换", act4_sec)
            self.assertNotIn("采纳 / 淘汰", act4_sec)

            # 5. 运行态 JS 含渐进收起提示条、点击展开/收起三栏抽屉、重排通知、下钻跳转与单 ADR 图槽切换，且无节点劫持。
            dock_js = logical_view._DOCK_JS
            self.assertIn("osmp-inspector-data", dock_js)
            self.assertIn("renderInspectorCollapsedPrompt", dock_js)
            self.assertIn("osmp-inspector-prompt", dock_js)
            self.assertIn("data-expand-inspector", dock_js)
            self.assertIn("osmp-inspector-close", dock_js)
            self.assertIn("data-close-inspector", dock_js)
            self.assertIn("notifyBoardRelayout", dock_js)
            self.assertIn("keepCollapsed", dock_js)
            self.assertIn("is-step-open", dock_js)
            self.assertIn("data-drill-appendix", dock_js)
            self.assertIn("drillToAppendix", dock_js)
            self.assertIn("activateAdr", dock_js)
            self.assertIn("data-adr-fig", dock_js)


if __name__ == "__main__":
    unittest.main()
