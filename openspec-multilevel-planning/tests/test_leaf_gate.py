"""叶完成门：测试类叶行经运行器判定，非测试分类叶行照跑按退出码判（completion-gate-hardening 01.1）。

负例一律断言「以 FAIL 开头且行尾带该规则号」的判决行：降级只把 FAIL 改写成 PASS，
按行尾规则号取行才能把「被降级」与「另有红项」分开，也不靠消息正文的偶然子串。
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import leaf  # noqa: E402

HEAD = "time\tdomain\tleaf\tcwd\tcommand\texit\tsummary\ttree\n"
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
PASSING = ("import unittest\n\n\nclass TestSample(unittest.TestCase):\n"
           "    def test_ok(self):\n        self.assertTrue(True)\n")
FAILING = ("import unittest\n\n\nclass TestSample(unittest.TestCase):\n"
           "    def test_ok(self):\n        self.assertTrue(False)\n")
# 动态生成的用例在测试文件的 AST 里没有声明：事件非空、用例未声明
DYNAMIC = (PASSING + "\n\nTestGenerated = type(\"TestGenerated\", (unittest.TestCase,), "
           "{\"test_gen\": lambda self: None})\n")
RUN_OK = "python3 -m unittest tests.test_sample.TestSample.test_ok -v"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(*argv):
    """直接调 leaf.main()，返回 (退出码, 输出)。"""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), mock.patch.object(sys, "argv", ["leaf.py", *argv]):
        code = leaf.main()
    return code, buffer.getvalue()


def fail_lines(out, rule):
    """行尾带该规则号的全部 FAIL 行；降级只改前缀，取行即分辨降级与另有红项。"""
    tail = " [" + rule + "]"
    return [line for line in out.splitlines() if line.startswith("FAIL ") and line.endswith(tail)]


def domain_of(tmp, tasks):
    """临时变更下的一个域：返回 (变更目录, 域目录)；台账尚未写下。"""
    change = Path(tmp) / "openspec/changes/t"
    domain = change / "changes/01-dom"
    write(domain / "tasks.md", tasks)
    return change, domain


def ledger_rows(path):
    if not path.is_file():
        return []
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("time\t")]


def ledger_row(cwd, exit_code=0, tree="stale-tree"):
    cells = ["2026-01-01T00:00:00", "01-dom", "1.1", str(cwd), RUN_OK, str(exit_code), "OK", tree]
    return "\t".join(cells) + "\n"


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, env=dict(os.environ, **GIT_ENV),
                          capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@e.c", "commit", "-q", "-m", message)


def head_tree(repo):
    """按口径定义独立取期望值：HEAD 的树对象号。不调被测的 leaf.tree_hash，避免自证。"""
    return git(repo, "rev-parse", "HEAD^{tree}")


class TestLeafGate(unittest.TestCase):
    # ── 叶行语法：两种标记互不误匹配 ────────────────────────────────────────
    def test_leaf_command_of_tells_the_two_marks_apart(self):
        test_row = " 写 X —— 验证：python3 -m unittest tests.test_a -v（正锚：test_a）"
        non_test_row = " 写 X —— 验证（非测试）：test -f ok（正锚：test_a）"
        self.assertEqual(leaf.command_of(test_row), "python3 -m unittest tests.test_a -v")
        self.assertEqual(leaf.command_of(non_test_row), "test -f ok")
        self.assertFalse(leaf.is_non_test(test_row))
        self.assertTrue(leaf.is_non_test(non_test_row))
        self.assertEqual(leaf.command_of(" 写 X —— 没有验证标记"), "")

    # ── 完成门：直译锚 L1/L2 ────────────────────────────────────────────────
    def test_leaf_done_rejects_non_test_command_without_marker(self):
        # 合成命令：unittest 无真事件、; true 掩掉退出码——未标非测试不得成为完成凭据
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证：python3 -m unittest nope -v; true\n")
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), "被拒的叶不得勾选")
            passing = [row for row in ledger_rows(change / "acceptance/ledger.tsv")
                       if row[2:3] == ["1.1"] and row[5:6] == ["0"]]
            self.assertFalse(passing, "被拒的叶留下了 exit 0 凭据：\n" + out)

    def test_leaf_done_accepts_marked_non_test_command(self):
        # 显式分类的非测试叶行：照跑、按退出码判、台账记分类
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证（非测试）：test -f ok\n")
            write(Path(tmp) / "ok", "")
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertEqual(code, 0, out)
            self.assertIn("- [x]", (domain / "tasks.md").read_text(encoding="utf-8"), out)
            rows = ledger_rows(change / "acceptance/ledger.tsv")
            self.assertEqual([row[5] for row in rows], ["0"], out)
            self.assertTrue(rows[-1][6].startswith("[非测试]"), "台账未记分类：\n" + out)

    def test_leaf_done_rejects_marked_non_test_command_that_fails(self):
        # 分类只管「不要求运行器事件」，不豁免退出码
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证（非测试）：test -f absent\n")
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    # ── 四条判红规则的击杀负例 ─────────────────────────────────────────────
    def test_leaf_done_rejects_idle_runner_command(self):
        # 有运行器段而零具名事件：空转不是验证（命令退出码 5 也不例外）
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证：python3 -m unittest tests.test_empty -v\n")
            write(Path(tmp) / "tests/__init__.py", "")
            write(Path(tmp) / "tests/test_empty.py", "import unittest\n")
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertEqual(len(fail_lines(out, "leaf:空转")), 1, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    def test_leaf_done_rejects_marked_test_runner_command(self):
        # 分类自封：非测试标记不得把测试运行器命令洗成自由通道
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证（非测试）："
                                       "python3 -m unittest tests.test_sample -v; true\n")
            write(Path(tmp) / "tests/__init__.py", "")
            write(Path(tmp) / "tests/test_sample.py", PASSING)
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertEqual(len(fail_lines(out, "leaf:分类冲突")), 1, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    def test_leaf_done_rejects_unjudgeable_command(self):
        # 命令语法不可切段：无从排除运行器段，也不得按 shell 直跑放行
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证：python3 -m unittest nope -v $(date)\n")
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertEqual(len(fail_lines(out, "leaf:判定不可核")), 1, out)

    def test_leaf_done_rejects_undeclared_case(self):
        # 事件非空但用例在测试文件里没有声明：动态生成的用例不得充当验证
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, "- [ ] 1.1 写 X —— 验证：python3 -m unittest tests.test_dynamic -v\n")
            write(Path(tmp) / "tests/__init__.py", "")
            write(Path(tmp) / "tests/test_dynamic.py", DYNAMIC)
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertEqual(len(fail_lines(out, "leaf:用例未声明")), 1, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    def test_leaf_done_rejects_failed_runner_command(self):
        # 事件非空、用例已声明、退出码非 0：验证未过
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, f"- [ ] 1.1 写 X —— 验证：{RUN_OK}\n")
            write(Path(tmp) / "tests/__init__.py", "")
            write(Path(tmp) / "tests/test_sample.py", FAILING)
            code, out = run("done", str(domain), "1.1", "--cwd", tmp)
            self.assertNotEqual(code, 0, out)
            self.assertEqual(len(fail_lines(out, "leaf:验证未过")), 1, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    # ── 守卫：同一判定复跑已勾叶 ───────────────────────────────────────────
    def test_leaf_guard_rechecks_with_runner(self):
        # 凭据哈希过期：运行器在新树下判红则守卫判红，换回通过命令/树则续凭据
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            domain = repo / "openspec/changes/t/changes/01-dom"
            write(domain / "tasks.md", f"- [x] 1.1 写 X —— 验证：{RUN_OK}\n")
            write(repo / "tests/__init__.py", "")
            write(repo / "tests/test_sample.py", PASSING)
            git(repo, "init", "-q")
            commit(repo, "v1")
            stale = head_tree(repo)
            ledger = repo / "openspec/changes/t/acceptance/ledger.tsv"
            write(ledger, HEAD + ledger_row(repo, tree=stale))
            write(repo / "notes.txt", "v2\n")
            commit(repo, "v2")
            current = head_tree(repo)
            self.assertNotEqual(stale, current, "夹具未能让树前进：v2 与 v1 同哈希")
            code, out = run("guard", str(domain))
            self.assertEqual(code, 0, "运行器在当前的过通过树上被判红：\n" + out)
            renewed = ledger_rows(ledger)[-1]
            self.assertEqual(renewed[7], current, "新凭据的 tree 列不是当前树哈希：\n" + out)
            self.assertEqual(renewed[5], "0", "新凭据的 exit 列不是 0：\n" + out)
            write(repo / "tests/test_sample.py", FAILING)
            commit(repo, "v3")
            code, out = run("guard", str(domain))
            self.assertEqual(code, 1, "运行器判红而守卫仍放行：\n" + out)
            self.assertEqual(len(fail_lines(out, "leaf:复跑未过")), 1, out)

    def test_leaf_guard_renews_classified_non_test_leaf(self):
        # 非测试分类在守卫路径同样成立：按退出码续凭据，且凭据记分类
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            domain = repo / "openspec/changes/t/changes/01-dom"
            write(domain / "tasks.md", "- [x] 1.1 写 X —— 验证（非测试）：test -f ok\n")
            write(repo / "ok", "")
            git(repo, "init", "-q")
            commit(repo, "v1")
            stale = head_tree(repo)
            ledger = repo / "openspec/changes/t/acceptance/ledger.tsv"
            write(ledger, HEAD + ledger_row(repo, tree=stale))
            write(repo / "notes.txt", "v2\n")
            commit(repo, "v2")
            code, out = run("guard", str(domain))
            self.assertEqual(code, 0, out)
            renewed = ledger_rows(ledger)[-1]
            self.assertEqual(renewed[5], "0", out)
            self.assertTrue(renewed[6].startswith("[非测试]"), "守卫续的凭据未记分类：\n" + out)


if __name__ == "__main__":
    unittest.main()
