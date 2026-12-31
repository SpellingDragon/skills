#!/usr/bin/env python3
"""持久化项目模型的可恢复原子发布与目标实现核对。

依赖边界：仅导入 Python 标准库、model_delta 与 model_projection。
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import time
from typing import Any, Callable, Iterator
import uuid

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import model_delta  # noqa: E402
import model_projection  # noqa: E402

from model_delta import (  # noqa: E402
    MODEL_DIR_REL,
    SPECS_DIR_REL,
    TOPOLOGY_REL,
    DeltaConflictError,
    DeltaError,
    ModelValidationError,
    PathEscapeError,
    StaleBaseRevisionError,
    apply_delta,
    compute_model_quality,
    compute_model_revision,
    delta_from_plan,
    detect_drift,
    diff_models,
    empty_model,
    ensure_within_root,
    import_from_plan,
    load_model,
    normalize_rel_path,
    record_evidence_execution,
    save_model,
    validate_model,
)
from model_projection import (  # noqa: E402
    project_views,
    verify_projectable,
)

ENTRY_SEEDS_REL = "openspec/entry-seeds.json"
PUBLISH_JOURNAL_REL = "openspec/.model-publish-journal.json"
PUBLISH_LOCK_REL = "openspec/.model-publish.lock"
PUBLISH_LEDGER_REL = "openspec/.model-publish-ledger.json"
PUBLISH_LEDGER_MAX_ENTRIES = 32

PUBLISH_STAGES = (
    "LOCKED",
    "STAGED",
    "VALIDATED",
    "RENDER_VERIFIED",
    "BACKUP_READY",
    "SWAPPING",
    "READBACK_VERIFIED",
    "COMMITTED",
    "ROLLED_BACK",
    "ABORTED",
)

_TERMINAL_STATES = frozenset({"COMMITTED", "ROLLED_BACK", "ABORTED"})
_FAULT_STAGES = frozenset({"stage", "validate", "render", "backup", "swap_midway", "readback"})
_TRANSIENT_KEYS = frozenset({
    "collaboration",
    "draft_alternatives",
    "research",
    "temporary_notes",
    "pending_feedback",
})
_VOLATILE_HASH_KEYS = frozenset({
    "updated_at",
    "recorded_at",
    "verified_at",
    "executed_at",
    "duration_sec",
})
_EPHEMERAL_PATH_MARKERS = (
    "/osmp-ephemeral-",
    "harness/wo_",
    "harness/symptom_witness",
    "harness/blind_pbt",
    "harness/probe_",
    "openspec/changes/",
    "openspec/.generated/",
)
_COMMAND_EVIDENCE_TYPES = frozenset({"command", "test"})
_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_REMOVED_STATUSES = frozenset({"removed", "deleted"})

# 受管四类长期产物：(逻辑名, 类型, 相对 root 路径, 暂存/备份内文件名)
_MANAGED_ARTIFACTS: tuple[tuple[str, str, str, str], ...] = (
    ("model", "dir", MODEL_DIR_REL, "model"),
    ("specs", "dir", SPECS_DIR_REL, "specs"),
    ("topology", "file", TOPOLOGY_REL, "topology.json"),
    ("entry_seeds", "file", ENTRY_SEEDS_REL, "entry-seeds.json"),
)


class PublishError(RuntimeError):
    """模型发布事务通用异常。"""

    def __init__(
        self,
        message: str,
        *,
        stage: str = "",
        journal_path: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.journal_path = journal_path
        self.details: dict[str, Any] = copy.deepcopy(details) if isinstance(details, dict) else {}


class PublishConflictError(PublishError):
    """基线并发冲突、锁超时或存在未恢复中断发布。"""


class PublishValidationError(PublishError):
    """候选模型、规格、拓扑或入口种子校验失败。"""


class PublishRenderError(PublishError):
    """投影可重建性或外部渲染校验失败。"""


class PublishInterruptedError(PublishError):
    """切换阶段中途中断，需恢复或已自动回滚。"""


class PublishReadbackError(PublishError):
    """切换后回读校验失败并已自动回滚原基线。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _read_json_safe(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def _strip_transient_knowledge(value: Any) -> Any:
    """剥离一次性变更草稿与临时协作过程键，仅保留当前有效项目知识。"""
    if isinstance(value, dict):
        return {
            k: _strip_transient_knowledge(v)
            for k, v in value.items()
            if k not in _TRANSIENT_KEYS
        }
    if isinstance(value, list):
        return [_strip_transient_knowledge(item) for item in value]
    return copy.deepcopy(value)


def _strip_for_idempotency_hash(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_for_idempotency_hash(v)
            for k, v in value.items()
            if k not in _VOLATILE_HASH_KEYS and k not in _TRANSIENT_KEYS
        }
    if isinstance(value, list):
        return [_strip_for_idempotency_hash(item) for item in value]
    return value


def _hash_dir_contents(directory: Path) -> dict[str, str]:
    if not directory.is_dir():
        return {}
    digests: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = sorted(dirnames)
        cur = Path(dirpath)
        for fname in sorted(filenames):
            fpath = cur / fname
            if fpath.is_file() and not fpath.is_symlink():
                rel = fpath.relative_to(directory).as_posix()
                digests[rel] = _sha256_file(fpath)
    return digests


def _artifact_snapshot_digest(path: Path, kind: str) -> str | None:
    if not path.exists() and not path.is_symlink():
        return None
    if kind == "file":
        if not path.is_file():
            return None
        return f"file:{_sha256_file(path)}"
    if not path.is_dir():
        return None
    return f"dir:{_sha256_bytes(_canonical_json(_hash_dir_contents(path)).encode('utf-8'))}"


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _cleanup_old_temp_siblings(openspec_dir: Path, publish_id: str) -> None:
    if not openspec_dir.is_dir() or not publish_id:
        return
    prefixes = (
        f".model-old-{publish_id}-",
        f".model-restore-{publish_id}-",
    )
    for child in list(openspec_dir.iterdir()):
        if any(child.name.startswith(p) for p in prefixes):
            try:
                _remove_path(child)
            except OSError:
                pass


def _verify_dir_within_root(directory: Path, root_bound: Path) -> None:
    if not directory.is_dir():
        return
    ensure_within_root(directory, root_bound)
    for dirpath, dirnames, filenames in os.walk(directory, followlinks=False):
        cur = Path(dirpath)
        for name in dirnames + filenames:
            entry = cur / name
            if entry.is_symlink():
                ensure_within_root(entry, root_bound)


def _cleanup_publish_temps(
    root_path: Path,
    *,
    stage_dir: Path | None = None,
    backup_dir: Path | None = None,
    publish_id: str = "",
) -> None:
    openspec_dir = root_path / "openspec"
    openspec_real = openspec_dir.resolve(strict=False)
    for target in (stage_dir, backup_dir):
        if target is None:
            continue
        try:
            resolved = ensure_within_root(target, openspec_dir)
        except PathEscapeError:
            continue
        if (
            resolved == openspec_real
            or resolved.parent != openspec_real
            or not resolved.name.startswith((".model-stage-", ".model-backup-"))
        ):
            continue
        if resolved.exists() or resolved.is_symlink():
            try:
                _remove_path(resolved)
            except OSError:
                pass
    _cleanup_old_temp_siblings(openspec_dir, publish_id)


def _copy_artifact(src: Path, dst: Path, kind: str, *, root_bound: Path | None = None) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        _remove_path(dst)
    if kind == "dir":
        if root_bound is not None:
            _verify_dir_within_root(src, root_bound)
        shutil.copytree(src, dst)
    else:
        if root_bound is not None:
            ensure_within_root(src, root_bound)
        shutil.copy2(src, dst)


def _replace_live_artifact(
    root_path: Path,
    src: Path,
    rel_target: str,
    kind: str,
    *,
    publish_id: str,
    name: str,
) -> None:
    live = ensure_within_root(rel_target, root_path)
    live.parent.mkdir(parents=True, exist_ok=True)
    if kind == "file":
        os.replace(src, live)
        return

    old_sibling = ensure_within_root(
        f"openspec/.model-old-{publish_id}-{name}-{uuid.uuid4().hex[:6]}",
        root_path,
    )
    moved_old = False
    if live.exists() or live.is_symlink():
        os.replace(live, old_sibling)
        moved_old = True
    try:
        os.replace(src, live)
    except Exception:
        if moved_old and (old_sibling.exists() or old_sibling.is_symlink()):
            os.replace(old_sibling, live)
        raise
    if moved_old and (old_sibling.exists() or old_sibling.is_symlink()):
        _remove_path(old_sibling)


def _restore_from_backup(
    root_path: Path,
    backup_dir: Path,
    previous_presence: dict[str, bool],
    *,
    publish_id: str,
    journal_path: Path,
) -> None:
    managed_names = {name for name, _kind, _rel, _item in _MANAGED_ARTIFACTS}
    if not isinstance(previous_presence, dict) or not managed_names.issubset(previous_presence.keys()) or not all(
        isinstance(previous_presence[name], bool) for name in managed_names
    ):
        raise PublishError(
            "previous_presence missing or incomplete; refusing to delete live artifacts during rollback",
            stage="ROLLED_BACK",
            journal_path=str(journal_path),
            details={"previous_presence": previous_presence if isinstance(previous_presence, dict) else None},
        )
    if not backup_dir.is_dir():
        missing_expected = [name for name, existed in previous_presence.items() if existed]
        if missing_expected:
            raise PublishError(
                f"backup directory missing while restoring artifacts: {missing_expected}",
                stage="ROLLED_BACK",
                journal_path=str(journal_path),
                details={"missing_artifacts": missing_expected, "backup_dir": str(backup_dir)},
            )
    openspec_dir = root_path / "openspec"
    openspec_dir.mkdir(parents=True, exist_ok=True)

    for name, kind, rel_target, item_name in _MANAGED_ARTIFACTS:
        existed = bool(previous_presence.get(name, False))
        live = ensure_within_root(rel_target, root_path)
        if not existed:
            if live.exists() or live.is_symlink():
                _remove_path(live)
            continue

        backup_item = ensure_within_root(backup_dir / item_name, backup_dir)
        if not backup_item.exists():
            raise PublishError(
                f"backup artifact missing during rollback: {name}",
                stage="ROLLED_BACK",
                journal_path=str(journal_path),
                details={"artifact": name, "backup_item": str(backup_item)},
            )
        restore_tmp = ensure_within_root(
            f"openspec/.model-restore-{publish_id}-{item_name}",
            root_path,
        )
        _copy_artifact(backup_item, restore_tmp, kind, root_bound=root_path)
        try:
            _replace_live_artifact(
                root_path,
                restore_tmp,
                rel_target,
                kind,
                publish_id=publish_id,
                name=f"rb-{name}",
            )
        except Exception:
            if restore_tmp.exists() or restore_tmp.is_symlink():
                _remove_path(restore_tmp)
            raise


@contextmanager
def _acquire_publish_lock(
    root_path: Path,
    *,
    timeout_sec: float,
    journal_path: Path,
) -> Iterator[None]:
    lock_path = ensure_within_root(PUBLISH_LOCK_REL, root_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    acquired = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                if time.monotonic() >= deadline:
                    raise PublishConflictError(
                        f"timed out acquiring publish lock after {timeout_sec}s: {lock_path}",
                        stage="LOCKED",
                        journal_path=str(journal_path),
                        details={"lock_path": str(lock_path), "timeout_sec": timeout_sec},
                    ) from exc
                time.sleep(0.02)
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _read_ledger(root_path: Path, *, strict: bool = False) -> list[dict[str, Any]]:
    ledger_path = ensure_within_root(PUBLISH_LEDGER_REL, root_path)
    if not ledger_path.is_file():
        return []
    data, err = _read_json_safe(ledger_path)
    if err is not None or not isinstance(data, dict):
        if strict:
            raise PublishConflictError(
                f"corrupt publish ledger cannot be read safely: {err or 'not a JSON object'}",
                stage="LOCKED",
                details={"ledger_path": str(ledger_path)},
            )
        return []
    entries = data.get("entries")
    if not isinstance(entries, list):
        if strict:
            raise PublishConflictError(
                "corrupt publish ledger: entries must be a list",
                stage="LOCKED",
                details={"ledger_path": str(ledger_path)},
            )
        return []
    return [e for e in entries if isinstance(e, dict) and e.get("idempotency_key")]


def _find_ledger_entry(entries: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    if not key:
        return None
    for entry in reversed(entries):
        if str(entry.get("idempotency_key") or "") == key:
            return entry
    return None


def _record_ledger_entry(root_path: Path, entry: dict[str, Any]) -> None:
    ledger_path = ensure_within_root(PUBLISH_LEDGER_REL, root_path)
    key = str(entry.get("idempotency_key") or "")
    entries = [e for e in _read_ledger(root_path) if str(e.get("idempotency_key") or "") != key]
    entries.append(entry)
    if len(entries) > PUBLISH_LEDGER_MAX_ENTRIES:
        entries = entries[-PUBLISH_LEDGER_MAX_ENTRIES:]
    payload = {
        "schema_version": 1,
        "max_entries": PUBLISH_LEDGER_MAX_ENTRIES,
        "entries": entries,
    }
    _atomic_write_text(ledger_path, _json_dumps(payload))


def _write_journal(
    journal_path: Path,
    journal: dict[str, Any],
    state: str,
    *,
    note: str = "",
    error: str = "",
    extra: dict[str, Any] | None = None,
) -> None:
    journal["state"] = state
    journal["updated_at"] = _utc_now()
    history = journal.setdefault("stage_history", [])
    entry: dict[str, Any] = {"state": state, "at": journal["updated_at"]}
    if note:
        entry["note"] = note
    if error:
        entry["error"] = error
        journal["last_error"] = error
    history.append(entry)
    if extra:
        journal.update(extra)
    _atomic_write_text(journal_path, _json_dumps(journal))


def _resolve_internal_path(root_path: Path, raw: str | None) -> Path | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        return ensure_within_root(raw, root_path)
    except PathEscapeError:
        return None


def _normalize_spec_cap_name(raw_key: str, journal_path: Path) -> str:
    key = str(raw_key or "").strip().replace("\\", "/")
    if key.startswith("spec:"):
        key = key[len("spec:"):]
    if key.startswith(f"{SPECS_DIR_REL}/"):
        key = key[len(f"{SPECS_DIR_REL}/"):]
    if key.endswith("/spec.md"):
        key = key[: -len("/spec.md")]
    if not key or "/" in key or key in (".", "..") or not _SAFE_SEGMENT_RE.match(key):
        raise PublishValidationError(
            f"invalid spec capability name in specs_updates: {raw_key!r}",
            stage="STAGED",
            journal_path=str(journal_path),
            details={"key": raw_key},
        )
    return key


def _collect_change_specs(change_specs_dir: Path | str, journal_path: Path) -> dict[str, str]:
    base = Path(change_specs_dir).resolve(strict=False)
    if not base.is_dir():
        raise PublishValidationError(
            f"change_specs_dir does not exist or is not a directory: {change_specs_dir}",
            stage="STAGED",
            journal_path=str(journal_path),
            details={"change_specs_dir": str(change_specs_dir)},
        )
    collected: dict[str, str] = {}
    for child in sorted(base.iterdir(), key=lambda p: p.name):
        if not child.is_dir():
            continue
        spec_file = child / "spec.md"
        if not spec_file.is_file() and not spec_file.is_symlink():
            continue
        cap = child.name
        if not _SAFE_SEGMENT_RE.match(cap):
            raise PublishValidationError(
                f"invalid spec capability directory name: {cap!r}",
                stage="STAGED",
                journal_path=str(journal_path),
                details={"capability": cap},
            )
        try:
            resolved = ensure_within_root(spec_file, base)
        except PathEscapeError as exc:
            raise PublishValidationError(
                f"spec file escapes change_specs_dir: {spec_file}",
                stage="STAGED",
                journal_path=str(journal_path),
                details={"path": str(spec_file)},
            ) from exc
        if not resolved.is_file():
            raise PublishValidationError(
                f"spec file is missing or not a regular file: {spec_file}",
                stage="STAGED",
                journal_path=str(journal_path),
                details={"path": str(spec_file)},
            )
        collected[cap] = resolved.read_text(encoding="utf-8")
    return collected


def _compute_request_digest(
    *,
    change: str,
    expected_base_revision: str,
    target_model: dict[str, Any] | None,
    delta: dict[str, Any] | None,
    specs_merged_updates: dict[str, str],
    topology_snapshot: dict[str, Any] | None,
    entry_seeds: dict[str, Any] | list[Any] | None,
    execution_receipts: list[dict[str, Any]] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "change": change,
        "expected_base_revision": expected_base_revision,
        "target_model": _strip_for_idempotency_hash(target_model) if target_model is not None else None,
        "delta": _strip_for_idempotency_hash(delta) if delta is not None else None,
        "specs_updates": {
            k: _sha256_bytes(v.encode("utf-8"))
            for k, v in sorted(specs_merged_updates.items())
        },
        "topology_snapshot": _strip_for_idempotency_hash(topology_snapshot) if topology_snapshot is not None else None,
        "entry_seeds": entry_seeds,
    }
    if execution_receipts:
        payload["execution_receipts"] = _strip_for_idempotency_hash(execution_receipts)
    return _sha256_bytes(_canonical_json(payload).encode("utf-8"))


def _compute_default_idempotency_key(
    *,
    change: str,
    base_revision: str,
    target_model: dict[str, Any] | None,
    delta: dict[str, Any] | None,
    specs_merged_updates: dict[str, str],
    topology_snapshot: dict[str, Any] | None,
    entry_seeds: dict[str, Any] | list[Any] | None,
    execution_receipts: list[dict[str, Any]] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "change": change,
        "base_revision": base_revision,
        "target_model": _strip_for_idempotency_hash(target_model) if target_model is not None else None,
        "delta": _strip_for_idempotency_hash(delta) if delta is not None else None,
        "specs_updates": {
            k: _sha256_bytes(v.encode("utf-8"))
            for k, v in sorted(specs_merged_updates.items())
        },
        "topology_snapshot": _strip_for_idempotency_hash(topology_snapshot) if topology_snapshot is not None else None,
        "entry_seeds": entry_seeds,
    }
    if execution_receipts:
        payload["execution_receipts"] = _strip_for_idempotency_hash(execution_receipts)
    digest = _sha256_bytes(_canonical_json(payload).encode("utf-8"))
    return f"pub:{digest[:24]}"


def _already_published_receipt(entry: dict[str, Any], actual_base_revision: str) -> dict[str, Any]:
    return {
        "status": "already_published",
        "idempotent_noop": True,
        "publish_id": str(entry.get("publish_id") or ""),
        "change": str(entry.get("change") or ""),
        "idempotency_key": str(entry.get("idempotency_key") or ""),
        "revision": str(entry.get("target_revision") or actual_base_revision),
        "target_revision": str(entry.get("target_revision") or actual_base_revision),
        "previous_revision": str(entry.get("previous_revision") or ""),
        "base_revision": actual_base_revision,
        "readback_verified": True,
        "artifacts_updated": [],
        "stage_history": [],
    }


def _resolve_fail_stage(fail_at_stage: str | None) -> str | None:
    raw = fail_at_stage if fail_at_stage is not None else os.environ.get("OSMP_PUBLISH_FAIL_STAGE")
    if raw is None or not str(raw).strip():
        return None
    stage = str(raw).strip().lower()
    if stage not in _FAULT_STAGES:
        raise ValueError(f"unsupported fail_at_stage {raw!r}; expected one of {sorted(_FAULT_STAGES)}")
    return stage


def _validate_staged_auxiliary_artifacts(
    stage_dir: Path,
    staged_model: dict[str, Any],
    *,
    journal_path: Path,
) -> None:
    for spec in staged_model.get("specs") or []:
        if not isinstance(spec, dict):
            continue
        spec_rel = str(spec.get("path") or "").strip()
        if not spec_rel:
            continue
        try:
            spec_resolved = ensure_within_root(spec_rel, stage_dir)
        except PathEscapeError as exc:
            raise PublishValidationError(
                f"staged spec path escapes stage_dir: {spec_rel}",
                stage="VALIDATED",
                journal_path=str(journal_path),
            ) from exc
        if not spec_resolved.is_file():
            raise PublishValidationError(
                f"staged spec file missing: {spec_rel}",
                stage="VALIDATED",
                journal_path=str(journal_path),
            )

    if staged_model.get("topology") is not None:
        topo_path = ensure_within_root(TOPOLOGY_REL, stage_dir)
        if not topo_path.is_file():
            raise PublishValidationError(
                f"staged topology missing: {TOPOLOGY_REL}",
                stage="VALIDATED",
                journal_path=str(journal_path),
            )
        topo_obj, topo_err = _read_json_safe(topo_path)
        if topo_err is not None or not isinstance(topo_obj, dict):
            raise PublishValidationError(
                f"staged topology is invalid JSON object: {topo_err or type(topo_obj).__name__}",
                stage="VALIDATED",
                journal_path=str(journal_path),
            )

    seeds_path = ensure_within_root(ENTRY_SEEDS_REL, stage_dir)
    if seeds_path.exists() or seeds_path.is_symlink():
        ensure_within_root(seeds_path, stage_dir)
        seeds_obj, seeds_err = _read_json_safe(seeds_path)
        if seeds_err is not None or not isinstance(seeds_obj, (dict, list)):
            raise PublishValidationError(
                f"staged entry-seeds is invalid JSON dict/list: {seeds_err or type(seeds_obj).__name__}",
                stage="VALIDATED",
                journal_path=str(journal_path),
            )


def _stage_all_artifacts(
    root_path: Path,
    stage_dir: Path,
    clean_model: dict[str, Any],
    *,
    specs_updates: dict[str, str],
    topology_snapshot: dict[str, Any] | None,
    entry_seeds: dict[str, Any] | list[Any] | None,
    journal_path: Path,
) -> tuple[dict[str, Any], str]:
    stage_dir.mkdir(parents=True, exist_ok=True)
    openspec_stage = stage_dir / "openspec"
    openspec_stage.mkdir(parents=True, exist_ok=True)

    # 1. 行为规格：先保留已有 specs，再合入本次更新
    live_specs = root_path / SPECS_DIR_REL
    stage_specs = stage_dir / SPECS_DIR_REL
    if live_specs.is_dir():
        _verify_dir_within_root(live_specs, root_path)
        shutil.copytree(live_specs, stage_specs)
    for cap_name, content in sorted(specs_updates.items()):
        target_spec = ensure_within_root(f"{SPECS_DIR_REL}/{cap_name}/spec.md", stage_dir)
        _atomic_write_text(target_spec, content)

    # 2. 工程拓扑
    stage_topo = ensure_within_root(TOPOLOGY_REL, stage_dir)
    if topology_snapshot is not None:
        if not isinstance(topology_snapshot, dict):
            raise PublishValidationError(
                "topology_snapshot must be a dict",
                stage="STAGED",
                journal_path=str(journal_path),
            )
        _atomic_write_text(stage_topo, _json_dumps(topology_snapshot))
    else:
        live_topo = root_path / TOPOLOGY_REL
        if live_topo.is_file():
            resolved_topo = ensure_within_root(live_topo, root_path)
            stage_topo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(resolved_topo, stage_topo)

    # 3. 入口种子
    stage_seeds = ensure_within_root(ENTRY_SEEDS_REL, stage_dir)
    if entry_seeds is not None:
        if not isinstance(entry_seeds, (dict, list)):
            raise PublishValidationError(
                "entry_seeds must be a dict or list",
                stage="STAGED",
                journal_path=str(journal_path),
            )
        _atomic_write_text(stage_seeds, _json_dumps(entry_seeds))
    else:
        live_seeds = root_path / ENTRY_SEEDS_REL
        if live_seeds.is_file():
            resolved_seeds = ensure_within_root(live_seeds, root_path)
            stage_seeds.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(resolved_seeds, stage_seeds)

    # 4. 候选模型：先落盘后借由 load_model 吸收 stage_dir 真实 specs/topology 哈希，再固化最终修订
    save_model(stage_dir, clean_model, validate=False)
    synced_model = load_model(stage_dir, validate=False)
    save_model(stage_dir, synced_model, validate=False)
    # stage_dir 不含仓库源码与测试文件，直接落盘的 quality_metrics 会把仓内证据误计为 missing
    final_staged = load_model(stage_dir, validate=False)
    manifest = final_staged.setdefault("manifest", {})
    manifest["quality_metrics"] = compute_model_quality(final_staged, root=root_path)
    target_revision = compute_model_revision(final_staged)
    manifest["revision"] = target_revision
    manifest_path = ensure_within_root(f"{MODEL_DIR_REL}/manifest.json", stage_dir)
    _atomic_write_text(manifest_path, _json_dumps(manifest))
    return final_staged, target_revision


def _slugify(value: str) -> str:
    cleaned = _SLUG_RE.sub("-", str(value or "").strip()).strip("-._")
    return cleaned or "item"


def _normalize_change_rel_dir(change_or_rel: str) -> str:
    raw = str(change_or_rel or "").replace("\\", "/").strip().strip("/")
    if not raw:
        return ""
    if raw.startswith("openspec/changes/"):
        return raw
    return f"openspec/changes/{raw}"


def _path_hits_ephemeral_marker(
    norm_path: str,
    *,
    norm_change_dir: str,
    ephemeral_root_path: Path | None,
    raw_path: str,
    root_path: Path,
) -> bool:
    if not norm_path:
        return False
    if norm_path.startswith("osmp-ephemeral-") or norm_path in ("openspec/changes", "openspec/.generated"):
        return True
    if any(marker in norm_path for marker in _EPHEMERAL_PATH_MARKERS):
        return True
    if norm_change_dir:
        if (
            norm_path == norm_change_dir
            or norm_path.startswith(norm_change_dir + "/")
            or f"/{norm_change_dir}/" in norm_path
            or norm_path.endswith(f"/{norm_change_dir}")
        ):
            return True
    if ephemeral_root_path is not None:
        cand = Path(raw_path)
        if not cand.is_absolute():
            cand = root_path / cand
        cand_real = cand.resolve(strict=False)
        if cand_real == ephemeral_root_path or ephemeral_root_path in cand_real.parents:
            return True
    return False


def _classify_receipt_path(
    raw_path: str,
    *,
    root_path: Path,
    norm_change_dir: str,
    ephemeral_root_path: Path | None,
) -> tuple[str, str]:
    text = str(raw_path or "").strip()
    if not text:
        return "empty", ""
    norm_raw = text.replace("\\", "/")
    if _path_hits_ephemeral_marker(
        norm_raw,
        norm_change_dir=norm_change_dir,
        ephemeral_root_path=ephemeral_root_path,
        raw_path=text,
        root_path=root_path,
    ):
        return "ephemeral", ""
    try:
        norm_rel = normalize_rel_path(text, root_path)
        resolved = ensure_within_root(norm_rel, root_path)
    except PathEscapeError:
        return "outside_root", ""
    if _path_hits_ephemeral_marker(
        norm_rel,
        norm_change_dir=norm_change_dir,
        ephemeral_root_path=ephemeral_root_path,
        raw_path=str(resolved),
        root_path=root_path,
    ):
        return "ephemeral", ""
    if not resolved.is_file():
        return "missing_or_nonfile", ""
    return "persistent_file", norm_rel


def _command_references_ephemeral(
    command: str,
    *,
    root_path: Path,
    norm_change_dir: str,
    ephemeral_root_path: Path | None,
) -> bool:
    if not command:
        return False
    norm_cmd = command.replace("\\", "/")
    if "osmp-ephemeral-" in norm_cmd or any(marker in norm_cmd for marker in _EPHEMERAL_PATH_MARKERS):
        return True
    if norm_change_dir and re.search(
        rf"(?:^|[\s'\"=/]){re.escape(norm_change_dir)}(?:/|[\s'\"]|$)",
        norm_cmd,
    ):
        return True
    if ephemeral_root_path is not None:
        eph_posix = ephemeral_root_path.as_posix().rstrip("/")
        if eph_posix and re.search(
            rf"(?:^|[\s'\"=]){re.escape(eph_posix)}(?:/|[\s'\"]|$)",
            norm_cmd,
        ):
            return True
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    for idx, tok in enumerate(tokens):
        cleaned = tok.strip("'\"")
        if not cleaned or cleaned.startswith("-"):
            continue
        if cleaned.startswith("../") or "/../" in cleaned or cleaned == "..":
            try:
                ensure_within_root(cleaned, root_path)
            except PathEscapeError:
                return True
        if idx > 0 and "/" in cleaned and ephemeral_root_path is not None:
            cand = Path(cleaned)
            if not cand.is_absolute():
                cand = root_path / cand
            cand_real = cand.resolve(strict=False)
            if cand_real == ephemeral_root_path or ephemeral_root_path in cand_real.parents:
                return True
    return False


def _is_command_like_evidence(ev: dict[str, Any]) -> bool:
    ev_type = str(ev.get("evidence_type") or "")
    eid = str(ev.get("id") or "")
    return ev_type in _COMMAND_EVIDENCE_TYPES or eid.startswith("ev:cmd:")


def _append_evidence_ref(container: dict[str, Any], ev_id: str) -> None:
    raw = container.get("evidence")
    refs = [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []
    if ev_id not in refs:
        refs.append(ev_id)
        container["evidence"] = sorted(set(refs))


def _normalize_ev_path(raw_path: str, root_path: Path | None = None) -> str:
    text = str(raw_path or "").strip()
    if not text:
        return ""
    if root_path is not None:
        try:
            return normalize_rel_path(text, root_path)
        except PathEscapeError:
            pass
    return text.replace("\\", "/")


def _receipt_matches_evidence(
    ev: dict[str, Any],
    *,
    norm_cmd: str,
    raw_cmd: str,
    rec_cmd_sha: str,
    path_kind: str,
    safe_rel_path: str,
    rec_subj_sha: str = "",
    root_path: Path | None = None,
    explicit_id_match: bool = False,
) -> bool:
    """判定回执与既有证据在命令（含摘要）及持久路径上是否精确兼容。"""
    ev_path = _normalize_ev_path(str(ev.get("path") or ""), root_path)
    ev_raw_cmd = str(ev.get("command") or "").strip()
    ev_norm_cmd = " ".join(ev_raw_cmd.split())
    norm_rec_cmd_sha = str(rec_cmd_sha or "").strip().lower()
    # 过期 subject_sha256 须继续命中原证据，交由 record_evidence_execution 标为 stale_hash
    _ = rec_subj_sha

    if ev_norm_cmd:
        expected_ev_sha = _sha256_bytes(ev_raw_cmd.encode("utf-8"))
        if norm_cmd:
            if ev_norm_cmd != norm_cmd:
                return False
            if norm_rec_cmd_sha:
                raw_cmd_sha = _sha256_bytes(raw_cmd.strip().encode("utf-8"))
                if norm_rec_cmd_sha not in (expected_ev_sha, raw_cmd_sha):
                    return False
        elif norm_rec_cmd_sha:
            if norm_rec_cmd_sha != expected_ev_sha:
                return False
        else:
            return False
    else:
        if norm_cmd or norm_rec_cmd_sha:
            if not explicit_id_match:
                return False
        else:
            if not explicit_id_match:
                if path_kind != "persistent_file" or not ev_path or ev_path != safe_rel_path:
                    return False

    if ev_path and path_kind == "persistent_file" and safe_rel_path and ev_path != safe_rel_path:
        return False
    return True


def writeback_execution_receipts(
    model: dict[str, Any],
    receipts: list[dict[str, Any]] | None,
    *,
    root: Path | str,
    change_rel_dir: str = "",
    ephemeral_root: Path | str | None = None,
) -> dict[str, Any]:
    """将实测执行回执归一化回写至持久模型，严防临时沙箱或待销毁变更路径入模。"""
    if not receipts:
        return {
            "model": model,
            "updated_evidence_ids": [],
            "created_evidence_ids": [],
            "skipped_ephemeral": [],
        }

    root_path = Path(root).resolve(strict=False)
    ephemeral_root_path = Path(ephemeral_root).resolve(strict=False) if ephemeral_root is not None else None
    norm_change_dir = str(change_rel_dir or "").replace("\\", "/").strip().strip("/")

    ev_list = model.setdefault("evidence", [])
    ev_by_id: dict[str, dict[str, Any]] = {
        str(ev["id"]): ev for ev in ev_list if isinstance(ev, dict) and ev.get("id")
    }
    constraint_by_id: dict[str, dict[str, Any]] = {
        str(c["id"]): c for c in (model.get("constraints") or []) if isinstance(c, dict) and c.get("id")
    }
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}

    updated_ids: list[str] = []
    created_ids: list[str] = []
    skipped_ephemeral: list[dict[str, Any]] = []

    def skip_entry(reason: str, *, ev_id: str = "", contract_id: str = "", path: str = "", command: str = "") -> None:
        skipped_ephemeral.append({
            "reason": reason,
            "evidence_id": ev_id,
            "contract_id": contract_id,
            "path": path,
            "command": command,
        })

    for item in receipts:
        if not isinstance(item, dict):
            skip_entry("invalid_receipt_entry")
            continue
        raw_ev_id = str(item.get("evidence_id") or "").strip()
        raw_contract_id = str(item.get("contract_id") or "").strip()
        raw_cmd = str(item.get("command") or "").strip()
        norm_cmd = " ".join(raw_cmd.split())
        rec_cmd_sha = str(item.get("command_sha256") or "").strip().lower()
        rec_subj_sha = str(item.get("subject_sha256") or "").strip().lower()
        raw_path = str(item.get("path") or "").strip()
        exit_code = item.get("exit_code")
        if type(exit_code) is not int:
            skip_entry(
                "invalid_exit_code",
                ev_id=raw_ev_id,
                contract_id=raw_contract_id,
                path=raw_path,
                command=raw_cmd,
            )
            continue

        cmd_is_ephemeral = _command_references_ephemeral(
            raw_cmd,
            root_path=root_path,
            norm_change_dir=norm_change_dir,
            ephemeral_root_path=ephemeral_root_path,
        )
        path_kind, safe_rel_path = _classify_receipt_path(
            raw_path,
            root_path=root_path,
            norm_change_dir=norm_change_dir,
            ephemeral_root_path=ephemeral_root_path,
        )
        if cmd_is_ephemeral:
            skip_entry(
                "ephemeral_command",
                ev_id=raw_ev_id,
                contract_id=raw_contract_id,
                path=raw_path,
                command=raw_cmd,
            )
            continue

        match_kwargs: dict[str, Any] = {
            "norm_cmd": norm_cmd,
            "raw_cmd": raw_cmd,
            "rec_cmd_sha": rec_cmd_sha,
            "path_kind": path_kind,
            "safe_rel_path": safe_rel_path,
            "rec_subj_sha": rec_subj_sha,
            "root_path": root_path,
        }

        def _pick_exact_or_first(candidates: list[dict[str, Any]], *, explicit_id_match: bool) -> dict[str, Any] | None:
            matched = [
                cand for cand in candidates
                if _receipt_matches_evidence(cand, explicit_id_match=explicit_id_match, **match_kwargs)
            ]
            if not matched:
                return None
            if raw_cmd:
                for cand in matched:
                    if str(cand.get("command") or "").strip() == raw_cmd:
                        return cand
            return matched[0]

        def _mismatch_reason(candidates: list[dict[str, Any]], *, explicit_id_match: bool) -> str:
            cmd_only_kwargs = dict(match_kwargs, path_kind="empty", safe_rel_path="")
            if not any(
                _receipt_matches_evidence(cand, explicit_id_match=explicit_id_match, **cmd_only_kwargs)
                for cand in candidates
            ):
                return "command_mismatch"
            return "path_mismatch"

        # 按 evidence_id -> contract_id -> command/digest -> 无命令持久路径 依次精确匹配；严禁跨命令晋升
        target_ev: dict[str, Any] | None = None
        if raw_ev_id and raw_ev_id in ev_by_id:
            cand_ev = ev_by_id[raw_ev_id]
            if _receipt_matches_evidence(cand_ev, explicit_id_match=True, **match_kwargs):
                target_ev = cand_ev
            else:
                skip_entry(
                    _mismatch_reason([cand_ev], explicit_id_match=True),
                    ev_id=raw_ev_id,
                    contract_id=raw_contract_id,
                    path=raw_path,
                    command=raw_cmd,
                )
                continue
        elif raw_contract_id:
            contract_candidates: list[dict[str, Any]] = []
            seen_cand_ids: set[str] = set()
            derived_id = f"ev:cmd:{_slugify(raw_contract_id)}"
            if derived_id in ev_by_id:
                contract_candidates.append(ev_by_id[derived_id])
                seen_cand_ids.add(derived_id)
            if raw_contract_id in constraint_by_id:
                for ref_id in constraint_by_id[raw_contract_id].get("evidence") or []:
                    ref_key = str(ref_id)
                    if ref_key in seen_cand_ids:
                        continue
                    cand_ev = ev_by_id.get(ref_key)
                    if cand_ev is not None and (_is_command_like_evidence(cand_ev) or str(cand_ev.get("command") or "").strip()):
                        contract_candidates.append(cand_ev)
                        seen_cand_ids.add(ref_key)
            if contract_candidates:
                target_ev = _pick_exact_or_first(contract_candidates, explicit_id_match=False)
                if target_ev is None:
                    skip_entry(
                        _mismatch_reason(contract_candidates, explicit_id_match=False),
                        ev_id=raw_ev_id,
                        contract_id=raw_contract_id,
                        path=raw_path,
                        command=raw_cmd,
                    )
                    continue
        if target_ev is None and (norm_cmd or rec_cmd_sha):
            cmd_candidates = [
                ev for ev in ev_by_id.values()
                if _is_command_like_evidence(ev) or str(ev.get("command") or "").strip()
            ]
            target_ev = _pick_exact_or_first(cmd_candidates, explicit_id_match=False)
        if target_ev is None and not norm_cmd and not rec_cmd_sha and path_kind == "persistent_file":
            path_only_candidates = [
                ev for ev in ev_by_id.values()
                if not " ".join(str(ev.get("command") or "").split())
            ]
            target_ev = _pick_exact_or_first(path_only_candidates, explicit_id_match=False)
            if target_ev is None:
                has_cmd_ev_on_path = any(
                    bool(" ".join(str(ev.get("command") or "").split()))
                    and _normalize_ev_path(str(ev.get("path") or ""), root_path) == safe_rel_path
                    for ev in ev_by_id.values()
                )
                if has_cmd_ev_on_path:
                    skip_entry(
                        "command_mismatch",
                        ev_id=raw_ev_id,
                        contract_id=raw_contract_id,
                        path=raw_path,
                        command=raw_cmd,
                    )
                    continue

        exec_kwargs: dict[str, Any] = {
            "exit_code": exit_code,
            "executed_at": str(item.get("executed_at") or "").strip(),
            "subject_sha256": rec_subj_sha,
            "command_sha256": rec_cmd_sha,
            "runner": str(item.get("runner") or "osmp-fold").strip() or "osmp-fold",
            "command": raw_cmd,
            "output_excerpt": str(item.get("output_excerpt") or ""),
            "root": root_path,
        }
        if item.get("duration_sec") is not None:
            exec_kwargs["duration_sec"] = item["duration_sec"]

        if target_ev is not None:
            target_id = str(target_ev["id"])
            ev_path_kind, _ = _classify_receipt_path(
                str(target_ev.get("path") or ""),
                root_path=root_path,
                norm_change_dir=norm_change_dir,
                ephemeral_root_path=ephemeral_root_path,
            )
            if ev_path_kind in ("ephemeral", "outside_root"):
                skip_entry(
                    "target_evidence_has_ephemeral_path",
                    ev_id=target_id,
                    contract_id=raw_contract_id,
                    path=str(target_ev.get("path") or ""),
                    command=raw_cmd,
                )
                continue
            if path_kind not in ("empty", "persistent_file"):
                ev_norm_cmd = " ".join(str(target_ev.get("command") or "").split())
                if not (norm_cmd and ev_norm_cmd and norm_cmd == ev_norm_cmd):
                    skip_entry(
                        f"rejected_receipt_path:{path_kind}",
                        ev_id=target_id,
                        contract_id=raw_contract_id,
                        path=raw_path,
                        command=raw_cmd,
                    )
                    continue
            # 既有持久证据保留其仓内 path，不把回执附带的临时 path 写入模型
            updated_ev = record_evidence_execution(
                model,
                target_id,
                create_if_missing=False,
                **exec_kwargs,
            )
            ev_by_id[target_id] = updated_ev
            if target_id not in created_ids and target_id not in updated_ids:
                updated_ids.append(target_id)
            continue

        # 未命中既有证据：严拒任何临时/悬空/仓外路径或双空条目
        if path_kind not in ("empty", "persistent_file"):
            skip_entry(
                f"rejected_receipt_path:{path_kind}",
                ev_id=raw_ev_id,
                contract_id=raw_contract_id,
                path=raw_path,
                command=raw_cmd,
            )
            continue
        if not norm_cmd and path_kind != "persistent_file":
            skip_entry(
                "empty_command_and_path",
                ev_id=raw_ev_id,
                contract_id=raw_contract_id,
                path=raw_path,
                command=raw_cmd,
            )
            continue

        if raw_ev_id:
            new_ev_id = raw_ev_id
        elif raw_contract_id:
            new_ev_id = f"ev:cmd:{_slugify(raw_contract_id)}"
        else:
            new_ev_id = f"ev:cmd:run-{_sha256_bytes((norm_cmd or safe_rel_path).encode('utf-8'))[:10]}"
        if new_ev_id in ev_by_id:
            new_ev_id = f"{new_ev_id}-{_sha256_bytes((norm_cmd or safe_rel_path).encode('utf-8'))[:6]}"

        new_ev = record_evidence_execution(
            model,
            new_ev_id,
            create_if_missing=True,
            path=safe_rel_path,
            symbol=str(item.get("symbol") or ""),
            contributor="osmp-fold",
            origin="execution_receipt",
            **exec_kwargs,
        )
        ev_by_id[new_ev_id] = new_ev
        created_ids.append(new_ev_id)

        linked_domain = ""
        if raw_contract_id and raw_contract_id in constraint_by_id:
            cobj = constraint_by_id[raw_contract_id]
            _append_evidence_ref(cobj, new_ev_id)
            linked_domain = str(cobj.get("domain") or "").strip()
        if not linked_domain:
            linked_domain = str(item.get("domain") or "").strip()
        if linked_domain and isinstance(domains.get(linked_domain), dict):
            _append_evidence_ref(domains[linked_domain], new_ev_id)

    if updated_ids or created_ids:
        manifest = model.setdefault("manifest", {})
        manifest["quality_metrics"] = compute_model_quality(model, root=root_path)
        manifest["revision"] = compute_model_revision(model)

    return {
        "model": model,
        "updated_evidence_ids": updated_ids,
        "created_evidence_ids": created_ids,
        "skipped_ephemeral": skipped_ephemeral,
    }


def should_publish_persistent_model(
    root: Path | str,
    *,
    has_model_binding: bool = False,
    has_change_delta: bool = False,
    bootstrap_model: bool = False,
) -> bool:
    """判定变更折叠是否应发布持久化模型，避免污染未启用模型的极简仓库。"""
    root_path = Path(root).resolve(strict=False)
    if (root_path / MODEL_DIR_REL / "manifest.json").is_file():
        return True
    return bool(has_model_binding or has_change_delta or bootstrap_model)


def build_bootstrap_target_model(
    root: Path | str,
    plan: dict[str, Any],
    *,
    execution_receipts: list[dict[str, Any]] | None = None,
    unknown_scopes: list[Any] | None = None,
) -> dict[str, Any]:
    """从计划与仓库真实源码构建首次自举目标模型，并可选归一化回写实测回执。"""
    if not isinstance(plan, dict):
        raise PublishValidationError("plan must be a dict for model bootstrap", stage="LOCKED")
    root_path = Path(root).resolve(strict=False)
    with tempfile.TemporaryDirectory(prefix="osmp-bootstrap-") as tmp_dir:
        tmp_plan_file = Path(tmp_dir) / "plan.json"
        tmp_plan_file.write_text(_json_dumps(plan), encoding="utf-8")
        target_model = import_from_plan(
            root_path,
            tmp_plan_file,
            save=False,
            unknown_scopes=unknown_scopes,
        )
    if execution_receipts:
        writeback_execution_receipts(
            target_model,
            execution_receipts,
            root=root_path,
            change_rel_dir=_normalize_change_rel_dir(str(plan.get("change") or "")),
        )
    return target_model


def _detect_updated_artifacts(root_path: Path, stage_dir: Path) -> tuple[list[str], list[str]]:
    staged_names: list[str] = []
    updated_names: list[str] = []
    for name, kind, rel_target, item_name in _MANAGED_ARTIFACTS:
        src = stage_dir / rel_target
        if not src.exists():
            continue
        staged_names.append(name)
        live = root_path / rel_target
        if _artifact_snapshot_digest(live, kind) != _artifact_snapshot_digest(src, kind):
            updated_names.append(name)
    return staged_names, updated_names


def inspect_publish_state(root: Path | str) -> dict[str, Any]:
    """检查持久化模型发布日志状态与待恢复遗留材料。"""
    root_path = Path(root).resolve(strict=False)
    journal_path = ensure_within_root(PUBLISH_JOURNAL_REL, root_path)
    if not journal_path.is_file():
        return {
            "has_journal": False,
            "state": "",
            "needs_recovery": False,
            "publish_id": "",
            "change": "",
            "expected_base_revision": "",
            "target_revision": "",
            "backup_exists": False,
            "stage_exists": False,
            "journal": None,
        }

    journal, err = _read_json_safe(journal_path)
    if err is not None or not isinstance(journal, dict):
        return {
            "has_journal": True,
            "state": "CORRUPT",
            "needs_recovery": True,
            "publish_id": "",
            "change": "",
            "expected_base_revision": "",
            "target_revision": "",
            "backup_exists": False,
            "stage_exists": False,
            "journal": {"error": err or "journal is not a JSON object"},
        }

    state = str(journal.get("state") or "")
    backup_path = _resolve_internal_path(root_path, journal.get("backup_dir"))
    stage_path = _resolve_internal_path(root_path, journal.get("stage_dir"))
    return {
        "has_journal": True,
        "state": state,
        "needs_recovery": state not in _TERMINAL_STATES,
        "publish_id": str(journal.get("publish_id") or ""),
        "change": str(journal.get("change") or ""),
        "expected_base_revision": str(journal.get("expected_base_revision") or ""),
        "target_revision": str(journal.get("target_revision") or ""),
        "backup_exists": bool(backup_path and backup_path.exists()),
        "stage_exists": bool(stage_path and stage_path.exists()),
        "journal": journal,
    }


def recover_publish(root: Path | str, *, lock_timeout_sec: float = 5.0) -> dict[str, Any]:
    """在独占锁内恢复中断的模型发布，还原原基线且绝不触动临时变更目录。"""
    root_path = Path(root).resolve(strict=False)
    journal_path = ensure_within_root(PUBLISH_JOURNAL_REL, root_path)
    with _acquire_publish_lock(root_path, timeout_sec=lock_timeout_sec, journal_path=journal_path):
        if not journal_path.is_file():
            current = load_model(root_path, allow_empty=True, validate=False)
            return {
                "status": "no_journal",
                "recovered": False,
                "restored_revision": compute_model_revision(current),
                "publish_id": "",
            }

        journal, err = _read_json_safe(journal_path)
        if err is not None or not isinstance(journal, dict):
            raise PublishError(
                f"corrupt publish journal cannot be recovered automatically: {err or 'not a JSON object'}",
                stage="CORRUPT",
                journal_path=str(journal_path),
            )

        state = str(journal.get("state") or "")
        publish_id = str(journal.get("publish_id") or "")
        stage_dir = _resolve_internal_path(root_path, journal.get("stage_dir"))
        backup_dir = _resolve_internal_path(root_path, journal.get("backup_dir"))

        if state == "COMMITTED":
            commit_key = str(journal.get("idempotency_key") or "")
            commit_target_rev = str(journal.get("target_revision") or "")
            if commit_key and commit_target_rev:
                existing_entries = _read_ledger(root_path, strict=False)
                if _find_ledger_entry(existing_entries, commit_key) is None:
                    entry_rec: dict[str, Any] = {
                        "idempotency_key": commit_key,
                        "publish_id": publish_id,
                        "change": str(journal.get("change") or ""),
                        "previous_revision": str(journal.get("expected_base_revision") or ""),
                        "target_revision": commit_target_rev,
                        "committed_at": str(journal.get("committed_at") or _utc_now()),
                        "artifacts_updated": list(journal.get("artifacts_updated") or []),
                    }
                    if journal.get("request_digest"):
                        entry_rec["request_digest"] = str(journal["request_digest"])
                    _record_ledger_entry(root_path, entry_rec)
            _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)
            current = load_model(root_path, allow_empty=True, validate=False)
            return {
                "status": "already_committed",
                "recovered": False,
                "restored_revision": compute_model_revision(current),
                "publish_id": publish_id,
            }

        if state in ("ROLLED_BACK", "ABORTED"):
            _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)
            current = load_model(root_path, allow_empty=True, validate=False)
            return {
                "status": f"already_{state.lower()}",
                "recovered": False,
                "restored_revision": compute_model_revision(current),
                "publish_id": publish_id,
            }

        expected_base_rev = str(journal.get("expected_base_revision") or "")
        raw_presence = journal.get("previous_presence")
        previous_presence = raw_presence if isinstance(raw_presence, dict) else {}

        if backup_dir is not None and backup_dir.exists():
            _restore_from_backup(
                root_path,
                backup_dir,
                raw_presence,  # type: ignore[arg-type]
                publish_id=publish_id or "recover",
                journal_path=journal_path,
            )
        elif state in ("BACKUP_READY", "SWAPPING", "READBACK_VERIFIED"):
            raise PublishError(
                f"publish journal is in state {state!r} but backup_dir is missing",
                stage=state,
                journal_path=str(journal_path),
                details={"publish_id": publish_id, "backup_dir": journal.get("backup_dir")},
            )

        restored = load_model(root_path, allow_empty=True, validate=False)
        restored_rev = compute_model_revision(restored)
        if expected_base_rev and restored_rev != expected_base_rev:
            raise PublishError(
                f"restored baseline revision {restored_rev} does not match expected {expected_base_rev}",
                stage=state,
                journal_path=str(journal_path),
                details={
                    "publish_id": publish_id,
                    "expected_base_revision": expected_base_rev,
                    "restored_revision": restored_rev,
                },
            )

        _write_journal(
            journal_path,
            journal,
            "ROLLED_BACK",
            note=f"recovered from {state}",
            extra={"recovered_at": _utc_now(), "restored_revision": restored_rev},
        )
        _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)
        return {
            "status": "rolled_back",
            "recovered": True,
            "restored_revision": restored_rev,
            "publish_id": publish_id,
        }


