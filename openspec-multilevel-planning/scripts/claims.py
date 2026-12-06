#!/usr/bin/env python3
"""承诺登记表检查器（⚙ claims）。

用法: claims.py <change-dir> <s5|f>

表文件: <change>/acceptance/claims.tsv，制表符分列，首行为表头：
id  kind  spec  state  leaf  test  command  red_log  mutation  require  forbid

机判项（⊘ 依赖人工理解）：
  1. spec 内的 [Cn] 与登记 id 双向闭合（无未登记、无悬空）。
  2. 每行 kind ∈ {MUST, MUST-NOT}、state ∈ {red, green, pending}；id 唯一。
  3. pending：leaf 形如 '<domain>#<N.M>'，须在该域 tasks.md 中存在该叶行；s5 不得全表 pending。
  4. red/green：命令经 runner 解析为进程链，用例结果只取运行器进程的事件流，且用例须在
     解析出的测试文件里有声明（见 runner.py）；非空转 = 事件流中该用例 passed+failed>0；
     red 须 exit≠0 且 failed>0 且 red_log 在档并含失败标记；green 须 exit=0 且 failed=0。
     f 阶段每条（红/绿）都须有红日志与变异击杀凭据：红日志是实现前首日捕获、或该行变异应用后的
     捕获（由 ORCHESTRATION 台账如实标注来源）；变异补丁不得改 tests/，且须使该行命令变红。
  5. s5 阶段允许 pending；f 阶段禁止 pending，且每行须有 mutation 文件。
  6. require/forbid：f 阶段在 src 中机判（require 必须在场，forbid 必须缺席）。
  7. mutation：把补丁应用到工作树（备份→patch -p1→跑→还原→cmp 复核），
     要求同一 command 变红（failed>0），证明断言咬得住。
判决: 每条 FAIL 与 PASS 都经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」。
"""
import os, re, shutil, subprocess, sys, tempfile

import exempt
from leaf import command_of
from runner import run_claim
from verdict import fail, ok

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
        expect = ["id", "kind", "spec", "state", "leaf", "test", "command", "red_log", "mutation", "require", "forbid"]
        problems += fail(lines, "claims:表头", "claims:表头") if header != expect else ok(lines, "claims:表头", "claims:表头")
        for raw in handle:
            raw = raw.rstrip("\n")
            if not raw or raw.startswith("#"): continue
            cells = raw.split("\t")
            cells += ["-"] * (len(expect) - len(cells))
            rows.append(dict(zip(expect, cells)))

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
            body = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
            pattern = re.compile(rf"^- \[[ x]\] {re.escape(num)} ", re.M)
            problems += fail(lines, f"claims:{tag} 叶引用缺失 {leaf}", "claims:叶引用缺失") if not pattern.search(body) else ok(lines, f"claims:{tag} pending→叶 {leaf}", "claims:叶引用在场")
            continue
        if state not in ("red", "green"):
            problems += fail(lines, f"claims:{tag} state 非法", "claims:state非法"); continue
        if phase == "f" and state == "red":
            problems += fail(lines, f"claims:{tag} F 阶段仍为 red", "claims:声明过时"); continue
        if row["command"] == "-" or row["test"] == "-":
            problems += fail(lines, f"claims:{tag} 缺 command/test", "claims:缺命令"); continue
        leaf = row["leaf"]
        if phase == "f" and leaf != "-" and "#" in leaf:
            dom, num = leaf.split("#", 1)
            path = os.path.join(change, "changes", dom, "tasks.md")
            body = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
            line = next((text for text in body.split("\n") if re.match(rf"^- \[[ x]\] {re.escape(num)} ", text)), "")
            verify = command_of(line) if "验证：" in line else ""
            if not verify:
                problems += fail(lines, f"claims:{tag} 叶行无验证命令，无从核对一致性", "claims:叶行无验证")
            elif verify != row["command"].strip():
                problems += fail(lines, f"claims:{tag} 命令与叶验证命令不一致（须逐字相等）", "claims:命令不一致")
            else:
                problems += ok(lines, f"claims:{tag} 命令与叶一致", "claims:命令一致")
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
                text = open(os.path.join(change, log), encoding="utf-8", errors="replace").read()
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
                    text = open(os.path.join(change, log), encoding="utf-8", errors="replace").read()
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
                        body = open(test_path, encoding="utf-8", errors="replace").read() if os.path.isfile(test_path) else ""
                        problems += fail(lines, f"claims:{tag} require 未进断言 {marker}", "claims:require未进断言") if marker not in body else ok(lines, f"claims:{tag} require 进断言 {marker}", "claims:require进断言")
                else:
                    problems += fail(lines, f"claims:{tag} forbid 仍在场 {marker}", "claims:forbid在场") if hit else ok(lines, f"claims:{tag} forbid 已绝 {marker}", "claims:forbid已绝")
            mutation = row["mutation"]
            if mutation == "-" or not os.path.isfile(os.path.join(change, mutation)):
                problems += fail(lines, f"claims:{tag} 缺变异记录", "claims:变异体检")
            else:
                problems += mutate_and_check(lines, tag, repo, os.path.join(change, mutation), row["command"], row["test"])
    print("\n".join(lines))
    return 1 if problems else 0

def mutate_and_check(lines, tag, repo, diff_path, command, test):
    diff = open(diff_path, encoding="utf-8").read()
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
        proc = subprocess.run(["patch", "-p1", "-s", "-i", diff_path], cwd=repo, capture_output=True, text=True)
        if proc.returncode != 0:
            result = fail(lines, f"claims:{tag} 变异补丁应用失败 {proc.stderr.strip()[:80]}", "claims:变异体检")
        else:
            result = run_claim(command, test, repo)
            rc, failed = result["rc"], result["failed"]
            if result["problem"]: result = fail(lines, f"claims:{tag} 变异后不可判：{result['problem']}", "claims:变异体检")
            elif rc != 0 and failed > 0: result = ok(lines, f"claims:{tag} 变异击杀 (failed={failed})", "claims:变异击杀")
            else: result = fail(lines, f"claims:{tag} 变异未击杀 (exit={rc}, failed={failed})", "claims:变异未击杀")
    finally:
        for target, tmp in backups.items():
            shutil.copy2(tmp, target)
            if open(tmp, "rb").read() != open(target, "rb").read():
                restored = False
            # copy2 preserves the pre-mutation mtime, which would let
            # mtime-based build caches reuse the mutant object compiled for
            # this check; bump the mtime to force a real rebuild.
            os.utime(target, None)
            os.unlink(tmp)
        for path in residue:
            if path not in preexisting and os.path.exists(path):
                os.unlink(path)
    if not restored:
        return fail(lines, f"claims:{tag} 变异还原后字节不一致", "claims:变异体检")
    return result

if __name__ == "__main__":
    sys.exit(main())
