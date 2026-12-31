#!/usr/bin/env python3
from __future__ import annotations

import ast
import copy
from fnmatch import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import project_model  # noqa: E402
from project_model import (  # noqa: E402
    BASELINE_STATES,
    EVIDENCE_STATUSES,
    MANIFEST_FILENAME,
    VERIFICATION_KINDS,
    MODEL_DIR_REL,
    SCHEMA_VERSION,
    SPECS_DIR_REL,
    TOPOLOGY_REL,
    ModelValidationError,
    PathEscapeError,
    compute_model_revision,
    empty_model,
    ensure_within_root,
    import_from_plan,
    index_model,
    init_model,
    load_model,
    normalize_rel_path,
    query_model,
    save_model,
    trace_object,
    validate_model,
)

DELTA_SCHEMA_VERSION = 1
DELTA_FILENAME = "delta.json"
CANDIDATES_DIR_REL = "candidates"
DIFF_DIMENSIONS = (
    "capabilities",
    "structure",
    "data",
    "mechanisms",
    "behavior",
    "constraints",
    "implementation",
)

_FIRST_CLASS_KINDS = frozenset({
    "domain",
    "concept",
    "capability",
    "component",
    "data_object",
    "mechanism",
    "scenario",
    "decision",
    "constraint",
    "evidence",
})
_ALL_ADD_KINDS = _FIRST_CLASS_KINDS | frozenset({
    "edge",
    "forbidden_edge",
    "state_ownership",
    "unknown_scope",
})
_TOP_LEVEL_LIST_BY_KIND = {
    "concept": "concepts",
    "capability": "capabilities",
    "data_object": "data_model",
    "constraint": "constraints",
    "decision": "decisions",
    "evidence": "evidence",
}
_VOLATILE_KEYS = frozenset({
    "updated_at",
    "recorded_at",
    "verified_at",
    "executed_at",
    "duration_sec",
    "display",
    "style",
    "theme",
    "color",
    "layout",
    "ui_state",
    "collapsed",
    "position",
    "x",
    "y",
})
_NAME_FIELD_BY_KIND = {
    "component": "label",
    "data_object": "name",
    "state_ownership": "name",
    "domain": "title",
    "concept": "title",
    "capability": "title",
    "mechanism": "title",
    "scenario": "title",
    "constraint": "title",
    "decision": "title",
}
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SKIP_SCAN_DIRS = frozenset({
    ".git",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "node_modules",
    "openspec",
    ".osmp",
})
_SOURCE_EXTENSIONS = frozenset({
    ".py",
    ".sh",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rs",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
})
_DRIFT_CATEGORIES = (
    "deleted_component_source",
    "unmodeled_source_file",
    "port_signature_drift",
    "dependency_edge_drift",
    "stale_evidence",
    "missing_evidence",
    "spec_or_topology_drift",
)
_MESSAGE_ACTOR_KEYS = ("from", "to", "participant", "component", "actor")


class DeltaError(ValueError):
    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.errors: list[dict[str, Any]] = list(errors or [])


