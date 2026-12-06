#!/usr/bin/env python3
"""契约常数闭合（⚙ constants）。

用法: constants.py <change-dir>

递归扫描 <change-dir> 下全部 .md。带 [K<n>] 标签的行是候选行；其中含赋值符（≔，无它时取 =）
的行是定义行，值取该行最后一个赋值符之后的文本，去首尾空白与反引号、引号；不含赋值符的
标签行只是按标签引用。

机判项：
  1. 每个 [K<n>] 恰有一个定义行；零个报“未定义引用”，多于一个报“重复定义”。
  2. 值长度不小于 2 时，除该定义行以外的任何行把该值作为完整的 token 序列包含即报
     “字面值在定义点以外出现”；“30”不匹配“300”，“30s”不匹配“130s”。
  3. 全目录无 [K<n>] 标签时只报“无契约常数”。
判定经 verdict.py 的 fail 与 ok，带显式规则号「constants:<短名>」并入 rules.tsv；
任一 FAIL 落 exit 1，用法错误 exit 2。
"""
import os
import re
import sys

from verdict import fail, ok

TAG = re.compile(r"\[K(\d+)\]")
TOKEN = re.compile(r"[A-Za-z0-9_]+|\S")


def markdown_lines(root):
    """目录下全部 .md 的 (路径, 行号, 行文本)；遍历顺序固定，判决不随文件系统顺序变化。"""
    rows = []
    for here, dirs, names in os.walk(root):
        dirs.sort()
        for name in sorted(names):
            if not name.endswith(".md"):
                continue
            path = os.path.join(here, name)
            with open(path, encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    rows.append((path, number, line.rstrip("\n")))
    return rows


def assignment(line):
    """赋值符之后的文本；无赋值符返回 None，即该行只是标签引用。"""
    cut = line.rfind("≔")
    if cut < 0:
        cut = line.rfind("=")
    if cut < 0:
        return None
    return line[cut + 1:].strip().strip("`'\"").strip()


def mentions(line, value):
    """值是否作为完整的 token 序列出现在行里；单词字符连写算一个 token。"""
    want, have = TOKEN.findall(value), TOKEN.findall(line)
    size = len(want)
    return size > 0 and any(have[i:i + size] == want for i in range(len(have) - size + 1))


def split(rows):
    """(标签 → 定义行清单, 标签 → 出现位置清单)；定义行记 (路径, 行号, 值)。"""
    defs, seen = {}, {}
    for path, number, line in rows:
        tags = {match.group(0) for match in TAG.finditer(line)}
        text = assignment(line)
        for tag in tags:
            seen.setdefault(tag, []).append((path, number))
            if text is not None:
                defs.setdefault(tag, []).append((path, number, text))
    return defs, seen


def order(tag):
    return int(TAG.fullmatch(tag).group(1))


def main():
    if len(sys.argv) < 2:
        print("usage: constants.py <change-dir>")
        return 2
    root = os.path.abspath(sys.argv[1])
    if not os.path.isdir(root):
        print(f"usage: constants.py <change-dir>（目录不存在: {root}）")
        return 2
    rows = markdown_lines(root)
    defs, seen = split(rows)
    lines, bad = [], 0
    if not seen:
        ok(lines, "constants:无契约常数", "constants:无契约常数")
        print("\n".join(lines))
        return 0
    for tag in sorted(seen, key=order):
        found = defs.get(tag, [])
        if not found:
            bad += fail(lines, f"constants:{tag} 未定义引用", "constants:未定义引用")
            for path, number in seen[tag]:
                lines.append(f"INFO constants:{tag} 引用于 {os.path.relpath(path, root)}:{number}")
            continue
        if len(found) > 1:
            bad += fail(lines, f"constants:{tag} 重复定义", "constants:重复定义")
            for path, number, _ in found:
                lines.append(f"INFO constants:{tag} 定义于 {os.path.relpath(path, root)}:{number}")
            continue
        path0, number0, value = found[0]
        if len(value) >= 2:
            hits = [(path, number) for path, number, line in rows
                    if (path, number) != (path0, number0) and mentions(line, value)]
            if hits:
                bad += fail(lines, f"constants:{tag} 字面值在定义点以外出现", "constants:字面值外泄")
                for path, number in hits:
                    lines.append(f"INFO constants:{tag} 字面值「{value}」另见于 "
                                 f"{os.path.relpath(path, root)}:{number}")
                continue
        ok(lines, f"constants:{tag} 唯一定义", "constants:唯一定义")
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
