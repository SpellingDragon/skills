#!/usr/bin/env python3
"""将持久化项目模型投影为 Archify 原生讲解文档、多图表输入与跨视图往返导航索引。

依赖边界：仅导入 Python 标准库、project_model、model_delta 与 discovery_engine。
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import model_delta  # noqa: E402
from model_delta import (  # noqa: E402
    DIFF_DIMENSIONS,
    ModelValidationError,
    apply_delta,
    compare_candidates,
    compute_impact_closure,
    compute_model_revision,
    delta_from_plan,
    diff_models,
    index_model,
    load_model,
)
from project_model import (  # noqa: E402
    VERIFICATION_KINDS,
    _evaluate_evidence_item,
    _evaluate_execution_receipt,
    compute_model_quality,
    empty_model,
    import_from_plan,
    trace_indexed_object,
)

PROJECTION_SCHEMA_VERSION = 1
VIEW_MODES = ("project", "co_creation", "change_review")
EVIDENCE_LABELS: dict[str, str] = {
    "verified": "实测",
    "inferred": "推演",
    "missing": "缺证据",
    "stale": "证据过期",
}
EVIDENCE_TIER_LABELS: dict[str, str] = {
    "behavior_tested": "行为已实测",
    "source_verified": "源码与结构已核对",
    "inferred_or_declared": "推演与仅声明未测",
    "missing": "缺证据",
    "stale_or_refuted": "过期或存反证",
}
_VERIFICATION_KIND_LABELS: dict[str, str] = {
    "behavior_tested": "行为已实测",
    "symbol_verified": "符号已核对",
    "file_exists": "仅文件存在",
    "structure_checked": "结构已校验",
    "command_declared": "仅命令声明未测",
    "directory_only": "仅目录存在",
    "symbol_missing": "声明符号缺失",
    "stale_hash": "内容摘要漂移",
    "counter_example": "存在反证或失败回执",
    "missing_target": "目标缺失",
}
_VALID_VERIFICATION_KINDS = frozenset(VERIFICATION_KINDS)
_DATA_MODEL_PANEL_ID = "panel-data-model"
_MAX_DIAGRAM_ID_LEN = 80
_MAX_MULTI_DIAGRAMS = 6
_MAX_TREE_NODES = 60
_MAX_SEQ_PARTICIPANTS = 8
_MAX_SEQ_MESSAGES = 24
_MAX_SEQ_LABEL_LEN = 24
_MAX_WORKFLOW_LANES = 5
_MAX_WORKFLOW_STEPS = 12
_MAX_ERD_ENTITIES = 20

_ARCHIFY_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")
_ARCHIFY_MAX_ID_LEN = 100
_ARCHIFY_MAX_ITEMS = 500
_SHORT_LIMIT = 460
_TEXT_LIMIT = 18000
_EXPLANATION_LIMIT = 1100
_LABEL_LIMIT = 120
_SUBLABEL_LIMIT = 80
_DETAIL_LIMIT = 600
_MAX_NODE_BLOCKS = 60

# Archify explainer/validate.mjs 保留之 DOM 标识与前缀
_ARCHIFY_RESERVED_IDS = frozenset({
    "answer",
    "board",
    "diagram-dialog",
    "diagram-dialog-title",
    "toast",
    "archify-explainer-prepared",
    "colophon-star-tip",
})

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
_INLINE_SPECIAL_RE = re.compile(r"([\\`*_[\]()!<>~|])")
_INVALID_OUTPUT_CHARS_RE = re.compile(r'[\\<>:"|?*\x00-\x1f\x7f-\x9f]')
_WIN_RESERVED_RE = re.compile(
    r"^(?:con|prn|aux|nul|conin\$|conout\$|com[1-9]|lpt[1-9])(?:\.|$)",
    re.IGNORECASE,
)

_DIMENSION_LABELS: dict[str, str] = {
    "capabilities": "能力",
    "structure": "结构",
    "data": "数据",
    "mechanisms": "机制",
    "behavior": "行为",
    "constraints": "约束",
    "implementation": "实现",
}

_CONTRIBUTION_KIND_LABELS: dict[str, str] = {
    "fact": "事实",
    "assumption": "推测",
    "speculation": "推测",
    "inference": "推测",
    "preference": "偏好",
    "question": "提问",
    "confirmation": "确认",
}

_DIFF_STATUS_LABELS: dict[str, str] = {
    "added": "新增",
    "modified": "修改",
    "removed": "删除",
    "renamed": "重命名",
    "unchanged": "未变",
}

_VALID_SIDES = frozenset({"current", "base", "head", "merged"})
_VALID_EVIDENCE_STATUSES = frozenset(EVIDENCE_LABELS.keys())
_ARCH_DIAGRAM_ID = "blk-arch-map"
_ARCH_PANEL_ID = "panel-architecture"


def _strip_bad_chars(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = _CTRL_RE.sub(" ", text)
    text = _EMOJI_RE.sub("", text)
    return text.strip()


def _clip(value: Any, limit: int) -> str:
    text = _strip_bad_chars(value)
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    return text[: limit - 3].rstrip() + "..."


def _escape_inline(value: Any, limit: int = _TEXT_LIMIT) -> str:
    """将模型原始文本转义为 Archify inline 语法安全文本，避免误解析为链接或 HTML。"""
    text = _strip_bad_chars(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _INLINE_SPECIAL_RE.sub(r"\\\1", text)
    if len(text) <= limit:
        return text
    cut = text[: limit - 3].rstrip()
    # 避免截断留下孤立尾随反斜杠
    trailing_slashes = 0
    for ch in reversed(cut):
        if ch == "\\":
            trailing_slashes += 1
        else:
            break
    if trailing_slashes % 2 == 1:
        cut = cut[:-1]
    return cut + "..."


def _compact_json(value: Any, limit: int = 400) -> str:
    if value is None:
        return "无"
    if isinstance(value, str):
        return _clip(value, limit) or "无"
    if isinstance(value, (int, float, bool)):
        return str(value)
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        raw = str(value)
    return _clip(raw, limit)


def _format_step_item(step: Any) -> str:
    if isinstance(step, str):
        return _strip_bad_chars(step)
    if isinstance(step, dict):
        src = _strip_bad_chars(step.get("from") or step.get("participant") or step.get("actor") or "")
        dst = _strip_bad_chars(step.get("to") or "")
        action = _strip_bad_chars(
            step.get("action")
            or step.get("text")
            or step.get("label")
            or step.get("description")
            or step.get("summary")
            or ""
        )
        route = ""
        if src and dst:
            route = f"{src} -> {dst}"
        elif src:
            route = src
        elif dst:
            route = dst
        if route and action:
            return f"{route}：{action}"
        return route or action or _compact_json(step, 200)
    return _strip_bad_chars(step)


def _safe_prefix(prefix: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "-", str(prefix or "id")).strip("-_")
    if not cleaned or not cleaned[0].isascii() or not cleaned[0].isalpha():
        cleaned = "id-" + cleaned if cleaned else "id"
    return cleaned[:24].rstrip("-_") or "id"


def safe_archify_id(raw: str, prefix: str = "id") -> str:
    """将任意对象标识清洗为满足 Archify schema 正则与长度限制的确定性 ID。"""
    original = str(raw or "")
    pfx = _safe_prefix(prefix)
    ascii_only = original.isascii()
    sanitized = re.sub(r"[^a-zA-Z0-9_-]+", "-", original).strip("-_")
    needs_hash = (not ascii_only) or (sanitized != original) or (not sanitized)
    if not sanitized:
        candidate = pfx
    elif not sanitized[0].isascii() or not sanitized[0].isalpha():
        candidate = f"{pfx}-{sanitized}"
        needs_hash = True
    else:
        candidate = sanitized

    if needs_hash:
        digest = hashlib.sha1(original.encode("utf-8")).hexdigest()[:8]
        base_limit = _ARCHIFY_MAX_ID_LEN - 9
        candidate = f"{candidate[:base_limit].rstrip('-_')}-{digest}"
    elif len(candidate) > _ARCHIFY_MAX_ID_LEN:
        digest = hashlib.sha1(original.encode("utf-8")).hexdigest()[:8]
        base_limit = _ARCHIFY_MAX_ID_LEN - 9
        candidate = f"{candidate[:base_limit].rstrip('-_')}-{digest}"

    if not _ARCHIFY_ID_RE.match(candidate):
        digest = hashlib.sha1(original.encode("utf-8")).hexdigest()[:8]
        candidate = f"{pfx}-{digest}"
    return candidate[:_ARCHIFY_MAX_ID_LEN]


class _IdRegistry:
    """单文档命名空间内唯一且避开 Archify 保留字之 ID 分配器。"""

    def __init__(self, *, avoid_reserved: bool = False) -> None:
        self._avoid_reserved = avoid_reserved
        self._used: set[str] = set()
        self._by_key: dict[str, str] = {}

    def reserve(self, literal: str) -> str:
        self._used.add(literal)
        return literal

    def allocate(
        self,
        key: str,
        raw: str | None = None,
        prefix: str = "id",
        *,
        max_len: int = _ARCHIFY_MAX_ID_LEN,
    ) -> str:
        if key in self._by_key:
            return self._by_key[key]
        eff_max = max(12, min(int(max_len), _ARCHIFY_MAX_ID_LEN))
        base = safe_archify_id(raw if raw is not None else key, prefix=prefix)[:eff_max].rstrip("-_")
        if not base or not base[0].isascii() or not base[0].isalpha():
            base = safe_archify_id(f"{prefix}-{key}", prefix=prefix)[:eff_max]
        candidate = base
        counter = 2
        while self._conflicts(candidate):
            suffix = f"-{counter}"
            candidate = f"{base[: eff_max - len(suffix)].rstrip('-_')}{suffix}"
            counter += 1
        self._used.add(candidate)
        self._by_key[key] = candidate
        return candidate

    def _conflicts(self, candidate: str) -> bool:
        if candidate in self._used:
            return True
        if self._avoid_reserved and (
            candidate in _ARCHIFY_RESERVED_IDS or candidate.startswith("explainer-")
        ):
            return True
        return False

    def get(self, key: str) -> str | None:
        return self._by_key.get(key)


def _safe_output_path(output_name: str, fallback: str) -> str:
    candidate = str(output_name or "").replace("\\", "/").strip()
    if not candidate or candidate.startswith("/"):
        return fallback
    if _INVALID_OUTPUT_CHARS_RE.search(candidate):
        return fallback
    parts = [p for p in PurePosixPath(candidate).parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return fallback
    clean_parts: list[str] = []
    for part in parts:
        part = part.rstrip(". ")
        if not part or len(part) >= 256 or _WIN_RESERVED_RE.match(part):
            return fallback
        if "~" in part and re.search(r"~[1-9][0-9]*(?:\.|$)", part):
            return fallback
        clean_parts.append(part)
    rel = "/".join(clean_parts)
    if not rel.lower().endswith(".html"):
        rel = rel + ".html"
    return rel


_BAD_SOURCE_PATH_CHARS_RE = re.compile(r"[\\:\x00-\x1f\x7f?#]")
_SECRET_PATH_PART_RE = re.compile(r"(?:^\.env(?:\.|$)|\.(?:pem|key|p12|pfx)$|^id_(?:rsa|ed25519|ecdsa)$|^credentials\.json$)", re.IGNORECASE)


def _normalize_source_path(raw: str) -> str:
    """规范化为满足 Archify explainer/sources.mjs safePath 约束的相对路径，不合规则返回空串。"""
    text = _strip_bad_chars(raw).replace("\\", "/")
    if not text:
        return ""
    # carrier 常见 file.py#Symbol 形式，剥除锚点保留文件路径
    text = text.split("#", 1)[0].split("?", 1)[0].strip()
    if not text or " " in text or text.startswith("/"):
        return ""
    if _BAD_SOURCE_PATH_CHARS_RE.search(text) or len(text) > _SHORT_LIMIT:
        return ""
    parts = text.split("/")
    if any((not p) or p in (".", "..") or p.lower() == ".git" or _SECRET_PATH_PART_RE.search(p) for p in parts):
        return ""
    return text


def _is_safe_rel_path(raw: str) -> bool:
    return bool(_normalize_source_path(raw))


def _unknown_scopes_list(model: dict[str, Any]) -> list[dict[str, str]]:
    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    raw = manifest.get("unknown_scopes") or []
    result: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, dict):
            scope = _strip_bad_chars(item.get("scope") or item.get("path") or item.get("id") or "")
            reason = _strip_bad_chars(item.get("reason") or item.get("note") or "")
            if scope:
                result.append({"scope": scope, "reason": reason or "尚未建模"})
        elif isinstance(item, str) and item.strip():
            result.append({"scope": _strip_bad_chars(item), "reason": "尚未建模"})
    return result


def _object_display_name(obj: dict[str, Any], fallback_id: str) -> str:
    for key in ("title", "label", "name", "summary", "scope"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return _strip_bad_chars(val)
    return fallback_id


def _infer_component_type(comp: dict[str, Any], state_owners: set[str]) -> str:
    cid = str(comp.get("id") or "").lower()
    role = str(comp.get("role") or "").lower()
    path = str(comp.get("path_prefix") or "").lower()
    blob = f"{cid} {role} {path}"
    if any(k in blob for k in ("frontend", "client", "player", "browser", "ui", "view", "render")):
        return "frontend"
    if any(k in blob for k in ("security", "auth", "guard", "gate", "rubric", "budget", "verify", "validat", "judge")):
        return "security"
    if cid in state_owners or any(k in blob for k in ("database", "store", "cache", "table", "model", "persist", "manifest", "db", "schema")):
        return "database"
    if any(k in blob for k in ("queue", "bus", "event", "dispatch", "stream", "pipeline", "broker")):
        return "messagebus"
    if any(k in blob for k in ("external", "adapter", "third", "remote", "api_client")):
        return "external"
    if any(k in blob for k in ("cloud", "infra", "deploy", "k8s", "s3")):
        return "cloud"
    return "backend"


def _drift_stale_set(drift_report: dict[str, Any] | None) -> set[str]:
    if not isinstance(drift_report, dict):
        return set()
    ids: set[str] = set()
    for item in drift_report.get("stale_evidence_ids") or []:
        if item:
            ids.add(str(item))
    for item in drift_report.get("impacted_object_ids") or []:
        if item:
            ids.add(str(item))
    return ids


def _build_evidence_map(model: dict[str, Any]) -> dict[str, dict[str, Any]]:
    ev_map: dict[str, dict[str, Any]] = {}
    for ev in model.get("evidence") or []:
        if isinstance(ev, dict) and ev.get("id"):
            ev_map[str(ev["id"])] = ev
    return ev_map


def _evaluate_evidence_tier(
    ev: dict[str, Any],
    drift_stale_ids: set[str],
) -> tuple[str, str, str]:
    """返回 (status, verification_kind, tier)，委托 project_model 统一回执与五档口径并叠加漂移过期集合。"""
    ev_id = str(ev.get("id") or "")
    raw_status = str(ev.get("status") or "missing").strip().lower()
    norm_status = raw_status if raw_status in _VALID_EVIDENCE_STATUSES else "missing"
    vk_raw = str(ev.get("verification_kind") or "").strip().lower()
    norm_vk = vk_raw if vk_raw in _VALID_VERIFICATION_KINDS else ""
    ev_norm = ev
    if ev.get("status") != norm_status or (vk_raw and ev.get("verification_kind") != norm_vk):
        ev_norm = dict(ev)
        ev_norm["status"] = norm_status
        ev_norm["verification_kind"] = norm_vk

    evaluated = _evaluate_evidence_item(ev_norm, None)
    eff_status = str(evaluated["status"])
    eff_kind = str(evaluated["verification_kind"])
    tier = str(evaluated["tier"])
    receipt_eval = _evaluate_execution_receipt(ev_norm, None)

    if ev.get("refuted") or receipt_eval["reason_code"] == "nonzero_exit_code":
        eff_status, eff_kind, tier = "stale", "counter_example", "stale_or_refuted"
    elif ev_id in drift_stale_ids and eff_status in ("verified", "inferred"):
        eff_status = "stale"
        if eff_kind not in ("counter_example", "stale_hash"):
            eff_kind = "stale_hash"
        tier = "stale_or_refuted"

    if eff_status not in _VALID_EVIDENCE_STATUSES:
        eff_status = "missing"
    return eff_status, eff_kind, tier


def _effective_ev_status(ev: dict[str, Any], drift_stale_ids: set[str]) -> str:
    return _evaluate_evidence_tier(ev, drift_stale_ids)[0]


def _classify_object_evidence(
    obj: dict[str, Any],
    ev_map: dict[str, dict[str, Any]],
    drift_stale_ids: set[str],
) -> tuple[str, list[str], list[str]]:
    """返回 (status, missing_evidence_ids, stale_evidence_ids)；仅全部支撑证据均实测时标为 verified。"""
    oid = str(obj.get("id") or "")
    kind = str(obj.get("kind") or "")
    if kind == "evidence":
        st = _effective_ev_status(obj, drift_stale_ids)
        return (
            st,
            [oid] if st == "missing" else [],
            [oid] if st == "stale" else [],
        )

    ev_ids = [str(e) for e in (obj.get("evidence") or []) if e]
    ev_statuses: list[str] = []
    missing_ids: list[str] = []
    stale_ids: list[str] = []
    for eid in ev_ids:
        rec = ev_map.get(eid)
        if rec is None:
            ev_statuses.append("missing")
            missing_ids.append(eid)
        else:
            st = _effective_ev_status(rec, drift_stale_ids)
            ev_statuses.append(st)
            if st == "missing":
                missing_ids.append(eid)
            elif st == "stale":
                stale_ids.append(eid)

    own_status_raw = str(obj.get("evidence_status") or "").strip().lower()
    own_status = own_status_raw if own_status_raw in _VALID_EVIDENCE_STATUSES else ""

    if oid and oid in drift_stale_ids and (own_status == "verified" or "verified" in ev_statuses):
        stale_ids = sorted(set(stale_ids) | {oid})
        return "stale", sorted(set(missing_ids)), stale_ids

    if own_status and own_status != "verified":
        if own_status == "stale":
            stale_ids = sorted(set(stale_ids))
        return own_status, sorted(set(missing_ids)), sorted(set(stale_ids))

    if not ev_statuses:
        return own_status or "missing", sorted(set(missing_ids)), sorted(set(stale_ids))
    if "stale" in ev_statuses:
        return "stale", sorted(set(missing_ids)), sorted(set(stale_ids))
    if "missing" in ev_statuses:
        return "missing", sorted(set(missing_ids)), sorted(set(stale_ids))
    if "inferred" in ev_statuses:
        return "inferred", sorted(set(missing_ids)), sorted(set(stale_ids))
    return "verified", [], []


def _summarize_evidence(
    model: dict[str, Any],
    drift_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ev_map = _build_evidence_map(model)
    drift_stale = _drift_stale_set(drift_report)
    counts = {k: 0 for k in EVIDENCE_LABELS}
    by_status: dict[str, list[str]] = {k: [] for k in EVIDENCE_LABELS}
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
    by_tier: dict[str, list[str]] = {k: [] for k in EVIDENCE_TIER_LABELS}
    for eid in sorted(ev_map.keys()):
        st, vk, tier = _evaluate_evidence_tier(ev_map[eid], drift_stale)
        counts[st] += 1
        by_status[st].append(eid)
        tiers[tier] += 1
        by_tier[tier].append(eid)
        if tier == "source_verified" and vk == "symbol_verified":
            tiers["symbol_verified"] += 1
        elif tier == "source_verified" and vk == "file_exists":
            tiers["file_exists_only"] += 1
        elif tier == "inferred_or_declared" and vk == "command_declared":
            tiers["command_declared"] += 1

    idx = index_model(model)
    obj_counts = {k: 0 for k in EVIDENCE_LABELS}
    for oid in sorted(idx["by_id"].keys()):
        st, _, _ = _classify_object_evidence(idx["by_id"][oid], ev_map, drift_stale)
        obj_counts[st] += 1

    quality_metrics = compute_model_quality(model, root=None)

    return {
        "counts": counts,
        "labels": dict(EVIDENCE_LABELS),
        "tiers": tiers,
        "tier_labels": dict(EVIDENCE_TIER_LABELS),
        "by_tier": by_tier,
        "quality_metrics": quality_metrics,
        "object_counts": obj_counts,
        "verified_evidence_ids": by_status["verified"],
        "inferred_evidence_ids": by_status["inferred"],
        "missing_evidence_ids": by_status["missing"],
        "stale_evidence_ids": by_status["stale"],
        "has_evidence_gaps": bool(
            counts["missing"] or counts["stale"] or not ev_map
        ),
    }


def _iter_mechanisms(model: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    for dk in sorted(domains.keys()):
        dobj = domains[dk]
        if not isinstance(dobj, dict):
            continue
        for mech in dobj.get("mechanisms") or []:
            if isinstance(mech, dict) and mech.get("id"):
                items.append(mech)
    return sorted(items, key=lambda x: str(x.get("id") or ""))


def _iter_scenarios(model: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    for dk in sorted(domains.keys()):
        dobj = domains[dk]
        if not isinstance(dobj, dict):
            continue
        for scen in dobj.get("scenarios") or []:
            if isinstance(scen, dict) and scen.get("id"):
                items.append(scen)
    return sorted(items, key=lambda x: str(x.get("id") or ""))


def _edge_id_key(edge: dict[str, Any]) -> str:
    explicit = str(edge.get("id") or "").strip()
    if explicit:
        return explicit
    src = str(edge.get("from") or "")
    dst = str(edge.get("to") or "")
    contract = str(edge.get("contract") or "")
    return f"edge:{src}->{dst}:{contract}"


def _collect_diff_status_map(diff: dict[str, Any] | None) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """从 diff_models 输出提取 {object_id: status} 与 {object_id: object_snapshot}。"""
    status_map: dict[str, str] = {}
    snapshots: dict[str, dict[str, Any]] = {}
    if not isinstance(diff, dict):
        return status_map, snapshots

    dims = diff.get("dimensions")
    if not isinstance(dims, dict):
        return status_map, snapshots

    priority = {"unchanged": 0, "modified": 1, "renamed": 2, "added": 3, "removed": 3}

    def set_status(oid: str, st: str) -> None:
        if not oid:
            return
        cur = status_map.get(oid)
        if cur is None or priority.get(st, 0) > priority.get(cur, 0):
            status_map[oid] = st

    for dim_name in DIFF_DIMENSIONS:
        dim = dims.get(dim_name)
        if not isinstance(dim, dict):
            continue
        for item in dim.get("added") or []:
            if isinstance(item, dict) and item.get("id"):
                oid = str(item["id"])
                set_status(oid, "added")
                if isinstance(item.get("object"), dict):
                    snapshots.setdefault(oid, item["object"])
        for item in dim.get("removed") or []:
            if isinstance(item, dict) and item.get("id"):
                oid = str(item["id"])
                set_status(oid, "removed")
                if isinstance(item.get("object"), dict):
                    snapshots.setdefault(oid, item["object"])
        for item in dim.get("modified") or []:
            if isinstance(item, dict) and item.get("id"):
                set_status(str(item["id"]), "modified")
        for item in dim.get("renamed") or []:
            if isinstance(item, dict):
                if item.get("old_id"):
                    set_status(str(item["old_id"]), "renamed")
                if item.get("new_id"):
                    set_status(str(item["new_id"]), "renamed")
        for oid in dim.get("unchanged_ids") or []:
            set_status(str(oid), "unchanged")

    return status_map, snapshots


def _arch_change_status(raw_status: str | None) -> str:
    if raw_status == "added":
        return "added"
    if raw_status == "removed":
        return "removed"
    if raw_status in ("modified", "renamed"):
        return "modified"
    return "unchanged"


def _merge_models_for_arch(
    base_model: dict[str, Any],
    target_model: dict[str, Any] | None,
    diff: dict[str, Any] | None,
) -> dict[str, Any]:
    """合成 base 与 target 组件/边的并集，供 merged 三态架构图完整展示增删改节点。"""
    merged = copy.deepcopy(base_model)
    arch = merged.setdefault("architecture", {})
    comps: list[dict[str, Any]] = [
        copy.deepcopy(c) for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")
    ]
    comp_ids = {str(c["id"]) for c in comps}
    edges: list[dict[str, Any]] = [
        copy.deepcopy(e) for e in (arch.get("edges") or []) if isinstance(e, dict)
    ]
    edge_keys = {_edge_id_key(e) for e in edges}

    if isinstance(target_model, dict):
        t_arch = target_model.get("architecture") or {}
        for comp in t_arch.get("components") or []:
            if isinstance(comp, dict) and comp.get("id") and str(comp["id"]) not in comp_ids:
                comps.append(copy.deepcopy(comp))
                comp_ids.add(str(comp["id"]))
        for edge in t_arch.get("edges") or []:
            if isinstance(edge, dict):
                ek = _edge_id_key(edge)
                if ek not in edge_keys:
                    edges.append(copy.deepcopy(edge))
                    edge_keys.add(ek)
    elif isinstance(diff, dict):
        struct = (diff.get("dimensions") or {}).get("structure") or {}
        for item in struct.get("added") or []:
            obj = item.get("object") if isinstance(item, dict) else None
            if not isinstance(obj, dict):
                continue
            kind = str(item.get("kind") or obj.get("kind") or "")
            if kind == "component" and obj.get("id") and str(obj["id"]) not in comp_ids:
                comps.append(copy.deepcopy(obj))
                comp_ids.add(str(obj["id"]))
            elif kind == "edge":
                ek = _edge_id_key(obj)
                if ek not in edge_keys:
                    edges.append(copy.deepcopy(obj))
                    edge_keys.add(ek)

    arch["components"] = sorted(comps, key=lambda c: str(c["id"]))
    arch["edges"] = sorted(edges, key=_edge_id_key)
    return merged


def _build_arch_id_map(
    model: dict[str, Any],
    diff: dict[str, Any] | None = None,
) -> dict[str, str]:
    """生成稳定组件 ID 到 Archify 节点 ID 的确定性映射。"""
    reg = _IdRegistry(avoid_reserved=False)
    comp_ids: set[str] = set()
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    for comp in arch.get("components") or []:
        if isinstance(comp, dict) and comp.get("id"):
            comp_ids.add(str(comp["id"]))
    if isinstance(diff, dict):
        struct = (diff.get("dimensions") or {}).get("structure") or {}
        for bucket in ("added", "removed"):
            for item in struct.get(bucket) or []:
                if isinstance(item, dict) and item.get("kind") == "component" and item.get("id"):
                    comp_ids.add(str(item["id"]))
    mapping: dict[str, str] = {}
    for cid in sorted(comp_ids):
        mapping[cid] = reg.allocate(f"comp:{cid}", cid, prefix="comp")
    return mapping


def _resolve_focus_components(model: dict[str, Any], focus_id: str | None) -> set[str]:
    if not focus_id:
        return set()
    idx = index_model(model)
    obj = idx["by_id"].get(focus_id)
    if not isinstance(obj, dict):
        return set()
    if obj.get("kind") == "component":
        return {focus_id}
    related: set[str] = set()
    for key in ("components", "participants"):
        for val in obj.get(key) or []:
            if isinstance(val, str) and val in idx["by_id"] and idx["by_id"][val].get("kind") == "component":
                related.add(val)
    if obj.get("kind") == "domain":
        for cid, cobj in idx["by_id"].items():
            if cobj.get("kind") == "component" and cobj.get("domain") == focus_id:
                related.add(cid)
    return related


def build_architecture_spec(
    model: dict[str, Any],
    *,
    title: str | None = None,
    output_name: str = "architecture.html",
    diff: dict[str, Any] | None = None,
    side: str = "current",
    focus_id: str | None = None,
    drift_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """生成严格符合 Archify architecture.schema.json 的原生架构输入。"""
    if side not in _VALID_SIDES:
        raise ValueError(f"unsupported architecture side: {side!r}; expected one of {sorted(_VALID_SIDES)}")

    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    project_name = _strip_bad_chars(manifest.get("project") or "") or "项目架构"
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    ev_map = _build_evidence_map(model)
    drift_stale = _drift_stale_set(drift_report)
    diff_status, diff_snapshots = _collect_diff_status_map(diff)

    state_owners: set[str] = set()
    owner_roles: dict[str, set[str]] = {}
    for st in arch.get("state_ownership") or []:
        if isinstance(st, dict) and st.get("owner_module"):
            mod_id = str(st["owner_module"])
            state_owners.add(mod_id)
            st_kind = str(st.get("kind") or "authority").strip().lower()
            owner_roles.setdefault(mod_id, set()).add(
                "Projection" if st_kind in ("projection", "derived", "view", "cache") else "Authority"
            )
    raw_comps: dict[str, dict[str, Any]] = {}
    for comp in arch.get("components") or []:
        if isinstance(comp, dict) and comp.get("id"):
            raw_comps[str(comp["id"])] = comp

    # 若 diff 含 added/removed 组件且模型侧尚未收录，依 side 补齐
    if isinstance(diff, dict):
        struct = (diff.get("dimensions") or {}).get("structure") or {}
        if side in ("merged", "head"):
            for item in struct.get("added") or []:
                if isinstance(item, dict) and item.get("kind") == "component" and item.get("id"):
                    obj = item.get("object")
                    if isinstance(obj, dict):
                        raw_comps.setdefault(str(item["id"]), obj)
        if side in ("merged", "base"):
            for item in struct.get("removed") or []:
                if isinstance(item, dict) and item.get("kind") == "component" and item.get("id"):
                    obj = item.get("object")
                    if isinstance(obj, dict):
                        raw_comps.setdefault(str(item["id"]), obj)

    comp_id_map = _build_arch_id_map(model, diff)
    # 确保补充进来的组件也有确定 ID
    extra_reg = _IdRegistry(avoid_reserved=False)
    for used_id in comp_id_map.values():
        extra_reg.reserve(used_id)
    for cid in sorted(raw_comps.keys()):
        if cid not in comp_id_map:
            comp_id_map[cid] = extra_reg.allocate(f"comp:{cid}", cid, prefix="comp")

    focus_comps = _resolve_focus_components(model, focus_id)
    show_changes = diff is not None and side in ("merged", "current")

    components_out: list[dict[str, Any]] = []
    domain_groups: dict[str, list[str]] = {}
    included_raw_ids: set[str] = set()

    for cid in sorted(raw_comps.keys()):
        comp = raw_comps[cid]
        raw_st = diff_status.get(cid, "unchanged") if diff is not None else "unchanged"
        if side == "base" and raw_st == "added":
            continue
        if side == "head" and raw_st == "removed":
            continue
        if side == "base" and cid in diff_snapshots:
            comp = diff_snapshots[cid]

        arch_id = comp_id_map[cid]
        included_raw_ids.add(cid)
        ev_status, missing_evs, stale_evs = _classify_object_evidence(comp, ev_map, drift_stale)
        ev_label = EVIDENCE_LABELS[ev_status]
        domain_id = _strip_bad_chars(comp.get("domain") or "") or "未分域"
        label = _clip(_object_display_name(comp, cid), _LABEL_LIMIT)
        sub_parts = [domain_id, ev_label]
        role_tags = owner_roles.get(cid)
        if role_tags:
            sub_parts.append("/".join(sorted(role_tags)))
        if show_changes and raw_st != "unchanged":
            sub_parts.append(_DIFF_STATUS_LABELS.get(raw_st, raw_st))
        sublabel = _clip(" · ".join(sub_parts), _SUBLABEL_LIMIT)

        role = _strip_bad_chars(comp.get("role") or "") or "未填写职责"
        ports = comp.get("ports") or []
        port_names = [
            _strip_bad_chars(p.get("signature") or p.get("name") or "")
            for p in ports
            if isinstance(p, dict) and (p.get("signature") or p.get("name"))
        ]
        src_files = [
            _strip_bad_chars(sf)
            for sf in (comp.get("source_files") or [])
            if isinstance(sf, str) and sf.strip()
        ]
        if not src_files and comp.get("path_prefix"):
            src_files = [_strip_bad_chars(comp["path_prefix"])]

        exp_lines = [role, f"证据状态：{ev_label} [{ev_status}]"]
        if missing_evs:
            exp_lines.append(f"缺失证据：{len(missing_evs)} 项")
        if stale_evs:
            exp_lines.append(f"过期证据：{len(stale_evs)} 项")
        if port_names:
            exp_lines.append("端口：" + "；".join(port_names[:3]))
        if src_files:
            exp_lines.append("来源：" + "、".join(src_files[:3]))
        explanation = _clip("。".join(exp_lines), _EXPLANATION_LIMIT)

        detail_parts = [f"对象：{cid}", f"证据：{ev_label}"]
        if src_files:
            detail_parts.append("文件：" + ", ".join(src_files[:3]))
        detail = _clip(" | ".join(detail_parts), _DETAIL_LIMIT)

        node: dict[str, Any] = {
            "id": arch_id,
            "type": _infer_component_type(comp, state_owners),
            "label": label,
            "sublabel": sublabel,
            "explanation": explanation,
            "detail": detail,
        }
        if show_changes and diff is not None:
            node["change"] = _arch_change_status(raw_st)
        if cid in focus_comps:
            node["emphasis"] = True
        components_out.append(node)
        domain_groups.setdefault(domain_id, []).append(arch_id)

    if not components_out:
        unknown_cnt = len(_unknown_scopes_list(model))
        components_out.append({
            "id": "empty_baseline",
            "type": "external",
            "label": "空基线（暂无组件）",
            "sublabel": "缺证据",
            "explanation": _clip(
                f"当前模型尚无已建模组件，证据状态为缺证据 [missing]。"
                f"未知范围 {unknown_cnt} 项，不代表项目无既有代码。",
                _EXPLANATION_LIMIT,
            ),
            "detail": "对象：empty_baseline | 状态：空基线",
        })

    # 构建边界（按域分组，仅在有 >=2 个域且组件均被唯一覆盖时启用）
    boundaries_out: list[dict[str, Any]] = []
    if len(components_out) >= 2 and len(domain_groups) >= 2:
        for dom_id in sorted(domain_groups.keys()):
            wraps = domain_groups[dom_id]
            if wraps:
                boundaries_out.append({
                    "kind": "region",
                    "label": _clip(f"域 {dom_id}", _LABEL_LIMIT),
                    "wraps": wraps,
                })

    # 构建连接（合并 diff 中的增删边并过滤悬空端点）
    raw_edges: dict[str, dict[str, Any]] = {}
    for edge in arch.get("edges") or []:
        if isinstance(edge, dict) and edge.get("from") and edge.get("to"):
            raw_edges[_edge_id_key(edge)] = edge
    if isinstance(diff, dict):
        struct = (diff.get("dimensions") or {}).get("structure") or {}
        if side in ("merged", "head"):
            for item in struct.get("added") or []:
                obj = item.get("object") if isinstance(item, dict) else None
                if isinstance(obj, dict) and item.get("kind") == "edge" and obj.get("from") and obj.get("to"):
                    raw_edges.setdefault(_edge_id_key(obj), obj)
        if side in ("merged", "base"):
            for item in struct.get("removed") or []:
                obj = item.get("object") if isinstance(item, dict) else None
                if isinstance(obj, dict) and item.get("kind") == "edge" and obj.get("from") and obj.get("to"):
                    raw_edges.setdefault(_edge_id_key(obj), obj)

    # 密集自动布局下省略连线文字标签（契约完整保留在 detail 中），避免标签压盖相邻节点
    dense_graph = len(components_out) > 6 or len(raw_edges) > 8
    edge_reg = _IdRegistry(avoid_reserved=False)
    for used_id in comp_id_map.values():
        edge_reg.reserve(used_id)
    connections_out: list[dict[str, Any]] = []
    for ekey in sorted(raw_edges.keys()):
        if len(connections_out) >= _ARCHIFY_MAX_ITEMS:
            break
        edge = raw_edges[ekey]
        src_raw = str(edge.get("from") or "")
        dst_raw = str(edge.get("to") or "")
        if src_raw not in included_raw_ids or dst_raw not in included_raw_ids:
            continue
        raw_st = diff_status.get(ekey, "unchanged") if diff is not None else "unchanged"
        if side == "base" and raw_st == "added":
            continue
        if side == "head" and raw_st == "removed":
            continue
        conn_id = edge_reg.allocate(ekey, f"e_{src_raw}_{dst_raw}", prefix="edge")
        contract_name = _clip(edge.get("contract") or "", 40)
        reason_raw = _strip_bad_chars(edge.get("reason") or "")
        detail_parts = []
        if contract_name:
            detail_parts.append(f"契约：{contract_name}")
        if reason_raw:
            detail_parts.append(reason_raw)
        detail_txt = _clip("；".join(detail_parts), _DETAIL_LIMIT)
        conn: dict[str, Any] = {
            "id": conn_id,
            "from": comp_id_map[src_raw],
            "to": comp_id_map[dst_raw],
        }
        if contract_name and not dense_graph:
            conn["label"] = contract_name
        if detail_txt:
            conn["detail"] = detail_txt
        if show_changes and diff is not None:
            conn["change"] = _arch_change_status(raw_st)
        if src_raw in focus_comps or dst_raw in focus_comps:
            conn["emphasis"] = True
        connections_out.append(conn)

    side_label_map = {
        "current": "当前",
        "base": "基线",
        "head": "目标",
        "merged": "差异合并",
    }
    spec_title = _clip(title or f"{project_name} · {side_label_map[side]}架构", _SHORT_LIMIT)
    meta: dict[str, Any] = {
        "title": spec_title,
        "output": _safe_output_path(output_name, "architecture.html"),
        "locale": "zh-CN",
        "feedback_links": False,
    }

    views: list[dict[str, Any]] = []
    view_reg = _IdRegistry(avoid_reserved=False)
    if focus_comps:
        focus_arch_ids = [comp_id_map[c] for c in sorted(focus_comps) if c in comp_id_map]
        if focus_arch_ids:
            views.append({
                "id": view_reg.allocate("view:focus", "focus-view", prefix="view"),
                "label": _clip(f"聚焦 {focus_id}", 48),
                "focus": focus_arch_ids,
                "note": _clip(f"高亮与 {focus_id} 直接关联的组件", 140),
            })
    for dom_id in sorted(domain_groups.keys(), key=lambda d: (-len(domain_groups[d]), d)):
        if len(views) >= 5:
            break
        wraps = domain_groups[dom_id]
        if wraps and len(domain_groups) > 1:
            views.append({
                "id": view_reg.allocate(f"view:{dom_id}", f"view-{dom_id}", prefix="view"),
                "label": _clip(dom_id, 48),
                "focus": wraps,
                "note": _clip(f"{dom_id} 域内的 {len(wraps)} 个组件", 140),
            })
    if views:
        meta["views"] = views

    spec: dict[str, Any] = {
        "schema_version": 1,
        "diagram_type": "architecture",
        "meta": meta,
        "layout": {"mode": "auto"},
        "components": components_out,
    }
    if boundaries_out:
        spec["boundaries"] = boundaries_out
    if connections_out:
        spec["connections"] = connections_out
    return spec


class _SourceBook:
    """Archify explainer sources 注册表：保证 ID 唯一、总条数 <= 500、零悬空引用。"""

    def __init__(self, target_reg: _IdRegistry) -> None:
        self._target_reg = target_reg
        self._reg = _IdRegistry(avoid_reserved=True)
        self._entries: list[dict[str, Any]] = []
        self._key_to_id: dict[str, str] = {}

    def add(self, key: str, title: str, *, path: str = "") -> str | None:
        if key in self._key_to_id:
            return self._key_to_id[key]
        if len(self._entries) >= _ARCHIFY_MAX_ITEMS:
            return None
        sid = self._reg.allocate(key, key, prefix="src")
        # 避免与生成的 source-<id> DOM 锚点撞车
        while self._target_reg._conflicts(f"source-{sid}"):
            sid = self._reg.allocate(f"{key}:{len(self._entries)}", f"{key}-{len(self._entries)}", prefix="src")
        self._target_reg.reserve(f"source-{sid}")
        entry: dict[str, Any] = {
            "id": sid,
            "title": _clip(title, _TEXT_LIMIT) or sid,
        }
        norm_path = _normalize_source_path(path)
        if norm_path:
            entry["path"] = norm_path
        self._entries.append(entry)
        self._key_to_id[key] = sid
        return sid

    def get(self, key: str) -> str | None:
        return self._key_to_id.get(key)

    def ref_link(self, key: str, label: str) -> str:
        sid = self._key_to_id.get(key)
        safe_label = _escape_inline(label, 80) or "来源"
        if sid:
            return f"[{safe_label}](source:{sid})"
        return safe_label

    @property
    def entries(self) -> list[dict[str, Any]]:
        return list(self._entries)


def _format_ref_links(source_book: _SourceBook, keys: list[str], fallback: str = "无") -> str:
    links: list[str] = []
    seen: set[str] = set()
    for key in keys:
        if not key or key in seen:
            continue
        seen.add(key)
        if source_book.get(key):
            links.append(source_book.ref_link(key, key))
    if not links:
        return _escape_inline(fallback)
    return "、".join(links[:6])


def _register_model_sources(
    model: dict[str, Any],
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    source_book: _SourceBook,
) -> dict[str, str]:
    """按优先级注册模型对象与源码文件为 Archify source，返回 {object_id_or_file: source_id}。"""
    mapping: dict[str, str] = {}

    def reg_obj(oid: str, obj: dict[str, Any], path_hint: str = "") -> None:
        if not oid:
            return
        st, _, _ = _classify_object_evidence(obj, ev_map, drift_stale)
        label = _object_display_name(obj, oid)
        title = f"[{EVIDENCE_LABELS[st]}] {oid} · {label}"
        sid = source_book.add(oid, title, path=path_hint)
        if sid:
            mapping[oid] = sid

    # 第一优先级：场景、机制、决策、契约、组件
    for scen in _iter_scenarios(model):
        reg_obj(str(scen["id"]), scen)
    for mech in _iter_mechanisms(model):
        reg_obj(str(mech["id"]), mech)
    for dec in model.get("decisions") or []:
        if isinstance(dec, dict) and dec.get("id"):
            reg_obj(str(dec["id"]), dec)
    for con in model.get("constraints") or []:
        if isinstance(con, dict) and con.get("id"):
            path = str(con.get("command") or "")
            reg_obj(str(con["id"]), con, path_hint=path if _is_safe_rel_path(path) else "")
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    for comp in arch.get("components") or []:
        if isinstance(comp, dict) and comp.get("id"):
            sf = ""
            if comp.get("path_prefix"):
                sf = str(comp["path_prefix"])
            elif comp.get("source_files"):
                sf = str(comp["source_files"][0])
            reg_obj(str(comp["id"]), comp, path_hint=sf)

    # 第二优先级：证据记录（尤其是 verified / stale / inferred / missing）
    for ev in sorted(ev_map.values(), key=lambda x: str(x.get("id") or "")):
        eid = str(ev["id"])
        st = _effective_ev_status(ev, drift_stale)
        path = str(ev.get("path") or "")
        note = _strip_bad_chars(ev.get("note") or ev.get("command") or "")
        title = f"[{EVIDENCE_LABELS[st]}] {eid}" + (f" · {note}" if note else "")
        sid = source_book.add(eid, title, path=path)
        if sid:
            mapping[eid] = sid

    # 第三优先级：概念、能力、数据对象、域、规格
    for coll in ("concepts", "capabilities", "data_model", "specs"):
        for item in model.get(coll) or []:
            if isinstance(item, dict) and item.get("id"):
                path = str(item.get("path") or item.get("carrier") or "")
                reg_obj(str(item["id"]), item, path_hint=path if _is_safe_rel_path(path) else "")
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    for dk in sorted(domains.keys()):
        if isinstance(domains[dk], dict):
            reg_obj(dk, domains[dk])

    return mapping


def _safe_table_cell(text: str, *, assessment: str | None = None, verdict: str | None = None) -> dict[str, Any]:
    cell: dict[str, Any] = {"text": _clip(text, _TEXT_LIMIT) or "无"}
    if assessment in ("good", "caution", "bad"):
        cell["assessment"] = assessment
    if verdict:
        cell["verdict"] = _clip(verdict, _SHORT_LIMIT)
    return cell


def _evidence_assessment(status: str) -> str:
    if status == "verified":
        return "good"
    if status == "inferred":
        return "caution"
    return "bad"


def _extract_diagram_node_ids(spec: dict[str, Any]) -> set[str]:
    node_ids: set[str] = set()
    for key in ("components", "nodes", "participants", "states", "entities"):
        for item in spec.get(key) or []:
            if isinstance(item, dict) and item.get("id"):
                node_ids.add(str(item["id"]))
    return node_ids


def _build_diagram_block(
    *,
    diag_id: str,
    diagram_type: str,
    spec: dict[str, Any],
    source_book: _SourceBook,
    node_sources: dict[str, str] | None = None,
    node_blocks: dict[str, str] | None = None,
    changes: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    spec_copy = copy.deepcopy(spec)
    meta = spec_copy.setdefault("meta", {})
    if isinstance(meta, dict):
        meta["output"] = _safe_output_path(f"{diag_id}.html", f"{diag_id}.html")
        meta["feedback_links"] = False
    block: dict[str, Any] = {
        "id": diag_id,
        "type": "diagram",
        "diagramType": diagram_type,
        "spec": spec_copy,
    }
    valid_nodes = _extract_diagram_node_ids(spec_copy)
    valid_sources = {str(e["id"]) for e in source_book.entries if isinstance(e, dict) and e.get("id")}
    if node_sources:
        filtered_ns = {
            str(nid): str(sid)
            for nid, sid in node_sources.items()
            if str(nid) in valid_nodes and str(sid) in valid_sources
        }
        if filtered_ns:
            block["nodeSources"] = dict(list(filtered_ns.items())[:_ARCHIFY_MAX_ITEMS])
    if node_blocks:
        filtered_nb = {
            str(nid): str(bid)
            for nid, bid in node_blocks.items()
            if str(nid) in valid_nodes and str(bid)
        }
        if filtered_nb:
            block["nodeBlocks"] = dict(list(filtered_nb.items())[:_ARCHIFY_MAX_ITEMS])
    if changes:
        filtered_ch: list[dict[str, str]] = []
        seen_ch: set[str] = set()
        for item in changes:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("target") or "")
            ch = str(item.get("change") or "")
            if tid in valid_nodes and ch in ("added", "removed", "modified") and tid not in seen_ch:
                filtered_ch.append({"target": tid, "change": ch})
                seen_ch.add(tid)
        if filtered_ch:
            block["changes"] = filtered_ch[:_ARCHIFY_MAX_ITEMS]
    return block


def _clean_short_label(value: Any, limit: int, fallback: str = "项") -> str:
    txt = _strip_bad_chars(value).replace("\r", " ").replace("\n", " ")
    txt = re.sub(r"\s+", " ", txt).strip()
    txt = txt.replace("<", " ").replace(">", " ")
    txt = re.sub(r"\s+", " ", txt).strip()
    return _clip(txt, limit) or fallback


def _build_domain_tree_diagram(
    model: dict[str, Any],
    *,
    project_name: str,
    diff: dict[str, Any] | None,
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any] | None:
    domains_raw = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    caps_raw = [c for c in (model.get("capabilities") or []) if isinstance(c, dict) and c.get("id")]
    diff_status, diff_snapshots = _collect_diff_status_map(diff)

    domain_entries: dict[str, dict[str, Any]] = {
        str(dk): dv for dk, dv in domains_raw.items() if isinstance(dv, dict)
    }
    cap_entries: dict[str, dict[str, Any]] = {str(c["id"]): c for c in caps_raw}
    if isinstance(diff, dict):
        dims = diff.get("dimensions") if isinstance(diff.get("dimensions"), dict) else {}
        for dname in DIFF_DIMENSIONS:
            dim = dims.get(dname)
            if not isinstance(dim, dict):
                continue
            for item in dim.get("removed") or []:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                oid = str(item["id"])
                snap = item.get("object") if isinstance(item.get("object"), dict) else diff_snapshots.get(oid)
                if not isinstance(snap, dict):
                    continue
                if item.get("kind") == "domain":
                    domain_entries.setdefault(oid, snap)
                elif item.get("kind") == "capability":
                    cap_entries.setdefault(oid, snap)

    if not domain_entries and not cap_entries:
        return None

    diag_id = target_reg.allocate("diag:tree:domain", "diag-domain-tree", prefix="diag", max_len=_MAX_DIAGRAM_ID_LEN)
    node_reg = _IdRegistry(avoid_reserved=True)
    root_nid = node_reg.allocate("tree:root", f"root-{project_name}", prefix="tree", max_len=48)
    nodes: list[dict[str, Any]] = [
        {
            "id": root_nid,
            "label": _clean_short_label(project_name, 36, "项目"),
            "sublabel": _clean_short_label(f"{len(domain_entries)} 域 · {len(cap_entries)} 能力", 48),
        }
    ]
    node_sources: dict[str, str] = {}
    changes: list[dict[str, str]] = []

    dom_nid_map: dict[str, str] = {}
    for dk in sorted(domain_entries.keys()):
        if len(nodes) >= _MAX_TREE_NODES:
            break
        dobj = domain_entries[dk]
        dnid = node_reg.allocate(f"tree:dom:{dk}", f"dom-{dk}", prefix="dom", max_len=48)
        dom_nid_map[dk] = dnid
        dlabel = _clean_short_label(dobj.get("title") or dobj.get("milestone") or dk, 32, dk)
        dsub = _clean_short_label(dobj.get("responsibility") or dk, 42)
        node: dict[str, Any] = {"id": dnid, "parent": root_nid, "label": dlabel, "sublabel": dsub}
        raw_st = diff_status.get(dk, "unchanged") if diff is not None else "unchanged"
        if diff is not None and raw_st != "unchanged":
            ch = _arch_change_status(raw_st)
            node["change"] = ch
            changes.append({"target": dnid, "change": ch})
        nodes.append(node)
        sid = source_book.get(dk)
        if sid:
            node_sources[dnid] = sid

    caps_by_dom: dict[str, list[dict[str, Any]]] = {}
    unassigned_caps: list[dict[str, Any]] = []
    for cid in sorted(cap_entries.keys()):
        cobj = cap_entries[cid]
        cdom = str(cobj.get("domain") or "").strip()
        if cdom and cdom in dom_nid_map:
            caps_by_dom.setdefault(cdom, []).append(cobj)
        else:
            unassigned_caps.append(cobj)

    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    comps_by_dom: dict[str, list[dict[str, Any]]] = {}
    for comp in sorted((arch.get("components") or []), key=lambda x: str(x.get("id") or "")):
        if isinstance(comp, dict) and comp.get("id"):
            cdom = str(comp.get("domain") or "").strip()
            if cdom in dom_nid_map:
                comps_by_dom.setdefault(cdom, []).append(comp)

    cons_by_dom: dict[str, list[dict[str, Any]]] = {}
    for con in sorted((model.get("constraints") or []), key=lambda x: str(x.get("id") or "")):
        if isinstance(con, dict) and con.get("id"):
            cdom = str(con.get("domain") or "").strip()
            if cdom in dom_nid_map:
                cons_by_dom.setdefault(cdom, []).append(con)

    def _attach_child(parent_nid: str, obj: dict[str, Any], prefix: str) -> None:
        if len(nodes) >= _MAX_TREE_NODES:
            return
        oid = str(obj.get("id") or "").strip()
        if not oid:
            return
        cnid = node_reg.allocate(f"tree:{prefix}:{oid}", f"{prefix}-{oid}", prefix=prefix, max_len=48)
        clabel = _clean_short_label(_object_display_name(obj, oid), 32, oid)
        csub_raw = obj.get("summary") or obj.get("role") or obj.get("then") or ""
        cnode: dict[str, Any] = {"id": cnid, "parent": parent_nid, "label": clabel}
        if csub_raw:
            cnode["sublabel"] = _clean_short_label(csub_raw, 40)
        raw_st = diff_status.get(oid, "unchanged") if diff is not None else "unchanged"
        if diff is not None and raw_st != "unchanged":
            ch = _arch_change_status(raw_st)
            cnode["change"] = ch
            changes.append({"target": cnid, "change": ch})
        nodes.append(cnode)
        sid = source_book.get(oid)
        if sid:
            node_sources[cnid] = sid

    for dk in sorted(dom_nid_map.keys()):
        parent_nid = dom_nid_map[dk]
        dom_caps = caps_by_dom.get(dk) or []
        if dom_caps:
            for cobj in dom_caps[:10]:
                _attach_child(parent_nid, cobj, "cap")
        else:
            children = (comps_by_dom.get(dk) or [])[:4] or (cons_by_dom.get(dk) or [])[:4]
            for child in children:
                pfx = "cmp" if child.get("kind") == "component" else "con"
                _attach_child(parent_nid, child, pfx)

    for cobj in unassigned_caps[:10]:
        _attach_child(root_nid, cobj, "cap")

    if len(nodes) < 2:
        return None

    spec: dict[str, Any] = {
        "schema_version": 1,
        "diagram_type": "tree",
        "meta": {
            "title": _clean_short_label(f"{project_name} · 领域与能力层级", 64, "领域与能力层级"),
            "subtitle": "层级包含关系（非调用边）",
            "locale": "zh-CN",
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "layout": {"direction": "down"},
        "nodes": nodes,
    }
    return _build_diagram_block(
        diag_id=diag_id,
        diagram_type="tree",
        spec=spec,
        source_book=source_book,
        node_sources=node_sources,
        changes=changes if diff is not None else None,
    )


def _collect_data_entities(
    model: dict[str, Any],
    diff: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    merged: dict[str, dict[str, Any]] = {}
    for item in model.get("data_model") or []:
        if isinstance(item, dict) and item.get("id"):
            eid = str(item["id"]).strip()
            merged[eid] = dict(item)
    for item in arch.get("state_ownership") or []:
        if isinstance(item, dict) and item.get("id"):
            eid = str(item["id"]).strip()
            if eid in merged:
                for k, v in item.items():
                    if not merged[eid].get(k) and v:
                        merged[eid][k] = v
            else:
                merged[eid] = dict(item)
    if isinstance(diff, dict):
        dims = diff.get("dimensions") if isinstance(diff.get("dimensions"), dict) else {}
        for dim_name in ("data", "structure"):
            dim = dims.get(dim_name)
            if not isinstance(dim, dict):
                continue
            for entry in dim.get("removed") or []:
                if isinstance(entry, dict) and entry.get("kind") in ("data_object", "state_ownership") and entry.get("id"):
                    obj = entry.get("object")
                    if isinstance(obj, dict):
                        merged.setdefault(str(entry["id"]).strip(), dict(obj))
    return [merged[k] for k in sorted(merged.keys())[:_MAX_ERD_ENTITIES]]


def _build_data_model_erd_diagram(
    model: dict[str, Any],
    *,
    diff: dict[str, Any] | None,
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any] | None:
    raw_entities = _collect_data_entities(model, diff=diff)
    if len(raw_entities) < 2:
        return None
    diff_status, _ = _collect_diff_status_map(diff)
    diag_id = target_reg.allocate("diag:erd:data", "diag-data-erd", prefix="diag", max_len=_MAX_DIAGRAM_ID_LEN)
    ent_reg = _IdRegistry(avoid_reserved=True)
    raw_to_erd: dict[str, str] = {}
    for ent in raw_entities:
        raw_id = str(ent["id"]).strip()
        raw_to_erd[raw_id] = ent_reg.allocate(f"ent:{raw_id}", raw_id, prefix="ent", max_len=48)

    entities_out: list[dict[str, Any]] = []
    relationships_out: list[dict[str, Any]] = []
    rel_reg = _IdRegistry(avoid_reserved=False)
    node_sources: dict[str, str] = {}
    changes: list[dict[str, str]] = []
    seen_rels: set[tuple[str, str, str]] = set()

    # 按 tag（域带）分行排列，确保每个 tag 严格占据实心 1xN 矩形（避免 Archify ERD L 型域带报错）
    tag_buckets: dict[str, list[str]] = {}
    ent_tags: dict[str, str] = {}
    for ent in raw_entities:
        raw_id = str(ent["id"]).strip()
        st_kind = str(ent.get("kind") or "authority").strip()
        if st_kind == "data_object":
            st_kind = str(ent.get("ownership") or "authority").strip()
        tlabel = _clean_short_label(st_kind, 20, "entity")
        ent_tags[raw_id] = tlabel
        tag_buckets.setdefault(tlabel, []).append(raw_id)

    pos_by_raw_id: dict[str, tuple[int, int]] = {}
    use_domain_tags = len(tag_buckets) <= 13 and all(len(v) <= 13 for v in tag_buckets.values())
    if use_domain_tags:
        cur_row = 0
        for tlabel in sorted(tag_buckets.keys()):
            for col_idx, raw_id in enumerate(tag_buckets[tlabel]):
                pos_by_raw_id[raw_id] = (cur_row, col_idx)
            cur_row += 1
    else:
        for idx, ent in enumerate(raw_entities):
            pos_by_raw_id[str(ent["id"]).strip()] = (idx // 3, idx % 3)

    for idx, ent in enumerate(raw_entities):
        raw_id = str(ent["id"]).strip()
        erd_id = raw_to_erd[raw_id]
        st_kind = str(ent.get("kind") or "authority").strip()
        if st_kind == "data_object":
            st_kind = str(ent.get("ownership") or "authority").strip()
        carrier = _strip_bad_chars(ent.get("carrier") or ent.get("path") or "")
        owner_mod = _strip_bad_chars(ent.get("owner_module") or ent.get("owner") or "")
        rebuilt_by = _strip_bad_chars(ent.get("rebuilt_by") or "")
        raw_derived = ent.get("derived_from")
        derived_refs: list[str] = []
        if isinstance(raw_derived, str) and raw_derived.strip() and raw_derived.strip() != "-":
            derived_refs = [tok.strip() for tok in re.split(r"[,;\s]+", raw_derived) if tok.strip()]
        elif isinstance(raw_derived, list):
            derived_refs = [str(x).strip() for x in raw_derived if str(x).strip()]

        attrs: list[dict[str, Any]] = [{"name": "id", "type": "key", "key": "pk"}]
        used_attr_names: set[str] = {"id"}

        def _add_attr(name: str, atype: str, *, key: str | None = None, ref: str = "") -> None:
            aname = _clean_short_label(name, 28, "field")
            if aname in used_attr_names:
                return
            used_attr_names.add(aname)
            attr_obj: dict[str, Any] = {"name": aname}
            if atype:
                attr_obj["type"] = _clean_short_label(atype, 30)
            if key == "fk" and ref:
                attr_obj["key"] = "fk"
                attr_obj["references"] = ref
            elif key in ("pk", "uk"):
                attr_obj["key"] = key
            attrs.append(attr_obj)

        if carrier:
            _add_attr("carrier", carrier)
        if owner_mod:
            _add_attr("owner_module", owner_mod)
        if st_kind:
            _add_attr("kind", st_kind)
        if rebuilt_by:
            _add_attr("rebuilt_by", rebuilt_by)

        for field in (ent.get("fields") or ent.get("attributes") or [])[:4]:
            if isinstance(field, dict) and field.get("name"):
                _add_attr(str(field["name"]), str(field.get("type") or "value"))
            elif isinstance(field, str) and field.strip():
                _add_attr(field.strip(), "field")

        for ref_raw in derived_refs:
            target_erd = raw_to_erd.get(ref_raw)
            if not target_erd or target_erd == erd_id:
                continue
            attr_name = "derived_from" if "derived_from" not in used_attr_names else f"ref_{target_erd[:16]}"
            _add_attr(attr_name, "ref", key="fk", ref=f"{target_erd}.id")
            rkey = (erd_id, target_erd, "derived_from")
            if rkey not in seen_rels:
                seen_rels.add(rkey)
                relationships_out.append({
                    "id": rel_reg.allocate(f"rel:{erd_id}:{target_erd}", f"rel-{erd_id}-{target_erd}", prefix="rel", max_len=48),
                    "from": erd_id,
                    "to": target_erd,
                    "label": "派生自",
                    "fromCardinality": "many",
                    "toCardinality": "one",
                    "identifying": False,
                    "variant": "dashed",
                })

        for rel_ref in (ent.get("references") or ent.get("relations") or []):
            if isinstance(rel_ref, dict):
                tgt_raw = str(rel_ref.get("to") or rel_ref.get("target") or "").strip()
                rlabel = _clean_short_label(rel_ref.get("label") or rel_ref.get("relation") or "关联", 18, "关联")
            elif isinstance(rel_ref, str):
                tgt_raw = rel_ref.strip()
                rlabel = "关联"
            else:
                continue
            target_erd = raw_to_erd.get(tgt_raw)
            if not target_erd or target_erd == erd_id:
                continue
            rkey = (erd_id, target_erd, rlabel)
            if rkey not in seen_rels:
                seen_rels.add(rkey)
                relationships_out.append({
                    "id": rel_reg.allocate(f"rel:{erd_id}:{target_erd}:{rlabel}", f"rel-{erd_id}-{target_erd}", prefix="rel", max_len=48),
                    "from": erd_id,
                    "to": target_erd,
                    "label": rlabel,
                    "fromCardinality": "many",
                    "toCardinality": "one",
                })

        detail_parts = [f"实体：{raw_id}"]
        if st_kind:
            detail_parts.append(f"类别：{st_kind}")
        if owner_mod:
            detail_parts.append(f"持有模块：{owner_mod}")
        if carrier:
            detail_parts.append(f"载体：{carrier}")
        if rebuilt_by:
            detail_parts.append(f"重建：{rebuilt_by}")
        ent_row, ent_col = pos_by_raw_id[raw_id]
        ent_node: dict[str, Any] = {
            "id": erd_id,
            "label": _clean_short_label(_object_display_name(ent, raw_id), 32, raw_id),
            "row": ent_row,
            "col": ent_col,
            "attributes": attrs,
            "detail": _clip(" | ".join(detail_parts), _DETAIL_LIMIT),
        }
        if use_domain_tags:
            ent_node["tag"] = ent_tags[raw_id]
        raw_st = diff_status.get(raw_id, "unchanged") if diff is not None else "unchanged"
        if diff is not None and raw_st != "unchanged":
            ch = _arch_change_status(raw_st)
            ent_node["change"] = ch
            changes.append({"target": erd_id, "change": ch})
        entities_out.append(ent_node)
        sid = source_book.get(raw_id) or (source_book.get(owner_mod) if owner_mod else None)
        if sid:
            node_sources[erd_id] = sid

    spec: dict[str, Any] = {
        "schema_version": 1,
        "diagram_type": "erd",
        "meta": {
            "title": "数据实体与状态主权关系",
            "locale": "zh-CN",
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "layout": {"mode": "grid", "gapX": 72, "gapY": 44},
        "entities": entities_out,
    }
    if relationships_out:
        spec["relationships"] = relationships_out
    return _build_diagram_block(
        diag_id=diag_id,
        diagram_type="erd",
        spec=spec,
        source_book=source_book,
        node_sources=node_sources,
        changes=changes if diff is not None else None,
    )


def _build_scenario_sequence_diagram(
    scen: dict[str, Any],
    *,
    comp_by_id: dict[str, dict[str, Any]],
    state_owners: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any] | None:
    sid = str(scen.get("id") or "").strip()
    if not sid:
        return None
    title = _object_display_name(scen, sid)
    fork = scen.get("fork") if isinstance(scen.get("fork"), dict) else {}

    def _extract_step_tuple(step: Any) -> tuple[str, str, str, str]:
        if isinstance(step, dict):
            src = _strip_bad_chars(step.get("from") or step.get("participant") or step.get("actor") or "")
            dst = _strip_bad_chars(step.get("to") or "")
            action = _strip_bad_chars(
                step.get("action")
                or step.get("text")
                or step.get("label")
                or step.get("description")
                or step.get("summary")
                or ""
            )
            payload = _strip_bad_chars(step.get("payload") or step.get("guard") or "")
            return src, dst, action or _format_step_item(step), payload
        txt = _strip_bad_chars(step)
        return "", "", txt, ""

    ordered_groups: list[tuple[str, str, list[Any]]] = []
    if scen.get("shared_prefix"):
        ordered_groups.append(("共同前缀", "default", list(scen.get("shared_prefix") or [])))
    if fork.get("branch_before"):
        ordered_groups.append(("旧路径", "dashed", list(fork.get("branch_before") or [])))
    if fork.get("branch_after"):
        ordered_groups.append(("新路径", "emphasis", list(fork.get("branch_after") or [])))
    if scen.get("shared_suffix"):
        ordered_groups.append(("共同后缀", "return", list(scen.get("shared_suffix") or [])))
    if not ordered_groups and scen.get("steps"):
        ordered_groups.append(("执行步骤", "default", list(scen.get("steps") or [])))
    if not ordered_groups:
        return None

    # 收集参与者
    raw_parts: list[str] = []
    seen_parts: set[str] = set()

    def _add_part(name: str) -> None:
        tok = _strip_bad_chars(name)
        if tok and tok not in seen_parts and len(raw_parts) < _MAX_SEQ_PARTICIPANTS:
            seen_parts.add(tok)
            raw_parts.append(tok)

    for p in (scen.get("participants") or []):
        _add_part(str(p))
    for c in (scen.get("components") or []):
        _add_part(str(c))
    for _glabel, _gvar, steps in ordered_groups:
        for st in steps:
            s_from, s_to, _act, _pay = _extract_step_tuple(st)
            if s_from:
                _add_part(s_from)
            if s_to:
                _add_part(s_to)

    if len(raw_parts) < 2:
        if "caller" not in seen_parts:
            raw_parts.insert(0, "caller")
            seen_parts.add("caller")
        else:
            raw_parts.append("service")
    if len(raw_parts) < 2:
        return None

    diag_id = target_reg.allocate(f"diag:seq:{sid}", f"diag-seq-{sid}", prefix="seq", max_len=_MAX_DIAGRAM_ID_LEN)
    p_reg = _IdRegistry(avoid_reserved=True)
    part_map: dict[str, str] = {}
    participants_out: list[dict[str, Any]] = []
    node_sources: dict[str, str] = {}

    for raw_p in raw_parts:
        pid = p_reg.allocate(f"p:{raw_p}", raw_p, prefix="p", max_len=36)
        part_map[raw_p] = pid
        comp = comp_by_id.get(raw_p)
        if isinstance(comp, dict):
            ptype = _infer_component_type(comp, state_owners)
            plabel = _clean_short_label(_object_display_name(comp, raw_p), 18, raw_p)
            psub = _clean_short_label(comp.get("domain") or "component", 18)
        elif raw_p == "caller":
            ptype, plabel, psub = "external", "调用方", "外部入口"
        else:
            ptype, plabel, psub = "backend", _clean_short_label(raw_p, 18, raw_p), "参与者"
        participants_out.append({"id": pid, "type": ptype, "label": plabel, "sublabel": psub})
        src_id = source_book.get(raw_p)
        if src_id:
            node_sources[pid] = src_id

    # 构建有序消息与分叉 segments
    msg_reg = _IdRegistry(avoid_reserved=False)
    messages_out: list[dict[str, Any]] = []
    segments_out: list[dict[str, Any]] = []
    cur_y = 160
    part_ids = [p["id"] for p in participants_out]
    step_idx = 0

    for g_idx, (g_label, g_variant, steps) in enumerate(ordered_groups):
        if len(messages_out) >= _MAX_SEQ_MESSAGES:
            break
        seg_first_y: int | None = None
        seg_last_y: int | None = None
        for st in steps:
            if len(messages_out) >= _MAX_SEQ_MESSAGES:
                break
            s_from, s_to, full_action, payload = _extract_step_tuple(st)
            if not full_action:
                continue
            from_pid = part_map.get(s_from) or part_ids[step_idx % len(part_ids)]
            to_pid = part_map.get(s_to) or part_ids[(part_ids.index(from_pid) + 1) % len(part_ids)]
            if from_pid == to_pid:
                to_pid = part_ids[(part_ids.index(from_pid) + 1) % len(part_ids)]
            short_label = _clean_short_label(full_action, _MAX_SEQ_LABEL_LEN, "步骤")
            msg: dict[str, Any] = {
                "id": msg_reg.allocate(f"m:{step_idx}", f"m-{step_idx + 1}", prefix="m", max_len=36),
                "from": from_pid,
                "to": to_pid,
                "y": cur_y,
                "label": short_label,
                "variant": g_variant,
                "detail": _clip(full_action + (f" | 守卫/载荷：{payload}" if payload else ""), _DETAIL_LIMIT),
            }
            if seg_first_y is None:
                seg_first_y = cur_y
            seg_last_y = cur_y
            messages_out.append(msg)
            cur_y += 42
            step_idx += 1
        if seg_first_y is not None and seg_last_y is not None and len(ordered_groups) > 1:
            segments_out.append({
                "from": max(146, seg_first_y - 14),
                "to": seg_last_y + 18,
                "label": _clean_short_label(g_label, 20, "阶段"),
            })
            if g_idx < len(ordered_groups) - 1:
                cur_y += 28

    if not messages_out:
        return None

    view_w = max(1120, len(participants_out) * 260 + 200)
    max_msg_y = max(int(m["y"]) for m in messages_out)
    max_seg_to = max((int(s["to"]) for s in segments_out), default=max_msg_y)
    view_h = max(480, max(max_msg_y, max_seg_to) + 120)
    spec: dict[str, Any] = {
        "schema_version": 1,
        "diagram_type": "sequence",
        "meta": {
            "title": _clean_short_label(f"{title} · 场景时序", 64, "场景时序"),
            "subtitle": _clean_short_label(sid, 48),
            "locale": "zh-CN",
            "output": f"{diag_id}.html",
            "column_fit": "spread",
            "viewBox": [view_w, view_h],
            "feedback_links": False,
        },
        "participants": participants_out,
        "messages": messages_out,
    }
    if segments_out:
        spec["segments"] = segments_out
    return _build_diagram_block(
        diag_id=diag_id,
        diagram_type="sequence",
        spec=spec,
        source_book=source_book,
        node_sources=node_sources,
    )


def _infer_lifecycle_state_type(state_name: str, idx: int, total: int) -> str:
    low = state_name.strip().lower()
    if any(k in low for k in ("fail", "error", "abort", "cancel", "reject", "expire", "rollback", "dead", "失败", "报错", "取消", "回滚")):
        return "failure"
    if any(k in low for k in ("wait", "block", "pause", "hold", "pending_human", "等待", "阻塞", "暂停")):
        return "waiting"
    if any(k in low for k in ("check", "decide", "decision", "gate", "verify", "validate", "review", "校验", "审核", "判定")):
        return "decision"
    if any(k in low for k in ("done", "complete", "finish", "commit", "success", "approved", "published", "closed", "完成", "成功", "提交")):
        return "success"
    if idx == 0 or any(k in low for k in ("idle", "init", "start", "draft", "queued", "empty", "new", "初始", "待启动", "草稿")):
        return "start"
    if idx == total - 1 and total >= 2 and not any(k in low for k in ("loop", "retry", "running")):
        return "active"
    return "active"


def _derive_lifecycle_main_path(
    state_ids: list[str],
    state_types: dict[str, str],
    transitions: list[dict[str, Any]],
) -> list[str]:
    adj: dict[str, list[str]] = {sid: [] for sid in state_ids}
    in_deg: dict[str, int] = {sid: 0 for sid in state_ids}
    for tr in transitions:
        u, v = tr["from"], tr["to"]
        if u == v or u not in adj or v not in adj:
            continue
        if v not in adj[u]:
            adj[u].append(v)
            in_deg[v] += 1

    starts = [s for s in state_ids if state_types.get(s) == "start"] + [s for s in state_ids if in_deg.get(s, 0) == 0] + list(state_ids)
    seen_starts: list[str] = []
    for s in starts:
        if s not in seen_starts and adj.get(s):
            seen_starts.append(s)
    if not seen_starts:
        return []

    best_path: list[str] = []
    best_score = -1
    visits = 0

    def _dfs(path: list[str], visited: set[str]) -> None:
        nonlocal best_path, best_score, visits
        visits += 1
        if visits > 2000:
            return
        cur = path[-1]
        if len(path) >= 2:
            end_bonus = 2 if state_types.get(cur) == "success" else (0 if state_types.get(cur) == "failure" else 1)
            fail_penalty = sum(1 for x in path[1:-1] if state_types.get(x) == "failure")
            score = len(path) * 10 + end_bonus * 3 - fail_penalty * 8
            if score > best_score:
                best_score = score
                best_path = list(path)
        for nxt in adj.get(cur, []):
            if nxt in visited:
                continue
            visited.add(nxt)
            path.append(nxt)
            _dfs(path, visited)
            path.pop()
            visited.remove(nxt)

    for s in seen_starts[:4]:
        _dfs([s], {s})
        if visits > 2000:
            break
    if len(best_path) >= 2:
        return best_path
    for tr in transitions:
        if tr["from"] != tr["to"] and tr["from"] in adj and tr["to"] in adj:
            return [tr["from"], tr["to"]]
    return []


def _build_mechanism_lifecycle_diagram(
    mech: dict[str, Any],
    *,
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any] | None:
    mid = str(mech.get("id") or "").strip()
    if not mid:
        return None
    title = _object_display_name(mech, mid)
    raw_transitions = [t for t in (mech.get("transitions") or []) if isinstance(t, dict)]
    raw_states: list[str] = []
    seen_states: set[str] = set()
    for s in mech.get("states") or []:
        tok = _strip_bad_chars(s)
        if tok and tok not in seen_states:
            seen_states.add(tok)
            raw_states.append(tok)
    for tr in raw_transitions:
        for k in ("from_state", "to_state", "from", "to"):
            tok = _strip_bad_chars(tr.get(k) or "")
            if tok and tok not in seen_states:
                seen_states.add(tok)
                raw_states.append(tok)
    if len(raw_states) < 2:
        return None

    diag_id = target_reg.allocate(f"diag:life:{mid}", f"diag-life-{mid}", prefix="life", max_len=_MAX_DIAGRAM_ID_LEN)
    s_reg = _IdRegistry(avoid_reserved=True)
    raw_to_sid: dict[str, str] = {}
    states_out: list[dict[str, Any]] = []
    state_types: dict[str, str] = {}
    for idx, sname in enumerate(raw_states):
        st_id = s_reg.allocate(f"st:{sname}", sname, prefix="st", max_len=36)
        raw_to_sid[sname] = st_id
        stype = _infer_lifecycle_state_type(sname, idx, len(raw_states))
        state_types[st_id] = stype
        states_out.append({
            "id": st_id,
            "type": stype,
            "label": _clean_short_label(sname, 24, sname),
            "step": f"{idx + 1:02d}",
        })

    t_reg = _IdRegistry(avoid_reserved=False)
    transitions_out: list[dict[str, Any]] = []
    for idx, tr in enumerate(raw_transitions):
        u_raw = _strip_bad_chars(tr.get("from_state") or tr.get("from") or "")
        v_raw = _strip_bad_chars(tr.get("to_state") or tr.get("to") or "")
        if u_raw not in raw_to_sid or v_raw not in raw_to_sid:
            continue
        u_id, v_id = raw_to_sid[u_raw], raw_to_sid[v_raw]
        tid = t_reg.allocate(f"tr:{tr.get('id') or idx}", str(tr.get("id") or f"tr-{idx + 1}"), prefix="tr", max_len=36)
        evt = _clean_short_label(tr.get("event") or tr.get("label") or "", 24, "转移")
        guard = _strip_bad_chars(tr.get("guard") or "")
        action = _strip_bad_chars(tr.get("action") or "")
        detail_parts = []
        if guard:
            detail_parts.append(f"守卫：{guard}")
        if action:
            detail_parts.append(f"动作：{action}")
        fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
        if fp:
            detail_parts.append(
                f"失败后三态：磁盘={fp.get('disk', '-')} / 内存={fp.get('memory', '-')} / 重试={fp.get('retry', '-')}"
            )
        tr_obj: dict[str, Any] = {"id": tid, "from": u_id, "to": v_id, "label": evt}
        if state_types.get(v_id) == "failure":
            tr_obj["variant"] = "security"
        elif state_types.get(u_id) == "failure":
            tr_obj["variant"] = "dashed"
        if detail_parts:
            tr_obj["detail"] = _clip("；".join(detail_parts), _DETAIL_LIMIT)
        transitions_out.append(tr_obj)

    if not transitions_out:
        for idx in range(len(states_out) - 1):
            transitions_out.append({
                "id": t_reg.allocate(f"tr:seq:{idx}", f"tr-{idx + 1}", prefix="tr", max_len=36),
                "from": states_out[idx]["id"],
                "to": states_out[idx + 1]["id"],
                "label": "流转",
            })

    state_ids = [s["id"] for s in states_out]
    main_path = _derive_lifecycle_main_path(state_ids, state_types, transitions_out)
    if len(main_path) < 2:
        return None

    has_failure_state = any(st == "failure" for st in state_types.values())
    failure_posts = mech.get("failure_post") or mech.get("exceptions") or []
    recovery_strategy = _strip_bad_chars(mech.get("recovery_strategy") or "")
    if (failure_posts or recovery_strategy) and not has_failure_state:
        rec_id = s_reg.allocate("st:failure_recovery", "failure-recovery", prefix="st", max_len=36)
        anchor = main_path[len(main_path) // 2] if len(main_path) >= 3 else main_path[0]
        states_out.append({
            "id": rec_id,
            "type": "failure",
            "label": "异常恢复",
            "sublabel": "失败后三态",
            "detail": _clip(recovery_strategy or "详见失败后三态契约卡片", _DETAIL_LIMIT),
        })
        transitions_out.append({
            "id": t_reg.allocate("tr:fail:enter", "tr-fail-enter", prefix="tr", max_len=36),
            "from": anchor,
            "to": rec_id,
            "label": "异常中断",
            "variant": "security",
        })
        transitions_out.append({
            "id": t_reg.allocate("tr:fail:retry", "tr-fail-retry", prefix="tr", max_len=36),
            "from": rec_id,
            "to": anchor,
            "label": "重试恢复",
            "variant": "dashed",
        })

    cards: list[dict[str, Any]] = []
    invariants = [_clean_short_label(x, 120) for x in (mech.get("invariants") or []) if _strip_bad_chars(x)]
    if invariants:
        cards.append({"dot": "emerald", "title": "状态不变量", "items": invariants[:4]})
    fp_lines: list[str] = []
    for fp in failure_posts[:4]:
        if isinstance(fp, dict):
            fp_lines.append(
                _clean_short_label(
                    f"{fp.get('transition') or '异常'}：DISK={fp.get('disk', '-')} / MEM={fp.get('memory', '-')} / RETRY={fp.get('retry', '-')}",
                    140,
                )
            )
    if not fp_lines and recovery_strategy:
        fp_lines.append(_clean_short_label(recovery_strategy, 140))
    if fp_lines:
        cards.append({"dot": "rose", "title": "异常恢复与失败后三态", "items": fp_lines})

    spec: dict[str, Any] = {
        "schema_version": 3,
        "diagram_type": "lifecycle",
        "meta": {
            "title": _clean_short_label(f"{title} · 生命周期", 64, "生命周期"),
            "subtitle": _clean_short_label(mid, 48),
            "locale": "zh-CN",
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "mainPath": main_path,
        "states": states_out,
        "transitions": transitions_out,
    }
    if cards:
        spec["cards"] = cards
    node_sources: dict[str, str] = {}
    mid_src = source_book.get(mid)
    if mid_src:
        node_sources[main_path[0]] = mid_src
    return _build_diagram_block(
        diag_id=diag_id,
        diagram_type="lifecycle",
        spec=spec,
        source_book=source_book,
        node_sources=node_sources,
    )


def _build_mechanism_workflow_diagram(
    mech: dict[str, Any],
    *,
    comp_by_id: dict[str, dict[str, Any]],
    state_owners: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any] | None:
    mid = str(mech.get("id") or "").strip()
    raw_steps = list(mech.get("steps") or [])
    if not mid or len(raw_steps) < 2:
        return None
    title = _object_display_name(mech, mid)
    diag_id = target_reg.allocate(f"diag:wf:{mid}", f"diag-wf-{mid}", prefix="wf", max_len=_MAX_DIAGRAM_ID_LEN)

    lane_reg = _IdRegistry(avoid_reserved=True)
    node_reg = _IdRegistry(avoid_reserved=True)
    edge_reg = _IdRegistry(avoid_reserved=False)

    raw_to_lane: dict[str, str] = {}
    lanes_out: list[dict[str, Any]] = []
    nodes_out: list[dict[str, Any]] = []
    edges_out: list[dict[str, Any]] = []
    main_path: list[str] = []
    node_sources: dict[str, str] = {}

    def _get_lane(actor: str) -> str:
        key = actor or "main"
        if key in raw_to_lane:
            return raw_to_lane[key]
        if len(lanes_out) >= _MAX_WORKFLOW_LANES:
            return lanes_out[0]["id"]
        lid = lane_reg.allocate(f"lane:{key}", key, prefix="lane", max_len=36)
        raw_to_lane[key] = lid
        lanes_out.append({
            "id": lid,
            "label": "主执行流" if key == "main" else _clean_short_label(key, 24, "执行层"),
        })
        return lid

    exc_lane_id: str | None = None

    def _ensure_exc_lane() -> str:
        nonlocal exc_lane_id
        if exc_lane_id is None:
            exc_lane_id = lane_reg.allocate("lane:exception", "exception-recovery", prefix="lane", max_len=36)
            lanes_out.append({"id": exc_lane_id, "label": "异常与恢复", "variant": "exception"})
        return exc_lane_id

    for idx, step in enumerate(raw_steps[:_MAX_WORKFLOW_STEPS]):
        if isinstance(step, dict):
            actor = _strip_bad_chars(step.get("actor_component") or step.get("actor") or step.get("component") or "")
            label_raw = _strip_bad_chars(step.get("action") or step.get("text") or step.get("label") or _format_step_item(step))
            fail_branch = _strip_bad_chars(step.get("failure_branch") or "")
            is_decision = bool(fail_branch) or any(k in label_raw.lower() for k in ("check", "verify", "gate", "判定", "校验", "检查"))
        else:
            actor = ""
            label_raw = _strip_bad_chars(step)
            fail_branch = ""
            is_decision = any(k in label_raw.lower() for k in ("check", "verify", "gate", "判定", "校验", "检查"))
        if not label_raw:
            continue
        lane_id = _get_lane(actor)
        nid = node_reg.allocate(f"wf:step:{idx}", f"step-{idx + 1}", prefix="step", max_len=36)
        comp = comp_by_id.get(actor) if actor else None
        ntype = "security" if is_decision else (_infer_component_type(comp, state_owners) if isinstance(comp, dict) else "backend")
        nodes_out.append({
            "id": nid,
            "lane": lane_id,
            "type": ntype,
            "label": _clean_short_label(label_raw, 28, f"步骤 {idx + 1}"),
            "sublabel": f"S{idx + 1}",
            "detail": _clip(label_raw, _DETAIL_LIMIT),
        })
        if main_path:
            edges_out.append({
                "id": edge_reg.allocate(f"e:{main_path[-1]}:{nid}", f"e-{idx}", prefix="e", max_len=36),
                "from": main_path[-1],
                "to": nid,
                "variant": "emphasis",
                "role": "main",
            })
        main_path.append(nid)
        actor_src = source_book.get(actor) if actor else None
        if actor_src:
            node_sources[nid] = actor_src
        elif idx == 0 and source_book.get(mid):
            node_sources[nid] = source_book.get(mid) or ""

        if fail_branch:
            elane = _ensure_exc_lane()
            fnid = node_reg.allocate(f"wf:fail:{idx}", f"fail-{idx + 1}", prefix="fail", max_len=36)
            nodes_out.append({
                "id": fnid,
                "lane": elane,
                "type": "security",
                "label": _clean_short_label(fail_branch, 28, "异常恢复"),
                "sublabel": "异常分支",
                "detail": _clip(fail_branch, _DETAIL_LIMIT),
            })
            edges_out.append({
                "id": edge_reg.allocate(f"e:fail:{idx}", f"ef-{idx}", prefix="ef", max_len=36),
                "from": nid,
                "to": fnid,
                "label": "异常",
                "variant": "security",
                "role": "error",
                "condition": "异常",
            })

    recovery_strategy = _strip_bad_chars(mech.get("recovery_strategy") or "")
    if recovery_strategy and exc_lane_id is None and main_path:
        elane = _ensure_exc_lane()
        rnid = node_reg.allocate("wf:recovery", "recovery", prefix="rec", max_len=36)
        nodes_out.append({
            "id": rnid,
            "lane": elane,
            "type": "security",
            "label": _clean_short_label(recovery_strategy, 28, "恢复策略"),
            "sublabel": "失败回退",
            "detail": _clip(recovery_strategy, _DETAIL_LIMIT),
        })
        edges_out.append({
            "id": edge_reg.allocate("e:recovery", "e-recovery", prefix="er", max_len=36),
            "from": main_path[-1],
            "to": rnid,
            "label": "回退",
            "variant": "dashed",
            "role": "error",
            "condition": "失败",
        })

    if len(main_path) < 2 or not lanes_out:
        return None

    spec: dict[str, Any] = {
        "schema_version": 2,
        "diagram_type": "workflow",
        "meta": {
            "title": _clean_short_label(f"{title} · 算法流程", 64, "算法流程"),
            "subtitle": _clean_short_label(mid, 48),
            "locale": "zh-CN",
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "layout": {"mode": "auto"},
        "lanes": lanes_out,
        "mainPath": main_path,
        "nodes": nodes_out,
        "edges": edges_out,
    }
    return _build_diagram_block(
        diag_id=diag_id,
        diagram_type="workflow",
        spec=spec,
        source_book=source_book,
        node_sources=node_sources,
    )


def _build_data_model_panel(
    model: dict[str, Any],
    *,
    diff: dict[str, Any] | None,
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any] | None:
    erd_block = _build_data_model_erd_diagram(
        model,
        diff=diff,
        target_reg=target_reg,
        source_book=source_book,
    )
    if erd_block is None:
        return None
    panel_id = target_reg.reserve(_DATA_MODEL_PANEL_ID)
    entities = _collect_data_entities(model, diff=diff)
    blocks: list[dict[str, Any]] = [
        {
            "id": target_reg.allocate("blk:data:intro", "blk-data-intro", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "prose",
            "text": f"共识别 {len(entities)} 个持久化数据实体与状态主权载体，虚线关系标示派生投影依赖。",
        },
        erd_block,
    ]
    return {
        "id": panel_id,
        "title": "核心数据实体与状态主权如何关联？",
        "span": 12,
        "blocks": blocks,
    }


def _build_overview_panel(
    model: dict[str, Any],
    *,
    mode: str,
    rev: str,
    ev_summary: dict[str, Any],
    unknown_scopes: list[dict[str, str]],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
    focus_id: str | None,
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    project_name: str = "项目",
    diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    panel_id = target_reg.reserve("panel-overview")
    blocks: list[dict[str, Any]] = []
    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    overview = model.get("overview") if isinstance(model.get("overview"), dict) else {}
    baseline_state = str(manifest.get("baseline_state") or "unknown")
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    mechs = _iter_mechanisms(model)
    scens = _iter_scenarios(model)
    ev_counts = ev_summary["counts"]
    tiers = ev_summary.get("tiers") or {}
    qm = ev_summary.get("quality_metrics") or {}

    if focus_id:
        idx = index_model(model)
        fobj = idx["by_id"].get(focus_id)
        if isinstance(fobj, dict):
            fst, _, _ = _classify_object_evidence(fobj, ev_map, drift_stale)
            fkind = _strip_bad_chars(fobj.get("kind") or "对象")
            fname = _object_display_name(fobj, focus_id)
            blocks.append({
                "id": target_reg.allocate("blk:focus", "blk-focus-callout", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
                "type": "callout",
                "level": "note",
                "title": _clip(f"当前聚焦：{focus_id}", _SHORT_LIMIT),
                "text": (
                    f"对象类型：{_escape_inline(fkind)}；名称：{_escape_inline(fname)}；"
                    f"证据状态：{EVIDENCE_LABELS[fst]} [{fst}]。"
                ),
            })

    if baseline_state == "empty":
        blocks.append({
            "id": target_reg.allocate("blk:empty", "blk-empty-baseline", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "callout",
            "level": "open-question",
            "title": "空基线提示",
            "text": "当前模型处于空基线状态。尚无已建模对象，不代表目标仓库没有既有代码或隐式规则。",
        })

    mode_label = {
        "project": "项目独立导览",
        "co_creation": "方案共创视图",
        "change_review": "变更审阅视图",
    }[mode]

    entries = [
        {"key": "视图模式", "value": mode_label},
        {"key": "基线状态", "value": _escape_inline(baseline_state)},
        {"key": "模型修订", "value": _escape_inline(rev[:16] if rev else "未知")},
        {"key": "已建模域", "value": str(len(domains))},
        {"key": "未知范围", "value": f"{len(unknown_scopes)} 项"},
        {
            "key": "对象计数",
            "value": (
                f"组件 {len(arch.get('components') or [])}、概念 {len(model.get('concepts') or [])}、"
                f"机制 {len(mechs)}、场景 {len(scens)}、决策 {len(model.get('decisions') or [])}、"
                f"契约 {len(model.get('constraints') or [])}"
            ),
        },
        {
            "key": "证据分布",
            "value": (
                f"实测 {ev_counts['verified']}、推演 {ev_counts['inferred']}、"
                f"缺证据 {ev_counts['missing']}、证据过期 {ev_counts['stale']}"
            ),
        },
    ]
    blocks.append({
        "id": target_reg.allocate("blk:overview:facts", "blk-overview-facts", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
        "type": "facts",
        "entries": entries,
    })

    # 五档证据真实度与模型质量原生 metric 块
    metric_specs = [
        (
            "behavior_tested",
            EVIDENCE_TIER_LABELS["behavior_tested"],
            int(tiers.get("behavior_tested", 0)),
            "条",
            None,
            "具备零退出码运行回执的实测验证证据",
        ),
        (
            "source_verified",
            EVIDENCE_TIER_LABELS["source_verified"],
            int(tiers.get("source_verified", 0)),
            "条",
            None,
            f"符号已核对 {int(tiers.get('symbol_verified', 0))} · 仅文件存在 {int(tiers.get('file_exists_only', 0))}",
        ),
        (
            "inferred_or_declared",
            EVIDENCE_TIER_LABELS["inferred_or_declared"],
            int(tiers.get("inferred_or_declared", 0)),
            "条",
            None,
            f"含仅命令声明未测 {int(tiers.get('command_declared', 0))} 条",
        ),
        (
            "missing",
            EVIDENCE_TIER_LABELS["missing"],
            int(tiers.get("missing", 0)),
            "条",
            None,
            "引用目标缺失或未登记证据",
        ),
        (
            "stale_or_refuted",
            EVIDENCE_TIER_LABELS["stale_or_refuted"],
            int(tiers.get("stale_or_refuted", 0)),
            "条",
            None,
            "内容哈希漂移、失败回执或反证推翻",
        ),
        (
            "code_anchoring_rate",
            "代码锚定率",
            round(float(qm.get("code_anchoring_rate") or 0.0) * 100, 1),
            "%",
            100,
            "具备有效核对或实测证据的组件占比",
        ),
        (
            "dynamic_mechanism_coverage",
            "动态机制覆盖率",
            round(float(qm.get("dynamic_mechanism_coverage") or 0.0) * 100, 1),
            "%",
            100,
            "含步骤与失败恢复说明机制的域占比",
        ),
    ]
    for mkey, mlabel, mval, munit, mlimit, mnote in metric_specs:
        mblk: dict[str, Any] = {
            "id": target_reg.allocate(f"blk:ov:metric:{mkey}", f"blk-ov-metric-{mkey}", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "metric",
            "label": mlabel,
            "value": mval,
            "unit": munit,
            "note": mnote,
        }
        if mlimit is not None:
            mblk["limit"] = mlimit
        blocks.append(mblk)

    tree_block = _build_domain_tree_diagram(
        model,
        project_name=project_name,
        diff=diff,
        target_reg=target_reg,
        source_book=source_book,
    )
    if tree_block is not None:
        blocks.append(tree_block)

    summary = _strip_bad_chars(overview.get("summary") or "")
    problem = _strip_bad_chars(overview.get("problem") or "")
    purpose = _strip_bad_chars(overview.get("purpose") or "")
    scope_boundary = _strip_bad_chars(overview.get("scope_boundary") or "")
    goals = [_strip_bad_chars(g) for g in (overview.get("goals") or []) if _strip_bad_chars(g)]

    prose_parts: list[str] = []
    if purpose:
        prose_parts.append(f"核心目的：{_escape_inline(purpose)}")
    if problem:
        prose_parts.append(f"要解决的问题：{_escape_inline(problem)}")
    if summary:
        prose_parts.append(f"模型概述：{_escape_inline(summary)}")
    if scope_boundary:
        prose_parts.append(f"范围边界：{_escape_inline(scope_boundary)}")
    if not prose_parts:
        prose_parts.append("当前模型未填写概览正文。后续可补充项目目标、问题背景与范围边界。")
    blocks.append({
        "id": target_reg.allocate("blk:overview:prose", "blk-overview-prose", prefix="blk"),
        "type": "prose",
        "text": "\n\n".join(prose_parts),
    })

    if goals:
        blocks.append({
            "id": target_reg.allocate("blk:overview:goals", "blk-overview-goals", prefix="blk"),
            "type": "list",
            "items": [_escape_inline(g) for g in goals[:20]],
        })

    if domains:
        domain_items: list[str] = []
        for dk in sorted(domains.keys())[:_ARCHIFY_MAX_ITEMS]:
            dobj = domains[dk]
            if not isinstance(dobj, dict):
                continue
            dtitle = _strip_bad_chars(dobj.get("title") or dobj.get("milestone") or dk)
            resp = _strip_bad_chars(dobj.get("responsibility") or "")
            link = source_book.ref_link(dk, dk)
            line = f"{link}（{_escape_inline(dtitle)}）：{_escape_inline(resp or '未填写职责')}"
            domain_items.append(_clip(line, _TEXT_LIMIT))
        if domain_items:
            blocks.append({
                "id": target_reg.allocate("blk:overview:domains", "blk-overview-domains", prefix="blk"),
                "type": "list",
                "items": domain_items,
            })

    if unknown_scopes:
        us_text = "；".join(
            f"{_escape_inline(u['scope'])}（{_escape_inline(u['reason'])}）"
            for u in unknown_scopes[:20]
        )
        blocks.append({
            "id": target_reg.allocate("blk:overview:unknown", "blk-overview-unknown", prefix="blk"),
            "type": "callout",
            "level": "warning",
            "title": "未建模与未知范围",
            "text": f"以下范围尚未覆盖，视图不会虚构其内部行为：{us_text}。",
        })

    return {
        "id": panel_id,
        "title": "项目解决什么问题，边界在哪？",
        "span": 12,
        "blocks": blocks,
    }


def _build_concepts_panel(
    model: dict[str, Any],
    *,
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any]:
    panel_id = target_reg.reserve("panel-concepts")
    concepts = [c for c in (model.get("concepts") or []) if isinstance(c, dict) and c.get("id")]
    concepts = sorted(concepts, key=lambda c: str(c["id"]))
    blocks: list[dict[str, Any]] = []
    if not concepts:
        blocks.append({
            "id": target_reg.allocate("blk:concepts:empty", "blk-concepts-empty", prefix="blk"),
            "type": "prose",
            "text": "当前模型暂无领域概念条目。证据状态：缺证据 [missing]。",
        })
        return {"id": panel_id, "title": "有哪些核心概念与约束原则？", "span": 12, "blocks": blocks}

    rows: list[dict[str, Any]] = []
    for concept in concepts[:_ARCHIFY_MAX_ITEMS]:
        cid = str(concept["id"])
        st, _, _ = _classify_object_evidence(concept, ev_map, drift_stale)
        title = _object_display_name(concept, cid)
        summary = _strip_bad_chars(concept.get("summary") or concept.get("purpose") or "未填写摘要")
        principle = _strip_bad_chars(concept.get("principle") or "")
        tradeoffs = _strip_bad_chars(concept.get("tradeoffs") or "")
        example = _strip_bad_chars(concept.get("example") or "")
        counter = _strip_bad_chars(concept.get("counterexample") or "")
        detail_parts = []
        if principle:
            detail_parts.append(f"原则：{_escape_inline(principle)}")
        if tradeoffs:
            detail_parts.append(f"权衡：{_escape_inline(tradeoffs)}")
        if example:
            detail_parts.append(f"实例：{_escape_inline(example)}")
        if counter:
            detail_parts.append(f"反例：{_escape_inline(counter)}")
        related = [str(r) for r in (concept.get("related") or []) if r]
        ref_cell = source_book.ref_link(cid, cid)
        if related:
            ref_cell += " | 关联：" + _format_ref_links(source_book, related[:3], fallback="、".join(related[:3]))
        row_id = target_reg.allocate(f"row:concept:{cid}", f"row-concept-{cid}", prefix="row")
        rows.append({
            "id": row_id,
            "label": _clip(_escape_inline(title), _SHORT_LIMIT),
            "cells": [
                _safe_table_cell(_escape_inline(summary)),
                _safe_table_cell("；".join(detail_parts) or "未补充原理或实例"),
                _safe_table_cell(
                    f"{EVIDENCE_LABELS[st]} [{st}] · {ref_cell}",
                    assessment=_evidence_assessment(st),
                    verdict=EVIDENCE_LABELS[st],
                ),
            ],
        })

    blocks.append({
        "id": target_reg.allocate("blk:concepts:table", "blk-concepts-table", prefix="blk"),
        "type": "comparison",
        "labelColumn": "概念",
        "columns": ["一句话释义", "原理、权衡与实例/反例", "证据与来源"],
        "rows": rows,
    })
    return {"id": panel_id, "title": "有哪些核心概念与约束原则？", "span": 12, "blocks": blocks}


def _build_architecture_panel(
    model: dict[str, Any],
    *,
    arch_spec: dict[str, Any],
    diff: dict[str, Any] | None,
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
    comp_id_map: dict[str, str],
) -> tuple[dict[str, Any], str]:
    panel_id = target_reg.reserve(_ARCH_PANEL_ID)
    diag_id = target_reg.reserve(_ARCH_DIAGRAM_ID)
    blocks: list[dict[str, Any]] = []

    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    comps = [c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")]
    comps = sorted(comps, key=lambda c: str(c["id"]))

    spec_node_ids = {str(n["id"]) for n in (arch_spec.get("components") or []) if isinstance(n, dict) and n.get("id")}
    node_sources: dict[str, str] = {}
    node_blocks: dict[str, str] = {}
    node_fact_blocks: list[dict[str, Any]] = []

    for idx, comp in enumerate(comps):
        cid = str(comp["id"])
        arch_id = comp_id_map.get(cid)
        if not arch_id or arch_id not in spec_node_ids:
            continue
        sid = source_book.get(cid)
        if sid:
            node_sources[arch_id] = sid
        if idx < _MAX_NODE_BLOCKS:
            st, missing_evs, _ = _classify_object_evidence(comp, ev_map, drift_stale)
            blk_id = target_reg.allocate(f"blk:node:{cid}", f"blk-node-{cid}", prefix="blk")
            role = _strip_bad_chars(comp.get("role") or "") or "未填写职责"
            dom = _strip_bad_chars(comp.get("domain") or "") or "未分域"
            sf = ", ".join(_strip_bad_chars(s) for s in (comp.get("source_files") or [])[:4]) or _strip_bad_chars(comp.get("path_prefix") or "无")
            ports = ", ".join(
                _strip_bad_chars(p.get("signature") or p.get("name") or "")
                for p in (comp.get("ports") or [])[:4]
                if isinstance(p, dict)
            ) or "无"
            node_fact_blocks.append({
                "id": blk_id,
                "type": "facts",
                "entries": [
                    {"key": f"组件 {cid}", "value": _escape_inline(role)},
                    {"key": "所属域与证据", "value": f"{_escape_inline(dom)} · {EVIDENCE_LABELS[st]} [{st}]（缺证 {len(missing_evs)} 项）"},
                    {"key": "端口", "value": _escape_inline(ports)},
                    {"key": "源码路径", "value": _escape_inline(sf)},
                ],
            })
            node_blocks[arch_id] = blk_id

    arch_changes: list[dict[str, str]] = []
    if diff is not None:
        for node in arch_spec.get("components") or []:
            ch = node.get("change")
            nid = str(node.get("id") or "")
            if nid and ch in ("added", "removed", "modified"):
                arch_changes.append({"target": nid, "change": ch})
    diag_block = _build_diagram_block(
        diag_id=diag_id,
        diagram_type="architecture",
        spec=arch_spec,
        source_book=source_book,
        node_sources=node_sources,
        node_blocks=node_blocks,
        changes=arch_changes if diff is not None else None,
    )

    blocks.append({
        "id": target_reg.allocate("blk:arch:intro", "blk-arch-intro", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
        "type": "prose",
        "text": (
            f"架构图包含 {len(arch_spec.get('components') or [])} 个节点、"
            f"{len(arch_spec.get('connections') or [])} 条依赖边、"
            f"{len(arch_spec.get('boundaries') or [])} 个域边界。"
            "节点编号与独立架构视图一致，可点击核对职责与来源。"
        ),
    })
    blocks.append(diag_block)

    # 左右联动导览 steps（指向核心组件节点，变更组件优先）
    if comps:
        diff_st_map, _ = _collect_diff_status_map(diff)
        guide_comps = sorted(
            comps,
            key=lambda c: (0 if diff_st_map.get(str(c["id"]), "unchanged") != "unchanged" else 1, str(c["id"])),
        )[:12]
        guide_items: list[dict[str, Any]] = []
        for comp in guide_comps:
            cid = str(comp["id"])
            arch_id = comp_id_map.get(cid)
            if not arch_id or arch_id not in spec_node_ids:
                continue
            st, missing_evs, _ = _classify_object_evidence(comp, ev_map, drift_stale)
            role = _strip_bad_chars(comp.get("role") or "未填写职责")
            dom = _strip_bad_chars(comp.get("domain") or "未分域")
            ch_lbl = diff_st_map.get(cid, "unchanged")
            badge = f" · {_DIFF_STATUS_LABELS.get(ch_lbl, ch_lbl)}" if (diff is not None and ch_lbl != "unchanged") else ""
            guide_items.append({
                "id": target_reg.allocate(f"step:arch:{cid}", f"step-arch-{cid}", prefix="step", max_len=_MAX_DIAGRAM_ID_LEN),
                "text": _escape_inline(f"{cid}（{dom}{badge}）"),
                "detail": _escape_inline(f"{role} · 证据：{EVIDENCE_LABELS[st]} [{st}]（缺证 {len(missing_evs)}）"),
                "target": {"diagram": diag_id, "node": arch_id},
            })
        if guide_items:
            blocks.append({
                "id": target_reg.allocate("blk:arch:guide", "blk-arch-guide", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
                "type": "steps",
                "items": guide_items,
            })

    if comps:
        rows: list[dict[str, Any]] = []
        for comp in comps[:_ARCHIFY_MAX_ITEMS]:
            cid = str(comp["id"])
            st, missing_evs, _ = _classify_object_evidence(comp, ev_map, drift_stale)
            dom = _strip_bad_chars(comp.get("domain") or "未分域")
            role = _strip_bad_chars(comp.get("role") or "未填写职责")
            port_text = "；".join(
                _strip_bad_chars(p.get("signature") or p.get("name") or "")
                for p in (comp.get("ports") or [])[:2]
                if isinstance(p, dict)
            ) or "无"
            sf = _strip_bad_chars(comp.get("path_prefix") or (comp.get("source_files") or [""])[0])
            ev_cell = f"{EVIDENCE_LABELS[st]} [{st}]"
            if missing_evs:
                ev_cell += f"（缺 {len(missing_evs)}）"
            ref = source_book.ref_link(cid, cid)
            row_id = target_reg.allocate(f"row:comp:{cid}", f"row-comp-{cid}", prefix="row")
            arch_id = comp_id_map.get(cid)
            node_link = f"[{_escape_inline(cid)}](node:{diag_id}.{arch_id})" if arch_id and arch_id in spec_node_ids else _escape_inline(cid)
            rows.append({
                "id": row_id,
                "label": _clip(_escape_inline(cid), _SHORT_LIMIT),
                "cells": [
                    _safe_table_cell(f"{node_link} · {_escape_inline(dom)}"),
                    _safe_table_cell(_escape_inline(role)),
                    _safe_table_cell(_escape_inline(port_text)),
                    _safe_table_cell(
                        f"{ev_cell} · {ref}" + (f" · {_escape_inline(sf)}" if sf else ""),
                        assessment=_evidence_assessment(st),
                        verdict=EVIDENCE_LABELS[st],
                    ),
                ],
            })
        blocks.append({
            "id": target_reg.allocate("blk:arch:table", "blk-arch-table", prefix="blk"),
            "type": "comparison",
            "labelColumn": "组件",
            "columns": ["节点与域", "职责", "对外端口", "证据与来源"],
            "rows": rows,
        })

    # 状态主权与数据对象摘要
    owners = [s for s in (arch.get("state_ownership") or []) if isinstance(s, dict) and s.get("id")]
    if owners:
        owner_items = []
        for st_item in sorted(owners, key=lambda x: str(x["id"]))[:50]:
            sid = str(st_item["id"])
            owner_mod = _strip_bad_chars(st_item.get("owner_module") or "未指定")
            carrier = _strip_bad_chars(st_item.get("carrier") or "未指定")
            kind = _strip_bad_chars(st_item.get("kind") or "authority")
            derived = _strip_bad_chars(st_item.get("derived_from") or "-")
            rebuilt = _strip_bad_chars(st_item.get("rebuilt_by") or "-")
            owner_items.append(
                f"{_escape_inline(sid)}（{_escape_inline(kind)}）：持有者 {_escape_inline(owner_mod)}，"
                f"载体 {_escape_inline(carrier)}，派生自 {_escape_inline(derived)}，重建于 {_escape_inline(rebuilt)}"
            )
        blocks.append({
            "id": target_reg.allocate("blk:arch:ownership", "blk-arch-ownership", prefix="blk"),
            "type": "list",
            "items": owner_items,
        })

    caps = [c for c in (model.get("capabilities") or []) if isinstance(c, dict) and c.get("id")]
    if caps:
        cap_items = []
        for cap in sorted(caps, key=lambda x: str(x["id"]))[:50]:
            cid = str(cap["id"])
            title = _object_display_name(cap, cid)
            summary = _strip_bad_chars(cap.get("summary") or "")
            cap_items.append(
                f"{source_book.ref_link(cid, title)}：{_escape_inline(summary or '未补充描述')}"
            )
        blocks.append({
            "id": target_reg.allocate("blk:arch:caps", "blk-arch-caps", prefix="blk"),
            "type": "list",
            "items": cap_items,
        })

    # 挂载 nodeBlocks 所需的 facts 块（保证 blocks <= 500）
    remaining = _ARCHIFY_MAX_ITEMS - len(blocks)
    if remaining > 0:
        attached = node_fact_blocks[:remaining]
        attached_ids = {b["id"] for b in attached}
        if "nodeBlocks" in diag_block:
            diag_block["nodeBlocks"] = {k: v for k, v in diag_block["nodeBlocks"].items() if v in attached_ids}
            if not diag_block["nodeBlocks"]:
                del diag_block["nodeBlocks"]
        blocks.extend(attached)
    elif "nodeBlocks" in diag_block:
        del diag_block["nodeBlocks"]

    return {"id": panel_id, "title": "系统如何分层，状态由谁持有？", "span": 12, "blocks": blocks}, diag_id


def _build_scenarios_panel(
    model: dict[str, Any],
    *,
    diag_id: str,
    spec_node_ids: set[str],
    comp_id_map: dict[str, str],
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
    diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    panel_id = target_reg.reserve("panel-scenarios")
    scenarios = _iter_scenarios(model)
    blocks: list[dict[str, Any]] = []

    if not scenarios:
        blocks.append({
            "id": target_reg.allocate("blk:scen:empty", "blk-scen-empty", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "prose",
            "text": "当前模型尚无代表场景与分支路径。证据状态：缺证据 [missing]。",
        })
        return {"id": panel_id, "title": "代表场景如何流转，新旧分支差在哪？", "span": 12, "blocks": blocks}

    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    comp_by_id = {
        str(c["id"]): c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")
    }
    state_owners = {
        str(st.get("owner_module"))
        for st in (arch.get("state_ownership") or [])
        if isinstance(st, dict) and st.get("owner_module")
    }
    diff_st_map, _ = _collect_diff_status_map(diff)
    ordered_scens = sorted(
        scenarios,
        key=lambda sc: (
            0 if diff_st_map.get(str(sc.get("id") or ""), "unchanged") != "unchanged" else 1,
            0 if isinstance(sc.get("fork"), dict) and sc.get("fork") else 1,
            str(sc.get("id") or ""),
        ),
    )
    seq_count = 0

    for scen in ordered_scens[:20]:
        sid = str(scen["id"])
        title = _object_display_name(scen, sid)
        st, missing_evs, stale_evs = _classify_object_evidence(scen, ev_map, drift_stale)
        ev_note = f"{EVIDENCE_LABELS[st]} [{st}]"
        if missing_evs:
            ev_note += f" · 关联缺失证据 {len(missing_evs)} 项"
        if stale_evs:
            ev_note += f" · 过期证据 {len(stale_evs)} 项"

        participants = [str(p) for p in (scen.get("participants") or []) if p]
        inputs = [_compact_json(x, 240) for x in (scen.get("inputs") or [])]
        outputs = [_compact_json(x, 240) for x in (scen.get("outputs") or [])]
        shared_prefix = [_format_step_item(x) for x in (scen.get("shared_prefix") or [])]
        shared_suffix = [_format_step_item(x) for x in (scen.get("shared_suffix") or [])]
        fork = scen.get("fork") if isinstance(scen.get("fork"), dict) else {}

        blocks.append({
            "id": target_reg.allocate(f"blk:scen:head:{sid}", f"blk-scen-head-{sid}", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "prose",
            "text": (
                f"**{_escape_inline(title)}**（{source_book.ref_link(sid, sid)}）\n\n"
                f"证据状态：{ev_note}。参与者：{_escape_inline('、'.join(participants) or '未指定')}。"
            ),
        })

        if seq_count < _MAX_MULTI_DIAGRAMS:
            seq_block = _build_scenario_sequence_diagram(
                scen,
                comp_by_id=comp_by_id,
                state_owners=state_owners,
                target_reg=target_reg,
                source_book=source_book,
            )
            if seq_block is not None:
                blocks.append(seq_block)
                seq_count += 1

        io_entries = [
            {"key": "具体输入", "value": _escape_inline("；".join(inputs) or "未提供输入样例")},
            {"key": "具体输出", "value": _escape_inline("；".join(outputs) or "未提供输出样例")},
        ]
        if shared_prefix:
            io_entries.append({"key": "共同前缀", "value": _escape_inline(" -> ".join(shared_prefix))})
        if shared_suffix:
            io_entries.append({"key": "共同后缀", "value": _escape_inline(" -> ".join(shared_suffix))})
        if scen.get("mechanisms"):
            io_entries.append({"key": "关联机制", "value": _format_ref_links(source_book, [str(x) for x in scen["mechanisms"]])})
        if scen.get("contracts"):
            io_entries.append({"key": "关联契约", "value": _format_ref_links(source_book, [str(x) for x in scen["contracts"]])})
        if scen.get("decisions"):
            io_entries.append({"key": "关联决策", "value": _format_ref_links(source_book, [str(x) for x in scen["decisions"]])})

        blocks.append({
            "id": target_reg.allocate(f"blk:scen:io:{sid}", f"blk-scen-io-{sid}", prefix="blk"),
            "type": "facts",
            "entries": io_entries,
        })

        if fork:
            div_pt = _strip_bad_chars(fork.get("divergence_point") or "未标明分叉点")
            eq_kind = _strip_bad_chars(fork.get("equivalence") or "unknown")
            guard_before = _strip_bad_chars(fork.get("guard_before") or "未记录")
            guard_after = _strip_bad_chars(fork.get("guard_after") or "未记录")
            br_before = [_format_step_item(x) for x in (fork.get("branch_before") or [])]
            br_after = [_format_step_item(x) for x in (fork.get("branch_after") or [])]
            blocks.append({
                "id": target_reg.allocate(f"blk:scen:fork:{sid}", f"blk-scen-fork-{sid}", prefix="blk"),
                "type": "comparison",
                "labelColumn": "分支对比维度",
                "columns": ["旧路径（变更前分支）", "新路径（变更后分支）"],
                "rows": [
                    {
                        "id": target_reg.allocate(f"row:scen:div:{sid}", f"row-scen-div-{sid}", prefix="row"),
                        "label": "分叉点与等价性",
                        "cells": [
                            _safe_table_cell(_escape_inline(div_pt)),
                            _safe_table_cell(_escape_inline(f"等价性：{eq_kind}")),
                        ],
                    },
                    {
                        "id": target_reg.allocate(f"row:scen:guard:{sid}", f"row-scen-guard-{sid}", prefix="row"),
                        "label": "分支判定条件",
                        "cells": [
                            _safe_table_cell(_escape_inline(guard_before), assessment="caution", verdict="旧分支"),
                            _safe_table_cell(_escape_inline(guard_after), assessment="good", verdict="新分支"),
                        ],
                    },
                    {
                        "id": target_reg.allocate(f"row:scen:steps:{sid}", f"row-scen-steps-{sid}", prefix="row"),
                        "label": "分支执行步骤",
                        "cells": [
                            _safe_table_cell(_escape_inline("；".join(br_before) or "无记录")),
                            _safe_table_cell(_escape_inline("；".join(br_after) or "无记录")),
                        ],
                    },
                ],
            })

        exc_paths = scen.get("exception_paths") or []
        if exc_paths:
            exc_items = []
            for ep in exc_paths[:20]:
                if isinstance(ep, dict):
                    ep_div = _strip_bad_chars(ep.get("divergence_point") or "")
                    ep_guard = _strip_bad_chars(ep.get("guard") or "")
                    ep_steps = "；".join(_format_step_item(x) for x in (ep.get("steps") or []))
                    exc_items.append(
                        f"异常分支（{_escape_inline(ep_div or '未标分叉点')} / 条件：{_escape_inline(ep_guard or '未标条件')}）：{_escape_inline(ep_steps or '未列步骤')}"
                    )
                else:
                    exc_items.append(_escape_inline(str(ep)))
            blocks.append({
                "id": target_reg.allocate(f"blk:scen:exc:{sid}", f"blk-scen-exc-{sid}", prefix="blk"),
                "type": "callout",
                "level": "warning",
                "title": "异常路径与旧分支风险",
                "text": "；".join(exc_items),
            })

        # 往返步骤：实例场景 -> 机制 -> 组件源码 -> 契约/证据 -> 返回场景
        step_items: list[dict[str, Any]] = []
        step_items.append({
            "id": target_reg.allocate(f"step:{sid}:1", f"step-{sid}-1", prefix="step", max_len=_MAX_DIAGRAM_ID_LEN),
            "text": f"从场景 {source_book.ref_link(sid, title)} 出发",
            "detail": f"输入：{_escape_inline('；'.join(inputs) or '未提供')}；状态：{ev_note}",
        })
        if fork:
            g_before = _strip_bad_chars(fork.get("guard_before") or "未记录")
            g_after = _strip_bad_chars(fork.get("guard_after") or "未记录")
            div_pt = _strip_bad_chars(fork.get("divergence_point") or "未标明分叉点")
            step_items.append({
                "id": target_reg.allocate(f"step:{sid}:fork", f"step-{sid}-fork", prefix="step", max_len=_MAX_DIAGRAM_ID_LEN),
                "text": f"分叉守卫对比（{_escape_inline(div_pt)}）",
                "detail": _escape_inline(f"旧守卫：{g_before} | 新守卫：{g_after}"),
            })
        mech_ids = [str(x) for x in (scen.get("mechanisms") or []) if x]
        if mech_ids:
            step_items.append({
                "id": target_reg.allocate(f"step:{sid}:2", f"step-{sid}-2", prefix="step"),
                "text": f"追溯核心机制：{_format_ref_links(source_book, mech_ids[:3])}",
                "detail": "查看状态流转、不变量与失败后三态。",
            })
        comp_ids = [str(x) for x in (scen.get("components") or []) if x]
        if comp_ids:
            first_comp = comp_ids[0]
            step_obj: dict[str, Any] = {
                "id": target_reg.allocate(f"step:{sid}:3", f"step-{sid}-3", prefix="step"),
                "text": f"定位实现组件：{_format_ref_links(source_book, comp_ids[:4])}",
                "detail": "在架构图中高亮对应节点并检查源码。",
            }
            arch_target = comp_id_map.get(first_comp)
            if arch_target and arch_target in spec_node_ids:
                step_obj["target"] = {"diagram": diag_id, "node": arch_target}
            step_items.append(step_obj)
        con_ids = [str(x) for x in (scen.get("contracts") or []) if x]
        ev_ids = [str(x) for x in (scen.get("evidence") or []) if x]
        if con_ids or ev_ids:
            detail_ev = f"缺失证据 {len(missing_evs)} 项" if missing_evs else "关联证据见台账"
            step_items.append({
                "id": target_reg.allocate(f"step:{sid}:4", f"step-{sid}-4", prefix="step"),
                "text": f"核对契约与证据：{_format_ref_links(source_book, (con_ids[:3] + ev_ids[:3])[:5])}",
                "detail": detail_ev,
            })
        step_items.append({
            "id": target_reg.allocate(f"step:{sid}:5", f"step-{sid}-5", prefix="step"),
            "text": f"返回场景 {source_book.ref_link(sid, sid)} 核验输出",
            "detail": f"预期输出：{_escape_inline('；'.join(outputs) or '未提供')}",
        })
        blocks.append({
            "id": target_reg.allocate(f"blk:scen:steps:{sid}", f"blk-scen-steps-{sid}", prefix="blk"),
            "type": "steps",
            "items": step_items,
        })

    return {"id": panel_id, "title": "代表场景如何流转，新旧分支差在哪？", "span": 12, "blocks": blocks}


def _build_mechanisms_panel(
    model: dict[str, Any],
    *,
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
    diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    panel_id = target_reg.reserve("panel-mechanisms")
    mechanisms = _iter_mechanisms(model)
    blocks: list[dict[str, Any]] = []

    if not mechanisms:
        blocks.append({
            "id": target_reg.allocate("blk:mech:empty", "blk-mech-empty", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "prose",
            "text": "当前模型暂无核心机制与状态机定义。证据状态：缺证据 [missing]。",
        })
        return {"id": panel_id, "title": "核心机制如何流转，异常后三态是什么？", "span": 12, "blocks": blocks}

    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    comp_by_id = {
        str(c["id"]): c for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id")
    }
    state_owners = {
        str(st.get("owner_module"))
        for st in (arch.get("state_ownership") or [])
        if isinstance(st, dict) and st.get("owner_module")
    }
    diff_st_map, _ = _collect_diff_status_map(diff)
    ordered_mechs = sorted(
        mechanisms,
        key=lambda m: (
            0 if diff_st_map.get(str(m.get("id") or ""), "unchanged") != "unchanged" else 1,
            0 if (m.get("transitions") or m.get("mechanism_kind") == "state_machine") else 1,
            str(m.get("id") or ""),
        ),
    )
    lifecycle_count = 0
    workflow_count = 0

    for mech in ordered_mechs[:20]:
        mid = str(mech["id"])
        title = _object_display_name(mech, mid)
        st, missing_evs, _ = _classify_object_evidence(mech, ev_map, drift_stale)
        trigger = _strip_bad_chars(mech.get("trigger") or "未标明")
        precond_raw = mech.get("preconditions")
        if isinstance(precond_raw, list):
            preconds = [_strip_bad_chars(x) for x in precond_raw if _strip_bad_chars(x)]
        elif precond_raw:
            preconds = [_strip_bad_chars(precond_raw)]
        else:
            preconds = []
        states = [_strip_bad_chars(x) for x in (mech.get("states") or []) if _strip_bad_chars(x)]
        invariants = [_strip_bad_chars(x) for x in (mech.get("invariants") or []) if _strip_bad_chars(x)]
        steps = [_format_step_item(x) for x in (mech.get("steps") or []) if _format_step_item(x)]
        transitions = [t for t in (mech.get("transitions") or []) if isinstance(t, dict)]
        failure_posts = mech.get("failure_post") or mech.get("exceptions") or []

        blocks.append({
            "id": target_reg.allocate(f"blk:mech:head:{mid}", f"blk-mech-head-{mid}", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "facts",
            "entries": [
                {"key": "机制", "value": f"{_escape_inline(title)}（{source_book.ref_link(mid, mid)}）"},
                {"key": "触发与前提", "value": _escape_inline(f"触发：{trigger}" + (f"；前提：{'、'.join(preconds)}" if preconds else ""))},
                {"key": "状态集合", "value": _escape_inline(" -> ".join(states) if states else "未显式列状态")},
                {"key": "证据状态", "value": f"{EVIDENCE_LABELS[st]} [{st}]（缺证 {len(missing_evs)} 项）"},
            ],
        })

        # 状态机 -> 原生 lifecycle v3；算法步骤 -> 原生 workflow v2 auto
        mech_kind = str(mech.get("mechanism_kind") or "").strip().lower()
        if (transitions or mech_kind == "state_machine" or len(states) >= 2) and lifecycle_count < _MAX_MULTI_DIAGRAMS:
            life_block = _build_mechanism_lifecycle_diagram(
                mech,
                target_reg=target_reg,
                source_book=source_book,
            )
            if life_block is not None:
                blocks.append(life_block)
                lifecycle_count += 1
        elif not transitions and len(steps) >= 2 and workflow_count < _MAX_MULTI_DIAGRAMS:
            wf_block = _build_mechanism_workflow_diagram(
                mech,
                comp_by_id=comp_by_id,
                state_owners=state_owners,
                target_reg=target_reg,
                source_book=source_book,
            )
            if wf_block is not None:
                blocks.append(wf_block)
                workflow_count += 1

        if transitions:
            rows = []
            for i, tr in enumerate(transitions[:100]):
                tid = str(tr.get("id") or f"T{i + 1}")
                fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
                fp_text = "未记录"
                if fp:
                    fp_text = (
                        f"磁盘：{_strip_bad_chars(fp.get('disk') or '-')}"
                        f"；内存：{_strip_bad_chars(fp.get('memory') or '-')}"
                        f"；重试：{_strip_bad_chars(fp.get('retry') or '-')}"
                    )
                rows.append({
                    "id": target_reg.allocate(f"row:mech:{mid}:{tid}", f"row-mech-{mid}-{tid}", prefix="row"),
                    "label": _clip(_escape_inline(tid), _SHORT_LIMIT),
                    "cells": [
                        _safe_table_cell(_escape_inline(f"{tr.get('from_state', '?')} -> {tr.get('to_state', '?')}")),
                        _safe_table_cell(_escape_inline(f"事件：{tr.get('event', '-')}；守卫：{tr.get('guard', '-')}")),
                        _safe_table_cell(_escape_inline(str(tr.get("action") or "-"))),
                        _safe_table_cell(_escape_inline(fp_text), assessment="caution" if fp else None),
                    ],
                })
            blocks.append({
                "id": target_reg.allocate(f"blk:mech:trans:{mid}", f"blk-mech-trans-{mid}", prefix="blk"),
                "type": "comparison",
                "labelColumn": "转移",
                "columns": ["状态转移", "事件与守卫", "动作", "异常后三态（磁盘/内存/重试）"],
                "rows": rows,
            })
        elif steps:
            step_items = [
                {
                    "id": target_reg.allocate(f"step:mech:{mid}:{i}", f"step-mech-{mid}-{i}", prefix="step"),
                    "text": _escape_inline(line),
                }
                for i, line in enumerate(steps[:40], 1)
            ]
            blocks.append({
                "id": target_reg.allocate(f"blk:mech:steps:{mid}", f"blk-mech-steps-{mid}", prefix="blk"),
                "type": "steps",
                "items": step_items,
            })

        if invariants:
            blocks.append({
                "id": target_reg.allocate(f"blk:mech:inv:{mid}", f"blk-mech-inv-{mid}", prefix="blk"),
                "type": "list",
                "items": [f"不变量：{_escape_inline(inv)}" for inv in invariants[:20]],
            })

        if failure_posts and not transitions:
            fp_lines = []
            for fp in failure_posts[:20]:
                if isinstance(fp, dict):
                    fp_lines.append(
                        f"{_strip_bad_chars(fp.get('transition') or '异常')}："
                        f"磁盘 {_strip_bad_chars(fp.get('disk') or '-')} / "
                        f"内存 {_strip_bad_chars(fp.get('memory') or '-')} / "
                        f"重试 {_strip_bad_chars(fp.get('retry') or '-')}"
                    )
                else:
                    fp_lines.append(_strip_bad_chars(fp))
            blocks.append({
                "id": target_reg.allocate(f"blk:mech:fp:{mid}", f"blk-mech-fp-{mid}", prefix="blk"),
                "type": "callout",
                "level": "warning",
                "title": "异常路径与失败后三态",
                "text": _escape_inline("；".join(fp_lines)),
            })

    return {"id": panel_id, "title": "核心机制如何流转，异常后三态是什么？", "span": 12, "blocks": blocks}


def _build_decisions_panel(
    model: dict[str, Any],
    *,
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any]:
    panel_id = target_reg.reserve("panel-decisions")
    decisions = [d for d in (model.get("decisions") or []) if isinstance(d, dict) and d.get("id")]
    decisions = sorted(decisions, key=lambda d: str(d["id"]))
    blocks: list[dict[str, Any]] = []

    if not decisions:
        blocks.append({
            "id": target_reg.allocate("blk:adr:empty", "blk-adr-empty", prefix="blk"),
            "type": "prose",
            "text": "当前模型暂无长期设计决策（ADR）。证据状态：缺证据 [missing]。",
        })
        return {"id": panel_id, "title": "关键设计决策与取舍是什么？", "span": 12, "blocks": blocks}

    rows = []
    for dec in decisions[:_ARCHIFY_MAX_ITEMS]:
        did = str(dec["id"])
        title = _object_display_name(dec, did)
        st, _, _ = _classify_object_evidence(dec, ev_map, drift_stale)
        context = _strip_bad_chars(dec.get("context") or "")
        decision_txt = _strip_bad_chars(dec.get("decision") or "未填写结论")
        tradeoffs = _strip_bad_chars(dec.get("tradeoffs") or "")
        rejected = dec.get("rejected_alternatives") or []
        if isinstance(rejected, list):
            rej_txt = "；".join(_compact_json(r, 120) for r in rejected[:5])
        else:
            rej_txt = _compact_json(rejected, 200)
        rel_keys = (
            [str(x) for x in (dec.get("components") or [])[:2]]
            + [str(x) for x in (dec.get("contracts") or [])[:2]]
            + [str(x) for x in (dec.get("scenarios") or [])[:1]]
        )
        ref_txt = source_book.ref_link(did, did)
        if rel_keys:
            ref_txt += " · " + _format_ref_links(source_book, rel_keys)
        conclusion = decision_txt + (f"（背景：{context}）" if context else "")
        cost_txt = (f"权衡：{tradeoffs}" if tradeoffs else "权衡：未记录") + (
            f"；被拒方案：{rej_txt}" if rej_txt else ""
        )
        rows.append({
            "id": target_reg.allocate(f"row:adr:{did}", f"row-adr-{did}", prefix="row"),
            "label": _clip(_escape_inline(f"{did} {title}"), _SHORT_LIMIT),
            "cells": [
                _safe_table_cell(_escape_inline(conclusion)),
                _safe_table_cell(_escape_inline(cost_txt)),
                _safe_table_cell(
                    f"{EVIDENCE_LABELS[st]} [{st}] · {ref_txt}",
                    assessment=_evidence_assessment(st),
                    verdict=EVIDENCE_LABELS[st],
                ),
            ],
        })

    blocks.append({
        "id": target_reg.allocate("blk:adr:table", "blk-adr-table", prefix="blk"),
        "type": "comparison",
        "labelColumn": "决策（ADR）",
        "columns": ["决策结论与背景", "权衡代价与被拒方案", "证据与关联"],
        "rows": rows,
    })
    return {"id": panel_id, "title": "关键设计决策与取舍是什么？", "span": 12, "blocks": blocks}


def _build_evidence_panel(
    model: dict[str, Any],
    *,
    ev_summary: dict[str, Any],
    ev_map: dict[str, dict[str, Any]],
    drift_stale: set[str],
    drift_report: dict[str, Any] | None,
    target_reg: _IdRegistry,
    source_book: _SourceBook,
) -> dict[str, Any]:
    panel_id = target_reg.reserve("panel-evidence")
    blocks: list[dict[str, Any]] = []
    counts = ev_summary["counts"]
    tiers = ev_summary.get("tiers") or {}

    for tier_key in ("behavior_tested", "source_verified", "inferred_or_declared", "missing", "stale_or_refuted"):
        note_txt = ""
        if tier_key == "source_verified":
            note_txt = f"符号已核对 {int(tiers.get('symbol_verified', 0))} · 仅文件存在 {int(tiers.get('file_exists_only', 0))}"
        elif tier_key == "inferred_or_declared":
            note_txt = f"含仅命令声明未测 {int(tiers.get('command_declared', 0))} 条"
        mblk: dict[str, Any] = {
            "id": target_reg.allocate(f"blk:ev:metric:{tier_key}", f"blk-ev-metric-{tier_key}", prefix="blk", max_len=_MAX_DIAGRAM_ID_LEN),
            "type": "metric",
            "label": f"{EVIDENCE_TIER_LABELS[tier_key]} [{tier_key}]",
            "value": int(tiers.get(tier_key, 0)),
            "unit": "条",
        }
        if note_txt:
            mblk["note"] = note_txt
        blocks.append(mblk)

    if ev_summary["has_evidence_gaps"]:
        missing_sample = ev_summary["missing_evidence_ids"][:8]
        stale_sample = ev_summary["stale_evidence_ids"][:8]
        gap_parts = []
        if counts["missing"]:
            gap_parts.append(f"缺证据 {counts['missing']} 条（示例：{'、'.join(missing_sample)}）")
        if counts["stale"]:
            gap_parts.append(f"证据过期 {counts['stale']} 条（示例：{'、'.join(stale_sample)}）")
        if not ev_map:
            gap_parts.append("模型尚未登记证据记录")
        blocks.append({
            "id": target_reg.allocate("blk:ev:gap", "blk-ev-gap", prefix="blk"),
            "type": "callout",
            "level": "warning",
            "title": "证据缺口警示",
            "text": _escape_inline("；".join(gap_parts) + "。缺失或过期条目不会被标为实测。"),
        })

    # 验收契约表
    constraints = [c for c in (model.get("constraints") or []) if isinstance(c, dict) and c.get("id")]
    if constraints:
        con_rows = []
        for con in sorted(constraints, key=lambda c: str(c["id"]))[:_ARCHIFY_MAX_ITEMS]:
            cid = str(con["id"])
            title = _object_display_name(con, cid)
            st, missing_evs, _ = _classify_object_evidence(con, ev_map, drift_stale)
            when = _strip_bad_chars(con.get("when") or "-")
            then = _strip_bad_chars(con.get("then") or "-")
            cmd = _strip_bad_chars(con.get("command") or "无命令")
            verdict = EVIDENCE_LABELS[st] + (f"（缺{len(missing_evs)}）" if missing_evs else "")
            con_rows.append({
                "id": target_reg.allocate(f"row:con:{cid}", f"row-con-{cid}", prefix="row"),
                "label": _clip(_escape_inline(f"{cid} {title}"), _SHORT_LIMIT),
                "cells": [
                    _safe_table_cell(_escape_inline(f"触发：{when}；预期：{then}")),
                    _safe_table_cell(_escape_inline(cmd)),
                    _safe_table_cell(
                        f"{EVIDENCE_LABELS[st]} [{st}] · {source_book.ref_link(cid, cid)}",
                        assessment=_evidence_assessment(st),
                        verdict=verdict,
                    ),
                ],
            })
        blocks.append({
            "id": target_reg.allocate("blk:ev:contracts", "blk-ev-contracts", prefix="blk"),
            "type": "comparison",
            "labelColumn": "验收契约",
            "columns": ["触发条件与验收断言", "复验命令", "实测/推演/缺证据"],
            "rows": con_rows,
        })

    # 证据台账
    if ev_map:
        ev_rows = []
        for eid in sorted(ev_map.keys())[:_ARCHIFY_MAX_ITEMS]:
            ev = ev_map[eid]
            st, vk, tier = _evaluate_evidence_tier(ev, drift_stale)
            etype = _strip_bad_chars(ev.get("evidence_type") or "unknown")
            path = _strip_bad_chars(ev.get("path") or ev.get("command") or "-")
            note = _strip_bad_chars(ev.get("note") or "")
            sha = _strip_bad_chars(ev.get("content_sha256") or "")
            detail = path + (f"（sha256:{sha[:12]}）" if sha else "")
            vk_label = _VERIFICATION_KIND_LABELS.get(vk, vk)
            tier_label = EVIDENCE_TIER_LABELS.get(tier, EVIDENCE_LABELS[st])
            ev_rows.append({
                "id": target_reg.allocate(f"row:ev:{eid}", f"row-ev-{eid}", prefix="row", max_len=_MAX_DIAGRAM_ID_LEN),
                "label": _clip(_escape_inline(eid), _SHORT_LIMIT),
                "cells": [
                    _safe_table_cell(_escape_inline(f"{etype} · {vk_label}")),
                    _safe_table_cell(_escape_inline(detail)),
                    _safe_table_cell(
                        f"{tier_label} [{tier} / {vk}]" + (f" · {_escape_inline(note)}" if note else "") + f" · {source_book.ref_link(eid, '来源')}",
                        assessment=_evidence_assessment(st),
                        verdict=tier_label,
                    ),
                ],
            })
        blocks.append({
            "id": target_reg.allocate("blk:ev:ledger", "blk-ev-ledger", prefix="blk"),
            "type": "comparison",
            "labelColumn": "证据 ID",
            "columns": ["类型", "路径或命令", "证据状态"],
            "rows": ev_rows,
        })

    # 外部代码漂移
    if isinstance(drift_report, dict) and drift_report.get("has_drift"):
        findings = drift_report.get("findings") or []
        drift_items = []
        by_cat = drift_report.get("by_category") or {}
        cat_summary = "、".join(f"{k}:{len(v)}" for k, v in sorted(by_cat.items()) if v)
        if cat_summary:
            drift_items.append(f"漂移分类：{cat_summary}")
        for f in findings[:20]:
            if isinstance(f, dict):
                drift_items.append(_escape_inline(f.get("detail") or f.get("path") or str(f)))
        for rec in (drift_report.get("recommendations") or [])[:5]:
            drift_items.append(f"建议：{_escape_inline(rec)}")
        if drift_items:
            blocks.append({
                "id": target_reg.allocate("blk:ev:drift", "blk-ev-drift", prefix="blk"),
                "type": "list",
                "items": drift_items,
            })

    return {"id": panel_id, "title": "哪些是实测，哪些是推演，还缺什么证据？", "span": 12, "blocks": blocks}


def _extract_candidate_summary(
    base_model: dict[str, Any],
    candidates: dict[str, dict[str, Any]] | None,
    root: Path | str | None,
) -> dict[str, Any] | None:
    if not candidates or not isinstance(candidates, dict):
        return None
    try:
        return compare_candidates(base_model, candidates, root=root)
    except Exception:
        # 候选含未校验草稿时退回摘要展示，避免中断投影
        fallback: dict[str, Any] = {
            "base_revision": compute_model_revision(base_model),
            "candidates": {},
            "pairwise_conflicts": [],
            "has_any_conflict": False,
        }
        for cid in sorted(candidates.keys()):
            raw = candidates[cid]
            if not isinstance(raw, dict):
                continue
            ops = raw.get("operations") if isinstance(raw.get("operations"), list) else []
            diff_obj = raw.get("diff") if isinstance(raw.get("diff"), dict) else None
            fallback["candidates"][cid] = {
                "candidate_revision": str(raw.get("candidate_revision") or ""),
                "diff": diff_obj,
                "ops_count": len(ops),
                "validation_ok": False,
                "summary": _strip_bad_chars(raw.get("summary") or raw.get("goal") or ""),
            }
        return fallback


def _build_collaboration_panels(
    model: dict[str, Any],
    *,
    collab_state: dict[str, Any] | None,
    candidates: dict[str, dict[str, Any]] | None,
    root: Path | str | None,
    target_reg: _IdRegistry,
) -> list[dict[str, Any]]:
    panels: list[dict[str, Any]] = []

    # 共创原话、研究与阻塞取舍
    c_blocks: list[dict[str, Any]] = []
    if isinstance(collab_state, dict) and collab_state:
        contributions = collab_state.get("contributions") or collab_state.get("statements") or []
        if isinstance(contributions, list) and contributions:
            rows = []
            for i, item in enumerate(contributions, 1):
                if not isinstance(item, dict):
                    continue
                raw_kind = str(item.get("kind") or item.get("category") or "fact").lower()
                kind_label = _CONTRIBUTION_KIND_LABELS.get(raw_kind, raw_kind)
                quote = _strip_bad_chars(item.get("raw_quote") or item.get("quote") or item.get("text") or item.get("content") or "")
                who = _strip_bad_chars(item.get("contributor") or item.get("author") or "未署名")
                status = _strip_bad_chars(item.get("status") or "")
                rows.append({
                    "id": target_reg.allocate(f"row:collab:{i}", f"row-collab-{i}", prefix="row"),
                    "label": _clip(_escape_inline(kind_label), _SHORT_LIMIT),
                    "cells": [
                        _safe_table_cell(_escape_inline(quote or "无原话")),
                        _safe_table_cell(_escape_inline(who + (f" · {status}" if status else ""))),
                    ],
                })
            if rows:
                c_blocks.append({
                    "id": target_reg.allocate("blk:collab:contribs", "blk-collab-contribs", prefix="blk"),
                    "type": "comparison",
                    "labelColumn": "类型",
                    "columns": ["用户原话（事实/推测/偏好/提问/确认）", "贡献人与状态"],
                    "rows": rows,
                })

        studies = collab_state.get("research") or collab_state.get("studies") or []
        if isinstance(studies, list) and studies:
            study_items = []
            for s in studies:
                if isinstance(s, dict):
                    sid = s.get("research_id") or s.get("id") or ""
                    topic = s.get("topic") or s.get("title") or ""
                    status = s.get("status") or "registered"
                    parts = [f"{sid} {topic}（{status}）", s.get("question")]
                    if s.get("counter_hypothesis"):
                        parts.append(f"反向假设：{s['counter_hypothesis']}")
                    for entry in s.get("counter_evidence") or []:
                        if isinstance(entry, dict):
                            parts.append(f"反证：{entry.get('claim', '')} · {entry.get('evidence', '')}")
                    if s.get("conclusion"):
                        parts.append(f"结论：{s['conclusion']}")
                    if s.get("pending_merge"):
                        parts.append("迟到结果，待合入" if s.get("late_arrival") else "待合入")
                    if s.get("merge_record"):
                        parts.append(f"合入决定：{s['merge_record']['resolution']}")
                    study_items.extend(_escape_inline(_strip_bad_chars(p)) for p in parts if p)
            if study_items:
                c_blocks.append({
                    "id": target_reg.allocate("blk:collab:studies", "blk-collab-studies", prefix="blk"),
                    "type": "list",
                    "items": study_items,
                })

        blockers = (
            [t for t in collab_state.get("tradeoffs", []) if t.get("blocking") and t.get("status") == "open"]
            or collab_state.get("blocking_decisions")
            or collab_state.get("blockers")
            or collab_state.get("open_questions")
            or []
        )
        if isinstance(blockers, list) and blockers:
            b_items = [
                _escape_inline(_strip_bad_chars(b.get("question") or b.get("title") or b.get("summary") or b) if isinstance(b, dict) else b)
                for b in blockers[:20]
            ]
            c_blocks.append({
                "id": target_reg.allocate("blk:collab:blockers", "blk-collab-blockers", prefix="blk"),
                "type": "callout",
                "level": "open-question",
                "title": "阻塞取舍清单",
                "text": "；".join(b_items),
            })

    if not c_blocks:
        c_blocks.append({
            "id": target_reg.allocate("blk:collab:empty", "blk-collab-empty", prefix="blk"),
            "type": "prose",
            "text": "当前尚无共创原话与研究记录。待录入事实、推测、偏好、提问与确认。",
        })
    panels.append({
        "id": target_reg.reserve("panel-collaboration"),
        "title": "共创输入、研究状态与阻塞取舍是什么？",
        "span": 12,
        "blocks": c_blocks,
    })

    # 候选方案对比
    cand_blocks: list[dict[str, Any]] = []
    comp = _extract_candidate_summary(model, candidates, root)
    if comp and comp.get("candidates"):
        rows = []
        for cid in sorted(comp["candidates"].keys()):
            info = comp["candidates"][cid]
            diff_obj = info.get("diff") or {}
            summary = diff_obj.get("summary") or {}
            impact_obj = info.get("impact") or {}
            if summary:
                change_txt = (
                    f"增 {summary.get('total_added', 0)} / 改 {summary.get('total_modified', 0)} / "
                    f"重命名 {summary.get('total_renamed', 0)} / 删 {summary.get('total_removed', 0)}"
                )
            else:
                change_txt = f"待审变更操作 {info.get('ops_count', 0)} 条"
            impact_txt = (
                f"影响 {len(impact_obj.get('impacted_ids') or [])} 项"
                if impact_obj
                else (_strip_bad_chars(info.get("summary") or "未计算影响闭包"))
            )
            valid = bool(info.get("validation_ok"))
            rows.append({
                "id": target_reg.allocate(f"row:cand:{cid}", f"row-cand-{cid}", prefix="row"),
                "label": _clip(_escape_inline(cid), _SHORT_LIMIT),
                "cells": [
                    _safe_table_cell(_escape_inline(change_txt)),
                    _safe_table_cell(_escape_inline(impact_txt)),
                    _safe_table_cell(
                        "通过模型校验" if valid else "草稿或待校验",
                        assessment="good" if valid else "caution",
                        verdict="可对比" if valid else "待校验",
                    ),
                ],
            })
        cand_blocks.append({
            "id": target_reg.allocate("blk:cand:table", "blk-cand-table", prefix="blk"),
            "type": "comparison",
            "labelColumn": "候选方案",
            "columns": ["相对基线差异", "影响范围", "校验状态"],
            "rows": rows,
        })
        if comp.get("has_any_conflict"):
            conf_lines = []
            for pair in comp.get("pairwise_conflicts") or []:
                if pair.get("has_conflicts"):
                    conf_lines.append(
                        f"{pair.get('candidate_a')} vs {pair.get('candidate_b')}：{len(pair.get('conflicts') or [])} 项冲突"
                    )
            cand_blocks.append({
                "id": target_reg.allocate("blk:cand:conflicts", "blk-cand-conflicts", prefix="blk"),
                "type": "callout",
                "level": "warning",
                "title": "候选互斥冲突",
                "text": _escape_inline("；".join(conf_lines) or "存在候选冲突。"),
            })
    else:
        cand_blocks.append({
            "id": target_reg.allocate("blk:cand:empty", "blk-cand-empty", prefix="blk"),
            "type": "prose",
            "text": "当前未提供候选方案增量。传入 candidates 可并列比较各方案差异与冲突。",
        })
    panels.append({
        "id": target_reg.reserve("panel-candidates"),
        "title": "候选方案如何取舍，彼此是否冲突？",
        "span": 12,
        "blocks": cand_blocks,
    })
    return panels


def _build_change_review_panels(
    *,
    diff: dict[str, Any] | None,
    impact: dict[str, Any] | None,
    delta_validation_warning: str,
    target_reg: _IdRegistry,
) -> list[dict[str, Any]]:
    panels: list[dict[str, Any]] = []
    sum_blocks: list[dict[str, Any]] = []
    if delta_validation_warning:
        sum_blocks.append({
            "id": target_reg.allocate("blk:chg:warn", "blk-chg-warn", prefix="blk"),
            "type": "callout",
            "level": "warning",
            "title": "候选增量校验提示",
            "text": _escape_inline(delta_validation_warning),
        })

    if not isinstance(diff, dict):
        sum_blocks.append({
            "id": target_reg.allocate("blk:chg:empty", "blk-chg-empty", prefix="blk"),
            "type": "prose",
            "text": "当前未提供目标模型或增量 delta。请传入 target_model 或 delta 生成 7 维差异与影响闭包。",
        })
        panels.append({
            "id": target_reg.reserve("panel-change-diff"),
            "title": "本次变更改了哪些维度，波及哪些对象？",
            "span": 12,
            "blocks": sum_blocks,
        })
        return panels

    by_dim = (diff.get("summary") or {}).get("by_dimension") or {}
    dim_rows = []
    detail_rows = []
    for dim in DIFF_DIMENSIONS:
        counts = by_dim.get(dim) or {}
        added = int(counts.get("added", 0))
        modified = int(counts.get("modified", 0))
        renamed = int(counts.get("renamed", 0))
        removed = int(counts.get("removed", 0))
        unchanged = int(counts.get("unchanged", 0))
        has_chg = bool(added or modified or renamed or removed)
        dim_rows.append({
            "id": target_reg.allocate(f"row:dim:{dim}", f"row-dim-{dim}", prefix="row"),
            "label": _DIMENSION_LABELS.get(dim, dim),
            "cells": [
                _safe_table_cell(f"增 {added} / 改 {modified} / 重命名 {renamed} / 删 {removed}", assessment="caution" if has_chg else "good"),
                _safe_table_cell(f"未变 {unchanged}"),
            ],
        })
        dim_obj = (diff.get("dimensions") or {}).get(dim) or {}
        for item in dim_obj.get("added") or []:
            if isinstance(item, dict) and item.get("id") and len(detail_rows) < 200:
                detail_rows.append((dim, str(item["id"]), "新增", _compact_json(item.get("object"), 180)))
        for item in dim_obj.get("removed") or []:
            if isinstance(item, dict) and item.get("id") and len(detail_rows) < 200:
                detail_rows.append((dim, str(item["id"]), "删除", _compact_json(item.get("object"), 180)))
        for item in dim_obj.get("modified") or []:
            if isinstance(item, dict) and item.get("id") and len(detail_rows) < 200:
                chgs = "; ".join(
                    f"{c.get('field')}: {_compact_json(c.get('before'), 60)} -> {_compact_json(c.get('after'), 60)}"
                    for c in (item.get("changes") or [])[:4]
                    if isinstance(c, dict)
                )
                detail_rows.append((dim, str(item["id"]), "修改", chgs or "内容变化"))
        for item in dim_obj.get("renamed") or []:
            if isinstance(item, dict) and len(detail_rows) < 200:
                detail_rows.append((dim, f"{item.get('old_id')} -> {item.get('new_id')}", "重命名", "稳定标识重命名"))

    sum_blocks.append({
        "id": target_reg.allocate("blk:chg:dims", "blk-chg-dims", prefix="blk"),
        "type": "comparison",
        "labelColumn": "语义维度",
        "columns": ["增删改计数", "保持不变"],
        "rows": dim_rows,
    })

    if isinstance(impact, dict):
        direct = impact.get("direct_impacted_ids") or impact.get("direct_ids") or []
        transitive = impact.get("transitive_impacted_ids") or impact.get("transitive_ids") or []
        stale_ev = impact.get("stale_evidence_ids") or []
        sum_blocks.append({
            "id": target_reg.allocate("blk:chg:impact", "blk-chg-impact", prefix="blk"),
            "type": "facts",
            "entries": [
                {"key": "变更种子对象", "value": _escape_inline("、".join(impact.get("seed_ids") or []) or "无")},
                {"key": "总影响对象", "value": str(len(impact.get("impacted_ids") or []))},
                {"key": "直接 / 传递影响", "value": f"直接 {len(direct)} / 传递 {len(transitive)}"},
                {"key": "须复验的证据", "value": _escape_inline("、".join(stale_ev[:10]) or "无")},
            ],
        })

    panels.append({
        "id": target_reg.reserve("panel-change-diff"),
        "title": "本次变更改了哪些维度，波及哪些对象？",
        "span": 12,
        "blocks": sum_blocks,
    })

    det_blocks: list[dict[str, Any]] = []
    if detail_rows:
        # 分叉点字段变化优先排列
        detail_rows.sort(key=lambda r: (0 if "fork" in r[3] or "branch" in r[3] else 1, r[0], r[1]))
        det_blocks.append({
            "id": target_reg.allocate("blk:chg:details", "blk-chg-details", prefix="blk"),
            "type": "comparison",
            "labelColumn": "维度 / 对象",
            "columns": ["动作", "变更前 -> 变更后"],
            "rows": [
                {
                    "id": target_reg.allocate(f"row:chg:{i}:{r[1]}", f"row-chg-{i}", prefix="row"),
                    "label": _clip(_escape_inline(f"{_DIMENSION_LABELS.get(r[0], r[0])} · {r[1]}"), _SHORT_LIMIT),
                    "cells": [
                        _safe_table_cell(r[2], assessment="caution" if r[2] != "删除" else "bad"),
                        _safe_table_cell(_escape_inline(r[3])),
                    ],
                }
                for i, r in enumerate(detail_rows[:_ARCHIFY_MAX_ITEMS], 1)
            ],
        })
    else:
        det_blocks.append({
            "id": target_reg.allocate("blk:chg:nodiff", "blk-chg-nodiff", prefix="blk"),
            "type": "prose",
            "text": "基线与目标在 7 个语义维度上无差异。",
        })
    panels.append({
        "id": target_reg.reserve("panel-change-details"),
        "title": "全量字段差异与分叉前后对照",
        "span": 12,
        "blocks": det_blocks,
    })
    return panels


def build_explainer_doc(
    model: dict[str, Any],
    *,
    mode: str = "project",
    target_model: dict[str, Any] | None = None,
    delta: dict[str, Any] | None = None,
    diff: dict[str, Any] | None = None,
    impact: dict[str, Any] | None = None,
    collab_state: dict[str, Any] | None = None,
    candidates: dict[str, dict[str, Any]] | None = None,
    drift_report: dict[str, Any] | None = None,
    focus_id: str | None = None,
    output_name: str = "project.html",
    root: Path | str | None = None,
    _architecture_spec: dict[str, Any] | None = None,
    _delta_warning: str = "",
) -> dict[str, Any]:
    """生成按读者问题组织、严格符合 Archify explainer.schema.json 的原生讲解文档。"""
    if mode not in VIEW_MODES:
        raise ValueError(f"unsupported view mode: {mode!r}; expected one of {VIEW_MODES}")

    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    overview = model.get("overview") if isinstance(model.get("overview"), dict) else {}
    project_name = _strip_bad_chars(manifest.get("project") or "") or "项目"
    baseline_state = str(manifest.get("baseline_state") or "unknown")
    unknown_scopes = _unknown_scopes_list(model)
    rev = compute_model_revision(model)

    effective_diff = diff
    if effective_diff is None and isinstance(target_model, dict):
        effective_diff = diff_models(model, target_model)
    effective_impact = impact
    if effective_impact is None and isinstance(effective_diff, dict):
        effective_impact = compute_impact_closure(
            model,
            effective_diff.get("changed_ids") or [],
            target_model=target_model,
        )

    base_model = model
    if target_model is not None:
        model = target_model
        overview = model.get("overview") or {}
    ev_map = _build_evidence_map(model)
    drift_stale = _drift_stale_set(drift_report)
    ev_summary = _summarize_evidence(model, drift_report)

    target_reg = _IdRegistry(avoid_reserved=True)
    # 预先保留核心面板 ID，免得 source-<id> 锚点撞车
    for reserved_panel in (
        "panel-overview",
        "panel-concepts",
        _ARCH_PANEL_ID,
        _ARCH_DIAGRAM_ID,
        _DATA_MODEL_PANEL_ID,
        "panel-scenarios",
        "panel-mechanisms",
        "panel-decisions",
        "panel-evidence",
        "panel-collaboration",
        "panel-candidates",
        "panel-change-diff",
        "panel-change-details",
    ):
        target_reg.reserve(reserved_panel)
    source_book = _SourceBook(target_reg)
    _register_model_sources(model, ev_map, drift_stale, source_book)

    if _architecture_spec is not None:
        arch_spec = _architecture_spec
    else:
        arch_model = _merge_models_for_arch(base_model, target_model, effective_diff) if effective_diff is not None else model
        arch_side = "merged" if (mode == "change_review" and effective_diff is not None) else "current"
        arch_spec = build_architecture_spec(
            arch_model,
            title=f"{project_name} · 架构地图",
            output_name="architecture.html",
            diff=effective_diff,
            side=arch_side,
            focus_id=focus_id,
            drift_report=drift_report,
        )
    comp_id_map = _build_arch_id_map(model, effective_diff)
    spec_node_ids = {str(n["id"]) for n in (arch_spec.get("components") or []) if isinstance(n, dict) and n.get("id")}

    panels: list[dict[str, Any]] = []
    if mode == "co_creation":
        panels.extend(_build_collaboration_panels(base_model, collab_state=collab_state, candidates=candidates, root=root, target_reg=target_reg))
    elif mode == "change_review":
        panels.extend(_build_change_review_panels(diff=effective_diff, impact=effective_impact, delta_validation_warning=_delta_warning, target_reg=target_reg))

    panels.append(
        _build_overview_panel(
            model,
            mode=mode,
            rev=rev,
            ev_summary=ev_summary,
            unknown_scopes=unknown_scopes,
            target_reg=target_reg,
            source_book=source_book,
            focus_id=focus_id,
            ev_map=ev_map,
            drift_stale=drift_stale,
            project_name=project_name,
            diff=effective_diff,
        )
    )
    panels.append(
        _build_concepts_panel(
            model,
            ev_map=ev_map,
            drift_stale=drift_stale,
            target_reg=target_reg,
            source_book=source_book,
        )
    )
    arch_panel, diag_id = _build_architecture_panel(
        model,
        arch_spec=arch_spec,
        diff=effective_diff,
        ev_map=ev_map,
        drift_stale=drift_stale,
        target_reg=target_reg,
        source_book=source_book,
        comp_id_map=comp_id_map,
    )
    panels.append(arch_panel)
    data_panel = _build_data_model_panel(
        model,
        diff=effective_diff,
        target_reg=target_reg,
        source_book=source_book,
    )
    if data_panel is not None:
        panels.append(data_panel)
    panels.append(
        _build_scenarios_panel(
            model,
            diag_id=diag_id,
            spec_node_ids=spec_node_ids,
            comp_id_map=comp_id_map,
            ev_map=ev_map,
            drift_stale=drift_stale,
            target_reg=target_reg,
            source_book=source_book,
            diff=effective_diff,
        )
    )
    panels.append(
        _build_mechanisms_panel(
            model,
            ev_map=ev_map,
            drift_stale=drift_stale,
            target_reg=target_reg,
            source_book=source_book,
            diff=effective_diff,
        )
    )
    panels.append(
        _build_decisions_panel(
            model,
            ev_map=ev_map,
            drift_stale=drift_stale,
            target_reg=target_reg,
            source_book=source_book,
        )
    )
    panels.append(
        _build_evidence_panel(
            model,
            ev_summary=ev_summary,
            ev_map=ev_map,
            drift_stale=drift_stale,
            drift_report=drift_report,
            target_reg=target_reg,
            source_book=source_book,
        )
    )

    # 构建结论先行的 answer
    domains = model.get("domains") if isinstance(model.get("domains"), dict) else {}
    ev_counts = ev_summary["counts"]
    if baseline_state == "empty":
        answer_summary = f"{_escape_inline(project_name)} 当前为空基线模型。尚无已建模对象，需补充概念、组件与证据。"
    elif mode == "change_review" and isinstance(effective_diff, dict):
        dsum = effective_diff.get("summary") or {}
        answer_summary = (
            f"本次变更涉及增 {dsum.get('total_added', 0)}、改 {dsum.get('total_modified', 0)}、"
            f"重命名 {dsum.get('total_renamed', 0)}、删 {dsum.get('total_removed', 0)} 项。"
        )
    elif mode == "co_creation":
        cand_n = len(candidates) if isinstance(candidates, dict) else 0
        answer_summary = f"{_escape_inline(project_name)} 共创视图覆盖 {len(domains)} 个域与 {cand_n} 个候选方案。"
    else:
        purpose = _strip_bad_chars(overview.get("purpose") or overview.get("summary") or "")
        answer_summary = _escape_inline(purpose) if purpose else f"{_escape_inline(project_name)} 独立项目视图覆盖 {len(domains)} 个已建模域。"

    ev_tiers = ev_summary.get("tiers") or {}
    reasons: list[str] = [
        (
            f"五档证据：行为已实测 {int(ev_tiers.get('behavior_tested', 0))} 条、"
            f"源码与结构已核对 {int(ev_tiers.get('source_verified', 0))} 条、"
            f"推演与仅声明未测 {int(ev_tiers.get('inferred_or_declared', 0))} 条、"
            f"缺证据 {int(ev_tiers.get('missing', 0))} 条、"
            f"过期或存反证 {int(ev_tiers.get('stale_or_refuted', 0))} 条。"
        ),
    ]
    if _iter_scenarios(model):
        reasons.append(f"已收录 {len(_iter_scenarios(model))} 个代表场景与 {len(_iter_mechanisms(model))} 个核心机制，可追溯源码与契约。")
    if model.get("decisions"):
        reasons.append(f"记录 {len(model.get('decisions') or [])} 条长期设计决策（ADR）与权衡代价。")
    if unknown_scopes:
        reasons.append(f"标注 {len(unknown_scopes)} 项未知范围，未建模区域不作推论。")
    if len(reasons) < 4 and isinstance(drift_report, dict) and drift_report.get("has_drift"):
        reasons.append(f"检测到 {len(drift_report.get('findings') or [])} 条代码漂移。")

    scope_text = f"覆盖 {len(domains)} 个已建模域，未知范围 {len(unknown_scopes)} 项。"
    if baseline_state == "empty":
        scope_text = "空基线，未覆盖既有代码。"

    doc_title = _clip(
        {
            "project": f"{project_name} · 项目导览",
            "co_creation": f"{project_name} · 方案共创",
            "change_review": f"{project_name} · 变更审阅",
        }[mode],
        _SHORT_LIMIT,
    )
    meta_id = safe_archify_id(f"{project_name}-{mode}", prefix="exp")

    return {
        "schema_version": 1,
        "diagram_type": "explainer",
        "meta": {
            "id": meta_id,
            "title": doc_title,
            "output": _safe_output_path(output_name, "project.html"),
            "locale": "zh-CN",
            "feedback_links": False,
        },
        "answer": {
            "summary": _clip(answer_summary, _TEXT_LIMIT),
            "reasons": [_clip(r, _TEXT_LIMIT) for r in reasons[:4]],
            "scope": _clip(scope_text, _SHORT_LIMIT),
        },
        "panels": panels[:_ARCHIFY_MAX_ITEMS],
        "sources": source_book.entries,
    }


def _match_source_id_map(explainer_doc: dict[str, Any], model_ids: set[str]) -> dict[str, str]:
    """从 explainer_doc.sources 逆向匹配模型对象 ID 到 source_id。"""
    matched: dict[str, str] = {}
    sources = explainer_doc.get("sources") or []
    for src in sources:
        if not isinstance(src, dict) or not src.get("id"):
            continue
        sid = str(src["id"])
        title = str(src.get("title") or "")
        # 格式："[状态] <oid> · <label>" 或 "[状态] <oid>"
        m = re.match(r"^\[[^\]]+\]\s+([^\s·]+)", title)
        if m:
            oid = m.group(1)
            if oid in model_ids and oid not in matched:
                matched[oid] = sid
    return matched


def _default_panel_ids_for_kind(kind: str, present_panels: set[str]) -> list[str]:
    preferred: dict[str, list[str]] = {
        "domain": ["panel-overview"],
        "concept": ["panel-concepts"],
        "capability": [_ARCH_PANEL_ID, "panel-overview"],
        "component": [_ARCH_PANEL_ID],
        "data_object": [_DATA_MODEL_PANEL_ID, _ARCH_PANEL_ID],
        "state_ownership": [_DATA_MODEL_PANEL_ID, _ARCH_PANEL_ID],
        "scenario": ["panel-scenarios"],
        "mechanism": ["panel-mechanisms"],
        "decision": ["panel-decisions"],
        "constraint": ["panel-evidence"],
        "evidence": ["panel-evidence"],
        "spec": ["panel-evidence", "panel-overview"],
    }
    pids = [p for p in preferred.get(kind, ["panel-overview"]) if p in present_panels]
    if not pids and present_panels:
        pids = [sorted(present_panels)[0]]
    return pids


def _obj_source_path(obj: dict[str, Any]) -> str:
    if obj.get("path_prefix"):
        return str(obj["path_prefix"])
    if obj.get("source_files"):
        return str(obj["source_files"][0])
    if obj.get("path"):
        return str(obj["path"])
    if obj.get("command"):
        return str(obj["command"])
    return ""


def build_object_navigation(
    model: dict[str, Any],
    *,
    explainer_doc: dict[str, Any],
    architecture_spec: dict[str, Any],
    root: Path | str | None = None,
    diff: dict[str, Any] | None = None,
    drift_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建对象级双向联动索引、读者问题目录与端到端往返追溯链。"""
    from discovery_engine import compute_content_sha256

    stale_ids = _drift_stale_set(drift_report)
    idx = index_model(model)
    by_id: dict[str, dict[str, Any]] = idx["by_id"]
    ev_map = _build_evidence_map(model)
    diff_status, _ = _collect_diff_status_map(diff)
    present_panels = {
        str(p["id"])
        for p in (explainer_doc.get("panels") or [])
        if isinstance(p, dict) and p.get("id")
    }
    source_id_map = _match_source_id_map(explainer_doc, set(by_id.keys()))
    comp_id_map = _build_arch_id_map(model, diff)
    arch_node_ids = {
        str(n["id"])
        for n in (architecture_spec.get("components") or [])
        if isinstance(n, dict) and n.get("id")
    }

    objects_out: dict[str, dict[str, Any]] = {}
    for oid in sorted(by_id.keys()):
        obj = by_id[oid]
        kind = str(obj.get("kind") or "unknown")
        name = _object_display_name(obj, oid)
        st, _, _ = _classify_object_evidence(obj, ev_map, stale_ids)
        panel_ids = _default_panel_ids_for_kind(kind, present_panels)
        arch_comp_id = comp_id_map.get(oid) if kind == "component" and comp_id_map.get(oid) in arch_node_ids else None
        source_id = source_id_map.get(oid)

        related_set: set[str] = set()
        fwd_entry = idx["forward_refs"].get(oid)
        if isinstance(fwd_entry, dict):
            for targets in fwd_entry.values():
                if isinstance(targets, list):
                    for target_id in targets:
                        if target_id in by_id and target_id != oid:
                            related_set.add(str(target_id))
        for rel in idx["reverse_refs"].get(oid, []):
            if isinstance(rel, dict) and rel.get("from_id") in by_id and rel.get("from_id") != oid:
                related_set.add(str(rel["from_id"]))
        related_ids = sorted(related_set)

        try:
            trace = trace_indexed_object(idx, oid, root=root)
        except Exception:
            trace = {"root_id": oid, "scenarios": [], "mechanisms": [], "components": [], "source_files": [], "contracts": [], "decisions": [], "evidence": [], "missing_evidence": []}

        breadcrumbs = ["panel-overview"]
        if panel_ids and panel_ids[0] != "panel-overview":
            breadcrumbs.append(panel_ids[0])
        breadcrumbs.append(oid)

        objects_out[oid] = {
            "id": oid,
            "kind": kind,
            "name": name,
            "panel_ids": panel_ids,
            "arch_component_id": arch_comp_id,
            "source_id": source_id,
            "evidence_status": st,
            "evidence_label": EVIDENCE_LABELS[st],
            "provenance": copy.deepcopy(obj.get("provenance") or {}),
            "object_digest": compute_content_sha256(obj),
            "path": obj.get("path") or obj.get("path_prefix") or "",
            "detail": obj.get("command") or obj.get("summary") or obj.get("description") or obj.get("note") or "",
            "related_ids": related_ids,
            "trace": trace,
            "breadcrumbs": breadcrumbs,
            "diff_status": diff_status.get(oid, "unchanged"),
        }

    # 构建问题导向导航索引
    question_specs = [
        ("q-overview", "项目解决什么问题，边界在哪？", "panel-overview", sorted(model.get("domains", {}).keys())),
        ("q-concepts", "有哪些核心概念与约束原则？", "panel-concepts", [str(c["id"]) for c in (model.get("concepts") or []) if isinstance(c, dict) and c.get("id")]),
        ("q-architecture", "系统如何分层，状态由谁持有？", _ARCH_PANEL_ID, [str(c["id"]) for c in ((model.get("architecture") or {}).get("components") or []) if isinstance(c, dict) and c.get("id")]),
        ("q-scenarios", "代表场景如何流转，新旧分支差在哪？", "panel-scenarios", [str(s["id"]) for s in _iter_scenarios(model)]),
        ("q-mechanisms", "核心机制如何流转，异常后三态是什么？", "panel-mechanisms", [str(m["id"]) for m in _iter_mechanisms(model)]),
        ("q-decisions", "关键设计决策与取舍是什么？", "panel-decisions", [str(d["id"]) for d in (model.get("decisions") or []) if isinstance(d, dict) and d.get("id")]),
        ("q-evidence", "哪些是实测，哪些是推演，还缺什么证据？", "panel-evidence", [str(e["id"]) for e in (model.get("evidence") or []) if isinstance(e, dict) and e.get("id")]),
    ]
    questions: list[dict[str, Any]] = []
    for qid, qtext, pid, oids in question_specs:
        if pid not in present_panels:
            continue
        statuses = [objects_out[o]["evidence_status"] for o in oids if o in objects_out]
        if not statuses:
            q_st = "missing"
        elif "stale" in statuses:
            q_st = "stale"
        elif "missing" in statuses:
            q_st = "missing"
        elif "inferred" in statuses:
            q_st = "inferred"
        else:
            q_st = "verified"
        questions.append({
            "id": qid,
            "question": qtext,
            "panel_id": pid,
            "object_ids": sorted(oids),
            "evidence_status": q_st,
            "evidence_label": EVIDENCE_LABELS[q_st],
        })

    # 构建实例 -> 机制 -> 组件/源码 -> 契约/测试证据 -> 返回场景 的完整往返链
    roundtrip_chains: list[dict[str, Any]] = []

    def make_hop(step: int, stage: str, oid: str, fallback_panel: str) -> dict[str, Any]:
        nav = objects_out.get(oid)
        obj = by_id.get(oid) or {}
        st = nav["evidence_status"] if nav else "missing"
        return {
            "step": step,
            "stage": stage,
            "object_id": oid,
            "kind": nav["kind"] if nav else "unknown",
            "label": nav["name"] if nav else oid,
            "panel_id": (nav["panel_ids"][0] if nav and nav["panel_ids"] else fallback_panel),
            "arch_component_id": nav["arch_component_id"] if nav else None,
            "source_id": nav["source_id"] if nav else None,
            "path": _obj_source_path(obj),
            "evidence_status": st,
            "evidence_label": EVIDENCE_LABELS[st],
        }

    scenarios = _iter_scenarios(model)
    for scen in scenarios:
        sid = str(scen["id"])
        trace = objects_out.get(sid, {}).get("trace") or {}
        hops: list[dict[str, Any]] = [make_hop(1, "scenario", sid, "panel-scenarios")]
        mech_list = [str(m.get("id")) for m in (trace.get("mechanisms") or []) if isinstance(m, dict) and m.get("id")]
        if not mech_list:
            mech_list = [str(x) for x in (scen.get("mechanisms") or []) if x]
        if mech_list:
            hops.append(make_hop(len(hops) + 1, "mechanism", mech_list[0], "panel-mechanisms"))
        comp_list = [str(c.get("id")) for c in (trace.get("components") or []) if isinstance(c, dict) and c.get("id")]
        if not comp_list:
            comp_list = [str(x) for x in (scen.get("components") or []) if x]
        if comp_list:
            hops.append(make_hop(len(hops) + 1, "component_source", comp_list[0], _ARCH_PANEL_ID))
        con_list = [str(c.get("id")) for c in (trace.get("contracts") or []) if isinstance(c, dict) and c.get("id")]
        if not con_list:
            con_list = [str(x) for x in (scen.get("contracts") or []) if x]
        if con_list:
            hops.append(make_hop(len(hops) + 1, "contract", con_list[0], "panel-evidence"))
        ev_list = [str(e.get("id")) for e in (trace.get("evidence") or []) if isinstance(e, dict) and e.get("id")]
        if not ev_list:
            ev_list = [str(x) for x in (scen.get("evidence") or []) if x]
        if ev_list:
            hops.append(make_hop(len(hops) + 1, "evidence", ev_list[0], "panel-evidence"))
        hops.append(make_hop(len(hops) + 1, "return_scenario", sid, "panel-scenarios"))
        roundtrip_chains.append({
            "chain_id": f"rt:{sid}",
            "root_id": sid,
            "root_kind": "scenario",
            "complete": len(hops) >= 3 and hops[0]["object_id"] == hops[-1]["object_id"],
            "hops": hops,
        })

    if not roundtrip_chains:
        for mech in _iter_mechanisms(model)[:5]:
            mid = str(mech["id"])
            hops = [make_hop(1, "mechanism", mid, "panel-mechanisms")]
            comp_list = [str(x) for x in (mech.get("components") or []) if x in by_id]
            if comp_list:
                hops.append(make_hop(len(hops) + 1, "component_source", comp_list[0], _ARCH_PANEL_ID))
            con_list = [str(x) for x in (mech.get("contracts") or []) if x in by_id]
            if con_list:
                hops.append(make_hop(len(hops) + 1, "contract", con_list[0], "panel-evidence"))
            hops.append(make_hop(len(hops) + 1, "return_mechanism", mid, "panel-mechanisms"))
            roundtrip_chains.append({
                "chain_id": f"rt:{mid}",
                "root_id": mid,
                "root_kind": "mechanism",
                "complete": hops[0]["object_id"] == hops[-1]["object_id"],
                "hops": hops,
            })

    return {
        "objects": objects_out,
        "questions": questions,
        "roundtrip_chains": roundtrip_chains,
    }


