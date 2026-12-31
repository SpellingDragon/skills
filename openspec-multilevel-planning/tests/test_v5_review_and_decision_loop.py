#!/usr/bin/env python3
"""V5 end-to-end regression tests for the review workbench, candidate loop, and sign-time binding."""

from __future__ import annotations

import copy
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import discovery_engine  # noqa: E402
import ephemeral_engine  # noqa: E402
import logical_view  # noqa: E402
import model_delta  # noqa: E402
import model_projection  # noqa: E402
import osmp  # noqa: E402
import plan_ir  # noqa: E402
import project_model  # noqa: E402

REMOVED_HANDROLLED_IDS = (
    'id="osmp-focus-inspector"',
    'id="osmp-fork-highlights"',
    'id="osmp-question-chips"',
    'id="osmp-quick-chips"',
    'id="osmp-hierarchy-expand"',
    'id="osmp-roundtrip-chain"',
)

EVIDENCE_TIER_KEYS = (
    "behavior_tested",
    "symbol_verified",
    "structure_only",
    "unverified",
    "stale_or_counter",
)

def _prov(source_kind: str = "human", contributor: str = "alice", origin: str = "spec") -> dict:
    return {"source_kind": source_kind, "contributor": contributor, "origin": origin}


def _find_archify_bin() -> Path | None:
    which = shutil.which("archify")
    if which:
        return Path(which)
    candidate = Path.home() / ".local" / "bin" / "archify"
    if candidate.is_file() and os.access(str(candidate), os.X_OK):
        return candidate
    return None


def _init_git_repo(repo: Path) -> str:
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="tester",
        GIT_AUTHOR_EMAIL="tester@example.com",
        GIT_COMMITTER_NAME="tester",
        GIT_COMMITTER_EMAIL="tester@example.com",
    )
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True, env=env)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def _run_osmp_cli(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "osmp.py"), *args],
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
    )


