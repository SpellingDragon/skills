"""契约常数闭合的回归测试：定义点唯一，字面值不得溢出定义点。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import constants  # noqa: E402


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestConstants(unittest.TestCase):
    def run_cli(self, change):
        saved = sys.argv
        sys.argv = ["constants.py", str(change)]
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = constants.main()
        finally:
            sys.argv = saved
        return code, out.getvalue()

    def test_constants_accepts_single_definition(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md",
                  "# 设计\n\n- [K1] 上限 ≔ 30\n- 取值见 [K1]，此处只按标签引用\n")
            # 端到端用例直接调用入口：closure 要求用例体字面引用 entry_symbol
            saved, out = sys.argv, io.StringIO()
            sys.argv = ["constants.py", str(change)]
            try:
                with contextlib.redirect_stdout(out):
                    code = constants.main()
            finally:
                sys.argv = saved
            self.assertEqual(code, 0, "一处定义、他处只按标签引用被误拦：\n" + out.getvalue())
            self.assertIn("PASS constants:[K1]", out.getvalue())

    def test_constants_rejects_duplicate_definition(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md", "- [K1] 上限 ≔ 30\n")
            write(change / "specs/gates/spec.md", "- [K1] 上限 ≔ 30\n")
            code, out = self.run_cli(change)
            self.assertNotEqual(code, 0, "两个定义点未判红：\n" + out)
            self.assertIn("FAIL constants:[K1] 重复定义", out)

    def test_constants_rejects_literal_outside_definition(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md", "- [K1] 上限 ≔ 30\n")
            write(change / "tasks.md", "- 实现：轮询间隔写成 30 秒\n")
            code, out = self.run_cli(change)
            self.assertNotEqual(code, 0, "字面值在定义点以外出现未判红：\n" + out)
            self.assertIn("FAIL constants:[K1] 字面值在定义点以外出现", out)

    def test_constants_rejects_undefined_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "tasks.md", "- 实现见 [K3]\n")
            code, out = self.run_cli(change)
            self.assertNotEqual(code, 0, "只有引用没有定义未判红：\n" + out)
            self.assertIn("FAIL constants:[K3] 未定义引用", out)

    def test_constants_ignores_value_embedded_in_longer_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md", "- [K1] 超时 ≔ 30s\n")
            write(change / "tasks.md", "- 默认等待 130s 后重试\n")
            code, out = self.run_cli(change)
            self.assertEqual(code, 0, "值嵌在更长的 token 里被误拦：\n" + out)

    def test_constants_accepts_after_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md", "- [K1] 上限 ≔ 30\n")
            spec = change / "specs/gates/spec.md"
            write(spec, "- [K1] 上限 ≔ 30\n")
            before, out = self.run_cli(change)
            self.assertNotEqual(before, 0, "去重前未判红：\n" + out)
            write(spec, "- 上限见 [K1]\n")
            after, out = self.run_cli(change)
            self.assertEqual(after, 0, "删掉多余定义后未恢复通过：\n" + out)


if __name__ == "__main__":
    unittest.main()
