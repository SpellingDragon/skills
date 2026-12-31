#!/usr/bin/env python3
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import model_delta  # noqa: E402
from model_delta import (  # noqa: E402
    CANDIDATES_DIR_REL,
    DELTA_FILENAME,
    DELTA_SCHEMA_VERSION,
    MODEL_DIR_REL,
    SCHEMA_VERSION,
    DeltaConflictError,
    DeltaError,
    ModelValidationError,
    PathEscapeError,
    StaleBaseRevisionError,
    apply_delta,
    audit_model_depth,
    check_base_freshness,
    compare_candidates,
    compute_impact_closure,
    compute_model_revision,
    create_candidate,
    delta_from_plan,
    detect_conflicts,
    detect_drift,
    diff_models,
    empty_model,
    ensure_within_root,
    extract_delta_target_ids,
    import_from_plan,
    index_model,
    init_model,
    load_delta,
    load_model,
    query_model,
    save_delta,
    save_model,
    trace_object,
    validate_model,
)

CHANGE_MODEL_DIR_REL = "model"
COLLAB_SCHEMA_VERSION = 1
CONTRIBUTION_KINDS = ("fact", "hypothesis", "preference", "question", "confirmation")
RESEARCH_STATUSES = ("registered", "in_progress", "collected", "merged", "terminated")
RESEARCH_RESOLUTIONS = ("integrate", "supersede_hypothesis", "narrow_hypothesis", "dismiss_counter_evidence")
ENTRY_MODES = ("single_request", "rough_idea", "full_proposal", "exploration_only")
ENTRY_INTENTS = (
    "project_understanding",
    "symptom_diagnosis",
    "rough_capability",
    "concrete_local_edit",
    "full_proposal_audit",
)
REVIEW_FEEDBACK_ACTIONS = (
    "annotate",
    "request_research",
    "propose_alternative",
    "confirm_target",
    "resolve_tradeoff",
    "select_candidate",
)
FEEDBACK_LIFECYCLE_STATUSES = (
    "open",
    "in_research",
    "addressed_in_delta",
    "resolved",
    "deferred",
    "rejected_with_reason",
)
VERIFIABILITY_LEVELS = ("code_verifiable", "experiment_verifiable", "human_preference_only")

COLLAB_FILENAME = "collaboration.json"
RESEARCH_FILENAME = "research.json"
ALTERNATIVES_FILENAME = "alternatives.json"
DECISIONS_FILENAME = "decisions.json"

_CONTENT_VOLATILE_KEYS = frozenset({
    "updated_at",
    "recorded_at",
    "theme",
    "style",
    "visual_preset",
    "color",
    "layout",
})

_DEFAULT_RESEARCH_BUDGET = {
    "max_steps": 5,
    "max_seconds": 60.0,
    "max_items": 10,
}

_CN_QUESTION_PHRASES = (
    "能不能",
    "是否可以",
    "是否能",
    "是否应该",
    "是否需要",
    "是否支持",
    "可不可以",
    "行不行",
    "好不好",
    "怎么",
    "为什么",
    "为何",
    "要不要",
    "何必",
    "哪一种",
    "哪个更好",
    "选哪个",
    "应该选",
    "还是选",
    "请问",
    "先问一下",
    "我想问",
)

_CN_QUESTION_SUFFIX_RE = re.compile(r"(?:吗|呢|么|否)[。.！!\s]*$")
_CN_SHIFOU_EXCLUDED_RE = re.compile(r"(?:无论|不管|不论)(?:是否|是不是)")
_EN_QUESTION_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:can|could|should|would|may|might|what|why|how|which|when|where)\b"
    r"|(?:is|are)\s+(?:this|that|it|there|we|they)\b"
    r"|(?:do|does|did)\s+(?:we|you|they|i|it|this|that)\b"
    r"|will\s+(?:we|you|it|this|that)\b"
    r"|let's\s+check\s+whether\b"
    r"|wondering\s+if\b"
    r"|quick\s+question\b"
    r"|question\s*:"
    r")",
    re.IGNORECASE,
)