def _http_req(
    addr: tuple[str, int],
    method: str,
    path: str,
    *,
    body: dict | None = None,
    headers: dict | None = None,
) -> tuple[int, str]:
    conn = http.client.HTTPConnection(addr[0], addr[1], timeout=5)
    try:
        hdrs = dict(headers or {})
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("Content-Length", str(len(raw)))
        conn.request(method, path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        return resp.status, data
    finally:
        conn.close()


def _extract_style_block(html_text: str) -> str:
    match = re.search(
        r'<style\b[^>]*id="osmp-model-workbench-styles"[^>]*>([\s\S]*?)</style>',
        html_text,
        re.IGNORECASE,
    )
    assert match is not None, "missing <style id='osmp-model-workbench-styles'>"
    return match.group(1)


def _assert_typography_and_responsive(testcase: unittest.TestCase, html_text: str) -> None:
    css = _extract_style_block(html_text)
    px_sizes = [int(x) for x in re.findall(r"font-size\s*:\s*(\d+)px", css)]
    px_sizes.extend(int(x) for x in re.findall(r"font\s*:[^;]*?\b(\d+)px\s*/", css))
    testcase.assertTrue(px_sizes, "no font-size rules found in workbench CSS")
    too_small = [s for s in px_sizes if s < 14]
    testcase.assertEqual(too_small, [], f"found font sizes < 14px: {too_small}")
    testcase.assertTrue(any(s >= 16 for s in px_sizes), f"missing >=16px body typography: {sorted(set(px_sizes))}")
    testcase.assertIn(16, px_sizes)
    testcase.assertIn("max-width: 768px", css)
    testcase.assertIn("flex-wrap: wrap", css)
    testcase.assertIn("overflow-x: clip", css)
    testcase.assertIn("max-width: 100%", css)
    testcase.assertIsNone(re.search(r"\bmain\s+(?:p|li|body)\s*\{[^}]*font-size", css))


def _build_large_model() -> dict:
    """Build a valid model with >= 500 first-class objects across all model kinds and 5 evidence tiers."""
    model = project_model.empty_model("large-review-demo")
    sha_a = "111122223333444455556666777788889999aaaabbbbccccddddeeeeffff0000"
    sha_b = "aaaabbbbccccddddeeeeffff0000111122223333444455556666777788889999"
    sha_c = "bbbbccccddddeeeeffff0000111122223333444455556666777788889999aaaa"

    # 20 evidence records covering all 5 tiers (4 each)
    for i in range(4):
        beh_cmd = f"python3 -m unittest tests.test_orders_{i}"
        model["evidence"].append({
            "id": f"ev-beh-{i}",
            "kind": "evidence",
            "evidence_type": "test",
            "path": "src/orders.py",
            "symbol": "submit_order" if i == 0 else f"handler_{i}",
            "status": "verified",
            "verification_kind": "behavior_tested",
            "content_sha256": sha_a,
            "command": beh_cmd,
            "execution_receipt": {
                "exit_code": 0,
                "executed_at": "2026-12-30T00:00:00Z",
                "subject_sha256": sha_a,
                "command_sha256": hashlib.sha256(beh_cmd.encode("utf-8")).hexdigest(),
                "runner": "unittest-runner",
                "output_excerpt": "42 passed in 0.31s" if i == 0 else f"{10 + i} passed",
            },
            "provenance": _prov("execution_receipt", "ci", "unittest"),
        })
        model["evidence"].append({
            "id": f"ev-sym-{i}",
            "kind": "evidence",
            "evidence_type": "source",
            "path": "src/orders.py",
            "symbol": f"dedup_key_{i}",
            "status": "verified",
            "verification_kind": "symbol_verified",
            "content_sha256": sha_b,
            "provenance": _prov("source_scan", "scan", "src/orders.py"),
        })
        model["evidence"].append({
            "id": f"ev-file-{i}",
            "kind": "evidence",
            "evidence_type": "source",
            "path": "src/store.py",
            "status": "verified",
            "verification_kind": "file_exists",
            "content_sha256": sha_c,
            "provenance": _prov("source_scan", "scan", "src/store.py"),
        })
        model["evidence"].append({
            "id": f"ev-decl-{i}",
            "kind": "evidence",
            "evidence_type": "command",
            "path": "src/orders.py",
            "command": f"echo verify_{i}",
            "status": "inferred",
            "verification_kind": "command_declared",
            "provenance": _prov("human", "alice", "note"),
        })
        model["evidence"].append({
            "id": f"ev-cnt-{i}",
            "kind": "evidence",
            "evidence_type": "test",
            "path": "src/store.py",
            "status": "stale",
            "verification_kind": "counter_example",
            "refuted": True,
            "execution_receipt": {
                "exit_code": 1,
                "executed_at": "2026-12-30T00:00:00Z",
                "runner": "replay-check",
                "output_excerpt": f"AssertionError: duplicate ledger entry #{i}",
            },
            "provenance": _prov("execution_receipt", "ci", "replay"),
        })

    # 80 concepts
    for i in range(80):
        ev_refs = ["ev-beh-0"] if i == 0 else ([f"ev-sym-{i % 4}"] if i < 20 else [])
        model["concepts"].append({
            "id": f"concept-{i:03d}",
            "kind": "concept",
            "title": f"领域概念 {i:03d}",
            "description": f"Large-scale concept entry #{i:03d}",
            "evidence": ev_refs,
            "provenance": _prov("human", "alice", "spec"),
        })

    # 60 capabilities
    for i in range(60):
        model["capabilities"].append({
            "id": f"cap-{i:03d}",
            "kind": "capability",
            "title": f"系统能力 {i:03d}",
            "evidence": [f"ev-beh-{i % 4}"] if i < 12 else [],
            "provenance": _prov("human", "alice", "spec"),
        })

    # 60 components + edges
    for i in range(60):
        ev_refs = ["ev-beh-0", "ev-sym-0"] if i == 0 else ([f"ev-file-{i % 4}"] if i < 16 else [])
        model["architecture"]["components"].append({
            "id": f"comp-{i:03d}",
            "kind": "component",
            "label": f"服务组件 {i:03d}",
            "path_prefix": "src/orders.py" if i % 2 == 0 else "src/store.py",
            "evidence": ev_refs,
            "provenance": _prov("source_scan", "scan", "src/orders.py"),
        })
        if i > 0:
            model["architecture"]["edges"].append({
                "id": f"edge-{i:03d}",
                "from": f"comp-{i - 1:03d}",
                "to": f"comp-{i:03d}",
                "contract": f"contract-{i:03d}",
            })

    # 20 domains x (3 mechanisms + 3 scenarios) = 140 objects
    for d in range(20):
        did = f"domain-{d:02d}"
        mechs = []
        scens = []
        for j in range(3):
            mid = f"mech-{d:02d}-{j}"
            sid = f"scen-{d:02d}-{j}"
            mechs.append({
                "id": mid,
                "kind": "mechanism",
                "title": f"机制 {d:02d}-{j}",
                "domain": did,
                "components": [f"comp-{(d * 3 + j) % 60:03d}"],
                "evidence": [f"ev-sym-{j % 4}"],
                "provenance": _prov("human", "alice", "spec"),
            })
            scens.append({
                "id": sid,
                "kind": "scenario",
                "title": f"场景 {d:02d}-{j}",
                "domain": did,
                "mechanisms": [mid],
                "components": [f"comp-{(d * 3 + j) % 60:03d}"],
                "evidence": [f"ev-decl-{j % 4}" if d % 2 == 0 else f"ev-cnt-{j % 4}"],
                "provenance": _prov("human", "alice", "spec"),
            })
        model["domains"][did] = {
            "id": did,
            "kind": "domain",
            "title": f"业务域 {d:02d}",
            "responsibility": f"域职责说明 {d:02d}",
            "mechanisms": mechs,
            "scenarios": scens,
            "provenance": _prov("human", "alice", "spec"),
        }

    # 60 data_model objects
    for i in range(60):
        model["data_model"].append({
            "id": f"data-{i:03d}",
            "kind": "data_object",
            "title": f"数据对象 {i:03d}",
            "schema": {"id": "string", "seq": "int"},
            "provenance": _prov("human", "alice", "spec"),
        })

    # 60 constraints (contracts)
    for i in range(60):
        model["constraints"].append({
            "id": f"con-{i:03d}",
            "kind": "constraint",
            "title": f"契约约束 {i:03d}",
            "statement": f"Invariant #{i:03d} holds under retries",
            "evidence": [f"ev-beh-{i % 4}"] if i < 8 else [],
            "provenance": _prov("human", "alice", "spec"),
        })

    # 40 decisions
    for i in range(40):
        model["decisions"].append({
            "id": f"dec-{i:03d}",
            "kind": "decision",
            "title": f"架构决策 {i:03d}",
            "decision": f"Adopt policy #{i:03d}",
            "status": "accepted",
            "provenance": _prov("human", "alice", "adr"),
        })

    model["manifest"]["baseline_state"] = "complete"
    model["manifest"]["revision"] = project_model.compute_model_revision(model)
    return model


def _make_v3_plan(change_name: str, *, witness_script: str = "harness/symptom_witness") -> dict:
    return {
        "schema_version": 3,
        "change": change_name,
        "why": "Verify V5 review workbench and decision loop end-to-end.",
        "allow_test_touches": False,
        "expected_breaks": [],
        "symptom": {
            "user_quotes": [{"id": "S1", "quote": "需要验证审阅拍板、反馈结案与模型绑定联检闭环"}],
            "witness_script": witness_script,
            "anchor_test": {
                "command": witness_script,
                "test_cases": ["symptom_witness"],
                "red_log": "acceptance/red/symptom.log",
            },
            "must_answer_no": {
                "question": "是否允许绕过未决取舍或模型绑定漂移直接签核？",
                "answer": "不会。仅在协作收敛且模型绑定对齐后放行签核。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "Enforce model binding consistency at sign time",
                "decision": "Block signing when collaboration blockers remain or model binding drifts.",
                "rejected_alternatives": [{"option": "Skip check", "reason": "Permits stale plan signing"}],
                "tradeoff": "Requires recompiling plan after delta modifications.",
                "high_risk": False,
                "leaves": ["core#01.1"],
            }
        ],
        "domains": [
            {
                "id": "core",
                "milestone": "M1: Core",
                "responsibility": "Core service logic",
                "depends_on": [],
                "interface": "run_core",
                "forbidden": "No external side effects",
                "capability": "core-cap",
                "design_notes": "Keep core minimal.",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "Implement core handler",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["src/core.py"],
                        "weight": 1.0,
                        "atomic_reason": "",
                        "verify": "harness/wo_verify",
                        "anchors": {"pos": [], "neg": [], "consumer": ""},
                    }
                ],
            }
        ],
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "title": "Core returns deterministic output",
                "when": "core handler runs",
                "then": "returns expected marker",
                "witness": "test",
                "leaf": "core#01.1",
                "test": "symptom_witness",
                "command": witness_script,
                "red_log": "-",
                "mutation": "-",
                "require": "-",
                "forbid": "-",
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": [
                {
                    "id": "core",
                    "label": "Core",
                    "path_prefix": "src",
                    "role": "Core domain module",
                    "op": "modify",
                    "leaves": ["core#01.1"],
                    "ports": [
                        {
                            "name": "core_port",
                            "signature": "run_core() -> str",
                            "symbols": ["run_core"],
                            "op": "modify",
                            "breaking": False,
                            "leaves": ["core#01.1"],
                        }
                    ],
                }
            ],
            "edges": [],
            "forbidden_edges": [],
            "state_ownership": [
                {
                    "id": "core_state",
                    "kind": "authority",
                    "carrier": "src/core.py",
                    "owner_module": "core",
                    "derived_from": "-",
                    "invalidated_by": "-",
                    "rebuilt_by": "-",
                    "op": "keep",
                    "leaves": ["core#01.1"],
                }
            ],
        },
        "core_logic": {
            "state_machines": [
                {
                    "id": "SM-CORE",
                    "title": "Core lifecycle",
                    "states": ["idle", "done"],
                    "invariants": ["done is terminal"],
                    "transitions": [
                        {
                            "id": "T1",
                            "from_state": "idle",
                            "to_state": "done",
                            "event": "run",
                            "guard": "valid",
                            "action": "complete_run",
                            "op": "add",
                            "failure_post": {
                                "disk": "unchanged",
                                "memory": "remain_idle",
                                "retry": "idempotent",
                            },
                            "leaves": ["core#01.1"],
                        }
                    ],
                    "leaves": ["core#01.1"],
                }
            ],
            "sequences": [],
        },
        "design_brief": {
            "background_and_goals": {
                "pain_point": "Need verified binding between model delta and signed plan.",
                "goal": "Block drifted or unresolved plans at sign time.",
                "scope_boundary": "Core module only.",
            },
            "conceptual_architecture": {
                "overview": "Single core module checked against model binding.",
                "components": [
                    {"id": "core", "name": "Core", "responsibility": "Runs core logic", "change": "modify"}
                ],
                "walkthrough": [
                    {"title": "Check", "explanation": "Validate readiness before sign."},
                    {"title": "Recompile", "explanation": "Realign model binding after delta edit."},
                ],
            },
            "core_algorithms": [
                {
                    "id": "ALG-1",
                    "title": "Sign readiness check",
                    "diagram_ref": "SM-CORE",
                    "preconditions": "Plan and optional model binding present.",
                    "core_mechanics": ["Check collaboration blockers.", "Verify target revision."],
                    "invariants": "Zero interference for legacy plans.",
                    "leaves": ["core#01.1"],
                }
            ],
            "tradeoffs": [
                {
                    "adr_id": "ADR-1",
                    "topic": "Model binding consistency",
                    "chosen": "Verify target revision on sign",
                    "rejected": "Skip binding check",
                    "impact": "Plan must be recompiled after delta edits",
                }
            ],
        },
    }


