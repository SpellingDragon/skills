#!/usr/bin/env python3
from __future__ import annotations

import ast
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import tempfile
from typing import Any

SCHEMA_VERSION = 1
MODEL_DIR_REL = "openspec/model"
MANIFEST_FILENAME = "manifest.json"
SPECS_DIR_REL = "openspec/specs"
TOPOLOGY_REL = "openspec/topology.json"
BASELINE_STATES = ("empty", "partial", "complete")
EVIDENCE_STATUSES = ("verified", "inferred", "missing", "stale")
VERIFICATION_KINDS = (
    "file_exists",
    "symbol_verified",
    "symbol_missing",
    "directory_only",
    "structure_checked",
    "command_declared",
    "behavior_tested",
    "stale_hash",
    "counter_example",
    "missing_target",
)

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
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SPEC_REQ_RE = re.compile(r"^###\s+Requirement:\s*(.+?)(?:\s+\[([^\]]+)\])?\s*$")
_SPEC_SCENARIO_RE = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")
_SPEC_TITLE_RE = re.compile(r"^#\s+(?:Capability\s+Spec:\s*)?(.+?)\s*$")
_FILE_LIKE_EXT_RE = re.compile(r"\.[A-Za-z0-9]{1,8}$")
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ModelValidationError(ValueError):
    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.errors: list[dict[str, Any]] = list(errors or [])


class PathEscapeError(ModelValidationError):
    def __init__(
        self,
        message: str,
        *,
        path: str = "",
        field: str = "",
        object_id: str = "",
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        err_list = list(errors) if errors is not None else [
            {
                "code": "path_escape",
                "message": message,
                "object_id": object_id,
                "field": field,
                "path": path,
            }
        ]
        super().__init__(message, errors=err_list)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _slugify(value: str) -> str:
    cleaned = _SLUG_RE.sub("-", value.strip()).strip("-._")
    return cleaned or "item"


def _short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]


def _make_error(
    code: str,
    message: str,
    *,
    object_id: str = "",
    field: str = "",
    path: str = "",
    ref: str = "",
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
    return item


def _make_provenance(
    *,
    source_kind: str,
    contributor: str,
    origin: str,
    quote: str = "",
    confidence: str = "high",
    recorded_at: str | None = None,
) -> dict[str, Any]:
    return {
        "source_kind": source_kind,
        "contributor": contributor,
        "quote": quote,
        "origin": origin,
        "confidence": confidence,
        "recorded_at": recorded_at or _utc_now(),
    }


def _dedupe_sorted(items: list[str]) -> list[str]:
    return sorted({x for x in items if isinstance(x, str) and x})


def _ensure_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(x).strip() for x in value if isinstance(x, (str, int, float)) and str(x).strip()]


def _normalize_unknown_scopes(unknown_scopes: list[Any] | None) -> list[dict[str, str]]:
    if not unknown_scopes:
        return []
    out: list[dict[str, str]] = []
    for item in unknown_scopes:
        if isinstance(item, str) and item.strip():
            out.append({"scope": item.strip(), "reason": ""})
        elif isinstance(item, dict):
            scope = str(item.get("scope") or "").strip()
            reason = str(item.get("reason") or "").strip()
            entry: dict[str, str] = {"scope": scope, "reason": reason}
            for extra_key in ("domain", "owner", "status"):
                if extra_key in item and item[extra_key] is not None:
                    entry[extra_key] = str(item[extra_key])
            out.append(entry)
    return out


def _is_raw_absolute(raw: str) -> bool:
    return raw.startswith("/") or bool(_WIN_DRIVE_RE.match(raw))


def _check_resolved_within(candidate: Path, root_real: Path, raw: str, *, field: str = "", object_id: str = "") -> Path:
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise PathEscapeError(
            f"cannot resolve path safely: {raw}",
            path=raw,
            field=field,
            object_id=object_id,
        ) from exc
    try:
        resolved.relative_to(root_real)
    except ValueError as exc:
        raise PathEscapeError(
            f"path escapes root: {raw} -> {resolved} (root: {root_real})",
            path=raw,
            field=field,
            object_id=object_id,
        ) from exc
    return resolved


def _walk_and_verify_hops(root_real: Path, rel_parts: tuple[str, ...], raw: str, depth: int = 0) -> Path:
    if depth > 40:
        raise PathEscapeError(f"symlink loop detected: {raw}", path=raw)
    cur = root_real
    for part in rel_parts:
        if part in ("", "."):
            continue
        if part == "..":
            cur = cur.parent
            if cur != root_real and not cur.is_relative_to(root_real):
                raise PathEscapeError(f"path escapes project root: {raw}", path=raw)
            continue
        nxt = cur / part
        if nxt.is_symlink():
            try:
                link_target = os.readlink(nxt)
            except OSError as exc:
                raise PathEscapeError(f"cannot read symlink safely: {raw}", path=raw) from exc
            if os.path.isabs(link_target):
                target_path = Path(os.path.normpath(link_target))
            else:
                target_path = Path(os.path.normpath(str(cur / link_target)))
            if target_path != root_real and not target_path.is_relative_to(root_real):
                raise PathEscapeError(f"symlink escapes project root: {raw}", path=raw)
            cur = _walk_and_verify_hops(root_real, target_path.relative_to(root_real).parts, raw, depth + 1)
        else:
            cur = nxt
    return cur


def ensure_within_root(path: str | Path, root: str | Path) -> Path:
    raw = str(path)
    if not raw or "\x00" in raw:
        raise PathEscapeError(f"invalid empty or NUL path: {raw!r}", path=raw)
    normalized_raw = raw.replace("\\", "/")
    root_norm = Path(os.path.normpath(str(root)))
    root_real = Path(root).resolve(strict=False)

    if _WIN_DRIVE_RE.match(normalized_raw):
        if os.name != "nt":
            raise PathEscapeError(f"absolute drive path escapes root: {raw}", path=raw)

    is_abs = os.path.isabs(raw) or normalized_raw.startswith("/")
    if not is_abs:
        parts = PurePosixPath(normalized_raw).parts
        if ".." in parts:
            raise PathEscapeError(f"parent traversal is forbidden: {raw}", path=raw)
        rel_parts = tuple(p for p in parts if p not in ("", "."))
        cur = _walk_and_verify_hops(root_real, rel_parts, raw)
        return _check_resolved_within(cur, root_real, raw)

    raw_norm = Path(os.path.normpath(raw))
    if ".." in Path(raw).parts:
        _check_resolved_within(raw_norm, root_real, raw)
    rel_parts_abs: tuple[str, ...] | None = None
    for base_candidate in (root_real, root_norm):
        if raw_norm == base_candidate or raw_norm.is_relative_to(base_candidate):
            rel_parts_abs = raw_norm.relative_to(base_candidate).parts
            break
    if rel_parts_abs is not None:
        cur = _walk_and_verify_hops(root_real, rel_parts_abs, raw)
        return _check_resolved_within(cur, root_real, raw)
    return _check_resolved_within(Path(raw), root_real, raw)


def normalize_rel_path(path: str | Path, root: str | Path | None = None) -> str:
    raw = str(path).strip()
    if not raw or "\x00" in raw:
        raise PathEscapeError(f"invalid empty or NUL path: {raw!r}", path=raw)
    unix = raw.replace("\\", "/")

    if _is_raw_absolute(unix):
        if root is None:
            raise PathEscapeError(f"absolute path is forbidden: {raw}", path=raw)
        root_real = Path(root).resolve(strict=False)
        resolved = ensure_within_root(raw, root_real)
        rel = resolved.relative_to(root_real).as_posix()
        if not rel or rel == ".":
            raise PathEscapeError(f"path must refer to a relative entry inside root: {raw}", path=raw)
        return rel

    raw_parts = [p for p in unix.split("/") if p != ""]
    if ".." in raw_parts:
        raise PathEscapeError(f"parent traversal is forbidden: {raw}", path=raw)
    norm = posixpath.normpath(unix)
    if norm in ("", ".", "..") or norm.startswith("../") or norm.startswith("/"):
        raise PathEscapeError(f"invalid relative path: {raw}", path=raw)

    if root is not None:
        root_real = Path(root).resolve(strict=False)
        resolved = ensure_within_root(norm, root_real)
        if resolved.relative_to(root_real).as_posix() == ".":
            raise PathEscapeError(f"path must refer to a relative entry inside root: {raw}", path=raw)
    return norm


def _safe_filename_token(value: str, label: str = "id") -> str:
    if not value or "/" in value or "\\" in value or ".." in value or "\x00" in value:
        raise PathEscapeError(f"unsafe {label} for filename: {value!r}", path=value)
    if not _SAFE_SEGMENT_RE.match(value):
        raise PathEscapeError(f"unsafe {label} characters for filename: {value!r}", path=value)
    return value


def _carrier_path_part(carrier: str) -> str:
    if not isinstance(carrier, str):
        return ""
    stripped = carrier.strip()
    if not stripped or stripped == "-":
        return ""
    head = stripped.split("#", 1)[0].strip()
    if not head or " " in head:
        return ""
    if "/" in head or "\\" in head or _FILE_LIKE_EXT_RE.search(head):
        return head
    return ""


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


def _sorted_by_id(items: Any) -> list[Any]:
    if not isinstance(items, list):
        return []
    if all(isinstance(x, dict) and "id" in x for x in items):
        return sorted((_strip_volatile(x) for x in items), key=lambda x: str(x.get("id", "")))
    return [_strip_volatile(x) for x in items]


def _canonical_semantic_payload(model: dict[str, Any]) -> dict[str, Any]:
    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    raw_domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    domains_canon: dict[str, Any] = {}
    for did in sorted(raw_domains.keys()):
        dobj = raw_domains[did]
        if not isinstance(dobj, dict):
            continue
        dc = _strip_volatile({k: v for k, v in dobj.items() if k not in ("mechanisms", "scenarios")})
        dc["mechanisms"] = _sorted_by_id(dobj.get("mechanisms"))
        dc["scenarios"] = _sorted_by_id(dobj.get("scenarios"))
        domains_canon[did] = dc

    unknown_scopes = manifest.get("unknown_scopes") if isinstance(manifest.get("unknown_scopes"), list) else []
    unknown_canon = sorted(
        (_strip_volatile(s) for s in unknown_scopes),
        key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True),
    )

    edges = arch.get("edges") if isinstance(arch.get("edges"), list) else []
    edges_canon = sorted(
        (_strip_volatile(e) for e in edges),
        key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True),
    )
    forbid = arch.get("forbidden_edges") if isinstance(arch.get("forbidden_edges"), list) else []
    forbid_canon = sorted(
        (_strip_volatile(e) for e in forbid),
        key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True),
    )

    payload: dict[str, Any] = {
        "schema_version": model.get("schema_version", SCHEMA_VERSION),
        "manifest": {
            "schema_version": manifest.get("schema_version", SCHEMA_VERSION),
            "project": manifest.get("project", ""),
            "baseline_state": manifest.get("baseline_state", "empty"),
            "unknown_scopes": unknown_canon,
            "source_summary": _strip_volatile(manifest.get("source_summary") or {}),
        },
        "overview": _strip_volatile(model.get("overview") or {}),
        "concepts": _sorted_by_id(model.get("concepts")),
        "capabilities": _sorted_by_id(model.get("capabilities")),
        "architecture": {
            "strict_edges": bool(arch.get("strict_edges", False)),
            "components": _sorted_by_id(arch.get("components")),
            "edges": edges_canon,
            "forbidden_edges": forbid_canon,
            "state_ownership": _sorted_by_id(arch.get("state_ownership")),
        },
        "data_model": _sorted_by_id(model.get("data_model")),
        "constraints": _sorted_by_id(model.get("constraints")),
        "domains": domains_canon,
        "decisions": _sorted_by_id(model.get("decisions")),
        "evidence": _sorted_by_id(model.get("evidence")),
    }

    specs = model.get("specs")
    if isinstance(specs, list) and specs:
        payload["specs"] = sorted(
            (
                {
                    "id": s.get("id", ""),
                    "capability": s.get("capability", ""),
                    "content_sha256": s.get("content_sha256", ""),
                }
                for s in specs
                if isinstance(s, dict)
            ),
            key=lambda x: x["id"],
        )
    topo = model.get("topology")
    if isinstance(topo, dict) and topo:
        payload["topology"] = {
            "schema_version": topo.get("schema_version"),
            "content_sha256": topo.get("content_sha256", ""),
        }
    return payload


def compute_model_revision(model: dict[str, Any]) -> str:
    canonical = _canonical_semantic_payload(model)
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(encoded)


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


def empty_model(project: str = "", unknown_scopes: list[Any] | None = None) -> dict[str, Any]:
    scopes = _normalize_unknown_scopes(unknown_scopes)
    baseline_state = "partial" if scopes else "empty"
    model: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "manifest": {
            "schema_version": SCHEMA_VERSION,
            "project": project,
            "revision": "",
            "baseline_state": baseline_state,
            "unknown_scopes": scopes,
            "files": [],
            "updated_at": _utc_now(),
            "source_summary": {},
        },
        "overview": {},
        "concepts": [],
        "capabilities": [],
        "architecture": {
            "components": [],
            "edges": [],
            "forbidden_edges": [],
            "state_ownership": [],
        },
        "data_model": [],
        "constraints": [],
        "domains": {},
        "decisions": [],
        "evidence": [],
        "specs": [],
        "topology": None,
    }
    model["manifest"]["revision"] = compute_model_revision(model)
    return model


def _load_specs(root: Path) -> list[dict[str, Any]]:
    specs_root = root / SPECS_DIR_REL
    if not specs_root.exists():
        return []
    ensure_within_root(SPECS_DIR_REL, root)
    specs: list[dict[str, Any]] = []
    for child in sorted(specs_root.iterdir(), key=lambda p: p.name):
        spec_file = child / "spec.md"
        if not child.is_dir() or not spec_file.is_file():
            continue
        resolved = ensure_within_root(spec_file, root)
        rel_path = resolved.relative_to(root.resolve(strict=False)).as_posix()
        text = resolved.read_text(encoding="utf-8", errors="replace")
        title = child.name
        requirements: list[dict[str, Any]] = []
        scenarios: list[str] = []
        for line in text.splitlines():
            m_title = _SPEC_TITLE_RE.match(line)
            if m_title and title == child.name:
                title = m_title.group(1).strip()
                continue
            m_req = _SPEC_REQ_RE.match(line)
            if m_req:
                requirements.append({
                    "title": m_req.group(1).strip(),
                    "contract_ref": (m_req.group(2) or "").strip(),
                })
                continue
            m_sc = _SPEC_SCENARIO_RE.match(line)
            if m_sc:
                scenarios.append(m_sc.group(1).strip())
        specs.append({
            "id": f"spec:{child.name}",
            "kind": "spec",
            "capability": child.name,
            "path": rel_path,
            "title": title,
            "requirements": requirements,
            "scenarios": scenarios,
            "content_sha256": _sha256_file(resolved),
        })
    return specs


def _load_topology(root: Path) -> dict[str, Any] | None:
    topo_path = root / TOPOLOGY_REL
    if not topo_path.exists() and not topo_path.is_symlink():
        return None
    resolved = ensure_within_root(topo_path, root)
    if not resolved.is_file():
        return None
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return None
    return {
        "path": TOPOLOGY_REL,
        "schema_version": raw.get("schema_version"),
        "modules": list(raw.get("modules") or []),
        "forbidden_edges": list(raw.get("forbidden_edges") or []),
        "state_ownership": list(raw.get("state_ownership") or []),
        "laws": list(raw.get("laws") or []),
        "content_sha256": _sha256_file(resolved),
    }


