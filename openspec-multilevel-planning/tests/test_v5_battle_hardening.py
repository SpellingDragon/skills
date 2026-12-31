#!/usr/bin/env python3
"""V5 regression suite for battle hardening: architectural lock, R17/R45 closure,
mutation hardening, AIMD recovery, multiline CI budget parsing, blind contract, and doctor drift."""

from __future__ import annotations

import ast
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ephemeral_engine  # noqa: E402
import logical_view  # noqa: E402
import osmp  # noqa: E402
import plan_ir  # noqa: E402


@contextmanager
def _temp_env(overrides: dict[str, str | None]):
    saved: dict[str, str | None] = {}
    for key, val in overrides.items():
        saved[key] = os.environ.get(key)
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val
    try:
        yield
    finally:
        for key, old in saved.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def _write_exec(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _write_sh(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )


def _init_repo(repo: Path) -> dict[str, str]:
    repo.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        }
    )
    _git(repo, "init", "-q", "-b", "main", env=env)
    _git(repo, "config", "user.name", "Tester", env=env)
    _git(repo, "config", "user.email", "tester@example.com", env=env)
    return env


def _commit_all(repo: Path, msg: str, env: dict[str, str]) -> str:
    _git(repo, "add", "-A", env=env)
    _git(repo, "commit", "-q", "-m", msg, env=env)
    return _git(repo, "rev-parse", "HEAD", env=env).stdout.strip()


def _make_plan(change: str) -> dict:
    return {
        "schema_version": 3,
        "change": change,
        "project": "battle-demo",
        "why": "verify v5 battle hardening invariants",
        "allow_test_touches": False,
        "min_mutation_kill_rate": 0.5,
        "critical_ports": ["mod_runtime.api"],
        "applicable_scenarios": [],
        "expected_breaks": [
            {
                "id": "EB-1",
                "target": "mod_runtime.api",
                "detail": "positive input now returns x + 10",
            }
        ],
        "symptom": {
            "user_quotes": [{"id": "S1", "quote": "runtime fails on positive input"}],
            "witness_script": "harness/symptom_witness",
            "must_answer_no": {
                "question": "Does leaf amendment bypass architectural signoff?",
                "answer": "不会——模块内叶修订强验高层架构哈希恒等且严限已签活跃模块前缀。",
            },
        },
        "adrs": [
            {
                "id": "ADR-1",
                "title": "Decouple architectural lock from leaf split",
                "decision": "Keep signed architectural contract immutable during leaf amendments",
                "rejected_alternatives": [{"option": "Disable lock", "reason": "Allows silent drift"}],
                "tradeoff": "Strict prefix checks for safe agility",
                "high_risk": True,
                "leaves": ["01-runtime#01.1", "02-sibling#02.1"],
            }
        ],
        "architecture": {
            "strict_edges": True,
            "modules": [
                {
                    "id": "mod_runtime",
                    "path_prefix": "src/runtime/",
                    "role": "Runtime module",
                    "op": "modify",
                    "leaves": ["01-runtime#01.1"],
                    "ports": [
                        {
                            "name": "api",
                            "op": "modify",
                            "breaking": False,
                            "signature": "compute(x: int) -> int",
                            "symbols": ["compute"],
                            "leaves": ["01-runtime#01.1"],
                        }
                    ],
                },
                {
                    "id": "mod_sibling",
                    "path_prefix": "src/sibling/",
                    "role": "Sibling module",
                    "op": "modify",
                    "leaves": ["02-sibling#02.1"],
                    "ports": [
                        {
                            "name": "helper_api",
                            "op": "modify",
                            "breaking": False,
                            "signature": "helper(x: int) -> int",
                            "symbols": ["helper"],
                            "leaves": ["02-sibling#02.1"],
                        }
                    ],
                },
                {
                    "id": "mod_frozen",
                    "path_prefix": "src/frozen/",
                    "role": "Unchanged keep module",
                    "op": "keep",
                    "leaves": [],
                    "ports": [
                        {
                            "name": "keep_api",
                            "op": "keep",
                            "breaking": False,
                            "signature": "keep_fn() -> int",
                            "symbols": ["keep_fn"],
                            "leaves": [],
                        }
                    ],
                },
            ],
            "edges": [
                {
                    "from": "mod_runtime",
                    "to": "mod_sibling",
                    "contract": "mod_sibling.helper_api",
                    "reason": "runtime delegates scaling to sibling helper",
                    "op": "add",
                    "leaves": ["01-runtime#01.1"],
                }
            ],
            "forbidden_edges": [],
            "state_ownership": [
                {
                    "id": "runtime_state",
                    "kind": "authority",
                    "carrier": "src/runtime/app.py",
                    "owner_module": "mod_runtime",
                    "derived_from": "-",
                    "invalidated_by": "-",
                    "rebuilt_by": "-",
                    "op": "modify",
                    "leaves": ["01-runtime#01.1"],
                }
            ],
        },
        "core_logic": {
            "sequences": [],
            "state_machines": [
                {
                    "id": "SM-1",
                    "title": "Order Lifecycle",
                    "states": ["INIT", "DONE"],
                    "invariants": ["No unverified transition"],
                    "transitions": [
                        {
                            "id": "T1",
                            "op": "add",
                            "from_state": "INIT",
                            "to_state": "DONE",
                            "event": "finish",
                            "guard": "verified",
                            "action": "mark_done",
                            "failure_post": {
                                "disk": "unchanged",
                                "memory": "unchanged",
                                "retry": "safe to retry",
                            },
                            "leaves": ["01-runtime#01.1"],
                        }
                    ],
                }
            ],
        },
        "contracts": [
            {
                "id": "C1",
                "kind": "MUST",
                "capability": "cap-runtime",
                "domain": "01-runtime",
                "title": "Compute contract",
                "when": "called with int",
                "then": "returns transformed int",
                "witness": "test",
                "leaf": "01-runtime#01.1",
                "test": "core_test",
                "command": "python3 -B tests/core_test.py",
                "red_log": "-",
                "mutation": "-",
                "require": "-",
                "forbid": "forbid bypass",
            }
        ],
        "domains": [
            {
                "id": "01-runtime",
                "milestone": "M1",
                "responsibility": "Runtime domain",
                "depends_on": [],
                "interface": "mod_runtime.api",
                "forbidden": "no cross-module write",
                "capability": "cap-runtime",
                "leaves": [
                    {
                        "id": "01.1",
                        "goal": "Implement runtime compute update",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["src/runtime/app.py", "src/runtime/err.go"],
                        "weight": 1.0,
                        "atomic_reason": "paired runtime files",
                        "verify": "harness/wo_verify",
                        "anchors": {"pos": [], "neg": [], "consumer": ""},
                    }
                ],
            },
            {
                "id": "02-sibling",
                "milestone": "M2",
                "responsibility": "Sibling domain",
                "depends_on": [],
                "interface": "mod_sibling.helper_api",
                "forbidden": "no cross-module write",
                "capability": "cap-sibling",
                "leaves": [
                    {
                        "id": "02.1",
                        "goal": "Implement sibling helper update",
                        "symptom_ids": ["S1"],
                        "depends_on": [],
                        "touches": ["src/sibling/util.py"],
                        "weight": 1.0,
                        "atomic_reason": "",
                        "verify": "harness/wo_verify",
                        "anchors": {"pos": [], "neg": [], "consumer": ""},
                    }
                ],
            },
        ],
        "core_suite": {
            "op": "add",
            "case_paths": ["tests/core_test.py"],
            "runner_command": "python3 -B tests/core_test.py",
            "ci_manifests": [".github/workflows/ci.yml"],
            "product_budgets": [],
            "leaves": ["01-runtime#01.1"],
        },
    }


def _seed_harness_basics(harness: Path) -> None:
    _write_sh(
        harness / "probe_slice",
        """repo="."
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) repo="$2"; shift 2 ;;
    --repo=*) repo="${1#--repo=}"; shift ;;
    *) shift ;;
  esac
done
[ -d "$repo" ] || exit 1
syms=""
roots=""
sep=""
for spec in \
  "src/runtime/app.py:compute" \
  "src/runtime/wire.py:wire" \
  "src/runtime/err.go:ErrScope" \
  "src/sibling/util.py:helper"
do
  rel="${spec%%:*}"
  name="${spec#*:}"
  p="$repo/$rel"
  if [ -f "$p" ]; then
    nlines=0
    while IFS= read -r line || [ -n "$line" ]; do
      nlines=$((nlines + 1))
    done < "$p"
    [ "$nlines" -ge 1 ] || nlines=1
    sid="${rel}:${name}"
    syms="${syms}${sep}{\\"id\\": \\"${sid}\\", \\"file\\": \\"${rel}\\", \\"start_line\\": 1, \\"end_line\\": ${nlines}, \\"exported\\": true}"
    roots="${roots}${sep}\\"${sid}\\""
    sep=", "
  fi
done
printf '{"symbols": [%s], "call_edges": [], "state_rw": [], "entry_roots": [%s]}\\n' "$syms" "$roots"
""",
    )
    _write_sh(
        harness / "probe_trace",
        """repo="."
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) repo="$2"; shift 2 ;;
    --repo=*) repo="${1#--repo=}"; shift ;;
    *) shift ;;
  esac
done
[ -d "$repo" ] || exit 1
printf '{"executed_cases": 1, "invariants": [{"id": "INV-1", "holds": true}]}\\n'
""",
    )
    _write_sh(
        harness / "symptom_witness",
        """repo="."
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) repo="$2"; shift 2 ;;
    --repo=*) repo="${1#--repo=}"; shift ;;
    *) shift ;;
  esac
done
if grep -Fq "return x + 10" "$repo/src/runtime/app.py"; then
  printf 'SYMPTOM_FIXED\\n'
  exit 0
fi
printf 'SYMPTOM_RED\\n'
exit 1
""",
    )
    _write_sh(
        harness / "blind_pbt",
        """target="."
while [ $# -gt 0 ]; do
  case "$1" in
    --repo|--candidate) target="$2"; shift 2 ;;
    --repo=*|--candidate=*) target="${1#*=}"; shift ;;
    *) shift ;;
  esac
done
[ -d "$target" ] || exit 1
printf '{"executed_cases": 1, "findings": []}\\n'
""",
    )
    _write_sh(
        harness / "diff_mutator",
        """out=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) out="$2"; shift 2 ;;
    --out=*) out="${1#--out=}"; shift ;;
    *) shift ;;
  esac
done
[ -n "$out" ] || exit 1
mkdir -p "$out"
printf '%s\\n' \\
  '--- a/src/runtime/err.go' '+++ b/src/runtime/err.go' '@@ -5,1 +5,1 @@' \\
  '-var ErrScope = errors.New("a")' '+var ErrScope = errors.New("b")' \\
  > "$out/m_go_sentinel.patch"
printf '%s\\n' \\
  '--- a/src/runtime/err.go' '+++ b/src/runtime/err.go' '@@ -6,1 +6,1 @@' \\
  '-const statusLabel = "alpha"' '+const statusLabel = "beta"' \\
  > "$out/m_go_priv_const.patch"
printf '%s\\n' \\
  '--- a/src/runtime/app.py' '+++ b/src/runtime/app.py' '@@ -2,1 +2,1 @@' \\
  '-    if x > 0:' '+    if x >= 0:' \\
  > "$out/m_crit_branch.patch"
printf '%s\\n' \\
  '--- a/src/runtime/app.py' '+++ b/src/runtime/app.py' '@@ -2,1 +2,1 @@' \\
  '-    if x > 0:' '+    if x < 0:' \\
  > "$out/m_crit_branch_alt.patch"
printf '%s\\n' \\
  '--- a/src/runtime/app.py' '+++ b/src/runtime/app.py' '@@ -3,1 +3,1 @@' \\
  '-        return x + 10' '+        return x + 11' \\
  > "$out/m_crit_ret.patch"
printf '%s\\n' \\
  '--- a/src/runtime/app.py' '+++ b/src/runtime/app.py' '@@ -4,1 +4,1 @@' \\
  '-    return x + 9' '+    return x + 12' \\
  > "$out/m_crit_else.patch"
printf '%s\\n' \\
  '--- a/src/sibling/util.py' '+++ b/src/sibling/util.py' '@@ -2,1 +2,1 @@' \\
  '-    return x * 3' '+    return x + 3' \\
  > "$out/m_sib_1.patch"
printf '%s\\n' \\
  '--- a/src/sibling/util.py' '+++ b/src/sibling/util.py' '@@ -2,1 +2,1 @@' \\
  '-    return x * 3' '+    return x - 3' \\
  > "$out/m_sib_2.patch"
printf '%s\\n' \\
  '--- a/src/sibling/util.py' '+++ b/src/sibling/util.py' '@@ -2,1 +2,1 @@' \\
  '-    return x * 3' '+    return x * 4' \\
  > "$out/m_sib_3.patch"
printf '%s\\n' \\
  '{"mutants": [' \\
  '  {"id": "m_go_sentinel", "file": "src/runtime/err.go", "line": 5, "patch": "m_go_sentinel.patch"},' \\
  '  {"id": "m_go_priv_const", "file": "src/runtime/err.go", "line": 6, "patch": "m_go_priv_const.patch"},' \\
  '  {"id": "m_crit_branch", "file": "src/runtime/app.py", "line": 2, "patch": "m_crit_branch.patch"},' \\
  '  {"id": "m_crit_branch_alt", "file": "src/runtime/app.py", "line": 2, "patch": "m_crit_branch_alt.patch"},' \\
  '  {"id": "m_crit_ret", "file": "src/runtime/app.py", "line": 3, "patch": "m_crit_ret.patch"},' \\
  '  {"id": "m_crit_else", "file": "src/runtime/app.py", "line": 4, "patch": "m_crit_else.patch"},' \\
  '  {"id": "m_sib_1", "file": "src/sibling/util.py", "line": 2, "patch": "m_sib_1.patch"},' \\
  '  {"id": "m_sib_2", "file": "src/sibling/util.py", "line": 2, "patch": "m_sib_2.patch"},' \\
  '  {"id": "m_sib_3", "file": "src/sibling/util.py", "line": 2, "patch": "m_sib_3.patch"}' \\
  ']}' \\
  > "$out/manifest.json"
""",
    )


