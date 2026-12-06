"""逐叶锚判定的回归测试：直接调用 anchors.main()，不经 subprocess。"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import anchors  # noqa: E402

COMMAND = ("python3 -m unittest tests.test_x.TestX.test_ok tests.test_x.TestX.test_bad"
           " tests.test_x.TestX.test_worse -v")
MARKS = "（正锚：test_ok）；负锚：test_bad、test_worse；消费者锚：src/app.py#handler"
CROSS_COMMAND = "python3 -m unittest tests.test_ok tests.test_bad -v"
CROSS_MARKS = "（正锚：test_ok）；负锚：test_bad；消费者锚：crates/x/src/a.rs#symbol"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def leaf(marks, command=COMMAND, number="1.1", mark="验证："):
    """一条叶行：验证标记 + 命令 + 锚注记。"""
    return f"- [ ] {number} 写 X —— {mark}{command}{marks}\n"


def run(*argv):
    """以给定参数直接调 main()，返回 (退出码, 输出)。"""
    buffer = io.StringIO()
    saved = sys.argv
    sys.argv = ["anchors.py", *argv]
    try:
        with contextlib.redirect_stdout(buffer):
            code = anchors.main()
    finally:
        sys.argv = saved
    return code, buffer.getvalue()


def domain_of(root):
    """夹具域目录 <临时根>/openspec/changes/<域名>；仓库根为临时根，生产文件在根下。"""
    domain = root / "openspec" / "changes" / "01-demo"
    domain.mkdir(parents=True, exist_ok=True)
    write(root / "src/app.py", "def handler():\n    return 1\n")
    return domain


def cross_root_fixture(repo, extra):
    """跨根夹具：域 repo/openspec/changes/t/changes/01-demo，消费者锚的生产文件只在扩展根 extra 下。"""
    domain = repo / "openspec" / "changes" / "t" / "changes" / "01-demo"
    domain.mkdir(parents=True, exist_ok=True)
    write(domain / "tasks.md", leaf(CROSS_MARKS, command=CROSS_COMMAND))
    write(extra / "crates/x/src/a.rs", "pub fn symbol() -> u8 {\n    1\n}\n")
    return domain


def extra_roots_env(value):
    """设（None 为清除）CLOSURE_EXTRA_ROOTS 并返回还原闭包，交给 addCleanup。"""
    saved = os.environ.get("CLOSURE_EXTRA_ROOTS")

    def restore():
        if saved is None:
            os.environ.pop("CLOSURE_EXTRA_ROOTS", None)
        else:
            os.environ["CLOSURE_EXTRA_ROOTS"] = saved

    if value is None:
        os.environ.pop("CLOSURE_EXTRA_ROOTS", None)
    else:
        os.environ["CLOSURE_EXTRA_ROOTS"] = str(value)
    return restore


class TestAnchors(unittest.TestCase):
    def test_anchors_accepts_complete_leaf(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = domain_of(Path(tmp))
            write(domain / "tasks.md", leaf(MARKS))
            out, saved = io.StringIO(), sys.argv
            sys.argv = ["anchors.py", "domain", str(domain)]
            try:
                # closure 的 e2e 判据要求用例体字面引用入口符号，故此处不经 run() 包装
                with contextlib.redirect_stdout(out):
                    code = anchors.main()
            finally:
                sys.argv = saved
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("anchors:1.1 锚齐", out.getvalue())

    def test_anchors_rejects_idle_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = domain_of(Path(tmp))
            marks = "（正锚：test_ok）；负锚：test_bad；消费者锚：src/app.py#handler"
            write(domain / "tasks.md", leaf(marks, command="echo test_ok test_bad"))
            out, saved = io.StringIO(), sys.argv
            sys.argv = ["anchors.py", "domain", str(domain)]
            try:
                with contextlib.redirect_stdout(out):
                    code = anchors.main()
            finally:
                sys.argv = saved
            self.assertNotEqual(code, 0, out.getvalue())
            self.assertIn("空转", out.getvalue())

    def test_anchors_accepts_command_with_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = domain_of(Path(tmp))
            marks = "（正锚：test_ok）；负锚：test_bad；消费者锚：src/app.py#handler"
            runner_command = "python3 -m unittest tests.test_ok tests.test_bad -v"
            write(domain / "tasks.md", leaf(marks, command=runner_command))
            out, saved = io.StringIO(), sys.argv
            sys.argv = ["anchors.py", "domain", str(domain)]
            try:
                with contextlib.redirect_stdout(out):
                    code = anchors.main()
            finally:
                sys.argv = saved
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("锚齐", out.getvalue())

    def test_anchors_accepts_classified_non_test_leaf(self):
        # 标「验证（非测试）：」的叶行与 leaf 同认分类：不判空转，其余判据照旧
        with tempfile.TemporaryDirectory() as tmp:
            domain = domain_of(Path(tmp))
            marks = "（正锚：test_ok）；负锚：test_bad；消费者锚：src/app.py#handler"
            write(domain / "tasks.md", leaf(marks, command="echo test_ok test_bad", mark="验证（非测试）："))
            code, out = run("domain", str(domain))
            self.assertEqual(code, 0, out)
            self.assertIn("锚齐", out)
            self.assertNotIn("空转", out)

    def test_anchors_rejects_token_only_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = domain_of(root)
            write(domain / "tasks.md", leaf("") + MARKS + "\n")
            code, out = run("domain", str(domain))
            self.assertNotEqual(code, 0, out)
            self.assertIn("正锚缺失", out)
            self.assertIn("消费者锚缺失", out)

    def test_anchors_rejects_empty_verification_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = domain_of(root)
            write(domain / "tasks.md", leaf(MARKS, command=""))
            code, out = run("domain", str(domain))
            self.assertNotEqual(code, 0, out)
            self.assertIn("验证命令为空", out)

    def test_anchors_rejects_leaf_row_in_top_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "tasks.md",
                  "- [ ] 01 域 changes/01-demo/ 一叶 —— 验证：bash scripts/validate.sh sub x\n"
                  "- [ ] 02.1 混入 —— 验证：bash scripts/validate.sh sub y\n")
            code, out = run("top", str(change))
            self.assertNotEqual(code, 0, out)
            self.assertIn("anchors:02.1 一级 tasks 混入叶形行", out)
            write(change / "tasks.md", "- [ ] 01 域 changes/01-demo/ 一叶 —— 验证：bash x\n")
            code, out = run("top", str(change))
            self.assertEqual(code, 0, out)
            self.assertIn("无叶行", out)

    def test_anchors_top_ignores_rows_referencing_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "tasks.md",
                  "- [ ] 1.1 changes/01-demo/ 某域的引用行 —— 验证：bash validate.sh sub changes/01-demo\n")
            out, saved = io.StringIO(), sys.argv
            sys.argv = ["anchors.py", "top", str(change)]
            try:
                with contextlib.redirect_stdout(out):
                    code = anchors.main()
            finally:
                sys.argv = saved
            self.assertEqual(code, 0, out.getvalue())

    def test_anchors_rejects_unresolved_consumer_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = domain_of(root)
            absent = "（正锚：test_ok）；负锚：test_bad、test_worse；消费者锚：src/missing.py#handler"
            write(domain / "tasks.md", leaf(absent))
            code, out = run("domain", str(domain))
            self.assertNotEqual(code, 0, out)
            self.assertIn("路径不存在", out)
            write(root / "src/app.py", "def other():\n    return 1\n")
            write(domain / "tasks.md", leaf(MARKS))
            code, out = run("domain", str(domain))
            self.assertNotEqual(code, 0, out)
            self.assertIn("记号不在文件", out)

    def test_anchors_rejects_partial_negative_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = domain_of(root)
            short = "python3 -m unittest tests.test_x.TestX.test_ok tests.test_x.TestX.test_bad -v"
            write(domain / "tasks.md", leaf(MARKS, command=short))
            code, out = run("domain", str(domain))
            self.assertNotEqual(code, 0, out)
            self.assertIn("test_worse 不在验证命令", out)

    def test_anchors_rejects_consumer_anchor_in_test_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = domain_of(root)
            write(root / "tests/test_app.py", "handler = 1\n")
            marks = "（正锚：test_ok）；负锚：test_bad、test_worse；消费者锚：tests/test_app.py#handler"
            write(domain / "tasks.md", leaf(marks))
            code, out = run("domain", str(domain))
            self.assertNotEqual(code, 0, out)
            self.assertIn("指向测试文件", out)

    def test_anchors_accepts_after_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = domain_of(Path(tmp))
            write(domain / "tasks.md", leaf(""))
            broken, _ = run("domain", str(domain))
            self.assertNotEqual(broken, 0)
            write(domain / "tasks.md", leaf(MARKS))
            fixed, out = run("domain", str(domain))
            self.assertEqual(fixed, 0, out)
            self.assertIn("锚齐", out)

    def test_consumer_resolves_through_extra_roots(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            domain = cross_root_fixture(Path(tmp), Path(outside))
            self.addCleanup(extra_roots_env(outside))
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["anchors.py", "domain", str(domain)]):
                with contextlib.redirect_stdout(out):
                    code = anchors.main()
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("锚齐", out.getvalue())

    def test_consumer_rejects_without_extra_roots(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            domain = cross_root_fixture(Path(tmp), Path(outside))
            self.addCleanup(extra_roots_env(None))
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["anchors.py", "domain", str(domain)]):
                with contextlib.redirect_stdout(out):
                    code = anchors.main()
            self.assertEqual(code, 1, out.getvalue())
            self.assertIn("路径不存在", out.getvalue())
            self.assertIn("（尝试 1 个根）", out.getvalue())

    def test_consumer_extra_root_recovers_after_env_set(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            domain = cross_root_fixture(Path(tmp), Path(outside))
            self.addCleanup(extra_roots_env(None))
            argv = ["anchors.py", "domain", str(domain)]
            out = io.StringIO()
            with mock.patch.object(sys, "argv", argv):
                with contextlib.redirect_stdout(out):
                    before = anchors.main()
            self.assertEqual(before, 1, out.getvalue())
            self.addCleanup(extra_roots_env(outside))
            out = io.StringIO()
            with mock.patch.object(sys, "argv", argv):
                with contextlib.redirect_stdout(out):
                    after = anchors.main()
            self.assertEqual(after, 0, out.getvalue())
            self.assertIn("锚齐", out.getvalue())


if __name__ == "__main__":
    unittest.main()
