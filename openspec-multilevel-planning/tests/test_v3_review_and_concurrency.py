"""v3 规则覆盖负例（15 条降级击杀）、Modern H5 零截断多模态审阅与单波并发合单测试。"""
import contextlib
import html as html_lib
import io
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


class TestV3PolyglotSynthEfficiency(unittest.TestCase):
    def test_polyglot_workspace_package_dag_and_binary_entrypoint_firewall(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Rust Cargo workspace: core <- server <- cli (leaf binary main.rs)
            cargo_root = root / "rust_ws"
            (cargo_root / "crates/core/src").mkdir(parents=True)
            (cargo_root / "crates/server/src").mkdir(parents=True)
            (cargo_root / "crates/cli/src").mkdir(parents=True)
            (cargo_root / "crates/cli/tests").mkdir(parents=True)
            (cargo_root / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/*"]\n', encoding="utf-8")
            (cargo_root / "crates/core/Cargo.toml").write_text(
                '[package]\nname = "demo-core"\nversion = "0.1.0"\n', encoding="utf-8"
            )
            (cargo_root / "crates/server/Cargo.toml").write_text(
                '[package]\nname = "demo-server"\nversion = "0.1.0"\n[dependencies]\ndemo-core = { path = "../core" }\n',
                encoding="utf-8",
            )
            (cargo_root / "crates/cli/Cargo.toml").write_text(
                '[package]\nname = "demo-cli"\nversion = "0.1.0"\n[dependencies]\ndemo-server = { path = "../server" }\n',
                encoding="utf-8",
            )
            # Deliberately include the word "main" in core & server to verify no naive stem false-positive
            (cargo_root / "crates/core/src/lib.rs").write_text(
                "// main core library documentation mentioning main loop\npub fn core_calc(v: i32) -> i32 { v + 1 }\n",
                encoding="utf-8",
            )
            (cargo_root / "crates/server/src/lib.rs").write_text(
                "use demo_core::core_calc;\npub fn serve_main_bus(x: i32) -> i32 { core_calc(x) }\n",
                encoding="utf-8",
            )
            (cargo_root / "crates/cli/src/main.rs").write_text(
                "use demo_server::serve_main_bus;\nfn main() { println!(\"{}\", serve_main_bus(1)); }\n",
                encoding="utf-8",
            )
            (cargo_root / "crates/cli/tests/cli_e2e.rs").write_text(
                "#[test]\nfn runs_cli() { assert_eq!(1 + 1, 2); }\n",
                encoding="utf-8",
            )

            dag = ephemeral_engine._discover_workspace_package_dag(cargo_root)
            self.assertTrue(dag["multi_package"])
            self.assertEqual(dag["pkg_leaf_rank"]["crates/cli"], 0)
            self.assertGreater(dag["pkg_leaf_rank"]["crates/core"], dag["pkg_leaf_rank"]["crates/server"])
            self.assertGreater(dag["pkg_leaf_rank"]["crates/server"], dag["pkg_leaf_rank"]["crates/cli"])

            impact = ephemeral_engine._build_reverse_file_impact_map({}, repo=cargo_root, pkg_dag=dag)
            cli_impact = impact["crates/cli/src/main.rs"]
            self.assertIn("crates/cli/src/main.rs", cli_impact)
            self.assertIn("crates/cli/tests/cli_e2e.rs", cli_impact)
            self.assertNotIn("crates/core/src/lib.rs", cli_impact)
            self.assertNotIn("crates/server/src/lib.rs", cli_impact)

            core_impact = impact["crates/core/src/lib.rs"]
            self.assertIn("crates/server/src/lib.rs", core_impact)
            self.assertIn("crates/cli/src/main.rs", core_impact)

            # 2. TypeScript / npm workspace: packages/shared <- packages/web
            ts_root = root / "ts_ws"
            (ts_root / "packages/shared/src").mkdir(parents=True)
            (ts_root / "packages/web/src").mkdir(parents=True)
            (ts_root / "packages/shared/package.json").write_text(
                json.dumps({"name": "@acme/shared", "version": "1.0.0"}), encoding="utf-8"
            )
            (ts_root / "packages/web/package.json").write_text(
                json.dumps({"name": "@acme/web", "version": "1.0.0", "dependencies": {"@acme/shared": "workspace:*"}}),
                encoding="utf-8",
            )
            (ts_root / "packages/shared/src/index.ts").write_text(
                "// index helper mentioning web app\nexport const add = (a: number, b: number) => a + b;\n",
                encoding="utf-8",
            )
            (ts_root / "packages/web/src/index.ts").write_text(
                "import { add } from '@acme/shared';\nexport const boot = () => add(1, 2);\n",
                encoding="utf-8",
            )
            ts_dag = ephemeral_engine._discover_workspace_package_dag(ts_root)
            ts_impact = ephemeral_engine._build_reverse_file_impact_map({}, repo=ts_root, pkg_dag=ts_dag)
            self.assertNotIn("packages/shared/src/index.ts", ts_impact["packages/web/src/index.ts"])
            self.assertIn("packages/web/src/index.ts", ts_impact["packages/shared/src/index.ts"])

    def test_polyglot_inline_test_and_non_executable_declaration_hunk_exemption(self):
        rust_src = """use std::collections::HashMap;
#[allow(dead_code)]
pub type AliasMap = HashMap<String, i32>;

pub fn classify<'static_lt>(x: i32) -> &'static str {
    let brace_char = '{';
    let raw = r#"fake { brace"#;
    let _ = (brace_char, raw);
    if x > 0 {
        "pos"
    } else {
        "non_pos"
    }
}

pub fn unchanged_anchor() -> i32 {
    7
}

#[cfg(test)]
#[allow(clippy::all)]
mod tests {
    use super::*;
    #[test]
    fn check_pos() {
        let s: &'static str = classify(1);
        if s.is_empty() {
            panic!("empty {{}}");
        }
        assert_eq!(s, "pos");
    }
}
"""
        rs_spans = ephemeral_engine._detect_inline_test_spans(rust_src, "crates/core/src/lib.rs")
        self.assertEqual(rs_spans, [(20, 32)])

        ts_src = """import type { Config } from './types';
export function run(x: number): number {
    return x > 0 ? x : 0;
}
if (import.meta.vitest) {
    const { it, expect } = import.meta.vitest;
    it('runs', () => { expect(run(2)).toBe(2); });
}
"""
        ts_spans = ephemeral_engine._detect_inline_test_spans(ts_src, "src/run.ts")
        self.assertEqual(ts_spans, [(5, 8)])

        zig_src = """pub fn double(x: i32) i32 {
    return x * 2;
}
test "double works" {
    if (double(2) != 4) unreachable;
}
"""
        zig_spans = ephemeral_engine._detect_inline_test_spans(zig_src, "src/math.zig")
        self.assertEqual(zig_spans, [(4, 6)])

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = _init_git_repo(repo)
            rs_file = repo / "src/lib.rs"
            rs_file.parent.mkdir(parents=True)
            rs_file.write_text(
                """pub fn classify<'static_lt>(x: i32) -> &'static str {
    "zero"
}

pub fn unchanged_anchor() -> i32 {
    7
}
""",
                encoding="utf-8",
            )
            py_file = repo / "src/mod_a.py"
            py_file.write_text("def f(x):\n    return x\n", encoding="utf-8")
            _commit_all(repo, env, "base")
            base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()

            rs_file.write_text(rust_src, encoding="utf-8")
            py_file.write_text(
                "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import os\n\ndef f(x):\n    return x\n",
                encoding="utf-8",
            )

            hunks, _ = ephemeral_engine._parse_unified0_diff(repo, base_sha)
            rs_hunks = hunks["src/lib.rs"]
            decl_hunk = next(h for h in rs_hunks if h["cand_start"] == 1)
            prod_hunk = next(h for h in rs_hunks if any('if x > 0' in ln for ln in h["added_lines"]))
            test_hunk = next(h for h in rs_hunks if h["cand_start"] >= 19)
            self.assertFalse(decl_hunk["mutatable"], "纯 use/属性/type 别名 hunk 不应强制要求变异")
            self.assertTrue(prod_hunk["mutatable"], "真实生产控制流 hunk 必须要求变异")
            self.assertFalse(test_hunk["mutatable"], "内联 #[cfg(test)] 块不应强制要求变异")
            self.assertTrue(test_hunk["inline_test_only"])

            py_hunks = hunks["src/mod_a.py"]
            self.assertTrue(all(not h["mutatable"] for h in py_hunks), "纯 import + TYPE_CHECKING hunk 不应强制要求变异")

            branches = ephemeral_engine._extract_production_diff_branches(
                repo, [h for hlist in hunks.values() for h in hlist if h["substantive"]]
            )
            self.assertTrue(all(b["start_line"] < 20 for b in branches), f"内联测试分支不得混入生产分支集: {branches}")
            self.assertGreaterEqual(len(branches), 2)

    def test_in_memory_patch_applier_and_branch_density_convergence(self):
        orig = b"line1\nline2\nline3\nline4\n"
        patch = (
            "diff --git a/a.py b/a.py\n"
            "--- a/a.py\n"
            "+++ b/a.py\n"
            "@@ -1,4 +1,4 @@\n"
            " line1\n"
            "-line2\n"
            "+line2_mut\n"
            " line3\n"
            " line4\n"
        )
        out_bytes, zero_ctx = ephemeral_engine._apply_unified_patch_in_memory(orig, patch)
        self.assertEqual(out_bytes, b"line1\nline2_mut\nline3\nline4\n")
        self.assertFalse(zero_ctx)

        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "m.rs"
            fp.write_text("fn a() {}\n", encoding="utf-8")
            t1 = fp.stat().st_mtime_ns
            ephemeral_engine._bump_file_mtime_monotonic(fp)
            t2 = fp.stat().st_mtime_ns
            ephemeral_engine._bump_file_mtime_monotonic(fp)
            t3 = fp.stat().st_mtime_ns
            self.assertLess(t1, t2)
            self.assertLess(t2, t3)

        req_branches = [{"id": "src/main.rs:10-20:if", "file": "src/main.rs", "start_line": 10, "end_line": 20, "kind": "if"}]
        mutatable_hunks = [{"file": "src/main.rs", "cand_start": 10, "cand_end": 25}]
        raw_muts = []
        for i in range(12):
            is_help = i < 8
            ptxt = (
                f'-#[arg(help = "msg {i}")]\n+#[arg(help = "mut {i}")]\n'
                if is_help
                else f"-if count > {i} {{\n+if count <= {i} {{\n"
            )
            raw_muts.append({
                "id": f"m{i:02d}",
                "file": "src/main.rs",
                "line": 12,
                "touched_lines": [12],
                "patch_text": ptxt,
            })
        kept, pruned = ephemeral_engine._prune_redundant_branch_mutants(
            raw_muts, req_branches, mutatable_hunks, [], {}, {}, max_per_unit=2
        )
        self.assertEqual(len(kept), 2)
        self.assertEqual(pruned, 10)
        self.assertTrue(all("if count" in m["patch_text"] for m in kept), "应优先保留高判别力控制流变异并淘汰 help 文案变异")

    def test_e2e_worker_build_slots_dynamic_jobs_prebuild_reuse_and_nonprod_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            eph_override = root / "eph"
            (repo / "crates/core/src").mkdir(parents=True)
            (repo / "crates/cli/src").mkdir(parents=True)
            env = _init_git_repo(repo)

            (repo / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/*"]\n', encoding="utf-8")
            (repo / "crates/core/Cargo.toml").write_text('[package]\nname = "mcore"\nversion = "0.1.0"\n', encoding="utf-8")
            (repo / "crates/cli/Cargo.toml").write_text(
                '[package]\nname = "mcli"\nversion = "0.1.0"\n[dependencies]\nmcore = { path = "../core" }\n',
                encoding="utf-8",
            )
            (repo / "crates/core/src/lib.rs").write_text(
                "// main doc word in core\npub fn base_offset() -> i32 { 10 }\n", encoding="utf-8"
            )
            (repo / "crates/cli/src/main.rs").write_text(
                "pub fn eval_cli(x: i32) -> i32 {\n    x\n}\n", encoding="utf-8"
            )
            _commit_all(repo, env, "init")

            cdir = repo / "openspec/changes/polyglot-fast"
            cdir.mkdir(parents=True)
            plan = make_valid_v3_plan("polyglot-fast")
            plan.setdefault("f_gates", {})["allowed_roots"] = ["crates"]
            plan["domains"] = [
                {
                    "id": "01-core",
                    "milestone": "core",
                    "responsibility": "基础偏移计算",
                    "depends_on": [],
                    "interface": "mcore.base_offset",
                    "forbidden": "禁止反向依赖 cli",
                    "capability": "core",
                    "design_notes": "单叶聚焦 crates/core/src/lib.rs",
                    "leaves": [{
                        "id": "01.1",
                        "goal": "维护 crates/core/src/lib.rs 中 base_offset",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["crates/core/src/lib.rs"],
                        "weight": 1.0,
                        "verify": "python3 harness/wo_WO-01-core_01_1_verify.py test_core_pos test_core_neg",
                        "anchors": {
                            "pos": ["test_core_pos"],
                            "neg": ["test_core_neg"],
                            "consumer": "crates/cli/src/main.rs#eval_cli",
                        },
                    }],
                },
                {
                    "id": "02-cli",
                    "milestone": "cli",
                    "responsibility": "命令行正数加倍入口",
                    "depends_on": [],
                    "interface": "mcli.eval_cli",
                    "forbidden": "禁止跳过正数守卫",
                    "capability": "cli",
                    "design_notes": "单叶聚焦 crates/cli/src/main.rs",
                    "leaves": [{
                        "id": "02.1",
                        "goal": "实现 crates/cli/src/main.rs 正数加倍分支",
                        "symptom_ids": ["S1"],
                        "depends_on": ["01-core#01.1"],
                        "touches": ["crates/cli/src/main.rs"],
                        "weight": 1.0,
                        "verify": "python3 harness/wo_WO-02-cli_02_1_verify.py test_cli_pos test_cli_neg",
                        "anchors": {
                            "pos": ["test_cli_pos"],
                            "neg": ["test_cli_neg"],
                            "consumer": "crates/cli/src/main.rs#eval_cli",
                        },
                    }],
                },
            ]
            plan["adrs"][0]["leaves"] = ["01-core#01.1", "02-cli#02.1"]
            plan["contracts"] = [
                {
                    "id": "C1",
                    "kind": "MUST",
                    "capability": "core",
                    "domain": "01-core",
                    "title": "基础库常量稳定",
                    "when": "调用 base_offset",
                    "then": "返回基础偏移值",
                    "witness": "test",
                    "leaf": "01-core#01.1",
                    "test": "test_core_pos",
                    "command": "python3 harness/wo_WO-01-core_01_1_verify.py test_core_pos",
                    "red_log": "-",
                    "mutation": "-",
                    "require": "-",
                    "forbid": "-",
                },
                {
                    "id": "C2",
                    "kind": "MUST",
                    "capability": "cli",
                    "domain": "02-cli",
                    "title": "CLI 正数分支加倍",
                    "when": "输入正整数",
                    "then": "返回两倍值",
                    "witness": "test",
                    "leaf": "02-cli#02.1",
                    "test": "test_cli_pos",
                    "command": "python3 harness/wo_WO-02-cli_02_1_verify.py test_cli_pos",
                    "red_log": "-",
                    "mutation": "-",
                    "require": "-",
                    "forbid": "-",
                },
            ]
            plan["architecture"] = {
                "strict_edges": False,
                "modules": [
                    {
                        "id": "mcore",
                        "path_prefix": "crates/core",
                        "role": "基础库",
                        "op": "modify",
                        "leaves": ["01-core#01.1"],
                        "ports": [{"name": "base_offset", "signature": "base_offset() -> i32", "symbols": ["base_offset"], "op": "modify", "breaking": False, "leaves": ["01-core#01.1"]}],
                    },
                    {
                        "id": "mcli",
                        "path_prefix": "crates/cli",
                        "role": "命令行入口",
                        "op": "modify",
                        "leaves": ["02-cli#02.1"],
                        "ports": [{"name": "eval_cli", "signature": "eval_cli(x) -> i32", "symbols": ["eval_cli"], "op": "modify", "breaking": False, "leaves": ["02-cli#02.1"]}],
                    },
                ],
                "edges": [{"from": "mcli", "to": "mcore", "contract": "base_offset", "op": "keep", "reason": "cli calls core", "leaves": []}],
                "forbidden_edges": [],
                "state_ownership": [
                    {
                        "id": "cli_eval_rule",
                        "kind": "authority",
                        "carrier": "crates/cli/src/main.rs#eval_cli",
                        "owner_module": "mcli",
                        "derived_from": "-",
                        "invalidated_by": "-",
                        "rebuilt_by": "-",
                        "op": "modify",
                        "leaves": ["02-cli#02.1"],
                    }
                ],
            }
            plan["core_logic"]["sequences"][0]["participants"] = ["Caller", "mcli", "mcore"]
            plan["core_logic"]["sequences"][0]["shared_prefix"] = [{"from": "Caller", "to": "mcli", "action": "调用 eval_cli"}]
            plan["core_logic"]["sequences"][0]["fork"]["branch_before"] = [{"from": "mcli", "to": "mcore", "action": "原样返回"}]
            plan["core_logic"]["sequences"][0]["fork"]["branch_after"] = [{"from": "mcli", "to": "mcore", "action": "正数加倍返回"}]
            plan["core_logic"]["sequences"][0]["shared_suffix"] = [{"from": "mcli", "to": "Caller", "action": "输出结果"}]
            plan["core_logic"]["sequences"][0]["leaves"] = ["02-cli#02.1"]
            plan["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = ["02-cli#02.1"]
            plan.pop("design_brief", None)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            old_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
            try:
                eph_dir = ephemeral_engine.ephemeral_root_of(repo, "polyglot-fast")
                dirs = ephemeral_engine.ensure_ephemeral_dirs(eph_dir)
                harness = dirs["harness"]
                core_invocations_log = root / "core_verify_calls.log"

                _write_exec(
                    harness / "probe_slice.py",
                    """#!/usr/bin/env python3
import json, sys
out = {
    "symbols": [
        {"id": "crates/core/src/lib.rs:base_offset", "file": "crates/core/src/lib.rs", "start_line": 2, "end_line": 2, "exported": True},
        {"id": "crates/cli/src/main.rs:eval_cli", "file": "crates/cli/src/main.rs", "start_line": 3, "end_line": 9, "exported": True},
    ],
    "call_edges": [["crates/cli/src/main.rs:eval_cli", "crates/core/src/lib.rs:base_offset"]],
    "state_rw": [],
    "entry_roots": ["crates/cli/src/main.rs:eval_cli"],
}
print(json.dumps(out))
""",
                )
                _write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 1, "file": "crates/core/src/lib.rs", "line": 2}]}))\n',
                )
                _write_exec(
                    harness / "symptom_witness.py",
                    """#!/usr/bin/env python3
import os, sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
txt = (repo / "crates/cli/src/main.rs").read_text(encoding="utf-8")
assert "x * 2" in txt, "AssertionError: missing x * 2 behavior"
print("SYMPTOM_GREEN prebuilt=" + os.environ.get("OSMP_MUTANT_PREBUILT", "0"))
""",
                )
                rc_p, _, _ = ephemeral_engine.cmd_probe(cdir, repo_root=repo)
                self.assertEqual(rc_p, 0)
                norm = plan_ir.normalize_plan(plan)
                rc_s, s_lines = ephemeral_engine.sign_v3(
                    cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo
                )
                self.assertEqual(rc_s, 0, "\n".join(s_lines))

                # Candidate edits: prove WO-01 on core first, then edit cli main.rs and prove WO-02
                (repo / "crates/core/src/lib.rs").write_text(
                    "// main doc word in core\npub fn base_offset() -> i32 { 10 }\n", encoding="utf-8"
                )
                cand_cli = """use std::fmt::Display;

pub fn eval_cli(x: i32) -> i32 {
    if x > 0 {
        x * 2
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_cli() {
        assert_eq!(eval_cli(3), 6);
    }
}
"""

                _write_exec(
                    harness / "wo_WO-01-core_01_1_verify.py",
                    f"""#!/usr/bin/env python3
import os
from pathlib import Path
mut_id = os.environ.get("OSMP_MUTANT_ID", "")
if mut_id:
    with open({str(core_invocations_log)!r}, "a", encoding="utf-8") as fp:
        fp.write(mut_id + "\\n")
print("CORE_OK")
""",
                )
                _write_exec(
                    harness / "wo_WO-02-cli_02_1_verify.py",
                    """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
txt = (repo / "crates/cli/src/main.rs").read_text(encoding="utf-8")
if os.environ.get("OSMP_MUTANT_ID"):
    assert os.environ.get("OSMP_MUTANT_PREBUILT") == "1", "AssertionError: prebuild did not run"
    assert os.environ.get("CARGO_INCREMENTAL") == "1", "AssertionError: incremental disabled"
    assert "worker-slots/slot-" in os.environ.get("CARGO_TARGET_DIR", ""), "AssertionError: slot target missing"
    assert int(os.environ.get("OSMP_BUILD_JOBS", "0")) >= 1, "AssertionError: build jobs missing"
    built = Path(os.environ["OSMP_WORKER_BUILD_DIR"]) / "prebuilt_snapshot.txt"
    assert built.is_file() and built.read_text(encoding="utf-8") == txt, "AssertionError: prebuilt artifact mismatch"
assert "x * 2" in txt and "else {\\n        0" in txt, "AssertionError: cli contract violated"
print("CLI_OK")
""",
                )
                _write_exec(
                    harness / "mutant_prebuild.py",
                    """#!/usr/bin/env python3
import os, sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
txt = (repo / "crates/cli/src/main.rs").read_text(encoding="utf-8")
if "SYNTAX_BROKEN_TOKEN" in txt:
    sys.stderr.write("error[E0425]: cannot find value SYNTAX_BROKEN_TOKEN\\n")
    sys.exit(101)
bdir = Path(os.environ["OSMP_WORKER_BUILD_DIR"])
bdir.mkdir(parents=True, exist_ok=True)
(bdir / "prebuilt_snapshot.txt").write_text(txt, encoding="utf-8")
print("PREBUILD_OK")
""",
                )
                rc_d1, d1_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-core_01_1", repo_root=repo)
                self.assertEqual(rc_d1, 0, "\n".join(d1_lines))
                (repo / "crates/cli/src/main.rs").write_text(cand_cli, encoding="utf-8")
                rc_d2, d2_lines, _ = ephemeral_engine.done_v3(cdir, "WO-02-cli_02_1", repo_root=repo)
                self.assertEqual(rc_d2, 0, "\n".join(d2_lines))

                _write_exec(
                    harness / "blind_pbt.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 4, "findings": []}))\n',
                )
                _write_exec(
                    harness / "diff_mutator.py",
                    """#!/usr/bin/env python3
import difflib, json, sys
from pathlib import Path
out_dir = Path(sys.argv[sys.argv.index("--out") + 1])
cand = Path(sys.argv[sys.argv.index("--cand") + 1])
orig = (cand / "crates/cli/src/main.rs").read_text(encoding="utf-8")

def mk(mid, line, old, new):
    mod = orig.replace(old, new, 1)
    diff = "".join(difflib.unified_diff(
        orig.splitlines(keepends=True), mod.splitlines(keepends=True),
        fromfile="a/crates/cli/src/main.rs", tofile="b/crates/cli/src/main.rs", n=1,
    ))
    pf = f"{mid}.patch"
    (out_dir / pf).write_text(diff, encoding="utf-8")
    return {"id": mid, "file": "crates/cli/src/main.rs", "line": line, "patch": pf}

muts = [
    mk("m_use_dummy", 1, "use std::fmt::Display;", "use std::fmt::{Display, Debug};"),
    mk("m_inline_test", 16, "assert_eq!(eval_cli(3), 6);", "assert_eq!(eval_cli(3), 999);"),
    mk("m_compile_err", 5, "x * 2", "SYNTAX_BROKEN_TOKEN"),
    mk("m_branch_if", 5, "x * 2", "x * 3"),
    mk("m_branch_else", 7, "        0", "        -1"),
]
(out_dir / "manifest.json").write_text(json.dumps({"mutants": muts}), encoding="utf-8")
""",
                )

                rc_syn, syn_lines, _ = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc_syn, 0, "\n".join(syn_lines))
                ce = json.loads((cdir / ".osmp/counterexamples.json").read_text(encoding="utf-8"))
                cal = ce["calibration"]
                self.assertEqual(cal["verdict_counts"].get("KILLED"), 2)
                self.assertEqual(cal["verdict_counts"].get("NON_PRODUCTION_TARGET"), 2)
                self.assertEqual(cal["verdict_counts"].get("COMPILE_ERROR"), 1)
                self.assertEqual(cal["mutants_valid"], 2)
                self.assertEqual(cal["mutation_kill_rate"], 1.0)
                self.assertEqual(cal["uncovered_branches"], [])
                self.assertFalse(
                    core_invocations_log.exists(),
                    "叶子包 crates/cli/src/main.rs 的变异绝不应调用上游 crates/core 的验证脚本",
                )
            finally:
                if old_eph is None:
                    os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
                else:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = old_eph


class TestV3AntiReworkHardening(unittest.TestCase):
    """覆盖五层防非逻辑返工加固：探针防呆/按脚本断点复用/pilot早停/osmp reopen+mtime护栏/Token纯格式化豁免/跨语言语法预检/check-harness/冷编译温测。"""

    def test_harness_shell_hygiene_linter_and_static_grep_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_sh = _write_exec(
                root / "wo_bad_verify.sh",
                """#!/usr/bin/env bash
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
output="$(cargo test --lib pool 2>&1)"
printf '%s\\n' "$output"
""",
            )
            errs, warns = ephemeral_engine._lint_harness_script_hygiene(bad_sh, is_verify_script=True)
            self.assertTrue(errs, "set -e 下未保护的 output=\"$(cargo test ...)\" 必须被静态拦截")
            self.assertIn("EMPTY_OUTPUT", errs[0])

            bad_multiline = _write_exec(
                root / "wo_multi_verify.sh",
                """#!/usr/bin/env bash
set -e
res="$(
  pytest -q tests/test_core.py
)"
echo "$res"
""",
            )
            errs_m, _ = ephemeral_engine._lint_harness_script_hygiene(bad_multiline, is_verify_script=True)
            self.assertTrue(errs_m, "多行未保护的 $(pytest ...) 同样必须被拦截")

            good_guarded = _write_exec(
                root / "wo_good_verify.sh",
                """#!/usr/bin/env bash
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
REAL="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$REPO")"
rc=0
output="$(cargo test --lib pool 2>&1)" || rc=$?
printf '%s\\n' "$output"
exit "$rc"
""",
            )
            errs_g, warns_g = ephemeral_engine._lint_harness_script_hygiene(good_guarded, is_verify_script=True)
            self.assertEqual(errs_g, [], f"带 || rc=$? 保护与良性路径捕获不得误报: {errs_g}")
            self.assertEqual(warns_g, [])

            good_set_plus_e = _write_exec(
                root / "wo_pluse_verify.sh",
                """#!/usr/bin/env bash
set -euo pipefail
set +e
output="$(go test ./... 2>&1)"
rc=$?
set -e
printf '%s\\n' "$output"
exit "$rc"
""",
            )
            errs_pe, _ = ephemeral_engine._lint_harness_script_hygiene(good_set_plus_e, is_verify_script=True)
            self.assertEqual(errs_pe, [], f"set +e 保护段不得误报: {errs_pe}")

            brittle_grep = _write_exec(
                root / "wo_grep_only_verify.sh",
                """#!/usr/bin/env bash
set -euo pipefail
grep -q "write_bytes_atomic_0600" "$2/src/vault.rs"
echo "ok"
""",
            )
            errs_br, warns_br = ephemeral_engine._lint_harness_script_hygiene(brittle_grep, is_verify_script=True)
            self.assertEqual(errs_br, [])
            self.assertTrue(warns_br, "仅静态 grep 源码而不执行代码的验证脚本应给出脆锚非阻断提示")

    def test_token_reformat_only_hunk_exemption_and_brace_syntax_precheck(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "src").mkdir(parents=True)
            env = _init_git_repo(repo)
            rs_path = repo / "src/client.rs"
            rs_path.write_text(
                """pub fn fetch(client: &Client, url: &str, fast: bool) -> i32 {
    let a = client.request(url, Duration::from_secs(15));
    let b = client.request(url, Duration::from_secs(10));
    if fast { a } else { b }
}
""",
                encoding="utf-8",
            )
            _commit_all(repo, env, "base")
            base_sha = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=repo, env=env, check=True, capture_output=True, text=True
            ).stdout.strip()

            # 第 1 处仅 rustfmt 折行 + 尾逗号（纯格式化，无语义变更）；第 2 处真实修改超时数字 10 -> 20
            rs_path.write_text(
                """pub fn fetch(client: &Client, url: &str, fast: bool) -> i32 {
    let a = client
        .request(
            url,
            Duration::from_secs(15),
        );
    let b = client
        .request(
            url,
            Duration::from_secs(20),
        );
    if fast { a } else { b }
}
""",
                encoding="utf-8",
            )
            hunks, _ = ephemeral_engine._parse_unified0_diff(repo, base_sha)
            rs_hunks = hunks["src/client.rs"]
            reformat_hunks = [h for h in rs_hunks if any("from_secs(15)" in ln for ln in h["added_lines"])]
            real_hunks = [h for h in rs_hunks if any("from_secs(20)" in ln for ln in h["added_lines"])]
            self.assertTrue(reformat_hunks)
            self.assertTrue(real_hunks)
            # 当单条语句被折行且同时与真实编辑分属不同 hunk 时，纯折行 hunk 豁免，真实修改 10->20 必保 mutatable=True
            self.assertTrue(any(h["mutatable"] for h in real_hunks), f"真实修改 10->20 绝不得豁免: {rs_hunks}")

            # 独立验证纯折行（仅改动 a 语句格式，未改 b）时全部 hunk 均标 reformat_only=True 且 mutatable=False
            rs_path.write_text(
                """pub fn fetch(client: &Client, url: &str, fast: bool) -> i32 {
    let a = client
        .request(
            url,
            Duration::from_secs(15),
        );
    let b = client.request(url, Duration::from_secs(10));
    if fast { a } else { b }
}
""",
                encoding="utf-8",
            )
            pure_hunks, _ = ephemeral_engine._parse_unified0_diff(repo, base_sha)
            self.assertTrue(pure_hunks["src/client.rs"])
            self.assertTrue(
                all(h.get("reformat_only") and not h.get("mutatable") for h in pure_hunks["src/client.rs"]),
                f"纯 rustfmt 折行与尾逗号 hunk 应全部标为 reformat_only 豁免: {pure_hunks['src/client.rs']}",
            )

        # 跨语言花括号系语法结构预检：Rust if/while let 混用 ||、未配平括号与合法闭包/生命周期免误报
        bad_rust_if_let = (
            b"fn f(xs: &[i32], opt: Option<i32>) -> bool {\n"
            b"    if xs.iter().any(|x| { *x > 0 }) && let Some(v) = opt || v > 1 {\n"
            b"        return true;\n"
            b"    }\n"
            b"    false\n"
            b"}\n"
        )
        ok_bad, err_bad = ephemeral_engine._check_mutated_bytes_syntax(bad_rust_if_let, "src/engine.rs")
        self.assertFalse(ok_bad, "Rust if ... && let ... || 非法条件头必须在预检阶段拦下")
        self.assertIn("COMPILE_ERROR", err_bad)

        good_rust = (
            b"fn g<'a>(s: &'a str, xs: &[i32], opt: Option<i32>) -> bool {\n"
            b"    let raw = r#\"if let Some(x) = y || z {\"#;\n"
            b"    if xs.iter().any(|x| *x > 0 || *x < -5) && let Some(v) = opt && v > 0 {\n"
            b"        return s.len() > raw.len();\n"
            b"    }\n"
            b"    false\n"
            b"}\n"
        )
        ok_good, err_good = ephemeral_engine._check_mutated_bytes_syntax(good_rust, "src/engine.rs")
        self.assertTrue(ok_good, f"合法 Rust 生命周期、原始字符串与闭包内 || 不得误报: {err_good}")

        bad_ts = b"export function run(x: number): number {\n  if (x > 0 {\n    return x;\n  }\n}\n"
        ok_ts, err_ts = ephemeral_engine._check_mutated_bytes_syntax(bad_ts, "src/app.ts")
        self.assertFalse(ok_ts, "TypeScript 未配平括号必须被结构语法预检拦截")
        self.assertIn("COMPILE_ERROR", err_ts)

    def _make_two_wo_plan(self, change: str, dom1: tuple, dom2: tuple, dep_second_on_first: bool = False) -> dict:
        d1_id, d1_file, d1_sym, d1_wo = dom1
        d2_id, d2_file, d2_sym, d2_wo = dom2
        l1 = f"{d1_id}#01.1"
        l2 = f"{d2_id}#02.1"
        plan = make_valid_v3_plan(change)
        plan.setdefault("f_gates", {})["allowed_roots"] = ["src"]
        plan["domains"] = [
            {
                "id": d1_id,
                "milestone": d1_id,
                "responsibility": f"模块 {d1_id}",
                "depends_on": [],
                "interface": f"{d1_file}#{d1_sym}",
                "forbidden": "禁止越界写面",
                "capability": d1_id,
                "design_notes": f"单叶维护 {d1_file}",
                "leaves": [{
                    "id": "01.1",
                    "goal": f"更新 {d1_file} 中 {d1_sym}",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": [d1_file],
                    "weight": 1.0,
                    "verify": f"python3 harness/wo_{d1_wo}_verify.py test_1_pos test_1_neg",
                    "anchors": {"pos": ["test_1_pos"], "neg": ["test_1_neg"], "consumer": f"{d2_file}#{d2_sym}"},
                }],
            },
            {
                "id": d2_id,
                "milestone": d2_id,
                "responsibility": f"模块 {d2_id}",
                "depends_on": [],
                "interface": f"{d2_file}#{d2_sym}",
                "forbidden": "禁止越界写面",
                "capability": d2_id,
                "design_notes": f"单叶维护 {d2_file}",
                "leaves": [{
                    "id": "02.1",
                    "goal": f"更新 {d2_file} 中 {d2_sym}",
                    "symptom_ids": ["S1"],
                    "depends_on": [l1] if dep_second_on_first else [],
                    "touches": [d2_file],
                    "weight": 1.0,
                    "verify": f"python3 harness/wo_{d2_wo}_verify.py test_2_pos test_2_neg",
                    "anchors": {"pos": ["test_2_pos"], "neg": ["test_2_neg"], "consumer": f"{d2_file}#{d2_sym}"},
                }],
            },
        ]
        plan["adrs"][0]["leaves"] = [l1, l2]
        plan["contracts"] = [
            {
                "id": "C1", "kind": "MUST", "capability": d1_id, "domain": d1_id,
                "title": "模块1行为稳定", "when": f"调用 {d1_sym}", "then": "返回期望结果",
                "witness": "test", "leaf": l1, "test": "test_1_pos",
                "command": f"python3 harness/wo_{d1_wo}_verify.py test_1_pos",
                "red_log": "-", "mutation": "-", "require": "-", "forbid": "-",
            },
            {
                "id": "C2", "kind": "MUST", "capability": d2_id, "domain": d2_id,
                "title": "模块2行为稳定", "when": f"调用 {d2_sym}", "then": "返回期望结果",
                "witness": "test", "leaf": l2, "test": "test_2_pos",
                "command": f"python3 harness/wo_{d2_wo}_verify.py test_2_pos",
                "red_log": "-", "mutation": "-", "require": "-", "forbid": "-",
            },
        ]
        plan["architecture"] = {
            "strict_edges": False,
            "modules": [
                {
                    "id": "m1", "path_prefix": d1_file, "role": "模块1", "op": "modify", "leaves": [l1],
                    "ports": [{"name": d1_sym, "signature": f"{d1_sym}()", "symbols": [d1_sym], "op": "modify", "breaking": False, "leaves": [l1]}],
                },
                {
                    "id": "m2", "path_prefix": d2_file, "role": "模块2", "op": "modify", "leaves": [l2],
                    "ports": [{"name": d2_sym, "signature": f"{d2_sym}()", "symbols": [d2_sym], "op": "modify", "breaking": False, "leaves": [l2]}],
                },
            ],
            "edges": [{"from": "m2", "to": "m1", "contract": d1_sym, "op": "keep", "reason": "call", "leaves": []}] if dep_second_on_first else [],
            "forbidden_edges": [],
            "state_ownership": [
                {
                    "id": "s1", "kind": "authority", "carrier": f"{d1_file}#{d1_sym}", "owner_module": "m1",
                    "derived_from": "-", "invalidated_by": "-", "rebuilt_by": "-", "op": "modify", "leaves": [l1],
                }
            ],
        }
        plan["core_logic"]["sequences"][0]["participants"] = ["Caller", "m2", "m1"]
        plan["core_logic"]["sequences"][0]["shared_prefix"] = [{"from": "Caller", "to": "m2", "action": f"调用 {d2_sym}"}]
        plan["core_logic"]["sequences"][0]["fork"]["branch_before"] = [{"from": "m2", "to": "m1", "action": "旧逻辑"}]
        plan["core_logic"]["sequences"][0]["fork"]["branch_after"] = [{"from": "m2", "to": "m1", "action": "新逻辑"}]
        plan["core_logic"]["sequences"][0]["shared_suffix"] = [{"from": "m2", "to": "Caller", "action": "返回结果"}]
        plan["core_logic"]["sequences"][0]["leaves"] = [l1, l2]
        plan["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = [l1, l2]
        plan.pop("design_brief", None)
        return plan

    def test_e2e_reopen_cascade_mtime_guard_and_cold_compile_warm_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            eph_override = root / "eph"
            (repo / "src").mkdir(parents=True)
            env = _init_git_repo(repo)
            (repo / "src/base.py").write_text("def base_val():\n    return 1\n", encoding="utf-8")
            (repo / "src/leaf.py").write_text("from src.base import base_val\ndef leaf_val():\n    return base_val()\n", encoding="utf-8")
            _commit_all(repo, env, "init")

            cdir = repo / "openspec/changes/reopen-test"
            cdir.mkdir(parents=True)
            plan = self._make_two_wo_plan(
                "reopen-test",
                ("01-base", "src/base.py", "base_val", "WO-01-base_01_1"),
                ("02-leaf", "src/leaf.py", "leaf_val", "WO-02-leaf_02_1"),
                dep_second_on_first=True,
            )
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            old_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            old_budget = os.environ.get("OSMP_WO_VERIFY_MAX_SEC")
            old_warm = os.environ.get("OSMP_WO_VERIFY_WARM_RETRY")
            try:
                os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
                eph_root = ephemeral_engine.ephemeral_root_of(repo, "reopen-test")
                harness = eph_root / "harness"
                harness.mkdir(parents=True, exist_ok=True)
                _write_exec(
                    harness / "probe_slice.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"symbols": [{"id": "src/base.py:base_val", "file": "src/base.py", "start_line": 1, "end_line": 2, "exported": True}, {"id": "src/leaf.py:leaf_val", "file": "src/leaf.py", "start_line": 2, "end_line": 3, "exported": True}], "call_edges": [["src/leaf.py:leaf_val", "src/base.py:base_val"]], "state_rw": [], "entry_roots": ["src/leaf.py:leaf_val"]}))\n',
                )
                _write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 1, "file": "src/base.py", "line": 1}]}))\n',
                )
                _write_exec(
                    harness / "symptom_witness.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\nrepo = Path(sys.argv[sys.argv.index("--repo") + 1])\nassert "return 2" in (repo / "src/base.py").read_text(encoding="utf-8")\nprint("SYM_OK")\n',
                )
                self.assertEqual(ephemeral_engine.cmd_probe(cdir, repo_root=repo)[0], 0)
                norm = plan_ir.normalize_plan(plan)
                self.assertEqual(
                    ephemeral_engine.sign_v3(cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo)[0],
                    0,
                )

                # 1) done_v3 拒绝 set -e 裸捕获 Shell 探针
                (repo / "src/base.py").write_text("def base_val():\n    return 2\n", encoding="utf-8")
                bad_v = _write_exec(
                    harness / "wo_WO-01-base_01_1_verify.sh",
                    '#!/usr/bin/env bash\nset -euo pipefail\nout="$(python3 -m unittest discover)"\necho "$out"\n',
                )
                rc_bad_sh, bad_sh_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-base_01_1", repo_root=repo)
                self.assertNotEqual(rc_bad_sh, 0)
                self.assertIn("EMPTY_OUTPUT", "\n".join(bad_sh_lines))
                bad_v.unlink()

                # 2) 冷编译宽限二次温测：首次 1.5s 超 1.2s 预算，二次热态 0.01s 达标即放行并记热态耗时
                cold_marker = root / "cold.ran"
                _write_exec(
                    harness / "wo_WO-01-base_01_1_verify.py",
                    f"""#!/usr/bin/env python3
import time
from pathlib import Path
mk = Path({str(cold_marker)!r})
if not mk.exists():
    mk.write_text("1", encoding="utf-8")
    time.sleep(1.5)
else:
    time.sleep(0.01)
print("BASE_WARM_OK")
""",
                )
                os.environ["OSMP_WO_VERIFY_MAX_SEC"] = "1.2"
                os.environ["OSMP_WO_VERIFY_WARM_RETRY"] = "1"
                rc_warm, warm_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-base_01_1", repo_root=repo)
                self.assertEqual(rc_warm, 0, "\n".join(warm_lines))
                self.assertTrue(any("冷编译宽限重测通过" in ln for ln in warm_lines), warm_lines)
                rec1 = json.loads((cdir / ".osmp/proven/WO-01-base_01_1.json").read_text(encoding="utf-8"))
                self.assertLessEqual(rec1["verify_elapsed_sec"], 1.2)
                os.environ.pop("OSMP_WO_VERIFY_MAX_SEC", None)
                os.environ.pop("OSMP_WO_VERIFY_WARM_RETRY", None)

                # 证明下游 WO-02
                (repo / "src/leaf.py").write_text(
                    "from src.base import base_val\ndef leaf_val():\n    return base_val() * 3\n", encoding="utf-8"
                )
                _write_exec(
                    harness / "wo_WO-02-leaf_02_1_verify.py",
                    """#!/usr/bin/env python3
import sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
sys.path.insert(0, str(repo))
import importlib
import src.base as b
import src.leaf as lf
importlib.reload(b)
importlib.reload(lf)
assert lf.leaf_val() >= 6
print("LEAF_OK")
""",
                )
                self.assertEqual(ephemeral_engine.done_v3(cdir, "WO-02-leaf_02_1", repo_root=repo)[0], 0)

                # 3) 事务化 osmp reopen --cascade：冻结下游 src/leaf.py 哈希，重修上游免误报 R17，篡改冻结文件仍硬拦 R17
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc_re = osmp.main(["reopen", str(cdir), "--order", "WO-01-base_01_1", "--cascade", "--repo", str(repo)])
                re_out = buf.getvalue()
                self.assertEqual(rc_re, 0, re_out)
                self.assertIn("REOPEN: OK", re_out)
                self.assertIn("CASCADE_ORDERS: WO-02-leaf_02_1", re_out)
                self.assertFalse((cdir / ".osmp/proven/WO-01-base_01_1.json").exists())
                self.assertFalse((cdir / ".osmp/proven/WO-02-leaf_02_1.json").exists())
                self.assertTrue((cdir / ".osmp/reopen_preserved_hashes.json").is_file())

                # 上游直接修改并交单（此时 src/leaf.py 仍带着下游修改留在盘上，绝不触发 R17）
                (repo / "src/base.py").write_text("def base_val():\n    return 2 + 0\n", encoding="utf-8")
                rc_up, up_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-base_01_1", repo_root=repo)
                self.assertEqual(rc_up, 0, f"reopen --cascade 后上游交单不得因冻结下游误报 R17: {up_lines}")

                # 4) 模拟 cp -p 还原导致内容变化但 mtime 倒退，done_v3 mtime-guard 必须自动抬升 mtime 并清冻结表
                leaf_fp = repo / "src/leaf.py"
                old_mtime_ns = leaf_fp.stat().st_mtime_ns
                leaf_fp.write_text(
                    "from src.base import base_val\ndef leaf_val():\n    return base_val() * 4\n", encoding="utf-8"
                )
                stale_ns = old_mtime_ns - 10_000_000_000
                os.utime(leaf_fp, ns=(stale_ns, stale_ns))
                rc_dn, dn_lines, _ = ephemeral_engine.done_v3(cdir, "WO-02-leaf_02_1", repo_root=repo)
                self.assertEqual(rc_dn, 0, "\n".join(dn_lines))
                self.assertGreater(leaf_fp.stat().st_mtime_ns, old_mtime_ns, "mtime-guard 必须单调抬升倒退的 mtime")
                self.assertTrue(any("mtime保护刷新" in ln for ln in dn_lines), dn_lines)
                self.assertFalse(
                    (cdir / ".osmp/reopen_preserved_hashes.json").exists(),
                    "下游重新落账后应自动清理已解除冻结的哈希记录",
                )
            finally:
                for k, v in (
                    ("OSMP_EPHEMERAL_ROOT", old_eph),
                    ("OSMP_WO_VERIFY_MAX_SEC", old_budget),
                    ("OSMP_WO_VERIFY_WARM_RETRY", old_warm),
                ):
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_e2e_check_harness_zero_fuse_granular_checkpoint_and_pilot_hygiene(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            eph_override = root / "eph"
            (repo / "src").mkdir(parents=True)
            env = _init_git_repo(repo)
            (repo / "src/a.py").write_text("def fa(x):\n    return x\n", encoding="utf-8")
            (repo / "src/b.py").write_text("def fb(x):\n    return x\n", encoding="utf-8")
            _commit_all(repo, env, "init")

            cdir = repo / "openspec/changes/granular-ckpt"
            cdir.mkdir(parents=True)
            plan = self._make_two_wo_plan(
                "granular-ckpt",
                ("01-a", "src/a.py", "fa", "WO-01-a_01_1"),
                ("02-b", "src/b.py", "fb", "WO-02-b_02_1"),
                dep_second_on_first=False,
            )
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            old_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            try:
                os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
                eph_root = ephemeral_engine.ephemeral_root_of(repo, "granular-ckpt")
                harness = eph_root / "harness"
                harness.mkdir(parents=True, exist_ok=True)
                _write_exec(
                    harness / "probe_slice.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"symbols": [{"id": "src/a.py:fa", "file": "src/a.py", "start_line": 1, "end_line": 3, "exported": True}, {"id": "src/b.py:fb", "file": "src/b.py", "start_line": 1, "end_line": 3, "exported": True}], "call_edges": [], "state_rw": [], "entry_roots": ["src/a.py:fa", "src/b.py:fb"]}))\n',
                )
                _write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 1, "file": "src/a.py", "line": 1}]}))\n',
                )
                _write_exec(
                    harness / "symptom_witness.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\nrepo = Path(sys.argv[sys.argv.index("--repo") + 1])\nassert "+ 10" in (repo / "src/a.py").read_text(encoding="utf-8")\nprint("SYM_OK")\n',
                )
                self.assertEqual(ephemeral_engine.cmd_probe(cdir, repo_root=repo)[0], 0)
                norm = plan_ir.normalize_plan(plan)
                self.assertEqual(
                    ephemeral_engine.sign_v3(cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo)[0],
                    0,
                )

                (repo / "src/a.py").write_text("def fa(x):\n    y = x + 10\n    return y + 1\n", encoding="utf-8")
                (repo / "src/b.py").write_text("def fb(x):\n    y = x + 20\n    return y + 2\n", encoding="utf-8")

                _write_exec(
                    harness / "wo_WO-01-a_01_1_verify.py",
                    """#!/usr/bin/env python3
import sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
ns = {}
exec((repo / "src/a.py").read_text(encoding="utf-8"), ns)
assert ns["fa"](1) == 12
print("A_OK")
""",
                )
                # 故意让 wo_b 在变异失败时无输出直接 exit(1)（模拟运行期产生 EMPTY_OUTPUT）
                _write_exec(
                    harness / "wo_WO-02-b_02_1_verify.py",
                    """#!/usr/bin/env python3
import sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
ns = {}
exec((repo / "src/b.py").read_text(encoding="utf-8"), ns)
if ns["fb"](1) != 23:
    sys.exit(1)
print("B_OK")
""",
                )
                self.assertEqual(ephemeral_engine.done_v3(cdir, "WO-01-a_01_1", repo_root=repo)[0], 0)
                self.assertEqual(ephemeral_engine.done_v3(cdir, "WO-02-b_02_1", repo_root=repo)[0], 0)

                _write_exec(
                    harness / "blind_pbt.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "findings": []}))\n',
                )
                # 1) osmp check-harness 零熔断预检先拦下含语法错误的 diff_mutator，且不累计熔断次数
                _write_exec(
                    harness / "diff_mutator.py",
                    """#!/usr/bin/env python3
import json, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "m1.patch").write_text("--- a/src/a.py\\n+++ b/src/a.py\\n@@ -2,1 +2,1 @@\\n-    y = x + 10\\n+    y = (x + 10\\n", encoding="utf-8")
(out / "manifest.json").write_text(json.dumps({"mutants": [{"id": "m1", "file": "src/a.py", "line": 2, "patch": "m1.patch"}]}), encoding="utf-8")
""",
                )
                buf_bad = io.StringIO()
                with contextlib.redirect_stdout(buf_bad):
                    rc_chk_bad = osmp.main(["check-harness", str(cdir), "--repo", str(repo)])
                self.assertEqual(rc_chk_bad, 1, buf_bad.getvalue())
                self.assertIn("CHECK_HARNESS: FAILED", buf_bad.getvalue())
                self.assertIn("COMPILE_ERROR", buf_bad.getvalue())
                self.assertEqual(ephemeral_engine.consecutive_failures(cdir), (None, 0), "check-harness 严禁消耗熔断次数")

                # 修复 diff_mutator 覆盖 a.py(2个) 与 b.py(2个)
                _write_exec(
                    harness / "diff_mutator.py",
                    """#!/usr/bin/env python3
import json, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
specs = [
    ("ma1", "src/a.py", 2, "    y = x + 10", "    y = x + 11"),
    ("ma2", "src/a.py", 3, "    return y + 1", "    return y + 9"),
    ("mb1", "src/b.py", 2, "    y = x + 20", "    y = x + 21"),
    ("mb2", "src/b.py", 3, "    return y + 2", "    return y + 9"),
]
muts = []
for mid, rel, lno, old, new in specs:
    (out / f"{mid}.patch").write_text(f"--- a/{rel}\\n+++ b/{rel}\\n@@ -{lno},1 +{lno},1 @@\\n-{old}\\n+{new}\\n", encoding="utf-8")
    muts.append({"id": mid, "file": rel, "line": lno, "patch": f"{mid}.patch"})
(out / "manifest.json").write_text(json.dumps({"mutants": muts}), encoding="utf-8")
""",
                )
                buf_ok = io.StringIO()
                with contextlib.redirect_stdout(buf_ok):
                    rc_chk_ok = osmp.main(["check-harness", str(cdir), "--repo", str(repo)])
                self.assertEqual(rc_chk_ok, 0, buf_ok.getvalue())
                self.assertIn("CHECK_HARNESS: OK", buf_ok.getvalue())

                # 2) --pilot 2 分层抽样（1个 a.py KILLED + 1个 b.py EMPTY_OUTPUT）：零熔断早停并保存断点
                rc_p, _, out_p = ephemeral_engine.cmd_synth(cdir, repo_root=repo, pilot_count=2)
                self.assertEqual(rc_p, 1, out_p)
                self.assertIn("SYNTH: PILOT_HYGIENE_FAILED", out_p)
                self.assertIn("EMPTY_OUTPUT=1", out_p)
                self.assertIn("ANOMALY_TRIAGE:", out_p)
                self.assertIn("HYGIENE_PRESCRIPTION[EMPTY_OUTPUT]:", out_p)
                self.assertEqual(ephemeral_engine.consecutive_failures(cdir), (None, 0), "pilot 卫生早停不得消耗熔断次数")

                # 3) 仅修复 wo_b_verify（不改 wo_a_verify 与 symptom_witness）：全量 synth 须无损复用 a.py 已击杀断点并重跑 b.py
                _write_exec(
                    harness / "wo_WO-02-b_02_1_verify.py",
                    """#!/usr/bin/env python3
import sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1])
ns = {}
exec((repo / "src/b.py").read_text(encoding="utf-8"), ns)
assert ns["fb"](1) == 23, "AssertionError: fb mismatch"
print("B_OK")
""",
                )
                rc_full, full_lines, full_out = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc_full, 0, f"{full_lines}\n{full_out}")
                ce = json.loads((cdir / ".osmp/counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce["calibration"]["mutants_killed"], 4)
                self.assertEqual(
                    ce["calibration"]["synth_checkpoint_reused"],
                    1,
                    "修复单个 wo_b_verify 时必须无损复用未变脚本 wo_a_verify 已击杀的 1 个断点，且重算 EMPTY_OUTPUT 样本",
                )
            finally:
                if old_eph is None:
                    os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
                else:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = old_eph


if __name__ == "__main__":
    unittest.main()
