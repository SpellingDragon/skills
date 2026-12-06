#!/usr/bin/env python3
"""规则覆盖元门（⚙ checkcov）：每条登记规则在子进程里降级，负例须变红；未登记判决判红。

用法: checkcov.py <rules.tsv>
表: 制表符分列，首行表头 rule_id  module  negative_test；# 开头为注释行。
  module 相对表所在目录（scripts）；negative_test 形如 tests.test_x.TestX.test_y。
口径:
  - 负例存在: 仓库根下 tests/test_x.py 存在且声明 def test_y。
  - 降级被测出: 子进程跑 python3 -m unittest <negative_test>，环境变量 OSMP_DEGRADE=<rule_id>；
    exit 0 即 FAIL「降级未被测出」，非 0 才 PASS。
  - 未登记规则: 表里出现过的每个模块源文件，用 ast 取每条 fail 消息里最后一个格式占位之后
    的定串（普通字符串取整串，空串跳过）作为规则号；不在表里的判 FAIL「判决未登记」。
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


def message_tail(arg):
    """fail 消息的规则号：最后一个格式占位之后的定串；普通字符串取整串。"""
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value.strip()
    if isinstance(arg, ast.JoinedStr):
        last = -1
        for index, part in enumerate(arg.values):
            if isinstance(part, ast.FormattedValue):
                last = index
        return "".join(part.value for part in arg.values[last + 1:]
                       if isinstance(part, ast.Constant) and isinstance(part.value, str)).strip()
    return ""


def message_of(call):
    """fail 的消息参数：第二个位置参数，或 msg 关键字。"""
    if len(call.args) >= 2:
        return call.args[1]
    for word in call.keywords:
        if word.arg == "msg":
            return word.value
    return None


def is_fail(func):
    if isinstance(func, ast.Name):
        return func.id == "fail"
    return isinstance(func, ast.Attribute) and func.attr == "fail"


def rules_of(path):
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and is_fail(node.func):
            arg = message_of(node)
            tail = message_tail(arg) if arg is not None else ""
            if tail:
                found.add(tail)
    return found


def usage(lines, detail):
    fail(lines, f"checkcov:用法 {detail}")
    print("\n".join(lines))
    return 2


def judge_rows(rows, lines):
    """逐行判负例存在与降级被测出；重复规则号判红。"""
    bad = 0
    seen = set()
    for rule, module, test in rows:
        if rule in seen:
            bad += fail(lines, f"checkcov:规则号重复 {rule}")
            continue
        seen.add(rule)
        path, case = negative_file(test)
        if path is None or not os.path.isfile(path):
            bad += fail(lines, f"checkcov:负例文件缺失 {module}:{test}")
            continue
        if not declares(path, case):
            bad += fail(lines, f"checkcov:负例未声明 {module}:{test}")
            continue
        if run_negative(rule, test) == 0:
            bad += fail(lines, f"checkcov:{rule} 降级未被测出")
        else:
            bad += ok(lines, f"checkcov:{rule} 降级被测出")
    return bad


def judge_unregistered(rows, scripts_dir, lines):
    """扫描表里出现过的模块源文件，表外的规则号判红。"""
    bad = 0
    registered = {rule for rule, _, _ in rows}
    for module in dict.fromkeys(module for _, module, _ in rows):
        path = os.path.join(scripts_dir, module)
        if not os.path.isfile(path):
            bad += fail(lines, f"checkcov:模块源文件缺失 {module}")
            continue
        try:
            found = rules_of(path)
        except SyntaxError:
            bad += fail(lines, f"checkcov:模块不可解析 {module}")
            continue
        for rule in sorted(found - registered):
            bad += fail(lines, f"checkcov:判决未登记 {module}:{rule}")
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
    bad = judge_rows(rows, lines)
    bad += judge_unregistered(rows, os.path.dirname(os.path.abspath(table)), lines)
    if not rows:
        ok(lines, "checkcov:无登记规则")
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
