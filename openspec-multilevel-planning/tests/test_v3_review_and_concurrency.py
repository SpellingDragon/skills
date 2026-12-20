"""v3 规则覆盖负例（15 条降级击杀）、Modern H5 零截断多模态审阅与单波并发合单测试。"""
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
import plan_ir  # noqa: E402


# ---------------------------------------------------------------------------
# 公共辅助：合法 v3 Plan 与迷你 Git 沙箱仓库构造器
# ---------------------------------------------------------------------------

def _git_env() -> dict:
    return dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")


def _init_git_repo(repo: Path) -> dict:
    env = _git_env()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, env=env, check=True)
    return env


def _commit_all(repo: Path, env: dict, msg: str = "baseline") -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, env=env, check=True)


def _write_exec(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def make_valid_v3_plan(change: str = "v3-demo", two_domains: bool = False) -> dict:
    """构造可通过 plan_ir.validate_plan 的最小合法 v3 Plan IR。"""
    modules = [
        {
            "id": "mod_a",
            "path_prefix": "src/a.py",
            "role": "核心计算引擎",
            "op": "modify",
            "leaves": ["01-core#01.1"],
            "ports": [
                {
                    "name": "compute_api",
                    "signature": "compute(x: int) -> int",
                    "symbols": ["compute"],
                    "op": "modify",
                    "breaking": False,
                    "leaves": ["01-core#01.1"],
                }
            ],
        },
        {
            "id": "mod_b",
            "path_prefix": "src/b.py",
            "role": "调用入口适配层",
            "op": "modify" if two_domains else "keep",
            "leaves": ["02-ext#02.1"] if two_domains else [],
            "ports": [
                {
                    "name": "entry_api",
                    "signature": "entry(x: int) -> int",
                    "symbols": ["entry"],
                    "op": "modify" if two_domains else "keep",
                    "breaking": False,
                    "leaves": ["02-ext#02.1"] if two_domains else [],
                }
            ],
        },
    ]
    domains = [
        {
            "id": "01-core",
            "milestone": "M1: 核心计算修复",
            "responsibility": "修复 compute 正常输入缩放逻辑",
            "depends_on": [],
            "interface": "src.a.compute",
            "forbidden": "禁止引入额外全局缓存",
            "capability": "compute",
            "design_notes": "单文件单叶精准聚焦 src/a.py。",
            "leaves": [
                {
                    "id": "01.1",
                    "goal": "修正 src/a.py 中 compute 的正数返回逻辑",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": ["src/a.py"],
                    "weight": 1.0,
                    "verify": "python3 harness/wo_verify.py test_compute_scale test_compute_negative",
                    "anchors": {
                        "pos": ["test_compute_scale"],
                        "neg": ["test_compute_negative"],
                        "consumer": "src/b.py#entry",
                    },
                }
            ],
        }
    ]
    if two_domains:
        domains.append(
            {
                "id": "02-ext",
                "milestone": "M2: 入口透传适配",
                "responsibility": "透传 entry 调用至 compute",
                "depends_on": [],
                "interface": "src.b.entry",
                "forbidden": "禁止旁路 compute",
                "capability": "entry",
                "design_notes": "仅修改 src/b.py。",
                "leaves": [
                    {
                        "id": "02.1",
                        "goal": "维护 src/b.py 中 entry 入口透传",
                        "symptom_ids": ["S1"],
                        "depends_on": ["01-core#01.1"],
                        "touches": ["src/b.py"],
                        "weight": 1.0,
                        "verify": "python3 harness/wo_ext_verify.py test_entry_ok test_entry_neg",
                        "anchors": {
                            "pos": ["test_entry_ok"],
                            "neg": ["test_entry_neg"],
                            "consumer": "src/b.py#entry",
                        },
                    }
                ],
            }
        )

    return {
        "schema_version": 3,
        "change": change,
        "why": "修复正数计算结果偏移并在无历史双树沙箱下完成盲对抗验证",
        "expected_breaks": [],
        "allow_test_touches": False,
        "concurrency": {
            "min_batch_weight": 1.0,
            "min_parallel_floor": 3,
        },
        "symptom": {
            "user_quotes": [
                {"id": "S1", "quote": "输入正数 10 时 compute 返回 11 而非预期双倍值 20"},
            ],
            "anchor_test": {
                "command": "python3 harness/symptom_witness.py --case test_compute_doubles_positive",
                "test_cases": ["test_compute_doubles_positive"],
                "red_log": "acceptance/red/v3-day1.log",
            },
            "witness_script": "harness/symptom_witness",
            "must_answer_no": {
                "question": "修复后是否仍可能把正数按加一路径求值？",
                "answer": "不会——双树症状探针与变异击杀会同时封锁加一旧路径。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "在 src/a.py 原位修正 compute 并通过双树即焚探针校验",
                "decision": "直接将正数分支改为 x * 2，保持负数归零守卫不变。",
                "rejected_alternatives": [
                    {
                        "option": "在 src/b.py 中对 compute 结果做二次补偿",
                        "reason": "会造成不同调用方语义分裂。",
                    }
                ],
                "tradeoff": "仅改动单一核心文件，保持最小爆炸半径。",
                "high_risk": False,
                "leaves": ["01-core#01.1"],
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": modules,
            "edges": [
                {
                    "from": "mod_b",
                    "to": "mod_a",
                    "contract": "compute_api",
                    "op": "keep",
                    "reason": "入口模块委托核心计算模块",
                    "leaves": [],
                }
            ],
            "forbidden_edges": [
                {
                    "from": "mod_a",
                    "to": "mod_b",
                    "reason": "核心计算不得反向依赖入口层",
                }
            ],
            "state_ownership": [
                {
                    "id": "compute_pure_rule",
                    "kind": "authority",
                    "carrier": "src/a.py#compute",
                    "owner_module": "mod_a",
                    "derived_from": "-",
                    "invalidated_by": "-",
                    "rebuilt_by": "-",
                    "op": "modify",
                    "leaves": ["01-core#01.1"],
                }
            ],
        },
        "core_logic": {
            "sequences": [
                {
                    "id": "SEQ-COMPUTE-FLOW",
                    "title": "正数输入经入口调用 compute 的执行分叉",
                    "participants": ["Caller", "mod_b", "mod_a"],
                    "shared_prefix": [
                        {"from": "Caller", "to": "mod_b", "action": "调用 entry(10)"}
                    ],
                    "fork": {
                        "divergence_point": "compute(x) 正数分支求值公式",
                        "guard_before": "旧实现执行 x + 1",
                        "branch_before": [
                            {"from": "mod_b", "to": "mod_a", "action": "返回 11", "note": "症状缺陷"}
                        ],
                        "guard_after": "新实现执行 x * 2",
                        "branch_after": [
                            {"from": "mod_b", "to": "mod_a", "action": "返回 20", "note": "修复后预期"}
                        ],
                        "equivalence": "behavioral_change",
                    },
                    "shared_suffix": [
                        {"from": "mod_a", "to": "Caller", "action": "返回最终整数结果"}
                    ],
                    "leaves": ["01-core#01.1"],
                }
            ],
            "state_machines": [
                {
                    "id": "SM-COMPUTE-GUARD",
                    "title": "compute 输入校验状态机",
                    "states": ["INPUT", "RESULT"],
                    "invariants": ["负数输入恒返回 0"],
                    "transitions": [
                        {
                            "id": "T-SCALE",
                            "from_state": "INPUT",
                            "to_state": "RESULT",
                            "event": "compute(x)",
                            "guard": "x >= 0",
                            "action": "return x * 2",
                            "op": "modify",
                            "failure_post": {
                                "disk": "无磁盘写入",
                                "memory": "无状态残留",
                                "retry": "纯函数幂等重试",
                            },
                            "leaves": ["01-core#01.1"],
                        }
                    ],
                }
            ],
        },
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "capability": "compute",
                "domain": "01-core",
                "title": "正数加倍且负数归零",
                "when": "调用 compute(x)",
                "then": "x >= 0 返回 x * 2，x < 0 返回 0",
                "witness": "test",
                "leaf": "01-core#01.1",
                "test": "test_compute_scale",
                "command": "python3 harness/wo_verify.py test_compute_scale test_compute_negative",
                "red_log": "acceptance/red/C1.log",
                "mutation": "acceptance/mutations/C1.diff",
                "require": "-",
                "forbid": "-",
            }
        ],
        "domains": domains,
        "f_gates": {
            "allowed_roots": ["openspec", "src"],
        },
    }