def publish_model(
    root: Path | str,
    target_model: dict[str, Any] | None = None,
    *,
    delta: dict[str, Any] | None = None,
    change: str = "",
    expected_base_revision: str | None = None,
    idempotency_key: str | None = None,
    change_specs_dir: Path | str | None = None,
    specs_updates: dict[str, str] | None = None,
    topology_snapshot: dict[str, Any] | None = None,
    entry_seeds: dict[str, Any] | list[Any] | None = None,
    execution_receipts: list[dict[str, Any]] | None = None,
    render_verifier: Callable[[Path, dict[str, Any]], tuple[bool, str]] | None = None,
    lock_timeout_sec: float = 5.0,
    fail_at_stage: str | None = None,
    simulate_crash: bool = False,
) -> dict[str, Any]:
    """同锁检查基线、统一暂存四类长期产物、校验可重建性与回读后提交。

    严禁删除 openspec/changes/<change>；临时变更清理由调用方在确认 readback_verified 后执行。
    """
    root_path = Path(root).resolve(strict=False)
    journal_path = ensure_within_root(PUBLISH_JOURNAL_REL, root_path)
    fail_stage = _resolve_fail_stage(fail_at_stage)

    if (target_model is None) == (delta is None):
        raise PublishValidationError(
            "exactly one of target_model or delta must be provided",
            stage="LOCKED",
            journal_path=str(journal_path),
        )
    if target_model is not None and not isinstance(target_model, dict):
        raise PublishValidationError(
            "target_model must be a dict",
            stage="LOCKED",
            journal_path=str(journal_path),
        )
    if delta is not None and not isinstance(delta, dict):
        raise PublishValidationError(
            "delta must be a dict",
            stage="LOCKED",
            journal_path=str(journal_path),
        )

    merged_spec_updates: dict[str, str] = {}
    if change_specs_dir is not None:
        merged_spec_updates.update(_collect_change_specs(change_specs_dir, journal_path))
    if specs_updates is not None:
        if not isinstance(specs_updates, dict):
            raise PublishValidationError(
                "specs_updates must be a dict mapping capability to spec markdown",
                stage="LOCKED",
                journal_path=str(journal_path),
            )
        for raw_k, raw_v in specs_updates.items():
            cap = _normalize_spec_cap_name(raw_k, journal_path)
            if not isinstance(raw_v, str):
                raise PublishValidationError(
                    f"spec content for {raw_k!r} must be a string",
                    stage="LOCKED",
                    journal_path=str(journal_path),
                )
            merged_spec_updates[cap] = raw_v

    clean_input_model = _strip_transient_knowledge(target_model) if target_model is not None else None
    effective_expected = (
        str(expected_base_revision).strip()
        if expected_base_revision is not None and str(expected_base_revision).strip()
        else (
            str(delta.get("base_revision") or "").strip()
            if delta is not None and delta.get("base_revision")
            else ""
        )
    )

    with _acquire_publish_lock(root_path, timeout_sec=lock_timeout_sec, journal_path=journal_path):
        actual_base_model = load_model(root_path, allow_empty=True, validate=False)
        actual_base_revision = compute_model_revision(actual_base_model)

        # 未闭合的旧发布必须先 recover_publish
        if journal_path.is_file():
            existing_journal, j_err = _read_json_safe(journal_path)
            if j_err is not None or not isinstance(existing_journal, dict):
                raise PublishConflictError(
                    f"corrupt publish journal present; call recover_publish(root) after inspection: {j_err}",
                    stage="CORRUPT",
                    journal_path=str(journal_path),
                )
            old_state = str(existing_journal.get("state") or "")
            if old_state not in _TERMINAL_STATES:
                raise PublishConflictError(
                    f"unresolved publish in state {old_state!r}; call recover_publish(root) first",
                    stage=old_state,
                    journal_path=str(journal_path),
                    details={
                        "unresolved_publish_id": existing_journal.get("publish_id"),
                        "unresolved_state": old_state,
                    },
                )

        # 幂等键计算与台账核查（早于基线冲突判定，允许已提交同键幂等重放）
        key_base_ref = effective_expected or actual_base_revision
        request_digest = _compute_request_digest(
            change=change,
            expected_base_revision=effective_expected,
            target_model=clean_input_model,
            delta=delta,
            specs_merged_updates=merged_spec_updates,
            topology_snapshot=topology_snapshot,
            entry_seeds=entry_seeds,
            execution_receipts=execution_receipts,
        )
        effective_key = (
            str(idempotency_key).strip()
            if idempotency_key is not None and str(idempotency_key).strip()
            else _compute_default_idempotency_key(
                change=change,
                base_revision=key_base_ref,
                target_model=clean_input_model,
                delta=delta,
                specs_merged_updates=merged_spec_updates,
                topology_snapshot=topology_snapshot,
                entry_seeds=entry_seeds,
                execution_receipts=execution_receipts,
            )
        )
        ledger_entries = _read_ledger(root_path, strict=True)
        hit = _find_ledger_entry(ledger_entries, effective_key)
        if hit is not None:
            recorded_digest = str(hit.get("request_digest") or "")
            if recorded_digest and recorded_digest != request_digest:
                raise PublishConflictError(
                    f"idempotency_key {effective_key!r} already committed with a different request payload",
                    stage="LOCKED",
                    journal_path=str(journal_path),
                    details={
                        "idempotency_key": effective_key,
                        "recorded_request_digest": recorded_digest,
                        "request_digest": request_digest,
                    },
                )
            return _already_published_receipt(hit, actual_base_revision)

        # 同锁检查基线修订
        if effective_expected and effective_expected != actual_base_revision:
            raise PublishConflictError(
                f"stale base revision: expected {effective_expected}, actual {actual_base_revision}",
                stage="LOCKED",
                journal_path=str(journal_path),
                details={
                    "expected_base_revision": effective_expected,
                    "actual_base_revision": actual_base_revision,
                    "change": change,
                },
            )

        # 若传 delta，则在同锁内基于最新基线合成候选模型
        if delta is not None:
            try:
                raw_candidate = apply_delta(
                    actual_base_model,
                    delta,
                    root=root_path,
                    strict_base_revision=True,
                    validate=False,
                )
            except (StaleBaseRevisionError, DeltaConflictError) as exc:
                raise PublishConflictError(
                    str(exc),
                    stage="LOCKED",
                    journal_path=str(journal_path),
                    details={"change": change, "errors": getattr(exc, "errors", [])},
                ) from exc
            except (DeltaError, ModelValidationError) as exc:
                raise PublishValidationError(
                    str(exc),
                    stage="LOCKED",
                    journal_path=str(journal_path),
                    details={"change": change, "errors": getattr(exc, "errors", [])},
                ) from exc
            clean_model = _strip_transient_knowledge(raw_candidate)
        else:
            clean_model = clean_input_model  # type: ignore[assignment]

        if execution_receipts:
            writeback_execution_receipts(
                clean_model,
                execution_receipts,
                root=root_path,
                change_rel_dir=_normalize_change_rel_dir(change),
            )

        publish_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
        stage_dir = ensure_within_root(f"openspec/.model-stage-{publish_id}", root_path)
        backup_dir = ensure_within_root(f"openspec/.model-backup-{publish_id}", root_path)
        journal: dict[str, Any] = {
            "schema_version": 1,
            "publish_id": publish_id,
            "change": change,
            "idempotency_key": effective_key,
            "request_digest": request_digest,
            "expected_base_revision": actual_base_revision,
            "target_revision": "",
            "stage_dir": stage_dir.relative_to(root_path).as_posix(),
            "backup_dir": backup_dir.relative_to(root_path).as_posix(),
            "previous_presence": {},
            "staged_artifacts": [],
            "artifacts_updated": [],
            "started_at": _utc_now(),
            "updated_at": "",
            "state": "",
            "stage_history": [],
        }
        _write_journal(journal_path, journal, "LOCKED", note="acquired publish lock and verified baseline")

        # 阶段 1: STAGED（统一暂存四类长期产物）
        try:
            staged_model, target_revision = _stage_all_artifacts(
                root_path,
                stage_dir,
                clean_model,
                specs_updates=merged_spec_updates,
                topology_snapshot=topology_snapshot,
                entry_seeds=entry_seeds,
                journal_path=journal_path,
            )
            staged_names, updated_names = _detect_updated_artifacts(root_path, stage_dir)
            _write_journal(
                journal_path,
                journal,
                "STAGED",
                note=f"staged artifacts: {','.join(staged_names)}",
                extra={
                    "target_revision": target_revision,
                    "staged_artifacts": staged_names,
                    "artifacts_updated": updated_names,
                },
            )
            if fail_stage == "stage":
                raise PublishError(
                    "injected failure at stage 'stage'",
                    stage="STAGED",
                    journal_path=str(journal_path),
                    details={"injected": True},
                )
        except Exception as exc:
            _cleanup_publish_temps(root_path, stage_dir=stage_dir, publish_id=publish_id)
            _write_journal(journal_path, journal, "ABORTED", error=str(exc))
            if isinstance(exc, PublishError):
                raise
            raise PublishValidationError(
                f"failed to stage publish artifacts: {exc}",
                stage="STAGED",
                journal_path=str(journal_path),
            ) from exc

        # 阶段 2: VALIDATED（校验修订一致、模型引用闭合及辅助产物结构）
        try:
            if fail_stage == "validate":
                raise PublishValidationError(
                    "injected failure at stage 'validate'",
                    stage="VALIDATED",
                    journal_path=str(journal_path),
                    details={"injected": True},
                )
            manifest_rev = str((staged_model.get("manifest") or {}).get("revision") or "")
            if manifest_rev != target_revision:
                raise PublishValidationError(
                    f"staged manifest revision mismatch: {manifest_rev} != {target_revision}",
                    stage="VALIDATED",
                    journal_path=str(journal_path),
                )
            val_report = validate_model(staged_model, root=root_path)
            if not val_report.get("ok"):
                summary = "; ".join(
                    f"{e.get('code')}: {e.get('message')}"
                    for e in (val_report.get("errors") or [])[:5]
                )
                raise PublishValidationError(
                    f"staged model validation failed: {summary}",
                    stage="VALIDATED",
                    journal_path=str(journal_path),
                    details={"errors": val_report.get("errors") or []},
                )
            _validate_staged_auxiliary_artifacts(stage_dir, staged_model, journal_path=journal_path)
            _write_journal(journal_path, journal, "VALIDATED", note="model and auxiliary artifacts validated")
        except Exception as exc:
            _cleanup_publish_temps(root_path, stage_dir=stage_dir, publish_id=publish_id)
            _write_journal(journal_path, journal, "ABORTED", error=str(exc))
            if isinstance(exc, PublishError):
                raise
            raise PublishValidationError(
                f"staged validation error: {exc}",
                stage="VALIDATED",
                journal_path=str(journal_path),
            ) from exc

        # 阶段 3: RENDER_VERIFIED（可重建性校验与可选渲染回调）
        try:
            if fail_stage == "render":
                raise PublishRenderError(
                    "injected failure at stage 'render'",
                    stage="RENDER_VERIFIED",
                    journal_path=str(journal_path),
                    details={"injected": True},
                )
            proj_report = verify_projectable(staged_model, root=stage_dir)
            if not proj_report.get("ok"):
                raise PublishRenderError(
                    f"staged model is not projectable: {'; '.join(str(e) for e in (proj_report.get('errors') or [])[:5])}",
                    stage="RENDER_VERIFIED",
                    journal_path=str(journal_path),
                    details={"errors": proj_report.get("errors") or []},
                )
            if render_verifier is not None:
                res = render_verifier(stage_dir, copy.deepcopy(staged_model))
                if not isinstance(res, tuple) or len(res) != 2:
                    raise PublishRenderError(
                        f"render_verifier must return (ok, reason), got {res!r}",
                        stage="RENDER_VERIFIED",
                        journal_path=str(journal_path),
                    )
                ok_render, reason = res
                if not ok_render:
                    raise PublishRenderError(
                        f"render_verifier rejected staged model: {reason}",
                        stage="RENDER_VERIFIED",
                        journal_path=str(journal_path),
                        details={"reason": str(reason)},
                    )
            _write_journal(journal_path, journal, "RENDER_VERIFIED", note="projectability and render verifier passed")
        except Exception as exc:
            _cleanup_publish_temps(root_path, stage_dir=stage_dir, publish_id=publish_id)
            _write_journal(journal_path, journal, "ABORTED", error=str(exc))
            if isinstance(exc, PublishError):
                raise
            raise PublishRenderError(
                f"render verification failed: {exc}",
                stage="RENDER_VERIFIED",
                journal_path=str(journal_path),
            ) from exc

        # 阶段 4: BACKUP_READY（完整拷贝原基线供回滚与冷恢复）
        previous_presence: dict[str, bool] = {}
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            for name, kind, rel_target, item_name in _MANAGED_ARTIFACTS:
                live = root_path / rel_target
                existed = live.exists() or live.is_symlink()
                previous_presence[name] = existed
                if existed:
                    resolved_live = ensure_within_root(live, root_path)
                    _copy_artifact(resolved_live, backup_dir / item_name, kind, root_bound=root_path)
            _write_journal(
                journal_path,
                journal,
                "BACKUP_READY",
                note="baseline backup completed",
                extra={"previous_presence": previous_presence},
            )
            if fail_stage == "backup":
                raise PublishError(
                    "injected failure at stage 'backup'",
                    stage="BACKUP_READY",
                    journal_path=str(journal_path),
                    details={"injected": True},
                )
        except Exception as exc:
            _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)
            _write_journal(journal_path, journal, "ABORTED", error=str(exc))
            if isinstance(exc, PublishError):
                raise
            raise PublishError(
                f"failed to prepare baseline backup: {exc}",
                stage="BACKUP_READY",
                journal_path=str(journal_path),
            ) from exc

        # 阶段 5: SWAPPING（逐项切入新产物）
        _write_journal(journal_path, journal, "SWAPPING", note="swapping staged artifacts into live openspec/")
        try:
            swapped_count = 0
            for name, kind, rel_target, _item_name in _MANAGED_ARTIFACTS:
                staged_item = stage_dir / rel_target
                if not staged_item.exists():
                    continue
                _replace_live_artifact(
                    root_path,
                    staged_item,
                    rel_target,
                    kind,
                    publish_id=publish_id,
                    name=name,
                )
                swapped_count += 1
                if fail_stage == "swap_midway" and swapped_count == 1:
                    raise PublishInterruptedError(
                        "injected crash/interruption midway through swap",
                        stage="SWAPPING",
                        journal_path=str(journal_path),
                        details={"injected": True, "swapped_count": swapped_count, "simulate_crash": simulate_crash},
                    )
        except Exception as exc:
            if fail_stage == "swap_midway" and simulate_crash:
                _write_journal(journal_path, journal, "SWAPPING", error=str(exc), note="crash simulated; recovery required")
                if isinstance(exc, PublishInterruptedError):
                    raise
                raise PublishInterruptedError(
                    str(exc),
                    stage="SWAPPING",
                    journal_path=str(journal_path),
                ) from exc
            try:
                _restore_from_backup(
                    root_path,
                    backup_dir,
                    previous_presence,
                    publish_id=publish_id,
                    journal_path=journal_path,
                )
                _write_journal(journal_path, journal, "ROLLED_BACK", error=str(exc), note="auto rolled back after swap error")
                _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)
            except Exception as rb_exc:
                _write_journal(journal_path, journal, "SWAPPING", error=f"{exc}; rollback_failed={rb_exc}")
                raise PublishError(
                    f"swap failed ({exc}) and rollback failed ({rb_exc})",
                    stage="SWAPPING",
                    journal_path=str(journal_path),
                ) from rb_exc
            if isinstance(exc, PublishError):
                raise
            raise PublishInterruptedError(
                f"swap interrupted and rolled back: {exc}",
                stage="SWAPPING",
                journal_path=str(journal_path),
            ) from exc

        # 阶段 6: READBACK_VERIFIED（回读成功才允许 COMMITTED）
        try:
            if fail_stage == "readback":
                raise PublishReadbackError(
                    "injected failure at stage 'readback'",
                    stage="READBACK_VERIFIED",
                    journal_path=str(journal_path),
                    details={"injected": True},
                )
            reloaded = load_model(root_path, validate=True)
            reloaded_rev = compute_model_revision(reloaded)
            if reloaded_rev != target_revision:
                raise PublishReadbackError(
                    f"readback revision mismatch: {reloaded_rev} != {target_revision}",
                    stage="READBACK_VERIFIED",
                    journal_path=str(journal_path),
                )
            if str((reloaded.get("manifest") or {}).get("revision") or "") != target_revision:
                raise PublishReadbackError(
                    "readback manifest.revision does not match computed target_revision",
                    stage="READBACK_VERIFIED",
                    journal_path=str(journal_path),
                )
            proj_rb = verify_projectable(reloaded, root=root_path)
            if not proj_rb.get("ok"):
                raise PublishReadbackError(
                    f"readback model failed projectability check: {'; '.join(str(e) for e in (proj_rb.get('errors') or [])[:5])}",
                    stage="READBACK_VERIFIED",
                    journal_path=str(journal_path),
                    details={"errors": proj_rb.get("errors") or []},
                )
            seeds_live = root_path / ENTRY_SEEDS_REL
            if seeds_live.exists() or seeds_live.is_symlink():
                seeds_resolved = ensure_within_root(seeds_live, root_path)
                seeds_obj, seeds_err = _read_json_safe(seeds_resolved)
                if seeds_err is not None or not isinstance(seeds_obj, (dict, list)):
                    raise PublishReadbackError(
                        f"readback entry-seeds invalid: {seeds_err or type(seeds_obj).__name__}",
                        stage="READBACK_VERIFIED",
                        journal_path=str(journal_path),
                    )
            _write_journal(journal_path, journal, "READBACK_VERIFIED", note="live readback and projectability verified")
        except Exception as exc:
            try:
                _restore_from_backup(
                    root_path,
                    backup_dir,
                    previous_presence,
                    publish_id=publish_id,
                    journal_path=journal_path,
                )
                _write_journal(journal_path, journal, "ROLLED_BACK", error=str(exc), note="auto rolled back after readback failure")
                _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)
            except Exception as rb_exc:
                _write_journal(journal_path, journal, "SWAPPING", error=f"{exc}; rollback_failed={rb_exc}")
                raise PublishError(
                    f"readback failed ({exc}) and rollback failed ({rb_exc})",
                    stage="READBACK_VERIFIED",
                    journal_path=str(journal_path),
                ) from rb_exc
            if isinstance(exc, PublishReadbackError):
                raise
            raise PublishReadbackError(
                f"readback verification failed and rolled back: {exc}",
                stage="READBACK_VERIFIED",
                journal_path=str(journal_path),
            ) from exc

        # 阶段 7: COMMITTED（先落盘 COMMITTED 提交点，再更新幂等台账并清理暂存/备份）
        committed_at = _utc_now()
        _write_journal(
            journal_path,
            journal,
            "COMMITTED",
            note="publish committed",
            extra={"committed_at": committed_at, "artifacts_updated": list(updated_names)},
        )
        _record_ledger_entry(
            root_path,
            {
                "idempotency_key": effective_key,
                "request_digest": request_digest,
                "publish_id": publish_id,
                "change": change,
                "previous_revision": actual_base_revision,
                "target_revision": target_revision,
                "committed_at": committed_at,
                "artifacts_updated": list(updated_names),
            },
        )
        _cleanup_publish_temps(root_path, stage_dir=stage_dir, backup_dir=backup_dir, publish_id=publish_id)

        return {
            "status": "published",
            "idempotent_noop": False,
            "publish_id": publish_id,
            "change": change,
            "idempotency_key": effective_key,
            "previous_revision": actual_base_revision,
            "target_revision": target_revision,
            "readback_verified": True,
            "artifacts_updated": list(updated_names),
            "stage_history": list(journal["stage_history"]),
        }