def _is_empty_model(model: dict[str, Any] | None) -> bool:
    if not isinstance(model, dict):
        return True
    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    if str(manifest.get("baseline_state") or "") == "empty":
        return True
    arch = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
    return not any((
        model.get("domains"),
        model.get("capabilities"),
        model.get("concepts"),
        model.get("data_model"),
        model.get("constraints"),
        model.get("decisions"),
        model.get("evidence"),
        arch.get("components"),
        arch.get("state_ownership"),
    ))


def build_layered_reading_index(
    model: dict[str, Any],
    *,
    target_model: dict[str, Any] | None = None,
    diff: dict[str, Any] | None = None,
    drift_report: dict[str, Any] | None = None,
    panel_ids: set[str] | None = None,
) -> dict[str, Any]:
    """按 L0..L5 六层认知结构组织全模型阅读导航索引。"""
    inspected = target_model if isinstance(target_model, dict) else model
    effective_diff = diff
    if effective_diff is None and isinstance(target_model, dict):
        effective_diff = diff_models(model, target_model)

    changed_ids: set[str] = set()
    if isinstance(effective_diff, dict):
        for cid in effective_diff.get("changed_ids") or []:
            if cid:
                changed_ids.add(str(cid))
        st_map, _ = _collect_diff_status_map(effective_diff)
        for oid, st in st_map.items():
            if st != "unchanged":
                changed_ids.add(oid)
    stale_ids = _drift_stale_set(drift_report)
    if stale_ids:
        changed_ids |= stale_ids

    domains = inspected.get("domains") if isinstance(inspected.get("domains"), dict) else {}
    dom_ids = sorted(str(k) for k in domains.keys() if k)
    cap_ids = sorted(str(c["id"]) for c in (inspected.get("capabilities") or []) if isinstance(c, dict) and c.get("id"))
    con_concept_ids = sorted(str(c["id"]) for c in (inspected.get("concepts") or []) if isinstance(c, dict) and c.get("id"))
    arch = inspected.get("architecture") if isinstance(inspected.get("architecture"), dict) else {}
    comp_ids = sorted(str(c["id"]) for c in (arch.get("components") or []) if isinstance(c, dict) and c.get("id"))
    so_ids = sorted(str(s["id"]) for s in (arch.get("state_ownership") or []) if isinstance(s, dict) and s.get("id"))
    dm_ids = sorted(str(d["id"]) for d in (inspected.get("data_model") or []) if isinstance(d, dict) and d.get("id"))
    scen_ids = sorted(str(s["id"]) for s in _iter_scenarios(inspected) if s.get("id"))
    mechs = _iter_mechanisms(inspected)
    mech_ids = sorted(str(m["id"]) for m in mechs if m.get("id"))
    constraint_ids = sorted(str(c["id"]) for c in (inspected.get("constraints") or []) if isinstance(c, dict) and c.get("id"))
    decision_ids = sorted(str(d["id"]) for d in (inspected.get("decisions") or []) if isinstance(d, dict) and d.get("id"))
    evidence_ids = sorted(str(e["id"]) for e in (inspected.get("evidence") or []) if isinstance(e, dict) and e.get("id"))
    spec_ids = sorted(str(s["id"]) for s in (inspected.get("specs") or []) if isinstance(s, dict) and s.get("id"))

    def _pick_panel(preferred: list[str], fallback: str) -> str:
        if panel_ids:
            for pid in preferred:
                if pid in panel_ids:
                    return pid
        return preferred[0] if preferred else fallback

    l1_objs = sorted(set(dom_ids + cap_ids + con_concept_ids))
    l2_objs = sorted(set(comp_ids + so_ids + dm_ids))
    l3_objs = sorted(set(scen_ids + mech_ids))
    l4_objs = sorted(set(constraint_ids + decision_ids))
    l5_objs = sorted(set(evidence_ids + spec_ids))

    has_tree = bool(dom_ids or cap_ids)
    has_erd = len(set(so_ids + dm_ids)) >= 2
    has_seq = bool(scen_ids)
    has_life = any(bool(m.get("transitions") or m.get("mechanism_kind") == "state_machine" or len(m.get("states") or []) >= 2) for m in mechs)
    has_wf = any(not (m.get("transitions")) and len(m.get("steps") or []) >= 2 for m in mechs)

    l3_diagrams = [dt for dt, ok in (("sequence", has_seq), ("lifecycle", has_life), ("workflow", has_wf)) if ok]
    l2_diagrams = ["architecture"] + (["erd"] if has_erd else [])

    raw_layers = [
        (
            "L0",
            "系统全景与目标",
            "项目解决什么问题，整体质量与证据可信度如何？",
            _pick_panel(["panel-overview"], "panel-overview"),
            dom_ids,
            ["tree"] if has_tree else [],
        ),
        (
            "L1",
            "领域与能力地图",
            "系统划分了哪些业务域、核心能力与领域概念？",
            _pick_panel(["panel-overview", "panel-concepts"], "panel-concepts"),
            l1_objs,
            ["tree"] if has_tree else [],
        ),
        (
            "L2",
            "系统结构与数据主权",
            "组件如何分层协作，核心数据与状态由谁持有？",
            _pick_panel([_ARCH_PANEL_ID, _DATA_MODEL_PANEL_ID], _ARCH_PANEL_ID),
            l2_objs,
            l2_diagrams,
        ),
        (
            "L3",
            "运行机制与场景交互",
            "代表场景与新旧分叉如何流转，状态机与算法如何恢复？",
            _pick_panel(["panel-scenarios", "panel-mechanisms"], "panel-scenarios"),
            l3_objs,
            l3_diagrams,
        ),
        (
            "L4",
            "约束契约与设计取舍",
            "有哪些不可违背的契约约束与关键架构决策？",
            _pick_panel(["panel-decisions", "panel-evidence"], "panel-decisions"),
            l4_objs,
            [],
        ),
        (
            "L5",
            "可验证证据账本",
            "哪些已行为实测，哪些仅源码核对或命令声明未测？",
            _pick_panel(["panel-evidence"], "panel-evidence"),
            l5_objs,
            [],
        ),
    ]
    layers: list[dict[str, Any]] = []
    for layer_id, title, question, pid, oids, dtypes in raw_layers:
        layers.append({
            "layer": layer_id,
            "title": title,
            "question": question,
            "panel_id": pid,
            "object_ids": oids,
            "changed_count": sum(1 for oid in oids if oid in changed_ids),
            "diagram_types": dtypes,
        })
    return {
        "schema_version": 1,
        "layers": layers,
        "by_layer": {item["layer"]: item for item in layers},
    }


