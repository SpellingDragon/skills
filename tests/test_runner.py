"""运行器归属的回归测试（W0 先落真实 unittest 一条，01.3 扩到五种运行器）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import runner  # noqa: E402


def fake_runner(root, name, body):
    """在 root/bin 下写入名为 name 的假运行器，返回可挂在命令前的 PATH 前缀。

    body 按参数打印预设事件并以指定退出码结束，排在真运行器之前。
    PATH 取真实值的展开形式；`PATH=<bin>:$PATH` 字面形式由 split_chain 保留每段原文支持，
    另有一条用例覆盖。
    """
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return f"PATH={bin_dir}:{os.environ['PATH']}"


class TestRunner(unittest.TestCase):
    def test_run_claim_accepts_real_unittest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            verdict = runner.run_claim("python3 -m unittest tests.test_ok -v", "test_ok", str(root))
            self.assertIsNone(verdict["problem"])
            self.assertEqual(verdict["rc"], 0)
            self.assertEqual(verdict["passed"], 1)
            self.assertTrue(verdict["declared"])

    def test_events_ignore_status_words_inside_warning_bodies(self):
        head = "test_x (tests.t.T.test_x) ... /p/tests/test_x.py:3: ResourceWarning: unclosed file"
        out = "\n".join([head, "  open('x').read()", "ok", "ResourceWarning: Enable tracemalloc",
                         "", "FAIL: test_x (tests.t.T.test_x)", "-" * 10,
                         "Traceback (most recent call last):", "AssertionError: boom",
                         "Ran 1 test in 0.001s", "", "FAILED (failures=1)"])
        self.assertEqual(runner.events("unittest", out), [("tests.t.T.test_x", False)])

    def test_run_claim_rejects_forged_counts(self):
        forged = "test_ok (tests.test_ok.T.test_ok) ... ok"
        # 这段文本若出自运行器进程会被认成一条通过事件；被拒只因它不是运行器产出
        self.assertEqual(runner.events("unittest", forged), [("tests.test_ok.T.test_ok", True)])
        with tempfile.TemporaryDirectory() as tmp:
            verdict = runner.run_claim(f"printf '{forged}'", "test_ok", tmp)
            self.assertEqual((verdict["passed"], verdict["failed"]), (0, 0))
            self.assertTrue(verdict["problem"])
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            mixed = runner.run_claim(
                f"printf '{forged}' && python3 -m unittest tests.test_ok -v", "test_ok", tmp)
            self.assertIsNone(mixed["problem"])
            self.assertEqual((mixed["passed"], mixed["failed"]), (1, 0))

    def test_run_claim_rejects_undeclared_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_present.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_present(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            verdict = runner.run_claim("python3 -m unittest tests.test_present -v", "test_absent", tmp)
            self.assertIsNone(verdict["problem"])
            self.assertEqual(verdict["rc"], 0)
            self.assertFalse(verdict["declared"])
            self.assertEqual(verdict["passed"] + verdict["failed"], 0)

    def test_run_claim_reads_cargo_events_and_declaration(self):
        cargo = ("printf '%s\\n' 'running 2 tests' 'test it_works ... ok'"
                 " 'test other_case ... FAILED' 'test skipped_case ... ignored'"
                 " 'test result: FAILED. 1 passed; 1 failed; 0 ignored'\n"
                 "exit 1\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "demo/src").mkdir(parents=True)
            (root / "demo/Cargo.toml").write_text(
                '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n', encoding="utf-8")
            (root / "demo/src/lib.rs").write_text(
                "#[cfg(test)]\nmod tests {\n"
                "    #[test]\n    fn it_works() {\n        assert!(true);\n    }\n\n"
                "    #[test]\n    #[ignore]\n    fn skipped_case() {}\n}\n", encoding="utf-8")
            prefix = fake_runner(root, "cargo", cargo)
            verdict = runner.run_claim(f"{prefix} cargo test -p demo", "it_works", tmp)
            self.assertIsNone(verdict["problem"])
            self.assertEqual(verdict["rc"], 1)
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertTrue(verdict["declared"])
            bare = runner.run_claim(f"{prefix} cargo test", "it_works", tmp)
            self.assertEqual(bare["passed"], 1)
            self.assertIsNotNone(bare["problem"])
            self.assertIn("-p", bare["problem"])

    def test_run_claim_reads_vitest_events_and_declaration(self):
        vitest = ('case " $* " in\n'
                  '  *" --reporter=verbose "*)\n'
                  "    printf '%s\\n' ' ✓ tests/add.test.ts > adds numbers 3ms'"
                  " ' ✓ tests/add.test.ts > subtracts numbers 1ms'"
                  " ' × tests/add.test.ts > divides by zero 2ms'\n"
                  "    exit 1 ;;\n"
                  "esac\n"
                  "printf '%s\\n' ' ✓ tests/add.test.ts (2 tests) 5ms'\n"
                  "exit 0\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/add.test.ts").write_text(
                "import { expect, test } from 'vitest'\n\n"
                "test('adds numbers', () => {\n  expect(1 + 1).toBe(2)\n})\n", encoding="utf-8")
            prefix = fake_runner(root, "vitest", vitest)
            verdict = runner.run_claim(
                f"{prefix} vitest run --reporter=verbose tests/add.test.ts", "adds numbers", tmp)
            self.assertIsNone(verdict["problem"])
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertTrue(verdict["declared"])
            bare = runner.run_claim(f"{prefix} vitest run tests/add.test.ts", "adds numbers", tmp)
            self.assertIsNotNone(bare["problem"])
            self.assertIn("--reporter=verbose", bare["problem"])

    def test_run_claim_reads_pytest_events_and_declaration(self):
        pytest_script = ('case " $* " in\n'
                         '  *" -v "*)\n'
                         "    printf '%s\\n' 'tests/test_demo.py::test_add PASSED'"
                         " 'tests/test_demo.py::test_boom FAILED'\n"
                         "    exit 1 ;;\n"
                         "esac\n"
                         "printf '%s\\n' 'tests/test_demo.py ..'\n"
                         "exit 0\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_demo.py").write_text(
                "def test_add():\n    assert 1 + 1 == 2\n\n\ndef test_boom():\n    assert False\n",
                encoding="utf-8")
            prefix = fake_runner(root, "pytest", pytest_script)
            verdict = runner.run_claim(f"{prefix} pytest -v tests/test_demo.py", "test_add", tmp)
            self.assertIsNone(verdict["problem"])
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertTrue(verdict["declared"])
            bare = runner.run_claim(f"{prefix} pytest tests/test_demo.py", "test_add", tmp)
            self.assertIsNotNone(bare["problem"])
            self.assertIn("-v", bare["problem"])

    def test_run_claim_reads_go_events_and_declaration(self):
        go = ('case " $* " in\n'
              '  *" -v "*)\n'
              "    printf '%s\\n' '=== RUN   TestAdd' '--- PASS: TestAdd (0.00s)'"
              " '=== RUN   TestBoom' '--- FAIL: TestBoom (0.00s)' 'FAIL'"
              " 'FAIL\texample/pkg\t0.003s'\n"
              "    exit 1 ;;\n"
              "esac\n"
              "printf '%s\\n' 'ok  \texample/pkg\t0.002s'\n"
              "exit 0\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pkg").mkdir()
            (root / "pkg/lib_test.go").write_text(
                'package pkg\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {}\n',
                encoding="utf-8")
            prefix = fake_runner(root, "go", go)
            verdict = runner.run_claim(f"{prefix} go test -v ./pkg", "TestAdd", tmp)
            self.assertIsNone(verdict["problem"])
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertTrue(verdict["declared"])
            bare = runner.run_claim(f"{prefix} go test ./pkg", "TestAdd", tmp)
            self.assertIsNotNone(bare["problem"])
            self.assertIn("-v", bare["problem"])


    def test_run_chain_keeps_dollar_path_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_runner(root, "pytest", "printf 'tests/test_x.py::test_ok PASSED\\n'\n")
            (root / "tests").mkdir()
            (root / "tests/test_x.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
            prefix = f"PATH={root / 'bin'}:$PATH"
            verdict = runner.run_claim(f"{prefix} pytest tests/test_x.py::test_ok", "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["passed"], 1)

    def test_run_claim_ignores_sibling_test_in_module_named_like_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n\n"
                "    def test_other(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            # 模块名 test_ok 与点名相同：只跑 test_other 时，点名的用例并没有运行
            verdict = runner.run_claim("python3 -m unittest tests.test_ok.T.test_other -v", "test_ok", tmp)
            self.assertEqual((verdict["passed"], verdict["failed"]), (0, 0))

    def test_run_claim_rejects_class_name_as_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_c.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            verdict = runner.run_claim("python3 -m unittest tests.test_c -v", "T", tmp)
            self.assertEqual((verdict["passed"], verdict["failed"]), (0, 0))


    def test_run_claim_accepts_fully_qualified_test_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_q.py").write_text(
                "import unittest\n\n\nclass TestQ(unittest.TestCase):\n"
                "    def test_a(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            verdict = runner.run_claim("python3 -m unittest tests.test_q.TestQ.test_a -v",
                                      "tests.test_q.TestQ.test_a", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["passed"], 1)
            self.assertTrue(verdict["declared"])


if __name__ == "__main__":
    unittest.main()
