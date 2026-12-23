from __future__ import annotations

"""CI 守护常驻核心端到端套件与低击杀率变异门禁的零替身端到端验收及降级负例套件。"""

import contextlib
import html as html_lib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ephemeral_engine  # noqa: E402
import logical_view  # noqa: E402
import osmp  # noqa: E402
import plan_ir  # noqa: E402

BILLING_BASE = """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
"""

BILLING_VIP_OK = """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if tier == "vip":
        fee = max(0, amount // 20)
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
"""

BILLING_VIP_REGRESS = """def _base_fee(amount: int) -> int:
    return max(0, amount // 10)


def charge(amount: int, tier: str = "standard") -> dict:
    if tier == "vip":
        fee = 0 if amount >= 200 else max(0, amount // 20)
    else:
        fee = _base_fee(amount)
    return {"amount": amount, "fee": fee, "net": amount - fee, "tier": tier}
"""

LEDGER_BASE = """from src.billing import charge


def record_payment(amount: int, tier: str = "standard") -> dict:
    res = charge(amount, tier=tier)
    return {"status": "ok", "channel": "default", **res}
"""

GOLDEN_BASE = json.dumps(
    [{"amount": 100, "tier": "standard", "expected_fee": 10, "expected_net": 90}],
    ensure_ascii=False,
    indent=2,
) + "\n"

GOLDEN_VIP = json.dumps(
    [
        {"amount": 100, "tier": "standard", "expected_fee": 10, "expected_net": 90},
        {"amount": 100, "tier": "vip", "expected_fee": 5, "expected_net": 95},
        {"amount": 200, "tier": "vip", "expected_fee": 10, "expected_net": 190},
    ],
    ensure_ascii=False,
    indent=2,
) + "\n"

E2E_GOLDEN_PY = """import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from src.ledger import record_payment


def main():
    flag_dir = os.environ.get("OSMP_EPHEMERAL_DIR", "")
    if flag_dir and os.path.isfile(os.path.join(flag_dir, "core_regression_flag")):
        print("core suite regression triggered by external flag", file=sys.stderr)
        sys.exit(1)
    golden_path = os.path.join(ROOT, "golden", "case.json")
    with open(golden_path, encoding="utf-8") as fh:
        cases = json.load(fh)
    for case in cases:
        res = record_payment(case["amount"], tier=case["tier"])
        assert res["fee"] == case["expected_fee"], (
            f"fee mismatch for {case}: got {res['fee']}"
        )
        assert res["net"] == case["expected_net"], (
            f"net mismatch for {case}: got {res['net']}"
        )
    print(f"GOLDEN_OK cases={len(cases)}")


if __name__ == "__main__":
    main()
"""

CI_UNWIRED = """name: ci
jobs:
  check:
    steps:
      - run: echo lint
"""

CI_WIRED = """name: ci
jobs:
  check:
    steps:
      - run: echo lint
      - run: python3 tests/e2e_golden.py
"""

PROBE_SLICE_SCRIPT = """import ast
import json
import os
import sys


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1]


def main():
    repo = os.path.realpath(_arg("--repo"))
    src_dir = os.path.join(repo, "src")
    py_files = []
    for dp, _dn, fns in os.walk(src_dir):
        for fn in sorted(fns):
            if fn.endswith(".py") and fn != "__init__.py":
                py_files.append(os.path.join(dp, fn))
    py_files.sort()

    symbols = []
    sym_by_name = {}
    mod_imports = {}
    parsed_funcs = []

    for fp in py_files:
        rel = os.path.relpath(fp, repo).replace(os.sep, "/")
        mod = rel[:-3].replace("/", ".")
        with open(fp, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=rel)
        imports = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    imports[alias.asname or alias.name] = f"{node.module}:{alias.name}"
        mod_imports[mod] = imports
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                sid = f"{mod}:{node.name}"
                symbols.append({
                    "id": sid,
                    "file": rel,
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                    "exported": not node.name.startswith("_"),
                })
                sym_by_name[(mod, node.name)] = sid
                parsed_funcs.append((mod, sid, node))

    call_edges = []
    seen_edges = set()
    for mod, sid, fn in parsed_funcs:
        imports = mod_imports.get(mod, {})
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                name = sub.func.id
                callee = sym_by_name.get((mod, name)) or imports.get(name)
                if callee and callee != sid and (sid, callee) not in seen_edges:
                    seen_edges.add((sid, callee))
                    call_edges.append([sid, callee])

    entry_roots = [s["id"] for s in symbols if s["id"] == "src.ledger:record_payment"]
    print(json.dumps({
        "symbols": symbols,
        "call_edges": call_edges,
        "state_rw": [],
        "entry_roots": entry_roots,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
"""

PROBE_TRACE_SCRIPT = """import importlib.util
import json
import os
import sys


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1]


def _load(root, name):
    path = os.path.join(root, "src", "billing.py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    repo = os.path.realpath(_arg("--repo"))
    mod = _load(repo, "trace_billing")
    res_100 = mod.charge(100, tier="standard")
    res_200 = mod.charge(200, tier="standard")
    holds = (
        res_100["fee"] == 10
        and res_100["net"] == 90
        and res_200["fee"] == 20
        and res_200["net"] == 180
    )
    print(json.dumps({
        "executed_cases": 2,
        "invariants": [
            {"id": "std_fee_10pct", "holds": holds, "value": res_100["fee"]},
        ],
    }))


if __name__ == "__main__":
    main()
"""