def _iter_first_class_objects(model: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    entries: list[tuple[str, str, dict[str, Any]]] = []
    for i, obj in enumerate(model.get("concepts") or []):
        if isinstance(obj, dict):
            entries.append(("concept", f"concepts[{i}]", obj))
    for i, obj in enumerate(model.get("capabilities") or []):
        if isinstance(obj, dict):
            entries.append(("capability", f"capabilities[{i}]", obj))
    arch = model.get("architecture") or {}
    if isinstance(arch, dict):
        for i, obj in enumerate(arch.get("components") or []):
            if isinstance(obj, dict):
                entries.append(("component", f"architecture.components[{i}]", obj))
    for i, obj in enumerate(model.get("data_model") or []):
        if isinstance(obj, dict):
            entries.append(("data_object", f"data_model[{i}]", obj))
    for i, obj in enumerate(model.get("constraints") or []):
        if isinstance(obj, dict):
            entries.append(("constraint", f"constraints[{i}]", obj))
    domains = model.get("domains") or {}
    if isinstance(domains, dict):
        for did in sorted(domains.keys()):
            dobj = domains[did]
            if isinstance(dobj, dict):
                entries.append(("domain", f"domains.{did}", dobj))
                for j, mech in enumerate(dobj.get("mechanisms") or []):
                    if isinstance(mech, dict):
                        entries.append(("mechanism", f"domains.{did}.mechanisms[{j}]", mech))
                for j, sc in enumerate(dobj.get("scenarios") or []):
                    if isinstance(sc, dict):
                        entries.append(("scenario", f"domains.{did}.scenarios[{j}]", sc))
    for i, obj in enumerate(model.get("decisions") or []):
        if isinstance(obj, dict):
            entries.append(("decision", f"decisions[{i}]", obj))
    for i, obj in enumerate(model.get("evidence") or []):
        if isinstance(obj, dict):
            entries.append(("evidence", f"evidence[{i}]", obj))
    return entries


def _validate_path_value(
    raw_path: str,
    *,
    root: Path | None,
    errors: list[dict[str, Any]],
    object_id: str,
    field: str,
) -> bool:
    if not raw_path:
        return True
    try:
        normalize_rel_path(raw_path, root)
        return True
    except PathEscapeError as exc:
        errors.append(_make_error("path_escape", str(exc), object_id=object_id, field=field, path=raw_path))
        return False


def _validate_provenance(
    obj: dict[str, Any],
    *,
    oid: str,
    location: str,
    errors: list[dict[str, Any]],
) -> None:
    prov = obj.get("provenance")
    if not isinstance(prov, dict):
        errors.append(_make_error("missing_field", f"{location} missing provenance object", object_id=oid, field="provenance"))
        return
    for key in ("source_kind", "contributor", "origin"):
        if not isinstance(prov.get(key), str) or not prov[key].strip():
            errors.append(
                _make_error(
                    "missing_field",
                    f"{location} missing provenance.{key}",
                    object_id=oid,
                    field=f"provenance.{key}",
                )
            )


def _check_refs(
    refs: Any,
    known_ids: set[str],
    *,
    errors: list[dict[str, Any]],
    object_id: str,
    field: str,
    prefix_required: str | None = None,
) -> None:
    if refs is None:
        return
    values = [refs] if isinstance(refs, str) else (refs if isinstance(refs, list) else [])
    for val in values:
        if not isinstance(val, str):
            continue
        rid = val.strip()
        if not rid or rid == "-":
            continue
        if prefix_required is not None and not rid.startswith(prefix_required):
            continue
        if rid not in known_ids:
            errors.append(
                _make_error(
                    "dangling_ref",
                    f"{object_id}.{field} references unknown id: {rid}",
                    object_id=object_id,
                    field=field,
                    ref=rid,
                )
            )


def validate_model(model: dict[str, Any], root: Path | str | None = None) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    root_path = Path(root).resolve(strict=False) if root is not None else None

    if not isinstance(model, dict):
        errors.append(_make_error("invalid_model", "model must be a dict"))
        return {
            "ok": False,
            "errors": errors,
            "warnings": warnings,
            "summary": {
                "baseline_state": "",
                "unknown_scopes_count": 0,
                "object_count": 0,
                "counts_by_kind": {},
                "error_count": len(errors),
                "warning_count": 0,
            },
        }

    schema_ver = model.get("schema_version")
    if type(schema_ver) is not int or schema_ver != SCHEMA_VERSION:
        errors.append(
            _make_error(
                "invalid_schema_version",
                f"schema_version must be integer {SCHEMA_VERSION}, got {schema_ver!r}",
                field="schema_version",
            )
        )

    manifest = model.get("manifest")
    if not isinstance(manifest, dict):
        errors.append(_make_error("missing_field", "missing manifest object", field="manifest"))
        manifest = {}

    m_ver = manifest.get("schema_version")
    if type(m_ver) is not int or m_ver != SCHEMA_VERSION:
        errors.append(
            _make_error(
                "invalid_schema_version",
                f"manifest.schema_version must be integer {SCHEMA_VERSION}, got {m_ver!r}",
                field="manifest.schema_version",
            )
        )

    baseline_state = manifest.get("baseline_state")
    if baseline_state not in BASELINE_STATES:
        errors.append(
            _make_error(
                "invalid_baseline_state",
                f"manifest.baseline_state must be one of {BASELINE_STATES}, got {baseline_state!r}",
                field="manifest.baseline_state",
            )
        )

    unknown_scopes = manifest.get("unknown_scopes")
    if not isinstance(unknown_scopes, list):
        errors.append(_make_error("missing_field", "manifest.unknown_scopes must be a list", field="manifest.unknown_scopes"))
        unknown_scopes = []
    else:
        for idx, scope in enumerate(unknown_scopes):
            if isinstance(scope, str):
                if not scope.strip():
                    errors.append(_make_error("missing_field", f"unknown_scopes[{idx}] is empty", field=f"manifest.unknown_scopes[{idx}]"))
            elif isinstance(scope, dict):
                if not isinstance(scope.get("scope"), str) or not scope["scope"].strip():
                    errors.append(_make_error("missing_field", f"unknown_scopes[{idx}] missing scope", field=f"manifest.unknown_scopes[{idx}].scope"))
            else:
                errors.append(_make_error("missing_field", f"unknown_scopes[{idx}] must be str or dict", field=f"manifest.unknown_scopes[{idx}]"))

    has_objects = _model_has_objects(model)
    if baseline_state == "empty":
        if has_objects:
            errors.append(
                _make_error(
                    "baseline_state_mismatch",
                    "baseline_state='empty' cannot contain modeled objects",
                    field="manifest.baseline_state",
                )
            )
        if unknown_scopes:
            errors.append(
                _make_error(
                    "baseline_state_mismatch",
                    "baseline_state='empty' must not declare unknown_scopes; use 'partial'",
                    field="manifest.baseline_state",
                )
            )
    elif baseline_state == "partial":
        if not unknown_scopes:
            errors.append(
                _make_error(
                    "baseline_state_mismatch",
                    "baseline_state='partial' requires non-empty unknown_scopes",
                    field="manifest.unknown_scopes",
                )
            )
    elif baseline_state == "complete":
        if unknown_scopes:
            errors.append(
                _make_error(
                    "baseline_state_mismatch",
                    "baseline_state='complete' cannot declare unknown_scopes; use 'partial'",
                    field="manifest.unknown_scopes",
                )
            )
        if not has_objects:
            errors.append(
                _make_error(
                    "baseline_state_mismatch",
                    "baseline_state='complete' cannot be empty; use 'empty'",
                    field="manifest.baseline_state",
                )
            )

    manifest_files = manifest.get("files")
    if manifest_files is None:
        manifest_files = []
    if not isinstance(manifest_files, list):
        errors.append(_make_error("missing_field", "manifest.files must be a list", field="manifest.files"))
    else:
        model_dir = (root_path / MODEL_DIR_REL).resolve(strict=False) if root_path is not None else None
        for idx, rel in enumerate(manifest_files):
            if not isinstance(rel, str) or not rel.strip():
                errors.append(_make_error("missing_field", f"manifest.files[{idx}] must be a non-empty string", field=f"manifest.files[{idx}]"))
                continue
            try:
                norm_rel = normalize_rel_path(rel, model_dir)
                if root_path is not None:
                    ensure_within_root(f"{MODEL_DIR_REL}/{norm_rel}", root_path)
            except PathEscapeError as exc:
                errors.append(_make_error("path_escape", str(exc), field=f"manifest.files[{idx}]", path=rel))

    entries = _iter_first_class_objects(model)
    seen_ids: dict[str, str] = {}
    counts_by_kind: dict[str, int] = {}
    for expected_kind, location, obj in entries:
        oid = obj.get("id")
        if not isinstance(oid, str) or not oid.strip():
            errors.append(_make_error("missing_field", f"{location} missing id", field=f"{location}.id"))
            continue
        okind = obj.get("kind")
        if not isinstance(okind, str) or not okind.strip():
            errors.append(_make_error("missing_field", f"{location} missing kind", object_id=oid, field="kind"))
        else:
            counts_by_kind[okind] = counts_by_kind.get(okind, 0) + 1
            if okind != expected_kind:
                warnings.append(
                    _make_error(
                        "kind_mismatch",
                        f"{location} has kind={okind!r}, expected {expected_kind!r}",
                        object_id=oid,
                        field="kind",
                    )
                )
        if oid in seen_ids:
            errors.append(
                _make_error(
                    "duplicate_id",
                    f"duplicate id '{oid}' found at {seen_ids[oid]} and {location}",
                    object_id=oid,
                    field="id",
                )
            )
        else:
            seen_ids[oid] = location

        _validate_provenance(obj, oid=oid, location=location, errors=errors)

        if expected_kind == "domain":
            if not (obj.get("title") or obj.get("responsibility")):
                errors.append(_make_error("missing_field", f"{oid} missing title/responsibility", object_id=oid, field="responsibility"))
        elif expected_kind == "concept":
            if not (obj.get("title") or obj.get("summary")):
                errors.append(_make_error("missing_field", f"{oid} missing title/summary", object_id=oid, field="title"))
        elif expected_kind == "component":
            if not (obj.get("label") or obj.get("role")):
                errors.append(_make_error("missing_field", f"{oid} missing label/role", object_id=oid, field="label"))
        elif expected_kind == "decision":
            if not obj.get("title"):
                errors.append(_make_error("missing_field", f"{oid} missing title", object_id=oid, field="title"))
            if not obj.get("decision"):
                errors.append(_make_error("missing_field", f"{oid} missing decision", object_id=oid, field="decision"))
            try:
                _safe_filename_token(oid, "decision id")
            except PathEscapeError as exc:
                errors.append(_make_error("path_escape", str(exc), object_id=oid, field="id", path=oid))
        elif expected_kind in ("scenario", "mechanism"):
            if not obj.get("title"):
                errors.append(_make_error("missing_field", f"{oid} missing title", object_id=oid, field="title"))
        elif expected_kind == "constraint":
            if not (obj.get("title") or obj.get("then")):
                errors.append(_make_error("missing_field", f"{oid} missing title/then", object_id=oid, field="title"))
        elif expected_kind == "evidence":
            if not obj.get("evidence_type"):
                errors.append(_make_error("missing_field", f"{oid} missing evidence_type", object_id=oid, field="evidence_type"))
            ev_status = obj.get("status")
            if ev_status not in EVIDENCE_STATUSES:
                errors.append(
                    _make_error(
                        "invalid_evidence_status",
                        f"{oid} invalid status {ev_status!r}",
                        object_id=oid,
                        field="status",
                    )
                )

    specs = model.get("specs") if isinstance(model.get("specs"), list) else []
    spec_ids = {s["id"] for s in specs if isinstance(s, dict) and isinstance(s.get("id"), str)}
    for s in specs:
        if isinstance(s, dict) and s.get("path"):
            _validate_path_value(str(s["path"]), root=root_path, errors=errors, object_id=str(s.get("id", "")), field="path")

    topo = model.get("topology") if isinstance(model.get("topology"), dict) else None
    topo_mod_ids: set[str] = set()
    topo_node_ids: set[str] = set()
    if topo:
        if topo.get("path"):
            _validate_path_value(str(topo["path"]), root=root_path, errors=errors, object_id="topology", field="path")
        for m in topo.get("modules") or []:
            if isinstance(m, dict) and isinstance(m.get("id"), str):
                topo_mod_ids.add(m["id"])
                topo_node_ids.add(f"topo:{m['id']}")

    domain_ids = {k for k in (model.get("domains") or {}).keys()} if isinstance(model.get("domains"), dict) else set()
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    component_ids = {
        c["id"]
        for c in (arch.get("components") or [])
        if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"].strip()
    }
    known_ids = set(seen_ids.keys()) | spec_ids | topo_node_ids

    for obj in model.get("concepts") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        if obj.get("domain"):
            _check_refs(obj["domain"], domain_ids, errors=errors, object_id=oid, field="domain")
        _check_refs(obj.get("related"), known_ids, errors=errors, object_id=oid, field="related")
        _check_refs(obj.get("evidence"), known_ids, errors=errors, object_id=oid, field="evidence")

    for obj in model.get("capabilities") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        if obj.get("domain"):
            _check_refs(obj["domain"], domain_ids, errors=errors, object_id=oid, field="domain")
        if obj.get("spec_ref"):
            _check_refs(obj["spec_ref"], spec_ids, errors=errors, object_id=oid, field="spec_ref", prefix_required="spec:")
        _check_refs(obj.get("components"), component_ids, errors=errors, object_id=oid, field="components")
        _check_refs(obj.get("scenarios"), known_ids, errors=errors, object_id=oid, field="scenarios")
        _check_refs(obj.get("contracts"), known_ids, errors=errors, object_id=oid, field="contracts")
        _check_refs(obj.get("evidence"), known_ids, errors=errors, object_id=oid, field="evidence")

    for obj in arch.get("components") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        if obj.get("path_prefix"):
            _validate_path_value(str(obj["path_prefix"]), root=root_path, errors=errors, object_id=oid, field="path_prefix")
        for sf in obj.get("source_files") or []:
            if isinstance(sf, str) and sf:
                _validate_path_value(sf, root=root_path, errors=errors, object_id=oid, field="source_files")
        if obj.get("domain"):
            _check_refs(obj["domain"], domain_ids, errors=errors, object_id=oid, field="domain")
        if obj.get("topology_ref") and topo is not None:
            tref = str(obj["topology_ref"]).strip()
            bare = tref[5:] if tref.startswith("topo:") else tref
            if bare and bare not in topo_mod_ids:
                errors.append(_make_error("dangling_ref", f"{oid}.topology_ref unknown module: {tref}", object_id=oid, field="topology_ref", ref=tref))
        _check_refs(obj.get("evidence"), known_ids, errors=errors, object_id=oid, field="evidence")

    for idx, edge in enumerate(arch.get("edges") or []):
        if not isinstance(edge, dict):
            continue
        eid = f"architecture.edges[{idx}]"
        if edge.get("from"):
            _check_refs(edge["from"], component_ids, errors=errors, object_id=eid, field="from")
        if edge.get("to"):
            _check_refs(edge["to"], component_ids, errors=errors, object_id=eid, field="to")

    for idx, edge in enumerate(arch.get("forbidden_edges") or []):
        if not isinstance(edge, dict):
            continue
        eid = f"architecture.forbidden_edges[{idx}]"
        if edge.get("from"):
            _check_refs(edge["from"], component_ids, errors=errors, object_id=eid, field="from")
        if edge.get("to"):
            _check_refs(edge["to"], component_ids, errors=errors, object_id=eid, field="to")

    for idx, st in enumerate(arch.get("state_ownership") or []):
        if not isinstance(st, dict):
            continue
        sid = str(st.get("id") or f"architecture.state_ownership[{idx}]")
        cpath = _carrier_path_part(str(st.get("carrier") or ""))
        if cpath:
            _validate_path_value(cpath, root=root_path, errors=errors, object_id=sid, field="carrier")
        if st.get("owner_module"):
            _check_refs(st["owner_module"], component_ids, errors=errors, object_id=sid, field="owner_module")
        if st.get("data_ref"):
            _check_refs(st["data_ref"], known_ids, errors=errors, object_id=sid, field="data_ref")

    for obj in model.get("data_model") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        cpath = _carrier_path_part(str(obj.get("carrier") or ""))
        if cpath:
            _validate_path_value(cpath, root=root_path, errors=errors, object_id=oid, field="carrier")
        if obj.get("domain"):
            _check_refs(obj["domain"], domain_ids, errors=errors, object_id=oid, field="domain")
        if obj.get("owner_module"):
            _check_refs(obj["owner_module"], component_ids, errors=errors, object_id=oid, field="owner_module")
        _check_refs(obj.get("evidence"), known_ids, errors=errors, object_id=oid, field="evidence")

    for obj in model.get("constraints") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        if obj.get("domain"):
            _check_refs(obj["domain"], domain_ids, errors=errors, object_id=oid, field="domain")
        _check_refs(obj.get("components"), component_ids, errors=errors, object_id=oid, field="components")
        _check_refs(obj.get("decisions"), known_ids, errors=errors, object_id=oid, field="decisions")
        _check_refs(obj.get("scenarios"), known_ids, errors=errors, object_id=oid, field="scenarios")
        _check_refs(obj.get("mechanisms"), known_ids, errors=errors, object_id=oid, field="mechanisms")
        _check_refs(obj.get("evidence"), known_ids, errors=errors, object_id=oid, field="evidence")

    if isinstance(model.get("domains"), dict):
        for did, dobj in sorted(model["domains"].items()):
            if not isinstance(dobj, dict):
                continue
            try:
                _safe_filename_token(did, "domain id")
            except PathEscapeError as exc:
                errors.append(_make_error("path_escape", str(exc), object_id=did, field="id", path=did))
            _check_refs(dobj.get("depends_on"), domain_ids, errors=errors, object_id=did, field="depends_on")
            _check_refs(dobj.get("components"), component_ids, errors=errors, object_id=did, field="components")
            _check_refs(dobj.get("concepts"), known_ids, errors=errors, object_id=did, field="concepts")
            _check_refs(dobj.get("contracts"), known_ids, errors=errors, object_id=did, field="contracts")
            _check_refs(dobj.get("decisions"), known_ids, errors=errors, object_id=did, field="decisions")
            _check_refs(dobj.get("evidence"), known_ids, errors=errors, object_id=did, field="evidence")
            _check_refs(dobj.get("specs"), spec_ids, errors=errors, object_id=did, field="specs", prefix_required="spec:")
            for leaf in dobj.get("leaves") or []:
                if isinstance(leaf, dict):
                    for tpath in leaf.get("touches") or []:
                        if isinstance(tpath, str) and tpath:
                            _validate_path_value(tpath, root=root_path, errors=errors, object_id=str(leaf.get("id", did)), field="touches")

            for mech in dobj.get("mechanisms") or []:
                if not isinstance(mech, dict):
                    continue
                mid = str(mech.get("id", ""))
                if mech.get("domain"):
                    _check_refs(mech["domain"], domain_ids, errors=errors, object_id=mid, field="domain")
                _check_refs(mech.get("components"), component_ids, errors=errors, object_id=mid, field="components")
                _check_refs(mech.get("contracts"), known_ids, errors=errors, object_id=mid, field="contracts")
                _check_refs(mech.get("decisions"), known_ids, errors=errors, object_id=mid, field="decisions")
                _check_refs(mech.get("scenarios"), known_ids, errors=errors, object_id=mid, field="scenarios")
                _check_refs(mech.get("evidence"), known_ids, errors=errors, object_id=mid, field="evidence")
                if mech.get("diagram_ref"):
                    _check_refs(mech["diagram_ref"], known_ids, errors=errors, object_id=mid, field="diagram_ref")
                mech_steps = mech.get("steps")
                if isinstance(mech_steps, list):
                    for sidx, step in enumerate(mech_steps):
                        if isinstance(step, dict) and step.get("actor_component"):
                            _check_refs(
                                step["actor_component"],
                                component_ids,
                                errors=errors,
                                object_id=mid,
                                field=f"steps[{sidx}].actor_component",
                            )
                if mech.get("invariant_refs"):
                    _check_refs(
                        mech["invariant_refs"],
                        known_ids,
                        errors=errors,
                        object_id=mid,
                        field="invariant_refs",
                    )

            for sc in dobj.get("scenarios") or []:
                if not isinstance(sc, dict):
                    continue
                sid = str(sc.get("id", ""))
                if sc.get("domain"):
                    _check_refs(sc["domain"], domain_ids, errors=errors, object_id=sid, field="domain")
                _check_refs(sc.get("components"), component_ids, errors=errors, object_id=sid, field="components")
                _check_refs(sc.get("mechanisms"), known_ids, errors=errors, object_id=sid, field="mechanisms")
                _check_refs(sc.get("contracts"), known_ids, errors=errors, object_id=sid, field="contracts")
                _check_refs(sc.get("decisions"), known_ids, errors=errors, object_id=sid, field="decisions")
                _check_refs(sc.get("evidence"), known_ids, errors=errors, object_id=sid, field="evidence")
                _check_refs(sc.get("specs"), spec_ids, errors=errors, object_id=sid, field="specs", prefix_required="spec:")

    for obj in model.get("decisions") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        if obj.get("domain"):
            _check_refs(obj["domain"], domain_ids, errors=errors, object_id=oid, field="domain")
        _check_refs(obj.get("relates_to"), known_ids, errors=errors, object_id=oid, field="relates_to")
        _check_refs(obj.get("components"), component_ids, errors=errors, object_id=oid, field="components")
        _check_refs(obj.get("contracts"), known_ids, errors=errors, object_id=oid, field="contracts")
        _check_refs(obj.get("scenarios"), known_ids, errors=errors, object_id=oid, field="scenarios")
        _check_refs(obj.get("evidence"), known_ids, errors=errors, object_id=oid, field="evidence")

    for obj in model.get("evidence") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id", ""))
        vk = obj.get("verification_kind")
        vk_str = ""
        if vk is not None and str(vk).strip() != "":
            vk_str = str(vk)
            if vk_str not in VERIFICATION_KINDS:
                errors.append(
                    _make_error(
                        "invalid_verification_kind",
                        f"{oid} invalid verification_kind {vk!r}",
                        object_id=oid,
                        field="verification_kind",
                    )
                )
        ev_type = str(obj.get("evidence_type") or "")
        ev_status = obj.get("status")
        if vk_str == "behavior_tested" or (ev_type in ("command", "test") and ev_status == "verified"):
            receipt_eval = _evaluate_execution_receipt(obj, root_path)
            if not receipt_eval["passed"]:
                errors.append(
                    _make_error(
                        "unverified_command_evidence",
                        f"{oid} {receipt_eval['message']}",
                        object_id=oid,
                        field="execution_receipt",
                    )
                )
        ev_path = str(obj.get("path") or "").strip()
        if ev_path:
            safe = _validate_path_value(ev_path, root=root_path, errors=errors, object_id=oid, field="path")
            if safe and root_path is not None and obj.get("status") == "verified":
                resolved = ensure_within_root(ev_path, root_path)
                if not resolved.exists():
                    errors.append(
                        _make_error(
                            "missing_evidence_file",
                            f"{oid} is marked verified but file does not exist: {ev_path}",
                            object_id=oid,
                            field="path",
                            path=ev_path,
                        )
                    )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "baseline_state": baseline_state,
            "unknown_scopes_count": len(unknown_scopes),
            "object_count": len(seen_ids),
            "counts_by_kind": dict(sorted(counts_by_kind.items())),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    }


