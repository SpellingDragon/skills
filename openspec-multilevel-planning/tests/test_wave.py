"""wave 就绪集（wave-guidance 01.1）：DAG 演进正例、域依赖门、两类不可解析与用法/tasks 负例。

负例一律断言「以 FAIL 开头且行尾带该规则号」的判决行：降级只把 FAIL 改写成 PASS，
按行尾规则号取行才能把「被降级」与「另有红项」分开，也不靠消息正文的偶然子串。
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import wave  # noqa: E402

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

TWO_DESIGN = """# Design: t

## D2 域表

| 域 | 职责 | 依赖 |
|---|---|---|
| 01-x | 上游域 | 无 |
| 02-y | 下游域 | 01-x |
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fixture(tmp, design=DESIGN, leaves=LEAVES):
    change = Path(tmp) / "openspec/changes/t"
    write(change / "design.md", design)
    write(change / "changes/01-x/tasks.md", leaves)
    return change


def tree(tmp, design, leaves_by_domain):
    change = Path(tmp) / "openspec/changes/t"
    write(change / "design.md", design)
    for domain, leaves in leaves_by_domain.items():
        write(change / "changes" / domain / "tasks.md", leaves)
    return change


def run_main(argv):
    saved = sys.argv
    sys.argv = ["wave.py", *argv]
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = wave.main()
    finally:
        sys.argv = saved
    return code, out.getvalue()


def check(change, leaf_id, domain="01-x"):
    path = change / "changes" / domain / "tasks.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(f"- [ ] {leaf_id} ", f"- [x] {leaf_id} ", 1), encoding="utf-8")


def fail_lines(out, rule):
    """行尾带该规则号的全部 FAIL 行；降级只改前缀，取行即分辨降级与另有红项。"""
    tail = " [" + rule + "]"
    return [line for line in out.splitlines() if line.startswith("FAIL ") and line.endswith(tail)]


class TestWave(unittest.TestCase):
    def test_wave_reports_ready_set_and_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("WAVE:t 叶 0/4；就绪 2：[1.1, 1.2]；宽度 2", out)
            self.assertIn("DISPATCH: 1.1 ∥ 1.2", out)
            check(change, "1.1")
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("叶 1/4；就绪 2：[1.2, 1.3]；宽度 2", out)
            self.assertNotIn("DISPATCH: 1.1", out)
            check(change, "1.2")
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("就绪 2：[1.3, 1.4]；宽度 2", out)
            check(change, "1.3")
            check(change, "1.4")
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("WAVE:无就绪叶", out)
            self.assertNotIn("DISPATCH", out)

    def test_wave_honors_domain_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = tree(tmp, TWO_DESIGN, {
                "01-x": "- [ ] 1.1 写 a —— 验证（非测试）：true\n",
                "02-y": "- [ ] 1.1 写 b —— 验证（非测试）：true\n",
            })
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("就绪 1：[01-x#1.1]；宽度 1", out)
            self.assertNotIn("02-y#1.1", out)
            check(change, "1.1", "01-x")
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("DISPATCH: 02-y#1.1", out, out)

    def test_wave_resolves_scoped_dependency_and_prerequisite(self):
        design = TWO_DESIGN.replace("| 02-y | 下游域 | 01-x |", "| 02-y | 下游域 | 01-x#1.1 |")
        leaves = {
            "01-x": "- [ ] 1.1 写 a —— 验证（非测试）：true\n"
                    "- [ ] 1.2 写 b —— 验证（非测试）：true\n",
            "02-y": "- [ ] 1.1 写 c —— 验证（非测试）：true\n"
                    "- [ ] 1.2 写 d ⇥ 01-x#1.1 —— 验证（非测试）：true\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            change = tree(tmp, design, leaves)
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("就绪 2：[01-x#1.1, 01-x#1.2]", out)
            self.assertNotIn("02-y#", out)
            check(change, "1.1", "01-x")
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("就绪 3：[01-x#1.2, 02-y#1.1, 02-y#1.2]", out, out)

    def test_wave_keeps_prose_arrow_from_declaring_prerequisite(self):
        # 与真实 01.1 叶行同形：前段散文里的 ⇥ 不声明前置；末段 ⇥ 子句照常生效
        leaves = ("- [ ] 1.1 实现 wave：按叶行 ⇥ 与 D2 依赖列的严格语法算就绪叶；"
                  "写面 scripts/wave.py —— 验证（非测试）：true\n"
                  "- [ ] 1.2 写 d：按叶行 ⇥ 与 D2 依赖列；前置 ⇥ 1.1 —— 验证（非测试）：true\n")
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, leaves=leaves)
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("就绪 1：[1.1]；宽度 1", out)
            check(change, "1.1")
            code, out = run_main([str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("就绪 1：[1.2]；宽度 1", out)

    def test_wave_names_unparsable_domain_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = DESIGN.replace("| 01-x | 测试域 | 无 |", "| 01-x | 测试域 | 见前文 |")
            change = fixture(tmp, design=bad)
            code, out = run_main([str(change)])
            self.assertNotEqual(code, 0, out)
            self.assertTrue(fail_lines(out, "wave:域依赖不可解析"), out)
            self.assertIn("01-x", out)
            self.assertIn("见前文", out)

    def test_wave_rejects_unparsable_leaf_prerequisite(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = LEAVES.replace("⇥ 1.1 ——", "⇥ 见文档 ——")
            change = fixture(tmp, leaves=bad)
            code, out = run_main([str(change)])
            self.assertNotEqual(code, 0, out)
            self.assertTrue(fail_lines(out, "wave:叶前置不可解析"), out)
            self.assertIn("01-x#1.3", out)
            self.assertIn("见文档", out)

    def test_wave_usage_requires_exactly_one_change_dir(self):
        for argv in ([], ["a", "b"]):
            code, out = run_main(argv)
            self.assertNotEqual(code, 0, out)
            self.assertTrue(fail_lines(out, "wave:用法"), out)

    def test_wave_reports_missing_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec/changes/t"
            (change / "changes/01-x").mkdir(parents=True)
            code, out = run_main([str(change)])
            self.assertNotEqual(code, 0, out)
            self.assertTrue(fail_lines(out, "wave:tasks缺失"), out)
            self.assertIn("01-x", out)
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec/changes/t"
            change.mkdir(parents=True)
            code, out = run_main([str(change)])
            self.assertNotEqual(code, 0, out)
            self.assertTrue(fail_lines(out, "wave:tasks缺失"), out)

    def test_wave_main_is_the_dispatch_entry(self):
        """E2E：直接调 wave.main() 作为调度入口（closure 的 e2e 入口引用）。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            saved = sys.argv
            sys.argv = ["wave.py", str(change)]
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = wave.main()
            finally:
                sys.argv = saved
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("DISPATCH", out.getvalue())


if __name__ == "__main__":
    unittest.main()
