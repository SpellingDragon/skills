#!/usr/bin/env python3
"""无历史双树即焚对抗与结构折叠引擎（⚙ ephemeral_engine）。

纯 Python 3 标准库实现，提供 v3 物理三区隔离沙箱、探针校准、双树签字、
沙箱工单交单围栏、三大防伪校准器（切片完备/双树动态差分/Diff AST 变异击杀）、
Stage-B 反例裁决、定长状态折叠与物理焚毁，以及供 osmp 步进机复用的纯函数状态推导。
"""
from __future__ import annotations

import ast
import concurrent.futures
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

import plan_ir  # noqa: E402
from verdict import fail, ok  # noqa: E402

MAX_RETRY = 2
DEFAULT_WO_VERIFY_MAX_SEC = 15.0
DEFAULT_CORE_SUITE_MAX_SEC = 120.0
DEFAULT_SYNTH_PILOT_SIZE = 12
DEFAULT_SYNTH_PILOT_THRESHOLD = 24
SYNTH_CHECKPOINT_SCHEMA_VERSION = 1
RESOURCE_UTIL_LIMIT = 0.80
RESOURCE_RESERVE_RATIO = 1.0 - RESOURCE_UTIL_LIMIT
RESOURCE_MEM_CRITICAL_USED = 0.90
RESOURCE_SCALE_UP_MEM_HEADROOM = 0.05
_CACHED_MEM_TOTAL_MB: float | None = None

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

def ephemeral_root_of(repo: Path, change_name: str) -> Path:
    """解析仓外即焚沙箱根目录：优先 OSMP_EPHEMERAL_ROOT，否则挂入系统临时目录 osmp-ephemeral-<hash>/<change>."""
    repo_path = Path(repo).resolve()
    safe_name = _norm_rel(change_name).replace("/", "_") or "default"
    override = os.environ.get("OSMP_EPHEMERAL_ROOT", "").strip()
    if override:
        return Path(override).resolve() / safe_name
    repo_hash = hashlib.sha256(str(repo_path).encode("utf-8")).hexdigest()[:12]
    return Path(tempfile.gettempdir()).resolve() / f"osmp-ephemeral-{repo_hash}" / safe_name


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
    cache_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPYCACHEPREFIX"] = str(cache_dir / "pycache")
    env["GOCACHE"] = str(cache_dir / "gocache")
    env["CARGO_TARGET_DIR"] = str(cache_dir / "cargo-target")
    env["OSMP_SANDBOX_CACHE"] = str(cache_dir)
    env["OSMP_SKIP_AUTO_VIEW_RENDER"] = "1"
    if extra:
        for k, v in extra.items():
            if v is not None:
                env[str(k)] = str(v)
    return env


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


def run_harness_script(
    script_path: Path,
    args: list[str],
    cwd: Path,
    eph_root: Path,
    timeout: int = 120,
    extra_env: dict = None,
) -> tuple[int, str, str]:
    """校验并执行仓外 harness 脚本，返回 (returncode, stdout, stderr)。"""
    sp = Path(script_path)
    is_fake, fake_reason = _is_fake_noop_script(sp)
    if is_fake:
        return 126, "", f"FAKE_OR_INVALID_SCRIPT: {fake_reason}"
    argv, err = _resolve_script_argv(sp, list(args))
    if argv is None:
        return 126, "", f"UNEXECUTABLE_SCRIPT: {err}"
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

    lock_data = {
        "schema_version": 3,
        "change": plan["change"],
        "base_commit": head_commit,
        "semantic_sha256": actual_sha,
        "ack_digest": expected_ack,
        "probe_sha256": _sha256_file(probe_file),
        "symptom_sha256": _sha256_file(sym_script),
        "base_red_exit_code": sym_rc,
        "signed_at": _utc_now(),
    }
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    (osmp_dir / "plan.lock.json").write_text(
        json.dumps(lock_data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    record_attempt(cdir, "sign", True, f"sha={actual_sha[:12]}")
    _try_render_html(cdir)
    ok(
        lines,
        f"osmp:已签字锁定(v3) {plan['change']} base={head_commit[:12]} sha={actual_sha[:12]} ack={expected_ack[:12]}",
        "osmp:签字完成",
    )
    return 0, lines


# ---------------------------------------------------------------------------
# 4. 候选树变更扫描、proven 收据与 done_v3
# ---------------------------------------------------------------------------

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

    filtered = []
    for rel in sorted(changed):
        if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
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


def _resolve_wo_verify_budget_sec() -> float:
    raw = os.environ.get("OSMP_WO_VERIFY_MAX_SEC", "").strip()
    if raw:
        try:
            val = float(raw)
            if math.isfinite(val) and val > 0:
                return val
        except ValueError:
            pass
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


def _resolve_min_mutation_kill_rate(plan: dict, eff_cs: dict | None) -> float | None:
    def _valid_rate(raw) -> float | None:
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            val = float(raw)
            if math.isfinite(val) and 0.0 <= val <= 1.0:
                return val
        return None

    if isinstance(eff_cs, dict):
        rate = _valid_rate(eff_cs.get("min_mutation_kill_rate"))
        if rate is not None:
            return rate
    if isinstance(plan, dict):
        rate = _valid_rate(plan.get("min_mutation_kill_rate"))
        if rate is not None:
            return rate
    raw_env = os.environ.get("OSMP_MIN_MUTATION_KILL_RATE", "").strip()
    if raw_env:
        try:
            val = float(raw_env)
            if math.isfinite(val) and 0.0 <= val <= 1.0:
                return val
        except ValueError:
            pass
    return None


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


def done_v3(change_dir, order_id: str, repo_root=None) -> tuple[int, list[str], str]:
    """v3 沙箱工单交单围栏：核基线、防测试驻留、防越界与哈希漂移、跑工单验证脚本并写 proven 收据。"""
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

    # 同轮就绪单写面按连通分量互斥，同仓并发时兄弟单未落账的脏文件归其自身交单围栏裁决
    sibling_touches = [rel for item in ready if item["wo_id"] != order_id for rel in item["touches"]]
    for rel in changed:
        cur_hash = _file_hash_or_absent(repo / rel)
        if prev_hashes.get(rel) == cur_hash:
            continue
        if _matches_whitelist(rel, wo["touches"]) or _matches_whitelist(rel, sibling_touches):
            continue
        bad += fail(
            lines,
            f"osmp:沙箱写面越界 文件 {rel} 不属于工单 {order_id} 或同轮就绪兄弟单白名单 {wo['touches']} (✗R17)",
            "osmp:沙箱写面越界",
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
        budget_sec = _resolve_wo_verify_budget_sec()
        timeout_sec = max(1, int(math.ceil(budget_sec)))
        for vscript in verify_scripts:
            t0 = time.monotonic()
            rc, out, err = run_harness_script(
                vscript,
                ["--repo", str(repo)],
                cwd=repo,
                eph_root=eph_root,
                timeout=timeout_sec,
            )
            elapsed_sec = time.monotonic() - t0
            total_verify_elapsed += elapsed_sec
            combined = (out or "") + (err or "")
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

    verify_sha = ""
    if verify_scripts:
        vh = hashlib.sha256()
        for vscript in verify_scripts:
            vh.update(_sha256_file(vscript).encode("ascii"))
        verify_sha = vh.hexdigest()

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


def _parse_unified0_diff(tree: Path, base_commit: str, rel_cdir: str = "") -> tuple[dict[str, list[dict]], set[str]]:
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
                        "substantive": False,
                    }
                continue
            if cur_hunk is not None and raw.startswith("+") and not raw.startswith("+++"):
                cur_hunk["added_lines"].append(raw[1:])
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
                    ast.parse(cur_text)
                except (SyntaxError, ValueError):
                    continue
                cur_norm = _normalized_code_sha256(cur_bytes, rel_file)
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
                        ast.parse(reverted_text)
                    except (SyntaxError, ValueError):
                        continue
                    if _normalized_code_sha256(reverted_text.encode("utf-8"), rel_file) == cur_norm:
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
                    "substantive": _lines_have_substantive_code(content_lines),
                })

    return hunks_by_file, new_files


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
        stripped = _strip_c_style_comments(text)
    else:
        stripped = _strip_hash_comments(text)
    collapsed = re.sub(r"\s+", " ", stripped).strip()
    return _sha256_bytes(collapsed.encode("utf-8"))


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
) -> Path:
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema_version": 3,
        "change": change_name,
        "base_commit": base_commit,
        "plan_sha256": plan_sha,
        "cand_tree_sha256": cand_sha,
        "cand_file_hashes": dict(sorted(cand_file_hashes.items())),
        "generated_at": _utc_now(),
        "hard_blocks": hard_blocks,
        "counterexamples": counterexamples,
        "calibration": calibration,
    }
    out_path = osmp_dir / "counterexamples.json"
    out_path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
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
        else:
            src_base = base_tree / rel
            if src_base.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src_base.read_bytes())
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


