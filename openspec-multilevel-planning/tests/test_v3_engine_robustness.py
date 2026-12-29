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

    def test_fallback_pkg_config_and_commands_affect_exact_and_partial_checkpoint_keys(self):
        fp_disabled = ephemeral_engine._compute_fallback_pkg_fingerprint(False, {})
        fp_enabled_empty = ephemeral_engine._compute_fallback_pkg_fingerprint(True, {})
        cmd_a = ("fallback_pkg:py:tests/test_a.py", [sys.executable, "-m", "unittest", "tests/test_a.py"], ".")
        cmd_b = ("fallback_pkg:py:tests/test_b.py", [sys.executable, "-m", "unittest", "tests/test_b.py"], ".")
        fp_cmd_a = ephemeral_engine._compute_fallback_pkg_fingerprint(True, {"src/a.py": cmd_a})
        fp_cmd_a_norm = ephemeral_engine._compute_fallback_pkg_fingerprint(True, {"./src/a.py": cmd_a})
        fp_cmd_tag = ephemeral_engine._compute_fallback_pkg_fingerprint(
            True, {"src/a.py": ("fallback_pkg:py:alt", cmd_a[1], cmd_a[2])}
        )
        fp_cmd_argv = ephemeral_engine._compute_fallback_pkg_fingerprint(
            True, {"src/a.py": (cmd_a[0], [sys.executable, "-m", "pytest", "tests/test_a.py"], cmd_a[2])}
        )
        fp_cmd_cwd = ephemeral_engine._compute_fallback_pkg_fingerprint(
            True, {"src/a.py": (cmd_a[0], cmd_a[1], "subpkg")}
        )
        fp_order_1 = ephemeral_engine._compute_fallback_pkg_fingerprint(True, {"src/a.py": cmd_a, "src/b.py": cmd_b})
        fp_order_2 = ephemeral_engine._compute_fallback_pkg_fingerprint(True, {"src/b.py": cmd_b, "src/a.py": cmd_a})

        self.assertEqual(fp_cmd_a, fp_cmd_a_norm)
        self.assertEqual(fp_order_1, fp_order_2)
        self.assertEqual(len({fp_disabled, fp_enabled_empty, fp_cmd_a, fp_cmd_tag, fp_cmd_argv, fp_cmd_cwd}), 6)

        sh = {"__role__:symptom_witness": "s1", "__role__:blind_pbt": "p1", "__role__:mutant_prebuild": ""}
        exact_a = ephemeral_engine._compute_synth_ctx_key(
            "cand", "base", "plan", "h1", 0, policy_fp="pol", fallback_pkg_fp=fp_cmd_a
        )
        base_a = ephemeral_engine._compute_synth_base_ctx_key(
            "cand", "base", "plan", 0, policy_fp="pol", script_hashes=sh, fallback_pkg_fp=fp_cmd_a
        )
        exact_partial_ok = ephemeral_engine._compute_synth_ctx_key(
            "cand", "base", "plan", "h2", 0, policy_fp="pol", fallback_pkg_fp=fp_cmd_a
        )
        exact_disabled = ephemeral_engine._compute_synth_ctx_key(
            "cand", "base", "plan", "h1", 0, policy_fp="pol", fallback_pkg_fp=fp_disabled
        )
        base_disabled = ephemeral_engine._compute_synth_base_ctx_key(
            "cand", "base", "plan", 0, policy_fp="pol", script_hashes=sh, fallback_pkg_fp=fp_disabled
        )
        exact_argv = ephemeral_engine._compute_synth_ctx_key(
            "cand", "base", "plan", "h1", 0, policy_fp="pol", fallback_pkg_fp=fp_cmd_argv
        )
        base_argv = ephemeral_engine._compute_synth_base_ctx_key(
            "cand", "base", "plan", 0, policy_fp="pol", script_hashes=sh, fallback_pkg_fp=fp_cmd_argv
        )
        self.assertNotEqual(exact_a, exact_disabled)
        self.assertNotEqual(base_a, base_disabled)
        self.assertNotEqual(exact_a, exact_argv)
        self.assertNotEqual(base_a, base_argv)

        with tempfile.TemporaryDirectory() as td:
            ckpt = Path(td) / "synth_checkpoint.json"
            ephemeral_engine._save_synth_checkpoint(
                ckpt,
                {
                    "schema_version": ephemeral_engine.SYNTH_CHECKPOINT_SCHEMA_VERSION,
                    "taxonomy_version": ephemeral_engine.SYNTH_VERDICT_TAXONOMY_VERSION,
                    "ctx_key": exact_a,
                    "base_ctx_key": base_a,
                    "fallback_pkg_fp": fp_cmd_a,
                    "verify_env_fp": "env-fp-a",
                    "verify_deps_fp": "deps-fp-a",
                    "verify_script_deps": {},
                    "script_hashes": sh,
                    "results": {"m1": {"verdict": "KILLED", "killer": cmd_a[0]}},
                },
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_a, base_a, "env-fp-a", "deps-fp-a")[1],
                "exact",
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_partial_ok, base_a, "env-fp-a", "deps-fp-b")[1],
                "partial",
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_a, base_a, "env-fp-other", "deps-fp-a"),
                (None, "miss"),
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_a, base_a, "env-fp-a", "deps-fp-other"),
                (None, "miss"),
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_disabled, base_disabled, "env-fp-a", "deps-fp-a"),
                (None, "miss"),
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_argv, base_argv, "env-fp-a", "deps-fp-a"),
                (None, "miss"),
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_partial_ok, base_disabled, "env-fp-a", "deps-fp-b"),
                (None, "miss"),
            )
            self.assertEqual(
                ephemeral_engine._load_synth_checkpoint_granular(ckpt, exact_partial_ok, base_argv, "env-fp-a", "deps-fp-b"),
                (None, "miss"),
            )

    def test_fallback_pkg_timeout_decodes_bytes_stdout(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            scratch = base / "scratch"
            eph = base / "eph"
            harness = eph / "harness"
            scratch.mkdir()
            harness.mkdir(parents=True)
            sym = harness / "symptom_witness.py"
            pbt = harness / "blind_pbt.py"
            sym.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")
            pbt.write_text("#!/usr/bin/env python3\nprint('{}')\n", encoding="utf-8")
            fb_cmd = ("fallback_pkg:py:tests/test_calc.py", [sys.executable, "-m", "unittest", "tests/test_calc.py"], ".")
            detail: dict = {}
            timeout_exc = subprocess.TimeoutExpired(cmd=fb_cmd[1], timeout=45, output=b"partial \xff stdout\n")
            with mock.patch.object(ephemeral_engine.subprocess, "run", side_effect=timeout_exc):
                ok, reason = ephemeral_engine._run_mutation_suite_on_scratch(
                    scratch,
                    scratch,
                    eph,
                    harness,
                    sym,
                    [],
                    pbt,
                    0,
                    timeout=30,
                    detail_out=detail,
                    control_passed=set(),
                    mut_file="scripts/calc.py",
                    fallback_pkg_cmd=fb_cmd,
                )
            self.assertFalse(ok)
            self.assertEqual(detail.get("verdict"), "TIMEOUT")
            self.assertEqual(detail.get("killer"), fb_cmd[0])
            self.assertIn("partial \ufffd stdout", reason)
            self.assertIn("TIMEOUT after 45s", reason)

    def test_cmd_synth_fallback_pkg_fp_isolates_checkpoint(self):
        from unittest import mock

        tests_dir = str(Path(__file__).resolve().parent)
        if tests_dir not in sys.path:
            sys.path.insert(0, tests_dir)
        from test_v3_review_and_concurrency import make_valid_v3_plan

        def _write_exec(path: Path, body: str) -> None:
            path.write_text(body, encoding="utf-8")
            path.chmod(0o755)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            repo = base / "repo"
            eph_override = base / "eph"
            (repo / "src").mkdir(parents=True)
            (repo / "tests").mkdir(parents=True)
            _init_git_repo(repo)
            (repo / "src" / "a.py").write_text("def compute(x):\n    return x\n", encoding="utf-8")
            (repo / "tests" / "test_a.py").write_text(
                "import sys, unittest\nfrom pathlib import Path\n"
                "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))\n"
                "import a\n"
                "class T(unittest.TestCase):\n"
                "    def test_compute(self):\n"
                "        self.assertEqual(a.compute(1), 11)\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-q", "-m", "base")

            cdir = repo / "openspec" / "changes" / "fb-ckpt"
            cdir.mkdir(parents=True)
            plan = make_valid_v3_plan("fb-ckpt")
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            saved_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            saved_fb = os.environ.get("OSMP_SYNTH_FALLBACK_PKG_TEST")
            try:
                os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
                eph_root = ephemeral_engine.ephemeral_root_of(repo, "fb-ckpt")
                harness = eph_root / "harness"
                harness.mkdir(parents=True, exist_ok=True)
                _write_exec(
                    harness / "probe_slice.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"symbols": [{"id": "src/a.py:compute", "file": "src/a.py", "start_line": 1, "end_line": 2, "exported": True}], "call_edges": [], "state_rw": [], "entry_roots": ["src/a.py:compute"]}))\n',
                )
                _write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 1, "file": "src/a.py", "line": 1}]}))\n',
                )
                _write_exec(
                    harness / "symptom_witness.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\nrepo = Path(sys.argv[sys.argv.index("--repo") + 1])\nassert "return x + 1" in (repo / "src/a.py").read_text(encoding="utf-8")\nprint("SYM_OK")\n',
                )
                rc_pr, lines_pr, out_pr = ephemeral_engine.cmd_probe(cdir, repo_root=repo)
                self.assertEqual(rc_pr, 0, f"{lines_pr}\n{out_pr}")
                norm = plan_ir.normalize_plan(plan)
                rc_sg, lines_sg = ephemeral_engine.sign_v3(
                    cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo
                )
                self.assertEqual(rc_sg, 0, f"{lines_sg}")

                (repo / "src" / "a.py").write_text("def compute(x):\n    return x + 10\n", encoding="utf-8")
                _write_exec(
                    harness / "blind_pbt.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "findings": []}))\n',
                )
                _write_exec(
                    harness / "diff_mutator.py",
                    """#!/usr/bin/env python3
import json, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "m1.patch").write_text("--- a/src/a.py\\n+++ b/src/a.py\\n@@ -2,1 +2,1 @@\\n-    return x + 10\\n+    return x + 11\\n", encoding="utf-8")
(out / "manifest.json").write_text(json.dumps({"mutants": [{"id": "m1", "file": "src/a.py", "line": 2, "patch": "m1.patch"}]}), encoding="utf-8")
""",
                )
                proven_dir = cdir / ".osmp" / "proven"
                proven_dir.mkdir(parents=True, exist_ok=True)
                (proven_dir / "WO-01-core_01_1.json").write_text(
                    json.dumps({"wo_id": "WO-01-core_01_1", "leaves": ["01-core#01.1"], "touches": ["src/a.py"]}),
                    encoding="utf-8",
                )

                ckpt_path = ephemeral_engine._synth_checkpoint_path(eph_root)
                ce_path = cdir / ".osmp" / "counterexamples.json"

                os.environ["OSMP_SYNTH_FALLBACK_PKG_TEST"] = "1"
                rc1, _, out1 = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc1, 0, out1)
                ckpt1 = json.loads(ckpt_path.read_text(encoding="utf-8"))
                ce1 = json.loads(ce_path.read_text(encoding="utf-8"))
                self.assertEqual(ce1["calibration"]["fallback_pkg_tests"], ["fallback_pkg:py:tests/test_a.py"])
                self.assertEqual(ce1["calibration"]["mutants_killed"], 1)

                os.environ["OSMP_SYNTH_FALLBACK_PKG_TEST"] = "0"
                ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                ckpt2 = json.loads(ckpt_path.read_text(encoding="utf-8"))
                ce2 = json.loads(ce_path.read_text(encoding="utf-8"))
                self.assertEqual(ce2["calibration"]["synth_checkpoint_reused"], 0)
                self.assertNotEqual(ckpt1["fallback_pkg_fp"], ckpt2["fallback_pkg_fp"])
                self.assertNotEqual(ckpt1["ctx_key"], ckpt2["ctx_key"])
                self.assertNotEqual(ckpt1["base_ctx_key"], ckpt2["base_ctx_key"])

                os.environ["OSMP_SYNTH_FALLBACK_PKG_TEST"] = "1"
                with mock.patch.object(ephemeral_engine, "_discover_fallback_pkg_test_for_file", return_value=None):
                    ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                ckpt3 = json.loads(ckpt_path.read_text(encoding="utf-8"))
                ce3 = json.loads(ce_path.read_text(encoding="utf-8"))
                self.assertEqual(ce3["calibration"]["synth_checkpoint_reused"], 0)
                self.assertNotIn(ckpt3["fallback_pkg_fp"], {ckpt1["fallback_pkg_fp"], ckpt2["fallback_pkg_fp"]})
                self.assertNotIn(ckpt3["ctx_key"], {ckpt1["ctx_key"], ckpt2["ctx_key"]})
                self.assertNotIn(ckpt3["base_ctx_key"], {ckpt1["base_ctx_key"], ckpt2["base_ctx_key"]})
            finally:
                if saved_eph is None:
                    os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
                else:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = saved_eph
                if saved_fb is None:
                    os.environ.pop("OSMP_SYNTH_FALLBACK_PKG_TEST", None)
                else:
                    os.environ["OSMP_SYNTH_FALLBACK_PKG_TEST"] = saved_fb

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


