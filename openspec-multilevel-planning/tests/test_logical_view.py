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

    def test_renders_native_archify_four_act_contract_without_custom_dom_hacks(self):
        import re
        import plan_ir
        from tests.test_executive_brief_direct import (
            _extract_element_by_attr_marker,
            _make_plan_with_design_brief,
            _setup_brief_repo,
            _strip_hidden_blocks,
            _visible_text,
        )

        logical_view = load_logical_view()
        plan = _make_plan_with_design_brief()
        plan["adrs"].append({
            "id": "ADR-2",
            "title": "单一原生对比表承接全部取舍决策",
            "decision": "第四幕使用单张满宽 Archify 原生 comparison 对比表承接全部取舍决策。",
            "rejected_alternatives": [
                {"option": "逐条生成小岔路图", "reason": "文字截断严重且维护成本倍增"}
            ],
            "tradeoff": "放弃装饰性小图换取高密度可读对比与零二次编译。",
            "high_risk": True,
            "leaves": ["01-core#01.1"],
        })
        plan["design_brief"]["core_algorithms"].append({
            "id": "ALG-SM-GUARD",
            "title": "状态机异常转移与幂等恢复机制",
            "diagram_ref": "SM-PORT-LIFECYCLE",
            "preconditions": "写入触发时状态处于受控初始态且持有锁凭据。",
            "core_mechanics": [
                "检测到约束违例时拒绝提交并保持原状态不变。",
                "记录可恢复上下文供调用方幂等重试。",
            ],
            "invariants": "任何失败转移不产生脏状态且支持重复执行收敛。",
            "leaves": ["01-core#01.1"],
        })
        sm = plan["core_logic"]["state_machines"][0]
        sm["transitions"][0]["from_state"] = "BRIEF_VALIDATING"
        sm["transitions"][0]["to_state"] = "FOUR_ACT_READY_TO_SIGN"
        sm["transitions"][0]["guard"] = "BRIEF_VALIDATING -> FOUR_ACT_READY_TO_SIGN (plan:高层简报失格)"
        sm["transitions"][0]["failure_post"] = {
            "disk": "磁盘: 保持空状态不变",
            "memory": "内存: 缓冲清空零残留",
            "retry": "重试: 允许安全幂等重试",
        }
        long_topic = "单一满宽原生对比表完整承接长议题标题而不因三十六字硬上限发生省略截断导致审阅失真"
        long_chosen = (
            "第四幕使用单一满宽原生对比表完整呈现全部关键决策细节，无论是超过九十字的采纳方案阐述还是跨模块协同约束，"
            "均在主视口表格单元内自然折行展示而绝不追加省略号截断尾段关键信息。"
        )
        long_rejected = (
            "逐条生成窄栏小岔路图或对单元格施加九十字硬裁剪（一旦决策理由包含多段前提条件与定量阈值说明，"
            "后半句核心否定依据就会被无声截断并迫使审阅者翻查原始文件）。"
        )
        long_impact = (
            "显著提升高层审阅可读性并消除二次编译失真，所有在两百四十字契约上限内的取舍理由、淘汰短板与外部边界影响"
            "均可一屏完整核对。"
        )
        plan["design_brief"]["tradeoffs"].append({
            "adr_id": "ADR-2",
            "topic": long_topic,
            "chosen": long_chosen,
            "rejected": long_rejected,
            "impact": long_impact,
        })

        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-native-four-act", plan)
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")

            p_app = html.find('<details id="osmp-contract-appendix"')
            self.assertGreater(p_app, 0, "缺少默认折叠契约附录 osmp-contract-appendix")
            primary_html = html[:p_app]
            primary_no_hidden = _strip_hidden_blocks(primary_html)
            primary_text = _visible_text(primary_html)
            appendix_html = _extract_element_by_attr_marker(html, 'id="osmp-contract-appendix"', tag_name="details")
            self.assertTrue(appendix_html, "未能提取完整契约附录节点")
            appendix_open = re.match(r"<details\b[^>]*>", appendix_html)
            self.assertIsNotNone(appendix_open)
            self.assertNotRegex(appendix_open.group(0), r"\bopen\b", "契约附录默认必须折叠")
            appendix_text = _visible_text(appendix_html)

            # 1. 彻底无手搓魔改残留，且不屏蔽原生步骤说明段落。
            forbidden_tokens = (
                "osmp-alg-switcher",
                "osmp-alg-folded",
                "osmp-inspector-drawer",
                "osmp-inspector-data",
                "osmp-adr-fig-slot",
                "spotlightDiagram",
                "osmp-progressive-steps",
                "osmp-inspector-prompt",
                "activateAdr",
            )
            dock_js = logical_view._DOCK_JS
            dock_css = logical_view._DOCK_CSS
            for tok in forbidden_tokens:
                self.assertNotIn(tok, html, f"HTML 残留已删除魔改标识: {tok}")
                self.assertNotIn(tok, dock_js, f"_DOCK_JS 残留已删除魔改标识: {tok}")
                self.assertNotIn(tok, dock_css, f"_DOCK_CSS 残留已删除魔改标识: {tok}")
            self.assertNotIn("li > p { display: none", html)
            self.assertNotIn("li > p { display: none", dock_css)
            self.assertNotRegex(dock_css, r"li\s*>\s*p\s*\{[^}]*display\s*:\s*none", "禁止屏蔽原生步骤说明 <p>")
            self.assertNotRegex(html, r"li\s*>\s*p\s*\{[^}]*display\s*:\s*none", "禁止屏蔽原生步骤说明 <p>")

            # 2. 默认全亮可读画布、原生步骤正文非空、多算法面板按静态连续编号排列且无隐藏折叠。
            preview_tags = re.findall(r"<[^>]*\bdiagram-preview\b[^>]*>", primary_no_hidden)
            self.assertGreaterEqual(len(preview_tags), 3, f"期望至少 3 个原生画布，实得 {len(preview_tags)}")
            for tag in preview_tags:
                self.assertNotRegex(tag, r'\bclass="[^"]*\bfocusing\b[^"]*"', f"初始画布不应常驻 focusing: {tag}")

            guide_blocks = re.findall(
                r'<div\b[^>]*class="[^"]*\bguide-text\b[^"]*"[^>]*>[\s\S]*?<ol\b[^>]*class="[^"]*\bsteps\b[^"]*"[^>]*>([\s\S]*?)</ol>',
                primary_no_hidden,
            )
            self.assertGreaterEqual(len(guide_blocks), 3, f"期望第二/三幕至少 3 组原生 steps，实得 {len(guide_blocks)}")
            for ol_inner in guide_blocks:
                li_items = re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", ol_inner)
                self.assertGreater(len(li_items), 0, "原生 <ol class='steps'> 不应为空")
                for li_html in li_items:
                    p_m = re.search(r"<p\b[^>]*>([\s\S]*?)</p>", li_html)
                    self.assertIsNotNone(p_m, f"步骤 <li> 缺少原生 <p> 说明: {li_html}")
                    self.assertTrue(_visible_text(p_m.group(1)), f"步骤 <p> 正文不应为空: {li_html}")

            panel_nums = re.findall(r'class="panel-id"[^>]*>(\d+)</a>', primary_no_hidden)
            self.assertEqual(panel_nums, ["1", "2", "3", "4"], f"期望静态连续编号 1..4，实得 {panel_nums}")
            content_panel_tags = re.findall(r'<section\b[^>]*class="[^"]*\bpanel\b[^"]*"[^>]*>', primary_no_hidden)
            for tag in content_panel_tags:
                self.assertNotIn("osmp-alg-folded", tag)
                self.assertNotRegex(tag, r"\bhidden\b", f"主视口面板不应隐藏折叠: {tag}")

            # 3. 第四幕 #panel-tradeoffs-impact 为单张满宽原生 comparison 对比表，无伪造岔路图。
            act4_sec = _extract_element_by_attr_marker(primary_no_hidden, 'data-osmp-act="act-4-tradeoffs"')
            self.assertIn('id="panel-tradeoffs-impact"', act4_sec)
            self.assertIn('data-block-type="comparison"', act4_sec)
            self.assertNotIn('<figure class="diagram', act4_sec)
            self.assertNotIn("data-diagram-type=", act4_sec)

            tables = re.findall(r"<table\b[^>]*>", act4_sec, re.IGNORECASE)
            self.assertEqual(len(tables), 1, f"第四幕应为单张原生 comparison 对比表，实得 {tables}")
            self.assertRegex(tables[0], r'\bclass="[^"]*\bosmp-tradeoffs-table\b[^"]*"')
            thead_m = re.search(r"<thead\b[^>]*>([\s\S]*?)</thead>", act4_sec, re.IGNORECASE)
            self.assertIsNotNone(thead_m, "第四幕对比表缺少表头")
            thead_text = _visible_text(thead_m.group(1))
            for col_kw in ("采纳", "放弃", "影响", "拍板确认"):
                self.assertIn(col_kw, thead_text)
            act4_text = _visible_text(act4_sec)
            for full_cell in (long_topic, long_chosen, long_rejected, long_impact):
                self.assertIn(full_cell, act4_text)
            self.assertNotIn("…", act4_text)

            adr_units = [u["unit_id"] for u in plan_ir.derive_review_units(plan) if u["kind"] == "adr"]
            self.assertGreaterEqual(len(adr_units), 2, f"期望至少 2 条 ADR 单元，实得 {adr_units}")
            for uid in adr_units:
                self.assertTrue(uid.startswith("unit:adr:"), f"ADR unit_id 前缀异常: {uid}")
                self.assertRegex(
                    act4_sec,
                    rf'<tr\b[^>]*class="[^"]*\bosmp-tradeoff-row\b[^"]*"[^>]*\bdata-unit-id="{re.escape(uid)}"[^>]*>',
                )
                self.assertIn(f'<input type="checkbox" data-unit-id="{uid}">', act4_sec)
                self.assertIn(f'data-note-unit="{uid}">[C 批注]</button>', act4_sec)

            # 4. 主视口零底层噪音回漏，折叠附录完整保留零截断契约。
            for leak in (
                "BRIEF_VALIDATING",
                "FOUR_ACT_READY_TO_SIGN",
                "磁盘:",
                "磁盘：",
                "内存:",
                "内存：",
                "重试:",
                "重试：",
                "(plan:",
                "（plan:",
            ):
                self.assertNotIn(leak, primary_text, f"主视口回漏底层噪音: {leak}")
            self.assertEqual(
                re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", primary_text),
                [],
                "主视口不应回漏全大写下划线状态枚举常量",
            )
            for raw_tok in (
                "BRIEF_VALIDATING",
                "FOUR_ACT_READY_TO_SIGN",
                "(plan:高层简报失格)",
                "保持空状态不变",
                "缓冲清空零残留",
                "允许安全幂等重试",
            ):
                self.assertIn(raw_tok, appendix_text, f"折叠附录丢失原文契约: {raw_tok}")

    def test_stage_b_engineering_zero_intrusion_and_human_decision_projection(self):
        import html as html_lib
        import re
        from tests.test_executive_brief_direct import (
            _extract_element_by_attr_marker,
            _make_plan_with_design_brief,
            _setup_brief_repo,
            _strip_hidden_blocks,
            _visible_text,
        )

        logical_view = load_logical_view()

        # 场景 A：纯 escalation="engineering" 反例（5 条）零打扰退回页尾附录，主视口零反例卡片。
        eng_ces = [
            {
                "id": f"CE-ENG-{idx:03d}",
                "kind": "SURVIVING_MUTANT" if idx <= 3 else "ORPHAN_SYMBOL",
                "escalation": "engineering",
                "title": f"工程自闭环反例 {idx}",
                "location": f"pkg/port.py:{idx + 10}",
                "repro_input": f"eng_case_{idx}",
                "baseline_output": "ok",
                "candidate_output": "mismatch",
            }
            for idx in range(1, 6)
        ]
        eng_doc = {
            "schema_version": 1,
            "change": "wo-02-stage-b-eng",
            "hard_blocks": [],
            "counterexamples": eng_ces,
        }
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-stage-b-eng", _make_plan_with_design_brief())
            ce_path = cdir / ".osmp" / "counterexamples.json"
            ce_path.parent.mkdir(parents=True, exist_ok=True)
            ce_path.write_text(json.dumps(eng_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            rc_eng, lines_eng, html_eng = logical_view.render_html(str(cdir))
            self.assertEqual(rc_eng, 0, "\n".join(lines_eng))
            self.assertNotIn("osmp-ce-cluster", html_eng)

            p_app_eng = html_eng.find('<details id="osmp-contract-appendix"')
            self.assertGreater(p_app_eng, 0, "缺少默认折叠契约附录 osmp-contract-appendix")
            primary_eng = html_eng[:p_app_eng]
            primary_eng_no_hidden = _strip_hidden_blocks(primary_eng)
            primary_eng_text = _visible_text(primary_eng)
            for forbidden in ("data-ruling-box", "stage-b-impact-guide", "stage-b-decision-table"):
                self.assertNotIn(forbidden, primary_eng, f"纯工程反例主视口不应出现 {forbidden}")
                self.assertNotIn(forbidden, primary_eng_no_hidden, f"纯工程反例主视口不应出现 {forbidden}")
            for leak in ("SURVIVING_MUTANT", "ORPHAN_SYMBOL", "STAGE-B"):
                self.assertNotIn(leak, primary_eng_text, f"纯工程反例主视口不应回漏 {leak}")

            appendix_eng = _extract_element_by_attr_marker(
                html_eng,
                'id="osmp-contract-appendix"',
                tag_name="details",
            )
            self.assertTrue(appendix_eng, "未能提取完整契约附录节点")
            eng_open = re.match(r"<details\b[^>]*>", appendix_eng)
            self.assertIsNotNone(eng_open)
            self.assertNotRegex(eng_open.group(0), r"\bopen\b", "契约附录默认必须折叠")
            self.assertIn('id="engineering-audit-ledger"', appendix_eng)
            appendix_eng_text = _visible_text(appendix_eng)
            for ce in eng_ces:
                self.assertIn(ce["id"], appendix_eng_text)
                self.assertIn(ce["kind"], appendix_eng_text)
                self.assertIn(ce["location"], appendix_eng_text)

        # 场景 B：escalation="human" 真越界项投影为原生 .guided 影响图 + 纯中文一键拍板对比表。
        human_ces = [
            {
                "id": "CE-INV-001",
                "kind": "INVARIANT_DRIFT",
                "escalation": "human",
                "module_id": "port",
                "file": "scripts/foo.py",
                "line": 123,
                "location": "scripts/foo.py:123",
                "symbol": "scripts/a.py::fn_a",
                "title": "INVARIANT_DRIFT scripts/foo.py:123 Tree_base (St) 输出状态不一致",
                "repro_input": "scripts/foo.py:123 Tree_base (St)",
                "baseline_output": "Tree_base (St) 写入后读取保持一致",
                "candidate_output": "scripts/foo.py:123 Tree_base (St) 读回旧值导致状态不一致",
                "default_waive_reason": "经核实该基线变化符合新边界语义，予以放行",
                "default_law_kind": "entry_assertion",
                "default_law_target": "pkg/port.py::SharedPort.get",
            },
            {
                "id": "CE-BL-002",
                "kind": "UNDECLARED_BLAST",
                "escalation": "human",
                "module_id": "blob",
                "file": "scripts/a.py",
                "line": 45,
                "location": "scripts/a.py:45",
                "symbol": "scripts/a.py::fn_a -> scripts/b.py::fn_b (call)",
                "title": "UNDECLARED_BLAST scripts/a.py::fn_a -> scripts/b.py::fn_b (call)",
                "repro_input": "declared_surface: .gitignore, scripts/a.py, scripts/b.py",
                "baseline_output": "declared_surface: .gitignore, pkg/blob.py",
                "candidate_output": "scripts/a.py::fn_a -> scripts/b.py::fn_b (call) 触发计划外跨模块联动",
                "default_waive_reason": "该跨模块协作属预期同步调整，允许放行",
                "default_law_kind": "topology_rule",
                "default_law_target": "openspec/topology.json",
            },
        ]
        human_doc = {
            "schema_version": 1,
            "change": "wo-02-stage-b-human",
            "hard_blocks": [],
            "counterexamples": human_ces,
        }
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(tmp, "wo-02-stage-b-human", _make_plan_with_design_brief())
            ce_path = cdir / ".osmp" / "counterexamples.json"
            ce_path.parent.mkdir(parents=True, exist_ok=True)
            ce_path.write_text(json.dumps(human_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            rc_h, lines_h, html_h = logical_view.render_html(str(cdir))
            self.assertEqual(rc_h, 0, "\n".join(lines_h))
            self.assertNotIn("osmp-ce-cluster", html_h)

            p_app_h = html_h.find('<details id="osmp-contract-appendix"')
            self.assertGreater(p_app_h, 0, "缺少默认折叠契约附录 osmp-contract-appendix")
            primary_h = html_h[:p_app_h]
            primary_h_no_hidden = _strip_hidden_blocks(primary_h)
            primary_h_text = _visible_text(primary_h)

            # 1. 原生 .guided 影响定位图与满宽拍板对比表
            guide_sec = _extract_element_by_attr_marker(primary_h_no_hidden, 'id="stage-b-impact-guide"')
            self.assertTrue(guide_sec, "主视口缺少原生影响定位面板 stage-b-impact-guide")
            self.assertRegex(guide_sec, r'\bclass="[^"]*\bguided\b[^"]*"', "stage-b-impact-guide 应使用原生 .guided 布局")
            self.assertIn('class="guide-text"', guide_sec)
            self.assertRegex(guide_sec, r'<ol\b[^>]*class="[^"]*\bsteps\b[^"]*"')
            self.assertIn('<figure class="diagram', guide_sec)
            self.assertRegex(guide_sec, r"<svg\b[^>]*>")
            guide_text = _visible_text(guide_sec)
            for comp_name in ("共享存储端口", "原文读写视图"):
                self.assertIn(comp_name, guide_text, f"影响定位图未映射中文概念组件名: {comp_name}")

            table_sec = _extract_element_by_attr_marker(primary_h_no_hidden, 'id="stage-b-decision-table"')
            self.assertTrue(table_sec, "主视口缺少原生拍板对比表面板 stage-b-decision-table")
            self.assertIn('data-block-type="comparison"', table_sec)
            self.assertRegex(table_sec, r'<table\b[^>]*class="[^"]*\bosmp-stage-b-table\b[^"]*"')
            self.assertIn("您的拍板决定", _visible_text(table_sec))

            # 2. 主视口可见纯文本零底层路径、调用链、机器枚举回漏；附录完整保留原始细节。
            for leak in (
                "scripts/foo.py",
                "scripts/a.py",
                "scripts/b.py",
                "::fn_a",
                "::fn_b",
                "UNDECLARED_BLAST",
                "INVARIANT_DRIFT",
                "Tree_base (St)",
                "declared_surface",
                ".gitignore",
            ):
                self.assertNotIn(leak, primary_h_text, f"Stage-B 主视口可见文本回漏底层噪音: {leak}")
            self.assertEqual(
                re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", primary_h_text),
                [],
                "Stage-B 主视口可见文本不应回漏全大写下划线枚举常量",
            )

            appendix_h = _extract_element_by_attr_marker(
                html_h,
                'id="osmp-contract-appendix"',
                tag_name="details",
            )
            self.assertTrue(appendix_h, "未能提取完整契约附录节点")
            self.assertIn('id="stage-b-raw-evidence"', appendix_h)
            appendix_h_text = _visible_text(appendix_h)
            for raw_detail in (
                "CE-INV-001",
                "CE-BL-002",
                "INVARIANT_DRIFT",
                "UNDECLARED_BLAST",
                "scripts/foo.py:123",
                "scripts/a.py::fn_a -> scripts/b.py::fn_b (call)",
                "declared_surface: .gitignore, scripts/a.py, scripts/b.py",
                "Tree_base (St)",
            ):
                self.assertIn(raw_detail, appendix_h_text, f"页尾附录丢失原始技术细节: {raw_detail}")

            # 3. 每条 human 反例具备纯中文三选一单选框及非空预填的 reason / law_target。
            expected_choices = [
                ("reject", "打回修改"),
                ("waive", "符合预期，直接放行"),
                ("fold_as_law", "固化为长期防护规则"),
            ]
            self.assertEqual(
                re.findall(r'data-ruling-box="([^"]+)"', table_sec),
                ["CE-INV-001", "CE-BL-002"],
            )
            for ce in human_ces:
                cid = ce["id"]
                box_html = _extract_element_by_attr_marker(
                    table_sec,
                    f'data-ruling-box="{cid}"',
                    tag_name="div",
                )
                self.assertTrue(box_html, f"缺少 {cid} 拍板控件容器")
                radios = re.findall(
                    r'<label\b[^>]*>\s*<input\b[^>]*type="radio"[^>]*value="([^"]+)"[^>]*data-ce-id="'
                    + re.escape(cid)
                    + r'"[^>]*data-field="action"[^>]*>\s*<span>([^<]+)</span>\s*</label>',
                    box_html,
                )
                self.assertEqual(radios, expected_choices, f"{cid} 三选一单选框文案或枚举异常: {radios}")

                reason_m = re.search(
                    r'<input\b[^>]*value="([^"]*)"[^>]*data-ce-id="'
                    + re.escape(cid)
                    + r'"[^>]*data-field="reason"',
                    box_html,
                )
                self.assertIsNotNone(reason_m, f"{cid} 缺少 data-field='reason' 预填框")
                reason_val = html_lib.unescape(reason_m.group(1)).strip()
                self.assertEqual(reason_val, ce["default_waive_reason"])

                target_m = re.search(
                    r'<input\b[^>]*value="([^"]*)"[^>]*data-ce-id="'
                    + re.escape(cid)
                    + r'"[^>]*data-field="law_target"',
                    box_html,
                )
                self.assertIsNotNone(target_m, f"{cid} 缺少 data-field='law_target' 预填框")
                target_val = html_lib.unescape(target_m.group(1)).strip()
                self.assertEqual(target_val, ce["default_law_target"])

                kind_sel_m = re.search(
                    r'<select\b[^>]*data-ce-id="' + re.escape(cid) + r'"[^>]*data-field="law_kind"[^>]*>([\s\S]*?)</select>',
                    box_html,
                )
                self.assertIsNotNone(kind_sel_m, f"{cid} 缺少 data-field='law_kind' 下拉框")
                self.assertRegex(
                    kind_sel_m.group(1),
                    rf'<option\b[^>]*value="{re.escape(ce["default_law_kind"])}"[^>]*\bselected\b',
                )


if __name__ == "__main__":
    unittest.main()
