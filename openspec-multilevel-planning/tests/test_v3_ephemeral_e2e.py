"""v3 无历史双树即焚对抗与结构折叠引擎端到端验收测试。

在隔离临时真实 Git 业务仓（OSMP_EPHEMERAL_ROOT 隔离）上实测：
1. 三大假探针硬阻断且不可豁免（tree-base 已绿 symptom_witness、漏扫 Diff 文件的
   probe_slice、空补丁与纯注释补丁的 diff_mutator），并验证 LOGICAL_PLAN.html
   渲染硬阻断诊断且不提供 waive 控件。
2. 四大植入缺陷一次性 100% 捕获（UNDECLARED_BLAST、ORPHAN_SYMBOL、
   SURVIVING_MUTANT、INVARIANT_DRIFT 与 STATE_FAULT_SEQ）。
3. 两轮连续无历史马尔可夫演进（Round 1 probe -> Stage-A HTTP sign -> 并发单文件
   done 与候选树测试驻留拦截 -> synth -> Stage-B HTTP/CLI rule -> 铁律内化校验与
   零负债物理焚毁 fold -> Round 2 仅凭折叠后 S1 冷启动并立即撞出 Round 1 内化铁律
   回归反例）。
"""
import inspect
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ephemeral_engine  # noqa: E402
import logical_view  # noqa: E402
import osmp  # noqa: E402
import plan_ir  # noqa: E402


# ---------------------------------------------------------------------------
# 业务仓源码夹具与可复用的真实语言原生即焚探针脚本模板
# ---------------------------------------------------------------------------

BILLING_S0 = """import os


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
"""

LEDGER_S0 = """from src.billing import charge


def record_payment(amount: int, tier: str = "standard") -> dict:
    res = charge(amount, tier=tier)
    return {"status": "ok", "channel": "default", **res}
"""

AUDIT_CONSUMER_S0 = """import os


def read_audit_mode() -> str:
    return os.environ.get("BILLING_MODE", "normal")
"""

APP_S0 = """from src.audit_consumer import read_audit_mode
from src.ledger import record_payment


def handle_checkout(amount: int, tier: str = "standard") -> dict:
    entry = record_payment(amount, tier=tier)
    entry["audit_mode"] = read_audit_mode()
    return entry
"""

LEGACY_TEST_REF_S0 = """from src import billing


def test_legacy_helper_reference():
    fn = getattr(billing, "_dead_internal_helper", None)
    return fn(1) if callable(fn) else None
"""


def _make_ast_probe_slice_script(
    entry_roots_expr: str,
    omit_files: tuple[str, ...] = (),
    include_tests: bool = False,
) -> str:
    """生成真实解析 Python AST 的 probe_slice 脚本。"""
    return f"""import ast
import json
import os
import sys

OMIT_FILES = set({sorted(omit_files)!r})
INCLUDE_TESTS = {bool(include_tests)!r}


def _arg(flag):
    idx = sys.argv.index(flag)
    return sys.argv[idx + 1]


def _env_key(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def _is_os_environ(node):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    )


def _walk_py(base_dir):
    out = []
    if not os.path.isdir(base_dir):
        return out
    for dp, _dn, fns in os.walk(base_dir):
        for fn in sorted(fns):
            if fn.endswith(".py"):
                out.append(os.path.join(dp, fn))
    return sorted(out)


def main():
    repo = os.path.realpath(_arg("--repo"))
    py_files = _walk_py(os.path.join(repo, "src"))
    if INCLUDE_TESTS:
        py_files.extend(_walk_py(os.path.join(repo, "tests")))

    symbols = []
    sym_by_name = {{}}
    mod_imports = {{}}
    parsed_funcs = []

    for fp in py_files:
        rel = os.path.relpath(fp, repo).replace(os.sep, "/")
        if rel in OMIT_FILES or os.path.basename(fp) == "__init__.py":
            continue
        mod = rel[:-3].replace("/", ".")
        with open(fp, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=rel)
        imports = {{}}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    local = alias.asname or alias.name
                    imports[local] = f"{{node.module}}:{{alias.name}}"
        mod_imports[mod] = imports
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                sid = f"{{mod}}:{{node.name}}"
                symbols.append({{
                    "id": sid,
                    "file": rel,
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                    "exported": not node.name.startswith("_"),
                }})
                sym_by_name[(mod, node.name)] = sid
                parsed_funcs.append((mod, sid, node))

    call_edges = []
    state_rw = []
    seen_edges = set()
    seen_rw = set()

    for mod, sid, fn in parsed_funcs:
        imports = mod_imports.get(mod, {{}})
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call):
                callee_sid = None
                if isinstance(sub.func, ast.Name):
                    name = sub.func.id
                    if (mod, name) in sym_by_name:
                        callee_sid = sym_by_name[(mod, name)]
                    elif name in imports:
                        callee_sid = imports[name]
                    elif name == "getattr" and len(sub.args) >= 2:
                        if isinstance(sub.args[1], ast.Constant) and isinstance(sub.args[1].value, str):
                            attr_name = sub.args[1].value
                            for (_m, _n), _target_sid in sym_by_name.items():
                                if _n == attr_name:
                                    callee_sid = _target_sid
                                    break
                elif isinstance(sub.func, ast.Attribute):
                    if sub.func.attr == "get" and _is_os_environ(sub.func.value) and sub.args:
                        k = _env_key(sub.args[0])
                        if k and (sid, f"env:{{k}}", "read") not in seen_rw:
                            seen_rw.add((sid, f"env:{{k}}", "read"))
                            state_rw.append({{"symbol": sid, "channel": f"env:{{k}}", "op": "read"}})
                if callee_sid and callee_sid != sid and (sid, callee_sid) not in seen_edges:
                    seen_edges.add((sid, callee_sid))
                    call_edges.append([sid, callee_sid])
            elif isinstance(sub, ast.Assign):
                for tgt in sub.targets:
                    if isinstance(tgt, ast.Subscript) and _is_os_environ(tgt.value):
                        k = _env_key(tgt.slice)
                        if k and (sid, f"env:{{k}}", "write") not in seen_rw:
                            seen_rw.add((sid, f"env:{{k}}", "write"))
                            state_rw.append({{"symbol": sid, "channel": f"env:{{k}}", "op": "write"}})
            elif isinstance(sub, ast.Subscript) and isinstance(sub.ctx, ast.Load) and _is_os_environ(sub.value):
                k = _env_key(sub.slice)
                if k and (sid, f"env:{{k}}", "read") not in seen_rw:
                    seen_rw.add((sid, f"env:{{k}}", "read"))
                    state_rw.append({{"symbol": sid, "channel": f"env:{{k}}", "op": "read"}})

    all_ids = {{s["id"] for s in symbols}}
    entry_roots = [r for r in {entry_roots_expr} if r in all_ids]
    print(json.dumps({{
        "symbols": symbols,
        "call_edges": call_edges,
        "state_rw": state_rw,
        "entry_roots": entry_roots,
    }}, ensure_ascii=False))


if __name__ == "__main__":
    main()
"""


