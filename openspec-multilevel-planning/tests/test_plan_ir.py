"""plan_ir 单元测试与全规则单触发负例集。"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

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
            p_json = plan_ir.load_plan(json_dir)
            h_json = plan_ir.semantic_hash(p_json)
            self.assertEqual(len(h_json), 64)

            if yaml is not None:
                sparse = _strip_optional_defaults(base)
                (yaml_dir / "plan.yaml").write_text(yaml.safe_dump(sparse, allow_unicode=True, sort_keys=False), encoding="utf-8")
                (both_dir / "plan.json").write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
                (both_dir / "plan.yaml").write_text(yaml.safe_dump(sparse, allow_unicode=True, sort_keys=False), encoding="utf-8")

                p_yaml = plan_ir.load_plan(yaml_dir)
                p_both = plan_ir.load_plan(both_dir)
                self.assertEqual(p_json, p_yaml)
                self.assertEqual(p_json, p_both)

                h_yaml = plan_ir.semantic_hash(p_yaml)
                self.assertEqual(h_json, h_yaml)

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

            if yaml is not None:
                rc, lines = plan_ir.validate_plan(p_yaml, change_dir=yaml_dir)
            else:
                rc, lines = plan_ir.validate_plan(p_json, change_dir=json_dir)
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

            # 阻止 yaml 导入时 plan.json 与 plan.yaml 均走零依赖解析器可用，非法 YAML 明确抛 ValueError
            json_file = root / "plan.json"
            yaml_file = root / "plan.yaml"
            bad_yaml_syntax = root / "bad_syntax.yaml"
            json_file.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
            if yaml is not None:
                yaml_file.write_text(yaml.safe_dump(base, allow_unicode=True), encoding="utf-8")
            else:
                yaml_file.write_text("change: demo-flow\n", encoding="utf-8")
            bad_yaml_syntax.write_text("change: [unclosed\n", encoding="utf-8")
            saved_yaml = sys.modules.get("yaml")
            sys.modules["yaml"] = None
            try:
                loaded = plan_ir.load_plan(json_file)
                self.assertEqual(loaded["change"], "demo-flow")
                loaded_yaml = plan_ir.load_plan(yaml_file)
                self.assertEqual(loaded_yaml["change"], "demo-flow")
                with self.assertRaises(ValueError):
                    plan_ir.load_plan(bad_yaml_syntax)
            finally:
                if saved_yaml is not None:
                    sys.modules["yaml"] = saved_yaml
                else:
                    sys.modules.pop("yaml", None)

            if yaml is not None:
                # 双写不一致抛 ValueError
                bad_yaml = copy.deepcopy(base)
                bad_yaml["contracts"][0]["then"] = "不一致版本"
                yaml_file.write_text(yaml.safe_dump(bad_yaml, allow_unicode=True), encoding="utf-8")
                with self.assertRaises(ValueError):
                    plan_ir.load_plan(root)

    def test_yaml_subset_rejects_trailing_and_supports_nested(self):
        saved_yaml = sys.modules.get("yaml")
        sys.modules["yaml"] = None
        try:
            nested_doc = (
                "---\n"
                "change: demo-nested\n"
                "domains:\n"
                "- id: 01-core\n"
                "  leaves:\n"
                "    - id: \"01.1\"\n"
                "      meta:\n"
                "        tags: [alpha, beta]\n"
                "        flow_map: {k1: v1, k2: [1, 2]}\n"
                "      desc: |\n"
                "        first line\n"
                "        ---\n"
                "        ...\n"
                "        last line\n"
                "    - id: \"01.2\"\n"
                "      items:\n"
                "      - x\n"
                "      - y\n"
                "      done: true\n"
                "matrix:\n"
                "  -\n"
                "    - 1\n"
                "    - 2\n"
                "  -\n"
                "    a: 3\n"
                "    b: 4\n"
                "... # end of doc\n"
                "# trailing comment\n"
            )
            parsed = plan_ir.safe_load_yaml(nested_doc)
            self.assertEqual(parsed["change"], "demo-nested")
            self.assertEqual(parsed["domains"][0]["leaves"][0]["meta"], {"tags": ["alpha", "beta"], "flow_map": {"k1": "v1", "k2": [1, 2]}})
            self.assertEqual(parsed["domains"][0]["leaves"][0]["desc"], "first line\n---\n...\nlast line\n")
            self.assertEqual(parsed["domains"][0]["leaves"][1]["items"], ["x", "y"])
            self.assertIs(parsed["domains"][0]["leaves"][1]["done"], True)
            self.assertEqual(parsed["matrix"], [[1, 2], {"a": 3, "b": 4}])

            self.assertIsNone(plan_ir.safe_load_yaml(""))
            self.assertIsNone(plan_ir.safe_load_yaml("---\n...\n"))
            self.assertEqual(plan_ir.safe_load_yaml("  a: 1\n  b:\n    - x\n"), {"a": 1, "b": ["x"]})
            self.assertEqual(plan_ir.safe_load_yaml("a: 1\nb: 2\n"), {"a": 1, "b": 2})

            invalid_cases = {
                "mapping_followed_by_seq": "a: 1\n- b\n",
                "nested_mapping_followed_by_top_seq": "a:\n  b: 1\n- c\n",
                "seq_followed_by_mapping": "- a\n- b\nextra: 1\n",
                "scalar_followed_by_line": "scalar\ntrailing\n",
                "scalar_followed_by_mapping": "scalar\nkey: val\n",
                "indented_root_then_dedent": "  a: 1\nb: 2\n",
                "multi_doc_without_end": "a: 1\n---\nb: 2\n",
                "multi_doc_with_end": "a: 1\n...\n---\nb: 2\n",
                "trailing_doc_start": "a: 1\n---\n",
                "content_after_doc_end": "a: 1\n...\nextra: 2\n",
                "empty_doc_end_with_tail": "---\n...\nextra\n",
                "double_doc_end": "---\n...\n...\n",
                "nested_mapping_with_seq": "a:\n  b: 1\n  - c\n",
                "nested_seq_with_mapping": "items:\n  - a: 1\n  bad: 2\n",
                "bare_dash_multiline_scalar": "-\n  foo\n  bar\n",
                "flow_mapping_tail": "{a: 1}\nb: 2\n",
                "flow_seq_tail": "[1, 2]\n[3, 4]\n",
                "indented_doc_end": "  a: 1\n  ...\n  b: 2\n",
                "missing_colon": "a: 1\nno_colon\n",
                "tab_indent": "a:\n\tb: 1\n",
            }
            for name, bad_yaml in invalid_cases.items():
                with self.subTest(case=name):
                    with self.assertRaises(ValueError, msg=f"应拒绝非法 YAML: {name}"):
                        plan_ir.safe_load_yaml(bad_yaml)
        finally:
            if saved_yaml is not None:
                sys.modules["yaml"] = saved_yaml
            else:
                sys.modules.pop("yaml", None)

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

    def _init_git_fixture(self, repo: Path) -> str:
        env = {
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        repo.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, env=env)
        (repo / "src").mkdir(parents=True, exist_ok=True)
        (repo / "src" / "a.py").write_text("def compute(x):\n    return x + 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True, env=env)
        return subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        ).stdout.strip()

    def test_builds_canonical_projection_1hop_induced_subgraphs_and_truth_envelope(self):
        import ephemeral_engine

        # safe_archify_id 幂等、单射、长度与合法前缀核验
        self.assertEqual(plan_ir.safe_archify_id("mod_core-1"), "mod_core-1")
        samples = [
            "unit:arch:mod_a",
            "unit:arch:mod_b",
            "01-core#01.1",
            "9_numeric_start",
            "",
            "a" * 80,
            "a" * 81,
            "模块/路径:端口",
            "mod_core-1\n",
        ]
        mapped_ids = [plan_ir.safe_archify_id(s) for s in samples]
        for raw, sid in zip(samples, mapped_ids):
            self.assertEqual(sid, plan_ir.safe_archify_id(raw))
            self.assertRegex(sid, r"^[a-zA-Z][a-zA-Z0-9_-]*\Z")
            self.assertLessEqual(len(sid), 80)
        self.assertEqual(len(set(mapped_ids)), len(samples))

        plan = _valid_plan()
        long_sig = (
            "execute_with_quorum_fencing_and_cas_envelope("
            "key: str, payload: bytes, expected_truth_envelope: str, "
            "retry_budget: int = 3, strict_isolation: bool = True"
            ") -> QuorumCommitReceipt"
        )
        plan["architecture"]["modules"].extend([
            {
                "id": "ui_console",
                "path_prefix": "src/ui_console.py",
                "role": "审阅前端控制台",
                "op": "add",
                "leaves": ["01-core#01.1"],
                "ports": [
                    {
                        "name": "console_api",
                        "signature": long_sig,
                        "symbols": ["render_console"],
                        "op": "add",
                        "breaking": False,
                        "leaves": ["01-core#01.1"],
                    }
                ],
            },
            {
                "id": "legacy_store",
                "path_prefix": "src/legacy_store.py",
                "role": "旧状态存储",
                "op": "remove",
                "leaves": ["01-core#01.1"],
                "ports": [],
            },
            {
                "id": "relay_keep",
                "path_prefix": "src/relay_keep.py",
                "role": "一跳未改邻居",
                "op": "keep",
                "leaves": [],
                "ports": [
                    {
                        "name": "relay_api",
                        "signature": "relay() -> bool",
                        "symbols": ["relay"],
                        "op": "keep",
                        "breaking": False,
                        "leaves": [],
                    }
                ],
            },
            {
                "id": "distant_keep",
                "path_prefix": "src/distant_keep.py",
                "role": "远端未改模块",
                "op": "keep",
                "leaves": [],
                "ports": [
                    {
                        "name": "distant_api",
                        "signature": "ping() -> bool",
                        "symbols": ["ping"],
                        "op": "keep",
                        "breaking": False,
                        "leaves": [],
                    }
                ],
            },
        ])
        mod_a_id = plan["architecture"]["modules"][0]["id"]
        plan["architecture"]["edges"].extend([
            {
                "from": "ui_console",
                "to": mod_a_id,
                "contract": "console_call",
                "op": "add",
                "reason": "前端调用核心",
                "leaves": ["01-core#01.1"],
            },
            {
                "from": "relay_keep",
                "to": mod_a_id,
                "contract": "relay_keep_call",
                "op": "keep",
                "reason": "一跳保持边",
                "leaves": [],
            },
            {
                "from": "distant_keep",
                "to": "relay_keep",
                "contract": "distant_keep_call",
                "op": "keep",
                "reason": "二跳保持边",
                "leaves": [],
            },
        ])

        probe = {
            "schema_version": 3,
            "change": plan["change"],
            "base_commit": "abc123",
            "graph": {
                "symbols": [
                    {"id": f"{plan['architecture']['modules'][0]['path_prefix']}:writer", "file": plan["architecture"]["modules"][0]["path_prefix"]},
                    {"id": "src/ui_console.py:render_console", "file": "src/ui_console.py"},
                ],
                "call_edges": [["src/legacy_store.py:dump", "src/ui_console.py:render_console"]],
                "state_rw": [
                    {"symbol": f"{plan['architecture']['modules'][0]['path_prefix']}:writer", "channel": "shared_lease_channel", "op": "write"},
                    {"symbol": "src/ui_console.py:render_console", "channel": "shared_lease_channel", "op": "read"},
                ],
                "entry_roots": ["src/ui_console.py:render_console"],
            },
        }
        ce_doc = {
            "schema_version": 3,
            "change": plan["change"],
            "hard_blocks": [{"id": "HB-1", "code": "CALIBRATION_FAIL", "message": "mutant survived"}],
            "counterexamples": [{"id": "CE-1", "kind": "INVARIANT_DRIFT", "severity": "soft", "summary": "drift 1->0"}],
        }
        git_diff = {"files": ["src/a.py"], "patch": "+def compute(x): return x * 2"}

        proj = plan_ir.build_canonical_review_projection(
            plan,
            probe=probe,
            git_diff=git_diff,
            counterexamples=ce_doc,
        )
        for key in (
            "change",
            "why",
            "plan_semantic_sha256",
            "ack_digest",
            "units",
            "checkpoints",
            "unit_bijection_map",
            "base_architecture_spec",
            "head_architecture_spec",
            "merged_architecture_spec",
            "one_hop_subgraphs",
            "summary_buckets",
            "attention_slices",
        ):
            self.assertIn(key, proj)

        units = plan_ir.derive_review_units(plan)
        self.assertEqual(set(proj["unit_bijection_map"].keys()), {u["unit_id"] for u in units})
        slice_unit_ids = {s["unit_id"] for s in proj["attention_slices"] if s.get("unit_id")}
        self.assertEqual(slice_unit_ids, {u["unit_id"] for u in units})

        priorities = [s["priority"] for s in proj["attention_slices"]]
        self.assertEqual(priorities, sorted(priorities))
        self.assertEqual(proj["attention_slices"][0]["kind"], "stage_b_hard_block")
        self.assertEqual(proj["attention_slices"][1]["kind"], "stage_b_counterexample")

        base_ids = {c["id"] for c in proj["base_architecture_spec"]["components"]}
        head_ids = {c["id"] for c in proj["head_architecture_spec"]["components"]}
        self.assertIn(plan_ir.safe_archify_id("legacy_store"), base_ids)
        self.assertNotIn(plan_ir.safe_archify_id("legacy_store"), head_ids)
        self.assertNotIn(plan_ir.safe_archify_id("ui_console"), base_ids)
        self.assertIn(plan_ir.safe_archify_id("ui_console"), head_ids)
        self.assertNotIn(plan_ir.safe_archify_id(mod_a_id), base_ids)
        self.assertIn(plan_ir.safe_archify_id(mod_a_id), head_ids)
        self.assertIn(plan_ir.safe_archify_id("blob"), base_ids & head_ids)

        valid_comp_types = {"frontend", "backend", "database", "cloud", "security", "messagebus", "external"}
        valid_variants = {"default", "emphasis", "security", "dashed"}
        for spec_name in ("base_architecture_spec", "head_architecture_spec", "merged_architecture_spec"):
            spec = proj[spec_name]
            self.assertEqual(spec["schema_version"], 1)
            self.assertEqual(spec["diagram_type"], "architecture")
            self.assertEqual(spec["layout"], {"mode": "auto"})
            cids = {c["id"] for c in spec["components"]}
            for c in spec["components"]:
                self.assertIn(c["type"], valid_comp_types)
                self.assertRegex(c["id"], r"^[a-zA-Z][a-zA-Z0-9_-]*\Z")
            for conn in spec.get("connections", []):
                self.assertIn(conn["from"], cids)
                self.assertIn(conn["to"], cids)
                self.assertIn(conn["variant"], valid_variants)

        # 验证 1-Hop 诱导子图含 1-Hop 邻居 relay_keep 但排除 2-Hop 模块 distant_keep 与孤立 keep 模块 engine_kv
        all_sub_nodes = set()
        for sub in proj["one_hop_subgraphs"]:
            all_sub_nodes.update(sub["changed_modules"])
            all_sub_nodes.update(sub["neighbor_modules"])
            self.assertIn("archify_spec", sub)
        self.assertIn(mod_a_id, all_sub_nodes)
        self.assertIn("ui_console", all_sub_nodes)
        self.assertIn("legacy_store", all_sub_nodes)
        self.assertIn("relay_keep", all_sub_nodes)
        self.assertNotIn("distant_keep", all_sub_nodes)
        self.assertNotIn("engine_kv", all_sub_nodes)
        self.assertIn("shared_lease_channel", [c for s in proj["one_hop_subgraphs"] for c in s["implicit_channels"]])

        buckets = proj["summary_buckets"]
        self.assertEqual(buckets["components"]["added"], 2)
        self.assertEqual(buckets["components"]["removed"], 1)
        self.assertEqual(buckets["stage_b_hard_blocks"], 1)
        self.assertEqual(buckets["stage_b_soft_counterexamples"], 1)
        self.assertGreaterEqual(buckets["implicit_probe_edges"], 1)

        serialized = json.dumps(proj, ensure_ascii=False)
        self.assertIn(long_sig, serialized)
        self.assertIn("shared_lease_channel", serialized)
        self.assertIn("+def compute(x): return x * 2", serialized)
        for forbidden_phrase in ("SAFE", "LOW RISK", "MERGEABLE", "NO IMPACT", "VERIFIED PR"):
            self.assertNotIn(forbidden_phrase, serialized)

        # 验证 compute_truth_envelope 与 ephemeral_engine.compute_cand_tree_sha256 同源
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            base_commit = self._init_git_fixture(repo)
            (repo / "src" / "a.py").write_text("def compute(x):\n    return x * 2\n", encoding="utf-8")
            cdir = repo / "openspec" / "changes" / plan["change"]
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            env6 = plan_ir.compute_truth_envelope(str(cdir))
            self.assertEqual(
                set(env6.keys()),
                {
                    "plan_semantic_sha256",
                    "ack_digest",
                    "base_commit",
                    "probe_sha256",
                    "cand_tree_sha256",
                    "counterexamples_sha256",
                },
            )
            self.assertEqual(env6["base_commit"], base_commit)
            self.assertEqual(env6["probe_sha256"], "NONE")
            self.assertEqual(env6["counterexamples_sha256"], "NONE")
            expected_cand = ephemeral_engine.compute_cand_tree_sha256(
                repo,
                base_commit,
                exclude_rel_cdir=f"openspec/changes/{plan['change']}",
            )
            self.assertEqual(env6["cand_tree_sha256"], expected_cand)

            # 非 Git 目录回退 NONE
            non_git = Path(tmp) / "plain" / "openspec" / "changes" / "plain-c"
            non_git.mkdir(parents=True, exist_ok=True)
            (non_git / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            env_plain = plan_ir.compute_truth_envelope(str(non_git))
            self.assertEqual(env_plain["base_commit"], "NONE")
            self.assertEqual(env_plain["cand_tree_sha256"], "NONE")
            self.assertEqual(env_plain["probe_sha256"], "NONE")
            self.assertEqual(env_plain["counterexamples_sha256"], "NONE")

    def test_truth_envelope_changes_on_any_upstream_artifact_mutation(self):
        plan = _valid_plan()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            base_commit = self._init_git_fixture(repo)
            env = {
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            (repo / "src" / "b.py").write_text("VALUE = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "second"], check=True, env=env)
            second_commit = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            ).stdout.strip()

            cdir = repo / "openspec" / "changes" / plan["change"]
            osmp_dir = cdir / ".osmp"
            osmp_dir.mkdir(parents=True, exist_ok=True)
            plan_path = cdir / "plan.json"
            lock_path = osmp_dir / "plan.lock.json"
            probe_path = osmp_dir / "probe.json"
            ce_path = osmp_dir / "counterexamples.json"
            src_a = repo / "src" / "a.py"

            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            probe_path.write_text(json.dumps({"base_commit": base_commit, "graph": {}}, ensure_ascii=False), encoding="utf-8")
            ce_path.write_text(json.dumps({"hard_blocks": [], "counterexamples": []}, ensure_ascii=False), encoding="utf-8")

            orig_plan = plan_path.read_text(encoding="utf-8")
            orig_probe = probe_path.read_text(encoding="utf-8")
            orig_ce = ce_path.read_text(encoding="utf-8")
            orig_src = src_a.read_text(encoding="utf-8")

            base_env = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertEqual(base_env["base_commit"], base_commit)

            # 改动 change_dir 内非真源笔记文件不影响 cand_tree_sha256
            (cdir / "notes.md").write_text("scratch\n", encoding="utf-8")
            self.assertEqual(
                plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))["cand_tree_sha256"],
                base_env["cand_tree_sha256"],
            )

            # plan.json 语义变异改变 plan_semantic_sha256 与 ack_digest
            mut_plan = copy.deepcopy(plan)
            mut_plan["adrs"][0]["title"] += " (v2)"
            plan_path.write_text(json.dumps(mut_plan, ensure_ascii=False), encoding="utf-8")
            env_plan = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_plan["plan_semantic_sha256"], base_env["plan_semantic_sha256"])
            self.assertNotEqual(env_plan["ack_digest"], base_env["ack_digest"])
            plan_path.write_text(orig_plan, encoding="utf-8")

            # 非契约字段 design_notes 变异不改变 plan_semantic_sha256 与 ack_digest
            notes_plan = copy.deepcopy(plan)
            notes_plan["domains"][0]["design_notes"] = "pure comment change"
            plan_path.write_text(json.dumps(notes_plan, ensure_ascii=False), encoding="utf-8")
            env_notes = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertEqual(env_notes["plan_semantic_sha256"], base_env["plan_semantic_sha256"])
            self.assertEqual(env_notes["ack_digest"], base_env["ack_digest"])
            plan_path.write_text(orig_plan, encoding="utf-8")

            # plan.lock.json base_commit 优先于 probe.json 与 HEAD
            lock_path.write_text(json.dumps({"base_commit": second_commit}, ensure_ascii=False), encoding="utf-8")
            env_lock = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertEqual(env_lock["base_commit"], second_commit)
            self.assertNotEqual(env_lock["cand_tree_sha256"], base_env["cand_tree_sha256"])
            lock_path.unlink()

            # probe.json 变异改变 probe_sha256
            probe_path.write_text(json.dumps({"base_commit": base_commit, "graph": {"symbols": [1]}}, ensure_ascii=False), encoding="utf-8")
            env_probe = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_probe["probe_sha256"], base_env["probe_sha256"])
            probe_path.write_text(orig_probe, encoding="utf-8")

            # 工作树生产文件变异改变 cand_tree_sha256
            src_a.write_text(orig_src + "# delta\n", encoding="utf-8")
            env_tree = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_tree["cand_tree_sha256"], base_env["cand_tree_sha256"])
            src_a.write_text(orig_src, encoding="utf-8")

            # counterexamples.json 变异改变 counterexamples_sha256
            ce_path.write_text(json.dumps({"hard_blocks": [{"id": "HB-1"}], "counterexamples": []}, ensure_ascii=False), encoding="utf-8")
            env_ce = plan_ir.compute_truth_envelope(str(cdir), repo_root=str(repo))
            self.assertNotEqual(env_ce["counterexamples_sha256"], base_env["counterexamples_sha256"])
            ce_path.write_text(orig_ce, encoding="utf-8")

            # compute_cand_tree_sha256 在 base_commit 为空或 NONE 时返回 NONE
            self.assertEqual(plan_ir.compute_cand_tree_sha256(repo, ""), "NONE")
            self.assertEqual(plan_ir.compute_cand_tree_sha256(repo, "NONE"), "NONE")

    def test_nested_subdir_git_repo_cand_tree_sha256_tracks_files_and_excludes_change_dir(self):
        plan = _valid_plan()
        with tempfile.TemporaryDirectory() as tmp:
            parent_git = Path(tmp) / "parent-git"
            subproj = parent_git / "sub-skill"
            sibling = parent_git / "other-skill"
            (subproj / "src").mkdir(parents=True, exist_ok=True)
            sibling.mkdir(parents=True, exist_ok=True)
            tracked_file = subproj / "src" / "a.py"
            tracked_file.write_text("VALUE = 1\n", encoding="utf-8")
            (sibling / "other.py").write_text("X = 1\n", encoding="utf-8")
            env = {
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init", "-q"], cwd=parent_git, check=True, env=env)
            subprocess.run(["git", "add", "."], cwd=parent_git, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=parent_git, check=True, env=env)
            base_commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=parent_git, check=True, capture_output=True, text=True, env=env
            ).stdout.strip()

            cdir = subproj / "openspec" / "changes" / plan["change"]
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            tracked_file.write_text("VALUE = 2\n", encoding="utf-8")
            env_v2 = plan_ir.compute_truth_envelope(str(cdir))
            self.assertEqual(env_v2["base_commit"], base_commit)

            tracked_file.write_text("VALUE = 3\n", encoding="utf-8")
            env_v3 = plan_ir.compute_truth_envelope(str(cdir))
            self.assertNotEqual(env_v3["cand_tree_sha256"], env_v2["cand_tree_sha256"])

            (cdir / "audit-note.md").write_text("round-2\n", encoding="utf-8")
            env_note = plan_ir.compute_truth_envelope(str(cdir))
            self.assertEqual(env_note["cand_tree_sha256"], env_v3["cand_tree_sha256"])

            (sibling / "other.py").write_text("X = 999\n", encoding="utf-8")
            env_sib = plan_ir.compute_truth_envelope(str(cdir))
            self.assertEqual(env_sib["cand_tree_sha256"], env_v3["cand_tree_sha256"])

    @staticmethod
    def _sample_v2_with_design_brief():
        from tests.test_arch_logic_delta_direct import sample_v2_plan_dict

        plan = copy.deepcopy(sample_v2_plan_dict())
        plan["design_brief"] = {
            "background_and_goals": {
                "pain_point": "审阅页平铺底层中间表示与大段代码差异，难以聚焦高层设计意图。",
                "goal": "将主视口收敛为四幕高层与核心算法审阅台，编码契约全部折叠收底。",
                "scope_boundary": "仅重塑简报校验与审阅投影，不改变签字锁与真源防过期协议。",
            },
            "conceptual_architecture": {
                "overview": "以共享权威存储端口承载跨实例原文读写，切断历史局部字典直连。",
                "components": [
                    {
                        "id": "port",
                        "name": "共享存储端口",
                        "responsibility": "提供单一权威键值状态读写契约",
                        "change": "add",
                    },
                    {
                        "id": "blob",
                        "name": "原文读写视图",
                        "responsibility": "委托共享端口执行跨实例状态同步",
                        "change": "modify",
                    },
                ],
                "walkthrough": [
                    {
                        "title": "新增单一权威存储端口",
                        "explanation": "建立统一共享存储抽象，收拢跨实例读写状态主权。",
                        "focus_id": "port",
                    },
                    {
                        "title": "切换视图委托并切断旧直连",
                        "explanation": "原文读写视图改为单向委托共享端口，移除遗留字典依赖。",
                        "focus_id": "blob",
                    },
                ],
            },
            "core_algorithms": [
                {
                    "id": "ALG-PORT-DELEGATION",
                    "title": "单一权威端口委托与跨实例一致读写机制",
                    "diagram_ref": "SEQ-RELOAD-READ",
                    "preconditions": "视图实例完成初始化并持有同一共享存储端口引用。",
                    "core_mechanics": [
                        "写入请求直接提交至共享存储端口权威容器，消除实例级私有字典双写。",
                        "重建视图实例按业务键从共享端口直读最新提交状态。",
                    ],
                    "invariants": "任意时刻键值真源唯一归属共享存储端口，重开实例零状态丢失。",
                    "leaves": ["01-core#01.1"],
                }
            ],
            "tradeoffs": [
                {
                    "adr_id": "ADR-1",
                    "topic": "单一权威存储端口替代遗留局部字典",
                    "chosen": "引入共享存储端口承载唯一权威状态并闭合拓扑边界",
                    "rejected": "保留局部字典双写兜底分支（会制造第二状态源引发失步）",
                    "impact": "需一次性迁移读写视图调用方，换取跨实例强一致",
                }
            ],
        }
        return plan

    def test_validates_design_brief_budget_algorithm_triad_and_rejects_coding_noise(self):
        from tests.test_arch_logic_delta_direct import sample_v2_plan_dict

        legacy = copy.deepcopy(sample_v2_plan_dict())
        self.assertNotIn("design_brief", legacy)
        self.assertEqual(
            plan_ir.semantic_hash(legacy),
            "2991f4bc04029c2f6ff360d50f8cf94dd0d7fdf3e531812109b6d9c833883ed4",
        )
        self.assertEqual(
            plan_ir.review_ack_digest(legacy),
            "4f95c3322c938eac3dbb0867bee120b789c61ad6de7ebf2d858a9a19ada2054c",
        )
        norm_legacy = plan_ir.normalize_plan(legacy)
        self.assertNotIn("design_brief", norm_legacy)

        plan = self._sample_v2_with_design_brief()
        rc, lines = plan_ir.validate_plan(plan)
        self.assertEqual(rc, 0, "\n".join(lines))

        base_sha = plan_ir.semantic_hash(plan)
        base_ack = plan_ir.review_ack_digest(plan)
        mutated = copy.deepcopy(plan)
        mutated["design_brief"]["core_algorithms"][0]["invariants"] += "（附加边界）"
        self.assertNotEqual(plan_ir.semantic_hash(mutated), base_sha)
        self.assertNotEqual(plan_ir.review_ack_digest(mutated), base_ack)

        mutated_bg = copy.deepcopy(plan)
        mutated_bg["design_brief"]["background_and_goals"]["goal"] += "（更新目标）"
        self.assertNotEqual(plan_ir.semantic_hash(mutated_bg), base_sha)
        self.assertNotEqual(plan_ir.review_ack_digest(mutated_bg), base_ack)

        mutated_tr = copy.deepcopy(plan)
        mutated_tr["design_brief"]["tradeoffs"][0]["impact"] += "（补充影响）"
        self.assertNotEqual(plan_ir.semantic_hash(mutated_tr), base_sha)
        self.assertNotEqual(plan_ir.review_ack_digest(mutated_tr), base_ack)

        proj = plan_ir.build_canonical_review_projection(plan)
        brief = proj["executive_brief"]
        self.assertEqual(brief["source_mode"], "explicit")
        self.assertEqual(len(brief["core_algorithms"]), 1)
        alg = brief["core_algorithms"][0]
        self.assertEqual(alg["unit_id"], "unit:sequence:SEQ-RELOAD-READ")
        step_labels = [s["label"] for s in alg["steps"]]
        self.assertEqual(len(step_labels), 4)
        self.assertTrue(step_labels[0].startswith("前提："), f"首步未语义化: {step_labels[0]!r}")
        self.assertTrue(step_labels[-1].startswith("守恒："), f"尾步未语义化: {step_labels[-1]!r}")
        self.assertNotEqual(step_labels[0], "输入前提")
        self.assertNotEqual(step_labels[-1], "边界与不变量")
        for lbl in step_labels:
            self.assertNotIn("核心机制 1", lbl)
            self.assertNotIn("核心机制 2", lbl)
            self.assertNotIn("步骤 1", lbl)
            self.assertTrue(2 <= len(lbl) <= 14, f"语义短标题长度异常: {lbl!r}")
        self.assertIn("graph_model", alg)
        self.assertEqual(alg["graph_model"]["kind"], "decision_flow")
        self.assertTrue(alg["graph_model"]["source_ptr"])
        self.assertTrue(alg["graph_model"]["decision_gate"]["label"].endswith("?"))
        self.assertEqual(brief["tradeoffs"][0]["unit_id"], "unit:adr:ADR-1")
        self.assertTrue(brief["tradeoffs"][0]["high_risk"])
        self.assertIn("unit:state_machine:SM-PORT-LIFECYCLE", brief["supplementary_mechanisms"])
        supp = brief["supplementary_mechanisms"]["unit:state_machine:SM-PORT-LIFECYCLE"]
        self.assertTrue(3 <= len(supp["steps"]) <= 6)
        self.assertEqual(supp["graph_model"]["kind"], "state_lifecycle")
        self.assertTrue(supp["graph_model"]["source_ptr"])
        self.assertTrue(2 <= len(supp["graph_model"]["main_path"]) <= 3)

        unbound = copy.deepcopy(plan)
        unbound["design_brief"]["core_algorithms"].append({
            "id": "ALG-STANDALONE",
            "title": "独立幂等校验机制",
            "preconditions": "收到合法请求载荷",
            "core_mechanics": ["校验摘要并拒绝过期写入"],
            "invariants": "重复提交保持零额外副作用",
            "leaves": ["01-core#01.1"],
        })
        unbound_rc, unbound_lines = plan_ir.validate_plan(unbound)
        self.assertEqual(unbound_rc, 0, "\n".join(unbound_lines))
        unit_by_id = {u["unit_id"]: u for u in plan_ir.derive_review_units(unbound)}
        self.assertIn("unit:algorithm:ALG-STANDALONE", unit_by_id)
        self.assertEqual(unit_by_id["unit:algorithm:ALG-STANDALONE"]["kind"], "algorithm")
        self.assertIn("algorithm:ALG-STANDALONE", unit_by_id["unit:algorithm:ALG-STANDALONE"]["checkpoint_ids"])

    def test_rejects_design_brief_missing_section_or_over_budget(self):
        base = self._sample_v2_with_design_brief()

        def _assert_fail(mutated, tag):
            rc, lines = plan_ir.validate_plan(mutated)
            self.assertNotEqual(rc, 0, f"应拦截: {tag}")
            self.assertIn("[plan:高层简报失格]", "\n".join(lines), tag)

        bad_type = copy.deepcopy(base)
        bad_type["design_brief"] = []
        _assert_fail(bad_type, "non-dict design_brief")

        miss_bg = copy.deepcopy(base)
        del miss_bg["design_brief"]["background_and_goals"]
        _assert_fail(miss_bg, "missing background_and_goals")

        miss_ca = copy.deepcopy(base)
        del miss_ca["design_brief"]["conceptual_architecture"]
        _assert_fail(miss_ca, "missing conceptual_architecture")

        over_pain = copy.deepcopy(base)
        over_pain["design_brief"]["background_and_goals"]["pain_point"] = "超长" * 100
        _assert_fail(over_pain, "pain_point over 180")

        bad_walk = copy.deepcopy(base)
        bad_walk["design_brief"]["conceptual_architecture"]["walkthrough"] = [
            {"title": "只有一步", "explanation": "步数不足"}
        ]
        _assert_fail(bad_walk, "walkthrough < 2")

        bad_change = copy.deepcopy(base)
        bad_change["design_brief"]["conceptual_architecture"]["components"][0]["change"] = "replace"
        _assert_fail(bad_change, "invalid component change")

        over_alg = copy.deepcopy(base)
        over_alg["design_brief"]["core_algorithms"][0]["invariants"] = "约束" * 130
        _assert_fail(over_alg, "invariants over 240")

        bad_tr = copy.deepcopy(base)
        bad_tr["design_brief"]["tradeoffs"] = []
        _assert_fail(bad_tr, "empty tradeoffs list")

    def test_rejects_design_brief_missing_core_algorithm_triad(self):
        base = self._sample_v2_with_design_brief()

        def _assert_fail(mutated, tag):
            rc, lines = plan_ir.validate_plan(mutated)
            self.assertNotEqual(rc, 0, f"应拦截: {tag}")
            self.assertIn("[plan:核心算法披露缺失]", "\n".join(lines), tag)

        empty_algs = copy.deepcopy(base)
        empty_algs["design_brief"]["core_algorithms"] = []
        _assert_fail(empty_algs, "empty core_algorithms")

        no_pre = copy.deepcopy(base)
        no_pre["design_brief"]["core_algorithms"][0]["preconditions"] = ""
        _assert_fail(no_pre, "missing preconditions")

        no_inv = copy.deepcopy(base)
        no_inv["design_brief"]["core_algorithms"][0]["invariants"] = "   "
        _assert_fail(no_inv, "missing invariants")

        no_mech = copy.deepcopy(base)
        no_mech["design_brief"]["core_algorithms"][0]["core_mechanics"] = []
        _assert_fail(no_mech, "empty core_mechanics")

        too_many_mech = copy.deepcopy(base)
        too_many_mech["design_brief"]["core_algorithms"][0]["core_mechanics"] = ["一", "二", "三", "四", "五"]
        _assert_fail(too_many_mech, "core_mechanics > 4")

        bad_leaf = copy.deepcopy(base)
        bad_leaf["design_brief"]["core_algorithms"][0]["leaves"] = ["99-missing#99.1"]
        _assert_fail(bad_leaf, "undeclared leaf")

    def test_rejects_design_brief_leaking_coding_noise(self):
        base = self._sample_v2_with_design_brief()
        for noisy_text in (
            "修改 scripts/plan_ir.py 实现",
            "参考 foo.py 逻辑",
            "编写 def compute(a: int) -> int:",
            "调用 compute(key: str) -> int 处理",
            "返回 ) -> dict[str, int] 结构",
            "path_prefix=pkg/port.py signature=foo",
            "由 01-core#01.1 落地",
        ):
            mutated = copy.deepcopy(base)
            mutated["design_brief"]["background_and_goals"]["goal"] = noisy_text
            rc, lines = plan_ir.validate_plan(mutated)
            self.assertNotEqual(rc, 0, f"未拦截编码噪音: {noisy_text}")
            self.assertIn("[plan:高层混入编码噪音]", "\n".join(lines), noisy_text)

    def test_purifies_legacy_plan_into_four_act_executive_brief(self):
        from tests.test_arch_logic_delta_direct import sample_v2_plan_dict

        raw = (
            "修改 scripts/plan_ir.py 与 foo.py，"
            "signature=compute(key: str) -> int path_prefix=pkg/port.py "
            "symbols=SharedPort 由 01-core#01.1 与 def run(x: int) -> str 处理"
        )
        cleaned = plan_ir.strip_coding_noise(raw)
        for bad_tok in (
            "scripts/plan_ir.py",
            "foo.py",
            "signature=",
            "path_prefix=",
            "symbols=",
            "01-core#01.1",
            "def run",
            "-> int",
            "-> str",
        ):
            self.assertNotIn(bad_tok, cleaned)
        self.assertIn("修改", cleaned)
        self.assertIn("处理", cleaned)

        legacy = copy.deepcopy(sample_v2_plan_dict())
        proj = plan_ir.build_canonical_review_projection(legacy)
        brief = proj["executive_brief"]
        self.assertEqual(brief["source_mode"], "purified_legacy")
        for key in ("background_and_goals", "conceptual_architecture", "core_algorithms", "tradeoffs"):
            self.assertTrue(brief.get(key), f"缺少非空块 {key}")

        brief_json = json.dumps(brief, ensure_ascii=False)
        for banned_tok in ("path_prefix=", "signature=", "symbols=", "pkg/port.py"):
            self.assertNotIn(banned_tok, brief_json)

        skip_keys = {"leaves", "leaf", "source_mode", "id", "adr_id", "diagram_ref", "focus_id", "change"}
        human_chunks = []

        def _collect(node):
            if isinstance(node, str):
                human_chunks.append(node)
            elif isinstance(node, list):
                for it in node:
                    _collect(it)
            elif isinstance(node, dict):
                for k, v in node.items():
                    if k in skip_keys:
                        continue
                    _collect(v)

        _collect(brief)
        human_text = "\n".join(human_chunks)
        for banned_tok in ("path_prefix=", "signature=", "symbols=", "01-core#01.1", "pkg/port.py"):
            self.assertNotIn(banned_tok, human_text)

        comp_details = "\n".join(
            str(c.get("detail") or "")
            for c in proj["merged_architecture_spec"]["components"]
        )
        for banned_tok in ("path_prefix=", "signature=", "symbols=", "leaves=", "01-core#01.1"):
            self.assertNotIn(banned_tok, comp_details)

    def test_rejects_dangling_foreign_keys_and_mechanical_titles_in_design_brief(self):
        base = self._sample_v2_with_design_brief()

        def _assert_rejected(mutated, tag):
            rc, lines = plan_ir.validate_plan(mutated)
            self.assertNotEqual(rc, 0, f"应拦截: {tag}")
            self.assertIn("[plan:高层简报失格]", "\n".join(lines), tag)

        bad_mod = copy.deepcopy(base)
        bad_mod["design_brief"]["conceptual_architecture"]["components"][0]["id"] = "ghost_module"
        _assert_rejected(bad_mod, "dangling component module id")

        bad_dref = copy.deepcopy(base)
        bad_dref["design_brief"]["core_algorithms"][0]["diagram_ref"] = "SEQ-NON-EXISTENT"
        _assert_rejected(bad_dref, "dangling core_algorithm diagram_ref")

        bad_adr = copy.deepcopy(base)
        bad_adr["design_brief"]["tradeoffs"][0]["adr_id"] = "ADR-999"
        _assert_rejected(bad_adr, "dangling tradeoff adr_id")

        for field_setter, mech_title in (
            (lambda p, t: p["design_brief"]["core_algorithms"][0].__setitem__("title", t), "核心机制 1"),
            (lambda p, t: p["design_brief"]["conceptual_architecture"]["walkthrough"][0].__setitem__("title", t), "步骤 2"),
            (lambda p, t: p["design_brief"]["conceptual_architecture"]["components"][0].__setitem__("name", t), "组件 3"),
            (lambda p, t: p["design_brief"]["tradeoffs"][0].__setitem__("topic", t), "方案 A"),
        ):
            mut = copy.deepcopy(base)
            field_setter(mut, mech_title)
            _assert_rejected(mut, f"mechanical title {mech_title}")

    def test_four_pass_projection_exports_topo_walkthrough_and_semantic_graph_models(self):
        from tests.test_arch_logic_delta_direct import sample_v2_plan_dict

        legacy = copy.deepcopy(sample_v2_plan_dict())
        brief = plan_ir.build_executive_brief_projection(legacy)
        ca = brief["conceptual_architecture"]
        self.assertLessEqual(len(ca["selected_module_ids"]), 5)
        self.assertGreaterEqual(ca["pruned_keep_count"], 1)
        self.assertEqual(set(ca["topo_order"]), set(ca["selected_module_ids"]))
        self.assertTrue(2 <= len(ca["walkthrough"]) <= 4)
        for wt in ca["walkthrough"]:
            self.assertTrue(str(wt.get("source_ptr") or "").startswith("architecture.modules["))
        self.assertIn("保持不变", ca["walkthrough"][-1]["explanation"])

        kinds = set()
        for alg in brief["core_algorithms"]:
            gm = alg["graph_model"]
            kinds.add(gm["kind"])
            self.assertTrue(gm.get("source_ptr"))
            for step in alg["steps"]:
                self.assertNotIn("核心机制 1", step["label"])
                self.assertNotIn("步骤 1", step["label"])
                self.assertNotRegex(step["label"], r"^(?:核心机制|机制|步骤)\s*\d+$")
        self.assertIn("decision_flow", kinds)
        self.assertIn("state_lifecycle", kinds)

    def test_clean_complete_sentence_and_compact_node_phrase(self):
        sent = plan_ir._extract_clean_complete_sentence(
            "将逻辑计划审阅重构为高层审阅台：包含大段细目（①变②图③表④签），并附长说明",
            max_len=56,
        )
        self.assertEqual(sent, "将逻辑计划审阅重构为高层审阅台。")
        self.assertNotIn("…", sent)
        self.assertNotIn("...", sent)

        pain = plan_ir._extract_pain_point_sentence(
            [
                "logical plan的审阅难度还是很大，你review当前实现，是否和最开始讨论的预期还存在偏差",
                "还是有很多字，很多的技术细节名词，全部铺开非常难审阅。这个阶段应该是让人审阅高层设计",
                "ok，当然核心算法也需要披露；都同意",
            ],
            fallback="回退句",
            max_len=68,
        )
        self.assertEqual(pain, "还是有很多字，很多的技术细节名词，全部铺开非常难审阅。")
        self.assertNotIn("都同意", pain)
        self.assertNotIn("ok", pain.lower())

        gate = plan_ir._compact_node_phrase("规划期表达分层门控与网页主视口信息披露粒度", max_chars=8, is_question=True)
        self.assertEqual(gate, "表达分层门控?")
        self.assertNotIn("分叉判据：", gate)
        self.assertNotIn("…", gate)

        neg = plan_ir._compact_node_phrase("不调整计划源头结构，仅做渲染截断", max_chars=8, is_question=False)
        self.assertTrue(neg.startswith("不"), f"不得剥离否定前缀: {neg}")
        self.assertEqual(
            plan_ir._compact_node_phrase("人类在低认知负荷下完成高层方向与核心算法拍板签字", max_chars=8),
            "低负荷拍板签字",
        )
        self.assertEqual(
            plan_ir._compact_node_phrase("静态去噪并导出紧凑拓扑与算法三要素", max_chars=9),
            "导出紧凑拓扑",
        )
        self.assertEqual(
            plan_ir._compact_node_phrase("平铺键值大表与两百屏代码切片", max_chars=8),
            "平铺键值大表",
        )


class TestDisplayLabels(unittest.TestCase):
    def test_fit_never_splits_identifiers(self):
        self.assertEqual(plan_ir.fit_display_width("北向多 local_mcp_{plane} 回环会话池", 8), "北向多回环会话池")
        self.assertEqual(plan_ir.fit_display_width("网关 CLI 入口：新增子命令", 8), "网关 CLI 入口")
        self.assertEqual(plan_ir.fit_display_width("McpPoolManager 派生回环", 12), "McpPoolManager")
        self.assertEqual(plan_ir.fit_display_width("McpPoolManager", 7), "McpPool")
        clipped = plan_ir.clip_display("标准参数锁定注入与双切面 SyscallInterceptor 扩展链", 14)
        self.assertTrue(clipped.endswith("…"))
        self.assertNotIn("Sysc", clipped)

    def test_authored_label_width_is_validated(self):
        errs: list[str] = []
        steps = [
            {"from": "A", "to": "B", "action": "长描述", "label": "挂载多个 local_mcp"},
            {"from": "A", "to": "B", "action": "长描述", "label": "挂载多执行面"},
        ]
        plan_ir._check_flow_steps(steps, "SEQ-1.shared_prefix", False, errs)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("SEQ-1.shared_prefix[0].label", errs[0])

    def test_authored_labels_override_compaction(self):
        seq = {
            "shared_prefix": [{"from": "C", "to": "M", "action": "经 molten control-mcp 注册执行面模板", "label": "注册执行面"}],
            "fork": {
                "divergence_point": "McpPoolManager 派生回环 MCP Server 实例",
                "divergence_label": "多面开启",
                "guard_before": "仅挂单一匿名池",
                "branch_before": [{"from": "P", "to": "R", "action": "挂载单一匿名 local_mcp_{hash}", "label": "单一匿名池"}],
                "branch_after": [{"from": "P", "to": "R", "action": "挂载多个 local_mcp_{plane}", "label": "挂载多执行面"}],
            },
            "shared_suffix": [{"from": "T", "to": "C", "action": "tool_suspend 交回控制客户端", "label": "交回客户端"}],
        }
        gm = plan_ir._build_decision_flow_graph_model({"title": "t", "invariants": "x"}, seq, "SEQ-1")
        labels = {key: gm[key]["label"] for key in ("entry", "decision_gate", "invariant_goal", "blocked_legacy")}
        labels["new_act_1"] = gm["new_actions"][0]["label"]
        self.assertEqual(labels.get("entry"), "注册执行面")
        self.assertEqual(labels.get("decision_gate"), "多面开启?")
        self.assertEqual(labels.get("new_act_1"), "挂载多执行面")
        self.assertEqual(labels.get("invariant_goal"), "交回客户端")
        self.assertEqual(labels.get("blocked_legacy"), "单一匿名池")


if __name__ == "__main__":
    unittest.main()
