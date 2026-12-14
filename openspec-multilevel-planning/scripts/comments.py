#!/usr/bin/env python3
"""约束性注释门禁（⚙ comments）。

用法: comments.py <change-dir> [--root DIR]

扫描范围内源码（.py/.go/.rs/.ts/.tsx/.js）引号外首个 # 或 // 注释正文；
命中规范约束词且未在 acceptance/constraint-comments.tsv 登记 check:<...> 或
unjudged:<...> 者具名判红（防 R37）。
判决: 每条 FAIL 与 PASS 都经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from verdict import fail, ok  # noqa: E402

NORMATIVE = re.compile(r"(必须|不得|禁止|永不|始终|固定|唯一|不可|MUST NOT|MUST|NEVER|ALWAYS)")
SOURCE_EXTS = (".py", ".go", ".rs", ".ts", ".tsx", ".js")
TSV_HEADER = ["file", "marker", "witness"]


def _norm_rel(path):
    return os.path.normpath(path).replace(os.sep, "/")


def _extract_python_comments(text):
    comments = []
    i, n, lineno = 0, len(text), 1
    quote = None
    while i < n:
        ch = text[i]
        if quote in ("'''", '"""'):
            if ch == "\\":
                if i + 1 < n and text[i + 1] == "\n":
                    lineno += 1
                i += 2
                continue
            if text.startswith(quote, i):
                quote = None
                i += 3
                continue
            if ch == "\n":
                lineno += 1
            i += 1
            continue
        if quote in ("'", '"'):
            if ch == "\\":
                if i + 1 < n and text[i + 1] == "\n":
                    lineno += 1
                i += 2
                continue
            if ch == quote:
                quote = None
                i += 1
                continue
            if ch == "\n":
                quote = None
                lineno += 1
                i += 1
                continue
            i += 1
            continue
        if text.startswith('"""', i):
            quote = '"""'
            i += 3
            continue
        if text.startswith("'''", i):
            quote = "'''"
            i += 3
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch == "#":
            end = text.find("\n", i)
            body = text[i + 1:end] if end != -1 else text[i + 1:]
            comments.append((lineno, body))
            i = n if end == -1 else end
            continue
        if ch == "\n":
            lineno += 1
        i += 1
    return comments


def _rust_raw_prefix(text, i):
    if text[i] != "r":
        return None
    if i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_"):
        return None
    j = i + 1
    while j < len(text) and text[j] == "#":
        j += 1
    if j < len(text) and text[j] == '"':
        return j - i + 1, "#" * (j - i - 1)
    return None


def _rust_char_end(text, i):
    n = len(text)
    if i + 1 >= n or text[i + 1] == "\n":
        return None
    if text[i + 1] == "\\":
        j = i + 2
        while j < n and text[j] not in ("\n", "'"):
            j += 1
        return j + 1 if j < n and text[j] == "'" else None
    if i + 2 < n and text[i + 2] == "'" and text[i + 1] != "'":
        return i + 3
    return None


def _extract_slash_comments(text, ext):
    comments = []
    i, n, lineno = 0, len(text), 1
    quote = None
    raw_hashes = ""
    in_block = False
    while i < n:
        ch = text[i]
        if in_block:
            if text.startswith("*/", i):
                in_block = False
                i += 2
                continue
            if ch == "\n":
                lineno += 1
            i += 1
            continue
        if quote == "rust_raw":
            if ch == '"' and text.startswith(raw_hashes, i + 1):
                quote = None
                i += 1 + len(raw_hashes)
                continue
            if ch == "\n":
                lineno += 1
            i += 1
            continue
        if quote == "`":
            if ext != ".go" and ch == "\\":
                if i + 1 < n and text[i + 1] == "\n":
                    lineno += 1
                i += 2
                continue
            if ch == "`":
                quote = None
                i += 1
                continue
            if ch == "\n":
                lineno += 1
            i += 1
            continue
        if quote in ("'", '"'):
            if ch == "\\":
                if i + 1 < n and text[i + 1] == "\n":
                    lineno += 1
                i += 2
                continue
            if ch == quote:
                quote = None
                i += 1
                continue
            if ch == "\n":
                quote = None
                lineno += 1
                i += 1
                continue
            i += 1
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            body = text[i + 2:end] if end != -1 else text[i + 2:]
            comments.append((lineno, body))
            i = n if end == -1 else end
            continue
        if text.startswith("/*", i):
            in_block = True
            i += 2
            continue
        if ext == ".rs":
            raw = _rust_raw_prefix(text, i)
            if raw is not None:
                step, raw_hashes = raw
                quote = "rust_raw"
                i += step
                continue
            if ch == "'":
                end = _rust_char_end(text, i)
                if end is not None:
                    i = end
                    continue
        if ch == "`" and ext in (".go", ".ts", ".tsx", ".js"):
            quote = "`"
            i += 1
            continue
        if ch == '"' or (ch == "'" and ext != ".rs"):
            quote = ch
            i += 1
            continue
        if ch == "\n":
            lineno += 1
        i += 1
    return comments


