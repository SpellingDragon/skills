#!/usr/bin/env python3
"""叶生命周期脚本（⚙ leaf）。完成只在此处发生：验证命令 exit 0 才勾选并留凭据。

用法: leaf.py ready <change-dir>                     # 列未勾叶（只读；不判前置）
      leaf.py done <domain-dir> <叶号> [--cwd DIR]   # 跑叶行「验证：」命令；exit 0 才勾并写台账
      leaf.py status <change-dir>                    # 叶状态派生视图（只读；含一级清单行引用的域）
      leaf.py guard <domain-dir>                     # 台账存在时：已勾叶须有 exit 0 凭据
台账: <change>/acceptance/ledger.tsv，制表符分列
      time  domain  leaf  cwd  command  exit  summary
口径:
  - 命令取叶行最后一个「验证：」之后的部分，截掉「；负锚／；消费者锚／；正锚／（正锚」起的面注。
  - --cwd 缺省为仓库根（<repo>/openspec/changes/<change> 的 <repo>）；需要别的目录的命令自行带 cd。
  - 台账文件存在 = 该变更启用了本协议；不存在时 guard 静默（存量变更不追溯）。
"""
import datetime
import os
import re
import subprocess
import sys

LEAF = re.compile(r"^- \[([ x])\] (\d+(?:\.\d+)+[A-Za-z]?)(.*)$")
REF = re.compile(r"changes/([A-Za-z0-9._-]+)/")
TOP = re.compile(r"^- \[([ x])\] (\S+) (.*)$")
HEAD = ["time", "domain", "leaf", "cwd", "command", "exit", "summary"]
TAIL_MARKS = ("；负锚", "；消费者锚", "；正锚", "（正锚")


def change_of(domain):
    parent = os.path.dirname(os.path.abspath(domain))
    if os.path.basename(parent) == "changes":
        return os.path.dirname(parent)
    return os.path.abspath(domain)


def repo_of(change):
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(change))))
    return root if os.path.isdir(os.path.join(root, "openspec")) else os.getcwd()


def leaves(path):
    rows = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                match = LEAF.match(line.rstrip("\n"))
                if match:
                    rows.append((match.group(2), match.group(1) == "x", match.group(3)))
    return rows


def command_of(rest):
    command = rest.rsplit("验证：", 1)[-1].strip() if "验证：" in rest else ""
    for mark in TAIL_MARKS:
        command = command.split(mark, 1)[0].strip()
    return command


def read_ledger(change):
    path = os.path.join(change, "acceptance", "ledger.tsv")
    rows = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            for raw in handle:
                cells = raw.rstrip("\n").split("\t")
                if len(cells) >= 6 and cells[0] != "time":
                    rows.append(cells)
    return rows


def domains_of(change):
    base = os.path.join(change, "changes")
    if not os.path.isdir(base):
        return []
    return [name for name in sorted(os.listdir(base))
            if os.path.isfile(os.path.join(base, name, "tasks.md"))]


def emit(lines, bad):
    print("\n".join(lines))
    return 1 if bad else 0


def cmd_ready(change):
    lines = []
    for name in domains_of(change):
        rows = leaves(os.path.join(change, "changes", name, "tasks.md"))
        todo = [leaf_id for leaf_id, done, _ in rows if not done]
        if rows:
            lines.append(f"INFO {name}: 叶 {len(rows)} 未勾 {len(todo)}" + (f" → {' '.join(todo)}" if todo else ""))
    return emit(lines or ["INFO 无叶"], 0)