_PROBE_SLICE_SCRIPT = """#!/usr/bin/env python3
import ast
import json
import sys
from pathlib import Path

repo = Path(sys.argv[sys.argv.index("--repo") + 1]).resolve()
symbols = []
for rel in ("src/a.py", "src/b.py"):
    fp = repo / rel
    if not fp.is_file():
        continue
    tree = ast.parse(fp.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            symbols.append({
                "id": f"{rel}:{node.name}",
                "file": rel,
                "start_line": node.lineno,
                "end_line": getattr(node, "end_lineno", node.lineno),
                "exported": True,
            })
out = {
    "symbols": symbols,
    "call_edges": [["src/b.py:entry", "src/a.py:compute"]],
    "state_rw": [],
    "entry_roots": ["src/b.py:entry"],
}
print(json.dumps(out, ensure_ascii=False))
"""

_PROBE_TRACE_SCRIPT = """#!/usr/bin/env python3
import importlib.util
import json
import sys
from pathlib import Path

repo = Path(sys.argv[sys.argv.index("--repo") + 1]).resolve()
spec = importlib.util.spec_from_file_location("target_a", repo / "src" / "a.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
neg_val = mod.compute(-3)
zero_val = mod.compute(0)
out = {
    "executed_cases": 2,
    "invariants": [
        {"id": "inv_neg_clamped", "holds": (neg_val == 0), "value": neg_val, "file": "src/a.py", "line": 2},
        {"id": "inv_zero_nonneg", "holds": (zero_val >= 0), "value": zero_val >= 0, "file": "src/a.py", "line": 4},
    ],
}
print(json.dumps(out, ensure_ascii=False))
"""

_PROBE_TRACE_WITH_DRIFT_SCRIPT = """#!/usr/bin/env python3
import importlib.util
import json
import sys
from pathlib import Path

repo = Path(sys.argv[sys.argv.index("--repo") + 1]).resolve()
spec = importlib.util.spec_from_file_location("target_a", repo / "src" / "a.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
val_zero = mod.compute(0)
out = {
    "executed_cases": 2,
    "invariants": [
        {"id": "inv_zero_value", "holds": (val_zero == 1), "value": val_zero, "file": "src/a.py", "line": 4},
    ],
}
print(json.dumps(out, ensure_ascii=False))
"""

_SYMPTOM_WITNESS_SCRIPT = """#!/usr/bin/env python3
import importlib.util
import sys
from pathlib import Path

repo = Path(sys.argv[sys.argv.index("--repo") + 1]).resolve()
spec = importlib.util.spec_from_file_location("sym_a", repo / "src" / "a.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
actual = mod.compute(10)
if actual != 20:
    print(f"SYMPTOM_RED: compute(10) returned {actual}, expected 20")
    sys.exit(1)
print("SYMPTOM_GREEN: compute(10) == 20")
sys.exit(0)
"""

