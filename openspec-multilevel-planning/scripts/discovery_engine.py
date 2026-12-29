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
    DELTA_SCHEMA_VERSION,
    MODEL_DIR_REL,
    SCHEMA_VERSION,
    DeltaConflictError,
    DeltaError,
    ModelValidationError,
    PathEscapeError,
    StaleBaseRevisionError,
    apply_delta,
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

COLLAB_SCHEMA_VERSION = 1
CONTRIBUTION_KINDS = ("fact", "hypothesis", "preference", "question", "confirmation")
RESEARCH_STATUSES = ("registered", "in_progress", "collected", "merged", "terminated")
ENTRY_MODES = ("single_request", "rough_idea", "full_proposal")
REVIEW_FEEDBACK_ACTIONS = ("annotate", "request_research", "propose_alternative", "confirm_target")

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
        if is_question_utterance(request_text):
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
) -> dict[str, Any]:
    """Bind a local confirmation to semantic content SHA-256 and dependency versions."""
    if not isinstance(state, dict):
        raise CollaborationError("state must be a dict", code="invalid_state")
    norm_target = _require_non_empty_str(target_id, "target_id").strip()
    raw_contributor = _require_non_empty_str(contributor, "contributor")
    quote_verbatim = _require_non_empty_str(raw_quote, "raw_quote")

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

    contrib = record_contribution(
        state,
        kind="confirmation",
        content=content,
        raw_quote=quote_verbatim,
        contributor=raw_contributor,
        source_kind=source_kind,
        target_ids=[norm_target],
        dependency_versions=dep_versions,
        metadata={"entry_kind": entry_kind, "content_sha256": content_sha},
    )

    confirmations = state.setdefault("confirmations", [])
    for prev in confirmations:
        if isinstance(prev, dict) and prev.get("target_id") == norm_target and prev.get("status") == "valid":
            prev["status"] = "superseded"

    conf_id = _next_id(confirmations, "confirmation_id", "conf")
    now = _utc_now()
    record: dict[str, Any] = {
        "confirmation_id": conf_id,
        "target_id": norm_target,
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
) -> dict[str, Any]:
    """Evaluate freshness of local confirmations against current contents and dependency versions."""
    latest_by_target: dict[str, dict[str, Any]] = {}
    for item in state.get("confirmations") or []:
        if not isinstance(item, dict):
            continue
        if item.get("status") == "superseded":
            continue
        tid = str(item.get("target_id") or "")
        if tid:
            latest_by_target[tid] = item

    contents_map = current_contents if isinstance(current_contents, dict) else {}
    deps_map = current_dep_versions if isinstance(current_dep_versions, dict) else None

    valid_list: list[dict[str, Any]] = []
    stale_list: list[dict[str, Any]] = []
    stale_content_list: list[dict[str, Any]] = []
    stale_dependency_list: list[dict[str, Any]] = []
    by_target: dict[str, dict[str, Any]] = {}

    for tid in sorted(latest_by_target.keys()):
        conf = latest_by_target[tid]
        expected_sha = str(conf.get("content_sha256") or "")
        actual_sha = expected_sha
        content_changed = False
        if tid in contents_map:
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
        "all_valid": len(stale_list) == 0,
    }


