#!/usr/bin/env python3
"""逐叶锚判定（⚙ anchors）：每个叶行单独校验验证命令与三种锚。

用法: anchors.py domain <域目录>        # 逐叶行判验证命令、三种锚、锚名与消费者锚
      anchors.py top <一级变更目录>     # 一级 tasks 出现叶形行即判红

叶形行取 leaf.py 的 LEAF 正则：编号为点分数字（可带字母后缀）的任务行；一级 tasks 的
F 行与两位域号行不是叶形行。逐叶行四判，任一不过判红：
  1. 验证命令非空，取法与 leaf.py 的 command_of 一致（锚注记不算命令）。
  2. 同一行含「正锚：」「负锚：」「消费者锚：」三者且各有取值。
  3. 正锚名与全部负锚名（以、分隔）逐字出现在该行的验证命令里。
  4. 消费者锚形如「路径#记号」：路径相对仓库根（域目录之上最近的 openspec 的上一级），
     须存在、不是测试文件（tests/ 之下、test_ 开头或 _test 结尾），记号逐字出现在该文件。
无叶形行时只报一行「无叶行」。判决一律经 verdict.py 的 fail 与 ok；任一 FAIL 落 exit 1，
用法错误 exit 2。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from leaf import LEAF, command_of  # noqa: E402
from verdict import fail, ok  # noqa: E402

USAGE = "usage: anchors.py domain <域目录> | anchors.py top <一级变更目录>"
SPLIT = re.compile(r"[；;）)]")


def repo_of(domain):
    """仓库根：域目录之上最近的 openspec 的上一级；不在 openspec 之下退回域目录的上两级。"""
    path = os.path.abspath(domain)
    while True:
        parent = os.path.dirname(path)
        if parent == path:
            break
        if os.path.basename(parent) == "openspec":
            return os.path.dirname(parent)
        path = parent
    return os.path.dirname(os.path.dirname(os.path.abspath(domain)))


def leaf_rows(path):
    """叶形行清单 (叶号, 行余部)；叶子判定与一级混入判定同用这一口径。"""
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            match = LEAF.match(line.rstrip("\n"))
            if match:
                rows.append((match.group(2), match.group(3)))
    return rows


def values(line, label):
    """「<label>：」到分隔符（、；））之间的取值清单；标签缺失或取值为空返回空清单。"""
    head = label + "："
    if head not in line:
        return []
    tail = SPLIT.split(line.split(head, 1)[1], maxsplit=1)[0]
    return [item.strip() for item in tail.split("、") if item.strip()]


def is_test_file(relative):
    """测试文件：位于 tests/ 之下、文件名以 test_ 开头或以 _test 结尾。"""
    parts = relative.replace(os.sep, "/").split("/")
    base = parts[-1]
    return "tests" in parts[:-1] or base.startswith("test_") or base.endswith("_test")


def judge_consumer(lines, tag, spec, repo):
    """消费者锚「路径#记号」：路径存在、非测试文件、记号在该文件里。"""
    path, separator, token = spec.partition("#")
    if not separator or not path or not token:
        return fail(lines, f"anchors:{tag} 消费者锚 {spec} 非 路径#记号")
    full = os.path.join(repo, path)
    if not os.path.isfile(full):
        return fail(lines, f"anchors:{tag} 消费者锚 {spec} 路径不存在")
    if is_test_file(path):
        return fail(lines, f"anchors:{tag} 消费者锚 {spec} 指向测试文件")
    with open(full, encoding="utf-8", errors="replace") as handle:
        if token not in handle.read():
            return fail(lines, f"anchors:{tag} 消费者锚 {spec} 记号不在文件")
    return 0


def judge_leaf(lines, tag, rest, repo):
    """单个叶行：四判逐条落判决，返回 FAIL 数。"""
    bad = 0
    command = command_of(rest)
    if not command:
        bad += fail(lines, f"anchors:{tag} 验证命令为空")
    named = []
    for label in ("正锚", "负锚"):
        found = values(rest, label)
        if not found:
            bad += fail(lines, f"anchors:{tag} {label}缺失")
        named.extend(found)
    consumers = values(rest, "消费者锚")
    if not consumers:
        bad += fail(lines, f"anchors:{tag} 消费者锚缺失")
    if command:
        for name in named:
            if name not in command:
                bad += fail(lines, f"anchors:{tag} {name} 不在验证命令")
    for spec in consumers:
        bad += judge_consumer(lines, tag, spec, repo)
    return bad


def emit(lines, bad):
    print("\n".join(lines))
    return 1 if bad else 0


def cmd_domain(target):
    lines, bad = [], 0
    path = os.path.join(target, "tasks.md")
    if not os.path.isfile(path):
        bad += fail(lines, f"anchors:{os.path.basename(os.path.abspath(target))} tasks.md 缺失")
        return emit(lines, bad)
    rows = leaf_rows(path)
    if not rows:
        ok(lines, "anchors:无叶行")
        return emit(lines, bad)
    repo = repo_of(target)
    for tag, rest in rows:
        problems = judge_leaf(lines, tag, rest, repo)
        bad += problems
        if not problems:
            ok(lines, f"anchors:{tag} 锚齐")
    return emit(lines, bad)


def cmd_top(target):
    lines, bad = [], 0
    path = os.path.join(target, "tasks.md")
    if not os.path.isfile(path):
        bad += fail(lines, f"anchors:{os.path.basename(os.path.abspath(target))} tasks.md 缺失")
        return emit(lines, bad)
    rows = leaf_rows(path)
    if not rows:
        ok(lines, "anchors:无叶行")
    for tag, _ in rows:
        bad += fail(lines, f"anchors:{tag} 一级 tasks 混入叶形行")
    return emit(lines, bad)


def main():
    if len(sys.argv) != 3:
        print(USAGE)
        return 2
    action, target = sys.argv[1], sys.argv[2]
    if action not in ("domain", "top") or not os.path.isdir(target):
        print(USAGE)
        return 2
    return cmd_domain(target) if action == "domain" else cmd_top(target)


if __name__ == "__main__":
    sys.exit(main())
