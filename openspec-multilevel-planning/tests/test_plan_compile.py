"""Plan IR 向下物理层单向确定性编译器测试（02.2 [C32]）。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load_plan_compile():
    try:
        import plan_compile
        return plan_compile
    except ImportError as exc:
        raise AssertionError(f"plan_compile 尚未实现: {exc}")


def make_compile_repo(tmp: str):
    repo = Path(tmp) / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    change = repo / "openspec" / "changes" / "comp-demo"
    change.mkdir(parents=True)
    (repo / "pkg" / "store.py").write_text("class StorePort:\n    pass\n", encoding="utf-8")
    (repo / "pkg" / "service.py").write_text(
        "class OrderService:\n"
        "    def submit(self, x):\n"
        "        if x is None:\n"
        "            raise ValueError('nil')\n"
        "        return x\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_service.py").write_text(
        "import unittest\nfrom pkg.service import OrderService\n\n"
        "class TestService(unittest.TestCase):\n"
        "    def test_submit_ok(self):\n"
        "        self.assertEqual(OrderService().submit('a'), 'a')\n"
        "    def test_submit_nil(self):\n"
        "        with self.assertRaises(ValueError):\n"
        "            OrderService().submit(None)\n",
        encoding="utf-8",
    )
    plan = {
        "change": "comp-demo",
        "why": "单向编译生成 OpenSpec 四件套并防手改漂移",
        "symptom": {
            "user_quotes": [{"id": "S1", "quote": "手工同步多份规划文档易漏项漂移"}],
            "anchor_test": {
                "command": "python3 -m unittest tests.test_service.TestService.test_submit_ok -v",
                "test_cases": ["test_submit_ok"],
                "red_log": "acceptance/red/day1.log",
            },
            "must_answer_no": {
                "question": "若全部编译通过，是否仍可能保留手改未证勾选或漂移规格？",
                "answer": "不会——所有勾选仅从台账派生且编译清单 SHA-256 拦截任何人工篡改。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "单向编译 Plan IR v2 至物理设计文档与投影表",
                "decision": "从 Plan IR v2 确定性编译 ADR、端口、状态主权与双核心逻辑入 design.md 与 derived.tsv。",
                "rejected_alternatives": [
                    {
                        "option": "继续手工双维护 design.md 与 derived.tsv",
                        "reason": "手工双维护必然导致文档与真源脱节漂移。",
                    }
                ],
                "tradeoff": "增加一次编译器执行步骤，换取零漂移与完整审阅可视化。",
                "high_risk": True,
                "leaves": ["01-svc#01.1"],
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": [
                {
                    "id": "svc",
                    "path_prefix": "pkg/service.py",
                    "role": "核心服务",
                    "op": "modify",
                    "leaves": ["01-svc#01.1"],
                    "ports": [
                        {
                            "name": "order_submit_port",
                            "signature": "OrderService.submit(x: str) -> str",
                            "symbols": ["OrderService"],
                            "op": "modify",
                            "breaking": False,
                            "leaves": ["01-svc#01.1"],
                        }
                    ],
                },
                {
                    "id": "repo_store",
                    "path_prefix": "pkg/store.py",
                    "role": "权威存储抽象",
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "store_port",
                            "signature": "StorePort",
                            "symbols": ["StorePort"],
                            "op": "keep",
                            "breaking": False,
                            "leaves": [],
                        }
                    ],
                },
            ],
            "edges": [
                {
                    "from": "svc",
                    "to": "repo_store",
                    "contract": "store_port",
                    "op": "keep",
                    "reason": "核心服务委托权威存储",
                    "leaves": [],
                }
            ],
            "forbidden_edges": [],
            "state_ownership": [
                {
                    "id": "order_authority",
                    "kind": "authority",
                    "carrier": "OrderStore",
                    "owner_module": "repo_store",
                    "derived_from": "-",
                    "invalidated_by": "-",
                    "rebuilt_by": "-",
                    "op": "keep",
                    "leaves": [],
                },
                {
                    "id": "order_submit_view",
                    "kind": "projection",
                    "carrier": "OrderService",
                    "owner_module": "svc",
                    "derived_from": "order_authority",
                    "invalidated_by": "submit 新提交触发投影失效",
                    "rebuilt_by": "OrderService 按权威状态重建视图",
                    "op": "modify",
                    "leaves": ["01-svc#01.1"],
                },
            ],
        },
        "core_logic": {
            "sequences": [
                {
                    "id": "SEQ-SUBMIT",
                    "title": "订单提交校验控制流分叉",
                    "participants": ["Client", "svc"],
                    "shared_prefix": [
                        {"from": "Client", "to": "svc", "action": "调用 OrderService.submit(x)"}
                    ],
                    "fork": {
                        "divergence_point": "空输入校验分支处理",
                        "guard_before": "v1 静默透传 None",
                        "branch_before": [
                            {"from": "svc", "to": "Client", "action": "返回 None 导致下游崩溃", "note": "无校验"}
                        ],
                        "guard_after": "v2 显式校验非空",
                        "branch_after": [
                            {"from": "svc", "to": "Client", "action": "抛出 ValueError('nil')", "note": "尽早失败"}
                        ],
                        "equivalence": "behavioral_change",
                    },
                    "shared_suffix": [
                        {"from": "svc", "to": "Client", "action": "返回提交结果"}
                    ],
                    "leaves": ["01-svc#01.1"],
                }
            ],
            "state_machines": [
                {
                    "id": "SM-ORDER",
                    "title": "订单提交状态机",
                    "states": ["DRAFT", "SUBMITTED"],
                    "invariants": ["非空订单方可进入 SUBMITTED"],
                    "transitions": [
                        {
                            "id": "T-SUBMIT",
                            "from_state": "DRAFT",
                            "to_state": "SUBMITTED",
                            "event": "OrderService.submit(x)",
                            "guard": "x is not None",
                            "action": "校验通过并返回提交值",
                            "op": "modify",
                            "failure_post": {
                                "disk": "异常时不落盘半成品订单",
                                "memory": "抛 ValueError 且不污染内存集合",
                                "retry": "传入非空输入重新调用幂等成功",
                            },
                            "leaves": ["01-svc#01.1"],
                        }
                    ],
                }
            ],
        },
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "capability": "gates",
                "domain": "01-svc",
                "title": "订单提交校验非空",
                "when": "调用 OrderService.submit 提交有效与空输入",
                "then": "有效输入原样返回且 None 抛 ValueError",
                "witness": "test",
                "leaf": "01-svc#01.1",
                "test": "test_submit_ok",
                "command": "python3 -m unittest tests.test_service.TestService.test_submit_ok tests.test_service.TestService.test_submit_nil -v",
                "red_log": "acceptance/red/C1.log",
                "mutation": "acceptance/mutations/C1.diff",
                "require": "-",
                "forbid": "-",
            }
        ],
        "domains": [
            {
                "id": "01-svc",
                "milestone": "M1: 核心提交服务",
                "responsibility": "实现订单提交与空输入防护",
                "depends_on": [],
                "interface": "pkg.service.OrderService",
                "forbidden": "禁止静默吞掉 None",
                "capability": "gates",
                "design_notes": "单叶闭环核验。",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "实现订单提交与空值拒绝",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["pkg/service.py", "tests/test_service.py"],
                        "verify": "python3 -m unittest tests.test_service.TestService.test_submit_ok tests.test_service.TestService.test_submit_nil -v",
                        "anchors": {
                            "pos": ["test_submit_ok"],
                            "neg": ["test_submit_nil"],
                            "consumer": "pkg/service.py#OrderService",
                        },
                    }
                ],
            }
        ],
        "f_gates": {"allowed_roots": ["openspec", "pkg", "tests"]},
    }
    (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return repo, change


class TestPlanCompile(unittest.TestCase):
    def test_compiles_adr_arch_delta_state_ownership_and_core_logic_into_design(self):
        plan_compile = load_plan_compile()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change = make_compile_repo(tmp)
            rc, lines = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc, 0, "\n".join(lines))

            design_md = (change / "design.md").read_text(encoding="utf-8")
            self.assertNotIn("单一真源契约与门禁约束", design_md)
            for expected in (
                "ADR-1",
                "单向编译 Plan IR v2 至物理设计文档与投影表",
                "OrderService.submit(x: str) -> str",
                "order_authority",
                "order_submit_view",
                "authority",
                "projection",
                "空输入校验分支处理",
                "异常时不落盘半成品订单",
                "抛 ValueError 且不污染内存集合",
                "传入非空输入重新调用幂等成功",
            ):
                self.assertIn(expected, design_md)

            top_derived = (change / "acceptance" / "derived.tsv").read_text(encoding="utf-8")
            dom_derived = (change / "changes" / "01-svc" / "acceptance" / "derived.tsv").read_text(encoding="utf-8")
            self.assertIn("order_submit_view\torder_authority\tsubmit\tOrderService\tpkg/service.py", top_derived)
            self.assertIn("order_submit_view\torder_authority\tsubmit\tOrderService\tpkg/service.py", dom_derived)

            clo = subprocess.run(
                ["bash", str(SCRIPTS / "validate.sh"), "closure", str(change)],
                cwd=repo, capture_output=True, text=True,
            )
            self.assertEqual(clo.returncode, 0, clo.stdout + clo.stderr)

    def test_compile_passes_validate_review_and_preserves_proven_checkboxes(self):
        plan_compile = load_plan_compile()
        import witness

        with tempfile.TemporaryDirectory() as tmp:
            repo, change = make_compile_repo(tmp)
            rc, lines = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc, 0, "\n".join(lines))

            rev = subprocess.run(
                ["bash", str(SCRIPTS / "validate.sh"), "review", str(change)],
                cwd=repo, capture_output=True, text=True,
            )
            self.assertEqual(rev.returncode, 0, rev.stdout + rev.stderr)
            self.assertEqual(witness.check_change(str(change))[0], 0)
            self.assertEqual(plan_compile.check_drift(str(change))[0], 0)

            dom_dir = change / "changes" / "01-svc"
            done = subprocess.run(
                ["bash", str(SCRIPTS / "validate.sh"), "leaf", "done", str(dom_dir), "01.1", "--cwd", str(repo)],
                cwd=repo, capture_output=True, text=True,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

            rc2, lines2 = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc2, 0, "\n".join(lines2))
            dom_tasks = (dom_dir / "tasks.md").read_text(encoding="utf-8")
            top_tasks = (change / "tasks.md").read_text(encoding="utf-8")
            self.assertIn("- [x] 01.1 ", dom_tasks)
            self.assertIn("- [x] 01 域 changes/01-svc/", top_tasks)

            rev2 = subprocess.run(
                ["bash", str(SCRIPTS / "validate.sh"), "review", str(change)],
                cwd=repo, capture_output=True, text=True,
            )
            self.assertEqual(rev2.returncode, 0, rev2.stdout + rev2.stderr)

    def test_detects_manual_drift_on_compiled_artifact(self):
        plan_compile = load_plan_compile()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change = make_compile_repo(tmp)
            rc, lines = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc, 0, "\n".join(lines))
            proposal = change / "proposal.md"
            proposal.write_text(proposal.read_text(encoding="utf-8") + "\n手工私改段落\n", encoding="utf-8")
            d_rc, d_lines = plan_compile.check_drift(str(change))
            self.assertNotEqual(d_rc, 0, "\n".join(d_lines))
            self.assertTrue(any(line.startswith("FAIL ") and line.endswith("[compile:派生文件被手改]") for line in d_lines), d_lines)

    def test_drift_rejects_missing_manifest(self):
        plan_compile = load_plan_compile()
        with tempfile.TemporaryDirectory() as tmp:
            _, change = make_compile_repo(tmp)
            d_rc, d_lines = plan_compile.check_drift(str(change))
            self.assertNotEqual(d_rc, 0, "\n".join(d_lines))
            self.assertTrue(any(line.startswith("FAIL ") and line.endswith("[compile:清单缺失]") for line in d_lines), d_lines)

    def test_compile_autobinds_on_disk_red_log_and_mutation_diff_without_mutating_plan(self):
        plan_compile = load_plan_compile()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change = make_compile_repo(tmp)
            plan_path = change / "plan.json"
            raw_plan = json.loads(plan_path.read_text(encoding="utf-8"))
            raw_plan["contracts"][0]["red_log"] = "-"
            raw_plan["contracts"][0]["mutation"] = "-"
            plan_path.write_text(json.dumps(raw_plan, ensure_ascii=False, indent=2), encoding="utf-8")

            (change / "acceptance" / "red").mkdir(parents=True, exist_ok=True)
            (change / "acceptance" / "red" / "day1.log").write_text("FAIL: day1\n", encoding="utf-8")
            (change / "acceptance" / "mutations").mkdir(parents=True, exist_ok=True)
            (change / "acceptance" / "mutations" / "C1.diff").write_text("--- a/pkg/service.py\n+++ b/pkg/service.py\n", encoding="utf-8")

            rc, lines = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc, 0, "\n".join(lines))
            dom_dir = change / "changes" / "01-svc"
            done = subprocess.run(
                ["bash", str(SCRIPTS / "validate.sh"), "leaf", "done", str(dom_dir), "01.1", "--cwd", str(repo)],
                cwd=repo, capture_output=True, text=True,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            rc2, lines2 = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc2, 0, "\n".join(lines2))
            claims_text = (change / "acceptance" / "claims.tsv").read_text(encoding="utf-8")
            self.assertIn("\tacceptance/red/day1.log\tacceptance/mutations/C1.diff\t", claims_text)

    def test_drift_rejects_uncompiled_source_change(self):
        plan_compile = load_plan_compile()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change = make_compile_repo(tmp)
            self.assertEqual(plan_compile.compile_change(str(change), repo_root=str(repo))[0], 0)
            plan = json.loads((change / "plan.json").read_text(encoding="utf-8"))
            plan["why"] = "修改了真源却未重新编译"
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            d_rc, d_lines = plan_compile.check_drift(str(change))
            self.assertNotEqual(d_rc, 0, "\n".join(d_lines))
            self.assertTrue(any(line.startswith("FAIL ") and line.endswith("[compile:真源未重编]") for line in d_lines), d_lines)

    def test_compile_rejects_missing_plan(self):
        plan_compile = load_plan_compile()
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "openspec" / "changes" / "empty"
            empty.mkdir(parents=True)
            rc, lines = plan_compile.compile_change(str(empty))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.startswith("FAIL ") and line.endswith("[compile:计划缺失]") for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
