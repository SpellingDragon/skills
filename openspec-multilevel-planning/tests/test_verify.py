"""包络文件校验的回归测试（01.1；03.1 追加包络内容哈希）：verify 只认独立包络文件，且解析与字段顺序无关。"""
import contextlib
import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import verify  # noqa: E402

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

ENVELOPE = """# 审核包络 r1

- changed: scripts/verify.py
- invariants:
  - a 五键齐全
  - b 每条不变量有凭据
- exclusions: 归档变更
- probe-budget: 3
- stop: 两条不变量均有凭据

- a：validate.sh sub changes/01-gates → exit 0
- b：逐项凭据在场
"""

UNCOVERED = "- b：逐项凭据在场\n"

POINTER = "envelope: acceptance/verification/envelope-1.md"


def report_for(envelope=ENVELOPE, report=REPORT, pointer=POINTER):
    """把报告里的 envelope 行改写成带该包络内容 sha256 绑定的指针；REPORT 常量本身不动。"""
    digest = hashlib.sha256(envelope.encode("utf-8")).hexdigest()
    return report.replace(pointer, f"{pointer} sha256={digest}")


class Run:
    """把 argv 换成 verify.py 的调用形态，供用例直接调 verify.main()。"""

    def __init__(self, change, phase="f"):
        self.argv = ["verify.py", str(change), phase]
        self.out = io.StringIO()

    def __enter__(self):
        self.saved = sys.argv
        sys.argv = self.argv
        return self

    def __exit__(self, *exc):
        sys.argv = self.saved
        return False


def fixture(root, report=REPORT, envelope=ENVELOPE):
    """在临时根下铺 change-dir；envelope 为 None 时不写包络文件。"""
    change = Path(root) / "openspec" / "changes" / "demo"
    where = change / "acceptance" / "verification"
    where.mkdir(parents=True, exist_ok=True)
    (where / "round-1.md").write_text(report, encoding="utf-8")
    if envelope is not None:
        (where / "envelope-1.md").write_text(envelope, encoding="utf-8")
    return change


class TestVerify(unittest.TestCase):
    def test_verify_accepts_envelope_file_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, report=report_for())
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertEqual(code, 0, run.out.getvalue())

    def test_verify_rejects_envelope_without_invariants(self):
        with tempfile.TemporaryDirectory() as tmp:
            envelope = ENVELOPE.replace(
                "- invariants:\n  - a 五键齐全\n  - b 每条不变量有凭据\n", "")
            change = fixture(tmp, report=report_for(envelope), envelope=envelope)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertNotEqual(code, 0, run.out.getvalue())
            self.assertIn("包络", run.out.getvalue())

    def test_verify_rejects_uncovered_invariant(self):
        with tempfile.TemporaryDirectory() as tmp:
            envelope = ENVELOPE.replace(UNCOVERED, "")
            change = fixture(tmp, report=report_for(envelope), envelope=envelope)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertNotEqual(code, 0, run.out.getvalue())
            self.assertIn("不变量无凭据 b", run.out.getvalue())

    def test_verify_recovers_after_envelope_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp) / "openspec" / "changes" / "demo" / "acceptance" / "verification"
            broken = ENVELOPE.replace(UNCOVERED, "")
            change = fixture(tmp, report=report_for(broken), envelope=broken)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                self.assertNotEqual(verify.main(), 0, run.out.getvalue())
            path = where / "envelope-1.md"
            fixed = path.read_text(encoding="utf-8") + "- b：补记的凭据行\n"
            path.write_text(fixed, encoding="utf-8")
            # 包络已改，报告须同步续上新的内容哈希，才只剩「已修复」这层差异
            (where / "round-1.md").write_text(report_for(fixed), encoding="utf-8")
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                self.assertEqual(verify.main(), 0, run.out.getvalue())

    def test_verify_ignores_field_order(self):
        shuffled = """# round-1
verdict: 放行
frontier: 空
observations: 无
envelope: acceptance/verification/envelope-1.md
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed

commands:
```
bash validate.sh sub changes/01-gates → exit 0
```

not-given: 上轮报告与 Ω 假设
inputs: design 与 spec 原文
scope: changes/01-gates
verifier: 独立只读验证者（≠实施者）

b：凭据行写在报告里，不在包络里
"""
        with tempfile.TemporaryDirectory() as tmp:
            envelope = ENVELOPE.replace(UNCOVERED, "")
            change = fixture(tmp, report=report_for(envelope, report=shuffled), envelope=envelope)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertEqual(code, 0, run.out.getvalue())

    def test_verify_rejects_missing_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, report=report_for().replace("observations: 无\n", ""))
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertNotEqual(code, 0, run.out.getvalue())
            self.assertIn("observations", run.out.getvalue())

    def test_verify_resolves_envelope_next_to_report(self):
        # 包络与报告同目录，指针相对报告目录，变更目录下无同名文件
        report = report_for(report=REPORT.replace(POINTER, "envelope: envelope-1.md"),
                            pointer="envelope: envelope-1.md")
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, report=report)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertEqual(code, 0, run.out.getvalue())

    def test_verify_stops_commands_at_heading(self):
        # 命令块后紧跟标题与不含 exit 的正文，二者都不该归入命令块
        report = report_for().replace("frontier: 空\n",
                                      "## 备注\n这是一段备注，不是命令。\n\nfrontier: 空\n")
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, report=report)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertEqual(code, 0, run.out.getvalue())

    def test_verify_rejects_missing_envelope(self):
        # 指针按三个基准都找不到
        report = REPORT.replace(POINTER, "envelope: absent-envelope-9.md")
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, report=report, envelope=None)
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertEqual(code, 1, run.out.getvalue())
            self.assertIn("包络不可读", run.out.getvalue())

    def test_verify_accepts_hashed_envelope(self):
        # 报告带正确的 sha256 内容绑定：末轮包络校验整体通过
        with tempfile.TemporaryDirectory() as tmp:
            change = fixture(tmp, report=report_for())
            with Run(change) as run, contextlib.redirect_stdout(run.out):
                code = verify.main()
            self.assertEqual(code, 0, run.out.getvalue())
            self.assertIn("包络哈希相符", run.out.getvalue())

    def test_verify_rejects_envelope_hash_mismatch(self):
        # 哈希绑定被破坏：报告写错哈希、包络被改一字节、指针缺哈希，三种都须判红并点名哈希
        cases = [
            (REPORT.replace(POINTER, f"{POINTER} sha256={'0' * 64}"), ENVELOPE),
            (report_for(), ENVELOPE.replace("probe-budget: 3", "probe-budget: 4")),
            (REPORT, ENVELOPE),
        ]
        for report, envelope in cases:
            with tempfile.TemporaryDirectory() as tmp:
                change = fixture(tmp, report=report, envelope=envelope)
                with Run(change) as run, contextlib.redirect_stdout(run.out):
                    code = verify.main()
                out = run.out.getvalue()
                self.assertEqual(code, 1, out)
                self.assertIn("包络哈希不符", out)
                self.assertIn("哈希", out)


if __name__ == "__main__":
    unittest.main()
