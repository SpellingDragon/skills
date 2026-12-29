"""programmatic-stepper-engine 用户视角端到端直译锚（W0 首日必红，收尾必绿）。

D1: 结构化计划编译物理 OpenSpec 文件 + 离线交互式 LOGICAL_PLAN.html 四视图 + 签字快照锁与篡改打回。
D2: 零会话记忆无状态 osmp step 自动喂食器 + touches 相交连通分量合单与不相交并发派发 + M'' 包络投喂 + 幂等。
D3: 规划期与交单期五重反模式围栏拦截，输出四要素诊断块（R# + file:line 实证 + 机理 + 标准处置步骤）。
D4: R01..R41 全覆盖注册表 + witness 三分类 + 完成期命中账 SHA-256 硬门 + retire/escalate 门控生命周期。
D5: 物理层 100% 兼容 validate.sh review、checkcov 全击杀、SKILL 单按钮接线且本变更自身完成自举狗食。
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load_module(name):
    try:
        return __import__(name)
    except ImportError as exc:
        raise AssertionError(f"{name} 模块尚未实现：{exc}")


def init_git_repo(repo: Path):
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, env=env, check=True)
    return env


def commit_all(repo: Path, env: dict, msg: str = "baseline"):
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, env=env, check=True)


def sample_plan_dict():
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
        "adrs": [
            {
                "id": "ADR-1",
                "title": "采用 SharedPort 作为单一权威状态源并隔离遗留引擎",
                "decision": "新增 SharedPort 权威端口，移除 blob 对 legacy_kv 边并禁止导入 engine_kv。",
                "rejected_alternatives": [
                    {
                        "option": "在 BlobView 中继续保留局部字典兜底",
                        "reason": "局部字典导致双状态源分裂，无法一致读取。",
                    }
                ],
                "tradeoff": "W1 合并 01.1 与 01.2 原子完成端口与视图迁移。",
                "high_risk": True,
                "leaves": ["01-core#01.1", "01-core#01.2"],
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": [
                {
                    "id": "port",
                    "path_prefix": "pkg/port.py",
                    "role": "共享存储接口契约",
                    "op": "add",
                    "leaves": ["01-core#01.1"],
                    "ports": [
                        {
                            "name": "shared_storage_port",
                            "signature": "SharedPort.put(k, v) / SharedPort.get(k)",
                            "symbols": ["SharedPort"],
                            "op": "add",
                            "breaking": True,
                            "leaves": ["01-core#01.1"],
                        }
                    ],
                },
                {
                    "id": "blob",
                    "path_prefix": "pkg/blob.py",
                    "role": "原文读写投影",
                    "op": "modify",
                    "leaves": ["01-core#01.2"],
                    "ports": [
                        {
                            "name": "blob_view_api",
                            "signature": "BlobView(port).write(k, v) / read(k)",
                            "symbols": ["BlobView"],
                            "op": "modify",
                            "breaking": False,
                            "leaves": ["01-core#01.2"],
                        }
                    ],
                },
                {
                    "id": "engine_kv",
                    "path_prefix": "pkg/engine_kv.py",
                    "role": "底层具体存储实现",
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "raw_kv_port",
                            "signature": "RawKV()",
                            "symbols": ["RawKV"],
                            "op": "keep",
                            "breaking": False,
                            "leaves": [],
                        }
                    ],
                },
                {
                    "id": "legacy_kv",
                    "path_prefix": "pkg/legacy_kv.py",
                    "role": "历史直连键值实现",
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "legacy_kv_port",
                            "signature": "LegacyKV()",
                            "symbols": ["LegacyKV"],
                            "op": "keep",
                            "breaking": False,
                            "leaves": [],
                        }
                    ],
                },
                {
                    "id": "metrics",
                    "path_prefix": "pkg/metrics.py",
                    "role": "独立读取计数器模块",
                    "op": "modify",
                    "leaves": ["02-guard#02.1"],
                    "ports": [
                        {
                            "name": "counter_api",
                            "signature": "Counter.add(n: int) -> int",
                            "symbols": ["Counter"],
                            "op": "modify",
                            "breaking": False,
                            "leaves": ["02-guard#02.1"],
                        }
                    ],
                },
                {
                    "id": "app",
                    "path_prefix": "pkg/app.py",
                    "role": "集成入口装配模块",
                    "op": "modify",
                    "leaves": ["02-guard#02.2"],
                    "ports": [
                        {
                            "name": "app_entry",
                            "signature": "open_app(port=None) -> BlobView",
                            "symbols": ["open_app"],
                            "op": "modify",
                            "breaking": False,
                            "leaves": ["02-guard#02.2"],
                        }
                    ],
                },
            ],
            "edges": [
                {
                    "from": "blob",
                    "to": "port",
                    "contract": "shared_storage_port",
                    "op": "add",
                    "reason": "通过抽象存储端口读写原文",
                    "leaves": ["01-core#01.2"],
                },
                {
                    "from": "blob",
                    "to": "legacy_kv",
                    "contract": "legacy_kv_port",
                    "op": "remove",
                    "reason": "移除 blob 对 legacy_kv 的历史直连依赖",
                    "leaves": ["01-core#01.2"],
                },
                {
                    "from": "app",
                    "to": "port",
                    "contract": "shared_storage_port",
                    "op": "keep",
                    "reason": "装配层注入 SharedPort",
                    "leaves": [],
                },
                {
                    "from": "app",
                    "to": "blob",
                    "contract": "blob_view_api",
                    "op": "keep",
                    "reason": "装配层构造 BlobView",
                    "leaves": [],
                },
            ],
            "forbidden_edges": [
                {"from": "blob", "to": "engine_kv", "reason": "禁止 blob 私自导入并实例化第二引擎"},
            ],
            "state_ownership": [
                {
                    "id": "shared_kv_state",
                    "kind": "authority",
                    "carrier": "SharedPort.data",
                    "owner_module": "port",
                    "derived_from": "-",
                    "invalidated_by": "-",
                    "rebuilt_by": "-",
                    "op": "add",
                    "leaves": ["01-core#01.1"],
                },
                {
                    "id": "blob_read_view",
                    "kind": "projection",
                    "carrier": "BlobView",
                    "owner_module": "blob",
                    "derived_from": "shared_kv_state",
                    "invalidated_by": "write 写入更新共享端口",
                    "rebuilt_by": "read 委托共享端口读回",
                    "op": "modify",
                    "leaves": ["01-core#01.2"],
                },
            ],
        },
        "core_logic": {
            "sequences": [
                {
                    "id": "SEQ-RELOAD-BLOB",
                    "title": "重启恢复原文读取分叉",
                    "participants": ["Caller", "app", "blob", "port", "legacy_kv"],
                    "shared_prefix": [
                        {"from": "Caller", "to": "app", "action": "通过 open_app 写入 doc1 后重开实例读取"}
                    ],
                    "fork": {
                        "divergence_point": "BlobView 存储端口绑定来源",
                        "guard_before": "v1 每次构造独立局部字典或直连 legacy_kv",
                        "branch_before": [
                            {"from": "blob", "to": "legacy_kv", "action": "查询新建空字典返回 KeyError", "note": "状态分裂"}
                        ],
                        "guard_after": "v2 统一委托外部注入的 SharedPort",
                        "branch_after": [
                            {"from": "blob", "to": "port", "action": "调用 SharedPort.get 读回已提交原文", "note": "唯一权威状态"}
                        ],
                        "equivalence": "behavioral_change",
                    },
                    "shared_suffix": [
                        {"from": "blob", "to": "Caller", "action": "返回已提交原文"}
                    ],
                    "leaves": ["01-core#01.2", "02-guard#02.2"],
                }
            ],
            "state_machines": [
                {
                    "id": "SM-PORT-STATE",
                    "title": "SharedPort 键值写入状态机",
                    "states": ["INIT", "READY"],
                    "invariants": ["SharedPort.data 为唯一权威状态源"],
                    "transitions": [
                        {
                            "id": "T-PORT-WRITE",
                            "from_state": "INIT",
                            "to_state": "READY",
                            "event": "SharedPort.put(k, v)",
                            "guard": "store 为合法字典",
                            "action": "写入 SharedPort.data[k] = v",
                            "op": "add",
                            "failure_post": {
                                "disk": "内存端口不写入磁盘残留",
                                "memory": "非法 store 抛 ValueError 且不留脏字典",
                                "retry": "传入合法字典后重调可幂等恢复",
                            },
                            "leaves": ["01-core#01.1"],
                        }
                    ],
                }
            ],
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
                "design_notes": "01.1 与 01.2 均修改 pkg/port.py，预期由喂食器自动合单。",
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
                "design_notes": "02.1 与 01 域写面零相交可并发；02.2 依赖 01.2 与 02.1。",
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


def setup_demo_repo(tmp: str):
    repo = Path(tmp) / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    change = repo / "openspec" / "changes" / "demo-flow"
    change.mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "engine_kv.py").write_text("class RawKV:\n    pass\n", encoding="utf-8")
    (repo / "pkg" / "legacy_kv.py").write_text("class LegacyKV:\n    pass\n", encoding="utf-8")
    (repo / "pkg" / "port.py").write_text("class SharedPort:\n    def __init__(self):\n        self.data = {}\n", encoding="utf-8")
    (repo / "pkg" / "blob.py").write_text(
        "import pkg.legacy_kv\n\n"
        "class BlobView:\n"
        "    def __init__(self, port):\n"
        "        self.port = {}\n"
        "    def write(self, k, v):\n"
        "        self.port[k] = v\n"
        "    def read(self, k):\n"
        "        raise KeyError(k)\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "metrics.py").write_text("class Counter:\n    def add(self, n):\n        return 0\n", encoding="utf-8")
    (repo / "pkg" / "app.py").write_text(
        "from pkg.port import SharedPort\nfrom pkg.blob import BlobView\n"
        "def open_app(port=None):\n    return BlobView(port or SharedPort())\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_demo_symptom.py").write_text(
        "import unittest\nfrom pkg.port import SharedPort\nfrom pkg.app import open_app\n\n"
        "class TestDemoSymptom(unittest.TestCase):\n"
        "    def test_reload_keeps_blob(self):\n"
        "        shared = SharedPort()\n"
        "        first = open_app(shared)\n"
        "        first.write('doc1', 'payload')\n"
        "        reopened = open_app(shared)\n"
        "        self.assertEqual(reopened.read('doc1'), 'payload')\n",
        encoding="utf-8",
    )
    plan = sample_plan_dict()
    (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    env = init_git_repo(repo)
    commit_all(repo, env, "init demo repo")
    return repo, change, env


class TestOsmpDirect(unittest.TestCase):
    def test_d1_logical_plan_html_and_snapshot_lock(self):
        load_module("osmp")
        plan_ir = load_module("plan_ir")
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("HUMAN_SIGN_CHECKPOINT", proc.stdout)
            html_path = change / "LOGICAL_PLAN.html"
            self.assertTrue(html_path.is_file(), "未生成 LOGICAL_PLAN.html")
            html = html_path.read_text(encoding="utf-8")
            self.assertNotRegex(html, r'<(?:script|link)\b[^>]+https?://')
            for marker in ('data-archify-artifact="explainer"', "osmp-decision-bar", "osmp-truth-envelope", "osmp-delta-dialog", "UNSIGNED"):
                self.assertIn(marker, html)
            review = subprocess.run(
                ["bash", str(SCRIPTS / "validate.sh"), "review", str(change)],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(review.returncode, 0, review.stdout + review.stderr)

            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            sign = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(sign.returncode, 0, sign.stdout + sign.stderr)
            self.assertTrue((change / "acceptance" / "red" / "demo-day1.log").is_file())

            plan["contracts"][0]["then"] = "允许静默丢弃原文"
            (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            after_tamper = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertIn("HUMAN_CHECKPOINT", after_tamper.stdout)
            self.assertIn("签字快照漂移", after_tamper.stdout)
            self.assertIn("DRIFTED", html_path.read_text(encoding="utf-8"))

    def test_d2_stateless_feeder_and_touch_set_merge(self):
        load_module("osmp")
        plan_ir = load_module("plan_ir")
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, check=True)
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack],
                cwd=repo, env=env, check=True,
            )

            step1 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            step2 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(step1.returncode, 0, step1.stdout + step1.stderr)
            self.assertEqual(step1.stdout, step2.stdout, "同一磁盘态重复调用 osmp step 必须逐字节幂等")
            self.assertFalse((change / "state.json").exists())
            self.assertFalse((change / ".osmp" / "state.json").exists())
            self.assertIn("DISPATCH_WORK_ORDERS", step1.stdout)
            self.assertIn("parallel_width: 2", step1.stdout)
            self.assertRegex(step1.stdout, r"01-core#01\.1.*01-core#01\.2")

            (repo / "pkg" / "port.py").write_text(
                "class SharedPort:\n"
                "    def __init__(self, store=None):\n"
                "        if store is None:\n"
                "            store = {}\n"
                "        if not isinstance(store, dict):\n"
                "            raise ValueError('invalid store')\n"
                "        self.data = store\n"
                "    def put(self, k, v):\n"
                "        self.data[k] = v\n"
                "    def get(self, k):\n"
                "        return self.data[k]\n",
                encoding="utf-8",
            )
            (repo / "pkg" / "blob.py").write_text(
                "class BlobView:\n"
                "    def __init__(self, port):\n"
                "        self.port = port\n"
                "    def write(self, k, v):\n"
                "        self.port.put(k, v)\n"
                "    def read(self, k):\n"
                "        return self.port.get(k)\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_port.py").write_text(
                "import unittest\nfrom pkg.port import SharedPort\n"
                "class TestPort(unittest.TestCase):\n"
                "    def test_port_roundtrip(self):\n"
                "        p = SharedPort()\n        p.put('a', '1')\n        self.assertEqual(p.get('a'), '1')\n"
                "    def test_port_rejects_nil(self):\n"
                "        with self.assertRaises(ValueError):\n            SharedPort('bad')\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_blob.py").write_text(
                "import unittest\nfrom pkg.port import SharedPort\nfrom pkg.blob import BlobView\n"
                "class TestBlob(unittest.TestCase):\n"
                "    def test_blob_uses_shared_port(self):\n"
                "        p = SharedPort()\n        BlobView(p).write('x', 'y')\n        self.assertEqual(BlobView(p).read('x'), 'y')\n"
                "    def test_blob_missing_key(self):\n"
                "        with self.assertRaises(KeyError):\n            BlobView(SharedPort()).read('none')\n",
                encoding="utf-8",
            )
            wo_ids = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", step1.stdout)
            self.assertEqual(len(wo_ids), 2, step1.stdout)
            done1 = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_ids[0]],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(done1.returncode, 0, done1.stdout + done1.stderr)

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
            done2 = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_ids[1]],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(done2.returncode, 0, done2.stdout + done2.stderr)

            step_w2 = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertIn("02-guard#02.2", step_w2.stdout)
            wo_w2 = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", step_w2.stdout)[0]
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
            done3 = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_w2],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(done3.returncode, 0, done3.stdout + done3.stderr)

            audit_step = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(audit_step.returncode, 0, audit_step.stdout + audit_step.stderr)
            self.assertIn("INDEPENDENT_AUDIT", audit_step.stdout)
            env_file = change / "acceptance" / "verification" / "envelope-1.md"
            comp_file = change / "acceptance" / "anti-patterns.tsv"
            self.assertTrue(env_file.is_file())
            self.assertTrue(comp_file.is_file())

    def test_d3_fence_and_compiler_diagnostics(self):
        load_module("osmp")
        plan_ir = load_module("plan_ir")
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_demo_repo(tmp)
            bad_plan = sample_plan_dict()
            bad_plan["domains"][0]["leaves"][0]["anchors"]["consumer"] = "tests/test_demo_symptom.py#TestDemoSymptom"
            (change / "plan.json").write_text(json.dumps(bad_plan, ensure_ascii=False, indent=2), encoding="utf-8")
            bad_step = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True)
            self.assertNotEqual(bad_step.returncode, 0)
            for token in ("R14", "机理", "处置"):
                self.assertIn(token, bad_step.stdout)

            (change / "plan.json").write_text(json.dumps(sample_plan_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, check=True)
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack],
                cwd=repo, env=env, check=True,
            )
            step_out = subprocess.run([sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)], cwd=repo, env=env, capture_output=True, text=True).stdout
            wo_first = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", step_out)[0]

            (repo / "pkg" / "blob.py").write_text(
                "import pkg.engine_kv\n"
                "# 必须绕过端口直接连底层存储\n"
                "class BlobView:\n    pass\n",
                encoding="utf-8",
            )
            app = repo / "pkg" / "app.py"
            app.write_text("# 越界修改非就绪单文件\n" + app.read_text(encoding="utf-8"), encoding="utf-8")
            (repo / "tests" / "test_demo_symptom.py").write_text(
                "import unittest\nclass TestDemoSymptom(unittest.TestCase):\n"
                "    def test_reload_keeps_blob(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            fence = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_first],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(fence.returncode, 0)
            for code in ("R17", "R02", "R38", "R37", "pkg/blob.py:1", "机理", "处置"):
                self.assertIn(code, fence.stdout, f"围栏诊断缺少 {code}：\n{fence.stdout}")

    def test_d4_full_antipattern_registry_and_lifecycle(self):
        antipattern = load_module("antipattern")
        witness = load_module("witness")
        r_files = sorted((ROOT / "references" / "anti-patterns").glob("R[0-9]*.md"))
        self.assertGreaterEqual(len(r_files), 43)
        rc, lines = antipattern.check_coverage()
        self.assertEqual(rc, 0, "\n".join(lines))

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            reg_copy = t / "registry.tsv"
            lines_reg = (ROOT / "references" / "anti-patterns" / "registry.tsv").read_text(encoding="utf-8").splitlines()
            dropped = [line for line in lines_reg if not line.startswith("R41\t")]
            reg_copy.write_text("\n".join(dropped) + "\n", encoding="utf-8")
            rc_bad, out_bad = antipattern.check_coverage(registry_path=str(reg_copy))
            self.assertNotEqual(rc_bad, 0, "\n".join(out_bad))

            ch = t / "openspec" / "changes" / "lc"
            (ch / "acceptance").mkdir(parents=True)
            (ch / "acceptance" / "claims.tsv").write_text(
                "id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\twitness\n"
                "C1\tMUST\ts\tgreen\t-\t语义边界由独立审者核对\t-\t-\t-\t-\t-\tunjudged\n",
                encoding="utf-8",
            )
            self.assertEqual(witness.check_change(str(ch))[0], 0)

    def test_d5_physical_compat_and_single_button_wiring(self):
        load_module("osmp")
        skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("validate.sh osmp step", skill_text)
        self.assertIn("validate.sh wave", skill_text)
        cov = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "checkcov", str(SCRIPTS / "rules.tsv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(cov.returncode, 0, cov.stdout + cov.stderr)
        self_change = ROOT / "openspec" / "changes" / "programmatic-stepper-engine"
        if self_change.is_dir():
            self.assertTrue((self_change / "plan.json").is_file(), "本变更缺少自举 plan.json")
            self.assertTrue((self_change / "LOGICAL_PLAN.html").is_file(), "本变更缺少自举 LOGICAL_PLAN.html")

    def test_model_cli_quote_help_not_swallowed(self):
        script = str(SCRIPTS / "osmp.py")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            cdir = repo / "openspec" / "changes" / "demo-help-quote"
            cdir.mkdir(parents=True)

            # --quote "--help" 与 "-h" 不得误触发帮助而返回假成功 usage
            for val in ("--help", "-h"):
                proc = subprocess.run(
                    [
                        sys.executable, script, "model", "contribute", str(cdir),
                        "--kind", "fact", "--quote", val, "--contributor", "alice",
                        "--repo", str(repo), "--json",
                    ],
                    capture_output=True, text=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertFalse(proc.stdout.startswith("usage:"), proc.stdout)
                payload = json.loads(proc.stdout)
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["command"], "contribute")
                self.assertEqual(payload["result"]["raw_quote"], val)

            # 缺必填参数时，--quote "--help" 必须报 rc=2 而非假成功 0
            missing = subprocess.run(
                [
                    sys.executable, script, "model", "contribute", str(cdir),
                    "--kind", "fact", "--quote", "--help", "--repo", str(repo),
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(missing.returncode, 2, missing.stdout + missing.stderr)
            self.assertFalse(missing.stdout.startswith("usage:"), missing.stdout)

            # 其他带值选项（如 research register --topic "--help"）亦不得误吞
            reg = subprocess.run(
                [
                    sys.executable, script, "model", "research", str(cdir), "register",
                    "--topic", "--help", "--question", "check arg parsing",
                    "--repo", str(repo), "--json",
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(reg.returncode, 0, reg.stdout + reg.stderr)
            reg_payload = json.loads(reg.stdout)
            self.assertTrue(reg_payload["ok"])
            self.assertEqual(reg_payload["task"]["topic"], "--help")

            # 独立 --help / -h 仍应正常输出 usage 并返回 0
            for args in (
                ["model", "--help"],
                ["model", "contribute", "--help"],
                ["model", "contribute", str(cdir), "--kind", "fact", "--quote", "--help", "--contributor", "alice", "--help"],
            ):
                hlp = subprocess.run([sys.executable, script, *args], capture_output=True, text=True)
                self.assertEqual(hlp.returncode, 0, hlp.stdout + hlp.stderr)
                self.assertIn("usage: osmp.py model", hlp.stdout)


if __name__ == "__main__":
    unittest.main()
