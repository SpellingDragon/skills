"""R01–R43 反模式注册表、四要素诊断、生命周期与 verify 完成报告门回归测试（01.2 / 03.1）。"""
import ast
import contextlib
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import antipattern  # noqa: E402
import verify  # noqa: E402
from tests.test_verify import ENVELOPE, REPORT, Run, fixture as verify_fixture, report_for  # noqa: E402

REGISTRY_PATH = ROOT / "references" / "anti-patterns" / "registry.tsv"


def fail_lines(lines, rule):
    tail = " [" + rule + "]"
    return [line for line in lines if line.startswith("FAIL ") and line.endswith(tail)]


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run_verify(change, phase="f"):
    with Run(change, phase) as run, contextlib.redirect_stdout(run.out):
        rc = verify.main()
    return rc, run.out.getvalue().splitlines()


class TestAntipattern(unittest.TestCase):
    def test_full_r01_to_r43_coverage_and_four_tuple_diagnosis(self):
        """R01..R43 注册表 100% 闭合，且 diagnose_lines 覆盖三种映射优先级并输出四要素诊断块。"""
        rc, lines = antipattern.check_coverage()
        self.assertEqual(rc, 0, "\n".join(lines))
        self.assertTrue(any(line.endswith("[antipattern:全量覆盖闭合]") for line in lines), lines)
        self.assertTrue(any("48 项" in line for line in lines), lines)

        raw = [
            "PASS 忽略行 [verify:字段非空]",
            "FAIL verify:r1 包络哈希不符：期望 a 实算 b [verify:包络哈希不符]",
            "FAIL pkg/writer.py:27 ✗R15 占位符覆盖写入 [custom:stub]",
        ]
        for rule_id in antipattern.BUILTIN_RULE_TO_R:
            raw.append(f"FAIL pkg/demo.py:12 触发 {rule_id} [{rule_id}]")

        diag = antipattern.diagnose_lines(raw)
        joined = "\n".join(diag)

        self.assertNotIn("verify:字段非空", joined)
        self.assertIn("[✗R41 | verify:包络哈希不符]", joined)
        self.assertIn("[✗R15 | custom:stub]", joined)
        self.assertIn("实证(Location): pkg/writer.py:27", joined)
        self.assertIn("实证(Location): pkg/demo.py:12", joined)
        self.assertIn("机理(Mechanism):", joined)
        self.assertIn("处置(Playbook):", joined)

        required_builtin = {
            "plan:叶缺症状溯源": "R34",
            "plan:必答一问未否定": "R33",
            "plan:消费者锚指向测试": "R14",
            "plan:症状锚含mock": "R14",
            "plan:三锚不一致": "R29",
            "plan:依赖成环": "R02",
            "plan:依赖目标缺失": "R02",
            "plan:废弃字段残留": "R43",
            "plan:架构增量非法": "R43",
            "plan:核心逻辑建模缺失": "R43",
            "plan:增量缺叶映射": "R43",
            "compile:派生文件被手改": "R36",
            "comments:约束注释未登记": "R37",
            "witness:缺列": "R36",
            "witness:测试无运行器": "R24",
            "witness:检测器含运行器": "R24",
            "witness:不可测缺理由": "R36",
            "osmp:签字快照漂移": "R29",
            "osmp:首日红缺失": "R33",
            "osmp:写面越界": "R17",
            "osmp:触犯禁止依赖边": "R02",
            "osmp:篡改锁定症状锚": "R38",
            "osmp:就绪面死锁": "R02",
            "osmp:审阅焦点未确认": "R42",
            "osmp:审阅会话令牌非法": "R42",
            "osmp:删除边残留依赖": "R43",
            "osmp:未声明跨模块暗边": "R43",
            "osmp:端口符号未兑现": "R43",
        }
        for rule_id, r_id in required_builtin.items():
            self.assertIn(f"[✗{r_id} | {rule_id}]", joined)
            self.assertIn(f"[{rule_id}]", joined)

        token_diag = antipattern.diagnose_lines(
            ["FAIL osmp.py:1 拒绝未授权本地签字请求 [osmp:审阅会话令牌非法]"]
        )
        token_text = "\n".join(token_diag)
        self.assertIn("[✗R42 | osmp:审阅会话令牌非法]", token_text)
        self.assertIn("机理(Mechanism):", token_text)
        self.assertIn("处置(Playbook):", token_text)
        self.assertIn("osmp review", token_text)

    def test_retire_and_escalate_lifecycle(self):
        """report 累计命中与静默轮次，支持 >=2 升层与 >=3 静默+负例击杀后退役。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo-life"
            log = root / "gate.log"
            write_text(log, "FAIL verify:r1 包络哈希不符：期望 a 实算 b [verify:包络哈希不符]\n")

            for expected_total in (1, 2):
                rc, lines, digest = antipattern.report(change, logs=[str(log)])
                self.assertEqual(rc, 0, "\n".join(lines))
                tsv_path = change / "acceptance" / "anti-patterns.tsv"
                self.assertTrue(tsv_path.is_file())
                self.assertEqual(digest, hashlib.sha256(tsv_path.read_bytes()).hexdigest())
                hits = [
                    row.split("\t")
                    for row in tsv_path.read_text(encoding="utf-8").splitlines()[1:]
                    if row.split("\t")[2] == "R41" and row.split("\t")[4] == "verify:包络哈希不符"
                ]
                self.assertEqual(hits[-1][5], "1")
                self.assertEqual(hits[-1][6], str(expected_total))
                self.assertEqual(hits[-1][7], "0")

            rc_esc, esc_lines = antipattern.escalate(
                change, "R41", "verify:包络哈希不符", "gate", "连续两轮命中包络哈希漂移"
            )
            self.assertEqual(rc_esc, 0, "\n".join(esc_lines))
            self.assertTrue((change / "acceptance" / "anti-patterns-escalate.tsv").is_file())

            for expected_quiet in (1, 2, 3):
                rc_q, q_lines, _ = antipattern.report(change, logs=())
                self.assertEqual(rc_q, 0, "\n".join(q_lines))
                hits = [
                    row.split("\t")
                    for row in (change / "acceptance" / "anti-patterns.tsv").read_text(encoding="utf-8").splitlines()[1:]
                    if row.split("\t")[2] == "R41" and row.split("\t")[4] == "verify:包络哈希不符"
                ]
                self.assertEqual(hits[-1][7], str(expected_quiet))

            rc_ret, ret_lines = antipattern.retire(
                change, "R41", "verify:包络哈希不符", "审者乙", "连续3轮零命中且降级负例必红"
            )
            self.assertEqual(rc_ret, 0, "\n".join(ret_lines))
            self.assertTrue((change / "acceptance" / "anti-patterns-retire.tsv").is_file())
            self.assertTrue(any(line.endswith("[antipattern:退役放行]") for line in ret_lines), ret_lines)

    def test_missing_r_coverage_fails(self):
        """漏登任意 R# 必须触发「antipattern:覆盖缺失」并判红。"""
        with tempfile.TemporaryDirectory() as tmp:
            reg_copy = Path(tmp) / "registry.tsv"
            rows = [
                line for line in REGISTRY_PATH.read_text(encoding="utf-8").splitlines()
                if not line.startswith("R41\t")
            ]
            write_text(reg_copy, "\n".join(rows) + "\n")
            rc, lines = antipattern.check_coverage(registry_path=str(reg_copy))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            hits = fail_lines(lines, "antipattern:覆盖缺失")
            self.assertEqual(len(hits), 1, lines)
            self.assertIn("R41", hits[0])

    def test_antipattern_rejects_invalid_registry(self):
        """注册表缺失或表头/格式错误时触发「antipattern:注册表无效」。"""
        with tempfile.TemporaryDirectory() as tmp:
            bad_reg = Path(tmp) / "bad-registry.tsv"
            write_text(bad_reg, "r_id\tmode\nR01\tunjudged\n")
            rc, lines = antipattern.check_coverage(registry_path=str(bad_reg))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:注册表无效")), 1, lines)

    def test_antipattern_rejects_various_invalid_registry_shapes(self):
        """缺失文件、非法 mode、unjudged 非'-'、重复元组与不存在 R# 均报「antipattern:注册表无效」。"""
        base_lines = REGISTRY_PATH.read_text(encoding="utf-8").splitlines()
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            rc_miss, lines_miss = antipattern.check_coverage(registry_path=str(t / "absent.tsv"))
            self.assertNotEqual(rc_miss, 0)
            self.assertEqual(len(fail_lines(lines_miss, "antipattern:注册表无效")), 1)

            bad_mode = [
                line.replace("R01\tunjudged\t-", "R01\tmanual\t-", 1) for line in base_lines
            ]
            write_text(t / "bad_mode.tsv", "\n".join(bad_mode) + "\n")
            rc_m, lines_m = antipattern.check_coverage(registry_path=str(t / "bad_mode.tsv"))
            self.assertNotEqual(rc_m, 0)
            self.assertEqual(len(fail_lines(lines_m, "antipattern:注册表无效")), 1, lines_m)

            bad_unjudged = [
                line.replace("R01\tunjudged\t-", "R01\tunjudged\tverify:无报告", 1) for line in base_lines
            ]
            write_text(t / "bad_unjudged.tsv", "\n".join(bad_unjudged) + "\n")
            rc_u, lines_u = antipattern.check_coverage(registry_path=str(t / "bad_unjudged.tsv"))
            self.assertNotEqual(rc_u, 0)
            self.assertEqual(len(fail_lines(lines_u, "antipattern:注册表无效")), 1, lines_u)

            dup_reg = base_lines + [base_lines[1]]
            write_text(t / "dup.tsv", "\n".join(dup_reg) + "\n")
            rc_d, lines_d = antipattern.check_coverage(registry_path=str(t / "dup.tsv"))
            self.assertNotEqual(rc_d, 0)
            self.assertEqual(len(fail_lines(lines_d, "antipattern:注册表无效")), 1, lines_d)

            ghost_reg = base_lines + ["R99\tunjudged\t-\t机理\t处置\t退役"]
            write_text(t / "ghost.tsv", "\n".join(ghost_reg) + "\n")
            rc_g, lines_g = antipattern.check_coverage(registry_path=str(t / "ghost.tsv"))
            self.assertNotEqual(rc_g, 0)
            self.assertEqual(len(fail_lines(lines_g, "antipattern:注册表无效")), 1, lines_g)

    def test_antipattern_rejects_unregistered_rule(self):
        """enforced 条目指向未在 rules.tsv 登记的规则号时触发「antipattern:规则未登记」。"""
        with tempfile.TemporaryDirectory() as tmp:
            reg_copy = Path(tmp) / "registry.tsv"
            text = REGISTRY_PATH.read_text(encoding="utf-8").replace(
                "R41\tenforced\tverify:末轮收敛未满足",
                "R41\tenforced\tfake:未登记之规",
                1,
            )
            write_text(reg_copy, text)
            rc, lines = antipattern.check_coverage(registry_path=str(reg_copy))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:规则未登记")), 1, lines)

    def test_antipattern_rejects_unreadable_log(self):
        """report 传入不存在的日志文件时触发「antipattern:日志不可读」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo-log"
            rc, lines, _digest = antipattern.report(change, logs=[str(Path(tmp) / "missing.log")])
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:日志不可读")), 1, lines)

    def test_antipattern_retire_rejects_missing_params(self):
        """retire 缺少签发人或理由时触发「antipattern:退役参数缺失」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo-ret-param"
            rc, lines = antipattern.retire(change, "R41", "verify:包络哈希不符", "", "静默达标")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:退役参数缺失")), 1, lines)

    def test_antipattern_retire_rejects_insufficient_quiet_runs(self):
        """retire 静默轮次不足 3 轮时触发「antipattern:静默期不足」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo-quiet"
            antipattern.report(change, logs=())
            antipattern.report(change, logs=())
            rc, lines = antipattern.retire(change, "R41", "verify:包络哈希不符", "审者乙", "尝试提前退役")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:静默期不足")), 1, lines)

    def test_antipattern_retire_rejects_ineffective_negative_test(self):
        """规则降级后负例仍 exit 0（未被测出）时触发「antipattern:退役负例失效」。"""
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            change = t / "openspec" / "changes" / "demo-neg"
            write_text(
                change / "acceptance" / "anti-patterns.tsv",
                "time\tchange\tr_id\tmode\trule_id\tcurrent_hits\ttotal_hits\tquiet_runs\n"
                "2026-12-13T00:00:00Z\tdemo-neg\tR41\tenforced\tdemo:假规则\t0\t0\t3\n",
            )
            write_text(
                t / "tests" / "test_dummy_neg.py",
                "import unittest\n\nclass TestDummyNeg(unittest.TestCase):\n"
                "    def test_always_passes(self):\n        self.assertTrue(True)\n",
            )
            rules_copy = t / "scripts" / "rules.tsv"
            write_text(
                rules_copy,
                "rule_id\tmodule\tnegative_test\n"
                "demo:假规则\tdemo.py\ttests.test_dummy_neg.TestDummyNeg.test_always_passes\n",
            )
            rc, lines = antipattern.retire(
                change, "R41", "demo:假规则", "审者乙", "尝试退役失效负例", rules_path=str(rules_copy)
            )
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:退役负例失效")), 1, lines)

    def test_antipattern_escalate_rejects_invalid_params(self):
        """escalate 目标面非法或理由为空时触发「antipattern:升层参数非法」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo-esc-param"
            rc, lines = antipattern.escalate(change, "R41", "verify:包络哈希不符", "prompt", "非法目标")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:升层参数非法")), 1, lines)

    def test_antipattern_escalate_rejects_insufficient_hits(self):
        """escalate 累计命中不足 2 次时触发「antipattern:命中不足升层」。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo-esc-hits"
            log = root / "one.log"
            write_text(log, "FAIL verify:r1 包络哈希不符：期望 a 实算 b [verify:包络哈希不符]\n")
            antipattern.report(change, logs=[str(log)])
            rc, lines = antipattern.escalate(change, "R41", "verify:包络哈希不符", "gate", "仅命中一次")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "antipattern:命中不足升层")), 1, lines)

    def test_verify_f_requires_valid_completion_report(self):
        """启用计划/完成期报告的变更在 verify f 缺 completion 字段时触发「verify:完成报告缺失」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=report_for())
            write_text(change / "plan.json", "{}\n")
            rc, lines = run_verify(change, "f")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "verify:完成报告缺失")), 1, lines)

    def test_verify_f_rejects_completion_hash_mismatch(self):
        """completion 指针 sha256 与完成期报告内容不符时触发「verify:完成报告哈希不符」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=report_for() + f"completion: acceptance/anti-patterns.tsv sha256={'0' * 64}\n")
            antipattern.report(change, logs=())
            rc, lines = run_verify(change, "f")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "verify:完成报告哈希不符")), 1, lines)

    def test_verify_f_rejects_completion_missing_change(self):
        """completion 报告内容第 2 列不含当前变更名时触发「verify:完成报告缺本变更」。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=report_for())
            rc_rep, _, digest = antipattern.report(change, logs=(), name="other-change")
            self.assertEqual(rc_rep, 0)
            round_file = change / "acceptance" / "verification" / "round-1.md"
            round_file.write_text(
                round_file.read_text(encoding="utf-8") + f"completion: acceptance/anti-patterns.tsv sha256={digest}\n",
                encoding="utf-8",
            )
            rc, lines = run_verify(change, "f")
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "verify:完成报告缺本变更")), 1, lines)

    def test_verify_f_accepts_valid_completion_report(self):
        """completion 存在、sha256 相符且含本变更记录时 verify f 放行并输出有效判决。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=report_for())
            rc_rep, _, digest = antipattern.report(change, logs=())
            self.assertEqual(rc_rep, 0)
            round_file = change / "acceptance" / "verification" / "round-1.md"
            round_file.write_text(
                round_file.read_text(encoding="utf-8") + f"completion: acceptance/anti-patterns.tsv sha256={digest}\n",
                encoding="utf-8",
            )
            rc, lines = run_verify(change, "f")
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.endswith("[verify:完成报告有效]") for line in lines), lines)

    def test_antipattern_cli_and_no_forbidden_imports(self):
        """antipattern.py 严禁导入 osmp/plan_compile/logical_view 且 CLI 子命令可运行。"""
        tree = ast.parse((SCRIPTS / "antipattern.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertTrue(imported.isdisjoint({"osmp", "plan_compile", "logical_view"}), imported)

        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "antipattern.py"), "coverage"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[antipattern:全量覆盖闭合]", proc.stdout)


if __name__ == "__main__":
    unittest.main()
