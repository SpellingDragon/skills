"""arch-logic-delta-review 用户视角端到端直译症状锚（W0 首日红锚，收尾全绿）。

D1: Plan IR v2 建模 ADR、架构端口与边增量、状态主权、双核心逻辑分叉与转移异常三态，拦截 v1 废弃字段与无叶映射增量，导出审阅焦点与确认摘要。
D2: LOGICAL_PLAN.html 离线自包含渲染 C4 渐进披露四视图、同构叠加架构 Diff、对齐时序分叉与状态转移异常三态 Diff 及勾选解锁签字台。
D3: osmp step 停于签字检查点且不直吐确认摘要明文，osmp sign 无有效 --ack 拒签并报 R42，双凭证匹配方写入签字锁。
D4: plan_compile 编译完整设计增量入 design.md 且消除硬编码套话，osmp done 以 AST 实测拦截删除边残留依赖、闭合模式暗边与端口符号缺失并报 R43。
D5: R42/R43 反模式档案、antipattern coverage、checkcov、SKILL.md 接线与本变更纯 v2 自举闭合。
"""
import copy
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
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def load_module(name: str):
    return __import__(name)


def init_git_repo(repo: Path) -> dict:
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, env=env, check=True)
    return env


def commit_all(repo: Path, env: dict, msg: str = "baseline") -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, env=env, check=True)


