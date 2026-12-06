#!/usr/bin/env python3
"""豁免时限（⚙ exempt）：叶行上的 exempt 指令须带到期日、签发人与理由。

用法: exempt.py <域目录>

指令写在域 tasks.md 的叶形行（leaf.LEAF 能匹配的行）上，形如
    exempt:<规则号> until=<YYYY-MM-DD> by=<身份> reason="<理由>"
各项以单个空格分隔。find(line) 解析该行第一处 exempt 指令；无指令或格式不合返回 None。

机判项（逐条经 verdict.py 的 fail 与 ok 出声）：
  1. 格式：四段齐全、到期日为 YYYY-MM-DD 且历法成立、理由非空。
  2. 过期：until 早于 today 判红。
  3. 期限：until 减 today 超过 30 天判红，恰 30 天不红。
  4. 签发人：by 等于该行 git blame 的作者名或邮箱判红；目录不在 git 仓内、该行无提交
     归属或 blame 失败，按「签发人无法核对」判红。

check 返回 {叶号: [问题, …]}，只列有问题的叶；tasks.md 缺失时以域名为键记一条。
valid 判某叶行是否带有指向某规则且无问题的豁免。仓库根取域目录之上最近的 openspec 的
上一级，与 anchors.py 同法；git 只读。判决带显式规则号「exempt:<短名>」并入 rules.tsv，
一律经 verdict.py，OSMP_DEGRADE 命中该规则时按降级放行；否则有 FAIL 落 exit 1，
用法错误 exit 2，没有豁免指令时只报一行 PASS。
"""
import datetime
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from leaf import LEAF  # noqa: E402
from verdict import fail, ok  # noqa: E402

USAGE = "usage: exempt.py <域目录>"
MARK = "exempt:"
HORIZON = 30
NO_AUTHOR = "签发人无法核对"
UNTRACED = "Not Committed Yet"
DIRECTIVE = re.compile(
    r'exempt:(?P<rule>\S+)'
    r' until=(?P<until>\S+)'
    r' by=(?P<by>\S+)'
    r' reason="(?P<reason>[^"]*)"')
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


def as_date(text):
    """YYYY-MM-DD 的日期；格式或历法不成立返回 None。"""
    if not ISO.fullmatch(text):
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def find(line):
    """该行第一处豁免指令 {rule, until, by, reason}；无指令或格式不合返回 None。"""
    at = line.find(MARK)
    if at < 0:
        return None
    match = DIRECTIVE.match(line, at)
    if match is None:
        return None
    if match.end() < len(line) and not line[match.end()].isspace():
        return None
    reason = match.group("reason").strip()
    if not reason or as_date(match.group("until")) is None:
        return None
    return {"rule": match.group("rule"), "until": match.group("until"),
            "by": match.group("by"), "reason": reason}


def repo_of(domain_dir):
    """仓库根：域目录之上最近的 openspec 的上一级（与 anchors.py 同法）。"""
    path = os.path.abspath(domain_dir)
    while True:
        parent = os.path.dirname(path)
        if parent == path:
            break
        if os.path.basename(parent) == "openspec":
            return os.path.dirname(parent)
        path = parent
    return os.path.dirname(os.path.dirname(os.path.abspath(domain_dir)))


def rows(path):
    """带 exempt 的叶形行 (行号, 叶号, 行文本)；叶形判定与 leaf.py 同用 LEAF。"""
    found = []
    if not os.path.isfile(path):
        return found
    with open(path, encoding="utf-8") as handle:
        for number, raw in enumerate(handle, 1):
            text = raw.rstrip("\n")
            match = LEAF.match(text)
            if match and MARK in text:
                found.append((number, match.group(2), text))
    return found