def _assemble_proj_for_inject(
    base_model: dict,
    *,
    mode: str,
    target_model: dict | None,
    delta: dict | None,
    collab_state: dict,
    candidates: dict,
    root: Path,
    change_dir: Path,
    candidate_id: str | None,
    drift_report: dict | None = None,
) -> dict:
    proj = model_projection.project_views(
        base_model,
        mode=mode,
        target_model=target_model,
        delta=delta,
        collab_state=collab_state,
        candidates=candidates,
        drift_report=drift_report,
        root=root,
        output_name=f"{mode}.html",
    )
    dr = drift_report if isinstance(drift_report, dict) else {}
    proj["drift_report"] = dr
    proj["drift_findings"] = dr.get("findings") or []
    proj["blocking_findings"] = dr.get("blocking_findings") or []
    proj["background_findings"] = dr.get("background_findings") or []
    proj["has_blocking_drift"] = bool(dr.get("has_blocking_drift"))
    proj["change_dir"] = str(change_dir)
    proj["change_id"] = change_dir.name
    proj["candidate_id"] = candidate_id
    proj["has_plan_view"] = True
    proj["plan_view_url"] = "/plan"
    proj["candidates"] = candidates
    inspected = target_model if isinstance(target_model, dict) else base_model
    proj["evidence_details"] = logical_view._extract_evidence_details(inspected)
    proj["discovery"] = discovery_engine.derive_actions(
        base_model, collab_state, candidates=candidates, drift_report=drift_report
    )
    proj["collaboration"] = collab_state
    proj["candidate_summaries"] = logical_view._collect_candidate_summaries(
        proj,
        active_candidate_id=str(candidate_id or ""),
        selected_candidate=str(collab_state.get("selected_candidate") or ""),
    )
    return proj