def _collect_object_refs(obj: dict[str, Any]) -> dict[str, list[str]]:
    refs: dict[str, list[str]] = {}
    scalar_fields = ("domain", "spec_ref", "topology_ref", "owner_module", "data_ref", "diagram_ref")
    list_fields = (
        "related",
        "relates_to",
        "depends_on",
        "components",
        "concepts",
        "mechanisms",
        "scenarios",
        "contracts",
        "decisions",
        "evidence",
        "specs",
        "invariant_refs",
    )
    for field in scalar_fields:
        val = obj.get(field)
        if isinstance(val, str) and val.strip() and val.strip() != "-":
            refs[field] = [val.strip()]
    for field in list_fields:
        vals = _ensure_str_list(obj.get(field))
        if vals:
            refs[field] = _dedupe_sorted(vals)
    steps = obj.get("steps")
    if isinstance(steps, list):
        actors = [
            step["actor_component"].strip()
            for step in steps
            if isinstance(step, dict)
            and isinstance(step.get("actor_component"), str)
            and step["actor_component"].strip()
            and step["actor_component"].strip() != "-"
        ]
        if actors:
            refs["components"] = _dedupe_sorted(refs.get("components", []) + actors)
    return refs


def index_model(model: dict[str, Any]) -> dict[str, Any]:
    by_id: dict[str, dict[str, Any]] = {}
    by_kind: dict[str, list[str]] = {}
    by_domain: dict[str, list[str]] = {}
    forward_refs: dict[str, dict[str, list[str]]] = {}
    reverse_sets: dict[str, set[tuple[str, str]]] = {}

    for _expected_kind, _location, obj in _iter_first_class_objects(model):
        oid = obj.get("id")
        if not isinstance(oid, str) or not oid:
            continue
        by_id[oid] = obj
        kind = str(obj.get("kind") or _expected_kind)
        by_kind.setdefault(kind, []).append(oid)
        domain = obj.get("domain")
        if isinstance(domain, str) and domain:
            by_domain.setdefault(domain, []).append(oid)
        elif kind == "domain":
            by_domain.setdefault(oid, []).append(oid)

    for spec in model.get("specs") or []:
        if isinstance(spec, dict) and isinstance(spec.get("id"), str) and spec["id"]:
            by_id[spec["id"]] = spec
            by_kind.setdefault("spec", []).append(spec["id"])

    topo = model.get("topology")
    if isinstance(topo, dict):
        for mod in topo.get("modules") or []:
            if isinstance(mod, dict) and isinstance(mod.get("id"), str) and mod["id"]:
                tid = f"topo:{mod['id']}"
                entry = dict(mod)
                entry.setdefault("kind", "topology_module")
                entry["topology_id"] = mod["id"]
                entry["id"] = tid
                by_id[tid] = entry
                by_kind.setdefault("topology_module", []).append(tid)

    for oid, obj in sorted(by_id.items()):
        frefs = _collect_object_refs(obj)
        if frefs:
            forward_refs[oid] = frefs
            for field, targets in frefs.items():
                for target in targets:
                    if target in by_id:
                        reverse_sets.setdefault(target, set()).add((oid, field))

    return {
        "by_id": by_id,
        "by_kind": {k: sorted(set(v)) for k, v in sorted(by_kind.items())},
        "by_domain": {k: sorted(set(v)) for k, v in sorted(by_domain.items())},
        "forward_refs": forward_refs,
        "reverse_refs": {
            k: [{"from_id": src, "field": fld} for src, fld in sorted(v)]
            for k, v in sorted(reverse_sets.items())
        },
    }


def query_model(
    model: dict[str, Any],
    object_id: str | None = None,
    *,
    kind: str | None = None,
    domain: str | None = None,
    text: str | None = None,
) -> dict[str, Any]:
    idx = index_model(model)
    if object_id is not None:
        obj = idx["by_id"].get(object_id)
        if obj is None:
            return {"items": [], "relations": {"outbound": {}, "inbound": []}, "total": 0}
        return {
            "items": [obj],
            "relations": {
                "outbound": idx["forward_refs"].get(object_id, {}),
                "inbound": idx["reverse_refs"].get(object_id, []),
            },
            "total": 1,
        }

    if kind is not None:
        candidates = [idx["by_id"][oid] for oid in idx["by_kind"].get(kind, [])]
    elif domain is not None:
        candidates = [idx["by_id"][oid] for oid in idx["by_domain"].get(domain, [])]
    else:
        candidates = [idx["by_id"][oid] for oid in sorted(idx["by_id"].keys())]

    if domain is not None:
        candidates = [
            obj
            for obj in candidates
            if obj.get("domain") == domain or (obj.get("kind") == "domain" and obj.get("id") == domain)
        ]

    if text:
        needle = text.lower()
        candidates = [
            obj
            for obj in candidates
            if needle in json.dumps(obj, ensure_ascii=False, sort_keys=True).lower()
        ]

    candidates.sort(key=lambda obj: str(obj.get("id", "")))
    return {
        "items": candidates,
        "relations": {
            "outbound": {obj["id"]: idx["forward_refs"].get(obj["id"], {}) for obj in candidates},
            "inbound": [
                {"to_id": obj["id"], **rel}
                for obj in candidates
                for rel in idx["reverse_refs"].get(obj["id"], [])
            ],
        },
        "total": len(candidates),
    }


def trace_object(model: dict[str, Any], object_id: str, *, root: Path | str | None = None) -> dict[str, Any]:
    return trace_indexed_object(index_model(model), object_id, root=root)


def trace_indexed_object(idx: dict[str, Any], object_id: str, *, root: Path | str | None = None) -> dict[str, Any]:
    by_id = idx["by_id"]
    if object_id not in by_id:
        raise KeyError(f"unknown model object: {object_id}")

    root_path = Path(root).resolve(strict=False) if root is not None else None
    trace_fields = (
        "components",
        "mechanisms",
        "scenarios",
        "contracts",
        "decisions",
        "evidence",
        "specs",
        "relates_to",
        "related",
        "diagram_ref",
        "topology_ref",
        "spec_ref",
        "owner_module",
        "data_ref",
        "invariant_refs",
    )
    reverse_expand_kinds = frozenset({"component", "constraint", "decision", "mechanism", "concept", "scenario"})
    reverse_source_kinds = frozenset({"scenario", "mechanism", "constraint", "decision"})

    visited: set[str] = {object_id}
    queue: list[str] = [object_id]
    chain: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    while queue:
        cur_id = queue.pop(0)
        cur_obj = by_id[cur_id]
        cur_kind = str(cur_obj.get("kind") or "")
        frefs = idx["forward_refs"].get(cur_id, {})
        for field in trace_fields:
            for target in frefs.get(field, []):
                if field == "topology_ref" and not target.startswith("topo:"):
                    target = f"topo:{target}"
                if target not in by_id:
                    continue
                edge_key = (cur_id, field, target)
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    chain.append({"from": cur_id, "field": field, "to": target})
                if target not in visited:
                    visited.add(target)
                    queue.append(target)

        if cur_kind in reverse_expand_kinds:
            for rev in idx["reverse_refs"].get(cur_id, []):
                src_id = rev["from_id"]
                src_kind = str(by_id[src_id].get("kind") or "")
                if src_kind not in reverse_source_kinds:
                    continue
                if cur_kind == "scenario" and src_kind not in ("mechanism", "constraint", "decision"):
                    continue
                edge_key = (src_id, rev["field"], cur_id)
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    chain.append({"from": src_id, "field": rev["field"], "to": cur_id})
                if src_id not in visited:
                    visited.add(src_id)
                    queue.append(src_id)

    bucket_map: dict[str, list[dict[str, Any]]] = {
        "scenarios": [],
        "mechanisms": [],
        "components": [],
        "contracts": [],
        "decisions": [],
        "evidence": [],
        "specs": [],
        "topology_modules": [],
    }
    kind_to_bucket = {
        "scenario": "scenarios",
        "mechanism": "mechanisms",
        "component": "components",
        "constraint": "contracts",
        "decision": "decisions",
        "evidence": "evidence",
        "spec": "specs",
        "topology_module": "topology_modules",
    }
    for vid in sorted(visited):
        obj = by_id[vid]
        bucket = kind_to_bucket.get(str(obj.get("kind") or ""))
        if bucket:
            bucket_map[bucket].append(obj)

    source_files_set: set[str] = set()
    source_details: dict[str, dict[str, Any]] = {}
    missing_evidence: list[dict[str, Any]] = []

    def _record_source_file(rel: str, *, status: str = "", sha: str = "") -> None:
        if not rel:
            return
        if root_path is not None:
            resolved = ensure_within_root(rel, root_path)
            exists = resolved.is_file()
            norm = resolved.relative_to(root_path).as_posix()
            actual_sha = sha or (_sha256_file(resolved) if exists else "")
            source_files_set.add(norm)
            prev = source_details.get(norm)
            if prev is None or (not prev.get("content_sha256") and actual_sha):
                source_details[norm] = {
                    "path": norm,
                    "exists": exists,
                    "status": status or ("verified" if exists else "missing"),
                    "content_sha256": actual_sha,
                }
        else:
            norm = normalize_rel_path(rel)
            source_files_set.add(norm)
            prev = source_details.get(norm)
            if prev is None or (not prev.get("content_sha256") and sha):
                source_details[norm] = {
                    "path": norm,
                    "exists": None,
                    "status": status or "unknown",
                    "content_sha256": sha,
                }

    for comp in bucket_map["components"]:
        pp = str(comp.get("path_prefix") or "").strip()
        if pp:
            _record_source_file(pp)
        for sf in comp.get("source_files") or []:
            if isinstance(sf, str) and sf.strip():
                _record_source_file(sf.strip())

    for spec in bucket_map["specs"]:
        sp = str(spec.get("path") or "").strip()
        if sp:
            _record_source_file(sp, status="verified", sha=str(spec.get("content_sha256") or ""))

    for ev in bucket_map["evidence"]:
        ev_type = str(ev.get("evidence_type") or "")
        ev_path = str(ev.get("path") or "").strip()
        ev_status = str(ev.get("status") or "")
        ev_sha = str(ev.get("content_sha256") or "")
        if ev_path and ev_type in ("source", "test", "config", "doc", "spec", "topology"):
            _record_source_file(ev_path, status=ev_status, sha=ev_sha)
        file_missing = False
        if ev_path and root_path is not None:
            resolved = ensure_within_root(ev_path, root_path)
            file_missing = not resolved.exists()
        if ev_status in ("missing", "stale") or file_missing:
            missing_evidence.append({
                "id": ev.get("id", ""),
                "path": ev_path,
                "command": str(ev.get("command") or ""),
                "status": "missing" if file_missing else ev_status,
                "reason": str(ev.get("note") or ("file not found in project root" if file_missing else f"evidence status is {ev_status}")),
            })

    return {
        "root_id": object_id,
        "root_object": by_id[object_id],
        "scenarios": bucket_map["scenarios"],
        "mechanisms": bucket_map["mechanisms"],
        "components": bucket_map["components"],
        "source_files": sorted(source_files_set),
        "source_details": [source_details[p] for p in sorted(source_details.keys())],
        "contracts": bucket_map["contracts"],
        "decisions": bucket_map["decisions"],
        "evidence": bucket_map["evidence"],
        "specs": bucket_map["specs"],
        "topology_modules": bucket_map["topology_modules"],
        "missing_evidence": missing_evidence,
        "chain": chain,
    }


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


def _read_model_file(path: Path, rel: str) -> Any:
    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        raise ModelValidationError(
            f"unsupported YAML model file (JSON required in stdlib-only runtime): {rel}",
            errors=[_make_error("unsupported_format", f"YAML file is not supported: {rel}", path=rel)],
        )
    raw = path.read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ModelValidationError(
            f"invalid JSON in model file {rel}: {exc}",
            errors=[_make_error("invalid_json", str(exc), path=rel)],
        ) from exc


def _plan_persistence_files(model: dict[str, Any]) -> dict[str, Any]:
    planned: dict[str, Any] = {}
    overview = model.get("overview")
    if isinstance(overview, dict) and overview:
        planned["overview.json"] = overview
    concepts = model.get("concepts")
    if isinstance(concepts, list) and concepts:
        planned["concepts.json"] = concepts
    capabilities = model.get("capabilities")
    if isinstance(capabilities, list) and capabilities:
        planned["capabilities.json"] = capabilities
    arch = model.get("architecture")
    if isinstance(arch, dict) and (
        any(arch.get(k) for k in ("components", "edges", "forbidden_edges", "state_ownership"))
        or bool(arch.get("strict_edges"))
    ):
        planned["architecture.json"] = arch
    data_model = model.get("data_model")
    if isinstance(data_model, list) and data_model:
        planned["data-model.json"] = data_model
    constraints = model.get("constraints")
    if isinstance(constraints, list) and constraints:
        planned["constraints.json"] = constraints

    domains = model.get("domains")
    if isinstance(domains, dict):
        for did in sorted(domains.keys()):
            dobj = domains[did]
            if not isinstance(dobj, dict):
                continue
            safe_did = _safe_filename_token(did, "domain id")
            base_domain = {k: v for k, v in dobj.items() if k not in ("mechanisms", "scenarios")}
            planned[f"domains/{safe_did}/model.json"] = base_domain
            mechs = dobj.get("mechanisms")
            if isinstance(mechs, list) and mechs:
                planned[f"domains/{safe_did}/mechanisms.json"] = mechs
            scs = dobj.get("scenarios")
            if isinstance(scs, list) and scs:
                planned[f"domains/{safe_did}/scenarios.json"] = scs

    decisions = model.get("decisions")
    if isinstance(decisions, list):
        for dobj in decisions:
            if not isinstance(dobj, dict) or not dobj.get("id"):
                continue
            safe_adr = _safe_filename_token(str(dobj["id"]), "decision id")
            planned[f"decisions/{safe_adr}.json"] = dobj

    evidence = model.get("evidence")
    if isinstance(evidence, list) and evidence:
        planned["evidence/index.json"] = evidence

    return planned


