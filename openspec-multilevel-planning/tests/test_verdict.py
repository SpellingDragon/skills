"""判决出口的回归测试：显式规则号、行尾后缀、降级只认精确相等、规则号必填。"""
import os
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import verdict  # noqa: E402


class TestVerdict(unittest.TestCase):
    def degrade(self, rule):
        """把 OSMP_DEGRADE 设成该规则号，用例结束恢复原值。"""
        mark = object()
        saved = os.environ.get("OSMP_DEGRADE", mark)
        os.environ["OSMP_DEGRADE"] = rule

        def restore():
            if saved is mark:
                os.environ.pop("OSMP_DEGRADE", None)
            else:
                os.environ["OSMP_DEGRADE"] = saved

        self.addCleanup(restore)

    def test_verdict_prints_rule_suffix(self):
        """两侧判决都把规则号挂在行尾，供负例按行尾取行。"""
        lines = []
        self.assertEqual(verdict.ok(lines, "示例:放行之判", "示例:放行之规"), 0)
        self.assertEqual(lines, ["PASS 示例:放行之判 [示例:放行之规]"])
        lines = []
        self.assertEqual(verdict.fail(lines, "示例:判红之判", "示例:判红之规"), 1)
        self.assertEqual(lines, ["FAIL 示例:判红之判 [示例:判红之规]"])

    def test_verdict_degrades_only_on_exact_rule(self):
        """降级只认精确相等的规则号：互为子串的另一条判决照旧判红。"""
        self.degrade("示例:某规")
        lines = []
        self.assertEqual(verdict.fail(lines, "示例:判红之判", "示例:某规"), 0)
        self.assertEqual(lines, ["PASS 示例:判红之判（降级放行） [示例:某规]"])
        lines = []
        self.assertEqual(verdict.fail(lines, "示例:判红之判", "示例:某规甲"), 1)
        self.assertEqual(lines, ["FAIL 示例:判红之判 [示例:某规甲]"])

    def test_verdict_requires_rule(self):
        """规则号必填：两参调用（旧式）直接 TypeError，消息尾回退已移除。"""
        lines = []
        with self.assertRaises(TypeError):
            verdict.fail(lines, "示例:旧判决 尾巴")
        with self.assertRaises(TypeError):
            verdict.ok(lines, "示例:旧判决 尾巴")
        self.assertEqual(lines, [], "无号调用不应产出判决行")


if __name__ == "__main__":
    unittest.main()