BLIND_PBT_SCRIPT = """import importlib.util
import json
import os
import sys


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1]


def _load(root, name):
    path = os.path.join(root, "src", "billing.py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    b_mod = _load(_arg("--base"), "pbt_base_billing")
    c_mod = _load(_arg("--cand"), "pbt_cand_billing")
    findings = []
    cases = 0
    for amt in (10, 50, 100, 200):
        cases += 1
        if b_mod.charge(amt, tier="standard") != c_mod.charge(amt, tier="standard"):
            findings.append({"file": "src/billing.py", "line": 1, "summary": f"std mismatch {amt}"})
    print(json.dumps({"executed_cases": cases, "findings": findings}))


if __name__ == "__main__":
    main()
"""


def _make_symptom_witness(strict: bool = True) -> str:
    check_expr = (
        'res["fee"] == 5 and res["net"] == 95'
        if strict
        else '0 <= res["fee"] < std["fee"] and res["net"] == 100 - res["fee"]'
    )
    return f"""import importlib.util
import os
import sys


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1]


def _load(root):
    path = os.path.join(root, "src", "billing.py")
    spec = importlib.util.spec_from_file_location("sym_billing", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    mod = _load(os.path.realpath(_arg("--repo")))
    res = mod.charge(100, tier="vip")
    std = mod.charge(100, tier="standard")
    if not ({check_expr}):
        print(f"SYMPTOM_RED vip={{res}} std={{std}}", file=sys.stderr)
        sys.exit(1)
    print(f"SYMPTOM_GREEN vip={{res}}")


if __name__ == "__main__":
    main()
"""


def _make_wo_verify(mode: str = "strict") -> str:
    if mode == "loose":
        body = (
            '    res = mod.charge(100, tier="vip")\n'
            '    assert isinstance(res, dict) and 0 <= res["fee"] < 10 and res["net"] == 100 - res["fee"], res\n'
        )
    elif mode == "strict":
        body = (
            '    res = mod.charge(100, tier="vip")\n'
            '    assert res["fee"] == 5 and res["net"] == 95, res\n'
        )
    else:
        body = (
            '    assert os.path.isdir(repo)\n'
        )
    return f"""import importlib.util
import os
import sys


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1]


def main():
    repo = os.path.realpath(_arg("--repo"))
    spec = importlib.util.spec_from_file_location("wo_billing", os.path.join(repo, "src", "billing.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
{body}    print("WO_VERIFY_OK")


if __name__ == "__main__":
    main()
"""


def _make_diff_mutator(divisor_target: str = "5") -> str:
    return f"""import difflib
import json
import os
import re
import subprocess
import sys

HUNK_RE = re.compile(r"^@@\\s+-\\d+(?:,\\d+)?\\s+\\+(\\d+)(?:,(\\d+))?\\s+@@")


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1]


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
        if m and cur_file and cur_file.endswith(".py") and not cur_file.startswith("tests/"):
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
    if "amount // 20" in line:
        return line.replace("amount // 20", "amount // {divisor_target}", 1)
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


def main():
    cand = os.path.realpath(_arg("--cand"))
    out_dir = os.path.realpath(_arg("--out"))
    os.makedirs(out_dir, exist_ok=True)
    hunks = _parse_hunks(cand)
    mutants = []
    idx = 0
    for h in hunks:
        rel_file = h["file"]
        full = os.path.join(cand, rel_file)
        with open(full, encoding="utf-8") as fh:
            orig_lines = fh.readlines()
        chosen = None
        for ln in range(h["start"], min(h["end"], len(orig_lines)) + 1):
            if "amount // 20" in orig_lines[ln - 1]:
                mut_ln = _mutate_line(orig_lines[ln - 1])
                if mut_ln is not None and mut_ln != orig_lines[ln - 1]:
                    chosen = (ln, mut_ln)
                    break
        if chosen is None:
            for ln in range(h["start"], min(h["end"], len(orig_lines)) + 1):
                mut_ln = _mutate_line(orig_lines[ln - 1])
                if mut_ln is not None and mut_ln != orig_lines[ln - 1]:
                    chosen = (ln, mut_ln)
                    break
        if chosen is None:
            continue
        ln, mut_ln = chosen
        mut_lines = list(orig_lines)
        if not mut_ln.endswith("\\n") and orig_lines[ln - 1].endswith("\\n"):
            mut_ln += "\\n"
        mut_lines[ln - 1] = mut_ln
        diff_text = "".join(
            difflib.unified_diff(orig_lines, mut_lines, fromfile=f"a/{{rel_file}}", tofile=f"b/{{rel_file}}", n=3)
        )
        idx += 1
        mid = f"m{{idx:03d}}"
        pfile = f"{{mid}}.diff"
        with open(os.path.join(out_dir, pfile), "w", encoding="utf-8") as fh:
            fh.write(diff_text)
        mutants.append({{"id": mid, "file": rel_file, "line": ln, "patch": pfile}})
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({{"mutants": mutants}}, fh, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
"""


@contextlib.contextmanager
def _scoped_env(updates: dict[str, str | None]):
    saved = {k: os.environ.get(k) for k in updates}
    try:
        for k, v in updates.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _git_env() -> dict[str, str]:
    return dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")


def _init_git_repo(repo: Path) -> dict[str, str]:
    repo.mkdir(parents=True, exist_ok=True)
    env = _git_env()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "OSMP Tester"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, env=env, check=True)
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


def _seed_repo(repo: Path, *, ci_text: str = CI_WIRED, with_e2e: bool = True, golden_text: str = GOLDEN_BASE) -> dict[str, str]:
    env = _init_git_repo(repo)
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "billing.py").write_text(BILLING_BASE, encoding="utf-8")
    (repo / "src" / "ledger.py").write_text(LEDGER_BASE, encoding="utf-8")
    if golden_text is not None:
        (repo / "golden").mkdir(parents=True, exist_ok=True)
        (repo / "golden" / "case.json").write_text(golden_text, encoding="utf-8")
    if with_e2e:
        (repo / "tests").mkdir(parents=True, exist_ok=True)
        (repo / "tests" / "e2e_golden.py").write_text(E2E_GOLDEN_PY, encoding="utf-8")
    if ci_text is not None:
        wf = repo / ".github" / "workflows" / "ci.yml"
        wf.parent.mkdir(parents=True, exist_ok=True)
        wf.write_text(ci_text, encoding="utf-8")
    _commit_all(repo, env, "base commit")
    return env


