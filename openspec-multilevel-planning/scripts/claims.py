#!/usr/bin/env python3
"""承诺登记表检查器（⚙ claims）。

用法: claims.py <change-dir> <s5|f>

表文件: <change>/acceptance/claims.tsv，制表符分列，首行为表头：
id  kind  spec  state  leaf  test  command  red_log  mutation  require  forbid  [witness]

机判项（⊘ 依赖人工理解）：
  1. spec 内的 [Cn] 与登记 id 双向闭合（无未登记、无悬空）。
  2. 每行 kind ∈ {MUST, MUST-NOT}、state ∈ {red, green, pending}；id 唯一。
  3. pending：leaf 形如 '<domain>#<N.M>'，须在该域 tasks.md 中存在该叶行；s5 不得全表 pending。
  4. red/green 按 witness（缺 witness 列时默认 test）分三种：
     - test：命令经 runner 解析为进程链，用例结果只取运行器进程的事件流，且用例须在
       解析出的测试文件里有声明（见 runner.py）；非空转 = 事件流中该用例 passed+failed>0；
       red 须 exit≠0 且 failed>0 且 red_log 在档并含失败标记；green 须 exit=0 且 failed=0。
     - detector：禁含运行器段或 shell -c，经 shell 执行按 returncode≠0 判红/绿；F 阶段同样
       核对 red_log、require/forbid 与 mutation。
     - unjudged：要求 command='-' 且 test 列写非空理由，跳过运行器、red_log 与 mutation。
     f 阶段 test/detector 都须有红日志与变异击杀凭据：红日志是实现前首日捕获、或该行变异应用后的
     捕获（由 ORCHESTRATION 台账如实标注来源）；变异补丁不得改 tests/，且须使该行命令变红。
  5. s5 阶段允许 pending；f 阶段禁止 pending，且 test/detector 行须有 mutation 文件。
  6. require/forbid：f 阶段在 src 中机判（require 必须在场，forbid 必须缺席）。
  7. mutation：把补丁应用到工作树（备份→patch -p1→推进mtime→跑→还原→推进mtime→cmp 复核），
     要求同一 command 变红（test 须 failed>0；detector 须 exit≠0），证明断言咬得住。
判决: 每条 FAIL 与 PASS 都经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」。
"""
import contextlib, os, re, shutil, subprocess, sys, tempfile, time

import exempt
from leaf import command_of
from runner import ASSIGN, kind_of, run_claim, split_chain
from verdict import fail, ok

BASE_HEAD = ["id", "kind", "spec", "state", "leaf", "test", "command", "red_log", "mutation", "require", "forbid"]
WITNESS_HEAD = BASE_HEAD + ["witness"]
SHELL_RUNNERS = ("sh", "bash", "zsh", "dash", "ksh")


def has_runner_segment(chain):
    """命令链任一段含测试运行器或 `sh/bash/zsh/dash/ksh -c` 包装时返回 True。"""
    if not chain:
        return False
    for _, argv in chain:
        if not argv:
            continue
        if kind_of(argv)[0] not in (None, "cd"):
            return True
        idx = 0
        while idx < len(argv) and ASSIGN.match(argv[idx]):
            idx += 1
        if idx < len(argv) and os.path.basename(argv[idx]) in SHELL_RUNNERS and "-c" in argv[idx + 1:]:
            return True
    return False


@contextlib.contextmanager
def _no_bytecode():
    prev = os.environ.get("PYTHONDONTWRITEBYTECODE")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
        else:
            os.environ["PYTHONDONTWRITEBYTECODE"] = prev


def _bump_mtime(path, delta=2.0, floor=0.0):
    st = os.stat(path)
    stamp = max(st.st_mtime, floor, time.time()) + delta
    os.utime(path, (stamp, stamp))