def cmd_status(change):
    lines = []
    done_map = {}
    ledger = read_ledger(change)
    for name in domains_of(change):
        rows = leaves(os.path.join(change, "changes", name, "tasks.md"))
        todo = [leaf_id for leaf_id, done, _ in rows if not done]
        proven = {(row[1], row[2]) for row in ledger if row[5] == "0"}
        unproven = [leaf_id for leaf_id, done, _ in rows if done and (name, leaf_id) not in proven]
        done_map[name] = len(todo)
        note = f" 无凭据 {' '.join(unproven)}" if unproven and ledger else ""
        lines.append(f"INFO {name}: 已勾 {len(rows) - len(todo)}/{len(rows)} 未勾 {len(todo)}" + note)
    top = os.path.join(change, "tasks.md")
    if os.path.isfile(top):
        with open(top, encoding="utf-8") as handle:
            for line in handle:
                match = TOP.match(line.rstrip("\n"))
                if not match:
                    continue
                refs = sorted(set(REF.findall(match.group(3))))
                if refs:
                    left = sum(done_map.get(name, 0) for name in refs)
                    lines.append(f"INFO 清单行 {match.group(2)} [{'x' if match.group(1) == 'x' else ' '}]: 引用 {' '.join(refs)} → "
                                 + ("引用域叶已全勾" if left == 0 else f"引用域尚余 {left} 叶未勾"))
    return emit(lines, 0)


def cmd_done(domain, leaf_id, cwd):
    change = change_of(domain)
    path = os.path.join(domain, "tasks.md")
    lines = []
    if not os.path.isfile(path):
        print(f"FAIL leaf:tasks.md 缺失 {path}")
        return 1
    with open(path, encoding="utf-8") as handle:
        body = handle.read()
    targets = [line for line in body.split("\n") if LEAF.match(line) and LEAF.match(line).group(2) == leaf_id]
    if len(targets) != 1:
        print(f"FAIL leaf:叶行须唯一 {leaf_id}（命中 {len(targets)}）")
        return 1
    rest = LEAF.match(targets[0]).group(3)
    command = command_of(rest)
    if not command:
        print(f"FAIL leaf:{leaf_id} 叶行无验证命令")
        return 1
    proc = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True)
    text = (proc.stdout + proc.stderr).replace("\t", " ")
    summary = " ⏎ ".join([line for line in text.split("\n") if line.strip()][-3:])[:300]
    stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    ledger = os.path.join(change, "acceptance", "ledger.tsv")
    os.makedirs(os.path.dirname(ledger), exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as handle:
        if not os.path.isfile(ledger) or os.path.getsize(ledger) == 0:
            handle.write("\t".join(HEAD) + "\n")
        handle.write("\t".join([stamp, os.path.basename(os.path.abspath(domain)), leaf_id,
                                cwd, command, str(proc.returncode), summary]) + "\n")
    if proc.returncode != 0:
        print(f"FAIL leaf:{leaf_id} 验证未过 (exit={proc.returncode})，未勾选")
        print("\n".join([line for line in text.split("\n") if line.strip()][-4:]))
        return 1
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body.replace(targets[0], targets[0].replace("- [ ]", "- [x]", 1), 1))
    print(f"PASS leaf:{leaf_id} 已勾选，凭据入 {os.path.relpath(ledger, change)}")
    return 0


def cmd_guard(domain):
    change = change_of(domain)
    if not os.path.isfile(os.path.join(change, "acceptance", "ledger.tsv")):
        print("INFO leaf:台账未启用，不核凭据")
        return 0
    name = os.path.basename(os.path.abspath(domain))
    proven = {(row[1], row[2]) for row in read_ledger(change) if row[5] == "0"}
    unproven = [leaf_id for leaf_id, done, _ in leaves(os.path.join(domain, "tasks.md"))
                if done and (name, leaf_id) not in proven]
    lines = [f"FAIL leaf:已勾叶无凭据 {leaf_id}（完成须走 leaf done，⊘ 手改 checkbox）" for leaf_id in unproven]
    return emit(lines or ["PASS leaf:已勾叶均有凭据"], len(unproven))


def main():
    args = [arg for arg in sys.argv[1:] if arg != "--cwd"]
    if len(args) >= 4:
        args = args[:3]
    if len(args) < 2:
        print(__doc__)
        return 2
    action, target = args[0], args[1]
    if action == "ready":
        return cmd_ready(target)
    if action == "status":
        return cmd_status(target)
    if action == "guard":
        return cmd_guard(target)
    if action == "done" and len(args) == 3:
        cwd = sys.argv[sys.argv.index("--cwd") + 1] if "--cwd" in sys.argv else repo_of(change_of(target))
        if not os.path.isdir(cwd):
            print(f"FAIL leaf:cwd 不存在 {cwd}")
            return 1
        return cmd_done(target, args[2], cwd)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
