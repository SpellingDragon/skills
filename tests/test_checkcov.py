"""checkcov 元门的回归测试：正锚 clean run，两支拒绝各一负锚（降级被测出、判决未登记）。"""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import checkcov  # noqa: E402

ROGUE = '''import verdict


def judge(lines):
    return verdict.fail(lines, f"checkcov:{lines} 未登记之规")
'''


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestCheckcov(unittest.TestCase):
    def run_main(self, table):
        buffer = io.StringIO()
        saved = sys.argv
        sys.argv = ["checkcov.py", str(table)]
        try:
            with contextlib.redirect_stdout(buffer):
                code = checkcov.main()
        finally:
            sys.argv = saved
        return code, buffer.getvalue()

    def fixture(self, module_text, rule, test):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        write(root / "scripts/fake.py", module_text)
        table = root / "scripts/rules.tsv"
        write(table, "rule_id\tmodule\tnegative_test\n"
                     f"{rule}\tfake.py\t{test}\n")
        return table

    def test_checkcov_clean_run_passes(self):
        buffer, saved = io.StringIO(), sys.argv
        sys.argv = ["checkcov.py", str(SCRIPTS / "rules.tsv")]
        try:
            with contextlib.redirect_stdout(buffer):
                code = checkcov.main()
        finally:
            sys.argv = saved
        self.assertEqual(code, 0, buffer.getvalue())

    def test_checkcov_kills_degraded_rule(self):
        table = self.fixture("# 无判决\n", "降级未被测出",
                             "tests.test_checkcov.TestCheckcov.test_checkcov_always_passes")
        code, out = self.run_main(table)
        self.assertNotEqual(code, 0, out)
        self.assertIn("降级未被测出", out)

    def test_checkcov_flags_unregistered_rule(self):
        table = self.fixture(ROGUE, "降级未被测出",
                             "tests.test_checkcov.TestCheckcov.test_checkcov_kills_degraded_rule")
        code, out = self.run_main(table)
        self.assertNotEqual(code, 0, out)
        self.assertIn("判决未登记", out)

    def test_checkcov_always_passes(self):
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
