#!/usr/bin/env python3
"""无历史双树即焚对抗与结构折叠引擎（⚙ ephemeral_engine）。

纯 Python 3 标准库实现，提供 v3 物理三区隔离沙箱、探针校准、双树签字、
沙箱工单交单围栏、三大防伪校准器（切片完备/双树动态差分/Diff AST 变异击杀）、
Stage-B 反例裁决、定长状态折叠与物理焚毁，以及供 osmp 步进机复用的纯函数状态推导。
"""
from __future__ import annotations

import ast
import datetime
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tokenize
from collections import deque
from pathlib import Path

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import plan_ir  # noqa: E402
from verdict import fail, ok  # noqa: E402

MAX_RETRY = 2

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
    """解析仓外即焚沙箱根目录：优先 OSMP_EPHEMERAL_ROOT，否则挂入 <git-common-dir>/osmp-ephemeral/<change>."""
    repo_path = Path(repo).resolve()
    safe_name = _norm_rel(change_name).replace("/", "_") or "default"
    override = os.environ.get("OSMP_EPHEMERAL_ROOT", "").strip()
    if override:
        return Path(override).resolve() / safe_name
    proc = subprocess.run(
        ["git", "-C", str(repo_path), "rev-parse", "--git-common-dir"],
        capture_output=True, text=True,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        common = Path(proc.stdout.strip())
        if not common.is_absolute():
            common = (repo_path / common).resolve()
        else:
            common = common.resolve()
        return common / "osmp-ephemeral" / safe_name
    return repo_path / ".git" / "osmp-ephemeral" / safe_name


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

    sym_rc, sym_out, sym_err = run_harness_script(
        sym_script, ["--repo", str(dirs["tree_base"])], cwd=dirs["tree_base"], eph_root=eph_root,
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
        ["git", "-C", str(repo), "-c", "core.quotePath=false", "diff", "--name-only", base_commit],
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


def _check_resident_test_files(changed_files: list[str], plan: dict, lines: list[str]) -> int:
    if plan.get("allow_test_touches", False):
        return 0
    bad = 0
    for rel in changed_files:
        if _is_test_file(rel):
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
    bad += _check_resident_test_files(changed, plan, lines)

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

    for rel in changed:
        cur_hash = _file_hash_or_absent(repo / rel)
        if prev_hashes.get(rel) == cur_hash:
            continue
        if not _matches_whitelist(rel, wo["touches"]):
            bad += fail(
                lines,
                f"osmp:沙箱写面越界 文件 {rel} 不属于工单 {order_id} 白名单 {wo['touches']} (✗R17)",
                "osmp:沙箱写面越界",
            )

    verify_scripts = _resolve_wo_verify_scripts(dirs["harness"], order_id, wo["leaves"])
    if not verify_scripts:
        bad += fail(
            lines,
            f"osmp:探针脚本失格 缺失工单局部验证脚本 harness/wo_{order_id}_verify (✗R46)",
            "osmp:探针脚本失格",
        )
    else:
        for vscript in verify_scripts:
            rc, out, err = run_harness_script(vscript, ["--repo", str(repo)], cwd=repo, eph_root=eph_root)
            combined = (out or "") + (err or "")
            if rc != 0 or not combined.strip():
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
        ["git", "-C", str(tree), "-c", "core.quotePath=false", "diff", "--unified=0", base_commit],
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
                new_start = int(m.group(3))
                new_count = int(m.group(4)) if m.group(4) is not None else 1
                if new_count > 0:
                    cur_hunk = {
                        "file": cur_file,
                        "cand_start": new_start,
                        "cand_end": new_start + new_count - 1,
                        "added_lines": [],
                        "substantive": False,
                    }
                continue
            if cur_hunk is not None and raw.startswith("+") and not raw.startswith("+++"):
                cur_hunk["added_lines"].append(raw[1:])
        flush_hunk()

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


def _normalized_code_sha256(raw_bytes: bytes, rel_file: str) -> str:
    """剥离注释并归一化空白后的源码语义哈希，用于识破空变异与注释假变异。"""
    ext = Path(rel_file).suffix.lower()
    text = raw_bytes.decode("utf-8", errors="replace")
    if ext == ".py":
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


def _sync_cand_to_scratch(repo: Path, scratch: Path, base_commit: str, rel_cdir: str) -> tuple[bool, str, dict[str, bytes | None]]:
    ok_wt, err_wt = _ensure_worktree_at(repo, scratch, base_commit, reuse_if_clean=False)
    if not ok_wt:
        return False, err_wt, {}
    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)
    snapshot: dict[str, bytes | None] = {}
    for rel in changed:
        src = repo / rel
        dst = scratch / rel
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
            snapshot[rel] = None
    return True, "", snapshot


def _restore_scratch_files(scratch: Path, rel_files: list[str], snapshot: dict[str, bytes | None], base_tree: Path) -> None:
    for rel in rel_files:
        dst = scratch / rel
        if rel in snapshot:
            raw = snapshot[rel]
            if raw is None:
                if dst.exists():
                    dst.unlink()
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(raw)
        else:
            src_base = base_tree / rel
            if src_base.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src_base.read_bytes())
            elif dst.exists():
                dst.unlink()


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


