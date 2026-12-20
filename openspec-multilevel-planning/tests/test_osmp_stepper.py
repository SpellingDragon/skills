"""无状态单按钮喂食器、签字快照锁与触碰集合单测试（04.1 [C34]）。"""
import hashlib
import json
import os
import queue
import re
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
sys.path.insert(0, str(SCRIPTS))


def _get_json_local(opener, url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, method="GET")
    try:
        with opener.open(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _post_json_local(opener, url: str, payload: dict, token: str = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token is not None:
        headers["X-OSMP-Token"] = token
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with opener.open(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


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

    def test_review_server_signs_on_full_unit_approval_and_step_emits_resolved_paths(self):
        osmp = load_osmp()
        import logical_view
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        validate_sh_abs = str((SCRIPTS / "validate.sh").resolve())
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as unrelated_dir:
            repo, change, env = setup_demo_repo(tmp)
            env_with_py = dict(env, PATH=f"{Path(sys.executable).parent}:{env.get('PATH', '')}")
            change_abs = str(change.resolve())

            step_proc = subprocess.run(
                ["bash", validate_sh_abs, "osmp", "step", change_abs],
                cwd=unrelated_dir, env=env_with_py, capture_output=True, text=True,
            )
            self.assertEqual(step_proc.returncode, 0, step_proc.stdout + step_proc.stderr)
            step_out = step_proc.stdout
            self.assertIn("STATE: S5_HUMAN_CHECKPOINT (UNSIGNED)", step_out)
            self.assertIn("NEXT_TASK_TYPE: HUMAN_SIGN_CHECKPOINT", step_out)
            self.assertIn("CHANGE: demo-flow", step_out)
            self.assertIn("SEMANTIC_SHA256:", step_out)
            self.assertIn("LOGICAL_PLAN_HTML:", step_out)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertIn(validate_sh_abs, step_out)
            self.assertIn(change_abs, step_out)
            self.assertIn("osmp review", step_out)
            self.assertIn(f"--sha256 {sha}", step_out)
            self.assertIn("--ack <", step_out)
            self.assertNotIn(f"--ack {ack}", step_out)
            self.assertNotIn(ack, step_out)

            self.assertTrue(hasattr(osmp, "create_review_http_server"), "osmp 缺少 create_review_http_server")
            units = plan_ir.derive_review_units(plan)
            all_unit_ids = [u["unit_id"] for u in units]
            self.assertGreaterEqual(len(all_unit_ids), 2)

            server, token, url = osmp.create_review_http_server(
                str(change), repo_root=str(repo), host="127.0.0.1", port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertEqual(server.server_address[0], "127.0.0.1")
                self.assertTrue(isinstance(token, str) and bool(token.strip()))
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

                with opener.open(url, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    live_html = resp.read().decode("utf-8")
                self.assertIn("window.__OSMP_LIVE_REVIEW__", live_html)
                self.assertIn(token, live_html)
                self.assertIn("/api/sign", live_html)
                self.assertIn("/api/status", live_html)
                html_path = change / "LOGICAL_PLAN.html"
                self.assertNotIn(token, html_path.read_text(encoding="utf-8"))

                with opener.open(url.rstrip("/") + "/api/status", timeout=10) as status_resp:
                    self.assertEqual(status_resp.status, 200)
                    status_data = json.loads(status_resp.read().decode("utf-8"))
                self.assertIs(status_data.get("ok"), True)
                self.assertEqual(status_data.get("status"), "UNSIGNED")
                self.assertEqual(status_data.get("required_units"), all_unit_ids)

                code_200, resp_200 = _post_json_local(
                    opener,
                    url.rstrip("/") + "/api/sign",
                    {"token": token, "sha256": sha, "ack": ack, "approved_units": all_unit_ids},
                    token,
                )
                self.assertEqual(code_200, 200, json.dumps(resp_200, ensure_ascii=False))
                self.assertIs(resp_200.get("ok"), True)
                self.assertEqual(resp_200.get("status"), "SIGNED")

                lock_path = change / ".osmp" / "plan.lock.json"
                self.assertTrue(lock_path.is_file())
                lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
                self.assertEqual(lock_data.get("semantic_sha256"), sha)
                self.assertEqual(lock_data.get("ack_digest"), ack)
                self.assertEqual(logical_view.lock_status_of(change)["status"], "SIGNED")
                signed_html = html_path.read_text(encoding="utf-8")
                self.assertIn("SIGNED", signed_html)
                self.assertNotIn(token, signed_html)

                mutated = json.loads((change / "plan.json").read_text(encoding="utf-8"))
                mutated["contracts"][0]["then"] = "测试漂移态绝对路径引导"
                (change / "plan.json").write_text(json.dumps(mutated, ensure_ascii=False, indent=2), encoding="utf-8")
                rc_drift, _, drift_out = osmp.cmd_step(str(change), repo_root=str(repo))
                self.assertNotEqual(rc_drift, 0)
                self.assertIn("STATE: S5_HUMAN_CHECKPOINT (DRIFTED)", drift_out)
                self.assertIn("NEXT_TASK_TYPE: HUMAN_DRIFT_RULING", drift_out)
                self.assertIn(validate_sh_abs, drift_out)
                self.assertIn(change_abs, drift_out)
                self.assertIn("osmp review", drift_out)
                self.assertNotIn(f"--ack {ack}", drift_out)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

        with tempfile.TemporaryDirectory() as tmp2, tempfile.TemporaryDirectory() as unrelated_dir2:
            repo2, change2, env2 = setup_demo_repo(tmp2)
            env2_with_py = dict(env2, PATH=f"{Path(sys.executable).parent}:{env2.get('PATH', '')}")
            plan2 = plan_ir.load_plan(str(change2))
            sha2 = plan_ir.semantic_hash(plan2)
            ack2 = plan_ir.review_ack_digest(plan2)
            all_unit_ids2 = [u["unit_id"] for u in plan_ir.derive_review_units(plan2)]

            proc = subprocess.Popen(
                ["bash", validate_sh_abs, "osmp", "review", str(change2), "--no-browser", "--once"],
                cwd=unrelated_dir2,
                env=env2_with_py,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            url_q: queue.Queue[str] = queue.Queue()

            def _read_url():
                assert proc.stdout is not None
                for line in proc.stdout:
                    if line.startswith("REVIEW_SERVER_URL:"):
                        url_q.put(line.split("REVIEW_SERVER_URL:", 1)[1].strip())
                        return

            reader = threading.Thread(target=_read_url, daemon=True)
            reader.start()
            try:
                live_url = url_q.get(timeout=10)
                self.assertTrue(live_url.startswith("http://127.0.0.1:"), live_url)
                opener2 = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener2.open(live_url, timeout=10) as resp2:
                    self.assertEqual(resp2.status, 200)
                    html2 = resp2.read().decode("utf-8")
                m_cfg = re.search(r"window\.__OSMP_LIVE_REVIEW__\s*=\s*(\{.*?\});", html2)
                self.assertIsNotNone(m_cfg, html2[:400])
                live_token = json.loads(m_cfg.group(1))["token"]

                code2, body2 = _post_json_local(
                    opener2,
                    live_url.rstrip("/") + "/api/sign",
                    {"token": live_token, "sha256": sha2, "ack": ack2, "approved_units": all_unit_ids2},
                    live_token,
                )
                self.assertEqual(code2, 200, json.dumps(body2, ensure_ascii=False))
                self.assertEqual(body2.get("status"), "SIGNED")
                rc_cli = proc.wait(timeout=10)
                self.assertEqual(rc_cli, 0, proc.stderr.read() if proc.stderr else "")
                self.assertTrue((change2 / ".osmp" / "plan.lock.json").is_file())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

    def test_review_server_rejects_invalid_token_and_partial_units(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            osmp.cmd_step(str(change), repo_root=str(repo))
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            all_unit_ids = [u["unit_id"] for u in plan_ir.derive_review_units(plan)]
            self.assertGreaterEqual(len(all_unit_ids), 2)

            self.assertTrue(hasattr(osmp, "create_review_http_server"), "osmp 缺少 create_review_http_server")
            with self.assertRaises(ValueError):
                osmp.create_review_http_server(str(change), repo_root=str(repo), host="0.0.0.0", port=0)

            server, token, url = osmp.create_review_http_server(
                str(change), repo_root=str(repo), host="127.0.0.1", port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                sign_url = url.rstrip("/") + "/api/sign"
                lock_path = change / ".osmp" / "plan.lock.json"

                code_missing, resp_missing = _post_json_local(
                    opener,
                    sign_url,
                    {"sha256": sha, "ack": ack, "approved_units": all_unit_ids},
                    token=None,
                )
                self.assertEqual(code_missing, 403, json.dumps(resp_missing, ensure_ascii=False))
                self.assertIn("[osmp:审阅会话令牌非法]", json.dumps(resp_missing, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                code_wrong, resp_wrong = _post_json_local(
                    opener,
                    sign_url,
                    {"token": "wrong-session-token", "sha256": sha, "ack": ack, "approved_units": all_unit_ids},
                    token="wrong-session-token",
                )
                self.assertEqual(code_wrong, 403, json.dumps(resp_wrong, ensure_ascii=False))
                self.assertIn("[osmp:审阅会话令牌非法]", json.dumps(resp_wrong, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                code_mismatch, resp_mismatch = _post_json_local(
                    opener,
                    sign_url,
                    {"token": "wrong-body-token", "sha256": sha, "ack": ack, "approved_units": all_unit_ids},
                    token=token,
                )
                self.assertEqual(code_mismatch, 403, json.dumps(resp_mismatch, ensure_ascii=False))
                self.assertIn("[osmp:审阅会话令牌非法]", json.dumps(resp_mismatch, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                code_partial, resp_partial = _post_json_local(
                    opener,
                    sign_url,
                    {"token": token, "sha256": sha, "ack": ack, "approved_units": all_unit_ids[:-1]},
                    token=token,
                )
                self.assertEqual(code_partial, 400, json.dumps(resp_partial, ensure_ascii=False))
                ser_partial = json.dumps(resp_partial, ensure_ascii=False)
                self.assertIn("[osmp:审阅焦点未确认]", ser_partial)
                self.assertIn("R42", ser_partial)
                self.assertFalse(lock_path.exists())

                code_nonlist, resp_nonlist = _post_json_local(
                    opener,
                    sign_url,
                    {"token": token, "sha256": sha, "ack": ack, "approved_units": "not-a-list"},
                    token=token,
                )
                self.assertEqual(code_nonlist, 400, json.dumps(resp_nonlist, ensure_ascii=False))
                self.assertIn("[osmp:审阅焦点未确认]", json.dumps(resp_nonlist, ensure_ascii=False))
                self.assertFalse(lock_path.exists())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_feedback_blocks_sign_routes_omega_repair_and_lifts_on_plan_evolution(self):
        osmp = load_osmp()
        import copy
        import ephemeral_engine
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo
        from tests.test_v3_review_and_concurrency import _commit_all, _init_git_repo, make_valid_v3_plan

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            rc0, _, out0 = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc0, 0, out0)
            self.assertIn("HUMAN_SIGN_CHECKPOINT", out0)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            units = [u["unit_id"] for u in plan_ir.derive_review_units(plan)]
            delta_file = change / ".osmp" / "archify" / "ARCHITECTURE_DELTA.html"

            server, token, url = osmp.create_review_http_server(
                str(change), repo_root=str(repo), host="127.0.0.1", port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                base = url.rstrip("/")

                with opener.open(base + "/", timeout=15) as resp:
                    self.assertEqual(resp.status, 200)
                    index_html = resp.read().decode("utf-8")
                self.assertIn('"/api/feedback"', index_html)
                self.assertIn('"feedbackUrl": "/api/feedback"', index_html)
                self.assertIn('"deltaUrl": "/ARCHITECTURE_DELTA.html"', index_html)

                if delta_file.is_file():
                    expected_delta = delta_file.read_text(encoding="utf-8")
                else:
                    delta_file.parent.mkdir(parents=True, exist_ok=True)
                    expected_delta = "<html><body>DELTA_OK_MARKER</body></html>"
                    delta_file.write_text(expected_delta, encoding="utf-8")

                with opener.open(base + "/ARCHITECTURE_DELTA.html", timeout=15) as resp_delta:
                    self.assertEqual(resp_delta.status, 200)
                    self.assertEqual(resp_delta.read().decode("utf-8"), expected_delta)

                st_code, st_body = _get_json_local(opener, base + "/api/status")
                self.assertEqual(st_code, 200)
                env1 = st_body["truth_envelope"]
                self.assertEqual(len(env1), 6)
                self.assertEqual(st_body["pending_feedback"]["count"], 0)

                # 无令牌 POST /api/feedback 返 403
                bad_tok_code, bad_tok_body = _post_json_local(
                    opener, base + "/api/feedback",
                    {"envelope": env1, "items": [{"id": "FB-1", "body": "no token"}]},
                    token="bad-token",
                )
                self.assertEqual(bad_tok_code, 403, json.dumps(bad_tok_body, ensure_ascii=False))
                self.assertIn("[osmp:审阅会话令牌非法]", json.dumps(bad_tok_body, ensure_ascii=False))

                # 先落盘同哈希锁，随后提交流程批注时应自动吊销同哈希锁
                lock_path = change / ".osmp" / "plan.lock.json"
                rc_s0, lines_s0 = osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))
                self.assertEqual(rc_s0, 0, "\n".join(lines_s0))
                self.assertTrue(lock_path.is_file())

                # 签字写入了 plan.lock.json，重新拉取最新 truth_envelope 再提交批注
                _, st_after_sign = _get_json_local(opener, base + "/api/status")
                env_signed = st_after_sign["truth_envelope"]
                fb_text = "请收口缓存失效边界至主权模块"
                fb_code, fb_body = _post_json_local(
                    opener,
                    base + "/api/feedback",
                    {
                        "token": token,
                        "envelope": env_signed,
                        "items": [{
                            "id": "FB-1",
                            "unit_id": units[0],
                            "panel_id": "p1",
                            "node_id": "mod_demo",
                            "quote": "边界描述",
                            "fingerprint": "fp-1",
                            "body": fb_text,
                        }],
                    },
                    token=token,
                )
                self.assertEqual(fb_code, 200, json.dumps(fb_body, ensure_ascii=False))
                self.assertFalse(lock_path.exists(), "写入同哈希批注应吊销已有同哈希签字锁")
                self.assertIsNotNone(osmp.active_feedback_of(str(change), sha))

                # osmp step 路由 OMEGA_PLAN_REPAIR (FEEDBACK_PENDING) 并回显全部锚点字段
                rc_rep, lines_rep, out_rep = osmp.cmd_step(str(change), repo_root=str(repo))
                self.assertEqual(rc_rep, 0, out_rep + "\n" + "\n".join(lines_rep))
                self.assertIn("NEXT_TASK_TYPE: OMEGA_PLAN_REPAIR", out_rep)
                self.assertIn("EXECUTOR_ROLE: OMEGA", out_rep)
                self.assertIn("FEEDBACK_PENDING", out_rep)
                for tok in ("FB-1", units[0], "p1", "mod_demo", "边界描述", fb_text):
                    self.assertIn(tok, out_rep)

                # CLI 清空并再次通过 CLI 写入批注
                rc_cli_clr = osmp.main([
                    "feedback", str(change), "--feedback-json", json.dumps({"items": []}), "--repo", str(repo),
                ])
                self.assertEqual(rc_cli_clr, 0)
                self.assertFalse((change / ".osmp" / "feedback.json").exists())
                rc_cli_add = osmp.main([
                    "feedback", str(change), "--feedback-json",
                    json.dumps({"items": [{"id": "FB-CLI", "unit_id": units[0], "body": fb_text}]}, ensure_ascii=False),
                    "--repo", str(repo),
                ])
                self.assertEqual(rc_cli_add, 0)
                self.assertIsNotNone(osmp.active_feedback_of(str(change), sha))

                # plan.json 语义哈希演进后旧 feedback.json 自然失效并恢复可签字
                evolved = copy.deepcopy(plan)
                evolved["contracts"][0]["then"] += "（已收敛主权边界）"
                (change / "plan.json").write_text(json.dumps(evolved, ensure_ascii=False, indent=2), encoding="utf-8")
                new_sha = plan_ir.semantic_hash(evolved)
                self.assertNotEqual(new_sha, sha)
                self.assertIsNone(osmp.active_feedback_of(str(change), new_sha))

                rc_res, _, out_res = osmp.cmd_step(str(change), repo_root=str(repo))
                self.assertEqual(rc_res, 0, out_res)
                self.assertIn("HUMAN_SIGN_CHECKPOINT", out_res)

                _, st_new = _get_json_local(opener, base + "/api/status")
                sign_code, sign_body = _post_json_local(
                    opener,
                    base + "/api/sign",
                    {
                        "token": token,
                        "sha256": st_new["current_sha256"],
                        "ack": st_new["current_ack_digest"],
                        "approved_units": st_new["required_units"],
                        "envelope": st_new["truth_envelope"],
                    },
                    token=token,
                )
                self.assertEqual(sign_code, 200, json.dumps(sign_body, ensure_ascii=False))
                self.assertTrue(lock_path.is_file())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            # v3 derive_v3_step_state 与 sign_v3 联动验证
            v3_repo = Path(tmp) / "v3-repo"
            v3_repo.mkdir(parents=True, exist_ok=True)
            v3_env = _init_git_repo(v3_repo)
            (v3_repo / "src").mkdir(parents=True, exist_ok=True)
            (v3_repo / "src" / "a.py").write_text("def compute(x):\n    return x + 1\n", encoding="utf-8")
            (v3_repo / "src" / "b.py").write_text("from src.a import compute\ndef entry(x):\n    return compute(x)\n", encoding="utf-8")
            _commit_all(v3_repo, v3_env, "v3 baseline")
            head = subprocess.run(["git", "-C", str(v3_repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            v3_cdir = v3_repo / "openspec" / "changes" / "v3-fb-demo"
            (v3_cdir / ".osmp").mkdir(parents=True, exist_ok=True)
            v3_plan = make_valid_v3_plan("v3-fb-demo")
            (v3_cdir / "plan.json").write_text(json.dumps(v3_plan, ensure_ascii=False, indent=2), encoding="utf-8")
            (v3_cdir / ".osmp" / "probe.json").write_text(
                json.dumps({"schema_version": 3, "change": "v3-fb-demo", "base_commit": head}),
                encoding="utf-8",
            )
            v3_sha = plan_ir.semantic_hash(v3_plan)
            v3_ack = plan_ir.review_ack_digest(v3_plan)
            rc_v3_fb, lines_v3_fb, _ = osmp.cmd_feedback(
                str(v3_cdir),
                {"items": [{"id": "FB-V3", "body": "v3 契约需要补充错误码语义"}]},
                repo_root=str(v3_repo),
            )
            self.assertEqual(rc_v3_fb, 0, "\n".join(lines_v3_fb))
            rc_v3_step, _, out_v3_step = osmp.cmd_step(str(v3_cdir), repo_root=str(v3_repo))
            self.assertEqual(rc_v3_step, 0, out_v3_step)
            self.assertIn("NEXT_TASK_TYPE: OMEGA_PLAN_REPAIR", out_v3_step)
            self.assertIn("FEEDBACK_PENDING", out_v3_step)
            self.assertIn("FB-V3", out_v3_step)
            rc_v3_sign, lines_v3_sign = ephemeral_engine.sign_v3(str(v3_cdir), v3_sha, v3_ack, repo_root=str(v3_repo))
            self.assertNotEqual(rc_v3_sign, 0)
            self.assertIn("[osmp:存在未决批注]", "\n".join(lines_v3_sign))

    def test_cas_rejects_stale_truth_envelope_with_409(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            osmp.cmd_step(str(change), repo_root=str(repo))
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            units = [u["unit_id"] for u in plan_ir.derive_review_units(plan)]
            (change / ".osmp" / "counterexamples.json").write_text(
                json.dumps({"counterexamples": [{"id": "CE-1", "summary": "drift"}], "hard_blocks": []}),
                encoding="utf-8",
            )

            server, token, url = osmp.create_review_http_server(
                str(change), repo_root=str(repo), host="127.0.0.1", port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                base = url.rstrip("/")
                _, st_body = _get_json_local(opener, base + "/api/status")
                fresh = st_body["truth_envelope"]
                stale = dict(fresh)
                stale["counterexamples_sha256"] = "0" * 64 if fresh["counterexamples_sha256"] != "0" * 64 else "f" * 64

                lock_path = change / ".osmp" / "plan.lock.json"
                fb_path = change / ".osmp" / "feedback.json"
                rulings_path = change / ".osmp" / "rulings.json"

                c_sign, r_sign = _post_json_local(
                    opener, base + "/api/sign",
                    {"token": token, "sha256": sha, "ack": ack, "approved_units": units, "envelope": stale},
                    token=token,
                )
                self.assertEqual(c_sign, 409, json.dumps(r_sign, ensure_ascii=False))
                self.assertEqual(r_sign.get("code"), "VIEW_STALE")
                self.assertIn("[osmp:视图真源过期]", json.dumps(r_sign, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                c_fb, r_fb = _post_json_local(
                    opener, base + "/api/feedback",
                    {"token": token, "envelope": stale, "items": [{"id": "FB-1", "body": "stale"}]},
                    token=token,
                )
                self.assertEqual(c_fb, 409, json.dumps(r_fb, ensure_ascii=False))
                self.assertEqual(r_fb.get("code"), "VIEW_STALE")
                self.assertIn("[osmp:视图真源过期]", json.dumps(r_fb, ensure_ascii=False))
                self.assertFalse(fb_path.exists())

                c_rule, r_rule = _post_json_local(
                    opener, base + "/api/rule",
                    {
                        "token": token,
                        "envelope": stale,
                        "rulings": [{"counterexample_id": "CE-1", "decision": "waive", "reason": "ok"}],
                    },
                    token=token,
                )
                self.assertEqual(c_rule, 409, json.dumps(r_rule, ensure_ascii=False))
                self.assertEqual(r_rule.get("code"), "VIEW_STALE")
                self.assertIn("[osmp:视图真源过期]", json.dumps(r_rule, ensure_ascii=False))
                self.assertFalse(rulings_path.exists())

                rc_cli_fb, lines_cli_fb, _ = osmp.cmd_feedback(
                    str(change),
                    {"envelope": stale, "items": [{"id": "FB-CLI", "body": "stale cli"}]},
                    repo_root=str(repo),
                )
                self.assertNotEqual(rc_cli_fb, 0)
                self.assertIn("[osmp:视图真源过期]", "\n".join(lines_cli_fb))
                self.assertFalse(fb_path.exists())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_sign_rejects_when_pending_feedback_matches_current_sha(self):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import setup_demo_repo

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _ = setup_demo_repo(tmp)
            osmp.cmd_step(str(change), repo_root=str(repo))
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            units = [u["unit_id"] for u in plan_ir.derive_review_units(plan)]
            lock_path = change / ".osmp" / "plan.lock.json"

            rc_fb, lines_fb, _ = osmp.cmd_feedback(
                str(change),
                {"items": [{"id": "FB-1", "unit_id": units[0], "body": "存在未决设计分歧"}]},
                repo_root=str(repo),
            )
            self.assertEqual(rc_fb, 0, "\n".join(lines_fb))

            rc_sign, lines_sign = osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))
            self.assertNotEqual(rc_sign, 0)
            self.assertIn("[osmp:存在未决批注]", "\n".join(lines_sign))
            self.assertFalse(lock_path.exists())

            server, token, url = osmp.create_review_http_server(
                str(change), repo_root=str(repo), host="127.0.0.1", port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                base = url.rstrip("/")
                _, st_body = _get_json_local(opener, base + "/api/status")
                code_409, resp_409 = _post_json_local(
                    opener, base + "/api/sign",
                    {
                        "token": token,
                        "sha256": sha,
                        "ack": ack,
                        "approved_units": units,
                        "envelope": st_body["truth_envelope"],
                    },
                    token=token,
                )
                self.assertEqual(code_409, 409, json.dumps(resp_409, ensure_ascii=False))
                self.assertIn("[osmp:存在未决批注]", json.dumps(resp_409, ensure_ascii=False))
                self.assertFalse(lock_path.exists())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_stage_b_reject_persists_notes_and_echoes_in_s2_step(self):
        osmp = load_osmp()
        import ephemeral_engine
        import plan_ir
        from tests.test_v3_review_and_concurrency import _commit_all, _init_git_repo, make_valid_v3_plan

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)
            env = _init_git_repo(repo)
            (repo / "src").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "a.py").write_text("def compute(x):\n    return x + 1\n", encoding="utf-8")
            (repo / "src" / "b.py").write_text("from src.a import compute\ndef entry(x):\n    return compute(x)\n", encoding="utf-8")
            _commit_all(repo, env, "baseline")
            head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

            cdir = repo / "openspec" / "changes" / "v3-reject-notes"
            osmp_dir = cdir / ".osmp"
            proven_dir = osmp_dir / "proven"
            proven_dir.mkdir(parents=True, exist_ok=True)
            plan = make_valid_v3_plan("v3-reject-notes")
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            plan_sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            (osmp_dir / "plan.lock.json").write_text(
                json.dumps({
                    "schema_version": 3,
                    "change": "v3-reject-notes",
                    "base_commit": head,
                    "semantic_sha256": plan_sha,
                    "ack_digest": ack,
                }),
                encoding="utf-8",
            )
            (proven_dir / "WO-A.json").write_text(
                json.dumps({"wo_id": "WO-A", "leaves": ["01-core#01.1"], "touches": ["src/a.py"], "file_hashes": {}}),
                encoding="utf-8",
            )
            (osmp_dir / "counterexamples.json").write_text(
                json.dumps({
                    "schema_version": 3,
                    "change": "v3-reject-notes",
                    "plan_sha256": plan_sha,
                    "hard_blocks": [],
                    "counterexamples": [{"id": "CE-REJ-1", "file": "src/a.py", "line": 2, "summary": "off by one"}],
                }),
                encoding="utf-8",
            )

            # 非法 notes 应被拒
            bad_rc, bad_lines = ephemeral_engine.apply_rulings(
                cdir,
                [{"counterexample_id": "CE-REJ-1", "decision": "reject", "notes": [{"quote": "missing body"}]}],
                repo_root=repo,
            )
            self.assertNotEqual(bad_rc, 0)
            self.assertIn("[osmp:反例裁决非法]", "\n".join(bad_lines))

            note_body = "边界 x=0 时应保持幂等返回 1"
            ok_rc, ok_lines = ephemeral_engine.apply_rulings(
                cdir,
                [{
                    "counterexample_id": "CE-REJ-1",
                    "decision": "reject",
                    "reason": "需要修复边界返回值",
                    "notes": [{
                        "body": note_body,
                        "quote": "return x + 1",
                        "file": "src/a.py",
                        "line": 2,
                        "node_id": "mod_a",
                    }],
                }],
                repo_root=repo,
            )
            self.assertEqual(ok_rc, 0, "\n".join(ok_lines))
            self.assertFalse((proven_dir / "WO-A.json").exists(), "reject 裁决应撤销受影响 proven 收据")

            rulings_doc = json.loads((osmp_dir / "rulings.json").read_text(encoding="utf-8"))
            self.assertEqual(rulings_doc["rulings"][0]["notes"][0]["body"], note_body)
            self.assertEqual(rulings_doc["rulings"][0]["notes"][0]["node_id"], "mod_a")

            step_rc, _, step_out = osmp.cmd_step(str(cdir), repo_root=str(repo))
            self.assertEqual(step_rc, 0, step_out)
            self.assertIn("S2_SANDBOX_EXEC", step_out)
            self.assertIn("REJECT_NOTES", step_out)
            self.assertIn(note_body, step_out)
            self.assertIn("src/a.py:2", step_out)


if __name__ == "__main__":
    unittest.main()