def _enrich_layered_index_from_doc(
    layered_index: dict[str, Any],
    explainer_doc: dict[str, Any],
) -> dict[str, Any]:
    panel_diagrams: dict[str, list[str]] = {}
    for pnl in explainer_doc.get("panels") or []:
        if not isinstance(pnl, dict) or not pnl.get("id"):
            continue
        pid = str(pnl["id"])
        dts: list[str] = []
        for blk in pnl.get("blocks") or []:
            if isinstance(blk, dict) and blk.get("type") == "diagram" and blk.get("diagramType"):
                dt = str(blk["diagramType"])
                if dt not in dts:
                    dts.append(dt)
        panel_diagrams[pid] = dts

    layer_panels: dict[str, list[str]] = {
        "L0": ["panel-overview"],
        "L1": ["panel-overview", "panel-concepts"],
        "L2": [_ARCH_PANEL_ID, _DATA_MODEL_PANEL_ID],
        "L3": ["panel-scenarios", "panel-mechanisms"],
        "L4": ["panel-decisions"],
        "L5": ["panel-evidence"],
    }
    for item in layered_index.get("layers") or []:
        lid = str(item.get("layer") or "")
        actual_dts: list[str] = []
        for pid in layer_panels.get(lid, []):
            for dt in panel_diagrams.get(pid, []):
                if dt not in actual_dts:
                    actual_dts.append(dt)
        item["diagram_types"] = actual_dts
    return layered_index


