#!/usr/bin/env python3
"""规则覆盖元门（⚙ checkcov）：每条登记规则在子进程里降级，负例须变红；未登记判决判红。

用法: checkcov.py <rules.tsv>
表: 制表符分列，首行表头 rule_id  module  negative_test；# 开头为注释行。
  module 相对表所在目录（scripts）；negative_test 形如 tests.test_x.TestX.test_y。
口径:
  - 负例存在: 仓库根下 tests/test_x.py 存在且声明 def test_y；表列模块须在该目录下存在。
  - 降级被测出: 子进程跑 python3 -m unittest <negative_test>，环境变量 OSMP_DEGRADE=<rule_id>；
    exit 0 即 FAIL「降级未被测出」，非 0 才 PASS。
  - 未登记规则: 扫描边界是表所在目录下每个 import verdict 的模块，不是表里出现过的模块；
    逐条取 fail 的显式规则号（第三位置参数或 rule= 关键字，须为字符串字面量），不在表里的
    判 FAIL「判决未登记」，不带规则号的判决同样判 FAIL「判决未登记」；目录里不可解析的模块
    无从判断是否引用出口，按「模块不可解析」可见失败。
"""
import ast
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from verdict import fail, ok  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = ("rule_id", "module", "negative_test")


def parse_table(path):
    """返回 [(rule_id, module, negative_test)]；表格式不合返回 None。"""
    with open(path, encoding="utf-8") as handle:
        raw = [line.rstrip("\n") for line in handle]
    body = [line for line in raw if line.strip() and not line.startswith("#")]
    if not body or [cell.strip() for cell in body[0].split("\t")] != list(HEAD):
        return None
    rows = []
    for line in body[1:]:
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) != 3 or not all(cells):
            return None
        rows.append(tuple(cells))
    return rows


def negative_file(test):
    """负例测试名 → (文件路径, 用例名)；段数不足返回 (None, "")。"""
    parts = test.split(".")
    if len(parts) < 3:
        return None, ""
    return os.path.join(ROOT, parts[0], parts[1] + ".py"), parts[-1]


def declares(path, case):
    with open(path, encoding="utf-8") as handle:
        body = handle.read()
    return re.search(rf"(?m)^\s*def {re.escape(case)}\b", body) is not None


def run_negative(rule, test):
    """降级该规则后跑负例，返回退出码。"""
    env = dict(os.environ, OSMP_DEGRADE=rule)
    proc = subprocess.run([sys.executable, "-m", "unittest", test],
                          cwd=ROOT, env=env, capture_output=True, text=True)
    return proc.returncode


def exit_names(tree):
    """模块里判决出口的本地名 (fail 名集, ok 名集)；不 import verdict 的模块两者皆空。

    自行打印判决的模块（自己的 fail/ok）不算引用出口；05.3 起 scripts 下的检查器都经出口出声。
    """
    fails, oks, imported = {"fail"}, {"ok"}, False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(alias.name == "verdict" for alias in node.names):
            imported = True
        elif isinstance(node, ast.ImportFrom) and node.module == "verdict":
            imported = True
            for alias in node.names:
                local = alias.asname or alias.name
                if alias.name == "fail":
                    fails.add(local)
                elif alias.name == "ok":
                    oks.add(local)
    return (fails, oks) if imported else (set(), set())


def literal(node):
    """字符串字面量的值（去首尾空白）；其它表达式返回空串。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip()
    return ""


def rule_literal(call):
    """显式规则号：第三位置参数或 rule= 关键字，须为字符串字面量；否则空串。"""
    for word in call.keywords:
        if word.arg == "rule":
            return literal(word.value)
    if len(call.args) >= 3:
        return literal(call.args[2])
    return ""


def verdict_calls(tree):
    """模块里每条 fail 判决的 (行号, 规则号)；无规则号的判决记空串。"""
    fails, _ = exit_names(tree)
    if not fails:
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        if name in fails:
            found.append((node.lineno, rule_literal(node)))
    return sorted(found)


def source_modules(scripts_dir):
    """表所在目录下的 .py 源文件，按名排序；遍历顺序固定，判决不随文件系统顺序变化。"""
    names = sorted(name for name in os.listdir(scripts_dir) if name.endswith(".py"))
    return [os.path.join(scripts_dir, name) for name in names
            if os.path.isfile(os.path.join(scripts_dir, name))]


def usage(lines, detail):
    fail(lines, f"checkcov:用法 {detail}", "checkcov:用法")
    print("\n".join(lines))
    return 2


def judge_rows(rows, scripts_dir, lines):
    """逐行判模块在场、规则号唯一、负例存在与降级被测出。"""
    bad = 0
    seen = set()
    for rule, module, test in rows:
        if not os.path.isfile(os.path.join(scripts_dir, module)):
            bad += fail(lines, f"checkcov:模块源文件缺失 {module}", "checkcov:模块源文件缺失")
            continue
        if rule in seen:
            bad += fail(lines, f"checkcov:规则号重复 {rule}", "checkcov:规则号重复")
            continue
        seen.add(rule)
        path, case = negative_file(test)
        if path is None or not os.path.isfile(path):
            bad += fail(lines, f"checkcov:负例文件缺失 {module}:{test}", "checkcov:负例文件缺失")
            continue
        if not declares(path, case):
            bad += fail(lines, f"checkcov:负例未声明 {module}:{test}", "checkcov:负例未声明")
            continue
        if run_negative(rule, test) == 0:
            bad += fail(lines, f"{rule} 降级未被测出", "checkcov:降级未被测出")
        else:
            bad += ok(lines, f"{rule} 降级被测出", "checkcov:降级未被测出")
    return bad


def judge_unregistered(rows, scripts_dir, lines):
    """扫描表所在目录下所有引用判决出口的模块：表外规则号与无规则号的判决判红。"""
    bad = 0
    registered = {rule for rule, _, _ in rows}
    for path in source_modules(scripts_dir):
        module = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), filename=path)
        except SyntaxError:
            bad += fail(lines, f"checkcov:模块不可解析 {module}", "checkcov:模块不可解析")
            continue
        reported = set()
        for number, rule in verdict_calls(tree):
            if not rule:
                bad += fail(lines, f"checkcov:判决未登记 {module}:{number} 判决无规则号",
                            "checkcov:判决未登记")
                continue
            if rule in registered or rule in reported:
                continue
            reported.add(rule)
            bad += fail(lines, f"checkcov:判决未登记 {module}:{rule}", "checkcov:判决未登记")
    return bad


def main():
    lines = []
    if len(sys.argv) != 2:
        return usage(lines, "需要且仅需要一个参数 <rules.tsv>")
    table = sys.argv[1]
    if not os.path.isfile(table):
        return usage(lines, f"表不存在 {table}")
    rows = parse_table(table)
    if rows is None:
        return usage(lines, f"表格式不合 {table}")
    scripts_dir = os.path.dirname(os.path.abspath(table))
    bad = judge_rows(rows, scripts_dir, lines)
    bad += judge_unregistered(rows, scripts_dir, lines)
    if not rows:
        ok(lines, "checkcov:无登记规则", "checkcov:无登记规则")
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