class StaleBaseRevisionError(DeltaError):
    def __init__(
        self,
        message: str,
        *,
        expected_revision: str = "",
        actual_revision: str = "",
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        err_list = list(errors) if errors is not None else [
            _make_error(
                "stale_base_revision",
                message,
                field="base_revision",
                detail=f"expected={expected_revision}, actual={actual_revision}",
            )
        ]
        super().__init__(message, errors=err_list)
        self.expected_revision: str = expected_revision
        self.actual_revision: str = actual_revision


class DeltaConflictError(DeltaError):
    def __init__(
        self,
        message: str,
        *,
        conflicts: list[dict[str, Any]] | None = None,
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        conflict_list = list(conflicts or [])
        err_list = list(errors) if errors is not None else [
            _make_error(
                str(item.get("code") or "conflict"),
                str(item.get("detail") or message),
                object_id=str(item.get("object_id") or ""),
            )
            for item in conflict_list
        ]
        super().__init__(message, errors=err_list)
        self.conflicts: list[dict[str, Any]] = conflict_list


def _make_error(
    code: str,
    message: str,
    *,
    object_id: str = "",
    field: str = "",
    path: str = "",
    ref: str = "",
    detail: str = "",
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "code": code,
        "message": message,
        "object_id": object_id,
        "field": field,
        "path": path,
    }
    if ref:
        item["ref"] = ref
    if detail:
        item["detail"] = detail
    return item


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _check_safe_token(value: str, label: str = "id") -> str:
    token = str(value or "").strip()
    if (
        not token
        or "/" in token
        or "\\" in token
        or ".." in token
        or not _SAFE_SEGMENT_RE.match(token)
    ):
        raise PathEscapeError(f"unsafe {label}: {value!r}", path=str(value), field=label)
    return token


def _strip_volatile(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_volatile(v)
            for k, v in sorted(value.items())
            if k not in _VOLATILE_KEYS
        }
    if isinstance(value, list):
        return [_strip_volatile(item) for item in value]
    return value


def _dedupe_preserve_order(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for item in items:
        key = f"s:{item}" if isinstance(item, str) else f"j:{_canonical_json(item)}"
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _ensure_model_skeleton(model: dict[str, Any]) -> None:
    if not isinstance(model.get("manifest"), dict):
        model["manifest"] = {
            "schema_version": SCHEMA_VERSION,
            "project": "",
            "revision": "",
            "baseline_state": "empty",
            "unknown_scopes": [],
            "files": [],
            "source_summary": {},
        }
    manifest = model["manifest"]
    manifest.setdefault("schema_version", SCHEMA_VERSION)
    manifest.setdefault("unknown_scopes", [])
    manifest.setdefault("files", [])
    if not isinstance(model.get("overview"), dict):
        model["overview"] = {}
    for key in ("concepts", "capabilities", "data_model", "constraints", "decisions", "evidence", "specs"):
        if not isinstance(model.get(key), list):
            model[key] = []
    if not isinstance(model.get("architecture"), dict):
        model["architecture"] = {
            "components": [],
            "edges": [],
            "forbidden_edges": [],
            "state_ownership": [],
        }
    arch = model["architecture"]
    for key in ("components", "edges", "forbidden_edges", "state_ownership"):
        if not isinstance(arch.get(key), list):
            arch[key] = []
    if not isinstance(model.get("domains"), dict):
        model["domains"] = {}


def _model_has_objects(model: dict[str, Any]) -> bool:
    for key in ("concepts", "capabilities", "data_model", "constraints", "decisions", "evidence"):
        if model.get(key):
            return True
    arch = model.get("architecture") or {}
    if isinstance(arch, dict):
        for key in ("components", "edges", "forbidden_edges", "state_ownership"):
            if arch.get(key):
                return True
    domains = model.get("domains") or {}
    if isinstance(domains, dict) and domains:
        return True
    return False


def _sync_manifest_state(model: dict[str, Any], *, root: Path | str | None = None) -> None:
    _ensure_model_skeleton(model)
    manifest = model["manifest"]
    unknown_scopes = manifest.get("unknown_scopes")
    if isinstance(unknown_scopes, list) and unknown_scopes:
        manifest["baseline_state"] = "partial"
    elif _model_has_objects(model):
        manifest["baseline_state"] = "complete"
    else:
        manifest["baseline_state"] = "empty"
    manifest["quality_metrics"] = project_model.compute_model_quality(model, root=root)
    manifest["revision"] = compute_model_revision(model)


def _normalize_unknown_scopes(raw: Any) -> list[dict[str, str]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise DeltaError(
            "unknown_scopes must be a list",
            errors=[_make_error("invalid_value", "unknown_scopes must be a list", field="unknown_scopes")],
        )
    out: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, str):
            scope = item.strip()
            if not scope:
                raise DeltaError(
                    "unknown_scope entry cannot be empty",
                    errors=[_make_error("invalid_value", "unknown_scope entry cannot be empty", field="unknown_scopes")],
                )
            out.append({"scope": scope, "reason": ""})
        elif isinstance(item, dict):
            scope = str(item.get("scope") or "").strip()
            if not scope:
                raise DeltaError(
                    "unknown_scope dict missing scope",
                    errors=[_make_error("missing_field", "unknown_scope dict missing scope", field="unknown_scopes.scope")],
                )
            entry: dict[str, str] = {"scope": scope, "reason": str(item.get("reason") or "").strip()}
            for extra in ("domain", "owner", "status"):
                if extra in item and item[extra] is not None:
                    entry[extra] = str(item[extra])
            out.append(entry)
        else:
            raise DeltaError(
                f"invalid unknown_scope entry: {item!r}",
                errors=[_make_error("invalid_value", "unknown_scope entry must be str or dict", field="unknown_scopes")],
            )
    return out


def _edge_key(edge: dict[str, Any], *, forbidden: bool = False) -> str:
    explicit = str(edge.get("id") or "").strip()
    if explicit:
        return explicit
    src = str(edge.get("from") or "").strip()
    dst = str(edge.get("to") or "").strip()
    if forbidden:
        tag = str(edge.get("reason") or edge.get("contract") or "").strip()
        return f"forbidden_edge:{src}->{dst}:{tag}"
    contract = str(edge.get("contract") or "").strip()
    return f"edge:{src}->{dst}:{contract}"


def _edge_matches(edge: dict[str, Any], *, target_id: str = "", match: dict[str, Any] | None = None, forbidden: bool = False) -> bool:
    if target_id:
        if str(edge.get("id") or "").strip() == target_id or _edge_key(edge, forbidden=forbidden) == target_id:
            return True
    if isinstance(match, dict) and match:
        for key, expected in match.items():
            if str(edge.get(key) or "").strip() != str(expected or "").strip():
                return False
        return True
    return False


def _collect_all_ids(model: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for _kind, oid, _obj, _loc in _iter_model_records(model, include_state_ownership=True):
        if oid:
            ids.add(oid)
    for spec in model.get("specs") or []:
        if isinstance(spec, dict) and isinstance(spec.get("id"), str) and spec["id"]:
            ids.add(spec["id"])
    return ids


def _iter_model_records(
    model: dict[str, Any],
    *,
    include_state_ownership: bool = False,
) -> list[tuple[str, str, dict[str, Any], dict[str, Any]]]:
    records: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
    for kind, key in _TOP_LEVEL_LIST_BY_KIND.items():
        lst = model.get(key) or []
        for idx, obj in enumerate(lst):
            if isinstance(obj, dict):
                records.append((kind, str(obj.get("id") or ""), obj, {"container": "top_list", "key": key, "index": idx}))
    arch = model.get("architecture") or {}
    if isinstance(arch, dict):
        for idx, obj in enumerate(arch.get("components") or []):
            if isinstance(obj, dict):
                records.append(("component", str(obj.get("id") or ""), obj, {"container": "arch_list", "key": "components", "index": idx}))
        if include_state_ownership:
            for idx, obj in enumerate(arch.get("state_ownership") or []):
                if isinstance(obj, dict):
                    records.append(("state_ownership", str(obj.get("id") or ""), obj, {"container": "arch_list", "key": "state_ownership", "index": idx}))
    domains = model.get("domains") or {}
    if isinstance(domains, dict):
        for did in sorted(domains.keys()):
            dobj = domains[did]
            if not isinstance(dobj, dict):
                continue
            records.append(("domain", str(dobj.get("id") or did), dobj, {"container": "domains", "domain_id": did}))
            for idx, mech in enumerate(dobj.get("mechanisms") or []):
                if isinstance(mech, dict):
                    records.append(("mechanism", str(mech.get("id") or ""), mech, {"container": "domain_list", "domain_id": did, "key": "mechanisms", "index": idx}))
            for idx, sc in enumerate(dobj.get("scenarios") or []):
                if isinstance(sc, dict):
                    records.append(("scenario", str(sc.get("id") or ""), sc, {"container": "domain_list", "domain_id": did, "key": "scenarios", "index": idx}))
    return records


def _find_record_by_id(
    model: dict[str, Any],
    object_id: str,
    *,
    kind: str | None = None,
    include_state_ownership: bool = True,
) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    for rkind, oid, obj, loc in _iter_model_records(model, include_state_ownership=include_state_ownership):
        if oid == object_id and (kind is None or rkind == kind):
            return rkind, obj, loc
    return None


def _resolve_delta_path(path_or_change_dir: Path | str, *, candidate_id: str | None = None) -> Path:
    base = Path(path_or_change_dir)
    if candidate_id is not None:
        safe_cid = _check_safe_token(candidate_id, "candidate_id")
        if base.suffix == ".json" and base.is_file():
            return ensure_within_root(base, base.parent)
        rel = f"model/{CANDIDATES_DIR_REL}/{safe_cid}.json"
        return ensure_within_root(rel, base)
    if base.suffix == ".json" and (base.is_file() or not base.is_dir()):
        return base.resolve(strict=False)
    rel = f"model/{DELTA_FILENAME}"
    return ensure_within_root(rel, base)


def save_delta(
    change_dir: Path | str,
    delta: dict[str, Any],
    *,
    candidate_id: str | None = None,
) -> Path:
    if not isinstance(delta, dict):
        raise DeltaError("delta must be a dict", errors=[_make_error("invalid_delta", "delta must be a dict")])
    root = Path(change_dir).resolve(strict=False)
    if candidate_id is not None:
        safe_cid = _check_safe_token(candidate_id, "candidate_id")
        target = ensure_within_root(f"model/{CANDIDATES_DIR_REL}/{safe_cid}.json", root)
    else:
        target = ensure_within_root(f"model/{DELTA_FILENAME}", root)
    payload = copy.deepcopy(delta)
    payload.setdefault("schema_version", DELTA_SCHEMA_VERSION)
    if candidate_id is not None and not payload.get("candidate_id"):
        payload["candidate_id"] = candidate_id
    _atomic_write_text(target, _json_dumps(payload))
    return target


def load_delta(
    path_or_change_dir: Path | str,
    *,
    candidate_id: str | None = None,
) -> dict[str, Any]:
    target = _resolve_delta_path(path_or_change_dir, candidate_id=candidate_id)
    if not target.is_file():
        raise FileNotFoundError(f"delta file not found: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DeltaError(
            f"invalid JSON in delta file {target}: {exc}",
            errors=[_make_error("invalid_json", str(exc), path=str(target))],
        ) from exc
    if not isinstance(data, dict):
        raise DeltaError(
            f"delta file must contain a JSON object: {target}",
            errors=[_make_error("invalid_delta", "delta must be a JSON object", path=str(target))],
        )
    return data


def _validate_delta_envelope(delta: dict[str, Any]) -> None:
    if not isinstance(delta, dict):
        raise DeltaError("delta must be a dict", errors=[_make_error("invalid_delta", "delta must be a dict")])
    if "schema_version" in delta:
        ver = delta["schema_version"]
        if type(ver) is not int or ver != DELTA_SCHEMA_VERSION:
            raise DeltaError(
                f"delta schema_version must be integer {DELTA_SCHEMA_VERSION}, got {ver!r}",
                errors=[_make_error("invalid_schema_version", f"unsupported delta schema_version: {ver!r}", field="schema_version")],
            )
    ops = delta.get("operations")
    if ops is None:
        return
    if not isinstance(ops, list):
        raise DeltaError(
            "delta.operations must be a list",
            errors=[_make_error("invalid_delta", "operations must be a list", field="operations")],
        )


def check_base_freshness(base_model: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    actual = compute_model_revision(base_model)
    expected = str((delta or {}).get("base_revision") or "").strip()
    if not expected:
        return {
            "fresh": True,
            "expected_revision": "",
            "actual_revision": actual,
            "reason": "delta does not declare base_revision",
        }
    if expected == actual:
        return {
            "fresh": True,
            "expected_revision": expected,
            "actual_revision": actual,
            "reason": "base_revision matches current model revision",
        }
    return {
        "fresh": False,
        "expected_revision": expected,
        "actual_revision": actual,
        "reason": f"stale base_revision: expected {expected}, actual {actual}",
    }


def _rewrite_message_list(
    steps: Any,
    old_id: str,
    new_id: str | None,
    *,
    remove_mode: bool = False,
) -> Any:
    if not isinstance(steps, list):
        return steps
    out: list[Any] = []
    for item in steps:
        if not isinstance(item, dict):
            out.append(item)
            continue
        if remove_mode:
            if any(item.get(k) == old_id for k in _MESSAGE_ACTOR_KEYS):
                continue
            item_copy = dict(item)
            if isinstance(item_copy.get("steps"), list):
                item_copy["steps"] = _rewrite_message_list(item_copy["steps"], old_id, None, remove_mode=True)
            out.append(item_copy)
        else:
            for k in _MESSAGE_ACTOR_KEYS:
                if item.get(k) == old_id and new_id is not None:
                    item[k] = new_id
            if isinstance(item.get("steps"), list):
                item["steps"] = _rewrite_message_list(item["steps"], old_id, new_id, remove_mode=False)
            out.append(item)
    return out


def _find_soft_dangling_refs(model: dict[str, Any], removed_ids: set[str]) -> list[dict[str, Any]]:
    if not removed_ids:
        return []
    errors: list[dict[str, Any]] = []
    for kind, oid, obj, _loc in _iter_model_records(model, include_state_ownership=True):
        participants = obj.get("participants")
        if isinstance(participants, list):
            for p in participants:
                if isinstance(p, str) and p in removed_ids:
                    errors.append(
                        _make_error(
                            "dangling_ref",
                            f"{oid}.participants references removed id: {p}",
                            object_id=oid,
                            field="participants",
                            ref=p,
                        )
                    )
        invariant_refs = obj.get("invariant_refs")
        if isinstance(invariant_refs, list):
            for ref in invariant_refs:
                if isinstance(ref, str) and ref in removed_ids:
                    errors.append(
                        _make_error(
                            "dangling_ref",
                            f"{oid}.invariant_refs references removed id: {ref}",
                            object_id=oid,
                            field="invariant_refs",
                            ref=ref,
                        )
                    )
        if kind == "mechanism":
            steps = obj.get("steps")
            if isinstance(steps, list):
                for step in steps:
                    if not isinstance(step, dict):
                        continue
                    actor = step.get("actor_component")
                    if isinstance(actor, str) and actor in removed_ids:
                        errors.append(
                            _make_error(
                                "dangling_ref",
                                f"{oid}.steps.actor_component references removed id: {actor}",
                                object_id=oid,
                                field="steps.actor_component",
                                ref=actor,
                            )
                        )
        if kind == "scenario":
            step_groups = [
                ("shared_prefix", obj.get("shared_prefix")),
                ("shared_suffix", obj.get("shared_suffix")),
                ("exception_paths", obj.get("exception_paths")),
            ]
            fork = obj.get("fork")
            if isinstance(fork, dict):
                step_groups.append(("fork.branch_before", fork.get("branch_before")))
                step_groups.append(("fork.branch_after", fork.get("branch_after")))
            for field_name, steps in step_groups:
                if not isinstance(steps, list):
                    continue
                for step in steps:
                    if not isinstance(step, dict):
                        continue
                    for ak in _MESSAGE_ACTOR_KEYS:
                        val = step.get(ak)
                        if isinstance(val, str) and val in removed_ids:
                            errors.append(
                                _make_error(
                                    "dangling_ref",
                                    f"{oid}.{field_name}.{ak} references removed id: {val}",
                                    object_id=oid,
                                    field=f"{field_name}.{ak}",
                                    ref=val,
                                )
                            )
                    if isinstance(step.get("steps"), list):
                        for inner in step["steps"]:
                            if isinstance(inner, dict):
                                for ak in _MESSAGE_ACTOR_KEYS:
                                    val = inner.get(ak)
                                    if isinstance(val, str) and val in removed_ids:
                                        errors.append(
                                            _make_error(
                                                "dangling_ref",
                                                f"{oid}.{field_name}.steps.{ak} references removed id: {val}",
                                                object_id=oid,
                                                field=f"{field_name}.steps.{ak}",
                                                ref=val,
                                            )
                                        )
    arch = model.get("architecture") or {}
    for idx, edge in enumerate(arch.get("edges") or []):
        if isinstance(edge, dict) and str(edge.get("contract") or "") in removed_ids:
            ref = str(edge["contract"])
            errors.append(
                _make_error(
                    "dangling_ref",
                    f"architecture.edges[{idx}].contract references removed id: {ref}",
                    object_id=_edge_key(edge),
                    field="contract",
                    ref=ref,
                )
            )
    return errors


def _rewrite_all_refs(
    model: dict[str, Any],
    old_id: str,
    new_id: str | None,
    *,
    target_kind: str = "",
    remove_mode: bool = False,
) -> None:
    # topology_ref and spec_ref point to external mounted snapshots, not renamed model objects.
    scalar_field_kinds = {
        "domain": {"domain"},
        "owner_module": {"component"},
        "data_ref": {"data_object"},
        "diagram_ref": _FIRST_CLASS_KINDS,
    }
    list_field_kinds = {
        "components": {"component"},
        "participants": {"component"},
        "concepts": {"concept"},
        "mechanisms": {"mechanism"},
        "scenarios": {"scenario"},
        "contracts": {"constraint"},
        "invariant_refs": {"constraint"},
        "decisions": {"decision"},
        "evidence": {"evidence"},
        "depends_on": {"domain", "component", "capability", "data_object", "constraint", "decision"},
        "related": _FIRST_CLASS_KINDS,
        "relates_to": _FIRST_CLASS_KINDS,
    }

    for kind, _oid, obj, _loc in _iter_model_records(model, include_state_ownership=True):
        for field, allowed_kinds in scalar_field_kinds.items():
            if target_kind and target_kind not in allowed_kinds:
                continue
            if obj.get(field) == old_id:
                obj[field] = "" if remove_mode else new_id
        for field, allowed_kinds in list_field_kinds.items():
            if kind == "domain" and field in ("mechanisms", "scenarios"):
                continue
            if target_kind and target_kind not in allowed_kinds:
                continue
            vals = obj.get(field)
            if isinstance(vals, list):
                if remove_mode:
                    obj[field] = [x for x in vals if not (isinstance(x, str) and x == old_id)]
                else:
                    replaced = [
                        new_id if (isinstance(x, str) and x == old_id) else x
                        for x in vals
                        if new_id is not None or not (isinstance(x, str) and x == old_id)
                    ]
                    obj[field] = _dedupe_preserve_order(replaced)
        if kind == "state_ownership" and obj.get("derived_from") == old_id:
            if not target_kind or target_kind in ("state_ownership", "data_object", "component"):
                obj["derived_from"] = "-" if remove_mode else new_id
        if kind == "mechanism" and (not target_kind or target_kind == "component"):
            steps = obj.get("steps")
            if isinstance(steps, list):
                for step in steps:
                    if isinstance(step, dict) and step.get("actor_component") == old_id:
                        if remove_mode:
                            step["actor_component"] = ""
                        elif new_id is not None:
                            step["actor_component"] = new_id
        if kind == "scenario" and (not target_kind or target_kind == "component"):
            for fld in ("shared_prefix", "shared_suffix", "exception_paths"):
                if isinstance(obj.get(fld), list):
                    obj[fld] = _rewrite_message_list(obj[fld], old_id, new_id, remove_mode=remove_mode)
            fork = obj.get("fork")
            if isinstance(fork, dict):
                for bf in ("branch_before", "branch_after"):
                    if isinstance(fork.get(bf), list):
                        fork[bf] = _rewrite_message_list(fork[bf], old_id, new_id, remove_mode=remove_mode)

    arch = model.get("architecture") or {}
    for edge_key_name in ("edges", "forbidden_edges"):
        edges = arch.get(edge_key_name)
        if not isinstance(edges, list):
            continue
        if remove_mode:
            kept: list[dict[str, Any]] = []
            for edge in edges:
                if not isinstance(edge, dict):
                    continue
                if (not target_kind or target_kind == "component") and (edge.get("from") == old_id or edge.get("to") == old_id):
                    continue
                if (not target_kind or target_kind == "constraint") and edge.get("contract") == old_id:
                    edge["contract"] = ""
                kept.append(edge)
            arch[edge_key_name] = kept
        else:
            for edge in edges:
                if not isinstance(edge, dict):
                    continue
                if not target_kind or target_kind == "component":
                    for fld in ("from", "to"):
                        if edge.get(fld) == old_id and new_id is not None:
                            edge[fld] = new_id
                if (not target_kind or target_kind == "constraint") and edge.get("contract") == old_id and new_id is not None:
                    edge["contract"] = new_id

    if not target_kind or target_kind == "domain":
        scopes = (model.get("manifest") or {}).get("unknown_scopes")
        if isinstance(scopes, list):
            for sc in scopes:
                if isinstance(sc, dict) and sc.get("domain") == old_id:
                    if remove_mode:
                        sc.pop("domain", None)
                    elif new_id is not None:
                        sc["domain"] = new_id


def _deep_merge_dict(target: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(target.get(k), dict):
            _deep_merge_dict(target[k], v)
        else:
            target[k] = copy.deepcopy(v)
    return target


def _apply_modify_fields(target: dict[str, Any], op: dict[str, Any], object_id: str) -> None:
    deep_merge = bool(op.get("deep_merge", False))
    for source_name in ("patch", "set", "changes"):
        raw = op.get(source_name)
        if raw is None:
            continue
        if not isinstance(raw, dict):
            raise DeltaError(
                f"modify.{source_name} must be a dict for {object_id}",
                errors=[_make_error("invalid_value", f"{source_name} must be a dict", object_id=object_id, field=source_name)],
            )
        if "id" in raw and str(raw["id"]) != str(target.get("id", object_id)):
            raise DeltaError(
                f"modify cannot change id for {object_id}; use op='rename'",
                errors=[_make_error("invalid_modify_id", "use rename operation to change id", object_id=object_id, field="id")],
            )
        if "kind" in raw and str(raw["kind"]) != str(target.get("kind", "")):
            raise DeltaError(
                f"modify cannot change immutable field 'kind' for {object_id}",
                errors=[_make_error("immutable_field", "cannot modify field kind", object_id=object_id, field="kind")],
            )
        if deep_merge and source_name in ("patch", "changes"):
            _deep_merge_dict(target, raw)
        else:
            for k, v in raw.items():
                target[k] = copy.deepcopy(v)
    remove_fields = op.get("remove_fields")
    if remove_fields is not None:
        if not isinstance(remove_fields, list):
            raise DeltaError(
                f"modify.remove_fields must be a list for {object_id}",
                errors=[_make_error("invalid_value", "remove_fields must be a list", object_id=object_id, field="remove_fields")],
            )
        for fld in remove_fields:
            fname = str(fld)
            if fname in ("id", "kind"):
                raise DeltaError(
                    f"modify cannot remove immutable field '{fname}' on {object_id}",
                    errors=[_make_error("immutable_field", f"cannot remove field {fname}", object_id=object_id, field=fname)],
                )
            target.pop(fname, None)


def _apply_delta_internal(
    base_model: dict[str, Any],
    delta: dict[str, Any] | str | Path,
    *,
    root: Path | str | None = None,
    strict_base_revision: bool = True,
    validate: bool = True,
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    delta_dict = load_delta(delta) if isinstance(delta, (str, Path)) else copy.deepcopy(delta)
    _validate_delta_envelope(delta_dict)

    freshness = check_base_freshness(base_model, delta_dict)
    if strict_base_revision and not freshness["fresh"]:
        raise StaleBaseRevisionError(
            freshness["reason"],
            expected_revision=freshness["expected_revision"],
            actual_revision=freshness["actual_revision"],
        )

    candidate = copy.deepcopy(base_model)
    _ensure_model_skeleton(candidate)
    base_ids = _collect_all_ids(candidate)

    # Track rename mapping from baseline ID -> current candidate ID.
    origin_to_current: dict[str, str] = {}
    current_to_origin: dict[str, str] = {}
    removed_non_cascade_ids: set[str] = set()

    for idx, op in enumerate(delta_dict.get("operations") or []):
        if not isinstance(op, dict):
            raise DeltaError(
                f"operation[{idx}] must be a dict",
                errors=[_make_error("invalid_op", f"operation[{idx}] must be a dict", field=f"operations[{idx}]")],
            )
        op_name = str(op.get("op") or "").strip()

        if op_name == "add":
            kind = str(op.get("kind") or "").strip()
            if kind not in _ALL_ADD_KINDS:
                raise DeltaError(
                    f"operation[{idx}] invalid add kind: {kind!r}",
                    errors=[_make_error("invalid_kind", f"unsupported add kind: {kind!r}", field=f"operations[{idx}].kind")],
                )
            raw_obj = op.get("object")
            if raw_obj is None:
                raw_obj = op.get("value")
            if raw_obj is None:
                raw_obj = op.get("data")

            if kind == "unknown_scope":
                norm = _normalize_unknown_scopes([raw_obj])[0]
                existing_scopes = {
                    (s.get("scope") if isinstance(s, dict) else str(s))
                    for s in candidate["manifest"]["unknown_scopes"]
                }
                if norm["scope"] in existing_scopes:
                    raise DeltaError(
                        f"duplicate unknown_scope: {norm['scope']}",
                        errors=[_make_error("duplicate_scope", f"unknown_scope already exists: {norm['scope']}", object_id=norm["scope"])],
                    )
                candidate["manifest"]["unknown_scopes"].append(norm)
                continue

            if not isinstance(raw_obj, dict):
                raise DeltaError(
                    f"operation[{idx}] add object must be a dict",
                    errors=[_make_error("invalid_value", "add object must be a dict", field=f"operations[{idx}].object")],
                )
            obj = copy.deepcopy(raw_obj)

            if kind in ("edge", "forbidden_edge"):
                src = str(obj.get("from") or "").strip()
                dst = str(obj.get("to") or "").strip()
                if not src or not dst:
                    raise DeltaError(
                        f"operation[{idx}] {kind} requires non-empty 'from' and 'to'",
                        errors=[_make_error("missing_field", f"{kind} requires from and to", field=f"operations[{idx}].object")],
                    )
                is_forbid = kind == "forbidden_edge"
                list_key = "forbidden_edges" if is_forbid else "edges"
                ekey = _edge_key(obj, forbidden=is_forbid)
                existing_keys = {_edge_key(e, forbidden=is_forbid) for e in candidate["architecture"][list_key] if isinstance(e, dict)}
                if ekey in existing_keys:
                    raise DeltaError(
                        f"duplicate {kind}: {ekey}",
                        errors=[_make_error("duplicate_edge", f"{kind} already exists: {ekey}", object_id=ekey)],
                    )
                candidate["architecture"][list_key].append(obj)
                continue

            oid = str(obj.get("id") or op.get("id") or "").strip()
            if not oid:
                raise DeltaError(
                    f"operation[{idx}] add {kind} requires non-empty id",
                    errors=[_make_error("missing_field", f"add {kind} missing id", field=f"operations[{idx}].object.id")],
                )
            if oid in _collect_all_ids(candidate):
                raise DeltaError(
                    f"duplicate id '{oid}' in add {kind}",
                    errors=[_make_error("duplicate_id", f"id already exists: {oid}", object_id=oid, field="id")],
                )
            obj["id"] = oid
            obj.setdefault("kind", kind)
            if kind == "state_ownership":
                candidate["architecture"]["state_ownership"].append(obj)
            elif kind == "domain":
                _check_safe_token(oid, "domain id")
                obj.setdefault("mechanisms", [])
                obj.setdefault("scenarios", [])
                candidate["domains"][oid] = obj
            elif kind in ("mechanism", "scenario"):
                dom_id = str(obj.get("domain") or op.get("domain") or "").strip()
                if not dom_id or dom_id not in candidate["domains"]:
                    raise DeltaError(
                        f"{kind} '{oid}' references missing domain: {dom_id!r}",
                        errors=[_make_error("missing_domain", f"domain not found: {dom_id!r}", object_id=oid, field="domain", ref=dom_id)],
                    )
                obj["domain"] = dom_id
                list_key = "mechanisms" if kind == "mechanism" else "scenarios"
                candidate["domains"][dom_id].setdefault(list_key, []).append(obj)
            elif kind == "component":
                candidate["architecture"]["components"].append(obj)
            else:
                if kind == "decision":
                    _check_safe_token(oid, "decision id")
                candidate[_TOP_LEVEL_LIST_BY_KIND[kind]].append(obj)
            removed_non_cascade_ids.discard(oid)

        elif op_name == "modify":
            kind = str(op.get("kind") or "").strip() or None
            target_id = str(op.get("id") or "").strip()
            if kind in ("edge", "forbidden_edge"):
                is_forbid = kind == "forbidden_edge"
                list_key = "forbidden_edges" if is_forbid else "edges"
                match = op.get("match")
                if not match and op.get("from") and op.get("to"):
                    match = {"from": op["from"], "to": op["to"]}
                    if "contract" in op:
                        match["contract"] = op["contract"]
                found_edge = None
                for edge in candidate["architecture"][list_key]:
                    if isinstance(edge, dict) and _edge_matches(edge, target_id=target_id, match=match, forbidden=is_forbid):
                        found_edge = edge
                        break
                if found_edge is None:
                    raise DeltaError(
                        f"{kind} not found for modify: {target_id or match}",
                        errors=[_make_error("object_not_found", f"{kind} not found", object_id=target_id or str(match))],
                    )
                _apply_modify_fields(found_edge, op, target_id or _edge_key(found_edge, forbidden=is_forbid))
                continue

            if kind == "unknown_scope":
                scope_key = str(op.get("scope") or target_id).strip()
                scopes = candidate["manifest"]["unknown_scopes"]
                found_idx = None
                for si, sc in enumerate(scopes):
                    sc_val = sc.get("scope") if isinstance(sc, dict) else str(sc)
                    if sc_val == scope_key:
                        found_idx = si
                        break
                if found_idx is None:
                    raise DeltaError(
                        f"unknown_scope not found: {scope_key}",
                        errors=[_make_error("object_not_found", f"unknown_scope not found: {scope_key}", object_id=scope_key)],
                    )
                if isinstance(scopes[found_idx], str):
                    scopes[found_idx] = {"scope": scopes[found_idx], "reason": ""}
                _apply_modify_fields(scopes[found_idx], op, scope_key)
                continue

            if not target_id:
                raise DeltaError(
                    f"operation[{idx}] modify requires id",
                    errors=[_make_error("missing_field", "modify requires id", field=f"operations[{idx}].id")],
                )
            rec = _find_record_by_id(candidate, target_id, kind=kind, include_state_ownership=True)
            if rec is None:
                raise DeltaError(
                    f"object not found for modify: {target_id}",
                    errors=[_make_error("object_not_found", f"object not found: {target_id}", object_id=target_id)],
                )
            rkind, obj, loc = rec
            old_domain = str(obj.get("domain") or "") if rkind in ("mechanism", "scenario") else ""
            _apply_modify_fields(obj, op, target_id)
            if rkind in ("mechanism", "scenario"):
                new_domain = str(obj.get("domain") or "").strip()
                if new_domain and new_domain != old_domain:
                    if new_domain not in candidate["domains"]:
                        raise DeltaError(
                            f"target domain not found for {target_id}: {new_domain}",
                            errors=[_make_error("missing_domain", f"domain not found: {new_domain}", object_id=target_id, field="domain", ref=new_domain)],
                        )
                    src_list = candidate["domains"][loc["domain_id"]][loc["key"]]
                    del src_list[loc["index"]]
                    candidate["domains"][new_domain].setdefault(loc["key"], []).append(obj)

        elif op_name == "rename":
            old_id = str(op.get("id") or "").strip()
            new_id = str(op.get("new_id") or "").strip()
            new_name = op.get("new_name")
            update_refs = bool(op.get("update_refs", True))
            if not old_id or not new_id:
                raise DeltaError(
                    f"operation[{idx}] rename requires id and new_id",
                    errors=[_make_error("missing_field", "rename requires id and new_id", field=f"operations[{idx}]")],
                )
            rec = _find_record_by_id(candidate, old_id, kind=op.get("kind"), include_state_ownership=True)
            if rec is None:
                raise DeltaError(
                    f"object not found for rename: {old_id}",
                    errors=[_make_error("object_not_found", f"object not found: {old_id}", object_id=old_id)],
                )
            rkind, obj, loc = rec
            if new_id != old_id:
                if new_id in _collect_all_ids(candidate):
                    raise DeltaError(
                        f"cannot rename '{old_id}' to existing id '{new_id}'",
                        errors=[_make_error("duplicate_id", f"target new_id already exists: {new_id}", object_id=old_id, field="new_id", ref=new_id)],
                    )
                if rkind == "domain":
                    _check_safe_token(new_id, "domain id")
                elif rkind == "decision":
                    _check_safe_token(new_id, "decision id")
                obj["id"] = new_id
                if rkind == "domain":
                    rebuilt_domains: dict[str, Any] = {}
                    for dk, dv in candidate["domains"].items():
                        rebuilt_domains[new_id if dk == old_id else dk] = dv
                    candidate["domains"] = rebuilt_domains
                    for sub_key in ("mechanisms", "scenarios"):
                        for sub_obj in obj.get(sub_key) or []:
                            if isinstance(sub_obj, dict) and sub_obj.get("domain") == old_id:
                                sub_obj["domain"] = new_id
                if update_refs:
                    _rewrite_all_refs(candidate, old_id, new_id, target_kind=rkind, remove_mode=False)

                origin = current_to_origin.pop(old_id, old_id)
                if origin in base_ids:
                    if origin == new_id:
                        origin_to_current.pop(origin, None)
                    else:
                        origin_to_current[origin] = new_id
                        current_to_origin[new_id] = origin

            if new_name is not None and str(new_name).strip():
                name_field = _NAME_FIELD_BY_KIND.get(rkind, "title")
                obj[name_field] = str(new_name)

        elif op_name == "remove":
            kind = str(op.get("kind") or "").strip() or None
            target_id = str(op.get("id") or "").strip()
            cascade_refs = bool(op.get("cascade_refs", False))

            if kind in ("edge", "forbidden_edge"):
                is_forbid = kind == "forbidden_edge"
                list_key = "forbidden_edges" if is_forbid else "edges"
                match = op.get("match")
                if not match and op.get("from") and op.get("to"):
                    match = {"from": op["from"], "to": op["to"]}
                    if "contract" in op:
                        match["contract"] = op["contract"]
                edges = candidate["architecture"][list_key]
                remove_idx = None
                for ei, edge in enumerate(edges):
                    if isinstance(edge, dict) and _edge_matches(edge, target_id=target_id, match=match, forbidden=is_forbid):
                        remove_idx = ei
                        break
                if remove_idx is None:
                    raise DeltaError(
                        f"{kind} not found for remove: {target_id or match}",
                        errors=[_make_error("object_not_found", f"{kind} not found", object_id=target_id or str(match))],
                    )
                del edges[remove_idx]
                continue

            if kind == "unknown_scope":
                scope_key = str(op.get("scope") or target_id).strip()
                scopes = candidate["manifest"]["unknown_scopes"]
                new_scopes = [
                    sc for sc in scopes
                    if (sc.get("scope") if isinstance(sc, dict) else str(sc)) != scope_key
                ]
                if len(new_scopes) == len(scopes):
                    raise DeltaError(
                        f"unknown_scope not found: {scope_key}",
                        errors=[_make_error("object_not_found", f"unknown_scope not found: {scope_key}", object_id=scope_key)],
                    )
                candidate["manifest"]["unknown_scopes"] = new_scopes
                continue

            if not target_id:
                raise DeltaError(
                    f"operation[{idx}] remove requires id",
                    errors=[_make_error("missing_field", "remove requires id", field=f"operations[{idx}].id")],
                )
            rec = _find_record_by_id(candidate, target_id, kind=kind, include_state_ownership=True)
            if rec is None:
                raise DeltaError(
                    f"object not found for remove: {target_id}",
                    errors=[_make_error("object_not_found", f"object not found: {target_id}", object_id=target_id)],
                )
            rkind, obj, loc = rec
            removed_ids = {target_id}
            if rkind == "domain":
                for sub_key in ("mechanisms", "scenarios"):
                    for sub_obj in obj.get(sub_key) or []:
                        if isinstance(sub_obj, dict) and sub_obj.get("id"):
                            removed_ids.add(str(sub_obj["id"]))
                del candidate["domains"][loc["domain_id"]]
            elif loc["container"] == "top_list":
                del candidate[loc["key"]][loc["index"]]
            elif loc["container"] == "arch_list":
                del candidate["architecture"][loc["key"]][loc["index"]]
            elif loc["container"] == "domain_list":
                del candidate["domains"][loc["domain_id"]][loc["key"]][loc["index"]]

            for rid in removed_ids:
                origin = current_to_origin.pop(rid, rid)
                origin_to_current.pop(origin, None)
                if cascade_refs:
                    rid_kind = rkind if rid == target_id else ""
                    _rewrite_all_refs(candidate, rid, None, target_kind=rid_kind, remove_mode=True)
                else:
                    removed_non_cascade_ids.add(rid)

        elif op_name == "set_overview":
            mode = str(op.get("mode") or "merge").strip()
            value = op.get("value")
            if value is None:
                value = op.get("overview")
            if not isinstance(value, dict):
                raise DeltaError(
                    f"operation[{idx}] set_overview requires a dict value",
                    errors=[_make_error("invalid_value", "set_overview value must be a dict", field=f"operations[{idx}].value")],
                )
            if mode == "replace":
                candidate["overview"] = copy.deepcopy(value)
            elif mode == "merge":
                _deep_merge_dict(candidate["overview"], value)
            else:
                raise DeltaError(
                    f"operation[{idx}] invalid set_overview mode: {mode!r}",
                    errors=[_make_error("invalid_value", f"invalid mode: {mode!r}", field=f"operations[{idx}].mode")],
                )

        elif op_name == "set_unknown_scopes":
            raw_scopes = op["unknown_scopes"] if "unknown_scopes" in op else op.get("value")
            candidate["manifest"]["unknown_scopes"] = _normalize_unknown_scopes(raw_scopes)

        else:
            raise DeltaError(
                f"operation[{idx}] unsupported op: {op_name!r}",
                errors=[_make_error("invalid_op", f"unsupported op: {op_name!r}", field=f"operations[{idx}].op")],
            )

    _sync_manifest_state(candidate, root=root)
    if validate:
        report = validate_model(candidate, root=root)
        extra_errors = _find_soft_dangling_refs(candidate, removed_non_cascade_ids)
        if extra_errors:
            report["errors"].extend(extra_errors)
            report["ok"] = False
            report["summary"]["error_count"] = len(report["errors"])
        if not report["ok"]:
            summary = "; ".join(f"{e.get('code')}: {e.get('message')}" for e in report["errors"][:5])
            raise ModelValidationError(f"candidate model validation failed: {summary}", errors=report["errors"])
    return candidate, dict(sorted(origin_to_current.items())), freshness


def apply_delta(
    base_model: dict[str, Any],
    delta: dict[str, Any] | str | Path,
    *,
    root: Path | str | None = None,
    strict_base_revision: bool = True,
    validate: bool = True,
) -> dict[str, Any]:
    candidate, _rename_map, _freshness = _apply_delta_internal(
        base_model,
        delta,
        root=root,
        strict_base_revision=strict_base_revision,
        validate=validate,
    )
    return candidate


def _diff_fields(before: dict[str, Any], after: dict[str, Any], *, ignore_keys: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    b = _strip_volatile(before)
    a = _strip_volatile(after)
    all_keys = sorted((set(b.keys()) | set(a.keys())) - set(ignore_keys))
    changes: list[dict[str, Any]] = []
    for key in all_keys:
        in_b = key in b
        in_a = key in a
        val_b = b.get(key) if in_b else None
        val_a = a.get(key) if in_a else None
        if in_b != in_a or _canonical_json(val_b) != _canonical_json(val_a):
            changes.append({"field": key, "before": val_b, "after": val_a})
    return changes


def _component_impl_projection(comp: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": comp.get("id", ""),
        "kind": "component_impl",
        "path_prefix": comp.get("path_prefix", ""),
        "source_files": list(comp.get("source_files") or []),
        "ports": copy.deepcopy(comp.get("ports") or []),
        "topology_ref": comp.get("topology_ref", ""),
        "evidence": list(comp.get("evidence") or []),
    }


def _extract_dimension_maps(model: dict[str, Any]) -> dict[str, dict[str, tuple[str, dict[str, Any]]]]:
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}

    caps: dict[str, tuple[str, dict[str, Any]]] = {}
    for obj in model.get("capabilities") or []:
        if isinstance(obj, dict) and obj.get("id"):
            caps[str(obj["id"])] = ("capability", _strip_volatile(obj))
    for did in sorted(domains.keys()):
        dobj = domains[did]
        if isinstance(dobj, dict):
            summary_dom = {k: v for k, v in dobj.items() if k not in ("mechanisms", "scenarios")}
            caps[str(dobj.get("id") or did)] = ("domain", _strip_volatile(summary_dom))

    structure: dict[str, tuple[str, dict[str, Any]]] = {}
    impl: dict[str, tuple[str, dict[str, Any]]] = {}
    for comp in arch.get("components") or []:
        if isinstance(comp, dict) and comp.get("id"):
            cid = str(comp["id"])
            structure[cid] = ("component", _strip_volatile(comp))
            impl[f"impl:{cid}"] = ("component_impl", _strip_volatile(_component_impl_projection(comp)))
    for edge in arch.get("edges") or []:
        if isinstance(edge, dict):
            structure[_edge_key(edge, forbidden=False)] = ("edge", _strip_volatile(edge))
    for fedge in arch.get("forbidden_edges") or []:
        if isinstance(fedge, dict):
            structure[_edge_key(fedge, forbidden=True)] = ("forbidden_edge", _strip_volatile(fedge))
    for st in arch.get("state_ownership") or []:
        if isinstance(st, dict) and st.get("id"):
            structure[str(st["id"])] = ("state_ownership", _strip_volatile(st))

    data: dict[str, tuple[str, dict[str, Any]]] = {}
    for obj in model.get("data_model") or []:
        if isinstance(obj, dict) and obj.get("id"):
            data[str(obj["id"])] = ("data_object", _strip_volatile(obj))
    for obj in model.get("concepts") or []:
        if isinstance(obj, dict) and obj.get("id"):
            data[str(obj["id"])] = ("concept", _strip_volatile(obj))

    mechanisms: dict[str, tuple[str, dict[str, Any]]] = {}
    behavior: dict[str, tuple[str, dict[str, Any]]] = {}
    for did in sorted(domains.keys()):
        dobj = domains[did]
        if not isinstance(dobj, dict):
            continue
        for mech in dobj.get("mechanisms") or []:
            if isinstance(mech, dict) and mech.get("id"):
                mechanisms[str(mech["id"])] = ("mechanism", _strip_volatile(mech))
        for sc in dobj.get("scenarios") or []:
            if isinstance(sc, dict) and sc.get("id"):
                behavior[str(sc["id"])] = ("scenario", _strip_volatile(sc))

    constraints: dict[str, tuple[str, dict[str, Any]]] = {}
    for obj in model.get("constraints") or []:
        if isinstance(obj, dict) and obj.get("id"):
            constraints[str(obj["id"])] = ("constraint", _strip_volatile(obj))
    for obj in model.get("decisions") or []:
        if isinstance(obj, dict) and obj.get("id"):
            constraints[str(obj["id"])] = ("decision", _strip_volatile(obj))
    for spec in model.get("specs") or []:
        if isinstance(spec, dict) and spec.get("id"):
            constraints[str(spec["id"])] = ("spec", _strip_volatile(spec))

    for ev in model.get("evidence") or []:
        if isinstance(ev, dict) and ev.get("id"):
            impl[str(ev["id"])] = ("evidence", _strip_volatile(ev))
    topo = model.get("topology")
    if isinstance(topo, dict) and topo:
        impl["topology"] = ("topology", _strip_volatile(topo))

    return {
        "capabilities": caps,
        "structure": structure,
        "data": data,
        "mechanisms": mechanisms,
        "behavior": behavior,
        "constraints": constraints,
        "implementation": impl,
    }


def _expand_rename_map_for_edges(
    base_structure: dict[str, tuple[str, dict[str, Any]]],
    target_structure: dict[str, tuple[str, dict[str, Any]]],
    rename_map: dict[str, str],
) -> dict[str, str]:
    expanded = dict(rename_map)
    for old_key, (old_kind, old_obj) in sorted(base_structure.items()):
        if old_kind not in ("edge", "forbidden_edge") or old_key in target_structure:
            continue
        is_forbid = old_kind == "forbidden_edge"
        mapped = copy.deepcopy(old_obj)
        changed = False
        for fld in ("from", "to", "contract"):
            val = str(mapped.get(fld) or "")
            if val in rename_map:
                mapped[fld] = rename_map[val]
                changed = True
        if changed:
            new_key = _edge_key(mapped, forbidden=is_forbid)
            if new_key != old_key and new_key in target_structure and new_key not in base_structure:
                expanded[old_key] = new_key
    return expanded


def _expand_rename_map_for_impl(rename_map: dict[str, str]) -> dict[str, str]:
    expanded = dict(rename_map)
    for old_id, new_id in rename_map.items():
        if not old_id.startswith("impl:") and not new_id.startswith("impl:"):
            expanded[f"impl:{old_id}"] = f"impl:{new_id}"
    return expanded


def _diff_dimension(
    base_map: dict[str, tuple[str, dict[str, Any]]],
    target_map: dict[str, tuple[str, dict[str, Any]]],
    rename_map: dict[str, str],
) -> tuple[dict[str, Any], set[str]]:
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    renamed: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    unchanged_ids: list[str] = []
    changed_ids: set[str] = set()

    matched_base: set[str] = set()
    matched_target: set[str] = set()

    for old_id in sorted(base_map.keys()):
        new_id = rename_map.get(old_id)
        if new_id and new_id != old_id and new_id in target_map:
            old_kind, old_obj = base_map[old_id]
            new_kind, new_obj = target_map[new_id]
            if old_kind == new_kind:
                matched_base.add(old_id)
                matched_target.add(new_id)
                changes = _diff_fields(old_obj, new_obj, ignore_keys=frozenset({"id"}))
                disp_old = old_id[5:] if old_id.startswith("impl:") else old_id
                disp_new = new_id[5:] if new_id.startswith("impl:") else new_id
                renamed.append({
                    "old_id": disp_old,
                    "new_id": disp_new,
                    "kind": old_kind,
                    "changes": changes,
                })
                changed_ids.add(disp_old)
                changed_ids.add(disp_new)

    for oid in sorted(base_map.keys()):
        if oid in matched_base:
            continue
        disp_id = oid[5:] if oid.startswith("impl:") else oid
        if oid not in target_map:
            kind, obj = base_map[oid]
            removed.append({"id": disp_id, "kind": kind, "object": obj})
            changed_ids.add(disp_id)
        else:
            b_kind, b_obj = base_map[oid]
            t_kind, t_obj = target_map[oid]
            changes = _diff_fields(b_obj, t_obj)
            if changes or b_kind != t_kind:
                modified.append({"id": disp_id, "kind": t_kind, "changes": changes})
                changed_ids.add(disp_id)
            else:
                unchanged_ids.append(disp_id)

    for oid in sorted(target_map.keys()):
        if oid in matched_target or oid in base_map:
            continue
        disp_id = oid[5:] if oid.startswith("impl:") else oid
        kind, obj = target_map[oid]
        added.append({"id": disp_id, "kind": kind, "object": obj})
        changed_ids.add(disp_id)

    unchanged_ids = sorted(set(unchanged_ids))
    return {
        "added": added,
        "modified": modified,
        "renamed": renamed,
        "removed": removed,
        "unchanged_ids": unchanged_ids,
    }, changed_ids


def diff_models(
    base_model: dict[str, Any],
    target_model: dict[str, Any],
    *,
    rename_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    effective_renames = {
        str(k): str(v)
        for k, v in (rename_map or {}).items()
        if str(k).strip() and str(v).strip() and str(k) != str(v)
    }
    base_rev = compute_model_revision(base_model)
    target_rev = compute_model_revision(target_model)
    base_dims = _extract_dimension_maps(base_model)
    target_dims = _extract_dimension_maps(target_model)

    dimensions: dict[str, dict[str, Any]] = {}
    all_changed_ids: set[str] = set()
    by_dimension: dict[str, dict[str, int]] = {}
    total_added = 0
    total_modified = 0
    total_renamed = 0
    total_removed = 0
    unchanged_union: set[str] = set()

    for dim in DIFF_DIMENSIONS:
        dim_renames = effective_renames
        if dim == "structure":
            dim_renames = _expand_rename_map_for_edges(base_dims[dim], target_dims[dim], effective_renames)
        elif dim == "implementation":
            dim_renames = _expand_rename_map_for_impl(effective_renames)
        dim_diff, dim_changed = _diff_dimension(base_dims[dim], target_dims[dim], dim_renames)
        dimensions[dim] = dim_diff
        all_changed_ids.update(dim_changed)
        unchanged_union.update(dim_diff["unchanged_ids"])
        counts = {
            "added": len(dim_diff["added"]),
            "modified": len(dim_diff["modified"]),
            "renamed": len(dim_diff["renamed"]),
            "removed": len(dim_diff["removed"]),
            "unchanged": len(dim_diff["unchanged_ids"]),
        }
        by_dimension[dim] = counts
        total_added += counts["added"]
        total_modified += counts["modified"]
        total_renamed += counts["renamed"]
        total_removed += counts["removed"]

    semantic_changed = (
        base_rev != target_rev
        or (total_added + total_modified + total_renamed + total_removed) > 0
    )
    return {
        "base_revision": base_rev,
        "target_revision": target_rev,
        "semantic_changed": semantic_changed,
        "rename_map": dict(sorted(effective_renames.items())),
        "changed_ids": sorted(all_changed_ids),
        "dimensions": dimensions,
        "summary": {
            "total_added": total_added,
            "total_modified": total_modified,
            "total_renamed": total_renamed,
            "total_removed": total_removed,
            "total_unchanged": len(unchanged_union - all_changed_ids),
            "by_dimension": by_dimension,
        },
    }


def _build_reverse_graph(models: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    by_id: dict[str, dict[str, Any]] = {}
    rev: dict[str, set[str]] = {}

    def add_dep(dependent: str, dependency: str) -> None:
        if not dependent or not dependency or dependent == dependency:
            return
        rev.setdefault(dependency, set()).add(dependent)

    for mdl in models:
        idx = index_model(mdl)
        for oid, obj in idx["by_id"].items():
            by_id.setdefault(oid, obj)
        for target, entries in idx["reverse_refs"].items():
            for rel in entries:
                add_dep(rel["from_id"], target)

        arch = mdl.get("architecture") or {}
        if isinstance(arch, dict):
            for st in arch.get("state_ownership") or []:
                if not isinstance(st, dict) or not st.get("id"):
                    continue
                sid = str(st["id"])
                by_id.setdefault(sid, st)
                owner = str(st.get("owner_module") or "").strip()
                dref = str(st.get("data_ref") or "").strip()
                if owner and owner != "-":
                    add_dep(sid, owner)
                if dref and dref != "-":
                    add_dep(sid, dref)
            for edge in arch.get("edges") or []:
                if not isinstance(edge, dict):
                    continue
                src = str(edge.get("from") or "").strip()
                dst = str(edge.get("to") or "").strip()
                contract = str(edge.get("contract") or "").strip()
                ekey = _edge_key(edge, forbidden=False)
                if src and dst:
                    add_dep(src, dst)
                    add_dep(src, ekey)
                if src and contract:
                    add_dep(src, contract)

        for dobj in (mdl.get("domains") or {}).values():
            if not isinstance(dobj, dict):
                continue
            for sub_key in ("mechanisms", "scenarios"):
                for item in dobj.get(sub_key) or []:
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    item_id = str(item["id"])
                    for p in item.get("participants") or []:
                        if isinstance(p, str) and p in by_id:
                            add_dep(item_id, p)
                    if sub_key == "mechanisms":
                        for step in item.get("steps") or []:
                            if isinstance(step, dict):
                                actor = str(step.get("actor_component") or "").strip()
                                if actor and actor in by_id:
                                    add_dep(item_id, actor)
                        for iref in item.get("invariant_refs") or []:
                            if isinstance(iref, str) and iref in by_id:
                                add_dep(item_id, iref)
    return by_id, rev


def compute_impact_closure(
    model: dict[str, Any],
    changed_ids: list[str] | set[str],
    *,
    target_model: dict[str, Any] | None = None,
) -> dict[str, Any]:
    models = [model] + ([target_model] if target_model is not None else [])
    by_id, rev_graph = _build_reverse_graph(models)
    seed_list = sorted({str(x).strip() for x in changed_ids if str(x).strip()})
    seed_set = set(seed_list)

    paths: dict[str, list[str]] = {sid: [sid] for sid in seed_list}
    depth: dict[str, int] = {sid: 0 for sid in seed_list}
    frontier: list[str] = list(seed_list)

    while frontier:
        cur = frontier.pop(0)
        neighbors = sorted(rev_graph.get(cur, set()))
        for nxt in neighbors:
            if nxt not in paths:
                paths[nxt] = paths[cur] + [nxt]
                depth[nxt] = depth[cur] + 1
                frontier.append(nxt)

    # Report only modeled objects (excluding synthetic edge: keys unless explicitly seeded).
    direct = sorted(
        oid for oid, d in depth.items()
        if d == 1 and oid not in seed_set and oid in by_id
    )
    transitive = sorted(
        oid for oid, d in depth.items()
        if d >= 2 and oid not in seed_set and oid in by_id
    )
    impacted = sorted(set(direct) | set(transitive))

    impacted_by_kind: dict[str, list[str]] = {}
    for oid in impacted:
        kind = str((by_id.get(oid) or {}).get("kind") or "unknown")
        impacted_by_kind.setdefault(kind, []).append(oid)
    impacted_by_kind = {k: sorted(v) for k, v in sorted(impacted_by_kind.items())}

    stale_evidence_ids: set[str] = set()
    for oid in seed_set | set(impacted):
        obj = by_id.get(oid)
        if isinstance(obj, dict) and obj.get("kind") == "evidence":
            if oid in seed_set or obj.get("status") in ("stale", "missing"):
                stale_evidence_ids.add(oid)

    all_ids = set(by_id.keys())
    unaffected = sorted(all_ids - seed_set - set(impacted))
    return {
        "seed_ids": seed_list,
        "impacted_ids": impacted,
        "direct_impacted_ids": direct,
        "transitive_impacted_ids": transitive,
        "impacted_by_kind": impacted_by_kind,
        "paths": {k: paths[k] for k in sorted(paths.keys()) if k in seed_set or k in by_id},
        "unaffected_ids": unaffected,
        "stale_evidence_ids": sorted(stale_evidence_ids),
    }


def _summarize_delta_ops(delta: dict[str, Any]) -> dict[str, Any]:
    adds: dict[str, dict[str, Any]] = {}
    modifies: dict[str, dict[str, Any]] = {}
    removes: dict[str, dict[str, Any]] = {}
    renames_from: dict[str, str] = {}
    renames_to: dict[str, str] = {}
    edge_ops: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    forbidden_adds: set[tuple[str, str]] = set()
    normal_edge_adds: set[tuple[str, str]] = set()
    overview_fields: set[str] = set()
    overview_values: dict[str, Any] = {}
    overview_replaced = False
    unknown_scopes_touched = False
    unknown_scopes_value: Any = None

    for op in (delta or {}).get("operations") or []:
        if not isinstance(op, dict):
            continue
        op_name = str(op.get("op") or "").strip()
        kind = str(op.get("kind") or "").strip()

        if op_name == "add":
            raw = op.get("object") if op.get("object") is not None else (op.get("value") if op.get("value") is not None else op.get("data"))
            if kind in ("edge", "forbidden_edge") and isinstance(raw, dict):
                is_forbid = kind == "forbidden_edge"
                ekey = _edge_key(raw, forbidden=is_forbid)
                edge_ops.setdefault(ekey, []).append(("add", raw))
                pair = (str(raw.get("from") or ""), str(raw.get("to") or ""))
                if is_forbid:
                    forbidden_adds.add(pair)
                else:
                    normal_edge_adds.add(pair)
            elif kind == "unknown_scope":
                unknown_scopes_touched = True
            elif isinstance(raw, dict):
                oid = str(raw.get("id") or op.get("id") or "").strip()
                if oid:
                    adds[oid] = raw

        elif op_name == "modify":
            if kind in ("edge", "forbidden_edge"):
                is_forbid = kind == "forbidden_edge"
                ekey = str(op.get("id") or "").strip()
                if not ekey and isinstance(op.get("match"), dict):
                    ekey = _edge_key(op["match"], forbidden=is_forbid)
                elif not ekey and op.get("from") and op.get("to"):
                    ekey = _edge_key(op, forbidden=is_forbid)
                edge_ops.setdefault(ekey, []).append(("modify", op))
            elif kind == "unknown_scope":
                unknown_scopes_touched = True
            else:
                oid = str(op.get("id") or "").strip()
                if not oid:
                    continue
                entry = modifies.setdefault(oid, {"fields": set(), "values": {}, "remove_fields": set()})
                for src in ("patch", "set", "changes"):
                    raw = op.get(src)
                    if isinstance(raw, dict):
                        for k, v in raw.items():
                            entry["fields"].add(k)
                            entry["values"][k] = v
                for rf in op.get("remove_fields") or []:
                    rf_s = str(rf)
                    entry["fields"].add(rf_s)
                    entry["remove_fields"].add(rf_s)

        elif op_name == "remove":
            if kind in ("edge", "forbidden_edge"):
                is_forbid = kind == "forbidden_edge"
                ekey = str(op.get("id") or "").strip()
                if not ekey and isinstance(op.get("match"), dict):
                    ekey = _edge_key(op["match"], forbidden=is_forbid)
                elif not ekey and op.get("from") and op.get("to"):
                    ekey = _edge_key(op, forbidden=is_forbid)
                edge_ops.setdefault(ekey, []).append(("remove", op))
            elif kind == "unknown_scope":
                unknown_scopes_touched = True
            else:
                oid = str(op.get("id") or "").strip()
                if oid:
                    removes[oid] = op

        elif op_name == "rename":
            old_id = str(op.get("id") or "").strip()
            new_id = str(op.get("new_id") or "").strip()
            if old_id and new_id:
                renames_from[old_id] = new_id
                renames_to[new_id] = old_id

        elif op_name == "set_overview":
            mode = str(op.get("mode") or "merge")
            val = op.get("value") if op.get("value") is not None else op.get("overview")
            if mode == "replace":
                overview_replaced = True
            if isinstance(val, dict):
                for k, v in val.items():
                    overview_fields.add(k)
                    overview_values[k] = v

        elif op_name == "set_unknown_scopes":
            unknown_scopes_touched = True
            unknown_scopes_value = op["unknown_scopes"] if "unknown_scopes" in op else op.get("value")

    return {
        "adds": adds,
        "modifies": modifies,
        "removes": removes,
        "renames_from": renames_from,
        "renames_to": renames_to,
        "edge_ops": edge_ops,
        "forbidden_adds": forbidden_adds,
        "normal_edge_adds": normal_edge_adds,
        "overview_fields": overview_fields,
        "overview_values": overview_values,
        "overview_replaced": overview_replaced,
        "unknown_scopes_touched": unknown_scopes_touched,
        "unknown_scopes_value": unknown_scopes_value,
    }


def _op_summary_fields(op: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for src in ("patch", "set", "changes"):
        raw = op.get(src)
        if isinstance(raw, dict):
            fields.update(raw)
    return fields


def detect_conflicts(
    base_model: dict[str, Any],
    delta_a: dict[str, Any],
    delta_b: dict[str, Any],
    *,
    current_model: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cand_a = str(delta_a.get("candidate_id") or "candidate_a")
    cand_b = str(delta_b.get("candidate_id") or "candidate_b")
    ref_model = current_model if current_model is not None else base_model
    ref_rev = compute_model_revision(ref_model)
    base_rev = compute_model_revision(base_model)

    conflicts: list[dict[str, Any]] = []
    stale_bases: list[dict[str, Any]] = []

    for label, dlt in ((cand_a, delta_a), (cand_b, delta_b)):
        freshness = check_base_freshness(ref_model, dlt)
        if not freshness["fresh"]:
            stale_entry = {"candidate": label, **freshness}
            stale_bases.append(stale_entry)
            conflicts.append({
                "code": "stale_base_revision",
                "severity": "conflict",
                "object_id": "",
                "candidate_a": label if label == cand_a else "",
                "candidate_b": label if label == cand_b else "",
                "fields": ["base_revision"],
                "detail": freshness["reason"],
            })

    sum_a = _summarize_delta_ops(delta_a)
    sum_b = _summarize_delta_ops(delta_b)

    if current_model is not None and ref_rev != base_rev:
        evolved = diff_models(base_model, current_model)
        evolved_ids = set(evolved["changed_ids"])
        for label, sm in ((cand_a, sum_a), (cand_b, sum_b)):
            touched = (
                set(sm["modifies"].keys())
                | set(sm["removes"].keys())
                | set(sm["renames_from"].keys())
                | set(sm["adds"].keys())
            )
            for oid in sorted(touched & evolved_ids):
                conflicts.append({
                    "code": "stale_base_revision",
                    "severity": "conflict",
                    "object_id": oid,
                    "candidate_a": label if label == cand_a else "",
                    "candidate_b": label if label == cand_b else "",
                    "fields": ["base_revision"],
                    "detail": f"{label} modifies '{oid}' which already evolved in current_model",
                })

    # 1. Duplicate add conflicts
    for oid in sorted(set(sum_a["adds"].keys()) & set(sum_b["adds"].keys())):
        same = _canonical_json(_strip_volatile(sum_a["adds"][oid])) == _canonical_json(_strip_volatile(sum_b["adds"][oid]))
        conflicts.append({
            "code": "duplicate_add_conflict",
            "severity": "conflict",
            "object_id": oid,
            "candidate_a": cand_a,
            "candidate_b": cand_b,
            "fields": sorted(set(sum_a["adds"][oid].keys()) | set(sum_b["adds"][oid].keys())),
            "detail": (
                f"both candidates add '{oid}' with identical content"
                if same else
                f"both candidates add '{oid}' with conflicting definitions"
            ),
        })

    # 2. Concurrent modify (distinguish overlapping vs disjoint fields)
    for oid in sorted(set(sum_a["modifies"].keys()) & set(sum_b["modifies"].keys())):
        ma = sum_a["modifies"][oid]
        mb = sum_b["modifies"][oid]
        overlap = sorted(ma["fields"] & mb["fields"])
        if overlap:
            differing: list[str] = []
            for fld in overlap:
                a_rem = fld in ma["remove_fields"]
                b_rem = fld in mb["remove_fields"]
                if a_rem != b_rem:
                    differing.append(fld)
                elif not a_rem and _canonical_json(ma["values"].get(fld)) != _canonical_json(mb["values"].get(fld)):
                    differing.append(fld)
            conflicts.append({
                "code": "concurrent_modify",
                "severity": "conflict" if differing else "warning",
                "overlap": True,
                "object_id": oid,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": overlap,
                "detail": (
                    f"both candidates modify overlapping fields {differing} on '{oid}' with different values"
                    if differing else
                    f"both candidates modify overlapping fields {overlap} on '{oid}' to identical values"
                ),
            })
        else:
            conflicts.append({
                "code": "concurrent_modify",
                "severity": "info",
                "overlap": False,
                "object_id": oid,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": sorted(ma["fields"] | mb["fields"]),
                "detail": (
                    f"both candidates modify disjoint fields on '{oid}' "
                    f"({cand_a}: {sorted(ma['fields'])}, {cand_b}: {sorted(mb['fields'])})"
                ),
            })

    # 3. Modify vs remove conflicts
    for oid in sorted(set(sum_a["modifies"].keys()) & set(sum_b["removes"].keys())):
        conflicts.append({
            "code": "modify_remove_conflict",
            "severity": "conflict",
            "object_id": oid,
            "candidate_a": cand_a,
            "candidate_b": cand_b,
            "fields": sorted(sum_a["modifies"][oid]["fields"]),
            "detail": f"{cand_a} modifies '{oid}' while {cand_b} removes it",
        })
    for oid in sorted(set(sum_b["modifies"].keys()) & set(sum_a["removes"].keys())):
        conflicts.append({
            "code": "modify_remove_conflict",
            "severity": "conflict",
            "object_id": oid,
            "candidate_a": cand_a,
            "candidate_b": cand_b,
            "fields": sorted(sum_b["modifies"][oid]["fields"]),
            "detail": f"{cand_a} removes '{oid}' while {cand_b} modifies it",
        })

    # 4. Rename conflicts
    for old_id in sorted(set(sum_a["renames_from"].keys()) & set(sum_b["renames_from"].keys())):
        new_a = sum_a["renames_from"][old_id]
        new_b = sum_b["renames_from"][old_id]
        if new_a != new_b:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": old_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["id"],
                "detail": f"'{old_id}' renamed to '{new_a}' by {cand_a} and '{new_b}' by {cand_b}",
            })
    for new_id in sorted(set(sum_a["renames_to"].keys()) & set(sum_b["renames_to"].keys())):
        old_a = sum_a["renames_to"][new_id]
        old_b = sum_b["renames_to"][new_id]
        if old_a != old_b:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": new_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["id"],
                "detail": f"both '{old_a}' ({cand_a}) and '{old_b}' ({cand_b}) rename to '{new_id}'",
            })
    for old_id, new_id in sorted(sum_a["renames_from"].items()):
        if old_id in sum_b["removes"]:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": old_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["id"],
                "detail": f"{cand_a} renames '{old_id}' to '{new_id}' while {cand_b} removes '{old_id}'",
            })
        elif old_id in sum_b["modifies"]:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": old_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": sorted(sum_b["modifies"][old_id]["fields"] | {"id"}),
                "detail": f"{cand_a} renames '{old_id}' to '{new_id}' while {cand_b} modifies '{old_id}'",
            })
        if new_id in sum_b["adds"]:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": new_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["id"],
                "detail": f"{cand_a} renames '{old_id}' to '{new_id}' while {cand_b} adds '{new_id}'",
            })
    for old_id, new_id in sorted(sum_b["renames_from"].items()):
        if old_id in sum_a["removes"]:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": old_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["id"],
                "detail": f"{cand_a} removes '{old_id}' while {cand_b} renames '{old_id}' to '{new_id}'",
            })
        elif old_id in sum_a["modifies"]:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": old_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": sorted(sum_a["modifies"][old_id]["fields"] | {"id"}),
                "detail": f"{cand_a} modifies '{old_id}' while {cand_b} renames '{old_id}' to '{new_id}'",
            })
        if new_id in sum_a["adds"]:
            conflicts.append({
                "code": "rename_conflict",
                "severity": "conflict",
                "object_id": new_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["id"],
                "detail": f"{cand_a} adds '{new_id}' while {cand_b} renames '{old_id}' to '{new_id}'",
            })

    # 5. Edge conflicts
    for ekey in sorted(set(sum_a["edge_ops"].keys()) & set(sum_b["edge_ops"].keys())):
        ops_a = sum_a["edge_ops"][ekey]
        ops_b = sum_b["edge_ops"][ekey]
        kinds_a = {k for k, _ in ops_a}
        kinds_b = {k for k, _ in ops_b}
        if "add" in kinds_a and "add" in kinds_b:
            conflicts.append({
                "code": "edge_conflict",
                "severity": "conflict",
                "object_id": ekey,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["from", "to", "contract"],
                "detail": f"both candidates add edge '{ekey}'",
            })
        elif ("modify" in kinds_a and "remove" in kinds_b) or ("remove" in kinds_a and "modify" in kinds_b):
            conflicts.append({
                "code": "edge_conflict",
                "severity": "conflict",
                "object_id": ekey,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": [],
                "detail": f"one candidate modifies edge '{ekey}' while the other removes it",
            })
        elif "modify" in kinds_a and "modify" in kinds_b:
            fa: dict[str, Any] = {}
            fb: dict[str, Any] = {}
            for k, op in ops_a:
                if k == "modify":
                    fa.update(_op_summary_fields(op))
            for k, op in ops_b:
                if k == "modify":
                    fb.update(_op_summary_fields(op))
            overlap = sorted(set(fa.keys()) & set(fb.keys()))
            differing = [f for f in overlap if _canonical_json(fa[f]) != _canonical_json(fb[f])]
            if differing:
                conflicts.append({
                    "code": "edge_conflict",
                    "severity": "conflict",
                    "object_id": ekey,
                    "candidate_a": cand_a,
                    "candidate_b": cand_b,
                    "fields": differing,
                    "detail": f"both candidates modify fields {differing} on edge '{ekey}'",
                })
    for pair in sorted((sum_a["normal_edge_adds"] & sum_b["forbidden_adds"]) | (sum_b["normal_edge_adds"] & sum_a["forbidden_adds"])):
        conflicts.append({
            "code": "edge_conflict",
            "severity": "conflict",
            "object_id": f"edge:{pair[0]}->{pair[1]}",
            "candidate_a": cand_a,
            "candidate_b": cand_b,
            "fields": ["from", "to"],
            "detail": f"one candidate allows edge {pair[0]}->{pair[1]} while the other forbids it",
        })

    # 6. Overview & unknown_scopes conflicts
    if sum_a["overview_fields"] and sum_b["overview_fields"]:
        ov_overlap = sorted(sum_a["overview_fields"] & sum_b["overview_fields"])
        if ov_overlap or sum_a["overview_replaced"] or sum_b["overview_replaced"]:
            ov_diff = [
                f for f in ov_overlap
                if _canonical_json(sum_a["overview_values"].get(f)) != _canonical_json(sum_b["overview_values"].get(f))
            ]
            if ov_diff or sum_a["overview_replaced"] or sum_b["overview_replaced"]:
                conflicts.append({
                    "code": "concurrent_modify",
                    "severity": "conflict",
                    "overlap": True,
                    "object_id": "overview",
                    "candidate_a": cand_a,
                    "candidate_b": cand_b,
                    "fields": ov_diff or ov_overlap,
                    "detail": f"both candidates modify overview fields {ov_diff or ov_overlap}",
                })
    if sum_a["unknown_scopes_touched"] and sum_b["unknown_scopes_touched"]:
        if _canonical_json(sum_a["unknown_scopes_value"]) != _canonical_json(sum_b["unknown_scopes_value"]):
            conflicts.append({
                "code": "concurrent_modify",
                "severity": "conflict",
                "overlap": True,
                "object_id": "manifest.unknown_scopes",
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "fields": ["unknown_scopes"],
                "detail": "both candidates modify manifest.unknown_scopes",
            })

    affected_ids = sorted({str(c["object_id"]) for c in conflicts if c.get("object_id")})
    blocking = [c for c in conflicts if c.get("severity") == "conflict"]
    all_known_ids = _collect_all_ids(base_model)
    touched_ids = (
        set(sum_a["adds"].keys()) | set(sum_b["adds"].keys())
        | set(sum_a["modifies"].keys()) | set(sum_b["modifies"].keys())
        | set(sum_a["removes"].keys()) | set(sum_b["removes"].keys())
        | set(sum_a["renames_from"].keys()) | set(sum_b["renames_from"].keys())
    )
    non_conflicting = sorted((all_known_ids | touched_ids) - set(affected_ids))

    return {
        "has_conflicts": bool(blocking or stale_bases),
        "stale_bases": stale_bases,
        "conflicts": conflicts,
        "affected_object_ids": affected_ids,
        "non_conflicting_ids": non_conflicting,
    }


