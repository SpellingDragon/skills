"""存量补锚脚本的用例：脚本自身七条（夹具临时目录，不依赖任何外部检出）。"""
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import anchors  # noqa: E402
import leaf  # noqa: E402

COMMAND = "python3 -m unittest tests.test_x.TestX.test_ok tests.test_x.TestX.test_bad -v"
MARKS = "（正锚：test_ok）；负锚：test_bad；消费者锚：src/app.py#handler"
CLOSURE_HEAD = "leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\n"
CONSUMER_HEAD = "leaf_id\tconsumer\tevidence\n"
ANCHOR_HEAD = "leaf_id\te2e_anchor\tfailure_anchor\tevidence\n"


def _load():
    spec = importlib.util.spec_from_file_location("backfill", str(SCRIPTS / "backfill-anchors.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backfill = _load()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@contextlib.contextmanager
def argv_of(*args):
    """把 sys.argv 指到脚本入口并收走 stdout；用例体据此直接调 backfill.main()。"""
    buffer, saved = io.StringIO(), sys.argv
    sys.argv = ["backfill-anchors.py", *args]
    try:
        with contextlib.redirect_stdout(buffer):
            yield buffer
    finally:
        sys.argv = saved


@contextlib.contextmanager
def backup_at(path):
    """备份目录指到临时目录：用例不写真实变更域的 acceptance。"""
    saved = os.environ.get("BACKFILL_BACKUP_DIR")
    os.environ["BACKFILL_BACKUP_DIR"] = str(path)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop("BACKFILL_BACKUP_DIR", None)
        else:
            os.environ["BACKFILL_BACKUP_DIR"] = saved


def fixture(root, leaf_rows, closure_rows, consumer_rows):
    """夹具域 <root>/openspec/changes/t/changes/01-demo；消费者锚落点 src/app.py。"""
    domain = root / "openspec/changes/t/changes/01-demo"
    write(domain / "tasks.md", "".join(leaf_rows))
    write(domain / "acceptance/closure.tsv", CLOSURE_HEAD + "".join(closure_rows))
    write(root / "src/app.py", "def handler():\n    return 0\n")
    consumers = root / "consumers.tsv"
    write(consumers, CONSUMER_HEAD + "".join(consumer_rows))
    return domain, consumers


class TestBackfill(unittest.TestCase):
    @staticmethod
    def _anchors(where):
        """对夹具域跑 anchors.py domain（子进程），验证补齐后的逐叶锚。"""
        proc = subprocess.run([sys.executable, str(SCRIPTS / "anchors.py"), "domain", str(where)],
                              capture_output=True, text=True)
        return proc.returncode, proc.stdout + proc.stderr

    def test_backfill_fills_missing_anchors(self):
        # 两条存量叶行缺三锚：闭包账给正负锚，输入表给消费者锚，一次补齐
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.{index} 写 X{index} —— 验证：{COMMAND}\n" for index in (1, 2)]
            domain, consumers = fixture(
                root, rows,
                ["1.1\tsrc/app.py\thandler\ttest_ok\ttest_bad\n",
                 "1.2\tsrc/app.py\thandler\ttest_ok\ttest_bad\n"],
                ["1.1\tsrc/app.py#handler\t依据\n", "1.2\tsrc/app.py#handler\t依据\n"])
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers), "--write") as out:
                code = backfill.main()
            self.assertEqual(code, 0, out.getvalue())
            self.assertEqual((domain / "tasks.md").read_text(encoding="utf-8"),
                             "".join(row.rstrip("\n") + MARKS + "\n" for row in rows),
                             "验证命令或其余文字被改动")
            code, judged = self._anchors(domain)
            self.assertEqual(code, 0, judged)
            self.assertNotIn("FAIL", judged)

    def test_backfill_leaves_complete_rows_untouched(self):
        # 三种锚已齐的叶行：带 --write 跑也一字不动
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.1 写 X —— 验证：{COMMAND}{MARKS}\n"]
            domain, consumers = fixture(
                root, rows,
                ["1.1\tsrc/app.py\thandler\ttest_ok\ttest_bad\n"],
                ["1.1\tsrc/app.py#handler\t依据\n"])
            before = (domain / "tasks.md").read_bytes()
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers), "--write") as out:
                code = backfill.main()
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("锚齐", out.getvalue())
            self.assertEqual((domain / "tasks.md").read_bytes(), before)

    def test_backfill_never_writes_consumer_outside_table(self):
        # 1.2 不在输入表：不写消费者锚，点名并判红；其余锚照补
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.{index} 写 X{index} —— 验证：{COMMAND}\n" for index in (1, 2)]
            domain, consumers = fixture(
                root, rows,
                ["1.1\tsrc/app.py\thandler\ttest_ok\ttest_bad\n",
                 "1.2\tsrc/app.py\thandler\ttest_ok\ttest_bad\n"],
                ["1.1\tsrc/app.py#handler\t依据\n"])
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers), "--write") as out:
                code = backfill.main()
            text = out.getvalue()
            self.assertEqual(code, 1, text)
            self.assertIn("backfill:1.2 取不到消费者锚", text)
            lines = (domain / "tasks.md").read_text(encoding="utf-8").splitlines()
            first = next(line for line in lines if line.startswith("- [ ] 1.1 "))
            second = next(line for line in lines if line.startswith("- [ ] 1.2 "))
            self.assertIn("；消费者锚：src/app.py#handler", first)
            self.assertNotIn("消费者锚", second, "表外的叶被写了消费者锚")
            self.assertIn("（正锚：test_ok）；负锚：test_bad", second)

    def test_backfill_flags_unresolved_consumer(self):
        # 不带 --write：只报告、不改文件，点名取不到消费者锚的叶
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.1 写 X —— 验证：{COMMAND}\n"]
            domain, consumers = fixture(
                root, rows,
                ["1.1\tsrc/app.py\thandler\ttest_ok\ttest_bad\n"], [])
            before = (domain / "tasks.md").read_bytes()
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers)) as out:
                code = backfill.main()
            text = out.getvalue()
            self.assertEqual(code, 1, text)
            self.assertIn("backfill:1.1 取不到消费者锚", text)
            self.assertIn("将补", text)
            self.assertEqual((domain / "tasks.md").read_bytes(), before)

    def test_backfill_takes_outside_closure_anchors_from_table(self):
        # 闭包账外的叶：正负锚取自补锚输入表，三锚一次补齐并变绿
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.1 写 X —— 验证：{COMMAND}\n"]
            domain, consumers = fixture(root, rows, [], ["1.1\tsrc/app.py#handler\t依据\n"])
            anchors = root / "anchors.tsv"
            write(anchors, ANCHOR_HEAD + "1.1\ttest_ok\ttest_bad\t命令点名两测试\n")
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers),
                            "--anchors", str(anchors), "--write") as out:
                code = backfill.main()
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn(MARKS, (domain / "tasks.md").read_text(encoding="utf-8"))
            code, judged = self._anchors(domain)
            self.assertEqual(code, 0, judged)

    def test_backfill_flags_leaf_missing_from_both_tables(self):
        # 闭包账与补锚输入表都没有该叶：点名推不出正负锚，文件不动
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.1 写 X —— 验证：{COMMAND}\n"]
            domain, consumers = fixture(root, rows, [], ["1.1\tsrc/app.py#handler\t依据\n"])
            anchors = root / "anchors.tsv"
            write(anchors, ANCHOR_HEAD)
            before = (domain / "tasks.md").read_bytes()
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers),
                            "--anchors", str(anchors), "--write") as out:
                code = backfill.main()
            text = out.getvalue()
            self.assertEqual(code, 1, text)
            self.assertIn("backfill:1.1 推不出正负锚", text)
            self.assertEqual((domain / "tasks.md").read_bytes(), before)

    def test_backfill_rejects_malformed_anchor_table(self):
        # 补锚表列不合：用法错误 exit 2，不读也不写
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [f"- [ ] 1.1 写 X —— 验证：{COMMAND}\n"]
            domain, consumers = fixture(root, rows, [], ["1.1\tsrc/app.py#handler\t依据\n"])
            anchors = root / "anchors.tsv"
            write(anchors, "leaf_id\tbad\n")
            with backup_at(root / "backup"), \
                    argv_of(str(domain), "--consumers", str(consumers),
                            "--anchors", str(anchors)) as out:
                code = backfill.main()
            self.assertEqual(code, 2, out.getvalue())
            self.assertIn("补锚表不合", out.getvalue())


if __name__ == "__main__":
    unittest.main()