def _make_diff_mutator_script(mode: str = "real") -> str:
    """生成真实或假冒的 diff_mutator 脚本。

    mode:
      - "real": 扫描 git diff --unified=0 HEAD 的每个 substantive hunk，用 difflib 生成
        真正改变代码语义（整数常量或字符串常量）的 unified diff 补丁；若 hunk 含
        `bonus = 1` 死分支则专门生成 `bonus = 2` 变异体。
      - "empty": 写出空内容补丁文件，验证 CALIBRATION_FAIL:MUTATOR_FAKE。
      - "comment_only": 写出可干净应用且落在 Diff 区间、但仅追加 `# comment` 的假变异，
        验证去注释归一化 SHA256 拦截 CALIBRATION_FAIL:MUTATOR_FAKE。
    """
    return f"""import difflib
import json
import os
import re
import subprocess
import sys

MODE = {mode!r}
HUNK_RE = re.compile(r"^@@\\s+-\\d+(?:,\\d+)?\\s+\\+(\\d+)(?:,(\\d+))?\\s+@@")


def _arg(flag):
    idx = sys.argv.index(flag)
    return sys.argv[idx + 1]


def _parse_hunks(cand_dir):
    proc = subprocess.run(
        ["git", "-C", cand_dir, "-c", "core.quotePath=false", "diff", "--unified=0", "HEAD"],
        capture_output=True, text=True, check=True,
    )
    hunks = []
    cur_file = None
    cur = None
    for raw in proc.stdout.splitlines():
        if raw.startswith("+++ "):
            tgt = raw[4:].strip().strip('"')
            if tgt.startswith("b/"):
                tgt = tgt[2:]
            cur_file = tgt if tgt != "/dev/null" else None
            continue
        m = HUNK_RE.match(raw)
        if m and cur_file and cur_file.endswith(".py"):
            start = int(m.group(1))
            count = int(m.group(2)) if m.group(2) is not None else 1
            if count > 0:
                cur = {{"file": cur_file, "start": start, "end": start + count - 1, "added": []}}
                hunks.append(cur)
            else:
                cur = None
            continue
        if cur is not None and raw.startswith("+") and not raw.startswith("+++"):
            cur["added"].append(raw[1:])
    return [h for h in hunks if any(ln.strip() and not ln.strip().startswith("#") for ln in h["added"])]


def _mutate_line(line):
    if "bonus = 1" in line:
        return line.replace("bonus = 1", "bonus = 2", 1)
    if "amount // 20" in line:
        return line.replace("amount // 20", "amount // 5", 1)
    if "amount // 50" in line:
        return line.replace("amount // 50", "amount // 4", 1)
    if '"vip_lane"' in line:
        return line.replace('"vip_lane"', '"broken_lane"', 1)
    if "value * 2 + 1" in line:
        return line.replace("value * 2 + 1", "value * 2 + 2", 1)
    m_num = re.search(r"(?<![A-Za-z0-9_])(\\d+)(?![A-Za-z0-9_])", line)
    if m_num:
        orig_n = int(m_num.group(1))
        new_n = orig_n + 7 if orig_n != 0 else 9
        return line[:m_num.start(1)] + str(new_n) + line[m_num.end(1):]
    if "==" in line:
        return line.replace("==", "!=", 1)
    if "return " in line:
        indent = line[:len(line) - len(line.lstrip())]
        return indent + "return None\\n"
    return None


def _build_patch(rel_file, orig_lines, line_no, new_line):
    mut_lines = list(orig_lines)
    if not new_line.endswith("\\n") and orig_lines[line_no - 1].endswith("\\n"):
        new_line += "\\n"
    mut_lines[line_no - 1] = new_line
    return "".join(
        difflib.unified_diff(
            orig_lines, mut_lines, fromfile=f"a/{{rel_file}}", tofile=f"b/{{rel_file}}", n=3,
        )
    )


def main():
    cand = os.path.realpath(_arg("--cand"))
    out_dir = os.path.realpath(_arg("--out"))
    os.makedirs(out_dir, exist_ok=True)
    hunks = _parse_hunks(cand)

    mutants = []
    idx = 0
    for h in hunks:
        rel_file = h["file"]
        with open(os.path.join(cand, rel_file), encoding="utf-8") as fh:
            orig_lines = fh.read().splitlines(keepends=True)
        if MODE == "empty":
            idx += 1
            mid = f"m{{idx:03d}}"
            pname = f"{{mid}}.patch"
            with open(os.path.join(out_dir, pname), "w", encoding="utf-8") as out_f:
                out_f.write("")
            mutants.append({{"id": mid, "file": rel_file, "line": h["start"], "patch": pname}})
            continue

        if MODE == "comment_only":
            target_ln = None
            for ln in range(h["start"], min(h["end"], len(orig_lines)) + 1):
                s = orig_lines[ln - 1].strip()
                if s and not s.startswith("#"):
                    target_ln = ln
                    break
            target_ln = target_ln or h["start"]
            idx += 1
            mid = f"m{{idx:03d}}"
            pname = f"{{mid}}.patch"
            new_ln = orig_lines[target_ln - 1].rstrip("\\n") + "  # comment-only fake mutant\\n"
            patch_txt = _build_patch(rel_file, orig_lines, target_ln, new_ln)
            with open(os.path.join(out_dir, pname), "w", encoding="utf-8") as out_f:
                out_f.write(patch_txt)
            mutants.append({{"id": mid, "file": rel_file, "line": target_ln, "patch": pname}})
            continue

        emitted_for_hunk = 0
        priority_lines = []
        fallback_lines = []
        for ln in range(h["start"], min(h["end"], len(orig_lines)) + 1):
            raw = orig_lines[ln - 1]
            s = raw.strip()
            if not s or s.startswith("#") or s.startswith("def "):
                continue
            if any(tok in raw for tok in ("bonus = 1", "amount // 20", "amount // 50", '"vip_lane"', "value * 2 + 1")):
                priority_lines.append(ln)
            else:
                fallback_lines.append(ln)

        targets = priority_lines if priority_lines else fallback_lines[:1]
        for ln in targets:
            mutated = _mutate_line(orig_lines[ln - 1])
            if mutated is None or mutated == orig_lines[ln - 1]:
                continue
            idx += 1
            mid = f"m{{idx:03d}}"
            pname = f"{{mid}}.patch"
            patch_txt = _build_patch(rel_file, orig_lines, ln, mutated)
            with open(os.path.join(out_dir, pname), "w", encoding="utf-8") as out_f:
                out_f.write(patch_txt)
            mutants.append({{"id": mid, "file": rel_file, "line": ln, "patch": pname}})
            emitted_for_hunk += 1

        if emitted_for_hunk == 0:
            for ln in range(h["start"], min(h["end"], len(orig_lines)) + 1):
                mutated = _mutate_line(orig_lines[ln - 1])
                if mutated and mutated != orig_lines[ln - 1]:
                    idx += 1
                    mid = f"m{{idx:03d}}"
                    pname = f"{{mid}}.patch"
                    patch_txt = _build_patch(rel_file, orig_lines, ln, mutated)
                    with open(os.path.join(out_dir, pname), "w", encoding="utf-8") as out_f:
                        out_f.write(patch_txt)
                    mutants.append({{"id": mid, "file": rel_file, "line": ln, "patch": pname}})
                    break

    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as mf:
        mf.write(json.dumps({{"mutants": mutants}}, ensure_ascii=False, indent=2) + "\\n")
    print(f"generated {{len(mutants)}} mutants")


if __name__ == "__main__":
    main()
"""


# ---------------------------------------------------------------------------
# 辅助函数：Git 仓初始化、v3 plan 构造、HTTP 请求与 osmp 接线探测
# ---------------------------------------------------------------------------

def _git_env() -> dict[str, str]:
    return dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")


def _init_git_repo(repo: Path) -> dict[str, str]:
    env = _git_env()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "E2E Tester"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.email", "e2e@example.com"], cwd=repo, env=env, check=True)
    return env


def _commit_all(repo: Path, env: dict[str, str], msg: str) -> str:
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, env=env, check=True)
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    )
    return proc.stdout.strip()


