"""自包含离线交互式逻辑执行计划网页渲染器测试（03.1 [C33]）。"""
import json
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
            for marker in (
                'id="view-review"',
                'id="view-architecture"',
                'id="view-logic"',
                'id="view-dag"',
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
                "wo-drawer",
                "<svg",
                "01-core#01.1",
                "01-core#01.2",
                "UNSIGNED",
            ):
                self.assertIn(marker, html)
            self.assertLess(html.index('id="view-review"'), html.index('id="view-architecture"'))
            self.assertLess(html.index('id="view-architecture"'), html.index('id="view-logic"'))
            self.assertLess(html.index('id="view-logic"'), html.index('id="view-dag"'))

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


if __name__ == "__main__":
    unittest.main()