def _run_blind_pbt(
    pbt_script: Path,
    tree_base: Path,
    cand_tree: Path,
    eph_root: Path,
    harness_dir: Path,
    timeout: int = 120,
) -> tuple[dict | None, int, str]:
    pbt_out = harness_dir / "pbt_findings.json"
    if pbt_out.is_file():
        pbt_out.unlink()
    rc, out, err = run_harness_script(
        pbt_script,
        ["--base", str(tree_base), "--cand", str(cand_tree)],
        cwd=eph_root,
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
) -> tuple[bool, str]:
    rc, out, err = run_harness_script(sym_script, ["--repo", str(scratch)], cwd=scratch, eph_root=eph_root, timeout=timeout)
    if rc != 0 or not ((out or "") + (err or "")).strip():
        return False, f"symptom_witness failed (exit={rc})"
    for vscript in verify_scripts:
        vrc, vout, verr = run_harness_script(vscript, ["--repo", str(scratch)], cwd=scratch, eph_root=eph_root, timeout=timeout)
        if vrc != 0 or not ((vout or "") + (verr or "")).strip():
            return False, f"{vscript.name} failed (exit={vrc})"
    pbt_data, pbt_rc, pbt_err = _run_blind_pbt(pbt_script, tree_base, scratch, eph_root, harness_dir, timeout=timeout)
    if pbt_data is None:
        return False, f"blind_pbt error: {pbt_err}"
    if len(pbt_data["findings"]) > baseline_pbt_count:
        return False, f"blind_pbt findings increased ({len(pbt_data['findings'])} > {baseline_pbt_count})"
    if pbt_rc != 0 and len(pbt_data["findings"]) == 0:
        return False, f"blind_pbt exited non-zero ({pbt_rc})"
    return True, "all verification checks passed"