def project_plan_via_model(
    plan: dict[str, Any] | Path | str,
    *,
    base_model: dict[str, Any] | None = None,
    root: Path | str | None = None,
    mode: str = "change_review",
    collab_state: dict[str, Any] | None = None,
    focus_id: str | None = None,
    output_name: str = "plan_model_review.html",
) -> dict[str, Any]:
    """将结构化变更计划与项目模型同源投影为完整的 Archify 视图包。"""
    if isinstance(plan, (Path, str)):
        plan_path = Path(plan).resolve()
        plan_dict = json.loads(plan_path.read_text(encoding="utf-8"))
        if not isinstance(plan_dict, dict):
            raise ModelValidationError("plan file must contain a JSON object")
    elif isinstance(plan, dict):
        plan_dict = plan
    else:
        raise TypeError(f"plan must be dict, Path, or str, got {type(plan).__name__}")

    eff_root = Path(root).resolve() if root is not None else None
    eff_base = base_model
    if eff_base is None and eff_root is not None:
        eff_base = load_model(eff_root, allow_empty=True, validate=False)

    project_name = str(plan_dict.get("project") or plan_dict.get("change") or (eff_root.name if eff_root else "project")).strip()

    if not _is_empty_model(eff_base):
        delta = delta_from_plan(eff_base, plan_dict, root=eff_root)
        return project_views(
            eff_base,
            mode=mode,
            delta=delta,
            collab_state=collab_state,
            focus_id=focus_id,
            root=eff_root,
            output_name=output_name,
        )

    if mode == "change_review":
        seed_model = eff_base if isinstance(eff_base, dict) else empty_model(project_name)
        delta = delta_from_plan(seed_model, plan_dict, root=eff_root)
        return project_views(
            seed_model,
            mode=mode,
            delta=delta,
            collab_state=collab_state,
            focus_id=focus_id,
            root=eff_root,
            output_name=output_name,
        )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp).resolve()
        staged_plan = model_delta._stage_plan_root(tmp_root, plan_dict, eff_root)
        imported = import_from_plan(tmp_root, staged_plan, save=False)
    return project_views(
        imported,
        mode=mode,
        collab_state=collab_state,
        focus_id=focus_id,
        root=eff_root,
        output_name=output_name,
    )