def load_model(root: Path | str, *, allow_empty: bool = False, validate: bool = True) -> dict[str, Any]:
    root_path = Path(root).resolve(strict=False)
    model_dir = ensure_within_root(MODEL_DIR_REL, root_path)
    manifest_path = model_dir / MANIFEST_FILENAME

    if not model_dir.exists() or not manifest_path.exists():
        if allow_empty:
            model = empty_model(project=root_path.name)
            model["specs"] = _load_specs(root_path)
            model["topology"] = _load_topology(root_path)
            model["manifest"]["revision"] = compute_model_revision(model)
            return model
        raise FileNotFoundError(f"project model manifest not found: {manifest_path}")

    ensure_within_root(manifest_path, model_dir)
    ensure_within_root(manifest_path, root_path)
    manifest = _read_model_file(manifest_path, MANIFEST_FILENAME)
    if not isinstance(manifest, dict):
        raise ModelValidationError(
            "manifest.json must contain a JSON object",
            errors=[_make_error("invalid_model", "manifest.json must be an object", path=MANIFEST_FILENAME)],
        )

    files = manifest.get("files") or []
    if not isinstance(files, list):
        raise ModelValidationError(
            "manifest.files must be a list",
            errors=[_make_error("missing_field", "manifest.files must be a list", field="manifest.files")],
        )

    model: dict[str, Any] = {
        "schema_version": manifest.get("schema_version"),
        "manifest": copy.deepcopy(manifest),
        "overview": {},
        "concepts": [],
        "capabilities": [],
        "architecture": {
            "components": [],
            "edges": [],
            "forbidden_edges": [],
            "state_ownership": [],
        },
        "data_model": [],
        "constraints": [],
        "domains": {},
        "decisions": [],
        "evidence": [],
        "specs": [],
        "topology": None,
    }

    pending_mechanisms: dict[str, list[dict[str, Any]]] = {}
    pending_scenarios: dict[str, list[dict[str, Any]]] = {}
    domain_dir_to_id: dict[str, str] = {}

    for raw_rel in files:
        if not isinstance(raw_rel, str):
            raise ModelValidationError(
                f"invalid file entry in manifest.files: {raw_rel!r}",
                errors=[_make_error("missing_field", "manifest.files entries must be strings", field="manifest.files")],
            )
        norm_rel = normalize_rel_path(raw_rel, model_dir)
        target = ensure_within_root(model_dir / norm_rel, model_dir)
        ensure_within_root(target, root_path)
        if not target.is_file():
            raise ModelValidationError(
                f"manifest references missing model file: {norm_rel}",
                errors=[_make_error("missing_model_file", f"missing model file: {norm_rel}", path=norm_rel)],
            )
        data = _read_model_file(target, norm_rel)
        if norm_rel == "overview.json":
            model["overview"] = data if isinstance(data, dict) else {}
        elif norm_rel == "concepts.json":
            model["concepts"] = data if isinstance(data, list) else []
        elif norm_rel == "capabilities.json":
            model["capabilities"] = data if isinstance(data, list) else []
        elif norm_rel == "architecture.json":
            if isinstance(data, dict):
                arch_obj: dict[str, Any] = {
                    "components": list(data.get("components") or []),
                    "edges": list(data.get("edges") or []),
                    "forbidden_edges": list(data.get("forbidden_edges") or []),
                    "state_ownership": list(data.get("state_ownership") or []),
                }
                if "strict_edges" in data:
                    arch_obj["strict_edges"] = bool(data["strict_edges"])
                model["architecture"] = arch_obj
        elif norm_rel == "data-model.json":
            model["data_model"] = data if isinstance(data, list) else []
        elif norm_rel == "constraints.json":
            model["constraints"] = data if isinstance(data, list) else []
        elif norm_rel == "evidence/index.json":
            model["evidence"] = data if isinstance(data, list) else []
        elif norm_rel.startswith("decisions/") and norm_rel.endswith(".json"):
            if isinstance(data, dict):
                model["decisions"].append(data)
        elif norm_rel.startswith("domains/") and norm_rel.endswith(".json"):
            parts = norm_rel.split("/")
            if len(parts) == 3:
                did_token = parts[1]
                fname = parts[2]
                if fname == "model.json" and isinstance(data, dict):
                    did = str(data.get("id") or did_token)
                    domain_dir_to_id[did_token] = did
                    dobj = copy.deepcopy(data)
                    dobj["mechanisms"] = list(dobj.get("mechanisms") or [])
                    dobj["scenarios"] = list(dobj.get("scenarios") or [])
                    model["domains"][did] = dobj
                elif fname == "mechanisms.json" and isinstance(data, list):
                    pending_mechanisms[did_token] = data
                elif fname == "scenarios.json" and isinstance(data, list):
                    pending_scenarios[did_token] = data

    for did_token, mechs in pending_mechanisms.items():
        did = domain_dir_to_id.get(did_token, did_token)
        if did in model["domains"]:
            model["domains"][did]["mechanisms"] = mechs
        else:
            model["domains"][did] = {
                "id": did,
                "kind": "domain",
                "title": "",
                "responsibility": "",
                "mechanisms": mechs,
                "scenarios": [],
            }
    for did_token, scs in pending_scenarios.items():
        did = domain_dir_to_id.get(did_token, did_token)
        if did in model["domains"]:
            model["domains"][did]["scenarios"] = scs
        else:
            model["domains"][did] = {
                "id": did,
                "kind": "domain",
                "title": "",
                "responsibility": "",
                "mechanisms": [],
                "scenarios": scs,
            }

    model["decisions"].sort(key=lambda d: str(d.get("id", "")))
    model["specs"] = _load_specs(root_path)
    model["topology"] = _load_topology(root_path)

    if validate:
        report = validate_model(model, root=root_path)
        if not report["ok"]:
            summary = "; ".join(f"{e['code']}: {e['message']}" for e in report["errors"][:5])
            raise ModelValidationError(f"project model validation failed: {summary}", errors=report["errors"])

    return model


def save_model(root: Path | str, model: dict[str, Any], *, validate: bool = True) -> dict[str, Any]:
    root_path = Path(root).resolve(strict=False)
    saved = copy.deepcopy(model)
    saved.setdefault("schema_version", SCHEMA_VERSION)
    manifest = saved.setdefault("manifest", {})
    manifest.setdefault("schema_version", saved["schema_version"])
    manifest.setdefault("project", root_path.name)
    manifest.setdefault("unknown_scopes", [])
    manifest.setdefault("source_summary", {})
    manifest.setdefault("updated_at", _utc_now())

    planned = _plan_persistence_files(saved)
    manifest["files"] = sorted(planned.keys())
    manifest["quality_metrics"] = compute_model_quality(saved, root=root_path)
    manifest["revision"] = compute_model_revision(saved)

    if validate:
        report = validate_model(saved, root=root_path)
        if not report["ok"]:
            summary = "; ".join(f"{e['code']}: {e['message']}" for e in report["errors"][:5])
            raise ModelValidationError(f"project model validation failed: {summary}", errors=report["errors"])

    model_dir = ensure_within_root(MODEL_DIR_REL, root_path)
    model_dir.mkdir(parents=True, exist_ok=True)
    model_dir_real = model_dir.resolve(strict=False)

    keep_rel = set(planned.keys()) | {MANIFEST_FILENAME}
    for rel, payload in sorted(planned.items()):
        target = ensure_within_root(model_dir_real / rel, model_dir_real)
        ensure_within_root(target, root_path)
        _atomic_write_text(target, _json_dumps(payload))

    manifest_target = ensure_within_root(model_dir_real / MANIFEST_FILENAME, model_dir_real)
    ensure_within_root(manifest_target, root_path)
    _atomic_write_text(manifest_target, _json_dumps(manifest))

    for dirpath, dirnames, filenames in os.walk(model_dir_real, topdown=False):
        cur_dir = Path(dirpath)
        for fname in filenames:
            if not fname.endswith(".json"):
                continue
            fpath = cur_dir / fname
            if fpath.is_symlink():
                rel = fpath.relative_to(model_dir_real).as_posix()
                if rel not in keep_rel:
                    fpath.unlink()
                continue
            ensure_within_root(fpath, model_dir_real)
            rel = fpath.relative_to(model_dir_real).as_posix()
            if rel not in keep_rel:
                fpath.unlink()
        for dname in dirnames:
            dpath = cur_dir / dname
            if dpath.is_dir() and not dpath.is_symlink():
                try:
                    dpath.rmdir()
                except OSError:
                    pass

    return saved


def _collect_assign_target_names(target: ast.AST, out: set[str]) -> None:
    if isinstance(target, ast.Name):
        out.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _collect_assign_target_names(elt, out)


def _strip_single_line_comments(text: str) -> str:
    kept: list[str] = []
    for line in text.splitlines():
        lstr = line.lstrip()
        if lstr.startswith(("//", "#", "--")):
            continue
        kept.append(re.sub(r"(?<!:)//.*$", "", line))
    return "\n".join(kept)


def _strip_comments_and_strings(
    text: str,
    *,
    backtick_raw: bool = False,
    hash_comments: bool = False,
) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if hash_comments and ch == "#":
            i += 1
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            out.append(" ")
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(quote)
            i += 1
            while i < n and text[i] != quote:
                if text[i] == "\\" and i + 1 < n:
                    if text[i + 1] == "\n":
                        out.append("\n")
                    i += 2
                    continue
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            if i < n:
                out.append(quote)
                i += 1
            continue
        if backtick_raw and ch == "`":
            out.append("``")
            i += 1
            while i < n and text[i] != "`":
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            if i < n:
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _match_go_type_member(cleaned_go: str, recv: str, member: str) -> bool:
    method_pat = (
        rf"\bfunc\s*\(\s*(?:[A-Za-z_]\w*\s+)?\*?\s*{re.escape(recv)}"
        rf"(?:\s*\[[^\]]*\])?\s*\)\s*{re.escape(member)}\s*(?:\[[^\]]*\])?\s*\("
    )
    if re.search(method_pat, cleaned_go):
        return True
    type_hdr_re = re.compile(
        rf"\btype\s+{re.escape(recv)}(?:\s*\[[^\]]*\])?\s+(?:struct|interface)\s*\{{",
    )
    for m in type_hdr_re.finditer(cleaned_go):
        depth = 1
        pos = m.end()
        body_chars: list[str] = []
        while pos < len(cleaned_go) and depth > 0:
            c = cleaned_go[pos]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            if depth == 1:
                body_chars.append(c)
            pos += 1
        body_level1 = "".join(body_chars)
        if re.search(rf"(?m)^\s*{re.escape(member)}\b", body_level1):
            return True
    return False


def _verify_go_symbol(cleaned_go: str, sym: str, file_stem: str) -> bool:
    if "." not in sym:
        return re.search(rf"\b{re.escape(sym)}\b", cleaned_go) is not None
    pkg_m = re.search(r"\bpackage\s+([A-Za-z_]\w*)\b", cleaned_go)
    pkg_name = pkg_m.group(1) if pkg_m else ""
    parts = [p.strip() for p in sym.split(".") if p.strip()]
    if len(parts) == 3 and parts[0] in (pkg_name, file_stem):
        return _match_go_type_member(cleaned_go, parts[1], parts[2])
    if len(parts) == 2:
        lhs, rhs = parts
        if _match_go_type_member(cleaned_go, lhs, rhs):
            return True
        has_lhs_type = re.search(rf"\btype\s+{re.escape(lhs)}\b", cleaned_go) is not None
        if not has_lhs_type and lhs in (pkg_name, file_stem):
            return re.search(rf"\b{re.escape(rhs)}\b", cleaned_go) is not None
        return False
    return False


def _verify_symbol_in_file(resolved: Path, symbol: str) -> bool:
    sym = symbol.strip()
    if not sym or not resolved.is_file():
        return False
    try:
        text = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False

    if resolved.suffix.lower() == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            stripped = _strip_single_line_comments(text)
            return re.search(rf"\b{re.escape(sym)}\b", stripped) is not None

        names: set[str] = set()
        qual_names: set[str] = set()

        def _visit(node: ast.AST, prefix: tuple[str, ...]) -> None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
                new_prefix = (*prefix, node.name)
                if prefix:
                    qual_names.add(".".join(new_prefix))
                for child in ast.iter_child_nodes(node):
                    _visit(child, new_prefix)
                return
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    assigned: set[str] = set()
                    _collect_assign_target_names(tgt, assigned)
                    for nm in assigned:
                        names.add(nm)
                        if prefix:
                            qual_names.add(".".join((*prefix, nm)))
            elif isinstance(node, ast.AnnAssign):
                assigned = set()
                _collect_assign_target_names(node.target, assigned)
                for nm in assigned:
                    names.add(nm)
                    if prefix:
                        qual_names.add(".".join((*prefix, nm)))
            for child in ast.iter_child_nodes(node):
                _visit(child, prefix)

        _visit(tree, ())
        if "." not in sym:
            return sym in names
        if sym in qual_names or any(qn.endswith("." + sym) for qn in qual_names):
            return True
        parts = sym.split(".")
        if len(parts) >= 2 and parts[0] == resolved.stem:
            tail = ".".join(parts[1:])
            if "." not in tail:
                return tail in names
            return tail in qual_names or any(qn.endswith("." + tail) for qn in qual_names)
        return False

    suffix = resolved.suffix.lower()
    if suffix == ".go":
        cleaned_go = _strip_comments_and_strings(text, backtick_raw=True)
        return _verify_go_symbol(cleaned_go, sym, resolved.stem)

    stripped = _strip_comments_and_strings(
        text,
        backtick_raw=suffix in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"},
        hash_comments=suffix in {".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml", ".rb"},
    )
    if re.search(rf"\b{re.escape(sym)}\b", stripped):
        return True
    if "." in sym:
        leaf_sym = sym.rsplit(".", 1)[-1].strip()
        if leaf_sym and re.search(rf"\b{re.escape(leaf_sym)}\b", stripped):
            return True
    return False


_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_UNSET = object()


def _is_sha256_hex(value: str) -> bool:
    return bool(_SHA256_HEX_RE.match(value))


def _evaluate_execution_receipt(
    ev: dict[str, Any],
    root_path: Path | None = None,
    *,
    receipt_override: Any = _UNSET,
) -> dict[str, Any]:
    receipt = ev.get("execution_receipt") if receipt_override is _UNSET else receipt_override
    if not isinstance(receipt, dict):
        return {
            "passed": False,
            "reason_code": "missing_receipt",
            "status": "inferred",
            "verification_kind": "command_declared",
            "message": "requires execution_receipt with strict integer exit_code == 0 and matching command/subject digests",
        }
    exit_code = receipt.get("exit_code")
    if type(exit_code) is not int:
        return {
            "passed": False,
            "reason_code": "invalid_exit_code",
            "status": "inferred",
            "verification_kind": "command_declared",
            "message": f"execution_receipt requires strict integer exit_code, got {exit_code!r}",
        }
    if exit_code != 0:
        return {
            "passed": False,
            "reason_code": "nonzero_exit_code",
            "status": "stale",
            "verification_kind": "counter_example",
            "message": f"execution_receipt recorded non-zero exit_code={exit_code}",
        }

    ev_type = str(ev.get("evidence_type") or "")
    ev_path = str(ev.get("path") or "").strip()
    ev_cmd = str(ev.get("command") or "").strip()
    ev_content_sha = str(ev.get("content_sha256") or "").strip().lower()
    disk_sha = ""
    if root_path is not None and ev_path:
        try:
            resolved = ensure_within_root(ev_path, root_path)
        except PathEscapeError:
            return {
                "passed": False,
                "reason_code": "missing_target",
                "status": "missing",
                "verification_kind": "missing_target",
                "message": f"execution_receipt target path escapes root: {ev_path}",
            }
        if not resolved.is_file():
            return {
                "passed": False,
                "reason_code": "missing_target",
                "status": "missing",
                "verification_kind": "missing_target",
                "message": f"execution_receipt target file missing: {ev_path}",
            }
        disk_sha = _sha256_file(resolved)

    has_rec_cmd = "command" in receipt and receipt.get("command") is not None
    rec_cmd = str(receipt.get("command") or "").strip() if has_rec_cmd else ""
    rec_cmd_sha = str(receipt.get("command_sha256") or "").strip().lower()
    if ev_cmd:
        if has_rec_cmd and rec_cmd != ev_cmd:
            return {
                "passed": False,
                "reason_code": "command_mismatch",
                "status": "stale",
                "verification_kind": "stale_hash",
                "message": "execution_receipt command does not match evidence command",
            }
        if not rec_cmd_sha:
            return {
                "passed": False,
                "reason_code": "missing_command_digest",
                "status": "inferred",
                "verification_kind": "command_declared",
                "message": "execution_receipt missing command_sha256",
            }
        expected_cmd_sha = _sha256_bytes(ev_cmd.encode("utf-8"))
        if rec_cmd_sha != expected_cmd_sha:
            return {
                "passed": False,
                "reason_code": "command_mismatch",
                "status": "stale",
                "verification_kind": "stale_hash",
                "message": "execution_receipt command_sha256 does not match evidence command",
            }
    else:
        if ev_type == "command" or not rec_cmd_sha:
            return {
                "passed": False,
                "reason_code": "missing_command_digest",
                "status": "inferred",
                "verification_kind": "command_declared",
                "message": "execution_receipt requires non-empty command and matching command_sha256",
            }
        if not _is_sha256_hex(rec_cmd_sha):
            return {
                "passed": False,
                "reason_code": "command_mismatch",
                "status": "stale",
                "verification_kind": "stale_hash",
                "message": "execution_receipt command_sha256 is not a valid sha256 hex digest",
            }
        if has_rec_cmd and (not rec_cmd or _sha256_bytes(rec_cmd.encode("utf-8")) != rec_cmd_sha):
            return {
                "passed": False,
                "reason_code": "command_mismatch",
                "status": "stale",
                "verification_kind": "stale_hash",
                "message": "execution_receipt command_sha256 does not match receipt command",
            }

    rec_subj_sha = str(receipt.get("subject_sha256") or "").strip().lower()
    if not rec_subj_sha:
        return {
            "passed": False,
            "reason_code": "missing_subject_digest",
            "status": "inferred",
            "verification_kind": "command_declared",
            "message": "execution_receipt missing subject_sha256",
        }
    if not _is_sha256_hex(rec_subj_sha):
        return {
            "passed": False,
            "reason_code": "stale_hash",
            "status": "stale",
            "verification_kind": "stale_hash",
            "message": "execution_receipt subject_sha256 is not a valid sha256 hex digest",
        }
    if ev_content_sha and rec_subj_sha != ev_content_sha:
        return {
            "passed": False,
            "reason_code": "stale_hash",
            "status": "stale",
            "verification_kind": "stale_hash",
            "message": "execution_receipt subject_sha256 does not match evidence content_sha256",
        }
    if disk_sha and (rec_subj_sha != disk_sha or (ev_content_sha and ev_content_sha != disk_sha)):
        return {
            "passed": False,
            "reason_code": "stale_hash",
            "status": "stale",
            "verification_kind": "stale_hash",
            "message": "execution_receipt subject_sha256 or content_sha256 does not match file on disk",
        }

    return {
        "passed": True,
        "reason_code": "ok",
        "status": "verified",
        "verification_kind": "behavior_tested",
        "message": "",
    }