def sample_v2_plan_dict() -> dict:
    return {
        "change": "demo-v2",
        "why": "以单一权威存储端口替代遗留直连键值字典，闭合架构状态主权、核心逻辑分叉与交单精化围栏。",
        "symptom": {
            "user_quotes": [
                {"id": "S1", "quote": "重开视图实例后读取已写入原文返回空值，跨实例状态断裂。"},
                {"id": "S2", "quote": "架构图声明删除旧存储依赖并开启闭合边界，代码仍残留旧导入或私拉暗边。"},
            ],
            "anchor_test": {
                "command": "python3 -m unittest tests.test_demo_symptom.TestDemoSymptom.test_reload_uses_shared_port -v",
                "test_cases": ["test_reload_uses_shared_port"],
                "red_log": "acceptance/red/demo-day1.log",
            },
            "must_answer_no": {
                "question": "若全部叶任务与门禁全绿归档，是否仍可能残留旧直连存储依赖、未声明跨模块暗边、端口符号缺失或未经焦点确认盲签？",
                "answer": "不会——plan_ir 强制非 keep 增量绑定承载叶并导出焦点摘要，osmp sign 拦截缺失 --ack 盲签，osmp done 以 AST 实测清零删除边与暗边并核验端口公开符号。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "采用 SharedPort 作为单一权威状态源并移除 legacy_kv 直连依赖",
                "decision": "新增 SharedPort 端口承载键值权威状态，将 blob 到 legacy_kv 依赖边标为 remove，并开启 strict_edges 闭合跨模块拓扑。",
                "rejected_alternatives": [
                    {
                        "option": "保留 blob 对 legacy_kv 的双写兜底分支",
                        "reason": "双写兜底制造第二状态源，违背单一权威真源设计。",
                    }
                ],
                "tradeoff": "需要在 01-core#01.1 一次性迁移 BlobView 读写委托并补齐端口单测。",
                "high_risk": True,
                "leaves": ["01-core#01.1"],
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": [
                {
                    "id": "port",
                    "path_prefix": "pkg/port.py",
                    "role": "共享存储抽象端口与单一权威键值容器",
                    "op": "add",
                    "leaves": ["01-core#01.1"],
                    "ports": [
                        {
                            "name": "shared_storage_port",
                            "signature": "SharedPort.put(key: str, val: str) -> None / SharedPort.get(key: str) -> str",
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
                    "role": "面向调用方的原文读写视图投影",
                    "op": "modify",
                    "leaves": ["01-core#01.1"],
                    "ports": [
                        {
                            "name": "blob_projection_api",
                            "signature": "BlobView(port: SharedPort).write(key: str, val: str) -> None / read(key: str) -> str",
                            "symbols": ["BlobView"],
                            "op": "modify",
                            "breaking": False,
                            "leaves": ["01-core#01.1"],
                        }
                    ],
                },
                {
                    "id": "legacy_kv",
                    "path_prefix": "pkg/legacy_kv.py",
                    "role": "历史遗留局部键值字典模块",
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "legacy_kv_store",
                            "signature": "LegacyKV.store: dict[str, str]",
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
                    "role": "正交独立读取指标计数器模块",
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "metrics_counter",
                            "signature": "Counter.add(n: int) -> int",
                            "symbols": ["Counter"],
                            "op": "keep",
                            "breaking": False,
                            "leaves": [],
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
                    "reason": "BlobView 通过 SharedPort 读写权威状态",
                    "leaves": ["01-core#01.1"],
                },
                {
                    "from": "blob",
                    "to": "legacy_kv",
                    "contract": "legacy_kv_store",
                    "op": "remove",
                    "reason": "移除 BlobView 对局部 LegacyKV 的历史直连依赖",
                    "leaves": ["01-core#01.1"],
                },
            ],
            "forbidden_edges": [
                {
                    "from": "port",
                    "to": "blob",
                    "reason": "底层权威端口禁止反向依赖上层视图投影",
                }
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
                    "invalidated_by": "SharedPort.put 写入新键值更新权威字典",
                    "rebuilt_by": "BlobView.read 实时委托 SharedPort.get 读取最新原文",
                    "op": "modify",
                    "leaves": ["01-core#01.1"],
                },
            ],
        },
        "core_logic": {
            "sequences": [
                {
                    "id": "SEQ-RELOAD-READ",
                    "title": "重开实例后原文读取控制流分叉对比",
                    "participants": ["Caller", "blob", "legacy_kv", "port"],
                    "shared_prefix": [
                        {
                            "from": "Caller",
                            "to": "blob",
                            "action": "写入 doc1 原文后重新构造 BlobView 实例并发起 read(doc1)",
                        }
                    ],
                    "fork": {
                        "divergence_point": "BlobView 构造与读取时的底层存储状态绑定策略",
                        "guard_before": "v1 每次构造私自新建独立 LegacyKV 字典实例",
                        "branch_before": [
                            {
                                "from": "blob",
                                "to": "legacy_kv",
                                "action": "查询新建空 LegacyKV 字典返回空值导致原文丢失",
                                "note": "跨实例状态孤岛",
                            }
                        ],
                        "guard_after": "v2 统一绑定外部注入的 SharedPort 权威实例",
                        "branch_after": [
                            {
                                "from": "blob",
                                "to": "port",
                                "action": "调用 SharedPort.get 从共享权威容器读回已提交原文",
                                "note": "重开实例读写一致",
                            }
                        ],
                        "equivalence": "behavioral_change",
                    },
                    "shared_suffix": [
                        {
                            "from": "blob",
                            "to": "Caller",
                            "action": "向调用方返回读取结果或抛出显式键缺失异常",
                        }
                    ],
                    "leaves": ["01-core#01.1"],
                }
            ],
            "state_machines": [
                {
                    "id": "SM-PORT-LIFECYCLE",
                    "title": "SharedPort 键值写入与异常后置三态状态机",
                    "states": ["EMPTY", "POPULATED", "REJECTED"],
                    "invariants": [
                        "SharedPort.data 为进程内键值状态的唯一权威真源，BlobView 不缓存局部副本"
                    ],
                    "transitions": [
                        {
                            "id": "T-WRITE-VALIDATED",
                            "from_state": "EMPTY",
                            "to_state": "POPULATED",
                            "event": "SharedPort.put(key, val)",
                            "guard": "key 为非空字符串",
                            "action": "写入 SharedPort.data[key] = val 并供所有视图投影一致读取",
                            "op": "modify",
                            "failure_post": {
                                "disk": "内存型端口不产生任何磁盘残留文件或半截快照",
                                "memory": "拒绝空键并抛出 ValueError，SharedPort.data 原有字典内容保持零污染",
                                "retry": "传入合法非空 key 重新调用 put 即可幂等完成写入",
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
                "title": "SharedPort 权威读写与 BlobView 跨实例一致投影",
                "when": "通过 BlobView 写入原文后重开视图实例读取，或向 SharedPort 传入空键与缺失键",
                "then": "重开实例完整读回已写入原文，空键写入抛 ValueError 且缺失键读取抛 KeyError",
                "witness": "test",
                "leaf": "01-core#01.1",
                "test": "test_shared_port_put_get",
                "command": "python3 -m unittest tests.test_core_port.TestCorePort.test_shared_port_put_get tests.test_core_port.TestCorePort.test_shared_port_rejects_empty_and_missing -v",
                "red_log": "acceptance/red/C1.log",
                "mutation": "acceptance/mutations/C1.diff",
                "require": "-",
                "forbid": "-",
            }
        ],
        "domains": [
            {
                "id": "01-core",
                "milestone": "M1: 落地 SharedPort 权威端口并切断 legacy_kv 直连边",
                "responsibility": "兑现 SharedPort 公开符号与读写校验，改造 BlobView 仅依赖 pkg.port",
                "depends_on": [],
                "interface": "pkg.port.SharedPort / pkg.blob.BlobView",
                "forbidden": "禁止残留 pkg.legacy_kv 导入或私拉未声明跨模块依赖",
                "capability": "gates",
                "design_notes": "单叶闭合端口新增、旧边移除与视图改造。",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "实现 SharedPort 读写与空键校验并改造 BlobView 移除 legacy_kv 依赖",
                        "symptom_ids": ["S1", "S2"],
                        "depends_on": [],
                        "touches": ["pkg/port.py", "pkg/blob.py", "tests/test_core_port.py"],
                        "verify": "python3 -m unittest tests.test_core_port.TestCorePort.test_shared_port_put_get tests.test_core_port.TestCorePort.test_shared_port_rejects_empty_and_missing -v",
                        "anchors": {
                            "pos": ["test_shared_port_put_get"],
                            "neg": ["test_shared_port_rejects_empty_and_missing"],
                            "consumer": "pkg/blob.py#BlobView",
                        },
                    }
                ],
            }
        ],
        "f_gates": {
            "allowed_roots": ["openspec", "pkg", "tests"],
        },
    }


def setup_v2_demo_repo(tmp: str):
    repo = Path(tmp) / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    change = repo / "openspec" / "changes" / "demo-v2"
    change.mkdir(parents=True)

    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "legacy_kv.py").write_text(
        "class LegacyKV:\n"
        "    def __init__(self):\n"
        "        self.store = {}\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "port.py").write_text(
        "class SharedPort:\n"
        "    def __init__(self):\n"
        "        self.data = {}\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "blob.py").write_text(
        "import pkg.legacy_kv\n\n"
        "class BlobView:\n"
        "    def __init__(self, port=None):\n"
        "        self.local = pkg.legacy_kv.LegacyKV()\n"
        "    def write(self, key, val):\n"
        "        self.local.store[key] = val\n"
        "    def read(self, key):\n"
        "        return self.local.store.get(key)\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "metrics.py").write_text(
        "class Counter:\n"
        "    def add(self, n):\n"
        "        return n\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_demo_symptom.py").write_text(
        "import unittest\n"
        "from pkg.port import SharedPort\n"
        "from pkg.blob import BlobView\n\n"
        "class TestDemoSymptom(unittest.TestCase):\n"
        "    def test_reload_uses_shared_port(self):\n"
        "        shared = SharedPort()\n"
        "        first = BlobView(shared)\n"
        "        first.write('doc1', 'payload')\n"
        "        reopened = BlobView(shared)\n"
        "        self.assertEqual(reopened.read('doc1'), 'payload')\n",
        encoding="utf-8",
    )
    plan = sample_v2_plan_dict()
    (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    env = init_git_repo(repo)
    commit_all(repo, env, "init v2 demo repo")
    return repo, change, env


class TestArchLogicDeltaDirect(unittest.TestCase):
    def test_d1_ir_models_arch_ownership_and_core_logic_deltas_and_rejects_v1(self):
        plan_ir = load_module("plan_ir")
        v2_plan = sample_v2_plan_dict()
        self.assertNotIn("dataflow", v2_plan)
        self.assertNotIn("allow_edges", v2_plan["architecture"])

        rc, lines = plan_ir.validate_plan(v2_plan)
        self.assertEqual(rc, 0, "\n".join(lines))

        self.assertTrue(hasattr(plan_ir, "derive_review_checkpoints"), "缺少 derive_review_checkpoints")
        self.assertTrue(hasattr(plan_ir, "review_ack_digest"), "缺少 review_ack_digest")

        checkpoints = plan_ir.derive_review_checkpoints(v2_plan)
        self.assertIsInstance(checkpoints, list)
        self.assertGreaterEqual(len(checkpoints), 5)
        self.assertTrue(all(isinstance(item, dict) for item in checkpoints))
        serialized = json.dumps(checkpoints, ensure_ascii=False).lower()
        self.assertIn("adr", serialized)
        self.assertTrue(
            any(tok in serialized for tok in ("state_ownership", "ownership", "authority", "shared_kv_state")),
            serialized,
        )
        self.assertTrue(
            any(tok in serialized for tok in ("breaking_port", "breaking", "shared_storage_port", "sharedport")),
            serialized,
        )
        self.assertTrue(
            any(tok in serialized for tok in ("state_machine", "sm-port-lifecycle", "t-write-validated", "failure_post")),
            serialized,
        )
        self.assertTrue(
            any(tok in serialized for tok in ("sequence_fork", "sequence", "fork", "seq-reload-read")),
            serialized,
        )

        ack = plan_ir.review_ack_digest(v2_plan)
        self.assertIsInstance(ack, str)
        self.assertRegex(ack, r"^[0-9a-f]{8,64}$")

        with_dataflow = copy.deepcopy(v2_plan)
        with_dataflow["dataflow"] = {"before": ["v1 old"], "after": ["v1 new"]}
        rc_df, lines_df = plan_ir.validate_plan(with_dataflow)
        self.assertNotEqual(rc_df, 0)
        self.assertIn("[plan:废弃字段残留]", "\n".join(lines_df))

        with_allow_edges = copy.deepcopy(v2_plan)
        with_allow_edges["architecture"]["allow_edges"] = [
            {"from": "blob", "to": "port", "reason": "legacy allow_edges"}
        ]
        rc_ae, lines_ae = plan_ir.validate_plan(with_allow_edges)
        self.assertNotEqual(rc_ae, 0)
        self.assertIn("[plan:废弃字段残留]", "\n".join(lines_ae))

        unmapped_edge = copy.deepcopy(v2_plan)
        unmapped_edge["architecture"]["edges"][0]["leaves"] = []
        rc_edge, lines_edge = plan_ir.validate_plan(unmapped_edge)
        self.assertNotEqual(rc_edge, 0)
        self.assertIn("[plan:增量缺叶映射]", "\n".join(lines_edge))

        unmapped_transition = copy.deepcopy(v2_plan)
        unmapped_transition["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = []
        rc_tr, lines_tr = plan_ir.validate_plan(unmapped_transition)
        self.assertNotEqual(rc_tr, 0)
        self.assertIn("[plan:增量缺叶映射]", "\n".join(lines_tr))

    def test_d2_html_progressive_disclosure_and_unified_diff_rendering(self):
        logical_view = load_module("logical_view")
        v2_plan = sample_v2_plan_dict()
        with tempfile.TemporaryDirectory() as tmp:
            change_dir = Path(tmp) / "openspec" / "changes" / "demo-v2"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps(v2_plan, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            try:
                rc, lines, html_out = logical_view.render_html(str(change_dir))
            except KeyError as exc:
                self.fail(f"logical_view.render_html 仍硬编码访问已废弃 v1 字段: {exc}")
            self.assertEqual(rc, 0, "\n".join(lines))
            html_file = change_dir / "LOGICAL_PLAN.html"
            self.assertTrue(html_file.is_file())
            html = html_out or html_file.read_text(encoding="utf-8")

            self.assertNotRegex(html, r"<(?:script|link)\b[^>]+https?://")

            for view_anchor in (
                'id="answer"',
                'data-unit-id="unit:architecture:diff"',
                'data-unit-id="unit:sequence:',
                'id="work-orders-dag"',
            ):
                self.assertIn(view_anchor, html)
            self.assertLess(html.index('id="answer"'), html.index('data-unit-id="unit:architecture:diff"'))
            self.assertLess(html.index('data-unit-id="unit:architecture:diff"'), html.index('data-unit-id="unit:sequence:'))
            self.assertLess(html.index('data-unit-id="unit:sequence:'), html.index('id="work-orders-dag"'))

            self.assertTrue("op-add" in html or "+ ADD" in html, "缺少新增架构染色标记")
            self.assertTrue("op-modify" in html or "~ MOD" in html, "缺少修改架构染色标记")
            self.assertTrue("op-remove" in html or "- DEL" in html, "缺少删除架构染色标记")
            self.assertIn("authority", html.lower())
            self.assertIn("projection", html.lower())

            fork = v2_plan["core_logic"]["sequences"][0]["fork"]
            self.assertIn(fork["divergence_point"], html)
            self.assertIn(fork["branch_before"][0]["action"], html)
            self.assertIn(fork["branch_after"][0]["action"], html)

            fpost = v2_plan["core_logic"]["state_machines"][0]["transitions"][0]["failure_post"]
            for state_key in ("disk", "memory", "retry"):
                self.assertIn(state_key, html.lower())
                self.assertIn(fpost[state_key], html)

            self.assertIn("--ack", html)
            self.assertIn("checkbox", html.lower())

    def test_d3_active_design_review_checkpoints_gate_osmp_sign(self):
        osmp = load_module("osmp")
        plan_ir = load_module("plan_ir")
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_v2_demo_repo(tmp)
            rc, lines, step_out = osmp.cmd_step(str(change), repo_root=str(repo))
            self.assertEqual(rc, 0, step_out + "\n" + "\n".join(lines))
            self.assertIn("HUMAN_SIGN_CHECKPOINT", step_out)

            self.assertTrue(hasattr(plan_ir, "review_ack_digest"), "缺少 review_ack_digest")
            plan = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(plan)
            ack = plan_ir.review_ack_digest(plan)
            self.assertNotIn(f"--ack {ack}", step_out)

            no_ack = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(no_ack.returncode, 0)
            self.assertIn("[osmp:审阅焦点未确认]", no_ack.stdout + no_ack.stderr)
            self.assertIn("R42", no_ack.stdout + no_ack.stderr)

            wrong_ack = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", "deadbeef"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(wrong_ack.returncode, 0)
            self.assertIn("[osmp:审阅焦点未确认]", wrong_ack.stdout + wrong_ack.stderr)
            self.assertIn("R42", wrong_ack.stdout + wrong_ack.stderr)

            good_sign = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(good_sign.returncode, 0, good_sign.stdout + good_sign.stderr)
            lock_path = change / ".osmp" / "plan.lock.json"
            self.assertTrue(lock_path.is_file())
            lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
            self.assertEqual(lock_data.get("ack_digest"), ack)

    def test_d4_compile_and_ast_refinement_fence_prevent_arch_drift(self):
        plan_compile = load_module("plan_compile")
        plan_ir = load_module("plan_ir")
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, env = setup_v2_demo_repo(tmp)
            rc_comp, comp_lines = plan_compile.compile_change(str(change), repo_root=str(repo))
            self.assertEqual(rc_comp, 0, "\n".join(comp_lines))

            design_path = change / "design.md"
            self.assertTrue(design_path.is_file())
            design_md = design_path.read_text(encoding="utf-8")
            plan = sample_v2_plan_dict()
            self.assertNotIn("单一真源契约与门禁约束", design_md)
            self.assertIn(plan["adrs"][0]["title"], design_md)
            self.assertIn(plan["architecture"]["modules"][0]["ports"][0]["signature"], design_md)
            self.assertIn("authority", design_md.lower())
            self.assertIn("projection", design_md.lower())
            self.assertIn(plan["core_logic"]["sequences"][0]["fork"]["divergence_point"], design_md)
            fpost = plan["core_logic"]["state_machines"][0]["transitions"][0]["failure_post"]
            for state_key in ("disk", "memory", "retry"):
                self.assertIn(fpost[state_key], design_md)

            step_init = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(step_init.returncode, 0, step_init.stdout + step_init.stderr)
            self.assertTrue(hasattr(plan_ir, "review_ack_digest"), "缺少 review_ack_digest")
            loaded = plan_ir.load_plan(str(change))
            sha = plan_ir.semantic_hash(loaded)
            ack = plan_ir.review_ack_digest(loaded)
            signed = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "sign", str(change), "--sha256", sha, "--ack", ack],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)

            step_wo = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "step", str(change)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(step_wo.returncode, 0, step_wo.stdout + step_wo.stderr)
            wo_matches = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", step_wo.stdout)
            self.assertTrue(wo_matches, step_wo.stdout)
            wo_id = wo_matches[0]

            valid_port_code = (
                "class SharedPort:\n"
                "    def __init__(self):\n"
                "        self.data = {}\n"
                "    def put(self, key: str, val: str) -> None:\n"
                "        if not isinstance(key, str) or not key.strip():\n"
                "            raise ValueError('empty key')\n"
                "        self.data[key] = val\n"
                "    def get(self, key: str) -> str:\n"
                "        return self.data[key]\n"
            )
            (repo / "pkg" / "port.py").write_text(valid_port_code, encoding="utf-8")
            (repo / "tests" / "test_core_port.py").write_text(
                "import unittest\n"
                "from pkg.port import SharedPort\n"
                "from pkg.blob import BlobView\n\n"
                "class TestCorePort(unittest.TestCase):\n"
                "    def test_shared_port_put_get(self):\n"
                "        shared = SharedPort()\n"
                "        BlobView(shared).write('k1', 'v1')\n"
                "        self.assertEqual(BlobView(shared).read('k1'), 'v1')\n"
                "    def test_shared_port_rejects_empty_and_missing(self):\n"
                "        shared = SharedPort()\n"
                "        with self.assertRaises(ValueError):\n"
                "            shared.put('', 'v')\n"
                "        with self.assertRaises(KeyError):\n"
                "            BlobView(shared).read('missing')\n",
                encoding="utf-8",
            )

            (repo / "pkg" / "blob.py").write_text(
                "import pkg.legacy_kv\n"
                "from pkg.port import SharedPort\n\n"
                "class BlobView:\n"
                "    def __init__(self, port=None):\n"
                "        self.port = port if port is not None else SharedPort()\n"
                "    def write(self, key: str, val: str) -> None:\n"
                "        self.port.put(key, val)\n"
                "    def read(self, key: str) -> str:\n"
                "        return self.port.get(key)\n",
                encoding="utf-8",
            )
            done_removed = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_id],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(done_removed.returncode, 0)
            out_removed = done_removed.stdout + done_removed.stderr
            self.assertIn("[osmp:删除边残留依赖]", out_removed)
            self.assertIn("R43", out_removed)

            (repo / "pkg" / "blob.py").write_text(
                "import pkg.metrics\n"
                "from pkg.port import SharedPort\n\n"
                "class BlobView:\n"
                "    def __init__(self, port=None):\n"
                "        self.port = port if port is not None else SharedPort()\n"
                "    def write(self, key: str, val: str) -> None:\n"
                "        self.port.put(key, val)\n"
                "    def read(self, key: str) -> str:\n"
                "        return self.port.get(key)\n",
                encoding="utf-8",
            )
            done_shadow = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_id],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(done_shadow.returncode, 0)
            out_shadow = done_shadow.stdout + done_shadow.stderr
            self.assertIn("[osmp:未声明跨模块暗边]", out_shadow)
            self.assertIn("R43", out_shadow)

            (repo / "pkg" / "port.py").write_text(
                "class UnexportedBuffer:\n"
                "    pass\n",
                encoding="utf-8",
            )
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.port\n\n"
                "class BlobView:\n"
                "    def __init__(self, port=None):\n"
                "        self.port = port\n"
                "    def write(self, key: str, val: str) -> None:\n"
                "        self.port.put(key, val)\n"
                "    def read(self, key: str) -> str:\n"
                "        return self.port.get(key)\n",
                encoding="utf-8",
            )
            done_port = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_id],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(done_port.returncode, 0)
            out_port = done_port.stdout + done_port.stderr
            self.assertIn("[osmp:端口符号未兑现]", out_port)
            for diag_token in ("R43", "机理", "处置"):
                self.assertIn(diag_token, out_port)

            (repo / "pkg" / "port.py").write_text(valid_port_code, encoding="utf-8")
            (repo / "pkg" / "blob.py").write_text(
                "from pkg.port import SharedPort\n\n"
                "class BlobView:\n"
                "    def __init__(self, port=None):\n"
                "        self.port = port if port is not None else SharedPort()\n"
                "    def write(self, key: str, val: str) -> None:\n"
                "        self.port.put(key, val)\n"
                "    def read(self, key: str) -> str:\n"
                "        return self.port.get(key)\n",
                encoding="utf-8",
            )
            done_ok = subprocess.run(
                [sys.executable, str(SCRIPTS / "osmp.py"), "done", str(change), "--order", wo_id],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(done_ok.returncode, 0, done_ok.stdout + done_ok.stderr)

    def test_d5_r43_checkcov_and_self_bootstrap_closure(self):
        plan_ir = load_module("plan_ir")
        rids = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "r-ids", str(ROOT / "references" / "anti-patterns")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(rids.returncode, 0, rids.stdout + rids.stderr)
        self.assertEqual(len(list((ROOT / "references" / "anti-patterns").glob("R42-*.md"))), 1, "缺少 R42 档案")
        self.assertEqual(len(list((ROOT / "references" / "anti-patterns").glob("R43-*.md"))), 1, "缺少 R43 档案")

        ap_cov = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "antipattern", "coverage"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ap_cov.returncode, 0, ap_cov.stdout + ap_cov.stderr)

        check_cov = subprocess.run(
            ["bash", str(SCRIPTS / "validate.sh"), "checkcov", str(SCRIPTS / "rules.tsv")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(check_cov.returncode, 0, check_cov.stdout + check_cov.stderr)

        skill_md = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for keyword in ("--ack", "R42", "R43"):
            self.assertIn(keyword, skill_md)

        self_change = ROOT / "openspec" / "changes" / "arch-logic-delta-review"
        if self_change.is_dir():
            raw_self = json.loads((self_change / "plan.json").read_text(encoding="utf-8"))
            self.assertNotIn("dataflow", raw_self)
            self.assertNotIn("allow_edges", raw_self.get("architecture", {}))
            rc_self, lines_self = plan_ir.validate_plan(
                plan_ir.load_plan(str(self_change)),
                repo_root=str(ROOT),
                change_dir=str(self_change),
            )
            self.assertEqual(rc_self, 0, "\n".join(lines_self))
            self_html = self_change / "LOGICAL_PLAN.html"
            self.assertTrue(self_html.is_file())
            self.assertIn('id="view-review"', self_html.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