def _build_reverse_file_impact_map(cand_graph: dict, repo: Path | None = None) -> dict[str, set[str]]:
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
            proc = subprocess.run(
                ["git", "-C", str(repo_path), "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard"],
                capture_output=True, text=True,
            )
            if proc.returncode == 0:
                raw_paths = proc.stdout.splitlines()
            else:
                raw_paths = []
                for root, dirs, files in os.walk(repo_path):
                    dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules", ".venv")]
                    for fn in files:
                        raw_paths.append(str((Path(root) / fn).relative_to(repo_path)))

            rel_candidates: list[str] = []
            seen_rel: set[str] = set()
            for raw in raw_paths:
                rel = _norm_rel(raw)
                if not rel or rel in seen_rel:
                    continue
                parts = rel.split("/")
                if ".git" in parts or "__pycache__" in parts or rel.startswith("openspec/"):
                    continue
                if not (_is_code_file(rel) or _is_test_file(rel)):
                    continue
                if (repo_path / rel).is_file():
                    seen_rel.add(rel)
                    rel_candidates.append(rel)
                    all_files.add(rel)

            file_texts: dict[str, str] = {}
            for rel in rel_candidates:
                try:
                    file_texts[rel] = (repo_path / rel).read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue

            code_matchers: list[tuple[str, str, re.Pattern[str] | None]] = []
            for rel_a in rel_candidates:
                if not _is_code_file(rel_a):
                    continue
                p_a = Path(rel_a)
                stem = p_a.stem
                stem_re = (
                    re.compile(rf"\b{re.escape(stem)}\b")
                    if stem and len(stem) >= 2 and stem not in ("__init__", "__main__")
                    else None
                )
                code_matchers.append((rel_a, p_a.name, stem_re))

            for rel_b, text_b in file_texts.items():
                for rel_a, name_a, stem_re_a in code_matchers:
                    if rel_a == rel_b:
                        continue
                    if name_a in text_b or (stem_re_a is not None and stem_re_a.search(text_b) is not None):
                        _add_edge(rel_a, rel_b)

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


def _order_verify_scripts_for_mutant(
    verify_entries: list[dict],
    mut_file: str,
    impacted_files: set[str] | None = None,
) -> tuple[list[Path], list[Path]]:
    matched: list[dict] = []
    unmatched: list[dict] = []
    target = str(mut_file or "").strip()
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


