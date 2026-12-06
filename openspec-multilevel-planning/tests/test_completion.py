"""完成为目的的直译锚（completion-gate-hardening W0）：修复前应六条全红。

L1/L2 叶完成门；R1/R2 运行器兼容；V1 包络哈希；P1 正例回放。
"""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import leaf  # noqa: E402
import runner  # noqa: E402
import verify  # noqa: E402

from tests.test_verify import REPORT, Run, fixture as verify_fixture  # noqa: E402

ARCHIVE = ROOT / "openspec/changes/archive/2026-12-06-gate-witness-transplant/tasks.md"


def leaf_done(domain, leaf_id):
    saved = sys.argv
    sys.argv = ["leaf.py", "done", str(domain), leaf_id]
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = leaf.main()
    finally:
        sys.argv = saved
    return code, out.getvalue()


def make_domain(tmp, line):
    domain = Path(tmp) / "openspec/changes/t/changes/01-x"
    domain.mkdir(parents=True)
    (domain / "tasks.md").write_text(line, encoding="utf-8")
    return domain


class TestCompletion(unittest.TestCase):
    def test_l1_done_rejects_unmarked_non_test_command(self):
        # 合成命令：unittest 无事件，; true 掩码退出码 → 完成门必须拒绝
        with tempfile.TemporaryDirectory() as tmp:
            domain = make_domain(tmp, "- [ ] 1.1 写 X —— 验证：python3 -m unittest nope -v; true\n")
            code, out = leaf_done(domain, "1.1")
            self.assertNotEqual(code, 0, out)
            self.assertIn("- [ ]", (domain / "tasks.md").read_text(encoding="utf-8"), "被拒的叶不得勾选")
            ledger = Path(tmp) / "openspec/changes/t/acceptance/ledger.tsv"
            if ledger.exists():
                passing = [row for row in ledger.read_text(encoding="utf-8").splitlines()
                           if row.split("\t")[2:3] == ["1.1"] and row.split("\t")[5:6] == ["0"]]
                self.assertFalse(passing, "被拒的叶留下了 exit 0 凭据")

    def test_l2_done_accepts_classified_non_test_command(self):
        # 显式分类的非测试叶行：照跑、按退出码判、可完成
        with tempfile.TemporaryDirectory() as tmp:
            domain = make_domain(tmp, "- [ ] 1.1 写 X —— 验证（非测试）：test -f ok\n")
            (Path(tmp) / "ok").write_text("", encoding="utf-8")
            code, out = leaf_done(domain, "1.1")
            self.assertEqual(code, 0, out)
            self.assertIn("- [x]", (domain / "tasks.md").read_text(encoding="utf-8"))

    def test_r1_toolchain_path_prefix_is_accepted(self):
        # 工具链前缀（prepend）作子进程环境，运行器身份仍取原始 PATH
        with tempfile.TemporaryDirectory() as toolchain:
            command = (f'PATH="{toolchain}:$PATH" python3 -m unittest '
                       "tests.test_verdict.TestVerdict.test_verdict_prints_rule_suffix -v")
            result = runner.run_claim(command, "test_verdict_prints_rule_suffix", str(ROOT))
        self.assertIsNone(result["problem"], result)
        self.assertEqual(result["passed"], 1, result)

    def test_r2_multi_module_declaration_is_recognised(self):
        # 命令点名两个模块、用例在第二模块：声明须被识别
        command = "python3 -m unittest tests.test_verdict tests.test_checkcov -v"
        result = runner.run_claim(command, "test_checkcov_flags_bad_usage", str(ROOT))
        self.assertIsNone(result["problem"], result)
        self.assertTrue(result["declared"], result)

    def test_v1_envelope_hash_mismatch_is_rejected(self):
        # 报告带 sha256 绑定而包络内容不符：verify 必须点名哈希不符
        with tempfile.TemporaryDirectory() as tmp:
            report = REPORT.replace(
                "envelope: acceptance/verification/envelope-1.md",
                "envelope: acceptance/verification/envelope-1.md sha256=0123456789abcdef")
            change = verify_fixture(tmp, report=report)
            with Run(change, "f"):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = verify.main()
            text = out.getvalue()
            self.assertNotEqual(code, 0, text)
            self.assertIn("哈希", text, "包络哈希不符未被点名：" + text)

    def test_p1_real_command_shapes_replay_as_positive(self):
        # 正例回放：归档命令可解析且被接受；用户实测的工具链前缀形状亦须被接受
        commands = []
        for path in [ARCHIVE, *sorted(ARCHIVE.parent.joinpath("changes").glob("*/tasks.md"))]:
            text = path.read_text(encoding="utf-8")
            for line in text.split("\n"):
                if "验证：" not in line:
                    continue
                command = line.rsplit("验证：", 1)[-1].strip()
                for mark in ("；负锚", "；消费者锚", "；正锚", "（正锚"):
                    command = command.split(mark, 1)[0].strip()
                if "-m unittest" in command:
                    commands.append(command)
        self.assertTrue(commands, "归档里未抽到 unittest 验证命令")
        first = commands[0]
        self.assertIsNotNone(runner.split_chain(first), f"归档命令不可解析：{first}")
        named = re.search(r"tests\.test_\w+\.[A-Za-z]+\.[A-Za-z_0-9]+", first)
        self.assertIsNotNone(named, first)
        result = runner.run_claim(first, named.group(0).split(".")[-1], str(ROOT))
        self.assertIsNone(result["problem"], result)
        self.assertGreater(result["passed"] + result["failed"], 0, result)
        with tempfile.TemporaryDirectory() as toolchain:
            prefixed = (f'PATH="{toolchain}:$PATH" python3 -m unittest '
                        "tests.test_verdict.TestVerdict.test_verdict_prints_rule_suffix -v")
            result = runner.run_claim(prefixed, "test_verdict_prints_rule_suffix", str(ROOT))
        self.assertIsNone(result["problem"], result)


if __name__ == "__main__":
    unittest.main()
