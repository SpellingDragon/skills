"""豁免时限的回归测试（01.4）：格式、到期、期限与签发人都经 exempt 的入口直判。"""
import contextlib
import datetime
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import exempt  # noqa: E402

AUTHOR = ("作者甲", "jia@example.com")


def until(day, offset):
    """相对当天的到期日；正数为将来。"""
    return (day + datetime.timedelta(days=offset)).isoformat()


def directive(day, offset=7, by="审者乙", reason="等待上游适配"):
    return f'exempt:C5 until={until(day, offset)} by={by} reason="{reason}"'


def leaf(directive_text, number="1.4"):
    """一条带豁免指令的叶形行；指令置于行尾。"""
    return f"- [ ] {number} 实现豁免时限 —— 验证：python3 -m unittest tests.test_exempt -v；{directive_text}\n"


def git(root, *args):
    """只认本次命令给的作者；全局与系统配置置空，夹具不随环境漂移。"""
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    proc = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败: {proc.stderr.strip()}")
    return proc


def git_repo(root):
    """<临时根>/openspec/changes/01-demo；临时根即 git 仓根。"""
    domain = root / "openspec" / "changes" / "01-demo"
    domain.mkdir(parents=True)
    git(root, "init", "-q")
    return domain


def commit(domain, body, name=AUTHOR[0], mail=AUTHOR[1]):
    """以作者甲提交 tasks.md；每改一次线都重新提交，blame 才追得到。"""
    (domain / "tasks.md").write_text(body, encoding="utf-8")
    git(domain, "add", "tasks.md")
    git(domain, "-c", f"user.name={name}", "-c", f"user.email={mail}",
        "commit", "-q", "-m", "tasks")


def main_of(domain):
    """以给定参数直接调 main()，返回 (退出码, 输出)。"""
    saved = sys.argv
    sys.argv = ["exempt.py", str(domain)]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = exempt.main()
    finally:
        sys.argv = saved
    return code, out.getvalue()


def check_of(domain, day):
    """直接调 check()，返回 (问题表, 输出)。"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        problems = exempt.check(domain, today=day)
    return problems, out.getvalue()


class TestExempt(unittest.TestCase):
    def test_check_exempt_accepts_valid_directive(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day)))
            code, out = main_of(domain)
            self.assertEqual(code, 0, "未过期、未超期、签发人非作者被误拦：\n" + out)
            self.assertIn("豁免有效", out)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                problems = exempt.check(domain, today=day)
            self.assertEqual(problems, {}, "入口直判与命令行判定不一致：\n" + out.getvalue())

    def test_check_exempt_rejects_expired_directive(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, -1)))
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "过期豁免未判红：\n" + out)
            self.assertIn("已过期", out)

    def test_check_exempt_rejects_far_horizon(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, 31)))
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "期限超过 30 天未判红：\n" + out)
            self.assertIn("超过 30 天", out)
            commit(domain, leaf(directive(day, 30)))
            code, out = main_of(domain)
            self.assertEqual(code, 0, "恰 30 天被误拦：\n" + out)

    def test_check_exempt_rejects_self_issued(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, by=AUTHOR[0])))
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "签发人即作者未判红：\n" + out)
            self.assertIn("即作者", out)
            self.assertFalse(exempt.valid(domain, "1.4", "C5", today=day))
            (domain / "tasks.md").write_text(leaf(directive(day, by="审者乙")), encoding="utf-8")
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "未提交的行被当成可核对的签发人：\n" + out)
            self.assertIn("签发人无法核对", out)
            commit(domain, leaf(directive(day, by="审者乙")))
            code, out = main_of(domain)
            self.assertEqual(code, 0, "换成非作者后未放行：\n" + out)
            self.assertTrue(exempt.valid(domain, "1.4", "C5", today=day))

    def test_check_exempt_rejects_self_issued_by_mail(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, by=AUTHOR[1])))
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "签发人写作者邮箱未判红：\n" + out)
            self.assertIn("即作者", out)
            self.assertFalse(exempt.valid(domain, "1.4", "C5", today=day))

    def test_check_exempt_accepts_directive_expiring_today(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, 0)))
            code, out = main_of(domain)
            self.assertEqual(code, 0, "到期日当天被误判过期：\n" + out)
            self.assertTrue(exempt.valid(domain, "1.4", "C5", today=day))

    def test_check_exempt_accepts_renewed_directive(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, -1)))
            before, out = main_of(domain)
            self.assertNotEqual(before, 0, "过期未判红：\n" + out)
            self.assertFalse(exempt.valid(domain, "1.4", "C5", today=day))
            commit(domain, leaf(directive(day)))
            after, out = main_of(domain)
            self.assertEqual(after, 0, "续期后未恢复通过：\n" + out)
            self.assertTrue(exempt.valid(domain, "1.4", "C5", today=day))

    def test_check_exempt_rejects_missing_reason_or_bad_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = datetime.date.today()
            domain = git_repo(Path(tmp))
            commit(domain, leaf(directive(day, reason="")))
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "缺理由未判红：\n" + out)
            self.assertIn("格式不合", out)
            commit(domain, leaf(directive(day).replace(until(day, 7), "2026/12/06")))
            code, out = main_of(domain)
            self.assertNotEqual(code, 0, "日期格式不合未判红：\n" + out)
            problems, printed = check_of(domain, day)
            self.assertIn("1.4", problems, "问题表缺该叶：\n" + printed)
            self.assertFalse(exempt.valid(domain, "1.4", "C5", today=day))


if __name__ == "__main__":
    unittest.main()
