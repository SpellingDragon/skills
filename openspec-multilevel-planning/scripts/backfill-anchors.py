#!/usr/bin/env python3
"""存量补锚（⚙ backfill）：给缺锚的存量叶行补同行的正锚、负锚与消费者锚。

用法: backfill-anchors.py <域目录> --consumers <tsv> [--anchors <tsv>] [--write]

口径:
  - 叶行识别与验证命令取法复用 leaf.py 的 LEAF 与 command_of；注记形态与 anchors.py 的现行口径一致：
    （正锚：…）；负锚：…；消费者锚：…，逐字追加在验证命令之后，行内其余文字与命令不动。
  - 正锚与负锚优先取域 acceptance/closure.tsv 该叶的 e2e_anchor 与 failure_anchor；闭包账里没有该叶时
    退回补锚输入表（制表符四列 leaf_id / e2e_anchor / failure_anchor / evidence，闭包外的叶用）；
    消费者锚只从输入表取（制表符三列 leaf_id / consumer / evidence），表里没有的叶不写消费者锚并点名。
    正负锚同样须逐字出现在该叶验证命令里。
  - 三种锚已齐的叶行不改写；缺哪种补哪种，已有注记不重排、不重复。
  - 闭包账与补锚输入表都给不出该叶的正负锚、锚名不在该叶验证命令、已有注记不成前缀：一律经
    verdict.py 的 fail 点名且不动该行，由调用方裁（验证命令是契约，脚本不改它）。
  - 默认只报告；带 --write 才写文件。写前打印将改动的叶行数，并把原文备份到
    <gate-hardening 06 acceptance>/<域短名>-tasks.before.md（域短名 = 域目录名去序号前缀）；
    备份已存在时不覆盖，保住最早的回退点。环境变量 BACKFILL_BACKUP_DIR 可改备份目录。
  - 判决全部经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」；任一 FAIL 落 exit 1，用法错误 exit 2。
"""
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from anchors import values  # noqa: E402
from leaf import LEAF, command_of  # noqa: E402
from verdict import fail, ok  # noqa: E402

USAGE = "usage: backfill-anchors.py <域目录> --consumers <tsv> [--anchors <tsv>] [--write]"
LABELS = ("正锚", "负锚", "消费者锚")
CONSUMER_HEAD = ("leaf_id", "consumer", "evidence")
CLOSURE_HEAD = ("leaf_id", "e2e_anchor", "failure_anchor")
ANCHOR_HEAD = ("leaf_id", "e2e_anchor", "failure_anchor", "evidence")
SHORT = re.compile(r"^\d+[-_]")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_ROOT = os.path.join(ROOT, "openspec", "changes", "gate-hardening", "changes",
                           "06-backfill-anchors", "acceptance")


def short_name(domain):
    """域短名：域目录名去掉序号前缀，如 02-bishop-adapter 的短名是 bishop。"""
    return SHORT.sub("", os.path.basename(os.path.abspath(domain)))


def backup_root():
    """备份目录：缺省为本变更域 06 的 acceptance；BACKFILL_BACKUP_DIR 可改。"""
    return os.environ.get("BACKFILL_BACKUP_DIR") or BACKUP_ROOT


def read_table(path):
    """制表符表 → 行清单：空行剔除，单元格去首尾空白。"""
    with open(path, encoding="utf-8") as handle:
        rows = [line.rstrip("\n").split("\t") for line in handle]
    return [[cell.strip() for cell in row] for row in rows if any(cell.strip() for cell in row)]


def cell(row, index):
    return row[index] if len(row) > index else ""


def read_closure(domain):
    """域闭包账 → {叶号: (e2e_anchor, failure_anchor)}；文件缺失或列不合返回 None。"""
    path = os.path.join(domain, "acceptance", "closure.tsv")
    if not os.path.isfile(path):
        return None
    rows = read_table(path)
    if not rows or not all(name in rows[0] for name in CLOSURE_HEAD):
        return None
    index = {name: rows[0].index(name) for name in CLOSURE_HEAD}
    return {cell(row, index["leaf_id"]): (cell(row, index["e2e_anchor"]), cell(row, index["failure_anchor"]))
            for row in rows[1:] if cell(row, index["leaf_id"])}


