#!/usr/bin/env python3
"""运行器归属（⚙ runner）。

用例结果只取运行器进程的事件流，命令里其他进程的输出不计入；
用例名须在被解析的测试文件里有声明。

用法（供 claims.py 调用）: run_claim(command, test, cwd) -> dict
  rc / passed / failed  运行器进程退出码；与 test 匹配的通过、失败事件数
  declared              test 是否在测试文件中声明
  problem               非空即不可判：命令语法不支持、无运行器、事件流不可解析、测试文件不可解析
命令语法：只接受 cd、环境变量前缀与 &&；管道、分号、重定向、命令替换不支持。
运行器：unittest、cargo test、vitest、pytest、go test，各配一个声明适配器。
"""
import ast
import json
import os
import re
import shlex
import subprocess
import tomllib

ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
BAD_CHARS = set(";|<>&`")
UNITTEST_HEAD = re.compile(r"\(([\w.]+)\)\s*\.\.\.")
UNITTEST_SUMMARY = re.compile(r"^(FAIL|ERROR): \S+ \(([\w.]+)\)")
# 找 Cargo.toml、走测试目录时都不进这三类目录
SKIP_DIRS = {"target", "node_modules", ".git"}
# 事件流无具名用例时给出的补救办法（各运行器打印逐用例结果的开关）
NO_EVENT_TIP = {
    "vitest": "vitest run 须加 --reporter=verbose",
    "go": "go test 须加 -v",
    "pytest": "pytest 须加 -v",
    "cargo": "cargo test 默认打印逐用例行，须确认未加 --quiet 且测试目标确实运行",
}
# 找不到声明文件时点名缺的定位手段
NO_DECL_TIP = {
    "cargo": "cargo 命令须带 -p <crate>，且 cwd 下须有同名 Cargo.toml",
    "vitest": "命令须点名存在的测试文件",
    "pytest": "命令须点名存在的测试文件",
}


def split_chain(command):
    """按未加引号的 && 把命令拆成进程链，每段保留原文；含不支持的 shell 语法返回 None。"""
    segments, current, quote, index = [], [], None, 0
    while index < len(command):
        char = command[index]
        if quote:
            if char == quote:
                quote = None
            current.append(char)
        elif char in "'\"":
            quote = char
            current.append(char)
        elif command.startswith("&&", index):
            segments.append("".join(current))
            current = []
            index += 1
        else:
            current.append(char)
        index += 1
    segments.append("".join(current))
    chain = []
    for raw in segments:
        if not raw.strip():
            return None
        try:
            argv = shlex.split(raw, posix=True)
        except ValueError:
            return None
        if any(not ASSIGN.match(token) and BAD_CHARS & set(token) for token in argv):
            return None
        chain.append((raw.strip(), argv))
    return chain or None


def kind_of(argv):
    body = [token for token in argv if not ASSIGN.match(token)]
    if not body:
        return None, body
    head = body[0]
    if head == "cd":
        return "cd", body
    if head in ("python3", "python") and body[1:3] == ["-m", "unittest"]:
        return "unittest", body
    if head == "cargo" and body[1:2] == ["test"]:
        return "cargo", body
    if (head == "vitest" and body[1:2] == ["run"]) or (head == "npx" and body[1:4] == ["vitest", "run"]):
        return "vitest", body
    if head == "pytest" or (head in ("python3", "python") and body[1:3] == ["-m", "pytest"]):
        return "pytest", body
    if head == "go" and body[1:2] == ["test"]:
        return "go", body
    return None, body


def run_chain(command, cwd):
    chain = split_chain(command)
    if chain is None:
        return None, "命令语法不支持（只接受 cd、环境变量前缀与 &&）"
    seen, cwd_now = None, cwd
    for raw, argv in chain:
        kind, body = kind_of(argv)
        if kind == "cd":
            if len(body) != 2:
                return None, "cd 须带单一目录"
            cwd_now = body[1] if os.path.isabs(body[1]) else os.path.join(cwd_now, body[1])
            continue
        proc = subprocess.run(raw, shell=True, cwd=cwd_now, capture_output=True, text=True)
        if kind:
            if seen is not None:
                return None, "命令含多个运行器进程"
            seen = (kind, body, proc.returncode, proc.stdout + proc.stderr)
        if proc.returncode != 0:
            break
    if seen is None:
        return None, "命令无测试运行器进程"
    return (seen[0], seen[1], seen[2], seen[3], cwd_now), None