class CollaborationError(ValueError):
    """Base error for collaboration state and workflow violations."""

    def __init__(self, message: str, *, code: str = "collaboration_error", details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


class QuestionCannotConfirmError(CollaborationError):
    """Raised when a question or interrogative utterance is used as confirmation."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="question_cannot_confirm", details=details)


class ResearchBudgetExceededError(CollaborationError):
    """Raised when a research task consumes beyond its configured budget."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="research_budget_exceeded", details=details)


class UnmergedResearchError(CollaborationError):
    """Raised when an operation attempts to bypass unmerged collected research."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="unmerged_research", details=details)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _strip_content_volatile(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_content_volatile(v)
            for k, v in sorted(value.items())
            if k not in _CONTENT_VOLATILE_KEYS
        }
    if isinstance(value, list):
        return [_strip_content_volatile(item) for item in value]
    return value


def compute_content_sha256(content: Any) -> str:
    """Compute a stable SHA-256 over semantic content, ignoring timestamps and visual styling."""
    cleaned = _strip_content_volatile(content)
    encoded = _canonical_json(cleaned).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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


def _require_non_empty_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CollaborationError(f"{field} must be a non-empty string", code=f"invalid_{field}")
    # Preserve raw text verbatim without stripping.
    return value


def _next_id(items: list[dict[str, Any]], key: str, prefix: str) -> str:
    max_num = 0
    pat = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    for item in items:
        if not isinstance(item, dict):
            continue
        raw = str(item.get(key) or "")
        match = pat.match(raw)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"{prefix}-{max_num + 1:04d}"


def _normalize_target_ids(target_ids: list[str] | None) -> list[str]:
    if target_ids is None:
        return []
    if not isinstance(target_ids, list):
        raise CollaborationError("target_ids must be a list of strings", code="invalid_target_ids")
    out: list[str] = []
    seen: set[str] = set()
    for raw in target_ids:
        tid = str(raw or "").strip()
        if not tid:
            continue
        if tid not in seen:
            seen.add(tid)
            out.append(tid)
    return out


def _normalize_dep_versions(dependency_versions: dict[str, str] | None) -> dict[str, str]:
    if dependency_versions is None:
        return {}
    if not isinstance(dependency_versions, dict):
        raise CollaborationError("dependency_versions must be a dict", code="invalid_dependency_versions")
    return {str(k): str(v) for k, v in sorted(dependency_versions.items())}


def is_question_utterance(raw_quote: str) -> bool:
    """Return True when raw_quote reads as an unresolved question rather than a commitment."""
    if not isinstance(raw_quote, str):
        return False
    text = raw_quote.strip()
    if not text:
        return False
    if "?" in text or "？" in text:
        return True
    for phrase in _CN_QUESTION_PHRASES:
        if phrase in text:
            return True
    scrubbed = _CN_SHIFOU_EXCLUDED_RE.sub("", text)
    if "是否" in scrubbed or "是不是" in scrubbed:
        return True
    if _CN_QUESTION_SUFFIX_RE.search(text):
        return True
    if _EN_QUESTION_PREFIX_RE.match(text):
        return True
    return False


def _assert_not_question_confirmation(
    state: dict[str, Any],
    *,
    raw_quote: str,
    content: Any = None,
    entry_kind: str | None = None,
    metadata: dict[str, Any] | None = None,
    context: str = "confirmation",
) -> None:
    if entry_kind == "question":
        raise QuestionCannotConfirmError(
            f"question entry cannot be recorded as {context}",
            details={"entry_kind": entry_kind, "raw_quote": raw_quote},
        )
    if isinstance(content, dict) and content.get("kind") == "question":
        raise QuestionCannotConfirmError(
            f"question content cannot be recorded as {context}",
            details={"raw_quote": raw_quote},
        )
    if isinstance(metadata, dict):
        for k in ("entry_kind", "from_kind", "origin_kind", "source_entry_kind"):
            if metadata.get(k) == "question":
                raise QuestionCannotConfirmError(
                    f"contribution originating from a question ({k}) cannot confirm",
                    details={"field": k, "raw_quote": raw_quote},
                )
        src_id = metadata.get("source_contribution_id")
        if src_id:
            for item in state.get("contributions") or []:
                if isinstance(item, dict) and item.get("contribution_id") == src_id and item.get("kind") == "question":
                    raise QuestionCannotConfirmError(
                        f"question contribution '{src_id}' cannot be promoted into {context}",
                        details={"source_contribution_id": src_id, "raw_quote": raw_quote},
                    )
    if is_question_utterance(raw_quote):
        raise QuestionCannotConfirmError(
            f"interrogative utterance cannot be treated as {context}: {raw_quote}",
            details={"raw_quote": raw_quote},
        )


def _get_research(state: dict[str, Any], research_id: str) -> dict[str, Any]:
    for task in state.get("research") or []:
        if isinstance(task, dict) and task.get("research_id") == research_id:
            return task
    raise CollaborationError(f"research task not found: {research_id}", code="research_not_found")


def _get_tradeoff(state: dict[str, Any], tradeoff_id: str) -> dict[str, Any]:
    for item in state.get("tradeoffs") or []:
        if isinstance(item, dict) and item.get("tradeoff_id") == tradeoff_id:
            return item
    raise CollaborationError(f"tradeoff not found: {tradeoff_id}", code="tradeoff_not_found")


def _is_delta_like(candidate: Any) -> bool:
    if not isinstance(candidate, dict):
        return False
    if "model" in candidate and "diff" in candidate:
        return True
    return isinstance(candidate.get("operations"), list)


def _option_matches(options: list[Any], chosen_option: str) -> bool:
    if not options:
        return True
    for opt in options:
        if isinstance(opt, str) and opt == chosen_option:
            return True
        if isinstance(opt, dict):
            for key in ("id", "option_id", "key", "value", "label"):
                if key in opt and str(opt[key]) == chosen_option:
                    return True
    return False


def init_collaboration(
    base_model: dict[str, Any],
    *,
    change: str = "",
    mode: str = "single_request",
    request_text: str = "",
    contributor: str = "user",
    initial_ideas: list[dict[str, Any]] | None = None,
    candidate_deltas: dict[str, dict[str, Any]] | None = None,
    plan: dict[str, Any] | None = None,
    tradeoffs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a normalized collaboration state from a single request, rough idea, or full proposal."""
    if not isinstance(base_model, dict):
        raise CollaborationError("base_model must be a dict", code="invalid_base_model")
    if mode not in ENTRY_MODES:
        raise CollaborationError(
            f"unsupported collaboration mode {mode!r}; expected one of {ENTRY_MODES}",
            code="invalid_mode",
        )
    _require_non_empty_str(contributor, "contributor")

    base_rev = compute_model_revision(base_model)
    change_name = str(change or (plan.get("change") if isinstance(plan, dict) else "") or "")
    alternatives = copy.deepcopy(candidate_deltas) if isinstance(candidate_deltas, dict) else {}

    manifest = base_model.get("manifest") if isinstance(base_model.get("manifest"), dict) else {}
    decisions_with_guards: list[dict[str, Any]] = []
    for dec in base_model.get("decisions") or []:
        if not isinstance(dec, dict) or not dec.get("id"):
            continue
        inv_if = dec.get("invalidated_if") or []
        is_high = bool(dec.get("high_risk"))
        if inv_if or is_high:
            decisions_with_guards.append({
                "id": str(dec["id"]),
                "title": str(dec.get("title") or ""),
                "invalidated_if": copy.deepcopy(inv_if) if isinstance(inv_if, list) else [inv_if],
                "high_risk": is_high,
            })
    unexec_cmd_ids: list[str] = []
    for ev in base_model.get("evidence") or []:
        if not isinstance(ev, dict) or not ev.get("id"):
            continue
        vk = str(ev.get("verification_kind") or "")
        ev_type = str(ev.get("evidence_type") or "")
        ev_status = str(ev.get("status") or "")
        if vk == "command_declared" or (ev_type in ("command", "test") and ev_status != "verified"):
            unexec_cmd_ids.append(str(ev["id"]))
    untested_must_ids: list[str] = []
    if callable(audit_model_depth):
        depth_report = audit_model_depth(base_model)
        untested_must_ids = list(depth_report.get("untested_must_constraint_ids") or [])

    inherited_context: dict[str, Any] = {
        "baseline_state": str(manifest.get("baseline_state") or "empty"),
        "unknown_scopes": copy.deepcopy(manifest.get("unknown_scopes") or []),
        "decisions_with_invalidation_guards": decisions_with_guards,
        "unexecuted_command_evidence_ids": sorted(set(unexec_cmd_ids)),
        "untested_must_constraint_ids": sorted(set(untested_must_ids)),
    }

    state: dict[str, Any] = {
        "schema_version": COLLAB_SCHEMA_VERSION,
        "change": change_name,
        "mode": mode,
        "base_revision": base_rev,
        "round": 1,
        "contributions": [],
        "confirmations": [],
        "research": [],
        "tradeoffs": [],
        "selected_candidate": None,
        "alternatives": alternatives,
        "independent_tasks": [],
        "review_feedback": [],
        "inherited_context": inherited_context,
        "updated_at": _utc_now(),
    }

    if isinstance(plan, dict):
        state["plan_summary"] = {
            "change": str(plan.get("change") or ""),
            "why": str(plan.get("why") or ""),
            "domain_ids": [
                str(d.get("id"))
                for d in (plan.get("domains") or [])
                if isinstance(d, dict) and d.get("id")
            ],
        }

    if request_text:
        if not isinstance(request_text, str):
            raise CollaborationError("request_text must be a string", code="invalid_request_text")
        if is_question_utterance(request_text) or mode == "exploration_only":
            req_kind = "question"
        elif mode == "single_request":
            req_kind = "preference"
        elif mode == "rough_idea":
            req_kind = "hypothesis"
        else:
            req_kind = "fact"
        record_contribution(
            state,
            kind=req_kind,
            content={"mode": mode, "text": request_text},
            raw_quote=request_text,
            contributor=contributor,
            source_kind="human",
            metadata={"entry_point": mode},
        )

    if initial_ideas is not None:
        if not isinstance(initial_ideas, list):
            raise CollaborationError("initial_ideas must be a list of dicts", code="invalid_initial_ideas")
        for idea in initial_ideas:
            if not isinstance(idea, dict):
                raise CollaborationError("each initial idea must be a dict", code="invalid_initial_ideas")
            idea_kind = str(idea.get("kind") or "hypothesis")
            if idea_kind not in CONTRIBUTION_KINDS:
                raise CollaborationError(
                    f"invalid idea kind {idea_kind!r}; expected one of {CONTRIBUTION_KINDS}",
                    code="invalid_contribution_kind",
                )
            idea_contributor = str(idea.get("contributor") or contributor)
            idea_content = idea.get("content") if "content" in idea else copy.deepcopy(idea)
            raw_quote = idea.get("raw_quote")
            if raw_quote is None:
                raw_quote = idea_content if isinstance(idea_content, str) else _canonical_json(idea_content)
            record_contribution(
                state,
                kind=idea_kind,
                content=idea_content,
                raw_quote=str(raw_quote),
                contributor=idea_contributor,
                source_kind=str(idea.get("source_kind") or "human"),
                target_ids=idea.get("target_ids"),
                dependency_versions=idea.get("dependency_versions"),
                metadata=idea.get("metadata"),
            )

    if tradeoffs is not None:
        if not isinstance(tradeoffs, list):
            raise CollaborationError("tradeoffs must be a list of dicts", code="invalid_tradeoffs")
        for td in tradeoffs:
            if not isinstance(td, dict):
                raise CollaborationError("each tradeoff must be a dict", code="invalid_tradeoffs")
            register_tradeoff(
                state,
                tradeoff_id=str(td["tradeoff_id"]),
                title=str(td["title"]),
                background=str(td.get("background") or td["title"]),
                options=list(td.get("options") or []),
                recommendation=str(td.get("recommendation") or ""),
                blocking=bool(td.get("blocking", True)),
                target_ids=td.get("target_ids"),
                candidate_ids=td.get("candidate_ids"),
            )

    if mode == "full_proposal" and len(alternatives) == 1:
        only_cid = next(iter(alternatives.keys()))
        only_cand = alternatives[only_cid]
        fresh = True
        if isinstance(only_cand, dict) and only_cand.get("base_revision"):
            fresh = check_base_freshness(base_model, only_cand)["fresh"]
        has_open_blocking = any(
            td.get("status") == "open" and td.get("blocking", True)
            for td in state["tradeoffs"]
        )
        if fresh and not has_open_blocking:
            state["selected_candidate"] = only_cid

    return state


bootstrap_collaboration = init_collaboration


def record_contribution(
    state: dict[str, Any],
    *,
    kind: str,
    content: Any,
    raw_quote: str,
    contributor: str,
    source_kind: str = "human",
    target_ids: list[str] | None = None,
    dependency_versions: dict[str, str] | None = None,
    metadata: dict[str, Any] | None = None,
    critical: bool = False,
    verified_by_evidence_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Record a typed contribution while preserving raw quote and contributor verbatim."""
    if not isinstance(state, dict):
        raise CollaborationError("state must be a dict", code="invalid_state")
    if kind not in CONTRIBUTION_KINDS:
        raise CollaborationError(
            f"invalid contribution kind {kind!r}; expected one of {CONTRIBUTION_KINDS}",
            code="invalid_contribution_kind",
        )
    raw_contributor = _require_non_empty_str(contributor, "contributor")
    quote_verbatim = _require_non_empty_str(raw_quote, "raw_quote")
    norm_targets = _normalize_target_ids(target_ids)
    norm_deps = _normalize_dep_versions(dependency_versions)
    meta = copy.deepcopy(metadata) if isinstance(metadata, dict) else {}

    if kind == "confirmation":
        if not norm_targets:
            raise CollaborationError(
                "confirmation contribution requires non-empty target_ids",
                code="missing_target_ids",
            )
        _assert_not_question_confirmation(
            state,
            raw_quote=quote_verbatim,
            content=content,
            entry_kind=kind,
            metadata=meta,
            context="confirmation",
        )

    contributions = state.setdefault("contributions", [])
    contrib_id = _next_id(contributions, "contribution_id", "contrib")
    entry: dict[str, Any] = {
        "contribution_id": contrib_id,
        "kind": kind,
        "content": copy.deepcopy(content),
        "raw_quote": quote_verbatim,
        "contributor": raw_contributor,
        "source_kind": str(source_kind or "human"),
        "target_ids": norm_targets,
        "dependency_versions": norm_deps,
        "metadata": meta,
        "round": int(state.get("round", 1)),
        "recorded_at": _utc_now(),
        "status": "active",
    }
    if kind == "hypothesis":
        entry["critical"] = bool(critical or meta.get("critical", False))
        raw_verified = (
            verified_by_evidence_ids
            if verified_by_evidence_ids is not None
            else meta.get("verified_by_evidence_ids")
        )
        entry["verified_by_evidence_ids"] = _normalize_target_ids(raw_verified) if raw_verified is not None else []
    contributions.append(entry)
    state["updated_at"] = entry["recorded_at"]
    return copy.deepcopy(entry)


def confirm_target(
    state: dict[str, Any],
    *,
    target_id: str,
    content: Any,
    dependency_versions: dict[str, str] | None = None,
    contributor: str,
    raw_quote: str,
    source_kind: str = "human",
    entry_kind: str = "confirmation",
    candidate_id: str = "",
) -> dict[str, Any]:
    """Bind a local confirmation to (candidate_id, target_id), semantic content SHA-256, and dependency versions."""
    if not isinstance(state, dict):
        raise CollaborationError("state must be a dict", code="invalid_state")
    norm_target = _require_non_empty_str(target_id, "target_id").strip()
    raw_contributor = _require_non_empty_str(contributor, "contributor")
    quote_verbatim = _require_non_empty_str(raw_quote, "raw_quote")
    candidate_scope = str(candidate_id or "").strip()

    _assert_not_question_confirmation(
        state,
        raw_quote=quote_verbatim,
        content=content,
        entry_kind=entry_kind,
        context="confirmation",
    )
    if entry_kind != "confirmation":
        raise CollaborationError(
            f"only confirmation entries can confirm targets, got {entry_kind!r}",
            code="invalid_confirmation_kind",
        )

    dep_versions = _normalize_dep_versions(dependency_versions)
    content_sha = compute_content_sha256(content)

    contrib_meta: dict[str, Any] = {"entry_kind": entry_kind, "content_sha256": content_sha}
    if candidate_scope:
        contrib_meta["review_candidate_id"] = candidate_scope
    contrib = record_contribution(
        state,
        kind="confirmation",
        content=content,
        raw_quote=quote_verbatim,
        contributor=raw_contributor,
        source_kind=source_kind,
        target_ids=[norm_target],
        dependency_versions=dep_versions,
        metadata=contrib_meta,
    )

    confirmations = state.setdefault("confirmations", [])
    for prev in confirmations:
        if (
            isinstance(prev, dict)
            and prev.get("target_id") == norm_target
            and str(prev.get("review_candidate_id") or "").strip() == candidate_scope
            and prev.get("status") == "valid"
        ):
            prev["status"] = "superseded"

    conf_id = _next_id(confirmations, "confirmation_id", "conf")
    now = _utc_now()
    record: dict[str, Any] = {
        "confirmation_id": conf_id,
        "target_id": norm_target,
        "review_candidate_id": candidate_scope,
        "content_sha256": content_sha,
        "dependency_versions": dep_versions,
        "base_revision": str(state.get("base_revision") or ""),
        "contributor": raw_contributor,
        "raw_quote": quote_verbatim,
        "source_kind": str(source_kind or "human"),
        "recorded_at": now,
        "status": "valid",
        "contribution_id": contrib["contribution_id"],
        "round": int(state.get("round", 1)),
    }
    confirmations.append(record)
    state["updated_at"] = now
    return copy.deepcopy(record)


def evaluate_confirmations(
    state: dict[str, Any],
    current_contents: dict[str, Any],
    current_dep_versions: dict[str, str] | None = None,
    *,
    active_candidate_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate freshness of local confirmations scoped by (review_candidate_id, target_id)."""
    latest_by_composite: dict[tuple[str, str], dict[str, Any]] = {}
    for item in state.get("confirmations") or []:
        if not isinstance(item, dict):
            continue
        if item.get("status") == "superseded":
            continue
        tid = str(item.get("target_id") or "")
        if not tid:
            continue
        cand_scope = str(item.get("review_candidate_id") or "").strip()
        latest_by_composite[(cand_scope, tid)] = item

    active_cid: str | None = None
    if active_candidate_id is not None:
        active_cid = str(active_candidate_id).strip()
        scoped_keys: dict[tuple[str, str], dict[str, Any]] = {}
        # Collect generic ("") and active_cid scopes; active_cid overrides "" for the same target_id.
        all_tids = sorted({tid for (_cs, tid) in latest_by_composite.keys()})
        for tid in all_tids:
            if active_cid and (active_cid, tid) in latest_by_composite:
                scoped_keys[(active_cid, tid)] = latest_by_composite[(active_cid, tid)]
            elif ("", tid) in latest_by_composite:
                scoped_keys[("", tid)] = latest_by_composite[("", tid)]
        eval_map = scoped_keys
    else:
        eval_map = latest_by_composite

    contents_map = current_contents if isinstance(current_contents, dict) else {}
    deps_map = current_dep_versions if isinstance(current_dep_versions, dict) else None

    valid_list: list[dict[str, Any]] = []
    stale_list: list[dict[str, Any]] = []
    stale_content_list: list[dict[str, Any]] = []
    stale_dependency_list: list[dict[str, Any]] = []
    by_target: dict[str, dict[str, Any]] = {}
    by_composite_key: dict[str, dict[str, Any]] = {}

    for cand_scope, tid in sorted(eval_map.keys()):
        conf = eval_map[(cand_scope, tid)]
        expected_sha = str(conf.get("content_sha256") or "")
        actual_sha = expected_sha
        content_changed = False
        if (cand_scope, tid) in contents_map:
            actual_sha = compute_content_sha256(contents_map[(cand_scope, tid)])
            if actual_sha != expected_sha:
                content_changed = True
        elif tid in contents_map:
            actual_sha = compute_content_sha256(contents_map[tid])
            if actual_sha != expected_sha:
                content_changed = True

        changed_deps: dict[str, dict[str, str]] = {}
        dep_versions = conf.get("dependency_versions") or {}
        if deps_map is not None and isinstance(dep_versions, dict):
            for dep_key, exp_ver in sorted(dep_versions.items()):
                if dep_key in deps_map:
                    act_val = deps_map[dep_key]
                    act_str = "" if act_val is None else str(act_val)
                    if act_val is None or act_str != str(exp_ver):
                        changed_deps[dep_key] = {
                            "expected": str(exp_ver),
                            "actual": "<deleted>" if act_val is None else act_str,
                        }

        dep_changed = bool(changed_deps)
        challenged = bool(conf.get("challenged_by_counter_evidence", False))
        reasons: list[str] = []
        if content_changed:
            reasons.append("content")
        if dep_changed:
            reasons.append("dependency")
        if challenged:
            reasons.append("counter_evidence")

        if content_changed and dep_changed:
            eval_status = "stale_content_and_dependency"
        elif content_changed:
            eval_status = "stale_content"
        elif dep_changed:
            eval_status = "stale_dependency"
        elif challenged:
            eval_status = "challenged"
        else:
            eval_status = "valid"

        entry: dict[str, Any] = {
            "confirmation_id": conf.get("confirmation_id", ""),
            "target_id": tid,
            "review_candidate_id": cand_scope,
            "status": eval_status,
            "reasons": reasons,
            "expected_content_sha256": expected_sha,
            "actual_content_sha256": actual_sha,
            "changed_dependencies": changed_deps,
            "contributor": conf.get("contributor", ""),
            "raw_quote": conf.get("raw_quote", ""),
            "base_revision": conf.get("base_revision", ""),
            "challenged_by_counter_evidence": bool(conf.get("challenged_by_counter_evidence", False)),
        }
        by_composite_key[f"{cand_scope}::{tid}"] = entry
        by_target[tid] = entry
        if eval_status == "valid":
            valid_list.append(entry)
        else:
            stale_list.append(entry)
            if content_changed:
                stale_content_list.append(entry)
            if dep_changed:
                stale_dependency_list.append(entry)

    return {
        "valid": valid_list,
        "stale": stale_list,
        "stale_content": stale_content_list,
        "stale_dependency": stale_dependency_list,
        "by_target": by_target,
        "by_composite_key": by_composite_key,
        "all_valid": len(stale_list) == 0,
    }


def register_research(
    state: dict[str, Any],
    *,
    topic: str,
    question: str,
    target_ids: list[str] | None = None,
    hypothesis_ids: list[str] | None = None,
    budget: dict[str, Any] | None = None,
    owner: str = "agent",
    counter_hypothesis: str = "",
    independent: bool = True,
    blocks_decision_ids: list[str] | None = None,
    allow_duplicate: bool = False,
) -> dict[str, Any]:
    """Register a research task in the 'registered' stage without conflating it with collection or merge."""
    norm_topic = _require_non_empty_str(topic, "topic")
    norm_question = _require_non_empty_str(question, "question")
    norm_owner = _require_non_empty_str(owner, "owner")
    norm_targets = _normalize_target_ids(target_ids)
    norm_hyp_ids = _normalize_target_ids(hypothesis_ids)

    raw_budget = dict(_DEFAULT_RESEARCH_BUDGET)
    if budget is not None:
        if not isinstance(budget, dict):
            raise CollaborationError("budget must be a dict", code="invalid_budget")
        for key in ("max_steps", "max_seconds", "max_items"):
            if key in budget:
                val = budget[key]
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
                    raise CollaborationError(f"budget.{key} must be a non-negative number", code="invalid_budget")
                raw_budget[key] = int(val) if key in ("max_steps", "max_items") else float(val)

    tasks = state.setdefault("research", [])
    if not allow_duplicate:
        dedup_key = (tuple(sorted(norm_targets)), norm_question.strip().lower())
        for existing in tasks:
            if not isinstance(existing, dict):
                continue
            if existing.get("status") in ("terminated", "merged"):
                continue
            ex_targets = tuple(sorted(_normalize_target_ids(existing.get("target_ids") or [])))
            ex_question = str(existing.get("question") or "").strip().lower()
            if (ex_targets, ex_question) == dedup_key:
                raise CollaborationError(
                    f"duplicate active research task matches '{existing.get('research_id')}'",
                    code="duplicate_research_task",
                    details={"existing_research_id": existing.get("research_id")},
                )

    rid = _next_id(tasks, "research_id", "res")
    now = _utc_now()
    task: dict[str, Any] = {
        "research_id": rid,
        "topic": norm_topic,
        "question": norm_question,
        "target_ids": norm_targets,
        "hypothesis_ids": norm_hyp_ids,
        "owner": norm_owner,
        "counter_hypothesis": str(counter_hypothesis or ""),
        "independent": bool(independent),
        "blocks_decision_ids": _normalize_target_ids(blocks_decision_ids),
        "status": "registered",
        "budget": {
            "max_steps": int(raw_budget["max_steps"]),
            "max_seconds": float(raw_budget["max_seconds"]),
            "max_items": int(raw_budget["max_items"]),
            "spent_steps": 0,
            "spent_seconds": 0.0,
            "spent_items": 0,
        },
        "budget_exceeded": False,
        "budget_extensions": [],
        "unscoped_refutation": False,
        "counter_evidence": [],
        "findings": [],
        "conclusion": "",
        "evidence_refs": [],
        "merged": False,
        "late_arrival": False,
        "pending_merge": False,
        "registered_round": int(state.get("round", 1)),
        "collected_round": None,
        "merged_round": None,
        "merge_record": None,
        "termination_record": None,
        "created_at": now,
        "updated_at": now,
    }
    tasks.append(task)
    state["updated_at"] = now
    return copy.deepcopy(task)


def consume_research_budget(
    state: dict[str, Any],
    research_id: str,
    *,
    steps: int = 1,
    seconds: float = 0.0,
    items: int = 0,
) -> dict[str, Any]:
    """Consume budget on an active research task and raise if any budget ceiling is exceeded."""
    task = _get_research(state, research_id)
    if task["status"] not in ("registered", "in_progress"):
        raise CollaborationError(
            f"cannot consume budget for research '{research_id}' in status '{task['status']}'",
            code="invalid_research_transition",
        )
    for name, val in (("steps", steps), ("seconds", seconds), ("items", items)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
            raise CollaborationError(f"{name} must be a non-negative number", code="invalid_budget_delta")

    budget = task["budget"]
    budget["spent_steps"] = int(budget["spent_steps"]) + int(steps)
    budget["spent_seconds"] = float(budget["spent_seconds"]) + float(seconds)
    budget["spent_items"] = int(budget["spent_items"]) + int(items)
    task["status"] = "in_progress"
    now = _utc_now()
    task["updated_at"] = now
    state["updated_at"] = now

    exceeded_dims: list[str] = []
    if budget["spent_steps"] > budget["max_steps"]:
        exceeded_dims.append(f"steps ({budget['spent_steps']}/{budget['max_steps']})")
    if budget["spent_seconds"] > budget["max_seconds"]:
        exceeded_dims.append(f"seconds ({budget['spent_seconds']}/{budget['max_seconds']})")
    if budget["spent_items"] > budget["max_items"]:
        exceeded_dims.append(f"items ({budget['spent_items']}/{budget['max_items']})")

    if exceeded_dims:
        task["budget_exceeded"] = True
        raise ResearchBudgetExceededError(
            f"research '{research_id}' exceeded budget: {', '.join(exceeded_dims)}",
            details={"research_id": research_id, "exceeded": exceeded_dims, "budget": copy.deepcopy(budget)},
        )
    return copy.deepcopy(task)


def extend_research_budget(
    state: dict[str, Any],
    research_id: str,
    *,
    add_steps: int = 0,
    add_seconds: float = 0.0,
    add_tokens: int = 0,
    reason: str = "",
    contributor: str = "omega",
) -> dict[str, Any]:
    """Extend budget ceilings on an open high-value research task with an audit trail."""
    task = _get_research(state, research_id)
    if task["status"] in ("merged", "terminated"):
        raise CollaborationError(
            f"cannot extend budget for research '{research_id}' in status '{task['status']}'",
            code="invalid_research_transition",
        )
    if not isinstance(reason, str) or not reason.strip():
        raise CollaborationError("budget extension requires a non-empty reason", code="missing_extension_reason")
    norm_contributor = _require_non_empty_str(contributor, "contributor")
    for name, val in (("add_steps", add_steps), ("add_seconds", add_seconds), ("add_tokens", add_tokens)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
            raise CollaborationError(f"{name} must be a non-negative finite number", code="invalid_budget_delta")

    budget = task.setdefault("budget", dict(_DEFAULT_RESEARCH_BUDGET, spent_steps=0, spent_seconds=0.0, spent_items=0))
    budget["max_steps"] = int(budget.get("max_steps", 0)) + int(add_steps)
    budget["max_seconds"] = float(budget.get("max_seconds", 0.0)) + float(add_seconds)
    if int(add_tokens) > 0 or "max_tokens" in budget:
        budget["max_tokens"] = int(budget.get("max_tokens", 0)) + int(add_tokens)

    still_exceeded = (
        int(budget.get("spent_steps", 0)) > int(budget.get("max_steps", 0))
        or float(budget.get("spent_seconds", 0.0)) > float(budget.get("max_seconds", 0.0))
        or int(budget.get("spent_items", 0)) > int(budget.get("max_items", 0))
        or (
            "max_tokens" in budget
            and int(budget.get("spent_tokens", 0)) > int(budget.get("max_tokens", 0))
        )
    )
    task["budget_exceeded"] = still_exceeded

    now = _utc_now()
    task.setdefault("budget_extensions", []).append({
        "add_steps": int(add_steps),
        "add_seconds": float(add_seconds),
        "add_tokens": int(add_tokens),
        "reason": reason,
        "contributor": norm_contributor,
        "extended_at": now,
    })
    task["updated_at"] = now
    state["updated_at"] = now
    return copy.deepcopy(task)


def _validate_refutation_scope(
    state: dict[str, Any],
    *,
    explicit_hyp_ids: list[str] | set[str],
    affected_targets: list[str] | set[str],
    require_target_match: bool = False,
) -> None:
    """Validate refutation binding targets before mutating state."""
    hyps_ordered = sorted({str(hid).strip() for hid in explicit_hyp_ids if str(hid).strip()})
    targets_ordered = sorted({str(tid).strip() for tid in affected_targets if str(tid).strip()})

    if hyps_ordered:
        contrib_by_id: dict[str, dict[str, Any]] = {}
        for contrib in state.get("contributions") or []:
            if isinstance(contrib, dict):
                cid = str(contrib.get("contribution_id") or "").strip()
                if cid:
                    contrib_by_id[cid] = contrib
        invalid: list[dict[str, str]] = []
        for hid in hyps_ordered:
            contrib = contrib_by_id.get(hid)
            if contrib is None:
                invalid.append({"id": hid, "reason": "missing"})
            elif contrib.get("kind") != "hypothesis":
                invalid.append({"id": hid, "reason": f"not_hypothesis:{contrib.get('kind')}"})
            elif contrib.get("status") == "superseded":
                invalid.append({"id": hid, "reason": "superseded"})
        if invalid:
            detail = ", ".join(f"{item['id']} ({item['reason']})" for item in invalid)
            raise CollaborationError(
                f"invalid refutation hypothesis scope: {detail}",
                code="invalid_refutation_scope",
                details={"invalid_hypothesis_ids": invalid},
            )
    elif require_target_match and targets_ordered:
        target_set = set(targets_ordered)
        matched_hyp = any(
            isinstance(c, dict)
            and c.get("kind") == "hypothesis"
            and c.get("status") != "superseded"
            and bool(set(c.get("target_ids") or []) & target_set)
            for c in (state.get("contributions") or [])
        )
        matched_conf = any(
            isinstance(cf, dict)
            and cf.get("status") == "valid"
            and str(cf.get("target_id") or "") in target_set
            for cf in (state.get("confirmations") or [])
        )
        if not matched_hyp and not matched_conf:
            raise CollaborationError(
                f"refutation target_ids match no active hypothesis or valid confirmation: {', '.join(targets_ordered)}",
                code="invalid_refutation_scope",
                details={"unmatched_target_ids": targets_ordered},
            )


def _apply_refutation_scope(
    state: dict[str, Any],
    *,
    research_id: str,
    ce_id: str,
    explicit_hyp_ids: set[str],
    affected_targets: set[str],
) -> None:
    for contrib in state.get("contributions") or []:
        if not isinstance(contrib, dict) or contrib.get("kind") != "hypothesis":
            continue
        if contrib.get("status") == "superseded":
            continue
        cid = str(contrib.get("contribution_id") or "")
        if explicit_hyp_ids:
            matched = cid in explicit_hyp_ids
        else:
            ctargets = set(contrib.get("target_ids") or [])
            matched = bool(affected_targets and (ctargets & affected_targets))
        if matched:
            contrib["challenged_by_counter_evidence"] = True
            ids = contrib.setdefault("challenge_evidence_ids", [])
            if ce_id not in ids:
                ids.append(ce_id)
            rids = contrib.setdefault("challenge_research_ids", [])
            if research_id not in rids:
                rids.append(research_id)
    if affected_targets:
        for conf in state.get("confirmations") or []:
            if not isinstance(conf, dict) or conf.get("status") != "valid":
                continue
            if conf.get("target_id") in affected_targets:
                conf["challenged_by_counter_evidence"] = True
                ids = conf.setdefault("challenge_evidence_ids", [])
                if ce_id not in ids:
                    ids.append(ce_id)
                rids = conf.setdefault("challenge_research_ids", [])
                if research_id not in rids:
                    rids.append(research_id)


def record_counter_evidence(
    state: dict[str, Any],
    research_id: str,
    *,
    claim: str,
    evidence: Any,
    refutes_hypothesis: bool = True,
    contributor: str = "agent",
    raw_quote: str = "",
    target_ids: list[str] | None = None,
    hypothesis_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Attach counter-evidence with exact scoping; unscoped refutations are quarantined until explicitly bound."""
    task = _get_research(state, research_id)
    if task["status"] == "terminated":
        raise CollaborationError(
            f"cannot attach counter-evidence to terminated research '{research_id}'",
            code="invalid_research_transition",
        )
    norm_claim = _require_non_empty_str(claim, "claim")
    norm_contributor = _require_non_empty_str(contributor, "contributor")
    norm_targets = _normalize_target_ids(target_ids)
    norm_hyp_ids = _normalize_target_ids(hypothesis_ids)

    explicit_hyp_ids: set[str] = set()
    affected_targets: set[str] = set()
    if refutes_hypothesis:
        explicit_hyp_ids = set(norm_hyp_ids) | set(task.get("hypothesis_ids") or [])
        affected_targets = set(norm_targets) | set(task.get("target_ids") or [])
        if explicit_hyp_ids:
            _validate_refutation_scope(
                state,
                explicit_hyp_ids=explicit_hyp_ids,
                affected_targets=affected_targets,
                require_target_match=False,
            )

    ce_list = task.setdefault("counter_evidence", [])
    ce_id = _next_id(ce_list, "counter_evidence_id", f"{research_id}-ce")
    now = _utc_now()
    entry: dict[str, Any] = {
        "counter_evidence_id": ce_id,
        "research_id": research_id,
        "claim": norm_claim,
        "evidence": copy.deepcopy(evidence),
        "refutes_hypothesis": bool(refutes_hypothesis),
        "contributor": norm_contributor,
        "raw_quote": raw_quote if isinstance(raw_quote, str) else str(raw_quote),
        "target_ids": norm_targets,
        "hypothesis_ids": norm_hyp_ids,
        "unscoped": False,
        "suggested_hypothesis_ids": [],
        "recorded_at": now,
    }

    if refutes_hypothesis:
        counter_hyp = str(task.get("counter_hypothesis") or "").strip()
        if counter_hyp:
            suggested: list[str] = []
            for contrib in state.get("contributions") or []:
                if not isinstance(contrib, dict) or contrib.get("kind") != "hypothesis":
                    continue
                if counter_hyp in _canonical_json(contrib.get("content")):
                    cid = str(contrib.get("contribution_id") or "")
                    if cid and cid not in suggested:
                        suggested.append(cid)
            entry["suggested_hypothesis_ids"] = suggested

        if not explicit_hyp_ids and not affected_targets:
            entry["unscoped"] = True
            task["unscoped_refutation"] = True
        else:
            _apply_refutation_scope(
                state,
                research_id=research_id,
                ce_id=ce_id,
                explicit_hyp_ids=explicit_hyp_ids,
                affected_targets=affected_targets,
            )

    ce_list.append(entry)
    task["updated_at"] = now
    state["updated_at"] = now
    return copy.deepcopy(entry)


def collect_research(
    state: dict[str, Any],
    research_id: str,
    *,
    findings: list[Any],
    conclusion: str = "",
    evidence_refs: list[str] | None = None,
    arrived_late: bool | None = None,
    contributor: str = "agent",
) -> dict[str, Any]:
    """Collect research findings without merging them; late arrivals always stay pending_merge."""
    task = _get_research(state, research_id)
    if task["status"] not in ("registered", "in_progress"):
        raise CollaborationError(
            f"cannot collect research '{research_id}' in status '{task['status']}'",
            code="invalid_research_transition",
        )
    if not isinstance(findings, list):
        raise CollaborationError("findings must be a list", code="invalid_findings")
    norm_contributor = _require_non_empty_str(contributor, "contributor")

    current_round = int(state.get("round", 1))
    is_late = (
        arrived_late
        if arrived_late is not None
        else (current_round > int(task.get("registered_round", 1)) or bool(state.get("selected_candidate")))
    )

    now = _utc_now()
    task["findings"] = copy.deepcopy(findings)
    task["conclusion"] = str(conclusion or "")
    task["evidence_refs"] = [str(ref) for ref in (evidence_refs or [])]
    task["collector"] = norm_contributor
    task["collected_round"] = current_round
    task["status"] = "collected"
    task["merged"] = False
    task["late_arrival"] = bool(is_late)
    task["pending_merge"] = True
    task["updated_at"] = now
    state["updated_at"] = now
    return copy.deepcopy(task)


def merge_research(
    state: dict[str, Any],
    research_id: str,
    *,
    resolution: str = "integrate",
    target_updates: dict[str, Any] | None = None,
    contributor: str = "agent",
    note: str = "",
    affected_hypothesis_ids: list[str] | None = None,
    affected_target_ids: list[str] | None = None,
    narrowed_content: Any = None,
) -> dict[str, Any]:
    """Explicitly merge a collected research task using one of the four typed resolutions."""
    task = _get_research(state, research_id)
    if task["status"] != "collected":
        raise CollaborationError(
            f"only collected research can be merged; '{research_id}' is '{task['status']}'",
            code="invalid_research_transition",
        )
    norm_resolution = _require_non_empty_str(resolution, "resolution").strip()
    if norm_resolution not in RESEARCH_RESOLUTIONS:
        raise CollaborationError(
            f"unsupported research resolution {norm_resolution!r}; expected one of {RESEARCH_RESOLUTIONS}",
            code="invalid_resolution",
        )
    norm_contributor = _require_non_empty_str(contributor, "contributor")
    norm_aff_hyps = _normalize_target_ids(affected_hypothesis_ids)
    norm_aff_targets = _normalize_target_ids(affected_target_ids)
    note_str = str(note or "")

    ce_items = [ce for ce in (task.get("counter_evidence") or []) if isinstance(ce, dict)]
    has_refuting = any(bool(ce.get("refutes_hypothesis", False)) for ce in ce_items)
    task_ce_ids = {str(ce.get("counter_evidence_id") or "") for ce in ce_items if ce.get("counter_evidence_id")}

    if norm_resolution == "dismiss_counter_evidence" and not note_str.strip():
        raise CollaborationError(
            "dismiss_counter_evidence requires a non-empty note rationale",
            code="dismiss_requires_reason",
        )

    is_unscoped_binding = (
        bool(task.get("unscoped_refutation"))
        and has_refuting
        and norm_resolution != "dismiss_counter_evidence"
    )
    if norm_aff_hyps or (is_unscoped_binding and norm_aff_targets):
        _validate_refutation_scope(
            state,
            explicit_hyp_ids=norm_aff_hyps,
            affected_targets=norm_aff_targets,
            require_target_match=(is_unscoped_binding and not bool(norm_aff_hyps)),
        )

    if task.get("unscoped_refutation") and has_refuting:
        if norm_resolution == "dismiss_counter_evidence":
            task["unscoped_refutation"] = False
        elif norm_aff_hyps or norm_aff_targets:
            for ce in ce_items:
                if ce.get("refutes_hypothesis", False) and ce.get("unscoped"):
                    _apply_refutation_scope(
                        state,
                        research_id=research_id,
                        ce_id=str(ce.get("counter_evidence_id") or ""),
                        explicit_hyp_ids=set(norm_aff_hyps),
                        affected_targets=set(norm_aff_targets),
                    )
            task["hypothesis_ids"] = _normalize_target_ids(list(task.get("hypothesis_ids") or []) + norm_aff_hyps)
            task["target_ids"] = _normalize_target_ids(list(task.get("target_ids") or []) + norm_aff_targets)
            task["unscoped_refutation"] = False
        else:
            raise CollaborationError(
                "unscoped counter-evidence requires explicit affected_hypothesis_ids or affected_target_ids before merge",
                code="unscoped_counter_evidence_requires_targets",
            )

    now = _utc_now()
    superseded_ids: list[str] = []
    narrowed_ids: list[str] = []
    scope_hyps = set(task.get("hypothesis_ids") or []) | set(norm_aff_hyps)
    scope_targets = set(task.get("target_ids") or []) | set(norm_aff_targets)

    if has_refuting and norm_resolution in ("supersede_hypothesis", "narrow_hypothesis"):
        matched_hyps: list[dict[str, Any]] = []
        for contrib in state.get("contributions") or []:
            if not isinstance(contrib, dict) or contrib.get("kind") != "hypothesis":
                continue
            if contrib.get("status") == "superseded" or not contrib.get("challenged_by_counter_evidence"):
                continue
            cid = str(contrib.get("contribution_id") or "")
            by_this = research_id in (contrib.get("challenge_research_ids") or [])
            by_hyp = bool(scope_hyps and cid in scope_hyps)
            by_target = (not scope_hyps) and bool(scope_targets and (set(contrib.get("target_ids") or []) & scope_targets))
            if by_this or by_hyp or by_target:
                matched_hyps.append(contrib)

        for contrib in matched_hyps:
            old_id = str(contrib.get("contribution_id") or "")
            contrib["status"] = "superseded"
            contrib["superseded_by_research"] = research_id
            contrib["challenged_by_counter_evidence"] = False
            superseded_ids.append(old_id)

        if norm_resolution == "narrow_hypothesis":
            for contrib in matched_hyps:
                old_id = str(contrib.get("contribution_id") or "")
                new_content = (
                    copy.deepcopy(narrowed_content)
                    if narrowed_content is not None
                    else (copy.deepcopy(target_updates) if target_updates else {"narrowed_from": old_id})
                )
                narrowed_quote = note_str.strip() or str(task.get("conclusion") or "").strip() or f"Narrowed hypothesis {old_id}"
                new_entry = record_contribution(
                    state,
                    kind="hypothesis",
                    content=new_content,
                    raw_quote=narrowed_quote,
                    contributor=norm_contributor,
                    source_kind="research_merge",
                    target_ids=list(contrib.get("target_ids") or sorted(scope_targets)),
                    metadata={"supersedes_id": old_id, "narrowed_by_research": research_id},
                )
                narrowed_ids.append(new_entry["contribution_id"])

    elif norm_resolution == "dismiss_counter_evidence":
        for group_key in ("contributions", "confirmations"):
            for item in state.get(group_key) or []:
                if not isinstance(item, dict) or not item.get("challenged_by_counter_evidence"):
                    continue
                ev_ids = [eid for eid in (item.get("challenge_evidence_ids") or []) if eid not in task_ce_ids]
                r_ids = [rid for rid in (item.get("challenge_research_ids") or []) if rid != research_id]
                item["challenge_evidence_ids"] = ev_ids
                item["challenge_research_ids"] = r_ids
                if not ev_ids and not r_ids:
                    item["challenged_by_counter_evidence"] = False

    task["status"] = "merged"
    task["merged"] = True
    task["pending_merge"] = False
    task["merged_round"] = int(state.get("round", 1))
    task["merge_record"] = {
        "resolution": norm_resolution,
        "target_updates": copy.deepcopy(target_updates or {}),
        "contributor": norm_contributor,
        "note": note_str,
        "merged_at": now,
        "was_late_arrival": bool(task.get("late_arrival")),
        "counter_evidence_count": len(ce_items),
        "superseded_hypothesis_ids": superseded_ids,
        "narrowed_hypothesis_ids": narrowed_ids,
    }
    task["updated_at"] = now
    state["updated_at"] = now
    return copy.deepcopy(task)


def terminate_research(
    state: dict[str, Any],
    research_id: str,
    *,
    reason: str,
    outcome: str = "terminated",
    contributor: str = "agent",
) -> dict[str, Any]:
    """Explicitly terminate a research task without impersonating a merged result."""
    task = _get_research(state, research_id)
    if task["status"] in ("merged", "terminated"):
        raise CollaborationError(
            f"cannot terminate research '{research_id}' in status '{task['status']}'",
            code="invalid_research_transition",
        )
    norm_reason = _require_non_empty_str(reason, "reason")
    norm_contributor = _require_non_empty_str(contributor, "contributor")

    prior_status = task["status"]
    now = _utc_now()
    task["status"] = "terminated"
    task["merged"] = False
    task["pending_merge"] = False
    task["termination_record"] = {
        "reason": norm_reason,
        "outcome": str(outcome or "terminated"),
        "contributor": norm_contributor,
        "prior_status": prior_status,
        "terminated_at": now,
    }
    task["updated_at"] = now
    state["updated_at"] = now
    return copy.deepcopy(task)


def register_tradeoff(
    state: dict[str, Any],
    *,
    tradeoff_id: str,
    title: str,
    background: str,
    options: list[dict[str, Any]],
    recommendation: str = "",
    blocking: bool = True,
    target_ids: list[str] | None = None,
    candidate_ids: list[str] | None = None,
    verifiability: str = "human_preference_only",
    self_resolvable_check: dict[str, Any] | str | None = None,
) -> dict[str, Any]:
    """Register a decision tradeoff, blocking lazy human prompts for code-verifiable questions."""
    tid = _require_non_empty_str(tradeoff_id, "tradeoff_id").strip()
    norm_title = _require_non_empty_str(title, "title")
    norm_bg = _require_non_empty_str(background, "background")
    if not isinstance(options, list):
        raise CollaborationError("options must be a list", code="invalid_options")
    norm_verifiability = _require_non_empty_str(verifiability, "verifiability").strip()
    if norm_verifiability not in VERIFIABILITY_LEVELS:
        raise CollaborationError(
            f"invalid verifiability {norm_verifiability!r}; expected one of {VERIFIABILITY_LEVELS}",
            code="invalid_verifiability",
        )
    has_check = (
        bool(self_resolvable_check.strip())
        if isinstance(self_resolvable_check, str)
        else bool(self_resolvable_check)
    )
    if blocking and norm_verifiability == "code_verifiable" and not has_check:
        raise CollaborationError(
            "code-verifiable questions must be routed to research instead of blocking human prompts",
            code="lazy_human_question_blocked",
            details={"tradeoff_id": tid, "verifiability": norm_verifiability},
        )

    tradeoffs = state.setdefault("tradeoffs", [])
    for existing in tradeoffs:
        if isinstance(existing, dict) and existing.get("tradeoff_id") == tid:
            raise CollaborationError(f"tradeoff '{tid}' already exists", code="duplicate_tradeoff")

    now = _utc_now()
    item: dict[str, Any] = {
        "tradeoff_id": tid,
        "title": norm_title,
        "background": norm_bg,
        "options": copy.deepcopy(options),
        "recommendation": str(recommendation or ""),
        "blocking": bool(blocking),
        "target_ids": _normalize_target_ids(target_ids),
        "candidate_ids": _normalize_target_ids(candidate_ids),
        "verifiability": norm_verifiability,
        "self_resolvable_check": copy.deepcopy(self_resolvable_check) if self_resolvable_check is not None else None,
        "status": "open",
        "chosen_option": None,
        "resolution": None,
        "created_round": int(state.get("round", 1)),
        "created_at": now,
        "updated_at": now,
    }
    tradeoffs.append(item)
    state["updated_at"] = now
    return copy.deepcopy(item)


def resolve_tradeoff(
    state: dict[str, Any],
    tradeoff_id: str,
    *,
    chosen_option: str,
    contributor: str,
    raw_quote: str,
    dependency_versions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve an open tradeoff with an explicit non-question decision bound to raw quote and contributor."""
    td = _get_tradeoff(state, tradeoff_id)
    opt = _require_non_empty_str(chosen_option, "chosen_option").strip()
    raw_contributor = _require_non_empty_str(contributor, "contributor")
    quote_verbatim = _require_non_empty_str(raw_quote, "raw_quote")

    _assert_not_question_confirmation(
        state,
        raw_quote=quote_verbatim,
        entry_kind="confirmation",
        context="tradeoff resolution",
    )
    if td.get("options") and not _option_matches(td["options"], opt):
        raise CollaborationError(
            f"chosen_option {opt!r} does not match any option in tradeoff '{tradeoff_id}'",
            code="invalid_option",
        )

    dep_versions = _normalize_dep_versions(dependency_versions)
    targets = _normalize_target_ids([tradeoff_id] + list(td.get("target_ids") or []))
    contrib = record_contribution(
        state,
        kind="confirmation",
        content={"tradeoff_id": tradeoff_id, "chosen_option": opt},
        raw_quote=quote_verbatim,
        contributor=raw_contributor,
        source_kind="human",
        target_ids=targets,
        dependency_versions=dep_versions,
        metadata={"tradeoff_id": tradeoff_id, "chosen_option": opt},
    )

    now = _utc_now()
    td["status"] = "resolved"
    td["chosen_option"] = opt
    td["resolution"] = {
        "chosen_option": opt,
        "contributor": raw_contributor,
        "raw_quote": quote_verbatim,
        "dependency_versions": dep_versions,
        "resolved_round": int(state.get("round", 1)),
        "resolved_at": now,
        "contribution_id": contrib["contribution_id"],
    }
    td["updated_at"] = now

    if opt in (td.get("candidate_ids") or []) and not state.get("selected_candidate"):
        state["selected_candidate"] = opt

    state["updated_at"] = now
    return copy.deepcopy(td)


def advance_round(state: dict[str, Any]) -> int:
    """Advance the collaboration round counter for tracking late research arrivals."""
    if not isinstance(state, dict):
        raise CollaborationError("state must be a dict", code="invalid_state")
    next_round = int(state.get("round", 1)) + 1
    state["round"] = next_round
    state["updated_at"] = _utc_now()
    return next_round


def _evaluate_candidates_for_actions(
    base_model: dict[str, Any],
    base_rev: str,
    collab_state: dict[str, Any],
    effective_candidates: dict[str, Any],
) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def add_conflict(item: dict[str, Any]) -> None:
        key = _canonical_json({
            "code": item.get("code", ""),
            "object_id": item.get("object_id", ""),
            "candidate_a": item.get("candidate_a", ""),
            "candidate_b": item.get("candidate_b", ""),
            "detail": item.get("detail", ""),
        })
        if key not in seen_keys:
            seen_keys.add(key)
            conflicts.append(item)

    state_base_rev = str(collab_state.get("base_revision") or "").strip()
    if state_base_rev and state_base_rev != base_rev:
        add_conflict({
            "code": "stale_base_revision",
            "severity": "conflict",
            "object_id": "",
            "candidate_a": "",
            "candidate_b": "",
            "fields": ["base_revision"],
            "detail": f"collaboration base_revision {state_base_rev} does not match current model revision {base_rev}",
        })

    if not effective_candidates:
        return conflicts

    delta_candidates: dict[str, dict[str, Any]] = {}
    for cid in sorted(effective_candidates.keys()):
        raw = effective_candidates[cid]
        if not isinstance(raw, dict):
            continue
        if _is_delta_like(raw):
            delta_candidates[cid] = raw
            if "model" in raw and "diff" in raw:
                cand_base = str(raw.get("base_revision") or "").strip()
                if cand_base and cand_base != base_rev:
                    add_conflict({
                        "code": "stale_base_revision",
                        "severity": "conflict",
                        "object_id": "",
                        "candidate_a": cid,
                        "candidate_b": "",
                        "fields": ["base_revision"],
                        "detail": f"candidate '{cid}' base_revision {cand_base} != current {base_rev}",
                    })
            else:
                freshness = check_base_freshness(base_model, raw)
                if not freshness["fresh"]:
                    add_conflict({
                        "code": "stale_base_revision",
                        "severity": "conflict",
                        "object_id": "",
                        "candidate_a": cid,
                        "candidate_b": "",
                        "fields": ["base_revision"],
                        "detail": f"candidate '{cid}': {freshness['reason']}",
                    })
        elif raw.get("base_revision") and str(raw["base_revision"]).strip() != base_rev:
            add_conflict({
                "code": "stale_base_revision",
                "severity": "conflict",
                "object_id": "",
                "candidate_a": cid,
                "candidate_b": "",
                "fields": ["base_revision"],
                "detail": f"candidate '{cid}' base_revision {raw['base_revision']} != current {base_rev}",
            })

    if len(delta_candidates) == 1:
        cid, raw = next(iter(delta_candidates.items()))
        if "operations" in raw:
            try:
                create_candidate(base_model, raw, candidate_id=cid, strict_base_revision=False, validate=True)
            except (DeltaError, ModelValidationError) as exc:
                add_conflict({"code": "invalid_candidate", "severity": "conflict", "object_id": "",
                              "candidate_a": cid, "candidate_b": "", "fields": [], "detail": str(exc)})
    elif len(delta_candidates) >= 2:
        try:
            report = compare_candidates(base_model, delta_candidates)
        except (DeltaError, ModelValidationError) as exc:
            # Fallback to per-candidate validation plus pairwise detect_conflicts so invalid candidates are never hidden.
            names = sorted(delta_candidates.keys())
            invalid_cids: set[str] = set()
            for cid in names:
                cand_raw = delta_candidates[cid]
                if "model" in cand_raw and "diff" in cand_raw:
                    continue
                try:
                    create_candidate(
                        base_model,
                        copy.deepcopy(cand_raw),
                        candidate_id=cid,
                        strict_base_revision=False,
                        validate=True,
                    )
                except (DeltaError, ModelValidationError) as cand_exc:
                    invalid_cids.add(cid)
                    add_conflict({
                        "code": "invalid_candidate",
                        "severity": "conflict",
                        "object_id": "",
                        "candidate_a": cid,
                        "candidate_b": "",
                        "fields": [],
                        "detail": str(cand_exc),
                    })
            fell_back = False
            for i, cid_a in enumerate(names):
                for cid_b in names[i + 1:]:
                    if cid_a in invalid_cids or cid_b in invalid_cids:
                        continue
                    da = copy.deepcopy(delta_candidates[cid_a])
                    db = copy.deepcopy(delta_candidates[cid_b])
                    if "operations" not in da or "operations" not in db:
                        continue
                    da.setdefault("candidate_id", cid_a)
                    db.setdefault("candidate_id", cid_b)
                    try:
                        pair = detect_conflicts(base_model, da, db)
                    except (DeltaError, ModelValidationError):
                        continue
                    fell_back = True
                    for item in pair.get("conflicts") or []:
                        if item.get("severity") == "conflict":
                            add_conflict(dict(item))
            if not fell_back and not invalid_cids:
                add_conflict({
                    "code": "invalid_candidate",
                    "severity": "conflict",
                    "object_id": "",
                    "candidate_a": "",
                    "candidate_b": "",
                    "fields": [],
                    "detail": str(exc),
                })
        else:
            for pair in report.get("pairwise_conflicts") or []:
                for item in pair.get("conflicts") or []:
                    if item.get("severity") == "conflict":
                        add_conflict(dict(item))

    return conflicts


def _candidate_has_nonempty_delta(candidate: Any) -> bool:
    if not isinstance(candidate, dict):
        return False
    ops = candidate.get("operations")
    if isinstance(ops, list):
        return len(ops) > 0
    nested_delta = candidate.get("delta")
    if isinstance(nested_delta, dict) and isinstance(nested_delta.get("operations"), list):
        return len(nested_delta["operations"]) > 0
    diff = candidate.get("diff")
    if isinstance(diff, dict):
        if diff.get("changed_ids"):
            return True
        return any(bool(diff.get(k)) for k in ("added", "modified", "removed", "changes"))
    return False


_NEGATIVE_CONCLUSION_MARKERS = (
    "无需变更",
    "无需改动",
    "无需修改",
    "不需要变更",
    "不需要改动",
    "不需要修改",
    "不成立",
    "推翻",
    "否决",
    "放弃",
    "维持现状",
    "拒绝",
    "no change",
    "not needed",
    "unnecessary",
    "does not hold",
    "doesn't hold",
    "refuted",
    "rejected",
    "abandoned",
)


def _has_positive_research_conclusion(task: dict[str, Any]) -> bool:
    """Return True only when a merged research task establishes a positive goal."""
    merge_record = task.get("merge_record") if isinstance(task.get("merge_record"), dict) else {}
    if bool(merge_record.get("target_updates")):
        return True
    conclusion = str(task.get("conclusion") or "").strip()
    if not conclusion:
        return False
    resolution = str(merge_record.get("resolution") or "").strip()
    if resolution == "supersede_hypothesis":
        return False
    ce_items = task.get("counter_evidence") or []
    has_refuting = any(isinstance(ce, dict) and bool(ce.get("refutes_hypothesis", False)) for ce in ce_items)
    if has_refuting and resolution != "dismiss_counter_evidence":
        return False
    lowered = conclusion.lower()
    return not any(marker in lowered for marker in _NEGATIVE_CONCLUSION_MARKERS)


def derive_actions(
    base_model: dict[str, Any],
    collab_state: dict[str, Any],
    *,
    candidates: dict[str, dict[str, Any]] | None = None,
    current_contents: dict[str, Any] | None = None,
    current_dep_versions: dict[str, str] | None = None,
    drift_report: dict[str, Any] | None = None,
    fuse_halted: bool = False,
) -> dict[str, Any]:
    """Purely derive next collaboration actions under the 12-state positive-convergence gate."""
    if not isinstance(base_model, dict):
        raise CollaborationError("base_model must be a dict", code="invalid_base_model")
    if not isinstance(collab_state, dict):
        raise CollaborationError("collab_state must be a dict", code="invalid_state")

    base_rev = compute_model_revision(base_model)
    effective_candidates = (
        candidates if candidates is not None else (collab_state.get("alternatives") or {})
    )
    conflicts = _evaluate_candidates_for_actions(base_model, base_rev, collab_state, effective_candidates)

    cand_names = sorted(effective_candidates.keys()) if isinstance(effective_candidates, dict) else []
    raw_selected = collab_state.get("selected_candidate")
    selected_candidate = raw_selected.strip() if isinstance(raw_selected, str) and raw_selected.strip() else None
    active_cand_id = selected_candidate if selected_candidate else (cand_names[0] if len(cand_names) == 1 else None)

    contents = dict(current_contents or {})
    versions: dict[str, dict[str, Any]] = {}
    for conf in collab_state.get("confirmations") or []:
        if not isinstance(conf, dict) or conf.get("status") == "superseded":
            continue
        cid = str(conf.get("review_candidate_id") or "").strip()
        tid = str(conf.get("target_id") or "")
        if not cid or not tid:
            continue
        if (cid, tid) in contents or tid in contents:
            continue
        if cid not in versions:
            candidate = effective_candidates.get(cid) if isinstance(effective_candidates, dict) else None
            current = candidate.get("model") if isinstance(candidate, dict) else None
            if current is None and isinstance(candidate, dict) and _is_delta_like(candidate):
                try:
                    current = create_candidate(base_model, candidate, candidate_id=cid, strict_base_revision=False, validate=False)["model"]
                except (DeltaError, ModelValidationError):
                    current = None
            versions[cid] = index_model(current)["by_id"] if isinstance(current, dict) else {}
        if tid in versions[cid]:
            contents[(cid, tid)] = versions[cid][tid]

    conf_eval = evaluate_confirmations(
        collab_state,
        contents,
        current_dep_versions,
        active_candidate_id=active_cand_id,
    )
    stale_confirmations = list(conf_eval["stale"])

    pending_research_merges: list[dict[str, Any]] = []
    independent_actions: list[dict[str, Any]] = []
    blocking_research: list[dict[str, Any]] = []

    for task in collab_state.get("research") or []:
        if not isinstance(task, dict):
            continue
        rid = str(task.get("research_id") or "")
        status = str(task.get("status") or "")
        topic = str(task.get("topic") or "")
        is_late = bool(task.get("late_arrival"))
        is_indep = bool(task.get("independent", True))
        blocks_ids = list(task.get("blocks_decision_ids") or [])

        if status == "collected" and not task.get("merged"):
            pending_research_merges.append({
                "research_id": rid,
                "topic": topic,
                "late_arrival": is_late,
                "pending_merge": True,
                "registered_round": task.get("registered_round"),
                "collected_round": task.get("collected_round"),
                "has_counter_evidence": bool(task.get("counter_evidence")),
                "target_ids": list(task.get("target_ids") or []),
                "conclusion": str(task.get("conclusion") or ""),
            })
        elif status in ("registered", "in_progress"):
            research_action = "collect_or_terminate" if task.get("budget_exceeded") else "continue_research"
            if is_indep and not blocks_ids:
                independent_actions.append({
                    "action": research_action,
                    "research_id": rid,
                    "topic": topic,
                    "status": status,
                    "independent": True,
                    "blocking": False,
                    "target_ids": list(task.get("target_ids") or []),
                })
            if (not is_indep) or bool(blocks_ids):
                blocking_research.append({
                    "action": research_action,
                    "research_id": rid,
                    "topic": topic,
                    "status": status,
                    "blocks_decision_ids": blocks_ids,
                })

    for item in collab_state.get("independent_tasks") or []:
        if not isinstance(item, dict):
            continue
        tstatus = str(item.get("status") or "pending")
        if tstatus in ("done", "completed", "cancelled", "terminated"):
            continue
        independent_actions.append({
            "action": "continue_independent_task",
            "task_id": str(item.get("task_id") or item.get("id") or ""),
            "title": str(item.get("title") or item.get("description") or ""),
            "status": tstatus,
            "independent": True,
            "blocking": False,
        })

    inputs = [c for c in (collab_state.get("contributions") or []) if isinstance(c, dict) and c.get("status") != "superseded"]
    challenged_hypotheses: list[dict[str, Any]] = []
    unverified_critical_hypotheses: list[dict[str, Any]] = []
    for contrib in inputs:
        if contrib.get("kind") != "hypothesis":
            continue
        meta = contrib.get("metadata") if isinstance(contrib.get("metadata"), dict) else {}
        if contrib.get("challenged_by_counter_evidence"):
            challenged_hypotheses.append({
                "contribution_id": str(contrib.get("contribution_id") or ""),
                "target_ids": list(contrib.get("target_ids") or []),
                "challenge_research_ids": list(contrib.get("challenge_research_ids") or []),
                "challenge_evidence_ids": list(contrib.get("challenge_evidence_ids") or []),
            })
        is_critical = bool(contrib.get("critical", meta.get("critical", False)))
        verified_ids = contrib.get("verified_by_evidence_ids")
        if verified_ids is None:
            verified_ids = meta.get("verified_by_evidence_ids")
        if is_critical and not verified_ids:
            unverified_critical_hypotheses.append({
                "contribution_id": str(contrib.get("contribution_id") or ""),
                "target_ids": list(contrib.get("target_ids") or []),
            })

    blocking_questions: list[dict[str, Any]] = []
    covered_candidate_ids: set[str] = set()
    for td in collab_state.get("tradeoffs") or []:
        if not isinstance(td, dict):
            continue
        if td.get("status") == "open" and td.get("blocking", True):
            blocking_questions.append({
                "kind": "tradeoff",
                "tradeoff_id": str(td.get("tradeoff_id") or ""),
                "title": str(td.get("title") or ""),
                "background": str(td.get("background") or ""),
                "options": copy.deepcopy(td.get("options") or []),
                "recommendation": str(td.get("recommendation") or ""),
                "target_ids": list(td.get("target_ids") or []),
                "candidate_ids": list(td.get("candidate_ids") or []),
                "blocking": True,
            })
            covered_candidate_ids.update(str(cid) for cid in (td.get("candidate_ids") or []))

    if len(cand_names) >= 2 and not selected_candidate:
        if not set(cand_names).issubset(covered_candidate_ids):
            blocking_questions.append({
                "kind": "select_candidate",
                "tradeoff_id": "select_candidate",
                "title": "Select target candidate for compilation",
                "background": "Multiple candidates exist without an explicit selected_candidate",
                "options": [{"id": cid, "label": cid} for cid in cand_names],
                "recommendation": "",
                "target_ids": [],
                "candidate_ids": cand_names,
                "blocking": True,
            })

    for fb in collab_state.get("review_feedback") or []:
        if not isinstance(fb, dict):
            continue
        fb_payload = fb.get("payload") if isinstance(fb.get("payload"), dict) else {}
        fb_blocking = bool(fb.get("blocking") is True or fb_payload.get("blocking") is True)
        if (
            fb.get("lifecycle_status") == "open"
            and fb_blocking
            and fb.get("action") in ("annotate", "propose_alternative")
        ):
            fb_cand = str(fb.get("review_candidate_id") or "").strip()
            if fb_cand and active_cand_id and fb_cand != active_cand_id:
                continue
            blocking_questions.append({
                "kind": "review_feedback",
                "feedback_id": str(fb.get("feedback_id") or ""),
                "tradeoff_id": str(fb.get("feedback_id") or ""),
                "title": f"Open blocking feedback on {fb.get('object_id') or ''}",
                "background": str(fb.get("raw_quote") or ""),
                "options": [],
                "recommendation": "",
                "target_ids": [str(fb.get("object_id"))] if fb.get("object_id") else [],
                "candidate_ids": [fb_cand] if fb_cand else [],
                "blocking": True,
            })

    non_blocking_warnings: list[dict[str, Any]] = []
    if isinstance(drift_report, dict):
        if "has_blocking_drift" in drift_report:
            has_drift = bool(drift_report.get("has_blocking_drift"))
            non_blocking_warnings = copy.deepcopy(list(drift_report.get("background_findings") or []))
        else:
            has_drift = bool(drift_report.get("has_drift"))
    else:
        has_drift = False

    next_actions: list[dict[str, Any]] = []
    if fuse_halted:
        next_actions.append({
            "action": "halt_fuse",
            "reason": "execution halted by fuse",
            "blocking": True,
        })
        return {
            "state": "FUSE_HALTED",
            "fuse_halted": True,
            "blocking_questions": blocking_questions,
            "pending_research_merges": pending_research_merges,
            "independent_actions": [],
            "stale_confirmations": stale_confirmations,
            "challenged_hypotheses": challenged_hypotheses,
            "unverified_critical_hypotheses": unverified_critical_hypotheses,
            "non_blocking_warnings": non_blocking_warnings,
            "conflicts": conflicts,
            "ready_to_compile": False,
            "next_actions": next_actions,
            "summary": "Fuse halted; compilation and downstream actions are blocked.",
        }

    for pending in pending_research_merges:
        action_name = "merge_late_research" if pending["late_arrival"] else "merge_research"
        next_actions.append({
            "action": action_name,
            "research_id": pending["research_id"],
            "topic": pending["topic"],
            "late_arrival": pending["late_arrival"],
            "blocking": True,
        })

    for conflict in conflicts:
        action_name = "rebase_candidate" if conflict.get("code") == "stale_base_revision" else "resolve_conflict"
        next_actions.append({
            "action": action_name,
            "code": conflict.get("code", ""),
            "object_id": conflict.get("object_id", ""),
            "detail": conflict.get("detail", ""),
            "blocking": True,
        })

    for ch in challenged_hypotheses:
        next_actions.append({
            "action": "resolve_challenged_hypothesis",
            "contribution_id": ch["contribution_id"],
            "target_ids": ch["target_ids"],
            "challenge_research_ids": ch["challenge_research_ids"],
            "blocking": True,
        })

    for stale in stale_confirmations:
        next_actions.append({
            "action": "reconfirm_target",
            "target_id": stale["target_id"],
            "review_candidate_id": stale.get("review_candidate_id", ""),
            "status": stale["status"],
            "changed_dependencies": stale["changed_dependencies"],
            "blocking": True,
        })

    for bq in blocking_questions:
        if bq["kind"] == "tradeoff":
            bq_action = "ask_blocking_tradeoff"
        elif bq["kind"] == "select_candidate":
            bq_action = "select_candidate"
        else:
            bq_action = "resolve_review_feedback"
        next_actions.append({
            "action": bq_action,
            "tradeoff_id": bq["tradeoff_id"],
            "title": bq["title"],
            "blocking": True,
        })

    if has_drift:
        drift_findings = (
            drift_report.get("blocking_findings")
            if isinstance(drift_report, dict) and "has_blocking_drift" in drift_report
            else (drift_report.get("findings") if isinstance(drift_report, dict) else [])
        )
        next_actions.append({
            "action": "review_drift",
            "findings_count": len(drift_findings or []),
            "blocking": True,
        })

    next_actions.extend({**task, "blocking": True} for task in blocking_research)
    for uch in unverified_critical_hypotheses:
        next_actions.append({
            "action": "verify_critical_hypothesis",
            "contribution_id": uch["contribution_id"],
            "target_ids": uch["target_ids"],
            "blocking": True,
        })
    next_actions.extend(copy.deepcopy(independent_actions))

    merged_research = [
        t for t in (collab_state.get("research") or [])
        if isinstance(t, dict) and t.get("status") == "merged"
    ]
    has_fact_contribution = any(c.get("kind") == "fact" for c in inputs)
    has_positive_research_conclusion = any(
        _has_positive_research_conclusion(t) for t in merged_research
    )
    has_positive_goal = (
        any(
            c.get("kind") in ("fact", "preference", "confirmation")
            or (c.get("kind") == "hypothesis" and not c.get("challenged_by_counter_evidence"))
            for c in inputs
        )
        or has_positive_research_conclusion
    )

    active_candidate_obj = (
        effective_candidates.get(active_cand_id)
        if active_cand_id and isinstance(effective_candidates, dict)
        else None
    )
    has_nonempty_candidate = _candidate_has_nonempty_delta(active_candidate_obj)
    question_only = bool(inputs) and not has_nonempty_candidate and all(c.get("kind") == "question" for c in inputs)
    is_exploration_only = collab_state.get("mode") == "exploration_only"

    if pending_research_merges:
        state_name = "PENDING_RESEARCH_MERGE"
        ready = False
        summary = f"{len(pending_research_merges)} collected research task(s) must be merged before compiling."
    elif conflicts:
        all_stale = all(c.get("code") == "stale_base_revision" for c in conflicts)
        state_name = "REBASE_REQUIRED" if all_stale else "CONFLICT_RESOLUTION_REQUIRED"
        ready = False
        summary = f"{len(conflicts)} conflict/freshness issue(s) block compilation."
    elif challenged_hypotheses:
        state_name = "CHALLENGED_HYPOTHESIS_UNRESOLVED"
        ready = False
        summary = f"{len(challenged_hypotheses)} active hypothesis/hypotheses remain challenged by counter-evidence."
    elif stale_confirmations:
        state_name = "RECONFIRMATION_REQUIRED"
        ready = False
        summary = f"{len(stale_confirmations)} local confirmation(s) are stale and require reconfirmation."
    elif blocking_questions:
        state_name = "WAITING_DECISION"
        ready = False
        summary = f"{len(blocking_questions)} blocking decision(s) await resolution."
    elif has_drift:
        state_name = "DRIFT_REVIEW_REQUIRED"
        ready = False
        summary = "Blocking model drift detected in impacted scope; review findings before compiling."
    elif blocking_research or unverified_critical_hypotheses:
        state_name = "RESEARCH_IN_PROGRESS"
        ready = False
        summary = (
            f"{len(blocking_research)} blocking research task(s) and "
            f"{len(unverified_critical_hypotheses)} unverified critical hypothesis/hypotheses remain open."
        )
    elif is_exploration_only:
        if merged_research or has_fact_contribution:
            state_name = "EXPLORATION_COMPLETE"
            ready = False
            summary = "Exploration-only investigation converged with grounded evidence; deliver report without compiling."
            next_actions.insert(0, {"action": "deliver_exploration_report", "blocking": False})
        else:
            state_name = "EXPLORATION_REQUIRED"
            ready = False
            if question_only:
                summary = "目前只有提问。先核对已有证据并回答问题，确认有变更目标后再编译。"
                next_actions.insert(0, {
                    "action": "investigate_question",
                    "blocking": True,
                    "question": inputs[-1]["raw_quote"],
                    "target_ids": inputs[-1]["target_ids"],
                })
            else:
                summary = "Exploration-only mode never compiles; continue exploring and gather grounded evidence."
                next_actions.insert(0, {"action": "continue_exploration", "blocking": True})
    elif active_candidate_obj is not None and not has_nonempty_candidate:
        state_name = "TARGET_DELTA_REQUIRED"
        ready = False
        summary = f"Selected candidate '{active_cand_id}' contains no target delta operations or materialized diff changes."
        next_actions.insert(0, {
            "action": "author_target_delta",
            "candidate_id": active_cand_id,
            "blocking": True,
        })
    elif question_only or (not has_nonempty_candidate and not has_positive_goal):
        state_name = "EXPLORATION_REQUIRED"
        ready = False
        if question_only:
            summary = "目前只有提问。先核对已有证据并回答问题，确认有变更目标后再编译。"
            next_actions.insert(0, {
                "action": "investigate_question",
                "blocking": True,
                "question": inputs[-1]["raw_quote"],
                "target_ids": inputs[-1]["target_ids"],
            })
        else:
            summary = "No positive goal or non-empty target delta has been established yet."
            next_actions.insert(0, {
                "action": "establish_positive_goal",
                "blocking": True,
            })
    else:
        state_name = "READY_TO_COMPILE"
        ready = True
        next_actions.insert(0, {
            "action": "compile_plan",
            "selected_candidate": selected_candidate,
            "blocking": False,
        })
        summary = "No blocking issues or unmerged research; ready to compile."

    return {
        "state": state_name,
        "fuse_halted": False,
        "blocking_questions": blocking_questions,
        "pending_research_merges": pending_research_merges,
        "independent_actions": independent_actions,
        "stale_confirmations": stale_confirmations,
        "challenged_hypotheses": challenged_hypotheses,
        "unverified_critical_hypotheses": unverified_critical_hypotheses,
        "non_blocking_warnings": non_blocking_warnings,
        "conflicts": conflicts,
        "ready_to_compile": ready,
        "next_actions": next_actions,
        "summary": summary,
    }


def load_effective_candidates(
    change_dir: Path | str | None,
    collab_state: dict[str, Any] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Merge collaboration alternatives with <change_dir>/model/candidates/*.json (and delta.json)."""
    raw_alts = (collab_state or {}).get("alternatives") if isinstance(collab_state, dict) else None
    collab_alts: dict[str, dict[str, Any]] = copy.deepcopy(raw_alts) if isinstance(raw_alts, dict) else {}
    disk_cands: dict[str, dict[str, Any]] = {}
    source_conflicts: list[dict[str, Any]] = []

    if change_dir is not None:
        cdir = Path(change_dir).resolve(strict=False)
        cand_dir = ensure_within_root(f"{CHANGE_MODEL_DIR_REL}/{CANDIDATES_DIR_REL}", cdir)
        if cand_dir.is_dir():
            for cand_file in sorted(cand_dir.glob("*.json")):
                if not cand_file.is_file():
                    continue
                data = _read_json_object(cand_file)
                disk_cands[cand_file.stem] = data
        delta_file = ensure_within_root(f"{CHANGE_MODEL_DIR_REL}/{DELTA_FILENAME}", cdir)
        if delta_file.is_file():
            delta_data = _read_json_object(delta_file)
            delta_cid = str(delta_data.get("candidate_id") or "").strip()
            if delta_cid:
                if delta_cid in disk_cands:
                    if compute_content_sha256(disk_cands[delta_cid]) != compute_content_sha256(delta_data):
                        source_conflicts.append({
                            "code": "candidate_source_mismatch",
                            "severity": "conflict",
                            "object_id": delta_cid,
                            "candidate_a": delta_cid,
                            "candidate_b": delta_cid,
                            "fields": ["candidate_source"],
                            "detail": f"candidate '{delta_cid}' differs between model/candidates/{delta_cid}.json and model/{DELTA_FILENAME}",
                        })
                else:
                    disk_cands[delta_cid] = delta_data
            elif not collab_alts and not disk_cands:
                disk_cands["default"] = delta_data

    effective: dict[str, dict[str, Any]] = {}
    for cid in sorted(set(collab_alts.keys()) | set(disk_cands.keys())):
        in_collab = cid in collab_alts
        in_disk = cid in disk_cands
        if in_collab and in_disk:
            if compute_content_sha256(collab_alts[cid]) != compute_content_sha256(disk_cands[cid]):
                source_conflicts.append({
                    "code": "candidate_source_mismatch",
                    "severity": "conflict",
                    "object_id": cid,
                    "candidate_a": cid,
                    "candidate_b": cid,
                    "fields": ["candidate_source"],
                    "detail": f"candidate '{cid}' differs between collaboration.alternatives and disk model/candidates/{cid}.json",
                })
            effective[cid] = disk_cands[cid]
        elif in_disk:
            effective[cid] = disk_cands[cid]
        else:
            effective[cid] = collab_alts[cid]

    return effective, source_conflicts


def evaluate_change_readiness(
    base_model: dict[str, Any] | None = None,
    collab_state: dict[str, Any] | None = None,
    *,
    change_dir: Path | str | None = None,
    root: Path | str | None = None,
    candidate_id: str | None = None,
    candidates: dict[str, dict[str, Any]] | None = None,
    delta: dict[str, Any] | None = None,
    fuse_halted: bool = False,
) -> dict[str, Any]:
    """Single readiness gate uniting dual-source candidates, impact-scoped drift, and derive_actions."""
    if base_model is None:
        if root is None:
            raise CollaborationError("either base_model or root must be provided", code="invalid_base_model")
        base_model = load_model(root, allow_empty=True, validate=False)
    if collab_state is None:
        if change_dir is not None and has_collaboration_state(change_dir):
            collab_state = load_collaboration_state(change_dir)
        else:
            collab_state = init_collaboration(base_model, mode="single_request")

    state_for_eval = copy.deepcopy(collab_state)
    if candidate_id is not None and str(candidate_id).strip():
        state_for_eval["selected_candidate"] = str(candidate_id).strip()

    eff_cands, source_conflicts = load_effective_candidates(change_dir, state_for_eval)
    if isinstance(candidates, dict):
        for cid, cval in candidates.items():
            eff_cands[cid] = copy.deepcopy(cval)
    if isinstance(delta, dict):
        dkey = str(state_for_eval.get("selected_candidate") or delta.get("candidate_id") or "").strip() or "direct-delta"
        eff_cands[dkey] = copy.deepcopy(delta)

    raw_sel = state_for_eval.get("selected_candidate")
    selected_cid = (
        raw_sel.strip()
        if isinstance(raw_sel, str) and raw_sel.strip()
        else (next(iter(sorted(eff_cands.keys()))) if len(eff_cands) == 1 else None)
    )

    drift_report: dict[str, Any] | None = None
    if root is not None:
        active_delta: dict[str, Any] | None = None
        impact_ids: set[str] = set()
        if selected_cid and selected_cid in eff_cands and isinstance(eff_cands[selected_cid], dict):
            cand_obj = eff_cands[selected_cid]
            active_delta = cand_obj.get("delta") if isinstance(cand_obj.get("delta"), dict) else cand_obj
            impact_ids = extract_delta_target_ids(base_model, active_delta)
        else:
            for cand_obj in eff_cands.values():
                if isinstance(cand_obj, dict):
                    d_obj = cand_obj.get("delta") if isinstance(cand_obj.get("delta"), dict) else cand_obj
                    impact_ids.update(extract_delta_target_ids(base_model, d_obj))
        drift_report = detect_drift(
            base_model,
            root,
            impact_object_ids=impact_ids,
            delta=active_delta,
        )

    derived = derive_actions(
        base_model,
        state_for_eval,
        candidates=eff_cands if eff_cands else None,
        drift_report=drift_report,
        fuse_halted=bool(fuse_halted or state_for_eval.get("fuse_halted", False)),
    )

    if source_conflicts:
        derived["conflicts"] = list(derived.get("conflicts") or []) + source_conflicts
        derived["ready_to_compile"] = False
        if derived["state"] not in ("FUSE_HALTED", "PENDING_RESEARCH_MERGE"):
            derived["state"] = "CONFLICT_RESOLUTION_REQUIRED"
            derived["summary"] = f"{len(derived['conflicts'])} conflict/source-mismatch issue(s) block compilation."
        for sc in reversed(source_conflicts):
            derived["next_actions"].insert(0, {
                "action": "resolve_conflict",
                "code": sc.get("code", ""),
                "object_id": sc.get("object_id", ""),
                "detail": sc.get("detail", ""),
                "blocking": True,
            })

    return {
        **derived,
        "effective_candidates": eff_cands,
        "selected_candidate": selected_cid,
        "drift_report": drift_report,
        "base_revision": compute_model_revision(base_model),
    }


_INTENT_TO_MODE = {
    "project_understanding": "exploration_only",
    "symptom_diagnosis": "symptom_diagnosis",
    "rough_capability": "rough_idea",
    "concrete_local_edit": "single_request",
    "full_proposal_audit": "full_proposal",
}

_PROPOSAL_KEYWORDS = (
    "rfc",
    "prd",
    "adr",
    "plan.json",
    "full proposal",
    "architecture review",
    "多模块",
    "完整方案",
    "技术方案",
    "评审方案",
    "提案",
    "方案审计",
)
_SYMPTOM_KEYWORDS = (
    "报错",
    "故障",
    "崩溃",
    "异常",
    "排查",
    "定位",
    "死锁",
    "泄漏",
    "卡死",
    "回归",
    "为什么失败",
    "为何失败",
    "bug",
    "error",
    "panic",
    "exception",
    "traceback",
    "crash",
    "failed",
    "regression",
)
_UNDERSTANDING_KEYWORDS = (
    "了解",
    "讲解",
    "介绍",
    "架构",
    "工作原理",
    "怎么工作",
    "如何工作",
    "调用链",
    "哪里定义",
    "是什么",
    "explain",
    "how does",
    "walkthrough",
    "overview",
    "architecture",
)
_LOCAL_EDIT_KEYWORDS = (
    "重命名",
    "改名",
    "修改字段",
    "加字段",
    "新增字段",
    "删除字段",
    "默认值",
    "配置项",
    "rename",
    "typo",
    "field",
    "default value",
)


def classify_entry_intent(
    request_text: str,
    *,
    base_model: dict[str, Any] | None = None,
    explicit_intent: str = "",
) -> dict[str, Any]:
    """Classify an incoming user request into one of five entry intents and recommend a mode."""
    del base_model
    norm_explicit = str(explicit_intent or "").strip()
    if norm_explicit:
        if norm_explicit not in ENTRY_INTENTS:
            raise CollaborationError(
                f"invalid explicit_intent {norm_explicit!r}; expected one of {ENTRY_INTENTS}",
                code="invalid_intent",
            )
        return {
            "intent": norm_explicit,
            "recommended_mode": _INTENT_TO_MODE[norm_explicit],
            "confidence": 1.0,
            "reasons": ["explicit_intent"],
        }

    text = str(request_text or "").strip()
    lower = text.lower()
    reasons: list[str] = []

    proposal_hits = [kw for kw in _PROPOSAL_KEYWORDS if kw in lower]
    symptom_hits = [kw for kw in _SYMPTOM_KEYWORDS if kw in lower]
    understanding_hits = [kw for kw in _UNDERSTANDING_KEYWORDS if kw in lower]
    local_edit_hits = [kw for kw in _LOCAL_EDIT_KEYWORDS if kw in lower]

    if proposal_hits or len(text) > 500:
        if proposal_hits:
            reasons.append(f"proposal_keywords:{','.join(proposal_hits[:3])}")
        if len(text) > 500:
            reasons.append("long_proposal_text")
        intent = "full_proposal_audit"
        confidence = 0.9 if proposal_hits else 0.7
    elif symptom_hits:
        reasons.append(f"symptom_keywords:{','.join(symptom_hits[:3])}")
        intent = "symptom_diagnosis"
        confidence = 0.85
    elif local_edit_hits and not understanding_hits:
        reasons.append(f"local_edit_keywords:{','.join(local_edit_hits[:3])}")
        intent = "concrete_local_edit"
        confidence = 0.85
    elif understanding_hits or is_question_utterance(text):
        if understanding_hits:
            reasons.append(f"understanding_keywords:{','.join(understanding_hits[:3])}")
        if is_question_utterance(text):
            reasons.append("question_utterance")
        intent = "project_understanding"
        confidence = 0.8 if understanding_hits else 0.7
    else:
        reasons.append("default_rough_capability")
        intent = "rough_capability"
        confidence = 0.6

    return {
        "intent": intent,
        "recommended_mode": _INTENT_TO_MODE[intent],
        "confidence": confidence,
        "reasons": reasons,
    }


def rank_knowledge_gaps(
    base_model: dict[str, Any],
    collab_state: dict[str, Any],
) -> list[dict[str, Any]]:
    """Rank unverified hypotheses, inherited risks, and open questions by impact and verifiability."""
    gaps: list[dict[str, Any]] = []

    def add_gap(
        *,
        gap_id: str,
        source: str,
        summary: str,
        target_ids: list[str],
        decision_impact: str,
        verifiability: str,
        bonus: int = 0,
    ) -> None:
        impact = "high" if decision_impact == "high" else "low"
        ver = verifiability if verifiability in VERIFIABILITY_LEVELS else "code_verifiable"
        if ver in ("code_verifiable", "experiment_verifiable"):
            route = "SUBAGENT_MODEL_RESEARCH"
        elif impact == "high":
            route = "HUMAN_DECISION_PROMPT"
        else:
            route = "DEFER_NON_BLOCKING"
        score = (100 if impact == "high" else 10) + bonus
        if ver == "code_verifiable":
            score += 20
        elif ver == "experiment_verifiable":
            score += 15
        elif impact == "high":
            score += 10
        gaps.append({
            "gap_id": gap_id,
            "source": source,
            "summary": summary,
            "target_ids": list(target_ids),
            "decision_impact": impact,
            "verifiability": ver,
            "route": route,
            "score": score,
        })

    for contrib in (collab_state or {}).get("contributions") or []:
        if not isinstance(contrib, dict) or contrib.get("status") == "superseded":
            continue
        cid = str(contrib.get("contribution_id") or "")
        meta = contrib.get("metadata") if isinstance(contrib.get("metadata"), dict) else {}
        if contrib.get("kind") == "hypothesis":
            verified = contrib.get("verified_by_evidence_ids")
            if verified is None:
                verified = meta.get("verified_by_evidence_ids")
            if not verified:
                is_crit = bool(contrib.get("critical", meta.get("critical", False)))
                is_chall = bool(contrib.get("challenged_by_counter_evidence", False))
                add_gap(
                    gap_id=f"hyp:{cid}",
                    source="unverified_hypothesis",
                    summary=str(contrib.get("raw_quote") or contrib.get("content") or cid),
                    target_ids=list(contrib.get("target_ids") or []),
                    decision_impact="high" if (is_crit or is_chall or contrib.get("target_ids")) else "low",
                    verifiability=str(meta.get("verifiability") or "code_verifiable"),
                    bonus=50 if (is_crit or is_chall) else 0,
                )
        elif contrib.get("kind") == "question":
            add_gap(
                gap_id=f"q:{cid}",
                source="open_question",
                summary=str(contrib.get("raw_quote") or contrib.get("content") or cid),
                target_ids=list(contrib.get("target_ids") or []),
                decision_impact=str(meta.get("decision_impact") or "low"),
                verifiability=str(meta.get("verifiability") or "code_verifiable"),
            )

    inherited = (collab_state or {}).get("inherited_context")
    if isinstance(inherited, dict):
        unknown_scopes = inherited.get("unknown_scopes") or []
        risk_decisions = inherited.get("decisions_with_invalidation_guards") or []
    else:
        manifest = (base_model or {}).get("manifest") if isinstance(base_model, dict) else {}
        unknown_scopes = (manifest or {}).get("unknown_scopes") or []
        risk_decisions = [
            d for d in ((base_model or {}).get("decisions") or [])
            if isinstance(d, dict) and (d.get("invalidated_if") or d.get("high_risk"))
        ]

    for idx, scope in enumerate(unknown_scopes):
        scope_label = str(scope.get("scope") if isinstance(scope, dict) else scope)
        reason = str(scope.get("reason") if isinstance(scope, dict) else "").strip()
        add_gap(
            gap_id=f"unknown:{idx}:{scope_label}",
            source="unknown_scope",
            summary=f"{scope_label}: {reason}" if reason else scope_label,
            target_ids=[scope_label] if scope_label else [],
            decision_impact="high",
            verifiability="code_verifiable",
        )
    for dec in risk_decisions:
        if not isinstance(dec, dict):
            continue
        did = str(dec.get("id") or "")
        add_gap(
            gap_id=f"decision_risk:{did}",
            source="decision_invalidation_guard",
            summary=str(dec.get("title") or did),
            target_ids=[did] if did else [],
            decision_impact="high",
            verifiability="code_verifiable",
            bonus=25 if dec.get("high_risk") else 0,
        )

    for td in (collab_state or {}).get("tradeoffs") or []:
        if not isinstance(td, dict) or td.get("status") != "open":
            continue
        tid = str(td.get("tradeoff_id") or "")
        add_gap(
            gap_id=f"tradeoff:{tid}",
            source="open_tradeoff",
            summary=str(td.get("title") or tid),
            target_ids=list(td.get("target_ids") or []),
            decision_impact="high" if td.get("blocking", True) else "low",
            verifiability=str(td.get("verifiability") or "human_preference_only"),
        )

    gaps.sort(key=lambda item: (-item["score"], item["gap_id"]))
    return gaps


def _collab_file_paths(change_dir: Path | str) -> dict[str, Path]:
    root = Path(change_dir).resolve(strict=False)
    return {
        "collaboration": ensure_within_root(f"{CHANGE_MODEL_DIR_REL}/{COLLAB_FILENAME}", root),
        "research": ensure_within_root(f"{CHANGE_MODEL_DIR_REL}/{RESEARCH_FILENAME}", root),
        "alternatives": ensure_within_root(f"{CHANGE_MODEL_DIR_REL}/{ALTERNATIVES_FILENAME}", root),
        "decisions": ensure_within_root(f"{CHANGE_MODEL_DIR_REL}/{DECISIONS_FILENAME}", root),
    }


def _legacy_collab_file_paths(change_dir: Path | str) -> dict[str, Path]:
    root = Path(change_dir).resolve(strict=False)
    return {
        "collaboration": ensure_within_root(f"{MODEL_DIR_REL}/{COLLAB_FILENAME}", root),
        "research": ensure_within_root(f"{MODEL_DIR_REL}/{RESEARCH_FILENAME}", root),
        "alternatives": ensure_within_root(f"{MODEL_DIR_REL}/{ALTERNATIVES_FILENAME}", root),
        "decisions": ensure_within_root(f"{MODEL_DIR_REL}/{DECISIONS_FILENAME}", root),
    }


def has_collaboration_state(change_dir: Path | str) -> bool:
    """Return True when collaboration.json exists at canonical <change_dir>/model/ or legacy <change_dir>/openspec/model/."""
    return (
        _collab_file_paths(change_dir)["collaboration"].is_file()
        or _legacy_collab_file_paths(change_dir)["collaboration"].is_file()
    )


def save_collaboration_state(change_dir: Path | str, state: dict[str, Any]) -> dict[str, Path]:
    """Atomically persist collaboration artifacts under <change_dir>/model/ and clean legacy copies."""
    if not isinstance(state, dict):
        raise CollaborationError("state must be a dict", code="invalid_state")
    root = Path(change_dir).resolve(strict=False)
    paths = _collab_file_paths(root)
    now = _utc_now()
    schema_ver = int(state.get("schema_version", COLLAB_SCHEMA_VERSION))
    base_rev = str(state.get("base_revision") or "")
    current_round = int(state.get("round", 1))

    collab_payload: dict[str, Any] = {
        "schema_version": schema_ver,
        "change": str(state.get("change") or ""),
        "mode": str(state.get("mode") or "single_request"),
        "base_revision": base_rev,
        "round": current_round,
        "selected_candidate": state.get("selected_candidate"),
        "contributions": copy.deepcopy(state.get("contributions") or []),
        "confirmations": copy.deepcopy(state.get("confirmations") or []),
        "independent_tasks": copy.deepcopy(state.get("independent_tasks") or []),
        "review_feedback": copy.deepcopy(state.get("review_feedback") or []),
        "updated_at": now,
    }
    if "plan_summary" in state:
        collab_payload["plan_summary"] = copy.deepcopy(state["plan_summary"])
    if isinstance(state.get("inherited_context"), dict):
        collab_payload["inherited_context"] = copy.deepcopy(state["inherited_context"])

    research_payload = {
        "schema_version": schema_ver,
        "base_revision": base_rev,
        "round": current_round,
        "tasks": copy.deepcopy(state.get("research") or []),
        "updated_at": now,
    }
    alternatives_payload = {
        "schema_version": schema_ver,
        "base_revision": base_rev,
        "selected_candidate": state.get("selected_candidate"),
        "alternatives": copy.deepcopy(state.get("alternatives") or {}),
        "updated_at": now,
    }
    decisions_payload = {
        "schema_version": schema_ver,
        "base_revision": base_rev,
        "tradeoffs": copy.deepcopy(state.get("tradeoffs") or []),
        "updated_at": now,
    }

    payloads = (
        ("collaboration", collab_payload),
        ("research", research_payload),
        ("alternatives", alternatives_payload),
        ("decisions", decisions_payload),
    )
    for key, payload in payloads:
        _atomic_write_text(paths[key], _json_dumps(payload))

    legacy_paths = _legacy_collab_file_paths(root)
    removed_any = False
    for lp in legacy_paths.values():
        if lp.is_file() or lp.is_symlink():
            try:
                lp.unlink()
                removed_any = True
            except OSError:
                pass
    if removed_any:
        for rel_dir in (MODEL_DIR_REL, "openspec"):
            legacy_dir = ensure_within_root(rel_dir, root)
            if legacy_dir.is_dir():
                try:
                    if not any(legacy_dir.iterdir()):
                        legacy_dir.rmdir()
                except OSError:
                    pass
    return paths


def _read_json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"collaboration artifact not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CollaborationError(f"invalid JSON in {path}: {exc}", code="invalid_json") from exc
    if not isinstance(data, dict):
        raise CollaborationError(f"expected JSON object in {path}", code="invalid_artifact")
    return data


def load_collaboration_state(change_dir: Path | str) -> dict[str, Any]:
    """Load collaboration state from <change_dir>/model/, falling back to legacy <change_dir>/openspec/model/."""
    canonical = _collab_file_paths(change_dir)
    legacy = _legacy_collab_file_paths(change_dir)
    paths = canonical if canonical["collaboration"].is_file() else (
        legacy if legacy["collaboration"].is_file() else canonical
    )
    collab = _read_json_object(paths["collaboration"])
    research = _read_json_object(paths["research"])
    alternatives = _read_json_object(paths["alternatives"])
    decisions = _read_json_object(paths["decisions"])

    state: dict[str, Any] = {
        "schema_version": int(collab.get("schema_version", COLLAB_SCHEMA_VERSION)),
        "change": str(collab.get("change") or ""),
        "mode": str(collab.get("mode") or "single_request"),
        "base_revision": str(collab.get("base_revision") or ""),
        "round": int(collab.get("round", 1)),
        "contributions": copy.deepcopy(collab.get("contributions") or []),
        "confirmations": copy.deepcopy(collab.get("confirmations") or []),
        "research": copy.deepcopy(research.get("tasks") or []),
        "tradeoffs": copy.deepcopy(decisions.get("tradeoffs") or []),
        "selected_candidate": collab.get("selected_candidate", alternatives.get("selected_candidate")),
        "alternatives": copy.deepcopy(alternatives.get("alternatives") or {}),
        "independent_tasks": copy.deepcopy(collab.get("independent_tasks") or []),
        "review_feedback": copy.deepcopy(collab.get("review_feedback") or []),
        "updated_at": str(collab.get("updated_at") or ""),
    }
    if "plan_summary" in collab:
        state["plan_summary"] = copy.deepcopy(collab["plan_summary"])
    if isinstance(collab.get("inherited_context"), dict):
        state["inherited_context"] = copy.deepcopy(collab["inherited_context"])
    return state


def record_review_feedback(
    change_dir: Path | str,
    *,
    object_id: str,
    base_revision: str,
    action: str,
    raw_quote: str,
    contributor: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Safely feed back review interactions bound to object_id, candidate scope, and base_revision."""
    norm_obj = _require_non_empty_str(object_id, "object_id").strip()
    norm_base = _require_non_empty_str(base_revision, "base_revision").strip()
    raw_contributor = _require_non_empty_str(contributor, "contributor")
    quote_verbatim = _require_non_empty_str(raw_quote, "raw_quote")
    if action not in REVIEW_FEEDBACK_ACTIONS:
        raise CollaborationError(
            f"unsupported review feedback action {action!r}; expected one of {REVIEW_FEEDBACK_ACTIONS}",
            code="invalid_feedback_action",
        )

    data = copy.deepcopy(payload) if isinstance(payload, dict) else {}
    cand_scope = str(data.get("review_candidate_id") or data.get("candidate_id") or "").strip()
    state = load_collaboration_state(change_dir)

    stored_rev = str(state.get("base_revision") or "").strip()
    if norm_base != stored_rev:
        raise StaleBaseRevisionError(
            f"stale base_revision for review feedback on '{norm_obj}': expected {stored_rev}, got {norm_base}",
            expected_revision=stored_rev,
            actual_revision=norm_base,
        )

    expected_obj_sha = str(data.get("expected_content_sha256") or data.get("object_version") or "").strip()
    if expected_obj_sha:
        current_sha = ""
        if "current_content" in data:
            current_sha = compute_content_sha256(data["current_content"])
        else:
            for conf in reversed(state.get("confirmations") or []):
                if (
                    isinstance(conf, dict)
                    and conf.get("target_id") == norm_obj
                    and str(conf.get("review_candidate_id") or "").strip() == cand_scope
                    and conf.get("status") != "superseded"
                ):
                    current_sha = str(conf.get("content_sha256") or "")
                    break
        if current_sha and expected_obj_sha != current_sha:
            raise StaleBaseRevisionError(
                f"stale object version for '{norm_obj}': expected {current_sha}, got {expected_obj_sha}",
                expected_revision=current_sha,
                actual_revision=expected_obj_sha,
            )

    data.pop("current_content", None)
    action_result: dict[str, Any]
    lifecycle_status = "open"
    linked_action_id = ""
    if action == "confirm_target":
        target_content = data.get("content", {"object_id": norm_obj})
        action_result = confirm_target(
            state,
            target_id=norm_obj,
            content=target_content,
            dependency_versions=data.get("dependency_versions"),
            contributor=raw_contributor,
            raw_quote=quote_verbatim,
            source_kind=str(data.get("source_kind") or "human"),
            entry_kind=str(data.get("entry_kind") or "confirmation"),
            candidate_id=cand_scope,
        )
        lifecycle_status = "resolved"
        linked_action_id = str(action_result.get("confirmation_id") or "")
    elif action == "resolve_tradeoff":
        td_id = str(data.get("tradeoff_id") or norm_obj).strip()
        chosen_opt = str(data.get("chosen_option") or data.get("option") or "").strip()
        action_result = resolve_tradeoff(
            state,
            td_id,
            chosen_option=chosen_opt,
            contributor=raw_contributor,
            raw_quote=quote_verbatim,
            dependency_versions=data.get("dependency_versions"),
        )
        lifecycle_status = "resolved"
        linked_action_id = str(action_result.get("tradeoff_id") or td_id)
    elif action == "select_candidate":
        _assert_not_question_confirmation(
            state,
            raw_quote=quote_verbatim,
            entry_kind="confirmation",
            context="candidate selection",
        )
        cand_id = _require_non_empty_str(cand_scope or norm_obj, "candidate_id").strip()
        state["selected_candidate"] = cand_id
        linked_td_id = str(data.get("tradeoff_id") or "").strip()
        if linked_td_id:
            resolve_tradeoff(
                state,
                linked_td_id,
                chosen_option=str(data.get("chosen_option") or data.get("option") or cand_id).strip(),
                contributor=raw_contributor,
                raw_quote=quote_verbatim,
                dependency_versions=data.get("dependency_versions"),
            )
        action_result = record_contribution(
            state,
            kind="confirmation",
            content={"action": "select_candidate", "selected_candidate": cand_id},
            raw_quote=quote_verbatim,
            contributor=raw_contributor,
            source_kind=str(data.get("source_kind") or "human"),
            target_ids=[cand_id],
            dependency_versions=data.get("dependency_versions"),
            metadata={"feedback_action": "select_candidate", "candidate_id": cand_id},
        )
        cand_scope = cand_id
        lifecycle_status = "resolved"
        linked_action_id = str(action_result.get("contribution_id") or cand_id)
    elif action == "request_research":
        action_result = register_research(
            state,
            topic=str(data.get("topic") or f"Review research for {norm_obj}"),
            question=str(data.get("question") or quote_verbatim),
            target_ids=list(data.get("target_ids") or [norm_obj]),
            hypothesis_ids=data.get("hypothesis_ids"),
            budget=data.get("budget"),
            owner=str(data.get("owner") or "agent"),
            counter_hypothesis=str(data.get("counter_hypothesis") or ""),
            independent=bool(data.get("independent", True)),
            blocks_decision_ids=data.get("blocks_decision_ids"),
            allow_duplicate=bool(data.get("allow_duplicate", False)),
        )
        lifecycle_status = "in_research"
        linked_action_id = str(action_result.get("research_id") or "")
    elif action == "propose_alternative":
        alt_id = str(data.get("candidate_id") or data.get("alternative_id") or "").strip()
        if not alt_id:
            alt_id = f"alt-{len(state.get('alternatives') or {}) + 1:02d}"
        alt_payload = data.get("delta") if isinstance(data.get("delta"), dict) else copy.deepcopy(data)
        state.setdefault("alternatives", {})[alt_id] = copy.deepcopy(alt_payload)
        action_result = record_contribution(
            state,
            kind="hypothesis",
            content={"candidate_id": alt_id, "object_id": norm_obj, "alternative": alt_payload},
            raw_quote=quote_verbatim,
            contributor=raw_contributor,
            source_kind=str(data.get("source_kind") or "human"),
            target_ids=[norm_obj],
            metadata={"alternative_id": alt_id},
        )
        lifecycle_status = "open"
        linked_action_id = str(action_result.get("contribution_id") or "")
    else:  # annotate
        note_kind = str(data.get("kind") or ("question" if is_question_utterance(quote_verbatim) else "preference"))
        if note_kind == "confirmation":
            raise QuestionCannotConfirmError(
                "annotate feedback cannot bypass confirm_target with kind='confirmation'",
                details={"object_id": norm_obj, "raw_quote": quote_verbatim},
            )
        action_result = record_contribution(
            state,
            kind=note_kind,
            content=data.get("content", {"object_id": norm_obj, "note": quote_verbatim}),
            raw_quote=quote_verbatim,
            contributor=raw_contributor,
            source_kind=str(data.get("source_kind") or "human"),
            target_ids=[norm_obj],
            dependency_versions=data.get("dependency_versions"),
            metadata={"feedback_action": "annotate"},
        )
        lifecycle_status = "open"
        linked_action_id = str(action_result.get("contribution_id") or "")

    feedback_list = state.setdefault("review_feedback", [])
    fid = _next_id(feedback_list, "feedback_id", "fb")
    fb_entry: dict[str, Any] = {
        "feedback_id": fid,
        "object_id": norm_obj,
        "base_revision": norm_base,
        "review_candidate_id": cand_scope,
        "target_revision": str(data.get("target_revision") or ""),
        "expected_content_sha256": expected_obj_sha,
        "action": action,
        "raw_quote": quote_verbatim,
        "contributor": raw_contributor,
        "payload": data,
        "blocking": bool(data.get("blocking", False)),
        "lifecycle_status": lifecycle_status,
        "linked_action_id": linked_action_id,
        "resolution_note": "",
        "resolved_in_revision": "",
        "round": int(state.get("round", 1)),
        "recorded_at": _utc_now(),
    }
    feedback_list.append(fb_entry)
    paths = save_collaboration_state(change_dir, state)
    return {
        "ok": True,
        "feedback": copy.deepcopy(fb_entry),
        "action_result": action_result,
        "state_paths": {k: str(v) for k, v in paths.items()},
    }


def resolve_review_feedback(
    change_dir_or_state: Path | str | dict[str, Any],
    feedback_id: str,
    *,
    status: str = "resolved",
    note: str = "",
    contributor: str = "agent",
    linked_ref: str = "",
    resolved_in_revision: str = "",
) -> dict[str, Any]:
    """Transition a review_feedback entry through its lifecycle and persist when given a change_dir."""
    norm_fid = _require_non_empty_str(feedback_id, "feedback_id").strip()
    norm_status = _require_non_empty_str(status, "status").strip()
    valid_targets = tuple(s for s in FEEDBACK_LIFECYCLE_STATUSES if s != "open")
    if norm_status not in valid_targets:
        raise CollaborationError(
            f"invalid feedback lifecycle status {norm_status!r}; expected one of {valid_targets}",
            code="invalid_feedback_status",
        )
    norm_contributor = _require_non_empty_str(contributor, "contributor")
    note_str = str(note or "")
    if norm_status in ("deferred", "rejected_with_reason") and not note_str.strip():
        raise CollaborationError(
            f"status '{norm_status}' requires a non-empty note",
            code="feedback_note_required",
        )

    if isinstance(change_dir_or_state, dict):
        state = change_dir_or_state
        persist_dir: Path | str | None = None
    else:
        persist_dir = change_dir_or_state
        state = load_collaboration_state(persist_dir)

    target_entry: dict[str, Any] | None = None
    for item in state.get("review_feedback") or []:
        if isinstance(item, dict) and item.get("feedback_id") == norm_fid:
            target_entry = item
            break
    if target_entry is None:
        raise CollaborationError(f"review feedback not found: {norm_fid}", code="feedback_not_found")

    now = _utc_now()
    target_entry["lifecycle_status"] = norm_status
    target_entry["resolution_note"] = note_str
    target_entry["resolved_by"] = norm_contributor
    target_entry["resolved_at"] = now
    if linked_ref:
        target_entry["linked_action_id"] = str(linked_ref)
    target_entry["resolved_in_revision"] = str(resolved_in_revision or "")
    state["updated_at"] = now

    if persist_dir is not None:
        save_collaboration_state(persist_dir, state)
    return copy.deepcopy(target_entry)


__all__ = [
    # Re-exports from model_delta
    "CANDIDATES_DIR_REL",
    "DELTA_FILENAME",
    "DELTA_SCHEMA_VERSION",
    "MODEL_DIR_REL",
    "SCHEMA_VERSION",
    "DeltaConflictError",
    "DeltaError",
    "ModelValidationError",
    "PathEscapeError",
    "StaleBaseRevisionError",
    "apply_delta",
    "audit_model_depth",
    "check_base_freshness",
    "compare_candidates",
    "compute_impact_closure",
    "compute_model_revision",
    "create_candidate",
    "delta_from_plan",
    "detect_conflicts",
    "detect_drift",
    "diff_models",
    "empty_model",
    "ensure_within_root",
    "extract_delta_target_ids",
    "import_from_plan",
    "index_model",
    "init_model",
    "load_delta",
    "load_model",
    "query_model",
    "save_delta",
    "save_model",
    "trace_object",
    "validate_model",
    # Collaboration constants & exceptions
    "ALTERNATIVES_FILENAME",
    "CHANGE_MODEL_DIR_REL",
    "COLLAB_FILENAME",
    "COLLAB_SCHEMA_VERSION",
    "CONTRIBUTION_KINDS",
    "DECISIONS_FILENAME",
    "ENTRY_INTENTS",
    "ENTRY_MODES",
    "FEEDBACK_LIFECYCLE_STATUSES",
    "RESEARCH_FILENAME",
    "RESEARCH_RESOLUTIONS",
    "RESEARCH_STATUSES",
    "REVIEW_FEEDBACK_ACTIONS",
    "VERIFIABILITY_LEVELS",
    "CollaborationError",
    "QuestionCannotConfirmError",
    "ResearchBudgetExceededError",
    "UnmergedResearchError",
    # Collaboration API
    "advance_round",
    "bootstrap_collaboration",
    "classify_entry_intent",
    "collect_research",
    "compute_content_sha256",
    "confirm_target",
    "consume_research_budget",
    "derive_actions",
    "evaluate_change_readiness",
    "evaluate_confirmations",
    "extend_research_budget",
    "has_collaboration_state",
    "init_collaboration",
    "is_question_utterance",
    "load_collaboration_state",
    "load_effective_candidates",
    "merge_research",
    "rank_knowledge_gaps",
    "record_contribution",
    "record_counter_evidence",
    "record_review_feedback",
    "register_research",
    "register_tradeoff",
    "resolve_review_feedback",
    "resolve_tradeoff",
    "save_collaboration_state",
    "terminate_research",
]
