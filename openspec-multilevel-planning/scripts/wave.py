#!/usr/bin/env python3
r"""并发引导脚本（⚙ wave）：按叶行 ⇥ 与 D2 依赖列的严格语法算就绪集、宽度与 DISPATCH 建议。

用法: wave.py <change-dir>

口径:
  - 叶前置：叶行标题的末段出现 `⇥` 时，其后只允许 `<NN-域>#?<叶号>` 以 `∧` 连接
    （叶号 `\d+(?:\.\d+)+[A-Za-z]?`）；标题前段散文里的 `⇥`（如 01.1 叶行
    「按叶行 ⇥ 与 D2 依赖列…」）不声明前置；末段 `⇥` 后出现其他形态判
    wave:叶前置不可解析。裸叶号默认同域，`<NN-域>#` 前缀显式跨域。
  - 域依赖：design.md 的 D2 表（含「域」「依赖」列）逐行，单元格 `无` 或 `<NN-域>` /
    `<NN-域#叶号>` 以「、」分隔；其他文字判 wave:域依赖不可解析。D2 声明的域、
    依赖或叶前置引用的域若无 tasks.md 判 wave:tasks缺失。
  - 就绪定义：叶未勾 ∧ 叶前置均已勾 ∧ 域依赖满足（域依赖=该域全部叶已勾；叶依赖=该叶已勾）。
    宽度 = 就绪叶数。就绪≥1 输出 WAVE 行与一行 DISPATCH；无就绪只输出 `WAVE:无就绪叶`
    （零噪声，不输出 DISPATCH）。多域变更的就绪 id 记 `<域>#<叶号>`，单域记裸叶号。
  - 引用不存在的叶按未满足处理：语法合法但目标叶未声明时不静默当作无前置，
    就绪集只减不增（域本身缺 tasks.md 仍以 wave:tasks缺失 具名）。
  - 判决经 verdict 出口：wave:用法、wave:tasks缺失、wave:域依赖不可解析、wave:叶前置不可解析。

summary(change) 供 leaf done/status 接入（02）：只读，返回 dict（ok/rule/message/line/
dispatch/ready/width/done/total），解析失败不抛异常。模块依赖方向：wave 导入 leaf 的
纯常量与纯函数（LEAF/marker_of）与 verdict；02 接入时 leaf 应在 cmd_done/cmd_status 内
延迟导入 wave，避免 leaf → wave → leaf 的顶部互引；本模块导入期不触碰 leaf 的可变状态。

退出码：0 正常（含宽度 0）；1 具名判红；2 用法错误。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from leaf import LEAF, marker_of  # noqa: E402
from verdict import fail  # noqa: E402

D2_HEAD = re.compile(r"^#{2,4}\s*D2\b")
SEP = "——"
LEAF_ID = r"\d+(?:\.\d+)+[A-Za-z]?"
REF_ID = r"(?:[0-9A-Za-z._-]+#)?" + LEAF_ID
FIELD = re.compile(r"⇥[ \t]*(" + REF_ID + r"(?:[ \t]*∧[ \t]*" + REF_ID + r")*)[ \t]*$")
ATTEMPT = re.compile(r"⇥[ \t]*(\S+)[ \t]*$")
DEP = re.compile(r"^(?P<domain>[0-9A-Za-z._-]+)(?:#(?P<leaf>" + LEAF_ID + r"))?$")


class Problem(Exception):
    """解析不可继续：携带判决规则号与具名消息。"""

    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule
        self.message = message


def leaf_rows(path):
    """域 tasks.md 的叶行：[(叶号, 是否已勾, 叶号行余部)]，按文件顺序。"""
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            match = LEAF.match(line.rstrip("\n"))
            if match:
                rows.append((match.group(2), match.group(1) == "x", match.group(3)))
    return rows


def title_of(rest):
    """叶行标题：验证标记之前的描述，再截到「——」前。"""
    _, at = marker_of(rest)
    desc = rest[:at] if at >= 0 else rest
    return desc.split(SEP, 1)[0].rstrip()


def split_ref(token):
    """前置引用 token 拆成 (域, 叶号)；裸叶号的域记空串（解析默认同域）。"""
    if "#" in token:
        domain, leaf_id = token.split("#", 1)
        return domain, leaf_id
    return "", token


def parse_prereq(name, leaf_id, rest):
    """叶行前置：[(域, 叶号)]；域为空串表示同域。不可解析抛 Problem。"""
    title = title_of(rest)
    match = FIELD.search(title)
    if match:
        return [split_ref(item.strip()) for item in match.group(1).split("∧")]
    attempt = ATTEMPT.search(title)
    if attempt:
        raise Problem("wave:叶前置不可解析",
                      f"wave:叶前置不可解析 {name}#{leaf_id}: ⇥ 后「{attempt.group(1)}」"
                      "不符 <NN-域>#?<叶号> 以 ∧ 连接")
    if title.endswith("⇥"):
        raise Problem("wave:叶前置不可解析", f"wave:叶前置不可解析 {name}#{leaf_id}: ⇥ 后为空")
    return []


def cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def design_rows(path):
    """design.md 的 D2 表行 (域, 依赖格)，按文件顺序；无 D2 表或缺「域」「依赖」列时为空。"""
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as handle:
        lines = handle.read().split("\n")
    start = next((index for index, line in enumerate(lines) if D2_HEAD.match(line)), None)
    if start is None:
        return []
    header_at = next((index for index in range(start + 1, len(lines))
                      if lines[index].lstrip().startswith("|")), None)
    if header_at is None:
        return []
    header = cells(lines[header_at])
    if "域" not in header or "依赖" not in header:
        return []
    dom_at, dep_at = header.index("域"), header.index("依赖")
    rows = []
    for line in lines[header_at + 1:]:
        if not line.lstrip().startswith("|"):
            break
        row = cells(line)
        if all(re.fullmatch(r":?-+:?", cell) for cell in row if cell):
            continue
        domain = row[dom_at] if dom_at < len(row) else ""
        if not domain:
            continue
        rows.append((domain, row[dep_at] if dep_at < len(row) else ""))
    return rows


def parse_deps(domain, cell):
    """D2 依赖格：[(域, 叶号或空串)]；严格语法之外的文字抛 Problem。"""
    text = cell.strip()
    if text == "无":
        return []
    refs = []
    for item in text.split("、"):
        token = item.strip()
        match = DEP.match(token)
        if not token or match is None:
            raise Problem("wave:域依赖不可解析",
                          f"wave:域依赖不可解析 {domain}: 依赖列「{text}」"
                          "不符 无 | <NN-域>[#叶号] 以「、」分隔")
        refs.append((match.group("domain"), match.group("leaf") or ""))
    return refs


def compute(change):
    """只读计算：返回 line/dispatch/ready/width/done/total；不可解析抛 Problem。"""
    base = os.path.join(change, "changes")
    if not os.path.isdir(base):
        raise Problem("wave:tasks缺失", f"wave:tasks缺失 {change} 无 changes/ 目录")
    domains, order = {}, []
    for entry in sorted(os.listdir(base)):
        if not os.path.isdir(os.path.join(base, entry)):
            continue
        path = os.path.join(base, entry, "tasks.md")
        if not os.path.isfile(path):
            raise Problem("wave:tasks缺失", f"wave:tasks缺失 域 {entry} 无 tasks.md")
        domains[entry] = leaf_rows(path)
        order.append(entry)
    if not order:
        raise Problem("wave:tasks缺失", f"wave:tasks缺失 {change} 无域 tasks.md")
    deps = {}
    for domain, cell in design_rows(os.path.join(change, "design.md")):
        if domain not in domains:
            raise Problem("wave:tasks缺失",
                          f"wave:tasks缺失 D2 声明域 {domain} 无 changes/{domain}/tasks.md")
        refs = parse_deps(domain, cell)
        for ref_domain, _ in refs:
            if ref_domain not in domains:
                raise Problem("wave:tasks缺失",
                              f"wave:tasks缺失 依赖引用域 {ref_domain} 无 changes/{ref_domain}/tasks.md")
        deps[domain] = deps.get(domain, []) + refs
    prereqs = {}
    for name in order:
        for leaf_id, _done, rest in domains[name]:
            refs = parse_prereq(name, leaf_id, rest)
            for ref_domain, _ in refs:
                if ref_domain and ref_domain not in domains:
                    raise Problem("wave:tasks缺失",
                                  f"wave:tasks缺失 叶前置引用域 {ref_domain} 无 changes/{ref_domain}/tasks.md")
            prereqs[(name, leaf_id)] = [(ref_domain or name, ref_leaf) for ref_domain, ref_leaf in refs]

    def domain_done(name):
        return all(done for _, done, _ in domains[name])

    def leaf_done(name, leaf_id):
        return any(lid == leaf_id and done for lid, done, _ in domains.get(name, []))

    def domain_ready(name):
        for ref_domain, ref_leaf in deps.get(name, []):
            if ref_leaf:
                if not leaf_done(ref_domain, ref_leaf):
                    return False
            elif not domain_done(ref_domain):
                return False
        return True

    ready = []
    total = done_count = 0
    for name in order:
        allowed = domain_ready(name)
        for leaf_id, done, _ in domains[name]:
            total += 1
            if done:
                done_count += 1
                continue
            if not allowed:
                continue
            if all(leaf_done(ref_domain, ref_leaf) for ref_domain, ref_leaf in prereqs[(name, leaf_id)]):
                ready.append((name, leaf_id))
    multi = len(order) > 1
    labels = [f"{name}#{leaf_id}" if multi else leaf_id for name, leaf_id in ready]
    if labels:
        line = (f"WAVE:{os.path.basename(os.path.abspath(change))} 叶 {done_count}/{total}；"
                f"就绪 {len(labels)}：[{', '.join(labels)}]；宽度 {len(labels)}")
        dispatch = "DISPATCH: " + " ∥ ".join(labels)
    else:
        line, dispatch = "WAVE:无就绪叶", ""
    return {"line": line, "dispatch": dispatch, "ready": labels,
            "width": len(labels), "done": done_count, "total": total}


def summary(change):
    """只读就绪集摘要（02 接入点）：解析失败不抛异常，ok=False 且带规则号与具名原因。"""
    try:
        plan = compute(change)
    except Problem as problem:
        return {"ok": False, "rule": problem.rule, "message": problem.message,
                "line": "", "dispatch": "", "ready": [], "width": 0, "done": 0, "total": 0}
    return dict(plan, ok=True, rule="", message="")


def report(lines, rule, message):
    """把内部规则号落成字面判决：checkcov 的未登记扫描依赖字面量规则号。"""
    if rule == "wave:tasks缺失":
        return fail(lines, message, "wave:tasks缺失")
    if rule == "wave:域依赖不可解析":
        return fail(lines, message, "wave:域依赖不可解析")
    if rule == "wave:叶前置不可解析":
        return fail(lines, message, "wave:叶前置不可解析")
    return fail(lines, message, "wave:用法")


def main():
    args = sys.argv[1:]
    if len(args) != 1:
        lines = []
        bad = fail(lines, "wave:用法 需要且仅需要一个参数 <change-dir>", "wave:用法")
        print("\n".join(lines))
        return 2 if bad else 0
    result = summary(args[0])
    if not result["ok"]:
        lines = []
        bad = report(lines, result["rule"], result["message"])
        print("\n".join(lines))
        return 1 if bad else 0
    print(result["line"])
    if result["dispatch"]:
        print(result["dispatch"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
