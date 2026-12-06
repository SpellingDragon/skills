"""规则登记的回归测试（05.2）：verify、anchors、constants、exempt 的逐条负例，加元门三条用例。

负例一律断言「以 FAIL 开头且行尾带该规则号」的判决行：降级只把 FAIL 改写成 PASS，
按行尾规则号取行才能把「被降级」与「另有红项」分开，也不靠消息正文的偶然子串。
夹具只触发被登记的那一判，故同一夹具里另有红项也不影响取行。

元门三条用例直接调用 checkcov.main()，夹具在临时目录里造规则表与模块。
负例名与 scripts/rules.tsv 的 negative_test 列逐一对应。
"""
import contextlib
import datetime
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import anchors  # noqa: E402
import checkcov  # noqa: E402
import constants  # noqa: E402
import exempt  # noqa: E402
import verify  # noqa: E402

HEADER = "rule_id\tmodule\tnegative_test\n"
FIXTURE_RULE = "fake:夹具之规"
FIXTURE_NEGATIVE = ("tests.test_registry_gates.TestRegistryGates"
                    ".test_registry_gates_fixture_rule_is_killed")
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}

ENVELOPE = """# 包络 r1

- changed: scripts/verify.py
- invariants:
  - a 一条不变量
- exclusions: 归档变更
- probe-budget: 3
- stop: a 有凭据

- a：validate.sh sub changes/01-gates → exit 0
"""

REPORT = """# round-1
verifier: 独立只读验证者（≠实施者）
scope: changes/01-gates
inputs: design 与 spec 原文
not-given: 上轮报告与 Ω 假设
envelope: acceptance/verification/envelope-1.md

commands:
```
bash validate.sh sub changes/01-gates → exit 0
```

frontier: 空
observations: 无
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
"""

COMMAND = "python3 -m unittest tests.test_x.TestX.test_ok tests.test_x.TestX.test_bad -v"
MARKS = "（正锚：test_ok）；负锚：test_bad；消费者锚：src/app.py#handler"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fail_lines(out, rule):
    """行尾带该规则号的全部 FAIL 行；负例据此判红，不看 PASS 行。"""
    tail = " [" + rule + "]"
    return [line for line in out.splitlines() if line.startswith("FAIL ") and line.endswith(tail)]


def run_main(module, *argv):
    """以给定参数直接调模块的 main()，返回 (退出码, 输出)。"""
    buffer, saved = io.StringIO(), sys.argv
    sys.argv = [module.__name__ + ".py", *argv]
    try:
        with contextlib.redirect_stdout(buffer):
            code = module.main()
    finally:
        sys.argv = saved
    return code, buffer.getvalue()


def verify_fixture(root, report=REPORT, envelope=ENVELOPE):
    """在临时根下铺 <根>/openspec/changes/demo 的报告与包络；envelope 为 None 时不写包络。"""
    change = Path(root) / "openspec" / "changes" / "demo"
    where = change / "acceptance" / "verification"
    where.mkdir(parents=True, exist_ok=True)
    write(where / "round-1.md", report)
    if envelope is not None:
        write(where / "envelope-1.md", envelope)
    return change


def anchors_fixture(root, text):
    """临时根下的域目录 + 消费者锚落点；仓库根为临时根。"""
    domain = Path(root) / "openspec" / "changes" / "01-demo"
    write(domain / "tasks.md", text)
    write(Path(root) / "src/app.py", "def handler():\n    return 1\n")
    return domain


def leaf(command=COMMAND, marks=MARKS):
    """一条叶行：验证命令后接锚注记。"""
    return f"- [ ] 1.1 写 X —— 验证：{command}{marks}\n"


