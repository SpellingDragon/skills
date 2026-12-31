#!/usr/bin/env python3
"""无历史双树即焚对抗与结构折叠引擎（⚙ ephemeral_engine）。

纯 Python 3 标准库实现，提供 v3 物理三区隔离沙箱、探针校准、双树签字、
沙箱工单交单围栏、三大防伪校准器（切片完备/双树动态差分/Diff AST 变异击杀）、
Stage-B 反例裁决、定长状态折叠与物理焚毁，以及供 osmp 步进机复用的纯函数状态推导。
"""
from __future__ import annotations

import ast
import concurrent.futures
import copy
import datetime
import difflib
import hashlib
import io
import json
import math
import os
import queue as _queue_mod
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
from collections import deque
from pathlib import Path

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import model_fold  # noqa: E402
import plan_ir  # noqa: E402
from verdict import fail, ok  # noqa: E402

MAX_RETRY = 2
DEFAULT_WO_VERIFY_MAX_SEC = 15.0
DEFAULT_WO_VERIFY_COMPILED_MAX_SEC = 30.0
DEFAULT_CORE_SUITE_MAX_SEC = 120.0
DEFAULT_MIN_MUTATION_KILL_RATE = 0.8
DEFAULT_SYNTH_PILOT_SIZE = 12
DEFAULT_SYNTH_PILOT_THRESHOLD = 24
DEFAULT_MAX_MUTANTS_PER_BRANCH = 2
DEFAULT_SYNTH_DENSITY_CAP_THRESHOLD = 64
DEFAULT_STRATIFIED_MUTANT_CAP = 400
SYNTH_CHECKPOINT_SCHEMA_VERSION = 2
SYNTH_VERDICT_TAXONOMY_VERSION = 2
SYNTH_VERIFY_SCHEDULER_VERSION = 1
_MTIME_LOCK = threading.Lock()
_LAST_MUTANT_MTIME_NS = 0
_VALID_MUTANT_VERDICTS = frozenset({
    "KILLED",
    "SURVIVED",
    "COMPILE_ERROR",
    "APPLY_FAILED",
    "TIMEOUT",
    "EMPTY_OUTPUT",
    "UNRELATED_ERROR",
    "NON_PRODUCTION_TARGET",
})
_SCORABLE_MUTANT_VERDICTS = frozenset({"KILLED", "SURVIVED"})
RESOURCE_UTIL_LIMIT = 0.80
RESOURCE_RESERVE_RATIO = 1.0 - RESOURCE_UTIL_LIMIT
RESOURCE_MEM_CRITICAL_USED = 0.90
RESOURCE_SCALE_UP_MEM_HEADROOM = 0.05
RESOURCE_SCALE_UP_CPU_MAX = 0.65
RESOURCE_LIVE_PRESSURE_CPU_MIN = 0.85
SYNTH_CORE_RESERVE_RATIO = 0.15
SYNTH_CPU_SATURATION_RATIO = 0.92
SYNTH_CPU_SCALE_UP_MAX = 0.82
SYNTH_MEM_PRESSURE_RATIO = 0.82
SYNTH_MEM_SCALE_UP_MAX = 0.78
CPU_UTIL_EMA_ALPHA = 0.30
DEFAULT_HEALTHY_LIVE_TICKS_REQUIRED = 3
DEFAULT_SOFT_CEILING_BACKOFF_SEC = 60.0
MAX_SOFT_CEILING_BACKOFF_SEC = 300.0
DEFAULT_SCALE_UP_COOLDOWN_SEC = 20.0
DEFAULT_SCALE_DOWN_COOLDOWN_SEC = 20.0
_CACHED_MEM_TOTAL_MB: float | None = None
_CPU_TICKS_LOCK = threading.RLock()
_LAST_CPU_TICKS: tuple[int, int, int, int] | None = None
_LAST_CPU_TICKS_TS: float | None = None
_LAST_CPU_UTIL: float | None = None
_DARWIN_LIBC = None

_CODE_EXTS = frozenset({
    ".py", ".go", ".rs", ".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".java", ".rb", ".sh", ".kt", ".swift", ".php", ".cs", ".scala",
})
_TEST_DIR_NAMES = frozenset({"tests", "__tests__"})
_TEST_FILE_SUFFIXES = (
    "_test.py", "_test.go", "_test.rs",
    ".spec.ts", ".test.ts", ".spec.tsx", ".test.tsx",
    ".spec.js", ".test.js", ".spec.jsx", ".test.jsx",
    ".spec.mjs", ".test.mjs",
    "_spec.rb", "_test.rb", "Test.java", "Tests.java",
)
_NOOP_SHELL_CMDS = frozenset({"echo", "printf", "true", ":", "exit"})
_SHELL_CONTROL_TOKENS = frozenset({"if", "then", "elif", "fi", "for", "while", "until", "case", "esac"})
_VALID_DECISIONS = frozenset({"reject", "waive", "fold_as_law"})
_VALID_LAW_KINDS = frozenset({"type_or_visibility", "entry_assertion", "topology_rule"})
_HUNK_HEADER_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")
_ENTRY_ASSERTION_RE = re.compile(
    r"\b(assert|raise|panic|ensure!|bail!|assert!|assert_eq!|assert_ne!|debug_assert!|throw)\b"
    r"|errors\.New\b|fmt\.Errorf\b|return\s+Err\s*\(|if\s+.+:\s*(raise|return)\b|if\s*\([^)]*\)\s*\{?\s*(throw|return)\b"
)
_TYPE_VISIBILITY_RE = re.compile(
    r"\b(private|protected|internal|readonly|interface|struct|enum|implements|isinstance|typeof|TypedDict|NewType|Protocol|Final|Literal|dataclass)\b"
    r"|pub\s*\(\s*(crate|super)\s*\)"
    r"|\bdef\s+_[A-Za-z0-9_]+\s*\("
    r"|\b__all__\s*="
    r"|->\s*[A-Za-z_][\w\[\],\s|.]*"
    r"|\btype\s+[A-Za-z_]\w*\s*="
    r"|\bassert\b|\braise\b|\bthrow\b"
)


# ---------------------------------------------------------------------------
# 基础辅助：时间、哈希、路径、Git 查询
# ---------------------------------------------------------------------------

def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _file_hash_or_absent(path: Path) -> str:
    return _sha256_file(path) if path.is_file() else "__ABSENT__"


def _norm_rel(path: str) -> str:
    norm = str(path or "").replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.rstrip("/")


def _normalize_repo_rel(raw_file: str, repo: Path) -> str:
    text = str(raw_file or "").strip()
    if not text:
        return ""
    p = Path(text)
    if p.is_absolute():
        for base in (repo.resolve(), repo):
            try:
                return _norm_rel(str(p.resolve().relative_to(base.resolve())))
            except ValueError:
                pass
    return _norm_rel(text)


def _infer_repo_root(change_dir: Path, repo_root=None) -> Path:
    if repo_root:
        return Path(repo_root).resolve()
    resolved = change_dir.resolve()
    for parent in (resolved, *resolved.parents):
        if parent.name == "changes" and parent.parent.name == "openspec":
            return parent.parent.parent
    proc = subprocess.run(
        ["git", "-C", str(resolved if resolved.is_dir() else resolved.parent), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return Path.cwd().resolve()


def _rel_change(change_dir: Path, repo: Path) -> str:
    try:
        return _norm_rel(str(change_dir.resolve().relative_to(repo.resolve())))
    except ValueError:
        return ""


def _git_head(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def _resolve_change_name(cdir: Path, plan: dict = None) -> str:
    if isinstance(plan, dict) and isinstance(plan.get("change"), str) and plan["change"].strip():
        return plan["change"].strip()
    for fname in ("plan.json", "plan.yaml"):
        fpath = cdir / fname
        if fpath.is_file():
            try:
                loaded = plan_ir.load_plan(str(cdir))
                if isinstance(loaded.get("change"), str) and loaded["change"].strip():
                    return loaded["change"].strip()
            except Exception:
                pass
            break
    return cdir.name


def _matches_whitelist(rel_path: str, whitelist: list) -> bool:
    rel = _norm_rel(rel_path)
    for item in whitelist:
        norm = _norm_rel(item)
        if not norm:
            continue
        if rel == norm or rel.startswith(norm + "/"):
            return True
    return False


def _is_test_file(rel_path: str) -> bool:
    rel = _norm_rel(rel_path)
    if not rel or rel.startswith("openspec/"):
        return False
    parts = rel.split("/")
    name = parts[-1]
    dir_parts = parts[:-1]
    if any(seg in _TEST_DIR_NAMES for seg in dir_parts):
        return True
    if name == "conftest.py":
        return True
    if name.startswith("test_") and name.endswith(".py"):
        return True
    if any(name.endswith(sfx) for sfx in _TEST_FILE_SUFFIXES):
        return True
    if "test" in dir_parts and (name.startswith("test") or "test" in name.lower() or "spec" in name.lower()):
        return True
    return False


def _is_code_file(rel_path: str) -> bool:
    rel = _norm_rel(rel_path)
    if not rel or rel.startswith("openspec/"):
        return False
    return Path(rel).suffix.lower() in _CODE_EXTS


def _repo_has_code_files(repo: Path, rel_cdir: str = "") -> bool:
    proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True,
    )
    if proc.returncode == 0:
        for raw in proc.stdout.splitlines():
            rel = _norm_rel(raw)
            if not rel:
                continue
            if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
                continue
            if _is_code_file(rel) and not _is_test_file(rel) and (repo / rel).is_file():
                return True
        return False
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules", ".venv")]
        for fn in files:
            rel = _norm_rel(str((Path(root) / fn).relative_to(repo)))
            if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
                continue
            if _is_code_file(rel) and not _is_test_file(rel):
                return True
    return False


def _sanitize_wo_token(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)


def _try_render_html(cdir: Path) -> None:
    if os.environ.get("OSMP_SKIP_AUTO_VIEW_RENDER", "").strip() == "1":
        return
    if not (cdir / "plan.json").is_file() and not (cdir / "plan.yaml").is_file():
        return
    try:
        import logical_view  # lazy import to avoid circular dependency
        logical_view.render_html(str(cdir))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 1. Paths & Sandbox Helpers
# ---------------------------------------------------------------------------

def _persistent_ephemeral_base_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser().resolve() / "osmp-ephemeral"
    try:
        return Path.home().resolve() / ".cache" / "osmp-ephemeral"
    except RuntimeError:
        return Path(tempfile.gettempdir()).resolve()


def ephemeral_root_of(repo: Path, change_name: str) -> Path:
    """解析仓外沙箱根目录：优先 OSMP_EPHEMERAL_ROOT；默认落用户持久缓存目录并平滑兼容既有 /tmp 存量目录。"""
    repo_path = Path(repo).resolve()
    safe_name = _norm_rel(change_name).replace("/", "_") or "default"
    override = os.environ.get("OSMP_EPHEMERAL_ROOT", "").strip()
    if override:
        return Path(override).resolve() / safe_name
    repo_hash = hashlib.sha256(str(repo_path).encode("utf-8")).hexdigest()[:12]
    leaf_parent = f"osmp-ephemeral-{repo_hash}"
    persistent_root = _persistent_ephemeral_base_dir() / leaf_parent / safe_name
    legacy_root = Path(tempfile.gettempdir()).resolve() / leaf_parent / safe_name
    if not persistent_root.exists() and legacy_root.exists():
        return legacy_root
    return persistent_root


def _worktree_project_root(wt_path: Path, repo: Path) -> Path:
    """若 repo 为父 Git 仓库下的子目录，将顶层 worktree 根映射至对应子目录项目根。"""
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--show-prefix"],
        capture_output=True, text=True,
    )
    if proc.returncode == 0:
        prefix = proc.stdout.strip().strip("/")
        if prefix:
            sub = wt_path / prefix
            if sub.is_dir():
                return sub
    return wt_path


def ensure_ephemeral_dirs(eph_root: Path) -> dict[str, Path]:
    """确保 harness/、cache/、mutants/ 存在并返回完整沙箱路径表（不提前建 worktree 空壳目录）。"""
    root = Path(eph_root).resolve()
    dirs = {
        "root": root,
        "tree_base": root / "tree-base",
        "tree_scratch": root / "tree-scratch",
        "harness": root / "harness",
        "cache": root / "cache",
        "mutants": root / "mutants",
    }
    for key in ("harness", "cache", "mutants"):
        dirs[key].mkdir(parents=True, exist_ok=True)
    return dirs


def sandbox_env(eph_root: Path, extra: dict = None) -> dict:
    """构造共享仓外编译缓存的子进程环境变量字典。"""
    cache_dir = Path(eph_root).resolve() / "cache"
    build_seed_dir = cache_dir / "build-seed"
    ccache_dir = cache_dir / "ccache"
    pycache_dir = cache_dir / "pycache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    build_seed_dir.mkdir(parents=True, exist_ok=True)
    ccache_dir.mkdir(parents=True, exist_ok=True)
    pycache_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPYCACHEPREFIX"] = str(pycache_dir)
    env["GOCACHE"] = str(cache_dir / "gocache")
    env["CCACHE_DIR"] = str(ccache_dir)
    env["CARGO_TARGET_DIR"] = str(cache_dir / "cargo-target")
    env["CARGO_INCREMENTAL"] = os.environ.get("OSMP_CARGO_INCREMENTAL", "1")
    env["OSMP_SANDBOX_CACHE"] = str(cache_dir)
    env["OSMP_WORKER_BUILD_DIR"] = str(build_seed_dir)
    env["OSMP_SKIP_AUTO_VIEW_RENDER"] = "1"
    if extra:
        for k, v in extra.items():
            if v is not None:
                env[str(k)] = str(v)
    return env


def _bump_file_mtime_monotonic(path: Path) -> None:
    global _LAST_MUTANT_MTIME_NS
    try:
        st = path.stat()
    except OSError:
        return
    now_ns = time.time_ns()
    with _MTIME_LOCK:
        target_ns = max(now_ns, int(getattr(st, "st_mtime_ns", 0)) + 2_000_000, _LAST_MUTANT_MTIME_NS + 1_000_000)
        _LAST_MUTANT_MTIME_NS = target_ns
    try:
        os.utime(path, ns=(target_ns, target_ns))
    except OSError:
        pass


def _compute_per_worker_build_jobs(cpu_count: int, active_workers: int) -> int:
    raw_override = os.environ.get("OSMP_BUILD_JOBS", "").strip()
    if raw_override:
        try:
            val = int(raw_override)
            if val >= 1:
                return val
        except ValueError:
            pass
    cores = max(1, int(cpu_count or os.cpu_count() or 4))
    budget_cores = max(1, int(math.floor(float(cores) * RESOURCE_UTIL_LIMIT)))
    return max(1, budget_cores // max(1, int(active_workers)))


def _clone_dir_cow_or_fast(src: Path, dst: Path) -> bool:
    if not src.is_dir():
        return False
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        proc = subprocess.run(["cp", "-cR", str(src), str(dst)], capture_output=True, text=True)
        if proc.returncode == 0 and dst.is_dir():
            return True
        shutil.rmtree(dst, ignore_errors=True)
    elif os.name == "posix":
        proc = subprocess.run(["cp", "--reflink=always", "-a", str(src), str(dst)], capture_output=True, text=True)
        if proc.returncode == 0 and dst.is_dir():
            return True
        shutil.rmtree(dst, ignore_errors=True)
    try:
        usage = shutil.disk_usage(str(dst.parent))
        if usage.total > 0 and (float(usage.free) / float(usage.total)) >= RESOURCE_RESERVE_RATIO:
            total_bytes = 0
            limit_bytes = int(float(usage.free) * 0.15)
            within_limit = True
            for root, _dirs, files in os.walk(src):
                for fn in files:
                    try:
                        total_bytes += (Path(root) / fn).stat().st_size
                    except OSError:
                        pass
                    if total_bytes > limit_bytes:
                        within_limit = False
                        break
                if not within_limit:
                    break
            if within_limit:
                shutil.copytree(src, dst, symlinks=True)
                return True
    except OSError:
        shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True, exist_ok=True)
    return False


def _init_worker_build_slot(eph_root: Path, slot_id: int) -> dict[str, Path]:
    cache_dir = Path(eph_root).resolve() / "cache"
    slot_root = cache_dir / "worker-slots" / f"slot-{slot_id}"
    slot_root.mkdir(parents=True, exist_ok=True)
    cargo_dst = slot_root / "cargo-target"
    build_dst = slot_root / "build"
    pycache_dst = slot_root / "pycache"
    pycache_dst.mkdir(parents=True, exist_ok=True)

    cargo_seed = cache_dir / "cargo-target"
    cargo_marker = slot_root / ".cargo_seeded"
    if cargo_seed.is_dir() and not cargo_marker.is_file():
        _clone_dir_cow_or_fast(cargo_seed, cargo_dst)
        try:
            cargo_marker.write_text("1\n", encoding="utf-8")
        except OSError:
            pass
    else:
        cargo_dst.mkdir(parents=True, exist_ok=True)

    build_seed = cache_dir / "build-seed"
    build_marker = slot_root / ".build_seeded"
    if build_seed.is_dir() and any(build_seed.iterdir()) and not build_marker.is_file():
        _clone_dir_cow_or_fast(build_seed, build_dst)
        try:
            build_marker.write_text("1\n", encoding="utf-8")
        except OSError:
            pass
    else:
        build_dst.mkdir(parents=True, exist_ok=True)

    return {
        "root": slot_root,
        "cargo_target": cargo_dst,
        "build": build_dst,
        "pycache": pycache_dst,
    }


def _build_worker_mutant_env(
    slot_dirs: dict[str, Path],
    slot_id: int,
    build_jobs: int,
    mut: dict | None = None,
    mut_key: str = "",
    pkg_name: str = "",
    pkg_dir: str = "",
) -> dict[str, str]:
    jobs_s = str(max(1, int(build_jobs)))
    inc_val = os.environ.get("OSMP_CARGO_INCREMENTAL", "1")
    extra = {
        "OSMP_WORKER_SLOT": str(slot_id),
        "OSMP_WORKER_CACHE_DIR": str(slot_dirs["root"]),
        "OSMP_WORKER_BUILD_DIR": str(slot_dirs["build"]),
        "OSMP_BUILD_JOBS": jobs_s,
        "CARGO_TARGET_DIR": str(slot_dirs["cargo_target"]),
        "CARGO_INCREMENTAL": inc_val,
        "CARGO_BUILD_JOBS": jobs_s,
        "CMAKE_BUILD_PARALLEL_LEVEL": jobs_s,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": str(slot_dirs["pycache"]),
    }
    if mut is not None:
        extra["OSMP_MUTANT_ID"] = str(mut.get("id") or "")
        extra["OSMP_MUTANT_FILE"] = str(mut.get("file") or "")
    if mut_key:
        extra["OSMP_MUTANT_KEY"] = mut_key
    if pkg_name:
        extra["OSMP_MUTANT_PACKAGE"] = pkg_name
    if pkg_dir:
        extra["OSMP_MUTANT_PACKAGE_DIR"] = pkg_dir
    return extra


def _read_attempt_entries(cdir: Path) -> list[dict]:
    path = Path(cdir) / ".osmp" / "attempts.jsonl"
    if not path.is_file():
        return []
    entries = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict):
            entries.append(obj)
    return entries


def _compute_failure_streaks(cdir: Path) -> dict[str, int]:
    streaks: dict[str, int] = {}
    for entry in _read_attempt_entries(cdir):
        if entry.get("reset") is True or entry.get("stage") == "__RESET__":
            target = entry.get("target_stage")
            if isinstance(target, str) and target:
                streaks.pop(target, None)
            else:
                streaks.clear()
            continue
        stage = str(entry.get("stage") or "").strip()
        if not stage:
            continue
        if entry.get("ok"):
            streaks[stage] = 0
        else:
            streaks[stage] = streaks.get(stage, 0) + 1
    return streaks


def record_attempt(cdir: Path, stage: str, ok_flag: bool, reason: str = "") -> int:
    """记录阶段执行成败到 .osmp/attempts.jsonl，返回该阶段当前尾部连续失败次数。"""
    osmp_dir = Path(cdir) / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": _utc_now(),
        "stage": str(stage),
        "ok": bool(ok_flag),
        "reason": str(reason or "")[:500],
    }
    with open(osmp_dir / "attempts.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    return _compute_failure_streaks(Path(cdir)).get(str(stage), 0)


def reset_fuse(cdir: Path) -> None:
    """向 .osmp/attempts.jsonl 追加显式复位记录，解除熔断。"""
    osmp_dir = Path(cdir) / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": _utc_now(),
        "stage": "__RESET__",
        "ok": True,
        "reset": True,
        "reason": "fuse reset",
    }
    with open(osmp_dir / "attempts.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


def consecutive_failures(cdir: Path, stage: str = None) -> tuple[str | None, int]:
    """查询各阶段（或指定阶段）尾部连续失败数；超 MAX_RETRY 返回 (halted_stage, count)，否则 (None, count)。"""
    streaks = _compute_failure_streaks(Path(cdir))
    if stage is not None:
        cnt = streaks.get(str(stage), 0)
        return (str(stage), cnt) if cnt > MAX_RETRY else (None, cnt)
    halted = [(cnt, st) for st, cnt in streaks.items() if cnt > MAX_RETRY]
    if halted:
        halted.sort(key=lambda item: (-item[0], item[1]))
        return halted[0][1], halted[0][0]
    return None, max(streaks.values(), default=0)


def _find_harness_script(harness_dir: Path, stem: str) -> Path | None:
    for cand in (harness_dir / stem, harness_dir / f"{stem}.py", harness_dir / f"{stem}.sh"):
        if cand.is_file():
            return cand
    return None


def _is_fake_noop_script(script_path: Path) -> tuple[bool, str]:
    """静态拦截空脚本、纯注释脚本及仅由 echo/true/exit 0 组成的无条件成功假桩。"""
    if not script_path.is_file():
        return True, "脚本文件不存在"
    try:
        raw = script_path.read_bytes()
    except OSError as exc:
        return True, f"脚本不可读: {exc}"
    if not raw.strip():
        return True, "脚本内容为空"
    if b"\x00" in raw[:8192]:
        if os.access(script_path, os.X_OK):
            return False, ""
        return True, "二进制脚本缺少可执行权限"

    text = raw.decode("utf-8", errors="replace")
    raw_lines = text.splitlines()
    shebang = raw_lines[0].strip() if raw_lines and raw_lines[0].startswith("#!") else ""
    code_lines = [ln.strip() for ln in raw_lines if ln.strip() and not ln.strip().startswith("#")]
    if not code_lines:
        return True, "脚本仅含注释或空白"

    ext = script_path.suffix.lower()
    is_python = ("python" in shebang.lower()) or ext == ".py"
    is_shell = (
        any(tok in shebang.lower() for tok in ("/sh", " sh", "bash", "zsh", "dash", "ksh"))
        or ext == ".sh"
        or (not shebang and ext == "")
    )

    if is_python:
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return False, ""
        if not tree.body:
            return True, "Python 脚本体为空"
        only_trivial = True
        for node in tree.body:
            if isinstance(node, ast.Pass):
                continue
            if isinstance(node, ast.Import) and all(a.name == "sys" for a in node.names):
                continue
            if isinstance(node, ast.Expr):
                if isinstance(node.value, ast.Constant):
                    continue
                if (
                    isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "print"
                    and all(isinstance(a, ast.Constant) for a in node.value.args)
                ):
                    continue
                if isinstance(node.value, ast.Call):
                    func = node.value.func
                    is_exit0 = (
                        (isinstance(func, ast.Name) and func.id == "exit")
                        or (isinstance(func, ast.Attribute) and func.attr == "exit")
                    )
                    if is_exit0:
                        args = node.value.args
                        if not args or (isinstance(args[0], ast.Constant) and args[0].value in (0, None)):
                            continue
            only_trivial = False
            break
        if only_trivial:
            return True, "Python 脚本仅为无条件成功的 print/pass/exit(0) 空壳"
        return False, ""

    if is_shell:
        if "$(" in text or "`" in text:
            return False, ""
        stmts = []
        for ln in code_lines:
            for piece in re.split(r"\s*(?:&&|\|\||;)\s*", ln):
                piece = piece.strip()
                if piece:
                    stmts.append(piece)
        if not stmts:
            return True, "Shell 脚本无有效语句"
        all_noop = True
        for st in stmts:
            try:
                toks = shlex.split(st, posix=True)
            except ValueError:
                all_noop = False
                break
            if not toks:
                continue
            if any(t in _SHELL_CONTROL_TOKENS for t in toks):
                all_noop = False
                break
            cmd = toks[0]
            if cmd == "set":
                continue
            if cmd not in _NOOP_SHELL_CMDS:
                all_noop = False
                break
            if cmd == "exit" and len(toks) > 1 and toks[1] != "0":
                all_noop = False
                break
        if all_noop:
            return True, "Shell 脚本仅为无条件成功的 echo/true/exit 0 假桩"
    return False, ""


_SHELL_RUNNER_CAPTURE_CMDS = frozenset({
    "cargo", "pytest", "go", "npm", "pnpm", "yarn", "npx", "vitest", "jest", "mocha",
    "mvn", "gradle", "dotnet", "ctest", "cmake", "make", "ninja", "zig", "rustc",
    "javac", "tsc", "swift", "rspec", "bundle", "phpunit", "mix", "bazel", "buck2",
    "deno", "bun", "node",
})
_SHELL_PYTHON_CAPTURE_CMDS = frozenset({"python", "python3", "pypy3"})
_SHELL_OUTPUT_VAR_HINT_RE = re.compile(
    r"^(?:out|output|res|result|log|logs|stdout|stderr|combined|verify|test|check|run|cmd)(?:_|$)",
    re.IGNORECASE,
)
_SHELL_PYTHON_TEST_HINT_RE = re.compile(
    r"(?:-m\s+(?:pytest|unittest)\b|\bassert\b|\bsys\.exit\b|\bsubprocess\b|\.py\b|\bverify\b|\btest_)",
)
_SHELL_ASSIGN_SUBST_RE = re.compile(
    r"^(?:(?:local|export|readonly|declare(?:\s+-[A-Za-z]+)*)\s+)?([A-Za-z_][A-Za-z0-9_]*)\+?=\s*\"?\$\("
)
_SHELL_BENIGN_CAPTURE_CMDS = frozenset({
    "cd", "pwd", "dirname", "basename", "realpath", "readlink", "mktemp", "date",
    "uname", "nproc", "sysctl", "id", "whoami", "which", "command", "type",
    "head", "tail", "wc", "cut", "tr", "sed", "awk", "jq", "printf", "echo",
    "cat", "ls", "find", "stat", "sha256sum", "shasum", "md5", "env", "printenv",
    "git", "grep", "egrep", "fgrep", "rg", "sort", "uniq", "seq", "expr",
})
_STATIC_GREP_CMD_RE = re.compile(r"(?:^|[;&|(\s])(?:grep|egrep|fgrep|rg)\b")
_RUNTIME_EXEC_HINT_RE = re.compile(
    r"\b(?:cargo|pytest|python3?|go\s+(?:test|run|build)|npm|pnpm|yarn|npx|vitest|jest|mocha|"
    r"node|deno|bun|mvn|gradle|gradlew|dotnet|ctest|cmake|make|ninja|zig|rustc|javac|tsc|"
    r"swift|rspec|bundle|phpunit|mix|bazel|buck2|curl|wget|subprocess|os\.system|importlib)\b"
)


def _strip_shell_comment(line: str) -> str:
    in_sq = False
    in_dq = False
    esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
            continue
        if ch == "\\" and not in_sq:
            esc = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
            continue
        if ch == '"' and not in_sq:
            in_dq = not in_dq
            continue
        if ch == "#" and not in_sq and not in_dq:
            if i == 0 or line[i - 1].isspace() or line[i - 1] in ";|&(":
                return line[:i]
    return line


def _extract_first_shell_cmd(body: str) -> tuple[str, str]:
    s = body.strip()
    while s.startswith("("):
        s = s[1:].lstrip()
    try:
        toks = shlex.split(s, posix=True)
    except ValueError:
        toks = s.split()
    idx = 0
    while idx < len(toks):
        tok = toks[idx]
        if tok in ("env", "time", "nice", "nohup", "command"):
            idx += 1
            continue
        if "=" in tok and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            idx += 1
            continue
        if tok == "timeout" and idx + 1 < len(toks):
            idx += 2
            continue
        break
    if idx >= len(toks):
        return "", ""
    first = toks[idx]
    second = toks[idx + 1] if idx + 1 < len(toks) else ""
    return first, second


def _is_risky_capture_command(var_name: str, body: str) -> bool:
    first, second = _extract_first_shell_cmd(body)
    if not first:
        return False
    base = Path(first).name
    if base in _SHELL_RUNNER_CAPTURE_CMDS:
        if base == "go" and second not in ("test", "run", "build", "vet"):
            return False
        return True
    if base == "gradlew":
        return True
    if base in _SHELL_PYTHON_CAPTURE_CMDS:
        return bool(_SHELL_OUTPUT_VAR_HINT_RE.match(var_name) or _SHELL_PYTHON_TEST_HINT_RE.search(body))
    if base in ("bash", "sh", "zsh") and (".sh" in body or "verify" in body or "test" in body):
        return True
    if base in _SHELL_BENIGN_CAPTURE_CMDS:
        return False
    if first.startswith(("./", "$", "${")) and _SHELL_OUTPUT_VAR_HINT_RE.match(var_name):
        return True
    return False


def _lint_harness_script_hygiene(script_path: Path, is_verify_script: bool = False) -> tuple[list[str], list[str]]:
    """静态检查验证/探针脚本反模式：拦截 set -e 下未保护的测试命令捕获吞输出，提示纯静态 grep 脆锚。"""
    errors: list[str] = []
    warnings: list[str] = []
    if not script_path.is_file():
        return errors, warnings
    try:
        raw = script_path.read_bytes()
    except OSError:
        return errors, warnings
    if b"\x00" in raw[:8192]:
        return errors, warnings

    text = raw.decode("utf-8", errors="replace")
    raw_lines = text.splitlines()
    shebang = raw_lines[0].strip() if raw_lines and raw_lines[0].startswith("#!") else ""
    ext = script_path.suffix.lower()
    is_python = ("python" in shebang.lower()) or ext == ".py"
    is_shell = (
        any(tok in shebang.lower() for tok in ("/sh", " sh", "bash", "zsh", "dash", "ksh"))
        or ext == ".sh"
        or (not shebang and ext == "" and not is_python)
    )

    if is_shell:
        errexit = bool(re.search(r"(?:^|\s)-[A-Za-z]*e[A-Za-z]*(?:\s|$)", shebang))
        has_err_or_exit_trap = bool(re.search(r"^\s*trap\s+.+\b(?:ERR|EXIT)\b", text, re.MULTILINE))
        heredoc_delim: str | None = None
        i = 0
        n_lines = len(raw_lines)
        while i < n_lines:
            ln = raw_lines[i]
            if heredoc_delim is not None:
                if ln.strip() == heredoc_delim:
                    heredoc_delim = None
                i += 1
                continue
            code = _strip_shell_comment(ln).strip()
            if not code:
                i += 1
                continue
            hd = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", code)
            if hd:
                heredoc_delim = hd.group(1)
            if re.match(r"^set\s+-[A-Za-z]*e", code) or re.match(r"^set\s+-o\s+errexit\b", code):
                errexit = True
            elif re.match(r"^set\s+\+[A-Za-z]*e", code) or re.match(r"^set\s+\+o\s+errexit\b", code):
                errexit = False

            if errexit and not re.match(r"^(?:if|elif|while|until)\b", code):
                m_asgn = _SHELL_ASSIGN_SUBST_RE.match(code)
                if m_asgn:
                    var_name = m_asgn.group(1)
                    start_ln = i + 1
                    open_pos = code.find("$(")
                    depth = 0
                    buf_parts: list[str] = []
                    j = i
                    close_line_tail = ""
                    while j < n_lines:
                        seg = _strip_shell_comment(raw_lines[j])
                        pos_start = (open_pos + 2) if j == i else 0
                        if j == i:
                            depth = 1
                        k = pos_start
                        closed_at = -1
                        while k < len(seg):
                            ch = seg[k]
                            if ch == "\\" and k + 1 < len(seg):
                                k += 2
                                continue
                            if ch == "(":
                                depth += 1
                            elif ch == ")":
                                depth -= 1
                                if depth == 0:
                                    closed_at = k
                                    break
                            k += 1
                        if closed_at >= 0:
                            buf_parts.append(seg[pos_start:closed_at])
                            close_line_tail = seg[closed_at + 1 :]
                            break
                        buf_parts.append(seg[pos_start:])
                        j += 1
                    inner_body = "\n".join(buf_parts).strip()
                    tail_guarded = ("||" in close_line_tail) or bool(re.search(r"\|\|\s*(?:true|:|\w+=)", inner_body))
                    trap_dumps_var = has_err_or_exit_trap and (f"${var_name}" in text or f"${{{var_name}" in text)
                    if not tail_guarded and not trap_dumps_var and _is_risky_capture_command(var_name, inner_body):
                        errors.append(
                            f"{script_path.name}:{start_ln} 在 set -e 下未保护的命令捕获 {var_name}=\"$(...)\" "
                            f"会在测试/构建失败时立即退出并吞掉输出（引发 EMPTY_OUTPUT 误判）；"
                            f"请改为 rc=0; {var_name}=\"$(<cmd> 2>&1)\" || rc=$?; printf '%s\\n' \"${var_name}\"; exit \"$rc\""
                        )
                    i = max(i, j)
            i += 1

        if is_verify_script:
            non_comment = "\n".join(
                _strip_shell_comment(ln) for ln in raw_lines if ln.strip() and not ln.strip().startswith("#")
            )
            if _STATIC_GREP_CMD_RE.search(non_comment) and not _RUNTIME_EXEC_HINT_RE.search(non_comment):
                warnings.append(
                    f"{script_path.name} 仅包含静态源码文本检索（grep/rg），未执行被测代码；重构私有函数名易脆断，应优先验证公共入口与可观测行为不变量"
                )
    elif is_python and is_verify_script:
        has_file_scan = bool(re.search(r"\.(?:read_text|read_bytes)\s*\(|open\s*\(", text))
        has_runtime = bool(
            re.search(
                r"\b(?:subprocess|importlib|exec|eval|sys\.path|urllib|http\.client|socket|asyncio)\b"
                r"|^\s*(?:from\s+(?!pathlib\b|re\b|os\b|sys\b|json\b|typing\b|__future__\b)\w+|import\s+(?!pathlib\b|re\b|os\b|sys\b|json\b|typing\b)\w+)",
                text,
                re.MULTILINE,
            )
        )
        if has_file_scan and not has_runtime:
            warnings.append(
                f"{script_path.name} 仅静态读取源码文本未导入或运行被测目标；重构私有符号名易脆断，应优先验证公共入口与可观测行为不变量"
            )

    return errors, warnings


def _resolve_script_argv(script_path: Path, args: list[str]) -> tuple[list[str] | None, str]:
    if not script_path.is_file():
        return None, f"脚本不存在: {script_path}"
    try:
        first_line = script_path.read_bytes().splitlines()[:1]
        shebang = first_line[0].decode("utf-8", errors="replace").strip() if first_line else ""
    except OSError as exc:
        return None, f"脚本读取失败: {exc}"

    has_shebang = shebang.startswith("#!")
    is_exec = os.access(script_path, os.X_OK)
    ext = script_path.suffix.lower()

    if is_exec and has_shebang:
        return [str(script_path), *args], ""
    if is_exec and ext == ".py":
        return [sys.executable, str(script_path), *args], ""
    if is_exec and ext == ".sh":
        return ["bash", str(script_path), *args], ""
    if is_exec:
        return [str(script_path), *args], ""

    if has_shebang:
        try:
            interp = shlex.split(shebang[2:].strip())
        except ValueError:
            interp = []
        if interp:
            return [*interp, str(script_path), *args], ""
    if ext == ".py":
        return [sys.executable, str(script_path), *args], ""
    if ext == ".sh":
        return ["bash", str(script_path), *args], ""
    return None, f"脚本无可执行权限且缺少 shebang 或 .py/.sh 扩展名: {script_path}"


def _resolve_synth_nice_prefix() -> list[str]:
    """返回并行变异评估子进程的 POSIX nice 增量前缀（幂等补足至目标 nice 值），经 argv 注入以兼容 posix_spawn。"""
    if os.name != "posix":
        return []
    raw = os.environ.get("OSMP_SYNTH_NICE", "10").strip()
    if raw == "":
        raw = "10"
    try:
        target_nice = int(raw)
    except ValueError:
        return []
    if target_nice <= 0:
        return []
    try:
        cur_nice = os.getpriority(os.PRIO_PROCESS, 0)
    except (AttributeError, OSError):
        cur_nice = 0
    delta = target_nice - cur_nice
    if delta <= 0:
        return []
    nice_bin = shutil.which("nice")
    if not nice_bin and os.path.isfile("/usr/bin/nice") and os.access("/usr/bin/nice", os.X_OK):
        nice_bin = "/usr/bin/nice"
    if not nice_bin:
        return []
    return [nice_bin, "-n", str(delta)]


def run_harness_script(
    script_path: Path,
    args: list[str],
    cwd: Path,
    eph_root: Path,
    timeout: int = 120,
    extra_env: dict = None,
    low_priority: bool = False,
) -> tuple[int, str, str]:
    """校验并执行仓外 harness 脚本，返回 (returncode, stdout, stderr)。"""
    sp = Path(script_path)
    is_fake, fake_reason = _is_fake_noop_script(sp)
    if is_fake:
        return 126, "", f"FAKE_OR_INVALID_SCRIPT: {fake_reason}"
    argv, err = _resolve_script_argv(sp, list(args))
    if argv is None:
        return 126, "", f"UNEXECUTABLE_SCRIPT: {err}"
    if low_priority:
        nice_prefix = _resolve_synth_nice_prefix()
        if nice_prefix:
            argv = [*nice_prefix, *argv]
    env = sandbox_env(eph_root, extra=extra_env)
    try:
        if os.name != "nt":
            proc = subprocess.Popen(
                argv,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                start_new_session=True,
            )
            try:
                out, err = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        proc.kill()
                    except OSError:
                        pass
                try:
                    proc.communicate(timeout=2)
                except Exception:
                    pass
                return 124, "", f"TIMEOUT after {timeout}s running {sp.name}"
            return proc.returncode, out, err
        proc = subprocess.run(
            argv,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"TIMEOUT after {timeout}s running {sp.name}"
    except OSError as exc:
        return 126, "", f"EXEC_ERROR running {sp.name}: {exc}"


def _parse_json_output(stdout: str, fallback_file: Path = None):
    text = (stdout or "").strip()
    if text:
        try:
            return json.loads(text), ""
        except ValueError:
            # 容忍脚本在最终 JSON 对象之前打印诊断日志
            for idx in range(len(text) - 1, -1, -1):
                if text[idx] in ("{", "["):
                    try:
                        return json.loads(text[idx:]), ""
                    except ValueError:
                        continue
    if fallback_file is not None and fallback_file.is_file():
        try:
            return json.loads(fallback_file.read_text(encoding="utf-8")), ""
        except (OSError, ValueError) as exc:
            return None, f"回退文件 {fallback_file.name} JSON 解析失败: {exc}"
    return None, "输出为空或非合法 JSON"


def _normalize_invariants(raw) -> tuple[list[dict], dict[str, dict], str]:
    items: list[dict] = []
    by_id: dict[str, dict] = {}
    if isinstance(raw, list):
        for idx, entry in enumerate(raw):
            if not isinstance(entry, dict):
                return [], {}, f"invariants[{idx}] 必须为对象"
            inv_id = str(entry.get("id") or entry.get("name") or "").strip()
            if not inv_id:
                return [], {}, f"invariants[{idx}] 缺少 id"
            norm = dict(entry)
            norm["id"] = inv_id
            if "holds" not in norm:
                norm["holds"] = True
            items.append(norm)
            by_id[inv_id] = norm
        return items, by_id, ""
    if isinstance(raw, dict):
        for inv_id in sorted(raw.keys()):
            val = raw[inv_id]
            key = str(inv_id).strip()
            if not key:
                continue
            if isinstance(val, dict):
                norm = dict(val)
                norm["id"] = key
                if "holds" not in norm:
                    norm["holds"] = True
            elif isinstance(val, bool):
                norm = {"id": key, "holds": val, "value": val}
            else:
                norm = {"id": key, "holds": True, "value": val}
            items.append(norm)
            by_id[key] = norm
        return items, by_id, ""
    return [], {}, "invariants 必须为数组或对象"


def _validate_and_normalize_graph(raw, repo: Path) -> tuple[dict | None, str]:
    if not isinstance(raw, dict):
        return None, "probe_slice 输出根结构必须为 JSON 对象"
    for key in ("symbols", "call_edges", "state_rw", "entry_roots"):
        if key not in raw or not isinstance(raw[key], list):
            return None, f"probe_slice 输出缺少数组字段 {key}"
    symbols = []
    for idx, sym in enumerate(raw["symbols"]):
        if not isinstance(sym, dict):
            return None, f"symbols[{idx}] 必须为对象"
        sid = str(sym.get("id") or "").strip()
        sfile = _normalize_repo_rel(sym.get("file", ""), repo)
        if not sid or not sfile:
            return None, f"symbols[{idx}] 缺少 id 或 file"
        try:
            start_ln = int(sym.get("start_line", 1))
            end_ln = int(sym.get("end_line", start_ln))
        except (TypeError, ValueError):
            return None, f"symbols[{idx}] 行号必须为整数"
        symbols.append({
            "id": sid,
            "file": sfile,
            "start_line": start_ln,
            "end_line": max(start_ln, end_ln),
            "exported": bool(sym.get("exported", False)),
        })
    call_edges = []
    for idx, edge in enumerate(raw["call_edges"]):
        if not isinstance(edge, (list, tuple)) or len(edge) != 2:
            return None, f"call_edges[{idx}] 必须为二元组"
        a, b = str(edge[0]).strip(), str(edge[1]).strip()
        if a and b:
            call_edges.append([a, b])
    state_rw = []
    for idx, item in enumerate(raw["state_rw"]):
        if not isinstance(item, dict):
            return None, f"state_rw[{idx}] 必须为对象"
        sym_id = str(item.get("symbol") or "").strip()
        channel = str(item.get("channel") or "").strip()
        op = str(item.get("op") or "").strip().lower()
        if not sym_id or not channel or op not in ("read", "write"):
            return None, f"state_rw[{idx}] 须含 symbol、channel 与 op(read|write)"
        state_rw.append({"symbol": sym_id, "channel": channel, "op": op})
    entry_roots = [str(x).strip() for x in raw["entry_roots"] if str(x).strip()]
    return {
        "symbols": symbols,
        "call_edges": call_edges,
        "state_rw": state_rw,
        "entry_roots": entry_roots,
    }, ""


def _probe_extra_env(repo: Path, eph_root: Path) -> dict:
    extra = {"OSMP_REPO": str(repo), "OSMP_EPHEMERAL_DIR": str(eph_root)}
    seeds = repo / "openspec" / "entry-seeds.json"
    if seeds.is_file():
        extra["OSMP_ENTRY_SEEDS"] = str(seeds)
    return extra


# ---------------------------------------------------------------------------
# 2. cmd_probe
# ---------------------------------------------------------------------------

def cmd_probe(change_dir, repo_root=None) -> tuple[int, list[str], str]:
    """执行 probe_slice 与 probe_trace 探针校准并落盘 .osmp/probe.json。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    change_name = _resolve_change_name(cdir)
    eph_root = ephemeral_root_of(repo, change_name)
    dirs = ensure_ephemeral_dirs(eph_root)
    lines: list[str] = []
    bad = 0

    base_commit = _git_head(repo)
    if not base_commit:
        bad += fail(lines, f"osmp:探针脚本失格 无法解析仓库 HEAD ({repo})", "osmp:探针脚本失格")
        if bad:
            record_attempt(cdir, "probe", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    extra_env = _probe_extra_env(repo, eph_root)

    slice_script = _find_harness_script(dirs["harness"], "probe_slice")
    graph = None
    if slice_script is None:
        bad += fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'probe_slice'} (✗R46)", "osmp:探针脚本失格")
    else:
        graph_out = dirs["harness"] / "graph.json"
        if graph_out.is_file():
            graph_out.unlink()
        rc, out, err = run_harness_script(slice_script, ["--repo", str(repo)], cwd=repo, eph_root=eph_root, extra_env=extra_env)
        if rc != 0:
            bad += fail(lines, f"osmp:探针脚本失格 probe_slice 执行失败 (exit={rc}): {(err or out).strip()[:300]} (✗R46)", "osmp:探针脚本失格")
        else:
            raw_graph, parse_err = _parse_json_output(out, fallback_file=graph_out)
            if raw_graph is None:
                bad += fail(lines, f"osmp:探针脚本失格 probe_slice 输出非法 JSON: {parse_err} (✗R46)", "osmp:探针脚本失格")
            else:
                graph, g_err = _validate_and_normalize_graph(raw_graph, repo)
                if graph is None:
                    bad += fail(lines, f"osmp:探针脚本失格 probe_slice 数据结构非法: {g_err} (✗R46)", "osmp:探针脚本失格")
                elif len(graph["symbols"]) == 0 and _repo_has_code_files(repo, rel_cdir):
                    bad += fail(lines, "osmp:探针脚本失格 非空代码仓 probe_slice 返回空 symbols (✗R46)", "osmp:探针脚本失格")

    trace_script = _find_harness_script(dirs["harness"], "probe_trace")
    trace_norm = None
    if trace_script is None:
        bad += fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'probe_trace'} (✗R46)", "osmp:探针脚本失格")
    else:
        inv_out = dirs["harness"] / "invariants.json"
        if inv_out.is_file():
            inv_out.unlink()
        rc, out, err = run_harness_script(trace_script, ["--repo", str(repo)], cwd=repo, eph_root=eph_root, extra_env=extra_env)
        if rc != 0:
            bad += fail(lines, f"osmp:探针脚本失格 probe_trace 执行失败 (exit={rc}): {(err or out).strip()[:300]} (✗R46)", "osmp:探针脚本失格")
        else:
            raw_trace, parse_err = _parse_json_output(out, fallback_file=inv_out)
            if not isinstance(raw_trace, dict):
                bad += fail(lines, f"osmp:探针脚本失格 probe_trace 输出非法 JSON: {parse_err} (✗R46)", "osmp:探针脚本失格")
            else:
                exec_cases = raw_trace.get("executed_cases")
                if not isinstance(exec_cases, int) or isinstance(exec_cases, bool) or exec_cases <= 0:
                    bad += fail(lines, f"osmp:探针脚本失格 probe_trace executed_cases 必须为正整数（实际={exec_cases}） (✗R46)", "osmp:探针脚本失格")
                elif "invariants" not in raw_trace:
                    bad += fail(lines, "osmp:探针脚本失格 probe_trace 缺少 invariants 字段 (✗R46)", "osmp:探针脚本失格")
                else:
                    inv_list, inv_map, inv_err = _normalize_invariants(raw_trace["invariants"])
                    if inv_err:
                        bad += fail(lines, f"osmp:探针脚本失格 probe_trace invariants 非法: {inv_err} (✗R46)", "osmp:探针脚本失格")
                    else:
                        trace_norm = {
                            "executed_cases": exec_cases,
                            "invariants": inv_list,
                            "invariants_by_id": inv_map,
                        }

    if bad != 0:
        record_attempt(cdir, "probe", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    # 若因 OSMP_DEGRADE 降级放行导致 graph 或 trace_norm 缺失，不崩溃直接收尾
    if graph is None or trace_norm is None:
        return 0, lines, "\n".join(lines) + "\n"

    probe_doc = {
        "schema_version": 3,
        "change": change_name,
        "base_commit": base_commit,
        "probed_at": _utc_now(),
        "probe_slice_sha256": _sha256_file(slice_script),
        "probe_trace_sha256": _sha256_file(trace_script),
        "graph": graph,
        "trace": trace_norm,
    }
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    (osmp_dir / "probe.json").write_text(
        json.dumps(probe_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    record_attempt(cdir, "probe", True, f"base={base_commit[:12]}")
    if any((cdir / name).is_file() for name in ("plan.json", "plan.yaml", "plan.yml")):
        try:
            export_blind_contract(cdir, repo_root=repo)
        except Exception:
            pass
    _try_render_html(cdir)
    ok(
        lines,
        f"osmp:探针校准完成 base={base_commit[:12]} symbols={len(graph['symbols'])} cases={trace_norm['executed_cases']}",
        "osmp:探针校准完成",
    )
    summary = "\n".join([
        "PROBE: OK",
        f"CHANGE: {change_name}",
        f"BASE_COMMIT: {base_commit}",
        f"SYMBOLS: {len(graph['symbols'])}",
        f"CALL_EDGES: {len(graph['call_edges'])}",
        f"STATE_RW: {len(graph['state_rw'])}",
        f"TRACE_CASES: {trace_norm['executed_cases']}",
        f"INVARIANTS: {len(trace_norm['invariants'])}",
        *lines,
    ]) + "\n"
    return 0, lines, summary


# ---------------------------------------------------------------------------
# 3. tree-base worktree 管理与 sign_v3
# ---------------------------------------------------------------------------

def _remove_worktree(repo: Path, wt_path: Path) -> None:
    if wt_path.exists():
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(wt_path)],
            capture_output=True, text=True,
        )
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=False)
    subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True, text=True)


def _is_clean_worktree_at(wt_path: Path, expected_commit: str) -> tuple[bool, str]:
    if not wt_path.is_dir():
        return False, f"目录不存在 ({wt_path})"
    head_proc = subprocess.run(
        ["git", "-C", str(wt_path), "rev-parse", "HEAD"],
        capture_output=True, text=True,
    )
    if head_proc.returncode != 0:
        return False, "不是有效 git worktree"
    actual_head = head_proc.stdout.strip()
    if actual_head != expected_commit:
        return False, f"HEAD 漂移（期望={expected_commit[:12]} 实际={actual_head[:12]}）"
    st_proc = subprocess.run(
        ["git", "-C", str(wt_path), "status", "--porcelain"],
        capture_output=True, text=True,
    )
    if st_proc.returncode != 0:
        return False, "git status 检查失败"
    if st_proc.stdout.strip():
        return False, f"工作树存在未提交修改: {st_proc.stdout.strip()[:200]}"
    return True, ""


def verify_tree_base_clean(tree_base: Path, expected_base_commit: str, lines: list[str]) -> int:
    """校验只读基线树 tree-base 完好、HEAD 与 base_commit 精确相等且无脏文件。"""
    clean, reason = _is_clean_worktree_at(Path(tree_base), expected_base_commit)
    if not clean:
        return fail(lines, f"osmp:基线树被篡改 {reason} (✗R47)", "osmp:基线树被篡改")
    return 0


def _ensure_worktree_at(repo: Path, wt_path: Path, commit: str, reuse_if_clean: bool = True) -> tuple[bool, str]:
    if reuse_if_clean and wt_path.exists():
        clean, _ = _is_clean_worktree_at(wt_path, commit)
        if clean:
            return True, ""
    if wt_path.exists():
        _remove_worktree(repo, wt_path)
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "--detach", str(wt_path), commit],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return False, f"git worktree add 失败: {(proc.stderr or proc.stdout).strip()}"
    return True, ""


def active_feedback_of(change_dir, plan_sha: str) -> dict | None:
    """读取 .osmp/feedback.json；当 items 非空且目标语义哈希与 plan_sha 一致时返回凭证字典。"""
    clean_sha = str(plan_sha or "").strip().lower()
    if not clean_sha:
        return None
    fb_file = Path(change_dir) / ".osmp" / "feedback.json"
    if not fb_file.is_file():
        return None
    try:
        data = json.loads(fb_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    target_sha = str(data.get("target_semantic_sha256") or "").strip().lower()
    items = data.get("items")
    if target_sha != clean_sha or not isinstance(items, list) or len(items) == 0:
        return None
    return data


def _collect_reject_notes(change_dir: Path, plan_sha: str) -> list[dict]:
    """从与当前语义哈希匹配的 .osmp/rulings.json 提取 reject 项的人类批注列表。"""
    rulings_file = Path(change_dir) / ".osmp" / "rulings.json"
    if not rulings_file.is_file():
        return []
    try:
        rdata = json.loads(rulings_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(rdata, dict) or rdata.get("plan_sha256") != plan_sha:
        return []
    collected: list[dict] = []
    for item in rdata.get("rulings") or []:
        if not isinstance(item, dict) or item.get("decision") != "reject":
            continue
        notes = item.get("notes")
        if isinstance(notes, list) and notes:
            collected.append({
                "counterexample_id": str(item.get("counterexample_id") or ""),
                "wo_id": str(item.get("wo_id") or ""),
                "reason": str(item.get("reason") or ""),
                "notes": notes,
            })
    return collected


def sign_v3(change_dir, given_sha: str, given_ack: str, repo_root=None) -> tuple[int, list[str]]:
    """v3 双凭证签字：核对 probe 基线、创建只读 tree-base 并验证 symptom_witness 在基线必红。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    lines: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines

    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        return 1, lines

    head_commit = _git_head(repo)
    probe_file = cdir / ".osmp" / "probe.json"
    probe_data = None
    if probe_file.is_file():
        try:
            probe_data = json.loads(probe_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            probe_data = None

    if not isinstance(probe_data, dict) or not head_commit or probe_data.get("base_commit") != head_commit:
        if fail(
            lines,
            f"osmp:探针脚本失格 缺少或过期的 .osmp/probe.json（请先运行 osmp probe 对齐当前 HEAD={head_commit[:12]}） (✗R46)",
            "osmp:探针脚本失格",
        ) != 0:
            record_attempt(cdir, "sign", False, "; ".join(lines))
            return 1, lines
        return 0, lines

    actual_sha = plan_ir.semantic_hash(plan)
    if (given_sha or "").strip().lower() != actual_sha.lower():
        if os.environ.get("OSMP_DEGRADE", "") != "osmp:签字哈希不符":
            lines.append(f"FAIL osmp:签字哈希不符 传入={(given_sha or '')[:12]} 当前={actual_sha[:12]} [osmp:签字哈希不符]")
            return 1, lines

    expected_ack = plan_ir.review_ack_digest(plan)
    clean_ack = (given_ack or "").strip().lower()
    if not clean_ack or clean_ack != expected_ack.lower():
        if os.environ.get("OSMP_DEGRADE", "") != "osmp:审阅焦点未确认":
            lines.append(f"FAIL osmp:审阅焦点未确认 传入={clean_ack[:12] or '<空>'} [osmp:审阅焦点未确认]")
            return 1, lines

    pending_fb = active_feedback_of(cdir, actual_sha)
    if pending_fb is not None:
        if os.environ.get("OSMP_DEGRADE", "") != "osmp:存在未决批注":
            lines.append(
                f"FAIL osmp:存在未决批注 当前计划快照（{actual_sha[:12]}）仍有 {len(pending_fb['items'])} 条人类原位批注待修订，拒绝签字放行 (✗R42) [osmp:存在未决批注]"
            )
            return 1, lines

    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)
    wt_ok, wt_err = _ensure_worktree_at(repo, dirs["tree_base"], head_commit, reuse_if_clean=True)
    if not wt_ok:
        if fail(lines, f"osmp:基线树被篡改 无法建立 tree-base worktree: {wt_err} (✗R47)", "osmp:基线树被篡改") != 0:
            record_attempt(cdir, "sign", False, "; ".join(lines))
            return 1, lines
        return 0, lines

    sym_script = _find_harness_script(dirs["harness"], "symptom_witness")
    sym_rc = 1
    if sym_script is None:
        if fail(
            lines,
            f"osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — 缺失 {dirs['harness'] / 'symptom_witness'} (✗R46)",
            "osmp:双树症状未闭合",
        ) != 0:
            record_attempt(cdir, "sign", False, "; ".join(lines))
            return 1, lines
        return 0, lines

    is_fake, fake_reason = _is_fake_noop_script(sym_script)
    if is_fake:
        if fail(
            lines,
            f"osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — symptom_witness 为假脚本: {fake_reason} (✗R46)",
            "osmp:双树症状未闭合",
        ) != 0:
            record_attempt(cdir, "sign", False, "; ".join(lines))
            return 1, lines
        return 0, lines

    tree_base_proj = _worktree_project_root(dirs["tree_base"], repo)
    sym_rc, sym_out, sym_err = run_harness_script(
        sym_script, ["--repo", str(tree_base_proj)], cwd=tree_base_proj, eph_root=eph_root,
    )
    combined = (sym_out or "") + ("\n" if sym_out and sym_err else "") + (sym_err or "")
    if sym_rc == 0 or not combined.strip():
        if fail(
            lines,
            f"osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — symptom_witness 在 tree-base 必须失败且产生非空输出（exit={sym_rc}, out_len={len(combined.strip())}） (✗R46)",
            "osmp:双树症状未闭合",
        ) != 0:
            record_attempt(cdir, "sign", False, "; ".join(lines))
            return 1, lines
        return 0, lines

    norm_signed_plan = plan_ir.normalize_plan(plan)
    arch_sha = plan_ir.architectural_hash(norm_signed_plan)
    lock_data = {
        "schema_version": 3,
        "change": plan["change"],
        "base_commit": head_commit,
        "semantic_sha256": actual_sha,
        "ack_digest": expected_ack,
        "architectural_sha256": arch_sha,
        "signed_plan_snapshot": norm_signed_plan,
        "probe_sha256": _sha256_file(probe_file),
        "symptom_sha256": _sha256_file(sym_script),
        "base_red_exit_code": sym_rc,
        "signed_at": _utc_now(),
    }
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(osmp_dir / "plan.lock.json", lock_data)
    try:
        export_blind_contract(cdir, repo_root=repo)
    except Exception:
        pass
    record_attempt(cdir, "sign", True, f"sha={actual_sha[:12]}")
    _try_render_html(cdir)
    ok(
        lines,
        f"osmp:已签字锁定(v3) {plan['change']} base={head_commit[:12]} sha={actual_sha[:12]} ack={expected_ack[:12]}",
        "osmp:签字完成",
    )
    return 0, lines


def _atomic_write_json(path: Path, data) -> None:
    """在同一目录写入临时文件后通过 os.replace 原子落盘 JSON。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def export_blind_contract(change_dir: str | Path, repo_root: str | Path | None = None) -> tuple[int, list[str], dict]:
    """仅从计划与锁/探针元数据导出脱敏盲审契约 .osmp/blind_contract.json，严禁读取候选业务源码。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    lines: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc} [osmp:盲审契约导出失败]")
        return 1, lines, {}

    change_name = str(plan.get("change") or _resolve_change_name(cdir))
    osmp_dir = cdir / ".osmp"
    base_commit = ""
    for meta_name in ("plan.lock.json", "probe.json"):
        mp = osmp_dir / meta_name
        if mp.is_file():
            try:
                mobj = json.loads(mp.read_text(encoding="utf-8"))
                if isinstance(mobj, dict) and isinstance(mobj.get("base_commit"), str) and mobj["base_commit"].strip():
                    base_commit = mobj["base_commit"].strip()
                    break
            except (OSError, ValueError):
                continue

    eph_root = ephemeral_root_of(repo, change_name)
    tree_base_dir = str(_worktree_project_root(eph_root / "tree-base", repo))

    symptom = plan.get("symptom") if isinstance(plan.get("symptom"), dict) else {}
    symptom_quotes = [
        {"id": str(q.get("id") or ""), "quote": str(q.get("quote") or "")}
        for q in (symptom.get("user_quotes") or [])
        if isinstance(q, dict)
    ]

    arch = plan.get("architecture") if isinstance(plan.get("architecture"), dict) else {}
    public_ports: list[dict] = []
    for mod in (arch.get("modules") or []):
        if not isinstance(mod, dict):
            continue
        mod_ports = []
        for port in (mod.get("ports") or []):
            if not isinstance(port, dict):
                continue
            mod_ports.append({
                "name": str(port.get("name") or ""),
                "signature": str(port.get("signature") or ""),
                "symbols": [str(s) for s in (port.get("symbols") or []) if isinstance(s, str)],
                "op": str(port.get("op") or ""),
                "breaking": bool(port.get("breaking", False)),
            })
        public_ports.append({
            "module_id": str(mod.get("id") or ""),
            "path_prefix": str(mod.get("path_prefix") or ""),
            "op": str(mod.get("op") or ""),
            "ports": mod_ports,
        })

    contracts_out: list[dict] = []
    forbidden_constraints: list[dict] = []
    for c_item in (plan.get("contracts") or []):
        if not isinstance(c_item, dict):
            continue
        contracts_out.append({
            "id": str(c_item.get("id") or ""),
            "kind": str(c_item.get("kind") or ""),
            "capability": str(c_item.get("capability") or ""),
            "domain": str(c_item.get("domain") or ""),
            "title": str(c_item.get("title") or ""),
            "when": str(c_item.get("when") or ""),
            "then": str(c_item.get("then") or ""),
            "require": str(c_item.get("require") or ""),
            "forbid": str(c_item.get("forbid") or ""),
        })
        forbid_val = str(c_item.get("forbid") or "").strip()
        if forbid_val and forbid_val != "-":
            forbidden_constraints.append({
                "source": "contract",
                "id": str(c_item.get("id") or ""),
                "constraint": forbid_val,
            })

    for edge in (arch.get("forbidden_edges") or []):
        forbidden_constraints.append({
            "source": "architecture.forbidden_edges",
            "constraint": copy.deepcopy(edge),
        })
    for dom in (plan.get("domains") or []):
        if not isinstance(dom, dict):
            continue
        dom_forb = str(dom.get("forbidden") or "").strip()
        if dom_forb and dom_forb != "-":
            forbidden_constraints.append({
                "source": "domain",
                "id": str(dom.get("id") or ""),
                "constraint": dom_forb,
            })

    raw_sms: list = []
    core_logic = plan.get("core_logic") if isinstance(plan.get("core_logic"), dict) else {}
    if isinstance(core_logic.get("state_machines"), list):
        raw_sms.extend(core_logic["state_machines"])
    if isinstance(plan.get("state_machine"), dict):
        raw_sms.append(plan["state_machine"])
    elif isinstance(plan.get("state_machine"), list):
        raw_sms.extend(plan["state_machine"])
    if isinstance(arch.get("state_machine"), dict):
        raw_sms.append(arch["state_machine"])
    state_machine_checklist: list[dict] = []
    for sm in raw_sms:
        if not isinstance(sm, dict):
            continue
        transitions = []
        for tr in (sm.get("transitions") or []):
            if not isinstance(tr, dict):
                continue
            transitions.append({
                "id": str(tr.get("id") or ""),
                "from_state": str(tr.get("from_state") or tr.get("from") or ""),
                "to_state": str(tr.get("to_state") or tr.get("to") or ""),
                "event": str(tr.get("event") or ""),
                "guard": str(tr.get("guard") or ""),
            })
        state_machine_checklist.append({
            "id": str(sm.get("id") or ""),
            "title": str(sm.get("title") or ""),
            "states": [str(s) for s in (sm.get("states") or [])],
            "invariants": [str(inv) for inv in (sm.get("invariants") or [])],
            "transitions": transitions,
        })

    payload: dict = {
        "schema_version": 1,
        "change": change_name,
        "base_commit": base_commit,
        "tree_base_dir": tree_base_dir,
        "symptom_quotes": symptom_quotes,
        "public_ports": public_ports,
        "expected_breaks": copy.deepcopy(plan.get("expected_breaks") or []),
        "applicable_scenarios": [str(s) for s in (plan.get("applicable_scenarios") or [])],
        "contracts": contracts_out,
        "state_machine_checklist": state_machine_checklist,
        "forbidden_constraints": forbidden_constraints,
    }
    mb = plan_ir.plan_model_binding_of(plan)
    if isinstance(mb, dict):
        payload["model_binding_summary"] = {
            "base_revision": str(mb.get("base_revision") or ""),
            "selected_candidate": str(mb.get("selected_candidate") or ""),
            "target_revision": str(mb.get("target_revision") or ""),
            "high_level_decisions": [
                {
                    "id": str(d.get("id") or ""),
                    "title": str(d.get("title") or ""),
                    "choice": str(d.get("choice") or ""),
                }
                for d in (mb.get("high_level_decisions") or [])
                if isinstance(d, dict)
            ],
        }

    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    leak_markers = ("@@ -", "+++ b/", "--- a/", "diff --git ")
    found_leaks = [mk for mk in leak_markers if mk in serialized]
    if found_leaks:
        fail(
            lines,
            f"osmp:盲对抗视野泄露 盲审契约导出检测到疑似 diff/源码标记 ({', '.join(found_leaks)}) (✗R47)",
            "osmp:盲对抗视野泄露",
        )
        return 1, lines, {}

    out_path = osmp_dir / "blind_contract.json"
    _atomic_write_json(out_path, payload)
    ok(lines, f"osmp:盲审脱敏契约已导出 {out_path}", "osmp:盲审契约导出完成")
    return 0, lines, payload


def _load_candidate_plan_arg(cdir: Path, candidate_plan_or_path) -> tuple[dict | None, bool, str]:
    """加载 amend_leaves_v3 传入的候选计划，返回 (plan_dict, needs_writeback, err)。"""
    if candidate_plan_or_path is None:
        try:
            return plan_ir.load_plan(str(cdir)), False, ""
        except Exception as exc:
            return None, False, f"加载当前计划失败: {exc}"
    if isinstance(candidate_plan_or_path, dict):
        return copy.deepcopy(candidate_plan_or_path), True, ""
    cand_path = Path(candidate_plan_or_path).resolve()
    try:
        if cand_path.is_dir():
            plan_obj = plan_ir.load_plan(str(cand_path))
            return plan_obj, cand_path != cdir.resolve(), ""
        if cand_path.suffix.lower() in (".yaml", ".yml"):
            plan_obj = plan_ir.safe_load_yaml(cand_path.read_text(encoding="utf-8"))
        else:
            plan_obj = json.loads(cand_path.read_text(encoding="utf-8"))
        if not isinstance(plan_obj, dict):
            return None, False, "候选计划根结构必须为 JSON/YAML 对象"
        is_same_file = cand_path == (cdir / "plan.json").resolve()
        return plan_obj, not is_same_file, ""
    except Exception as exc:
        return None, False, f"加载候选计划失败 ({cand_path}): {exc}"


def amend_leaves_v3(
    change_dir: str | Path,
    candidate_plan_or_path: dict | str | Path | None = None,
    repo_root: str | Path | None = None,
) -> tuple[int, list[str]]:
    """模块内叶写面免重签事务修订：强验高层架构哈希恒等与模块前缀边界，刷新锁并精准失效受影响叶凭据。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    lines: list[str] = []

    lock_file = cdir / ".osmp" / "plan.lock.json"
    if not lock_file.is_file():
        lines.append("FAIL osmp:变更未签核 缺失 .osmp/plan.lock.json，无法执行模块内叶修订，请先走 osmp review 人类签核 (✗R18) [osmp:变更未签核]")
        return 1, lines

    try:
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        lines.append(f"FAIL osmp:锁文件损坏 .osmp/plan.lock.json 解析失败: {exc} (✗R17) [osmp:锁文件损坏]")
        return 1, lines

    locked_sha = str(lock.get("semantic_sha256") or "").strip()
    if not isinstance(lock, dict) or not locked_sha or not str(lock.get("base_commit") or "").strip():
        lines.append("FAIL osmp:锁文件失格 plan.lock.json 缺少 semantic_sha256 或 base_commit，请走 osmp review 重签 (✗R18) [osmp:锁文件失格]")
        return 1, lines

    candidate_plan, needs_writeback, load_err = _load_candidate_plan_arg(cdir, candidate_plan_or_path)
    if candidate_plan is None:
        lines.append(f"FAIL osmp:计划加载失败 {load_err} (✗R18) [osmp:计划加载失败]")
        return 1, lines

    signed_plan = lock.get("signed_plan_snapshot") if isinstance(lock.get("signed_plan_snapshot"), dict) else None
    if signed_plan is None:
        # 兼容无快照旧锁：仅当外部传入候选计划且磁盘现行 plan.json 哈希与锁完全匹配时方可用作基准
        if candidate_plan_or_path is not None and needs_writeback:
            try:
                disk_plan = plan_ir.load_plan(str(cdir))
                if plan_ir.semantic_hash(disk_plan) == locked_sha:
                    signed_plan = disk_plan
            except Exception:
                signed_plan = None
    if signed_plan is None:
        lines.append(
            "FAIL osmp:架构锁缺少基准快照 旧锁不含 signed_plan_snapshot 且现行 plan.json 与锁哈希不符，禁止免重签修订，请走 osmp review 人类重签 (✗R18) [osmp:架构锁缺少基准快照]"
        )
        return 1, lines

    locked_arch_sha = str(lock.get("architectural_sha256") or "").strip()
    computed_signed_arch_sha = plan_ir.architectural_hash(signed_plan)
    if locked_arch_sha and locked_arch_sha != computed_signed_arch_sha:
        lines.append(
            f"FAIL osmp:架构锁被篡改 锁中 architectural_sha256 ({locked_arch_sha[:12]}) 与快照 ({computed_signed_arch_sha[:12]}) 不符，请走 osmp review 人类重签 (✗R17) [osmp:架构锁被篡改]"
        )
        return 1, lines

    ok_amend, a_lines, report = plan_ir.validate_leaf_amendment(
        signed_plan,
        candidate_plan,
        repo_root=repo,
        change_dir=cdir,
    )
    if not ok_amend:
        reason = str((report or {}).get("reason") or "amendment_rejected")
        tag = "R17" if reason == "touches_outside_signed_modules" else "R18"
        lines.extend(a_lines)
        lines.append(
            f"FAIL osmp:免重签叶修订被拒 reason={reason}，请走 osmp review 人类重签 (✗{tag}) [osmp:免重签叶修订被拒]"
        )
        return 1, lines

    v_rc, v_lines = plan_ir.validate_plan(candidate_plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        return 1, lines

    if needs_writeback:
        _atomic_write_json(cdir / "plan.json", candidate_plan)

    norm_cand = plan_ir.normalize_plan(candidate_plan)
    new_leaf_touches: dict[str, set[str]] = {}
    for dom in norm_cand.get("domains") or []:
        if not isinstance(dom, dict) or not dom.get("id"):
            continue
        did = str(dom["id"])
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict) or not leaf.get("id"):
                continue
            fid = f"{did}#{leaf['id']}"
            new_leaf_touches[fid] = {
                _norm_rel(t) for t in (leaf.get("touches") or []) if isinstance(t, str) and _norm_rel(t)
            }

    affected_leaf_ids = set(report.get("affected_leaf_ids") or ())
    proven_dir = cdir / ".osmp" / "proven"
    invalidated_orders: list[str] = []
    preserved_orders: list[str] = []
    ts_tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = cdir / ".osmp" / "proven_backup" / ts_tag

    if proven_dir.is_dir():
        for pf in sorted(proven_dir.glob("*.json")):
            try:
                rec = json.loads(pf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                rec = {}
            wo_id = str(rec.get("wo_id") or pf.stem)
            rec_leaves = {str(x).strip() for x in (rec.get("leaves") or ()) if isinstance(x, str) and x.strip()}
            rec_touches = {_norm_rel(t) for t in (rec.get("touches") or ()) if isinstance(t, str) and _norm_rel(t)}
            should_invalidate = bool(rec_leaves & affected_leaf_ids)
            if not should_invalidate:
                if not rec_leaves or any(lf not in new_leaf_touches for lf in rec_leaves):
                    should_invalidate = True
                else:
                    expected_union: set[str] = set()
                    for lf in rec_leaves:
                        expected_union.update(new_leaf_touches[lf])
                    if rec_touches != expected_union:
                        should_invalidate = True
            if should_invalidate:
                backup_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(pf), str(backup_dir / pf.name))
                invalidated_orders.append(wo_id)
            else:
                preserved_orders.append(wo_id)

    amended_at = _utc_now()
    history_entry = {
        "amended_at": amended_at,
        "old_semantic_sha256": str(report.get("old_semantic_sha256") or locked_sha),
        "new_semantic_sha256": str(report["new_semantic_sha256"]),
        "architectural_sha256": str(report["architectural_sha256"]),
        "affected_leaf_ids": sorted(affected_leaf_ids),
        "added_touches": list(report.get("added_touches") or []),
        "removed_touches": list(report.get("removed_touches") or []),
        "invalidated_orders": invalidated_orders,
        "preserved_orders": preserved_orders,
    }
    history = list(lock.get("amendment_history") or [])
    history.append(history_entry)

    updated_lock = dict(lock)
    updated_lock["semantic_sha256"] = report["new_semantic_sha256"]
    updated_lock["ack_digest"] = report["new_ack_digest"]
    updated_lock["architectural_sha256"] = report["architectural_sha256"]
    updated_lock["signed_plan_snapshot"] = norm_cand
    updated_lock["amended_at"] = amended_at
    updated_lock["amendment_history"] = history
    _atomic_write_json(lock_file, updated_lock)

    ledger_path = cdir / ".osmp" / "amendment_ledger.jsonl"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as lfh:
        lfh.write(json.dumps(history_entry, ensure_ascii=False, sort_keys=True) + "\n")

    try:
        export_blind_contract(cdir, repo_root=repo)
    except Exception:
        pass
    _try_render_html(cdir)
    ok(
        lines,
        (
            f"osmp:模块内叶修订完成 old_sha={history_entry['old_semantic_sha256'][:12]} "
            f"new_sha={history_entry['new_semantic_sha256'][:12]} "
            f"arch_sha={history_entry['architectural_sha256'][:12]} "
            f"invalidated={len(invalidated_orders)} preserved={len(preserved_orders)}"
        ),
        "osmp:叶修订完成",
    )
    return 0, lines


def _verify_proven_write_surface_closure(
    cdir: Path,
    plan: dict,
    repo: Path,
    base_commit: str,
    *,
    rel_cdir: str = "",
    allow_extra_files: set[str] | None = None,
    strict_unhashed_touches: bool = False,
    harness_dir: Path | None = None,
) -> tuple[int, list[str], dict[str, dict], set[str]]:
    """核验已证叶完备性、已证收据 file_hashes 实时一致性及候选树脏文件写面闭合（✗R17）。"""
    lines: list[str] = []
    all_leaf_ids = set(plan_ir.leaf_graph(plan).keys())
    proven_orders = proven_orders_v3(cdir)
    proven_set = proven_leaves_v3(cdir)
    if not all_leaf_ids.issubset(proven_set):
        missing = sorted(all_leaf_ids - proven_set)
        fail(
            lines,
            f"osmp:沙箱写面越界 尚有未证叶工单 {', '.join(missing)}，禁止继续 (✗R17)",
            "osmp:沙箱写面越界",
        )
        return 1, lines, proven_orders, proven_set

    allow_extra = {_norm_rel(p) for p in (allow_extra_files or set()) if _norm_rel(p)}
    tampered = 0
    for wo_id in sorted(proven_orders.keys()):
        rec = proven_orders[wo_id]
        fhashes = rec.get("file_hashes")
        has_fhashes = isinstance(fhashes, dict) and bool(fhashes)
        if harness_dir is not None:
            verify_scripts = _resolve_wo_verify_scripts(harness_dir, wo_id, list(rec.get("leaves") or []))
            rec_vsha = str(rec.get("verify_sha256") or "").strip()
            cur_vsha = _compute_verify_scripts_digest(verify_scripts)
            must_have_vsha = bool(rec_vsha) or (rec.get("schema_version") == 3 and has_fhashes)
            if must_have_vsha and (not verify_scripts or not rec_vsha or cur_vsha != rec_vsha):
                tampered += fail(
                    lines,
                    f"osmp:沙箱写面越界 已证工单 {wo_id} 验证脚本聚合摘要已漂移 "
                    f"(recorded={rec_vsha[:12] or 'missing'}, current={cur_vsha[:12] or 'missing'})，"
                    f"请运行 osmp reopen --order {wo_id} 复验后重跑 (✗R17)",
                    "osmp:沙箱写面越界",
                )
        if not has_fhashes:
            continue
        for raw_rel, expected_hash in sorted(fhashes.items()):
            rel = _norm_rel(str(raw_rel))
            if not rel or rel in allow_extra:
                continue
            cur_hash = _file_hash_or_absent(repo / rel)
            if cur_hash != str(expected_hash):
                tampered += fail(
                    lines,
                    f"osmp:沙箱写面越界 已证工单 {wo_id} 文件 {rel} 交单后被修改或删除，请运行 osmp reopen --order {wo_id} 或重跑 osmp done (✗R17)",
                    "osmp:沙箱写面越界",
                )

    has_real_v3_receipt = any(
        (isinstance(rec.get("file_hashes"), dict) and bool(rec.get("file_hashes")))
        or rec.get("schema_version") == 3
        for rec in proven_orders.values()
    )
    if strict_unhashed_touches or has_real_v3_receipt:
        all_touches: list[str] = []
        seen_touches: set[str] = set()
        for wo_id in sorted(proven_orders.keys()):
            for raw_t in (proven_orders[wo_id].get("touches") or []):
                nt = _norm_rel(str(raw_t))
                if nt and nt not in seen_touches:
                    seen_touches.add(nt)
                    all_touches.append(nt)

        changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)
        for rel in changed:
            if rel in allow_extra or _is_model_publish_internal_rel(rel):
                continue
            if not _matches_whitelist(rel, all_touches):
                tampered += fail(
                    lines,
                    f"osmp:沙箱写面越界 候选树存在未授权改动文件 {rel}（不在任何已证工单 touches 并集内） (✗R17)",
                    "osmp:沙箱写面越界",
                )

    return (1 if tampered else 0), lines, proven_orders, proven_set


# ---------------------------------------------------------------------------
# 4. 候选树变更扫描、proven 收据与 done_v3
# ---------------------------------------------------------------------------

def _is_model_publish_internal_rel(rel: str) -> bool:
    norm = _norm_rel(rel)
    if norm in (
        model_fold.PUBLISH_JOURNAL_REL,
        model_fold.PUBLISH_LOCK_REL,
        model_fold.PUBLISH_LEDGER_REL,
    ):
        return True
    return norm.startswith("openspec/.model-stage-") or norm.startswith("openspec/.model-backup-")


def _collect_budget_artifact_exempt_paths(repo: Path, rel_cdir: str = "", plan: dict | None = None) -> tuple[set[str], set[str]]:
    """收集有效 product_budgets 声明的构建产物精确路径与专用临时前缀（如 .osmp-bin），免受候选树变更扫描干扰。"""
    exact: set[str] = set()
    prefixes: set[str] = set()
    eff_plan = plan
    if eff_plan is None and rel_cdir:
        cpath = repo / rel_cdir
        if cpath.is_dir() and ((cpath / "plan.json").is_file() or (cpath / "plan.yaml").is_file() or (cpath / "plan.yml").is_file()):
            try:
                eff_plan = plan_ir.load_plan(str(cpath))
            except Exception:
                eff_plan = None
    eff_cs = None
    if isinstance(eff_plan, dict):
        try:
            eff_cs = plan_ir.resolve_effective_core_suite(eff_plan, repo_root=repo)
        except Exception:
            eff_cs = None
    if eff_cs is None:
        topo_p = repo / "openspec" / "topology.json"
        if topo_p.is_file():
            try:
                topo = json.loads(topo_p.read_text(encoding="utf-8"))
                if isinstance(topo, dict) and isinstance(topo.get("core_suite"), dict):
                    eff_cs = topo["core_suite"]
            except (OSError, ValueError):
                eff_cs = None
    budgets = (eff_cs.get("product_budgets") or []) if isinstance(eff_cs, dict) else []
    for b in budgets:
        if not isinstance(b, dict):
            continue
        ap = _norm_rel(str(b.get("artifact_path") or ""))
        if not ap:
            continue
        exact.add(ap)
        top = ap.split("/", 1)[0]
        if top == ".osmp-bin":
            prefixes.add(top)
    return exact, prefixes


def _is_budget_artifact_exempt(rel: str, exact: set[str], prefixes: set[str]) -> bool:
    if rel in exact:
        return True
    for pref in prefixes:
        if rel == pref or rel.startswith(pref + "/"):
            return True
    return False


def _candidate_changed_files(repo: Path, base_commit: str, rel_cdir: str = "") -> list[str]:
    changed: set[str] = set()
    diff_proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotePath=false", "diff", "--relative", "--name-only", base_commit],
        capture_output=True, text=True,
    )
    if diff_proc.returncode == 0:
        for raw in diff_proc.stdout.splitlines():
            rel = _norm_rel(raw.strip().strip('"'))
            if rel:
                changed.add(rel)
    untracked_proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard"],
        capture_output=True, text=True,
    )
    if untracked_proc.returncode == 0:
        for raw in untracked_proc.stdout.splitlines():
            rel = _norm_rel(raw.strip().strip('"'))
            if rel:
                changed.add(rel)

    budget_exact, budget_prefixes = _collect_budget_artifact_exempt_paths(repo, rel_cdir=rel_cdir)
    filtered = []
    for rel in sorted(changed):
        if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
            continue
        if _is_model_publish_internal_rel(rel):
            continue
        if _is_budget_artifact_exempt(rel, budget_exact, budget_prefixes):
            continue
        if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
            continue
        filtered.append(rel)
    return filtered


def _check_resident_test_files(changed_files: list[str], plan: dict, lines: list[str], repo: Path = None) -> int:
    eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
    bad = 0
    if repo is not None and eff_cs is not None and eff_cs.get("op") not in ("modify", "remove"):
        repo_path = Path(repo)
        for rel in changed_files:
            if plan_ir.is_core_suite_case_path(rel, eff_cs) and not (repo_path / rel).exists():
                bad += fail(
                    lines,
                    f"osmp:候选树驻留测试 禁止在未声明 core_suite modify/remove 时删除常驻核心用例文件 {rel} (✗R45)",
                    "osmp:候选树驻留测试",
                )
    if plan.get("allow_test_touches", False):
        return bad
    for rel in changed_files:
        if _is_test_file(rel) and not plan_ir.is_core_suite_case_path(rel, eff_cs):
            bad += fail(
                lines,
                f"osmp:候选树驻留测试 禁止在候选生产树新增或修改测试文件 {rel}（请写入仓外 harness/） (✗R45)",
                "osmp:候选树驻留测试",
            )
    return bad


def proven_orders_v3(change_dir: Path) -> dict[str, dict]:
    """读取 .osmp/proven/*.json 全部已证工单收据。"""
    pdir = Path(change_dir) / ".osmp" / "proven"
    if not pdir.is_dir():
        return {}
    orders: dict[str, dict] = {}
    for fp in sorted(pdir.glob("*.json")):
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("wo_id"):
            orders[str(data["wo_id"])] = data
    return orders


def proven_leaves_v3(change_dir: Path) -> set[str]:
    """从 .osmp/proven/*.json 聚合已证叶子集合。"""
    leaves: set[str] = set()
    for data in proven_orders_v3(change_dir).values():
        for lid in data.get("leaves") or []:
            if isinstance(lid, str) and lid.strip():
                leaves.add(lid.strip())
    return leaves


def compute_cand_tree_sha256(repo: Path, base_commit: str, exclude_rel_cdir: str = "") -> str:
    """对候选树相对 base_commit 的全部生产文件状态计算确定性 SHA-256（委托 plan_ir 同源计算）。"""
    return plan_ir.compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=exclude_rel_cdir)


def _resolve_wo_verify_scripts(harness_dir: Path, order_id: str, leaves: list[str]) -> list[Path]:
    for cand_stem in (f"wo_{order_id}_verify", f"wo_{_sanitize_wo_token(order_id)}_verify"):
        found = _find_harness_script(harness_dir, cand_stem)
        if found is not None:
            return [found]
    if leaves:
        per_leaf = []
        for fid in leaves:
            found = None
            for stem in (f"wo_{_sanitize_wo_token(fid)}_verify", f"wo_{fid}_verify"):
                found = _find_harness_script(harness_dir, stem)
                if found is not None:
                    break
            if found is None:
                return []
            per_leaf.append(found)
        return per_leaf
    return []


def _compute_verify_scripts_digest(verify_scripts: list[Path]) -> str:
    """对工单验证脚本列表计算确定性聚合 SHA-256 摘要（与 proven 收据 verify_sha256 同源）。"""
    if not verify_scripts:
        return ""
    vh = hashlib.sha256()
    for vscript in verify_scripts:
        vh.update(_sha256_file(vscript).encode("ascii"))
    return vh.hexdigest()


_COMPILED_PROJECT_MARKERS = (
    "go.mod",
    "Cargo.toml",
    "CMakeLists.txt",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "Package.swift",
    "meson.build",
)


def _is_compiled_project_repo(repo: Path | None) -> bool:
    if repo is None:
        return False
    rp = Path(repo)
    return any((rp / marker).is_file() for marker in _COMPILED_PROJECT_MARKERS)


def _resolve_wo_verify_budget_sec(repo: Path | None = None) -> float:
    raw = os.environ.get("OSMP_WO_VERIFY_MAX_SEC", "").strip()
    if raw:
        try:
            val = float(raw)
            if math.isfinite(val) and val > 0:
                return val
        except ValueError:
            pass
    if _is_compiled_project_repo(repo):
        return DEFAULT_WO_VERIFY_COMPILED_MAX_SEC
    return DEFAULT_WO_VERIFY_MAX_SEC


def _resolve_core_suite_budget_sec() -> float:
    raw = os.environ.get("OSMP_CORE_SUITE_MAX_SEC", "").strip()
    if raw:
        try:
            val = float(raw)
            if math.isfinite(val) and val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_CORE_SUITE_MAX_SEC


def _resolve_min_mutation_kill_rate(plan: dict, eff_cs: dict | None) -> float:
    def _valid_rate(raw) -> float | None:
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            val = float(raw)
            if math.isfinite(val) and 0.0 < val <= 1.0:
                return val
        return None

    raw_cs = plan.get("core_suite") if isinstance(plan, dict) else None
    if isinstance(raw_cs, dict):
        rate = _valid_rate(raw_cs.get("min_mutation_kill_rate"))
        if rate is not None:
            return rate
    if isinstance(plan, dict):
        rate = _valid_rate(plan.get("min_mutation_kill_rate"))
        if rate is not None:
            return rate
    raw_env = os.environ.get("OSMP_MIN_MUTATION_KILL_RATE", "").strip()
    if raw_env:
        try:
            rate = _valid_rate(float(raw_env))
            if rate is not None:
                return rate
        except ValueError:
            pass
    if isinstance(eff_cs, dict):
        rate = _valid_rate(eff_cs.get("min_mutation_kill_rate"))
        if rate is not None:
            return rate
    return DEFAULT_MIN_MUTATION_KILL_RATE


def _resolve_effective_policy(plan: dict, eff_cs: dict | None, repo: Path | None = None) -> dict:
    base_cs = None
    if repo is not None:
        topo_file = Path(repo) / "openspec" / "topology.json"
        if topo_file.is_file():
            try:
                tdata = json.loads(topo_file.read_text(encoding="utf-8"))
                if isinstance(tdata, dict) and isinstance(tdata.get("core_suite"), dict):
                    base_cs = tdata["core_suite"]
            except (OSError, ValueError):
                base_cs = None
    raw_cs = plan.get("core_suite") if isinstance(plan, dict) else None
    removed = isinstance(raw_cs, dict) and str(raw_cs.get("op") or "").strip() == "remove"
    sources = (eff_cs, raw_cs, plan) if removed else (eff_cs, raw_cs, plan, base_cs)

    def _pick_list(key: str) -> list:
        for src in sources:
            if isinstance(src, dict) and key in src and src[key] is not None:
                val = src[key]
                return list(val) if isinstance(val, list) else []
        return []

    budgets = list(eff_cs.get("product_budgets") or []) if isinstance(eff_cs, dict) else []
    return {
        "min_mutation_kill_rate": _resolve_min_mutation_kill_rate(plan, eff_cs),
        "critical_ports": [str(x).strip() for x in _pick_list("critical_ports") if str(x).strip()],
        "applicable_scenarios": [str(x).strip() for x in _pick_list("applicable_scenarios") if str(x).strip()],
        "product_budgets": budgets,
    }


def _compute_policy_fingerprint(policy: dict) -> str:
    payload = {
        "taxonomy_version": SYNTH_VERDICT_TAXONOMY_VERSION,
        "policy": policy,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _run_core_suite_command(
    runner_command: str,
    repo: Path,
    eph_root: Path,
    timeout: float = None,
) -> tuple[int, str, str, float]:
    """在候选树以独立预算实跑 core_suite.runner_command，返回 (rc, stdout, stderr, elapsed_sec)。"""
    budget = timeout if (timeout is not None and timeout > 0) else _resolve_core_suite_budget_sec()
    cmd_str = str(runner_command or "").strip()
    if not cmd_str:
        return 126, "", "empty core_suite runner_command", 0.0
    if any(tok in cmd_str for tok in ("&&", "||", ";", "|", ">", "<", "$", "\n", "`")):
        argv = ["/bin/sh", "-c", cmd_str]
    else:
        try:
            argv = shlex.split(cmd_str)
        except ValueError as exc:
            return 126, "", f"invalid core_suite runner_command: {exc}", 0.0
        if not argv:
            return 126, "", "empty core_suite runner_command", 0.0
    env = sandbox_env(eph_root, {"OSMP_REPO": str(repo), "OSMP_EPHEMERAL_DIR": str(eph_root)})
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(repo),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=(os.name != "nt"),
        )
        try:
            out, err = proc.communicate(timeout=budget)
        except subprocess.TimeoutExpired as exc:
            out_raw = exc.stdout
            if isinstance(out_raw, bytes):
                out_so_far = out_raw.decode("utf-8", errors="replace")
            else:
                out_so_far = out_raw or ""
            if os.name != "nt":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        proc.kill()
                    except OSError:
                        pass
            else:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                drain_out, _ = proc.communicate(timeout=2)
                if not out_so_far and drain_out:
                    out_so_far = drain_out
            except Exception:
                pass
            return 124, out_so_far, f"TIMEOUT after {budget}s running core_suite: {cmd_str}", time.monotonic() - t0
        return proc.returncode, out, err, time.monotonic() - t0
    except OSError as exc:
        return 126, "", f"EXEC_ERROR running core_suite: {exc}", time.monotonic() - t0


def _merged_proven_file_hashes(proven_orders: dict[str, dict], exclude_wo: str = "") -> dict[str, str]:
    ordered = sorted(
        (v for k, v in proven_orders.items() if k != exclude_wo),
        key=lambda d: (str(d.get("proven_at", "")), str(d.get("wo_id", ""))),
    )
    merged: dict[str, str] = {}
    for item in ordered:
        fhashes = item.get("file_hashes")
        if isinstance(fhashes, dict):
            for rel, digest in fhashes.items():
                merged[_norm_rel(rel)] = str(digest)
    return merged


def _reopen_preserved_hashes_path(cdir: Path) -> Path:
    return Path(cdir) / ".osmp" / "reopen_preserved_hashes.json"


def _load_reopen_preserved_hashes(cdir: Path) -> dict[str, dict]:
    p = _reopen_preserved_hashes_path(cdir)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    files = data.get("files") if isinstance(data.get("files"), dict) else data
    out: dict[str, dict] = {}
    for rel, info in files.items():
        norm = _norm_rel(str(rel))
        if not norm:
            continue
        if isinstance(info, str):
            out[norm] = {"hash": info, "owner_wo": ""}
        elif isinstance(info, dict) and isinstance(info.get("hash"), str):
            out[norm] = {"hash": info["hash"], "owner_wo": str(info.get("owner_wo") or "")}
    return out


def _save_reopen_preserved_hashes(cdir: Path, mapping: dict[str, dict]) -> None:
    p = _reopen_preserved_hashes_path(cdir)
    if not mapping:
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "updated_at": _utc_now(),
        "files": dict(sorted(mapping.items())),
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _mtime_guard_path(eph_root: Path) -> Path:
    return Path(eph_root) / "cache" / "mtime_guard.json"


def _load_mtime_guard(eph_root: Path) -> dict:
    p = _mtime_guard_path(eph_root)
    if not p.is_file():
        return {"files": {}, "watermark_ns": 0}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"files": {}, "watermark_ns": 0}
    if not isinstance(data, dict):
        return {"files": {}, "watermark_ns": 0}
    files = data.get("files") if isinstance(data.get("files"), dict) else {}
    wm = int(data.get("watermark_ns") or 0)
    return {"files": dict(files), "watermark_ns": wm}


def _save_mtime_guard(eph_root: Path, state: dict) -> None:
    p = _mtime_guard_path(eph_root)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError:
        pass


def _guard_and_refresh_stale_mtimes(
    repo: Path,
    eph_root: Path,
    tracked_rels: list[str],
    focus_rels: set[str],
    bump_watermark: bool = False,
) -> list[str]:
    """检测内容变更但 mtime 未前进（如 cp -p / stash 还原）的文件并单调抬升 mtime，防增量构建复用旧二进制。"""
    state = _load_mtime_guard(eph_root)
    files_map: dict = state["files"]
    watermark_ns = int(state.get("watermark_ns") or 0)
    refreshed: list[str] = []

    for rel in sorted(set(_norm_rel(r) for r in tracked_rels if _norm_rel(r))):
        fp = repo / rel
        if not fp.is_file():
            files_map.pop(rel, None)
            continue
        try:
            st = fp.stat()
            cur_mtime_ns = int(st.st_mtime_ns)
            cur_sha = _file_hash_or_absent(fp)
        except OSError:
            continue

        prev = files_map.get(rel)
        needs_bump = False
        target_floor_ns = 0
        if rel in focus_rels:
            if isinstance(prev, dict):
                prev_sha = str(prev.get("sha256") or "")
                prev_mtime_ns = int(prev.get("mtime_ns") or 0)
                if prev_sha and prev_sha != cur_sha and cur_mtime_ns <= prev_mtime_ns:
                    needs_bump = True
                    target_floor_ns = max(prev_mtime_ns, watermark_ns)
                elif watermark_ns > 0 and cur_mtime_ns < watermark_ns and prev_sha != cur_sha:
                    needs_bump = True
                    target_floor_ns = watermark_ns
            elif watermark_ns > 0 and cur_mtime_ns < watermark_ns:
                needs_bump = True
                target_floor_ns = watermark_ns

        if needs_bump:
            try:
                now_ns = time.time_ns()
                new_ns = max(now_ns, cur_mtime_ns + 1_000_000_000, target_floor_ns + 1_000_000_000)
                os.utime(fp, ns=(new_ns, new_ns))
                cur_mtime_ns = int(fp.stat().st_mtime_ns)
                refreshed.append(rel)
            except OSError:
                pass

        files_map[rel] = {
            "sha256": cur_sha,
            "mtime_ns": max(cur_mtime_ns, int(prev.get("mtime_ns") or 0) if isinstance(prev, dict) else 0),
        }

    if bump_watermark:
        watermark_ns = max(watermark_ns, time.time_ns())
    state["files"] = files_map
    state["watermark_ns"] = watermark_ns
    _save_mtime_guard(eph_root, state)
    return refreshed


def done_v3(change_dir, order_id: str, repo_root=None) -> tuple[int, list[str], str]:
    """v3 沙箱工单交单围栏：核基线、防测试驻留、防越界与哈希漂移、探针防呆、mtime 护栏、冷编译宽限重测并写 proven 收据。"""
    import logical_view  # lazy import to avoid circular dependency

    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines, "\n".join(lines) + "\n"

    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if lock_info["status"] != "SIGNED" or not lock_file.is_file():
        lines.append(f"FAIL osmp:变更未处于有效签字态 ({lock_info['status']})")
        return 1, lines, "\n".join(lines) + "\n"

    lock = json.loads(lock_file.read_text(encoding="utf-8"))
    base_commit = str(lock.get("base_commit") or "").strip()
    if not base_commit:
        lines.append("FAIL osmp:plan.lock.json 缺少 v3 base_commit")
        return 1, lines, "\n".join(lines) + "\n"

    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)

    proven_orders = proven_orders_v3(cdir)
    proven_set = proven_leaves_v3(cdir)
    _ = logical_view.compute_work_orders(plan, proven_set=proven_set)
    ready = logical_view.ready_work_orders(plan, proven_set=proven_set)
    wo = next((item for item in ready if item["wo_id"] == order_id), None)
    if wo is None:
        lines.append(f"FAIL osmp:工单 {order_id} 不在当前就绪派发集中")
        return 1, lines, "\n".join(lines) + "\n"

    bad = 0
    bad += verify_tree_base_clean(dirs["tree_base"], base_commit, lines)

    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)
    bad += _check_resident_test_files(changed, plan, lines, repo=repo)

    reopen_frozen = _load_reopen_preserved_hashes(cdir)
    prev_hashes = _merged_proven_file_hashes(proven_orders, exclude_wo=order_id)
    for rel, expected_hash in sorted(prev_hashes.items()):
        if _matches_whitelist(rel, wo["touches"]):
            continue
        cur_hash = _file_hash_or_absent(repo / rel)
        if cur_hash != expected_hash:
            bad += fail(
                lines,
                f"osmp:沙箱写面越界 已证文件 {rel} 哈希发生篡改漂移（不在工单 {order_id} 白名单内） (✗R17)",
                "osmp:沙箱写面越界",
            )

    # 同轮就绪单写面按连通分量互斥，同仓并发时兄弟单未落账的脏文件归其自身交单围栏裁决；
    # 经 osmp reopen --cascade 冻结的下游待重证文件在哈希未漂移时自动放行，篡改仍按 R17 硬拦
    sibling_touches = [rel for item in ready if item["wo_id"] != order_id for rel in item["touches"]]
    for rel in changed:
        cur_hash = _file_hash_or_absent(repo / rel)
        if prev_hashes.get(rel) == cur_hash:
            continue
        if _matches_whitelist(rel, wo["touches"]) or _matches_whitelist(rel, sibling_touches):
            continue
        frozen_info = reopen_frozen.get(rel)
        if frozen_info is not None and frozen_info.get("hash") == cur_hash:
            continue
        bad += fail(
            lines,
            f"osmp:沙箱写面越界 文件 {rel} 不属于工单 {order_id} 或同轮就绪兄弟单白名单 {wo['touches']} (✗R17)",
            "osmp:沙箱写面越界",
        )

    focus_rels = {
        rel for rel in changed if _matches_whitelist(rel, wo["touches"])
    }
    for t in wo["touches"]:
        nt = _norm_rel(t)
        if nt and (repo / nt).is_file():
            focus_rels.add(nt)
    refreshed_mtimes = _guard_and_refresh_stale_mtimes(
        repo, eph_root, tracked_rels=list(set(changed) | focus_rels), focus_rels=focus_rels
    )
    if refreshed_mtimes:
        lines.append(
            f"INFO osmp:mtime保护刷新 检测到内容变化但时间戳未前进，已单调抬升 mtime 防止增量构建复用旧产物: {', '.join(refreshed_mtimes)}"
        )

    verify_scripts = _resolve_wo_verify_scripts(dirs["harness"], order_id, wo["leaves"])
    total_verify_elapsed = 0.0
    if not verify_scripts:
        bad += fail(
            lines,
            f"osmp:探针脚本失格 缺失工单局部验证脚本 harness/wo_{order_id}_verify (✗R46)",
            "osmp:探针脚本失格",
        )
    else:
        budget_sec = _resolve_wo_verify_budget_sec(repo)
        warm_retry_env = os.environ.get("OSMP_WO_VERIFY_WARM_RETRY", "").strip()
        allow_warm_retry = (budget_sec >= 5.0 and warm_retry_env != "0") or warm_retry_env == "1"
        strict_timeout_sec = max(1, int(math.ceil(budget_sec)))
        if allow_warm_retry:
            cold_timeout_sec = (
                max(int(math.ceil(budget_sec * 3.0)), strict_timeout_sec + 30)
                if budget_sec >= 5.0
                else max(5, int(math.ceil(budget_sec * 3.0)))
            )
        else:
            cold_timeout_sec = strict_timeout_sec

        for vscript in verify_scripts:
            hygiene_errs, hygiene_warns = _lint_harness_script_hygiene(vscript, is_verify_script=True)
            for hw in hygiene_warns:
                lines.append(f"WARN osmp:探针脆锚提示 {hw}")
            if hygiene_errs:
                for he in hygiene_errs:
                    bad += fail(lines, f"osmp:探针脚本失格 {he} (✗R46)", "osmp:探针脚本失格")
                continue

            t0 = time.monotonic()
            rc, out, err = run_harness_script(
                vscript,
                ["--repo", str(repo)],
                cwd=repo,
                eph_root=eph_root,
                timeout=cold_timeout_sec,
            )
            elapsed_sec = time.monotonic() - t0
            combined = (out or "") + (err or "")
            if rc == 0 and combined.strip() and elapsed_sec > budget_sec and allow_warm_retry:
                # 首次通过但略超预算（如格式化后冷编译）：立即重测一次热态稳态耗时，真慢测二次仍超标照常阻断
                t1 = time.monotonic()
                rc2, out2, err2 = run_harness_script(
                    vscript,
                    ["--repo", str(repo)],
                    cwd=repo,
                    eph_root=eph_root,
                    timeout=strict_timeout_sec,
                )
                elapsed2 = time.monotonic() - t1
                combined2 = (out2 or "") + (err2 or "")
                if rc2 == 0 and combined2.strip() and elapsed2 <= budget_sec:
                    total_verify_elapsed += elapsed2
                    lines.append(
                        f"INFO osmp:冷编译宽限重测通过 {vscript.name} cold={elapsed_sec:.2f}s warm={elapsed2:.2f}s <= {budget_sec:.2f}s"
                    )
                    continue
                total_verify_elapsed += elapsed2
                bad += fail(
                    lines,
                    f"osmp:探针脚本失格 工单验证脚本 {vscript.name} 耗时超预算 (cold={elapsed_sec:.2f}s, warm={elapsed2:.2f}s > {budget_sec:.2f}s, OSMP_WO_VERIFY_MAX_SEC)：禁止在单工单局部验证中串联全仓慢测 (✗R46)",
                    "osmp:探针脚本失格",
                )
                continue

            total_verify_elapsed += elapsed_sec
            if rc == 124 or elapsed_sec > budget_sec:
                bad += fail(
                    lines,
                    f"osmp:探针脚本失格 工单验证脚本 {vscript.name} 耗时超预算 ({elapsed_sec:.2f}s > {budget_sec:.2f}s, OSMP_WO_VERIFY_MAX_SEC)：禁止在单工单局部验证中串联全仓慢测 (✗R46)",
                    "osmp:探针脚本失格",
                )
            elif rc != 0 or not combined.strip():
                bad += fail(
                    lines,
                    f"osmp:探针脚本失格 工单验证脚本 {vscript.name} 失败或无输出 (exit={rc}): {combined.strip()[:300]} (✗R46)",
                    "osmp:探针脚本失格",
                )

    if bad != 0:
        record_attempt(cdir, f"done:{order_id}", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    file_hashes: dict[str, str] = {}
    for rel in changed:
        if _matches_whitelist(rel, wo["touches"]):
            file_hashes[rel] = _file_hash_or_absent(repo / rel)
    for t in wo["touches"]:
        norm_t = _norm_rel(t)
        if not norm_t:
            continue
        tp = repo / norm_t
        if tp.is_file():
            file_hashes[norm_t] = _file_hash_or_absent(tp)
        elif not tp.exists():
            prefix = norm_t + "/"
            if not any(k.startswith(prefix) for k in file_hashes):
                file_hashes[norm_t] = "__ABSENT__"

    verify_sha = _compute_verify_scripts_digest(verify_scripts)

    proven_dir = cdir / ".osmp" / "proven"
    proven_dir.mkdir(parents=True, exist_ok=True)
    receipt = {
        "schema_version": 3,
        "wo_id": order_id,
        "leaves": list(wo["leaves"]),
        "touches": list(wo["touches"]),
        "file_hashes": dict(sorted(file_hashes.items())),
        "verify_sha256": verify_sha,
        "verify_elapsed_sec": round(total_verify_elapsed, 4),
        "proven_at": _utc_now(),
    }
    (proven_dir / f"{order_id}.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    if reopen_frozen:
        updated_frozen = {
            rel: info
            for rel, info in reopen_frozen.items()
            if info.get("owner_wo") != order_id and not _matches_whitelist(rel, wo["touches"])
        }
        if len(updated_frozen) != len(reopen_frozen):
            _save_reopen_preserved_hashes(cdir, updated_frozen)

    _guard_and_refresh_stale_mtimes(repo, eph_root, tracked_rels=list(file_hashes.keys()), focus_rels=set())

    ce_file = cdir / ".osmp" / "counterexamples.json"
    if ce_file.is_file():
        try:
            ce_old = json.loads(ce_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ce_old = {}
        cur_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
        if ce_old.get("cand_tree_sha256") != cur_sha:
            ce_file.unlink()
            rulings_file = cdir / ".osmp" / "rulings.json"
            if rulings_file.is_file():
                rulings_file.unlink()

    record_attempt(cdir, f"done:{order_id}", True, "proven")
    _try_render_html(cdir)
    ok(lines, f"osmp:工单 {order_id} 沙箱交单通过 ({', '.join(wo['leaves'])})", "osmp:交单通过")
    out_text = "\n".join([
        f"FENCE: PASSED ({order_id})",
        f"LEAVES: {', '.join(wo['leaves'])}",
        *lines,
    ]) + "\n"
    return 0, lines, out_text


def cmd_reopen(
    change_dir,
    order_ids: list[str],
    cascade: bool = False,
    repo_root=None,
) -> tuple[int, list[str], str]:
    """事务化重开已证 v3 工单：按 DAG 拓扑安全回退 proven 收据，级联模式自动冻结下游已证文件哈希免误报 R17。"""
    import logical_view  # lazy import to avoid circular dependency

    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    lines: list[str] = []

    req_ids = [str(x).strip() for x in (order_ids or []) if str(x).strip()]
    if not req_ids:
        fail(lines, "osmp:reopen 必须至少指定一个 --order <WO>", "osmp:工单不可执行")
        return 1, lines, "REOPEN: REJECTED\n" + "\n".join(lines) + "\n"

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines, "REOPEN: REJECTED\n" + "\n".join(lines) + "\n"

    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if lock_info["status"] != "SIGNED" or not lock_file.is_file():
        fail(lines, f"osmp:变更未处于有效签字态 ({lock_info['status']})", "osmp:工单不可执行")
        return 1, lines, "REOPEN: REJECTED\n" + "\n".join(lines) + "\n"

    all_wos = logical_view.compute_work_orders(plan, proven_set=set())
    wo_by_id: dict[str, dict] = {w["wo_id"]: w for w in all_wos}
    leaf_records, leaf_by_id, _ = logical_view._all_leaf_records(plan)
    by_wave: dict[int, list[dict]] = {}
    for rec in leaf_records:
        by_wave.setdefault(rec["wave"], []).append(rec)
    for w_num in sorted(by_wave):
        for cwo in logical_view.group_touch_components(by_wave[w_num], proven_set=set()):
            wo_by_id.setdefault(cwo["wo_id"], cwo)

    proven_orders = proven_orders_v3(cdir)
    proven_dir = cdir / ".osmp" / "proven"
    proven_receipt_paths: dict[str, list[Path]] = {}
    if proven_dir.is_dir():
        for fp in sorted(proven_dir.glob("*.json")):
            wid_key = ""
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    wid_key = str(data.get("wo_id") or "").strip()
            except (OSError, ValueError):
                data = {}
            if wid_key:
                proven_receipt_paths.setdefault(wid_key, []).append(fp)
            if fp.stem and fp.stem != wid_key:
                proven_receipt_paths.setdefault(fp.stem, []).append(fp)

    for p_wid, rec in proven_orders.items():
        rec_leaves = [
            str(lf).strip()
            for lf in (rec.get("leaves") or ())
            if isinstance(lf, str) and str(lf).strip()
        ]
        rec_touches = [str(t) for t in (rec.get("touches") or ()) if isinstance(t, str) and str(t).strip()]
        if not rec_touches and rec_leaves:
            rec_touches = [
                t
                for lf in rec_leaves
                for t in ((leaf_by_id.get(lf) or {}).get("touches") or ())
            ]
        if p_wid not in wo_by_id and rec_leaves:
            wo_by_id[p_wid] = {"wo_id": p_wid, "leaves": rec_leaves, "touches": rec_touches}

    unknown = [wid for wid in req_ids if wid not in wo_by_id]
    if unknown:
        fail(lines, f"osmp:未知工单 {', '.join(unknown)}，无法重开", "osmp:工单不可执行")
        return 1, lines, "REOPEN: REJECTED\n" + "\n".join(lines) + "\n"

    lgraph = plan_ir.leaf_graph(plan)
    leaf_downstream: dict[str, set[str]] = {}
    for lf_id, info in lgraph.items():
        deps = info.get("depends_on") or () if isinstance(info, dict) else (info or ())
        for dep_lf in deps:
            leaf_downstream.setdefault(str(dep_lf), set()).add(str(lf_id))

    req_set = set(req_ids)
    req_leaves = {
        str(lf).strip()
        for wid in req_ids
        for lf in (wo_by_id[wid].get("leaves") or ())
        if str(lf).strip()
    }
    reached_from_req: set[str] = set()
    q = deque(sorted(req_leaves))
    while q:
        cur_lf = q.popleft()
        for nxt_lf in sorted(leaf_downstream.get(cur_lf) or ()):
            if nxt_lf not in reached_from_req:
                reached_from_req.add(nxt_lf)
                q.append(nxt_lf)
    downstream_leaves = reached_from_req - req_leaves
    delayed_req_leaves = req_leaves & reached_from_req
    root_req_leaves = req_leaves - delayed_req_leaves

    direct_proven_ids: list[str] = []
    proven_downstream: list[str] = []
    proven_leaves_map: dict[str, set[str]] = {}
    for p_wid in sorted(proven_orders):
        rec = proven_orders[p_wid]
        p_leaves = {
            str(lf).strip()
            for lf in (rec.get("leaves") or ())
            if isinstance(lf, str) and str(lf).strip()
        }
        proven_leaves_map[p_wid] = p_leaves
        p_paths = proven_receipt_paths.get(p_wid) or []
        stem_hit = p_wid in req_set or any(fp.stem in req_set for fp in p_paths)
        if stem_hit or (p_leaves & req_leaves):
            direct_proven_ids.append(p_wid)
        elif p_leaves & downstream_leaves:
            proven_downstream.append(p_wid)

    extra_direct_stem_ids = sorted(
        wid for wid in req_set if wid not in direct_proven_ids and (proven_receipt_paths.get(wid) or [])
    )

    reopened_direct: list[str] = []
    reopened_cascade: list[str] = []
    preserved_downstream: list[str] = []
    refrozen_unproven: list[str] = []

    direct_touches = [t for wid in req_ids for t in (wo_by_id[wid].get("touches") or ())]
    frozen_map = _load_reopen_preserved_hashes(cdir)
    prior_frozen_wos = {
        str(info.get("owner_wo") or "").strip()
        for info in frozen_map.values()
        if isinstance(info, dict) and str(info.get("owner_wo") or "").strip()
    }
    pre_proven_wo_ids = set(proven_orders.keys())
    pre_proven_leaves = {lf for lfs in proven_leaves_map.values() for lf in lfs}
    unlinked_paths: set[Path] = set()
    frozen_from_receipts: set[str] = set()

    if cascade:
        for dw in proven_downstream:
            rec = proven_orders.get(dw) or {}
            for rel, fhash in (rec.get("file_hashes") or {}).items():
                norm_rel = _norm_rel(str(rel))
                if not norm_rel or _matches_whitelist(norm_rel, direct_touches):
                    continue
                cur_hash = _file_hash_or_absent(repo / norm_rel)
                frozen_map[norm_rel] = {
                    "hash": cur_hash if cur_hash == fhash else str(fhash),
                    "owner_wo": dw,
                }
                frozen_from_receipts.add(norm_rel)
            cand_paths = proven_receipt_paths.get(dw) or [proven_dir / f"{dw}.json"]
            removed = False
            for rp in cand_paths:
                if rp.is_file() and rp not in unlinked_paths:
                    rp.unlink()
                    unlinked_paths.add(rp)
                    removed = True
            if removed:
                reopened_cascade.append(dw)
    else:
        preserved_downstream = list(proven_downstream)

    for p_wid in direct_proven_ids:
        cand_paths = proven_receipt_paths.get(p_wid) or [proven_dir / f"{p_wid}.json"]
        removed = False
        for rp in cand_paths:
            if rp.is_file() and rp not in unlinked_paths:
                rp.unlink()
                unlinked_paths.add(rp)
                removed = True
        if removed:
            reopened_direct.append(p_wid)

    for wid in extra_direct_stem_ids:
        removed = False
        for rp in proven_receipt_paths.get(wid) or []:
            if rp.is_file() and rp not in unlinked_paths:
                rp.unlink()
                unlinked_paths.add(rp)
                removed = True
        if removed:
            reopened_direct.append(wid)

    # 基于收据回退后的真实 DAG 就绪集划定冻结边界：就绪请求单解除冻结，被上游阻塞的下游一律按白名单冻结
    post_proven_orders = proven_orders_v3(cdir)
    post_proven_leaves = proven_leaves_v3(cdir)
    post_proven_hashes = _merged_proven_file_hashes(post_proven_orders)
    post_all_wos = logical_view.compute_work_orders(plan, proven_set=post_proven_leaves)
    post_ready_wos = logical_view.ready_work_orders(plan, proven_set=post_proven_leaves)
    post_ready_ids = {w["wo_id"] for w in post_ready_wos}
    post_ready_leaves = {
        str(lf).strip()
        for w in post_ready_wos
        for lf in (w.get("leaves") or ())
        if str(lf).strip()
    }
    post_ready_touches = [
        str(t)
        for w in post_ready_wos
        for t in (w.get("touches") or ())
        if isinstance(t, str) and str(t).strip()
    ]
    ready_req_leaves = root_req_leaves & post_ready_leaves
    ready_req_touches = [
        str(t)
        for lf in sorted(ready_req_leaves)
        for t in ((leaf_by_id.get(lf) or {}).get("touches") or ())
        if isinstance(t, str) and str(t).strip()
    ]
    ready_req_wos = {
        wid for wid in req_ids
        if (
            wid in post_ready_ids
            or bool(
                {str(lf).strip() for lf in (wo_by_id[wid].get("leaves") or ()) if str(lf).strip()}
                & ready_req_leaves
            )
        )
    }

    for rel in list(frozen_map.keys()):
        owner = str(frozen_map[rel].get("owner_wo") or "").strip()
        if (
            rel in post_proven_hashes
            or owner in post_proven_orders
            or owner in ready_req_wos
            or _matches_whitelist(rel, ready_req_touches)
        ):
            frozen_map.pop(rel, None)

    for p_wid in direct_proven_ids:
        freeze_leaves = proven_leaves_map.get(p_wid, set()) - ready_req_leaves
        if freeze_leaves:
            rec = proven_orders.get(p_wid) or {}
            for rel, fhash in (rec.get("file_hashes") or {}).items():
                norm_rel = _norm_rel(str(rel))
                if not norm_rel or _matches_whitelist(norm_rel, ready_req_touches):
                    continue
                cur_hash = _file_hash_or_absent(repo / norm_rel)
                frozen_map[norm_rel] = {
                    "hash": cur_hash if cur_hash == fhash else str(fhash),
                    "owner_wo": p_wid,
                }
                frozen_from_receipts.add(norm_rel)

    lock = json.loads(lock_file.read_text(encoding="utf-8"))
    base_commit = str(lock.get("base_commit") or "").strip()
    changed_now = _candidate_changed_files(repo, base_commit, rel_cdir=_rel_change(cdir, repo)) if base_commit else []

    hist_done_wos: set[str] = set()
    hist_done_leaves: set[str] = set()
    for entry in _read_attempt_entries(cdir):
        if entry.get("ok") is not True:
            continue
        stage = str(entry.get("stage") or "").strip()
        if stage.startswith("done:"):
            h_wid = stage[len("done:"):].strip()
            if h_wid:
                hist_done_wos.add(h_wid)
                for lf in (wo_by_id.get(h_wid) or {}).get("leaves") or ():
                    if isinstance(lf, str) and lf.strip():
                        hist_done_leaves.add(lf.strip())

    # 对已失收据但历史上曾落账或本次显式指定的被阻塞下游，按其合法 touches 内当前磁盘哈希补冻
    for bw in post_all_wos:
        bw_id = str(bw.get("wo_id") or "").strip()
        if not bw_id or bw_id in post_ready_ids:
            continue
        bw_leaves = {str(lf).strip() for lf in (bw.get("leaves") or ()) if str(lf).strip()}
        if bw_id in pre_proven_wo_ids or (bw_leaves and bw_leaves.issubset(pre_proven_leaves)):
            continue
        explicit_hit = bw_id in req_set or bool(bw_leaves & req_leaves)
        downstream_hit = bool(bw_leaves & downstream_leaves) or cascade
        proven_before = (
            bw_id in hist_done_wos
            or bool(bw_leaves & hist_done_leaves)
            or bw_id in prior_frozen_wos
        )
        if not (explicit_hit or (downstream_hit and proven_before)):
            continue
        bw_touches = [str(t) for t in (bw.get("touches") or ()) if isinstance(t, str) and str(t).strip()]
        if not bw_touches:
            continue
        added_for_bw = False
        for rel in changed_now:
            norm_rel = _norm_rel(rel)
            if (
                not norm_rel
                or norm_rel in frozen_from_receipts
                or norm_rel in post_proven_hashes
                or _matches_whitelist(norm_rel, post_ready_touches)
                or not _matches_whitelist(norm_rel, bw_touches)
            ):
                continue
            frozen_map[norm_rel] = {
                "hash": _file_hash_or_absent(repo / norm_rel),
                "owner_wo": bw_id,
            }
            added_for_bw = True
        if added_for_bw and bw_id not in refrozen_unproven:
            refrozen_unproven.append(bw_id)

    _save_reopen_preserved_hashes(cdir, frozen_map)

    for stale_name in ("counterexamples.json", "rulings.json"):
        sp = cdir / ".osmp" / stale_name
        if sp.is_file():
            try:
                sp.unlink()
            except OSError:
                pass

    eph_root = ephemeral_root_of(repo, plan["change"])
    ensure_ephemeral_dirs(eph_root)
    _guard_and_refresh_stale_mtimes(
        repo, eph_root, tracked_rels=changed_now, focus_rels=set(), bump_watermark=True
    )

    _try_render_html(cdir)
    ok(
        lines,
        f"osmp:事务重开工单完成 direct={','.join(reopened_direct) or 'none'} cascade={','.join(reopened_cascade) or 'none'} frozen_files={len(frozen_map)}",
        "osmp:工单重开完成",
    )
    validate_sh = Path(_SCRIPTS_DIR) / "validate.sh"
    out_lines = [
        "REOPEN: OK",
        f"MODE: {'cascade' if cascade else 'targeted'}",
        f"REOPENED_ORDERS: {', '.join(reopened_direct) if reopened_direct else 'none'}",
        f"CASCADE_ORDERS: {', '.join(reopened_cascade) if reopened_cascade else 'none'}",
        f"PRESERVED_DOWNSTREAM_RECEIPTS: {', '.join(preserved_downstream) if preserved_downstream else 'none'}",
        f"FROZEN_DOWNSTREAM_FILES: {len(frozen_map)}",
        *(
            [f"REFROZEN_UNPROVEN_ORDERS: {', '.join(refrozen_unproven)}"]
            if refrozen_unproven
            else []
        ),
        *(
            ["NOTE: 下游待重证文件哈希已冻结于 .osmp/reopen_preserved_hashes.json，修复上游交单免误报 R17，无需手动挪动或 cp -p 还原文件。"]
            if frozen_map
            else (
                ["NOTE: 下游收据已自动保留，修复本单后可直接 osmp done；若改动了接口签名需连带重验下游，请加 --cascade。"]
                if preserved_downstream
                else []
            )
        ),
        f"NEXT: bash {shlex.quote(str(validate_sh))} osmp step {shlex.quote(str(cdir))}",
        *lines,
    ]
    return 0, lines, "\n".join(out_lines) + "\n"


# ---------------------------------------------------------------------------
# 5. Diff Hunk 解析、去注释语义哈希与 cmd_synth（三大防伪校准器）
# ---------------------------------------------------------------------------

def _is_comment_or_blank_line(line: str, in_block_comment: bool) -> tuple[bool, bool]:
    s = line.strip()
    if not s:
        return True, in_block_comment
    if in_block_comment:
        if "*/" in s:
            after = s.split("*/", 1)[1].strip()
            if not after or after.startswith(("//", "#", "--", "/*")):
                return True, after.startswith("/*") and "*/" not in after
            return False, False
        return True, True
    if s.startswith(("#", "//", "--")):
        return True, False
    if s.startswith("/*"):
        if "*/" in s[2:]:
            after = s.split("*/", 1)[1].strip()
            return (not after or after.startswith(("//", "#", "--"))), False
        return True, True
    if s.startswith("*"):
        return True, False
    return False, False


def _lines_have_substantive_code(added_lines: list[str]) -> bool:
    in_block = False
    for ln in added_lines:
        is_trivial, in_block = _is_comment_or_blank_line(ln, in_block)
        if not is_trivial:
            return True
    return False


def _parse_unified0_diff(
    tree: Path,
    base_commit: str,
    rel_cdir: str = "",
    py_tree_cache: dict[str, ast.AST | None] | None = None,
) -> tuple[dict[str, list[dict]], set[str]]:
    """解析 tree 相对 base_commit 的 unified=0 Diff（含 untracked 新增文件）。"""
    hunks_by_file: dict[str, list[dict]] = {}
    new_files: set[str] = set()

    proc = subprocess.run(
        ["git", "-C", str(tree), "-c", "core.quotePath=false", "diff", "--relative", "--unified=0", base_commit],
        capture_output=True, text=True,
    )
    if proc.returncode == 0:
        cur_file = ""
        cur_is_new = False
        cur_hunk = None

        def flush_hunk():
            nonlocal cur_hunk
            if cur_hunk is not None and cur_file:
                cur_hunk["substantive"] = _lines_have_substantive_code(cur_hunk["added_lines"])
                hunks_by_file.setdefault(cur_file, []).append(cur_hunk)
            cur_hunk = None

        for raw in proc.stdout.splitlines():
            if raw.startswith("diff --git "):
                flush_hunk()
                cur_file = ""
                cur_is_new = False
                continue
            if raw.startswith("new file mode "):
                cur_is_new = True
                continue
            if raw.startswith("+++ "):
                target = raw[4:].strip().strip('"')
                if target == "/dev/null":
                    cur_file = ""
                else:
                    if target.startswith("b/"):
                        target = target[2:]
                    rel = _norm_rel(target)
                    if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
                        cur_file = ""
                    else:
                        cur_file = rel
                        if cur_is_new:
                            new_files.add(cur_file)
                continue
            if not cur_file:
                continue
            m = _HUNK_HEADER_RE.match(raw)
            if m:
                flush_hunk()
                base_start = int(m.group(1))
                base_count = int(m.group(2)) if m.group(2) is not None else 1
                new_start = int(m.group(3))
                new_count = int(m.group(4)) if m.group(4) is not None else 1
                if new_count > 0:
                    cur_hunk = {
                        "file": cur_file,
                        "base_start": base_start,
                        "base_count": base_count,
                        "cand_start": new_start,
                        "cand_end": new_start + new_count - 1,
                        "added_lines": [],
                        "removed_lines": [],
                        "substantive": False,
                    }
                continue
            if cur_hunk is not None and raw.startswith("+") and not raw.startswith("+++"):
                cur_hunk["added_lines"].append(raw[1:])
            elif cur_hunk is not None and raw.startswith("-") and not raw.startswith("---"):
                cur_hunk["removed_lines"].append(raw[1:])
        flush_hunk()

        # 对非新建 Python 文件逐 hunk 做 AST 单独回退比对，过滤仅改注释/docstring/类型注解的伪实质 hunk
        py_hunk_files = [
            rf for rf, hlist in hunks_by_file.items()
            if rf not in new_files and Path(rf).suffix.lower() == ".py" and any(h["substantive"] for h in hlist)
        ]
        if py_hunk_files:
            pref_proc = subprocess.run(
                ["git", "-C", str(tree), "rev-parse", "--show-prefix"],
                capture_output=True, text=True,
            )
            git_prefix = pref_proc.stdout.strip() if pref_proc.returncode == 0 else ""
            for rel_file in py_hunk_files:
                fpath = tree / rel_file
                if not fpath.is_file():
                    continue
                show_proc = subprocess.run(
                    ["git", "-C", str(tree), "show", f"{base_commit}:{git_prefix}{rel_file}"],
                    capture_output=True,
                )
                if show_proc.returncode != 0:
                    continue
                base_text = show_proc.stdout.decode("utf-8", errors="replace")
                cur_bytes = fpath.read_bytes()
                cur_text = cur_bytes.decode("utf-8", errors="replace")
                try:
                    ast.parse(base_text)
                    if py_tree_cache is not None and b"\r" not in cur_bytes and rel_file in py_tree_cache:
                        cur_tree = py_tree_cache[rel_file]
                        if cur_tree is None:
                            continue
                    else:
                        cur_tree = ast.parse(cur_text)
                        if py_tree_cache is not None and b"\r" not in cur_bytes:
                            py_tree_cache[rel_file] = cur_tree
                except (SyntaxError, ValueError):
                    if py_tree_cache is not None and b"\r" not in cur_bytes:
                        py_tree_cache[rel_file] = None
                    continue
                cur_norm = _sha256_bytes(
                    ast.unparse(_strip_py_docstrings_and_annotations(copy.deepcopy(cur_tree))).encode("utf-8")
                )
                base_lines = base_text.splitlines()
                cur_lines = cur_text.splitlines()
                for h in hunks_by_file[rel_file]:
                    if not h["substantive"]:
                        continue
                    c_start = h["cand_start"]
                    c_end = h["cand_end"]
                    b_start = h["base_start"]
                    b_count = h["base_count"]
                    if c_start < 1 or c_end < c_start or c_end > len(cur_lines):
                        continue
                    if b_count == 0:
                        base_slice = []
                    elif b_start >= 1 and b_start - 1 + b_count <= len(base_lines):
                        base_slice = base_lines[b_start - 1 : b_start - 1 + b_count]
                    else:
                        continue
                    reverted_text = "\n".join(cur_lines[: c_start - 1] + base_slice + cur_lines[c_end:])
                    try:
                        reverted_tree = ast.parse(reverted_text)
                    except (SyntaxError, ValueError):
                        continue
                    reverted_norm = _sha256_bytes(
                        ast.unparse(_strip_py_docstrings_and_annotations(reverted_tree)).encode("utf-8")
                    )
                    if reverted_norm == cur_norm:
                        h["substantive"] = False

    untracked_proc = subprocess.run(
        ["git", "-C", str(tree), "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard"],
        capture_output=True, text=True,
    )
    if untracked_proc.returncode == 0:
        for raw in untracked_proc.stdout.splitlines():
            rel = _norm_rel(raw.strip().strip('"'))
            if not rel:
                continue
            if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
                continue
            if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
                continue
            fpath = tree / rel
            if not fpath.is_file():
                continue
            new_files.add(rel)
            content_lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
            if content_lines:
                hunks_by_file.setdefault(rel, []).append({
                    "file": rel,
                    "base_start": 0,
                    "base_count": 0,
                    "cand_start": 1,
                    "cand_end": len(content_lines),
                    "added_lines": content_lines,
                    "removed_lines": [],
                    "substantive": _lines_have_substantive_code(content_lines),
                })

    _annotate_diff_hunks_mutability(
        tree,
        hunks_by_file,
        base_commit=base_commit,
        new_files=new_files,
        py_tree_cache=py_tree_cache,
    )
    return hunks_by_file, new_files


_RUST_INLINE_TEST_ATTR_RE = re.compile(
    r"^\s*#\[\s*(?:"
    r"cfg\s*\([^)]*\btest\b[^)]*\)"
    r"|(?:[A-Za-z_]\w*::)*test(?:\s*\([^)]*\))?"
    r"|rstest(?:\s*\([^)]*\))?"
    r"|quickcheck(?:\s*\([^)]*\))?"
    r")\s*\]"
)
_JS_VITEST_INLINE_RE = re.compile(r"^\s*if\s*\(\s*import\.meta\.vitest\b")
_ZIG_INLINE_TEST_RE = re.compile(r'^\s*test(?:\s+"(?:[^"\\]|\\.)*")?\s*\{')
_D_INLINE_TEST_RE = re.compile(r"^\s*unittest\s*(?:\{|//|$)")
_NON_EXEC_DECL_LINE_RE = re.compile(
    r"^(?:"
    r"[{}(),;]+"
    r"|(?:pub(?:\s*\([^)]*\))?\s+)?(?:use\s+.+;|mod\s+[A-Za-z_]\w*\s*;|extern\s+crate\s+.+;)"
    r"|package\s+[A-Za-z_][\w./-]*\s*;?"
    r"|import\s+(?:static\s+|type\s+)?(?:[A-Za-z0-9_.*{}\s,:/\"'@-]+)\s*;?"
    r"|export\s+type\s+.+"
    r"|export\s*\{[^}]*\}\s*from\s*['\"][^'\"]+['\"]\s*;?"
    r"|using\s+(?:static\s+)?[A-Za-z_][\w.:=\s]*;"
    r"|#\s*(?:include\s+[<\"].+[>\"]|pragma\b.*|ifndef\s+\w+|endif\b.*)"
    r"|@[A-Za-z_][\w.]*(?:\([^;{}]*\))?"
    r"|(?:pub(?:\s*\([^)]*\))?\s+|export\s+)?type\s+[A-Za-z_]\w*(?:<[^;{}]*>)?\s*=\s*[^;{}=]+;?"
    r")$"
)


def _line_in_spans(line_no: int, spans: list[tuple[int, int]]) -> bool:
    for lo, hi in spans:
        if lo <= line_no <= hi:
            return True
        if lo > line_no:
            break
    return False


def _all_lines_in_spans(lines: list[int], spans: list[tuple[int, int]]) -> bool:
    return bool(lines) and bool(spans) and all(_line_in_spans(ln, spans) for ln in lines)


def _merge_line_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not spans:
        return []
    ordered = sorted((min(a, b), max(a, b)) for a, b in spans)
    merged = [ordered[0]]
    for lo, hi in ordered[1:]:
        prev_lo, prev_hi = merged[-1]
        if lo <= prev_hi + 1:
            merged[-1] = (prev_lo, max(prev_hi, hi))
        else:
            merged.append((lo, hi))
    return merged


def _scan_brace_item_end_line(file_lines: list[str], start_idx: int, is_rust: bool = False) -> int:
    """从 start_idx (0-based) 起扫描附着声明（跳过额外属性/注释），返回其 { ... } 块或 `;` 结束的 1-based 行号。"""
    n_lines = len(file_lines)
    depth = 0
    saw_open_brace = False
    attr_bracket_depth = 0
    in_block_comment = 0
    i_ln = start_idx
    while i_ln < n_lines:
        line = file_lines[i_ln]
        j = 0
        m = len(line)
        while j < m:
            if in_block_comment > 0:
                if is_rust and line[j:j + 2] == "/*":
                    in_block_comment += 1
                    j += 2
                    continue
                if line[j:j + 2] == "*/":
                    in_block_comment -= 1
                    j += 2
                    continue
                j += 1
                continue
            ch = line[j]
            nxt = line[j + 1] if j + 1 < m else ""
            if ch == "/" and nxt == "/":
                break
            if ch == "/" and nxt == "*":
                in_block_comment = 1
                j += 2
                continue
            if is_rust and ch in ("r", "b", "c"):
                raw_m = re.match(r"^(?:b?r|cr)(#*)\"", line[j:])
                if raw_m:
                    hashes = raw_m.group(1)
                    close_seq = '"' + hashes
                    j += len(raw_m.group(0))
                    found_raw_end = False
                    while i_ln < n_lines:
                        cur_l = file_lines[i_ln]
                        pos = cur_l.find(close_seq, j)
                        if pos != -1:
                            j = pos + len(close_seq)
                            line = cur_l
                            m = len(line)
                            found_raw_end = True
                            break
                        i_ln += 1
                        j = 0
                    if not found_raw_end:
                        return n_lines
                    continue
            if ch == '"':
                j += 1
                while j < m:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == '"':
                        j += 1
                        break
                    j += 1
                continue
            if ch == "'":
                if is_rust:
                    ch_m = re.match(r"^'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.)|[^'\\])'", line[j:])
                    if ch_m:
                        j += len(ch_m.group(0))
                        continue
                    lt_m = re.match(r"^'[A-Za-z_]\w*", line[j:])
                    if lt_m:
                        j += len(lt_m.group(0))
                        continue
                    j += 1
                    continue
                else:
                    j += 1
                    while j < m:
                        if line[j] == "\\":
                            j += 2
                            continue
                        if line[j] == "'":
                            j += 1
                            break
                        j += 1
                    continue
            if not is_rust and ch == "`":
                j += 1
                while i_ln < n_lines:
                    cur_l = file_lines[i_ln]
                    cur_m = len(cur_l)
                    closed_bt = False
                    while j < cur_m:
                        if cur_l[j] == "\\":
                            j += 2
                            continue
                        if cur_l[j] == "`":
                            j += 1
                            closed_bt = True
                            break
                        j += 1
                    if closed_bt:
                        line = cur_l
                        m = cur_m
                        break
                    i_ln += 1
                    j = 0
                continue
            if not saw_open_brace:
                if ch == "#" and (nxt == "[" or (nxt == "!" and j + 2 < m and line[j + 2] == "[")):
                    attr_bracket_depth += 1
                    j += 2 if nxt == "[" else 3
                    continue
                if attr_bracket_depth > 0:
                    if ch == "[":
                        attr_bracket_depth += 1
                    elif ch == "]":
                        attr_bracket_depth = max(0, attr_bracket_depth - 1)
                    j += 1
                    continue
                if ch == ";":
                    return i_ln + 1
            if ch == "{":
                saw_open_brace = True
                depth += 1
            elif ch == "}" and saw_open_brace:
                depth -= 1
                if depth <= 0:
                    return i_ln + 1
            j += 1
        i_ln += 1
    return n_lines


_C_STYLE_NO_HASH_COMMENT_EXTS = frozenset({
    ".rs", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh", ".cs",
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".java", ".kt", ".swift", ".zig", ".d",
})


def _is_comment_or_blank_line_ext(line: str, in_block_comment: bool, ext: str) -> tuple[bool, bool]:
    if ext not in _C_STYLE_NO_HASH_COMMENT_EXTS:
        return _is_comment_or_blank_line(line, in_block_comment)
    s = line.strip()
    if not s:
        return True, in_block_comment
    if in_block_comment:
        if "*/" in s:
            after = s.split("*/", 1)[1].strip()
            if not after or after.startswith(("//", "/*")):
                return True, after.startswith("/*") and "*/" not in after
            return False, False
        return True, True
    if s.startswith("//"):
        return True, False
    if s.startswith("/*"):
        if "*/" in s[2:]:
            after = s.split("*/", 1)[1].strip()
            return (not after or after.startswith("//")), False
        return True, True
    if s.startswith("*"):
        return True, False
    return False, False


def _detect_inline_test_spans(file_text: str, rel_file: str) -> list[tuple[int, int]]:
    """识别生产源码文件内的语言标准内联测试块区间（1-based 闭区间），如 Rust #[cfg(test)]/#[test]、TS import.meta.vitest、Zig test{}、D unittest{}。"""
    if not file_text:
        return []
    ext = Path(rel_file).suffix.lower()
    if ext not in (".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".zig", ".d"):
        return []
    file_lines = file_text.splitlines()
    n_lines = len(file_lines)
    spans: list[tuple[int, int]] = []
    idx = 0
    in_block = False
    while idx < n_lines:
        raw_ln = file_lines[idx]
        is_triv, in_block = _is_comment_or_blank_line_ext(raw_ln, in_block, ext)
        if is_triv:
            idx += 1
            continue
        if ext == ".rs" and _RUST_INLINE_TEST_ATTR_RE.match(raw_ln):
            end_ln = _scan_brace_item_end_line(file_lines, idx, is_rust=True)
            spans.append((idx + 1, max(idx + 1, end_ln)))
            idx = max(idx + 1, end_ln)
            continue
        if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs") and _JS_VITEST_INLINE_RE.match(raw_ln):
            end_ln = _scan_brace_item_end_line(file_lines, idx, is_rust=False)
            spans.append((idx + 1, max(idx + 1, end_ln)))
            idx = max(idx + 1, end_ln)
            continue
        if ext == ".zig" and _ZIG_INLINE_TEST_RE.match(raw_ln):
            end_ln = _scan_brace_item_end_line(file_lines, idx, is_rust=False)
            spans.append((idx + 1, max(idx + 1, end_ln)))
            idx = max(idx + 1, end_ln)
            continue
        if ext == ".d" and _D_INLINE_TEST_RE.match(raw_ln):
            end_ln = _scan_brace_item_end_line(file_lines, idx, is_rust=False)
            spans.append((idx + 1, max(idx + 1, end_ln)))
            idx = max(idx + 1, end_ln)
            continue
        idx += 1
    return _merge_line_spans(spans)


_GO_FUNC_DECL_RE = re.compile(
    r"^func\s+(?:\([^)]*\)\s*)?[A-Za-z_]\w*(?:\[[^\]]*\])?\s*\("
)
_GO_STATIC_ASSERT_RE = re.compile(
    r"^_\s+(?:[\w.*\[\]()\s]+?)?=\s*(?:(?:\(\s*\*?[\w.\[\]]+\s*\)|[\w.\[\]]+)\s*\(\s*nil\s*\)|&?[\w.\[\]]+\s*\{\s*\}|nil)\s*;?$"
)


def _go_strip_line_comments_and_strings(raw: str, in_block_comment: bool, in_raw_str: bool) -> tuple[str, bool, bool]:
    """剥离 Go 单行/块注释并将字符串字面量替换为空串占位，供声明块结构扫描。"""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_dq = False
    in_sq = False
    esc = False
    while i < n:
        ch = raw[i]
        nxt = raw[i + 1] if i + 1 < n else ""
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue
        if in_raw_str:
            if ch == "`":
                in_raw_str = False
                out.append('""')
            i += 1
            continue
        if in_dq:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
                out.append('""')
            i += 1
            continue
        if in_sq:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == "'":
                in_sq = False
                out.append("''")
            i += 1
            continue
        if ch == "/" and nxt == "/":
            break
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "`":
            in_raw_str = True
            i += 1
            continue
        if ch == '"':
            in_dq = True
            i += 1
            continue
        if ch == "'":
            in_sq = True
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out), in_block_comment, in_raw_str


def _go_is_non_exec_var_spec(spec: str) -> bool:
    s = spec.strip()
    if not s or s in (")", "}"):
        return True
    if "=" not in s:
        return True
    return bool(_GO_STATIC_ASSERT_RE.match(s))


def _go_scan_func_sig_line(code: str, paren_depth: int, type_brace_depth: int) -> tuple[bool, bool, int, int]:
    """扫描 Go func 签名行，返回 (found_body_lbrace, has_body_stmt_on_line, paren_depth, type_brace_depth)。"""
    n = len(code)
    for idx, ch in enumerate(code):
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
        elif ch == "{":
            if paren_depth > 0:
                type_brace_depth += 1
            else:
                prefix = code[:idx].rstrip()
                if prefix.endswith(("interface", "struct")):
                    type_brace_depth += 1
                else:
                    rest = code[idx + 1 :].strip()
                    has_stmt = bool(rest) and rest != "}"
                    return True, has_stmt, paren_depth, type_brace_depth
        elif ch == "}":
            if type_brace_depth > 0:
                type_brace_depth -= 1
    return False, False, paren_depth, type_brace_depth


def _compute_go_non_exec_lines(file_lines: list[str]) -> set[int]:
    """精确识别 Go 编译期非可执行声明行（package/import/type/struct/interface/多行 func 签名/静态 var 断言/无初值零值 var）。"""
    non_exec: set[int] = set()
    in_block_comment = False
    in_raw_str = False
    state = "none"
    parent_state = "none"
    paren_depth = 0
    brace_depth = 0
    type_brace_depth = 0

    for idx, raw in enumerate(file_lines):
        ln_no = idx + 1
        code, in_block_comment, in_raw_str = _go_strip_line_comments_and_strings(raw, in_block_comment, in_raw_str)
        cleaned = code.strip()
        if not cleaned:
            continue

        if state == "import_paren":
            non_exec.add(ln_no)
            paren_depth += cleaned.count("(") - cleaned.count(")")
            if paren_depth <= 0:
                paren_depth = 0
                state = "none"
            continue

        if state == "type_paren":
            non_exec.add(ln_no)
            paren_depth += cleaned.count("(") - cleaned.count(")")
            if paren_depth <= 0:
                paren_depth = 0
                state = "none"
            continue

        if state == "type_brace":
            non_exec.add(ln_no)
            closed_type = False
            for ch in cleaned:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth -= 1
                    if brace_depth <= 0:
                        brace_depth = 0
                        closed_type = True
                        break
            if closed_type:
                state = parent_state
                parent_state = "none"
            continue

        if state == "var_brace":
            non_exec.add(ln_no)
            brace_depth += cleaned.count("{") - cleaned.count("}")
            if brace_depth <= 0:
                brace_depth = 0
                state = parent_state
                parent_state = "none"
            continue

        if state == "var_paren":
            new_pd = paren_depth + cleaned.count("(") - cleaned.count(")")
            if cleaned == ")" and new_pd <= 0:
                non_exec.add(ln_no)
                paren_depth = 0
                state = "none"
                continue
            if _go_is_non_exec_var_spec(cleaned):
                non_exec.add(ln_no)
                b_delta = cleaned.count("{") - cleaned.count("}")
                if b_delta > 0 and "=" not in cleaned:
                    brace_depth = b_delta
                    parent_state = "var_paren"
                    state = "var_brace"
            paren_depth = max(0, new_pd)
            if paren_depth == 0 and state == "var_paren":
                state = "none"
            continue

        if state == "func_sig":
            found_body, has_stmt, paren_depth, type_brace_depth = _go_scan_func_sig_line(
                cleaned, paren_depth, type_brace_depth
            )
            if found_body:
                if not has_stmt:
                    non_exec.add(ln_no)
                state = "none"
                paren_depth = 0
                type_brace_depth = 0
            else:
                non_exec.add(ln_no)
                if paren_depth == 0 and type_brace_depth == 0 and not cleaned.endswith(","):
                    state = "none"
            continue

        if re.match(r"^package\s+[A-Za-z_]\w*\s*;?$", cleaned):
            non_exec.add(ln_no)
            continue

        if re.match(r"^import\s*\(", cleaned):
            non_exec.add(ln_no)
            pd = cleaned.count("(") - cleaned.count(")")
            if pd > 0:
                paren_depth = pd
                state = "import_paren"
            continue

        if re.match(r"^import\s+", cleaned):
            non_exec.add(ln_no)
            continue

        if re.match(r"^type\s*\(", cleaned):
            non_exec.add(ln_no)
            pd = cleaned.count("(") - cleaned.count(")")
            if pd > 0:
                paren_depth = pd
                state = "type_paren"
            continue

        if re.match(r"^type\s+[A-Za-z_]\w*\b", cleaned):
            non_exec.add(ln_no)
            bd = cleaned.count("{") - cleaned.count("}")
            pd = cleaned.count("(") - cleaned.count(")")
            if bd > 0:
                brace_depth = bd
                parent_state = "none"
                state = "type_brace"
            elif pd > 0:
                paren_depth = pd
                state = "type_paren"
            continue

        if re.match(r"^var\s*\(", cleaned):
            non_exec.add(ln_no)
            pd = cleaned.count("(") - cleaned.count(")")
            if pd > 0:
                paren_depth = pd
                state = "var_paren"
            continue

        m_var = re.match(r"^var\s+(.+)$", cleaned)
        if m_var:
            rest_var = m_var.group(1)
            if _go_is_non_exec_var_spec(rest_var):
                non_exec.add(ln_no)
                bd = rest_var.count("{") - rest_var.count("}")
                if bd > 0 and "=" not in rest_var:
                    brace_depth = bd
                    parent_state = "none"
                    state = "var_brace"
            continue

        if _GO_FUNC_DECL_RE.match(cleaned):
            found_body, has_stmt, pd, tbd = _go_scan_func_sig_line(cleaned, 0, 0)
            if found_body:
                if not has_stmt:
                    non_exec.add(ln_no)
            else:
                non_exec.add(ln_no)
                if pd > 0 or tbd > 0 or cleaned.endswith(","):
                    paren_depth = pd
                    type_brace_depth = tbd
                    state = "func_sig"
            continue

        if re.search(r"\bstruct\s*\{\s*$", cleaned):
            brace_depth = 1
            parent_state = "none"
            state = "type_brace"
            continue

    return non_exec


def _compute_non_exec_block_lines(file_lines: list[str], ext: str) -> set[int]:
    """标记多行属性块 #[...]、Go 编译期非可执行声明块与 TS/JS 多行 import 块所在 1-based 行号集合。"""
    if ext == ".go":
        return _compute_go_non_exec_lines(file_lines)
    non_exec: set[int] = set()
    n = len(file_lines)
    in_block_comment = False
    attr_depth = 0
    in_js_import_brace = False
    for idx in range(n):
        raw = file_lines[idx]
        is_triv, in_block_comment = _is_comment_or_blank_line_ext(raw, in_block_comment, ext)
        if is_triv:
            continue
        cleaned = (_strip_hash_comments(raw) if ext == ".py" else _strip_c_style_comments(raw)).strip()
        if not cleaned:
            continue
        ln_no = idx + 1
        if attr_depth > 0:
            non_exec.add(ln_no)
            attr_depth += cleaned.count("[") - cleaned.count("]")
            if attr_depth < 0:
                attr_depth = 0
            continue
        if ext in (".rs", ".cs") and (cleaned.startswith("#[") or cleaned.startswith("#![")):
            non_exec.add(ln_no)
            delta = cleaned.count("[") - cleaned.count("]")
            if delta > 0:
                attr_depth = delta
            continue
        if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
            if in_js_import_brace:
                non_exec.add(ln_no)
                if re.search(r"\}\s*from\s*['\"][^'\"]+['\"]\s*;?$", cleaned):
                    in_js_import_brace = False
                continue
            if re.match(r"^(?:import|export)\s+(?:type\s+)?\{[^}]*$", cleaned):
                non_exec.add(ln_no)
                in_js_import_brace = True
                continue
    return non_exec


def _py_is_type_checking_guard(test_node: ast.AST) -> bool:
    if isinstance(test_node, ast.Name) and test_node.id == "TYPE_CHECKING":
        return True
    if isinstance(test_node, ast.Attribute) and test_node.attr == "TYPE_CHECKING":
        return True
    return False


def _py_hunk_has_executable_stmt(tree: ast.AST, active_lines: set[int]) -> bool:
    if not active_lines:
        return False
    min_ln, max_ln = min(active_lines), max(active_lines)
    type_alias_cls = getattr(ast, "TypeAlias", ())

    def _overlaps(node: ast.AST) -> bool:
        lo = getattr(node, "lineno", 0)
        hi = getattr(node, "end_lineno", lo)
        if not lo or hi < min_ln or lo > max_ln:
            return False
        return any(lo <= ln <= hi for ln in active_lines)

    def _walk_block(stmts: list[ast.stmt], is_body_head: bool = False) -> bool:
        for idx_s, st in enumerate(stmts):
            if not _overlaps(st):
                continue
            if isinstance(st, (ast.Import, ast.ImportFrom, ast.Pass, ast.Global, ast.Nonlocal)):
                continue
            if type_alias_cls and isinstance(st, type_alias_cls):
                continue
            if (
                idx_s == 0
                and is_body_head
                and isinstance(st, ast.Expr)
                and isinstance(st.value, ast.Constant)
                and isinstance(st.value.value, str)
            ):
                continue
            if isinstance(st, ast.AnnAssign) and st.value is None:
                continue
            if isinstance(st, ast.If) and _py_is_type_checking_guard(st.test):
                if st.orelse and _walk_block(st.orelse, False):
                    return True
                continue
            if isinstance(st, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                decs = getattr(st, "decorator_list", []) or []
                if any(_overlaps(d) for d in decs):
                    return True
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args_obj = st.args
                    defaults = [*(args_obj.defaults or []), *(d for d in (args_obj.kw_defaults or []) if d is not None)]
                    if any(_overlaps(d) for d in defaults):
                        return True
                if _walk_block(st.body, True):
                    return True
                continue
            return True
        return False

    body = getattr(tree, "body", [])
    return _walk_block(body, True)


def _is_non_executable_declaration_hunk(
    file_lines: list[str],
    hunk: dict,
    rel_file: str,
    inline_test_spans: list[tuple[int, int]],
    py_tree: ast.AST | None = None,
    non_exec_block_lines: set[int] | None = None,
) -> bool:
    """判定实质 Diff Hunk 是否完全由内联测试、导入/包声明、属性注解或纯类型声明构成（不含可执行生产逻辑）。"""
    if not file_lines:
        return True
    ext = Path(rel_file).suffix.lower()
    c_start = max(1, int(hunk.get("cand_start") or 1))
    c_end = min(len(file_lines), int(hunk.get("cand_end") or c_start))
    if c_start > c_end:
        return True

    active_lines: list[int] = []
    in_block = False
    for ln_no in range(1, c_end + 1):
        is_triv, in_block = _is_comment_or_blank_line_ext(file_lines[ln_no - 1], in_block, ext)
        if ln_no < c_start or is_triv:
            continue
        if _line_in_spans(ln_no, inline_test_spans):
            continue
        active_lines.append(ln_no)

    if not active_lines:
        return True

    if ext == ".py" and py_tree is not None:
        return not _py_hunk_has_executable_stmt(py_tree, set(active_lines))

    block_lines = non_exec_block_lines if non_exec_block_lines is not None else _compute_non_exec_block_lines(file_lines, ext)
    for ln_no in active_lines:
        if ln_no in block_lines:
            continue
        raw = file_lines[ln_no - 1]
        cleaned = (_strip_hash_comments(raw) if ext == ".py" else _strip_c_style_comments(raw)).strip()
        if not cleaned:
            continue
        if not _NON_EXEC_DECL_LINE_RE.match(cleaned):
            return False
    return True


_TRAILING_COMMA_LANG_EXTS = frozenset({
    ".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py",
    ".go", ".zig", ".swift", ".kt", ".kts", ".dart",
})
_MULTI_CHAR_CODE_OPS = (
    "..=", ">>=", "<<=", "===", "!==", "::", "->", "=>", "==", "!=", "<=", ">=",
    "&&", "||", "..", "<<", ">>", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
)


def _tokenize_code_with_lines(text: str, ext: str, start_line: int = 1) -> list[tuple[str, int]]:
    """跨语言轻量词法切分（去注释、保留字面量、兼容 Rust 生命周期与原始字符串），返回 [(token, line_no)]。"""
    tokens: list[tuple[str, int]] = []
    n = len(text)
    i = 0
    line_no = start_line
    is_rust = (ext == ".rs")
    allow_hash_comment = ext not in _C_STYLE_NO_HASH_COMMENT_EXTS
    allow_dash_comment = ext in (".sql", ".lua", ".hs")
    allow_slash_comment = ext != ".py"

    while i < n:
        ch = text[i]
        if ch == "\n":
            line_no += 1
            i += 1
            continue
        if ch in " \t\r\f\v":
            i += 1
            continue
        if allow_slash_comment and ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            if nl < 0:
                break
            i = nl
            continue
        if allow_slash_comment and ch == "/" and i + 1 < n and text[i + 1] == "*":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if text[i] == "\n":
                    line_no += 1
                    i += 1
                elif is_rust and text[i] == "/" and i + 1 < n and text[i + 1] == "*":
                    depth += 1
                    i += 2
                elif text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            continue
        if allow_hash_comment and ch == "#":
            nl = text.find("\n", i + 1)
            if nl < 0:
                break
            i = nl
            continue
        if allow_dash_comment and ch == "-" and i + 1 < n and text[i + 1] == "-":
            nl = text.find("\n", i + 2)
            if nl < 0:
                break
            i = nl
            continue

        # Rust 原始字符串 r#"..."# / br#"..."# / b"..."
        if is_rust and ch in ("r", "b"):
            raw_start = i
            j = i + 1
            if ch == "b" and j < n and text[j] == "r":
                j += 1
            if (ch == "r" or (ch == "b" and j == i + 2)) and j < n and text[j] in ("#", '"'):
                hashes = 0
                while j < n and text[j] == "#":
                    hashes += 1
                    j += 1
                if j < n and text[j] == '"':
                    tok_line = line_no
                    j += 1
                    close_seq = '"' + ("#" * hashes)
                    end_pos = text.find(close_seq, j)
                    if end_pos < 0:
                        lit = text[raw_start:]
                        line_no += lit.count("\n")
                        tokens.append((lit, tok_line))
                        break
                    end_idx = end_pos + len(close_seq)
                    lit = text[raw_start:end_idx]
                    line_no += lit.count("\n")
                    tokens.append((lit, tok_line))
                    i = end_idx
                    continue
            if ch == "b" and i + 1 < n and text[i + 1] == '"':
                tok_line = line_no
                j = i + 2
                while j < n:
                    if text[j] == "\\" and j + 1 < n:
                        if text[j + 1] == "\n":
                            line_no += 1
                        j += 2
                        continue
                    if text[j] == "\n":
                        line_no += 1
                    if text[j] == '"':
                        j += 1
                        break
                    j += 1
                tokens.append((text[i:j], tok_line))
                i = j
                continue

        # Python 三引号字符串
        if ext == ".py" and ch in ('"', "'") and text[i : i + 3] == ch * 3:
            tok_line = line_no
            quote3 = ch * 3
            j = i + 3
            while j < n:
                if text[j] == "\\" and j + 1 < n:
                    if text[j + 1] == "\n":
                        line_no += 1
                    j += 2
                    continue
                if text[j : j + 3] == quote3:
                    j += 3
                    break
                if text[j] == "\n":
                    line_no += 1
                j += 1
            tokens.append((text[i:j], tok_line))
            i = j
            continue

        # 双引号 / 反引号字符串
        if ch in ('"', "`"):
            tok_line = line_no
            quote = ch
            j = i + 1
            while j < n:
                if quote == '"' and text[j] == "\\" and j + 1 < n:
                    if text[j + 1] == "\n":
                        line_no += 1
                    j += 2
                    continue
                if text[j] == "\n":
                    line_no += 1
                if text[j] == quote:
                    j += 1
                    break
                j += 1
            tokens.append((text[i:j], tok_line))
            i = j
            continue

        # 单引号：Rust 区分生命周期 'a/'static 与字符字面量 'x'/'\n'
        if ch == "'":
            tok_line = line_no
            if is_rust:
                if i + 1 < n and text[i + 1] == "\\":
                    j = i + 2
                    while j < n and text[j] != "\n":
                        if text[j] == "'":
                            j += 1
                            break
                        j += 1
                    tokens.append((text[i:j], tok_line))
                    i = j
                    continue
                if i + 2 < n and text[i + 2] == "'" and text[i + 1] != "\n":
                    tokens.append((text[i : i + 3], tok_line))
                    i += 3
                    continue
                j = i + 1
                while j < n and (text[j].isalnum() or text[j] == "_"):
                    j += 1
                tokens.append((text[i:j], tok_line))
                i = j
                continue
            j = i + 1
            while j < n:
                if text[j] == "\\" and j + 1 < n:
                    if text[j + 1] == "\n":
                        line_no += 1
                    j += 2
                    continue
                if text[j] == "\n":
                    line_no += 1
                if text[j] == "'":
                    j += 1
                    break
                j += 1
            tokens.append((text[i:j], tok_line))
            i = j
            continue

        if ch.isalpha() or ch == "_":
            tok_line = line_no
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            tokens.append((text[i:j], tok_line))
            i = j
            continue

        if ch.isdigit():
            tok_line = line_no
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "_."):
                if text[j] == "." and j + 1 < n and text[j + 1] == ".":
                    break
                j += 1
            tokens.append((text[i:j], tok_line))
            i = j
            continue

        matched_op = ""
        for op in _MULTI_CHAR_CODE_OPS:
            if text.startswith(op, i):
                matched_op = op
                break
        if matched_op:
            tokens.append((matched_op, line_no))
            i += len(matched_op)
            continue

        tokens.append((ch, line_no))
        i += 1

    if ext in _TRAILING_COMMA_LANG_EXTS and len(tokens) >= 2:
        cleaned: list[tuple[str, int]] = []
        for idx, item in enumerate(tokens):
            if item[0] == "," and idx + 1 < len(tokens) and tokens[idx + 1][0] in (")", "]", "}"):
                continue
            cleaned.append(item)
        return cleaned
    return tokens


def _mark_reformat_only_hunks(
    base_text: str,
    cand_text: str,
    hlist: list[dict],
    ext: str,
) -> None:
    """用局部集群窗口的 Token 级差分识别纯折行/缩进/尾逗号重排 Hunk，免除无意义单行续行强变异。"""
    sub_hunks = [
        h for h in hlist
        if h.get("substantive") and h.get("mutatable", True) and not h.get("inline_test_only", False)
    ]
    if not sub_hunks:
        return
    base_lines = base_text.splitlines()
    cand_lines = cand_text.splitlines()
    if not base_lines or not cand_lines:
        return

    # 1) 快速单 hunk 自洽判定（removed 与 added 去空白/注释/尾逗号后 Token 完全一致）
    remaining: list[dict] = []
    for h in sub_hunks:
        rem = h.get("removed_lines") or []
        add = h.get("added_lines") or []
        if rem and add:
            rem_toks = [t for t, _ in _tokenize_code_with_lines("\n".join(rem), ext)]
            add_toks = [t for t, _ in _tokenize_code_with_lines("\n".join(add), ext)]
            if add_toks and rem_toks == add_toks:
                h["reformat_only"] = True
                h["mutatable"] = False
                continue
        remaining.append(h)

    if not remaining:
        return

    # 2) 按紧邻行距聚簇做局部窗口 Token 差分，严格核对整簇守恒或局部等距对齐，防止跨段误标实质改写为 reformat_only
    remaining.sort(key=lambda item: (int(item.get("cand_start") or 1), int(item.get("cand_end") or 1)))
    clusters: list[list[dict]] = []
    for h in remaining:
        if not clusters:
            clusters.append([h])
            continue
        prev = clusters[-1][-1]
        prev_c_end = int(prev.get("cand_end") or 1)
        prev_b_end = int(prev.get("base_start") or 1) + max(0, int(prev.get("base_count") or 0))
        cur_c_start = int(h.get("cand_start") or 1)
        cur_b_start = int(h.get("base_start") or 1)
        if (cur_c_start - prev_c_end) <= 8 and abs(cur_b_start - prev_b_end) <= 8:
            clusters[-1].append(h)
        else:
            clusters.append([h])

    for cluster in clusters:
        c_lo = max(1, min(int(h.get("cand_start") or 1) for h in cluster) - 2)
        c_hi = min(len(cand_lines), max(int(h.get("cand_end") or 1) for h in cluster) + 2)
        b_starts = [max(1, int(h.get("base_start") or 1)) for h in cluster]
        b_ends = [
            max(1, int(h.get("base_start") or 1) + max(1, int(h.get("base_count") or 0)) - 1)
            for h in cluster
        ]
        b_lo = max(1, min(b_starts) - 2)
        b_hi = min(len(base_lines), max(b_ends) + 2)

        base_toks = _tokenize_code_with_lines("\n".join(base_lines[b_lo - 1 : b_hi]), ext, start_line=b_lo)
        cand_toks = _tokenize_code_with_lines("\n".join(cand_lines[c_lo - 1 : c_hi]), ext, start_line=c_lo)
        if not base_toks or not cand_toks:
            continue

        base_strs = [t for t, _ in base_toks]
        cand_strs = [t for t, _ in cand_toks]
        if base_strs == cand_strs:
            for h in cluster:
                h["reformat_only"] = True
                h["mutatable"] = False
            continue

        sm = difflib.SequenceMatcher(None, base_strs, cand_strs, autojunk=False)
        changed_cand_lines: set[int] = set()
        changed_base_lines: set[int] = set()
        cand_to_base_lns: dict[int, set[int]] = {}
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for off in range(j2 - j1):
                    b_ln = base_toks[i1 + off][1]
                    c_ln = cand_toks[j1 + off][1]
                    cand_to_base_lns.setdefault(c_ln, set()).add(b_ln)
            elif tag in ("replace", "insert"):
                for k in range(j1, j2):
                    changed_cand_lines.add(cand_toks[k][1])
                for k in range(i1, i2):
                    changed_base_lines.add(base_toks[k][1])
            elif tag == "delete":
                for k in range(i1, i2):
                    changed_base_lines.add(base_toks[k][1])
                if j1 < len(cand_toks):
                    changed_cand_lines.add(cand_toks[j1][1])
                if j1 > 0:
                    changed_cand_lines.add(cand_toks[j1 - 1][1])

        cand_lines_with_tokens = {ln for _, ln in cand_toks}
        base_lines_with_tokens = {ln for _, ln in base_toks}
        for h in cluster:
            hs = int(h.get("cand_start") or 1)
            he = int(h.get("cand_end") or hs)
            bs = max(1, int(h.get("base_start") or 1))
            bc = max(0, int(h.get("base_count") or 0))
            be = bs + max(1, bc) - 1 if bc > 0 else bs
            hunk_tok_lines = [ln for ln in range(hs, he + 1) if ln in cand_lines_with_tokens]
            if not hunk_tok_lines or any(ln in changed_cand_lines for ln in hunk_tok_lines):
                continue
            if bc > 0:
                base_hunk_tok_lines = [ln for ln in range(bs, be + 1) if ln in base_lines_with_tokens]
                if any(ln in changed_base_lines for ln in base_hunk_tok_lines):
                    continue
            # 要求匹配到的 base token 全部位于当前 hunk 对应的邻近区间内，拒绝跨段张冠李戴
            near_lo, near_hi = bs - 4, be + 4
            matched_bases: set[int] = set()
            for ln in hunk_tok_lines:
                matched_bases.update(cand_to_base_lns.get(ln, ()))
            if matched_bases and all(near_lo <= b_ln <= near_hi for b_ln in matched_bases):
                h["reformat_only"] = True
                h["mutatable"] = False


def _annotate_diff_hunks_mutability(
    tree: Path,
    hunks_by_file: dict[str, list[dict]],
    base_commit: str = "",
    new_files: set[str] | None = None,
    py_tree_cache: dict[str, ast.AST | None] | None = None,
) -> dict[str, list[tuple[int, int]]]:
    """为每个文件的 diff hunks 标注 inline_test_only、reformat_only 与 mutatable，并返回内联测试块区间表。"""
    inline_spans_by_file: dict[str, list[tuple[int, int]]] = {}
    new_file_set = set(new_files or ())
    git_prefix = ""
    if base_commit:
        pref_proc = subprocess.run(
            ["git", "-C", str(tree), "rev-parse", "--show-prefix"],
            capture_output=True, text=True,
        )
        if pref_proc.returncode == 0:
            git_prefix = pref_proc.stdout.strip()

    for rel_file, hlist in hunks_by_file.items():
        if not _is_code_file(rel_file) or _is_test_file(rel_file):
            for h in hlist:
                h["mutatable"] = False
                h["inline_test_only"] = False
                h["reformat_only"] = False
            continue
        fpath = tree / rel_file
        if not fpath.is_file():
            for h in hlist:
                h["mutatable"] = False
                h["inline_test_only"] = False
                h["reformat_only"] = False
            continue
        file_text = fpath.read_text(encoding="utf-8", errors="replace")
        file_lines = file_text.splitlines()
        ext = Path(rel_file).suffix.lower()
        inline_spans = _detect_inline_test_spans(file_text, rel_file)
        if inline_spans:
            inline_spans_by_file[rel_file] = inline_spans
        py_tree = None
        if ext == ".py":
            if py_tree_cache is not None and rel_file in py_tree_cache:
                py_tree = py_tree_cache[rel_file]
            else:
                try:
                    py_tree = ast.parse(file_text)
                except (SyntaxError, ValueError):
                    py_tree = None
                if py_tree_cache is not None:
                    py_tree_cache[rel_file] = py_tree
        non_exec_lines = None if ext == ".py" else _compute_non_exec_block_lines(file_lines, ext)
        for h in hlist:
            h["reformat_only"] = False
            if not h.get("substantive"):
                h["mutatable"] = False
                h["inline_test_only"] = False
                continue
            c_start = max(1, int(h.get("cand_start") or 1))
            c_end = min(len(file_lines), int(h.get("cand_end") or c_start))
            non_triv_lines = [
                ln_no for ln_no in range(c_start, c_end + 1)
                if file_lines[ln_no - 1].strip()
            ]
            is_inline_only = bool(non_triv_lines) and _all_lines_in_spans(non_triv_lines, inline_spans)
            h["inline_test_only"] = is_inline_only
            if is_inline_only:
                h["mutatable"] = False
            else:
                h["mutatable"] = not _is_non_executable_declaration_hunk(
                    file_lines, h, rel_file, inline_spans, py_tree=py_tree, non_exec_block_lines=non_exec_lines
                )

        if base_commit and rel_file not in new_file_set and any(h.get("mutatable") for h in hlist):
            show_proc = subprocess.run(
                ["git", "-C", str(tree), "show", f"{base_commit}:{git_prefix}{rel_file}"],
                capture_output=True,
            )
            if show_proc.returncode == 0:
                base_text = show_proc.stdout.decode("utf-8", errors="replace")
                _mark_reformat_only_hunks(base_text, file_text, hlist, ext)
    return inline_spans_by_file


def _apply_unified_patch_lines(
    orig_lines: list[str],
    orig_had_trailing_nl: bool,
    patch_text: str,
) -> tuple[list[str] | None, bool, bool, tuple[int, int] | None]:
    """在已解码行数组上精确应用单文件标准 unified diff 补丁，并返回 (out_lines, final_no_nl, used_zero_ctx, dirty_span)。

    dirty_span 为补丁全部实际变更操作（'-' 删除行或无 '-' 伴随的纯 '+' 插入点前后行）在原文件中覆盖的 1-based 区间 [lo, hi]。
    """
    if not patch_text:
        return None, False, False, None
    patch_lines = patch_text.splitlines()
    if any(ln.startswith(("GIT binary patch", "rename from ", "rename to ", "copy from ")) for ln in patch_lines[:16]):
        return None, False, False, None

    hunks: list[tuple[int, int, int, int, list[tuple[str, str, bool]]]] = []
    idx = 0
    n_pl = len(patch_lines)
    used_zero_ctx = False
    while idx < n_pl:
        raw = patch_lines[idx]
        m = _HUNK_HEADER_RE.match(raw)
        if not m:
            idx += 1
            continue
        old_start = int(m.group(1))
        old_count = int(m.group(2)) if m.group(2) is not None else 1
        new_start = int(m.group(3))
        new_count = int(m.group(4)) if m.group(4) is not None else 1
        idx += 1
        ops: list[tuple[str, str, bool]] = []
        ctx_seen = 0
        rem_seen = 0
        add_seen = 0
        while idx < n_pl:
            hl = patch_lines[idx]
            if hl.startswith(("diff --git ", "--- ", "+++ ")) or _HUNK_HEADER_RE.match(hl):
                break
            if hl.startswith("\\"):
                if ops:
                    prev_op, prev_txt, _ = ops[-1]
                    ops[-1] = (prev_op, prev_txt, True)
                idx += 1
                continue
            if not hl:
                if rem_seen + ctx_seen < old_count and add_seen + ctx_seen < new_count:
                    ops.append((" ", "", False))
                    ctx_seen += 1
                    idx += 1
                    continue
                break
            prefix = hl[0]
            body = hl[1:]
            if prefix == " ":
                ops.append((" ", body, False))
                ctx_seen += 1
            elif prefix == "-":
                ops.append(("-", body, False))
                rem_seen += 1
            elif prefix == "+":
                ops.append(("+", body, False))
                add_seen += 1
            else:
                return None, False, False, None
            idx += 1
        if (rem_seen + ctx_seen) != old_count or (add_seen + ctx_seen) != new_count:
            return None, False, False, None
        if ctx_seen == 0:
            used_zero_ctx = True
        hunks.append((old_start, old_count, new_start, new_count, ops))

    if not hunks:
        return None, False, False, None

    out_lines: list[str] = []
    cursor = 0
    final_no_nl = not orig_had_trailing_nl and bool(orig_lines)
    dirty_lo: int | None = None
    dirty_hi: int | None = None

    def _mark_dirty(lo_1: int, hi_1: int) -> None:
        nonlocal dirty_lo, dirty_hi
        dirty_lo = lo_1 if dirty_lo is None else min(dirty_lo, lo_1)
        dirty_hi = hi_1 if dirty_hi is None else max(dirty_hi, hi_1)

    for old_start, old_count, _new_start, _new_count, ops in hunks:
        pos = 0 if (old_count == 0 and old_start == 0) else (old_start if old_count == 0 else old_start - 1)
        if pos < cursor or pos > len(orig_lines):
            return None, False, False, None
        out_lines.extend(orig_lines[cursor:pos])
        src_i = pos
        run_has_minus = False
        run_has_plus = False
        run_start_src = src_i
        for op, txt, no_nl in ops:
            if op == " ":
                if run_has_plus and not run_has_minus:
                    _mark_dirty(run_start_src, run_start_src + 1)
                run_has_minus = False
                run_has_plus = False
                if src_i >= len(orig_lines) or orig_lines[src_i] != txt:
                    return None, False, False, None
                out_lines.append(txt)
                if src_i == len(orig_lines) - 1:
                    final_no_nl = no_nl
                src_i += 1
            elif op == "-":
                if src_i >= len(orig_lines) or orig_lines[src_i] != txt:
                    return None, False, False, None
                _mark_dirty(src_i + 1, src_i + 1)
                run_has_minus = True
                src_i += 1
            elif op == "+":
                if not run_has_minus and not run_has_plus:
                    run_start_src = src_i
                run_has_plus = True
                out_lines.append(txt)
                if src_i == len(orig_lines):
                    final_no_nl = no_nl
        if run_has_plus and not run_has_minus:
            _mark_dirty(run_start_src, run_start_src + 1)
        cursor = src_i
    if cursor < len(orig_lines):
        out_lines.extend(orig_lines[cursor:])
        final_no_nl = not orig_had_trailing_nl

    dirty_span = (dirty_lo, dirty_hi) if (dirty_lo is not None and dirty_hi is not None) else None
    return out_lines, final_no_nl, used_zero_ctx, dirty_span


def _apply_unified_patch_in_memory(orig_bytes: bytes, patch_text: str) -> tuple[bytes | None, bool]:
    """在内存中精确应用单文件标准 unified diff 补丁；若上下文失配或含二进制/重命名头则返回 (None, False) 交 git apply 回退。"""
    if not patch_text:
        return None, False
    has_crlf = b"\r\n" in orig_bytes
    line_sep = "\r\n" if has_crlf else "\n"
    orig_text = orig_bytes.decode("utf-8", errors="surrogateescape")
    orig_had_trailing_nl = orig_text.endswith("\n")
    orig_lines = orig_text.splitlines()
    out_lines, final_no_nl, used_zero_ctx, _ = _apply_unified_patch_lines(
        orig_lines, orig_had_trailing_nl, patch_text
    )
    if out_lines is None:
        return None, False
    if not out_lines:
        return b"", used_zero_ctx
    joined = line_sep.join(out_lines) + ("" if final_no_nl else line_sep)
    return joined.encode("utf-8", errors="surrogateescape"), used_zero_ctx


_BRACE_SYNTAX_EXTS = frozenset({
    ".rs", ".go", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".java", ".kt", ".kts", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp",
    ".cs", ".zig", ".swift", ".dart",
})
_RUST_CLOSURE_PREV_TOKS = frozenset({"=", "(", "[", ",", "=>", "move", ";", "{", "return", "yield"})


def _check_brace_lang_structural_syntax(src: str, rel_file: str, ext: str) -> tuple[bool, str]:
    """跨语言花括号系语法结构预检：校验去注释/字面量后的括号配平，并拦截 Rust if/while let 条件头混用 ||。"""
    toks = _tokenize_code_with_lines(src, ext)
    stack: list[tuple[str, int]] = []
    match_open = {")": "(", "]": "[", "}": "{"}
    for tok, ln in toks:
        if tok in ("(", "[", "{"):
            stack.append((tok, ln))
        elif tok in match_open:
            if not stack or stack[-1][0] != match_open[tok]:
                got = stack[-1][0] if stack else "EOF"
                return False, f"COMPILE_ERROR in {rel_file}:{ln}: unmatched delimiter '{tok}' (expected match for '{got}')"
            stack.pop()
    if stack:
        unclosed_tok, unclosed_ln = stack[-1]
        return False, f"COMPILE_ERROR in {rel_file}:{unclosed_ln}: unclosed delimiter '{unclosed_tok}'"

    if ext == ".rs":
        n_toks = len(toks)
        idx = 0
        while idx < n_toks:
            tok, ln = toks[idx]
            prev_tok = toks[idx - 1][0] if idx > 0 else ""
            if tok in ("if", "while") and prev_tok not in (".", "::", "fn"):
                p_depth = 0
                has_let = False
                in_let_pat = False
                pat_brace_depth = 0
                j = idx + 1
                while j < n_toks:
                    cur, cur_ln = toks[j]
                    if cur in ("(", "["):
                        p_depth += 1
                    elif cur in (")", "]"):
                        p_depth = max(0, p_depth - 1)
                    elif cur == "{":
                        if p_depth == 0:
                            if in_let_pat:
                                pat_brace_depth += 1
                            else:
                                break
                    elif cur == "}":
                        if p_depth == 0 and in_let_pat and pat_brace_depth > 0:
                            pat_brace_depth -= 1
                    elif p_depth == 0 and pat_brace_depth == 0:
                        if cur == ";":
                            break
                        if cur == "let":
                            has_let = True
                            in_let_pat = True
                        elif cur == "=" and in_let_pat:
                            in_let_pat = False
                        elif cur == "||" and has_let:
                            p_prev = toks[j - 1][0] if j > 0 else ""
                            if p_prev not in _RUST_CLOSURE_PREV_TOKS:
                                return (
                                    False,
                                    f"COMPILE_ERROR in {rel_file}:{cur_ln}: invalid '||' in Rust '{tok} ... let' condition header (let-chains only allow '&&')",
                                )
                    j += 1
                idx = j + 1
                continue
            idx += 1
    return True, ""


def _check_mutated_bytes_syntax(raw_bytes: bytes, rel_file: str) -> tuple[bool, str]:
    ext = Path(rel_file).suffix.lower()
    if ext == ".py":
        try:
            src = raw_bytes.decode("utf-8", errors="replace")
            compile(src, rel_file, "exec")
        except (SyntaxError, ValueError) as exc:
            return False, f"COMPILE_ERROR in {rel_file}: {type(exc).__name__}: {exc}"
    elif ext == ".json":
        try:
            json.loads(raw_bytes.decode("utf-8"))
        except ValueError as exc:
            return False, f"COMPILE_ERROR in {rel_file}: {exc}"
    elif ext in (".sh", ".bash"):
        chk = subprocess.run(["bash", "-n"], input=raw_bytes.decode("utf-8", errors="replace"), capture_output=True, text=True)
        if chk.returncode != 0:
            return False, f"COMPILE_ERROR in {rel_file}: {(chk.stderr or chk.stdout).strip()[:200]}"
    elif ext in _BRACE_SYNTAX_EXTS:
        src = raw_bytes.decode("utf-8", errors="replace")
        ok_b, err_b = _check_brace_lang_structural_syntax(src, rel_file, ext)
        if not ok_b:
            return False, err_b

    custom_cmd = os.environ.get("OSMP_SYNTAX_CHECK_CMD", "").strip()
    if custom_cmd and ext not in (".json",):
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=ext or ".txt", delete=False) as tf:
                tf.write(raw_bytes)
                tmp_path = tf.name
            cmd_str = custom_cmd.replace("{file}", shlex.quote(tmp_path)) if "{file}" in custom_cmd else f"{custom_cmd} {shlex.quote(tmp_path)}"
            chk = subprocess.run(["bash", "-lc", cmd_str], capture_output=True, text=True, timeout=15)
            if chk.returncode != 0:
                return False, f"COMPILE_ERROR in {rel_file}: {(chk.stderr or chk.stdout).strip()[:240]}"
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"COMPILE_ERROR in {rel_file}: syntax checker error: {exc}"
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
    return True, ""


_PURE_LOG_CALL_RE = re.compile(
    r"^\s*(?:"
    r"fmt\.(?:Print|Println|Printf|Fprint|Fprintln|Fprintf)"
    r"|log\.(?:Print|Println|Printf)"
    r"|(?:slog|zap|logrus|klog|logger|log)\.(?:Debug|Info|Warn|Warning|Trace|Debugf|Infof|Warnf|Warningf|Tracef|DebugContext|InfoContext|WarnContext|Debugw|Infow|Warnw)"
    r"|logging\.(?:debug|info|warning|warn|trace)"
    r"|logger\.(?:debug|info|warning|warn)"
    r"|warnings\.warn"
    r"|print"
    r"|t\.Logf?"
    r"|console\.(?:log|debug|info|warn)"
    r"|println!|eprintln!|(?:tracing|log)::(?:trace|debug|info|warn)!?"
    r")\s*\("
)
_HELP_ATTR_LINE_RE = re.compile(
    r"^(?:#\[\s*(?:arg|command|clap)\s*\(.*\b(?:help|about|long_about|long_help|value_name)\s*=|"
    r"(?:help|about|long_about|long_help|value_name)\s*[:=])"
)
_LOW_SIGNAL_HELP_LOG_RE = re.compile(
    r"(?:\b(?:help|about|long_about|long_help|arg_enum|value_name)\s*=|"
    r"\b(?:println!|eprintln!|tracing::(?:trace|debug|info|warn)|log::(?:trace|debug|info|warn)|console\.(?:log|debug|info|warn))\b)"
)
_ERR_MSG_CALL_RE = re.compile(
    r"(?:\berrors\.New\s*\(|\bfmt\.Errorf\s*\(|\b(?:anyhow|bail|ensure)!\s*\("
    r"|\b(?:Err|ValueError|RuntimeError|TypeError|KeyError|Error)\s*\()"
)
_FATAL_OR_ERR_LOG_RE = re.compile(
    r"\b(?:Fatal|Fatalln|Fatalf|Panic|Panicln|Panicf|Error|Errorf|Critical|Exception)\b"
    r"|\b(?:tracing|log)::error\b|\bconsole\.error\b|\blogging\.(?:error|critical|exception)\b|\blogger\.(?:error|critical|exception)\b"
)
_CONTROL_FLOW_KW_RE = re.compile(
    r"\b(?:return|raise|throw|panic|break|continue|if|elif|else|match|switch|case|for|while|defer|go|await|yield)\b"
)
_RETURN_ERR_KW_RE = re.compile(r"\b(?:return|raise|throw|panic)\b")
_BOOL_LOGIC_TOKEN_RE = re.compile(
    r"^(?:&&|\|\||!|and|or|not|in|is|True|False|true|false|None|null|nil|Ok|Err|Some)$"
)
_CMP_OP_TOKENS = frozenset({"==", "!=", "<=", ">=", "<", ">"})
_ARITH_OP_TOKENS = frozenset({"+", "-", "*", "/", "%", "+=", "-=", "*=", "/=", "%=", "++", "--", "&", "|", "^", "<<", ">>"})
_CONST_OR_SENTINEL_LINE_RE = re.compile(
    r"^\s*(?:const\b|var\s+Err[A-Z]\w*\s*=|Err[A-Z]\w*\s*[:=]|[A-Z][A-Z0-9_]{2,}\s*[:=])"
)
_C_STYLE_EXTS_FOR_SIGNAL = frozenset({
    ".go", ".rs", ".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx",
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh", ".java", ".kt", ".kts", ".swift", ".cs", ".scala", ".php", ".dart", ".zig",
})
_STR_LITERAL_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`')
_FORMAT_VERB_RE = re.compile(r"%[-+#0 ]*\d*(?:\.\d+)?[a-zA-Z%]|\{[A-Za-z0-9_.:!-]*\}")
_SIGNAL_TOKEN_RE = re.compile(
    r"==|!=|<=|>=|&&|\|\||\+=|-=|\*=|/=|%=|\+\+|--|<<|>>|:=|->|=>|"
    r"[A-Za-z_]\w*|\d+(?:\.\d+)?|[<>+\-*/%&|^!=]"
)
_EQUIV_RISK_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


def _strip_comments_and_mask_strings(line: str, is_c_style: bool) -> tuple[str, str, list[str]]:
    """剥离单行注释并返回 (去注释文本, 字符串替换为<STR>的骨架文本, 原始字符串字面量列表)。"""
    cleaned = (_strip_c_style_comments(line) if is_c_style else _strip_hash_comments(line)).strip()
    if not cleaned:
        return "", "", []
    lits: list[str] = []

    def _repl(match: re.Match[str]) -> str:
        lits.append(match.group(0))
        return '"<STR>"'

    masked = _STR_LITERAL_RE.sub(_repl, cleaned)
    return cleaned, masked, lits


def _extract_format_verbs(lits: list[str]) -> list[str]:
    verbs: list[str] = []
    for lit in lits:
        inner = lit[1:-1] if len(lit) >= 2 else lit
        verbs.extend(_FORMAT_VERB_RE.findall(inner))
    return verbs


def _extract_delta_tokens(rem_masked: str, add_masked: str) -> list[str]:
    rt = _SIGNAL_TOKEN_RE.findall(rem_masked)
    at = _SIGNAL_TOKEN_RE.findall(add_masked)
    sm = difflib.SequenceMatcher(None, rt, at)
    delta: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            delta.extend(rt[i1:i2])
            delta.extend(at[j1:j2])
    return delta


_NON_OPERAND_KEYWORDS = frozenset({
    "return", "yield", "case", "in", "is", "and", "or", "not", "throw", "raise", "else", "await", "if", "elif", "for", "while", "var", "const", "let",
})


def _strip_identity_operand(text: str, op_pat: str) -> str:
    """移除操作数后合法的恒等元后缀（如 x + 0 / (a) * 1），避免将 return -0 误判为恒等元消除。"""
    def _repl(m: re.Match[str]) -> str:
        lhs = m.group(1)
        if lhs in _NON_OPERAND_KEYWORDS:
            return m.group(0)
        return lhs

    return re.sub(op_pat, _repl, text)


def _detect_pair_equivalence_risk(rem_masked: str, add_masked: str) -> tuple[str, str, str] | None:
    """识别单对代码差异行中基于语言语义/代数恒等的疑似等价变换，返回 (category, risk, reason)。"""
    rn = re.sub(r"\s+", " ", rem_masked).strip()
    an = re.sub(r"\s+", " ", add_masked).strip()
    if not rn or not an or rn == an:
        return None

    # 1. 代数恒等元变换：+0 <-> -0, +=0 <-> -=0, *1 <-> /1, *=1 <-> /=1, expr + 0 <-> expr, expr * 1 <-> expr
    for grp_pat, cat_msg in (
        (r"(?<![A-Za-z0-9_])([A-Za-z_]\w*|\d+|\)|\])\s*[+-]\s*0(?![.\w])", "疑似代数恒等变换（+0 与 -0 互换），整数域通常等价（需确认无浮点 -0.0 差异）"),
        (r"(?<![A-Za-z0-9_])([A-Za-z_]\w*|\d+|\)|\])\s*[+-]=\s*0(?![.\w])", "疑似代数恒等变换（+=0 与 -=0 互换），整数域通常等价（需确认无浮点 -0.0 差异）"),
        (r"(?<![A-Za-z0-9_])([A-Za-z_]\w*|\d+|\)|\])\s*[*/]\s*1(?![.\w])", "疑似代数恒等变换（*1 与 /1 互换），需确认无整除/类型重载差异"),
        (r"(?<![A-Za-z0-9_])([A-Za-z_]\w*|\d+|\)|\])\s*[*/]=\s*1(?![.\w])", "疑似代数恒等变换（*=1 与 /=1 互换），需确认无整除/类型重载差异"),
    ):
        mr_g = re.search(grp_pat, rn)
        ma_g = re.search(grp_pat, an)
        if mr_g and ma_g and mr_g.group(1) not in _NON_OPERAND_KEYWORDS and ma_g.group(1) not in _NON_OPERAND_KEYWORDS:
            if re.sub(grp_pat, r"\1<ID_OP>", rn) == re.sub(grp_pat, r"\1<ID_OP>", an):
                return ("arithmetic_identity", "high", cat_msg)
    for op_pat in (
        r"(?<![A-Za-z0-9_])([A-Za-z_]\w*|\d+|\)|\])\s*[+-]\s*0(?![.\w])",
        r"(?<![A-Za-z0-9_])([A-Za-z_]\w*|\d+|\)|\])\s*[*/]\s*1(?![.\w])",
    ):
        if _strip_identity_operand(rn, op_pat) == an or _strip_identity_operand(an, op_pat) == rn:
            return ("arithmetic_identity", "high", "疑似代数恒等元增删（±0 或 ×1/÷1），需确认无类型转换或浮点 -0.0 语义差异")

    # 2. 相等比较交换律：a == b <-> b == a, a != b <-> b != a
    comm_re = re.compile(r"([A-Za-z_][\w.]*|\d+)\s*(==|!=)\s*([A-Za-z_][\w.]*|\d+)")
    mr = comm_re.search(rn)
    ma = comm_re.search(an)
    if mr and ma and mr.group(2) == ma.group(2):
        if mr.group(1) == ma.group(3) and mr.group(3) == ma.group(1) and mr.group(1) != mr.group(3):
            if rn[:mr.start()] == an[:ma.start()] and rn[mr.end():] == an[ma.end():]:
                return ("comparison_commute", "high", "相等/不等比较操作数左右交换，通常语义等价（除非存在求值副作用或运算符重载）")

    # 3. 显式布尔字面量恒等：expr == true <-> expr, expr == false <-> !expr
    bool_eq_true = re.compile(r"\b([A-Za-z_][\w.]*)\s*(?:==\s*(?:true|True)|!=\s*(?:false|False))\b")
    bool_eq_false = re.compile(r"\b([A-Za-z_][\w.]*)\s*(?:==\s*(?:false|False)|!=\s*(?:true|True))\b")
    if bool_eq_true.sub(r"\1", rn) == bool_eq_true.sub(r"\1", an) and (bool_eq_true.search(rn) or bool_eq_true.search(an)):
        return ("boolean_identity", "high", "布尔字面量冗余比较等价变换（expr == true / != false 与 expr）")
    if bool_eq_false.sub(r"!\1", rn) == bool_eq_false.sub(r"!\1", an) and (bool_eq_false.search(rn) or bool_eq_false.search(an)):
        return ("boolean_identity", "high", "布尔字面量冗余比较等价变换（expr == false / != true 与 !expr）")
    idemp_re = re.compile(r"\b([A-Za-z_][\w.]*)\s*(&&|\|\||\band\b|\bor\b)\s*\1\b")
    if idemp_re.sub(r"\1", rn) == an or idemp_re.sub(r"\1", an) == rn:
        return ("boolean_identity", "high", "疑似逻辑幂等冗余变换（a && a 或 a || a 与 a）")

    # 4. 非负容器长度零值比较：len(x) == 0 <-> len(x) <= 0 等
    len_cmp_re = re.compile(
        r"((?:len\s*\([^()]*\)|[A-Za-z_][\w.]*\.(?:len\(\)|length|size\(\))))\s*(==|!=|<=|>=|<|>)\s*(-?\d+)(?![.\w])"
    )
    lr = len_cmp_re.search(rn)
    la = len_cmp_re.search(an)
    if lr and la and lr.group(1) == la.group(1):
        if rn[:lr.start()] == an[:la.start()] and rn[lr.end():] == an[la.end():]:
            pair = frozenset({(lr.group(2), int(lr.group(3))), (la.group(2), int(la.group(3)))})
            if pair in (
                frozenset({("==", 0), ("<=", 0)}),
                frozenset({("!=", 0), (">", 0)}),
                frozenset({(">", 0), (">=", 1)}),
                frozenset({("<", 1), ("==", 0)}),
                frozenset({(">=", 0), (">", -1)}),
            ):
                return ("condition_boundary", "medium", "长度返回值通常非负，该零值边界变换疑似等价（除非自定义类型可返回负数）")

    # 5. 整数域单步边界平移：> N <-> >= N+1, < N <-> <= N-1
    int_cmp_re = re.compile(r"(==|!=|<=|>=|<|>)\s*(-?\d+)(?![.\w])")
    mr_list = list(int_cmp_re.finditer(rn))
    ma_list = list(int_cmp_re.finditer(an))
    if len(mr_list) == len(ma_list) == 1:
        ir, ia = mr_list[0], ma_list[0]
        if rn[:ir.start()] == an[:ia.start()] and rn[ir.end():] == an[ia.end():]:
            op_r, val_r = ir.group(1), int(ir.group(2))
            op_a, val_a = ia.group(1), int(ia.group(2))
            shifted = (
                (op_r == ">" and op_a == ">=" and val_a == val_r + 1)
                or (op_r == ">=" and op_a == ">" and val_r == val_a + 1)
                or (op_r == "<" and op_a == "<=" and val_a == val_r - 1)
                or (op_r == "<=" and op_a == "<" and val_r == val_a - 1)
            )
            if shifted:
                return ("condition_boundary", "medium", f"整数域边界平移疑似等价（{op_r} {val_r} ↔ {op_a} {val_a}）；若允许浮点/小数输入则不等价")
    return None


_GO_SENTINEL_ERR_RE = re.compile(
    r"^var\s+(Err[A-Z]\w*)\s*=\s*(errors\.New|fmt\.Errorf)\s*\((.*)\)\s*;?$"
)
_GO_STR_LIT_ONLY_RE = re.compile(r'^(?:"(?:\\.|[^"\\])*"|`[^`]*`)$')
_GO_PRIVATE_STR_CONST_RE = re.compile(
    r'^const\s+([a-z][A-Za-z0-9_]*)(?:\s+string)?\s*=\s*("(?:\\.|[^"\\])*"|`[^`]*`)\s*;?$'
)
_GO_PRIV_CONST_UNSAFE_RE = re.compile(
    r'[/%\[\]{}:\\^$*+?()|]|\b(?:select|insert|update|delete|from|where|join|drop|alter|create|union)\b',
    re.IGNORECASE,
)


def _split_go_top_level_args(arg_str: str) -> list[str] | None:
    """按顶层逗号切分 Go 函数调用参数（正确跳过引号、反引号与嵌套括号）。"""
    args: list[str] = []
    buf: list[str] = []
    depth = 0
    in_dq = False
    in_raw = False
    escaped = False
    for ch in arg_str:
        if in_dq:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_dq = False
            continue
        if in_raw:
            buf.append(ch)
            if ch == "`":
                in_raw = False
            continue
        if ch == '"':
            in_dq = True
            buf.append(ch)
        elif ch == "`":
            in_raw = True
            buf.append(ch)
        elif ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                return None
            buf.append(ch)
        elif ch == "," and depth == 0:
            part = "".join(buf).strip()
            if not part:
                return None
            args.append(part)
            buf = []
        else:
            buf.append(ch)
    if in_dq or in_raw or depth != 0:
        return None
    tail = "".join(buf).strip()
    if tail:
        args.append(tail)
    return args


def _check_go_sentinel_or_private_const_equiv(
    rem_raw: list[str],
    add_raw: list[str],
    ext: str,
) -> dict | None:
    """仅对 .go 文件识别严格静态等价的哨兵错误纯文案微调与未导出纯标识符字符串常量微调。"""
    if ext != ".go":
        return None
    rem_code = [ln for ln in (_strip_c_style_comments(x).strip() for x in rem_raw) if ln]
    add_code = [ln for ln in (_strip_c_style_comments(x).strip() for x in add_raw) if ln]
    if len(rem_code) != 1 or len(add_code) != 1:
        return None
    r_line, a_line = rem_code[0], add_code[0]

    mr_err = _GO_SENTINEL_ERR_RE.match(r_line)
    ma_err = _GO_SENTINEL_ERR_RE.match(a_line)
    if mr_err and ma_err and mr_err.group(1) == ma_err.group(1) and mr_err.group(2) == ma_err.group(2):
        fn_name = mr_err.group(2)
        r_args = _split_go_top_level_args(mr_err.group(3))
        a_args = _split_go_top_level_args(ma_err.group(3))
        if r_args and a_args and len(r_args) == len(a_args):
            if _GO_STR_LIT_ONLY_RE.match(r_args[0]) and _GO_STR_LIT_ONLY_RE.match(a_args[0]):
                if fn_name == "errors.New" and len(r_args) == 1 and r_args[0] != a_args[0]:
                    return {
                        "signal_priority": 1,
                        "signal_tier": "medium",
                        "mutant_category": "error_message",
                        "equivalence_risk": "medium",
                        "equivalence_reasons": [
                            "Go sentinel errors.New message-only mutation preserves variable identity for errors.Is"
                        ],
                        "sentinel_or_const_equivalent": True,
                        "non_scorable_equivalent": True,
                    }
                if fn_name == "fmt.Errorf" and r_args[0] != a_args[0]:
                    rest_same = all(
                        re.sub(r"\s+", " ", rx).strip() == re.sub(r"\s+", " ", ax).strip()
                        for rx, ax in zip(r_args[1:], a_args[1:])
                    )
                    if rest_same and _extract_format_verbs([r_args[0]]) == _extract_format_verbs([a_args[0]]):
                        return {
                            "signal_priority": 1,
                            "signal_tier": "medium",
                            "mutant_category": "error_message",
                            "equivalence_risk": "medium",
                            "equivalence_reasons": [
                                "Go sentinel fmt.Errorf message-only mutation preserves variable identity and format verbs"
                            ],
                            "sentinel_or_const_equivalent": True,
                            "non_scorable_equivalent": True,
                        }

    mr_const = _GO_PRIVATE_STR_CONST_RE.match(r_line)
    ma_const = _GO_PRIVATE_STR_CONST_RE.match(a_line)
    if mr_const and ma_const and mr_const.group(1) == ma_const.group(1):
        r_lit, a_lit = mr_const.group(2), ma_const.group(2)
        if r_lit != a_lit:
            r_inner = r_lit[1:-1]
            a_inner = a_lit[1:-1]
            if (
                r_inner
                and a_inner
                and not _GO_PRIV_CONST_UNSAFE_RE.search(r_inner)
                and not _GO_PRIV_CONST_UNSAFE_RE.search(a_inner)
            ):
                return {
                    "signal_priority": 2,
                    "signal_tier": "low",
                    "mutant_category": "constant_or_sentinel",
                    "equivalence_risk": "high",
                    "equivalence_reasons": [
                        "Go unexported pure string constant message-only mutation with no path/SQL/regex/JSON/format syntax"
                    ],
                    "sentinel_or_const_equivalent": True,
                    "non_scorable_equivalent": True,
                }
    return None


def _assess_mutant_signal_and_equivalence(patch_text: str, rel_file: str = "") -> dict:
    """分析变异补丁的行为信号优先级、变异类别与等价风险（仅 Go 哨兵文案与未导出纯字符串常量判静态非计分等价）。"""
    ext = Path(rel_file).suffix.lower() if rel_file else ""
    rem_raw_top: list[str] = []
    add_raw_top: list[str] = []
    for ln in patch_text.splitlines():
        if ln.startswith("---") or ln.startswith("+++"):
            continue
        if ln.startswith("-"):
            rem_raw_top.append(ln[1:])
        elif ln.startswith("+"):
            add_raw_top.append(ln[1:])
    go_equiv = _check_go_sentinel_or_private_const_equiv(rem_raw_top, add_raw_top, ext)
    if go_equiv is not None:
        return go_equiv
    res = _assess_mutant_signal_and_equivalence_core(patch_text, rel_file=rel_file)
    res.setdefault("sentinel_or_const_equivalent", False)
    res.setdefault("non_scorable_equivalent", False)
    return res


def _assess_mutant_signal_and_equivalence_core(patch_text: str, rel_file: str = "") -> dict:
    """分析变异补丁的行为信号优先级、变异类别与等价风险（仅做排序与提示，绝不豁免 Python 等通用常量）。"""
    ext = Path(rel_file).suffix.lower() if rel_file else ""
    is_c_style = (ext in _C_STYLE_EXTS_FOR_SIGNAL) if ext else ("::" in patch_text or "fmt." in patch_text or "log." in patch_text or "console." in patch_text or "=>" in patch_text or "&&" in patch_text or "||" in patch_text or "#[arg(" in patch_text)
    rem_raw: list[str] = []
    add_raw: list[str] = []
    for ln in patch_text.splitlines():
        if ln.startswith("---") or ln.startswith("+++"):
            continue
        if ln.startswith("-"):
            rem_raw.append(ln[1:])
        elif ln.startswith("+"):
            add_raw.append(ln[1:])

    rem_info = [_strip_comments_and_mask_strings(x, is_c_style) for x in rem_raw]
    add_info = [_strip_comments_and_mask_strings(x, is_c_style) for x in add_raw]
    rem_info = [it for it in rem_info if it[0]]
    add_info = [it for it in add_info if it[0]]

    rem_clean = [it[0] for it in rem_info]
    add_clean = [it[0] for it in add_info]
    rem_masked = [it[1] for it in rem_info]
    add_masked = [it[1] for it in add_info]
    rem_lits = [lit for it in rem_info for lit in it[2]]
    add_lits = [lit for it in add_info for lit in it[2]]
    joined_masked = "\n".join(rem_masked + add_masked)

    # 纯调试日志或 CLI 帮助文案判定（绝不吞掉同行的控制流或错误路径变化）
    all_lines_clean = rem_clean + add_clean
    all_log_or_help = bool(all_lines_clean) and all(
        (_PURE_LOG_CALL_RE.search(ln) or _HELP_ATTR_LINE_RE.search(ln))
        and not _FATAL_OR_ERR_LOG_RE.search(ln)
        for ln in all_lines_clean
    )
    if all_log_or_help:
        norm_rem = [re.sub(r"\s+", " ", s).strip() for s in rem_masked]
        norm_add = [re.sub(r"\s+", " ", s).strip() for s in add_masked]
        if norm_rem == norm_add and _extract_format_verbs(rem_lits) == _extract_format_verbs(add_lits):
            return {
                "signal_priority": 2,
                "signal_tier": "low",
                "mutant_category": "debug_log_or_help",
                "equivalence_risk": "high",
                "equivalence_reasons": ["仅调试日志或 CLI 帮助文案字符串改动，结构与格式化占位符未变"],
            }
        delta_toks = _extract_delta_tokens("\n".join(rem_masked), "\n".join(add_masked))
        if not any(t in _CMP_OP_TOKENS or _BOOL_LOGIC_TOKEN_RE.match(t) or _CONTROL_FLOW_KW_RE.match(t) for t in delta_toks):
            return {
                "signal_priority": 2,
                "signal_tier": "low",
                "mutant_category": "debug_log_or_help",
                "equivalence_risk": "low",
                "equivalence_reasons": ["仅调试日志输出级别或参数变化，未改变业务控制流与返回路径"],
            }

    # 仅错误构造文案变化（格式占位符须完全一致，防 %w -> %v 误判；绝不豁免哨兵/错误）
    if (
        len(rem_info) == len(add_info) >= 1
        and all(_ERR_MSG_CALL_RE.search(rc) and _ERR_MSG_CALL_RE.search(ac) for rc, ac in zip(rem_clean, add_clean))
    ):
        norm_rem = [re.sub(r"\s+", " ", s).strip() for s in rem_masked]
        norm_add = [re.sub(r"\s+", " ", s).strip() for s in add_masked]
        if norm_rem == norm_add and rem_lits != add_lits:
            if _extract_format_verbs(rem_lits) == _extract_format_verbs(add_lits):
                return {
                    "signal_priority": 1,
                    "signal_tier": "medium",
                    "mutant_category": "error_message",
                    "equivalence_risk": "medium",
                    "equivalence_reasons": ["仅错误构造文案变化且占位符未变；若调用方仅用类型或 errors.Is 判定身份，则可能等价"],
                }
            return {
                "signal_priority": 0,
                "signal_tier": "high",
                "mutant_category": "return_or_error_path",
                "equivalence_risk": "none",
                "equivalence_reasons": [],
            }

    # 单行对单行的语义等价模式检测（代数恒等、交换律、布尔恒等、整数平移、长度零值比较）
    if len(rem_masked) == len(add_masked) >= 1:
        eq_hits: list[tuple[str, str, str]] = []
        all_eq = True
        for rm, am in zip(rem_masked, add_masked):
            if re.sub(r"\s+", " ", rm).strip() == re.sub(r"\s+", " ", am).strip():
                continue
            hit = _detect_pair_equivalence_risk(rm, am)
            if hit is None:
                all_eq = False
                break
            eq_hits.append(hit)
        if all_eq and eq_hits:
            worst = max(eq_hits, key=lambda h: _EQUIV_RISK_RANK[h[1]])
            prio = 2 if worst[1] == "high" else 1
            tier = "low" if prio == 2 else "medium"
            return {
                "signal_priority": prio,
                "signal_tier": tier,
                "mutant_category": worst[0],
                "equivalence_risk": worst[1],
                "equivalence_reasons": sorted({h[2] for h in eq_hits}),
            }

    # 常量/哨兵值修改：保留在 medium(1)、equivalence_risk=none，绝不豁免或降级为 low
    is_const_or_sentinel = bool(rem_clean or add_clean) and all(
        _CONST_OR_SENTINEL_LINE_RE.search(ln) for ln in (rem_clean + add_clean)
    )
    if is_const_or_sentinel:
        return {
            "signal_priority": 1,
            "signal_tier": "medium",
            "mutant_category": "constant_or_sentinel",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }

    # 依据真实差异 token 判定高信号行为变异（控制流/边界/逻辑/算术/返回错误路径）
    delta_toks = _extract_delta_tokens("\n".join(rem_masked), "\n".join(add_masked))
    if any(t in _CMP_OP_TOKENS for t in delta_toks):
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "condition_boundary",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if any(_RETURN_ERR_KW_RE.match(t) for t in delta_toks):
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "return_or_error_path",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if any(_BOOL_LOGIC_TOKEN_RE.match(t) for t in delta_toks):
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "boolean_logic",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if any(_CONTROL_FLOW_KW_RE.match(t) for t in delta_toks):
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "control_flow",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if any(t in _ARITH_OP_TOKENS for t in delta_toks):
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "arithmetic_operator",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if _RETURN_ERR_KW_RE.search(joined_masked) and rem_lits == add_lits and delta_toks:
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "return_or_error_path",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if len(rem_clean) != len(add_clean) and not all_log_or_help:
        return {
            "signal_priority": 0,
            "signal_tier": "high",
            "mutant_category": "control_flow",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    if _LOW_SIGNAL_HELP_LOG_RE.search(joined_masked) and not _CONTROL_FLOW_KW_RE.search(joined_masked):
        return {
            "signal_priority": 2,
            "signal_tier": "low",
            "mutant_category": "debug_log_or_help",
            "equivalence_risk": "low",
            "equivalence_reasons": ["仅日志或帮助属性相关改动"],
        }
    if rem_lits != add_lits:
        return {
            "signal_priority": 1,
            "signal_tier": "medium",
            "mutant_category": "literal_value",
            "equivalence_risk": "none",
            "equivalence_reasons": [],
        }
    return {
        "signal_priority": 1,
        "signal_tier": "medium",
        "mutant_category": "call_or_behavior",
        "equivalence_risk": "none",
        "equivalence_reasons": [],
    }


def _mutant_signal_priority(patch_text: str, rel_file: str = "") -> int:
    return int(_assess_mutant_signal_and_equivalence(patch_text, rel_file=rel_file)["signal_priority"])


def _build_surviving_mutant_advice(
    mut: dict,
    *,
    is_orphan: bool = False,
    fallback_cmd_desc: str = "",
) -> dict:
    """为存活变异体生成信号等级、等价风险说明与可执行补测建议。"""
    mfile = str(mut.get("file") or "")
    mline = int(mut.get("line") or 1)
    info = dict(_assess_mutant_signal_and_equivalence(str(mut.get("patch_text") or ""), rel_file=mfile))
    reasons = list(info["equivalence_reasons"])
    cat = info["mutant_category"]
    eq_risk = info["equivalence_risk"]
    loc = f"{mfile}:{mline}"

    if is_orphan:
        if _EQUIV_RISK_RANK[eq_risk] < _EQUIV_RISK_RANK["medium"]:
            eq_risk = "medium"
        orphan_reason = "变异位于静态不可达孤岛符号内，现有入口测试无法触发"
        if orphan_reason not in reasons:
            reasons.insert(0, orphan_reason)
        suggestion = f"在 {loc} 所在孤岛符号处确认是否应接入主调用链并补充入口测试；若为遗留死代码则应清理"
        waive_reason = "不可达孤岛符号内的变异体幸存，已附等价/可达性说明并归入工程覆盖附录账本"
    elif cat == "debug_log_or_help":
        suggestion = f"低价值日志/帮助文案变异（{loc}）：若该文本属对外 CLI/日志契约，请补输出断言；否则优先补齐高价值控制流与边界变异测试"
        waive_reason = "低价值日志或帮助文案变异幸存，建议优先关注高价值行为变异并已归入工程覆盖附录账本"
    elif cat in ("arithmetic_identity", "boolean_identity", "comparison_commute"):
        suggestion = f"强疑似等价变换（{loc}）：{reasons[0] if reasons else '核实类型重载/副作用差异'}；核实无语义差异后可记录，若存在边界差异请补断言"
        waive_reason = f"强疑似等价变换幸存（{reasons[0] if reasons else cat}），已归入工程覆盖附录账本"
    elif cat == "error_message":
        suggestion = f"仅错误消息文案变化（{loc}）：若文案属对外契约，请补错误文本断言（如 err.Error()）；若仅用 errors.Is/类型匹配哨兵身份，请核实后记录（不豁免哨兵）"
        waive_reason = "错误消息文案变异幸存（占位符未变，可能等价于仅判错误身份的调用），已归入工程覆盖附录账本"
    elif cat == "condition_boundary" and eq_risk == "medium":
        suggestion = f"边界条件疑似等价平移（{loc}）：{reasons[0] if reasons else '核实数值域'}；若输入允许浮点/小数或负长度，请补临界值之间的输入断言差异"
        waive_reason = f"边界条件疑似等价平移幸存（{reasons[0] if reasons else cat}），已归入工程覆盖附录账本"
    elif cat == "condition_boundary":
        suggestion = f"在 {loc} 附近补充边界值测试：分别构造使条件取临界值与邻近值的输入，断言分支行为差异"
        waive_reason = "未锁死的细粒度分支边界变异幸存，已附补测建议并归入工程覆盖附录账本"
    elif cat == "return_or_error_path":
        suggestion = f"构造触发 {loc} 返回/错误路径的用例，精确断言返回值或错误状态（区分成功与失败分支）"
        waive_reason = "局部快验未覆盖的返回/错误路径变异幸存，已附补测建议并归入工程覆盖附录账本"
    elif cat == "boolean_logic":
        suggestion = f"在 {loc} 处补充真值表/短路组合用例，分别覆盖使各子条件独立为真/假的输入并断言结果"
        waive_reason = "局部快验未锁死的布尔逻辑组合变异幸存，已附补测建议并归入工程覆盖附录账本"
    elif cat == "arithmetic_operator":
        suggestion = f"在 {loc} 处补充非恒等元输入用例（避开 0 和 1），精确断言计算结果以击杀运算符号变异"
        waive_reason = "局部快验未锁死的算术运算变异幸存，已附补测建议并归入工程覆盖附录账本"
    elif cat == "constant_or_sentinel":
        suggestion = f"在 {loc} 处补充直接触发该常量阈值或哨兵身份（如 errors.Is / 精确阈值边界）的用例；不得因常量/哨兵而豁免"
        waive_reason = "局部快验未锁死的常量或哨兵变异幸存（未豁免），已附补测建议并归入工程覆盖附录账本"
    elif cat == "control_flow":
        suggestion = f"构造进入并跳过 {loc} 所在控制流分支的用例，断言可观察输出或状态差异"
        waive_reason = "局部快验未锁死的细粒度控制流变异幸存，已附补测建议并归入工程覆盖附录账本"
    elif cat == "literal_value":
        suggestion = f"在 {loc} 处补充断言精确输出/阈值/协议字段值的用例，区分变更前后的字面量差异"
        waive_reason = "局部快验未锁死的字面量变异幸存，已附补测建议并归入工程覆盖附录账本"
    else:
        suggestion = f"在 {loc} 处补充端到端行为断言，确保变异前后可观察输出或状态出现差异"
        waive_reason = "局部快验未锁死的行为变异幸存，已附补测建议并归入工程覆盖附录账本"

    if fallback_cmd_desc:
        suggestion += f"；可用回退验证命令：`{fallback_cmd_desc}`"

    info["equivalence_risk"] = eq_risk
    info["equivalence_reasons"] = reasons
    info["test_suggestion"] = suggestion
    info["waive_reason"] = waive_reason
    return info


def _resolve_max_mutants_per_branch(total_validated: int) -> int:
    raw = os.environ.get("OSMP_MAX_MUTANTS_PER_BRANCH", "").strip()
    if raw:
        try:
            val = int(raw)
            return max(0, val)
        except ValueError:
            pass
    if total_validated > DEFAULT_SYNTH_DENSITY_CAP_THRESHOLD:
        return DEFAULT_MAX_MUTANTS_PER_BRANCH
    return 0


def _prune_redundant_branch_mutants(
    validated_mutants: list[dict],
    req_branches: list[dict],
    mutatable_hunks: list[dict],
    critical_ports: list[str],
    plan: dict,
    cand_syms_by_file: dict[str, list[dict]],
    max_per_unit: int,
) -> tuple[list[dict], int]:
    """在保证 100% 生产决策分支、100% 可变异 Hunk 与 100% critical_ports 覆盖的前提下，按行为信号优先级与等价风险收敛同分支冗余变异体。"""
    if max_per_unit <= 0 or len(validated_mutants) <= max_per_unit:
        return validated_mutants, 0

    branches_by_file: dict[str, list[dict]] = {}
    for br in req_branches:
        branches_by_file.setdefault(br["file"], []).append(br)
    hunks_by_file: dict[str, list[tuple[int, dict]]] = {}
    for h_idx, h in enumerate(mutatable_hunks):
        hunks_by_file.setdefault(h["file"], []).append((h_idx, h))

    annotated: list[tuple[int, int, int, dict, list[str], list[int], bool]] = []
    for orig_idx, m in enumerate(validated_mutants):
        mfile = m["file"]
        t_lines = m.get("touched_lines") or [m["line"]]
        cov_br = [
            br["id"]
            for br in branches_by_file.get(mfile, ())
            if any(int(br["start_line"]) <= ln <= int(br["end_line"]) for ln in t_lines)
        ]
        cov_hk = [
            h_idx
            for h_idx, h in hunks_by_file.get(mfile, ())
            if any(int(h["cand_start"]) <= ln <= int(h["cand_end"]) for ln in t_lines)
        ]
        is_crit = bool(_match_critical_port_for_mutant(m, critical_ports, plan, cand_syms_by_file))
        sig_info = _assess_mutant_signal_and_equivalence(m.get("patch_text", ""), rel_file=mfile)
        prio = int(sig_info["signal_priority"])
        eq_rank = _EQUIV_RISK_RANK.get(sig_info["equivalence_risk"], 0)
        annotated.append((prio, eq_rank, orig_idx, m, cov_br, cov_hk, is_crit))

    annotated.sort(key=lambda item: (0 if item[6] else 1, item[0], item[1], item[3]["file"], item[3]["line"], item[3]["id"]))
    br_counts: dict[str, int] = {}
    hk_counts: dict[int, int] = {}
    kept_indices: set[int] = set()

    for _prio, _eq_rank, orig_idx, _m, cov_br, cov_hk, is_crit in annotated:
        need_keep = is_crit
        if not need_keep and any(hk_counts.get(hid, 0) == 0 for hid in cov_hk):
            need_keep = True
        if not need_keep and cov_br and any(br_counts.get(bid, 0) < max_per_unit for bid in cov_br):
            need_keep = True
        if not need_keep and not cov_br and cov_hk and any(hk_counts.get(hid, 0) < max_per_unit for hid in cov_hk):
            need_keep = True
        if not need_keep and not cov_br and not cov_hk:
            need_keep = True
        if need_keep:
            kept_indices.add(orig_idx)
            for bid in cov_br:
                br_counts[bid] = br_counts.get(bid, 0) + 1
            for hid in cov_hk:
                hk_counts[hid] = hk_counts.get(hid, 0) + 1

    kept = [m for i, m in enumerate(validated_mutants) if i in kept_indices]
    return kept, len(validated_mutants) - len(kept)


def _resolve_stratified_mutant_cap() -> tuple[int, bool]:
    """返回 (分层封顶阈值, 是否由环境变量显式设置)。默认 400。"""
    raw = os.environ.get("OSMP_STRATIFIED_MUTANT_CAP", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val, True
        except ValueError:
            pass
    return DEFAULT_STRATIFIED_MUTANT_CAP, False


def _apply_stratified_mutant_cap(
    validated_mutants: list[dict],
    req_branches: list[dict],
    mutatable_hunks: list[dict],
    critical_ports: list[str],
    plan: dict,
    cand_syms_by_file: dict[str, list[dict]],
    cap: int,
) -> tuple[list[dict], int]:
    """超大变更分层封顶：关键路径 100% 全跑，每条生产分支/Hunk 至少保留最高信号代表，其余配额优先覆盖未出现代码行。"""
    if cap <= 0 or len(validated_mutants) <= cap:
        return validated_mutants, 0

    branches_by_file: dict[str, list[dict]] = {}
    for br in req_branches:
        branches_by_file.setdefault(br["file"], []).append(br)
    hunks_by_file: dict[str, list[tuple[int, dict]]] = {}
    for h_idx, h in enumerate(mutatable_hunks):
        hunks_by_file.setdefault(h["file"], []).append((h_idx, h))

    annotated: list[tuple[bool, int, int, int, dict, list[str], list[int], tuple[str, int]]] = []
    for orig_idx, m in enumerate(validated_mutants):
        mfile = m["file"]
        mline = int(m.get("line") or 1)
        t_lines = m.get("touched_lines") or [mline]
        cov_br = [
            br["id"]
            for br in branches_by_file.get(mfile, ())
            if any(int(br["start_line"]) <= ln <= int(br["end_line"]) for ln in t_lines)
        ]
        cov_hk = [
            h_idx
            for h_idx, h in hunks_by_file.get(mfile, ())
            if any(int(h["cand_start"]) <= ln <= int(h["cand_end"]) for ln in t_lines)
        ]
        is_crit = bool(_match_critical_port_for_mutant(m, critical_ports, plan, cand_syms_by_file))
        sig_info = _assess_mutant_signal_and_equivalence(m.get("patch_text", ""), rel_file=mfile)
        prio = int(sig_info["signal_priority"])
        eq_rank = _EQUIV_RISK_RANK.get(sig_info["equivalence_risk"], 0)
        annotated.append((is_crit, prio, eq_rank, orig_idx, m, cov_br, cov_hk, (mfile, mline)))

    annotated.sort(key=lambda item: (0 if item[0] else 1, item[1], item[2], item[7][0], item[7][1], str(item[4]["id"])))

    kept_indices: set[int] = set()
    cov_br_set: set[str] = set()
    cov_hk_set: set[int] = set()
    pos_counts: dict[tuple[str, int], int] = {}

    # 第一层（零生产分支/Hunk/关键端口漏检）：全部关键端口 + 每个分支/Hunk 至少留最高信号代表 1 个
    for is_crit, _prio, _eq_rank, orig_idx, _m, cov_br, cov_hk, pos in annotated:
        must_keep = (
            is_crit
            or any(bid not in cov_br_set for bid in cov_br)
            or any(hid not in cov_hk_set for hid in cov_hk)
        )
        if must_keep:
            kept_indices.add(orig_idx)
            cov_br_set.update(cov_br)
            cov_hk_set.update(cov_hk)
            pos_counts[pos] = pos_counts.get(pos, 0) + 1

    # 第二层：按信号优先级填充剩余配额（仍优先补每位置第 2 个代表，不超过 cap）
    if len(kept_indices) < cap:
        extras = [item for item in annotated if item[3] not in kept_indices]
        extras.sort(key=lambda item: (pos_counts.get(item[7], 0), item[1], item[2], item[7][0], item[7][1], str(item[4]["id"])))
        for _is_crit, _prio, _eq_rank, orig_idx, _m, cov_br, cov_hk, pos in extras:
            if len(kept_indices) >= cap:
                break
            kept_indices.add(orig_idx)
            cov_br_set.update(cov_br)
            cov_hk_set.update(cov_hk)
            pos_counts[pos] = pos_counts.get(pos, 0) + 1

    kept = [m for i, m in enumerate(validated_mutants) if i in kept_indices]
    return kept, len(validated_mutants) - len(kept)


def _norm_diff_stmt(line: str, is_py: bool) -> str:
    cleaned = _strip_hash_comments(line) if is_py else _strip_c_style_comments(line)
    collapsed = re.sub(r"\s+", " ", cleaned).strip()
    if not collapsed:
        return ""
    if not is_py:
        collapsed = collapsed.strip("{}").strip()
    collapsed = re.sub(r"^(?:elif|else\s+if)\b", "if", collapsed)
    return collapsed


def _extract_production_diff_branches(
    repo: Path,
    substantive_hunks: list[dict],
    inline_test_spans_by_file: dict[str, list[tuple[int, int]]] | None = None,
    py_tree_cache: dict[str, ast.AST | None] | None = None,
) -> list[dict]:
    branches: list[dict] = []
    seen_keys: set[tuple[str, int, int, str]] = set()
    bare_keywords = frozenset({"else:", "else", "try:", "try", "finally:", "finally"})
    spans_cache: dict[str, list[tuple[int, int]]] = dict(inline_test_spans_by_file or {})
    tree_cache: dict[str, ast.AST | None] = py_tree_cache if py_tree_cache is not None else {}
    file_text_cache: dict[str, tuple[str, list[str]]] = {}

    for shunk in substantive_hunks:
        if not shunk.get("mutatable", True):
            continue
        rel_file = _norm_rel(shunk["file"])
        if not _is_code_file(rel_file) or _is_test_file(rel_file):
            continue
        cached_txt = file_text_cache.get(rel_file)
        if cached_txt is None:
            fpath = repo / rel_file
            if not fpath.is_file():
                continue
            file_text = fpath.read_text(encoding="utf-8", errors="replace")
            file_lines = file_text.splitlines()
            file_text_cache[rel_file] = (file_text, file_lines)
        else:
            file_text, file_lines = cached_txt
        if not file_lines:
            continue
        if rel_file not in spans_cache:
            spans_cache[rel_file] = _detect_inline_test_spans(file_text, rel_file)
        inline_spans = spans_cache[rel_file]
        is_py = Path(rel_file).suffix.lower() == ".py"
        c_start = max(1, int(shunk["cand_start"]))
        c_end = min(len(file_lines), int(shunk["cand_end"]))
        if c_start > c_end:
            continue
        removed_stmts = {
            s for s in (_norm_diff_stmt(ln, is_py) for ln in shunk.get("removed_lines", [])) if s
        }

        def _arm_changed_span(a_start: int, a_end: int) -> tuple[int, int] | None:
            lo = max(c_start, a_start)
            hi = min(c_end, a_end)
            if lo > hi:
                return None
            eff_lo = 0
            eff_hi = 0
            has_new = False
            for ln in range(lo, hi + 1):
                if _line_in_spans(ln, inline_spans):
                    continue
                if eff_lo == 0:
                    eff_lo = ln
                eff_hi = ln
                ns = _norm_diff_stmt(file_lines[ln - 1], is_py)
                if not ns or ns in bare_keywords or ns in removed_stmts:
                    continue
                has_new = True
            return (eff_lo, eff_hi) if (has_new and eff_lo > 0) else None

        raw_arms: list[tuple[int, int, str]] = []
        if is_py:
            if rel_file in tree_cache:
                tree = tree_cache[rel_file]
            else:
                try:
                    tree = ast.parse(file_text)
                except (SyntaxError, ValueError):
                    tree = None
                tree_cache[rel_file] = tree
            if tree is not None:
                def _walk_stmts(stmts: list[ast.stmt]) -> list[tuple[int, int, str]]:
                    found: list[tuple[int, int, str]] = []
                    for st in stmts:
                        st_start = getattr(st, "lineno", 0)
                        st_end = getattr(st, "end_lineno", st_start)
                        if st_end < c_start or st_start > c_end:
                            continue
                        if isinstance(st, ast.If):
                            cur_if: ast.If | None = st
                            first_arm = True
                            while cur_if is not None:
                                b_end = max((getattr(x, "end_lineno", x.lineno) for x in cur_if.body), default=cur_if.lineno)
                                inner_b = [a for a in _walk_stmts(cur_if.body) if _arm_changed_span(a[0], a[1]) is not None]
                                if inner_b:
                                    found.extend(inner_b)
                                elif _arm_changed_span(cur_if.lineno, b_end) is not None:
                                    found.append((cur_if.lineno, b_end, "if" if first_arm else "elif"))
                                first_arm = False
                                if len(cur_if.orelse) == 1 and isinstance(cur_if.orelse[0], ast.If):
                                    cur_if = cur_if.orelse[0]
                                else:
                                    if cur_if.orelse:
                                        e_first = cur_if.orelse[0].lineno
                                        e_start = b_end + 1 if b_end + 1 <= e_first else e_first
                                        e_end = max((getattr(x, "end_lineno", x.lineno) for x in cur_if.orelse), default=e_first)
                                        inner_e = [a for a in _walk_stmts(cur_if.orelse) if _arm_changed_span(a[0], a[1]) is not None]
                                        if inner_e:
                                            found.extend(inner_e)
                                        elif _arm_changed_span(e_start, e_end) is not None:
                                            found.append((e_start, e_end, "else"))
                                    cur_if = None
                        elif isinstance(st, ast.Try):
                            tb_end = max((getattr(x, "end_lineno", x.lineno) for x in st.body), default=st.lineno)
                            inner_t = [a for a in _walk_stmts(st.body) if _arm_changed_span(a[0], a[1]) is not None]
                            if inner_t:
                                found.extend(inner_t)
                            elif _arm_changed_span(st.lineno, tb_end) is not None:
                                found.append((st.lineno, tb_end, "try"))
                            for hnd in st.handlers:
                                h_end = getattr(hnd, "end_lineno", hnd.lineno)
                                inner_h = [a for a in _walk_stmts(hnd.body) if _arm_changed_span(a[0], a[1]) is not None]
                                if inner_h:
                                    found.extend(inner_h)
                                elif _arm_changed_span(hnd.lineno, h_end) is not None:
                                    found.append((hnd.lineno, h_end, "except"))
                            if st.orelse:
                                o_start = st.orelse[0].lineno
                                o_end = max((getattr(x, "end_lineno", x.lineno) for x in st.orelse), default=o_start)
                                if _arm_changed_span(o_start, o_end) is not None:
                                    found.append((o_start, o_end, "try_else"))
                            if st.finalbody:
                                f_start = st.finalbody[0].lineno
                                f_end = max((getattr(x, "end_lineno", x.lineno) for x in st.finalbody), default=f_start)
                                if _arm_changed_span(f_start, f_end) is not None:
                                    found.append((f_start, f_end, "finally"))
                        elif hasattr(ast, "Match") and isinstance(st, ast.Match):
                            for mc in st.cases:
                                mc_start = getattr(mc.pattern, "lineno", st.lineno)
                                mc_end = max((getattr(x, "end_lineno", x.lineno) for x in mc.body), default=mc_start)
                                inner_m = [a for a in _walk_stmts(mc.body) if _arm_changed_span(a[0], a[1]) is not None]
                                if inner_m:
                                    found.extend(inner_m)
                                elif _arm_changed_span(mc_start, mc_end) is not None:
                                    found.append((mc_start, mc_end, "case"))
                        else:
                            for attr in ("body", "orelse"):
                                child = getattr(st, attr, None)
                                if isinstance(child, list):
                                    found.extend(_walk_stmts(child))
                    return found

                raw_arms = _walk_stmts(tree.body)
        else:
            branch_hdr_re = re.compile(
                r"^(?:\}\s*)?(?:else\s+if\b|if\b|else\b|case\b|default\s*:|catch\b|(?:Ok|Err|Some|None)\s*(?:\(|=>))"
            )
            markers: list[tuple[int, str]] = []
            for ln in range(c_start, c_end + 1):
                if _line_in_spans(ln, inline_spans):
                    continue
                s = _strip_c_style_comments(file_lines[ln - 1]).strip()
                m = branch_hdr_re.match(s)
                if m:
                    tok = re.sub(r"[{}():\s]+", "_", m.group(0).strip("} ").strip()).strip("_") or "branch"
                    markers.append((ln, tok))
            for idx_m, (m_ln, m_lbl) in enumerate(markers):
                end_ln = (markers[idx_m + 1][0] - 1) if (idx_m + 1 < len(markers)) else c_end
                end_ln = max(m_ln, end_ln)
                if _arm_changed_span(m_ln, end_ln) is not None:
                    raw_arms.append((m_ln, end_ln, m_lbl))

        for a_start, a_end, lbl in raw_arms:
            span = _arm_changed_span(a_start, a_end)
            if span is None:
                continue
            lo, hi = span
            key = (rel_file, lo, hi, lbl)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            branches.append({
                "id": f"{rel_file}:{lo}-{hi}:{lbl}",
                "file": rel_file,
                "start_line": lo,
                "end_line": hi,
                "kind": lbl,
            })
    return branches


def _match_critical_port_for_mutant(
    mut: dict,
    critical_ports: list[str],
    plan: dict,
    cand_syms_by_file: dict[str, list[dict]],
) -> str:
    if not critical_ports:
        return ""
    mfile = _norm_rel(mut["file"])
    touched = set(mut.get("touched_lines") or [int(mut.get("line") or 1)])
    file_syms = cand_syms_by_file.get(mfile) or []
    containing_syms = [
        s for s in file_syms
        if any(int(s.get("start_line") or 1) <= ln <= int(s.get("end_line") or s.get("start_line") or 1) for ln in touched)
    ]
    containing_tokens: set[str] = set()
    for s in containing_syms:
        sid = str(s.get("id") or "")
        if sid:
            containing_tokens.add(sid)
            after_c = sid.split("::")[-1]
            containing_tokens.add(after_c)
            short = after_c.split(".")[-1].split(":")[-1]
            containing_tokens.add(short)
            containing_tokens.add(f"{mfile}#{short}")

    arch = plan.get("architecture") if isinstance(plan, dict) else None
    mods = arch.get("modules") if isinstance(arch, dict) and isinstance(arch.get("modules"), list) else []
    for cp in critical_ports:
        cp_s = cp.strip()
        if not cp_s:
            continue
        if cp_s in containing_tokens:
            return cp_s
        for mod in mods:
            if not isinstance(mod, dict):
                continue
            mod_id = str(mod.get("id") or "").strip()
            pref = _norm_rel(mod.get("path_prefix", ""))
            if pref and not _matches_whitelist(mfile, [pref]):
                continue
            for port in mod.get("ports") or []:
                if not isinstance(port, dict) or port.get("op") == "remove":
                    continue
                pname = str(port.get("name") or "").strip()
                psyms = [str(x).strip() for x in (port.get("symbols") or []) if str(x).strip()]
                aliases = {
                    pname,
                    f"{mod_id}.{pname}",
                    f"{mod_id}:{pname}",
                    f"{mod_id}#{pname}",
                    *psyms,
                    *(s.split("::")[-1].split(".")[-1].split(":")[-1] for s in psyms),
                }
                if cp_s not in aliases:
                    continue
                port_sym_tokens = set(psyms) | {s.split("::")[-1].split(".")[-1].split(":")[-1] for s in psyms}
                if containing_tokens & port_sym_tokens:
                    return cp_s
                if not port_sym_tokens and pref and _matches_whitelist(mfile, [pref]):
                    return cp_s
    return ""


def _strip_c_style_comments(text: str) -> str:
    out = []
    i, n = 0, len(text)
    in_str = ""
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_str:
            out.append(ch)
            if ch == "\\" and in_str != "`" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == in_str:
                in_str = ""
            i += 1
            continue
        if ch in ('"', "'", "`"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_hash_comments(text: str) -> str:
    out = []
    i, n = 0, len(text)
    in_str = ""
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = ""
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class _PyDocAndAnnotationStripper(ast.NodeTransformer):
    """剥离 Python AST 中的 docstring 与类型注解，保留可执行语义结构。"""

    def _strip_docstring_node(self, node: ast.AST) -> None:
        body = getattr(node, "body", None)
        if not body:
            return
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            new_body = body[1:]
            node.body = new_body if new_body else [ast.Pass()]

    def _strip_arg_annotations(self, args: ast.arguments) -> None:
        all_args: list[ast.arg] = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
        if args.vararg is not None:
            all_args.append(args.vararg)
        if args.kwarg is not None:
            all_args.append(args.kwarg)
        for arg in all_args:
            arg.annotation = None
            arg.type_comment = None

    def visit_Module(self, node: ast.Module) -> ast.AST:
        self._strip_docstring_node(node)
        return self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        self._strip_docstring_node(node)
        return self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        self._strip_docstring_node(node)
        node.returns = None
        node.type_comment = None
        self._strip_arg_annotations(node.args)
        return self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        self._strip_docstring_node(node)
        node.returns = None
        node.type_comment = None
        self._strip_arg_annotations(node.args)
        return self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        node = self.generic_visit(node)
        if node.value is None:
            return ast.copy_location(ast.Pass(), node)
        return ast.copy_location(
            ast.Assign(targets=[node.target], value=node.value, type_comment=None),
            node,
        )


def _strip_py_docstrings_and_annotations(tree: ast.AST) -> ast.AST:
    """移除 Python AST 中的 docstring 与类型注解并补齐位置信息。"""
    stripped = _PyDocAndAnnotationStripper().visit(tree)
    return ast.fix_missing_locations(stripped)


def _normalized_code_sha256(raw_bytes: bytes, rel_file: str) -> str:
    """剥离注释（及 Python docstring/类型注解）并归一化后的源码语义哈希，用于识破空变异与伪变异。"""
    ext = Path(rel_file).suffix.lower()
    text = raw_bytes.decode("utf-8", errors="replace")
    is_c_style = False
    if ext == ".py":
        try:
            tree = ast.parse(text)
            stripped_tree = _strip_py_docstrings_and_annotations(tree)
            return _sha256_bytes(ast.unparse(stripped_tree).encode("utf-8"))
        except (SyntaxError, ValueError):
            pass
        try:
            tokens = []
            for tok in tokenize.tokenize(io.BytesIO(raw_bytes).readline):
                if tok.type in (
                    tokenize.ENCODING, tokenize.ENDMARKER, tokenize.COMMENT,
                    tokenize.NL, tokenize.NEWLINE,
                ):
                    continue
                tokens.append(f"{tok.type}:{tok.string}")
            return _sha256_bytes("\n".join(tokens).encode("utf-8"))
        except (tokenize.TokenError, IndentationError):
            stripped = _strip_hash_comments(text)
    elif ext in (".go", ".rs", ".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx", ".c", ".cc", ".cpp", ".h", ".hpp", ".java", ".kt", ".swift", ".cs", ".scala", ".php"):
        is_c_style = True
        stripped = _strip_c_style_comments(text)
    else:
        stripped = _strip_hash_comments(text)
    # 仅折叠字符串字面量外的连续空白，引号与反斜杠规则与对应剥注释函数对齐
    quotes = ('"', "'", "`") if is_c_style else ('"', "'")
    out: list[str] = []
    i, n = 0, len(stripped)
    in_str = ""
    pending_ws = False
    while i < n:
        ch = stripped[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and in_str != "`" and i + 1 < n:
                out.append(stripped[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = ""
            i += 1
            continue
        if ch.isspace():
            pending_ws = True
            i += 1
            continue
        if pending_ws and out:
            out.append(" ")
        pending_ws = False
        if ch in quotes:
            in_str = ch
        out.append(ch)
        i += 1
    return _sha256_bytes("".join(out).encode("utf-8"))


def _hash_and_check_mutated_bytes(raw_bytes: bytes, rel_file: str) -> tuple[str, bool, str]:
    """合并源码归一化语义哈希与语法预检，避免 Python 变异体重复 ast.parse。"""
    ext = Path(rel_file).suffix.lower()
    if ext == ".py":
        text = raw_bytes.decode("utf-8", errors="replace")
        try:
            tree = ast.parse(text, filename=rel_file)
            compile(tree, rel_file, "exec")
        except (SyntaxError, ValueError) as exc:
            return (
                _normalized_code_sha256(raw_bytes, rel_file),
                False,
                f"COMPILE_ERROR in {rel_file}: {type(exc).__name__}: {exc}",
            )
        stripped_tree = _strip_py_docstrings_and_annotations(tree)
        return _sha256_bytes(ast.unparse(stripped_tree).encode("utf-8")), True, ""
    norm = _normalized_code_sha256(raw_bytes, rel_file)
    syn_ok, syn_err = _check_mutated_bytes_syntax(raw_bytes, rel_file)
    return norm, syn_ok, syn_err


_PREVALIDATE_ORIG_AST_CACHE: dict[
    tuple[str, str, str],
    tuple[bool, str, bool, list[str], list[tuple[int, int, type, ast.stmt]], dict[int, str]],
] = {}
_PREVALIDATE_ORIG_AST_CACHE_LIMIT = 32


def _prevalidate_mutant_chunk_worker(
    task: tuple[str, bytes, str, list[tuple[int, str, bool]]],
) -> list[tuple[int, bool, bool, bool, bool, str]]:
    """顶层可序列化预检 worker：在内存中应用补丁并执行归一化哈希与语法预检（进程内按文件复用原始 AST 与顶层定义）。"""
    rel_file, orig_bytes, before_norm, items = task
    out: list[tuple[int, bool, bool, bool, bool, str]] = []

    fast_enabled = False
    line_sep = "\n"
    orig_had_trailing_nl = False
    orig_lines: list[str] = []
    top_defs: list[tuple[int, int, type, ast.stmt]] = []
    orig_norm_cache: dict[int, str] = {}

    if Path(rel_file).suffix.lower() == ".py" and len(orig_bytes) >= 16384:
        cache_key = (rel_file, before_norm, _sha256_bytes(orig_bytes))
        cached_meta = _PREVALIDATE_ORIG_AST_CACHE.get(cache_key)
        if cached_meta is not None:
            fast_enabled, line_sep, orig_had_trailing_nl, orig_lines, top_defs, orig_norm_cache = cached_meta
        else:
            try:
                orig_text = orig_bytes.decode("utf-8")
                has_alt_nl = any(ch in orig_text for ch in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"))
                has_bare_cr = (b"\r" in orig_bytes and b"\r\n" not in orig_bytes)
                if not has_alt_nl and not has_bare_cr:
                    orig_lines = orig_text.splitlines()
                    orig_had_trailing_nl = orig_text.endswith("\n")
                    line_sep = "\r\n" if b"\r\n" in orig_bytes else "\n"
                    orig_tree = ast.parse(orig_text, filename=rel_file)
                    body = orig_tree.body
                    spans: list[tuple[int, int]] = []
                    for st in body:
                        decs = getattr(st, "decorator_list", None) or ()
                        s_lo = min([st.lineno, *(d.lineno for d in decs)])
                        s_hi = getattr(st, "end_lineno", st.lineno)
                        spans.append((s_lo, s_hi))
                    n_orig_lines = len(orig_lines)
                    for idx, st in enumerate(body):
                        if idx < 1 or not isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            continue
                        lo, hi = spans[idx]
                        prev_hi = spans[idx - 1][1]
                        next_lo = spans[idx + 1][0] if idx + 1 < len(spans) else n_orig_lines + 1
                        if lo < 2 or lo > n_orig_lines or hi < lo or hi > n_orig_lines:
                            continue
                        if getattr(st, "col_offset", 0) != 0 or prev_hi >= lo or hi >= next_lo:
                            continue
                        if orig_lines[lo - 1][:1].isspace():
                            continue
                        if orig_lines[lo - 2].rstrip("\r").endswith("\\"):
                            continue
                        if not all(ln.strip() == "" or ln.lstrip().startswith("#") for ln in orig_lines[hi : next_lo - 1]):
                            continue
                        top_defs.append((lo, hi, type(st), st))
                    fast_enabled = bool(top_defs)
            except (UnicodeDecodeError, SyntaxError, ValueError):
                fast_enabled = False
                top_defs = []
            if len(_PREVALIDATE_ORIG_AST_CACHE) >= _PREVALIDATE_ORIG_AST_CACHE_LIMIT:
                _PREVALIDATE_ORIG_AST_CACHE.pop(next(iter(_PREVALIDATE_ORIG_AST_CACHE)))
            _PREVALIDATE_ORIG_AST_CACHE[cache_key] = (
                fast_enabled,
                line_sep,
                orig_had_trailing_nl,
                orig_lines,
                top_defs,
                orig_norm_cache,
            )

    if fast_enabled:
        n_orig = len(orig_lines)
        for item_idx, patch_text, is_zero_ctx in items:
            mut_lines, final_no_nl, mem_zero_ctx, dirty_span = _apply_unified_patch_lines(
                orig_lines, orig_had_trailing_nl, patch_text
            )
            if mut_lines is None:
                out.append((item_idx, False, False, False, True, ""))
                continue
            use_unidiff_zero = bool(is_zero_ctx and mem_zero_ctx)
            if dirty_span is not None:
                dirty_lo, dirty_hi = dirty_span
                hit_idx = -1
                for td_idx, (lo, hi, _st_type, _orig_st) in enumerate(top_defs):
                    if lo <= dirty_lo and dirty_hi <= hi:
                        hit_idx = td_idx
                        break
                if hit_idx >= 0:
                    lo, hi, st_type, orig_st = top_defs[hit_idx]
                    delta_lines = len(mut_lines) - n_orig
                    slice_end = hi + delta_lines
                    if lo - 1 >= 0 and slice_end > lo - 1 and slice_end <= len(mut_lines):
                        mut_slice = mut_lines[lo - 1 : slice_end]
                        if (
                            mut_slice
                            and not mut_slice[0][:1].isspace()
                            and not mut_slice[-1].rstrip("\r").endswith("\\")
                        ):
                            try:
                                sub_text = "\n".join(mut_slice)
                                sub_text.encode("utf-8")
                                sub_tree = ast.parse(sub_text, filename=rel_file)
                                if len(sub_tree.body) == 1 and type(sub_tree.body[0]) is st_type:
                                    ast.increment_lineno(sub_tree, lo - 1)
                                    compile(sub_tree, rel_file, "exec")
                                    orig_stmt_norm = orig_norm_cache.get(hit_idx)
                                    if orig_stmt_norm is None:
                                        orig_stmt_norm = ast.unparse(
                                            _strip_py_docstrings_and_annotations(copy.deepcopy(orig_st))
                                        )
                                        orig_norm_cache[hit_idx] = orig_stmt_norm
                                    mut_stmt_norm = ast.unparse(
                                        _strip_py_docstrings_and_annotations(sub_tree.body[0])
                                    )
                                    out.append(
                                        (item_idx, True, use_unidiff_zero, mut_stmt_norm != orig_stmt_norm, True, "")
                                    )
                                    continue
                            except (SyntaxError, ValueError):
                                pass
            if not mut_lines:
                mem_after_bytes = b""
            else:
                joined = line_sep.join(mut_lines) + ("" if final_no_nl else line_sep)
                mem_after_bytes = joined.encode("utf-8", errors="surrogateescape")
            after_norm, syn_ok, syn_err = _hash_and_check_mutated_bytes(mem_after_bytes, rel_file)
            out.append((item_idx, True, use_unidiff_zero, after_norm != before_norm, syn_ok, syn_err))
        return out

    for item_idx, patch_text, is_zero_ctx in items:
        mem_after_bytes, mem_zero_ctx = _apply_unified_patch_in_memory(orig_bytes, patch_text)
        if mem_after_bytes is None:
            out.append((item_idx, False, False, False, True, ""))
            continue
        use_unidiff_zero = bool(is_zero_ctx and mem_zero_ctx)
        after_norm, syn_ok, syn_err = _hash_and_check_mutated_bytes(mem_after_bytes, rel_file)
        out.append((item_idx, True, use_unidiff_zero, after_norm != before_norm, syn_ok, syn_err))
    return out


def _prevalidate_mutants_in_memory_parallel(
    items_by_file: dict[str, list[tuple[int, str, bool]]],
    orig_file_cache: dict[str, tuple[bytes, str]],
) -> dict[int, tuple[bool, bool, bool, bool, str]]:
    """批量内存预检：总量 >= 64 时启用多进程按块并行，显著降低大变更 synth/check-harness 启动耗时。"""
    total = sum(len(v) for v in items_by_file.values())
    if total == 0:
        return {}
    max_workers = min(max(1, os.cpu_count() or 4), 6)
    chunk_size = max(16, min(64, (total + max_workers * 2 - 1) // max(1, max_workers * 2)))
    tasks: list[tuple[str, bytes, str, list[tuple[int, str, bool]]]] = []
    for rel_file, items in items_by_file.items():
        orig_bytes, before_norm = orig_file_cache[rel_file]
        for off in range(0, len(items), chunk_size):
            tasks.append((rel_file, orig_bytes, before_norm, items[off : off + chunk_size]))

    results: dict[int, tuple[bool, bool, bool, bool, str]] = {}
    if total >= 64 and len(tasks) >= 2 and max_workers > 1:
        try:
            with concurrent.futures.ProcessPoolExecutor(max_workers=min(max_workers, len(tasks))) as pool:
                for chunk_res in pool.map(_prevalidate_mutant_chunk_worker, tasks):
                    for item_idx, mem_ok, use_z, changed, syn_ok, syn_err in chunk_res:
                        results[item_idx] = (mem_ok, use_z, changed, syn_ok, syn_err)
            return results
        except (OSError, PermissionError, RuntimeError):
            results.clear()

    for task in tasks:
        for item_idx, mem_ok, use_z, changed, syn_ok, syn_err in _prevalidate_mutant_chunk_worker(task):
            results[item_idx] = (mem_ok, use_z, changed, syn_ok, syn_err)
    return results


def _parse_patch_touched_lines(patch_text: str) -> tuple[dict[str, set[int]], bool]:
    """解析 unified diff patch 实际改动的目标文件与原文件行号，并识别是否为 0-context 补丁。"""
    touched: dict[str, set[int]] = {}
    has_context_line = False
    cur_file = ""
    cur_old = 0
    in_hunk = False
    hunk_has_minus = False
    pending_plus_lines: list[int] = []

    def flush_plus():
        nonlocal hunk_has_minus, pending_plus_lines
        if cur_file and not hunk_has_minus and pending_plus_lines:
            for ln in pending_plus_lines:
                touched.setdefault(cur_file, set()).add(max(1, ln))
        hunk_has_minus = False
        pending_plus_lines = []

    for raw in patch_text.splitlines():
        if raw.startswith("--- "):
            flush_plus()
            in_hunk = False
            continue
        if raw.startswith("+++ "):
            flush_plus()
            in_hunk = False
            tgt = raw[4:].strip().strip('"')
            if tgt.startswith("b/"):
                tgt = tgt[2:]
            cur_file = _norm_rel(tgt) if tgt != "/dev/null" else ""
            continue
        m = _HUNK_HEADER_RE.match(raw)
        if m and cur_file:
            flush_plus()
            cur_old = int(m.group(1))
            in_hunk = True
            continue
        if not in_hunk or not cur_file:
            continue
        if raw.startswith("\\"):
            continue
        if raw.startswith("-"):
            hunk_has_minus = True
            touched.setdefault(cur_file, set()).add(max(1, cur_old))
            cur_old += 1
        elif raw.startswith("+"):
            pending_plus_lines.append(max(1, cur_old))
        elif raw.startswith(" ") or raw == "":
            has_context_line = True
            cur_old += 1

    flush_plus()
    return touched, (not has_context_line)


def _write_counterexamples(
    cdir: Path,
    change_name: str,
    base_commit: str,
    plan_sha: str,
    cand_sha: str,
    cand_file_hashes: dict[str, str],
    hard_blocks: list[dict],
    counterexamples: list[dict],
    calibration: dict,
    *,
    screen_only: bool = False,
) -> Path:
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    cal_out = dict(calibration or {})
    cal_out["screen_only"] = bool(screen_only)
    doc = {
        "schema_version": 3,
        "change": change_name,
        "base_commit": base_commit,
        "plan_sha256": plan_sha,
        "cand_tree_sha256": cand_sha,
        "cand_file_hashes": dict(sorted(cand_file_hashes.items())),
        "generated_at": _utc_now(),
        "screen_only": bool(screen_only),
        "hard_blocks": hard_blocks,
        "counterexamples": counterexamples,
        "calibration": cal_out,
    }
    out_path = osmp_dir / "counterexamples.json"
    _atomic_write_json(out_path, doc)
    _try_render_html(cdir)
    return out_path


def _save_synth_snapshots(eph_root: Path, repo: Path, cand_file_hashes: dict[str, str]) -> None:
    snap_root = Path(eph_root).resolve() / "synth-snapshot"
    if snap_root.exists():
        shutil.rmtree(snap_root)
    snap_root.mkdir(parents=True, exist_ok=True)
    for rel, digest in sorted(cand_file_hashes.items()):
        if digest == "__ABSENT__":
            continue
        rel_norm = _norm_rel(rel)
        if not rel_norm:
            continue
        src = repo / rel_norm
        if not src.is_file():
            continue
        dst = snap_root / rel_norm
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _extract_expected_breaks(plan: dict) -> set[str]:
    breaks: set[str] = set()
    raw = plan.get("expected_breaks")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                breaks.add(item.strip())
            elif isinstance(item, dict):
                key = str(item.get("id") or item.get("invariant_id") or item.get("name") or "").strip()
                if key:
                    breaks.add(key)
    return breaks


def _collect_declared_surface(plan: dict) -> list[str]:
    surface: list[str] = []
    seen: set[str] = set()
    for dom in plan.get("domains") or []:
        if not isinstance(dom, dict):
            continue
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict):
                continue
            for t in leaf.get("touches") or []:
                nt = _norm_rel(t)
                if nt and nt not in seen:
                    seen.add(nt)
                    surface.append(nt)
    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for mod in arch.get("modules") or []:
            if not isinstance(mod, dict):
                continue
            if mod.get("op") in ("add", "modify", "remove"):
                pref = _norm_rel(mod.get("path_prefix", ""))
                if pref and pref not in seen:
                    seen.add(pref)
                    surface.append(pref)
    return surface


def _collect_declared_port_symbols(plan: dict) -> set[str]:
    ports: set[str] = set()
    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for mod in arch.get("modules") or []:
            if not isinstance(mod, dict):
                continue
            for port in mod.get("ports") or []:
                if not isinstance(port, dict):
                    continue
                for sym in port.get("symbols") or []:
                    if isinstance(sym, str) and sym.strip():
                        s = sym.strip()
                        ports.add(s)
                        ports.add(s.split(".")[-1].split(":")[-1])
    return ports


def _collect_non_breaking_port_symbols(plan: dict) -> list[tuple[str, set[str]]]:
    """提取 plan 中声明为 breaking: false 且非 remove 的公开端口符号及其模块路径前缀。"""
    result: list[tuple[str, set[str]]] = []
    arch = plan.get("architecture")
    if not isinstance(arch, dict):
        return result
    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        pref = _norm_rel(mod.get("path_prefix", ""))
        if not pref:
            continue
        syms: set[str] = set()
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            if port.get("breaking") is False and port.get("op") != "remove":
                for sym in port.get("symbols") or []:
                    if isinstance(sym, str) and sym.strip():
                        s = sym.strip()
                        syms.add(s)
                        after_colons = s.split("::")[-1]
                        syms.add(after_colons)
                        syms.add(after_colons.split(".")[-1].split(":")[-1])
        if syms:
            result.append((pref, syms))
    return result


def _ce_escalation(ce: dict) -> str:
    """返回反例升级层级：'engineering' | 'agent_repair' | 'human'。
    兼容历史无 escalation 字段的账本：UNDECLARED_BLAST/SURVIVING_MUTANT/ORPHAN_SYMBOL 归入 engineering，其余归入 agent_repair。"""
    if not isinstance(ce, dict):
        return "engineering"
    raw = str(ce.get("escalation") or "").strip().lower()
    if raw in ("engineering", "agent_repair", "human"):
        return raw
    kind = str(ce.get("kind") or "").strip().upper()
    if kind in ("UNDECLARED_BLAST", "SURVIVING_MUTANT", "ORPHAN_SYMBOL"):
        return "engineering"
    return "agent_repair"


def _requires_blocking_closure(ce: dict) -> bool:
    """判断反例是否阻断直通 S5_READY_TO_FOLD（agent_repair 与显式 human 均须闭环；engineering 免审直通）。"""
    return _ce_escalation(ce) in ("agent_repair", "human")


def _requires_human_ruling(ce: dict) -> bool:
    """判断反例是否属于显式人工高层拍板项（仅 escalation == 'human'）。"""
    return _ce_escalation(ce) == "human"


def _derive_symbol_law_target(rel_file: str, line_no: int, cand_syms_by_file: dict) -> str:
    """在 cand_syms_by_file 中定位包含或最接近 line_no 的符号，返回 file#short_name。"""
    rf = _norm_rel(rel_file)
    if not rf:
        return ""
    syms = cand_syms_by_file.get(rf) or []
    if not syms:
        return rf
    target_line = int(line_no or 1)
    containing = [
        s for s in syms
        if int(s.get("start_line") or 1) <= target_line <= int(s.get("end_line") or s.get("start_line") or 1)
    ]
    if containing:
        chosen = min(
            containing,
            key=lambda s: (
                int(s.get("end_line") or s.get("start_line") or 1) - int(s.get("start_line") or 1),
                int(s.get("start_line") or 1),
                str(s.get("id") or ""),
            ),
        )
    else:
        chosen = min(
            syms,
            key=lambda s: (
                min(
                    abs(target_line - int(s.get("start_line") or 1)),
                    abs(target_line - int(s.get("end_line") or s.get("start_line") or 1)),
                ),
                int(s.get("start_line") or 1),
                str(s.get("id") or ""),
            ),
        )
    sid = str(chosen.get("id") or "").strip()
    short_name = sid.split("::")[-1].strip() if sid else ""
    if ":" in short_name:
        short_name = short_name.split(":")[-1].strip()
    if "#" in short_name:
        short_name = short_name.split("#")[-1].strip()
    return f"{rf}#{short_name}" if short_name else rf


def _prune_empty_scratch_ancestors(
    scratch_root: Path,
    deleted_rels: list[str],
    cand_root: Path | None = None,
) -> None:
    if not deleted_rels:
        return
    try:
        root_res = scratch_root.resolve()
    except OSError:
        return
    cand_ancestors: set[str] = set()
    for rel in deleted_rels:
        parts = [p for p in _norm_rel(rel).split("/") if p]
        for depth in range(1, len(parts)):
            cand_ancestors.add("/".join(parts[:depth]))
    for rel_dir in sorted(cand_ancestors, key=lambda p: (-p.count("/"), p)):
        if cand_root is not None and (cand_root / rel_dir).exists():
            continue
        dst_dir = scratch_root / rel_dir
        if not dst_dir.is_dir() or dst_dir.is_symlink():
            continue
        try:
            dst_res = dst_dir.resolve()
        except OSError:
            continue
        if dst_res == root_res or root_res not in dst_res.parents:
            continue
        try:
            dst_dir.rmdir()
        except OSError:
            continue


def _sync_cand_to_scratch(repo: Path, scratch: Path, base_commit: str, rel_cdir: str) -> tuple[bool, str, dict[str, bytes | None]]:
    ok_wt, err_wt = _ensure_worktree_at(repo, scratch, base_commit, reuse_if_clean=False)
    if not ok_wt:
        return False, err_wt, {}
    scratch_proj = _worktree_project_root(scratch, repo)
    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)
    snapshot: dict[str, bytes | None] = {}
    deleted_rels: list[str] = []
    for rel in changed:
        src = repo / rel
        dst = scratch_proj / rel
        if src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            raw = src.read_bytes()
            dst.write_bytes(raw)
            try:
                shutil.copymode(src, dst)
            except OSError:
                pass
            snapshot[rel] = raw
        else:
            if dst.is_file() or dst.is_symlink():
                dst.unlink()
            deleted_rels.append(rel)
            snapshot[rel] = None
    _prune_empty_scratch_ancestors(scratch_proj, deleted_rels, cand_root=repo)
    return True, "", snapshot


def _restore_scratch_files(scratch: Path, rel_files: list[str], snapshot: dict[str, bytes | None], base_tree: Path) -> None:
    unlinked_rels: list[str] = []
    for rel in rel_files:
        dst = scratch / rel
        if rel in snapshot:
            raw = snapshot[rel]
            if raw is None:
                if dst.exists() or dst.is_symlink():
                    dst.unlink()
                unlinked_rels.append(rel)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(raw)
                _bump_file_mtime_monotonic(dst)
        else:
            src_base = base_tree / rel
            if src_base.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src_base.read_bytes())
                _bump_file_mtime_monotonic(dst)
            elif dst.exists() or dst.is_symlink():
                dst.unlink()
                unlinked_rels.append(rel)
    _prune_empty_scratch_ancestors(scratch, unlinked_rels)


def _collect_proven_verify_scripts(harness_dir: Path, proven_orders: dict[str, dict]) -> list[Path]:
    scripts: list[Path] = []
    seen: set[Path] = set()
    for wo_id in sorted(proven_orders.keys()):
        leaves = proven_orders[wo_id].get("leaves") or []
        for sp in _resolve_wo_verify_scripts(harness_dir, wo_id, leaves):
            rp = sp.resolve()
            if rp not in seen:
                seen.add(rp)
                scripts.append(sp)
    return scripts


def _find_missing_proven_verify_orders(
    harness_dir: Path,
    proven_orders: dict[str, dict],
) -> list[tuple[str, list[str]]]:
    """返回已在 .osmp/proven 结单但在仓外 harness/ 缺失对应 wo_*_verify 脚本的工单及触及文件清单。"""
    missing: list[tuple[str, list[str]]] = []
    for wo_id in sorted(proven_orders.keys()):
        order = proven_orders[wo_id]
        leaves = order.get("leaves") or []
        if not _resolve_wo_verify_scripts(harness_dir, wo_id, leaves):
            touches = [_norm_rel(str(t)) for t in (order.get("touches") or []) if isinstance(t, str) and str(t).strip()]
            missing.append((wo_id, touches))
    return missing


_MAX_GO_FALLBACK_CONSUMER_PKGS = 8
_GO_RUNNABLE_TEST_RE = re.compile(r"^func\s+(?:Test(?!Main\b)|Fuzz|Example)(?![a-z])\w*\s*\(", re.MULTILINE)


def _go_file_is_build_ignored(text: str) -> bool:
    """检查 Go 文件头部（package 声明前）是否带有 ignore 构建约束。"""
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("//go:build"):
            expr = s[len("//go:build"):].strip()
            if expr == "ignore" or ("||" not in expr and "ignore" in [t.strip() for t in expr.split("&&")]):
                return True
            continue
        if s.startswith("// +build") or s.startswith("//+build"):
            body = re.sub(r"^//\s*\+build\s*", "", s)
            if "ignore" in body.split():
                return True
            continue
        if s.startswith("//") or s.startswith("/*"):
            continue
        if re.match(r"^package\b", s):
            break
    return False


def _go_file_has_runnable_test(text: str) -> bool:
    """判定 Go *_test.go 是否含至少一个顶层 Test/Fuzz/Example 可运行测试函数（排除 TestMain 与接收器方法）。"""
    in_block = False
    in_raw = False
    cleaned_lines: list[str] = []
    for raw in text.splitlines():
        code, in_block, in_raw = _go_strip_line_comments_and_strings(raw, in_block, in_raw)
        cleaned_lines.append(code)
    return bool(_GO_RUNNABLE_TEST_RE.search("\n".join(cleaned_lines)))


def _extract_go_imports(text: str) -> list[str]:
    """按 Go 词法规则仅从 package 声明后的 import 声明块提取导入路径（忽略注释与普通代码字符串）。"""
    n = len(text)
    i = 0

    def _skip_ws_comments(pos: int) -> int:
        while pos < n:
            ch = text[pos]
            if ch.isspace() or ch == ";":
                pos += 1
                continue
            if ch == "/" and pos + 1 < n and text[pos + 1] == "/":
                pos += 2
                while pos < n and text[pos] != "\n":
                    pos += 1
                continue
            if ch == "/" and pos + 1 < n and text[pos + 1] == "*":
                end = text.find("*/", pos + 2)
                pos = n if end == -1 else end + 2
                continue
            break
        return pos

    def _read_quoted(pos: int) -> tuple[str | None, int]:
        ch = text[pos]
        if ch == "`":
            end = text.find("`", pos + 1)
            if end == -1:
                return None, n
            return text[pos + 1:end], end + 1
        if ch == '"':
            j = pos + 1
            buf: list[str] = []
            while j < n:
                c = text[j]
                if c == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                    continue
                if c == '"':
                    return "".join(buf), j + 1
                buf.append(c)
                j += 1
            return None, n
        return None, pos

    def _read_ident(pos: int) -> tuple[str, int]:
        j = pos
        while j < n and (text[j].isalnum() or text[j] in ("_", ".")):
            j += 1
        return text[pos:j], j

    i = _skip_ws_comments(i)
    tok, j = _read_ident(i)
    if tok != "package":
        return []
    i = _skip_ws_comments(j)
    _pkg_name, i = _read_ident(i)

    imports: list[str] = []
    seen: set[str] = set()
    while True:
        i = _skip_ws_comments(i)
        if i >= n:
            break
        kw, j = _read_ident(i)
        if kw != "import":
            break
        i = _skip_ws_comments(j)
        if i >= n:
            break
        if text[i] == "(":
            i += 1
            while True:
                i = _skip_ws_comments(i)
                if i >= n:
                    break
                if text[i] == ")":
                    i += 1
                    break
                if text[i] in ('"', "`"):
                    imp_path, i = _read_quoted(i)
                else:
                    alias, j2 = _read_ident(i)
                    if not alias:
                        i += 1
                        continue
                    i = _skip_ws_comments(j2)
                    if i < n and text[i] in ('"', "`"):
                        imp_path, i = _read_quoted(i)
                    else:
                        continue
                if imp_path and imp_path not in seen:
                    seen.add(imp_path)
                    imports.append(imp_path)
        else:
            if text[i] in ('"', "`"):
                imp_path, i = _read_quoted(i)
            else:
                alias, j2 = _read_ident(i)
                if not alias:
                    break
                i = _skip_ws_comments(j2)
                if i < n and text[i] in ('"', "`"):
                    imp_path, i = _read_quoted(i)
                else:
                    break
            if imp_path and imp_path not in seen:
                seen.add(imp_path)
                imports.append(imp_path)
    return imports


def _parse_go_module_path(go_mod_path: Path) -> str:
    try:
        gm_txt = go_mod_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for raw in gm_txt.splitlines():
        line = raw.split("//", 1)[0].strip()
        mm = re.match(r"^module\s+(\S+)", line)
        if mm:
            return mm.group(1).strip().strip('"').strip("`")
    return ""


def _is_go_no_test_files_only(argv: list[str], stdout: str) -> bool:
    """判定 go test 输出是否全为 [no test files]（零真实执行用例）。"""
    if len(argv) < 2 or argv[0] != "go" or argv[1] != "test":
        return False
    out = stdout or ""
    if "[no test files]" not in out:
        return False
    for ln in out.splitlines():
        s = ln.strip()
        if s.startswith("ok\t") or s.startswith("ok ") or s == "PASS" or s.startswith("--- PASS:"):
            return False
    return True


def _build_go_module_import_graph(mod_dir: Path, mod_path: str) -> dict:
    """扫描单个 Go 模块内全部包（不按目录名如 durabletest 排除），构建导入图与可运行测试包集合。"""
    mod_res = mod_dir.resolve()
    pkg_has_runnable_tests: dict[str, bool] = {}
    direct_test_importers: dict[str, set[str]] = {}
    direct_prod_importers: dict[str, set[str]] = {}

    for root, dirs, files in os.walk(mod_res):
        cur_res = Path(root).resolve()
        if cur_res != mod_res and "go.mod" in files:
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_WALK_DIRS and not d.startswith("."))
        go_files = sorted(f for f in files if f.endswith(".go"))
        if not go_files:
            continue
        rel_pkg = "." if cur_res == mod_res else cur_res.relative_to(mod_res).as_posix()
        cur_imp = mod_path if rel_pkg == "." else f"{mod_path}/{rel_pkg}"
        has_test = False
        for gf in go_files:
            try:
                txt = (cur_res / gf).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if _go_file_is_build_ignored(txt):
                continue
            is_t = gf.endswith("_test.go")
            if is_t and not has_test and _go_file_has_runnable_test(txt):
                has_test = True
            for imp in _extract_go_imports(txt):
                if imp == mod_path or imp.startswith(mod_path + "/"):
                    if imp == cur_imp:
                        continue
                    target_map = direct_test_importers if is_t else direct_prod_importers
                    target_map.setdefault(imp, set()).add(rel_pkg)
        if has_test:
            pkg_has_runnable_tests[rel_pkg] = True
    return {
        "pkg_has_runnable_tests": pkg_has_runnable_tests,
        "direct_test_importers": direct_test_importers,
        "direct_prod_importers": direct_prod_importers,
    }


def _find_go_module_for_file(repo: Path, rel_path: str) -> tuple[Path, str, str] | None:
    """向上查找文件所属 go.mod 模块，返回 (mod_dir_resolved, mod_path, rel_pkg)。"""
    norm = _norm_rel(rel_path)
    if not norm:
        return None
    repo_res = Path(repo).resolve()
    fp = (repo_res / norm).resolve()
    try:
        fp.relative_to(repo_res)
    except ValueError:
        return None
    pkg_dir = fp.parent if fp.suffix else fp
    mod_dir = pkg_dir
    while True:
        if (mod_dir / "go.mod").is_file():
            break
        if mod_dir == repo_res or mod_dir.parent == mod_dir:
            return None
        mod_dir = mod_dir.parent
    mod_path = _parse_go_module_path(mod_dir / "go.mod")
    if not mod_path:
        return None
    rel_pkg = "." if pkg_dir == mod_dir else pkg_dir.relative_to(mod_dir).as_posix()
    return mod_dir, mod_path, rel_pkg


def _compute_go_reverse_dep_closure(
    mod_dir: Path,
    mod_path: str,
    target_rel_pkg: str,
    _go_mod_cache: dict[Path, dict] | None = None,
) -> set[str]:
    """计算 Go 包在模块内的反向依赖闭包（B import A, C import B => A 的反向闭包为 {A, B, C}）。"""
    mod_res = Path(mod_dir).resolve()
    graph = _go_mod_cache.get(mod_res) if _go_mod_cache is not None else None
    if graph is None:
        graph = _build_go_module_import_graph(mod_res, mod_path)
        if _go_mod_cache is not None:
            _go_mod_cache[mod_res] = graph
    prod_imps = graph["direct_prod_importers"]
    test_imps = graph["direct_test_importers"]

    closure: set[str] = {target_rel_pkg}
    target_imp = mod_path if target_rel_pkg == "." else f"{mod_path}/{target_rel_pkg}"
    dq: deque[str] = deque([target_imp])
    visited_imps: set[str] = {target_imp}
    while dq:
        cur_imp = dq.popleft()
        # 消费测试包 import 当前包时，亦属于反向依赖闭包，但不继续向外传递其 test 依赖
        for t_pkg in test_imps.get(cur_imp, ()):
            closure.add(t_pkg)
        for p_pkg in prod_imps.get(cur_imp, ()):
            closure.add(p_pkg)
            nxt_imp = mod_path if p_pkg == "." else f"{mod_path}/{p_pkg}"
            if nxt_imp not in visited_imps:
                visited_imps.add(nxt_imp)
                dq.append(nxt_imp)
    return closure


_GO_REVERSE_CLOSURE_FALLBACK_REASONS = frozenset({
    "go_list_unavailable",
    "go_list_failed",
    "go_list_timeout",
    "go_list_parse_error",
    "go_list_empty",
    "go_list_incomplete",
    "go_list_no_repo_files",
    "go_list_cwd_missing",
})


def _is_go_script_disjoint_by_reverse_closure(
    entry: dict,
    mut_file: str,
    dep_info: dict | None,
    repo: Path,
    _go_mod_cache: dict[Path, dict] | None = None,
) -> bool:
    """仅在确证为单模块固定 Go 包测试且其 touches/目标包与变异包反向依赖闭包完全不相交时返回 True。"""
    norm_mut = _norm_rel(mut_file)
    if not norm_mut or Path(norm_mut).suffix.lower() != ".go":
        return False
    touches = [_norm_rel(str(t)) for t in (entry.get("touches") or []) if _norm_rel(str(t))]
    if not touches:
        return False
    if _matches_whitelist(norm_mut, touches):
        return False
    # 含非 Go 文件、通配符或 go.mod/go.sum 一律保守执行
    for t in touches:
        if any(ch in t for ch in ("*", "?", "[")):
            return False
        if Path(t).suffix.lower() != ".go":
            return False

    # 必须是已识别为纯 go_test（无跨语言/混合脚本依赖），且目标包均不含 ./... 通配
    if not isinstance(dep_info, dict) or dep_info.get("kind") != "go_test":
        return False
    # 仅在 go list 未能产出完整闭包时回退静态导入图；已检出 os/exec、plugin、cgo 外部 include 等隐式依赖须保守执行
    if str(dep_info.get("reason") or "") not in _GO_REVERSE_CLOSURE_FALLBACK_REASONS:
        return False
    pkg_patterns = list(dep_info.get("pkg_patterns") or [])
    if not pkg_patterns:
        return False
    if any("..." in str(p) or "*" in str(p) or "?" in str(p) for p in pkg_patterns):
        return False

    mut_mod = _find_go_module_for_file(repo, norm_mut)
    if mut_mod is None:
        return False
    mut_mod_dir, mut_mod_path, mut_rel_pkg = mut_mod

    repo_res = Path(repo).resolve()
    cwd_rel = str(dep_info.get("cwd_rel") or ".")
    run_cwd = (repo_res if cwd_rel in ("", ".") else (repo_res / cwd_rel)).resolve()
    try:
        run_cwd.relative_to(repo_res)
    except ValueError:
        return False

    script_pkgs: set[str] = set()
    for t in touches:
        t_mod = _find_go_module_for_file(repo, t)
        if t_mod is None or t_mod[0] != mut_mod_dir:
            return False
        script_pkgs.add(t_mod[2])

    for pat in pkg_patterns:
        p_str = str(pat).strip()
        if not p_str:
            return False
        if p_str.startswith("./") or p_str == ".":
            pkg_dir = (run_cwd / p_str).resolve()
        elif p_str == mut_mod_path:
            pkg_dir = mut_mod_dir
        elif p_str.startswith(mut_mod_path + "/"):
            pkg_dir = (mut_mod_dir / p_str[len(mut_mod_path) + 1 :]).resolve()
        else:
            return False
        try:
            rel_p = "." if pkg_dir == mut_mod_dir else pkg_dir.relative_to(mut_mod_dir).as_posix()
        except ValueError:
            return False
        script_pkgs.add(rel_p)

    if not script_pkgs:
        return False
    rev_closure = _compute_go_reverse_dep_closure(
        mut_mod_dir, mut_mod_path, mut_rel_pkg, _go_mod_cache=_go_mod_cache
    )
    return script_pkgs.isdisjoint(rev_closure)


def _discover_go_fallback_pkg_test(
    repo: Path,
    fpath: Path,
    _go_mod_cache: dict[Path, dict] | None = None,
) -> tuple[str, list[str], str] | None:
    """推导 Go 文件的只读 fallback 测试命令：优先同包可运行测试；若无（如 durabletest），查找实际消费测试包（不按名称排除）。"""
    pkg_dir = fpath.parent
    mod_dir = pkg_dir
    repo_res = repo.resolve()
    while True:
        if (mod_dir / "go.mod").is_file():
            break
        if mod_dir.resolve() == repo_res or mod_dir.parent == mod_dir:
            return None
        mod_dir = mod_dir.parent
    mod_res = mod_dir.resolve()
    pkg_res = pkg_dir.resolve()
    rel_mod = "." if mod_res == repo_res else mod_res.relative_to(repo_res).as_posix()
    rel_pkg = "." if pkg_res == mod_res else pkg_res.relative_to(mod_res).as_posix()
    pkg_arg = "." if rel_pkg == "." else f"./{rel_pkg}"

    same_pkg_test_files = sorted(pkg_dir.glob("*_test.go"))
    has_non_ignored_same_pkg_test = False
    for tf in same_pkg_test_files:
        try:
            ttxt = tf.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if _go_file_is_build_ignored(ttxt):
            continue
        has_non_ignored_same_pkg_test = True
        if _go_file_has_runnable_test(ttxt):
            tag = f"fallback_pkg:go:{rel_mod}:{pkg_arg}"
            return tag, ["go", "test", "-count=1", pkg_arg], rel_mod

    mod_path = _parse_go_module_path(mod_res / "go.mod")
    if mod_path:
        graph = _go_mod_cache.get(mod_res) if _go_mod_cache is not None else None
        if graph is None:
            graph = _build_go_module_import_graph(mod_res, mod_path)
            if _go_mod_cache is not None:
                _go_mod_cache[mod_res] = graph
        pkg_has_tests = graph["pkg_has_runnable_tests"]
        test_imps = graph["direct_test_importers"]
        prod_imps = graph["direct_prod_importers"]

        target_imp = mod_path if rel_pkg == "." else f"{mod_path}/{rel_pkg}"
        dq: deque[tuple[str, int]] = deque([(target_imp, 0)])
        visited_imps: set[str] = {target_imp}
        best_dist: int | None = None
        tier0_pkgs: set[str] = set()
        tier1_pkgs: set[str] = set()

        while dq:
            cur_imp, dist = dq.popleft()
            if best_dist is not None and dist > best_dist:
                break
            hit_t = {p for p in test_imps.get(cur_imp, ()) if p != rel_pkg and pkg_has_tests.get(p)}
            hit_p = {p for p in prod_imps.get(cur_imp, ()) if p != rel_pkg and p not in hit_t and pkg_has_tests.get(p)}
            if hit_t or hit_p:
                best_dist = dist
                tier0_pkgs.update(hit_t)
                tier1_pkgs.update(hit_p)
                continue
            for nxt_pkg in sorted(prod_imps.get(cur_imp, ())):
                nxt_imp = mod_path if nxt_pkg == "." else f"{mod_path}/{nxt_pkg}"
                if nxt_imp not in visited_imps:
                    visited_imps.add(nxt_imp)
                    dq.append((nxt_imp, dist + 1))

        def _fmt_pkg(rp: str) -> str:
            return "." if rp == "." else f"./{rp}"

        ordered_consumers = (
            sorted(_fmt_pkg(p) for p in tier0_pkgs)
            + sorted(_fmt_pkg(p) for p in (tier1_pkgs - tier0_pkgs))
        )[:_MAX_GO_FALLBACK_CONSUMER_PKGS]
        if ordered_consumers:
            tag = f"fallback_pkg:go:{rel_mod}:{','.join(ordered_consumers)}"
            return tag, ["go", "test", "-count=1", *ordered_consumers], rel_mod

    if has_non_ignored_same_pkg_test:
        tag = f"fallback_pkg:go:{rel_mod}:{pkg_arg}"
        return tag, ["go", "test", "-count=1", pkg_arg], rel_mod
    return None


def _discover_fallback_pkg_test_for_file(
    repo: Path,
    rel_file: str,
    _go_mod_cache: dict[Path, dict] | None = None,
) -> tuple[str, list[str], str] | None:
    """为缺失仓外 wo_*_verify 的已证文件推导只读包级原生测试命令（不向候选树写入任何测试文件）。"""
    rel = _norm_rel(rel_file)
    if not rel:
        return None
    fpath = repo / rel
    if not fpath.is_file():
        return None
    ext = fpath.suffix.lower()
    if ext == ".go":
        return _discover_go_fallback_pkg_test(repo, fpath, _go_mod_cache=_go_mod_cache)
    if ext == ".py":
        stem = fpath.stem
        for cand_rel in (f"tests/test_{stem}.py", str((fpath.parent / f"test_{stem}.py").relative_to(repo).as_posix())):
            if (repo / cand_rel).is_file():
                return f"fallback_pkg:py:{cand_rel}", [sys.executable, "-m", "unittest", cand_rel], "."
        return None
    if ext == ".rs" and (repo / "Cargo.toml").is_file():
        return "fallback_pkg:rs:lib", ["cargo", "test", "--lib"], "."
    return None


def _collect_proven_verify_entries(harness_dir: Path, proven_orders: dict[str, dict]) -> list[dict]:
    entries_by_path: dict[Path, dict] = {}
    ordered_entries: list[dict] = []
    has_elapsed: set[Path] = set()
    for wo_id in sorted(proven_orders.keys()):
        order = proven_orders[wo_id]
        leaves = order.get("leaves") or []
        touches = [str(t) for t in (order.get("touches") or []) if isinstance(t, str) and t.strip()]
        raw_elapsed = order.get("verify_elapsed_sec")
        valid_elapsed: float | None = None
        if isinstance(raw_elapsed, (int, float)) and not isinstance(raw_elapsed, bool):
            val = float(raw_elapsed)
            if math.isfinite(val) and val > 0:
                valid_elapsed = val
        for sp in _resolve_wo_verify_scripts(harness_dir, wo_id, leaves):
            rp = sp.resolve()
            if rp not in entries_by_path:
                entry = {
                    "script": sp,
                    "touches": [],
                    "elapsed_sec": valid_elapsed if valid_elapsed is not None else 5.0,
                }
                if valid_elapsed is not None:
                    has_elapsed.add(rp)
                entries_by_path[rp] = entry
                ordered_entries.append(entry)
            elif rp not in has_elapsed and valid_elapsed is not None:
                entries_by_path[rp]["elapsed_sec"] = valid_elapsed
                has_elapsed.add(rp)
            entry = entries_by_path[rp]
            for t in touches:
                if t not in entry["touches"]:
                    entry["touches"].append(t)
    return ordered_entries


_GENERIC_ENTRY_STEMS = frozenset({
    "main", "lib", "mod", "index", "init", "__init__", "__main__",
})
_SKIP_WALK_DIRS = frozenset({
    ".git", "__pycache__", "node_modules", ".venv", "venv", "target", "dist", "build", ".tox", ".mypy_cache", ".pytest_cache",
})


def _parse_cargo_toml_basic(toml_path: Path) -> tuple[str, set[str], list[str]]:
    """解析 Cargo.toml 的 package.name、依赖包名集合与本地 path 依赖列表（优先 tomllib，回退轻量段解析）。"""
    try:
        raw_bytes = toml_path.read_bytes()
    except OSError:
        return "", set(), []
    pkg_name = ""
    dep_names: set[str] = set()
    dep_paths: list[str] = []
    parsed = None
    try:
        import tomllib  # type: ignore[import-not-found]
        parsed = tomllib.loads(raw_bytes.decode("utf-8", errors="replace"))
    except Exception:
        parsed = None

    if isinstance(parsed, dict):
        pkg_sec = parsed.get("package")
        if isinstance(pkg_sec, dict) and isinstance(pkg_sec.get("name"), str):
            pkg_name = pkg_sec["name"].strip()

        def _collect_dep_table(tbl: object) -> None:
            if not isinstance(tbl, dict):
                return
            for k, v in tbl.items():
                dep_key = str(k).strip()
                if dep_key:
                    dep_names.add(dep_key)
                if isinstance(v, dict):
                    real_pkg = v.get("package")
                    if isinstance(real_pkg, str) and real_pkg.strip():
                        dep_names.add(real_pkg.strip())
                    p_val = v.get("path")
                    if isinstance(p_val, str) and p_val.strip():
                        dep_paths.append(p_val.strip())

        for sec_name in ("dependencies", "dev-dependencies", "build-dependencies"):
            _collect_dep_table(parsed.get(sec_name))
        tgt_sec = parsed.get("target")
        if isinstance(tgt_sec, dict):
            for tgt_cfg in tgt_sec.values():
                if isinstance(tgt_cfg, dict):
                    for sec_name in ("dependencies", "dev-dependencies", "build-dependencies"):
                        _collect_dep_table(tgt_cfg.get(sec_name))
        return pkg_name, dep_names, dep_paths

    cur_sec = ""
    for raw_ln in raw_bytes.decode("utf-8", errors="replace").splitlines():
        ln = _strip_hash_comments(raw_ln).strip()
        if not ln:
            continue
        sec_m = re.match(r"^\[([^\]]+)\]$", ln)
        if sec_m:
            cur_sec = sec_m.group(1).strip()
            continue
        if cur_sec == "package":
            nm = re.match(r'^name\s*=\s*["\']([^"\']+)["\']', ln)
            if nm:
                pkg_name = nm.group(1).strip()
        elif "dependencies" in cur_sec:
            km = re.match(r"^([A-Za-z0-9_-]+)\s*=\s*(.+)$", ln)
            if km:
                dep_names.add(km.group(1).strip())
                rhs = km.group(2)
                pm = re.search(r'\bpath\s*=\s*["\']([^"\']+)["\']', rhs)
                if pm:
                    dep_paths.append(pm.group(1).strip())
                pkgm = re.search(r'\bpackage\s*=\s*["\']([^"\']+)["\']', rhs)
                if pkgm:
                    dep_names.add(pkgm.group(1).strip())
    return pkg_name, dep_names, dep_paths


def _discover_workspace_package_dag(repo_path: Path, plan: dict | None = None) -> dict:
    """跨语言发现工作区子包/模块边界与包级依赖图（Cargo/npm/Go/Python/Maven/Gradle/CMake + plan.architecture）。"""
    repo_root = Path(repo_path).resolve()
    packages: dict[str, dict] = {}
    name_to_dirs: dict[str, set[str]] = {}
    go_modules: list[tuple[str, str]] = []

    def _reg_pkg(rel_dir: str, name: str, ecosystem: str) -> None:
        d = _norm_rel(rel_dir) if rel_dir and rel_dir != "." else ""
        entry = packages.setdefault(d, {"dir": d, "names": set(), "ecosystems": set(), "raw_dep_names": set(), "raw_dep_dirs": set()})
        entry["ecosystems"].add(ecosystem)
        if name:
            entry["names"].add(name)
            name_to_dirs.setdefault(name, set()).add(d)
            norm_n = name.replace("-", "_")
            name_to_dirs.setdefault(norm_n, set()).add(d)

    if repo_root.is_dir():
        for root, dirs, files in os.walk(repo_root):
            rel_root = _norm_rel(str(Path(root).relative_to(repo_root))) if Path(root) != repo_root else ""
            if rel_root.startswith("openspec/") or rel_root == "openspec":
                dirs[:] = []
                continue
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_WALK_DIRS and not d.startswith("."))
            fset = set(files)
            cur_p = Path(root)

            if "Cargo.toml" in fset:
                c_name, c_deps, c_paths = _parse_cargo_toml_basic(cur_p / "Cargo.toml")
                if c_name:
                    _reg_pkg(rel_root, c_name, "cargo")
                    packages[rel_root]["raw_dep_names"].update(c_deps)
                    for dp in c_paths:
                        resolved_dp = (cur_p / dp).resolve()
                        try:
                            rel_dp = _norm_rel(str(resolved_dp.relative_to(repo_root)))
                            packages[rel_root]["raw_dep_dirs"].add("" if rel_dp == "." else rel_dp)
                        except ValueError:
                            pass

            if "package.json" in fset:
                try:
                    pj = json.loads((cur_p / "package.json").read_text(encoding="utf-8", errors="replace"))
                except (OSError, ValueError):
                    pj = None
                if isinstance(pj, dict):
                    p_name = str(pj.get("name") or "").strip()
                    if p_name or rel_root:
                        _reg_pkg(rel_root, p_name or Path(rel_root).name, "npm")
                        for dsec in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                            dtbl = pj.get(dsec)
                            if isinstance(dtbl, dict):
                                packages[rel_root]["raw_dep_names"].update(str(k).strip() for k in dtbl.keys() if str(k).strip())

            if "go.mod" in fset:
                try:
                    gm_txt = (cur_p / "go.mod").read_text(encoding="utf-8", errors="replace")
                except OSError:
                    gm_txt = ""
                mm = re.search(r"^\s*module\s+(\S+)", gm_txt, re.MULTILINE)
                if mm:
                    mod_path = mm.group(1).strip()
                    go_modules.append((rel_root, mod_path))
                    _reg_pkg(rel_root, mod_path, "go")

            if "pyproject.toml" in fset:
                try:
                    import tomllib  # type: ignore[import-not-found]
                    pp = tomllib.loads((cur_p / "pyproject.toml").read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    pp = None
                if isinstance(pp, dict) and isinstance(pp.get("project"), dict):
                    proj = pp["project"]
                    py_name = str(proj.get("name") or "").strip()
                    if py_name:
                        _reg_pkg(rel_root, py_name, "python")
                        for dep_spec in (proj.get("dependencies") or []):
                            if isinstance(dep_spec, str):
                                dm = re.match(r"^\s*([A-Za-z0-9_.-]+)", dep_spec)
                                if dm:
                                    packages[rel_root]["raw_dep_names"].add(dm.group(1))

            if "pom.xml" in fset:
                try:
                    pom_txt = (cur_p / "pom.xml").read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pom_txt = ""
                aids = re.findall(r"<artifactId>\s*([^<\s]+)\s*</artifactId>", pom_txt)
                if aids and rel_root:
                    _reg_pkg(rel_root, aids[0], "maven")
                    packages[rel_root]["raw_dep_names"].update(aids[1:])

            for gf in ("build.gradle", "build.gradle.kts"):
                if gf in fset and rel_root:
                    try:
                        g_txt = (cur_p / gf).read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        g_txt = ""
                    _reg_pkg(rel_root, Path(rel_root).name, "gradle")
                    for pm in re.findall(r'project\s*\(\s*["\']:([^"\']+)["\']\s*\)', g_txt):
                        sub_dir = _norm_rel(pm.replace(":", "/"))
                        packages[rel_root]["raw_dep_dirs"].add(sub_dir)
                        packages[rel_root]["raw_dep_names"].add(Path(sub_dir).name)

        if go_modules:
            for gm_dir, gm_path in go_modules:
                gm_abs = (repo_root / gm_dir) if gm_dir else repo_root
                for root, dirs, files in os.walk(gm_abs):
                    dirs[:] = sorted(d for d in dirs if d not in _SKIP_WALK_DIRS and not d.startswith("."))
                    go_files = [f for f in files if f.endswith(".go") and not f.endswith("_test.go")]
                    if not go_files:
                        continue
                    sub_rel = _norm_rel(str(Path(root).relative_to(repo_root))) if Path(root) != repo_root else ""
                    sub_in_mod = _norm_rel(str(Path(root).relative_to(gm_abs))) if Path(root) != gm_abs else ""
                    full_imp = f"{gm_path}/{sub_in_mod}" if sub_in_mod else gm_path
                    _reg_pkg(sub_rel, full_imp, "go")
                    for gf in files:
                        if not gf.endswith(".go"):
                            continue
                        try:
                            gt = (Path(root) / gf).read_text(encoding="utf-8", errors="ignore")
                        except OSError:
                            continue
                        for imp in re.findall(r'"([^"\s]+)"', gt):
                            if imp == gm_path or imp.startswith(gm_path + "/"):
                                packages[sub_rel]["raw_dep_names"].add(imp)

    # 仅在已发现多物理子包目录，或无物理清单但 plan.architecture 声明了不同目录模块时补充架构边
    pkg_rev_adj: dict[str, set[str]] = {d: set() for d in packages}
    for d, info in packages.items():
        for dep_d in info["raw_dep_dirs"]:
            if dep_d in packages and dep_d != d:
                pkg_rev_adj.setdefault(dep_d, set()).add(d)
        for dep_n in info["raw_dep_names"]:
            for target_d in name_to_dirs.get(dep_n, ()):
                if target_d != d:
                    pkg_rev_adj.setdefault(target_d, set()).add(d)
            for target_d in name_to_dirs.get(dep_n.replace("-", "_"), ()):
                if target_d != d:
                    pkg_rev_adj.setdefault(target_d, set()).add(d)

    sorted_pkg_dirs = sorted((d for d in packages.keys() if d), key=lambda x: (-len(x), x))
    has_root_pkg = "" in packages

    def _file_to_pkg(rel_file: str) -> str | None:
        nf = _norm_rel(rel_file)
        if not nf:
            return None
        for pd in sorted_pkg_dirs:
            if nf == pd or nf.startswith(pd + "/"):
                return pd
        return "" if has_root_pkg else None

    if isinstance(plan, dict) and isinstance(plan.get("architecture"), dict) and len(packages) >= 2:
        arch = plan["architecture"]
        mod_to_pkg: dict[str, str] = {}
        for m in (arch.get("modules") or []):
            if not isinstance(m, dict) or m.get("op") == "remove":
                continue
            mid = str(m.get("id") or "").strip()
            mpref = _norm_rel(str(m.get("path_prefix") or ""))
            if mid and mpref:
                mp = _file_to_pkg(mpref)
                if mp is not None:
                    mod_to_pkg[mid] = mp
        for edge in (arch.get("edges") or []):
            if not isinstance(edge, dict) or edge.get("op") == "remove":
                continue
            p_from = mod_to_pkg.get(str(edge.get("from") or "").strip())
            p_to = mod_to_pkg.get(str(edge.get("to") or "").strip())
            if p_from is not None and p_to is not None and p_from != p_to:
                pkg_rev_adj.setdefault(p_to, set()).add(p_from)

    rev_pkg_closure: dict[str, set[str]] = {}
    for pd in packages:
        vis = {pd}
        dq: deque[str] = deque([pd])
        while dq:
            cur = dq.popleft()
            for nxt in pkg_rev_adj.get(cur, ()):
                if nxt not in vis:
                    vis.add(nxt)
                    dq.append(nxt)
        rev_pkg_closure[pd] = vis

    pkg_leaf_rank: dict[str, int] = {
        pd: max(0, len(rev_pkg_closure.get(pd, {pd})) - 1)
        for pd in packages
    }
    return {
        "packages": packages,
        "rev_pkg_closure": rev_pkg_closure,
        "pkg_leaf_rank": pkg_leaf_rank,
        "file_to_pkg": _file_to_pkg,
        "multi_package": len(packages) >= 2,
    }


def _is_isolated_binary_entrypoint(rel_file: str, pkg_dir: str | None) -> bool:
    nf = _norm_rel(rel_file)
    p = Path(nf)
    if p.name == "__main__.py":
        return True
    if p.suffix.lower() == ".rs":
        sub = nf[len(pkg_dir) + 1:] if (pkg_dir and nf.startswith(pkg_dir + "/")) else nf
        if sub == "src/main.rs" or sub.startswith("src/bin/"):
            return True
    return False


def _extract_structured_import_refs(rel_file: str, text: str) -> tuple[set[str], set[str]]:
    """提取源码中的结构化模块导入标识符与显式文件名/相对路径引用，避免全文词干误匹配。"""
    ext = Path(rel_file).suffix.lower()
    mod_tokens: set[str] = set()
    path_refs: set[str] = set()

    for m_path in re.findall(r'["\']([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,6})["\']', text):
        np = _norm_rel(m_path)
        if np:
            path_refs.add(np)
            path_refs.add(Path(np).name)

    if ext in (".sh", ".bash"):
        for m_sh in re.findall(r"\b([A-Za-z0-9_./-]+\.(?:py|sh|rs|go|ts|js))\b", text):
            np = _norm_rel(m_sh)
            if np:
                path_refs.add(np)
                path_refs.add(Path(np).name)

    in_go_imp = False
    for raw_ln in text.splitlines():
        s = raw_ln.strip()
        if not s or s.startswith(("//", "/*", "*")):
            continue
        if ext == ".py":
            if s.startswith("#"):
                continue
            s_clean = _strip_hash_comments(s).strip()
            m_from = re.match(r"^from\s+([.\w]+)\s+import\s+(.+)$", s_clean)
            if m_from:
                mod_part = m_from.group(1).strip(".")
                if mod_part:
                    for seg in mod_part.split("."):
                        if seg:
                            mod_tokens.add(seg)
                    path_refs.add(mod_part.replace(".", "/") + ".py")
                imp_part = m_from.group(2).strip("()")
                for item in imp_part.split(","):
                    tok = item.strip().split(" as ")[0].strip()
                    if tok and tok != "*":
                        mod_tokens.add(tok)
                continue
            m_imp = re.match(r"^import\s+(.+)$", s_clean)
            if m_imp:
                for item in m_imp.group(1).split(","):
                    base = item.strip().split(" as ")[0].strip()
                    for seg in base.split("."):
                        if seg:
                            mod_tokens.add(seg)
                    if "." in base:
                        path_refs.add(base.replace(".", "/") + ".py")
                continue
            for m_dyn in re.findall(r"(?:import_module|SourceFileLoader)\s*\(\s*['\"]([^'\"]+)['\"]", s_clean):
                for seg in m_dyn.strip(".").split("."):
                    if seg:
                        mod_tokens.add(seg)
        elif ext == ".rs":
            s_clean = _strip_c_style_comments(s).strip()
            m_rs = re.match(r"^(?:pub(?:\s*\([^)]*\))?\s+)?(?:use|mod|extern\s+crate)\s+([^;{]+)", s_clean)
            if m_rs:
                for tok in re.findall(r"[A-Za-z_]\w*", m_rs.group(1)):
                    if tok not in ("crate", "self", "super", "as", "pub"):
                        mod_tokens.add(tok)
            for m_inc in re.findall(r'(?:include!|#\[\s*path\s*=)\s*\(?\s*"([^"]+)"', s_clean):
                np = _norm_rel(str((Path(rel_file).parent / m_inc)))
                if np:
                    path_refs.add(np)
                    path_refs.add(Path(np).name)
        elif ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
            s_clean = _strip_c_style_comments(s).strip()
            for m_js in re.findall(r"""(?:from|require\s*\(|import\s*\()\s*['"]([^'"]+)['"]""", s_clean):
                if m_js.startswith("."):
                    resolved = _norm_rel(str(Path(rel_file).parent / m_js))
                    if resolved:
                        path_refs.add(resolved)
                        for cand_ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
                            path_refs.add(resolved + cand_ext)
                            path_refs.add(resolved + "/index" + cand_ext)
                else:
                    for seg in m_js.split("/"):
                        if seg and not seg.startswith("@"):
                            mod_tokens.add(seg)
        elif ext == ".go":
            s_clean = _strip_c_style_comments(s).strip()
            if in_go_imp:
                if ")" in s_clean:
                    in_go_imp = False
                for gq in re.findall(r'"([^"]+)"', s_clean):
                    path_refs.add(gq)
                    mod_tokens.add(gq.split("/")[-1])
                continue
            if re.match(r"^import\s*\(", s_clean):
                in_go_imp = True
                continue
            m_go = re.match(r'^import\s+(?:[A-Za-z_]\w*\s+)?"([^"]+)"', s_clean)
            if m_go:
                gq = m_go.group(1)
                path_refs.add(gq)
                mod_tokens.add(gq.split("/")[-1])
        elif ext in (".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"):
            m_inc = re.match(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]', s)
            if m_inc:
                inc_p = _norm_rel(m_inc.group(1))
                path_refs.add(inc_p)
                path_refs.add(Path(inc_p).name)
                rel_inc = _norm_rel(str(Path(rel_file).parent / inc_p))
                if rel_inc:
                    path_refs.add(rel_inc)
        else:
            m_gen = re.match(r"^(?:import|using|require)\s+([A-Za-z0-9_.:/*]+)", s)
            if m_gen:
                for seg in re.split(r"[.:/]", m_gen.group(1)):
                    if seg and seg != "*":
                        mod_tokens.add(seg)

    return mod_tokens, path_refs


def _build_reverse_file_impact_map(
    cand_graph: dict,
    repo: Path | None = None,
    plan: dict | None = None,
    pkg_dag: dict | None = None,
) -> dict[str, set[str]]:
    """构建文件级反向依赖与源码引用传递闭包：changed_file -> {可能受影响的文件集合}。"""
    rev_adj: dict[str, set[str]] = {}
    all_files: set[str] = set()

    def _add_edge(src_file: str, dst_file: str) -> None:
        s = _norm_rel(src_file)
        d = _norm_rel(dst_file)
        if not s or not d:
            return
        all_files.add(s)
        all_files.add(d)
        if s != d:
            rev_adj.setdefault(s, set()).add(d)

    sym_to_file: dict[str, str] = {}
    if isinstance(cand_graph, dict):
        for sym in cand_graph.get("symbols") or []:
            if not isinstance(sym, dict):
                continue
            sid = str(sym.get("id") or "").strip()
            sfile = _norm_rel(sym.get("file") or "")
            if sfile:
                all_files.add(sfile)
            if sid and sfile:
                sym_to_file[sid] = sfile

        for edge in cand_graph.get("call_edges") or []:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                continue
            caller, callee = edge
            f_caller = sym_to_file.get(str(caller or "").strip(), "")
            f_callee = sym_to_file.get(str(callee or "").strip(), "")
            if f_callee and f_caller:
                _add_edge(f_callee, f_caller)

        rw_by_channel: dict[str, dict[str, set[str]]] = {}
        for rw in cand_graph.get("state_rw") or []:
            if not isinstance(rw, dict):
                continue
            ch = str(rw.get("channel") or "").strip()
            op = str(rw.get("op") or "").strip()
            sid = str(rw.get("symbol") or "").strip()
            if not ch or op not in ("read", "write") or not sid:
                continue
            rw_by_channel.setdefault(ch, {"read": set(), "write": set()})[op].add(sid)
        for ch_ops in rw_by_channel.values():
            for writer in ch_ops["write"]:
                f_writer = sym_to_file.get(writer, "")
                if not f_writer:
                    continue
                for reader in ch_ops["read"]:
                    if reader == writer:
                        continue
                    f_reader = sym_to_file.get(reader, "")
                    if f_reader:
                        _add_edge(f_writer, f_reader)

    if repo is not None:
        repo_path = Path(repo)
        if repo_path.is_dir():
            active_dag = pkg_dag if isinstance(pkg_dag, dict) else _discover_workspace_package_dag(repo_path, plan=plan)
            file_to_pkg = active_dag["file_to_pkg"]
            rev_pkg_closure: dict[str, set[str]] = active_dag["rev_pkg_closure"]
            multi_package: bool = bool(active_dag.get("multi_package"))

            proc = subprocess.run(
                ["git", "-C", str(repo_path), "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard"],
                capture_output=True, text=True,
            )
            if proc.returncode == 0:
                raw_paths = proc.stdout.splitlines()
            else:
                raw_paths = []
                for root, dirs, files in os.walk(repo_path):
                    dirs[:] = [d for d in dirs if d not in _SKIP_WALK_DIRS]
                    for fn in files:
                        raw_paths.append(str((Path(root) / fn).relative_to(repo_path)))

            rel_candidates: list[str] = []
            seen_rel: set[str] = set()
            for raw in raw_paths:
                rel = _norm_rel(raw)
                if not rel or rel in seen_rel:
                    continue
                parts = rel.split("/")
                if any(p in _SKIP_WALK_DIRS for p in parts) or rel.startswith("openspec/"):
                    continue
                if not (_is_code_file(rel) or _is_test_file(rel)):
                    continue
                if (repo_path / rel).is_file():
                    seen_rel.add(rel)
                    rel_candidates.append(rel)
                    all_files.add(rel)

            parsed_refs: dict[str, tuple[set[str], set[str]]] = {}
            files_by_pkg: dict[str, list[str]] = {}
            for rel in rel_candidates:
                pk = file_to_pkg(rel)
                if pk is not None:
                    files_by_pkg.setdefault(pk, []).append(rel)
                try:
                    txt = (repo_path / rel).read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                parsed_refs[rel] = _extract_structured_import_refs(rel, txt)

            code_metas: list[tuple[str, str, str, str | None, bool]] = []
            for rel_a in rel_candidates:
                if not _is_code_file(rel_a):
                    continue
                p_a = Path(rel_a)
                pk_a = file_to_pkg(rel_a)
                is_bin = _is_isolated_binary_entrypoint(rel_a, pk_a)
                code_metas.append((rel_a, p_a.name, p_a.stem, pk_a, is_bin))

            for rel_b, (mods_b, paths_b) in parsed_refs.items():
                pk_b = file_to_pkg(rel_b)
                b_is_test = _is_test_file(rel_b)
                for rel_a, name_a, stem_a, pk_a, a_is_bin in code_metas:
                    if rel_a == rel_b:
                        continue
                    if multi_package and pk_a is not None and pk_b is not None and pk_a != pk_b:
                        if pk_b not in rev_pkg_closure.get(pk_a, {pk_a}):
                            continue
                        if a_is_bin:
                            continue
                    if a_is_bin and pk_a == pk_b:
                        if not b_is_test and rel_a not in paths_b:
                            continue

                    matched_ref = False
                    if rel_a in paths_b:
                        matched_ref = True
                    elif stem_a not in _GENERIC_ENTRY_STEMS and name_a in paths_b:
                        matched_ref = True
                    elif stem_a and len(stem_a) >= 2 and stem_a not in _GENERIC_ENTRY_STEMS and stem_a in mods_b:
                        matched_ref = True
                    if matched_ref:
                        _add_edge(rel_a, rel_b)

            # 多包工作区库级保守闭包：非二进制入口的生产源文件可影响同包及下游依赖包的文件（绝不逆流污染上游或无依赖兄弟包）
            if multi_package:
                for pk_a, a_files in files_by_pkg.items():
                    downstream_pkgs = rev_pkg_closure.get(pk_a, {pk_a})
                    lib_sources = [
                        fa for fa in a_files
                        if _is_code_file(fa) and not _is_test_file(fa) and not _is_isolated_binary_entrypoint(fa, pk_a)
                    ]
                    bin_sources = [
                        fa for fa in a_files
                        if _is_code_file(fa) and not _is_test_file(fa) and _is_isolated_binary_entrypoint(fa, pk_a)
                    ]
                    same_pkg_tests = [fb for fb in a_files if _is_test_file(fb)]
                    for fa in bin_sources:
                        for fb in same_pkg_tests:
                            _add_edge(fa, fb)
                    for dp in downstream_pkgs:
                        target_files = files_by_pkg.get(dp, ())
                        for fa in lib_sources:
                            for fb in target_files:
                                if fa != fb:
                                    _add_edge(fa, fb)

    impact_map: dict[str, set[str]] = {}
    for src in sorted(all_files):
        visited = {src}
        q: deque[str] = deque([src])
        while q:
            cur = q.popleft()
            for nxt in rev_adj.get(cur, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        impact_map[src] = visited
    return impact_map


_GO_BUILD_ENV_KEYS = frozenset({
    "GOOS", "GOARCH", "CGO_ENABLED", "GOFLAGS", "GOEXPERIMENT", "GOWORK",
    "GOARM", "GOAMD64", "GOMIPS", "GOMIPS64", "GO111MODULE", "GOTOOLCHAIN",
})
_GO_MOD_META_NAMES = frozenset({"go.mod", "go.sum", "go.work", "go.work.sum"})
_GO_PKG_FILE_FIELDS = (
    "GoFiles", "CgoFiles", "TestGoFiles", "XTestGoFiles",
    "SFiles", "CFiles", "CXXFiles", "MFiles", "HFiles", "FFiles",
    "SysoFiles", "SwigFiles", "SwigCXXFiles",
    "EmbedFiles", "TestEmbedFiles", "XTestEmbedFiles",
)
_GO_LIST_BOOL_FLAGS = frozenset({"-race", "-msan", "-asan", "-trimpath"})
_GO_LIST_VALUE_FLAGS = frozenset({
    "-tags", "-mod", "-modfile", "-buildvcs", "-compiler", "-gccgoflags",
    "-gcflags", "-installsuffix", "-ldflags", "-asmflags", "-buildmode",
    "-pkgdir", "-p", "-covermode",
})
_GO_TEST_RUN_ONLY_BOOL_FLAGS = frozenset({
    "-v", "-json", "-short", "-failfast", "-fullpath", "-benchmem", "-cover",
})
_GO_TEST_RUN_ONLY_VALUE_FLAGS = frozenset({
    "-count", "-run", "-skip", "-list", "-timeout", "-parallel", "-cpu",
    "-shuffle", "-fuzz", "-fuzztime", "-fuzzminimizetime", "-bench", "-benchtime", "-vet",
})
_GO_TEST_REJECT_FLAGS = frozenset({
    "-args", "-exec", "-toolexec", "-overlay", "-coverpkg", "-coverprofile",
    "-cpuprofile", "-memprofile", "-blockprofile", "-mutexprofile", "-trace",
    "-outputdir", "-o", "-c", "-i",
})
_GO_VERSION_CACHE: dict[tuple[str, tuple[tuple[str, str], ...]], str] = {}


def _collect_effective_go_env(eph_root: Path | None = None) -> dict[str, str]:
    """提取影响 Go 依赖闭包的宿主机环境变量（排除纯缓存路径）。"""
    _ = eph_root
    return {
        k: os.environ[k]
        for k in sorted(_GO_BUILD_ENV_KEYS)
        if k in os.environ and os.environ[k] != ""
    }


def _get_go_toolchain_version(eph_root: Path) -> str:
    go_bin = shutil.which("go") or ""
    if not go_bin:
        return ""
    go_env = _collect_effective_go_env(eph_root)
    cache_key = (go_bin, tuple(sorted(go_env.items())))
    if cache_key in _GO_VERSION_CACHE:
        return _GO_VERSION_CACHE[cache_key]
    ver = ""
    try:
        proc = subprocess.run(
            [go_bin, "version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            env=sandbox_env(eph_root, extra=go_env),
        )
        if proc.returncode == 0:
            ver = proc.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        ver = ""
    _GO_VERSION_CACHE[cache_key] = ver
    return ver


def _has_shell_expansion(raw_token: str) -> bool:
    """判断原始 shell 词是否包含非单引号包裹的 $ 或反引号展开。"""
    in_sq = False
    in_dq = False
    i, n = 0, len(raw_token)
    while i < n:
        ch = raw_token[i]
        if in_sq:
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
            elif ch in ("$", "`"):
                return True
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "'":
            in_sq = True
        elif ch == '"':
            in_dq = True
        elif ch in ("$", "`"):
            return True
        i += 1
    return False


def _split_shell_words_with_raw(text: str) -> list[tuple[str, str]] | None:
    """拆分 shell 词并保留原始引号形态，供区分字面量与变量展开。"""
    words: list[tuple[str, str]] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        raw_buf: list[str] = []
        val_buf: list[str] = []
        in_sq = False
        in_dq = False
        while i < n:
            ch = text[i]
            if in_sq:
                raw_buf.append(ch)
                if ch == "'":
                    in_sq = False
                else:
                    val_buf.append(ch)
                i += 1
                continue
            if in_dq:
                raw_buf.append(ch)
                if ch == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    raw_buf.append(nxt)
                    if nxt in ('"', "\\", "$", "`", "\n"):
                        if nxt != "\n":
                            val_buf.append(nxt)
                    else:
                        val_buf.append("\\")
                        val_buf.append(nxt)
                    i += 2
                    continue
                if ch == '"':
                    in_dq = False
                else:
                    val_buf.append(ch)
                i += 1
                continue
            if ch.isspace():
                break
            if ch == "\\" and i + 1 < n:
                nxt = text[i + 1]
                raw_buf.append(ch)
                raw_buf.append(nxt)
                if nxt != "\n":
                    val_buf.append(nxt)
                i += 2
                continue
            if ch == "'":
                in_sq = True
                raw_buf.append(ch)
                i += 1
                continue
            if ch == '"':
                in_dq = True
                raw_buf.append(ch)
                i += 1
                continue
            raw_buf.append(ch)
            val_buf.append(ch)
            i += 1
        if in_sq or in_dq:
            return None
        words.append(("".join(raw_buf), "".join(val_buf)))
    return words


def _split_shell_semicolons(line: str) -> list[str] | None:
    """在引号与命令替换深度为 0 处按分号拆分语句。"""
    parts: list[str] = []
    buf: list[str] = []
    in_sq = False
    in_dq = False
    paren_depth = 0
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if in_sq:
            buf.append(ch)
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(line[i + 1])
                i += 2
                continue
            if ch == "$" and i + 1 < n and line[i + 1] == "(":
                buf.append("(")
                paren_depth += 1
                i += 2
                continue
            if ch == "(" and paren_depth > 0:
                paren_depth += 1
                i += 1
                continue
            if ch == ")" and paren_depth > 0:
                paren_depth -= 1
                i += 1
                continue
            if ch == '"' and paren_depth == 0:
                in_dq = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(line[i + 1])
            i += 2
            continue
        if ch == "'":
            in_sq = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_dq = True
            buf.append(ch)
            i += 1
            continue
        if ch == "$" and i + 1 < n and line[i + 1] == "(":
            buf.append("$(")
            paren_depth += 1
            i += 2
            continue
        if ch == ")" and paren_depth > 0:
            paren_depth -= 1
            buf.append(ch)
            i += 1
            continue
        if ch == ";" and paren_depth == 0:
            seg = "".join(buf).strip()
            if seg:
                parts.append(seg)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if in_sq or in_dq or paren_depth != 0:
        return None
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _split_top_level_and_or(stmt: str) -> tuple[list[str], list[str]] | None:
    """在引号与括号深度 0 处按 && / || 拆分简单语句，拒绝管道/后台/其它重定向。"""
    parts: list[str] = []
    ops: list[str] = []
    buf: list[str] = []
    in_sq = False
    in_dq = False
    paren_depth = 0
    i, n = 0, len(stmt)
    while i < n:
        ch = stmt[i]
        if in_sq:
            buf.append(ch)
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(stmt[i + 1])
                i += 2
                continue
            if ch == "$" and i + 1 < n and stmt[i + 1] == "(":
                buf.append("(")
                paren_depth += 1
                i += 2
                continue
            if ch == "(" and paren_depth > 0:
                paren_depth += 1
                i += 1
                continue
            if ch == ")" and paren_depth > 0:
                paren_depth -= 1
                i += 1
                continue
            if ch == '"' and paren_depth == 0:
                in_dq = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(stmt[i + 1])
            i += 2
            continue
        if ch == "'":
            in_sq = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_dq = True
            buf.append(ch)
            i += 1
            continue
        if ch == "$" and i + 1 < n and stmt[i + 1] == "(":
            buf.append("$(")
            paren_depth += 1
            i += 2
            continue
        if ch == ")" and paren_depth > 0:
            paren_depth -= 1
            buf.append(ch)
            i += 1
            continue
        if paren_depth == 0 and i + 1 < n and stmt[i : i + 2] in ("&&", "||"):
            parts.append("".join(buf).strip())
            ops.append(stmt[i : i + 2])
            buf = []
            i += 2
            continue
        if paren_depth == 0 and ch in ("|", "&"):
            return None
        buf.append(ch)
        i += 1
    if in_sq or in_dq or paren_depth != 0:
        return None
    parts.append("".join(buf).strip())
    return parts, ops


def _has_unsafe_shell_redir(text: str) -> bool:
    """剔除引号内文本与单纯的 2>&1 后，若仍存在重定向/反引号/进程替换则返回 True。"""
    in_sq = False
    in_dq = False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if in_sq:
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
            elif ch == "`":
                return True
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "'":
            in_sq = True
            i += 1
            continue
        if ch == '"':
            in_dq = True
            i += 1
            continue
        if ch == "`":
            return True
        if ch == "2" and text[i : i + 4] == "2>&1":
            prev_ok = (i == 0 or text[i - 1].isspace())
            next_ok = (i + 4 == n or text[i + 4].isspace())
            if prev_ok and next_ok:
                i += 4
                continue
        if ch in ("<", ">", "|", "&"):
            return True
        i += 1
    return False


def _strip_trailing_2to1(text: str) -> str:
    s = text.strip()
    if s == "2>&1":
        return ""
    if s.endswith("2>&1") and len(s) > 4 and s[-5].isspace():
        return s[:-4].strip()
    return s


def _norm_safe_rel_subpath(raw_sub: str) -> str | None:
    """校验并归一化不含 .. 越界与绝对前缀的相对子路径。"""
    import posixpath

    s = str(raw_sub or "").replace("\\", "/").strip()
    if not s or s.startswith("/") or any(ch in s for ch in ("$", "`", "*", "?", "[", "~", "\n", "\r", "\x00")):
        return None
    raw_parts = [p for p in s.split("/") if p]
    if any(p == ".." for p in raw_parts):
        return None
    norm = posixpath.normpath(s)
    if norm in ("", "."):
        return "."
    if norm.startswith("/") or norm == ".." or norm.startswith("../"):
        return None
    return norm


def _resolve_simple_cd_target(raw_target: str, repo_var: str, cur_cwd_rel: str) -> str | None:
    import posixpath

    words = _split_shell_words_with_raw(raw_target.strip())
    if not words or len(words) != 1:
        return None
    raw_w, val_w = words[0]
    if not val_w or any(ch in raw_w for ch in ("`", "*", "?", "[", "~", "\n", "\r")):
        return None
    if val_w == "." and not _has_shell_expansion(raw_w):
        return cur_cwd_rel
    if repo_var:
        exact_refs = (f"${repo_var}", f"${{{repo_var}}}")
        if val_w in exact_refs:
            return "."
        for pref in (f"${repo_var}/", f"${{{repo_var}}}/"):
            if val_w.startswith(pref):
                sub = _norm_safe_rel_subpath(val_w[len(pref) :])
                return sub
    if _has_shell_expansion(raw_w):
        return None
    sub = _norm_safe_rel_subpath(val_w)
    if sub is None:
        return None
    if cur_cwd_rel in ("", ".") or sub == ".":
        return cur_cwd_rel if sub == "." else sub
    merged = posixpath.normpath(f"{cur_cwd_rel}/{sub}")
    if merged == ".." or merged.startswith("../") or merged.startswith("/"):
        return None
    return merged


def _is_repo_arg_if_cond(cond_text: str) -> bool:
    """仅接受纯粹的 `$1 == --repo`（及可选 `-n $2` 或 `$# -ge 2`）条件。"""
    c = cond_text.strip()
    if not c or "||" in c or "!" in c:
        return False
    m_pair = re.fullmatch(
        r"""(?:\[\[\s*(.+?)\s*\]\]|\[\s*(.+?)\s*\])(?:\s*(?:&&|-a)\s*(?:\[\[\s*(.+?)\s*\]\]|\[\s*(.+?)\s*\]))?""",
        c,
    )
    if not m_pair:
        return False
    first = (m_pair.group(1) or m_pair.group(2) or "").strip()
    second = (m_pair.group(3) or m_pair.group(4) or "").strip()
    if not second and m_pair.group(1) and "&&" in first:
        sub = [s.strip() for s in first.split("&&")]
        if len(sub) != 2:
            return False
        first, second = sub[0], sub[1]
    arg1_eq = re.fullmatch(
        r"""(?:"(?:\$1|\$\{1(?::-)?\})"|'(?:\$1|\$\{1(?::-)?\})'|\$1|\$\{1(?::-)?\})\s*(?:=|==)\s*(?:"--repo"|'--repo'|--repo)""",
        first,
    )
    if not arg1_eq:
        return False
    if not second:
        return True
    arg2_ok = re.fullmatch(
        r"""-n\s+(?:"(?:\$2|\$\{2(?::-)?\})"|\$2|\$\{2(?::-)?\})|\$#\s+-ge\s+2""",
        second,
    )
    return bool(arg2_ok)


def _validate_goflags_str(goflags_val: str) -> tuple[bool, str]:
    try:
        toks = shlex.split(goflags_val, posix=True)
    except ValueError:
        return False, "unsupported_goflags"
    i = 0
    while i < len(toks):
        tok = toks[i]
        if not tok.startswith("-") or tok in ("-", "--"):
            return False, "unsupported_goflags"
        norm_tok = tok[1:] if tok.startswith("--") else tok
        if "=" in norm_tok:
            flag, _val = norm_tok.split("=", 1)
            if flag in _GO_TEST_REJECT_FLAGS or (flag not in _GO_LIST_BOOL_FLAGS and flag not in _GO_LIST_VALUE_FLAGS and flag not in _GO_TEST_RUN_ONLY_BOOL_FLAGS and flag not in _GO_TEST_RUN_ONLY_VALUE_FLAGS):
                return False, f"unsupported_goflags:{flag}"
            i += 1
            continue
        if norm_tok in _GO_TEST_REJECT_FLAGS:
            return False, f"unsupported_goflags:{norm_tok}"
        if norm_tok in _GO_LIST_BOOL_FLAGS or norm_tok in _GO_TEST_RUN_ONLY_BOOL_FLAGS:
            i += 1
            continue
        if norm_tok in _GO_LIST_VALUE_FLAGS or norm_tok in _GO_TEST_RUN_ONLY_VALUE_FLAGS:
            if i + 1 >= len(toks):
                return False, "unsupported_goflags"
            i += 2
            continue
        return False, f"unsupported_goflags:{norm_tok}"
    return True, ""


def _parse_go_test_stmt(cmd_str: str, repo_var: str, cur_cwd_rel: str) -> tuple[dict | None, str]:
    """将单条固定 `go test` 语句解析为 (spec, reason)；遇复杂或未知形态返回 (None, reason)。"""
    import posixpath

    cleaned = _strip_trailing_2to1(cmd_str)
    if not cleaned or _has_unsafe_shell_redir(cleaned):
        return None, "unsafe_go_test_redir"
    if "$(" in cleaned or "`" in cleaned:
        return None, "dynamic_go_test_cmd"
    words = _split_shell_words_with_raw(cleaned)
    if not words:
        return None, "empty_go_test_cmd"
    idx = 0
    if words[idx][1] == "exec" and not _has_shell_expansion(words[idx][0]):
        idx += 1
    build_env: dict[str, str] = {}
    while idx < len(words):
        raw_w, val_w = words[idx]
        m_env = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", val_w)
        if not m_env:
            break
        ek, ev = m_env.group(1), m_env.group(2)
        if ek not in _GO_BUILD_ENV_KEYS or _has_shell_expansion(raw_w):
            return None, f"unsupported_go_test_env:{ek}"
        if ek == "GOFLAGS":
            ok_gf, gf_reason = _validate_goflags_str(ev)
            if not ok_gf:
                return None, gf_reason
        build_env[ek] = ev
        idx += 1

    if idx + 1 >= len(words):
        return None, "not_go_test_command"
    if _has_shell_expansion(words[idx][0]) or _has_shell_expansion(words[idx + 1][0]):
        return None, "dynamic_go_test_cmd"
    if words[idx][1] != "go" or words[idx + 1][1] != "test":
        return None, "not_go_test_command"
    idx += 2

    cwd_rel = cur_cwd_rel
    modfile_rel = ""
    build_flags: list[str] = []
    pkg_patterns: list[str] = []
    seen_c_flag = False
    parsing_flags = True
    arg_pos = 0
    while idx < len(words):
        raw_tok, tok = words[idx]
        idx += 1
        if parsing_flags and tok == "--":
            return None, "unsupported_go_test_flag:--"
        if parsing_flags and tok.startswith("-") and tok != "-":
            norm_tok = tok[1:] if tok.startswith("--") else tok
            has_eq = "=" in norm_tok
            if has_eq:
                flag, val = norm_tok.split("=", 1)
                raw_val = raw_tok.split("=", 1)[1] if "=" in raw_tok else val
            else:
                flag, val, raw_val = norm_tok, None, ""
            if flag in _GO_TEST_REJECT_FLAGS:
                return None, f"unsupported_go_test_flag:{flag}"
            if flag == "-C":
                if arg_pos != 0 or seen_c_flag:
                    return None, "unsupported_go_test_flag:-C"
                if not has_eq:
                    if idx >= len(words):
                        return None, "dynamic_or_missing_flag_value"
                    raw_val, val = words[idx]
                    idx += 1
                next_cwd = _resolve_simple_cd_target(raw_val, repo_var, cwd_rel)
                if next_cwd is None:
                    return None, "unsupported_go_test_flag:-C"
                cwd_rel = next_cwd
                seen_c_flag = True
                arg_pos += 1
                continue
            if flag in _GO_LIST_BOOL_FLAGS:
                if has_eq:
                    if val not in ("true", "false"):
                        return None, f"unsupported_go_test_flag:{flag}"
                    build_flags.append(f"{flag}={val}")
                else:
                    build_flags.append(flag)
                arg_pos += 1
                continue
            if flag in _GO_LIST_VALUE_FLAGS:
                if not has_eq:
                    if idx >= len(words):
                        return None, "dynamic_or_missing_flag_value"
                    raw_val, val = words[idx]
                    idx += 1
                if val is None or _has_shell_expansion(raw_val):
                    return None, "dynamic_or_missing_flag_value"
                if flag == "-modfile":
                    sub_mf = _norm_safe_rel_subpath(val)
                    if sub_mf is None or sub_mf == ".":
                        return None, "unsupported_go_test_flag:-modfile"
                    modfile_rel = sub_mf if cwd_rel in ("", ".") else posixpath.normpath(f"{cwd_rel}/{sub_mf}")
                build_flags.extend([flag, val])
                arg_pos += 1
                continue
            if flag in _GO_TEST_RUN_ONLY_BOOL_FLAGS:
                if has_eq and val not in ("true", "false"):
                    return None, f"unsupported_go_test_flag:{flag}"
                arg_pos += 1
                continue
            if flag in _GO_TEST_RUN_ONLY_VALUE_FLAGS:
                if not has_eq:
                    if idx >= len(words):
                        return None, "dynamic_or_missing_flag_value"
                    raw_val, val = words[idx]
                    idx += 1
                if val is None or _has_shell_expansion(raw_val):
                    return None, "dynamic_or_missing_flag_value"
                arg_pos += 1
                continue
            return None, f"unsupported_go_test_flag:{flag}"

        parsing_flags = False
        if tok.startswith("-"):
            return None, "unexpected_flag_after_pkg"
        if _has_shell_expansion(raw_tok):
            return None, "dynamic_go_pkg_pattern"
        if (
            not tok
            or tok in ("std", "all", "cmd")
            or tok.startswith("/")
            or tok.endswith(".go")
            or any(ch in tok for ch in ("*", "?", "[", "\n", "\r", "\x00"))
            or any(seg == ".." for seg in tok.replace("\\", "/").split("/"))
        ):
            return None, "unsupported_go_pkg_pattern"
        pkg_patterns.append(tok)

    if not pkg_patterns:
        pkg_patterns = ["."]
    return {
        "cwd_rel": cwd_rel or ".",
        "modfile_rel": modfile_rel,
        "build_flags": build_flags,
        "build_env": build_env,
        "pkg_patterns": pkg_patterns,
    }, ""


def _parse_go_test_capture_assign(stmt: str) -> tuple[str, str, str] | None:
    """精确识别 `<out_var>="$(<inner>)" [|| <rc_var>=$?]` 捕获语句，返回 (out_var, inner_cmd, rc_var)。"""
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=\"\$\(", stmt)
    if not m:
        return None
    out_var = m.group(1)
    start = m.end()
    depth = 1
    in_sq = False
    in_dq = False
    i, n = start, len(stmt)
    close_idx = -1
    while i < n:
        ch = stmt[i]
        if in_sq:
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "'":
            in_sq = True
        elif ch == '"':
            in_dq = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                close_idx = i
                break
        i += 1
    if close_idx < 0 or close_idx + 1 >= n or stmt[close_idx + 1] != '"':
        return None
    inner = stmt[start:close_idx].strip()
    tail = stmt[close_idx + 2 :].strip()
    if not tail:
        return out_var, inner, ""
    m_rc = re.fullmatch(r"\|\|\s*([A-Za-z_][A-Za-z0-9_]*)=\$\?", tail)
    if not m_rc:
        return None
    return out_var, inner, m_rc.group(1)


def _parse_simple_shell_set_errexit(stmt: str, cur_errexit: bool) -> bool | None:
    """识别纯安全 `set` 选项（含 `-e`/`+e`/`-euo pipefail` 等）并更新 errexit；其它返回 None。"""
    toks = stmt.split()
    if len(toks) < 2 or toks[0] != "set":
        return None
    nxt_errexit = cur_errexit
    i = 1
    while i < len(toks):
        t = toks[i]
        if re.fullmatch(r"[-+][efux]+", t):
            if "e" in t:
                nxt_errexit = t.startswith("-")
            i += 1
            continue
        if re.fullmatch(r"[-+][efux]*o", t):
            if i + 1 >= len(toks) or toks[i + 1] not in ("errexit", "nounset", "pipefail"):
                return None
            if "e" in t or toks[i + 1] == "errexit":
                nxt_errexit = t.startswith("-")
            i += 2
            continue
        return None
    return nxt_errexit


def _is_simple_var_print(stmt: str, out_var: str) -> bool:
    v_pat = rf'(?:"\${re.escape(out_var)}"|"\$\{{{re.escape(out_var)}\}}")'
    return bool(re.fullmatch(rf"(?:printf\s+(?:'%s(?:\\n)?'|\"%s(?:\\n)?\")\s+{v_pat}|echo\s+{v_pat})", stmt))


def _is_simple_var_exit(stmt: str, rc_var: str) -> bool:
    v_pat = rf'(?:"\${re.escape(rc_var)}"|\${re.escape(rc_var)}|"\$\{{{re.escape(rc_var)}\}}"|\$\{{{re.escape(rc_var)}\}})'
    return bool(re.fullmatch(rf"exit\s+{v_pat}", stmt))


def _parse_simple_go_test_shell_script(script_path: Path) -> tuple[dict | None, str]:
    """仅识别固定单一 `go test` 包命令的简单 shell 验证脚本；其余保守返回 (None, reason)。"""
    try:
        raw = script_path.read_bytes()
    except OSError:
        return None, "script_unreadable"
    if b"\x00" in raw[:8192]:
        return None, "binary_or_unreadable"
    text = raw.decode("utf-8", errors="replace")
    raw_lines = text.splitlines()
    shebang = raw_lines[0].strip() if raw_lines and raw_lines[0].startswith("#!") else ""
    ext = script_path.suffix.lower()
    is_python = ("python" in shebang.lower()) or ext == ".py"
    is_shell = (
        not is_python
        and (
            any(tok in shebang.lower() for tok in ("/sh", " sh", "bash", "zsh", "dash", "ksh"))
            or ext == ".sh"
        )
    )
    if not is_shell:
        return None, "non_shell_script"
    if re.search(r"(?:^|\s)-[A-Za-z]*c(?:\s|$)", shebang):
        return None, "unsupported_shell_shebang"

    errexit = bool(re.search(r"(?:^|\s)-[A-Za-z]*e[A-Za-z]*(?:\s|$)", shebang))
    if "<<" in text:
        return None, "complex_shell_control_flow"

    # 展平引号外分号为顺序子语句
    stmts: list[str] = []
    for line_idx, raw_ln in enumerate(raw_lines):
        if line_idx == 0 and raw_ln.startswith("#!"):
            continue
        code = _strip_shell_comment(raw_ln).strip()
        if not code:
            continue
        if code.endswith("\\"):
            return None, "complex_shell_continuation"
        parts = _split_shell_semicolons(code)
        if parts is None:
            return None, "complex_shell_syntax"
        stmts.extend(parts)

    if not stmts:
        return None, "empty_script"

    state = "normal"  # normal | expect_then | in_repo_if | expect_rc | after_capture | done
    repo_var = ""
    repo_if_assigned = False
    repo_if_shifted = False
    cwd_rel = "."
    go_spec: dict | None = None
    init_rc_var = ""
    cap_out_var = ""
    cap_rc_var = ""
    printed_out = False

    for stmt in stmts:
        if state == "expect_then":
            if stmt == "then":
                state = "in_repo_if"
                continue
            if stmt.startswith("then ") or stmt.startswith("then\t"):
                state = "in_repo_if"
                stmt = stmt[4:].strip()
            else:
                return None, "complex_shell_control_flow"
        if state == "in_repo_if":
            if stmt == "fi":
                if not repo_if_assigned:
                    return None, "complex_shell_control_flow"
                state = "normal"
                continue
            m_bind = re.fullmatch(r"""([A-Za-z_][A-Za-z0-9_]*)=(?:"(?:\$2|\$\{2(?::-)?\})"|\$2|\$\{2(?::-)?\})""", stmt)
            if m_bind and not repo_if_assigned:
                vname = m_bind.group(1)
                if repo_var and vname != repo_var:
                    return None, "complex_shell_control_flow"
                repo_var = vname
                repo_if_assigned = True
                continue
            if re.fullmatch(r"shift(?:\s+2)?", stmt) and not repo_if_shifted:
                repo_if_shifted = True
                continue
            return None, "complex_shell_control_flow"

        if state == "done":
            return None, "extra_statements_after_go_test"

        if state == "expect_rc":
            m_rc_set = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=\$\?", stmt)
            if not m_rc_set:
                return None, "unprotected_go_test_capture"
            cap_rc_var = m_rc_set.group(1)
            state = "after_capture"
            continue

        if state == "after_capture":
            nxt_e = _parse_simple_shell_set_errexit(stmt, errexit)
            if nxt_e is not None:
                errexit = nxt_e
                continue
            if not printed_out and _is_simple_var_print(stmt, cap_out_var):
                printed_out = True
                continue
            if _is_simple_var_exit(stmt, cap_rc_var):
                state = "done"
                continue
            return None, "extra_statements_after_go_test"

        # state == "normal"
        nxt_e = _parse_simple_shell_set_errexit(stmt, errexit)
        if nxt_e is not None:
            errexit = nxt_e
            continue

        if stmt.startswith("if ") or stmt.startswith("if\t"):
            if repo_if_assigned:
                return None, "complex_shell_control_flow"
            if not _is_repo_arg_if_cond(stmt[2:].strip()):
                return None, "complex_shell_control_flow"
            state = "expect_then"
            continue

        m_repo_init = re.fullmatch(r"""([A-Za-z_][A-Za-z0-9_]*)=(?:"\."|'\.'|\.|"\$PWD"|"\$\{PWD\}"|\$PWD|\$\{PWD\})""", stmt)
        if m_repo_init:
            vname = m_repo_init.group(1)
            if repo_var and vname != repo_var:
                return None, "complex_shell_variable"
            repo_var = vname
            continue

        m_rc_init = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=0", stmt)
        if m_rc_init and not init_rc_var and go_spec is None:
            init_rc_var = m_rc_init.group(1)
            continue

        if re.match(r"^(?:(?:for|while|until|select|case|function|else|elif|trap|eval|source)\b|\.\s+)", stmt):
            return None, "complex_shell_control_flow"

        cap = _parse_go_test_capture_assign(stmt)
        if cap is not None:
            if go_spec is not None:
                return None, "multiple_commands"
            out_var, inner_cmd, rc_var = cap
            inner_spec, inner_reason = _parse_go_test_stmt(inner_cmd, repo_var, cwd_rel)
            if inner_spec is None:
                return None, inner_reason
            if rc_var:
                if init_rc_var and init_rc_var != rc_var:
                    return None, "complex_shell_variable"
                if not init_rc_var:
                    return None, "uninitialized_rc_var"
                cap_out_var, cap_rc_var = out_var, rc_var
                go_spec = inner_spec
                state = "after_capture"
                continue
            if errexit:
                return None, "unprotected_go_test_capture"
            cap_out_var = out_var
            go_spec = inner_spec
            state = "expect_rc"
            continue

        ao = _split_top_level_and_or(stmt)
        if ao is None:
            return None, "complex_shell_pipeline_or_bg"
        parts, ops = ao
        if len(ops) == 1 and ops[0] == "&&" and re.match(r"^cd\s+", parts[0]):
            cd_arg = re.sub(r"^cd\s+(?:--\s+)?", "", parts[0]).strip()
            next_cwd = _resolve_simple_cd_target(cd_arg, repo_var, cwd_rel)
            if next_cwd is None:
                return None, "unknown_cd_target"
            cwd_rel = next_cwd
            if go_spec is not None:
                return None, "multiple_commands"
            spec, reason = _parse_go_test_stmt(parts[1], repo_var, cwd_rel)
            if spec is None:
                return None, reason
            go_spec = spec
            state = "done"
            continue
        if ops:
            return None, "complex_shell_control_flow"

        if re.match(r"^cd\s+", stmt):
            cd_arg = re.sub(r"^cd\s+(?:--\s+)?", "", stmt).strip()
            next_cwd = _resolve_simple_cd_target(cd_arg, repo_var, cwd_rel)
            if next_cwd is None:
                return None, "unknown_cd_target"
            cwd_rel = next_cwd
            continue

        if go_spec is not None:
            return None, "multiple_commands"
        spec, reason = _parse_go_test_stmt(stmt, repo_var, cwd_rel)
        if spec is None:
            return None, reason
        go_spec = spec
        state = "done"

    if state != "done" or go_spec is None:
        if state in ("expect_then", "in_repo_if"):
            return None, "complex_shell_control_flow"
        if state == "expect_rc":
            return None, "unprotected_go_test_capture"
        if state == "after_capture":
            return None, "missing_capture_exit"
        return None, "no_go_test_command"
    return go_spec, ""


def _resolve_go_test_closure(repo: Path, eph_root: Path, spec: dict) -> tuple[dict | None, str]:
    """在候选树上运行 `go list -deps -test -json` 求取可证明的真实依赖文件闭包。"""
    repo_res = Path(repo).resolve()
    cwd_rel = str(spec.get("cwd_rel") or ".")
    run_cwd = repo_res if cwd_rel in ("", ".") else (repo_res / cwd_rel).resolve()
    try:
        run_cwd.relative_to(repo_res)
    except ValueError:
        return None, "unsafe_cd_target"
    if not run_cwd.is_dir():
        return None, "go_list_cwd_missing"

    build_env = dict(spec.get("build_env") or {})
    host_goflags = os.environ.get("GOFLAGS", "")
    if host_goflags and "GOFLAGS" not in build_env:
        ok_gf, gf_reason = _validate_goflags_str(host_goflags)
        if not ok_gf:
            return None, gf_reason

    go_bin = shutil.which("go")
    if not go_bin:
        return None, "go_list_unavailable"

    argv = [
        go_bin, "list", "-deps", "-test", "-json",
        *(spec.get("build_flags") or []),
        *(spec.get("pkg_patterns") or []),
    ]
    try:
        proc = subprocess.run(
            argv,
            cwd=str(run_cwd),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            env=sandbox_env(eph_root, extra=build_env),
        )
    except subprocess.TimeoutExpired:
        return None, "go_list_timeout"
    except OSError:
        return None, "go_list_unavailable"

    if proc.returncode != 0:
        return None, "go_list_failed"

    raw_out = proc.stdout or ""
    decoder = json.JSONDecoder()
    pos = 0
    pkgs: list[dict] = []
    out_len = len(raw_out)
    while pos < out_len:
        while pos < out_len and raw_out[pos].isspace():
            pos += 1
        if pos >= out_len:
            break
        try:
            obj, next_pos = decoder.raw_decode(raw_out, pos)
        except ValueError:
            return None, "go_list_parse_error"
        if not isinstance(obj, dict):
            return None, "go_list_parse_error"
        pkgs.append(obj)
        pos = next_pos

    if not pkgs:
        return None, "go_list_empty"

    _non_test_fields = (
        "GoFiles", "CgoFiles", "SFiles", "CFiles", "CXXFiles", "MFiles",
        "HFiles", "FFiles", "SysoFiles", "SwigFiles", "SwigCXXFiles", "EmbedFiles",
    )
    closure_files: set[str] = set()
    saw_repo_root_pkg = False
    for obj in pkgs:
        if obj.get("Error") or obj.get("Incomplete") or obj.get("DepsErrors"):
            return None, "go_list_incomplete"
        imp_path = str(obj.get("ImportPath") or "")
        is_std = bool(obj.get("Standard") or obj.get("Goroot"))
        is_dep_only = bool(obj.get("DepOnly"))
        imports = [str(x) for x in (obj.get("Imports") or [])]
        deps = [str(x) for x in (obj.get("Deps") or [])]
        if imp_path == "plugin" or (not is_std and ("plugin" in imports or "plugin" in deps)):
            return None, "go_uses_plugin"

        pkg_dir_raw = str(obj.get("Dir") or "").strip()
        if not pkg_dir_raw:
            continue
        pkg_dir_res = Path(pkg_dir_raw).resolve()
        try:
            pkg_dir_res.relative_to(repo_res)
            is_in_repo = True
        except ValueError:
            is_in_repo = False
        if not is_in_repo:
            continue

        # 仅目标测试包（非 DepOnly）会编译运行 TestGoFiles/XTestGoFiles，依赖包与标准库的 TestImports 不参与本次测试
        if not is_dep_only:
            saw_repo_root_pkg = True
            test_imports = [str(x) for x in (obj.get("TestImports") or [])]
            xtest_imports = [str(x) for x in (obj.get("XTestImports") or [])]
            if "plugin" in test_imports or "plugin" in xtest_imports:
                return None, "go_uses_plugin"
            if "os/exec" in test_imports or "os/exec" in xtest_imports:
                return None, "go_test_imports_os_exec"

        if obj.get("CgoFiles"):
            for cf_key in ("CgoCFLAGS", "CgoCPPFLAGS", "CgoCXXFLAGS", "CgoFFLAGS", "CgoLDFLAGS"):
                for cf_val in (obj.get(cf_key) or []):
                    s_val = str(cf_val or "")
                    if ".." in s_val:
                        return None, "go_cgo_external_include"
                    if s_val.startswith("-I") and s_val not in ("-I.", "-I${SRCDIR}"):
                        return None, "go_cgo_external_include"

        collect_fields = _non_test_fields if is_dep_only else _GO_PKG_FILE_FIELDS
        for field in collect_fields:
            for fn in (obj.get(field) or []):
                fn_str = str(fn or "").strip()
                if not fn_str:
                    continue
                fp = Path(fn_str)
                fp_res = fp.resolve() if fp.is_absolute() else (pkg_dir_res / fp).resolve()
                try:
                    rel = _norm_rel(str(fp_res.relative_to(repo_res)))
                except ValueError:
                    continue
                if rel:
                    closure_files.add(rel)

    if not saw_repo_root_pkg or not closure_files:
        return None, "go_list_no_repo_files"

    sorted_files = sorted(closure_files)
    closure_sha = hashlib.sha256(
        json.dumps(sorted_files, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "provable": True,
        "kind": "go_test",
        "reason": "go_list_deps_test",
        "closure_files": closure_files,
        "closure_file_count": len(sorted_files),
        "closure_sha256": closure_sha,
        "pkg_patterns": list(spec.get("pkg_patterns") or []),
        "cwd_rel": cwd_rel,
        "modfile_rel": str(spec.get("modfile_rel") or ""),
        "build_flags": list(spec.get("build_flags") or []),
        "build_env": build_env,
    }, ""


def _to_verify_script_dep_meta(dep_info: dict) -> dict:
    return {
        "provable": bool(dep_info.get("provable")),
        "kind": str(dep_info.get("kind") or "unknown"),
        "reason": str(dep_info.get("reason") or "unknown"),
        "closure_sha256": str(dep_info.get("closure_sha256") or ""),
        "closure_file_count": int(dep_info.get("closure_file_count") or 0),
        "pkg_patterns": [str(p) for p in (dep_info.get("pkg_patterns") or [])],
        "cwd_rel": str(dep_info.get("cwd_rel") or "."),
        "modfile_rel": str(dep_info.get("modfile_rel") or ""),
        "build_flags": [str(f) for f in (dep_info.get("build_flags") or [])],
        "build_env": {str(k): str(v) for k, v in sorted((dep_info.get("build_env") or {}).items())},
    }


_PY_GRAPH_SKIP_DIRS = frozenset({
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
})
_PY_DATA_EXTS = frozenset({".md", ".tsv", ".sh", ".json", ".yaml", ".yml", ".toml", ".txt"})
_PY_EXT_TOOLS = frozenset({"git", "node", "npm", "npx", "go", "cargo", "rustc", "archify"})
_PY_SUBPROC_FUNCS = frozenset({"run", "Popen", "call", "check_output", "check_call"})
_PY_INTERP_FLAGS = frozenset({"-B", "-u", "-s", "-S", "-E", "-I", "-O", "-OO"})
_PY_UNITTEST_FLAGS = frozenset({"-v", "--verbose", "-q", "--quiet", "-f", "--failfast", "-b", "--buffer", "-c", "--catch"})
_PY_UNBOUNDED_SUBPROC_MARKERS = ("validate.sh", "checkcov")


def _extract_py_static_str(
    node: ast.AST,
    str_map: dict[str, str | None],
    *,
    is_root_alias: bool = False,
) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in str_map:
            return str_map[node.id]
        if is_root_alias and node.id in ("repo", "root", "repo_root"):
            return "."
        if node.id == "scripts_dir":
            return "scripts"
        return None
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id == "sys" and node.attr == "executable":
            return "<PY>"
        return None
    if isinstance(node, ast.Call):
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id == "str" and len(node.args) == 1 and not node.keywords:
            return _extract_py_static_str(node.args[0], str_map, is_root_alias=is_root_alias)
        if (
            (isinstance(fn, ast.Name) and fn.id == "Path")
            or (isinstance(fn, ast.Attribute) and fn.attr == "Path")
        ) and node.args and not node.keywords:
            parts: list[str] = []
            for arg in node.args:
                pv = _extract_py_static_str(arg, str_map, is_root_alias=is_root_alias)
                if pv is None:
                    return None
                parts.append(pv)
            joined = str(Path(*parts))
            return joined
        if isinstance(fn, ast.Attribute) and fn.attr == "resolve" and not node.args and not node.keywords:
            return _extract_py_static_str(fn.value, str_map, is_root_alias=is_root_alias)
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _extract_py_static_str(node.left, str_map, is_root_alias=True)
        right = _extract_py_static_str(node.right, str_map, is_root_alias=False)
        if left is None or right is None:
            return None
        if left in ("", "."):
            return _norm_rel(right)
        return str(Path(left) / right)
    return None


def _extract_py_static_seq(
    node: ast.AST,
    str_map: dict[str, str | None],
    seq_map: dict[str, list[str] | None],
) -> list[str] | None:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        out: list[str] = []
        for elt in node.elts:
            if isinstance(elt, ast.Starred):
                sub = _extract_py_static_seq(elt.value, str_map, seq_map)
                if sub is None:
                    return None
                out.extend(sub)
            else:
                sv = _extract_py_static_str(elt, str_map, is_root_alias=True)
                if sv is None:
                    return None
                out.append(sv)
        return out
    if isinstance(node, ast.Call):
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id in ("list", "tuple") and len(node.args) == 1 and not node.keywords:
            return _extract_py_static_seq(node.args[0], str_map, seq_map)
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _extract_py_static_seq(node.left, str_map, seq_map)
        right = _extract_py_static_seq(node.right, str_map, seq_map)
        if left is None or right is None:
            return None
        return [*left, *right]
    if isinstance(node, ast.Name) and node.id in seq_map:
        val = seq_map[node.id]
        return list(val) if val is not None else None
    return None


def _resolve_py_mod_name(mod_name: str, mod_to_files: dict[str, set[str]]) -> set[str]:
    clean = str(mod_name or "").strip().strip(".")
    if not clean:
        return set()
    hits: set[str] = set()
    parts = clean.split(".")
    for i in range(1, len(parts) + 1):
        prefix = ".".join(parts[:i])
        if prefix in mod_to_files:
            hits.update(mod_to_files[prefix])
    return hits


def _resolve_py_data_ref(raw: str, data_files: set[str]) -> str:
    s = str(raw or "").strip().replace("\\", "/")
    if not s or "\n" in s or len(s) > 240:
        return ""
    norm = _norm_rel(s)
    if norm in data_files:
        return norm
    return ""


def _resolve_py_file_ref(raw: str, py_files: set[str]) -> str:
    s = str(raw or "").strip().replace("\\", "/")
    if not s or "\n" in s:
        return ""
    norm = _norm_rel(s)
    if norm in py_files:
        return norm
    if norm.startswith("/") and "scripts/osmp.py" in norm:
        cand = "scripts/osmp.py"
        if cand in py_files:
            return cand
    return ""


def _is_subproc_call_node(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Attribute):
        if isinstance(fn.value, ast.Name):
            if fn.value.id == "subprocess" and fn.attr in _PY_SUBPROC_FUNCS:
                return "subprocess"
            if fn.value.id == "os" and fn.attr in ("system", "popen"):
                return "os_exec"
    return ""


def _is_dynamic_import_call(node: ast.Call) -> bool:
    fn = node.func
    if isinstance(fn, ast.Name) and fn.id in ("__import__", "import_module", "SourceFileLoader"):
        return True
    if isinstance(fn, ast.Attribute) and fn.attr in ("import_module", "exec_module", "SourceFileLoader"):
        return True
    return False


def _collect_ast_str_constants(node: ast.AST) -> list[str]:
    vals: list[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            vals.append(sub.value)
    return vals


def _build_repo_python_import_graph(
    repo: Path,
    py_tree_cache: dict[str, ast.AST | None] | None = None,
) -> dict:
    """扫描仓库 Python 文件构建静态正向导入图、静态数据文件引用与动态导入安全阀标记。"""
    repo_root = Path(repo).resolve()
    py_files: set[str] = set()
    data_files: set[str] = set()
    mod_to_files: dict[str, set[str]] = {}

    for dirpath, dirnames, filenames in os.walk(repo_root):
        rel_dir = Path(dirpath).resolve().relative_to(repo_root)
        rel_parts = rel_dir.parts
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in _PY_GRAPH_SKIP_DIRS and not (rel_parts == ("openspec",) and d == "changes")
        ]
        for fname in sorted(filenames):
            rel = _norm_rel(str(rel_dir / fname)) if rel_parts else _norm_rel(fname)
            if not rel:
                continue
            ext = Path(fname).suffix.lower()
            if ext == ".py":
                py_files.add(rel)
                parts = Path(rel).parts
                if parts[-1] == "__init__.py":
                    base_parts = parts[:-1]
                else:
                    base_parts = (*parts[:-1], Path(parts[-1]).stem)
                for i in range(len(base_parts)):
                    mod_key = ".".join(base_parts[i:])
                    if mod_key:
                        mod_to_files.setdefault(mod_key, set()).add(rel)
            elif ext in _PY_DATA_EXTS:
                data_files.add(rel)

    imports_map: dict[str, set[str]] = {}
    data_deps_map: dict[str, set[str]] = {}
    unbounded_set: set[str] = set()

    for rel_py in sorted(py_files):
        fpath = repo_root / rel_py
        deps: set[str] = set()
        d_deps: set[str] = set()
        is_unbounded = False
        try:
            raw = fpath.read_bytes()
        except OSError:
            unbounded_set.add(rel_py)
            imports_map[rel_py] = deps
            data_deps_map[rel_py] = d_deps
            continue
        if b"\x00" in raw[:8192]:
            imports_map[rel_py] = deps
            data_deps_map[rel_py] = d_deps
            continue
        if py_tree_cache is not None and b"\r" not in raw and rel_py in py_tree_cache:
            tree = py_tree_cache[rel_py]
            if tree is None:
                unbounded_set.add(rel_py)
                imports_map[rel_py] = deps
                data_deps_map[rel_py] = d_deps
                continue
        else:
            try:
                tree = ast.parse(raw.decode("utf-8", errors="replace"), filename=rel_py)
            except SyntaxError:
                if py_tree_cache is not None and b"\r" not in raw:
                    py_tree_cache[rel_py] = None
                unbounded_set.add(rel_py)
                imports_map[rel_py] = deps
                data_deps_map[rel_py] = d_deps
                continue
            if py_tree_cache is not None and b"\r" not in raw:
                py_tree_cache[rel_py] = tree

        cur_dir_parts = Path(rel_py).parts[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    deps.update(_resolve_py_mod_name(alias.name, mod_to_files))
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    up = node.level - 1
                    if up > len(cur_dir_parts):
                        is_unbounded = True
                        continue
                    prefix_parts = cur_dir_parts[: len(cur_dir_parts) - up] if up > 0 else cur_dir_parts
                    if node.module:
                        base_mod = ".".join((*prefix_parts, *node.module.split(".")))
                    else:
                        base_mod = ".".join(prefix_parts)
                else:
                    base_mod = node.module or ""
                if base_mod:
                    deps.update(_resolve_py_mod_name(base_mod, mod_to_files))
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    cand_sub = f"{base_mod}.{alias.name}" if base_mod else alias.name
                    deps.update(_resolve_py_mod_name(cand_sub, mod_to_files))
            elif isinstance(node, ast.Call):
                if _is_dynamic_import_call(node):
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        mod_tok = node.args[0].value.strip()
                        if mod_tok and "*" not in mod_tok:
                            deps.update(_resolve_py_mod_name(mod_tok, mod_to_files))
                        else:
                            is_unbounded = True
                    else:
                        is_unbounded = True
                sp_kind = _is_subproc_call_node(node)
                if sp_kind:
                    arg_strs = _collect_ast_str_constants(node)
                    for s_val in arg_strs:
                        if any(mk in s_val for mk in _PY_UNBOUNDED_SUBPROC_MARKERS):
                            is_unbounded = True
                        p_ref = _resolve_py_file_ref(s_val, py_files)
                        if p_ref:
                            deps.add(p_ref)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                d_ref = _resolve_py_data_ref(node.value, data_files)
                if d_ref:
                    d_deps.add(d_ref)
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                p_expr = _extract_py_static_str(node, {}, is_root_alias=True)
                if p_expr:
                    d_ref = _resolve_py_data_ref(p_expr, data_files)
                    if d_ref:
                        d_deps.add(d_ref)

        deps.discard(rel_py)
        imports_map[rel_py] = deps
        data_deps_map[rel_py] = d_deps
        if is_unbounded:
            unbounded_set.add(rel_py)

    return {
        "py_files": py_files,
        "mod_to_files": mod_to_files,
        "data_files": data_files,
        "imports": imports_map,
        "data_deps": data_deps_map,
        "unbounded": unbounded_set,
    }


def _resolve_py_closure_bfs(
    seed_files: set[str],
    direct_data: set[str],
    graph: dict,
) -> tuple[set[str] | None, str]:
    unbounded = graph["unbounded"]
    imports_map = graph["imports"]
    data_deps_map = graph["data_deps"]
    visited: set[str] = set()
    closure: set[str] = set(direct_data)
    q = deque(sorted(seed_files))
    while q:
        cur = q.popleft()
        if cur in visited:
            continue
        if cur in unbounded:
            return None, "python_dynamic_import"
        visited.add(cur)
        closure.add(cur)
        closure.update(data_deps_map.get(cur) or ())
        for nxt in sorted(imports_map.get(cur) or ()):
            if nxt not in visited:
                q.append(nxt)
    if not closure:
        return None, "python_empty_closure"
    return closure, ""


def _parse_py_unittest_targets_from_tokens(tokens: list[str], graph: dict) -> set[str] | None:
    if not tokens:
        return None
    py_files = graph["py_files"]
    mod_to_files = graph["mod_to_files"]
    matched: set[str] = set()
    idx = 0
    while idx < len(tokens):
        tok = str(tokens[idx] or "").strip()
        idx += 1
        if not tok:
            continue
        if tok in _PY_UNITTEST_FLAGS:
            continue
        if tok == "-k":
            if idx >= len(tokens):
                return None
            idx += 1
            continue
        if tok.startswith("-") or tok == "discover":
            return None
        norm = _norm_rel(tok.replace("\\", "/"))
        if norm in py_files:
            matched.add(norm)
            continue
        if norm.endswith(".py"):
            return None
        # 模块名或测试类/方法点分路径，如 tests.test_foo.TestBar.test_baz
        parts = [p for p in tok.split(".") if p]
        hit: set[str] = set()
        for end_i in range(len(parts), 0, -1):
            cand = ".".join(parts[:end_i])
            if cand in mod_to_files:
                hit.update(mod_to_files[cand])
                break
        if not hit:
            return None
        matched.update(hit)
    return matched if matched else None


def _is_py_interp_token(tok: str) -> bool:
    if tok == "<PY>":
        return True
    name = Path(tok).name.lower()
    return name in ("python", "python3") or bool(re.fullmatch(r"python3\.\d+", name))


def _classify_py_subproc_tokens(
    tokens: list[str],
    graph: dict,
) -> tuple[bool, set[str]]:
    if not tokens:
        return False, set()
    joined_lower = " ".join(tokens).lower()
    if any(mk in joined_lower for mk in _PY_UNBOUNDED_SUBPROC_MARKERS):
        return False, set()
    head = tokens[0]
    if _is_py_interp_token(head):
        pos = 1
        while pos < len(tokens) and tokens[pos] in _PY_INTERP_FLAGS:
            pos += 1
        if pos + 1 < len(tokens) and tokens[pos] == "-m" and tokens[pos + 1] == "unittest":
            targets = _parse_py_unittest_targets_from_tokens(tokens[pos + 2 :], graph)
            if targets:
                return True, targets
            return False, set()
        if pos < len(tokens):
            script_ref = _resolve_py_file_ref(tokens[pos], graph["py_files"])
            if script_ref == "scripts/osmp.py":
                return True, {script_ref}
        return False, set()
    tool_name = Path(head).name.lower()
    if tool_name in _PY_EXT_TOOLS:
        # 外部工具调用不可包含仓内脚本文件，避免遗漏间接依赖
        for tok in tokens[1:]:
            if _resolve_py_file_ref(tok, graph["py_files"]):
                return False, set()
        return True, set()
    return False, set()


def _collect_py_assign_maps(
    stmts: list[ast.stmt],
    base_str: dict[str, str | None],
    base_seq: dict[str, list[str] | None],
) -> tuple[dict[str, str | None], dict[str, list[str] | None]]:
    str_map = dict(base_str)
    seq_map = dict(base_seq)
    for node in stmts:
        targets: list[ast.expr] = []
        val_node: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            val_node = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            val_node = node.value
        if val_node is None:
            continue
        for tgt in targets:
            if not isinstance(tgt, ast.Name):
                continue
            name = tgt.id
            sv = _extract_py_static_str(val_node, str_map, is_root_alias=True)
            if sv is not None:
                if name in str_map and str_map[name] != sv:
                    str_map[name] = None
                else:
                    str_map[name] = sv
            sq = _extract_py_static_seq(val_node, str_map, seq_map)
            if sq is not None:
                if name in seq_map and seq_map[name] is not None:
                    merged = list(seq_map[name] or [])
                    for item in sq:
                        if item not in merged:
                            merged.append(item)
                    seq_map[name] = merged
                else:
                    seq_map[name] = list(sq)
    return str_map, seq_map


def _is_pure_time_py_snippet(snippet: str) -> bool:
    clean = str(snippet or "").strip()
    return bool(re.fullmatch(r"import\s+time;\s*print\(int\(time\.(?:monotonic|time)\(\)\s*\*\s*1000\)\)", clean))


def _parse_simple_python_unittest_shell_script(
    text: str,
    graph: dict,
) -> tuple[set[str] | None, str]:
    lines = text.splitlines()
    if not lines:
        return None, "empty_script"
    shebang = lines[0].strip().lower()
    if not (shebang.startswith("#!") and ("sh" in shebang or "bash" in shebang)):
        return None, "not_shell_script"

    # 剥离续行、注释与空行
    logical: list[str] = []
    buf = ""
    for raw in lines[1:]:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1] + " "
            continue
        buf += stripped
        logical.append(buf.strip())
        buf = ""
    if buf.strip():
        logical.append(buf.strip())

    var_paths: dict[str, str] = {}
    unittest_seeds: set[str] = set()
    py_files = graph["py_files"]

    def _expand_shell_var(tok: str) -> str:
        t = tok.strip().strip('"').strip("'")
        if t.startswith("${") and t.endswith("}"):
            vname = t[2:-1]
            if vname in var_paths:
                return var_paths[vname]
        elif t.startswith("$") and t[1:] in var_paths:
            return var_paths[t[1:]]
        return t

    def _check_unittest_cmd(cmd_str: str) -> bool:
        try:
            toks = shlex.split(cmd_str)
        except ValueError:
            return False
        if not toks or not _is_py_interp_token(toks[0]):
            return False
        pos = 1
        while pos < len(toks) and toks[pos] in _PY_INTERP_FLAGS:
            pos += 1
        if pos + 1 >= len(toks) or toks[pos] != "-m" or toks[pos + 1] != "unittest":
            return False
        expanded = [_expand_shell_var(t) for t in toks[pos + 2 :]]
        targets = _parse_py_unittest_targets_from_tokens(expanded, graph)
        if not targets:
            return False
        unittest_seeds.update(targets)
        return True

    for ln in logical:
        if any(mk in ln.lower() for mk in _PY_UNBOUNDED_SUBPROC_MARKERS):
            return None, "shell_non_unittest"
        if re.fullmatch(r"set\s+-[euox pipefail]+", ln):
            continue
        if ln in ("do", "done", "then", "else", "fi", "esac", "shift", ";;", "*)", "--repo)", "--repo=*)", "rc=$?"):
            continue
        if re.match(r"^(?:while|for|if|elif|case)\b", ln):
            if "$(" in ln or "`" in ln:
                return None, "shell_non_unittest"
            if re.search(r"\b(?:python|python3|pytest|go|cargo|node|bash|sh)\b", ln):
                return None, "shell_non_unittest"
            if ";" in ln and not re.fullmatch(r"[^;]+;\s*(?:then|do)", ln):
                return None, "shell_non_unittest"
            continue
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=\$\(\([A-Za-z0-9_+\-*/% ()]+\)\)", ln):
            continue
        if re.match(r"^(?:printf|echo|exit)(?:\s|$)", ln):
            if "$(" in ln or "`" in ln:
                return None, "shell_non_unittest"
            continue
        m_var = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)="?\$\{?repo\}?/([^"$`]+)"?', ln)
        if m_var:
            cand_rel = _norm_rel(m_var.group(2))
            if cand_rel in py_files:
                var_paths[m_var.group(1)] = cand_rel
            continue
        if re.fullmatch(r'(?:repo|REPO)="?(?:\.|\$1|\$\{1#--repo=\})"?', ln):
            continue
        m_time = re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=\$\(\s*python3?\s+-c\s+(['\"])(.*?)\1\s*\)", ln)
        if m_time and _is_pure_time_py_snippet(m_time.group(2)):
            continue
        # 形如 out="$( (cd "$repo" && python3 -B -m unittest -v tests/foo.py) 2>&1 )"
        m_cap = re.fullmatch(
            r'[A-Za-z_][A-Za-z0-9_]*="\$\(\s*(?:\(\s*)?(?:cd\s+"?\$?\{?repo\}?"?\s*&&\s*)?(python3?\s+[^()]+?)\s*(?:\)\s*)?(?:2>&1)?\s*\)"',
            ln,
        )
        if m_cap:
            if not _check_unittest_cmd(m_cap.group(1)):
                return None, "shell_non_unittest"
            continue
        m_dir = re.fullmatch(
            r'(?:\(\s*)?(?:cd\s+"?\$?\{?repo\}?"?\s*&&\s*)?(python3?\s+[^();|&]+?)\s*(?:\)\s*)?(?:2>&1)?',
            ln,
        )
        if m_dir:
            if not _check_unittest_cmd(m_dir.group(1)):
                return None, "shell_non_unittest"
            continue
        return None, "shell_non_unittest"

    if not unittest_seeds:
        return None, "shell_non_unittest"
    return unittest_seeds, ""


def _resolve_python_verify_closure(
    repo: Path,
    vs: Path,
    repo_py_graph: dict | None = None,
    script_tree_cache: dict[str, ast.AST | None] | None = None,
) -> tuple[dict | None, str]:
    """解析 Python 或简单 Shell-Unittest 验证脚本的静态可证明依赖闭包。"""
    try:
        raw = vs.read_bytes()
    except OSError:
        return None, "script_unreadable"
    if b"\x00" in raw[:8192]:
        return None, "binary_script"
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    shebang = lines[0].strip().lower() if lines else ""
    is_python = vs.suffix.lower() == ".py" or (shebang.startswith("#!") and "python" in shebang)
    is_shell = vs.suffix.lower() == ".sh" or (shebang.startswith("#!") and ("sh" in shebang or "bash" in shebang))
    if not is_python and not is_shell:
        return None, "not_python_or_shell"

    graph = repo_py_graph if repo_py_graph is not None else _build_repo_python_import_graph(repo)

    if is_shell and not is_python:
        seeds, s_reason = _parse_simple_python_unittest_shell_script(text, graph)
        if seeds is None:
            return None, s_reason or "shell_non_unittest"
        closure, c_reason = _resolve_py_closure_bfs(seeds, set(), graph)
        if closure is None:
            return None, c_reason or "python_dynamic_import"
        sorted_files = sorted(closure)
        closure_sha = hashlib.sha256("\n".join(sorted_files).encode("utf-8")).hexdigest()
        return {
            "provable": True,
            "kind": "python_ast",
            "reason": "shell_python_unittest_closure",
            "closure_files": closure,
            "closure_file_count": len(sorted_files),
            "closure_sha256": closure_sha,
            "pkg_patterns": [],
            "cwd_rel": ".",
            "modfile_rel": "",
            "build_flags": [],
            "build_env": {},
        }, ""

    vs_cache_key = f"{vs.resolve()}:{_sha256_bytes(raw)}"
    if script_tree_cache is not None and vs_cache_key in script_tree_cache:
        tree = script_tree_cache[vs_cache_key]
        if tree is None:
            return None, "python_parse_failed"
    else:
        try:
            tree = ast.parse(text, filename=str(vs))
        except SyntaxError:
            if script_tree_cache is not None:
                script_tree_cache[vs_cache_key] = None
            return None, "python_parse_failed"
        if script_tree_cache is not None:
            script_tree_cache[vs_cache_key] = tree

    mod_to_files = graph["mod_to_files"]
    data_files = graph["data_files"]
    seed_files: set[str] = set()
    direct_data: set[str] = set()

    # 1) 收集顶层静态常量
    top_str, top_seq = _collect_py_assign_maps(tree.body, {}, {})

    # 2) 识别纯 unittest 包装辅助函数（如 def _run_unittest(repo, targets)）
    unittest_wrappers: dict[str, int] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        arg_names = [a.arg for a in node.args.args]
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Call) or _is_subproc_call_node(sub) != "subprocess":
                continue
            if not sub.args or not isinstance(sub.args[0], (ast.List, ast.Tuple)):
                continue
            elts = sub.args[0].elts
            if len(elts) < 4:
                continue
            head_tok = _extract_py_static_str(elts[0], top_str)
            if not head_tok or not _is_py_interp_token(head_tok):
                continue
            pos = 1
            while pos < len(elts):
                fv = _extract_py_static_str(elts[pos], top_str)
                if fv in _PY_INTERP_FLAGS:
                    pos += 1
                else:
                    break
            if pos + 1 >= len(elts):
                continue
            if (
                _extract_py_static_str(elts[pos], top_str) == "-m"
                and _extract_py_static_str(elts[pos + 1], top_str) == "unittest"
            ):
                for rem_e in elts[pos + 2 :]:
                    if isinstance(rem_e, ast.Starred) and isinstance(rem_e.value, ast.Name):
                        if rem_e.value.id in arg_names:
                            unittest_wrappers[node.name] = arg_names.index(rem_e.value.id)
                            break

    def _scan_scope(
        stmts: list[ast.stmt],
        s_map: dict[str, str | None],
        q_map: dict[str, list[str] | None],
        wrapper_param_name: str = "",
    ) -> tuple[bool, str]:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                l_str, l_seq = _collect_py_assign_maps(stmt.body, s_map, q_map)
                w_idx = unittest_wrappers.get(stmt.name)
                w_param = stmt.args.args[w_idx].arg if (w_idx is not None and w_idx < len(stmt.args.args)) else ""
                ok_s, rsn_s = _scan_scope(stmt.body, l_str, l_seq, wrapper_param_name=w_param)
                if not ok_s:
                    return False, rsn_s
                continue
            if isinstance(stmt, ast.ClassDef):
                ok_s, rsn_s = _scan_scope(stmt.body, s_map, q_map, wrapper_param_name=wrapper_param_name)
                if not ok_s:
                    return False, rsn_s
                continue
            for node in ast.walk(stmt):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        seed_files.update(_resolve_py_mod_name(alias.name, mod_to_files))
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        return False, "python_dynamic_import"
                    base_mod = node.module or ""
                    if base_mod:
                        seed_files.update(_resolve_py_mod_name(base_mod, mod_to_files))
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        cand_sub = f"{base_mod}.{alias.name}" if base_mod else alias.name
                        seed_files.update(_resolve_py_mod_name(cand_sub, mod_to_files))
                elif isinstance(node, ast.Call):
                    if _is_dynamic_import_call(node):
                        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                            mod_tok = node.args[0].value.strip()
                            if mod_tok and "*" not in mod_tok:
                                seed_files.update(_resolve_py_mod_name(mod_tok, mod_to_files))
                            else:
                                return False, "python_dynamic_import"
                        else:
                            return False, "python_dynamic_import"
                    if isinstance(node.func, ast.Name) and node.func.id in unittest_wrappers:
                        p_idx = unittest_wrappers[node.func.id]
                        if p_idx >= len(node.args):
                            return False, "python_dynamic_subprocess"
                        w_seq = _extract_py_static_seq(node.args[p_idx], s_map, q_map)
                        if w_seq is None:
                            return False, "python_dynamic_subprocess"
                        w_targets = _parse_py_unittest_targets_from_tokens(w_seq, graph)
                        if not w_targets:
                            return False, "python_dynamic_subprocess"
                        seed_files.update(w_targets)
                    sp_kind = _is_subproc_call_node(node)
                    if sp_kind == "os_exec":
                        return False, "python_dynamic_subprocess"
                    if sp_kind == "subprocess":
                        if any(kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value for kw in node.keywords):
                            return False, "python_dynamic_subprocess"
                        if not node.args:
                            return False, "python_dynamic_subprocess"
                        cmd_node = node.args[0]
                        if (
                            wrapper_param_name
                            and isinstance(cmd_node, (ast.List, ast.Tuple))
                            and any(
                                isinstance(e, ast.Starred)
                                and isinstance(e.value, ast.Name)
                                and e.value.id == wrapper_param_name
                                for e in cmd_node.elts
                            )
                        ):
                            # 已由包装器全部调用点静态核验
                            continue
                        # 特判外部非仓内工具（如 git / archify）允许含动态参数，但须排除仓内脚本路径与全仓扫描器
                        if isinstance(cmd_node, (ast.List, ast.Tuple)) and cmd_node.elts:
                            h_tok0 = _extract_py_static_str(cmd_node.elts[0], s_map, is_root_alias=True)
                            if h_tok0 and Path(h_tok0).name.lower() in _PY_EXT_TOOLS:
                                arg_strs = _collect_ast_str_constants(cmd_node)
                                safe_ext = not any(
                                    any(mk in sv.lower() for mk in _PY_UNBOUNDED_SUBPROC_MARKERS)
                                    or bool(_resolve_py_file_ref(sv, graph["py_files"]))
                                    or bool(_resolve_py_data_ref(sv, data_files) and sv.lower().endswith((".sh", ".py")))
                                    for sv in arg_strs
                                )
                                if safe_ext and Path(h_tok0).name.lower() in ("git", "archify"):
                                    continue
                        # 特判 [sys.executable, str(scripts_dir / "osmp.py"), *args]
                        if isinstance(cmd_node, (ast.List, ast.Tuple)) and len(cmd_node.elts) >= 2:
                            h_tok = _extract_py_static_str(cmd_node.elts[0], s_map, is_root_alias=True)
                            s_tok = _extract_py_static_str(cmd_node.elts[1], s_map, is_root_alias=True)
                            if (
                                h_tok
                                and _is_py_interp_token(h_tok)
                                and s_tok
                                and _resolve_py_file_ref(s_tok, graph["py_files"]) == "scripts/osmp.py"
                            ):
                                seed_files.add("scripts/osmp.py")
                                continue
                        cmd_toks = _extract_py_static_seq(cmd_node, s_map, q_map)
                        if cmd_toks is None:
                            return False, "python_dynamic_subprocess"
                        sp_ok, sp_seeds = _classify_py_subproc_tokens(cmd_toks, graph)
                        if not sp_ok:
                            return False, "python_dynamic_subprocess"
                        seed_files.update(sp_seeds)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    d_ref = _resolve_py_data_ref(node.value, data_files)
                    if d_ref:
                        direct_data.add(d_ref)
                elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                    p_expr = _extract_py_static_str(node, s_map, is_root_alias=True)
                    if p_expr:
                        d_ref = _resolve_py_data_ref(p_expr, data_files)
                        if d_ref:
                            direct_data.add(d_ref)
        return True, ""

    ok_scan, scan_rsn = _scan_scope(tree.body, top_str, top_seq)
    if not ok_scan:
        return None, scan_rsn

    closure, c_reason = _resolve_py_closure_bfs(seed_files, direct_data, graph)
    if closure is None:
        return None, c_reason or "python_dynamic_import"
    sorted_files = sorted(closure)
    closure_sha = hashlib.sha256("\n".join(sorted_files).encode("utf-8")).hexdigest()
    return {
        "provable": True,
        "kind": "python_ast",
        "reason": "python_ast_import_closure",
        "closure_files": closure,
        "closure_file_count": len(sorted_files),
        "closure_sha256": closure_sha,
        "pkg_patterns": [],
        "cwd_rel": ".",
        "modfile_rel": "",
        "build_flags": [],
        "build_env": {},
    }, ""


def _analyze_verify_script_deps(
    repo: Path,
    eph_root: Path,
    verify_scripts: list[Path],
    py_tree_cache: dict[str, ast.AST | None] | None = None,
) -> tuple[dict[str, dict], dict[str, dict]]:
    """分析各验证脚本是否可证明依赖闭包（支持简单固定 go test 包脚本与 Python AST / Shell-Unittest 脚本）。"""
    dep_plan: dict[str, dict] = {}
    dep_meta: dict[str, dict] = {}
    repo_py_graph: dict | None = None
    script_tree_cache: dict[str, ast.AST | None] = {}
    py_specific_reasons = frozenset({
        "python_dynamic_import",
        "python_dynamic_subprocess",
        "python_parse_failed",
        "python_empty_closure",
    })
    for vs in sorted(verify_scripts, key=lambda p: p.name):
        spec, parse_reason = _parse_simple_go_test_shell_script(vs)
        if spec is None:
            if repo_py_graph is None:
                repo_py_graph = _build_repo_python_import_graph(repo, py_tree_cache=py_tree_cache)
            py_resolved, py_reason = _resolve_python_verify_closure(
                repo, vs, repo_py_graph=repo_py_graph, script_tree_cache=script_tree_cache
            )
            if py_resolved is not None:
                info = py_resolved
            else:
                chosen_reason = (
                    py_reason
                    if py_reason in py_specific_reasons
                    else (parse_reason or py_reason or "unknown_script")
                )
                info = {
                    "provable": False,
                    "kind": "unknown",
                    "reason": chosen_reason,
                    "closure_files": set(),
                    "closure_file_count": 0,
                    "closure_sha256": "",
                    "pkg_patterns": [],
                    "cwd_rel": ".",
                    "modfile_rel": "",
                    "build_flags": [],
                    "build_env": {},
                }
        else:
            resolved, close_reason = _resolve_go_test_closure(repo, eph_root, spec)
            if resolved is not None:
                info = resolved
            else:
                info = {
                    "provable": False,
                    "kind": "go_test",
                    "reason": close_reason or "go_list_failed",
                    "closure_files": set(),
                    "closure_file_count": 0,
                    "closure_sha256": "",
                    "pkg_patterns": list(spec.get("pkg_patterns") or []),
                    "cwd_rel": str(spec.get("cwd_rel") or "."),
                    "modfile_rel": str(spec.get("modfile_rel") or ""),
                    "build_flags": list(spec.get("build_flags") or []),
                    "build_env": dict(spec.get("build_env") or {}),
                }
        dep_plan[vs.name] = info
        dep_meta[vs.name] = _to_verify_script_dep_meta(info)
    return dep_plan, dep_meta


def _classify_verify_script_for_mutant(
    entry: dict,
    mut_file: str,
    dep_info: dict | None,
    *,
    repo: Path | None = None,
    go_mod_cache: dict[Path, dict] | None = None,
) -> tuple[str, str]:
    """基于可证明闭包判定单个验证脚本对变异体的调度归类：matched / unmatched / skipped。"""
    target = str(mut_file or "").strip()
    norm_target = _norm_rel(target)
    touches = entry.get("touches") or []
    is_touch_match = bool(target and _matches_whitelist(target, touches))
    if isinstance(dep_info, dict) and dep_info.get("provable"):
        if not norm_target:
            return ("matched" if is_touch_match else "unmatched"), "empty_mut_file"
        if dep_info.get("kind") == "python_ast":
            if is_touch_match or norm_target in (dep_info.get("closure_files") or ()):
                return ("matched" if is_touch_match else "unmatched"), "in_python_ast_closure"
            return "skipped", "not_in_python_ast_closure"
        modfile_rel = _norm_rel(str(dep_info.get("modfile_rel") or ""))
        if Path(norm_target).name in _GO_MOD_META_NAMES or (modfile_rel and norm_target == modfile_rel):
            return ("matched" if is_touch_match else "unmatched"), "go_mod_meta"
        if norm_target in (dep_info.get("closure_files") or ()):
            return ("matched" if is_touch_match else "unmatched"), "in_go_list_closure"
        return "skipped", "not_in_go_list_closure"
    if (
        not is_touch_match
        and norm_target
        and Path(norm_target).suffix.lower() == ".go"
    ):
        eff_repo = repo
        eff_cache = go_mod_cache
        if eff_repo is None and isinstance(dep_info, dict) and dep_info.get("_repo_root"):
            eff_repo = Path(str(dep_info["_repo_root"]))
        if eff_cache is None and isinstance(dep_info, dict) and isinstance(dep_info.get("_go_mod_cache"), dict):
            eff_cache = dep_info["_go_mod_cache"]
        if eff_repo is not None and _is_go_script_disjoint_by_reverse_closure(
            entry, norm_target, dep_info, eff_repo, _go_mod_cache=eff_cache
        ):
            return "skipped", "disjoint_go_reverse_closure"
    reason = str(dep_info.get("reason") or "missing_dep_info") if isinstance(dep_info, dict) else "missing_dep_info"
    return ("matched" if is_touch_match else "unmatched"), reason


def _order_verify_scripts_for_mutant(
    verify_entries: list[dict],
    mut_file: str,
    impacted_files: set[str] | None = None,
    script_deps_map: dict[str, dict] | None = None,
    stats_out: dict | None = None,
    repo: Path | None = None,
    go_mod_cache: dict[Path, dict] | None = None,
) -> tuple[list[Path], list[Path]]:
    matched: list[dict] = []
    unmatched: list[dict] = []
    target = str(mut_file or "").strip()
    if script_deps_map is not None:
        skip_reasons: dict[str, int] = {}
        keep_reasons: dict[str, int] = {}
        unmatched_skipped = 0
        unmatched_kept_in_closure = 0
        unmatched_kept_conservative = 0
        unmatched_total_possible = 0
        for entry in verify_entries:
            vs_name = entry["script"].name
            dep_info = script_deps_map.get(vs_name)
            disp, reason = _classify_verify_script_for_mutant(
                entry, target, dep_info, repo=repo, go_mod_cache=go_mod_cache
            )
            is_touch_match = bool(target and _matches_whitelist(target, entry.get("touches") or []))
            if not is_touch_match:
                unmatched_total_possible += 1
            if disp == "matched":
                matched.append(entry)
            elif disp == "unmatched":
                unmatched.append(entry)
                keep_reasons[reason] = keep_reasons.get(reason, 0) + 1
                if isinstance(dep_info, dict) and dep_info.get("provable"):
                    unmatched_kept_in_closure += 1
                else:
                    unmatched_kept_conservative += 1
            else:
                if not is_touch_match:
                    unmatched_skipped += 1
                skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
        if stats_out is not None:
            stats_out["unmatched_total_possible"] = unmatched_total_possible
            stats_out["unmatched_scheduled"] = len(unmatched)
            stats_out["unmatched_skipped_provable"] = unmatched_skipped
            stats_out["unmatched_kept_in_closure"] = unmatched_kept_in_closure
            stats_out["unmatched_kept_conservative"] = unmatched_kept_conservative
            stats_out["skip_reasons"] = skip_reasons
            stats_out["keep_reasons"] = keep_reasons
        matched.sort(key=lambda e: (float(e.get("elapsed_sec", 5.0)), e["script"].name))
        unmatched.sort(key=lambda e: (float(e.get("elapsed_sec", 5.0)), e["script"].name))
        return [e["script"] for e in matched], [e["script"] for e in unmatched]

    norm_impacted = (
        {_norm_rel(p) for p in impacted_files if _norm_rel(p)}
        if impacted_files is not None
        else None
    )
    for entry in verify_entries:
        touches = entry.get("touches") or []
        if target and _matches_whitelist(target, touches):
            matched.append(entry)
        elif norm_impacted is None:
            unmatched.append(entry)
        else:
            keep = False
            for raw_t in touches:
                t = str(raw_t or "").strip()
                if not t:
                    continue
                if any(ch in t for ch in ("*", "?", "[")):
                    keep = True
                    break
                nt = _norm_rel(t)
                if (_is_code_file(nt) or _is_test_file(nt)) and nt in norm_impacted:
                    keep = True
                    break
            if keep:
                unmatched.append(entry)
    matched.sort(key=lambda e: (float(e.get("elapsed_sec", 5.0)), e["script"].name))
    unmatched.sort(key=lambda e: (float(e.get("elapsed_sec", 5.0)), e["script"].name))
    return [e["script"] for e in matched], [e["script"] for e in unmatched]


def _summarize_verify_schedule(
    verify_entries: list[dict],
    sorted_mutants: list[dict],
    verify_dep_plan: dict[str, dict],
    eval_stats: dict | None = None,
    repo: Path | None = None,
    go_mod_cache: dict[Path, dict] | None = None,
) -> dict:
    """汇总脚本级可证明依赖分布、全量计划缩减计数与本次评估实测调度计数。"""
    reasons: dict[str, int] = {}
    scripts_summary: dict[str, dict] = {}
    provable_n = 0
    for name in sorted(verify_dep_plan.keys()):
        info = verify_dep_plan[name]
        is_p = bool(info.get("provable"))
        rsn = str(info.get("reason") or "unknown")
        if is_p:
            provable_n += 1
        reasons[rsn] = reasons.get(rsn, 0) + 1
        scripts_summary[name] = {
            "provable": is_p,
            "kind": str(info.get("kind") or "unknown"),
            "reason": rsn,
            "closure_file_count": int(info.get("closure_file_count") or 0),
            "closure_sha256": str(info.get("closure_sha256") or ""),
        }
    total_scripts = len(verify_dep_plan)
    planned_possible = 0
    planned_scheduled = 0
    planned_skipped = 0
    planned_in_closure = 0
    planned_conservative = 0
    planned_skip_reasons: dict[str, int] = {}
    planned_keep_reasons: dict[str, int] = {}
    for mut in sorted_mutants:
        st: dict = {}
        order_kwargs: dict = {
            "script_deps_map": verify_dep_plan,
            "stats_out": st,
        }
        if repo is not None:
            order_kwargs["repo"] = repo
        if go_mod_cache is not None:
            order_kwargs["go_mod_cache"] = go_mod_cache
        _order_verify_scripts_for_mutant(
            verify_entries,
            mut["file"],
            **order_kwargs,
        )
        planned_possible += int(st.get("unmatched_total_possible", 0))
        planned_scheduled += int(st.get("unmatched_scheduled", 0))
        planned_skipped += int(st.get("unmatched_skipped_provable", 0))
        planned_in_closure += int(st.get("unmatched_kept_in_closure", 0))
        planned_conservative += int(st.get("unmatched_kept_conservative", 0))
        for k, v in (st.get("skip_reasons") or {}).items():
            planned_skip_reasons[k] = planned_skip_reasons.get(k, 0) + int(v)
        for k, v in (st.get("keep_reasons") or {}).items():
            planned_keep_reasons[k] = planned_keep_reasons.get(k, 0) + int(v)

    ev = eval_stats or {}
    return {
        "scheduler_version": SYNTH_VERIFY_SCHEDULER_VERSION,
        "scripts_total": total_scripts,
        "scripts_provable": provable_n,
        "scripts_conservative_full": max(0, total_scripts - provable_n),
        "reasons": dict(sorted(reasons.items())),
        "scripts": scripts_summary,
        "planned_evaluations": len(sorted_mutants),
        "planned_unmatched_total_possible": planned_possible,
        "planned_unmatched_scheduled": planned_scheduled,
        "planned_unmatched_skipped_provable": planned_skipped,
        "planned_unmatched_kept_in_closure": planned_in_closure,
        "planned_unmatched_kept_conservative": planned_conservative,
        "planned_skip_reasons": dict(sorted(planned_skip_reasons.items())),
        "planned_keep_reasons": dict(sorted(planned_keep_reasons.items())),
        "evaluated_mutants": int(ev.get("evaluated_mutants", 0)),
        "evaluated_unmatched_total_possible": int(ev.get("unmatched_total_possible", 0)),
        "evaluated_unmatched_scheduled": int(ev.get("unmatched_scheduled", 0)),
        "evaluated_unmatched_skipped_provable": int(ev.get("unmatched_skipped_provable", 0)),
        "evaluated_unmatched_kept_in_closure": int(ev.get("unmatched_kept_in_closure", 0)),
        "evaluated_unmatched_kept_conservative": int(ev.get("unmatched_kept_conservative", 0)),
        "evaluated_skip_reasons": dict(sorted((ev.get("skip_reasons") or {}).items())),
        "evaluated_keep_reasons": dict(sorted((ev.get("keep_reasons") or {}).items())),
    }


def _floor_pow2(n: int) -> int:
    if n <= 1:
        return 1
    return 1 << (int(n).bit_length() - 1)


def _extract_mem_used_ratio(resources: dict) -> float | None:
    raw_used = resources.get("mem_used_ratio")
    if raw_used is not None:
        return min(1.0, max(0.0, float(raw_used)))
    raw_avail = resources.get("mem_avail_ratio")
    if raw_avail is not None:
        return min(1.0, max(0.0, 1.0 - float(raw_avail)))
    mem_total_mb = resources.get("mem_total_mb")
    mem_avail_mb = resources.get("mem_avail_mb")
    if mem_total_mb is not None and float(mem_total_mb) > 0 and mem_avail_mb is not None:
        avail_ratio = min(1.0, max(0.0, float(mem_avail_mb) / float(mem_total_mb)))
        return min(1.0, max(0.0, 1.0 - avail_ratio))
    return None


def _read_host_cpu_ticks() -> tuple[int, int, int, int] | None:
    """读取宿主机累计 CPU ticks (user, system, idle, nice)，无子进程，失败返回 None。"""
    global _DARWIN_LIBC
    if sys.platform == "darwin":
        try:
            import ctypes

            with _CPU_TICKS_LOCK:
                if _DARWIN_LIBC is None:
                    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
                    libc.mach_host_self.argtypes = []
                    libc.mach_host_self.restype = ctypes.c_uint32
                    libc.mach_task_self.argtypes = []
                    libc.mach_task_self.restype = ctypes.c_uint32
                    libc.mach_port_deallocate.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
                    libc.mach_port_deallocate.restype = ctypes.c_int
                    libc.host_statistics.argtypes = [
                        ctypes.c_uint32,
                        ctypes.c_int,
                        ctypes.POINTER(ctypes.c_uint32),
                        ctypes.POINTER(ctypes.c_uint32),
                    ]
                    libc.host_statistics.restype = ctypes.c_int
                    _DARWIN_LIBC = libc
                libc = _DARWIN_LIBC
            host = libc.mach_host_self()
            try:
                info = (ctypes.c_uint32 * 4)()
                count = ctypes.c_uint32(4)
                # HOST_CPU_LOAD_INFO = 3, fields = [user, system, idle, nice]
                if libc.host_statistics(host, 3, info, ctypes.byref(count)) != 0 or count.value < 4:
                    return None
                return (int(info[0]), int(info[1]), int(info[2]), int(info[3]))
            finally:
                libc.mach_port_deallocate(libc.mach_task_self(), host)
        except (OSError, AttributeError, ValueError, TypeError):
            return None
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/stat", encoding="utf-8", errors="replace") as fh:
                first_line = fh.readline()
            if not first_line.startswith("cpu "):
                return None
            parts = first_line.split()[1:]
            if len(parts) < 4:
                return None
            vals = [int(p) for p in parts[:8]]
            user = vals[0]
            nice = vals[1]
            system = vals[2] + sum(vals[5:8])
            idle_all = vals[3] + (vals[4] if len(vals) > 4 else 0)
            return (user, system, idle_all, nice)
        except (OSError, ValueError):
            return None
    return None


def _extract_cpu_pressure_ratio(res: dict, cpu_count: int) -> tuple[float, bool]:
    """提取瞬时 CPU 压力比例；优先使用有限非布尔 cpu_util，缺省回退至 load_ratio。"""
    raw_cpu_util = res.get("cpu_util")
    if (
        isinstance(raw_cpu_util, (int, float))
        and not isinstance(raw_cpu_util, bool)
        and math.isfinite(float(raw_cpu_util))
    ):
        return max(0.0, float(raw_cpu_util)), True
    safe_cpus = max(1, int(cpu_count or 1))
    raw_load_ratio = res.get("load_ratio")
    if raw_load_ratio is not None:
        return max(0.0, float(raw_load_ratio)), False
    load_1m = max(0.0, float(res.get("load_1m") or 0.0))
    return load_1m / float(safe_cpus), False


def _sample_host_resources(eph_root: Path | None = None) -> dict:
    """采集宿主机实时 CPU/负载/内存/磁盘相对利用率（纯标准库，无第三方依赖）。"""
    global _CACHED_MEM_TOTAL_MB, _LAST_CPU_TICKS, _LAST_CPU_TICKS_TS, _LAST_CPU_UTIL
    cpu_count = max(1, os.cpu_count() or 4)
    cpu_util: float | None = None
    with _CPU_TICKS_LOCK:
        cur_ticks = _read_host_cpu_ticks()
        now_ts = time.monotonic()
        if cur_ticks is not None:
            if _LAST_CPU_TICKS is None or _LAST_CPU_TICKS_TS is None:
                _LAST_CPU_TICKS = cur_ticks
                _LAST_CPU_TICKS_TS = now_ts
                cpu_util = None
            else:
                dt = now_ts - _LAST_CPU_TICKS_TS
                if dt < 0.2:
                    cpu_util = _LAST_CPU_UTIL
                else:
                    if sys.platform == "darwin":
                        du = [(cur_ticks[i] - _LAST_CPU_TICKS[i]) & 0xFFFFFFFF for i in range(4)]
                    else:
                        du = [cur_ticks[i] - _LAST_CPU_TICKS[i] for i in range(4)]
                    if all(d >= 0 for d in du):
                        busy = du[0] + du[1] + du[3]
                        total = busy + du[2]
                        if total > 0:
                            _LAST_CPU_UTIL = min(1.0, max(0.0, float(busy) / float(total)))
                    _LAST_CPU_TICKS = cur_ticks
                    _LAST_CPU_TICKS_TS = now_ts
                    cpu_util = _LAST_CPU_UTIL
    load_1m = 0.0
    if hasattr(os, "getloadavg"):
        try:
            load_1m = max(0.0, float(os.getloadavg()[0]))
        except OSError:
            load_1m = 0.0
    load_ratio = load_1m / float(cpu_count)

    mem_total_mb: float | None = _CACHED_MEM_TOTAL_MB
    mem_avail_mb: float | None = None
    mem_avail_ratio: float | None = None
    vm_pressure_level = 1

    if sys.platform == "darwin":
        try:
            if mem_total_mb is None:
                sp = subprocess.run(
                    ["sysctl", "-n", "hw.memsize", "kern.memorystatus_vm_pressure_level"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if sp.returncode == 0:
                    toks = [ln.strip() for ln in (sp.stdout or "").splitlines() if ln.strip()]
                    if len(toks) >= 1 and toks[0].isdigit():
                        mem_total_mb = float(int(toks[0])) / (1024.0 * 1024.0)
                        _CACHED_MEM_TOTAL_MB = mem_total_mb
                    if len(toks) >= 2 and toks[1].isdigit():
                        vm_pressure_level = max(1, int(toks[1]))
            else:
                sp = subprocess.run(
                    ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if sp.returncode == 0:
                    tok = (sp.stdout or "").strip()
                    if tok.isdigit():
                        vm_pressure_level = max(1, int(tok))
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

        try:
            mp = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True, timeout=2)
            if mp.returncode == 0 and mp.stdout:
                if mem_total_mb is None:
                    m_tot = re.search(r"system has\s+(\d+)\s+\(", mp.stdout, flags=re.IGNORECASE)
                    if m_tot:
                        mem_total_mb = float(int(m_tot.group(1))) / (1024.0 * 1024.0)
                        _CACHED_MEM_TOTAL_MB = mem_total_mb
                m_pct = re.search(r"memory free percentage:\s*(\d+)%", mp.stdout, flags=re.IGNORECASE)
                if m_pct:
                    mem_avail_ratio = min(1.0, max(0.0, float(int(m_pct.group(1))) / 100.0))
                    if mem_total_mb is not None and mem_total_mb > 0:
                        mem_avail_mb = mem_total_mb * mem_avail_ratio
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

        if mem_avail_ratio is None:
            try:
                vp = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=2)
                if vp.returncode == 0 and vp.stdout:
                    page_size = 4096
                    m_ps = re.search(r"page size of\s+(\d+)\s+bytes", vp.stdout)
                    if m_ps:
                        page_size = max(512, int(m_ps.group(1)))
                    avail_pages = 0
                    found_any = False
                    for label in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
                        m_lbl = re.search(rf"^{re.escape(label)}:\s+(\d+)", vp.stdout, flags=re.MULTILINE)
                        if m_lbl:
                            avail_pages += int(m_lbl.group(1))
                            found_any = True
                    if found_any:
                        mem_avail_mb = float(avail_pages * page_size) / (1024.0 * 1024.0)
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
    elif sys.platform.startswith("linux"):
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            try:
                vals: dict[str, int] = {}
                for ln in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                    m_kv = re.match(r"^([A-Za-z0-9_()]+):\s+(\d+)\s+kB", ln)
                    if m_kv:
                        vals[m_kv.group(1)] = int(m_kv.group(2))
                if "MemTotal" in vals and vals["MemTotal"] > 0:
                    mem_total_mb = float(vals["MemTotal"]) / 1024.0
                    _CACHED_MEM_TOTAL_MB = mem_total_mb
                if "MemAvailable" in vals:
                    mem_avail_mb = float(vals["MemAvailable"]) / 1024.0
                elif "MemFree" in vals:
                    mem_avail_mb = float(
                        vals.get("MemFree", 0) + vals.get("Buffers", 0) + vals.get("Cached", 0)
                    ) / 1024.0
            except OSError:
                pass

    if mem_avail_ratio is None and mem_total_mb is not None and mem_total_mb > 0 and mem_avail_mb is not None:
        mem_avail_ratio = min(1.0, max(0.0, mem_avail_mb / mem_total_mb))
    if mem_avail_ratio is not None and sys.platform.startswith("linux"):
        mem_used_ratio = 1.0 - mem_avail_ratio
        if mem_used_ratio >= RESOURCE_MEM_CRITICAL_USED:
            vm_pressure_level = 4
        elif mem_used_ratio > RESOURCE_UTIL_LIMIT:
            vm_pressure_level = 2

    disk_total_mb: float | None = None
    disk_free_mb: float | None = None
    disk_free_ratio: float | None = None
    if eph_root is not None:
        try:
            probe_dir = Path(eph_root)
            if not probe_dir.exists():
                probe_dir = probe_dir.parent
            if probe_dir.exists():
                du = shutil.disk_usage(probe_dir)
                disk_total_mb = float(du.total) / (1024.0 * 1024.0)
                disk_free_mb = float(du.free) / (1024.0 * 1024.0)
                if du.total > 0:
                    disk_free_ratio = min(1.0, max(0.0, float(du.free) / float(du.total)))
        except OSError:
            disk_total_mb = None
            disk_free_mb = None
            disk_free_ratio = None

    return {
        "cpu_count": cpu_count,
        "cpu_util": round(cpu_util, 4) if cpu_util is not None else None,
        "load_1m": round(load_1m, 2),
        "load_ratio": round(load_ratio, 3),
        "mem_total_mb": round(mem_total_mb, 1) if mem_total_mb is not None else None,
        "mem_avail_mb": round(mem_avail_mb, 1) if mem_avail_mb is not None else None,
        "mem_avail_ratio": round(mem_avail_ratio, 3) if mem_avail_ratio is not None else None,
        "vm_pressure_level": vm_pressure_level,
        "disk_total_mb": round(disk_total_mb, 1) if disk_total_mb is not None else None,
        "disk_free_mb": round(disk_free_mb, 1) if disk_free_mb is not None else None,
        "disk_free_ratio": round(disk_free_ratio, 3) if disk_free_ratio is not None else None,
    }


def _estimate_worktree_size_mb(tree_path: Path) -> float:
    if os.name == "nt" or not Path(tree_path).is_dir():
        return 0.0
    try:
        proc = subprocess.run(
            ["du", "-sk", str(tree_path)],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if proc.returncode == 0 and proc.stdout:
            first = proc.stdout.strip().split()[0]
            if first.isdigit():
                return float(int(first)) / 1024.0
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return 0.0


def _compute_resource_worker_bounds(
    mutant_count: int,
    resources: dict,
    worktree_mb: float = 0.0,
) -> tuple[int, int]:
    """按总资源 80% 纯相对红线计算 2 的次幂 (初始并发, 资源上界)，不设任何绝对字节或核数封顶。"""
    if mutant_count <= 1:
        return 1, 1
    cpu_count = max(1, int(resources.get("cpu_count") or os.cpu_count() or 4))
    eff_cpu, _has_instant_cpu = _extract_cpu_pressure_ratio(resources, cpu_count)
    vm_pressure = int(resources.get("vm_pressure_level") or 1)
    mem_used_ratio = _extract_mem_used_ratio(resources)
    disk_free_mb = resources.get("disk_free_mb")

    cpu_ceiling = _floor_pow2(max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9))))
    if vm_pressure >= 4 or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_MEM_CRITICAL_USED):
        mem_ceiling = 1
    else:
        mem_ceiling = cpu_ceiling

    if disk_free_mb is not None and worktree_mb > 0.0:
        usable_disk_mb = max(0.0, float(disk_free_mb) * RESOURCE_UTIL_LIMIT)
        disk_ceiling = _floor_pow2(1 + int(usable_disk_mb // max(0.001, float(worktree_mb))))
    else:
        disk_ceiling = mutant_count

    ceiling = _floor_pow2(max(1, min(mutant_count, cpu_ceiling, mem_ceiling, disk_ceiling)))
    if (
        vm_pressure >= 4
        or eff_cpu >= RESOURCE_UTIL_LIMIT
        or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_UTIL_LIMIT)
    ):
        init_w = 1
    else:
        headroom_ratio = max(0.0, RESOURCE_UTIL_LIMIT - eff_cpu)
        if mem_used_ratio is not None:
            headroom_ratio = min(headroom_ratio, max(0.0, RESOURCE_UTIL_LIMIT - mem_used_ratio))
        init_w = min(ceiling, _floor_pow2(max(1, int(math.floor(float(cpu_count) * headroom_ratio + 1e-9)))))
    return init_w, ceiling


def _parse_pinned_synth_workers(mutant_count: int) -> int | None:
    raw = os.environ.get("OSMP_SYNTH_WORKERS", "").strip().lower()
    if not raw or raw == "auto":
        return None
    try:
        k = int(raw)
        if k > 0:
            return max(1, min(k, max(1, mutant_count)))
    except ValueError:
        pass
    return None


def _resolve_synth_workers(
    mutant_count: int,
    resources: dict | None = None,
    eph_root: Path | None = None,
) -> int:
    if mutant_count <= 1:
        return 1
    pinned = _parse_pinned_synth_workers(mutant_count)
    if pinned is not None:
        return pinned
    res = resources if resources is not None else _sample_host_resources(eph_root=eph_root)
    init_w, _ = _compute_resource_worker_bounds(mutant_count, res)
    return init_w


class _AdaptiveWorkerController:
    """基于总资源 80% 纯相对红线与吞吐反馈的 2 的次幂自适应并发控制器。"""

    def __init__(
        self,
        mutant_count: int,
        pinned_workers: int | None = None,
        resource_sampler=None,
        worktree_mb: float = 0.0,
        now: float | None = None,
        scale_up_cooldown_sec: float = DEFAULT_SCALE_UP_COOLDOWN_SEC,
        scale_down_cooldown_sec: float = DEFAULT_SCALE_DOWN_COOLDOWN_SEC,
        healthy_live_ticks_required: int = DEFAULT_HEALTHY_LIVE_TICKS_REQUIRED,
        soft_ceiling_backoff_sec: float = DEFAULT_SOFT_CEILING_BACKOFF_SEC,
    ) -> None:
        self.mutant_count = max(1, int(mutant_count))
        self.resource_sampler = resource_sampler or _sample_host_resources
        self.worktree_mb = max(0.0, float(worktree_mb))
        self.scale_up_cooldown_sec = max(0.0, float(scale_up_cooldown_sec))
        self.scale_down_cooldown_sec = max(0.0, float(scale_down_cooldown_sec))
        self.healthy_live_ticks_required = max(1, int(healthy_live_ticks_required))
        self.soft_ceiling_backoff_sec = max(0.0, float(soft_ceiling_backoff_sec))
        self.last_resources = dict(self.resource_sampler() or {})
        self.pinned_workers = (
            max(1, min(int(pinned_workers), self.mutant_count))
            if pinned_workers is not None
            else None
        )
        self.adaptive = self.pinned_workers is None and self.mutant_count > 1
        if self.pinned_workers is not None:
            init_w = self.pinned_workers
        else:
            init_w, _ = _compute_resource_worker_bounds(
                self.mutant_count, self.last_resources, worktree_mb=self.worktree_mb
            )
        self.current_workers = max(1, min(init_w, self.mutant_count))
        self.peak_workers = self.current_workers
        self.min_workers = self.current_workers
        self.scale_up_events = 0
        self.scale_down_events = 0
        self.thrash_backoff_events = 0
        self.timeout_events = 0
        self.ai_recovery_events = 0
        self._aimd_recovering = False
        self.healthy_windows = 0
        self.thrash_cap: int | None = None
        self.thrash_cap_ttl = 0
        self.cooldown_windows = 0
        self.window_completed = 0
        self.window_core_sum = 0.0
        self.window_wall_start = time.monotonic() if now is None else float(now)
        self.prev_window_workers: int | None = None
        self.prev_window_tput: float | None = None
        self.prev_window_mean_core: float | None = None
        self.last_action = "init"
        self.last_live_sample_ts = self.window_wall_start
        self.last_adjust_ts: float | None = None
        self.last_live_adjust_ts: float | None = None
        self.sustained_pressure_ticks = 0
        self.healthy_live_ticks = 0
        self.live_sample_events = 0
        self._cpu_ema: float | None = None
        self.soft_ceiling: int | None = None
        self.soft_ceiling_until_ts: float = 0.0
        self._last_probe_above_ts: float | None = None
        self.last_external_busy_cores: float | None = None
        self.last_target_cpu_workers: int | None = None

    def _observe_cpu_ratio(self, res: dict, cpu_count: int) -> tuple[float, bool]:
        """对瞬时 cpu_util 施加短窗口 EMA 平滑，缺省回退至未经平滑的 load_ratio。"""
        raw_cpu, has_instant = _extract_cpu_pressure_ratio(res, cpu_count)
        if has_instant:
            self._cpu_ema = (
                raw_cpu
                if self._cpu_ema is None
                else (CPU_UTIL_EMA_ALPHA * raw_cpu + (1.0 - CPU_UTIL_EMA_ALPHA) * self._cpu_ema)
            )
            return self._cpu_ema, True
        return raw_cpu, False

    def _assess_live_pressure(
        self,
        cpu_ema: float,
        load_ratio: float,
        cpu_count: int,
        active_workers: int,
        mem_used_ratio: float | None,
        vm_pressure: int,
    ) -> dict:
        """扣减本进程并发自载估算外部争抢与真实饱和状态，避免在高吞吐空闲利用率处自伤降并发。"""
        host_busy_cores = cpu_ema * float(cpu_count)
        external_busy_cores = max(0.0, host_busy_cores - float(max(0, active_workers)))
        reserve_cores = max(1.0, float(cpu_count) * SYNTH_CORE_RESERVE_RATIO)
        target_cpu_workers = max(
            1, int(math.floor(float(cpu_count) - reserve_cores - external_busy_cores + 1e-9))
        )
        cpu_saturated = (
            cpu_ema >= SYNTH_CPU_SATURATION_RATIO
            and (load_ratio >= 1.0 or external_busy_cores >= 1.5)
        )
        mem_critical = (
            vm_pressure >= 4
            or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_MEM_CRITICAL_USED)
        )
        mem_pressured = (
            vm_pressure >= 3
            or (mem_used_ratio is not None and mem_used_ratio >= SYNTH_MEM_PRESSURE_RATIO)
        )
        mem_headroom_ok = (
            vm_pressure <= 2
            and (mem_used_ratio is None or mem_used_ratio <= SYNTH_MEM_SCALE_UP_MAX + 1e-9)
        )
        cpu_headroom_ok = (cpu_ema < SYNTH_CPU_SCALE_UP_MAX) and (not cpu_saturated)
        self.last_external_busy_cores = round(external_busy_cores, 2)
        self.last_target_cpu_workers = target_cpu_workers
        return {
            "host_busy_cores": host_busy_cores,
            "external_busy_cores": external_busy_cores,
            "reserve_cores": reserve_cores,
            "target_cpu_workers": target_cpu_workers,
            "cpu_saturated": cpu_saturated,
            "mem_critical": mem_critical,
            "mem_pressured": mem_pressured,
            "mem_headroom_ok": mem_headroom_ok,
            "cpu_headroom_ok": cpu_headroom_ok,
        }

    def _record_pressure_soft_ceiling(self, old_w: int, new_w: int, cur_now: float) -> None:
        if (
            self.soft_ceiling is not None
            and old_w >= self.soft_ceiling + 1
            and cur_now < (self.soft_ceiling_until_ts + self.soft_ceiling_backoff_sec)
        ):
            self.soft_ceiling_backoff_sec = min(
                MAX_SOFT_CEILING_BACKOFF_SEC,
                self.soft_ceiling_backoff_sec * 2.0,
            )
        elif self.soft_ceiling is None or new_w < self.soft_ceiling:
            self.soft_ceiling_backoff_sec = max(
                DEFAULT_SOFT_CEILING_BACKOFF_SEC,
                self.soft_ceiling_backoff_sec,
            )
        self.soft_ceiling = new_w
        self.soft_ceiling_until_ts = cur_now + self.soft_ceiling_backoff_sec
        self._last_probe_above_ts = None

    def _maybe_clear_soft_ceiling(self, cur_now: float) -> None:
        if (
            self.soft_ceiling is not None
            and self.current_workers > self.soft_ceiling
            and self._last_probe_above_ts is not None
            and (cur_now - self._last_probe_above_ts) >= self.soft_ceiling_backoff_sec
        ):
            self.soft_ceiling = None
            self.soft_ceiling_backoff_sec = DEFAULT_SOFT_CEILING_BACKOFF_SEC
            self._last_probe_above_ts = None

    def _apply_soft_ceiling_cap(self, cap: int, cur_now: float) -> int:
        if self.soft_ceiling is None:
            return cap
        if cur_now < self.soft_ceiling_until_ts:
            return min(cap, self.soft_ceiling)
        return min(cap, self.soft_ceiling + 1)

    def max_pool_workers(self) -> int:
        if self.pinned_workers is not None:
            return self.pinned_workers
        cpu_count = max(1, int(self.last_resources.get("cpu_count") or os.cpu_count() or 4))
        cpu_cap = _floor_pow2(max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9))))
        return _floor_pow2(max(1, min(self.mutant_count, cpu_cap)))

    def record_timeout(self, now: float | None = None) -> tuple[int, str | None]:
        """遇到资源超时时执行乘性减半 (MD)，并开启后续健康窗口加性递增 (AI) 恢复。"""
        if not self.adaptive:
            return self.current_workers, None
        cur_now = time.monotonic() if now is None else float(now)
        old_w = self.current_workers
        new_w = max(1, old_w // 2)
        self.timeout_events += 1
        self.healthy_windows = 0
        self._aimd_recovering = True
        self.cooldown_windows = 1
        self.current_workers = new_w
        self.min_workers = min(self.min_workers, new_w)
        if new_w < old_w:
            self.scale_down_events += 1
        self.last_action = "down"
        self.last_adjust_ts = cur_now
        self._last_probe_above_ts = None
        self.window_completed = 0
        self.window_core_sum = 0.0
        self.window_wall_start = cur_now
        return self.current_workers, "timeout_md"

    def record_completion(
        self,
        core_sec: float,
        remaining: int,
        now: float | None = None,
    ) -> tuple[int, str | None]:
        cur_now = time.monotonic() if now is None else float(now)
        self.window_completed += 1
        self.window_core_sum += max(0.0, float(core_sec))
        if not self.adaptive:
            return self.current_workers, None

        elapsed_win = cur_now - self.window_wall_start
        min_batch = 1 if (self.current_workers == 1 and self.last_action == "init") else max(2, self.current_workers)
        if self.window_completed < min_batch and not (self.window_completed >= 2 and elapsed_win >= 5.0):
            return self.current_workers, None

        res = dict(self.resource_sampler() or {})
        self.last_resources = res
        cpu_count = max(1, int(res.get("cpu_count") or os.cpu_count() or 4))
        effective_horizon = max(self.current_workers, remaining + self.current_workers, 2)
        _, live_ceiling = _compute_resource_worker_bounds(
            effective_horizon, res, worktree_mb=self.worktree_mb
        )
        eff_cpu, has_instant_cpu = self._observe_cpu_ratio(res, cpu_count)
        pressure_cpu_limit = RESOURCE_LIVE_PRESSURE_CPU_MIN if has_instant_cpu else RESOURCE_UTIL_LIMIT
        vm_pressure = int(res.get("vm_pressure_level") or 1)
        mem_used_ratio = _extract_mem_used_ratio(res)
        scale_up_settled = (
            self.last_adjust_ts is None
            or (cur_now - self.last_adjust_ts) >= self.scale_up_cooldown_sec
        )
        scale_down_settled = (
            self.last_adjust_ts is None
            or (cur_now - self.last_adjust_ts) >= self.scale_down_cooldown_sec
        )
        # 仅当 sample_live 刚调整过时暂缓 throughput_regression，保留本路径刚翻倍后吞吐暴跌的即时回退。
        live_adjust_cooling_down = (
            self.last_live_adjust_ts is not None
            and (cur_now - self.last_live_adjust_ts) < self.scale_down_cooldown_sec
        )

        win_wall = max(0.05, elapsed_win)
        cur_tput = float(self.window_completed) / win_wall
        cur_mean_core = self.window_core_sum / float(self.window_completed)

        old_w = self.current_workers
        new_w = old_w
        reason: str | None = None
        throttled_by_cooldown = False

        if has_instant_cpu:
            raw_lr = res.get("load_ratio")
            load_ratio = (
                max(0.0, float(raw_lr))
                if raw_lr is not None
                else max(0.0, float(res.get("load_1m") or 0.0)) / float(cpu_count)
            )
            pressure = self._assess_live_pressure(
                eff_cpu,
                load_ratio,
                cpu_count,
                old_w,
                mem_used_ratio,
                vm_pressure,
            )
            if pressure["mem_critical"]:
                self.sustained_pressure_ticks = 0
                self.healthy_live_ticks = 0
                new_w = 1
                self.cooldown_windows = 3
                self.healthy_windows = 0
                self._aimd_recovering = True
                self._last_probe_above_ts = None
                if new_w < old_w:
                    reason = "mem_critical"
            elif (
                self.last_action == "up"
                and self.prev_window_tput is not None
                and self.prev_window_tput > 0.0
                and self.prev_window_workers is not None
                and old_w > self.prev_window_workers
                and cur_tput < self.prev_window_tput * 0.85
                and (pressure["cpu_saturated"] or pressure["mem_pressured"])
                and (
                    pressure["cpu_saturated"]
                    or (
                        self.prev_window_mean_core is not None
                        and self.prev_window_mean_core > 0.0
                        and cur_mean_core > self.prev_window_mean_core * 1.35
                    )
                )
            ):
                if live_adjust_cooling_down:
                    throttled_by_cooldown = True
                else:
                    self.sustained_pressure_ticks = 0
                    self.healthy_live_ticks = 0
                    new_w = max(1, min(old_w - 1, live_ceiling))
                    self.thrash_cap = new_w
                    self.thrash_cap_ttl = 6
                    self.cooldown_windows = 2
                    self.healthy_windows = 0
                    self.thrash_backoff_events += 1
                    if new_w < old_w:
                        self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                    reason = "throughput_regression"
            elif pressure["cpu_saturated"] or pressure["mem_pressured"] or old_w > live_ceiling:
                self.healthy_live_ticks = 0
                if old_w > live_ceiling:
                    new_w = max(1, live_ceiling)
                    self._aimd_recovering = True
                    self.cooldown_windows = 2
                    self.healthy_windows = 0
                    self.sustained_pressure_ticks = 0
                    if new_w < old_w:
                        self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                        reason = "resource_pressure"
                elif scale_down_settled:
                    new_w = max(1, min(old_w - 1, live_ceiling))
                    self._aimd_recovering = True
                    self.cooldown_windows = 2
                    self.healthy_windows = 0
                    self.sustained_pressure_ticks = 0
                    if new_w < old_w:
                        self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                        reason = "resource_pressure"
                else:
                    throttled_by_cooldown = True
            else:
                self._maybe_clear_soft_ceiling(cur_now)
                self.sustained_pressure_ticks = 0
                if not pressure["cpu_headroom_ok"] or not pressure["mem_headroom_ok"]:
                    self.healthy_live_ticks = 0
                elif remaining > 0:
                    if self.cooldown_windows > 0:
                        self.cooldown_windows -= 1
                    elif scale_up_settled:
                        if self.thrash_cap_ttl > 0:
                            self.thrash_cap_ttl -= 1
                            if self.thrash_cap_ttl == 0:
                                self.thrash_cap = None
                        max_ai_cap = max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9)))
                        cap = min(
                            max_ai_cap,
                            self.mutant_count,
                            max(live_ceiling, 1),
                            self.max_pool_workers(),
                            pressure["target_cpu_workers"],
                        )
                        if self.thrash_cap is not None and self.thrash_cap_ttl > 0:
                            cap = min(cap, self.thrash_cap)
                        cap = self._apply_soft_ceiling_cap(cap, cur_now)
                        if old_w < cap:
                            if old_w == 1 and self.scale_up_events == 0:
                                new_w = min(cap, max(2, pressure["target_cpu_workers"] // 2))
                                reason = "headroom_available"
                            elif self._aimd_recovering:
                                self.healthy_windows += 1
                                new_w = min(cap, old_w + 1)
                                self.ai_recovery_events += 1
                                reason = "aimd_recovery"
                                if new_w >= cap:
                                    self._aimd_recovering = False
                            else:
                                new_w = min(cap, old_w + 1)
                                reason = "headroom_available"
                        elif old_w >= cap:
                            self._aimd_recovering = False
        elif vm_pressure >= 4 or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_MEM_CRITICAL_USED):
            new_w = 1
            self.cooldown_windows = 3
            self.healthy_windows = 0
            self._aimd_recovering = True
            self._last_probe_above_ts = None
            if new_w < old_w:
                reason = "mem_critical"
        elif (
            self.last_action == "up"
            and self.prev_window_tput is not None
            and self.prev_window_tput > 0.0
            and self.prev_window_workers is not None
            and old_w > self.prev_window_workers
            and cur_tput < self.prev_window_tput * 0.85
            and (
                eff_cpu > pressure_cpu_limit
                or vm_pressure >= 3
                or (mem_used_ratio is not None and mem_used_ratio > RESOURCE_UTIL_LIMIT * 0.90)
            )
            and (
                eff_cpu > pressure_cpu_limit
                or (
                    self.prev_window_mean_core is not None
                    and self.prev_window_mean_core > 0.0
                    and cur_mean_core > self.prev_window_mean_core * 1.35
                )
            )
        ):
            if live_adjust_cooling_down:
                throttled_by_cooldown = True
            else:
                new_w = max(1, min(_floor_pow2(self.prev_window_workers), live_ceiling))
                self.thrash_cap = new_w
                self.thrash_cap_ttl = 6
                self.cooldown_windows = 2
                self.healthy_windows = 0
                self.thrash_backoff_events += 1
                if new_w < old_w:
                    self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                reason = "throughput_regression"
        elif (
            eff_cpu > pressure_cpu_limit
            or (mem_used_ratio is not None and mem_used_ratio > RESOURCE_UTIL_LIMIT)
            or old_w > live_ceiling
        ):
            if eff_cpu > pressure_cpu_limit or (mem_used_ratio is not None and mem_used_ratio > RESOURCE_UTIL_LIMIT):
                if scale_down_settled:
                    new_w = max(1, min(_floor_pow2(max(1, old_w // 2)), live_ceiling))
                    self._aimd_recovering = True
                    self.cooldown_windows = 2
                    self.healthy_windows = 0
                    if new_w < old_w:
                        self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                        reason = "resource_pressure"
                elif old_w > live_ceiling:
                    new_w = max(1, live_ceiling)
                    self.cooldown_windows = 2
                    self.healthy_windows = 0
                    if new_w < old_w:
                        self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                        reason = "resource_pressure"
                else:
                    throttled_by_cooldown = True
            else:
                new_w = max(1, live_ceiling)
                self.cooldown_windows = 2
                self.healthy_windows = 0
                if new_w < old_w:
                    self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                    reason = "resource_pressure"
        else:
            self._maybe_clear_soft_ceiling(cur_now)
            if self.cooldown_windows > 0:
                self.cooldown_windows -= 1
            elif scale_up_settled:
                if self.thrash_cap_ttl > 0:
                    self.thrash_cap_ttl -= 1
                    if self.thrash_cap_ttl == 0:
                        self.thrash_cap = None
                if self._aimd_recovering and (
                    vm_pressure < 4
                    and eff_cpu <= RESOURCE_SCALE_UP_CPU_MAX + 1e-9
                    and (mem_used_ratio is None or mem_used_ratio <= RESOURCE_UTIL_LIMIT + 1e-9)
                    and remaining > old_w
                ):
                    self.healthy_windows += 1
                    max_ai_cap = max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9)))
                    cap = min(max_ai_cap, self.mutant_count, max(live_ceiling, 1))
                    if self.thrash_cap is not None and self.thrash_cap_ttl > 0:
                        cap = min(cap, self.thrash_cap)
                    cap = self._apply_soft_ceiling_cap(cap, cur_now)
                    if old_w < cap and (eff_cpu + (1.0 / float(cpu_count))) <= RESOURCE_UTIL_LIMIT + 1e-9:
                        new_w = min(cap, old_w + 1)
                        self.ai_recovery_events += 1
                        reason = "aimd_recovery"
                        if new_w >= cap:
                            self._aimd_recovering = False
                    elif old_w >= cap:
                        self._aimd_recovering = False
                elif (
                    vm_pressure < 4
                    and eff_cpu <= RESOURCE_SCALE_UP_CPU_MAX + 1e-9
                    and (
                        mem_used_ratio is None
                        or mem_used_ratio <= (RESOURCE_UTIL_LIMIT - RESOURCE_SCALE_UP_MEM_HEADROOM) + 1e-9
                    )
                    and remaining >= old_w * 2
                ):
                    cap = live_ceiling
                    if self.thrash_cap is not None and self.thrash_cap_ttl > 0:
                        cap = min(cap, self.thrash_cap)
                    cap = self._apply_soft_ceiling_cap(cap, cur_now)
                    next_w = old_w * 2
                    if old_w == 1 and self.scale_up_events == 0:
                        live_init_w, _ = _compute_resource_worker_bounds(
                            effective_horizon, res, worktree_mb=self.worktree_mb
                        )
                        if live_init_w > next_w and (eff_cpu + (float(live_init_w) / float(cpu_count))) <= RESOURCE_UTIL_LIMIT + 1e-9:
                            next_w = min(cap, live_init_w)
                    if (
                        next_w <= cap
                        and (eff_cpu + (float(old_w) / float(cpu_count))) <= RESOURCE_UTIL_LIMIT + 1e-9
                    ):
                        new_w = next_w
                        reason = "headroom_available"
                    elif (
                        self.soft_ceiling is not None
                        and cur_now >= self.soft_ceiling_until_ts
                        and old_w < cap
                        and (eff_cpu + (1.0 / float(cpu_count))) <= RESOURCE_UTIL_LIMIT + 1e-9
                    ):
                        new_w = min(cap, old_w + 1)
                        reason = "headroom_available"

        if new_w > old_w:
            self.scale_up_events += 1
            self.last_action = "up"
            self.last_adjust_ts = cur_now
            if self.soft_ceiling is not None and new_w > self.soft_ceiling:
                self._last_probe_above_ts = cur_now
        elif new_w < old_w:
            self.scale_down_events += 1
            self.last_action = "down"
            self.last_adjust_ts = cur_now
        elif not throttled_by_cooldown:
            self.last_action = "hold"

        self.current_workers = new_w
        self.peak_workers = max(self.peak_workers, new_w)
        self.min_workers = min(self.min_workers, new_w)
        if not throttled_by_cooldown:
            self.prev_window_workers = old_w
            self.prev_window_tput = cur_tput
            self.prev_window_mean_core = cur_mean_core
        self.window_completed = 0
        self.window_core_sum = 0.0
        self.window_wall_start = cur_now
        self.last_live_sample_ts = cur_now
        return self.current_workers, reason

    def sample_live(
        self,
        *,
        in_flight: int,
        remaining: int,
        now: float | None = None,
        min_interval_sec: float = 2.0,
    ) -> tuple[int, str | None]:
        """定时采样宿主机实时资源：在长任务未完成窗口内按自载感知饱和度与墙钟冷却温和压降或回填并发。"""
        if not self.adaptive:
            return self.current_workers, None
        cur_now = time.monotonic() if now is None else float(now)
        if (cur_now - self.last_live_sample_ts) < max(0.0, float(min_interval_sec)):
            return self.current_workers, None

        res = dict(self.resource_sampler() or {})
        self.last_resources = res
        self.last_live_sample_ts = cur_now
        cpu_count = max(1, int(res.get("cpu_count") or os.cpu_count() or 4))
        effective_horizon = max(self.current_workers, max(0, int(remaining)) + max(0, int(in_flight)), 2)
        _, live_ceiling = _compute_resource_worker_bounds(
            effective_horizon, res, worktree_mb=self.worktree_mb
        )
        eff_cpu, has_instant_cpu = self._observe_cpu_ratio(res, cpu_count)
        vm_pressure = int(res.get("vm_pressure_level") or 1)
        mem_used_ratio = _extract_mem_used_ratio(res)
        if has_instant_cpu:
            raw_lr = res.get("load_ratio")
            load_ratio = (
                max(0.0, float(raw_lr))
                if raw_lr is not None
                else max(0.0, float(res.get("load_1m") or 0.0)) / float(cpu_count)
            )
            pressure = self._assess_live_pressure(
                eff_cpu,
                load_ratio,
                cpu_count,
                int(in_flight),
                mem_used_ratio,
                vm_pressure,
            )
            cpu_saturated = pressure["cpu_saturated"]
            mem_critical = pressure["mem_critical"]
            mem_pressured = pressure["mem_pressured"]
            cpu_headroom_ok = pressure["cpu_headroom_ok"]
            mem_headroom_ok = pressure["mem_headroom_ok"]
            target_cpu_workers = pressure["target_cpu_workers"]
        else:
            self.last_external_busy_cores = None
            self.last_target_cpu_workers = None
            cpu_saturated = eff_cpu >= SYNTH_CPU_SATURATION_RATIO
            mem_critical = (
                vm_pressure >= 4
                or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_MEM_CRITICAL_USED)
            )
            mem_pressured = (
                vm_pressure >= 3
                or (mem_used_ratio is not None and mem_used_ratio >= SYNTH_MEM_PRESSURE_RATIO)
            )
            cpu_headroom_ok = eff_cpu < SYNTH_CPU_SCALE_UP_MAX
            mem_headroom_ok = (
                vm_pressure <= 2
                and (mem_used_ratio is None or mem_used_ratio <= SYNTH_MEM_SCALE_UP_MAX + 1e-9)
            )
            target_cpu_workers = max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9)))
        scale_up_settled = (
            self.last_adjust_ts is None
            or (cur_now - self.last_adjust_ts) >= self.scale_up_cooldown_sec
        )
        scale_down_settled = (
            self.last_adjust_ts is None
            or (cur_now - self.last_adjust_ts) >= self.scale_down_cooldown_sec
        )

        old_w = self.current_workers
        new_w = old_w
        reason: str | None = None

        if mem_critical:
            self.sustained_pressure_ticks = 0
            self.healthy_live_ticks = 0
            self.cooldown_windows = max(self.cooldown_windows, 2)
            self._aimd_recovering = True
            self._last_probe_above_ts = None
            new_w = 1
            if new_w < old_w:
                reason = "live_mem_critical"
        elif cpu_saturated or mem_pressured or old_w > live_ceiling:
            self.healthy_live_ticks = 0
            if old_w > live_ceiling:
                new_w = max(1, live_ceiling)
                self._aimd_recovering = True
                self.cooldown_windows = max(self.cooldown_windows, 1)
                self.sustained_pressure_ticks = 0
                if new_w < old_w:
                    self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                    reason = "live_sustained_pressure"
            else:
                self.sustained_pressure_ticks += 1
                if self.sustained_pressure_ticks >= 2 and scale_down_settled:
                    new_w = max(1, min(old_w - 1, live_ceiling))
                    self._aimd_recovering = True
                    self.cooldown_windows = max(self.cooldown_windows, 1)
                    self.sustained_pressure_ticks = 0
                    if new_w < old_w:
                        self._record_pressure_soft_ceiling(old_w, new_w, cur_now)
                        reason = "live_sustained_pressure"
        else:
            self._maybe_clear_soft_ceiling(cur_now)
            self.sustained_pressure_ticks = 0
            if not cpu_headroom_ok or not mem_headroom_ok:
                self.healthy_live_ticks = 0
            elif int(remaining) > 0:
                self.healthy_live_ticks += 1
                if self.cooldown_windows > 0:
                    self.cooldown_windows -= 1
                elif scale_up_settled:
                    if self.thrash_cap_ttl > 0:
                        self.thrash_cap_ttl -= 1
                        if self.thrash_cap_ttl == 0:
                            self.thrash_cap = None
                    max_ai_cap = max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9)))
                    cap = min(
                        max_ai_cap,
                        self.mutant_count,
                        max(live_ceiling, 1),
                        self.max_pool_workers(),
                        target_cpu_workers,
                    )
                    if self.thrash_cap is not None and self.thrash_cap_ttl > 0:
                        cap = min(cap, self.thrash_cap)
                    cap = self._apply_soft_ceiling_cap(cap, cur_now)
                    if (
                        old_w < cap
                        and int(in_flight) >= old_w
                        and self.healthy_live_ticks >= self.healthy_live_ticks_required
                    ):
                        new_w = min(cap, old_w + 1)
                        self.ai_recovery_events += 1
                        reason = "live_headroom_refill"
                        if new_w >= cap:
                            self._aimd_recovering = False
                    elif old_w >= cap:
                        self._aimd_recovering = False

        if reason is not None:
            self.live_sample_events += 1
        if new_w > old_w:
            self.healthy_live_ticks = 0
            self.scale_up_events += 1
            self.last_action = "up"
            self.last_adjust_ts = cur_now
            self.last_live_adjust_ts = cur_now
            if self.soft_ceiling is not None and new_w > self.soft_ceiling:
                self._last_probe_above_ts = cur_now
        elif new_w < old_w:
            self.scale_down_events += 1
            self.last_action = "down"
            self.last_adjust_ts = cur_now
            self.last_live_adjust_ts = cur_now

        self.current_workers = new_w
        self.peak_workers = max(self.peak_workers, new_w)
        self.min_workers = min(self.min_workers, new_w)
        return self.current_workers, reason


SYNTH_BASELINE_CACHE_SCHEMA = 1


def _synth_baseline_cache_path(eph_root: Path) -> Path:
    return Path(eph_root) / "cache" / "synth_baseline_cache.json"


def _compute_synth_baseline_fingerprint(
    *,
    base_commit: str,
    plan_sha: str,
    cand_sha: str,
    sym_script: Path | None,
    pbt_script: Path | None,
    prebuild_script: Path | None,
    verify_scripts: list[Path],
    baseline_pbt_count: int,
    proven_orders: dict[str, dict] | None = None,
    python_executable: str | None = None,
    python_version: tuple[int, ...] | None = None,
) -> str:
    """计算 Step 3a 未变异基线通过缓存的完整输入指纹。"""
    def _opt_sha(sp: Path | None) -> str:
        return _sha256_file(Path(sp)) if (sp is not None and Path(sp).is_file()) else ""

    v_hashes = {
        Path(vs).name: _sha256_file(Path(vs))
        for vs in sorted(verify_scripts, key=lambda p: Path(p).name)
        if Path(vs).is_file()
    }
    proven_vdigests = {
        str(wid): str((rec or {}).get("verify_sha256") or "")
        for wid, rec in sorted((proven_orders or {}).items())
    }
    nice_prefix = _resolve_synth_nice_prefix()
    try:
        cur_nice = os.getpriority(os.PRIO_PROCESS, 0) if os.name == "posix" else 0
    except (AttributeError, OSError):
        cur_nice = 0
    nice_delta = int(nice_prefix[2]) if len(nice_prefix) == 3 else 0
    effective_synth_nice = cur_nice + nice_delta
    payload = {
        "schema_version": SYNTH_BASELINE_CACHE_SCHEMA,
        "base_commit": str(base_commit or ""),
        "plan_sha": str(plan_sha or ""),
        "cand_sha": str(cand_sha or ""),
        "sym_sha": _opt_sha(sym_script),
        "pbt_sha": _opt_sha(pbt_script),
        "prebuild_sha": _opt_sha(prebuild_script),
        "verify_script_hashes": v_hashes,
        "baseline_pbt_count": int(baseline_pbt_count),
        "python_executable": str(sys.executable if python_executable is None else python_executable),
        "python_version": list((sys.version_info[:3] if python_version is None else python_version)),
        "proven_verify_digests": proven_vdigests,
        "effective_synth_nice": int(effective_synth_nice),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _synth_checkpoint_path(eph_root: Path) -> Path:
    return Path(eph_root) / "cache" / "synth_checkpoint.json"


def _compute_harness_script_hashes(
    verify_scripts: list[Path],
    sym_script: Path | None,
    pbt_script: Path | None,
    mutator_script: Path | None,
    prebuild_script: Path | None = None,
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for role, sp in (
        ("symptom_witness", sym_script),
        ("blind_pbt", pbt_script),
        ("diff_mutator", mutator_script),
        ("mutant_prebuild", prebuild_script),
    ):
        if sp is not None and Path(sp).is_file():
            sha = _sha256_file(Path(sp))
            hashes[f"__role__:{role}"] = sha
            if role != "diff_mutator":
                hashes[Path(sp).name] = sha
    for vs in sorted(verify_scripts, key=lambda p: p.name):
        if Path(vs).is_file():
            hashes[Path(vs).name] = _sha256_file(Path(vs))
    return hashes


def _compute_harness_fingerprint(
    verify_scripts: list[Path],
    sym_script: Path | None,
    pbt_script: Path | None,
    mutator_script: Path | None,
    prebuild_script: Path | None = None,
) -> str:
    entries: list[tuple[str, str]] = []
    for label, sp in (
        ("symptom_witness", sym_script),
        ("blind_pbt", pbt_script),
        ("diff_mutator", mutator_script),
        ("mutant_prebuild", prebuild_script),
    ):
        if sp is not None and Path(sp).is_file():
            entries.append((label, _sha256_file(Path(sp))))
    for vs in sorted(verify_scripts, key=lambda p: p.name):
        if Path(vs).is_file():
            entries.append((f"verify:{vs.name}", _sha256_file(Path(vs))))
    raw = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_fallback_pkg_fingerprint(
    allow_fallback_pkg: bool,
    fallback_pkg_by_file: dict[str, tuple[str, list[str], str]] | None = None,
) -> str:
    """绑定包测试开关与预检通过的实际可用兜底命令映射，供 exact/partial 断点键隔离。"""
    entries = {
        _norm_rel(rel_f): [str(fb_tag), [str(a) for a in fb_argv], str(fb_cwd_rel)]
        for rel_f, (fb_tag, fb_argv, fb_cwd_rel) in (fallback_pkg_by_file or {}).items()
    }
    payload = {
        "allow_fallback_pkg": bool(allow_fallback_pkg),
        "commands": entries,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_verify_env_fingerprint(
    go_env: dict[str, str] | None = None,
    go_version: str = "",
) -> str:
    """绑定验证调度器版本与 Go 工具链/构建环境，供 exact/partial 断点键隔离。"""
    payload = {
        "scheduler_version": SYNTH_VERIFY_SCHEDULER_VERSION,
        "go_env": {str(k): str(v) for k, v in sorted((go_env or {}).items())},
        "go_version": str(go_version or ""),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_verify_deps_fingerprint(
    verify_script_deps_meta: dict[str, dict] | None = None,
    verify_env_fp: str = "",
) -> str:
    """绑定验证调度环境指纹与各脚本可证明闭包/判定元数据，防止脚本依赖变化时误命中 exact 断点。"""
    payload = {
        "verify_env_fp": verify_env_fp,
        "scripts": dict(sorted((verify_script_deps_meta or {}).items())),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_synth_base_ctx_key(
    cand_sha: str,
    base_commit: str,
    plan_sha: str,
    baseline_pbt_count: int,
    policy_fp: str = "",
    script_hashes: dict[str, str] | None = None,
    fallback_pkg_fp: str = "",
    verify_env_fp: str = "",
) -> str:
    """绑定候选树、策略、兜底包测试配置及可用命令、验证调度环境与全局锚点（symptom_witness/blind_pbt/mutant_prebuild），允许单工单验证脚本与 diff_mutator 变更时细粒度无损复用断点。"""
    sh = script_hashes or {}
    payload = {
        "schema_version": SYNTH_CHECKPOINT_SCHEMA_VERSION,
        "taxonomy_version": SYNTH_VERDICT_TAXONOMY_VERSION,
        "cand_sha": cand_sha,
        "base_commit": base_commit,
        "plan_sha": plan_sha,
        "baseline_pbt_count": int(baseline_pbt_count),
        "policy_fp": policy_fp,
        "fallback_pkg_fp": fallback_pkg_fp,
        "verify_env_fp": verify_env_fp,
        "sym_sha": sh.get("__role__:symptom_witness", ""),
        "pbt_sha": sh.get("__role__:blind_pbt", ""),
        "prebuild_sha": sh.get("__role__:mutant_prebuild", ""),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_synth_ctx_key(
    cand_sha: str,
    base_commit: str,
    plan_sha: str,
    harness_fp: str,
    baseline_pbt_count: int,
    policy_fp: str = "",
    fallback_pkg_fp: str = "",
    verify_deps_fp: str = "",
) -> str:
    payload = {
        "schema_version": SYNTH_CHECKPOINT_SCHEMA_VERSION,
        "taxonomy_version": SYNTH_VERDICT_TAXONOMY_VERSION,
        "cand_sha": cand_sha,
        "base_commit": base_commit,
        "plan_sha": plan_sha,
        "harness_fp": harness_fp,
        "baseline_pbt_count": int(baseline_pbt_count),
        "policy_fp": policy_fp,
        "fallback_pkg_fp": fallback_pkg_fp,
        "verify_deps_fp": verify_deps_fp,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _mutant_content_key(mut_file: str, patch_text: str) -> str:
    return hashlib.sha256(f"{mut_file}\0{patch_text}".encode("utf-8")).hexdigest()


def _compute_percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(1.0, pct / 100.0)) * float(len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - float(lo)
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _select_stratified_pilot_indices(
    pending_indices: list[int],
    sorted_mutants: list[dict],
    limit: int,
) -> list[int]:
    """按文件分层均衡抽取试跑变异体索引（确定性，避免单文件耗时偏置）。"""
    if limit <= 0 or len(pending_indices) <= limit:
        return list(pending_indices)
    by_file: dict[str, list[int]] = {}
    for idx in pending_indices:
        mfile = str(sorted_mutants[idx].get("file") or "")
        by_file.setdefault(mfile, []).append(idx)
    files = sorted(by_file.keys())
    selected: list[int] = []
    if len(files) >= limit:
        step = float(len(files)) / float(limit)
        picked_files: set[int] = set()
        for i in range(limit):
            fi = min(len(files) - 1, int(math.floor(i * step)))
            while fi in picked_files and fi + 1 < len(files):
                fi += 1
            picked_files.add(fi)
            selected.append(by_file[files[fi]][0])
        return selected
    cursors = {f: 0 for f in files}
    while len(selected) < limit:
        progressed = False
        for f in files:
            pos = cursors[f]
            if pos < len(by_file[f]):
                selected.append(by_file[f][pos])
                cursors[f] = pos + 1
                progressed = True
                if len(selected) >= limit:
                    break
        if not progressed:
            break
    return selected


def _build_synth_telemetry(
    ckpt_results: dict[str, dict],
    total_mutants: int,
    observed_workers: int,
    peak_workers: int,
    min_workers: int,
    last_run_wall_sec: float,
    last_run_evaluated: int,
    scale_up_events: int,
    scale_down_events: int,
    thrash_backoff_events: int,
    last_resources: dict,
    prev_telemetry: dict | None = None,
) -> dict:
    core_secs = sorted(
        max(0.0, float(entry.get("core_sec", 0.0)))
        for entry in ckpt_results.values()
        if isinstance(entry, dict)
    )
    evaluated_count = len(ckpt_results)
    killed_count = sum(1 for entry in ckpt_results.values() if isinstance(entry, dict) and entry.get("verdict") == "KILLED")
    survived_count = sum(1 for entry in ckpt_results.values() if isinstance(entry, dict) and entry.get("verdict") == "SURVIVED")
    invalid_count = max(0, evaluated_count - killed_count - survived_count)
    mean_core = (sum(core_secs) / float(len(core_secs))) if core_secs else 0.0
    p50_core = _compute_percentile(core_secs, 50.0)
    p90_core = _compute_percentile(core_secs, 90.0)

    prev = prev_telemetry if isinstance(prev_telemetry, dict) else {}
    cum_wall = float(prev.get("cumulative_wall_sec", 0.0) or 0.0) + max(0.0, float(last_run_wall_sec))
    cum_eval = int(prev.get("cumulative_evaluated", 0) or 0) + max(0, int(last_run_evaluated))
    if last_run_evaluated > 0 and last_run_wall_sec > 0.0:
        recent_wall_per_mut = float(last_run_wall_sec) / float(last_run_evaluated)
        cum_wall_per_mut = (cum_wall / float(cum_eval)) if cum_eval > 0 else recent_wall_per_mut
        wall_per_mut = max(recent_wall_per_mut, cum_wall_per_mut) if cum_eval < 20 else cum_wall_per_mut
    elif prev.get("wall_sec_per_mutant"):
        wall_per_mut = float(prev["wall_sec_per_mutant"])
    else:
        wall_per_mut = mean_core / float(max(1, observed_workers))

    return {
        "evaluated_count": evaluated_count,
        "total_mutants": int(total_mutants),
        "killed_count": killed_count,
        "survived_count": survived_count,
        "invalid_count": invalid_count,
        "mean_core_sec": round(mean_core, 3),
        "p50_core_sec": round(p50_core, 3),
        "p90_core_sec": round(p90_core, 3),
        "wall_sec_per_mutant": round(wall_per_mut, 3),
        "observed_workers": max(1, int(observed_workers)),
        "peak_workers": max(1, int(peak_workers)),
        "min_workers": max(1, int(min_workers)),
        "last_run_wall_sec": round(max(0.0, float(last_run_wall_sec)), 3),
        "last_run_evaluated": max(0, int(last_run_evaluated)),
        "cumulative_wall_sec": round(cum_wall, 3),
        "cumulative_evaluated": cum_eval,
        "scale_up_events": int(scale_up_events),
        "scale_down_events": int(scale_down_events),
        "thrash_backoff_events": int(thrash_backoff_events),
        "last_resources": dict(last_resources or {}),
    }


def _estimate_remaining_synth_sec(
    remaining_mutants: int,
    telemetry: dict,
    base_suite_elapsed_sec: float = 0.0,
) -> float:
    """基于实测单变异体耗时估算剩余墙钟秒数（不做人为封顶）。"""
    rem = max(0, int(remaining_mutants))
    overhead = 30.0 + max(0.0, float(base_suite_elapsed_sec or 0.0))
    if rem == 0:
        return overhead
    wall_rate = float(telemetry.get("wall_sec_per_mutant") or 0.0)
    mean_core = float(telemetry.get("mean_core_sec") or 0.0)
    p90_core = float(telemetry.get("p90_core_sec") or mean_core)
    obs_w = max(1, int(telemetry.get("observed_workers") or 1))
    eval_n = int(telemetry.get("evaluated_count") or 0)
    if eval_n < 10:
        core_based = (0.7 * mean_core + 0.3 * p90_core) / float(obs_w)
    else:
        core_based = mean_core / float(obs_w)
    eff_wall_per_mut = max(wall_rate, core_based, 0.05)
    return overhead + float(rem) * eff_wall_per_mut


def _synth_resume_advice(estimate: float, telemetry: dict, base_sec: float, timings: dict) -> tuple[str, int, list[str]]:
    budget = 1800 if estimate > 3600 else 0
    tail = float(telemetry.get("p90_core_sec") or 0)
    watchdog = _recommended_watchdog_timeout_ms(30 + base_sec + budget + tail if budget else estimate)
    samples = int(telemetry.get("evaluated_count") or 0)
    lines = [f"SYNTH_COST: samples={samples} remaining_hours={estimate / 3600:.2f} "
             f"estimate={'preliminary' if samples < 30 else 'measured_rate'}"]
    slow = sorted(((float(t), name) for name, t in timings.items() if name.startswith("wo_")), reverse=True)
    if slow:
        lines.append(f"VERIFY_BASELINE: scripts={len(slow)} serial_sec={sum(t for t, _ in slow):.2f} slowest=" +
                     ", ".join(f"{name}:{t:.2f}s" for t, name in slow[:4]))
    if budget:
        lines.append(f"SYNTH_SLICE: dispatch_budget_sec={budget} prechecks and in-flight completion are additional")
    return (f" --time-budget {budget}" if budget else ""), watchdog, lines


def _recommended_watchdog_timeout_ms(
    est_sec: float,
    safety_factor: float = 1.8,
    floor_sec: float = 300.0,
) -> int:
    """将估算耗时转换为调用方 watchdog 毫秒建议值（不设硬上限封顶）。"""
    rec_sec = max(float(floor_sec), max(0.0, float(est_sec)) * float(safety_factor))
    return int(math.ceil(rec_sec) * 1000)


def _save_synth_checkpoint(ckpt_path: Path, payload: dict) -> None:
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = ckpt_path.with_name(f"{ckpt_path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, ckpt_path)


def _load_synth_checkpoint(ckpt_path: Path, expected_ctx_key: str) -> dict | None:
    if not ckpt_path.is_file():
        return None
    try:
        data = json.loads(ckpt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("schema_version") != SYNTH_CHECKPOINT_SCHEMA_VERSION:
        return None
    if "taxonomy_version" in data and data.get("taxonomy_version") != SYNTH_VERDICT_TAXONOMY_VERSION:
        return None
    if data.get("ctx_key") != expected_ctx_key:
        return None
    results = data.get("results")
    if not isinstance(results, dict):
        return None
    for entry in results.values():
        if not isinstance(entry, dict) or entry.get("verdict") not in _VALID_MUTANT_VERDICTS:
            return None
    return data


def _load_synth_checkpoint_granular(
    ckpt_path: Path,
    expected_ctx_key: str,
    expected_base_ctx_key: str,
    expected_verify_env_fp: str,
    expected_verify_deps_fp: str,
) -> tuple[dict | None, str]:
    """加载 synth 断点：全匹配返 ('exact')；仅局部 wo_*_verify 或 diff_mutator 变动时返 ('partial') 供按脚本无损复用。"""
    if not ckpt_path.is_file():
        return None, "miss"
    try:
        data = json.loads(ckpt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "miss"
    if not isinstance(data, dict):
        return None, "miss"
    if data.get("schema_version") != SYNTH_CHECKPOINT_SCHEMA_VERSION:
        return None, "miss"
    if "taxonomy_version" in data and data.get("taxonomy_version") != SYNTH_VERDICT_TAXONOMY_VERSION:
        return None, "miss"
    results = data.get("results")
    if not isinstance(results, dict):
        return None, "miss"
    for entry in results.values():
        if not isinstance(entry, dict) or entry.get("verdict") not in _VALID_MUTANT_VERDICTS:
            return None, "miss"
    if not isinstance(data.get("verify_script_deps"), dict):
        return None, "miss"
    if (
        not isinstance(data.get("verify_env_fp"), str)
        or not data.get("verify_env_fp")
        or data.get("verify_env_fp") != expected_verify_env_fp
    ):
        return None, "miss"
    if data.get("ctx_key") == expected_ctx_key:
        if (
            isinstance(data.get("verify_deps_fp"), str)
            and data.get("verify_deps_fp")
            and data.get("verify_deps_fp") == expected_verify_deps_fp
        ):
            return data, "exact"
        return None, "miss"
    if (
        expected_base_ctx_key
        and data.get("base_ctx_key") == expected_base_ctx_key
        and isinstance(data.get("script_hashes"), dict)
    ):
        return data, "partial"
    return None, "miss"


def _format_anomaly_triage(
    ckpt_results: dict[str, dict],
    focus_keys: list[str] | None = None,
) -> tuple[dict[str, int], list[str]]:
    """按判定分桶统计并按 (verdict, killer, file) 聚簇异常样本，输出定向防返工排障处方。"""
    counts: dict[str, int] = {
        "KILLED": 0,
        "SURVIVED": 0,
        "TIMEOUT": 0,
        "EMPTY_OUTPUT": 0,
        "COMPILE_ERROR": 0,
        "UNRELATED_ERROR": 0,
        "APPLY_FAILED": 0,
    }
    clusters: dict[tuple[str, str, str], list[dict]] = {}
    keys = focus_keys if focus_keys is not None else list(ckpt_results.keys())
    for mk in keys:
        entry = ckpt_results.get(mk)
        if not isinstance(entry, dict):
            continue
        v = str(entry.get("verdict") or "UNRELATED_ERROR")
        counts[v] = counts.get(v, 0) + 1
        if v not in _SCORABLE_MUTANT_VERDICTS:
            killer = str(entry.get("killer") or "-")
            mfile = str(entry.get("file") or "-")
            clusters.setdefault((v, killer, mfile), []).append(entry)

    triage_lines: list[str] = []
    if clusters:
        ordered = sorted(clusters.items(), key=lambda kv: (-len(kv[1]), kv[0][0], kv[0][1], kv[0][2]))
        for (v, killer, mfile), items in ordered[:8]:
            sample_ids = ",".join(str(it.get("id") or "?") for it in items[:4])
            sample_reason = str(items[0].get("reason") or "").replace("\n", " ")[:180]
            tag = "TIMEOUT_TRIAGE" if v == "TIMEOUT" else "ANOMALY_TRIAGE"
            triage_lines.append(
                f"{tag}: verdict={v} count={len(items)} killer={killer} file={mfile} samples=[{sample_ids}] detail={sample_reason}"
            )
    if counts.get("EMPTY_OUTPUT", 0) > 0:
        triage_lines.append(
            "HYGIENE_PRESCRIPTION[EMPTY_OUTPUT]: 探针脚本在非零退出时无任何 stdout/stderr（常见于 bash `set -e` 下未保护的 `out=\"$(test_cmd)\"` 吞输出）；"
            "请改为 `rc=0; out=\"$(<cmd> 2>&1)\" || rc=$?; printf '%s\\n' \"$out\"; exit \"$rc\"`，修复后单脚本变更将无损复用其余未变脚本的 KILLED 断点。"
        )
    if counts.get("TIMEOUT", 0) > 0:
        triage_lines.append(
            "HYGIENE_PRESCRIPTION[TIMEOUT]: 变异导致后台任务 panic/挂起后测试无限阻塞直至外层超时；"
            "请为对应文件/探针中的异步等待、HTTP 客户端与子进程调用添加 <=5-10s 内部硬超时并监听后台任务退出（避免假 TIMEOUT 拖慢合成）。"
        )
    if counts.get("COMPILE_ERROR", 0) > 0:
        triage_lines.append(
            "HYGIENE_PRESCRIPTION[COMPILE_ERROR]: diff_mutator 生成了非法语法补丁（常见于括号深度或条件头识别缺陷）；"
            "请先执行 `osmp check-harness <change-dir>`（零熔断预检）定位全部语法非法变异体并修正算子。"
        )
    return counts, triage_lines


def estimate_substantive_hunk_count(repo: Path, base_commit: str, rel_cdir: str = "") -> int:
    """统计候选树相对基线的实质代码 Diff Hunk 数量，供未试跑前估算变异规模。"""
    if not base_commit:
        return 0
    try:
        diff_hunks, _ = _parse_unified0_diff(Path(repo), base_commit, rel_cdir=rel_cdir)
    except Exception:
        return 0
    count = 0
    for rel_file, hunks in diff_hunks.items():
        if not _is_code_file(rel_file) or _is_test_file(rel_file):
            continue
        count += sum(1 for h in hunks if h.get("substantive") and h.get("mutatable", True))
    return count


def load_synth_checkpoint_summary(change_dir, repo_root=None) -> dict | None:
    """读取并校验与当前候选树及全部探针脚本一致的 synth 断点与实测校准摘要。"""
    import logical_view  # lazy import to avoid circular dependency

    cdir = Path(change_dir).resolve()
    try:
        repo = _infer_repo_root(cdir, repo_root)
        rel_cdir = _rel_change(cdir, repo)
        plan = plan_ir.load_plan(str(cdir))
        lock_info = logical_view.lock_status_of(cdir, plan=plan)
        lock_file = cdir / ".osmp" / "plan.lock.json"
        if lock_info["status"] != "SIGNED" or not lock_file.is_file():
            return None
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
        base_commit = str(lock.get("base_commit") or "").strip()
        plan_sha = lock_info["current_sha256"]
        eph_root = ephemeral_root_of(repo, plan["change"])
        ckpt_path = _synth_checkpoint_path(eph_root)
        if not ckpt_path.is_file():
            return None
        data = json.loads(ckpt_path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("schema_version") != SYNTH_CHECKPOINT_SCHEMA_VERSION
            or ("taxonomy_version" in data and data.get("taxonomy_version") != SYNTH_VERDICT_TAXONOMY_VERSION)
        ):
            return None
        cand_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
        eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
        policy_fp = _compute_policy_fingerprint(_resolve_effective_policy(plan, eff_cs, repo))
        if (
            data.get("cand_sha") != cand_sha
            or data.get("plan_sha") != plan_sha
            or data.get("base_commit") != base_commit
            or data.get("policy_fp") != policy_fp
        ):
            return None
        harness_dir = eph_root / "harness"
        proven_orders = proven_orders_v3(cdir)
        verify_entries = _collect_proven_verify_entries(harness_dir, proven_orders)
        verify_scripts = [e["script"] for e in verify_entries]
        sym_sp = _find_harness_script(harness_dir, "symptom_witness")
        pbt_sp = _find_harness_script(harness_dir, "blind_pbt")
        mut_sp = _find_harness_script(harness_dir, "diff_mutator")
        pb_sp = _find_harness_script(harness_dir, "mutant_prebuild")
        harness_fp = _compute_harness_fingerprint(
            verify_scripts, sym_sp, pbt_sp, mut_sp, prebuild_script=pb_sp,
        )
        cur_script_hashes = _compute_harness_script_hashes(
            verify_scripts, sym_sp, pbt_sp, mut_sp, prebuild_script=pb_sp,
        )
        results = data.get("results")
        telemetry = data.get("telemetry")
        if not isinstance(results, dict) or not isinstance(telemetry, dict):
            return None
        if any(not isinstance(v, dict) or v.get("verdict") not in _VALID_MUTANT_VERDICTS for v in results.values()):
            return None
        old_sdeps = data.get("verify_script_deps")
        if not isinstance(old_sdeps, dict):
            return None
        has_go_script = any(isinstance(v, dict) and v.get("kind") == "go_test" for v in old_sdeps.values())
        cur_go_ver = _get_go_toolchain_version(eph_root) if has_go_script else ""
        cur_verify_env_fp = _compute_verify_env_fingerprint(
            _collect_effective_go_env(eph_root), go_version=cur_go_ver
        )
        if data.get("verify_env_fp") != cur_verify_env_fp:
            return None
        if data.get("harness_fp") == harness_fp:
            if not (isinstance(data.get("verify_deps_fp"), str) and data.get("verify_deps_fp")):
                return None
            usable_results = results
        else:
            old_sh = data.get("script_hashes")
            if not isinstance(old_sh, dict):
                return None
            # 全局锚点（symptom_witness / blind_pbt / mutant_prebuild）任一变动则整份断点失效
            for role_key in ("__role__:symptom_witness", "__role__:blind_pbt", "__role__:mutant_prebuild"):
                if old_sh.get(role_key, "") != cur_script_hashes.get(role_key, ""):
                    return None
            global_names = {
                Path(sp).name for sp in (sym_sp, pbt_sp, pb_sp) if sp is not None and Path(sp).is_file()
            }
            old_v = {k: v for k, v in old_sh.items() if not k.startswith("__role__:") and k not in global_names}
            cur_v = {vs.name: cur_script_hashes[vs.name] for vs in verify_scripts if vs.name in cur_script_hashes}
            dirty_v = {k for k, v in old_v.items() if cur_v.get(k) != v} | {k for k in cur_v if k not in old_v}
            usable_results = {
                mk: entry
                for mk, entry in results.items()
                if entry.get("verdict") == "KILLED"
                and str(entry.get("killer") or "") in cur_script_hashes
                and str(entry.get("killer") or "") not in dirty_v
            }
            if not usable_results:
                return None
        total = max(len(results), int(data.get("total_mutants") or 0))
        completed = len(usable_results)
        killed = sum(1 for v in usable_results.values() if isinstance(v, dict) and v.get("verdict") == "KILLED")
        survived = sum(1 for v in usable_results.values() if isinstance(v, dict) and v.get("verdict") == "SURVIVED")
        return {
            "total_mutants": total,
            "completed": completed,
            "remaining": max(0, total - completed),
            "killed": killed,
            "survived": survived,
            "invalid": max(0, completed - killed - survived),
            "base_suite_elapsed_sec": float(data.get("base_suite_elapsed_sec") or 0.0),
            "telemetry": telemetry,
            "script_baseline_sec": data.get("script_baseline_sec") or {},
            "fallback_bound": bool(data.get("fallback_pkg_fp")),
            "updated_at": str(data.get("updated_at") or ""),
        }
    except Exception:
        return None


def _cleanup_stale_worker_worktrees(repo: Path, eph_root: Path, cache_dir: Path) -> None:
    """清理上次异常强杀可能遗留的 tree-scratch-<id> 工作树与 pbt-worker-* 目录。"""
    if eph_root.is_dir():
        for wt_dir in sorted(eph_root.glob("tree-scratch-*")):
            if not re.match(r"^tree-scratch-\d+$", wt_dir.name):
                continue
            try:
                _remove_worktree(repo, wt_dir)
            except Exception:
                pass
            if wt_dir.exists():
                shutil.rmtree(wt_dir, ignore_errors=True)
    if cache_dir.is_dir():
        for pbt_dir in sorted(cache_dir.glob("pbt-worker-*")):
            if pbt_dir.exists():
                shutil.rmtree(pbt_dir, ignore_errors=True)


def _run_blind_pbt(
    pbt_script: Path,
    tree_base: Path,
    cand_tree: Path,
    eph_root: Path,
    harness_dir: Path,
    timeout: int = 120,
    pbt_out_dir: Path | None = None,
    extra_env: dict | None = None,
    low_priority: bool = False,
) -> tuple[dict | None, int, str]:
    target_dir = Path(pbt_out_dir) if pbt_out_dir is not None else harness_dir
    if pbt_out_dir is not None:
        target_dir.mkdir(parents=True, exist_ok=True)
    pbt_out = target_dir / "pbt_findings.json"
    run_cwd = target_dir if pbt_out_dir is not None else eph_root
    if pbt_out.is_file():
        pbt_out.unlink()
    rc, out, err = run_harness_script(
        pbt_script,
        ["--base", str(tree_base), "--cand", str(cand_tree)],
        cwd=run_cwd,
        eph_root=eph_root,
        timeout=timeout,
        extra_env=extra_env,
        low_priority=low_priority,
    )
    if not ((out or "") + (err or "")).strip() and not pbt_out.is_file():
        return None, rc, f"EMPTY_OUTPUT: blind_pbt 无任何输出 (exit={rc})"
    raw, parse_err = _parse_json_output(out, fallback_file=pbt_out)
    if not isinstance(raw, dict):
        return None, rc, f"blind_pbt 输出非法 JSON (exit={rc}): {parse_err}; stderr={(err or '')[:260]}"
    cases = raw.get("executed_cases")
    if not isinstance(cases, int) or isinstance(cases, bool) or cases <= 0:
        return None, rc, f"blind_pbt executed_cases 必须为正整数（实际={cases}）"
    findings = raw.get("findings", [])
    if not isinstance(findings, list):
        return None, rc, "blind_pbt findings 必须为数组"
    parsed_res: dict = {"executed_cases": cases, "findings": findings}
    for skey in ("scenarios", "scenario_records", "executed_scenarios"):
        if skey in raw:
            parsed_res["scenarios"] = raw[skey]
            break
    return parsed_res, rc, ""


_COMPILE_ERR_RE = re.compile(
    r"(?:SyntaxError:|IndentationError:|TabError:|COMPILE_ERROR\b|CompileError\b"
    r"|error\[E\d+\]:|could not compile\b|COMPILATION ERROR\b|syntax error:|error TS\d+:)"
)
_UNRELATED_ERR_RE = re.compile(
    r"(?:ModuleNotFoundError:|ImportError:|FileNotFoundError:|PermissionError:|MemoryError\b"
    r"|UNRELATED_ERROR\b|HARNESS_ERROR\b|FAKE_OR_INVALID_SCRIPT:|UNEXECUTABLE_SCRIPT:|EXEC_ERROR\b)"
)
_ASSERT_TOKEN_DIRECTIVE_RE = re.compile(r"^\s*#\s*OSMP_ASSERT_TOKEN:\s*(.+?)\s*$", re.MULTILINE)


def _check_mutated_file_syntax(target_fp: Path, rel_file: str) -> tuple[bool, str]:
    if not target_fp.is_file():
        return True, ""
    ext = Path(rel_file).suffix.lower()
    if ext == ".py":
        try:
            src = target_fp.read_text(encoding="utf-8", errors="replace")
            compile(src, rel_file, "exec")
        except (SyntaxError, ValueError) as exc:
            return False, f"COMPILE_ERROR in {rel_file}: {type(exc).__name__}: {exc}"
    elif ext == ".json":
        try:
            json.loads(target_fp.read_text(encoding="utf-8"))
        except ValueError as exc:
            return False, f"COMPILE_ERROR in {rel_file}: {exc}"
    elif ext in (".sh", ".bash"):
        chk = subprocess.run(["bash", "-n", str(target_fp)], capture_output=True, text=True)
        if chk.returncode != 0:
            return False, f"COMPILE_ERROR in {rel_file}: {(chk.stderr or chk.stdout).strip()[:200]}"
    return True, ""


def _extract_script_assert_token(script_path: Path) -> str:
    try:
        raw = script_path.read_bytes()[:4096]
    except OSError:
        return ""
    if b"\x00" in raw:
        return ""
    m = _ASSERT_TOKEN_DIRECTIVE_RE.search(raw.decode("utf-8", errors="replace"))
    return m.group(1).strip() if m else ""


_CHAIN_CAUSE_MARKERS = (
    "The above exception was the direct cause of the following exception:",
    "During handling of the above exception, another exception occurred:",
)
_TB_FILE_RE = re.compile(r'^\s*File\s+"([^"]+)"')


def _is_production_exception_not_unrelated(combined: str, mut_file: str = "") -> bool:
    """区分被测生产代码抛出的领域/异常链错误与真实环境故障，避免误判 UNRELATED_ERROR。"""
    lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
    if not lines:
        return False
    final_line = lines[-1]
    if any(m in combined for m in _CHAIN_CAUSE_MARKERS):
        if not _UNRELATED_ERR_RE.search(final_line):
            return True
    if mut_file and re.search(r"\b(?:FileNotFoundError|PermissionError):", final_line):
        norm_mut = _norm_rel(mut_file)
        tb_files = [_norm_rel(m.group(1)) for ln in combined.splitlines() if (m := _TB_FILE_RE.match(ln))]
        if tb_files and any(f.endswith("/" + norm_mut) or f == norm_mut for f in tb_files[-3:]):
            return True
    return False


def _build_verifier_assertion_corpus(
    repo: Path,
    verify_scripts: list[Path],
    sym_script: Path | None = None,
    pbt_script: Path | None = None,
) -> str:
    """拼接验证器脚本与仓内测试源码语料，用于识别并净化未绑定的描述性 expected_assertion。"""
    parts: list[str] = []
    seen_paths: set[Path] = set()

    def _add_file(fp: Path) -> None:
        try:
            rp = fp.resolve()
        except OSError:
            return
        if rp in seen_paths or not fp.is_file():
            return
        seen_paths.add(rp)
        try:
            raw = fp.read_bytes()
        except OSError:
            return
        if b"\x00" in raw[:8192]:
            return
        parts.append(raw.decode("utf-8", errors="replace"))

    for sp in verify_scripts:
        if sp is not None:
            _add_file(sp)
    if sym_script is not None:
        _add_file(sym_script)
    if pbt_script is not None:
        _add_file(pbt_script)

    repo_root = Path(repo).resolve()
    tests_dir = repo_root / "tests"
    if tests_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(tests_dir):
            dirnames[:] = [d for d in sorted(dirnames) if d not in _PY_GRAPH_SKIP_DIRS]
            for fname in sorted(filenames):
                _add_file(Path(dirpath) / fname)

    for dirpath, dirnames, filenames in os.walk(repo_root):
        rel_dir = Path(dirpath).resolve().relative_to(repo_root)
        rel_parts = rel_dir.parts
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in _PY_GRAPH_SKIP_DIRS
            and not (rel_parts == () and d == "tests")
            and not (rel_parts == ("openspec",) and d == "changes")
        ]
        for fname in sorted(filenames):
            rel = _norm_rel(str(rel_dir / fname)) if rel_parts else _norm_rel(fname)
            if rel and _is_test_file(rel):
                _add_file(Path(dirpath) / fname)

    return "\n".join(parts)


def _sanitize_mutant_expected_assertion(tok: str, corpus: str) -> tuple[str, bool]:
    """若 expected_assertion 未在验证器与测试源码语料中出现，视为描述性误填并净化置空。"""
    clean = str(tok or "").strip()
    if not clean:
        return "", False
    if clean in corpus:
        return clean, False
    return "", True


def _classify_verifier_failure(
    rc: int,
    out: str,
    err: str,
    expected_assertion: str = "",
    mut_file: str = "",
) -> str:
    combined = ((out or "") + "\n" + (err or "")).strip()
    if rc == 124:
        return "TIMEOUT"
    if not combined:
        return "EMPTY_OUTPUT"
    if rc == 0:
        return "PASSED"
    if rc in (126, 127) or rc < 0 or rc >= 128:
        return "UNRELATED_ERROR"
    if not re.search(r"\bAssertionError\b", combined):
        if "TIMEOUT after " in (err or ""):
            return "TIMEOUT"
        if _COMPILE_ERR_RE.search(combined):
            return "COMPILE_ERROR"
        if _UNRELATED_ERR_RE.search(combined) and not _is_production_exception_not_unrelated(combined, mut_file=mut_file):
            return "UNRELATED_ERROR"
    if expected_assertion and expected_assertion not in combined:
        return "UNRELATED_ERROR"
    return "KILLED"


def _script_timeout_for(name: str, default_timeout: int, script_timings: dict[str, float] | None, dynamic: bool) -> int:
    if not dynamic or not script_timings or name not in script_timings:
        return int(default_timeout)
    base_t = max(0.0, float(script_timings[name]))
    return max(int(default_timeout), int(math.ceil(base_t * 4.0 + 30.0)))


def _run_mutation_suite_on_scratch(
    scratch: Path,
    tree_base: Path,
    eph_root: Path,
    harness_dir: Path,
    sym_script: Path,
    verify_scripts: list[Path],
    pbt_script: Path,
    baseline_pbt_count: int,
    timeout: int = 30,
    matched_scripts: list[Path] | None = None,
    unmatched_scripts: list[Path] | None = None,
    pbt_out_dir: Path | None = None,
    script_timings: dict[str, float] | None = None,
    timings_out: dict[str, float] | None = None,
    dynamic_timeout: bool = False,
    detail_out: dict | None = None,
    control_passed: set[str] | None = None,
    expected_assertion: str = "",
    extra_env: dict | None = None,
    prebuild_script: Path | None = None,
    mut_file: str = "",
    fallback_pkg_cmd: tuple[str, list[str], str] | None = None,
    screen: bool = False,
    low_priority: bool = False,
) -> tuple[bool, str]:
    passed_names: list[str] = []
    anomalies: list[tuple[str, str]] = []
    active_env = dict(extra_env or {})

    def _finish(suite_ok: bool, msg: str, verdict: str, killer: str = "") -> tuple[bool, str]:
        if detail_out is not None:
            detail_out["verdict"] = verdict
            detail_out["reason"] = msg
            detail_out["killer"] = killer
            detail_out["passed_verifiers"] = list(passed_names)
            detail_out["anomalies"] = list(anomalies)
        return suite_ok, msg

    def _pick_anomaly() -> tuple[str, str]:
        priority = {"COMPILE_ERROR": 0, "TIMEOUT": 1, "UNRELATED_ERROR": 2, "EMPTY_OUTPUT": 3}
        best = min(anomalies, key=lambda item: priority.get(item[0], 9))
        return best[0], best[1]

    if prebuild_script is not None and prebuild_script.is_file():
        if control_passed is None or prebuild_script.name in control_passed:
            pb_t0 = time.monotonic()
            pb_to = _script_timeout_for(prebuild_script.name, max(timeout, 60), script_timings, dynamic_timeout)
            pb_args = ["--repo", str(scratch)]
            if mut_file:
                pb_args.extend(["--file", mut_file])
            pb_rc, pb_out, pb_err = run_harness_script(
                prebuild_script, pb_args, cwd=scratch, eph_root=eph_root, timeout=pb_to, extra_env=active_env, low_priority=low_priority
            )
            if timings_out is not None:
                timings_out[prebuild_script.name] = round(time.monotonic() - pb_t0, 4)
            if pb_rc == 0:
                passed_names.append(prebuild_script.name)
                active_env["OSMP_MUTANT_PREBUILT"] = "1"
            else:
                pb_comb = (((pb_out or "") + "\n" + (pb_err or "")).strip())
                if pb_rc == 124:
                    pb_cls = "TIMEOUT"
                elif pb_rc in (126, 127) or pb_rc < 0 or pb_rc >= 128 or _UNRELATED_ERR_RE.search(pb_comb):
                    pb_cls = "UNRELATED_ERROR"
                elif re.search(r"\bAssertionError\b", pb_comb):
                    pb_cls = _classify_verifier_failure(pb_rc, pb_out, pb_err, expected_assertion=expected_assertion)
                else:
                    pb_cls = "COMPILE_ERROR"
                pb_tail = pb_comb[-600:]
                return _finish(False, f"{prebuild_script.name} {pb_cls.lower()} (exit={pb_rc}): {pb_tail}", pb_cls, prebuild_script.name)

    def _eval_verify(vscript: Path) -> tuple[str, str]:
        if control_passed is not None and vscript.name not in control_passed:
            return "SKIPPED", ""
        t0 = time.monotonic()
        vto = _script_timeout_for(vscript.name, timeout, script_timings, dynamic_timeout)
        vrc, vout, verr = run_harness_script(
            vscript, ["--repo", str(scratch)], cwd=scratch, eph_root=eph_root, timeout=vto, extra_env=active_env, low_priority=low_priority
        )
        if timings_out is not None:
            timings_out[vscript.name] = round(time.monotonic() - t0, 4)
        req_tok = expected_assertion or _extract_script_assert_token(vscript)
        cls = _classify_verifier_failure(vrc, vout, verr, expected_assertion=req_tok, mut_file=mut_file)
        if cls == "PASSED":
            passed_names.append(vscript.name)
            return "PASSED", ""
        tail = (((vout or "") + "\n" + (verr or "")).strip())[-600:]
        return cls, f"{vscript.name} {cls.lower()} (exit={vrc}): {tail}"

    def _eval_fallback_pkg(fb_spec: tuple[str, list[str], str]) -> tuple[str, str]:
        fb_tag, fb_argv, fb_cwd_rel = fb_spec
        t0 = time.monotonic()
        fb_to = _script_timeout_for(fb_tag, max(timeout, 45), script_timings, dynamic_timeout)
        fb_cwd = scratch if fb_cwd_rel in ("", ".") else (scratch / fb_cwd_rel)
        fb_env = sandbox_env(eph_root, extra=active_env)
        fb_cmd = list(fb_argv)
        if low_priority:
            nice_prefix = _resolve_synth_nice_prefix()
            if nice_prefix:
                fb_cmd = [*nice_prefix, *fb_cmd]
        try:
            proc = subprocess.run(
                fb_cmd,
                cwd=str(fb_cwd),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=fb_to,
                env=fb_env,
            )
            frc, fout, ferr = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            out_raw = exc.stdout
            if isinstance(out_raw, bytes):
                fout = out_raw.decode("utf-8", errors="replace")
            else:
                fout = out_raw or ""
            frc, ferr = 124, f"TIMEOUT after {fb_to}s"
        except OSError as exc:
            frc, fout, ferr = 126, "", f"EXEC_ERROR: {exc}"
        if timings_out is not None:
            timings_out[fb_tag] = round(time.monotonic() - t0, 4)
        cls = _classify_verifier_failure(frc, fout, ferr, expected_assertion=expected_assertion, mut_file=mut_file)
        if cls == "PASSED":
            passed_names.append(fb_tag)
            return "PASSED", ""
        tail = (((fout or "") + "\n" + (ferr or "")).strip())[-600:]
        return cls, f"{fb_tag} {cls.lower()} (exit={frc}): {tail}"

    def _eval_sym() -> tuple[str, str]:
        if control_passed is not None and sym_script.name not in control_passed:
            return "SKIPPED", ""
        t0 = time.monotonic()
        sto = _script_timeout_for(sym_script.name, timeout, script_timings, dynamic_timeout)
        rc, out, err = run_harness_script(
            sym_script, ["--repo", str(scratch)], cwd=scratch, eph_root=eph_root, timeout=sto, extra_env=active_env, low_priority=low_priority
        )
        if timings_out is not None:
            timings_out[sym_script.name] = round(time.monotonic() - t0, 4)
        req_tok = expected_assertion or _extract_script_assert_token(sym_script)
        cls = _classify_verifier_failure(rc, out, err, expected_assertion=req_tok, mut_file=mut_file)
        if cls == "PASSED":
            passed_names.append(sym_script.name)
            return "PASSED", ""
        tail = (((out or "") + "\n" + (err or "")).strip())[-1200:]
        return cls, f"symptom_witness {cls.lower()} (exit={rc}): {tail}"

    def _eval_pbt() -> tuple[str, str]:
        if control_passed is not None and pbt_script.name not in control_passed:
            return "SKIPPED", ""
        t0 = time.monotonic()
        pto = _script_timeout_for(pbt_script.name, timeout, script_timings, dynamic_timeout)
        pbt_data, pbt_rc, pbt_err = _run_blind_pbt(
            pbt_script, tree_base, scratch, eph_root, harness_dir,
            timeout=pto, pbt_out_dir=pbt_out_dir, extra_env=active_env, low_priority=low_priority,
        )
        if timings_out is not None:
            timings_out[pbt_script.name] = round(time.monotonic() - t0, 4)
        if pbt_data is None:
            if pbt_rc == 124 or "TIMEOUT after " in pbt_err:
                return "TIMEOUT", f"blind_pbt timeout: {pbt_err}"
            if pbt_err.startswith("EMPTY_OUTPUT:"):
                return "EMPTY_OUTPUT", pbt_err
            if _COMPILE_ERR_RE.search(pbt_err):
                return "COMPILE_ERROR", f"blind_pbt compile_error: {pbt_err}"
            return "UNRELATED_ERROR", f"blind_pbt error: {pbt_err}"
        if len(pbt_data["findings"]) > baseline_pbt_count:
            fnd_dump = json.dumps(pbt_data["findings"], ensure_ascii=False)
            req_tok = expected_assertion or _extract_script_assert_token(pbt_script)
            if req_tok and req_tok not in fnd_dump:
                return "UNRELATED_ERROR", f"blind_pbt findings missed expected assertion {req_tok}"
            return "KILLED", f"blind_pbt findings increased ({len(pbt_data['findings'])} > {baseline_pbt_count})"
        if pbt_rc != 0 and len(pbt_data["findings"]) == 0:
            return "UNRELATED_ERROR", f"blind_pbt exited non-zero ({pbt_rc}) with 0 findings"
        passed_names.append(pbt_script.name)
        return "PASSED", ""

    ordered_calls: list[tuple[str, Path | None]] = []
    if matched_scripts is not None or unmatched_scripts is not None:
        eff_matched = list(matched_scripts or [])
        if script_timings is not None and len(eff_matched) > 1:
            eff_matched.sort(key=lambda sp: (float(script_timings.get(sp.name, 5.0)), sp.name))
        for vscript in eff_matched:
            ordered_calls.append(("verify", vscript))
        if not eff_matched and fallback_pkg_cmd is not None:
            ordered_calls.append(("fallback_pkg", None))
        if screen:
            pass
        elif script_timings is not None:
            tail_checks: list[tuple[float, int, str, str, Path | None]] = []
            for vscript in (unmatched_scripts or []):
                tail_checks.append((float(script_timings.get(vscript.name, 5.0)), 0, vscript.name, "verify", vscript))
            tail_checks.append((float(script_timings.get(sym_script.name, 5.0)), 1, sym_script.name, "symptom", None))
            tail_checks.append((float(script_timings.get(pbt_script.name, 10.0)), 2, pbt_script.name, "pbt", None))
            if eff_matched and fallback_pkg_cmd is not None:
                tail_checks.append((float(script_timings.get(fallback_pkg_cmd[0], 45.0)), 3, fallback_pkg_cmd[0], "fallback_pkg", None))
            tail_checks.sort(key=lambda item: (item[0], item[1], item[2]))
            for _cost, _rank, _name, kind, vsp in tail_checks:
                ordered_calls.append((kind, vsp))
        else:
            ordered_calls.append(("symptom", None))
            for vscript in (unmatched_scripts or []):
                ordered_calls.append(("verify", vscript))
            ordered_calls.append(("pbt", None))
            if eff_matched and fallback_pkg_cmd is not None:
                ordered_calls.append(("fallback_pkg", None))
    else:
        ordered_calls.append(("symptom", None))
        for vscript in verify_scripts:
            ordered_calls.append(("verify", vscript))
        if fallback_pkg_cmd is not None:
            ordered_calls.append(("fallback_pkg", None))
        ordered_calls.append(("pbt", None))

    is_control_mode = (control_passed is None and detail_out is not None and detail_out.get("mode") == "control")
    for kind, vsp in ordered_calls:
        if kind == "verify" and vsp is not None:
            cls, msg = _eval_verify(vsp)
            tag = vsp.name
        elif kind == "fallback_pkg" and fallback_pkg_cmd is not None:
            cls, msg = _eval_fallback_pkg(fallback_pkg_cmd)
            tag = fallback_pkg_cmd[0]
        elif kind == "symptom":
            cls, msg = _eval_sym()
            tag = "symptom_witness"
        else:
            cls, msg = _eval_pbt()
            tag = "blind_pbt"
        if cls in ("PASSED", "SKIPPED"):
            continue
        if is_control_mode:
            return _finish(False, msg, cls, tag)
        if cls in ("COMPILE_ERROR", "TIMEOUT"):
            return _finish(False, msg, cls, tag)
        if cls == "KILLED":
            if anomalies:
                av, amsg = _pick_anomaly()
                return _finish(False, amsg, av, tag)
            return _finish(False, msg, "KILLED", tag)
        anomalies.append((cls, msg))

    if anomalies:
        av, amsg = _pick_anomaly()
        return _finish(False, amsg, av, av.lower())
    return _finish(True, "all verification checks passed", "SURVIVED", "")


_IN_MEMORY_DISK_MARKERS = ("纯内存", "无磁盘", "no disk", "in-memory", "memory only")
_SCENARIO_CATEGORY_KEYWORDS = (
    ("entry_equivalence", ("entry_equivalence", "cross_entry", "entry_eq", "multi_entry")),
    ("fault_retry", ("fault_retry", "retry", "fault")),
    ("reopen", ("reopen", "reload", "reopen_recovery")),
    ("subsequent_write", ("subsequent_write", "post_write", "follow_up_write", "next_write")),
    ("session_isolation", ("session_isolation", "isolation", "session", "interleav")),
)


def _find_multi_entry_persistent_states(plan: dict) -> list[dict]:
    if not isinstance(plan, dict):
        return []
    arch = plan.get("architecture")
    if not isinstance(arch, dict):
        return []
    modules = {
        str(m.get("id") or "").strip(): m
        for m in (arch.get("modules") or [])
        if isinstance(m, dict) and str(m.get("id") or "").strip()
    }
    edges = [e for e in (arch.get("edges") or []) if isinstance(e, dict) and e.get("op") != "remove"]
    core_logic = plan.get("core_logic") if isinstance(plan.get("core_logic"), dict) else {}
    sms = [sm for sm in (core_logic.get("state_machines") or []) if isinstance(sm, dict)]
    has_persistent_sm = False
    has_explicit_inmem_sm = False
    all_transition_ids: list[str] = []
    for sm in sms:
        for tr in sm.get("transitions") or []:
            if not isinstance(tr, dict):
                continue
            tid = str(tr.get("id") or "").strip()
            if tid:
                all_transition_ids.append(tid)
            fp = tr.get("failure_post")
            disk_txt = str(fp.get("disk") or "").strip().lower() if isinstance(fp, dict) else ""
            if disk_txt and disk_txt != "-":
                if any(mk in disk_txt for mk in _IN_MEMORY_DISK_MARKERS):
                    has_explicit_inmem_sm = True
                else:
                    has_persistent_sm = True

    results: list[dict] = []
    for so in arch.get("state_ownership") or []:
        if not isinstance(so, dict) or so.get("op") == "remove":
            continue
        sid = str(so.get("id") or "").strip()
        owner_id = str(so.get("owner_module") or "").strip()
        carrier = str(so.get("carrier") or "").strip()
        if not sid or not owner_id or owner_id not in modules:
            continue
        carrier_low = carrier.lower()
        carrier_looks_persistent = any(
            tok in carrier_low
            for tok in (".json", ".db", ".sqlite", ".wal", ".log", ".toml", ".yaml", ".yml", "store", "disk", "file", "session", "bus", "topology")
        )
        if has_explicit_inmem_sm and not has_persistent_sm and not carrier_looks_persistent:
            continue
        if not has_persistent_sm and not carrier_looks_persistent:
            continue
        mod = modules[owner_id]
        active_ports = [
            str(p.get("name") or "").strip()
            for p in (mod.get("ports") or [])
            if isinstance(p, dict) and p.get("op") != "remove" and str(p.get("name") or "").strip()
        ]
        caller_mods = sorted({
            str(e.get("from") or "").strip()
            for e in edges
            if str(e.get("to") or "").strip() == owner_id and str(e.get("from") or "").strip()
        })
        entry_names = active_ports if len(active_ports) >= 2 else caller_mods
        if len(entry_names) >= 2:
            results.append({
                "state_id": sid,
                "owner_module": owner_id,
                "entries": entry_names,
                "transitions": list(all_transition_ids),
            })
    return results


def _derive_applicable_scenarios(plan: dict, eff_cs: dict | None = None) -> list[str]:
    explicit = []
    for src in (eff_cs, plan.get("core_suite") if isinstance(plan, dict) else None, plan):
        if isinstance(src, dict) and isinstance(src.get("applicable_scenarios"), list):
            explicit = [str(x).strip() for x in src["applicable_scenarios"] if str(x).strip()]
            if explicit:
                break
    ordered: list[str] = []
    for s in explicit:
        if s not in ordered:
            ordered.append(s)
    me_states = _find_multi_entry_persistent_states(plan)
    for st_info in me_states:
        sid = st_info["state_id"]
        for cat_name, kw_tuple in _SCENARIO_CATEGORY_KEYWORDS:
            already = any(any(kw in ex.lower() for kw in kw_tuple) for ex in explicit)
            if not already:
                derived_id = f"{sid}.{cat_name}"
                if derived_id not in ordered:
                    ordered.append(derived_id)
    return ordered


def _is_nonempty_observation(val) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (int, float)):
        return math.isfinite(float(val))
    if isinstance(val, list):
        return len(val) > 0 and any(_is_nonempty_observation(x) for x in val)
    if isinstance(val, dict):
        return len(val) > 0 and any(_is_nonempty_observation(v) for v in val.values())
    return False


def _verify_blind_scenarios(
    plan: dict,
    eff_cs: dict | None,
    pbt_data: dict,
    cand_graph: dict | None = None,
) -> tuple[list[str], list[str], list[dict]]:
    required = _derive_applicable_scenarios(plan, eff_cs)
    has_raw_scenarios = "scenarios" in pbt_data
    if not required and not has_raw_scenarios:
        return [], [], []

    arch = plan.get("architecture") if isinstance(plan, dict) and isinstance(plan.get("architecture"), dict) else {}
    known_entries: set[str] = set()
    mod_prefixes: list[str] = []
    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        mid = str(mod.get("id") or "").strip()
        if mid:
            known_entries.add(mid)
        mpref = _norm_rel(str(mod.get("path_prefix") or ""))
        if mpref:
            mod_prefixes.append(mpref)
        for port in mod.get("ports") or []:
            if isinstance(port, dict) and port.get("op") != "remove":
                pn = str(port.get("name") or "").strip()
                if pn:
                    known_entries.add(pn)
                    if mid:
                        known_entries.add(f"{mid}.{pn}")
                for sym in port.get("symbols") or []:
                    if isinstance(sym, str) and sym.strip():
                        known_entries.add(sym.strip())
                        known_entries.add(sym.strip().split(".")[-1].split(":")[-1])
    if isinstance(cand_graph, dict) and mod_prefixes:
        for sym in cand_graph.get("symbols") or []:
            if not isinstance(sym, dict):
                continue
            if not _matches_whitelist(str(sym.get("file") or ""), mod_prefixes):
                continue
            raw_sid = str(sym.get("id") or "").strip()
            short_name = str(sym.get("name") or "").strip() or raw_sid.split("::")[-1].split("#")[-1].split(".")[-1].split(":")[-1].strip()
            if short_name and not short_name.startswith("_"):
                known_entries.add(short_name)
                if raw_sid:
                    known_entries.add(raw_sid)
    core_logic = plan.get("core_logic") if isinstance(plan, dict) and isinstance(plan.get("core_logic"), dict) else {}
    known_transitions: set[str] = set()
    for sm in core_logic.get("state_machines") or []:
        if not isinstance(sm, dict):
            continue
        sm_id = str(sm.get("id") or "").strip()
        for tr in sm.get("transitions") or []:
            if isinstance(tr, dict) and str(tr.get("id") or "").strip():
                tid = str(tr["id"]).strip()
                known_transitions.add(tid)
                if sm_id:
                    known_transitions.add(f"{sm_id}:{tid}")
                    known_transitions.add(f"{sm_id}.{tid}")

    me_states = _find_multi_entry_persistent_states(plan)
    raw_list = pbt_data.get("scenarios")
    issues: list[dict] = []
    if not isinstance(raw_list, list) or not raw_list:
        for req_id in required:
            issues.append({
                "scenario_id": req_id,
                "reason": f"盲审未提供适用场景 {req_id} 的真实执行与观测记录",
            })
        return required, [], issues

    seen_ids: set[str] = set()
    seen_obs_fingerprints: dict[str, str] = {}
    valid_ids: list[str] = []
    required_set = set(required)

    for idx, rec in enumerate(raw_list):
        if not isinstance(rec, dict):
            issues.append({"scenario_id": f"scenarios[{idx}]", "reason": "场景记录须为对象"})
            continue
        sid = str(rec.get("id") or rec.get("scenario_id") or "").strip()
        if not sid:
            issues.append({"scenario_id": f"scenarios[{idx}]", "reason": "场景记录缺少稳定 id"})
            continue
        if sid in seen_ids:
            issues.append({"scenario_id": sid, "reason": f"场景 {sid} 重复上报（禁止以重复执行冒充场景覆盖）"})
            continue
        seen_ids.add(sid)

        if required_set and sid not in required_set:
            issues.append({"scenario_id": sid, "reason": f"场景标识 {sid} 与应覆盖集合不匹配"})
            continue

        if rec.get("passed") is False or rec.get("holds") is False:
            issues.append({"scenario_id": sid, "reason": f"场景 {sid} 断言未通过"})
            continue

        if "transition" in rec and rec["transition"] is not None:
            tr_val = str(rec["transition"]).strip()
            if not tr_val or (known_transitions and tr_val not in known_transitions):
                issues.append({"scenario_id": sid, "reason": f"场景 {sid} 状态转换标识 {tr_val!r} 未在已签状态机中声明"})
                continue

        rec_entries: list[str] = []
        if "entries" in rec and isinstance(rec["entries"], list):
            rec_entries = [str(x).strip() for x in rec["entries"] if str(x).strip()]
        elif "entry" in rec and rec["entry"] is not None:
            ev = str(rec["entry"]).strip()
            if ev:
                rec_entries = [ev]
        if rec_entries and known_entries:
            unknown_e = [e for e in rec_entries if e not in known_entries]
            if unknown_e:
                issues.append({"scenario_id": sid, "reason": f"场景 {sid} 引用未签字入口 {unknown_e}"})
                continue

        entry_obs = rec.get("entry_observations")
        obs = rec.get("observation", rec.get("observed", rec.get("cand_observation")))
        if obs is None and isinstance(entry_obs, dict) and entry_obs:
            obs = entry_obs
        inp = rec.get("input", rec.get("steps", rec.get("sequence")))
        if not _is_nonempty_observation(obs) or (inp is not None and not _is_nonempty_observation(inp)):
            issues.append({"scenario_id": sid, "reason": f"场景 {sid} 观测值或输入为空"})
            continue

        is_entry_eq = any(kw in sid.lower() for kw in ("entry_equivalence", "cross_entry", "entry_eq"))
        if isinstance(entry_obs, dict):
            if known_entries:
                bad_eo_keys = [str(k).strip() for k in entry_obs.keys() if str(k).strip() not in known_entries]
                if bad_eo_keys:
                    issues.append({"scenario_id": sid, "reason": f"场景 {sid} entry_observations 含未签字入口 {bad_eo_keys}"})
                    continue
            if len(entry_obs) < 2 and (is_entry_eq or me_states):
                issues.append({"scenario_id": sid, "reason": f"跨入口场景 {sid} 至少须记录 2 个入口的实际观测"})
                continue
            if any(not _is_nonempty_observation(v) for v in entry_obs.values()):
                issues.append({"scenario_id": sid, "reason": f"跨入口场景 {sid} 存在空入口观测"})
                continue
            norm_vals = {
                json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                for v in entry_obs.values()
            }
            if len(norm_vals) > 1 or rec.get("consistent") is False:
                issues.append({"scenario_id": sid, "reason": f"跨入口场景 {sid} 不同入口观测结果不一致: {entry_obs}"})
                continue
        elif is_entry_eq and me_states:
            issues.append({"scenario_id": sid, "reason": f"跨入口等价场景 {sid} 须提供 entry_observations 多入口对照观测"})
            continue
        elif rec.get("consistent") is False:
            issues.append({"scenario_id": sid, "reason": f"场景 {sid} 一致性校验失败"})
            continue

        obs_fp = json.dumps({"input": inp, "obs": obs}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if obs_fp in seen_obs_fingerprints:
            prev_sid = seen_obs_fingerprints[obs_fp]
            issues.append({
                "scenario_id": sid,
                "reason": f"场景 {sid} 与 {prev_sid} 输入和观测完全雷同，拒绝重复记录冒充不同场景",
            })
            continue
        seen_obs_fingerprints[obs_fp] = sid
        valid_ids.append(sid)

    valid_set = set(valid_ids)
    for req_id in required:
        if req_id not in valid_set and not any(it.get("scenario_id") == req_id for it in issues):
            issues.append({"scenario_id": req_id, "reason": f"遗漏必测适用场景 {req_id}"})
    return required, valid_ids, issues


_STALE_CI_BUILD_RE = re.compile(
    r"(?:\bSKIP_BUILD\b|\bUSE_STALE_BUILD\b|\bUSE_CACHED_BUILD\b|--skip-build\b|--no-build\b|\bSKIP_MEASURE)"
    , re.IGNORECASE,
)


def _expand_ci_step_commands(run_txt: str) -> list[tuple[str, list[str]]]:
    """将单行或多行 YAML `run: |` 拆为安全的逐行 argv 序列；跳过注释、空行及含 shell 控制/替换元字符的行。"""
    cmds: list[tuple[str, list[str]]] = []
    for raw_line in run_txt.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if re.search(r"[;&|`<>$]", line):
            continue
        try:
            argv = shlex.split(line, comments=True)
        except ValueError:
            continue
        if argv:
            cmds.append((line, argv))
    return cmds


def _verify_budget_ci_execution_integrity(eff_cs: dict | None, repo: Path) -> tuple[bool, str]:
    if not isinstance(eff_cs, dict) or eff_cs.get("op") == "remove":
        return True, ""
    budgets = eff_cs.get("product_budgets") or []
    if not budgets:
        return True, ""

    by_manifest: dict[str, list[dict]] = {}
    for b in budgets:
        if isinstance(b, dict) and b.get("ci_manifest"):
            by_manifest.setdefault(_norm_rel(str(b["ci_manifest"])), []).append(b)

    _build_kws = ("build", "compile", "bundle", "cp ", "mv ", "go test -c", "-o ")

    for norm_manifest, req_budgets in by_manifest.items():
        mpath = repo / norm_manifest
        if not mpath.is_file():
            return False, f"预算 CI 清单不存在: {norm_manifest}"
        try:
            wf = plan_ir.safe_load_yaml(mpath.read_text(encoding="utf-8", errors="replace"))
        except Exception as exc:
            return False, f"预算 CI 清单解析失败: {exc}"
        jobs = wf.get("jobs") if isinstance(wf, dict) else None
        if not isinstance(jobs, dict):
            return False, f"预算 CI 清单缺少 jobs: {norm_manifest}"

        for budget in req_budgets:
            m_cmd = str(budget.get("measurement_command") or "").strip()
            art_rel = _norm_rel(str(budget.get("artifact_path") or ""))
            target_argv = shlex.split(m_cmd, comments=True)
            matched_valid_job = False
            stale_reason = ""
            for job in jobs.values():
                if not isinstance(job, dict) or "if" in job or job.get("continue-on-error"):
                    continue
                job_env = job.get("env") if isinstance(job.get("env"), dict) else {}
                if _STALE_CI_BUILD_RE.search(json.dumps(job_env, ensure_ascii=False)):
                    stale_reason = f"CI job 环境含跳过构建或旧构建标记: {budget['metric']}"
                    continue
                steps = job.get("steps")
                if not isinstance(steps, list):
                    continue
                # 扁平展开所有有效步骤中的单行命令与 non-run 步骤，统一按序编号
                flat_events: list[tuple[int, int, str, str, list[str], dict]] = []
                seq = 0
                measure_seq = -1
                for s_idx, step in enumerate(steps):
                    if not isinstance(step, dict):
                        continue
                    step_is_active = ("if" not in step) and (not step.get("continue-on-error"))
                    run_raw = step.get("run") if isinstance(step.get("run"), str) else ""
                    if run_raw.strip():
                        step_env = step.get("env") if isinstance(step.get("env"), dict) else {}
                        step_env_stale = bool(_STALE_CI_BUILD_RE.search(json.dumps(step_env, ensure_ascii=False)))
                        expanded = _expand_ci_step_commands(run_raw)
                        if not expanded:
                            # 保留原始步骤文本用于后续 stale 检测，但不计为有效可执行测量命令
                            flat_events.append((seq, s_idx, "raw_run", run_raw.strip(), [], step))
                            seq += 1
                            continue
                        for line, s_argv in expanded:
                            flat_events.append((seq, s_idx, "cmd", line, s_argv, step))
                            if measure_seq < 0 and step_is_active and s_argv == target_argv:
                                if step_env_stale:
                                    stale_reason = f"CI 测量步骤含跳过/旧构建标记: {budget['metric']}"
                                else:
                                    measure_seq = seq
                            seq += 1
                    else:
                        flat_events.append((seq, s_idx, "action", "", [], step))
                        seq += 1
                if measure_seq < 0:
                    continue

                job_uses_stale = False
                cached_artifact_before = False
                rebuilt_after_cache = False
                for ev_seq, _s_idx, ev_kind, ev_line, _ev_argv, step in flat_events:
                    if ev_seq < measure_seq:
                        if ev_kind == "action":
                            uses_txt = str(step.get("uses") or "").strip()
                            with_dict = step.get("with") if isinstance(step.get("with"), dict) else {}
                            if "checkout" in uses_txt and isinstance(with_dict.get("ref"), str):
                                ref_v = with_dict["ref"].strip()
                                if ref_v and ("~" in ref_v or "^" in ref_v or ref_v in ("HEAD~1", "old", "stale", "base")):
                                    stale_reason = f"CI checkout 使用旧版本 ref={ref_v}: {budget['metric']}"
                                    job_uses_stale = True
                                    break
                            if ("cache" in uses_txt or "download-artifact" in uses_txt) and art_rel:
                                w_dump = json.dumps(with_dict, ensure_ascii=False)
                                art_top = art_rel.split("/")[0]
                                if art_rel in w_dump or art_top in w_dump:
                                    cached_artifact_before = True
                                    rebuilt_after_cache = False
                        elif ev_line:
                            if cached_artifact_before and (
                                art_rel in ev_line or "build" in ev_line.lower() or "compile" in ev_line.lower()
                            ):
                                rebuilt_after_cache = True
                            if _STALE_CI_BUILD_RE.search(ev_line):
                                stale_reason = f"CI 步骤跳过新构建或使用旧构建: {budget['metric']}"
                                job_uses_stale = True
                                break
                    elif ev_seq > measure_seq and ev_line and art_rel:
                        ev_low = ev_line.lower()
                        if (art_rel in ev_line) and any(k in ev_low for k in _build_kws):
                            stale_reason = f"CI 在测量步骤之后才构建产物 {art_rel}（测量使用了旧构建）"
                            job_uses_stale = True
                            break
                if job_uses_stale:
                    continue
                if cached_artifact_before and not rebuilt_after_cache:
                    stale_reason = f"CI 直接复用缓存旧构建产物 {art_rel} 而未重新构建"
                    continue
                matched_valid_job = True
                break
            if not matched_valid_job:
                return False, stale_reason or f"CI 清单 {norm_manifest} 未有效执行当前构建的预算测量: {budget['metric']}"
    return True, ""


def _compare_budget_threshold(val: float, operator: str, threshold: float) -> bool:
    if operator == "<":
        return val < threshold
    if operator == "<=":
        return val <= threshold
    if operator == ">":
        return val > threshold
    if operator == ">=":
        return val >= threshold
    return False


def _evaluate_product_budgets(
    budgets: list[dict],
    repo: Path,
    tree_base_proj: Path,
    eph_root: Path,
    cand_sha: str,
    changed_files: list[str],
    expected_hashes: dict[str, str] | None = None,
) -> tuple[bool, list[dict], list[str]]:
    if not budgets:
        return True, [], []
    records: list[dict] = []
    errors: list[str] = []
    head_sha = _git_head(repo)
    prod_mtimes = [
        (repo / f).stat().st_mtime
        for f in changed_files
        if _is_code_file(f) and not _is_test_file(f) and (repo / f).is_file()
    ]
    newest_prod_mtime = max(prod_mtimes) if prod_mtimes else 0.0

    built_artifacts: set[str] = set()
    for idx, budget in enumerate(budgets):
        metric = str(budget.get("metric") or f"budget_{idx}")
        unit = str(budget.get("unit") or "")
        op = str(budget.get("operator") or "<")
        threshold = float(budget.get("threshold"))
        art_rel = _norm_rel(str(budget.get("artifact_path") or ""))
        m_cmd = str(budget.get("measurement_command") or "").strip()
        b_cmd = str(budget.get("build_command") or "").strip()
        art_file = repo / art_rel
        key_id = f"{idx}:{art_rel}"

        if not art_rel:
            err = f"预算 {metric} 构建产物缺失: {art_rel}"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "passed": False, "error": err})
            continue

        if expected_hashes is None and b_cmd and art_rel not in built_artifacts:
            if _STALE_CI_BUILD_RE.search(b_cmd):
                err = f"预算 {metric} 构建命令包含跳过构建标记: {b_cmd}"
                errors.append(err)
                records.append({"metric": metric, "artifact_path": art_rel, "passed": False, "error": err})
                continue
            b_env = sandbox_env(eph_root, {
                "OSMP_REPO": str(repo),
                "OSMP_EPHEMERAL_DIR": str(eph_root),
                "OSMP_ARTIFACT_PATH": art_rel,
                "OSMP_CAND_TREE_SHA256": cand_sha,
            })
            try:
                b_proc = subprocess.run(
                    b_cmd,
                    shell=True,
                    cwd=str(repo),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=_resolve_core_suite_budget_sec(),
                    env=b_env,
                )
            except (subprocess.TimeoutExpired, OSError) as exc:
                err = f"预算 {metric} 构建执行异常: {exc}"
                errors.append(err)
                records.append({"metric": metric, "artifact_path": art_rel, "passed": False, "error": err})
                continue
            if b_proc.returncode != 0:
                err = f"预算 {metric} 构建失败 (exit={b_proc.returncode}): {((b_proc.stderr or '') + ' ' + (b_proc.stdout or '')).strip()[:200]}"
                errors.append(err)
                records.append({"metric": metric, "artifact_path": art_rel, "passed": False, "error": err})
                continue
            built_artifacts.add(art_rel)

        pre_exists = art_file.is_file()
        pre_sha = _sha256_file(art_file) if pre_exists else ""
        exp_sha = (expected_hashes.get(key_id) or expected_hashes.get(art_rel)) if expected_hashes is not None else None
        if expected_hashes is not None:
            if not pre_exists:
                err = f"预算 {metric} 构建产物缺失: {art_rel}"
                errors.append(err)
                records.append({"metric": metric, "artifact_path": art_rel, "passed": False, "error": err})
                continue
            if not exp_sha or exp_sha != pre_sha:
                err = f"预算 {metric} 构建产物已替换或未在当前构建完成 synth 冻结 ({art_rel})"
                errors.append(err)
                records.append({
                    "metric": metric,
                    "artifact_path": art_rel,
                    "artifact_sha256": pre_sha,
                    "passed": False,
                    "error": err,
                })
                continue

        try:
            argv = shlex.split(m_cmd, comments=True)
        except ValueError as exc:
            err = f"预算 {metric} 测量命令解析失败: {exc}"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": pre_sha, "passed": False, "error": err})
            continue

        env = sandbox_env(eph_root, {
            "OSMP_REPO": str(repo),
            "OSMP_EPHEMERAL_DIR": str(eph_root),
            "OSMP_ARTIFACT_PATH": art_rel,
            "OSMP_ARTIFACT_SHA256": pre_sha,
            "OSMP_CAND_TREE_SHA256": cand_sha,
        })
        try:
            proc = subprocess.run(
                argv,
                cwd=str(repo),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=_resolve_core_suite_budget_sec(),
                env=env,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            err = f"预算 {metric} 测量执行异常: {exc}"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": pre_sha, "passed": False, "error": err})
            continue

        if proc.returncode != 0:
            err = f"预算 {metric} 测量失败 (exit={proc.returncode}): {((proc.stderr or '') + ' ' + (proc.stdout or '')).strip()[:200]}"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": pre_sha, "passed": False, "error": err})
            continue

        out_txt = (proc.stdout or "").strip()
        if not out_txt:
            err = f"预算 {metric} 测量无读数（stdout 为空）"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": pre_sha, "passed": False, "error": err})
            continue

        if not art_file.is_file():
            err = f"预算 {metric} 构建产物缺失: {art_rel}"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "passed": False, "error": err})
            continue

        art_sha = _sha256_file(art_file)
        art_mtime = art_file.stat().st_mtime
        if expected_hashes is not None and (not exp_sha or exp_sha != art_sha):
            err = f"预算 {metric} 构建产物已替换或未在当前构建完成 synth 冻结 ({art_rel})"
            errors.append(err)
            records.append({
                "metric": metric,
                "artifact_path": art_rel,
                "artifact_sha256": art_sha,
                "passed": False,
                "error": err,
            })
            continue

        base_art = tree_base_proj / art_rel
        if prod_mtimes:
            if base_art.is_file() and _sha256_file(base_art) == art_sha and art_mtime < newest_prod_mtime - 0.05:
                err = f"预算 {metric} 使用未重编的基线旧构建产物: {art_rel}"
                errors.append(err)
                records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": art_sha, "passed": False, "error": err})
                continue
            if art_mtime < newest_prod_mtime - 1.0:
                err = f"预算 {metric} 构建产物过期（早于最新生产源码修改时间）: {art_rel}"
                errors.append(err)
                records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": art_sha, "passed": False, "error": err})
                continue

        measured_val: float | None = None
        stale_err = ""
        parsed_json, _ = _parse_json_output(out_txt)
        if isinstance(parsed_json, dict):
            if parsed_json.get("stale") is True:
                stale_err = f"预算 {metric} 测量报告过期/缓存旧构建读数"
            rep_art_sha = str(parsed_json.get("artifact_sha256") or parsed_json.get("artifact_hash") or "").strip()
            if not stale_err and rep_art_sha and rep_art_sha != art_sha:
                stale_err = f"预算 {metric} 测量对应的构建标识 {rep_art_sha[:12]} 与当前产物 {art_sha[:12]} 不一致"
            rep_build_id = str(parsed_json.get("build_id") or "").strip()
            if not stale_err and rep_build_id and rep_build_id not in (art_sha, cand_sha, head_sha):
                stale_err = f"预算 {metric} 测量 build_id={rep_build_id} 与当前构建不匹配"
            for bk in ("cand_tree_sha256", "tree_sha256", "build_sha256", "build_hash"):
                rep_b = str(parsed_json.get(bk) or "").strip()
                if not stale_err and rep_b and rep_b not in (art_sha, cand_sha, head_sha):
                    stale_err = f"预算 {metric} 测量 {bk}={rep_b[:12]} 与当前构建不匹配"
                    break
            for gk in ("git_head", "commit", "commit_sha"):
                rep_g = str(parsed_json.get(gk) or "").strip()
                if not stale_err and rep_g and head_sha and rep_g != head_sha:
                    stale_err = f"预算 {metric} 测量 {gk}={rep_g[:12]} 与当前 HEAD 不匹配"
                    break
            rep_unit = str(parsed_json.get("unit") or "").strip()
            if not stale_err and rep_unit and rep_unit != unit:
                stale_err = f"预算 {metric} 测量单位 {rep_unit!r} 与已签契约 {unit!r} 不一致"
            raw_v = parsed_json.get("value", parsed_json.get(metric))
            if not isinstance(raw_v, bool) and isinstance(raw_v, (int, float)) and math.isfinite(float(raw_v)):
                measured_val = float(raw_v)
        elif isinstance(parsed_json, (int, float)) and not isinstance(parsed_json, bool) and math.isfinite(float(parsed_json)):
            measured_val = float(parsed_json)
        elif not out_txt.lstrip().startswith(("{", "[")):
            low_out = out_txt.lower()
            if not re.search(r"\b(?:nan|inf|-inf|infinity)\b", low_out):
                m_num = re.search(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", out_txt)
                if m_num:
                    try:
                        cand_v = float(m_num.group(0))
                        if math.isfinite(cand_v):
                            measured_val = cand_v
                    except ValueError:
                        measured_val = None

        if stale_err:
            errors.append(stale_err)
            records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": art_sha, "passed": False, "error": stale_err})
            continue
        if measured_val is None:
            err = f"预算 {metric} 测量无有效有限数值读数: {out_txt[:120]!r}"
            errors.append(err)
            records.append({"metric": metric, "artifact_path": art_rel, "artifact_sha256": art_sha, "passed": False, "error": err})
            continue

        passed = _compare_budget_threshold(measured_val, op, threshold)
        rec_item = {
            "key": key_id,
            "source": budget.get("source", ""),
            "metric": metric,
            "unit": unit,
            "operator": op,
            "threshold": threshold,
            "measured_value": measured_val,
            "artifact_path": art_rel,
            "artifact_sha256": art_sha,
            "passed": passed,
        }
        if not passed:
            err = f"预算越界: {metric}={measured_val} {unit} 未满足 {op} {threshold} {unit} (来源: {budget.get('source', '')})"
            rec_item["error"] = err
            errors.append(err)
        records.append(rec_item)

    return (len(errors) == 0), records, errors


def cmd_synth(
    change_dir,
    repo_root=None,
    pilot_count: int | None = None,
    time_budget_sec: float | None = None,
    resource_sampler=None,
    screen: bool = False,
    full_mutants: bool = False,
) -> tuple[int, list[str], str]:
    """执行盲对抗合成与三大语言无关校准器，产出 .osmp/counterexamples.json（支持试跑校准与断点续跑）。"""
    import logical_view  # lazy import to avoid circular dependency

    t_cmd0 = time.monotonic()
    if screen and pilot_count is None:
        pilot_count = DEFAULT_SYNTH_PILOT_SIZE
    if time_budget_sec is None:
        raw_budget = os.environ.get("OSMP_SYNTH_TIME_BUDGET_SEC", "").strip()
        if raw_budget:
            try:
                parsed_b = float(raw_budget)
                if not math.isfinite(parsed_b) or parsed_b <= 0:
                    raise ValueError
                time_budget_sec = parsed_b
            except ValueError:
                msg = "OSMP_SYNTH_TIME_BUDGET_SEC must be a finite positive number"
                return 2, [msg], msg + "\n"
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines: list[str] = []
    mode_tag = f"pilot={pilot_count}" if (pilot_count is not None and pilot_count > 0) else "full"
    if screen:
        mode_tag = f"screen={pilot_count}"
    budget_tag = f" time_budget={time_budget_sec:.1f}s" if (time_budget_sec is not None and time_budget_sec > 0) else ""
    print(f"SYNTH_PROGRESS phase=start mode={mode_tag}{budget_tag} change_dir={cdir}", flush=True)

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines, "\n".join(lines) + "\n"

    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if lock_info["status"] != "SIGNED" or not lock_file.is_file():
        lines.append(f"FAIL osmp:变更未处于有效签字态 ({lock_info['status']})")
        return 1, lines, "\n".join(lines) + "\n"

    lock = json.loads(lock_file.read_text(encoding="utf-8"))
    base_commit = str(lock.get("base_commit") or "").strip()
    plan_sha = lock_info["current_sha256"]

    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)
    tree_base_proj = _worktree_project_root(dirs["tree_base"], repo)
    extra_env = _probe_extra_env(repo, eph_root)
    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)
    cand_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
    cand_file_hashes = {rel: _file_hash_or_absent(repo / rel) for rel in changed}
    hard_blocks: list[dict] = []
    counterexamples: list[dict] = []
    calibration = {
        "slicer_ok": False,
        "symptom_ok": False,
        "trace_cases_base": 0,
        "trace_cases_cand": 0,
        "pbt_cases": 0,
        "mutants_total": 0,
        "mutants_killed": 0,
        "mutants_survived": 0,
        "mutants_equivalent_skipped": 0,
        "mutants_stratified_capped": 0,
        "screen_only": bool(screen),
    }

    bad = 0
    bad += verify_tree_base_clean(dirs["tree_base"], base_commit, lines)
    bad += _check_resident_test_files(changed, plan, lines, repo=repo)
    if bad != 0:
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    closure_rc, closure_lines, proven_orders, proven_set = _verify_proven_write_surface_closure(
        cdir, plan, repo, base_commit, rel_cdir=rel_cdir, harness_dir=dirs["harness"]
    )
    if closure_rc != 0:
        lines.extend(closure_lines)
        return 1, lines, "\n".join(lines) + "\n"

    # 静态盲对抗视野包络检查
    pbt_script = _find_harness_script(dirs["harness"], "blind_pbt")
    if pbt_script is None:
        if fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'blind_pbt'} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    is_pbt_fake, pbt_fake_reason = _is_fake_noop_script(pbt_script)
    if is_pbt_fake:
        if fail(lines, f"osmp:探针脚本失格 blind_pbt 为假脚本: {pbt_fake_reason} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    pbt_raw = pbt_script.read_bytes()
    if b"\x00" not in pbt_raw[:8192]:
        pbt_text = pbt_raw.decode("utf-8", errors="replace")
        forbidden_tokens = [str(repo.resolve()), ".osmp"]
        if str(repo) not in forbidden_tokens and len(str(repo)) > 3:
            forbidden_tokens.append(str(repo))
        top_proc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True,
        )
        if top_proc.returncode == 0 and top_proc.stdout.strip():
            top_path = Path(top_proc.stdout.strip())
            for cand_top in (str(top_path.resolve()), str(top_path)):
                if cand_top not in forbidden_tokens and len(cand_top) > 3:
                    forbidden_tokens.append(cand_top)
        if "OSMP_REPO" not in forbidden_tokens:
            forbidden_tokens.append("OSMP_REPO")
        leaked = [tok for tok in forbidden_tokens if tok in pbt_text]
        code_only_pbt = "\n".join(
            ln for ln in pbt_text.splitlines() if not ln.lstrip().startswith("#")
        )
        for rel_tok in ("../", "..\\", ".parents", "os.pardir"):
            if rel_tok in code_only_pbt and rel_tok not in leaked:
                leaked.append(rel_tok)
        if (
            ".." not in leaked
            and re.search(
                r"""(?:['"/\\])\.\.(?:['"/\\]|$)|(?:^|[;&|]|\bcd\s+)\.\.(?:$|[\s;&|])""",
                code_only_pbt,
                re.MULTILINE,
            )
        ):
            leaked.append("..")
        if leaked:
            hard_blocks.append({
                "id": "HB-BLIND-LEAK-001",
                "code": "CALIBRATION_FAIL:BLIND_ENVELOPE_LEAK",
                "file": str(pbt_script.name),
                "message": f"blind_pbt 源码泄露禁止路径、相对路径越界或控制目录引用: {', '.join(leaked)}",
            })
            _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
            if fail(
                lines,
                f"osmp:盲对抗视野泄露 harness/blind_pbt 源码包含禁止硬编码路径、相对路径越界或 .osmp 引用 ({', '.join(leaked)}) (✗R47)",
                "osmp:盲对抗视野泄露",
            ) != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"

    # -----------------------------------------------------------------------
    # Calibrator 1: 切片器完备性 + UNDECLARED_BLAST + ORPHAN_SYMBOL
    # -----------------------------------------------------------------------
    slice_script = _find_harness_script(dirs["harness"], "probe_slice")
    if slice_script is None:
        if fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'probe_slice'} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    graphs = {}
    for label, target_tree in (("base", tree_base_proj), ("cand", repo)):
        g_out = dirs["harness"] / "graph.json"
        if g_out.is_file():
            g_out.unlink()
        rc, out, err = run_harness_script(slice_script, ["--repo", str(target_tree)], cwd=target_tree, eph_root=eph_root, extra_env=extra_env)
        if rc != 0:
            if fail(lines, f"osmp:探针脚本失格 probe_slice({label}) 执行失败 (exit={rc}): {(err or out).strip()[:300]} (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"
        raw_g, perr = _parse_json_output(out, fallback_file=g_out)
        norm_g, gerr = _validate_and_normalize_graph(raw_g, target_tree) if raw_g is not None else (None, perr)
        if norm_g is None:
            if fail(lines, f"osmp:探针脚本失格 probe_slice({label}) 输出非法: {gerr} (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"
        graphs[label] = norm_g

    cand_graph = graphs["cand"]
    py_tree_cache: dict[str, ast.AST | None] = {}
    diff_hunks, new_files = _parse_unified0_diff(
        repo, base_commit, rel_cdir=rel_cdir, py_tree_cache=py_tree_cache
    )

    cand_syms_by_file: dict[str, list[dict]] = {}
    sym_by_id: dict[str, dict] = {}
    for sym in cand_graph["symbols"]:
        cand_syms_by_file.setdefault(sym["file"], []).append(sym)
        sym_by_id[sym["id"]] = sym

    slicer_bad = 0
    substantive_hunks: list[dict] = []
    mutatable_hunks: list[dict] = []
    inline_spans_by_file: dict[str, list[tuple[int, int]]] = {}
    for rel_file in sorted(diff_hunks.keys()):
        if not _is_code_file(rel_file) or _is_test_file(rel_file):
            continue
        fpath_cand = repo / rel_file
        if fpath_cand.is_file():
            inline_spans = _detect_inline_test_spans(fpath_cand.read_text(encoding="utf-8", errors="replace"), rel_file)
            if inline_spans:
                inline_spans_by_file[rel_file] = inline_spans
        file_sub_hunks = [h for h in diff_hunks[rel_file] if h["substantive"]]
        if not file_sub_hunks:
            continue
        substantive_hunks.extend(file_sub_hunks)
        file_mut_hunks = [h for h in file_sub_hunks if h.get("mutatable", True)]
        mutatable_hunks.extend(file_mut_hunks)
        has_prod_hunk = any(not h.get("inline_test_only", False) for h in file_sub_hunks)
        if has_prod_hunk and not cand_syms_by_file.get(rel_file):
            hard_blocks.append({
                "id": f"HB-SLICER-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:SLICER_INCOMPLETE",
                "file": rel_file,
                "message": f"实质变更代码文件 {rel_file} 在 probe_slice 输出中无任何覆盖符号节点",
            })
            slicer_bad += fail(
                lines,
                f"osmp:切片探针漏扫 CALIBRATION_FAIL:SLICER_INCOMPLETE — 实质变更文件 {rel_file} 在 cand_graph 中无符号覆盖 (✗R46)",
                "osmp:切片探针漏扫",
            )

    if slicer_bad != 0:
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    topo_file_for_fe = repo / "openspec" / "topology.json"
    existing_topo_for_fe: dict = {}
    if topo_file_for_fe.is_file():
        try:
            loaded_t = json.loads(topo_file_for_fe.read_text(encoding="utf-8"))
            if isinstance(loaded_t, dict):
                existing_topo_for_fe = loaded_t
        except (OSError, ValueError):
            existing_topo_for_fe = {}
    plan_fes = list((plan.get("architecture") or {}).get("forbidden_edges") or [])
    merged_topo_for_fe = {
        "modules": list(existing_topo_for_fe.get("modules") or []),
        "forbidden_edges": [*(existing_topo_for_fe.get("forbidden_edges") or []), *plan_fes],
    }
    base_fe_viols = set(_check_topology_graph_violations(merged_topo_for_fe, plan, graphs["base"], []))
    cand_fe_viols = set(_check_topology_graph_violations(merged_topo_for_fe, plan, cand_graph, []))
    plan_only_viols = set(
        _check_topology_graph_violations(
            {"modules": merged_topo_for_fe["modules"], "forbidden_edges": plan_fes},
            plan,
            cand_graph,
            [],
        )
    )
    new_fe_viols = sorted((cand_fe_viols - base_fe_viols) | plan_only_viols)
    if new_fe_viols:
        for fe_v in new_fe_viols:
            hard_blocks.append({
                "id": f"HB-TOPO-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:FORBIDDEN_EDGE",
                "file": "openspec/topology.json",
                "message": f"候选代码触犯架构禁边: {fe_v}",
            })
            slicer_bad += fail(
                lines,
                f"osmp:存在未闭合反例 CALIBRATION_FAIL:FORBIDDEN_EDGE — 候选代码触犯架构禁边 {fe_v} (✗R48)",
                "osmp:存在未闭合反例",
            )
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"
    calibration["slicer_ok"] = True

    # 确定性集合裁决：changed_syms -> 反向传播(UNDECLARED_BLAST) & 正向未可达(ORPHAN_SYMBOL)
    changed_syms: list[dict] = []
    changed_sym_ids: set[str] = set()
    for sym in sorted(cand_graph["symbols"], key=lambda s: (s["file"], s["start_line"], s["id"])):
        if _is_test_file(sym["file"]) or sym["file"].startswith("openspec/"):
            continue
        if sym["file"] in new_files:
            changed_syms.append(sym)
            changed_sym_ids.add(sym["id"])
            continue
        for h in diff_hunks.get(sym["file"], []):
            if not h["substantive"]:
                continue
            if max(sym["start_line"], h["cand_start"]) <= min(sym["end_line"], h["cand_end"]):
                changed_syms.append(sym)
                changed_sym_ids.add(sym["id"])
                break

    # 反向影响图：callee -> caller ∪ 同 channel write -> read
    impact_adj: dict[str, list[tuple[str, str]]] = {}
    for caller, callee in cand_graph["call_edges"]:
        impact_adj.setdefault(callee, []).append((caller, "call"))
    rw_by_channel: dict[str, dict[str, list[str]]] = {}
    for rw in cand_graph["state_rw"]:
        rw_by_channel.setdefault(rw["channel"], {"read": [], "write": []})[rw["op"]].append(rw["symbol"])
    for channel in sorted(rw_by_channel.keys()):
        writers = sorted(set(rw_by_channel[channel]["write"]))
        readers = sorted(set(rw_by_channel[channel]["read"]))
        for w in writers:
            for r in readers:
                if w != r:
                    impact_adj.setdefault(w, []).append((r, f"state_rw:{channel}"))
    for k in impact_adj:
        impact_adj[k] = sorted(set(impact_adj[k]))

    declared_surface = _collect_declared_surface(plan)
    visited_chain: dict[str, list[tuple[str, str]]] = {}
    queue: deque[str] = deque()
    for sym in changed_syms:
        sid = sym["id"]
        visited_chain[sid] = [(sid, "changed")]
        queue.append(sid)

    while queue:
        cur = queue.popleft()
        cur_chain = visited_chain[cur]
        for nxt, edge_lbl in impact_adj.get(cur, []):
            if nxt not in visited_chain:
                visited_chain[nxt] = [*cur_chain, (nxt, edge_lbl)]
                queue.append(nxt)

    non_breaking_ports = _collect_non_breaking_port_symbols(plan)
    blasted_files_seen: set[str] = set()
    for sid in sorted(visited_chain.keys(), key=lambda x: (len(visited_chain[x]), x)):
        sym = sym_by_id.get(sid)
        if sym is None or _is_test_file(sym["file"]) or sym["file"].startswith("openspec/"):
            continue
        if _matches_whitelist(sym["file"], declared_surface):
            continue
        if sym["file"] in blasted_files_seen:
            continue
        chain = visited_chain[sid]
        # 仅当影响链全为 call 边且每一跨界被调符号都属于 breaking: false 公开端口时免报
        if non_breaking_ports and len(chain) >= 2 and all(lbl == "call" for _, lbl in chain[1:]):
            crossed_count = 0
            all_non_breaking = True
            for c_idx in range(1, len(chain)):
                prev_node = chain[c_idx - 1][0]
                curr_node = chain[c_idx][0]
                prev_sym = sym_by_id.get(prev_node)
                curr_sym = sym_by_id.get(curr_node)
                prev_file = prev_sym["file"] if prev_sym else (prev_node.split("::")[0] if "::" in prev_node else "")
                curr_file = curr_sym["file"] if curr_sym else (curr_node.split("::")[0] if "::" in curr_node else "")
                if not prev_file or not curr_file:
                    all_non_breaking = False
                    break
                if _matches_whitelist(prev_file, declared_surface) and not _matches_whitelist(curr_file, declared_surface):
                    crossed_count += 1
                    after_colons = prev_node.split("::")[-1]
                    short_sym = after_colons.split(".")[-1].split(":")[-1]
                    if not any(
                        _matches_whitelist(prev_file, [pref])
                        and (prev_node in syms or after_colons in syms or short_sym in syms)
                        for pref, syms in non_breaking_ports
                    ):
                        all_non_breaking = False
                        break
            if crossed_count > 0 and all_non_breaking:
                continue
        blasted_files_seen.add(sym["file"])
        chain_str = " -> ".join(
            f"{node} ({lbl})" if idx > 0 else node
            for idx, (node, lbl) in enumerate(chain)
        )
        trace_frames = [
            {
                "symbol": node,
                "edge": lbl,
                "file": sym_by_id[node]["file"] if node in sym_by_id else "",
                "line": sym_by_id[node]["start_line"] if node in sym_by_id else 1,
            }
            for node, lbl in chain
        ]
        first_frame_file = trace_frames[0]["file"] if trace_frames else ""
        last_frame_file = trace_frames[-1]["file"] if trace_frames else ""
        blast_law_target = (
            f"{last_frame_file} -> {first_frame_file}"
            if first_frame_file and last_frame_file and first_frame_file != last_frame_file
            else sym["file"]
        )
        counterexamples.append({
            "id": f"CE-BLAST-{len(counterexamples) + 1:03d}",
            "kind": "UNDECLARED_BLAST",
            "severity": "soft",
            "escalation": "engineering",
            "auto_disposition": "compatible_static_reachability",
            "default_waive_reason": "未触犯架构禁边且全量探针与构建全绿的静态波及，已自动归入工程附录台账",
            "default_law_kind": "topology_rule",
            "default_law_target": blast_law_target,
            "file": sym["file"],
            "line": sym["start_line"],
            "symbol": sid,
            "summary": f"未声明波及文件 {sym['file']}（影响链: {chain_str}）",
            "repro_input": chain_str,
            "trace_frames": trace_frames,
            "base_output": f"declared_surface: {', '.join(declared_surface) or '<none>'}",
            "cand_output": f"impacted_file: {sym['file']} via {chain_str}",
        })

    # 正向可达性：从非测试 entry_roots 出发，仅走生产符号调用边
    prod_sym_ids = {s["id"] for s in cand_graph["symbols"] if not _is_test_file(s["file"])}
    fwd_adj: dict[str, list[str]] = {}
    for caller, callee in cand_graph["call_edges"]:
        if caller in prod_sym_ids and callee in prod_sym_ids:
            fwd_adj.setdefault(caller, []).append(callee)
    prod_entry_roots = [
        r for r in cand_graph["entry_roots"]
        if (r in prod_sym_ids) or (r not in sym_by_id)
    ]
    reachable: set[str] = set()
    fq: deque[str] = deque()
    for r in prod_entry_roots:
        if r not in reachable:
            reachable.add(r)
            fq.append(r)
    while fq:
        cur = fq.popleft()
        for nxt in fwd_adj.get(cur, []):
            if nxt not in reachable:
                reachable.add(nxt)
                fq.append(nxt)

    declared_port_symbols = _collect_declared_port_symbols(plan)
    orphan_sym_spans: list[tuple[str, int, int]] = []
    for sym in changed_syms:
        sid = sym["id"]
        if sid in reachable:
            continue
        short_name = sid.split(".")[-1].split(":")[-1]
        is_declared_port = (sid in declared_port_symbols) or (short_name in declared_port_symbols)
        if is_declared_port:
            continue
        if (not sym.get("exported", False)) or bool(prod_entry_roots):
            orphan_sym_spans.append((sym["file"], int(sym["start_line"]), int(sym.get("end_line") or sym["start_line"])))
            counterexamples.append({
                "id": f"CE-ORPHAN-{len(counterexamples) + 1:03d}",
                "kind": "ORPHAN_SYMBOL",
                "severity": "soft",
                "escalation": "engineering",
                "auto_disposition": "engineering_hygiene_ledger",
                "default_waive_reason": "未接入主调用链的辅助符号，已自动归入工程卫生附录账本",
                "file": sym["file"],
                "line": sym["start_line"],
                "symbol": sid,
                "summary": f"生产孤岛符号 {sid} ({sym['file']}:{sym['start_line']}) 无法从生产 entry_roots 可达",
                "repro_input": f"entry_roots={prod_entry_roots}",
                "base_output": "expected: reachable from production entry_roots or declared port",
                "cand_output": f"unreachable symbol: {sid}",
            })

    # -----------------------------------------------------------------------
    # Calibrator 2: 双树症状红绿 + INVARIANT_DRIFT + STATE_FAULT_SEQ
    # -----------------------------------------------------------------------
    sym_script = _find_harness_script(dirs["harness"], "symptom_witness")
    sym_bad = 0
    sym_cand_elapsed = 0.0
    if sym_script is None:
        hard_blocks.append({
            "id": f"HB-SYMPTOM-{len(hard_blocks) + 1:03d}",
            "code": "CALIBRATION_FAIL:SYMPTOM_WITNESS",
            "file": "harness/symptom_witness",
            "message": "缺失 harness/symptom_witness 脚本",
        })
        sym_bad += fail(
            lines,
            "osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — 缺失 harness/symptom_witness (✗R46)",
            "osmp:双树症状未闭合",
        )
    else:
        rc_b, out_b, err_b = run_harness_script(sym_script, ["--repo", str(tree_base_proj)], cwd=tree_base_proj, eph_root=eph_root)
        t_sym_c0 = time.monotonic()
        rc_c, out_c, err_c = run_harness_script(sym_script, ["--repo", str(repo)], cwd=repo, eph_root=eph_root)
        sym_cand_elapsed = time.monotonic() - t_sym_c0
        comb_b = ((out_b or "") + (err_b or "")).strip()
        comb_c = ((out_c or "") + (err_c or "")).strip()
        if rc_b == 0 or not comb_b or rc_c != 0 or not comb_c:
            hard_blocks.append({
                "id": f"HB-SYMPTOM-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:SYMPTOM_WITNESS",
                "file": sym_script.name,
                "message": f"双树症状未闭合: base_exit={rc_b}(out={len(comb_b)}), cand_exit={rc_c}(out={len(comb_c)}); cand_tail={comb_c[-1500:]}",
            })
            sym_bad += fail(
                lines,
                f"osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — 必须满足 base 红且 cand 绿并均产出非空轨迹（base_exit={rc_b}, cand_exit={rc_c}） (✗R46)",
                "osmp:双树症状未闭合",
            )
    if sym_bad != 0:
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"
    calibration["symptom_ok"] = True

    trace_script = _find_harness_script(dirs["harness"], "probe_trace")
    if trace_script is None:
        if fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'probe_trace'} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    traces = {}
    for label, target_tree in (("base", tree_base_proj), ("cand", repo)):
        t_out = dirs["harness"] / "invariants.json"
        if t_out.is_file():
            t_out.unlink()
        rc, out, err = run_harness_script(trace_script, ["--repo", str(target_tree)], cwd=target_tree, eph_root=eph_root, extra_env=extra_env)
        if rc != 0:
            if fail(lines, f"osmp:探针脚本失格 probe_trace({label}) 执行失败 (exit={rc}): {(err or out).strip()[:300]} (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"
        raw_t, perr = _parse_json_output(out, fallback_file=t_out)
        if not isinstance(raw_t, dict):
            if fail(lines, f"osmp:探针脚本失格 probe_trace({label}) 输出非法 JSON: {perr} (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"
        cases = raw_t.get("executed_cases")
        if not isinstance(cases, int) or isinstance(cases, bool) or cases <= 0:
            if fail(lines, f"osmp:探针脚本失格 probe_trace({label}) executed_cases 必须为正整数（实际={cases}） (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"
        inv_list, inv_map, inv_err = _normalize_invariants(raw_t.get("invariants"))
        if inv_err:
            if fail(lines, f"osmp:探针脚本失格 probe_trace({label}) invariants 非法: {inv_err} (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"
        traces[label] = {"executed_cases": cases, "invariants": inv_list, "invariants_by_id": inv_map}

    calibration["trace_cases_base"] = traces["base"]["executed_cases"]
    calibration["trace_cases_cand"] = traces["cand"]["executed_cases"]

    expected_breaks = _extract_expected_breaks(plan)
    base_invs = traces["base"]["invariants_by_id"]
    cand_invs = traces["cand"]["invariants_by_id"]
    for inv_id in sorted(base_invs.keys()):
        if inv_id in expected_breaks:
            continue
        b_item = base_invs[inv_id]
        if not b_item.get("holds", True):
            continue
        c_item = cand_invs.get(inv_id)
        drifted = (
            c_item is None
            or c_item.get("holds") is False
            or ("value" in b_item and "value" in c_item and b_item["value"] != c_item["value"])
        )
        if drifted:
            src_item = c_item if c_item is not None else b_item
            sample_in = src_item.get("sample_input", b_item.get("sample_input", b_item.get("input", "")))
            base_out = b_item.get("output", b_item.get("value", b_item.get("holds")))
            cand_out = c_item.get("output", c_item.get("value", c_item.get("holds"))) if c_item is not None else "<MISSING>"
            inv_rel_f = _normalize_repo_rel(src_item.get("file", ""), repo)
            inv_line_no = int(src_item.get("line", 1) or 1)
            inv_esc = (
                "human"
                if str(src_item.get("escalation") or b_item.get("escalation") or "").strip().lower() == "human"
                else "agent_repair"
            )
            counterexamples.append({
                "id": f"CE-INV-{len(counterexamples) + 1:03d}",
                "kind": "INVARIANT_DRIFT",
                "severity": "soft",
                "escalation": inv_esc,
                "default_waive_reason": "确认该行为演进符合本轮设计预期，予以放行",
                "default_law_kind": "entry_assertion",
                "default_law_target": _derive_symbol_law_target(inv_rel_f, inv_line_no, cand_syms_by_file),
                "invariant_id": inv_id,
                "file": inv_rel_f,
                "line": inv_line_no,
                "summary": f"动态不变量 {inv_id} 在候选树破除或发生未声明漂移",
                "repro_input": sample_in if isinstance(sample_in, str) else json.dumps(sample_in, ensure_ascii=False),
                "sample_input": sample_in,
                "base_output": base_out,
                "cand_output": cand_out,
            })

    t_pbt_c0 = time.monotonic()
    pbt_step2_timeout = max(120, int(math.ceil(sym_cand_elapsed * 4.0 + 60.0)))
    pbt_data, _, pbt_err = _run_blind_pbt(
        pbt_script, tree_base_proj, repo, eph_root, dirs["harness"], timeout=pbt_step2_timeout
    )
    pbt_cand_elapsed = time.monotonic() - t_pbt_c0
    if pbt_data is None:
        if fail(lines, f"osmp:探针脚本失格 {pbt_err} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    calibration["pbt_cases"] = pbt_data["executed_cases"]
    baseline_pbt_count = len(pbt_data["findings"])
    for fnd in pbt_data["findings"]:
        if not isinstance(fnd, dict):
            fnd = {"summary": str(fnd)}
        repro = fnd.get("repro_input", fnd.get("shrunk_sequence", fnd.get("sequence", fnd.get("input", ""))))
        repro_text = repro if isinstance(repro, str) else json.dumps(repro, ensure_ascii=False)
        rel_f = _normalize_repo_rel(fnd.get("file", ""), repo)
        line_no = int(fnd.get("line", 1) or 1)
        summary_text = str(fnd.get("summary") or fnd.get("message") or "盲对抗 PBT/状态机差分发现反例")
        is_eng_pbt = str(fnd.get("escalation") or "").strip().lower() == "engineering"
        if not is_eng_pbt and _norm_rel(str(fnd.get("file") or "")) == ".gitignore":
            raw_targets = f"{repro_text}\n{summary_text}"
            for tok in re.findall(r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)(?![A-Za-z0-9_./-])", raw_targets):
                cand = tok[2:] if tok.startswith("./") else tok
                if not cand or cand.startswith("-") or cand == ".gitignore" or cand.endswith("/.gitignore") or ".." in cand.split("/"):
                    continue
                probe_paths = [f".osmp/archify/{cand}", cand] if "/" not in cand else [cand]
                for probe in probe_paths:
                    chk = subprocess.run(
                        ["git", "-C", str(repo), "check-ignore", "-q", "--", probe],
                        capture_output=True,
                    )
                    if chk.returncode == 0:
                        is_eng_pbt = True
                        break
                if is_eng_pbt:
                    break
        ce_item = {
            "id": f"CE-PBT-{len(counterexamples) + 1:03d}",
            "kind": "STATE_FAULT_SEQ",
            "severity": "soft",
            "file": rel_f,
            "line": line_no,
            "summary": summary_text,
            "repro_input": repro_text,
            "base_output": fnd.get("base_output", ""),
            "cand_output": fnd.get("cand_output", ""),
        }
        if is_eng_pbt:
            ce_item.update({
                "escalation": "engineering",
                "auto_disposition": "config_glob_covered",
                "default_waive_reason": "版本忽略通配规则已实际覆盖目标编译态产物，已自动闭环",
            })
        else:
            pbt_esc = "human" if str(fnd.get("escalation") or "").strip().lower() == "human" else "agent_repair"
            ce_item.update({
                "escalation": pbt_esc,
                "default_waive_reason": "确认当前业务边界表现符合本轮设计预期，予以放行",
                "default_law_kind": "entry_assertion",
                "default_law_target": _derive_symbol_law_target(rel_f, line_no, cand_syms_by_file),
            })
        counterexamples.append(ce_item)

    eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
    eff_policy = _resolve_effective_policy(plan, eff_cs, repo)
    policy_fp = _compute_policy_fingerprint(eff_policy)
    req_scenarios, ok_scenarios, scenario_issues = _verify_blind_scenarios(plan, eff_cs, pbt_data, cand_graph=cand_graph)
    calibration["required_scenarios"] = req_scenarios
    calibration["verified_scenarios"] = ok_scenarios
    calibration["blind_scenarios_ok"] = (len(scenario_issues) == 0)
    for s_issue in scenario_issues:
        s_id = str(s_issue.get("scenario_id") or "")
        s_reason = str(s_issue.get("reason") or "")
        subkind = (
            "CROSS_ENTRY_INCONSISTENT"
            if ("不一致" in s_reason or "多入口" in s_reason or "entry_observations" in s_reason)
            else "SCENARIO_MISSING_OR_INVALID"
        )
        counterexamples.append({
            "id": f"CE-SCN-{len(counterexamples) + 1:03d}",
            "kind": "BLIND_SCENARIO_GAP",
            "subkind": subkind,
            "severity": "blocking",
            "escalation": "agent_repair",
            "scenario_id": s_id,
            "file": "harness/blind_pbt",
            "line": 1,
            "summary": f"[{subkind}] 盲审场景 {s_id}: {s_reason}",
            "repro_input": s_id,
            "base_output": f"expected: valid execution observation for scenario {s_id}",
            "cand_output": s_reason,
        })

    # -----------------------------------------------------------------------
    # Calibrator 3: Diff 域 AST 变异击杀（在 tree-scratch 上执行）
    # -----------------------------------------------------------------------
    mutator_script = _find_harness_script(dirs["harness"], "diff_mutator")
    if mutator_script is None:
        if fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'diff_mutator'} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    is_mut_fake, mut_fake_reason = _is_fake_noop_script(mutator_script)
    if is_mut_fake:
        if fail(lines, f"osmp:探针脚本失格 diff_mutator 为假脚本: {mut_fake_reason} (✗R46)", "osmp:探针脚本失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    sync_ok, sync_err, cand_snapshot = _sync_cand_to_scratch(repo, dirs["tree_scratch"], base_commit, rel_cdir)
    tree_scratch_proj = _worktree_project_root(dirs["tree_scratch"], repo)
    if not sync_ok:
        hard_blocks.append({
            "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
            "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
            "file": "tree-scratch",
            "message": f"无法同步 tree-scratch: {sync_err}",
        })
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        if fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 无法同步 tree-scratch: {sync_err} (✗R46)", "osmp:变异探针失格") != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    verify_entries = _collect_proven_verify_entries(dirs["harness"], proven_orders)
    verify_scripts = [
        e["script"]
        for e in sorted(verify_entries, key=lambda e: (float(e.get("elapsed_sec", 5.0)), e["script"].name))
    ]
    missing_proven_orders = _find_missing_proven_verify_orders(dirs["harness"], proven_orders)
    calibration["missing_proven_verifiers"] = len(missing_proven_orders)
    fallback_pkg_by_file: dict[str, tuple[str, list[str], str]] = {}
    allow_fallback_pkg = os.environ.get("OSMP_SYNTH_FALLBACK_PKG_TEST", "").strip() != "0"
    if missing_proven_orders and allow_fallback_pkg:
        covered_touch_files: set[str] = set()
        for ve in verify_entries:
            for t in ve.get("touches") or ():
                covered_touch_files.add(_norm_rel(str(t)))
        missing_files: list[str] = []
        for _wo_id, touches in missing_proven_orders:
            for t in touches:
                nt = _norm_rel(t)
                if nt and nt not in covered_touch_files and nt not in missing_files:
                    missing_files.append(nt)
        validated_pkg_specs: dict[str, tuple[str, list[str], str] | None] = {}
        go_mod_cache: dict[Path, dict] = {}
        for mf in missing_files:
            if Path(mf).suffix.lower() == ".go":
                fb_spec = _discover_fallback_pkg_test_for_file(tree_scratch_proj, mf, _go_mod_cache=go_mod_cache)
            else:
                fb_spec = _discover_fallback_pkg_test_for_file(tree_scratch_proj, mf)
            if fb_spec is None:
                continue
            fb_tag, fb_argv, fb_cwd_rel = fb_spec
            if fb_tag not in validated_pkg_specs:
                fb_cwd = tree_scratch_proj if fb_cwd_rel in ("", ".") else (tree_scratch_proj / fb_cwd_rel)
                resolved_fb: tuple[str, list[str], str] | None = None
                try:
                    fb_proc = subprocess.run(
                        fb_argv,
                        cwd=str(fb_cwd),
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        env=sandbox_env(eph_root),
                    )
                    if fb_proc.returncode == 0 and not _is_go_no_test_files_only(fb_argv, fb_proc.stdout):
                        resolved_fb = fb_spec
                except (subprocess.TimeoutExpired, OSError):
                    resolved_fb = None
                if (
                    resolved_fb is None
                    and len(fb_argv) > 4
                    and fb_argv[0] == "go"
                    and fb_argv[1] == "test"
                ):
                    prefix = list(fb_argv[:3])
                    pkg_args = list(fb_argv[3:])
                    green_pkgs: list[str] = []
                    for pa in pkg_args:
                        single_argv = [*prefix, pa]
                        try:
                            sp_proc = subprocess.run(
                                single_argv,
                                cwd=str(fb_cwd),
                                stdin=subprocess.DEVNULL,
                                capture_output=True,
                                text=True,
                                timeout=60,
                                env=sandbox_env(eph_root),
                            )
                            if sp_proc.returncode == 0 and not _is_go_no_test_files_only(single_argv, sp_proc.stdout):
                                green_pkgs.append(pa)
                        except (subprocess.TimeoutExpired, OSError):
                            continue
                    if green_pkgs:
                        green_tag = f"fallback_pkg:go:{fb_cwd_rel}:{','.join(green_pkgs)}"
                        resolved_fb = (green_tag, [*prefix, *green_pkgs], fb_cwd_rel)
                validated_pkg_specs[fb_tag] = resolved_fb
            chosen_fb = validated_pkg_specs.get(fb_tag)
            if chosen_fb is not None:
                fallback_pkg_by_file[mf] = chosen_fb
        if fallback_pkg_by_file:
            calibration["fallback_pkg_tests"] = sorted({v[0] for v in fallback_pkg_by_file.values()})

    prebuild_script = _find_harness_script(dirs["harness"], "mutant_prebuild")
    if prebuild_script is not None:
        is_pb_fake, pb_fake_reason = _is_fake_noop_script(prebuild_script)
        if is_pb_fake:
            if fail(lines, f"osmp:探针脚本失格 mutant_prebuild 为假脚本: {pb_fake_reason} (✗R46)", "osmp:探针脚本失格") != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
            return 0, lines, "\n".join(lines) + "\n"

    hygiene_bad = 0
    for h_sp, h_is_v in [
        *[(vs, True) for vs in verify_scripts],
        *([(sym_script, False)] if sym_script is not None else []),
        *([(pbt_script, False)] if pbt_script is not None else []),
        *([(prebuild_script, False)] if prebuild_script is not None else []),
    ]:
        h_errs, _h_warns = _lint_harness_script_hygiene(h_sp, is_verify_script=h_is_v)
        for he in h_errs:
            hard_blocks.append({
                "id": f"HB-HARNESS-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:HARNESS_HYGIENE",
                "file": h_sp.name,
                "message": he,
            })
            hygiene_bad += fail(lines, f"osmp:探针脚本失格 {he} (✗R46)", "osmp:探针脚本失格")
    if hygiene_bad != 0:
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    # Step 3a: 未变异 tree-scratch 全套验证先验全绿，同时记录各脚本真实基线耗时供 Step 3d 成本排序与动态超时
    base_script_timings: dict[str, float] = {}
    for entry in verify_entries:
        base_script_timings[entry["script"].name] = float(entry.get("elapsed_sec", 5.0))
    base_suite_elapsed_sec = 0.0
    control_passed_verifiers: set[str] | None = None
    base_control_detail: dict = {"mode": "control"}
    host_cpu_count = max(1, os.cpu_count() or 4)
    warmup_jobs = _compute_per_worker_build_jobs(host_cpu_count, 1)
    warmup_env = {
        "OSMP_BUILD_JOBS": str(warmup_jobs),
        "CARGO_BUILD_JOBS": str(warmup_jobs),
        "CMAKE_BUILD_PARALLEL_LEVEL": str(warmup_jobs),
    }
    if sym_script is not None:
        baseline_cache_path = _synth_baseline_cache_path(eph_root)
        baseline_fp = _compute_synth_baseline_fingerprint(
            base_commit=base_commit,
            plan_sha=plan_sha,
            cand_sha=cand_sha,
            sym_script=sym_script,
            pbt_script=pbt_script,
            prebuild_script=prebuild_script,
            verify_scripts=verify_scripts,
            baseline_pbt_count=baseline_pbt_count,
            proven_orders=proven_orders,
        )
        required_base_scripts = {
            sym_script.name,
            pbt_script.name,
            *(Path(vs).name for vs in verify_scripts),
            *({prebuild_script.name} if (prebuild_script is not None and prebuild_script.is_file()) else set()),
        }
        baseline_cache_hit = False
        disable_baseline_cache = os.environ.get("OSMP_DISABLE_BASELINE_CACHE") == "1"
        if not disable_baseline_cache and baseline_cache_path.is_file():
            try:
                cached_base = json.loads(baseline_cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cached_base = None
            if (
                isinstance(cached_base, dict)
                and cached_base.get("schema_version") == SYNTH_BASELINE_CACHE_SCHEMA
                and cached_base.get("fingerprint") == baseline_fp
                and cached_base.get("passed") is True
                and isinstance(cached_base.get("script_timings"), dict)
                and isinstance(cached_base.get("passed_verifiers"), list)
                and all(isinstance(v, str) for v in cached_base["passed_verifiers"])
                and required_base_scripts.issubset(set(cached_base["passed_verifiers"]))
            ):
                parsed_timings: dict[str, float] = {}
                timings_valid = True
                for tk, tv in cached_base["script_timings"].items():
                    if not isinstance(tk, str):
                        timings_valid = False
                        break
                    try:
                        fv = float(tv)
                    except (TypeError, ValueError):
                        timings_valid = False
                        break
                    if not math.isfinite(fv) or fv < 0.0:
                        timings_valid = False
                        break
                    parsed_timings[tk] = fv
                if timings_valid:
                    baseline_cache_hit = True
                    base_suite_ok = True
                    base_suite_reason = ""
                    base_script_timings.update(parsed_timings)
                    control_passed_verifiers = set(cached_base["passed_verifiers"])
                    base_suite_elapsed_sec = 0.0
                    print(f"SYNTH_PROGRESS phase=baseline_cached fp={baseline_fp[:12]}", flush=True)

        if not baseline_cache_hit:
            step3a_timeout = max(120, int(math.ceil(max(sym_cand_elapsed, pbt_cand_elapsed) * 3.0 + 30.0)))
            t_base_suite0 = time.monotonic()
            base_suite_ok, base_suite_reason = _run_mutation_suite_on_scratch(
                tree_scratch_proj, tree_base_proj, eph_root, dirs["harness"],
                sym_script, verify_scripts, pbt_script, baseline_pbt_count,
                timeout=step3a_timeout,
                timings_out=base_script_timings,
                detail_out=base_control_detail,
                extra_env=warmup_env,
                prebuild_script=prebuild_script,
                low_priority=True,
            )
            base_suite_elapsed_sec = round(time.monotonic() - t_base_suite0, 3)
            control_passed_verifiers = set(base_control_detail.get("passed_verifiers") or [])
            if base_suite_ok:
                _atomic_write_json(
                    baseline_cache_path,
                    {
                        "schema_version": SYNTH_BASELINE_CACHE_SCHEMA,
                        "fingerprint": baseline_fp,
                        "passed": True,
                        "script_timings": {str(k): float(v) for k, v in sorted(base_script_timings.items())},
                        "passed_verifiers": sorted(control_passed_verifiers),
                        "recorded_at": _utc_now(),
                    },
                )
            elif baseline_cache_path.is_file():
                try:
                    stale_base = json.loads(baseline_cache_path.read_text(encoding="utf-8"))
                    if isinstance(stale_base, dict) and stale_base.get("fingerprint") == baseline_fp:
                        baseline_cache_path.unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass

        calibration["baseline_cache_hit"] = baseline_cache_hit
        calibration["baseline_fingerprint"] = baseline_fp[:12]
        if not base_suite_ok:
            ctrl_verdict = str(base_control_detail.get("verdict") or "UNRELATED_ERROR")
            ctrl_code = (
                f"CALIBRATION_FAIL:{ctrl_verdict}"
                if ctrl_verdict in _VALID_MUTANT_VERDICTS
                else "CALIBRATION_FAIL:MUTATOR_FAKE"
            )
            flaky_hint = ""
            if re.search(
                r"(?:ParseIntError|ConnectionRefused|ECONNREFUSED|exit=-15|SIGTERM|BrokenPipe|Address already in use|kind:\s*Empty)",
                base_suite_reason or "",
                re.IGNORECASE,
            ):
                flaky_hint = (
                    " [FLAKY_TEST_HINT: 疑似并发测试竞态——请确保 PID/状态文件采用 tmp+os.replace 原子写，"
                    "发 SIGTERM/请求前等待明确就绪屏障而非固定 sleep，并给异步/HTTP 辅助调用加内部硬超时]"
                )
            hard_blocks.append({
                "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                "code": ctrl_code,
                "verdict": ctrl_verdict,
                "file": "tree-scratch",
                "message": f"未变异 tree-scratch 验证套件未通过 ({ctrl_verdict}): {base_suite_reason}{flaky_hint}",
            })
            _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
            if fail(
                lines,
                f"osmp:变异探针失格 {ctrl_code} — 未变异 tree-scratch 验证套件失败 ({ctrl_verdict}): {base_suite_reason}{flaky_hint} (✗R46)",
                "osmp:变异探针失格",
            ) != 0:
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"

    # Step 3b: 清空 mutants/ 并执行 diff_mutator
    if dirs["mutants"].exists():
        shutil.rmtree(dirs["mutants"])
    dirs["mutants"].mkdir(parents=True, exist_ok=True)
    m_rc, m_out, m_err = run_harness_script(
        mutator_script,
        ["--base", str(tree_base_proj), "--cand", str(tree_scratch_proj), "--out", str(dirs["mutants"])],
        cwd=tree_scratch_proj,
        eph_root=eph_root,
    )
    if m_rc != 0:
        hard_blocks.append({
            "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
            "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
            "file": mutator_script.name,
            "message": f"diff_mutator 执行失败 (exit={m_rc}): {(m_err or m_out).strip()[:300]}",
        })
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        if fail(
            lines,
            f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — diff_mutator 执行失败 (exit={m_rc}) (✗R46)",
            "osmp:变异探针失格",
        ) != 0:
            record_attempt(cdir, "synth", False, "; ".join(lines))
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    # Step 3c: 校验 manifest.json 与每份 .patch 的行界、可应用性与去注释 SHA256 真变更
    manifest_file = dirs["mutants"] / "manifest.json"
    mut_bad = 0
    raw_mutants = None
    if not manifest_file.is_file():
        hard_blocks.append({
            "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
            "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
            "file": "mutants/manifest.json",
            "message": "diff_mutator 未生成 manifest.json",
        })
        mut_bad += fail(lines, "osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 缺失 mutants/manifest.json (✗R46)", "osmp:变异探针失格")
    else:
        try:
            loaded_m = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(loaded_m, dict) and isinstance(loaded_m.get("mutants"), list):
                raw_mutants = loaded_m["mutants"]
            elif isinstance(loaded_m, list):
                raw_mutants = loaded_m
            else:
                raise ValueError("manifest 须为数组或含 mutants 数组的对象")
        except (OSError, ValueError) as exc:
            hard_blocks.append({
                "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                "file": "mutants/manifest.json",
                "message": f"manifest.json 非法: {exc}",
            })
            mut_bad += fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — manifest.json 解析失败: {exc} (✗R46)", "osmp:变异探针失格")

    req_branches = _extract_production_diff_branches(
        repo,
        mutatable_hunks,
        inline_test_spans_by_file=inline_spans_by_file,
        py_tree_cache=py_tree_cache,
    )
    validated_mutants: list[dict] = []
    invalid_mutants_pre: list[dict] = []
    covered_hunk_indices: set[int] = set()
    pruned_redundant_count = 0
    sanitized_unbound_assertions = 0
    if raw_mutants is not None:
        verifier_assertion_corpus = _build_verifier_assertion_corpus(
            tree_scratch_proj, verify_scripts, sym_script=sym_script, pbt_script=pbt_script
        )
        if mutatable_hunks and not raw_mutants:
            hard_blocks.append({
                "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                "file": "mutants/manifest.json",
                "message": "存在实质可执行代码 Diff Hunk 但 mutants 列表为空",
            })
            mut_bad += fail(lines, "osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 存在实质代码 Diff 但未产出任何变异体 (✗R46)", "osmp:变异探针失格")

        _pref_proc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--show-prefix"],
            capture_output=True, text=True,
        )
        _git_prefix = _pref_proc.stdout.strip().strip("/") if _pref_proc.returncode == 0 else ""
        _git_apply_dir_args = [f"--directory={_git_prefix}"] if _git_prefix else []
        orig_file_cache: dict[str, tuple[bytes, str]] = {}
        mutatable_ranges_by_file: dict[str, list[tuple[int, int]]] = {}
        for mh in mutatable_hunks:
            mutatable_ranges_by_file.setdefault(mh["file"], []).append((mh["cand_start"], mh["cand_end"]))

        staged_pre_items: list[dict] = []
        items_by_file: dict[str, list[tuple[int, str, bool]]] = {}

        for idx, m in enumerate(raw_mutants):
            if not isinstance(m, dict):
                mut_bad += fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — manifest[{idx}] 必须为对象 (✗R46)", "osmp:变异探针失格")
                continue
            mid = str(m.get("id") or f"m{idx + 1:03d}").strip()
            mfile = _normalize_repo_rel(m.get("file", ""), repo)
            patch_ref = str(m.get("patch") or "").strip()
            patch_path = Path(patch_ref) if Path(patch_ref).is_absolute() else (dirs["mutants"] / patch_ref)
            if not mfile or not patch_ref or not patch_path.is_file():
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": mfile or patch_ref,
                    "message": f"变异体 {mid} 缺少有效 file 或补丁文件 {patch_ref}",
                })
                mut_bad += fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 缺少补丁文件 {patch_ref} (✗R46)", "osmp:变异探针失格")
                continue

            patch_text = patch_path.read_text(encoding="utf-8", errors="replace")
            if not patch_text.strip():
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": mfile,
                    "message": f"变异体 {mid} 补丁文件为空",
                })
                mut_bad += fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 补丁内容为空 (✗R46)", "osmp:变异探针失格")
                continue

            touched_map, is_zero_ctx = _parse_patch_touched_lines(patch_text)
            if not touched_map or set(touched_map.keys()) != {mfile}:
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": mfile,
                    "message": f"变异体 {mid} 补丁目标文件 {sorted(touched_map.keys())} 与声明 {mfile} 不一致",
                })
                mut_bad += fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 补丁文件目标不匹配 {mfile} (✗R46)", "osmp:变异探针失格")
                continue

            touched_lines = sorted(touched_map[mfile])
            if not _is_code_file(mfile) or _is_test_file(mfile):
                invalid_mutants_pre.append({
                    "id": mid,
                    "file": mfile,
                    "line": touched_lines[0] if touched_lines else 1,
                    "verdict": "NON_PRODUCTION_TARGET",
                    "reason": f"变异体 {mid} 目标 {mfile} 非生产代码文件",
                })
                continue

            file_inline_spans = inline_spans_by_file.get(mfile, [])
            if file_inline_spans and _all_lines_in_spans(touched_lines, file_inline_spans):
                invalid_mutants_pre.append({
                    "id": mid,
                    "file": mfile,
                    "line": touched_lines[0] if touched_lines else 1,
                    "verdict": "NON_PRODUCTION_TARGET",
                    "reason": f"变异体 {mid} 位于文件内联测试块中 ({mfile}:{touched_lines[0]})",
                })
                continue

            file_diff_ranges = [
                (h["cand_start"], h["cand_end"])
                for h in diff_hunks.get(mfile, [])
                if h["substantive"]
            ]
            out_of_range = [
                ln for ln in touched_lines
                if not any(s <= ln <= e for s, e in file_diff_ranges)
            ]
            if not file_diff_ranges or out_of_range:
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": mfile,
                    "message": f"变异体 {mid} 触及行号 {out_of_range} 超出 Diff 新增/修改区间 {file_diff_ranges}",
                })
                mut_bad += fail(
                    lines,
                    f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 修改行 {out_of_range} 越出 Diff 区间 (✗R46)",
                    "osmp:变异探针失格",
                )
                continue

            file_mut_ranges = mutatable_ranges_by_file.get(mfile, [])
            if not any(any(s <= ln <= e for s, e in file_mut_ranges) for ln in touched_lines):
                invalid_mutants_pre.append({
                    "id": mid,
                    "file": mfile,
                    "line": touched_lines[0] if touched_lines else 1,
                    "verdict": "NON_PRODUCTION_TARGET",
                    "reason": f"变异体 {mid} 仅触及非可执行导入/属性/纯类型声明块 ({mfile}:{touched_lines[0]})",
                })
                continue

            if mfile not in orig_file_cache:
                target_fp0 = tree_scratch_proj / mfile
                ob0 = target_fp0.read_bytes() if target_fp0.is_file() else b""
                orig_file_cache[mfile] = (ob0, _normalized_code_sha256(ob0, mfile))

            raw_exp_assert = str(m.get("expected_assertion") or "").strip()
            san_exp_assert, was_sanitized = _sanitize_mutant_expected_assertion(
                raw_exp_assert, verifier_assertion_corpus
            )
            if was_sanitized:
                sanitized_unbound_assertions += 1

            stage_idx = len(staged_pre_items)
            staged_pre_items.append({
                "mid": mid,
                "mfile": mfile,
                "touched_lines": touched_lines,
                "is_zero_ctx": is_zero_ctx,
                "patch_path": patch_path,
                "patch_text": patch_text,
                "expected_assertion": san_exp_assert,
            })
            items_by_file.setdefault(mfile, []).append((stage_idx, patch_text, is_zero_ctx))

        pre_mem_results = _prevalidate_mutants_in_memory_parallel(items_by_file, orig_file_cache)

        for stage_idx, item in enumerate(staged_pre_items):
            mid = item["mid"]
            mfile = item["mfile"]
            touched_lines = item["touched_lines"]
            is_zero_ctx = item["is_zero_ctx"]
            patch_path = item["patch_path"]
            patch_text = item["patch_text"]
            orig_bytes, before_norm = orig_file_cache[mfile]

            mem_ok, use_unidiff_zero, norm_changed, pre_syn_ok, pre_syn_err = pre_mem_results.get(
                stage_idx, (False, False, False, True, "")
            )
            if not mem_ok:
                _m_dir_args = _git_apply_dir_args if (_git_prefix and not mfile.startswith(_git_prefix + "/")) else []
                apply_flags = ["git", "-C", str(tree_scratch_proj), "apply", *_m_dir_args]
                check_proc = subprocess.run([*apply_flags, "--check", str(patch_path)], capture_output=True, text=True)
                use_unidiff_zero = False
                if check_proc.returncode != 0 and is_zero_ctx:
                    z_proc = subprocess.run([*apply_flags, "--unidiff-zero", "--check", str(patch_path)], capture_output=True, text=True)
                    if z_proc.returncode == 0:
                        check_proc = z_proc
                        use_unidiff_zero = True
                if check_proc.returncode != 0:
                    invalid_mutants_pre.append({
                        "id": mid,
                        "file": mfile,
                        "line": touched_lines[0],
                        "verdict": "APPLY_FAILED",
                        "reason": f"git apply --check 失败: {(check_proc.stderr or check_proc.stdout).strip()[:200]}",
                    })
                    continue

                target_fp = tree_scratch_proj / mfile
                apply_cmd = [*apply_flags, *(["--unidiff-zero"] if use_unidiff_zero else []), str(patch_path)]
                try:
                    app_proc = subprocess.run(apply_cmd, capture_output=True, text=True)
                    if app_proc.returncode != 0:
                        invalid_mutants_pre.append({
                            "id": mid,
                            "file": mfile,
                            "line": touched_lines[0],
                            "verdict": "APPLY_FAILED",
                            "reason": f"git apply 失败: {(app_proc.stderr or app_proc.stdout).strip()[:200]}",
                        })
                        continue
                    after_bytes = target_fp.read_bytes() if target_fp.is_file() else b""
                    after_norm = _normalized_code_sha256(after_bytes, mfile)
                    norm_changed = (before_norm != after_norm)
                    pre_syn_ok, pre_syn_err = _check_mutated_file_syntax(target_fp, mfile)
                finally:
                    _restore_scratch_files(tree_scratch_proj, [mfile], cand_snapshot, tree_base_proj)

            if not norm_changed:
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": mfile,
                    "message": f"变异体 {mid} 应用后去注释与归一化空白 SHA256 未改变（疑似空补丁或纯注释/空白假变异）",
                })
                mut_bad += fail(
                    lines,
                    f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 为空/注释/空白假变异 (✗R46)",
                    "osmp:变异探针失格",
                )
                continue

            for h_idx, shunk in enumerate(mutatable_hunks):
                if shunk["file"] == mfile and any(shunk["cand_start"] <= ln <= shunk["cand_end"] for ln in touched_lines):
                    covered_hunk_indices.add(h_idx)

            validated_mutants.append({
                "id": mid,
                "file": mfile,
                "line": touched_lines[0],
                "touched_lines": touched_lines,
                "expected_assertion": item["expected_assertion"],
                "pre_syn_ok": pre_syn_ok,
                "pre_syn_err": pre_syn_err,
                "patch_path": patch_path,
                "patch_text": patch_text,
                "use_unidiff_zero": use_unidiff_zero,
            })

        pre_invalid_tags = ", ".join(sorted({it["verdict"] for it in invalid_mutants_pre}))
        for h_idx, shunk in enumerate(mutatable_hunks):
            if h_idx not in covered_hunk_indices:
                suffix = f" (invalid={pre_invalid_tags})" if pre_invalid_tags else ""
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": shunk["file"],
                    "message": f"实质代码 Diff Hunk {shunk['file']}:{shunk['cand_start']}-{shunk['cand_end']} 缺少可应用非伪变异体覆盖{suffix}",
                })
                mut_bad += fail(
                    lines,
                    f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — Diff Hunk {shunk['file']}:{shunk['cand_start']}-{shunk['cand_end']} 未被任何可应用生产变异体覆盖{suffix} (✗R46)",
                    "osmp:变异探针失格",
                )

    if mut_bad != 0:
        if invalid_mutants_pre:
            pre_counts: dict[str, int] = {}
            for it in invalid_mutants_pre:
                pre_counts[it["verdict"]] = pre_counts.get(it["verdict"], 0) + 1
            calibration["verdict_counts"] = pre_counts
            calibration["invalid_mutants"] = invalid_mutants_pre
            calibration["mutants_invalid"] = len(invalid_mutants_pre)
            calibration["mutants_valid"] = 0
            calibration["mutants_total"] = len(validated_mutants) + len(invalid_mutants_pre)
            calibration["mutants_killed"] = 0
            calibration["mutants_survived"] = 0
            calibration["mutation_kill_rate"] = 0.0
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    # Step 3d: 静态非计分等价变异分流 + 分层封顶 + 资源感知自适应并发 + 增量断点续跑
    equiv_skipped_mutants: list[dict] = []
    active_validated_mutants: list[dict] = []
    for _vm in validated_mutants:
        _eq_info = _assess_mutant_signal_and_equivalence(str(_vm.get("patch_text") or ""), rel_file=str(_vm.get("file") or ""))
        if _eq_info.get("non_scorable_equivalent"):
            equiv_skipped_mutants.append(_vm)
        else:
            active_validated_mutants.append(_vm)
    validated_mutants = active_validated_mutants
    calibration["mutants_equivalent_skipped"] = len(equiv_skipped_mutants)

    stratified_capped_count = 0
    if full_mutants:
        pruned_redundant_count = 0
    else:
        strat_cap, strat_cap_explicit = _resolve_stratified_mutant_cap()
        if strat_cap_explicit or len(validated_mutants) > strat_cap:
            validated_mutants, stratified_capped_count = _apply_stratified_mutant_cap(
                validated_mutants,
                req_branches,
                mutatable_hunks,
                eff_policy["critical_ports"],
                plan,
                cand_syms_by_file,
                cap=strat_cap,
            )
        else:
            max_per_unit = _resolve_max_mutants_per_branch(len(validated_mutants))
            if max_per_unit > 0:
                validated_mutants, pruned_redundant_count = _prune_redundant_branch_mutants(
                    validated_mutants,
                    req_branches,
                    mutatable_hunks,
                    eff_policy["critical_ports"],
                    plan,
                    cand_syms_by_file,
                    max_per_unit=max_per_unit,
                )
    calibration["mutants_pruned_redundant"] = pruned_redundant_count
    calibration["mutants_stratified_capped"] = stratified_capped_count
    calibration["mutants_total"] = len(validated_mutants)
    calibration["sanitized_unbound_expected_assertions"] = sanitized_unbound_assertions
    print(
        f"SYNTH_PROGRESS phase=sanitize_assertions sanitized={sanitized_unbound_assertions}",
        flush=True,
    )

    synth_go_mod_cache: dict[Path, dict] = {}

    pkg_dag = _discover_workspace_package_dag(tree_scratch_proj, plan=plan)
    file_to_pkg = pkg_dag["file_to_pkg"]
    pkg_leaf_rank = pkg_dag["pkg_leaf_rank"]
    pkg_info_map = pkg_dag["packages"]

    def _speed_bucket(sec: float) -> int:
        if sec < 1.0:
            return 0
        if sec < 5.0:
            return 1
        if sec < 15.0:
            return 2
        return 3

    fastest_matched_by_file: dict[str, float] = {}
    fastest_matched_by_pkg: dict[str, float] = {}
    for _vm in validated_mutants:
        _mf = _norm_rel(_vm["file"])
        if _mf in fastest_matched_by_file:
            continue
        _best_t = 999.0
        for _ve in verify_entries:
            if _matches_whitelist(_mf, _ve.get("touches") or []):
                _t = float(base_script_timings.get(_ve["script"].name, _ve.get("elapsed_sec", 5.0)))
                if _t < _best_t:
                    _best_t = _t
        fastest_matched_by_file[_mf] = _best_t
        _pd = file_to_pkg(_mf) or ""
        if _best_t < fastest_matched_by_pkg.get(_pd, 999.0):
            fastest_matched_by_pkg[_pd] = _best_t

    def _locality_sort_key(mut_item: dict) -> tuple[int, int, str, int, str, int, str]:
        mf = _norm_rel(mut_item["file"])
        pd = file_to_pkg(mf)
        pd_key = pd or ""
        rank = int(pkg_leaf_rank.get(pd, 0)) if pd is not None else 0
        pkg_bucket = _speed_bucket(fastest_matched_by_pkg.get(pd_key, 999.0))
        file_bucket = _speed_bucket(fastest_matched_by_file.get(mf, 999.0))
        return (rank, pkg_bucket, pd_key, file_bucket, mf, int(mut_item["line"]), str(mut_item["id"]))

    sorted_mutants = sorted(validated_mutants, key=_locality_sort_key)
    mut_keys = [_mutant_content_key(m["file"], m["patch_text"]) for m in sorted_mutants]
    verify_dep_plan, verify_script_deps_meta = _analyze_verify_script_deps(
        tree_scratch_proj, eph_root, verify_scripts, py_tree_cache=py_tree_cache
    )
    for _dep_info in verify_dep_plan.values():
        if isinstance(_dep_info, dict) and not _dep_info.get("provable") and _dep_info.get("kind") == "go_test":
            _dep_info["_repo_root"] = str(tree_scratch_proj)
            _dep_info["_go_mod_cache"] = synth_go_mod_cache
    has_go_verify_script = any(v.get("kind") == "go_test" for v in verify_script_deps_meta.values())
    verify_go_version = _get_go_toolchain_version(eph_root) if has_go_verify_script else ""
    verify_env_fp = _compute_verify_env_fingerprint(
        _collect_effective_go_env(eph_root), go_version=verify_go_version
    )
    verify_deps_fp = _compute_verify_deps_fingerprint(
        verify_script_deps_meta, verify_env_fp=verify_env_fp
    )
    harness_fp = _compute_harness_fingerprint(
        verify_scripts, sym_script, pbt_script, mutator_script, prebuild_script=prebuild_script
    )
    cur_script_hashes = _compute_harness_script_hashes(
        verify_scripts, sym_script, pbt_script, mutator_script, prebuild_script=prebuild_script
    )
    fallback_pkg_fp = _compute_fallback_pkg_fingerprint(allow_fallback_pkg, fallback_pkg_by_file)
    ctx_key = _compute_synth_ctx_key(
        cand_sha,
        base_commit,
        plan_sha,
        harness_fp,
        baseline_pbt_count,
        policy_fp=policy_fp,
        fallback_pkg_fp=fallback_pkg_fp,
        verify_deps_fp=verify_deps_fp,
    )
    base_ctx_key = _compute_synth_base_ctx_key(
        cand_sha,
        base_commit,
        plan_sha,
        baseline_pbt_count,
        policy_fp=policy_fp,
        script_hashes=cur_script_hashes,
        fallback_pkg_fp=fallback_pkg_fp,
        verify_env_fp=verify_env_fp,
    )
    ckpt_path = _synth_checkpoint_path(eph_root)

    _cleanup_stale_worker_worktrees(repo, eph_root, dirs["cache"])

    prev_ckpt, ckpt_mode = _load_synth_checkpoint_granular(
        ckpt_path, ctx_key, base_ctx_key, verify_env_fp, verify_deps_fp
    )
    prev_telemetry = prev_ckpt.get("telemetry") if isinstance(prev_ckpt, dict) else None
    valid_mut_key_set = set(mut_keys)
    ckpt_results: dict[str, dict] = {}
    partial_invalidated = 0
    partial_changed_scripts: list[str] = []
    if isinstance(prev_ckpt, dict) and isinstance(prev_ckpt.get("results"), dict):
        if ckpt_mode == "exact":
            for mk, entry in prev_ckpt["results"].items():
                if mk in valid_mut_key_set and isinstance(entry, dict) and entry.get("verdict") in _VALID_MUTANT_VERDICTS:
                    ckpt_results[mk] = dict(entry)
        elif ckpt_mode == "partial":
            old_sh = prev_ckpt.get("script_hashes") or {}
            old_sdeps = prev_ckpt.get("verify_script_deps")
            has_valid_old_sdeps = isinstance(old_sdeps, dict)
            global_names = {
                Path(sp).name for sp in (sym_script, pbt_script, prebuild_script) if sp is not None and Path(sp).is_file()
            }
            old_v_hashes = {
                k: v for k, v in old_sh.items() if not k.startswith("__role__:") and k not in global_names
            }
            cur_v_hashes = {vs.name: cur_script_hashes[vs.name] for vs in verify_scripts if vs.name in cur_script_hashes}
            dirty_verify = (
                {k for k, v in old_v_hashes.items() if cur_v_hashes.get(k) != v}
                | {k for k in cur_v_hashes if k not in old_v_hashes}
            )
            if has_valid_old_sdeps:
                dep_changed_scripts = {
                    k for k in (set(old_sdeps.keys()) | set(verify_script_deps_meta.keys()))
                    if old_sdeps.get(k) != verify_script_deps_meta.get(k)
                }
                dirty_verify |= dep_changed_scripts
            partial_changed_scripts = sorted(dirty_verify)
            prev_res_map = prev_ckpt["results"]
            for idx, mk in enumerate(mut_keys):
                entry = prev_res_map.get(mk)
                if not isinstance(entry, dict) or entry.get("verdict") not in _VALID_MUTANT_VERDICTS:
                    continue
                v = str(entry["verdict"])
                if v == "KILLED":
                    killer_name = str(entry.get("killer") or "")
                    if (
                        killer_name
                        and killer_name in cur_script_hashes
                        and killer_name not in dirty_verify
                        and (control_passed_verifiers is None or killer_name in control_passed_verifiers)
                    ):
                        ckpt_results[mk] = dict(entry)
                    else:
                        partial_invalidated += 1
                elif v == "SURVIVED":
                    if not has_valid_old_sdeps:
                        partial_invalidated += 1
                        continue
                    mf = sorted_mutants[idx]["file"]
                    m_s, u_s = _order_verify_scripts_for_mutant(
                        verify_entries, mf, script_deps_map=verify_dep_plan
                    )
                    applicable_v = {s.name for s in m_s} | {s.name for s in u_s}
                    if dirty_verify.isdisjoint(applicable_v):
                        ckpt_results[mk] = dict(entry)
                    else:
                        partial_invalidated += 1
                else:
                    partial_invalidated += 1

    results_by_idx: dict[int, str] = {}
    for idx, mk in enumerate(mut_keys):
        if mk in ckpt_results:
            results_by_idx[idx] = str(ckpt_results[mk]["verdict"])
    reused_count = len(results_by_idx)
    pending_indices = [idx for idx in range(len(sorted_mutants)) if idx not in results_by_idx]

    if ckpt_mode == "partial" and (reused_count > 0 or partial_invalidated > 0):
        print(
            f"SYNTH_PROGRESS phase=resume_partial reused={reused_count}/{len(sorted_mutants)} "
            f"invalidated={partial_invalidated} remaining={len(pending_indices)} "
            f"changed_scripts={','.join(partial_changed_scripts) or 'diff_mutator'}",
            flush=True,
        )
    elif reused_count > 0:
        print(
            f"SYNTH_PROGRESS phase=resume cached={reused_count}/{len(sorted_mutants)} remaining={len(pending_indices)}",
            flush=True,
        )

    is_pilot_run = False
    if pilot_count is not None and pilot_count > 0 and len(pending_indices) > pilot_count:
        is_pilot_run = True
        target_indices = _select_stratified_pilot_indices(pending_indices, sorted_mutants, pilot_count)
    else:
        target_indices = list(pending_indices)

    pinned_workers = _parse_pinned_synth_workers(max(1, len(target_indices) or len(sorted_mutants)))
    active_sampler = resource_sampler or (lambda: _sample_host_resources(eph_root=eph_root))
    worktree_mb = _estimate_worktree_size_mb(tree_scratch_proj) if len(target_indices) > 1 else 0.0
    controller = _AdaptiveWorkerController(
        mutant_count=max(1, len(target_indices)),
        pinned_workers=pinned_workers,
        resource_sampler=active_sampler,
        worktree_mb=worktree_mb,
    )

    eval_sched_stats: dict = {
        "evaluated_mutants": 0,
        "unmatched_total_possible": 0,
        "unmatched_scheduled": 0,
        "unmatched_skipped_provable": 0,
        "unmatched_kept_in_closure": 0,
        "unmatched_kept_conservative": 0,
        "skip_reasons": {},
        "keep_reasons": {},
    }
    base_verify_schedule = _summarize_verify_schedule(verify_entries, sorted_mutants, verify_dep_plan)
    print(
        f"SYNTH_PROGRESS phase=verify_deps scripts={base_verify_schedule['scripts_total']} "
        f"provable={base_verify_schedule['scripts_provable']} "
        f"conservative={base_verify_schedule['scripts_conservative_full']} "
        f"planned_unmatched_skipped={base_verify_schedule['planned_unmatched_skipped_provable']}/{base_verify_schedule['planned_unmatched_total_possible']}",
        flush=True,
    )

    t_synth0 = time.monotonic()
    mode_label = "pinned" if pinned_workers is not None else "adaptive"
    res0 = controller.last_resources
    print(
        f"SYNTH_PROGRESS phase={'screen' if screen else 'kill'} mutants={len(sorted_mutants)} cached={reused_count} "
        f"target={len(target_indices)} workers={controller.current_workers} mode={mode_label} "
        f"cpu={res0.get('cpu_count')} load_ratio={res0.get('load_ratio')} "
        f"mem_avail_ratio={res0.get('mem_avail_ratio')} vm_pressure={res0.get('vm_pressure_level')}",
        flush=True,
    )

    extra_worktrees: list[Path] = []
    extra_pbt_dirs: list[Path] = []
    slot_queue: _queue_mod.Queue = _queue_mod.Queue()
    evaluated_now = 0
    actual_peak_in_flight = 0
    paused_by_budget = False
    interrupted_by_signal = False
    stop_requested = threading.Event()

    def _build_verify_schedule_snapshot() -> dict:
        snap = dict(base_verify_schedule)
        snap["evaluated_mutants"] = int(eval_sched_stats["evaluated_mutants"])
        snap["evaluated_unmatched_total_possible"] = int(eval_sched_stats["unmatched_total_possible"])
        snap["evaluated_unmatched_scheduled"] = int(eval_sched_stats["unmatched_scheduled"])
        snap["evaluated_unmatched_skipped_provable"] = int(eval_sched_stats["unmatched_skipped_provable"])
        snap["evaluated_unmatched_kept_in_closure"] = int(eval_sched_stats["unmatched_kept_in_closure"])
        snap["evaluated_unmatched_kept_conservative"] = int(eval_sched_stats["unmatched_kept_conservative"])
        snap["evaluated_skip_reasons"] = dict(sorted(eval_sched_stats["skip_reasons"].items()))
        snap["evaluated_keep_reasons"] = dict(sorted(eval_sched_stats["keep_reasons"].items()))
        return snap

    def _build_ckpt_payload(run_wall_sec: float, eval_n: int) -> tuple[dict, dict]:
        obs_w = max(1, controller.current_workers)
        peak_w = max(controller.peak_workers, actual_peak_in_flight, 1)
        min_w = max(1, controller.min_workers)
        if eval_n == 0 and isinstance(prev_telemetry, dict):
            obs_w = int(prev_telemetry.get("observed_workers") or obs_w)
            peak_w = int(prev_telemetry.get("peak_workers") or peak_w)
            min_w = int(prev_telemetry.get("min_workers") or min_w)
        tel = _build_synth_telemetry(
            ckpt_results=ckpt_results,
            total_mutants=len(sorted_mutants),
            observed_workers=obs_w,
            peak_workers=peak_w,
            min_workers=min_w,
            last_run_wall_sec=run_wall_sec,
            last_run_evaluated=eval_n,
            scale_up_events=controller.scale_up_events,
            scale_down_events=controller.scale_down_events,
            thrash_backoff_events=controller.thrash_backoff_events,
            last_resources=controller.last_resources,
            prev_telemetry=prev_telemetry,
        )
        payload = {
            "schema_version": SYNTH_CHECKPOINT_SCHEMA_VERSION,
            "taxonomy_version": SYNTH_VERDICT_TAXONOMY_VERSION,
            "policy_fp": policy_fp,
            "fallback_pkg_fp": fallback_pkg_fp,
            "verify_env_fp": verify_env_fp,
            "verify_deps_fp": verify_deps_fp,
            "verify_script_deps": verify_script_deps_meta,
            "verify_schedule": _build_verify_schedule_snapshot(),
            "ctx_key": ctx_key,
            "base_ctx_key": base_ctx_key,
            "cand_sha": cand_sha,
            "plan_sha": plan_sha,
            "base_commit": base_commit,
            "harness_fp": harness_fp,
            "script_hashes": cur_script_hashes,
            "updated_at": _utc_now(),
            "total_mutants": len(sorted_mutants),
            "base_suite_elapsed_sec": base_suite_elapsed_sec,
            "script_baseline_sec": base_script_timings,
            "results": ckpt_results,
            "telemetry": tel,
        }
        return payload, tel

    def _flush_checkpoint(run_wall_sec: float, eval_n: int) -> dict:
        if screen:
            return {}
        payload, tel = _build_ckpt_payload(run_wall_sec, eval_n)
        try:
            _save_synth_checkpoint(ckpt_path, payload)
        except OSError:
            pass
        return tel

    def _eval_mutant(idx: int, slot: tuple[int, Path, dict, Path, dict[str, Path]]) -> tuple[int, str, float, str, str, dict | None]:
        _slot_id, w_proj, w_snap, w_pbt_dir, w_slot_dirs = slot
        mut = sorted_mutants[idx]
        t_m0 = time.monotonic()
        try:
            mut_rel = _norm_rel(mut["file"])
            target_fp = w_proj / mut_rel
            snap_orig = w_snap.get(mut["file"])
            if snap_orig is None and mut_rel in w_snap:
                snap_orig = w_snap[mut_rel]
            applied_in_mem = False
            if isinstance(snap_orig, (bytes, bytearray)):
                mem_patched, _ = _apply_unified_patch_in_memory(bytes(snap_orig), mut["patch_text"])
                if mem_patched is not None:
                    try:
                        target_fp.parent.mkdir(parents=True, exist_ok=True)
                        target_fp.write_bytes(mem_patched)
                        _bump_file_mtime_monotonic(target_fp)
                        applied_in_mem = True
                    except OSError:
                        applied_in_mem = False
            try:
                if not applied_in_mem:
                    _m_dir_args = _git_apply_dir_args if (_git_prefix and not mut["file"].startswith(_git_prefix + "/")) else []
                    apply_cmd = [
                        "git", "-C", str(w_proj), "apply",
                        *_m_dir_args,
                        *(["--unidiff-zero"] if mut["use_unidiff_zero"] else []),
                        str(mut["patch_path"]),
                    ]
                    proc = subprocess.run(apply_cmd, capture_output=True, text=True)
                    if proc.returncode != 0:
                        return idx, "APPLY_FAILED", time.monotonic() - t_m0, "apply_failed", (proc.stderr or proc.stdout).strip()[:300], None
                    if target_fp.is_file():
                        _bump_file_mtime_monotonic(target_fp)
                if not mut.get("pre_syn_ok", True):
                    return idx, "COMPILE_ERROR", time.monotonic() - t_m0, "syntax_check", str(mut.get("pre_syn_err") or "COMPILE_ERROR"), None
                verdict = "SURVIVED"
                killer_tag = ""
                suite_reason = ""
                sched_stats: dict | None = None
                if sym_script is not None:
                    sched_stats = {}
                    matched_s, unmatched_s = _order_verify_scripts_for_mutant(
                        verify_entries,
                        mut["file"],
                        script_deps_map=verify_dep_plan,
                        stats_out=sched_stats,
                    )
                    cur_cpu = int(controller.last_resources.get("cpu_count") or host_cpu_count)
                    per_worker_jobs = _compute_per_worker_build_jobs(cur_cpu, controller.current_workers)
                    pk_dir = file_to_pkg(mut_rel) or ""
                    pk_names = sorted(pkg_info_map.get(pk_dir, {}).get("names") or ()) if pk_dir in pkg_info_map else []
                    pk_name = pk_names[0] if pk_names else ""
                    slot_env = _build_worker_mutant_env(
                        w_slot_dirs,
                        _slot_id,
                        per_worker_jobs,
                        mut=mut,
                        mut_key=mut_keys[idx],
                        pkg_name=pk_name,
                        pkg_dir=pk_dir,
                    )
                    mut_detail: dict = {}
                    suite_passed, suite_reason = _run_mutation_suite_on_scratch(
                        w_proj, tree_base_proj, eph_root, dirs["harness"],
                        sym_script, verify_scripts, pbt_script, baseline_pbt_count,
                        timeout=30,
                        matched_scripts=matched_s,
                        unmatched_scripts=unmatched_s,
                        pbt_out_dir=w_pbt_dir,
                        script_timings=base_script_timings,
                        dynamic_timeout=True,
                        detail_out=mut_detail,
                        control_passed=control_passed_verifiers,
                        expected_assertion=mut.get("expected_assertion", ""),
                        extra_env=slot_env,
                        prebuild_script=prebuild_script,
                        mut_file=mut["file"],
                        fallback_pkg_cmd=fallback_pkg_by_file.get(mut_rel),
                        screen=screen,
                        low_priority=True,
                    )
                    verdict = str(mut_detail.get("verdict") or ("SURVIVED" if suite_passed else "KILLED"))
                    if verdict not in _VALID_MUTANT_VERDICTS:
                        verdict = "UNRELATED_ERROR"
                    killer_tag = str(mut_detail.get("killer") or ("" if verdict == "SURVIVED" else verdict.lower()))
                return idx, verdict, time.monotonic() - t_m0, killer_tag, suite_reason, sched_stats
            finally:
                _restore_scratch_files(w_proj, [mut["file"]], w_snap, tree_base_proj)
        finally:
            slot_queue.put(slot)

    prev_sigterm = None
    sigterm_installed = False
    if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM"):
        try:
            def _handle_sigterm(_signum, _frame):
                stop_requested.set()
            prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
            sigterm_installed = True
        except (ValueError, OSError):
            sigterm_installed = False

    try:
        if target_indices:
            pbt_dir_0 = dirs["cache"] / "pbt-worker-0"
            pbt_dir_0.mkdir(parents=True, exist_ok=True)
            extra_pbt_dirs.append(pbt_dir_0)
            slot_dirs_0 = _init_worker_build_slot(eph_root, 0)
            slot_queue.put((0, tree_scratch_proj, cand_snapshot, pbt_dir_0, slot_dirs_0))
            provisioned_slots = 1
            pool_max = max(1, controller.max_pool_workers())
            provision_ceiling = pool_max

            def _sync_snapshot_to_slot(w_idx: int, wt_dir: Path) -> tuple[int, Path, dict[str, bytes | None], Path, dict[str, Path]]:
                w_proj = _worktree_project_root(wt_dir, repo)
                deleted_rels: list[str] = []
                for rel, raw in cand_snapshot.items():
                    dst = w_proj / rel
                    if raw is not None:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(raw)
                        src = repo / rel
                        if src.is_file():
                            try:
                                shutil.copymode(src, dst)
                            except OSError:
                                pass
                    else:
                        if dst.is_file() or dst.is_symlink():
                            dst.unlink()
                        deleted_rels.append(rel)
                _prune_empty_scratch_ancestors(w_proj, deleted_rels, cand_root=repo)
                w_pbt_dir = dirs["cache"] / f"pbt-worker-{w_idx}"
                w_pbt_dir.mkdir(parents=True, exist_ok=True)
                w_slot_dirs = _init_worker_build_slot(eph_root, w_idx)
                return w_idx, w_proj, dict(cand_snapshot), w_pbt_dir, w_slot_dirs

            def _provision_slots_up_to(target_slots: int) -> int:
                nonlocal provisioned_slots, provision_ceiling
                limit = min(int(target_slots), provision_ceiling)
                if provisioned_slots >= limit:
                    return 0
                # git worktree add 共享 .git/config.lock，元数据阶段串行创建；文件同步与构建槽位目录彼此独立，可安全并行预热。
                created: list[tuple[int, Path]] = []
                for w_idx in range(provisioned_slots, limit):
                    wt_dir = eph_root / f"tree-scratch-{w_idx}"
                    extra_worktrees.append(wt_dir)
                    wt_ok, _wt_err = _ensure_worktree_at(repo, wt_dir, base_commit, reuse_if_clean=False)
                    if not wt_ok:
                        provision_ceiling = w_idx
                        break
                    created.append((w_idx, wt_dir))
                if not created:
                    return 0
                results_slots: list[tuple[int, Path, dict[str, bytes | None], Path, dict[str, Path]]] = []
                if len(created) == 1:
                    w_idx, wt_dir = created[0]
                    results_slots.append(_sync_snapshot_to_slot(w_idx, wt_dir))
                else:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=len(created)) as prep_pool:
                        futs = [prep_pool.submit(_sync_snapshot_to_slot, w_idx, wt_dir) for w_idx, wt_dir in created]
                        for fut in futs:
                            results_slots.append(fut.result())
                for item in results_slots:
                    extra_pbt_dirs.append(item[3])
                    slot_queue.put(item)
                provisioned_slots += len(results_slots)
                return len(results_slots)

            init_target_slots = min(controller.current_workers, provision_ceiling, len(target_indices))
            if init_target_slots - provisioned_slots >= 2:
                _provision_slots_up_to(init_target_slots)

            next_pos = 0
            in_flight: dict[concurrent.futures.Future, int] = {}
            last_flush_ts = time.monotonic()
            last_log_ts = last_flush_ts
            progress_stride = max(1, min(10, max(1, len(target_indices) // 10)))

            with concurrent.futures.ThreadPoolExecutor(max_workers=pool_max) as pool:
                while next_pos < len(target_indices) or in_flight:
                    if stop_requested.is_set():
                        interrupted_by_signal = True
                    elif (
                        time_budget_sec is not None
                        and time_budget_sec > 0
                        and evaluated_now > 0
                        and (time.monotonic() - t_synth0) >= time_budget_sec
                    ):
                        paused_by_budget = True

                    if not interrupted_by_signal and not paused_by_budget:
                        desired_w = min(controller.current_workers, provision_ceiling)
                        while next_pos < len(target_indices) and len(in_flight) < desired_w:
                            try:
                                slot = slot_queue.get_nowait()
                            except _queue_mod.Empty:
                                if provisioned_slots < desired_w and _provision_slots_up_to(desired_w) > 0:
                                    slot = slot_queue.get_nowait()
                                else:
                                    break
                            m_idx = target_indices[next_pos]
                            next_pos += 1
                            fut = pool.submit(_eval_mutant, m_idx, slot)
                            in_flight[fut] = m_idx
                            if len(in_flight) > actual_peak_in_flight:
                                actual_peak_in_flight = len(in_flight)

                    if not in_flight:
                        break

                    done_set, _ = concurrent.futures.wait(
                        list(in_flight.keys()),
                        timeout=1.0,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    for fut in done_set:
                        in_flight.pop(fut, None)
                        r_idx, verdict, core_sec, killer_tag, detail_reason, sched_st = fut.result()
                        if isinstance(sched_st, dict):
                            eval_sched_stats["evaluated_mutants"] += 1
                            eval_sched_stats["unmatched_total_possible"] += int(sched_st.get("unmatched_total_possible", 0))
                            eval_sched_stats["unmatched_scheduled"] += int(sched_st.get("unmatched_scheduled", 0))
                            eval_sched_stats["unmatched_skipped_provable"] += int(sched_st.get("unmatched_skipped_provable", 0))
                            eval_sched_stats["unmatched_kept_in_closure"] += int(sched_st.get("unmatched_kept_in_closure", 0))
                            eval_sched_stats["unmatched_kept_conservative"] += int(sched_st.get("unmatched_kept_conservative", 0))
                            for sk, sv in (sched_st.get("skip_reasons") or {}).items():
                                eval_sched_stats["skip_reasons"][sk] = eval_sched_stats["skip_reasons"].get(sk, 0) + int(sv)
                            for kk, kv in (sched_st.get("keep_reasons") or {}).items():
                                eval_sched_stats["keep_reasons"][kk] = eval_sched_stats["keep_reasons"].get(kk, 0) + int(kv)
                        results_by_idx[r_idx] = verdict
                        m_obj = sorted_mutants[r_idx]
                        ckpt_results[mut_keys[r_idx]] = {
                            "id": m_obj["id"],
                            "file": m_obj["file"],
                            "line": m_obj["line"],
                            "verdict": verdict,
                            "killed": (verdict == "KILLED"),
                            "core_sec": round(core_sec, 4),
                            "killer": killer_tag,
                            "reason": detail_reason,
                        }
                        evaluated_now += 1
                        now_ts = time.monotonic()
                        rem_target = max(0, len(target_indices) - evaluated_now)
                        old_w = controller.current_workers
                        if verdict == "TIMEOUT" and controller.adaptive:
                            new_w, adapt_reason = controller.record_timeout(now=now_ts)
                        else:
                            new_w, adapt_reason = controller.record_completion(
                                core_sec,
                                remaining=rem_target,
                                now=now_ts,
                            )
                        if adapt_reason:
                            ar = controller.last_resources
                            ema_part = (
                                f"cpu_ema={controller._cpu_ema:.4f} "
                                if controller._cpu_ema is not None
                                else ""
                            )
                            ext_part = (
                                f"ext_cores={controller.last_external_busy_cores:.2f} "
                                if controller.last_external_busy_cores is not None
                                else ""
                            )
                            tgt_part = (
                                f"target={controller.last_target_cpu_workers} "
                                if controller.last_target_cpu_workers is not None
                                else ""
                            )
                            print(
                                f"SYNTH_PROGRESS phase=adapt workers={old_w}->{new_w} reason={adapt_reason} "
                                f"cpu_util={ar.get('cpu_util')} {ema_part}{ext_part}{tgt_part}"
                                f"load_ratio={ar.get('load_ratio')} "
                                f"vm_pressure={ar.get('vm_pressure_level')} "
                                f"mem_avail_ratio={ar.get('mem_avail_ratio')}",
                                flush=True,
                            )
                        if (now_ts - last_flush_ts) >= 1.0 or evaluated_now == len(target_indices):
                            _flush_checkpoint(now_ts - t_synth0, evaluated_now)
                            last_flush_ts = now_ts
                        if (
                            (evaluated_now % progress_stride == 0)
                            or (now_ts - last_log_ts) >= 10.0
                            or evaluated_now == len(target_indices)
                        ):
                            if screen:
                                print(f"SYNTH_PROGRESS phase=screen sampled={evaluated_now}/{len(target_indices)}", flush=True)
                                last_log_ts = now_ts
                                continue
                            cur_done = len(results_by_idx)
                            cur_killed = sum(1 for v in results_by_idx.values() if v == "KILLED")
                            cur_survived = sum(1 for v in results_by_idx.values() if v == "SURVIVED")
                            elapsed_run = max(0.05, now_ts - t_synth0)
                            rate_pm = float(evaluated_now) * 60.0 / elapsed_run
                            rem_all = max(0, len(sorted_mutants) - cur_done)
                            eta_s = (float(rem_all) * elapsed_run / float(evaluated_now)) if evaluated_now > 0 else 0.0
                            print(
                                f"SYNTH_PROGRESS phase=kill done={cur_done}/{len(sorted_mutants)} "
                                f"killed={cur_killed} survived={cur_survived} workers={controller.current_workers} "
                                f"rate={rate_pm:.1f}/min eta={int(round(eta_s))}s",
                                flush=True,
                            )
                            last_log_ts = now_ts
                    if controller.adaptive and not interrupted_by_signal and not paused_by_budget:
                        now_live = time.monotonic()
                        old_live_w = controller.current_workers
                        new_live_w, live_reason = controller.sample_live(
                            in_flight=len(in_flight),
                            remaining=max(0, len(target_indices) - next_pos),
                            now=now_live,
                        )
                        if live_reason:
                            ar = controller.last_resources
                            ema_part = (
                                f"cpu_ema={controller._cpu_ema:.4f} "
                                if controller._cpu_ema is not None
                                else ""
                            )
                            ext_part = (
                                f"ext_cores={controller.last_external_busy_cores:.2f} "
                                if controller.last_external_busy_cores is not None
                                else ""
                            )
                            tgt_part = (
                                f"target={controller.last_target_cpu_workers} "
                                if controller.last_target_cpu_workers is not None
                                else ""
                            )
                            print(
                                f"SYNTH_PROGRESS phase=adapt workers={old_live_w}->{new_live_w} reason={live_reason} "
                                f"cpu_util={ar.get('cpu_util')} {ema_part}{ext_part}{tgt_part}"
                                f"load_ratio={ar.get('load_ratio')} "
                                f"vm_pressure={ar.get('vm_pressure_level')} "
                                f"mem_avail_ratio={ar.get('mem_avail_ratio')}",
                                flush=True,
                            )
    except KeyboardInterrupt:
        if sorted_mutants:
            _flush_checkpoint(time.monotonic() - t_synth0, evaluated_now)
        raise
    finally:
        if sigterm_installed and prev_sigterm is not None:
            try:
                signal.signal(signal.SIGTERM, prev_sigterm)
            except (ValueError, OSError):
                pass
        for wt_dir in extra_worktrees:
            try:
                _remove_worktree(repo, wt_dir)
            except Exception:
                pass
            if wt_dir.exists():
                shutil.rmtree(wt_dir, ignore_errors=True)
        for pbt_dir in extra_pbt_dirs:
            if pbt_dir.exists():
                shutil.rmtree(pbt_dir, ignore_errors=True)

    run_wall_sec = max(0.0, time.monotonic() - t_synth0)
    if screen:
        rows = [ckpt_results[mut_keys[i]] for i in target_indices if i in results_by_idx]
        hits = sum(row["verdict"] == "KILLED" for row in rows)
        errors = sum(row["verdict"] not in _SCORABLE_MUTANT_VERDICTS for row in rows)
        screen_cal = dict(calibration)
        screen_cal["screen_only"] = True
        screen_cal["screen_evaluated"] = len(rows)
        screen_cal["screen_target"] = len(target_indices)
        screen_cal["screen_hits"] = hits
        screen_cal["screen_deferred"] = len(rows) - hits - errors
        screen_cal["screen_errors"] = errors
        if (not ckpt_path.is_file()) or (cdir / ".osmp" / "counterexamples.json").exists():
            _write_counterexamples(
                cdir,
                plan["change"],
                base_commit,
                plan_sha,
                cand_sha,
                cand_file_hashes,
                [],
                [],
                screen_cal,
                screen_only=True,
            )
        report = [
            "SYNTH: SCREEN_ONLY",
            f"SCREEN_EVALUATED: {len(rows)}/{len(target_indices)} hits={hits} deferred={len(rows)-hits-errors} errors={errors}",
            f"SCREEN_WALL_SEC: {run_wall_sec:.2f}",
            "SCREEN_SCOPE: matched + fallback only; diagnostic, no checkpoint or final verdict",
        ]
        for row in rows:
            label = {"KILLED": "HIT", "SURVIVED": "DEFERRED"}.get(row["verdict"], row["verdict"])
            report.append(f"SCREEN_SAMPLE: {row['id']} {row['file']}:{row['line']} {label} {row['core_sec']:.2f}s {row['killer']}")
        report.append(f"NEXT: bash {shlex.quote(str(Path(_SCRIPTS_DIR) / 'validate.sh'))} osmp synth {shlex.quote(str(cdir))} --pilot")
        return (143 if interrupted_by_signal else int(bool(errors))), lines, "\n".join(report) + "\n"
    final_telemetry = (
        _flush_checkpoint(run_wall_sec, evaluated_now)
        if sorted_mutants
        else _build_ckpt_payload(run_wall_sec, evaluated_now)[1]
    )
    calibration["verify_schedule"] = _build_verify_schedule_snapshot()

    if len(results_by_idx) < len(sorted_mutants):
        done_n = len(results_by_idx)
        rem_n = len(sorted_mutants) - done_n
        killed_so_far = sum(1 for v in results_by_idx.values() if v == "KILLED")
        kill_pct = (100.0 * float(killed_so_far) / float(done_n)) if done_n > 0 else 0.0
        v_counts, triage_lines = _format_anomaly_triage(ckpt_results)
        pilot_hygiene_bad = (
            is_pilot_run
            and not interrupted_by_signal
            and not paused_by_budget
            and (v_counts.get("EMPTY_OUTPUT", 0) > 0 or v_counts.get("COMPILE_ERROR", 0) > 0)
        )
        est_rem_sec = _estimate_remaining_synth_sec(
            rem_n,
            final_telemetry,
            base_suite_elapsed_sec=base_suite_elapsed_sec,
        )
        resume_args, rec_timeout_ms, cost_lines = _synth_resume_advice(
            est_rem_sec, final_telemetry, base_suite_elapsed_sec, base_script_timings
        )
        obs_w = int(final_telemetry.get("observed_workers") or controller.current_workers)
        peak_w = int(final_telemetry.get("peak_workers") or controller.peak_workers)
        min_w = int(final_telemetry.get("min_workers") or controller.min_workers)
        worker_desc = (
            f"pinned ({pinned_workers})"
            if pinned_workers is not None
            else f"auto (adaptive<=80%, pow2, observed={obs_w}, peak={peak_w}, min={min_w})"
        )
        if interrupted_by_signal:
            status_header = "SYNTH: INTERRUPTED_CHECKPOINT_SAVED"
            phase_done = "interrupted"
            ret_rc = 143
        elif pilot_hygiene_bad:
            status_header = "SYNTH: PILOT_HYGIENE_FAILED"
            phase_done = "pilot_hygiene_failed"
            ret_rc = 1
        elif is_pilot_run and not paused_by_budget:
            status_header = "SYNTH: PILOT_OK"
            phase_done = "pilot_done"
            ret_rc = 0
        else:
            status_header = "SYNTH: CHECKPOINT_PAUSED"
            phase_done = "paused"
            ret_rc = 0
        print(
            f"SYNTH_PROGRESS phase={phase_done} completed={done_n}/{len(sorted_mutants)} "
            f"remaining={rem_n} est_remaining_sec={int(round(est_rem_sec))}",
            flush=True,
        )
        verdict_line = (
            f"PILOT_VERDICTS: KILLED={v_counts.get('KILLED', 0)} SURVIVED={v_counts.get('SURVIVED', 0)} "
            f"TIMEOUT={v_counts.get('TIMEOUT', 0)} EMPTY_OUTPUT={v_counts.get('EMPTY_OUTPUT', 0)} "
            f"COMPILE_ERROR={v_counts.get('COMPILE_ERROR', 0)} UNRELATED_ERROR={v_counts.get('UNRELATED_ERROR', 0)}"
        )
        partial_lines = [
            status_header,
            f"CHANGE: {plan['change']}",
            f"CAND_TREE_SHA256: {cand_sha}",
            f"PILOT_EVALUATED: {evaluated_now}",
            f"CHECKPOINT_COMPLETED: {done_n}/{len(sorted_mutants)}",
            f"REMAINING_MUTANTS: {rem_n}",
            f"PILOT_KILL_RATE: {killed_so_far}/{done_n} ({kill_pct:.1f}%)",
            verdict_line,
            *triage_lines,
            (
                f"MEASURED_CORE_SEC_PER_MUTANT: mean={final_telemetry['mean_core_sec']:.2f} "
                f"p50={final_telemetry['p50_core_sec']:.2f} p90={final_telemetry['p90_core_sec']:.2f}"
            ),
            (
                f"MEASURED_WALL_SEC_PER_MUTANT: {final_telemetry['wall_sec_per_mutant']:.2f} "
                f"(workers={obs_w}, peak={peak_w}, min={min_w}, scale_up={controller.scale_up_events}, scale_down={controller.scale_down_events})"
            ),
            f"ESTIMATED_REMAINING_SEC: {int(round(est_rem_sec))}",
            *cost_lines,
            f"EXEC_HINT: background=true, timeout_ms={rec_timeout_ms}, env=PYTHONUNBUFFERED=1, OSMP_SYNTH_WORKERS={worker_desc}",
            "EXEC_NOTE: completed mutants are persisted in reusable checkpoint (fixing single wo_*_verify or diff_mutator preserves unaffected KILLED checkpoints); timeout_ms has no artificial cap",
            f"NEXT: bash {shlex.quote(str(Path(_SCRIPTS_DIR) / 'validate.sh'))} osmp synth {shlex.quote(str(cdir))}{resume_args}",
        ]
        if pilot_hygiene_bad:
            fail(
                lines,
                f"osmp:变异探针失格 试跑检出基础设施异常 (EMPTY_OUTPUT={v_counts.get('EMPTY_OUTPUT', 0)}, COMPILE_ERROR={v_counts.get('COMPILE_ERROR', 0)})，已早停且未消耗熔断计数，请按上方处方修复后重跑 (✗R46)",
                "osmp:变异探针失格",
            )
            partial_lines.extend(lines)
        elif ret_rc == 0:
            ok(
                lines,
                f"osmp:变异试跑与断点校准完成 completed={done_n}/{len(sorted_mutants)} remaining={rem_n} est_remaining_sec={int(round(est_rem_sec))}",
                "osmp:试跑校准完成",
            )
            partial_lines.extend(lines)
        return ret_rc, lines, "\n".join(partial_lines) + "\n"

    verdict_counts: dict[str, int] = {}
    invalid_mutants: list[dict] = list(invalid_mutants_pre)
    for it in invalid_mutants_pre:
        vk = str(it.get("verdict") or "UNRELATED_ERROR")
        verdict_counts[vk] = verdict_counts.get(vk, 0) + 1
    valid_mutants_idx: list[int] = []
    for idx, mut in enumerate(sorted_mutants):
        v = results_by_idx[idx]
        verdict_counts[v] = verdict_counts.get(v, 0) + 1
        if v in _SCORABLE_MUTANT_VERDICTS:
            valid_mutants_idx.append(idx)
        else:
            mk_entry = ckpt_results.get(mut_keys[idx]) or {}
            invalid_mutants.append({
                "id": mut["id"],
                "file": mut["file"],
                "line": mut["line"],
                "verdict": v,
                "reason": str(mk_entry.get("reason") or mk_entry.get("killer") or v),
            })

    valid_covered_hunk_indices: set[int] = set()
    valid_touched_by_file: dict[str, set[int]] = {}
    for idx in valid_mutants_idx:
        mut = sorted_mutants[idx]
        t_lines = mut.get("touched_lines") or [mut["line"]]
        valid_touched_by_file.setdefault(mut["file"], set()).update(t_lines)
        for h_idx, shunk in enumerate(mutatable_hunks):
            if shunk["file"] == mut["file"] and any(shunk["cand_start"] <= ln <= shunk["cand_end"] for ln in t_lines):
                valid_covered_hunk_indices.add(h_idx)
    for eq_mut in equiv_skipped_mutants:
        t_lines = eq_mut.get("touched_lines") or [eq_mut["line"]]
        valid_touched_by_file.setdefault(eq_mut["file"], set()).update(t_lines)
        for h_idx, shunk in enumerate(mutatable_hunks):
            if shunk["file"] == eq_mut["file"] and any(shunk["cand_start"] <= ln <= shunk["cand_end"] for ln in t_lines):
                valid_covered_hunk_indices.add(h_idx)

    calibration["verdict_counts"] = verdict_counts
    calibration["mutants_total"] = len(sorted_mutants) + len(invalid_mutants_pre)
    calibration["mutants_valid"] = len(valid_mutants_idx)
    calibration["mutants_invalid"] = len(invalid_mutants)
    calibration["invalid_mutants"] = invalid_mutants

    uncovered_valid_hunks = [
        shunk for h_idx, shunk in enumerate(mutatable_hunks)
        if h_idx not in valid_covered_hunk_indices
    ]
    if mutatable_hunks and ((not valid_mutants_idx and not equiv_skipped_mutants) or uncovered_valid_hunks):
        calibration["mutants_killed"] = 0
        calibration["mutants_survived"] = 0
        calibration["mutation_kill_rate"] = 0.0
        calibration["mutation_status"] = "NO_VALID_MUTANTS"
        block_code = (
            "CALIBRATION_FAIL:COMPILE_ERROR"
            if verdict_counts.get("COMPILE_ERROR", 0) > 0
            else "CALIBRATION_FAIL:NO_VALID_MUTANTS"
        )
        invalid_summary = ", ".join(
            f"{k}={v}" for k, v in sorted(verdict_counts.items()) if k not in _SCORABLE_MUTANT_VERDICTS
        ) or "none"
        reasons_tail = "; ".join(
            f"{it['id']}[{it['verdict']}]: {it['reason'][:120]}" for it in invalid_mutants[:5]
        )
        hb_msg = (
            f"缺乏有效可运行生产变异样本（invalid={invalid_summary}; 未覆盖实质 hunk={len(uncovered_valid_hunks)}）"
            + (f": {reasons_tail}" if reasons_tail else "")
        )
        hard_blocks.append({
            "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
            "code": block_code,
            "file": (invalid_mutants[0]["file"] if invalid_mutants else uncovered_valid_hunks[0]["file"]),
            "message": hb_msg,
        })
        _write_counterexamples(
            cdir, plan["change"], base_commit, plan_sha, cand_sha,
            cand_file_hashes, hard_blocks, counterexamples, calibration,
        )
        fail(lines, f"osmp:变异探针失格 {block_code} — {hb_msg} (✗R46)", "osmp:变异探针失格")
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    covered_branches: list[str] = []
    uncovered_branches: list[dict] = []
    for br in req_branches:
        bfile = br["file"]
        b_lo, b_hi = int(br["start_line"]), int(br["end_line"])
        if any(b_lo <= ln <= b_hi for ln in valid_touched_by_file.get(bfile, set())):
            covered_branches.append(br["id"])
        else:
            uncovered_branches.append(br)
            counterexamples.append({
                "id": f"CE-BR-{len(counterexamples) + 1:03d}",
                "kind": "UNCOVERED_BRANCH",
                "severity": "blocking",
                "escalation": "agent_repair",
                "branch_id": br["id"],
                "file": bfile,
                "line": b_lo,
                "summary": f"生产差异分支 {br['id']} ({bfile}:{b_lo}-{b_hi}, {br['kind']}) 未被任何有效生产变异体覆盖",
                "repro_input": br["id"],
                "base_output": "expected: at least one runnable production mutant touching this branch",
                "cand_output": "actual: branch uncovered by valid production mutants",
            })
    calibration["branches_total"] = len(req_branches)
    calibration["branches_covered"] = len(covered_branches)
    calibration["uncovered_branches"] = [b["id"] for b in uncovered_branches]

    def _in_orphan_span(mut: dict) -> bool:
        if not orphan_sym_spans:
            return False
        mfile = mut["file"]
        t_lines = mut.get("touched_lines") or [mut["line"]]
        return bool(t_lines) and all(
            any(of == mfile and os_ln <= ln <= oe_ln for of, os_ln, oe_ln in orphan_sym_spans)
            for ln in t_lines
        )

    reachable_valid_idx = [idx for idx in valid_mutants_idx if not _in_orphan_span(sorted_mutants[idx])]
    scorable_idx = reachable_valid_idx if reachable_valid_idx else valid_mutants_idx
    min_kill_rate = eff_policy["min_mutation_kill_rate"]
    killed = sum(1 for idx in valid_mutants_idx if results_by_idx[idx] == "KILLED")
    survived = sum(1 for idx in valid_mutants_idx if results_by_idx[idx] == "SURVIVED")
    scorable_killed = sum(1 for idx in scorable_idx if results_by_idx[idx] == "KILLED")
    scorable_survived = sum(1 for idx in scorable_idx if results_by_idx[idx] == "SURVIVED")
    scorable_total = scorable_killed + scorable_survived
    if (not mutatable_hunks and not valid_mutants_idx) or (equiv_skipped_mutants and not valid_mutants_idx):
        kill_rate: float | None = None
        calibration["mutation_kill_rate"] = None
        calibration["mutation_status"] = "EQUIVALENT_ONLY" if equiv_skipped_mutants else "NOT_APPLICABLE"
    else:
        kill_rate = (scorable_killed / scorable_total) if scorable_total > 0 else 0.0
        calibration["mutation_kill_rate"] = round(kill_rate, 4)
        calibration["mutation_status"] = "EVALUATED"
    escalate_mutants = (
        scorable_total > 0
        and scorable_survived > 0
        and (scorable_killed == 0 or (min_kill_rate is not None and kill_rate is not None and kill_rate + 1e-9 < min_kill_rate))
    )

    surviving_records: list[tuple[tuple, dict]] = []
    for idx in valid_mutants_idx:
        if results_by_idx[idx] != "SURVIVED":
            continue
        mut = sorted_mutants[idx]
        matched_cp = _match_critical_port_for_mutant(mut, eff_policy["critical_ports"], plan, cand_syms_by_file)
        is_orphan_soft = (not matched_cp) and bool(reachable_valid_idx) and _in_orphan_span(mut)
        fb_entry = fallback_pkg_by_file.get(_norm_rel(mut["file"]))
        fallback_cmd_desc = ""
        if fb_entry is not None:
            _fb_tag, fb_argv, fb_cwd_rel = fb_entry
            cmd_str = " ".join(shlex.quote(a) for a in fb_argv)
            fallback_cmd_desc = f"(cd {shlex.quote(fb_cwd_rel)} && {cmd_str})" if fb_cwd_rel not in ("", ".") else cmd_str
        advice = _build_surviving_mutant_advice(
            mut,
            is_orphan=is_orphan_soft,
            fallback_cmd_desc=fallback_cmd_desc,
        )
        advice_fields = {
            "signal_priority": advice["signal_priority"],
            "signal_tier": advice["signal_tier"],
            "mutant_category": advice["mutant_category"],
            "equivalence_risk": advice["equivalence_risk"],
            "equivalence_reasons": advice["equivalence_reasons"],
            "test_suggestion": advice["test_suggestion"],
        }
        if matched_cp:
            ce_item = {
                "kind": "SURVIVING_MUTANT",
                "severity": "blocking",
                "escalation": "agent_repair",
                "critical_port": matched_cp,
                "mutant_id": mut["id"],
                "file": mut["file"],
                "line": mut["line"],
                "summary": f"关键端口 {matched_cp} 的 Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存（独立阻断）",
                "repro_input": mut["patch_text"],
                "patch_diff": mut["patch_text"],
                "base_output": "expected: verification suite fails on critical port mutant",
                "cand_output": "actual: verification suite passed (critical port mutant survived)",
                **advice_fields,
            }
        elif is_orphan_soft:
            ce_item = {
                "kind": "SURVIVING_MUTANT",
                "severity": "soft",
                "escalation": "engineering",
                "auto_disposition": "engineering_coverage_ledger",
                "default_waive_reason": advice["waive_reason"],
                "mutant_id": mut["id"],
                "file": mut["file"],
                "line": mut["line"],
                "summary": f"Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存（不可达孤岛符号）",
                "repro_input": mut["patch_text"],
                "patch_diff": mut["patch_text"],
                "base_output": "expected: verification suite fails on mutant",
                "cand_output": "actual: verification suite passed (mutant survived)",
                **advice_fields,
            }
        elif escalate_mutants:
            ce_item = {
                "kind": "SURVIVING_MUTANT",
                "severity": "blocking",
                "escalation": "agent_repair",
                "mutant_id": mut["id"],
                "file": mut["file"],
                "line": mut["line"],
                "summary": f"Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存且变异击杀率未达门限 ({scorable_killed}/{scorable_total})",
                "repro_input": mut["patch_text"],
                "patch_diff": mut["patch_text"],
                "base_output": "expected: verification suite fails on mutant",
                "cand_output": "actual: verification suite passed (mutant survived)",
                **advice_fields,
            }
        else:
            ce_item = {
                "kind": "SURVIVING_MUTANT",
                "severity": "soft",
                "escalation": "engineering",
                "auto_disposition": "engineering_coverage_ledger",
                "default_waive_reason": advice["waive_reason"],
                "mutant_id": mut["id"],
                "file": mut["file"],
                "line": mut["line"],
                "summary": f"Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存（{advice['mutant_category']} / 等价风险:{advice['equivalence_risk']}）",
                "repro_input": mut["patch_text"],
                "patch_diff": mut["patch_text"],
                "base_output": "expected: verification suite fails on mutant",
                "cand_output": "actual: verification suite passed (mutant survived)",
                **advice_fields,
            }
        is_blocking = bool(matched_cp or (escalate_mutants and not is_orphan_soft))
        sort_key = (
            0 if matched_cp else 1,
            0 if is_blocking else 1,
            1 if is_orphan_soft else 0,
            int(advice["signal_priority"]),
            _EQUIV_RISK_RANK.get(advice["equivalence_risk"], 0),
            str(mut["file"]),
            int(mut["line"]),
            str(mut["id"]),
        )
        surviving_records.append((sort_key, ce_item))

    surviving_records.sort(key=lambda pair: pair[0])
    surviving_signal_counts = {"high": 0, "medium": 0, "low": 0}
    surviving_equiv_counts = {"none": 0, "low": 0, "medium": 0, "high": 0}
    surviving_test_suggestions: list[dict] = []
    for _sk, ce_item in surviving_records:
        ordered_ce = {"id": f"CE-MUT-{len(counterexamples) + 1:03d}", **ce_item}
        counterexamples.append(ordered_ce)
        st = str(ce_item.get("signal_tier") or "medium")
        surviving_signal_counts[st] = surviving_signal_counts.get(st, 0) + 1
        er = str(ce_item.get("equivalence_risk") or "none")
        surviving_equiv_counts[er] = surviving_equiv_counts.get(er, 0) + 1
        if len(surviving_test_suggestions) < 10:
            surviving_test_suggestions.append({
                "mutant_id": ce_item["mutant_id"],
                "file": ce_item["file"],
                "line": ce_item["line"],
                "signal_tier": st,
                "mutant_category": ce_item["mutant_category"],
                "equivalence_risk": er,
                "test_suggestion": ce_item["test_suggestion"],
            })
    calibration["surviving_signal_counts"] = surviving_signal_counts
    calibration["surviving_equivalence_risk_counts"] = surviving_equiv_counts
    calibration["surviving_test_suggestions"] = surviving_test_suggestions

    if pinned_workers is not None:
        reported_workers = min(pinned_workers, max(1, len(sorted_mutants)))
    elif evaluated_now > 0:
        reported_workers = max(1, actual_peak_in_flight or controller.peak_workers)
    else:
        reported_workers = max(1, int(final_telemetry.get("peak_workers") or controller.peak_workers or 1))

    calibration["mutants_killed"] = killed
    calibration["mutants_survived"] = survived
    calibration["synth_workers"] = reported_workers
    calibration["synth_workers_mode"] = mode_label
    calibration["synth_workers_min"] = int(final_telemetry.get("min_workers", reported_workers))
    calibration["synth_workers_peak"] = int(final_telemetry.get("peak_workers", reported_workers))
    calibration["synth_checkpoint_reused"] = reused_count
    calibration["synth_wall_sec_per_mutant"] = float(final_telemetry.get("wall_sec_per_mutant", 0.0))
    calibration["synth_core_sec_mean"] = float(final_telemetry.get("mean_core_sec", 0.0))
    calibration["synth_core_sec_p50"] = float(final_telemetry.get("p50_core_sec", 0.0))
    calibration["synth_core_sec_p90"] = float(final_telemetry.get("p90_core_sec", 0.0))
    calibration["synth_elapsed_sec"] = round(run_wall_sec, 3)

    if eff_cs is not None:
        ci_ok, ci_err = plan_ir.verify_core_suite_ci_wiring(eff_cs, repo)
        if ci_ok:
            ci_ok, ci_err = _verify_budget_ci_execution_integrity(eff_cs, repo)
        if not ci_ok:
            if fail(
                lines,
                f"osmp:核心套件未接CI CALIBRATION_FAIL:CORE_SUITE_CI_UNWIRED — {ci_err} (✗R46)",
                "osmp:核心套件未接CI",
            ) != 0:
                hard_blocks.append({
                    "id": f"HB-CORECI-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:CORE_SUITE_CI_UNWIRED",
                    "file": (eff_cs.get("ci_manifests") or ["openspec/topology.json"])[0],
                    "message": f"常驻核心端到端套件未接入 CI 清单: {ci_err}",
                })
                _write_counterexamples(
                    cdir, plan["change"], base_commit, plan_sha, cand_sha,
                    cand_file_hashes, hard_blocks, counterexamples, calibration,
                )
                record_attempt(cdir, "synth", False, "; ".join(lines))
                return 1, lines, "\n".join(lines) + "\n"
        else:
            cs_rc, cs_out, cs_err, cs_elapsed = _run_core_suite_command(
                eff_cs["runner_command"], repo, eph_root,
            )
            calibration["core_suite_checked"] = True
            calibration["core_suite_ok"] = (cs_rc == 0)
            calibration["core_suite_elapsed_sec"] = round(cs_elapsed, 3)
            if cs_rc != 0:
                diag_tail = ((cs_err or "") + "\n" + (cs_out or "")).strip()[-500:]
                counterexamples.append({
                    "id": f"CE-CORE-{len(counterexamples) + 1:03d}",
                    "kind": "CORE_SUITE_REGRESSION",
                    "severity": "blocking",
                    "escalation": "agent_repair",
                    "file": (eff_cs.get("case_paths") or ["openspec/topology.json"])[0],
                    "line": 1,
                    "summary": f"CI 守护常驻核心端到端套件回归失败 (exit={cs_rc}): {diag_tail[:220]}",
                    "repro_input": eff_cs["runner_command"],
                    "base_output": "expected: CI-guarded core E2E suite exits 0",
                    "cand_output": f"exit={cs_rc}: {diag_tail}",
                })
            if eff_cs.get("product_budgets"):
                b_ok, b_records, b_errs = _evaluate_product_budgets(
                    eff_cs["product_budgets"], repo, tree_base_proj, eph_root, cand_sha, changed,
                )
                calibration["product_budgets"] = b_records
                calibration["product_budgets_ok"] = b_ok
                if not b_ok:
                    for b_err in b_errs:
                        counterexamples.append({
                            "id": f"CE-BUD-{len(counterexamples) + 1:03d}",
                            "kind": "PRODUCT_BUDGET_VIOLATION",
                            "severity": "blocking",
                            "escalation": "agent_repair",
                            "file": (eff_cs.get("ci_manifests") or ["openspec/topology.json"])[0],
                            "line": 1,
                            "summary": b_err,
                            "repro_input": "product_budgets",
                            "base_output": "expected: product budget measurement passes signed contract",
                            "cand_output": b_err,
                        })
    else:
        golden_dir = repo / "golden"
        if golden_dir.is_dir():
            has_golden_files = any(
                p.is_file() and p.name != ".DS_Store"
                for p in golden_dir.rglob("*")
            )
            if has_golden_files:
                cs_raw = plan.get("core_suite")
                cs_waive = cs_raw.get("waive_orphan_golden_reason") if isinstance(cs_raw, dict) else ""
                plan_waive = plan.get("waive_orphan_golden_reason")
                if (
                    not (isinstance(cs_waive, str) and cs_waive.strip())
                    and not (isinstance(plan_waive, str) and plan_waive.strip())
                ):
                    ci_err = "仓库存在非空 golden/ 目录但未声明有效 core_suite CI 守护契约"
                    if fail(
                        lines,
                        f"osmp:核心套件未接CI CALIBRATION_FAIL:CORE_SUITE_CI_UNWIRED — {ci_err} (✗R46)",
                        "osmp:核心套件未接CI",
                    ) != 0:
                        hard_blocks.append({
                            "id": f"HB-CORECI-{len(hard_blocks) + 1:03d}",
                            "code": "CALIBRATION_FAIL:CORE_SUITE_CI_UNWIRED",
                            "file": "golden",
                            "message": ci_err,
                        })
                        _write_counterexamples(
                            cdir, plan["change"], base_commit, plan_sha, cand_sha,
                            cand_file_hashes, hard_blocks, counterexamples, calibration,
                        )
                        record_attempt(cdir, "synth", False, "; ".join(lines))
                        return 1, lines, "\n".join(lines) + "\n"

    _save_synth_snapshots(eph_root, repo, cand_file_hashes)
    _write_counterexamples(
        cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes,
        hard_blocks, counterexamples, calibration, screen_only=False,
    )
    record_attempt(cdir, "synth", True, f"counterexamples={len(counterexamples)}")
    ok(
        lines,
        f"osmp:盲对抗合成与三大校准完成 counterexamples={len(counterexamples)} mutants={killed}/{len(valid_mutants_idx)}",
        "osmp:对抗合成完成",
    )
    summary_lines = [
        "SYNTH: OK",
        f"CHANGE: {plan['change']}",
        f"CAND_TREE_SHA256: {cand_sha}",
        f"COUNTEREXAMPLES: {len(counterexamples)}",
        f"MUTANTS_KILLED: {killed}/{len(valid_mutants_idx)}",
    ]
    if survived > 0:
        summary_lines.append(
            f"SURVIVING_TRIAGE: high={surviving_signal_counts['high']} "
            f"medium={surviving_signal_counts['medium']} "
            f"low={surviving_signal_counts['low']} "
            f"equiv_high={surviving_equiv_counts['high']} "
            f"equiv_medium={surviving_equiv_counts['medium']}"
        )
    summary_lines.extend(lines)
    summary = "\n".join(summary_lines) + "\n"
    return 0, lines, summary


def cmd_check_harness(change_dir, repo_root=None) -> tuple[int, list[str], str]:
    """零熔断轻量预检：不计 MAX_RETRY、不覆写 synth_checkpoint，一次核查探针卫生/R47隔离/diff_mutator覆盖与跨语言语法。"""
    import logical_view  # lazy import to avoid circular dependency

    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines: list[str] = []
    warnings: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines, "CHECK_HARNESS: FAILED\n" + "\n".join(lines) + "\n"

    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if lock_info["status"] != "SIGNED" or not lock_file.is_file():
        lines.append(f"FAIL osmp:变更未处于有效签字态 ({lock_info['status']})")
        return 1, lines, "CHECK_HARNESS: FAILED\n" + "\n".join(lines) + "\n"

    lock = json.loads(lock_file.read_text(encoding="utf-8"))
    base_commit = str(lock.get("base_commit") or "").strip()
    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)
    harness_dir = dirs["harness"]

    bad = 0
    checked_scripts = 0

    named_roles = (
        ("probe_slice", False),
        ("probe_trace", False),
        ("symptom_witness", False),
        ("blind_pbt", False),
        ("diff_mutator", False),
        ("mutant_prebuild", False),
    )
    seen_paths: set[Path] = set()
    sym_script = None
    pbt_script = None
    mutator_script = None
    chk_verify_scripts: list[Path] = []
    for role, is_v in named_roles:
        sp = _find_harness_script(harness_dir, role)
        if sp is None:
            continue
        seen_paths.add(sp.resolve())
        checked_scripts += 1
        if role == "symptom_witness":
            sym_script = sp
        elif role == "blind_pbt":
            pbt_script = sp
        elif role == "diff_mutator":
            mutator_script = sp
        is_fake, fake_reason = _is_fake_noop_script(sp)
        if is_fake:
            bad += fail(lines, f"osmp:探针脚本失格 {sp.name} 为假脚本: {fake_reason} (✗R46)", "osmp:探针脚本失格")
        h_errs, h_warns = _lint_harness_script_hygiene(sp, is_verify_script=is_v)
        for he in h_errs:
            bad += fail(lines, f"osmp:探针脚本失格 {he} (✗R46)", "osmp:探针脚本失格")
        warnings.extend(h_warns)

    for vp in sorted(harness_dir.glob("wo_*_verify*")):
        if not vp.is_file() or vp.resolve() in seen_paths:
            continue
        seen_paths.add(vp.resolve())
        chk_verify_scripts.append(vp)
        checked_scripts += 1
        is_fake, fake_reason = _is_fake_noop_script(vp)
        if is_fake:
            bad += fail(lines, f"osmp:探针脚本失格 {vp.name} 为假脚本: {fake_reason} (✗R46)", "osmp:探针脚本失格")
        h_errs, h_warns = _lint_harness_script_hygiene(vp, is_verify_script=True)
        for he in h_errs:
            bad += fail(lines, f"osmp:探针脚本失格 {he} (✗R46)", "osmp:探针脚本失格")
        warnings.extend(h_warns)

    if pbt_script is not None and pbt_script.is_file():
        pbt_raw = pbt_script.read_bytes()
        if b"\x00" not in pbt_raw[:8192]:
            pbt_text = pbt_raw.decode("utf-8", errors="replace")
            forbidden_tokens = [str(repo.resolve()), ".osmp", "OSMP_REPO"]
            if str(repo) not in forbidden_tokens and len(str(repo)) > 3:
                forbidden_tokens.append(str(repo))
            top_proc = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
                capture_output=True, text=True,
            )
            if top_proc.returncode == 0 and top_proc.stdout.strip():
                top_path = Path(top_proc.stdout.strip())
                for cand_top in (str(top_path.resolve()), str(top_path)):
                    if cand_top not in forbidden_tokens and len(cand_top) > 3:
                        forbidden_tokens.append(cand_top)
            leaked = [tok for tok in forbidden_tokens if tok in pbt_text]
            code_only_pbt = "\n".join(ln for ln in pbt_text.splitlines() if not ln.lstrip().startswith("#"))
            for rel_tok in ("../", "..\\", ".parents", "os.pardir"):
                if rel_tok in code_only_pbt and rel_tok not in leaked:
                    leaked.append(rel_tok)
            if (
                ".." not in leaked
                and re.search(
                    r"""(?:['"/\\])\.\.(?:['"/\\]|$)|(?:^|[;&|]|\bcd\s+)\.\.(?:$|[\s;&|])""",
                    code_only_pbt,
                    re.MULTILINE,
                )
            ):
                leaked.append("..")
            if leaked:
                bad += fail(
                    lines,
                    f"osmp:盲对抗视野泄露 harness/blind_pbt 源码包含禁止路径或相对越界 ({', '.join(leaked)}) (✗R47)",
                    "osmp:盲对抗视野泄露",
                )

    mutants_checked = 0
    syntax_err_count = 0
    reformat_exempt_count = 0
    mutatable_hunk_count = 0
    uncovered_hunk_count = 0
    uncovered_branch_count = 0
    sanitized_assert_count = 0

    if mutator_script is not None and base_commit and dirs["tree_base"].is_dir():
        tree_base_proj = _worktree_project_root(dirs["tree_base"], repo)
        chk_py_tree_cache: dict[str, ast.AST | None] = {}
        diff_hunks, _new_files = _parse_unified0_diff(
            repo, base_commit, rel_cdir=rel_cdir, py_tree_cache=chk_py_tree_cache
        )
        mutatable_hunks: list[dict] = []
        inline_spans_by_file: dict[str, list[tuple[int, int]]] = {}
        for rel_file in sorted(diff_hunks.keys()):
            if not _is_code_file(rel_file) or _is_test_file(rel_file):
                continue
            fpath_cand = repo / rel_file
            if fpath_cand.is_file():
                ispans = _detect_inline_test_spans(fpath_cand.read_text(encoding="utf-8", errors="replace"), rel_file)
                if ispans:
                    inline_spans_by_file[rel_file] = ispans
            for h in diff_hunks[rel_file]:
                if not h.get("substantive"):
                    continue
                if h.get("reformat_only"):
                    reformat_exempt_count += 1
                if h.get("mutatable", True):
                    mutatable_hunks.append(h)
        mutatable_hunk_count = len(mutatable_hunks)
        req_branches = _extract_production_diff_branches(
            repo,
            mutatable_hunks,
            inline_test_spans_by_file=inline_spans_by_file,
            py_tree_cache=chk_py_tree_cache,
        )

        chk_scratch = dirs["cache"] / f"check-scratch-{os.getpid()}"
        chk_mutants = dirs["cache"] / f"check-mutants-{os.getpid()}"
        try:
            if chk_mutants.exists():
                shutil.rmtree(chk_mutants, ignore_errors=True)
            chk_mutants.mkdir(parents=True, exist_ok=True)
            s_ok, s_err, _ = _sync_cand_to_scratch(repo, chk_scratch, base_commit, rel_cdir)
            if not s_ok:
                bad += fail(lines, f"osmp:变异探针失格 无法同步预检工作树: {s_err} (✗R46)", "osmp:变异探针失格")
            else:
                chk_scratch_proj = _worktree_project_root(chk_scratch, repo)
                m_rc, m_out, m_err = run_harness_script(
                    mutator_script,
                    ["--base", str(tree_base_proj), "--cand", str(chk_scratch_proj), "--out", str(chk_mutants)],
                    cwd=chk_scratch_proj,
                    eph_root=eph_root,
                )
                if m_rc != 0:
                    bad += fail(
                        lines,
                        f"osmp:变异探针失格 diff_mutator 预检执行失败 (exit={m_rc}): {(m_err or m_out).strip()[:280]} (✗R46)",
                        "osmp:变异探针失格",
                    )
                else:
                    mfile_json = chk_mutants / "manifest.json"
                    raw_mutants = None
                    if not mfile_json.is_file():
                        bad += fail(lines, "osmp:变异探针失格 diff_mutator 缺失 manifest.json (✗R46)", "osmp:变异探针失格")
                    else:
                        try:
                            loaded_m = json.loads(mfile_json.read_text(encoding="utf-8"))
                            if isinstance(loaded_m, dict) and isinstance(loaded_m.get("mutants"), list):
                                raw_mutants = loaded_m["mutants"]
                            elif isinstance(loaded_m, list):
                                raw_mutants = loaded_m
                            else:
                                raise ValueError("manifest 须为数组或含 mutants 数组的对象")
                        except (OSError, ValueError) as exc:
                            bad += fail(lines, f"osmp:变异探针失格 manifest.json 非法: {exc} (✗R46)", "osmp:变异探针失格")

                    if raw_mutants is not None:
                        chk_corpus = _build_verifier_assertion_corpus(
                            chk_scratch_proj, chk_verify_scripts, sym_script=sym_script, pbt_script=pbt_script
                        )
                        orig_cache: dict[str, tuple[bytes, str]] = {}
                        covered_hunks: set[int] = set()
                        valid_touched_by_file: dict[str, set[int]] = {}
                        chk_staged: list[tuple[str, str, list[int]]] = []
                        chk_items_by_file: dict[str, list[tuple[int, str, bool]]] = {}
                        for idx_m, m in enumerate(raw_mutants):
                            if not isinstance(m, dict):
                                bad += fail(lines, f"osmp:变异探针失格 manifest[{idx_m}] 非对象 (✗R46)", "osmp:变异探针失格")
                                continue
                            mid = str(m.get("id") or f"M{idx_m + 1:03d}")
                            mf = _norm_rel(str(m.get("file") or ""))
                            pname = str(m.get("patch") or "").strip()
                            ppath = (chk_mutants / pname).resolve() if pname else None
                            if not mf or ppath is None or not ppath.is_file():
                                bad += fail(lines, f"osmp:变异探针失格 变异体 {mid} 缺少文件或补丁 ({pname}) (✗R46)", "osmp:变异探针失格")
                                continue
                            ptxt = ppath.read_text(encoding="utf-8", errors="replace")
                            touched_map, is_z = _parse_patch_touched_lines(ptxt)
                            t_lines = sorted(touched_map.get(mf) or ())
                            if not t_lines:
                                bad += fail(lines, f"osmp:变异探针失格 变异体 {mid} 补丁未修改 {mf} (✗R46)", "osmp:变异探针失格")
                                continue
                            if _is_test_file(mf) or (mf in inline_spans_by_file and _all_lines_in_spans(t_lines, inline_spans_by_file[mf])):
                                continue
                            raw_ea = str(m.get("expected_assertion") or "").strip()
                            if raw_ea:
                                _san_ea, was_san = _sanitize_mutant_expected_assertion(raw_ea, chk_corpus)
                                if was_san:
                                    sanitized_assert_count += 1
                            if mf not in orig_cache:
                                tfp = chk_scratch_proj / mf
                                ob = tfp.read_bytes() if tfp.is_file() else b""
                                orig_cache[mf] = (ob, _normalized_code_sha256(ob, mf))
                            st_idx = len(chk_staged)
                            chk_staged.append((mid, mf, t_lines))
                            chk_items_by_file.setdefault(mf, []).append((st_idx, ptxt, is_z))

                        chk_mem_res = _prevalidate_mutants_in_memory_parallel(chk_items_by_file, orig_cache)
                        for st_idx, (mid, mf, t_lines) in enumerate(chk_staged):
                            mem_ok, _use_z, norm_changed, syn_ok, syn_err = chk_mem_res.get(
                                st_idx, (False, False, False, True, "")
                            )
                            if not mem_ok:
                                bad += fail(lines, f"osmp:变异探针失格 变异体 {mid} 补丁上下文失配 ({mf}:{t_lines[0]}) (✗R46)", "osmp:变异探针失格")
                                continue
                            mutants_checked += 1
                            if not norm_changed:
                                bad += fail(lines, f"osmp:变异探针失格 变异体 {mid} 为纯注释/空白假变异 ({mf}:{t_lines[0]}) (✗R46)", "osmp:变异探针失格")
                                continue
                            if not syn_ok:
                                syntax_err_count += 1
                                bad += fail(lines, f"osmp:变异探针失格 变异体 {mid} 语法预检失败: {syn_err} (✗R46)", "osmp:变异探针失格")
                                continue
                            valid_touched_by_file.setdefault(mf, set()).update(t_lines)
                            for hi, sh in enumerate(mutatable_hunks):
                                if sh["file"] == mf and any(sh["cand_start"] <= ln <= sh["cand_end"] for ln in t_lines):
                                    covered_hunks.add(hi)

                        for hi, sh in enumerate(mutatable_hunks):
                            if hi not in covered_hunks:
                                uncovered_hunk_count += 1
                                snippet = " | ".join(ln.strip() for ln in (sh.get("added_lines") or [])[:2] if ln.strip())[:100]
                                bad += fail(
                                    lines,
                                    f"osmp:变异探针失格 Diff Hunk {sh['file']}:{sh['cand_start']}-{sh['cand_end']} 未被有效变异体覆盖 (snippet={snippet!r}) (✗R46)",
                                    "osmp:变异探针失格",
                                )
                        for br in req_branches:
                            tl = valid_touched_by_file.get(br["file"]) or set()
                            if not any(br["start_line"] <= ln <= br["end_line"] for ln in tl):
                                uncovered_branch_count += 1
                                bad += fail(
                                    lines,
                                    f"osmp:变异探针失格 生产分支 {br['id']} 未被语法有效的变异体覆盖 (✗R46)",
                                    "osmp:变异探针失格",
                                )
        finally:
            if chk_scratch.exists():
                try:
                    _remove_worktree(repo, chk_scratch)
                except Exception:
                    pass
                shutil.rmtree(chk_scratch, ignore_errors=True)
            if chk_mutants.exists():
                shutil.rmtree(chk_mutants, ignore_errors=True)

    if sanitized_assert_count > 0:
        warnings.append(
            f"NOTE: sanitized {sanitized_assert_count} unbound expected_assertion descriptions not present in verifiers"
        )

    missing_proven_orders = _find_missing_proven_verify_orders(harness_dir, proven_orders_v3(cdir))
    if missing_proven_orders:
        preview = ", ".join(wo_id for wo_id, _ in missing_proven_orders[:8]) + (
            f" (+{len(missing_proven_orders) - 8} more)" if len(missing_proven_orders) > 8 else ""
        )
        warnings.append(
            f"缺失已证工单仓外验证脚本 {len(missing_proven_orders)} 份 ({preview})；"
            "synth 将自动为对应触及文件挂载只读包级原生单测兜底（可通过 OSMP_SYNTH_FALLBACK_PKG_TEST=0 关闭）"
        )

    header = "CHECK_HARNESS: OK" if bad == 0 else "CHECK_HARNESS: FAILED"
    summary_lines = [
        header,
        f"CHANGE: {plan['change']}",
        f"SCRIPTS_CHECKED: {checked_scripts}",
        f"MUTATABLE_HUNKS: {mutatable_hunk_count} (reformat_only_exempted={reformat_exempt_count})",
        f"MUTANTS_PRECHECKED: {mutants_checked} (syntax_errors={syntax_err_count}, uncovered_hunks={uncovered_hunk_count}, uncovered_branches={uncovered_branch_count})",
        *(
            [f"MISSING_PROVEN_VERIFIERS: {len(missing_proven_orders)}"]
            if missing_proven_orders
            else []
        ),
        f"WARNINGS: {len(warnings)}",
        *[f"WARN: {w}" for w in warnings],
        "FUSE_IMPACT: NONE (zero-fuse preflight)",
    ]
    if bad == 0:
        ok(
            lines,
            f"osmp:探针与变异器预检全绿 scripts={checked_scripts} mutants={mutants_checked} reformat_exempt={reformat_exempt_count}",
            "osmp:探针预检通过",
        )
    summary_lines.extend(lines)
    return (0 if bad == 0 else 1), lines, "\n".join(summary_lines) + "\n"


# ---------------------------------------------------------------------------
# 6. apply_rulings & cmd_rule
# ---------------------------------------------------------------------------

def apply_rulings(change_dir, rulings_input, repo_root=None) -> tuple[int, list[str]]:
    """校验并落盘 Stage-B 反例裁决至 .osmp/rulings.json；含 reject 时撤销对应 proven 收据以退回 S2。"""
    cdir = Path(change_dir).resolve()
    _ = _infer_repo_root(cdir, repo_root)
    lines: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines
    plan_sha = plan_ir.semantic_hash(plan)

    ce_file = cdir / ".osmp" / "counterexamples.json"
    if not ce_file.is_file():
        if fail(lines, "osmp:反例裁决非法 缺失 .osmp/counterexamples.json，请先运行 osmp synth (✗R48)", "osmp:反例裁决非法") != 0:
            return 1, lines
        return 0, lines

    try:
        ce_data = json.loads(ce_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        if fail(lines, f"osmp:反例裁决非法 .osmp/counterexamples.json 损坏: {exc} (✗R48)", "osmp:反例裁决非法") != 0:
            return 1, lines
        return 0, lines

    if ce_data.get("hard_blocks"):
        if fail(
            lines,
            f"osmp:反例裁决非法 存在 {len(ce_data['hard_blocks'])} 条物理硬校准阻断项，禁止裁决或豁免 (✗R48)",
            "osmp:反例裁决非法",
        ) != 0:
            return 1, lines
        return 0, lines

    raw_items = rulings_input
    if isinstance(raw_items, str):
        try:
            raw_items = json.loads(raw_items)
        except ValueError as exc:
            if fail(lines, f"osmp:反例裁决非法 rulings JSON 解析失败: {exc} (✗R48)", "osmp:反例裁决非法") != 0:
                return 1, lines
            return 0, lines

    if isinstance(raw_items, dict) and isinstance(raw_items.get("rulings"), list):
        raw_list = raw_items["rulings"]
    elif isinstance(raw_items, list):
        raw_list = raw_items
    else:
        if fail(lines, "osmp:反例裁决非法 rulings_input 须为数组或含 rulings 数组的对象 (✗R48)", "osmp:反例裁决非法") != 0:
            return 1, lines
        return 0, lines

    ce_list = ce_data.get("counterexamples") or []
    ce_by_id = {str(c["id"]): c for c in ce_list if isinstance(c, dict) and c.get("id")}
    human_ce_ids = {cid for cid, ce in ce_by_id.items() if _requires_blocking_closure(ce)}
    bad = 0
    seen_ids: set[str] = set()
    normalized_rulings: list[dict] = []

    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            bad += fail(lines, f"osmp:反例裁决非法 rulings[{idx}] 必须为对象 (✗R48)", "osmp:反例裁决非法")
            continue
        cid = str(item.get("counterexample_id") or item.get("id") or "").strip()
        if not cid or cid not in ce_by_id:
            bad += fail(lines, f"osmp:反例裁决非法 rulings[{idx}] 引用了未知反例 ID '{cid}' (✗R48)", "osmp:反例裁决非法")
            continue
        if cid in seen_ids:
            bad += fail(lines, f"osmp:反例裁决非法 反例 ID '{cid}' 重复裁决 (✗R48)", "osmp:反例裁决非法")
            continue
        seen_ids.add(cid)

        decision = str(item.get("decision") or "").strip()
        if decision not in _VALID_DECISIONS:
            bad += fail(lines, f"osmp:反例裁决非法 反例 {cid} 的 decision='{decision}' 不在 reject|waive|fold_as_law 中 (✗R48)", "osmp:反例裁决非法")
            continue

        reason = item.get("reason", "")
        law_kind = str(item.get("law_kind") or "").strip()
        law_target = str(item.get("law_target") or "").strip()

        if decision == "waive":
            if not isinstance(reason, str) or not reason.strip():
                bad += fail(lines, f"osmp:反例裁决非法 反例 {cid} 选择 waive 时必须填写非空 reason (✗R48)", "osmp:反例裁决非法")
                continue
        elif decision == "fold_as_law":
            if law_kind not in _VALID_LAW_KINDS:
                bad += fail(
                    lines,
                    f"osmp:反例裁决非法 反例 {cid} 选择 fold_as_law 时 law_kind='{law_kind}' 须为 type_or_visibility|entry_assertion|topology_rule (✗R48)",
                    "osmp:反例裁决非法",
                )
                continue
            if not law_target:
                bad += fail(lines, f"osmp:反例裁决非法 反例 {cid} 选择 fold_as_law 时必须填写非空 law_target (✗R48)", "osmp:反例裁决非法")
                continue

        norm_notes: list[dict] = []
        if "notes" in item and item["notes"] is not None:
            raw_notes = item["notes"]
            if not isinstance(raw_notes, list):
                bad += fail(lines, f"osmp:反例裁决非法 反例 {cid} 的 notes 应为数组 (✗R48)", "osmp:反例裁决非法")
                continue
            notes_ok = True
            for n_idx, note in enumerate(raw_notes):
                if isinstance(note, str):
                    body_text = note.strip()
                    if body_text:
                        norm_notes.append({"body": body_text})
                    continue
                if not isinstance(note, dict):
                    bad += fail(
                        lines,
                        f"osmp:反例裁决非法 反例 {cid} 的 notes[{n_idx}] 应为对象或非空字符串 (✗R48)",
                        "osmp:反例裁决非法",
                    )
                    notes_ok = False
                    continue
                body_raw = note.get("body")
                if not isinstance(body_raw, str) or not body_raw.strip():
                    bad += fail(
                        lines,
                        f"osmp:反例裁决非法 反例 {cid} 的 notes[{n_idx}] 缺少非空 body (✗R48)",
                        "osmp:反例裁决非法",
                    )
                    notes_ok = False
                    continue
                entry: dict = {"body": body_raw.strip()}
                for str_key in ("id", "file", "node_id", "unit_id", "panel_id", "fingerprint"):
                    val = note.get(str_key)
                    if isinstance(val, str) and val.strip():
                        entry[str_key] = val.strip()
                if isinstance(note.get("quote"), str) and note["quote"]:
                    entry["quote"] = note["quote"]
                line_val = note.get("line")
                if line_val is not None and not isinstance(line_val, bool):
                    if isinstance(line_val, int):
                        entry["line"] = line_val
                    elif isinstance(line_val, str) and line_val.strip():
                        entry["line"] = line_val.strip()
                norm_notes.append(entry)
            if not notes_ok:
                continue

        rec = {
            "counterexample_id": cid,
            "decision": decision,
            "reason": reason.strip() if isinstance(reason, str) else "",
        }
        if decision == "fold_as_law":
            rec["law_kind"] = law_kind
            rec["law_target"] = law_target
        if item.get("wo_id"):
            rec["wo_id"] = str(item["wo_id"]).strip()
        if norm_notes:
            rec["notes"] = norm_notes
        normalized_rulings.append(rec)

    missing_ids = sorted(human_ce_ids - seen_ids)
    for mcid in missing_ids:
        bad += fail(lines, f"osmp:反例裁决非法 缺失对反例 {mcid} 的裁决 (✗R48)", "osmp:反例裁决非法")

    if bad != 0:
        return 1, lines

    for ecid in sorted(set(ce_by_id.keys()) - human_ce_ids - seen_ids):
        ece = ce_by_id[ecid]
        normalized_rulings.append({
            "counterexample_id": ecid,
            "decision": "waive",
            "reason": str(ece.get("default_waive_reason") or "工程项自动闭环"),
            "auto_closed": True,
        })

    ce_sha = _sha256_file(ce_file)
    rulings_doc = {
        "schema_version": 3,
        "change": plan["change"],
        "plan_sha256": plan_sha,
        "counterexamples_sha256": ce_sha,
        "ruled_at": _utc_now(),
        "rulings": sorted(normalized_rulings, key=lambda r: r["counterexample_id"]),
    }
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    (osmp_dir / "rulings.json").write_text(
        json.dumps(rulings_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    rejected = [r for r in normalized_rulings if r["decision"] == "reject"]
    revoked_wos: set[str] = set()
    if rejected:
        proven_orders = proven_orders_v3(cdir)
        for r in rejected:
            matched: set[str] = set()
            if r.get("wo_id") and r["wo_id"] in proven_orders:
                matched.add(r["wo_id"])
            ce_obj = ce_by_id.get(r["counterexample_id"], {})
            ce_file_rel = _norm_rel(ce_obj.get("file", ""))
            if not matched and ce_file_rel:
                for wo_id, pdata in proven_orders.items():
                    touches = pdata.get("touches") or []
                    fhashes = pdata.get("file_hashes") or {}
                    if _matches_whitelist(ce_file_rel, touches) or ce_file_rel in fhashes:
                        matched.add(wo_id)
            if not matched and proven_orders:
                # 若无法精确归属单张工单，撤销所有已证收据以确保确定性回退至 S2_SANDBOX_EXEC
                matched.update(proven_orders.keys())
            revoked_wos.update(matched)

        proven_dir = cdir / ".osmp" / "proven"
        for wo_id in sorted(revoked_wos):
            pf = proven_dir / f"{wo_id}.json"
            if pf.is_file():
                pf.unlink()

    _try_render_html(cdir)
    ok(
        lines,
        f"osmp:反例裁决已落盘 total={len(normalized_rulings)} rejected={len(rejected)} revoked_wos={len(revoked_wos)}",
        "osmp:反例裁决完成",
    )
    return 0, lines


def cmd_rule(change_dir, rulings_input, repo_root=None) -> tuple[int, list[str], str]:
    """CLI 包装：支持 JSON 串、文件路径或 Python 对象并输出结构化摘要。"""
    parsed = rulings_input
    if isinstance(rulings_input, (str, Path)):
        text = str(rulings_input).strip()
        p = Path(text)
        if text and not text.startswith(("{", "[")) and p.is_file():
            parsed = p.read_text(encoding="utf-8")
    rc, lines = apply_rulings(change_dir, parsed, repo_root=repo_root)
    header = "RULE: OK" if rc == 0 else "RULE: REJECTED"
    return rc, lines, "\n".join([header, *lines]) + "\n"


# ---------------------------------------------------------------------------
# 7. 铁律内化核验、定长状态折叠与物理焚毁（check_fold_laws_ready & cmd_fold）
# ---------------------------------------------------------------------------

def _parse_edge_target(law_target: str) -> tuple[str, str] | None:
    cleaned = law_target.strip()
    if cleaned.lower().startswith("forbid:"):
        cleaned = cleaned[7:].strip()
    if "->" in cleaned:
        parts = [p.strip() for p in cleaned.split("->", 1)]
        if parts[0] and parts[1]:
            return parts[0], parts[1]
    return None


def _topology_records_law(topo: dict, law_target: str) -> bool:
    target = law_target.strip()
    for law in topo.get("laws") or []:
        if isinstance(law, str) and law.strip() == target:
            return True
        if isinstance(law, dict):
            for key in ("target", "law_target", "rule", "id"):
                if str(law.get(key) or "").strip() == target:
                    return True
    edge_pair = _parse_edge_target(target)
    if edge_pair is not None:
        src_t, dst_t = edge_pair
        for fe in topo.get("forbidden_edges") or []:
            if isinstance(fe, (list, tuple)) and len(fe) == 2:
                if str(fe[0]).strip() == src_t and str(fe[1]).strip() == dst_t:
                    return True
            elif isinstance(fe, dict):
                f_src = str(fe.get("from") or fe.get("src") or "").strip()
                f_dst = str(fe.get("to") or fe.get("dst") or "").strip()
                if f_src == src_t and f_dst == dst_t:
                    return True
    return False


def _symbol_belongs_to_selector(sym_id: str, sym_by_id: dict[str, dict], selector: str, mod_prefixes: dict[str, str]) -> bool:
    sel = selector.strip()
    if not sel:
        return False
    if sym_id == sel or sym_id.startswith(sel + ".") or sym_id.startswith(sel + ":") or sym_id.startswith(sel + "/"):
        return True
    sym = sym_by_id.get(sym_id)
    if sym is None:
        return False
    sfile = _norm_rel(sym.get("file", ""))
    pref = mod_prefixes.get(sel, "")
    if pref and _matches_whitelist(sfile, [pref]):
        return True
    return _matches_whitelist(sfile, [sel])


def _check_topology_graph_violations(topo: dict, plan: dict, cand_graph: dict, extra_targets: list[str]) -> list[str]:
    mod_prefixes: dict[str, str] = {}
    for src in (topo.get("modules") or [], (plan.get("architecture") or {}).get("modules") or []):
        for mod in src:
            if isinstance(mod, dict) and mod.get("id") and mod.get("path_prefix"):
                mod_prefixes[str(mod["id"]).strip()] = _norm_rel(mod["path_prefix"])

    forbidden_pairs: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    def add_pair(a: str, b: str):
        pair = (a.strip(), b.strip())
        if pair[0] and pair[1] and pair not in seen_pairs:
            seen_pairs.add(pair)
            forbidden_pairs.append(pair)

    for fe in topo.get("forbidden_edges") or []:
        if isinstance(fe, (list, tuple)) and len(fe) == 2:
            add_pair(str(fe[0]), str(fe[1]))
        elif isinstance(fe, dict):
            add_pair(str(fe.get("from") or fe.get("src") or ""), str(fe.get("to") or fe.get("dst") or ""))
    for lt in extra_targets:
        pair = _parse_edge_target(lt)
        if pair is not None:
            add_pair(pair[0], pair[1])

    if not forbidden_pairs:
        return []

    sym_by_id = {s["id"]: s for s in cand_graph.get("symbols") or []}
    all_edges: list[tuple[str, str, str]] = []
    for caller, callee in cand_graph.get("call_edges") or []:
        all_edges.append((caller, callee, "call"))
    rw_by_ch: dict[str, dict[str, list[str]]] = {}
    for rw in cand_graph.get("state_rw") or []:
        rw_by_ch.setdefault(rw["channel"], {"read": [], "write": []})[rw["op"]].append(rw["symbol"])
    for ch, ops in sorted(rw_by_ch.items()):
        for w in sorted(set(ops["write"])):
            for r in sorted(set(ops["read"])):
                if w != r:
                    all_edges.append((w, r, f"state_rw:{ch}"))

    violations: list[str] = []
    for src_sel, dst_sel in forbidden_pairs:
        for u, v, kind in all_edges:
            if (
                _symbol_belongs_to_selector(u, sym_by_id, src_sel, mod_prefixes)
                and _symbol_belongs_to_selector(v, sym_by_id, dst_sel, mod_prefixes)
            ):
                violations.append(f"{src_sel}->{dst_sel} 被 {u} -[{kind}]-> {v} 违背")
    return violations


def _extract_symbol_snippet(text: str, symbol: str) -> tuple[bool, str]:
    if not symbol:
        return True, text
    lines = text.splitlines()
    def_re = re.compile(
        rf"^\s*(?:async\s+def|def|class|func|fn|pub\s+(?:\([^)]*\)\s+)?fn|export\s+(?:default\s+)?(?:async\s+)?function|function|const|let|var)\s+(?:\([^)]*\)\s+)?{re.escape(symbol)}\b"
    )
    for idx, ln in enumerate(lines):
        if def_re.search(ln):
            indent = len(ln) - len(ln.lstrip(" "))
            if ln.rstrip().endswith(":"):
                buf = [ln]
                for j in range(idx + 1, len(lines)):
                    cur = lines[j]
                    if cur.strip() and (len(cur) - len(cur.lstrip(" "))) <= indent and not cur.lstrip().startswith("#"):
                        break
                    buf.append(cur)
                return True, "\n".join(buf)
            if "{" in ln:
                buf = []
                depth = 0
                opened = False
                for j in range(idx, len(lines)):
                    cur = lines[j]
                    buf.append(cur)
                    depth += cur.count("{") - cur.count("}")
                    if "{" in cur:
                        opened = True
                    if opened and depth <= 0:
                        break
                return True, "\n".join(buf)
            return True, "\n".join(lines[idx:min(len(lines), idx + 30)])

    word_re = re.compile(rf"\b{re.escape(symbol)}\b")
    for idx, ln in enumerate(lines):
        if not ln.lstrip().startswith(("#", "//", "*")) and word_re.search(ln):
            lo = max(0, idx - 5)
            hi = min(len(lines), idx + 25)
            return True, "\n".join(lines[lo:hi])
    return False, ""


def _check_code_law_in_file(
    repo: Path,
    tree_base: Path,
    law_kind: str,
    law_target: str,
    cand_file_hashes: dict[str, str],
    eph_root: Path | None = None,
) -> tuple[bool, str]:
    if "#" in law_target:
        raw_file, symbol = law_target.split("#", 1)
    else:
        raw_file, symbol = law_target, ""
    rel_file = _norm_rel(raw_file)
    symbol = symbol.strip()
    fpath = repo / rel_file
    if not rel_file or not fpath.is_file():
        return False, f"目标生产文件不存在: {rel_file}"

    cur_hash = _file_hash_or_absent(fpath)
    synth_hash = cand_file_hashes.get(rel_file)
    if synth_hash is None:
        synth_hash = _file_hash_or_absent(tree_base / rel_file) if tree_base.is_dir() else ""
    if synth_hash and cur_hash == synth_hash:
        return False, f"目标文件 {rel_file} 自 osmp synth 后尚未发生铁律内化修改"

    text = fpath.read_text(encoding="utf-8", errors="replace")
    found_sym, cur_snippet = _extract_symbol_snippet(text, symbol)
    if not found_sym:
        return False, f"目标文件 {rel_file} 中未找到符号 {symbol}"

    baseline_file: Path | None = None
    if eph_root is not None:
        snap_candidate = Path(eph_root).resolve() / "synth-snapshot" / rel_file
        if snap_candidate.is_file():
            baseline_file = snap_candidate
    if baseline_file is None and tree_base.is_dir():
        base_candidate = tree_base / rel_file
        if base_candidate.is_file():
            baseline_file = base_candidate

    guard_re = _ENTRY_ASSERTION_RE if law_kind == "entry_assertion" else _TYPE_VISIBILITY_RE
    old_found_sym = False
    old_snippet = ""
    if baseline_file is not None:
        old_text = baseline_file.read_text(encoding="utf-8", errors="replace")
        old_found_sym, old_snippet = _extract_symbol_snippet(old_text, symbol)

    if old_found_sym:
        old_lines = old_snippet.splitlines()
        cur_lines = cur_snippet.splitlines()
        added_raw: list[str] = []
        for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, cur_lines).get_opcodes():
            if tag in ("insert", "replace"):
                added_raw.extend(cur_lines[j1:j2])
        added_code_lines: list[str] = []
        in_block = False
        for ln in added_raw:
            is_trivial, in_block = _is_comment_or_blank_line(ln, in_block)
            if not is_trivial:
                added_code_lines.append(ln)
        if not added_code_lines or not guard_re.search("\n".join(added_code_lines)):
            return False, f"目标锚点 {law_target} 自 osmp synth 后的新增代码行中未检测到显式 {law_kind} 防护构造"
        return True, ""

    code_lines: list[str] = []
    in_block = False
    for ln in cur_snippet.splitlines():
        is_trivial, in_block = _is_comment_or_blank_line(ln, in_block)
        if not is_trivial:
            code_lines.append(ln)
    if not guard_re.search("\n".join(code_lines)):
        return False, f"目标锚点 {law_target} 中未检测到显式 {law_kind} 防护构造（断言/守卫/类型/可见性）"
    return True, ""


def _load_valid_rulings_for_ce(cdir: Path, plan_sha: str, ce_file: Path) -> tuple[dict | None, str]:
    rulings_file = cdir / ".osmp" / "rulings.json"
    if not rulings_file.is_file():
        return None, "缺失 .osmp/rulings.json"
    try:
        rdata = json.loads(rulings_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f".osmp/rulings.json 损坏: {exc}"
    if not isinstance(rdata, dict):
        return None, ".osmp/rulings.json 根结构非法"
    if rdata.get("plan_sha256") != plan_sha:
        return None, "rulings.json 绑定的 plan_sha256 已漂移"
    if rdata.get("counterexamples_sha256") != _sha256_file(ce_file):
        return None, "rulings.json 绑定的 counterexamples_sha256 已漂移"
    return rdata, ""


def _allowed_post_synth_files(rulings: list[dict]) -> set[str]:
    allowed: set[str] = set()
    for r in rulings:
        if r.get("decision") != "fold_as_law":
            continue
        lk = r.get("law_kind")
        lt = str(r.get("law_target") or "").strip()
        if lk == "topology_rule":
            allowed.add("openspec/topology.json")
        elif lk in ("type_or_visibility", "entry_assertion") and lt:
            rel = _norm_rel(lt.split("#", 1)[0])
            if rel:
                allowed.add(rel)
    return allowed


def _unexpected_post_synth_drifts(
    repo: Path,
    tree_base: Path,
    base_commit: str,
    rel_cdir: str,
    ce_data: dict,
    allowed_files: set[str],
) -> list[str]:
    cur_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
    if cur_sha == ce_data.get("cand_tree_sha256", ""):
        return []
    recorded = ce_data.get("cand_file_hashes")
    if not isinstance(recorded, dict):
        return ["<tree-drifted>"] if not allowed_files else []
    changed_now = set(_candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir))
    all_keys = sorted(changed_now | set(recorded.keys()))
    drifts: list[str] = []
    for rel in all_keys:
        if rel in allowed_files or _is_model_publish_internal_rel(rel):
            continue
        cur_h = _file_hash_or_absent(repo / rel)
        prev_h = recorded.get(rel)
        if prev_h is None:
            prev_h = _file_hash_or_absent(tree_base / rel) if tree_base.is_dir() else "__ABSENT__"
        if cur_h != prev_h:
            drifts.append(rel)
    return drifts


def check_fold_laws_ready(cdir: Path, repo: Path, plan: dict) -> tuple[bool, list[str]]:
    """无副作用检查全部 fold_as_law 裁决是否已内化落盘，返回 (ready, unmet_reasons)。"""
    cdir_p = Path(cdir).resolve()
    repo_p = Path(repo).resolve()
    ce_file = cdir_p / ".osmp" / "counterexamples.json"
    if not ce_file.is_file():
        return False, ["缺失 .osmp/counterexamples.json"]
    try:
        ce_data = json.loads(ce_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, [".osmp/counterexamples.json 损坏"]

    ce_cal = ce_data.get("calibration") if isinstance(ce_data.get("calibration"), dict) else {}
    if ce_data.get("screen_only") is True or ce_cal.get("screen_only") is True:
        return False, ["快筛结果携带 screen_only 水印，禁止折叠，请先运行不带 --screen 的完整 osmp synth"]

    plan_sha = plan_ir.semantic_hash(plan)
    human_ces = [c for c in (ce_data.get("counterexamples") or []) if _requires_blocking_closure(c)]
    rulings_file = cdir_p / ".osmp" / "rulings.json"
    if not human_ces and not rulings_file.is_file():
        return True, []
    rdata, rerr = _load_valid_rulings_for_ce(cdir_p, plan_sha, ce_file)
    if rdata is None:
        if human_ces or rulings_file.is_file():
            return False, [rerr]
        return True, []

    fold_laws = [r for r in (rdata.get("rulings") or []) if r.get("decision") == "fold_as_law"]
    if not fold_laws:
        return True, []

    eph_root = ephemeral_root_of(repo_p, plan["change"])
    tree_base = _worktree_project_root(eph_root / "tree-base", repo_p)
    cand_file_hashes = ce_data.get("cand_file_hashes") if isinstance(ce_data.get("cand_file_hashes"), dict) else {}
    unmet: list[str] = []

    topo_file = repo_p / "openspec" / "topology.json"
    topo_data = None
    if topo_file.is_file():
        try:
            topo_data = json.loads(topo_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            topo_data = None

    for r in fold_laws:
        cid = r.get("counterexample_id", "?")
        lk = r.get("law_kind", "")
        lt = str(r.get("law_target") or "").strip()
        if lk == "topology_rule":
            if not isinstance(topo_data, dict) or not _topology_records_law(topo_data, lt):
                unmet.append(f"{cid}: openspec/topology.json 未落盘拓扑铁律 {lt}")
        elif lk in ("type_or_visibility", "entry_assertion"):
            ok_law, reason = _check_code_law_in_file(repo_p, tree_base, lk, lt, cand_file_hashes, eph_root=eph_root)
            if not ok_law:
                unmet.append(f"{cid}: {reason}")
        else:
            unmet.append(f"{cid}: 未知铁律载体 {lk}")

    return (len(unmet) == 0), unmet


def _build_folded_topology_snapshot(repo: Path, plan: dict, cand_graph: dict, fold_laws: list[dict]) -> dict:
    topo_file = repo / "openspec" / "topology.json"
    existing = {}
    if topo_file.is_file():
        try:
            loaded = json.loads(topo_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            existing = {}

    # 合并模块并按当前物理代码存在性裁剪已删除模块，维持 O(|M|) 定长体积
    mods_by_id: dict[str, dict] = {}
    for m in existing.get("modules") or []:
        if isinstance(m, dict) and m.get("id"):
            mods_by_id[str(m["id"]).strip()] = dict(m)

    arch = plan.get("architecture") if isinstance(plan.get("architecture"), dict) else {}
    for m in arch.get("modules") or []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        mid = str(m["id"]).strip()
        op = m.get("op", "keep")
        if op == "remove":
            mods_by_id.pop(mid, None)
            continue
        entry = {
            "id": mid,
            "path_prefix": _norm_rel(m.get("path_prefix", "")),
        }
        if m.get("role"):
            entry["role"] = str(m["role"])
        if m.get("responsibility"):
            entry["responsibility"] = str(m["responsibility"])
        if m.get("ports"):
            entry["ports"] = m["ports"]
        mods_by_id[mid] = entry

    active_modules = []
    active_mod_ids: set[str] = set()
    for mid in sorted(mods_by_id.keys()):
        mod = mods_by_id[mid]
        pref = _norm_rel(mod.get("path_prefix", ""))
        if pref and not (repo / pref).exists():
            continue
        sym_count = sum(
            1 for s in (cand_graph.get("symbols") or [])
            if pref and _matches_whitelist(s.get("file", ""), [pref])
        )
        mod["symbol_count"] = sym_count
        active_modules.append(mod)
        active_mod_ids.add(mid)

    # 合并 state_ownership（裁剪移除或已失效模块）
    own_by_key: dict[str, dict] = {}
    for item in existing.get("state_ownership") or []:
        if isinstance(item, dict):
            key = str(item.get("id") or item.get("state") or "").strip()
            if key:
                own_by_key[key] = dict(item)
    for item in arch.get("state_ownership") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("id") or item.get("state") or "").strip()
        if not key:
            continue
        if item.get("op") == "remove":
            own_by_key.pop(key, None)
            continue
        own_by_key[key] = {k: v for k, v in item.items() if k != "leaves"}
    active_ownership = []
    for k in sorted(own_by_key.keys()):
        owner = str(own_by_key[k].get("owner_module") or own_by_key[k].get("owner") or "").strip()
        if not owner or not active_mod_ids or owner in active_mod_ids:
            active_ownership.append(own_by_key[k])

    # 合并去重 forbidden_edges
    fe_seen: set[tuple[str, str]] = set()
    forbidden_edges = []

    def add_fe(fe_item):
        if isinstance(fe_item, (list, tuple)) and len(fe_item) == 2:
            pair = (str(fe_item[0]).strip(), str(fe_item[1]).strip())
        elif isinstance(fe_item, dict):
            pair = (str(fe_item.get("from") or fe_item.get("src") or "").strip(), str(fe_item.get("to") or fe_item.get("dst") or "").strip())
        else:
            return
        if pair[0] and pair[1] and pair not in fe_seen:
            fe_seen.add(pair)
            forbidden_edges.append([pair[0], pair[1]])

    for fe in existing.get("forbidden_edges") or []:
        add_fe(fe)
    for fe in arch.get("forbidden_edges") or []:
        add_fe(fe)
    for r in fold_laws:
        if r.get("law_kind") == "topology_rule":
            ep = _parse_edge_target(str(r.get("law_target") or ""))
            if ep is not None:
                add_fe(ep)
    forbidden_edges.sort()

    # 合并去重 laws 并裁剪已删除文件对应的旧代码铁律
    laws_by_key: dict[tuple[str, str], dict] = {}
    for law in existing.get("laws") or []:
        if isinstance(law, str) and law.strip():
            laws_by_key[("topology_rule", law.strip())] = {"kind": "topology_rule", "target": law.strip()}
        elif isinstance(law, dict):
            lk = str(law.get("kind") or law.get("law_kind") or "topology_rule").strip()
            lt = str(law.get("target") or law.get("law_target") or law.get("rule") or "").strip()
            if lt:
                laws_by_key[(lk, lt)] = {"kind": lk, "target": lt, **({"reason": law["reason"]} if law.get("reason") else {})}
    for r in fold_laws:
        lk = str(r.get("law_kind") or "").strip()
        lt = str(r.get("law_target") or "").strip()
        if lk and lt:
            entry = {"kind": lk, "target": lt}
            if r.get("reason"):
                entry["reason"] = r["reason"]
            laws_by_key[(lk, lt)] = entry

    active_laws = []
    for (lk, lt) in sorted(laws_by_key.keys()):
        if lk in ("type_or_visibility", "entry_assertion"):
            rel_f = _norm_rel(lt.split("#", 1)[0])
            if rel_f and not (repo / rel_f).exists():
                continue
        active_laws.append(laws_by_key[(lk, lt)])

    snapshot = {
        "schema_version": 3,
        "modules": active_modules,
        "state_ownership": active_ownership,
        "forbidden_edges": forbidden_edges,
        "laws": active_laws,
    }
    cs_raw = plan.get("core_suite") if isinstance(plan, dict) else None
    if isinstance(cs_raw, dict) and str(cs_raw.get("op") or "").strip() == "remove":
        eff_cs = None
    else:
        eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
    if eff_cs is not None:
        persisted_cs = {
            "runner_command": eff_cs["runner_command"],
            "case_paths": list(eff_cs.get("case_paths") or []),
            "ci_manifests": list(eff_cs.get("ci_manifests") or []),
        }
        if eff_cs.get("ci_match_tokens"):
            persisted_cs["ci_match_tokens"] = list(eff_cs["ci_match_tokens"])
        if eff_cs.get("min_mutation_kill_rate") is not None:
            persisted_cs["min_mutation_kill_rate"] = eff_cs["min_mutation_kill_rate"]
        if eff_cs.get("critical_ports"):
            persisted_cs["critical_ports"] = list(eff_cs["critical_ports"])
        if eff_cs.get("applicable_scenarios"):
            persisted_cs["applicable_scenarios"] = list(eff_cs["applicable_scenarios"])
        if eff_cs.get("product_budgets"):
            persisted_cs["product_budgets"] = copy.deepcopy(eff_cs["product_budgets"])
        if eff_cs.get("waive_orphan_golden_reason"):
            persisted_cs["waive_orphan_golden_reason"] = eff_cs["waive_orphan_golden_reason"]
        snapshot["core_suite"] = persisted_cs
    return snapshot


def _fold_topology_snapshot(repo: Path, plan: dict, cand_graph: dict, fold_laws: list[dict]) -> Path:
    topo_file = repo / "openspec" / "topology.json"
    snapshot = _build_folded_topology_snapshot(repo, plan, cand_graph, fold_laws)
    topo_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_topo = topo_file.with_name(f"{topo_file.name}.tmp.{os.getpid()}")
    tmp_topo.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_topo, topo_file)
    return topo_file


def _build_pruned_entry_seeds(repo: Path, cand_graph: dict) -> dict | list | None:
    seeds_file = repo / "openspec" / "entry-seeds.json"
    if not seeds_file.is_file():
        return None
    try:
        data = json.loads(seeds_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    valid_syms = {s["id"] for s in (cand_graph.get("symbols") or [])}
    valid_shorts = {sid.split(".")[-1].split(":")[-1] for sid in valid_syms}

    def keep_seed(item) -> bool:
        if isinstance(item, str):
            if "/" in item and not (repo / _norm_rel(item)).exists():
                return False
            return True
        if isinstance(item, dict):
            rel_f = _norm_rel(item.get("file", ""))
            if rel_f and not (repo / rel_f).exists():
                return False
            sym = str(item.get("symbol") or "").strip()
            if sym and valid_syms and sym not in valid_syms and sym.split(".")[-1].split(":")[-1] not in valid_shorts:
                return False
        return True

    if isinstance(data, list):
        return [x for x in data if keep_seed(x)]
    if isinstance(data, dict):
        changed_any = False
        for key in ("seeds", "entries", "entry_roots"):
            if isinstance(data.get(key), list):
                data[key] = [x for x in data[key] if keep_seed(x)]
                changed_any = True
        if changed_any:
            return data
    return None


def _prune_entry_seeds(repo: Path, cand_graph: dict) -> None:
    pruned = _build_pruned_entry_seeds(repo, cand_graph)
    if pruned is None:
        return
    seeds_file = repo / "openspec" / "entry-seeds.json"
    seeds_file.write_text(json.dumps(pruned, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _should_use_model_fold(
    repo: Path,
    plan: dict,
    cdir: Path,
    *,
    bootstrap_model: bool = False,
) -> bool:
    has_binding = plan_ir.plan_model_binding_of(plan) is not None
    has_delta = (cdir / "model" / "delta.json").is_file()
    return model_fold.should_publish_persistent_model(
        repo,
        has_model_binding=has_binding,
        has_change_delta=has_delta,
        bootstrap_model=bootstrap_model,
    )


def _prepare_change_specs_for_publish(cdir: Path, repo: Path) -> tuple[Path | None, dict[str, str] | None]:
    src_specs = cdir / "specs"
    if not src_specs.is_dir():
        return None, None
    dst_orch = repo / "openspec" / "specs" / "orchestration" / "spec.md"
    src_orch = src_specs / "orchestration" / "spec.md"
    # 与 _merge_change_specs 语义保持一致：项目已有 orchestration/spec.md 时不覆盖之
    if (src_orch.is_file() or src_orch.is_symlink()) and dst_orch.is_file():
        src_base = src_specs.resolve(strict=False)
        updates: dict[str, str] = {}
        for child in sorted(src_specs.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name == "orchestration":
                continue
            spec_md = child / "spec.md"
            if not spec_md.is_file() and not spec_md.is_symlink():
                continue
            resolved = model_fold.ensure_within_root(spec_md, src_base)
            updates[child.name] = resolved.read_text(encoding="utf-8")
        return None, updates if updates else None
    return src_specs, None


def _resolve_fold_delta_and_base(
    repo: Path,
    plan: dict,
    cdir: Path,
    base_model: dict,
) -> tuple[dict, str]:
    actual_base_rev = model_fold.compute_model_revision(base_model)
    plan_binding = plan_ir.plan_model_binding_of(plan)
    delta_file = cdir / "model" / "delta.json"

    def _load_delta_file() -> dict:
        raw = json.loads(delta_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("model/delta.json 必须为 JSON 对象")
        return raw

    if plan_binding is not None:
        binding_base = str(plan_binding.get("base_revision") or "").strip()
        binding_delta = plan_binding.get("model_delta")
        if (
            isinstance(binding_delta, dict)
            and isinstance(binding_delta.get("operations"), list)
            and binding_delta["operations"]
        ):
            delta = copy.deepcopy(binding_delta)
        elif delta_file.is_file():
            delta = _load_delta_file()
        else:
            delta = model_fold.delta_from_plan(base_model, plan, root=repo)
        delta_base = str(delta.get("base_revision") or "").strip()
        if binding_base and delta_base and binding_base != delta_base:
            raise ValueError(
                f"model_binding.base_revision ({binding_base}) 与 delta.base_revision ({delta_base}) 不一致"
            )
        expected_base_rev = binding_base or delta_base or actual_base_rev
    elif delta_file.is_file():
        delta = _load_delta_file()
        delta_base = str(delta.get("base_revision") or "").strip()
        expected_base_rev = delta_base or actual_base_rev
    else:
        delta = model_fold.delta_from_plan(base_model, plan, root=repo)
        expected_base_rev = actual_base_rev

    delta = copy.deepcopy(delta)
    if expected_base_rev and not str(delta.get("base_revision") or "").strip():
        delta["base_revision"] = expected_base_rev
    return delta, expected_base_rev


def _cleanup_generated_caches(repo: Path, change_name: str) -> None:
    gen_root = repo / "openspec" / ".generated"
    if not (gen_root.exists() or gen_root.is_symlink()):
        return
    repo_resolved = repo.resolve(strict=False)
    safe_change = str(change_name or "").strip()
    if safe_change and "/" not in safe_change and "\\" not in safe_change and safe_change not in (".", ".."):
        gen_change = gen_root / "changes" / safe_change
        if gen_change.is_symlink():
            gen_change.unlink()
        elif gen_change.exists():
            resolved_change = model_fold.ensure_within_root(gen_change, repo_resolved)
            if resolved_change.is_dir():
                shutil.rmtree(resolved_change, ignore_errors=False)
            elif resolved_change.exists():
                resolved_change.unlink()
    gen_proj = gen_root / "project"
    if gen_proj.is_symlink():
        gen_proj.unlink()
    elif gen_proj.exists():
        resolved_proj = model_fold.ensure_within_root(gen_proj, repo_resolved)
        if resolved_proj.is_dir():
            shutil.rmtree(resolved_proj, ignore_errors=False)
        elif resolved_proj.exists():
            resolved_proj.unlink()
    for empty_dir in (gen_root / "changes", gen_root):
        if empty_dir.is_dir() and not empty_dir.is_symlink():
            try:
                if not any(empty_dir.iterdir()):
                    empty_dir.rmdir()
            except OSError:
                pass


def _merge_change_specs(cdir: Path, repo: Path) -> None:
    src_specs = cdir / "specs"
    dst_specs = repo / "openspec" / "specs"
    if not src_specs.is_dir() or not dst_specs.is_dir():
        return
    for spec_md in sorted(src_specs.glob("*/spec.md")):
        cap_name = spec_md.parent.name
        target = dst_specs / cap_name / "spec.md"
        if cap_name == "orchestration" and target.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(spec_md, target)


def cmd_fold(change_dir, repo_root=None, *, bootstrap_model: bool = False) -> tuple[int, list[str], str]:
    """执行 v3 包含式归档折叠：前置核验 -> 铁律内化验证 -> 定长状态折叠 -> 物理焚毁即焚沙箱与变更目录。"""
    import logical_view  # lazy import to avoid circular dependency

    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines, "\n".join(lines) + "\n"

    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if lock_info["status"] != "SIGNED" or not lock_file.is_file():
        lines.append(f"FAIL osmp:变更未处于有效签字态 ({lock_info['status']})")
        return 1, lines, "\n".join(lines) + "\n"

    lock = json.loads(lock_file.read_text(encoding="utf-8"))
    base_commit = str(lock.get("base_commit") or "").strip()
    plan_sha = lock_info["current_sha256"]

    ce_file_pre = cdir / ".osmp" / "counterexamples.json"
    pre_allowed_files: set[str] = set()
    if ce_file_pre.is_file():
        try:
            _ce_pre_obj = json.loads(ce_file_pre.read_text(encoding="utf-8"))
            if isinstance(_ce_pre_obj, dict):
                _pre_cal = _ce_pre_obj.get("calibration") if isinstance(_ce_pre_obj.get("calibration"), dict) else {}
                if _ce_pre_obj.get("screen_only") is True or _pre_cal.get("screen_only") is True:
                    lines.append(
                        "FAIL osmp:快筛结果禁止折叠 .osmp/counterexamples.json 携带 screen_only 水印，请先运行不带 --screen 的完整 osmp synth 覆盖后方可折叠 (✗R25) [osmp:快筛结果禁止折叠]"
                    )
                    return 1, lines, "\n".join(lines) + "\n"
        except (OSError, ValueError):
            pass
        _rdata_pre, _ = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file_pre)
        if isinstance(_rdata_pre, dict):
            pre_allowed_files = _allowed_post_synth_files(list(_rdata_pre.get("rulings") or []))

    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)
    tree_base_proj = _worktree_project_root(dirs["tree_base"], repo)
    extra_env = _probe_extra_env(repo, eph_root)
    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)

    bad = 0
    bad += verify_tree_base_clean(dirs["tree_base"], base_commit, lines)
    bad += _check_resident_test_files(changed, plan, lines, repo=repo)
    if bad != 0:
        return 1, lines, "\n".join(lines) + "\n"

    closure_rc, closure_lines, _proven_orders, proven_set = _verify_proven_write_surface_closure(
        cdir,
        plan,
        repo,
        base_commit,
        rel_cdir=rel_cdir,
        allow_extra_files=pre_allowed_files,
        strict_unhashed_touches=True,
        harness_dir=dirs["harness"],
    )
    if closure_rc != 0:
        lines.extend(closure_lines)
        return 1, lines, "\n".join(lines) + "\n"

    use_model_fold = _should_use_model_fold(repo, plan, cdir, bootstrap_model=bootstrap_model)
    if use_model_fold:
        pub_state = model_fold.inspect_publish_state(repo)
        if pub_state.get("needs_recovery"):
            lines.append(
                f"FAIL osmp:模型发布待恢复 state={pub_state.get('state', '')} publish_id={pub_state.get('publish_id', '')}，请先恢复发布后再重试折叠（未清理变更与沙箱）"
            )
            return 1, lines, "\n".join(lines) + "\n"

    ce_file = cdir / ".osmp" / "counterexamples.json"
    if not ce_file.is_file():
        bad += fail(lines, "osmp:存在未闭合反例 缺失 .osmp/counterexamples.json，请先运行 osmp synth (✗R48)", "osmp:存在未闭合反例")
        if bad != 0:
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    try:
        ce_data = json.loads(ce_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        bad += fail(lines, f"osmp:存在未闭合反例 .osmp/counterexamples.json 损坏: {exc} (✗R48)", "osmp:存在未闭合反例")
        if bad != 0:
            return 1, lines, "\n".join(lines) + "\n"
        return 0, lines, "\n".join(lines) + "\n"

    if ce_data.get("plan_sha256") != plan_sha:
        bad += fail(
            lines,
            "osmp:存在未闭合反例 .osmp/counterexamples.json 与当前已签计划哈希不一致，请重跑 osmp synth (✗R48)",
            "osmp:存在未闭合反例",
        )

    if ce_data.get("hard_blocks"):
        bad += fail(lines, "osmp:存在未闭合反例 存在未清除的硬校准阻断项 (✗R48)", "osmp:存在未闭合反例")

    ce_list = ce_data.get("counterexamples") or []
    human_ce_ids = {
        str(c["id"])
        for c in ce_list
        if isinstance(c, dict) and c.get("id") and _requires_blocking_closure(c)
    }
    rulings: list[dict] = []
    if human_ce_ids:
        rdata, rerr = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
        if rdata is None:
            bad += fail(lines, f"osmp:存在未闭合反例 {rerr} (✗R48)", "osmp:存在未闭合反例")
        else:
            rulings = list(rdata.get("rulings") or [])
            by_cid = {str(r.get("counterexample_id")): r for r in rulings}
            for cid in sorted(human_ce_ids):
                r = by_cid.get(cid)
                if r is None:
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {cid} 缺少有效裁决 (✗R48)", "osmp:存在未闭合反例")
                elif r.get("decision") == "reject":
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {cid} 裁决为 reject，禁止折叠归档 (✗R48)", "osmp:存在未闭合反例")
                elif r.get("decision") not in ("waive", "fold_as_law"):
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {cid} 裁决非法 ({r.get('decision')}) (✗R48)", "osmp:存在未闭合反例")
            for r in rulings:
                rcid = str(r.get("counterexample_id") or "")
                if rcid in human_ce_ids:
                    continue
                if r.get("decision") == "reject":
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {rcid} 裁决为 reject，禁止折叠归档 (✗R48)", "osmp:存在未闭合反例")
                elif r.get("decision") not in ("waive", "fold_as_law"):
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {rcid} 裁决非法 ({r.get('decision')}) (✗R48)", "osmp:存在未闭合反例")
    else:
        rulings_file = cdir / ".osmp" / "rulings.json"
        if rulings_file.is_file():
            rdata, rerr = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
            if rdata is None:
                bad += fail(lines, f"osmp:存在未闭合反例 {rerr} (✗R48)", "osmp:存在未闭合反例")
            else:
                rulings = list(rdata.get("rulings") or [])
                for r in rulings:
                    rcid = str(r.get("counterexample_id") or "")
                    if r.get("decision") == "reject":
                        bad += fail(lines, f"osmp:存在未闭合反例 反例 {rcid} 裁决为 reject，禁止折叠归档 (✗R48)", "osmp:存在未闭合反例")
                    elif r.get("decision") not in ("waive", "fold_as_law"):
                        bad += fail(lines, f"osmp:存在未闭合反例 反例 {rcid} 裁决非法 ({r.get('decision')}) (✗R48)", "osmp:存在未闭合反例")

    allowed_post_files = _allowed_post_synth_files(rulings)
    drifts = _unexpected_post_synth_drifts(repo, tree_base_proj, base_commit, rel_cdir, ce_data, allowed_post_files)
    if drifts:
        bad += fail(
            lines,
            f"osmp:存在未闭合反例 候选树自 osmp synth 后发生未验证漂移 ({', '.join(drifts)})，请重跑 osmp synth (✗R48)",
            "osmp:存在未闭合反例",
        )

    if bad != 0:
        return 1, lines, "\n".join(lines) + "\n"

    # 运行 probe_slice 获取最终 cand_graph（同时用于 topology_rule 违约核验与定长折叠）
    slice_script = _find_harness_script(dirs["harness"], "probe_slice")
    cand_graph = {"symbols": [], "call_edges": [], "state_rw": [], "entry_roots": []}
    if slice_script is None:
        bad += fail(lines, f"osmp:探针脚本失格 缺失 {dirs['harness'] / 'probe_slice'} (✗R46)", "osmp:探针脚本失格")
    else:
        g_out = dirs["harness"] / "graph.json"
        if g_out.is_file():
            g_out.unlink()
        rc, out, err = run_harness_script(slice_script, ["--repo", str(repo)], cwd=repo, eph_root=eph_root, extra_env=extra_env)
        if rc != 0:
            bad += fail(lines, f"osmp:探针脚本失格 fold 阶段 probe_slice 失败 (exit={rc}): {(err or out).strip()[:300]} (✗R46)", "osmp:探针脚本失格")
        else:
            raw_g, perr = _parse_json_output(out, fallback_file=g_out)
            norm_g, gerr = _validate_and_normalize_graph(raw_g, repo) if raw_g is not None else (None, perr)
            if norm_g is None:
                bad += fail(lines, f"osmp:探针脚本失格 fold 阶段 probe_slice 输出非法: {gerr} (✗R46)", "osmp:探针脚本失格")
            else:
                cand_graph = norm_g

    # 双树 symptom_witness 恒常核验（base 红、cand 绿）
    sym_script = _find_harness_script(dirs["harness"], "symptom_witness")
    if sym_script is None:
        bad += fail(
            lines,
            "osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — fold 阶段缺失 harness/symptom_witness (✗R46)",
            "osmp:双树症状未闭合",
        )
    else:
        rc_b, out_b, err_b = run_harness_script(sym_script, ["--repo", str(tree_base_proj)], cwd=tree_base_proj, eph_root=eph_root)
        rc_c, out_c, err_c = run_harness_script(sym_script, ["--repo", str(repo)], cwd=repo, eph_root=eph_root)
        comb_b = ((out_b or "") + (err_b or "")).strip()
        comb_c = ((out_c or "") + (err_c or "")).strip()
        if rc_b == 0 or not comb_b or rc_c != 0 or not comb_c:
            bad += fail(
                lines,
                f"osmp:双树症状未闭合 CALIBRATION_FAIL:SYMPTOM_WITNESS — fold 阶段双树症状复验未闭合 (base_exit={rc_b}, cand_exit={rc_c}) (✗R46)",
                "osmp:双树症状未闭合",
            )

    # 校验全部 fold_as_law 铁律是否真正内化落盘
    fold_laws = [r for r in rulings if r.get("decision") == "fold_as_law"]
    cand_file_hashes = ce_data.get("cand_file_hashes") if isinstance(ce_data.get("cand_file_hashes"), dict) else {}
    topo_law_targets: list[str] = []
    has_code_law = False
    for r in fold_laws:
        cid = r.get("counterexample_id", "?")
        lk = r.get("law_kind", "")
        lt = str(r.get("law_target") or "").strip()
        if lk == "topology_rule":
            topo_law_targets.append(lt)
            topo_file = repo / "openspec" / "topology.json"
            topo_data = None
            if topo_file.is_file():
                try:
                    topo_data = json.loads(topo_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    topo_data = None
            if not isinstance(topo_data, dict) or not _topology_records_law(topo_data, lt):
                bad += fail(
                    lines,
                    f"osmp:铁律未内化落盘 反例 {cid} 的 topology_rule ({lt}) 尚未写入 openspec/topology.json (✗R48)",
                    "osmp:铁律未内化落盘",
                )
            else:
                viols = _check_topology_graph_violations(topo_data, plan, cand_graph, [lt])
                for v in viols:
                    bad += fail(
                        lines,
                        f"osmp:铁律未内化落盘 反例 {cid} 拓扑铁律在当前 cand_graph 中仍有违约: {v} (✗R48)",
                        "osmp:铁律未内化落盘",
                    )
        elif lk in ("type_or_visibility", "entry_assertion"):
            has_code_law = True
            ok_law, reason = _check_code_law_in_file(repo, tree_base_proj, lk, lt, cand_file_hashes, eph_root=eph_root)
            if not ok_law:
                bad += fail(
                    lines,
                    f"osmp:铁律未内化落盘 反例 {cid} ({lk} -> {lt}) 未内化: {reason} (✗R48)",
                    "osmp:铁律未内化落盘",
                )
        else:
            bad += fail(lines, f"osmp:铁律未内化落盘 反例 {cid} 未知铁律载体 {lk} (✗R48)", "osmp:铁律未内化落盘")

    # 代码级铁律落盘后强制复跑双树 probe_trace 与 blind_pbt 确保全绿无回归
    if has_code_law:
        trace_script = _find_harness_script(dirs["harness"], "probe_trace")
        if trace_script is None:
            bad += fail(lines, "osmp:铁律未内化落盘 铁律复验缺少 probe_trace 脚本 (✗R48)", "osmp:铁律未内化落盘")
        else:
            traces_re = {}
            trace_failed = False
            for label, target_tree in (("base", tree_base_proj), ("cand", repo)):
                t_out = dirs["harness"] / "invariants.json"
                if t_out.is_file():
                    t_out.unlink()
                rc, out, err = run_harness_script(trace_script, ["--repo", str(target_tree)], cwd=target_tree, eph_root=eph_root, extra_env=extra_env)
                raw_t, _ = _parse_json_output(out, fallback_file=t_out) if rc == 0 else (None, "")
                if rc != 0 or not isinstance(raw_t, dict) or not isinstance(raw_t.get("executed_cases"), int) or raw_t["executed_cases"] <= 0:
                    bad += fail(lines, f"osmp:铁律未内化落盘 铁律落盘后 probe_trace({label}) 复验失败 (exit={rc}) (✗R48)", "osmp:铁律未内化落盘")
                    trace_failed = True
                    break
                _, inv_map, inv_err = _normalize_invariants(raw_t.get("invariants"))
                if inv_err:
                    bad += fail(lines, f"osmp:铁律未内化落盘 铁律落盘后 probe_trace({label}) invariants 非法: {inv_err} (✗R48)", "osmp:铁律未内化落盘")
                    trace_failed = True
                    break
                traces_re[label] = inv_map
            if not trace_failed:
                expected_breaks = _extract_expected_breaks(plan)
                already_ruled_invs = {
                    str(c.get("invariant_id"))
                    for c in ce_list
                    if isinstance(c, dict) and c.get("kind") == "INVARIANT_DRIFT" and c.get("invariant_id")
                }
                for inv_id, b_item in sorted(traces_re["base"].items()):
                    if inv_id in expected_breaks or inv_id in already_ruled_invs or not b_item.get("holds", True):
                        continue
                    c_item = traces_re["cand"].get(inv_id)
                    if c_item is None or c_item.get("holds") is False or ("value" in b_item and "value" in c_item and b_item["value"] != c_item["value"]):
                        bad += fail(lines, f"osmp:铁律未内化落盘 铁律落盘后引入新不变量漂移 {inv_id} (✗R48)", "osmp:铁律未内化落盘")

        pbt_script = _find_harness_script(dirs["harness"], "blind_pbt")
        if pbt_script is None:
            bad += fail(lines, "osmp:铁律未内化落盘 铁律复验缺少 blind_pbt 脚本 (✗R48)", "osmp:铁律未内化落盘")
        else:
            pbt_re, pbt_rc, pbt_err = _run_blind_pbt(pbt_script, tree_base_proj, repo, eph_root, dirs["harness"])
            prev_pbt_cnt = sum(1 for c in ce_list if isinstance(c, dict) and c.get("kind") == "STATE_FAULT_SEQ")
            if pbt_re is None or len(pbt_re["findings"]) > prev_pbt_cnt or (pbt_rc != 0 and len(pbt_re["findings"]) == 0):
                pbt_detail = pbt_err or f"findings={len(pbt_re['findings']) if pbt_re else -1}"
                bad += fail(lines, f"osmp:铁律未内化落盘 铁律落盘后 blind_pbt 复验未通过: {pbt_detail} (✗R48)", "osmp:铁律未内化落盘")

    # 复跑全部已存在之工单验证脚本，确保折叠前与铁律内化后无回归
    seen_vscripts: set[Path] = set()
    for wo in logical_view.compute_work_orders(plan, proven_set=proven_set):
        verify_scripts = _resolve_wo_verify_scripts(dirs["harness"], wo["wo_id"], wo["leaves"])
        if not verify_scripts:
            continue
        for vscript in verify_scripts:
            vrp = vscript.resolve()
            if vrp in seen_vscripts:
                continue
            seen_vscripts.add(vrp)
            vrc, vout, verr = run_harness_script(vscript, ["--repo", str(repo)], cwd=repo, eph_root=eph_root)
            vcomb = ((vout or "") + (verr or "")).strip()
            if vrc != 0 or not vcomb:
                if has_code_law:
                    bad += fail(
                        lines,
                        f"osmp:铁律未内化落盘 铁律落盘后工单验证脚本 {vscript.name} 回归失败 (exit={vrc}) (✗R48)",
                        "osmp:铁律未内化落盘",
                    )
                else:
                    bad += fail(
                        lines,
                        f"osmp:探针脚本失格 fold 阶段工单验证脚本 {vscript.name} 回归失败 (exit={vrc}) (✗R46)",
                        "osmp:探针脚本失格",
                    )

    execution_receipts: list[dict] = []
    eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
    if eff_cs is not None:
        ci_ok, ci_err = plan_ir.verify_core_suite_ci_wiring(eff_cs, repo)
        if ci_ok:
            ci_ok, ci_err = _verify_budget_ci_execution_integrity(eff_cs, repo)
        if not ci_ok:
            bad += fail(
                lines,
                f"osmp:核心套件未接CI fold 阶段核心套件 CI 守护未接线: {ci_err} (✗R46)",
                "osmp:核心套件未接CI",
            )
        else:
            cs_rc, cs_out, cs_err, cs_elapsed = _run_core_suite_command(eff_cs["runner_command"], repo, eph_root)
            if cs_rc != 0:
                cs_msg = ((cs_err or "") + " " + (cs_out or "")).strip()[:260]
                bad += fail(
                    lines,
                    f"osmp:核心套件回归未清 fold 阶段常驻核心端到端套件回归失败 (exit={cs_rc}): {cs_msg} (✗R46)",
                    "osmp:核心套件回归未清",
                )
            else:
                cs_cmd_str = str(eff_cs.get("runner_command") or "").strip()
                eph_str = str(eph_root.resolve())
                if (
                    cs_cmd_str
                    and eph_str not in cs_cmd_str
                    and "osmp-ephemeral" not in cs_cmd_str
                    and (not rel_cdir or rel_cdir not in cs_cmd_str)
                ):
                    receipt_item: dict = {
                        "command": cs_cmd_str,
                        "command_sha256": hashlib.sha256(cs_cmd_str.encode("utf-8")).hexdigest(),
                        "exit_code": 0,
                        "executed_at": _utc_now(),
                        "runner": "osmp-fold",
                        "duration_sec": round(float(cs_elapsed), 4),
                        "output_excerpt": ((cs_out or "") + (cs_err or "")).strip()[:400],
                    }
                    for raw_cp in (eff_cs.get("case_paths") or []):
                        norm_cp = _norm_rel(str(raw_cp))
                        if (
                            norm_cp
                            and (not rel_cdir or not norm_cp.startswith(rel_cdir + "/"))
                            and (repo / norm_cp).is_file()
                        ):
                            receipt_item["path"] = norm_cp
                            receipt_item["subject_sha256"] = _sha256_file(repo / norm_cp)
                            break
                    execution_receipts.append(receipt_item)
            if eff_cs.get("product_budgets"):
                ce_cal = ce_data.get("calibration") if isinstance(ce_data.get("calibration"), dict) else {}
                has_frozen_budgets = ("product_budgets" in ce_cal) or ("product_budgets_ok" in ce_cal)
                ce_budgets = ce_cal.get("product_budgets")
                if has_frozen_budgets and (
                    ce_cal.get("product_budgets_ok") is False
                    or not isinstance(ce_budgets, list)
                    or not ce_budgets
                ):
                    bad += fail(
                        lines,
                        "osmp:核心套件回归未清 fold 阶段缺少 synth 冻结的产品预算测量记录，请重跑 osmp synth (✗R46)",
                        "osmp:核心套件回归未清",
                    )
                else:
                    expected_hashes = (
                        {
                            str(item.get("key") or item.get("artifact_path")): str(item.get("artifact_sha256") or "")
                            for item in ce_budgets
                            if isinstance(item, dict) and item.get("passed")
                        }
                        if has_frozen_budgets
                        else None
                    )
                    fold_cand_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
                    fb_ok, _fb_recs, fb_errs = _evaluate_product_budgets(
                        eff_cs["product_budgets"],
                        repo,
                        tree_base_proj,
                        eph_root,
                        fold_cand_sha,
                        changed,
                        expected_hashes=expected_hashes,
                    )
                    if not fb_ok:
                        bad += fail(
                            lines,
                            f"osmp:核心套件回归未清 fold 阶段产品预算复验未通过: {'; '.join(fb_errs)} (✗R46)",
                            "osmp:核心套件回归未清",
                        )

    if bad != 0:
        return 1, lines, "\n".join(lines) + "\n"

    # 定长状态折叠：State = Fold(State, Δ)
    model_receipt_lines: list[str] = []
    if use_model_fold:
        pub_state = model_fold.inspect_publish_state(repo)
        if pub_state.get("needs_recovery"):
            lines.append(
                f"FAIL osmp:模型发布待恢复 state={pub_state.get('state', '')} publish_id={pub_state.get('publish_id', '')}，请先恢复发布后再重试折叠（未清理变更与沙箱）"
            )
            return 1, lines, "\n".join(lines) + "\n"

        try:
            base_model = model_fold.load_model(repo, allow_empty=True, validate=True)
        except Exception as exc:
            lines.append(f"FAIL osmp:模型加载失败 {exc}，未清理变更与沙箱")
            return 1, lines, "\n".join(lines) + "\n"

        try:
            has_manifest = (repo / model_fold.MODEL_DIR_REL / "manifest.json").is_file()
            has_change_delta = (cdir / "model" / "delta.json").is_file()
            plan_binding = plan_ir.plan_model_binding_of(plan)
            binding_delta = plan_binding.get("model_delta") if isinstance(plan_binding, dict) else None
            has_binding_delta_ops = (
                isinstance(binding_delta, dict)
                and isinstance(binding_delta.get("operations"), list)
                and bool(binding_delta["operations"])
            )
            if not has_manifest and bootstrap_model and not has_change_delta and not has_binding_delta_ops:
                expected_base_revision = model_fold.compute_model_revision(base_model)
                target_model = model_fold.build_bootstrap_target_model(
                    repo,
                    plan,
                    execution_receipts=execution_receipts or None,
                )
            else:
                delta, expected_base_revision = _resolve_fold_delta_and_base(repo, plan, cdir, base_model)
                target_model = model_fold.apply_delta(
                    base_model,
                    delta,
                    root=repo,
                    strict_base_revision=True,
                    validate=True,
                )
        except (model_fold.StaleBaseRevisionError, model_fold.DeltaError, model_fold.ModelValidationError, model_fold.PublishError, OSError, ValueError) as exc:
            lines.append(f"FAIL osmp:目标模型合成失败 {exc}，未清理变更与沙箱")
            return 1, lines, "\n".join(lines) + "\n"

        impl_check = model_fold.verify_target_against_implementation(
            target_model,
            repo,
            plan=plan,
            changed_files=changed,
        )
        if not impl_check.get("ok"):
            detail_parts = [
                f"{m.get('kind', '?')}({m.get('object_id') or m.get('path') or '?'}: {m.get('detail') or m.get('drift_kind') or ''})"
                for m in (impl_check.get("mismatches") or [])[:6]
            ]
            lines.append(
                f"FAIL osmp:实现偏离已签目标 {'; '.join(detail_parts)}，已阻断发布且未清理变更与沙箱"
            )
            return 1, lines, "\n".join(lines) + "\n"

        try:
            topo_snap = _build_folded_topology_snapshot(repo, plan, cand_graph, fold_laws)
            pruned_seeds = _build_pruned_entry_seeds(repo, cand_graph)
            change_specs_dir, specs_updates = _prepare_change_specs_for_publish(cdir, repo)
            publish_receipt = model_fold.publish_model(
                repo,
                target_model,
                change=plan["change"],
                expected_base_revision=expected_base_revision,
                idempotency_key=f"{plan['change']}:{plan_sha}",
                change_specs_dir=change_specs_dir,
                specs_updates=specs_updates,
                topology_snapshot=topo_snap,
                entry_seeds=pruned_seeds,
                execution_receipts=execution_receipts or None,
            )
        except (model_fold.PublishError, Exception) as exc:
            lines.append(f"FAIL osmp:模型发布失败 {exc}，未清理变更与沙箱")
            return 1, lines, "\n".join(lines) + "\n"

        pub_status = str(publish_receipt.get("status") or "") if isinstance(publish_receipt, dict) else ""
        if (
            not isinstance(publish_receipt, dict)
            or publish_receipt.get("readback_verified") is not True
            or pub_status not in ("published", "already_published")
        ):
            rb_val = publish_receipt.get("readback_verified") if isinstance(publish_receipt, dict) else None
            lines.append(
                f"FAIL osmp:模型发布失败 回执异常 status={pub_status!r} readback_verified={rb_val!r}，未清理变更与沙箱"
            )
            return 1, lines, "\n".join(lines) + "\n"

        target_rev = str(publish_receipt.get("target_revision") or "")
        model_receipt_lines = [
            f"MODEL_REVISION: {target_rev}",
            f"MODEL_PUBLISH_STATUS: {pub_status}",
        ]
    else:
        _fold_topology_snapshot(repo, plan, cand_graph, fold_laws)
        _merge_change_specs(cdir, repo)
        _prune_entry_seeds(repo, cand_graph)

    waived_items = [
        f"{r['counterexample_id']}({r.get('reason', '')})"
        for r in rulings
        if r.get("decision") == "waive"
    ]
    folded_law_items = [
        f"{r['counterexample_id']}:{r.get('law_kind', '')}->{r.get('law_target', '')}"
        for r in fold_laws
    ]
    receipt_lines = [
        "FOLD_RECEIPT: OK",
        f"CHANGE: {plan['change']}",
        f"BASE_COMMIT: {base_commit}",
        f"PLAN_SHA256: {plan_sha}",
        *model_receipt_lines,
        f"WAIVED_ITEMS: {', '.join(waived_items) if waived_items else 'none'}",
        f"FOLDED_LAWS: {', '.join(folded_law_items) if folded_law_items else 'none'}",
    ]

    # 物理焚毁：拆卸 worktree、清空即焚沙箱与变更目录（模型折叠同时清理派生缓存）
    _remove_worktree(repo, dirs["tree_base"])
    _remove_worktree(repo, dirs["tree_scratch"])
    if eph_root.exists():
        shutil.rmtree(eph_root, ignore_errors=False)
    eph_parent = eph_root.parent
    if eph_parent.name.startswith("osmp-ephemeral") and eph_parent.is_dir():
        try:
            if not any(eph_parent.iterdir()):
                eph_parent.rmdir()
        except OSError:
            pass
    if cdir.exists():
        shutil.rmtree(cdir, ignore_errors=False)
    if use_model_fold:
        _cleanup_generated_caches(repo, plan["change"])

    if eph_root.exists() or cdir.exists():
        lines.append(f"FAIL osmp:物理焚毁后仍有残留路径 (eph={eph_root.exists()}, cdir={cdir.exists()})")
        return 1, lines, "\n".join(lines) + "\n"

    ok(lines, f"osmp:变更 {plan['change']} 已完成定长折叠并物理焚毁即焚沙箱与变更目录", "osmp:折叠完成")
    return 0, lines, "\n".join([*receipt_lines, *lines]) + "\n"


# ---------------------------------------------------------------------------
# 8. 步进机纯函数状态推导（derive_v3_step_state）
# ---------------------------------------------------------------------------

def derive_v3_step_state(change_dir, repo_root=None) -> tuple[int, list[str], dict]:
    """按磁盘事实凭证纯函数推导 v3 六态及熔断状态，严禁读写 state.json。"""
    import logical_view  # lazy import to avoid circular dependency

    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    head_commit = _git_head(repo)
    change_name = _resolve_change_name(cdir)
    eph_root = ephemeral_root_of(repo, change_name)
    dirs = {
        "root": eph_root,
        "tree_base": eph_root / "tree-base",
        "tree_scratch": eph_root / "tree-scratch",
        "harness": eph_root / "harness",
        "cache": eph_root / "cache",
        "mutants": eph_root / "mutants",
    }
    tree_base_proj = _worktree_project_root(dirs["tree_base"], repo)
    lines: list[str] = []

    base_meta = {
        "change": change_name,
        "change_dir": str(cdir),
        "rel_change_dir": rel_cdir,
        "repo_root": str(repo),
        "head_commit": head_commit,
        "ephemeral_root": str(eph_root),
        "harness_dir": str(dirs["harness"]),
        "tree_base": str(tree_base_proj),
    }

    # 优先级 0：熔断检测（同阶段连续失败超 MAX_RETRY）
    halted_stage, fail_cnt = consecutive_failures(cdir)
    if halted_stage is not None:
        return 1, lines, {
            **base_meta,
            "state": "FUSE_HALTED",
            "next_task_type": "HUMAN_FUSE_INTERVENTION",
            "executor_role": "HUMAN_VIA_OMEGA",
            "recommended_subagent": None,
            "halted_stage": halted_stage,
            "consecutive_failures": fail_cnt,
            "max_retry": MAX_RETRY,
        }

    pub_state = model_fold.inspect_publish_state(repo)
    if pub_state.get("needs_recovery"):
        base_meta["publish_needs_recovery"] = True
        base_meta["publish_state"] = str(pub_state.get("state") or "")
        base_meta["publish_id"] = str(pub_state.get("publish_id") or "")

    lock_file = cdir / ".osmp" / "plan.lock.json"
    lock_data = None
    if lock_file.is_file():
        try:
            lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lock_data = None

    probe_file = cdir / ".osmp" / "probe.json"
    probe_data = None
    if probe_file.is_file():
        try:
            probe_data = json.loads(probe_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            probe_data = None

    # 优先级 1：S0_NEED_PROBE（未签字前 probe 缺失或与当前 HEAD 不匹配）
    if not isinstance(lock_data, dict):
        if not isinstance(probe_data, dict) or not head_commit or probe_data.get("base_commit") != head_commit:
            return 0, lines, {
                **base_meta,
                "state": "S0_NEED_PROBE",
                "next_task_type": "SUBAGENT_PROBE_SYNTH",
                "executor_role": "SUBAGENT",
                "recommended_subagent": "probe",
                "probe_present": probe_file.is_file(),
                "probe_base_commit": probe_data.get("base_commit", "") if isinstance(probe_data, dict) else "",
            }

    # 优先级 2：S1_DIFF_PLAN_AND_SIGN（计划缺失/非法或未签字/契约漂移）
    has_plan_file = (cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file()
    if not has_plan_file:
        return 1, lines, {
            **base_meta,
            "state": "S1_DIFF_PLAN_AND_SIGN",
            "substate": "PLAN_MISSING",
            "next_task_type": "OMEGA_PLAN_REPAIR",
            "executor_role": "OMEGA",
            "recommended_subagent": None,
        }

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划解析失败 {exc}")
        return 1, lines, {
            **base_meta,
            "state": "S1_DIFF_PLAN_AND_SIGN",
            "substate": "PLAN_PARSE_ERROR",
            "next_task_type": "OMEGA_PLAN_REPAIR",
            "executor_role": "OMEGA",
            "recommended_subagent": None,
            "error": str(exc),
        }

    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        return 1, lines, {
            **base_meta,
            "change": plan.get("change", change_name),
            "state": "S1_DIFF_PLAN_AND_SIGN",
            "substate": "PLAN_INVALID",
            "next_task_type": "OMEGA_PLAN_REPAIR",
            "executor_role": "OMEGA",
            "recommended_subagent": None,
            "plan_errors": v_lines,
        }

    plan_sha = plan_ir.semantic_hash(plan)
    ack_digest = plan_ir.review_ack_digest(plan)
    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    base_commit = str(lock_data.get("base_commit") or "").strip() if isinstance(lock_data, dict) else ""

    if lock_info["status"] != "SIGNED" or not base_commit:
        pending_fb = active_feedback_of(cdir, plan_sha)
        if pending_fb is not None:
            return 0, lines, {
                **base_meta,
                "change": plan["change"],
                "state": "S1_DIFF_PLAN_AND_SIGN",
                "substate": "FEEDBACK_PENDING",
                "next_task_type": "OMEGA_PLAN_REPAIR",
                "executor_role": "OMEGA",
                "recommended_subagent": None,
                "semantic_sha256": plan_sha,
                "ack_digest": ack_digest,
                "locked_sha256": lock_info.get("locked_sha256", ""),
                "pending_feedback": pending_fb,
                "review_units": len(plan_ir.derive_review_units(plan)),
                "review_checkpoints": len(plan_ir.derive_review_checkpoints(plan)),
            }
        is_drifted = lock_info["status"] == "DRIFTED"
        return (1 if is_drifted else 0), lines, {
            **base_meta,
            "change": plan["change"],
            "state": "S1_DIFF_PLAN_AND_SIGN",
            "substate": lock_info["status"],
            "next_task_type": "HUMAN_DRIFT_RULING" if is_drifted else "HUMAN_SIGN_CHECKPOINT",
            "executor_role": "HUMAN_VIA_OMEGA",
            "recommended_subagent": None,
            "semantic_sha256": plan_sha,
            "ack_digest": ack_digest,
            "locked_sha256": lock_info.get("locked_sha256", ""),
            "review_units": len(plan_ir.derive_review_units(plan)),
            "review_checkpoints": len(plan_ir.derive_review_checkpoints(plan)),
        }

    # 优先级 3：S2_SANDBOX_EXEC（存在未证叶子工单）
    all_leaf_ids = set(plan_ir.leaf_graph(plan).keys())
    proven_set = proven_leaves_v3(cdir)
    if not all_leaf_ids.issubset(proven_set):
        ready = logical_view.ready_work_orders(plan, proven_set=proven_set)
        reject_notes = _collect_reject_notes(cdir, plan_sha)
        return 0, lines, {
            **base_meta,
            "change": plan["change"],
            "base_commit": base_commit,
            "semantic_sha256": plan_sha,
            "state": "S2_SANDBOX_EXEC",
            "next_task_type": "SUBAGENT_IMPLEMENTATION",
            "executor_role": "SUBAGENT",
            "recommended_subagent": "implement",
            "ready_work_orders": ready,
            "proven_leaves": sorted(proven_set),
            "remaining_leaves": sorted(all_leaf_ids - proven_set),
            "reject_notes": reject_notes,
        }

    # 优先级 4：S3_BLIND_ADVERSARY_SYNTH（counterexamples 缺失/过期/含 hard_blocks/树哈希非铁律漂移）
    ce_file = cdir / ".osmp" / "counterexamples.json"
    ce_data = None
    if ce_file.is_file():
        try:
            ce_data = json.loads(ce_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ce_data = None

    cur_cand_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
    need_synth = False
    screen_only_active = False
    hard_blocks = []
    if not isinstance(ce_data, dict) or ce_data.get("plan_sha256") != plan_sha:
        need_synth = True
    else:
        ce_cal_peek = ce_data.get("calibration") if isinstance(ce_data.get("calibration"), dict) else {}
        if ce_data.get("screen_only") is True or ce_cal_peek.get("screen_only") is True:
            need_synth = True
            screen_only_active = True
        hard_blocks = list(ce_data.get("hard_blocks") or [])
        if hard_blocks:
            need_synth = True
        elif not screen_only_active:
            rdata_peek, _ = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
            allowed_files = _allowed_post_synth_files(rdata_peek.get("rulings") or []) if isinstance(rdata_peek, dict) else set()
            drifts = _unexpected_post_synth_drifts(repo, tree_base_proj, base_commit, rel_cdir, ce_data, allowed_files)
            if drifts:
                need_synth = True

    if need_synth:
        missing_proven = _find_missing_proven_verify_orders(dirs["harness"], proven_orders_v3(cdir))
        return 0, lines, {
            **base_meta,
            "change": plan["change"],
            "base_commit": base_commit,
            "semantic_sha256": plan_sha,
            "cand_tree_sha256": cur_cand_sha,
            "state": "S3_BLIND_ADVERSARY_SYNTH",
            "next_task_type": "SUBAGENT_BLIND_ADVERSARY",
            "executor_role": "SUBAGENT",
            "recommended_subagent": "blind-adversary",
            "hard_blocks": hard_blocks,
            "screen_only": screen_only_active,
            "missing_proven_verifiers": [wo_id for wo_id, _ in missing_proven],
        }

    # 优先级 5：S4_COUNTEREXAMPLE_RULING（engineering 项零打扰直通；agent_repair 项打回子代理修代码；仅显式 human 项停机请人类拍板）
    ce_list = ce_data.get("counterexamples") or []
    blocking_ces = [c for c in ce_list if _requires_blocking_closure(c)]
    human_ces = [c for c in blocking_ces if _requires_human_ruling(c)]
    eng_ces = [c for c in ce_list if isinstance(c, dict) and not _requires_blocking_closure(c)]
    ce_sha = _sha256_file(ce_file)
    rdata, rerr = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
    has_reject = isinstance(rdata, dict) and any(
        r.get("decision") == "reject" for r in (rdata.get("rulings") or [])
    )
    rulings_file = cdir / ".osmp" / "rulings.json"
    rulings_valid = False
    if not blocking_ces:
        if not rulings_file.is_file():
            rulings_valid = True
        elif isinstance(rdata, dict) and not has_reject:
            rulings_valid = True
    elif isinstance(rdata, dict) and not has_reject:
        by_cid = {str(r.get("counterexample_id")): r for r in (rdata.get("rulings") or [])}
        blocking_ce_ids = {str(c["id"]) for c in blocking_ces if c.get("id")}
        rulings_valid = all(
            cid in by_cid and by_cid[cid].get("decision") in ("waive", "fold_as_law")
            for cid in blocking_ce_ids
        )

    if not rulings_valid:
        if not human_ces:
            return 0, lines, {
                **base_meta,
                "change": plan["change"],
                "base_commit": base_commit,
                "semantic_sha256": plan_sha,
                "cand_tree_sha256": cur_cand_sha,
                "counterexamples_sha256": ce_sha,
                "state": "S4_COUNTEREXAMPLE_RULING",
                "substate": "AGENT_REPAIR_REQUIRED",
                "next_task_type": "SUBAGENT_COUNTEREXAMPLE_REPAIR",
                "executor_role": "SUBAGENT",
                "recommended_subagent": "implement",
                "counterexamples_count": len(blocking_ces),
                "counterexamples": blocking_ces,
                "auto_closed_engineering_count": len(eng_ces),
                "rulings_error": rerr if rulings_file.is_file() else "",
            }
        return 0, lines, {
            **base_meta,
            "change": plan["change"],
            "base_commit": base_commit,
            "semantic_sha256": plan_sha,
            "cand_tree_sha256": cur_cand_sha,
            "counterexamples_sha256": ce_sha,
            "state": "S4_COUNTEREXAMPLE_RULING",
            "substate": "HUMAN_DECISION_REQUIRED",
            "next_task_type": "HUMAN_RULING_CHECKPOINT",
            "executor_role": "HUMAN_VIA_OMEGA",
            "recommended_subagent": None,
            "counterexamples_count": len(human_ces),
            "counterexamples": human_ces,
            "auto_closed_engineering_count": len(eng_ces),
            "rulings_error": rerr,
        }

    # 优先级 6：S5_READY_TO_FOLD（检查 fold_as_law 是否均已落盘）
    laws_ready, unmet_laws = check_fold_laws_ready(cdir, repo, plan)
    if not laws_ready:
        return 0, lines, {
            **base_meta,
            "change": plan["change"],
            "base_commit": base_commit,
            "semantic_sha256": plan_sha,
            "cand_tree_sha256": cur_cand_sha,
            "state": "S5_READY_TO_FOLD",
            "substate": "LAW_INTERNALIZE_PENDING",
            "next_task_type": "SUBAGENT_LAW_INTERNALIZE",
            "executor_role": "SUBAGENT",
            "recommended_subagent": "implement",
            "laws_ready": False,
            "unmet_laws": unmet_laws,
            "auto_closed_engineering_count": len(eng_ces),
        }

    return 0, lines, {
        **base_meta,
        "change": plan["change"],
        "base_commit": base_commit,
        "semantic_sha256": plan_sha,
        "cand_tree_sha256": cur_cand_sha,
        "state": "S5_READY_TO_FOLD",
        "substate": "READY",
        "next_task_type": "HUMAN_FOLD_CHECKPOINT",
        "executor_role": "HUMAN_VIA_OMEGA",
        "recommended_subagent": None,
        "laws_ready": True,
        "unmet_laws": [],
        "auto_closed_engineering_count": len(eng_ces),
    }