def read_consumers(path):
    """输入表 → {叶号: [消费者锚…]}；表头或列不合返回 None。"""
    if not os.path.isfile(path):
        return None
    rows = read_table(path)
    if not rows or tuple(rows[0]) != CONSUMER_HEAD:
        return None
    table = {}
    for row in rows[1:]:
        if len(row) != 3 or not row[0] or not row[1]:
            return None
        table.setdefault(row[0], []).append(row[1])
    return table


def read_anchor_table(path):
    """补锚输入表 → {叶号: (e2e_anchor, failure_anchor)}；文件缺失返回 {}，表头或列不合返回 None。"""
    if not os.path.isfile(path):
        return {}
    rows = read_table(path)
    if not rows or tuple(rows[0]) != ANCHOR_HEAD:
        return None
    table = {}
    for row in rows[1:]:
        if len(row) != 4 or not row[0] or not row[1] or not row[2]:
            return None
        table[row[0]] = (row[1], row[2])
    return table


def filled(rest):
    """叶行里已写出的三锚取值，按 anchors.values 的现行口径解析。"""
    return {label: values(rest, label) for label in LABELS}


def is_prefix(present):
    """已写出的锚须是 正锚→负锚→消费者锚 的一段前缀；中间有洞则追加会破坏取值解析。"""
    first_absent = next((index for index, flag in enumerate(present) if not flag), len(present))
    return not any(present[first_absent:])


def plan(leaf, rest, closure, derived, consumers, lines):
    """单个缺锚叶：返回 (追加文本, 补到的锚标签, 问题类别)；问题一律经 fail 点名。"""
    command = command_of(rest)
    have = filled(rest)
    if not command:
        fail(lines, f"backfill:{leaf} 验证命令为空，不自动处理", "backfill:验证命令为空")
        return "", set(), "command"
    if leaf in closure:
        row, source = closure[leaf], "closure.tsv"
    else:
        row, source = derived.get(leaf, ("", "")), "补锚输入表"
    if not row[0] or not row[1]:
        fail(lines, f"backfill:{leaf} 推不出正负锚（{source} 无此叶或缺值）", "backfill:推不出正负锚")
        return "", set(), "closure"
    outside = [name for name in row if name not in command]
    if outside:
        fail(lines, f"backfill:{leaf} 锚名不在验证命令：{'、'.join(outside)}", "backfill:锚名不在验证命令")
        return "", set(), "outside"
    if not is_prefix([bool(have[label]) for label in LABELS]):
        fail(lines, f"backfill:{leaf} 已有锚的次序不成前缀（须 正锚→负锚→消费者锚），人工理序", "backfill:锚次序不成前缀")
        return "", set(), "order"
    pieces, touched, problem = [], set(), ""
    if not have["正锚"]:
        pieces.append(f"（正锚：{row[0]}）")
        touched.add("正锚")
    if not have["负锚"]:
        pieces.append(f"；负锚：{row[1]}")
        touched.add("负锚")
    specs = consumers.get(leaf, [])
    if not have["消费者锚"]:
        if specs:
            pieces.append("；消费者锚：" + "、".join(specs))
            touched.add("消费者锚")
        else:
            fail(lines, f"backfill:{leaf} 取不到消费者锚（输入表无此叶）", "backfill:取不到消费者锚")
            problem = "consumer"
    return "".join(pieces), touched, problem


def emit(lines, bad):
    print("\n".join(lines))
    return 1 if bad else 0