def _has_passing_execution_receipt(
    receipt: Any,
    *,
    evidence: dict[str, Any] | None = None,
    root: Path | str | None = None,
) -> bool:
    if evidence is not None:
        root_path = Path(root).resolve(strict=False) if root is not None else None
        return _evaluate_execution_receipt(evidence, root_path, receipt_override=receipt)["passed"]
    if not isinstance(receipt, dict):
        return False
    exit_code = receipt.get("exit_code")
    if type(exit_code) is not int or exit_code != 0:
        return False
    rec_cmd_sha = str(receipt.get("command_sha256") or "").strip().lower()
    rec_subj_sha = str(receipt.get("subject_sha256") or "").strip().lower()
    if not _is_sha256_hex(rec_cmd_sha) or not _is_sha256_hex(rec_subj_sha):
        return False
    if "command" in receipt and receipt.get("command") is not None:
        rec_cmd = str(receipt.get("command") or "").strip()
        if not rec_cmd or _sha256_bytes(rec_cmd.encode("utf-8")) != rec_cmd_sha:
            return False
    return True


def _build_file_evidence(
    ev_id: str,
    rel_path: str,
    root_path: Path,
    *,
    evidence_type: str,
    contributor: str,
    origin: str,
    symbol: str = "",
    command: str = "",
    note: str = "",
    verified_at: str,
    execution_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    norm_rel = normalize_rel_path(rel_path, root_path)
    resolved = ensure_within_root(norm_rel, root_path)
    sym_clean = symbol.strip()
    refuted_flag = False
    if evidence_type in ("command", "test"):
        cur_sha = _sha256_file(resolved) if resolved.is_file() else ""
        if execution_receipt is None:
            if resolved.is_file():
                status = "inferred"
                verification_kind = "command_declared"
                sha = cur_sha
                ts = ""
                note = note or "verification command declared without execution receipt"
            else:
                status = "missing"
                verification_kind = "missing_target"
                sha = ""
                ts = ""
        else:
            probe_ev = {
                "evidence_type": evidence_type,
                "path": norm_rel,
                "command": command,
                "content_sha256": cur_sha,
                "execution_receipt": execution_receipt,
            }
            receipt_eval = _evaluate_execution_receipt(probe_ev, root_path)
            if receipt_eval["passed"]:
                status = "verified"
                verification_kind = "behavior_tested"
                sha = cur_sha
                ts = str(execution_receipt.get("executed_at") or verified_at)
            else:
                status = receipt_eval["status"]
                verification_kind = receipt_eval["verification_kind"]
                sha = "" if status == "missing" else cur_sha
                ts = ""
                if receipt_eval["reason_code"] == "nonzero_exit_code":
                    refuted_flag = True
                note = note or receipt_eval["message"]
    elif evidence_type == "source":
        if resolved.is_file():
            sha = _sha256_file(resolved)
            if not sym_clean:
                status = "verified"
                verification_kind = "file_exists"
                ts = verified_at
            elif _verify_symbol_in_file(resolved, sym_clean):
                status = "verified"
                verification_kind = "symbol_verified"
                ts = verified_at
            else:
                status = "inferred"
                verification_kind = "symbol_missing"
                ts = ""
                note = note or f"源码文件存在，但未检出符号: {sym_clean}"
        elif resolved.is_dir():
            status = "inferred"
            verification_kind = "directory_only"
            sha = ""
            ts = ""
            note = note or "源码目录存在，尚未核验具体文件与符号"
        else:
            status = "missing"
            verification_kind = "missing_target"
            sha = ""
            ts = ""
    else:
        if resolved.is_file():
            status = "verified"
            verification_kind = "structure_checked"
            sha = _sha256_file(resolved)
            ts = verified_at
        else:
            status = "missing"
            verification_kind = "missing_target"
            sha = ""
            ts = ""

    item: dict[str, Any] = {
        "id": ev_id,
        "kind": "evidence",
        "evidence_type": evidence_type,
        "path": norm_rel,
        "symbol": symbol,
        "command": command,
        "status": status,
        "verification_kind": verification_kind,
        "content_sha256": sha,
        "verified_at": ts,
        "note": note,
        "provenance": _make_provenance(
            source_kind="source_scan" if status == "verified" else "plan_import",
            contributor=contributor,
            origin=origin,
            confidence="high" if status == "verified" else "medium",
            recorded_at=verified_at,
        ),
    }
    if execution_receipt is not None:
        item["execution_receipt"] = copy.deepcopy(execution_receipt)
    if refuted_flag:
        item["refuted"] = True
    return item


def _extract_command_path(command: str, root_path: Path | None = None) -> str:
    if not command or command.strip() == "-":
        return ""
    try:
        tokens = shlex.split(command.strip())
    except ValueError:
        tokens = command.strip().split()
    i = 0
    while i < len(tokens):
        cleaned = tokens[i].strip("'\"")
        if not cleaned:
            i += 1
            continue
        if cleaned == "-m" and i + 2 < len(tokens) and tokens[i + 1].strip("'\"") == "unittest":
            j = i + 2
            while j < len(tokens):
                mod_tok = tokens[j].strip("'\"")
                if not mod_tok or mod_tok.startswith("-") or mod_tok == "discover":
                    j += 1
                    continue
                if "/" not in mod_tok and not mod_tok.endswith(".py") and "." in mod_tok:
                    parts = [p for p in mod_tok.split(".") if p]
                    if root_path is not None:
                        for k in range(len(parts), 0, -1):
                            cand = "/".join(parts[:k]) + ".py"
                            try:
                                resolved = ensure_within_root(cand, root_path)
                            except PathEscapeError:
                                continue
                            if resolved.is_file():
                                return cand
                        return ""
                    return "/".join(parts) + ".py"
                break
            i = j
            continue
        if cleaned.startswith("-"):
            i += 1
            continue
        if cleaned in ("python", "python3", "bash", "sh", "pytest", "node", "go", "unittest"):
            i += 1
            continue
        if "://" in cleaned or cleaned == "..." or cleaned.endswith("/..."):
            i += 1
            continue
        if "/" in cleaned or _FILE_LIKE_EXT_RE.search(cleaned):
            return cleaned
        i += 1
    return ""


def _primary_domain(leaf_ids: list[str], leaf_to_domain: dict[str, str], fallback: str = "") -> str:
    counts: dict[str, int] = {}
    for lid in leaf_ids:
        did = leaf_to_domain.get(lid, "")
        if did:
            counts[did] = counts.get(did, 0) + 1
    if not counts:
        return fallback
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


def import_from_plan(
    root: Path | str,
    plan_path: Path | str,
    *,
    contributor: str = "plan-import",
    save: bool = True,
    unknown_scopes: list[Any] | None = None,
) -> dict[str, Any]:
    root_path = Path(root).resolve(strict=False)
    plan_file = Path(plan_path).resolve(strict=False)
    if not plan_file.is_file():
        raise FileNotFoundError(f"plan file not found: {plan_file}")

    try:
        plan_origin = plan_file.relative_to(root_path).as_posix()
    except ValueError:
        plan_origin = plan_file.name

    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    if not isinstance(plan, dict):
        raise ModelValidationError("plan file must contain a JSON object")

    now = _utc_now()
    specs = _load_specs(root_path)
    specs_by_cap = {s["capability"]: s for s in specs}
    topology = _load_topology(root_path)
    topo_by_id = {
        m["id"]: m
        for m in (topology.get("modules") or [])
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    } if topology else {}

    project = str(plan.get("project") or root_path.name or plan.get("change") or "").strip()
    evidence_by_id: dict[str, dict[str, Any]] = {}
    path_to_ev_id: dict[str, str] = {}

    def _register_file_ev(
        rel_raw: str,
        *,
        ev_id: str,
        evidence_type: str,
        origin: str,
        symbol: str = "",
        command: str = "",
        note: str = "",
    ) -> str:
        norm = normalize_rel_path(rel_raw, root_path)
        existing = path_to_ev_id.get(norm)
        if existing and not command:
            return existing
        if ev_id in evidence_by_id:
            return ev_id
        ev_obj = _build_file_evidence(
            ev_id,
            norm,
            root_path,
            evidence_type=evidence_type,
            contributor=contributor,
            origin=origin,
            symbol=symbol,
            command=command,
            note=note,
            verified_at=now,
        )
        evidence_by_id[ev_id] = ev_obj
        path_to_ev_id.setdefault(norm, ev_id)
        return ev_id

    if topology:
        evidence_by_id["ev:topology:main"] = {
            "id": "ev:topology:main",
            "kind": "evidence",
            "evidence_type": "topology",
            "path": TOPOLOGY_REL,
            "symbol": "",
            "command": "",
            "status": "verified",
            "verification_kind": "structure_checked",
            "content_sha256": topology["content_sha256"],
            "verified_at": now,
            "note": "",
            "provenance": _make_provenance(
                source_kind="topology_scan",
                contributor=contributor,
                origin=TOPOLOGY_REL,
                recorded_at=now,
            ),
        }
        path_to_ev_id[TOPOLOGY_REL] = "ev:topology:main"

    raw_domains = [d for d in (plan.get("domains") or []) if isinstance(d, dict) and d.get("id")]
    domains_map: dict[str, dict[str, Any]] = {}
    leaf_to_domain: dict[str, str] = {}
    domain_order: list[str] = []

    for i, d in enumerate(raw_domains):
        did = str(d["id"]).strip()
        domain_order.append(did)
        norm_leaves: list[dict[str, Any]] = []
        for leaf in d.get("leaves") or []:
            if not isinstance(leaf, dict) or not leaf.get("id"):
                continue
            raw_lid = str(leaf["id"]).strip()
            full_lid = raw_lid if "#" in raw_lid else f"{did}#{raw_lid}"
            leaf_to_domain[full_lid] = did
            leaf_to_domain.setdefault(raw_lid, did)
            touches = []
            for t in _ensure_str_list(leaf.get("touches")):
                touches.append(normalize_rel_path(t, root_path))
            norm_leaves.append({
                "id": full_lid,
                "goal": str(leaf.get("goal") or ""),
                "symptom_ids": _ensure_str_list(leaf.get("symptom_ids")),
                "depends_on": _ensure_str_list(leaf.get("depends_on")),
                "touches": touches,
            })
        domains_map[did] = {
            "id": did,
            "kind": "domain",
            "title": str(d.get("milestone") or did),
            "milestone": str(d.get("milestone") or ""),
            "responsibility": str(d.get("responsibility") or ""),
            "capability": str(d.get("capability") or ""),
            "interface": str(d.get("interface") or ""),
            "forbidden": str(d.get("forbidden") or ""),
            "design_notes": str(d.get("design_notes") or ""),
            "depends_on": [x for x in _ensure_str_list(d.get("depends_on"))],
            "components": [],
            "concepts": [],
            "contracts": [],
            "decisions": [],
            "specs": [],
            "evidence": [],
            "leaves": norm_leaves,
            "mechanisms": [],
            "scenarios": [],
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#domains[{i}]",
                quote=str(d.get("responsibility") or ""),
                recorded_at=now,
            ),
        }

    default_domain = domain_order[0] if domain_order else ""
    valid_domain_ids = set(domains_map.keys())
    for dobj in domains_map.values():
        dobj["depends_on"] = [dep for dep in dobj["depends_on"] if dep in valid_domain_ids]

    arch_raw = plan.get("architecture") if isinstance(plan.get("architecture"), dict) else {}
    components: list[dict[str, Any]] = []
    comp_ids: set[str] = set()
    leaf_to_comps: dict[str, set[str]] = {}
    comp_to_ev: dict[str, list[str]] = {}

    for i, mod in enumerate(arch_raw.get("modules") or []):
        if not isinstance(mod, dict) or not mod.get("id"):
            continue
        mid = str(mod["id"]).strip()
        comp_ids.add(mid)
        mod_leaves = _ensure_str_list(mod.get("leaves"))
        for lid in mod_leaves:
            leaf_to_comps.setdefault(lid, set()).add(mid)
        dom = _primary_domain(mod_leaves, leaf_to_domain, default_domain)
        path_prefix_raw = str(mod.get("path_prefix") or "").strip()
        path_prefix = normalize_rel_path(path_prefix_raw, root_path) if path_prefix_raw else ""
        src_files: list[str] = []
        ev_ids: list[str] = []
        if path_prefix:
            src_files.append(path_prefix)
            symbols = [
                str(sym)
                for port in (mod.get("ports") or [])
                if isinstance(port, dict)
                for sym in (port.get("symbols") or [])
                if isinstance(sym, str)
            ]
            ev_id = _register_file_ev(
                path_prefix,
                ev_id=f"ev:source:{_slugify(mid)}",
                evidence_type="source",
                origin=f"{plan_origin}#architecture.modules[{i}]",
                symbol=",".join(symbols[:8]),
            )
            ev_ids.append(ev_id)
        topo_ref = f"topo:{mid}" if mid in topo_by_id else ""
        if topo_ref:
            ev_ids.append("ev:topology:main")
        ev_ids = _dedupe_sorted(ev_ids)
        comp_to_ev[mid] = ev_ids
        comp_obj: dict[str, Any] = {
            "id": mid,
            "kind": "component",
            "label": str(mod.get("label") or mid),
            "role": str(mod.get("role") or ""),
            "path_prefix": path_prefix,
            "op": str(mod.get("op") or ""),
            "ports": copy.deepcopy(mod.get("ports") or []),
            "domain": dom,
            "leaves": mod_leaves,
            "topology_ref": topo_ref,
            "source_files": src_files,
            "evidence": ev_ids,
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#architecture.modules[{i}]",
                quote=str(mod.get("role") or ""),
                recorded_at=now,
            ),
        }
        components.append(comp_obj)
        if dom in domains_map:
            domains_map[dom]["components"].append(mid)

    # Register additional leaf-touched files (tests, docs, specs, configs) not yet indexed by components.
    for did, dobj in domains_map.items():
        for leaf in dobj["leaves"]:
            for tpath in leaf["touches"]:
                if tpath in path_to_ev_id:
                    dobj["evidence"].append(path_to_ev_id[tpath])
                    continue
                if tpath.startswith(SPECS_DIR_REL + "/"):
                    cap_name = tpath.split("/")[2] if len(tpath.split("/")) >= 4 else _slugify(tpath)
                    ev_id = f"ev:spec:{_slugify(cap_name)}"
                    ev_type = "spec"
                elif tpath.startswith("tests/") or "/test_" in tpath:
                    ev_id = f"ev:test:{_slugify(Path(tpath).stem)}-{_short_hash(tpath)}"
                    ev_type = "test"
                elif tpath.endswith((".md", ".txt", ".rst")):
                    ev_id = f"ev:doc:{_slugify(Path(tpath).stem)}-{_short_hash(tpath)}"
                    ev_type = "doc"
                elif tpath.endswith((".yml", ".yaml", ".toml", ".ini", ".json")):
                    ev_id = f"ev:config:{_slugify(Path(tpath).stem)}-{_short_hash(tpath)}"
                    ev_type = "config"
                else:
                    ev_id = f"ev:source:{_slugify(Path(tpath).stem)}-{_short_hash(tpath)}"
                    ev_type = "source"
                reg_id = _register_file_ev(
                    tpath,
                    ev_id=ev_id,
                    evidence_type=ev_type,
                    origin=f"{plan_origin}#leaf:{leaf['id']}",
                )
                dobj["evidence"].append(reg_id)

    edges: list[dict[str, Any]] = []
    for e in arch_raw.get("edges") or []:
        if not isinstance(e, dict):
            continue
        src, dst = str(e.get("from") or "").strip(), str(e.get("to") or "").strip()
        if src in comp_ids and dst in comp_ids:
            edges.append({
                "from": src,
                "to": dst,
                "contract": str(e.get("contract") or ""),
                "op": str(e.get("op") or ""),
                "reason": str(e.get("reason") or ""),
                "leaves": _ensure_str_list(e.get("leaves")),
            })

    forbidden_edges: list[dict[str, Any]] = []
    for fe in arch_raw.get("forbidden_edges") or []:
        if isinstance(fe, (list, tuple)) and len(fe) >= 2:
            src, dst, reason = str(fe[0]).strip(), str(fe[1]).strip(), ""
        elif isinstance(fe, dict):
            src = str(fe.get("from") or "").strip()
            dst = str(fe.get("to") or "").strip()
            reason = str(fe.get("reason") or "")
        else:
            continue
        if src in comp_ids and dst in comp_ids:
            forbidden_edges.append({"from": src, "to": dst, "reason": reason})

    data_model: list[dict[str, Any]] = []
    state_ownership: list[dict[str, Any]] = []
    for i, st in enumerate(arch_raw.get("state_ownership") or []):
        if not isinstance(st, dict) or not st.get("id"):
            continue
        raw_sid = str(st["id"]).strip()
        data_id = f"data:{raw_sid}"
        owner = str(st.get("owner_module") or "").strip()
        owner_ref = owner if owner in comp_ids else ""
        carrier = str(st.get("carrier") or "")
        ev_ids: list[str] = []
        cpath = _carrier_path_part(carrier)
        if cpath:
            ev_ids.append(
                _register_file_ev(
                    cpath,
                    ev_id=f"ev:source:data-{_slugify(raw_sid)}",
                    evidence_type="source",
                    origin=f"{plan_origin}#architecture.state_ownership[{i}]",
                )
            )
        st_leaves = _ensure_str_list(st.get("leaves"))
        dom = _primary_domain(st_leaves, leaf_to_domain, default_domain)
        state_ownership.append({
            "id": raw_sid,
            "kind": str(st.get("kind") or "authority"),
            "owner_module": owner_ref,
            "data_ref": data_id,
            "carrier": carrier,
            "derived_from": str(st.get("derived_from") or "-"),
            "invalidated_by": str(st.get("invalidated_by") or "-"),
            "rebuilt_by": str(st.get("rebuilt_by") or "-"),
            "op": str(st.get("op") or ""),
            "leaves": st_leaves,
        })
        data_model.append({
            "id": data_id,
            "kind": "data_object",
            "name": raw_sid,
            "summary": f"{st.get('kind', 'authority')} state carried by {carrier or owner_ref or raw_sid}",
            "state_kind": str(st.get("kind") or "authority"),
            "carrier": carrier,
            "owner_module": owner_ref,
            "derived_from": str(st.get("derived_from") or "-"),
            "invalidated_by": str(st.get("invalidated_by") or "-"),
            "rebuilt_by": str(st.get("rebuilt_by") or "-"),
            "transforms": [],
            "domain": dom,
            "evidence": _dedupe_sorted(ev_ids),
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#architecture.state_ownership[{i}]",
                recorded_at=now,
            ),
        })

    # Contracts -> constraints
    constraints: list[dict[str, Any]] = []
    leaf_to_contracts: dict[str, set[str]] = {}
    for i, c in enumerate(plan.get("contracts") or []):
        if not isinstance(c, dict) or not c.get("id"):
            continue
        cid = str(c["id"]).strip()
        cleaf = str(c.get("leaf") or "").strip()
        if cleaf:
            leaf_to_contracts.setdefault(cleaf, set()).add(cid)
        dom = str(c.get("domain") or "").strip()
        if dom not in valid_domain_ids:
            dom = leaf_to_domain.get(cleaf, default_domain)
        c_comps = sorted(leaf_to_comps.get(cleaf, set()))
        ev_ids: list[str] = []
        for mid in c_comps:
            ev_ids.extend(comp_to_ev.get(mid, []))
        cmd = str(c.get("command") or "").strip()
        if cmd and cmd != "-":
            ev_cmd_id = f"ev:cmd:{_slugify(cid)}"
            cmd_path = _extract_command_path(cmd, root_path=root_path)
            if cmd_path:
                norm_cmd_path = normalize_rel_path(cmd_path, root_path)
                resolved_cmd = ensure_within_root(norm_cmd_path, root_path)
                if resolved_cmd.is_file():
                    ev_status = "inferred"
                    ev_vk = "command_declared"
                    ev_sha = _sha256_file(resolved_cmd)
                    ev_ts = ""
                    ev_note = "verification command declared without execution receipt"
                else:
                    ev_status = "missing"
                    ev_vk = "missing_target"
                    ev_sha = ""
                    ev_ts = ""
                    ev_note = "verification command target not present in project root"
                ev_path_val = norm_cmd_path
            else:
                ev_status = "inferred"
                ev_vk = "command_declared"
                ev_sha = ""
                ev_ts = ""
                ev_note = "verification command declared without execution receipt"
                ev_path_val = ""
            evidence_by_id[ev_cmd_id] = {
                "id": ev_cmd_id,
                "kind": "evidence",
                "evidence_type": "command",
                "path": ev_path_val,
                "symbol": str(c.get("test") or ""),
                "command": cmd,
                "status": ev_status,
                "verification_kind": ev_vk,
                "content_sha256": ev_sha,
                "verified_at": ev_ts,
                "note": ev_note,
                "provenance": _make_provenance(
                    source_kind="plan_import",
                    contributor=contributor,
                    origin=f"{plan_origin}#contracts[{i}]",
                    recorded_at=now,
                ),
            }
            ev_ids.append(ev_cmd_id)
        constraints.append({
            "id": cid,
            "kind": "constraint",
            "rule_kind": str(c.get("kind") or "MUST"),
            "title": str(c.get("title") or cid),
            "when": str(c.get("when") or ""),
            "then": str(c.get("then") or ""),
            "capability": str(c.get("capability") or ""),
            "domain": dom,
            "witness": str(c.get("witness") or ""),
            "command": cmd,
            "leaf": cleaf,
            "test": str(c.get("test") or ""),
            "require": str(c.get("require") or ""),
            "forbid": str(c.get("forbid") or ""),
            "components": c_comps,
            "decisions": [],
            "scenarios": [],
            "mechanisms": [],
            "evidence": _dedupe_sorted(ev_ids),
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#contracts[{i}]",
                quote=str(c.get("then") or ""),
                recorded_at=now,
            ),
        })
        if dom in domains_map:
            domains_map[dom]["contracts"].append(cid)

    constraint_by_id = {c["id"]: c for c in constraints}

    # ADRs -> decisions
    decisions: list[dict[str, Any]] = []
    leaf_to_decisions: dict[str, set[str]] = {}
    for i, adr in enumerate(plan.get("adrs") or []):
        if not isinstance(adr, dict) or not adr.get("id"):
            continue
        aid = str(adr["id"]).strip()
        adr_leaves = _ensure_str_list(adr.get("leaves"))
        for lid in adr_leaves:
            leaf_to_decisions.setdefault(lid, set()).add(aid)
        dom = _primary_domain(adr_leaves, leaf_to_domain, default_domain)
        d_comps = sorted({m for lid in adr_leaves for m in leaf_to_comps.get(lid, set())})
        d_contracts = sorted({cid for lid in adr_leaves for cid in leaf_to_contracts.get(lid, set())})
        for cid in d_contracts:
            constraint_by_id[cid]["decisions"].append(aid)
        ev_ids: list[str] = []
        for mid in d_comps:
            ev_ids.extend(comp_to_ev.get(mid, []))
        for cid in d_contracts:
            ev_ids.extend(constraint_by_id[cid]["evidence"])
        tradeoffs = adr.get("tradeoffs")
        if tradeoffs is None:
            tradeoffs = adr.get("tradeoff") or ""
        context_text = str(adr.get("context") or "").strip()
        if not context_text:
            rejected = adr.get("rejected_alternatives") or []
            reasons = [str(r.get("reason") or "") for r in rejected if isinstance(r, dict) and r.get("reason")]
            context_text = "; ".join(reasons)
        raw_invalidated = adr.get("invalidated_if")
        if isinstance(raw_invalidated, str):
            invalidated_if = [raw_invalidated.strip()] if raw_invalidated.strip() else []
        else:
            invalidated_if = _ensure_str_list(raw_invalidated)
        relates = _dedupe_sorted(d_comps + d_contracts)
        decisions.append({
            "id": aid,
            "kind": "decision",
            "title": str(adr.get("title") or aid),
            "status": str(adr.get("status") or "accepted"),
            "decision": str(adr.get("decision") or ""),
            "context": context_text,
            "rejected_alternatives": copy.deepcopy(adr.get("rejected_alternatives") or []),
            "assumptions": _ensure_str_list(adr.get("assumptions")),
            "invalidated_if": invalidated_if,
            "tradeoffs": tradeoffs,
            "high_risk": bool(adr.get("high_risk", False)),
            "domain": dom,
            "leaves": adr_leaves,
            "relates_to": relates,
            "components": d_comps,
            "contracts": d_contracts,
            "scenarios": [],
            "evidence": _dedupe_sorted(ev_ids),
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#adrs[{i}]",
                quote=str(adr.get("decision") or ""),
                recorded_at=now,
            ),
        })
        if dom in domains_map:
            domains_map[dom]["decisions"].append(aid)

    decision_by_id = {d["id"]: d for d in decisions}

    # Core logic state_machines & design_brief core_algorithms -> mechanisms
    core_logic = plan.get("core_logic") if isinstance(plan.get("core_logic"), dict) else {}
    design_brief = plan.get("design_brief") if isinstance(plan.get("design_brief"), dict) else {}
    leaf_to_mechs: dict[str, set[str]] = {}
    mech_ids: set[str] = set()

    for i, sm in enumerate(core_logic.get("state_machines") or []):
        if not isinstance(sm, dict) or not sm.get("id"):
            continue
        mid = str(sm["id"]).strip()
        mech_ids.add(mid)
        transitions = copy.deepcopy(sm.get("transitions") or [])
        sm_leaves = sorted({
            lid
            for tr in transitions
            if isinstance(tr, dict)
            for lid in _ensure_str_list(tr.get("leaves"))
        })
        for lid in sm_leaves:
            leaf_to_mechs.setdefault(lid, set()).add(mid)
        dom = _primary_domain(sm_leaves, leaf_to_domain, default_domain)
        m_comps = sorted({c for lid in sm_leaves for c in leaf_to_comps.get(lid, set())})
        m_contracts = sorted({cid for lid in sm_leaves for cid in leaf_to_contracts.get(lid, set())})
        m_decisions = sorted({aid for lid in sm_leaves for aid in leaf_to_decisions.get(lid, set())})
        failure_posts = [
            {"transition": str(tr.get("id") or ""), **tr["failure_post"]}
            for tr in transitions
            if isinstance(tr, dict) and isinstance(tr.get("failure_post"), dict)
        ]
        recovery_parts: list[str] = []
        for fp in failure_posts:
            segs = [str(fp.get(k) or "").strip() for k in ("retry", "disk") if str(fp.get(k) or "").strip()]
            if segs:
                tr_name = str(fp.get("transition") or "").strip()
                joined = " / ".join(segs)
                recovery_parts.append(f"{tr_name}: {joined}" if tr_name else joined)
        recovery_strategy = "; ".join(recovery_parts)
        ev_ids: list[str] = []
        for comp_id in m_comps:
            ev_ids.extend(comp_to_ev.get(comp_id, []))
        for cid in m_contracts:
            ev_ids.extend(constraint_by_id[cid]["evidence"])
            constraint_by_id[cid]["mechanisms"].append(mid)
        mech_obj: dict[str, Any] = {
            "id": mid,
            "kind": "mechanism",
            "mechanism_kind": "state_machine",
            "title": str(sm.get("title") or mid),
            "domain": dom,
            "trigger": str(transitions[0].get("event") or "") if transitions and isinstance(transitions[0], dict) else "",
            "participants": m_comps,
            "steps": [
                f"{tr.get('from_state', '')} --[{tr.get('event', '')}]--> {tr.get('to_state', '')}"
                for tr in transitions
                if isinstance(tr, dict)
            ],
            "states": _ensure_str_list(sm.get("states")),
            "transitions": transitions,
            "failure_post": failure_posts,
            "recovery_strategy": recovery_strategy,
            "invariants": _ensure_str_list(sm.get("invariants")),
            "invariant_refs": _ensure_str_list(sm.get("invariant_refs")),
            "exceptions": [fp for fp in failure_posts if fp.get("disk") or fp.get("retry")],
            "preconditions": "",
            "diagram_ref": "",
            "verification": [constraint_by_id[cid]["command"] for cid in m_contracts if constraint_by_id[cid].get("command") not in ("", "-")],
            "components": m_comps,
            "contracts": m_contracts,
            "decisions": m_decisions,
            "scenarios": [],
            "evidence": _dedupe_sorted(ev_ids),
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#core_logic.state_machines[{i}]",
                recorded_at=now,
            ),
        }
        if dom in domains_map:
            domains_map[dom]["mechanisms"].append(mech_obj)

    for i, algo in enumerate(design_brief.get("core_algorithms") or []):
        if not isinstance(algo, dict) or not algo.get("id"):
            continue
        raw_aid = str(algo["id"]).strip()
        aid = raw_aid if raw_aid.startswith("algo:") else f"algo:{raw_aid}"
        mech_ids.add(aid)
        a_leaves = _ensure_str_list(algo.get("leaves"))
        for lid in a_leaves:
            leaf_to_mechs.setdefault(lid, set()).add(aid)
        dom = _primary_domain(a_leaves, leaf_to_domain, default_domain)
        m_comps = sorted({c for lid in a_leaves for c in leaf_to_comps.get(lid, set())})
        m_contracts = sorted({cid for lid in a_leaves for cid in leaf_to_contracts.get(lid, set())})
        m_decisions = sorted({did for lid in a_leaves for did in leaf_to_decisions.get(lid, set())})
        diagram_ref = str(algo.get("diagram_ref") or "").strip()
        if diagram_ref not in mech_ids:
            diagram_ref = ""
        ev_ids = [ev for cid in m_comps for ev in comp_to_ev.get(cid, [])]
        for cid in m_contracts:
            ev_ids.extend(constraint_by_id[cid]["evidence"])
            constraint_by_id[cid]["mechanisms"].append(aid)
        invariants_raw = algo.get("invariants")
        invariants_list = invariants_raw if isinstance(invariants_raw, list) else ([str(invariants_raw)] if invariants_raw else [])
        mech_obj = {
            "id": aid,
            "kind": "mechanism",
            "mechanism_kind": "algorithm",
            "title": str(algo.get("title") or raw_aid),
            "domain": dom,
            "trigger": "",
            "participants": m_comps,
            "steps": _ensure_str_list(algo.get("core_mechanics")),
            "states": [],
            "transitions": [],
            "failure_post": [],
            "recovery_strategy": str(algo.get("recovery_strategy") or "").strip(),
            "invariants": invariants_list,
            "invariant_refs": _ensure_str_list(algo.get("invariant_refs")),
            "exceptions": [],
            "preconditions": str(algo.get("preconditions") or ""),
            "diagram_ref": diagram_ref,
            "verification": [constraint_by_id[cid]["command"] for cid in m_contracts if constraint_by_id[cid].get("command") not in ("", "-")],
            "components": m_comps,
            "contracts": m_contracts,
            "decisions": m_decisions,
            "scenarios": [],
            "evidence": _dedupe_sorted(ev_ids),
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#design_brief.core_algorithms[{i}]",
                recorded_at=now,
            ),
        }
        if dom in domains_map:
            domains_map[dom]["mechanisms"].append(mech_obj)

    # Core logic sequences -> scenarios
    domain_to_scenarios: dict[str, list[str]] = {}
    for i, seq in enumerate(core_logic.get("sequences") or []):
        if not isinstance(seq, dict) or not seq.get("id"):
            continue
        sid = str(seq["id"]).strip()
        s_leaves = _ensure_str_list(seq.get("leaves"))
        dom = _primary_domain(s_leaves, leaf_to_domain, default_domain)
        participants = _ensure_str_list(seq.get("participants"))
        s_comps = _dedupe_sorted(
            [p for p in participants if p in comp_ids]
            + [c for lid in s_leaves for c in leaf_to_comps.get(lid, set())]
        )
        s_contracts = _dedupe_sorted(
            [cid for lid in s_leaves for cid in leaf_to_contracts.get(lid, set())]
            + [c["id"] for c in constraints if set(c.get("components") or []) & set(s_comps)]
        )
        s_decisions = _dedupe_sorted(
            [aid for lid in s_leaves for aid in leaf_to_decisions.get(lid, set())]
            + [d["id"] for d in decisions if set(d.get("components") or []) & set(s_comps)]
        )
        s_mechs = _dedupe_sorted([mid for lid in s_leaves for mid in leaf_to_mechs.get(lid, set())])
        fork = copy.deepcopy(seq.get("fork") or {})
        exception_paths: list[dict[str, Any]] = []
        if isinstance(fork, dict) and fork.get("branch_before"):
            exception_paths.append({
                "divergence_point": str(fork.get("divergence_point") or ""),
                "guard": str(fork.get("guard_before") or ""),
                "steps": copy.deepcopy(fork.get("branch_before") or []),
            })
        s_ev_ids: list[str] = []
        for mid in s_comps:
            s_ev_ids.extend(comp_to_ev.get(mid, []))
        for cid in s_contracts:
            s_ev_ids.extend(constraint_by_id[cid]["evidence"])
            constraint_by_id[cid]["scenarios"].append(sid)
        for aid in s_decisions:
            decision_by_id[aid]["scenarios"].append(sid)
        s_specs: list[str] = []
        for did in {leaf_to_domain.get(lid, dom) for lid in s_leaves} | {dom}:
            cap_name = domains_map.get(did, {}).get("capability", "")
            if cap_name and cap_name in specs_by_cap:
                spec_obj = specs_by_cap[cap_name]
                s_specs.append(spec_obj["id"])
                ev_spec_id = f"ev:spec:{_slugify(cap_name)}"
                if ev_spec_id not in evidence_by_id:
                    evidence_by_id[ev_spec_id] = {
                        "id": ev_spec_id,
                        "kind": "evidence",
                        "evidence_type": "spec",
                        "path": spec_obj["path"],
                        "symbol": "",
                        "command": "",
                        "status": "verified",
                        "verification_kind": "structure_checked",
                        "content_sha256": spec_obj["content_sha256"],
                        "verified_at": now,
                        "note": "",
                        "provenance": _make_provenance(
                            source_kind="spec_scan",
                            contributor=contributor,
                            origin=spec_obj["path"],
                            recorded_at=now,
                        ),
                    }
                    path_to_ev_id[spec_obj["path"]] = ev_spec_id
                s_ev_ids.append(ev_spec_id)
        s_ev_ids = _dedupe_sorted(s_ev_ids)
        statuses = {evidence_by_id[eid]["status"] for eid in s_ev_ids if eid in evidence_by_id}
        if "verified" in statuses and "missing" not in statuses:
            ev_status = "verified"
        elif "verified" in statuses:
            ev_status = "partial"
        else:
            ev_status = "inferred"

        prefix = copy.deepcopy(seq.get("shared_prefix") or [])
        suffix = copy.deepcopy(seq.get("shared_suffix") or [])
        sc_obj: dict[str, Any] = {
            "id": sid,
            "kind": "scenario",
            "title": str(seq.get("title") or sid),
            "domain": dom,
            "participants": participants,
            "shared_prefix": prefix,
            "fork": fork,
            "shared_suffix": suffix,
            "inputs": [str(prefix[0].get("action") or "")] if prefix and isinstance(prefix[0], dict) else [],
            "outputs": [str(suffix[-1].get("action") or "")] if suffix and isinstance(suffix[-1], dict) else [],
            "exception_paths": exception_paths,
            "evidence_status": ev_status,
            "leaves": s_leaves,
            "components": s_comps,
            "mechanisms": s_mechs,
            "contracts": s_contracts,
            "decisions": s_decisions,
            "specs": _dedupe_sorted(s_specs),
            "evidence": s_ev_ids,
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#core_logic.sequences[{i}]",
                quote=str(seq.get("title") or ""),
                recorded_at=now,
            ),
        }
        if dom in domains_map:
            domains_map[dom]["scenarios"].append(sc_obj)
            domain_to_scenarios.setdefault(dom, []).append(sid)
            for mech in domains_map[dom]["mechanisms"]:
                if mech["id"] in s_mechs:
                    mech["scenarios"].append(sid)
        for d_entry in domains_map.values():
            for mech in d_entry["mechanisms"]:
                if mech["id"] in s_mechs and sid not in mech["scenarios"]:
                    mech["scenarios"].append(sid)

    # Capabilities aggregated from domains
    capabilities_by_name: dict[str, dict[str, Any]] = {}
    for did in domain_order:
        dobj = domains_map[did]
        cap_name = dobj["capability"].strip()
        if not cap_name:
            continue
        spec_obj = specs_by_cap.get(cap_name)
        spec_ref = spec_obj["id"] if spec_obj else ""
        if spec_obj:
            dobj["specs"].append(spec_ref)
            ev_spec_id = f"ev:spec:{_slugify(cap_name)}"
            if ev_spec_id not in evidence_by_id:
                evidence_by_id[ev_spec_id] = {
                    "id": ev_spec_id,
                    "kind": "evidence",
                    "evidence_type": "spec",
                    "path": spec_obj["path"],
                    "symbol": "",
                    "command": "",
                    "status": "verified",
                    "verification_kind": "structure_checked",
                    "content_sha256": spec_obj["content_sha256"],
                    "verified_at": now,
                    "note": "",
                    "provenance": _make_provenance(
                        source_kind="spec_scan",
                        contributor=contributor,
                        origin=spec_obj["path"],
                        recorded_at=now,
                    ),
                }
            path_to_ev_id.setdefault(spec_obj["path"], ev_spec_id)
            dobj["evidence"].append(ev_spec_id)
        cap_entry = capabilities_by_name.setdefault(
            cap_name,
            {
                "id": f"cap:{cap_name}",
                "kind": "capability",
                "title": cap_name,
                "summary": dobj["responsibility"],
                "domain": did,
                "spec_ref": spec_ref,
                "components": [],
                "scenarios": [],
                "contracts": [],
                "evidence": [],
                "provenance": _make_provenance(
                    source_kind="plan_import",
                    contributor=contributor,
                    origin=f"{plan_origin}#domain:{did}",
                    recorded_at=now,
                ),
            },
        )
        cap_entry["components"].extend(dobj["components"])
        cap_entry["scenarios"].extend(domain_to_scenarios.get(did, []))
        cap_entry["contracts"].extend(dobj["contracts"])
        cap_entry["evidence"].extend(dobj["evidence"])

    capabilities = []
    for cap_name in sorted(capabilities_by_name.keys()):
        cap_entry = capabilities_by_name[cap_name]
        cap_entry["components"] = _dedupe_sorted(cap_entry["components"])
        cap_entry["scenarios"] = _dedupe_sorted(cap_entry["scenarios"])
        cap_entry["contracts"] = _dedupe_sorted(cap_entry["contracts"])
        cap_entry["evidence"] = _dedupe_sorted(cap_entry["evidence"])
        capabilities.append(cap_entry)

    # Concepts extracted generically from user_quotes, walkthrough, and domain design_notes
    concepts: list[dict[str, Any]] = []
    symptom = plan.get("symptom") if isinstance(plan.get("symptom"), dict) else {}
    for i, uq in enumerate(symptom.get("user_quotes") or []):
        if not isinstance(uq, dict) or not uq.get("quote"):
            continue
        qid = str(uq.get("id") or f"Q{i + 1}").strip()
        quote_text = str(uq["quote"]).strip()
        related_domains = [
            dobj["id"]
            for dobj in domains_map.values()
            if any(qid in leaf["symptom_ids"] for leaf in dobj["leaves"])
        ]
        dom = related_domains[0] if related_domains else default_domain
        concept_id = f"concept:quote:{_slugify(qid)}"
        concepts.append({
            "id": concept_id,
            "kind": "concept",
            "title": qid,
            "summary": quote_text,
            "purpose": str(plan.get("why") or ""),
            "problem": str((design_brief.get("background_and_goals") or {}).get("pain_point") or ""),
            "principle": "",
            "example": "",
            "counterexample": str((symptom.get("must_answer_no") or {}).get("question") or ""),
            "tradeoffs": "",
            "related": _dedupe_sorted(related_domains),
            "domain": dom,
            "evidence": [],
            "provenance": _make_provenance(
                source_kind="user_quote",
                contributor=contributor,
                origin=f"{plan_origin}#symptom.user_quotes[{i}]",
                quote=quote_text,
                recorded_at=now,
            ),
        })
        if dom in domains_map:
            domains_map[dom]["concepts"].append(concept_id)

    ca = design_brief.get("conceptual_architecture") if isinstance(design_brief.get("conceptual_architecture"), dict) else {}
    for i, item in enumerate(ca.get("walkthrough") or []):
        if not isinstance(item, dict) or not (item.get("title") or item.get("explanation")):
            continue
        cid = f"concept:walkthrough:{i + 1}"
        concepts.append({
            "id": cid,
            "kind": "concept",
            "title": str(item.get("title") or f"walkthrough-{i + 1}"),
            "summary": str(item.get("explanation") or ""),
            "purpose": str(ca.get("overview") or ""),
            "problem": str((design_brief.get("background_and_goals") or {}).get("pain_point") or ""),
            "principle": "",
            "example": "",
            "counterexample": "",
            "tradeoffs": "",
            "related": [],
            "domain": default_domain,
            "evidence": [],
            "provenance": _make_provenance(
                source_kind="plan_import",
                contributor=contributor,
                origin=f"{plan_origin}#design_brief.conceptual_architecture.walkthrough[{i}]",
                recorded_at=now,
            ),
        })
        if default_domain in domains_map:
            domains_map[default_domain]["concepts"].append(cid)

    for did in domain_order:
        dobj = domains_map[did]
        if dobj["design_notes"] and dobj["design_notes"] != dobj["responsibility"]:
            cid = f"concept:domain:{_slugify(did)}"
            concepts.append({
                "id": cid,
                "kind": "concept",
                "title": dobj["milestone"] or did,
                "summary": dobj["design_notes"],
                "purpose": dobj["responsibility"],
                "problem": "",
                "principle": dobj["forbidden"],
                "example": "",
                "counterexample": "",
                "tradeoffs": "",
                "related": _dedupe_sorted(dobj["components"] + dobj["contracts"]),
                "domain": did,
                "evidence": _dedupe_sorted(dobj["evidence"]),
                "provenance": _make_provenance(
                    source_kind="plan_import",
                    contributor=contributor,
                    origin=f"{plan_origin}#domain:{did}",
                    quote=dobj["design_notes"],
                    recorded_at=now,
                ),
            })
            dobj["concepts"].append(cid)

    # Deduplicate relation lists across mutated objects
    for dobj in domains_map.values():
        for fld in ("components", "concepts", "contracts", "decisions", "specs", "evidence"):
            dobj[fld] = _dedupe_sorted(dobj[fld])
        for mech in dobj["mechanisms"]:
            for fld in ("components", "contracts", "decisions", "scenarios", "evidence"):
                mech[fld] = _dedupe_sorted(mech[fld])
    for c in constraints:
        for fld in ("components", "decisions", "scenarios", "mechanisms", "evidence"):
            c[fld] = _dedupe_sorted(c[fld])
    for d in decisions:
        for fld in ("relates_to", "components", "contracts", "scenarios", "evidence"):
            d[fld] = _dedupe_sorted(d[fld])

    bg = design_brief.get("background_and_goals") if isinstance(design_brief.get("background_and_goals"), dict) else {}
    must_no = symptom.get("must_answer_no") if isinstance(symptom.get("must_answer_no"), dict) else {}
    overview: dict[str, Any] = {
        "summary": str(ca.get("overview") or plan.get("why") or ""),
        "purpose": str(bg.get("goal") or plan.get("why") or ""),
        "problem": str(bg.get("pain_point") or ""),
        "goals": [g for g in [str(bg.get("goal") or "").strip(), str(plan.get("why") or "").strip()] if g],
        "principles": [str(must_no["answer"]).strip()] if must_no.get("answer") else [],
        "scope_boundary": str(bg.get("scope_boundary") or ""),
        "provenance": _make_provenance(
            source_kind="plan_import",
            contributor=contributor,
            origin=plan_origin,
            recorded_at=now,
        ),
    }

    evidence_list = [evidence_by_id[k] for k in sorted(evidence_by_id.keys())]
    verified_ev = sum(1 for e in evidence_list if e["status"] == "verified")
    missing_ev = sum(1 for e in evidence_list if e["status"] == "missing")

    scopes = _normalize_unknown_scopes(unknown_scopes)
    model: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "manifest": {
            "schema_version": SCHEMA_VERSION,
            "project": project,
            "revision": "",
            "baseline_state": "empty",
            "unknown_scopes": scopes,
            "files": [],
            "updated_at": now,
            "source_summary": {
                "origin_kind": "plan_import",
                "domains_count": len(domains_map),
                "components_count": len(components),
                "decisions_count": len(decisions),
                "contracts_count": len(constraints),
                "verified_evidence_count": verified_ev,
                "missing_evidence_count": missing_ev,
                "mounted_specs_count": len(specs),
                "has_topology": topology is not None,
            },
        },
        "overview": overview,
        "concepts": sorted(concepts, key=lambda x: x["id"]),
        "capabilities": capabilities,
        "architecture": {
            "strict_edges": bool(arch_raw.get("strict_edges", False)),
            "components": sorted(components, key=lambda x: x["id"]),
            "edges": edges,
            "forbidden_edges": forbidden_edges,
            "state_ownership": state_ownership,
        },
        "data_model": sorted(data_model, key=lambda x: x["id"]),
        "constraints": sorted(constraints, key=lambda x: x["id"]),
        "domains": domains_map,
        "decisions": sorted(decisions, key=lambda x: x["id"]),
        "evidence": evidence_list,
        "specs": specs,
        "topology": topology,
    }
    if scopes:
        model["manifest"]["baseline_state"] = "partial"
    elif _model_has_objects(model):
        model["manifest"]["baseline_state"] = "complete"
    else:
        model["manifest"]["baseline_state"] = "empty"

    model["manifest"]["quality_metrics"] = compute_model_quality(model, root=root_path)
    model["manifest"]["revision"] = compute_model_revision(model)
    if save:
        return save_model(root_path, model, validate=True)
    return model