def extract_comments(path, text):
    """按文件扩展名提取引号外首个 # 或 // 后的注释正文列表 [(line_no, body)]。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        return _extract_python_comments(text)
    if ext in SOURCE_EXTS:
        return _extract_slash_comments(text, ext)
    return []


def _valid_witness(value):
    for prefix in ("check:", "unjudged:"):
        if value.startswith(prefix) and value[len(prefix):].strip():
            return True
    return False


def _load_registry(tsv_path, lines):
    if not os.path.isfile(tsv_path):
        return [], fail(lines, "comments:缺 acceptance/constraint-comments.tsv", "comments:登记无效")
    with open(tsv_path, encoding="utf-8") as handle:
        first = handle.readline()
        if not first:
            return [], fail(lines, "comments:constraint-comments.tsv 为空", "comments:登记无效")
        header = [cell.strip() for cell in first.rstrip("\n").split("\t")]
        if header != TSV_HEADER:
            return [], fail(lines, "comments:constraint-comments.tsv 表头非法", "comments:登记无效")
        rows = []
        bad = 0
        for raw in handle:
            line = raw.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = [cell.strip() for cell in line.split("\t")]
            if len(cells) != 3 or cells[0] in ("", "-") or cells[1] in ("", "-") or not _valid_witness(cells[2]):
                bad += fail(lines, f"comments:登记行无效 {line}", "comments:登记无效")
                continue
            rows.append((_norm_rel(cells[0]), cells[1], cells[2]))
        return rows, bad


def check_change(change_dir, root=None, files=None):
    """校验范围内源码约束性注释均已登记见证，返回 (rc, lines)。"""
    change = os.path.abspath(change_dir)
    repo = os.path.abspath(root) if root is not None else os.path.dirname(os.path.dirname(os.path.dirname(change)))
    tsv_path = os.path.join(change, "acceptance", "constraint-comments.tsv")
    scope_path = os.path.join(change, "acceptance", "comment-scope.txt")
    lines = []

    if files is None:
        if not os.path.isfile(scope_path):
            ok(lines, "comments:未启用（无 comment-scope.txt）", "comments:未启用")
            return 0, lines
        with open(scope_path, encoding="utf-8") as handle:
            targets = []
            for raw in handle:
                item = raw.strip()
                if not item or item.startswith("#"):
                    continue
                targets.append(item)
        rows, problems = _load_registry(tsv_path, lines)
    else:
        targets = [os.fspath(item) for item in files]
        if os.path.isfile(tsv_path):
            rows, problems = _load_registry(tsv_path, lines)
        else:
            rows, problems = [], 0

    proven_deleted = set()
    proven_path = os.path.join(change, ".osmp", "proven-touches.json")
    if os.path.isfile(proven_path):
        try:
            import json
            with open(proven_path, encoding="utf-8") as ph:
                pdata = json.load(ph)
            if isinstance(pdata, dict):
                proven_deleted = { _norm_rel(k) for k, v in pdata.items() if v == "__DELETED__" }
        except Exception:
            proven_deleted = set()

    for item in targets:
        if os.path.isabs(item):
            abs_path = os.path.abspath(item)
            relative = _norm_rel(os.path.relpath(abs_path, repo))
        else:
            relative = _norm_rel(item)
            abs_path = os.path.join(repo, relative)
        if not os.path.isfile(abs_path):
            if relative in proven_deleted:
                continue
            problems += fail(lines, f"comments:范围文件缺失 {relative}", "comments:范围文件缺失")
            continue
        ext = os.path.splitext(abs_path)[1].lower()
        if ext not in SOURCE_EXTS:
            continue
        with open(abs_path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        for number, body in extract_comments(abs_path, text):
            if not NORMATIVE.search(body):
                continue
            if not any(row[0] == relative and row[1] in body for row in rows):
                problems += fail(
                    lines,
                    f"comments:约束注释未登记 {relative}:{number} :: {body.strip()}",
                    "comments:约束注释未登记",
                )

    if problems == 0:
        ok(lines, "comments:约束注释均已登记", "comments:全部登记")
    return (1 if problems else 0), lines


def main():
    args = sys.argv[1:]
    if len(args) not in (1, 3) or (len(args) == 3 and args[1] != "--root"):
        print("usage: comments.py <change-dir> [--root DIR]")
        return 2
    root = args[2] if len(args) == 3 else None
    rc, lines = check_change(args[0], root=root)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
