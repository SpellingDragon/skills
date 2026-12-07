#!/usr/bin/env python3
"""运行器归属（⚙ runner）。

用例结果只取运行器进程的事件流，命令里其他进程的输出不计入；
用例名须在被解析的测试文件里有声明。

用法（供 claims.py 调用）: run_claim(command, test, cwd) -> dict
  rc / passed / failed  运行器进程退出码；与 test 匹配的通过、失败事件数
  declared              test 是否在测试文件中声明
  problem               非空即不可判：命令语法不支持、无运行器、事件流不可解析、测试文件不可解析
批量事件（供完成门调用）: run_all(command, cwd) -> dict
  rc                    整条命令的退出码
  events                全部具名事件 (名字, 是否通过, 是否声明)；事件为空照实返回
  problem               非空即不可核：命令语法不支持、无测试运行器进程、运行器不在原始 PATH
命令语法：接受 cd、环境变量前缀与未加引号的 ;、&&、||、| 与简单重定向（2>&1、2>file、
>file、<file）；引号内的字符不参与切分；命令替换不支持。
命令段内的 PATH 赋值（前置 ...:$PATH 与追加 $PATH:...）只作子进程环境交给 shell。
运行器按调用时进程的 PATH 解析为绝对路径；承载运行器的元素替换为转发器调用——转发器
以绝对路径执行真实运行器，把标准输出与标准错误分别存盘再原样重放，最后以运行器退出码
退出。整条命令仍交 shell 执行，故 ;、&&、||、| 的短路与退出码语义、重定向与下游进程
都照旧；事件只读转发器存下的原始输出，下游对输出的改写不影响判定。
运行器：unittest、cargo test、vitest、pytest、go test，各配一个声明适配器。
"""
import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib

ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
COMMAND_TIP = "命令语法不支持（只接受 cd、环境变量前缀、; && || | 链与简单重定向）"
# 转发器：argv = 暂存的标准输出、暂存的标准错误、真实运行器绝对路径、运行器参数
RELAY = """\
import os
import subprocess
import sys

out_path, err_path, program = sys.argv[1], sys.argv[2], sys.argv[3]
proc = subprocess.run([program, *sys.argv[4:]], capture_output=True)
for path, data in ((out_path, proc.stdout), (err_path, proc.stderr)):
    with open(path, "wb") as handle:
        handle.write(data)
for stream, data in ((sys.stdout.buffer, proc.stdout), (sys.stderr.buffer, proc.stderr)):
    try:
        stream.write(data)
        stream.flush()
    except (BrokenPipeError, ValueError):
        pass
code = proc.returncode
os._exit((code if code >= 0 else 128 - code) & 0xFF)
"""
UNITTEST_HEAD = re.compile(r"\(([\w.]+)\)\s*\.\.\.")
UNITTEST_SUMMARY = re.compile(r"^(FAIL|ERROR): \S+ \(([\w.]+)\)")
# 带文档串的用例把状态另起一行：首行光秃秃写作 `test_x (mod.Cls.test_x)`，
# 次行行尾才是 `<文档串首行> ... ok|FAIL|ERROR`
UNITTEST_NAME = re.compile(r"^([\w.]+) \(([\w.]+)\)$")
UNITTEST_TAIL = re.compile(r"\s+(ok|FAIL|ERROR)$")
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


def lex_command(command):
    """按未加引号的 ; && || | 把命令切成元素原文与元素间操作符；含不支持的语法返回 None。

    重定向留在元素原文里，交给 shell 处理；引号内的字符不参与切分。
    """
    if "`" in command or "$(" in command:
        return None
    elements, operators, current = [], [], []
    quote, index = None, 0
    while index < len(command):
        char = command[index]
        if quote:
            current.append(char)
            if char == "\\" and quote == '"' and index + 1 < len(command):
                index += 1
                current.append(command[index])
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in "'\"":
            quote = char
            current.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            current.append(command[index:index + 2])
            index += 2
            continue
        pair = command[index:index + 2]
        if pair in ("&&", "||"):
            elements.append("".join(current))
            operators.append(pair)
            current = []
            index += 2
            continue
        if char == ";":
            if command.startswith(";;", index):
                return None
            elements.append("".join(current))
            operators.append(char)
            current = []
            index += 1
            continue
        if char == "|":
            elements.append("".join(current))
            operators.append(char)
            current = []
            index += 1
            continue
        if char == "&":
            return None
        if char in "<>":
            following = command[index + 1] if index + 1 < len(command) else ""
            if following in ("(", "<", ">"):
                return None
            if following == "&":
                if char == "<" or not command[index + 2:index + 3].isdigit():
                    return None
                current.append(command[index:index + 3])
                index += 3
                continue
            current.append(char)
            index += 1
            continue
        current.append(char)
        index += 1
    if quote:
        return None
    elements.append("".join(current))
    return elements, operators


