#!/usr/bin/env python3
"""叶生命周期脚本（⚙ leaf）。完成只在此处发生：验证判定通过才勾选并留凭据。

用法: leaf.py ready <change-dir>                     # 列未勾叶（只读；不判前置）
      leaf.py done <domain-dir> <叶号> [--cwd DIR]   # 判定叶行验证命令；通过才勾并写台账
      leaf.py status <change-dir>                    # 叶状态派生视图（只读；含一级清单行引用的域）
      leaf.py guard <domain-dir> [--rerun]           # 台账存在时：已勾叶须有当前树的通过凭据
台账: <change>/acceptance/ledger.tsv，制表符分列
      time  domain  leaf  cwd  command  exit  summary  tree
口径:
  - 叶行两种验证标记：「—— 验证：命令」为测试类，「—— 验证（非测试）：命令」为显式分类；
    命令取行内最后一处标记之后的部分，截掉「；负锚／；消费者锚／；正锚／（正锚」起的面注。
  - 测试类叶行交 runner.run_all 取运行器事件流：问题非空判 leaf:判定不可核；事件为空判
    leaf:空转；任一事件未在测试文件中声明判 leaf:用例未声明；退出码非 0 或存在失败事件判
    leaf:验证未过。全部通过才勾选或续凭据。
  - 非测试分类叶行交 shell 照跑、按退出码判（未过复用 leaf:验证未过），不要求运行器事件与
    声明；标非测试而命令含测试运行器段判 leaf:分类冲突，命令语法不可切段者判 leaf:判定不可核
    （无从排除运行器段）。台账 summary 记「[非测试]」前缀；无前缀的旧行按测试类解释。
  - exit 列「0」只表示通过凭据：判红而无非 0 退出码可记时记 1。
  - --cwd 缺省为仓库根（<repo>/openspec/changes/<change> 的 <repo>）；需要别的目录的命令自行带 cd。
  - 台账文件存在 = 该变更启用了本协议；不存在时 guard 静默（存量变更不追溯）。
  - tree 是凭据写下时的树哈希：cwd 下 git stash create 有输出取该提交号（已跟踪文件的未提交改动计入），
    无输出取 git rev-parse HEAD；不在 git 仓库内记 nogit，表示没有可比的哈希。
  - guard 只在凭据的 tree 与当前树哈希不同、缺失或为 nogit 时复跑（cwd 取凭据行目录，命令取叶行当前值）：
    复跑通过追加新凭据，不通过判红并留一条失败凭据；最后一条凭据不是通过行时，树未再变即判红不再复跑。
    --rerun 不看哈希，对全部已勾叶复跑。
  - done 成功路径追加并发提示：wave 就绪 ≥1 打 HINT wave:（就绪数与可并派集合），无就绪静默，
    解析不可用只打 WARN wave:<原因>；status 末尾附 WAVE: 摘要行（不可解析同打 WARN）。
    提示只写 stdout、不进台账、不改退出码；done 失败路径不追加。wave 在函数内延迟导入。
判决: 每条 FAIL 与 PASS 都经 verdict.py 的 fail 与 ok 并带显式规则号，行尾附「 [规则号]」。
"""
import datetime
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from runner import kind_of, run_all, split_chain  # noqa: E402
from verdict import fail, ok  # noqa: E402

LEAF = re.compile(r"^- \[([ x])\] (\d+(?:\.\d+)+[A-Za-z]?)(.*)$")
REF = re.compile(r"changes/([A-Za-z0-9._-]+)/")
TOP = re.compile(r"^- \[([ x])\] (\S+) (.*)$")
HEAD = ["time", "domain", "leaf", "cwd", "command", "exit", "summary", "tree"]
TAIL_MARKS = ("；负锚", "；消费者锚", "；正锚", "（正锚")
TEST_MARK = "验证："
NON_TEST_MARK = "验证（非测试）："
NON_TEST_TAG = "[非测试]"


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


def marker_of(rest):
    """验证标记的种类与位置：取行余部里最靠后的一处，返回 (标记, 下标)，无标记返回 ("", -1)。

    「验证（非测试）：」不含「验证：」，两种标记按出现位置取靠后者即可。
    """
    at_test, at_non = rest.rfind(TEST_MARK), rest.rfind(NON_TEST_MARK)
    if at_non > at_test:
        return NON_TEST_MARK, at_non
    return (TEST_MARK, at_test) if at_test >= 0 else ("", -1)


def command_of(rest):
    mark, at = marker_of(rest)
    if not mark:
        return ""
    command = rest[at + len(mark):].strip()
    for tail in TAIL_MARKS:
        command = command.split(tail, 1)[0].strip()
    return command


def is_non_test(rest):
    """叶行是否显式标了「验证（非测试）：」分类。"""
    return marker_of(rest)[0] == NON_TEST_MARK