def cmd_synth(change_dir, repo_root=None) -> tuple[int, list[str], str]:
    """执行盲对抗合成与三大语言无关校准器，产出 .osmp/counterexamples.json。"""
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
    proven_orders = proven_orders_v3(cdir)
    proven_set = proven_leaves_v3(cdir)
    if not all_leaf_ids.issubset(proven_set):
        missing = sorted(all_leaf_ids - proven_set)
        lines.append(f"FAIL osmp:尚有未证叶工单 {', '.join(missing)}，禁止进入对抗合成")
        return 1, lines, "\n".join(lines) + "\n"

    eph_root = ephemeral_root_of(repo, plan["change"])
    dirs = ensure_ephemeral_dirs(eph_root)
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
    bad += _check_resident_test_files(changed, plan, lines)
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
        leaked = [tok for tok in forbidden_tokens if tok in pbt_text]
        if leaked:
            hard_blocks.append({
                "id": "HB-BLIND-LEAK-001",
                "code": "CALIBRATION_FAIL:BLIND_ENVELOPE_LEAK",
                "file": str(pbt_script.name),
                "message": f"blind_pbt 源码泄露禁止路径或控制目录引用: {', '.join(leaked)}",
            })
            _write_counterexamples(cdir, plan["change"], base_commit, plan_sha, cand_sha, cand_file_hashes, hard_blocks, counterexamples, calibration)
            if fail(
                lines,
                f"osmp:盲对抗视野泄露 harness/blind_pbt 源码包含禁止硬编码路径或 .osmp 引用 ({', '.join(leaked)}) (✗R47)",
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
    for label, target_tree in (("base", dirs["tree_base"]), ("cand", repo)):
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

    blasted_files_seen: set[str] = set()
    for sid in sorted(visited_chain.keys(), key=lambda x: (len(visited_chain[x]), x)):
        sym = sym_by_id.get(sid)
        if sym is None or _is_test_file(sym["file"]) or sym["file"].startswith("openspec/"):
            continue
        if _matches_whitelist(sym["file"], declared_surface):
            continue
        if sym["file"] in blasted_files_seen:
            continue
        blasted_files_seen.add(sym["file"])
        chain = visited_chain[sid]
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
        counterexamples.append({
            "id": f"CE-BLAST-{len(counterexamples) + 1:03d}",
            "kind": "UNDECLARED_BLAST",
            "severity": "soft",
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
        rc_b, out_b, err_b = run_harness_script(sym_script, ["--repo", str(dirs["tree_base"])], cwd=dirs["tree_base"], eph_root=eph_root)
        rc_c, out_c, err_c = run_harness_script(sym_script, ["--repo", str(repo)], cwd=repo, eph_root=eph_root)
        comb_b = ((out_b or "") + (err_b or "")).strip()
        comb_c = ((out_c or "") + (err_c or "")).strip()
        if rc_b == 0 or not comb_b or rc_c != 0 or not comb_c:
            hard_blocks.append({
                "id": f"HB-SYMPTOM-{len(hard_blocks) + 1:03d}",
                "code": "CALIBRATION_FAIL:SYMPTOM_WITNESS",
                "file": sym_script.name,
                "message": f"双树症状未闭合: base_exit={rc_b}(out={len(comb_b)}), cand_exit={rc_c}(out={len(comb_c)})",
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
    for label, target_tree in (("base", dirs["tree_base"]), ("cand", repo)):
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
            counterexamples.append({
                "id": f"CE-INV-{len(counterexamples) + 1:03d}",
                "kind": "INVARIANT_DRIFT",
                "severity": "soft",
                "invariant_id": inv_id,
                "file": _normalize_repo_rel(src_item.get("file", ""), repo),
                "line": int(src_item.get("line", 1) or 1),
                "summary": f"动态不变量 {inv_id} 在候选树破除或发生未声明漂移",
                "repro_input": sample_in if isinstance(sample_in, str) else json.dumps(sample_in, ensure_ascii=False),
                "sample_input": sample_in,
                "base_output": base_out,
                "cand_output": cand_out,
            })

    pbt_data, _, pbt_err = _run_blind_pbt(pbt_script, dirs["tree_base"], repo, eph_root, dirs["harness"])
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
        counterexamples.append({
            "id": f"CE-PBT-{len(counterexamples) + 1:03d}",
            "kind": "STATE_FAULT_SEQ",
            "severity": "soft",
            "file": _normalize_repo_rel(fnd.get("file", ""), repo),
            "line": int(fnd.get("line", 1) or 1),
            "summary": str(fnd.get("summary") or fnd.get("message") or "盲对抗 PBT/状态机差分发现反例"),
            "repro_input": repro if isinstance(repro, str) else json.dumps(repro, ensure_ascii=False),
            "base_output": fnd.get("base_output", ""),
            "cand_output": fnd.get("cand_output", ""),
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

    verify_scripts = _collect_proven_verify_scripts(dirs["harness"], proven_orders)

    # Step 3a: 未变异 tree-scratch 全套验证先验全绿
    if sym_script is not None:
        base_suite_ok, base_suite_reason = _run_mutation_suite_on_scratch(
            dirs["tree_scratch"], dirs["tree_base"], eph_root, dirs["harness"],
            sym_script, verify_scripts, pbt_script, baseline_pbt_count, timeout=60,
        )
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
        ["--base", str(dirs["tree_base"]), "--cand", str(dirs["tree_scratch"]), "--out", str(dirs["mutants"])],
        cwd=dirs["tree_scratch"],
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

            apply_flags = ["git", "-C", str(dirs["tree_scratch"]), "apply"]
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

            target_fp = dirs["tree_scratch"] / mfile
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
                _restore_scratch_files(dirs["tree_scratch"], [mfile], cand_snapshot, dirs["tree_base"])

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

    # Step 3d: 逐一应用变异体并在 tree-scratch 上执行击杀实测
    calibration["mutants_total"] = len(validated_mutants)
    killed = 0
    survived = 0
    for mut in sorted(validated_mutants, key=lambda x: (x["id"], x["file"], x["line"])):
        apply_cmd = [
            "git", "-C", str(dirs["tree_scratch"]), "apply",
            *(["--unidiff-zero"] if mut["use_unidiff_zero"] else []),
            str(mut["patch_path"]),
        ]
        try:
            proc = subprocess.run(apply_cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                killed += 1
                continue
            suite_passed = False
            if sym_script is not None:
                suite_passed, _ = _run_mutation_suite_on_scratch(
                    dirs["tree_scratch"], dirs["tree_base"], eph_root, dirs["harness"],
                    sym_script, verify_scripts, pbt_script, baseline_pbt_count, timeout=30,
                )
            if suite_passed:
                survived += 1
                counterexamples.append({
                    "id": f"CE-MUT-{len(counterexamples) + 1:03d}",
                    "kind": "SURVIVING_MUTANT",
                    "severity": "soft",
                    "mutant_id": mut["id"],
                    "file": mut["file"],
                    "line": mut["line"],
                    "summary": f"Diff 变异体 {mut['id']} ({mut['file']}:{mut['line']}) 幸存（验证套件假绿或存在冗余死分支）",
                    "repro_input": mut["patch_text"],
                    "patch_diff": mut["patch_text"],
                    "base_output": "expected: verification suite fails on mutant",
                    "cand_output": "actual: verification suite passed (mutant survived)",
                })
            else:
                killed += 1
        finally:
            _restore_scratch_files(dirs["tree_scratch"], [mut["file"]], cand_snapshot, dirs["tree_base"])

    calibration["mutants_killed"] = killed
    calibration["mutants_survived"] = survived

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

    missing_ids = sorted(set(ce_by_id.keys()) - seen_ids)
    for mcid in missing_ids:
        bad += fail(lines, f"osmp:反例裁决非法 缺失对反例 {mcid} 的裁决 (✗R48)", "osmp:反例裁决非法")

    if bad != 0:
        return 1, lines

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
    found_sym, snippet = _extract_symbol_snippet(text, symbol)
    if not found_sym:
        return False, f"目标文件 {rel_file} 中未找到符号 {symbol}"

    guard_re = _ENTRY_ASSERTION_RE if law_kind == "entry_assertion" else _TYPE_VISIBILITY_RE
    if not guard_re.search(snippet):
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
    rdata, rerr = _load_valid_rulings_for_ce(cdir_p, plan_sha, ce_file)
    if rdata is None:
        if ce_data.get("counterexamples"):
            return False, [rerr]
        return True, []

    fold_laws = [r for r in (rdata.get("rulings") or []) if r.get("decision") == "fold_as_law"]
    if not fold_laws:
        return True, []

    eph_root = ephemeral_root_of(repo_p, plan["change"])
    tree_base = eph_root / "tree-base"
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
            ok_law, reason = _check_code_law_in_file(repo_p, tree_base, lk, lt, cand_file_hashes)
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
    extra_env = _probe_extra_env(repo, eph_root)
    changed = _candidate_changed_files(repo, base_commit, rel_cdir=rel_cdir)

    bad = 0
    bad += verify_tree_base_clean(dirs["tree_base"], base_commit, lines)
    bad += _check_resident_test_files(changed, plan, lines)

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
    ce_ids = {str(c["id"]) for c in ce_list if isinstance(c, dict) and c.get("id")}
    rulings: list[dict] = []
    if ce_ids:
        rdata, rerr = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
        if rdata is None:
            bad += fail(lines, f"osmp:存在未闭合反例 {rerr} (✗R48)", "osmp:存在未闭合反例")
        else:
            rulings = list(rdata.get("rulings") or [])
            by_cid = {str(r.get("counterexample_id")): r for r in rulings}
            for cid in sorted(ce_ids):
                r = by_cid.get(cid)
                if r is None:
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {cid} 缺少有效裁决 (✗R48)", "osmp:存在未闭合反例")
                elif r.get("decision") == "reject":
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {cid} 裁决为 reject，禁止折叠归档 (✗R48)", "osmp:存在未闭合反例")
                elif r.get("decision") not in ("waive", "fold_as_law"):
                    bad += fail(lines, f"osmp:存在未闭合反例 反例 {cid} 裁决非法 ({r.get('decision')}) (✗R48)", "osmp:存在未闭合反例")
    else:
        rdata, _ = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
        if isinstance(rdata, dict):
            rulings = list(rdata.get("rulings") or [])

    allowed_post_files = _allowed_post_synth_files(rulings)
    drifts = _unexpected_post_synth_drifts(repo, dirs["tree_base"], base_commit, rel_cdir, ce_data, allowed_post_files)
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
        rc_b, out_b, err_b = run_harness_script(sym_script, ["--repo", str(dirs["tree_base"])], cwd=dirs["tree_base"], eph_root=eph_root)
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
            ok_law, reason = _check_code_law_in_file(repo, dirs["tree_base"], lk, lt, cand_file_hashes)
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
            for label, target_tree in (("base", dirs["tree_base"]), ("cand", repo)):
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
            pbt_re, pbt_rc, pbt_err = _run_blind_pbt(pbt_script, dirs["tree_base"], repo, eph_root, dirs["harness"])
            prev_pbt_cnt = sum(1 for c in ce_list if isinstance(c, dict) and c.get("kind") == "STATE_FAULT_SEQ")
            if pbt_re is None or len(pbt_re["findings"]) > prev_pbt_cnt or (pbt_rc != 0 and len(pbt_re["findings"]) == 0):
                pbt_detail = pbt_err or f"findings={len(pbt_re['findings']) if pbt_re else -1}"
                bad += fail(lines, f"osmp:铁律未内化落盘 铁律落盘后 blind_pbt 复验未通过: {pbt_detail} (✗R48)", "osmp:铁律未内化落盘")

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
    if eph_parent.name == "osmp-ephemeral" and eph_parent.is_dir():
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
    lines: list[str] = []

    base_meta = {
        "change": change_name,
        "change_dir": str(cdir),
        "rel_change_dir": rel_cdir,
        "repo_root": str(repo),
        "head_commit": head_commit,
        "ephemeral_root": str(eph_root),
        "harness_dir": str(dirs["harness"]),
        "tree_base": str(dirs["tree_base"]),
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
            drifts = _unexpected_post_synth_drifts(repo, dirs["tree_base"], base_commit, rel_cdir, ce_data, allowed_files)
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

    # 优先级 5：S4_COUNTEREXAMPLE_RULING（存在柔性反例且尚未完成有效非 reject 裁决）
    ce_list = ce_data.get("counterexamples") or []
    ce_sha = _sha256_file(ce_file)
    rdata, rerr = _load_valid_rulings_for_ce(cdir, plan_sha, ce_file)
    rulings_valid = False
    if not ce_list:
        rulings_valid = True
    elif isinstance(rdata, dict):
        by_cid = {str(r.get("counterexample_id")): r for r in (rdata.get("rulings") or [])}
        ce_ids = {str(c["id"]) for c in ce_list if isinstance(c, dict) and c.get("id")}
        rulings_valid = all(
            cid in by_cid and by_cid[cid].get("decision") in ("waive", "fold_as_law")
            for cid in ce_ids
        )

    if not rulings_valid:
        return 0, lines, {
            **base_meta,
            "change": plan["change"],
            "base_commit": base_commit,
            "semantic_sha256": plan_sha,
            "cand_tree_sha256": cur_cand_sha,
            "counterexamples_sha256": ce_sha,
            "state": "S4_COUNTEREXAMPLE_RULING",
            "next_task_type": "HUMAN_RULING_CHECKPOINT",
            "executor_role": "HUMAN_VIA_OMEGA",
            "recommended_subagent": None,
            "counterexamples_count": len(ce_list),
            "counterexamples": ce_list,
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
    }