def word_spans(text):
    """引号外空白分隔的词在原文中的区间；与 shlex.split 同一套引号与转义规则。"""
    spans, index, size = [], 0, len(text)
    while index < size:
        while index < size and text[index] in " \t":
            index += 1
        if index >= size:
            break
        start, quote = index, None
        while index < size:
            char = text[index]
            if quote:
                if char == "\\" and quote == '"' and index + 1 < size:
                    index += 2
                    continue
                if char == quote:
                    quote = None
                index += 1
                continue
            if char in "'\"":
                quote = char
                index += 1
                continue
            if char == "\\":
                index += 2
                continue
            if char in " \t":
                break
            index += 1
        spans.append((start, min(index, size)))
    return spans


def head_span(text):
    """元素原文里第一个非环境赋值的词（命令名）的区间；没有则 None。"""
    for start, end in word_spans(text):
        try:
            tokens = shlex.split(text[start:end], posix=True)
        except ValueError:
            return None
        token = tokens[0] if tokens else text[start:end]
        if not ASSIGN.match(token):
            return start, end
    return None


def split_chain(command):
    """按未加引号的 ; && || | 把命令切成元素序列，每段保留原文；含不支持的语法返回 None。"""
    lexed = lex_command(command)
    if lexed is None:
        return None
    elements, _ = lexed
    chain = []
    for raw in elements:
        text = raw.strip()
        if not text:
            return None
        try:
            argv = shlex.split(text, posix=True)
        except ValueError:
            return None
        if not argv:
            return None
        chain.append((text, argv))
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


def staged_output(path):
    """转发器存下的原始输出；文件缺失按空串。"""
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return ""


def relay_call(workspace, seat, program, path):
    """元素里替换命令名的那段转发器调用与该元素原始输出的暂存路径。"""
    interpreter = sys.executable or shutil.which("python3", path=path)
    if not interpreter:
        return None, None
    out_path = os.path.join(workspace, f"run{seat}.out")
    err_path = os.path.join(workspace, f"run{seat}.err")
    parts = [interpreter, os.path.join(workspace, "relay.py"), out_path, err_path, program]
    return " ".join(shlex.quote(part) for part in parts), (out_path, err_path)