_WO_VERIFY_SCRIPT = """#!/usr/bin/env python3
import importlib.util
import sys
from pathlib import Path

repo = Path(sys.argv[sys.argv.index("--repo") + 1]).resolve()
spec = importlib.util.spec_from_file_location("ver_a", repo / "src" / "a.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
assert mod.compute(5) == 10, f"expected 10 got {mod.compute(5)}"
assert mod.compute(-2) == 0, f"expected 0 got {mod.compute(-2)}"
print("WO_VERIFY_OK: compute(5)==10 and compute(-2)==0")
"""

_BLIND_PBT_SCRIPT = """#!/usr/bin/env python3
import importlib.util
import json
import sys
from pathlib import Path

cand = Path(sys.argv[sys.argv.index("--cand") + 1]).resolve()
spec = importlib.util.spec_from_file_location("pbt_a", cand / "src" / "a.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
findings = []
for x in (1, 2, 5, 10):
    got = mod.compute(x)
    if got != x * 2:
        findings.append({
            "file": "src/a.py",
            "line": 4,
            "summary": f"compute({x}) drifted",
            "repro_input": str(x),
            "base_output": str(x * 2),
            "cand_output": str(got),
        })
print(json.dumps({"executed_cases": 4, "findings": findings}, ensure_ascii=False))
sys.exit(0)
"""

_DIFF_MUTATOR_REAL_SCRIPT = """#!/usr/bin/env python3
import json
import sys
from pathlib import Path

cand = Path(sys.argv[sys.argv.index("--cand") + 1]).resolve()
out_dir = Path(sys.argv[sys.argv.index("--out") + 1]).resolve()
out_dir.mkdir(parents=True, exist_ok=True)
target = cand / "src" / "a.py"
src_text = target.read_text(encoding="utf-8")
assert "return x * 2" in src_text
patch_text = (
    "diff --git a/src/a.py b/src/a.py\\n"
    "--- a/src/a.py\\n"
    "+++ b/src/a.py\\n"
    "@@ -1,4 +1,4 @@\\n"
    " def compute(x: int) -> int:\\n"
    "     if x < 0:\\n"
    "         return 0\\n"
    "-    return x * 2\\n"
    "+    return x * 3\\n"
)
(out_dir / "m001.patch").write_text(patch_text, encoding="utf-8")
manifest = {
    "mutants": [
        {"id": "m001", "file": "src/a.py", "line": 4, "patch": "m001.patch"}
    ]
}
(out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print("MUTATOR_OK: 1 mutant")
"""


def setup_v3_repo(
    tmp: str,
    *,
    do_probe: bool = True,
    do_sign: bool = True,
    do_impl_and_done: bool = False,
    trace_with_drift: bool = False,
) -> dict:
    """在临时目录构造真实 Git v3 仓库与标准仓外 harness 脚本。"""
    repo = Path(tmp) / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    env = _init_git_repo(repo)

    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "__init__.py").write_text("# pkg\n", encoding="utf-8")
    (repo / "src" / "a.py").write_text(
        "def compute(x: int) -> int:\n"
        "    if x < 0:\n"
        "        return 0\n"
        "    return x + 1\n",
        encoding="utf-8",
    )
    (repo / "src" / "b.py").write_text(
        "from src.a import compute\n\n"
        "def entry(x: int) -> int:\n"
        "    return compute(x)\n",
        encoding="utf-8",
    )
    _commit_all(repo, env, "baseline commit")

    plan = make_valid_v3_plan("v3-demo")
    cdir = repo / "openspec" / "changes" / "v3-demo"
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    eph_root = ephemeral_engine.ephemeral_root_of(repo, plan["change"])
    dirs = ephemeral_engine.ensure_ephemeral_dirs(eph_root)
    hdir = dirs["harness"]

    _write_exec(hdir / "probe_slice.py", _PROBE_SLICE_SCRIPT)
    _write_exec(
        hdir / "probe_trace.py",
        _PROBE_TRACE_WITH_DRIFT_SCRIPT if trace_with_drift else _PROBE_TRACE_SCRIPT,
    )
    _write_exec(hdir / "symptom_witness.py", _SYMPTOM_WITNESS_SCRIPT)
    _write_exec(hdir / "blind_pbt.py", _BLIND_PBT_SCRIPT)
    _write_exec(hdir / "diff_mutator.py", _DIFF_MUTATOR_REAL_SCRIPT)

    loaded = plan_ir.load_plan(str(cdir))
    orders = logical_view.compute_work_orders(loaded)
    wo_id = orders[0]["wo_id"]
    _write_exec(hdir / f"wo_{wo_id}_verify.py", _WO_VERIFY_SCRIPT)

    if do_probe:
        rc_p, p_lines, _ = ephemeral_engine.cmd_probe(str(cdir), repo_root=str(repo))
        assert rc_p == 0, "\n".join(p_lines)

    if do_sign:
        sha = plan_ir.semantic_hash(loaded)
        ack = plan_ir.review_ack_digest(loaded)
        rc_s, s_lines = ephemeral_engine.sign_v3(str(cdir), sha, ack, repo_root=str(repo))
        assert rc_s == 0, "\n".join(s_lines)

    if do_impl_and_done:
        (repo / "src" / "a.py").write_text(
            "def compute(x: int) -> int:\n"
            "    if x < 0:\n"
            "        return 0\n"
            "    return x * 2\n",
            encoding="utf-8",
        )
        rc_d, d_lines, _ = ephemeral_engine.done_v3(str(cdir), wo_id, repo_root=str(repo))
        assert rc_d == 0, "\n".join(d_lines)

    return {
        "repo": repo,
        "cdir": cdir,
        "plan": loaded,
        "eph_root": eph_root,
        "dirs": dirs,
        "wo_id": wo_id,
        "env": env,
    }


# ---------------------------------------------------------------------------
# Deliverable 1: 15 条新规则的精确单规则变异击杀负例
# ---------------------------------------------------------------------------

