#!/usr/bin/env python3
"""V5 end-to-end regression tests for persistence, cross-round evolution, and crash recovery."""

from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import discovery_engine as de  # noqa: E402
import model_fold as mf  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_text(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return _sha256_file(path)


def _snapshot_managed(root: Path) -> dict[str, str | None]:
    snap: dict[str, str | None] = {}
    for name, kind, rel_target, _item in mf._MANAGED_ARTIFACTS:
        snap[name] = mf._artifact_snapshot_digest(root / rel_target, kind)
    return snap


def _list_temp_leftovers(root: Path) -> list[str]:
    openspec_dir = root / "openspec"
    if not openspec_dir.is_dir():
        return []
    prefixes = (".model-stage-", ".model-backup-", ".model-old-", ".model-restore-")
    return sorted(
        child.name
        for child in openspec_dir.iterdir()
        if any(child.name.startswith(p) for p in prefixes)
    )


def _assert_publish_lock_free(testcase: unittest.TestCase, root: Path) -> None:
    lock_path = root / mf.PUBLISH_LOCK_REL
    if not lock_path.exists():
        return
    fd = os.open(str(lock_path), os.O_RDWR)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            testcase.fail(f"publish lock appears held/dangling at {lock_path}: {exc}")
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(fd)


def _count_behavior_tested(model: dict) -> int:
    return sum(
        1
        for ev in (model.get("evidence") or [])
        if isinstance(ev, dict)
        and ev.get("status") == "verified"
        and ev.get("verification_kind") == "behavior_tested"
    )


def _collect_model_json_text(root: Path) -> str:
    model_dir = root / mf.MODEL_DIR_REL
    parts: list[str] = []
    for path in sorted(model_dir.rglob("*.json")):
        parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _create_sample_repo(root: Path, *, include_entry_seeds: bool = True) -> dict[str, str]:
    shas = {
        "src/app.py": _write_text(
            root / "src" / "app.py",
            "from src import store\n\n"
            "def run_app(value: int = 41) -> int:\n"
            "    return store.save_value(value + 1)\n",
        ),
        "src/store.py": _write_text(
            root / "src" / "store.py",
            "def save_value(value: int) -> int:\n"
            "    return value\n",
        ),
        "src/other.py": _write_text(
            root / "src" / "other.py",
            "def helper() -> str:\n"
            "    return 'ok'\n",
        ),
        "tests/test_core.py": _write_text(
            root / "tests" / "test_core.py",
            "import unittest\n\n"
            "class CoreTest(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        self.assertEqual(42, 42)\n",
        ),
        "tests/test_secondary.py": _write_text(
            root / "tests" / "test_secondary.py",
            "import unittest\n\n"
            "class SecondaryTest(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        self.assertTrue(True)\n",
        ),
        "openspec/specs/core/spec.md": _write_text(
            root / "openspec" / "specs" / "core" / "spec.md",
            "# Capability Spec: core\n\n"
            "### Requirement: Run app [MUST]\n\n"
            "#### Scenario: Basic run\n"
            "- **WHEN** run_app is called\n"
            "- **THEN** returns 42\n",
        ),
        "openspec/topology.json": _write_text(
            root / "openspec" / "topology.json",
            json.dumps(
                {"schema_version": 1, "modules": ["src/app.py", "src/store.py", "src/other.py"]},
                indent=2,
            )
            + "\n",
        ),
    }
    if include_entry_seeds:
        shas["openspec/entry-seeds.json"] = _write_text(
            root / "openspec" / "entry-seeds.json",
            json.dumps({"entries": ["src/app.py"]}, indent=2) + "\n",
        )
    return shas


def _build_round1_plan(change: str = "chg-1") -> dict:
    return {
        "schema_version": 3,
        "change": change,
        "project": "demo-evolution",
        "why": "Bootstrap persistent model and verify cross-round evolution",
        "architecture": {
            "strict_edges": False,
            "modules": [
                {
                    "id": "comp:app",
                    "label": "App",
                    "role": "core entry",
                    "path_prefix": "src/app.py",
                    "ports": [{"name": "run", "symbols": ["run_app"]}],
                    "leaves": ["01-core#01.1"],
                },
                {
                    "id": "comp:store",
                    "label": "Store",
                    "role": "value persistence",
                    "path_prefix": "src/store.py",
                    "ports": [{"name": "save", "symbols": ["save_value"]}],
                    "leaves": ["01-core#01.1"],
                },
                {
                    "id": "comp:other",
                    "label": "Other",
                    "role": "unrelated utility",
                    "path_prefix": "src/other.py",
                    "ports": [{"name": "helper", "symbols": ["helper"]}],
                    "leaves": ["02-util#02.1"],
                },
            ],
            "edges": [
                {"from": "comp:app", "to": "comp:store", "contract": "C1"},
            ],
            "forbidden_edges": [],
            "state_ownership": [],
        },
        "domains": [
            {
                "id": "01-core",
                "title": "Core",
                "responsibility": "Execute app and persist output",
                "capability": "core",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "Provide run_app and save_value",
                        "depends_on": [],
                        "touches": ["src/app.py", "src/store.py"],
                        "weight": 1.0,
                    }
                ],
            },
            {
                "id": "02-util",
                "title": "Util",
                "responsibility": "Provide independent helper utility",
                "capability": "util",
                "leaves": [
                    {
                        "id": "02.1",
                        "goal": "Provide helper",
                        "depends_on": [],
                        "touches": ["src/other.py"],
                        "weight": 1.0,
                    }
                ],
            },
        ],
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "capability": "core",
                "domain": "01-core",
                "title": "App returns 42",
                "when": "run_app called",
                "then": "returns 42",
                "witness": "test",
                "leaf": "01-core#01.1",
                "test": "test_core",
                "command": "python3 -B -m unittest tests.test_core",
            },
            {
                "id": "C2",
                "kind": "MUST",
                "capability": "core",
                "domain": "01-core",
                "title": "Store persists value",
                "when": "save_value called",
                "then": "returns stored integer",
                "witness": "test",
                "leaf": "01-core#01.1",
                "test": "test_secondary",
                "command": "python3 -B -m unittest tests.test_secondary",
            },
            {
                "id": "C3",
                "kind": "MUST",
                "capability": "core",
                "domain": "01-core",
                "title": "Pending unexecuted contract",
                "when": "not yet verified",
                "then": "remains declared",
                "witness": "test",
                "leaf": "01-core#01.1",
                "test": "test_pending",
                "command": "python3 -B -m unittest tests.test_pending",
            },
        ],
        "adrs": [
            {
                "id": "ADR-1",
                "title": "Keep store local",
                "decision": "Store runs in-process for single-node mode",
                "assumptions": ["single process"],
                "invalidated_if": ["multi-node deployment required"],
                "leaves": ["01-core#01.1"],
            }
        ],
        "core_logic": {
            "state_machines": [
                {
                    "id": "sm-core",
                    "title": "Core lifecycle",
                    "states": ["idle", "done"],
                    "transitions": [
                        {"from_state": "idle", "event": "run", "to_state": "done"}
                    ],
                    "failure_post": [{"case": "err", "state": "idle"}],
                    "recovery_strategy": "retry idempotently",
                    "invariant_refs": ["C1"],
                    "leaves": ["01-core#01.1"],
                }
            ],
            "sequences": [],
        },
        "design_brief": {},
    }