def events(kind, out):
    found, pending, failed = [], None, set()
    for raw in out.splitlines():
        if kind != "unittest":
            break
        line = raw.rstrip()
        # 末尾失败汇总是权威：流式状态可能被警告正文里的状态词误记
        summary = UNITTEST_SUMMARY.match(line)
        if summary:
            failed.add(summary.group(2))
            continue
        match = UNITTEST_HEAD.search(line)
        if not match:
            # 警告或回溯夹在“...”与状态之间时，状态独占后续某一行
            if pending and line in ("ok", "FAIL", "ERROR"):
                found.append((pending, line == "ok"))
                pending = None
            continue
        tail = line[match.end():].strip()
        if tail in ("ok", "FAIL", "ERROR"):
            found.append((match.group(1), tail == "ok"))
            pending = None
        else:
            pending = match.group(1)
    return [(name, ok and name not in failed) for name, ok in found]


CARGO_LINE = re.compile(r"^test (\S+) \.\.\. (ok|FAILED|ignored)")
# 末段耗时在 verbose reporter 里写作 `3ms`，也有版本写作 `(3ms)`
VITEST_LINE = re.compile(
    r"^([✓×✗])\s+(.*?)(?:\s+\(\d+(?:\.\d+)?\s*m?s\)|\s+\d+(?:\.\d+)?\s*m?s)?\s*$")
PYTEST_LINE = re.compile(r"^(\S+?)::(.+?) (PASSED|FAILED|ERROR)(?:\s|$)")


def runner_events(kind, out):
    """各运行器的具名用例事件；三元组 (名字, 是否通过, 是否计入)。"""
    found = []
    for raw in out.splitlines():
        line = raw.rstrip()
        if kind == "cargo":
            match = CARGO_LINE.match(line.strip())
            if match:
                # ignored 既非通过也非失败：计入具名事件但不计数
                found.append((match.group(1), match.group(2) == "ok", match.group(2) != "ignored"))
        elif kind == "vitest":
            # 默认 reporter 的 `✓ 文件 (N tests)` 只是文件级汇总，不具名用例
            if " > " not in line:
                continue
            match = VITEST_LINE.match(line.strip())
            if match:
                found.append((match.group(2).rsplit(" > ", 1)[-1].strip(), match.group(1) == "✓", True))
        elif kind == "pytest":
            match = PYTEST_LINE.match(line)
            if match:
                found.append((match.group(2), match.group(3) == "PASSED", True))
    return found


GO_TEST_LINE = re.compile(r"^--- (PASS|FAIL): (\S+)")


def go_events(out):
    """go 用例结果：优先 go test -json 事件，其次 -v 的 --- PASS/FAIL 行。"""
    found = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("Test") and event.get("Action") in ("pass", "fail"):
            found.append((event["Test"], event["Action"] == "pass"))
    if found:
        return found
    for line in out.splitlines():
        match = GO_TEST_LINE.match(line.strip())
        if match:
            found.append((match.group(2), match.group(1) == "PASS"))
    return found


def case_events(kind, out):
    """五个运行器的具名用例事件，统一为三元组 (名字, 是否通过, 是否计入)。"""
    if kind == "unittest":
        return [(name, ok, True) for name, ok in events(kind, out)]
    if kind == "go":
        return [(name, ok, True) for name, ok in go_events(out)]
    return runner_events(kind, out)