def init_model(
    root: Path | str,
    *,
    from_plan: Path | str | None = None,
    project: str = "",
    unknown_scopes: list[Any] | None = None,
    contributor: str = "init",
) -> dict[str, Any]:
    root_path = Path(root).resolve(strict=False)
    if from_plan is not None:
        model = import_from_plan(
            root_path,
            from_plan,
            contributor=contributor,
            save=False,
            unknown_scopes=unknown_scopes,
        )
        if project:
            model["manifest"]["project"] = project
        return save_model(root_path, model, validate=True)

    now = _utc_now()
    specs = _load_specs(root_path)
    topology = _load_topology(root_path)
    scopes = _normalize_unknown_scopes(unknown_scopes)
    proj_name = project or root_path.name

    if not specs and topology is None:
        model = empty_model(project=proj_name, unknown_scopes=scopes)
        model["manifest"]["source_summary"] = {"origin_kind": "init_empty"}
        return save_model(root_path, model, validate=True)

    evidence: list[dict[str, Any]] = []
    components: list[dict[str, Any]] = []
    if topology is not None:
        evidence.append({
            "id": "ev:topology:main",
            "kind": "evidence",
            "evidence_type": "topology",
            "path": TOPOLOGY_REL,
            "symbol": "",
            "command": "",
            "status": "verified",
            "verification_kind": "structure_checked",
            "content_sha256": topology["content_sha256"],
            "verified_at": now,
            "note": "",
            "provenance": _make_provenance(
                source_kind="topology_scan",
                contributor=contributor,
                origin=TOPOLOGY_REL,
                recorded_at=now,
            ),
        })
        for mod in topology.get("modules") or []:
            if not isinstance(mod, dict) or not mod.get("id"):
                continue
            mid = str(mod["id"]).strip()
            pp_raw = str(mod.get("path_prefix") or "").strip()
            pp = normalize_rel_path(pp_raw, root_path) if pp_raw else ""
            ev_ids = ["ev:topology:main"]
            if pp:
                ev_obj = _build_file_evidence(
                    f"ev:source:{_slugify(mid)}",
                    pp,
                    root_path,
                    evidence_type="source",
                    contributor=contributor,
                    origin=TOPOLOGY_REL,
                    verified_at=now,
                )
                evidence.append(ev_obj)
                ev_ids.append(ev_obj["id"])
            components.append({
                "id": mid,
                "kind": "component",
                "label": str(mod.get("label") or mid),
                "role": str(mod.get("role") or ""),
                "path_prefix": pp,
                "op": "",
                "ports": copy.deepcopy(mod.get("ports") or []),
                "domain": "",
                "leaves": [],
                "topology_ref": f"topo:{mid}",
                "source_files": [pp] if pp else [],
                "evidence": _dedupe_sorted(ev_ids),
                "provenance": _make_provenance(
                    source_kind="topology_scan",
                    contributor=contributor,
                    origin=TOPOLOGY_REL,
                    recorded_at=now,
                ),
            })

    capabilities: list[dict[str, Any]] = []
    for spec in specs:
        ev_id = f"ev:spec:{_slugify(spec['capability'])}"
        evidence.append({
            "id": ev_id,
            "kind": "evidence",
            "evidence_type": "spec",
            "path": spec["path"],
            "symbol": "",
            "command": "",
            "status": "verified",
            "verification_kind": "structure_checked",
            "content_sha256": spec["content_sha256"],
            "verified_at": now,
            "note": "",
            "provenance": _make_provenance(
                source_kind="spec_scan",
                contributor=contributor,
                origin=spec["path"],
                recorded_at=now,
            ),
        })
        capabilities.append({
            "id": f"cap:{spec['capability']}",
            "kind": "capability",
            "title": spec["title"],
            "summary": spec["title"],
            "domain": "",
            "spec_ref": spec["id"],
            "components": [],
            "scenarios": [],
            "contracts": [],
            "evidence": [ev_id],
            "provenance": _make_provenance(
                source_kind="spec_scan",
                contributor=contributor,
                origin=spec["path"],
                recorded_at=now,
            ),
        })

    model = {
        "schema_version": SCHEMA_VERSION,
        "manifest": {
            "schema_version": SCHEMA_VERSION,
            "project": proj_name,
            "revision": "",
            "baseline_state": "partial" if scopes else "complete",
            "unknown_scopes": scopes,
            "files": [],
            "updated_at": now,
            "source_summary": {
                "origin_kind": "init_scan",
                "mounted_specs_count": len(specs),
                "has_topology": topology is not None,
            },
        },
        "overview": {},
        "concepts": [],
        "capabilities": sorted(capabilities, key=lambda x: x["id"]),
        "architecture": {
            "components": sorted(components, key=lambda x: x["id"]),
            "edges": [],
            "forbidden_edges": [],
            "state_ownership": [],
        },
        "data_model": [],
        "constraints": [],
        "domains": {},
        "decisions": [],
        "evidence": sorted(evidence, key=lambda x: x["id"]),
        "specs": specs,
        "topology": topology,
    }
    model["manifest"]["revision"] = compute_model_revision(model)
    return save_model(root_path, model, validate=True)


