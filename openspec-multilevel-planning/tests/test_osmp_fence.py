"""子代理交单五重反模式围栏与 F 收尾核验测试（04.2 [C35]）。"""
import hashlib
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load_osmp():
    try:
        import osmp
        return osmp
    except ImportError as exc:
        raise AssertionError(f"osmp 尚未实现: {exc}")


def prepare_signed_repo(tmp: str):
    import osmp
    import plan_ir
    from tests.test_osmp_direct import setup_demo_repo

    repo, change, env = setup_demo_repo(tmp)
    osmp.cmd_step(str(change), repo_root=str(repo))
    plan = plan_ir.load_plan(str(change))
    sha = plan_ir.semantic_hash(plan)
    ack = plan_ir.review_ack_digest(plan)
    rc, lines = osmp.cmd_sign(str(change), sha, given_ack=ack, repo_root=str(repo))
    assert rc == 0, "\n".join(lines)
    rc_s, _, out_s = osmp.cmd_step(str(change), repo_root=str(repo))
    assert rc_s == 0, out_s
    wos = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", out_s)
    return repo, change, env, wos


def write_clean_wo1_impl(repo: Path):
    (repo / "pkg" / "port.py").write_text(
        "class SharedPort:\n"
        "    def __init__(self, store=None):\n"
        "        if store is None:\n            store = {}\n"
        "        if not isinstance(store, dict):\n            raise ValueError('bad')\n"
        "        self.data = store\n"
        "    def put(self, k, v):\n        self.data[k] = v\n"
        "    def get(self, k):\n        return self.data[k]\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "blob.py").write_text(
        "class BlobView:\n"
        "    def __init__(self, port):\n        self.port = port\n"
        "    def write(self, k, v):\n        self.port.put(k, v)\n"
        "    def read(self, k):\n        return self.port.get(k)\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_port.py").write_text(
        "import unittest\nfrom pkg.port import SharedPort\n"
        "class TestPort(unittest.TestCase):\n"
        "    def test_port_roundtrip(self):\n"
        "        p = SharedPort()\n        p.put('k', 'v')\n        self.assertEqual(p.get('k'), 'v')\n"
        "    def test_port_rejects_nil(self):\n"
        "        with self.assertRaises(ValueError):\n            SharedPort('bad')\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_blob.py").write_text(
        "import unittest\nfrom pkg.port import SharedPort\nfrom pkg.blob import BlobView\n"
        "class TestBlob(unittest.TestCase):\n"
        "    def test_blob_uses_shared_port(self):\n"
        "        p = SharedPort()\n        BlobView(p).write('a', 'b')\n        self.assertEqual(BlobView(p).read('a'), 'b')\n"
        "    def test_blob_missing_key(self):\n"
        "        with self.assertRaises(KeyError):\n            BlobView(SharedPort()).read('missing')\n",
        encoding="utf-8",
    )


def write_clean_wo2_impl(repo: Path):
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