def _assert_clean_and_valid(testcase: unittest.TestCase, root: Path) -> dict:
    testcase.assertEqual(_list_temp_leftovers(root), [])
    _assert_publish_lock_free(testcase, root)
    model = mf.load_model(root, allow_empty=False, validate=True)
    validation = mf.validate_model(model, root=root)
    testcase.assertTrue(validation["ok"], msg=f"validate_model failed: {validation}")
    proj = mf.verify_projectable(model, root=root)
    testcase.assertTrue(proj["ok"], msg=f"verify_projectable failed: {proj}")
    return model


def _write_legacy_collaboration_files(change_dir: Path, state: dict) -> dict[str, Path]:
    legacy_dir = change_dir / "openspec" / "model"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    collab_payload = {
        "schema_version": state["schema_version"],
        "change": state["change"],
        "mode": state["mode"],
        "base_revision": state["base_revision"],
        "round": state["round"],
        "selected_candidate": state.get("selected_candidate"),
        "contributions": copy.deepcopy(state.get("contributions") or []),
        "confirmations": copy.deepcopy(state.get("confirmations") or []),
        "independent_tasks": copy.deepcopy(state.get("independent_tasks") or []),
        "review_feedback": copy.deepcopy(state.get("review_feedback") or []),
        "inherited_context": copy.deepcopy(state.get("inherited_context") or {}),
        "updated_at": state.get("updated_at") or "2026-12-30T00:00:00Z",
    }
    files = {
        "collaboration": legacy_dir / "collaboration.json",
        "research": legacy_dir / "research.json",
        "alternatives": legacy_dir / "alternatives.json",
        "decisions": legacy_dir / "decisions.json",
    }
    files["collaboration"].write_text(json.dumps(collab_payload, indent=2), encoding="utf-8")
    files["research"].write_text(
        json.dumps(
            {
                "schema_version": state["schema_version"],
                "base_revision": state["base_revision"],
                "round": state["round"],
                "tasks": copy.deepcopy(state.get("research") or []),
                "updated_at": collab_payload["updated_at"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    files["alternatives"].write_text(
        json.dumps(
            {
                "schema_version": state["schema_version"],
                "base_revision": state["base_revision"],
                "selected_candidate": state.get("selected_candidate"),
                "alternatives": copy.deepcopy(state.get("alternatives") or {}),
                "updated_at": collab_payload["updated_at"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    files["decisions"].write_text(
        json.dumps(
            {
                "schema_version": state["schema_version"],
                "base_revision": state["base_revision"],
                "tradeoffs": copy.deepcopy(state.get("tradeoffs") or []),
                "updated_at": collab_payload["updated_at"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return files


_CRUD_CREATE_CMD = "pytest tests/test_crud.py -k create"
_CRUD_DELETE_CMD = "pytest tests/test_crud.py -k delete"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _create_crud_repo_and_bootstrap(
    root: Path,
    *,
    include_create: bool = True,
    change: str = "crud-boot",
) -> tuple[dict, str]:
    _write_text(
        root / "src" / "crud.py",
        "def create_item(item_id: str) -> dict:\n"
        "    return {'id': item_id}\n\n"
        "def delete_item(item_id: str) -> bool:\n"
        "    return bool(item_id)\n",
    )
    crud_test_sha = _write_text(
        root / "tests" / "test_crud.py",
        "import unittest\n\n"
        "class CrudTest(unittest.TestCase):\n"
        "    def test_create(self):\n"
        "        self.assertTrue(True)\n\n"
        "    def test_delete(self):\n"
        "        self.assertTrue(True)\n",
    )
    _write_text(
        root / "openspec" / "specs" / "crud" / "spec.md",
        "# Capability Spec: crud\n\n"
        "### Requirement: CRUD lifecycle [MUST]\n\n"
        "#### Scenario: Create and delete\n"
        "- **WHEN** create or delete is invoked\n"
        "- **THEN** each command is verified independently\n",
    )
    topo = {"schema_version": 1, "modules": ["src/crud.py"]}
    seeds = {"entries": ["src/crud.py"]}
    _write_text(root / "openspec" / "topology.json", json.dumps(topo, indent=2) + "\n")
    _write_text(root / "openspec" / "entry-seeds.json", json.dumps(seeds, indent=2) + "\n")

    plan = {
        "schema_version": 3,
        "change": change,
        "project": "crud-isolation",
        "why": "Verify same-file command receipts never cross-promote",
        "architecture": {
            "strict_edges": False,
            "modules": [
                {
                    "id": "comp:crud",
                    "label": "CRUD",
                    "role": "item lifecycle",
                    "path_prefix": "src/crud.py",
                    "ports": [{"name": "crud", "symbols": ["create_item", "delete_item"]}],
                    "leaves": ["01-crud#01.1"],
                }
            ],
            "edges": [],
            "forbidden_edges": [],
            "state_ownership": [],
        },
        "domains": [
            {
                "id": "01-crud",
                "title": "CRUD",
                "responsibility": "Create and delete items",
                "capability": "crud",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "Provide create_item and delete_item",
                        "depends_on": [],
                        "touches": ["src/crud.py"],
                        "weight": 1.0,
                    }
                ],
            }
        ],
        "contracts": [],
        "adrs": [],
        "core_logic": {
            "state_machines": [
                {
                    "id": "sm-crud",
                    "title": "CRUD item lifecycle",
                    "states": ["absent", "present"],
                    "transitions": [
                        {"from_state": "absent", "event": "create", "to_state": "present"},
                        {"from_state": "present", "event": "delete", "to_state": "absent"},
                    ],
                    "failure_post": [{"case": "err", "state": "absent"}],
                    "recovery_strategy": "retry idempotently",
                    "invariant_refs": [],
                    "leaves": ["01-crud#01.1"],
                }
            ],
            "sequences": [],
        },
        "design_brief": {},
    }
    boot_target = mf.build_bootstrap_target_model(root, plan)
    mf.publish_model(
        root,
        boot_target,
        change=f"{change}-base",
        topology_snapshot=topo,
        entry_seeds=seeds,
    )
    base_model = mf.load_model(root)
    ops: list[dict] = []
    if include_create:
        ops.extend(
            [
                {
                    "op": "add",
                    "kind": "constraint",
                    "object": {
                        "id": "C_CREATE",
                        "kind": "constraint",
                        "level": "MUST",
                        "domain": "01-crud",
                        "components": ["comp:crud"],
                        "title": "Create item succeeds",
                        "when": "create_item called",
                        "then": "create test exits 0",
                        "evidence": ["ev:cmd:create"],
                        "provenance": {
                            "source_kind": "human",
                            "contributor": "tester",
                            "origin": change,
                        },
                    },
                },
                {
                    "op": "add",
                    "kind": "evidence",
                    "object": {
                        "id": "ev:cmd:create",
                        "kind": "evidence",
                        "evidence_type": "command",
                        "command": _CRUD_CREATE_CMD,
                        "path": "tests/test_crud.py",
                        "status": "inferred",
                        "verification_kind": "command_declared",
                        "provenance": {
                            "source_kind": "plan",
                            "contributor": "tester",
                            "origin": change,
                        },
                    },
                },
            ]
        )
    ops.extend(
        [
            {
                "op": "add",
                "kind": "constraint",
                "object": {
                    "id": "C_DELETE",
                    "kind": "constraint",
                    "level": "MUST",
                    "domain": "01-crud",
                    "components": ["comp:crud"],
                    "title": "Delete item succeeds",
                    "when": "delete_item called",
                    "then": "delete test exits 0",
                    "evidence": ["ev:cmd:delete"],
                    "provenance": {
                        "source_kind": "human",
                        "contributor": "tester",
                        "origin": change,
                    },
                },
            },
            {
                "op": "add",
                "kind": "evidence",
                "object": {
                    "id": "ev:cmd:delete",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "command": _CRUD_DELETE_CMD,
                    "path": "tests/test_crud.py",
                    "status": "inferred",
                    "verification_kind": "command_declared",
                    "provenance": {
                        "source_kind": "plan",
                        "contributor": "tester",
                        "origin": change,
                    },
                },
            },
        ]
    )
    delta = {
        "schema_version": 1,
        "base_revision": mf.compute_model_revision(base_model),
        "change": change,
        "operations": ops,
    }
    pub = mf.publish_model(root, delta=delta, change=change)
    if pub["status"] != "published":
        raise AssertionError(f"unexpected bootstrap publish result: {pub}")
    return mf.load_model(root, allow_empty=False, validate=True), crud_test_sha


def _make_crud_receipt(
    command: str,
    subject_sha256: str,
    *,
    executed_at: str = "2026-12-30T08:00:00Z",
    exit_code: object = 0,
    path: str = "tests/test_crud.py",
    contract_id: str = "",
    evidence_id: str = "",
    include_command_sha256: bool = True,
) -> dict:
    rec: dict = {
        "command": command,
        "path": path,
        "exit_code": exit_code,
        "subject_sha256": subject_sha256,
        "executed_at": executed_at,
        "duration_sec": 0.02,
    }
    if include_command_sha256 and command:
        rec["command_sha256"] = _sha256_text(command)
    if contract_id:
        rec["contract_id"] = contract_id
    if evidence_id:
        rec["evidence_id"] = evidence_id
    return rec


class TestV5PersistenceAndEvolution(unittest.TestCase):
    def test_bootstrap_gating_minimal_repo_vs_controlled_bootstrap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "minimal-repo"
            root.mkdir()
            _create_sample_repo(root, include_entry_seeds=False)
            model_dir = root / mf.MODEL_DIR_REL
            self.assertFalse(model_dir.exists())

            # Pure topology.json repo must not auto-publish persistent model
            self.assertFalse(
                mf.should_publish_persistent_model(
                    root,
                    has_model_binding=False,
                    has_change_delta=False,
                    bootstrap_model=False,
                )
            )
            self.assertFalse(model_dir.exists())

            # Controlled bootstrap enables persistence
            self.assertTrue(
                mf.should_publish_persistent_model(
                    root,
                    has_model_binding=False,
                    has_change_delta=False,
                    bootstrap_model=True,
                )
            )
            plan = _build_round1_plan("boot-1")
            target = mf.build_bootstrap_target_model(root, plan)
            pub = mf.publish_model(
                root,
                target,
                change="boot-1",
                idempotency_key="boot-1:v1",
                topology_snapshot={"schema_version": 1, "modules": ["src/app.py", "src/store.py", "src/other.py"]},
            )
            self.assertEqual(pub["status"], "published")
            self.assertTrue(pub["readback_verified"])
            self.assertTrue((model_dir / "manifest.json").is_file())
            _assert_clean_and_valid(self, root)

            # Idempotent replay returns already_published without mutating artifacts
            snap_after_boot = _snapshot_managed(root)
            replay = mf.publish_model(
                root,
                target,
                change="boot-1",
                idempotency_key="boot-1:v1",
                topology_snapshot={"schema_version": 1, "modules": ["src/app.py", "src/store.py", "src/other.py"]},
            )
            self.assertEqual(replay["status"], "already_published")
            self.assertTrue(replay["idempotent_noop"])
            self.assertEqual(_snapshot_managed(root), snap_after_boot)

            # Once manifest exists, future folds default to persistent model publishing
            self.assertTrue(
                mf.should_publish_persistent_model(
                    root,
                    has_model_binding=False,
                    has_change_delta=False,
                    bootstrap_model=False,
                )
            )

    def test_six_step_cross_round_evolution_replay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            eph_dir = Path(tmp) / "external-sandbox"
            root.mkdir()
            eph_dir.mkdir()
            ext_verify = eph_dir / "verify_ext.py"
            ext_verify.write_text("raise SystemExit(0)\n", encoding="utf-8")

            shas = _create_sample_repo(root)
            plan_r1 = _build_round1_plan("chg-1")
            chg1_scratch = root / "openspec" / "changes" / "chg-1" / "scratch_check.py"
            chg1_scratch.parent.mkdir(parents=True, exist_ok=True)
            chg1_scratch.write_text("print('scratch')\n", encoding="utf-8")

            # Step 1: controlled bootstrap from an empty model baseline
            self.assertFalse(
                mf.should_publish_persistent_model(
                    root,
                    has_model_binding=False,
                    has_change_delta=False,
                    bootstrap_model=False,
                )
            )
            self.assertFalse((root / mf.MODEL_DIR_REL / "manifest.json").exists())
            self.assertTrue(
                mf.should_publish_persistent_model(
                    root,
                    has_model_binding=False,
                    has_change_delta=False,
                    bootstrap_model=True,
                )
            )
            boot_target = mf.build_bootstrap_target_model(
                root,
                plan_r1,
                unknown_scopes=[{"scope": "legacy/billing", "reason": "not modeled yet"}],
            )
            boot_pub = mf.publish_model(
                root,
                boot_target,
                change="chg-1-boot",
                entry_seeds={"entries": ["src/app.py"]},
            )
            self.assertEqual(boot_pub["status"], "published")
            self.assertTrue(boot_pub["readback_verified"])
            model_r0 = _assert_clean_and_valid(self, root)
            self.assertEqual(_count_behavior_tested(model_r0), 0)

            # Step 2: promote in-repo receipt to behavior_tested and strip ephemeral paths
            eph_marker_cmd = "/tmp/" + "osmp-ephemeral-r1" + "/harness/wo_1_verify --repo ."
            eph_marker_path = "/tmp/" + "osmp-ephemeral-r1" + "/harness/wo_1_verify"
            mixed_receipts = [
                {
                    "contract_id": "C1",
                    "command": "python3 -B -m unittest tests.test_core",
                    "path": "tests/test_core.py",
                    "exit_code": 0,
                    "subject_sha256": shas["tests/test_core.py"],
                    "executed_at": "2026-12-30T04:00:00Z",
                    "duration_sec": 0.04,
                },
                {
                    "contract_id": "C_EPH_TMP",
                    "command": eph_marker_cmd,
                    "path": eph_marker_path,
                    "exit_code": 0,
                    "executed_at": "2026-12-30T04:00:01Z",
                },
                {
                    "contract_id": "C_EPH_EXT",
                    "command": f"python3 {ext_verify}",
                    "path": str(ext_verify),
                    "exit_code": 0,
                    "executed_at": "2026-12-30T04:00:02Z",
                },
                {
                    "contract_id": "C_EPH_CHG",
                    "command": "python3 openspec/changes/chg-1/scratch_check.py",
                    "path": "openspec/changes/chg-1/scratch_check.py",
                    "exit_code": 0,
                    "executed_at": "2026-12-30T04:00:03Z",
                },
            ]
            # Direct writeback check confirms ephemeral_root filtering and skipped reasons
            wb = mf.writeback_execution_receipts(
                copy.deepcopy(model_r0),
                mixed_receipts,
                root=root,
                change_rel_dir="openspec/changes/chg-1",
                ephemeral_root=eph_dir,
            )
            self.assertIn("ev:cmd:C1", wb["updated_evidence_ids"])
            self.assertEqual(len(wb["skipped_ephemeral"]), 3)

            # Publish round 1 with mixed receipts (without external tmp dir path via publish_model)
            publish_receipts = [
                mixed_receipts[0],
                mixed_receipts[1],
                mixed_receipts[3],
                {
                    "contract_id": "C_EPH_HARNESS",
                    "command": "python3 harness/wo_04_verify",
                    "path": "harness/wo_04_verify",
                    "exit_code": 0,
                },
            ]
            delta_r1 = {
                "schema_version": 1,
                "base_revision": mf.compute_model_revision(model_r0),
                "change": "chg-1",
                "operations": [],
            }
            pub_r1 = mf.publish_model(
                root,
                delta=delta_r1,
                change="chg-1",
                execution_receipts=publish_receipts,
            )
            self.assertEqual(pub_r1["status"], "published")
            self.assertTrue(pub_r1["readback_verified"])
            model_r1 = _assert_clean_and_valid(self, root)

            ev_r1 = {str(e["id"]): e for e in model_r1["evidence"] if isinstance(e, dict)}
            self.assertEqual(ev_r1["ev:cmd:C1"]["status"], "verified")
            self.assertEqual(ev_r1["ev:cmd:C1"]["verification_kind"], "behavior_tested")
            self.assertEqual(ev_r1["ev:cmd:C2"]["verification_kind"], "command_declared")
            self.assertEqual(ev_r1["ev:cmd:C3"]["verification_kind"], "command_declared")
            self.assertNotIn("ev:cmd:C_EPH_TMP", ev_r1)
            self.assertNotIn("ev:cmd:C_EPH_CHG", ev_r1)
            self.assertNotIn("ev:cmd:C_EPH_HARNESS", ev_r1)
            raw_r1 = _collect_model_json_text(root)
            for forbidden in ("osmp-ephemeral", "harness/wo_", "openspec/changes/", str(eph_dir)):
                self.assertNotIn(forbidden, raw_r1)
            bt_count_r1 = _count_behavior_tested(model_r1)
            self.assertEqual(bt_count_r1, 1)

            # Step 3: cross-session cognitive inheritance + legacy <change>/openspec/model/ migration
            rev_r1 = mf.compute_model_revision(model_r1)
            collab_r2 = de.init_collaboration(
                model_r1,
                change="chg-2",
                mode="single_request",
                request_text="Rename store component to storage and verify C2 and C4.",
            )
            self.assertEqual(collab_r2["base_revision"], rev_r1)
            inherited = collab_r2["inherited_context"]
            self.assertEqual(inherited["baseline_state"], model_r1["manifest"]["baseline_state"])
            inherited_scopes = [
                item["scope"] if isinstance(item, dict) else str(item)
                for item in inherited["unknown_scopes"]
            ]
            self.assertIn("legacy/billing", inherited_scopes)
            guard_ids = {item["id"] for item in inherited["decisions_with_invalidation_guards"]}
            self.assertIn("ADR-1", guard_ids)
            unexec_ids = set(inherited["unexecuted_command_evidence_ids"])
            self.assertNotIn("ev:cmd:C1", unexec_ids)
            self.assertIn("ev:cmd:C2", unexec_ids)
            self.assertIn("ev:cmd:C3", unexec_ids)
            untested_must = set(inherited["untested_must_constraint_ids"])
            self.assertNotIn("C1", untested_must)
            self.assertIn("C2", untested_must)
            self.assertIn("C3", untested_must)

            chg2_dir = root / "openspec" / "changes" / "chg-2"
            legacy_files = _write_legacy_collaboration_files(chg2_dir, collab_r2)
            self.assertTrue(de.has_collaboration_state(chg2_dir))
            loaded_collab = de.load_collaboration_state(chg2_dir)
            self.assertEqual(loaded_collab["inherited_context"], inherited)
            self.assertEqual(loaded_collab["base_revision"], rev_r1)
            de.save_collaboration_state(chg2_dir, loaded_collab)
            canonical_collab = chg2_dir / "model" / "collaboration.json"
            self.assertTrue(canonical_collab.is_file())
            for legacy_path in legacy_files.values():
                self.assertFalse(legacy_path.exists())
            self.assertFalse((chg2_dir / "openspec" / "model").exists())
            self.assertFalse((chg2_dir / "openspec").exists())

            # Step 4: incremental delta (modify + rename + add contract) protects existing behavior_tested
            comp_ids = {str(c["id"]) for c in model_r1["architecture"]["components"]}
            self.assertIn("comp:app", comp_ids)
            self.assertIn("comp:store", comp_ids)
            delta_r2 = {
                "schema_version": 1,
                "base_revision": rev_r1,
                "change": "chg-2",
                "operations": [
                    {
                        "op": "modify",
                        "kind": "component",
                        "id": "comp:app",
                        "patch": {"role": "primary entry orchestrator"},
                    },
                    {
                        "op": "rename",
                        "kind": "component",
                        "id": "comp:store",
                        "new_id": "comp:storage",
                        "update_refs": True,
                    },
                    {
                        "op": "add",
                        "kind": "constraint",
                        "object": {
                            "id": "C4",
                            "kind": "constraint",
                            "level": "MUST",
                            "domain": "01-core",
                            "title": "Storage secondary test passes",
                            "when": "storage called",
                            "then": "secondary test exits 0",
                            "evidence": ["ev:cmd:C4"],
                            "provenance": {
                                "source_kind": "human",
                                "contributor": "tester",
                                "origin": "chg-2",
                            },
                        },
                    },
                    {
                        "op": "add",
                        "kind": "evidence",
                        "object": {
                            "id": "ev:cmd:C4",
                            "kind": "evidence",
                            "evidence_type": "command",
                            "command": "python3 -B -m unittest tests.test_secondary",
                            "path": "tests/test_secondary.py",
                            "status": "inferred",
                            "verification_kind": "command_declared",
                            "provenance": {
                                "source_kind": "plan",
                                "contributor": "tester",
                                "origin": "chg-2",
                            },
                        },
                    },
                ],
            }
            receipts_r2 = [
                {
                    "contract_id": "C2",
                    "command": "python3 -B -m unittest tests.test_secondary",
                    "path": "tests/test_secondary.py",
                    "exit_code": 0,
                    "subject_sha256": shas["tests/test_secondary.py"],
                    "executed_at": "2026-12-30T05:00:00Z",
                    "duration_sec": 0.03,
                },
                {
                    "contract_id": "C4",
                    "command": "python3 -B -m unittest tests.test_secondary",
                    "path": "tests/test_secondary.py",
                    "exit_code": 0,
                    "subject_sha256": shas["tests/test_secondary.py"],
                    "executed_at": "2026-12-30T05:00:01Z",
                    "duration_sec": 0.03,
                },
            ]
            pub_r2 = mf.publish_model(
                root,
                delta=delta_r2,
                change="chg-2",
                execution_receipts=receipts_r2,
            )
            self.assertEqual(pub_r2["status"], "published")
            self.assertTrue(pub_r2["readback_verified"])
            model_r2 = _assert_clean_and_valid(self, root)

            comps_r2 = {str(c["id"]): c for c in model_r2["architecture"]["components"]}
            self.assertEqual(comps_r2["comp:app"]["role"], "primary entry orchestrator")
            self.assertNotIn("comp:store", comps_r2)
            self.assertIn("comp:storage", comps_r2)
            self.assertTrue(
                any(
                    e.get("from") == "comp:app" and e.get("to") == "comp:storage"
                    for e in model_r2["architecture"]["edges"]
                )
            )
            ev_r2 = {str(e["id"]): e for e in model_r2["evidence"] if isinstance(e, dict)}
            # Existing behavior_tested evidence on C1 is preserved without downgrade
            self.assertEqual(ev_r2["ev:cmd:C1"]["status"], "verified")
            self.assertEqual(ev_r2["ev:cmd:C1"]["verification_kind"], "behavior_tested")
            self.assertEqual(ev_r2["ev:cmd:C2"]["verification_kind"], "behavior_tested")
            self.assertEqual(ev_r2["ev:cmd:C4"]["verification_kind"], "behavior_tested")
            bt_count_r2 = _count_behavior_tested(model_r2)
            self.assertGreater(bt_count_r2, bt_count_r1)
            self.assertEqual(bt_count_r2, 3)

            # Step 5: drift detection classifies unrelated edits as background and modeled edits as blocking
            drift_clean = mf.detect_drift(model_r2, root, impact_object_ids={"comp:app"})
            self.assertFalse(drift_clean["has_drift"], msg=f"unexpected baseline drift: {drift_clean}")

            _write_text(root / "src" / "other.py", "def helper() -> str:\n    return 'changed'\n")
            drift_bg = mf.detect_drift(model_r2, root, impact_object_ids={"comp:app"})
            self.assertTrue(drift_bg["has_drift"])
            self.assertTrue(drift_bg["has_background_drift"])
            self.assertFalse(drift_bg["has_blocking_drift"])
            self.assertTrue(
                any("src/other.py" in str(f.get("path") or "") for f in drift_bg["background_findings"])
            )

            _write_text(
                root / "src" / "app.py",
                "from src import store\n\n"
                "def run_app_v2(value: int, extra: int = 0) -> int:\n"
                "    return store.save_value(value + extra)\n",
            )
            drift_blk = mf.detect_drift(model_r2, root, impact_object_ids={"comp:app"})
            self.assertTrue(drift_blk["has_drift"])
            self.assertTrue(drift_blk["has_blocking_drift"])
            self.assertTrue(
                any(
                    f.get("object_id") in ("comp:app", "ev:comp:app", "ev:file:src/app.py")
                    or "src/app.py" in str(f.get("path") or "")
                    for f in drift_blk["blocking_findings"]
                ),
                msg=f"expected blocking finding for comp:app, got {drift_blk['blocking_findings']}",
            )

            # Step 6: exploration-only session reaches EXPLORATION_COMPLETE without mutating baseline model
            snap_before_explore = _snapshot_managed(root)
            explore_state = de.init_collaboration(
                model_r2,
                change="chg-3",
                mode="exploration_only",
                request_text="How does comp:app delegate to comp:storage?",
            )
            initial_eval = de.evaluate_change_readiness(model_r2, explore_state)
            self.assertFalse(initial_eval["ready_to_compile"])
            self.assertEqual(initial_eval["state"], "EXPLORATION_REQUIRED")

            task = de.register_research(
                explore_state,
                topic="app-storage-flow",
                question="Trace call chain from comp:app to comp:storage",
                target_ids=["comp:app", "comp:storage"],
            )
            de.collect_research(
                explore_state,
                task["research_id"],
                findings=["comp:app invokes save_value in src/store.py"],
                conclusion="Single synchronous local call edge exists.",
                evidence_refs=["ev:cmd:C1"],
            )
            de.merge_research(
                explore_state,
                task["research_id"],
                resolution="integrate",
                note="Grounded in persistent model and source inspection.",
            )
            final_eval = de.evaluate_change_readiness(model_r2, explore_state)
            self.assertEqual(final_eval["state"], "EXPLORATION_COMPLETE")
            self.assertFalse(final_eval["ready_to_compile"])
            self.assertTrue(
                any(a.get("action") == "deliver_exploration_report" for a in final_eval["next_actions"])
            )
            self.assertEqual(_snapshot_managed(root), snap_before_explore)

    def test_six_stage_fault_injection_and_idempotent_recovery(self) -> None:
        expected_stages = ("stage", "validate", "render", "backup", "swap_midway", "readback")
        self.assertEqual(set(expected_stages), set(mf._FAULT_STAGES))

        with tempfile.TemporaryDirectory() as tmp:
            for stage in expected_stages:
                with self.subTest(stage=stage):
                    root = Path(tmp) / f"fault-{stage}"
                    root.mkdir()
                    shas = _create_sample_repo(root)
                    plan = _build_round1_plan(f"base-{stage}")
                    base_target = mf.build_bootstrap_target_model(root, plan)
                    base_pub = mf.publish_model(
                        root,
                        base_target,
                        change=f"base-{stage}",
                        topology_snapshot={"schema_version": 1, "v": 1},
                        entry_seeds={"entries": ["src/app.py"], "v": 1},
                    )
                    self.assertTrue(base_pub["readback_verified"])
                    baseline_snap = _snapshot_managed(root)

                    next_target = copy.deepcopy(mf.load_model(root))
                    next_target["concepts"].append(
                        {
                            "id": f"concept:{stage}",
                            "kind": "concept",
                            "title": f"Evolution after {stage}",
                            "provenance": {
                                "source_kind": "human",
                                "contributor": "tester",
                                "origin": "fault-test",
                            },
                        }
                    )
                    receipts = [
                        {
                            "contract_id": "C1",
                            "command": "python3 -B -m unittest tests.test_core",
                            "path": "tests/test_core.py",
                            "exit_code": 0,
                            "subject_sha256": shas["tests/test_core.py"],
                            "executed_at": "2026-12-30T06:00:00Z",
                            "duration_sec": 0.02,
                        }
                    ]
                    specs_v2 = {
                        "core": "# Capability Spec: core\n\n### Requirement: Run app [MUST]\n\n"
                        "#### Scenario: Updated\n- **WHEN** v2\n- **THEN** returns 42\n"
                    }

                    with self.assertRaises(mf.PublishError):
                        mf.publish_model(
                            root,
                            next_target,
                            change=f"chg-{stage}",
                            specs_updates=specs_v2,
                            topology_snapshot={"schema_version": 1, "v": 2, "stage": stage},
                            entry_seeds={"entries": ["src/app.py"], "v": 2},
                            execution_receipts=receipts,
                            fail_at_stage=stage,
                            simulate_crash=True,
                        )

                    state = mf.inspect_publish_state(root)
                    if stage == "swap_midway":
                        self.assertTrue(state["needs_recovery"])
                        self.assertEqual(state["state"], "SWAPPING")
                        with self.assertRaises(mf.PublishConflictError):
                            mf.publish_model(root, next_target, change=f"blocked-{stage}")
                        rec = mf.recover_publish(root)
                        self.assertEqual(rec["status"], "rolled_back")
                        self.assertTrue(rec["recovered"])
                        rec_again = mf.recover_publish(root)
                        self.assertEqual(rec_again["status"], "already_rolled_back")
                        self.assertFalse(rec_again["recovered"])
                    elif stage == "readback":
                        self.assertFalse(state["needs_recovery"])
                        self.assertEqual(state["state"], "ROLLED_BACK")
                        rec = mf.recover_publish(root)
                        self.assertEqual(rec["status"], "already_rolled_back")
                        self.assertFalse(rec["recovered"])
                    else:
                        self.assertFalse(state["needs_recovery"])
                        self.assertEqual(state["state"], "ABORTED")
                        rec = mf.recover_publish(root)
                        self.assertEqual(rec["status"], "already_aborted")
                        self.assertFalse(rec["recovered"])

                    self.assertEqual(_snapshot_managed(root), baseline_snap)
                    _assert_clean_and_valid(self, root)

                    retry = mf.publish_model(
                        root,
                        next_target,
                        change=f"chg-{stage}",
                        specs_updates=specs_v2,
                        topology_snapshot={"schema_version": 1, "v": 2, "stage": stage},
                        entry_seeds={"entries": ["src/app.py"], "v": 2},
                        execution_receipts=receipts,
                    )
                    self.assertEqual(retry["status"], "published")
                    self.assertTrue(retry["readback_verified"])
                    reloaded = _assert_clean_and_valid(self, root)
                    ev_map = {str(e["id"]): e for e in reloaded["evidence"]}
                    self.assertEqual(ev_map["ev:cmd:C1"]["verification_kind"], "behavior_tested")

    def test_all_six_nonterminal_journal_states_require_and_pass_recovery(self) -> None:
        nonterminal_states = (
            "STAGED",
            "VALIDATED",
            "RENDER_VERIFIED",
            "BACKUP_READY",
            "SWAPPING",
            "READBACK_VERIFIED",
        )
        with tempfile.TemporaryDirectory() as tmp:
            for jstate in nonterminal_states:
                with self.subTest(journal_state=jstate):
                    root = Path(tmp) / f"crash-{jstate.lower()}"
                    root.mkdir()
                    _create_sample_repo(root)
                    base_target = mf.build_bootstrap_target_model(root, _build_round1_plan(f"base-{jstate}"))
                    mf.publish_model(
                        root,
                        base_target,
                        change=f"base-{jstate}",
                        topology_snapshot={"schema_version": 1, "v": 1},
                        entry_seeds={"entries": ["src/app.py"], "v": 1},
                    )
                    baseline_model = mf.load_model(root)
                    baseline_rev = mf.compute_model_revision(baseline_model)
                    baseline_snap = _snapshot_managed(root)

                    publish_id = f"sim-{jstate.lower()}"
                    stage_dir = root / "openspec" / f".model-stage-{publish_id}"
                    backup_dir = root / "openspec" / f".model-backup-{publish_id}"
                    stage_dir.mkdir(parents=True, exist_ok=True)
                    (stage_dir / "marker.tmp").write_text("orphan", encoding="utf-8")

                    previous_presence: dict[str, bool] = {}
                    if jstate in ("BACKUP_READY", "SWAPPING", "READBACK_VERIFIED"):
                        backup_dir.mkdir(parents=True, exist_ok=True)
                        for name, kind, rel_target, item_name in mf._MANAGED_ARTIFACTS:
                            src = root / rel_target
                            present = src.exists()
                            previous_presence[name] = present
                            if present:
                                mf._copy_artifact(src, backup_dir / item_name, kind, root_bound=root)
                        # Simulate partial live mutation before abrupt termination
                        (root / mf.TOPOLOGY_REL).write_text(
                            json.dumps({"schema_version": 1, "corrupted_mid_swap": True}) + "\n",
                            encoding="utf-8",
                        )

                    journal_path = root / mf.PUBLISH_JOURNAL_REL
                    journal_payload = {
                        "schema_version": 1,
                        "publish_id": publish_id,
                        "change": f"interrupted-{jstate}",
                        "idempotency_key": f"k-{jstate}",
                        "expected_base_revision": baseline_rev,
                        "target_revision": "deadbeef" * 8,
                        "stage_dir": stage_dir.relative_to(root).as_posix(),
                        "backup_dir": backup_dir.relative_to(root).as_posix() if backup_dir.exists() else "",
                        "previous_presence": previous_presence,
                        "staged_artifacts": ["model", "topology"],
                        "artifacts_updated": ["topology"],
                        "state": jstate,
                        "stage_history": [{"state": jstate, "at": "2026-12-30T07:00:00Z"}],
                    }
                    journal_path.write_text(json.dumps(journal_payload, indent=2), encoding="utf-8")

                    inspected = mf.inspect_publish_state(root)
                    self.assertTrue(inspected["needs_recovery"])
                    self.assertEqual(inspected["state"], jstate)

                    if jstate == "SWAPPING":
                        proc = subprocess.run(
                            [
                                sys.executable,
                                "-B",
                                str(SCRIPTS_DIR / "osmp.py"),
                                "model",
                                "recover",
                                "--root",
                                str(root),
                                "--json",
                            ],
                            capture_output=True,
                            text=True,
                            timeout=10,
                        )
                        self.assertEqual(proc.returncode, 0, msg=f"CLI recover failed: {proc.stdout}\n{proc.stderr}")
                        rec = json.loads(proc.stdout)
                        self.assertTrue(rec["ok"])
                    else:
                        rec = mf.recover_publish(root)
                    self.assertEqual(rec["status"], "rolled_back")
                    self.assertTrue(rec["recovered"])
                    self.assertEqual(rec["restored_revision"], baseline_rev)

                    # Recovery must be idempotent
                    rec_again = mf.recover_publish(root)
                    self.assertEqual(rec_again["status"], "already_rolled_back")
                    self.assertFalse(rec_again["recovered"])
                    self.assertFalse(mf.inspect_publish_state(root)["needs_recovery"])
                    self.assertEqual(_snapshot_managed(root), baseline_snap)
                    _assert_clean_and_valid(self, root)

    def test_first_boot_swap_crash_rolls_back_to_absence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "empty-boot-crash"
            root.mkdir()
            _create_sample_repo(root, include_entry_seeds=False)
            (root / mf.TOPOLOGY_REL).unlink()
            boot_snap = _snapshot_managed(root)
            target = mf.build_bootstrap_target_model(root, _build_round1_plan("first-boot"))

            with self.assertRaises(mf.PublishInterruptedError):
                mf.publish_model(
                    root,
                    target,
                    change="first-boot",
                    topology_snapshot={"schema_version": 1},
                    entry_seeds={"entries": ["src/app.py"]},
                    fail_at_stage="swap_midway",
                    simulate_crash=True,
                )

            self.assertTrue(mf.inspect_publish_state(root)["needs_recovery"])
            rec = mf.recover_publish(root)
            self.assertEqual(rec["status"], "rolled_back")
            self.assertTrue(rec["recovered"])
            self.assertEqual(_snapshot_managed(root), boot_snap)
            self.assertEqual(_list_temp_leftovers(root), [])
            _assert_publish_lock_free(self, root)
            self.assertFalse(mf.inspect_publish_state(root)["needs_recovery"])

    def test_same_file_distinct_commands_never_cross_promote(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "crud-same-file"
            root.mkdir()
            base_model, crud_sha = _create_crud_repo_and_bootstrap(
                root,
                include_create=True,
                change="crud-same-file",
            )
            create_sha = _sha256_text(_CRUD_CREATE_CMD)

            # Non-strict int exit codes must be rejected without promoting either command
            for bad_exit in (True, "0"):
                wb_bad = mf.writeback_execution_receipts(
                    copy.deepcopy(base_model),
                    [_make_crud_receipt(_CRUD_CREATE_CMD, crud_sha, exit_code=bad_exit)],
                    root=root,
                )
                self.assertEqual(wb_bad["updated_evidence_ids"], [])
                self.assertEqual(wb_bad["created_evidence_ids"], [])
                self.assertEqual(wb_bad["skipped_ephemeral"][0]["reason"], "invalid_exit_code")
                bad_evs = {str(e["id"]): e for e in wb_bad["model"]["evidence"]}
                self.assertEqual(bad_evs["ev:cmd:create"]["status"], "inferred")
                self.assertEqual(bad_evs["ev:cmd:create"]["verification_kind"], "command_declared")
                self.assertEqual(bad_evs["ev:cmd:delete"]["status"], "inferred")
                self.assertEqual(bad_evs["ev:cmd:delete"]["verification_kind"], "command_declared")

            create_receipt = _make_crud_receipt(_CRUD_CREATE_CMD, crud_sha)
            # Direct writeback promotes only ev:cmd:create
            wb = mf.writeback_execution_receipts(
                copy.deepcopy(base_model),
                [create_receipt],
                root=root,
            )
            self.assertEqual(wb["updated_evidence_ids"], ["ev:cmd:create"])
            self.assertEqual(wb["created_evidence_ids"], [])
            self.assertEqual(wb["skipped_ephemeral"], [])
            wb_evs = {str(e["id"]): e for e in wb["model"]["evidence"]}
            self.assertEqual(wb_evs["ev:cmd:create"]["status"], "verified")
            self.assertEqual(wb_evs["ev:cmd:create"]["verification_kind"], "behavior_tested")
            self.assertIs(type(wb_evs["ev:cmd:create"]["execution_receipt"]["exit_code"]), int)
            self.assertEqual(wb_evs["ev:cmd:create"]["execution_receipt"]["exit_code"], 0)
            self.assertEqual(wb_evs["ev:cmd:create"]["execution_receipt"]["command_sha256"], create_sha)
            self.assertEqual(wb_evs["ev:cmd:create"]["execution_receipt"]["subject_sha256"], crud_sha)
            self.assertEqual(wb_evs["ev:cmd:delete"]["status"], "inferred")
            self.assertEqual(wb_evs["ev:cmd:delete"]["verification_kind"], "command_declared")
            self.assertNotIn("execution_receipt", wb_evs["ev:cmd:delete"])

            # Folded publish_model matches direct writeback and persists exact boundary
            delta = {
                "schema_version": 1,
                "base_revision": mf.compute_model_revision(base_model),
                "change": "crud-exec-create",
                "operations": [],
            }
            pub = mf.publish_model(
                root,
                delta=delta,
                change="crud-exec-create",
                execution_receipts=[create_receipt],
            )
            self.assertEqual(pub["status"], "published")
            self.assertTrue(pub["readback_verified"])
            model = _assert_clean_and_valid(self, root)
            evs = {str(e["id"]): e for e in model["evidence"]}
            self.assertEqual(evs["ev:cmd:create"]["status"], "verified")
            self.assertEqual(evs["ev:cmd:create"]["verification_kind"], "behavior_tested")
            self.assertEqual(evs["ev:cmd:create"]["execution_receipt"]["command_sha256"], create_sha)
            self.assertEqual(evs["ev:cmd:create"]["execution_receipt"]["subject_sha256"], crud_sha)
            self.assertIs(type(evs["ev:cmd:create"]["execution_receipt"]["exit_code"]), int)
            self.assertEqual(evs["ev:cmd:delete"]["status"], "inferred")
            self.assertEqual(evs["ev:cmd:delete"]["verification_kind"], "command_declared")
            self.assertNotIn("execution_receipt", evs["ev:cmd:delete"])
            self.assertEqual(_count_behavior_tested(model), 1)
            self.assertEqual(model["manifest"]["quality_metrics"]["behavior_test_coverage"], 0.5)

    def test_delete_only_model_rejects_mismatched_create_and_path_only_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "crud-delete-only"
            root.mkdir()
            base_model, crud_sha = _create_crud_repo_and_bootstrap(
                root,
                include_create=False,
                change="crud-delete-only",
            )
            create_sha = _sha256_text(_CRUD_CREATE_CMD)

            # (a) Unbound create receipt must never mutate ev:cmd:delete
            unbound_create = _make_crud_receipt(_CRUD_CREATE_CMD, crud_sha)
            wb_unbound = mf.writeback_execution_receipts(
                copy.deepcopy(base_model),
                [unbound_create],
                root=root,
            )
            self.assertEqual(wb_unbound["updated_evidence_ids"], [])
            unbound_evs = {str(e["id"]): e for e in wb_unbound["model"]["evidence"]}
            self.assertEqual(unbound_evs["ev:cmd:delete"]["status"], "inferred")
            self.assertEqual(unbound_evs["ev:cmd:delete"]["verification_kind"], "command_declared")
            self.assertNotIn("execution_receipt", unbound_evs["ev:cmd:delete"])
            for created_id in wb_unbound["created_evidence_ids"]:
                self.assertNotEqual(created_id, "ev:cmd:delete")
                self.assertEqual(unbound_evs[created_id]["command"], _CRUD_CREATE_CMD)
            unbound_constraints = {str(c["id"]): c for c in wb_unbound["model"]["constraints"]}
            self.assertEqual(unbound_constraints["C_DELETE"]["evidence"], ["ev:cmd:delete"])

            # (b)-(e) Bound create, digest-only create, and path-only empty-command receipts
            # must all be skipped with command_mismatch and leave ev:cmd:delete untouched
            mismatched_cases = {
                "contract_id_create": _make_crud_receipt(
                    _CRUD_CREATE_CMD,
                    crud_sha,
                    contract_id="C_DELETE",
                ),
                "evidence_id_create": _make_crud_receipt(
                    _CRUD_CREATE_CMD,
                    crud_sha,
                    evidence_id="ev:cmd:delete",
                ),
                "digest_only_contract_id": {
                    "command": "",
                    "command_sha256": create_sha,
                    "path": "tests/test_crud.py",
                    "contract_id": "C_DELETE",
                    "exit_code": 0,
                    "subject_sha256": crud_sha,
                    "executed_at": "2026-12-30T08:01:00Z",
                },
                "digest_only_evidence_id": {
                    "command": "",
                    "command_sha256": create_sha,
                    "path": "tests/test_crud.py",
                    "evidence_id": "ev:cmd:delete",
                    "exit_code": 0,
                    "subject_sha256": crud_sha,
                    "executed_at": "2026-12-30T08:02:00Z",
                },
                "path_only_empty_command": {
                    "command": "",
                    "path": "tests/test_crud.py",
                    "exit_code": 0,
                    "subject_sha256": crud_sha,
                    "executed_at": "2026-12-30T08:03:00Z",
                },
            }
            for case_name, receipt in mismatched_cases.items():
                with self.subTest(case=case_name):
                    wb = mf.writeback_execution_receipts(
                        copy.deepcopy(base_model),
                        [receipt],
                        root=root,
                    )
                    self.assertEqual(wb["updated_evidence_ids"], [])
                    self.assertEqual(wb["created_evidence_ids"], [])
                    self.assertEqual(len(wb["skipped_ephemeral"]), 1)
                    self.assertEqual(wb["skipped_ephemeral"][0]["reason"], "command_mismatch")
                    evs = {str(e["id"]): e for e in wb["model"]["evidence"]}
                    self.assertEqual(evs["ev:cmd:delete"]["status"], "inferred")
                    self.assertEqual(evs["ev:cmd:delete"]["verification_kind"], "command_declared")
                    self.assertNotIn("execution_receipt", evs["ev:cmd:delete"])

            # Folding all mismatched cases via publish_model leaves ev:cmd:delete unverified on disk
            delta = {
                "schema_version": 1,
                "base_revision": mf.compute_model_revision(base_model),
                "change": "crud-mismatched-fold",
                "operations": [],
            }
            pub = mf.publish_model(
                root,
                delta=delta,
                change="crud-mismatched-fold",
                execution_receipts=list(mismatched_cases.values()),
            )
            self.assertEqual(pub["status"], "published")
            reloaded = _assert_clean_and_valid(self, root)
            reloaded_evs = {str(e["id"]): e for e in reloaded["evidence"]}
            self.assertEqual(reloaded_evs["ev:cmd:delete"]["status"], "inferred")
            self.assertEqual(reloaded_evs["ev:cmd:delete"]["verification_kind"], "command_declared")
            self.assertNotIn("execution_receipt", reloaded_evs["ev:cmd:delete"])
            self.assertEqual(_count_behavior_tested(reloaded), 0)
            self.assertEqual(reloaded["manifest"]["quality_metrics"]["behavior_test_coverage"], 0.0)

    def test_same_file_commands_replay_recovery_and_cross_session_inheritance_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "crud-evolution"
            root.mkdir()
            base_model, crud_sha = _create_crud_repo_and_bootstrap(
                root,
                include_create=True,
                change="crud-r1-boot",
            )
            create_receipt = _make_crud_receipt(_CRUD_CREATE_CMD, crud_sha)
            delete_receipt = _make_crud_receipt(
                _CRUD_DELETE_CMD,
                crud_sha,
                executed_at="2026-12-30T09:00:00Z",
            )

            # Round 1: execute only create
            delta_r1 = {
                "schema_version": 1,
                "base_revision": mf.compute_model_revision(base_model),
                "change": "chg-crud-r1",
                "operations": [],
            }
            pub_r1 = mf.publish_model(
                root,
                delta=delta_r1,
                change="chg-crud-r1",
                idempotency_key="chg-crud-r1:v1",
                execution_receipts=[create_receipt],
            )
            self.assertEqual(pub_r1["status"], "published")
            model_r1 = _assert_clean_and_valid(self, root)
            snap_r1 = _snapshot_managed(root)

            # Idempotent replay keeps create=behavior_tested and delete=command_declared
            replay_r1 = mf.publish_model(
                root,
                delta=delta_r1,
                change="chg-crud-r1",
                idempotency_key="chg-crud-r1:v1",
                execution_receipts=[create_receipt],
            )
            self.assertEqual(replay_r1["status"], "already_published")
            self.assertTrue(replay_r1["idempotent_noop"])
            self.assertEqual(_snapshot_managed(root), snap_r1)

            # Second evolution replay mixing valid create, mismatched delete-bound create, and path-only receipt
            delta_replay = {
                "schema_version": 1,
                "base_revision": mf.compute_model_revision(model_r1),
                "change": "chg-crud-replay",
                "operations": [
                    {
                        "op": "add",
                        "kind": "concept",
                        "object": {
                            "id": "concept:crud-replay-note",
                            "kind": "concept",
                            "title": "Replay note",
                            "provenance": {
                                "source_kind": "human",
                                "contributor": "tester",
                                "origin": "chg-crud-replay",
                            },
                        },
                    }
                ],
            }
            pub_replay = mf.publish_model(
                root,
                delta=delta_replay,
                change="chg-crud-replay",
                execution_receipts=[
                    create_receipt,
                    _make_crud_receipt(_CRUD_CREATE_CMD, crud_sha, contract_id="C_DELETE"),
                    {
                        "command": "",
                        "path": "tests/test_crud.py",
                        "exit_code": 0,
                        "subject_sha256": crud_sha,
                        "executed_at": "2026-12-30T08:30:00Z",
                    },
                ],
            )
            self.assertEqual(pub_replay["status"], "published")
            model_replay = _assert_clean_and_valid(self, root)
            snap_replay = _snapshot_managed(root)
            evs_replay = {str(e["id"]): e for e in model_replay["evidence"]}
            self.assertEqual(evs_replay["ev:cmd:create"]["status"], "verified")
            self.assertEqual(evs_replay["ev:cmd:create"]["verification_kind"], "behavior_tested")
            self.assertEqual(evs_replay["ev:cmd:delete"]["status"], "inferred")
            self.assertEqual(evs_replay["ev:cmd:delete"]["verification_kind"], "command_declared")
            self.assertNotIn("execution_receipt", evs_replay["ev:cmd:delete"])

            # Six-stage fault injection attempting to publish delete receipt:
            # recovery must preserve create=behavior_tested and delete=command_declared
            expected_stages = ("stage", "validate", "render", "backup", "swap_midway", "readback")
            self.assertEqual(set(expected_stages), set(mf._FAULT_STAGES))
            for stage in expected_stages:
                with self.subTest(stage=stage):
                    delta_fail = {
                        "schema_version": 1,
                        "base_revision": mf.compute_model_revision(model_replay),
                        "change": f"chg-crud-del-{stage}",
                        "operations": [],
                    }
                    with self.assertRaises(mf.PublishError):
                        mf.publish_model(
                            root,
                            delta=delta_fail,
                            change=f"chg-crud-del-{stage}",
                            execution_receipts=[delete_receipt],
                            fail_at_stage=stage,
                            simulate_crash=True,
                        )
                    state = mf.inspect_publish_state(root)
                    if stage == "swap_midway":
                        self.assertTrue(state["needs_recovery"])
                        self.assertEqual(state["state"], "SWAPPING")
                        rec = mf.recover_publish(root)
                        self.assertEqual(rec["status"], "rolled_back")
                        self.assertTrue(rec["recovered"])
                        rec_again = mf.recover_publish(root)
                        self.assertEqual(rec_again["status"], "already_rolled_back")
                        self.assertFalse(rec_again["recovered"])
                    elif stage == "readback":
                        self.assertFalse(state["needs_recovery"])
                        self.assertEqual(state["state"], "ROLLED_BACK")
                        rec = mf.recover_publish(root)
                        self.assertEqual(rec["status"], "already_rolled_back")
                        self.assertFalse(rec["recovered"])
                    else:
                        self.assertFalse(state["needs_recovery"])
                        self.assertEqual(state["state"], "ABORTED")
                        rec = mf.recover_publish(root)
                        self.assertEqual(rec["status"], "already_aborted")
                        self.assertFalse(rec["recovered"])

                    self.assertEqual(_snapshot_managed(root), snap_replay)
                    recovered = _assert_clean_and_valid(self, root)
                    rec_evs = {str(e["id"]): e for e in recovered["evidence"]}
                    self.assertEqual(rec_evs["ev:cmd:create"]["status"], "verified")
                    self.assertEqual(rec_evs["ev:cmd:create"]["verification_kind"], "behavior_tested")
                    self.assertEqual(rec_evs["ev:cmd:delete"]["status"], "inferred")
                    self.assertEqual(rec_evs["ev:cmd:delete"]["verification_kind"], "command_declared")
                    self.assertNotIn("execution_receipt", rec_evs["ev:cmd:delete"])

            # Round 2 cross-session inheritance surfaces delete's unverified gap cleanly
            model_post_recovery = _assert_clean_and_valid(self, root)
            rev_post_recovery = mf.compute_model_revision(model_post_recovery)
            collab_r2 = de.init_collaboration(
                model_post_recovery,
                change="chg-crud-r2",
                mode="single_request",
                request_text="Complete delete verification for comp:crud on tests/test_crud.py",
            )
            self.assertEqual(collab_r2["base_revision"], rev_post_recovery)
            inherited = collab_r2["inherited_context"]
            self.assertEqual(inherited["unexecuted_command_evidence_ids"], ["ev:cmd:delete"])
            self.assertEqual(inherited["untested_must_constraint_ids"], ["C_DELETE"])
            self.assertNotIn("ev:cmd:create", inherited["unexecuted_command_evidence_ids"])
            self.assertNotIn("C_CREATE", inherited["untested_must_constraint_ids"])
            constraints_map = {str(c["id"]): c for c in model_post_recovery["constraints"]}
            self.assertEqual(constraints_map["C_DELETE"]["components"], ["comp:crud"])
            self.assertEqual(constraints_map["C_DELETE"]["evidence"], ["ev:cmd:delete"])

            chg2_dir = root / "openspec" / "changes" / "chg-crud-r2"
            de.save_collaboration_state(chg2_dir, collab_r2)
            reloaded_collab = de.load_collaboration_state(chg2_dir)
            self.assertEqual(reloaded_collab["inherited_context"], inherited)


if __name__ == "__main__":
    unittest.main()