def _sample_host_resources(eph_root: Path | None = None) -> dict:
    """采集宿主机实时 CPU/负载/内存/磁盘相对利用率（纯标准库，无第三方依赖）。"""
    global _CACHED_MEM_TOTAL_MB
    cpu_count = max(1, os.cpu_count() or 4)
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
    load_1m = max(0.0, float(resources.get("load_1m") or 0.0))
    raw_load_ratio = resources.get("load_ratio")
    load_ratio = max(0.0, float(raw_load_ratio)) if raw_load_ratio is not None else (load_1m / float(cpu_count))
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
        or load_ratio >= RESOURCE_UTIL_LIMIT
        or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_UTIL_LIMIT)
    ):
        init_w = 1
    else:
        headroom_ratio = max(0.0, RESOURCE_UTIL_LIMIT - load_ratio)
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
    ) -> None:
        self.mutant_count = max(1, int(mutant_count))
        self.resource_sampler = resource_sampler or _sample_host_resources
        self.worktree_mb = max(0.0, float(worktree_mb))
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

    def max_pool_workers(self) -> int:
        if self.pinned_workers is not None:
            return self.pinned_workers
        cpu_count = max(1, int(self.last_resources.get("cpu_count") or os.cpu_count() or 4))
        cpu_cap = _floor_pow2(max(1, int(math.floor(float(cpu_count) * RESOURCE_UTIL_LIMIT + 1e-9))))
        return _floor_pow2(max(1, min(self.mutant_count, cpu_cap)))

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
        min_batch = max(2, self.current_workers)
        if self.window_completed < min_batch and not (self.window_completed >= 2 and elapsed_win >= 5.0):
            return self.current_workers, None

        res = dict(self.resource_sampler() or {})
        self.last_resources = res
        cpu_count = max(1, int(res.get("cpu_count") or os.cpu_count() or 4))
        effective_horizon = max(self.current_workers, remaining + self.current_workers, 2)
        _, live_ceiling = _compute_resource_worker_bounds(
            effective_horizon, res, worktree_mb=self.worktree_mb
        )
        raw_load_ratio = res.get("load_ratio")
        load_1m = max(0.0, float(res.get("load_1m") or 0.0))
        load_ratio = max(0.0, float(raw_load_ratio)) if raw_load_ratio is not None else (load_1m / float(cpu_count))
        vm_pressure = int(res.get("vm_pressure_level") or 1)
        mem_used_ratio = _extract_mem_used_ratio(res)

        win_wall = max(0.05, elapsed_win)
        cur_tput = float(self.window_completed) / win_wall
        cur_mean_core = self.window_core_sum / float(self.window_completed)

        old_w = self.current_workers
        new_w = old_w
        reason: str | None = None

        if vm_pressure >= 4 or (mem_used_ratio is not None and mem_used_ratio >= RESOURCE_MEM_CRITICAL_USED):
            new_w = 1
            self.cooldown_windows = 3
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
                load_ratio > RESOURCE_UTIL_LIMIT
                or (
                    self.prev_window_mean_core is not None
                    and self.prev_window_mean_core > 0.0
                    and cur_mean_core > self.prev_window_mean_core * 1.35
                )
            )
        ):
            new_w = max(1, min(_floor_pow2(self.prev_window_workers), live_ceiling))
            self.thrash_cap = new_w
            self.thrash_cap_ttl = 6
            self.cooldown_windows = 2
            self.thrash_backoff_events += 1
            reason = "throughput_regression"
        elif (
            load_ratio > RESOURCE_UTIL_LIMIT
            or (mem_used_ratio is not None and mem_used_ratio > RESOURCE_UTIL_LIMIT)
            or old_w > live_ceiling
        ):
            if load_ratio > RESOURCE_UTIL_LIMIT or (mem_used_ratio is not None and mem_used_ratio > RESOURCE_UTIL_LIMIT):
                new_w = max(1, min(_floor_pow2(max(1, old_w // 2)), live_ceiling))
            else:
                new_w = max(1, live_ceiling)
            self.cooldown_windows = 2
            if new_w < old_w:
                reason = "resource_pressure"
        else:
            if self.thrash_cap_ttl > 0:
                self.thrash_cap_ttl -= 1
                if self.thrash_cap_ttl == 0:
                    self.thrash_cap = None
            if self.cooldown_windows > 0:
                self.cooldown_windows -= 1
            elif (
                vm_pressure < 4
                and (load_ratio + (float(old_w) / float(cpu_count))) <= RESOURCE_UTIL_LIMIT + 1e-9
                and (
                    mem_used_ratio is None
                    or mem_used_ratio <= (RESOURCE_UTIL_LIMIT - RESOURCE_SCALE_UP_MEM_HEADROOM) + 1e-9
                )
                and remaining >= old_w * 2
            ):
                cap = live_ceiling
                if self.thrash_cap is not None and self.thrash_cap_ttl > 0:
                    cap = min(cap, self.thrash_cap)
                next_w = old_w * 2
                if next_w <= cap:
                    new_w = next_w
                    reason = "headroom_available"

        if new_w > old_w:
            self.scale_up_events += 1
            self.last_action = "up"
        elif new_w < old_w:
            self.scale_down_events += 1
            self.last_action = "down"
        else:
            self.last_action = "hold"

        self.current_workers = new_w
        self.peak_workers = max(self.peak_workers, new_w)
        self.min_workers = min(self.min_workers, new_w)
        self.prev_window_workers = old_w
        self.prev_window_tput = cur_tput
        self.prev_window_mean_core = cur_mean_core
        self.window_completed = 0
        self.window_core_sum = 0.0
        self.window_wall_start = cur_now
        return self.current_workers, reason


def _synth_checkpoint_path(eph_root: Path) -> Path:
    return Path(eph_root) / "cache" / "synth_checkpoint.json"


def _compute_harness_fingerprint(
    verify_scripts: list[Path],
    sym_script: Path | None,
    pbt_script: Path | None,
    mutator_script: Path | None,
) -> str:
    entries: list[tuple[str, str]] = []
    for label, sp in (
        ("symptom_witness", sym_script),
        ("blind_pbt", pbt_script),
        ("diff_mutator", mutator_script),
    ):
        if sp is not None and Path(sp).is_file():
            entries.append((label, _sha256_file(Path(sp))))
    for vs in sorted(verify_scripts, key=lambda p: p.name):
        if Path(vs).is_file():
            entries.append((f"verify:{vs.name}", _sha256_file(Path(vs))))
    raw = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_synth_ctx_key(
    cand_sha: str,
    base_commit: str,
    plan_sha: str,
    harness_fp: str,
    baseline_pbt_count: int,
) -> str:
    payload = {
        "schema_version": SYNTH_CHECKPOINT_SCHEMA_VERSION,
        "cand_sha": cand_sha,
        "base_commit": base_commit,
        "plan_sha": plan_sha,
        "harness_fp": harness_fp,
        "baseline_pbt_count": int(baseline_pbt_count),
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
    killed_count = sum(1 for entry in ckpt_results.values() if isinstance(entry, dict) and entry.get("killed"))
    survived_count = max(0, evaluated_count - killed_count)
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
    if data.get("ctx_key") != expected_ctx_key:
        return None
    if not isinstance(data.get("results"), dict):
        return None
    return data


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
        count += sum(1 for h in hunks if h.get("substantive"))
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
        if not isinstance(data, dict) or data.get("schema_version") != SYNTH_CHECKPOINT_SCHEMA_VERSION:
            return None
        cand_sha = compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
        if (
            data.get("cand_sha") != cand_sha
            or data.get("plan_sha") != plan_sha
            or data.get("base_commit") != base_commit
        ):
            return None
        harness_dir = eph_root / "harness"
        proven_orders = proven_orders_v3(cdir)
        verify_entries = _collect_proven_verify_entries(harness_dir, proven_orders)
        verify_scripts = [e["script"] for e in verify_entries]
        harness_fp = _compute_harness_fingerprint(
            verify_scripts,
            _find_harness_script(harness_dir, "symptom_witness"),
            _find_harness_script(harness_dir, "blind_pbt"),
            _find_harness_script(harness_dir, "diff_mutator"),
        )
        if data.get("harness_fp") != harness_fp:
            return None
        results = data.get("results")
        telemetry = data.get("telemetry")
        if not isinstance(results, dict) or not isinstance(telemetry, dict):
            return None
        total = max(len(results), int(data.get("total_mutants") or 0))
        completed = len(results)
        killed = sum(1 for v in results.values() if isinstance(v, dict) and v.get("killed"))
        return {
            "total_mutants": total,
            "completed": completed,
            "remaining": max(0, total - completed),
            "killed": killed,
            "survived": max(0, completed - killed),
            "base_suite_elapsed_sec": float(data.get("base_suite_elapsed_sec") or 0.0),
            "telemetry": telemetry,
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
    )
    raw, parse_err = _parse_json_output(out, fallback_file=pbt_out)
    if not isinstance(raw, dict):
        return None, rc, f"blind_pbt 输出非法 JSON (exit={rc}): {parse_err}; stderr={(err or '')[:200]}"
    cases = raw.get("executed_cases")
    if not isinstance(cases, int) or isinstance(cases, bool) or cases <= 0:
        return None, rc, f"blind_pbt executed_cases 必须为正整数（实际={cases}）"
    findings = raw.get("findings", [])
    if not isinstance(findings, list):
        return None, rc, "blind_pbt findings 必须为数组"
    return {"executed_cases": cases, "findings": findings}, rc, ""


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
) -> tuple[bool, str]:
    def _run_verify(vscript: Path) -> tuple[bool, str]:
        t0 = time.monotonic()
        vto = _script_timeout_for(vscript.name, timeout, script_timings, dynamic_timeout)
        vrc, vout, verr = run_harness_script(
            vscript, ["--repo", str(scratch)], cwd=scratch, eph_root=eph_root, timeout=vto
        )
        if timings_out is not None:
            timings_out[vscript.name] = round(time.monotonic() - t0, 4)
        if vrc != 0 or not ((vout or "") + (verr or "")).strip():
            return False, f"{vscript.name} failed (exit={vrc})"
        return True, ""

    def _run_sym() -> tuple[bool, str]:
        t0 = time.monotonic()
        sto = _script_timeout_for(sym_script.name, timeout, script_timings, dynamic_timeout)
        rc, out, err = run_harness_script(
            sym_script, ["--repo", str(scratch)], cwd=scratch, eph_root=eph_root, timeout=sto
        )
        if timings_out is not None:
            timings_out[sym_script.name] = round(time.monotonic() - t0, 4)
        if rc != 0 or not ((out or "") + (err or "")).strip():
            return False, f"symptom_witness failed (exit={rc}): {((out or '') + (err or ''))[-1200:]}"
        return True, ""

    def _run_pbt() -> tuple[bool, str]:
        t0 = time.monotonic()
        pto = _script_timeout_for(pbt_script.name, timeout, script_timings, dynamic_timeout)
        pbt_data, pbt_rc, pbt_err = _run_blind_pbt(
            pbt_script, tree_base, scratch, eph_root, harness_dir,
            timeout=pto, pbt_out_dir=pbt_out_dir,
        )
        if timings_out is not None:
            timings_out[pbt_script.name] = round(time.monotonic() - t0, 4)
        if pbt_data is None:
            return False, f"blind_pbt error: {pbt_err}"
        if len(pbt_data["findings"]) > baseline_pbt_count:
            return False, f"blind_pbt findings increased ({len(pbt_data['findings'])} > {baseline_pbt_count})"
        if pbt_rc != 0 and len(pbt_data["findings"]) == 0:
            return False, f"blind_pbt exited non-zero ({pbt_rc})"
        return True, ""

    if matched_scripts is not None or unmatched_scripts is not None:
        for vscript in (matched_scripts or []):
            ok_v, msg_v = _run_verify(vscript)
            if not ok_v:
                return False, msg_v
        if script_timings is not None:
            # 剩余 AND 检查按实测耗时升序短路，与原集合数学等价且避免先跑重型探针
            tail_checks: list[tuple[float, int, str, str, Path | None]] = []
            for vscript in (unmatched_scripts or []):
                tail_checks.append((float(script_timings.get(vscript.name, 5.0)), 0, vscript.name, "verify", vscript))
            tail_checks.append((float(script_timings.get(sym_script.name, 5.0)), 1, sym_script.name, "symptom", None))
            tail_checks.append((float(script_timings.get(pbt_script.name, 10.0)), 2, pbt_script.name, "pbt", None))
            tail_checks.sort(key=lambda item: (item[0], item[1], item[2]))
            for _cost, _rank, _name, kind, vsp in tail_checks:
                if kind == "verify" and vsp is not None:
                    ok_c, msg_c = _run_verify(vsp)
                elif kind == "symptom":
                    ok_c, msg_c = _run_sym()
                else:
                    ok_c, msg_c = _run_pbt()
                if not ok_c:
                    return False, msg_c
            return True, "all verification checks passed"
        ok_s, msg_s = _run_sym()
        if not ok_s:
            return False, msg_s
        for vscript in (unmatched_scripts or []):
            ok_v, msg_v = _run_verify(vscript)
            if not ok_v:
                return False, msg_v
        ok_p, msg_p = _run_pbt()
        if not ok_p:
            return False, msg_p
        return True, "all verification checks passed"

    ok_s, msg_s = _run_sym()
    if not ok_s:
        return False, msg_s
    for vscript in verify_scripts:
        ok_v, msg_v = _run_verify(vscript)
        if not ok_v:
            return False, msg_v
    ok_p, msg_p = _run_pbt()
    if not ok_p:
        return False, msg_p
    return True, "all verification checks passed"


def cmd_synth(
    change_dir,
    repo_root=None,
    pilot_count: int | None = None,
    time_budget_sec: float | None = None,
    resource_sampler=None,
) -> tuple[int, list[str], str]:
    """执行盲对抗合成与三大语言无关校准器，产出 .osmp/counterexamples.json（支持试跑校准与断点续跑）。"""
    import logical_view  # lazy import to avoid circular dependency

    t_cmd0 = time.monotonic()
    if time_budget_sec is None:
        raw_budget = os.environ.get("OSMP_SYNTH_TIME_BUDGET_SEC", "").strip()
        if raw_budget:
            try:
                parsed_b = float(raw_budget)
                if parsed_b > 0:
                    time_budget_sec = parsed_b
            except ValueError:
                pass
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines: list[str] = []
    mode_tag = f"pilot={pilot_count}" if (pilot_count is not None and pilot_count > 0) else "full"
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

    all_leaf_ids = set(plan_ir.leaf_graph(plan).keys())
    proven_orders = proven_orders_v3(cdir)
    proven_set = proven_leaves_v3(cdir)
    if not all_leaf_ids.issubset(proven_set):
        missing = sorted(all_leaf_ids - proven_set)
        lines.append(f"FAIL osmp:尚有未证叶工单 {', '.join(missing)}，禁止进入对抗合成")
        return 1, lines, "\n".join(lines) + "\n"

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
    }

    bad = 0
    bad += verify_tree_base_clean(dirs["tree_base"], base_commit, lines)
    bad += _check_resident_test_files(changed, plan, lines, repo=repo)
    if bad != 0:
        record_attempt(cdir, "synth", False, "; ".join(lines))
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
    diff_hunks, new_files = _parse_unified0_diff(repo, base_commit, rel_cdir=rel_cdir)

    cand_syms_by_file: dict[str, list[dict]] = {}
    sym_by_id: dict[str, dict] = {}
    for sym in cand_graph["symbols"]:
        cand_syms_by_file.setdefault(sym["file"], []).append(sym)
        sym_by_id[sym["id"]] = sym

    slicer_bad = 0
    substantive_hunks: list[dict] = []
    for rel_file in sorted(diff_hunks.keys()):
        if not _is_code_file(rel_file) or _is_test_file(rel_file):
            continue
        file_sub_hunks = [h for h in diff_hunks[rel_file] if h["substantive"]]
        if not file_sub_hunks:
            continue
        substantive_hunks.extend(file_sub_hunks)
        if not cand_syms_by_file.get(rel_file):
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
    for sym in changed_syms:
        sid = sym["id"]
        if sid in reachable:
            continue
        short_name = sid.split(".")[-1].split(":")[-1]
        is_declared_port = (sid in declared_port_symbols) or (short_name in declared_port_symbols)
        if is_declared_port:
            continue
        if (not sym.get("exported", False)) or bool(prod_entry_roots):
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

    # Step 3a: 未变异 tree-scratch 全套验证先验全绿，同时记录各脚本真实基线耗时供 Step 3d 成本排序与动态超时
    base_script_timings: dict[str, float] = {}
    for entry in verify_entries:
        base_script_timings[entry["script"].name] = float(entry.get("elapsed_sec", 5.0))
    base_suite_elapsed_sec = 0.0
    if sym_script is not None:
        step3a_timeout = max(120, int(math.ceil(max(sym_cand_elapsed, pbt_cand_elapsed) * 3.0 + 30.0)))
        t_base_suite0 = time.monotonic()
        base_suite_ok, base_suite_reason = _run_mutation_suite_on_scratch(
            tree_scratch_proj, tree_base_proj, eph_root, dirs["harness"],
            sym_script, verify_scripts, pbt_script, baseline_pbt_count,
            timeout=step3a_timeout,
            timings_out=base_script_timings,
        )
        base_suite_elapsed_sec = round(time.monotonic() - t_base_suite0, 3)
        if not base_suite_ok:
            hard_blocks.append({
                "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                "file": "tree-scratch",
                "message": f"未变异 tree-scratch 验证套件未通过: {base_suite_reason}",
            })
            _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
            if fail(
                lines,
                f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 未变异 tree-scratch 验证套件失败: {base_suite_reason} (✗R46)",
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

    validated_mutants: list[dict] = []
    covered_hunk_indices: set[int] = set()
    if raw_mutants is not None:
        if substantive_hunks and not raw_mutants:
            hard_blocks.append({
                "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                "file": "mutants/manifest.json",
                "message": "存在实质代码 Diff Hunk 但 mutants 列表为空",
            })
            mut_bad += fail(lines, "osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 存在实质代码 Diff 但未产出任何变异体 (✗R46)", "osmp:变异探针失格")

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

            file_diff_ranges = [
                (h["cand_start"], h["cand_end"])
                for h in diff_hunks.get(mfile, [])
                if h["substantive"]
            ]
            touched_lines = sorted(touched_map[mfile])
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

            apply_flags = ["git", "-C", str(tree_scratch_proj), "apply"]
            check_proc = subprocess.run([*apply_flags, "--check", str(patch_path)], capture_output=True, text=True)
            use_unidiff_zero = False
            if check_proc.returncode != 0 and is_zero_ctx:
                z_proc = subprocess.run([*apply_flags, "--unidiff-zero", "--check", str(patch_path)], capture_output=True, text=True)
                if z_proc.returncode == 0:
                    check_proc = z_proc
                    use_unidiff_zero = True
            if check_proc.returncode != 0:
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": mfile,
                    "message": f"变异体 {mid} git apply --check 失败: {(check_proc.stderr or check_proc.stdout).strip()[:200]}",
                })
                mut_bad += fail(
                    lines,
                    f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 无法干净应用到 tree-scratch (✗R46)",
                    "osmp:变异探针失格",
                )
                continue

            target_fp = tree_scratch_proj / mfile
            orig_bytes = target_fp.read_bytes() if target_fp.is_file() else b""
            before_norm = _normalized_code_sha256(orig_bytes, mfile)
            apply_cmd = [*apply_flags, *(["--unidiff-zero"] if use_unidiff_zero else []), str(patch_path)]
            try:
                app_proc = subprocess.run(apply_cmd, capture_output=True, text=True)
                if app_proc.returncode != 0:
                    hard_blocks.append({
                        "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                        "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                        "file": mfile,
                        "message": f"变异体 {mid} 应用补丁失败",
                    })
                    mut_bad += fail(lines, f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — 变异体 {mid} 应用失败 (✗R46)", "osmp:变异探针失格")
                    continue
                after_bytes = target_fp.read_bytes() if target_fp.is_file() else b""
                after_norm = _normalized_code_sha256(after_bytes, mfile)
            finally:
                _restore_scratch_files(tree_scratch_proj, [mfile], cand_snapshot, tree_base_proj)

            if before_norm == after_norm:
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

            for h_idx, shunk in enumerate(substantive_hunks):
                if shunk["file"] == mfile and any(shunk["cand_start"] <= ln <= shunk["cand_end"] for ln in touched_lines):
                    covered_hunk_indices.add(h_idx)

            validated_mutants.append({
                "id": mid,
                "file": mfile,
                "line": int(m.get("line") or touched_lines[0]),
                "patch_path": patch_path,
                "patch_text": patch_text,
                "use_unidiff_zero": use_unidiff_zero,
            })

        for h_idx, shunk in enumerate(substantive_hunks):
            if h_idx not in covered_hunk_indices:
                hard_blocks.append({
                    "id": f"HB-MUTATOR-{len(hard_blocks) + 1:03d}",
                    "code": "CALIBRATION_FAIL:MUTATOR_FAKE",
                    "file": shunk["file"],
                    "message": f"实质代码 Diff Hunk {shunk['file']}:{shunk['cand_start']}-{shunk['cand_end']} 缺少变异体覆盖",
                })
                mut_bad += fail(
                    lines,
                    f"osmp:变异探针失格 CALIBRATION_FAIL:MUTATOR_FAKE — Diff Hunk {shunk['file']}:{shunk['cand_start']}-{shunk['cand_end']} 未被任何变异体覆盖 (✗R46)",
                    "osmp:变异探针失格",
                )

    if mut_bad != 0:
        _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
        record_attempt(cdir, "synth", False, "; ".join(lines))
        return 1, lines, "\n".join(lines) + "\n"

    # Step 3d: 资源感知自适应并发 + 增量断点续跑 + 可选小批量试跑/时间片暂停
    calibration["mutants_total"] = len(validated_mutants)
    sorted_mutants = sorted(validated_mutants, key=lambda x: (x["id"], x["file"], x["line"]))
    mut_keys = [_mutant_content_key(m["file"], m["patch_text"]) for m in sorted_mutants]
    reverse_impact_map = _build_reverse_file_impact_map(cand_graph, repo=tree_scratch_proj)
    harness_fp = _compute_harness_fingerprint(verify_scripts, sym_script, pbt_script, mutator_script)
    ctx_key = _compute_synth_ctx_key(cand_sha, base_commit, plan_sha, harness_fp, baseline_pbt_count)
    ckpt_path = _synth_checkpoint_path(eph_root)

    _cleanup_stale_worker_worktrees(repo, eph_root, dirs["cache"])

    prev_ckpt = _load_synth_checkpoint(ckpt_path, ctx_key)
    prev_telemetry = prev_ckpt.get("telemetry") if isinstance(prev_ckpt, dict) else None
    valid_mut_key_set = set(mut_keys)
    ckpt_results: dict[str, dict] = {}
    if isinstance(prev_ckpt, dict) and isinstance(prev_ckpt.get("results"), dict):
        for mk, entry in prev_ckpt["results"].items():
            if mk in valid_mut_key_set and isinstance(entry, dict) and "killed" in entry:
                ckpt_results[mk] = dict(entry)

    results_by_idx: dict[int, bool] = {}
    for idx, mk in enumerate(mut_keys):
        if mk in ckpt_results:
            results_by_idx[idx] = bool(ckpt_results[mk]["killed"])
    reused_count = len(results_by_idx)
    pending_indices = [idx for idx in range(len(sorted_mutants)) if idx not in results_by_idx]

    if reused_count > 0:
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

    t_synth0 = time.monotonic()
    mode_label = "pinned" if pinned_workers is not None else "adaptive"
    res0 = controller.last_resources
    print(
        f"SYNTH_PROGRESS phase=kill mutants={len(sorted_mutants)} cached={reused_count} "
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
            "ctx_key": ctx_key,
            "cand_sha": cand_sha,
            "plan_sha": plan_sha,
            "base_commit": base_commit,
            "harness_fp": harness_fp,
            "updated_at": _utc_now(),
            "total_mutants": len(sorted_mutants),
            "base_suite_elapsed_sec": base_suite_elapsed_sec,
            "script_baseline_sec": base_script_timings,
            "results": ckpt_results,
            "telemetry": tel,
        }
        return payload, tel

    def _flush_checkpoint(run_wall_sec: float, eval_n: int) -> dict:
        payload, tel = _build_ckpt_payload(run_wall_sec, eval_n)
        try:
            _save_synth_checkpoint(ckpt_path, payload)
        except OSError:
            pass
        return tel

    def _eval_mutant(idx: int, slot: tuple[int, Path, dict, Path]) -> tuple[int, bool, float, str]:
        _slot_id, w_proj, w_snap, w_pbt_dir = slot
        mut = sorted_mutants[idx]
        t_m0 = time.monotonic()
        try:
            apply_cmd = [
                "git", "-C", str(w_proj), "apply",
                *(["--unidiff-zero"] if mut["use_unidiff_zero"] else []),
                str(mut["patch_path"]),
            ]
            try:
                proc = subprocess.run(apply_cmd, capture_output=True, text=True)
                if proc.returncode != 0:
                    return idx, True, time.monotonic() - t_m0, "apply_failed"
                suite_passed = False
                suite_reason = ""
                if sym_script is not None:
                    mut_rel = _norm_rel(mut["file"])
                    matched_s, unmatched_s = _order_verify_scripts_for_mutant(
                        verify_entries,
                        mut["file"],
                        impacted_files=reverse_impact_map.get(mut_rel, {mut_rel}),
                    )
                    suite_passed, suite_reason = _run_mutation_suite_on_scratch(
                        w_proj, tree_base_proj, eph_root, dirs["harness"],
                        sym_script, verify_scripts, pbt_script, baseline_pbt_count,
                        timeout=30,
                        matched_scripts=matched_s,
                        unmatched_scripts=unmatched_s,
                        pbt_out_dir=w_pbt_dir,
                        script_timings=base_script_timings,
                        dynamic_timeout=True,
                    )
                killer_tag = "" if suite_passed else (suite_reason.split()[0] if suite_reason else "killed")
                return idx, (not suite_passed), time.monotonic() - t_m0, killer_tag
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
            slot_queue.put((0, tree_scratch_proj, cand_snapshot, pbt_dir_0))
            provisioned_slots = 1
            pool_max = max(1, controller.max_pool_workers())
            provision_ceiling = pool_max

            def _maybe_provision_slot() -> bool:
                nonlocal provisioned_slots, provision_ceiling
                if provisioned_slots >= provision_ceiling:
                    return False
                w_idx = provisioned_slots
                wt_dir = eph_root / f"tree-scratch-{w_idx}"
                extra_worktrees.append(wt_dir)
                w_ok, _w_err, w_snap = _sync_cand_to_scratch(repo, wt_dir, base_commit, rel_cdir)
                if not w_ok:
                    provision_ceiling = provisioned_slots
                    return False
                w_proj = _worktree_project_root(wt_dir, repo)
                w_pbt_dir = dirs["cache"] / f"pbt-worker-{w_idx}"
                w_pbt_dir.mkdir(parents=True, exist_ok=True)
                extra_pbt_dirs.append(w_pbt_dir)
                slot_queue.put((w_idx, w_proj, w_snap, w_pbt_dir))
                provisioned_slots += 1
                return True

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
                        and (time.monotonic() - t_cmd0) >= time_budget_sec
                    ):
                        paused_by_budget = True

                    if not interrupted_by_signal and not paused_by_budget:
                        desired_w = min(controller.current_workers, provision_ceiling)
                        while next_pos < len(target_indices) and len(in_flight) < desired_w:
                            try:
                                slot = slot_queue.get_nowait()
                            except _queue_mod.Empty:
                                if provisioned_slots < desired_w and _maybe_provision_slot():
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
                        r_idx, is_killed, core_sec, killer_tag = fut.result()
                        results_by_idx[r_idx] = is_killed
                        m_obj = sorted_mutants[r_idx]
                        ckpt_results[mut_keys[r_idx]] = {
                            "id": m_obj["id"],
                            "file": m_obj["file"],
                            "line": m_obj["line"],
                            "killed": bool(is_killed),
                            "core_sec": round(core_sec, 4),
                            "killer": killer_tag,
                        }
                        evaluated_now += 1
                        now_ts = time.monotonic()
                        rem_target = max(0, len(target_indices) - evaluated_now)
                        old_w = controller.current_workers
                        new_w, adapt_reason = controller.record_completion(
                            core_sec,
                            remaining=rem_target,
                            now=now_ts,
                        )
                        if adapt_reason:
                            ar = controller.last_resources
                            print(
                                f"SYNTH_PROGRESS phase=adapt workers={old_w}->{new_w} reason={adapt_reason} "
                                f"load_ratio={ar.get('load_ratio')} vm_pressure={ar.get('vm_pressure_level')} "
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
                            cur_done = len(results_by_idx)
                            cur_killed = sum(1 for v in results_by_idx.values() if v)
                            cur_survived = cur_done - cur_killed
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
    final_telemetry = (
        _flush_checkpoint(run_wall_sec, evaluated_now)
        if sorted_mutants
        else _build_ckpt_payload(run_wall_sec, evaluated_now)[1]
    )

    if len(results_by_idx) < len(sorted_mutants):
        done_n = len(results_by_idx)
        rem_n = len(sorted_mutants) - done_n
        killed_so_far = sum(1 for v in results_by_idx.values() if v)
        kill_pct = (100.0 * float(killed_so_far) / float(done_n)) if done_n > 0 else 0.0
        est_rem_sec = _estimate_remaining_synth_sec(
            rem_n,
            final_telemetry,
            base_suite_elapsed_sec=base_suite_elapsed_sec,
        )
        rec_timeout_ms = _recommended_watchdog_timeout_ms(est_rem_sec, safety_factor=1.8, floor_sec=300.0)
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
        partial_lines = [
            status_header,
            f"CHANGE: {plan['change']}",
            f"CAND_TREE_SHA256: {cand_sha}",
            f"PILOT_EVALUATED: {evaluated_now}",
            f"CHECKPOINT_COMPLETED: {done_n}/{len(sorted_mutants)}",
            f"REMAINING_MUTANTS: {rem_n}",
            f"PILOT_KILL_RATE: {killed_so_far}/{done_n} ({kill_pct:.1f}%)",
            (
                f"MEASURED_CORE_SEC_PER_MUTANT: mean={final_telemetry['mean_core_sec']:.2f} "
                f"p50={final_telemetry['p50_core_sec']:.2f} p90={final_telemetry['p90_core_sec']:.2f}"
            ),
            (
                f"MEASURED_WALL_SEC_PER_MUTANT: {final_telemetry['wall_sec_per_mutant']:.2f} "
                f"(workers={obs_w}, peak={peak_w}, min={min_w}, scale_up={controller.scale_up_events}, scale_down={controller.scale_down_events})"
            ),
            f"ESTIMATED_REMAINING_SEC: {int(round(est_rem_sec))}",
            f"EXEC_HINT: background=true, timeout_ms={rec_timeout_ms}, env=PYTHONUNBUFFERED=1, OSMP_SYNTH_WORKERS={worker_desc}",
            "EXEC_NOTE: completed mutants are persisted in reusable checkpoint; timeout_ms has no artificial cap (optional: pass --time-budget <sec> for bounded resumable slices)",
            f"NEXT: bash {shlex.quote(str(Path(_SCRIPTS_DIR) / 'validate.sh'))} osmp synth {shlex.quote(str(cdir))}",
        ]
        if ret_rc == 0:
            ok(
                lines,
                f"osmp:变异试跑与断点校准完成 completed={done_n}/{len(sorted_mutants)} remaining={rem_n} est_remaining_sec={int(round(est_rem_sec))}",
                "osmp:试跑校准完成",
            )
            partial_lines.extend(lines)
        return ret_rc, lines, "\n".join(partial_lines) + "\n"

    eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
    min_kill_rate = _resolve_min_mutation_kill_rate(plan, eff_cs)
    killed = sum(1 for idx in range(len(sorted_mutants)) if results_by_idx[idx])
    survived = len(sorted_mutants) - killed
    total_muts = len(validated_mutants)
    kill_rate = (killed / total_muts) if total_muts > 0 else 1.0
    calibration["mutation_kill_rate"] = round(kill_rate, 4)
    escalate_mutants = (
        total_muts > 0
        and survived > 0
        and (killed == 0 or (min_kill_rate is not None and kill_rate + 1e-9 < min_kill_rate))
    )

    for idx, mut in enumerate(sorted_mutants):
        if not results_by_idx[idx]:
            if escalate_mutants:
                counterexamples.append({
                    "id": f"CE-MUT-{len(counterexamples) + 1:03d}",
                    "kind": "SURVIVING_MUTANT",
                    "severity": "blocking",
                    "escalation": "agent_repair",
                    "mutant_id": mut["id"],
                    "file": mut["file"],
                    "line": mut["line"],
                    "summary": f"Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存且变异击杀率未达门限 ({killed}/{total_muts})，需补强验证或消解逻辑缺陷",
                    "repro_input": mut["patch_text"],
                    "patch_diff": mut["patch_text"],
                    "base_output": "expected: verification suite fails on mutant",
                    "cand_output": "actual: verification suite passed (mutant survived)",
                })
            else:
                counterexamples.append({
                    "id": f"CE-MUT-{len(counterexamples) + 1:03d}",
                    "kind": "SURVIVING_MUTANT",
                    "severity": "soft",
                    "escalation": "engineering",
                    "auto_disposition": "engineering_coverage_ledger",
                    "default_waive_reason": "局部快验未锁死的细粒度分支或常量微调，已自动归入工程覆盖附录账本",
                    "mutant_id": mut["id"],
                    "file": mut["file"],
                    "line": mut["line"],
                    "summary": f"Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存（验证套件假绿或存在冗余死分支）",
                    "repro_input": mut["patch_text"],
                    "patch_diff": mut["patch_text"],
                    "base_output": "expected: verification suite fails on mutant",
                    "cand_output": "actual: verification suite passed (mutant survived)",
                })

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
    _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
    record_attempt(cdir, "synth", True, f"counterexamples={len(counterexamples)}")
    ok(
        lines,
        f"osmp:盲对抗合成与三大校准完成 counterexamples={len(counterexamples)} mutants={killed}/{len(validated_mutants)}",
        "osmp:对抗合成完成",
    )
    summary = "\n".join([
        "SYNTH: OK",
        f"CHANGE: {plan['change']}",
        f"CAND_TREE_SHA256: {cand_sha}",
        f"COUNTEREXAMPLES: {len(counterexamples)}",
        f"MUTANTS_KILLED: {killed}/{len(validated_mutants)}",
        *lines,
    ]) + "\n"
    return 0, lines, summary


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
        if rel in allowed_files:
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


def _fold_topology_snapshot(repo: Path, plan: dict, cand_graph: dict, fold_laws: list[dict]) -> Path:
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
        if eff_cs.get("waive_orphan_golden_reason"):
            persisted_cs["waive_orphan_golden_reason"] = eff_cs["waive_orphan_golden_reason"]
        snapshot["core_suite"] = persisted_cs
    topo_file.parent.mkdir(parents=True, exist_ok=True)
    topo_file.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return topo_file


def _prune_entry_seeds(repo: Path, cand_graph: dict) -> None:
    seeds_file = repo / "openspec" / "entry-seeds.json"
    if not seeds_file.is_file():
        return
    try:
        data = json.loads(seeds_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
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
        pruned = [x for x in data if keep_seed(x)]
        seeds_file.write_text(json.dumps(pruned, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif isinstance(data, dict):
        changed_any = False
        for key in ("seeds", "entries", "entry_roots"):
            if isinstance(data.get(key), list):
                data[key] = [x for x in data[key] if keep_seed(x)]
                changed_any = True
        if changed_any:
            seeds_file.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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


def cmd_fold(change_dir, repo_root=None) -> tuple[int, list[str], str]:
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

    all_leaf_ids = set(plan_ir.leaf_graph(plan).keys())
    proven_set = proven_leaves_v3(cdir)
    if not all_leaf_ids.issubset(proven_set):
        missing = sorted(all_leaf_ids - proven_set)
        lines.append(f"FAIL osmp:尚有未证叶工单 {', '.join(missing)}，禁止折叠归档")
        return 1, lines, "\n".join(lines) + "\n"

    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)
    tree_base_proj = _worktree_project_root(dirs["tree_base"], repo)
    extra_env = _probe_extra_env(repo, eph_root)
    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)

    bad = 0
    bad += verify_tree_base_clean(dirs["tree_base"], base_commit, lines)
    bad += _check_resident_test_files(changed, plan, lines, repo=repo)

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

    eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo)
    if eff_cs is not None:
        ci_ok, ci_err = plan_ir.verify_core_suite_ci_wiring(eff_cs, repo)
        if not ci_ok:
            bad += fail(
                lines,
                f"osmp:核心套件未接CI fold 阶段核心套件 CI 守护未接线: {ci_err} (✗R46)",
                "osmp:核心套件未接CI",
            )
        else:
            cs_rc, cs_out, cs_err, _ = _run_core_suite_command(eff_cs["runner_command"], repo, eph_root)
            if cs_rc != 0:
                cs_msg = ((cs_err or "") + " " + (cs_out or "")).strip()[:260]
                bad += fail(
                    lines,
                    f"osmp:核心套件回归未清 fold 阶段常驻核心端到端套件回归失败 (exit={cs_rc}): {cs_msg} (✗R46)",
                    "osmp:核心套件回归未清",
                )

    if bad != 0:
        return 1, lines, "\n".join(lines) + "\n"

    # 定长状态折叠：State = Fold(State, Δ)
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
        f"WAIVED_ITEMS: {', '.join(waived_items) if waived_items else 'none'}",
        f"FOLDED_LAWS: {', '.join(folded_law_items) if folded_law_items else 'none'}",
    ]

    # 物理焚毁：拆卸 worktree、清空即焚沙箱与变更目录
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
    hard_blocks = []
    if not isinstance(ce_data, dict) or ce_data.get("plan_sha256") != plan_sha:
        need_synth = True
    else:
        hard_blocks = list(ce_data.get("hard_blocks") or [])
        if hard_blocks:
            need_synth = True
        else:
            rdata_peek, _ = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
            allowed_files = _allowed_post_synth_files(rdata_peek.get("rulings") or []) if isinstance(rdata_peek, dict) else set()
            drifts = _unexpected_post_synth_drifts(repo, tree_base_proj, base_commit, rel_cdir, ce_data, allowed_files)
            if drifts:
                need_synth = True

    if need_synth:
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