class TestV3RuleCoverageNegatives(unittest.TestCase):
    """覆盖 plan_ir.py 新增 4 规则与 ephemeral_engine.py 全部 11 规则的精确负例。"""

    def _assert_single_rule_failed(self, rc: int, lines: list[str], rule_id: str) -> None:
        joined = "\n".join(lines)
        self.assertNotEqual(rc, 0, f"预期触发 [{rule_id}] 失败，实际 rc=0:\n{joined}")
        self.assertIn("FAIL ", joined, f"缺少 FAIL 判决行:\n{joined}")
        self.assertTrue(
            any(ln.startswith("FAIL ") and f"[{rule_id}]" in ln for ln in lines),
            f"未找到规则 [{rule_id}] 的 FAIL 判决行:\n{joined}",
        )

    # --- 4 rules in plan_ir.py ---

    def test_plan_forbids_directory_prefix_touch(self):
        plan = make_valid_v3_plan()
        plan["domains"][0]["leaves"][0]["touches"] = ["src/"]
        rc, lines = plan_ir.validate_plan(plan)
        self._assert_single_rule_failed(rc, lines, "plan:写面禁止目录前缀")

    def test_plan_requires_atomic_reason_for_multi_file_leaf(self):
        plan = make_valid_v3_plan()
        leaf = plan["domains"][0]["leaves"][0]
        leaf["touches"] = ["src/a.py", "src/b.py"]
        leaf["atomic_reason"] = ""
        rc, lines = plan_ir.validate_plan(plan)
        self._assert_single_rule_failed(rc, lines, "plan:单叶多文件未声明")

    def test_plan_forbids_domain_level_coarse_depends_on(self):
        plan = make_valid_v3_plan(two_domains=True)
        plan["domains"][1]["depends_on"] = ["01-core"]
        rc, lines = plan_ir.validate_plan(plan)
        self._assert_single_rule_failed(rc, lines, "plan:禁止整域粗依赖")

    def test_plan_forbids_resident_test_touches_in_v3(self):
        plan = make_valid_v3_plan()
        plan["allow_test_touches"] = False
        plan["domains"][0]["leaves"][0]["touches"] = ["tests/test_foo.py"]
        rc, lines = plan_ir.validate_plan(plan)
        self._assert_single_rule_failed(rc, lines, "plan:生产树禁驻留测试")

    # --- 11 rules in ephemeral_engine.py ---

    def test_v3_sandbox_touch_out_of_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=False)
            repo = ctx["repo"]
            (repo / "src" / "a.py").write_text(
                "def compute(x: int) -> int:\n"
                "    if x < 0:\n"
                "        return 0\n"
                "    return x * 2\n",
                encoding="utf-8",
            )
            # 在工单白名单 ["src/a.py"] 外新增生产文件 src/rogue.py
            (repo / "src" / "rogue.py").write_text("ROGUE = 1\n", encoding="utf-8")
            rc, lines, _ = ephemeral_engine.done_v3(str(ctx["cdir"]), ctx["wo_id"], repo_root=str(repo))
            self._assert_single_rule_failed(rc, lines, "osmp:沙箱写面越界")

    def test_v3_candidate_tree_resident_test_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True)
            repo = ctx["repo"]
            # 在所有叶已证后向候选生产树注入驻留测试文件，仅触发 osmp:候选树驻留测试
            (repo / "tests").mkdir(parents=True, exist_ok=True)
            (repo / "tests" / "test_resident.py").write_text(
                "def test_should_not_reside_in_cand():\n    assert True\n",
                encoding="utf-8",
            )
            rc, lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(repo))
            self._assert_single_rule_failed(rc, lines, "osmp:候选树驻留测试")

    def test_v3_probe_trace_zero_cases_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=False, do_sign=False, do_impl_and_done=False)
            _write_exec(
                ctx["dirs"]["harness"] / "probe_trace.py",
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                "repo = Path(sys.argv[sys.argv.index('--repo') + 1])\n"
                "assert repo.is_dir()\n"
                "print(json.dumps({'executed_cases': 0, 'invariants': []}))\n",
            )
            rc, lines, _ = ephemeral_engine.cmd_probe(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:探针脚本失格")

    def test_v3_slicer_incomplete_misses_changed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True)
            # probe_slice 输出非空 symbols 但仅覆盖 src/other.py，刻意漏扫实质变更文件 src/a.py
            _write_exec(
                ctx["dirs"]["harness"] / "probe_slice.py",
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                "repo = Path(sys.argv[sys.argv.index('--repo') + 1]).resolve()\n"
                "assert repo.is_dir()\n"
                "out = {\n"
                "    'symbols': [{'id': 'src/other.py:helper', 'file': 'src/other.py', 'start_line': 1, 'end_line': 2, 'exported': True}],\n"
                "    'call_edges': [],\n"
                "    'state_rw': [],\n"
                "    'entry_roots': ['src/other.py:helper'],\n"
                "}\n"
                "print(json.dumps(out))\n",
            )
            rc, lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:切片探针漏扫")

    def test_v3_sign_rejects_symptom_witness_green_on_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=False, do_impl_and_done=False)
            # 替换 symptom_witness 使其在 tree-base 上产出真实非空输出却以 exit 0 假绿通过
            _write_exec(
                ctx["dirs"]["harness"] / "symptom_witness.py",
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "from pathlib import Path\n"
                "repo = Path(sys.argv[sys.argv.index('--repo') + 1]).resolve()\n"
                "src = (repo / 'src' / 'a.py').read_text(encoding='utf-8')\n"
                "print(f'SYMPTOM_UNEXPECTED_GREEN: bytes={len(src)}')\n"
                "sys.exit(0)\n",
            )
            sha = plan_ir.semantic_hash(ctx["plan"])
            ack = plan_ir.review_ack_digest(ctx["plan"])
            rc, lines = ephemeral_engine.sign_v3(str(ctx["cdir"]), sha, ack, repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:双树症状未闭合")

    def test_v3_mutator_comment_only_patch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True)
            # diff_mutator 产出仅追加注释的假变异 .patch，去注释归一化 SHA256 与原文件完全一致
            _write_exec(
                ctx["dirs"]["harness"] / "diff_mutator.py",
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                "cand = Path(sys.argv[sys.argv.index('--cand') + 1]).resolve()\n"
                "out_dir = Path(sys.argv[sys.argv.index('--out') + 1]).resolve()\n"
                "out_dir.mkdir(parents=True, exist_ok=True)\n"
                "assert (cand / 'src' / 'a.py').is_file()\n"
                "patch_text = (\n"
                "    'diff --git a/src/a.py b/src/a.py\\n'\n"
                "    '--- a/src/a.py\\n'\n"
                "    '+++ b/src/a.py\\n'\n"
                "    '@@ -1,4 +1,4 @@\\n'\n"
                "    ' def compute(x: int) -> int:\\n'\n"
                "    '     if x < 0:\\n'\n"
                "    '         return 0\\n'\n"
                "    '-    return x * 2\\n'\n"
                "    '+    return x * 2  # fake comment mutant\\n'\n"
                ")\n"
                "(out_dir / 'm001.patch').write_text(patch_text, encoding='utf-8')\n"
                "(out_dir / 'manifest.json').write_text(\n"
                "    json.dumps({'mutants': [{'id': 'm001', 'file': 'src/a.py', 'line': 4, 'patch': 'm001.patch'}]}),\n"
                "    encoding='utf-8',\n"
                ")\n"
                "print('FAKE_COMMENT_MUTANT_EMITTED')\n",
            )
            rc, lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:变异探针失格")

    def test_v3_blind_pbt_envelope_leak_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True)
            # 在 blind_pbt.py 中硬编码 .osmp 路径引用以触发静态视野泄露检查
            leaked_body = (
                _BLIND_PBT_SCRIPT
                + "\n# leaked control path reference: .osmp/plan.lock.json\n"
            )
            _write_exec(ctx["dirs"]["harness"] / "blind_pbt.py", leaked_body)
            rc, lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:盲对抗视野泄露")

    def test_v3_tampered_tree_base_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=False)
            repo = ctx["repo"]
            (repo / "src" / "a.py").write_text(
                "def compute(x: int) -> int:\n"
                "    if x < 0:\n"
                "        return 0\n"
                "    return x * 2\n",
                encoding="utf-8",
            )
            # 污染只读基线 worktree tree-base
            (ctx["dirs"]["tree_base"] / "dirty_marker.txt").write_text("tampered\n", encoding="utf-8")
            rc, lines, _ = ephemeral_engine.done_v3(str(ctx["cdir"]), ctx["wo_id"], repo_root=str(repo))
            self._assert_single_rule_failed(rc, lines, "osmp:基线树被篡改")

    def test_v3_ruling_waive_empty_reason_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True, trace_with_drift=True)
            rc_syn, syn_lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self.assertEqual(rc_syn, 0, "\n".join(syn_lines))
            ce_doc = json.loads((ctx["cdir"] / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
            self.assertEqual(ce_doc["hard_blocks"], [])
            self.assertGreaterEqual(len(ce_doc["counterexamples"]), 1)
            rulings = []
            for idx, ce in enumerate(ce_doc["counterexamples"]):
                rulings.append({
                    "counterexample_id": ce["id"],
                    "decision": "waive",
                    "reason": "   " if idx == 0 else "expected propagation accepted",
                })

            rc, lines = ephemeral_engine.apply_rulings(
                str(ctx["cdir"]),
                rulings,
                repo_root=str(ctx["repo"]),
            )
            self._assert_single_rule_failed(rc, lines, "osmp:反例裁决非法")

    def test_v3_fold_rejects_unruled_soft_counterexample(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True, trace_with_drift=True)
            rc_syn, syn_lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self.assertEqual(rc_syn, 0, "\n".join(syn_lines))
            ce_doc = json.loads((ctx["cdir"] / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
            self.assertEqual(ce_doc["hard_blocks"], [])
            self.assertGreaterEqual(len(ce_doc["counterexamples"]), 1)
            # 故意不写入 .osmp/rulings.json 直接尝试 cmd_fold
            rc, lines, _ = ephemeral_engine.cmd_fold(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:存在未闭合反例")

    def test_v3_fold_rejects_unmaterialized_topology_law(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = setup_v3_repo(tmp, do_probe=True, do_sign=True, do_impl_and_done=True, trace_with_drift=True)
            rc_syn, syn_lines, _ = ephemeral_engine.cmd_synth(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self.assertEqual(rc_syn, 0, "\n".join(syn_lines))
            ce_doc = json.loads((ctx["cdir"] / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(ce_doc["counterexamples"]), 1)

            rulings = []
            for idx, ce in enumerate(ce_doc["counterexamples"]):
                if idx == 0:
                    rulings.append({
                        "counterexample_id": ce["id"],
                        "decision": "fold_as_law",
                        "law_kind": "topology_rule",
                        "law_target": "src/b.py -> src/a.py",
                        "reason": "将跨模块拓扑约束固化至 topology.json",
                    })
                else:
                    rulings.append({
                        "counterexample_id": ce["id"],
                        "decision": "waive",
                        "reason": "expected evolution waived for non-law item",
                    })

            rc_r, r_lines = ephemeral_engine.apply_rulings(
                str(ctx["cdir"]),
                rulings,
                repo_root=str(ctx["repo"]),
            )
            self.assertEqual(rc_r, 0, "\n".join(r_lines))
            # openspec/topology.json 尚未内化落盘该 law_target，预期 cmd_fold 拦截
            rc, lines, _ = ephemeral_engine.cmd_fold(str(ctx["cdir"]), repo_root=str(ctx["repo"]))
            self._assert_single_rule_failed(rc, lines, "osmp:铁律未内化落盘")


# ---------------------------------------------------------------------------
# Deliverable 2: Modern H5 零截断多模态审阅与单波并发合单测试
# ---------------------------------------------------------------------------

class TestModernH5ReviewAndWaveConcurrency(unittest.TestCase):
    """覆盖零截断渲染、Modern H5 多模态工作台与单波并发下限合单算法。"""

    def test_zero_truncation_rendering_for_long_signatures_ports_states_touches_and_titles(self):
        sig_130 = (
            "verify_distributed_quorum_lease_with_monotonic_fencing_token("
            "cluster_epoch: int, lease_holder_uuid: str, strict_quorum: bool) -> QuorumVerdict"
        )
        self.assertGreaterEqual(len(sig_130), 130)

        long_adr_title = (
            "Adopt Single Authority Distributed Quorum Lease Fencing Protocol Without Shadow Fallback Cache"
        )
        long_seq_title = (
            "Distributed Quorum Lease Fencing Acquisition And Epoch Rejection Fork Sequence Diagram"
        )
        long_sm_title = (
            "Monotonic Fencing Token Lease Ownership Transition State Machine With Fault Branches"
        )
        self.assertGreater(len(long_adr_title), 40)
        self.assertGreater(len(long_seq_title), 40)
        self.assertGreater(len(long_sm_title), 40)

        five_ports = [
            {
                "name": "quorum_lease_verify_port",
                "signature": sig_130,
                "symbols": ["verify_distributed_quorum_lease_with_monotonic_fencing_token"],
                "op": "add",
                "breaking": True,
                "leaves": ["01-core#01.1"],
            },
            {
                "name": "quorum_lease_renew_port",
                "signature": "renew_lease_epoch(holder_id: str, expected_epoch: int) -> LeaseReceipt",
                "symbols": ["renew_lease_epoch"],
                "op": "add",
                "breaking": False,
                "leaves": ["01-core#01.1"],
            },
            {
                "name": "quorum_lease_revoke_port",
                "signature": "revoke_stale_lease(cluster_epoch: int, reason_code: str) -> RevokeResult",
                "symbols": ["revoke_stale_lease"],
                "op": "modify",
                "breaking": False,
                "leaves": ["01-core#01.1"],
            },
            {
                "name": "quorum_fencing_snapshot_port",
                "signature": "export_monotonic_fencing_snapshot(include_pending: bool) -> FencingSnapshot",
                "symbols": ["export_monotonic_fencing_snapshot"],
                "op": "add",
                "breaking": False,
                "leaves": ["01-core#01.1"],
            },
            {
                "name": "quorum_audit_digest_port",
                "signature": "compute_quorum_audit_digest(epoch_window: tuple[int, int]) -> str",
                "symbols": ["compute_quorum_audit_digest"],
                "op": "add",
                "breaking": False,
                "leaves": ["01-core#01.1"],
            },
        ]

        four_states = [
            {
                "id": "quorum_epoch_authority_state",
                "kind": "authority",
                "carrier": "QuorumLeaseLedger.epoch_counter",
                "owner_module": "mod_a",
                "derived_from": "-",
                "invalidated_by": "-",
                "rebuilt_by": "-",
                "op": "add",
                "leaves": ["01-core#01.1"],
            },
            {
                "id": "lease_holder_registry_state",
                "kind": "authority",
                "carrier": "QuorumLeaseLedger.active_holders",
                "owner_module": "mod_a",
                "derived_from": "-",
                "invalidated_by": "-",
                "rebuilt_by": "-",
                "op": "add",
                "leaves": ["01-core#01.1"],
            },
            {
                "id": "fencing_token_cache_projection",
                "kind": "projection",
                "carrier": "EntryGateway.fencing_cache",
                "owner_module": "mod_b",
                "derived_from": "quorum_epoch_authority_state",
                "invalidated_by": "revoke_stale_lease",
                "rebuilt_by": "export_monotonic_fencing_snapshot",
                "op": "modify",
                "leaves": ["01-core#01.1"],
            },
            {
                "id": "audit_window_digest_projection",
                "kind": "projection",
                "carrier": "EntryGateway.audit_ring",
                "owner_module": "mod_b",
                "derived_from": "lease_holder_registry_state",
                "invalidated_by": "renew_lease_epoch",
                "rebuilt_by": "compute_quorum_audit_digest",
                "op": "add",
                "leaves": ["01-core#01.1"],
            },
        ]

        six_touches = [f"src/f{i}.py" for i in range(1, 7)]

        plan = make_valid_v3_plan("zero-trunc-demo")
        plan["adrs"][0]["title"] = long_adr_title
        plan["architecture"]["modules"][0]["ports"] = five_ports
        plan["architecture"]["state_ownership"] = four_states
        plan["core_logic"]["sequences"][0]["title"] = long_seq_title
        plan["core_logic"]["state_machines"][0]["title"] = long_sm_title
        plan["domains"][0]["leaves"][0]["touches"] = six_touches
        plan["domains"][0]["leaves"][0]["atomic_reason"] = "原子迁移六个共享租约协议文件"

        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "openspec" / "changes" / "zero-trunc-demo"
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "plan.json").write_text(
                json.dumps(plan, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            rc, lines, doc = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))

            unescaped = html_lib.unescape(doc)
            self.assertIn(sig_130, unescaped)
            self.assertNotIn(sig_130[:28] + "..", unescaped)
            self.assertNotIn(sig_130[:40] + "..", unescaped)

            for port in five_ports:
                self.assertIn(port["name"], unescaped)
                self.assertIn(port["signature"], unescaped)
                self.assertNotIn(port["signature"][:24] + "..", unescaped)

            for st in four_states:
                self.assertIn(st["id"], unescaped)
                self.assertIn(st["carrier"], unescaped)

            for touch_path in six_touches:
                self.assertIn(touch_path, unescaped)
            self.assertNotRegex(unescaped, r"src/f1\.py.*\+\d+\s*more")

            for long_title in (long_adr_title, long_seq_title, long_sm_title):
                self.assertIn(long_title, unescaped)
                self.assertNotIn(long_title[:24] + "..", unescaped)

    def test_modern_h5_multimodal_features_diff_probe_and_stage_b_ruling(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)
            env = _init_git_repo(repo)
            (repo / "src").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "a.py").write_text(
                "def compute(x: int) -> int:\n"
                "    return x + 1\n",
                encoding="utf-8",
            )
            (repo / "src" / "b.py").write_text(
                "from src.a import compute\n\n"
                "def entry(x: int) -> int:\n"
                "    return compute(x)\n",
                encoding="utf-8",
            )
            _commit_all(repo, env, "baseline")

            # 在真实临时 Git 仓库中制造未提交代码 Diff
            diff_marker = "QUORUM_FENCING_LIVE_DIFF_HUNK_MARKER = 202612"
            (repo / "src" / "a.py").write_text(
                f"{diff_marker}\n\n"
                "def compute(x: int) -> int:\n"
                "    return x * 2\n",
                encoding="utf-8",
            )

            plan = make_valid_v3_plan("h5-multimodal")
            cdir = repo / "openspec" / "changes" / "h5-multimodal"
            osmp_dir = cdir / ".osmp"
            osmp_dir.mkdir(parents=True, exist_ok=True)
            (cdir / "plan.json").write_text(
                json.dumps(plan, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            head_commit = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()

            # Stage-A probe.json: mod_a 写、mod_b 读同一隐式共享状态信道（mod_a -> mod_b 未在 edges 声明）
            probe_doc = {
                "schema_version": 3,
                "change": "h5-multimodal",
                "base_commit": head_commit,
                "graph": {
                    "symbols": [
                        {"id": "src/a.py:compute", "file": "src/a.py", "start_line": 1, "end_line": 3, "exported": True},
                        {"id": "src/b.py:entry", "file": "src/b.py", "start_line": 1, "end_line": 4, "exported": True},
                    ],
                    "call_edges": [["src/b.py:entry", "src/a.py:compute"]],
                    "state_rw": [
                        {"symbol": "src/a.py:compute", "channel": "global_lease_env_channel", "op": "write"},
                        {"symbol": "src/b.py:entry", "channel": "global_lease_env_channel", "op": "read"},
                    ],
                    "entry_roots": ["src/b.py:entry"],
                },
            }
            (osmp_dir / "probe.json").write_text(
                json.dumps(probe_doc, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # Stage-B counterexamples.json: 同时包含 1 条硬阻断 hard_block 与 1 条可裁决软反例
            ce_doc = {
                "schema_version": 3,
                "change": "h5-multimodal",
                "hard_blocks": [
                    {
                        "id": "HB-MUTATOR-001",
                        "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                        "file": "src/a.py",
                        "line": 4,
                        "message": "comment-only mutant detected by Calibrator 3",
                    }
                ],
                "counterexamples": [
                    {
                        "id": "CE-INV-001",
                        "kind": "INVARIANT_DRIFT",
                        "severity": "soft",
                        "file": "src/a.py",
                        "line": 4,
                        "summary": "zero input invariant shifted from 1 to 0",
                        "repro_input": "x=0",
                        "base_output": "1",
                        "cand_output": "0",
                    }
                ],
            }
            (osmp_dir / "counterexamples.json").write_text(
                json.dumps(ce_doc, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            rc, lines, doc = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))

            # 1) Archify 一页式证据控制台基础契约（零 6-Tab 孤岛、零重型播放器）
            self.assertIn('data-archify-artifact="explainer"', doc)
            self.assertIn('id="answer"', doc)
            self.assertIn('id="osmp-truth-envelope"', doc)
            self.assertIn("osmp:v3:", doc)
            self.assertNotIn("frame-scrubber", doc)
            self.assertNotIn("togglePlayer", doc)
            self.assertNotIn('class="view-tabs"', doc)

            # 2) Full source git diff view capturing real uncommitted hunks
            self.assertIn(diff_marker, doc)

            # 3) Stage-A probe.json implicit shared-state edge overlay
            self.assertIn("global_lease_env_channel", doc)
            self.assertIn("未声明隐式共享状态信道", doc)

            # 4) Stage-B counterexamples.json ruling UI (hard block non-waivable)
            hb_match = re.search(
                r'id="stage-b-hard-blocks"[^>]*>.*?(?=class="cx-list"|</section>)',
                doc,
                re.S,
            )
            self.assertIsNotNone(hb_match, "未找到 Stage-B hard-block 区块")
            hb_block = hb_match.group(0)
            self.assertIn("HB-MUTATOR-001", hb_block)
            self.assertIn("HARD CALIBRATION BLOCK", hb_block)
            self.assertNotIn('value="waive"', hb_block)
            self.assertNotIn("ruling-HB-MUTATOR-001", hb_block)

            # 软反例卡片渲染 reject / waive / fold_as_law 及 /api/rule、osmp rule、/api/feedback、osmp feedback
            self.assertIn('name="ruling-CE-INV-001" value="reject"', doc)
            self.assertIn('name="ruling-CE-INV-001" value="waive"', doc)
            self.assertIn('name="ruling-CE-INV-001" value="fold_as_law"', doc)
            self.assertIn("/api/rule", doc)
            self.assertIn("osmp rule", doc)
            self.assertIn("/api/feedback", doc)
            self.assertIn("osmp feedback", doc)

    def _make_wave1_v3_plan(self, leaf_weights: list[float]) -> dict:
        plan = make_valid_v3_plan("wave-batch-demo")
        leaves = []
        for idx, weight in enumerate(leaf_weights, start=1):
            lid = f"01.{idx}"
            leaves.append(
                {
                    "id": lid,
                    "goal": f"独立处理文件 src/w_{idx}.py",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": [f"src/w_{idx}.py"],
                    "weight": weight,
                    "verify": f"python3 harness/v_{idx}.py test_pos_{idx} test_neg_{idx}",
                    "anchors": {
                        "pos": [f"test_pos_{idx}"],
                        "neg": [f"test_neg_{idx}"],
                        "consumer": "src/b.py#entry",
                    },
                }
            )
        plan["domains"] = [
            {
                "id": "01-core",
                "milestone": "M1: 同域单波独立文件并发验证",
                "responsibility": "验证单波并发合单策略",
                "depends_on": [],
                "interface": "src.w",
                "forbidden": "禁止跨文件耦合",
                "capability": "compute",
                "design_notes": "同域多文件测试并发合单下限。",
                "leaves": leaves,
            }
        ]
        return plan

    def _make_disjoint_orders(self, weights: list[float]) -> list[dict]:
        orders = []
        for idx, w in enumerate(weights, start=1):
            fid = f"01-core#01.{idx}"
            tpath = f"src/w_{idx}.py"
            orders.append(
                {
                    "wo_id": f"WO-01-core-01-{idx}",
                    "wave": 1,
                    "leaves": [fid],
                    "leaf_details": [
                        {
                            "full_id": fid,
                            "touches": [tpath],
                            "wave": 1,
                            "weight": w,
                            "prereqs": [],
                        }
                    ],
                    "touches": [tpath],
                    "shared_touches": [],
                    "merged": False,
                    "status": "pending",
                    "weight": w,
                }
            )
        return orders

    def test_single_wave_concurrency_batching_direct_and_v3_compute_work_orders(self):
        # Case 1: 5 disjoint standard file leaves (weight=1.0 each) in Wave 1 -> 5 concurrent work orders
        direct_5 = logical_view.batch_by_wave_concurrency(
            self._make_disjoint_orders([1.0] * 5),
            min_batch_weight=1.0,
            min_parallel_floor=3,
        )
        self.assertEqual(len(direct_5), 5)
        self.assertTrue(all(len(wo["leaves"]) == 1 and wo["weight"] == 1.0 for wo in direct_5))

        plan_5 = self._make_wave1_v3_plan([1.0] * 5)
        computed_5 = [wo for wo in logical_view.compute_work_orders(plan_5) if wo["wave"] == 1]
        self.assertEqual(len(computed_5), 5)
        self.assertTrue(all(len(wo["leaves"]) == 1 and wo["weight"] == 1.0 for wo in computed_5))

        # Case 2: 12 disjoint tiny file leaves (weight=0.25 each, sum=3.0) in Wave 1 -> 3 concurrent work orders (weight=1.0 each)
        direct_12 = logical_view.batch_by_wave_concurrency(
            self._make_disjoint_orders([0.25] * 12),
            min_batch_weight=1.0,
            min_parallel_floor=3,
        )
        self.assertEqual(len(direct_12), 3)
        self.assertEqual(sorted(wo["weight"] for wo in direct_12), [1.0, 1.0, 1.0])
        self.assertEqual(sorted(len(wo["leaves"]) for wo in direct_12), [4, 4, 4])

        plan_12 = self._make_wave1_v3_plan([0.25] * 12)
        computed_12 = [wo for wo in logical_view.compute_work_orders(plan_12) if wo["wave"] == 1]
        self.assertEqual(len(computed_12), 3)
        self.assertEqual(sorted(wo["weight"] for wo in computed_12), [1.0, 1.0, 1.0])
        self.assertEqual(sorted(len(wo["leaves"]) for wo in computed_12), [4, 4, 4])

        # Case 3: 2 disjoint tiny file leaves (weight=0.3 each) in Wave 1 -> merged into 1 work order
        direct_2_tiny = logical_view.batch_by_wave_concurrency(
            self._make_disjoint_orders([0.3, 0.3]),
            min_batch_weight=1.0,
            min_parallel_floor=3,
        )
        self.assertEqual(len(direct_2_tiny), 1)
        self.assertEqual(len(direct_2_tiny[0]["leaves"]), 2)
        self.assertAlmostEqual(direct_2_tiny[0]["weight"], 0.6, places=6)

        plan_2_tiny = self._make_wave1_v3_plan([0.3, 0.3])
        computed_2_tiny = [wo for wo in logical_view.compute_work_orders(plan_2_tiny) if wo["wave"] == 1]
        self.assertEqual(len(computed_2_tiny), 1)
        self.assertEqual(len(computed_2_tiny[0]["leaves"]), 2)
        self.assertAlmostEqual(computed_2_tiny[0]["weight"], 0.6, places=6)

        # Case 4: 2 disjoint standard file leaves (weight=1.0 each) in Wave 1 -> kept as 2 concurrent work orders
        direct_2_full = logical_view.batch_by_wave_concurrency(
            self._make_disjoint_orders([1.0, 1.0]),
            min_batch_weight=1.0,
            min_parallel_floor=3,
        )
        self.assertEqual(len(direct_2_full), 2)
        self.assertTrue(all(len(wo["leaves"]) == 1 and wo["weight"] == 1.0 for wo in direct_2_full))

        plan_2_full = self._make_wave1_v3_plan([1.0, 1.0])
        computed_2_full = [wo for wo in logical_view.compute_work_orders(plan_2_full) if wo["wave"] == 1]
        self.assertEqual(len(computed_2_full), 2)
        self.assertTrue(all(len(wo["leaves"]) == 1 and wo["weight"] == 1.0 for wo in computed_2_full))


if __name__ == "__main__":
    unittest.main()
