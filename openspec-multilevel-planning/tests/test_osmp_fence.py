"""子代理交单五重反模式围栏与 F 收尾核验测试（04.2 [C35]）。"""
import hashlib
import re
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
            (repo / "pkg" / "metrics.py").write_text("class Counter:\n    x = 1\n", encoding="utf-8")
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
            (repo / "pkg" / "metrics.py").write_text("class Counter:\n    y = 2\n", encoding="utf-8")
            rc, lines, _ = osmp.cmd_done(str(change), wos[0], repo_root=str(repo))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual([ln for ln in lines if ln.startswith("FAIL ") and ln.endswith("[osmp:写面越界]")], lines[:1])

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


if __name__ == "__main__":
    unittest.main()
