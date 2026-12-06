#!/usr/bin/env python3
"""逐叶锚判定（⚙ anchors）：每个叶行单独校验验证命令与三种锚。

用法: anchors.py domain <域目录>        # 逐叶行判验证命令、三种锚、锚名、消费者锚与运行器
      anchors.py top <一级变更目录>     # 一级 tasks 出现叶形行即判红（带 changes/ 引用的域引用行不算叶形行）

叶形行取 leaf.py 的 LEAF 正则：编号为点分数字（可带字母后缀）的任务行；一级 tasks 的
F 行与两位域号行不是叶形行。逐叶行五判，任一不过判红：
  1. 验证命令非空，取法与 leaf.py 的 command_of 一致（锚注记不算命令）。
  2. 同一行含「正锚：」「负锚：」「消费者锚：」三者且各有取值。
  3. 正锚名与全部负锚名（以、分隔）逐字出现在该行的验证命令里。
  4. 消费者锚形如「路径#记号」：路径相对仓库根（域目录之上最近的 openspec 的上一级），
     须存在、不是测试文件（tests/ 之下、test_ 开头或 _test 结尾）、记号逐字出现在该文件；
     仓库根下不存在时依 CLOSURE_EXTRA_ROOTS（os.pathsep 分隔的绝对目录，与 closure 门同款口径）
     依次在扩展根下解析，命中即用命中文件继续上面两项判定。
  5. 验证命令经 runner.split_chain 切段后须有非 cd 的测试运行器段；切段不支持或只有
     非运行器段即按空转判红，命令本身不执行。叶行显式标「验证（非测试）：」者不在此判
     （与 leaf.py 同认一个分类）。
无叶形行时只报一行「无叶行」。判决一律经 verdict.py 的 fail 与 ok，带显式规则号
「anchors:<短名>」并入 rules.tsv；任一 FAIL 落 exit 1，用法错误 exit 2。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from leaf import LEAF, command_of, is_non_test  # noqa: E402
from runner import kind_of, split_chain  # noqa: E402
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
    """叶形行清单 (叶号, 行余部)；域级叶子判定与一级混入判定同用这一口径（一级另剔除域引用行）。"""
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


def extra_roots():
    """扩展根：CLOSURE_EXTRA_ROOTS（os.pathsep 分隔的绝对目录）；空项与非目录忽略，与 closure 门同款口径。"""
    roots = []
    for item in os.environ.get("CLOSURE_EXTRA_ROOTS", "").split(os.pathsep):
        item = item.strip()
        if item and os.path.isdir(item):
            roots.append(os.path.abspath(item))
    return roots


def judge_consumer(lines, tag, spec, repo):
    """消费者锚「路径#记号」：路径存在、非测试文件、记号在该文件里；仓库根下不存在时依次在扩展根下解析。"""
    path, separator, token = spec.partition("#")
    if not separator or not path or not token:
        return fail(lines, f"anchors:{tag} 消费者锚 {spec} 非 路径#记号", "anchors:消费者锚格式")
    roots = [repo] + extra_roots()
    full = None
    for root in roots:
        candidate = os.path.join(root, path)
        if os.path.isfile(candidate):
            full = candidate
            break
    if full is None:
        return fail(lines, f"anchors:{tag} 消费者锚 {spec} 路径不存在（尝试 {len(roots)} 个根）",
                    "anchors:消费者锚路径不存在")
    if is_test_file(path):
        return fail(lines, f"anchors:{tag} 消费者锚 {spec} 指向测试文件", "anchors:消费者锚指向测试")
    with open(full, encoding="utf-8", errors="replace") as handle:
        if token not in handle.read():
            return fail(lines, f"anchors:{tag} 消费者锚 {spec} 记号不在文件",
                        "anchors:消费者锚记号缺失")
    return 0


def judge_runner(lines, tag, command):
    """第五判：命令切段后须有测试运行器段；切段不支持按空转处理并写明原因。只切段，不执行。"""
    chain = split_chain(command)
    if chain is None:
        return fail(lines, f"anchors:{tag} 验证命令空转（无测试运行器进程）：命令语法不支持",
                    "anchors:验证命令不支持")
    if all(kind_of(argv)[0] in (None, "cd") for _, argv in chain):
        return fail(lines, f"anchors:{tag} 验证命令空转（无测试运行器进程）", "anchors:验证命令空转")
    return 0


def judge_leaf(lines, tag, rest, repo):
    """单个叶行：五判逐条落判决，返回 FAIL 数。非测试分类叶行跳过第五判。"""
    bad = 0
    command = command_of(rest)
    if not command:
        bad += fail(lines, f"anchors:{tag} 验证命令为空", "anchors:验证命令为空")
    elif not is_non_test(rest):
        bad += judge_runner(lines, tag, command)
    # 正负锚各一条规则号，故不按标签循环取值：规则号须是字面量，元门才取得到
    positives = values(rest, "正锚")
    if not positives:
        bad += fail(lines, f"anchors:{tag} 正锚缺失", "anchors:正锚缺失")
    negatives = values(rest, "负锚")
    if not negatives:
        bad += fail(lines, f"anchors:{tag} 负锚缺失", "anchors:负锚缺失")
    named = positives + negatives
    consumers = values(rest, "消费者锚")
    if not consumers:
        bad += fail(lines, f"anchors:{tag} 消费者锚缺失", "anchors:消费者锚缺失")
    if command:
        for name in named:
            if name not in command:
                bad += fail(lines, f"anchors:{tag} {name} 不在验证命令", "anchors:锚不在命令")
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
        bad += fail(lines, f"anchors:{os.path.basename(os.path.abspath(target))} tasks.md 缺失",
                    "anchors:tasks缺失")
        return emit(lines, bad)
    rows = leaf_rows(path)
    if not rows:
        ok(lines, "anchors:无叶行", "anchors:无叶行")
        return emit(lines, bad)
    repo = repo_of(target)
    for tag, rest in rows:
        problems = judge_leaf(lines, tag, rest, repo)
        bad += problems
        if not problems:
            ok(lines, f"anchors:{tag} 锚齐", "anchors:锚齐")
    return emit(lines, bad)


def cmd_top(target):
    lines, bad = [], 0
    path = os.path.join(target, "tasks.md")
    if not os.path.isfile(path):
        bad += fail(lines, f"anchors:{os.path.basename(os.path.abspath(target))} tasks.md 缺失",
                    "anchors:tasks缺失")
        return emit(lines, bad)
    rows = [(tag, rest) for tag, rest in leaf_rows(path) if "changes/" not in rest]
    if not rows:
        ok(lines, "anchors:无叶行", "anchors:无叶行")
    for tag, _ in rows:
        bad += fail(lines, f"anchors:{tag} 一级 tasks 混入叶形行", "anchors:顶层混入叶行")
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
