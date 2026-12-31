#!/usr/bin/env python3
"""V5 regression tests for model semantics, evidence truth tiers, drift gating, and Archify projection."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import model_delta as md  # noqa: E402
import model_projection as mp  # noqa: E402
import project_model as pm  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_and_hash(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return _sha256_bytes(path.read_bytes())


def _find_archify_bin() -> Path | None:
    which = shutil.which("archify")
    if which:
        return Path(which)
    candidate = Path.home() / ".local" / "bin" / "archify"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return candidate
    return None


def _prov(source_kind: str = "human", contributor: str = "tester", origin: str = "test") -> dict:
    return {"source_kind": source_kind, "contributor": contributor, "origin": origin}


def _collect_diagram_blocks(explainer_doc: dict) -> list[dict]:
    blocks: list[dict] = []
    for panel in explainer_doc.get("panels") or []:
        for block in panel.get("blocks") or []:
            if isinstance(block, dict) and block.get("type") == "diagram":
                blocks.append(block)
    return blocks


def _extract_block_node_ids(spec: dict) -> set[str]:
    node_ids: set[str] = set()
    for key in ("components", "nodes", "participants", "states", "entities"):
        for item in spec.get(key) or []:
            if isinstance(item, dict) and item.get("id"):
                node_ids.add(str(item["id"]))
    return node_ids


def _write_plan(root: Path, plan: dict, change: str = "demo-change") -> Path:
    plan_path = root / "openspec" / "changes" / change / "plan.json"
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan_path


def _build_rich_model_and_files(root: Path) -> tuple[dict, dict[str, str]]:
    """Build a self-contained model exercising all six diagram types and evidence tiers."""
    shas = {
        "src/core.py": _write_and_hash(
            root / "src" / "core.py",
            "from src import store\n\nMAX_RETRIES = 3\n\nclass Engine:\n    def execute(self, payload):\n        return store.persist(payload)\n",
        ),
        "src/caller.py": _write_and_hash(
            root / "src" / "caller.py",
            "from src import core\n\ndef invoke(payload):\n    return core.Engine().execute(payload)\n",
        ),
        "src/store.py": _write_and_hash(
            root / "src" / "store.py",
            "def persist(item):\n    return item\n",
        ),
        "src/other.py": _write_and_hash(
            root / "src" / "other.py",
            "def helper():\n    return 42\n",
        ),
        "scripts/check.sh": _write_and_hash(
            root / "scripts" / "check.sh",
            "#!/usr/bin/env bash\nexit 0\n",
        ),
        "openspec/specs/core-exec/spec.md": _write_and_hash(
            root / "openspec" / "specs" / "core-exec" / "spec.md",
            "# Core Execution\n\n## Requirement: Execute safely\n",
        ),
    }

    model = pm.empty_model("demo-v5-rich")
    model["manifest"]["baseline_state"] = "complete"
    model["overview"] = {
        "summary": "Core execution pipeline with persistence and drift gating.",
        "goals": ["Keep evidence truthful", "Project all diagrams from one model"],
    }
    model["specs"] = [
        {
            "id": "spec:core-exec",
            "kind": "spec",
            "capability": "core-exec",
            "path": "openspec/specs/core-exec/spec.md",
            "content_sha256": shas["openspec/specs/core-exec/spec.md"],
            "title": "Core Execution Spec",
            "provenance": _prov("spec_scan", "scanner", "openspec/specs/core-exec/spec.md"),
        }
    ]
    model["capabilities"] = [
        {
            "id": "cap:core-exec",
            "kind": "capability",
            "name": "Core Execution",
            "summary": "Deterministic execution with verification receipts.",
            "domain": "runtime",
            "spec_ref": "spec:core-exec",
            "components": ["comp:core", "comp:caller"],
            "provenance": _prov(),
        },
        {
            "id": "cap:state-store",
            "kind": "capability",
            "name": "State Persistence",
            "summary": "Authoritative persistence and derived snapshot projection.",
            "domain": "storage",
            "components": ["comp:store"],
            "provenance": _prov(),
        },
    ]
    model["concepts"] = [
        {
            "id": "concept:receipt",
            "kind": "concept",
            "name": "Execution Receipt",
            "summary": "Exit code and content hash bound to a verification command.",
            "purpose": "Prevent unexecuted commands from being reported as verified.",
            "domain": "runtime",
            "components": ["comp:core"],
            "provenance": _prov(),
        }
    ]
    model["domains"] = {
        "runtime": {
            "id": "runtime",
            "kind": "domain",
            "title": "Runtime",
            "milestone": "M1",
            "responsibility": "Execute tasks and enforce evidence gates",
            "depends_on": ["storage"],
            "components": ["comp:core", "comp:caller"],
            "concepts": ["concept:receipt"],
            "contracts": ["C-MUST-1"],
            "decisions": ["ADR-1"],
            "specs": ["spec:core-exec"],
            "evidence": ["ev:core", "ev:caller", "ev:cmd:passed"],
            "leaves": [],
            "mechanisms": [
                {
                    "id": "mech:job-sm",
                    "kind": "mechanism",
                    "mechanism_kind": "state_machine",
                    "title": "Job State Machine",
                    "name": "Job State Machine",
                    "summary": "Tracks job execution lifecycle and recovery.",
                    "domain": "runtime",
                    "components": ["comp:core", "comp:store"],
                    "contracts": ["C-MUST-1"],
                    "invariant_refs": ["C-MUST-1"],
                    "evidence": ["ev:core"],
                    "states": ["DRAFT", "RUNNING", "DONE"],
                    "transitions": [
                        {
                            "id": "tr:start",
                            "from_state": "DRAFT",
                            "to_state": "RUNNING",
                            "event": "dispatch",
                            "guard": "receipt valid",
                            "action": "begin execution",
                        },
                        {
                            "id": "tr:finish",
                            "from_state": "RUNNING",
                            "to_state": "DONE",
                            "event": "commit",
                            "guard": "exit_code == 0",
                            "action": "publish result",
                        },
                    ],
                    "recovery_strategy": "Rollback uncommitted state and retry from DRAFT checkpoint",
                    "invariants": ["No DONE job without passing receipt"],
                    "steps": [
                        {
                            "actor_component": "comp:core",
                            "action": "dispatch job",
                            "state_mutated": "status=RUNNING",
                            "failure_branch": "revert to DRAFT",
                        }
                    ],
                    "provenance": _prov(),
                },
                {
                    "id": "mech:verify-flow",
                    "kind": "mechanism",
                    "mechanism_kind": "algorithm",
                    "title": "Evidence Verification Workflow",
                    "name": "Evidence Verification Workflow",
                    "summary": "Verifies receipt integrity before promoting evidence.",
                    "domain": "runtime",
                    "components": ["comp:caller", "comp:core", "comp:store"],
                    "contracts": ["C-MUST-1"],
                    "invariant_refs": ["C-MUST-1"],
                    "evidence": ["ev:cmd:passed"],
                    "steps": [
                        {
                            "actor_component": "comp:caller",
                            "action": "collect command invocation",
                            "state_mutated": "receipt.pending=true",
                            "failure_branch": "mark missing_target",
                        },
                        {
                            "actor_component": "comp:core",
                            "action": "check exit_code and sha256",
                            "state_mutated": "evidence.tier=behavior_tested",
                            "failure_branch": "mark counter_example or stale_hash",
                        },
                        {
                            "actor_component": "comp:store",
                            "action": "persist verified evidence ledger",
                            "state_mutated": "ledger.committed=true",
                            "failure_branch": "rollback temporary file",
                        },
                    ],
                    "recovery_strategy": "Keep prior ledger untouched on validation failure",
                    "provenance": _prov(),
                },
            ],
            "scenarios": [
                {
                    "id": "scen:execute-fork",
                    "kind": "scenario",
                    "title": "Execute With Verification Fork",
                    "name": "Execute With Verification Fork",
                    "summary": "Shows old unverified declaration vs new receipt-backed path.",
                    "domain": "runtime",
                    "participants": ["comp:caller", "comp:core", "comp:store"],
                    "components": ["comp:caller", "comp:core", "comp:store"],
                    "mechanisms": ["mech:job-sm", "mech:verify-flow"],
                    "contracts": ["C-MUST-1"],
                    "decisions": ["ADR-1"],
                    "evidence": ["ev:cmd:passed"],
                    "specs": ["spec:core-exec"],
                    "shared_prefix": [
                        {"from": "comp:caller", "to": "comp:core", "action": "submit check command"},
                    ],
                    "fork": {
                        "branch_before": [
                            {"from": "comp:core", "to": "comp:store", "action": "mark declared command verified"},
                        ],
                        "branch_after": [
                            {"from": "comp:core", "to": "comp:store", "action": "verify exit_code=0 and sha256"},
                        ],
                    },
                    "shared_suffix": [
                        {"from": "comp:store", "to": "comp:caller", "action": "return verified tier summary"},
                    ],
                    "provenance": _prov(),
                }
            ],
            "provenance": _prov(),
        },
        "storage": {
            "id": "storage",
            "kind": "domain",
            "title": "Storage",
            "milestone": "M1",
            "responsibility": "Own persistent state and read projections",
            "depends_on": [],
            "components": ["comp:store"],
            "concepts": [],
            "contracts": [],
            "decisions": [],
            "specs": [],
            "evidence": ["ev:store"],
            "leaves": [],
            "mechanisms": [],
            "scenarios": [],
            "provenance": _prov(),
        },
        "other": {
            "id": "other",
            "kind": "domain",
            "title": "Other",
            "milestone": "M1",
            "responsibility": "Isolated auxiliary utility",
            "depends_on": [],
            "components": ["comp:other"],
            "concepts": [],
            "contracts": [],
            "decisions": [],
            "specs": [],
            "evidence": ["ev:other"],
            "leaves": [],
            "mechanisms": [],
            "scenarios": [],
            "provenance": _prov(),
        },
    }
    model["architecture"]["components"] = [
        {
            "id": "comp:core",
            "kind": "component",
            "label": "Core Engine",
            "role": "Executes jobs and checks verification receipts.",
            "path_prefix": "src/core.py",
            "source_files": ["src/core.py"],
            "ports": [{"name": "Engine", "signature": "class Engine", "symbols": ["Engine"]}],
            "domain": "runtime",
            "evidence": ["ev:core", "ev:cmd:passed"],
            "provenance": _prov(),
        },
        {
            "id": "comp:caller",
            "kind": "component",
            "label": "Caller",
            "role": "Entry point invoking the core engine.",
            "path_prefix": "src/caller.py",
            "source_files": ["src/caller.py"],
            "ports": [{"name": "invoke", "signature": "invoke(payload)", "symbols": ["invoke"]}],
            "domain": "runtime",
            "evidence": ["ev:caller"],
            "provenance": _prov(),
        },
        {
            "id": "comp:store",
            "kind": "component",
            "label": "State Store",
            "role": "Persists authoritative model state and ledger records.",
            "path_prefix": "src/store.py",
            "source_files": ["src/store.py"],
            "ports": [{"name": "persist", "signature": "persist(item)", "symbols": ["persist"]}],
            "domain": "storage",
            "evidence": ["ev:store"],
            "provenance": _prov(),
        },
        {
            "id": "comp:other",
            "kind": "component",
            "label": "Other Utility",
            "role": "Unrelated helper utility isolated from core runtime.",
            "path_prefix": "src/other.py",
            "source_files": ["src/other.py"],
            "ports": [{"name": "helper", "signature": "helper()", "symbols": ["helper"]}],
            "domain": "other",
            "evidence": ["ev:other"],
            "provenance": _prov(),
        },
    ]
    model["architecture"]["edges"] = [
        {
            "from": "comp:caller",
            "to": "comp:core",
            "contract": "C-MUST-1",
            "reason": "caller invokes core execution loop",
        },
        {
            "from": "comp:core",
            "to": "comp:store",
            "contract": "C-MUST-1",
            "reason": "core persists authoritative state",
        },
    ]
    model["architecture"]["state_ownership"] = [
        {
            "id": "state:ledger",
            "kind": "authority",
            "owner_module": "comp:store",
            "carrier": "openspec/model/evidence.json",
            "derived_from": "-",
            "invalidated_by": "source hash change",
            "rebuilt_by": "record_evidence_execution",
        },
        {
            "id": "state:view-cache",
            "kind": "projection",
            "owner_module": "comp:core",
            "carrier": "derived/projection.json",
            "derived_from": "state:ledger",
            "invalidated_by": "model revision change",
            "rebuilt_by": "project_views",
        },
    ]
    model["data_model"] = [
        {
            "id": "data:ledger",
            "kind": "data_object",
            "name": "Evidence Ledger",
            "summary": "Authoritative evidence records and receipts.",
            "state_kind": "authority",
            "carrier": "openspec/model/evidence.json",
            "owner_module": "comp:store",
            "derived_from": "-",
            "domain": "storage",
            "evidence": ["ev:store"],
            "provenance": _prov(),
        },
        {
            "id": "data:projection",
            "kind": "data_object",
            "name": "Projection Snapshot",
            "summary": "Derived Archify multi-diagram document bundle.",
            "state_kind": "projection",
            "carrier": "derived/projection.json",
            "owner_module": "comp:core",
            "derived_from": "data:ledger",
            "domain": "runtime",
            "evidence": ["ev:core"],
            "provenance": _prov(),
        },
    ]
    model["constraints"] = [
        {
            "id": "C-MUST-1",
            "kind": "constraint",
            "rule_kind": "MUST",
            "title": "Command evidence requires passing receipt",
            "when": "evidence_type is command or test",
            "then": "status verified requires execution_receipt.exit_code == 0",
            "domain": "runtime",
            "components": ["comp:core"],
            "evidence": ["ev:cmd:passed"],
            "provenance": _prov(),
        }
    ]
    model["decisions"] = [
        {
            "id": "ADR-1",
            "kind": "decision",
            "title": "Single source projection into Archify",
            "context": "Avoid duplicate manual views diverging from model state.",
            "decision": "Generate explainer and architecture specs directly from project_model.",
            "choice": "Generate explainer and architecture specs directly from project_model.",
            "tradeoffs": "Projection must sanitize IDs and keep viewBox dimensions safe.",
            "domain": "runtime",
            "components": ["comp:core", "comp:store"],
            "contracts": ["C-MUST-1"],
            "evidence": ["ev:core", "ev:cmd:passed"],
            "provenance": _prov(),
        }
    ]
    model["evidence"] = [
        {
            "id": "ev:core",
            "kind": "evidence",
            "evidence_type": "source",
            "path": "src/core.py",
            "symbol": "Engine.execute",
            "content_sha256": shas["src/core.py"],
            "status": "verified",
            "verification_kind": "symbol_verified",
            "provenance": _prov("code_scan", "scanner", "src/core.py"),
        },
        {
            "id": "ev:caller",
            "kind": "evidence",
            "evidence_type": "source",
            "path": "src/caller.py",
            "symbol": "invoke",
            "content_sha256": shas["src/caller.py"],
            "status": "verified",
            "verification_kind": "symbol_verified",
            "provenance": _prov("code_scan", "scanner", "src/caller.py"),
        },
        {
            "id": "ev:store",
            "kind": "evidence",
            "evidence_type": "source",
            "path": "src/store.py",
            "symbol": "",
            "content_sha256": shas["src/store.py"],
            "status": "verified",
            "verification_kind": "file_exists",
            "provenance": _prov("code_scan", "scanner", "src/store.py"),
        },
        {
            "id": "ev:other",
            "kind": "evidence",
            "evidence_type": "source",
            "path": "src/other.py",
            "symbol": "helper",
            "content_sha256": shas["src/other.py"],
            "status": "verified",
            "verification_kind": "symbol_verified",
            "provenance": _prov("code_scan", "scanner", "src/other.py"),
        },
        {
            "id": "ev:cmd:passed",
            "kind": "evidence",
            "evidence_type": "command",
            "path": "scripts/check.sh",
            "command": "bash scripts/check.sh",
            "content_sha256": shas["scripts/check.sh"],
            "status": "inferred",
            "verification_kind": "command_declared",
            "verified_at": "",
            "provenance": _prov("plan_import", "tester", "plan.json#contracts[0]"),
        },
    ]
    pm.record_evidence_execution(
        model,
        "ev:cmd:passed",
        exit_code=0,
        executed_at="2026-12-30T00:00:00Z",
        subject_sha256=shas["scripts/check.sh"],
        command="bash scripts/check.sh",
        duration_sec=0.12,
        output_excerpt="OK",
        root=root,
    )
    model["manifest"]["quality_metrics"] = pm.compute_model_quality(model, root=root)
    model["manifest"]["revision"] = pm.compute_model_revision(model)
    return model, shas


class TestEvidenceTruthTiers(unittest.TestCase):
    def test_import_from_plan_command_evidence_tiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            check_sha = _write_and_hash(root / "scripts" / "check.sh", "#!/usr/bin/env bash\nexit 0\n")
            sample_sha = _write_and_hash(
                root / "tests" / "test_sample.py",
                "import unittest\n\nclass SampleTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
            )
            _write_and_hash(root / "src" / "app.py", "def run():\n    return 1\n")

            plan = {
                "project": "cmd-tiers",
                "change": "demo",
                "domains": [
                    {
                        "id": "core-dom",
                        "milestone": "M1",
                        "responsibility": "Core logic",
                        "leaves": [{"id": "01.1", "goal": "Verify commands", "touches": ["src/app.py"]}],
                    }
                ],
                "architecture": {
                    "modules": [
                        {
                            "id": "comp:app",
                            "label": "App",
                            "role": "Core application runner",
                            "path_prefix": "src/app.py",
                            "leaves": ["core-dom#01.1"],
                        }
                    ]
                },
                "contracts": [
                    {
                        "id": "C-SH",
                        "kind": "MUST",
                        "title": "Shell check declared",
                        "leaf": "core-dom#01.1",
                        "command": "bash scripts/check.sh",
                    },
                    {
                        "id": "C-PY",
                        "kind": "MUST",
                        "title": "Unittest command declared",
                        "leaf": "core-dom#01.1",
                        "command": "python3 -m unittest tests.test_sample",
                    },
                    {
                        "id": "C-GO",
                        "kind": "MUST",
                        "title": "Go test declared",
                        "leaf": "core-dom#01.1",
                        "command": "go test ./...",
                    },
                    {
                        "id": "C-MISS",
                        "kind": "MUST",
                        "title": "Missing script",
                        "leaf": "core-dom#01.1",
                        "command": "bash scripts/missing.sh",
                    },
                ],
            }
            plan_path = _write_plan(root, plan)
            model = pm.import_from_plan(root, plan_path, save=False)
            ev_by_id = {ev["id"]: ev for ev in model["evidence"]}

            for cid, expected_path, expected_sha in (
                ("C-SH", "scripts/check.sh", check_sha),
                ("C-PY", "tests/test_sample.py", sample_sha),
                ("C-GO", "", ""),
            ):
                ev = ev_by_id[f"ev:cmd:{cid}"]
                self.assertEqual(ev["status"], "inferred", cid)
                self.assertEqual(ev["verification_kind"], "command_declared", cid)
                self.assertEqual(ev["verified_at"], "", cid)
                self.assertEqual(ev["path"], expected_path, cid)
                self.assertEqual(ev["content_sha256"], expected_sha, cid)
                self.assertNotIn("execution_receipt", ev, cid)

            ev_miss = ev_by_id["ev:cmd:C-MISS"]
            self.assertEqual(ev_miss["status"], "missing")
            self.assertEqual(ev_miss["verification_kind"], "missing_target")
            self.assertEqual(ev_miss["verified_at"], "")

    def test_validate_model_rejects_unverified_command_and_invalid_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            script_sha = _write_and_hash(root / "scripts" / "check.sh", "#!/usr/bin/env bash\nexit 0\n")

            # Case 1: command marked verified without execution_receipt
            model = pm.empty_model("anti-forge")
            model["evidence"] = [
                {
                    "id": "ev:cmd:forged",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "path": "scripts/check.sh",
                    "command": "bash scripts/check.sh",
                    "content_sha256": script_sha,
                    "status": "verified",
                    "verification_kind": "behavior_tested",
                    "provenance": _prov(),
                }
            ]
            rep = pm.validate_model(model, root=root)
            self.assertFalse(rep["ok"])
            self.assertIn("unverified_command_evidence", {e["code"] for e in rep["errors"]})

            # Case 2: bool exit_code or non-zero exit_code still rejected
            for bad_code in (True, False, 1):
                forged = copy.deepcopy(model)
                forged["evidence"][0]["execution_receipt"] = {"exit_code": bad_code}
                rep_bad = pm.validate_model(forged, root=root)
                self.assertFalse(rep_bad["ok"], repr(bad_code))
                self.assertIn("unverified_command_evidence", {e["code"] for e in rep_bad["errors"]})

            # Case 3: status verified command with command_declared and no receipt
            forged_status = copy.deepcopy(model)
            forged_status["evidence"][0]["verification_kind"] = "command_declared"
            rep_status = pm.validate_model(forged_status, root=root)
            self.assertFalse(rep_status["ok"])
            self.assertIn("unverified_command_evidence", {e["code"] for e in rep_status["errors"]})

            # Case 4: invalid verification_kind rejected
            bad_vk = pm.empty_model("bad-vk")
            bad_vk["evidence"] = [
                {
                    "id": "ev:bad",
                    "kind": "evidence",
                    "evidence_type": "source",
                    "path": "scripts/check.sh",
                    "status": "inferred",
                    "verification_kind": "definitely_not_valid",
                    "provenance": _prov(),
                }
            ]
            rep_vk = pm.validate_model(bad_vk, root=root)
            self.assertFalse(rep_vk["ok"])
            self.assertIn("invalid_verification_kind", {e["code"] for e in rep_vk["errors"]})

    def test_record_evidence_execution_lifecycle_and_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            script_path = root / "scripts" / "check.sh"
            script_sha = _write_and_hash(script_path, "#!/usr/bin/env bash\nexit 0\n")

            model = pm.empty_model("exec-lifecycle")
            model["manifest"]["baseline_state"] = "complete"
            model["evidence"] = [
                {
                    "id": "ev:cmd:1",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "path": "scripts/check.sh",
                    "command": "bash scripts/check.sh",
                    "content_sha256": script_sha,
                    "status": "inferred",
                    "verification_kind": "command_declared",
                    "verified_at": "",
                    "provenance": _prov(),
                }
            ]

            # Promotion on exit_code=0
            ev = pm.record_evidence_execution(
                model,
                "ev:cmd:1",
                exit_code=0,
                executed_at="2026-12-30T01:00:00Z",
                duration_sec=0.25,
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(ev["status"], "verified")
            self.assertEqual(ev["verification_kind"], "behavior_tested")
            self.assertEqual(ev["verified_at"], "2026-12-30T01:00:00Z")
            self.assertTrue(pm.validate_model(model, root=root)["ok"])
            rev_1 = model["manifest"]["revision"]

            # Volatile receipt fields do not alter manifest.revision
            pm.record_evidence_execution(
                model,
                "ev:cmd:1",
                exit_code=0,
                executed_at="2026-12-30T09:59:59Z",
                duration_sec=7.89,
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(model["manifest"]["revision"], rev_1)

            # Non-zero exit code marks stale / counter_example / refuted=True
            ev_fail = pm.record_evidence_execution(
                model,
                "ev:cmd:1",
                exit_code=2,
                executed_at="2026-12-30T10:00:00Z",
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(ev_fail["status"], "stale")
            self.assertEqual(ev_fail["verification_kind"], "counter_example")
            self.assertIs(ev_fail.get("refuted"), True)
            self.assertEqual(ev_fail["verified_at"], "")

            # Passing again clears refuted
            ev_pass_again = pm.record_evidence_execution(
                model,
                "ev:cmd:1",
                exit_code=0,
                executed_at="2026-12-30T10:05:00Z",
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(ev_pass_again["status"], "verified")
            self.assertEqual(ev_pass_again["verification_kind"], "behavior_tested")
            self.assertNotIn("refuted", ev_pass_again)

            # Tampered disk file with stale receipt subject_sha256 marks stale_hash
            new_sha = _write_and_hash(script_path, "#!/usr/bin/env bash\necho changed\nexit 0\n")
            self.assertNotEqual(new_sha, script_sha)
            # Even before re-recording, quality check sees hash drift on disk
            q_before = pm.compute_model_quality(model, root=root)
            self.assertEqual(q_before["evidence_tiers"]["stale_or_refuted"], 1)

            ev_stale = pm.record_evidence_execution(
                model,
                "ev:cmd:1",
                exit_code=0,
                executed_at="2026-12-30T10:10:00Z",
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(ev_stale["status"], "stale")
            self.assertEqual(ev_stale["verification_kind"], "stale_hash")
            self.assertEqual(ev_stale["verified_at"], "")
            self.assertEqual(ev_stale["content_sha256"], new_sha)

            # Boolean exit_code rejected
            for bool_code in (True, False):
                with self.assertRaises(pm.ModelValidationError):
                    pm.record_evidence_execution(model, "ev:cmd:1", exit_code=bool_code, root=root)

            # Escaping path rejected when create_if_missing=True
            for escape_path in ("../outside.sh", "/etc/passwd"):
                with self.assertRaises(pm.PathEscapeError):
                    pm.record_evidence_execution(
                        model,
                        "ev:cmd:escape",
                        exit_code=0,
                        create_if_missing=True,
                        path=escape_path,
                        command="bash outside.sh",
                        root=root,
                    )

    def _build_receipt_contract_fixture(self, root: Path) -> tuple[dict, dict, str, str, str, str]:
        script_path = root / "scripts" / "check.sh"
        script_sha = _write_and_hash(script_path, "#!/usr/bin/env bash\nexit 0\n")
        _write_and_hash(root / "src" / "app.py", "def run():\n    return 1\n")
        cmd = "bash scripts/check.sh"
        cmd_sha = _sha256_bytes(cmd.encode("utf-8"))
        plan = {
            "project": "receipt-contract",
            "domains": [
                {
                    "id": "core-dom",
                    "milestone": "M1",
                    "responsibility": "Core logic",
                    "leaves": [{"id": "01.1", "goal": "Verify strict receipt matching", "touches": ["src/app.py"]}],
                }
            ],
            "architecture": {
                "modules": [
                    {
                        "id": "comp:app",
                        "label": "App",
                        "role": "Core application runner",
                        "path_prefix": "src/app.py",
                        "leaves": ["core-dom#01.1"],
                    }
                ]
            },
            "contracts": [
                {
                    "id": "C1",
                    "kind": "MUST",
                    "title": "Check passes",
                    "leaf": "core-dom#01.1",
                    "command": cmd,
                }
            ],
        }
        plan_path = _write_plan(root, plan)
        base = pm.import_from_plan(root, plan_path, save=False)
        base["manifest"]["baseline_state"] = "complete"
        con_id = next(c["id"] for c in base["constraints"] if "ev:cmd:C1" in (c.get("evidence") or []))
        return base, plan, con_id, cmd, cmd_sha, script_sha

    def _apply_forged_receipt(self, base: dict, receipt: dict, script_sha: str) -> dict:
        model = copy.deepcopy(base)
        ev = next(e for e in model["evidence"] if e["id"] == "ev:cmd:C1")
        ev["status"] = "verified"
        ev["verification_kind"] = "behavior_tested"
        ev["content_sha256"] = script_sha
        ev["verified_at"] = "2026-12-30T03:00:00Z"
        ev["execution_receipt"] = copy.deepcopy(receipt)
        return model

    def _assert_receipt_not_promoted_by_delta(self, model: dict, plan: dict, root: Path) -> None:
        delta = md.delta_from_plan(model, plan, root=root)
        merged = md.apply_delta(model, delta, root=root)
        ev = next(e for e in merged["evidence"] if e["id"] == "ev:cmd:C1")
        self.assertNotEqual(ev.get("verification_kind"), "behavior_tested")
        self.assertEqual(ev["status"], "inferred")
        self.assertEqual(ev["verification_kind"], "command_declared")

    def test_receipt_full_match_passes_all_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            base, plan, con_id, cmd, cmd_sha, script_sha = self._build_receipt_contract_fixture(root)
            model = copy.deepcopy(base)
            pm.record_evidence_execution(
                model,
                "ev:cmd:C1",
                exit_code=0,
                executed_at="2026-12-30T03:00:00Z",
                subject_sha256=script_sha,
                command_sha256=cmd_sha,
                command=cmd,
                root=root,
            )

            rep = pm.validate_model(model, root=root)
            self.assertTrue(rep["ok"], rep["errors"])

            pm.save_model(root, model, validate=True)
            loaded = pm.load_model(root, validate=True)
            loaded_ev = next(e for e in loaded["evidence"] if e["id"] == "ev:cmd:C1")
            self.assertEqual(loaded_ev["status"], "verified")
            self.assertEqual(loaded_ev["verification_kind"], "behavior_tested")
            self.assertIs(type(loaded_ev["execution_receipt"]["exit_code"]), int)
            self.assertEqual(loaded_ev["execution_receipt"]["exit_code"], 0)
            self.assertEqual(loaded_ev["execution_receipt"]["command_sha256"], cmd_sha)
            self.assertEqual(loaded_ev["execution_receipt"]["subject_sha256"], script_sha)

            q = pm.compute_model_quality(loaded, root=root)
            self.assertEqual(q["evidence_tiers"]["behavior_tested"], 1)
            self.assertEqual(q["evidence_tiers"]["stale_or_refuted"], 0)
            self.assertEqual(q["evidence_tiers"]["inferred_or_declared"], 0)
            self.assertEqual(q["behavior_test_coverage"], 1.0)

            audit = pm.audit_model_depth(loaded, root=root)
            self.assertEqual(audit["untested_must_constraint_ids"], [])
            self.assertEqual(audit["declared_unexecuted_command_ids"], [])
            self.assertEqual(audit["stale_or_missing_symbol_evidence_ids"], [])

            pv = mp.project_views(loaded, root=root)
            ev_sum = pv["evidence_summary"]
            self.assertEqual(ev_sum["tiers"]["behavior_tested"], 1)
            self.assertEqual(ev_sum["by_tier"]["behavior_tested"], ["ev:cmd:C1"])
            self.assertEqual(mp._evaluate_evidence_tier(loaded_ev, set()), ("verified", "behavior_tested", "behavior_tested"))
            con_obj = next(c for c in loaded["constraints"] if c["id"] == con_id)
            self.assertEqual(
                mp._classify_object_evidence(con_obj, mp._build_evidence_map(loaded), set()),
                ("verified", [], []),
            )

            delta = md.delta_from_plan(loaded, plan, root=root)
            merged = md.apply_delta(loaded, delta, root=root)
            merged_ev = next(e for e in merged["evidence"] if e["id"] == "ev:cmd:C1")
            self.assertEqual(merged_ev["status"], "verified")
            self.assertEqual(merged_ev["verification_kind"], "behavior_tested")
            self.assertIs(type(merged_ev["execution_receipt"]["exit_code"]), int)
            self.assertEqual(merged_ev["execution_receipt"]["exit_code"], 0)
            self.assertEqual(merged_ev["execution_receipt"]["command_sha256"], cmd_sha)
            self.assertEqual(merged_ev["execution_receipt"]["subject_sha256"], script_sha)
            self.assertEqual(merged_ev["content_sha256"], script_sha)

    def test_receipt_missing_digests_and_bool_exit_code_rejected_across_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            base, plan, con_id, _cmd, cmd_sha, script_sha = self._build_receipt_contract_fixture(root)
            full_receipt = {
                "exit_code": 0,
                "executed_at": "2026-12-30T03:00:00Z",
                "command_sha256": cmd_sha,
                "subject_sha256": script_sha,
                "runner": "osmp",
            }
            cases = [
                ("missing_command_sha256", {k: v for k, v in full_receipt.items() if k != "command_sha256"}),
                ("empty_command_sha256", dict(full_receipt, command_sha256="")),
                ("missing_subject_sha256", {k: v for k, v in full_receipt.items() if k != "subject_sha256"}),
                ("empty_subject_sha256", dict(full_receipt, subject_sha256="")),
                ("missing_both_digests", {"exit_code": 0, "executed_at": "2026-12-30T03:00:00Z", "runner": "osmp"}),
                ("bool_false_exit_code", dict(full_receipt, exit_code=False)),
                ("bool_true_exit_code", dict(full_receipt, exit_code=True)),
            ]

            for label, receipt in cases:
                with self.subTest(case=label):
                    forged = self._apply_forged_receipt(base, receipt, script_sha)

                    rep = pm.validate_model(forged, root=root)
                    self.assertFalse(rep["ok"])
                    self.assertIn("unverified_command_evidence", {e["code"] for e in rep["errors"]})

                    pm.save_model(root, forged, validate=False)
                    with self.assertRaises(pm.ModelValidationError) as ctx:
                        pm.load_model(root, validate=True)
                    self.assertIn("unverified_command_evidence", {e["code"] for e in ctx.exception.errors})

                    q = pm.compute_model_quality(forged, root=root)
                    self.assertEqual(q["evidence_tiers"]["behavior_tested"], 0)
                    self.assertEqual(q["evidence_tiers"]["inferred_or_declared"], 1)
                    self.assertEqual(q["evidence_tiers"]["command_declared"], 1)
                    self.assertEqual(q["behavior_test_coverage"], 0.0)

                    audit = pm.audit_model_depth(forged, root=root)
                    self.assertIn(con_id, audit["untested_must_constraint_ids"])
                    self.assertIn("ev:cmd:C1", audit["declared_unexecuted_command_ids"])

                    pv = mp.project_views(forged, root=root)
                    ev_sum = pv["evidence_summary"]
                    self.assertEqual(ev_sum["tiers"]["behavior_tested"], 0)
                    self.assertEqual(ev_sum["tiers"]["inferred_or_declared"], 1)
                    self.assertEqual(ev_sum["by_tier"]["behavior_tested"], [])
                    forged_ev = next(e for e in forged["evidence"] if e["id"] == "ev:cmd:C1")
                    self.assertEqual(
                        mp._evaluate_evidence_tier(forged_ev, set()),
                        ("inferred", "command_declared", "inferred_or_declared"),
                    )
                    con_obj = next(c for c in forged["constraints"] if c["id"] == con_id)
                    self.assertNotEqual(
                        mp._classify_object_evidence(con_obj, mp._build_evidence_map(forged), set())[0],
                        "verified",
                    )

                    self._assert_receipt_not_promoted_by_delta(forged, plan, root)

            # record_evidence_execution rejects bool exit_code even with valid digests
            for bool_code in (False, True):
                with self.assertRaises(pm.ModelValidationError):
                    pm.record_evidence_execution(
                        copy.deepcopy(base),
                        "ev:cmd:C1",
                        exit_code=bool_code,
                        command_sha256=cmd_sha,
                        subject_sha256=script_sha,
                        root=root,
                    )

            # record_evidence_execution does not promote command evidence missing command digest
            no_cmd_model = pm.empty_model("no-cmd-digest")
            no_cmd_model["manifest"]["baseline_state"] = "complete"
            no_cmd_model["evidence"] = [
                {
                    "id": "ev:cmd:nocmd",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "path": "scripts/check.sh",
                    "command": "",
                    "content_sha256": script_sha,
                    "status": "inferred",
                    "verification_kind": "command_declared",
                    "provenance": _prov(),
                }
            ]
            ev_nocmd = pm.record_evidence_execution(
                no_cmd_model,
                "ev:cmd:nocmd",
                exit_code=0,
                command="",
                command_sha256="",
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(ev_nocmd["status"], "inferred")
            self.assertEqual(ev_nocmd["verification_kind"], "command_declared")
            self.assertEqual(ev_nocmd["verified_at"], "")

    def test_receipt_mismatched_digests_and_disk_change_rejected_across_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            base, plan, con_id, cmd, cmd_sha, script_sha = self._build_receipt_contract_fixture(root)
            other_cmd_sha = _sha256_bytes(b"bash scripts/other.sh")
            other_subj_sha = _sha256_bytes(b"different subject content")
            full_receipt = {
                "exit_code": 0,
                "executed_at": "2026-12-30T03:00:00Z",
                "command_sha256": cmd_sha,
                "subject_sha256": script_sha,
                "runner": "osmp",
            }
            mismatch_cases = [
                ("short_command_sha256", dict(full_receipt, command_sha256="deadbeef"), "deadbeef", script_sha),
                ("other_command_sha256", dict(full_receipt, command_sha256=other_cmd_sha), other_cmd_sha, script_sha),
                ("short_subject_sha256", dict(full_receipt, subject_sha256="abc123"), cmd_sha, "abc123"),
                ("other_subject_sha256", dict(full_receipt, subject_sha256=other_subj_sha), cmd_sha, other_subj_sha),
                ("mismatched_receipt_command", dict(full_receipt, command="bash scripts/other.sh"), None, None),
            ]

            for label, receipt, rec_cmd_sha, rec_subj_sha in mismatch_cases:
                with self.subTest(case=label):
                    forged = self._apply_forged_receipt(base, receipt, script_sha)

                    rep = pm.validate_model(forged, root=root)
                    self.assertFalse(rep["ok"])
                    self.assertIn("unverified_command_evidence", {e["code"] for e in rep["errors"]})

                    pm.save_model(root, forged, validate=False)
                    with self.assertRaises(pm.ModelValidationError) as ctx:
                        pm.load_model(root, validate=True)
                    self.assertIn("unverified_command_evidence", {e["code"] for e in ctx.exception.errors})

                    q = pm.compute_model_quality(forged, root=root)
                    self.assertEqual(q["evidence_tiers"]["behavior_tested"], 0)
                    self.assertEqual(q["evidence_tiers"]["stale_or_refuted"], 1)
                    self.assertEqual(q["behavior_test_coverage"], 0.0)

                    audit = pm.audit_model_depth(forged, root=root)
                    self.assertIn(con_id, audit["untested_must_constraint_ids"])
                    self.assertIn("ev:cmd:C1", audit["stale_or_missing_symbol_evidence_ids"])

                    pv = mp.project_views(forged, root=root)
                    ev_sum = pv["evidence_summary"]
                    self.assertEqual(ev_sum["tiers"]["behavior_tested"], 0)
                    self.assertEqual(ev_sum["tiers"]["stale_or_refuted"], 1)
                    self.assertIn("ev:cmd:C1", ev_sum["stale_evidence_ids"])
                    forged_ev = next(e for e in forged["evidence"] if e["id"] == "ev:cmd:C1")
                    self.assertEqual(
                        mp._evaluate_evidence_tier(forged_ev, set()),
                        ("stale", "stale_hash", "stale_or_refuted"),
                    )
                    con_obj = next(c for c in forged["constraints"] if c["id"] == con_id)
                    self.assertEqual(
                        mp._classify_object_evidence(con_obj, mp._build_evidence_map(forged), set()),
                        ("stale", [], ["ev:cmd:C1"]),
                    )

                    self._assert_receipt_not_promoted_by_delta(forged, plan, root)

                    rec_model = copy.deepcopy(base)
                    rec_kwargs: dict = {
                        "exit_code": 0,
                        "executed_at": "2026-12-30T03:05:00Z",
                        "root": root,
                    }
                    if rec_cmd_sha is not None and rec_subj_sha is not None:
                        rec_kwargs["command_sha256"] = rec_cmd_sha
                        rec_kwargs["subject_sha256"] = rec_subj_sha
                    else:
                        rec_kwargs["command"] = "bash scripts/other.sh"
                        rec_kwargs["command_sha256"] = cmd_sha
                        rec_kwargs["subject_sha256"] = script_sha
                    ev_rec = pm.record_evidence_execution(rec_model, "ev:cmd:C1", **rec_kwargs)
                    self.assertEqual(ev_rec["status"], "stale")
                    self.assertEqual(ev_rec["verification_kind"], "stale_hash")
                    self.assertEqual(ev_rec["verified_at"], "")

            # Test evidence without ev.command rejects invalid or mismatched receipt command digest
            for label, test_receipt in [
                ("short_cmd_sha", {"exit_code": 0, "command_sha256": "deadbeef", "subject_sha256": script_sha}),
                (
                    "cmd_digest_mismatch",
                    {"exit_code": 0, "command": "bash scripts/other.sh", "command_sha256": cmd_sha, "subject_sha256": script_sha},
                ),
            ]:
                with self.subTest(test_evidence_case=label):
                    test_model = pm.empty_model("test-ev-mismatch")
                    test_model["manifest"]["baseline_state"] = "complete"
                    test_model["evidence"] = [
                        {
                            "id": "ev:test:1",
                            "kind": "evidence",
                            "evidence_type": "test",
                            "path": "scripts/check.sh",
                            "command": "",
                            "content_sha256": script_sha,
                            "status": "verified",
                            "verification_kind": "behavior_tested",
                            "execution_receipt": test_receipt,
                            "provenance": _prov(),
                        }
                    ]
                    self.assertFalse(pm.validate_model(test_model, root=root)["ok"])
                    self.assertIn("unverified_command_evidence", {e["code"] for e in pm.validate_model(test_model, root=root)["errors"]})
                    self.assertEqual(pm.compute_model_quality(test_model, root=root)["evidence_tiers"]["stale_or_refuted"], 1)
                    self.assertEqual(mp.project_views(test_model, root=root)["evidence_summary"]["tiers"]["behavior_tested"], 0)
                    self.assertEqual(mp.project_views(test_model, root=root)["evidence_summary"]["tiers"]["stale_or_refuted"], 1)

            # Disk content change after valid full-match receipt invalidates across layers
            recorded = copy.deepcopy(base)
            pm.record_evidence_execution(
                recorded,
                "ev:cmd:C1",
                exit_code=0,
                executed_at="2026-12-30T03:10:00Z",
                command=cmd,
                command_sha256=cmd_sha,
                subject_sha256=script_sha,
                root=root,
            )
            self.assertTrue(pm.validate_model(recorded, root=root)["ok"])

            new_sha = _write_and_hash(root / "scripts" / "check.sh", "#!/usr/bin/env bash\necho drifted\nexit 0\n")
            self.assertNotEqual(new_sha, script_sha)

            rep_drift = pm.validate_model(recorded, root=root)
            self.assertFalse(rep_drift["ok"])
            self.assertIn("unverified_command_evidence", {e["code"] for e in rep_drift["errors"]})

            pm.save_model(root, recorded, validate=False)
            with self.assertRaises(pm.ModelValidationError) as ctx:
                pm.load_model(root, validate=True)
            self.assertIn("unverified_command_evidence", {e["code"] for e in ctx.exception.errors})

            q_drift = pm.compute_model_quality(recorded, root=root)
            self.assertEqual(q_drift["evidence_tiers"]["behavior_tested"], 0)
            self.assertEqual(q_drift["evidence_tiers"]["stale_or_refuted"], 1)
            self.assertEqual(q_drift["behavior_test_coverage"], 0.0)

            audit_drift = pm.audit_model_depth(recorded, root=root)
            self.assertIn(con_id, audit_drift["untested_must_constraint_ids"])
            self.assertIn("ev:cmd:C1", audit_drift["stale_or_missing_symbol_evidence_ids"])

            drift_rep = md.detect_drift(recorded, root)
            self.assertTrue(drift_rep["has_drift"])
            pv_drift = mp.project_views(recorded, drift_report=drift_rep, root=root)
            self.assertEqual(pv_drift["evidence_summary"]["tiers"]["behavior_tested"], 0)
            self.assertEqual(pv_drift["evidence_summary"]["tiers"]["stale_or_refuted"], 1)
            self.assertIn("ev:cmd:C1", pv_drift["evidence_summary"]["stale_evidence_ids"])

            self._assert_receipt_not_promoted_by_delta(recorded, plan, root)

            ev_after_drift = pm.record_evidence_execution(
                copy.deepcopy(recorded),
                "ev:cmd:C1",
                exit_code=0,
                executed_at="2026-12-30T03:15:00Z",
                command=cmd,
                command_sha256=cmd_sha,
                subject_sha256=script_sha,
                root=root,
            )
            self.assertEqual(ev_after_drift["status"], "stale")
            self.assertEqual(ev_after_drift["verification_kind"], "stale_hash")
            self.assertEqual(ev_after_drift["verified_at"], "")
            self.assertEqual(ev_after_drift["content_sha256"], new_sha)


class TestSymbolVerificationAndDepthAudit(unittest.TestCase):
    def test_python_symbol_ast_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _write_and_hash(
                root / "src" / "service.py",
                (
                    "MAX_RETRIES = 3\n"
                    "# def ghost_comment():\n"
                    "#     pass\n"
                    "DOC = 'def ghost_string(): pass'\n\n"
                    "class Service:\n"
                    "    async def handle(self):\n"
                    "        return MAX_RETRIES\n\n"
                    "class Other:\n"
                    "    def only_other(self):\n"
                    "        return 1\n"
                ),
            )
            _write_and_hash(root / "src" / "pkg" / "mod.py", "def inside():\n    return 1\n")

            cases = [
                ("m_qual", "src/service.py", "Service.handle", "verified", "symbol_verified"),
                ("m_async", "src/service.py", "handle", "verified", "symbol_verified"),
                ("m_const", "src/service.py", "MAX_RETRIES", "verified", "symbol_verified"),
                ("m_wrong_cls", "src/service.py", "Service.only_other", "inferred", "symbol_missing"),
                ("m_comment", "src/service.py", "ghost_comment", "inferred", "symbol_missing"),
                ("m_string", "src/service.py", "ghost_string", "inferred", "symbol_missing"),
                ("m_dir", "src/pkg", "", "inferred", "directory_only"),
            ]
            modules = [
                {
                    "id": f"comp:{mid}",
                    "label": mid,
                    "role": f"Component for {mid}",
                    "path_prefix": rel,
                    "ports": ([{"name": sym, "symbols": [sym]}] if sym else []),
                    "leaves": ["py-dom#01.1"],
                }
                for mid, rel, sym, _st, _vk in cases
            ]
            # import_from_plan deduplicates evidence by normalized path, so verify each symbol
            # through its own minimal plan import for independent path checks.
            for mid, rel, sym, exp_status, exp_vk in cases:
                plan = {
                    "project": "py-ast",
                    "domains": [
                        {
                            "id": "py-dom",
                            "milestone": "M1",
                            "responsibility": "Python symbols",
                            "leaves": [{"id": "01.1", "goal": "Verify AST", "touches": []}],
                        }
                    ],
                    "architecture": {"modules": [m for m in modules if m["id"] == f"comp:{mid}"]},
                }
                plan_path = _write_plan(root, plan, change=mid)
                model = pm.import_from_plan(root, plan_path, save=False)
                comp = model["architecture"]["components"][0]
                ev_map = {e["id"]: e for e in model["evidence"]}
                ev = ev_map[comp["evidence"][0]]
                self.assertEqual(ev["status"], exp_status, f"{mid}:{sym}")
                self.assertEqual(ev["verification_kind"], exp_vk, f"{mid}:{sym}")

    def test_go_symbol_verification_strips_comments_and_strings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            go_source = (
                "package svc\n\n"
                "// func (r *Real) LineCommentGhost() {}\n"
                "/*\n"
                "func (r *Real) BlockCommentGhost() {}\n"
                "*/\n"
                "const doubleQuoted = \"func (r *Real) StrGhost() {}\"\n"
                "const rawQuoted = `\n"
                "func (r *Real) RawGhost() {}\n"
                "`\n\n"
                "type Real struct {\n"
                "    FieldName int\n"
                "}\n\n"
                "type Runner interface {\n"
                "    Run() error\n"
                "}\n\n"
                "func (r *Real) Handle() error {\n"
                "    return nil\n"
                "}\n\n"
                "type Other struct{}\n\n"
                "func (o Other) OnlyOther() {}\n"
            )
            _write_and_hash(root / "pkg" / "svc" / "handler.go", go_source)

            cases = [
                ("pos_real_handle", "Real.Handle", "verified", "symbol_verified"),
                ("pos_other_only", "Other.OnlyOther", "verified", "symbol_verified"),
                ("pos_struct_field", "Real.FieldName", "verified", "symbol_verified"),
                ("pos_iface_method", "Runner.Run", "verified", "symbol_verified"),
                ("pos_pkg_qualified", "svc.Real.Handle", "verified", "symbol_verified"),
                ("pos_pkg_func", "svc.Handle", "verified", "symbol_verified"),
                ("neg_wrong_recv", "Real.OnlyOther", "inferred", "symbol_missing"),
                ("neg_line_comment", "Real.LineCommentGhost", "inferred", "symbol_missing"),
                ("neg_line_comment_bare", "LineCommentGhost", "inferred", "symbol_missing"),
                ("neg_block_comment", "Real.BlockCommentGhost", "inferred", "symbol_missing"),
                ("neg_block_comment_bare", "BlockCommentGhost", "inferred", "symbol_missing"),
                ("neg_str_ghost", "Real.StrGhost", "inferred", "symbol_missing"),
                ("neg_str_ghost_bare", "StrGhost", "inferred", "symbol_missing"),
                ("neg_raw_ghost", "Real.RawGhost", "inferred", "symbol_missing"),
                ("neg_raw_ghost_bare", "RawGhost", "inferred", "symbol_missing"),
            ]
            for cid, sym, exp_status, exp_vk in cases:
                plan = {
                    "project": "go-sym",
                    "domains": [
                        {
                            "id": "go-dom",
                            "milestone": "M1",
                            "responsibility": "Go symbols",
                            "leaves": [{"id": "01.1", "goal": "Verify Go", "touches": []}],
                        }
                    ],
                    "architecture": {
                        "modules": [
                            {
                                "id": f"comp:{cid}",
                                "label": cid,
                                "role": f"Go check for {sym}",
                                "path_prefix": "pkg/svc/handler.go",
                                "ports": [{"name": sym, "symbols": [sym]}],
                                "leaves": ["go-dom#01.1"],
                            }
                        ]
                    },
                }
                plan_path = _write_plan(root, plan, change=cid)
                model = pm.import_from_plan(root, plan_path, save=False)
                comp = model["architecture"]["components"][0]
                ev_map = {e["id"]: e for e in model["evidence"]}
                ev = ev_map[comp["evidence"][0]]
                self.assertEqual(ev["status"], exp_status, f"{cid}:{sym}")
                self.assertEqual(ev["verification_kind"], exp_vk, f"{cid}:{sym}")

    def test_mechanism_steps_invariant_refs_trace_and_depth_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model, shas = _build_rich_model_and_files(root)

            # Valid model validates and trace_object traverses invariant_refs
            self.assertTrue(pm.validate_model(model, root=root)["ok"])
            tr = pm.trace_object(model, "mech:verify-flow", root=root)
            self.assertIn(
                {"from": "mech:verify-flow", "field": "invariant_refs", "to": "C-MUST-1"},
                tr["chain"],
            )
            self.assertIn("C-MUST-1", {c["id"] for c in tr["contracts"]})

            # Dangling actor_component and invariant_refs fail validation
            bad_actor = copy.deepcopy(model)
            bad_actor["domains"]["runtime"]["mechanisms"][1]["steps"][0]["actor_component"] = "comp:ghost"
            rep_actor = pm.validate_model(bad_actor, root=root)
            self.assertFalse(rep_actor["ok"])
            self.assertTrue(
                any(e["code"] == "dangling_ref" and e.get("field") == "steps[0].actor_component" for e in rep_actor["errors"])
            )

            bad_inv = copy.deepcopy(model)
            bad_inv["domains"]["runtime"]["mechanisms"][1]["invariant_refs"] = ["C-GHOST"]
            rep_inv = pm.validate_model(bad_inv, root=root)
            self.assertFalse(rep_inv["ok"])
            self.assertTrue(
                any(e["code"] == "dangling_ref" and e.get("field") == "invariant_refs" for e in rep_inv["errors"])
            )

            # Build audit model containing all five evidence tiers and depth issues
            audit_model = copy.deepcopy(model)
            audit_model["architecture"]["components"].append(
                {
                    "id": "comp:hollow",
                    "kind": "component",
                    "label": "Hollow",
                    "role": "Hollow",
                    "domain": "runtime",
                    "evidence": [],
                    "provenance": _prov(),
                }
            )
            audit_model["concepts"].append(
                {
                    "id": "concept:hollow",
                    "kind": "concept",
                    "name": "Hollow Concept",
                    "summary": "",
                    "purpose": "",
                    "domain": "runtime",
                    "provenance": _prov(),
                }
            )
            audit_model["decisions"].append(
                {
                    "id": "ADR-HOLLOW",
                    "kind": "decision",
                    "title": "Hollow Decision",
                    "context": "",
                    "choice": "Do something",
                    "tradeoffs": "",
                    "domain": "runtime",
                    "provenance": _prov(),
                }
            )
            audit_model["domains"]["runtime"]["mechanisms"].append(
                {
                    "id": "mech:no-recovery",
                    "kind": "mechanism",
                    "mechanism_kind": "algorithm",
                    "name": "No Recovery",
                    "domain": "runtime",
                    "steps": [],
                    "provenance": _prov(),
                }
            )
            audit_model["constraints"].append(
                {
                    "id": "C-UNTESTED",
                    "kind": "constraint",
                    "rule_kind": "MUST",
                    "title": "Untested invariant",
                    "domain": "runtime",
                    "evidence": ["ev:cmd:declared"],
                    "provenance": _prov(),
                }
            )
            audit_model["evidence"].extend([
                {
                    "id": "ev:cmd:declared",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "path": "scripts/check.sh",
                    "command": "bash scripts/check.sh",
                    "content_sha256": shas["scripts/check.sh"],
                    "status": "inferred",
                    "verification_kind": "command_declared",
                    "verified_at": "",
                    "provenance": _prov(),
                },
                {
                    "id": "ev:sym:missing",
                    "kind": "evidence",
                    "evidence_type": "source",
                    "path": "src/core.py",
                    "symbol": "Engine.NonExistent",
                    "content_sha256": shas["src/core.py"],
                    "status": "verified",
                    "verification_kind": "symbol_verified",
                    "provenance": _prov(),
                },
                {
                    "id": "ev:missing:file",
                    "kind": "evidence",
                    "evidence_type": "source",
                    "path": "src/does_not_exist.py",
                    "status": "missing",
                    "verification_kind": "missing_target",
                    "provenance": _prov(),
                },
                {
                    "id": "ev:stale:refuted",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "path": "scripts/check.sh",
                    "command": "bash scripts/check.sh",
                    "content_sha256": shas["scripts/check.sh"],
                    "status": "stale",
                    "verification_kind": "counter_example",
                    "refuted": True,
                    "execution_receipt": {"exit_code": 1},
                    "provenance": _prov(),
                },
            ])

            quality = pm.compute_model_quality(audit_model, root=root)
            tiers = quality["evidence_tiers"]
            self.assertEqual(tiers["behavior_tested"], 1)
            self.assertEqual(tiers["source_verified"], 4)
            self.assertEqual(tiers["symbol_verified"], 3)
            self.assertEqual(tiers["file_exists_only"], 1)
            self.assertEqual(tiers["inferred_or_declared"], 2)
            self.assertEqual(tiers["command_declared"], 1)
            self.assertEqual(tiers["missing"], 1)
            self.assertEqual(tiers["stale_or_refuted"], 1)

            audit = pm.audit_model_depth(audit_model, root=root)
            self.assertEqual(audit["hollow_object_ids"], ["ADR-HOLLOW", "comp:hollow", "concept:hollow"])
            self.assertEqual(audit["unanchored_component_ids"], ["comp:hollow"])
            self.assertEqual(audit["mechanisms_missing_failure_recovery"], ["mech:no-recovery"])
            self.assertEqual(audit["untested_must_constraint_ids"], ["C-UNTESTED"])
            self.assertEqual(audit["declared_unexecuted_command_ids"], ["ev:cmd:declared"])
            self.assertEqual(audit["stale_or_missing_symbol_evidence_ids"], ["ev:stale:refuted", "ev:sym:missing"])
            finding_codes = {f["code"] for f in audit["findings"]}
            self.assertTrue(
                {
                    "hollow_object",
                    "unanchored_component",
                    "mechanism_missing_failure_recovery",
                    "untested_must_constraint",
                    "declared_unexecuted_command",
                    "stale_or_missing_symbol_evidence",
                }.issubset(finding_codes)
            )


class TestModelDeltaAndDriftGating(unittest.TestCase):
    def test_apply_delta_modify_changes_patch_and_rename_remove_refs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model, _shas = _build_rich_model_and_files(root)
            base_rev = pm.compute_model_revision(model)

            # modify via "changes" and "patch"
            d_mod = {
                "base_revision": base_rev,
                "operations": [
                    {"op": "modify", "id": "comp:core", "changes": {"role": "Updated via changes"}},
                    {"op": "modify", "id": "comp:caller", "patch": {"role": "Updated via patch"}},
                ],
            }
            updated = md.apply_delta(model, d_mod, root=root)
            comps = {c["id"]: c for c in updated["architecture"]["components"]}
            self.assertEqual(comps["comp:core"]["role"], "Updated via changes")
            self.assertEqual(comps["comp:caller"]["role"], "Updated via patch")

            # rename rewrites steps[*].actor_component and invariant_refs
            d_ren = {
                "base_revision": base_rev,
                "operations": [
                    {"op": "rename", "id": "comp:core", "new_id": "comp:engine", "update_refs": True},
                    {"op": "rename", "id": "C-MUST-1", "new_id": "C-MUST-RENAMED", "update_refs": True},
                ],
            }
            renamed = md.apply_delta(model, d_ren, root=root)
            mechs = {m["id"]: m for m in renamed["domains"]["runtime"]["mechanisms"]}
            self.assertEqual(mechs["mech:job-sm"]["steps"][0]["actor_component"], "comp:engine")
            self.assertEqual(mechs["mech:verify-flow"]["steps"][1]["actor_component"], "comp:engine")
            self.assertEqual(mechs["mech:verify-flow"]["invariant_refs"], ["C-MUST-RENAMED"])

            # non-cascade remove protects steps[*].actor_component and invariant_refs
            d_rm_comp = {
                "base_revision": base_rev,
                "operations": [{"op": "remove", "kind": "component", "id": "comp:core", "cascade_refs": False}],
            }
            with self.assertRaises((md.DeltaError, pm.ModelValidationError)) as ctx_comp:
                md.apply_delta(model, d_rm_comp, root=root)
            self.assertIn("dangling_ref", {e["code"] for e in ctx_comp.exception.errors})

            d_rm_con = {
                "base_revision": base_rev,
                "operations": [{"op": "remove", "kind": "constraint", "id": "C-MUST-1", "cascade_refs": False}],
            }
            with self.assertRaises((md.DeltaError, pm.ModelValidationError)) as ctx_con:
                md.apply_delta(model, d_rm_con, root=root)
            self.assertIn("dangling_ref", {e["code"] for e in ctx_con.exception.errors})

            # cascade remove clears steps[*].actor_component and invariant_refs cleanly
            d_rm_cascade = {
                "base_revision": base_rev,
                "operations": [
                    {"op": "remove", "kind": "component", "id": "comp:core", "cascade_refs": True},
                    {"op": "remove", "kind": "constraint", "id": "C-MUST-1", "cascade_refs": True},
                ],
            }
            cascaded = md.apply_delta(model, d_rm_cascade, root=root)
            c_mechs = {m["id"]: m for m in cascaded["domains"]["runtime"]["mechanisms"]}
            self.assertEqual(c_mechs["mech:job-sm"]["steps"][0]["actor_component"], "")
            self.assertEqual(c_mechs["mech:verify-flow"]["steps"][1]["actor_component"], "")
            self.assertEqual(c_mechs["mech:verify-flow"]["invariant_refs"], [])

    def test_delta_from_plan_preserves_behavior_tested(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            script_sha = _write_and_hash(root / "scripts" / "check.sh", "#!/usr/bin/env bash\nexit 0\n")
            _write_and_hash(root / "src" / "app.py", "def run():\n    return 1\n")

            plan = {
                "project": "preserve-tested",
                "domains": [
                    {
                        "id": "core-dom",
                        "milestone": "M1",
                        "responsibility": "Core logic",
                        "leaves": [{"id": "01.1", "goal": "Keep tested receipt", "touches": ["src/app.py"]}],
                    }
                ],
                "architecture": {
                    "modules": [
                        {
                            "id": "comp:app",
                            "label": "App",
                            "role": "Core application runner",
                            "path_prefix": "src/app.py",
                            "leaves": ["core-dom#01.1"],
                        }
                    ]
                },
                "contracts": [
                    {
                        "id": "C1",
                        "kind": "MUST",
                        "title": "Check passes",
                        "leaf": "core-dom#01.1",
                        "command": "bash scripts/check.sh",
                    }
                ],
            }
            plan_path = _write_plan(root, plan)
            base = pm.import_from_plan(root, plan_path, save=False)
            pm.record_evidence_execution(
                base,
                "ev:cmd:C1",
                exit_code=0,
                executed_at="2026-12-30T02:00:00Z",
                subject_sha256=script_sha,
                command="bash scripts/check.sh",
                root=root,
            )

            # Re-importing same plan with static unexecuted command must not downgrade receipt
            delta = md.delta_from_plan(base, plan, root=root)
            merged = md.apply_delta(base, delta, root=root)
            ev = {e["id"]: e for e in merged["evidence"]}["ev:cmd:C1"]
            self.assertEqual(ev["status"], "verified")
            self.assertEqual(ev["verification_kind"], "behavior_tested")
            self.assertEqual(ev["execution_receipt"]["exit_code"], 0)
            self.assertEqual(ev["content_sha256"], script_sha)

    def test_detect_drift_scoped_background_vs_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model, _shas = _build_rich_model_and_files(root)
            core_delta = {
                "base_revision": pm.compute_model_revision(model),
                "operations": [
                    {"op": "modify", "id": "comp:core", "patch": {"role": "Refined core executor"}}
                ],
            }

            # Drift only in unrelated component -> background only
            _write_and_hash(root / "src" / "other.py", "def helper():\n    return 999\n")
            bg_by_delta = md.detect_drift(model, root, delta=core_delta)
            self.assertTrue(bg_by_delta["has_drift"])
            self.assertFalse(bg_by_delta["has_blocking_drift"])
            self.assertTrue(bg_by_delta["has_background_drift"])
            self.assertEqual(bg_by_delta["blocking_findings"], [])
            self.assertIn("ev:other", {f["object_id"] for f in bg_by_delta["background_findings"]})

            bg_by_ids = md.detect_drift(model, root, impact_object_ids={"comp:core"})
            self.assertTrue(bg_by_ids["has_drift"])
            self.assertFalse(bg_by_ids["has_blocking_drift"])
            self.assertTrue(bg_by_ids["has_background_drift"])

            # Drift in impacted caller (comp:caller -> comp:core) -> blocking
            _write_and_hash(
                root / "src" / "caller.py",
                "from src import core\n\ndef invoke(payload):\n    return core.Engine().execute((payload, 1))\n",
            )
            blk_caller = md.detect_drift(model, root, delta=core_delta)
            self.assertTrue(blk_caller["has_drift"])
            self.assertTrue(blk_caller["has_blocking_drift"])
            self.assertIn("ev:caller", {f["object_id"] for f in blk_caller["blocking_findings"]})

            # Direct drift on target comp:core -> blocking
            _write_and_hash(
                root / "src" / "core.py",
                "from src import store\n\nMAX_RETRIES = 5\n\nclass Engine:\n    def execute(self, payload):\n        return store.persist(payload)\n",
            )
            blk_core = md.detect_drift(model, root, impact_object_ids={"comp:core"})
            self.assertTrue(blk_core["has_drift"])
            self.assertTrue(blk_core["has_blocking_drift"])
            self.assertIn("ev:core", {f["object_id"] for f in blk_core["blocking_findings"]})


class TestArchifyProjectionAndPlanBridge(unittest.TestCase):
    def test_project_views_all_diagram_types_and_node_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model, _shas = _build_rich_model_and_files(root)
            _write_and_hash(root / "src" / "added.py", "def handle_new():\n    return True\n")

            delta = {
                "base_revision": pm.compute_model_revision(model),
                "operations": [
                    {
                        "op": "add",
                        "kind": "component",
                        "id": "comp:added",
                        "object": {
                            "id": "comp:added",
                            "kind": "component",
                            "label": "Added Service",
                            "role": "Handles newly introduced extension point.",
                            "path_prefix": "src/added.py",
                            "source_files": ["src/added.py"],
                            "domain": "storage",
                            "evidence": [],
                            "provenance": _prov(),
                        },
                    },
                    {
                        "op": "modify",
                        "id": "comp:core",
                        "patch": {"role": "Executes jobs with extended verification hook."},
                    },
                    {
                        "op": "remove",
                        "kind": "component",
                        "id": "comp:other",
                        "cascade_refs": True,
                    },
                    {
                        "op": "add",
                        "kind": "edge",
                        "object": {
                            "from": "comp:core",
                            "to": "comp:added",
                            "contract": "C-MUST-1",
                            "reason": "core delegates extension work",
                        },
                    },
                    {
                        "op": "remove",
                        "kind": "edge",
                        "from": "comp:caller",
                        "to": "comp:core",
                        "contract": "C-MUST-1",
                    },
                ],
            }
            target_model = md.apply_delta(model, delta, root=root)
            diff = md.diff_models(model, target_model)

            proj_proj = mp.project_views(model, mode="project", root=root)
            proj_rev = mp.project_views(model, mode="change_review", delta=delta, root=root)

            exp = proj_rev["explainer_doc"]
            diag_blocks = _collect_diagram_blocks(exp)
            diag_types = {b["diagramType"] for b in diag_blocks}
            self.assertEqual(
                {"tree", "architecture", "sequence", "lifecycle", "workflow", "erd"}.issubset(diag_types),
                True,
                f"missing diagram types: {diag_types}",
            )

            all_blocks = [
                blk
                for pnl in (exp.get("panels") or [])
                for blk in (pnl.get("blocks") or [])
                if isinstance(blk, dict)
            ]
            self.assertTrue(any(b.get("type") == "metric" for b in all_blocks))
            arch_panel = next(p for p in exp["panels"] if p.get("id") == "panel-architecture")
            self.assertTrue(any(b.get("type") == "steps" for b in (arch_panel.get("blocks") or [])))

            # Verify merged architecture superset includes base + added + removed nodes and edges with change tags
            merged_direct = mp.build_architecture_spec(model, diff=diff, side="merged")
            for spec in (merged_direct, proj_rev["merged_architecture_spec"]):
                comp_changes = {c["label"]: c.get("change") for c in spec["components"]}
                self.assertIn("Added Service", comp_changes)
                self.assertEqual(comp_changes["Added Service"], "added")
                self.assertEqual(comp_changes["Other Utility"], "removed")
                self.assertEqual(comp_changes["Core Engine"], "modified")
                self.assertEqual(comp_changes["Caller"], "unchanged")

                conn_changes = {c.get("change") for c in spec["connections"]}
                self.assertTrue({"added", "removed"}.issubset(conn_changes), conn_changes)

            # Sequence diagram fork and safe viewBox
            seq_blocks = [b for b in diag_blocks if b["diagramType"] == "sequence"]
            self.assertTrue(seq_blocks)
            seq_spec = seq_blocks[0]["spec"]
            view_w, view_h = seq_spec["meta"]["viewBox"]
            self.assertGreater(view_w, 0)
            self.assertGreater(view_h, max(m["y"] for m in seq_spec["messages"]))
            if seq_spec.get("segments"):
                self.assertGreater(view_h, max(s["to"] for s in seq_spec["segments"]))
                seg_labels = {s["label"] for s in seq_spec["segments"]}
                self.assertTrue({"旧路径", "新路径"}.issubset(seg_labels), seg_labels)

            # Lifecycle diagram includes synthesized failure state and recovery_strategy text
            life_blocks = [b for b in diag_blocks if b["diagramType"] == "lifecycle"]
            self.assertTrue(life_blocks)
            life_spec = life_blocks[0]["spec"]
            self.assertTrue(any(s.get("type") == "failure" for s in life_spec["states"]))
            recovery_text = json.dumps(life_spec, ensure_ascii=False)
            self.assertIn("Rollback uncommitted state", recovery_text)

            # nodeSources map valid node_id -> valid source_id without dangling refs
            sources = exp.get("sources") or []
            src_by_id = {s["id"]: s for s in sources}
            for s in sources:
                self.assertIn("id", s)
                self.assertIn("title", s)
                if "path" in s:
                    self.assertTrue(str(s["path"]).strip())
            has_any_node_sources = False
            for blk in diag_blocks:
                ns = blk.get("nodeSources") or {}
                if not ns:
                    continue
                has_any_node_sources = True
                valid_nodes = _extract_block_node_ids(blk["spec"])
                for nid, sid in ns.items():
                    self.assertIn(nid, valid_nodes, f"{blk['id']}: node {nid}")
                    self.assertIn(sid, src_by_id, f"{blk['id']}: source {sid}")
            self.assertTrue(has_any_node_sources)

            # verify_projectable passes
            vp = mp.verify_projectable(model, root=root)
            self.assertTrue(vp["ok"], vp["errors"])
            self.assertEqual(vp["errors"], [])

            # Optional real Archify CLI strict validation
            archify_bin = _find_archify_bin()
            if archify_bin is not None:
                for label, doc in (("project", proj_proj["explainer_doc"]), ("change_review", exp)):
                    out_file = root / f"{label}.explainer.json"
                    out_file.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
                    proc = subprocess.run(
                        [str(archify_bin), "validate", "explainer", str(out_file), "--writing", "off", "--json"],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"archify validate failed for {label}: stdout={proc.stdout} stderr={proc.stderr}",
                    )

    def test_layered_reading_index_and_plan_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model, _shas = _build_rich_model_and_files(root)

            idx = mp.build_layered_reading_index(model)
            layer_ids = [item["layer"] for item in idx["layers"]]
            self.assertEqual(layer_ids, ["L0", "L1", "L2", "L3", "L4", "L5"])
            self.assertEqual(set(idx["by_layer"].keys()), {"L0", "L1", "L2", "L3", "L4", "L5"})
            self.assertIn("tree", idx["by_layer"]["L0"]["diagram_types"])
            self.assertIn("architecture", idx["by_layer"]["L2"]["diagram_types"])
            self.assertIn("erd", idx["by_layer"]["L2"]["diagram_types"])
            self.assertTrue(
                {"sequence", "lifecycle", "workflow"}.issubset(set(idx["by_layer"]["L3"]["diagram_types"]))
            )
            self.assertIn("C-MUST-1", idx["by_layer"]["L4"]["object_ids"])
            self.assertIn("ev:cmd:passed", idx["by_layer"]["L5"]["object_ids"])

            plan = {
                "project": "plan-bridge-demo",
                "change": "bridge",
                "domains": [
                    {
                        "id": "core-dom",
                        "milestone": "M1",
                        "responsibility": "Core execution",
                        "leaves": [{"id": "01.1", "goal": "Bridge plan to model", "touches": ["src/core.py"]}],
                    }
                ],
                "architecture": {
                    "modules": [
                        {
                            "id": "comp:core",
                            "label": "Core Engine",
                            "role": "Executes core work",
                            "path_prefix": "src/core.py",
                            "ports": [{"name": "Engine.execute", "symbols": ["Engine.execute"]}],
                            "leaves": ["core-dom#01.1"],
                        }
                    ]
                },
                "contracts": [
                    {
                        "id": "C-PLAN-1",
                        "kind": "MUST",
                        "title": "Check script declared",
                        "leaf": "core-dom#01.1",
                        "command": "bash scripts/check.sh",
                    }
                ],
            }
            plan_path = _write_plan(root, plan, change="bridge")
            imported = pm.import_from_plan(root, plan_path, save=False)
            vp_imp = mp.verify_projectable(imported, root=root)
            self.assertTrue(vp_imp["ok"], vp_imp["errors"])

            pv_empty = mp.project_plan_via_model(plan, base_model=pm.empty_model("plan-bridge-demo"), root=root, mode="project")
            self.assertEqual(pv_empty["mode"], "project")
            self.assertEqual(pv_empty["explainer_doc"]["diagram_type"], "explainer")
            self.assertTrue(pv_empty["architecture_spec"]["components"])

            pv_inc = mp.project_plan_via_model(plan, base_model=model, root=root, mode="change_review")
            self.assertEqual(pv_inc["mode"], "change_review")
            self.assertIsNotNone(pv_inc["diff_summary"])
            self.assertEqual(pv_inc["layered_index"]["by_layer"].keys(), {"L0", "L1", "L2", "L3", "L4", "L5"})


if __name__ == "__main__":
    unittest.main()