def create_candidate(
    base_model: dict[str, Any],
    delta: dict[str, Any],
    *,
    candidate_id: str | None = None,
    root: Path | str | None = None,
    strict_base_revision: bool = True,
    validate: bool = True,
) -> dict[str, Any]:
    delta_dict = load_delta(delta) if isinstance(delta, (str, Path)) else copy.deepcopy(delta)
    cid = str(candidate_id or delta_dict.get("candidate_id") or "").strip()
    if not cid:
        rev_hint = compute_model_revision(base_model)[:8]
        cid = f"cand-{rev_hint}"
    candidate_model, rename_map, freshness = _apply_delta_internal(
        base_model,
        delta_dict,
        root=root,
        strict_base_revision=strict_base_revision,
        validate=validate,
    )
    validation = validate_model(candidate_model, root=root) if validate else {"ok": True, "errors": [], "warnings": [], "summary": {}}
    diff = diff_models(base_model, candidate_model, rename_map=rename_map)
    impact = compute_impact_closure(base_model, diff["changed_ids"], target_model=candidate_model)
    return {
        "candidate_id": cid,
        "change": str(delta_dict.get("change") or ""),
        "base_revision": compute_model_revision(base_model),
        "candidate_revision": candidate_model["manifest"]["revision"],
        "freshness": freshness,
        "rename_map": rename_map,
        "model": candidate_model,
        "diff": diff,
        "impact": impact,
        "validation": validation,
    }