class TestProvableVerifyDepScheduling(unittest.TestCase):
    @staticmethod
    def _write_exec(path: Path, body: str) -> Path:
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
        return path

    def test_simple_go_test_shell_parser_and_conservative_rejects(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()

            # 支持 hygiene 推荐的 rc=0; out="$(go test ... 2>&1)" || rc=$?; printf; exit 模板与单引号正则 $
            s_guarded = self._write_exec(
                root / "wo_guarded_verify.sh",
                """#!/usr/bin/env bash
set -euo pipefail
REPO="."
if [ "${1:-}" = "--repo" ] && [ -n "${2:-}" ]; then
  REPO="$2"
  shift 2
fi
cd "$REPO/submod"
rc=0
out="$(go test -count=1 -race -tags=integ -run '^TestAlpha$' ./pkg/api 2>&1)" || rc=$?
printf '%s\\n' "$out"
exit "$rc"
""",
            )
            spec_g, rsn_g = ephemeral_engine._parse_simple_go_test_shell_script(s_guarded)
            self.assertEqual(rsn_g, "")
            self.assertIsNotNone(spec_g)
            self.assertEqual(spec_g["cwd_rel"], "submod")
            self.assertEqual(spec_g["pkg_patterns"], ["./pkg/api"])
            self.assertEqual(spec_g["build_flags"], ["-race", "-tags", "integ"])

            # 支持 set +e 捕获模板与双括号 [[ ... && ... ]] 与 -C
            s_pluse = self._write_exec(
                root / "wo_pluse_verify.sh",
                """#!/usr/bin/env bash
set -euo pipefail
REPO="."
if [[ "${1:-}" == "--repo" && -n "${2:-}" ]]; then REPO="$2"; fi
set +e
output="$(go test -C "$REPO/submod" -count=1 -modfile=alt.mod ./pkg/a 2>&1)"
rc=$?
set -e
printf '%s\\n' "$output"
exit "$rc"
""",
            )
            spec_p, rsn_p = ephemeral_engine._parse_simple_go_test_shell_script(s_pluse)
            self.assertEqual(rsn_p, "")
            self.assertIsNotNone(spec_p)
            self.assertEqual(spec_p["cwd_rel"], "submod")
            self.assertEqual(spec_p["modfile_rel"], "submod/alt.mod")
            self.assertEqual(spec_p["build_flags"], ["-modfile", "alt.mod"])

            # 支持 cd && go test 单行直跑与构建环境变量前缀
            s_direct = self._write_exec(
                root / "wo_direct_verify.sh",
                """#!/usr/bin/env bash
set -e
REPO="."
if [ "$1" = "--repo" ]; then REPO="$2"; fi
cd "$REPO" && CGO_ENABLED=0 GOOS=darwin go test -count=1 ./pkg/b
""",
            )
            spec_d, rsn_d = ephemeral_engine._parse_simple_go_test_shell_script(s_direct)
            self.assertEqual(rsn_d, "")
            self.assertEqual(spec_d["build_env"], {"CGO_ENABLED": "0", "GOOS": "darwin"})

            # 复杂/未知形态一律保守拒绝
            reject_cases = [
                ("extra_cmd", "#!/usr/bin/env bash\nset -e\ngo test ./pkg/a\necho extra\n"),
                ("for_loop", "#!/usr/bin/env bash\nset -e\nfor p in ./pkg/a; do go test \"$p\"; done\n"),
                ("test_args", "#!/usr/bin/env bash\nset -e\ngo test ./pkg/a -- -cfg=x.json\n"),
                ("exec_wrapper", "#!/usr/bin/env bash\nset -e\ngo test -exec=./wrap ./pkg/a\n"),
                ("overlay_flag", "#!/usr/bin/env bash\nset -e\nGOFLAGS=-overlay=ov.json go test ./pkg/a\n"),
                ("unknown_env", "#!/usr/bin/env bash\nset -e\nFIXTURE=data.json go test ./pkg/a\n"),
                ("dynamic_pkg", "#!/usr/bin/env bash\nset -e\ngo test \"$PKG\"\n"),
                ("uninit_rc", "#!/usr/bin/env bash\nset -euo pipefail\nout=\"$(go test ./pkg/a 2>&1)\" || rc=$?\nprintf '%s\\n' \"$out\"\nexit \"$rc\"\n"),
                ("missing_exit", "#!/usr/bin/env bash\nset -euo pipefail\nrc=0\nout=\"$(go test ./pkg/a 2>&1)\" || rc=$?\nprintf '%s\\n' \"$out\"\n"),
                ("dot_source", "#!/usr/bin/env bash\nset -e\n. ./env.sh\ngo test ./pkg/a\n"),
                ("dotdot_cd", "#!/usr/bin/env bash\nset -e\ncd ../outside\ngo test ./pkg/a\n"),
                ("py_script", "#!/usr/bin/env python3\nimport subprocess\nsubprocess.run(['go', 'test', './pkg/a'], check=True)\n"),
                ("unprotected_capture", "#!/usr/bin/env bash\nset -euo pipefail\nout=\"$(go test ./pkg/a 2>&1)\"\nprintf '%s\\n' \"$out\"\n"),
            ]
            for name, body in reject_cases:
                ext = ".py" if name == "py_script" else ".sh"
                sp = self._write_exec(root / f"{name}{ext}", body)
                parsed, reason = ephemeral_engine._parse_simple_go_test_shell_script(sp)
                self.assertIsNone(parsed, f"{name} 必须保守拒绝，却解析出 {parsed}")
                self.assertTrue(reason, f"{name} 拒绝必须给出原因")

    def test_go_list_closure_soundness_embed_tags_replace_plugin_exec_and_cache_keys(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            repo = base / "repo"
            eph = base / "eph"
            (repo / "app" / "pkg" / "api").mkdir(parents=True)
            (repo / "app" / "pkg" / "core").mkdir(parents=True)
            (repo / "app" / "pkg" / "iso").mkdir(parents=True)
            (repo / "app" / "pkg" / "execpkg").mkdir(parents=True)
            (repo / "app" / "pkg" / "plugpkg").mkdir(parents=True)
            (repo / "shared").mkdir(parents=True)
            eph.mkdir(parents=True)

            (repo / "shared" / "go.mod").write_text("module example.com/shared\ngo 1.21\n", encoding="utf-8")
            (repo / "shared" / "s.go").write_text("package shared\nfunc Val() int { return 7 }\n", encoding="utf-8")
            (repo / "app" / "go.mod").write_text(
                "module example.com/app\ngo 1.21\nrequire example.com/shared v0.0.0\nreplace example.com/shared => ../shared\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "core" / "core.go").write_text(
                "package core\nimport \"example.com/shared\"\nfunc Base() int { return shared.Val() }\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "core" / "extra_tag.go").write_text(
                "//go:build withtag\n\npackage core\nfunc TagVal() int { return 1 }\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "api" / "data.txt").write_text("seed", encoding="utf-8")
            (repo / "app" / "pkg" / "api" / "api.go").write_text(
                "package api\nimport (\n\t_ \"embed\"\n\t\"example.com/app/pkg/core\"\n)\n//go:embed data.txt\nvar Seed string\nfunc Call() int { return core.Base() + len(Seed) }\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "api" / "api_test.go").write_text(
                "package api\nimport \"testing\"\nfunc TestCall(t *testing.T) { if Call() != 11 { t.Fatal() } }\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "iso" / "iso.go").write_text("package iso\nfunc Alone() int { return 3 }\n", encoding="utf-8")
            (repo / "app" / "pkg" / "iso" / "iso_test.go").write_text(
                "package iso\nimport \"testing\"\nfunc TestAlone(t *testing.T) { if Alone() != 3 { t.Fatal() } }\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "execpkg" / "e.go").write_text("package execpkg\nfunc E() int { return 1 }\n", encoding="utf-8")
            (repo / "app" / "pkg" / "execpkg" / "e_test.go").write_text(
                "package execpkg\nimport (\n\t\"os/exec\"\n\t\"testing\"\n)\nfunc TestE(t *testing.T) { _ = exec.Command }\n",
                encoding="utf-8",
            )
            (repo / "app" / "pkg" / "plugpkg" / "p.go").write_text(
                "package plugpkg\nimport _ \"plugin\"\nfunc P() int { return 1 }\n",
                encoding="utf-8",
            )

            h = eph / "harness"
            h.mkdir(parents=True)
            s_api = self._write_exec(
                h / "wo_api_verify.sh",
                "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO/app\"\nrc=0\nout=\"$(go test -count=1 ./pkg/api 2>&1)\" || rc=$?\nprintf '%s\\n' \"$out\"\nexit \"$rc\"\n",
            )
            s_api_tag = self._write_exec(
                h / "wo_api_tag_verify.sh",
                "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO/app\"\ngo test -tags=withtag -count=1 ./pkg/api\n",
            )
            s_exec = self._write_exec(
                h / "wo_exec_verify.sh",
                "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO/app\"\ngo test -count=1 ./pkg/execpkg\n",
            )
            s_plug = self._write_exec(
                h / "wo_plug_verify.sh",
                "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO/app\"\ngo test -count=1 ./pkg/plugpkg\n",
            )
            s_missing = self._write_exec(
                h / "wo_missing_verify.sh",
                "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO/app\"\ngo test -count=1 ./pkg/does_not_exist\n",
            )
            s_complex = self._write_exec(
                h / "wo_complex_verify.sh",
                "#!/usr/bin/env bash\nset -euo pipefail\ngo test ./pkg/iso\necho extra\n",
            )

            plan_map, meta_map = ephemeral_engine._analyze_verify_script_deps(
                repo, eph, [s_api, s_api_tag, s_exec, s_plug, s_missing, s_complex]
            )
            self.assertTrue(plan_map["wo_api_verify.sh"]["provable"])
            api_closure = plan_map["wo_api_verify.sh"]["closure_files"]
            self.assertIn("app/pkg/api/api.go", api_closure)
            self.assertIn("app/pkg/api/data.txt", api_closure)
            self.assertIn("app/pkg/core/core.go", api_closure)
            self.assertIn("shared/s.go", api_closure)
            self.assertNotIn("app/pkg/core/extra_tag.go", api_closure)
            self.assertNotIn("app/pkg/iso/iso.go", api_closure)

            self.assertTrue(plan_map["wo_api_tag_verify.sh"]["provable"])
            self.assertIn("app/pkg/core/extra_tag.go", plan_map["wo_api_tag_verify.sh"]["closure_files"])

            self.assertFalse(plan_map["wo_exec_verify.sh"]["provable"])
            self.assertEqual(plan_map["wo_exec_verify.sh"]["reason"], "go_test_imports_os_exec")
            self.assertFalse(plan_map["wo_plug_verify.sh"]["provable"])
            self.assertEqual(plan_map["wo_plug_verify.sh"]["reason"], "go_uses_plugin")
            self.assertFalse(plan_map["wo_missing_verify.sh"]["provable"])
            self.assertEqual(plan_map["wo_missing_verify.sh"]["reason"], "go_list_failed")
            self.assertFalse(plan_map["wo_complex_verify.sh"]["provable"])
            self.assertEqual(plan_map["wo_complex_verify.sh"]["reason"], "extra_statements_after_go_test")

            # 调度验证：touches 写错不能跳过闭包内或不可证脚本；touches 误写也不能阻止可证明跳过
            entries = [
                {"script": s_api, "touches": ["app/pkg/iso/iso.go"], "elapsed_sec": 0.1},
                {"script": s_exec, "touches": ["docs/unrelated.md"], "elapsed_sec": 0.2},
                {"script": s_complex, "touches": ["docs/unrelated.md"], "elapsed_sec": 0.3},
            ]
            st_core: dict = {}
            m_core, u_core = ephemeral_engine._order_verify_scripts_for_mutant(
                entries, "app/pkg/core/core.go", impacted_files={"app/pkg/core/core.go"}, script_deps_map=plan_map, stats_out=st_core
            )
            self.assertEqual(m_core, [])
            self.assertEqual([p.name for p in u_core], ["wo_api_verify.sh", "wo_exec_verify.sh", "wo_complex_verify.sh"])
            self.assertEqual(st_core["unmatched_skipped_provable"], 0)
            self.assertEqual(st_core["unmatched_kept_in_closure"], 1)
            self.assertEqual(st_core["unmatched_kept_conservative"], 2)

            st_iso: dict = {}
            m_iso, u_iso = ephemeral_engine._order_verify_scripts_for_mutant(
                entries, "app/pkg/iso/iso.go", impacted_files={"app/pkg/iso/iso.go"}, script_deps_map=plan_map, stats_out=st_iso
            )
            self.assertEqual(m_iso, [])
            self.assertEqual([p.name for p in u_iso], ["wo_exec_verify.sh", "wo_complex_verify.sh"])
            self.assertEqual(st_iso["skip_reasons"], {"not_in_go_list_closure": 1})

            # go.mod 元数据变更对可证明 Go 脚本永不跳过
            m_mod, u_mod = ephemeral_engine._order_verify_scripts_for_mutant(
                entries, "app/go.mod", script_deps_map=plan_map
            )
            self.assertEqual(m_mod, [])
            self.assertIn("wo_api_verify.sh", [p.name for p in u_mod])

            # 缓存键随 verify_env_fp 与 verify_deps_fp 精确失效
            env_fp_1 = ephemeral_engine._compute_verify_env_fingerprint({"GOOS": "darwin"}, go_version="go1.27.1")
            env_fp_2 = ephemeral_engine._compute_verify_env_fingerprint({"GOOS": "linux"}, go_version="go1.27.1")
            env_fp_3 = ephemeral_engine._compute_verify_env_fingerprint({"GOOS": "darwin"}, go_version="go1.28.0")
            self.assertEqual(len({env_fp_1, env_fp_2, env_fp_3}), 3)

            deps_fp_1 = ephemeral_engine._compute_verify_deps_fingerprint(meta_map, verify_env_fp=env_fp_1)
            meta_mut = dict(meta_map)
            meta_mut["wo_api_verify.sh"] = dict(meta_mut["wo_api_verify.sh"], closure_sha256="deadbeef")
            deps_fp_2 = ephemeral_engine._compute_verify_deps_fingerprint(meta_mut, verify_env_fp=env_fp_1)
            self.assertNotEqual(deps_fp_1, deps_fp_2)

            k_base_1 = ephemeral_engine._compute_synth_base_ctx_key("c", "b", "p", 0, verify_env_fp=env_fp_1)
            k_base_2 = ephemeral_engine._compute_synth_base_ctx_key("c", "b", "p", 0, verify_env_fp=env_fp_2)
            k_ctx_1 = ephemeral_engine._compute_synth_ctx_key("c", "b", "p", "h", 0, verify_deps_fp=deps_fp_1)
            k_ctx_2 = ephemeral_engine._compute_synth_ctx_key("c", "b", "p", "h", 0, verify_deps_fp=deps_fp_2)
            self.assertNotEqual(k_base_1, k_base_2)
            self.assertNotEqual(k_ctx_1, k_ctx_2)

    def test_cmd_synth_go_provable_pruning_persists_counts_and_invalidates_cache(self):
        import contextlib
        import io
        from unittest import mock

        tests_dir = str(Path(__file__).resolve().parent)
        if tests_dir not in sys.path:
            sys.path.insert(0, tests_dir)
        from test_v3_review_and_concurrency import make_valid_v3_plan

        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            repo = base / "repo"
            eph_override = base / "eph"
            (repo / "pkg" / "core").mkdir(parents=True)
            (repo / "pkg" / "api").mkdir(parents=True)
            (repo / "pkg" / "iso").mkdir(parents=True)
            (repo / "pkg" / "execpkg").mkdir(parents=True)
            _init_git_repo(repo)

            (repo / "go.mod").write_text("module example.com/osmpgo\ngo 1.21\n", encoding="utf-8")
            (repo / "pkg" / "core" / "core.go").write_text("package core\nfunc Val() int { return 1 }\n", encoding="utf-8")
            (repo / "pkg" / "api" / "api.go").write_text(
                "package api\nimport \"example.com/osmpgo/pkg/core\"\nfunc Out() int { return core.Val() + 1 }\n",
                encoding="utf-8",
            )
            (repo / "pkg" / "api" / "api_test.go").write_text(
                "package api\nimport \"testing\"\nfunc TestOut(t *testing.T) { if Out() != 11 { t.Fatalf(\"AssertionError: got %d\", Out()) } }\n",
                encoding="utf-8",
            )
            (repo / "pkg" / "iso" / "iso.go").write_text("package iso\nfunc Iso() int { return 2 }\n", encoding="utf-8")
            (repo / "pkg" / "iso" / "iso_test.go").write_text(
                "package iso\nimport \"testing\"\nfunc TestIso(t *testing.T) { if Iso() != 20 { t.Fatalf(\"AssertionError: got %d\", Iso()) } }\n",
                encoding="utf-8",
            )
            (repo / "pkg" / "execpkg" / "e.go").write_text("package execpkg\nfunc E() int { return 1 }\n", encoding="utf-8")
            (repo / "pkg" / "execpkg" / "e_test.go").write_text(
                "package execpkg\nimport (\n\t\"os/exec\"\n\t\"testing\"\n)\nfunc TestE(t *testing.T) { _ = exec.Command }\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-q", "-m", "base")

            cdir = repo / "openspec" / "changes" / "go-prune"
            cdir.mkdir(parents=True)
            plan = make_valid_v3_plan("go-prune")
            (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            saved_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
            saved_goflags = os.environ.get("GOFLAGS")
            saved_workers = os.environ.get("OSMP_SYNTH_WORKERS")
            try:
                os.environ["OSMP_EPHEMERAL_ROOT"] = str(eph_override)
                os.environ["OSMP_SYNTH_WORKERS"] = "1"
                os.environ.pop("GOFLAGS", None)
                eph_root = ephemeral_engine.ephemeral_root_of(repo, "go-prune")
                harness = eph_root / "harness"
                harness.mkdir(parents=True, exist_ok=True)
                self._write_exec(
                    harness / "probe_slice.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"symbols": [{"id": "pkg/core/core.go:Val", "file": "pkg/core/core.go", "start_line": 2, "end_line": 2, "exported": True}, {"id": "pkg/iso/iso.go:Iso", "file": "pkg/iso/iso.go", "start_line": 2, "end_line": 2, "exported": True}], "call_edges": [], "state_rw": [], "entry_roots": ["pkg/core/core.go:Val", "pkg/iso/iso.go:Iso"]}))\n',
                )
                self._write_exec(
                    harness / "probe_trace.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "invariants": [{"id": "i1", "holds": True, "value": 1, "file": "pkg/core/core.go", "line": 2}]}))\n',
                )
                self._write_exec(
                    harness / "symptom_witness.py",
                    '#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\nrepo = Path(sys.argv[sys.argv.index("--repo") + 1])\nassert "return 1 }" not in (repo / "pkg/core/core.go").read_text(encoding="utf-8")\nprint("SYM_OK")\n',
                )
                rc_pr, lines_pr, out_pr = ephemeral_engine.cmd_probe(cdir, repo_root=repo)
                self.assertEqual(rc_pr, 0, f"{lines_pr}\n{out_pr}")
                norm = plan_ir.normalize_plan(plan)
                rc_sg, lines_sg = ephemeral_engine.sign_v3(
                    cdir, plan_ir.semantic_hash(norm), plan_ir.review_ack_digest(norm), repo_root=repo
                )
                self.assertEqual(rc_sg, 0, f"{lines_sg}")

                # 候选改动：core.go 与 iso.go 同时变更
                (repo / "pkg" / "core" / "core.go").write_text("package core\nfunc Val() int { return 10 }\n", encoding="utf-8")
                (repo / "pkg" / "iso" / "iso.go").write_text("package iso\nfunc Iso() int { return 20 }\n", encoding="utf-8")

                self._write_exec(
                    harness / "blind_pbt.py",
                    '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"executed_cases": 1, "findings": []}))\n',
                )
                self._write_exec(
                    harness / "diff_mutator.py",
                    """#!/usr/bin/env python3
import json, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "m1.patch").write_text("--- a/pkg/core/core.go\\n+++ b/pkg/core/core.go\\n@@ -2,1 +2,1 @@\\n-func Val() int { return 10 }\\n+func Val() int { return 99 }\\n", encoding="utf-8")
(out / "m2.patch").write_text("--- a/pkg/iso/iso.go\\n+++ b/pkg/iso/iso.go\\n@@ -2,1 +2,1 @@\\n-func Iso() int { return 20 }\\n+func Iso() int { return 88 }\\n", encoding="utf-8")
(out / "manifest.json").write_text(json.dumps({"mutants": [
    {"id": "m1", "file": "pkg/core/core.go", "line": 2, "patch": "m1.patch"},
    {"id": "m2", "file": "pkg/iso/iso.go", "line": 2, "patch": "m2.patch"},
]}), encoding="utf-8")
""",
                )
                # 故意让 wo_api 的 touches 不包含 pkg/core/core.go（证明不凭 touches 跳过）
                self._write_exec(
                    harness / "wo_WO-01-api_01_1_verify.sh",
                    "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO\"\nrc=0\nout=\"$(go test -count=1 ./pkg/api 2>&1)\" || rc=$?\nprintf '%s\\n' \"$out\"\nexit \"$rc\"\n",
                )
                self._write_exec(
                    harness / "wo_WO-02-iso_02_1_verify.sh",
                    "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO\"\nrc=0\nout=\"$(go test -count=1 ./pkg/iso 2>&1)\" || rc=$?\nprintf '%s\\n' \"$out\"\nexit \"$rc\"\n",
                )
                self._write_exec(
                    harness / "wo_WO-03-exec_03_1_verify.sh",
                    "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO\"\ngo test -count=1 ./pkg/execpkg\n",
                )
                proven_dir = cdir / ".osmp" / "proven"
                proven_dir.mkdir(parents=True, exist_ok=True)
                (proven_dir / "WO-01-api_01_1.json").write_text(
                    json.dumps({"wo_id": "WO-01-api_01_1", "leaves": ["01-core#01.1"], "touches": ["pkg/api/api.go"], "verify_elapsed_sec": 0.2}),
                    encoding="utf-8",
                )
                (proven_dir / "WO-02-iso_02_1.json").write_text(
                    json.dumps({"wo_id": "WO-02-iso_02_1", "leaves": ["02-iso#02.1"], "touches": ["pkg/iso/iso.go"], "verify_elapsed_sec": 0.1}),
                    encoding="utf-8",
                )
                (proven_dir / "WO-03-exec_03_1.json").write_text(
                    json.dumps({"wo_id": "WO-03-exec_03_1", "leaves": ["03-exec#03.1"], "touches": ["pkg/execpkg/e.go"], "verify_elapsed_sec": 0.05}),
                    encoding="utf-8",
                )

                invoked_verify: list[tuple[str, str]] = []
                scheduled_by_file: dict[str, list[str]] = {}
                real_run_harness = ephemeral_engine.run_harness_script
                real_order_verify = ephemeral_engine._order_verify_scripts_for_mutant

                def _spy_run_harness(script_path, args, cwd, eph_root, timeout=120, extra_env=None):
                    sp_name = Path(script_path).name
                    if sp_name.startswith("wo_") and isinstance(extra_env, dict) and extra_env.get("OSMP_MUTANT_ID"):
                        invoked_verify.append((str(extra_env["OSMP_MUTANT_ID"]), sp_name))
                    return real_run_harness(script_path, args, cwd, eph_root, timeout=timeout, extra_env=extra_env)

                def _spy_order_verify(verify_entries, mut_file, impacted_files=None, script_deps_map=None, stats_out=None):
                    matched_s, unmatched_s = real_order_verify(
                        verify_entries,
                        mut_file,
                        impacted_files=impacted_files,
                        script_deps_map=script_deps_map,
                        stats_out=stats_out,
                    )
                    scheduled_by_file[str(mut_file)] = [p.name for p in matched_s] + [p.name for p in unmatched_s]
                    return matched_s, unmatched_s

                stdout_buf1 = io.StringIO()
                with (
                    mock.patch.object(ephemeral_engine, "run_harness_script", side_effect=_spy_run_harness),
                    mock.patch.object(ephemeral_engine, "_order_verify_scripts_for_mutant", side_effect=_spy_order_verify),
                    contextlib.redirect_stdout(stdout_buf1),
                ):
                    rc1, _, out1 = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc1, 0, out1)
                self.assertIn(
                    "SYNTH_PROGRESS phase=verify_deps scripts=3 provable=2 conservative=1",
                    stdout_buf1.getvalue(),
                )

                # m1 (pkg/core/core.go) 调度集合必含 wo_exec（保守）与 wo_api（闭包），绝不含且绝不触发 wo_iso（可证明无关）
                m1_scheduled = scheduled_by_file["pkg/core/core.go"]
                self.assertNotIn("wo_WO-02-iso_02_1_verify.sh", m1_scheduled)
                self.assertIn("wo_WO-03-exec_03_1_verify.sh", m1_scheduled)
                self.assertIn("wo_WO-01-api_01_1_verify.sh", m1_scheduled)
                m1_calls = [s for mid, s in invoked_verify if mid == "m1"]
                self.assertNotIn("wo_WO-02-iso_02_1_verify.sh", m1_calls)
                self.assertIn("wo_WO-01-api_01_1_verify.sh", m1_calls)

                ce1 = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                ckpt_path = ephemeral_engine._synth_checkpoint_path(eph_root)
                ckpt1 = json.loads(ckpt_path.read_text(encoding="utf-8"))
                vs1 = ce1["calibration"]["verify_schedule"]
                self.assertEqual(vs1, ckpt1["verify_schedule"])
                self.assertEqual(vs1["scripts_total"], 3)
                self.assertEqual(vs1["scripts_provable"], 2)
                self.assertEqual(vs1["scripts_conservative_full"], 1)
                self.assertEqual(vs1["reasons"], {"go_list_deps_test": 2, "go_test_imports_os_exec": 1})
                self.assertEqual(vs1["planned_unmatched_skipped_provable"], 2)
                self.assertEqual(vs1["planned_skip_reasons"], {"not_in_go_list_closure": 2})
                self.assertEqual(vs1["evaluated_unmatched_skipped_provable"], 2)
                self.assertEqual(vs1["evaluated_keep_reasons"]["go_test_imports_os_exec"], 2)
                self.assertIsNotNone(ephemeral_engine.load_synth_checkpoint_summary(cdir, repo_root=repo))

                # 更改全局 GOFLAGS 后，summary 与 synth 断点必须失效重算
                os.environ["GOFLAGS"] = "-p=1"
                self.assertIsNone(ephemeral_engine.load_synth_checkpoint_summary(cdir, repo_root=repo))
                rc2, _, out2 = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc2, 0, out2)
                ce2 = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                ckpt2 = json.loads(ckpt_path.read_text(encoding="utf-8"))
                self.assertEqual(ce2["calibration"]["synth_checkpoint_reused"], 0)
                self.assertNotEqual(ckpt1["verify_env_fp"], ckpt2["verify_env_fp"])
                self.assertNotEqual(ckpt1["base_ctx_key"], ckpt2["base_ctx_key"])
                self.assertNotEqual(ckpt1["ctx_key"], ckpt2["ctx_key"])

                # 伪造旧断点缺少 verify_env_fp / verify_script_deps 时，必须失效不予复用
                stale = dict(ckpt2)
                stale.pop("verify_env_fp", None)
                stale.pop("verify_script_deps", None)
                ephemeral_engine._save_synth_checkpoint(ckpt_path, stale)
                self.assertIsNone(ephemeral_engine.load_synth_checkpoint_summary(cdir, repo_root=repo))
                rc3, _, out3 = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc3, 0, out3)
                ce3 = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce3["calibration"]["synth_checkpoint_reused"], 0)

                # partial 复用：旧断点含 SURVIVED m1，若把原本无关的 wo_iso 改为也跑 ./pkg/core，m1 必须失效重跑
                ckpt3 = json.loads(ckpt_path.read_text(encoding="utf-8"))
                m1_key = next(k for k, v in ckpt3["results"].items() if v.get("id") == "m1")
                tampered = json.loads(json.dumps(ckpt3))
                tampered["results"][m1_key]["verdict"] = "SURVIVED"
                tampered["results"][m1_key]["killed"] = False
                tampered["results"][m1_key]["killer"] = ""
                ephemeral_engine._save_synth_checkpoint(ckpt_path, tampered)
                self._write_exec(
                    harness / "wo_WO-02-iso_02_1_verify.sh",
                    "#!/usr/bin/env bash\nset -euo pipefail\nREPO=\".\"\nif [ \"${1:-}\" = \"--repo\" ]; then REPO=\"$2\"; fi\ncd \"$REPO\"\nrc=0\nout=\"$(go test -count=1 ./pkg/iso ./pkg/core 2>&1)\" || rc=$?\nprintf '%s\\n' \"$out\"\nexit \"$rc\"\n",
                )
                rc4, _, out4 = ephemeral_engine.cmd_synth(cdir, repo_root=repo)
                self.assertEqual(rc4, 0, out4)
                ce4 = json.loads((cdir / ".osmp" / "counterexamples.json").read_text(encoding="utf-8"))
                self.assertEqual(ce4["calibration"]["synth_checkpoint_reused"], 0)
                self.assertEqual(ce4["calibration"]["mutants_killed"], 2)
            finally:
                if saved_eph is None:
                    os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
                else:
                    os.environ["OSMP_EPHEMERAL_ROOT"] = saved_eph
                if saved_goflags is None:
                    os.environ.pop("GOFLAGS", None)
                else:
                    os.environ["GOFLAGS"] = saved_goflags
                if saved_workers is None:
                    os.environ.pop("OSMP_SYNTH_WORKERS", None)
                else:
                    os.environ["OSMP_SYNTH_WORKERS"] = saved_workers


if __name__ == "__main__":
    unittest.main()
