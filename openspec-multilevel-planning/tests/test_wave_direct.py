"""wave 并发引导的直译锚（W0）：实现前应四条全红。

W1 就绪集/宽度随 DAG 演进；W2 依赖不可解析具名；W3 完成路径提示；W4 全完零噪声。
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import leaf  # noqa: E402

DESIGN = """# Design: t

## D2 域表

| 域 | 职责 | 依赖 |
|---|---|---|
| 01-x | 测试域 | 无 |
"""

LEAVES = """- [ ] 1.1 写 a —— 验证（非测试）：true
- [ ] 1.2 写 b —— 验证（非测试）：true
- [ ] 1.3 写 c ⇥ 1.1 —— 验证（非测试）：true
- [ ] 1.4 写 d ⇥ 1.1∧1.2 —— 验证（非测试）：true
"""


def load_wave():
    try:
        import wave  # noqa: F401
        return wave
    except ImportError as exc:
        raise AssertionError("wave 模块不存在：%s" % exc)


def fixture(tmp, design=DESIGN, leaves=LEAVES):
    change = Path(tmp) / "openspec/changes/t"
    domain = change / "changes/01-x"
    domain.mkdir(parents=True)
    (change / "design.md").write_text(design, encoding="utf-8")
    (domain / "tasks.md").write_text(leaves, encoding="utf-8")
    return change


def run_main(module, argv):
    saved = sys.argv
    sys.argv = [module.__name__ + ".py", *argv]
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = module.main()
    finally:
        sys.argv = saved
    return code, out.getvalue()


def check(change, leaf_id, state="x"):
    path = change / "changes/01-x/tasks.md"
    text = path.read_text(encoding="utf-8")
    text = text.replace(f"- [ ] {leaf_id} ", f"- [{state}] {leaf_id} ", 1)
    path.write_text(text, encoding="utf-8")


class TestWaveDirect(unittest.TestCase):
    def test_w1_ready_set_and_width_follow_the_dag(self):
        wave = load_wave()
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            code, out = run_main(wave, [str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("宽度 2", out)
            self.assertIn("DISPATCH", out)
            self.assertIn("1.1", out)
            self.assertIn("1.2", out)
            check(change, "1.1")
            code, out = run_main(wave, [str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("1.3", out, "a 完成后 c 应就绪：\n" + out)
            self.assertNotIn("DISPATCH: 1.1", out, out)

    def test_w2_unparsable_dependency_is_named(self):
        wave = load_wave()
        with tempfile.TemporaryDirectory() as tmp:
            bad_design = DESIGN.replace("| 01-x | 测试域 | 无 |", "| 01-x | 测试域 | 见前文 |")
            change = fixture(tmp, design=bad_design)
            code, out = run_main(wave, [str(change)])
            self.assertNotEqual(code, 0, out)
            self.assertIn("域依赖不可解析", out)
        with tempfile.TemporaryDirectory() as tmp:
            bad_leaves = LEAVES.replace("⇥ 1.1 ——", "⇥ 见文档 ——")
            change = fixture(tmp, leaves=bad_leaves)
            code, out = run_main(wave, [str(change)])
            self.assertNotEqual(code, 0, out)
            self.assertIn("叶前置不可解析", out)

    def test_w3_leaf_done_and_status_emit_wave_hint(self):
        load_wave()
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            code, out = run_main(leaf, ["done", str(change / "changes/01-x"), "1.1"])
            self.assertEqual(code, 0, out)
            self.assertIn("HINT wave:", out, "done 成功未给并发提示：\n" + out)
            code, out = run_main(leaf, ["status", str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("WAVE:", out, "status 未附 WAVE 摘要：\n" + out)

    def test_w4_completed_change_has_no_dispatch_hint(self):
        wave = load_wave()
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            for leaf_id in ("1.1", "1.2", "1.3", "1.4"):
                check(change, leaf_id)
            code, out = run_main(wave, [str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("无就绪叶", out)
            self.assertNotIn("DISPATCH", out)


if __name__ == "__main__":
    unittest.main()