def _mechanism_has_failure_recovery(mech: dict[str, Any]) -> bool:
    if str(mech.get("recovery_strategy") or "").strip():
        return True
    if mech.get("failure_post"):
        return True
    if mech.get("exceptions"):
        return True
    steps = mech.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict) and str(step.get("failure_branch") or "").strip():
                return True
    return False


def _evaluate_evidence_item(ev: dict[str, Any], root_path: Path | None) -> dict[str, Any]:
    raw_status = str(ev.get("status") or "inferred")
    ev_type = str(ev.get("evidence_type") or "")
    vk = str(ev.get("verification_kind") or "").strip()
    ev_path = str(ev.get("path") or "").strip()
    symbol = str(ev.get("symbol") or "").strip()
    receipt_eval = _evaluate_execution_receipt(ev, root_path)
    has_pass_receipt = receipt_eval["passed"]
    has_fail_receipt = receipt_eval["reason_code"] == "nonzero_exit_code"
    refuted = bool(ev.get("refuted"))

    if not vk:
        if raw_status == "missing":
            eff_status, eff_kind = "missing", "missing_target"
        elif raw_status == "stale":
            eff_status = "stale"
            eff_kind = "counter_example" if (refuted or has_fail_receipt) else "stale_hash"
        elif raw_status == "inferred":
            eff_status = "inferred"
            eff_kind = "command_declared" if ev_type in ("command", "test") else "directory_only"
        elif raw_status == "verified":
            if ev_type in ("command", "test"):
                eff_status, eff_kind = receipt_eval["status"], receipt_eval["verification_kind"]
            elif ev_type == "source":
                eff_status, eff_kind = "verified", "file_exists"
            else:
                eff_status, eff_kind = "verified", "structure_checked"
        else:
            eff_status, eff_kind = raw_status, "directory_only"
    else:
        eff_status, eff_kind = raw_status, vk
        if (eff_kind == "behavior_tested" or (ev_type in ("command", "test") and eff_status == "verified")) and not has_pass_receipt:
            eff_status, eff_kind = receipt_eval["status"], receipt_eval["verification_kind"]

    if root_path is not None and ev_path:
        try:
            resolved = ensure_within_root(ev_path, root_path)
        except PathEscapeError:
            eff_status, eff_kind = "missing", "missing_target"
        else:
            if not resolved.exists():
                if not has_fail_receipt:
                    eff_status, eff_kind = "missing", "missing_target"
            elif resolved.is_file():
                recorded_sha = str(ev.get("content_sha256") or "").strip().lower()
                if recorded_sha and _sha256_file(resolved) != recorded_sha:
                    eff_status, eff_kind = "stale", "stale_hash"
                elif eff_status != "stale" and not refuted and ev_type == "source" and symbol:
                    if not _verify_symbol_in_file(resolved, symbol):
                        eff_status, eff_kind = "inferred", "symbol_missing"
            elif resolved.is_dir() and ev_type == "source" and eff_status == "verified":
                eff_status, eff_kind = "inferred", "directory_only"

    if eff_kind in ("counter_example", "stale_hash") or eff_status == "stale" or refuted:
        tier = "stale_or_refuted"
    elif eff_kind == "missing_target" or eff_status == "missing":
        tier = "missing"
    elif eff_kind == "behavior_tested" and eff_status == "verified" and has_pass_receipt:
        tier = "behavior_tested"
    elif eff_status == "verified":
        tier = "source_verified"
    else:
        tier = "inferred_or_declared"

    return {
        "status": eff_status,
        "verification_kind": eff_kind,
        "tier": tier,
        "is_behavior_tested": tier == "behavior_tested",
        "is_symbol_verified": tier == "source_verified" and eff_kind == "symbol_verified",
        "is_file_exists_only": tier == "source_verified" and eff_kind == "file_exists",
        "is_command_declared": tier == "inferred_or_declared" and eff_kind == "command_declared",
        "is_stale_or_missing_symbol": tier == "stale_or_refuted" or eff_kind == "symbol_missing",
    }


