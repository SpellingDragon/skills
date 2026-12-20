"""archify-evidence-console-review 用户视角端到端直译症状锚（首日红锚，收尾全绿）。

D1: CanonicalReviewProjection 单一规范化投影、safe_archify_id 稳定单射 ID 与 6-Hash 真源信封。
D2: Archify Explainer 一页式证据控制台、Architecture Delta 三态图与零 6-Tab/播放器残留。
D3: 6-Hash CAS 防过期拦截（409 VIEW_STALE）与 .osmp/feedback.json 无状态批注返工回路。
D4: rules.tsv 四条新增规则登记、antipattern coverage 闭合与技能四件套文档接线。
"""
import copy
import html as html_lib
import json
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
for _entry in (str(ROOT), str(SCRIPTS)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import antipattern  # noqa: E402
import logical_view  # noqa: E402
import osmp  # noqa: E402
import plan_ir  # noqa: E402
from tests.test_arch_logic_delta_direct import (  # noqa: E402
    commit_all,
    init_git_repo,
    setup_v2_demo_repo,
)
from tests.test_v3_review_and_concurrency import make_valid_v3_plan  # noqa: E402

TRUTH_ENVELOPE_KEYS = frozenset({
    "plan_semantic_sha256",
    "ack_digest",
    "base_commit",
    "probe_sha256",
    "cand_tree_sha256",
    "counterexamples_sha256",
})

FEEDBACK_TEXT = "请将缓存失效收归主权模块"


def _get_json(opener, url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, method="GET")
    try:
        with opener.open(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw)


def _post_json(opener, url: str, payload: dict, token: str) -> tuple[int, dict]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-OSMP-Token": token,
        },
        method="POST",
    )
    try:
        with opener.open(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw)


def _make_probe_doc(change: str, base_commit: str, channel: str = "global_lease_env_channel") -> dict:
    return {
        "schema_version": 3,
        "change": change,
        "base_commit": base_commit,
        "graph": {
            "symbols": [
                {"id": "src/a.py:compute", "file": "src/a.py", "start_line": 1, "end_line": 3, "exported": True},
                {"id": "src/b.py:entry", "file": "src/b.py", "start_line": 1, "end_line": 4, "exported": True},
            ],
            "call_edges": [["src/b.py:entry", "src/a.py:compute"]],
            "state_rw": [
                {"symbol": "src/a.py:compute", "channel": channel, "op": "write"},
                {"symbol": "src/b.py:entry", "channel": channel, "op": "read"},
            ],
            "entry_roots": ["src/b.py:entry"],
        },
    }


def _make_counterexamples_doc(change: str, summary: str = "zero input invariant shifted from 1 to 0") -> dict:
    return {
        "schema_version": 3,
        "change": change,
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
                "summary": summary,
                "repro_input": "x=0",
                "base_output": "1",
                "cand_output": "0",
            }
        ],
    }


