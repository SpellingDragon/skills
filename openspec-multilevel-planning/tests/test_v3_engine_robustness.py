#!/usr/bin/env python3
"""OSMP v3 引擎稳健性回归测试：覆盖 Go 非可执行块、reformat_only、持久沙箱、缺失验证兜底、预算豁免与自动构建、零依赖 YAML、并行预检、异常链分类及 4 处次要瑕疵。"""

from __future__ import annotations

import builtins
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ephemeral_engine  # noqa: E402
import plan_ir  # noqa: E402
import project_model  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path) -> None:
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")


class TestGoNonExecAndReformatOnly(unittest.TestCase):
    def test_go_non_exec_declarations_vs_executable(self):
        go_src = """package sample

import (
\t"context"
\t"errors"
)

type Reader interface {
\tRead(ctx context.Context) error
}

type Config struct {
\tName string `json:"name"`
\tSize int
}

type (
\tAlias = Config
\tKind  string
)

var _ Reader = (*impl)(nil)
var _ Reader = sample.ExternalReader(nil)
var globalZero int
var errBoom = errors.New("boom")

func (i *impl) Read(
\tctx context.Context,
) (err error) {
\tvar localZero []string
\ttype localHelper struct {
\t\tx int
\t}
\tif ctx == nil {
\t\treturn errBoom
\t}
\tfor _, item := range []struct {
\t\tkey string
\t}{
\t\t{key: "a"},
\t} {
\t\t_ = item.key
\t}
\treturn nil
}

func oneLiner() int { return 42 }
"""
        lines = go_src.splitlines()
        non_exec = ephemeral_engine._compute_non_exec_block_lines(lines, ".go")

        def line_of(needle: str) -> int:
            for idx, ln in enumerate(lines, 1):
                if needle in ln:
                    return idx
            raise AssertionError(f"missing line: {needle}")

        for needle in (
            "package sample",
            '"context"',
            "type Reader interface",
            "Read(ctx context.Context)",
            "type Config struct",
            "Name string",
            "Alias = Config",
            "var _ Reader = (*impl)(nil)",
            "var _ Reader = sample.ExternalReader(nil)",
            "var globalZero int",
            "func (i *impl) Read(",
            "ctx context.Context,",
            ") (err error) {",
            "var localZero []string",
            "type localHelper struct",
            "x int",
            "key string",
        ):
            ln = line_of(needle)
            self.assertIn(ln, non_exec, f"expected non-exec for L{ln}: {needle}")

        for needle in (
            'var errBoom = errors.New("boom")',
            "if ctx == nil {",
            "return errBoom",
            "for _, item := range []struct {",
            '{key: "a"},',
            "_ = item.key",
            "return nil",
            "func oneLiner() int { return 42 }",
        ):
            ln = line_of(needle)
            self.assertNotIn(ln, non_exec, f"executable line misclassified as non-exec L{ln}: {needle}")

    def test_reformat_only_rejects_cross_section_false_match(self):
        base_text = "\n".join([
            "func demo() {",
            "\tif c.marks == nil {",
            "\t\tc.marks = map[string]int{}",
            "\t}",
            "\tkeepA()",
            "\tkeepB()",
            "\tkeepC()",
            "\tkeepD()",
            "\tkeepE()",
            "\tkeepF()",
            "\tif c.tainted == nil {",
            "\t\tc.tainted = map[string]error{}",
            "\t}",
            "}",
        ])
        cand_text = "\n".join([
            "func demo() {",
            "\tif c.tainted == nil {",
            "\t\tc.tainted = map[string]error{}",
            "\t}",
            "\tkeepA()",
            "\tkeepB()",
            "\tkeepC()",
            "\tkeepD()",
            "\tkeepE()",
            "\tkeepF()",
            "\tdone()",
            "}",
        ])
        hunks = [
            {
                "base_start": 2,
                "base_count": 3,
                "cand_start": 2,
                "cand_end": 4,
                "removed_lines": ["\tif c.marks == nil {", "\t\tc.marks = map[string]int{}", "\t}"],
                "added_lines": ["\tif c.tainted == nil {", "\t\tc.tainted = map[string]error{}", "\t}"],
                "substantive": True,
                "mutatable": True,
                "inline_test_only": False,
                "reformat_only": False,
            },
            {
                "base_start": 11,
                "base_count": 3,
                "cand_start": 11,
                "cand_end": 11,
                "removed_lines": ["\tif c.tainted == nil {", "\t\tc.tainted = map[string]error{}", "\t}"],
                "added_lines": ["\tdone()"],
                "substantive": True,
                "mutatable": True,
                "inline_test_only": False,
                "reformat_only": False,
            },
        ]
        ephemeral_engine._mark_reformat_only_hunks(base_text, cand_text, hunks, ".go")
        self.assertFalse(hunks[0]["reformat_only"])
        self.assertTrue(hunks[0]["mutatable"])

    def test_reformat_only_accepts_true_line_wrap(self):
        base_text = "func f() {\n\tcall(alpha, beta, gamma)\n}\n"
        cand_text = "func f() {\n\tcall(\n\t\talpha,\n\t\tbeta,\n\t\tgamma,\n\t)\n}\n"
        hunks = [
            {
                "base_start": 2,
                "base_count": 1,
                "cand_start": 2,
                "cand_end": 6,
                "removed_lines": ["\tcall(alpha, beta, gamma)"],
                "added_lines": ["\tcall(", "\t\talpha,", "\t\tbeta,", "\t\tgamma,", "\t)"],
                "substantive": True,
                "mutatable": True,
                "inline_test_only": False,
                "reformat_only": False,
            }
        ]
        ephemeral_engine._mark_reformat_only_hunks(base_text, cand_text, hunks, ".go")
        self.assertTrue(hunks[0]["reformat_only"])
        self.assertFalse(hunks[0]["mutatable"])


