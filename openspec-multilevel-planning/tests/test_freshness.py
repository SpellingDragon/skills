"""叶凭据的新鲜度：树哈希与复跑（04.1）。凭据的 tree 落后于当前树时守卫才复跑。

夹具的验证命令一律标「验证（非测试）：」：本文件判的是树哈希与复跑时机，
命令分类由 tests/test_leaf_gate.py 判，此处不让两件事互相牵扯。
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import leaf  # noqa: E402

HEAD_NEW = "time\tdomain\tleaf\tcwd\tcommand\texit\tsummary\ttree\n"
HEAD_OLD = "time\tdomain\tleaf\tcwd\tcommand\texit\tsummary\n"
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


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


def ledger_row(cwd, leaf_id, command, code, tree=None):
    cells = ["2026-01-01T00:00:00", "01-dom", leaf_id, str(cwd), command, str(code), "OK"]
    return "\t".join(cells + ([tree] if tree else [])) + "\n"


def ledger_rows(path):
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("time\t")]


class TestFreshness(unittest.TestCase):
    def setUp(self):
        origin = {name: os.environ.get(name) for name in GIT_ENV}
        os.environ.update(GIT_ENV)
        self.addCleanup(self._restore, origin)

    @staticmethod
    def _restore(origin):
        for name, value in origin.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def fixture(self, tmp, tasks, files=()):
        """临时仓库 + 域 + 台账路径；台账尚未写下。"""
        repo = Path(tmp) / "repo"
        domain = repo / "openspec/changes/t/changes/01-dom"
        write(domain / "tasks.md", tasks)
        for name in files:
            write(repo / name, "")
        git(repo, "init", "-q")
        return repo, domain, repo / "openspec/changes/t/acceptance/ledger.tsv"

    def test_guard_reruns_and_renews_stale_ledger_row(self):
        # 凭据的哈希落后于当前树，而验证命令在当前树下通过：复跑后追加一行新凭据
        with tempfile.TemporaryDirectory() as tmp:
            repo, domain, ledger = self.fixture(tmp, "- [x] 1.1 写 X —— 验证（非测试）：test -f ok\n", ["ok"])
            commit(repo, "v1")
            stale = head_tree(repo)
            write(ledger, HEAD_NEW + ledger_row(repo, "1.1", "test -f ok", 0, stale))
            commit(repo, "v2")
            current = head_tree(repo)
            self.assertNotEqual(stale, current, "夹具未能让树前进：v2 与 v1 同哈希")
            before = ledger_rows(ledger)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(
                    sys, "argv", ["leaf.py", "guard", str(domain)]):
                code = leaf.main()
            rows = ledger_rows(ledger)
            self.assertEqual(code, 0, "过期凭据的复跑通过，守卫仍未放行：\n" + out.getvalue())
            self.assertEqual(len(rows), len(before) + 1, "过期凭据的复跑未追加恰一行：\n" + out.getvalue())
            self.assertEqual(rows[-1][7], current, "新凭据的 tree 列不是当前树哈希：\n" + out.getvalue())
            self.assertEqual(rows[-1][5], "0", "新凭据的 exit 列不是 0：\n" + out.getvalue())

    def test_guard_rerun_rechecks_matching_hash(self):
        # 凭据自带当前哈希而命令并不通过：按哈希放行，--rerun 才识破
        with tempfile.TemporaryDirectory() as tmp:
            repo, domain, ledger = self.fixture(tmp, "- [x] 1.1 写 X —— 验证（非测试）：test -f absent\n", ["marker"])
            commit(repo, "v1")
            current = head_tree(repo)
            write(ledger, HEAD_NEW + ledger_row(repo, "1.1", "test -f absent", 0, current))
            before = ledger_rows(ledger)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(
                    sys, "argv", ["leaf.py", "guard", str(domain)]):
                code = leaf.main()
            self.assertEqual(code, 0, "哈希相等时守卫仍复跑：\n" + out.getvalue())
            self.assertEqual(len(ledger_rows(ledger)), len(before), "哈希相等时不该追加凭据：\n" + out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(
                    sys, "argv", ["leaf.py", "guard", str(domain), "--rerun"]):
                code = leaf.main()
            self.assertEqual(code, 1, "--rerun 未复跑带当前哈希的凭据：\n" + out.getvalue())

    def test_tree_hash_is_stable_on_a_dirty_tree(self):
        # 已跟踪文件有未提交改动时，隔一秒再算哈希必须相同：取提交号会带时间戳而变化
        with tempfile.TemporaryDirectory() as tmp:
            repo, _, _ = self.fixture(tmp, "- [x] 1.1 写 X —— 验证：true\n", ["tracked"])
            commit(repo, "v1")
            write(repo / "tracked", "dirty\n")
            dangling = git(repo, "stash", "create")
            self.assertTrue(dangling, "夹具未能让工作树变脏")
            expected = git(repo, "rev-parse", dangling + "^{tree}")
            first = leaf.tree_hash(repo)
            time.sleep(1.1)
            second = leaf.tree_hash(repo)
            self.assertEqual(first, second, "脏树上隔秒再算的哈希不同：取到了带时间戳的提交号")
            self.assertEqual(first, expected, "哈希不是工作树内容的树对象号")
            self.assertNotEqual(first, head_tree(repo), "未提交的改动没有计入哈希")

    def test_guard_rejects_leaf_failing_after_tree_change(self):
        # 叶勾选后树已改变，而验证命令在当前树下并不通过：判红并点名该叶
        with tempfile.TemporaryDirectory() as tmp:
            repo, domain, ledger = self.fixture(tmp, "- [x] 1.1 写 X —— 验证（非测试）：test -f ok\n", ["ok"])
            commit(repo, "v1")
            write(ledger, HEAD_NEW + ledger_row(repo, "1.1", "test -f ok", 0, head_tree(repo)))
            (repo / "ok").unlink()
            commit(repo, "v2")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(
                    sys, "argv", ["leaf.py", "guard", str(domain)]):
                code = leaf.main()
            self.assertEqual(code, 1, "树已变而验证命令不通过，守卫仍未判红：\n" + out.getvalue())
            self.assertIn("1.1", out.getvalue(), "判定输出未点名该叶：\n" + out.getvalue())

    def test_guard_rejects_forged_row_after_tree_change(self):
        # 手写一行没有哈希的通过凭据，而命令在当前树下失败：判红
        with tempfile.TemporaryDirectory() as tmp:
            repo, domain, ledger = self.fixture(tmp, "- [x] 1.1 写 X —— 验证（非测试）：test -f ok\n", ["ok"])
            write(ledger, HEAD_OLD + ledger_row(repo, "1.1", "test -f ok", 0))
            commit(repo, "v1")
            (repo / "ok").unlink()
            commit(repo, "v2")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(
                    sys, "argv", ["leaf.py", "guard", str(domain)]):
                code = leaf.main()
            self.assertEqual(code, 1, "缺 tree 列的手写通过凭据蒙混过守卫：\n" + out.getvalue())


if __name__ == "__main__":
    unittest.main()
