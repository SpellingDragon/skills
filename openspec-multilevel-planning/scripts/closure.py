#!/usr/bin/env python3
"""叶级生产闭环账检查器（⚙ closure）。

用法: closure.py <change-dir>
表: acceptance/closure.tsv 与 acceptance/derived.tsv；字段见 SKILL.md。
多根: 环境变量 CLOSURE_EXTRA_ROOTS（os.pathsep 分隔的绝对目录）在主仓根之后追加扫描根，
    entry_file/evidence_file 相对路径依次在各根下解析。
机判只判声明、引用与证据项在场；语义正确性由 S5/M''/独立审计判定。
判决: 每条 FAIL 与 PASS 都经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」。
"""
import ast
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from verdict import fail, ok  # noqa: E402

CLOSURE_FIELDS = (
    "leaf_id", "entry_file", "entry_symbol", "e2e_anchor", "failure_anchor",
    "post_disk", "post_memory", "post_retry", "recovery_anchor", "derived",
)
DERIVED_FIELDS = ("structure", "authority", "invalidated_by", "rebuilt_by", "evidence_file")
LEAF_RE = re.compile(r"^- \[[ x]\]\s+([0-9A-Za-z][0-9A-Za-z._-]*)\s+")
GO_PATH_RE = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*(?:[\w.*{},\-]+)\.go)\b")
PY_PATH_RE = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*(?:[\w.*{},\-]+)\.py)\b")
RS_PATH_RE = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*(?:[\w.*{},\-]+)\.rs)\b")
NON_PRODUCT_PREFIXES = {".github", "benchmarks", "docs", "examples", "golden", "openspec", "scripts", "test", "tests"}


def py_test_path(relative):
    """Python 测试文件判定：tests 目录之下、test_*.py 或 *_test.py。"""
    parts = relative.replace(os.sep, "/").split("/")
    base = parts[-1]
    return "tests" in parts[:-1] or base.endswith("_test.py") or (base.startswith("test_") and base.endswith(".py"))


def rs_test_path(relative):
    """Rust 测试文件判定：tests 目录之下（含 crates/*/tests/）或 *_test.rs。"""
    parts = relative.replace(os.sep, "/").split("/")
    base = parts[-1]
    return "tests" in parts[:-1] or base.endswith("_test.rs")


def go_views(text):
    code, tokens = list(text), list(text)
    state, i = "code", 0
    while i < len(text):
        char = text[i]
        if state == "line":
            for view in (code, tokens):
                view[i] = "\n" if char == "\n" else " "
            if char == "\n":
                state = "code"
            i += 1
            continue
        if state == "block":
            for view in (code, tokens):
                view[i] = "\n" if char == "\n" else " "
            if text.startswith("*/", i):
                for view in (code, tokens):
                    view[i] = view[i + 1] = " "
                i += 2
                state = "code"
            else:
                i += 1
            continue
        if state in ('"', "'", "`"):
            tokens[i] = "\n" if char == "\n" else " "
            if state != "`" and char == "\\" and i + 1 < len(text):
                i += 1
                tokens[i] = "\n" if text[i] == "\n" else " "
            elif char == state:
                state = "code"
            i += 1
            continue
        if text.startswith("//", i):
            for view in (code, tokens):
                view[i] = view[i + 1] = " "
            i += 2
            state = "line"
            continue
        if text.startswith("/*", i):
            for view in (code, tokens):
                view[i] = view[i + 1] = " "
            i += 2
            state = "block"
            continue
        if char in ('"', "'", "`"):
            tokens[i] = " "
            state = char
        i += 1
    return "".join(code), "".join(tokens)


