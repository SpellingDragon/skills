"""判决登记的回归测试（05.3）：claims、closure、leaf、补锚脚本的逐条负例，加元门四条用例。

负例一律断言「以 FAIL 开头且行尾带该规则号」的判决行：降级只把 FAIL 改写成 PASS，
按行尾规则号取行才能把「被降级」与「另有红项」分开，也不靠消息正文的偶然子串。
夹具只触发被登记的那一判，故同一夹具里另有红项也不影响取行。

元门四条用例直接调用 checkcov.main()，夹具在临时目录里造规则表与模块。
负例名与 scripts/rules.tsv 的 negative_test 列逐一对应。
"""
import contextlib
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import checkcov  # noqa: E402
import claims  # noqa: E402
import closure  # noqa: E402
import leaf  # noqa: E402

HEADER = "rule_id\tmodule\tnegative_test\n"
FIXTURE_RULE = "fake:夹具之规"
FIXTURE_NEGATIVE = ("tests.test_registry_flow.TestRegistryFlow"
                    ".test_registry_flow_fixture_rule_is_killed")

CLAIMS_HEAD = "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\n"
CLOSURE_HEAD = ("leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\tpost_disk"
                "\tpost_memory\tpost_retry\trecovery_anchor\tderived\n")
DERIVED_HEAD = "structure\tauthority\tinvalidated_by\trebuilt_by\tevidence_file\n"
LEDGER_HEAD = "time\tdomain\tleaf\tcwd\tcommand\texit\tsummary\ttree\n"
CONSUMER_HEAD = "leaf_id\tconsumer\tevidence\n"
ANCHOR_HEAD = "leaf_id\te2e_anchor\tfailure_anchor\n"
BACKFILL_COMMAND = ("python3 -m unittest tests.test_sample.TestSample.test_ok "
                    "tests.test_sample.TestSample.test_bad -v")

UNITTEST_COMMAND = "python3 -m unittest tests/test_sample.py -v"
TEST_FILE = ("import unittest\n\n\nclass TestSample(unittest.TestCase):\n"
             "    def test_ok(self):\n        self.assertTrue(True)\n\n"
             "    def test_bad(self):\n        self.assertTrue(False)\n")
RED_LOG = ("FAIL: test_bad (tests.test_sample.TestSample.test_bad)\n"
           "AssertionError: False is not true\n\nfailed\n")

CLOSURE_TASKS = ("- [ ] 1.1 接线 —— 写面：skills/entry.py 读入口 —— 验证：python3 -m unittest tests/test_entry.py\n"
                 "- [ ] 1.2 更新 docs/guide.md —— 验证：test -f docs/guide.md\n")
CLOSURE_ROW = ("1.1\tskills/entry.py\topen_tier\ttest_open_tier_commit_recovery"
               "\ttest_open_tier_commit_failure_keeps_disk_consistent\t写失败不留半段"
               "\t失败释放全部资源\t重试与重开一致\ttest_open_tier_reopen_consistent\ttierIndex\n")
DERIVED_ROW = "tierIndex\tjournal.kv\tinvalidate\trebuild\tskills/entry.py\n"
ENTRY_PY = ("class TierIndex:\n"
            "    def invalidate(self):\n"
            "        pass\n"
            "    def rebuild(self):\n"
            "        pass\n\n\n"
            "def open_tier():\n"
            "    return TierIndex()\n\n\n"
            "def _helper_only():\n"
            "    return None\n\n\n"
            "def run_tier():\n"
            "    return open_tier()\n")
TEST_ENTRY_PY = ("import unittest\n\n"
                 "from skills.entry import _helper_only, open_tier\n\n\n"
                 "class TestTier(unittest.TestCase):\n"
                 "    def test_open_tier_commit_recovery(self):\n"
                 "        result = open_tier()\n"
                 "        _helper_only()\n"
                 "        self.assertIsNotNone(result)\n\n"
                 "    def test_open_tier_commit_failure_keeps_disk_consistent(self):\n"
                 "        open_tier()\n\n"
                 "    def test_open_tier_reopen_consistent(self):\n"
                 "        open_tier()\n")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fail_lines(out, rule):
    """行尾带该规则号的全部 FAIL 行；负例据此判红，不看 PASS 行。"""
    tail = " [" + rule + "]"
    return [line for line in out.splitlines() if line.startswith("FAIL ") and line.endswith(tail)]


