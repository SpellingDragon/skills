"""见证分类门与 claims.py witness 扩展回归测试（01.1）。"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import claims  # noqa: E402
import witness  # noqa: E402

CLAIMS_HEAD_12 = (
    "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\twitness\n"
)
CLAIMS_HEAD_11 = (
    "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\n"
)
UNITTEST_CMD = "python3 -m unittest tests/test_sample.py -v"
TEST_SAMPLE = (
    "import unittest\n\n\n"
    "class TestSample(unittest.TestCase):\n"
    "    def test_ok(self):\n"
    "        self.assertTrue(True)\n"
)
RED_LOG = "FAIL: test_ok\nAssertionError: False is not true\nfailed\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fail_lines(lines, rule):
    tail = " [" + rule + "]"
    return [line for line in lines if line.startswith("FAIL ") and line.endswith(tail)]


def run_claims(change, phase="s5", env=None):
    buf, saved = io.StringIO(), sys.argv
    sys.argv = ["claims.py", str(change), phase]
    marks = {}
    for key, val in (env or {}).items():
        marks[key] = os.environ.get(key)
        os.environ[key] = str(val)
    try:
        with contextlib.redirect_stdout(buf):
            rc = claims.main()
    finally:
        sys.argv = saved
        for key, val in marks.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
    return rc, buf.getvalue().splitlines()


def make_claims_fixture(root, rows, header=CLAIMS_HEAD_12):
    change = root / "openspec" / "changes" / "demo"
    write(change / "specs/gates/spec.md", "### Requirement: R [C1]\n")
    write(change / "changes/01-dom/tasks.md", "- [ ] 1.1 接线 —— 验证：true\n")
    write(change / "acceptance/claims.tsv", header + "".join(rows))
    write(change / "acceptance/red.log", RED_LOG)
    write(root / "src/marker.txt", "MAGIC\n")
    write(root / "tests/test_sample.py", TEST_SAMPLE)
    return change


def claims_row(tag="C1", kind="MUST", state="green", leaf="-", test="test_ok",
               command=UNITTEST_CMD, red_log="acceptance/red.log", mutation="-",
               require="-", forbid="-", wit="test"):
    return "\t".join([tag, kind, "specs/gates/spec.md", state, leaf, test, command,
                      red_log, mutation, require, forbid, wit]) + "\n"


class TestWitness(unittest.TestCase):
    def test_witness_accepts_three_kinds(self):
        """witness 三分类（test / detector / unjudged）均合法时返回 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            rows = [
                claims_row(tag="C1", wit="test"),
                claims_row(tag="C2", test="-", command="grep -q MAGIC src/marker.txt", wit="detector"),
                claims_row(tag="C3", test="边界语义由独立审者人工复核", command="-", red_log="-", wit="unjudged"),
            ]
            write(change / "acceptance/claims.tsv", CLAIMS_HEAD_12 + "".join(rows))
            rc, lines = witness.check_change(str(change))
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.endswith("[witness:分类闭合]") for line in lines), lines)

    def test_witness_rejects_missing_column(self):
        """表头缺 witness 列时仅触发「witness:缺列」并判红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "acceptance/claims.tsv", CLAIMS_HEAD_11 + "C1\tMUST\ts\tgreen\t-\ttest_ok\t"
                  + UNITTEST_CMD + "\t-\t-\t-\t-\n")
            rc, lines = witness.check_change(str(change))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "witness:缺列")), 1, lines)

    def test_witness_rejects_invalid_value(self):
        """witness 取值非 test/detector/unjudged 时触发「witness:值非法」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "acceptance/claims.tsv", CLAIMS_HEAD_12 + claims_row(wit="manual"))
            rc, lines = witness.check_change(str(change))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "witness:值非法")), 1, lines)

    def test_witness_rejects_test_without_runner(self):
        """witness=test 而 command 不含运行器段时触发「witness:测试无运行器」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "acceptance/claims.tsv",
                  CLAIMS_HEAD_12 + claims_row(command="echo ok", wit="test"))
            rc, lines = witness.check_change(str(change))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "witness:测试无运行器")), 1, lines)

    def test_witness_rejects_detector_with_runner(self):
        """witness=detector 含运行器或 shell -c 包装时触发「witness:检测器含运行器」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            rows = [
                claims_row(tag="C1", test="-", command="sh -c 'grep -q x a.py'", wit="detector"),
                claims_row(tag="C2", test="-", command=UNITTEST_CMD, wit="detector"),
            ]
            write(change / "acceptance/claims.tsv", CLAIMS_HEAD_12 + "".join(rows))
            rc, lines = witness.check_change(str(change))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "witness:检测器含运行器")), 2, lines)

    def test_witness_rejects_unjudged_without_reason(self):
        """witness=unjudged 缺理由或未设 command='-' 时触发「witness:不可测缺理由」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "acceptance/claims.tsv",
                  CLAIMS_HEAD_12 + claims_row(test="-", command="-", wit="unjudged"))
            rc, lines = witness.check_change(str(change))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "witness:不可测缺理由")), 1, lines)

    def test_witness_skips_when_claims_absent(self):
        """无 acceptance/claims.tsv 时静默放行并返回 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            change.mkdir(parents=True)
            rc, lines = witness.check_change(str(change))
            self.assertEqual(rc, 0, lines)
            self.assertTrue(any(line.endswith("[witness:未启用]") for line in lines), lines)

    def test_witness_cli_usage_and_invocation(self):
        """witness.py CLI 缺少参数返回 2，传入有效目录正常返回 0。"""
        saved = sys.argv
        buf = io.StringIO()
        try:
            sys.argv = ["witness.py"]
            with contextlib.redirect_stdout(buf):
                rc_bad = witness.main()
            self.assertEqual(rc_bad, 2)
            with tempfile.TemporaryDirectory() as tmp:
                change = Path(tmp) / "demo"
                change.mkdir()
                sys.argv = ["witness.py", str(change)]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc_ok = witness.main()
                self.assertEqual(rc_ok, 0)
        finally:
            sys.argv = saved

    def test_claims_rejects_invalid_witness(self):
        """claims.py 遇非法 witness 值时触发「claims:witness非法」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = make_claims_fixture(Path(tmp), [claims_row(wit="bogus")])
            rc, lines = run_claims(change, "s5")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "claims:witness非法")), 1, lines)

    def test_claims_unjudged_requires_reason(self):
        """claims.py 对 unjudged 行缺理由或 command!='-' 时触发「claims:不可测缺理由」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = make_claims_fixture(
                Path(tmp),
                [claims_row(test="-", command="-", red_log="-", wit="unjudged")],
            )
            rc, lines = run_claims(change, "f")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "claims:不可测缺理由")), 1, lines)

    def test_claims_rejects_detector_with_runner(self):
        """claims.py 对 detector 行含运行器或 shell -c 时触发「claims:检测器含运行器」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = make_claims_fixture(
                Path(tmp),
                [claims_row(test="-", command="bash -c 'true'", red_log="-", wit="detector")],
            )
            rc, lines = run_claims(change, "s5")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "claims:检测器含运行器")), 1, lines)

    def test_claims_unjudged_passes_without_running_command(self):
        """unjudged 带非空理由且 command='-' 时 F 阶段跳过运行器并记「不可测已登记」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = make_claims_fixture(
                Path(tmp),
                [claims_row(test="依赖外部人工核查", command="-", red_log="-", wit="unjudged")],
            )
            rc, lines = run_claims(change, "f")
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.endswith("[claims:不可测已登记]") for line in lines), lines)

    def test_claims_detector_f_phase_and_same_second_pyc_mutation(self):
        """detector 在 F 阶段走退出码+red_log+mutation，且防同秒 .pyc 缓存绕过变异击杀。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "src/target_mod.py", 'FLAG = "OK"\n')
            write(
                root / "check_flag.py",
                "import sys\n"
                "sys.path.insert(0, 'src')\n"
                "import target_mod\n"
                "sys.exit(0 if target_mod.FLAG == 'OK' else 1)\n",
            )
            # 先无 PYTHONDONTWRITEBYTECODE 预生成 .pyc 缓存以模拟同秒缓存场景
            import subprocess
            subprocess.run([sys.executable, "check_flag.py"], cwd=root, check=True)
            row = claims_row(
                test="-",
                command="python3 check_flag.py",
                red_log="acceptance/red.log",
                mutation="acceptance/mutations/C1.diff",
                forbid="BROKEN_FORBID",
                wit="detector",
            )
            change = make_claims_fixture(root, [row])
            # 同长度替换以验证即使文件大小不变且在同秒内，mtime +2s 也阻止读取旧 .pyc
            write(
                change / "acceptance/mutations/C1.diff",
                "--- a/src/target_mod.py\n+++ b/src/target_mod.py\n"
                "@@ -1 +1 @@\n-FLAG = \"OK\"\n+FLAG = \"NO\"\n",
            )
            rc, lines = run_claims(change, "f", env={"CLAIMS_SRC": str(root / "src")})
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.endswith("[claims:变异击杀]") for line in lines), lines)
            self.assertEqual((root / "src/target_mod.py").read_text(encoding="utf-8"), 'FLAG = "OK"\n')

    def test_claims_compat_11_columns(self):
        """存量 11 列 claims.tsv 不含 witness 列时默认按 test 校验并兼容通过。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row11 = "\t".join([
                "C1", "MUST", "specs/gates/spec.md", "green", "-", "test_ok",
                UNITTEST_CMD, "acceptance/red.log", "acceptance/mutations/C1.diff", "-", "-",
            ]) + "\n"
            change = make_claims_fixture(root, [row11], header=CLAIMS_HEAD_11)
            write(
                root / "tests/test_sample.py",
                "import unittest\nfrom pathlib import Path\n\n\n"
                "class TestSample(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        val = (Path(__file__).resolve().parent.parent / 'src/marker.txt').read_text().strip()\n"
                "        self.assertEqual(val, 'MAGIC')\n",
            )
            write(
                change / "acceptance/mutations/C1.diff",
                "--- a/src/marker.txt\n+++ b/src/marker.txt\n@@ -1 +1 @@\n-MAGIC\n+NOPE\n",
            )
            rc, lines = run_claims(change, "f", env={"CLAIMS_SRC": str(root / "src")})
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.endswith("[claims:变异击杀]") for line in lines), lines)

    def test_has_runner_segment_helper(self):
        """has_runner_segment 识别测试运行器段及 shell -c 包装并放行纯检测器命令。"""
        from runner import split_chain
        self.assertTrue(claims.has_runner_segment(split_chain("python3 -m unittest tests/a.py")))
        self.assertTrue(claims.has_runner_segment(split_chain("sh -c 'true'")))
        self.assertTrue(claims.has_runner_segment(split_chain("FOO=1 /bin/bash -c 'echo ok'")))
        self.assertFalse(claims.has_runner_segment(split_chain("cd src && grep -rn MAGIC .")))
        self.assertFalse(claims.has_runner_segment(split_chain("sh script.sh")))
        self.assertFalse(claims.has_runner_segment(None))


if __name__ == "__main__":
    unittest.main()