def _evaluate_model_quality_bundle(model: dict[str, Any], root: Path | str | None = None) -> dict[str, Any]:
    root_path = Path(root).resolve(strict=False) if root is not None else None
    evidence_items = [ev for ev in (model.get("evidence") or []) if isinstance(ev, dict)]
    tiers = {
        "behavior_tested": 0,
        "source_verified": 0,
        "inferred_or_declared": 0,
        "missing": 0,
        "stale_or_refuted": 0,
        "symbol_verified": 0,
        "file_exists_only": 0,
        "command_declared": 0,
    }
    ev_states: dict[str, dict[str, Any]] = {}
    declared_unexecuted_ids: list[str] = []
    stale_or_sym_ids: list[str] = []

    for ev in evidence_items:
        st = _evaluate_evidence_item(ev, root_path)
        tiers[st["tier"]] += 1
        if st["is_symbol_verified"]:
            tiers["symbol_verified"] += 1
        if st["is_file_exists_only"]:
            tiers["file_exists_only"] += 1
        if st["is_command_declared"]:
            tiers["command_declared"] += 1
        eid = str(ev.get("id") or "").strip()
        if eid:
            ev_states[eid] = st
            if st["is_command_declared"]:
                declared_unexecuted_ids.append(eid)
            if st["is_stale_or_missing_symbol"]:
                stale_or_sym_ids.append(eid)

    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    components = [c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")]
    unanchored_comp_ids: list[str] = []
    anchored_count = 0
    for comp in components:
        cid = str(comp["id"])
        c_evs = _ensure_str_list(comp.get("evidence"))
        if any(eid in ev_states and ev_states[eid]["tier"] in ("behavior_tested", "source_verified") for eid in c_evs):
            anchored_count += 1
        else:
            unanchored_comp_ids.append(cid)

    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    covered_domains = 0
    mechs_missing_recovery: list[str] = []
    for _did, dobj in sorted(domains.items()):
        if not isinstance(dobj, dict):
            continue
        mechs = [m for m in (dobj.get("mechanisms") or []) if isinstance(m, dict)]
        has_covered_mech = False
        for mech in mechs:
            has_recovery = _mechanism_has_failure_recovery(mech)
            if mech.get("steps") and has_recovery:
                has_covered_mech = True
            if not has_recovery and mech.get("id"):
                mechs_missing_recovery.append(str(mech["id"]))
        if has_covered_mech:
            covered_domains += 1

    must_constraints = [
        c for c in (model.get("constraints") or [])
        if isinstance(c, dict) and c.get("id") and str(c.get("rule_kind") or "MUST").upper() == "MUST"
    ]
    untested_must_ids: list[str] = []
    tested_must = 0
    for con in must_constraints:
        cid = str(con["id"])
        c_evs = _ensure_str_list(con.get("evidence"))
        if any(eid in ev_states and ev_states[eid]["is_behavior_tested"] for eid in c_evs):
            tested_must += 1
        else:
            untested_must_ids.append(cid)

    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    unknown_scopes = manifest.get("unknown_scopes") if isinstance(manifest.get("unknown_scopes"), list) else []

    quality_metrics: dict[str, Any] = {
        "evidence_tiers": tiers,
        "total_evidence": len(evidence_items),
        "code_anchoring_rate": round(anchored_count / len(components), 4) if components else 0.0,
        "dynamic_mechanism_coverage": round(covered_domains / len(domains), 4) if domains else 0.0,
        "behavior_test_coverage": round(tested_must / len(must_constraints), 4) if must_constraints else 0.0,
        "unknown_scope_ratio": round(len(unknown_scopes) / max(1, len(domains) + len(unknown_scopes)), 4),
    }
    return {
        "quality_metrics": quality_metrics,
        "components": components,
        "unanchored_component_ids": sorted(set(unanchored_comp_ids)),
        "mechanisms_missing_failure_recovery": sorted(set(mechs_missing_recovery)),
        "untested_must_constraint_ids": sorted(set(untested_must_ids)),
        "declared_unexecuted_command_ids": sorted(set(declared_unexecuted_ids)),
        "stale_or_missing_symbol_evidence_ids": sorted(set(stale_or_sym_ids)),
    }


def compute_model_quality(model: dict[str, Any], *, root: Path | str | None = None) -> dict[str, Any]:
    return _evaluate_model_quality_bundle(model, root=root)["quality_metrics"]


def audit_model_depth(model: dict[str, Any], root: Path | str | None = None) -> dict[str, Any]:
    bundle = _evaluate_model_quality_bundle(model, root=root)
    components = bundle["components"]
    concepts = [c for c in (model.get("concepts") or []) if isinstance(c, dict) and c.get("id")]
    decisions = [d for d in (model.get("decisions") or []) if isinstance(d, dict) and d.get("id")]

    hollow_ids: list[str] = []
    for comp in components:
        cid = str(comp["id"]).strip()
        label = str(comp.get("label") or "").strip()
        role_txt = str(comp.get("role") or "").strip()
        same_as_name = role_txt.lower() in {tok.lower() for tok in (cid, label) if tok}
        if len(role_txt) < 4 or same_as_name:
            hollow_ids.append(cid)

    for concept in concepts:
        cid = str(concept["id"]).strip()
        if not str(concept.get("summary") or "").strip() and not str(concept.get("purpose") or "").strip():
            hollow_ids.append(cid)

    for dec in decisions:
        did = str(dec["id"]).strip()
        ctx = str(dec.get("context") or "").strip()
        to = dec.get("tradeoffs")
        has_tradeoffs = (isinstance(to, str) and bool(to.strip())) or (isinstance(to, (list, dict)) and bool(to))
        if not ctx and not has_tradeoffs:
            hollow_ids.append(did)

    hollow_object_ids = sorted(set(hollow_ids))
    audited_count = len(components) + len(concepts) + len(decisions)
    hollow_summary_ratio = round(len(hollow_object_ids) / max(1, audited_count), 4)

    findings: list[dict[str, str]] = []
    for oid in hollow_object_ids:
        findings.append({
            "code": "hollow_object",
            "severity": "info",
            "object_id": oid,
            "message": f"object {oid} lacks substantive description/context",
        })
    for oid in bundle["unanchored_component_ids"]:
        findings.append({
            "code": "unanchored_component",
            "severity": "warning",
            "object_id": oid,
            "message": f"component {oid} has no valid verified evidence",
        })
    for oid in bundle["mechanisms_missing_failure_recovery"]:
        findings.append({
            "code": "mechanism_missing_failure_recovery",
            "severity": "warning",
            "object_id": oid,
            "message": f"mechanism {oid} lacks failure post-state, failure branch, or recovery strategy",
        })
    for oid in bundle["untested_must_constraint_ids"]:
        findings.append({
            "code": "untested_must_constraint",
            "severity": "warning",
            "object_id": oid,
            "message": f"MUST constraint {oid} lacks behavior_tested evidence",
        })
    for oid in bundle["declared_unexecuted_command_ids"]:
        findings.append({
            "code": "declared_unexecuted_command",
            "severity": "info",
            "object_id": oid,
            "message": f"command evidence {oid} is declared without execution receipt",
        })
    for oid in bundle["stale_or_missing_symbol_evidence_ids"]:
        findings.append({
            "code": "stale_or_missing_symbol_evidence",
            "severity": "warning",
            "object_id": oid,
            "message": f"evidence {oid} is stale, refuted, or missing expected symbol",
        })

    return {
        "quality_metrics": bundle["quality_metrics"],
        "hollow_object_ids": hollow_object_ids,
        "hollow_summary_ratio": hollow_summary_ratio,
        "unanchored_component_ids": bundle["unanchored_component_ids"],
        "mechanisms_missing_failure_recovery": bundle["mechanisms_missing_failure_recovery"],
        "untested_must_constraint_ids": bundle["untested_must_constraint_ids"],
        "declared_unexecuted_command_ids": bundle["declared_unexecuted_command_ids"],
        "stale_or_missing_symbol_evidence_ids": bundle["stale_or_missing_symbol_evidence_ids"],
        "findings": findings,
    }


def record_evidence_execution(
    model: dict[str, Any],
    evidence_id: str,
    *,
    exit_code: int,
    executed_at: str = "",
    subject_sha256: str = "",
    command_sha256: str = "",
    runner: str = "osmp",
    command: str = "",
    duration_sec: float | None = None,
    output_excerpt: str = "",
    root: Path | str | None = None,
    create_if_missing: bool = False,
    path: str = "",
    symbol: str = "",
    contributor: str = "osmp-fold",
    origin: str = "execution_receipt",
) -> dict[str, Any]:
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise ModelValidationError(f"exit_code must be an integer, got {exit_code!r}")
    root_path = Path(root).resolve(strict=False) if root is not None else None
    ev_list = model.setdefault("evidence", [])
    ev: dict[str, Any] | None = None
    for item in ev_list:
        if isinstance(item, dict) and item.get("id") == evidence_id:
            ev = item
            break

    if ev is None:
        if not create_if_missing:
            raise ModelValidationError(f"evidence not found: {evidence_id}")
        norm_path = ""
        if path:
            norm_path = normalize_rel_path(path, root_path)
            if root_path is not None:
                ensure_within_root(norm_path, root_path)
        ev = {
            "id": evidence_id,
            "kind": "evidence",
            "evidence_type": "command",
            "path": norm_path,
            "symbol": symbol,
            "command": command,
            "status": "inferred",
            "verification_kind": "command_declared",
            "content_sha256": "",
            "verified_at": "",
            "note": "",
            "provenance": _make_provenance(
                source_kind="execution_receipt",
                contributor=contributor,
                origin=origin,
                recorded_at=executed_at or _utc_now(),
            ),
        }
        ev_list.append(ev)

    ts = executed_at or _utc_now()
    ev_path_str = str(ev.get("path") or "").strip()
    disk_sha = ""
    if root_path is not None and ev_path_str:
        resolved = ensure_within_root(ev_path_str, root_path)
        if resolved.is_file():
            disk_sha = _sha256_file(resolved)

    ev_cmd_existing = str(ev.get("command") or "").strip()
    arg_cmd = str(command or "").strip()
    arg_cmd_sha = str(command_sha256 or "").strip().lower()
    arg_subj_sha = str(subject_sha256 or "").strip().lower()

    eff_subject_sha = arg_subj_sha or disk_sha or str(ev.get("content_sha256") or "").strip().lower()
    eff_cmd = arg_cmd or ev_cmd_existing
    eff_cmd_sha = arg_cmd_sha or (_sha256_bytes(eff_cmd.encode("utf-8")) if eff_cmd else "")

    receipt: dict[str, Any] = {
        "exit_code": int(exit_code),
        "executed_at": ts,
        "subject_sha256": eff_subject_sha,
        "command_sha256": eff_cmd_sha,
        "runner": str(runner),
    }
    if ev_cmd_existing and arg_cmd and arg_cmd != ev_cmd_existing:
        receipt["command"] = arg_cmd
    if duration_sec is not None:
        receipt["duration_sec"] = round(float(duration_sec), 4)
    if output_excerpt:
        receipt["output_excerpt"] = str(output_excerpt)[:1000]

    ev["execution_receipt"] = receipt
    if arg_cmd and not ev_cmd_existing:
        ev["command"] = arg_cmd

    eval_ev = ev
    if int(exit_code) == 0 and disk_sha and not arg_subj_sha:
        eval_ev = dict(ev, content_sha256=disk_sha)
    receipt_eval = _evaluate_execution_receipt(eval_ev, root_path)

    if receipt_eval["passed"]:
        ev["status"] = "verified"
        ev["verification_kind"] = "behavior_tested"
        ev["verified_at"] = ts
        ev["content_sha256"] = disk_sha or eff_subject_sha
        ev.pop("refuted", None)
    elif receipt_eval["reason_code"] == "nonzero_exit_code":
        ev["status"] = "stale"
        ev["verification_kind"] = "counter_example"
        ev["refuted"] = True
        ev["verified_at"] = ""
    elif receipt_eval["reason_code"] == "missing_target":
        ev["status"] = "missing"
        ev["verification_kind"] = "missing_target"
        ev["verified_at"] = ""
    elif receipt_eval["reason_code"] == "stale_hash":
        ev["status"] = "stale"
        ev["verification_kind"] = "stale_hash"
        if disk_sha:
            ev["content_sha256"] = disk_sha
        ev["verified_at"] = ""
    else:
        ev["status"] = receipt_eval["status"]
        ev["verification_kind"] = receipt_eval["verification_kind"]
        ev["verified_at"] = ""

    model["evidence"] = sorted(ev_list, key=lambda x: str(x.get("id", "")) if isinstance(x, dict) else "")
    manifest = model.setdefault("manifest", {})
    manifest["quality_metrics"] = compute_model_quality(model, root=root_path)
    manifest["revision"] = compute_model_revision(model)
    return ev


__all__ = [
    "BASELINE_STATES",
    "EVIDENCE_STATUSES",
    "MANIFEST_FILENAME",
    "MODEL_DIR_REL",
    "SCHEMA_VERSION",
    "SPECS_DIR_REL",
    "TOPOLOGY_REL",
    "VERIFICATION_KINDS",
    "ModelValidationError",
    "PathEscapeError",
    "audit_model_depth",
    "compute_model_quality",
    "compute_model_revision",
    "empty_model",
    "ensure_within_root",
    "import_from_plan",
    "index_model",
    "init_model",
    "load_model",
    "normalize_rel_path",
    "query_model",
    "record_evidence_execution",
    "save_model",
    "trace_object",
    "validate_model",
]