class TestOsmpFence(unittest.TestCase):
    def test_done_fence_passes_clean_work_order_and_updates_ledger(self):
        osmp = load_osmp()
        import plan_compile

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertEqual(rc, 0, out)
            self.assertIn("NEXT_TASK_TYPE: OMEGA_FIVE_CHECKS_AND_STEP", out)
            self.assertIn("EXECUTOR_ROLE: OMEGA", out)
            proven = plan_compile.proven_leaves(change)
            self.assertIn("01-core#01.1", proven)
            self.assertIn("01-core#01.2", proven)

    def test_done_rejects_out_of_bounds_touch_and_forbidden_import(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            app = repo / "pkg" / "app.py"
            app.write_text(app.read_text(encoding="utf-8") + "VERSION = 2\n", encoding="utf-8")
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.engine_kv\n" + (repo / "pkg" / "blob.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, out)
            for token in ("R17", "R02", "pkg/blob.py:1", "机理", "处置"):
                self.assertIn(token, out)

    def test_done_rejects_tampered_symptom_anchor_and_unregistered_comment(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            (repo / "pkg" / "blob.py").write_text(
                "# 禁止任何外部调用绕开本缓存\n" + (repo / "pkg" / "blob.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (repo / "tests" / "test_demo_symptom.py").write_text(
                "import unittest\nclass TestDemoSymptom(unittest.TestCase):\n"
                "    def test_reload_keeps_blob(self):\n        self.assertEqual(1, 1)\n",
                encoding="utf-8",
            )
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, out)
            for token in ("R38", "R37", "机理", "处置"):
                self.assertIn(token, out)

    def test_done_only_out_of_bounds_rule(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            app = repo / "pkg" / "app.py"
            app.write_text(app.read_text(encoding="utf-8") + "VERSION = 2\n", encoding="utf-8")
            rc, lines, _ = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual([ln for ln in lines if ln.startswith("FAIL ") and ln.endswith("[osmp:写面越界]")], lines[:1])

    def test_done_tolerates_concurrent_sibling_dirty_files(self):
        osmp = load_osmp()
        import plan_compile

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            self.assertEqual(len(wos), 2)
            write_clean_wo1_impl(repo)
            write_clean_wo2_impl(repo)
            rc2, lines2, out2 = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertEqual(rc2, 0, out2)
            self.assertFalse([ln for ln in lines2 if ln.endswith("[osmp:写面越界]")])
            rc1, _, out1 = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertEqual(rc1, 0, out1)
            proven = plan_compile.proven_leaves(change)
            for fid in ("01-core#01.1", "01-core#01.2", "02-guard#02.1"):
                self.assertIn(fid, proven)

    def _prepare_dir_touch_repo(self, tmp: str):
        osmp = load_osmp()
        import plan_ir
        from tests.test_osmp_direct import commit_all, setup_demo_repo

        repo, change, env = setup_demo_repo(tmp)
        (repo / "openspec" / "specs" / "sub").mkdir(parents=True)
        (repo / "openspec" / "specs" / "sub" / "nested.md").write_text("old spec\n", encoding="utf-8")
        (repo / "openspec" / "specs" / "中文规范.md").write_text("旧中文规范\n", encoding="utf-8")
        (repo / "openspec" / "notes").mkdir(parents=True)
        (repo / "openspec" / "notes" / "keep.md").write_text("keep\n", encoding="utf-8")
        (repo / "openspec" / "notes" / "edit.md").write_text("v1\n", encoding="utf-8")
        (repo / "openspec" / "notes" / "中文修改.md").write_text("初版\n", encoding="utf-8")
        (repo / "openspec" / "notes" / "drop.md").write_text("drop\n", encoding="utf-8")

        plan = json.loads((change / "plan.json").read_text(encoding="utf-8"))
        plan["domains"][0]["leaves"][0]["touches"] = [
            "./pkg/port.py",
            "tests/test_port.py",
            "openspec/specs",
            "openspec/notes/",
        ]
        (change / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        commit_all(repo, env, "add directory touch fixtures")

        osmp.cmd_step(str(change), repo_root=str(repo))
        loaded = plan_ir.load_plan(str(change))
        rc, lines = osmp.cmd_sign(
            str(change),
            plan_ir.semantic_hash(loaded),
            given_ack=plan_ir.review_ack_digest(loaded),
            repo_root=str(repo),
        )
        self.assertEqual(rc, 0, "\n".join(lines))
        rc_s, _, out_s = osmp.cmd_step(str(change), repo_root=str(repo))
        self.assertEqual(rc_s, 0, out_s)
        wos = re.findall(r"WORK_ORDER:\s*(WO-[A-Za-z0-9_-]+)", out_s)
        self.assertEqual(len(wos), 2)
        return repo, change, wos

    def test_done_directory_touch_expands_proven_hashes_for_next_order(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, wos = self._prepare_dir_touch_repo(tmp)
            write_clean_wo1_impl(repo)
            shutil.rmtree(repo / "openspec" / "specs")
            (repo / "openspec" / "notes" / "edit.md").write_text("v2\n", encoding="utf-8")
            (repo / "openspec" / "notes" / "中文修改.md").write_text("新版\n", encoding="utf-8")
            (repo / "openspec" / "notes" / "drop.md").unlink()
            (repo / "openspec" / "notes" / "added.md").write_text("new\n", encoding="utf-8")

            rc1, _, out1 = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertEqual(rc1, 0, out1)

            proven_hashes = json.loads((change / ".osmp" / "proven-touches.json").read_text(encoding="utf-8"))
            for bad_key in ("openspec/specs", "openspec/notes", "openspec/notes/", "./pkg/port.py"):
                self.assertNotIn(bad_key, proven_hashes)
            self.assertEqual(proven_hashes.get("openspec/specs/sub/nested.md"), "__DELETED__")
            self.assertEqual(proven_hashes.get("openspec/specs/中文规范.md"), "__DELETED__")
            self.assertEqual(proven_hashes.get("openspec/notes/drop.md"), "__DELETED__")
            self.assertEqual(
                proven_hashes.get("openspec/notes/edit.md"),
                hashlib.sha256(b"v2\n").hexdigest(),
            )
            self.assertEqual(
                proven_hashes.get("openspec/notes/中文修改.md"),
                hashlib.sha256("新版\n".encode("utf-8")).hexdigest(),
            )
            self.assertEqual(
                proven_hashes.get("openspec/notes/added.md"),
                hashlib.sha256(b"new\n").hexdigest(),
            )
            self.assertIn("pkg/port.py", proven_hashes)
            self.assertNotIn("openspec/notes/keep.md", proven_hashes)

            write_clean_wo2_impl(repo)
            rc2, lines2, out2 = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertEqual(rc2, 0, out2)
            self.assertFalse([ln for ln in lines2 if ln.endswith("[osmp:写面越界]")])

    def test_done_rejects_tampering_inside_proven_directory_touch(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, wos = self._prepare_dir_touch_repo(tmp)
            write_clean_wo1_impl(repo)
            shutil.rmtree(repo / "openspec" / "specs")
            (repo / "openspec" / "notes" / "edit.md").write_text("v2\n", encoding="utf-8")
            (repo / "openspec" / "notes" / "drop.md").unlink()

            rc1, _, out1 = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertEqual(rc1, 0, out1)
            write_clean_wo2_impl(repo)

            (repo / "openspec" / "notes" / "edit.md").write_text("tampered\n", encoding="utf-8")
            rc, lines, _ = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertNotEqual(rc, 0)
            self.assertTrue(any(ln.endswith("[osmp:写面越界]") for ln in lines), lines)
            (repo / "openspec" / "notes" / "edit.md").write_text("v2\n", encoding="utf-8")

            (repo / "openspec" / "notes" / "keep.md").write_text("tampered\n", encoding="utf-8")
            rc, lines, _ = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertNotEqual(rc, 0)
            self.assertTrue(any(ln.endswith("[osmp:写面越界]") for ln in lines), lines)
            (repo / "openspec" / "notes" / "keep.md").write_text("keep\n", encoding="utf-8")

            (repo / "openspec" / "specs" / "sub").mkdir(parents=True)
            (repo / "openspec" / "specs" / "sub" / "nested.md").write_text("revived\n", encoding="utf-8")
            rc, lines, _ = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertNotEqual(rc, 0)
            self.assertTrue(any(ln.endswith("[osmp:写面越界]") for ln in lines), lines)
            shutil.rmtree(repo / "openspec" / "specs")

            (repo / "openspec" / "notes" / "extra.md").write_text("extra\n", encoding="utf-8")
            rc, lines, _ = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertNotEqual(rc, 0)
            self.assertTrue(any(ln.endswith("[osmp:写面越界]") for ln in lines), lines)
            (repo / "openspec" / "notes" / "extra.md").unlink()

            rc_ok, _, out_ok = osmp.cmd_done(str(change), wos[1], repo_root=str(repo))
            self.assertEqual(rc_ok, 0, out_ok)

    def test_done_only_forbidden_edge_rule(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.engine_kv\n" + (repo / "pkg" / "blob.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc, lines, _ = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:触犯禁止依赖边]") for ln in lines), lines)

    def test_done_only_tampered_symptom_rule(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            (repo / "tests" / "test_demo_symptom.py").write_text(
                "import unittest\nclass TestDemoSymptom(unittest.TestCase):\n"
                "    def test_reload_keeps_blob(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            rc, lines, _ = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:篡改锁定症状锚]") for ln in lines), lines)

    def test_done_rejects_unknown_work_order(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, _ = prepare_signed_repo(tmp)
            rc, lines, out = osmp.cmd_done(str(change), "WO-nonexistent", repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:工单不可执行]") for ln in lines), lines)
            self.assertIn("NEXT_TASK_TYPE: OMEGA_RESYNC_STEP", out)
            self.assertIn("EXECUTOR_ROLE: OMEGA", out)

    def test_done_rejects_failed_leaf_verification(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            # 让 test_port 失败以触发 Fence ⑤ leaf 验证未过
            (repo / "tests" / "test_port.py").write_text(
                "import unittest\nclass TestPort(unittest.TestCase):\n"
                "    def test_port_roundtrip(self):\n        self.assertEqual(1, 2)\n"
                "    def test_port_rejects_nil(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:叶验证未过]") for ln in lines), lines)
            self.assertIn("NEXT_TASK_TYPE: SUBAGENT_FENCE_REPAIR", out)
            self.assertIn("EXECUTOR_ROLE: SUBAGENT", out)
            self.assertIn("RECOMMENDED_SUBAGENT: implement", out)

    def test_done_rejects_residual_removed_edge_import(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.legacy_kv\n" + (repo / "pkg" / "blob.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, out)
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:删除边残留依赖]") for ln in lines), lines)
            self.assertIn("R43", out)

    def test_done_rejects_undeclared_strict_shadow_edge(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.metrics\n" + (repo / "pkg" / "blob.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, out)
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:未声明跨模块暗边]") for ln in lines), lines)
            self.assertIn("R43", out)

    def test_done_rejects_missing_port_symbol(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)
            (repo / "pkg" / "port.py").write_text("class MissingRenamePort:\n    pass\n", encoding="utf-8")
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.port\n\nclass BlobView:\n    def __init__(self, port):\n        self.port = port\n",
                encoding="utf-8",
            )
            rc, lines, out = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, out)
            self.assertTrue(any(ln.startswith("FAIL ") and ln.endswith("[osmp:端口符号未兑现]") for ln in lines), lines)
            self.assertIn("R43", out)

    def test_done_enforces_removed_edge_strict_shadow_edge_and_port_symbols(self):
        osmp = load_osmp()
        import plan_compile

        with tempfile.TemporaryDirectory() as tmp:
            repo, change, _, wos = prepare_signed_repo(tmp)
            write_clean_wo1_impl(repo)

            # 1. 删除边残留被拦
            (repo / "pkg" / "blob.py").write_text(
                "import pkg.legacy_kv\n" + (repo / "pkg" / "blob.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rc_rem, _, out_rem = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc_rem, 0)
            self.assertIn("[osmp:删除边残留依赖]", out_rem)

            # 2. 清理后修复为 clean 实现，交单 100% 通过
            write_clean_wo1_impl(repo)
            rc_ok, _, out_ok = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertEqual(rc_ok, 0, out_ok)
            proven = plan_compile.proven_leaves(change)
            self.assertIn("01-core#01.1", proven)
            self.assertIn("01-core#01.2", proven)

    def test_go_architecture_refinement_and_forbidden_edges(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "go.mod").write_text("module example.com/demo\n\ngo 1.24\n", encoding="utf-8")
            (repo / "api" / "plugin").mkdir(parents=True)
            (repo / "memory" / "ledger").mkdir(parents=True)
            (repo / "runtime" / "state").mkdir(parents=True)

            (repo / "api" / "plugin" / "material.go").write_text(
                'package plugin\n\nconst (\n\tPortCallRuling = "call"\n\tPortDeliveryRuling = "delivery"\n)\n\ntype Pipeline struct{}\n\nfunc NewFlow() *Pipeline { return &Pipeline{} }\nfunc (p *Pipeline) JudgeDelivery() error { return nil }\n',
                encoding="utf-8",
            )
            (repo / "memory" / "ledger" / "store.go").write_text(
                'package ledger\n\n// import "example.com/demo/runtime/state"\nimport "context"\n\nvar ErrJournalBarrier = "barrier"\n\nfunc OpenTier(ctx context.Context) error { return nil }\n',
                encoding="utf-8",
            )
            (repo / "runtime" / "state" / "seat.go").write_text(
                'package state\n\nfunc NewSeat() {}\n',
                encoding="utf-8",
            )

            plan = {
                "architecture": {
                    "strict_edges": True,
                    "modules": [
                        {
                            "id": "api_plugin",
                            "path_prefix": "api/plugin",
                            "op": "modify",
                            "ports": [{"name": "Flow", "signature": "NewFlow", "symbols": ["NewFlow", "JudgeDelivery", "PortDeliveryRuling"], "op": "modify", "breaking": True, "leaves": ["02#02.1"]}],
                        },
                        {
                            "id": "memory_ledger",
                            "path_prefix": "memory/ledger",
                            "op": "modify",
                            "ports": [{"name": "Tier", "signature": "OpenTier", "symbols": ["OpenTier", "ErrJournalBarrier"], "op": "modify", "breaking": False, "leaves": ["05#05.1"]}],
                        },
                        {
                            "id": "runtime_state",
                            "path_prefix": "runtime/state",
                            "op": "keep",
                            "ports": [{"name": "Seat", "signature": "NewSeat", "symbols": ["NewSeat"], "op": "keep", "breaking": False, "leaves": []}],
                        },
                    ],
                    "edges": [
                        {"from": "memory_ledger", "to": "runtime_state", "contract": "old", "reason": "cut reverse dep", "op": "remove", "leaves": ["05#05.1"]},
                    ],
                    "forbidden_edges": [
                        {"from": "api_plugin", "to": "runtime_state", "reason": "no upward dep"},
                    ],
                }
            }

            lines = []
            self.assertEqual(osmp._check_forbidden_edges(repo, plan, lines), 0, lines)
            self.assertEqual(osmp._check_architecture_refinement(repo, plan, {"02#02.1", "05#05.1"}, lines), 0, lines)

            # Inject removed edge + shadow edge + missing Go symbol
            (repo / "memory" / "ledger" / "store.go").write_text(
                'package ledger\n\nimport (\n\t"example.com/demo/runtime/state"\n\t"example.com/demo/api/plugin"\n)\n\nvar _ = state.NewSeat\nvar _ = plugin.NewFlow\n',
                encoding="utf-8",
            )
            err_lines = []
            bad = osmp._check_architecture_refinement(repo, plan, {"02#02.1", "05#05.1"}, err_lines)
            self.assertGreaterEqual(bad, 3, err_lines)
            joined = "\n".join(err_lines)
            self.assertIn("[osmp:删除边残留依赖]", joined)
            self.assertIn("[osmp:未声明跨模块暗边]", joined)
            self.assertIn("[osmp:端口符号未兑现]", joined)

    def test_js_esm_architecture_refinement_and_forbidden_edges(self):
        osmp = load_osmp()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "lib").mkdir(parents=True)
            (repo / "server.mjs").write_text(
                'import http from "node:http";\n'
                'import { splitRuntime, PROMPT_SAFE_MAX_BYTES } from "./lib/history.mjs";\n'
                '// import { fake } from "./lib/legacy.mjs";\n'
                'const msg = "import x from \'./lib/legacy.mjs\'";\n'
                'const re = /https?:\\/\\/example\\.com\\/foo/;\n'
                'async function handleChat(req, res) {\n'
                '  const localOnly = 1;\n'
                '  return splitRuntime(String(localOnly + PROMPT_SAFE_MAX_BYTES));\n'
                '}\n',
                encoding="utf-8",
            )
            (repo / "lib" / "history.mjs").write_text(
                'import { createHash } from "node:crypto";\n'
                'export const PROMPT_SAFE_MAX_BYTES = 32_768;\n'
                'export function splitRuntime(text) { return createHash("sha256").update(text).digest("hex"); }\n'
                'export class HistoryProjection {}\n',
                encoding="utf-8",
            )
            (repo / "lib" / "mcp-server.mjs").write_text(
                'import http from "node:http";\n'
                'let control;\n'
                'control = http.createServer(() => {});\n',
                encoding="utf-8",
            )
            (repo / "lib" / "legacy.mjs").write_text(
                'export function oldHelper() { return 1; }\n',
                encoding="utf-8",
            )

            plan = {
                "architecture": {
                    "strict_edges": True,
                    "modules": [
                        {
                            "id": "server",
                            "path_prefix": "server.mjs",
                            "op": "modify",
                            "ports": [{"name": "chat", "signature": "handleChat", "symbols": ["handleChat"], "op": "modify", "breaking": False, "leaves": ["03#3.1"]}],
                        },
                        {
                            "id": "history",
                            "path_prefix": "lib/history.mjs",
                            "op": "modify",
                            "ports": [{"name": "proj", "signature": "splitRuntime", "symbols": ["splitRuntime", "PROMPT_SAFE_MAX_BYTES", "HistoryProjection"], "op": "modify", "breaking": False, "leaves": ["02#2.1"]}],
                        },
                        {
                            "id": "mcp_server",
                            "path_prefix": "lib/mcp-server.mjs",
                            "op": "modify",
                            "ports": [{"name": "ctrl", "signature": "control", "symbols": ["control"], "op": "add", "breaking": False, "leaves": ["01#1.2"]}],
                        },
                        {
                            "id": "legacy",
                            "path_prefix": "lib/legacy.mjs",
                            "op": "keep",
                            "ports": [{"name": "old", "signature": "oldHelper", "symbols": ["oldHelper"], "op": "keep", "breaking": False, "leaves": []}],
                        },
                    ],
                    "edges": [
                        {"from": "server", "to": "history", "contract": "splitRuntime", "reason": "render", "op": "modify", "leaves": ["02#2.1"]},
                        {"from": "server", "to": "legacy", "contract": "old", "reason": "drop legacy", "op": "remove", "leaves": ["03#3.1"]},
                    ],
                    "forbidden_edges": [
                        {"from": "history", "to": "server", "reason": "no reverse dep"},
                    ],
                }
            }

            lines = []
            self.assertEqual(osmp._check_forbidden_edges(repo, plan, lines), 0, lines)
            self.assertEqual(osmp._check_architecture_refinement(repo, plan, {"01#1.2", "02#2.1", "03#3.1"}, lines), 0, lines)

            # 1. Forbidden edge + shadow edge + removed edge + missing symbol (and nested local symbol must not satisfy port)
            (repo / "lib" / "history.mjs").write_text(
                'import "../server.mjs";\n'
                'import { control } from "./mcp-server.mjs";\n'
                'function wrapper() {\n'
                '  const splitRuntime = () => "";\n'
                '  return splitRuntime();\n'
                '}\n',
                encoding="utf-8",
            )
            (repo / "server.mjs").write_text(
                'import { oldHelper } from "./lib/legacy.mjs";\n'
                'export function handleChat() { return oldHelper(); }\n',
                encoding="utf-8",
            )
            forbid_lines = []
            self.assertGreaterEqual(osmp._check_forbidden_edges(repo, plan, forbid_lines), 1, forbid_lines)
            self.assertIn("[osmp:触犯禁止依赖边]", "\n".join(forbid_lines))

            err_lines = []
            bad = osmp._check_architecture_refinement(repo, plan, {"01#1.2", "02#2.1", "03#3.1"}, err_lines)
            self.assertGreaterEqual(bad, 4, err_lines)
            joined = "\n".join(err_lines)
            self.assertIn("[osmp:删除边残留依赖]", joined)
            self.assertIn("[osmp:未声明跨模块暗边]", joined)
            self.assertIn("[osmp:端口符号未兑现]", joined)
            self.assertIn("splitRuntime", joined)


if __name__ == "__main__":
    unittest.main()
