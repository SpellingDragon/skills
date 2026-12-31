#!/usr/bin/env python3
"""V5 regression tests for discovery state convergence, scoping, and candidate isolation."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import discovery_engine as de  # noqa: E402
import model_delta as md  # noqa: E402
import project_model as pm  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_and_hash(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return _sha256_bytes(path.read_bytes())


def _build_fixture_repo(root: Path) -> tuple[dict, str, dict[str, Path]]:
    """Create a minimal multi-component repo with caller -> core edge and unrelated other."""
    src_core = root / "src" / "core.py"
    src_caller = root / "src" / "caller.py"
    src_other = root / "src" / "other.py"
    core_sha = _write_and_hash(src_core, "def run():\n    return 1\n")
    caller_sha = _write_and_hash(src_caller, "from src import core\n\ndef invoke():\n    return core.run()\n")
    other_sha = _write_and_hash(src_other, "def helper():\n    return 3\n")

    base = pm.empty_model("demo-v5")
    base["manifest"]["baseline_state"] = "partial"
    base["manifest"]["unknown_scopes"] = [{"scope": "legacy/auth", "reason": "unmodeled"}]
    base["architecture"]["components"].extend([
        {
            "id": "comp:core",
            "kind": "component",
            "label": "Core",
            "role": "Core execution loop",
            "path_prefix": "src/core.py",
            "source_files": ["src/core.py"],
            "evidence": ["ev:core"],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "comp:caller",
            "kind": "component",
            "label": "Caller",
            "role": "Calls core execution loop",
            "path_prefix": "src/caller.py",
            "source_files": ["src/caller.py"],
            "evidence": ["ev:caller"],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "comp:other",
            "kind": "component",
            "label": "Other",
            "role": "Independent helper utility",
            "path_prefix": "src/other.py",
            "source_files": ["src/other.py"],
            "evidence": ["ev:other"],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
    ])
    base["architecture"]["edges"].append({
        "from": "comp:caller",
        "to": "comp:core",
        "kind": "calls",
        "label": "caller depends on core",
    })
    base["evidence"].extend([
        {
            "id": "ev:core",
            "kind": "evidence",
            "evidence_type": "file",
            "path": "src/core.py",
            "content_sha256": core_sha,
            "status": "verified",
            "verification_kind": "file_exists",
            "provenance": {"source_kind": "code", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ev:caller",
            "kind": "evidence",
            "evidence_type": "file",
            "path": "src/caller.py",
            "content_sha256": caller_sha,
            "status": "verified",
            "verification_kind": "file_exists",
            "provenance": {"source_kind": "code", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ev:other",
            "kind": "evidence",
            "evidence_type": "file",
            "path": "src/other.py",
            "content_sha256": other_sha,
            "status": "verified",
            "verification_kind": "file_exists",
            "provenance": {"source_kind": "code", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ev:cmd-declared",
            "kind": "evidence",
            "evidence_type": "command",
            "command": "python3 -B -m unittest tests.nonexistent",
            "status": "inferred",
            "verification_kind": "command_declared",
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ev:test-unverified",
            "kind": "evidence",
            "evidence_type": "test",
            "command": "python3 -B -m unittest tests.pending",
            "status": "inferred",
            "verification_kind": "command_declared",
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ev:cmd-verified",
            "kind": "evidence",
            "evidence_type": "command",
            "command": "python3 -B -c pass",
            "content_sha256": core_sha,
            "status": "verified",
            "verification_kind": "behavior_tested",
            "execution_receipt": {
                "command": "python3 -B -c pass",
                "command_sha256": _sha256_bytes(b"python3 -B -c pass"),
                "subject_sha256": core_sha,
                "exit_code": 0,
                "stdout_sha256": _sha256_bytes(b""),
                "verified_at": "2026-12-30T00:00:00Z",
            },
            "provenance": {"source_kind": "code", "contributor": "alice", "origin": "test"},
        },
    ])
    base["decisions"].extend([
        {
            "id": "ADR-HIGH",
            "kind": "decision",
            "title": "High risk storage choice",
            "decision": "single file ledger",
            "context": "needs crash safety",
            "high_risk": True,
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ADR-GUARD",
            "kind": "decision",
            "title": "Token format contract",
            "decision": "v1 envelope",
            "context": "compatibility across clients",
            "high_risk": False,
            "invalidated_if": ["token schema version changes"],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "ADR-SAFE",
            "kind": "decision",
            "title": "Plain naming rule",
            "decision": "snake_case",
            "context": "repository convention",
            "high_risk": False,
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
    ])
    base["constraints"].extend([
        {
            "id": "C-UNTESTED",
            "kind": "constraint",
            "rule_kind": "MUST",
            "title": "Idempotent replay",
            "then": "duplicate events must not double-apply",
            "evidence": ["ev:cmd-declared"],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "C-TESTED",
            "kind": "constraint",
            "rule_kind": "MUST",
            "title": "Verified invariant",
            "then": "verified constraint stays green",
            "evidence": ["ev:cmd-verified"],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
        {
            "id": "C-SHOULD",
            "kind": "constraint",
            "rule_kind": "SHOULD",
            "title": "Advisory style preference",
            "then": "prefer short functions",
            "evidence": [],
            "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
        },
    ])
    base_rev = pm.compute_model_revision(base)
    base["manifest"]["revision"] = base_rev
    return base, base_rev, {"core": src_core, "caller": src_caller, "other": src_other}


def _make_modify_delta(base_rev: str, candidate_id: str, target_id: str, new_role: str) -> dict:
    return {
        "schema_version": md.DELTA_SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "base_revision": base_rev,
        "operations": [
            {
                "op": "modify",
                "id": target_id,
                "set": {"role": new_role},
            }
        ],
    }


def _make_empty_delta(base_rev: str, candidate_id: str) -> dict:
    return {
        "schema_version": md.DELTA_SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "base_revision": base_rev,
        "operations": [],
    }


class TestV5DiscoveryAndScoping(unittest.TestCase):
    def test_storage_layout_and_legacy_migration(self) -> None:
        self.assertEqual(de.CHANGE_MODEL_DIR_REL, "model")
        self.assertEqual(de.MODEL_DIR_REL, "openspec/model")

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)
            change_dir = troot / "changes" / "chg-canonical"
            state = de.init_collaboration(
                base,
                change="chg-canonical",
                mode="rough_idea",
                request_text="增加幂等重试保护",
                contributor="alice",
            )
            self.assertFalse(de.has_collaboration_state(change_dir))
            paths = de.save_collaboration_state(change_dir, state)
            self.assertTrue(de.has_collaboration_state(change_dir))

            expected_files = ("collaboration.json", "research.json", "alternatives.json", "decisions.json")
            for name in expected_files:
                self.assertTrue((change_dir / "model" / name).is_file(), f"missing model/{name}")
                self.assertFalse((change_dir / "openspec" / "model" / name).exists())
            self.assertFalse((change_dir / "openspec").exists())
            self.assertEqual(set(paths.keys()), {"collaboration", "research", "alternatives", "decisions"})

            # Legacy nested <change_dir>/openspec/model/ fallback and migration on save.
            legacy_change = troot / "changes" / "chg-legacy"
            legacy_model_dir = legacy_change / "openspec" / "model"
            legacy_model_dir.mkdir(parents=True, exist_ok=True)
            for key, filename in (
                ("collaboration", "collaboration.json"),
                ("research", "research.json"),
                ("alternatives", "alternatives.json"),
                ("decisions", "decisions.json"),
            ):
                (legacy_model_dir / filename).write_text(
                    paths[key].read_text(encoding="utf-8"),
                    encoding="utf-8",
                )

            self.assertFalse((legacy_change / "model").exists())
            self.assertTrue(de.has_collaboration_state(legacy_change))
            loaded = de.load_collaboration_state(legacy_change)
            self.assertEqual(loaded["change"], "chg-canonical")
            self.assertEqual(loaded["inherited_context"], state["inherited_context"])
            self.assertEqual(len(loaded["contributions"]), len(state["contributions"]))

            de.save_collaboration_state(legacy_change, loaded)
            for name in expected_files:
                self.assertTrue((legacy_change / "model" / name).is_file())
                self.assertFalse((legacy_model_dir / name).exists())
            self.assertFalse(legacy_model_dir.exists())
            self.assertFalse((legacy_change / "openspec").exists())

            # Non-empty sibling content under openspec/ must never be deleted during migration cleanup.
            keep_change = troot / "changes" / "chg-keep-sibling"
            keep_legacy_dir = keep_change / "openspec" / "model"
            keep_legacy_dir.mkdir(parents=True, exist_ok=True)
            sibling_file = keep_change / "openspec" / "specs" / "keep.txt"
            sibling_file.parent.mkdir(parents=True, exist_ok=True)
            sibling_file.write_text("keep", encoding="utf-8")
            for key, filename in (
                ("collaboration", "collaboration.json"),
                ("research", "research.json"),
                ("alternatives", "alternatives.json"),
                ("decisions", "decisions.json"),
            ):
                (keep_legacy_dir / filename).write_text(
                    paths[key].read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            de.save_collaboration_state(keep_change, de.load_collaboration_state(keep_change))
            self.assertFalse(keep_legacy_dir.exists())
            self.assertTrue(sibling_file.is_file())

    def test_inherited_context_extraction_and_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)
            state = de.init_collaboration(
                base,
                change="chg-inherit",
                mode="rough_idea",
                contributor="alice",
            )
            inherited = state["inherited_context"]
            self.assertEqual(inherited["baseline_state"], "partial")
            self.assertEqual(
                inherited["unknown_scopes"],
                [{"scope": "legacy/auth", "reason": "unmodeled"}],
            )
            dec_by_id = {d["id"]: d for d in inherited["decisions_with_invalidation_guards"]}
            self.assertEqual(set(dec_by_id.keys()), {"ADR-HIGH", "ADR-GUARD"})
            self.assertTrue(dec_by_id["ADR-HIGH"]["high_risk"])
            self.assertEqual(dec_by_id["ADR-GUARD"]["invalidated_if"], ["token schema version changes"])
            self.assertNotIn("ADR-SAFE", dec_by_id)

            self.assertEqual(
                inherited["unexecuted_command_evidence_ids"],
                ["ev:cmd-declared", "ev:test-unverified"],
            )
            self.assertEqual(inherited["untested_must_constraint_ids"], ["C-UNTESTED"])

            change_dir = troot / "changes" / "chg-inherit"
            de.save_collaboration_state(change_dir, state)
            reloaded = de.load_collaboration_state(change_dir)
            self.assertEqual(reloaded["inherited_context"], inherited)

    def test_twelve_state_positive_convergence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, _files = _build_fixture_repo(troot)

            # 1. Empty collaboration state -> EXPLORATION_REQUIRED
            empty_st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            out_empty = de.derive_actions(base, empty_st)
            self.assertEqual(out_empty["state"], "EXPLORATION_REQUIRED")
            self.assertFalse(out_empty["ready_to_compile"])

            # 2. Question-only state -> EXPLORATION_REQUIRED
            q_st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            de.record_contribution(
                q_st,
                kind="question",
                content={"q": "core 怎么调度重试"},
                raw_quote="core 怎么调度重试？",
                contributor="alice",
                target_ids=["comp:core"],
            )
            out_q = de.derive_actions(base, q_st)
            self.assertEqual(out_q["state"], "EXPLORATION_REQUIRED")
            self.assertFalse(out_q["ready_to_compile"])

            # 3. All hypotheses superseded without positive conclusion or delta -> EXPLORATION_REQUIRED
            ref_st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            de.record_contribution(
                ref_st,
                kind="hypothesis",
                content="queue retries inside core",
                raw_quote="推测重试队列在 core 内",
                contributor="alice",
                target_ids=["comp:core"],
            )
            r_all = de.register_research(ref_st, topic="verify queue", question="Is queue in core?", target_ids=["comp:core"])
            de.record_counter_evidence(ref_st, r_all["research_id"], claim="no queue in core", evidence="src/core.py:1", target_ids=["comp:core"])
            de.collect_research(ref_st, r_all["research_id"], findings=["no queue"], conclusion="")
            de.merge_research(ref_st, r_all["research_id"], resolution="supersede_hypothesis")
            out_ref = de.derive_actions(base, ref_st)
            self.assertEqual(out_ref["state"], "EXPLORATION_REQUIRED")
            self.assertFalse(out_ref["ready_to_compile"])

            # 4. Unverified critical hypothesis -> RESEARCH_IN_PROGRESS
            crit_st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            de.record_contribution(
                crit_st,
                kind="hypothesis",
                content="lock ordering prevents deadlock",
                raw_quote="假设锁序已杜绝死锁",
                contributor="alice",
                target_ids=["comp:core"],
                critical=True,
            )
            out_crit = de.derive_actions(base, crit_st)
            self.assertEqual(out_crit["state"], "RESEARCH_IN_PROGRESS")
            self.assertFalse(out_crit["ready_to_compile"])

            # 5. exploration_only converges to non-compiling EXPLORATION_COMPLETE after fact or merged research
            exp_st = de.init_collaboration(base, mode="exploration_only", request_text="帮我了解架构", contributor="alice")
            self.assertEqual(de.derive_actions(base, exp_st)["state"], "EXPLORATION_REQUIRED")
            exp_res_st = copy.deepcopy(exp_st)
            er = de.register_research(exp_res_st, topic="trace flow", question="How does caller reach core?", target_ids=["comp:caller"])
            de.collect_research(exp_res_st, er["research_id"], findings=["edge caller->core"], conclusion="caller invokes core directly")
            de.merge_research(exp_res_st, er["research_id"], resolution="integrate")
            out_exp_res = de.derive_actions(base, exp_res_st)
            self.assertEqual(out_exp_res["state"], "EXPLORATION_COMPLETE")
            self.assertFalse(out_exp_res["ready_to_compile"])

            de.record_contribution(
                exp_st,
                kind="fact",
                content="caller invokes core directly",
                raw_quote="已证实 caller 直接调用 core",
                contributor="agent",
                source_kind="code",
                target_ids=["comp:caller"],
            )
            out_exp_fact = de.derive_actions(base, exp_st)
            self.assertEqual(out_exp_fact["state"], "EXPLORATION_COMPLETE")
            self.assertFalse(out_exp_fact["ready_to_compile"])

            # 6. Selected candidate with empty operations -> TARGET_DELTA_REQUIRED
            empty_cand = _make_empty_delta(base_rev, "cand-empty")
            td_st = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={"cand-empty": empty_cand},
                contributor="alice",
            )
            td_st["selected_candidate"] = "cand-empty"
            out_td = de.derive_actions(base, td_st)
            self.assertEqual(out_td["state"], "TARGET_DELTA_REQUIRED")
            self.assertFalse(out_td["ready_to_compile"])

            # 7. Selected candidate with valid non-empty operations -> READY_TO_COMPILE
            valid_cand = _make_modify_delta(base_rev, "cand-valid", "comp:core", "Core execution loop with idempotency")
            ok_st = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={"cand-valid": valid_cand},
                contributor="alice",
            )
            ok_st["selected_candidate"] = "cand-valid"
            out_ok = de.derive_actions(base, ok_st)
            self.assertEqual(out_ok["state"], "READY_TO_COMPILE")
            self.assertTrue(out_ok["ready_to_compile"])

    def test_counter_evidence_scoping_and_four_resolutions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)

            def _seed_state() -> tuple[dict, dict, dict]:
                st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
                ha = de.record_contribution(
                    st,
                    kind="hypothesis",
                    content="hypothesis A",
                    raw_quote="假设 A 成立",
                    contributor="alice",
                    target_ids=["comp:core"],
                )
                hb = de.record_contribution(
                    st,
                    kind="hypothesis",
                    content="hypothesis B",
                    raw_quote="假设 B 成立",
                    contributor="alice",
                    target_ids=["comp:other"],
                )
                de.confirm_target(
                    st,
                    target_id="comp:core",
                    content={"role": "core v1"},
                    contributor="alice",
                    raw_quote="确认 core v1",
                )
                de.confirm_target(
                    st,
                    target_id="comp:other",
                    content={"role": "other v1"},
                    contributor="alice",
                    raw_quote="确认 other v1",
                )
                return st, ha, hb

            # Unscoped counter-evidence never broadcasts to unrelated hypotheses or confirmations.
            st_u, ha, hb = _seed_state()
            r_u = de.register_research(st_u, topic="global check", question="any defect?")
            ce_u = de.record_counter_evidence(
                st_u,
                r_u["research_id"],
                claim="found anomaly",
                evidence="log:42",
                refutes_hypothesis=True,
                target_ids=[],
                hypothesis_ids=[],
            )
            self.assertTrue(ce_u["unscoped"])
            self.assertTrue(st_u["research"][0]["unscoped_refutation"])
            for c in st_u["contributions"]:
                self.assertFalse(bool(c.get("challenged_by_counter_evidence")))
                self.assertEqual(c.get("challenge_evidence_ids") or [], [])
                self.assertEqual(c.get("challenge_research_ids") or [], [])
            for cf in st_u["confirmations"]:
                self.assertFalse(bool(cf.get("challenged_by_counter_evidence")))
                self.assertEqual(cf.get("challenge_evidence_ids") or [], [])
                self.assertEqual(cf.get("challenge_research_ids") or [], [])

            de.collect_research(st_u, r_u["research_id"], findings=["anomaly"], conclusion="needs binding")
            st_u_before_err = copy.deepcopy(st_u)
            with self.assertRaises(de.CollaborationError) as ctx_unscoped:
                de.merge_research(st_u, r_u["research_id"], resolution="integrate")
            self.assertEqual(ctx_unscoped.exception.code, "unscoped_counter_evidence_requires_targets")
            self.assertEqual(st_u, st_u_before_err)
            self.assertTrue(st_u["research"][0]["unscoped_refutation"])

            # Branch 1: explicit binding + integrate -> keeps challenged hypothesis unresolved and blocks.
            st_int = copy.deepcopy(st_u)
            de.merge_research(
                st_int,
                r_u["research_id"],
                resolution="integrate",
                affected_hypothesis_ids=[ha["contribution_id"]],
            )
            self.assertFalse(st_int["research"][0]["unscoped_refutation"])
            c_by_id = {c["contribution_id"]: c for c in st_int["contributions"]}
            self.assertIs(c_by_id[ha["contribution_id"]].get("challenged_by_counter_evidence"), True)
            self.assertEqual(c_by_id[ha["contribution_id"]]["challenge_evidence_ids"], [ce_u["counter_evidence_id"]])
            self.assertEqual(c_by_id[ha["contribution_id"]]["challenge_research_ids"], [r_u["research_id"]])
            self.assertFalse(bool(c_by_id[hb["contribution_id"]].get("challenged_by_counter_evidence")))
            self.assertEqual(c_by_id[hb["contribution_id"]].get("challenge_evidence_ids") or [], [])
            self.assertEqual(c_by_id[hb["contribution_id"]].get("challenge_research_ids") or [], [])
            out_int = de.derive_actions(base, st_int)
            self.assertEqual(out_int["state"], "CHALLENGED_HYPOTHESIS_UNRESOLVED")
            self.assertFalse(out_int["ready_to_compile"])
            self.assertEqual(len(out_int["challenged_hypotheses"]), 1)
            self.assertEqual(out_int["challenged_hypotheses"][0]["contribution_id"], ha["contribution_id"])
            self.assertEqual(out_int["challenged_hypotheses"][0]["challenge_evidence_ids"], [ce_u["counter_evidence_id"]])
            self.assertEqual(out_int["challenged_hypotheses"][0]["challenge_research_ids"], [r_u["research_id"]])

            # Branch 2: unscoped counter-evidence legally closed via dismiss_counter_evidence with reason.
            st_dis_u = copy.deepcopy(st_u)
            st_dis_u_before = copy.deepcopy(st_dis_u)
            with self.assertRaises(de.CollaborationError) as ctx_reason:
                de.merge_research(st_dis_u, r_u["research_id"], resolution="dismiss_counter_evidence", note="   ")
            self.assertEqual(ctx_reason.exception.code, "dismiss_requires_reason")
            self.assertEqual(st_dis_u, st_dis_u_before)
            self.assertTrue(st_dis_u["research"][0]["unscoped_refutation"])
            de.merge_research(
                st_dis_u,
                r_u["research_id"],
                resolution="dismiss_counter_evidence",
                note="reproduced cleanly; log anomaly was from stale cache",
            )
            self.assertFalse(st_dis_u["research"][0]["unscoped_refutation"])
            for c in st_dis_u["contributions"]:
                self.assertFalse(bool(c.get("challenged_by_counter_evidence")))
                self.assertEqual(c.get("challenge_evidence_ids") or [], [])
                self.assertEqual(c.get("challenge_research_ids") or [], [])

            # Scoped counter-evidence affects only matching hypothesis and confirmation.
            st_s, ha_s, hb_s = _seed_state()
            r_s = de.register_research(st_s, topic="core check", question="core safe?", target_ids=["comp:core"])
            ce_s = de.record_counter_evidence(
                st_s,
                r_s["research_id"],
                claim="core race",
                evidence="trace:7",
                refutes_hypothesis=True,
                target_ids=["comp:core"],
            )
            self.assertFalse(ce_s["unscoped"])
            c_s = {c["contribution_id"]: c for c in st_s["contributions"]}
            cf_s = {cf["target_id"]: cf for cf in st_s["confirmations"]}
            self.assertIs(c_s[ha_s["contribution_id"]].get("challenged_by_counter_evidence"), True)
            self.assertEqual(c_s[ha_s["contribution_id"]]["challenge_evidence_ids"], [ce_s["counter_evidence_id"]])
            self.assertEqual(c_s[ha_s["contribution_id"]]["challenge_research_ids"], [r_s["research_id"]])
            self.assertFalse(bool(c_s[hb_s["contribution_id"]].get("challenged_by_counter_evidence")))
            self.assertEqual(c_s[hb_s["contribution_id"]].get("challenge_evidence_ids") or [], [])
            self.assertEqual(c_s[hb_s["contribution_id"]].get("challenge_research_ids") or [], [])
            self.assertIs(cf_s["comp:core"].get("challenged_by_counter_evidence"), True)
            self.assertEqual(cf_s["comp:core"]["challenge_evidence_ids"], [ce_s["counter_evidence_id"]])
            self.assertEqual(cf_s["comp:core"]["challenge_research_ids"], [r_s["research_id"]])
            self.assertFalse(bool(cf_s["comp:other"].get("challenged_by_counter_evidence")))
            self.assertEqual(cf_s["comp:other"].get("challenge_evidence_ids") or [], [])
            self.assertEqual(cf_s["comp:other"].get("challenge_research_ids") or [], [])
            de.collect_research(st_s, r_s["research_id"], findings=["race"], conclusion="narrow scope")

            # Resolution: supersede_hypothesis
            st_sup = copy.deepcopy(st_s)
            m_sup = de.merge_research(st_sup, r_s["research_id"], resolution="supersede_hypothesis")
            c_sup = {c["contribution_id"]: c for c in st_sup["contributions"]}
            self.assertEqual(c_sup[ha_s["contribution_id"]]["status"], "superseded")
            self.assertEqual(c_sup[ha_s["contribution_id"]]["superseded_by_research"], r_s["research_id"])
            self.assertIs(c_sup[ha_s["contribution_id"]]["challenged_by_counter_evidence"], False)
            self.assertEqual(m_sup["merge_record"]["superseded_hypothesis_ids"], [ha_s["contribution_id"]])
            self.assertEqual(c_sup[hb_s["contribution_id"]]["status"], "active")

            # Resolution: narrow_hypothesis creates replacement with supersedes_id
            st_nar = copy.deepcopy(st_s)
            m_nar = de.merge_research(
                st_nar,
                r_s["research_id"],
                resolution="narrow_hypothesis",
                narrowed_content="hypothesis A only under single worker",
                note="scoped to single-worker mode",
            )
            c_nar = {c["contribution_id"]: c for c in st_nar["contributions"]}
            self.assertEqual(c_nar[ha_s["contribution_id"]]["status"], "superseded")
            new_ids = m_nar["merge_record"]["narrowed_hypothesis_ids"]
            self.assertEqual(len(new_ids), 1)
            new_hyp = c_nar[new_ids[0]]
            self.assertEqual(new_hyp["status"], "active")
            self.assertEqual(new_hyp["metadata"]["supersedes_id"], ha_s["contribution_id"])

            # Resolution: dismiss_counter_evidence clears challenge on both hypothesis and confirmation
            st_dis = copy.deepcopy(st_s)
            with self.assertRaises(de.CollaborationError) as ctx_dis:
                de.merge_research(st_dis, r_s["research_id"], resolution="dismiss_counter_evidence", note="")
            self.assertEqual(ctx_dis.exception.code, "dismiss_requires_reason")
            de.merge_research(
                st_dis,
                r_s["research_id"],
                resolution="dismiss_counter_evidence",
                note="false positive verified by replay test",
            )
            c_dis = {c["contribution_id"]: c for c in st_dis["contributions"]}
            cf_dis = {cf["target_id"]: cf for cf in st_dis["confirmations"]}
            self.assertIs(c_dis[ha_s["contribution_id"]]["challenged_by_counter_evidence"], False)
            self.assertEqual(c_dis[ha_s["contribution_id"]]["challenge_evidence_ids"], [])
            self.assertEqual(c_dis[ha_s["contribution_id"]]["challenge_research_ids"], [])
            self.assertIs(cf_dis["comp:core"]["challenged_by_counter_evidence"], False)
            self.assertEqual(cf_dis["comp:core"]["challenge_evidence_ids"], [])
            self.assertEqual(cf_dis["comp:core"]["challenge_research_ids"], [])

    def test_composite_key_confirmations_dual_source_and_scoped_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, files = _build_fixture_repo(troot)

            # 1. Composite-key confirmation isolation across cand-a, cand-b, and unconfirmed cand-c.
            cand_a = _make_modify_delta(base_rev, "cand-a", "comp:core", "Core role alpha")
            cand_b = _make_modify_delta(base_rev, "cand-b", "comp:core", "Core role beta")
            cand_c = _make_modify_delta(base_rev, "cand-c", "comp:caller", "Caller role gamma")
            st = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={"cand-a": cand_a, "cand-b": cand_b, "cand-c": cand_c},
                contributor="alice",
            )
            obj_a = md.apply_delta(base, cand_a)["architecture"]["components"][0]
            obj_b = md.apply_delta(base, cand_b)["architecture"]["components"][0]
            de.confirm_target(
                st,
                target_id="comp:core",
                content=obj_a,
                contributor="alice",
                raw_quote="确认方案 A 的 core",
                candidate_id="cand-a",
            )
            de.confirm_target(
                st,
                target_id="comp:core",
                content=obj_b,
                contributor="alice",
                raw_quote="确认方案 B 的 core",
                candidate_id="cand-b",
            )
            self.assertEqual([cf["status"] for cf in st["confirmations"]], ["valid", "valid"])

            cand_b_changed = _make_modify_delta(base_rev, "cand-b", "comp:core", "Core role beta v2")
            obj_b_changed = md.apply_delta(base, cand_b_changed)["architecture"]["components"][0]
            st["alternatives"]["cand-b"] = cand_b_changed

            eval_all = de.evaluate_confirmations(
                st,
                {("cand-a", "comp:core"): obj_a, ("cand-b", "comp:core"): obj_b_changed},
            )
            self.assertEqual(eval_all["by_composite_key"]["cand-a::comp:core"]["status"], "valid")
            self.assertEqual(eval_all["by_composite_key"]["cand-b::comp:core"]["status"], "stale_content")

            eval_a = de.evaluate_confirmations(
                st,
                {("cand-a", "comp:core"): obj_a, ("cand-b", "comp:core"): obj_b_changed},
                active_candidate_id="cand-a",
            )
            self.assertTrue(eval_a["all_valid"])
            self.assertEqual(eval_a["stale"], [])

            eval_b = de.evaluate_confirmations(
                st,
                {("cand-a", "comp:core"): obj_a, ("cand-b", "comp:core"): obj_b_changed},
                active_candidate_id="cand-b",
            )
            self.assertFalse(eval_b["all_valid"])
            self.assertEqual(len(eval_b["stale"]), 1)
            self.assertEqual(eval_b["stale"][0]["review_candidate_id"], "cand-b")
            self.assertEqual(eval_b["stale"][0]["target_id"], "comp:core")
            self.assertEqual(eval_b["stale"][0]["status"], "stale_content")

            eval_c = de.evaluate_confirmations(
                st,
                {("cand-a", "comp:core"): obj_a, ("cand-b", "comp:core"): obj_b_changed},
                active_candidate_id="cand-c",
            )
            self.assertTrue(eval_c["all_valid"])
            self.assertEqual(eval_c["by_composite_key"], {})
            self.assertEqual(eval_c["by_target"], {})

            # derive_actions respects selected candidate scope without cross-candidate bleed.
            # Note: evaluate each candidate individually when cand-a and cand-b intentionally edit the same field.
            st["selected_candidate"] = "cand-a"
            out_a = de.derive_actions(base, st, candidates={"cand-a": cand_a})
            self.assertEqual(out_a["state"], "READY_TO_COMPILE")
            self.assertTrue(out_a["ready_to_compile"])
            self.assertEqual(out_a["stale_confirmations"], [])

            st["selected_candidate"] = "cand-b"
            out_b = de.derive_actions(base, st, candidates={"cand-b": cand_b_changed})
            self.assertEqual(out_b["state"], "RECONFIRMATION_REQUIRED")
            self.assertFalse(out_b["ready_to_compile"])
            self.assertEqual(len(out_b["stale_confirmations"]), 1)
            self.assertEqual(out_b["stale_confirmations"][0]["review_candidate_id"], "cand-b")
            self.assertEqual(out_b["stale_confirmations"][0]["target_id"], "comp:core")
            self.assertEqual(out_b["stale_confirmations"][0]["status"], "stale_content")

            st["selected_candidate"] = "cand-c"
            out_c = de.derive_actions(base, st, candidates={"cand-c": cand_c})
            self.assertEqual(out_c["state"], "READY_TO_COMPILE")
            self.assertTrue(out_c["ready_to_compile"])
            self.assertEqual(out_c["stale_confirmations"], [])

            # 2. Dual-source candidate merge and mismatch blocking.
            change_dir = troot / "changes" / "chg-dual"
            cand_dir = change_dir / "model" / "candidates"
            cand_dir.mkdir(parents=True, exist_ok=True)
            disk_cand_conflict = _make_modify_delta(base_rev, "cand-a", "comp:core", "Core role from disk")
            disk_cand_only = _make_modify_delta(base_rev, "cand-disk", "comp:other", "Other role from disk")
            (cand_dir / "cand-a.json").write_text(json.dumps(disk_cand_conflict), encoding="utf-8")
            (cand_dir / "cand-disk.json").write_text(json.dumps(disk_cand_only), encoding="utf-8")

            dual_st = de.init_collaboration(
                base,
                change="chg-dual",
                mode="full_proposal",
                candidate_deltas={"cand-a": cand_a},
                contributor="alice",
            )
            dual_st["selected_candidate"] = "cand-a"
            de.save_collaboration_state(change_dir, dual_st)

            eff, conflicts = de.load_effective_candidates(change_dir, dual_st)
            self.assertIn("cand-disk", eff)
            self.assertEqual([c["code"] for c in conflicts], ["candidate_source_mismatch"])
            readiness_conflict = de.evaluate_change_readiness(base, dual_st, change_dir=change_dir)
            self.assertEqual(readiness_conflict["state"], "CONFLICT_RESOLUTION_REQUIRED")
            self.assertFalse(readiness_conflict["ready_to_compile"])
            self.assertEqual([c["code"] for c in readiness_conflict["conflicts"]], ["candidate_source_mismatch"])

            # Align disk candidate with memory candidate so drift tests run cleanly.
            (cand_dir / "cand-a.json").write_text(json.dumps(cand_a), encoding="utf-8")
            (cand_dir / "cand-disk.json").unlink()
            eff_ok, conflicts_ok = de.load_effective_candidates(change_dir, dual_st)
            self.assertEqual(conflicts_ok, [])
            self.assertIn("cand-a", eff_ok)

            # 3. Impact-closure scoped drift gate via evaluate_change_readiness(root=troot).
            self.assertFalse(md.detect_drift(base, troot)["has_drift"])
            orig_other = files["other"].read_text(encoding="utf-8")
            orig_core = files["core"].read_text(encoding="utf-8")

            # Unrelated source drift -> non_blocking_warnings, still READY_TO_COMPILE.
            files["other"].write_text("def helper():\n    return 999\n", encoding="utf-8")
            r_bg = de.evaluate_change_readiness(base, dual_st, change_dir=change_dir, root=troot, candidate_id="cand-a")
            self.assertEqual(r_bg["state"], "READY_TO_COMPILE")
            self.assertTrue(r_bg["ready_to_compile"])
            self.assertFalse(r_bg["drift_report"]["has_blocking_drift"])
            self.assertTrue(r_bg["non_blocking_warnings"])

            # Restore other, mutate direct target src/core.py -> DRIFT_REVIEW_REQUIRED.
            files["other"].write_text(orig_other, encoding="utf-8")
            files["core"].write_text("def run():\n    return 999\n", encoding="utf-8")
            r_direct = de.evaluate_change_readiness(base, dual_st, change_dir=change_dir, root=troot, candidate_id="cand-a")
            self.assertEqual(r_direct["state"], "DRIFT_REVIEW_REQUIRED")
            self.assertFalse(r_direct["ready_to_compile"])
            self.assertTrue(r_direct["drift_report"]["has_blocking_drift"])

            # Dependency drift in reverse impact closure: candidate modifies comp:caller (caller -> core), core drifts.
            caller_st = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={"cand-caller": cand_c},
                contributor="alice",
            )
            caller_st["selected_candidate"] = "cand-caller"
            r_closure = de.evaluate_change_readiness(base, caller_st, root=troot, candidate_id="cand-caller")
            self.assertEqual(r_closure["state"], "DRIFT_REVIEW_REQUIRED")
            self.assertFalse(r_closure["ready_to_compile"])
            self.assertTrue(r_closure["drift_report"]["has_blocking_drift"])

            files["core"].write_text(orig_core, encoding="utf-8")

    def test_proactive_exploration_and_six_action_feedback_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, _files = _build_fixture_repo(troot)

            # 1. Five-way intent classification.
            cases = (
                ("讲解一下当前仓库的架构和工作原理", "project_understanding", "exploration_only"),
                ("登录接口报错 panic，帮我排查定位", "symptom_diagnosis", "symptom_diagnosis"),
                ("想加一套可撤销的批量操作能力", "rough_capability", "rough_idea"),
                ("把配置项 timeout 的默认值改为 30", "concrete_local_edit", "single_request"),
                ("请审计这份 RFC 完整方案与 ADR", "full_proposal_audit", "full_proposal"),
            )
            for text, expected_intent, expected_mode in cases:
                res = de.classify_entry_intent(text, base_model=base)
                self.assertEqual(res["intent"], expected_intent, f"mismatch for {text!r}")
                self.assertEqual(res["recommended_mode"], expected_mode)
            with self.assertRaises(de.CollaborationError) as ctx_intent:
                de.classify_entry_intent("hello", explicit_intent="unknown_intent")
            self.assertEqual(ctx_intent.exception.code, "invalid_intent")

            # 2. Knowledge gap ranking & routing.
            st = de.init_collaboration(base, change="chg-fb", mode="rough_idea", contributor="alice")
            hyp_entry = de.record_contribution(
                st,
                kind="hypothesis",
                content="cache invalidates lazily",
                raw_quote="推测缓存为懒失效",
                contributor="alice",
                target_ids=["comp:core"],
                critical=True,
            )
            de.register_tradeoff(
                st,
                tradeoff_id="td-pref",
                title="Output format preference",
                background="human style preference only",
                options=[{"id": "json", "label": "JSON"}, {"id": "yaml", "label": "YAML"}],
                blocking=True,
                verifiability="human_preference_only",
            )
            de.register_tradeoff(
                st,
                tradeoff_id="td-low",
                title="Optional log verbosity",
                background="cosmetic preference",
                options=[{"id": "brief", "label": "Brief"}, {"id": "full", "label": "Full"}],
                blocking=False,
                verifiability="human_preference_only",
            )
            gaps = de.rank_knowledge_gaps(base, st)
            self.assertTrue(gaps)
            self.assertEqual([g["score"] for g in gaps], sorted((g["score"] for g in gaps), reverse=True))
            gap_by_src_prefix = {g["gap_id"]: g for g in gaps}
            self.assertEqual(gap_by_src_prefix[f"hyp:{hyp_entry['contribution_id']}"]["route"], "SUBAGENT_MODEL_RESEARCH")
            self.assertEqual(gap_by_src_prefix["unknown:0:legacy/auth"]["route"], "SUBAGENT_MODEL_RESEARCH")
            self.assertEqual(gap_by_src_prefix["decision_risk:ADR-HIGH"]["route"], "SUBAGENT_MODEL_RESEARCH")
            self.assertEqual(gap_by_src_prefix["tradeoff:td-pref"]["route"], "HUMAN_DECISION_PROMPT")
            self.assertEqual(gap_by_src_prefix["tradeoff:td-low"]["route"], "DEFER_NON_BLOCKING")

            # 3. Anti-lazy-human-question gate.
            with self.assertRaises(de.CollaborationError) as ctx_lazy:
                de.register_tradeoff(
                    st,
                    tradeoff_id="td-lazy",
                    title="Does core return int?",
                    background="verifiable in source",
                    options=[{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
                    blocking=True,
                    verifiability="code_verifiable",
                )
            self.assertEqual(ctx_lazy.exception.code, "lazy_human_question_blocked")

            # 4. Duplicate research blocking & budget extension validation.
            r1 = de.register_research(
                st,
                topic="inspect core",
                question="What does run return?",
                target_ids=["comp:core"],
                budget={"max_steps": 1, "max_seconds": 10.0, "max_items": 5},
            )
            with self.assertRaises(de.CollaborationError) as ctx_dup:
                de.register_research(
                    st,
                    topic="inspect core again",
                    question="what does run return?",
                    target_ids=["comp:core"],
                )
            self.assertEqual(ctx_dup.exception.code, "duplicate_research_task")

            with self.assertRaises(de.ResearchBudgetExceededError):
                de.consume_research_budget(st, r1["research_id"], steps=2)
            with self.assertRaises(de.CollaborationError) as ctx_ext_reason:
                de.extend_research_budget(st, r1["research_id"], add_steps=3, reason="  ")
            self.assertEqual(ctx_ext_reason.exception.code, "missing_extension_reason")
            for bad_delta in (-1, float("nan"), float("inf")):
                with self.assertRaises(de.CollaborationError) as ctx_ext_num:
                    de.extend_research_budget(st, r1["research_id"], add_seconds=bad_delta, reason="valid")
                self.assertEqual(ctx_ext_num.exception.code, "invalid_budget_delta")
            ext_task = de.extend_research_budget(
                st,
                r1["research_id"],
                add_steps=3,
                add_seconds=15.0,
                add_tokens=200,
                reason="follow call graph one level deeper",
            )
            self.assertFalse(ext_task["budget_exceeded"])
            self.assertEqual(ext_task["budget"]["max_steps"], 4)
            self.assertEqual(ext_task["budget"]["max_tokens"], 200)
            self.assertEqual(len(ext_task["budget_extensions"]), 1)

            # 5. Six review feedback actions + lifecycle transitions.
            change_dir = troot / "changes" / "chg-fb"
            st["alternatives"]["cand-a"] = _make_modify_delta(base_rev, "cand-a", "comp:core", "Core alpha")
            st["alternatives"]["cand-b"] = _make_modify_delta(base_rev, "cand-b", "comp:core", "Core beta")
            de.save_collaboration_state(change_dir, st)

            fb_ann = de.record_review_feedback(
                change_dir,
                object_id="comp:core",
                base_revision=base_rev,
                action="annotate",
                raw_quote="这里需要关注重试上限",
                contributor="alice",
                payload={"blocking": False},
            )
            self.assertEqual(fb_ann["feedback"]["lifecycle_status"], "open")

            with self.assertRaises(de.QuestionCannotConfirmError):
                de.record_review_feedback(
                    change_dir,
                    object_id="comp:core",
                    base_revision=base_rev,
                    action="annotate",
                    raw_quote="确认一下",
                    contributor="alice",
                    payload={"kind": "confirmation"},
                )

            fb_req = de.record_review_feedback(
                change_dir,
                object_id="comp:caller",
                base_revision=base_rev,
                action="request_research",
                raw_quote="查清 caller 超时行为",
                contributor="alice",
                payload={"topic": "caller timeout", "question": "Does caller set timeout?"},
            )
            self.assertEqual(fb_req["feedback"]["lifecycle_status"], "in_research")

            fb_alt = de.record_review_feedback(
                change_dir,
                object_id="comp:core",
                base_revision=base_rev,
                action="propose_alternative",
                raw_quote="增加备选方案 cand-alt",
                contributor="alice",
                payload={
                    "candidate_id": "cand-alt",
                    "delta": _make_modify_delta(base_rev, "cand-alt", "comp:core", "Core alt"),
                },
            )
            self.assertEqual(fb_alt["feedback"]["lifecycle_status"], "open")

            fb_conf = de.record_review_feedback(
                change_dir,
                object_id="comp:core",
                base_revision=base_rev,
                action="confirm_target",
                raw_quote="确认 cand-a 的 core 方案",
                contributor="alice",
                payload={"review_candidate_id": "cand-a", "content": {"role": "Core alpha"}},
            )
            self.assertEqual(fb_conf["feedback"]["lifecycle_status"], "resolved")

            fb_td = de.record_review_feedback(
                change_dir,
                object_id="td-pref",
                base_revision=base_rev,
                action="resolve_tradeoff",
                raw_quote="选择 JSON 格式",
                contributor="alice",
                payload={"tradeoff_id": "td-pref", "chosen_option": "json"},
            )
            self.assertEqual(fb_td["feedback"]["lifecycle_status"], "resolved")
            self.assertEqual(fb_td["action_result"]["status"], "resolved")
            self.assertEqual(fb_td["action_result"]["chosen_option"], "json")

            with self.assertRaises(de.QuestionCannotConfirmError):
                de.record_review_feedback(
                    change_dir,
                    object_id="cand-a",
                    base_revision=base_rev,
                    action="select_candidate",
                    raw_quote="要不要选 cand-a？",
                    contributor="alice",
                    payload={"candidate_id": "cand-a"},
                )

            fb_sel = de.record_review_feedback(
                change_dir,
                object_id="cand-a",
                base_revision=base_rev,
                action="select_candidate",
                raw_quote="拍板选用 cand-a",
                contributor="alice",
                payload={"candidate_id": "cand-a"},
            )
            self.assertEqual(fb_sel["feedback"]["lifecycle_status"], "resolved")
            reloaded = de.load_collaboration_state(change_dir)
            self.assertEqual(reloaded["selected_candidate"], "cand-a")
            self.assertIn("cand-alt", reloaded["alternatives"])

            # Lifecycle transitions on open feedback: open -> in_research -> addressed_in_delta -> resolved / deferred / rejected_with_reason.
            fid = fb_ann["feedback"]["feedback_id"]
            self.assertEqual(
                de.resolve_review_feedback(change_dir, fid, status="in_research", note="checking retry limit")["lifecycle_status"],
                "in_research",
            )
            r_addr = de.resolve_review_feedback(
                change_dir,
                fid,
                status="addressed_in_delta",
                note="added retry cap",
                linked_ref="cand-a",
                resolved_in_revision="rev-2",
            )
            self.assertEqual(r_addr["lifecycle_status"], "addressed_in_delta")
            self.assertEqual(r_addr["resolved_in_revision"], "rev-2")
            self.assertEqual(
                de.resolve_review_feedback(
                    change_dir,
                    fid,
                    status="resolved",
                    note="confirmed in cand-a",
                    resolved_in_revision="rev-2",
                )["lifecycle_status"],
                "resolved",
            )

            fid_alt = fb_alt["feedback"]["feedback_id"]
            for required_status in ("deferred", "rejected_with_reason"):
                with self.assertRaises(de.CollaborationError) as ctx_note:
                    de.resolve_review_feedback(change_dir, fid_alt, status=required_status, note="  ")
                self.assertEqual(ctx_note.exception.code, "feedback_note_required")

            self.assertEqual(
                de.resolve_review_feedback(change_dir, fid_alt, status="deferred", note="move to v6")["lifecycle_status"],
                "deferred",
            )
            self.assertEqual(
                de.resolve_review_feedback(change_dir, fid_alt, status="rejected_with_reason", note="exceeds scope")["lifecycle_status"],
                "rejected_with_reason",
            )
            persisted = {f["feedback_id"]: f for f in de.load_collaboration_state(change_dir)["review_feedback"]}
            self.assertEqual(persisted[fid]["lifecycle_status"], "resolved")
            self.assertEqual(persisted[fid]["resolved_in_revision"], "rev-2")
            self.assertEqual(persisted[fid_alt]["lifecycle_status"], "rejected_with_reason")
            self.assertEqual(persisted[fid_alt]["resolution_note"], "exceeds scope")

    def test_invalid_refutation_scope_is_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)
            st = de.init_collaboration(base, mode="rough_idea", contributor="alice")

            fact_c = de.record_contribution(
                st,
                kind="fact",
                content="caller imports core",
                raw_quote="已知 caller 导入 core",
                contributor="agent",
                source_kind="code",
                target_ids=["comp:core"],
            )
            h_active = de.record_contribution(
                st,
                kind="hypothesis",
                content="active hypothesis on core",
                raw_quote="假设 core 存在重试",
                contributor="alice",
                target_ids=["comp:core"],
            )
            h_sup = de.record_contribution(
                st,
                kind="hypothesis",
                content="superseded hypothesis on caller",
                raw_quote="假设 caller 缓存响应",
                contributor="alice",
                target_ids=["comp:caller"],
            )
            h_other = de.record_contribution(
                st,
                kind="hypothesis",
                content="unrelated hypothesis on other",
                raw_quote="假设 other 仅做日志",
                contributor="alice",
                target_ids=["comp:other"],
            )

            # Supersede h_sup cleanly so we have a real superseded hypothesis ID.
            r_seed = de.register_research(
                st,
                topic="check caller cache",
                question="Does caller cache responses?",
                target_ids=["comp:caller"],
                hypothesis_ids=[h_sup["contribution_id"]],
            )
            de.record_counter_evidence(
                st,
                r_seed["research_id"],
                claim="no cache in caller",
                evidence="src/caller.py:1",
                refutes_hypothesis=True,
                hypothesis_ids=[h_sup["contribution_id"]],
            )
            de.collect_research(st, r_seed["research_id"], findings=["no cache"], conclusion="原假设不成立")
            de.merge_research(st, r_seed["research_id"], resolution="supersede_hypothesis")
            by_id = {c["contribution_id"]: c for c in st["contributions"]}
            self.assertEqual(by_id[h_sup["contribution_id"]]["status"], "superseded")
            self.assertEqual(by_id[h_active["contribution_id"]]["status"], "active")

            fact_id = fact_c["contribution_id"]
            active_id = h_active["contribution_id"]
            sup_id = h_sup["contribution_id"]
            other_id = h_other["contribution_id"]

            invalid_hyp_cases = (
                (["hyp-fake"], [{"id": "hyp-fake", "reason": "missing"}]),
                ([fact_id], [{"id": fact_id, "reason": f"not_hypothesis:{fact_c['kind']}"}]),
                ([sup_id], [{"id": sup_id, "reason": "superseded"}]),
                ([active_id, "hyp-fake"], [{"id": "hyp-fake", "reason": "missing"}]),
                ([active_id, sup_id], [{"id": sup_id, "reason": "superseded"}]),
            )

            # 1. Registration (record_counter_evidence) rejects invalid/mixed IDs atomically.
            r_reg = de.register_research(st, topic="probe core", question="Any race in core?")
            for bad_ids, expected_invalid in invalid_hyp_cases:
                before = copy.deepcopy(st)
                with self.assertRaises(de.CollaborationError) as ctx:
                    de.record_counter_evidence(
                        st,
                        r_reg["research_id"],
                        claim="invalid scope probe",
                        evidence="trace:bad",
                        refutes_hypothesis=True,
                        hypothesis_ids=bad_ids,
                    )
                self.assertEqual(ctx.exception.code, "invalid_refutation_scope")
                self.assertEqual(ctx.exception.details, {"invalid_hypothesis_ids": expected_invalid})
                self.assertEqual(st, before)

            # 2. Binding unscoped refutation via merge_research rejects invalid/mixed IDs and unmatched targets atomically.
            r_unscoped = de.register_research(st, topic="global audit", question="Any defect?")
            ce_unscoped = de.record_counter_evidence(
                st,
                r_unscoped["research_id"],
                claim="global anomaly",
                evidence="log:99",
                refutes_hypothesis=True,
                target_ids=[],
                hypothesis_ids=[],
            )
            self.assertIs(ce_unscoped["unscoped"], True)
            de.collect_research(st, r_unscoped["research_id"], findings=["anomaly"], conclusion="needs binding")

            def _task_by_id(rid: str) -> dict:
                return next(t for t in st["research"] if t["research_id"] == rid)

            self.assertIs(_task_by_id(r_unscoped["research_id"])["unscoped_refutation"], True)
            for bad_ids, expected_invalid in invalid_hyp_cases:
                before = copy.deepcopy(st)
                with self.assertRaises(de.CollaborationError) as ctx:
                    de.merge_research(
                        st,
                        r_unscoped["research_id"],
                        resolution="integrate",
                        affected_hypothesis_ids=bad_ids,
                    )
                self.assertEqual(ctx.exception.code, "invalid_refutation_scope")
                self.assertEqual(ctx.exception.details, {"invalid_hypothesis_ids": expected_invalid})
                self.assertEqual(st, before)
                self.assertIs(_task_by_id(r_unscoped["research_id"])["unscoped_refutation"], True)

            # Mixed valid + invalid under supersede_hypothesis must not supersede or mutate valid hypothesis.
            before_sup = copy.deepcopy(st)
            with self.assertRaises(de.CollaborationError) as ctx_sup:
                de.merge_research(
                    st,
                    r_unscoped["research_id"],
                    resolution="supersede_hypothesis",
                    affected_hypothesis_ids=[active_id, "hyp-fake"],
                )
            self.assertEqual(ctx_sup.exception.code, "invalid_refutation_scope")
            self.assertEqual(ctx_sup.exception.details, {"invalid_hypothesis_ids": [{"id": "hyp-fake", "reason": "missing"}]})
            self.assertEqual(st, before_sup)

            # Unscoped merge with affected_target_ids matching no active hypothesis or valid confirmation.
            for bad_targets in (["comp:nonexistent"], ["comp:caller"]):
                before_tgt = copy.deepcopy(st)
                with self.assertRaises(de.CollaborationError) as ctx_tgt:
                    de.merge_research(
                        st,
                        r_unscoped["research_id"],
                        resolution="integrate",
                        affected_target_ids=bad_targets,
                    )
                self.assertEqual(ctx_tgt.exception.code, "invalid_refutation_scope")
                self.assertEqual(ctx_tgt.exception.details, {"unmatched_target_ids": sorted(bad_targets)})
                self.assertEqual(st, before_tgt)
                self.assertIs(_task_by_id(r_unscoped["research_id"])["unscoped_refutation"], True)

            # Valid explicit binding afterward transitions unscoped_refutation False and scopes cleanly.
            de.merge_research(
                st,
                r_unscoped["research_id"],
                resolution="integrate",
                affected_hypothesis_ids=[active_id],
            )
            self.assertIs(_task_by_id(r_unscoped["research_id"])["unscoped_refutation"], False)
            after_by_id = {c["contribution_id"]: c for c in st["contributions"]}
            self.assertIs(after_by_id[active_id]["challenged_by_counter_evidence"], True)
            self.assertEqual(after_by_id[active_id]["challenge_evidence_ids"], [ce_unscoped["counter_evidence_id"]])
            self.assertEqual(after_by_id[active_id]["challenge_research_ids"], [r_unscoped["research_id"]])
            self.assertFalse(bool(after_by_id[other_id].get("challenged_by_counter_evidence")))
            self.assertEqual(after_by_id[other_id].get("challenge_evidence_ids") or [], [])
            self.assertEqual(after_by_id[other_id].get("challenge_research_ids") or [], [])
            self.assertEqual(after_by_id[sup_id]["status"], "superseded")

    def test_all_hypotheses_refuted_and_pure_exploration_never_compile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, _files = _build_fixture_repo(troot)

            def _superseded_state(conclusion: str, target_updates: dict | None = None) -> tuple[dict, str]:
                st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
                hyp = de.record_contribution(
                    st,
                    kind="hypothesis",
                    content="queue retries inside core",
                    raw_quote="推测重试队列在 core 内",
                    contributor="alice",
                    target_ids=["comp:core"],
                )
                rid = de.register_research(
                    st,
                    topic="verify queue",
                    question="Is queue in core?",
                    target_ids=["comp:core"],
                )["research_id"]
                de.record_counter_evidence(
                    st,
                    rid,
                    claim="no queue in core",
                    evidence="src/core.py:1",
                    refutes_hypothesis=True,
                    target_ids=["comp:core"],
                )
                de.collect_research(st, rid, findings=["no queue"], conclusion=conclusion)
                de.merge_research(
                    st,
                    rid,
                    resolution="supersede_hypothesis",
                    target_updates=target_updates,
                )
                return st, hyp["contribution_id"]

            # 1. All hypotheses superseded + negative non-empty conclusion -> EXPLORATION_REQUIRED.
            st_neg, neg_hid = _superseded_state("原假设不成立，无需变更")
            self.assertEqual(st_neg["contributions"][0]["status"], "superseded")
            self.assertEqual(st_neg["contributions"][0]["contribution_id"], neg_hid)
            out_neg = de.derive_actions(base, st_neg)
            self.assertEqual(out_neg["state"], "EXPLORATION_REQUIRED")
            self.assertIs(out_neg["ready_to_compile"], False)

            # 2. All hypotheses superseded + general non-empty conclusion (no target_updates, no delta) -> EXPLORATION_REQUIRED.
            st_gen, _ = _superseded_state("按事件去重")
            out_gen = de.derive_actions(base, st_gen)
            self.assertEqual(out_gen["state"], "EXPLORATION_REQUIRED")
            self.assertIs(out_gen["ready_to_compile"], False)

            # 3. integrate with refuting counter-evidence (not dismissed) and no target_updates -> cannot compile.
            #    (a) With no active hypothesis remaining, exercises _has_positive_research_conclusion directly.
            st_int_no_hyp = copy.deepcopy(st_gen)
            r_ref_int = de.register_research(
                st_int_no_hyp,
                topic="verify dedup claim",
                question="Does replay already dedup?",
                target_ids=["comp:core"],
            )
            de.record_counter_evidence(
                st_int_no_hyp,
                r_ref_int["research_id"],
                claim="duplicate event applied twice",
                evidence="trace:dup-1",
                refutes_hypothesis=True,
                target_ids=["comp:core"],
            )
            de.collect_research(st_int_no_hyp, r_ref_int["research_id"], findings=["double apply"], conclusion="按事件去重")
            de.merge_research(st_int_no_hyp, r_ref_int["research_id"], resolution="integrate")
            out_int_no_hyp = de.derive_actions(base, st_int_no_hyp)
            self.assertEqual(out_int_no_hyp["state"], "EXPLORATION_REQUIRED")
            self.assertIs(out_int_no_hyp["ready_to_compile"], False)

            #    (b) With an active hypothesis challenged, blocks on CHALLENGED_HYPOTHESIS_UNRESOLVED.
            st_int_active = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            de.record_contribution(
                st_int_active,
                kind="hypothesis",
                content="dedup exists",
                raw_quote="假设已有去重",
                contributor="alice",
                target_ids=["comp:core"],
            )
            r_act = de.register_research(st_int_active, topic="check dedup", question="Is dedup active?", target_ids=["comp:core"])
            de.record_counter_evidence(
                st_int_active,
                r_act["research_id"],
                claim="no dedup found",
                evidence="src/core.py:1",
                refutes_hypothesis=True,
                target_ids=["comp:core"],
            )
            de.collect_research(st_int_active, r_act["research_id"], findings=["missing dedup"], conclusion="按事件去重")
            de.merge_research(st_int_active, r_act["research_id"], resolution="integrate")
            out_int_active = de.derive_actions(base, st_int_active)
            self.assertEqual(out_int_active["state"], "CHALLENGED_HYPOTHESIS_UNRESOLVED")
            self.assertIs(out_int_active["ready_to_compile"], False)

            # 4. Contrast: valid target_updates, valid non-empty candidate delta, or dismissed CE with positive conclusion -> READY_TO_COMPILE.
            st_tu, _ = _superseded_state("原假设不成立，无需变更", target_updates={"comp:core": {"role": "dedup by event id"}})
            out_tu = de.derive_actions(base, st_tu)
            self.assertEqual(out_tu["state"], "READY_TO_COMPILE")
            self.assertIs(out_tu["ready_to_compile"], True)

            cand_fix = _make_modify_delta(base_rev, "cand-fix", "comp:core", "Core loop with event dedup")
            st_delta = copy.deepcopy(st_neg)
            st_delta["alternatives"]["cand-fix"] = cand_fix
            st_delta["selected_candidate"] = "cand-fix"
            out_delta = de.derive_actions(base, st_delta)
            self.assertEqual(out_delta["state"], "READY_TO_COMPILE")
            self.assertIs(out_delta["ready_to_compile"], True)

            st_dismiss = copy.deepcopy(st_gen)
            r_dis = de.register_research(st_dismiss, topic="recheck replay", question="Was trace stale?", target_ids=["comp:core"])
            de.record_counter_evidence(
                st_dismiss,
                r_dis["research_id"],
                claim="apparent double apply",
                evidence="trace:stale",
                refutes_hypothesis=True,
                target_ids=["comp:core"],
            )
            de.collect_research(st_dismiss, r_dis["research_id"], findings=["stale trace"], conclusion="按事件去重")
            de.merge_research(st_dismiss, r_dis["research_id"], resolution="dismiss_counter_evidence", note="verified false positive")
            out_dismiss = de.derive_actions(base, st_dismiss)
            self.assertEqual(out_dismiss["state"], "READY_TO_COMPILE")
            self.assertIs(out_dismiss["ready_to_compile"], True)

            # 5. Pure exploration (exploration_only) never compiles, even with hypothesis and non-empty candidate delta.
            exp_st = de.init_collaboration(base, mode="exploration_only", request_text="理解 core 调用链", contributor="alice")
            de.record_contribution(
                exp_st,
                kind="hypothesis",
                content="caller forwards errors directly",
                raw_quote="推测 caller 直接透传错误",
                contributor="alice",
                target_ids=["comp:caller"],
                critical=False,
            )
            out_exp_hyp = de.derive_actions(base, exp_st)
            self.assertEqual(out_exp_hyp["state"], "EXPLORATION_REQUIRED")
            self.assertIs(out_exp_hyp["ready_to_compile"], False)
            self.assertEqual(out_exp_hyp["next_actions"][0]["action"], "continue_exploration")

            exp_st_delta = copy.deepcopy(exp_st)
            cand_exp = _make_modify_delta(base_rev, "cand-exp", "comp:core", "Attempted delta in exploration mode")
            exp_st_delta["alternatives"]["cand-exp"] = cand_exp
            exp_st_delta["selected_candidate"] = "cand-exp"
            out_exp_delta = de.derive_actions(base, exp_st_delta)
            self.assertEqual(out_exp_delta["state"], "EXPLORATION_REQUIRED")
            self.assertIs(out_exp_delta["ready_to_compile"], False)

            de.record_contribution(
                exp_st_delta,
                kind="fact",
                content="caller directly invokes core.run",
                raw_quote="已核实 caller 直接调用 core.run",
                contributor="agent",
                source_kind="code",
                target_ids=["comp:caller"],
            )
            out_exp_fact = de.derive_actions(base, exp_st_delta)
            self.assertEqual(out_exp_fact["state"], "EXPLORATION_COMPLETE")
            self.assertIs(out_exp_fact["ready_to_compile"], False)
            self.assertEqual(out_exp_fact["next_actions"][0]["action"], "deliver_exploration_report")
            self.assertIs(out_exp_fact["next_actions"][0]["blocking"], False)

            exp_res_st = copy.deepcopy(exp_st)
            exp_res_st["alternatives"]["cand-exp"] = cand_exp
            exp_res_st["selected_candidate"] = "cand-exp"
            er = de.register_research(exp_res_st, topic="trace caller", question="What does caller return?", target_ids=["comp:caller"])
            de.collect_research(exp_res_st, er["research_id"], findings=["returns core.run()"], conclusion="direct return")
            de.merge_research(exp_res_st, er["research_id"], resolution="integrate")
            out_exp_merged = de.derive_actions(base, exp_res_st)
            self.assertEqual(out_exp_merged["state"], "EXPLORATION_COMPLETE")
            self.assertIs(out_exp_merged["ready_to_compile"], False)
            self.assertEqual(out_exp_merged["next_actions"][0]["action"], "deliver_exploration_report")

    def test_candidate_scoped_blocking_feedback_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, _files = _build_fixture_repo(troot)
            change_dir = troot / "changes" / "chg-fb-scope"

            cand_a = _make_modify_delta(base_rev, "cand-a", "comp:core", "Core role alpha")
            cand_b = _make_modify_delta(base_rev, "cand-b", "comp:other", "Other role beta")
            st = de.init_collaboration(
                base,
                change="chg-fb-scope",
                mode="full_proposal",
                candidate_deltas={"cand-a": cand_a, "cand-b": cand_b},
                contributor="alice",
            )
            st["selected_candidate"] = "cand-a"
            de.save_collaboration_state(change_dir, st)

            # Both candidates start ready before feedback.
            for cid in ("cand-a", "cand-b"):
                base_ready = de.evaluate_change_readiness(base, st, change_dir=change_dir, candidate_id=cid)
                self.assertEqual(base_ready["state"], "READY_TO_COMPILE")
                self.assertIs(base_ready["ready_to_compile"], True)
                self.assertEqual(base_ready["blocking_questions"], [])

            # Blocking annotate feedback scoped to cand-a blocks cand-a only, never cand-b.
            fb_a = de.record_review_feedback(
                change_dir,
                object_id="comp:core",
                base_revision=base_rev,
                action="annotate",
                raw_quote="cand-a 的 core 设计需补充重试上限",
                contributor="alice",
                payload={"blocking": True, "review_candidate_id": "cand-a"},
            )
            fb_a_id = fb_a["feedback"]["feedback_id"]
            self.assertEqual(fb_a["feedback"]["review_candidate_id"], "cand-a")

            st_after_a = de.load_collaboration_state(change_dir)
            r_b = de.evaluate_change_readiness(base, st_after_a, change_dir=change_dir, candidate_id="cand-b")
            self.assertEqual(r_b["state"], "READY_TO_COMPILE")
            self.assertIs(r_b["ready_to_compile"], True)
            self.assertEqual(r_b["blocking_questions"], [])

            st_for_b = copy.deepcopy(st_after_a)
            st_for_b["selected_candidate"] = "cand-b"
            d_b = de.derive_actions(base, st_for_b)
            self.assertEqual(d_b["state"], "READY_TO_COMPILE")
            self.assertIs(d_b["ready_to_compile"], True)
            self.assertEqual(d_b["blocking_questions"], [])

            r_a = de.evaluate_change_readiness(base, st_after_a, change_dir=change_dir, candidate_id="cand-a")
            self.assertEqual(r_a["state"], "WAITING_DECISION")
            self.assertIs(r_a["ready_to_compile"], False)
            self.assertEqual(len(r_a["blocking_questions"]), 1)
            self.assertEqual(r_a["blocking_questions"][0]["kind"], "review_feedback")
            self.assertEqual(r_a["blocking_questions"][0]["feedback_id"], fb_a_id)
            self.assertEqual(r_a["blocking_questions"][0]["candidate_ids"], ["cand-a"])
            self.assertEqual(r_a["blocking_questions"][0]["target_ids"], ["comp:core"])

            # Global blocking feedback (review_candidate_id="") blocks both cand-a and cand-b.
            fb_global = de.record_review_feedback(
                change_dir,
                object_id="comp:caller",
                base_revision=base_rev,
                action="annotate",
                raw_quote="所有方案都必须核对 caller 兼容性",
                contributor="alice",
                payload={"blocking": True, "review_candidate_id": ""},
            )
            fb_global_id = fb_global["feedback"]["feedback_id"]
            self.assertEqual(fb_global["feedback"]["review_candidate_id"], "")

            st_after_global = de.load_collaboration_state(change_dir)
            r_a_global = de.evaluate_change_readiness(base, st_after_global, change_dir=change_dir, candidate_id="cand-a")
            self.assertEqual(r_a_global["state"], "WAITING_DECISION")
            self.assertIs(r_a_global["ready_to_compile"], False)
            self.assertEqual([q["feedback_id"] for q in r_a_global["blocking_questions"]], [fb_a_id, fb_global_id])

            r_b_global = de.evaluate_change_readiness(base, st_after_global, change_dir=change_dir, candidate_id="cand-b")
            self.assertEqual(r_b_global["state"], "WAITING_DECISION")
            self.assertIs(r_b_global["ready_to_compile"], False)
            self.assertEqual([q["feedback_id"] for q in r_b_global["blocking_questions"]], [fb_global_id])
            self.assertEqual(r_b_global["blocking_questions"][0]["candidate_ids"], [])
            self.assertEqual(r_b_global["blocking_questions"][0]["target_ids"], ["comp:caller"])

    def test_inherited_context_confirm_metadata_and_budget_bool_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)

            # Cluster 1: malformed entries and distinct unexecuted command/test predicates.
            mutated_base = copy.deepcopy(base)
            mutated_base["decisions"].extend([
                "bad-decision",
                {"title": "no-id-decision", "high_risk": True},
                {"id": "", "title": "empty-id-decision", "invalidated_if": ["schema drift"]},
            ])
            mutated_base["evidence"].extend([
                "bad-evidence",
                {"evidence_type": "command", "status": "inferred", "verification_kind": "command_declared"},
                {"id": "", "evidence_type": "test", "status": "inferred", "verification_kind": ""},
                {
                    "id": "ev:cmd-decl-verified",
                    "kind": "evidence",
                    "evidence_type": "source",
                    "status": "verified",
                    "verification_kind": "command_declared",
                    "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
                },
                {
                    "id": "ev:test-stale-empty-vk",
                    "kind": "evidence",
                    "evidence_type": "test",
                    "status": "stale",
                    "verification_kind": "",
                    "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
                },
                {
                    "id": "ev:cmd-inferred-empty-vk",
                    "kind": "evidence",
                    "evidence_type": "command",
                    "status": "inferred",
                    "verification_kind": "",
                    "provenance": {"source_kind": "human", "contributor": "alice", "origin": "test"},
                },
                {
                    "id": "ev:test-verified-empty-vk",
                    "kind": "evidence",
                    "evidence_type": "test",
                    "status": "verified",
                    "verification_kind": "",
                    "provenance": {"source_kind": "code", "contributor": "alice", "origin": "test"},
                },
                {
                    "id": "ev:file-stale-empty-vk",
                    "kind": "evidence",
                    "evidence_type": "file",
                    "status": "stale",
                    "verification_kind": "",
                    "provenance": {"source_kind": "code", "contributor": "alice", "origin": "test"},
                },
            ])
            st = de.init_collaboration(mutated_base, change="chg-edge", mode="rough_idea", contributor="alice")
            inherited = st["inherited_context"]
            self.assertEqual(
                {d["id"] for d in inherited["decisions_with_invalidation_guards"]},
                {"ADR-HIGH", "ADR-GUARD"},
            )
            self.assertEqual(
                inherited["unexecuted_command_evidence_ids"],
                [
                    "ev:cmd-decl-verified",
                    "ev:cmd-declared",
                    "ev:cmd-inferred-empty-vk",
                    "ev:test-stale-empty-vk",
                    "ev:test-unverified",
                ],
            )

            # Cluster 2: confirm_target propagates metadata and includes review_candidate_id only when non-empty.
            conf_global = de.confirm_target(
                st,
                target_id="comp:core",
                content={"role": "v1"},
                contributor="alice",
                raw_quote="确认全局 core 设计",
                candidate_id="",
            )
            contrib_by_id = {c["contribution_id"]: c for c in st["contributions"]}
            meta_global = contrib_by_id[conf_global["contribution_id"]]["metadata"]
            self.assertEqual(meta_global["entry_kind"], "confirmation")
            self.assertEqual(meta_global["content_sha256"], conf_global["content_sha256"])
            self.assertNotIn("review_candidate_id", meta_global)

            conf_scoped = de.confirm_target(
                st,
                target_id="comp:core",
                content={"role": "v2"},
                contributor="alice",
                raw_quote="确认 cand-a 的 core 设计",
                candidate_id="cand-a",
            )
            contrib_by_id = {c["contribution_id"]: c for c in st["contributions"]}
            meta_scoped = contrib_by_id[conf_scoped["contribution_id"]]["metadata"]
            self.assertEqual(meta_scoped["entry_kind"], "confirmation")
            self.assertEqual(meta_scoped["content_sha256"], conf_scoped["content_sha256"])
            self.assertEqual(meta_scoped["review_candidate_id"], "cand-a")

            # Cluster 3: reject boolean and invalid numeric values in research budget validation.
            with self.assertRaises(de.CollaborationError) as ctx_reg:
                de.register_research(
                    st,
                    topic="bool budget",
                    question="Check bool rejection",
                    budget={"max_steps": True},
                )
            self.assertEqual(ctx_reg.exception.code, "invalid_budget")

            res = de.register_research(st, topic="valid task", question="Trace core path", target_ids=["comp:core"])
            rid = res["research_id"]
            for bad_kwargs in (
                {"add_steps": True},
                {"add_seconds": False},
                {"add_tokens": True},
                {"add_steps": -1},
                {"add_seconds": float("inf")},
                {"add_tokens": float("nan")},
                {"add_steps": "2"},
            ):
                with self.assertRaises(de.CollaborationError) as ctx_ext:
                    de.extend_research_budget(st, rid, reason="need more", **bad_kwargs)
                self.assertEqual(ctx_ext.exception.code, "invalid_budget_delta")

            extended = de.extend_research_budget(
                st,
                rid,
                add_steps=2,
                add_seconds=5.0,
                add_tokens=50,
                reason="need deeper trace",
            )
            self.assertEqual(extended["budget"]["max_steps"], res["budget"]["max_steps"] + 2)
            self.assertEqual(extended["budget"]["max_seconds"], res["budget"]["max_seconds"] + 5.0)
            self.assertEqual(extended["budget"]["max_tokens"], 50)

    def test_refutation_scoping_merge_resolutions_and_tradeoff_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)

            # Malformed contributions/confirmations, non-hypothesis, stale confirmation, and suggested_hypothesis_ids dedup.
            st = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            h_a = de.record_contribution(
                st,
                kind="hypothesis",
                content={"note": "retry-race in core"},
                raw_quote="core 可能有重试竞态",
                contributor="alice",
                target_ids=["comp:core"],
            )
            h_b = de.record_contribution(
                st,
                kind="hypothesis",
                content={"note": "other path"},
                raw_quote="other 路径假设",
                contributor="alice",
                target_ids=["comp:other"],
            )
            fact_core = de.record_contribution(
                st,
                kind="fact",
                content="core runs loop",
                raw_quote="core 运行循环",
                contributor="alice",
                target_ids=["comp:core"],
            )
            conf_old = de.confirm_target(
                st,
                target_id="comp:core",
                content="old",
                contributor="alice",
                raw_quote="确认旧版 core",
            )
            conf_valid = de.confirm_target(
                st,
                target_id="comp:core",
                content="new",
                contributor="alice",
                raw_quote="确认新版 core",
            )
            self.assertEqual(st["confirmations"][0]["confirmation_id"], conf_old["confirmation_id"])
            self.assertEqual(st["confirmations"][0]["status"], "superseded")

            # Inject malformed entries and duplicate/empty hypothesis ids matching counter_hypothesis.
            st["contributions"].extend([
                "bad-contrib",
                {"contribution_id": "", "kind": "hypothesis", "content": "retry-race empty", "target_ids": []},
                {"contribution_id": "hyp-dup", "kind": "hypothesis", "content": "retry-race dup 1", "target_ids": []},
                {"contribution_id": "hyp-dup", "kind": "hypothesis", "content": "retry-race dup 2", "target_ids": []},
            ])
            st["confirmations"].append("bad-conf")

            r_sug = de.register_research(
                st,
                topic="check race",
                question="Does retry-race happen?",
                target_ids=["comp:core"],
                counter_hypothesis="retry-race",
            )
            ce_sug = de.record_counter_evidence(
                st,
                r_sug["research_id"],
                claim="observed race on core",
                evidence=["trace:1"],
                refutes_hypothesis=True,
                target_ids=["comp:core"],
            )
            self.assertEqual(ce_sug["suggested_hypothesis_ids"], [h_a["contribution_id"], "hyp-dup"])
            by_cid = {
                c["contribution_id"]: c
                for c in st["contributions"]
                if isinstance(c, dict) and c.get("contribution_id")
            }
            self.assertFalse(by_cid[fact_core["contribution_id"]].get("challenged_by_counter_evidence", False))
            conf_by_id = {c["confirmation_id"]: c for c in st["confirmations"] if isinstance(c, dict)}
            self.assertFalse(conf_by_id[conf_old["confirmation_id"]].get("challenged_by_counter_evidence", False))
            self.assertTrue(conf_by_id[conf_valid["confirmation_id"]].get("challenged_by_counter_evidence", False))

            # Mixed counter-evidence on unscoped task: only refuting & unscoped CE applies on merge binding.
            st_mix = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            ha_mix = de.record_contribution(
                st_mix, kind="hypothesis", content="alpha", raw_quote="假设 alpha", contributor="alice", target_ids=["comp:core"],
            )
            hb_mix = de.record_contribution(
                st_mix, kind="hypothesis", content="beta", raw_quote="假设 beta", contributor="alice", target_ids=["comp:other"],
            )
            r_mix = de.register_research(st_mix, topic="mixed ce", question="Mixed scoping")
            rmid = r_mix["research_id"]
            de.record_counter_evidence(
                st_mix, rmid, claim="non-refuting note", evidence=["log:1"], refutes_hypothesis=False, target_ids=["comp:core"],
            )
            for t in st_mix["research"]:
                if t["research_id"] == rmid:
                    t.setdefault("counter_evidence", []).append({
                        "counter_evidence_id": f"{rmid}-ce-unscoped-note",
                        "research_id": rmid,
                        "claim": "unscoped non-refuting note",
                        "evidence": [],
                        "refutes_hypothesis": False,
                        "unscoped": True,
                    })
            de.record_counter_evidence(
                st_mix, rmid, claim="scoped to beta", evidence=["log:2"], refutes_hypothesis=True, hypothesis_ids=[hb_mix["contribution_id"]],
            )
            ce_unscoped_ref = de.record_counter_evidence(
                st_mix, rmid, claim="unscoped refutation", evidence=["log:3"], refutes_hypothesis=True,
            )
            de.collect_research(st_mix, rmid, findings=["done"], conclusion="bind unscoped")
            de.merge_research(st_mix, rmid, resolution="integrate", affected_hypothesis_ids=[ha_mix["contribution_id"]])
            mix_by_id = {c["contribution_id"]: c for c in st_mix["contributions"]}
            self.assertEqual(
                mix_by_id[ha_mix["contribution_id"]]["challenge_evidence_ids"],
                [ce_unscoped_ref["counter_evidence_id"]],
            )

            # supersede_hypothesis: skip already superseded/unchallenged; match by_this, by_hyp, and by_target.
            st_sup = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            h_sup_done = de.record_contribution(st_sup, kind="hypothesis", content="done", raw_quote="已淘汰", contributor="alice", target_ids=["comp:core"])
            h_unchall = de.record_contribution(st_sup, kind="hypothesis", content="clean", raw_quote="未质疑", contributor="alice", target_ids=["comp:core"])
            h_by_this = de.record_contribution(st_sup, kind="hypothesis", content="this", raw_quote="本研究质疑", contributor="alice", target_ids=["comp:other"])
            h_by_hyp = de.record_contribution(st_sup, kind="hypothesis", content="explicit", raw_quote="显式指定", contributor="alice", target_ids=["comp:caller"])
            h_same_target_unlisted = de.record_contribution(st_sup, kind="hypothesis", content="same target", raw_quote="同目标未指定", contributor="alice", target_ids=["comp:caller"])
            h_target_match = de.record_contribution(st_sup, kind="hypothesis", content="target hit", raw_quote="目标命中", contributor="alice", target_ids=["comp:core"])
            h_target_miss = de.record_contribution(st_sup, kind="hypothesis", content="target miss", raw_quote="目标未命中", contributor="alice", target_ids=["comp:other"])

            r_sup1 = de.register_research(st_sup, topic="sup1", question="Supersede explicit", target_ids=["comp:caller"])
            for c in st_sup["contributions"]:
                cid = c["contribution_id"]
                if cid == h_sup_done["contribution_id"]:
                    c["status"] = "superseded"
                    c["challenged_by_counter_evidence"] = True
                    c["challenge_research_ids"] = [r_sup1["research_id"]]
                elif cid == h_by_this["contribution_id"]:
                    c["challenged_by_counter_evidence"] = True
                    c["challenge_research_ids"] = [r_sup1["research_id"]]
                elif cid in (
                    h_by_hyp["contribution_id"],
                    h_same_target_unlisted["contribution_id"],
                    h_target_match["contribution_id"],
                    h_target_miss["contribution_id"],
                ):
                    c["challenged_by_counter_evidence"] = True
                    c["challenge_research_ids"] = ["other-res"]

            de.record_counter_evidence(st_sup, r_sup1["research_id"], claim="refute", evidence=["e:1"], refutes_hypothesis=True, hypothesis_ids=[h_by_hyp["contribution_id"]])
            # Keep h_by_hyp purely matched via by_hyp (not by_this) to kill by_hyp mutants independently.
            for c in st_sup["contributions"]:
                if c["contribution_id"] == h_by_hyp["contribution_id"]:
                    c["challenge_research_ids"] = ["other-res"]
            de.collect_research(st_sup, r_sup1["research_id"], findings=["f"], conclusion="superseded")
            m_sup1 = de.merge_research(
                st_sup,
                r_sup1["research_id"],
                resolution="supersede_hypothesis",
                affected_hypothesis_ids=[h_unchall["contribution_id"], h_by_hyp["contribution_id"]],
            )
            self.assertEqual(
                set(m_sup1["merge_record"]["superseded_hypothesis_ids"]),
                {h_by_this["contribution_id"], h_by_hyp["contribution_id"]},
            )

            st_sup2 = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            h_target_match2 = de.record_contribution(st_sup2, kind="hypothesis", content="target hit", raw_quote="目标命中", contributor="alice", target_ids=["comp:core"])
            h_target_miss2 = de.record_contribution(st_sup2, kind="hypothesis", content="target miss", raw_quote="目标未命中", contributor="alice", target_ids=["comp:other"])
            for c in st_sup2["contributions"]:
                c["challenged_by_counter_evidence"] = True
                c["challenge_research_ids"] = ["other-res"]
            r_sup2 = de.register_research(st_sup2, topic="sup2", question="Supersede by target", target_ids=["comp:core"])
            de.record_counter_evidence(st_sup2, r_sup2["research_id"], claim="refute core", evidence=["e:2"], refutes_hypothesis=True, target_ids=["comp:core"])
            # Keep h_target_match2 purely matched via by_target (not by_this) to kill by_target mutants independently.
            for c in st_sup2["contributions"]:
                if c["contribution_id"] == h_target_match2["contribution_id"]:
                    c["challenge_research_ids"] = ["other-res"]
            de.collect_research(st_sup2, r_sup2["research_id"], findings=["f"], conclusion="superseded core")
            m_sup2 = de.merge_research(st_sup2, r_sup2["research_id"], resolution="supersede_hypothesis")
            self.assertEqual(m_sup2["merge_record"]["superseded_hypothesis_ids"], [h_target_match2["contribution_id"]])
            self.assertNotIn(h_target_miss2["contribution_id"], m_sup2["merge_record"]["superseded_hypothesis_ids"])

            # dismiss_counter_evidence: preserve challenged flag while other evidence/research remain; record note & ce count.
            st_dis = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            h_both = de.record_contribution(st_dis, kind="hypothesis", content="both", raw_quote="双质疑", contributor="alice", target_ids=["comp:core"])
            h_ev_only = de.record_contribution(st_dis, kind="hypothesis", content="ev", raw_quote="余证据", contributor="alice", target_ids=["comp:core"])
            h_rid_only = de.record_contribution(st_dis, kind="hypothesis", content="rid", raw_quote="余研究", contributor="alice", target_ids=["comp:core"])
            h_only_r1 = de.record_contribution(st_dis, kind="hypothesis", content="r1", raw_quote="仅 r1", contributor="alice", target_ids=["comp:core"])
            h_clean = de.record_contribution(st_dis, kind="hypothesis", content="clean", raw_quote="无质疑", contributor="alice", target_ids=["comp:other"])
            conf_dual = de.confirm_target(st_dis, target_id="comp:core", content="c1", contributor="alice", raw_quote="确认 core")
            st_dis["contributions"].append("bad-entry")

            r1 = de.register_research(st_dis, topic="r1", question="Check r1", target_ids=["comp:core"])
            r2 = de.register_research(st_dis, topic="r2", question="Check r2", target_ids=["comp:core"])
            ce1 = de.record_counter_evidence(st_dis, r1["research_id"], claim="c1", evidence=["e:1"], refutes_hypothesis=True, target_ids=["comp:core"])
            de.record_counter_evidence(st_dis, r1["research_id"], claim="note", evidence=["e:note"], refutes_hypothesis=False, target_ids=["comp:core"])
            ce2 = de.record_counter_evidence(st_dis, r2["research_id"], claim="c2", evidence=["e:2"], refutes_hypothesis=True, target_ids=["comp:core"])

            dis_by_id = {c["contribution_id"]: c for c in st_dis["contributions"] if isinstance(c, dict)}
            dis_by_id[h_ev_only["contribution_id"]]["challenge_evidence_ids"] = [ce1["counter_evidence_id"], "ce-still-open"]
            dis_by_id[h_ev_only["contribution_id"]]["challenge_research_ids"] = [r1["research_id"]]
            dis_by_id[h_rid_only["contribution_id"]]["challenge_evidence_ids"] = [ce1["counter_evidence_id"]]
            dis_by_id[h_rid_only["contribution_id"]]["challenge_research_ids"] = [r1["research_id"], r2["research_id"]]
            dis_by_id[h_only_r1["contribution_id"]]["challenge_evidence_ids"] = [ce1["counter_evidence_id"]]
            dis_by_id[h_only_r1["contribution_id"]]["challenge_research_ids"] = [r1["research_id"]]

            de.collect_research(st_dis, r1["research_id"], findings=["dismissable"], conclusion="false alarm")
            merged_dis = de.merge_research(
                st_dis,
                r1["research_id"],
                resolution="dismiss_counter_evidence",
                note="valid rationale",
            )
            self.assertEqual(merged_dis["merge_record"]["note"], "valid rationale")
            self.assertEqual(merged_dis["merge_record"]["counter_evidence_count"], 2)
            self.assertTrue(dis_by_id[h_both["contribution_id"]]["challenged_by_counter_evidence"])
            self.assertEqual(dis_by_id[h_both["contribution_id"]]["challenge_research_ids"], [r2["research_id"]])
            self.assertEqual(dis_by_id[h_both["contribution_id"]]["challenge_evidence_ids"], [ce2["counter_evidence_id"]])
            self.assertTrue(dis_by_id[h_ev_only["contribution_id"]]["challenged_by_counter_evidence"])
            self.assertEqual(dis_by_id[h_ev_only["contribution_id"]]["challenge_evidence_ids"], ["ce-still-open"])
            self.assertEqual(dis_by_id[h_ev_only["contribution_id"]]["challenge_research_ids"], [])
            self.assertTrue(dis_by_id[h_rid_only["contribution_id"]]["challenged_by_counter_evidence"])
            self.assertEqual(dis_by_id[h_rid_only["contribution_id"]]["challenge_evidence_ids"], [])
            self.assertEqual(dis_by_id[h_rid_only["contribution_id"]]["challenge_research_ids"], [r2["research_id"]])
            self.assertFalse(dis_by_id[h_only_r1["contribution_id"]]["challenged_by_counter_evidence"])
            self.assertFalse(dis_by_id[h_clean["contribution_id"]].get("challenged_by_counter_evidence", False))
            self.assertTrue(st_dis["confirmations"][0]["challenged_by_counter_evidence"])
            self.assertEqual(st_dis["confirmations"][0]["confirmation_id"], conf_dual["confirmation_id"])

            # register_tradeoff preserves deep copy of self_resolvable_check (and None when omitted).
            check_obj = {"checked": True, "reason": "human taste"}
            td_with_check = de.register_tradeoff(
                st_dis,
                tradeoff_id="td-check",
                title="Taste decision",
                background="needs human preference",
                options=[{"id": "a", "label": "A"}],
                verifiability="code_verifiable",
                blocking=True,
                self_resolvable_check=check_obj,
            )
            check_obj["reason"] = "mutated"
            self.assertEqual(td_with_check["self_resolvable_check"], {"checked": True, "reason": "human taste"})
            self.assertEqual(st_dis["tradeoffs"][0]["self_resolvable_check"], {"checked": True, "reason": "human taste"})
            td_none = de.register_tradeoff(
                st_dis,
                tradeoff_id="td-none",
                title="Plain choice",
                background="human choice",
                options=[{"id": "a", "label": "A"}],
                verifiability="human_preference_only",
            )
            self.assertIsNone(td_none["self_resolvable_check"])

    def test_candidate_eval_and_derive_actions_edge_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, _files = _build_fixture_repo(troot)

            # _candidate_has_nonempty_delta via diff.changed_ids.
            st_diff = de.init_collaboration(base, mode="full_proposal", contributor="alice")
            out_changed = de.derive_actions(base, st_diff, candidates={"cand-diff": {"diff": {"changed_ids": ["comp:core"]}}})
            self.assertEqual(out_changed["state"], "READY_TO_COMPILE")
            out_empty_diff = de.derive_actions(base, st_diff, candidates={"cand-diff": {"diff": {"changed_ids": []}}})
            self.assertEqual(out_empty_diff["state"], "TARGET_DELTA_REQUIRED")

            # Confirmation evaluation loop: skip malformed/superseded/empty cid/tid; respect (cid, tid) and tid overrides;
            # evaluate stale base_revision with strict_base_revision=False; catch broken candidate DeltaError.
            st_conf = de.init_collaboration(base, mode="full_proposal", contributor="alice")
            cand_stale = _make_modify_delta("rev-old-mismatch", "cand-stale", "comp:core", "updated-from-stale")
            de.confirm_target(
                st_conf,
                target_id="comp:core",
                content={"role": "original-role"},
                contributor="alice",
                raw_quote="确认旧角色",
                candidate_id="cand-stale",
            )
            st_conf["confirmations"].extend([
                "bad-conf",
                {"confirmation_id": "conf-sup", "target_id": "comp:core", "review_candidate_id": "cand-stale", "status": "superseded", "content_sha256": "deadbeef"},
                {"confirmation_id": "conf-no-cid", "target_id": "comp:core", "review_candidate_id": "", "status": "valid", "content_sha256": de.compute_content_sha256({"role": "original-role"})},
                {"confirmation_id": "conf-no-tid", "target_id": "", "review_candidate_id": "cand-stale", "status": "valid", "content_sha256": "deadbeef"},
            ])
            out_pair_override = de.derive_actions(
                base,
                st_conf,
                candidates={"cand-stale": cand_stale},
                current_contents={("cand-stale", "comp:core"): {"role": "original-role"}},
            )
            self.assertEqual(out_pair_override["stale_confirmations"], [])

            out_tid_override = de.derive_actions(
                base,
                st_conf,
                candidates={"cand-stale": cand_stale},
                current_contents={"comp:core": {"role": "original-role"}},
            )
            self.assertEqual(out_tid_override["stale_confirmations"], [])

            out_eval_stale = de.derive_actions(base, st_conf, candidates={"cand-stale": cand_stale})
            self.assertEqual(len(out_eval_stale["stale_confirmations"]), 1)
            self.assertEqual(out_eval_stale["stale_confirmations"][0]["review_candidate_id"], "cand-stale")
            self.assertEqual(out_eval_stale["stale_confirmations"][0]["status"], "stale_content")
            reconf_actions = [a for a in out_eval_stale["next_actions"] if a["action"] == "reconfirm_target"]
            self.assertEqual(reconf_actions[0]["review_candidate_id"], "cand-stale")
            self.assertIs(reconf_actions[0]["blocking"], True)

            st_broken = de.init_collaboration(base, mode="full_proposal", contributor="alice")
            de.confirm_target(
                st_broken,
                target_id="comp:core",
                content={"role": "original-role"},
                contributor="alice",
                raw_quote="确认破损候选",
                candidate_id="cand-broken",
            )
            cand_broken = _make_modify_delta(base_rev, "cand-broken", "comp:missing", "bad")
            out_broken = de.derive_actions(base, st_broken, candidates={"cand-broken": cand_broken})
            self.assertTrue(any(c.get("code") == "invalid_candidate" for c in out_broken["conflicts"]))
            self.assertEqual(out_broken["stale_confirmations"], [])

            # Legacy drift_report (without has_blocking_drift) & new-style drift_report counts + summary.
            st_ready = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={"cand-a": _make_modify_delta(base_rev, "cand-a", "comp:core", "new")},
                contributor="alice",
            )
            out_legacy_drift = de.derive_actions(
                base,
                st_ready,
                drift_report={"has_drift": True, "findings": [{"id": "f1"}]},
            )
            self.assertEqual(out_legacy_drift["state"], "DRIFT_REVIEW_REQUIRED")
            self.assertEqual(out_legacy_drift["next_actions"][0]["action"], "review_drift")
            self.assertEqual(out_legacy_drift["next_actions"][0]["findings_count"], 1)
            self.assertTrue(isinstance(out_legacy_drift["summary"], str) and bool(out_legacy_drift["summary"]))

            out_no_legacy_drift = de.derive_actions(
                base,
                st_ready,
                drift_report={"has_drift": False, "findings": [{"id": "ignored"}]},
            )
            self.assertEqual(out_no_legacy_drift["state"], "READY_TO_COMPILE")

            out_new_drift = de.derive_actions(
                base,
                st_ready,
                drift_report={
                    "has_blocking_drift": True,
                    "blocking_findings": [{"id": "b1"}, {"id": "b2"}],
                    "background_findings": [{"id": "bg1"}],
                },
            )
            self.assertEqual(out_new_drift["next_actions"][0]["findings_count"], 2)
            self.assertEqual(out_new_drift["non_blocking_warnings"], [{"id": "bg1"}])

            # fuse_halted retains challenged_hypotheses list; non-halted sets blocking=True on challenged action.
            st_ch = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            hyp = de.record_contribution(st_ch, kind="hypothesis", content="h1", raw_quote="假设", contributor="alice", target_ids=["comp:core"])
            r_ch = de.register_research(st_ch, topic="ch", question="Refute h1", target_ids=["comp:core"])
            de.record_counter_evidence(st_ch, r_ch["research_id"], claim="bad", evidence=["e:1"], refutes_hypothesis=True, hypothesis_ids=[hyp["contribution_id"]])
            out_halted = de.derive_actions(base, st_ch, fuse_halted=True)
            self.assertEqual(out_halted["state"], "FUSE_HALTED")
            self.assertIsInstance(out_halted["challenged_hypotheses"], list)
            self.assertEqual(len(out_halted["challenged_hypotheses"]), 1)
            out_unhalted = de.derive_actions(base, st_ch)
            ch_action = [a for a in out_unhalted["next_actions"] if a["action"] == "resolve_challenged_hypothesis"][0]
            self.assertIs(ch_action["blocking"], True)

            # All three WAITING_DECISION blocking_questions action names & summary.
            st_wait = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={
                    "cand-a": _make_modify_delta(base_rev, "cand-a", "comp:core", "alpha"),
                    "cand-b": _make_modify_delta(base_rev, "cand-b", "comp:other", "beta"),
                },
                contributor="alice",
            )
            de.register_tradeoff(
                st_wait,
                tradeoff_id="td-wait",
                title="Pick style",
                background="human taste",
                options=[{"id": "x", "label": "X"}],
                verifiability="human_preference_only",
                blocking=True,
                candidate_ids=["cand-a"],
            )
            st_wait["review_feedback"].append({
                "feedback_id": "fb-1",
                "object_id": "comp:core",
                "action": "annotate",
                "raw_quote": "请确认边界",
                "blocking": True,
                "lifecycle_status": "open",
            })
            out_wait = de.derive_actions(base, st_wait)
            self.assertEqual(out_wait["state"], "WAITING_DECISION")
            self.assertTrue(isinstance(out_wait["summary"], str) and bool(out_wait["summary"]))
            by_action = {a["action"]: a for a in out_wait["next_actions"]}
            for name in ("ask_blocking_tradeoff", "select_candidate", "resolve_review_feedback"):
                self.assertIn(name, by_action)
                self.assertIs(by_action[name]["blocking"], True)

            # Blocking research sets blocking=True and produces non-empty summary.
            st_res = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            de.register_research(st_res, topic="blk", question="Blocking trace", independent=False)
            out_res = de.derive_actions(base, st_res)
            self.assertEqual(out_res["state"], "RESEARCH_IN_PROGRESS")
            self.assertTrue(isinstance(out_res["summary"], str) and bool(out_res["summary"]))
            self.assertIs(out_res["next_actions"][0]["blocking"], True)

            # continue_exploration and establish_positive_goal are inserted at index 0 ahead of independent_actions.
            st_exp = de.init_collaboration(base, mode="exploration_only", contributor="alice")
            de.register_research(st_exp, topic="bg", question="Background exploration", independent=True)
            out_exp = de.derive_actions(base, st_exp)
            self.assertEqual(out_exp["state"], "EXPLORATION_REQUIRED")
            self.assertEqual(out_exp["next_actions"][0]["action"], "continue_exploration")
            self.assertIs(out_exp["next_actions"][0]["blocking"], True)
            self.assertEqual(out_exp["next_actions"][1]["action"], "continue_research")

            st_goal = de.init_collaboration(base, mode="rough_idea", contributor="alice")
            de.register_research(st_goal, topic="bg", question="Background check", independent=True)
            out_goal = de.derive_actions(base, st_goal)
            self.assertEqual(out_goal["state"], "EXPLORATION_REQUIRED")
            self.assertEqual(out_goal["next_actions"][0]["action"], "establish_positive_goal")
            self.assertIs(out_goal["next_actions"][0]["blocking"], True)
            self.assertEqual(out_goal["next_actions"][1]["action"], "continue_research")

    def test_effective_candidates_and_readiness_scoping_edges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, base_rev, files = _build_fixture_repo(troot)
            orig_other = files["other"].read_text(encoding="utf-8")

            # delta.json matching candidates/<cid>.json: identical -> no conflict; different -> conflict.
            cdir_same = troot / "changes" / "chg-same"
            cand_x = _make_modify_delta(base_rev, "cand-x", "comp:core", "role-x")
            cand_x_path = cdir_same / "model" / "candidates" / "cand-x.json"
            delta_path = cdir_same / "model" / "delta.json"
            cand_x_path.parent.mkdir(parents=True, exist_ok=True)
            cand_x_path.write_text(json.dumps(cand_x), encoding="utf-8")
            delta_path.write_text(json.dumps(cand_x), encoding="utf-8")
            eff_same, conf_same = de.load_effective_candidates(cdir_same, {})
            self.assertEqual(conf_same, [])
            self.assertIn("cand-x", eff_same)

            cand_x_diff = _make_modify_delta(base_rev, "cand-x", "comp:core", "role-y")
            delta_path.write_text(json.dumps(cand_x_diff), encoding="utf-8")
            _eff_diff, conf_diff = de.load_effective_candidates(cdir_same, {})
            self.assertEqual(len(conf_diff), 1)
            self.assertEqual(conf_diff[0]["code"], "candidate_source_mismatch")

            # delta.json without candidate_id maps to "default" only when both collab_alts and disk_cands are empty.
            cdir_anon = troot / "changes" / "chg-anon"
            anon_delta = _make_modify_delta(base_rev, "", "comp:core", "role-anon")
            anon_path = cdir_anon / "model" / "delta.json"
            anon_path.parent.mkdir(parents=True, exist_ok=True)
            anon_path.write_text(json.dumps(anon_delta), encoding="utf-8")

            eff_both_empty, _ = de.load_effective_candidates(cdir_anon, {"alternatives": {}})
            self.assertIn("default", eff_both_empty)
            eff_collab_only, _ = de.load_effective_candidates(cdir_anon, {"alternatives": {"alt-1": cand_x}})
            self.assertNotIn("default", eff_collab_only)
            cand_disk = cdir_anon / "model" / "candidates" / "disk-1.json"
            cand_disk.parent.mkdir(parents=True, exist_ok=True)
            cand_disk.write_text(json.dumps(cand_x), encoding="utf-8")
            eff_disk_only, _ = de.load_effective_candidates(cdir_anon, {"alternatives": {}})
            self.assertNotIn("default", eff_disk_only)

            # evaluate_change_readiness with collab_state=None: empty change_dir initializes; persisted dir loads.
            empty_cdir = troot / "changes" / "chg-empty"
            empty_cdir.mkdir(parents=True, exist_ok=True)
            r_init = de.evaluate_change_readiness(base, None, change_dir=empty_cdir)
            self.assertEqual(r_init["state"], "EXPLORATION_REQUIRED")
            self.assertIs(r_init["ready_to_compile"], False)

            saved_st = de.init_collaboration(
                base,
                change="chg-saved",
                mode="full_proposal",
                candidate_deltas={"cand-core": _make_modify_delta(base_rev, "cand-core", "comp:core", "core-new")},
                contributor="alice",
            )
            saved_cdir = troot / "changes" / "chg-saved"
            de.save_collaboration_state(saved_cdir, saved_st)
            r_loaded = de.evaluate_change_readiness(base, None, change_dir=saved_cdir)
            self.assertEqual(r_loaded["state"], "READY_TO_COMPILE")

            # Drift impact scoping when selected_candidate is None (union of all candidates) vs selected.
            dual_st = de.init_collaboration(
                base,
                mode="full_proposal",
                candidate_deltas={
                    "cand-core": _make_modify_delta(base_rev, "cand-core", "comp:core", "core-new"),
                    "cand-other": _make_modify_delta(base_rev, "cand-other", "comp:other", "other-new"),
                },
                contributor="alice",
            )
            files["other"].write_text("def helper():\n    return 999\n", encoding="utf-8")
            try:
                r_unselected = de.evaluate_change_readiness(base, dual_st, root=troot)
                self.assertTrue(r_unselected["drift_report"]["has_blocking_drift"])
                r_selected = de.evaluate_change_readiness(base, dual_st, root=troot, candidate_id="cand-core")
                self.assertFalse(r_selected["drift_report"]["has_blocking_drift"])
            finally:
                files["other"].write_text(orig_other, encoding="utf-8")

    def test_intent_classification_and_knowledge_gap_ranking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp).resolve()
            base, _rev, _files = _build_fixture_repo(troot)

            # Intent classification branches including long proposal (>500 chars), understanding, question, and default 0.6.
            c_prop = de.classify_entry_intent("请帮我做一次 RFC 方案审计")
            self.assertEqual(c_prop["intent"], "full_proposal_audit")
            self.assertEqual(c_prop["confidence"], 0.9)
            self.assertTrue(any(r.startswith("proposal_keywords:") for r in c_prop["reasons"]))

            c_long = de.classify_entry_intent("背景说明。" * 120)
            self.assertEqual(c_long["intent"], "full_proposal_audit")
            self.assertEqual(c_long["confidence"], 0.7)
            self.assertIn("long_proposal_text", c_long["reasons"])
            self.assertFalse(any(r.startswith("proposal_keywords:") for r in c_long["reasons"]))

            c_und = de.classify_entry_intent("architecture overview walkthrough")
            self.assertEqual(c_und["intent"], "project_understanding")
            self.assertEqual(c_und["confidence"], 0.8)

            c_q = de.classify_entry_intent("这样可以吗？")
            self.assertEqual(c_q["intent"], "project_understanding")
            self.assertEqual(c_q["confidence"], 0.7)
            self.assertIn("question_utterance", c_q["reasons"])

            c_def = de.classify_entry_intent("优化一下导出体验")
            self.assertEqual(c_def["intent"], "rough_capability")
            self.assertEqual(c_def["confidence"], 0.6)
            self.assertEqual(c_def["reasons"], ["default_rough_capability"])

            # rank_knowledge_gaps scoring, filtering, inherited_context vs base_model fallback, and tradeoffs.
            st = {
                "contributions": [
                    "bad-contrib",
                    {
                        "contribution_id": "h-code",
                        "kind": "hypothesis",
                        "content": "code check",
                        "target_ids": ["comp:core"],
                        "status": "active",
                        "metadata": {"verifiability": "code_verifiable"},
                    },
                    {
                        "contribution_id": "h-exp",
                        "kind": "hypothesis",
                        "content": "exp check",
                        "target_ids": ["comp:core"],
                        "status": "active",
                        "metadata": {"verifiability": "experiment_verifiable"},
                    },
                    {
                        "contribution_id": "h-human-high",
                        "kind": "hypothesis",
                        "content": "human high",
                        "target_ids": ["comp:core"],
                        "status": "active",
                        "metadata": {"verifiability": "human_preference_only"},
                    },
                    {
                        "contribution_id": "h-human-low",
                        "kind": "hypothesis",
                        "content": "human low",
                        "target_ids": [],
                        "status": "active",
                        "metadata": {"verifiability": "human_preference_only"},
                    },
                    {
                        "contribution_id": "h-sup",
                        "kind": "hypothesis",
                        "content": "superseded",
                        "target_ids": ["comp:core"],
                        "status": "superseded",
                    },
                    {
                        "contribution_id": "h-ver-top",
                        "kind": "hypothesis",
                        "content": "verified top",
                        "target_ids": ["comp:core"],
                        "status": "active",
                        "verified_by_evidence_ids": ["ev:core"],
                    },
                    {
                        "contribution_id": "h-ver-meta",
                        "kind": "hypothesis",
                        "content": "verified meta",
                        "target_ids": ["comp:core"],
                        "status": "active",
                        "metadata": {"verified_by_evidence_ids": ["ev:core"]},
                    },
                    {
                        "contribution_id": "q-open",
                        "kind": "question",
                        "content": "what about timeouts?",
                        "target_ids": ["comp:caller"],
                        "status": "active",
                        "metadata": {"decision_impact": "low", "verifiability": "code_verifiable"},
                    },
                ],
                "inherited_context": {
                    "unknown_scopes": [{"scope": "inherited/only", "reason": "from state"}],
                    "decisions_with_invalidation_guards": [{"id": "ADR-INH", "title": "Inherited guard", "high_risk": True}],
                },
                "tradeoffs": [
                    "bad-td",
                    {"tradeoff_id": "td-resolved", "title": "Done", "status": "resolved", "blocking": True},
                    {"tradeoff_id": "td-open", "title": "Open choice", "status": "open", "blocking": True, "verifiability": "human_preference_only"},
                ],
            }
            gaps_inh = {g["gap_id"]: g for g in de.rank_knowledge_gaps(base, st)}
            self.assertEqual(gaps_inh["hyp:h-code"]["score"], 120)
            self.assertEqual(gaps_inh["hyp:h-code"]["route"], "SUBAGENT_MODEL_RESEARCH")
            self.assertEqual(gaps_inh["hyp:h-exp"]["score"], 115)
            self.assertEqual(gaps_inh["hyp:h-exp"]["route"], "SUBAGENT_MODEL_RESEARCH")
            self.assertEqual(gaps_inh["hyp:h-human-high"]["score"], 110)
            self.assertEqual(gaps_inh["hyp:h-human-high"]["route"], "HUMAN_DECISION_PROMPT")
            self.assertEqual(gaps_inh["hyp:h-human-low"]["score"], 10)
            self.assertEqual(gaps_inh["hyp:h-human-low"]["route"], "DEFER_NON_BLOCKING")
            self.assertNotIn("hyp:h-sup", gaps_inh)
            self.assertNotIn("hyp:h-ver-top", gaps_inh)
            self.assertNotIn("hyp:h-ver-meta", gaps_inh)
            self.assertEqual(gaps_inh["q:q-open"]["source"], "open_question")
            self.assertIn("unknown:0:inherited/only", gaps_inh)
            self.assertNotIn("unknown:0:legacy/auth", gaps_inh)
            self.assertIn("decision_risk:ADR-INH", gaps_inh)
            self.assertNotIn("decision_risk:ADR-HIGH", gaps_inh)
            self.assertIn("tradeoff:td-open", gaps_inh)
            self.assertNotIn("tradeoff:td-resolved", gaps_inh)

            # Without inherited_context, falls back to base_model (and handles base_model=None cleanly).
            gaps_fb = {g["gap_id"]: g for g in de.rank_knowledge_gaps(base, {})}
            self.assertIn("unknown:0:legacy/auth", gaps_fb)
            self.assertIn("decision_risk:ADR-HIGH", gaps_fb)
            self.assertIn("decision_risk:ADR-GUARD", gaps_fb)
            self.assertNotIn("decision_risk:ADR-SAFE", gaps_fb)
            self.assertEqual(de.rank_knowledge_gaps(None, {}), [])  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