def _write_exec(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_v3_plan(
    change: str,
    include_ledger_leaf: bool = False,
    include_audit_keep: bool = True,
    expected_breaks: list | None = None,
    quote: str = "VIP 用户结账未享受 5% 费率折扣",
) -> dict:
    """构造可通过 plan_ir.validate_plan 的最小合法 Plan IR v3。"""
    billing_leaf = "01-billing#01.1"
    ledger_leaf = "02-ledger#02.1"
    all_leaves = [billing_leaf] + ([ledger_leaf] if include_ledger_leaf else [])

    modules = [
        {
            "id": "billing",
            "path_prefix": "src/billing.py",
            "role": "计费费率计算权威模块",
            "op": "modify",
            "leaves": [billing_leaf],
            "ports": [
                {
                    "name": "charge_api",
                    "signature": "charge(amount: int, tier: str = 'standard') -> dict",
                    "symbols": ["charge"],
                    "op": "modify",
                    "breaking": False,
                    "leaves": [billing_leaf],
                }
            ],
        },
        {
            "id": "ledger",
            "path_prefix": "src/ledger.py",
            "role": "账务记录入口模块",
            "op": "modify" if include_ledger_leaf else "keep",
            "leaves": [ledger_leaf] if include_ledger_leaf else [],
            "ports": [
                {
                    "name": "record_payment_api",
                    "signature": "record_payment(amount: int, tier: str = 'standard') -> dict",
                    "symbols": ["record_payment"],
                    "op": "modify" if include_ledger_leaf else "keep",
                    "breaking": False,
                    "leaves": [ledger_leaf] if include_ledger_leaf else [],
                }
            ],
        },
    ]
    if include_audit_keep:
        modules.append({
            "id": "audit",
            "path_prefix": "src/audit_consumer.py",
            "role": "审计模式读取模块（本次不变更）",
            "op": "keep",
            "leaves": [],
            "ports": [
                {
                    "name": "audit_mode_api",
                    "signature": "read_audit_mode() -> str",
                    "symbols": ["read_audit_mode"],
                    "op": "keep",
                    "breaking": False,
                    "leaves": [],
                }
            ],
        })

    domains = [
        {
            "id": "01-billing",
            "milestone": "M1: 计费模块支持分级费率",
            "responsibility": "更新 src/billing.py 计费规则",
            "depends_on": [],
            "interface": "src.billing.charge",
            "forbidden": "禁止在候选生产树写入测试文件",
            "capability": "billing",
            "design_notes": "单文件单叶修改 src/billing.py",
            "leaves": [
                {
                    "id": "01.1",
                    "goal": "在 src/billing.py 中实现分级费率计算",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": ["src/billing.py"],
                    "weight": 1.0,
                }
            ],
        }
    ]
    contracts = [
        {
            "id": "C1",
            "kind": "MUST",
            "capability": "billing",
            "domain": "01-billing",
            "title": "VIP 费率折扣正确生效",
            "when": "调用 charge(100, tier='vip')",
            "then": "返回 5% 费率且净额守恒",
            "witness": "test",
            "leaf": billing_leaf,
            "test": "symptom_witness",
            "command": "harness/symptom_witness",
            "red_log": "-",
            "mutation": "-",
            "require": "-",
            "forbid": "-",
        }
    ]
    if include_ledger_leaf:
        domains.append({
            "id": "02-ledger",
            "milestone": "M2: 账务通道路由",
            "responsibility": "更新 src/ledger.py 的 VIP 通道标识",
            "depends_on": [],
            "interface": "src.ledger.record_payment",
            "forbidden": "禁止跨越账务边界写其他文件",
            "capability": "ledger",
            "design_notes": "与 01-billing 无文件交集，可同波并发执行",
            "leaves": [
                {
                    "id": "02.1",
                    "goal": "在 src/ledger.py 中为 VIP 支付标记 vip_lane 通道",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": ["src/ledger.py"],
                    "weight": 1.0,
                }
            ],
        })
        contracts.append({
            "id": "C2",
            "kind": "MUST",
            "capability": "ledger",
            "domain": "02-ledger",
            "title": "VIP 账务走独立通道标记",
            "when": "调用 record_payment(100, tier='vip')",
            "then": "返回 channel == 'vip_lane'",
            "witness": "test",
            "leaf": ledger_leaf,
            "test": "wo_ledger_verify",
            "command": "harness/wo_verify",
            "red_log": "-",
            "mutation": "-",
            "require": "-",
            "forbid": "-",
        })

    return plan_ir.normalize_plan({
        "schema_version": 3,
        "change": change,
        "why": "支持 VIP/企业分级费率并在即焚对抗沙箱下验证无历史零负债演进",
        "allow_test_touches": False,
        "expected_breaks": list(expected_breaks or []),
        "symptom": {
            "user_quotes": [{"id": "S1", "quote": quote}],
            "witness_script": "harness/symptom_witness",
            "anchor_test": {
                "command": "harness/symptom_witness",
                "test_cases": ["symptom_witness"],
                "red_log": "acceptance/red/symptom.log",
            },
            "must_answer_no": {
                "question": "变更折叠后是否仍会残留一次性测试脚本或破坏既有主干契约？",
                "answer": "不会——所有临时验证脚本仅存在仓外即焚沙箱，折叠时物理焚毁。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "在计费权威模块集中演进分级费率",
                "decision": "在 src/billing.py 内收敛费率分支，不扩散隐式环境副作用。",
                "rejected_alternatives": [
                    {
                        "option": "在全局环境变量写入费率状态",
                        "reason": "会隐式污染 src/audit_consumer.py 等下游消费方。",
                    }
                ],
                "tradeoff": "按单文件分叶并发实施并在即焚沙箱内执行双树对抗验证。",
                "high_risk": False,
                "leaves": all_leaves,
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": modules,
            "edges": [
                {
                    "from": "ledger",
                    "to": "billing",
                    "contract": "charge_api",
                    "op": "keep",
                    "reason": "账务入口委托计费模块计算费用与净额",
                    "leaves": [],
                }
            ],
            "forbidden_edges": [],
            "state_ownership": [
                {
                    "id": "billing_fee_calc",
                    "kind": "authority",
                    "carrier": "src/billing.py#charge",
                    "owner_module": "billing",
                    "derived_from": "-",
                    "invalidated_by": "-",
                    "rebuilt_by": "-",
                    "op": "modify",
                    "leaves": [billing_leaf],
                }
            ],
        },
        "core_logic": {
            "sequences": [
                {
                    "id": "SEQ-CHARGE-TIER",
                    "title": "分级费率结算流程分叉",
                    "participants": ["Caller", "ledger", "billing"],
                    "shared_prefix": [
                        {"from": "Caller", "to": "ledger", "action": "发起 record_payment(amount, tier)"}
                    ],
                    "fork": {
                        "divergence_point": "billing.charge 分级费率判定",
                        "guard_before": "基线仅按标准 10% 费率计算",
                        "branch_before": [
                            {"from": "ledger", "to": "billing", "action": "一律返回 amount // 10", "note": "无 VIP 折扣"}
                        ],
                        "guard_after": "候选按 tier 分派费率",
                        "branch_after": [
                            {"from": "ledger", "to": "billing", "action": "VIP 返回 5% 费率", "note": "分级折扣"}
                        ],
                        "equivalence": "behavioral_change",
                    },
                    "shared_suffix": [
                        {"from": "ledger", "to": "Caller", "action": "返回结算字典"}
                    ],
                    "leaves": all_leaves,
                }
            ],
            "state_machines": [
                {
                    "id": "SM-PAYMENT",
                    "title": "计费结算状态转换",
                    "states": ["PENDING", "SETTLED"],
                    "invariants": ["正金额结算满足 fee >= 0 且 net == amount - fee"],
                    "transitions": [
                        {
                            "id": "T-SETTLE",
                            "from_state": "PENDING",
                            "to_state": "SETTLED",
                            "event": "charge(amount, tier)",
                            "guard": "合法正整数金额",
                            "action": "计算费用与净额并返回结果字典",
                            "op": "modify",
                            "failure_post": {
                                "disk": "纯内存计算无磁盘写入",
                                "memory": "异常时不修改外部共享状态",
                                "retry": "修正入参后重调幂等",
                            },
                            "leaves": [billing_leaf],
                        }
                    ],
                }
            ],
        },
        "contracts": contracts,
        "domains": domains,
    })


def _http_request(url: str, method: str = "GET", payload: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    req_headers = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw)
            except ValueError:
                body = {"raw": raw}
            return resp.status, body
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw)
            except ValueError:
                body = {"raw": raw}
            return exc.code, body
        finally:
            exc.close()


def _osmp_supports_stage_b_http() -> bool:
    try:
        src = inspect.getsource(osmp.create_review_http_server)
    except (OSError, TypeError):
        return False
    return "/api/rule" in src


def _osmp_supports_v3_sign() -> bool:
    try:
        src = inspect.getsource(osmp.cmd_sign)
    except (OSError, TypeError):
        return False
    return "sign_v3" in src


def _osmp_supports_v3_done() -> bool:
    try:
        src = inspect.getsource(osmp.cmd_done)
    except (OSError, TypeError):
        return False
    return "done_v3" in src


def _git_worktree_count(repo: Path) -> int:
    proc = subprocess.run(
        ["git", "-C", str(repo), "worktree", "list", "--porcelain"],
        capture_output=True, text=True, check=True,
    )
    return sum(1 for ln in proc.stdout.splitlines() if ln.startswith("worktree "))


# ---------------------------------------------------------------------------
# E2E 测试基类与三大完整端到端验收场景
# ---------------------------------------------------------------------------

class _V3E2EBase(unittest.TestCase):
    def setUp(self):
        self._tmp_repo = tempfile.TemporaryDirectory(prefix="osmp_v3_repo_")
        self._tmp_eph = tempfile.TemporaryDirectory(prefix="osmp_v3_eph_")
        self.repo = Path(self._tmp_repo.name).resolve()
        self.eph_base = Path(self._tmp_eph.name).resolve()
        self._orig_eph_env = os.environ.get("OSMP_EPHEMERAL_ROOT")
        os.environ["OSMP_EPHEMERAL_ROOT"] = str(self.eph_base)

    def tearDown(self):
        if (self.repo / ".git").exists():
            proc = subprocess.run(
                ["git", "-C", str(self.repo), "worktree", "list", "--porcelain"],
                capture_output=True, text=True,
            )
            if proc.returncode == 0:
                for ln in proc.stdout.splitlines():
                    if ln.startswith("worktree "):
                        wt = Path(ln[len("worktree "):].strip()).resolve()
                        if wt != self.repo:
                            subprocess.run(
                                ["git", "-C", str(self.repo), "worktree", "remove", "--force", str(wt)],
                                capture_output=True, text=True,
                            )
            subprocess.run(["git", "-C", str(self.repo), "worktree", "prune"], capture_output=True, text=True)

        if self._orig_eph_env is None:
            os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
        else:
            os.environ["OSMP_EPHEMERAL_ROOT"] = self._orig_eph_env

        self._tmp_eph.cleanup()
        self._tmp_repo.cleanup()

    def _seed_base_repo(self, include_app: bool = True, include_legacy_test: bool = False) -> tuple[dict[str, str], str]:
        (self.repo / "src").mkdir(parents=True, exist_ok=True)
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "src" / "billing.py").write_text(BILLING_S0, encoding="utf-8")
        (self.repo / "src" / "ledger.py").write_text(LEDGER_S0, encoding="utf-8")
        (self.repo / "src" / "audit_consumer.py").write_text(AUDIT_CONSUMER_S0, encoding="utf-8")
        if include_app:
            (self.repo / "src" / "app.py").write_text(APP_S0, encoding="utf-8")
        if include_legacy_test:
            (self.repo / "tests").mkdir(parents=True, exist_ok=True)
            (self.repo / "tests" / "test_legacy_ref.py").write_text(LEGACY_TEST_REF_S0, encoding="utf-8")
        env = _init_git_repo(self.repo)
        head = _commit_all(self.repo, env, "S0 baseline")
        return env, head

    def _write_plan(self, change_name: str, plan: dict) -> tuple[Path, Path, dict[str, Path]]:
        cdir = self.repo / "openspec" / "changes" / change_name
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "plan.json").write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(self.repo), change_dir=str(cdir))
        self.assertEqual(v_rc, 0, f"v3 plan 静态校验失败: {v_lines}")
        eph_root = ephemeral_engine.ephemeral_root_of(self.repo, change_name)
        dirs = ephemeral_engine.ensure_ephemeral_dirs(eph_root)
        return cdir, eph_root, dirs