def project_views(
    model_or_root: dict[str, Any] | Path | str,
    *,
    mode: str = "project",
    target_model: dict[str, Any] | None = None,
    delta: dict[str, Any] | None = None,
    collab_state: dict[str, Any] | None = None,
    candidates: dict[str, dict[str, Any]] | None = None,
    drift_report: dict[str, Any] | None = None,
    focus_id: str | None = None,
    root: Path | str | None = None,
    output_name: str = "project.html",
) -> dict[str, Any]:
    """统一投影入口：支持从持久化模型目录或内存模型字典重建全部视图输入与导航索引。"""
    if mode not in VIEW_MODES:
        raise ValueError(f"unsupported view mode: {mode!r}; expected one of {VIEW_MODES}")

    if isinstance(model_or_root, (Path, str)):
        effective_root = Path(model_or_root).resolve()
        model = load_model(effective_root)
    elif isinstance(model_or_root, dict):
        effective_root = Path(root).resolve() if root is not None else None
        model = model_or_root
    else:
        raise TypeError(f"model_or_root must be dict, Path, or str, got {type(model_or_root).__name__}")

    delta_warning = ""
    effective_target = target_model
    rename_map: dict[str, str] | None = None
    if effective_target is None and delta is not None:
        try:
            effective_target, rename_map, _fresh = model_delta._apply_delta_internal(
                model,
                delta,
                root=effective_root,
                strict_base_revision=False,
                validate=True,
            )
        except ModelValidationError as exc:
            delta_warning = f"增量候选未通过完整模型校验，已按草稿态生成差异审阅：{exc}"
            effective_target, rename_map, _fresh = model_delta._apply_delta_internal(
                model,
                delta,
                root=effective_root,
                strict_base_revision=False,
                validate=False,
            )

    model_rev = compute_model_revision(model)
    target_rev = compute_model_revision(effective_target) if isinstance(effective_target, dict) else None
    diff: dict[str, Any] | None = None
    impact: dict[str, Any] | None = None
    diff_summary: dict[str, Any] | None = None
    if isinstance(effective_target, dict):
        diff = diff_models(model, effective_target, rename_map=rename_map)
        impact = compute_impact_closure(model, diff.get("changed_ids") or [], target_model=effective_target)
        diff_summary = copy.deepcopy(diff.get("summary") or {})

    manifest = model.get("manifest") if isinstance(model.get("manifest"), dict) else {}
    project_name = _strip_bad_chars(manifest.get("project") or "") or "项目"
    baseline_state = str(manifest.get("baseline_state") or "unknown")
    unknown_scopes = _unknown_scopes_list(model)

    merged_arch_model = _merge_models_for_arch(model, effective_target, diff) if diff is not None else model
    current_side = "merged" if (mode == "change_review" and diff is not None) else "current"
    architecture_spec = build_architecture_spec(
        merged_arch_model if current_side == "merged" else (effective_target or model),
        title=f"{project_name} · 架构视图",
        output_name="architecture.html",
        diff=diff,
        side=current_side,
        focus_id=focus_id,
        drift_report=drift_report,
    )
    base_architecture_spec = build_architecture_spec(
        model,
        title=f"{project_name} · 基线架构",
        output_name="architecture-base.html",
        diff=diff,
        side="base",
        focus_id=focus_id,
        drift_report=drift_report,
    )
    head_architecture_spec = build_architecture_spec(
        effective_target if isinstance(effective_target, dict) else model,
        title=f"{project_name} · 目标架构",
        output_name="architecture-head.html",
        diff=diff,
        side="head",
        focus_id=focus_id,
        drift_report=drift_report,
    )
    merged_architecture_spec = build_architecture_spec(
        merged_arch_model,
        title=f"{project_name} · 差异合并架构",
        output_name="architecture-merged.html",
        diff=diff,
        side="merged",
        focus_id=focus_id,
        drift_report=drift_report,
    )

    explainer_doc = build_explainer_doc(
        model,
        mode=mode,
        target_model=effective_target,
        delta=delta,
        diff=diff,
        impact=impact,
        collab_state=collab_state,
        candidates=candidates,
        drift_report=drift_report,
        focus_id=focus_id,
        output_name=output_name,
        root=effective_root,
        _architecture_spec=architecture_spec,
        _delta_warning=delta_warning,
    )

    inspected_model = effective_target if effective_target is not None else model
    present_panel_ids = {
        str(p["id"])
        for p in (explainer_doc.get("panels") or [])
        if isinstance(p, dict) and p.get("id")
    }
    layered_index = build_layered_reading_index(
        model,
        target_model=effective_target,
        diff=diff,
        drift_report=drift_report,
        panel_ids=present_panel_ids,
    )
    _enrich_layered_index_from_doc(layered_index, explainer_doc)
    navigation = build_object_navigation(
        inspected_model,
        explainer_doc=explainer_doc,
        architecture_spec=architecture_spec,
        root=effective_root,
        diff=diff,
        drift_report=drift_report,
    )
    navigation["layers"] = copy.deepcopy(layered_index["layers"])
    evidence_summary = _summarize_evidence(inspected_model, drift_report)

    return {
        "schema_version": PROJECTION_SCHEMA_VERSION,
        "mode": mode,
        "model_revision": model_rev,
        "target_revision": target_rev,
        "baseline_state": baseline_state,
        "unknown_scopes": unknown_scopes,
        "explainer_doc": explainer_doc,
        "architecture_spec": architecture_spec,
        "base_architecture_spec": base_architecture_spec,
        "head_architecture_spec": head_architecture_spec,
        "merged_architecture_spec": merged_architecture_spec,
        "navigation": navigation,
        "layered_index": layered_index,
        "evidence_summary": evidence_summary,
        "diff_summary": diff_summary,
        "impact": impact,
        "focus_id": focus_id,
    }