def go_targets(argv):
    """一条 go test 命令的包参数；跳过 -run 这类带值的旗标。"""
    takes_value = {"-run", "-timeout", "-count", "-p", "-cpu", "-tags", "-shuffle", "-parallel", "-vet"}
    targets, skip = [], False
    for token in argv[2:]:
        if skip:
            skip = False
            continue
        if token in takes_value:
            skip = True
            continue
        if token.startswith("-"):
            continue
        if token == "." or re.match(r"^(\./|/|\.\.\.|[\w.~-]+/)", token):
            targets.append(token)
    return targets


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def go_declared(argv, cwd, test):
    pattern = re.compile(rf"^func {re.escape(test)}\(", re.M)
    # 没有目录参数时按当前目录，与 go test 的默认一致
    for target in go_targets(argv) or ["."]:
        base = cwd if target == "." else os.path.join(cwd, target)
        if target.endswith("/...") or target == "...":
            root = base[:-4] if target.endswith("/...") else base
            if not os.path.isdir(root):
                continue
            for here, _, names in os.walk(root):
                for name in names:
                    if not name.endswith("_test.go"):
                        continue
                    if pattern.search(read_text(os.path.join(here, name))):
                        return True
            continue
        if not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            if not name.endswith("_test.go"):
                continue
            if pattern.search(read_text(os.path.join(base, name))):
                return True
    return False


def source_files(args, suffixes, cwd):
    """命令点名且确实存在的文件、或目录下的源码文件；跳过旗标，按点名次序去重。"""
    found, seen = [], set()
    for token in args:
        if token.startswith("-"):
            continue
        target = token.split("::", 1)[0]
        path = target if os.path.isabs(target) else os.path.join(cwd, target)
        if os.path.isdir(path):
            paths = []
            for here, dirs, files in os.walk(path):
                dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
                paths += [os.path.join(here, name) for name in sorted(files)]
        else:
            paths = [path]
        for candidate in paths:
            if candidate.endswith(suffixes) and candidate not in seen and os.path.isfile(candidate):
                seen.add(candidate)
                found.append(candidate)
    return found


CARGO_TEST_ATTR = re.compile(r"#\s*\[\s*test\s*\]")
CARGO_ATTR = re.compile(r"^#\s*\[")
CARGO_FN = re.compile(r"\bfn\s+([A-Za-z_]\w*)\s*\(")


def manifest_name(path):
    try:
        with open(path, "rb") as handle:
            package = tomllib.load(handle).get("package")
    except (OSError, ValueError):
        return None
    return package.get("name") if isinstance(package, dict) else None


def cargo_home(cwd, crate):
    """cwd 下 [package].name 为 crate 的 Cargo.toml 所在目录；深度不超过 4，浅者优先。"""
    queue, at = [(cwd, 0)], 0
    while at < len(queue):
        here, depth = queue[at]
        at += 1
        try:
            names = sorted(os.listdir(here))
        except OSError:
            continue
        if "Cargo.toml" in names and manifest_name(os.path.join(here, "Cargo.toml")) == crate:
            return here
        if depth >= 3:
            continue
        for name in names:
            path = os.path.join(here, name)
            if name not in SKIP_DIRS and os.path.isdir(path):
                queue.append((path, depth + 1))
    return None


def cargo_crate(args):
    """`-p demo`、`-pdemo`、`--package demo`、`--package=demo` 里的 crate 名。"""
    for at, token in enumerate(args):
        if token in ("-p", "--package"):
            return args[at + 1] if at + 1 < len(args) else None
        if token.startswith("--package="):
            return token.split("=", 1)[1] or None
        if token.startswith("-p") and token != "-p":
            return token[2:] or None
    return None


def rust_tests(text):
    """`#[test]` 之后、允许夹其他属性宏的 `fn <名字>`。"""
    names, pending = set(), False
    for line in text.splitlines():
        body = line.strip()
        if not body or body.startswith("//"):
            continue
        if pending:
            if CARGO_ATTR.match(body):
                continue
            fn = CARGO_FN.search(body)
            if fn:
                names.add(fn.group(1))
            pending = False
            continue
        attr = CARGO_TEST_ATTR.search(body)
        if not attr:
            continue
        fn = CARGO_FN.search(body[attr.end():])
        if fn:
            names.add(fn.group(1))
        else:
            pending = True
    return names


def rust_sources(root):
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(".rs"):
                yield os.path.join(here, name)