def rs_views(text):
    """Rust 视图：code 去注释；tokens 另去字符串与字符字面量（块注释嵌套、raw string 按 # 数闭合）。"""
    code, tokens = list(text), list(text)
    state, i, depth, hashes = "code", 0, 0, 0

    def blank(view, start, stop):
        for offset in range(start, stop):
            view[offset] = "\n" if text[offset] == "\n" else " "

    while i < len(text):
        char = text[i]
        if state == "line":
            blank(code, i, i + 1)
            blank(tokens, i, i + 1)
            if char == "\n":
                state = "code"
            i += 1
            continue
        if state == "block":
            if text.startswith("/*", i):
                blank(code, i, i + 2)
                blank(tokens, i, i + 2)
                depth += 1
                i += 2
            elif text.startswith("*/", i):
                blank(code, i, i + 2)
                blank(tokens, i, i + 2)
                depth -= 1
                i += 2
                if depth == 0:
                    state = "code"
            else:
                blank(code, i, i + 1)
                blank(tokens, i, i + 1)
                i += 1
            continue
        if state == "string":
            blank(tokens, i, i + 1)
            if char == "\\" and i + 1 < len(text):
                blank(tokens, i + 1, i + 2)
                i += 2
                continue
            if char == '"':
                state = "code"
            i += 1
            continue
        if state == "raw":
            if char == '"' and text.startswith('"' + "#" * hashes, i):
                blank(tokens, i, i + 1 + hashes)
                i += 1 + hashes
                state = "code"
                continue
            blank(tokens, i, i + 1)
            i += 1
            continue
        if text.startswith("//", i):
            blank(code, i, i + 2)
            blank(tokens, i, i + 2)
            i += 2
            state = "line"
            continue
        if text.startswith("/*", i):
            blank(code, i, i + 2)
            blank(tokens, i, i + 2)
            depth = 1
            i += 2
            state = "block"
            continue
        if char in "rb" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            raw = re.match(r'(?:br|r)(#*)"', text[i:])
            if raw:
                hashes = len(raw.group(1))
                blank(tokens, i, i + raw.end())
                i += raw.end()
                state = "raw"
                continue
        if char == "'":
            literal = re.match(r"'(?:\\.|[^'\\\n])'", text[i:])
            if literal:
                blank(tokens, i, i + literal.end())
                i += literal.end()
                continue
        if char == '"':
            blank(tokens, i, i + 1)
            i += 1
            state = "string"
            continue
        i += 1
    return "".join(code), "".join(tokens)