class TestBattleHardeningSandboxLifecycle(unittest.TestCase):
    """Share one real signed ephemeral sandbox across non-destructive checks,
    running destructive fold last so total runtime stays well under 10s."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._td = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._td.name)
        cls._old_eph = os.environ.get("OSMP_EPHEMERAL_ROOT")
        os.environ["OSMP_EPHEMERAL_ROOT"] = str(cls.tmp / "eph")

        repo = cls.tmp / "repo"
        env = _init_repo(repo)
        (repo / "src" / "runtime").mkdir(parents=True)
        (repo / "src" / "sibling").mkdir(parents=True)
        (repo / "src" / "frozen").mkdir(parents=True)
        (repo / "src" / "runtime" / "app.py").write_text(
            "def compute(x: int) -> int:\n    return x + 1\n",
            encoding="utf-8",
        )
        (repo / "src" / "runtime" / "err.go").write_text(
            'package runtime\n\nimport "errors"\n\nvar ErrScope = errors.New("old")\nconst statusLabel = "init"\n',
            encoding="utf-8",
        )
        (repo / "src" / "sibling" / "util.py").write_text(
            "def helper(x: int) -> int:\n    return x * 2\n",
            encoding="utf-8",
        )
        (repo / "src" / "frozen" / "keep.py").write_text(
            "def keep_fn() -> int:\n    return 7\n",
            encoding="utf-8",
        )
        (repo / "tests").mkdir(parents=True)
        (repo / "tests" / "core_test.py").write_text(
            "import sys\nsys.path.insert(0, '.')\n"
            "from src.runtime.app import compute\n"
            "from src.sibling.util import helper\n"
            "assert compute(5) == 15\n"
            "assert compute(0) == 9\n"
            "assert helper(2) == 6\n"
            "print('core ok')\n",
            encoding="utf-8",
        )
        wf_dir = repo / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        (wf_dir / "ci.yml").write_text(
            "name: CI\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "      - run: python3 -B tests/core_test.py\n",
            encoding="utf-8",
        )
        _commit_all(repo, "base", env)

        change = "battle-v5"
        cdir = repo / "openspec" / "changes" / change
        cdir.mkdir(parents=True)
        plan = _make_plan(change)
        (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        eph_root = ephemeral_engine.ephemeral_root_of(repo, change)
        dirs = ephemeral_engine.ensure_ephemeral_dirs(eph_root)
        _seed_harness_basics(dirs["harness"])

        rc_p, lines_p, _ = ephemeral_engine.cmd_probe(cdir, repo_root=repo)
        assert rc_p == 0, f"cmd_probe failed: {lines_p}"
        rc_s, lines_s = ephemeral_engine.sign_v3(
            cdir,
            plan_ir.semantic_hash(plan),
            plan_ir.review_ack_digest(plan),
            repo_root=repo,
        )
        assert rc_s == 0, f"sign_v3 failed: {lines_s}"

        (repo / "src" / "runtime" / "app.py").write_text(
            "def compute(x: int) -> int:\n    if x > 0:\n        return x + 10\n    return x + 9\n",
            encoding="utf-8",
        )
        (repo / "src" / "runtime" / "err.go").write_text(
            'package runtime\n\nimport "errors"\n\nvar ErrScope = errors.New("a")\nconst statusLabel = "alpha"\n',
            encoding="utf-8",
        )
        (repo / "src" / "sibling" / "util.py").write_text(
            "def helper(x: int) -> int:\n    return x * 3\n",
            encoding="utf-8",
        )
        verify_body = (
            "import pathlib, sys\n"
            "repo = pathlib.Path(sys.argv[sys.argv.index('--repo') + 1]).resolve()\n"
            "sys.path.insert(0, str(repo))\n"
            "from src.runtime.app import compute\n"
            "from src.sibling.util import helper\n"
            "assert compute(5) == 15\n"
            "assert compute(0) == 9\n"
            "assert helper(2) == 6\n"
            "print('ok')\n"
        )
        for wo_id in ("WO-01-runtime_01_1", "WO-02-sibling_02_1"):
            _write_exec(dirs["harness"] / f"wo_{wo_id}_verify", verify_body)
            d_rc, d_lines, _ = ephemeral_engine.done_v3(cdir, wo_id, repo_root=repo)
            assert d_rc == 0, f"done_v3({wo_id}) failed: {d_lines}"

        cls.repo = repo
        cls.cdir = cdir
        cls.plan = plan
        cls.dirs = dirs
        cls.eph_root = eph_root

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._old_eph is None:
            os.environ.pop("OSMP_EPHEMERAL_ROOT", None)
        else:
            os.environ["OSMP_EPHEMERAL_ROOT"] = cls._old_eph
        cls._td.cleanup()

    def test_01_blind_contract_export_and_step_s3_leak_guard(self) -> None:
        bc_path = self.cdir / ".osmp" / "blind_contract.json"
        if bc_path.exists():
            bc_path.unlink()

        rc_st, _lines_st, out_st = osmp.cmd_step(self.cdir, repo_root=self.repo)
        self.assertEqual(rc_st, 0, msg=out_st)
        self.assertIn("S3_BLIND_ADVERSARY_SYNTH", out_st)
        self.assertIn("BLIND_CONTRACT:", out_st)
        self.assertIn("BLIND_ENVELOPE: tree-base + .osmp/blind_contract.json", out_st)
        self.assertTrue(bc_path.is_file())

        payload = json.loads(bc_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["public_ports"][0]["ports"][0]["signature"], "compute(x: int) -> int")
        self.assertEqual(payload["expected_breaks"][0]["id"], "EB-1")
        self.assertEqual(payload["state_machine_checklist"][0]["id"], "SM-1")
        self.assertIn("tree-base", payload["tree_base_dir"])

        raw_bc = json.dumps(payload, ensure_ascii=False)
        for leak in ("@@ -", "+++ b/", "--- a/", "diff --git ", "return x + 10", "return x * 3"):
            self.assertNotIn(leak, raw_bc)

        plan_file = self.cdir / "plan.json"
        saved_plan = plan_file.read_text(encoding="utf-8")
        try:
            leaked_plan = copy.deepcopy(self.plan)
            leaked_plan["symptom"]["user_quotes"][0]["quote"] = "@@ -1,1 +1,1 @@\n-old\n+new"
            plan_file.write_text(json.dumps(leaked_plan, ensure_ascii=False), encoding="utf-8")
            rc_lk, lines_lk, _ = ephemeral_engine.export_blind_contract(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_lk, 0)
            self.assertIn("osmp:盲对抗视野泄露", "\n".join(lines_lk))
            self.assertIn("R47", "\n".join(lines_lk))
        finally:
            plan_file.write_text(saved_plan, encoding="utf-8")

    def test_02_cross_module_keep_module_and_arch_contract_changes_rejected(self) -> None:
        lock_file = self.cdir / ".osmp" / "plan.lock.json"
        lock_snapshot = lock_file.read_text(encoding="utf-8")
        proven_snapshot = {
            p.name: p.read_text(encoding="utf-8")
            for p in sorted((self.cdir / ".osmp" / "proven").glob("*.json"))
        }

        def _mutate_cross_module(p: dict) -> None:
            p["domains"][0]["leaves"][0]["touches"].append("src/other/hack.py")

        def _mutate_keep_module(p: dict) -> None:
            p["domains"][0]["leaves"][0]["touches"].append("src/frozen/keep.py")

        def _mutate_adrs(p: dict) -> None:
            p["adrs"][0]["decision"] = "Bypass architectural lock"

        def _mutate_contracts(p: dict) -> None:
            p["contracts"][0]["then"] = "returns arbitrary int"

        def _mutate_ports(p: dict) -> None:
            p["architecture"]["modules"][0]["ports"][0]["signature"] = "compute(x: int, y: int) -> int"

        def _mutate_edges(p: dict) -> None:
            p["architecture"]["edges"].append(
                {
                    "from": "mod_sibling",
                    "to": "mod_frozen",
                    "contract": "mod_frozen.keep_api",
                    "reason": "new undeclared dependency",
                    "op": "add",
                    "leaves": ["02-sibling#02.1"],
                }
            )

        def _mutate_core_logic(p: dict) -> None:
            p["core_logic"]["state_machines"][0]["transitions"][0]["guard"] = "always"

        cases = [
            ("cross_module", _mutate_cross_module, "touches_outside_signed_modules", None),
            ("keep_module", _mutate_keep_module, "touches_outside_signed_modules", None),
            ("adrs", _mutate_adrs, "architectural_contract_changed", "adrs"),
            ("contracts", _mutate_contracts, "architectural_contract_changed", "contracts"),
            ("ports", _mutate_ports, "architectural_contract_changed", "architecture"),
            ("edges", _mutate_edges, "architectural_contract_changed", "architecture"),
            ("core_logic", _mutate_core_logic, "architectural_contract_changed", "core_logic"),
        ]
        for label, mutator, expected_reason, expected_section in cases:
            with self.subTest(case=label):
                cand = copy.deepcopy(self.plan)
                mutator(cand)
                ok_val, v_lines, report = plan_ir.validate_leaf_amendment(
                    self.plan, cand, repo_root=self.repo, change_dir=self.cdir
                )
                self.assertFalse(ok_val, msg=f"{label} unexpectedly passed: {v_lines}")
                self.assertEqual(report.get("reason"), expected_reason, msg=f"{label}: {report} {v_lines}")
                if expected_section is not None:
                    self.assertIn(expected_section, report.get("drifted_sections") or [])
                    self.assertNotEqual(
                        plan_ir.architectural_hash(cand),
                        plan_ir.architectural_hash(self.plan),
                    )
                rc_am, am_lines = ephemeral_engine.amend_leaves_v3(self.cdir, cand, repo_root=self.repo)
                self.assertNotEqual(rc_am, 0, msg=f"{label} amend_leaves_v3 unexpectedly passed: {am_lines}")
                self.assertEqual(lock_file.read_text(encoding="utf-8"), lock_snapshot)
                cur_proven = {
                    p.name: p.read_text(encoding="utf-8")
                    for p in sorted((self.cdir / ".osmp" / "proven").glob("*.json"))
                }
                self.assertEqual(cur_proven, proven_snapshot)

    def test_03_within_module_split_and_wire_amend_preserves_sibling_receipt(self) -> None:
        cdir_backup = self.tmp / "cdir_backup_amend"
        if cdir_backup.exists():
            shutil.rmtree(cdir_backup)
        shutil.copytree(self.cdir, cdir_backup)
        try:
            lock_file = self.cdir / ".osmp" / "plan.lock.json"
            lock_before = json.loads(lock_file.read_text(encoding="utf-8"))
            old_arch_sha = plan_ir.architectural_hash(self.plan)
            self.assertEqual(lock_before["architectural_sha256"], old_arch_sha)

            # Step 1: Split 01.1 into 01.1 + 01.2 with new in-module wiring file src/runtime/wire.py
            cand_split = copy.deepcopy(self.plan)
            cand_split["domains"][0]["leaves"].append(
                {
                    "id": "01.2",
                    "goal": "Add in-module wiring helper",
                    "symptom_ids": ["S1"],
                    "depends_on": ["01-runtime#01.1"],
                    "touches": ["src/runtime/wire.py"],
                    "weight": 0.5,
                    "atomic_reason": "",
                    "verify": "harness/wo_verify",
                    "anchors": {"pos": [], "neg": [], "consumer": ""},
                }
            )
            self.assertEqual(plan_ir.architectural_hash(cand_split), old_arch_sha)

            cand_split_path = self.tmp / "cand_split.json"
            cand_split_path.write_text(json.dumps(cand_split, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_s, lines_s, out_s = osmp.cmd_amend_leaves(self.cdir, plan_path=cand_split_path, repo_root=self.repo)
            self.assertEqual(rc_s, 0, msg=f"{lines_s}\n{out_s}")
            self.assertEqual(logical_view.lock_status_of(self.cdir)["status"], "SIGNED")

            lock_mid = json.loads(lock_file.read_text(encoding="utf-8"))
            self.assertEqual(lock_mid["architectural_sha256"], old_arch_sha)
            self.assertNotEqual(lock_mid["semantic_sha256"], lock_before["semantic_sha256"])
            self.assertEqual(len(lock_mid.get("amendment_history") or []), 1)
            self.assertTrue((self.cdir / ".osmp" / "proven" / "WO-01-runtime_01_1.json").is_file())
            self.assertTrue((self.cdir / ".osmp" / "proven" / "WO-02-sibling_02_1.json").is_file())

            # Step 2: Amend via CLI `osmp.py amend-leaves` to add wire.py to 01.1 touches;
            # only 01.1 receipt must be invalidated while sibling 02.1 receipt survives.
            cand_wire = copy.deepcopy(cand_split)
            cand_wire["domains"][0]["leaves"][0]["touches"] = [
                "src/runtime/app.py",
                "src/runtime/err.go",
                "src/runtime/wire.py",
            ]
            cand_wire["domains"][0]["leaves"][0]["atomic_reason"] = "coupled runtime wiring"
            cand_wire_path = self.tmp / "cand_wire.json"
            cand_wire_path.write_text(json.dumps(cand_wire, ensure_ascii=False, indent=2), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(SCRIPTS_DIR / "osmp.py"),
                    "amend-leaves",
                    str(self.cdir),
                    "--plan",
                    str(cand_wire_path),
                    "--repo",
                    str(self.repo),
                ],
                capture_output=True,
                text=True,
                env=os.environ.copy(),
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("AMEND_LEAVES: OK", proc.stdout)

            lock_after = json.loads(lock_file.read_text(encoding="utf-8"))
            self.assertEqual(lock_after["architectural_sha256"], old_arch_sha)
            self.assertEqual(len(lock_after.get("amendment_history") or []), 2)
            self.assertEqual(lock_after["amendment_history"][-1]["invalidated_orders"], ["WO-01-runtime_01_1"])
            self.assertEqual(lock_after["amendment_history"][-1]["preserved_orders"], ["WO-02-sibling_02_1"])
            self.assertFalse((self.cdir / ".osmp" / "proven" / "WO-01-runtime_01_1.json").exists())
            self.assertTrue((self.cdir / ".osmp" / "proven" / "WO-02-sibling_02_1.json").is_file())
            self.assertTrue((self.cdir / ".osmp" / "amendment_ledger.jsonl").is_file())
            backup_files = list((self.cdir / ".osmp" / "proven_backup").rglob("WO-01-runtime_01_1.json"))
            self.assertEqual(len(backup_files), 1)
        finally:
            if self.cdir.exists():
                shutil.rmtree(self.cdir)
            shutil.move(str(cdir_backup), str(self.cdir))

    def test_04_tampered_file_rogue_file_and_unauthorized_test_blocked(self) -> None:
        # 1. Tamper a proven file after done_v3 -> R17 blocks both cmd_synth and cmd_fold
        sib_file = self.repo / "src" / "sibling" / "util.py"
        saved_sib = sib_file.read_text(encoding="utf-8")
        try:
            sib_file.write_text("def helper(x: int) -> int:\n    return x * 99\n", encoding="utf-8")
            rc_ts, lines_ts, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_ts, 0)
            self.assertIn("osmp:沙箱写面越界", "\n".join(lines_ts))
            self.assertIn("R17", "\n".join(lines_ts))
            rc_tf, lines_tf, _ = ephemeral_engine.cmd_fold(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_tf, 0)
            self.assertIn("osmp:沙箱写面越界", "\n".join(lines_tf))
            self.assertIn("R17", "\n".join(lines_tf))
        finally:
            sib_file.write_text(saved_sib, encoding="utf-8")

        # 2. Drop an unauthorized non-test file -> R17 blocks both cmd_synth and cmd_fold
        rogue_src = self.repo / "src" / "rogue.py"
        try:
            rogue_src.write_text("VALUE = 1\n", encoding="utf-8")
            rc_rs, lines_rs, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_rs, 0)
            self.assertIn("osmp:沙箱写面越界", "\n".join(lines_rs))
            self.assertIn("R17", "\n".join(lines_rs))
            rc_rf, lines_rf, _ = ephemeral_engine.cmd_fold(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_rf, 0)
            self.assertIn("osmp:沙箱写面越界", "\n".join(lines_rf))
            self.assertIn("R17", "\n".join(lines_rf))
        finally:
            if rogue_src.exists():
                rogue_src.unlink()

        # 3. Drop an unauthorized test file -> R45 fires ahead of R17
        rogue_test = self.repo / "tests" / "test_rogue.py"
        try:
            rogue_test.write_text("assert True\n", encoding="utf-8")
            rc_us, lines_us, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_us, 0)
            msg_us = "\n".join(lines_us)
            self.assertIn("osmp:候选树驻留测试", msg_us)
            self.assertIn("R45", msg_us)
            rc_uf, lines_uf, _ = ephemeral_engine.cmd_fold(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_uf, 0)
            msg_uf = "\n".join(lines_uf)
            self.assertIn("osmp:候选树驻留测试", msg_uf)
            self.assertIn("R45", msg_uf)
        finally:
            if rogue_test.exists():
                rogue_test.unlink()

    def test_04a_synth_baseline_cache_parity_and_full_fingerprint_invalidation(self) -> None:
        ce_path = self.cdir / ".osmp" / "counterexamples.json"
        cache_path = ephemeral_engine._synth_baseline_cache_path(self.eph_root)
        ckpt_path = ephemeral_engine._synth_checkpoint_path(self.eph_root)
        harness = self.dirs["harness"]
        mut_sp = harness / "diff_mutator"
        sym_sp = harness / "symptom_witness"
        pbt_sp = harness / "blind_pbt"
        v1_sp = harness / "wo_WO-01-runtime_01_1_verify"
        v2_sp = harness / "wo_WO-02-sibling_02_1_verify"
        pb_sp = harness / "mutant_prebuild"

        orig_mut_txt = mut_sp.read_text(encoding="utf-8")
        orig_sym_txt = sym_sp.read_text(encoding="utf-8")
        orig_pbt_txt = pbt_sp.read_text(encoding="utf-8")
        lock = json.loads((self.cdir / ".osmp" / "plan.lock.json").read_text(encoding="utf-8"))
        base_commit = str(lock.get("base_commit") or "").strip()

        # Use a minimal 2-active-mutant (+2 static Go equiv skips) mutator to keep parity checks fast.
        _write_sh(
            mut_sp,
            """out=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) out="$2"; shift 2 ;;
    --out=*) out="${1#--out=}"; shift ;;
    *) shift ;;
  esac
done
[ -n "$out" ] || exit 1
mkdir -p "$out"
printf '%s\\n' \\
  '--- a/src/runtime/err.go' '+++ b/src/runtime/err.go' '@@ -5,1 +5,1 @@' \\
  '-var ErrScope = errors.New("a")' '+var ErrScope = errors.New("b")' \\
  > "$out/m_go_sentinel.patch"
printf '%s\\n' \\
  '--- a/src/runtime/err.go' '+++ b/src/runtime/err.go' '@@ -6,1 +6,1 @@' \\
  '-const statusLabel = "alpha"' '+const statusLabel = "beta"' \\
  > "$out/m_go_priv_const.patch"
printf '%s\\n' \\
  '--- a/src/runtime/app.py' '+++ b/src/runtime/app.py' '@@ -3,1 +3,1 @@' \\
  '-        return x + 10' '+        return x + 11' \\
  > "$out/m_crit_ret.patch"
printf '%s\\n' \\
  '--- a/src/sibling/util.py' '+++ b/src/sibling/util.py' '@@ -2,1 +2,1 @@' \\
  '-    return x * 3' '+    return x + 3' \\
  > "$out/m_sib_1.patch"
printf '%s\\n' \\
  '{"mutants": [' \\
  '  {"id": "m_go_sentinel", "file": "src/runtime/err.go", "line": 5, "patch": "m_go_sentinel.patch"},' \\
  '  {"id": "m_go_priv_const", "file": "src/runtime/err.go", "line": 6, "patch": "m_go_priv_const.patch"},' \\
  '  {"id": "m_crit_ret", "file": "src/runtime/app.py", "line": 3, "patch": "m_crit_ret.patch"},' \\
  '  {"id": "m_sib_1", "file": "src/sibling/util.py", "line": 2, "patch": "m_sib_1.patch"}' \\
  ']}' \\
  > "$out/manifest.json"