def _collect_strings(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for item in value:
            out.extend(_collect_strings(item))
    elif isinstance(value, dict):
        for k, v in value.items():
            if k == "spec":
                continue
            out.extend(_collect_strings(v))
    return out


_SOURCE_REF_RE = re.compile(r"\(source:([^)]+)\)")


def verify_projectable(model: dict[str, Any], *, root: Path | str | None = None) -> dict[str, Any]:
    """轻量校验模型可完整重建项目视图且零悬空引用，供 model_fold 发布前复核。"""
    errors: list[str] = []
    revision = ""
    panel_count = 0
    component_count = 0
    try:
        proj = project_views(model, mode="project", root=root)
        revision = str(proj.get("model_revision") or "")
        exp = proj.get("explainer_doc") or {}
        arch = proj.get("architecture_spec") or {}
        nav = proj.get("navigation") or {}

        panels = exp.get("panels") or []
        sources = exp.get("sources") or []
        panel_count = len(panels)
        component_count = len(arch.get("components") or [])

        if exp.get("diagram_type") != "explainer" or exp.get("schema_version") != 1:
            errors.append("explainer_doc missing schema_version=1 or diagram_type='explainer'")
        if not str((exp.get("answer") or {}).get("summary") or "").strip():
            errors.append("explainer_doc answer.summary is empty")
        if not panels:
            errors.append("explainer_doc panels is empty")

        src_ids: set[str] = set()
        for src in sources:
            sid = str(src.get("id") or "")
            if not _ARCHIFY_ID_RE.match(sid) or len(sid) > _ARCHIFY_MAX_ID_LEN:
                errors.append(f"invalid source id: {sid!r}")
            if sid in src_ids:
                errors.append(f"duplicate source id: {sid!r}")
            src_ids.add(sid)

        target_ids: set[str] = {"answer"}
        for panel in panels:
            pid = str(panel.get("id") or "")
            if not _ARCHIFY_ID_RE.match(pid) or len(pid) > _ARCHIFY_MAX_ID_LEN:
                errors.append(f"invalid panel id: {pid!r}")
            if pid in target_ids:
                errors.append(f"duplicate panel id: {pid!r}")
            target_ids.add(pid)
            for block in panel.get("blocks") or []:
                bid = str(block.get("id") or "")
                if not _ARCHIFY_ID_RE.match(bid) or len(bid) > _ARCHIFY_MAX_ID_LEN:
                    errors.append(f"invalid block id: {bid!r}")
                if bid in target_ids:
                    errors.append(f"duplicate block id: {bid!r}")
                target_ids.add(bid)

        for panel in panels:
            for block in panel.get("blocks") or []:
                for txt in _collect_strings(block):
                    for ref in _SOURCE_REF_RE.findall(txt):
                        if ref not in src_ids:
                            errors.append(f"dangling source ref: {ref!r} in block {block.get('id')}")
                if block.get("type") == "diagram":
                    spec_nodes = _extract_diagram_node_ids(block.get("spec") or {})
                    for nid, sid in (block.get("nodeSources") or {}).items():
                        if nid not in spec_nodes:
                            errors.append(f"nodeSources references missing node: {nid!r}")
                        if sid not in src_ids:
                            errors.append(f"nodeSources references missing source: {sid!r}")
                    for nid, bid in (block.get("nodeBlocks") or {}).items():
                        if nid not in spec_nodes:
                            errors.append(f"nodeBlocks references missing node: {nid!r}")
                        if bid not in target_ids:
                            errors.append(f"nodeBlocks references missing block: {bid!r}")

        if arch.get("diagram_type") != "architecture" or arch.get("schema_version") != 1:
            errors.append("architecture_spec missing schema_version=1 or diagram_type='architecture'")
        if not component_count:
            errors.append("architecture_spec components is empty")
        arch_node_ids = {str(c.get("id")) for c in (arch.get("components") or []) if isinstance(c, dict)}
        for conn in arch.get("connections") or []:
            if conn.get("from") not in arch_node_ids or conn.get("to") not in arch_node_ids:
                errors.append(f"dangling architecture connection: {conn.get('from')} -> {conn.get('to')}")
        for bnd in arch.get("boundaries") or []:
            for wid in bnd.get("wraps") or []:
                if wid not in arch_node_ids:
                    errors.append(f"dangling boundary wrap: {wid!r}")

        nav_objs = nav.get("objects") or {}
        if _iter_scenarios(model) and not (nav.get("roundtrip_chains") or []):
            errors.append("model has scenarios but roundtrip_chains is empty")
        for key_oid in (
            [str(c["id"]) for c in ((model.get("architecture") or {}).get("components") or []) if isinstance(c, dict) and c.get("id")]
            + [str(s["id"]) for s in _iter_scenarios(model)]
            + [str(m["id"]) for m in _iter_mechanisms(model)]
            + [str(d["id"]) for d in (model.get("decisions") or []) if isinstance(d, dict) and d.get("id")]
        ):
            entry = nav_objs.get(key_oid)
            if not entry or not entry.get("panel_ids"):
                errors.append(f"key object missing from navigation: {key_oid!r}")
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")

    return {
        "ok": not errors,
        "errors": errors,
        "revision": revision,
        "panel_count": panel_count,
        "component_count": component_count,
    }


__all__ = [
    "EVIDENCE_LABELS",
    "EVIDENCE_TIER_LABELS",
    "PROJECTION_SCHEMA_VERSION",
    "VIEW_MODES",
    "build_architecture_spec",
    "build_explainer_doc",
    "build_layered_reading_index",
    "build_object_navigation",
    "project_plan_via_model",
    "project_views",
    "safe_archify_id",
    "verify_projectable",
]