def _is_removed_component(comp: dict[str, Any]) -> bool:
    if comp.get("removed") is True:
        return True
    if str(comp.get("status") or "").strip().lower() in _REMOVED_STATUSES:
        return True
    if str(comp.get("op") or "").strip().lower() == "remove":
        return True
    return False


def verify_target_against_implementation(
    target_model: dict[str, Any],
    root: Path | str,
    *,
    plan: dict[str, Any] | None = None,
    changed_files: list[str] | None = None,
) -> dict[str, Any]:
    """对照已签核的目标模型与仓库真实代码/端口/依赖，检出结构性偏离。"""
    root_path = Path(root).resolve(strict=False)
    check_model = copy.deepcopy(target_model)
    arch = check_model.setdefault("architecture", {})
    if not isinstance(arch, dict):
        arch = {}
        check_model["architecture"] = arch

    raw_components = [c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")]
    active_components = [c for c in raw_components if not _is_removed_component(c)]
    active_ids = {str(c["id"]) for c in active_components}
    arch["components"] = active_components

    plan_arch = (plan.get("architecture") or {}) if isinstance(plan, dict) else {}
    if isinstance(plan_arch, dict):
        existing_forbidden = [
            e for e in (arch.get("forbidden_edges") or []) if isinstance(e, dict)
        ]
        seen_pairs = {
            (str(e.get("from") or ""), str(e.get("to") or ""))
            for e in existing_forbidden
        }
        for pe in plan_arch.get("forbidden_edges") or []:
            if not isinstance(pe, dict):
                continue
            pair = (str(pe.get("from") or ""), str(pe.get("to") or ""))
            if pair[0] and pair[1] and pair not in seen_pairs:
                existing_forbidden.append(copy.deepcopy(pe))
                seen_pairs.add(pair)
        arch["forbidden_edges"] = existing_forbidden
        if "strict_edges" in plan_arch and "strict_edges" not in arch:
            arch["strict_edges"] = bool(plan_arch["strict_edges"])

    strict_edges = bool(arch.get("strict_edges", False))
    norm_changed: set[str] = set()
    for cf in changed_files or []:
        if not str(cf or "").strip():
            continue
        try:
            norm_changed.add(normalize_rel_path(str(cf), root_path))
        except PathEscapeError:
            norm_changed.add(str(cf).strip())

    mismatches: list[dict[str, Any]] = []
    drift: dict[str, Any] = {
        "has_drift": False,
        "revision": compute_model_revision(check_model),
        "findings": [],
        "by_category": {},
        "stale_evidence_ids": [],
        "impacted_object_ids": [],
        "unaffected_object_ids": [],
        "recommendations": [],
    }
    try:
        drift = detect_drift(check_model, root_path)
    except PathEscapeError as exc:
        mismatches.append({
            "kind": "invalid_path",
            "object_id": "",
            "path": "",
            "detail": str(exc),
        })
        return {
            "ok": False,
            "mismatches": mismatches,
            "drift": drift,
            "checked_components": len(active_components),
        }

    def add_mismatch(kind: str, finding: dict[str, Any]) -> None:
        item = {"kind": kind, **finding}
        fpath = str(finding.get("path") or "").strip()
        if norm_changed and fpath:
            item["in_changed_files"] = fpath in norm_changed
        mismatches.append(item)

    by_cat = drift.get("by_category") or {}
    for finding in by_cat.get("deleted_component_source") or []:
        if not finding.get("object_id") or str(finding.get("object_id")) in active_ids:
            add_mismatch("missing_component_source", finding)

    for finding in by_cat.get("port_signature_drift") or []:
        if not finding.get("object_id") or str(finding.get("object_id")) in active_ids:
            add_mismatch("port_drift", finding)

    for finding in by_cat.get("dependency_edge_drift") or []:
        if finding.get("forbidden_edge_violation"):
            add_mismatch("forbidden_edge_violation", finding)
        elif (
            strict_edges
            and finding.get("drift_kind") == "undeclared_edge"
            and str(finding.get("from") or "") in active_ids
            and str(finding.get("to") or "") in active_ids
        ):
            add_mismatch("undeclared_edge_violation", finding)

    return {
        "ok": len(mismatches) == 0,
        "mismatches": mismatches,
        "drift": drift,
        "checked_components": len(active_components),
    }


__all__ = [
    # 常量
    "ENTRY_SEEDS_REL",
    "MODEL_DIR_REL",
    "PUBLISH_JOURNAL_REL",
    "PUBLISH_LEDGER_MAX_ENTRIES",
    "PUBLISH_LEDGER_REL",
    "PUBLISH_LOCK_REL",
    "PUBLISH_STAGES",
    "SPECS_DIR_REL",
    "TOPOLOGY_REL",
    # 发布异常
    "PublishConflictError",
    "PublishError",
    "PublishInterruptedError",
    "PublishReadbackError",
    "PublishRenderError",
    "PublishValidationError",
    # 上游 re-export（供下游 ephemeral_engine 遵守 strict_edges）
    "DeltaConflictError",
    "DeltaError",
    "ModelValidationError",
    "PathEscapeError",
    "StaleBaseRevisionError",
    "apply_delta",
    "compute_model_quality",
    "compute_model_revision",
    "delta_from_plan",
    "detect_drift",
    "diff_models",
    "empty_model",
    "ensure_within_root",
    "import_from_plan",
    "load_model",
    "normalize_rel_path",
    "project_views",
    "record_evidence_execution",
    "save_model",
    "validate_model",
    "verify_projectable",
    # 本模块核心接口
    "build_bootstrap_target_model",
    "inspect_publish_state",
    "publish_model",
    "recover_publish",
    "should_publish_persistent_model",
    "verify_target_against_implementation",
    "writeback_execution_receipts",
]