def _diff_to_synthetic_delta(diff: dict[str, Any], candidate_id: str, base_revision: str) -> dict[str, Any]:
    ops: list[dict[str, Any]] = []
    for dim in DIFF_DIMENSIONS:
        section = (diff.get("dimensions") or {}).get(dim) or {}
        for item in section.get("added") or []:
            ops.append({"op": "add", "kind": item.get("kind", "component"), "id": item.get("id", ""), "object": item.get("object", {})})
        for item in section.get("removed") or []:
            ops.append({"op": "remove", "kind": item.get("kind", "component"), "id": item.get("id", "")})
        for item in section.get("renamed") or []:
            ops.append({"op": "rename", "id": item.get("old_id", ""), "new_id": item.get("new_id", "")})
        for item in section.get("modified") or []:
            patch = {ch["field"]: ch["after"] for ch in (item.get("changes") or []) if "field" in ch}
            ops.append({"op": "modify", "id": item.get("id", ""), "patch": patch})
    return {
        "schema_version": DELTA_SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "base_revision": base_revision,
        "operations": ops,
    }


def compare_candidates(
    base_model: dict[str, Any],
    candidates: dict[str, dict[str, Any]],
    *,
    root: Path | str | None = None,
) -> dict[str, Any]:
    base_rev = compute_model_revision(base_model)
    names = sorted(candidates.keys())
    packages: dict[str, dict[str, Any]] = {}
    deltas: dict[str, dict[str, Any]] = {}

    for cid in names:
        raw = candidates[cid]
        if isinstance(raw, dict) and "model" in raw and "diff" in raw:
            pkg = raw
            packages[cid] = pkg
            deltas[cid] = raw["delta"] if isinstance(raw.get("delta"), dict) else _diff_to_synthetic_delta(raw["diff"], cid, raw.get("base_revision", base_rev))
        else:
            dcopy = copy.deepcopy(raw)
            dcopy.setdefault("candidate_id", cid)
            deltas[cid] = dcopy
            packages[cid] = create_candidate(
                base_model,
                dcopy,
                candidate_id=cid,
                root=root,
                strict_base_revision=False,
                validate=True,
            )

    conflict_matrix: dict[str, dict[str, Any]] = {}
    pairwise_conflicts: list[dict[str, Any]] = []
    has_any_conflict = False
    for i, cid_a in enumerate(names):
        for cid_b in names[i + 1:]:
            report = detect_conflicts(base_model, deltas[cid_a], deltas[cid_b])
            conflict_matrix[f"{cid_a}__vs__{cid_b}"] = report
            pairwise_conflicts.append({"candidate_a": cid_a, "candidate_b": cid_b, **report})
            if report["has_conflicts"]:
                has_any_conflict = True

    unchanged_sets: list[set[str]] = []
    for cid in names:
        pkg = packages[cid]
        changed = set(pkg["diff"]["changed_ids"])
        unchanged_sets.append(_collect_all_ids(base_model) - changed)
    preserved_ids = sorted(set.intersection(*unchanged_sets)) if unchanged_sets else sorted(_collect_all_ids(base_model))

    return {
        "base_revision": base_rev,
        "candidates": {
            cid: {
                "candidate_revision": packages[cid]["candidate_revision"],
                "freshness": packages[cid]["freshness"],
                "rename_map": packages[cid]["rename_map"],
                "diff": packages[cid]["diff"],
                "impact": packages[cid]["impact"],
                "validation_ok": bool(packages[cid]["validation"].get("ok", False)),
            }
            for cid in names
        },
        "conflict_matrix": conflict_matrix,
        "pairwise_conflicts": pairwise_conflicts,
        "has_any_conflict": has_any_conflict,
        "preserved_ids": preserved_ids,
    }