def _make_v3_plan(
    change: str,
    *,
    core_suite: dict | None = None,
    extra_domains: list[dict] | None = None,
    extra_leaves_for_all: list[str] | None = None,
) -> dict:
    billing_leaf = "01-billing#01.1"
    all_leaves = [billing_leaf] + list(extra_leaves_for_all or [])
    domains = [
        {
            "id": "01-billing",
            "milestone": "M1: 计费模块支持分级费率",
            "responsibility": "更新计费核心规则支持贵宾折扣",
            "depends_on": [],
            "interface": "src.billing.charge",
            "forbidden": "禁止在生产树写入非核心测试文件",
            "capability": "billing",
            "design_notes": "收敛于计费权威模块",
            "leaves": [
                {
                    "id": "01.1",
                    "goal": "在计费权威模块实现贵宾五折费率",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": ["src/billing.py"],
                    "weight": 1.0,
                }
            ],
        }
    ]
    if extra_domains:
        domains.extend(extra_domains)

    plan_dict: dict = {
        "schema_version": 3,
        "change": change,
        "why": "支持贵宾分级费率并保持核心业务场景持续集成守护",
        "allow_test_touches": False,
        "expected_breaks": [],
        "symptom": {
            "user_quotes": [{"id": "S1", "quote": "贵宾用户结账未享受 5% 费率折扣"}],
            "witness_script": "harness/symptom_witness",
            "anchor_test": {
                "command": "harness/symptom_witness",
                "test_cases": ["symptom_witness"],
                "red_log": "acceptance/red/symptom.log",
            },
            "must_answer_no": {
                "question": "变更折叠后是否会失去核心端到端守护或残留临时脚本？",
                "answer": "不会——临时验证脚本均置于仓外即焚沙箱并在折叠时清理。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "在计费权威模块集中演进分级费率",
                "decision": "收敛贵宾费率分支并保留核心回归验证闭环。",
                "rejected_alternatives": [
                    {
                        "option": "在全局环境变量写入费率状态",
                        "reason": "会隐式污染下游结算调用方。",
                    }
                ],
                "tradeoff": "按单文件分叶并维持核心端到端回归守护。",
                "high_risk": False,
                "leaves": all_leaves,
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": [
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
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "record_payment_api",
                            "signature": "record_payment(amount: int, tier: str = 'standard') -> dict",
                            "symbols": ["record_payment"],
                            "op": "keep",
                            "breaking": False,
                            "leaves": [],
                        }
                    ],
                },
            ],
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
                        {"from": "Caller", "to": "ledger", "action": "发起结算请求"}
                    ],
                    "fork": {
                        "divergence_point": "分级费率判定",
                        "guard_before": "基线仅按标准 10% 费率计算",
                        "branch_before": [
                            {"from": "ledger", "to": "billing", "action": "一律按 10% 计算费用", "note": "无贵宾折扣"}
                        ],
                        "guard_after": "候选按客户等级分派费率",
                        "branch_after": [
                            {"from": "ledger", "to": "billing", "action": "贵宾返回 5% 费率", "note": "分级折扣"}
                        ],
                        "equivalence": "behavioral_change",
                    },
                    "shared_suffix": [
                        {"from": "ledger", "to": "Caller", "action": "返回结算结果"}
                    ],
                    "leaves": all_leaves,
                }
            ],
            "state_machines": [
                {
                    "id": "SM-PAYMENT",
                    "title": "计费结算状态转换",
                    "states": ["PENDING", "SETTLED"],
                    "invariants": ["正金额结算满足费用非负且净额守恒"],
                    "transitions": [
                        {
                            "id": "T-SETTLE",
                            "from_state": "PENDING",
                            "to_state": "SETTLED",
                            "event": "发起结算",
                            "guard": "合法正整数金额",
                            "action": "计算费用与净额并返回结果",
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
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "capability": "billing",
                "domain": "01-billing",
                "title": "贵宾费率折扣正确生效",
                "when": "贵宾等级发起百元结算",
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
        ],
        "domains": domains,
    }
    if core_suite is not None:
        plan_dict["core_suite"] = core_suite
    return plan_ir.normalize_plan(plan_dict)


def _strip_element_blocks(markup: str, tag: str, attr_substr: str = "") -> str:
    """用标签深度栈移除指定元素及其子树。"""
    token_re = re.compile(rf"<(/?){tag}\b([^>]*)>", re.IGNORECASE)
    out_parts: list[str] = []
    pos = 0
    depth = 0
    for m in token_re.finditer(markup):
        is_close = m.group(1) == "/"
        attrs = m.group(2)
        if depth == 0:
            if not is_close and (not attr_substr or attr_substr in attrs):
                out_parts.append(markup[pos : m.start()])
                depth = 1
                pos = m.end()
        else:
            if is_close:
                depth -= 1
                if depth == 0:
                    pos = m.end()
            elif not attrs.rstrip().endswith("/"):
                depth += 1
    if depth == 0:
        out_parts.append(markup[pos:])
    return "".join(out_parts)


def _extract_element_block(markup: str, tag: str, attr_substr: str) -> str:
    token_re = re.compile(rf"<(/?){tag}\b([^>]*)>", re.IGNORECASE)
    start_idx = -1
    depth = 0
    for m in token_re.finditer(markup):
        is_close = m.group(1) == "/"
        attrs = m.group(2)
        if depth == 0:
            if not is_close and attr_substr in attrs:
                start_idx = m.start()
                depth = 1
        else:
            if is_close:
                depth -= 1
                if depth == 0:
                    return markup[start_idx : m.end()]
            elif not attrs.rstrip().endswith("/"):
                depth += 1
    return ""


def _visible_text(fragment: str) -> str:
    cleaned = fragment
    for tag in ("script", "style", "dialog"):
        cleaned = _strip_element_blocks(cleaned, tag)
    cleaned = re.sub(r"<!--[\s\S]*?-->", " ", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", html_lib.unescape(cleaned)).strip()


class TestV3CoreSuiteCiGuard(unittest.TestCase):
    def _write_standard_harness(
        self,
        repo: Path,
        change: str,
        *,
        strict_symptom: bool = True,
        divisor_target: str = "5",
    ) -> Path:
        eph_root = ephemeral_engine.ephemeral_root_of(repo, change)
        dirs = ephemeral_engine.ensure_ephemeral_dirs(eph_root)
        hdir = dirs["harness"]
        _write_exec(hdir / "probe_slice.py", PROBE_SLICE_SCRIPT)
        _write_exec(hdir / "probe_trace.py", PROBE_TRACE_SCRIPT)
        _write_exec(hdir / "symptom_witness.py", _make_symptom_witness(strict=strict_symptom))
        _write_exec(hdir / "blind_pbt.py", BLIND_PBT_SCRIPT)
        _write_exec(hdir / "diff_mutator.py", _make_diff_mutator(divisor_target=divisor_target))
        return hdir

    def _prove_ready_orders(
        self,
        cdir: Path,
        repo: Path,
        plan: dict,
        hdir: Path,
        *,
        billing_verify_mode: str = "strict",
    ) -> list[str]:
        proven_ids: list[str] = []
        while True:
            proven_set = ephemeral_engine.proven_leaves_v3(cdir)
            ready = logical_view.ready_work_orders(plan, proven_set=proven_set)
            if not ready:
                break
            for wo in ready:
                wo_id = wo["wo_id"]
                mode = billing_verify_mode if "01-billing#01.1" in wo["leaves"] else "generic"
                _write_exec(hdir / f"wo_{wo_id}_verify.py", _make_wo_verify(mode=mode))
                rc, lines, _ = ephemeral_engine.done_v3(str(cdir), wo_id, repo_root=str(repo))
                self.assertEqual(rc, 0, f"done_v3({wo_id}) failed: {lines}")
                proven_ids.append(wo_id)
        return proven_ids

    def test_neg_plan_rejects_invalid_or_orphan_core_suite(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "golden").mkdir(parents=True, exist_ok=True)
            (repo / "golden" / "case.json").write_text(GOLDEN_BASE, encoding="utf-8")
            (repo / "src").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "billing.py").write_text(BILLING_BASE, encoding="utf-8")
            (repo / "src" / "ledger.py").write_text(LEDGER_BASE, encoding="utf-8")

            plan = _make_v3_plan("orphan-golden-plan", core_suite=None)
            rc, lines = plan_ir.validate_plan(plan, repo_root=str(repo))
            joined = "\n".join(lines)
            self.assertNotEqual(rc, 0, f"孤儿 golden/ 未声明 core_suite 须被阻断: {joined}")
            self.assertIn("[plan:核心套件契约非法]", joined)

    def test_neg_synth_rejects_unwired_core_suite_ci(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            eph_base = Path(tmp) / "eph"
            change = "unwired-ci-synth"
            _seed_repo(repo, ci_text=CI_UNWIRED, with_e2e=True, golden_text=GOLDEN_BASE)

            cdir = repo / "openspec" / "changes" / change
            cdir.mkdir(parents=True, exist_ok=True)
            ci_domain = {
                "id": "02-ci",
                "milestone": "M2: 接入持续集成工作流",
                "responsibility": "更新持续集成工作流清单",
                "depends_on": [],
                "interface": ".github/workflows/ci.yml",
                "forbidden": "禁止绕开核心套件接线",
                "capability": "ci",
                "design_notes": "单文件更新工作流清单",
                "leaves": [
                    {
                        "id": "02.1",
                        "goal": "声明更新持续集成清单以触发核心套件",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": [".github/workflows/ci.yml"],
                        "weight": 1.0,
                    }
                ],
            }
            core_suite = {
                "op": "add",
                "runner_command": "python3 tests/e2e_golden.py",
                "case_paths": ["golden", "tests/e2e_golden.py"],
                "ci_manifests": [".github/workflows/ci.yml"],
                "leaves": ["02-ci#02.1"],
            }
            plan = _make_v3_plan(
                change,
                core_suite=core_suite,
                extra_domains=[ci_domain],
                extra_leaves_for_all=["02-ci#02.1"],
            )
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            with _scoped_env({
                "OSMP_EPHEMERAL_ROOT": str(eph_base),
                "OSMP_SKIP_AUTO_VIEW_RENDER": "1",
            }):
                v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
                self.assertEqual(v_rc, 0, "\n".join(v_lines))

                hdir = self._write_standard_harness(repo, change)
                p_rc, p_lines, _ = ephemeral_engine.cmd_probe(str(cdir), repo_root=str(repo))
                self.assertEqual(p_rc, 0, "\n".join(p_lines))

                sha = plan_ir.semantic_hash(plan)
                ack = plan_ir.review_ack_digest(plan)
                s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(repo))
                self.assertEqual(s_rc, 0, "\n".join(s_lines))

                (repo / "src" / "billing.py").write_text(BILLING_VIP_OK, encoding="utf-8")
                (repo / ".github" / "workflows" / "ci.yml").write_text(
                    CI_UNWIRED + "      - run: echo check\n", encoding="utf-8",
                )
                self._prove_ready_orders(cdir, repo, plan, hdir, billing_verify_mode="strict")

                sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(str(cdir), repo_root=str(repo))
                joined = "\n".join(sy_lines)
                self.assertNotEqual(sy_rc, 0, f"CI 未接入核心套件命令须被 cmd_synth 阻断: {joined}")
                self.assertIn("[osmp:核心套件未接CI]", joined)

    def test_neg_fold_rejects_failing_core_suite_regression(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            eph_base = Path(tmp) / "eph"
            change = "fold-core-regression"
            _seed_repo(repo, ci_text=CI_WIRED, with_e2e=True, golden_text=GOLDEN_BASE)

            cdir = repo / "openspec" / "changes" / change
            cdir.mkdir(parents=True, exist_ok=True)
            core_suite = {
                "op": "add",
                "runner_command": "python3 tests/e2e_golden.py",
                "case_paths": ["golden", "tests/e2e_golden.py"],
                "ci_manifests": [".github/workflows/ci.yml"],
                "leaves": ["01-billing#01.1"],
            }
            plan = _make_v3_plan(change, core_suite=core_suite)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            with _scoped_env({
                "OSMP_EPHEMERAL_ROOT": str(eph_base),
                "OSMP_SKIP_AUTO_VIEW_RENDER": "1",
            }):
                v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
                self.assertEqual(v_rc, 0, "\n".join(v_lines))

                hdir = self._write_standard_harness(repo, change)
                p_rc, p_lines, _ = ephemeral_engine.cmd_probe(str(cdir), repo_root=str(repo))
                self.assertEqual(p_rc, 0, "\n".join(p_lines))

                sha = plan_ir.semantic_hash(plan)
                ack = plan_ir.review_ack_digest(plan)
                s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(repo))
                self.assertEqual(s_rc, 0, "\n".join(s_lines))

                (repo / "src" / "billing.py").write_text(BILLING_VIP_OK, encoding="utf-8")
                self._prove_ready_orders(cdir, repo, plan, hdir, billing_verify_mode="strict")

                sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(str(cdir), repo_root=str(repo))
                self.assertEqual(sy_rc, 0, "\n".join(sy_lines))
                ce_doc = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce_doc["hard_blocks"], [])
                self.assertEqual(ce_doc["counterexamples"], [])
                self.assertTrue(ce_doc["calibration"].get("core_suite_ok"))

                # 在仓外即焚目录注入外部回归标记，避免改动候选树引发未验证漂移
                eph_root = ephemeral_engine.ephemeral_root_of(repo, change)
                (eph_root / "core_regression_flag").write_text("regress\n", encoding="utf-8")

                f_rc, f_lines, _ = ephemeral_engine.cmd_fold(str(cdir), repo_root=str(repo))
                joined = "\n".join(f_lines)
                self.assertNotEqual(f_rc, 0, f"fold 复跑核心套件失败须被阻断: {joined}")
                self.assertIn("[osmp:核心套件回归未清]", joined)

    def test_e2e_core_suite_ci_wiring_r45_carveout_regression_and_fold_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            eph_base = Path(tmp) / "eph"
            change = "core-suite-e2e-lifecycle"
            _seed_repo(repo, ci_text=CI_UNWIRED, with_e2e=True, golden_text=GOLDEN_BASE)

            cdir = repo / "openspec" / "changes" / change
            cdir.mkdir(parents=True, exist_ok=True)
            core_suite = {
                "op": "add",
                "runner_command": "python3 tests/e2e_golden.py",
                "case_paths": ["golden", "tests/e2e_golden.py"],
                "ci_manifests": [".github/workflows/ci.yml"],
                "leaves": ["02-golden#02.1", "03-e2e#03.1", "04-ci#04.1"],
            }
            extra_domains = [
                {
                    "id": "02-golden",
                    "milestone": "M2: 扩充核心黄金场景",
                    "responsibility": "维护受控黄金场景夹具",
                    "depends_on": [],
                    "interface": "golden/case.json",
                    "forbidden": "禁止写入未受控测试文件",
                    "capability": "golden",
                    "design_notes": "受 core_suite.case_paths 管控",
                    "leaves": [
                        {
                            "id": "02.1",
                            "goal": "新增贵宾百元与两百元核心黄金场景",
                            "symptom_ids": ["S1"],
                            "depends_on": [],
                            "touches": ["golden/case.json"],
                            "weight": 1.0,
                        }
                    ],
                },
                {
                    "id": "03-e2e",
                    "milestone": "M3: 更新常驻核心端到端运行脚本",
                    "responsibility": "维护受控端到端核心验证入口",
                    "depends_on": [],
                    "interface": "tests/e2e_golden.py",
                    "forbidden": "禁止夹带未登记普通单测",
                    "capability": "e2e",
                    "design_notes": "受 core_suite.case_paths 定向放行",
                    "leaves": [
                        {
                            "id": "03.1",
                            "goal": "确认核心端到端脚本断言完整黄金场景",
                            "symptom_ids": ["S1"],
                            "depends_on": [],
                            "touches": ["tests/e2e_golden.py"],
                            "weight": 1.0,
                        }
                    ],
                },
                {
                    "id": "04-ci",
                    "milestone": "M4: 接线持续集成核心套件步骤",
                    "responsibility": "维护持续集成工作流",
                    "depends_on": [],
                    "interface": ".github/workflows/ci.yml",
                    "forbidden": "禁止跳过核心端到端步骤",
                    "capability": "ci",
                    "design_notes": "写入真实运行命令",
                    "leaves": [
                        {
                            "id": "04.1",
                            "goal": "在持续集成清单接入核心端到端运行命令",
                            "symptom_ids": ["S1"],
                            "depends_on": [],
                            "touches": [".github/workflows/ci.yml"],
                            "weight": 1.0,
                        }
                    ],
                },
            ]

            with _scoped_env({
                "OSMP_EPHEMERAL_ROOT": str(eph_base),
                "OSMP_SKIP_AUTO_VIEW_RENDER": "1",
            }):
                # ① R45 定向放行受控核心路径，同时继续拦截未登记普通单测
                bad_domain = {
                    "id": "05-unit",
                    "milestone": "M5: 越权普通单测",
                    "responsibility": "验证 R45 拦截普通单测",
                    "depends_on": [],
                    "interface": "tests/test_random_unit.py",
                    "forbidden": "禁止驻留普通单测",
                    "capability": "unit",
                    "design_notes": "负例探测",
                    "leaves": [
                        {
                            "id": "05.1",
                            "goal": "尝试新增未登记普通单测",
                            "symptom_ids": ["S1"],
                            "depends_on": [],
                            "touches": ["tests/test_random_unit.py"],
                            "weight": 1.0,
                        }
                    ],
                }
                bad_plan = _make_v3_plan(
                    change,
                    core_suite=core_suite,
                    extra_domains=[*extra_domains, bad_domain],
                    extra_leaves_for_all=["02-golden#02.1", "03-e2e#03.1", "04-ci#04.1", "05-unit#05.1"],
                )
                bv_rc, bv_lines = plan_ir.validate_plan(bad_plan, repo_root=str(repo), change_dir=str(cdir))
                bv_joined = "\n".join(bv_lines)
                self.assertNotEqual(bv_rc, 0, f"普通单测须被 R45 拦截: {bv_joined}")
                self.assertIn("[plan:生产树禁驻留测试]", bv_joined)
                self.assertIn("tests/test_random_unit.py", bv_joined)
                self.assertNotIn("golden/case.json", bv_joined)
                self.assertNotIn("tests/e2e_golden.py", bv_joined)

                plan = _make_v3_plan(
                    change,
                    core_suite=core_suite,
                    extra_domains=extra_domains,
                    extra_leaves_for_all=["02-golden#02.1", "03-e2e#03.1", "04-ci#04.1"],
                )
                (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
                v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
                self.assertEqual(v_rc, 0, "\n".join(v_lines))

                hdir = self._write_standard_harness(repo, change)
                p_rc, p_lines, _ = ephemeral_engine.cmd_probe(str(cdir), repo_root=str(repo))
                self.assertEqual(p_rc, 0, "\n".join(p_lines))

                sha = plan_ir.semantic_hash(plan)
                ack = plan_ir.review_ack_digest(plan)
                s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(repo))
                self.assertEqual(s_rc, 0, "\n".join(s_lines))

                # ② 局部快验假绿（仅检 100），但候选树破坏 golden 的 200 场景
                (repo / "src" / "billing.py").write_text(BILLING_VIP_REGRESS, encoding="utf-8")
                (repo / "golden" / "case.json").write_text(GOLDEN_VIP, encoding="utf-8")
                (repo / "tests" / "e2e_golden.py").write_text(
                    E2E_GOLDEN_PY + "# core suite updated\n", encoding="utf-8",
                )
                (repo / ".github" / "workflows" / "ci.yml").write_text(CI_WIRED, encoding="utf-8")

                # 工作树混入普通单测时 done_v3 必须被 R45 拦截
                stray_unit = repo / "tests" / "test_random_unit.py"
                stray_unit.write_text("def test_stray():\n    assert True\n", encoding="utf-8")
                ready_now = logical_view.ready_work_orders(plan, proven_set=set())
                self.assertTrue(ready_now)
                first_wo = ready_now[0]
                _write_exec(
                    hdir / f"wo_{first_wo['wo_id']}_verify.py",
                    _make_wo_verify(mode="strict" if "01-billing#01.1" in first_wo["leaves"] else "generic"),
                )
                stray_rc, stray_lines, _ = ephemeral_engine.done_v3(str(cdir), first_wo["wo_id"], repo_root=str(repo))
                stray_joined = "\n".join(stray_lines)
                self.assertNotEqual(stray_rc, 0, f"done_v3 须拦截普通单测: {stray_joined}")
                self.assertIn("[osmp:候选树驻留测试]", stray_joined)
                self.assertIn("tests/test_random_unit.py", stray_joined)
                stray_unit.unlink()

                proven_wos = self._prove_ready_orders(cdir, repo, plan, hdir, billing_verify_mode="strict")
                self.assertTrue(proven_wos)

                sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(str(cdir), repo_root=str(repo))
                self.assertEqual(sy_rc, 0, "\n".join(sy_lines))
                ce_doc = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                core_ces = [c for c in ce_doc["counterexamples"] if c.get("kind") == "CORE_SUITE_REGRESSION"]
                self.assertEqual(len(core_ces), 1, f"应产出 CORE_SUITE_REGRESSION: {ce_doc}")
                self.assertEqual(core_ces[0]["severity"], "blocking")
                self.assertEqual(core_ces[0]["escalation"], "agent_repair")
                self.assertFalse(ce_doc["calibration"].get("core_suite_ok"))

                st_rc, _st_lines, st_meta = ephemeral_engine.derive_v3_step_state(str(cdir), repo_root=str(repo))
                self.assertEqual(st_rc, 0)
                self.assertEqual(st_meta["state"], "S4_COUNTEREXAMPLE_RULING")
                self.assertEqual(st_meta.get("substate"), "AGENT_REPAIR_REQUIRED")
                self.assertEqual(st_meta.get("next_task_type"), "SUBAGENT_COUNTEREXAMPLE_REPAIR")

                _, _step_lines, step_out = osmp.cmd_step(str(cdir), repo_root=str(repo), force_v3=True)
                self.assertIn("S4_COUNTEREXAMPLE_RULING", step_out)
                self.assertIn("AGENT_REPAIR_REQUIRED", step_out)

                blocked_f_rc, blocked_f_lines, _ = ephemeral_engine.cmd_fold(str(cdir), repo_root=str(repo))
                self.assertNotEqual(blocked_f_rc, 0)
                self.assertIn("[osmp:存在未闭合反例]", "\n".join(blocked_f_lines))

                # ③ 修复候选树并重开对应工单，重跑 synth 清零反例后执行 fold 持久化 core_suite
                (repo / "src" / "billing.py").write_text(BILLING_VIP_OK, encoding="utf-8")
                proven_dir = cdir / ".osmp" / "proven"
                for wo_id in proven_wos:
                    receipt_file = proven_dir / f"{wo_id}.json"
                    if receipt_file.is_file():
                        rdata = json.loads(receipt_file.read_text(encoding="utf-8"))
                        if "01-billing#01.1" in (rdata.get("leaves") or []):
                            receipt_file.unlink()
                self._prove_ready_orders(cdir, repo, plan, hdir, billing_verify_mode="strict")

                sy2_rc, sy2_lines, _ = ephemeral_engine.cmd_synth(str(cdir), repo_root=str(repo))
                self.assertEqual(sy2_rc, 0, "\n".join(sy2_lines))
                ce2_doc = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce2_doc["hard_blocks"], [])
                self.assertEqual(ce2_doc["counterexamples"], [])
                self.assertTrue(ce2_doc["calibration"].get("core_suite_ok"))

                s5_rc, _s5_lines, s5_meta = ephemeral_engine.derive_v3_step_state(str(cdir), repo_root=str(repo))
                self.assertEqual(s5_rc, 0)
                self.assertEqual(s5_meta["state"], "S5_READY_TO_FOLD")
                self.assertTrue(s5_meta.get("laws_ready"))

                f_rc, f_lines, _ = ephemeral_engine.cmd_fold(str(cdir), repo_root=str(repo))
                self.assertEqual(f_rc, 0, "\n".join(f_lines))
                eph_root = ephemeral_engine.ephemeral_root_of(repo, change)
                self.assertFalse(eph_root.exists())
                self.assertFalse(cdir.exists())

                topo_path = repo / "openspec" / "topology.json"
                self.assertTrue(topo_path.is_file())
                topo = json.loads(topo_path.read_text(encoding="utf-8"))
                persisted_cs = topo.get("core_suite")
                self.assertIsInstance(persisted_cs, dict)
                self.assertEqual(persisted_cs["runner_command"], "python3 tests/e2e_golden.py")
                self.assertEqual(persisted_cs["case_paths"], ["golden", "tests/e2e_golden.py"])
                self.assertEqual(persisted_cs["ci_manifests"], [".github/workflows/ci.yml"])

                # ④ Round 2 新变更不重复声明 core_suite，自动从 topology.json 继承
                plan_r2 = _make_v3_plan("round2-inherit-core-suite", core_suite=None)
                eff_r2 = plan_ir.resolve_effective_core_suite(plan_r2, repo_root=str(repo))
                self.assertIsInstance(eff_r2, dict)
                self.assertEqual(eff_r2["op"], "keep")
                self.assertEqual(eff_r2["runner_command"], "python3 tests/e2e_golden.py")
                self.assertEqual(eff_r2["case_paths"], ["golden", "tests/e2e_golden.py"])
                self.assertEqual(eff_r2["ci_manifests"], [".github/workflows/ci.yml"])

                v2_rc, v2_lines = plan_ir.validate_plan(plan_r2, repo_root=str(repo))
                self.assertEqual(v2_rc, 0, "\n".join(v2_lines))

    def test_e2e_surviving_mutant_low_kill_rate_escalates_to_agent_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            eph_base = Path(tmp) / "eph"
            change = "mutant-kill-rate-gate"
            _seed_repo(repo, ci_text=CI_WIRED, with_e2e=True, golden_text=GOLDEN_BASE)

            cdir = repo / "openspec" / "changes" / change
            cdir.mkdir(parents=True, exist_ok=True)
            core_suite = {
                "op": "add",
                "runner_command": "python3 tests/e2e_golden.py",
                "case_paths": ["golden", "tests/e2e_golden.py"],
                "ci_manifests": [".github/workflows/ci.yml"],
                "min_mutation_kill_rate": 1.0,
                "leaves": ["01-billing#01.1"],
            }
            plan = _make_v3_plan(change, core_suite=core_suite)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            with _scoped_env({
                "OSMP_EPHEMERAL_ROOT": str(eph_base),
                "OSMP_SKIP_AUTO_VIEW_RENDER": "1",
            }):
                # 使用宽松症状判定与宽松工单验证，使 amount // 20 -> amount // 15 真实 AST 变异体幸存
                hdir = self._write_standard_harness(repo, change, strict_symptom=False, divisor_target="15")
                p_rc, p_lines, _ = ephemeral_engine.cmd_probe(str(cdir), repo_root=str(repo))
                self.assertEqual(p_rc, 0, "\n".join(p_lines))

                sha = plan_ir.semantic_hash(plan)
                ack = plan_ir.review_ack_digest(plan)
                s_rc, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(repo))
                self.assertEqual(s_rc, 0, "\n".join(s_lines))

                (repo / "src" / "billing.py").write_text(BILLING_VIP_OK, encoding="utf-8")
                proven_wos = self._prove_ready_orders(cdir, repo, plan, hdir, billing_verify_mode="loose")

                sy_rc, sy_lines, _ = ephemeral_engine.cmd_synth(str(cdir), repo_root=str(repo))
                self.assertEqual(sy_rc, 0, "\n".join(sy_lines))
                ce_doc = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce_doc["calibration"]["mutants_killed"], 0)
                self.assertGreaterEqual(ce_doc["calibration"]["mutants_survived"], 1)
                self.assertEqual(ce_doc["calibration"]["mutation_kill_rate"], 0.0)
                mut_ces = [c for c in ce_doc["counterexamples"] if c.get("kind") == "SURVIVING_MUTANT"]
                self.assertTrue(mut_ces, f"低击杀率幸存变异须产出反例: {ce_doc}")
                for mce in mut_ces:
                    self.assertEqual(mce["severity"], "blocking")
                    self.assertEqual(mce["escalation"], "agent_repair")

                st_rc, _st_lines, st_meta = ephemeral_engine.derive_v3_step_state(str(cdir), repo_root=str(repo))
                self.assertEqual(st_rc, 0)
                self.assertEqual(st_meta["state"], "S4_COUNTEREXAMPLE_RULING")
                self.assertEqual(st_meta.get("substate"), "AGENT_REPAIR_REQUIRED")
                self.assertEqual(st_meta.get("next_task_type"), "SUBAGENT_COUNTEREXAMPLE_REPAIR")

                # 收紧工单验证脚本击杀变异体，重跑 done_v3 与 cmd_synth 后应直通 S5_READY_TO_FOLD
                proven_dir = cdir / ".osmp" / "proven"
                for wo_id in proven_wos:
                    rf = proven_dir / f"{wo_id}.json"
                    if rf.is_file():
                        rf.unlink()
                self._prove_ready_orders(cdir, repo, plan, hdir, billing_verify_mode="strict")

                sy2_rc, sy2_lines, _ = ephemeral_engine.cmd_synth(str(cdir), repo_root=str(repo))
                self.assertEqual(sy2_rc, 0, "\n".join(sy2_lines))
                ce2_doc = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertGreaterEqual(ce2_doc["calibration"]["mutants_killed"], 1)
                self.assertEqual(ce2_doc["calibration"]["mutants_survived"], 0)
                self.assertEqual(ce2_doc["calibration"]["mutation_kill_rate"], 1.0)
                self.assertEqual(ce2_doc["counterexamples"], [])

                s5_rc, _s5_lines, s5_meta = ephemeral_engine.derive_v3_step_state(str(cdir), repo_root=str(repo))
                self.assertEqual(s5_rc, 0)
                self.assertEqual(s5_meta["state"], "S5_READY_TO_FOLD")

    def test_stage_a_projection_and_appendix_render_core_suite_without_viewport_noise(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            eph_base = Path(tmp) / "eph"
            _seed_repo(repo, ci_text=CI_WIRED, with_e2e=True, golden_text=GOLDEN_BASE)

            change = "stage-a-core-suite-view"
            cdir = repo / "openspec" / "changes" / change
            cdir.mkdir(parents=True, exist_ok=True)
            core_suite = {
                "op": "add",
                "runner_command": "python3 tests/e2e_golden.py",
                "case_paths": ["golden/case.json", "tests/e2e_golden.py"],
                "ci_manifests": [".github/workflows/ci.yml"],
                "ci_match_tokens": ["e2e_golden.py"],
                "min_mutation_kill_rate": 1.0,
                "leaves": ["01-billing#01.1"],
            }
            plan = _make_v3_plan(change, core_suite=core_suite)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            with _scoped_env({
                "OSMP_EPHEMERAL_ROOT": str(eph_base),
                "OSMP_SKIP_AUTO_VIEW_RENDER": None,
            }):
                rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")

            act1_block = _extract_element_block(html, "section", 'data-osmp-act="act-1-background"')
            self.assertTrue(act1_block, "缺少首幕 act-1-background 区块")
            act1_text = _visible_text(act1_block)
            for zh_tok in ("常驻核心端到端守护", "已绑定持续集成核心套件", "受控核心路径", "最低变异击杀门限 100%"):
                self.assertIn(zh_tok, act1_text)

            # 剥离折叠附录与 script/style/dialog 后，主视口可见文本不得包含路径或命令噪音
            primary_html = _strip_element_blocks(html, "details", 'id="osmp-contract-appendix"')
            primary_text = _visible_text(primary_html)
            for noise in (
                "python3 tests/e2e_golden.py",
                "golden/case.json",
                "tests/e2e_golden.py",
                ".github/workflows/ci.yml",
            ):
                self.assertNotIn(noise, primary_text, f"主视口可见文本泄露噪音 {noise}")

            opening = re.search(r'<details\b[^>]*\bid="osmp-contract-appendix"[^>]*>', html, re.IGNORECASE)
            self.assertIsNotNone(opening, "缺少默认折叠契约附录 osmp-contract-appendix")
            self.assertNotRegex(opening.group(0), r"\bopen\b", "契约附录必须默认折叠")

            appendix_html = _extract_element_block(html, "details", 'id="osmp-contract-appendix"')
            cs_section = _extract_element_block(appendix_html, "section", 'id="appendix-core-suite"')
            self.assertTrue(cs_section, "折叠附录缺少 #appendix-core-suite 明细节")
            cs_text = _visible_text(cs_section)
            for full_tok in (
                "python3 tests/e2e_golden.py",
                "golden/case.json",
                "tests/e2e_golden.py",
                ".github/workflows/ci.yml",
                "e2e_golden.py",
                "100%",
            ):
                self.assertIn(full_tok, cs_text, f"#appendix-core-suite 缺少完整契约项 {full_tok}")


if __name__ == "__main__":
    unittest.main()