""",
        )
        orig_suite_fn = ephemeral_engine._run_mutation_suite_on_scratch
        control_calls = 0
        control_low_priorities: list[bool] = []

        def _spy_suite(*args, **kwargs):
            nonlocal control_calls
            d_out = kwargs.get("detail_out")
            if isinstance(d_out, dict) and d_out.get("mode") == "control":
                control_calls += 1
                control_low_priorities.append(bool(kwargs.get("low_priority")))
            return orig_suite_fn(*args, **kwargs)

        try:
            with _temp_env({"OSMP_STRATIFIED_MUTANT_CAP": None}):
                # 1. Cold run with baseline cache disabled writes cache and reports miss.
                cache_path.unlink(missing_ok=True)
                ckpt_path.unlink(missing_ok=True)
                control_calls = 0
                control_low_priorities.clear()
                with _temp_env({"OSMP_DISABLE_BASELINE_CACHE": "1"}), mock.patch.object(
                    ephemeral_engine, "_run_mutation_suite_on_scratch", side_effect=_spy_suite
                ):
                    rc_cold, lines_cold, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
                self.assertEqual(rc_cold, 0, msg=str(lines_cold))
                self.assertTrue(cache_path.is_file())
                self.assertEqual(control_calls, 1)
                self.assertEqual(control_low_priorities, [True])
                ce_cold = json.loads(ce_path.read_text(encoding="utf-8"))
                self.assertFalse(ce_cold["calibration"]["baseline_cache_hit"])
                self.assertTrue(json.loads(cache_path.read_text(encoding="utf-8")).get("passed"))

                # 2. Second identical run (mutant checkpoint cleared to isolate baseline cache)
                # hits cache and matches cold verdict/kill counts/calibration.
                ckpt_path.unlink(missing_ok=True)
                control_calls = 0
                with _temp_env({"OSMP_DISABLE_BASELINE_CACHE": None}), mock.patch.object(
                    ephemeral_engine, "_run_mutation_suite_on_scratch", side_effect=_spy_suite
                ):
                    rc_2, lines_2, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
                self.assertEqual(rc_2, 0, msg=str(lines_2))
                self.assertEqual(control_calls, 0)
                ce_2 = json.loads(ce_path.read_text(encoding="utf-8"))
                self.assertTrue(ce_2["calibration"]["baseline_cache_hit"])
                self.assertEqual(
                    ce_2["calibration"]["baseline_fingerprint"],
                    ce_cold["calibration"]["baseline_fingerprint"],
                )
                self.assertEqual(rc_cold, rc_2)
                self.assertEqual(ce_cold["hard_blocks"], ce_2["hard_blocks"])
                self.assertEqual(ce_cold["counterexamples"], ce_2["counterexamples"])
                self.assertEqual(ce_cold["screen_only"], ce_2["screen_only"])
                volatile_keys = {
                    "baseline_cache_hit",
                    "synth_elapsed_sec",
                    "synth_wall_sec_per_mutant",
                    "synth_core_sec_mean",
                    "synth_core_sec_p50",
                    "synth_core_sec_p90",
                    "synth_workers",
                    "synth_workers_min",
                    "synth_workers_peak",
                    "core_suite_elapsed_sec",
                }
                cal_cold_cmp = {k: v for k, v in ce_cold["calibration"].items() if k not in volatile_keys}
                cal_hit_cmp = {k: v for k, v in ce_2["calibration"].items() if k not in volatile_keys}
                self.assertEqual(cal_cold_cmp, cal_hit_cmp)

                # 3. Mutating ANY fingerprint input changes _compute_synth_baseline_fingerprint.
                _write_sh(
                    pb_sp,
                    'repo="."\n'
                    "while [ $# -gt 0 ]; do\n"
                    '  case "$1" in\n'
                    '    --repo) repo="$2"; shift 2 ;;\n'
                    '    --repo=*) repo="${1#--repo=}"; shift ;;\n'
                    "    *) shift ;;\n"
                    "  esac\n"
                    "done\n"
                    '[ -f "$repo/src/runtime/app.py" ] || exit 1\n'
                    "printf 'prebuild ok\\n'\n",
                )
                proven_orders = ephemeral_engine.proven_orders_v3(self.cdir)
                plan_sha = plan_ir.semantic_hash(self.plan)
                cand_sha = ephemeral_engine.compute_cand_tree_sha256(
                    self.repo, base_commit, exclude_rel_cdir=f"openspec/changes/{self.plan['change']}"
                )
                base_fp_kwargs = {
                    "base_commit": base_commit,
                    "plan_sha": plan_sha,
                    "cand_sha": cand_sha,
                    "sym_script": sym_sp,
                    "pbt_script": pbt_sp,
                    "prebuild_script": pb_sp,
                    "verify_scripts": [v1_sp, v2_sp],
                    "baseline_pbt_count": 1,
                    "proven_orders": proven_orders,
                }
                base_fp = ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs)
                self.assertNotEqual(
                    ephemeral_engine._compute_synth_baseline_fingerprint(**{**base_fp_kwargs, "cand_sha": "0" * 64}),
                    base_fp,
                )
                self.assertNotEqual(
                    ephemeral_engine._compute_synth_baseline_fingerprint(**{**base_fp_kwargs, "plan_sha": "1" * 64}),
                    base_fp,
                )
                for label, target in (("verifier", v1_sp), ("sym", sym_sp), ("pbt", pbt_sp), ("prebuild", pb_sp)):
                    orig_txt = target.read_text(encoding="utf-8")
                    try:
                        target.write_text(orig_txt + f"# mutate {label}\n", encoding="utf-8")
                        self.assertNotEqual(
                            ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs),
                            base_fp,
                            msg=f"{label} mutation did not change fingerprint",
                        )
                    finally:
                        target.write_text(orig_txt, encoding="utf-8")
                self.assertEqual(ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs), base_fp)
                if os.name == "posix":
                    with mock.patch.object(ephemeral_engine.os, "getpriority", return_value=0):
                        with _temp_env({"OSMP_SYNTH_NICE": "10"}):
                            fp_n10_from0 = ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs)
                        with _temp_env({"OSMP_SYNTH_NICE": "0"}):
                            fp_n0 = ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs)
                    with mock.patch.object(ephemeral_engine.os, "getpriority", return_value=10):
                        with _temp_env({"OSMP_SYNTH_NICE": "10"}):
                            fp_n10_from10 = ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs)
                        with _temp_env({"OSMP_SYNTH_NICE": "15"}):
                            fp_n15_from10 = ephemeral_engine._compute_synth_baseline_fingerprint(**base_fp_kwargs)
                    self.assertNotEqual(fp_n10_from0, fp_n0)
                    self.assertEqual(fp_n10_from0, fp_n10_from10)
                    self.assertNotEqual(fp_n15_from10, fp_n10_from10)

                # 4. End-to-end cache miss when adding mutant_prebuild (with cache enabled;
                # screen=True exercises Step 3a baseline caching without repeating full mutation sweep,
                # so restore the full counterexamples.json afterwards for test_04b's cmd_fold check).
                saved_ce_text = ce_path.read_text(encoding="utf-8")
                control_calls = 0
                try:
                    with _temp_env({"OSMP_DISABLE_BASELINE_CACHE": None}), mock.patch.object(
                        ephemeral_engine, "_run_mutation_suite_on_scratch", side_effect=_spy_suite
                    ):
                        rc_pb, lines_pb, _ = ephemeral_engine.cmd_synth(
                            self.cdir, repo_root=self.repo, screen=True, pilot_count=1
                        )
                    self.assertEqual(rc_pb, 0, msg=str(lines_pb))
                    self.assertEqual(control_calls, 1)
                    ce_pb = json.loads(ce_path.read_text(encoding="utf-8"))
                    self.assertFalse(ce_pb["calibration"]["baseline_cache_hit"])
                    self.assertNotEqual(
                        ce_pb["calibration"]["baseline_fingerprint"],
                        ce_cold["calibration"]["baseline_fingerprint"],
                    )
                finally:
                    ce_path.write_text(saved_ce_text, encoding="utf-8")
        finally:
            if pb_sp.exists():
                pb_sp.unlink()
            sym_sp.write_text(orig_sym_txt, encoding="utf-8")
            sym_sp.chmod(sym_sp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            pbt_sp.write_text(orig_pbt_txt, encoding="utf-8")
            pbt_sp.chmod(pbt_sp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            # Defer restoring full 7-mutant diff_mutator until test_04b finishes so rc_s2 stays fast.
            self.__class__._saved_orig_mut_txt = orig_mut_txt

    def test_04b_verifier_script_drift_rejected_by_synth_and_fold_until_reopened(self) -> None:
        ce_path = self.cdir / ".osmp" / "counterexamples.json"
        ckpt_path = self.eph_root / "cache" / "synth_checkpoint.json"
        cache_path = ephemeral_engine._synth_baseline_cache_path(self.eph_root)
        mut_sp = self.dirs["harness"] / "diff_mutator"
        v1 = self.dirs["harness"] / "wo_WO-01-runtime_01_1_verify"
        orig_v1_txt = v1.read_text(encoding="utf-8")
        try:
            with _temp_env({"OSMP_STRATIFIED_MUTANT_CAP": None}):
                rec_before = json.loads(
                    (self.cdir / ".osmp" / "proven" / "WO-01-runtime_01_1.json").read_text(encoding="utf-8")
                )
                old_vsha = str(rec_before.get("verify_sha256") or "")
                self.assertTrue(old_vsha)
                self.assertEqual(old_vsha, ephemeral_engine._compute_verify_scripts_digest([v1]))

                # Drift verifier script after proven receipt was recorded.
                v1.write_text(orig_v1_txt + "# drifted verifier\n", encoding="utf-8")
                v1.chmod(v1.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                drifted_vsha = ephemeral_engine._compute_verify_scripts_digest([v1])
                self.assertNotEqual(drifted_vsha, old_vsha)

                rc_sd, lines_sd, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
                self.assertNotEqual(rc_sd, 0)
                sd_text = "\n".join(lines_sd)
                self.assertIn("osmp:沙箱写面越界", sd_text)
                self.assertIn("验证脚本聚合摘要已漂移", sd_text)

                rc_fd, lines_fd, _ = ephemeral_engine.cmd_fold(self.cdir, repo_root=self.repo, bootstrap_model=False)
                self.assertNotEqual(rc_fd, 0)
                fd_text = "\n".join(lines_fd)
                self.assertIn("osmp:沙箱写面越界", fd_text)
                self.assertIn("验证脚本聚合摘要已漂移", fd_text)

                rc_ro, lines_ro, out_ro = ephemeral_engine.cmd_reopen(
                    self.cdir, ["WO-01-runtime_01_1"], repo_root=self.repo
                )
                self.assertEqual(rc_ro, 0, msg=f"{lines_ro}\n{out_ro}")
                rc_dn, lines_dn, out_dn = ephemeral_engine.done_v3(self.cdir, "WO-01-runtime_01_1", repo_root=self.repo)
                self.assertEqual(rc_dn, 0, msg=f"{lines_dn}\n{out_dn}")

                rec_after = json.loads(
                    (self.cdir / ".osmp" / "proven" / "WO-01-runtime_01_1.json").read_text(encoding="utf-8")
                )
                self.assertEqual(str(rec_after.get("verify_sha256") or ""), drifted_vsha)

                # Confirm synth succeeds again after reopen + done_v3 re-proves the drifted verifier
                # and refreshes the baseline cache (test_05 runs the full sweep and cmd_fold afterwards).
                old_cache_fp = (
                    json.loads(cache_path.read_text(encoding="utf-8")).get("fingerprint")
                    if cache_path.is_file()
                    else None
                )
                orig_suite_fn = ephemeral_engine._run_mutation_suite_on_scratch
                control_calls = 0

                def _spy_suite(*args, **kwargs):
                    nonlocal control_calls
                    d_out = kwargs.get("detail_out")
                    if isinstance(d_out, dict) and d_out.get("mode") == "control":
                        control_calls += 1
                    return orig_suite_fn(*args, **kwargs)

                with mock.patch.object(ephemeral_engine, "_run_mutation_suite_on_scratch", side_effect=_spy_suite):
                    rc_s2, lines_s2, _ = ephemeral_engine.cmd_synth(
                        self.cdir, repo_root=self.repo, screen=True, pilot_count=1
                    )
                self.assertEqual(rc_s2, 0, msg=str(lines_s2))
                self.assertEqual(control_calls, 1)
                self.assertTrue(cache_path.is_file())
                new_cache = json.loads(cache_path.read_text(encoding="utf-8"))
                self.assertTrue(new_cache.get("passed"))
                if old_cache_fp is not None:
                    self.assertNotEqual(new_cache.get("fingerprint"), old_cache_fp)
        finally:
            saved_mut = getattr(self.__class__, "_saved_orig_mut_txt", None)
            if saved_mut is not None:
                mut_sp.write_text(saved_mut, encoding="utf-8")
                mut_sp.chmod(mut_sp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                delattr(self.__class__, "_saved_orig_mut_txt")
            # Clear checkpoint so test_05 runs stratified cap from a clean slate;
            # test_05 finishes with cmd_fold, proving fold succeeds after reopen + done_v3.
            ckpt_path.unlink(missing_ok=True)
            cache_path.unlink(missing_ok=True)

    def test_05_synth_equiv_skip_stratified_cap_full_mutants_screen_and_fold(self) -> None:
        ce_path = self.cdir / ".osmp" / "counterexamples.json"
        ckpt_path = self.eph_root / "cache" / "synth_checkpoint.json"

        with _temp_env({"OSMP_STRATIFIED_MUTANT_CAP": None}):
            # 1. --screen writes watermark and hard-blocks cmd_fold (R25)
            rc_scr, lines_scr, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo, screen=True, pilot_count=2)
            self.assertEqual(rc_scr, 0, msg=str(lines_scr))
            ce_scr = json.loads(ce_path.read_text(encoding="utf-8"))
            self.assertTrue(ce_scr.get("screen_only"))
            self.assertTrue(ce_scr["calibration"].get("screen_only"))
            rc_blk, lines_blk, _ = ephemeral_engine.cmd_fold(self.cdir, repo_root=self.repo)
            self.assertNotEqual(rc_blk, 0)
            self.assertIn("osmp:快筛结果禁止折叠", "\n".join(lines_blk))
            _, _, st_meta = ephemeral_engine.derive_v3_step_state(self.cdir, repo_root=self.repo)
            self.assertEqual(st_meta["state"], "S3_BLIND_ADVERSARY_SYNTH")
            self.assertTrue(st_meta.get("screen_only"))

        # 2. Stratified cap preserves 100% of critical port mutants and branch representatives
        # while skipping the 2 Go sentinel/private-const equivalents without survival blocks.
        with _temp_env({"OSMP_STRATIFIED_MUTANT_CAP": "3"}):
            rc_cap, lines_cap, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo)
            self.assertEqual(rc_cap, 0, msg=str(lines_cap))
            ce_cap = json.loads(ce_path.read_text(encoding="utf-8"))
            cal_cap = ce_cap["calibration"]
            self.assertFalse(ce_cap.get("screen_only"))
            self.assertFalse(cal_cap["screen_only"])
            self.assertEqual(cal_cap["mutants_equivalent_skipped"], 2, msg=str(cal_cap))
            self.assertEqual(cal_cap["mutants_stratified_capped"], 2, msg=str(cal_cap))
            self.assertEqual(cal_cap["mutants_total"], 5, msg=str(cal_cap))
            self.assertEqual(cal_cap["mutants_survived"], 0, msg=str(ce_cap.get("counterexamples")))
            self.assertEqual(cal_cap["branches_covered"], cal_cap["branches_total"])

            ckpt_cap = json.loads(ckpt_path.read_text(encoding="utf-8"))
            ran_ids_cap = {str(v.get("id") or "") for v in (ckpt_cap.get("results") or {}).values()}
            critical_ids = {"m_crit_branch", "m_crit_branch_alt", "m_crit_ret", "m_crit_else"}
            self.assertTrue(critical_ids.issubset(ran_ids_cap), msg=str(ran_ids_cap))
            sib_kept = ran_ids_cap & {"m_sib_1", "m_sib_2", "m_sib_3"}
            self.assertEqual(len(sib_kept), 1, msg=str(ran_ids_cap))
            self.assertFalse(ran_ids_cap & {"m_go_sentinel", "m_go_priv_const"})

            # 3. full_mutants=True disables stratified capping while keeping static Go equiv skips
            rc_full, lines_full, _ = ephemeral_engine.cmd_synth(self.cdir, repo_root=self.repo, full_mutants=True)
            self.assertEqual(rc_full, 0, msg=str(lines_full))
            ce_full = json.loads(ce_path.read_text(encoding="utf-8"))
            cal_full = ce_full["calibration"]
            self.assertEqual(cal_full["mutants_stratified_capped"], 0, msg=str(cal_full))
            self.assertEqual(cal_full["mutants_equivalent_skipped"], 2, msg=str(cal_full))
            self.assertEqual(cal_full["mutants_total"], 7, msg=str(cal_full))
            self.assertEqual(cal_full["mutants_survived"], 0, msg=str(ce_full.get("counterexamples")))

            ckpt_full = json.loads(ckpt_path.read_text(encoding="utf-8"))
            ran_ids_full = {str(v.get("id") or "") for v in (ckpt_full.get("results") or {}).values()}
            self.assertEqual(ran_ids_full, critical_ids | {"m_sib_1", "m_sib_2", "m_sib_3"})

        # 4. Full synth clears screen_only watermark, unblocking cmd_fold
        rc_fd, lines_fd, _ = ephemeral_engine.cmd_fold(self.cdir, repo_root=self.repo, bootstrap_model=False)
        self.assertEqual(rc_fd, 0, msg=str(lines_fd))


class TestUnitHardeningChecks(unittest.TestCase):
    def test_go_sentinel_and_const_equivalence_classification(self) -> None:
        equiv_cases = [
            (
                "go_errors_new",
                "src/runtime/err.go",
                '-var ErrScope = errors.New("a")\n+var ErrScope = errors.New("b")\n',
            ),
            (
                "go_fmt_errorf_keep_wrap",
                "src/runtime/err.go",
                '-var ErrWrap = fmt.Errorf("wrap %w", err)\n+var ErrWrap = fmt.Errorf("failed: %w", err)\n',
            ),
            (
                "go_unexported_str_const",
                "src/runtime/err.go",
                '-const statusLabel = "alpha"\n+const statusLabel = "beta"\n',
            ),
        ]
        for label, rel, body in equiv_cases:
            with self.subTest(case=label):
                patch = f"--- a/{rel}\n+++ b/{rel}\n@@ -1,1 +1,1 @@\n{body}"
                res = ephemeral_engine._assess_mutant_signal_and_equivalence(patch, rel_file=rel)
                self.assertTrue(res["sentinel_or_const_equivalent"], msg=str(res))
                self.assertTrue(res["non_scorable_equivalent"], msg=str(res))

        non_equiv_cases = [
            (
                "go_fmt_errorf_w_to_v",
                "src/runtime/err.go",
                '-var ErrWrap = fmt.Errorf("wrap %w", err)\n+var ErrWrap = fmt.Errorf("wrap %v", err)\n',
            ),
            (
                "go_exported_num_const",
                "src/runtime/err.go",
                "-const MaxRetries = 3\n+const MaxRetries = 4\n",
            ),
            (
                "go_exported_str_const",
                "src/runtime/err.go",
                '-const StatusLabel = "alpha"\n+const StatusLabel = "beta"\n',
            ),
            (
                "go_sql_priv_const",
                "src/runtime/err.go",
                '-const queryText = "SELECT id"\n+const queryText = "SELECT name"\n',
            ),
            (
                "python_const",
                "src/runtime/app.py",
                "-MAX_LIMIT = 10\n+MAX_LIMIT = 11\n",
            ),
        ]
        for label, rel, body in non_equiv_cases:
            with self.subTest(case=label):
                patch = f"--- a/{rel}\n+++ b/{rel}\n@@ -1,1 +1,1 @@\n{body}"
                res = ephemeral_engine._assess_mutant_signal_and_equivalence(patch, rel_file=rel)
                self.assertFalse(res["non_scorable_equivalent"], msg=str(res))
                if label == "python_const":
                    self.assertEqual(res["equivalence_risk"], "none")

        go_lines = [
            "package runtime",
            'import "errors"',
            "const MaxRetries = 3",
            'var ErrScope = errors.New("a")',
        ]
        non_exec = ephemeral_engine._compute_go_non_exec_lines(go_lines)
        self.assertNotIn(3, non_exec)
        self.assertNotIn(4, non_exec)

    def test_aimd_relative_resource_recovery_capped_at_80_pct(self) -> None:
        sample = {"cpu_count": 10, "load_1m": 1.0, "load_ratio": 0.10, "mem_avail_ratio": 0.80, "vm_pressure_level": 1}
        ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=50,
            pinned_workers=None,
            resource_sampler=lambda: dict(sample),
            now=0.0,
        )
        ctrl.current_workers = 4
        self.assertEqual((ctrl.scale_up_cooldown_sec, ctrl.scale_down_cooldown_sec), (20.0, 20.0))
        w_after_md, r_md = ctrl.record_timeout(now=1.0)
        self.assertEqual((w_after_md, r_md), (2, "timeout_md"))

        t_now = 1.0
        # Within the 20s wall-clock cooldown window, completions must not trigger early AIMD recovery.
        for _ in range(2):
            for _ in range(max(2, ctrl.current_workers)):
                t_now += 0.5
                nw, rsn = ctrl.record_completion(0.2, remaining=40, now=t_now)
                self.assertEqual((nw, rsn), (2, None))
        # Even after cooldown_windows is drained, recovery stays throttled until 20s elapses from t=1.0.
        t_now = 19.0
        for _ in range(2):
            t_now += 0.5
            nw, rsn = ctrl.record_completion(0.2, remaining=40, now=t_now)
            self.assertEqual((nw, rsn), (2, None))
        self.assertEqual(ctrl.current_workers, 2)

        recovered: list[int] = []
        for _ in range(16):
            t_now += ctrl.scale_up_cooldown_sec
            for _ in range(max(2, ctrl.current_workers)):
                t_now += 0.5
                nw, rsn = ctrl.record_completion(0.2, remaining=40, now=t_now)
                if rsn == "aimd_recovery":
                    recovered.append(nw)
                    # Verify a follow-up completion window inside the 20s cooldown does not stack another bump.
                    if nw == 3:
                        t_burst = t_now
                        for _ in range(max(2, ctrl.current_workers)):
                            t_burst += 0.5
                            nw_burst, rsn_burst = ctrl.record_completion(0.2, remaining=40, now=t_burst)
                            self.assertEqual((nw_burst, rsn_burst), (3, None))
                        t_now = t_burst
        self.assertEqual(recovered, [3, 4, 5, 6, 7, 8])
        self.assertLessEqual(max(recovered), 8)

        # High relative load must prevent recovery and push concurrency down once cooldown settles.
        sample["load_1m"] = 9.5
        sample["load_ratio"] = 0.95
        t_now += ctrl.scale_down_cooldown_sec
        down_events: list[tuple[int, str | None]] = []
        for _ in range(max(2, ctrl.current_workers)):
            t_now += 0.5
            nw, rsn = ctrl.record_completion(0.2, remaining=30, now=t_now)
            if rsn is not None:
                down_events.append((nw, rsn))
        self.assertTrue(any(rsn == "resource_pressure" and nw < 8 for nw, rsn in down_events), msg=str(down_events))

    def test_budget_ci_multiline_run_order_and_swallowed_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wf_dir = root / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            cs = {
                "op": "add",
                "runner_command": "go test ./...",
                "case_paths": ["cmd/app/app_test.go"],
                "ci_manifests": [".github/workflows/ci.yml"],
                "product_budgets": [
                    {
                        "metric": "binary_size_bytes",
                        "max_value": 50000000,
                        "unit": "bytes",
                        "artifact_path": ".osmp-bin/app.test",
                        "measurement_command": "python3 scripts/measure_size.py .osmp-bin/app.test",
                        "ci_manifest": ".github/workflows/ci.yml",
                    }
                ],
            }

            good_wf = (
                "name: CI\njobs:\n  verify:\n    steps:\n      - run: |\n"
                "          go test -c -o .osmp-bin/app.test ./cmd/app\n"
                "          python3 scripts/measure_size.py .osmp-bin/app.test\n"
            )
            (wf_dir / "ci.yml").write_text(good_wf, encoding="utf-8")
            ok_good, err_good = ephemeral_engine._verify_budget_ci_execution_integrity(cs, root)
            self.assertTrue(ok_good, msg=err_good)

            bad_cases = [
                (
                    "measure_before_build",
                    "name: CI\njobs:\n  verify:\n    steps:\n      - run: |\n"
                    "          python3 scripts/measure_size.py .osmp-bin/app.test\n"
                    "          go test -c -o .osmp-bin/app.test ./cmd/app\n",
                ),
                (
                    "or_true_swallow",
                    "name: CI\njobs:\n  verify:\n    steps:\n      - run: |\n"
                    "          go test -c -o .osmp-bin/app.test ./cmd/app\n"
                    "          python3 scripts/measure_size.py .osmp-bin/app.test || true\n",
                ),
                (
                    "semicolon_chain",
                    "name: CI\njobs:\n  verify:\n    steps:\n      - run: |\n"
                    "          go test -c -o .osmp-bin/app.test ./cmd/app\n"
                    "          python3 scripts/measure_size.py .osmp-bin/app.test; true\n",
                ),
                (
                    "pipe_swallow",
                    "name: CI\njobs:\n  verify:\n    steps:\n      - run: |\n"
                    "          go test -c -o .osmp-bin/app.test ./cmd/app\n"
                    "          python3 scripts/measure_size.py .osmp-bin/app.test | cat\n",
                ),
            ]
            for label, yaml_text in bad_cases:
                with self.subTest(case=label):
                    (wf_dir / "ci.yml").write_text(yaml_text, encoding="utf-8")
                    ok_bad, err_bad = ephemeral_engine._verify_budget_ci_execution_integrity(cs, root)
                    self.assertFalse(ok_bad, msg=f"{label} unexpectedly passed")
                    self.assertTrue(err_bad)

    def test_doctor_runtime_copy_sync_and_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            fake_archify = tmp / "fake_archify"
            _write_sh(
                fake_archify,
                "printf 'Archify OK (Node.js v22.0.0)\\n'\nexit 0\n",
            )

            deployed = tmp / "deployed_skill"
            for rel in ("SKILL.md", "references/commands.md", "scripts/validate.sh"):
                src = REPO_ROOT / rel
                if src.is_file():
                    dst = deployed / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            for py_file in sorted((REPO_ROOT / "scripts").glob("*.py")):
                dst = deployed / "scripts" / py_file.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(py_file, dst)

            with _temp_env(
                {
                    "OSMP_ARCHIFY_BIN": str(fake_archify),
                    "OSMP_DEPLOYED_SKILL_DIRS": str(deployed),
                }
            ):
                rc_sync, lines_sync, out_sync = osmp.cmd_doctor(repo_root=REPO_ROOT)
                self.assertEqual(rc_sync, 0, msg=out_sync)
                self.assertTrue(
                    any(ln.startswith("PASS doctor:runtime_copy") and "(in sync)" in ln for ln in lines_sync),
                    msg=str(lines_sync),
                )

                # Introduce a single-byte drift in deployed copy; doctor must WARN with rc == 0.
                osmp_copy = deployed / "scripts" / "osmp.py"
                osmp_copy.write_text(osmp_copy.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")
                rc_drift, lines_drift, out_drift = osmp.cmd_doctor(repo_root=REPO_ROOT)
                self.assertEqual(rc_drift, 0, msg=out_drift)
                self.assertTrue(
                    any(ln.startswith("WARN doctor:runtime_copy") for ln in lines_drift),
                    msg=str(lines_drift),
                )

    def test_expected_assertion_sanitization_and_real_anchor_matching(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            eph_root = root / "eph"
            harness = eph_root / "harness"
            (repo / "tests").mkdir(parents=True)
            eph_root.mkdir(parents=True)
            harness.mkdir(parents=True)

            anchor = "CUSTOM_ASSERT_ANCHOR_42"
            (repo / "tests" / "test_target.py").write_text(
                f"assert True, '{anchor}'\n",
                encoding="utf-8",
            )
            next_marker = root / "next_called"
            tail_marker = root / "tail_called"

            v_std_fail = harness / "wo_std_fail_verify"
            _write_sh(
                v_std_fail,
                "printf 'AssertionError: value mismatch\\n'\nexit 1\n",
            )
            v_next = harness / "wo_next_verify"
            _write_exec(
                v_next,
                f"import pathlib, sys\npathlib.Path({str(next_marker)!r}).write_text('1', encoding='utf-8')\nsys.exit(0)\n",
            )
            v_anchor_hit = harness / "wo_anchor_hit_verify"
            _write_sh(
                v_anchor_hit,
                f"printf 'AssertionError: {anchor}\\n'\nexit 1\n",
            )
            v_anchor_miss = harness / "wo_anchor_miss_verify"
            _write_sh(
                v_anchor_miss,
                "printf 'AssertionError: different failure\\n'\nexit 1\n",
            )
            sym_script = harness / "symptom_witness"
            _write_sh(
                sym_script,
                f"[ -d \"$2\" ] || exit 1\nprintf 'sym' > {shlex.quote(str(tail_marker))}\nexit 0\n",
            )
            pbt_script = harness / "blind_pbt"
            _write_sh(
                pbt_script,
                f"[ -d \"$2\" ] || exit 1\nprintf 'pbt' > {shlex.quote(str(tail_marker))}\n"
                "printf '{\"executed_cases\": 1, \"findings\": []}\\n'\n",
            )

            corpus = ephemeral_engine._build_verifier_assertion_corpus(
                repo, [v_std_fail, v_next], sym_script=sym_script, pbt_script=pbt_script
            )
            self.assertEqual(ephemeral_engine._sanitize_mutant_expected_assertion("", corpus), ("", False))

            # Unbound descriptive operator text must be sanitized so AssertionError kills immediately on first verifier.
            desc_tok = "Replace assigned value with None"
            raw_cls = ephemeral_engine._classify_verifier_failure(
                1, "AssertionError: value mismatch", "", expected_assertion=desc_tok
            )
            self.assertEqual(raw_cls, "UNRELATED_ERROR")
            san_tok, was_san = ephemeral_engine._sanitize_mutant_expected_assertion(desc_tok, corpus)
            self.assertEqual((san_tok, was_san), ("", True))

            detail_san: dict = {}
            ok_san, _ = ephemeral_engine._run_mutation_suite_on_scratch(
                scratch=repo,
                tree_base=repo,
                eph_root=eph_root,
                harness_dir=harness,
                sym_script=sym_script,
                verify_scripts=[v_std_fail, v_next],
                pbt_script=pbt_script,
                baseline_pbt_count=0,
                matched_scripts=[v_std_fail, v_next],
                unmatched_scripts=[],
                detail_out=detail_san,
                expected_assertion=san_tok,
            )
            self.assertFalse(ok_san)
            self.assertEqual(detail_san["verdict"], "KILLED", msg=str(detail_san))
            self.assertEqual(detail_san["killer"], v_std_fail.name)
            self.assertFalse(next_marker.exists())
            self.assertFalse(tail_marker.exists())

            # Real anchor present in verifier/test corpus must be retained and enforced strictly.
            kept_tok, kept_san = ephemeral_engine._sanitize_mutant_expected_assertion(anchor, corpus)
            self.assertEqual((kept_tok, kept_san), (anchor, False))
            self.assertEqual(
                ephemeral_engine._classify_verifier_failure(
                    1, f"AssertionError: {anchor}", "", expected_assertion=kept_tok
                ),
                "KILLED",
            )
            self.assertEqual(
                ephemeral_engine._classify_verifier_failure(
                    1, "AssertionError: other", "", expected_assertion=kept_tok
                ),
                "UNRELATED_ERROR",
            )

            detail_hit: dict = {}
            ok_hit, _ = ephemeral_engine._run_mutation_suite_on_scratch(
                scratch=repo,
                tree_base=repo,
                eph_root=eph_root,
                harness_dir=harness,
                sym_script=sym_script,
                verify_scripts=[v_anchor_hit],
                pbt_script=pbt_script,
                baseline_pbt_count=0,
                matched_scripts=[v_anchor_hit],
                unmatched_scripts=[],
                detail_out=detail_hit,
                expected_assertion=kept_tok,
            )
            self.assertFalse(ok_hit)
            self.assertEqual(detail_hit["verdict"], "KILLED", msg=str(detail_hit))
            self.assertEqual(detail_hit["killer"], v_anchor_hit.name)

            detail_miss: dict = {}
            ok_miss, _ = ephemeral_engine._run_mutation_suite_on_scratch(
                scratch=repo,
                tree_base=repo,
                eph_root=eph_root,
                harness_dir=harness,
                sym_script=sym_script,
                verify_scripts=[v_anchor_miss],
                pbt_script=pbt_script,
                baseline_pbt_count=0,
                matched_scripts=[v_anchor_miss],
                unmatched_scripts=[],
                detail_out=detail_miss,
                expected_assertion=kept_tok,
            )
            self.assertFalse(ok_miss)
            self.assertEqual(detail_miss["verdict"], "UNRELATED_ERROR", msg=str(detail_miss))
            self.assertIn(v_anchor_miss.name, detail_miss["reason"])
            self.assertNotIn("FAKE_OR_INVALID_SCRIPT", detail_miss["reason"])

    def test_python_ast_and_shell_unittest_verify_closure_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            eph_root = root / "eph"
            harness = eph_root / "harness"
            (repo / "tests").mkdir(parents=True)
            harness.mkdir(parents=True)

            (repo / "pkg_a.py").write_text("def fn_a(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
            (repo / "pkg_b.py").write_text("def fn_b(x: int) -> int:\n    return x * 2\n", encoding="utf-8")
            (repo / "tests" / "test_pkg_b.py").write_text(
                "import unittest\nimport pkg_b\n\n"
                "class TestPkgB(unittest.TestCase):\n"
                "    def test_fn_b(self):\n"
                "        self.assertEqual(pkg_b.fn_b(2), 4)\n",
                encoding="utf-8",
            )

            py_verify = harness / "wo_b_py_verify"
            _write_exec(
                py_verify,
                "import pkg_b\nassert pkg_b.fn_b(2) == 4\nprint('ok')\n",
            )
            sh_verify = harness / "wo_b_sh_verify"
            sh_verify.write_text(
                "#!/usr/bin/env bash\n"
                "set -u\n"
                'repo="."\n'
                "while [ $# -gt 0 ]; do\n"
                '  case "$1" in\n'
                "    --repo)\n"
                "      shift\n"
                '      repo="$1"\n'
                "      shift\n"
                "      ;;\n"
                "    --repo=*)\n"
                '      repo="${1#--repo=}"\n'
                "      shift\n"
                "      ;;\n"
                "    *)\n"
                "      shift\n"
                "      ;;\n"
                "  esac\n"
                "done\n"
                'cd "$repo" && python3 -B -m unittest tests/test_pkg_b.py\n',
                encoding="utf-8",
            )
            sh_verify.chmod(sh_verify.stat().st_mode | stat.S_IXUSR)

            dyn_verify = harness / "wo_dyn_verify"
            _write_exec(
                dyn_verify,
                "import importlib\nmod_name = 'pkg_a'\nimportlib.import_module(mod_name)\nprint('ok')\n",
            )

            dep_plan, dep_meta = ephemeral_engine._analyze_verify_script_deps(
                repo, eph_root, [py_verify, sh_verify, dyn_verify]
            )
            for sp in (py_verify, sh_verify):
                info = dep_plan[sp.name]
                self.assertTrue(info["provable"], msg=str(info))
                self.assertEqual(info["kind"], "python_ast", msg=str(info))
                self.assertIn("pkg_b.py", info["closure_files"], msg=str(info))
                self.assertNotIn("pkg_a.py", info["closure_files"], msg=str(info))
                self.assertTrue(dep_meta[sp.name]["provable"])
                entry = {"script": sp, "touches": ["pkg_b.py"]}
                self.assertEqual(
                    ephemeral_engine._classify_verify_script_for_mutant(entry, "pkg_a.py", info),
                    ("skipped", "not_in_python_ast_closure"),
                )
                self.assertEqual(
                    ephemeral_engine._classify_verify_script_for_mutant(entry, "pkg_b.py", info),
                    ("matched", "in_python_ast_closure"),
                )

            self.assertIn("tests/test_pkg_b.py", dep_plan[sh_verify.name]["closure_files"])
            dyn_info = dep_plan[dyn_verify.name]
            self.assertFalse(dyn_info["provable"], msg=str(dyn_info))
            self.assertEqual(dyn_info["reason"], "python_dynamic_import", msg=str(dyn_info))
            self.assertFalse(dep_meta[dyn_verify.name]["provable"])
            self.assertEqual(
                ephemeral_engine._classify_verify_script_for_mutant(
                    {"script": dyn_verify, "touches": ["pkg_b.py"]}, "pkg_a.py", dyn_info
                ),
                ("unmatched", "python_dynamic_import"),
            )

    def test_fastest_first_verifier_order_and_fallback_pkg_tail_scheduling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            eph_root = root / "eph"
            harness = eph_root / "harness"
            repo.mkdir(parents=True)
            harness.mkdir(parents=True)
            call_log = root / "calls.log"

            def _rec_sh(label: str, exit_code: int, message: str = "") -> str:
                msg_line = f"printf '%s\\n' {shlex.quote(message)}\n" if message else ""
                return (
                    f"printf '%s\\n' {shlex.quote(label)} >> {shlex.quote(str(call_log))}\n"
                    f"{msg_line}"
                    f"exit {exit_code}\n"
                )

            v_fast_kill = harness / "wo_fast_kill_verify"
            _write_sh(v_fast_kill, _rec_sh(v_fast_kill.name, 1, "AssertionError: fast kill"))
            v_fast_pass = harness / "wo_fast_pass_verify"
            _write_sh(
                v_fast_pass,
                f"[ -d \"$2\" ] || exit 1\nprintf '%s\\n' {shlex.quote(v_fast_pass.name)} >> {shlex.quote(str(call_log))}\n"
                "printf 'ok\\n'\nexit 0\n",
            )
            v_slow_kill = harness / "wo_slow_kill_verify"
            _write_sh(v_slow_kill, _rec_sh(v_slow_kill.name, 1, "AssertionError: slow kill"))
            sym_script = harness / "symptom_witness"
            _write_sh(
                sym_script,
                f"[ -d \"$2\" ] || exit 1\nprintf 'symptom_witness\\n' >> {shlex.quote(str(call_log))}\n"
                "printf 'ok\\n'\nexit 0\n",
            )
            pbt_script = harness / "blind_pbt"
            _write_sh(
                pbt_script,
                f"[ -d \"$2\" ] || exit 1\nprintf 'blind_pbt\\n' >> {shlex.quote(str(call_log))}\n"
                "printf '{\"executed_cases\": 1, \"findings\": []}\\n'\n",
            )
            fallback_cmd = (
                "fallback_pkg",
                ["/bin/sh", "-c", _rec_sh("fallback_pkg", 1, "AssertionError: fallback kill")],
                ".",
            )
            timings = {
                v_slow_kill.name: 5.0,
                v_fast_kill.name: 0.1,
                v_fast_pass.name: 0.1,
                sym_script.name: 1.0,
                pbt_script.name: 2.0,
                "fallback_pkg": 10.0,
            }

            # Case 1: slow listed before fast -> fast runs first, kills, and stops before slow and fallback_pkg.
            detail_fast: dict = {}
            ok_fast, _ = ephemeral_engine._run_mutation_suite_on_scratch(
                scratch=repo,
                tree_base=repo,
                eph_root=eph_root,
                harness_dir=harness,
                sym_script=sym_script,
                verify_scripts=[v_slow_kill, v_fast_kill],
                pbt_script=pbt_script,
                baseline_pbt_count=0,
                matched_scripts=[v_slow_kill, v_fast_kill],
                unmatched_scripts=[],
                script_timings=timings,
                detail_out=detail_fast,
                fallback_pkg_cmd=fallback_cmd,
            )
            self.assertFalse(ok_fast)
            self.assertEqual(detail_fast["verdict"], "KILLED", msg=str(detail_fast))
            self.assertEqual(detail_fast["killer"], v_fast_kill.name)
            self.assertEqual(call_log.read_text(encoding="utf-8").splitlines(), [v_fast_kill.name])

            # Case 2: fast passes -> slow runs next and kills; fallback_pkg stays uncalled at tail.
            call_log.unlink()
            detail_second: dict = {}
            ok_second, _ = ephemeral_engine._run_mutation_suite_on_scratch(
                scratch=repo,
                tree_base=repo,
                eph_root=eph_root,
                harness_dir=harness,
                sym_script=sym_script,
                verify_scripts=[v_slow_kill, v_fast_pass],
                pbt_script=pbt_script,
                baseline_pbt_count=0,
                matched_scripts=[v_slow_kill, v_fast_pass],
                unmatched_scripts=[],
                script_timings=timings,
                detail_out=detail_second,
                fallback_pkg_cmd=fallback_cmd,
            )
            self.assertFalse(ok_second)
            self.assertEqual(detail_second["verdict"], "KILLED", msg=str(detail_second))
            self.assertEqual(detail_second["killer"], v_slow_kill.name)
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                [v_fast_pass.name, v_slow_kill.name],
            )

            # Case 3: no matched scripts -> fallback_pkg runs first and kills immediately.
            call_log.unlink()
            detail_fb: dict = {}
            ok_fb, _ = ephemeral_engine._run_mutation_suite_on_scratch(
                scratch=repo,
                tree_base=repo,
                eph_root=eph_root,
                harness_dir=harness,
                sym_script=sym_script,
                verify_scripts=[],
                pbt_script=pbt_script,
                baseline_pbt_count=0,
                matched_scripts=[],
                unmatched_scripts=[],
                script_timings=timings,
                detail_out=detail_fb,
                fallback_pkg_cmd=fallback_cmd,
            )
            self.assertFalse(ok_fb)
            self.assertEqual(detail_fb["verdict"], "KILLED", msg=str(detail_fb))
            self.assertEqual(detail_fb["killer"], "fallback_pkg")
            self.assertEqual(call_log.read_text(encoding="utf-8").splitlines(), ["fallback_pkg"])

    def test_stratified_cap_no_per_line_lock_and_fast_ramp_after_transient_load(self) -> None:
        hunks = [{"file": "src/app.py", "cand_start": 1, "cand_end": 60}]
        branches = [
            {"id": "B1", "file": "src/app.py", "start_line": 5, "end_line": 10},
            {"id": "B2", "file": "src/app.py", "start_line": 15, "end_line": 20},
        ]
        mutants = [
            {
                "id": f"m_{ln:02d}",
                "file": "src/app.py",
                "line": ln,
                "touched_lines": [ln],
                "patch_text": (
                    f"--- a/src/app.py\n+++ b/src/app.py\n@@ -{ln},1 +{ln},1 @@\n"
                    f"-    v{ln} = {ln}\n+    v{ln} = {ln + 1}\n"
                ),
            }
            for ln in range(1, 51)
        ]
        kept, capped = ephemeral_engine._apply_stratified_mutant_cap(
            mutants, branches, hunks, critical_ports=[], plan={}, cand_syms_by_file={}, cap=8
        )
        self.assertEqual(len(kept), 8)
        self.assertEqual(capped, 42)
        for br in branches:
            self.assertTrue(
                any(br["start_line"] <= int(m["line"]) <= br["end_line"] for m in kept),
                msg=f"branch {br['id']} uncovered: {[m['line'] for m in kept]}",
            )
        self.assertTrue(any(1 <= int(m["line"]) <= 60 for m in kept))

        sample = {
            "cpu_count": 12,
            "load_1m": 9.36,
            "load_ratio": 0.78,
            "mem_avail_ratio": 0.80,
            "vm_pressure_level": 1,
        }
        ctrl = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=50,
            pinned_workers=None,
            resource_sampler=lambda: dict(sample),
            now=0.0,
        )
        self.assertEqual(ctrl.current_workers, 1)
        self.assertEqual(ctrl.last_action, "init")

        sample["load_1m"] = 1.8
        sample["load_ratio"] = 0.15
        nw, rsn = ctrl.record_completion(0.2, remaining=40, now=1.0)
        self.assertEqual((nw, rsn), (4, "headroom_available"))
        self.assertEqual(ctrl.current_workers, 4)
        self.assertEqual(ctrl.scale_up_events, 1)

    def test_large_python_module_incremental_ast_prevalidation_equivalence(self) -> None:
        rel_file = "src/big_mod.py"
        parts = [
            '"""Large module header."""',
            "from __future__ import annotations",
            "",
            "MOD_SCALE = 10",
            "",
            "def identity_deco(fn):",
            "    return fn",
            "",
            "@identity_deco",
            "def decorated_fn(x: int, y: int) -> int:",
            '    """Compute decorated sum."""',
            "    total = x + y",
            "    return total",
            "",
            "class SampleBox:",
            '    """Sample container."""',
            "    def value(self, n: int) -> int:",
            "        return n + MOD_SCALE",
            "",
        ]
        pad_idx = 0
        while len("\n".join(parts).encode("utf-8")) < 20480:
            parts.extend(
                [
                    f"def _filler_{pad_idx}(x: int) -> int:",
                    f'    """Filler function {pad_idx}."""',
                    f"    return x + {pad_idx}",
                    "",
                ]
            )
            pad_idx += 1

        orig_text = "\n".join(parts) + "\n"
        orig_bytes = orig_text.encode("utf-8")
        self.assertGreaterEqual(len(orig_bytes), 20480)
        orig_lines = orig_text.splitlines()
        before_norm = ephemeral_engine._normalized_code_sha256(orig_bytes, rel_file)

        def _find(needle: str) -> int:
            for idx, ln in enumerate(orig_lines, 1):
                if ln == needle:
                    return idx
            raise AssertionError(f"needle not found: {needle!r}")

        def _patch_replace(ln: int, new_lines: list[str], old_count: int = 1, zero_ctx: bool = False) -> tuple[str, bool]:
            old_seg = orig_lines[ln - 1 : ln - 1 + old_count]
            if not zero_ctx and ln > 1 and ln - 1 + old_count < len(orig_lines):
                ctx_pre = orig_lines[ln - 2]
                ctx_post = orig_lines[ln - 1 + old_count]
                header = f"@@ -{ln - 1},{old_count + 2} +{ln - 1},{len(new_lines) + 2} @@"
                body = [" " + ctx_pre, *("-" + s for s in old_seg), *("+" + s for s in new_lines), " " + ctx_post]
            else:
                header = f"@@ -{ln},{old_count} +{ln},{len(new_lines)} @@"
                body = [*("-" + s for s in old_seg), *("+" + s for s in new_lines)]
            return f"--- a/{rel_file}\n+++ b/{rel_file}\n{header}\n" + "\n".join(body) + "\n", zero_ctx

        ln_mod_scale = _find("MOD_SCALE = 10")
        ln_dec_hdr = _find("def decorated_fn(x: int, y: int) -> int:")
        ln_dec_doc = _find('    """Compute decorated sum."""')
        ln_dec_sum = _find("    total = x + y")
        ln_cls_ret = _find("        return n + MOD_SCALE")
        ln_filler0 = _find("    return x + 0")
        ln_filler1 = _find("    return x + 1")

        cross_span_patch = (
            f"--- a/{rel_file}\n+++ b/{rel_file}\n"
            f"@@ -{ln_filler0},{ln_filler1 - ln_filler0 + 1} +{ln_filler0},{ln_filler1 - ln_filler0 + 1} @@\n"
            + "\n".join(
                (
                    "-" + orig_lines[i - 1]
                    + "\n+"
                    + orig_lines[i - 1].replace("return x + 0", "return x + 9").replace("return x + 1", "return x + 8")
                )
                if i in (ln_filler0, ln_filler1)
                else " " + orig_lines[i - 1]
                for i in range(ln_filler0, ln_filler1 + 1)
            )
            + "\n"
        )

        # (label, patch_text, is_zero_ctx, expect_fast, expect_changed, expect_syn_ok)
        cases = [
            ("subst_decorated_fn", *_patch_replace(ln_dec_sum, ["    total = x - y"]), True, True, True),
            ("subst_class_method", *_patch_replace(ln_cls_ret, ["        return n - MOD_SCALE"]), True, True, True),
            ("pseudo_inline_comment", *_patch_replace(ln_dec_sum, ["    total = x + y  # note"]), True, False, True),
            ("pseudo_docstring", *_patch_replace(ln_dec_doc, ['    """Updated doc."""']), True, False, True),
            (
                "pseudo_annotation",
                *_patch_replace(ln_dec_hdr, ["def decorated_fn(x: float, y: float) -> float:"]),
                True,
                False,
                True,
            ),
            ("synerr_unclosed_paren", *_patch_replace(ln_dec_sum, ["    total = (x + y"]), False, None, False),
            ("synerr_return_in_class", *_patch_replace(ln_cls_ret, ["    return 1"]), False, None, False),
            ("fallback_mod_const", *_patch_replace(ln_mod_scale, ["MOD_SCALE = 20"]), False, True, True),
            ("fallback_cross_defs", cross_span_patch, False, False, True, True),
        ]

        items_by_file = {rel_file: [(i, ptxt, is_z) for i, (_lbl, ptxt, is_z, *_rest) in enumerate(cases)]}
        orig_full_hash_fn = ephemeral_engine._hash_and_check_mutated_bytes
        batch_res = ephemeral_engine._prevalidate_mutants_in_memory_parallel(
            items_by_file, {rel_file: (orig_bytes, before_norm)}
        )
        self.assertEqual(len(batch_res), len(cases))

        for i, (label, ptxt, is_z, expect_fast, expect_changed, expect_syn_ok) in enumerate(cases):
            mut_bytes, mem_zero = ephemeral_engine._apply_unified_patch_in_memory(orig_bytes, ptxt)
            self.assertIsNotNone(mut_bytes, msg=f"{label}: patch failed to apply")
            exp_norm, exp_syn_ok, exp_syn_err = orig_full_hash_fn(mut_bytes, rel_file)
            exp_tuple = (True, bool(is_z and mem_zero), exp_norm != before_norm, exp_syn_ok, exp_syn_err)

            self.assertEqual(batch_res[i], exp_tuple, msg=f"{label}: batch mismatch")
            mem_ok, _use_z, norm_changed, syn_ok, syn_err = batch_res[i]
            self.assertTrue(mem_ok, msg=label)
            self.assertEqual(syn_ok, expect_syn_ok, msg=f"{label}: syn_err={syn_err!r}")
            if expect_changed is not None:
                self.assertEqual(norm_changed, expect_changed, msg=label)
            if not expect_syn_ok:
                self.assertIn("COMPILE_ERROR", syn_err, msg=label)

            calls = 0

            def _spy(raw_bytes: bytes, rf: str) -> tuple[str, bool, str]:
                nonlocal calls
                calls += 1
                return orig_full_hash_fn(raw_bytes, rf)

            ephemeral_engine._hash_and_check_mutated_bytes = _spy
            try:
                got = ephemeral_engine._prevalidate_mutant_chunk_worker(
                    (rel_file, orig_bytes, before_norm, [(i, ptxt, is_z)])
                )[0]
            finally:
                ephemeral_engine._hash_and_check_mutated_bytes = orig_full_hash_fn

            self.assertEqual(got, (i, *exp_tuple), msg=f"{label}: worker mismatch")
            self.assertEqual(
                calls,
                0 if expect_fast else 1,
                msg=f"{label}: expected {'fast path' if expect_fast else 'full fallback'}, calls={calls}",
            )

    def test_reopen_split_vs_batched_receipts_and_same_batch_downstream_freeze(self) -> None:
        with tempfile.TemporaryDirectory(prefix="osmp-test-reopen-") as td:
            tmp = Path(td)
            with _temp_env({"OSMP_EPHEMERAL_ROOT": str(tmp / "eph")}):
                repo = tmp / "repo"
                env = _init_repo(repo)
                (repo / "src" / "a").mkdir(parents=True)
                (repo / "src" / "b").mkdir(parents=True)
                for rel, body in (
                    ("src/a/f2.py", "def f2(): return 2\n"),
                    ("src/a/f3.py", "def f3(): return 3\n"),
                    ("src/b/util.py", "def f4(): return 4\n"),
                ):
                    (repo / rel).write_text(body, encoding="utf-8")
                base_commit = _commit_all(repo, "base", env)

                change = "reopen-split-v5"
                cdir = repo / "openspec" / "changes" / change
                cdir.mkdir(parents=True)
                plan = _make_plan(change)
                plan["concurrency"] = {"min_batch_weight": 1.0, "min_parallel_floor": 3}
                plan["domains"] = [
                    {
                        "id": "01-a",
                        "milestone": "M1",
                        "responsibility": "Domain A",
                        "depends_on": [],
                        "interface": "mod_a.api",
                        "forbidden": "no outside write",
                        "capability": "cap-a",
                        "leaves": [
                            {
                                "id": "01.2",
                                "goal": "Update f2",
                                "symptom_ids": ["S1"],
                                "depends_on": [],
                                "touches": ["src/a/f2.py"],
                                "weight": 0.5,
                                "atomic_reason": "",
                                "verify": "harness/wo_verify",
                                "anchors": {"pos": [], "neg": [], "consumer": ""},
                            },
                            {
                                "id": "01.3",
                                "goal": "Update f3",
                                "symptom_ids": ["S1"],
                                "depends_on": [],
                                "touches": ["src/a/f3.py"],
                                "weight": 0.5,
                                "atomic_reason": "",
                                "verify": "harness/wo_verify",
                                "anchors": {"pos": [], "neg": [], "consumer": ""},
                            },
                        ],
                    },
                    {
                        "id": "02-b",
                        "milestone": "M2",
                        "responsibility": "Domain B",
                        "depends_on": [],
                        "interface": "mod_b.helper_api",
                        "forbidden": "no outside write",
                        "capability": "cap-b",
                        "leaves": [
                            {
                                "id": "02.1",
                                "goal": "Update f4",
                                "symptom_ids": ["S1"],
                                "depends_on": ["01-a#01.2"],
                                "touches": ["src/b/util.py"],
                                "weight": 1.0,
                                "atomic_reason": "",
                                "verify": "harness/wo_verify",
                                "anchors": {"pos": [], "neg": [], "consumer": ""},
                            }
                        ],
                    },
                ]
                plan["adrs"][0]["leaves"] = ["01-a#01.2", "01-a#01.3", "02-b#02.1"]
                plan["architecture"]["modules"][0]["leaves"] = ["01-a#01.2", "01-a#01.3"]
                plan["architecture"]["modules"][0]["ports"][0]["leaves"] = ["01-a#01.2"]
                plan["architecture"]["state_ownership"][0]["leaves"] = ["01-a#01.2"]
                plan["core_logic"]["state_machines"][0]["transitions"][0]["leaves"] = ["01-a#01.2"]
                plan["contracts"][0]["leaf"] = "01-a#01.2"
                (cdir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

                static_wos = [w["wo_id"] for w in logical_view.compute_work_orders(plan, proven_set=set())]
                self.assertIn("WO-01-a_01_2-01-a_01_3", static_wos)

                osmp_dir = cdir / ".osmp"
                osmp_dir.mkdir(parents=True, exist_ok=True)
                (osmp_dir / "plan.lock.json").write_text(
                    json.dumps(
                        {
                            "semantic_sha256": plan_ir.semantic_hash(plan),
                            "architectural_sha256": plan_ir.architectural_hash(plan),
                            "ack_digest": plan_ir.review_ack_digest(plan),
                            "base_commit": base_commit,
                            "signed_at": "2026-12-30T00:00:00Z",
                        },
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )

                proven_dir = osmp_dir / "proven"
                proven_dir.mkdir(parents=True, exist_ok=True)
                h2 = ephemeral_engine._file_hash_or_absent(repo / "src/a/f2.py")
                h3 = ephemeral_engine._file_hash_or_absent(repo / "src/a/f3.py")
                h4 = ephemeral_engine._file_hash_or_absent(repo / "src/b/util.py")

                def _write_receipt(wid: str, leaves: list[str], touches: list[str], hashes: dict[str, str]) -> None:
                    (proven_dir / f"{wid}.json").write_text(
                        json.dumps(
                            {
                                "schema_version": 3,
                                "wo_id": wid,
                                "leaves": leaves,
                                "touches": touches,
                                "file_hashes": hashes,
                                "verify_sha256": "0" * 64,
                                "verify_elapsed_sec": 0.1,
                                "proven_at": "2026-12-30T00:00:00Z",
                            },
                            indent=2,
                            sort_keys=True,
                        )
                        + "\n",
                        encoding="utf-8",
                    )

                # 1) Static plan batches 01.2+01.3, but disk holds split receipts.
                _write_receipt("WO-01-a_01_2", ["01-a#01.2"], ["src/a/f2.py"], {"src/a/f2.py": h2})
                _write_receipt("WO-01-a_01_3", ["01-a#01.3"], ["src/a/f3.py"], {"src/a/f3.py": h3})
                _write_receipt("WO-02-b_02_1", ["02-b#02.1"], ["src/b/util.py"], {"src/b/util.py": h4})
                rc, lines, out = ephemeral_engine.cmd_reopen(cdir, ["WO-01-a_01_2"], cascade=False, repo_root=repo)
                self.assertEqual(rc, 0, msg=f"{lines}\n{out}")
                self.assertFalse((proven_dir / "WO-01-a_01_2.json").exists())
                self.assertTrue((proven_dir / "WO-01-a_01_3.json").is_file())
                self.assertTrue((proven_dir / "WO-02-b_02_1.json").is_file())
                self.assertIn("REOPENED_ORDERS: WO-01-a_01_2", out)

                # 2) Same-batch reopen of upstream 01.2 + downstream 02.1 freezes 02.1 hashes for upstream done_v3.
                (repo / "src" / "b" / "util.py").write_text("def f4(): return 44\n", encoding="utf-8")
                h4_mod = ephemeral_engine._file_hash_or_absent(repo / "src/b/util.py")
                _write_receipt("WO-01-a_01_2", ["01-a#01.2"], ["src/a/f2.py"], {"src/a/f2.py": h2})
                _write_receipt("WO-02-b_02_1", ["02-b#02.1"], ["src/b/util.py"], {"src/b/util.py": h4_mod})
                rc2, lines2, out2 = ephemeral_engine.cmd_reopen(
                    cdir, ["WO-01-a_01_2", "WO-02-b_02_1"], cascade=False, repo_root=repo
                )
                self.assertEqual(rc2, 0, msg=f"{lines2}\n{out2}")
                self.assertFalse((proven_dir / "WO-01-a_01_2.json").exists())
                self.assertFalse((proven_dir / "WO-02-b_02_1.json").exists())
                self.assertTrue((proven_dir / "WO-01-a_01_3.json").is_file())
                frozen = json.loads((osmp_dir / "reopen_preserved_hashes.json").read_text(encoding="utf-8")).get("files") or {}
                self.assertEqual(frozen.get("src/b/util.py", {}).get("hash"), h4_mod, msg=str(frozen))
                self.assertNotIn("src/a/f2.py", frozen)

                eph_root = ephemeral_engine.ephemeral_root_of(repo, change)
                dirs = ephemeral_engine.ensure_ephemeral_dirs(eph_root)
                ok_wt, err_wt = ephemeral_engine._ensure_worktree_at(repo, dirs["tree_base"], base_commit)
                self.assertTrue(ok_wt, msg=str(err_wt))
                _write_exec(
                    dirs["harness"] / "wo_WO-01-a_01_2_verify",
                    "import pathlib, sys\n"
                    "repo = pathlib.Path(sys.argv[sys.argv.index('--repo') + 1]).resolve()\n"
                    "sys.path.insert(0, str(repo))\n"
                    "from src.a.f2 import f2\n"
                    "assert f2() == 2\n"
                    "print('ok')\n",
                )
                d_rc, d_lines, d_out = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertEqual(d_rc, 0, msg=f"{d_lines}\n{d_out}")
                self.assertNotIn("R17", "\n".join(d_lines))

                # 3) Sequential cross-wave reopen + unproven downstream refreeze recovery & R17 tamper/rogue/never-proven guards
                _write_exec(
                    dirs["harness"] / "wo_WO-02-b_02_1_verify",
                    "import pathlib, sys\n"
                    "repo = pathlib.Path(sys.argv[sys.argv.index('--repo') + 1]).resolve()\n"
                    "sys.path.insert(0, str(repo))\n"
                    "from src.b.util import f4\n"
                    "assert f4() >= 44\n"
                    "print('ok')\n",
                )
                d2_rc, d2_lines, d2_out = ephemeral_engine.done_v3(cdir, "WO-02-b_02_1", repo_root=repo)
                self.assertEqual(d2_rc, 0, msg=f"{d2_lines}\n{d2_out}")
                self.assertFalse((osmp_dir / "reopen_preserved_hashes.json").exists())

                # 3a) Sequential reopen: upstream first, then downstream -> blocked downstream is frozen
                rc_s1, lines_s1, _ = ephemeral_engine.cmd_reopen(cdir, ["WO-01-a_01_2"], cascade=False, repo_root=repo)
                self.assertEqual(rc_s1, 0, msg=str(lines_s1))
                rc_s2, lines_s2, _ = ephemeral_engine.cmd_reopen(cdir, ["WO-02-b_02_1"], cascade=False, repo_root=repo)
                self.assertEqual(rc_s2, 0, msg=str(lines_s2))
                frozen_s = json.loads((osmp_dir / "reopen_preserved_hashes.json").read_text(encoding="utf-8")).get("files") or {}
                self.assertEqual(frozen_s.get("src/b/util.py", {}).get("hash"), h4_mod, msg=str(frozen_s))
                d_s_rc, d_s_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertEqual(d_s_rc, 0, msg=str(d_s_lines))

                # 3b) Unproven downstream recovery after prior non-cascade bulk reopen + concurrent edit on downstream
                (proven_dir / "WO-01-a_01_2.json").unlink()
                (osmp_dir / "reopen_preserved_hashes.json").unlink(missing_ok=True)
                (repo / "src" / "b" / "util.py").write_text("def f4(): return 55\n", encoding="utf-8")
                h4_v2 = ephemeral_engine._file_hash_or_absent(repo / "src/b/util.py")
                blk_rc, blk_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertNotEqual(blk_rc, 0)
                self.assertTrue(any("R17" in ln for ln in blk_lines), msg=str(blk_lines))

                rc_rf, lines_rf, out_rf = ephemeral_engine.cmd_reopen(cdir, ["WO-01-a_01_2"], cascade=True, repo_root=repo)
                self.assertEqual(rc_rf, 0, msg=f"{lines_rf}\n{out_rf}")
                self.assertIn("REFROZEN_UNPROVEN_ORDERS: WO-02-b_02_1", out_rf)
                frozen_rf = json.loads((osmp_dir / "reopen_preserved_hashes.json").read_text(encoding="utf-8")).get("files") or {}
                self.assertEqual(frozen_rf.get("src/b/util.py", {}).get("hash"), h4_v2, msg=str(frozen_rf))

                # Post-freeze tamper and unplanned rogue file are still blocked by R17
                (repo / "src" / "b" / "util.py").write_text("def f4(): return 66\n", encoding="utf-8")
                t_rc, t_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertNotEqual(t_rc, 0)
                self.assertTrue(any("R17" in ln for ln in t_lines), msg=str(t_lines))
                (repo / "src" / "b" / "util.py").write_text("def f4(): return 55\n", encoding="utf-8")

                rogue = repo / "src" / "rogue.py"
                rogue.write_text("x = 1\n", encoding="utf-8")
                ephemeral_engine.cmd_reopen(cdir, ["WO-01-a_01_2"], cascade=True, repo_root=repo)
                frozen_rog = json.loads((osmp_dir / "reopen_preserved_hashes.json").read_text(encoding="utf-8")).get("files") or {}
                self.assertNotIn("src/rogue.py", frozen_rog)
                rog_rc, rog_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertNotEqual(rog_rc, 0)
                self.assertTrue(any("R17" in ln for ln in rog_lines), msg=str(rog_lines))
                rogue.unlink()

                up_rc, up_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertEqual(up_rc, 0, msg=str(up_lines))
                dn_rc, dn_lines, _ = ephemeral_engine.done_v3(cdir, "WO-02-b_02_1", repo_root=repo)
                self.assertEqual(dn_rc, 0, msg=str(dn_lines))
                self.assertFalse((osmp_dir / "reopen_preserved_hashes.json").exists())

                # 3c) Never-proven downstream (no done attempt) must NOT be auto-frozen by cascade
                (proven_dir / "WO-01-a_01_2.json").unlink()
                (proven_dir / "WO-02-b_02_1.json").unlink()
                (osmp_dir / "attempts.jsonl").unlink(missing_ok=True)
                rc_np, lines_np, out_np = ephemeral_engine.cmd_reopen(cdir, ["WO-01-a_01_2"], cascade=True, repo_root=repo)
                self.assertEqual(rc_np, 0, msg=f"{lines_np}\n{out_np}")
                self.assertNotIn("REFROZEN_UNPROVEN_ORDERS", out_np)
                self.assertFalse((osmp_dir / "reopen_preserved_hashes.json").exists())
                np_rc, np_lines, _ = ephemeral_engine.done_v3(cdir, "WO-01-a_01_2", repo_root=repo)
                self.assertNotEqual(np_rc, 0)
                self.assertTrue(any("R17" in ln for ln in np_lines), msg=str(np_lines))

    def test_py_tree_cache_single_parse_and_coverage_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="osmp-test-pycache-") as td:
            repo = Path(td) / "repo"
            env = _init_repo(repo)
            rel_file = "src/calc.py"
            fpath = repo / rel_file
            fpath.parent.mkdir(parents=True)
            base_text = (
                "def alpha(x: int) -> int:\n"
                "    if x > 0:\n"
                "        return x + 1\n"
                "    return 0\n"
                "\n"
                "def middle(x: int) -> int:\n"
                "    return x\n"
                "\n"
                "def beta(y: int) -> int:\n"
                "    if y < 0:\n"
                "        return -y\n"
                "    return y + 2\n"
            )
            fpath.write_text(base_text, encoding="utf-8")
            base_commit = _commit_all(repo, "base", env)

            cur_text = (
                "def alpha(x: int) -> int:\n"
                "    if x > 0:\n"
                "        return x + 10\n"
                "    elif x == 0:\n"
                "        return 1\n"
                "    return -1\n"
                "\n"
                "def middle(x: int) -> int:\n"
                "    # comment-only hunk\n"
                "    return x\n"
                "\n"
                "def beta(y: int) -> int:\n"
                "    if y < 0:\n"
                "        return -y * 2\n"
                "    return y + 2\n"
            )
            self.assertNotEqual(base_text, cur_text)
            fpath.write_text(cur_text, encoding="utf-8")

            orig_parse = ast.parse

            def _run_pipeline(cache: dict[str, ast.AST | None] | None):
                cur_parses = 0

                def _spy_parse(source, *args, **kwargs):
                    nonlocal cur_parses
                    if isinstance(source, str) and source == cur_text:
                        cur_parses += 1
                    return orig_parse(source, *args, **kwargs)

                with mock.patch.object(ephemeral_engine.ast, "parse", side_effect=_spy_parse):
                    hunks, new_files = ephemeral_engine._parse_unified0_diff(
                        repo, base_commit, py_tree_cache=cache
                    )
                    spans = ephemeral_engine._annotate_diff_hunks_mutability(
                        repo, hunks, base_commit=base_commit, new_files=new_files, py_tree_cache=cache
                    )
                    subst = [h for hs in hunks.values() for h in hs if h.get("substantive")]
                    branches = ephemeral_engine._extract_production_diff_branches(
                        repo, subst, spans, py_tree_cache=cache
                    )
                return cur_parses, hunks, new_files, spans, branches

            py_cache: dict[str, ast.AST | None] = {}
            cached_parses, hunks_c, new_c, spans_c, branches_c = _run_pipeline(py_cache)
            uncached_parses, hunks_u, new_u, spans_u, branches_u = _run_pipeline(None)

            self.assertEqual(cached_parses, 1)
            self.assertGreaterEqual(uncached_parses, 3)
            self.assertIn(rel_file, py_cache)
            self.assertGreaterEqual(len(hunks_c[rel_file]), 3)
            self.assertGreaterEqual(len(branches_c), 2)

            self.assertEqual(hunks_c, hunks_u)
            self.assertEqual(new_c, new_u)
            self.assertEqual(spans_c, spans_u)
            mut_c = [
                (h["file"], h["cand_start"], h["cand_end"])
                for hs in hunks_c.values()
                for h in hs
                if h.get("mutatable")
            ]
            mut_u = [
                (h["file"], h["cand_start"], h["cand_end"])
                for hs in hunks_u.values()
                for h in hs
                if h.get("mutatable")
            ]
            self.assertEqual(mut_c, mut_u)
            self.assertEqual(branches_c, branches_u)

    def test_prevalidate_cross_function_and_module_diff_parity(self) -> None:
        rel_file = "src/cross_mod.py"
        parts = [
            '"""Cross-function diff parity module."""',
            "MOD_FLAG = 1",
            "",
            "def fn_alpha(x: int) -> int:",
            "    return x + MOD_FLAG",
            "",
            "def fn_beta(y: int) -> int:",
            "    return y * 2",
            "",
        ]
        pad_idx = 0
        while len("\n".join(parts).encode("utf-8")) < 20480:
            parts.extend(
                [
                    f"def _pad_{pad_idx}(v: int) -> int:",
                    f"    return v + {pad_idx}",
                    "",
                ]
            )
            pad_idx += 1

        orig_text = "\n".join(parts) + "\n"
        orig_bytes = orig_text.encode("utf-8")
        self.assertGreaterEqual(len(orig_bytes), 16384)
        orig_lines = orig_text.splitlines()
        before_norm = ephemeral_engine._normalized_code_sha256(orig_bytes, rel_file)
        cache_key = (rel_file, before_norm, ephemeral_engine._sha256_bytes(orig_bytes))

        def _find(needle: str) -> int:
            for idx, ln in enumerate(orig_lines, 1):
                if ln == needle:
                    return idx
            raise AssertionError(f"needle not found: {needle!r}")

        ln_flag = _find("MOD_FLAG = 1")
        ln_alpha = _find("    return x + MOD_FLAG")
        ln_beta = _find("    return y * 2")

        def _single_span_patch(lo: int, hi: int, repl: dict[int, str]) -> str:
            body = []
            for ln in range(lo, hi + 1):
                orig_ln = orig_lines[ln - 1]
                if ln in repl:
                    body.append("-" + orig_ln)
                    body.append("+" + repl[ln])
                else:
                    body.append(" " + orig_ln)
            return (
                f"--- a/{rel_file}\n+++ b/{rel_file}\n"
                f"@@ -{lo},{hi - lo + 1} +{lo},{hi - lo + 1} @@\n"
                + "\n".join(body)
                + "\n"
            )

        two_hunk_patch = (
            f"--- a/{rel_file}\n+++ b/{rel_file}\n"
            f"@@ -{ln_alpha},1 +{ln_alpha},1 @@\n"
            f"-{orig_lines[ln_alpha - 1]}\n"
            f"+    return x - MOD_FLAG\n"
            f"@@ -{ln_beta},1 +{ln_beta},1 @@\n"
            f"-{orig_lines[ln_beta - 1]}\n"
            f"+    return y * 3\n"
        )

        cases = [
            (
                "cross_two_funcs",
                _single_span_patch(
                    ln_alpha,
                    ln_beta,
                    {ln_alpha: "    return x + MOD_FLAG + 1", ln_beta: "    return y * 4"},
                ),
                True,
                True,
            ),
            ("cross_two_hunks", two_hunk_patch, True, True),
            (
                "cross_mod_and_func",
                _single_span_patch(
                    ln_flag,
                    ln_alpha,
                    {ln_flag: "MOD_FLAG = 5", ln_alpha: "    return x * MOD_FLAG"},
                ),
                True,
                True,
            ),
            (
                "cross_pseudo_comments",
                _single_span_patch(
                    ln_alpha,
                    ln_beta,
                    {
                        ln_alpha: orig_lines[ln_alpha - 1] + "  # note a",
                        ln_beta: orig_lines[ln_beta - 1] + "  # note b",
                    },
                ),
                False,
                True,
            ),
            (
                "cross_synerr",
                _single_span_patch(
                    ln_alpha,
                    ln_beta,
                    {ln_alpha: "    return x + 2", ln_beta: "    return (y * 2"},
                ),
                None,
                False,
            ),
        ]

        orig_full_hash = ephemeral_engine._hash_and_check_mutated_bytes
        saved_entry = ephemeral_engine._PREVALIDATE_ORIG_AST_CACHE.pop(cache_key, None)
        try:
            for label, patch_text, exp_changed, exp_syn_ok in cases:
                mut_bytes, _ = ephemeral_engine._apply_unified_patch_in_memory(orig_bytes, patch_text)
                self.assertIsNotNone(mut_bytes, msg=f"{label}: patch failed to apply")
                exp_norm, ref_syn_ok, ref_syn_err = orig_full_hash(mut_bytes, rel_file)
                ref_changed = exp_norm != before_norm
                self.assertEqual(ref_syn_ok, exp_syn_ok, msg=f"{label}: {ref_syn_err!r}")
                if exp_changed is not None:
                    self.assertEqual(ref_changed, exp_changed, msg=label)

                # Cold cache run followed by warm cache run must both match cold full-file validation.
                ephemeral_engine._PREVALIDATE_ORIG_AST_CACHE.pop(cache_key, None)
                for phase in ("cold", "warm"):
                    calls = 0

                    def _spy(raw_bytes: bytes, rf: str) -> tuple[str, bool, str]:
                        nonlocal calls
                        calls += 1
                        return orig_full_hash(raw_bytes, rf)

                    with mock.patch.object(ephemeral_engine, "_hash_and_check_mutated_bytes", side_effect=_spy):
                        got = ephemeral_engine._prevalidate_mutant_chunk_worker(
                            (rel_file, orig_bytes, before_norm, [(0, patch_text, False)])
                        )[0]
                    _idx, applied, _use_z, changed, syn_ok, syn_err = got
                    self.assertEqual(
                        (applied, changed, syn_ok, syn_err),
                        (True, ref_changed, ref_syn_ok, ref_syn_err),
                        msg=f"{label}/{phase}: mismatch",
                    )
                    self.assertEqual(calls, 1, msg=f"{label}/{phase}: expected full-file fallback")
        finally:
            if saved_entry is not None:
                ephemeral_engine._PREVALIDATE_ORIG_AST_CACHE[cache_key] = saved_entry
            else:
                ephemeral_engine._PREVALIDATE_ORIG_AST_CACHE.pop(cache_key, None)

    def test_bytecode_cache_isolation_for_sandbox_and_worker_slots(self) -> None:
        with tempfile.TemporaryDirectory(prefix="osmp-test-pycache-") as td:
            tmp = Path(td)
            repo = tmp / "repo"
            wt = tmp / "worktree"
            eph = tmp / "eph"
            repo.mkdir()
            wt.mkdir()
            eph.mkdir()

            sb_env = ephemeral_engine.sandbox_env(eph)
            slot0 = ephemeral_engine._init_worker_build_slot(eph, 0)
            slot1 = ephemeral_engine._init_worker_build_slot(eph, 1)
            env0 = ephemeral_engine._build_worker_mutant_env(slot0, 0, 2)
            env1 = ephemeral_engine._build_worker_mutant_env(slot1, 1, 2)

            for name, env_map in (("sandbox", sb_env), ("slot0", env0), ("slot1", env1)):
                self.assertEqual(env_map.get("PYTHONDONTWRITEBYTECODE"), "1", msg=name)
                self.assertTrue(env_map.get("PYTHONPYCACHEPREFIX"), msg=name)

            p_sb = Path(sb_env["PYTHONPYCACHEPREFIX"]).resolve()
            p0 = Path(env0["PYTHONPYCACHEPREFIX"]).resolve()
            p1 = Path(env1["PYTHONPYCACHEPREFIX"]).resolve()
            self.assertEqual(len({p_sb, p0, p1}), 3, msg=f"pycache dirs collided: {p_sb}, {p0}, {p1}")
            eph_res = eph.resolve()
            repo_res = repo.resolve()
            wt_res = wt.resolve()
            for p in (p_sb, p0, p1):
                self.assertTrue(p.is_relative_to(eph_res), msg=str(p))
                self.assertFalse(p.is_relative_to(repo_res), msg=str(p))
                self.assertFalse(p.is_relative_to(wt_res), msg=str(p))

    def test_live_scheduler_mixed_samples_refill_sustained_pressure_and_recovery(self) -> None:
        # 1. Mixed fast (0.2s) and slow (40s) samples under healthy resources must not collapse.
        healthy = {"cpu_count": 8, "load_ratio": 0.30, "vm_pressure_level": 1, "mem_used_ratio": 0.40}
        ctrl_mix = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=32,
            resource_sampler=lambda: dict(healthy),
            now=0.0,
        )
        self.assertEqual(ctrl_mix.current_workers, 2)
        t_now = 0.0
        _, r1 = ctrl_mix.record_completion(0.2, remaining=30, now=t_now + 0.2)
        t_now += 0.2
        self.assertIsNone(r1)
        w_up, r2 = ctrl_mix.record_completion(0.2, remaining=28, now=t_now + 0.2)
        t_now += 0.2
        self.assertEqual((w_up, r2), (4, "headroom_available"))

        reasons_mix: list[str | None] = []
        for core_sec in (0.2, 40.0, 0.2, 40.0):
            t_now += core_sec
            nw, rsn = ctrl_mix.record_completion(core_sec, remaining=20, now=t_now)
            reasons_mix.append(rsn)
            self.assertEqual(nw, 4, msg=f"unexpected collapse on core_sec={core_sec}: rsn={rsn}")
        self.assertNotIn("throughput_regression", reasons_mix)
        self.assertEqual(ctrl_mix.thrash_backoff_events, 0)

        # 2. When current_workers == 1 and NO task completes, sample_live requires 3 consecutive healthy ticks
        # before refilling and enforces the 20s cooldown afterward.
        ctrl_refill = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(healthy),
            now=100.0,
        )
        ctrl_refill.current_workers = 1
        self.assertEqual(ctrl_refill.sample_live(in_flight=1, remaining=20, now=101.0), (1, None))
        self.assertEqual(ctrl_refill.sample_live(in_flight=1, remaining=20, now=102.5), (1, None))
        self.assertEqual(ctrl_refill.sample_live(in_flight=1, remaining=20, now=104.5), (1, None))
        w_refill, r_refill = ctrl_refill.sample_live(in_flight=1, remaining=20, now=106.5)
        self.assertEqual((w_refill, r_refill), (2, "live_headroom_refill"))
        self.assertEqual(ctrl_refill.live_sample_events, 1)
        self.assertEqual(ctrl_refill.scale_up_events, 1)
        # Follow-up refill inside the 20s cooldown window must be throttled even after 3 healthy ticks.
        self.assertEqual(ctrl_refill.sample_live(in_flight=2, remaining=19, now=110.5), (2, None))
        self.assertEqual(ctrl_refill.sample_live(in_flight=2, remaining=19, now=114.5), (2, None))
        self.assertEqual(ctrl_refill.sample_live(in_flight=2, remaining=19, now=124.5), (2, None))
        self.assertEqual(
            ctrl_refill.sample_live(in_flight=2, remaining=19, now=126.5),
            (3, "live_headroom_refill"),
        )

        # 3. Legacy load_ratio fallback (has_instant_cpu=False): sustained pressure (load_ratio=0.92)
        # steps down gently by -1 (4->3->2->1) across 20s settling cooldowns and arms 60s soft_ceiling.
        state = {"cpu_count": 8, "load_ratio": 0.20, "vm_pressure_level": 1, "mem_used_ratio": 0.20}
        ctrl_live = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(state),
            now=100.0,
        )
        self.assertEqual(ctrl_live.current_workers, 4)
        state["load_ratio"] = 0.92
        state["mem_used_ratio"] = 0.40
        self.assertEqual(ctrl_live.sample_live(in_flight=4, remaining=20, now=103.0), (4, None))
        self.assertEqual(
            ctrl_live.sample_live(in_flight=4, remaining=20, now=106.0),
            (3, "live_sustained_pressure"),
        )
        self.assertEqual(ctrl_live.soft_ceiling, 3)
        self.assertEqual(ctrl_live.sample_live(in_flight=3, remaining=20, now=109.0), (3, None))
        # Consecutive pressure ticks inside the 20s cooldown window must hold steady.
        self.assertEqual(ctrl_live.sample_live(in_flight=3, remaining=20, now=112.0), (3, None))
        self.assertEqual(ctrl_live.sample_live(in_flight=3, remaining=20, now=125.0), (3, None))
        self.assertEqual(
            ctrl_live.sample_live(in_flight=3, remaining=20, now=127.0),
            (2, "live_sustained_pressure"),
        )
        self.assertEqual(ctrl_live.soft_ceiling, 2)
        self.assertEqual(ctrl_live.sample_live(in_flight=2, remaining=20, now=130.0), (2, None))
        self.assertEqual(
            ctrl_live.sample_live(in_flight=2, remaining=20, now=148.0),
            (1, "live_sustained_pressure"),
        )
        self.assertEqual(ctrl_live.soft_ceiling, 1)
        self.assertAlmostEqual(ctrl_live.soft_ceiling_until_ts, 208.0, places=4)

        # 4. Once pressure lifts, soft_ceiling holds during its 60s backoff window, probes +1 once elapsed,
        # and clears after a full healthy probe window.
        state["load_ratio"] = 0.35
        state["mem_used_ratio"] = 0.40
        self.assertEqual(ctrl_live.sample_live(in_flight=1, remaining=20, now=151.0), (1, None))
        self.assertEqual(ctrl_live.sample_live(in_flight=1, remaining=20, now=154.0), (1, None))
        self.assertEqual(ctrl_live.sample_live(in_flight=1, remaining=20, now=175.0), (1, None))
        self.assertEqual(ctrl_live.sample_live(in_flight=1, remaining=20, now=200.0), (1, None))
        self.assertEqual(
            ctrl_live.sample_live(in_flight=1, remaining=20, now=210.0),
            (2, "live_headroom_refill"),
        )
        self.assertEqual(ctrl_live.sample_live(in_flight=2, remaining=18, now=215.0), (2, None))
        self.assertEqual(ctrl_live.sample_live(in_flight=2, remaining=18, now=220.0), (2, None))
        self.assertEqual(
            ctrl_live.sample_live(in_flight=2, remaining=18, now=270.0),
            (3, "live_headroom_refill"),
        )
        self.assertIsNone(ctrl_live.soft_ceiling)
        self.assertEqual(ctrl_live.sample_live(in_flight=3, remaining=16, now=275.0), (3, None))
        self.assertEqual(ctrl_live.sample_live(in_flight=3, remaining=16, now=280.0), (3, None))
        self.assertEqual(
            ctrl_live.sample_live(in_flight=3, remaining=16, now=292.0),
            (4, "live_headroom_refill"),
        )

        # 5. Anti-oscillation invariants (fast, deterministic, in-memory).
        # 5a. _sample_host_resources exposes valid cpu_util on consecutive samples; extractor prefers it over load_ratio.
        with (
            mock.patch.object(ephemeral_engine, "_LAST_CPU_TICKS", None),
            mock.patch.object(ephemeral_engine, "_LAST_CPU_TICKS_TS", None),
            mock.patch.object(ephemeral_engine, "_LAST_CPU_UTIL", None),
            mock.patch.object(
                ephemeral_engine,
                "_read_host_cpu_ticks",
                side_effect=[(100, 50, 850, 0), (160, 70, 970, 0)],
            ),
            mock.patch.object(ephemeral_engine.time, "monotonic", side_effect=[10.0, 11.0]),
            mock.patch.object(
                ephemeral_engine.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, "", ""),
            ),
        ):
            s1 = ephemeral_engine._sample_host_resources()
            s2 = ephemeral_engine._sample_host_resources()
        self.assertIn("cpu_util", s1)
        self.assertIsNone(s1["cpu_util"])
        self.assertIsInstance(s2["cpu_util"], float)
        self.assertGreaterEqual(s2["cpu_util"], 0.0)
        self.assertLessEqual(s2["cpu_util"], 1.0)
        self.assertAlmostEqual(s2["cpu_util"], 0.4, places=4)
        self.assertEqual(
            ephemeral_engine._extract_cpu_pressure_ratio({"cpu_util": 0.42, "load_ratio": 0.95}, 8),
            (0.42, True),
        )
        self.assertEqual(
            ephemeral_engine._extract_cpu_pressure_ratio({"cpu_util": None, "load_ratio": 0.91}, 8),
            (0.91, False),
        )
        self.assertEqual(
            ephemeral_engine._extract_cpu_pressure_ratio({"load_ratio": 0.77}, 8),
            (0.77, False),
        )
        self.assertEqual(
            ephemeral_engine._extract_cpu_pressure_ratio({"cpu_util": True, "load_ratio": 0.63}, 8),
            (0.63, False),
        )
        self.assertEqual(
            ephemeral_engine._extract_cpu_pressure_ratio({"cpu_util": float("nan"), "load_ratio": 0.54}, 8),
            (0.54, False),
        )

        # 5b. Productive high utilization (0.86, load_ratio=0.88, vm_pressure=2, mem_avail_ratio=0.46)
        # holds rock-solid at 8 in both sample_live and record_completion (no 80% cliff or false regression).
        prod_sample = {
            "cpu_count": 12,
            "cpu_util": 0.86,
            "load_ratio": 0.88,
            "vm_pressure_level": 2,
            "mem_avail_ratio": 0.46,
        }
        ctrl_prod = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(prod_sample),
            now=100.0,
        )
        ctrl_prod.current_workers = 8
        for t_tick in (103.0, 106.0, 125.0, 145.0):
            self.assertEqual(ctrl_prod.sample_live(in_flight=8, remaining=20, now=t_tick), (8, None))
        self.assertEqual((ctrl_prod.scale_up_events, ctrl_prod.scale_down_events), (0, 0))
        self.assertEqual((ctrl_prod.sustained_pressure_ticks, ctrl_prod.healthy_live_ticks), (0, 0))

        ctrl_prod.last_action = "up"
        ctrl_prod.prev_window_workers = 7
        ctrl_prod.prev_window_tput = 10.0
        ctrl_prod.prev_window_mean_core = 0.5
        ctrl_prod.window_wall_start = 145.0
        t_rc = 145.0
        for _ in range(8):
            t_rc += 4.0
            self.assertEqual(ctrl_prod.record_completion(4.0, remaining=20, now=t_rc), (8, None))
        self.assertEqual(
            (ctrl_prod.scale_up_events, ctrl_prod.scale_down_events, ctrl_prod.thrash_backoff_events),
            (0, 0, 0),
        )

        # Deadband lower boundary (0.82) neither scales up nor down.
        dead_sample = {
            "cpu_count": 8,
            "cpu_util": 0.82,
            "load_ratio": 0.95,
            "vm_pressure_level": 2,
            "mem_avail_ratio": 0.47,
        }
        for init_w in (2, 4):
            ctrl_dead = ephemeral_engine._AdaptiveWorkerController(
                mutant_count=24,
                resource_sampler=lambda ds=dead_sample: dict(ds),
                now=100.0,
            )
            ctrl_dead.current_workers = init_w
            for t_tick in (103.0, 106.0, 125.0):
                self.assertEqual(ctrl_dead.sample_live(in_flight=init_w, remaining=20, now=t_tick), (init_w, None))
            self.assertEqual((ctrl_dead.scale_up_events, ctrl_dead.scale_down_events), (0, 0))
            self.assertEqual((ctrl_dead.sustained_pressure_ticks, ctrl_dead.healthy_live_ticks), (0, 0))

        # EMA smoothing absorbs a single 2s spike or dip without premature oscillation.
        spike_state = dict(prod_sample)
        ctrl_ema_spike = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(spike_state),
            now=100.0,
        )
        ctrl_ema_spike.current_workers = 8
        self.assertEqual(ctrl_ema_spike.sample_live(in_flight=8, remaining=20, now=103.0), (8, None))
        spike_state["cpu_util"] = 0.99
        spike_state["load_ratio"] = 1.25
        self.assertEqual(ctrl_ema_spike.sample_live(in_flight=8, remaining=20, now=105.0), (8, None))
        self.assertEqual(ctrl_ema_spike.sustained_pressure_ticks, 0)
        spike_state["cpu_util"] = 0.86
        spike_state["load_ratio"] = 0.88
        self.assertEqual(ctrl_ema_spike.sample_live(in_flight=8, remaining=20, now=107.0), (8, None))
        self.assertEqual(ctrl_ema_spike.sample_live(in_flight=8, remaining=20, now=128.0), (8, None))
        self.assertEqual((ctrl_ema_spike.scale_up_events, ctrl_ema_spike.scale_down_events), (0, 0))

        dip_state = dict(prod_sample)
        ctrl_ema_dip = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(dip_state),
            now=100.0,
        )
        ctrl_ema_dip.current_workers = 8
        self.assertEqual(ctrl_ema_dip.sample_live(in_flight=8, remaining=20, now=103.0), (8, None))
        dip_state["cpu_util"] = 0.70
        dip_state["load_ratio"] = 0.70
        self.assertEqual(ctrl_ema_dip.sample_live(in_flight=8, remaining=20, now=105.0), (8, None))
        dip_state["cpu_util"] = 0.86
        dip_state["load_ratio"] = 0.88
        self.assertEqual(ctrl_ema_dip.sample_live(in_flight=8, remaining=20, now=107.0), (8, None))
        self.assertEqual(ctrl_ema_dip.healthy_live_ticks, 0)
        self.assertEqual((ctrl_ema_dip.scale_up_events, ctrl_ema_dip.scale_down_events), (0, 0))

        # 5c. External contention / real CPU saturation (cpu_util=0.95, load_ratio=1.15) yields gently 8->7->6
        # across 20s cooldowns, activates 60s->120s soft_ceiling exponential backoff, and clears after probe window.
        state_eight = {
            "cpu_count": 12,
            "cpu_util": 0.95,
            "load_ratio": 1.15,
            "vm_pressure_level": 2,
            "mem_avail_ratio": 0.46,
        }
        ctrl_eight = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(state_eight),
            now=100.0,
        )
        ctrl_eight.current_workers = 8
        self.assertEqual(ctrl_eight.sample_live(in_flight=8, remaining=20, now=103.0), (8, None))
        self.assertEqual(
            ctrl_eight.sample_live(in_flight=8, remaining=20, now=106.0),
            (7, "live_sustained_pressure"),
        )
        self.assertEqual((ctrl_eight.soft_ceiling, ctrl_eight.soft_ceiling_backoff_sec), (7, 60.0))
        self.assertEqual(ctrl_eight.sample_live(in_flight=7, remaining=20, now=109.0), (7, None))
        self.assertEqual(ctrl_eight.sample_live(in_flight=7, remaining=20, now=125.0), (7, None))
        self.assertEqual(
            ctrl_eight.sample_live(in_flight=7, remaining=20, now=127.0),
            (6, "live_sustained_pressure"),
        )
        self.assertEqual((ctrl_eight.soft_ceiling, ctrl_eight.soft_ceiling_backoff_sec), (6, 60.0))
        self.assertAlmostEqual(ctrl_eight.soft_ceiling_until_ts, 187.0, places=4)

        # Recover briefly once the 60s soft_ceiling expires -> probes 6->7.
        state_eight["cpu_util"] = 0.10
        state_eight["load_ratio"] = 0.10
        for t_ok in (130.0, 133.0, 136.0, 186.0):
            self.assertEqual(ctrl_eight.sample_live(in_flight=6, remaining=20, now=t_ok), (6, None))
        self.assertEqual(
            ctrl_eight.sample_live(in_flight=6, remaining=20, now=188.0),
            (7, "live_headroom_refill"),
        )

        # Re-entering saturation inside the backoff window doubles soft_ceiling_backoff_sec from 60s to 120s.
        state_eight["cpu_util"] = 1.0
        state_eight["load_ratio"] = 1.15
        for t_sat in (190.0, 192.0, 194.0, 196.0, 198.0, 200.0, 202.0, 204.0):
            self.assertEqual(ctrl_eight.sample_live(in_flight=7, remaining=20, now=t_sat), (7, None))
        self.assertEqual(
            ctrl_eight.sample_live(in_flight=7, remaining=20, now=210.0),
            (6, "live_sustained_pressure"),
        )
        self.assertEqual((ctrl_eight.soft_ceiling, ctrl_eight.soft_ceiling_backoff_sec), (6, 120.0))
        self.assertAlmostEqual(ctrl_eight.soft_ceiling_until_ts, 330.0, places=4)

        # Healthy recovery holds at 6 until 120s expires, probes 7, then clears soft_ceiling after 120s healthy probe.
        state_eight["cpu_util"] = 0.10
        state_eight["load_ratio"] = 0.10
        for t_ok in (212.0, 214.0, 216.0, 218.0, 329.0):
            self.assertEqual(ctrl_eight.sample_live(in_flight=6, remaining=20, now=t_ok), (6, None))
        self.assertEqual(
            ctrl_eight.sample_live(in_flight=6, remaining=20, now=331.0),
            (7, "live_headroom_refill"),
        )
        self.assertEqual(ctrl_eight.sample_live(in_flight=7, remaining=20, now=335.0), (7, None))
        self.assertEqual(ctrl_eight.sample_live(in_flight=7, remaining=20, now=339.0), (7, None))
        self.assertEqual(
            ctrl_eight.sample_live(in_flight=7, remaining=20, now=451.0),
            (8, "live_headroom_refill"),
        )
        self.assertIsNone(ctrl_eight.soft_ceiling)
        self.assertEqual(ctrl_eight.soft_ceiling_backoff_sec, 60.0)

        # 5d. Idle headroom (cpu_util=0.45) requires 3 consecutive healthy ticks + 20s cooldown before +1;
        # empty slots (in_flight < current_workers) never blindly ramp.
        headroom_45 = {
            "cpu_count": 12,
            "cpu_util": 0.45,
            "load_ratio": 0.45,
            "vm_pressure_level": 2,
            "mem_avail_ratio": 0.46,
        }
        ctrl_empty = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(headroom_45),
            now=100.0,
        )
        ctrl_empty.current_workers = 4
        for t_tick in (103.0, 106.0, 109.0):
            self.assertEqual(ctrl_empty.sample_live(in_flight=2, remaining=20, now=t_tick), (4, None))
        self.assertEqual(
            ctrl_empty.sample_live(in_flight=4, remaining=20, now=112.0),
            (5, "live_headroom_refill"),
        )

        ctrl_ramp = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(headroom_45),
            now=100.0,
        )
        ctrl_ramp.current_workers = 4
        self.assertEqual(ctrl_ramp.sample_live(in_flight=4, remaining=20, now=103.0), (4, None))
        self.assertEqual(ctrl_ramp.sample_live(in_flight=4, remaining=20, now=106.0), (4, None))
        self.assertEqual(
            ctrl_ramp.sample_live(in_flight=4, remaining=20, now=109.0),
            (5, "live_headroom_refill"),
        )
        for t_cool in (112.0, 115.0, 118.0, 128.0):
            self.assertEqual(ctrl_ramp.sample_live(in_flight=5, remaining=20, now=t_cool), (5, None))
        self.assertEqual(
            ctrl_ramp.sample_live(in_flight=5, remaining=20, now=130.0),
            (6, "live_headroom_refill"),
        )

        # 5e. Shared 20s cooldown prevents sample_live + record_completion stacking in either direction.
        headroom_10 = {"cpu_count": 10, "cpu_util": 0.10, "load_ratio": 0.10, "vm_pressure_level": 1, "mem_avail_ratio": 0.80}
        shared_state = dict(headroom_10)
        ctrl_shared = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(shared_state),
            now=100.0,
        )
        ctrl_shared.current_workers = 3
        self.assertEqual(ctrl_shared.sample_live(in_flight=3, remaining=20, now=103.0), (3, None))
        self.assertEqual(ctrl_shared.sample_live(in_flight=3, remaining=20, now=106.0), (3, None))
        self.assertEqual(
            ctrl_shared.sample_live(in_flight=3, remaining=20, now=109.0),
            (4, "live_headroom_refill"),
        )
        # Inside 20s after sample_live adjustment, record_completion cannot stack a scale-up
        # (elapsed_win=10s >= 5s evaluates a full window on the 2nd completion).
        for _ in range(2):
            self.assertEqual(ctrl_shared.record_completion(0.2, remaining=20, now=110.0), (4, None))
        # Inside 20s after sample_live adjustment, record_completion cannot stack a scale-down even once EMA saturates.
        shared_state["cpu_util"] = 0.99
        shared_state["load_ratio"] = 1.15
        for _ in range(10):
            for _ in range(4):
                self.assertEqual(ctrl_shared.record_completion(0.2, remaining=20, now=112.0), (4, None))
        # Once 20s elapses from t=109.0, elapsed_win=17s >= 5s triggers evaluation on the 2nd completion.
        self.assertEqual(ctrl_shared.record_completion(0.2, remaining=20, now=129.0), (4, None))
        self.assertEqual(
            ctrl_shared.record_completion(0.2, remaining=20, now=129.0),
            (3, "resource_pressure"),
        )
        # Reverse direction: inside 20s after record_completion adjustment, sample_live cannot stack a refill.
        shared_state["cpu_util"] = 0.10
        shared_state["load_ratio"] = 0.10
        for t_cool in (132.0, 135.0, 138.0, 145.0):
            self.assertEqual(ctrl_shared.sample_live(in_flight=3, remaining=20, now=t_cool), (3, None))

        # 5f. Emergency vm_pressure_level == 4 bypasses the 20s cooldown and drops immediately to 1.
        shared_state["vm_pressure_level"] = 4
        self.assertEqual(
            ctrl_shared.sample_live(in_flight=3, remaining=20, now=147.0),
            (1, "live_mem_critical"),
        )

        # Moderate memory pressure (mem_avail_ratio=0.16 / vm_pressure=3) steps down gently by -1;
        # critical memory (mem_avail_ratio=0.08 -> mem_used=0.92 >= 0.90) bypasses cooldown to 1.
        mem_press_state = dict(headroom_45)
        mem_press_state["mem_avail_ratio"] = 0.16
        ctrl_mem = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(mem_press_state),
            now=100.0,
        )
        ctrl_mem.current_workers = 6
        self.assertEqual(ctrl_mem.sample_live(in_flight=6, remaining=20, now=103.0), (6, None))
        self.assertEqual(
            ctrl_mem.sample_live(in_flight=6, remaining=20, now=106.0),
            (5, "live_sustained_pressure"),
        )
        self.assertEqual(ctrl_mem.sample_live(in_flight=5, remaining=20, now=125.0), (5, None))
        self.assertEqual(
            ctrl_mem.sample_live(in_flight=5, remaining=20, now=127.0),
            (4, "live_sustained_pressure"),
        )
        mem_press_state["mem_avail_ratio"] = 0.08
        self.assertEqual(
            ctrl_mem.sample_live(in_flight=4, remaining=20, now=129.0),
            (1, "live_mem_critical"),
        )

        vm3_state = dict(headroom_45)
        vm3_state["vm_pressure_level"] = 3
        vm3_state["mem_avail_ratio"] = 0.50
        ctrl_vm3 = ephemeral_engine._AdaptiveWorkerController(
            mutant_count=24,
            resource_sampler=lambda: dict(vm3_state),
            now=100.0,
        )
        ctrl_vm3.current_workers = 6
        self.assertEqual(ctrl_vm3.sample_live(in_flight=6, remaining=20, now=103.0), (6, None))
        self.assertEqual(
            ctrl_vm3.sample_live(in_flight=6, remaining=20, now=106.0),
            (5, "live_sustained_pressure"),
        )

        # 5g. OS priority isolation: _resolve_synth_nice_prefix idempotently fills up to target nice (default 10),
        # disables cleanly for OSMP_SYNTH_NICE<=0, and run_harness_script(..., low_priority=True) preserves exit codes.
        if os.name == "posix":
            nice_bin = shutil.which("nice") or (
                "/usr/bin/nice" if os.path.isfile("/usr/bin/nice") and os.access("/usr/bin/nice", os.X_OK) else None
            )
            with mock.patch.object(ephemeral_engine.os, "getpriority", return_value=0):
                with _temp_env({"OSMP_SYNTH_NICE": None}):
                    default_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": ""}):
                    blank_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "0"}):
                    zero_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "-1"}):
                    neg_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "invalid"}):
                    bad_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "15"}):
                    p15_prefix = ephemeral_engine._resolve_synth_nice_prefix()
            with mock.patch.object(ephemeral_engine.os, "getpriority", return_value=-2):
                with _temp_env({"OSMP_SYNTH_NICE": "0"}):
                    zero_from_neg_prefix = ephemeral_engine._resolve_synth_nice_prefix()
            with mock.patch.object(ephemeral_engine.os, "getpriority", return_value=10):
                with _temp_env({"OSMP_SYNTH_NICE": None}):
                    nested_def_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "10"}):
                    nested_same_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "8"}):
                    nested_lower_prefix = ephemeral_engine._resolve_synth_nice_prefix()
                with _temp_env({"OSMP_SYNTH_NICE": "15"}):
                    nested_delta_prefix = ephemeral_engine._resolve_synth_nice_prefix()

            if nice_bin:
                self.assertEqual(default_prefix, [nice_bin, "-n", "10"])
                self.assertEqual(blank_prefix, [nice_bin, "-n", "10"])
                self.assertEqual(p15_prefix, [nice_bin, "-n", "15"])
                self.assertEqual(nested_delta_prefix, [nice_bin, "-n", "5"])
            else:
                self.assertEqual(default_prefix, [])
                self.assertEqual(blank_prefix, [])
                self.assertEqual(p15_prefix, [])
                self.assertEqual(nested_delta_prefix, [])
            self.assertEqual(zero_prefix, [])
            self.assertEqual(neg_prefix, [])
            self.assertEqual(bad_prefix, [])
            self.assertEqual(zero_from_neg_prefix, [])
            self.assertEqual(nested_def_prefix, [])
            self.assertEqual(nested_same_prefix, [])
            self.assertEqual(nested_lower_prefix, [])

            with tempfile.TemporaryDirectory() as td:
                td_path = Path(td)
                eph_path = td_path / "eph"
                eph_path.mkdir()
                probe_script = td_path / "probe_nice.py"
                probe_script.write_text(
                    "#!/usr/bin/env python3\n"
                    "import os, sys\n"
                    "print(f'nice={os.getpriority(os.PRIO_PROCESS, 0)} code={sys.argv[1]}')\n"
                    "sys.exit(int(sys.argv[1]))\n",
                    encoding="utf-8",
                )
                probe_script.chmod(probe_script.stat().st_mode | stat.S_IXUSR)
                base_nice = os.getpriority(os.PRIO_PROCESS, 0)
                expected_def_nice = max(base_nice, 10) if nice_bin else base_nice

                with _temp_env({"OSMP_SYNTH_NICE": None}):
                    rc0, out0, err0 = ephemeral_engine.run_harness_script(
                        probe_script, ["0"], td_path, eph_path, timeout=10, low_priority=True
                    )
                    rc7, out7, err7 = ephemeral_engine.run_harness_script(
                        probe_script, ["7"], td_path, eph_path, timeout=10, low_priority=True
                    )
                self.assertEqual(rc0, 0, msg=err0)
                self.assertIn(f"nice={expected_def_nice} code=0", out0)
                self.assertEqual(rc7, 7, msg=err7)
                self.assertIn(f"nice={expected_def_nice} code=7", out7)

                if nice_bin and base_nice < 19:
                    active_target = 10 if base_nice < 10 else min(19, base_nice + 5)
                    with _temp_env({"OSMP_SYNTH_NICE": str(active_target)}):
                        rc_bump, out_bump, err_bump = ephemeral_engine.run_harness_script(
                            probe_script, ["0"], td_path, eph_path, timeout=10, low_priority=True
                        )
                    self.assertEqual(rc_bump, 0, msg=err_bump)
                    self.assertIn(f"nice={active_target} code=0", out_bump)

                with _temp_env({"OSMP_SYNTH_NICE": "0"}):
                    rc7_off, out7_off, err7_off = ephemeral_engine.run_harness_script(
                        probe_script, ["7"], td_path, eph_path, timeout=10, low_priority=True
                    )
                self.assertEqual(rc7_off, 7, msg=err7_off)
                self.assertIn(f"nice={base_nice} code=7", out7_off)


if __name__ == "__main__":
    unittest.main()
