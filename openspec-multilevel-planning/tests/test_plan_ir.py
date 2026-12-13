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


def _valid_plan():
    return {
        "change": "demo-flow",
        "why": "消除双引擎状态分裂并通过单按钮步进验证",
        "symptom": {
            "user_quotes": [
                {"id": "S1", "quote": "重启后读取已提交原文返回缺失错误"},
                {"id": "S2", "quote": "并行子任务共享入口文件发生互踩且违例无处方"},
            ],
            "anchor_test": {
                "command": "python3 -m unittest tests.test_demo_symptom.TestDemoSymptom.test_reload_keeps_blob -v",
                "test_cases": ["test_reload_keeps_blob"],
                "red_log": "acceptance/red/demo-day1.log",
            },
            "must_answer_no": {
                "question": "若全叶全绿归档，是否仍可能保留第二引擎兜底双查或静默篡改契约？",
                "answer": "不会——架构禁止边封禁具体引擎导入，且签字快照锁拦截一切契约篡改。",
            },
        },
        "architecture": {
            "modules": [
                {"id": "port", "path_prefix": "pkg/port.py", "role": "共享存储接口契约"},
                {"id": "blob", "path_prefix": "pkg/blob.py", "role": "原文读写投影"},
                {"id": "engine_kv", "path_prefix": "pkg/engine_kv.py", "role": "底层具体存储实现"},
            ],
            "allow_edges": [
                {"from": "blob", "to": "port", "reason": "通过抽象存储端口读写原文"},
            ],
            "forbidden_edges": [
                {"from": "blob", "to": "engine_kv", "reason": "禁止 blob 私自导入并实例化第二引擎"},
            ],
        },
        "dataflow": {
            "before": ["Write -> Engine#1", "Reload -> blob 新建空 Engine#2 -> Read 报缺失"],
            "after": ["Open -> 唯一 SharedPort -> 同时注入读写投影 -> Reload 后一致读回"],
        },
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "capability": "gates",
                "domain": "01-core",
                "title": "共享端口重启一致读回",
                "when": "通过共享端口写入原文并重开实例",
                "then": "Read 完整返回已提交原文且拒绝空端口",
                "witness": "test",
                "leaf": "01-core#01.1",
                "test": "test_port_roundtrip",
                "command": "python3 -m unittest tests.test_port.TestPort.test_port_roundtrip tests.test_port.TestPort.test_port_rejects_nil -v",
                "red_log": "acceptance/red/C1.log",
                "mutation": "acceptance/mutations/C1.diff",
                "require": "-",
                "forbid": "-",
            },
            {
                "id": "C2",
                "kind": "MUST",
                "capability": "gates",
                "domain": "02-guard",
                "title": "独立指标采集不越界",
                "when": "记录读取计数并遇到负数输入",
                "then": "正常累加计数且负数输入抛 ValueError",
                "witness": "test",
                "leaf": "02-guard#02.1",
                "test": "test_metrics_count",
                "command": "python3 -m unittest tests.test_metrics.TestMetrics.test_metrics_count tests.test_metrics.TestMetrics.test_metrics_rejects_negative -v",
                "red_log": "acceptance/red/C2.log",
                "mutation": "acceptance/mutations/C2.diff",
                "require": "-",
                "forbid": "-",
            },
        ],
        "domains": [
            {
                "id": "01-core",
                "milestone": "M1: 统一共享端口与原文投影装配",
                "responsibility": "导出共享存储端口并消除 blob 独立引擎",
                "depends_on": [],
                "interface": "pkg.port.SharedPort / pkg.blob.BlobView",
                "forbidden": "禁止在 pkg/blob.py 导入 pkg.engine_kv",
                "capability": "gates",
                "design_notes": "01.1 与 01.2 均修改 pkg/port.py。",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "实现共享存储端口读写与空缓冲拒绝",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["pkg/port.py", "tests/test_port.py"],
                        "verify": "python3 -m unittest tests.test_port.TestPort.test_port_roundtrip tests.test_port.TestPort.test_port_rejects_nil -v",
                        "anchors": {
                            "pos": ["test_port_roundtrip"],
                            "neg": ["test_port_rejects_nil"],
                            "consumer": "pkg/blob.py#BlobView",
                        },
                    },
                    {
                        "id": "01.2",
                        "goal": "改造 BlobView 复用共享端口并修复重启直译测试",
                        "symptom_ids": ["S1", "S2"],
                        "depends_on": [],
                        "touches": ["pkg/port.py", "pkg/blob.py", "tests/test_blob.py"],
                        "verify": "python3 -m unittest tests.test_blob.TestBlob.test_blob_uses_shared_port tests.test_blob.TestBlob.test_blob_missing_key -v",
                        "anchors": {
                            "pos": ["test_blob_uses_shared_port"],
                            "neg": ["test_blob_missing_key"],
                            "consumer": "pkg/blob.py#BlobView",
                        },
                    },
                ],
            },
            {
                "id": "02-guard",
                "milestone": "M2: 独立读取指标与汇总核验",
                "responsibility": "与 01 域零相交的读取指标统计与最终集成",
                "depends_on": [],
                "interface": "pkg.metrics.Counter",
                "forbidden": "禁止触碰 pkg/blob.py",
                "capability": "gates",
                "design_notes": "02.2 依赖 01.2 与 02.1。",
                "leaves": [
                    {
                        "id": "02.1",
                        "goal": "实现独立读取计数器与负数拒绝",
                        "symptom_ids": ["S2"],
                        "depends_on": [],
                        "touches": ["pkg/metrics.py", "tests/test_metrics.py"],
                        "verify": "python3 -m unittest tests.test_metrics.TestMetrics.test_metrics_count tests.test_metrics.TestMetrics.test_metrics_rejects_negative -v",
                        "anchors": {
                            "pos": ["test_metrics_count"],
                            "neg": ["test_metrics_rejects_negative"],
                            "consumer": "pkg/metrics.py#Counter",
                        },
                    },
                    {
                        "id": "02.2",
                        "goal": "打通重启恢复集成入口并补齐计数钩子",
                        "symptom_ids": ["S1"],
                        "depends_on": ["01-core#01.2", "02-guard#02.1"],
                        "touches": ["pkg/app.py", "tests/test_app.py"],
                        "verify": "python3 -m unittest tests.test_app.TestApp.test_app_reload_ok tests.test_app.TestApp.test_app_empty_id_error -v",
                        "anchors": {
                            "pos": ["test_app_reload_ok"],
                            "neg": ["test_app_empty_id_error"],
                            "consumer": "pkg/app.py#open_app",
                        },
                    },
                ],
            },
        ],
        "f_gates": {
            "allowed_roots": ["openspec", "pkg", "tests"],
        },
    }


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


if __name__ == "__main__":
    unittest.main()