class TestPersistentSandboxAndBudgetExempt(unittest.TestCase):
    def test_ephemeral_root_persistent_and_legacy_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            repo = base / "demo-repo"
            repo.mkdir()
            xdg = base / "xdg-cache"
            saved_eph = os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
            saved_xdg = os.environ.get("XDG_CACHE_HOME")
            os.environ["XDG_CACHE_HOME"] = str(xdg)
            try:
                p_root = ephemeral_engine.ephemeral_root_of(repo, "chg-a")
                self.assertTrue(p_root.is_relative_to(xdg / "osmp-ephemeral"))
                self.assertTrue(p_root.parent.name.startswith("osmp-ephemeral-"))

                # Legacy /tmp compatibility when persistent dir does not exist yet
                legacy_root = Path(tempfile.gettempdir()).resolve() / p_root.parent.name / "chg-legacy"
                legacy_root.mkdir(parents=True, exist_ok=True)
                try:
                    resolved = ephemeral_engine.ephemeral_root_of(repo, "chg-legacy")
                    self.assertEqual(resolved, legacy_root)
                finally:
                    legacy_root.rmdir()
                    try:
                        legacy_root.parent.rmdir()
                    except OSError:
                        pass
            finally:
                if saved_eph is not None:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = saved_eph
                if saved_xdg is None:
                    os.environ.pop("XDG_CACHE_HOME", None)
                else:
                    os.environ["XDG_CACHE_HOME"] = saved_xdg

    def test_compiled_project_budget_sec(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            go_repo = base / "go-proj"
            py_repo = base / "py-proj"
            go_repo.mkdir()
            py_repo.mkdir()
            (go_repo / "go.mod").write_text("module example.com/demo\n", encoding="utf-8")
            saved = os.environ.pop("OSMP_WO_VERIFY_MAX_SEC", None)
            try:
                self.assertEqual(ephemeral_engine._resolve_wo_verify_budget_sec(go_repo), 30.0)
                self.assertEqual(ephemeral_engine._resolve_wo_verify_budget_sec(py_repo), 15.0)
                os.environ["OSMP_WO_VERIFY_MAX_SEC"] = "42"
                self.assertEqual(ephemeral_engine._resolve_wo_verify_budget_sec(go_repo), 42.0)
            finally:
                if saved is None:
                    os.environ.pop("OSMP_WO_VERIFY_MAX_SEC", None)
                else:
                    os.environ["OSMP_WO_VERIFY_MAX_SEC"] = saved

    def test_budget_artifact_exempt_and_build_command(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            repo = base / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "openspec").mkdir()
            (repo / "openspec" / "topology.json").write_text(
                json.dumps({
                    "schema_version": 3,
                    "core_suite": {
                        "case_paths": ["tests"],
                        "runner_command": "python3 -m unittest",
                        "ci_manifests": [".github/workflows/ci.yml"],
                        "product_budgets": [
                            {
                                "source": "demo budget",
                                "metric": "mem_bytes",
                                "unit": "bytes",
                                "operator": "<=",
                                "threshold": 100,
                                "artifact_path": ".osmp-bin/probe.py",
                                "ci_manifest": ".github/workflows/ci.yml",
                                "build_command": "mkdir -p .osmp-bin && printf 'print(42)\\n' > .osmp-bin/probe.py",
                                "measurement_command": "python3 .osmp-bin/probe.py",
                            }
                        ],
                    },
                }),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-q", "-m", "base")
            base_commit = _git(repo, "rev-parse", "HEAD")

            # Policy validation accepts valid build_command and rejects skip-build flags
            budgets = json.loads((repo / "openspec" / "topology.json").read_text())["core_suite"]["product_budgets"]
            self.assertEqual(plan_ir._policy_error({"product_budgets": budgets}), "")
            bad_budgets = [dict(budgets[0], build_command="SKIP_BUILD=1 make")]
            self.assertIn("build_command", plan_ir._policy_error({"product_budgets": bad_budgets}))

            # Auto-build during synth evaluation + exemption from _candidate_changed_files
            eph = base / "eph-budget"
            eph.mkdir()
            ok_b, records, errs = ephemeral_engine._evaluate_product_budgets(
                budgets, repo, repo, eph, "candsha", ["app.py"], expected_hashes=None
            )
            self.assertTrue(ok_b, f"expected budget pass, errs={errs}, records={records}")
            self.assertTrue((repo / ".osmp-bin" / "probe.py").is_file())
            self.assertEqual(ephemeral_engine._candidate_changed_files(repo, base_commit), [])


class TestZeroDepYamlAndFailureClassification(unittest.TestCase):
    def test_zero_dep_yaml_workflow_without_pyyaml(self):
        wf_text = """name: CI
on:
  push:
    branches: [main, dev]
jobs:
  test-race:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Build budget bin
        run: mkdir -p .osmp-bin && go test -c -o .osmp-bin/continuity.test ./tests
      - name: Measure latency
        run: .osmp-bin/continuity.test -test.run TestBudget -metric p99
      - name: Multi line script
        run: |
          set -euo pipefail
          echo "ok"
"""
        real_import = builtins.__import__

        def _block_yaml(name, *args, **kwargs):
            if name == "yaml":
                raise ImportError("simulated missing PyYAML")
            return real_import(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td).resolve()
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(wf_text, encoding="utf-8")
            (repo / "tests").mkdir()
            (repo / "tests" / "budget_test.py").write_text("assert True\n", encoding="utf-8")
            cs = {
                "case_paths": ["tests"],
                "runner_command": ".osmp-bin/continuity.test -test.run TestBudget -metric p99",
                "ci_manifests": [".github/workflows/ci.yml"],
                "product_budgets": [
                    {
                        "source": "p99",
                        "metric": "p99",
                        "unit": "ms",
                        "operator": "<=",
                        "threshold": 50,
                        "artifact_path": ".osmp-bin/continuity.test",
                        "ci_manifest": ".github/workflows/ci.yml",
                        "measurement_command": ".osmp-bin/continuity.test -test.run TestBudget -metric p99",
                    }
                ],
            }
            builtins.__import__ = _block_yaml
            try:
                parsed = plan_ir.safe_load_yaml(wf_text)
                self.assertEqual(parsed["jobs"]["test-race"]["steps"][2]["run"], ".osmp-bin/continuity.test -test.run TestBudget -metric p99")
                ok_w, err_w = plan_ir.verify_core_suite_ci_wiring(cs, repo)
                self.assertTrue(ok_w, err_w)
                ok_i, err_i = ephemeral_engine._verify_budget_ci_execution_integrity(cs, repo)
                self.assertTrue(ok_i, err_i)
            finally:
                builtins.__import__ = real_import

    def test_classify_verifier_failure_production_exception_chain(self):
        # 1. Exception chain wrapped by domain exception -> KILLED
        chain_err = (
            'Traceback (most recent call last):\n'
            '  File "/tmp/scratch/scripts/project_model.py", line 178, in _check\n'
            'FileNotFoundError: [Errno 2] No such file or directory\n\n'
            'The above exception was the direct cause of the following exception:\n\n'
            'Traceback (most recent call last):\n'
            '  File "/tmp/scratch/scripts/project_model.py", line 180, in _check\n'
            'project_model.PathEscapeError: cannot resolve path safely\n'
        )
        self.assertEqual(
            ephemeral_engine._classify_verifier_failure(1, "", chain_err, mut_file="scripts/project_model.py"),
            "KILLED",
        )
        # 2. Direct FileNotFoundError raised from mutated production file -> KILLED
        prod_fnf = (
            'Traceback (most recent call last):\n'
            '  File "/tmp/scratch/scripts/model_delta.py", line 42, in load_delta\n'
            'FileNotFoundError: delta file not found\n'
        )
        self.assertEqual(
            ephemeral_engine._classify_verifier_failure(1, "", prod_fnf, mut_file="scripts/model_delta.py"),
            "KILLED",
        )
        # 3. Verifier harness script missing fixture file (not mut_file) -> still UNRELATED_ERROR
        harness_fnf = (
            'Traceback (most recent call last):\n'
            '  File "/tmp/harness/wo_01_verify", line 12, in main\n'
            'FileNotFoundError: [Errno 2] No such file or directory: plan.json\n'
        )
        self.assertEqual(
            ephemeral_engine._classify_verifier_failure(1, "", harness_fnf, mut_file="scripts/model_delta.py"),
            "UNRELATED_ERROR",
        )


class TestFallbackPkgAndParallelPrevalidate(unittest.TestCase):
    def test_missing_proven_verifiers_and_fallback_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            harness = base / "harness"
            harness.mkdir()
            repo = base / "repo"
            (repo / "scripts").mkdir(parents=True)
            (repo / "tests").mkdir(parents=True)
            (repo / "scripts" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (repo / "tests" / "test_calc.py").write_text(
                "import sys, unittest\nfrom pathlib import Path\n"
                "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))\n"
                "import calc\n"
                "class T(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(calc.add(2, 3), 5)\n",
                encoding="utf-8",
            )
            proven = {"WO-1": {"leaves": ["01#01.1"], "touches": ["scripts/calc.py"]}}
            missing = ephemeral_engine._find_missing_proven_verify_orders(harness, proven)
            self.assertEqual(missing, [("WO-1", ["scripts/calc.py"])])

            fb = ephemeral_engine._discover_fallback_pkg_test_for_file(repo, "scripts/calc.py")
            self.assertIsNotNone(fb)
            self.assertEqual(fb[0], "fallback_pkg:py:tests/test_calc.py")

    def test_parallel_prevalidate_handles_valid_noop_and_syntax_err(self):
        orig = b"def f(x):\n    if x > 0:\n        return 1\n    return 0\n"
        orig_norm = ephemeral_engine._normalized_code_sha256(orig, "a.py")
        p_valid = "--- a/a.py\n+++ b/a.py\n@@ -2,1 +2,1 @@\n-    if x > 0:\n+    if x < 0:\n"
        p_comment = "--- a/a.py\n+++ b/a.py\n@@ -2,1 +2,1 @@\n-    if x > 0:\n+    if x > 0:  # comment only\n"
        p_syn = "--- a/a.py\n+++ b/a.py\n@@ -2,1 +2,1 @@\n-    if x > 0:\n+    if x > :\n"
        res = ephemeral_engine._prevalidate_mutants_in_memory_parallel(
            {"a.py": [(0, p_valid, True), (1, p_comment, True), (2, p_syn, True)]},
            {"a.py": (orig, orig_norm)},
        )
        self.assertEqual(res[0][0], True)
        self.assertEqual(res[0][2], True)
        self.assertEqual(res[0][3], True)
        self.assertEqual(res[1][2], False)
        self.assertEqual(res[2][3], False)


class TestFourMinorProductionFixes(unittest.TestCase):
    def test_plan_ir_bool_schema_version_and_tradeoff_dedup(self):
        with self.assertRaises(ValueError):
            plan_ir.normalize_model_binding({"schema_version": True})
        with self.assertRaises(ValueError):
            plan_ir.normalize_model_binding({"schema_version": False})
        decs = plan_ir._extract_high_level_decisions(
            {
                "tradeoffs": [
                    {"tradeoff_id": "TD-1", "status": "resolved", "title": "First", "chosen_option": "A"},
                    {"tradeoff_id": "TD-1", "status": "resolved", "title": "Second", "chosen_option": "B"},
                ]
            },
            {"decisions": []},
        )
        self.assertEqual(len(decs), 1)
        self.assertEqual(decs[0]["id"], "TD-1")

    def test_project_model_bounce_symlink_and_path_to_ev_id(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            root = base / "proj"
            outside = base / "outside"
            root.mkdir()
            outside.mkdir()
            (root / "safe.txt").write_text("ok", encoding="utf-8")
            os.symlink(str(outside), root / "out_link")
            os.symlink(str(root / "safe.txt"), outside / "back_link")
            with self.assertRaises(project_model.PathEscapeError):
                project_model.ensure_within_root("out_link/back_link", root)
            with self.assertRaises(project_model.PathEscapeError):
                project_model.ensure_within_root(str(root / "out_link" / "back_link"), root)
            os.symlink("safe.txt", root / "internal_link")
            self.assertEqual(project_model.ensure_within_root("internal_link", root), (root / "safe.txt").resolve())


if __name__ == "__main__":
    unittest.main()