class TestV5ReviewAndDecisionLoop(unittest.TestCase):
    def test_large_model_three_mode_workbench_typography_and_evidence(self) -> None:
        base = _build_large_model()
        first_class_count = len(project_model._iter_first_class_objects(base))
        self.assertGreaterEqual(first_class_count, 500, f"expected >= 500 objects, got {first_class_count}")

        val_res = project_model.validate_model(base, root=None)
        self.assertTrue(val_res["ok"], f"large fixture model failed validation: {val_res['errors'][:5]}")

        archify_bin = _find_archify_bin()
        base_rev = base["manifest"]["revision"]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            change = root / "openspec" / "changes" / "large-wb"
            change.mkdir(parents=True)
            (change / "plan.json").write_text(json.dumps({"change": "large-wb"}), encoding="utf-8")

            delta_a = {
                "schema_version": 1,
                "candidate_id": "cand-a",
                "base_revision": base_rev,
                "summary": "重命名账本组件",
                "operations": [{"op": "rename", "id": "comp-001", "new_id": "comp-ledger"}],
            }
            delta_b = {
                "schema_version": 1,
                "candidate_id": "cand-b",
                "base_revision": base_rev,
                "summary": "新增唯一约束概念",
                "operations": [
                    {
                        "op": "add",
                        "kind": "concept",
                        "value": {
                            "id": "concept-unique-idx",
                            "kind": "concept",
                            "title": "唯一索引约束",
                            "provenance": _prov("human", "bob", "alt"),
                        },
                    }
                ],
            }
            pkg_a = model_delta.create_candidate(base, delta_a, candidate_id="cand-a", root=root, validate=False)
            pkg_b = model_delta.create_candidate(base, delta_b, candidate_id="cand-b", root=root, validate=False)
            candidates = {"cand-a": pkg_a, "cand-b": pkg_b}

            collab = discovery_engine.init_collaboration(base, change="large-wb", mode="rough_idea")
            collab["selected_candidate"] = "cand-a"
            drift_report = {
                "has_drift": True,
                "has_blocking_drift": True,
                "blocking_findings": [{"object_id": "comp-000", "code": "sig_changed", "detail": "阻塞性签名漂移"}],
                "background_findings": [{"object_id": "comp-002", "code": "doc_note", "detail": "背景说明漂移"}],
                "findings": [],
            }

            rendered_by_mode: dict[str, str] = {}
            used_real_archify = False
            for mode in ("project", "co_creation", "change_review"):
                if mode == "project" and archify_bin is not None:
                    with patch.dict(os.environ, {"OSMP_ARCHIFY_BIN": str(archify_bin)}):
                        rc, lines, out_file = logical_view.render_model_html(
                            base,
                            output_path=root / "views" / f"{mode}.html",
                            mode=mode,
                            collab_state=collab,
                            candidates=candidates,
                            drift_report=drift_report,
                            root=root,
                            cache_dir=root / "archify-cache",
                            change_dir=change,
                        )
                    self.assertEqual(rc, 0, f"render_model_html({mode}) failed: {lines}")
                    rendered_by_mode[mode] = Path(out_file).read_text(encoding="utf-8")
                    used_real_archify = True
                else:
                    proj = _assemble_proj_for_inject(
                        base,
                        mode=mode,
                        target_model=pkg_a["model"] if mode != "project" else None,
                        delta=delta_a if mode != "project" else None,
                        collab_state=collab,
                        candidates=candidates,
                        root=root,
                        change_dir=change,
                        candidate_id="cand-a" if mode != "project" else None,
                        drift_report=drift_report,
                    )
                    shell = '<!DOCTYPE html><html><head></head><body><main><div class="panel">diagram</div></main></body></html>'
                    rendered_by_mode[mode] = logical_view._inject_model_workbench(
                        shell,
                        proj,
                        mode=mode,
                        root_path=root,
                    )

            if archify_bin is not None:
                self.assertTrue(used_real_archify)

            for mode, html_text in rendered_by_mode.items():
                with self.subTest(mode=mode):
                    # Preserve Archify native <main> + panel, strip legacy replacement panels
                    self.assertIn("<main", html_text)
                    self.assertIn('class="panel', html_text)
                    for bad_id in REMOVED_HANDROLLED_IDS:
                        self.assertNotIn(bad_id, html_text)

                    # Typography >=14px, body >=16px, narrow viewport rules
                    _assert_typography_and_responsive(self, html_text)

                    # 5-tier evidence badges + legacy 4-bucket summary
                    for tier in EVIDENCE_TIER_KEYS:
                        self.assertIn(f'data-evidence-tier="{tier}"', html_text)
                    self.assertIn("行为实测 4", html_text)
                    self.assertIn("符号核验 4", html_text)
                    self.assertIn("结构在盘 4", html_text)
                    self.assertIn("待核实 4", html_text)
                    self.assertIn("失配/反证 4", html_text)
                    self.assertIn("实测 ", html_text)
                    self.assertIn("推演 ", html_text)
                    self.assertIn("缺证据 ", html_text)
                    self.assertIn("过期 ", html_text)

                    # 2-hop evidence drawer details
                    self.assertIn('id="osmp-evidence-drawer"', html_text)
                    self.assertIn("behavior_tested", html_text)
                    self.assertIn("src/orders.py#submit_order", html_text)
                    self.assertIn("111122223333", html_text)
                    self.assertIn("unittest-runner", html_text)
                    self.assertIn("42 passed in 0.31s", html_text)

                    # Mode links, /plan link, candidate matrix, draft storage key
                    self.assertIn("?mode=project", html_text)
                    self.assertIn("?mode=co_creation", html_text)
                    self.assertIn("?mode=change_review", html_text)
                    self.assertIn('href="/plan"', html_text)
                    self.assertIn('id="osmp-candidate-matrix"', html_text)
                    self.assertIn("draftStorageKey", html_text)
                    self.assertIn('"osmp:model-draft"', html_text)
                    self.assertNotIn("[&quot;osmp:model-draft&quot;", html_text)

    def test_http_candidate_switch_tradeoff_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = discovery_engine.init_model(root, project="http-loop")
            base["concepts"].append({
                "id": "c-base",
                "kind": "concept",
                "title": "Base concept",
                "provenance": _prov("human", "alice", "spec"),
            })
            base["manifest"]["baseline_state"] = "complete"
            base = discovery_engine.save_model(root, base)
            base_rev = discovery_engine.compute_model_revision(base)

            cdir = root / "openspec" / "changes" / "cand-loop"
            cdir.mkdir(parents=True)
            (cdir / "plan.json").write_text(json.dumps(_make_v3_plan("cand-loop")), encoding="utf-8")
            (cdir / "LOGICAL_PLAN.html").write_text("<html><body>PLAN_LINK_OK</body></html>", encoding="utf-8")

            delta_a = {
                "schema_version": 1,
                "base_revision": base_rev,
                "candidate_id": "cand-a",
                "summary": "Candidate A approach",
                "operations": [{
                    "op": "add",
                    "kind": "concept",
                    "value": {
                        "id": "obj_a",
                        "kind": "concept",
                        "title": "Candidate A Exclusive Object",
                        "provenance": _prov("human", "alice", "a"),
                    },
                }],
            }
            delta_b = {
                "schema_version": 1,
                "base_revision": base_rev,
                "candidate_id": "cand-b",
                "summary": "Candidate B approach",
                "operations": [{
                    "op": "add",
                    "kind": "concept",
                    "value": {
                        "id": "obj_b",
                        "kind": "concept",
                        "title": "Candidate B Exclusive Object",
                        "provenance": _prov("human", "alice", "b"),
                    },
                }],
            }
            discovery_engine.save_delta(cdir, delta_a, candidate_id="cand-a")
            discovery_engine.save_delta(cdir, delta_b, candidate_id="cand-b")

            state = discovery_engine.init_collaboration(base, change="cand-loop", mode="rough_idea", contributor="alice")
            td = discovery_engine.register_tradeoff(
                state,
                tradeoff_id="td-arch",
                title="Select primary candidate",
                background="Compare cand-a and cand-b.",
                options=[{"id": "cand-a", "label": "Cand A"}, {"id": "cand-b", "label": "Cand B"}],
                blocking=True,
            )
            discovery_engine.save_collaboration_state(cdir, state)

            view_a = model_projection.project_views(base, mode="change_review", delta=delta_a, root=root)
            view_b = model_projection.project_views(base, mode="change_review", delta=delta_b, root=root)
            hash_a = logical_view._compute_object_content_hashes(view_a["navigation"])["obj_a"]
            hash_b = logical_view._compute_object_content_hashes(view_b["navigation"])["obj_b"]

            server, token, _url = osmp.create_model_review_http_server(
                cdir,
                repo_root=root,
                mode="change_review",
                candidate_id="cand-a",
                host="127.0.0.1",
                port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                addr = server.server_address

                # Dynamic candidate switching & matrix + /plan cross-link
                st_a, html_a = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-a")
                self.assertEqual(st_a, 200)
                self.assertIn("Candidate A Exclusive Object", html_a)
                self.assertIn('id="osmp-candidate-matrix"', html_a)
                self.assertIn('href="/plan"', html_a)
                self.assertIn('["osmp:model-draft", CHANGE_KEY, MODE_KEY, ACTIVE_CID, String(oid || "")]', html_a)

                st_b, html_b = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-b")
                self.assertEqual(st_b, 200)
                self.assertIn("Candidate B Exclusive Object", html_b)
                self.assertIn('id="osmp-candidate-matrix"', html_b)

                st_plan, html_plan = _http_req(addr, "GET", "/plan")
                self.assertEqual(st_plan, 200)
                self.assertIn("PLAN_LINK_OK", html_plan)

                # Invalid token rejected with 403
                st_403, _ = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={"action": "select_candidate"},
                    headers={"X-OSMP-Token": "invalid-token"},
                )
                self.assertEqual(st_403, 403)

                # Resolve blocking tradeoff in-place
                st_td, body_td = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "resolve_tradeoff",
                        "object_id": td["tradeoff_id"],
                        "tradeoff_id": td["tradeoff_id"],
                        "chosen_option": "cand-b",
                        "review_candidate_id": "cand-b",
                        "mode": "change_review",
                        "raw_quote": "拍板选择候选 B",
                        "contributor": "alice",
                        "base_revision": base_rev,
                        "target_revision": view_a["target_revision"],
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_td, 200, body_td)

                # Select candidate cand-b in-place
                st_sel, body_sel = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "select_candidate",
                        "object_id": "cand-b",
                        "review_candidate_id": "cand-b",
                        "mode": "co_creation",
                        "raw_quote": "切换到候选 B",
                        "contributor": "alice",
                        "base_revision": base_rev,
                        "target_revision": view_a["target_revision"],
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_sel, 200, body_sel)

                # Confirm and annotate cand-b (must keep review_candidate_id="cand-b")
                st_cf_b, body_cf_b = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "confirm_target",
                        "object_id": "obj_b",
                        "review_candidate_id": "cand-b",
                        "mode": "change_review",
                        "raw_quote": "确认候选 B 对象",
                        "contributor": "alice",
                        "base_revision": base_rev,
                        "target_revision": view_b["target_revision"],
                        "expected_content_sha256": hash_b,
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_cf_b, 200, body_cf_b)

                st_an_b, body_an_b = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "annotate",
                        "object_id": "obj_b",
                        "review_candidate_id": "cand-b",
                        "mode": "change_review",
                        "raw_quote": "CAND_B_ONLY_NOTE",
                        "contributor": "bob",
                        "base_revision": base_rev,
                        "target_revision": view_b["target_revision"],
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_an_b, 200, body_an_b)

                # Confirm and annotate cand-a separately to prove isolation
                st_cf_a, body_cf_a = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "confirm_target",
                        "object_id": "obj_a",
                        "review_candidate_id": "cand-a",
                        "mode": "change_review",
                        "raw_quote": "确认候选 A 对象",
                        "contributor": "alice",
                        "base_revision": base_rev,
                        "target_revision": view_a["target_revision"],
                        "expected_content_sha256": hash_a,
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_cf_a, 200, body_cf_a)

                st_an_a, body_an_a = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "annotate",
                        "object_id": "obj_a",
                        "review_candidate_id": "cand-a",
                        "mode": "change_review",
                        "raw_quote": "CAND_A_ONLY_NOTE",
                        "contributor": "alice",
                        "base_revision": base_rev,
                        "target_revision": view_a["target_revision"],
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_an_a, 200, body_an_a)

                # Verify persisted isolation
                after = discovery_engine.load_collaboration_state(cdir)
                self.assertEqual(after["selected_candidate"], "cand-b")
                self.assertEqual(after["tradeoffs"][0]["status"], "resolved")
                conf_by_target = {c["target_id"]: c for c in after["confirmations"]}
                self.assertEqual(conf_by_target["obj_a"]["review_candidate_id"], "cand-a")
                self.assertEqual(conf_by_target["obj_b"]["review_candidate_id"], "cand-b")
                fb_notes = {f["raw_quote"]: f["review_candidate_id"] for f in after["review_feedback"]}
                self.assertEqual(fb_notes["CAND_A_ONLY_NOTE"], "cand-a")
                self.assertEqual(fb_notes["CAND_B_ONLY_NOTE"], "cand-b")
                self.assertEqual(fb_notes["拍板选择候选 B"], "cand-b")
                self.assertEqual(fb_notes["切换到候选 B"], "cand-b")

                # Re-fetch cand-a and cand-b pages and verify active feedback history does not leak cross-candidate notes
                st_a2, html_a2 = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-a")
                self.assertEqual(st_a2, 200)
                active_a = html_a2.split('id="osmp-collab-feedback-history"', 1)[1].split('class="osmp-other-cand-feedback"', 1)[0]
                self.assertIn("CAND_A_ONLY_NOTE", active_a)
                self.assertNotIn("CAND_B_ONLY_NOTE", active_a)

                st_b2, html_b2 = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-b")
                self.assertEqual(st_b2, 200)
                active_b = html_b2.split('id="osmp-collab-feedback-history"', 1)[1].split('class="osmp-other-cand-feedback"', 1)[0]
                self.assertIn("CAND_B_ONLY_NOTE", active_b)
                self.assertNotIn("CAND_A_ONLY_NOTE", active_b)
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()

    def test_feedback_resolve_explore_compile_and_sign_binding_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir(parents=True)
            (src / "core.py").write_text("def run_core():\n    return 'ok'\n", encoding="utf-8")
            base_commit = _init_git_repo(root)

            base = discovery_engine.init_model(root, project="loop-demo")
            base["concepts"].append({
                "id": "c-core",
                "kind": "concept",
                "title": "Core concept",
                "provenance": _prov("human", "alice", "spec"),
            })
            base["manifest"]["baseline_state"] = "partial"
            base["manifest"]["unknown_scopes"] = [{"scope": "auth", "reason": "needs verification"}]
            base = discovery_engine.save_model(root, base)
            base_rev = discovery_engine.compute_model_revision(base)

            # 1) explore-plan agenda & gap ordering
            ep_proc = _run_osmp_cli(
                ["model", "explore-plan", "--root", str(root), "--intent", "这个系统如何工作？", "--json"]
            )
            self.assertEqual(ep_proc.returncode, 0, ep_proc.stdout + ep_proc.stderr)
            ep_data = json.loads(ep_proc.stdout)
            self.assertTrue(ep_data["ok"])
            self.assertEqual(ep_data["intent"]["intent"], "project_understanding")
            self.assertTrue(ep_data["gaps"])
            self.assertTrue(ep_data["suggested_probes"])
            self.assertIn("HUMAN_DECISION_PROMPT", ep_data["anti_lazy_question_gate"])

            # 2) Setup change with delta, open blocking tradeoff, and two feedback entries
            cdir = root / "openspec" / "changes" / "binding-loop"
            (cdir / "model").mkdir(parents=True)
            (cdir / ".osmp").mkdir(parents=True)
            (cdir / ".osmp" / "probe.json").write_text(json.dumps({"base_commit": base_commit}), encoding="utf-8")
            plan = _make_v3_plan("binding-loop")
            (cdir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")

            delta_v1 = {
                "schema_version": 1,
                "base_revision": base_rev,
                "candidate_id": "cand-a",
                "operations": [{"op": "modify", "id": "c-core", "patch": {"title": "Core v1"}}],
            }
            (cdir / "model" / "delta.json").write_text(json.dumps(delta_v1), encoding="utf-8")

            state = discovery_engine.init_collaboration(base, change="binding-loop", mode="rough_idea", contributor="alice")
            state["selected_candidate"] = "cand-a"
            td = discovery_engine.register_tradeoff(
                state,
                tradeoff_id="td-policy",
                title="Policy decision",
                background="Choose retry semantics before compile.",
                options=[{"id": "opt-a", "label": "Retry"}, {"id": "opt-b", "label": "Fail fast"}],
                blocking=True,
            )
            discovery_engine.save_collaboration_state(cdir, state)

            fb_addr = discovery_engine.record_review_feedback(
                cdir,
                object_id="c-core",
                base_revision=base_rev,
                action="annotate",
                raw_quote="补充核心概念说明",
                contributor="alice",
                payload={"review_candidate_id": "cand-a"},
            )["feedback"]["feedback_id"]
            fb_rej = discovery_engine.record_review_feedback(
                cdir,
                object_id="c-core",
                base_revision=base_rev,
                action="annotate",
                raw_quote="建议跳过一致性检查",
                contributor="bob",
                payload={"review_candidate_id": "cand-a"},
            )["feedback"]["feedback_id"]

            # 3) feedback-resolve: addressed_in_delta & rejected_with_reason (note required)
            rej_missing_note = _run_osmp_cli([
                "model", "feedback-resolve", str(cdir),
                "--root", str(root),
                "--feedback-id", fb_rej,
                "--status", "rejected_with_reason",
                "--json",
            ])
            self.assertEqual(rej_missing_note.returncode, 1, rej_missing_note.stdout + rej_missing_note.stderr)

            res_addr = _run_osmp_cli([
                "model", "feedback-resolve", str(cdir),
                "--root", str(root),
                "--feedback-id", fb_addr,
                "--status", "addressed_in_delta",
                "--note", "已在 delta v1 中吸纳",
                "--contributor", "reviewer",
                "--json",
            ])
            self.assertEqual(res_addr.returncode, 0, res_addr.stdout + res_addr.stderr)
            self.assertEqual(json.loads(res_addr.stdout)["feedback"]["lifecycle_status"], "addressed_in_delta")

            res_rej = _run_osmp_cli([
                "model", "feedback-resolve", str(cdir),
                "--root", str(root),
                "--feedback-id", fb_rej,
                "--status", "rejected_with_reason",
                "--note", "违背签核一致性不变量",
                "--contributor", "reviewer",
                "--json",
            ])
            self.assertEqual(res_rej.returncode, 0, res_rej.stdout + res_rej.stderr)
            self.assertEqual(json.loads(res_rej.stdout)["feedback"]["lifecycle_status"], "rejected_with_reason")

            # Verify re-rendered workbench displays closure statuses and resolution notes
            reloaded_state = discovery_engine.load_collaboration_state(cdir)
            pkg_v1 = model_delta.create_candidate(base, delta_v1, candidate_id="cand-a", root=root, validate=False)
            proj_fb = _assemble_proj_for_inject(
                base,
                mode="change_review",
                target_model=pkg_v1["model"],
                delta=delta_v1,
                collab_state=reloaded_state,
                candidates={"cand-a": pkg_v1},
                root=root,
                change_dir=cdir,
                candidate_id="cand-a",
            )
            wb_html = logical_view._inject_model_workbench(
                '<!DOCTYPE html><html><head></head><body><main><div class="panel">ok</div></main></body></html>',
                proj_fb,
                mode="change_review",
                root_path=root,
            )
            self.assertIn("已吸纳", wb_html)
            self.assertIn("已在 delta v1 中吸纳", wb_html)
            self.assertIn("已驳回", wb_html)
            self.assertIn("违背签核一致性不变量", wb_html)
            self.assertIn('data-fb-status="addressed_in_delta"', wb_html)
            self.assertIn('data-fb-status="rejected_with_reason"', wb_html)

            # 4) Unresolved blocking tradeoff blocks both model compile and cmd_sign
            cmp_blk = _run_osmp_cli(["model", "compile", str(cdir), "--root", str(root), "--json"])
            self.assertEqual(cmp_blk.returncode, 1, cmp_blk.stdout + cmp_blk.stderr)
            self.assertTrue(json.loads(cmp_blk.stdout)["blockers"])

            cur_sha = plan_ir.semantic_hash(plan)
            cur_ack = plan_ir.review_ack_digest(plan)
            rc_unready, lines_unready = osmp.cmd_sign(cdir, cur_sha, given_ack=cur_ack, repo_root=root)
            self.assertEqual(rc_unready, 1, lines_unready)
            self.assertTrue(any("osmp:模型协作未就绪" in ln for ln in lines_unready), lines_unready)

            # 5) Resolve tradeoff -> model compile succeeds with model_binding
            discovery_engine.resolve_tradeoff(
                reloaded_state,
                td["tradeoff_id"],
                chosen_option="opt-a",
                raw_quote="采用重试策略",
                contributor="alice",
            )
            discovery_engine.save_collaboration_state(cdir, reloaded_state)

            cmp_ok = _run_osmp_cli(["model", "compile", str(cdir), "--root", str(root), "--json"])
            self.assertEqual(cmp_ok.returncode, 0, cmp_ok.stdout + cmp_ok.stderr)
            cmp_json = json.loads(cmp_ok.stdout)
            self.assertTrue(cmp_json["ok"])
            first_target_rev = cmp_json["model_binding"]["target_revision"]
            self.assertTrue(first_target_rev)
            compiled_plan = json.loads((cdir / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(compiled_plan["model_binding"]["target_revision"], first_target_rev)

            # 6) Tamper with model/delta.json -> cmd_step reports drift and cmd_sign rejects
            delta_v2 = copy.deepcopy(delta_v1)
            delta_v2["operations"][0]["patch"]["title"] = "Core v2 tampered"
            (cdir / "model" / "delta.json").write_text(json.dumps(delta_v2), encoding="utf-8")

            drifted_sha = plan_ir.semantic_hash(compiled_plan)
            drifted_ack = plan_ir.review_ack_digest(compiled_plan)
            _rc_step, _step_lines, step_out = osmp.cmd_step(cdir, repo_root=root)
            self.assertIn("model_binding_drift", step_out)

            rc_drift, lines_drift = osmp.cmd_sign(cdir, drifted_sha, given_ack=drifted_ack, repo_root=root)
            self.assertEqual(rc_drift, 1, lines_drift)
            self.assertTrue(any("osmp:模型绑定漂移" in ln for ln in lines_drift), lines_drift)

            # 7) Re-run model compile to realign -> cmd_sign succeeds
            cmp_realign = _run_osmp_cli(["model", "compile", str(cdir), "--root", str(root), "--json"])
            self.assertEqual(cmp_realign.returncode, 0, cmp_realign.stdout + cmp_realign.stderr)
            realigned_plan = plan_ir.load_plan(str(cdir))
            new_target_rev = realigned_plan["model_binding"]["target_revision"]
            self.assertNotEqual(new_target_rev, first_target_rev)
            aligned_sha = plan_ir.semantic_hash(realigned_plan)
            aligned_ack = plan_ir.review_ack_digest(realigned_plan)

            with patch.object(ephemeral_engine, "sign_v3", return_value=(0, ["PASS mocked sign_v3"])) as mock_sign:
                rc_ok, lines_ok = osmp.cmd_sign(cdir, aligned_sha, given_ack=aligned_ack, repo_root=root)
            self.assertEqual(rc_ok, 0, lines_ok)
            self.assertTrue(mock_sign.called)

    def test_candidate_scoped_blocking_feedback_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir(parents=True)
            (src / "core.py").write_text("def run_core():\n    return 'ok'\n", encoding="utf-8")
            base_commit = _init_git_repo(root)

            base = discovery_engine.init_model(root, project="cand-block-loop")
            base["concepts"].append({
                "id": "c-shared",
                "kind": "concept",
                "title": "Shared Concept Base",
                "provenance": _prov("human", "alice", "spec"),
            })
            base["manifest"]["baseline_state"] = "complete"
            base = discovery_engine.save_model(root, base)
            base_rev = discovery_engine.compute_model_revision(base)

            cdir = root / "openspec" / "changes" / "cand-block-chg"
            (cdir / ".osmp").mkdir(parents=True)
            (cdir / ".osmp" / "probe.json").write_text(json.dumps({"base_commit": base_commit}), encoding="utf-8")
            (cdir / "LOGICAL_PLAN.html").write_text("<html><body>PLAN_LINK_OK</body></html>", encoding="utf-8")

            delta_a = {
                "schema_version": 1,
                "base_revision": base_rev,
                "candidate_id": "cand-a",
                "summary": "Candidate A updates shared concept",
                "operations": [{"op": "modify", "id": "c-shared", "patch": {"title": "Shared Concept A"}}],
            }
            delta_b = {
                "schema_version": 1,
                "base_revision": base_rev,
                "candidate_id": "cand-b",
                "summary": "Candidate B updates shared concept description",
                "operations": [{"op": "modify", "id": "c-shared", "patch": {"description": "Shared Concept B description"}}],
            }
            discovery_engine.save_delta(cdir, delta_a, candidate_id="cand-a")
            discovery_engine.save_delta(cdir, delta_b, candidate_id="cand-b")

            state = discovery_engine.init_collaboration(
                base, change="cand-block-chg", mode="full_proposal", contributor="alice"
            )
            state["selected_candidate"] = "cand-a"
            discovery_engine.save_collaboration_state(cdir, state)

            # Prepare baseline A-bound plan before introducing A-scoped blocker.
            plan_a_path = root / "plan-a.json"
            plan_b_path = root / "plan-b.json"
            base_plan = _make_v3_plan("cand-block-chg")
            plan_a_path.write_text(json.dumps(base_plan), encoding="utf-8")
            plan_b_path.write_text(json.dumps(base_plan), encoding="utf-8")

            pre_cmp_a = _run_osmp_cli([
                "model", "compile", str(cdir), "--root", str(root),
                "--candidate", "cand-a", "--out", str(plan_a_path), "--json",
            ])
            self.assertEqual(pre_cmp_a.returncode, 0, pre_cmp_a.stdout + pre_cmp_a.stderr)
            plan_a = json.loads(plan_a_path.read_text(encoding="utf-8"))
            self.assertEqual(plan_a["model_binding"]["selected_candidate"], "cand-a")
            sha_a = plan_ir.semantic_hash(plan_a)
            ack_a = plan_ir.review_ack_digest(plan_a)

            view_a = model_projection.project_views(base, mode="change_review", delta=delta_a, root=root)
            plan_file = cdir / "plan.json"

            def _active_fb_section(html_text: str) -> str:
                after_hdr = html_text.split('id="osmp-collab-feedback-history"', 1)[1]
                if 'class="osmp-other-cand-feedback"' in after_hdr:
                    return after_hdr.split('class="osmp-other-cand-feedback"', 1)[0]
                return after_hdr.split("</div></details>", 1)[0]

            server, token, _url = osmp.create_model_review_http_server(
                cdir,
                repo_root=root,
                mode="change_review",
                candidate_id="cand-a",
                host="127.0.0.1",
                port=0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                addr = server.server_address

                def _select_via_http(cid: str) -> None:
                    st_sel, body_sel = _http_req(
                        addr,
                        "POST",
                        "/api/model-feedback",
                        body={
                            "action": "select_candidate",
                            "object_id": cid,
                            "review_candidate_id": cid,
                            "mode": "change_review",
                            "raw_quote": f"Switch to {cid}",
                            "contributor": "alice",
                            "base_revision": base_rev,
                            "target_revision": view_a["target_revision"],
                        },
                        headers={"X-OSMP-Token": token},
                    )
                    self.assertEqual(st_sel, 200, body_sel)

                # Attach an open blocking annotate feedback on shared object c-shared scoped to cand-a.
                st_fb_a, body_fb_a = _http_req(
                    addr,
                    "POST",
                    "/api/model-feedback",
                    body={
                        "action": "annotate",
                        "object_id": "c-shared",
                        "review_candidate_id": "cand-a",
                        "mode": "change_review",
                        "blocking": True,
                        "raw_quote": "CAND_A_BLOCKING_SHARED_NOTE",
                        "contributor": "alice",
                        "base_revision": base_rev,
                        "target_revision": view_a["target_revision"],
                    },
                    headers={"X-OSMP-Token": token},
                )
                self.assertEqual(st_fb_a, 200, body_fb_a)
                fb_a_data = json.loads(body_fb_a)["feedback"]
                fb_a_id = fb_a_data["feedback_id"]
                self.assertEqual(fb_a_data["review_candidate_id"], "cand-a")
                self.assertIs(fb_a_data["blocking"], True)

                # (a) Candidate A is blocked across HTTP review, step, compile, and sign.
                st_view_a, html_a = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-a")
                self.assertEqual(st_view_a, 200)
                self.assertIn('data-state="WAITING_DECISION"', html_a)
                self.assertIn("待拍板：Open blocking feedback on c-shared", html_a)
                self.assertIn("CAND_A_BLOCKING_SHARED_NOTE", _active_fb_section(html_a))

                _rc_step_a, _lines_step_a, out_step_a = osmp.cmd_step(cdir, repo_root=root)
                self.assertIn("STATE: MODEL_DISCOVERY (WAITING_DECISION)", out_step_a)
                self.assertIn("READY_TO_COMPILE: false", out_step_a)
                self.assertIn("BLOCKING_QUESTIONS: 1", out_step_a)
                self.assertIn(fb_a_id, out_step_a)

                cmp_a_blk = _run_osmp_cli([
                    "model", "compile", str(cdir), "--root", str(root),
                    "--candidate", "cand-a", "--out", str(root / "plan-a-blocked.json"), "--json",
                ])
                self.assertEqual(cmp_a_blk.returncode, 1, cmp_a_blk.stdout + cmp_a_blk.stderr)
                cmp_a_blk_json = json.loads(cmp_a_blk.stdout)
                self.assertEqual(cmp_a_blk_json["state"], "WAITING_DECISION")
                self.assertIn(fb_a_id, json.dumps(cmp_a_blk_json["blockers"], ensure_ascii=False))

                plan_file.write_text(json.dumps(plan_a), encoding="utf-8")
                issues_a = osmp._check_plan_model_sign_readiness(cdir, root, plan_a)
                self.assertTrue(any(tag == "osmp:模型协作未就绪" and fb_a_id in msg for tag, msg in issues_a), issues_a)
                rc_sign_a, lines_sign_a = osmp.cmd_sign(cdir, sha_a, given_ack=ack_a, repo_root=root)
                self.assertEqual(rc_sign_a, 1, lines_sign_a)
                self.assertTrue(any("osmp:模型协作未就绪" in ln and fb_a_id in ln for ln in lines_sign_a), lines_sign_a)
                _rc_ps_a, _ln_ps_a, out_ps_a = osmp.cmd_step(cdir, repo_root=root)
                self.assertIn("MODEL_COLLAB_STATE: WAITING_DECISION", out_ps_a)
                self.assertIn(fb_a_id, out_ps_a)
                plan_file.unlink()

                # (b) Switching to candidate B is NOT blocked by A's feedback and compiles/signs cleanly.
                st_view_b, html_b = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-b")
                self.assertEqual(st_view_b, 200)
                self.assertIn('data-state="READY_TO_COMPILE"', html_b)
                self.assertNotIn("待拍板：Open blocking feedback on c-shared", html_b)
                self.assertNotIn("CAND_A_BLOCKING_SHARED_NOTE", _active_fb_section(html_b))

                _select_via_http("cand-b")
                self.assertEqual(discovery_engine.load_collaboration_state(cdir)["selected_candidate"], "cand-b")

                _rc_step_b, _lines_step_b, out_step_b = osmp.cmd_step(cdir, repo_root=root)
                self.assertIn("STATE: MODEL_DISCOVERY (READY_TO_COMPILE)", out_step_b)
                self.assertIn("READY_TO_COMPILE: true", out_step_b)
                self.assertIn("BLOCKING_QUESTIONS: 0", out_step_b)

                cmp_b_ok = _run_osmp_cli([
                    "model", "compile", str(cdir), "--root", str(root),
                    "--candidate", "cand-b", "--out", str(plan_b_path), "--json",
                ])
                self.assertEqual(cmp_b_ok.returncode, 0, cmp_b_ok.stdout + cmp_b_ok.stderr)
                cmp_b_json = json.loads(cmp_b_ok.stdout)
                self.assertTrue(cmp_b_json["ok"])
                self.assertEqual(cmp_b_json["model_binding"]["selected_candidate"], "cand-b")

                plan_b = json.loads(plan_b_path.read_text(encoding="utf-8"))
                sha_b = plan_ir.semantic_hash(plan_b)
                ack_b = plan_ir.review_ack_digest(plan_b)
                plan_file.write_text(json.dumps(plan_b), encoding="utf-8")
                self.assertEqual(osmp._check_plan_model_sign_readiness(cdir, root, plan_b), [])
                _rc_ps_b, _ln_ps_b, out_ps_b = osmp.cmd_step(cdir, repo_root=root)
                self.assertNotIn("MODEL_COLLAB_BLOCKERS:", out_ps_b)
                with patch.object(ephemeral_engine, "sign_v3", return_value=(0, ["PASS mocked sign_v3"])) as mock_sign_b:
                    rc_sign_b, lines_sign_b = osmp.cmd_sign(cdir, sha_b, given_ack=ack_b, repo_root=root)
                self.assertEqual(rc_sign_b, 0, lines_sign_b)
                self.assertTrue(mock_sign_b.called)
                plan_file.unlink()

                # (c) Switching back to candidate A STILL retains the open blocker and blocks compile/step/sign.
                st_view_a2, html_a2 = _http_req(addr, "GET", "/?mode=change_review&candidate=cand-a")
                self.assertEqual(st_view_a2, 200)
                self.assertIn('data-state="WAITING_DECISION"', html_a2)
                self.assertIn("待拍板：Open blocking feedback on c-shared", html_a2)
                self.assertIn("CAND_A_BLOCKING_SHARED_NOTE", _active_fb_section(html_a2))

                _select_via_http("cand-a")
                _rc_step_a2, _lines_step_a2, out_step_a2 = osmp.cmd_step(cdir, repo_root=root)
                self.assertIn("STATE: MODEL_DISCOVERY (WAITING_DECISION)", out_step_a2)
                self.assertIn("READY_TO_COMPILE: false", out_step_a2)
                self.assertIn("BLOCKING_QUESTIONS: 1", out_step_a2)
                self.assertIn(fb_a_id, out_step_a2)

                cmp_a_re = _run_osmp_cli([
                    "model", "compile", str(cdir), "--root", str(root),
                    "--candidate", "cand-a", "--out", str(root / "plan-a-recheck.json"), "--json",
                ])
                self.assertEqual(cmp_a_re.returncode, 1, cmp_a_re.stdout + cmp_a_re.stderr)
                self.assertIn(fb_a_id, json.dumps(json.loads(cmp_a_re.stdout)["blockers"], ensure_ascii=False))

                plan_file.write_text(json.dumps(plan_a), encoding="utf-8")
                rc_sign_a2, lines_sign_a2 = osmp.cmd_sign(cdir, sha_a, given_ack=ack_a, repo_root=root)
                self.assertEqual(rc_sign_a2, 1, lines_sign_a2)
                self.assertTrue(any("osmp:模型协作未就绪" in ln and fb_a_id in ln for ln in lines_sign_a2), lines_sign_a2)
                plan_file.unlink()

                # (d) Global blocking feedback (review_candidate_id="") blocks BOTH cand-a and cand-b everywhere.
                fb_global = discovery_engine.record_review_feedback(
                    cdir,
                    object_id="c-shared",
                    base_revision=base_rev,
                    action="annotate",
                    raw_quote="GLOBAL_BLOCKING_SHARED_NOTE",
                    contributor="bob",
                    payload={"blocking": True, "review_candidate_id": ""},
                )["feedback"]
                fb_global_id = fb_global["feedback_id"]
                self.assertEqual(fb_global["review_candidate_id"], "")

                for cid, bound_plan, bound_sha, bound_ack, exp_cnt in (
                    ("cand-a", plan_a, sha_a, ack_a, 2),
                    ("cand-b", plan_b, sha_b, ack_b, 1),
                ):
                    with self.subTest(global_block_candidate=cid):
                        st_vg, html_vg = _http_req(addr, "GET", f"/?mode=change_review&candidate={cid}")
                        self.assertEqual(st_vg, 200)
                        self.assertIn('data-state="WAITING_DECISION"', html_vg)
                        active_sec = _active_fb_section(html_vg)
                        self.assertIn("GLOBAL_BLOCKING_SHARED_NOTE", active_sec)
                        self.assertIn('<span class="osmp-wb-badge">全局</span>', active_sec)
                        if cid == "cand-a":
                            self.assertIn("CAND_A_BLOCKING_SHARED_NOTE", active_sec)
                        else:
                            self.assertNotIn("CAND_A_BLOCKING_SHARED_NOTE", active_sec)

                        _select_via_http(cid)
                        _rc_sg, _ln_sg, out_sg = osmp.cmd_step(cdir, repo_root=root)
                        self.assertIn("STATE: MODEL_DISCOVERY (WAITING_DECISION)", out_sg)
                        self.assertIn("READY_TO_COMPILE: false", out_sg)
                        self.assertIn(f"BLOCKING_QUESTIONS: {exp_cnt}", out_sg)
                        self.assertIn(fb_global_id, out_sg)
                        if cid == "cand-a":
                            self.assertIn(fb_a_id, out_sg)
                        else:
                            self.assertNotIn(fb_a_id, out_sg)

                        cmp_g = _run_osmp_cli([
                            "model", "compile", str(cdir), "--root", str(root),
                            "--candidate", cid, "--out", str(root / f"plan-{cid}-global-blocked.json"), "--json",
                        ])
                        self.assertEqual(cmp_g.returncode, 1, cmp_g.stdout + cmp_g.stderr)
                        cmp_g_json = json.loads(cmp_g.stdout)
                        self.assertEqual(cmp_g_json["state"], "WAITING_DECISION")
                        blk_dump = json.dumps(cmp_g_json["blockers"], ensure_ascii=False)
                        self.assertIn(fb_global_id, blk_dump)
                        if cid == "cand-a":
                            self.assertIn(fb_a_id, blk_dump)
                        else:
                            self.assertNotIn(fb_a_id, blk_dump)

                        plan_file.write_text(json.dumps(bound_plan), encoding="utf-8")
                        issues_g = osmp._check_plan_model_sign_readiness(cdir, root, bound_plan)
                        self.assertTrue(any(tag == "osmp:模型协作未就绪" and fb_global_id in msg for tag, msg in issues_g), issues_g)
                        if cid == "cand-a":
                            self.assertTrue(any(fb_a_id in msg for _tag, msg in issues_g), issues_g)
                        else:
                            self.assertFalse(any(fb_a_id in msg for _tag, msg in issues_g), issues_g)

                        rc_sign_g, lines_sign_g = osmp.cmd_sign(cdir, bound_sha, given_ack=bound_ack, repo_root=root)
                        self.assertEqual(rc_sign_g, 1, lines_sign_g)
                        self.assertTrue(any("osmp:模型协作未就绪" in ln and fb_global_id in ln for ln in lines_sign_g), lines_sign_g)
                        _rc_ps_g, _ln_ps_g, out_ps_g = osmp.cmd_step(cdir, repo_root=root)
                        self.assertIn("MODEL_COLLAB_STATE: WAITING_DECISION", out_ps_g)
                        self.assertIn(fb_global_id, out_ps_g)
                        plan_file.unlink()
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()


if __name__ == "__main__":
    unittest.main()