def _scope_covers_path(rel_path: str, scopes: list[str]) -> bool:
    posix = rel_path.replace("\\", "/").lstrip("./")
    for raw_scope in scopes:
        scope = raw_scope.replace("\\", "/").strip().lstrip("./")
        if not scope:
            continue
        if scope.endswith("/"):
            if posix.startswith(scope):
                return True
        elif posix == scope or posix.startswith(scope + "/"):
            return True
        elif any(ch in scope for ch in ("*", "?", "[")):
            if fnmatch(posix, scope):
                return True
    return False


def _extract_python_symbols_and_imports(
    py_path: Path,
    rel_path: str,
) -> tuple[dict[str, dict[str, Any]], list[tuple[int, str, str]], str | None]:
    try:
        source = py_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_path)
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return {}, [], str(exc)

    symbols: dict[str, dict[str, Any]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            pos_args = len(args.posonlyargs) + len(args.args)
            min_pos = pos_args - len(args.defaults)
            kwonly = [a.arg for a in args.kwonlyargs]
            required_kwonly = [a.arg for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is None]
            symbols[node.name] = {
                "kind": "function",
                "pos_count": pos_args,
                "min_pos": min_pos,
                "has_vararg": args.vararg is not None,
                "kwonly": kwonly,
                "required_kwonly": required_kwonly,
                "has_kwarg": args.kwarg is not None,
            }
        elif isinstance(node, ast.ClassDef):
            symbols[node.name] = {"kind": "class"}
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    symbols[target.id] = {"kind": "value"}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            symbols[node.target.id] = {"kind": "value"}

    imports: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((0, alias.name, ""))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                imports.append((node.level or 0, mod, alias.name))
    return symbols, imports, None


def _parse_declared_signature(signature: str) -> tuple[str, dict[str, Any] | None]:
    sig = str(signature or "").strip()
    if "(" not in sig or not sig.endswith(")"):
        return sig, None
    name = sig.split("(", 1)[0].strip()
    if not name or "..." in sig:
        return name, None
    try:
        mod = ast.parse(f"def {sig}:\n    pass\n")
        fn = mod.body[0]
        if not isinstance(fn, ast.FunctionDef):
            return name, None
        args = fn.args
        pos_args = len(args.posonlyargs) + len(args.args)
        min_pos = pos_args - len(args.defaults)
        return fn.name, {
            "pos_count": pos_args,
            "min_pos": min_pos,
            "has_vararg": args.vararg is not None,
            "kwonly": [a.arg for a in args.kwonlyargs],
            "required_kwonly": [a.arg for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is None],
            "has_kwarg": args.kwarg is not None,
        }
    except SyntaxError:
        return name, None


def _register_module_lookup(file_rel: str, comp_id: str, exact_map: dict[str, str], suffix_map: dict[str, set[str]]) -> None:
    if not file_rel.endswith(".py"):
        return
    posix = PurePosixPath(file_rel)
    parts = list(posix.parts)
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    else:
        parts[-1] = parts[-1][:-3]
    if not parts:
        return
    full = ".".join(parts)
    exact_map[full] = comp_id
    for i in range(len(parts)):
        suf = ".".join(parts[i:])
        suffix_map.setdefault(suf, set()).add(comp_id)


def _match_import_target(
    src_file: str,
    level: int,
    module_name: str,
    imported_name: str,
    exact_map: dict[str, str],
    suffix_map: dict[str, set[str]],
) -> str | None:
    candidates: list[str] = []
    if level > 0:
        parent = PurePosixPath(src_file).parent
        anchor = parent
        for _ in range(level - 1):
            anchor = anchor.parent
        base_parts = [p for p in anchor.parts if p not in ("", ".")]
        mod_parts = [p for p in module_name.split(".") if p] if module_name else []
        if mod_parts and imported_name and imported_name != "*":
            candidates.append(".".join(base_parts + mod_parts + [imported_name]))
        if mod_parts:
            candidates.append(".".join(base_parts + mod_parts))
        elif imported_name and imported_name != "*":
            candidates.append(".".join(base_parts + [imported_name]))
    else:
        if module_name and imported_name and imported_name != "*":
            candidates.append(f"{module_name}.{imported_name}")
        if module_name:
            candidates.append(module_name)
        elif imported_name and imported_name != "*":
            candidates.append(imported_name)

    for cand in candidates:
        if cand in exact_map:
            return exact_map[cand]
        matches = suffix_map.get(cand)
        if matches and len(matches) == 1:
            return next(iter(matches))
    return None


def _scan_disk_specs(root_path: Path) -> dict[str, str]:
    specs_root = root_path / SPECS_DIR_REL
    if not specs_root.is_dir():
        return {}
    ensure_within_root(SPECS_DIR_REL, root_path)
    out: dict[str, str] = {}
    for child in sorted(specs_root.iterdir(), key=lambda p: p.name):
        spec_file = child / "spec.md"
        if child.is_dir() and spec_file.is_file():
            resolved = ensure_within_root(spec_file, root_path)
            out[f"spec:{child.name}"] = _sha256_file(resolved)
    return out


def extract_delta_target_ids(model: dict[str, Any], delta: dict[str, Any] | None) -> set[str]:
    if not isinstance(delta, dict):
        return set()
    edge_by_key: dict[str, dict[str, Any]] = {}
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    for list_key, is_forbid in (("edges", False), ("forbidden_edges", True)):
        for edge in arch.get(list_key) or []:
            if isinstance(edge, dict):
                edge_by_key[_edge_key(edge, forbidden=is_forbid)] = edge

    seed_ids: set[str] = set()
    for op in delta.get("operations") or []:
        if not isinstance(op, dict):
            continue
        for key in ("id", "new_id", "from", "to", "contract"):
            val = op.get(key)
            if isinstance(val, str) and val.strip():
                tok = val.strip()
                seed_ids.add(tok)
                if tok in edge_by_key:
                    edge = edge_by_key[tok]
                    for ek in ("from", "to", "contract"):
                        ev = edge.get(ek)
                        if isinstance(ev, str) and ev.strip():
                            seed_ids.add(ev.strip())
        match = op.get("match")
        if isinstance(match, dict):
            for key in ("id", "from", "to", "contract"):
                val = match.get(key)
                if isinstance(val, str) and val.strip():
                    seed_ids.add(val.strip())
        for payload_key in ("object", "value", "data"):
            raw = op.get(payload_key)
            if isinstance(raw, dict):
                for key in ("id", "from", "to", "contract"):
                    val = raw.get(key)
                    if isinstance(val, str) and val.strip():
                        seed_ids.add(val.strip())

    if not seed_ids:
        return set()
    closure = compute_impact_closure(model, seed_ids)
    result: set[str] = set(closure["seed_ids"]) | set(closure["impacted_ids"])
    idx = index_model(model)
    for sid in seed_ids:
        frefs = idx["forward_refs"].get(sid) or {}
        for ref_field in ("components", "evidence"):
            for ref_id in frefs.get(ref_field) or []:
                if isinstance(ref_id, str) and ref_id.strip():
                    result.add(ref_id.strip())
    return result


def detect_drift(
    model: dict[str, Any],
    root: Path | str,
    *,
    scan_dirs: list[str] | None = None,
    impact_object_ids: set[str] | list[str] | tuple[str, ...] | None = None,
    delta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root_path = Path(root).resolve(strict=False)
    revision = compute_model_revision(model)
    findings: list[dict[str, Any]] = []
    by_category: dict[str, list[dict[str, Any]]] = {cat: [] for cat in _DRIFT_CATEGORIES}

    def record(category: str, finding: dict[str, Any]) -> None:
        item = {"category": category, **finding}
        findings.append(item)
        by_category.setdefault(category, []).append(item)

    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    components = [c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")]
    unknown_scopes = [
        str(s.get("scope") if isinstance(s, dict) else s).strip()
        for s in ((model.get("manifest") or {}).get("unknown_scopes") or [])
        if str(s.get("scope") if isinstance(s, dict) else s).strip()
    ]

    modeled_files: set[str] = set()
    modeled_dirs: set[str] = set()
    comp_dir_prefixes: dict[str, set[str]] = {}
    comp_py_files: dict[str, list[str]] = {}
    exact_mod_map: dict[str, str] = {}
    suffix_mod_map: dict[str, set[str]] = {}
    inferred_scan_dirs: set[str] = set()

    # 1. Deleted component sources & collect source mapping
    for comp in components:
        cid = str(comp["id"])
        raw_prefix = str(comp.get("path_prefix") or "").strip()
        raw_sources = [str(s).strip() for s in (comp.get("source_files") or []) if str(s).strip()]
        seen_comp_files: list[str] = []

        if raw_prefix:
            norm_prefix = normalize_rel_path(raw_prefix, root_path)
            resolved_prefix = ensure_within_root(norm_prefix, root_path)
            if norm_prefix.endswith(".py"):
                _register_module_lookup(norm_prefix, cid, exact_mod_map, suffix_mod_map)
            if not resolved_prefix.exists():
                dir_cand = norm_prefix.rstrip("/")
                if dir_cand and dir_cand != "." and PurePosixPath(norm_prefix).suffix not in _SOURCE_EXTENSIONS:
                    comp_dir_prefixes.setdefault(cid, set()).add(dir_cand)
                record("deleted_component_source", {
                    "object_id": cid,
                    "path": norm_prefix,
                    "detail": f"component '{cid}' path_prefix does not exist on disk: {norm_prefix}",
                })
            elif resolved_prefix.is_dir():
                dir_cand = norm_prefix.rstrip("/")
                if dir_cand and dir_cand != ".":
                    comp_dir_prefixes.setdefault(cid, set()).add(dir_cand)
                modeled_dirs.add(dir_cand)
                inferred_scan_dirs.add(dir_cand)
                for dirpath, dirnames, filenames in os.walk(resolved_prefix):
                    dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_SCAN_DIRS)
                    for fname in sorted(filenames):
                        fpath = Path(dirpath) / fname
                        if fpath.suffix in _SOURCE_EXTENSIONS:
                            rel = ensure_within_root(fpath, root_path).relative_to(root_path).as_posix()
                            modeled_files.add(rel)
                            if rel.endswith(".py"):
                                seen_comp_files.append(rel)
                                _register_module_lookup(rel, cid, exact_mod_map, suffix_mod_map)
            else:
                modeled_files.add(norm_prefix)
                parent_rel = PurePosixPath(norm_prefix).parent.as_posix()
                if parent_rel and parent_rel != ".":
                    inferred_scan_dirs.add(parent_rel)
                if norm_prefix.endswith(".py"):
                    seen_comp_files.append(norm_prefix)

        for sf in raw_sources:
            norm_sf = normalize_rel_path(sf, root_path)
            resolved_sf = ensure_within_root(norm_sf, root_path)
            modeled_files.add(norm_sf)
            if norm_sf.endswith(".py"):
                _register_module_lookup(norm_sf, cid, exact_mod_map, suffix_mod_map)
            parent_rel = PurePosixPath(norm_sf).parent.as_posix()
            if parent_rel and parent_rel != ".":
                inferred_scan_dirs.add(parent_rel)
            if not resolved_sf.exists():
                if norm_sf != (normalize_rel_path(raw_prefix, root_path) if raw_prefix else ""):
                    record("deleted_component_source", {
                        "object_id": cid,
                        "path": norm_sf,
                        "detail": f"component '{cid}' source_file does not exist on disk: {norm_sf}",
                    })
            elif norm_sf.endswith(".py") and norm_sf not in seen_comp_files:
                seen_comp_files.append(norm_sf)
        comp_py_files[cid] = sorted(set(seen_comp_files))

    # 2. Unmodeled source files
    dirs_to_scan = (
        [normalize_rel_path(d, root_path).rstrip("/") for d in scan_dirs if str(d).strip()]
        if scan_dirs is not None else
        sorted(inferred_scan_dirs)
    )
    scanned_unmodeled: set[str] = set()
    for rel_dir in dirs_to_scan:
        if not rel_dir:
            continue
        target_dir = ensure_within_root(rel_dir, root_path)
        if not target_dir.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(target_dir):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_SCAN_DIRS)
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                if fpath.suffix not in _SOURCE_EXTENSIONS:
                    continue
                rel_file = ensure_within_root(fpath, root_path).relative_to(root_path).as_posix()
                if rel_file in modeled_files or rel_file in scanned_unmodeled:
                    continue
                if any(rel_file.startswith(d + "/") for d in modeled_dirs):
                    continue
                if _scope_covers_path(rel_file, unknown_scopes):
                    continue
                scanned_unmodeled.add(rel_file)
                record("unmodeled_source_file", {
                    "object_id": "",
                    "path": rel_file,
                    "detail": f"source file '{rel_file}' is not covered by any component or unknown_scopes",
                })

    # 3. Port signature drift & 4. Dependency edge drift
    comp_symbols: dict[str, dict[str, dict[str, Any]]] = {}
    scanned_py_comps: set[str] = set()
    actual_edges: dict[tuple[str, str], str] = {}

    for comp in components:
        cid = str(comp["id"])
        merged_syms: dict[str, dict[str, Any]] = {}
        had_ok_py = False
        for rel_py in comp_py_files.get(cid, []):
            resolved_py = ensure_within_root(rel_py, root_path)
            if not resolved_py.is_file():
                continue
            syms, imports, parse_err = _extract_python_symbols_and_imports(resolved_py, rel_py)
            if parse_err is not None:
                record("port_signature_drift", {
                    "object_id": cid,
                    "path": rel_py,
                    "detail": f"failed to parse python source '{rel_py}': {parse_err}",
                })
                continue
            had_ok_py = True
            merged_syms.update(syms)
            for level, mod_name, imp_name in imports:
                dst = _match_import_target(rel_py, level, mod_name, imp_name, exact_mod_map, suffix_mod_map)
                if dst and dst != cid:
                    actual_edges.setdefault((cid, dst), rel_py)
        comp_symbols[cid] = merged_syms
        if had_ok_py:
            scanned_py_comps.add(cid)

    for comp in components:
        cid = str(comp["id"])
        if cid not in scanned_py_comps:
            continue
        syms = comp_symbols.get(cid, {})
        for port in comp.get("ports") or []:
            if not isinstance(port, dict):
                continue
            pname = str(port.get("name") or "")
            for sym in port.get("symbols") or []:
                sym_name = str(sym).strip()
                if sym_name and sym_name not in syms:
                    record("port_signature_drift", {
                        "object_id": cid,
                        "port": pname,
                        "symbol": sym_name,
                        "path": str(comp.get("path_prefix") or ""),
                        "detail": f"component '{cid}' port '{pname}' declares missing symbol '{sym_name}'",
                    })
            fn_name, declared_sig = _parse_declared_signature(str(port.get("signature") or ""))
            if declared_sig is not None and fn_name in syms and syms[fn_name].get("kind") == "function":
                actual_sig = syms[fn_name]
                if (
                    declared_sig["pos_count"] != actual_sig["pos_count"]
                    or declared_sig["min_pos"] != actual_sig["min_pos"]
                    or declared_sig["has_vararg"] != actual_sig["has_vararg"]
                    or declared_sig["kwonly"] != actual_sig["kwonly"]
                    or declared_sig["required_kwonly"] != actual_sig["required_kwonly"]
                    or declared_sig["has_kwarg"] != actual_sig["has_kwarg"]
                ):
                    record("port_signature_drift", {
                        "object_id": cid,
                        "port": pname,
                        "symbol": fn_name,
                        "path": str(comp.get("path_prefix") or ""),
                        "expected_signature": declared_sig,
                        "actual_signature": actual_sig,
                        "detail": f"component '{cid}' port '{pname}' signature for '{fn_name}' drifted from model declaration",
                    })

    declared_edge_pairs = {
        (str(e.get("from") or ""), str(e.get("to") or ""))
        for e in (arch.get("edges") or [])
        if isinstance(e, dict) and e.get("from") and e.get("to")
    }
    forbidden_pairs = {
        (str(e.get("from") or ""), str(e.get("to") or ""))
        for e in (arch.get("forbidden_edges") or [])
        if isinstance(e, dict) and e.get("from") and e.get("to")
    }
    for (src, dst), src_file in sorted(actual_edges.items()):
        if (src, dst) not in declared_edge_pairs:
            record("dependency_edge_drift", {
                "drift_kind": "undeclared_edge",
                "object_id": src,
                "from": src,
                "to": dst,
                "path": src_file,
                "forbidden_edge_violation": (src, dst) in forbidden_pairs,
                "detail": f"source '{src_file}' imports '{dst}' without a declared model edge {src}->{dst}",
            })
    for src, dst in sorted(declared_edge_pairs):
        if src in scanned_py_comps and dst in scanned_py_comps and (src, dst) not in actual_edges:
            record("dependency_edge_drift", {
                "drift_kind": "missing_edge",
                "object_id": src,
                "from": src,
                "to": dst,
                "path": str(next((c.get("path_prefix", "") for c in components if c.get("id") == src), "")),
                "detail": f"declared model edge {src}->{dst} is not observed in Python imports",
            })

    # 5. Stale / missing evidence
    stale_evidence_ids: set[str] = set()
    for ev in model.get("evidence") or []:
        if not isinstance(ev, dict) or not ev.get("id"):
            continue
        ev_id = str(ev["id"])
        ev_path_raw = str(ev.get("path") or "").strip()
        recorded_sha = str(ev.get("content_sha256") or "").strip()
        if ev_path_raw:
            norm_ev = normalize_rel_path(ev_path_raw, root_path)
            resolved_ev = ensure_within_root(norm_ev, root_path)
            if not resolved_ev.is_file():
                if ev.get("status") == "verified" or recorded_sha:
                    stale_evidence_ids.add(ev_id)
                    record("missing_evidence", {
                        "object_id": ev_id,
                        "path": norm_ev,
                        "detail": f"evidence '{ev_id}' file is missing: {norm_ev}",
                    })
            elif recorded_sha:
                actual_sha = _sha256_file(resolved_ev)
                if actual_sha != recorded_sha:
                    stale_evidence_ids.add(ev_id)
                    record("stale_evidence", {
                        "object_id": ev_id,
                        "path": norm_ev,
                        "expected_sha256": recorded_sha,
                        "actual_sha256": actual_sha,
                        "detail": f"evidence '{ev_id}' sha256 mismatch for '{norm_ev}'",
                    })
        elif ev.get("status") == "stale":
            stale_evidence_ids.add(ev_id)
            record("stale_evidence", {
                "object_id": ev_id,
                "path": "",
                "detail": f"evidence '{ev_id}' is already marked stale",
            })

    # 6. Spec & topology drift
    disk_specs = _scan_disk_specs(root_path)
    model_specs = {
        str(s["id"]): str(s.get("content_sha256") or "")
        for s in (model.get("specs") or [])
        if isinstance(s, dict) and s.get("id")
    }
    for sid in sorted(set(model_specs.keys()) | set(disk_specs.keys())):
        in_model = sid in model_specs
        in_disk = sid in disk_specs
        if in_model and not in_disk:
            record("spec_or_topology_drift", {
                "drift_kind": "missing_spec",
                "object_id": sid,
                "path": f"{SPECS_DIR_REL}/{sid.removeprefix('spec:')}/spec.md",
                "detail": f"mounted spec '{sid}' is missing on disk",
            })
        elif in_disk and not in_model:
            record("spec_or_topology_drift", {
                "drift_kind": "unmounted_spec",
                "object_id": sid,
                "path": f"{SPECS_DIR_REL}/{sid.removeprefix('spec:')}/spec.md",
                "detail": f"disk spec '{sid}' is not mounted in the model",
            })
        elif model_specs[sid] and model_specs[sid] != disk_specs[sid]:
            record("spec_or_topology_drift", {
                "drift_kind": "modified_spec",
                "object_id": sid,
                "path": f"{SPECS_DIR_REL}/{sid.removeprefix('spec:')}/spec.md",
                "expected_sha256": model_specs[sid],
                "actual_sha256": disk_specs[sid],
                "detail": f"spec '{sid}' content sha256 changed on disk",
            })

    model_topo = model.get("topology") if isinstance(model.get("topology"), dict) else None
    topo_path = root_path / TOPOLOGY_REL
    if topo_path.exists() or topo_path.is_symlink():
        resolved_topo = ensure_within_root(topo_path, root_path)
        if resolved_topo.is_file():
            disk_topo_sha = _sha256_file(resolved_topo)
            if model_topo is None:
                record("spec_or_topology_drift", {
                    "drift_kind": "unmounted_topology",
                    "object_id": "",
                    "path": TOPOLOGY_REL,
                    "actual_sha256": disk_topo_sha,
                    "detail": f"'{TOPOLOGY_REL}' exists on disk but is not mounted in the model",
                })
            elif str(model_topo.get("content_sha256") or "") and model_topo["content_sha256"] != disk_topo_sha:
                record("spec_or_topology_drift", {
                    "drift_kind": "modified_topology",
                    "object_id": "",
                    "path": TOPOLOGY_REL,
                    "expected_sha256": str(model_topo.get("content_sha256") or ""),
                    "actual_sha256": disk_topo_sha,
                    "detail": f"'{TOPOLOGY_REL}' content sha256 changed on disk",
                })
    elif model_topo is not None:
        record("spec_or_topology_drift", {
            "drift_kind": "missing_topology",
            "object_id": "",
            "path": TOPOLOGY_REL,
            "detail": f"mounted '{TOPOLOGY_REL}' is missing on disk",
        })

    topo_ref_comp_ids = {str(comp["id"]) for comp in components if comp.get("topology_ref")}
    seed_id_set: set[str] = {str(f["object_id"]) for f in findings if f.get("object_id")} | stale_evidence_ids
    if any(
        f.get("drift_kind") in ("modified_topology", "missing_topology")
        for f in by_category.get("spec_or_topology_drift") or []
    ):
        seed_id_set.update(topo_ref_comp_ids)
    seed_ids = sorted(seed_id_set)
    closure = compute_impact_closure(model, seed_ids)
    model_index = index_model(model)
    all_model_ids = set(model_index["by_id"].keys())
    impacted_object_ids = sorted((set(seed_ids) | set(closure["impacted_ids"])) & all_model_ids)
    unaffected_object_ids = sorted(all_model_ids - set(impacted_object_ids))

    scoped = impact_object_ids is not None or delta is not None
    effective_scope_ids: set[str] = set()
    blocking_findings: list[dict[str, Any]] = []
    background_findings: list[dict[str, Any]] = []
    blocking_affected_union: set[str] = set()

    if not scoped:
        for finding in findings:
            finding["drift_severity"] = "blocking"
            blocking_findings.append(finding)
        blocking_impacted_object_ids = list(impacted_object_ids)
    else:
        raw_scope_ids: set[str] = set()
        if impact_object_ids is not None:
            raw_scope_ids.update(str(x).strip() for x in impact_object_ids if str(x).strip())
        if delta is not None:
            raw_scope_ids.update(extract_delta_target_ids(model, delta))
        if raw_scope_ids:
            scope_closure = compute_impact_closure(model, raw_scope_ids)
            effective_scope_ids = set(scope_closure["seed_ids"]) | set(scope_closure["impacted_ids"])
            for sid in raw_scope_ids:
                frefs = model_index["forward_refs"].get(sid) or {}
                for ref_field in ("components", "evidence"):
                    for ref_id in frefs.get(ref_field) or []:
                        if isinstance(ref_id, str) and ref_id.strip():
                            effective_scope_ids.add(ref_id.strip())

        _by_id, rev_graph = _build_reverse_graph([model])

        def _rev_closure(f_seeds: set[str]) -> set[str]:
            visited = set(f_seeds)
            frontier = sorted(f_seeds)
            while frontier:
                cur = frontier.pop(0)
                for nxt in sorted(rev_graph.get(cur, set())):
                    if nxt not in visited:
                        visited.add(nxt)
                        frontier.append(nxt)
            return visited

        for finding in findings:
            cat = str(finding.get("category") or "")
            f_seeds: set[str] = set()
            oid = str(finding.get("object_id") or "").strip()
            if oid:
                f_seeds.add(oid)
            if cat == "dependency_edge_drift":
                for ep_key in ("from", "to"):
                    ep_val = str(finding.get(ep_key) or "").strip()
                    if ep_val:
                        f_seeds.add(ep_val)
            if finding.get("drift_kind") in ("modified_topology", "missing_topology"):
                f_seeds.update(topo_ref_comp_ids)

            is_blocking = False
            f_closure: set[str] = set()
            if f_seeds:
                f_closure = _rev_closure(f_seeds)
                is_blocking = bool(f_closure & effective_scope_ids)
            elif cat == "unmodeled_source_file":
                rel_file = str(finding.get("path") or "").strip().replace("\\", "/").lstrip("./")
                if rel_file:
                    for cid in effective_scope_ids:
                        if any(d and rel_file.startswith(d + "/") for d in comp_dir_prefixes.get(cid, ())):
                            is_blocking = True
                            break

            if is_blocking:
                finding["drift_severity"] = "blocking"
                blocking_findings.append(finding)
                blocking_affected_union.update(f_closure)
            else:
                finding["drift_severity"] = "background"
                background_findings.append(finding)

        blocking_impacted_object_ids = sorted(blocking_affected_union & all_model_ids)

    recommendations: list[str] = []
    if by_category["deleted_component_source"]:
        recommendations.append("Review deleted component sources and submit a remove or path_prefix modify delta.")
    if by_category["unmodeled_source_file"]:
        recommendations.append("Classify unmodeled source files into components or manifest.unknown_scopes.")
    if by_category["port_signature_drift"]:
        recommendations.append("Reconcile drifted port symbols/signatures against current AST definitions.")
    if by_category["dependency_edge_drift"]:
        recommendations.append("Update architecture edges or remove unintended source imports.")
    if stale_evidence_ids:
        recommendations.append("Re-verify stale or missing evidence and review impacted model objects.")
    if by_category["spec_or_topology_drift"]:
        recommendations.append("Re-sync specs and topology snapshots through an explicit model delta.")

    return {
        "has_drift": bool(findings),
        "revision": revision,
        "findings": findings,
        "by_category": by_category,
        "stale_evidence_ids": sorted(stale_evidence_ids),
        "impacted_object_ids": impacted_object_ids,
        "unaffected_object_ids": unaffected_object_ids,
        "recommendations": recommendations,
        "scoped": bool(scoped),
        "scope_object_ids": sorted(effective_scope_ids) if scoped else [],
        "blocking_findings": blocking_findings,
        "background_findings": background_findings,
        "has_blocking_drift": bool(blocking_findings),
        "has_background_drift": bool(background_findings),
        "blocking_impacted_object_ids": blocking_impacted_object_ids,
    }


def _copy_if_within_root(src_root: Path, dst_root: Path, rel_path: str) -> None:
    try:
        norm = normalize_rel_path(rel_path, src_root)
        resolved = ensure_within_root(norm, src_root)
    except PathEscapeError:
        return
    if not resolved.is_file():
        return
    dst = dst_root / norm
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(resolved, dst)


def _stage_plan_root(tmp_root: Path, plan: dict[str, Any], src_root: Path | None) -> Path:
    plan_path = tmp_root / "openspec" / "changes" / "delta-import" / "plan.json"
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(_json_dumps(plan), encoding="utf-8")
    if src_root is None:
        return plan_path

    root_resolved = src_root.resolve(strict=False)
    specs_dir = root_resolved / SPECS_DIR_REL
    if specs_dir.is_dir():
        ensure_within_root(SPECS_DIR_REL, root_resolved)
        dst_specs = tmp_root / SPECS_DIR_REL
        shutil.copytree(specs_dir, dst_specs, dirs_exist_ok=True)
    topo_file = root_resolved / TOPOLOGY_REL
    if topo_file.is_file():
        _copy_if_within_root(root_resolved, tmp_root, TOPOLOGY_REL)

    rel_candidates: set[str] = set()
    for mod in (plan.get("architecture") or {}).get("modules") or []:
        if isinstance(mod, dict) and mod.get("path_prefix"):
            rel_candidates.add(str(mod["path_prefix"]))
    for dom in plan.get("domains") or []:
        if isinstance(dom, dict):
            for leaf in dom.get("leaves") or []:
                if isinstance(leaf, dict):
                    for t in leaf.get("touches") or []:
                        rel_candidates.add(str(t))
    for st in (plan.get("architecture") or {}).get("state_ownership") or []:
        if isinstance(st, dict):
            carrier = str(st.get("carrier") or "").strip()
            if carrier and carrier != "-":
                rel_candidates.add(carrier.split("#", 1)[0])
    for cp in (plan.get("core_suite") or {}).get("case_paths") or []:
        rel_candidates.add(str(cp))
    for contract in plan.get("contracts") or []:
        if isinstance(contract, dict):
            cmd = str(contract.get("command") or "").strip()
            if cmd:
                cmd_path = project_model._extract_command_path(cmd, root_path=root_resolved)
                if cmd_path:
                    rel_candidates.add(cmd_path)
    for rel in sorted(rel_candidates):
        _copy_if_within_root(root_resolved, tmp_root, rel)
    return plan_path


def _merge_object_preserving_base(
    base_obj: dict[str, Any],
    incoming_obj: dict[str, Any],
    *,
    kind: str,
    valid_specs: set[str],
    has_disk_root: bool = True,
) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    b_clean = _strip_volatile(base_obj)
    i_clean = _strip_volatile(incoming_obj)
    list_union_fields = (
        {"components", "concepts", "contracts", "decisions", "evidence", "specs", "leaves"}
        if kind == "domain" else
        {"evidence", "leaves"}
    )
    base_receipt = base_obj.get("execution_receipt")
    inc_receipt = incoming_obj.get("execution_receipt")
    base_sha = str(base_obj.get("content_sha256") or "").strip()
    inc_sha = str(incoming_obj.get("content_sha256") or "").strip()
    inc_vk = incoming_obj.get("verification_kind")
    inc_is_static_unverified = (
        inc_vk == "command_declared"
        or (not has_disk_root and inc_vk == "missing_target")
    )
    preserve_tested_evidence = (
        kind == "evidence"
        and base_obj.get("verification_kind") == "behavior_tested"
        and project_model._has_passing_execution_receipt(base_receipt, evidence=base_obj)
        and inc_is_static_unverified
        and not isinstance(inc_receipt, dict)
        and str(base_obj.get("command") or "").strip() == str(incoming_obj.get("command") or "").strip()
        and str(base_obj.get("path") or "").strip() == str(incoming_obj.get("path") or "").strip()
        and not (base_sha and inc_sha and base_sha != inc_sha)
    )
    skip_fields = {"id", "kind", "mechanisms", "scenarios"} if kind == "domain" else {"id", "kind"}
    if preserve_tested_evidence:
        skip_fields = skip_fields | {"status", "verification_kind", "execution_receipt", "verified_at", "note", "provenance"}
        if base_sha and not inc_sha:
            skip_fields = skip_fields | {"content_sha256"}
    for key in sorted(set(i_clean.keys()) - skip_fields):
        val_in = copy.deepcopy(incoming_obj.get(key))
        if key == "specs" and isinstance(val_in, list):
            val_in = [x for x in val_in if x in valid_specs]
        if key == "spec_ref" and isinstance(val_in, str) and val_in.startswith("spec:") and val_in not in valid_specs:
            continue
        val_base = base_obj.get(key)
        if key in list_union_fields and isinstance(val_in, list) and isinstance(val_base, list):
            merged: list[Any] = list(val_base)
            seen_canon = {_canonical_json(_strip_volatile(x)) for x in merged}
            for item in val_in:
                c = _canonical_json(_strip_volatile(item))
                if c not in seen_canon:
                    merged.append(item)
                    seen_canon.add(c)
            if _canonical_json(_strip_volatile(merged)) != _canonical_json(b_clean.get(key)):
                patch[key] = merged
        else:
            if key not in b_clean or _canonical_json(_strip_volatile(val_in)) != _canonical_json(b_clean.get(key)):
                patch[key] = val_in
    return patch


def _sanitize_spec_refs(obj: dict[str, Any], valid_specs: set[str]) -> dict[str, Any]:
    cleaned = copy.deepcopy(obj)
    if isinstance(cleaned.get("specs"), list):
        cleaned["specs"] = [s for s in cleaned["specs"] if s in valid_specs]
    sref = cleaned.get("spec_ref")
    if isinstance(sref, str) and sref.startswith("spec:") and sref not in valid_specs:
        cleaned["spec_ref"] = ""
    return cleaned


def delta_from_plan(
    base_model: dict[str, Any],
    plan: dict[str, Any],
    *,
    root: Path | str | None = None,
    candidate_id: str | None = None,
) -> dict[str, Any]:
    base_rev = compute_model_revision(base_model)
    src_root = Path(root).resolve(strict=False) if root is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp).resolve()
        tmp_plan = _stage_plan_root(tmp_root, plan, src_root)
        incoming = import_from_plan(tmp_root, tmp_plan, save=False)

    valid_specs = {
        str(s["id"])
        for s in (base_model.get("specs") or [])
        if isinstance(s, dict) and s.get("id")
    }
    base_records = {
        oid: (kind, obj)
        for kind, oid, obj, _loc in _iter_model_records(base_model, include_state_ownership=True)
        if oid
    }

    # Explicit remove markers from plan architecture
    explicit_remove_components = {
        str(m.get("id"))
        for m in ((plan.get("architecture") or {}).get("modules") or [])
        if isinstance(m, dict) and m.get("op") == "remove" and m.get("id")
    }
    explicit_remove_so = {
        str(s.get("id"))
        for s in ((plan.get("architecture") or {}).get("state_ownership") or [])
        if isinstance(s, dict) and s.get("op") == "remove" and s.get("id")
    }
    explicit_remove_edges = [
        e for e in ((plan.get("architecture") or {}).get("edges") or [])
        if isinstance(e, dict) and e.get("op") == "remove"
    ]
    explicit_remove_forbid = [
        e for e in ((plan.get("architecture") or {}).get("forbidden_edges") or [])
        if isinstance(e, dict) and e.get("op") == "remove"
    ]

    operations: list[dict[str, Any]] = []

    def emit_object(kind: str, obj: dict[str, Any]) -> None:
        oid = str(obj.get("id") or "").strip()
        if not oid:
            return
        if kind == "component" and oid in explicit_remove_components:
            if oid in base_records:
                operations.append({"op": "remove", "kind": "component", "id": oid, "cascade_refs": True})
            return
        if kind == "state_ownership" and oid in explicit_remove_so:
            if oid in base_records:
                operations.append({"op": "remove", "kind": "state_ownership", "id": oid, "cascade_refs": False})
            return

        payload = _sanitize_spec_refs(obj, valid_specs)
        if kind == "domain":
            payload["mechanisms"] = []
            payload["scenarios"] = []
        if oid not in base_records:
            operations.append({"op": "add", "kind": kind, "id": oid, "object": payload})
        else:
            _bkind, bobj = base_records[oid]
            patch = _merge_object_preserving_base(bobj, payload, kind=kind, valid_specs=valid_specs, has_disk_root=src_root is not None)
            if patch:
                operations.append({"op": "modify", "kind": kind, "id": oid, "patch": patch})

    # Ordered emission: domains -> evidence/concepts/data_model -> components -> rest -> edges/state_ownership
    incoming_domains = incoming.get("domains") or {}
    for did in sorted(incoming_domains.keys()):
        dobj = incoming_domains[did]
        if isinstance(dobj, dict):
            emit_object("domain", dobj)

    for kind in ("evidence", "concept", "data_object"):
        key = _TOP_LEVEL_LIST_BY_KIND[kind]
        for obj in sorted((incoming.get(key) or []), key=lambda x: str(x.get("id", ""))):
            if isinstance(obj, dict):
                emit_object(kind, obj)

    inc_arch = incoming.get("architecture") or {}
    for comp in sorted((inc_arch.get("components") or []), key=lambda x: str(x.get("id", ""))):
        if isinstance(comp, dict):
            emit_object("component", comp)

    for kind in ("capability", "constraint", "decision"):
        key = _TOP_LEVEL_LIST_BY_KIND[kind]
        for obj in sorted((incoming.get(key) or []), key=lambda x: str(x.get("id", ""))):
            if isinstance(obj, dict):
                emit_object(kind, obj)

    for did in sorted(incoming_domains.keys()):
        dobj = incoming_domains[did]
        if not isinstance(dobj, dict):
            continue
        for mech in sorted((dobj.get("mechanisms") or []), key=lambda x: str(x.get("id", ""))):
            if isinstance(mech, dict):
                emit_object("mechanism", mech)
        for sc in sorted((dobj.get("scenarios") or []), key=lambda x: str(x.get("id", ""))):
            if isinstance(sc, dict):
                emit_object("scenario", sc)

    for st in sorted((inc_arch.get("state_ownership") or []), key=lambda x: str(x.get("id", ""))):
        if isinstance(st, dict):
            emit_object("state_ownership", st)

    base_arch = base_model.get("architecture") or {}
    known_comp_ids = (
        {oid for oid, (k, _o) in base_records.items() if k == "component"}
        | {str(c.get("id")) for c in (inc_arch.get("components") or []) if isinstance(c, dict) and c.get("id")}
    ) - explicit_remove_components
    raw_arch = plan.get("architecture") or {}
    for list_key, kind, rem_list, is_forbid in (
        ("edges", "edge", explicit_remove_edges, False),
        ("forbidden_edges", "forbidden_edge", explicit_remove_forbid, True),
    ):
        base_edge_map = {
            _edge_key(e, forbidden=is_forbid): e
            for e in (base_arch.get(list_key) or [])
            if isinstance(e, dict)
        }
        rem_keys = {_edge_key(e, forbidden=is_forbid) for e in rem_list}
        merged_inc_edges: dict[str, dict[str, Any]] = {}
        for e in inc_arch.get(list_key) or []:
            if not isinstance(e, dict):
                continue
            if str(e.get("from") or "").strip() in explicit_remove_components or str(e.get("to") or "").strip() in explicit_remove_components:
                continue
            merged_inc_edges[_edge_key(e, forbidden=is_forbid)] = e
        # Preserve cross-round edges in plan.json whose endpoints live in base_model rather than this plan.
        for raw_e in raw_arch.get(list_key) or []:
            if not isinstance(raw_e, dict):
                continue
            src = str(raw_e.get("from") or "").strip()
            dst = str(raw_e.get("to") or "").strip()
            if not src or not dst or src not in known_comp_ids or dst not in known_comp_ids:
                continue
            norm_e: dict[str, Any] = {
                "from": src,
                "to": dst,
                "op": str(raw_e.get("op") or ""),
                "reason": str(raw_e.get("reason") or ""),
                "leaves": [str(x).strip() for x in (raw_e.get("leaves") or []) if str(x).strip()],
            }
            if not is_forbid:
                norm_e["contract"] = str(raw_e.get("contract") or "")
            merged_inc_edges.setdefault(_edge_key(norm_e, forbidden=is_forbid), norm_e)

        for ekey in sorted(merged_inc_edges.keys()):
            e = merged_inc_edges[ekey]
            if ekey in rem_keys:
                if ekey in base_edge_map:
                    operations.append({"op": "remove", "kind": kind, "id": ekey})
                continue
            if ekey not in base_edge_map:
                operations.append({"op": "add", "kind": kind, "object": copy.deepcopy(e)})
            else:
                changes = _diff_fields(base_edge_map[ekey], e)
                if changes:
                    operations.append({
                        "op": "modify",
                        "kind": kind,
                        "id": ekey,
                        "patch": {c["field"]: c["after"] for c in changes},
                    })

    inc_overview = incoming.get("overview")
    if isinstance(inc_overview, dict) and inc_overview:
        base_overview = base_model.get("overview") if isinstance(base_model.get("overview"), dict) else {}
        ov_patch = {
            k: v
            for k, v in inc_overview.items()
            if k not in base_overview or _canonical_json(_strip_volatile(v)) != _canonical_json(_strip_volatile(base_overview.get(k)))
        }
        if ov_patch:
            operations.append({"op": "set_overview", "mode": "merge", "value": ov_patch})

    return {
        "schema_version": DELTA_SCHEMA_VERSION,
        "candidate_id": candidate_id or "",
        "base_revision": base_rev,
        "change": str(plan.get("change") or ""),
        "operations": operations,
    }


