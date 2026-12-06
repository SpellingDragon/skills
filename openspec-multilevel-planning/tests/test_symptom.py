"""直译锚：三条症状测试，规划第一天全红，收尾时全绿。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestSymptomAnchors(unittest.TestCase):
    def test_s1_claims_rejects_zero_assertion_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            change = repo / "openspec" / "changes" / "demo"
            write(change / "specs/orchestration/spec.md", "### Requirement: X [C1]\n")
            write(repo / "src/marker.txt", "MAGIC\n")
            write(repo / "tests/x.spec.ts", "// MAGIC\n")
            write(change / "acceptance/red/C1.log", "x 1 failed\n")
            write(change / "acceptance/mutations/C1.diff",
                  "--- a/src/marker.txt\n+++ b/src/marker.txt\n@@ -1 +1 @@\n-MAGIC\n+MUTATED\n")
            forged = ("grep -q MAGIC src/marker.txt && grep -q MAGIC tests/x.spec.ts"
                      " && printf 'TestX 1 passed\\n' || { printf 'TestX 1 failed\\n'; exit 1; }")
            header = "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\n"
            write(change / "acceptance/claims.tsv", header +
                  f"C1\tMUST\ts\tgreen\t-\tTestX\t{forged}\tacceptance/red/C1.log"
                  "\tacceptance/mutations/C1.diff\tMAGIC\t-\n")
            env = dict(os.environ, CLAIMS_SRC=str(repo / "src"))
            proc = subprocess.run([sys.executable, str(SCRIPTS / "claims.py"), str(change), "f"],
                                  env=env, capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0, "零断言证据过门：\n" + proc.stdout)

    def test_s2_verify_accepts_envelope_file_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            # observations 与 convergence 是实质要求而非字形问题，缺它们的报告不该通过
            report = ("# round-1\nverifier: 独立只读验证者（≠实施者）\nscope: changes/01-gates\n"
                      "inputs: design 与 spec 原文\nnot-given: 上轮报告与 Ω 假设\n"
                      "envelope: acceptance/verification/envelope-1.md sha256=40f7e6f441d1b316a306e8b95c37910e69128ae564e0c26227adae9b95790be1\n\ncommands:\n```\n"
                      "bash validate.sh sub changes/01-gates → exit 0\n```\n\n"
                      "frontier: 空\n"
                      "observations: 无\n"
                      "convergence: envelope-covered=yes;prior-root-causes=closed;"
                      "frontier=empty;observations=disposed\n"
                      "verdict: 放行\n")
            envelope = ("# 审核包络 r1\n\n- changed: scripts/verify.py\n- invariants:\n"
                        "  - a 五键齐全\n  - b 每条不变量有凭据\n- exclusions: 归档变更\n"
                        "- probe-budget: 3\n- stop: 两条不变量均有凭据\n\n"
                        "- a：validate.sh sub changes/01-gates → exit 0\n- b：逐项凭据在场\n")
            write(change / "acceptance/verification/round-1.md", report)
            write(change / "acceptance/verification/envelope-1.md", envelope)
            proc = subprocess.run([sys.executable, str(SCRIPTS / "verify.py"), str(change), "f"],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, "实质在场的包络报告被误拦：\n" + proc.stdout)

    def test_s3_review_rejects_token_only_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            domain = Path(tmp) / "01-dom"
            write(domain / "proposal.md",
                  "## 边界与依赖\n依赖：接口常数 X\n被依赖方：域 B\n接口面：fn(a)->b\n禁止事项：改他域文件\n")
            write(domain / "design.md", "技术要点\n")
            write(domain / "tasks.md",
                  "- [ ] 1.1 写 X —— 验证：\n- [ ] 1.2 写 Y —— 验证：\n正锚 负锚 消费者锚\n")
            write(domain / "specs/cap/spec.md", "#### Scenario: cap\n")
            proc = subprocess.run(["bash", str(SCRIPTS / "validate.sh"), "sub", str(domain)],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0, "叶行无锚且验证命令为空，仅靠一行字样即通过：\n" + proc.stdout)


if __name__ == "__main__":
    unittest.main()