def main():
    if len(sys.argv) < 3:
        print("usage: claims.py <change-dir> <s5|f>"); return 2
    change = os.path.abspath(sys.argv[1]); phase = sys.argv[2]
    if phase not in ("s5", "f"):
        print("usage: claims.py <change-dir> <s5|f>"); return 2
    table = os.path.join(change, "acceptance", "claims.tsv")
    repo = os.path.dirname(os.path.dirname(os.path.dirname(change)))
    src = os.environ.get("CLAIMS_SRC", os.path.join(repo, "src"))
    lines, problems = [], 0
    if not os.path.isfile(table):
        fail(lines, "claims:文件存在 缺 acceptance/claims.tsv", "claims:缺表")
        print("\n".join(lines)); return 1

    rows = []
    with open(table, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        if header not in (BASE_HEAD, WITNESS_HEAD):
            problems += fail(lines, "claims:表头", "claims:表头")
        else:
            problems += ok(lines, "claims:表头", "claims:表头")
        has_witness = header == WITNESS_HEAD
        cols = WITNESS_HEAD if has_witness else BASE_HEAD
        for raw in handle:
            raw = raw.rstrip("\n")
            if not raw or raw.startswith("#"): continue
            cells = raw.split("\t")
            cells += ["-"] * (len(cols) - len(cells))
            row = dict(zip(cols, cells))
            if not has_witness:
                row["witness"] = "test"
            rows.append(row)

    ids = [row["id"] for row in rows]
    problems += fail(lines, "claims:id唯一", "claims:id唯一") if len(ids) != len(set(ids)) else ok(lines, "claims:id唯一", "claims:id唯一")

    # 1. [Cn] 双向闭合
    spec_ids = set()
    for base, _, files in os.walk(change):
        for name in files:
            if not name.endswith(".md"): continue
            if "specs" not in base.split(os.sep) and name != "design.md": continue
            with open(os.path.join(base, name), encoding="utf-8") as handle:
                spec_ids |= set(re.findall(r"\[(C\d+)\]", handle.read()))
    missing = spec_ids - set(ids); dangling = set(ids) - spec_ids
    problems += fail(lines, f"claims:未登记 {sorted(missing)}", "claims:未登记") if missing else ok(lines, "claims:登记覆盖", "claims:登记覆盖")
    problems += fail(lines, f"claims:悬空id {sorted(dangling)}", "claims:悬空id") if dangling else ok(lines, "claims:无悬空id", "claims:无悬空id")
    if not spec_ids: problems += fail(lines, "claims:spec 无 [Cn]", "claims:spec无编号")

    # 3./4. 每行
    for row in rows:
        tag = row["id"]
        if row["kind"] not in ("MUST", "MUST-NOT"):
            problems += fail(lines, f"claims:{tag} kind 非法", "claims:kind非法"); continue
        state = row["state"]
        if state == "pending":
            leaf = row["leaf"]
            if "#" not in leaf:
                problems += fail(lines, f"claims:{tag} leaf 需 '<domain>#<N.M>'", "claims:leaf格式"); continue
            dom, num = leaf.split("#", 1)
            path = os.path.join(change, "changes", dom, "tasks.md")
            if phase == "f":
                if os.path.isfile(path) and exempt.valid(os.path.dirname(path), num, "claims-pending"):
                    problems += ok(lines, f"claims:{tag} pending 经豁免放行", "claims:待定豁免")
                else:
                    problems += fail(lines, f"claims:{tag} F 阶段仍 pending 且无有效豁免", "claims:待定未豁免")
                continue
            body = ""
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as handle:
                    body = handle.read()
            pattern = re.compile(rf"^- \[[ x]\] {re.escape(num)} ", re.M)
            problems += fail(lines, f"claims:{tag} 叶引用缺失 {leaf}", "claims:叶引用缺失") if not pattern.search(body) else ok(lines, f"claims:{tag} pending→叶 {leaf}", "claims:叶引用在场")
            continue
        if state not in ("red", "green"):
            problems += fail(lines, f"claims:{tag} state 非法", "claims:state非法"); continue
        wkind = row.get("witness", "test").strip() or "test"
        if wkind not in ("test", "detector", "unjudged"):
            problems += fail(lines, f"claims:{tag} witness 非法 {wkind}", "claims:witness非法"); continue
        if phase == "f" and state == "red":
            problems += fail(lines, f"claims:{tag} F 阶段仍为 red", "claims:声明过时"); continue
        if wkind == "unjudged":
            if row["command"].strip() != "-" or row["test"].strip() in ("", "-"):
                problems += fail(lines, f"claims:{tag} unjudged 缺理由或未设 command='-'", "claims:不可测缺理由")
            else:
                problems += ok(lines, f"claims:{tag} unjudged 理由在场", "claims:不可测已登记")
            continue
        if wkind == "detector":
            cmd = row["command"].strip()
            if cmd in ("", "-"):
                problems += fail(lines, f"claims:{tag} 缺 command/test", "claims:缺命令"); continue
            chain = split_chain(cmd)
            if chain is None or has_runner_segment(chain):
                problems += fail(lines, f"claims:{tag} detector 含运行器或 shell -c", "claims:检测器含运行器"); continue
        elif row["command"] == "-" or row["test"] == "-":
            problems += fail(lines, f"claims:{tag} 缺 command/test", "claims:缺命令"); continue
        leaf = row["leaf"]
        if phase == "f" and leaf != "-" and "#" in leaf:
            dom, num = leaf.split("#", 1)
            path = os.path.join(change, "changes", dom, "tasks.md")
            body = ""
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as handle:
                    body = handle.read()
            line = next((text for text in body.split("\n") if re.match(rf"^- \[[ x]\] {re.escape(num)} ", text)), "")
            verify = command_of(line)
            if not verify:
                problems += fail(lines, f"claims:{tag} 叶行无验证命令，无从核对一致性", "claims:叶行无验证")
            elif verify != row["command"].strip():
                problems += fail(lines, f"claims:{tag} 命令与叶验证命令不一致（须逐字相等）", "claims:命令不一致")
            else:
                problems += ok(lines, f"claims:{tag} 命令与叶一致", "claims:命令一致")
        if wkind == "detector":
            proc = subprocess.run(row["command"], shell=True, cwd=repo, capture_output=True, text=True,
                                  env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
            rc = proc.returncode
            if state == "red":
                problems += fail(lines, f"claims:{tag} 声明 red 未红 (exit={rc})", "claims:红未红") if rc == 0 else ok(lines, f"claims:{tag} 红 (exit={rc})", "claims:红")
                log = row["red_log"]
                if log == "-" or not os.path.isfile(os.path.join(change, log)):
                    problems += fail(lines, f"claims:{tag} 红日志缺失", "claims:红日志缺失")
                else:
                    with open(os.path.join(change, log), encoding="utf-8", errors="replace") as handle:
                        text = handle.read()
                    problems += fail(lines, f"claims:{tag} 红日志不含失败标记", "claims:红日志无标记") if not re.search(r"failed|FAIL|AssertionError", text) else ok(lines, f"claims:{tag} 红日志在档", "claims:红日志在档")
            else:
                if phase == "f" and rc != 0:
                    problems += fail(lines, f"claims:{tag} 声明 green 却红 (exit={rc})", "claims:绿却红")
                else:
                    problems += ok(lines, f"claims:{tag} 绿", "claims:绿")
                if phase == "f":
                    log = row["red_log"]
                    if log == "-" or not os.path.isfile(os.path.join(change, log)):
                        problems += fail(lines, f"claims:{tag} 缺红日志", "claims:缺红日志")
                    else:
                        with open(os.path.join(change, log), encoding="utf-8", errors="replace") as handle:
                            text = handle.read()
                        problems += fail(lines, f"claims:{tag} 红日志不含失败标记", "claims:红日志无标记") if not re.search(r"failed|FAIL|AssertionError", text) else ok(lines, f"claims:{tag} 红日志在档", "claims:红日志在档")
        else:
            with _no_bytecode():
                result = run_claim(row["command"], row["test"], repo)
            if result["problem"]:
                problems += fail(lines, f"claims:{tag} {result['problem']}", "claims:不可判"); continue
            rc, passed, failed = result["rc"], result["passed"], result["failed"]
            problems += fail(lines, f"claims:{tag} 空转（运行器事件流无该用例）", "claims:空转") if passed + failed == 0 else ok(lines, f"claims:{tag} 非空转", "claims:非空转")
            problems += ok(lines, f"claims:{tag} 用例在测试文件中声明", "claims:用例声明") if result["declared"] else fail(lines, f"claims:{tag} 用例未在测试文件中声明", "claims:用例未声明")
            if state == "red":
                problems += fail(lines, f"claims:{tag} 声明 red 未红 (exit={rc}, failed={failed})", "claims:红未红") if not (rc != 0 and failed > 0) else ok(lines, f"claims:{tag} 红 (exit={rc})", "claims:红")
                log = row["red_log"]
                if log == "-" or not os.path.isfile(os.path.join(change, log)):
                    problems += fail(lines, f"claims:{tag} 红日志缺失", "claims:红日志缺失")
                else:
                    with open(os.path.join(change, log), encoding="utf-8", errors="replace") as handle:
                        text = handle.read()
                    problems += fail(lines, f"claims:{tag} 红日志不含失败标记", "claims:红日志无标记") if not re.search(r"failed|FAIL|AssertionError", text) else ok(lines, f"claims:{tag} 红日志在档", "claims:红日志在档")
            else:
                if phase == "f" and (rc != 0 or failed > 0):
                    problems += fail(lines, f"claims:{tag} 声明 green 却红 (exit={rc})", "claims:绿却红")
                else:
                    problems += ok(lines, f"claims:{tag} 绿", "claims:绿")
                if phase == "f":
                    log = row["red_log"]
                    if log == "-" or not os.path.isfile(os.path.join(change, log)):
                        problems += fail(lines, f"claims:{tag} 缺红日志", "claims:缺红日志")
                    else:
                        with open(os.path.join(change, log), encoding="utf-8", errors="replace") as handle:
                            text = handle.read()
                        problems += fail(lines, f"claims:{tag} 红日志不含失败标记", "claims:红日志无标记") if not re.search(r"failed|FAIL|AssertionError", text) else ok(lines, f"claims:{tag} 红日志在档", "claims:红日志在档")
        if phase == "f":
            for key, check in (("require", "must"), ("forbid", "must-not")):
                marker = row[key]
                if marker == "-": continue
                hit = os.path.isdir(src) and subprocess.run(["grep", "-RqF", "--", marker, src]).returncode == 0
                if check == "must":
                    problems += fail(lines, f"claims:{tag} require 缺失 {marker}", "claims:require缺失") if not hit else ok(lines, f"claims:{tag} require {marker}", "claims:require在场")
                    path_match = re.search(r"(tests/[\w./-]+\.(?:spec|test)\.tsx?|tests/[\w./-]+\.py)", row["command"])
                    if path_match is None:
                        problems += fail(lines, f"claims:{tag} require 未进断言（命令无测试路径）", "claims:require无路径")
                    else:
                        test_path = os.path.join(repo, path_match.group(1))
                        body = ""
                        if os.path.isfile(test_path):
                            with open(test_path, encoding="utf-8", errors="replace") as handle:
                                body = handle.read()
                        problems += fail(lines, f"claims:{tag} require 未进断言 {marker}", "claims:require未进断言") if marker not in body else ok(lines, f"claims:{tag} require 进断言 {marker}", "claims:require进断言")
                else:
                    problems += fail(lines, f"claims:{tag} forbid 仍在场 {marker}", "claims:forbid在场") if hit else ok(lines, f"claims:{tag} forbid 已绝 {marker}", "claims:forbid已绝")
            mutation = row["mutation"]
            if mutation == "-" or not os.path.isfile(os.path.join(change, mutation)):
                problems += fail(lines, f"claims:{tag} 缺变异记录", "claims:变异体检")
            else:
                problems += mutate_and_check(lines, tag, repo, os.path.join(change, mutation), row["command"], row["test"], wkind)
    print("\n".join(lines))
    return 1 if problems else 0

def mutate_and_check(lines, tag, repo, diff_path, command, test, wkind="test"):
    with open(diff_path, encoding="utf-8") as handle:
        diff = handle.read()
    touched = re.findall(r"^\+\+\+ (?:b/)?(.+)$", diff, re.M)
    if not touched: return fail(lines, f"claims:{tag} 变异补丁无目标文件", "claims:变异体检")
    def is_assertion(path):
        base = path.rsplit("/", 1)[-1]
        return (base.startswith("test_") or base.endswith(("_test.py", "_test.go", "_test.rs"))
                or base.endswith((".spec.ts", ".spec.tsx", ".test.ts", ".test.tsx")))
    if any(is_assertion(path) for path in touched):
        return fail(lines, f"claims:{tag} 变异不得修改测试断言文件（{', '.join(touched)}）", "claims:变异体检")
    backups = {}
    for rel in touched:
        target = os.path.join(repo, rel)
        if not os.path.isfile(target): return fail(lines, f"claims:{tag} 变异目标缺失 {rel}", "claims:变异体检")
        tmp = tempfile.mktemp(prefix="claims-bak-")
        shutil.copy2(target, tmp); backups[target] = tmp
    # `patch` may leave `<file>.orig`/`.rej` beside a target; whatever it leaves that was not there
    # before this run is this run's residue and goes with it.
    residue = [os.path.join(repo, rel) + suffix for rel in touched for suffix in ('.orig', '.rej')]
    preexisting = {path for path in residue if os.path.exists(path)}
    result = None
    restored = True
    try:
        with _no_bytecode():
            proc = subprocess.run(["patch", "-p1", "-s", "-i", diff_path], cwd=repo, capture_output=True, text=True)
            if proc.returncode != 0:
                result = fail(lines, f"claims:{tag} 变异补丁应用失败 {proc.stderr.strip()[:80]}", "claims:变异体检")
            else:
                for rel in touched:
                    _bump_mtime(os.path.join(repo, rel), 2.0)
                if wkind == "detector":
                    dproc = subprocess.run(command, shell=True, cwd=repo, capture_output=True, text=True,
                                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
                    if dproc.returncode != 0:
                        result = ok(lines, f"claims:{tag} 变异击杀 (exit={dproc.returncode})", "claims:变异击杀")
                    else:
                        result = fail(lines, f"claims:{tag} 变异未击杀 (exit={dproc.returncode})", "claims:变异未击杀")
                else:
                    res = run_claim(command, test, repo)
                    rc, failed = res["rc"], res["failed"]
                    if res["problem"]: result = fail(lines, f"claims:{tag} 变异后不可判：{res['problem']}", "claims:变异体检")
                    elif rc != 0 and failed > 0: result = ok(lines, f"claims:{tag} 变异击杀 (failed={failed})", "claims:变异击杀")
                    else: result = fail(lines, f"claims:{tag} 变异未击杀 (exit={rc}, failed={failed})", "claims:变异未击杀")
    finally:
        for target, tmp in backups.items():
            cur_mtime = os.stat(target).st_mtime if os.path.exists(target) else 0.0
            shutil.copy2(tmp, target)
            with open(tmp, "rb") as tmp_handle, open(target, "rb") as target_handle:
                if tmp_handle.read() != target_handle.read():
                    restored = False
            _bump_mtime(target, 2.0, floor=cur_mtime)
            os.unlink(tmp)
        for path in residue:
            if path not in preexisting and os.path.exists(path):
                os.unlink(path)
    if not restored:
        return fail(lines, f"claims:{tag} 变异还原后字节不一致", "claims:变异体检")
    return result

if __name__ == "__main__":
    sys.exit(main())