def record_evidence_execution(model: dict[str, Any], evidence_id: str, **kwargs: Any) -> dict[str, Any]:
    return project_model.record_evidence_execution(model, evidence_id, **kwargs)


def compute_model_quality(model: dict[str, Any], *, root: Path | str | None = None) -> dict[str, Any]:
    return project_model.compute_model_quality(model, root=root)


def audit_model_depth(model: dict[str, Any], root: Path | str | None = None) -> dict[str, Any]:
    return project_model.audit_model_depth(model, root=root)


__all__ = [
    # Re-exports from project_model
    "BASELINE_STATES",
    "EVIDENCE_STATUSES",
    "MANIFEST_FILENAME",
    "VERIFICATION_KINDS",
    "MODEL_DIR_REL",
    "SCHEMA_VERSION",
    "SPECS_DIR_REL",
    "TOPOLOGY_REL",
    "ModelValidationError",
    "PathEscapeError",
    "compute_model_revision",
    "empty_model",
    "ensure_within_root",
    "import_from_plan",
    "index_model",
    "init_model",
    "load_model",
    "normalize_rel_path",
    "query_model",
    "save_model",
    "trace_object",
    "validate_model",
    # model_delta exports
    "CANDIDATES_DIR_REL",
    "DELTA_FILENAME",
    "DELTA_SCHEMA_VERSION",
    "DIFF_DIMENSIONS",
    "DeltaConflictError",
    "DeltaError",
    "StaleBaseRevisionError",
    "apply_delta",
    "audit_model_depth",
    "check_base_freshness",
    "compare_candidates",
    "compute_impact_closure",
    "compute_model_quality",
    "create_candidate",
    "delta_from_plan",
    "detect_conflicts",
    "detect_drift",
    "diff_models",
    "extract_delta_target_ids",
    "load_delta",
    "record_evidence_execution",
    "save_delta",
]