def cmd_domain(domain, consumers, derived, write):
    lines = []
    name = short_name(domain)
    tasks = os.path.join(domain, "tasks.md")
    if not os.path.isfile(tasks):
        bad = fail(lines, f"backfill:{name} tasks.md 缺失 {tasks}", "backfill:tasks缺失")
        return emit(lines, bad)
    closure = read_closure(domain)
    if closure is None:
        fail(lines, f"backfill:{name} closure.tsv 缺失或列不合（正锚与负锚无处可取）", "backfill:closure缺失")
        closure = {}
    with open(tasks, encoding="utf-8", newline="") as handle:
        body = handle.read()
    rows = body.splitlines(True)
    rewritten = list(rows)
    changed = []
    totals = {"leaf": 0, "missing": 0, "posneg": 0, "consumer": 0, "closure": 0, "outside": 0}
    bad = 0
    for position, raw in enumerate(rows):
        line = raw.rstrip("\r\n")
        ending = raw[len(line):]
        match = LEAF.match(line)
        if not match:
            continue
        leaf, rest = match.group(2), match.group(3)
        totals["leaf"] += 1
        have = filled(rest)
        if all(have[label] for label in LABELS):
            ok(lines, f"backfill:{leaf} 锚齐", "backfill:锚齐")
            continue
        totals["missing"] += 1
        suffix, touched, problem = plan(leaf, rest, closure, derived, consumers, lines)
        bad += 1 if problem else 0
        if problem == "closure":
            totals["closure"] += 1
        if problem == "outside":
            totals["outside"] += 1
        if not have["消费者锚"] and "消费者锚" not in touched:
            totals["consumer"] += 1
        if not suffix:
            continue
        rewritten[position] = line + suffix + ending
        changed.append(leaf)
        totals["posneg"] += 1 if touched & {"正锚", "负锚"} else 0
        ok(lines, f"backfill:{leaf} {'已补' if write else '将补'} {suffix.lstrip('；')}", "backfill:已补")
    lines.append(f"INFO backfill:{name} 叶行={totals['leaf']} 缺锚={totals['missing']} "
                 f"将补正负锚={totals['posneg']} 缺消费者锚={totals['consumer']} "
                 f"闭包外={totals['closure']} 锚名不在命令={totals['outside']}")
    if write:
        if not changed:
            lines.append("INFO backfill:无可改动叶行，未写文件")
            return emit(lines, bad)
        backup = os.path.join(backup_root(), name + "-tasks.before.md")
        parent = os.path.dirname(backup)
        if parent:
            os.makedirs(parent, exist_ok=True)
        lines.append(f"INFO backfill:将改动 {len(changed)} 个叶行，原文备份 {backup}")
        if os.path.isfile(backup):
            lines.append("INFO backfill:备份已存在，保留最早的回退点")
        else:
            shutil.copyfile(tasks, backup)
        with open(tasks, "w", encoding="utf-8", newline="") as handle:
            handle.write("".join(rewritten))
    return emit(lines, bad)


def main():
    args = sys.argv[1:]
    write = "--write" in args
    rest = [arg for arg in args if arg != "--write"]
    consumers_path, anchors_path = "", ""
    if "--consumers" in rest:
        at = rest.index("--consumers")
        if at + 1 >= len(rest):
            print(USAGE)
            return 2
        consumers_path = rest[at + 1]
        rest = rest[:at] + rest[at + 2:]
    if "--anchors" in rest:
        at = rest.index("--anchors")
        if at + 1 >= len(rest):
            print(USAGE)
            return 2
        anchors_path = rest[at + 1]
        rest = rest[:at] + rest[at + 2:]
    if len(rest) != 1 or not consumers_path or not os.path.isdir(rest[0]):
        print(USAGE)
        return 2
    consumers = read_consumers(consumers_path)
    if consumers is None:
        print("消费者表不合：须制表符三列 " + " / ".join(CONSUMER_HEAD) + f"（{consumers_path}）")
        return 2
    derived = read_anchor_table(anchors_path) if anchors_path else {}
    if derived is None:
        print("补锚表不合：须制表符四列 " + " / ".join(ANCHOR_HEAD) + f"（{anchors_path}）")
        return 2
    return cmd_domain(rest[0], consumers, derived, write)


if __name__ == "__main__":
    sys.exit(main())