def author_of(repo, relative, number):
    """该行 git blame 的 (作者名, 邮箱)；不在 git 仓内、无提交归属或追溯失败返回 None。"""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    probe = subprocess.run(["git", "-C", repo, "rev-parse", "--is-inside-work-tree"],
                           env=env, capture_output=True, text=True)
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return None
    blamed = subprocess.run(["git", "-C", repo, "blame", "--line-porcelain",
                             "-L", f"{number},{number}", "--", relative],
                            env=env, capture_output=True, text=True)
    if blamed.returncode != 0:
        return None
    name = mail = ""
    for text in blamed.stdout.splitlines():
        if text.startswith("author-mail "):
            mail = text[len("author-mail "):].strip().strip("<>")
        elif text.startswith("author "):
            name = text[len("author "):].strip()
    if not name or name == UNTRACED:
        return None
    return name, mail


def inspect(lines, tag, directive, day, who):
    """单条指令的四判：逐判经出口出声，返回（问题尾巴清单, FAIL 数）；尾巴不含 exempt: 前缀与叶号。"""
    tails, bad = [], 0
    days = (as_date(directive["until"]) - day).days
    if days < 0:
        tails.append(f"到期日 {directive['until']} 已过期")
        bad += fail(lines, f"exempt:{tag} {tails[-1]}", "exempt:已过期")
    elif days > HORIZON:
        tails.append(f"期限 {days} 天 超过 30 天")
        bad += fail(lines, f"exempt:{tag} {tails[-1]}", "exempt:期限超过上限")
    if who is None:
        tails.append(NO_AUTHOR)
        bad += fail(lines, f"exempt:{tag} {NO_AUTHOR}", "exempt:签发人无法核对")
    elif directive["by"] in who:
        tails.append(f"签发人 {directive['by']} 即作者")
        bad += fail(lines, f"exempt:{tag} {tails[-1]}", "exempt:签发人即作者")
    return tails, bad


def survey(domain_dir, today=None):
    """判一遍：返回 ({叶号: [问题, …]}, 判决行, FAIL 数)；FAIL 数取 verdict.fail 的返回值。"""
    day = today or datetime.date.today()
    domain = os.path.abspath(domain_dir)
    path = os.path.join(domain, "tasks.md")
    name = os.path.basename(domain)
    lines, problems, bad = [], {}, 0
    if not os.path.isfile(path):
        message = f"exempt:{name} tasks.md 缺失"
        problems[name] = [message]
        return problems, lines, fail(lines, message, "exempt:tasks缺失")
    found = rows(path)
    if not found:
        return problems, lines, ok(lines, "exempt:无豁免指令", "exempt:无豁免指令")
    repo = repo_of(domain)
    relative = os.path.relpath(path, repo)
    for number, tag, text in found:
        directive = find(text)
        if directive is None:
            messages = [f"exempt:{tag} 指令格式不合"]
            bad += fail(lines, messages[0], "exempt:指令格式不合")
        else:
            tails, faults = inspect(lines, tag, directive, day,
                                    author_of(repo, relative, number))
            messages = [f"exempt:{tag} {tail}" for tail in tails]
            bad += faults
        problems.setdefault(tag, []).extend(messages)
        if not messages:
            ok(lines, f"exempt:{tag} 豁免有效", "exempt:豁免有效")
    return {tag: value for tag, value in problems.items() if value}, lines, bad


def check(domain_dir, today=None):
    """逐条判带 exempt 的叶形行；返回 {叶号: [问题, …]} 并逐条出声。"""
    problems, lines, _ = survey(domain_dir, today)
    print("\n".join(lines))
    return problems


def valid(domain_dir, leaf_id, rule, today=None):
    """该叶行是否带有指向 rule 且无问题的豁免。"""
    day = today or datetime.date.today()
    domain = os.path.abspath(domain_dir)
    path = os.path.join(domain, "tasks.md")
    repo = repo_of(domain)
    relative = os.path.relpath(path, repo)
    for number, tag, text in rows(path):
        if tag != leaf_id:
            continue
        directive = find(text)
        if directive is None or directive["rule"] != rule:
            return False
        tails, _ = inspect([], tag, directive, day, author_of(repo, relative, number))
        return not tails
    return False


def main():
    if len(sys.argv) != 2:
        print(USAGE)
        return 2
    domain = sys.argv[1]
    if not os.path.isdir(domain):
        print(f"{USAGE}（目录不存在: {domain}）")
        return 2
    _, lines, bad = survey(domain)
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
