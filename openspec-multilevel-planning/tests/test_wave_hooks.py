"""leaf done/status 的并发提示（wave-guidance 02.1）：成功后按 wave 摘要给 HINT，全完静默，解析失败仅 WARN。

夹具一律用「验证（非测试）：true」：本文件判的是提示行的出现与缺席，完成门本身由
tests/test_leaf_gate.py 判，此处不让两件事互相牵扯。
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
- [ ] 1.2 写 b ⇥ 1.1 —— 验证（非测试）：true
"""

BAD_DESIGN = DESIGN.replace("| 01-x | 测试域 | 无 |", "| 01-x | 测试域 | 见前文 |")

FAILING_LEAVES = """- [ ] 1.1 写 a —— 验证（非测试）：false
- [ ] 1.2 写 b ⇥ 1.1 —— 验证（非测试）：true
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fixture(tmp, design=DESIGN, leaves=LEAVES):
    change = Path(tmp) / "openspec/changes/t"
    write(change / "design.md", design)
    write(change / "changes/01-x/tasks.md", leaves)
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


def ledger_rows(change):
    path = change / "acceptance/ledger.tsv"
    if not path.is_file():
        return []
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("time\t")]


class TestWaveHooks(unittest.TestCase):
    def test_leaf_done_emits_wave_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            code, out = run_main(leaf, ["done", str(change / "changes/01-x"), "1.1"])
            self.assertEqual(code, 0, out)
            self.assertIn("HINT wave:", out, "done 成功未给并发提示：\n" + out)
            self.assertIn("就绪 1 叶", out, out)
            self.assertIn("1.2", out, "提示未列可并派集合：\n" + out)
            self.assertIn("派发前核 touch 面", out, out)
            self.assertNotIn("HINT", (change / "acceptance/ledger.tsv").read_text(encoding="utf-8"),
                             "提示行混入了台账")

    def test_leaf_done_on_complete_change_has_no_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            domain = change / "changes/01-x"
            code, out = run_main(leaf, ["done", str(domain), "1.1"])
            self.assertEqual(code, 0, out)
            code, out = run_main(leaf, ["done", str(domain), "1.2"])
            self.assertEqual(code, 0, out)
            self.assertNotIn("HINT wave:", out, "全完变更的 done 仍有提示噪声：\n" + out)
            self.assertNotIn("WARN wave:", out, out)

    def test_leaf_status_appends_wave_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            code, out = run_main(leaf, ["status", str(change)])
            self.assertEqual(code, 0, out)
            self.assertIn("WAVE:t 叶 0/2；就绪 1：[1.1]；宽度 1", out.splitlines(),
                          "status 末尾未附 WAVE 摘要行：\n" + out)

    def test_leaf_done_failure_path_has_no_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, leaves=FAILING_LEAVES)
            domain = change / "changes/01-x"
            code, out = run_main(leaf, ["done", str(domain), "1.1"])
            self.assertNotEqual(code, 0, out)
            self.assertNotIn("HINT wave:", out, "done 失败路径仍给了并发提示：\n" + out)
            self.assertNotIn("WARN wave:", out, out)
            self.assertIn("- [ ] 1.1", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    def test_leaf_done_flags_wave_degradation(self):
        """解析降级是必须修的信号：done 仍完成，但输出带规则号的 FAIL 行。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, design=BAD_DESIGN)
            domain = change / "changes/01-x"
            code, out = run_main(leaf, ["done", str(domain), "1.1"])
            self.assertEqual(code, 0, "解析降级不得改变 done 的退出码：\n" + out)
            self.assertIn("FAIL wave 解析降级：", out, "依赖不可解析未升为 FAIL：\n" + out)
            self.assertIn("[leaf:依赖不可解析]", out, out)
            self.assertIn("域依赖不可解析", out, out)
            self.assertNotIn("HINT wave:", out, out)
            self.assertIn("- [x] 1.1", (domain / "tasks.md").read_text(encoding="utf-8"), out)
            self.assertEqual([row[5] for row in ledger_rows(change)], ["0"],
                             "FAIL 行不得改动凭据：\n" + out)

    def test_leaf_status_fails_on_wave_degradation(self):
        """status 遇解析降级非零退出：调度器不可用不得被判绿。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, design=BAD_DESIGN)
            code, out = run_main(leaf, ["status", str(change)])
            self.assertNotEqual(code, 0, "解析降级时 status 仍判绿：\n" + out)
            self.assertIn("FAIL wave 解析降级：", out, out)
            self.assertIn("[leaf:依赖不可解析]", out, out)

    def test_leaf_cmd_done_is_the_completion_entry(self):
        """E2E：直接调 leaf.cmd_done() 完成一叶（closure 的 e2e 入口引用）。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp)
            code = leaf.cmd_done(change / "changes/01-x", "1.1", str(change.parent.parent))
            self.assertEqual(code, 0, "直接入口调用未完成：%s" % code)


if __name__ == "__main__":
    unittest.main()
