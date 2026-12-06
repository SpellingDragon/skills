"""直译锚：门禁加固第二轮的八条症状测试，规划第一天全红，收尾时全绿。"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import runner  # noqa: E402


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(script, *args, cwd=None):
    proc = subprocess.run([sys.executable, str(SCRIPTS / script), *args],
                          cwd=cwd, capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


ENVELOPE = ("# 包络\n\n- changed: p\n- invariants:\n  - a 一条\n- exclusions: 无\n"
            "- probe-budget: 1\n- stop: 一条\n\n- a：凭据\n")
REPORT = ("verifier: 独立只读验证者（≠实施者）\nscope: p\ninputs: p\nnot-given: p\n"
          "commands:\n- echo p → exit 0\n{commands_tail}envelope: {ref} sha256=3e32800883d6add5dfa3041ed428c059bce449208c755cc9be4eb74be0fb24a7\nfrontier: 空\n"
          "observations: 无\nconvergence: envelope-covered=yes;prior-root-causes=closed;"
          "frontier=empty;observations=disposed\nverdict: 放行\n")


def consumer_repo(root):
    """夹具仓库：scripts/x.py 是消费者锚的落点。"""
    write(root / "scripts/x.py", "def main():\n    return 0\n")
    return root


class TestHardeningAnchors(unittest.TestCase):
    def test_h1_envelope_pointer_resolves_next_to_report(self):
        # 包络与报告同目录，指针写作相对报告目录的路径
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp)
            write(change / "acceptance/verification/envelope-1.md", ENVELOPE)
            write(change / "acceptance/verification/round-1.md", REPORT.format(ref="envelope-1.md", commands_tail=""))
            code, out = run("verify.py", str(change), "s5")
            self.assertEqual(code, 0, "包络指针相对报告目录被判不可读：\n" + out)

    def test_h2_heading_ends_the_command_block(self):
        # 命令块后紧跟 markdown 标题
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp)
            write(change / "acceptance/verification/envelope-1.md", ENVELOPE)
            write(change / "acceptance/verification/round-1.md",
                  REPORT.format(ref="acceptance/verification/envelope-1.md",
                                commands_tail="\n## 备注\n这是一段备注，不是命令。\n\n"))
            code, out = run("verify.py", str(change), "s5")
            self.assertEqual(code, 0, "标题行被算进了命令块：\n" + out)

    def test_h3_top_row_referencing_changes_is_not_a_leaf(self):
        # 一级清单里带 changes/ 引用的行
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp)
            write(change / "tasks.md",
                  "- [ ] 1.1 changes/01-demo/ 某域的引用行 —— 验证：bash validate.sh sub changes/01-demo\n")
            code, out = run("anchors.py", "top", str(change))
            self.assertEqual(code, 0, "带 changes/ 引用的一级清单行被判成叶形行：\n" + out)

    def test_h4_legacy_leaf_rows_gain_inline_anchors(self):
        # 存量叶行缺三锚：补锚脚本的输入是域目录与逐叶推导的消费者表
        with tempfile.TemporaryDirectory() as tmp:
            repo = consumer_repo(Path(tmp))
            domain = repo / "openspec/changes/t/changes/01-demo"
            command = "python3 -m unittest tests.test_x.TestX.test_ok tests.test_x.TestX.test_bad -v"
            write(domain / "tasks.md", f"- [ ] 1.1 写 X —— 验证：{command}\n")
            write(domain / "acceptance/closure.tsv",
                  "leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\n"
                  "1.1\tscripts/x.py\tmain\ttest_ok\ttest_bad\n")
            consumers = domain / "consumers.tsv"
            write(consumers, "leaf_id\tconsumer\tevidence\n1.1\tscripts/x.py#main\t依据\n")
            # 备份目录指到临时处：脚本缺省把回退副本写进真实变更的验收目录
            env = dict(os.environ, BACKFILL_BACKUP_DIR=str(repo / "backups"))
            proc = subprocess.run([sys.executable, str(SCRIPTS / "backfill-anchors.py"), str(domain),
                                  "--consumers", str(consumers), "--write"],
                                 env=env, capture_output=True, text=True)
            out = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, "补锚脚本未能补齐：\n" + out)
            code, out = run("anchors.py", "domain", str(domain))
            self.assertEqual(code, 0, "补锚后逐叶锚判定未全绿：\n" + out)

    def test_h5_prepended_fake_runner_is_not_trusted(self):
        # 前置一个伪造的 python3：它会打印假的失败事件并落盘标记；身份绑定原始 PATH 时它不得被执行
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "bin"
            marker = root / "forged"
            write(fake / "python3",
                  "#!/bin/sh\nprintf 'test_x (t.T.test_x) ... FAIL\\n'\ntouch " + str(marker) + "\n")
            (fake / "python3").chmod(0o755)
            write(root / "t.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                 "    def test_x(self):\n        self.assertTrue(True)\n")
            verdict = runner.run_claim(f"PATH={fake}:$PATH python3 -m unittest t -v", "test_x", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0),
                             "前置 PATH 的假运行器被采信：%s" % verdict)
            self.assertFalse(marker.exists(), "前置 PATH 的假运行器被执行了")

    def test_h6_guard_reruns_leaf_whose_tree_changed(self):
        # 叶勾选后树已改变，而验证命令在当前树下并不通过
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            domain = repo / "openspec/changes/t/changes/01-demo"
            write(domain / "tasks.md", "- [x] 1.1 写 X —— 验证：test -f ok\n")
            write(repo / "openspec/changes/t/acceptance/ledger.tsv",
                  f"time\tdomain\tleaf\tcwd\tcommand\texit\tsummary\nt\t01-demo\t1.1\t{repo}\ttest -f ok\t0\tOK\n")
            write(repo / "ok", "")
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
            git = lambda *a: subprocess.run(["git", *a], cwd=repo, env=env, check=True, capture_output=True)  # noqa: E731
            git("init", "-q")
            git("add", "-A")
            git("-c", "user.name=t", "-c", "user.email=t@e.c", "commit", "-q", "-m", "v1")
            (repo / "ok").unlink()
            git("add", "-A")
            git("-c", "user.name=t", "-c", "user.email=t@e.c", "commit", "-q", "-m", "v2")
            code, out = run("leaf.py", "guard", str(domain))
            self.assertEqual(code, 1, "树已变而验证命令不通过，守卫仍未判红：\n" + out)

    def test_h7_unregistered_verdicts_are_flagged(self):
        # 表里只登记了一个模块，其他经判决出口的模块里有未登记判决
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            ignore = shutil.ignore_patterns("__pycache__")
            shutil.copytree(SCRIPTS, repo / "scripts", ignore=ignore)
            shutil.copytree(ROOT / "tests", repo / "tests", ignore=ignore)
            table = repo / "scripts/rules.tsv"
            kept = [line for line in table.read_text(encoding="utf-8").splitlines()
                    if line.startswith(("rule_id", "#")) or "checkcov.py" in line]
            table.write_text("\n".join(kept) + "\n", encoding="utf-8")
            code, out = run("checkcov.py", str(table))
            self.assertNotEqual(code, 0, "未入表模块里的未登记判决没有被判红：\n" + out)

    def test_h8_idle_command_is_not_a_verification(self):
        # 锚名齐但验证命令是空转的 echo
        with tempfile.TemporaryDirectory() as tmp:
            repo = consumer_repo(Path(tmp))
            domain = repo / "openspec/changes/t/changes/01-demo"
            write(domain / "tasks.md",
                  "- [ ] 1.1 写 X —— 验证：echo test_ok test_bad（正锚：test_ok）；负锚：test_bad；"
                  "消费者锚：scripts/x.py#main\n")
            code, out = run("anchors.py", "domain", str(domain))
            self.assertEqual(code, 1, "空转命令通过了逐叶锚判定：\n" + out)


if __name__ == "__main__":
    unittest.main()