def declared_symbols(text):
    _, tokens = go_views(text)
    symbols = set(re.findall(r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)?\(", tokens))
    symbols.update(re.findall(r"\btype\s+([A-Za-z_]\w*)\b", tokens))
    symbols.update(re.findall(r"\b(?:const|var)\s+([A-Za-z_]\w*)\b", tokens))
    for match in re.finditer(r"\b(?:const|var)\s*\(", tokens):
        depth, i, body = 1, match.end(), []
        while i < len(tokens) and depth:
            char = tokens[i]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    break
            body.append(char)
            i += 1
        depth = 0
        for line in "".join(body).splitlines():
            if depth == 0:
                declaration = re.match(r"\s*([A-Za-z_]\w*)\s*(?=,|\s|\[|$)", line)
                if declaration:
                    symbols.add(declaration.group(1))
            depth += line.count("(") - line.count(")")
    return symbols


def balanced_end(text, start, opening, closing):
    depth = 0
    for index in range(start, len(text)):
        if text[index] == opening:
            depth += 1
        elif text[index] == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def test_functions(text):
    _, tokens = go_views(text)
    functions = {}
    for match in re.finditer(r"\bfunc\s+(Test[A-Z0-9_][A-Za-z0-9_]*)\s*\(", tokens):
        signature_end = balanced_end(tokens, match.end() - 1, "(", ")")
        if signature_end is None:
            continue
        brace = tokens.find("{", signature_end + 1)
        if brace < 0:
            continue
        body_end = balanced_end(tokens, brace, "{", "}")
        if body_end is None:
            continue
        functions.setdefault(match.group(1), []).append(tokens[brace + 1:body_end])
    return functions


def py_views(text):
    code, tokens = list(text), list(text)
    state, i, quote = "code", 0, ""
    while i < len(text):
        char = text[i]
        if state == "line":
            for view in (code, tokens):
                view[i] = "\n" if char == "\n" else " "
            if char == "\n":
                state = "code"
            i += 1
            continue
        if state == "string":
            tokens[i] = "\n" if char == "\n" else " "
            if char == "\\" and i + 1 < len(text):
                i += 1
                tokens[i] = "\n" if text[i] == "\n" else " "
            elif text.startswith(quote, i):
                for offset in range(len(quote)):
                    tokens[i + offset] = " "
                i += len(quote) - 1
                state = "code"
            i += 1
            continue
        if char == "#":
            code[i] = tokens[i] = " "
            state = "line"
        elif text.startswith('"""', i) or text.startswith("'''", i):
            quote = text[i:i + 3]
            tokens[i] = tokens[i + 1] = tokens[i + 2] = " "
            i += 2
            state = "string"
        elif char in ('"', "'"):
            tokens[i] = " "
            quote = char
            state = "string"
        i += 1
    return "".join(code), "".join(tokens)


def python_tree(text):
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None


def python_body_view(text, node):
    if not node.body:
        return ""
    lines = text.splitlines()
    start = node.body[0].lineno - 1
    end = node.end_lineno or node.body[-1].lineno
    _, tokens = py_views("\n".join(lines[start:end]))
    return tokens


def python_symbols(text):
    """测试符号 = def test_* 与 class Test* 的 test_* 方法（附函数体）；其余模块级 def/class/赋值名为生产符号。"""
    tree = python_tree(text)
    production, tests = set(), {}
    if tree is None:
        return production, tests
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test"):
                tests.setdefault(node.name, []).append(python_body_view(text, node))
            else:
                production.add(node.name)
        elif isinstance(node, ast.ClassDef):
            if node.name.startswith("Test"):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                        tests.setdefault(sub.name, []).append(python_body_view(text, sub))
            else:
                production.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        production.add(name.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            production.add(node.target.id)
    return production, tests


def python_declared_symbols(text):
    tree = python_tree(text)
    symbols = set()
    if tree is None:
        return symbols
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        symbols.add(name.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            symbols.add(node.target.id)
    return symbols


def py_function_declared(text, symbol):
    return symbol in python_declared_symbols(text)


def py_function_references(text, symbol):
    tree = python_tree(text)
    if tree is None:
        return 0
    declared = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name) and name.id == symbol:
                        declared.add(id(name))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == symbol:
            if id(node) not in declared:
                count += 1
        elif isinstance(node, ast.Attribute) and node.attr == symbol:
            count += 1
    return count


def rs_declarations(text):
    """Rust 生产符号：正则识别的 fn/struct/enum/const/static 声明名。"""
    _, tokens = rs_views(text)
    symbols = set(re.findall(r"\bfn\s+([A-Za-z_]\w*)", tokens))
    symbols.update(re.findall(r"\b(?:struct|enum)\s+([A-Za-z_]\w*)", tokens))
    symbols.update(re.findall(r"\b(?:const|static)\s+(?:mut\s+)?([A-Za-z_]\w*)\s*:", tokens))
    return symbols


def rs_function_body(tokens, match):
    """从 fn 名匹配处取函数体：跳过泛型/where 至参数表，取匹配花括号内文（简易扫描）。"""
    cursor = match.end()
    while cursor < len(tokens) and tokens[cursor] not in "(;{":
        cursor += 1
    if cursor >= len(tokens) or tokens[cursor] != "(":
        return None
    signature_end = balanced_end(tokens, cursor, "(", ")")
    if signature_end is None:
        return None
    brace = tokens.find("{", signature_end + 1)
    semi = tokens.find(";", signature_end + 1)
    if brace < 0 or (0 <= semi < brace):
        return None
    body_end = balanced_end(tokens, brace, "{", "}")
    if body_end is None:
        return None
    return tokens[brace + 1:body_end]


def rs_functions(text, annotated_only):
    """fn 名到函数体列表；annotated_only 时仅取 #[test] 注解后的 fn。"""
    _, tokens = rs_views(text)
    if annotated_only:
        matches = []
        for attribute in re.finditer(r"#\[\s*test\s*\]", tokens):
            match = re.compile(r"\bfn\s+([A-Za-z_]\w*)").search(tokens, attribute.end())
            if match is not None:
                matches.append(match)
    else:
        matches = list(re.finditer(r"\bfn\s+([A-Za-z_]\w*)", tokens))
    functions = {}
    for match in matches:
        body = rs_function_body(tokens, match)
        if body is not None:
            functions.setdefault(match.group(1), []).append(body)
    return functions


def rs_declaration_patterns(symbol):
    name = re.escape(symbol)
    return (
        rf"\bfn\s+{name}\b",
        rf"\b(?:struct|enum)\s+{name}\b",
        rf"\b(?:const|static)\s+(?:mut\s+)?{name}\b",
    )


def rs_function_declared(text, symbol):
    _, tokens = rs_views(text)
    return any(re.search(pattern, tokens) for pattern in rs_declaration_patterns(symbol))


def rs_function_references(text, symbol):
    _, tokens = rs_views(text)
    for pattern in rs_declaration_patterns(symbol):
        tokens = re.sub(pattern, " ", tokens)
    return len(re.findall(rf"\b{re.escape(symbol)}\b", tokens))


def rs_symbol_exposed(text, symbol):
    """Rust 导出判定：声明所在行含 pub 修饰即视为导出（按字面口径，pub(crate) 亦含 pub）。"""
    _, tokens = rs_views(text)
    for line in tokens.splitlines():
        if re.search(r"\bpub\b", line) and any(
                re.search(pattern, line) for pattern in rs_declaration_patterns(symbol)):
            return True
    return False


def repo_for(change):
    for parent in (change, *change.parents):
        if parent.name == "changes" and parent.parent.name == "openspec":
            return parent.parent.parent
    return None


def extra_roots():
    raw = os.environ.get("CLOSURE_EXTRA_ROOTS", "")
    roots = []
    for item in raw.split(os.pathsep):
        item = item.strip()
        if item and os.path.isdir(item):
            roots.append(os.path.abspath(item))
    return roots


def repo_file(roots, relative):
    if not relative or os.path.isabs(relative):
        return None
    for repo in roots:
        repo = os.fspath(repo)
        path = os.path.abspath(os.path.join(repo, relative))
        try:
            inside = os.path.commonpath((repo, path)) == repo
        except ValueError:
            continue
        if inside and os.path.isfile(path):
            return path
    return None


def root_for(path, roots):
    best = None
    for repo in roots:
        repo = os.fspath(repo)
        try:
            if os.path.commonpath((repo, path)) == repo and (best is None or len(repo) > len(best)):
                best = repo
        except ValueError:
            continue
    return best


def read_text(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def read_table(path, fields, lines, label):
    if not os.path.isfile(path):
        return None, 0
    raw_lines = read_text(path).splitlines()
    if not raw_lines or raw_lines[0].split("\t") != list(fields):
        errors = fail(lines, f"closure:{label} 表头须为 {' | '.join(fields)}", "closure:表头")
        return None, errors
    rows, errors = [], 0
    for number, raw in enumerate(raw_lines[1:], 2):
        if not raw or raw.startswith("#"):
            continue
        cells = raw.split("\t")
        if len(cells) != len(fields):
            errors += fail(lines, f"closure:{label}:{number} 列数 {len(cells)}≠{len(fields)}",
                           "closure:列数")
            continue
        rows.append(dict(zip(fields, cells)))
    return rows, errors


PRODUCT_DIR_RE = re.compile(r"(?<![\w./-])((?:memory|runtime|assembly|api|tool|features|cli|internal|skills|crates)/)")


def product_go_leaf(line):
    for path in GO_PATH_RE.findall(line):
        normalized = path[2:] if path.startswith("./") else path
        if normalized.endswith("_test.go") or normalized.split("/", 1)[0] in NON_PRODUCT_PREFIXES:
            continue
        return True
    for path in PY_PATH_RE.findall(line):
        normalized = path[2:] if path.startswith("./") else path
        if py_test_path(normalized) or normalized.split("/", 1)[0] in NON_PRODUCT_PREFIXES:
            continue
        return True
    for path in RS_PATH_RE.findall(line):
        normalized = path[2:] if path.startswith("./") else path
        if rs_test_path(normalized) or normalized.split("/", 1)[0] in NON_PRODUCT_PREFIXES:
            continue
        return True
    if "写面：" not in line:
        return False
    write = line.split("写面：", 1)[1].split("——", 1)[0]
    if not PRODUCT_DIR_RE.search(write):
        return False
    cleaned = write.replace("`", "").strip()
    return re.match(r"^[\w./+*{},\-]+\s+测试(?:\s|（|$)", cleaned) is None


def scan_repo(roots, needed, needed_tests):
    """Collect test functions plus the production declarations the ledger
    actually asks for. Big generated sources are only parsed when they carry
    test markers or one of the needed symbols, keeping cross-tree scans cheap.
    """
    tests, production, cache, seen = {}, set(), {}, set()
    for repo in roots:
        repo = os.fspath(repo)
        for root, dirs, files in os.walk(repo):
            dirs[:] = sorted(name for name in dirs if name not in {".git", "node_modules", "vendor", "target"})
            for name in sorted(files):
                if not name.endswith((".go", ".py", ".rs")):
                    continue
                path = os.path.join(root, name)
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                text = read_text(path)
                cache[path] = text
                relative = os.path.relpath(path, repo)
                wants_tests = any(marker in text for marker in needed_tests)
                if name.endswith(".go"):
                    test_file = name.endswith("_test.go")
                    if test_file or (wants_tests and "func Test" in text):
                        for symbol, bodies in test_functions(text).items():
                            tests.setdefault(symbol, []).extend((path, body) for body in bodies)
                    if not test_file:
                        for symbol in needed:
                            if symbol in text and function_declared(text, symbol):
                                production.add(symbol)
                elif name.endswith(".py"):
                    if py_test_path(relative) or (wants_tests and ("def test" in text or "class Test" in text)):
                        _, py_tests = python_symbols(text)
                        for symbol, bodies in py_tests.items():
                            tests.setdefault(symbol, []).extend((path, body) for body in bodies)
                    for symbol in needed:
                        if symbol in text and py_function_declared(text, symbol):
                            production.add(symbol)
                else:
                    if rs_test_path(relative):
                        found = rs_functions(text, annotated_only=False)
                    elif wants_tests and "#[test]" in text:
                        found = rs_functions(text, annotated_only=True)
                    else:
                        found = {}
                    for symbol, bodies in found.items():
                        tests.setdefault(symbol, []).extend((path, body) for body in bodies)
                    for symbol in needed:
                        if symbol in text and rs_function_declared(text, symbol):
                            production.add(symbol)
    return tests, production, cache


def function_declared(text, symbol):
    _, tokens = go_views(text)
    return re.search(rf"\bfunc\s+(?:\([^)]*\)\s*)?{re.escape(symbol)}\s*\(", tokens) is not None


def function_references(text, symbol):
    _, tokens = go_views(text)
    tokens = re.sub(rf"\bfunc\s+(?:\([^)]*\)\s*)?{re.escape(symbol)}\s*\(", "func (", tokens)
    return len(re.findall(rf"\b{re.escape(symbol)}\b", tokens))


def present(value):
    return bool(value.strip()) and value.strip() != "-"


def main():
    if len(sys.argv) != 2:
        print("usage: closure.py <change-dir>")
        return 2
    change = Path(sys.argv[1]).resolve()
    lines, bad = [], 0
    repo = repo_for(change)
    if repo is None:
        bad = fail(lines, "closure:change-dir 须位于 <repo>/openspec/changes/ 下", "closure:位置不合")
        print("\n".join(lines))
        return 1

    task_files = []
    top_tasks = os.path.join(change, "tasks.md")
    if os.path.isfile(top_tasks):
        task_files.append(top_tasks)
    domains = os.path.join(change, "changes")
    if os.path.isdir(domains):
        task_files.extend(sorted(os.path.join(domains, name, "tasks.md") for name in os.listdir(domains)
                                 if os.path.isfile(os.path.join(domains, name, "tasks.md"))))
    if not task_files:
        bad += fail(lines, "closure:缺 tasks.md", "closure:tasks缺失")
        print("\n".join(lines))
        return 1

    leaves, counts = {}, {}
    for path in task_files:
        relative = os.path.relpath(path, change)
        for line in read_text(path).splitlines():
            match = LEAF_RE.match(line)
            if not match:
                continue
            leaf_id = match.group(1)
            counts[leaf_id] = counts.get(leaf_id, 0) + 1
            leaves.setdefault(leaf_id, []).append((relative, line))
    duplicate_leaves = sorted(leaf_id for leaf_id, count in counts.items() if count > 1)
    if duplicate_leaves:
        bad += fail(lines, f"closure:leaf_id 不唯一 {duplicate_leaves}", "closure:叶号重复")
    else:
        ok(lines, "closure:leaf_id 唯一", "closure:叶号唯一")
    product_leaves = {leaf_id: entries[0] for leaf_id, entries in leaves.items()
                      if len(entries) == 1 and product_go_leaf(entries[0][1])}

    closure_rows, closure_errors = read_table(os.path.join(change, "acceptance", "closure.tsv"), CLOSURE_FIELDS, lines, "closure.tsv")
    derived_rows, derived_errors = read_table(os.path.join(change, "acceptance", "derived.tsv"), DERIVED_FIELDS, lines, "derived.tsv")
    bad += closure_errors + derived_errors
    closure_rows = closure_rows or []
    derived_rows = derived_rows or []
    by_leaf = {}
    for row in closure_rows:
        leaf_id = row["leaf_id"]
        if leaf_id not in leaves:
            bad += fail(lines, f"closure:{leaf_id or '<空>'} leaf_id 不存在", "closure:叶号不存在")
        if leaf_id in by_leaf:
            bad += fail(lines, f"closure:{leaf_id or '<空>'} closure 条重复", "closure:条重复")
        else:
            by_leaf[leaf_id] = row
    missing = sorted(set(product_leaves) - set(by_leaf))
    for leaf_id in missing:
        relative, _ = product_leaves[leaf_id]
        bad += fail(lines, f"closure:产品叶缺账 {leaf_id} ({relative})", "closure:产品叶缺账")
    if not missing and product_leaves:
        ok(lines, f"closure:产品叶覆盖 {len(product_leaves)}", "closure:产品叶覆盖")
    elif not product_leaves:
        ok(lines, "closure:无产品 Go 叶", "closure:无产品叶")

    roots = [os.fspath(repo)] + extra_roots()

    def relative_of(path):
        base = root_for(path, roots)
        return os.path.relpath(path, base) if base else path

    needed = set()
    for row in closure_rows:
        for field in ("entry_symbol", "recovery_anchor"):
            value = row[field].strip()
            if present(value):
                needed.add(value)
    for row in derived_rows:
        for field in ("invalidated_by", "rebuilt_by"):
            value = row[field].strip()
            if present(value):
                needed.add(value)
    needed_tests = set()
    for row in closure_rows:
        for field in ("e2e_anchor", "failure_anchor", "recovery_anchor"):
            value = row[field].strip()
            if present(value):
                needed_tests.add(value)
    tests, production, cache = scan_repo(roots, needed, needed_tests)

    def symbols_in(relative):
        path = repo_file(roots, relative)
        if path is None or not os.path.isfile(path):
            return None
        if path not in cache:
            cache[path] = read_text(path)
        if path.endswith(".py"):
            return python_declared_symbols(cache[path])
        if path.endswith(".rs"):
            return rs_declarations(cache[path])
        return declared_symbols(cache[path])

    derived = {}
    authorities = {}
    for row in derived_rows:
        structure = row["structure"].strip()
        if not structure:
            bad += fail(lines, "closure:derived structure 为空", "closure:派生结构为空")
            continue
        if structure in derived:
            bad += fail(lines, f"closure:derived:{structure} 条重复", "closure:派生重复")
        authority = row["authority"].strip()
        if not authority:
            bad += fail(lines, f"closure:derived:{structure} authority 为空", "closure:权威为空")
        elif authority in authorities:
            bad += fail(lines, f"closure:derived:{structure} authority 重复 {authority}", "closure:权威重复")
        else:
            authorities[authority] = structure
        evidence = row["evidence_file"].strip()
        path = repo_file(roots, evidence)
        if path is None or not os.path.isfile(path) or not evidence.endswith((".go", ".py", ".rs")):
            bad += fail(lines, f"closure:derived:{structure} evidence_file 缺失或非 Go/Py/Rs {evidence}",
                        "closure:证据文件缺失")
            symbols = None
        else:
            symbols = symbols_in(evidence)
        for field in ("invalidated_by", "rebuilt_by"):
            symbol = row[field].strip()
            if not present(symbol):
                bad += fail(lines, f"closure:derived:{structure} {field} 为空", "closure:派生字段为空")
            elif symbols is not None and symbol not in symbols:
                bad += fail(lines, f"closure:derived:{structure} {field} 未声明 {symbol}",
                            "closure:派生字段未声明")
        if structure not in derived:
            derived[structure] = row
    if derived_rows and not bad:
        ok(lines, f"closure:derived 登记 {len(derived)}", "closure:派生登记")

    def unique_test(anchor, label):
        nonlocal bad
        matches = tests.get(anchor, [])
        if len(matches) != 1:
            bad += fail(lines, f"closure:{label} {'缺失' if not matches else '不唯一'} {anchor or '<空>'}",
                        "closure:锚不唯一")
            return None
        return matches[0]

    for row in closure_rows:
        leaf_id = row["leaf_id"].strip() or "<空>"
        entry = row["entry_file"].strip()
        entry_path = repo_file(roots, entry)
        normalized_entry = entry[2:] if entry.startswith("./") else entry
        if entry.endswith("_test.go") or (entry.endswith(".py") and py_test_path(normalized_entry)) \
                or (entry.endswith(".rs") and rs_test_path(normalized_entry)):
            bad += fail(lines, f"closure:{leaf_id} entry_file 指测试文件 {entry}", "closure:入口指测试")
        elif not entry.endswith((".go", ".py", ".rs")):
            bad += fail(lines, f"closure:{leaf_id} entry_file 非 Go/Py/Rs {entry or '<空>'}", "closure:入口非源码")
        elif entry_path is None or not os.path.isfile(entry_path):
            bad += fail(lines, f"closure:{leaf_id} entry_file 缺失 {entry}", "closure:入口缺失")
        symbol = row["entry_symbol"].strip()
        symbols = symbols_in(entry) if entry_path is not None and os.path.isfile(entry_path) else None
        if not present(symbol):
            bad += fail(lines, f"closure:{leaf_id} entry_symbol 为空", "closure:入口符号为空")
        elif symbols is not None and symbol not in symbols:
            bad += fail(lines, f"closure:{leaf_id} entry_symbol 未声明 {symbol}", "closure:入口符号未声明")
        is_internal = False
        if present(symbol):
            if entry.endswith(".py"):
                is_internal = symbol.startswith("_")
            elif entry.endswith(".rs"):
                is_internal = (symbols is not None and symbol in symbols
                               and not rs_symbol_exposed(cache[entry_path], symbol))
            else:
                is_internal = symbol[0].islower()
        if symbols is not None and symbol in symbols and is_internal:
            entry_text = cache[entry_path]
            if entry_path.endswith(".py"):
                declared = py_function_declared(entry_text, symbol)
            elif entry_path.endswith(".rs"):
                declared = rs_function_declared(entry_text, symbol)
            else:
                declared = function_declared(entry_text, symbol)
            if declared:
                references = 0
                for path, text in cache.items():
                    if symbol not in text:
                        continue
                    if path.endswith(".go"):
                        if not path.endswith("_test.go"):
                            references += function_references(text, symbol)
                    elif path.endswith(".rs"):
                        if not rs_test_path(relative_of(path)):
                            references += rs_function_references(text, symbol)
                    elif path.endswith(".py") and not py_test_path(relative_of(path)):
                        references += py_function_references(text, symbol)
                if references == 0:
                    bad += fail(lines, f"closure:{leaf_id} entry_symbol 仅测试可达，无生产引用 {symbol}",
                                "closure:入口仅测试可达")
        e2e = row["e2e_anchor"].strip()
        e2e_test = unique_test(e2e, f"{leaf_id} e2e_anchor")
        if e2e_test is not None and present(symbol):
            _, body = e2e_test
            if re.search(rf"\b{re.escape(symbol)}\b", body) is None:
                bad += fail(lines, f"closure:{leaf_id} e2e 未引用 entry_symbol {symbol}", "closure:e2e未引用")
        failure = row["failure_anchor"].strip()
        unique_test(failure, f"{leaf_id} failure_anchor")
        for field in ("post_disk", "post_memory", "post_retry"):
            if not present(row[field]):
                bad += fail(lines, f"closure:{leaf_id} {field} 为空", "closure:后置为空")
        recovery = row["recovery_anchor"].strip()
        if not present(recovery):
            bad += fail(lines, f"closure:{leaf_id} recovery_anchor 为空", "closure:恢复锚为空")
        elif recovery not in tests and recovery not in production:
            bad += fail(lines, f"closure:{leaf_id} recovery_anchor 缺失 {recovery}", "closure:恢复锚缺失")
        names = [name.strip() for name in row["derived"].split(",") if name.strip()]
        for name in names:
            if name not in derived:
                bad += fail(lines, f"closure:{leaf_id} derived 未登记 {name}", "closure:派生未登记")

    if not bad:
        ok(lines, "closure:全部账项在场", "closure:全部账项在场")
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        lines = []
        fail(lines, f"closure:{error}", "closure:异常")
        print("\n".join(lines))
        sys.exit(1)