def tree_hash(cwd):
    """cwd 处工作树内容的树对象号：已跟踪文件与已暂存的新文件计入，未跟踪的不计；没有可比的哈希时记 nogit。

    取树对象而不是提交号：脏树上 git stash create 每次给出的提交号都带当时的时间戳，隔秒再算即不同；
    树对象只由内容决定，同一份树无论何时算、算几次都相同。
    """
    def git(*args):
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else ""
    commit = git("stash", "create") or git("rev-parse", "HEAD")
    return git("rev-parse", commit + "^{tree}") if commit else "nogit"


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


def record(change, domain, leaf_id, cwd, command, returncode, text, tree, tag=""):
    """追加一条凭据行：末尾第 8 列记写下时的树哈希；非测试分类在 summary 前缀记「[非测试]」。"""
    summary = " ⏎ ".join([line for line in text.split("\n") if line.strip()][-3:])[:300]
    if tag:
        summary = f"{tag} {summary}"[:300]
    stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    ledger = os.path.join(change, "acceptance", "ledger.tsv")
    os.makedirs(os.path.dirname(ledger), exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as handle:
        if not os.path.isfile(ledger) or os.path.getsize(ledger) == 0:
            handle.write("\t".join(HEAD) + "\n")
        handle.write("\t".join([stamp, domain, leaf_id, cwd, command, str(returncode), summary, tree]) + "\n")
    return ledger


def judge(command, cwd, non_test):
    """判定叶行验证命令：返回 (是否通过, 规则号, 判红理由, 台账 exit 值, 证据文本)。

    测试类交 runner.run_all，判据按不可核、空转、未声明、未过的次序逐条取首个不满足者；
    非测试类先查分类自封（不得含测试运行器段、语法须可切段），再交 shell 照跑按退出码判。
    判红时 exit 值一律非 0：「0」在本协议里只表示通过凭据，无退出码可记时记 1。
    """
    if not non_test:
        result = run_all(command, cwd)
        rc = result["rc"]
        if result["problem"]:
            return False, "leaf:判定不可核", f"验证命令不可核（{result['problem']}）", 1, result["problem"]
        found = result["events"]
        if not found:
            return False, "leaf:空转", "运行器事件流为空（命令未跑出具名用例）", 1, "（运行器事件流无具名用例）"
        evidence = "\n".join(f"{'ok' if state else 'FAIL'} {name}" for name, state, _ in found)
        undeclared = [name for name, _, declared in found if declared is not True]
        if undeclared:
            return (False, "leaf:用例未声明",
                    f"用例未在测试文件中声明（{'、'.join(undeclared[:4])}）", rc or 1, evidence)
        failed = [name for name, state, _ in found if not state]
        if rc != 0 or failed:
            return False, "leaf:验证未过", f"验证未过（exit={rc}，失败事件={len(failed)}）", rc or 1, evidence
        return True, "", "", 0, evidence
    chain = split_chain(command)
    if chain is None:
        return (False, "leaf:判定不可核",
                "验证命令不可核（命令语法不支持，无法排除测试运行器段）", 1, "")
    if any(kind_of(argv)[0] not in (None, "cd") for _, argv in chain):
        return False, "leaf:分类冲突", "标「验证（非测试）：」而命令含测试运行器段", 1, ""
    proc = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True)
    text = (proc.stdout + proc.stderr).replace("\t", " ")
    if proc.returncode != 0:
        return False, "leaf:验证未过", f"验证未过（exit={proc.returncode}）", proc.returncode, text
    return True, "", "", 0, text


def report_fail(lines, message, rule):
    """按规则号出声：规则号须是字面量，checkcov 的未登记扫描才取得到。"""
    if rule == "leaf:判定不可核":
        return fail(lines, message, "leaf:判定不可核")
    if rule == "leaf:空转":
        return fail(lines, message, "leaf:空转")
    if rule == "leaf:用例未声明":
        return fail(lines, message, "leaf:用例未声明")
    if rule == "leaf:分类冲突":
        return fail(lines, message, "leaf:分类冲突")
    return fail(lines, message, "leaf:验证未过")


def domains_of(change):
    base = os.path.join(change, "changes")
    if not os.path.isdir(base):
        return []
    return [name for name in sorted(os.listdir(base))
            if os.path.isfile(os.path.join(base, name, "tasks.md"))]


def emit(lines, bad):
    print("\n".join(lines))
    return 1 if bad else 0


def wave_summary(change):
    """并发提示的只读摘要：wave 在函数内延迟导入，避免 leaf → wave → leaf 的顶部互引。"""
    import wave

    return wave.summary(change)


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
    bad = 0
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
    info = wave_summary(change)
    if info["ok"]:
        lines.append(info["line"])
    else:
        bad += fail(lines, f"wave 解析降级：{info['message']}", "leaf:依赖不可解析")
    return emit(lines, bad)