def register_research(
    state: dict[str, Any],
    *,
    topic: str,
    question: str,
    target_ids: list[str] | None = None,
    budget: dict[str, Any] | None = None,
    owner: str = "agent",
    counter_hypothesis: str = "",
    independent: bool = True,
    blocks_decision_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Register a research task in the 'registered' stage without conflating it with collection or merge."""
    norm_topic = _require_non_empty_str(topic, "topic")
    norm_question = _require_non_empty_str(question, "question")
    norm_owner = _require_non_empty_str(owner, "owner")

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
    rid = _next_id(tasks, "research_id", "res")
    now = _utc_now()
    task: dict[str, Any] = {
        "research_id": rid,
        "topic": norm_topic,
        "question": norm_question,
        "target_ids": _normalize_target_ids(target_ids),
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
) -> dict[str, Any]:
    """Attach counter-evidence to a research task and mark challenged hypotheses/confirmations."""
    task = _get_research(state, research_id)
    if task["status"] == "terminated":
        raise CollaborationError(
            f"cannot attach counter-evidence to terminated research '{research_id}'",
            code="invalid_research_transition",
        )
    norm_claim = _require_non_empty_str(claim, "claim")
    norm_contributor = _require_non_empty_str(contributor, "contributor")
    norm_targets = _normalize_target_ids(target_ids)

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
        "recorded_at": now,
    }
    ce_list.append(entry)

    if refutes_hypothesis:
        affected_targets = set(norm_targets) | set(task.get("target_ids") or [])
        counter_hyp = str(task.get("counter_hypothesis") or "").strip()
        for contrib in state.get("contributions") or []:
            if not isinstance(contrib, dict) or contrib.get("kind") != "hypothesis":
                continue
            ctargets = set(contrib.get("target_ids") or [])
            matches_target = bool(affected_targets and (ctargets & affected_targets))
            matches_unscoped = not affected_targets
            matches_text = bool(counter_hyp and counter_hyp in _canonical_json(contrib.get("content")))
            if matches_target or matches_text or matches_unscoped:
                contrib["challenged_by_counter_evidence"] = True
                ids = contrib.setdefault("challenge_evidence_ids", [])
                if ce_id not in ids:
                    ids.append(ce_id)
                rids = contrib.setdefault("challenge_research_ids", [])
                if research_id not in rids:
                    rids.append(research_id)
        for conf in state.get("confirmations") or []:
            if not isinstance(conf, dict) or conf.get("status") != "valid":
                continue
            if conf.get("target_id") in affected_targets:
                conf["challenged_by_counter_evidence"] = True
                ids = conf.setdefault("challenge_evidence_ids", [])
                if ce_id not in ids:
                    ids.append(ce_id)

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
) -> dict[str, Any]:
    """Explicitly merge a collected research task into the collaboration record."""
    task = _get_research(state, research_id)
    if task["status"] != "collected":
        raise CollaborationError(
            f"only collected research can be merged; '{research_id}' is '{task['status']}'",
            code="invalid_research_transition",
        )
    norm_resolution = _require_non_empty_str(resolution, "resolution")
    norm_contributor = _require_non_empty_str(contributor, "contributor")

    now = _utc_now()
    superseded_ids: list[str] = []
    has_refuting = any(
        isinstance(ce, dict) and ce.get("refutes_hypothesis", False)
        for ce in (task.get("counter_evidence") or [])
    )
    if has_refuting and norm_resolution == "supersede_hypothesis":
        task_targets = set(task.get("target_ids") or [])
        for contrib in state.get("contributions") or []:
            if not isinstance(contrib, dict) or contrib.get("kind") != "hypothesis":
                continue
            by_this = research_id in (contrib.get("challenge_research_ids") or [])
            by_target = bool(task_targets and (set(contrib.get("target_ids") or []) & task_targets))
            if contrib.get("challenged_by_counter_evidence") and (by_this or by_target):
                contrib["status"] = "superseded"
                contrib["superseded_by_research"] = research_id
                superseded_ids.append(str(contrib.get("contribution_id") or ""))

    task["status"] = "merged"
    task["merged"] = True
    task["pending_merge"] = False
    task["merged_round"] = int(state.get("round", 1))
    task["merge_record"] = {
        "resolution": norm_resolution,
        "target_updates": copy.deepcopy(target_updates or {}),
        "contributor": norm_contributor,
        "note": str(note or ""),
        "merged_at": now,
        "was_late_arrival": bool(task.get("late_arrival")),
        "counter_evidence_count": len(task.get("counter_evidence") or []),
        "superseded_hypothesis_ids": superseded_ids,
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
) -> dict[str, Any]:
    """Register a decision tradeoff, explicitly distinguishing blocking tradeoffs from non-blocking details."""
    tid = _require_non_empty_str(tradeoff_id, "tradeoff_id").strip()
    norm_title = _require_non_empty_str(title, "title")
    norm_bg = _require_non_empty_str(background, "background")
    if not isinstance(options, list):
        raise CollaborationError("options must be a list", code="invalid_options")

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
    """Purely derive next collaboration actions from current artifacts and model state."""
    if not isinstance(base_model, dict):
        raise CollaborationError("base_model must be a dict", code="invalid_base_model")
    if not isinstance(collab_state, dict):
        raise CollaborationError("collab_state must be a dict", code="invalid_state")

    base_rev = compute_model_revision(base_model)
    effective_candidates = (
        candidates if candidates is not None else (collab_state.get("alternatives") or {})
    )
    conflicts = _evaluate_candidates_for_actions(base_model, base_rev, collab_state, effective_candidates)
    contents = dict(current_contents or {})
    versions = {}
    for conf in collab_state.get("confirmations") or []:
        if conf.get("status") == "superseded" or "review_candidate_id" not in conf:
            continue
        cid = conf["review_candidate_id"]
        tid = conf["target_id"]
        if tid in contents:
            continue
        if cid not in versions:
            candidate = effective_candidates.get(cid) if cid else None
            current = base_model
            if cid:
                current = (candidate or {}).get("model")
                if current is None and candidate and not conflicts:
                    current = create_candidate(base_model, candidate, candidate_id=cid, validate=False)["model"]
            versions[cid] = index_model(current)["by_id"] if current is not None else {}
        contents[tid] = versions[cid].get(tid)
    conf_eval = evaluate_confirmations(collab_state, contents, current_dep_versions)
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

    cand_names = sorted(effective_candidates.keys()) if isinstance(effective_candidates, dict) else []
    selected_candidate = collab_state.get("selected_candidate")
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

    has_drift = bool(isinstance(drift_report, dict) and drift_report.get("has_drift"))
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

    for stale in stale_confirmations:
        next_actions.append({
            "action": "reconfirm_target",
            "target_id": stale["target_id"],
            "status": stale["status"],
            "changed_dependencies": stale["changed_dependencies"],
            "blocking": True,
        })

    for bq in blocking_questions:
        next_actions.append({
            "action": "ask_blocking_tradeoff" if bq["kind"] == "tradeoff" else "select_candidate",
            "tradeoff_id": bq["tradeoff_id"],
            "title": bq["title"],
            "blocking": True,
        })

    if has_drift:
        next_actions.append({
            "action": "review_drift",
            "findings_count": len(drift_report.get("findings") or []) if isinstance(drift_report, dict) else 0,
            "blocking": True,
        })

    next_actions.extend(
        {**task, "blocking": True} for task in blocking_research
    )
    next_actions.extend(copy.deepcopy(independent_actions))

    inputs = [c for c in collab_state.get("contributions") or [] if c.get("status") != "superseded"]
    question_only = inputs and not effective_candidates and all(c.get("kind") == "question" for c in inputs)
    if pending_research_merges:
        state_name = "PENDING_RESEARCH_MERGE"
        ready = False
        summary = f"{len(pending_research_merges)} collected research task(s) must be merged before compiling."
    elif conflicts:
        all_stale = all(c.get("code") == "stale_base_revision" for c in conflicts)
        state_name = "REBASE_REQUIRED" if all_stale else "CONFLICT_RESOLUTION_REQUIRED"
        ready = False
        summary = f"{len(conflicts)} conflict/freshness issue(s) block compilation."
    elif stale_confirmations:
        state_name = "RECONFIRMATION_REQUIRED"
        ready = False
        summary = f"{len(stale_confirmations)} local confirmation(s) are stale and require reconfirmation."
    elif blocking_questions:
        state_name = "WAITING_DECISION"
        ready = False
        summary = f"{len(blocking_questions)} blocking tradeoff(s) await decision."
    elif has_drift:
        state_name = "DRIFT_REVIEW_REQUIRED"
        ready = False
        summary = "Model drift detected; review findings before compiling."
    elif blocking_research:
        state_name = "RESEARCH_IN_PROGRESS"
        ready = False
        summary = f"{len(blocking_research)} blocking research task(s) are still running."
    elif question_only:
        state_name = "EXPLORATION_REQUIRED"
        ready = False
        summary = "目前只有提问。先核对已有证据并回答问题，确认有变更目标后再编译。"
        next_actions.insert(0, {"action": "investigate_question", "blocking": True,
                                "question": inputs[-1]["raw_quote"], "target_ids": inputs[-1]["target_ids"]})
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
        "conflicts": conflicts,
        "ready_to_compile": ready,
        "next_actions": next_actions,
        "summary": summary,
    }


def _collab_file_paths(change_dir: Path | str) -> dict[str, Path]:
    root = Path(change_dir).resolve(strict=False)
    return {
        "collaboration": ensure_within_root(f"{MODEL_DIR_REL}/{COLLAB_FILENAME}", root),
        "research": ensure_within_root(f"{MODEL_DIR_REL}/{RESEARCH_FILENAME}", root),
        "alternatives": ensure_within_root(f"{MODEL_DIR_REL}/{ALTERNATIVES_FILENAME}", root),
        "decisions": ensure_within_root(f"{MODEL_DIR_REL}/{DECISIONS_FILENAME}", root),
    }


def save_collaboration_state(change_dir: Path | str, state: dict[str, Any]) -> dict[str, Path]:
    """Atomically persist collaboration artifacts under <change_dir>/model/."""
    if not isinstance(state, dict):
        raise CollaborationError("state must be a dict", code="invalid_state")
    paths = _collab_file_paths(change_dir)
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
    """Load and reconstruct collaboration state from <change_dir>/model/."""
    paths = _collab_file_paths(change_dir)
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
    """Safely feed back review interactions bound to object_id and base_revision."""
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
                if isinstance(conf, dict) and conf.get("target_id") == norm_obj and conf.get("status") != "superseded":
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
        )
        if "review_candidate_id" in data and (data["review_candidate_id"] or not data.get("target_revision")):
            state["confirmations"][-1]["review_candidate_id"] = data["review_candidate_id"]
    elif action == "request_research":
        action_result = register_research(
            state,
            topic=str(data.get("topic") or f"Review research for {norm_obj}"),
            question=str(data.get("question") or quote_verbatim),
            target_ids=list(data.get("target_ids") or [norm_obj]),
            budget=data.get("budget"),
            owner=str(data.get("owner") or "agent"),
            counter_hypothesis=str(data.get("counter_hypothesis") or ""),
            independent=bool(data.get("independent", True)),
            blocks_decision_ids=data.get("blocks_decision_ids"),
        )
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

    feedback_list = state.setdefault("review_feedback", [])
    fid = _next_id(feedback_list, "feedback_id", "fb")
    fb_entry: dict[str, Any] = {
        "feedback_id": fid,
        "object_id": norm_obj,
        "base_revision": norm_base,
        "action": action,
        "raw_quote": quote_verbatim,
        "contributor": raw_contributor,
        "payload": data,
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


__all__ = [
    # Re-exports from model_delta
    "DELTA_SCHEMA_VERSION",
    "MODEL_DIR_REL",
    "SCHEMA_VERSION",
    "DeltaConflictError",
    "DeltaError",
    "ModelValidationError",
    "PathEscapeError",
    "StaleBaseRevisionError",
    "apply_delta",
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
    "COLLAB_FILENAME",
    "COLLAB_SCHEMA_VERSION",
    "CONTRIBUTION_KINDS",
    "DECISIONS_FILENAME",
    "ENTRY_MODES",
    "RESEARCH_FILENAME",
    "RESEARCH_STATUSES",
    "REVIEW_FEEDBACK_ACTIONS",
    "CollaborationError",
    "QuestionCannotConfirmError",
    "ResearchBudgetExceededError",
    "UnmergedResearchError",
    # Collaboration API
    "advance_round",
    "bootstrap_collaboration",
    "collect_research",
    "compute_content_sha256",
    "confirm_target",
    "derive_actions",
    "evaluate_confirmations",
    "init_collaboration",
    "is_question_utterance",
    "load_collaboration_state",
    "merge_research",
    "record_contribution",
    "record_counter_evidence",
    "record_review_feedback",
    "register_research",
    "register_tradeoff",
    "resolve_tradeoff",
    "save_collaboration_state",
    "terminate_research",
    "consume_research_budget",
]
