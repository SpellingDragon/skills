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
import contextlib
import inspect
import io
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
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

    def _prepare_s3_vip_change(self, change: str) -> tuple[Path, Path, dict[str, Path], str]:
        """推进最小合法 v3 变更通过 probe -> sign_v3 -> done_v3 至 S3_BLIND_ADVERSARY_SYNTH。"""
        plan = _make_v3_plan(change, include_ledger_leaf=False, include_audit_keep=True)
        cdir, eph_root, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]

        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.ledger:record_payment"]'),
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

        p_rc, p_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(p_rc, 0, f"probe 应通过: {p_lines}")

        sha = plan_ir.semantic_hash(plan)
        ack = plan_ir.review_ack_digest(plan)
        s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(self.repo))
        self.assertEqual(s_rc, 0, f"sign_v3 应通过: {s_lines}")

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
        return cdir, eph_root, dirs, wo_id

    def test_default_offtree_sandbox_and_r47_relative_leak_guard(self):
        """默认沙箱根脱树落入用户持久缓存目录，S3 暴露 BLIND_WORKTREE_ROOT，R47 阻断相对路径越界。"""
        saved_eph = os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
        try:
            default_root = ephemeral_engine.ephemeral_root_of(self.repo, "x")
        finally:
            if saved_eph is not None:
                os.environ["OSMP_EPHEMERAL_ROOT"] = saved_eph

        persistent_base = ephemeral_engine._persistent_ephemeral_base_dir().resolve()
        repo_resolved = self.repo.resolve()
        self.assertTrue(default_root.is_relative_to(persistent_base), f"默认沙箱根不在持久缓存目录内: {default_root} vs {persistent_base}")
        self.assertTrue(default_root.parent.name.startswith("osmp-ephemeral-"), f"默认沙箱父目录命名不符: {default_root}")
        self.assertFalse(default_root.is_relative_to(repo_resolved), f"默认沙箱根不应位于 repo 内: {default_root}")
        self.assertNotIn(default_root, {repo_resolved, *repo_resolved.parents})

        self._seed_base_repo(include_app=False, include_legacy_test=False)
        cdir, _, dirs, _ = self._prepare_s3_vip_change("r47-relative-leak")
        harness = dirs["harness"]

        st_rc, _, st_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(st_rc, 0)
        self.assertIn("S3_BLIND_ADVERSARY_SYNTH", st_out)
        self.assertIn(f"BLIND_WORKTREE_ROOT: {dirs['tree_base']}", st_out)

        leak_cases = (
            (
                "dotdot_slash",
                """import json, sys
target = "../outside_probe"
print(json.dumps({"executed_cases": 1, "findings": [], "target": target}))
""",
            ),
            (
                "pathlib_parents",
                """import json
from pathlib import Path
root = Path(__file__).parents[2]
print(json.dumps({"executed_cases": 1, "findings": [], "root": str(root)}))
""",
            ),
        )
        for label, script_body in leak_cases:
            with self.subTest(case=label):
                _write_exec(harness / "blind_pbt.py", script_body)
                sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
                self.assertNotEqual(sy_rc, 0, f"{label} 应被 R47 阻断")
                self.assertIn("[osmp:盲对抗视野泄露]", "\n".join(sy_lines))
                ce = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                hb_ids = {hb.get("id") for hb in ce.get("hard_blocks", []) if isinstance(hb, dict)}
                self.assertIn("HB-BLIND-LEAK-001", hb_ids)

    def test_fold_diff_only_law_wo_verify_regression_and_orchestration_spec_guard(self):
        """S5 仅追加注释不可满足既有返回类型标注，wo_*_verify 回归拒折不焚毁，顶层 orchestration spec 受保护。"""
        env, _ = self._seed_base_repo(include_app=False, include_legacy_test=False)
        top_orch_spec = self.repo / "openspec" / "specs" / "orchestration" / "spec.md"
        top_orch_spec.parent.mkdir(parents=True, exist_ok=True)
        canonical_orch_text = "# Canonical Top-Level Orchestration Spec\n"
        top_orch_spec.write_text(canonical_orch_text, encoding="utf-8")
        _commit_all(self.repo, env, "seed top-level orchestration spec")

        cdir, eph_root, dirs, wo_id = self._prepare_s3_vip_change("fold-hardening-guard")
        harness = dirs["harness"]
        _write_exec(
            harness / "blind_pbt.py",
            """import importlib.util, json, os, sys
cand_dir = sys.argv[sys.argv.index("--cand") + 1]
spec = importlib.util.spec_from_file_location("cand_b", os.path.join(cand_dir, "src", "billing.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
findings = []
try:
    bad_res = mod.charge(-10, tier="vip")
    findings.append({
        "file": "src/billing.py",
        "line": 8,
        "summary": "charge(-10, tier='vip') 未拒绝非正数金额",
        "shrunk_sequence": [{"op": "charge", "amount": -10, "tier": "vip"}],
        "base_output": "expected ValueError on amount <= 0",
        "cand_output": json.dumps(bad_res, sort_keys=True),
    })
except ValueError:
    pass
print(json.dumps({"executed_cases": 1, "findings": findings}, ensure_ascii=False))
""",
        )
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertEqual(sy_rc, 0, f"synth 应成功: {sy_lines}")
        ce_data = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        ce_pbt = next(c for c in ce_data["counterexamples"] if c["kind"] == "STATE_FAULT_SEQ")
        rulings = []
        for ce_item in ce_data["counterexamples"]:
            if ce_item["id"] == ce_pbt["id"]:
                rulings.append({
                    "counterexample_id": ce_item["id"],
                    "decision": "fold_as_law",
                    "law_kind": "type_or_visibility",
                    "law_target": "src/billing.py#charge",
                })
            else:
                rulings.append({
                    "counterexample_id": ce_item["id"],
                    "decision": "waive",
                    "reason": "本测试仅核验 billing#charge 铁律落盘，非目标软反例预期豁免",
                })
        r_rc, r_lines, _ = ephemeral_engine.cmd_rule(cdir, rulings, repo_root=self.repo)
        self.assertEqual(r_rc, 0, f"cmd_rule 应通过: {r_lines}")

        # 1) synth-snapshot 中 charge 已带 `-> dict`；S5 仅追加注释必须被拒
        billing_path = self.repo / "src" / "billing.py"
        billing_path.write_text(
            """import os


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    # comment only: must not satisfy diff-only law check via existing -> dict
    if tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )
        law_ok_cmt, law_reason_cmt = ephemeral_engine._check_code_law_in_file(
            self.repo,
            dirs["tree_base"],
            "type_or_visibility",
            "src/billing.py#charge",
            ce_data["cand_file_hashes"],
            eph_root=eph_root,
        )
        self.assertFalse(law_ok_cmt, "仅追加注释不应通过 diff-only 铁律核验")
        self.assertTrue(law_reason_cmt)
        f_cmt_rc, f_cmt_lines, _ = ephemeral_engine.cmd_fold(cdir, repo_root=self.repo)
        self.assertNotEqual(f_cmt_rc, 0, "仅追加注释时 cmd_fold 必须拒绝")
        self.assertIn("osmp:铁律未内化落盘", "\n".join(f_cmt_lines))
        self.assertTrue(eph_root.exists())
        self.assertTrue(cdir.exists())

        # 2) 新增真实断言/类型守卫行后通过 _check_code_law_in_file
        billing_path.write_text(
            """import os


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if not isinstance(amount, int) or amount <= 0:
        raise ValueError("law: positive int amount")
    if tier == "vip":
        fee = amount // 20
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )
        law_ok_real, law_reason_real = ephemeral_engine._check_code_law_in_file(
            self.repo,
            dirs["tree_base"],
            "type_or_visibility",
            "src/billing.py#charge",
            ce_data["cand_file_hashes"],
            eph_root=eph_root,
        )
        self.assertTrue(law_ok_real, f"真实新增类型守卫应通过核验: {law_reason_real}")

        # 3) wo_*_verify 回归失败时 cmd_fold 拒绝且不焚毁目录
        wo_verify_path = harness / f"wo_{wo_id}_verify.py"
        orig_wo_verify = wo_verify_path.read_text(encoding="utf-8")
        _write_exec(wo_verify_path, 'import sys\nprint("WO_REGRESSION_RED")\nsys.exit(1)\n')
        f_reg_rc, f_reg_lines, _ = ephemeral_engine.cmd_fold(cdir, repo_root=self.repo)
        self.assertNotEqual(f_reg_rc, 0, "wo_*_verify 回归失败时 cmd_fold 必须拒绝")
        reg_joined = "\n".join(f_reg_lines)
        self.assertIn("osmp:铁律未内化落盘", reg_joined)
        self.assertIn(wo_verify_path.name, reg_joined)
        self.assertTrue(eph_root.exists(), "回归失败拒折时不得焚毁沙箱")
        self.assertTrue(cdir.exists(), "回归失败拒折时不得焚毁变更目录")

        # 4) 复原 wo_*_verify 并验证 _merge_change_specs 保护顶层 orchestration/spec.md
        _write_exec(wo_verify_path, orig_wo_verify)
        (cdir / "specs" / "orchestration").mkdir(parents=True, exist_ok=True)
        (cdir / "specs" / "orchestration" / "spec.md").write_text("# Draft Must Not Overwrite\n", encoding="utf-8")
        (cdir / "specs" / "billing").mkdir(parents=True, exist_ok=True)
        (cdir / "specs" / "billing" / "spec.md").write_text("# Billing Folded Spec\n", encoding="utf-8")
        f_ok_rc, f_ok_lines, f_ok_out = ephemeral_engine.cmd_fold(cdir, repo_root=self.repo)
        self.assertEqual(f_ok_rc, 0, f"复原后 cmd_fold 应通过: {f_ok_lines}")
        self.assertIn("FOLD_RECEIPT: OK", f_ok_out)
        self.assertEqual(top_orch_spec.read_text(encoding="utf-8"), canonical_orch_text)
        billing_spec = self.repo / "openspec" / "specs" / "billing" / "spec.md"
        self.assertTrue(billing_spec.is_file())
        self.assertEqual(billing_spec.read_text(encoding="utf-8"), "# Billing Folded Spec\n")

        # 直接调用 _merge_change_specs 亦不得覆盖既有顶层 orchestration/spec.md
        fake_cdir = self.eph_base / "direct-merge-check"
        (fake_cdir / "specs" / "orchestration").mkdir(parents=True, exist_ok=True)
        (fake_cdir / "specs" / "orchestration" / "spec.md").write_text("# Direct Overwrite Attempt\n", encoding="utf-8")
        ephemeral_engine._merge_change_specs(fake_cdir, self.repo)
        self.assertEqual(top_orch_spec.read_text(encoding="utf-8"), canonical_orch_text)

    def test_tech_proper_noun_allowlist_and_validate_doctor(self):
        """生态专名 Node.js/Next.js 免误报，scripts/node.js 仍阻断，validate.sh doctor 通过。"""
        def _plan_with_goal(goal_text: str) -> dict:
            plan = _make_v3_plan("tech-noun-allowlist", include_ledger_leaf=False, include_audit_keep=True)
            plan["design_brief"] = {
                "background_and_goals": {
                    "pain_point": "审阅页需要准确区分生态专名与实际源码路径。",
                    "goal": goal_text,
                    "scope_boundary": "仅验证高层简报噪音校验规则，不修改运行时主干。",
                },
                "conceptual_architecture": {
                    "overview": "由账务入口委托计费模块完成分级费率计算。",
                    "components": [
                        {
                            "id": "billing",
                            "name": "计费核心模块",
                            "responsibility": "按用户等级计算费率与净额",
                            "change": "modify",
                        },
                        {
                            "id": "ledger",
                            "name": "账务入口模块",
                            "responsibility": "委托计费核心并返回结算记录",
                            "change": "keep",
                        },
                    ],
                    "walkthrough": [
                        {
                            "title": "接收结算请求并委托计费",
                            "explanation": "账务入口将金额与等级转发给计费核心模块。",
                            "focus_id": "ledger",
                        },
                        {
                            "title": "按等级分派费率计算",
                            "explanation": "计费核心模块依据分级规则计算费用与净额。",
                            "focus_id": "billing",
                        },
                    ],
                },
                "core_algorithms": [
                    {
                        "id": "ALG-TIER-FEE",
                        "title": "分级费率结算计算机制",
                        "diagram_ref": "SEQ-CHARGE-TIER",
                        "preconditions": "输入为正整数金额与合法用户等级。",
                        "core_mechanics": [
                            "标准等级按默认费率比例扣减费用。",
                            "会员等级按专属折扣比例计算费用与净额。",
                        ],
                        "invariants": "正金额场景恒满足费用非负且净额等于金额减费用。",
                        "leaves": ["01-billing#01.1"],
                    }
                ],
                "tradeoffs": [
                    {
                        "adr_id": "ADR-1",
                        "topic": "集中维护分级费率逻辑",
                        "chosen": "在计费权威模块内集中收敛费率分支",
                        "rejected": "通过全局环境变量隐式传递费率状态",
                        "impact": "避免污染下游审计消费方，保持边界清晰",
                    }
                ],
            }
            return plan_ir.normalize_plan(plan)

        ok_rc, ok_lines = plan_ir.validate_plan(
            _plan_with_goal("基于 Node.js 与 Next.js 构建高层审阅与校验能力")
        )
        self.assertEqual(ok_rc, 0, f"生态专名不应被误报为编码噪音: {ok_lines}")
        self.assertNotIn("plan:高层混入编码噪音", "\n".join(ok_lines))

        bad_rc, bad_lines = plan_ir.validate_plan(
            _plan_with_goal("修改 scripts/node.js 实现高层审阅与校验能力")
        )
        self.assertNotEqual(bad_rc, 0, "源码路径 scripts/node.js 必须被拦截")
        self.assertIn("[plan:高层混入编码噪音]", "\n".join(bad_lines))

        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        doc_proc = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "doctor"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(doc_proc.returncode, 0, f"validate.sh doctor 失败:\n{doc_proc.stdout}\n{doc_proc.stderr}")
        self.assertIn("DOCTOR: OK", doc_proc.stdout)

    def test_programmatic_verify_budget_touch_routing_and_parallel_synth(self):
        """端到端实测三重效率保障：done_v3 硬预算阻断与计时、touches 优先耗时升序短路、多 worktree 并发 synth 与零残留清理。"""
        self._seed_base_repo(include_app=False, include_legacy_test=False)
        change = "perf-triple-guard"
        plan = _make_v3_plan(change, include_ledger_leaf=False, include_audit_keep=True)
        cdir, eph_root, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]

        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.ledger:record_payment"]'),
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

        p_rc, p_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(p_rc, 0, f"probe 应通过: {p_lines}")
        s_rc, s_lines = ephemeral_engine.sign_v3(
            str(cdir),
            plan_ir.semantic_hash(plan),
            plan_ir.review_ack_digest(plan),
            repo_root=str(self.repo),
        )
        self.assertEqual(s_rc, 0, f"sign_v3 应通过: {s_lines}")

        # 构造 2 个分离的实质 Diff Hunk（_base_fee 与 charge），兼供 ③ 触发真实并发变异击杀
        (self.repo / "src" / "billing.py").write_text(
            """import os


def _base_fee(amount: int) -> int:
    return max(1, amount // 10) if amount > 0 else 0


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
        wo_verify = harness / f"wo_{wo_id}_verify.py"
        proven_path = cdir / ".osmp" / "proven" / f"{wo_id}.json"

        # ① done_v3 单脚本耗时硬预算阻断与 verify_elapsed_sec 落盘
        _write_exec(wo_verify, 'import time\ntime.sleep(0.3)\nprint("slow ok")\n')
        saved_budget = os.environ.get("OSMP_WO_VERIFY_MAX_SEC")
        try:
            os.environ["OSMP_WO_VERIFY_MAX_SEC"] = "0.2"
            slow_rc, slow_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
        finally:
            if saved_budget is None:
                os.environ.pop("OSMP_WO_VERIFY_MAX_SEC", None)
            else:
                os.environ["OSMP_WO_VERIFY_MAX_SEC"] = saved_budget
        slow_joined = "\n".join(slow_lines)
        self.assertNotEqual(slow_rc, 0, f"超预算 wo_*_verify 必须被 done_v3 拒绝: {slow_joined}")
        self.assertIn("[osmp:探针脚本失格]", slow_joined)
        self.assertIn("耗时超预算", slow_joined)
        self.assertFalse(proven_path.exists(), "超预算失败时不得写出 proven 收据")

        _write_exec(
            wo_verify,
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
assert charge(10, tier="standard")["fee"] == 1
assert charge(100, tier="standard")["fee"] == 10
assert charge(100, tier="vip")["fee"] == 5
print("wo verify ok")
""",
        )
        d_rc, d_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
        self.assertEqual(d_rc, 0, f"恢复快速 wo_*_verify 后 done_v3 应通过: {d_lines}")
        self.assertTrue(proven_path.is_file())
        receipt = json.loads(proven_path.read_text(encoding="utf-8"))
        elapsed_val = receipt.get("verify_elapsed_sec")
        self.assertIsInstance(elapsed_val, float)
        self.assertFalse(isinstance(elapsed_val, bool))
        self.assertTrue(math.isfinite(elapsed_val) and elapsed_val > 0, f"verify_elapsed_sec 必须为正浮点数: {receipt}")

        # ② touches 命中优先 + 耗时升序排列与 matched_scripts 快速判败短路
        route_dir = self.eph_base / "routing-check"
        route_dir.mkdir(parents=True, exist_ok=True)
        marker_sym = route_dir / "sym_ran.marker"
        marker_unmatched = route_dir / "unmatched_ran.marker"
        marker_pbt = route_dir / "pbt_ran.marker"

        _write_exec(route_dir / "wo_match_slow_verify.py", 'print("match slow ok")\n')
        _write_exec(route_dir / "wo_match_fast_verify.py", 'import sys\nprint("MATCHED_FAIL")\nsys.exit(1)\n')
        _write_exec(
            route_dir / "wo_other_slow_verify.py",
            f'from pathlib import Path\nPath({str(marker_unmatched)!r}).write_text("ran")\nprint("other slow ok")\n',
        )
        _write_exec(
            route_dir / "wo_other_fast_verify.py",
            f'from pathlib import Path\nPath({str(marker_unmatched)!r}).write_text("ran")\nprint("other fast ok")\n',
        )
        sym_route = _write_exec(
            route_dir / "symptom_route.py",
            f'from pathlib import Path\nPath({str(marker_sym)!r}).write_text("ran")\nprint("sym ok")\n',
        )
        pbt_route = _write_exec(
            route_dir / "pbt_route.py",
            f'import json\nfrom pathlib import Path\nPath({str(marker_pbt)!r}).write_text("ran")\nprint(json.dumps({{"executed_cases": 1, "findings": []}}))\n',
        )
        proven_orders = {
            "match_slow": {"leaves": [], "touches": ["src/billing.py"], "verify_elapsed_sec": 0.8},
            "match_fast": {"leaves": [], "touches": ["src/billing.py"], "verify_elapsed_sec": 0.1},
            "other_slow": {"leaves": [], "touches": ["src/ledger.py"], "verify_elapsed_sec": 0.9},
            "other_fast": {"leaves": [], "touches": ["src/ledger.py"], "verify_elapsed_sec": 0.05},
        }
        verify_entries = ephemeral_engine._collect_proven_verify_entries(route_dir, proven_orders)
        matched_s, unmatched_s = ephemeral_engine._order_verify_scripts_for_mutant(verify_entries, "src/billing.py")
        self.assertEqual([p.name for p in matched_s], ["wo_match_fast_verify.py", "wo_match_slow_verify.py"])
        self.assertEqual([p.name for p in unmatched_s], ["wo_other_fast_verify.py", "wo_other_slow_verify.py"])

        suite_ok, suite_reason = ephemeral_engine._run_mutation_suite_on_scratch(
            self.repo,
            dirs["tree_base"],
            eph_root,
            route_dir,
            sym_route,
            [*matched_s, *unmatched_s],
            pbt_route,
            0,
            timeout=10,
            matched_scripts=matched_s,
            unmatched_scripts=unmatched_s,
        )
        self.assertFalse(suite_ok, f"matched_scripts 判败时应立即返回 False: {suite_reason}")
        self.assertIn("wo_match_fast_verify.py", suite_reason)
        self.assertFalse(marker_sym.exists(), "matched_scripts 判败后不应再执行 symptom_witness")
        self.assertFalse(marker_unmatched.exists(), "matched_scripts 判败后不应再执行 unmatched_scripts")
        self.assertFalse(marker_pbt.exists(), "matched_scripts 判败后不应再执行 blind_pbt")

        # ③ 多 tree-scratch 并发工作池（OSMP_SYNTH_WORKERS=2）与零残留清理
        _write_exec(
            harness / "blind_pbt.py",
            """import importlib.util, json, os, sys

def _load(root, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

b_mod = _load(sys.argv[sys.argv.index("--base") + 1], "perf_base_billing")
c_mod = _load(sys.argv[sys.argv.index("--cand") + 1], "perf_cand_billing")
findings = []
cases = 0
for amt in (10, 50, 100):
    cases += 1
    if b_mod.charge(amt, tier="standard") != c_mod.charge(amt, tier="standard"):
        findings.append({"file": "src/billing.py", "line": 5, "summary": f"drift at {amt}"})
print(json.dumps({"executed_cases": cases, "findings": findings}, ensure_ascii=False))
""",
        )
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        saved_workers = os.environ.get("OSMP_SYNTH_WORKERS")
        try:
            os.environ["OSMP_SYNTH_WORKERS"] = "2"
            sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        finally:
            if saved_workers is None:
                os.environ.pop("OSMP_SYNTH_WORKERS", None)
            else:
                os.environ["OSMP_SYNTH_WORKERS"] = saved_workers

        self.assertEqual(sy_rc, 0, f"OSMP_SYNTH_WORKERS=2 时 cmd_synth 应成功: {sy_lines}")
        ce_path = cdir / ".osmp" / "counterexamples.json"
        self.assertTrue(ce_path.is_file(), "counterexamples.json 必须正常落盘")
        ce_data = json.loads(ce_path.read_text(encoding="utf-8"))
        self.assertEqual(ce_data["hard_blocks"], [])
        cal = ce_data["calibration"]
        self.assertEqual(cal["synth_workers"], 2)
        self.assertGreaterEqual(cal["mutants_killed"], 2)
        self.assertEqual(cal["mutants_survived"], 0)
        self.assertIsInstance(cal["synth_elapsed_sec"], (int, float))
        self.assertFalse(isinstance(cal["synth_elapsed_sec"], bool))
        self.assertTrue(math.isfinite(cal["synth_elapsed_sec"]) and cal["synth_elapsed_sec"] >= 0)

        self.assertFalse((eph_root / "tree-scratch-1").exists(), "tree-scratch-1 必须被 finally 清理无残留")
        leftover_pbt = sorted(p.name for p in dirs["cache"].glob("pbt-worker-*"))
        self.assertEqual(leftover_pbt, [], f"pbt-worker-* 必须被 finally 清理无残留: {leftover_pbt}")
        wt_proc = subprocess.run(
            ["git", "-C", str(self.repo), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertNotIn("tree-scratch-1", wt_proc.stdout, "git worktree 列表不应残留 tree-scratch-1")

        # ④ sandbox_env 默认注入 OSMP_SKIP_AUTO_VIEW_RENDER=1 且 _try_render_html 短路跳过渲染
        self.assertTrue((cdir / "plan.json").is_file(), "plan.json 必须存在以验证 _try_render_html 短路")
        env_without_skip = dict(os.environ)
        env_without_skip.pop("OSMP_SKIP_AUTO_VIEW_RENDER", None)
        with mock.patch.dict(os.environ, env_without_skip, clear=True):
            self.assertEqual(
                ephemeral_engine.sandbox_env(eph_root).get("OSMP_SKIP_AUTO_VIEW_RENDER"),
                "1",
            )
            with mock.patch.object(logical_view, "render_html") as mock_render_enabled:
                ephemeral_engine._try_render_html(cdir)
                mock_render_enabled.assert_called_once_with(str(cdir))
        with mock.patch.dict(os.environ, {"OSMP_SKIP_AUTO_VIEW_RENDER": "1"}):
            with mock.patch.object(logical_view, "render_html") as mock_render_skipped:
                ephemeral_engine._try_render_html(cdir)
                mock_render_skipped.assert_not_called()

        # ⑤ run_harness_script 超时整组回收：派生后台 sleep 30 孙进程不得残留
        pid_file = route_dir / "grandchild.pid"
        if pid_file.exists():
            pid_file.unlink()
        timeout_script = _write_exec(
            route_dir / "wo_timeout_grandchild.py",
            f"""import subprocess, time
from pathlib import Path
child = subprocess.Popen(["sleep", "30"])
pid_file = Path({str(pid_file)!r})
tmp_file = pid_file.with_suffix(".tmp")
tmp_file.write_text(str(child.pid), encoding="utf-8")
tmp_file.replace(pid_file)
print(f"spawned {{child.pid}}", flush=True)
time.sleep(30)
""",
        )
        t_rc, _t_out, t_err = ephemeral_engine.run_harness_script(
            timeout_script, [], cwd=self.repo, eph_root=eph_root, timeout=1
        )
        self.assertEqual(t_rc, 124, f"超时必须返回 124，实际={t_rc}, stderr={t_err}")
        self.assertTrue(pid_file.is_file(), "超时前后台 sleep 30 子进程 PID 必须已落盘")
        child_pid = int(pid_file.read_text(encoding="utf-8").strip())
        try:
            with self.assertRaises(ProcessLookupError):
                os.kill(child_pid, 0)
        finally:
            try:
                os.kill(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        # ⑥ _build_reverse_file_impact_map + _order_verify_scripts_for_mutant 反向闭包剪枝
        impact_map = ephemeral_engine._build_reverse_file_impact_map({}, repo=self.repo)
        impacted_billing = impact_map["src/billing.py"]
        self.assertIn("src/billing.py", impacted_billing)
        self.assertIn("src/ledger.py", impacted_billing)
        self.assertNotIn("src/audit_consumer.py", impacted_billing)
        prune_dir = route_dir / "prune-check"
        _write_exec(prune_dir / "wo_direct_verify.py", 'print("direct")\n')
        _write_exec(prune_dir / "wo_downstream_verify.py", 'print("downstream")\n')
        _write_exec(prune_dir / "wo_unrelated_code_verify.py", 'print("unrelated")\n')
        _write_exec(prune_dir / "wo_doc_verify.py", 'print("doc")\n')
        prune_orders = {
            "direct": {"leaves": [], "touches": ["src/billing.py"], "verify_elapsed_sec": 0.1},
            "downstream": {"leaves": [], "touches": ["src/ledger.py"], "verify_elapsed_sec": 0.2},
            "unrelated_code": {"leaves": [], "touches": ["src/audit_consumer.py"], "verify_elapsed_sec": 0.05},
            "doc": {"leaves": [], "touches": ["SKILL.md", ".gitignore"], "verify_elapsed_sec": 0.01},
        }
        prune_entries = ephemeral_engine._collect_proven_verify_entries(prune_dir, prune_orders)
        p_matched, p_unmatched = ephemeral_engine._order_verify_scripts_for_mutant(
            prune_entries, "src/billing.py", impacted_files=impacted_billing
        )
        self.assertEqual([p.name for p in p_matched], ["wo_direct_verify.py"])
        self.assertEqual([p.name for p in p_unmatched], ["wo_downstream_verify.py"])
        # 即便纯文档/配置路径误入 impacted_files，仍须被 _order_verify_scripts_for_mutant 剪除
        p_matched_doc, p_unmatched_doc = ephemeral_engine._order_verify_scripts_for_mutant(
            prune_entries, "src/billing.py", impacted_files=impacted_billing | {"SKILL.md", ".gitignore"}
        )
        self.assertEqual([p.name for p in p_matched_doc], ["wo_direct_verify.py"])
        self.assertEqual([p.name for p in p_unmatched_doc], ["wo_downstream_verify.py"])

    def test_ast_fake_mutant_filter_nonbreaking_blast_and_zero_human_direct_s5(self):
        """AST 去 docstring/类型注解归一化过滤伪实质 hunk，breaking:false 端口免报波及且仅含工程反例时零打扰直通 S5 并无 rulings 折叠。"""
        # ① AST 去 docstring 与类型注解归一化哈希
        norm_base = """\"\"\"模块旧说明。\"\"\"

COUNT: int = 1
EMPTY_SLOT: int


def compute(x: int) -> int:
    \"\"\"函数旧说明。\"\"\"
    val: int = x + COUNT
    return val
"""
        norm_meta_changed = """\"\"\"模块新说明（仅改文档）。\"\"\"

COUNT: float = 1
EMPTY_SLOT: str


def compute(x: float) -> object:
    \"\"\"函数新说明（仅改文档与注解）。\"\"\"
    val: object = x + COUNT
    return val
"""
        norm_logic_changed = """\"\"\"模块新说明（仅改文档）。\"\"\"

COUNT: float = 1
EMPTY_SLOT: str


def compute(x: float) -> object:
    \"\"\"函数新说明（仅改文档与注解）。\"\"\"
    val: object = x + COUNT + 1
    return val
"""
        base_hash = ephemeral_engine._normalized_code_sha256(norm_base.encode("utf-8"), "src/sample.py")
        meta_hash = ephemeral_engine._normalized_code_sha256(norm_meta_changed.encode("utf-8"), "src/sample.py")
        logic_hash = ephemeral_engine._normalized_code_sha256(norm_logic_changed.encode("utf-8"), "src/sample.py")
        self.assertEqual(base_hash, meta_hash, "仅修改 docstring/参数与返回类型注解/AnnAssign 标注时归一化哈希须不变")
        self.assertNotEqual(base_hash, logic_hash, "修改真实可执行表达式时归一化哈希须改变")

        # git diff --unified=0 逐 hunk AST 回退：仅改 docstring / 类型注解标为 substantive=False，真实逻辑 hunk 仍为 True
        _env, base_commit = self._seed_base_repo(include_app=False, include_legacy_test=False)
        billing_path = self.repo / "src" / "billing.py"
        billing_path.write_text(
            """import os


def _base_fee(amount: int) -> int:
    \"\"\"计算标准基础手续费。\"\"\"
    return max(0, amount // 10)


def charge(amount: float, tier: str = "standard") -> object:
    fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}


def _substantive_check(v):
    return v + 1
""",
            encoding="utf-8",
        )
        hunks_by_file, _new_files = ephemeral_engine._parse_unified0_diff(self.repo, base_commit)
        billing_hunks = hunks_by_file.get("src/billing.py", [])
        self.assertEqual(len(billing_hunks), 3, f"预期 3 个独立 hunk，实际={billing_hunks}")
        doc_hunk = next(h for h in billing_hunks if any("计算标准基础手续费" in ln for ln in h["added_lines"]))
        ann_hunk = next(h for h in billing_hunks if any("-> object:" in ln for ln in h["added_lines"]))
        real_hunk = next(h for h in billing_hunks if any("_substantive_check" in ln for ln in h["added_lines"]))
        self.assertFalse(doc_hunk["substantive"], f"仅新增函数 docstring 的 hunk 须为 substantive=False: {doc_hunk}")
        self.assertFalse(ann_hunk["substantive"], f"仅修改类型注解的 hunk 须为 substantive=False: {ann_hunk}")
        self.assertTrue(real_hunk["substantive"], f"新增可执行函数的 hunk 须为 substantive=True: {real_hunk}")
        billing_path.write_text(BILLING_S0, encoding="utf-8")

        # ② breaking: false 公开端口免报 UNDECLARED_BLAST，仅产出 engineering 反例时直通 S5 且无 rulings.json 直接 fold
        change = "zero-human-direct-s5"
        plan = _make_v3_plan(change, include_ledger_leaf=False, include_audit_keep=True)
        billing_mod = next(m for m in plan["architecture"]["modules"] if m["id"] == "billing")
        charge_port = next(p for p in billing_mod["ports"] if "charge" in p.get("symbols", []))
        self.assertIs(charge_port.get("breaking"), False)
        self.assertNotEqual(charge_port.get("op"), "remove")

        cdir, eph_root, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]

        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script('["src.ledger:record_payment"]'),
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

        p_rc, p_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(p_rc, 0, f"probe 应通过: {p_lines}")

        sha = plan_ir.semantic_hash(plan)
        ack = plan_ir.review_ack_digest(plan)
        s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(self.repo))
        self.assertEqual(s_rc, 0, f"sign_v3 应通过: {s_lines}")

        billing_path.write_text(
            """import os


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def _unused_helper(x: int) -> int:
    return x + 1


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

        _write_exec(
            harness / "blind_pbt.py",
            """import importlib.util, json, os, sys

def _load(root, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

b_mod = _load(sys.argv[sys.argv.index("--base") + 1], "zh_base_billing")
c_mod = _load(sys.argv[sys.argv.index("--cand") + 1], "zh_cand_billing")
findings = []
if b_mod.charge(100, tier="standard") != c_mod.charge(100, tier="standard"):
    findings.append({"file": "src/billing.py", "line": 12, "summary": "standard fee drift"})
print(json.dumps({"executed_cases": 1, "findings": findings}, ensure_ascii=False))
""",
        )
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertEqual(sy_rc, 0, f"cmd_synth 应成功: {sy_lines}")
        ce_data = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        self.assertEqual(ce_data["hard_blocks"], [])
        ces = ce_data["counterexamples"]
        self.assertTrue(ces, "植入未调用辅助函数后应至少产出 1 条 engineering 反例")
        self.assertEqual(
            [c for c in ces if c.get("kind") == "UNDECLARED_BLAST"],
            [],
            f"breaking: false 公开端口正常调用不应误报 UNDECLARED_BLAST: {ces}",
        )
        self.assertTrue(
            all(c.get("escalation") == "engineering" for c in ces),
            f"所有产出的反例均应为 escalation=engineering: {ces}",
        )
        self.assertTrue(
            any(c.get("kind") == "ORPHAN_SYMBOL" for c in ces),
            f"未调用辅助函数 _unused_helper 应产出 ORPHAN_SYMBOL: {ces}",
        )

        st_rc, st_lines, step_meta = ephemeral_engine.derive_v3_step_state(cdir, repo_root=self.repo)
        self.assertEqual(st_rc, 0, f"derive_v3_step_state 应成功: {st_lines}")
        self.assertEqual(step_meta["state"], "S5_READY_TO_FOLD")
        self.assertEqual(step_meta["substate"], "READY")
        self.assertTrue(step_meta["laws_ready"])
        self.assertGreaterEqual(step_meta["auto_closed_engineering_count"], 1)
        self.assertEqual(step_meta["auto_closed_engineering_count"], len(ces))

        cmd_rc, cmd_lines, cmd_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(cmd_rc, 0, f"osmp.cmd_step 应成功: {cmd_lines}")
        self.assertIn("S5_READY_TO_FOLD", cmd_out)
        self.assertNotIn("S4_COUNTEREXAMPLE_RULING", cmd_out)
        self.assertIn("LAWS_READY: true", cmd_out)

        self.assertFalse((cdir / ".osmp" / "rulings.json").exists(), "human==0 场景不应创建 rulings.json")
        fold_rc, fold_lines, fold_out = ephemeral_engine.cmd_fold(cdir, repo_root=self.repo)
        self.assertEqual(fold_rc, 0, f"无 rulings.json 时 cmd_fold 应直接成功: {fold_lines}")
        self.assertIn("FOLD_RECEIPT: OK", fold_out)
        self.assertFalse(eph_root.exists(), "fold 后即焚沙箱必须被物理焚毁")
        self.assertFalse(cdir.exists(), "fold 后变更目录必须被物理焚毁")

    def test_breaking_port_blast_auto_closed_forbidden_edge_blocked_and_drift_routes_to_subagent_repair(self):
        """粗粒度 breaking:true 端口既有调用者波及免审直通 S5、禁边触犯硬阻断且真实回归默认打回子代理修代码而不惊动人类。"""
        env, _ = self._seed_base_repo(include_app=True, include_legacy_test=False)
        topo_dir = self.repo / "openspec"
        topo_dir.mkdir(parents=True, exist_ok=True)
        (topo_dir / "topology.json").write_text(
            json.dumps({
                "modules": [
                    {"id": "billing", "path_prefix": "src/billing.py"},
                    {"id": "audit", "path_prefix": "src/audit_consumer.py"},
                ],
                "forbidden_edges": [["billing", "audit"]],
                "laws": [],
            }),
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "openspec/topology.json"], cwd=str(self.repo), env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "seed topology forbidden edge"], cwd=str(self.repo), env=env, check=True)

        # 场景 1：模块端口粗标 breaking: true（如移除了其他私有后门），既有未触碰消费者 src/app.py 调用 charge 编译测试全绿
        plan = _make_v3_plan("zero-human-exec-detail", include_ledger_leaf=False, include_audit_keep=True)
        for mod in plan["architecture"]["modules"]:
            if mod["id"] == "billing":
                for port in mod["ports"]:
                    port["breaking"] = True
        cdir, eph_root, dirs = self._write_plan("zero-human-exec-detail", plan)
        harness = dirs["harness"]

        _write_exec(harness / "probe_slice.py", _make_ast_probe_slice_script('["src.app:checkout"]'))
        _write_exec(
            harness / "probe_trace.py",
            """import json, os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
vals = [charge(a, tier="standard") for a in (10, 50, 100)]
ok_fee = all(v["fee"] == v["amount"] // 10 for v in vals)
print(json.dumps({
    "executed_cases": len(vals),
    "invariants": [{"id": "std_fee_formula", "holds": ok_fee, "file": "src/billing.py", "line": 8, "sample_input": "10..100"}],
}))
""",
        )
        _write_exec(
            harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
fee = charge(100, tier="vip")["fee"]
if fee != 5:
    print(f"SYMPTOM_RED: vip fee={fee}")
    sys.exit(1)
print("SYMPTOM_GREEN")
sys.exit(0)
""",
        )
        self.assertEqual(ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)[0], 0)
        self.assertEqual(
            ephemeral_engine.sign_v3(str(cdir), plan_ir.semantic_hash(plan), plan_ir.review_ack_digest(plan), repo_root=str(self.repo))[0],
            0,
        )

        (self.repo / "src" / "billing.py").write_text(
            """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    fee = (amount // 20) if tier == "vip" else _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )
        wo_id = logical_view.ready_work_orders(plan, proven_set=set())[0]["wo_id"]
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
        d1_rc, d1_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
        self.assertEqual(d1_rc, 0, f"done_v3 失败: {d1_lines}")
        _write_exec(
            harness / "blind_pbt.py",
            """import json
print(json.dumps({"executed_cases": 1, "findings": []}, ensure_ascii=False))
""",
        )
        _write_exec(harness / "diff_mutator.py", _make_diff_mutator_script("real"))

        sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertEqual(sy_rc, 0, f"synth 应通过: {sy_lines}")
        ce_data = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        blasts = [c for c in ce_data["counterexamples"] if c["kind"] == "UNDECLARED_BLAST"]
        self.assertTrue(blasts, "粗标 breaking:true 时既有消费者 src/app.py 应记录入静态波及工程台账")
        self.assertTrue(all(c["escalation"] == "engineering" for c in blasts), f"UNDECLARED_BLAST 必须归为 engineering: {blasts}")

        st_rc, _, st_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(st_rc, 0)
        self.assertIn("STATE: S5_READY_TO_FOLD", st_out)
        self.assertIn("SUBSTATE: READY", st_out)
        self.assertNotIn("HUMAN_RULING_CHECKPOINT", st_out)

        # 场景 2：出现真实契约/不变量回归时默认 escalation=agent_repair，打回 SUBAGENT 自修而非推给人类
        _write_exec(
            harness / "blind_pbt.py",
            """import json
print(json.dumps({
    "executed_cases": 1,
    "findings": [{"file": "src/billing.py", "line": 6, "summary": "vip 边界舍入缺陷"}],
}, ensure_ascii=False))
""",
        )
        sy2_rc, sy2_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertEqual(sy2_rc, 0, sy2_lines)
        ce2 = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        pbt_ces = [c for c in ce2["counterexamples"] if c["kind"] == "STATE_FAULT_SEQ"]
        self.assertEqual(len(pbt_ces), 1)
        self.assertEqual(pbt_ces[0]["escalation"], "agent_repair")

        st2_rc, _, st2_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(st2_rc, 0)
        self.assertIn("NEXT_TASK_TYPE: SUBAGENT_COUNTEREXAMPLE_REPAIR", st2_out)
        self.assertIn("EXECUTOR_ROLE: SUBAGENT", st2_out)
        self.assertIn("SUBSTATE: AGENT_REPAIR_REQUIRED", st2_out)
        self.assertNotIn("HUMAN_RULING_CHECKPOINT", st2_out)
        self.assertNotIn("REVIEW_SERVER_ACTION", st2_out)

        # 场景 3：候选代码新增触犯基线 topology.json 架构 forbidden_edges（billing -> audit）时直接硬阻断打回子代理修代码
        (cdir / ".osmp" / "proven" / f"{wo_id}.json").unlink(missing_ok=True)
        (self.repo / "src" / "billing.py").write_text(
            """from src.audit_consumer import read_audit_mode


def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    _ = read_audit_mode()
    fee = (amount // 20) if tier == "vip" else _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
""",
            encoding="utf-8",
        )
        d3_rc, d3_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
        self.assertEqual(d3_rc, 0, f"场景 3 done_v3 失败: {d3_lines}")
        sy3_rc, sy3_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertNotEqual(sy3_rc, 0, f"触犯架构禁边应硬阻断: {sy3_lines}")
        ce3 = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        self.assertTrue(
            any(hb.get("code") == "CALIBRATION_FAIL:FORBIDDEN_EDGE" for hb in ce3["hard_blocks"]),
            f"应写入 CALIBRATION_FAIL:FORBIDDEN_EDGE 硬阻断: {ce3['hard_blocks']}",
        )

    def test_normalized_code_sha256_preserves_string_whitespace(self):
        """非 Python（及 Python 词法降级）归一化哈希保留字符串内部空白，同时继续归一化注释与外部空白。"""
        h = ephemeral_engine._normalized_code_sha256

        # 字符串内部空白（双引号/单引号/反引号、tab、换行、前导/尾随空白、含注释符号与转义引号）须区分
        diff_cases = [
            ("js_double_spaces", "app.js", b'const s = "a  b";', b'const s = "a b";'),
            ("js_single_spaces", "app.js", b"const s = 'a  b';", b"const s = 'a b';"),
            ("js_tab_vs_space", "app.js", b'const s = "a\tb";', b'const s = "a b";'),
            ("js_only_spaces", "app.js", b'return "  ";', b'return " ";'),
            ("js_outer_trim_vs_inner", "app.js", b'  "  a  "  ', b'" a "'),
            ("js_comment_marker_in_str", "app.js", b'const s = "a //  b";', b'const s = "a // b";'),
            ("js_escaped_quote_in_str", "app.js", b'const s = "a \\"  b\\"";', b'const s = "a \\" b\\"";'),
            ("go_raw_backtick_newline", "main.go", b"s := `line1\n  line2`", b"s := `line1\n line2`"),
            ("ts_backtick_spaces", "a.ts", b"const s = `a  b`;", b"const s = `a b`;"),
            ("sh_double_spaces", "run.sh", b'echo "a  b"', b'echo "a b"'),
            ("sh_single_tab", "run.sh", b"echo 'a\tb'", b"echo 'a b'"),
            ("yaml_double_spaces", "cfg.yaml", b'msg: "a  b"', b'msg: "a b"'),
            ("py_fallback_token_err", "broken.py", b'x = "a  b"\n(', b'x = "a b"\n('),
        ]
        for name, rel_file, a, b in diff_cases:
            with self.subTest(case=name):
                self.assertNotEqual(h(a, rel_file), h(b, rel_file))

        # 注释剥离、外部连续空白折叠、首尾空白裁剪、转义反斜杠闭合引号须保持等价
        same_cases = [
            (
                "js_line_comment_and_outer_ws",
                "app.js",
                b'  const  s = "a  b";  // comment\n\tconst x = 1;  ',
                b'const s = "a  b"; const x = 1;',
            ),
            (
                "js_block_comment_and_outer_ws",
                "app.js",
                b'/* header */\nconst s = "a  b"; /* mid */ const x = 1;',
                b'const s = "a  b"; const x = 1;',
            ),
            (
                "js_escaped_backslash_closes_str",
                "app.js",
                b'const s = "a\\\\"   +   "b  c";',
                b'const s = "a\\\\" + "b  c";',
            ),
            (
                "js_outer_ws_around_str",
                "app.js",
                b'\n  "  a  "  \t',
                b'"  a  "',
            ),
            (
                "js_comments_only",
                "app.js",
                b'  // only comment\n  /* block */  ',
                b'',
            ),
            (
                "ts_backtick_with_comment",
                "a.ts",
                b'const s = `a  b`;  // note\n',
                b'const s = `a  b`;',
            ),
            (
                "sh_hash_comment_and_outer_ws",
                "run.sh",
                b'  echo   "a  b"   # note\n',
                b'echo "a  b"',
            ),
            (
                "yaml_hash_comment_and_outer_ws",
                "cfg.yaml",
                b'msg:   "a  b"   # note\n',
                b'msg: "a  b"',
            ),
            (
                "go_trailing_backslash_in_raw_str",
                "main.go",
                b'p := `C:\\path\\`   +   "a  b" // c\n',
                b'p := `C:\\path\\` + "a  b"',
            ),
        ]
        for name, rel_file, a, b in same_cases:
            with self.subTest(case=name):
                self.assertEqual(h(a, rel_file), h(b, rel_file))

        # 变异预检链路：字符串内部空白变异不再被误判为假变异，纯注释/外部空白补丁仍被判假变异
        orig_js = b'function greet() {\n  return "hello  world";\n}\n'
        orig_norm = h(orig_js, "app.js")
        patch_real_ws = (
            "--- a/app.js\n+++ b/app.js\n@@ -2,1 +2,1 @@\n"
            '-  return "hello  world";\n'
            '+  return "hello world";\n'
        )
        patch_comment_ws = (
            "--- a/app.js\n+++ b/app.js\n@@ -2,1 +2,1 @@\n"
            '-  return "hello  world";\n'
            '+    return "hello  world"; // note\n'
        )
        pre_res = ephemeral_engine._prevalidate_mutants_in_memory_parallel(
            {"app.js": [(0, patch_real_ws, True), (1, patch_comment_ws, True)]},
            {"app.js": (orig_js, orig_norm)},
        )
        self.assertTrue(pre_res[0][0])
        self.assertTrue(pre_res[0][2], "修改字符串内部空白的变异体不得被判定为无语义变化")
        self.assertTrue(pre_res[1][0])
        self.assertFalse(pre_res[1][2], "仅改注释与外部空白的变异体仍须判定为无语义变化")

    def test_go_durabletest_consumer_fallback_and_no_const_sentinel_exemption(self):
        """Go 测试辅助包 durabletest 无同包测试时须发现真实消费测试包（不按名称排除），且不得豁免 const/哨兵。"""
        # 1. Go const 与哨兵 var Err* 均不得被 _compute_go_non_exec_lines 豁免
        go_src = [
            "package durabletest",
            'import "errors"',
            "const MaxRetries = 3",
            'var ErrNotFound = errors.New("not found")',
            "func Compute(x int) int { return x + MaxRetries }",
        ]
        non_exec = ephemeral_engine._compute_go_non_exec_lines(go_src)
        self.assertNotIn(3, non_exec, "Go const 行不得被豁免为非可执行行")
        self.assertNotIn(4, non_exec, "Go 哨兵错误 var Err* 行不得被豁免为非可执行行")

        # 2. _extract_go_imports 忽略注释与代码字符串字面量，仅解析真实 import 块
        imp_src = (
            "//go:build !ignore\n"
            "package fake\n"
            "/*\n"
            'import "example.com/demo/durabletest"\n'
            "*/\n"
            'import (\n'
            '\t"fmt"\n'
            ')\n'
            'const note = "example.com/demo/durabletest"\n'
            'func Use() string { return fmt.Sprint(note) }\n'
        )
        self.assertEqual(ephemeral_engine._extract_go_imports(imp_src), ["fmt"])
        self.assertFalse(ephemeral_engine._go_file_is_build_ignored(imp_src))
        self.assertTrue(ephemeral_engine._go_file_is_build_ignored("//go:build ignore\npackage x\n"))
        self.assertTrue(ephemeral_engine._go_file_is_build_ignored("// +build ignore\npackage x\n"))
        self.assertFalse(ephemeral_engine._go_file_is_build_ignored("// +build !ignore\npackage x\n"))

        # 3. 构造含 durabletest、多跳传递、外部测试包、假引用、ignore、helper-only、坏包与嵌套子模块的真实 Go 仓
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            eph_override = root / "eph"
            (repo / "durabletest").mkdir(parents=True)
            (repo / "pkg" / "consumer").mkdir(parents=True)
            (repo / "pkg" / "broken").mkdir(parents=True)
            (repo / "pkg" / "mid").mkdir(parents=True)
            (repo / "pkg" / "app").mkdir(parents=True)
            (repo / "pkg" / "fake").mkdir(parents=True)
            (repo / "pkg" / "ignored").mkdir(parents=True)
            (repo / "pkg" / "helperonly").mkdir(parents=True)
            (repo / "submod" / "pkg" / "sub").mkdir(parents=True)

            env = _init_git_repo(repo)
            (repo / "go.mod").write_text('module "example.com/demo" // root module\n\ngo 1.21\n', encoding="utf-8")
            (repo / "durabletest" / "helper.go").write_text(
                "package durabletest\n\nfunc Double(x int) int {\n\treturn x * 2\n}\n",
                encoding="utf-8",
            )
            # 外部测试包 consumer_test 直接消费 durabletest
            (repo / "pkg" / "consumer" / "consumer_test.go").write_text(
                'package consumer_test\n\n'
                'import (\n\t"testing"\n\t"example.com/demo/durabletest"\n)\n\n'
                'func TestDouble(t *testing.T) {\n'
                '\tif got := durabletest.Double(3); got != 6 {\n'
                '\t\tt.Fatalf("want 6 got %d", got)\n'
                '\t}\n'
                '}\n',
                encoding="utf-8",
            )
            # 另一直接消费包故意红（用于验证多包预检失败后逐包回退保留绿包）
            (repo / "pkg" / "broken" / "broken_test.go").write_text(
                'package broken_test\n\n'
                'import (\n\t"testing"\n\t"example.com/demo/durabletest"\n)\n\n'
                'func TestBroken(t *testing.T) {\n'
                '\t_ = durabletest.Double(1)\n'
                '\tt.Fatal("env failure")\n'
                '}\n',
                encoding="utf-8",
            )
            # 仅注释/字符串提及 durabletest 的假消费者
            (repo / "pkg" / "fake" / "fake_test.go").write_text(
                'package fake_test\n\nimport "testing"\n\n'
                'func TestFake(t *testing.T) {\n'
                '\t// import "example.com/demo/durabletest"\n'
                '\t_ = "example.com/demo/durabletest"\n'
                '}\n',
                encoding="utf-8",
            )
            # //go:build ignore 文件不得被选中
            (repo / "pkg" / "ignored" / "ig_test.go").write_text(
                '//go:build ignore\n\npackage ignored_test\n\n'
                'import (\n\t"testing"\n\t"example.com/demo/durabletest"\n)\n\n'
                'func TestIgnored(t *testing.T) { _ = durabletest.Double(1) }\n',
                encoding="utf-8",
            )
            # 仅含 helper 函数、无 Test/Fuzz/Example 的 *_test.go 不得被选中
            (repo / "pkg" / "helperonly" / "h_test.go").write_text(
                'package helperonly_test\n\n'
                'import "example.com/demo/durabletest"\n\n'
                'func Helper() int { return durabletest.Double(1) }\n',
                encoding="utf-8",
            )
            # 独立子模块嵌套 go.mod 不得被父模块误扫
            (repo / "submod" / "go.mod").write_text("module example.com/sub\n\ngo 1.21\n", encoding="utf-8")
            (repo / "submod" / "pkg" / "sub" / "sub_test.go").write_text(
                'package sub_test\n\nimport (\n\t"testing"\n\t"example.com/demo/durabletest"\n)\n\n'
                'func TestSub(t *testing.T) { _ = durabletest.Double(1) }\n',
                encoding="utf-8",
            )

            # 无同包测试 -> 仅命中真实直接消费测试包 pkg/broken 和 pkg/consumer
            fb = ephemeral_engine._discover_fallback_pkg_test_for_file(repo, "durabletest/helper.go")
            self.assertIsNotNone(fb, "durabletest 无同包测试时不得返回 None")
            self.assertEqual(fb[0], "fallback_pkg:go:.:./pkg/broken,./pkg/consumer")
            self.assertEqual(fb[1], ["go", "test", "-count=1", "./pkg/broken", "./pkg/consumer"])
            self.assertEqual(fb[2], ".")

            # 同包只有无 Test* 的 helper_test.go 时，仍应回退到真实消费测试包
            (repo / "durabletest" / "helper_test.go").write_text(
                "package durabletest\n\nfunc makeVal() int { return 3 }\n", encoding="utf-8"
            )
            fb_helper_only = ephemeral_engine._discover_fallback_pkg_test_for_file(repo, "durabletest/helper.go")
            self.assertIsNotNone(fb_helper_only)
            self.assertEqual(fb_helper_only[1], ["go", "test", "-count=1", "./pkg/broken", "./pkg/consumer"])
            (repo / "durabletest" / "helper_test.go").unlink()

            # 无直接消费测试包时，应通过 prod import 链找到多跳传递消费测试包
            (repo / "pkg" / "trans").mkdir(parents=True)
            (repo / "pkg" / "trans" / "t.go").write_text(
                "package trans\n\nfunc Val() int { return 1 }\n", encoding="utf-8"
            )
            (repo / "pkg" / "mid" / "mid.go").write_text(
                'package mid\n\nimport "example.com/demo/pkg/trans"\n\nfunc Wrap() int { return trans.Val() }\n',
                encoding="utf-8",
            )
            (repo / "pkg" / "app" / "app_test.go").write_text(
                'package app_test\n\nimport (\n\t"testing"\n\t"example.com/demo/pkg/mid"\n)\n\n'
                'func TestApp(t *testing.T) { if mid.Wrap() != 1 { t.Fatal("bad") } }\n',
                encoding="utf-8",
            )
            fb_trans = ephemeral_engine._discover_fallback_pkg_test_for_file(repo, "pkg/trans/t.go")
            self.assertIsNotNone(fb_trans)
            self.assertEqual(fb_trans[0], "fallback_pkg:go:.:./pkg/app")
            self.assertEqual(fb_trans[1], ["go", "test", "-count=1", "./pkg/app"])

            # 无真实消费包且无同包测试 -> 返回 None
            (repo / "pkg" / "orphan").mkdir(parents=True)
            (repo / "pkg" / "orphan" / "o.go").write_text("package orphan\n\nfunc Id(x int) int { return x }\n", encoding="utf-8")
            self.assertIsNone(ephemeral_engine._discover_fallback_pkg_test_for_file(repo, "pkg/orphan/o.go"))

            # go test [no test files] 识别
            self.assertTrue(
                ephemeral_engine._is_go_no_test_files_only(
                    ["go", "test", "-count=1", "./pkg/helperonly"],
                    "?   \texample.com/demo/pkg/helperonly\t[no test files]\n",
                )
            )
            self.assertFalse(
                ephemeral_engine._is_go_no_test_files_only(
                    ["go", "test", "-count=1", "./pkg/helperonly", "./pkg/consumer"],
                    "?   \texample.com/demo/pkg/helperonly\t[no test files]\nok  \texample.com/demo/pkg/consumer\t0.01s\n",
                )
            )

            if not shutil.which("go"):
                return

            # 端到端 cmd_synth 实测：缺失 wo_*_verify 的 durabletest/helper.go 经多包失败回退选中 ./pkg/consumer 并真实击杀变异体
            _commit_all(repo, env, "base")
            cdir = repo / "openspec" / "changes" / "go-dt-fb"
            cdir.mkdir(parents=True)
            plan = _make_v3_plan("go-dt-fb")
            plan["f_gates"] = {"allowed_roots": ["durabletest", "pkg"]}
            plan["domains"] = [
                {
                    "id": "01-durabletest",
                    "milestone": "durabletest helper update",
                    "responsibility": "调整 durabletest.Double",
                    "depends_on": [],
                    "interface": "durabletest.Double",
                    "forbidden": "禁止在候选树写测试",
                    "capability": "durabletest",
                    "design_notes": "单叶改动 durabletest/helper.go",
                    "leaves": [{
                        "id": "01.1",
                        "goal": "更新 durabletest/helper.go 中 Double 返回值",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["durabletest/helper.go"],
                        "weight": 1.0,
                        "verify": "python3 harness/wo_WO-01-durabletest_01_1_verify.py test_pos test_neg",
                        "anchors": {
                            "pos": ["test_pos"],
                            "neg": ["test_neg"],
                            "consumer": "durabletest/helper.go#Double",
                        },
                    }],
                }
            ]
            plan["architecture"]["modules"] = [{
                "id": "durabletest",
                "path_prefix": "durabletest/helper.go",
                "role": "测试辅助包",
                "op": "modify",
                "leaves": ["01-durabletest#01.1"],
                "ports": [{
                    "name": "double_api",
                    "signature": "Double(x int) int",
                    "symbols": ["Double"],
                    "op": "modify",
                    "breaking": False,
                    "leaves": ["01-durabletest#01.1"],
                }],
            }]
            plan["architecture"]["edges"] = []
            plan["architecture"]["state_ownership"][0]["carrier"] = "durabletest/helper.go#Double"
            plan["architecture"]["state_ownership"][0]["owner_module"] = "durabletest"
            plan["architecture"]["state_ownership"][0]["leaves"] = ["01-durabletest#01.1"]
            plan["adrs"][0]["leaves"] = ["01-durabletest#01.1"]
            plan["core_logic"]["sequences"][0]["leaves"] = ["01-durabletest#01.1"]
            plan["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = ["01-durabletest#01.1"]
            for c_item in plan.get("contracts") or []:
                c_item["leaf"] = "01-durabletest#01.1"
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            saved_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            saved_fb = os.environ.get("OSMP_SYNTH_FALLBACK_PKG_TEST")
            try:
                os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
                os.environ["OSMP_SYNTH_FALLBACK_PKG_TEST"] = "1"
                eph_root = ephemeral_engine.ephemeral_root_of(repo, "go-dt-fb")
                harness = eph_root / "harness"
                harness.mkdir(parents=True, exist_ok=True)
                _write_exec(
                    harness / "probe_slice.py",
                    '#!/usr/bin/env python3\nimport json\n'
                    'print(json.dumps({"symbols": [{"id": "durabletest/helper.go:Double", "file": "durabletest/helper.go", '
                    '"start_line": 3, "end_line": 5, "exported": True}], "call_edges": [], "state_rw": [], '
                    '"entry_roots": ["durabletest/helper.go:Double"]}))\n',
                )
                _write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\n'
                    'print(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 6, '
                    '"file": "durabletest/helper.go", "line": 4}]}))\n',
                )
                _write_exec(
                    harness / "symptom_witness.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n'
                    'repo = Path(sys.argv[sys.argv.index("--repo") + 1])\n'
                    'assert "x + x" in (repo / "durabletest/helper.go").read_text(encoding="utf-8")\nprint("SYM_OK")\n',
                )
                rc_pr, lines_pr, out_pr = ephemeral_engine.cmd_probe(cdir, repo_root=repo)
                self.assertEqual(rc_pr, 0, f"{lines_pr}\n{out_pr}")
                norm = plan_ir.normalize_plan(plan)
                rc_sg, lines_sg = ephemeral_engine.sign_v3(
                    cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo
                )
                self.assertEqual(rc_sg, 0, f"{lines_sg}")

                # 仅修改生产辅助包 durabletest（不动消费测试包），消费包对 Double(3)==6 保持绿，但对变异体返回 7 必红
                (repo / "durabletest" / "helper.go").write_text(
                    "package durabletest\n\nfunc Double(x int) int {\n\treturn x + x\n}\n",
                    encoding="utf-8",
                )
                _write_exec(
                    harness / "blind_pbt.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "findings": []}))\n',
                )
                _write_exec(
                    harness / "diff_mutator.py",
                    '#!/usr/bin/env python3\nimport json, sys\nfrom pathlib import Path\n'
                    'out = Path(sys.argv[sys.argv.index("--out") + 1])\n'
                    'out.mkdir(parents=True, exist_ok=True)\n'
                    '(out / "m1.patch").write_text("--- a/durabletest/helper.go\\n+++ b/durabletest/helper.go\\n'
                    '@@ -4,1 +4,1 @@\\n-\\treturn x + x\\n+\\treturn x + x + 1\\n", encoding="utf-8")\n'
                    '(out / "manifest.json").write_text(json.dumps({"mutants": [{"id": "m1", '
                    '"file": "durabletest/helper.go", "line": 4, "patch": "m1.patch"}]}), encoding="utf-8")\n',
                )
                proven_dir = cdir / ".osmp" / "proven"
                proven_dir.mkdir(parents=True, exist_ok=True)
                (proven_dir / "WO-01-durabletest_01_1.json").write_text(
                    json.dumps({
                        "wo_id": "WO-01-durabletest_01_1",
                        "leaves": ["01-durabletest#01.1"],
                        "touches": ["durabletest/helper.go"],
                    }),
                    encoding="utf-8",
                )
                rc_sy, lines_sy, out_sy = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc_sy, 0, f"{lines_sy}\n{out_sy}")
                ce = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce["calibration"]["fallback_pkg_tests"], ["fallback_pkg:go:.:./pkg/consumer"])
                self.assertEqual(ce["calibration"]["mutants_killed"], 1)
                self.assertEqual(ce["calibration"]["mutants_survived"], 0)
            finally:
                if saved_eph is None:
                    os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
                else:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = saved_eph
                if saved_fb is None:
                    os.environ.pop("OSMP_SYNTH_FALLBACK_PKG_TEST", None)
                else:
                    os.environ["OSMP_SYNTH_FALLBACK_PKG_TEST"] = saved_fb

    def test_mutant_signal_ranking_equivalence_risk_and_surviving_advice_e2e(self):
        """验证低价值变异排序、等价风险识别（不豁免常量/哨兵）与补测建议完整接入 cmd_synth 结果。"""
        assess = ephemeral_engine._assess_mutant_signal_and_equivalence
        cases = [
            # (name, rel_file, patch, exp_prio, exp_risk, exp_cat)
            ("ctrl_cmp", "a.go", "-if count > 0 {\n+if count >= 0 {\n", 0, "none", "condition_boundary"),
            ("ctrl_plus_log", "a.go", '-if flag { log.Printf("a") }\n+if !flag { log.Printf("a") }\n', 0, "none", "boolean_logic"),
            ("off_by_one", "a.go", "-return x + 1\n+return x + 0\n", 0, "none", "return_or_error_path"),
            ("fmt_wrap_change", "a.go", '-return fmt.Errorf("wrap %w", err)\n+return fmt.Errorf("wrap %v", err)\n', 0, "none", "return_or_error_path"),
            ("const_change", "a.go", "-const MaxRetries = 3\n+const MaxRetries = 4\n", 1, "none", "constant_or_sentinel"),
            ("err_text_only", "a.go", '-var ErrNotFound = errors.New("not found")\n+var ErrNotFound = errors.New("missing")\n', 1, "medium", "error_message"),
            ("int_shift", "a.go", "-if count > 0 {\n+if count >= 1 {\n", 1, "medium", "condition_boundary"),
            ("len_zero_cmp", "a.go", "-if len(xs) == 0 {\n+if len(xs) <= 0 {\n", 1, "medium", "condition_boundary"),
            ("plain_x_zero_cmp", "a.go", "-if x == 0 {\n+if x <= 0 {\n", 0, "none", "condition_boundary"),
            ("arith_id_zero", "a.go", "-y := x + 0\n+y := x - 0\n", 2, "high", "arithmetic_identity"),
            ("arith_id_one", "a.go", "-y := x * 1\n+y := x / 1\n", 2, "high", "arithmetic_identity"),
            ("cmp_commute", "a.go", "-if a == b {\n+if b == a {\n", 2, "high", "comparison_commute"),
            ("bool_id_true", "a.go", "-if flag == true {\n+if flag {\n", 2, "high", "boolean_identity"),
            ("go_log_text", "a.go", '-fmt.Println("step 1")\n+fmt.Println("step 2")\n', 2, "high", "debug_log_or_help"),
            ("go_log_level", "a.go", '-slog.Info("ok")\n+slog.Debug("ok")\n', 2, "low", "debug_log_or_help"),
            ("rust_help_attr", "main.rs", '-#[arg(help = "old")]\n+#[arg(help = "new")]\n', 2, "high", "debug_log_or_help"),
            ("unary_zero_not_id", "a.go", "-return -0\n+return\n", 0, "none", "arithmetic_operator"),
        ]
        for name, rf, ptxt, exp_prio, exp_risk, exp_cat in cases:
            with self.subTest(case=name):
                res = assess(ptxt, rel_file=rf)
                self.assertEqual(res["signal_priority"], exp_prio, res)
                self.assertEqual(res["equivalence_risk"], exp_risk, res)
                self.assertEqual(res["mutant_category"], exp_cat, res)

        # 去冗余排序：同等 low 优先级下，低等价风险(日志级别)优先于高等价风险(纯文案/恒等)
        req_branches = [{"id": "b1", "file": "a.go", "kind": "if", "start_line": 10, "end_line": 15}]
        mut_hunks = [{"file": "a.go", "cand_start": 10, "cand_end": 15, "substantive": True, "mutatable": True}]
        prune_muts = [
            {"id": "m_id", "file": "a.go", "line": 11, "touched_lines": [11], "patch_text": "-y := x + 0\n+y := x - 0\n"},
            {"id": "m_lvl", "file": "a.go", "line": 12, "touched_lines": [12], "patch_text": '-slog.Info("a")\n+slog.Debug("a")\n'},
        ]
        kept, pruned = ephemeral_engine._prune_redundant_branch_mutants(
            prune_muts, req_branches, mut_hunks, [], {}, {}, max_per_unit=1
        )
        self.assertEqual(pruned, 1)
        self.assertEqual([m["id"] for m in kept], ["m_lvl"])

        # 端到端 cmd_synth：1 个击杀 + 4 个同时存活（高信号控制流 / 常量 / 日志文案 / 代数恒等）
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            eph_override = root / "eph"
            (repo / "src").mkdir(parents=True)
            env = _init_git_repo(repo)
            (repo / "src" / "a.py").write_text(
                "MAX_LIMIT = 9\n\n"
                "def calc(x):\n"
                "    return x\n",
                encoding="utf-8",
            )
            _commit_all(repo, env, "base")

            cdir = repo / "openspec" / "changes" / "surv-rank"
            cdir.mkdir(parents=True)
            plan = _make_v3_plan("surv-rank")
            plan["min_mutation_kill_rate"] = 0.1
            plan["f_gates"] = {"allowed_roots": ["src"]}
            plan["domains"] = [{
                "id": "01-core",
                "milestone": "core",
                "responsibility": "计算逻辑",
                "depends_on": [],
                "interface": "src.a.calc",
                "forbidden": "禁止在候选树写测试",
                "capability": "core",
                "design_notes": "单文件验证排序与补测建议",
                "leaves": [{
                    "id": "01.1",
                    "goal": "更新 src/a.py",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": ["src/a.py"],
                    "weight": 1.0,
                    "verify": "python3 harness/wo_WO-01-core_01_1_verify.py test_pos test_neg",
                    "anchors": {"pos": ["test_pos"], "neg": ["test_neg"], "consumer": "src/a.py#calc"},
                }],
            }]
            plan["architecture"]["modules"] = [{
                "id": "core",
                "path_prefix": "src/a.py",
                "role": "核心计算",
                "op": "modify",
                "leaves": ["01-core#01.1"],
                "ports": [{
                    "name": "calc_api",
                    "signature": "calc(x)",
                    "symbols": ["calc"],
                    "op": "modify",
                    "breaking": False,
                    "leaves": ["01-core#01.1"],
                }],
            }]
            plan["architecture"]["edges"] = []
            plan["architecture"]["state_ownership"][0]["carrier"] = "src/a.py#calc"
            plan["architecture"]["state_ownership"][0]["owner_module"] = "core"
            plan["architecture"]["state_ownership"][0]["leaves"] = ["01-core#01.1"]
            plan["adrs"][0]["leaves"] = ["01-core#01.1"]
            plan["core_logic"]["sequences"][0]["leaves"] = ["01-core#01.1"]
            plan["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = ["01-core#01.1"]
            for c_item in plan.get("contracts") or []:
                c_item["leaf"] = "01-core#01.1"
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            saved_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            try:
                os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
                eph_root = ephemeral_engine.ephemeral_root_of(repo, "surv-rank")
                harness = eph_root / "harness"
                harness.mkdir(parents=True, exist_ok=True)
                _write_exec(
                    harness / "probe_slice.py",
                    '#!/usr/bin/env python3\nimport json\n'
                    'print(json.dumps({"symbols": [{"id": "src/a.py:calc", "file": "src/a.py", '
                    '"start_line": 1, "end_line": 8, "exported": True}], "call_edges": [], "state_rw": [], '
                    '"entry_roots": ["src/a.py:calc"]}))\n',
                )
                _write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\n'
                    'print(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 1, '
                    '"file": "src/a.py", "line": 4}]}))\n',
                )
                _write_exec(
                    harness / "symptom_witness.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n'
                    'repo = Path(sys.argv[sys.argv.index("--repo") + 1])\n'
                    'assert "x + 2" in (repo / "src/a.py").read_text(encoding="utf-8")\nprint("SYM_OK")\n',
                )
                rc_pr, lines_pr, out_pr = ephemeral_engine.cmd_probe(cdir, repo_root=repo)
                self.assertEqual(rc_pr, 0, f"{lines_pr}\n{out_pr}")
                norm = plan_ir.normalize_plan(plan)
                rc_sg, lines_sg = ephemeral_engine.sign_v3(
                    cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo
                )
                self.assertEqual(rc_sg, 0, f"{lines_sg}")

                (repo / "src" / "a.py").write_text(
                    "MAX_LIMIT = 10\n\n"
                    "def calc(x):\n"
                    "    print('stage one')\n"
                    "    base = x + 0\n"
                    "    if x > 999:\n"
                    "        return base + MAX_LIMIT\n"
                    "    return x + 2\n",
                    encoding="utf-8",
                )
                _write_exec(
                    harness / "blind_pbt.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "findings": []}))\n',
                )
                _write_exec(
                    harness / "wo_WO-01-core_01_1_verify.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n'
                    'repo = Path(sys.argv[sys.argv.index("--repo") + 1])\n'
                    'assert "return x + 2" in (repo / "src/a.py").read_text(encoding="utf-8")\nprint("OK")\n',
                )
                _write_exec(
                    harness / "diff_mutator.py",
                    """#!/usr/bin/env python3
import json, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
muts = [
    ("m_log", 4, "--- a/src/a.py\\n+++ b/src/a.py\\n@@ -4,1 +4,1 @@\\n-    print('stage one')\\n+    print('stage two')\\n"),
    ("m_id", 5, "--- a/src/a.py\\n+++ b/src/a.py\\n@@ -5,1 +5,1 @@\\n-    base = x + 0\\n+    base = x - 0\\n"),
    ("m_const", 1, "--- a/src/a.py\\n+++ b/src/a.py\\n@@ -1,1 +1,1 @@\\n-MAX_LIMIT = 10\\n+MAX_LIMIT = 11\\n"),
    ("m_ctrl", 6, "--- a/src/a.py\\n+++ b/src/a.py\\n@@ -6,1 +6,1 @@\\n-    if x > 999:\\n+    if x >= 999:\\n"),
    ("m_kill", 8, "--- a/src/a.py\\n+++ b/src/a.py\\n@@ -8,1 +8,1 @@\\n-    return x + 2\\n+    return x + 3\\n"),
]
manifest = []
for mid, ln, txt in muts:
    (out / f"{mid}.patch").write_text(txt, encoding="utf-8")
    manifest.append({"id": mid, "file": "src/a.py", "line": ln, "patch": f"{mid}.patch"})
(out / "manifest.json").write_text(json.dumps({"mutants": manifest}), encoding="utf-8")
""",
                )
                proven_dir = cdir / ".osmp" / "proven"
                proven_dir.mkdir(parents=True, exist_ok=True)
                (proven_dir / "WO-01-core_01_1.json").write_text(
                    json.dumps({"wo_id": "WO-01-core_01_1", "leaves": ["01-core#01.1"], "touches": ["src/a.py"]}),
                    encoding="utf-8",
                )
                rc_sy, lines_sy, out_sy = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc_sy, 0, f"{lines_sy}\n{out_sy}")
                self.assertIn("SURVIVING_TRIAGE:", out_sy)

                ce = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                cal = ce["calibration"]
                self.assertEqual(cal["mutants_total"], 5)
                self.assertEqual(cal["mutants_killed"], 1)
                self.assertEqual(cal["mutants_survived"], 4)
                surv = [c for c in ce["counterexamples"] if c["kind"] == "SURVIVING_MUTANT"]
                self.assertEqual([c["mutant_id"] for c in surv], ["m_ctrl", "m_const", "m_log", "m_id"])
                for item in surv:
                    for key in (
                        "signal_priority", "signal_tier", "mutant_category",
                        "equivalence_risk", "equivalence_reasons", "test_suggestion",
                    ):
                        self.assertIn(key, item)
                self.assertEqual(surv[0]["signal_tier"], "high")
                self.assertEqual(surv[1]["mutant_category"], "constant_or_sentinel")
                self.assertEqual(surv[1]["equivalence_risk"], "none")
                self.assertIn("不得因常量/哨兵而豁免", surv[1]["test_suggestion"])
                self.assertEqual(surv[2]["mutant_category"], "debug_log_or_help")
                self.assertEqual(surv[2]["equivalence_risk"], "high")
                self.assertEqual(surv[3]["mutant_category"], "arithmetic_identity")
                self.assertEqual(surv[3]["equivalence_risk"], "high")
                self.assertEqual(cal["surviving_signal_counts"], {"high": 1, "medium": 1, "low": 2})
                self.assertEqual(cal["surviving_equivalence_risk_counts"], {"none": 2, "low": 0, "medium": 0, "high": 2})
                self.assertEqual([s["mutant_id"] for s in cal["surviving_test_suggestions"]], ["m_ctrl", "m_const", "m_log", "m_id"])
                self.assertNotIn("细粒度分支或常量微调", surv[1]["default_waive_reason"])
            finally:
                if saved_eph is None:
                    os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
                else:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = saved_eph


class TestV3SiblingWriteRelease(_V3E2EBase):
    def test_ready_siblings_editing_main_tree_concurrently_do_not_deadlock(self):
        self._seed_base_repo()
        change = "sibling-release"
        plan = _make_v3_plan(change, include_ledger_leaf=True, include_audit_keep=True)
        plan["concurrency"] = {"min_batch_weight": 0.1, "min_parallel_floor": 1}
        cdir, _, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]
        _write_exec(harness / "probe_slice.py", _make_ast_probe_slice_script('["src.ledger:record_payment"]'))
        _write_exec(
            harness / "probe_trace.py",
            """import json, os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
v = charge(100, tier="standard")
print(json.dumps({"executed_cases": 1, "invariants": [
    {"id": "std_fee_non_negative", "holds": v["fee"] >= 0, "file": "src/billing.py", "line": 8, "sample_input": "charge(100)"}
]}))
""",
        )
        _write_exec(
            harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.billing import charge
fee = charge(100, tier="vip")["fee"]
print(f"vip fee={fee}")
sys.exit(0 if fee == 5 else 1)
""",
        )
        p_rc, p_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(p_rc, 0, f"probe 应通过: {p_lines}")
        s_rc, s_lines = ephemeral_engine.sign_v3(
            str(cdir), plan_ir.semantic_hash(plan), plan_ir.review_ack_digest(plan), repo_root=str(self.repo)
        )
        self.assertEqual(s_rc, 0, f"sign_v3 应通过: {s_lines}")

        ready = logical_view.ready_work_orders(plan, proven_set=set())
        self.assertEqual(len(ready), 2, f"两叶应为同轮就绪兄弟单: {ready}")
        by_file = {wo["touches"][0]: wo["wo_id"] for wo in ready}

        billing_src = (self.repo / "src" / "billing.py").read_text(encoding="utf-8")
        (self.repo / "src" / "billing.py").write_text(
            billing_src.replace("def charge(amount: int, tier: str = \"standard\") -> dict:\n",
                                "def charge(amount: int, tier: str = \"standard\") -> dict:\n    if tier == \"vip\":\n        return {\"amount\": amount, \"fee\": amount // 20, \"net\": amount - amount // 20, \"tier\": tier}\n"),
            encoding="utf-8",
        )
        (self.repo / "src" / "ledger.py").write_text(
            LEDGER_S0.replace('"channel": "default"', '"channel": "vip_lane" if tier == "vip" else "default"'),
            encoding="utf-8",
        )
        verify_checks = {
            "src/billing.py": "from src.billing import charge\nassert charge(100, tier='vip')['fee'] == 5\n",
            "src/ledger.py": "from src.ledger import record_payment\nassert record_payment(100, tier='vip')['channel'] == 'vip_lane'\n",
        }
        for rel, wo_id in by_file.items():
            _write_exec(
                harness / f"wo_{wo_id}_verify.py",
                "import os, sys\nrepo = os.path.realpath(sys.argv[sys.argv.index('--repo') + 1])\nsys.path.insert(0, repo)\n"
                + verify_checks[rel] + "print('wo verify ok')\n",
            )

        rogue = self.repo / "src" / "app.py"
        rogue_orig = rogue.read_text(encoding="utf-8")
        rogue.write_text(rogue_orig + "\n# rogue\n", encoding="utf-8")
        r_rc, r_lines, _ = ephemeral_engine.done_v3(cdir, by_file["src/billing.py"], repo_root=self.repo)
        self.assertNotEqual(r_rc, 0)
        self.assertTrue(any("src/app.py" in ln and "沙箱写面越界" in ln for ln in r_lines), r_lines)
        self.assertFalse(any("src/ledger.py" in ln and "沙箱写面越界" in ln for ln in r_lines), r_lines)
        rogue.write_text(rogue_orig, encoding="utf-8")

        b_rc, b_lines, _ = ephemeral_engine.done_v3(cdir, by_file["src/billing.py"], repo_root=self.repo)
        self.assertEqual(b_rc, 0, f"兄弟单脏文件应放行: {b_lines}")
        l_rc, l_lines, _ = ephemeral_engine.done_v3(cdir, by_file["src/ledger.py"], repo_root=self.repo)
        self.assertEqual(l_rc, 0, f"后交兄弟单应通过: {l_lines}")

    def test_sync_cand_to_scratch_prunes_deleted_nested_directories(self):
        env, _ = self._seed_base_repo(include_app=True, include_legacy_test=False)
        for rel in (
            "retired/sub_a/dead_one.py",
            "retired/sub_b/deep/dead_two.py",
            "src/keep_dir/old_mod.py",
        ):
            fp = self.repo / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text("X = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add-retired-tree"], cwd=self.repo, env=env, check=True)
        base_head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo, env=env, check=True, capture_output=True, text=True
        ).stdout.strip()

        shutil.rmtree(self.repo / "retired")
        (self.repo / "src" / "keep_dir" / "old_mod.py").unlink()
        (self.repo / "src" / "keep_dir" / "new_mod.py").write_text("Y = 2\n", encoding="utf-8")

        scratch = self.eph_base / "scratch-prune-check"
        ok_sync, err_sync, snap = ephemeral_engine._sync_cand_to_scratch(
            self.repo, scratch, base_head, rel_cdir="openspec/changes/demo"
        )
        self.assertTrue(ok_sync, err_sync)
        self.assertFalse((scratch / "retired").exists(), "已整棵移除的多层退役目录不应在 tree-scratch 残留空壳")
        self.assertTrue((scratch / "src" / "keep_dir" / "new_mod.py").is_file())
        self.assertFalse((scratch / "src" / "keep_dir" / "old_mod.py").exists())

        transient = scratch / "retired" / "sub_a" / "dead_one.py"
        transient.parent.mkdir(parents=True, exist_ok=True)
        transient.write_text("MUT = 1\n", encoding="utf-8")
        ephemeral_engine._restore_scratch_files(scratch, ["retired/sub_a/dead_one.py"], snap, self.repo)
        self.assertFalse((scratch / "retired").exists(), "_restore_scratch_files 还原后亦应清理空目录壳")

    def test_adaptive_worker_controller_resource_scaling_and_no_cap(self):
        # 1) 空闲 24 核宿主机：按 80% 总资源红线与向下取整 2 的次幂计算 (init=8, ceiling=16)，突破旧 6 并发硬顶
        idle_24 = {
            "cpu_count": 24,
            "load_1m": 1.2,
            "load_ratio": 0.05,
            "mem_total_mb": 65536.0,
            "mem_avail_mb": 48000.0,
            "mem_avail_ratio": 0.73,
            "vm_pressure_level": 1,
            "disk_free_mb": 200000.0,
        }
        init_w, ceiling_w = ephemeral_engine._compute_resource_worker_bounds(100, idle_24)
        self.assertEqual(ceiling_w, 16, "24 核按 80% 总资源向下取整 2 的次幂应为 16")
        self.assertEqual(init_w, 8, f"24 核空闲宿主机按纯相对剩余余量向下取整 2 的次幂初始并发应为 8: {init_w}")

        for cores, expected_cap in ((4, 2), (6, 4), (8, 4), (10, 8), (12, 8), (16, 8), (24, 16), (64, 32)):
            _, cap_c = ephemeral_engine._compute_resource_worker_bounds(
                200,
                {
                    "cpu_count": cores,
                    "load_1m": 0.0,
                    "load_ratio": 0.0,
                    "mem_avail_ratio": 0.90,
                    "vm_pressure_level": 1,
                },
            )
            self.assertEqual(cap_c, expected_cap, f"{cores} 核 80% 总资源向下取整 2 的次幂上界不符")

        # 2) 纯相对内存比例尺度不变性：绝不设 2GB 保留上限或 512MB/worker 绝对值假定
        small_4g = {
            "cpu_count": 16,
            "load_1m": 1.6,
            "load_ratio": 0.10,
            "mem_total_mb": 4096.0,
            "mem_avail_mb": 2048.0,
            "mem_avail_ratio": 0.50,
            "vm_pressure_level": 1,
        }
        big_256g = {
            "cpu_count": 16,
            "load_1m": 1.6,
            "load_ratio": 0.10,
            "mem_total_mb": 262144.0,
            "mem_avail_mb": 131072.0,
            "mem_avail_ratio": 0.50,
            "vm_pressure_level": 1,
        }
        self.assertEqual(
            ephemeral_engine._compute_resource_worker_bounds(100, small_4g),
            ephemeral_engine._compute_resource_worker_bounds(100, big_256g),
            "相同资源相对比例下 4GB 与 256GB 宿主机并发建议必须完全一致",
        )
        # 256GB 机器已用 85% 内存（剩余 38.4GB）也必须遵守 80% 相对红线，不能被旧 2GB 上限误判放行
        over_256g = {**big_256g, "mem_avail_mb": 39321.6, "mem_avail_ratio": 0.15}
        over_init, _ = ephemeral_engine._compute_resource_worker_bounds(100, over_256g)
        self.assertEqual(over_init, 1, "内存相对利用率超过 80% 时无论剩余绝对 GB 多大都应从 1 起步")

        # 3) 磁盘预算同样采用 80% 可用空间纯相对比例（移除旧 1024MB 绝对保留），且结果向下取整 2 的次幂
        _, disk_cap_500 = ephemeral_engine._compute_resource_worker_bounds(
            100, {**idle_24, "disk_free_mb": 500.0}, worktree_mb=50.0
        )
        self.assertEqual(disk_cap_500, 8, "500MB 可用盘 × 80% / 50MB + 1 = 9 -> 向下取整 2 的次幂应为 8")
        _, disk_cap_200 = ephemeral_engine._compute_resource_worker_bounds(
            100, {**idle_24, "disk_free_mb": 200.0}, worktree_mb=50.0
        )
        self.assertEqual(disk_cap_200, 4, "200MB 可用盘 × 80% / 50MB + 1 = 4 -> 应为 4")

        # 4) 跑满一个窗口且翻倍后预计负载不超 80%，应翻倍扩容 (8 -> 16)
        state_box = {"res": dict(idle_24)}
        ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=100,
            pinned_workers=None,
            resource_sampler=lambda: state_box["res"],
            now=0.0,
        )
        self.assertEqual(ctrl.current_workers, 8)
        self.assertEqual(ctrl.max_pool_workers(), 16)
        t_cur = 1.0
        reason = None
        for _ in range(init_w):
            t_cur += 0.2
            _, reason = ctrl.record_completion(0.5, remaining=80, now=t_cur)
        self.assertEqual(reason, "headroom_available")
        self.assertEqual(ctrl.current_workers, 16)
        self.assertEqual(ctrl.peak_workers, 16)

        # 5) 扩容后若负载超 80% 且吞吐显著下滑（争抢抖动），应立即回退至上一 2 的次幂档位并挂出 thrash_cap
        before_up = ctrl.current_workers
        state_box["res"] = {**idle_24, "load_1m": 22.0, "load_ratio": 0.92}
        regress_reasons = []
        for _ in range(before_up):
            t_cur += 2.0
            _, r_step = ctrl.record_completion(4.0, remaining=60, now=t_cur)
            if r_step:
                regress_reasons.append(r_step)
                break
        self.assertEqual(regress_reasons, ["throughput_regression"])
        self.assertEqual(ctrl.current_workers, 8)
        self.assertEqual(ctrl.thrash_cap, 8)
        self.assertEqual(ctrl.thrash_backoff_events, 1)

        # 6) macOS vm_pressure=2 但内存相对利用率仍在 80% 以内时，不应被误压至 1，有余量仍按 2 的次幂安全扩容
        warn_mac = {
            "cpu_count": 12,
            "load_1m": 3.0,
            "load_ratio": 0.25,
            "mem_total_mb": 36864.0,
            "mem_avail_mb": 15850.0,
            "mem_avail_ratio": 0.43,
            "vm_pressure_level": 2,
            "disk_free_mb": 100000.0,
        }
        warn_ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=80,
            pinned_workers=None,
            resource_sampler=lambda: warn_mac,
            now=0.0,
        )
        self.assertEqual(warn_ctrl.current_workers, 2)
        t_w = 0.0
        for _ in range(warn_ctrl.current_workers):
            t_w += 0.5
            warn_ctrl.record_completion(0.5, remaining=40, now=t_w)
        self.assertEqual(warn_ctrl.current_workers, 4, "vm_pressure=2 且总资源仍低于 80% 时应正常按 2 的次幂伸缩")

        # 7) 任一维度超过 80% 总资源红线（CPU 或内存）按 2 的次幂减半降档；紧急内存压力 (vm_pressure=4) 直降至 1
        stress_box = {"res": {**idle_24, "cpu_count": 12, "load_1m": 10.2, "load_ratio": 0.85}}
        stress_ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=80,
            pinned_workers=None,
            resource_sampler=lambda: {**idle_24, "cpu_count": 12, "load_1m": 0.6, "load_ratio": 0.05},
            now=0.0,
        )
        self.assertEqual(stress_ctrl.current_workers, 4)
        stress_ctrl.resource_sampler = lambda: stress_box["res"]
        t_s = 0.0
        for _ in range(4):
            t_s += 0.5
            _, reason = stress_ctrl.record_completion(1.0, remaining=60, now=t_s)
        self.assertEqual(reason, "resource_pressure")
        self.assertEqual(stress_ctrl.current_workers, 2, "超 80% CPU 红线应减半降档 (4 -> 2)")

        # 超 80% 内存红线（即使剩余绝对内存很大）同样按 2 的次幂减半降档
        mem_box = {"res": {**big_256g, "mem_avail_mb": 47185.9, "mem_avail_ratio": 0.18}}
        mem_ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=80,
            pinned_workers=None,
            resource_sampler=lambda: big_256g,
            now=0.0,
        )
        self.assertEqual(mem_ctrl.current_workers, 4)
        mem_ctrl.resource_sampler = lambda: mem_box["res"]
        t_m = 0.0
        for _ in range(4):
            t_m += 0.5
            _, reason = mem_ctrl.record_completion(0.8, remaining=60, now=t_m)
        self.assertEqual(reason, "resource_pressure")
        self.assertEqual(mem_ctrl.current_workers, 2, "256GB 宿主机内存占用 82% 超红线应减半降档 (4 -> 2)")

        stress_box["res"] = {
            **idle_24,
            "cpu_count": 12,
            "load_1m": 2.4,
            "load_ratio": 0.20,
            "mem_avail_mb": 1200.0,
            "mem_avail_ratio": 0.05,
            "vm_pressure_level": 4,
        }
        for _ in range(2):
            t_s += 0.5
            _, reason = stress_ctrl.record_completion(1.0, remaining=50, now=t_s)
        self.assertEqual(reason, "mem_critical")
        self.assertEqual(stress_ctrl.current_workers, 1)

        # 8) 翻倍会突破 80% CPU 红线时应保持当前档位不振荡
        hold_res = {
            "cpu_count": 12,
            "load_1m": 6.6,
            "load_ratio": 0.55,
            "mem_avail_ratio": 0.70,
            "vm_pressure_level": 1,
        }
        hold_ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=80,
            pinned_workers=None,
            resource_sampler=lambda: {**hold_res, "load_1m": 3.6, "load_ratio": 0.30},
            now=0.0,
        )
        self.assertEqual(hold_ctrl.current_workers, 4)
        hold_ctrl.resource_sampler = lambda: hold_res
        t_h = 0.0
        for _ in range(4):
            t_h += 0.5
            _, r_hold = hold_ctrl.record_completion(0.5, remaining=40, now=t_h)
        self.assertIsNone(r_hold)
        self.assertEqual(hold_ctrl.current_workers, 4, "4->8 预计负载 0.55+4/12=0.88>0.80 时应稳住不盲扩")

        # 9) watchdog 超时估算与动态脚本超时均不设人为硬封顶
        uncapped_ms = ephemeral_engine._recommended_watchdog_timeout_ms(5000.0, safety_factor=1.8, floor_sec=300.0)
        self.assertEqual(uncapped_ms, 9000 * 1000, "watchdog 建议超时不得被 3600s/7200s 人为封顶")
        dyn_to = ephemeral_engine._script_timeout_for("blind_pbt", 30, {"blind_pbt": 25.0}, dynamic=True)
        self.assertEqual(dyn_to, 130, "慢探针在 Step 3d 的动态超时应随 Step 3a 基线放宽，避免 30s 假杀")

    def test_synth_pilot_checkpoint_resume_time_budget_and_cost_ordering(self):
        env, _ = self._seed_base_repo(include_app=False, include_legacy_test=False)
        mod_names = [f"m{i}" for i in range(6)]
        for name in mod_names:
            body_lines = [f"def fn_{j}(x: int) -> int:\n    return x + {j + 1}\n\n" for j in range(5)]
            (self.repo / "src" / f"{name}.py").write_text("".join(body_lines), encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "seed-6-modules"], cwd=self.repo, env=env, check=True)

        change = "pilot-checkpoint-adaptive"
        plan = _make_v3_plan(change, include_ledger_leaf=False, include_audit_keep=False)
        plan["concurrency"] = {"min_batch_weight": 0.1, "min_parallel_floor": 1}
        base_leaf = dict(plan["domains"][0]["leaves"][0])
        leaves = []
        for i in range(6):
            lf = dict(base_leaf)
            lf["id"] = f"01.{i + 1}"
            lf["title"] = f"更新 src/m{i}.py 线性缩放逻辑"
            lf["touches"] = [f"src/m{i}.py"]
            lf["verify"] = f"python3 -c 'import src.m{i}'"
            lf["depends_on"] = []
            leaves.append(lf)
        plan["domains"][0]["leaves"] = leaves
        cdir, eph_root, dirs = self._write_plan(change, plan)
        harness = dirs["harness"]

        entry_roots_list = [f"src.m{i}:fn_{j}" for i in range(6) for j in range(5)]
        _write_exec(
            harness / "probe_slice.py",
            _make_ast_probe_slice_script(json.dumps(entry_roots_list)),
        )
        _write_exec(
            harness / "probe_trace.py",
            """import json
print(json.dumps({"executed_cases": 1, "invariants": [{"id": "inv_ok", "holds": True, "file": "src/m0.py", "line": 1}]}, ensure_ascii=False))
""",
        )
        pr_rc, pr_lines, _ = ephemeral_engine.cmd_probe(cdir, repo_root=self.repo)
        self.assertEqual(pr_rc, 0, pr_lines)

        _write_exec(
            harness / "symptom_witness.py",
            """import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
from src.m0 import fn_0
assert fn_0(5) == 20, f"expected 20 got {fn_0(5)}"
print("symptom ok")
""",
        )
        s_rc, s_lines = ephemeral_engine.sign_v3(
            str(cdir), plan_ir.semantic_hash(plan), plan_ir.review_ack_digest(plan), repo_root=str(self.repo)
        )
        self.assertEqual(s_rc, 0, f"sign_v3 应通过: {s_lines}")

        # 改写 6 个文件 * 5 个独立 hunk = 30 个实质 Diff Hunk（超过默认试跑阈值 24）
        for name in mod_names:
            body_lines = [
                f"def fn_{j}(x: int) -> int:\n    val = x * 2 + {j + 10}\n    return val\n\n"
                for j in range(5)
            ]
            (self.repo / "src" / f"{name}.py").write_text("".join(body_lines), encoding="utf-8")

        st2_rc, _, st2_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(st2_rc, 0, st2_out)
        wo_ids = re.findall(r"^WORK_ORDER:\s+(\S+)", st2_out, flags=re.MULTILINE)
        self.assertEqual(len(wo_ids), 6, st2_out)
        for idx_wo, wo_id in enumerate(wo_ids):
            m_touch = re.search(rf"WORK_ORDER:\s+{re.escape(wo_id)}.*?\n\s+TOUCHES:\s+(\S+)", st2_out, flags=re.DOTALL)
            rel_f = m_touch.group(1).strip()
            mod_stem = Path(rel_f).stem
            _write_exec(
                harness / f"wo_{wo_id}_verify.py",
                f"""import os, sys
repo = os.path.realpath(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, repo)
import src.{mod_stem} as mod
for j in range(5):
    got = getattr(mod, f"fn_{{j}}")(5)
    assert got == 10 + j + 10, f"mismatch fn_{{j}}: {{got}}"
print("verify {mod_stem} ok")
""",
            )
            d_rc, d_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=self.repo)
            self.assertEqual(d_rc, 0, f"done_v3({wo_id}) 失败: {d_lines}")

        _write_exec(
            harness / "blind_pbt.py",
            """import json
print(json.dumps({"executed_cases": 1, "findings": []}, ensure_ascii=False))
""",
        )
        _write_exec(
            harness / "diff_mutator.py",
            """import json, os, re, sys
args = sys.argv[1:]
cand = os.path.realpath(args[args.index("--cand") + 1])
out_dir = os.path.realpath(args[args.index("--out") + 1])
os.makedirs(out_dir, exist_ok=True)
muts = []
seq = 0
for i in range(6):
    rel = f"src/m{i}.py"
    lines = open(os.path.join(cand, rel), encoding="utf-8").read().splitlines()
    for lno, line in enumerate(lines, 1):
        m = re.match(r"^(\\s+val = x \\* )2( \\+ \\d+)$", line)
        if not m:
            continue
        seq += 1
        mid = f"m{seq:03d}"
        mut_line = f"{m.group(1)}3{m.group(2)}"
        patch_name = f"{mid}.patch"
        patch = (
            f"--- a/{rel}\\n"
            f"+++ b/{rel}\\n"
            f"@@ -{lno},1 +{lno},1 @@\\n"
            f"-{line}\\n"
            f"+{mut_line}\\n"
        )
        open(os.path.join(out_dir, patch_name), "w", encoding="utf-8").write(patch)
        muts.append({"id": mid, "file": rel, "line": lno, "patch": patch_name})
open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8").write(
    json.dumps({"mutants": muts}, ensure_ascii=False, indent=2) + "\\n"
)
print(f"generated {len(muts)} mutants")
""",
        )

        # 1) 未校准且规模 > 24：osmp step 必须优先引导 --pilot 小批量试跑
        st3_rc, _, st3_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(st3_rc, 0, st3_out)
        self.assertIn("STATE: S3_BLIND_ADVERSARY_SYNTH", st3_out)
        self.assertIn("SYNTH_CALIBRATION: UNCALIBRATED", st3_out)
        self.assertIn("osmp synth", st3_out)
        self.assertIn("--pilot", st3_out)
        self.assertIn("FULL_SYNTH_CMD:", st3_out)

        # 植入一个模拟上次强杀遗留的孤儿目录，验证启动自动回收
        stale_wt = eph_root / "tree-scratch-99"
        stale_wt.mkdir(parents=True, exist_ok=True)
        (stale_wt / "orphan.txt").write_text("stale", encoding="utf-8")

        # 2) 通过 CLI 运行 --pilot 6：分层试跑 6 个变异体（覆盖 6 个文件），写断点、不落 counterexamples、不触发熔断计数
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli_rc = osmp.main(["synth", str(cdir), "--pilot", "6", "--repo", str(self.repo)])
        pilot_out = buf.getvalue()
        self.assertEqual(cli_rc, 0, pilot_out)
        self.assertIn("SYNTH: PILOT_OK", pilot_out)
        self.assertIn("PILOT_EVALUATED: 6", pilot_out)
        self.assertIn("CHECKPOINT_COMPLETED: 6/30", pilot_out)
        self.assertIn("REMAINING_MUTANTS: 24", pilot_out)
        self.assertIn("ESTIMATED_REMAINING_SEC:", pilot_out)
        self.assertFalse(stale_wt.exists(), "遗留孤儿 tree-scratch-99 必须在 synth 启动时自动清理")
        self.assertFalse((cdir / ".osmp" / "counterexamples.json").is_file(), "试跑完成前不应落盘 counterexamples.json")
        self.assertEqual(ephemeral_engine.consecutive_failures(cdir), (None, 0), "试跑暂停不得累计失败熔断计数")

        ckpt_file = ephemeral_engine._synth_checkpoint_path(eph_root)
        self.assertTrue(ckpt_file.is_file(), "试跑必须持久化 synth_checkpoint.json")
        ckpt_data = json.loads(ckpt_file.read_text(encoding="utf-8"))
        self.assertEqual(len(ckpt_data["results"]), 6)
        previous = ckpt_file.read_bytes()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = osmp.main(["synth", str(cdir), "--screen", "--pilot", "2", "--repo", str(self.repo)])
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("SCREEN_EVALUATED: 2/2", buf.getvalue())
        self.assertNotIn("survived=", buf.getvalue())
        self.assertEqual(previous, ckpt_file.read_bytes())
        self.assertFalse((cdir / ".osmp" / "counterexamples.json").exists())
        opts, watchdog, advice = ephemeral_engine._synth_resume_advice(
            533996, {"evaluated_count": 12, "p90_core_sec": 149}, 152, {"wo_slow": 15.75},
        )
        self.assertEqual(opts, " --time-budget 1800")
        self.assertLess(watchdog, 533996000)
        self.assertIn("wo_slow:15.75s", " ".join(advice))
        sampled_files = {v["file"] for v in ckpt_data["results"].values()}
        self.assertEqual(len(sampled_files), 6, f"6 个试跑样本应分层覆盖全部 6 个文件: {sampled_files}")

        # 3) 试跑后再次 osmp step：应消费实测校准值输出精确 EXEC_HINT 与全量 NEXT（无 --pilot）
        st3b_rc, _, st3b_out = osmp.cmd_step(str(cdir), repo_root=str(self.repo))
        self.assertEqual(st3b_rc, 0, st3b_out)
        self.assertIn("SYNTH_CHECKPOINT: completed=6/30 remaining=24", st3b_out)
        self.assertIn("SYNTH_CALIBRATION: wall_sec_per_mutant=", st3b_out)
        next_lines = [ln for ln in st3b_out.splitlines() if ln.startswith("NEXT:")]
        self.assertTrue(next_lines and "--pilot" not in next_lines[0], st3b_out)

        # 4) --time-budget 极小预算分片续跑：至少推进进度、干净暂停、无熔断计数
        tb_rc, _, tb_out = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo, time_budget_sec=0.0001)
        self.assertEqual(tb_rc, 0, tb_out)
        self.assertIn("SYNTH: CHECKPOINT_PAUSED", tb_out)
        ckpt_after_tb = json.loads(ckpt_file.read_text(encoding="utf-8"))
        self.assertGreater(len(ckpt_after_tb["results"]), 6, "时间片续跑应推进至少 1 个新变异体")
        self.assertLess(len(ckpt_after_tb["results"]), 30, "极小时间预算应在全量前干净暂停")
        self.assertEqual(ephemeral_engine.consecutive_failures(cdir), (None, 0))
        reused_expected = len(ckpt_after_tb["results"])

        # 5) 跑完全量：直接复用全部已有断点结果，完成 30/30 全量击杀并落盘 counterexamples.json
        full_rc, full_lines, full_out = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo)
        self.assertEqual(full_rc, 0, f"全量续跑应成功: {full_lines}\n{full_out}")
        self.assertIn("SYNTH: OK", full_out)
        ce_data = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
        cal = ce_data["calibration"]
        self.assertEqual(cal["mutants_total"], 30)
        self.assertEqual(cal["mutants_killed"], 30)
        self.assertEqual(cal["mutants_survived"], 0)
        self.assertEqual(cal["synth_checkpoint_reused"], reused_expected)
        self.assertEqual(sorted(p.name for p in eph_root.glob("tree-scratch-*")), [])

        # 6) 探针脚本变更后，断点自动失效重算而非命中陈旧缓存
        sym_p = harness / "symptom_witness.py"
        sym_p.write_text(sym_p.read_text(encoding="utf-8") + "# harness changed\n", encoding="utf-8")
        inv_rc, _, inv_out = ephemeral_engine.cmd_synth(cdir, repo_root=self.repo, pilot_count=4)
        self.assertEqual(inv_rc, 0, inv_out)
        self.assertIn("CHECKPOINT_COMPLETED: 4/30", inv_out, "探针脚本哈希变化后旧断点必须失效")

        # 7) 成本升序无损短路：unmatched_fast(0.05s) 应先于重型 symptom_witness(15s) 与 blind_pbt(25s) 击杀
        cost_dir = eph_root / "cost-order-check"
        cost_dir.mkdir(parents=True, exist_ok=True)
        mk_sym = cost_dir / "sym.ran"
        mk_pbt = cost_dir / "pbt.ran"
        s_match = _write_exec(
            cost_dir / "wo_match_verify.py",
            "import os, sys\nrepo = sys.argv[sys.argv.index('--repo') + 1]\nassert os.path.isdir(repo)\nprint('match pass')\n",
        )
        s_unmatched_fast = _write_exec(
            cost_dir / "wo_fast_verify.py",
            "import os, sys\nrepo = sys.argv[sys.argv.index('--repo') + 1]\nassert os.path.isdir(repo)\nprint('killed')\nsys.exit(1)\n",
        )
        s_sym = _write_exec(
            cost_dir / "symptom_witness.py",
            f"import os, sys\nassert os.path.isdir(sys.argv[sys.argv.index('--repo') + 1])\nopen({str(mk_sym)!r}, 'w').write('1')\nprint('sym')\n",
        )
        s_pbt = _write_exec(
            cost_dir / "blind_pbt.py",
            f"import json, os, sys\nassert os.path.isdir(sys.argv[sys.argv.index('--cand') + 1])\nopen({str(mk_pbt)!r}, 'w').write('1')\nprint(json.dumps({{'executed_cases': 1, 'findings': []}}))\n",
        )
        ok_cost, reason_cost = ephemeral_engine._run_mutation_suite_on_scratch(
            self.repo,
            dirs["tree_base"],
            eph_root,
            cost_dir,
            s_sym,
            [s_match, s_unmatched_fast],
            s_pbt,
            0,
            timeout=10,
            matched_scripts=[s_match],
            unmatched_scripts=[s_unmatched_fast],
            script_timings={
                s_match.name: 0.1,
                s_unmatched_fast.name: 0.05,
                s_sym.name: 15.0,
                s_pbt.name: 25.0,
            },
            dynamic_timeout=True,
        )
        self.assertFalse(ok_cost)
        self.assertIn("wo_fast_verify.py", reason_cost)
        self.assertFalse(mk_sym.exists(), "更快的 unmatched verify 击杀后不应再触发慢速 symptom_witness")
        self.assertFalse(mk_pbt.exists(), "更快的 unmatched verify 击杀后不应再触发慢速 blind_pbt")


if __name__ == "__main__":
    unittest.main()