def git(repo, *args):
    """只认本次命令给的作者；全局与系统配置置空，夹具不随环境漂移。"""
    proc = subprocess.run(["git", *args], cwd=repo, env=dict(os.environ, **GIT_ENV),
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败: {proc.stderr.strip()}")
    return proc


def exempt_fixture(root, body):
    """临时根下的域目录与 tasks.md；不初始化 git。"""
    domain = Path(root) / "openspec" / "changes" / "01-demo"
    write(domain / "tasks.md", body)
    return domain


def directive(day, offset=7, by="审者乙", reason="等待上游适配"):
    """相对当天的到期日；正数为将来。"""
    until = (day + datetime.timedelta(days=offset)).isoformat()
    return f'exempt:C5 until={until} by={by} reason="{reason}"'


def exempt_leaf(text, number="1.4"):
    """一条带豁免指令的叶形行；指令置于行尾。"""
    return f"- [ ] {number} 实现豁免时限 —— 验证：python3 -m unittest tests.test_x -v；{text}\n"


def verdict_module(rule, name="judge"):
    """夹具模块：一条带显式规则号的判决。"""
    return ("import verdict\n\n\n"
            f"def {name}(lines):\n"
            f'    return verdict.fail(lines, "fake:判红", "{rule}")\n')


def load(path):
    """按路径加载夹具模块；不进 sys.modules，避免与真模块互相污染。"""
    spec = importlib.util.spec_from_file_location("registry_gates_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestRegistryGates(unittest.TestCase):
    @contextlib.contextmanager
    def argv(self, *args):
        """临时换掉 sys.argv，退出时还原。"""
        saved = sys.argv
        sys.argv = list(args)
        try:
            yield
        finally:
            sys.argv = saved

    # ── 元门（checkcov）三条用例 ─────────────────────────────────────────

    def checkcov_fixture(self, module_text="# 无判决\n", rule=None, test=None):
        """临时脚本目录：一个夹具模块 fake.py 加一张表；rule 为空时表里只有表头。"""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        write(root / "scripts/fake.py", module_text)
        table = root / "scripts/rules.tsv"
        row = "" if rule is None else f"{rule}\tfake.py\t{test}\n"
        write(table, HEADER + row)
        return root, table

    def test_registry_gates_clean_run_passes(self):
        """夹具里全部判决已登记：降级探针测出、无未登记判决，exit 0。"""
        _, table = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                         FIXTURE_NEGATIVE)
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn(f"PASS {FIXTURE_RULE} 降级被测出 [checkcov:降级未被测出]", out.getvalue())

    def test_registry_gates_recovers_after_registration(self):
        """从表里删掉该行判红，登记回去恢复 exit 0。"""
        _, table = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                         FIXTURE_NEGATIVE)
        write(table, HEADER)
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 1, out.getvalue())
        self.assertEqual(len(fail_lines(out.getvalue(), "checkcov:判决未登记")), 1, out.getvalue())
        write(table, HEADER + f"{FIXTURE_RULE}\tfake.py\t{FIXTURE_NEGATIVE}\n")
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 0, out.getvalue())

    def test_registry_gates_flags_unregistered_rule(self):
        """引入一个引用出口而未入表的模块：判「判决未登记」红并点名该规则。"""
        root, table = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                            FIXTURE_NEGATIVE)
        write(root / "scripts/unlisted.py", verdict_module("旁证:未登记之规"))
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 1, out.getvalue())
        self.assertEqual(len(fail_lines(out.getvalue(), "checkcov:判决未登记")), 1, out.getvalue())
        self.assertIn("unlisted.py:旁证:未登记之规", out.getvalue())

    def test_registry_gates_fixture_rule_is_killed(self):
        """夹具规则的负例：该判决被降级放行时必须判红，元门三条用例据此才有探针。"""
        root, _ = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                        FIXTURE_NEGATIVE)
        lines = []
        self.assertEqual(load(root / "scripts/fake.py").judge(lines), 1, lines)

    # ── verify 的十七条 fail 规则 ────────────────────────────────────────

    def test_registry_gates_verify_requires_a_round(self):
        """f 阶段没有报告：判「无报告」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            change.mkdir(parents=True)
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:无报告")), 1, out)

    def test_registry_gates_verify_flags_duplicate_rounds(self):
        """两份报告同号：判「轮次重复」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp)
            write(change / "acceptance" / "verification" / "round-01.md", REPORT)
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:轮次重复")), 1, out)

    def test_registry_gates_verify_flags_missing_field(self):
        """报告缺 inputs 键：判「缺字段」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace("inputs: design 与 spec 原文\n", ""))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:缺字段")), 1, out)

    def test_registry_gates_verify_flags_dependent_verifier(self):
        """verifier 字样不含「独立」与「实施者」：判「verifier不独立」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(
                "verifier: 独立只读验证者（≠实施者）", "verifier: 只读验证者"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:verifier不独立")), 1, out)

    def test_registry_gates_verify_flags_empty_field(self):
        """scope 键后无值：判「字段为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(
                "scope: changes/01-gates", "scope:"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:字段为空")), 1, out)

    def test_registry_gates_verify_flags_placeholder_field(self):
        """scope 仍是尖括号占位符：判「字段占位符」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(
                "scope: changes/01-gates", "scope: <变更目录>"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:字段占位符")), 1, out)

    def test_registry_gates_verify_flags_empty_commands(self):
        """末轮 commands 块没有条目：判「命令无条目」红。"""
        block = "commands:\n```\nbash validate.sh sub changes/01-gates → exit 0\n```\n\n"
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(block, "commands:\n\n"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:命令无条目")), 1, out)

    def test_registry_gates_verify_flags_command_without_exit(self):
        """commands 有条目但不记 exit：判「命令缺exit」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(
                "bash validate.sh sub changes/01-gates → exit 0",
                "bash validate.sh sub changes/01-gates"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:命令缺exit")), 1, out)

    def test_registry_gates_verify_flags_envelope_missing_key(self):
        """包络缺 stop 键：判「包络缺键」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, envelope=ENVELOPE.replace("- stop: a 有凭据\n", ""))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:包络缺键")), 1, out)

    def test_registry_gates_verify_flags_uncovered_invariant(self):
        """包络第二条不变量无凭据：判「不变量无凭据」红。"""
        envelope = ENVELOPE.replace("  - a 一条不变量\n", "  - a 一条不变量\n  - b 另一条\n")
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, envelope=envelope)
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:不变量无凭据")), 1, out)

    def test_registry_gates_verify_flags_empty_envelope_pointer(self):
        """envelope 键后无值：判「包络指针为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(
                "envelope: acceptance/verification/envelope-1.md", "envelope:"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:包络指针为空")), 1, out)

    def test_registry_gates_verify_flags_unreadable_envelope(self):
        """包络指针在三个基准下都不存在：判「包络不可读」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, envelope=None, report=REPORT.replace(
                "envelope: acceptance/verification/envelope-1.md", "envelope: absent-9.md"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:包络不可读")), 1, out)

    def test_registry_gates_verify_flags_missing_observations(self):
        """observations 仍是占位符：判「observations缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(
                "observations: 无", "observations: <待填>"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:observations缺失")), 1, out)

    def test_registry_gates_verify_flags_missing_convergence(self):
        """convergence 少一个键：判「convergence缺键」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace(";observations=disposed", ""))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:convergence缺键")), 1, out)

    def test_registry_gates_verify_flags_nonempty_frontier(self):
        """f 阶段末轮 frontier 不是「空」：判「末轮frontier非空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace("frontier: 空", "frontier: 待定"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:末轮frontier非空")), 1, out)

    def test_registry_gates_verify_flags_blocked_verdict(self):
        """f 阶段末轮 verdict 不是「放行」：判「末轮verdict非放行」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace("verdict: 放行", "verdict: 打回"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:末轮verdict非放行")), 1, out)

    def test_registry_gates_verify_flags_unsatisfied_settling(self):
        """convergence 的值不合定序：判「末轮收敛未满足」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = verify_fixture(tmp, report=REPORT.replace("frontier=empty", "frontier=open"))
            code, out = run_main(verify, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "verify:末轮收敛未满足")), 1, out)

    # ── anchors 的十三条 fail 规则 ───────────────────────────────────────

    def test_registry_gates_anchors_flags_missing_tasks(self):
        """域目录没有 tasks.md：判「tasks缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = Path(tmp) / "openspec" / "changes" / "01-demo"
            domain.mkdir(parents=True)
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:tasks缺失")), 1, out)

    def test_registry_gates_anchors_flags_empty_command(self):
        """叶行没有验证命令：判「验证命令为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(command=""))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:验证命令为空")), 1, out)

    def test_registry_gates_anchors_flags_unsupported_command(self):
        """验证命令含命令替换，切段不支持：判「验证命令不支持」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(command="python3 -m unittest $(ls) -v"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:验证命令不支持")), 1, out)

    def test_registry_gates_anchors_flags_idle_command(self):
        """验证命令只有非运行器段：判「验证命令空转」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(command="echo test_ok test_bad"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:验证命令空转")), 1, out)

    def test_registry_gates_anchors_flags_missing_positive_anchor(self):
        """叶行缺正锚：判「正锚缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(marks="；负锚：test_bad；消费者锚：src/app.py#handler"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:正锚缺失")), 1, out)

    def test_registry_gates_anchors_flags_missing_negative_anchor(self):
        """叶行缺负锚：判「负锚缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(marks="（正锚：test_ok）；消费者锚：src/app.py#handler"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:负锚缺失")), 1, out)

    def test_registry_gates_anchors_flags_missing_consumer_anchor(self):
        """叶行缺消费者锚：判「消费者锚缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(marks="（正锚：test_ok）；负锚：test_bad"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:消费者锚缺失")), 1, out)

    def test_registry_gates_anchors_flags_anchor_absent_from_command(self):
        """负锚名不在验证命令里：判「锚不在命令」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(
                command="python3 -m unittest tests.test_x.TestX.test_ok -v"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:锚不在命令")), 1, out)

    def test_registry_gates_anchors_flags_malformed_consumer(self):
        """消费者锚不是「路径#记号」：判「消费者锚格式」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(
                marks="（正锚：test_ok）；负锚：test_bad；消费者锚：src/app.py"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:消费者锚格式")), 1, out)

    def test_registry_gates_anchors_flags_absent_consumer_path(self):
        """消费者锚的路径在仓库根下不存在：判「消费者锚路径不存在」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf(
                marks="（正锚：test_ok）；负锚：test_bad；消费者锚：src/missing.py#handler"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:消费者锚路径不存在")), 1, out)

    def test_registry_gates_anchors_flags_test_file_consumer(self):
        """消费者锚指向测试文件：判「消费者锚指向测试」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp) / "tests/test_app.py", "handler = 1\n")
            domain = anchors_fixture(tmp, leaf(
                marks="（正锚：test_ok）；负锚：test_bad；消费者锚：tests/test_app.py#handler"))
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:消费者锚指向测试")), 1, out)

    def test_registry_gates_anchors_flags_absent_consumer_token(self):
        """消费者锚的记号不在该文件里：判「消费者锚记号缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = anchors_fixture(tmp, leaf())
            write(Path(tmp) / "src/app.py", "def other():\n    return 1\n")
            code, out = run_main(anchors, "domain", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:消费者锚记号缺失")), 1, out)

    def test_registry_gates_anchors_flags_leaf_row_in_top(self):
        """一级 tasks 混入叶形行：判「顶层混入叶行」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            write(change / "tasks.md", "- [ ] 02.1 混入 —— 验证：bash x\n")
            code, out = run_main(anchors, "top", str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "anchors:顶层混入叶行")), 1, out)

    # ── constants 的三条 fail 规则 ──────────────────────────────────────

    def test_registry_gates_constants_flags_undefined_reference(self):
        """只有 [K3] 引用没有定义：判「未定义引用」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "tasks.md", "- 实现见 [K3]\n")
            code, out = run_main(constants, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "constants:未定义引用")), 1, out)

    def test_registry_gates_constants_flags_duplicate_definition(self):
        """同一 [K1] 两处定义：判「重复定义」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md", "- [K1] 上限 ≔ 30\n")
            write(change / "specs/gates/spec.md", "- [K1] 上限 ≔ 30\n")
            code, out = run_main(constants, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "constants:重复定义")), 1, out)

    def test_registry_gates_constants_flags_literal_outside_definition(self):
        """定义点的值在别处作为完整 token 出现：判「字面值外泄」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "design.md", "- [K1] 上限 ≔ 30\n")
            write(change / "tasks.md", "- 实现：轮询间隔写成 30 秒\n")
            code, out = run_main(constants, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "constants:字面值外泄")), 1, out)

    # ── exempt 的六条 fail 规则 ─────────────────────────────────────────

    def test_registry_gates_exempt_flags_missing_tasks(self):
        """域目录没有 tasks.md：判「tasks缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = Path(tmp) / "openspec" / "changes" / "01-demo"
            domain.mkdir(parents=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exempt.check(domain)
            self.assertEqual(len(fail_lines(out.getvalue(), "exempt:tasks缺失")), 1, out.getvalue())

    def test_registry_gates_exempt_flags_malformed_directive(self):
        """到期日不是 YYYY-MM-DD：判「指令格式不合」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            domain = exempt_fixture(tmp, exempt_leaf(
                'exempt:C5 until=2026/12/06 by=审者乙 reason="等待上游适配"'))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exempt.check(domain)
            self.assertEqual(len(fail_lines(out.getvalue(), "exempt:指令格式不合")), 1, out.getvalue())

    def test_registry_gates_exempt_flags_expired_directive(self):
        """到期日早于当天：判「已过期」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = exempt_fixture(tmp, exempt_leaf(directive(day, -1)))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exempt.check(domain, today=day)
            self.assertEqual(len(fail_lines(out.getvalue(), "exempt:已过期")), 1, out.getvalue())

    def test_registry_gates_exempt_flags_overlong_horizon(self):
        """期限超过 30 天：判「期限超过上限」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = exempt_fixture(tmp, exempt_leaf(directive(day, 31)))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exempt.check(domain, today=day)
            self.assertEqual(len(fail_lines(out.getvalue(), "exempt:期限超过上限")), 1,
                             out.getvalue())

    def test_registry_gates_exempt_flags_unverifiable_author(self):
        """目录不在 git 仓内，签发人无从核对：判「签发人无法核对」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = exempt_fixture(tmp, exempt_leaf(directive(day)))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exempt.check(domain, today=day)
            self.assertEqual(len(fail_lines(out.getvalue(), "exempt:签发人无法核对")), 1,
                             out.getvalue())

    def test_registry_gates_exempt_flags_self_issued(self):
        """签发人就是该行的提交作者：判「签发人即作者」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = exempt_fixture(tmp, exempt_leaf(directive(day, by="作者甲")))
            git(tmp, "init", "-q")
            git(tmp, "add", "-A")
            git(tmp, "-c", "user.name=作者甲", "-c", "user.email=jia@example.com",
                "commit", "-q", "-m", "tasks")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exempt.check(domain, today=day)
            self.assertEqual(len(fail_lines(out.getvalue(), "exempt:签发人即作者")), 1,
                             out.getvalue())


if __name__ == "__main__":
    unittest.main()
