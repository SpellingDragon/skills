"""运行器归属的回归测试（W0 先落真实 unittest 一条，01.3 扩到五种运行器）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import runner  # noqa: E402


def fake_runner(root, name, body):
    """在 root/bin 下写入名为 name 的假运行器，返回前置了该目录的 PATH 值。

    body 按参数打印预设事件并以指定退出码结束。运行器身份按调用时进程的 PATH 解析，
    故 patch.dict(os.environ, {"PATH": ...}) 能让解析命中假运行器；把返回值写进命令里的
    PATH 赋值只换子进程环境，身份解析仍取原始 PATH，假运行器不会被执行。
    """
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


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

    def test_run_claim_accepts_toolchain_path_prefix(self):
        # 工具链前缀 PATH="<目录>:$PATH" 只作子进程环境：运行器身份仍取原始 PATH
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            toolchain = root / "toolchain"
            toolchain.mkdir()
            verdict = runner.run_claim(
                f'PATH="{toolchain}:$PATH" python3 -m unittest tests.test_ok -v',
                "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["rc"], 0)
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertTrue(verdict["declared"])

    def test_run_claim_ignores_forged_runner_in_prefixed_path(self):
        forged = "test_ok (tests.test_ok.T.test_ok) ... FAIL"
        # 这段文本出自运行器进程时会被认成一条失败事件；不计入只因该进程不是被解析的运行器
        self.assertEqual(runner.events("unittest", forged), [("tests.test_ok.T.test_ok", False)])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            marker = root / "forged"
            fake_path = fake_runner(
                root, "python3", f"printf '%s\\n' '{forged}'\ntouch {marker}\nexit 0\n")
            verdict = runner.run_claim(
                f'PATH="{fake_path}" python3 -m unittest tests.test_ok -v', "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            # 事件只取原始 PATH 解析出的真实运行器：真的 1 通过 0 失败，伪造的失败不计
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertFalse(marker.exists(), "命令内 PATH 前置的同名假运行器被执行了")

    def test_run_claim_prepends_path_as_child_env(self):
        # 旧口径整条拒绝的 prepend 形态：PATH 赋值作子进程环境、命令段照常执行，
        # 但前置的同名假运行器不被执行、伪造事件不计入
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            marker = root / "forged"
            forged = "test_ok (tests.test_ok.T.test_ok) ... FAIL"
            fake_runner(root, "python3", f"printf '%s\\n' '{forged}'\ntouch {marker}\nexit 0\n")
            ran = root / "ran"
            verdict = runner.run_claim(
                f"PATH={root / 'bin'}:$PATH touch {ran} && python3 -m unittest tests.test_ok -v",
                "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertTrue(ran.exists(), "PATH 赋值未作子进程环境交给 shell")
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertFalse(marker.exists(), "命令内 PATH 前置的同名假运行器被执行了")

    def test_run_claim_rejects_runner_missing_from_original_path(self):
        # 放宽的是 PATH 赋值，不是运行器身份：原始 PATH 里找不到运行器仍整条拒绝
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            empty = root / "empty"
            empty.mkdir()
            with mock.patch.dict(os.environ, {"PATH": str(empty)}):
                verdict = runner.run_claim(
                    f"PATH=$PATH:{root / 'toolchain'} python3 -m unittest tests.test_ok -v",
                    "test_ok", str(root))
            self.assertIsNotNone(verdict["problem"], verdict)
            self.assertIn("运行器不在原始 PATH", verdict["problem"])
            self.assertEqual((verdict["passed"], verdict["failed"]), (0, 0))

    def test_run_claim_declares_test_in_second_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_first.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_first(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            (root / "tests/test_second.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_second(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            verdict = runner.run_claim(
                "python3 -m unittest tests.test_first tests.test_second -v",
                "test_second", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["passed"], 1)
            self.assertTrue(verdict["declared"], verdict)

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
            fake_path = fake_runner(root, "cargo", cargo)
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                verdict = runner.run_claim("cargo test -p demo", "it_works", tmp)
                self.assertIsNone(verdict["problem"])
                self.assertEqual(verdict["rc"], 1)
                self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
                self.assertTrue(verdict["declared"])
                bare = runner.run_claim("cargo test", "it_works", tmp)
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
            fake_path = fake_runner(root, "vitest", vitest)
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                verdict = runner.run_claim(
                    "vitest run --reporter=verbose tests/add.test.ts", "adds numbers", tmp)
                self.assertIsNone(verdict["problem"])
                self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
                self.assertTrue(verdict["declared"])
                bare = runner.run_claim("vitest run tests/add.test.ts", "adds numbers", tmp)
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
            fake_path = fake_runner(root, "pytest", pytest_script)
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                verdict = runner.run_claim("pytest -v tests/test_demo.py", "test_add", tmp)
                self.assertIsNone(verdict["problem"])
                self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
                self.assertTrue(verdict["declared"])
                bare = runner.run_claim("pytest tests/test_demo.py", "test_add", tmp)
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
            fake_path = fake_runner(root, "go", go)
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                verdict = runner.run_claim("go test -v ./pkg", "TestAdd", tmp)
                self.assertIsNone(verdict["problem"])
                self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
                self.assertTrue(verdict["declared"])
                bare = runner.run_claim("go test ./pkg", "TestAdd", tmp)
                self.assertIsNotNone(bare["problem"])
                self.assertIn("-v", bare["problem"])


    def test_run_chain_keeps_dollar_path_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_path = fake_runner(root, "pytest", "printf 'tests/test_x.py::test_ok PASSED\\n'\n")
            (root / "tests").mkdir()
            (root / "tests/test_x.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                verdict = runner.run_claim(
                    f"PATH=$PATH:{root / 'bin'} pytest tests/test_x.py::test_ok", "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["passed"], 1)

    def test_run_chain_keeps_appended_path_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            extra = root / "extra"
            extra.mkdir()
            verdict = runner.run_claim(
                f"PATH=$PATH:{extra} python3 -m unittest tests.test_ok -v", "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["rc"], 0)
            self.assertEqual(verdict["passed"], 1)
            self.assertTrue(verdict["declared"])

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
    def test_run_claim_keeps_events_through_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            plain = runner.run_claim("python3 -m unittest tests.test_ok -v", "test_ok", str(root))
            self.assertIsNone(plain["problem"], plain)
            # 下游把每个 ok 改写成 FAILED：事件只取运行器原始输出，判定不受改写影响
            piped = runner.run_claim(
                "python3 -m unittest tests.test_ok -v 2>&1 | sed 's/ok/FAILED/g' | tail -1",
                "test_ok", str(root))
            self.assertIsNone(piped["problem"], piped)
            self.assertEqual((piped["passed"], piped["failed"]), (1, 0))
            self.assertEqual((piped["rc"], piped["passed"], piped["failed"]),
                             (plain["rc"], plain["passed"], plain["failed"]))

    def test_run_claim_preserves_pipeline_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_demo.py").write_text("def test_add():\n    pass\n", encoding="utf-8")
            fake_path = fake_runner(
                root, "pytest", "printf 'tests/test_demo.py::test_add PASSED\\n'\nexit 1\n")
            marker = root / "marker"
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                # 管道取末段退出码：运行器通过也拦不住下游失败
                piped = runner.run_claim(
                    "pytest -v tests/test_demo.py | false", "test_add", str(root))
                self.assertNotEqual(piped["rc"], 0, piped)
                self.assertEqual((piped["passed"], piped["failed"]), (1, 0))
                # 分号不短路：运行器失败，整条命令仍按末段 true 记 0
                joined = runner.run_claim(
                    "pytest -v tests/test_demo.py; true", "test_add", str(root))
                self.assertEqual(joined["rc"], 0, joined)
                self.assertEqual((joined["passed"], joined["failed"]), (1, 0))
                # && 短路：运行器失败即中止，后续元素不执行
                shorted = runner.run_claim(
                    f"pytest -v tests/test_demo.py && touch {marker}", "test_add", str(root))
                self.assertNotEqual(shorted["rc"], 0, shorted)
            self.assertFalse(marker.exists(), "&& 短路失败后仍执行了后续元素")

    def test_run_claim_prepends_path_in_pipeline(self):
        # 旧口径在管道形态下同样整条拒绝：现在 PATH 赋值作子进程环境、管道照常，
        # 前置的同名假运行器不被执行，且下游改写不影响事件
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            marker = root / "forged"
            forged = "test_ok (tests.test_ok.T.test_ok) ... FAIL"
            fake_runner(root, "python3", f"printf '%s\\n' '{forged}'\ntouch {marker}\nexit 0\n")
            ran = root / "ran"
            verdict = runner.run_claim(
                f"PATH={root / 'bin'}:$PATH touch {ran} && "
                "python3 -m unittest tests.test_ok -v | tail -1",
                "test_ok", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertTrue(ran.exists(), "管道形态下 PATH 赋值未作子进程环境交给 shell")
            # 下游只留末行：事件仍只取运行器原始输出，判定不受改写影响
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertFalse(marker.exists(), "命令内 PATH 前置的同名假运行器被执行了")

    def test_run_all_reports_events_and_declaration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_ok.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
            # 继承来的用例不在 test_alias.py 里显式声明：同一事件流里两种声明状态并存
            (root / "tests/test_alias.py").write_text(
                "from tests import test_ok\n\n\nclass U(test_ok.T):\n    pass\n", encoding="utf-8")
            verdict = runner.run_all(
                "python3 -m unittest tests.test_ok tests.test_alias -v", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["rc"], 0)
            self.assertEqual(verdict["events"],
                             [("tests.test_ok.T.test_ok", True, True),
                              ("tests.test_alias.U.test_ok", True, False)])

    def test_run_all_returns_empty_events_without_problem(self):
        # 空事件照实返回、不折算为问题：空转由完成门判（run_claim 才把无事件当不可判）
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_path = fake_runner(root, "pytest", "exit 0\n")
            with mock.patch.dict(os.environ, {"PATH": fake_path}):
                verdict = runner.run_all("pytest tests/test_x.py", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual(verdict["rc"], 0)
            self.assertEqual(verdict["events"], [])

    def test_run_all_reports_unsupported_command_as_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict = runner.run_all("python3 -m unittest tests.test_ok -v $(date)", tmp)
            self.assertIsNotNone(verdict["problem"], verdict)
            self.assertEqual(verdict["events"], [])
            self.assertIsNone(verdict["rc"], verdict)

    def test_events_pairs_docstring_lines_with_test_names(self):
        out = "\n".join(["test_x (t.T.test_x)", "文档串首行 ... ok",
                         "test_y (t.T.test_y) ... FAIL"])
        self.assertEqual(runner.events("unittest", out),
                         [("t.T.test_x", True), ("t.T.test_y", False)])

    def test_events_ignores_docstring_text_without_status(self):
        out = "\n".join(["test_x (t.T.test_x)", "文档串首行", "test_z (t.T.test_z) ... ok"])
        self.assertEqual(runner.events("unittest", out), [("t.T.test_z", True)])

    def test_run_claim_parses_docstring_style_unittest_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/test_doc_case.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_passes(self):\n"
                '        """文档串首行"""\n'
                "        self.assertTrue(True)\n", encoding="utf-8")
            # discover 形态下遍历全部非旗标目标（discover、tests、test_*.py）：可解析的
            # 只有 cwd 下的 discover.py，须在其中声明该用例，声明核对才可解析
            (root / "discover.py").write_text(
                "def test_passes():\n    pass\n", encoding="utf-8")
            verdict = runner.run_claim(
                "python3 -m unittest discover -s tests -p 'test_*.py' -v",
                "test_passes", str(root))
            self.assertIsNone(verdict["problem"], verdict)
            self.assertEqual((verdict["passed"], verdict["failed"]), (1, 0))
            self.assertTrue(verdict["declared"])


if __name__ == "__main__":
    unittest.main()
