#!/usr/bin/env python3
"""承诺见证三分类检查器（⚙ witness）。

用法: witness.py <change-dir>

核对 <change>/acceptance/claims.tsv 的 witness 列：
  - 无 acceptance/claims.tsv 时静默放行（witness:未启用）。
  - 表头须包含 witness 列。
  - witness 仅限 test / detector / unjudged：
    * test：command 非空非 '-' 且含至少一段测试运行器。
    * detector：command 非空非 '-' 且不含测试运行器段或 shell -c 包装。
    * unjudged：command == '-' 且 test 列写非空理由。
判决: 每条 FAIL 与 PASS 都经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from claims import has_runner_segment  # noqa: E402
from runner import kind_of, split_chain  # noqa: E402
from verdict import fail, ok  # noqa: E402

VALID_WITNESS = ("test", "detector", "unjudged")


def check_change(change_dir):
    """校验 <change-dir>/acceptance/claims.tsv 的 witness 分类闭合性，返回 (rc, lines)。"""
    change = os.path.abspath(change_dir)
    table = os.path.join(change, "acceptance", "claims.tsv")
    lines = []
    if not os.path.isfile(table):
        ok(lines, "witness:未启用（无 claims.tsv）", "witness:未启用")
        return 0, lines

    with open(table, encoding="utf-8") as handle:
        header = [cell.strip() for cell in handle.readline().rstrip("\n").split("\t")]
        if "witness" not in header:
            problems = fail(lines, "witness:claims 表头缺 witness 列", "witness:缺列")
            return (1 if problems else 0), lines
        rows = []
        for raw in handle:
            raw = raw.rstrip("\n")
            if not raw or raw.startswith("#"):
                continue
            cells = raw.split("\t")
            cells += ["-"] * (len(header) - len(cells))
            rows.append(dict(zip(header, cells)))

    problems = 0
    for row in rows:
        tag = row.get("id", "").strip() or "?"
        wkind = row.get("witness", "").strip()
        cmd = row.get("command", "").strip()
        test_col = row.get("test", "").strip()
        if wkind not in VALID_WITNESS:
            problems += fail(lines, f"witness:{tag} witness 值非法 {wkind or '-'}", "witness:值非法")
            continue
        if wkind == "test":
            chain = None if cmd in ("", "-") else split_chain(cmd)
            if cmd in ("", "-") or chain is None or all(kind_of(argv)[0] in (None, "cd") for _, argv in chain):
                problems += fail(lines, f"witness:{tag} test 缺少有效测试运行器", "witness:测试无运行器")
        elif wkind == "detector":
            chain = None if cmd in ("", "-") else split_chain(cmd)
            if cmd in ("", "-") or chain is None or has_runner_segment(chain):
                problems += fail(lines, f"witness:{tag} detector 缺命令或含运行器/shell -c", "witness:检测器含运行器")
        else:
            if cmd != "-" or test_col in ("", "-"):
                problems += fail(lines, f"witness:{tag} unjudged 须设 command='-' 且 test 写非空理由", "witness:不可测缺理由")

    if problems == 0:
        ok(lines, "witness:每条承诺均有分类", "witness:分类闭合")
    return (1 if problems else 0), lines


def main():
    if len(sys.argv) != 2:
        print("usage: witness.py <change-dir>")
        return 2
    rc, lines = check_change(sys.argv[1])
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