def cmd_done(domain, leaf_id, cwd):
    change = change_of(domain)
    path = os.path.join(domain, "tasks.md")
    lines = []
    if not os.path.isfile(path):
        fail(lines, f"leaf:tasks.md 缺失 {path}", "leaf:tasks缺失")
        return emit(lines, 1)
    with open(path, encoding="utf-8") as handle:
        body = handle.read()
    targets = [line for line in body.split("\n") if LEAF.match(line) and LEAF.match(line).group(2) == leaf_id]
    if len(targets) != 1:
        fail(lines, f"leaf:叶行须唯一 {leaf_id}（命中 {len(targets)}）", "leaf:叶行重复")
        return emit(lines, 1)
    rest = LEAF.match(targets[0]).group(3)
    command = command_of(rest)
    if not command:
        fail(lines, f"leaf:{leaf_id} 叶行无验证命令", "leaf:无验证命令")
        return emit(lines, 1)
    non_test = is_non_test(rest)
    passed, rule, why, code, text = judge(command, cwd, non_test)
    ledger = record(change, os.path.basename(os.path.abspath(domain)), leaf_id, cwd, command,
                    code, text, tree_hash(cwd), NON_TEST_TAG if non_test else "")
    if not passed:
        report_fail(lines, f"leaf:{leaf_id} {why}，未勾选", rule)
        lines.extend([line for line in text.split("\n") if line.strip()][-4:])
        return emit(lines, 1)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body.replace(targets[0], targets[0].replace("- [ ]", "- [x]", 1), 1))
    ok(lines, f"leaf:{leaf_id} 已勾选，凭据入 {os.path.relpath(ledger, change)}", "leaf:已勾选")
    info = wave_summary(change)
    if not info["ok"]:
        fail(lines, f"wave 解析降级：{info['message']}", "leaf:依赖不可解析")
    elif info["ready"]:
        lines.append(f"HINT wave:就绪 {info['width']} 叶：{' ∥ '.join(info['ready'])}（派发前核 touch 面）")
    return emit(lines, 0)


def cmd_guard(domain, rerun=False):
    change = change_of(domain)
    if not os.path.isfile(os.path.join(change, "acceptance", "ledger.tsv")):
        print("INFO leaf:台账未启用，不核凭据")
        return 0
    name = os.path.basename(os.path.abspath(domain))
    last = {row[2]: row for row in read_ledger(change) if row[1] == name}
    current, notes, fails, failed = {}, [], [], 0
    for leaf_id, done, rest in leaves(os.path.join(domain, "tasks.md")):
        if not done:
            continue
        row = last.get(leaf_id)
        if row is None:
            failed += fail(fails, f"leaf:已勾叶无凭据 {leaf_id}（完成须走 leaf done，⊘ 手改 checkbox）",
                           "leaf:无凭据")
            continue
        cwd = row[3]
        if not os.path.isdir(cwd):
            failed += fail(fails, f"leaf:已勾叶凭据 cwd 不存在 {leaf_id}（{cwd}）", "leaf:凭据目录缺失")
            continue
        command = command_of(rest)
        if not command:
            failed += fail(fails, f"leaf:已勾叶无验证命令 {leaf_id}", "leaf:无验证命令")
            continue
        key = os.path.abspath(cwd)
        if key not in current:
            current[key] = tree_hash(cwd)
        tree = row[7] if len(row) > 7 else ""
        if not rerun and tree == current[key] and tree != "nogit":
            if row[5] != "0":
                failed += fail(fails, f"leaf:已勾叶在当前树验证未过 {leaf_id}（上次 exit={row[5]}，树未再变）",
                               "leaf:复跑未过")
            continue
        non_test = is_non_test(rest)
        passed, _verdict, why, code, text = judge(command, cwd, non_test)
        record(change, name, leaf_id, cwd, command, code, text, current[key],
               NON_TEST_TAG if non_test else "")
        if passed:
            notes.append(f"INFO leaf:复跑通过并续凭据 {leaf_id}")
        else:
            failed += fail(fails, f"leaf:已勾叶在当前树验证未过 {leaf_id}（{why}）", "leaf:复跑未过")
    passes = []
    if not failed:
        ok(passes, "leaf:已勾叶均有凭据", "leaf:凭据齐")
    return emit(notes + fails + passes, failed)


def main():
    rerun = "--rerun" in sys.argv[1:]
    args = [arg for arg in sys.argv[1:] if arg not in ("--cwd", "--rerun")]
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
        return cmd_guard(target, rerun)
    if action == "done" and len(args) == 3:
        cwd = sys.argv[sys.argv.index("--cwd") + 1] if "--cwd" in sys.argv else repo_of(change_of(target))
        if not os.path.isdir(cwd):
            lines = []
            fail(lines, f"leaf:cwd 不存在 {cwd}", "leaf:目录缺失")
            return emit(lines, 1)
        return cmd_done(target, args[2], cwd)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
