"""无状态单按钮喂食器、签字快照锁与触碰集合单测试（04.1 [C34]）。"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load_osmp():
    try:
        import osmp
        return osmp
    except ImportError as exc:
        raise AssertionError(f"osmp 尚未实现: {exc}")


class TestOsmpStepper(unittest.TestCase):
    def test_stateless_step_merges_overlapping_touches_and_dispatches_parallel(self):
        load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            p0 = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)
            self.assertIn("HUMAN_CHECKPOINT", p0.stdout)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            ps = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(ps.returncode, 0, ps.stdout + ps.stderr)

            p1 = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            self.assertFalse((change / "state.json").exists())
            self.assertFalse((change / ".osmp" / "state.json").exists())
            self.assertIn("DISPATCH_WORK_ORDERS", p1.stdout)
            self.assertIn("parallel_width: 2", p1.stdout)
            self.assertRegex(p1.stdout, r"01-core#01\.1.*01-core#01\.2")
            wos = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", p1.stdout)
            self.assertEqual(len(wos), 2, p1.stdout)

    def test_step_emits_audit_envelope_and_is_byte_idempotent(self):
        load_osmp()
        import leaf
        import plan_compile
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, check=True)
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack], cwd=repo, env=env, check=True)

            s1 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            s2 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(s1.stdout, s2.stdout)

            # 模拟全部叶已在台账通过后进入 INDEPENDENT_AUDIT，验证包络生成与幂等性
            tree = leaf.tree_hash(str(repo))
            for dom, lid in (("01-core", "01.1"), ("01-core", "01.2"), ("02-guard", "02.1"), ("02-guard", "02.2")):
                leaf.record(str(change), dom, lid, str(repo), "true", 0, "ok", tree)
            plan_compile.compile_change(str(change), repo_root=str(repo))

            a1 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            a2 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(a1.returncode, 0, a1.stdout + a1.stderr)
            self.assertIn("INDEPENDENT_AUDIT", a1.stdout)
            self.assertEqual(a1.stdout, a2.stdout)
            env_path = change / "acceptance" / "verification" / "envelope-1.md"
            self.assertTrue(env_path.is_file())
            env_sha = hashlib.sha256(env_path.read_bytes()).hexdigest()
            self.assertIn(env_sha, a1.stdout)

    def test_tampered_contract_after_sign_reverts_to_checkpoint(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            osmp.cmd_step(str(change), repo_root=str(repo))
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertEqual(osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))[0], 0)

            plan = json.loads((change / "plan.json").read_text(encoding="utf-8"))
            plan["contracts"][0]["then"] = "被私自篡改的承诺"
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            rc, lines, _ = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:签字快照漂移]") for ln in lines), lines)

    def test_sign_rejects_hash_mismatch(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            ack = plan_ir.review_ack_digest(plan_ir.load_plan(str(change)))
            rc, lines = osmp.cmd_sign(str(change), "0" * 64, given_ack=ack, repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:签字哈希不符]") for ln in lines), lines)

    def test_sign_enforces_active_review_ack_and_rejects_blind_sign(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            rc_s, _, step_out = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc_s, 0, step_out)
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertNotIn(f"--ack {ack}", step_out)

            rc_none, lines_none = osmp.cmd_sign(str(change), sha, given_ack=None, repo_root=str(repo))
            self.assertNotEqual(rc_none, 0)
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:审阅焦点未确认]") for ln in lines_none), lines_none)
            self.assertFalse((change / ".osmp" / "plan.lock.json").exists())

            cli_bad = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", "deadbeef"],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(cli_bad.returncode, 0)
            self.assertIn("[osmp:审阅焦点未确认]", cli_bad.stdout + cli_bad.stderr)
            self.assertIn("R42", cli_bad.stdout + cli_bad.stderr)

    def test_sign_rejects_already_green_day1_anchor_without_red_log(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            # 把首日症状测试改成直接通过且无首日红日志，验证签字拦截（防 R33 假红锚）
            (repo / "tests" / "test_demo_symptom.py").write_text(
                "import unittest\nclass TestDemoSymptom(unittest.TestCase):\n"
                "    def test_reload_keeps_blob(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            rc, lines = osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:首日锚未红]") for ln in lines), lines)

    def test_step_rejects_missing_day1_red_log(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            osmp.cmd_step(str(change), repo_root=str(repo))
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertEqual(osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))[0], 0)
            (change / "acceptance" / "red" / "demo-day1.log").unlink()
            rc, lines, _ = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:首日红缺失]") for ln in lines), lines)

    def test_step_rejects_missing_plan(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "openspec" / "changes" / "no-plan"
            empty.mkdir(parents=True)
            rc, lines, _ = osmp.cmd_step(str(empty))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:计划缺失]") for ln in lines), lines)

    def test_step_transitions_from_audit_to_f_ready_to_archive_idempotently(self):
        load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo
        from tests.test_osmp_fence import write_clean_wo1_impl

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, check=True)
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack], cwd=repo, env=env, check=True)

            s_w1 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True, check=True)
            wos = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", s_w1.stdout)
            write_clean_wo1_impl(repo)
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wos[0]], cwd=repo, env=env, check=True)

            (repo / "pkg" / "metrics.py").write_text(
                "class Counter:\n"
                "    def __init__(self):\n        self.total = 0\n"
                "    def add(self, n):\n"
                "        if n < 0:\n            raise ValueError('negative')\n"
                "        self.total += n\n        return self.total\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_metrics.py").write_text(
                "import unittest\nfrom pkg.metrics import Counter\n"
                "class TestMetrics(unittest.TestCase):\n"
                "    def test_metrics_count(self):\n        self.assertEqual(Counter().add(3), 3)\n"
                "    def test_metrics_rejects_negative(self):\n"
                "        with self.assertRaises(ValueError):\n            Counter().add(-1)\n",
                encoding="utf-8",
            )
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wos[1]], cwd=repo, env=env, check=True)

            s_w2 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True, check=True)
            wo_w2 = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", s_w2.stdout)[0]
            (repo / "pkg" / "app.py").write_text(
                "from pkg.port import SharedPort\nfrom pkg.blob import BlobView\n"
                "def open_app(port=None):\n"
                "    return BlobView(port if port is not None else SharedPort())\n"
                "def require_id(doc_id):\n"
                "    if not doc_id:\n        raise ValueError('empty')\n    return doc_id\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_app.py").write_text(
                "import unittest\nfrom pkg.port import SharedPort\nfrom pkg.app import open_app, require_id\n"
                "class TestApp(unittest.TestCase):\n"
                "    def test_app_reload_ok(self):\n"
                "        s = SharedPort()\n        open_app(s).write('k', 'v')\n        self.assertEqual(open_app(s).read('k'), 'v')\n"
                "    def test_app_empty_id_error(self):\n"
                "        with self.assertRaises(ValueError):\n            require_id('')\n",
                encoding="utf-8",
            )
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_w2], cwd=repo, env=env, check=True)

            (change / "acceptance" / "red").mkdir(parents=True, exist_ok=True)
            (change / "acceptance" / "mutations").mkdir(parents=True, exist_ok=True)
            (change / "acceptance" / "red" / "C1.log").write_text("FAILED (failures=1)\n", encoding="utf-8")
            (change / "acceptance" / "red" / "C2.log").write_text("FAILED (failures=1)\n", encoding="utf-8")
            import difflib
            port_src = (repo / "pkg" / "port.py").read_text(encoding="utf-8").splitlines(keepends=True)
            port_mut = [ln.replace("self.data[k] = v", "pass") for ln in port_src]
            (change / "acceptance" / "mutations" / "C1.diff").write_text(
                "".join(difflib.unified_diff(port_src, port_mut, fromfile="a/pkg/port.py", tofile="b/pkg/port.py")),
                encoding="utf-8",
            )
            met_src = (repo / "pkg" / "metrics.py").read_text(encoding="utf-8").splitlines(keepends=True)
            met_mut = [ln.replace("self.total += n", "self.total -= n") for ln in met_src]
            (change / "acceptance" / "mutations" / "C2.diff").write_text(
                "".join(difflib.unified_diff(met_src, met_mut, fromfile="a/pkg/metrics.py", tofile="b/pkg/metrics.py")),
                encoding="utf-8",
            )

            audit = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True, check=True)
            self.assertIn("STATE: S6_INDEPENDENT_AUDIT", audit.stdout)
            self.assertIn("NEXT_TASK_TYPE: SUBAGENT_READONLY_AUDIT", audit.stdout)
            self.assertIn("EXECUTOR_ROLE: SUBAGENT", audit.stdout)
            self.assertIn("RECOMMENDED_SUBAGENT: readonly-auditor", audit.stdout)
            env_sha = hashlib.sha256((change / "acceptance" / "verification" / "envelope-1.md").read_bytes()).hexdigest()
            comp_sha = hashlib.sha256((change / "acceptance" / "anti-patterns.tsv").read_bytes()).hexdigest()

            (change / "acceptance" / "verification" / "round-1.md").write_text(
                "# round-1\n"
                "verifier: 独立只读审查子代理（非实施者）\n"
                "scope: demo-flow 终审\n"
                "inputs: plan.json, acceptance/verification/envelope-1.md\n"
                "not-given: 实施者会话历史\n"
                f"envelope: acceptance/verification/envelope-1.md sha256={env_sha}\n"
                f"completion: acceptance/anti-patterns.tsv sha256={comp_sha}\n"
                "- a: python3 -m unittest tests.test_demo_symptom -v → exit 0\n"
                "- b: claims f 契约与变异全击杀 → exit 0\n"
                "- c: 禁边与注释门全绿 → exit 0\n"
                "- d: 必答一问实测不会 → exit 0\n"
                "commands:\n"
                "- python3 -m unittest tests.test_demo_symptom -v -> exit 0\n"
                "frontier: 空\n"
                "observations: 无\n"
                "convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed\n"
                "verdict: 放行\n",
                encoding="utf-8",
            )

            (change / "acceptance" / "red" / "C1.log").unlink()
            fg = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertNotEqual(fg.returncode, 0)
            self.assertIn("STATE: F_GATES_FAILED", fg.stdout)
            self.assertIn("NEXT_TASK_TYPE: OMEGA_GATE_TRIAGE", fg.stdout)
            self.assertIn("EXECUTOR_ROLE: OMEGA", fg.stdout)
            (change / "acceptance" / "red" / "C1.log").write_text("FAILED (failures=1)\n", encoding="utf-8")

            f1 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(f1.returncode, 0, f1.stdout + f1.stderr)
            self.assertIn("STATE: F_READY_TO_ARCHIVE", f1.stdout)
            self.assertIn("NEXT_TASK_TYPE: HUMAN_ARCHIVE_CHECKPOINT", f1.stdout)
            self.assertIn("EXECUTOR_ROLE: HUMAN_VIA_OMEGA", f1.stdout)
            self.assertFalse((change / "acceptance" / "verification" / "envelope-2.md").exists())
            f2 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(f2.returncode, 0, f2.stdout + f2.stderr)
            self.assertEqual(f1.stdout, f2.stdout)
            tasks_text = (change / "tasks.md").read_text(encoding="utf-8")
            self.assertIn("- [x] F1 ", tasks_text)
            self.assertIn("- [x] F2 ", tasks_text)
            self.assertIn("- [x] F3 ", tasks_text)
            self.assertIn("- [ ] F4 ", tasks_text)

    def test_step_returns_next_task_type_and_executor_role_across_states(self):
        osmp = load_osmp()
        import leaf
        import plan_compile
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "openspec" / "changes" / "no-plan"
            empty.mkdir(parents=True)
            rc_missing, _, out_missing = osmp.cmd_step(str(empty))
            self.assertNotEqual(rc_missing, 0)
            self.assertIn("NEXT_TASK_TYPE: OMEGA_PLAN_REPAIR", out_missing)
            self.assertIn("EXECUTOR_ROLE: OMEGA", out_missing)
            self.assertIn("OMEGA_GUIDANCE:", out_missing)

            repo, change, _ = setup_demo_repo(tmp)
            rc_unsigned, _, out_unsigned = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc_unsigned, 0)
            self.assertIn("NEXT_TASK_TYPE: HUMAN_SIGN_CHECKPOINT", out_unsigned)
            self.assertIn("EXECUTOR_ROLE: HUMAN_VIA_OMEGA", out_unsigned)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertEqual(osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))[0], 0)

            rc_exec, _, out_exec = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc_exec, 0)
            self.assertIn("NEXT_TASK_TYPE: SUBAGENT_IMPLEMENTATION", out_exec)
            self.assertIn("EXECUTOR_ROLE: SUBAGENT", out_exec)
            self.assertIn("RECOMMENDED_SUBAGENT: implement", out_exec)
            self.assertIn("  task_type: SUBAGENT_IMPLEMENTATION", out_exec)
            self.assertIn("  recommended_subagent: implement", out_exec)

            proposal_path = change / "proposal.md"
            orig_proposal = proposal_path.read_text(encoding="utf-8")
            proposal_path.write_text(orig_proposal + "\n手改漂移\n", encoding="utf-8")
            rc_cdrift, _, out_cdrift = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertNotEqual(rc_cdrift, 0)
            self.assertIn("NEXT_TASK_TYPE: OMEGA_DRIFT_RECONCILE", out_cdrift)
            self.assertIn("EXECUTOR_ROLE: OMEGA", out_cdrift)
            proposal_path.write_text(orig_proposal, encoding="utf-8")

            red_path = change / "acceptance" / "red" / "demo-day1.log"
            orig_red = red_path.read_text(encoding="utf-8")
            red_path.unlink()
            rc_nored, _, out_nored = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertNotEqual(rc_nored, 0)
            self.assertIn("NEXT_TASK_TYPE: SUBAGENT_DAY1_RED", out_nored)
            self.assertIn("EXECUTOR_ROLE: SUBAGENT", out_nored)
            self.assertIn("RECOMMENDED_SUBAGENT: implement", out_nored)
            red_path.write_text(orig_red, encoding="utf-8")

            orig_plan_text = (change / "plan.json").read_text(encoding="utf-8")
            mutated = json.loads(orig_plan_text)
            mutated["contracts"][0]["then"] = "篡改契约后测试漂移路由"
            (change / "plan.json").write_text(json.dumps(mutated, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_sdrift, _, out_sdrift = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertNotEqual(rc_sdrift, 0)
            self.assertIn("NEXT_TASK_TYPE: HUMAN_DRIFT_RULING", out_sdrift)
            self.assertIn("EXECUTOR_ROLE: HUMAN_VIA_OMEGA", out_sdrift)
            (change / "plan.json").write_text(orig_plan_text, encoding="utf-8")

            tree = leaf.tree_hash(str(repo))
            for dom, lid in (("01-core", "01.1"), ("01-core", "01.2"), ("02-guard", "02.1"), ("02-guard", "02.2")):
                leaf.record(str(change), dom, lid, str(repo), "true", 0, "ok", tree)
            plan_compile.compile_change(str(change), repo_root=str(repo))

            rc_r1, _, out_r1 = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc_r1, 0)
            self.assertIn("AUDIT_ROUND: round-1", out_r1)
            self.assertIn("NEXT_TASK_TYPE: SUBAGENT_READONLY_AUDIT", out_r1)
            self.assertNotIn("PRIOR_AUDIT_ROUND:", out_r1)

            (change / "acceptance" / "verification" / "round-1.md").write_text(
                "# round-1\nfrontier:\n- a: 症状复现未闭环\nverdict: 不放行\n",
                encoding="utf-8",
            )
            rc_r2a, _, out_r2a = osmp.cmd_step(str(change), repo_root=str(repo))
            rc_r2b, _, out_r2b = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc_r2a, 0)
            self.assertEqual(out_r2a, out_r2b)
            self.assertIn("AUDIT_ROUND: round-2", out_r2a)
            self.assertIn("PRIOR_AUDIT_ROUND: round-1", out_r2a)
            self.assertIn("NEXT_TASK_TYPE: SUBAGENT_READONLY_AUDIT", out_r2a)
            self.assertIn("round-1", out_r2a)


if __name__ == "__main__":
    unittest.main()