def _setup_console_repo(tmp: str, change: str, diff_marker: str, signature: str = ""):
    repo = Path(tmp) / "repo"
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
    env = init_git_repo(repo)
    commit_all(repo, env, "baseline")
    base_commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout.strip()

    (repo / "src" / "a.py").write_text(
        f"{diff_marker} = 20261220\n\n"
        "def compute(x: int) -> int:\n"
        "    return x * 2\n",
        encoding="utf-8",
    )

    plan = make_valid_v3_plan(change)
    if signature:
        plan["architecture"]["modules"][0]["ports"][0]["signature"] = signature

    cdir = repo / "openspec" / "changes" / change
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    (cdir / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    probe_doc = _make_probe_doc(change, base_commit)
    (osmp_dir / "probe.json").write_text(
        json.dumps(probe_doc, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    ce_doc = _make_counterexamples_doc(change)
    (osmp_dir / "counterexamples.json").write_text(
        json.dumps(ce_doc, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return repo, cdir, plan, probe_doc, ce_doc


class TestArchifyEvidenceConsoleDirect(unittest.TestCase):
    def test_d1_canonical_review_projection_and_six_hash_truth_envelope(self):
        self.assertTrue(hasattr(plan_ir, "safe_archify_id"), "plan_ir 缺少 safe_archify_id")
        self.assertTrue(hasattr(plan_ir, "compute_truth_envelope"), "plan_ir 缺少 compute_truth_envelope")
        self.assertTrue(
            hasattr(plan_ir, "build_canonical_review_projection"),
            "plan_ir 缺少 build_canonical_review_projection",
        )

        id_a = plan_ir.safe_archify_id("unit:arch:mod_a")
        id_b = plan_ir.safe_archify_id("unit:arch:mod_b")
        self.assertRegex(id_a, r"^[a-zA-Z][a-zA-Z0-9_-]*$")
        self.assertRegex(id_b, r"^[a-zA-Z][a-zA-Z0-9_-]*$")
        self.assertEqual(id_a, plan_ir.safe_archify_id("unit:arch:mod_a"))
        self.assertNotEqual(id_a, id_b)

        with tempfile.TemporaryDirectory() as tmp:
            repo, cdir, plan, probe_doc, ce_doc = _setup_console_repo(
                tmp,
                "archify-d1-demo",
                "LIVE_DIFF_MARKER_TRUTH_ENV",
            )
            plan_path = cdir / "plan.json"
            probe_path = cdir / ".osmp" / "probe.json"
            src_a_path = repo / "src" / "a.py"
            ce_path = cdir / ".osmp" / "counterexamples.json"

            orig_plan_text = plan_path.read_text(encoding="utf-8")
            orig_probe_text = probe_path.read_text(encoding="utf-8")
            orig_src_a_text = src_a_path.read_text(encoding="utf-8")
            orig_ce_text = ce_path.read_text(encoding="utf-8")

            env6 = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertIsInstance(env6, dict)
            self.assertEqual(set(env6.keys()), TRUTH_ENVELOPE_KEYS)
            for key in TRUTH_ENVELOPE_KEYS:
                self.assertIsInstance(env6[key], str)
                self.assertTrue(env6[key].strip(), f"{key} 不得为空")

            mut_plan = copy.deepcopy(plan)
            mut_plan["contracts"][0]["then"] += "（真源演进）"
            plan_path.write_text(json.dumps(mut_plan, ensure_ascii=False, indent=2), encoding="utf-8")
            env_plan = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_plan["plan_semantic_sha256"], env6["plan_semantic_sha256"])
            plan_path.write_text(orig_plan_text, encoding="utf-8")

            mut_probe = _make_probe_doc(
                "archify-d1-demo",
                probe_doc["base_commit"],
                channel="global_lease_env_channel_v2",
            )
            probe_path.write_text(json.dumps(mut_probe, ensure_ascii=False, indent=2), encoding="utf-8")
            env_probe = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_probe["probe_sha256"], env6["probe_sha256"])
            probe_path.write_text(orig_probe_text, encoding="utf-8")

            src_a_path.write_text(orig_src_a_text + "# worktree delta\n", encoding="utf-8")
            env_tree = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_tree["cand_tree_sha256"], env6["cand_tree_sha256"])
            src_a_path.write_text(orig_src_a_text, encoding="utf-8")

            mut_ce = _make_counterexamples_doc(
                "archify-d1-demo",
                summary="zero input invariant shifted from 1 to 2",
            )
            ce_path.write_text(json.dumps(mut_ce, ensure_ascii=False, indent=2), encoding="utf-8")
            env_ce = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_ce["counterexamples_sha256"], env6["counterexamples_sha256"])
            ce_path.write_text(orig_ce_text, encoding="utf-8")

            proj = plan_ir.build_canonical_review_projection(
                plan,
                probe=probe_doc,
                counterexamples=ce_doc,
            )
            self.assertIsInstance(proj, dict)
            for req_key in (
                "base_architecture_spec",
                "head_architecture_spec",
                "attention_slices",
                "summary_buckets",
                "unit_bijection_map",
            ):
                self.assertIn(req_key, proj, f"CanonicalReviewProjection 缺少 {req_key}")

            expected_unit_ids = {u["unit_id"] for u in plan_ir.derive_review_units(plan)}
            self.assertGreater(len(expected_unit_ids), 0)
            self.assertIsInstance(proj["unit_bijection_map"], dict)
            self.assertEqual(set(proj["unit_bijection_map"].keys()), expected_unit_ids)

            serialized = json.dumps(proj, ensure_ascii=False)
            self.assertNotIn("LOW RISK", serialized)
            self.assertNotIn("MERGEABLE", serialized)

    def test_d2_archify_explainer_console_and_architecture_delta_zero_tab_silo(self):
        self.assertTrue(hasattr(logical_view, "resolve_archify_cli"), "logical_view 缺少 resolve_archify_cli")
        self.assertTrue(hasattr(logical_view, "check_view_drift"), "logical_view 缺少 check_view_drift")

        long_sig = (
            "compute_with_quorum_fencing_and_cas_envelope("
            "key: str, payload: bytes, expected_truth_envelope: str, "
            "retry_budget: int = 3, strict_isolation: bool = True"
            ") -> QuorumCommitReceipt"
        )
        self.assertGreater(len(long_sig), 130)

        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir, plan, _probe_doc, _ce_doc = _setup_console_repo(
                tmp,
                "archify-console-demo",
                "LIVE_DIFF_MARKER_ARCHIFY_CONSOLE",
                signature=long_sig,
            )
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))

            html_path = cdir / "LOGICAL_PLAN.html"
            self.assertTrue(html_path.is_file())
            html = html_out or html_path.read_text(encoding="utf-8")

            self.assertIn('data-archify-artifact="explainer"', html)
            self.assertIn('id="answer"', html)
            self.assertIn('id="osmp-truth-envelope"', html)

            delta_path = cdir / ".osmp" / "archify" / "ARCHITECTURE_DELTA.html"
            manifest_path = cdir / ".osmp" / "archify" / "view-manifest.json"
            self.assertTrue(delta_path.is_file(), f"缺少 {delta_path}")
            self.assertTrue(manifest_path.is_file(), f"缺少 {manifest_path}")

            drift_rc, drift_lines = logical_view.check_view_drift(str(cdir))
            self.assertEqual(drift_rc, 0, "\n".join(drift_lines))

            self.assertNotRegex(html, r"<(?:script|link)\b[^>]+https?://")
            self.assertNotRegex(html, r"[\U0001F300-\U0001FAFF]")

            for legacy_tok in ('class="view-tabs"', "frame-scrubber", "togglePlayer", "stepPlayer"):
                self.assertNotIn(legacy_tok, html, f"遗留旧版控件未清理: {legacy_tok}")

            unescaped = html_lib.unescape(html)
            self.assertIn(long_sig, unescaped)
            self.assertIn("global_lease_env_channel", unescaped)
            self.assertIn("LIVE_DIFF_MARKER_ARCHIFY_CONSOLE", unescaped)

            self.assertIn("HB-MUTATOR-001", html)
            self.assertNotIn("ruling-HB-MUTATOR-001", html)
            hb_idx = html.find("HB-MUTATOR-001")
            ce_idx = html.find("CE-INV-001")
            self.assertGreaterEqual(ce_idx, 0, "缺少软反例 CE-INV-001")
            if 0 <= hb_idx < ce_idx:
                self.assertNotIn('value="waive"', html[hb_idx:ce_idx], "hard_blocks 不得暴露 waive")
            self.assertNotRegex(html, r'HB-MUTATOR-001[^>]{0,200}value=["\']waive["\']')

            ce_region = html[ce_idx:ce_idx + 2500]
            for choice in ("reject", "waive", "fold_as_law"):
                self.assertIn(choice, ce_region, f"软反例 CE-INV-001 缺少裁决项 {choice}")

            units = plan_ir.derive_review_units(plan)
            self.assertGreater(len(units), 0)
            for unit in units:
                uid = unit["unit_id"]
                self.assertIn(f'data-unit-id="{uid}"', html)

            self.assertIn("osmp:v3:", html)
            self.assertIn("/api/feedback", html)
            self.assertIn("osmp feedback", html)

    def test_d3_cas_stale_guard_and_stateless_feedback_rework_loop(self):
        self.assertTrue(hasattr(osmp, "cmd_feedback"), "osmp 缺少 cmd_feedback")
        self.assertTrue(hasattr(osmp, "active_feedback_of"), "osmp 缺少 active_feedback_of")

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _env = setup_v2_demo_repo(tmp)
            rc_init, lines_init, step_init = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc_init, 0, step_init + "\n" + "\n".join(lines_init))
            self.assertIn("HUMAN_SIGN_CHECKPOINT", step_init)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            all_unit_ids = [u["unit_id"] for u in plan_ir.derive_review_units(plan)]
            self.assertGreater(len(all_unit_ids), 0)

            server, token, url = osmp.create_review_http_server(
                str(change),
                repo_root=str(repo),
                host="127.0.0.1",
                port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                base_url = url.rstrip("/")
                status_url = f"{base_url}/api/status"
                sign_url = f"{base_url}/api/sign"
                feedback_url = f"{base_url}/api/feedback"
                lock_path = change / ".osmp" / "plan.lock.json"
                feedback_path = change / ".osmp" / "feedback.json"

                code_st, st_body = _get_json(opener, status_url)
                self.assertEqual(code_st, 200, json.dumps(st_body, ensure_ascii=False))
                self.assertIn("truth_envelope", st_body)
                fresh_envelope = st_body["truth_envelope"]
                self.assertIsInstance(fresh_envelope, dict)
                self.assertEqual(set(fresh_envelope.keys()), TRUTH_ENVELOPE_KEYS)

                stale_envelope = dict(fresh_envelope)
                cur_plan_sha = stale_envelope["plan_semantic_sha256"]
                stale_envelope["plan_semantic_sha256"] = ("f" * 64) if cur_plan_sha != ("f" * 64) else ("0" * 64)
                code_409, resp_409 = _post_json(
                    opener,
                    sign_url,
                    {
                        "token": token,
                        "sha256": sha,
                        "ack": ack,
                        "approved_units": all_unit_ids,
                        "envelope": stale_envelope,
                    },
                    token,
                )
                self.assertEqual(code_409, 409, json.dumps(resp_409, ensure_ascii=False))
                self.assertIn("[osmp:视图真源过期]", json.dumps(resp_409, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                code_fb, resp_fb = _post_json(
                    opener,
                    feedback_url,
                    {
                        "token": token,
                        "envelope": fresh_envelope,
                        "items": [
                            {
                                "id": "FB-1",
                                "unit_id": all_unit_ids[0],
                                "panel_id": "p1",
                                "quote": "接口边界",
                                "body": FEEDBACK_TEXT,
                            }
                        ],
                    },
                    token,
                )
                self.assertEqual(code_fb, 200, json.dumps(resp_fb, ensure_ascii=False))
                self.assertTrue(feedback_path.is_file(), f"缺少 {feedback_path}")

                code_blocked, resp_blocked = _post_json(
                    opener,
                    sign_url,
                    {
                        "token": token,
                        "sha256": sha,
                        "ack": ack,
                        "approved_units": all_unit_ids,
                        "envelope": fresh_envelope,
                    },
                    token,
                )
                self.assertNotEqual(code_blocked, 200, json.dumps(resp_blocked, ensure_ascii=False))
                self.assertIn("[osmp:存在未决批注]", json.dumps(resp_blocked, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                rc_cli_sign, lines_cli_sign = osmp.cmd_sign(
                    str(change),
                    sha,
                    given_ack=ack,
                    repo_root=str(repo),
                )
                self.assertNotEqual(rc_cli_sign, 0)
                self.assertIn("[osmp:存在未决批注]", "\n".join(lines_cli_sign))
                self.assertFalse(lock_path.exists())

                rc_repair, lines_repair, repair_out = osmp.cmd_step(str(change), repo_root=str(repo))
                self.assertEqual(rc_repair, 0, repair_out + "\n" + "\n".join(lines_repair))
                self.assertIn("NEXT_TASK_TYPE: OMEGA_PLAN_REPAIR", repair_out)
                self.assertIn("FEEDBACK_PENDING", repair_out)
                self.assertIn(FEEDBACK_TEXT, repair_out)

                evolved_plan = copy.deepcopy(plan)
                evolved_plan["contracts"][0]["then"] += "（缓存失效收归主权模块）"
                (change / "plan.json").write_text(
                    json.dumps(evolved_plan, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

                code_st2, st_body2 = _get_json(opener, status_url)
                self.assertEqual(code_st2, 200, json.dumps(st_body2, ensure_ascii=False))
                new_envelope = st_body2["truth_envelope"]
                new_sha = st_body2["current_sha256"]
                new_ack = st_body2["current_ack_digest"]
                new_units = st_body2["required_units"]
                self.assertNotEqual(new_sha, sha)

                rc_resume, lines_resume, resume_out = osmp.cmd_step(str(change), repo_root=str(repo))
                self.assertEqual(rc_resume, 0, resume_out + "\n" + "\n".join(lines_resume))
                self.assertIn("HUMAN_SIGN_CHECKPOINT", resume_out)

                code_200, resp_200 = _post_json(
                    opener,
                    sign_url,
                    {
                        "token": token,
                        "sha256": new_sha,
                        "ack": new_ack,
                        "approved_units": new_units,
                        "envelope": new_envelope,
                    },
                    token,
                )
                self.assertEqual(code_200, 200, json.dumps(resp_200, ensure_ascii=False))
                self.assertTrue(lock_path.is_file(), f"缺少 {lock_path}")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_d4_checkcov_antipattern_docs_wiring_and_self_bootstrap(self):
        rules_text = (ROOT / "scripts" / "rules.tsv").read_text(encoding="utf-8")
        for rule_id in (
            "view:archify依赖缺失",
            "view:archify编译失败",
            "osmp:视图真源过期",
            "osmp:存在未决批注",
        ):
            self.assertIn(rule_id, rules_text, f"scripts/rules.tsv 缺少规则 {rule_id}")

        ap_rc, ap_lines = antipattern.check_coverage()
        self.assertEqual(ap_rc, 0, "\n".join(ap_lines))

        for rel_doc in ("SKILL.md", "apply-orchestration.md", "review-checklist.md", "scripts/validate.sh"):
            doc_text = (ROOT / rel_doc).read_text(encoding="utf-8")
            self.assertIn("archify", doc_text, f"{rel_doc} 未接线 archify")
            self.assertIn("osmp feedback", doc_text, f"{rel_doc} 未接线 osmp feedback")
            self.assertTrue(
                any(tok in doc_text for tok in ("6-Hash", "truth_envelope", "VIEW_STALE")),
                f"{rel_doc} 未接线 6-Hash / truth_envelope / VIEW_STALE",
            )


if __name__ == "__main__":
    unittest.main()
