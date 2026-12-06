"""checkcov 元门的回归测试：干净跑与恢复两根正锚，逐条规则的负例，扫描边界的扩面。

负例一律断言「以 FAIL 开头且行尾带该规则号」的判决行：降级只把 FAIL 改写成 PASS，
按行尾规则号取行才能把「被降级」与「另有红项」分开，也不靠消息正文的偶然子串。
"""
import contextlib
import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import checkcov  # noqa: E402

HEADER = "rule_id\tmodule\tnegative_test\n"
TABLE = "tests.test_checkcov.TestCheckcov"
FIXTURE_RULE = "fake:夹具之规"
FIXTURE_NEGATIVE = TABLE + ".test_checkcov_fixture_rule_is_killed"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fail_lines(out, rule):
    """行尾带该规则号的全部 FAIL 行；负例据此判红，不看 PASS 行。"""
    tail = " [" + rule + "]"
    return [line for line in out.splitlines() if line.startswith("FAIL ") and line.endswith(tail)]


def verdict_module(rule, name="judge"):
    """夹具模块：一条带显式规则号的判决。"""
    return ("import verdict\n\n\n"
            f"def {name}(lines):\n"
            f'    return verdict.fail(lines, "fake:判红", "{rule}")\n')


def load(path):
    """按路径加载夹具模块；不进 sys.modules，避免与真模块互相污染。"""
    spec = importlib.util.spec_from_file_location("checkcov_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestCheckcov(unittest.TestCase):
    def run_main(self, table):
        buffer, saved = io.StringIO(), sys.argv
        sys.argv = ["checkcov.py", str(table)]
        try:
            with contextlib.redirect_stdout(buffer):
                code = checkcov.main()
        finally:
            sys.argv = saved
        return code, buffer.getvalue()

    def fixture(self, module_text="# 无判决\n", rule=None, test=None):
        """临时脚本目录：一个夹具模块 fake.py 加一张表；rule 为空时表里只有表头。"""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        write(root / "scripts/fake.py", module_text)
        table = root / "scripts/rules.tsv"
        row = "" if rule is None else f"{rule}\tfake.py\t{test}\n"
        write(table, HEADER + row)
        return root, table

    def test_checkcov_clean_run_passes(self):
        """夹具里全部判决已登记：降级探针测出、无未登记判决，exit 0。"""
        _, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        code, out = self.run_main(table)
        self.assertEqual(code, 0, out)
        self.assertIn(f"PASS {FIXTURE_RULE} 降级被测出 [checkcov:降级未被测出]", out)

    def test_checkcov_recovers_after_registration(self):
        """从表里删掉该行判红，登记回去恢复 exit 0。"""
        _, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        write(table, HEADER)
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:判决未登记")), 1, out)
        write(table, HEADER + f"{FIXTURE_RULE}\tfake.py\t{FIXTURE_NEGATIVE}\n")
        code, out = self.run_main(table)
        self.assertEqual(code, 0, out)

    def test_checkcov_fixture_rule_is_killed(self):
        """夹具规则的负例：该判决被降级放行时必须判红，正锚与恢复用例据此才有探针。"""
        root, _ = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        lines = []
        self.assertEqual(load(root / "scripts/fake.py").judge(lines), 1, lines)

    def test_checkcov_kills_degraded_rule(self):
        """登记的负例降级后仍然通过：判「降级未被测出」红。"""
        root, table = self.fixture(verdict_module("fake:恒过之规"), "fake:恒过之规",
                                   TABLE + ".test_checkcov_always_passes")
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:降级未被测出")), 1, out)
        self.assertIn("fake:恒过之规 降级未被测出", out)

    def test_checkcov_flags_unregistered_rule(self):
        """表里列过的模块里另有一条未登记的判决：判「判决未登记」红并点名规则号。"""
        module = verdict_module(FIXTURE_RULE) + (
            "\n\ndef extra(lines):\n"
            '    return verdict.fail(lines, "fake:另判", "fake:表外之规")\n')
        _, table = self.fixture(module, FIXTURE_RULE, FIXTURE_NEGATIVE)
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:判决未登记")), 1, out)
        self.assertIn("fake.py:fake:表外之规", out)

    def test_checkcov_flags_ruleless_verdict(self):
        """不带规则号的判决无法登记：按行号判「判决未登记」红。"""
        module = verdict_module(FIXTURE_RULE) + (
            "\n\ndef bare(lines):\n"
            '    return verdict.fail(lines, f"fake:无号 {lines}")\n')
        _, table = self.fixture(module, FIXTURE_RULE, FIXTURE_NEGATIVE)
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:判决未登记")), 1, out)
        self.assertIn("fake.py:", out)
        self.assertIn("判决无规则号", out)

    def test_checkcov_scans_every_verdict_module(self):
        """扫描边界是表所在目录，不是表里出现过的模块；不引用出口的模块不判。"""
        root, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        write(root / "scripts/unlisted.py", verdict_module("旁证:未登记之规"))
        write(root / "scripts/quiet.py",
              'def fail(lines, msg):\n    lines.append("FAIL " + msg)\n    return 1\n')
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:判决未登记")), 1, out)
        self.assertIn("unlisted.py:旁证:未登记之规", out)
        self.assertNotIn("quiet.py", out)

    def test_checkcov_flags_bad_usage(self):
        """用法错误 exit 2：缺参数与表头不合都点名用法规则号。"""
        buffer, saved = io.StringIO(), sys.argv
        sys.argv = ["checkcov.py"]
        try:
            with contextlib.redirect_stdout(buffer):
                code = checkcov.main()
        finally:
            sys.argv = saved
        self.assertEqual(code, 2, buffer.getvalue())
        self.assertEqual(len(fail_lines(buffer.getvalue(), "checkcov:用法")), 1, buffer.getvalue())
        _, table = self.fixture()
        write(table, "rule_id\tmodule\n")
        code, out = self.run_main(table)
        self.assertEqual(code, 2, out)
        self.assertEqual(len(fail_lines(out, "checkcov:用法")), 1, out)

    def test_checkcov_flags_missing_module(self):
        """表列的模块不在表所在目录：判「模块源文件缺失」红。"""
        root, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        (root / "scripts/fake.py").unlink()
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:模块源文件缺失")), 1, out)

    def test_checkcov_flags_duplicate_rule(self):
        """同一规则号登记两次：判「规则号重复」红。"""
        _, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        write(table, HEADER + f"{FIXTURE_RULE}\tfake.py\t{FIXTURE_NEGATIVE}\n" * 2)
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:规则号重复")), 1, out)

    def test_checkcov_flags_missing_negative_file(self):
        """负例所在的测试文件不存在：判「负例文件缺失」红。"""
        _, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                "tests.test_checkcov_absent.TestAbsent.test_checkcov_absent")
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:负例文件缺失")), 1, out)

    def test_checkcov_flags_undeclared_negative(self):
        """测试文件在场但没有该用例：判「负例未声明」红。"""
        _, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                TABLE + ".test_checkcov_absent")
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:负例未声明")), 1, out)

    def test_checkcov_flags_unparsable_module(self):
        """目录里有不可解析的模块，无从判断是否引用出口：判「模块不可解析」红。"""
        root, table = self.fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE, FIXTURE_NEGATIVE)
        write(root / "scripts/broken.py", "import verdict\n\ndef judge(lines)\n    return 1\n")
        code, out = self.run_main(table)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(fail_lines(out, "checkcov:模块不可解析")), 1, out)

    def test_checkcov_always_passes(self):
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