def run_chain(command, cwd):
    lexed = lex_command(command)
    if lexed is None:
        return None, COMMAND_TIP
    elements, operators = lexed
    chain = []
    for raw in elements:
        text = raw.strip()
        if not text:
            return None, COMMAND_TIP
        try:
            argv = shlex.split(text, posix=True)
        except ValueError:
            return None, COMMAND_TIP
        if not argv:
            return None, COMMAND_TIP
        chain.append((text, argv))
    # 运行器身份只看调用时的进程 PATH：命令里前置 PATH 只作子进程环境，
    # 承载运行器的元素换成以绝对路径执行真实运行器的转发器，前置的同名假运行器不会被执行
    path = os.environ.get("PATH", "")
    workspace = tempfile.mkdtemp(prefix="runner-")
    try:
        with open(os.path.join(workspace, "relay.py"), "w", encoding="utf-8") as handle:
            handle.write(RELAY)
        replaced, runs = list(elements), []
        for at, (text, argv) in enumerate(chain):
            kind, body = kind_of(argv)
            # cd 与非运行器元素原样交 shell：它们照常执行，输出不计入事件
            if kind in (None, "cd"):
                continue
            program = shutil.which(body[0], path=path)
            if program is None:
                return None, f"运行器不在原始 PATH：{body[0]}"
            span = head_span(elements[at])
            call, staged = relay_call(workspace, len(runs), program, path)
            if span is None or call is None:
                return None, COMMAND_TIP
            raw = elements[at]
            seat_cwd = os.path.join(workspace, f"run{len(runs)}.cwd")
            replaced[at] = (f"pwd > {shlex.quote(seat_cwd)}; "
                            + raw[:span[0]] + call + raw[span[1]:])
            runs.append((staged[0], staged[1], kind, body, seat_cwd))
        parts = [replaced[0]]
        for at, operator in enumerate(operators):
            parts += [operator, replaced[at + 1]]
        cwd_file = os.path.join(workspace, "cwd")
        script = ("".join(parts)
                  + f"\n__runner_rc=$?\npwd > {shlex.quote(cwd_file)}\nexit $__runner_rc\n")
        proc = subprocess.run(script, shell=True, cwd=cwd, capture_output=True)
        cwd_now = staged_output(cwd_file).strip() or cwd
        if not runs:
            return None, "命令无测试运行器进程"
        # 事件只取转发器存下的原始输出：标准输出后接标准错误，多个运行器按出现次序拼接
        collected = [(kind, body, staged_output(out_path) + staged_output(err_path),
                      staged_output(seat_cwd).strip() or cwd)
                     for out_path, err_path, kind, body, seat_cwd in runs]
        return (collected, proc.returncode, cwd_now), None
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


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
            # 带文档串的用例首行没有 `...`，只有用例名：状态在后续行的行尾
            name = UNITTEST_NAME.match(line)
            if name:
                pending = name.group(2)
                continue
            # 警告或回溯夹在“...”与状态之间时，状态独占后续某一行；带文档串的
            # 用例则把状态缀在文档串行行尾（`<文档串首行> ... ok`），一并归到 pending
            suffix = UNITTEST_TAIL.search(line)
            status = line if line in ("ok", "FAIL", "ERROR") else (suffix.group(1) if suffix else None)
            if pending and status is not None:
                found.append((pending, status == "ok"))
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
    # A lib test's event name carries its module path
    # (`app::embedded::tests::case`); the source declares only `fn case`.
    leaf = test.rsplit("::", 1)[-1]
    for path in rust_sources(root):
        names = rust_tests(read_text(path))
        if test in names or leaf in names:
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


def unittest_names(argv, cwd):
    """命令点名的全部目标模块里声明的名字；全部目标都不可解析返回 None。"""
    targets = [token for token in argv[3:] if not token.startswith("-")]
    names, resolved = set(), False
    for target in targets:
        parts = target.split(".")
        path, size = None, 0
        for at in range(len(parts), 0, -1):
            candidate = os.path.join(cwd, *parts[:at]) + ".py"
            if os.path.isfile(candidate):
                path, size = candidate, at
                break
        if path is None:
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
        except SyntaxError:
            continue
        resolved = True
        names.add(".".join(parts[:size]))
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
    return names if resolved else None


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
    names = unittest_names(argv, cwd)
    return None if names is None else test in names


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
    runs, rc, cwd_now = seen
    result["rc"] = rc
    found = [(kind, name, ok, counted)
             for kind, _, out, _ in runs for name, ok, counted in case_events(kind, out)]
    if not found:
        tip = NO_EVENT_TIP.get(runs[0][0])
        result["problem"] = "运行器事件流无具名用例" + (f"：{tip}" if tip else "")
        return result
    result["passed"] = sum(1 for kind, name, ok, counted in found
                           if counted and ok and hits(kind, name, test))
    result["failed"] = sum(1 for kind, name, ok, counted in found
                           if counted and not ok and hits(kind, name, test))
    flags = [declared(kind, argv, run_cwd, test) for kind, argv, _, run_cwd in runs]
    if all(flag is None for flag in flags):
        tip = NO_DECL_TIP.get(runs[0][0])
        result["problem"] = "测试文件不可解析，无法核对声明" + (f"：{tip}" if tip else "")
        return result
    result["declared"] = any(flag is True for flag in flags)
    return result


def run_all(command, cwd):
    """批量事件：与 run_claim 同一执行与转发器，返回全部具名事件及其声明状态。

    problem 只表不可核（命令语法不支持、无测试运行器进程、运行器不在原始 PATH）；
    事件为空照实返回，不折算为问题。事件与 run_claim 的计数口径一致：ignored 之类
    不计入的具名行不在此列；事件对应模块全部不可解析时，其声明状态为 None（不可核）。
    """
    result = {"rc": None, "events": [], "problem": None}
    seen, problem = run_chain(command, cwd)
    if problem:
        result["problem"] = problem
        return result
    runs, rc, cwd_now = seen
    result["rc"] = rc
    result["events"] = [(name, ok, declared(kind, argv, run_cwd, name))
                        for kind, argv, out, run_cwd in runs
                        for name, ok, counted in case_events(kind, out) if counted]
    return result
