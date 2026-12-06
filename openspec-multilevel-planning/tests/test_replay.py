"""正例回放集：归档真实命令与用户实测的命令形状作为正例，与负例覆盖并列（completion-gate-hardening 04.1）。

回放只走判定入口：runner.split_chain 与 runner.run_claim 判运行器段，leaf 的完成门判叶行。
归档命令按 leaf.command_of 同口径剥离「；负锚」「；消费者锚」「；正锚」「（正锚」等面注后整条回放；
一级 tasks.md 只作编排、无 unittest 命令，故域任务清单是 unittest 命令的唯一来源。
伪造运行器的负例覆盖仍在 tests/test_runner.py，本文件的同名形状是并列对照，不替代它。
"""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import leaf  # noqa: E402
import runner  # noqa: E402

ARCHIVE = ROOT / "openspec/changes/archive/2026-12-06-gate-witness-transplant"
# 归档命令点名的用例全形：模块.类.用例
NAMED_CASE = re.compile(r"tests\.test_\w+\.[A-Za-z_]\w*\.[A-Za-z_]\w*")
PASSING = ("import unittest\n\n\nclass TestSample(unittest.TestCase):\n"
           "    def test_ok(self):\n        self.assertTrue(True)\n")
CLASSIFIED = "- [ ] 4.1 非测试分类的回放夹具 —— 验证（非测试）：test -f ok\n"


def verified_commands(path):
    """任务清单里的验证命令：与 leaf.command_of 同口径剥离锚注记。"""
    if not path.is_file():
        return []
    commands = (leaf.command_of(line) for line in path.read_text(encoding="utf-8").splitlines())
    return [command for command in commands if command]


def domain_of(tmp, tasks):
    """临时变更下的一个域：返回 (变更目录, 域目录)；台账尚未写下。"""
    change = Path(tmp) / "openspec/changes/t"
    domain = change / "changes/04-replay"
    domain.mkdir(parents=True)
    (domain / "tasks.md").write_text(tasks, encoding="utf-8")
    return change, domain


def leaf_done(domain, leaf_id, cwd):
    """直接调 leaf.main() 的 done：返回 (退出码, 输出)。"""
    argv = ["leaf.py", "done", str(domain), leaf_id, "--cwd", str(cwd)]
    with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(sys, "argv", argv):
        code = leaf.main()
    return code, out.getvalue()


def ledger_rows(change):
    path = Path(change) / "acceptance/ledger.tsv"
    if not path.is_file():
        return []
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("time\t")]


