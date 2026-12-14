"""plan_ir 单元测试与全规则单触发负例集。"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import plan_ir  # noqa: E402
from tests.test_osmp_direct import sample_plan_dict  # noqa: E402


def _valid_plan():
    return copy.deepcopy(sample_plan_dict())


def _strip_optional_defaults(plan_dict):
    stripped = copy.deepcopy(plan_dict)
    for c in stripped["contracts"]:
        for key in ("witness", "require", "forbid"):
            c.pop(key, None)
    for dom in stripped["domains"]:
        if not dom.get("depends_on"):
            dom.pop("depends_on", None)
        for lf in dom["leaves"]:
            if not lf.get("depends_on"):
                lf.pop("depends_on", None)
    return stripped


class TestPlanIR(unittest.TestCase):
    def test_load_and_validate_json_and_yaml_equivalence(self):
        base = _valid_plan()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir(parents=True)
            # 注释中提及 mock 但未实际导入使用，应放行
            (root / "tests" / "test_demo_symptom.py").write_text(
                'import unittest\n"""symptom doc mentioning mock is harmless"""\n'
                "# no mock used here\n"
                "class TestDemoSymptom(unittest.TestCase):\n"
                "    def test_reload_keeps_blob(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )

            json_dir = root / "openspec" / "changes" / "json-only"
            yaml_dir = root / "openspec" / "changes" / "yaml-only"
            both_dir = root / "openspec" / "changes" / "both"
            json_dir.mkdir(parents=True)
            yaml_dir.mkdir(parents=True)
            both_dir.mkdir(parents=True)

            (json_dir / "plan.json").write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
            sparse = _strip_optional_defaults(base)
            (yaml_dir / "plan.yaml").write_text(yaml.safe_dump(sparse, allow_unicode=True, sort_keys=False), encoding="utf-8")
            (both_dir / "plan.json").write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
            (both_dir / "plan.yaml").write_text(yaml.safe_dump(sparse, allow_unicode=True, sort_keys=False), encoding="utf-8")

            p_json = plan_ir.load_plan(json_dir)
            p_yaml = plan_ir.load_plan(yaml_dir)
            p_both = plan_ir.load_plan(both_dir)
            self.assertEqual(p_json, p_yaml)
            self.assertEqual(p_json, p_both)

            h_json = plan_ir.semantic_hash(p_json)
            h_yaml = plan_ir.semantic_hash(p_yaml)
            self.assertEqual(h_json, h_yaml)
            self.assertEqual(len(h_json), 64)

            # 非契约字段 design_notes 变更不影响哈希
            notes_changed = copy.deepcopy(p_json)
            notes_changed["domains"][0]["design_notes"] = "仅注释变更"
            self.assertEqual(plan_ir.semantic_hash(notes_changed), h_json)

            # 锁定契约面变更必改哈希
            for mutator in (
                lambda p: p["contracts"][0].__setitem__("then", "篡改契约后置"),
                lambda p: p["architecture"]["forbidden_edges"][0].__setitem__("reason", "篡改禁止边"),
                lambda p: p["symptom"]["user_quotes"][0].__setitem__("quote", "篡改症状原话"),
            ):
                mutated = copy.deepcopy(p_json)
                mutator(mutated)
                self.assertNotEqual(plan_ir.semantic_hash(mutated), h_json)

            rc, lines = plan_ir.validate_plan(p_yaml, change_dir=yaml_dir)
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertIn("[plan:校验通过]", "\n".join(lines))

    def test_load_errors_and_zero_dep_json(self):
        base = _valid_plan()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_dir = root / "empty"
            empty_dir.mkdir()
            with self.assertRaises(FileNotFoundError):
                plan_ir.load_plan(empty_dir)

            # 阻止 yaml 导入时 plan.json 依然零依赖可用，plan.yaml 明确报 plan:yaml缺依赖
            json_file = root / "plan.json"
            yaml_file = root / "plan.yaml"
            json_file.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
            yaml_file.write_text(yaml.safe_dump(base, allow_unicode=True), encoding="utf-8")
            saved_yaml = sys.modules.get("yaml")
            sys.modules["yaml"] = None
            try:
                loaded = plan_ir.load_plan(json_file)
                self.assertEqual(loaded["change"], "demo-flow")
                with self.assertRaises(ImportError) as ctx:
                    plan_ir.load_plan(yaml_file)
                self.assertIn("plan:yaml缺依赖", str(ctx.exception))
            finally:
                if saved_yaml is not None:
                    sys.modules["yaml"] = saved_yaml
                else:
                    sys.modules.pop("yaml", None)

            # 双写不一致抛 ValueError
            bad_yaml = copy.deepcopy(base)
            bad_yaml["contracts"][0]["then"] = "不一致版本"
            yaml_file.write_text(yaml.safe_dump(bad_yaml, allow_unicode=True), encoding="utf-8")
            with self.assertRaises(ValueError):
                plan_ir.load_plan(root)

    def test_leaf_graph_and_cli(self):
        plan = _valid_plan()
        plan["domains"][1]["depends_on"] = ["01-core#01.1"]
        plan["domains"][0]["leaves"][1]["depends_on"] = ["01.1"]
        graph = plan_ir.leaf_graph(plan)
        self.assertEqual(graph["01-core#01.1"], set())
        self.assertEqual(graph["01-core#01.2"], {"01-core#01.1"})
        self.assertEqual(graph["02-guard#02.1"], {"01-core#01.1"})
        self.assertEqual(graph["02-guard#02.2"], {"01-core#01.1", "01-core#01.2", "02-guard#02.1"})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = root / "openspec" / "changes" / "demo-flow"
            cdir.mkdir(parents=True)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            p_hash = subprocess.run(
                [sys.executable, str(SCRIPTS / "plan_ir.py"), "hash", str(cdir)],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(p_hash.stdout.strip(), plan_ir.semantic_hash(plan))

            p_val = subprocess.run(
                [sys.executable, str(SCRIPTS / "plan_ir.py"), "validate", str(cdir), "--repo", str(root)],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("[plan:校验通过]", p_val.stdout)

    def test_rejects_missing_top_level_section(self):
        bad = _valid_plan()
        del bad["why"]
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:顶层缺段]", "\n".join(lines))

    def test_rejects_unnegated_must_answer_no(self):
        bad = _valid_plan()
        bad["symptom"]["must_answer_no"]["answer"] = "可能会保留兜底引擎"
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:必答一问未否定]", "\n".join(lines))

    def test_rejects_mocked_symptom_anchor(self):
        plan = _valid_plan()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir(parents=True)
            cdir = root / "openspec" / "changes" / "demo-flow"
            cdir.mkdir(parents=True)
            (root / "tests" / "test_demo_symptom.py").write_text(
                "import unittest\nfrom unittest.mock import patch\n"
                "class TestDemoSymptom(unittest.TestCase):\n"
                "    def test_reload_keeps_blob(self):\n"
                "        with patch('pkg.blob.BlobView'):\n"
                "            self.assertTrue(True)\n",
                encoding="utf-8",
            )
            rc, lines = plan_ir.validate_plan(plan, change_dir=cdir)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:症状锚含mock]", "\n".join(lines))

    def test_rejects_missing_leaf_fields(self):
        bad = _valid_plan()
        bad["domains"][0]["leaves"][0]["touches"] = []
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:叶字段缺失]", "\n".join(lines))

    def test_rejects_orphan_leaf_without_symptom(self):
        bad = _valid_plan()
        bad["domains"][0]["leaves"][0]["symptom_ids"] = []
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:叶缺症状溯源]", "\n".join(lines))

    def test_rejects_mismatched_pos_neg_anchors(self):
        bad = _valid_plan()
        bad["domains"][0]["leaves"][0]["anchors"]["neg"] = ["test_missing_from_verify"]
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:三锚不一致]", "\n".join(lines))

    def test_rejects_malformed_consumer_anchor(self):
        bad = _valid_plan()
        bad["domains"][0]["leaves"][0]["anchors"]["consumer"] = "pkg/blob.py"
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:消费者锚格式]", "\n".join(lines))

    def test_rejects_test_consumer_anchor(self):
        bad = _valid_plan()
        bad["domains"][0]["leaves"][0]["anchors"]["consumer"] = "tests/test_demo_symptom.py#TestDemoSymptom"
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:消费者锚指向测试]", "\n".join(lines))

    def test_rejects_test_consumer_and_mocked_symptom_anchor(self):
        bad_consumer = _valid_plan()
        bad_consumer["domains"][0]["leaves"][0]["anchors"]["consumer"] = "tests/test_port.py#TestPort"
        rc1, lines1 = plan_ir.validate_plan(bad_consumer)
        self.assertNotEqual(rc1, 0)
        self.assertIn("[plan:消费者锚指向测试]", "\n".join(lines1))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir(parents=True)
            (root / "tests" / "test_demo_symptom.py").write_text(
                "import unittest\nfrom unittest import mock\n",
                encoding="utf-8",
            )
            rc2, lines2 = plan_ir.validate_plan(_valid_plan(), repo_root=root)
            self.assertNotEqual(rc2, 0)
            self.assertIn("[plan:症状锚含mock]", "\n".join(lines2))

    def test_rejects_invalid_contract_fields(self):
        bad = _valid_plan()
        bad["contracts"][0]["witness"] = "bogus"
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:契约字段非法]", "\n".join(lines))

    def test_rejects_missing_dependency_target(self):
        bad = _valid_plan()
        bad["domains"][1]["leaves"][1]["depends_on"] = ["01-core#99.9"]
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:依赖目标缺失]", "\n".join(lines))

    def test_rejects_dependency_cycle(self):
        bad = _valid_plan()
        bad["domains"][0]["leaves"][1]["depends_on"] = ["02-guard#02.2"]
        rc, lines = plan_ir.validate_plan(bad)
        self.assertNotEqual(rc, 0)
        self.assertIn("[plan:依赖成环]", "\n".join(lines))
        self.assertIn("01-core#01.2", "\n".join(lines))
        self.assertIn("02-guard#02.2", "\n".join(lines))

    def test_validates_v2_arch_ownership_core_logic_and_derives_checkpoints(self):
        plan = _valid_plan()
        rc, lines = plan_ir.validate_plan(plan)
        self.assertEqual(rc, 0, "\n".join(lines))
        checkpoints = plan_ir.derive_review_checkpoints(plan)
        self.assertGreaterEqual(len(checkpoints), 5)
        cats = {cp["category"] for cp in checkpoints}
        self.assertTrue({"adr", "state_ownership", "breaking_port", "sequence_fork", "state_machine"}.issubset(cats), cats)
        ack = plan_ir.review_ack_digest(plan)
        self.assertRegex(ack, r"^[0-9a-f]{8,64}$")

        # v2 核心段变更必联动 semantic_hash 与 review_ack_digest
        mutated = copy.deepcopy(plan)
        mutated["adrs"][0]["decision"] = "修改后的决策"
        self.assertNotEqual(plan_ir.semantic_hash(mutated), plan_ir.semantic_hash(plan))
        self.assertNotEqual(plan_ir.review_ack_digest(mutated), ack)

    def test_derives_human_readable_checkpoints_and_diagram_review_units(self):
        plan = _valid_plan()
        self.assertTrue(hasattr(plan_ir, "derive_review_units"), "plan_ir 缺少 derive_review_units")

        checkpoints = plan_ir.derive_review_checkpoints(plan)
        units = plan_ir.derive_review_units(plan)

        self.assertIsInstance(units, list)
        self.assertEqual([u["kind"] for u in units], ["adr", "architecture", "sequence", "state_machine"])

        str_fields = ("unit_id", "kind", "view_id", "target_id", "title", "impact_hint")
        list_fields = ("checkpoint_ids", "checkpoints", "leaves")
        for u in units:
            for key in str_fields:
                self.assertIn(key, u)
                self.assertIsInstance(u[key], str)
                self.assertTrue(u[key].strip(), key)
            self.assertIn("high_risk", u)
            self.assertIsInstance(u["high_risk"], bool)
            for key in list_fields:
                self.assertIn(key, u)
                self.assertIsInstance(u[key], list)
                self.assertGreater(len(u[key]), 0, key)
            self.assertEqual(u["checkpoint_ids"], [c["id"] for c in u["checkpoints"]])

        unit_by_id = {u["unit_id"]: u for u in units}
        self.assertEqual(len(unit_by_id), len(units))
        self.assertEqual(unit_by_id["unit:adr:ADR-1"]["view_id"], "view-review")
        self.assertEqual(unit_by_id["unit:adr:ADR-1"]["target_id"], "adr-ADR-1")
        self.assertIs(unit_by_id["unit:adr:ADR-1"]["high_risk"], True)
        self.assertEqual(unit_by_id["unit:architecture:diff"]["view_id"], "view-architecture")
        self.assertEqual(unit_by_id["unit:architecture:diff"]["target_id"], "arch-svg")
        self.assertIs(unit_by_id["unit:architecture:diff"]["high_risk"], True)
        self.assertEqual(unit_by_id["unit:sequence:SEQ-RELOAD-BLOB"]["view_id"], "view-logic")
        self.assertEqual(unit_by_id["unit:sequence:SEQ-RELOAD-BLOB"]["target_id"], "seq-SEQ-RELOAD-BLOB")
        self.assertIs(unit_by_id["unit:sequence:SEQ-RELOAD-BLOB"]["high_risk"], False)
        self.assertEqual(unit_by_id["unit:state_machine:SM-PORT-STATE"]["view_id"], "view-logic")
        self.assertEqual(unit_by_id["unit:state_machine:SM-PORT-STATE"]["target_id"], "sm-SM-PORT-STATE")
        self.assertIs(unit_by_id["unit:state_machine:SM-PORT-STATE"]["high_risk"], True)

        for cp in checkpoints:
            self.assertIn("unit_id", cp)
            self.assertIn(cp["unit_id"], unit_by_id)
            self.assertIn(cp["id"], unit_by_id[cp["unit_id"]]["checkpoint_ids"])

        disjoint_total = sum(len(u["checkpoint_ids"]) for u in units)
        union_ids = {cid for u in units for cid in u["checkpoint_ids"]}
        self.assertEqual(disjoint_total, len(union_ids))
        self.assertEqual(union_ids, {cp["id"] for cp in checkpoints})

        banned_tokens = (
            "owner=",
            "derived_from=",
            "invalidated_by=",
            "rebuilt_by=",
            "failure_post(disk=",
            "signature=",
            "symbols=",
            "event=",
        )
        for cp in checkpoints:
            for field in ("title", "detail"):
                for tok in banned_tokens:
                    self.assertNotIn(tok, cp[field])
        for u in units:
            for field in ("title", "impact_hint"):
                for tok in banned_tokens:
                    self.assertNotIn(tok, u[field])

        non_breaking = copy.deepcopy(plan)
        for mod in non_breaking["architecture"]["modules"]:
            for port in mod["ports"]:
                port["breaking"] = False
        nb_units = {u["unit_id"]: u for u in plan_ir.derive_review_units(non_breaking)}
        self.assertIs(nb_units["unit:architecture:diff"]["high_risk"], False)

        leaf_empty = copy.deepcopy(plan)
        leaf_empty["adrs"][0]["leaves"] = []
        le_units = {u["unit_id"]: u for u in plan_ir.derive_review_units(leaf_empty)}
        self.assertEqual(le_units["unit:adr:ADR-1"]["leaves"], ["-"])

        base_ack = plan_ir.review_ack_digest(plan)

        mut_port = copy.deepcopy(plan)
        mut_port["architecture"]["modules"][0]["ports"][0]["signature"] += " / clear()"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_port), base_ack)

        mut_edge = copy.deepcopy(plan)
        mut_edge["architecture"]["edges"][0]["reason"] += "（补充边界）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_edge), base_ack)

        mut_state = copy.deepcopy(plan)
        mut_state["architecture"]["state_ownership"][1]["rebuilt_by"] += "（实时委托）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_state), base_ack)

        mut_seq = copy.deepcopy(plan)
        mut_seq["core_logic"]["sequences"][0]["fork"]["branch_after"][0]["action"] += "（校验一致性）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_seq), base_ack)

        mut_sm = copy.deepcopy(plan)
        mut_sm["core_logic"]["state_machines"][0]["transitions"][0]["failure_post"]["retry"] += "（重跑恢复）"
        self.assertNotEqual(plan_ir.review_ack_digest(mut_sm), base_ack)

    def test_rejects_deprecated_v1_dataflow_or_allow_edges(self):
        with self.subTest("top_dataflow"):
            bad = _valid_plan()
            bad["dataflow"] = {"before": ["old"], "after": ["new"]}
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:废弃字段残留]", "\n".join(lines))
        with self.subTest("allow_edges"):
            bad = _valid_plan()
            bad["architecture"]["allow_edges"] = [{"from": "blob", "to": "port", "reason": "v1"}]
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:废弃字段残留]", "\n".join(lines))

    def test_rejects_invalid_architecture_delta(self):
        with self.subTest("missing_rejected_alternatives"):
            bad = _valid_plan()
            bad["adrs"][0]["rejected_alternatives"] = []
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:架构增量非法]", "\n".join(lines))
        with self.subTest("projection_missing_invalidated_by"):
            bad = _valid_plan()
            bad["architecture"]["state_ownership"][1]["invalidated_by"] = "-"
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:架构增量非法]", "\n".join(lines))
        with self.subTest("forbidden_conflicts_active_edge"):
            bad = _valid_plan()
            bad["architecture"]["forbidden_edges"].append({"from": "blob", "to": "port", "reason": "冲突"})
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:架构增量非法]", "\n".join(lines))
        with self.subTest("empty_port_symbols"):
            bad = _valid_plan()
            bad["architecture"]["modules"][0]["ports"][0]["symbols"] = []
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:架构增量非法]", "\n".join(lines))

    def test_rejects_missing_core_logic_formal_model(self):
        with self.subTest("empty_both"):
            bad = _valid_plan()
            bad["core_logic"] = {"sequences": [], "state_machines": []}
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:核心逻辑建模缺失]", "\n".join(lines))
        with self.subTest("missing_failure_post_retry"):
            bad = _valid_plan()
            bad["core_logic"]["state_machines"][0]["transitions"][0]["failure_post"]["retry"] = "-"
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:核心逻辑建模缺失]", "\n".join(lines))
        with self.subTest("empty_fork_branch"):
            bad = _valid_plan()
            bad["core_logic"]["sequences"][0]["fork"]["branch_after"] = []
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:核心逻辑建模缺失]", "\n".join(lines))

    def test_rejects_delta_without_leaf_refinement_mapping(self):
        with self.subTest("unmapped_edge"):
            bad = _valid_plan()
            bad["architecture"]["edges"][0]["leaves"] = []
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:增量缺叶映射]", "\n".join(lines))
        with self.subTest("unmapped_transition"):
            bad = _valid_plan()
            bad["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = []
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:增量缺叶映射]", "\n".join(lines))
        with self.subTest("unknown_leaf_in_adr"):
            bad = _valid_plan()
            bad["adrs"][0]["leaves"] = ["01-core#99.9"]
            rc, lines = plan_ir.validate_plan(bad)
            self.assertNotEqual(rc, 0)
            self.assertIn("[plan:增量缺叶映射]", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