def run_main(module, *argv, env=None):
    """以给定参数直接调模块的 main()，返回 (退出码, 输出)；env 为临时环境变量。"""
    buffer, saved = io.StringIO(), sys.argv
    sys.argv = [module.__name__ + ".py", *argv]
    marks = {}
    for key, value in (env or {}).items():
        marks[key] = os.environ.get(key)
        os.environ[key] = str(value)
    try:
        with contextlib.redirect_stdout(buffer):
            code = module.main()
    finally:
        sys.argv = saved
        for key, value in marks.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return code, buffer.getvalue()


def load_backfill():
    """按路径加载带连字符的补锚脚本；不进 sys.modules，避免与真模块互相污染。"""
    spec = importlib.util.spec_from_file_location("registry_flow_backfill",
                                                  SCRIPTS / "backfill-anchors.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backfill = load_backfill()


def verdict_module(rule, name="judge"):
    """夹具模块：一条带显式规则号的判决。"""
    return ("import verdict\n\n\n"
            f"def {name}(lines):\n"
            f'    return verdict.fail(lines, "fake:判红", "{rule}")\n')


def load(path):
    spec = importlib.util.spec_from_file_location("registry_flow_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def claims_row(tag="C1", kind="MUST", state="pending", leaf="01-dom#1.1", test="-",
               command="-", red_log="-", mutation="-", require="-", forbid="-"):
    """一行 claims 登记：列序与表头一致。"""
    return "\t".join([tag, kind, "s", state, leaf, test, command, red_log, mutation,
                      require, forbid]) + "\n"


def claims_fixture(root, rows, spec="### Requirement: R [C1]\n", tasks="- [ ] 1.1 写 X —— 验证：true\n"):
    """临时根下的演示变更：spec 带 [C1]、叶行在场、源码与测试文件各一。"""
    change = root / "openspec" / "changes" / "demo"
    write(change / "specs/x/spec.md", spec)
    write(change / "changes" / "01-dom" / "tasks.md", tasks)
    write(change / "acceptance" / "claims.tsv", CLAIMS_HEAD + "".join(rows))
    write(change / "acceptance" / "red.log", RED_LOG)
    write(root / "src" / "marker.txt", "MAGIC\n")
    write(root / "tests" / "test_sample.py", TEST_FILE)
    return change


def closure_fixture(root, tasks=CLOSURE_TASKS, rows=None, derived=None,
                    entry=ENTRY_PY, test_entry=TEST_ENTRY_PY):
    """临时根下的演示变更：闭包账、派生账、Python 生产模块与测试。"""
    change = root / "openspec" / "changes" / "demo"
    write(change / "tasks.md", tasks)
    write(change / "acceptance" / "closure.tsv", CLOSURE_HEAD + "".join([CLOSURE_ROW] if rows is None else rows))
    write(change / "acceptance" / "derived.tsv", DERIVED_HEAD + "".join([DERIVED_ROW] if derived is None else derived))
    write(root / "skills" / "entry.py", entry)
    write(root / "tests" / "test_entry.py", test_entry)
    write(root / "docs" / "guide.md", "guide\n")
    return change


def leaf_fixture(root, tasks, name="01-dom"):
    """临时变更下的一个域：返回 (变更目录, 域目录)。"""
    change = root / "openspec" / "changes" / "demo"
    domain = change / "changes" / name
    write(domain / "tasks.md", tasks)
    return change, domain


def ledger_row(leaf_id, cwd, command="true", exit_code="0", tree="stale-tree", domain="01-dom"):
    """一条凭据行：八列与台账表头一致。"""
    return "\t".join(["2026-12-06T00:00:00", domain, leaf_id, str(cwd), command, exit_code,
                      "OK", tree]) + "\n"


def backfill_fixture(root, tasks, closure_rows=None, consumer_rows=(), anchor_rows=None):
    """补锚夹具：域目录 + 消费者表（可选补锚输入表）；返回 (域, 消费者表, 补锚表)。"""
    domain = root / "openspec" / "changes" / "t" / "changes" / "01-demo"
    write(domain / "tasks.md", tasks)
    if closure_rows is not None:
        write(domain / "acceptance" / "closure.tsv", ANCHOR_HEAD + "".join(closure_rows))
    consumers = root / "consumers.tsv"
    write(consumers, CONSUMER_HEAD + "".join(consumer_rows))
    anchors = root / "anchors.tsv"
    if anchor_rows is not None:
        write(anchors, "leaf_id\te2e_anchor\tfailure_anchor\tevidence\n" + "".join(anchor_rows))
    write(root / "src" / "app.py", "def handler():\n    return 1\n")
    return domain, consumers, anchors


class TestRegistryFlow(unittest.TestCase):
    @contextlib.contextmanager
    def argv(self, *args):
        """临时换掉 sys.argv，退出时还原。"""
        saved = sys.argv
        sys.argv = list(args)
        try:
            yield
        finally:
            sys.argv = saved

    # ── 元门（checkcov）四条用例 ────────────────────────────────────────

    def checkcov_fixture(self, module_text="# 无判决\n", rule=None, test=None):
        """临时脚本目录：一个夹具模块 fake.py 加一张表；rule 为空时表里只有表头。"""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        write(root / "scripts" / "fake.py", module_text)
        table = root / "scripts" / "rules.tsv"
        row = "" if rule is None else f"{rule}\tfake.py\t{test}\n"
        write(table, HEADER + row)
        return root, table

    def test_registry_flow_clean_run_passes(self):
        """夹具里全部判决已登记：降级探针测出、无未登记判决，exit 0。"""
        _, table = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                         FIXTURE_NEGATIVE)
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn(f"PASS {FIXTURE_RULE} 降级被测出 [checkcov:降级未被测出]", out.getvalue())

    def test_registry_flow_recovers_after_registration(self):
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

    def test_registry_flow_flags_unregistered_rule(self):
        """引入一个引用出口而未入表的模块：判「判决未登记」红并点名该规则。"""
        root, table = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                            FIXTURE_NEGATIVE)
        write(root / "scripts" / "unlisted.py", verdict_module("旁证:未登记之规"))
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 1, out.getvalue())
        self.assertEqual(len(fail_lines(out.getvalue(), "checkcov:判决未登记")), 1, out.getvalue())
        self.assertIn("unlisted.py:旁证:未登记之规", out.getvalue())

    def test_registry_flow_requires_rule(self):
        """没有规则号的判决无从登记：判「判决未登记」红并点名「判决无规则号」。"""
        module = verdict_module(FIXTURE_RULE) + (
            "\n\ndef bare(lines):\n"
            '    return verdict.fail(lines, f"fake:无号 {lines}")\n')
        _, table = self.checkcov_fixture(module, FIXTURE_RULE, FIXTURE_NEGATIVE)
        out = io.StringIO()
        with self.argv("checkcov.py", str(table)), contextlib.redirect_stdout(out):
            code = checkcov.main()
        self.assertEqual(code, 1, out.getvalue())
        self.assertEqual(len(fail_lines(out.getvalue(), "checkcov:判决未登记")), 1, out.getvalue())
        self.assertIn("判决无规则号", out.getvalue())

    def test_registry_flow_fixture_rule_is_killed(self):
        """夹具规则的负例：该判决被降级放行时必须判红，元门用例据此才有探针。"""
        root, _ = self.checkcov_fixture(verdict_module(FIXTURE_RULE), FIXTURE_RULE,
                                        FIXTURE_NEGATIVE)
        lines = []
        self.assertEqual(load(root / "scripts" / "fake.py").judge(lines), 1, lines)

    # ── claims 的二十九条 fail 规则 ──────────────────────────────────────
    # 每条只触发被登记的那一判：其余红项照常出现，断言只按行尾规则号取行。

    def test_registry_flow_claims_flags_missing_table(self):
        """变更目录没有 acceptance/claims.tsv：判「缺表」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            write(change / "specs/x/spec.md", "### Requirement: R [C1]\n")
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:缺表")), 1, out)

    def test_registry_flow_claims_flags_bad_header(self):
        """claims.tsv 表头不合：判「表头」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [])
            write(change / "acceptance" / "claims.tsv", "id\tkind\nC1\tMUST\n")
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:表头")), 1, out)

    def test_registry_flow_claims_flags_duplicate_id(self):
        """同一个 id 登记两次：判「id唯一」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(), claims_row()])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:id唯一")), 1, out)

    def test_registry_flow_claims_flags_unregistered_claim(self):
        """spec 里的 [C2] 未登记：判「未登记」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row()],
                                    spec="### Requirement: R [C1]\n### Requirement: S [C2]\n")
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:未登记")), 1, out)

    def test_registry_flow_claims_flags_dangling_id(self):
        """登记了 spec 里不存在的 C2：判「悬空id」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(), claims_row(tag="C2")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:悬空id")), 1, out)

    def test_registry_flow_claims_flags_spec_without_ids(self):
        """spec 里没有任何 [Cn]：判「spec无编号」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [], spec="### Requirement: 无编号\n")
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:spec无编号")), 1, out)

    def test_registry_flow_claims_flags_bad_kind(self):
        """kind 不是 MUST/MUST-NOT：判「kind非法」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(kind="SHOULD")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:kind非法")), 1, out)

    def test_registry_flow_claims_flags_bad_leaf_format(self):
        """pending 的 leaf 缺 '<domain>#<N.M>' 形态：判「leaf格式」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(leaf="01-dom")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:leaf格式")), 1, out)

    def test_registry_flow_claims_flags_unexempted_pending(self):
        """f 阶段仍有 pending 且无有效豁免：判「待定未豁免」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row()])
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:待定未豁免")), 1, out)

    def test_registry_flow_claims_flags_missing_pending_leaf(self):
        """pending 指向的叶行不存在：判「叶引用缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(leaf="01-dom#9.9")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:叶引用缺失")), 1, out)

    def test_registry_flow_claims_flags_bad_state(self):
        """state 不是 red/green/pending：判「state非法」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="blue")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:state非法")), 1, out)

    def test_registry_flow_claims_flags_stale_red_row(self):
        """f 阶段仍有 red 行：判「声明过时」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="red")])
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:声明过时")), 1, out)

    def test_registry_flow_claims_flags_missing_command(self):
        """green 行的 command 与 test 都是 '-'：判「缺命令」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:缺命令")), 1, out)

    def test_registry_flow_claims_flags_leaf_without_command(self):
        """f 阶段叶行没有验证命令，无从核对一致性：判「叶行无验证」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(
                Path(tmp),
                [claims_row(state="green", leaf="01-dom#1.1", test="test_ok",
                            command=UNITTEST_COMMAND, red_log="acceptance/red.log")],
                tasks="- [ ] 1.1 写 X —— 验证：\n")
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:叶行无验证")), 1, out)

    def test_registry_flow_claims_flags_command_mismatch(self):
        """登记的命令与叶验证命令不一致：判「命令不一致」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(
                Path(tmp),
                [claims_row(state="green", leaf="01-dom#1.1", test="test_ok",
                            command="echo " + UNITTEST_COMMAND, red_log="acceptance/red.log")])
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:命令不一致")), 1, out)

    def test_registry_flow_claims_flags_unjudgeable_command(self):
        """命令含命令替换，运行器不可判：判「不可判」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_ok",
                                                           command="python3 -m unittest $(ls)")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:不可判")), 1, out)

    def test_registry_flow_claims_flags_idle_command(self):
        """运行器事件流里没有点名的用例：判「空转」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_absent",
                                                           command=UNITTEST_COMMAND)])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:空转")), 1, out)

    def test_registry_flow_claims_flags_undeclared_case(self):
        """点名的用例未在测试文件里声明：判「用例未声明」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_absent",
                                                           command=UNITTEST_COMMAND)])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:用例未声明")), 1, out)

    def test_registry_flow_claims_flags_red_not_red(self):
        """声明 red 而命令实际通过：判「红未红」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="red", leaf="-", test="test_ok",
                                                           command=UNITTEST_COMMAND,
                                                           red_log="acceptance/red.log")])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:红未红")), 1, out)

    def test_registry_flow_claims_flags_missing_red_log(self):
        """red 行没有红日志：判「红日志缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="red", leaf="-", test="test_bad",
                                                           command=UNITTEST_COMMAND)])
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:红日志缺失")), 1, out)

    def test_registry_flow_claims_flags_red_log_without_marker(self):
        """红日志不含失败标记：判「红日志无标记」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="red", leaf="-", test="test_bad",
                                                           command=UNITTEST_COMMAND,
                                                           red_log="acceptance/red.log")])
            write(change / "acceptance" / "red.log", "运行通过，无异常\n")
            code, out = run_main(claims, str(change), "s5")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:红日志无标记")), 1, out)

    def test_registry_flow_claims_flags_green_but_red(self):
        """f 阶段声明 green 而命令实际失败：判「绿却红」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_bad",
                                                           command=UNITTEST_COMMAND,
                                                           red_log="acceptance/red.log")])
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:绿却红")), 1, out)

    def test_registry_flow_claims_flags_missing_final_red_log(self):
        """f 阶段的 green 行没有红日志：判「缺红日志」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_ok",
                                                           command=UNITTEST_COMMAND)])
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:缺红日志")), 1, out)

    def test_registry_flow_claims_flags_missing_require(self):
        """require 记号不在 src 里：判「require缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = claims_fixture(root, [claims_row(state="green", leaf="-", test="test_ok",
                                                      command=UNITTEST_COMMAND,
                                                      red_log="acceptance/red.log",
                                                      require="ABSENT_MARK")])
            code, out = run_main(claims, str(change), "f", env={"CLAIMS_SRC": str(root / "src")})
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:require缺失")), 1, out)

    def test_registry_flow_claims_flags_require_without_test_path(self):
        """require 在场但命令没有测试路径：判「require无路径」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "test_sample.py", TEST_FILE)
            change = claims_fixture(root, [claims_row(state="green", leaf="-", test="test_ok",
                                                      command="python3 -m unittest test_sample -v",
                                                      red_log="acceptance/red.log",
                                                      require="MAGIC")])
            code, out = run_main(claims, str(change), "f", env={"CLAIMS_SRC": str(root / "src")})
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:require无路径")), 1, out)

    def test_registry_flow_claims_flags_require_not_asserted(self):
        """require 在场但没进断言文件：判「require未进断言」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = claims_fixture(root, [claims_row(state="green", leaf="-", test="test_ok",
                                                      command=UNITTEST_COMMAND,
                                                      red_log="acceptance/red.log",
                                                      require="MAGIC")])
            code, out = run_main(claims, str(change), "f", env={"CLAIMS_SRC": str(root / "src")})
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:require未进断言")), 1, out)

    def test_registry_flow_claims_flags_forbid_present(self):
        """forbid 记号仍在 src 里：判「forbid在场」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = claims_fixture(root, [claims_row(state="green", leaf="-", test="test_ok",
                                                      command=UNITTEST_COMMAND,
                                                      red_log="acceptance/red.log",
                                                      forbid="MAGIC")])
            code, out = run_main(claims, str(change), "f", env={"CLAIMS_SRC": str(root / "src")})
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:forbid在场")), 1, out)

    def test_registry_flow_claims_flags_mutation_touching_tests(self):
        """变异补丁改测试断言文件：判「变异体检」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_ok",
                                                           command=UNITTEST_COMMAND,
                                                           red_log="acceptance/red.log",
                                                           mutation="acceptance/mutations/C1.diff")])
            write(change / "acceptance" / "mutations" / "C1.diff",
                  "--- a/tests/test_sample.py\n+++ b/tests/test_sample.py\n@@ -1 +1 @@\n-x\n+y\n")
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:变异体检")), 1, out)

    def test_registry_flow_claims_flags_uncaught_mutation(self):
        """变异补丁应用后命令仍通过：判「变异未击杀」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = claims_fixture(Path(tmp), [claims_row(state="green", leaf="-", test="test_ok",
                                                           command=UNITTEST_COMMAND,
                                                           red_log="acceptance/red.log",
                                                           mutation="acceptance/mutations/C1.diff")])
            write(change / "acceptance" / "mutations" / "C1.diff",
                  "--- a/src/marker.txt\n+++ b/src/marker.txt\n@@ -1 +1 @@\n-MAGIC\n+OTHER\n")
            code, out = run_main(claims, str(change), "f")
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "claims:变异未击杀")), 1, out)

    # ── closure 的二十八条 fail 规则 ─────────────────────────────────────

    def test_registry_flow_closure_rejects_outside_change_dir(self):
        """change-dir 不在 <repo>/openspec/changes/ 下：判「位置不合」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "demo"
            write(change / "tasks.md", CLOSURE_TASKS)
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:位置不合")), 1, out)

    def test_registry_flow_closure_flags_missing_tasks(self):
        """变更目录没有 tasks.md：判「tasks缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            change.mkdir(parents=True)
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:tasks缺失")), 1, out)

    def test_registry_flow_closure_flags_bad_header(self):
        """closure.tsv 表头不合：判「表头」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp))
            write(change / "acceptance" / "closure.tsv", "leaf_id\tentry_file\n1.1\ta.py\n")
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:表头")), 1, out)

    def test_registry_flow_closure_flags_column_count(self):
        """closure.tsv 某行列数不足：判「列数」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp))
            write(change / "acceptance" / "closure.tsv", CLOSURE_HEAD + "1.1\t skills/entry.py\n")
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:列数")), 1, out)

    def test_registry_flow_closure_flags_duplicate_leaf(self):
        """tasks.md 里同一叶号两行：判「叶号重复」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            tasks = CLOSURE_TASKS + "- [ ] 1.1 重复 —— 验证：true\n"
            change = closure_fixture(Path(tmp), tasks=tasks)
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:叶号重复")), 1, out)

    def test_registry_flow_closure_flags_unknown_leaf(self):
        """闭包账里的叶号在 tasks.md 里不存在：判「叶号不存在」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace("1.1\t", "9.9\t", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:叶号不存在")), 1, out)

    def test_registry_flow_closure_flags_duplicate_row(self):
        """同一叶在闭包账里登记两条：判「条重复」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW, CLOSURE_ROW])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:条重复")), 1, out)

    def test_registry_flow_closure_flags_missing_product_leaf(self):
        """产品叶没有闭包账：判「产品叶缺账」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace("1.1\t", "1.2\t", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:产品叶缺账")), 1, out)

    def test_registry_flow_closure_flags_empty_structure(self):
        """派生账的结构名为空：判「派生结构为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=["\tjournal.kv\tinvalidate\trebuild\tskills/entry.py\n"])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:派生结构为空")), 1, out)

    def test_registry_flow_closure_flags_duplicate_structure(self):
        """同一结构登记两条派生账：判「派生重复」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=[DERIVED_ROW, DERIVED_ROW])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:派生重复")), 1, out)

    def test_registry_flow_closure_flags_empty_authority(self):
        """派生账的 authority 为空：判「权威为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=["tierIndex\t\tinvalidate\trebuild\tskills/entry.py\n"])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:权威为空")), 1, out)

    def test_registry_flow_closure_flags_duplicate_authority(self):
        """两个结构声明同一个 authority：判「权威重复」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=[
                DERIVED_ROW, "otherIndex\tjournal.kv\tinvalidate\trebuild\tskills/entry.py\n"])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:权威重复")), 1, out)

    def test_registry_flow_closure_flags_missing_evidence(self):
        """派生账的 evidence_file 不存在：判「证据文件缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=[
                "tierIndex\tjournal.kv\tinvalidate\trebuild\tskills/absent.py\n"])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:证据文件缺失")), 1, out)

    def test_registry_flow_closure_flags_empty_derived_field(self):
        """派生账的 invalidated_by 为空：判「派生字段为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=["tierIndex\tjournal.kv\t-\trebuild\tskills/entry.py\n"])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:派生字段为空")), 1, out)

    def test_registry_flow_closure_flags_undeclared_derived_field(self):
        """派生账的 rebuilt_by 在证据文件里未声明：判「派生字段未声明」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), derived=[
                "tierIndex\tjournal.kv\tinvalidate\tMissingRebuild\tskills/entry.py\n"])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:派生字段未声明")), 1, out)

    def test_registry_flow_closure_flags_ambiguous_anchor(self):
        """e2e_anchor 指向不存在的测试：判「锚不唯一」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace(
                "test_open_tier_commit_recovery", "TestAbsentE2E", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:锚不唯一")), 1, out)

    def test_registry_flow_closure_flags_test_entry_file(self):
        """entry_file 指测试文件：判「入口指测试」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace(
                "skills/entry.py", "tests/test_entry.py", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:入口指测试")), 1, out)

    def test_registry_flow_closure_flags_non_source_entry(self):
        """entry_file 不是 Go/Py/Rs：判「入口非源码」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace(
                "skills/entry.py", "docs/guide.md", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:入口非源码")), 1, out)

    def test_registry_flow_closure_flags_missing_entry_file(self):
        """entry_file 在仓库里不存在：判「入口缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace(
                "skills/entry.py", "skills/absent.py", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:入口缺失")), 1, out)

    def test_registry_flow_closure_flags_empty_entry_symbol(self):
        """entry_symbol 为空：判「入口符号为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace("\topen_tier\t", "\t-\t", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:入口符号为空")), 1, out)

    def test_registry_flow_closure_flags_undeclared_entry_symbol(self):
        """entry_symbol 在入口文件里未声明：判「入口符号未声明」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace("\topen_tier\t", "\tMissingEntry\t", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:入口符号未声明")), 1, out)

    def test_registry_flow_closure_flags_test_only_entry_symbol(self):
        """entry_symbol 只被测试引用：判「入口仅测试可达」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp), rows=[CLOSURE_ROW.replace("\topen_tier\t", "\t_helper_only\t", 1)])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:入口仅测试可达")), 1, out)

    def test_registry_flow_closure_flags_e2e_without_reference(self):
        """e2e 测试体不引用 entry_symbol：判「e2e未引用」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            body = TEST_ENTRY_PY.replace("        result = open_tier()", "        result = TestTier()")
            change = closure_fixture(Path(tmp), test_entry=body)
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:e2e未引用")), 1, out)

    def test_registry_flow_closure_flags_empty_post_condition(self):
        """post_disk 为空：判「后置为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            row = CLOSURE_ROW.replace("\t写失败不留半段\t", "\t-\t", 1)
            change = closure_fixture(Path(tmp), rows=[row])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:后置为空")), 1, out)

    def test_registry_flow_closure_flags_empty_recovery_anchor(self):
        """recovery_anchor 为空：判「恢复锚为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            row = CLOSURE_ROW.replace("\ttest_open_tier_reopen_consistent\t", "\t-\t", 1)
            change = closure_fixture(Path(tmp), rows=[row])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:恢复锚为空")), 1, out)

    def test_registry_flow_closure_flags_missing_recovery_anchor(self):
        """recovery_anchor 既不是测试也不是生产符号：判「恢复锚缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            row = CLOSURE_ROW.replace("\ttest_open_tier_reopen_consistent\t", "\tTestAbsentRecovery\t", 1)
            change = closure_fixture(Path(tmp), rows=[row])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:恢复锚缺失")), 1, out)

    def test_registry_flow_closure_flags_unregistered_derived(self):
        """闭包账引用了未登记的派生结构：判「派生未登记」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            row = CLOSURE_ROW.replace("\ttierIndex\n", "\ttierIndex,MissingIndex\n", 1)
            change = closure_fixture(Path(tmp), rows=[row])
            code, out = run_main(closure, str(change))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:派生未登记")), 1, out)

    def test_registry_flow_closure_flags_unreadable_table(self):
        """闭包账不可读，顶层兜底：判「异常」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = closure_fixture(Path(tmp))
            table = change / "acceptance" / "closure.tsv"
            table.chmod(0)
            try:
                proc = subprocess.run([sys.executable, str(SCRIPTS / "closure.py"), str(change)],
                                      capture_output=True, text=True)
            finally:
                table.chmod(stat.S_IRUSR | stat.S_IWUSR)
            out = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 1, out)
            self.assertEqual(len(fail_lines(out, "closure:异常")), 1, out)

    # ── leaf 的八条 fail 规则 ────────────────────────────────────────────

    def test_registry_flow_leaf_flags_missing_tasks(self):
        """域目录没有 tasks.md：判「tasks缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = root / "openspec" / "changes" / "demo" / "changes" / "01-dom"
            domain.mkdir(parents=True)
            code, out = run_main(leaf, "done", str(domain), "1.1", "--cwd", str(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:tasks缺失")), 1, out)

    def test_registry_flow_leaf_flags_duplicate_leaf_row(self):
        """同一叶号在 tasks.md 里出现两行：判「叶行重复」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = leaf_fixture(Path(tmp), "- [ ] 1.1 A —— 验证：true\n- [ ] 1.1 B —— 验证：true\n")
            code, out = run_main(leaf, "done", str(domain), "1.1", "--cwd", tmp)
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:叶行重复")), 1, out)

    def test_registry_flow_leaf_flags_missing_command(self):
        """叶行没有验证命令：判「无验证命令」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            _, domain = leaf_fixture(Path(tmp), "- [ ] 1.1 A —— 验证：\n")
            code, out = run_main(leaf, "done", str(domain), "1.1", "--cwd", tmp)
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:无验证命令")), 1, out)

    def test_registry_flow_leaf_flags_failed_verification(self):
        """验证命令非 0：判「验证未过」红并留失败凭据。"""
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = leaf_fixture(Path(tmp), "- [ ] 1.1 A —— 验证（非测试）：test -f absent.txt\n")
            code, out = run_main(leaf, "done", str(domain), "1.1", "--cwd", tmp)
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:验证未过")), 1, out)
            self.assertTrue((change / "acceptance" / "ledger.tsv").is_file())

    def test_registry_flow_leaf_flags_absent_cwd(self):
        """--cwd 指向不存在的目录：判「目录缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, domain = leaf_fixture(root, "- [ ] 1.1 A —— 验证：true\n")
            code, out = run_main(leaf, "done", str(domain), "1.1", "--cwd", str(root / "absent"))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:目录缺失")), 1, out)

    def test_registry_flow_leaf_flags_unproven_checkbox(self):
        """已勾叶没有凭据：判「无凭据」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = leaf_fixture(Path(tmp), "- [x] 1.1 A —— 验证：true\n")
            write(change / "acceptance" / "ledger.tsv", LEDGER_HEAD)
            code, out = run_main(leaf, "guard", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:无凭据")), 1, out)

    def test_registry_flow_leaf_flags_absent_credential_cwd(self):
        """凭据里的 cwd 已不存在：判「凭据目录缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = leaf_fixture(Path(tmp), "- [x] 1.1 A —— 验证：true\n")
            write(change / "acceptance" / "ledger.tsv",
                  LEDGER_HEAD + ledger_row("1.1", Path(tmp) / "absent"))
            code, out = run_main(leaf, "guard", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:凭据目录缺失")), 1, out)

    def test_registry_flow_leaf_flags_failed_rerun(self):
        """凭据的树已变且复跑不通过：判「复跑未过」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            change, domain = leaf_fixture(Path(tmp), "- [x] 1.1 A —— 验证：test -f absent.txt\n")
            write(change / "acceptance" / "ledger.tsv",
                  LEDGER_HEAD + ledger_row("1.1", tmp, command="test -f absent.txt"))
            code, out = run_main(leaf, "guard", str(domain))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "leaf:复跑未过")), 1, out)

    # ── 补锚脚本的七条 fail 规则 ─────────────────────────────────────────

    def backfill_backup(self, root):
        """备份目录指到临时处：夹具不写真实变更域的 acceptance。"""
        return {"BACKFILL_BACKUP_DIR": str(root / "backup")}

    def test_registry_flow_backfill_flags_empty_command(self):
        """叶行验证命令为空：判「验证命令为空」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain, consumers, _ = backfill_fixture(
                root, "- [ ] 1.1 写 X —— 验证：\n",
                closure_rows=["1.1\ttest_ok\ttest_bad\n"])
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:验证命令为空")), 1, out)

    def test_registry_flow_backfill_flags_underivable_anchors(self):
        """闭包账与补锚表都推不出该叶：判「推不出正负锚」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain, consumers, _ = backfill_fixture(
                root, f"- [ ] 1.1 写 X —— 验证：{BACKFILL_COMMAND}\n",
                closure_rows=[], consumer_rows=["1.1\tsrc/app.py#handler\t依据\n"])
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:推不出正负锚")), 1, out)

    def test_registry_flow_backfill_flags_anchor_absent_from_command(self):
        """锚名不在该叶验证命令里：判「锚名不在验证命令」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain, consumers, _ = backfill_fixture(
                root, "- [ ] 1.1 写 X —— 验证：test -f marker.txt\n",
                closure_rows=["1.1\ttest_ok\ttest_bad\n"],
                consumer_rows=["1.1\tsrc/app.py#handler\t依据\n"])
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:锚名不在验证命令")), 1, out)

    def test_registry_flow_backfill_flags_misordered_anchors(self):
        """已有负锚而缺正锚，次序不成前缀：判「锚次序不成前缀」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marks = "；负锚：test_bad"
            domain, consumers, _ = backfill_fixture(
                root, f"- [ ] 1.1 写 X —— 验证：{BACKFILL_COMMAND}{marks}\n",
                closure_rows=["1.1\ttest_ok\ttest_bad\n"],
                consumer_rows=["1.1\tsrc/app.py#handler\t依据\n"])
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:锚次序不成前缀")), 1, out)

    def test_registry_flow_backfill_flags_missing_consumer(self):
        """消费者表没有该叶：判「取不到消费者锚」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain, consumers, _ = backfill_fixture(
                root, f"- [ ] 1.1 写 X —— 验证：{BACKFILL_COMMAND}\n",
                closure_rows=["1.1\ttest_ok\ttest_bad\n"])
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:取不到消费者锚")), 1, out)

    def test_registry_flow_backfill_flags_missing_tasks(self):
        """域目录没有 tasks.md：判「tasks缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = root / "openspec" / "changes" / "t" / "changes" / "01-demo"
            domain.mkdir(parents=True)
            consumers = root / "consumers.tsv"
            write(consumers, CONSUMER_HEAD)
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:tasks缺失")), 1, out)

    def test_registry_flow_backfill_flags_missing_closure(self):
        """闭包账缺失，正负锚无处可取：判「closure缺失」红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain, consumers, _ = backfill_fixture(
                root, f"- [ ] 1.1 写 X —— 验证：{BACKFILL_COMMAND}\n", closure_rows=None)
            code, out = run_main(backfill, str(domain), "--consumers", str(consumers),
                                 env=self.backfill_backup(root))
            self.assertEqual(code, 1, out)
            self.assertEqual(len(fail_lines(out, "backfill:closure缺失")), 1, out)


if __name__ == "__main__":
    unittest.main()