class TestReplay(unittest.TestCase):
    def test_replay_accepts_archived_unittest_commands(self):
        # 一级 tasks.md 只编排、无 -m unittest：回放必须从域任务清单抽，一级清单不作来源
        self.assertFalse([command for command in verified_commands(ARCHIVE / "tasks.md")
                          if "-m unittest" in command],
                         "一级 tasks.md 出现了 unittest 命令：来源前提变了，须复核抽取面")
        commands = [command
                    for path in sorted(ARCHIVE.joinpath("changes").glob("*/tasks.md"))
                    for command in verified_commands(path)
                    if "-m unittest" in command]
        self.assertTrue(commands, "归档域任务清单里未抽到 unittest 验证命令")
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNotNone(runner.split_chain(command), f"归档命令不可解析：{command}")
                named = NAMED_CASE.search(command)
                self.assertIsNotNone(named, f"归档命令未点名具体用例：{command}")
                test = named.group(0).rsplit(".", 1)[-1]
                verdict = runner.run_claim(command, test, str(ROOT))
                self.assertIsNone(verdict["problem"], verdict)
                self.assertGreater(verdict["passed"] + verdict["failed"], 0, verdict)
                self.assertTrue(verdict["declared"], verdict)
                self.assertEqual(verdict["rc"], 0, verdict)

    def test_replay_accepts_real_command_shapes(self):
        # (a) 工具链前缀：PATH="<目录>:$PATH" 只换子进程环境，运行器身份仍取原始 PATH
        with tempfile.TemporaryDirectory() as toolchain:
            prefixed = (f'PATH="{toolchain}:$PATH" python3 -m unittest '
                        "tests.test_verdict.TestVerdict.test_verdict_prints_rule_suffix -v")
            verdict = runner.run_claim(prefixed, "test_verdict_prints_rule_suffix", str(ROOT))
        self.assertIsNone(verdict["problem"], verdict)
        self.assertEqual(verdict["passed"], 1, verdict)
        self.assertTrue(verdict["declared"], verdict)
        # (b) 多模块：命令点名两个模块、用例在第二模块
        multi = "python3 -m unittest tests.test_verdict tests.test_checkcov -v"
        verdict = runner.run_claim(multi, "test_checkcov_flags_bad_usage", str(ROOT))
        self.assertIsNone(verdict["problem"], verdict)
        self.assertEqual(verdict["passed"], 1, verdict)
        self.assertTrue(verdict["declared"], verdict)
        # (c) 非测试分类叶：照跑、按退出码判、可完成
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = domain_of(tmp, CLASSIFIED)
            (Path(tmp) / "ok").write_text("", encoding="utf-8")
            code, out = leaf_done(domain, "4.1", tmp)
            self.assertEqual(code, 0, out)
            self.assertIn("- [x]", (domain / "tasks.md").read_text(encoding="utf-8"), out)

    def test_replay_bypasses_forged_runner_shape(self):
        # 负向对照：命令内 PATH 前置的同名假运行器不执行，事件只取原始 PATH 解析出的真实运行器
        forged = "test_ok (tests.test_ok.T.test_ok) ... FAIL"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(PASSING, encoding="utf-8")
            fake_bin = root / "bin"
            fake_bin.mkdir()
            marker = root / "forged"
            fake = fake_bin / "python3"
            fake.write_text("#!/bin/sh\n" + f"printf '%s\\n' '{forged}'\ntouch {marker}\nexit 0\n",
                            encoding="utf-8")
            fake.chmod(0o755)
            verdict = runner.run_claim(
                f'PATH="{fake_bin}:$PATH" python3 -m unittest tests.test_ok -v', "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            # 真实运行器跑了 1 条通过；伪造的 FAIL 未被采信
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0), verdict)
            self.assertFalse(marker.exists(), "命令内 PATH 前置的同名假运行器被执行了")

    def test_replay_classified_non_test_leaf_completes(self):
        # 真实形状（c）的独立用例：显式分类叶行经完成门判定并完成，台账记「[非测试]」
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = domain_of(tmp, CLASSIFIED)
            (Path(tmp) / "ok").write_text("", encoding="utf-8")
            code, out = leaf_done(domain, "4.1", tmp)
            self.assertEqual(code, 0, out)
            self.assertIn("- [x]", (domain / "tasks.md").read_text(encoding="utf-8"), out)
            rows = ledger_rows(change)
            self.assertEqual([row[5] for row in rows], ["0"], out)
            self.assertTrue(rows[-1][6].startswith("[非测试]"), "台账未记分类：\n" + out)

    def test_replay_parses_real_cargo_command_shapes(self):
        """真实 cargo 命令形状的判定层回放（解析级，不跑构建）。

        两条形状取自用户实测复核引用的真实命令（工具链前缀与 CARGO_TARGET_DIR 前缀）。
        本用例只证明切分器与运行器种类识别接受这些形状、不再以「前置 PATH」整条拒绝；
        完整行为复跑（各自 crate、工具链与测试规模）不在本回放集的证明范围。
        """
        commands = [
            'PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=$HOME/.cache/p2a/target-pasture '
            "cargo test -p crysirror-pasture --release",
            'PATH="$HOME/.rustup/toolchains/1.95.0-aarch64-apple-darwin/bin:$PATH" '
            "cargo test -p crysirror-bishop --release --test archive",
        ]
        for command in commands:
            chain = runner.split_chain(command)
            self.assertIsNotNone(chain, f"命令不可解析：{command}")
            kinds = [runner.kind_of(argv)[0] for _, argv in chain]
            self.assertIn("cargo", kinds, command)


if __name__ == "__main__":
    unittest.main()