class TestV3EphemeralE2E(_V3E2EBase):
    """v3 无历史双树即焚对抗与结构折叠引擎三大端到端验收测试。"""

    def test_fake_probes_are_hard_blocked_and_non_waivable(self):
        """三大假探针（基线已绿 symptom_witness、漏扫 probe_slice、空/注释 diff_mutator）均被硬阻断且不可豁免。"""
        self._seed_base_repo(include_app=True, include_legacy_test=False)
        change = "fake-probes-block"
        plan = _make_v3_plan(change, include_ledger_leaf=False, include_audit_keep=True)
        cdir, _, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]

        # 先用真实探针完成 probe 校准
        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.app:handle_checkout"]'),
        )
        _write_exec(
            harness / "probe_trace.py",
            """import json, os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
vals = [charge(a, tier="standard") for a in (10, 50, 100)]
ok_fee = all(v["fee"] >= 0 and v["net"] == v["amount"] - v["fee"] for v in vals)
print(json.dumps({
    "executed_cases": len(vals),
    "invariants": [
        {"id": "std_fee_non_negative", "holds": ok_fee, "file": "src/billing.py", "line": 8, "sample_input": "charge(10..100, 'standard')"}
    ],
}))
""",
        )
        p_rc, p_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(p_rc, 0, f"probe 应通过: {p_lines}")

        sha = plan_ir.semantic_hash(plan)
        ack = plan_ir.review_ack_digest(plan)

        # ---- 假探针 1: tree-base 上已经为绿的 symptom_witness ----
        _write_exec(
            harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
res = charge(100, tier="standard")
assert res["fee"] == 10
print("fake symptom already green on base:", res)
sys.exit(0)
""",
        )
        if _osmp_supports_v3_sign():
            s_rc, s_lines = osmp.cmd_sign(str(cdir), sha, given_ack=ack, repo_root=str(self.repo))
        else:
            s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(self.repo))
        s_joined = "\n".join(s_lines)
        self.assertNotEqual(s_rc, 0, "tree-base 已绿的假 symptom_witness 必须被 sign 硬拦截")
        self.assertIn("[osmp:双树症状未闭合]", s_joined)
        self.assertIn("CALIBRATION_FAIL:SYMPTOM_WITNESS", s_joined)

        # 换为真实红绿对称的 symptom_witness 并完成签字与单叶交单
        _write_exec(
            harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
res = charge(100, tier="vip")
if res["fee"] != 5:
    print(f"SYMPTOM_RED: expected vip fee=5, got {res['fee']}")
    sys.exit(1)
print(f"SYMPTOM_GREEN: vip fee={res['fee']}")
sys.exit(0)
""",
        )
        s_rc2, s_lines2 = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(self.repo))
        self.assertEqual(s_rc2, 0, f"真实 symptom_witness 签字应通过: {s_lines2}")

        # 修改候选树 src/billing.py 修复 VIP 症状
        (self.repo / "src" / "billing.py").write_text(
            """import os


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )
        ready = logical_view.ready_work_orders(plan, proven_set=set())
        self.assertEqual(len(ready), 1)
        wo_id = ready[0]["wo_id"]
        _write_exec(
            harness / f"wo_{wo_id}_verify.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
assert charge(100, tier="vip")["fee"] == 5
assert charge(100, tier="standard")["fee"] == 10
print("wo verify ok")
""",
        )
        d_rc, d_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
        self.assertEqual(d_rc, 0, f"done_v3 应通过: {d_lines}")

        # 准备合规的 blind_pbt 与真实 diff_mutator
        _write_exec(
            harness / "blind_pbt.py",
            """import importlib.util, json, os, sys

def _load(root, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

b_mod = _load(sys.argv[sys.argv.index("--base") + 1], "b_billing")
c_mod = _load(sys.argv[sys.argv.index("--cand") + 1], "c_billing")
findings = []
cases = 0
for amt in (10, 20, 50, 100, 200):
    cases += 1
    if b_mod.charge(amt, tier="standard") != c_mod.charge(amt, tier="standard"):
        findings.append({"file": "src/billing.py", "line": 8, "summary": f"standard mismatch at {amt}"})
print(json.dumps({"executed_cases": cases, "findings": findings}))
""",
        )
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        # ---- 假探针 2: 漏扫 Diff 代码文件 (src/billing.py) 的假 probe_slice ----
        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.app:handle_checkout"]', omit_files=("src/billing.py",)),
        )
        sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        sy_joined = "\n".join(sy_lines)
        self.assertNotEqual(sy_rc, 0, "漏扫 diff 文件的假 probe_slice 必须被 cmd_synth 硬阻断")
        self.assertIn("[osmp:切片探针漏扫]", sy_joined)
        self.assertIn("CALIBRATION_FAIL:SLICER_INCOMPLETE", sy_joined)

        ce_path = cdir / ".osmp" / "counterexamples.json"
        self.assertTrue(ce_path.is_file())
        ce_doc = json.loads(ce_path.read_text(encoding="utf-8"))
        self.assertGreater(len(ce_doc["hard_blocks"]), 0)
        self.assertEqual(ce_doc["hard_blocks"][0]["code"], "CALIBRATION_FAIL:SLICER_INCOMPLETE")
        self.assertEqual(ce_doc["hard_blocks"][0]["file"], "src/billing.py")

        # 验证 apply_rulings 严禁豁免 hard_blocks
        hb_id = ce_doc["hard_blocks"][0]["id"]
        r_rc, r_lines = ephemeral_engine.apply_rulings(
            cdir,
            [{"counterexample_id": hb_id, "decision": "waive", "reason": "attempting to waive hard block"}],
            repo_root=self.repo,
        )
        self.assertNotEqual(r_rc, 0, "存在 hard_blocks 时 apply_rulings 必须拒绝豁免")
        self.assertIn("[osmp:反例裁决非法]", "\n".join(r_lines))

        # 验证 LOGICAL_PLAN.html 渲染硬阻断诊断面板且不含对该硬阻断的 waive 控件
        html_path = cdir / "LOGICAL_PLAN.html"
        self.assertTrue(html_path.is_file(), "cmd_synth 落盘 counterexamples 后应自动渲染 LOGICAL_PLAN.html")
        html_text = html_path.read_text(encoding="utf-8")
        self.assertIn('id="stage-b-hard-blocks"', html_text)
        self.assertIn("CALIBRATION_FAIL:SLICER_INCOMPLETE", html_text)
        self.assertIn("HARD CALIBRATION BLOCK", html_text)
        hb_panel_match = re.search(
            r'id="stage-b-hard-blocks"[^>]*>.*?(?=class="cx-list"|</section>)',
            html_text,
            re.DOTALL,
        )
        self.assertIsNotNone(hb_panel_match, "应渲染 stage-b-hard-blocks 诊断容器")
        self.assertNotIn('value="waive"', hb_panel_match.group(0))
        self.assertNotIn(f'name="ruling-{hb_id}"', html_text)

        # 还原真实 probe_slice
        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.app:handle_checkout"]'),
        )

        # ---- 假探针 3a: 输出空补丁的假 diff_mutator ----
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("empty"))
        m1_rc, m1_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        m1_joined = "\n".join(m1_lines)
        self.assertNotEqual(m1_rc, 0, "空补丁假 diff_mutator 必须被硬阻断")
        self.assertIn("[osmp:变异探针失格]", m1_joined)
        self.assertIn("CALIBRATION_FAIL:MUTATOR_FAKE", m1_joined)
        ce_empty = json.loads(ce_path.read_text(encoding="utf-8"))
        self.assertTrue(any(h["code"] == "CALIBRATION_FAIL:MUTATOR_FAKE" for h in ce_empty["hard_blocks"]))

        # ---- 假探针 3b: 输出纯注释补丁（去注释归一化 SHA256 不变）的假 diff_mutator ----
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("comment_only"))
        m2_rc, m2_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        m2_joined = "\n".join(m2_lines)
        self.assertNotEqual(m2_rc, 0, "纯注释补丁假 diff_mutator 必须因归一化 SHA256 不变被硬阻断")
        self.assertIn("[osmp:变异探针失格]", m2_joined)
        self.assertIn("CALIBRATION_FAIL:MUTATOR_FAKE", m2_joined)
        ce_comment = json.loads(ce_path.read_text(encoding="utf-8"))
        self.assertTrue(any(h["code"] == "CALIBRATION_FAIL:MUTATOR_FAKE" for h in ce_comment["hard_blocks"]))
        r2_rc, r2_lines = ephemeral_engine.apply_rulings(
            cdir,
            [{"counterexample_id": ce_comment["hard_blocks"][0]["id"], "decision": "waive", "reason": "try waive"}],
            repo_root=self.repo,
        )
        self.assertNotEqual(r2_rc, 0)
        self.assertIn("[osmp:反例裁决非法]", "\n".join(r2_lines))

    def test_implanted_defects_all_captured_as_counterexamples(self):
        """同仓同时植入 4 类缺陷，cmd_synth 一次性精确捕获全部 5 种反例证据。"""
        self._seed_base_repo(include_app=True, include_legacy_test=True)
        change = "implanted-defects-capture"
        plan = _make_v3_plan(change, include_ledger_leaf=False, include_audit_keep=True)
        cdir, _, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]

        # probe_slice 包含既有 tests/test_legacy_ref.py（验证仅被测试引用的生产函数依然报 ORPHAN_SYMBOL）
        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script(
                '["src.app:handle_checkout", "tests.test_legacy_ref:test_legacy_helper_reference"]',
                include_tests=True,
            ),
        )
        _write_exec(
            harness / "probe_trace.py",
            """import json, os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
samples = [5, 10, 50, 100]
results = [(a, charge(a, tier="standard")) for a in samples]
bad = [(a, r["fee"]) for a, r in results if r["fee"] < 0]
print(json.dumps({
    "executed_cases": len(samples),
    "invariants": [
        {
            "id": "fee_non_negative",
            "holds": len(bad) == 0,
            "file": "src/billing.py",
            "line": 12,
            "sample_input": f"charge({bad[0][0]}, tier='standard')" if bad else "charge(5..100, tier='standard')",
            "output": f"fee={bad[0][1]}" if bad else "all fee >= 0",
        }
    ],
}))
""",
        )
        _write_exec(
            harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
res = charge(100, tier="vip")
if res["fee"] != 5 or res["net"] != 95:
    print(f"SYMPTOM_RED: {res}")
    sys.exit(1)
print(f"SYMPTOM_GREEN: {res}")
sys.exit(0)
""",
        )

        p_rc, p_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(p_rc, 0, f"probe 应通过: {p_lines}")

        sha = plan_ir.semantic_hash(plan)
        ack = plan_ir.review_ack_digest(plan)
        s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(self.repo))
        self.assertEqual(s_rc, 0, f"sign_v3 应通过: {s_lines}")

        # 同时植入全部 4 大缺陷到 src/billing.py:
        # 1. UNDECLARED_BLAST: 写 os.environ["BILLING_MODE"] 波及未声明的 src/audit_consumer.py
        # 2. ORPHAN_SYMBOL: 新增 _dead_internal_helper（仅被 tests/test_legacy_ref.py 引用，无生产调用者）
        # 3. SURVIVING_MUTANT: 新增死分支 `if amount == 999999: bonus = 1`
        # 4. INVARIANT_DRIFT & STATE_FAULT_SEQ: amount == 5 时 fee = -1 破除未成文不变量 fee_non_negative
        (self.repo / "src" / "billing.py").write_text(
            """import os


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def _dead_internal_helper(value: int) -> int:
    return value * 2 + 1


def charge(amount: int, tier: str = "standard") -> dict:
    os.environ["BILLING_MODE"] = "vip" if tier == "vip" else "normal"
    if tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    if amount == 5:
        fee = -1
    bonus = 0
    if amount == 999999:
        bonus = 1
    return {"amount": amount, "fee": fee, "net": amount - fee + bonus, "tier": tier}
""",
            encoding="utf-8",
        )

        ready = logical_view.ready_work_orders(plan, proven_set=set())
        wo_id = ready[0]["wo_id"]
        _write_exec(
            harness / f"wo_{wo_id}_verify.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
assert charge(100, tier="vip")["fee"] == 5
assert charge(100, tier="standard")["fee"] == 10
print("wo verify ok")
""",
        )
        d_rc, d_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
        self.assertEqual(d_rc, 0, f"done_v3 应通过: {d_lines}")

        # 盲实现 PBT：仅接收 --base / --cand，无仓库路径/控制目录泄露，探索不变域并 shrink
        _write_exec(
            harness / "blind_pbt.py",
            """import importlib.util, json, os, sys

def _load(root, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

b_mod = _load(sys.argv[sys.argv.index("--base") + 1], "base_billing")
c_mod = _load(sys.argv[sys.argv.index("--cand") + 1], "cand_billing")

divergent = []
cases = 0
for amt in (1, 5, 10, 20, 50, 100):
    cases += 1
    b_res = b_mod.charge(amt, tier="standard")
    c_res = c_mod.charge(amt, tier="standard")
    if b_res != c_res:
        divergent.append((amt, b_res, c_res))

findings = []
if divergent:
    min_amt, b_r, c_r = min(divergent, key=lambda x: x[0])
    findings.append({
        "file": "src/billing.py",
        "line": 12,
        "summary": f"不变域 tier='standard' 输出分叉（最小故障金额 amount={min_amt}）",
        "shrunk_sequence": [{"op": "charge", "amount": min_amt, "tier": "standard"}],
        "base_output": json.dumps(b_r, sort_keys=True),
        "cand_output": json.dumps(c_r, sort_keys=True),
    })

print(json.dumps({"executed_cases": cases, "findings": findings}, ensure_ascii=False))
""",
        )
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertEqual(sy_rc, 0, f"cmd_synth 应成功完成并产出软反例: {sy_lines}")

        ce_doc = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        self.assertEqual(ce_doc["hard_blocks"], [], f"不应有硬阻断: {ce_doc['hard_blocks']}")
        ces = ce_doc["counterexamples"]
        by_kind: dict[str, list[dict]] = {}
        for item in ces:
            by_kind.setdefault(item["kind"], []).append(item)

        # 缺陷 1: UNDECLARED_BLAST 精确指向 src/audit_consumer.py 且经由 state_rw:env:BILLING_MODE
        self.assertIn("UNDECLARED_BLAST", by_kind, f"缺少 UNDECLARED_BLAST: {ces}")
        audit_blasts = [c for c in by_kind["UNDECLARED_BLAST"] if c["file"] == "src/audit_consumer.py"]
        self.assertEqual(len(audit_blasts), 1, f"应精确捕获 src/audit_consumer.py 未声明波及: {by_kind['UNDECLARED_BLAST']}")
        self.assertIn("state_rw:env:BILLING_MODE", audit_blasts[0]["repro_input"])

        # 缺陷 2: ORPHAN_SYMBOL 精确指向 src.billing:_dead_internal_helper（即使测试文件引用了它）
        self.assertIn("ORPHAN_SYMBOL", by_kind, f"缺少 ORPHAN_SYMBOL: {ces}")
        orphans = [c for c in by_kind["ORPHAN_SYMBOL"] if c.get("symbol") == "src.billing:_dead_internal_helper"]
        self.assertEqual(len(orphans), 1, f"应精确捕获生产孤岛 _dead_internal_helper: {by_kind['ORPHAN_SYMBOL']}")
        self.assertEqual(orphans[0]["file"], "src/billing.py")

        # 缺陷 3: SURVIVING_MUTANT 精确捕获 bonus = 1 死分支幸存变异体
        self.assertIn("SURVIVING_MUTANT", by_kind, f"缺少 SURVIVING_MUTANT: {ces}")
        dead_branch_muts = [
            c for c in by_kind["SURVIVING_MUTANT"]
            if c["file"] == "src/billing.py" and "bonus = 2" in c.get("patch_diff", "")
        ]
        self.assertEqual(len(dead_branch_muts), 1, f"应捕获死分支幸存变异: {by_kind['SURVIVING_MUTANT']}")
        self.assertGreaterEqual(ce_doc["calibration"]["mutants_killed"], 1)

        # 缺陷 4a: INVARIANT_DRIFT 精确捕获未声明不变量 fee_non_negative 漂移
        self.assertIn("INVARIANT_DRIFT", by_kind, f"缺少 INVARIANT_DRIFT: {ces}")
        inv_drifts = [c for c in by_kind["INVARIANT_DRIFT"] if c.get("invariant_id") == "fee_non_negative"]
        self.assertEqual(len(inv_drifts), 1, f"应捕获 fee_non_negative 漂移: {by_kind['INVARIANT_DRIFT']}")

        # 缺陷 4b: STATE_FAULT_SEQ 精确捕获 blind_pbt 最小 shrink 故障序列
        self.assertIn("STATE_FAULT_SEQ", by_kind, f"缺少 STATE_FAULT_SEQ: {ces}")
        self.assertEqual(by_kind["STATE_FAULT_SEQ"][0]["file"], "src/billing.py")
        self.assertIn('"amount": 5', by_kind["STATE_FAULT_SEQ"][0]["repro_input"])

    def test_two_round_stateless_evolution_http_review_and_zero_debt_fold(self):
        """完整两轮无历史演进 + Stage-A/B HTTP 交互裁决 + 铁律内化 + 零负债物理焚毁 + Round 2 回归捕获。"""
        env, s0_head = self._seed_base_repo(include_app=False, include_legacy_test=False)

        # ===================================================================
        # Round 1: VIP 分级费率 + VIP 账务通道（两单并发 + 裁决 waive & fold_as_law）
        # ===================================================================
        r1_change = "round-1-vip-billing"
        r1_plan = _make_v3_plan(r1_change, include_ledger_leaf=True, include_audit_keep=True)
        r1_cdir, r1_eph, r1_dirs = self._write_plan(r1_change, r1_plan)
        r1_harness = r1_dirs["harness"]

        # S0_NEED_PROBE 推导验证（含 osmp.cmd_step 步进机状态）
        st0_rc, _, st0_out = osmp.cmd_step(str(r1_cdir), repo_root=str(self.repo))
        self.assertEqual(st0_rc, 0)
        self.assertIn("S0_NEED_PROBE", st0_out)

        _write_exec(
            r1_harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.ledger:record_payment"]'),
        )
        _write_exec(
            r1_harness / "probe_trace.py",
            """import json, os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
std_100 = charge(100, tier="standard")
vip_100 = charge(100, tier="vip")
pos_ok = all(charge(a, tier="standard")["fee"] >= 0 for a in (10, 50, 100))
print(json.dumps({
    "executed_cases": 4,
    "invariants": [
        {
            "id": "vip_matches_standard_fee",
            "holds": vip_100["fee"] == std_100["fee"],
            "file": "src/billing.py",
            "line": 8,
            "sample_input": "charge(100, tier='vip') vs standard",
            "output": f"vip_fee={vip_100['fee']}, std_fee={std_100['fee']}",
        },
        {
            "id": "positive_amount_fee_non_negative",
            "holds": pos_ok,
            "file": "src/billing.py",
            "line": 8,
            "sample_input": "charge(10..100, tier='standard')",
            "output": f"holds={pos_ok}",
        },
    ],
}))
""",
        )
        _write_exec(
            r1_harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.ledger import record_payment
res = record_payment(100, tier="vip")
if res["fee"] != 5 or res["channel"] != "vip_lane":
    print(f"SYMPTOM_RED: {res}")
    sys.exit(1)
print(f"SYMPTOM_GREEN: {res}")
sys.exit(0)
""",
        )

        p1_rc, p1_lines, _ = ephemeral_engine.cmd_probe(r1_cdir, repo_root=self.repo)
        self.assertEqual(p1_rc, 0, f"Round 1 probe 应通过: {p1_lines}")

        # Stage-A: 启动 osmp review 本地 127.0.0.1 HTTP 服务并执行 GET /api/status + POST /api/sign
        st1_rc, _, st1_out = osmp.cmd_step(str(r1_cdir), repo_root=str(self.repo))
        self.assertEqual(st1_rc, 0)
        self.assertIn("S1_DIFF_PLAN_AND_SIGN", st1_out)

        server_a, token_a, url_a = osmp.create_review_http_server(
            str(r1_cdir), repo_root=str(self.repo), host="127.0.0.1", port=0, once=False,
        )
        th_a = threading.Thread(target=server_a.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        th_a.start()
        try:
            code_st, data_st = _http_request(f"{url_a}api/status")
            self.assertEqual(code_st, 200)
            self.assertTrue(data_st.get("ok"))
            self.assertEqual(data_st.get("status"), "UNSIGNED")
            if _osmp_supports_stage_b_http():
                self.assertEqual(data_st.get("stage"), "STAGE_A")
            req_units = data_st.get("required_units") or []
            self.assertGreater(len(req_units), 0)

            sha1 = data_st["current_sha256"]
            ack1 = data_st["current_ack_digest"]
            if _osmp_supports_v3_sign():
                code_sg, data_sg = _http_request(
                    f"{url_a}api/sign",
                    method="POST",
                    headers={"X-OSMP-Token": token_a},
                    payload={
                        "token": token_a,
                        "sha256": sha1,
                        "ack": ack1,
                        "approved_units": req_units,
                    },
                )
                self.assertEqual(code_sg, 200, f"Stage-A POST /api/sign 应成功: {data_sg}")
                self.assertTrue(data_sg.get("ok"))
                self.assertEqual(data_sg.get("status"), "SIGNED")
            else:
                sg_rc, sg_lines = ephemeral_engine.sign_v3(str(r1_cdir), sha1, ack1, repo_root=str(self.repo))
                self.assertEqual(sg_rc, 0, f"sign_v3 应成功: {sg_lines}")
        finally:
            server_a.shutdown()
            server_a.server_close()
            th_a.join(timeout=5)

        lock_doc = json.loads((r1_cdir / ".osmp" / "plan.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock_doc["schema_version"], 3)
        self.assertEqual(lock_doc["base_commit"], s0_head)
        self.assertTrue((r1_eph / "tree-base").is_dir(), "签字后必须挂载 tree-base worktree")

        # S2_SANDBOX_EXEC: 两张不相交单文件并发工单 + 候选树测试文件驻留硬拦截
        st2_rc, _, st2 = ephemeral_engine.derive_v3_step_state(r1_cdir, repo_root=self.repo)
        self.assertEqual(st2_rc, 0)
        self.assertEqual(st2["state"], "S2_SANDBOX_EXEC")
        ready_wos = st2["ready_work_orders"]
        self.assertEqual(len(ready_wos), 2, f"两个不相交单文件叶应同波并发派发: {ready_wos}")
        wo_billing = next(w["wo_id"] for w in ready_wos if "src/billing.py" in w["touches"])
        wo_ledger = next(w["wo_id"] for w in ready_wos if "src/ledger.py" in w["touches"])

        # 实施工单 1: 改 src/billing.py（尚未内化 amount <= 0 断言），故意混入候选树测试文件 tests/test_leak.py
        (self.repo / "src" / "billing.py").write_text(
            """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )
        _write_exec(
            r1_harness / f"wo_{wo_billing}_verify.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
assert charge(100, tier="vip")["fee"] == 5
assert charge(100, tier="standard")["fee"] == 10
print("wo billing verify ok")
""",
        )
        leak_test = self.repo / "tests" / "test_leak.py"
        leak_test.parent.mkdir(parents=True, exist_ok=True)
        leak_test.write_text("def test_leak(): assert True\n", encoding="utf-8")

        done_fn = osmp.cmd_done if _osmp_supports_v3_done() else ephemeral_engine.done_v3
        d_bad_rc, d_bad_lines, _ = done_fn(str(r1_cdir), wo_billing, repo_root=str(self.repo))
        self.assertNotEqual(d_bad_rc, 0, "候选树出现 tests/test_leak.py 必须被 done 拦截")
        self.assertIn("[osmp:候选树驻留测试]", "\n".join(d_bad_lines))

        # 清理泄露测试文件后重试 done 通过
        shutil.rmtree(self.repo / "tests")
        d1_rc, d1_lines, _ = done_fn(str(r1_cdir), wo_billing, repo_root=str(self.repo))
        self.assertEqual(d1_rc, 0, f"清理驻留测试后 billing 工单应通过: {d1_lines}")

        # 实施工单 2: 改 src/ledger.py 并通过 done
        (self.repo / "src" / "ledger.py").write_text(
            """from src.billing import charge


def record_payment(amount: int, tier: str = "standard") -> dict:
    res = charge(amount, tier=tier)
    channel = "vip_lane" if tier == "vip" else "default"
    return {"status": "ok", "channel": channel, **res}
""",
            encoding="utf-8",
        )
        _write_exec(
            r1_harness / f"wo_{wo_ledger}_verify.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.ledger import record_payment
assert record_payment(100, tier="vip")["channel"] == "vip_lane"
assert record_payment(100, tier="standard")["channel"] == "default"
print("wo ledger verify ok")
""",
        )
        d2_rc, d2_lines, _ = done_fn(str(r1_cdir), wo_ledger, repo_root=str(self.repo))
        self.assertEqual(d2_rc, 0, f"ledger 工单应通过: {d2_lines}")

        # S3_BLIND_ADVERSARY_SYNTH: 盲对抗探测负金额前置边界漏洞 + diff_mutator 全击杀
        st3_rc, _, st3_out = osmp.cmd_step(str(r1_cdir), repo_root=str(self.repo))
        self.assertEqual(st3_rc, 0)
        self.assertIn("S3_BLIND_ADVERSARY_SYNTH", st3_out)

        _write_exec(
            r1_harness / "blind_pbt.py",
            """import importlib.util, json, os, sys

def _load(root, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

b_mod = _load(sys.argv[sys.argv.index("--base") + 1], "r1_base_billing")
c_mod = _load(sys.argv[sys.argv.index("--cand") + 1], "r1_cand_billing")

findings = []
cases = 0
for amt in (10, 50, 100, 200):
    cases += 1
    if b_mod.charge(amt, tier="standard") != c_mod.charge(amt, tier="standard"):
        findings.append({
            "file": "src/billing.py",
            "line": 5,
            "summary": f"standard 费率在正金额 {amt} 发生意外漂移",
        })

# 边界探针：校验非正数金额是否被入口前置断言拒绝
cases += 1
try:
    bad_res = c_mod.charge(-10, tier="vip")
    findings.append({
        "file": "src/billing.py",
        "line": 5,
        "summary": "charge(-10, tier='vip') 未拒绝非正数金额，允许负数扣费",
        "shrunk_sequence": [{"op": "charge", "amount": -10, "tier": "vip"}],
        "base_output": "expected ValueError on amount <= 0",
        "cand_output": json.dumps(bad_res, sort_keys=True),
    })
except ValueError:
    pass

print(json.dumps({"executed_cases": cases, "findings": findings}, ensure_ascii=False))
""",
        )
        _write_exec(r1_harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        sy1_rc, sy1_lines, _ = ephemeral_engine.cmd_synth(r1_cdir, repo_root=self.repo)
        self.assertEqual(sy1_rc, 0, f"Round 1 synth 应成功: {sy1_lines}")

        r1_ce = json.loads((r1_cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        self.assertEqual(r1_ce["hard_blocks"], [])
        self.assertEqual(r1_ce["calibration"]["mutants_survived"], 0, "有效变异体应全部被击杀")
        ce_inv = next(c for c in r1_ce["counterexamples"] if c["kind"] == "INVARIANT_DRIFT")
        ce_pbt = next(c for c in r1_ce["counterexamples"] if c["kind"] == "STATE_FAULT_SEQ")
        self.assertEqual(len(r1_ce["counterexamples"]), 2, f"应精确产出 2 条软反例: {r1_ce['counterexamples']}")

        # S4_COUNTEREXAMPLE_RULING: Stage-B HTML & HTTP (/api/status -> STAGE_B, /api/rule 校验)
        st4_rc, _, st4_out = osmp.cmd_step(str(r1_cdir), repo_root=str(self.repo))
        self.assertEqual(st4_rc, 0)
        self.assertIn("S4_COUNTEREXAMPLE_RULING", st4_out)

        stage_b_html = (r1_cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")
        self.assertIn(ce_inv["id"], stage_b_html)
        self.assertIn(ce_pbt["id"], stage_b_html)
        self.assertIn("fold_as_law", stage_b_html)
        self.assertIn("osmp rule", stage_b_html)

        bad_empty_waive = [
            {"counterexample_id": ce_inv["id"], "decision": "waive", "reason": "   "},
            {"counterexample_id": ce_pbt["id"], "decision": "fold_as_law", "law_kind": "entry_assertion", "law_target": "src/billing.py#charge"},
        ]
        bad_empty_target = [
            {"counterexample_id": ce_inv["id"], "decision": "waive", "reason": "VIP 5% 折扣属于预期演进"},
            {"counterexample_id": ce_pbt["id"], "decision": "fold_as_law", "law_kind": "entry_assertion", "law_target": ""},
        ]
        valid_rulings = [
            {"counterexample_id": ce_inv["id"], "decision": "waive", "reason": "VIP 5% 折扣属于预期演进"},
            {"counterexample_id": ce_pbt["id"], "decision": "fold_as_law", "law_kind": "entry_assertion", "law_target": "src/billing.py#charge"},
        ]

        if _osmp_supports_stage_b_http():
            server_b, token_b, url_b = osmp.create_review_http_server(
                str(r1_cdir), repo_root=str(self.repo), host="127.0.0.1", port=0, once=False,
            )
            th_b = threading.Thread(target=server_b.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            th_b.start()
            try:
                b_st_code, b_st_data = _http_request(f"{url_b}api/status")
                self.assertEqual(b_st_code, 200)
                self.assertEqual(b_st_data.get("stage"), "STAGE_B", f"Stage-B /api/status 应报告 STAGE_B: {b_st_data}")

                # 空 waive 理由 -> HTTP 400 + [osmp:反例裁决非法]
                c_w, d_w = _http_request(
                    f"{url_b}api/rule",
                    method="POST",
                    headers={"X-OSMP-Token": token_b},
                    payload={"token": token_b, "rulings": bad_empty_waive},
                )
                self.assertEqual(c_w, 400, f"空 waive 理由应返回 400: {d_w}")
                self.assertIn("[osmp:反例裁决非法]", json.dumps(d_w, ensure_ascii=False))

                # 空 fold_as_law target -> HTTP 400 + [osmp:反例裁决非法]
                c_t, d_t = _http_request(
                    f"{url_b}api/rule",
                    method="POST",
                    headers={"X-OSMP-Token": token_b},
                    payload={"token": token_b, "rulings": bad_empty_target},
                )
                self.assertEqual(c_t, 400, f"空 fold_as_law target 应返回 400: {d_t}")
                self.assertIn("[osmp:反例裁决非法]", json.dumps(d_t, ensure_ascii=False))

                # 合法裁决 -> HTTP 200 并写盘 .osmp/rulings.json
                c_ok, d_ok = _http_request(
                    f"{url_b}api/rule",
                    method="POST",
                    headers={"X-OSMP-Token": token_b},
                    payload={"token": token_b, "rulings": valid_rulings},
                )
                self.assertEqual(c_ok, 200, f"合法 POST /api/rule 应成功: {d_ok}")
                self.assertTrue(d_ok.get("ok"))
                self.assertEqual(d_ok.get("status"), "RULED")
            finally:
                server_b.shutdown()
                server_b.server_close()
                th_b.join(timeout=5)
        else:
            r_w_rc, r_w_lines = ephemeral_engine.apply_rulings(r1_cdir, bad_empty_waive, repo_root=self.repo)
            self.assertNotEqual(r_w_rc, 0)
            self.assertIn("[osmp:反例裁决非法]", "\n".join(r_w_lines))
            r_t_rc, r_t_lines = ephemeral_engine.apply_rulings(r1_cdir, bad_empty_target, repo_root=self.repo)
            self.assertNotEqual(r_t_rc, 0)
            self.assertIn("[osmp:反例裁决非法]", "\n".join(r_t_lines))
            r_ok_rc, r_ok_lines = ephemeral_engine.apply_rulings(r1_cdir, valid_rulings, repo_root=self.repo)
            self.assertEqual(r_ok_rc, 0, f"合法 apply_rulings 应通过: {r_ok_lines}")

        self.assertTrue((r1_cdir / ".osmp" / "rulings.json").is_file())

        # S5_READY_TO_FOLD: 铁律尚未内化进 src/billing.py 前，预期 fold 被 [osmp:铁律未内化落盘] 拒绝
        st5_pending_rc, _, st5_pending = ephemeral_engine.derive_v3_step_state(r1_cdir, repo_root=self.repo)
        self.assertEqual(st5_pending_rc, 0)
        self.assertEqual(st5_pending["state"], "S5_READY_TO_FOLD")
        self.assertEqual(st5_pending.get("substate"), "LAW_INTERNALIZE_PENDING")

        f_bad_rc, f_bad_lines, _ = ephemeral_engine.cmd_fold(r1_cdir, repo_root=self.repo)
        self.assertNotEqual(f_bad_rc, 0, "铁律未落盘前 fold 必须拒绝")
        self.assertIn("[osmp:铁律未内化落盘]", "\n".join(f_bad_lines))

        # 实施代理将 entry_assertion 铁律真正内化进 src/billing.py#charge
        (self.repo / "src" / "billing.py").write_text(
            """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if amount <= 0:
        raise ValueError("law: amount > 0")
    if tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )

        st5_ready_rc, _, st5_ready_out = osmp.cmd_step(str(r1_cdir), repo_root=str(self.repo))
        self.assertEqual(st5_ready_rc, 0)
        self.assertIn("S5_READY_TO_FOLD", st5_ready_out)

        # 执行 fold：落盘定长 openspec/topology.json + 打印 FOLD_RECEIPT + 物理焚毁
        f_rc, f_lines, f_out = ephemeral_engine.cmd_fold(r1_cdir, repo_root=self.repo)
        self.assertEqual(f_rc, 0, f"铁律内化后 fold 应成功: {f_lines}")
        self.assertIn("FOLD_RECEIPT: OK", f_out)
        self.assertIn("entry_assertion->src/billing.py#charge", f_out)

        topo_path = self.repo / "openspec" / "topology.json"
        self.assertTrue(topo_path.is_file(), "fold 应写出定长 openspec/topology.json")
        topo_doc = json.loads(topo_path.read_text(encoding="utf-8"))
        self.assertTrue(topo_doc.get("modules"))

        # ---- 零负债物理焚毁断言 ----
        self.assertFalse(r1_eph.exists(), "Sandbox_ephemeral 目录必须在 fold 后物理消失")
        self.assertFalse(r1_cdir.exists(), "openspec/changes/<round1>/ 目录必须在 fold 后物理消失")
        self.assertEqual(_git_worktree_count(self.repo), 1, "git worktree list 应仅剩主工作树")

        leftover_files = [
            p.relative_to(self.repo).as_posix()
            for p in self.repo.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(self.repo).parts and "__pycache__" not in p.parts
        ]
        for rel in leftover_files:
            self.assertFalse(ephemeral_engine._is_test_file(rel), f"折叠后候选树不应残留测试文件: {rel}")
            self.assertNotIn(".osmp", rel.split("/"), f"折叠后不应残留 .osmp 文件: {rel}")
            self.assertNotIn(Path(rel).name, ("claims.tsv", "ledger.tsv", "closure.tsv"), f"折叠后不应残留过程台账: {rel}")
        self.assertIn("openspec/topology.json", leftover_files)
        self.assertIn("src/billing.py", leftover_files)

        # 将折叠后的纯净 S1 正式提交至 Git
        s1_head = _commit_all(self.repo, env, "S1 folded round-1-vip-billing")
        self.assertNotEqual(s1_head, s0_head)

        # ===================================================================
        # Round 2: 零历史冷启动于 S1，故意破坏 Round 1 内化铁律并立即被即焚探针撞出反例
        # ===================================================================
        r2_change = "round-2-enterprise-tier"
        r2_plan = _make_v3_plan(
            r2_change,
            include_ledger_leaf=False,
            include_audit_keep=True,
            quote="企业用户需要 2% 专属费率",
        )
        r2_cdir, r2_eph, r2_dirs = self._write_plan(r2_change, r2_plan)
        r2_harness = r2_dirs["harness"]

        # 冷启动探针（完全不读任何 Round 1 历史，仅现场探索 S1 实测行为）
        _write_exec(
            r2_harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.ledger:record_payment"]'),
        )
        _write_exec(
            r2_harness / "probe_trace.py",
            """import json, os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge

def _rejects_non_positive():
    for bad_amt in (0, -5):
        try:
            charge(bad_amt, tier="standard")
            return False, f"charge({bad_amt}) did not raise ValueError"
        except ValueError:
            pass
    return True, "raises ValueError for <= 0"

holds_guard, detail = _rejects_non_positive()
print(json.dumps({
    "executed_cases": 4,
    "invariants": [
        {
            "id": "rejects_non_positive_amount",
            "holds": holds_guard,
            "file": "src/billing.py",
            "line": 5,
            "sample_input": "charge(0) / charge(-5)",
            "output": detail,
        }
    ],
}))
""",
        )
        _write_exec(
            r2_harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
res = charge(100, tier="enterprise")
if res["fee"] != 2:
    print(f"SYMPTOM_RED: enterprise fee={res['fee']}")
    sys.exit(1)
print(f"SYMPTOM_GREEN: enterprise fee={res['fee']}")
sys.exit(0)
""",
        )

        p2_rc, p2_lines, _ = ephemeral_engine.cmd_probe(r2_cdir, repo_root=self.repo)
        self.assertEqual(p2_rc, 0, f"Round 2 probe 应通过: {p2_lines}")
        probe2 = json.loads((r2_cdir / ".osmp" / "probe.json").read_text(encoding="utf-8"))
        self.assertEqual(probe2["base_commit"], s1_head)

        sha2 = plan_ir.semantic_hash(r2_plan)
        ack2 = plan_ir.review_ack_digest(r2_plan)
        s2_rc, s2_lines = ephemeral_engine.sign_v3(str(r2_cdir), sha2, ack2, repo_root=str(self.repo))
        self.assertEqual(s2_rc, 0, f"Round 2 sign_v3 应通过: {s2_lines}")

        # Round 2 候选代码新增 enterprise 费率，但故意删掉 Round 1 内化的 `if amount <= 0: raise ValueError(...)`
        (self.repo / "src" / "billing.py").write_text(
            """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if tier == "enterprise":
        fee = amount // 50
    elif tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )

        r2_ready = logical_view.ready_work_orders(r2_plan, proven_set=set())
        r2_wo = r2_ready[0]["wo_id"]
        _write_exec(
            r2_harness / f"wo_{r2_wo}_verify.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
assert charge(100, tier="enterprise")["fee"] == 2
assert charge(100, tier="vip")["fee"] == 5
print("round 2 wo verify ok")
""",
        )
        r2_d_rc, r2_d_lines, _ = ephemeral_engine.done_v3(r2_cdir, r2_wo, repo_root=self.repo)
        self.assertEqual(r2_d_rc, 0, f"Round 2 done_v3 应通过: {r2_d_lines}")

        # Round 2 盲对抗探针：双树差分对比 S1(--base) vs Round 2 候选(--cand)
        _write_exec(
            r2_harness / "blind_pbt.py",
            """import importlib.util, json, os, sys

def _load(root, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def _call_safe(mod, amount, tier):
    try:
        return ("ok", mod.charge(amount, tier=tier))
    except Exception as exc:
        return ("err", type(exc).__name__)

b_mod = _load(sys.argv[sys.argv.index("--base") + 1], "r2_base_billing")
c_mod = _load(sys.argv[sys.argv.index("--cand") + 1], "r2_cand_billing")

findings = []
cases = 0
for amt in (-5, 0, 10, 100):
    cases += 1
    b_out = _call_safe(b_mod, amt, "standard")
    c_out = _call_safe(c_mod, amt, "standard")
    if b_out != c_out:
        findings.append({
            "file": "src/billing.py",
            "line": 5,
            "summary": f"Round 1 入口前置契约回归：amount={amt} 基线与候选行为分叉",
            "shrunk_sequence": [{"op": "charge", "amount": amt, "tier": "standard"}],
            "base_output": json.dumps(b_out, ensure_ascii=False),
            "cand_output": json.dumps(c_out, ensure_ascii=False),
        })
        break

print(json.dumps({"executed_cases": cases, "findings": findings}, ensure_ascii=False))
""",
        )
        _write_exec(r2_harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        sy2_rc, sy2_lines, _ = ephemeral_engine.cmd_synth(r2_cdir, repo_root=self.repo)
        self.assertEqual(sy2_rc, 0, f"Round 2 synth 应成功并抓出回归反例: {sy2_lines}")

        r2_ce = json.loads((r2_cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        self.assertEqual(r2_ce["hard_blocks"], [])
        r2_kinds = {c["kind"] for c in r2_ce["counterexamples"]}
        self.assertIn("INVARIANT_DRIFT", r2_kinds, f"Round 2 应由 probe_trace 撞出铁律漂移反例: {r2_ce['counterexamples']}")
        self.assertIn("STATE_FAULT_SEQ", r2_kinds, f"Round 2 应由 blind_pbt 撞出入口契约回归反例: {r2_ce['counterexamples']}")
        r2_inv = next(c for c in r2_ce["counterexamples"] if c["kind"] == "INVARIANT_DRIFT")
        self.assertEqual(r2_inv["invariant_id"], "rejects_non_positive_amount")
        self.assertTrue(r2_eph.exists())


if __name__ == "__main__":
    unittest.main()
