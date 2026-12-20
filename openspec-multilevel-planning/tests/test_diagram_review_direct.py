"""diagram-review-and-direct-sign 用户视角端到端直译症状锚（首日红锚，收尾全绿）。

D1: plan_ir 消除 key=val 机器拼接文字墙，导出通顺人话审阅焦点与四类图表认知决策单元 derive_review_units，保持 R42 确认摘要零退化。
D2: logical_view 离线零 CDN 零 emoji 渲染五类原生 SVG 工程图、图上右上角原位批准开关、顶部浮动进度跳转与折叠明细表。
D3: osmp step 与 HTML 输出真实绝对路径直跑命令、file:// 剪贴板回退及 127.0.0.1 一次性会话令牌微服务端一键直签，拦截错误令牌与漏批单元。
D4: checkcov、antipattern coverage、技能四件套文档接线 osmp review 与本变更五图自举闭合。
"""
import copy
import json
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

import logical_view
import osmp
import plan_ir
from tests.test_arch_logic_delta_direct import sample_v2_plan_dict, setup_v2_demo_repo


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


class TestDiagramReviewDirect(unittest.TestCase):
    def test_d1_ir_aggregates_diagram_review_units_with_plain_language_and_preserves_ack(self):
        v2_plan = sample_v2_plan_dict()
        self.assertTrue(hasattr(plan_ir, "derive_review_units"), "plan_ir 缺少 derive_review_units")

        checkpoints = plan_ir.derive_review_checkpoints(v2_plan)
        units = plan_ir.derive_review_units(v2_plan)

        self.assertIsInstance(units, list)
        self.assertGreater(len(units), 0)
        self.assertTrue(all(isinstance(u, dict) for u in units))

        kinds = {u["kind"] for u in units}
        self.assertTrue({"adr", "architecture", "sequence", "state_machine"}.issubset(kinds), str(kinds))

        str_fields = ("unit_id", "kind", "view_id", "target_id", "title", "impact_hint")
        list_fields = ("checkpoint_ids", "checkpoints", "leaves")
        for u in units:
            for key in str_fields:
                self.assertIn(key, u)
                self.assertIsInstance(u[key], str)
                self.assertTrue(u[key].strip(), f"{key} 为空")
            for key in list_fields:
                self.assertIn(key, u)
                self.assertIsInstance(u[key], list)
                self.assertGreater(len(u[key]), 0, f"{key} 为空")

        unit_by_id = {u["unit_id"]: u for u in units}
        self.assertEqual(len(unit_by_id), len(units))

        for cp in checkpoints:
            self.assertIn("unit_id", cp)
            self.assertIn(cp["unit_id"], unit_by_id)
            self.assertIn(cp["id"], unit_by_id[cp["unit_id"]]["checkpoint_ids"])

        union_cp_ids = set()
        for u in units:
            union_cp_ids.update(u["checkpoint_ids"])
        self.assertEqual(union_cp_ids, {cp["id"] for cp in checkpoints})

        banned_kv_walls = (
            "owner=",
            "derived_from=",
            "invalidated_by=",
            "rebuilt_by=",
            "failure_post(disk=",
        )
        for cp in checkpoints:
            for field in ("title", "detail"):
                for tok in banned_kv_walls:
                    self.assertNotIn(tok, cp[field])
        for u in units:
            for field in ("title", "impact_hint"):
                for tok in banned_kv_walls:
                    self.assertNotIn(tok, u[field])

        base_ack = plan_ir.review_ack_digest(v2_plan)

        mut_port = copy.deepcopy(v2_plan)
        mut_port["architecture"]["modules"][0]["ports"][0]["signature"] += " / clear() -> None"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_port), base_ack)

        mut_edge = copy.deepcopy(v2_plan)
        mut_edge["architecture"]["edges"][0]["reason"] += "（附加边界说明）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_edge), base_ack)

        mut_state = copy.deepcopy(v2_plan)
        mut_state["architecture"]["state_ownership"][1]["rebuilt_by"] += "（零本地副本）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_state), base_ack)

        mut_seq = copy.deepcopy(v2_plan)
        mut_seq["core_logic"]["sequences"][0]["fork"]["branch_after"][0]["action"] += "（校验版本）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_seq), base_ack)

        mut_sm = copy.deepcopy(v2_plan)
        mut_sm["core_logic"]["state_machines"][0]["transitions"][0]["failure_post"]["retry"] += "（幂等重试）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_sm), base_ack)

    def test_d2_html_renders_five_native_svg_diagrams_and_inplace_unit_approvals(self):
        v2_plan = sample_v2_plan_dict()
        with tempfile.TemporaryDirectory() as tmp:
            change_dir = Path(tmp) / "openspec" / "changes" / "demo-v2"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps(v2_plan, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            rc, lines, html_out = logical_view.render_html(str(change_dir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html_file = change_dir / "LOGICAL_PLAN.html"
            self.assertTrue(html_file.is_file())
            html = html_out or html_file.read_text(encoding="utf-8")

            self.assertNotRegex(html, r"<(?:script|link)\b[^>]+https?://")
            self.assertNotRegex(html, r"[\U0001F300-\U0001FAFF]")
            for legacy_tok in ('class="view-tabs"', "frame-scrubber", "togglePlayer", "stepPlayer"):
                self.assertNotIn(legacy_tok, html)

            self.assertIn('data-archify-artifact="explainer"', html)
            self.assertIn('id="answer"', html)
            self.assertIn('id="osmp-truth-envelope"', html)
            self.assertIn('id="osmp-delta-dialog"', html)
            self.assertIn('id="work-orders-dag"', html)
            self.assertTrue((change_dir / ".osmp" / "archify" / "ARCHITECTURE_DELTA.html").is_file())
            self.assertIn("<svg", html)
            for pill in ("DISK", "MEM", "RETRY"):
                self.assertIn(pill, html)

            self.assertTrue(hasattr(plan_ir, "derive_review_units"), "plan_ir 缺少 derive_review_units")
            units = plan_ir.derive_review_units(v2_plan)
            self.assertGreater(len(units), 0)
            self.assertRegex(html, r"""type=['"]checkbox['"]""")
            for u in units:
                uid = u["unit_id"]
                self.assertIn(f'data-unit-id="{uid}"', html)
                self.assertIn(f'data-jump-unit="{uid}"', html)

            self.assertNotIn("owner=", html)
            self.assertNotIn("failure_post(disk=", html)
            self.assertIn("<details", html)

    def test_d3_resolved_commands_clipboard_fallback_and_osmp_review_one_click_sign(self):
        validate_sh_abs = str((SCRIPTS / "validate.sh").resolve())

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_v2_demo_repo(tmp)
            change_abs = str(change.resolve())

            rc, lines, step_out = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc, 0, step_out + "\n" + "\n".join(lines))
            self.assertIn("HUMAN_SIGN_CHECKPOINT", step_out)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertNotIn(f"--ack {ack}", step_out)
            self.assertIn(validate_sh_abs, step_out)
            self.assertIn(change_abs, step_out)
            self.assertIn("osmp review", step_out)

            html_path = change / "LOGICAL_PLAN.html"
            self.assertTrue(html_path.is_file())
            disk_html = html_path.read_text(encoding="utf-8")
            self.assertIn(validate_sh_abs, disk_html)
            self.assertIn("execCommand", disk_html)
            self.assertIn("/api/sign", disk_html)
            self.assertNotIn("bash scripts/validate.sh osmp sign openspec/changes/", disk_html)

            self.assertTrue(hasattr(osmp, "create_review_http_server"), "osmp 缺少 create_review_http_server")
            self.assertTrue(hasattr(plan_ir, "derive_review_units"), "plan_ir 缺少 derive_review_units")
            units = plan_ir.derive_review_units(plan)
            all_unit_ids = [u["unit_id"] for u in units]
            self.assertGreaterEqual(len(all_unit_ids), 2)

            server, token, url = osmp.create_review_http_server(
                str(change),
                repo_root=str(repo),
                host="127.0.0.1",
                port=0,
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
                self.assertIn("__OSMP_LIVE_REVIEW__", live_html)
                self.assertIn(token, live_html)
                self.assertNotIn(token, html_path.read_text(encoding="utf-8"))

                sign_url = url.rstrip("/") + "/api/sign"
                lock_path = change / ".osmp" / "plan.lock.json"

                code_403, resp_403 = _post_json(
                    opener,
                    sign_url,
                    {
                        "token": "wrong-session-token",
                        "sha256": sha,
                        "ack": ack,
                        "approved_units": all_unit_ids,
                    },
                    "wrong-session-token",
                )
                self.assertEqual(code_403, 403, json.dumps(resp_403, ensure_ascii=False))
                self.assertIn("[osmp:审阅会话令牌非法]", json.dumps(resp_403, ensure_ascii=False))
                self.assertFalse(lock_path.exists())

                code_400, resp_400 = _post_json(
                    opener,
                    sign_url,
                    {
                        "token": token,
                        "sha256": sha,
                        "ack": ack,
                        "approved_units": all_unit_ids[:-1],
                    },
                    token,
                )
                self.assertEqual(code_400, 400, json.dumps(resp_400, ensure_ascii=False))
                serialized_400 = json.dumps(resp_400, ensure_ascii=False)
                self.assertIn("[osmp:审阅焦点未确认]", serialized_400)
                self.assertIn("R42", serialized_400)
                self.assertFalse(lock_path.exists())

                code_200, resp_200 = _post_json(
                    opener,
                    sign_url,
                    {
                        "token": token,
                        "sha256": sha,
                        "ack": ack,
                        "approved_units": all_unit_ids,
                    },
                    token,
                )
                self.assertEqual(code_200, 200, json.dumps(resp_200, ensure_ascii=False))
                self.assertIs(resp_200.get("ok"), True)
                self.assertEqual(resp_200.get("status"), "SIGNED")
                self.assertTrue(lock_path.is_file())
                lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
                self.assertEqual(lock_data.get("semantic_sha256"), sha)
                self.assertEqual(lock_data.get("ack_digest"), ack)

                signed_html = html_path.read_text(encoding="utf-8")
                self.assertEqual(logical_view.lock_status_of(change)["status"], "SIGNED")
                self.assertIn("SIGNED", signed_html)
                self.assertNotIn(token, signed_html)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

        with tempfile.TemporaryDirectory() as tmp_cli, tempfile.TemporaryDirectory() as unrelated_dir:
            repo_cli, change_cli, env_cli = setup_v2_demo_repo(tmp_cli)
            osmp.cmd_step(str(change_cli), repo_root=str(repo_cli))
            plan_cli = plan_ir.load_plan(str(change_cli))
            sha_cli = plan_ir.semantic_hash(plan_cli)
            ack_cli = plan_ir.review_ack_digest(plan_cli)

            self.assertTrue(hasattr(logical_view, "build_cli_commands"), "logical_view 缺少 build_cli_commands")
            cmds = logical_view.build_cli_commands(str(change_cli), sha_cli, ack_cli)
            self.assertIsInstance(cmds, dict)
            self.assertIn("sign_cmd", cmds)
            proc = subprocess.run(
                cmds["sign_cmd"],
                shell=True,
                cwd=unrelated_dir,
                env=env_cli,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((change_cli / ".osmp" / "plan.lock.json").is_file())

    def test_d4_docs_wiring_checkcov_and_self_bootstrap_closure(self):
        check_cov = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "checkcov", str(SCRIPTS / "rules.tsv")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(check_cov.returncode, 0, check_cov.stdout + check_cov.stderr)

        ap_cov = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "antipattern", "coverage"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ap_cov.returncode, 0, ap_cov.stdout + ap_cov.stderr)

        for rel_doc in ("SKILL.md", "apply-orchestration.md", "review-checklist.md", "scripts/validate.sh"):
            doc_text = (ROOT / rel_doc).read_text(encoding="utf-8")
            self.assertIn("osmp review", doc_text, f"{rel_doc} 未接线 osmp review")

        skill_md = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("SVG", skill_md)
        self.assertIn("原位", skill_md)

        self_change = ROOT / "openspec" / "changes" / "diagram-review-and-direct-sign"
        if self_change.is_dir():
            rc_self, lines_self = plan_ir.validate_plan(
                plan_ir.load_plan(str(self_change)),
                repo_root=str(ROOT),
                change_dir=str(self_change),
            )
            self.assertEqual(rc_self, 0, "\n".join(lines_self))
            self_html = (self_change / "LOGICAL_PLAN.html").read_text(encoding="utf-8")
            for svg_kind in (
                'data-svg-kind="sequence"',
                'data-svg-kind="state_machine"',
                'data-svg-kind="work_order_dag"',
            ):
                self.assertIn(svg_kind, self_html)
            self.assertNotIn("owner=", self_html)


if __name__ == "__main__":
    unittest.main()
