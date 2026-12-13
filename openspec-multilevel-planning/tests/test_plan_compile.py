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
        "architecture": {
            "modules": [{"id": "svc", "path_prefix": "pkg/service.py", "role": "核心服务"}],
            "allow_edges": [],
            "forbidden_edges": [],
        },
        "dataflow": {
            "before": ["手工维护四件套 -> 状态分裂"],
            "after": ["plan.json 唯一真源 -> 单向编译 + 漂移检测"],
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