def cargo_declared(argv, cwd, test):
    args = argv[2:]
    crate = cargo_crate(args)
    if crate is None:
        return None
    home = cargo_home(cwd, crate)
    if home is None:
        return None
    root = os.path.join(home, "src") if "--lib" in args else home
    if not os.path.isdir(root):
        return None
    for path in rust_sources(root):
        if test in rust_tests(read_text(path)):
            return True
    return False


VITEST_DECL = re.compile(r"""\b(?:it|test)\s*\(\s*(['"`])((?:\\.|[^\\\n])*?)\1""")
PYTEST_DECL = re.compile(r"^\s*def\s+(test_\w+)\s*\(", re.M)


def vitest_declared(argv, cwd, test):
    args = argv[3:] if argv[0] == "npx" else argv[2:]
    files = source_files(args, (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"), cwd)
    if not files:
        return None
    for path in files:
        for line in read_text(path).splitlines():
            if line.strip().startswith(("//", "*")):
                continue
            if test in {match.group(2) for match in VITEST_DECL.finditer(line)}:
                return True
    return False


def pytest_declared(argv, cwd, test):
    args = argv[1:] if argv[0] == "pytest" else argv[3:]
    files = source_files(args, (".py",), cwd)
    if not files:
        return None
    for path in files:
        if test in set(PYTEST_DECL.findall(read_text(path))):
            return True
    return False


def declared(kind, argv, cwd, test):
    if kind == "cargo":
        return cargo_declared(argv, cwd, test)
    if kind == "vitest":
        return vitest_declared(argv, cwd, test)
    if kind == "pytest":
        return pytest_declared(argv, cwd, test)
    if kind == "go":
        return go_declared(argv, cwd, test)
    if kind != "unittest":
        return None
    targets = [token for token in argv[3:] if not token.startswith("-")]
    if not targets:
        return None
    parts = targets[0].split(".")
    path = None
    for size in range(len(parts), 0, -1):
        candidate = os.path.join(cwd, *parts[:size]) + ".py"
        if os.path.isfile(candidate):
            path = candidate
            break
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
    except SyntaxError:
        return None
    names = set()
    module = os.path.relpath(path, cwd)[:-3].replace(os.sep, ".")
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            names.add(node.name)
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name.startswith("test_"):
                    names.add(f"{module}.{node.name}.{item.name}")
        elif isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            names.add(node.name)
            names.add(f"{module}.{node.name}")
    return test in names or test == ".".join(parts[:size])


def matches(event_id, test):
    """点名是完整点分路径或末段用例名；路径里的模块名、类名不算该用例。"""
    dotted = event_id.replace("::", ".")
    return dotted == test or dotted.rsplit(".", 1)[-1] == test


def hits(kind, name, test):
    """事件名与点名的用例是否同一：unittest/cargo/pytest 按完整路径或末段用例名，go 另有子用例前缀。"""
    if kind == "go":
        return name == test or name.startswith(test + "/")
    if kind in ("unittest", "cargo", "pytest"):
        return matches(name, test)
    return name == test


def run_claim(command, test, cwd):
    result = {"rc": None, "passed": 0, "failed": 0, "declared": False, "problem": None}
    seen, problem = run_chain(command, cwd)
    if problem:
        result["problem"] = problem
        return result
    kind, argv, rc, out, cwd_now = seen
    result["rc"] = rc
    found = case_events(kind, out)
    if not found:
        tip = NO_EVENT_TIP.get(kind)
        result["problem"] = "运行器事件流无具名用例" + (f"：{tip}" if tip else "")
        return result
    result["passed"] = sum(1 for name, ok, counted in found
                           if counted and ok and hits(kind, name, test))
    result["failed"] = sum(1 for name, ok, counted in found
                           if counted and not ok and hits(kind, name, test))
    is_declared = declared(kind, argv, cwd_now, test)
    if is_declared is None:
        tip = NO_DECL_TIP.get(kind)
        result["problem"] = "测试文件不可解析，无法核对声明" + (f"：{tip}" if tip else "")
        return result
    result["declared"] = is_declared
    return result
