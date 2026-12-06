"""Ω 接线面的回归测试：claims、leaf、runner、exempt 共用的解析口径。"""
import datetime
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
COMMAND = "python3 -m unittest tests.test_w -v"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(root, claims_command, leaf_command=COMMAND):
    repo = root / "repo"
    change = repo / "openspec" / "changes" / "demo"
    write(repo / "src/marker.txt", "MAGIC\n")
    # 夹具故意不关文件：unittest 默认显示 ResourceWarning，把 ok 挤到下一行
    write(repo / "tests/test_w.py",
          "import unittest\n\n\nclass TestW(unittest.TestCase):\n"
          "    def test_w_ok(self):\n"
          "        self.assertEqual(open('src/marker.txt').read().strip(), 'MAGIC')\n")
    write(change / "changes/01-dom/tasks.md",
          "- [ ] 1.1 写 X —— 验证：" + leaf_command
          + "（正锚：test_w_ok）；负锚：test_w_bad；消费者锚：claims.main\n")
    write(change / "specs/orchestration/spec.md", "### Requirement: X [C1]\n")
    write(change / "acceptance/red/C1.log", "x 1 failed\n")
    write(change / "acceptance/mutations/C1.diff",
          "--- a/src/marker.txt\n+++ b/src/marker.txt\n@@ -1 +1 @@\n-MAGIC\n+MUTATED\n")
    write(change / "acceptance/claims.tsv",
          "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\n"
          f"C1\tMUST\ts\tgreen\t01-dom#1.1\ttest_w_ok\t{claims_command}"
          "\tacceptance/red/C1.log\tacceptance/mutations/C1.diff\t-\t-\n")
    env = dict(os.environ, CLAIMS_SRC=str(repo / "src"))
    return subprocess.run([sys.executable, str(SCRIPTS / "claims.py"), str(change), "f"],
                          env=env, capture_output=True, text=True)


class TestWiring(unittest.TestCase):
    def test_claims_accepts_leaf_command_with_inline_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = build(Path(tmp), COMMAND)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("命令与叶一致", proc.stdout + proc.stderr)

    def test_claims_rejects_command_merely_containing_leaf_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = build(Path(tmp), "echo pre && " + COMMAND)
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("须逐字相等", proc.stdout + proc.stderr)

    def test_claims_rejects_command_with_content_after_leaf_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = build(Path(tmp), COMMAND + " && echo post")
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("须逐字相等", proc.stdout + proc.stderr)

    def test_claims_rejects_leaf_row_without_verify_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = build(Path(tmp), COMMAND, leaf_command="")
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("叶行无验证命令", proc.stdout + proc.stderr)

    def build_pending(self, root, days, by="审者乙"):
        repo = root / "repo"
        change = repo / "openspec" / "changes" / "demo"
        until = datetime.date.today() + datetime.timedelta(days=days)
        write(change / "changes/01-dom/tasks.md",
              '- [ ] 1.1 写 X —— 验证：true；正锚：t_ok；负锚：t_bad；'
              f'消费者锚：scripts/x.py#main exempt:claims-pending until={until}'
              f' by={by} reason="等待上游接口冻结"\n')
        write(change / "specs/orchestration/spec.md", "### Requirement: X [C1]\n")
        write(change / "acceptance/claims.tsv",
              "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\n"
              "C1\tMUST\ts\tpending\t01-dom#1.1\t-\t-\t-\t-\t-\t-\n")
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
        subprocess.run(["git", "-c", "user.name=作者甲", "-c", "user.email=jia@example.com",
                        "commit", "-q", "-m", "init"], cwd=repo, env=env, check=True)
        env = dict(env, CLAIMS_SRC=str(repo / "src"))
        return subprocess.run([sys.executable, str(SCRIPTS / "claims.py"), str(change), "f"],
                              env=env, capture_output=True, text=True)

    def test_claims_accepts_pending_row_with_valid_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.build_pending(Path(tmp), 5)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("pending 经豁免放行", proc.stdout)

    def test_claims_rejects_pending_row_with_expired_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.build_pending(Path(tmp), -1)
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
